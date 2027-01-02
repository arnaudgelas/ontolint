"""The mutation job takes a narrowed target safely, supervises its command and always uploads (#151, #71, #357)."""

# ruff: noqa: PLR2004

from __future__ import annotations

import os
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
    """The mutation jobs run for hours (#478).  With ``cancel-in-progress: true`` a dispatch on main while the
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
    # Only the environment of the jobs that read it mentions the input, so no script interpolates what was typed.
    mentions = [text for text in _strings(PARSED) if "inputs.paths" in text]
    assert set(mentions) == {"${{ inputs.paths }}"}
    given = [job for job in PARSED["jobs"].values() if "MUTATION_PATHS" in job.get("env", {})]
    assert given == [PARSED["jobs"]["mutation-plan"], PARSED["jobs"]["mutation"]] and len(mentions) == len(given)
    assert all(job["env"]["MUTATION_PATHS"] == "${{ inputs.paths }}" for job in given)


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
