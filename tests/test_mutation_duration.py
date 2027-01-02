"""The mutation job says how near it came to its time limit, and warns above 80% of it (#453)."""

# ruff: noqa: PLR2004

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

REPO = Path(__file__).parent.parent
SCRIPT = REPO / ".github" / "scripts" / "mutation_duration.py"
WORKFLOW = (REPO / ".github" / "workflows" / "validation.yml").read_text(encoding="utf-8")
JOB: dict[str, Any] = yaml.safe_load(WORKFLOW)["jobs"]["mutation"]


def _duration() -> ModuleType:
    path = REPO / ".github" / "scripts" / "mutation_duration.py"
    spec = importlib.util.spec_from_file_location("mutation_duration", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _runs() -> ModuleType:
    path = REPO / "scripts" / "mutation_runs.py"
    spec = importlib.util.spec_from_file_location("mutation_runs_of_durations", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["mutation_runs_of_durations"] = module
    spec.loader.exec_module(module)
    return module


script = _duration()
runs = _runs()


def _step(name: str) -> dict[str, Any]:
    return next(step for step in JOB["steps"] if step["name"] == name)


WARN = _step("Warn when the mutation tests came near the time limit")


def test_the_limit_is_the_time_limit_of_the_mutation_job() -> None:
    assert script.job_limit(WORKFLOW) == JOB["timeout-minutes"]


def test_the_limit_of_another_job_or_step_is_not_read_for_the_mutation_job() -> None:
    text = (
        "jobs:\n  other:\n    timeout-minutes: 20\n\n  mutation:\n    # why\n\n  # a comment\n"
        "    timeout-minutes: 160  # minutes\n    steps:\n      - run: x\n        timeout-minutes: 7\n"
        "  last:\n    timeout-minutes: 10\n"
    )
    assert script.job_limit(text) == 160
    for other in (text.replace("160", "${{ matrix.limit }}"), text.replace("  mutation:", "  mutations:"), ""):
        with pytest.raises(ValueError, match="no whole timeout-minutes in the job 'mutation'"):
            script.job_limit(other)


@pytest.mark.parametrize(
    ("minutes", "limit", "said"),
    [
        (240, 300, '"Run mutation tests" lasted 240.0 minutes, 80% of the 300 minute limit of the job'),
        (104.4, 160, '"Run mutation tests" lasted 104.4 minutes, 65% of the 160 minute limit of the job'),
    ],
)
def test_a_run_within_80_percent_says_its_time_without_a_warning(minutes: float, limit: int, said: str) -> None:
    for status in ("0", "1"):  # mutants that survive, or a limit on pardons, are the gate's to judge
        assert script.line(minutes * 60, limit, "success", status) == said


@pytest.mark.parametrize(("minutes", "limit"), [(240.1, 300), (128.1, 160), (144.1, 180)])
def test_a_run_above_80_percent_of_the_limit_warns_and_names_the_time(minutes: float, limit: int) -> None:
    said = script.line(minutes * 60, limit, "success", "0")
    assert said.startswith(f'::warning::"Run mutation tests" lasted {minutes} minutes, 80% of the {limit} minute limit')
    assert "above 80%, the next run may be cut" in said and "run to its end" not in said


@pytest.mark.parametrize(
    ("outcome", "status", "why"),
    [
        ("cancelled", "", "cancelled"),
        ("cancelled", "130", "cancelled"),
        ("failure", "", "failure"),
        ("success", "124", "exit status 124"),
        ("success", "2", "exit status 2"),
        ("success", "", "exit status unknown"),
    ],
)
def test_a_step_that_did_not_run_to_its_end_warns_however_short_it_was(outcome: str, status: str, why: str) -> None:
    said = script.line(60, 300, outcome, status)
    assert said.startswith(
        '::warning::"Run mutation tests" lasted 1.0 minutes, 0% of the 300 minute limit of the job; '
    )
    assert said.endswith(f"it did not run to its end ({why})")


def test_a_step_the_limit_cut_gives_both_reasons() -> None:
    said = script.line(299 * 60, 300, "cancelled", "130")
    assert "it did not run to its end (cancelled); above 80%" in said


def _run(cwd: Path, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 -- the checked-in script
        [sys.executable, "-I", str(SCRIPT)],
        cwd=cwd,
        env={"PATH": os.environ.get("PATH", ""), **env},
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_script_measures_from_the_noted_start_and_never_fails(tmp_path: Path) -> None:
    limit = JOB["timeout-minutes"]
    long_ago = str(int(time.time()) - int(limit * 60 * 0.9))
    near = _run(REPO, MUTATION_STARTED=long_ago, STEP_OUTCOME="success", PYTEST_STATUS="0")
    assert near.returncode == 0 and near.stdout.startswith(f'::warning::"Run mutation tests" lasted {limit * 0.9:.1f}')
    for cwd, started in ((REPO, ""), (REPO, "soon"), (tmp_path, long_ago)):  # no start, no number, no workflow
        unread = _run(cwd, MUTATION_STARTED=started)
        assert unread.returncode == 0 and unread.stderr == ""
        assert unread.stdout.startswith("::warning::the time of the mutation tests was not measured: ")


def test_the_step_runs_whatever_the_tests_came_to_and_changes_no_result() -> None:
    names = [step["name"] for step in JOB["steps"]]
    at = names.index("Run mutation tests")
    assert names[at - 1] == "Note when the mutation tests start", "nothing else is timed"
    assert names[at + 1] == WARN["name"]
    assert WARN["if"] == "always() && env.MUTATION_STARTED != ''", "not when the job failed before the tests"
    assert WARN["continue-on-error"] is True
    assert WARN["env"] == {"STEP_OUTCOME": f"${{{{ steps.{_step('Run mutation tests')['id']}.outcome }}}}"}
    assert WARN["run"] == "python3 .github/scripts/mutation_duration.py"


@pytest.mark.skipif(sys.platform == "win32", reason="the step runs in bash on a Linux runner")
def test_the_start_is_noted_as_the_script_reads_it(tmp_path: Path) -> None:
    env = {**os.environ, "GITHUB_ENV": str(tmp_path / "env")}
    note = _step("Note when the mutation tests start")["run"]
    subprocess.run(["bash", "-e", "-c", note], env=env, check=True)  # noqa: S603, S607
    name, _, value = (tmp_path / "env").read_text(encoding="utf-8").strip().partition("=")
    assert name == "MUTATION_STARTED" and abs(time.time() - int(value)) < 60


def _job_log(*lines: str) -> str:
    return "".join(f"Mutation testing\tUNKNOWN STEP\t2027-01-04T08:00:00.0Z {line}\n" for line in lines)


@pytest.mark.parametrize("minutes", [100, 250])
def test_mutation_runs_prints_the_line_the_job_printed(minutes: int) -> None:
    said = script.line(minutes * 60, 300, "success", "0")
    printed = said.replace("::warning::", "##[warning]")  # as the runner writes the command in its log
    other = script.line(7 * 60, 300, "success", "0")  # printed by a failed test, in another step
    log = _job_log(other, f"##[group]Run {WARN['run']}", printed, "##[group]Run echo", other)
    figure = said.removeprefix("::warning::")
    assert runs.duration(log) == figure
    run = {"databaseId": 1, "headSha": "abcdef12"}
    table = runs.render([runs.read(runs.Evidence(run, None, log))])
    assert f"\nRun 1: {figure}.\n" in table


def test_a_run_before_the_step_existed_has_no_such_line() -> None:
    other = script.line(7 * 60, 300, "success", "0")
    for log in (None, "", _job_log(other), _job_log(f"##[group]Run {WARN['run']}", "nothing")):
        assert runs.duration(log) == ""
    assert "lasted" not in runs.render([runs.read(runs.Evidence({"databaseId": 1}, None, _job_log(other)))])
