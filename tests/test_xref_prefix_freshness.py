"""The weekly check of the age of OBO017's prefix list (``scripts/xref_prefix_freshness.py``, issue #380).

Nothing here uses the network: the answers of GitHub are injected.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import date, timedelta
from http.client import IncompleteRead
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("xref_prefix_freshness", ROOT / "scripts" / "xref_prefix_freshness.py")
assert spec is not None and spec.loader is not None
script = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = script
spec.loader.exec_module(script)

OLD, NEW = "a" * 40, "b" * 40
DAY = date(2026, 1, 1)
DUE = DAY + timedelta(days=script.MAX_AGE_DAYS + 1)
REGISTRY: dict[str, Any] = {"go": {}, "pmid": {"synonyms": ["PubMed"]}, "doi": {}}
GROWN = {**REGISTRY, "newdb": {"preferred_prefix": "NEW.DB"}}
STALE, UNKNOWN = 1, 2


def _answers(registry: object = None, commit: object = NEW, latest: object = None) -> Callable[[str], bytes]:
    """GitHub's two answers; anything else asked for is an error."""
    entry = {"sha": commit, "commit": {"committer": {"date": "2026-04-02T23:30:00Z"}}}

    def get(url: str) -> bytes:
        if url == script.LATEST:
            return json.dumps([entry] if latest is None else latest).encode()
        assert url == script.RAW.format(commit=commit)
        return json.dumps(REGISTRY if registry is None else registry).encode()

    return get


def _run(tmp_path: Path, get: Callable[[str], bytes], *, today: date = DUE, text: str | None = None) -> int:
    target = tmp_path / "list.txt"
    written = script.xref_prefixes.render(REGISTRY, OLD, str(DAY)) if text is None else text
    target.write_text(written, encoding="utf-8")
    return script.main(["--list", str(target)], get=get, today=today)


