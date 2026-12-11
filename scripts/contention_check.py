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
tests.  It needs POSIX process groups, so it runs on Linux or macOS.  It exits 1 when a suite fails or leaves no
usable report: a missing, malformed or empty one, one that disagrees with the suite's exit code, one where every test
was skipped, or one where no test of a timing file ran.
"""

# ruff: noqa: S603, S607 -- runs the project's own pytest through uv.

from __future__ import annotations

import argparse
import contextlib
import math
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET  # noqa: N817 -- the usual name
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from threading import Thread

ROOT = Path(__file__).resolve().parent.parent
TIMING_CALL = re.compile(r"^\s*assert_linear\(", re.MULTILINE)  # a call, not a name that mentions it


@dataclass
class Outcome:
    """What one suite came to."""

    code: int
    seconds: float
    tests: int = 0
    failed: list[str] = field(default_factory=list)
    skipped: int = 0
    problem: str = ""  # why the suite's report cannot be trusted; empty when it can
    ran: frozenset[str] = frozenset()  # the JUnit classnames of the tests that ran (were not skipped)


def timing_files(root: Path = ROOT) -> list[Path]:
    """The test files that call ``assert_linear``: the ones a busy machine could fail."""
    return sorted(
        p
        for p in (root / "tests").glob("test_*.py")
        if TIMING_CALL.search(p.read_text(encoding="utf-8")) and p.name != "test_timing_support.py"
    ) + [root / "tests" / "test_timing_support.py"]


def read_junit(path: Path) -> tuple[int, list[str], int, frozenset[str]]:
    """The test count, the failed test ids (``file::name``), the skipped count of a JUnit XML report, and the
    classnames (``tests.test_x``) of the tests that ran.

    Raises ``ValueError`` when the report is missing, malformed or holds no test:
    a suite that ran nothing proves nothing.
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
    skipped = [c for c in cases if c.find("skipped") is not None]
    ran = frozenset(c.get("classname", "") for c in cases if c.find("skipped") is None)
    return len(cases), failed, len(skipped), ran


def audit(outcome: Outcome, timing: Sequence[Path]) -> str:
    """Why a suite's exit and report do not show that the timing tests ran and held; empty when they do.

    A report that disagrees with the exit code, or in which no timing test ran (pytest options or skips can leave
    them out), is no evidence about them, whatever the exit code says.
    """
    if outcome.problem:
        return outcome.problem
    if outcome.code == 0 and outcome.failed:
        return f"it exited 0 although its report lists {len(outcome.failed)} failed test(s)"
    if outcome.code != 0 and not outcome.failed:
        return f"it exited {outcome.code} although its report lists no failed test"
    if outcome.tests == outcome.skipped:
        return "every test was skipped"
    idle = [
        f"tests/{p.name}"
        for p in timing
        if not any(c == f"tests.{p.stem}" or c.startswith(f"tests.{p.stem}.") for c in outcome.ran)
    ]
    if idle:
        return "no test ran in " + ", ".join(idle)
    return ""


def is_timing(test: str, timing: Sequence[Path]) -> bool:
    """Whether ``test`` lives in one of the ``timing`` files."""
    return any(test.startswith(f"tests/{p.name}::") or f"/{p.name}::" in test for p in timing)


SPIN = "while True:\n    sum(i * i for i in range(10_000))"


Command = Callable[[Path], list[str]]


def pytest_command(paths: Sequence[str]) -> Command:
    """The suite's command, writing its JUnit report to the path it is given."""

    def command(junit: Path) -> list[str]:
        return ["uv", "run", "pytest", "-q", "-n", "auto", "-W", "error", "--no-cov", f"--junitxml={junit}", *paths]

    return command


def _exit_code(proc: subprocess.Popen[bytes]) -> int | None:
    """``proc``'s exit code (minus the signal that ended it), or ``None`` while it runs; ``proc`` is not reaped.

    An unreaped process keeps its id, and so the id of the process group it leads, from being reused: ``_kill`` can
    still signal that group after its leader exited.  ``Popen.poll`` would reap it.
    """
    if proc.returncode is not None:
        return proc.returncode
    info = os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    return None if info is None else _code(info)


def _code(info: os.waitid_result) -> int:
    """The exit code ``waitid`` saw, minus the signal when a signal ended the process (as ``Popen.returncode``)."""
    return info.si_status if info.si_code == os.CLD_EXITED else -info.si_status


def _watch(proc: subprocess.Popen[bytes], launched: float, ended: dict[int, tuple[int, float]], n: int) -> Thread:
    """A thread that puts in ``ended[n]`` ``proc``'s exit code and the seconds from ``launched`` to its exit.

    It blocks in ``waitid`` until the exit, so the time is the exit's, not that of a later poll, and it leaves ``proc``
    unreaped for ``_kill``.  If ``_kill`` reaps it first (the run was abandoned), it records nothing.
    """

    def watch() -> None:
        with contextlib.suppress(ChildProcessError):
            info = os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOWAIT)
            if info is not None:  # without WNOHANG it always is
                ended[n] = (_code(info), time.monotonic() - launched)

    thread = Thread(target=watch, name=f"suite-{n}", daemon=True)
    thread.start()
    return thread


