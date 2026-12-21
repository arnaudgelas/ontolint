"""Does a stop before the timeout let pytest-gremlins keep the verdicts it has (issue #298)?

    uv run python scripts/mutation_signal_experiment.py {int|int-group|term|kill|none}

pytest-gremlins batches the verdicts and commits them to ``.gremlins_cache/results.db`` when the session closes.  This
builds a project of 30 mutants in a temporary directory (a test of 3 s each, two workers), starts the run in a session
of its own with the cache on, sends the signal to the pytest process (``int-group``: to its process group) once 8
mutants have finished, counts the rows of ``results.db``, then runs it again without a signal and prints how many
verdicts came from the cache.  The run is started by this script, not by a background shell: a command started in the
background of a non-interactive shell ignores SIGINT, which is how the first attempt of #298 learnt nothing.  Takes
about three minutes per mode.  Nothing is written outside the temporary directory.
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

MODES = {"int": signal.SIGINT, "int-group": signal.SIGINT, "term": signal.SIGTERM, "kill": signal.SIGKILL}
MUTANTS = 30
SEND_AT = 8


def build(root: Path) -> None:
    (root / "tests").mkdir()
    (root / "m.py").write_text(
        "".join(f"def f{i}(x):\n    return x + {i}\n\n" for i in range(MUTANTS)), encoding="utf-8"
    )
    tests = "import time\nimport m\n\n" + "".join(
        f"def test_f{i}():\n    assert m.f{i}(1) == {1 + i}\n    time.sleep(3)\n\n" for i in range(MUTANTS)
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


def run(root: Path, mode: str | None) -> tuple[int, str]:
    command = [sys.executable, "-m", "pytest", "-p", "no:randomly", "-p", "no:cacheprovider", "--gremlins"]
    command += ["--gremlin-parallel", "--gremlin-workers=2", "--gremlin-cache", "--gremlin-report=console"]
    process = subprocess.Popen(  # noqa: S603
        command, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True
    )
    assert process.stdout is not None  # noqa: S101
    seen, sent = b"", False
    while True:
        # not a read to the end of the pipe: a worker that outlives a killed pytest holds it open
        if select.select([process.stdout], [], [], 0.5)[0]:
            chunk = os.read(process.stdout.fileno(), 65536)
            if not chunk:
                break
            seen += chunk
        elif process.poll() is not None:
            break
        if mode and not sent and f"Progress {SEND_AT}/".encode() in seen:
            if mode == "int-group":
                os.killpg(process.pid, MODES[mode])
            else:
                os.kill(process.pid, MODES[mode])
            sent = True
    process.wait()
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)  # what a killed pytest left behind
    return process.returncode, seen.decode(errors="replace")


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in {*MODES, "none"}:  # noqa: PLR2004 -- the script and the mode
        print(__doc__, file=sys.stderr)
        return 2
    mode = None if argv[1] == "none" else argv[1]
    with tempfile.TemporaryDirectory(prefix="gremlins-signal-") as tmp:
        root = Path(tmp)
        build(root)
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