def test_an_old_list_whose_names_changed_is_stale(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(tmp_path, _answers({**GROWN, "doi": {"synonyms": []}, "pmid": {}})) == STALE

    out = capsys.readouterr().out
    assert f"from {OLD} (2026-01-01), 91 days old" in out and f"is {NEW} (2026-04-02)" in out
    assert "add: 2: 'new.db', 'newdb'\n" in out and "remove: 1: 'pubmed'\n" in out
    assert "STALE" in out and "scripts/xref_prefixes.py" in out


@pytest.mark.parametrize(
    ("registry", "today"),
    [(REGISTRY, DUE + timedelta(days=1000)), (GROWN, DUE - timedelta(days=1)), (GROWN, DAY)],
    ids=["old but the same names", "other names but 90 days old", "written today"],
)
def test_age_alone_or_other_names_alone_ask_for_nothing(tmp_path: Path, registry: object, today: date) -> None:
    assert _run(tmp_path, _answers(registry), today=today) == 0


def test_a_name_that_only_went_away_makes_an_old_list_stale(tmp_path: Path) -> None:
    assert _run(tmp_path, _answers({"go": {}, "pmid": {}, "doi": {}})) == STALE


def _failing(error: Exception, url: str) -> Callable[[str], bytes]:
    """The answers, but ``error`` for the address that starts with ``url``."""

    def get(asked: str) -> bytes:
        if asked.startswith(url):
            raise error
        return _answers()(asked)

    return get


@pytest.mark.parametrize("url", [script.API, "https://raw.githubusercontent.com/"])
@pytest.mark.parametrize(
    "error",
    [
        urllib.error.URLError("no route"),
        urllib.error.HTTPError("https://x", 403, "rate limit exceeded", None, io.BytesIO()),  # type: ignore[arg-type]
        TimeoutError("timed out"),
        IncompleteRead(b"["),
    ],
    ids=lambda e: type(e).__name__,
)
def test_a_network_error_is_never_fresh(
    tmp_path: Path, error: Exception, url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(tmp_path, _failing(error, url), today=DAY) == UNKNOWN

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith(f"cannot tell whether the list is stale: cannot fetch {url}")


GOOD_DATE = {"committer": {"date": "2026-04-02T00:00:00Z"}}


@pytest.mark.parametrize(
    "latest",
    [
        [],
        {},
        {"message": "Not Found", "status": "404"},
        {"sha": NEW},
        "text",
        3,
        [None],
        [{"sha": NEW}],
        [{"commit": GOOD_DATE}],
        [{"sha": None, "commit": GOOD_DATE}],
        [{"sha": "../main", "commit": GOOD_DATE}],
        [{"sha": NEW, "commit": {"committer": {"date": "yesterday"}}}],
        [{"sha": NEW, "commit": {"committer": {"date": None}}}],
        [{"sha": NEW, "commit": GOOD_DATE}] * 2,
    ],
    ids=str,
)
def test_an_api_answer_of_another_shape_is_never_fresh(
    tmp_path: Path, latest: object, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(tmp_path, _answers(latest=latest), today=DAY) == UNKNOWN
    assert "is not a list of one commit" in capsys.readouterr().err


@pytest.mark.parametrize(
    "registry",
    [[], [REGISTRY], "text", {"go": None}, {**REGISTRY, "x": []}, {}, {"prefixes": REGISTRY}],
    ids=str,
)
def test_a_registry_of_another_shape_is_never_fresh(tmp_path: Path, registry: object) -> None:
    assert _run(tmp_path, _answers(registry), today=DAY) == UNKNOWN


def test_a_registry_with_half_of_the_listed_names_is_still_read(tmp_path: Path) -> None:
    """Fewer than half is another format (above); half is a registry that lost many names, which a refresh must see."""
    assert _run(tmp_path, _answers({"go": {}, "doi": {}})) == STALE


@pytest.mark.parametrize("body", [b"", b"<html>", b"\xff\xfe", b'[{"sha": "', b"[" * 200_000], ids=len)
def test_an_answer_that_is_not_json_is_never_fresh(
    tmp_path: Path, body: bytes, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(tmp_path, lambda _url: body, today=DAY) == UNKNOWN
    assert "is not JSON" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("old", "new", "says"),
    [
        ("# Commit: ", "# commit ", "header does not name"),
        (OLD, OLD[:39], "header does not name"),
        ("(2026-01-01)", "", "header does not name"),
        ("(2026-01-01)", "(2026-02-30)", "no valid date"),
        ("# Entries: 4\n", "", "header does not name"),
        ("# Entries: 4\n", f"# Entries: 4\n# Commit: {NEW} (2026-01-01)\n", "header does not name"),
        ("# Entries: 4", "# Entries: 5", "says 5 entries, the list has 4"),
        ("(2026-01-01)", "(2026-01-02)", "after today"),
    ],
)
def test_a_header_that_cannot_be_read_or_is_in_the_future_is_never_fresh(
    tmp_path: Path, old: str, new: str, says: str, capsys: pytest.CaptureFixture[str]
) -> None:
    text = script.xref_prefixes.render(REGISTRY, OLD, str(DAY))
    assert old in text

    assert _run(tmp_path, _answers(), today=DAY, text=text.replace(old, new)) == UNKNOWN
    assert says in capsys.readouterr().err


def test_an_empty_list_a_missing_one_and_one_that_is_not_text_are_never_fresh(tmp_path: Path) -> None:
    header = script.xref_prefixes.render({}, OLD, str(DAY))
    assert _run(tmp_path, _answers(), text=header) == UNKNOWN
    assert script.main(["--list", str(tmp_path / "none.txt")], get=_answers(), today=DUE) == UNKNOWN
    (tmp_path / "bytes.txt").write_bytes(b"\xff\xfe")
    assert script.main(["--list", str(tmp_path / "bytes.txt")], get=_answers(), today=DUE) == UNKNOWN


def test_a_list_that_is_not_what_the_generator_writes_at_its_own_commit_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(tmp_path, _answers(GROWN, commit=OLD), today=DAY) == UNKNOWN
    assert "at its own commit" in capsys.readouterr().err
    assert _run(tmp_path, _answers(REGISTRY, commit=OLD)) == 0


def test_long_lists_of_names_are_cut_and_counted_and_printed_as_ascii(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    more = {**REGISTRY, "\u00e9db": {}, **{f"db{i:03d}": {} for i in range(script.SHOWN)}}
    assert _run(tmp_path, _answers(more)) == STALE

    out = capsys.readouterr().out
    assert f"add: {script.SHOWN + 1}: 'db000'" in out and ", ...\n" in out
    assert _run(tmp_path, _answers({**REGISTRY, "\u00e9db": {}})) == STALE
    assert capsys.readouterr().out.isascii()
    assert _run(tmp_path, _answers({**REGISTRY, **{f"db{i:03d}": {} for i in range(script.SHOWN)}})) == STALE
    assert "..." not in capsys.readouterr().out  # as many as are shown: nothing is cut


def test_a_blank_line_in_the_list_is_not_a_name() -> None:
    text = script.xref_prefixes.render(REGISTRY, OLD, str(DAY)) + "\n"

    assert script.read_list(text, DAY) == (OLD, DAY, {"doi", "go", "pmid", "pubmed"})


def test_the_committed_list_has_a_header_the_check_can_read() -> None:
    commit, day, names = script.read_list(script.xref_prefixes.TARGET.read_text(encoding="utf-8"), date.max)

    assert script.COMMIT.fullmatch(commit) and day >= date(2026, 11, 28) and "pmid" in names


def test_the_token_goes_to_the_api_only_and_not_along_a_redirect(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[urllib.request.Request] = []

    def urlopen(request: urllib.request.Request, *, timeout: float) -> io.BytesIO:
        assert timeout == script.TIMEOUT_SECONDS
        sent.append(request)
        return io.BytesIO(b"{}")

    monkeypatch.setattr(script.urllib.request, "urlopen", urlopen)
    monkeypatch.setenv("GITHUB_TOKEN", "secret")
    assert script.fetch(script.LATEST) == b"{}"
    script.fetch(script.RAW.format(commit=NEW))
    monkeypatch.delenv("GITHUB_TOKEN")
    script.fetch(script.LATEST)

    api, raw, anonymous = sent
    assert api.unredirected_hdrs == {"Authorization": "Bearer secret"} and not api.headers
    assert not raw.header_items() and not anonymous.header_items()


# --- the workflow -----------------------------------------------------------------------------------------------------


def _workflow() -> dict[str, Any]:
    parsed = yaml.safe_load((ROOT / ".github" / "workflows" / "prefix-list.yml").read_text(encoding="utf-8"))
    parsed["on"] = parsed.pop(True)  # YAML 1.1 reads the key `on` as True
    return parsed


def test_the_workflow_runs_on_a_timer_and_on_demand_reads_only_and_has_one_bounded_job() -> None:
    workflow = _workflow()
    (job,) = workflow["jobs"].values()

    assert sorted(workflow["on"]) == ["schedule", "workflow_dispatch"]
    assert workflow["permissions"] == {"contents": "read"} and "permissions" not in job
    assert job["timeout-minutes"] * 60 > 2 * script.TIMEOUT_SECONDS
    assert not any("continue-on-error" in part or "if" in part for part in (job, *job["steps"]))


def test_the_workflow_has_no_secret_but_the_read_only_token_of_the_run() -> None:
    (job,) = _workflow()["jobs"].values()
    checkout, step = job["steps"]

    assert checkout["with"] == {"persist-credentials": False}
    assert step["env"] == {"GITHUB_TOKEN": "${{ secrets.GITHUB_TOKEN }}"}
    assert "${{" not in step["run"] and "scripts/xref_prefix_freshness.py" in step["run"]


@pytest.mark.skipif(sys.platform == "win32" or shutil.which("bash") is None, reason="the step is a bash script")
@pytest.mark.parametrize("status", [0, STALE, UNKNOWN])
def test_the_step_ends_with_the_status_of_the_check_and_keeps_its_output(tmp_path: Path, status: int) -> None:
    (job,) = _workflow()["jobs"].values()
    bin_dir, summary = tmp_path / "bin", tmp_path / "summary.md"
    bin_dir.mkdir()
    fake = bin_dir / "python3"
    fake.write_text(f"#!/bin/sh\necho out\necho err >&2\nexit {status}\n", encoding="utf-8")
    fake.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "GITHUB_STEP_SUMMARY": str(summary)}

    # GitHub runs `run:` with `bash -e {0}`; the exit status must survive the pipe into tee.
    done = subprocess.run(  # noqa: S603
        ["bash", "-e", "-c", job["steps"][1]["run"]],  # noqa: S607
        env=env,
        cwd=tmp_path,
        check=False,
    )

    assert done.returncode == status
    assert summary.read_text(encoding="utf-8").splitlines() == ["out", "err"]
