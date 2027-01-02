"""The mutation job takes a narrowed target safely, supervises its command and always uploads (#151, #71, #357); the
ROBOT job runs on the pull requests that can change what it tests, with read access only (#511)."""

# ruff: noqa: PLR2004

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).parent.parent
WORKFLOW = (Path(__file__).parent.parent / ".github" / "workflows" / "validation.yml").read_text(encoding="utf-8")
PARSED = yaml.safe_load(WORKFLOW)
STEPS: list[dict[str, Any]] = PARSED["jobs"]["mutation"]["steps"]


def _step(name: str) -> dict[str, Any]:
    return next(step for step in STEPS if step.get("name") == name)


def test_every_step_of_the_mutation_job_has_its_own_name() -> None:
    """``_step`` and ``_position`` look a step up by name; a duplicate would make them answer for the first one."""
    names = [step.get("name") for step in STEPS]
    assert None not in names
    assert len(names) == len(set(names))


def test_the_job_timeout_is_the_one_the_schedule_page_states() -> None:
    """The headroom over a measured run is not pinned here: ``test_ci_schedule`` ties ``timeout-minutes`` to the row of
    ``docs/ci-schedule.md`` (#317, which dropped a copy of the measured run time that went stale)."""
    assert isinstance(PARSED["jobs"]["mutation"]["timeout-minutes"], int)


def test_a_run_on_main_is_never_cancelled_by_the_next_one_but_a_pull_request_s_is() -> None:
    """#478 raised the mutation job to 300 minutes.  With ``cancel-in-progress: true`` a dispatch on main while the
    Monday run (or another dispatch) was running cancelled it, so that hours of mutants gave no report.  Only a pull
    request's run is replaced; main has no push trigger, so a merge never starts, nor cancels, a run."""
    triggers = PARSED.get("on", PARSED.get(True))  # YAML 1.1 reads the key `on` as True
    assert "push" not in triggers, "a push to main would start a run in the group of the running mutation job"
    concurrency = PARSED["concurrency"]
    assert concurrency["group"] == "${{ github.workflow }}-${{ github.ref }}"
    assert concurrency["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}"


def _position(name: str) -> int:
    return [step.get("name") for step in STEPS].index(name)


def _strings(node: object) -> Iterator[str]:
    """Every string in a parsed workflow, keys included."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for key, value in node.items():
            yield from _strings(key)
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)


def test_the_dispatch_takes_a_paths_input_that_defaults_to_the_whole_scope() -> None:
    triggers = PARSED.get("on", PARSED.get(True))  # YAML 1.1 reads the key `on` as True
    assert triggers["workflow_dispatch"]["inputs"]["paths"]["default"] == ""


def test_the_targets_are_checked_after_the_checkout_and_before_anything_is_installed() -> None:
    assert _position("Check out repository") < _position("Check the mutation targets") < _position("Set up uv")
    assert _step("Check the mutation targets")["run"].strip() == "python3 .github/scripts/mutation_targets.py"


def test_the_paths_input_reaches_the_script_and_the_command_only_by_the_environment() -> None:
    # Nothing but one environment value mentions the input, so no script interpolates what a dispatcher typed.
    mentions = [text for text in _strings(PARSED) if "inputs.paths" in text]
    assert mentions == ["${{ inputs.paths }}"]
    assert PARSED["jobs"]["mutation"]["env"]["MUTATION_PATHS"] == "${{ inputs.paths }}"


def test_the_narrowed_targets_are_passed_to_gremlins() -> None:
    """Without the flag a narrowed dispatch silently runs the whole scope, which takes three hours (#295)."""
    assert '--gremlin-targets="$MUTATION_PATHS"' in _step("Run mutation tests")["run"]


def test_the_reports_are_uploaded_whatever_the_outcome() -> None:
    assert _step("Upload mutation reports")["if"] == "always()"


def test_the_supervisor_runs_pytest_and_its_timeout_status_is_reported_first() -> None:
    step = _step("Run mutation tests")["run"]
    assert "python3 .github/scripts/mutation_watchdog.py mutation.log 0 -- \\\n" in step
    assert "uv run pytest" in step
    assert "tee" not in step
    policy = _step("Enforce mutation policy")["run"]
    assert policy.index('"$PYTEST_STATUS" = 124') < policy.index("mutation_gate.py")


FAKE_PYTEST = """\
import subprocess, sys, time
worker = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], start_new_session=True)
time.sleep(0.5)
open("worker.pid", "w").write(str(worker.pid))
print("Progress 1/1", flush=True)
time.sleep(600)
"""


def _gone(pid: int, seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.05)
    return False


@pytest.mark.skipif(sys.platform == "win32", reason="the step runs in bash on a Linux runner")
def test_a_cancelled_step_passes_the_signal_to_the_supervisor_and_records_its_status(tmp_path: Path) -> None:
    """The runner signals the step's shell, not the supervisor: the shell forwards it (review of #360)."""
    script = _step("Run mutation tests")["run"]
    (tmp_path / "step.sh").write_text(script, encoding="utf-8")
    (tmp_path / ".github").symlink_to(REPO / ".github")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "fake_pytest.py").write_text(FAKE_PYTEST, encoding="utf-8")
    uv = bin_dir / "uv"  # stands for `uv run pytest ...`
    uv.write_text(f'#!/bin/sh\nexec "{sys.executable}" fake_pytest.py\n', encoding="utf-8")
    uv.chmod(0o755)
    env = {
        **os.environ,
        "PATH": os.pathsep.join((str(bin_dir), str(Path(sys.executable).parent), os.environ["PATH"])),
        "GITHUB_ENV": str(tmp_path / "github_env"),
        "MUTATION_PATHS": "",
        "GITHUB_RUN_ID": "4711",
        "GITHUB_RUN_ATTEMPT": "2",
        "GITHUB_SHA": "0123abc",
    }
    shell = subprocess.Popen(  # noqa: S603
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "step.sh"],  # noqa: S607 -- GitHub's bash shell
        cwd=tmp_path,
        env=env,
        stdout=subprocess.DEVNULL,
    )
    pidfile = tmp_path / "worker.pid"
    try:
        deadline = time.monotonic() + 8
        while not (pidfile.exists() and pidfile.read_text()) and time.monotonic() < deadline:
            time.sleep(0.05)
        worker = int(pidfile.read_text())
        shell.send_signal(signal.SIGTERM)
        assert shell.wait(8) == 0  # it records the status; the policy step judges it
    finally:
        shell.kill()
        shell.wait()
    assert (tmp_path / "github_env").read_text(encoding="utf-8") == f"PYTEST_STATUS={128 + signal.SIGTERM}\n"
    assert _gone(worker)
    log = (tmp_path / "mutation.log").read_text(encoding="utf-8")
    assert "the supervisor got SIGTERM" in log
    assert log.endswith(
        "\nmutation run: 4711 attempt 2 commit 0123abc\nmutation scope: full\n"
        f"mutation command exit status: {128 + signal.SIGTERM}\n"
    )
    assert "\n\nmutation run:" in log, "a record boundary, whatever the command's last line ended with"


