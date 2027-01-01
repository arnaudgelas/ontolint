"""The supervisor that dumps and ends a hung mutation job signals what the command owns and nothing else (#357)."""

from __future__ import annotations

import errno
import importlib.util
import os
import re
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="the supervisor imports fcntl, and the mutation job runs on Linux"
)

REPO = Path(__file__).parent.parent
SCRIPTS = REPO / ".github" / "scripts"


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("mutation_watchdog", SCRIPTS / "mutation_watchdog.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


watchdog = None if sys.platform == "win32" else _load()  # not at collection on Windows, where fcntl does not exist

STATUS = 3
BUDGET = 30
"""How long a supervisor that does its job may take, here and in the waits for a child to get ready.  Each such
check guards against waiting for a command that sleeps 600 s, so 30 s is 20 times short of the failure and leaves a
busy machine room (#379: no wall-clock limit under 10 s outside ``assert_linear``)."""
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
    assert not (tmp_path / "starts").exists()  # the supervisor makes it: without one, nothing is recorded


def test_a_process_that_loaded_the_hook_ends_silently_under_warnings_as_errors(tmp_path: Path) -> None:
    """A file object kept open by the hook was reported at exit as a ResourceWarning, which fails any test that runs
    a child with ``-W error`` and expects an empty stderr (``test_module_entry``): the mutation job's pre-scan failed
    on a Python that reports it, and pytest-gremlins then ran no mutant (#365)."""
    env = {**os.environ, "PYTHONPATH": str(SCRIPTS / "hang_dump"), "HANG_DUMP_DIR": str(tmp_path)}
    done = subprocess.run(
        [sys.executable, "-W", "error", "-c", "pass"], env=env, capture_output=True, text=True, check=False
    )  # noqa: S603
    assert done.returncode == 0
    assert done.stderr == ""
    assert len(list(tmp_path.glob("*.dump"))) == 1  # registered all the same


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


def test_a_new_registration_moves_the_clock_of_the_silence_and_a_missing_one_does_not(tmp_path: Path) -> None:
    started, first, again, other, second = 10.0, 20.0, 30.0, 40.0, 50.0
    registrations = watchdog._Registrations(tmp_path, started)
    assert registrations.poll(first) == started  # nothing yet: the clock is the start
    (tmp_path / "123.dump").write_text("")
    assert registrations.poll(first) == first
    assert registrations.poll(again) == first  # the same file again is not a new process
    (tmp_path / "notes.dump").write_text("")  # not a pid: not a registration
    assert registrations.poll(other) == first
    (tmp_path / "124.dump").write_text("")
    assert registrations.poll(second) == second


def test_a_command_that_starts_a_new_process_every_so_often_is_not_silent(tmp_path: Path) -> None:
    """pytest-gremlins confirms each timed-out mutant in a new process and prints nothing meanwhile (#357, #299)."""
    code = textwrap.dedent(
        """\
        import subprocess, sys, time
        for _ in range(8):
            subprocess.run([sys.executable, "-c", "pass"], check=True)
            time.sleep(0.4)
        """
    )
    status = watchdog.supervise(tmp_path / "mutation.log", [sys.executable, "-c", code], idle_seconds=1.5, **FAST)
    assert status == 0


@pytest.mark.parametrize(
    ("argv", "active", "kind"),
    [
        (["{bootstrap}"], "cli_ab12_g001", "mutant"),
        (["{bootstrap}"], None, "unmutated"),
        (["{bootstrap}"], "", "unmutated"),
        (["-c", "pass"], "cli_ab12_g001", "other"),  # a process a test starts inherits the variable
        (["-c", "pass"], None, "other"),
        (["-c", "pass", "x", "{bootstrap}"], "cli_ab12_g001", "other"),  # named, not run
    ],
)
def test_the_hook_says_which_kind_of_process_started(
    tmp_path: Path, argv: list[str], active: str | None, kind: str
) -> None:
    bootstrap = tmp_path / "gremlin_bootstrap.py"
    bootstrap.write_text("")
    (tmp_path / "starts").touch()
    env = {k: v for k, v in os.environ.items() if k != "ACTIVE_GREMLIN"}
    env |= {"PYTHONPATH": str(SCRIPTS / "hang_dump"), "HANG_DUMP_DIR": str(tmp_path)}
    if active is not None:
        env["ACTIVE_GREMLIN"] = active
    before = time.monotonic()
    command = [sys.executable, *(a.format(bootstrap=bootstrap) for a in argv)]
    with subprocess.Popen(command, env=env, stderr=subprocess.PIPE) as started:  # noqa: S603
        assert started.communicate(timeout=BUDGET)[1] == b""
    assert started.returncode == 0
    found, pid, stamp = (tmp_path / "starts").read_text().split()
    assert found == kind
    assert int(pid) == started.pid
    assert before <= int(stamp) / 1e9 <= time.monotonic()  # the clock the supervisor compares it with


def _starts(tmp_path: Path, *lines: str) -> Path:
    (tmp_path / "starts").write_text("".join(f"{line}\n" for line in lines))
    return tmp_path


def test_only_what_started_after_the_last_output_and_before_the_end_is_counted(tmp_path: Path) -> None:
    _starts(
        tmp_path,
        "mutant 7 60000000000",  # at the last output: not after it
        "mutant 7 120000000000",
        "mutant 7 240000000000",  # the same pid again is another process
        "unmutated 8 180000000000",
        "other 9 600000000000",
        "other 9 660000000001",  # after the end
    )
    assert watchdog.started_since(tmp_path, 60.0, 660.0) == (
        "the command ended 10.0 min after its last output; started in between: "
        "2 mutant runs, 1 unmutated runs, 1 other processes; the first after 1.0 min, the last after 9.0 min"
    )
    assert watchdog.started_since(tmp_path, 700.0, 699.0) == (  # the last output was read just after the end
        "the command ended 0.0 min after its last output; nothing started in between"
    )


def test_a_count_that_misses_processes_says_so(tmp_path: Path) -> None:
    """A full disk, say, keeps the hook from writing a start: the smaller count must not look like a whole one."""
    _starts(tmp_path, "mutant 7 120000000000", "mutant 8", "unknown 9 120000000000", "mutant 10 soon", "")
    for pid in (7, 11, 12):
        (tmp_path / f"{pid}.dump").write_text("")
    said = watchdog.started_since(tmp_path, 60.0, 660.0)
    assert "1 mutant runs, 0 unmutated runs, 0 other processes" in said
    assert said.endswith("; incomplete: 6 starts of the run were not recorded")  # four lines, two dump files


def test_a_run_whose_gremlins_commands_are_not_recognized_says_so(tmp_path: Path) -> None:
    """A plugin that starts its test commands in another way would have them all counted as other processes."""
    warning = "; no test command of pytest-gremlins was recognized in the whole run"
    assert watchdog.started_since(_starts(tmp_path, "other 7 120000000000"), 60.0, 660.0).endswith(warning)
    for kind in ("mutant", "unmutated"):  # one before the last output is enough
        assert warning not in watchdog.started_since(_starts(tmp_path, f"{kind} 7 1"), 60.0, 660.0)


@pytest.mark.skipif(os.name == "posix" and os.geteuid() == 0, reason="root may write a read-only file")
def test_a_start_the_hook_cannot_write_is_missed_by_the_process_and_told_by_the_supervisor(tmp_path: Path) -> None:
    _starts(tmp_path).joinpath("starts").chmod(0o400)
    env = {**os.environ, "PYTHONPATH": str(SCRIPTS / "hang_dump"), "HANG_DUMP_DIR": str(tmp_path)}
    done = subprocess.run([sys.executable, "-c", ""], env=env, capture_output=True, text=True, check=True)  # noqa: S603
    assert done.stderr == ""
    assert "incomplete: 1 starts" in watchdog.started_since(tmp_path, 0.0, time.monotonic())


def test_processes_that_start_together_leave_whole_lines(tmp_path: Path) -> None:
    _starts(tmp_path)
    env = {**os.environ, "PYTHONPATH": str(SCRIPTS / "hang_dump"), "HANG_DUMP_DIR": str(tmp_path)}
    children = [subprocess.Popen([sys.executable, "-c", ""], env=env) for _ in range(24)]  # noqa: S603
    assert [child.wait(BUDGET) for child in children] == [0] * 24
    said = watchdog.started_since(tmp_path, 0.0, time.monotonic())
    assert "24 other processes" in said
    assert "incomplete" not in said


def test_a_count_that_cannot_be_read_is_said_and_raises_nothing(tmp_path: Path) -> None:
    written: list[bytes] = []

    class Output:
        write = staticmethod(written.append)

    watchdog._report_starts(Output(), "t", tmp_path, 0.0, 1.0)  # no starts file
    assert b"could not be read" in b"".join(written)


def test_each_run_has_a_token_of_its_own(tmp_path: Path) -> None:
    """A fixed one would be in every log a test prints, and so would tell nothing apart."""
    firsts = []
    for name in ("one.log", "two.log"):
        assert watchdog.supervise(tmp_path / name, [sys.executable, "-c", ""], 60, **FAST) == 0
        firsts.append((tmp_path / name).read_text(encoding="utf-8").splitlines()[0])
    assert all(re.fullmatch(r"mutation supervisor token: [0-9a-f]{16}", first) for first in firsts)
    assert firsts[0] != firsts[1]


CONFIRMING = """\
import os, subprocess, sys, time
print("Progress 1/1", end="", flush=True)
def run(active):
    env = {{k: v for k, v in os.environ.items() if k != "ACTIVE_GREMLIN"}} | active
    subprocess.run([sys.executable, {bootstrap!r}], env=env, check=True)
run({{"ACTIVE_GREMLIN": "a"}})
run({{"ACTIVE_GREMLIN": "b"}})
run({{}})
subprocess.run([sys.executable, "-c", "pass"], check=True)
open({ready!r}, "w").write("1")
{then}
"""
SAID = re.compile(r"mutation supervisor [0-9a-f]{16}: ")
STARTED = "started in between: 2 mutant runs, 1 unmutated runs, 1 other processes; the first after "


def _confirming(tmp_path: Path, then: str) -> tuple[list[str], Path]:
    bootstrap, ready = tmp_path / "gremlin_bootstrap.py", tmp_path / "ready"
    bootstrap.write_text("")
    code = CONFIRMING.format(bootstrap=str(bootstrap), ready=str(ready), then=then)
    return [sys.executable, "-c", code], ready


def test_a_run_ended_for_its_silence_says_what_started_in_it_before_the_stacks(tmp_path: Path) -> None:
    log = tmp_path / "mutation.log"
    command, _ = _confirming(tmp_path, "time.sleep(600)")
    assert watchdog.supervise(log, command, idle_seconds=3, **FAST) == watchdog.TIMED_OUT
    text = log.read_text(encoding="utf-8")
    assert STARTED in text
    assert len(SAID.findall(text)) == 1
    assert text.index(STARTED) < text.index("no output for")


def test_a_cancelled_run_says_what_started_in_its_silence(tmp_path: Path) -> None:
    log = tmp_path / "mutation.log"
    command, ready = _confirming(tmp_path, "time.sleep(600)")
    supervisor = [sys.executable, str(SCRIPTS / "mutation_watchdog.py"), str(log), "600", "--", *command]
    status, _ = _cancel_after_ready(supervisor, ready, [(0.0, signal.SIGINT)])
    assert status == 128 + signal.SIGINT
    text = log.read_text(encoding="utf-8")
    assert STARTED in text
    assert text.index(STARTED) < text.index("the supervisor got SIGINT")


def test_a_run_that_ends_by_itself_counts_from_the_last_thing_it_printed(tmp_path: Path) -> None:
    log = tmp_path / "mutation.log"
    command, _ = _confirming(tmp_path, "print('report')")
    assert watchdog.supervise(log, command, 60, **FAST) == 0
    text = log.read_text(encoding="utf-8")
    assert len(SAID.findall(text)) == 1
    token = text.splitlines()[0].removeprefix("mutation supervisor token: ")
    said = f"report\nmutation supervisor {token}: the command ended 0.0 min after its last output; nothing started"
    assert said in text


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


def test_only_a_live_process_that_holds_its_lock_is_registered(tmp_path: Path) -> None:
    env = {**os.environ, "PYTHONPATH": str(SCRIPTS / "hang_dump"), "HANG_DUMP_DIR": str(tmp_path)}
    live = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], env=env)  # noqa: S603
    try:
        deadline = time.monotonic() + BUDGET
        while live.pid not in watchdog.registered(tmp_path) and time.monotonic() < deadline:
            time.sleep(0.05)
        (tmp_path / f"{os.getpid()}.dump").write_text("", encoding="utf-8")  # alive, but never took the lock
        (tmp_path / "notapid.dump").write_text("", encoding="utf-8")
        assert watchdog.registered(tmp_path) == [live.pid]
    finally:
        live.kill()
        live.wait()
    assert watchdog.registered(tmp_path) == []  # the lock went with the process; its pid may be reused


