"""A red or cancelled scheduled run opens, or comments on, one tracking issue (#306).

``.github/workflows/scheduled-failure.yml`` reacts to the end of each scheduled workflow and runs
``scripts/report_scheduled_failure.py``.  It is the only workflow that may write issues: the scheduled workflows stay
read-only, and these tests pin that, the list of workflows it watches, and what the script does with each outcome.
"""

# ruff: noqa: PLR2004

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
REPORTER = WORKFLOWS / "scheduled-failure.yml"
CRON = re.compile(r"^\s*- cron: ", re.MULTILINE)
NAME = re.compile(r"^name: (?P<name>.+)$", re.MULTILINE)

REPO = "octo/ontolint"
RUN_ID = "46122669870"
RUN_URL = f"https://github.com/{REPO}/actions/runs/{RUN_ID}"


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "report_scheduled_failure", ROOT / "scripts" / "report_scheduled_failure.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["report_scheduled_failure"] = module
    spec.loader.exec_module(module)
    return module


script = _script()


class FakeGh:
    """Stands in for the ``gh`` command: answers the issue listing and records every other call."""

    def __init__(self, open_issues: list[dict[str, Any]] | None = None, *, fail: str | None = None) -> None:
        self.open_issues = open_issues or []
        self.fail = fail
        self.calls: list[tuple[list[str], str | None]] = []

    def __call__(self, argv: list[str], *, input_text: str | None = None) -> str:
        self.calls.append((argv, input_text))
        if self.fail and argv[1:3] == self.fail.split():
            raise script.GhError(f"gh {self.fail} failed")
        if argv[1:3] == ["issue", "list"]:
            return json.dumps(self.open_issues)
        return ""

    def writes(self) -> list[tuple[list[str], str | None]]:
        return [c for c in self.calls if c[0][1:3] != ["issue", "list"]]


def _env(**overrides: str) -> dict[str, str]:
    env = {
        "GH_REPO": REPO,
        "RUN_WORKFLOW": "Validation",
        "RUN_CONCLUSION": "cancelled",
        "RUN_EVENT": "schedule",
        "RUN_URL": RUN_URL,
        "RUN_ID": RUN_ID,
        "RUN_SHA": "0123456789abcdef0123456789abcdef01234567",
    }
    env.update(overrides)
    return env


# --- what the script does ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "timed_out"])
def test_a_red_scheduled_run_with_no_open_issue_opens_one(conclusion: str) -> None:
    gh = FakeGh()

    assert script.report(_env(RUN_CONCLUSION=conclusion), gh) == "opened"

    ((argv, body),) = gh.writes()
    assert argv[:3] == ["gh", "issue", "create"]
    assert argv[argv.index("--title") + 1] == "Scheduled run failing: Validation"
    assert body is not None
    assert RUN_URL in body and conclusion in body and "docs/ci-schedule.md" in body


def test_a_second_red_run_comments_on_the_open_issue_instead_of_opening_another() -> None:
    gh = FakeGh([{"number": 41, "title": "Scheduled run failing: Validation"}])

    assert script.report(_env(), gh) == "commented"

    ((argv, body),) = gh.writes()
    assert argv[:4] == ["gh", "issue", "comment", "41"]
    assert body is not None and RUN_URL in body


def test_an_issue_of_another_workflow_or_a_similar_title_is_not_the_tracking_issue() -> None:
    gh = FakeGh(
        [
            {"number": 7, "title": "Scheduled run failing: Fuzz"},
            {"number": 8, "title": "Scheduled run failing: Validation extra"},
            {"number": 9, "title": "scheduled run failing: validation"},
            {"number": 10, "title": "Why does Validation fail?"},
        ]
    )

    assert script.report(_env(), gh) == "opened"


def test_the_lookup_lists_only_open_issues_so_a_closed_one_is_followed_by_a_new_one() -> None:
    gh = FakeGh()
    script.report(_env(), gh)

    listing = next(argv for argv, _ in gh.calls if argv[1:3] == ["issue", "list"])
    assert listing[listing.index("--state") + 1] == "open"
    assert int(listing[listing.index("--limit") + 1]) >= 200


