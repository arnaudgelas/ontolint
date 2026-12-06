"""Find out where the mutation job hangs after its last mutant, and end it early (issue #357).

Four scheduled and dispatched runs printed ``Progress N/N`` and then nothing until the 180 minute limit cut them.  The
reports were never written and the cause is not known.  This watchdog runs beside pytest and watches the size of
``mutation.log``.  When the log has not grown for ``IDLE_SECONDS``, it

1. sends SIGUSR1 to every Python process below the step's shell (its parent), which prints each thread's stack to
   the log through ``hang_dump/sitecustomize.py``;
2. waits a few seconds so the dumps are written;
3. ends the pytest processes, so the job continues to its report and upload steps (the policy gate then names the
   missing report) instead of burning three hours.

``IDLE_SECONDS`` is longer than any silence a healthy run showed: the coverage pre-scan prints nothing for up to
15 minutes.  Usage: ``mutation_watchdog.py LOG [IDLE_SECONDS]``.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

IDLE_SECONDS = 25 * 60
POLL_SECONDS = 30
DUMP_WAIT_SECONDS = 15


def is_idle(last_change: float, now: float, idle_seconds: float) -> bool:
    return now - last_change >= idle_seconds


def descendants(listing: str, root: int, exclude: int) -> list[tuple[int, str]]:
    """From ``ps -eo pid=,ppid=,args=``: every process below ``root`` (not ``exclude``) and its command.

    Only the job's own process tree is signalled: a runner is shared with nothing, but a developer's machine is.
    """
    rows: dict[int, tuple[int, str]] = {}
    for line in listing.splitlines():
        parts = line.split(None, 2)
        if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():  # noqa: PLR2004
            continue
        rows[int(parts[0])] = (int(parts[1]), parts[2] if len(parts) == 3 else "")  # noqa: PLR2004
    below: set[int] = set()
    changed = True
    while changed:
        changed = False
        for pid, (parent, _) in rows.items():
            if pid not in below and (parent == root or parent in below):
                below.add(pid)
                changed = True
    return [(pid, rows[pid][1]) for pid in sorted(below) if pid != exclude]


def python_processes(listing: str, root: int, exclude: int) -> tuple[list[int], list[int]]:
    """The Python processes below ``root``, and those among them that run pytest."""
    found = [(pid, args) for pid, args in descendants(listing, root, exclude) if "python" in args]
    return [pid for pid, _ in found], [pid for pid, args in found if "pytest" in args]


def _signal_all(pids: list[int], sig: int) -> None:
    for pid in pids:
        try:
            os.kill(pid, sig)
        except OSError:  # gone already, or not ours
            continue


def watch(log: Path, idle_seconds: float, root: int, poll: float = POLL_SECONDS) -> int:
    size, last_change = -1, time.monotonic()
    while True:
        time.sleep(poll)
        current = log.stat().st_size if log.exists() else 0
        if current != size:
            size, last_change = current, time.monotonic()
            continue
        if is_idle(last_change, time.monotonic(), idle_seconds):
            break
    listing = subprocess.run(["ps", "-eo", "pid=,ppid=,args="], capture_output=True, text=True, check=False).stdout  # noqa: S603, S607
    pythons, pytests = python_processes(listing, root, os.getpid())
    minutes = idle_seconds / 60
    print(
        f"::error::mutation.log has not grown for {minutes:.0f} minutes; dumping {len(pythons)} processes", flush=True
    )
    _signal_all(pythons, signal.SIGUSR1)
    time.sleep(DUMP_WAIT_SECONDS)
    _signal_all(pytests, signal.SIGTERM)
    return 0


def main(argv: list[str]) -> int:
    if not 2 <= len(argv) <= 3:  # noqa: PLR2004
        print(__doc__, file=sys.stderr)
        return 2
    # The step's shell started this process and pytest: its tree is the job's.
    idle = float(argv[2]) if len(argv) == 3 else IDLE_SECONDS  # noqa: PLR2004
    return watch(Path(argv[1]), idle, root=os.getppid())


if __name__ == "__main__":
    sys.exit(main(sys.argv))
