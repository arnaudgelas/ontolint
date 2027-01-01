"""Run the mutation command, find out where it hangs after its last mutant, and end it early (issue #357).

Four scheduled and dispatched runs printed ``Progress N/N`` and then nothing until the 180 minute limit cut them.  The
reports were never written and the cause is not known.  This supervisor starts the command in a session of its own,
copies its output to ``LOG`` and to the console (what ``tee`` did), and when the command has written nothing, and no new
process has registered with the hook (below), for ``IDLE_SECONDS`` it

1. sends SIGUSR1 to the registered processes and appends their dumps to the log;
2. sends SIGTERM to the command's process group, to the registered processes and to the groups they lead, then
   SIGKILL to what is left after ``GRACE_SECONDS``;
3. exits with status 124 (what ``timeout`` uses), so the step can tell an incomplete run from a finished one.

When the supervisor itself gets SIGINT, SIGTERM or SIGHUP (the runner cancelling the job: the step's shell forwards
it), it runs the same teardown with a short grace period (``CANCEL_GRACE_SECONDS``: the command still gets its SIGTERM
and that long to act on it), notes it in the log and exits with 128 plus the signal number, so a cancelled run is never
reported as a hang.  A first signal that comes during a teardown already running (after a long silence) caps what is
left of its grace period at that short one; a later signal of another kind sends SIGKILL at once.  The same signal again
is taken for the same cancellation (one delivered to the step's process group, then forwarded by its shell).  GitHub
cancels with SIGINT, then SIGTERM 7.5 seconds later, so the short grace period ends before the second signal.

A registered process is one that loaded ``hang_dump/sitecustomize.py`` with this run's ``HANG_DUMP_DIR``: it holds a
lock on ``<pid>.dump`` for as long as it lives (the lock is not inherited by a fork and is dropped by an exec), so the
supervisor can tell it from an unrelated process that later got the same pid.  This reaches the test commands that
pytest-gremlins starts in sessions of their own, which a process-group filter misses, and nothing else is signalled.
Only a lock held by another process counts as a registration; any other error of the probe counts as none.

The check and the signal are two steps.  On Linux the supervisor opens a pidfd before the check and signals through
it, so a registered process that exits after the check is not replaced by its pid's next owner: the signal then fails.
What remains: a registered process that execs another program between the check and the signal gets the signal (it is
still a process the command started), and a group led by a registered process is signalled by its number, which the
kernel does not hand out again while any member lives; a group seen empty is dropped at once.  On macOS, where there is
no pidfd, the window between the check and ``kill`` stays open; the job runs on Linux.

The log comes first: the console gets the output through a bounded queue on a thread of its own, so a console that
stops reading or closes can drop console output but can neither stall the log, nor the timer, nor the teardown.  When
the command exits by itself the same teardown runs, and every wait (drain of the output, exit of the leader, console)
is bounded, so a surviving writer cannot keep the step waiting.  ``IDLE_SECONDS`` is longer than any silence a healthy
run showed: the coverage pre-scan prints nothing for up to 15 minutes.  The unit is time since the last byte of
output, not log size.

When the command ends, for whatever reason, one line of the log says how long ago the last output was and what started
since then, by kind (``started_since``, issue #485): a run cut while pytest-gremlins silently confirms its timed-out
mutants so leaves a count of them, and a silence that starts nothing is told from one that does.  The first line of the
log is a token, new for each run, and that line carries it: the log also holds the command's output, and a failed test
of this supervisor prints lines worded like its own.  It is no defence against a command that means to deceive, which
can write to the log itself.

Usage: ``mutation_watchdog.py LOG IDLE_SECONDS -- COMMAND...`` (``0`` for the default idle time).
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import math
import os
import queue
import secrets
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from types import FrameType

IDLE_SECONDS = 25 * 60
POLL_SECONDS = 30
DUMP_WAIT_SECONDS = 15
GRACE_SECONDS = 20
DRAIN_SECONDS = 10
CONSOLE_BACKLOG_BYTES = 8 * 1024 * 1024
CANCEL_GRACE_SECONDS = 2
TIMED_OUT = 124
CANCEL_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
HOOK_DIR = Path(__file__).parent / "hang_dump"
STARTS = "starts"
START_KINDS = {"mutant": "mutant runs", "unmutated": "unmutated runs", "other": "other processes"}


def is_idle(last_output: float, now: float, idle_seconds: float) -> bool:
    return now - last_output >= idle_seconds


class _Registrations:
    """When a process last registered with the hook, for the clock of the silence (issue #357).

    pytest-gremlins prints nothing while it confirms, one distinct selection after another, each mutant that timed
    out: it runs the unmutated selection in a new pytest process, up to the mutant timeout, and twice as long was
    measured.  That phase comes after the last ``Progress N/N`` and lasts as many times that as there are selections.
    Each of those processes loads the hook and leaves its dump file, so a run that is working shows a new file about
    every minute where a run that is stuck shows none.  A file is kept after its process ends, so a process that came
    and went between two polls still counts.
    """

    def __init__(self, dump_dir: Path, now: float) -> None:
        self.dump_dir = dump_dir
        self.seen: set[str] = set()
        self.latest = now

    def poll(self, now: float) -> float:
        """The time of the newest registration seen so far, after reading the directory once more."""
        names = {path.name for path in _dump_files(self.dump_dir)}
        if names - self.seen:
            self.seen |= names
            self.latest = now
        return self.latest


def started_since(dump_dir: Path, last_output: float, ended: float) -> str:
    """What the hook saw start between the last output and the end of the command (monotonic times), in one line.

    It says when the count cannot be trusted: a process that left a dump file and no start (its line could not be
    written) or a line that cannot be read, and a run in which no test command of pytest-gremlins was recognized, whose
    runs would then be counted as other processes.
    """
    counts = dict.fromkeys(START_KINDS, 0)
    times: list[float] = []
    pids: set[str] = set()
    unread = 0
    recognized = False
    with (dump_dir / STARTS).open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            kind, pid, stamp = [*line.split(), "", "", ""][:3]
            if kind not in counts or not stamp.isdigit():
                unread += 1
                continue
            pids.add(pid)
            recognized = recognized or kind != "other"
            at = int(stamp) / 1e9
            if last_output < at <= ended:
                counts[kind] += 1
                times.append(at)
    silence = max(0.0, ended - last_output)  # the last output may be read just after the command has ended
    parts = [f"the command ended {silence / 60:.1f} min after its last output"]
    if times:
        first, last = ((at - last_output) / 60 for at in (min(times), max(times)))
        parts.append(
            "started in between: " + ", ".join(f"{counts[kind]} {label}" for kind, label in START_KINDS.items())
        )
        parts.append(f"the first after {first:.1f} min, the last after {last:.1f} min")
    else:
        parts.append("nothing started in between")
    if missing := unread + len({path.stem for path in _dump_files(dump_dir)} - pids):
        parts.append(f"incomplete: {missing} starts of the run were not recorded")
    if not recognized:
        parts.append("no test command of pytest-gremlins was recognized in the whole run")
    return "; ".join(parts)


def _report_starts(output: _Output, token: str, dump_dir: Path, last_output: float, ended: float) -> None:
    try:
        said = started_since(dump_dir, last_output, ended)
    except OSError as error:  # a count that failed is said, and the teardown goes on
        said = f"what started after the last output could not be read: {error}"
    output.write(f"mutation supervisor {token}: {said}\n".encode())


def holds_registration(path: Path) -> bool:
    """Whether the process that wrote ``path`` still holds its lock, so is alive and still runs the hook."""
    try:
        fd = os.open(path, os.O_RDWR)
    except OSError:
        return False
    try:
        fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        return error.errno in {errno.EACCES, errno.EAGAIN}  # held by the registered process; anything else is not proof
    else:
        fcntl.lockf(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def _dump_files(dump_dir: Path) -> list[Path]:
    return [path for path in sorted(dump_dir.glob("*.dump")) if path.stem.isdigit()]


def registered(dump_dir: Path) -> list[int]:
    """The live processes that registered a dump file: the only ones that SIGUSR1 does not kill."""
    return [int(path.stem) for path in _dump_files(dump_dir) if holds_registration(path)]


def signal_registered(dump_dir: Path, sig: int) -> list[int]:
    """Send ``sig`` to each registered process; return the pids it was sent to."""
    sent = []
    for path in _dump_files(dump_dir):
        pid = int(path.stem)
        with contextlib.suppress(OSError), _pidfd(pid) as pidfd:
            if not holds_registration(path):
                continue
            if sys.platform == "linux" and pidfd is not None:
                # the process that held the pid when the pidfd was opened, and no later owner of the pid
                signal.pidfd_send_signal(pidfd, sig)
            else:
                os.kill(pid, sig)
            sent.append(pid)
    return sent


@contextlib.contextmanager
def _pidfd(pid: int) -> Iterator[int | None]:
    """A pidfd for ``pid`` where the platform has one (Linux), else ``None``."""
    if sys.platform != "linux":
        yield None
        return
    try:
        fd = os.pidfd_open(pid)
    except OSError as error:
        if error.errno != errno.ENOSYS:  # gone: nothing to signal
            raise
        yield None  # a kernel older than 5.3
        return
    try:
        yield fd
    finally:
        os.close(fd)


def _led_groups(dump_dir: Path) -> set[int]:
    """The groups led by a registered process, such as a gremlins test command."""
    groups = set()
    for pid in registered(dump_dir):
        with contextlib.suppress(OSError):
            if os.getpgid(pid) == pid:
                groups.add(pid)
    return groups


def _group_alive(group: int) -> bool:
    try:
        os.killpg(group, 0)
    except OSError:
        return False
    return True


def end_owned(
    dump_dir: Path,
    group: int,
    grace: float,
    reap: Callable[[], object] = lambda: None,
    cut_short: Callable[[], float] = lambda: math.inf,
) -> None:
    """SIGTERM what the command owns, then SIGKILL whatever is left after ``grace`` seconds.

    ``cut_short`` gives the latest monotonic time the SIGTERM grace may last until; it is asked again while waiting.
    """
    groups = {group}  # dropped once seen empty, never added again: its number may then belong to someone else
    for sig in (signal.SIGTERM, signal.SIGKILL):
        groups |= _led_groups(dump_dir)
        for target in groups:
            with contextlib.suppress(OSError):
                os.killpg(target, sig)
        signal_registered(dump_dir, sig)
        deadline = time.monotonic() + (grace if sig == signal.SIGTERM else 2)
        while time.monotonic() < (min(deadline, cut_short()) if sig == signal.SIGTERM else deadline):
            reap()  # the leader stays a zombie, and so a member of the group, until it is waited for
            groups = {g for g in groups if _group_alive(g)}
            if not groups and not registered(dump_dir):
                return
            time.sleep(0.05)


class _Console(threading.Thread):
    """Writes to the console from a queue of bounded size; drops what does not fit, and stops on an error."""

    def __init__(self, fd: int, backlog: int) -> None:
        super().__init__(daemon=True)
        self.fd, self.backlog = os.dup(fd), backlog  # its own: a stuck write can never land in a reused descriptor
        self.queue: queue.SimpleQueue[bytes | None] = queue.SimpleQueue()
        self.queued = self.dropped = 0
        self.failed = False
        self.lock = threading.Lock()

    def offer(self, data: bytes) -> None:
        with self.lock:
            if self.failed or self.queued + len(data) > self.backlog:
                self.dropped += len(data)
                return
            self.queued += len(data)
        self.queue.put(data)

    def close(self, timeout: float) -> None:
        self.queue.put(None)
        self.join(timeout)

    def run(self) -> None:
        try:
            self._write_all()
        finally:
            os.close(self.fd)

    def _write_all(self) -> None:
        while (data := self.queue.get()) is not None:
            with self.lock:
                self.queued -= len(data)
            if self.failed:
                continue
            try:
                view = memoryview(data)
                while view:
                    view = view[os.write(self.fd, view) :]
            except OSError:
                self.failed = True


class _Output:
    """The log, written at once, and the console, written when it can be."""

    def __init__(self, log: BinaryIO, console: _Console) -> None:
        self.log, self.console = log, console
        self.lock = threading.Lock()
        self.log_failed = False

    def write(self, data: bytes) -> None:
        with self.lock:
            if not self.log_failed:
                try:
                    self.log.write(data)
                    self.log.flush()
                except (OSError, ValueError):  # a full disk, or a log closed under a writer that outlived the drain
                    self.log_failed = True
        self.console.offer(data)


class _Copier(threading.Thread):
    def __init__(self, source: int, output: _Output) -> None:
        super().__init__(daemon=True)
        self.source, self.output = source, output
        self.last_output = time.monotonic()

    def run(self) -> None:
        while True:
            try:
                data = os.read(self.source, 65536)
            except OSError:
                return
            if not data:
                return
            self.last_output = time.monotonic()
            self.output.write(data)


class _Cancelled(BaseException):
    """Raised by the signal handler to leave the wait for the command."""


class _Cancellation:
    """Records each SIGINT, SIGTERM or SIGHUP, and interrupts the wait for the command when it is armed."""

    def __init__(self) -> None:
        self.signum: int | None = None
        self.arrivals: list[tuple[float, int]] = []  # (monotonic time, signal)
        self.armed = False

    def __call__(self, signum: int, _frame: FrameType | None) -> None:
        if self.signum is None:
            self.signum = signum
        self.arrivals.append((time.monotonic(), signum))
        if self.armed:  # only the wait is interrupted; a teardown already running finishes, maybe sooner
            self.armed = False
            raise _Cancelled

    def grace_end(self) -> float:
        """The latest end of a teardown's SIGTERM grace, given the signals so far."""
        return grace_end(self.arrivals)

    def __bool__(self) -> bool:
        return self.signum is not None

    @contextlib.contextmanager
    def installed(self) -> Iterator[None]:
        previous = {sig: signal.signal(sig, self) for sig in CANCEL_SIGNALS}
        try:
            yield
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)


