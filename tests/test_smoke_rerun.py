"""A smoke job that GitHub gave no runner is re-run; anything else stays red for a person (#399).

``.github/workflows/smoke-rerun.yml`` reacts to the end of each smoke run and runs ``scripts/rerun_starved_smoke.py``.
It cannot run in a test (it reacts only on the default branch), so these tests drive the script with a fake ``gh``
answering what the API returned for real starved runs, and read the workflow for what it may do.
"""

# ruff: noqa: PLR2004

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
RERUN = WORKFLOWS / "smoke-rerun.yml"

REPO = "octo/ontolint"
RUN_ID = 51840425554
CREATED_AT = "2026-12-24T10:00:00Z"
BEFORE, AFTER = "2026-12-24T09:59:59Z", "2026-12-24T10:00:01Z"
CONCURRENCY = "Canceling since a higher priority waiting request for Cross-platform smoke-refs/pull/502/merge exists"
CAPACITY = "Due to capacity constraints, jobs targeting macOS arm64 runners may experience longer queue times."


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("rerun_starved_smoke", ROOT / "scripts" / "rerun_starved_smoke.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["rerun_starved_smoke"] = module
    spec.loader.exec_module(module)
    return module


script = _script()


def _job(job_id: int, os_name: str, conclusion: str, *, steps: int = 0) -> dict[str, Any]:
    return {
        "id": job_id,
        "name": f"Smoke ({os_name})",
        "conclusion": conclusion,
        "steps": [{"name": f"step {n}"} for n in range(steps)],
    }


PASSED = [_job(1, "ubuntu-latest", "success", steps=9), _job(2, "windows-latest", "success", steps=9)]
STARVED_MAC = _job(3, "macos-latest", "cancelled")


def _run(**overrides: Any) -> dict[str, Any]:
    run: dict[str, Any] = {
        "id": RUN_ID,
        "path": script.WORKFLOW,
        "run_attempt": 1,
        "status": "completed",
        "conclusion": "failure",
        "event": "pull_request",
        "head_branch": "fix/402-history",
        "head_repository": {"full_name": REPO},
        "created_at": CREATED_AT,
    }
    run.update(overrides)
    return run


def _later(**overrides: Any) -> dict[str, Any]:
    return _run(**{"id": RUN_ID + 10, "created_at": AFTER, **overrides})


class FakeGh:
    """Stands in for ``gh api``: answers the run, its jobs, their annotations and the branch's runs; records calls."""

    def __init__(
        self,
        *,
        run: dict[str, Any] | None = None,
        jobs: list[dict[str, Any]] | None = None,
        annotations: dict[int, list[str]] | None = None,
        others: list[dict[str, Any]] | None = None,
        fail: str | None = None,
    ) -> None:
        self.run = run or _run()
        self.jobs = [*PASSED, STARVED_MAC] if jobs is None else jobs
        self.annotations = {3: [script.NOT_ACQUIRED, CAPACITY]} if annotations is None else annotations
        self.others = [self.run] if others is None else others
        self.fail = fail
        self.calls: list[list[str]] = []

    def __call__(self, argv: Sequence[str]) -> str:
        argv = list(argv)
        self.calls.append(argv)
        method, path = argv[3], argv[4]
        if self.fail and self.fail in path:
            raise script.GhError(f"gh api {path} failed")
        if method == "POST":
            return ""
        if path.endswith(f"/actions/runs/{RUN_ID}"):
            return json.dumps(self.run)
        if "/jobs" in path:
            return json.dumps({"total_count": len(self.jobs), "jobs": self.jobs})
        if match := re.search(r"/check-runs/(\d+)/annotations$", path):
            return json.dumps([{"message": m} for m in self.annotations.get(int(match[1]), [])])
        if path.endswith("/actions/workflows/smoke.yml/runs"):
            query = dict(item.split("=", 1) for item in argv[6::2])
            size, page = int(query["per_page"]), int(query["page"])
            return json.dumps({"workflow_runs": self.others[size * (page - 1) : size * page]})
        raise AssertionError(f"unexpected call {argv}")

    def reruns(self) -> list[list[str]]:
        return [c for c in self.calls if c[3] != "GET"]


def _env(**overrides: str) -> dict[str, str]:
    env = {"GH_REPO": REPO, "RUN_ID": str(RUN_ID), "RUN_ATTEMPT": "1"}
    env.update(overrides)
    return env


# --- what is re-run ---------------------------------------------------------------------------------------------------


def test_a_macos_job_that_got_no_runner_is_re_run_and_nothing_else_is_written() -> None:
    gh = FakeGh()

    assert script.rerun(_env(), gh) == "re-ran: Smoke (macos-latest)"
    assert gh.reruns() == [["gh", "api", "--method", "POST", f"repos/{REPO}/actions/runs/{RUN_ID}/rerun-failed-jobs"]]


def test_every_starved_job_of_the_run_is_named() -> None:
    windows = _job(2, "windows-latest", "cancelled")
    gh = FakeGh(
        jobs=[PASSED[0], windows, STARVED_MAC], annotations={2: [script.NOT_ACQUIRED], 3: [script.NOT_ACQUIRED]}
    )

    assert script.rerun(_env(), gh) == "re-ran: Smoke (windows-latest), Smoke (macos-latest)"


def test_the_jobs_read_are_those_of_the_attempt_that_ended() -> None:
    gh = FakeGh(run=_run(run_attempt=2))

    assert script.rerun(_env(RUN_ATTEMPT="2"), gh).startswith("re-ran")
    assert [c[4] for c in gh.calls if "/jobs" in c[4]] == [f"repos/{REPO}/actions/runs/{RUN_ID}/attempts/2/jobs"]


# --- what stays red ---------------------------------------------------------------------------------------------------


def test_a_job_that_failed_on_its_own_keeps_the_run_red_even_next_to_a_starved_one() -> None:
    gh = FakeGh(jobs=[PASSED[0], _job(2, "windows-latest", "failure", steps=9), STARVED_MAC])

    assert script.rerun(_env(), gh) == "left: Smoke (windows-latest) is red for another reason than a missing runner"
    assert gh.reruns() == []


@pytest.mark.parametrize(
    ("job", "messages"),
    [
        pytest.param(_job(3, "macos-latest", "cancelled"), [CONCURRENCY, CAPACITY], id="superseded by a newer push"),
        pytest.param(_job(3, "macos-latest", "cancelled"), [CAPACITY], id="only the capacity notice"),
        pytest.param(_job(3, "macos-latest", "cancelled"), [], id="no annotation"),
        pytest.param(_job(3, "macos-latest", "cancelled", steps=4), [script.NOT_ACQUIRED], id="it had started"),
        pytest.param(_job(3, "macos-latest", "timed_out"), [script.NOT_ACQUIRED], id="timed out"),
        pytest.param(_job(3, "macos-latest", "failure"), [script.NOT_ACQUIRED], id="failed"),
    ],
)
def test_a_cancelled_job_is_re_run_only_when_github_says_no_runner_took_it(
    job: dict[str, Any], messages: list[str]
) -> None:
    gh = FakeGh(jobs=[*PASSED, job], annotations={3: messages})

    assert script.rerun(_env(), gh).startswith("left: Smoke (macos-latest) is red for another reason")
    assert gh.reruns() == []


@pytest.mark.parametrize("conclusion", ["success", "cancelled", "timed_out", "startup_failure"])
def test_a_run_that_did_not_end_failure_is_left_alone(conclusion: str) -> None:
    gh = FakeGh(run=_run(conclusion=conclusion))

    assert script.rerun(_env(), gh).startswith("left: the run ended")
    assert gh.reruns() == []


def test_a_failed_run_with_no_red_job_is_left_alone() -> None:
    gh = FakeGh(jobs=PASSED)

    assert script.rerun(_env(), gh) == "left: no job is red"
    assert gh.reruns() == []


def test_the_third_attempt_is_the_last_one_and_the_second_is_still_re_run() -> None:
    assert script.MAX_ATTEMPTS == 3
    assert script.rerun(_env(RUN_ATTEMPT="2"), FakeGh(run=_run(run_attempt=2))).startswith("re-ran")

    gh = FakeGh(run=_run(run_attempt=3))
    assert script.rerun(_env(RUN_ATTEMPT="3"), gh).startswith("left: attempt 3 of 3")
    assert gh.reruns() == []


@pytest.mark.parametrize(
    "run", [_run(run_attempt=2), _run(status="in_progress"), _run(status="queued")], ids=["re-run", "running", "queued"]
)
def test_an_attempt_someone_already_re_ran_is_left_alone(run: dict[str, Any]) -> None:
    gh = FakeGh(run=run)

    assert script.rerun(_env(), gh).startswith("left: attempt 1 is no longer the latest")
    assert gh.reruns() == []


def test_a_superseded_run_is_not_re_run_because_it_would_cancel_the_newer_one() -> None:
    newer = _run(id=RUN_ID + 10, conclusion="success", created_at=AFTER)
    gh = FakeGh(others=[newer, _run()])

    assert script.rerun(_env(), gh) == "left: a newer smoke run of the same branch exists; read that one"
    assert gh.reruns() == []
    (listing,) = [c for c in gh.calls if c[4].endswith("/runs") and "workflows" in c[4]]
    assert listing[5::2] == ["-f"] * 5
    assert listing[6::2] == [
        "branch=fix/402-history",
        "event=pull_request",
        f"created=>={CREATED_AT}",
        "per_page=100",
        "page=1",
    ]


@pytest.mark.parametrize(
    "other",
    [
        pytest.param(_run(id=RUN_ID - 10, created_at=BEFORE), id="an older run"),
        pytest.param(_later(event="push"), id="the push run of the same commit"),
        pytest.param(_later(head_repository={"full_name": "fork/ontolint"}), id="a fork's same branch"),
        pytest.param(_later(head_branch="other"), id="another branch"),
        pytest.param(_later(event="push", created_at=None), id="another group's time is not read"),
    ],
)
def test_a_run_of_another_concurrency_group_or_an_older_one_does_not_supersede(other: dict[str, Any]) -> None:
    assert script.rerun(_env(), FakeGh(others=[other, _run()])).startswith("re-ran")


@pytest.mark.parametrize(
    ("other_id", "created_at", "supersedes"),
    [
        pytest.param(RUN_ID - 10, AFTER, True, id="created later with a smaller id"),
        pytest.param(RUN_ID + 10, BEFORE, False, id="created earlier with a larger id"),
        pytest.param(RUN_ID + 1, CREATED_AT, True, id="the same second and a larger id"),
        pytest.param(RUN_ID - 1, CREATED_AT, False, id="the same second and a smaller id"),
    ],
)
def test_the_run_created_later_supersedes_and_the_id_only_breaks_a_tie(
    other_id: int, created_at: str, supersedes: bool
) -> None:
    gh = FakeGh(others=[_run(), _run(id=other_id, created_at=created_at)])

    assert script.rerun(_env(), gh).startswith("left: a newer smoke run" if supersedes else "re-ran")
    assert len(gh.reruns()) == (0 if supersedes else 1)


def test_an_older_commit_someone_re_ran_later_does_not_supersede() -> None:
    """GitHub keeps ``created_at`` on a re-run and moves ``run_started_at``; the newest push is the one to test."""
    re_run = _run(id=RUN_ID - 10, created_at=BEFORE, run_started_at="2026-12-25T08:00:00Z", run_attempt=2)

    assert script.rerun(_env(), FakeGh(others=[re_run, _run()])).startswith("re-ran")


@pytest.mark.parametrize("position", [0, 98, 99, 100, 101, 250])
def test_a_newer_run_is_found_wherever_the_pages_put_it(position: int) -> None:
    """Places 99 and 100 are the last of the first page and the first of the second."""
    others = [_run(), *(_later(head_repository={"full_name": "fork/ontolint"}) for _ in range(250))]
    others.insert(position, _later(id=RUN_ID + 20))
    gh = FakeGh(others=others)

    assert script.rerun(_env(), gh).startswith("left: a newer smoke run")
    assert len(_listings(gh)) == position // 100 + 1
    assert gh.reruns() == []


@pytest.mark.parametrize(("listed", "pages"), [(1, 2), (99, 2), (100, 2), (101, 3), (999, 10)])
def test_every_page_is_read_before_the_run_is_called_the_newest(listed: int, pages: int) -> None:
    """The run itself comes last, so a loop that stops early does not see it either."""
    gh = FakeGh(others=[*(_later(event="push") for _ in range(listed - 1)), _run()])

    if listed == 999:  # the tenth page is not empty, and GitHub gives no eleventh
        with pytest.raises(script.RefusedInput, match="page 10, GitHub's last, still lists"):
            script.rerun(_env(), gh)
        assert gh.reruns() == []
    else:
        assert script.rerun(_env(), gh).startswith("re-ran")
    assert [listing[-1] for listing in _listings(gh)] == [f"page={n}" for n in range(1, pages + 1)]


def _listings(gh: FakeGh) -> list[list[str]]:
    return [c for c in gh.calls if c[4].endswith("/smoke.yml/runs")]


# --- refusals and errors ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "overrides",
    [
        {"GH_REPO": "octo"},
        {"GH_REPO": "octo/onto lint"},
        {"RUN_ID": "12x"},
        {"RUN_ID": "0"},
        {"RUN_ATTEMPT": ""},
        {"RUN_ATTEMPT": "1; true"},
    ],
)
def test_a_value_that_is_not_what_github_sends_is_refused_before_any_call(overrides: dict[str, str]) -> None:
    gh = FakeGh()

    with pytest.raises(script.RefusedInput):
        script.rerun(_env(**overrides), gh)
    assert gh.calls == []