def _kill(proc: subprocess.Popen[bytes]) -> None:
    """Stop the process group ``proc`` leads, then reap ``proc``.

    The group is killed even when its leader already exited: a suite's pytest-xdist workers, or anything else it
    started, can outlive it.  Nothing has reaped the leader yet (see ``_exit_code``), so the group id still names what
    this run started; a group whose members are all gone is a ``ProcessLookupError``, and one left with only the
    zombie leader can be a ``PermissionError`` on macOS.
    """
    if proc.returncode is None:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()


def _tail(path: Path, lines: int = 5) -> str:
    """The last lines of a suite's output, to say why it left no report."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return " / ".join(text.strip().splitlines()[-lines:])


def _outcome(done: tuple[int, float] | None, report: Path, log: Path, abandoned: str, launched: float) -> Outcome:
    """One suite's outcome from its exit (``None``: it never exited) and its JUnit report."""
    code, seconds = done or (-1, time.monotonic() - launched)
    problem = "" if done else abandoned
    try:
        tests, failed, skipped, ran = read_junit(report)
    except ValueError as error:
        detail = _tail(log)
        return Outcome(code, seconds, problem=problem or f"{error}" + (f"; output ended: {detail}" if detail else ""))
    return Outcome(code, seconds, tests, failed, skipped, problem, ran)


def run_side_by_side(command: Command, suites: int, hogs: int, limit: float) -> list[Outcome]:
    """Start ``suites`` copies of ``command`` and ``hogs`` spinning processes, and wait for every suite.

    The hogs spin until the last suite is done (or ``limit`` seconds passed, which abandons the run), so they overlap
    every suite for its whole life; a hog that died early is reported.  Each suite's wall time runs from its own launch
    to its own exit, as a thread waiting on it sees it.  The suites run in their own process groups, so a failure or an
    interrupt stops them all, and what a suite left running when it exited is killed too.
    """
    spinners: list[subprocess.Popen[bytes]] = []
    running: list[subprocess.Popen[bytes]] = []
    try:
        spinners.extend(subprocess.Popen([sys.executable, "-c", SPIN], start_new_session=True) for _ in range(hogs))
        with tempfile.TemporaryDirectory() as scratch:
            reports = [Path(scratch) / f"suite-{n}.xml" for n in range(suites)]
            logs = [Path(scratch) / f"suite-{n}.log" for n in range(suites)]
            ended: dict[int, tuple[int, float]] = {}
            launched: list[float] = []
            watchers: list[Thread] = []
            deadline = time.monotonic() + limit
            for n, (report, log) in enumerate(zip(reports, logs, strict=True)):
                argv = command(report)
                with log.open("wb") as out:
                    running.append(
                        subprocess.Popen(argv, cwd=ROOT, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
                    )
                launched.append(time.monotonic())
                watchers.append(_watch(running[-1], launched[-1], ended, n))
            for watcher in watchers:
                watcher.join(max(0.0, deadline - time.monotonic()))
            codes = dict(ended)  # a suite that ends from here on was abandoned all the same
            hogs_alive = sum(_exit_code(p) is None for p in spinners)
            for proc in running:
                _kill(proc)
            outcomes = [
                _outcome(codes.get(n), reports[n], logs[n], f"abandoned after the {limit:.0f} s limit", launched[n])
                for n in range(suites)
            ]
            if hogs_alive < hogs:
                for o in outcomes:
                    o.problem = o.problem or f"only {hogs_alive} of {hogs} CPU-bound process(es) lasted to the end"
            return outcomes
    finally:
        for proc in running:
            _kill(proc)
        for p in spinners:
            _kill(p)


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
    """Entry point; returns 1 when a suite failed or its run shows nothing about the timing tests."""
    parser = argparse.ArgumentParser(description="Run the suite twice at once beside CPU-bound loops (#362).")
    parser.add_argument("--suites", type=int, default=2)
    parser.add_argument("--hogs", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    parser.add_argument("--timing-only", action="store_true", help="only the files that call assert_linear")
    parser.add_argument("--limit", type=float, default=3600, help="seconds after which the run is abandoned")
    args = parser.parse_args(argv)
    if args.suites < 1:
        parser.error("--suites must be at least 1")
    if args.hogs < 0:
        parser.error("--hogs must not be negative")
    if not math.isfinite(args.limit) or args.limit <= 0:
        parser.error("--limit must be a positive, finite number of seconds")
    if not (hasattr(os, "killpg") and hasattr(os, "waitid")):
        parser.error("this check needs POSIX process groups (os.killpg, os.waitid): run it on Linux or macOS")
    timing = timing_files()
    paths = [str(p.relative_to(ROOT)) for p in timing] if args.timing_only else []
    outcomes = run_side_by_side(command or pytest_command(paths), args.suites, args.hogs, args.limit)
    for o in outcomes:
        o.problem = audit(o, timing)
    print(render(outcomes, args.hogs, timing, "the timing files" if args.timing_only else "the full suite"), end="")
    return 1 if any(o.code != 0 or o.problem for o in outcomes) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