def grace_end(arrivals: list[tuple[float, int]]) -> float:
    """The latest end of a teardown's SIGTERM grace, given the ``(time, signal)`` arrivals of cancelling signals.

    A first cancellation leaves a short grace from when it came; a later signal of another kind ends it then.  The same
    signal again does not: delivered to the step's process group and also forwarded by the shell, it comes twice.
    """
    if not arrivals:
        return math.inf
    (first, signum), *later = arrivals
    end = first + CANCEL_GRACE_SECONDS
    return min([end, *(when for when, other in later if other != signum)])


def _dump_stacks(
    output: _Output, dump_dir: Path, idle_seconds: float, dump_wait: float, cancelled: _Cancellation
) -> None:
    pids = registered(dump_dir)
    output.write(f"::error::no output for {idle_seconds / 60:g} minutes; dumping {len(pids)} processes\n".encode())
    signal_registered(dump_dir, signal.SIGUSR1)
    deadline = time.monotonic() + dump_wait
    while time.monotonic() < deadline and not cancelled:
        time.sleep(0.05)
    for path in sorted(dump_dir.glob("*.dump")):
        text = path.read_text(encoding="utf-8", errors="replace")
        if text:
            output.write(f"--- stacks of process {path.stem} ---\n{text}".encode())


def supervise(  # noqa: PLR0913
    log: Path,
    command: list[str],
    idle_seconds: float,
    *,
    poll: float = POLL_SECONDS,
    dump_wait: float = DUMP_WAIT_SECONDS,
    grace: float = GRACE_SECONDS,
    drain: float = DRAIN_SECONDS,
    console_fd: int | None = None,
) -> int:
    cancelled = _Cancellation()
    with cancelled.installed():
        return _supervise(
            log,
            command,
            idle_seconds,
            poll=poll,
            dump_wait=dump_wait,
            grace=grace,
            drain=drain,
            console_fd=console_fd,
            cancelled=cancelled,
        )