def test_a_run_of_another_workflow_is_refused_and_not_re_run() -> None:
    gh = FakeGh(run=_run(path=".github/workflows/ci.yml"))

    with pytest.raises(script.RefusedInput, match="ci.yml"):
        script.rerun(_env(), gh)
    assert gh.reruns() == []


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        1766570400,
        "2026-12-24",
        "2026-12-24T10:00:00",
        "2026-12-24T10:00:00+00:00",
        "2026-12-24 10:00:00Z",
        "2026-12-24T10:00:00Z\n",
        "2026-13-24T10:00:00Z",
        "yesterday",
    ],
)
@pytest.mark.parametrize("whose", ["the run", "another run"])
def test_a_time_that_is_not_what_github_sends_is_refused_and_not_guessed(whose: str, value: object) -> None:
    run = _run(created_at=value if whose == "the run" else CREATED_AT)
    gh = FakeGh(run=run, others=[run, _run(id=RUN_ID - 10, created_at=value)])

    with pytest.raises(script.RefusedInput, match="created_at of run"):
        script.rerun(_env(), gh)
    assert gh.reruns() == []


def test_a_run_without_a_time_is_refused() -> None:
    run = _run()
    del run["created_at"]

    with pytest.raises(script.RefusedInput, match=f"created_at of run {RUN_ID} .*None"):
        script.rerun(_env(), FakeGh(run=run))


