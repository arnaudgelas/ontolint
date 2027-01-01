"""The supervisor's count of what started (#485), on the pytest-gremlins that ``uv.lock`` pins.

The mutation job does not run on pull requests, and the count depends on how the plugin starts its test commands, which
the other tests only imitate.  This one runs the real plugin in parallel on a project of three modules, each with one
mutant that loops, and cancels the run in the silent wait that follows the last ``Progress``, as a time limit does.  A
version of the plugin that starts its commands in another way fails here.
"""

from __future__ import annotations

import importlib.util
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
from types import ModuleType

import pytest

pytestmark = [
    pytest.mark.slow,  # a mutation run inside each mutant's tests would cost more than it tells
    pytest.mark.skipif(
        sys.platform == "win32", reason="the supervisor imports fcntl, and the mutation job runs on Linux"
    ),
]

ROOT = Path(__file__).parent.parent
MODULES = 3
BUDGET = 240
"""How long the pre-scan, the pool and the first confirmations may take; about 20 s on an idle laptop."""
MODULE = """\
def count(n: int) -> int:
    i = 0
    while i < n:
        i = i + 1
    return i
"""
TEST = """\
import subprocess, sys
from looping.m{n} import count
def test_count() -> None:
    subprocess.run([sys.executable, "-c", "pass"], check=True)  # inherits ACTIVE_GREMLIN, and is no mutant run
    assert count(3) == 3
"""
PROJECT = """\
[tool.pytest.ini_options]
pythonpath = ["src"]
[tool.pytest-gremlins]
paths = ["src/looping"]
operators = ["arithmetic"]
mutant_timeout = 8
"""


def _reader() -> ModuleType:
    spec = importlib.util.spec_from_file_location("mutation_runs_reader", ROOT / "scripts" / "mutation_runs.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _project(root: Path) -> None:
    (root / "src" / "looping").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "src" / "looping" / "__init__.py").touch()
    (root / "pyproject.toml").write_text(PROJECT)
    for n in range(MODULES):
        (root / "src" / "looping" / f"m{n}.py").write_text(MODULE)
        (root / "tests" / f"test_m{n}.py").write_text(TEST.format(n=n))


def _solo_runs(scratch: Path, done: float) -> list[str]:
    """The kinds of the plugin's test commands that the hook saw start after ``done``, in order."""
    (starts,) = scratch.glob("hang-dump-*/starts")
    rows = [line.split() for line in starts.read_text().splitlines()]
    return [kind for kind, _, stamp in rows if kind != "other" and int(stamp) / 1e9 > done]


def test_a_run_cancelled_while_the_plugin_confirms_its_timeouts_counts_what_it_confirmed(tmp_path: Path) -> None:
    project, scratch, log = tmp_path / "project", tmp_path / "scratch", tmp_path / "mutation.log"
    _project(project)
    scratch.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "COV_", "COVERAGE_", "ACTIVE_GREMLIN"))}
    env = {k: v for k, v in env.items() if k not in {"PYTHONPATH", "HANG_DUMP_DIR"}} | {"TMPDIR": str(scratch)}
    command = [sys.executable, str(ROOT / ".github" / "scripts" / "mutation_watchdog.py"), str(log), "0", "--"]
    command += [sys.executable, "-m", "pytest", "-p", "no:randomly", "--gremlins", "--no-cov", "--gremlin-parallel"]
    supervisor = subprocess.Popen(command, cwd=project, env=env, stdout=subprocess.DEVNULL)  # noqa: S603
    done = 0.0
    try:
        deadline = time.monotonic() + BUDGET
        while time.monotonic() < deadline and supervisor.poll() is None:
            if not done and log.exists() and f"Progress {MODULES}/{MODULES}" in log.read_text(encoding="utf-8"):
                done = time.monotonic()
            if done and _solo_runs(scratch, done)[-2:] == ["unmutated", "mutant"]:
                break  # the first confirmation is over and the second has begun
            time.sleep(0.05)
        assert supervisor.poll() is None, log.read_text(encoding="utf-8")
        supervisor.send_signal(signal.SIGINT)
        assert supervisor.wait(60) == 128 + signal.SIGINT
    finally:
        supervisor.kill()
        supervisor.wait()

    said = _reader().starts(log.read_text(encoding="utf-8"))
    counts = re.search(r"(\d+) mutant runs, (\d+) unmutated runs, (\d+) other processes", said)
    assert counts is not None, said
    mutants, unmutated, others = (int(count) for count in counts.groups())
    # Each mutant is run alone, then its tests without it: two mutants reached, one of them confirmed.
    assert (mutants, unmutated) == (2, 1), said
    assert others >= unmutated, said  # each run that got as far as its test started a process of its own
    assert "incomplete" not in said
    assert "recognized" not in said