@pytest.mark.parametrize("conclusion", ["success", "skipped", "neutral", "action_required", ""])
def test_a_run_that_did_not_go_red_reports_nothing(conclusion: str) -> None:
    gh = FakeGh()

    assert script.report(_env(RUN_CONCLUSION=conclusion), gh) == "ignored"
    assert gh.calls == []


@pytest.mark.parametrize("event", ["workflow_dispatch", "push", "pull_request", ""])
def test_a_run_a_person_started_reports_nothing(event: str) -> None:
    gh = FakeGh()

    assert script.report(_env(RUN_EVENT=event), gh) == "ignored"
    assert gh.calls == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"RUN_URL": "https://evil.example/octo/ontolint/actions/runs/1"},
        {"RUN_URL": f"https://github.com/other/repo/actions/runs/{RUN_ID}"},
        {"RUN_URL": f"{RUN_URL})\n\n[click](https://evil.example"},
        {"RUN_ID": "12; rm -rf"},
        {"RUN_SHA": "not-a-sha"},
        {"RUN_WORKFLOW": ""},
        {"RUN_WORKFLOW": "Fuzz\n@everyone"},
        {"GH_REPO": ""},
    ],
)
def test_a_value_that_is_not_what_github_sends_is_refused_and_nothing_is_written(overrides: dict[str, str]) -> None:
    gh = FakeGh()

    with pytest.raises(script.RefusedInput):
        script.report(_env(**overrides), gh)
    assert gh.writes() == []


def test_a_missing_value_is_refused() -> None:
    env = _env()
    del env["RUN_URL"]

    with pytest.raises(script.RefusedInput):
        script.report(env, FakeGh())


def test_a_failed_gh_call_is_an_error_for_the_job_not_a_silent_success() -> None:
    with pytest.raises(script.GhError):
        script.report(_env(), FakeGh(fail="issue create"))
    with pytest.raises(script.GhError):
        script.report(
            _env(), FakeGh([{"number": 3, "title": "Scheduled run failing: Validation"}], fail="issue comment")
        )
    with pytest.raises(script.GhError):
        script.report(_env(), FakeGh(fail="issue list"))


