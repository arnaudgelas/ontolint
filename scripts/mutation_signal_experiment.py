"""Does a stop before the timeout let pytest-gremlins keep the verdicts it has (issue #298)?

    uv run python scripts/mutation_signal_experiment.py {int|int-group|int-group-uv|term|term-late|kill|none}

pytest-gremlins 1.15.1 commits the verdicts of a parallel run to ``.gremlins_cache/results.db`` once 25 are pending, or
once 5 seconds have passed since the last commit with any pending, which it checks at least every second while the pool
runs (``cache/periodic_flush.py``), and when the pool ends. This builds a project of 30 mutants in a temporary directory
(a test of 3 s each, two workers), starts the run in a session of its own with the cache on, and sends the signal once 8
mutants have finished: to the pytest process, or to its process group (``int-group``; ``int-group-uv``: the same with
pytest started by ``uv run``, as the workflow does). In every mode but ``term-late`` a mutant's test fails at once, and
in every run so far 8 mutants had finished within the first 5 seconds of the pool, before any commit was due;
``term-late`` sends SIGTERM to a project whose tests sleep before they assert, so that 8 mutants take longer than 5
seconds. It prints when the signal went and what had finished by then, counts the rows of ``results.db``, then runs it
again without a signal and prints how many verdicts came from the cache. The run is started by this script, not by a
background shell: a command started in the background of a non-interactive shell ignores SIGINT, which is how the first
attempt of #298 learnt nothing. Takes about three minutes per mode. Nothing is written outside the temporary directory.
"""

from __future__ import annotations

import contextlib
import os
import select
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MODES = {
    "int": signal.SIGINT,
    "int-group": signal.SIGINT,
    "int-group-uv": signal.SIGINT,
    "term": signal.SIGTERM,
    "term-late": signal.SIGTERM,
    "kill": signal.SIGKILL,
}
MUTANTS = 30
SEND_AT = 8


def build(root: Path, *, slow_mutants: bool = False) -> None:
    (root / "tests").mkdir()
    (root / "m.py").write_text(
        "".join(f"def f{i}(x):\n    return x + {i}\n\n" for i in range(MUTANTS)), encoding="utf-8"
    )
    body = (
        "    time.sleep(3)\n    assert m.f{i}(1) == {j}\n"
        if slow_mutants
        else "    assert m.f{i}(1) == {j}\n    time.sleep(3)\n"
    )
    tests = "import time\nimport m\n\n" + "".join(
        f"def test_f{i}():\n" + body.format(i=i, j=1 + i) + "\n" for i in range(MUTANTS)
    )
    (root / "tests" / "test_m.py").write_text(tests, encoding="utf-8")
    (root / "pyproject.toml").write_text(
        '[tool.pytest-gremlins]\npaths = ["m.py"]\noperators = ["arithmetic"]\ncache = true\n'
        '[tool.pytest.ini_options]\ntestpaths = ["tests"]\npythonpath = ["."]\n',
        encoding="utf-8",
    )


def rows(root: Path) -> int | None:
    database = root / ".gremlins_cache" / "results.db"
    if not database.is_file():
        return None
    with contextlib.closing(sqlite3.connect(database)) as connection:
        return int(connection.execute("select count(*) from results").fetchone()[0])


def pytest_command(mode: str | None) -> list[str]:
    """The run's command line: pytest under this interpreter, or under ``uv run`` for ``int-group-uv``."""
    # the temporary project is not a uv project: uv runs the Python of this repository, as the workflow does
    uv = ["uv", "run", "--no-sync", "--project", str(Path(__file__).resolve().parents[1]), "python"]
    python = uv if mode == "int-group-uv" else [sys.executable]
    command = [*python, "-m", "pytest", "-p", "no:randomly", "-p", "no:cacheprovider", "--gremlins"]
    return [*command, "--gremlin-parallel", "--gremlin-workers=2", "--gremlin-cache", "--gremlin-report=console"]


def send(pid: int, mode: str) -> None:
    """Send the signal of ``mode`` to the process ``pid``, or to the process group it leads for the group modes."""
    if mode in {"int-group", "int-group-uv"}:
        os.killpg(pid, MODES[mode])
    else:
        os.kill(pid, MODES[mode])


def run(root: Path, mode: str | None) -> tuple[int, str]:
    process = subprocess.Popen(  # noqa: S603
        pytest_command(mode), cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True
    )
    assert process.stdout is not None  # noqa: S101
    seen, sent, pool_started = b"", False, None
    while True:
        # not a read to the end of the pipe: a worker that outlives a killed pytest holds it open
        if select.select([process.stdout], [], [], 0.5)[0]:
            chunk = os.read(process.stdout.fileno(), 65536)
            if not chunk:
                break
            seen += chunk
        elif process.poll() is not None:
            break
        if pool_started is None and b"Starting parallel" in seen:
            pool_started = time.monotonic()
        if mode and not sent and f"Progress {SEND_AT}/".encode() in seen:
            send(process.pid, mode)
            sent = True
            finished = seen.decode(errors="replace").replace("\r", "\n").strip().splitlines()[-1]
            since = "the pool start unseen"
            if pool_started is not None:
                since = f"{time.monotonic() - pool_started:.1f} s after the pool started"
            print(f"{mode}: signal sent {since}, at {finished!r}")
    process.wait()
    with contextlib.suppress(ProcessLookupError):
        # what a killed pytest left behind in its group; gremlins' test commands run in sessions of their own, are not
        # reached and are left to end by themselves (a test here sleeps at most 3 s)
        os.killpg(process.pid, signal.SIGKILL)
    return process.returncode, seen.decode(errors="replace")


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in {*MODES, "none"}:  # noqa: PLR2004 -- the script and the mode
        print(__doc__, file=sys.stderr)
        return 2
    mode = None if argv[1] == "none" else argv[1]
    with tempfile.TemporaryDirectory(prefix="gremlins-signal-") as tmp:
        root = Path(tmp)
        build(root, slow_mutants=mode == "term-late")
        started = time.monotonic()
        status, _ = run(root, mode)
        print(
            f"{argv[1]}: first run exit {status} after {time.monotonic() - started:.0f} s; verdicts kept: {rows(root)}"
        )
        if mode:
            status, text = run(root, None)
            hits = [line.strip() for line in text.replace("\r", "\n").splitlines() if "from cache" in line]
            print(f"second run exit {status}; {hits[0] if hits else 'no verdict from the cache'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
