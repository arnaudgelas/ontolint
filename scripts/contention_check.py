"""Run the test suite twice at once beside CPU-bound loops, and say whether the timing tests held (#338, #362).

The linear-time tests (``tests/timing_support.py``) compare a scan with itself at four times the size, on the CPU clock
of the calling thread, so that a busy machine does not fail a correct change.  This is the check that they do: the
full suite runs ``--suites`` times side by side (each with ``-n auto``), while ``--hogs`` processes spin on a CPU, and
the script reports each suite's outcome and every failed test, the timing tests first.

    uv run python scripts/contention_check.py                 # two full suites and one hog per two cores
    uv run python scripts/contention_check.py --timing-only   # the files that call assert_linear: about a minute
    uv run python scripts/contention_check.py --suites 3 --hogs 8

It is a local check, not a scheduled one (decided on #362): run it after changing ``tests/timing_support.py``, a test
that calls ``assert_linear`` or the size of one, and paste its table into the pull request.  Hosted runners share
their cores with other jobs in ways a run cannot control, so a scheduled run would measure the runner as much as the
tests.  It exits 1 when a suite fails or leaves no usable report (a missing, malformed or empty one).
"""

# ruff: noqa: S603, S607 -- runs the project's own pytest through uv.

from __future__ import annotations

import argparse
import multiprocessing
import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET  # noqa: N817 -- the usual name
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TIMING_MARK = "assert_linear("


@dataclass
class Outcome:
    """What one suite came to."""

    code: int
    seconds: float
    tests: int = 0
    failed: list[str] = field(default_factory=list)
    skipped: int = 0
    problem: str = ""  # why the suite's report cannot be trusted; empty when it can


def timing_files(root: Path = ROOT) -> list[Path]:
    """The test files that call ``assert_linear``: the ones a busy machine could fail."""
    return sorted(
        p
        for p in (root / "tests").glob("test_*.py")
        if TIMING_MARK in p.read_text(encoding="utf-8") and p.name != "test_timing_support.py"
    ) + [root / "tests" / "test_timing_support.py"]


def read_junit(path: Path) -> tuple[int, list[str], int]:
    """The test count, the failed test ids (``file::name``) and the skipped count of a JUnit XML report.

    Raises ``ValueError`` when the report is missing, malformed or holds no test: a suite that ran nothing proves nothing.
    """
    if not path.is_file():
        msg = "no JUnit report was written"
        raise ValueError(msg)
    try:
        root = ET.parse(path).getroot()  # noqa: S314 -- written by our own pytest a moment ago
    except ET.ParseError as error:
        msg = f"the JUnit report is malformed ({error})"
        raise ValueError(msg) from error
    cases = list(root.iter("testcase"))
    if not cases:
        msg = "the JUnit report holds no test"
        raise ValueError(msg)
    failed = [
        f"{c.get('classname', '').replace('.', '/')}.py::{c.get('name', '')}"
        for c in cases
        if c.find("failure") is not None or c.find("error") is not None
    ]
    skipped = sum(1 for c in cases if c.find("skipped") is not None)
    return len(cases), failed, skipped


def is_timing(test: str, timing: Sequence[Path]) -> bool:
    """Whether ``test`` lives in one of the ``timing`` files."""
    return any(test.startswith(f"tests/{p.name}::") or f"/{p.name}::" in test for p in timing)


def spin(stop_at: float) -> None:
    """Keep one core busy until ``stop_at`` (``time.monotonic``)."""
    total = 0
    while time.monotonic() < stop_at:
        for i in range(10_000):
            total += i * i


Command = Callable[[Path], list[str]]


def pytest_command(paths: Sequence[str]) -> Command:
    """The suite's command, writing its JUnit report to the path it is given."""

    def command(junit: Path) -> list[str]:
        return ["uv", "run", "pytest", "-q", "-n", "auto", "-W", "error", "--no-cov", f"--junitxml={junit}", *paths]

    return command


def run_side_by_side(command: Command, suites: int, hogs: int, limit: float) -> list[Outcome]:
    """Start ``suites`` copies of ``command`` and ``hogs`` spinning processes, and wait for the suites."""
    stop_at = time.monotonic() + limit
    spinners = [multiprocessing.Process(target=spin, args=(stop_at,), daemon=True) for _ in range(hogs)]
    for p in spinners:
        p.start()
    try:
        with tempfile.TemporaryDirectory() as scratch:
            reports = [Path(scratch) / f"suite-{n}.xml" for n in range(suites)]
            started = time.monotonic()
            running = [
                subprocess.Popen(command(r), cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                for r in reports
            ]
            outcomes = []
            for proc, report in zip(running, reports, strict=True):
                code = proc.wait()
                seconds = time.monotonic() - started
                try:
                    tests, failed, skipped = read_junit(report)
                except ValueError as error:
                    outcomes.append(Outcome(code, seconds, problem=str(error)))
                else:
                    outcomes.append(Outcome(code, seconds, tests, failed, skipped))
            return outcomes
    finally:
        for p in spinners:
            p.terminate()
            p.join()


def render(outcomes: Sequence[Outcome], hogs: int, timing: Sequence[Path], scope: str) -> str:
    """The Markdown table to paste into the pull request."""
    lines = [
        f"{len(outcomes)} suites ({scope}) side by side, each with `-n auto -W error`, beside {hogs} CPU-bound "
        f"process(es), on {os.cpu_count()} cores.",
        "",
        "| Suite | Exit | Tests | Skipped | Failed | Failed tests in timing files | Wall time |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for n, o in enumerate(outcomes, 1):
        timed = [t for t in o.failed if is_timing(t, timing)]
        lines.append(
            f"| {n} | {o.code} | {o.tests} | {o.skipped} | {len(o.failed)} | {len(timed)} | {o.seconds:.0f} s |"
        )
    failed = sorted({t for o in outcomes for t in o.failed}, key=lambda t: (not is_timing(t, timing), t))
    problems = [f"* Suite {n}: {o.problem}" for n, o in enumerate(outcomes, 1) if o.problem]
    if problems:
        lines += ["", "INCOMPLETE, this run proves nothing:", *problems]
    elif not failed:
        lines += ["", "No test failed."]
    if failed:
        lines += ["", "Failed tests, the timing tests first:"]
        lines += [f"* `{t}`" for t in failed]
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None, command: Command | None = None) -> int:
    """Entry point; returns 1 when a suite failed."""
    parser = argparse.ArgumentParser(description="Run the suite twice at once beside CPU-bound loops (#362).")
    parser.add_argument("--suites", type=int, default=2)
    parser.add_argument("--hogs", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    parser.add_argument("--timing-only", action="store_true", help="only the files that call assert_linear")
    parser.add_argument("--limit", type=float, default=3600, help="seconds after which the hogs stop")
    args = parser.parse_args(argv)
    if args.suites < 1:
        parser.error("--suites must be at least 1")
    if args.hogs < 0:
        parser.error("--hogs must not be negative")
    if args.limit <= 0:
        parser.error("--limit must be positive")
    timing = timing_files()
    paths = [str(p.relative_to(ROOT)) for p in timing] if args.timing_only else []
    outcomes = run_side_by_side(command or pytest_command(paths), args.suites, args.hogs, args.limit)
    print(render(outcomes, args.hogs, timing, "the timing files" if args.timing_only else "the full suite"), end="")
    return 1 if any(o.code != 0 or o.problem for o in outcomes) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