def _supervise(  # noqa: PLR0913
    log: Path,
    command: list[str],
    idle_seconds: float,
    *,
    poll: float,
    dump_wait: float,
    grace: float,
    drain: float,
    console_fd: int | None,
    cancelled: _Cancellation,
) -> int:
    console = _Console(sys.stdout.fileno() if console_fd is None else console_fd, CONSOLE_BACKLOG_BYTES)
    console.start()
    with tempfile.TemporaryDirectory(prefix="hang-dump-") as tmp, log.open("wb") as out:
        output = _Output(out, console)
        dump_dir = Path(tmp)
        (dump_dir / STARTS).touch(mode=0o600)
        token = secrets.token_hex(8)
        output.write(f"mutation supervisor token: {token}\n".encode())
        env = {**os.environ, "HANG_DUMP_DIR": str(dump_dir)}
        env["PYTHONPATH"] = os.pathsep.join(p for p in (str(HOOK_DIR), env.get("PYTHONPATH", "")) if p)
        proc = subprocess.Popen(  # noqa: S603
            command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True
        )
        assert proc.stdout is not None  # noqa: S101
        group = proc.pid  # a session leader: its group id is its pid
        copier = _Copier(proc.stdout.fileno(), output)
        copier.start()
        timed_out = finished = False
        ended = math.inf
        try:  # the command is owned from here: whatever ends the wait, the teardown below runs
            try:
                timed_out = _wait(proc, copier, idle_seconds, poll, cancelled, dump_dir=dump_dir)
            finally:
                ended = time.monotonic()
            finished = not timed_out
            if timed_out:
                _report_starts(output, token, dump_dir, copier.last_output, ended)
                _dump_stacks(output, dump_dir, idle_seconds, dump_wait, cancelled)
        except _Cancelled:  # before the teardown: the runner may kill the supervisor in the middle of it
            _report_starts(output, token, dump_dir, copier.last_output, ended)
        finally:  # no failure of the diagnosis, and no cancellation, may skip the teardown
            if cancelled:
                grace = drain = min(grace, CANCEL_GRACE_SECONDS)
            end_owned(dump_dir, group, grace, proc.poll, cut_short=cancelled.grace_end)
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=CANCEL_GRACE_SECONDS if cancelled else grace)
        copier.join(CANCEL_GRACE_SECONDS if cancelled else drain)
        if copier.is_alive():  # a writer outside what the command owns still holds the pipe
            output.write(b"::warning::output was not closed after the command ended\n")
        else:
            proc.stdout.close()
        if finished:  # after the drain: what the command printed as it ended was not all read before
            _report_starts(output, token, dump_dir, copier.last_output, ended)
        if console.dropped or console.failed:
            output.write(f"::warning::the console missed {console.dropped} bytes; the log has them\n".encode())
        status = _status(output, proc.returncode, idle_seconds, timed_out=timed_out, cancelled=cancelled.signum)
    console.close(drain)
    return status