def test_a_process_that_execs_into_another_program_is_no_longer_registered(tmp_path: Path) -> None:
    env = {**os.environ, "PYTHONPATH": str(SCRIPTS / "hang_dump"), "HANG_DUMP_DIR": str(tmp_path)}
    code = "import os, time; time.sleep(0.5); os.execv('/bin/sleep', ['sleep', '600'])"
    proc = subprocess.Popen([sys.executable, "-c", code], env=env)  # noqa: S603
    try:
        time.sleep(0.2)
        deadline = time.monotonic() + BUDGET
        while watchdog.registered(tmp_path) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert watchdog.registered(tmp_path) == []  # SIGUSR1 would kill sleep, so it must not be sent
        assert proc.poll() is None
    finally:
        proc.kill()
        proc.wait()


def test_a_hung_worker_started_by_gremlins_in_its_own_session_is_dumped_and_ended(tmp_path: Path) -> None:
    """The real launcher of pytest-gremlins: its test commands run in sessions of their own (review of #360)."""
    log, pidfile = tmp_path / "mutation.log", tmp_path / "worker.pid"
    worker = textwrap.dedent(
        f"""\
        import os, threading
        def stuck_in_the_gremlins_worker():
            threading.Event().wait()
        open({str(pidfile)!r}, "w").write(f"{{os.getpid()}} {{os.getsid(0)}}")
        stuck_in_the_gremlins_worker()
        """
    )
    code = textwrap.dedent(
        f"""\
        import os, sys
        from pytest_gremlins.process_tree import run_bounded, sigterm_cleanup
        print("Progress 1/1", flush=True)
        with sigterm_cleanup():
            run_bounded([sys.executable, "-c", {worker!r}], cwd=os.getcwd(), env=os.environ, timeout=600)
        """
    )
    status = watchdog.supervise(log, [sys.executable, "-c", code], idle_seconds=2, **FAST)
    assert status == watchdog.TIMED_OUT
    worker_pid, worker_session = map(int, pidfile.read_text().split())
    assert worker_session == worker_pid  # outside the supervised group, as gremlins starts its commands
    text = log.read_text(encoding="utf-8")
    assert f"--- stacks of process {worker_pid} ---" in text
    assert "stuck_in_the_gremlins_worker" in text
    assert _gone(worker_pid)


