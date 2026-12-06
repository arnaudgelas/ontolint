"""The supervisor that dumps and ends a hung mutation job signals its own process group and no other (#357)."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from typing import Any

REPO = Path(__file__).parent.parent
SCRIPTS = REPO / ".github" / "scripts"


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("mutation_watchdog", SCRIPTS / "mutation_watchdog.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


watchdog = _load()

STATUS = 3
BUDGET = 8
FAST = {"poll": 0.2, "dump_wait": 1.0, "grace": 1.0, "drain": 2.0}


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _gone(pid: int, seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return False


def test_a_log_is_idle_only_after_the_limit() -> None:
    assert not watchdog.is_idle(100.0, 159.0, 60.0)
    assert watchdog.is_idle(100.0, 160.0, 60.0)


def test_the_dump_hook_registers_a_file_and_writes_the_stacks_there(tmp_path: Path) -> None:
    code = "import os, signal; os.kill(os.getpid(), signal.SIGUSR1); print('alive')"
    env = {**os.environ, "PYTHONPATH": str(SCRIPTS / "hang_dump"), "HANG_DUMP_DIR": str(tmp_path)}
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=False)  # noqa: S603
    assert done.returncode == 0
    assert "alive" in done.stdout
    (dump,) = tmp_path.glob("*.dump")
    assert "most recent call first" in dump.read_text(encoding="utf-8")


def test_the_hook_does_nothing_without_a_dump_directory() -> None:
    env = {k: v for k, v in os.environ.items() if k != "HANG_DUMP_DIR"}
    env["PYTHONPATH"] = str(SCRIPTS / "hang_dump")
    done = subprocess.run([sys.executable, "-c", "print('ok')"], env=env, capture_output=True, text=True, check=False)  # noqa: S603
    assert done.returncode == 0
    assert done.stdout.strip() == "ok"


def test_a_command_that_ends_is_passed_through_with_its_status(tmp_path: Path) -> None:
    log = tmp_path / "mutation.log"
    status = watchdog.supervise(log, [sys.executable, "-c", "print('Progress 1/1'); raise SystemExit(3)"], 60, **FAST)
    assert status == STATUS
    assert "Progress 1/1" in log.read_text(encoding="utf-8")


def test_a_writer_left_behind_by_a_finished_command_does_not_hold_the_step(tmp_path: Path) -> None:
    pidfile = tmp_path / "child.pid"
    code = textwrap.dedent(
        f"""\
        import subprocess, sys
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
        open({str(pidfile)!r}, "w").write(str(child.pid))
        print("parent done")
        """
    )
    started = time.monotonic()
    status = watchdog.supervise(tmp_path / "mutation.log", [sys.executable, "-c", code], 60, **FAST)
    assert status == 0
    assert time.monotonic() - started < BUDGET
    assert _gone(int(pidfile.read_text()))


def test_a_silent_command_gets_stacks_then_its_whole_group_is_ended_even_a_term_resistant_child(
    tmp_path: Path,
) -> None:
    log, pidfile = tmp_path / "mutation.log", tmp_path / "stubborn.pid"
    stubborn = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(600)"
    code = textwrap.dedent(
        f"""\
        import subprocess, sys, time
        child = subprocess.Popen([sys.executable, "-c", {stubborn!r}])
        open({str(pidfile)!r}, "w").write(str(child.pid))
        print("Progress 1/1", flush=True)
        while True:
            time.sleep(0.1)
        """
    )
    status = watchdog.supervise(log, [sys.executable, "-c", code], idle_seconds=1.5, **FAST)
    assert status == watchdog.TIMED_OUT
    text = log.read_text(encoding="utf-8")
    assert "Progress 1/1" in text
    assert "most recent call first" in text  # the parent registered the hook and dumped
    assert "no output for" in text
    assert _gone(int(pidfile.read_text()))  # the stubborn child was killed, not left holding the pipe


def test_a_process_outside_the_group_is_not_signalled(tmp_path: Path) -> None:
    bystander = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], start_new_session=True)  # noqa: S603
    try:
        code = "import time; print('x', flush=True); time.sleep(600)"
        assert (
            watchdog.supervise(tmp_path / "m.log", [sys.executable, "-c", code], idle_seconds=1, **FAST)
            == watchdog.TIMED_OUT
        )
        assert _alive(bystander.pid)
    finally:
        bystander.kill()
        bystander.wait()


def test_registered_ignores_files_of_processes_outside_the_group(tmp_path: Path) -> None:
    (tmp_path / f"{os.getpid()}.dump").write_text("", encoding="utf-8")
    (tmp_path / "notapid.dump").write_text("", encoding="utf-8")
    (tmp_path / "99999999.dump").write_text("", encoding="utf-8")
    assert watchdog.registered(tmp_path, os.getpgid(0)) == [os.getpid()]
    assert watchdog.registered(tmp_path, os.getpgid(0) + 1) == []