def test_main_exits_with_zero_for_a_report_and_for_an_ignored_run_and_with_two_for_a_refusal(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert script.main([], _env(RUN_CONCLUSION="success"), FakeGh()) == 0
    assert script.main([], _env(), FakeGh()) == 0
    assert "opened" in capsys.readouterr().out
    assert script.main([], _env(RUN_ID="x"), FakeGh()) == 2
    assert "RUN_ID" in capsys.readouterr().err


def test_main_exits_with_one_when_gh_fails(capsys: pytest.CaptureFixture[str]) -> None:
    assert script.main([], _env(), FakeGh(fail="issue create")) == 1
    assert "gh issue create failed" in capsys.readouterr().err


def test_the_default_gh_runner_passes_the_body_on_standard_input_and_reports_a_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    def fake_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.update(argv=argv, **kwargs)
        return subprocess.CompletedProcess(argv, 0, stdout="out", stderr="")

    monkeypatch.setattr(script.subprocess, "run", fake_run)
    assert script.run_gh(["gh", "issue", "create"], input_text="body") == "out"
    assert seen["input"] == "body" and seen["check"] is False and seen["capture_output"] is True

    def failing_run(argv: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="boom")

    monkeypatch.setattr(script.subprocess, "run", failing_run)
    with pytest.raises(script.GhError, match="boom"):
        script.run_gh(["gh", "issue", "list"])


# --- the workflow -----------------------------------------------------------------------------------------------------


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _scheduled_names() -> list[str]:
    return sorted(NAME.search(_text(p))["name"].strip() for p in WORKFLOWS.glob("*.yml") if CRON.search(_text(p)))  # type: ignore[index]


def _watched() -> list[str]:
    match = re.search(r"workflow_run:\n\s+workflows: \[(?P<names>[^\]]+)\]\n\s+types: \[completed\]", _text(REPORTER))
    assert match, "the reporter must listen to the end of workflows (types: [completed])"
    return sorted(n.strip().strip('"') for n in match["names"].split(","))


def test_the_reporter_watches_exactly_the_workflows_that_run_on_a_timer() -> None:
    assert _scheduled_names()  # there is something to watch
    assert _watched() == _scheduled_names()


def test_only_the_reporter_may_write_issues() -> None:
    for path in WORKFLOWS.glob("*.yml"):
        grants = re.findall(r"^\s*issues: (\w+)", _text(path), re.MULTILINE)
        if path == REPORTER:
            assert grants == ["write"], "one job, one grant"
        else:
            assert grants == [], f"{path.name} must not touch issues"


def test_the_scheduled_workflows_stay_read_only() -> None:
    for path in WORKFLOWS.glob("*.yml"):
        if CRON.search(_text(path)):
            assert re.search(r"^permissions:\n  contents: read\n", _text(path), re.MULTILINE), path.name


def test_the_reporter_grants_nothing_at_the_top_and_two_permissions_on_its_one_job() -> None:
    text = _text(REPORTER)

    assert re.search(r"^permissions: \{\}$", text, re.MULTILINE)
    assert len(re.findall(r"^  [\w-]+:\n    name: ", text, re.MULTILINE)) == 1, "one job"
    assert re.search(r"^    permissions:\n      contents: read\n      issues: write\n", text, re.MULTILINE)


def test_the_reporter_runs_only_for_a_red_scheduled_run() -> None:
    text = _text(REPORTER)
    condition = re.search(r"^    if: (?P<cond>.+)$", text, re.MULTILINE)

    assert condition
    assert "github.event.workflow_run.event == 'schedule'" in condition["cond"]
    for conclusion in ("failure", "cancelled", "timed_out"):
        assert f"github.event.workflow_run.conclusion == '{conclusion}'" in condition["cond"]


def test_no_expression_is_written_into_a_shell_command() -> None:
    text = _text(REPORTER)
    for block in re.findall(r"^\s+run: (?:\|\n(?:\s{10}.*\n)+|.*\n)", text, re.MULTILINE):
        assert "${{" not in block, "a value from the event goes through env:, never into the command line"


def test_the_event_values_reach_the_script_through_the_environment() -> None:
    text = _text(REPORTER)
    for name, source in (
        ("RUN_WORKFLOW", "github.event.workflow_run.name"),
        ("RUN_CONCLUSION", "github.event.workflow_run.conclusion"),
        ("RUN_EVENT", "github.event.workflow_run.event"),
        ("RUN_URL", "github.event.workflow_run.html_url"),
        ("RUN_ID", "github.event.workflow_run.id"),
        ("RUN_SHA", "github.event.workflow_run.head_sha"),
        ("GH_REPO", "github.repository"),
        ("GH_TOKEN", "secrets.GITHUB_TOKEN"),
    ):
        assert re.search(rf"^\s+{name}: \$\{{\{{ {re.escape(source)} \}}\}}$", text, re.MULTILINE), name


def test_the_reporter_does_not_check_out_the_code_of_the_run_it_reports() -> None:
    text = _text(REPORTER)

    assert "workflow_run.head_sha" not in text.split("steps:")[1].split("env:")[0]
    assert "ref:" not in text and "persist-credentials: false" in text


def test_the_reporter_serialises_the_reports_of_one_workflow() -> None:
    text = _text(REPORTER)

    assert re.search(
        r"concurrency:\n\s+group: .*github\.event\.workflow_run\.name.*\n\s+cancel-in-progress: false", text
    )


def test_every_action_the_reporter_uses_is_pinned_to_a_commit() -> None:
    uses = re.findall(r"^\s+uses: (\S+)", _text(REPORTER), re.MULTILINE)

    assert uses
    assert all(re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", u) for u in uses), uses


def test_the_reporter_runs_the_script_this_repository_tests() -> None:
    assert "python3 scripts/report_scheduled_failure.py" in _text(REPORTER)


def test_the_schedule_page_says_what_a_red_run_now_does() -> None:
    page = _text(ROOT / "docs" / "ci-schedule.md")

    assert "scheduled-failure.yml" in page
    assert "Scheduled run failing: " in page