def test_the_policy_step_names_the_status_it_judged_first() -> None:
    first = _step("Enforce mutation policy")["run"].splitlines()[0].strip()
    assert first == 'echo "mutation policy judged exit status: $PYTEST_STATUS"'  # scripts/mutation_runs.py reads it


# --- the ROBOT job on a pull request (#511) ---------------------------------------------------------------------------

ROBOT: dict[str, Any] = PARSED["jobs"]["robot-image"]
TRIGGERS: dict[str, Any] = PARSED.get("on", PARSED.get(True))  # YAML 1.1 reads the key `on` as True
PATHS: list[str] = TRIGGERS["pull_request"]["paths"]


def _watched(path: str) -> bool:
    return any(path == item or (item.endswith("/**") and path.startswith(item[:-2])) for item in PATHS)


def test_the_robot_job_runs_on_every_pull_request_that_changes_a_watched_file() -> None:
    """It waited for a label the repository did not have, so it was skipped on each pull request it was meant for."""
    assert "if" not in ROBOT, "the paths filter is the only gate: no label, no other condition"
    assert not [step["name"] for step in ROBOT["steps"] if "pull_request" in str(step.get("if"))]
    assert set(TRIGGERS["pull_request"]) == {"branches", "paths"}, "the default types: opened, synchronize, reopened"
    assert PARSED["jobs"]["mutation"]["if"] == "github.event_name != 'pull_request'", "hours long: never there"


def test_every_watched_path_exists() -> None:
    for item in PATHS:
        target = REPO / item.removesuffix("/**")
        assert target.is_dir() if item.endswith("/**") else target.is_file(), item
        assert "*" not in item.removesuffix("/**"), f"{item}: _watched reads only a file or a whole directory"


def test_the_watched_paths_hold_what_the_robot_job_runs() -> None:
    """Read from the job's commands: a test file added to a step and not to ``paths`` fails here."""
    commands = "\n".join(step.get("run", "") for step in ROBOT["steps"])
    tests = sorted(set(re.findall(r"\btests/\w+\.py\b", commands)))
    assert len(tests) >= 3
    sources = "\n".join((REPO / path).read_text(encoding="utf-8") for path in tests)
    scripts = {path.stem for path in (REPO / "scripts").glob("*.py") if f'"{path.name}"' in sources}
    assert "robot_fixtures" in scripts
    for name in sorted(scripts):  # and the sibling scripts those import
        text = (REPO / "scripts" / f"{name}.py").read_text(encoding="utf-8")
        scripts |= {m for m in re.findall(r"^import (\w+)", text, re.MULTILINE) if (REPO / f"scripts/{m}.py").is_file()}

    assert 'docker build --tag "$ROBOT_IMAGE" docker/robot' in commands
    needed = [
        "docker/robot/Dockerfile",
        ".github/workflows/validation.yml",
        "src/ontolint/adapters/robot.py",
        "tests/fixtures/robot/expected.json",
        *tests,
        *(f"scripts/{name}.py" for name in sorted(scripts)),
    ]
    assert [path for path in needed if not _watched(path)] == []


def test_a_file_of_mutation_testing_alone_does_not_start_the_robot_job() -> None:
    mutation = [*sorted((REPO / ".github" / "scripts").rglob("*.py")), *sorted((REPO / "docs").glob("mutation-*.md"))]
    assert len(mutation) >= 4
    assert [path for path in mutation if _watched(path.relative_to(REPO).as_posix())] == []


def test_a_pull_request_from_a_fork_gets_no_secret_and_no_write_permission() -> None:
    """The job runs the pull request's own Dockerfile and tests, so it may hold nothing worth taking."""
    assert "pull_request_target" not in TRIGGERS and "workflow_run" not in TRIGGERS
    assert PARSED["permissions"] == {"contents": "read"}
    assert "permissions" not in ROBOT
    assert not [text for text in _strings([PARSED["env"], ROBOT]) if re.search(r"\bsecrets\b|github\.token", text)]
    checkout = ROBOT["steps"][0]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"] == {"persist-credentials": False}