def _supervise_with_console(tmp_path: Path, console_fd: int, code: str) -> tuple[int, float]:
    started = time.monotonic()
    status = watchdog.supervise(
        tmp_path / "mutation.log", [sys.executable, "-c", code], idle_seconds=0.6, console_fd=console_fd, **FAST
    )
    return status, time.monotonic() - started


LOUD = 262144
LOUD_THEN_SILENT = f"import sys, time; sys.stdout.write('x' * {LOUD}); sys.stdout.flush(); time.sleep(600)"


def test_a_console_that_stops_reading_neither_stalls_the_log_nor_the_teardown(tmp_path: Path) -> None:
    read_end, write_end = os.pipe()  # nobody reads it: the console is stuck
    try:
        status, took = _supervise_with_console(tmp_path, write_end, LOUD_THEN_SILENT)
    finally:
        os.close(read_end)  # unblocks the console thread
        os.close(write_end)
    assert status == watchdog.TIMED_OUT
    assert took < BUDGET
    text = (tmp_path / "mutation.log").read_text(encoding="utf-8")
    assert text.count("x") >= LOUD
    assert "the command was ended after" in text


def test_a_closed_console_does_not_stop_the_supervisor(tmp_path: Path) -> None:
    read_end, write_end = os.pipe()
    os.close(read_end)  # every write fails with EPIPE
    try:
        status, took = _supervise_with_console(tmp_path, write_end, LOUD_THEN_SILENT)
    finally:
        os.close(write_end)
    assert status == watchdog.TIMED_OUT
    assert took < BUDGET
    text = (tmp_path / "mutation.log").read_text(encoding="utf-8")
    assert text.count("x") >= LOUD
    assert "the console missed" in text


