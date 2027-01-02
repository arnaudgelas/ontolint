"""A SARIF run with more results than GitHub code scanning accepts says so (#381), and nothing else changes.

GitHub rejects a run above 25,000 results, and with it every finding of an otherwise valid report.  ontolint still
writes all of them, with the same exit status: it warns on stderr (``TOOL002``) and in the SARIF invocation.  Most tests
lower the limit, so that a small report crosses it; the first ones pin the real one on a report of that size.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from jsonschema.validators import validator_for

from ontolint import cli, reporting
from ontolint.cli import EXIT_PIPE_CLOSED, main
from ontolint.models import Finding
from ontolint.reporting import FileReport, RunReport, to_sarif_report

ROOT = Path(__file__).parent
SINK = str(ROOT / "fixtures" / "kitchen_sink.ttl")
CLEAN = str(ROOT / "fixtures" / "clean.ttl")
LIMIT = 25_000  # https://docs.github.com/en/code-security/reference/code-scanning/sarif-files/sarif-support, 2027-01-02
START = "SARIF: {:,} results in one run; GitHub code scanning rejects a run with more than {:,}."

Run = Callable[..., tuple[int, str, str]]


@pytest.fixture
def run(capsys: pytest.CaptureFixture[str]) -> Run:
    def _run(*argv: str) -> tuple[int, str, str]:
        code = main(list(argv))
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return _run


def limit(monkeypatch: pytest.MonkeyPatch, value: int) -> None:
    monkeypatch.setattr(reporting, "CODE_SCANNING_RESULT_LIMIT", value)


def notes(sarif: str | dict[str, Any]) -> list[dict[str, Any]]:
    """The notifications about the limit in a SARIF report."""
    document = json.loads(sarif) if isinstance(sarif, str) else sarif
    (invocation,) = document["runs"][0]["invocations"]
    return [n for n in invocation["toolExecutionNotifications"] if n["message"]["text"].startswith("SARIF: ")]


def results(sarif: str) -> int:
    return len(json.loads(sarif)["runs"][0]["results"])


def finding(rule: str, number: int) -> Finding:
    return Finding(rule, "info", f"https://example.test/{rule}/{number}", "Missing.", "Add it.")


def report(**counts: int) -> RunReport:
    """A report of one file with this many findings of each rule."""
    found = tuple(finding(rule, n) for rule, count in counts.items() for n in range(count))
    return RunReport((FileReport("a.ttl", "a.ttl", found),))


# --- the real limit ---


def test_the_limit_is_the_one_github_documents() -> None:
    assert reporting.CODE_SCANNING_RESULT_LIMIT == LIMIT


@pytest.mark.parametrize("over", [0, 1])
def test_a_run_of_the_real_size_warns_only_above_the_limit(
    run: Run, monkeypatch: pytest.MonkeyPatch, over: int
) -> None:
    original = cli._lint_file

    def many(*args: Any) -> FileReport:
        found = tuple(finding("LEX001", n) for n in range(LIMIT + over))
        return replace(original(*args), findings=found, locations={}, graphs={})

    monkeypatch.setattr(cli, "_lint_file", many)
    code, out, err = run(CLEAN, "--format", "sarif")
    assert (code, results(out)) == (0, LIMIT + over)  # every finding is written, above the limit too
    text = START.format(LIMIT + over, LIMIT)
    assert [n["level"] for n in notes(out)] == ["warning"] * over
    assert err.count("\n") == over
    assert err.startswith(f"TOOL002: warning: {text} " if over else "")


# --- what it says ---


def test_the_message_names_the_five_rules_with_the_most_results_and_ties_go_by_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    limit(monkeypatch, 10)
    (note,) = notes(to_sarif_report(report(F006=1, E005=2, D004=2, C003=1100, B002=3, A001=4)))
    assert note == {"level": "warning", "message": {"text": note["message"]["text"]}}
    assert note["message"]["text"].startswith(
        START.format(1112, 10) + " Rules with the most results: C003 (1,100), A001 (4), B002 (3), D004 (2), E005 (2). "
    )


def test_the_report_is_valid_sarif(monkeypatch: pytest.MonkeyPatch) -> None:
    limit(monkeypatch, 1)
    document = to_sarif_report(report(LEX001=2))
    assert notes(document)
    schema = json.loads((ROOT / "schemas" / "sarif-schema-2.1.0.json").read_text(encoding="utf-8"))
    validator_for(schema)(schema).validate(document)


# --- what a run does ---


@pytest.mark.parametrize(
    ("argv", "code"),
    [
        ((SINK,), 1),
        ((SINK, "--fail-on", "never"), 0),
        ((SINK, "--fail-on", "never", "--owl-profile", "EL"), 2),
    ],
    ids=["findings", "never", "tool-failure"],
)
def test_only_the_warning_is_added_to_the_run(
    run: Run, monkeypatch: pytest.MonkeyPatch, argv: tuple[str, ...], code: int
) -> None:
    monkeypatch.setenv("PATH", "")  # no Docker, so --owl-profile delivers no verdict
    plain = run(*argv, "--format", "sarif")
    assert plain[0] == code and not notes(plain[1])
    count = results(plain[1])
    limit(monkeypatch, count)
    assert run(*argv, "--format", "sarif") == plain  # at the limit
    limit(monkeypatch, count - 1)
    status, out, err = run(*argv, "--format", "sarif")
    (note,) = notes(out)
    assert status == code
    assert sorted(err.splitlines()) == sorted([*plain[2].splitlines(), f"TOOL002: warning: {note['message']['text']}"])
    document = json.loads(out)
    document["runs"][0]["invocations"][0]["toolExecutionNotifications"].remove(note)
    assert document == json.loads(plain[1])


@pytest.mark.parametrize("fmt", ["text", "json", "markdown"])
def test_no_other_format_says_it(run: Run, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fmt: str) -> None:
    other = "json" if fmt != "json" else "text"
    argv = (SINK, "--format", fmt, "--also-write", f"{other}={tmp_path / 'other'}")
    plain, written = run(*argv), (tmp_path / "other").read_bytes()
    limit(monkeypatch, 0)
    assert run(*argv) == plain
    assert (tmp_path / "other").read_bytes() == written


@pytest.mark.parametrize("fmt", ["text", "sarif"])
def test_a_secondary_sarif_file_counts_and_the_warning_is_given_once(
    run: Run, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fmt: str
) -> None:
    limit(monkeypatch, 1)
    target = tmp_path / "out.sarif"
    code, out, err = run(SINK, "--format", fmt, "--also-write", f"sarif={target}")
    assert code == 1
    (note,) = notes(target.read_text(encoding="utf-8"))
    assert err == f"TOOL002: warning: {note['message']['text']}\n"
    assert fmt != "text" or "SARIF" not in out


def test_the_results_of_every_file_of_the_run_are_counted(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    other = str(ROOT / "fixtures" / "populated.ttl")
    one, two = (results(run(path, "--format", "sarif")[1]) for path in (SINK, other))
    both = results(run(SINK, other, "--format", "sarif")[1])
    assert both > max(one, two)
    limit(monkeypatch, both - 1)
    _code, out, err = run(SINK, other, "--format", "sarif")
    assert START.format(both, both - 1) in err
    assert len(notes(out)) == 1


def test_findings_the_baseline_accepts_are_not_written_and_not_counted(
    run: Run, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    limit(monkeypatch, 1)
    baseline = tmp_path / "baseline.json"
    assert "TOOL002" in run(SINK, "--format", "sarif", "--write-baseline", str(baseline))[2]
    code, out, err = run(SINK, "--format", "sarif", "--baseline", str(baseline))
    assert (code, results(out), notes(out), err) == (0, 0, [], "")


class _NoReader:
    """A standard stream whose reader has gone."""

    def write(self, text: str) -> int:
        raise BrokenPipeError(32, "Broken pipe")

    def flush(self) -> None:
        raise BrokenPipeError(32, "Broken pipe")


def test_with_no_reader_on_stderr_the_report_and_its_exit_status_stand(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    limit(monkeypatch, 1)
    monkeypatch.setattr("sys.stderr", _NoReader())
    assert main([SINK, "--format", "sarif"]) == 1
    assert notes(capsys.readouterr().out)


@pytest.mark.parametrize("also", [False, True])
def test_a_report_nobody_read_gives_no_warning_unless_a_sarif_file_was_asked_for(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path, *, also: bool
) -> None:
    limit(monkeypatch, 1)
    monkeypatch.setattr("sys.stdout", _NoReader())
    extra = ["--also-write", f"sarif={tmp_path / 'out.sarif'}"] if also else []
    assert main([SINK, "--format", "sarif", *extra]) == EXIT_PIPE_CLOSED
    assert ("TOOL002" in capsys.readouterr().err) is also