@pytest.mark.parametrize("others", [[], [_run(id=RUN_ID - 10, created_at=BEFORE)]])
def test_a_list_without_the_run_itself_does_not_show_that_it_is_the_newest(others: list[dict[str, Any]]) -> None:
    gh = FakeGh(others=others)

    with pytest.raises(script.RefusedInput, match="does not hold that run"):
        script.rerun(_env(), gh)
    assert gh.reruns() == []


def test_main_exits_zero_for_a_re_run_and_for_a_run_left_alone_and_two_for_a_refusal(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert script.main([], _env(), FakeGh()) == 0
    assert script.main([], _env(), FakeGh(jobs=PASSED)) == 0
    assert script.main([], _env(RUN_ID="x"), FakeGh()) == 2
    assert script.main(["extra"], _env(), FakeGh()) == 2
    out = capsys.readouterr()
    assert out.out.splitlines() == ["re-ran: Smoke (macos-latest)", "left: no job is red"]
    assert "refused: RUN_ID" in out.err and "usage:" in out.err


@pytest.mark.parametrize("failing", ["rerun-failed-jobs", "/annotations", "/jobs", "/smoke.yml/runs"])
def test_a_failed_gh_call_fails_the_job(failing: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert script.main([], _env(), FakeGh(fail=failing)) == 1
    assert failing in capsys.readouterr().err


def test_the_default_gh_runner_returns_what_gh_printed_and_reports_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.update(argv=argv, **kwargs)
        return subprocess.CompletedProcess(argv, 0, stdout="out", stderr="")

    monkeypatch.setattr(script.subprocess, "run", fake_run)
    assert script.run_gh(("gh", "api", "x")) == "out"
    assert seen["argv"] == ["gh", "api", "x"] and seen["check"] is False and seen["capture_output"] is True

    def failing_run(argv: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="boom")

    monkeypatch.setattr(script.subprocess, "run", failing_run)
    with pytest.raises(script.GhError, match="boom"):
        script.run_gh(["gh", "api", "x"])


# --- the workflow -----------------------------------------------------------------------------------------------------


def _workflow(path: Path) -> dict[Any, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_it_listens_to_the_end_of_the_smoke_workflow_by_its_name() -> None:
    triggers = _workflow(RERUN)[True]  # YAML 1.1 reads the key `on` as True

    assert triggers == {
        "workflow_run": {"workflows": [_workflow(WORKFLOWS / "smoke.yml")["name"]], "types": ["completed"]}
    }
    assert script.WORKFLOW == ".github/workflows/smoke.yml"


def test_it_grants_nothing_at_the_top_and_actions_write_to_its_one_job_only() -> None:
    workflow = _workflow(RERUN)
    (job,) = workflow["jobs"].values()

    assert workflow["permissions"] == {}
    assert job["permissions"] == {"actions": "write", "checks": "read", "contents": "read"}, "annotations need checks"
    assert job["if"] == "github.event.workflow_run.conclusion == 'failure'"
    assert job["timeout-minutes"] <= 5


def test_no_other_workflow_may_re_run_or_cancel_runs() -> None:
    for path in WORKFLOWS.glob("*.yml"):
        grants = re.findall(r"^\s*actions: (\w+)", path.read_text(encoding="utf-8"), re.MULTILINE)
        assert "write" not in grants or path == RERUN, f"{path.name} must not write actions"


def test_it_runs_the_tested_script_with_the_run_from_the_environment_and_not_the_runs_code() -> None:
    (job,) = _workflow(RERUN)["jobs"].values()
    checkout, step = job["steps"]

    assert checkout["with"] == {"persist-credentials": False}, "the default branch, never the run's head"
    assert step["run"] == "python3 scripts/rerun_starved_smoke.py", "no expression in the command line"
    assert step["env"] == {
        "GH_REPO": "${{ github.repository }}",
        "GH_TOKEN": "${{ secrets.GITHUB_TOKEN }}",
        "RUN_ID": "${{ github.event.workflow_run.id }}",
        "RUN_ATTEMPT": "${{ github.event.workflow_run.run_attempt }}",
    }


def test_the_schedule_page_says_a_starved_job_is_re_run_and_when_a_person_still_has_to() -> None:
    page = (ROOT / "docs" / "ci-schedule.md").read_text(encoding="utf-8")
    section = page[page.index("### A smoke job that never got a runner") :]

    assert "`smoke-rerun.yml`" in section
    assert f"attempt {script.MAX_ATTEMPTS}" in section
