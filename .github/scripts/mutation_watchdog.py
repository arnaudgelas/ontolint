"""Run the mutation command, find out where it hangs after its last mutant, and end it early (issue #357).

Four scheduled and dispatched runs printed ``Progress N/N`` and then nothing until the 180 minute limit cut them.  The
reports were never written and the cause is not known.  This supervisor starts the command in a session of its own,
copies its output to the console and to ``LOG`` (what ``tee`` did), and when the command has written nothing for
``IDLE_SECONDS`` it

1. sends SIGUSR1 to the processes that registered a dump file (``hang_dump/sitecustomize.py``) and are still in the
   command's process group, and appends the dumps to the log;
2. sends SIGTERM to the whole group, then SIGKILL to what is left after ``GRACE_SECONDS``;
3. exits with status 124 (what ``timeout`` uses), so the step can tell an incomplete run from a finished one.

When the command exits by itself the group is cleaned the same way, and the output is drained for a bounded time, so
a surviving writer can neither keep the step waiting nor hold the log open.  Only the command's own group is ever
signalled.  ``IDLE_SECONDS`` is longer than any silence a healthy run showed: the coverage pre-scan prints nothing for
up to 15 minutes.  The unit is time since the last byte of output, not log size.

Usage: ``mutation_watchdog.py LOG IDLE_SECONDS -- COMMAND...`` (``0`` for the default idle time).
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

if TYPE_CHECKING:
    from collections.abc import Callable

IDLE_SECONDS = 25 * 60
POLL_SECONDS = 30
DUMP_WAIT_SECONDS = 15
GRACE_SECONDS = 20
DRAIN_SECONDS = 10
TIMED_OUT = 124
HOOK_DIR = Path(__file__).parent / "hang_dump"


def is_idle(last_output: float, now: float, idle_seconds: float) -> bool:
    return now - last_output >= idle_seconds


def registered(dump_dir: Path, group: int) -> list[int]:
    """The live processes that wrote a dump file and are in ``group``: the only ones safe to send SIGUSR1."""
    pids: list[int] = []
    for path in sorted(dump_dir.glob("*.dump")):
        if not path.stem.isdigit():
            continue
        pid = int(path.stem)
        try:
            if os.getpgid(pid) == group:
                pids.append(pid)
        except OSError:  # gone since it registered
            continue
    return pids


def _group_alive(group: int) -> bool:
    try:
        os.killpg(group, 0)
    except OSError:
        return False
    return True


def end_group(group: int, grace: float, reap: Callable[[], object] = lambda: None) -> None:
    """SIGTERM the group, then SIGKILL whatever is left after ``grace`` seconds."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(group, sig)
        except OSError:
            return
        deadline = time.monotonic() + (grace if sig == signal.SIGTERM else 2)
        while time.monotonic() < deadline:
            reap()  # the leader stays a zombie, and so a member of the group, until it is waited for
            if not _group_alive(group):
                return
            time.sleep(0.05)


class _Copier(threading.Thread):
    def __init__(self, source: int, sinks: list[BinaryIO]) -> None:
        super().__init__(daemon=True)
        self.source, self.sinks = source, sinks
        self.last_output = time.monotonic()
        self.lock = threading.Lock()

    def emit(self, data: bytes) -> None:
        with self.lock:
            for sink in self.sinks:
                sink.write(data)
                sink.flush()

    def run(self) -> None:
        while True:
            try:
                data = os.read(self.source, 65536)
            except OSError:
                return
            if not data:
                return
            self.last_output = time.monotonic()
            self.emit(data)


def _dump_stacks(copier: _Copier, dump_dir: Path, group: int, idle_seconds: float, dump_wait: float) -> None:
    pids = registered(dump_dir, group)
    copier.emit(f"::error::no output for {idle_seconds / 60:g} minutes; dumping {len(pids)} processes\n".encode())
    for pid in pids:
        try:
            os.kill(pid, signal.SIGUSR1)
        except OSError:
            continue
    time.sleep(dump_wait)
    for path in sorted(dump_dir.glob("*.dump")):
        text = path.read_text(encoding="utf-8", errors="replace")
        if text:
            copier.emit(f"--- stacks of process {path.stem} ---\n{text}".encode())


def supervise(  # noqa: PLR0913
    log: Path,
    command: list[str],
    idle_seconds: float,
    *,
    poll: float = POLL_SECONDS,
    dump_wait: float = DUMP_WAIT_SECONDS,
    grace: float = GRACE_SECONDS,
    drain: float = DRAIN_SECONDS,
) -> int:
    with tempfile.TemporaryDirectory(prefix="hang-dump-") as tmp, log.open("wb") as out:
        dump_dir = Path(tmp)
        env = {**os.environ, "HANG_DUMP_DIR": str(dump_dir)}
        env["PYTHONPATH"] = os.pathsep.join(p for p in (str(HOOK_DIR), env.get("PYTHONPATH", "")) if p)
        proc = subprocess.Popen(  # noqa: S603
            command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True
        )
        assert proc.stdout is not None  # noqa: S101
        group = proc.pid  # a session leader: its group id is its pid
        copier = _Copier(proc.stdout.fileno(), [sys.stdout.buffer, out])
        copier.start()
        timed_out = False
        while True:
            try:
                proc.wait(timeout=poll)
                break
            except subprocess.TimeoutExpired:
                if is_idle(copier.last_output, time.monotonic(), idle_seconds):
                    timed_out = True
                    break
        if timed_out:
            _dump_stacks(copier, dump_dir, group, idle_seconds, dump_wait)
        end_group(group, grace, proc.poll)
        proc.wait()
        copier.join(drain)
        if copier.is_alive():  # a writer outside the group still holds the pipe
            copier.emit(b"::warning::output was not closed after the command ended\n")
        else:
            proc.stdout.close()
        status = proc.returncode
        if timed_out:
            copier.emit(f"::error::the command was ended after {idle_seconds / 60:g} silent minutes\n".encode())
            return TIMED_OUT
        return status if status >= 0 else 128 - status


def main(argv: list[str]) -> int:
    if len(argv) < 5 or argv[3] != "--":  # noqa: PLR2004
        print(__doc__, file=sys.stderr)
        return 2
    idle = float(argv[2]) or IDLE_SECONDS
    return supervise(Path(argv[1]), argv[4:], idle)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