def test_only_a_lock_held_elsewhere_counts_as_a_registration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A probe that fails for another reason is no proof that a registered process is alive (review of #360)."""
    path = tmp_path / "123.dump"
    path.write_text("", encoding="utf-8")
    for code, held in ((errno.EAGAIN, True), (errno.EACCES, True), (errno.ENOLCK, False), (errno.EBADF, False)):

        def lockf(_fd: int, _cmd: int, code: int = code) -> None:
            raise OSError(code, os.strerror(code))

        monkeypatch.setattr(watchdog.fcntl, "lockf", lockf)
        assert watchdog.holds_registration(path) is held


def test_a_process_whose_lock_is_not_held_is_not_signalled(tmp_path: Path) -> None:
    (tmp_path / f"{os.getpid()}.dump").write_text("", encoding="utf-8")  # this process: alive, but not registered
    assert watchdog.signal_registered(tmp_path, signal.SIGUSR1) == []


def test_a_registered_process_is_signalled(tmp_path: Path) -> None:
    env = {**os.environ, "PYTHONPATH": str(SCRIPTS / "hang_dump"), "HANG_DUMP_DIR": str(tmp_path)}
    code = "import threading; threading.Event().wait()"
    live = subprocess.Popen([sys.executable, "-c", code], env=env)  # noqa: S603
    try:
        deadline = time.monotonic() + BUDGET
        while live.pid not in watchdog.registered(tmp_path) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert watchdog.signal_registered(tmp_path, signal.SIGUSR1) == [live.pid]
        dump = tmp_path / f"{live.pid}.dump"
        while "most recent call first" not in dump.read_text(encoding="utf-8") and time.monotonic() < deadline:
            time.sleep(0.05)
        assert "most recent call first" in dump.read_text(encoding="utf-8")
        assert live.poll() is None  # the hook took it: SIGUSR1 did not kill it
    finally:
        live.kill()
        live.wait()


@pytest.mark.parametrize("name", ["SIGTERM", "SIGINT", "SIGHUP"])  # names: Windows has no SIGHUP to collect
def test_a_cancelled_supervisor_ends_what_the_command_started_and_says_it_was_cancelled(
    tmp_path: Path, name: str
) -> None:
    """Signalling the supervisor while it waits is not a hang, and leaves nothing running (review of #360)."""
    sig = signal.Signals[name]
    log, pidfile = tmp_path / "mutation.log", tmp_path / "pids"
    code = textwrap.dedent(
        f"""\
        import subprocess, sys, time
        worker = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], start_new_session=True)
        time.sleep(0.5)  # the worker has loaded the hook
        open({str(pidfile)!r}, "w").write(f"{{worker.pid}}")
        print("Progress 1/1", flush=True)
        time.sleep(600)
        """
    )
    supervisor = subprocess.Popen(  # noqa: S603
        [sys.executable, str(SCRIPTS / "mutation_watchdog.py"), str(log), "600", "--", sys.executable, "-c", code],
        stdout=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + BUDGET
        while not (pidfile.exists() and pidfile.read_text()) and time.monotonic() < deadline:
            time.sleep(0.05)
        worker = int(pidfile.read_text())
        started = time.monotonic()
        supervisor.send_signal(sig)
        assert supervisor.wait(BUDGET) == 128 + sig
        assert time.monotonic() - started < BUDGET
    finally:
        supervisor.kill()
        supervisor.wait()
    assert _gone(worker)  # it led a session of its own, outside the supervised group
    text = log.read_text(encoding="utf-8")
    assert f"the supervisor got {sig.name} and ended the command" in text
    assert "silent minutes" not in text


def test_this_module_is_collected_where_signal_and_fcntl_are_those_of_windows() -> None:
    """Both Windows smoke jobs collect this module: nothing at module scope may need a POSIX name (review of #360)."""
    windows_signals = {"SIGABRT", "SIGBREAK", "SIGFPE", "SIGILL", "SIGINT", "SIGSEGV", "SIGTERM"}
    code = textwrap.dedent(
        f"""\
        import errno, importlib.util, os, signal, subprocess, sys, textwrap, time, pathlib, typing
        import pytest
        for name in [n for n in vars(signal) if n.startswith("SIG") and not n.startswith("SIG_")]:
            if name not in {sorted(windows_signals)!r}:
                delattr(signal, name)
        sys.modules["fcntl"] = None
        sys.platform = "win32"
        spec = importlib.util.spec_from_file_location("collected", {str(Path(__file__))!r})
        spec.loader.exec_module(importlib.util.module_from_spec(spec))
        print("collected")
        """
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)  # noqa: S603
    assert done.stdout.strip() == "collected", done.stderr


def _cancel_after_ready(command: list[str], ready: Path, signals: list[tuple[float, int]]) -> tuple[int, float]:
    """Start ``command``, wait for ``ready``, then send each signal after its delay; return its status and how long
    it took from the first signal."""
    supervisor = subprocess.Popen(command, stdout=subprocess.DEVNULL)  # noqa: S603
    try:
        deadline = time.monotonic() + BUDGET
        while not (ready.exists() and ready.read_text()) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert ready.exists(), "the command never got ready"
        started = time.monotonic()
        for delay, sig in signals:
            time.sleep(delay)
            supervisor.send_signal(sig)
        return supervisor.wait(BUDGET * 2), time.monotonic() - started
    finally:
        supervisor.kill()
        supervisor.wait()


def test_a_cancelled_command_still_gets_its_short_grace_to_act_on_sigterm(tmp_path: Path) -> None:
    """The first cancellation sends SIGTERM and waits a little before SIGKILL; it used to SIGKILL at once (#360)."""
    log, ready, marker = tmp_path / "mutation.log", tmp_path / "ready", tmp_path / "cleaned-up"
    code = textwrap.dedent(
        f"""\
        import signal, sys, time
        def clean_up(*_):
            time.sleep(0.15)  # writing a partial report, say
            open({str(marker)!r}, "w").write("done")
            sys.exit(0)
        signal.signal(signal.SIGTERM, clean_up)
        open({str(ready)!r}, "w").write("ready")
        print("Progress 1/1", flush=True)
        time.sleep(600)
        """
    )
    command = [sys.executable, str(SCRIPTS / "mutation_watchdog.py"), str(log), "600", "--", sys.executable, "-c", code]
    # twice, as when the runner signals the step's group and its shell forwards the signal too
    status, _ = _cancel_after_ready(command, ready, [(0, signal.SIGTERM), (0.02, signal.SIGTERM)])
    assert status == 128 + signal.SIGTERM
    assert marker.read_text(encoding="utf-8") == "done"


def test_a_second_signal_cuts_the_cancellation_grace_short(tmp_path: Path) -> None:
    log, ready = tmp_path / "mutation.log", tmp_path / "ready"
    code = textwrap.dedent(
        f"""\
        import signal, time
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        open({str(ready)!r}, "w").write("ready")
        time.sleep(600)
        """
    )
    command = [sys.executable, str(SCRIPTS / "mutation_watchdog.py"), str(log), "600", "--", sys.executable, "-c", code]
    status, took = _cancel_after_ready(command, ready, [(0, signal.SIGINT), (0.3, signal.SIGTERM)])
    assert status == 128 + signal.SIGINT  # the first signal names the cancellation
    # Must stay a wall-clock limit (#379): the property is a duration, shorter than the supervisor's own grace, between
    # real signals and a real exit.  grace_end is checked without a clock in
    # test_the_grace_ends_after_a_first_cancellation_and_at_once_after_another_signal; this checks the wiring.
    assert took < watchdog.CANCEL_GRACE_SECONDS - 0.2  # the TERM-ignoring command did not keep its whole grace


def test_a_cancellation_during_a_long_teardown_caps_its_grace(tmp_path: Path) -> None:
    """A hang's teardown waits ``grace`` for the command; a cancellation then leaves it only the short grace."""
    log, ready = tmp_path / "mutation.log", tmp_path / "ready"
    code = textwrap.dedent(
        """\
        import signal, time
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        print("Progress 1/1", flush=True)
        time.sleep(600)
        """
    )
    wrapper = textwrap.dedent(
        f"""\
        import importlib.util, pathlib, sys
        spec = importlib.util.spec_from_file_location("w", {str(SCRIPTS / "mutation_watchdog.py")!r})
        w = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(w)
        real = w.end_owned
        def end_owned(*args, **kwargs):
            pathlib.Path({str(ready)!r}).write_text("tearing down")
            return real(*args, **kwargs)
        w.end_owned = end_owned
        sys.exit(w.supervise(pathlib.Path({str(log)!r}), [sys.executable, "-c", {code!r}], 0.5,
                             poll=0.1, dump_wait=0.2, grace=60, drain=2))
        """
    )
    status, took = _cancel_after_ready([sys.executable, "-c", wrapper], ready, [(0.3, signal.SIGTERM)])
    assert status == watchdog.TIMED_OUT  # still a hang: the cancellation came after it was found
    # Must stay a wall-clock limit (#379): what is checked is that the 60 s grace of the teardown was cut to the short
    # one, a duration between real processes; 5 s against 60 s leaves a busy machine room.
    assert took < watchdog.CANCEL_GRACE_SECONDS + 3  # not the 60 s grace of the hang's teardown
    assert "also cancelled during that teardown" in log.read_text(encoding="utf-8")


TERM, INT = signal.SIGTERM, signal.SIGINT


@pytest.mark.parametrize(
    ("arrivals", "end"),
    [
        ([], float("inf")),  # no cancellation: the whole grace
        ([(5.0, TERM)], 5.0 + 2),  # a first cancellation: the short grace from then
        ([(5.0, TERM), (5.1, TERM)], 5.0 + 2),  # the same signal again, to the group and forwarded: still that grace
        ([(5.0, INT), (6.0, TERM)], 6.0),  # another signal: at once
        ([(5.0, INT), (5.1, INT), (8.0, TERM)], 5.0 + 2),  # one that comes after the grace has ended changes nothing
    ],
)
def test_the_grace_ends_after_a_first_cancellation_and_at_once_after_another_signal(
    arrivals: list[tuple[float, int]], end: float
) -> None:
    assert watchdog.grace_end(arrivals) == end
