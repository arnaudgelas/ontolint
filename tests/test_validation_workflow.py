"""The mutation job has the time it measured, takes a narrowed target safely, and always uploads (#151, #71)."""

# ruff: noqa: PLR2004

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).parent.parent
WORKFLOW = (Path(__file__).parent.parent / ".github" / "workflows" / "validation.yml").read_text(encoding="utf-8")
JOB = WORKFLOW[WORKFLOW.index("\n  mutation:") :]
TIMEOUT_MINUTES = int(re.search(r"timeout-minutes: (\d+)", JOB)[1])  # type: ignore[index]
# Run 46122669870 (3104 mutants): a 15 minute coverage pre-scan, 95 minutes of mutants, then about 9 minutes with no
# output. It was cut at 120 minutes, so a run needs 120 minutes at least, and the count of mutants only grows.
MEASURED_MINUTES = 120
HEADROOM = 1.5


def test_the_job_timeout_leaves_headroom_over_the_measured_run() -> None:
    assert TIMEOUT_MINUTES >= MEASURED_MINUTES * HEADROOM


def test_the_dispatch_takes_a_paths_input_that_defaults_to_the_whole_scope() -> None:
    inputs = WORKFLOW[WORKFLOW.index("  workflow_dispatch:") : WORKFLOW.index("  pull_request:")]
    assert re.search(r"\n      paths:\n(?:        .*\n)*?        default: \"\"", inputs)


def test_the_targets_are_checked_after_the_checkout_and_before_anything_is_installed() -> None:
    check = JOB.index("- name: Check the mutation targets")
    assert JOB.index("- name: Check out repository") < check < JOB.index("- name: Set up uv")
    assert "run: python3 .github/scripts/mutation_targets.py" in JOB[check : JOB.index("- name: Set up uv")]


def test_the_paths_input_reaches_the_script_and_the_command_only_by_the_environment() -> None:
    assert WORKFLOW.count("inputs.paths") == 1  # the env line below; no script interpolates it
    assert "MUTATION_PATHS: ${{ inputs.paths }}" in JOB


def test_the_narrowed_targets_are_passed_to_gremlins() -> None:
    assert '--gremlin-targets="$MUTATION_PATHS"' in JOB


def test_the_reports_are_uploaded_whatever_the_outcome() -> None:
    upload = JOB[JOB.index("- name: Upload mutation reports") :]
    assert re.match(r"- name: Upload mutation reports\n\s+if: always\(\)", upload)


def test_the_supervisor_runs_pytest_and_its_timeout_status_is_reported_first() -> None:
    step = JOB[JOB.index("- name: Run mutation tests") : JOB.index("- name: Enforce mutation policy")]
    assert "python3 .github/scripts/mutation_watchdog.py mutation.log 0 -- \\\n" in step
    assert "uv run pytest" in step
    assert "tee" not in step
    policy = JOB[JOB.index("- name: Enforce mutation policy") : JOB.index("- name: Upload mutation reports")]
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
    steps = yaml.safe_load(WORKFLOW)["jobs"]["mutation"]["steps"]
    script = next(step["run"] for step in steps if step.get("name") == "Run mutation tests")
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
    policy = JOB[JOB.index("- name: Enforce mutation policy") : JOB.index("- name: Upload mutation reports")]
    first = policy[policy.index("run: |") :].splitlines()[1].strip()
    assert first == 'echo "mutation policy judged exit status: $PYTEST_STATUS"'  # scripts/mutation_runs.py reads it
