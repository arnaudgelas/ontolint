"""The watchdog that dumps and ends a hung mutation job signals the job's own processes and no others (#357)."""

from __future__ import annotations

import importlib.util
import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).parent.parent
SCRIPTS = REPO / ".github" / "scripts"


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("mutation_watchdog", SCRIPTS / "mutation_watchdog.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


watchdog = _load()

LISTING = textwrap.dedent(
    """\
      1     0 /sbin/init
    100     1 bash -e step.sh
    200   100 uv run pytest -p no:randomly
    201   200 /home/runner/work/.venv/bin/python -m pytest --gremlins
    202   201 /home/runner/work/.venv/bin/python -c import multiprocessing.spawn
    300   100 python3 .github/scripts/mutation_watchdog.py mutation.log
    400     1 /usr/bin/python3 -m pytest somebody-elses-tests
    garbage
    """
)


def test_a_log_is_idle_only_after_the_limit() -> None:
    assert not watchdog.is_idle(100.0, 159.0, 60.0)
    assert watchdog.is_idle(100.0, 160.0, 60.0)


def test_only_python_processes_below_the_root_are_chosen_and_the_watchdog_is_left_out() -> None:
    pythons, pytests = watchdog.python_processes(LISTING, root=100, exclude=300)
    assert pythons == [201, 202]
    assert pytests == [201]  # 400 is another job's: it is not below the root


def test_the_dump_hook_registers_sigusr1() -> None:
    code = "import os, signal; os.kill(os.getpid(), signal.SIGUSR1); print('alive')"
    env = {**os.environ, "PYTHONPATH": str(SCRIPTS / "hang_dump")}
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=False)  # noqa: S603
    assert done.returncode == 0
    assert "alive" in done.stdout
    assert "most recent call first" in done.stderr


def test_a_silent_job_gets_a_stack_dump_and_its_pytest_is_ended(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "mutation.log"
    log.write_text("Progress 1/1\n", encoding="utf-8")
    victim = tmp_path / "hang_pytest.py"
    victim.write_text("import time\nwhile True:\n    time.sleep(0.1)\n", encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(SCRIPTS / "hang_dump")}
    with log.open("ab") as out:
        # A child of this test process, which is the root: nothing else on the machine is below it.
        child = subprocess.Popen([sys.executable, str(victim), "pytest"], env=env, stderr=out)  # noqa: S603
    try:
        time.sleep(0.5)
        monkeypatch.setattr(watchdog, "DUMP_WAIT_SECONDS", 1)
        assert watchdog.watch(log, idle_seconds=1, root=os.getpid(), poll=0.2) == 0
        assert child.wait(timeout=10) == -signal.SIGTERM
    finally:
        child.kill()
    assert "hang_pytest.py" in log.read_text(encoding="utf-8")