def _status(
    output: _Output, returncode: int | None, idle_seconds: float, *, timed_out: bool, cancelled: int | None
) -> int:
    """The supervisor's exit status: 124 for a hang, 128 + N for its own signal N, else the command's."""
    if cancelled is not None and not timed_out:
        name = signal.Signals(cancelled).name
        output.write(f"::error::the supervisor got {name} and ended the command; this is not a hang\n".encode())
        return 128 + cancelled
    if timed_out:
        output.write(f"::error::the command was ended after {idle_seconds / 60:g} silent minutes\n".encode())
        if cancelled is not None:
            output.write(b"::warning::the supervisor was also cancelled during that teardown\n")
        return TIMED_OUT
    if returncode is None:  # still not reaped after SIGKILL and a grace period
        return 1
    return 128 - returncode if returncode < 0 else returncode


def _wait(  # noqa: PLR0913
    proc: subprocess.Popen[bytes],
    copier: _Copier,
    idle_seconds: float,
    poll: float,
    cancelled: _Cancellation,
    *,
    dump_dir: Path,
) -> bool:
    """Wait for the command to end (``False``) or for ``idle_seconds`` with no output and no new process (``True``)."""
    if cancelled:  # a signal that came while the command was being started
        raise _Cancelled
    cancelled.armed = True
    registrations = _Registrations(dump_dir, time.monotonic())
    try:
        while True:
            try:
                proc.wait(timeout=poll)
            except subprocess.TimeoutExpired:
                now = time.monotonic()
                if is_idle(max(copier.last_output, registrations.poll(now)), now, idle_seconds):
                    return True
            else:
                return False
    finally:
        cancelled.armed = False


def main(argv: list[str]) -> int:
    if len(argv) < 5 or argv[3] != "--":  # noqa: PLR2004
        print(__doc__, file=sys.stderr)
        return 2
    idle = float(argv[2]) or IDLE_SECONDS
    return supervise(Path(argv[1]), argv[4:], idle)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
