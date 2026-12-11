"""``scripts/contention_check.py``: the timing tests under two suites and CPU-bound loops (#362).

The real check runs the whole suite twice and takes minutes; here the suites are a stand-in command that writes a
JUnit report, so what is tested is the orchestration and the reading.
"""

from __future__ import annotations

import importlib.util
import os
import signal
import sys
import time
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).parent.parent


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("contention_check", ROOT / "scripts" / "contention_check.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["contention_check"] = module
    spec.loader.exec_module(module)
    return module


script = _script()

JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" tests="4">
<testcase classname="tests.test_redaction" name="test_the_scan_is_linear[scheme-run]" time="0.5">
  <failure message="4 times the input took">...</failure></testcase>
<testcase classname="tests.test_cli" name="test_help" time="0.1"><error message="boom"/></testcase>
<testcase classname="tests.test_cli" name="test_ok" time="0.1"/>
<testcase classname="tests.test_cli" name="test_skip" time="0.0"><skipped message="windows"/></testcase>
</testsuite></testsuites>
"""
PASSING = JUNIT.replace('<failure message="4 times the input took">...</failure>', "").replace(
    '<error message="boom"/>', ""
)


def test_the_timing_files_are_those_that_call_assert_linear() -> None:
    names = {p.name for p in script.timing_files()}
    assert {"test_redaction.py", "test_region_ends.py", "test_source_locations.py", "test_syntax.py"} <= names
    assert "test_timing_support.py" in names, "the helper's own tests"
    assert "test_cli.py" not in names
    assert "test_contention_check.py" not in names, "a test named after assert_linear does not call it"


def test_a_junit_report_gives_the_count_the_failures_and_the_skips(tmp_path: Path) -> None:
    report = tmp_path / "r.xml"
    report.write_text(JUNIT, encoding="utf-8")

    assert script.read_junit(report) == (
        4,
        ["tests/test_redaction.py::test_the_scan_is_linear[scheme-run]", "tests/test_cli.py::test_help"],
        1,
        frozenset({"tests.test_redaction", "tests.test_cli"}),
    )


@pytest.mark.parametrize(
    ("text", "why"),
    [
        (None, "no JUnit report"),
        ("<testsuites", "malformed"),
        ('<testsuites><testsuite name="pytest" tests="0"/></testsuites>', "no test"),
    ],
)
def test_a_missing_malformed_or_empty_report_is_refused(tmp_path: Path, text: str | None, why: str) -> None:
    report = tmp_path / "r.xml"
    if text is not None:
        report.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=why):
        script.read_junit(report)


def test_the_table_lists_the_failed_timing_tests_first() -> None:
    timing = [ROOT / "tests" / "test_redaction.py"]
    outcomes = [
        script.Outcome(1, 120.4, 10, ["tests/test_cli.py::test_help", "tests/test_redaction.py::test_x"], 1),
        script.Outcome(0, 118.0, 10, [], 1),
    ]

    text = script.render(outcomes, 4, timing, "the full suite")

    assert "Failed tests in timing files" in text
    assert "| 1 | 1 | 10 | 1 | 2 | 1 | 120 s |" in text
    assert "| 2 | 0 | 10 | 1 | 0 | 0 | 118 s |" in text
    assert text.index("test_redaction.py::test_x") < text.index("test_cli.py::test_help")
    assert "beside 4 CPU-bound process(es)" in text


def _covering(junit_text: str) -> str:
    """``junit_text`` with a passing test in each timing file, as a real run of the suite has."""
    cases = "".join(
        f'<testcase classname="tests.{p.stem}" name="test_linear" time="1"/>' for p in script.timing_files()
    )
    return junit_text.replace("</testsuite>", cases + "</testsuite>")


def _fake_suite(junit_text: str, code: int) -> object:
    def command(junit: Path) -> list[str]:
        write = f"import pathlib, sys; pathlib.Path({str(junit)!r}).write_text({junit_text!r}); sys.exit({code})"
        return [sys.executable, "-c", write]

    return command


def test_the_suites_run_side_by_side_and_a_failed_one_fails_the_check(capsys: pytest.CaptureFixture[str]) -> None:
    assert script.main(["--suites", "2", "--hogs", "1", "--limit", "5"], _fake_suite(_covering(PASSING), 0)) == 0
    out = capsys.readouterr().out
    assert "2 suites (the full suite) side by side" in out and "No test failed." in out

    assert script.main(["--suites", "2", "--hogs", "1", "--limit", "5"], _fake_suite(_covering(JUNIT), 1)) == 1
    out = capsys.readouterr().out
    assert "* `tests/test_redaction.py::test_the_scan_is_linear[scheme-run]`" in out and "INCOMPLETE" not in out


def test_a_suite_whose_exit_and_report_disagree_fails_the_check(capsys: pytest.CaptureFixture[str]) -> None:
    assert script.main(["--suites", "1", "--hogs", "0", "--limit", "5"], _fake_suite(_covering(JUNIT), 0)) == 1
    out = capsys.readouterr().out
    assert "INCOMPLETE" in out and "exited 0 although its report lists 2 failed test(s)" in out


@pytest.mark.parametrize(
    ("outcome", "why"),
    [
        (script.Outcome(0, 1, 4, ["tests/test_cli.py::test_help"], 0), "exited 0 although its report lists 1"),
        (script.Outcome(3, 1, 4, [], 0), "exited 3 although its report lists no failed test"),
        (script.Outcome(0, 1, 4, [], 4), "every test was skipped"),
        (script.Outcome(0, 1, 4, [], 1, ran=frozenset({"tests.test_cli"})), "no test ran in tests/test_syntax.py"),
        (script.Outcome(-1, 1, problem="abandoned"), "abandoned"),
    ],
)
def test_a_run_that_does_not_show_the_timing_tests_holding_is_refused(outcome: object, why: str) -> None:
    timing = [ROOT / "tests" / "test_syntax.py"]
    assert why in script.audit(outcome, timing)


def test_a_run_where_each_timing_file_ran_and_held_passes_the_audit() -> None:
    timing = [ROOT / "tests" / "test_syntax.py", ROOT / "tests" / "test_timing_support.py"]
    ran = frozenset({"tests.test_syntax", "tests.test_timing_support.TestRatio"})
    assert script.audit(script.Outcome(0, 1, 4, [], 1, ran=ran), timing) == ""
    failed = ["tests/test_syntax.py::test_x"]
    assert script.audit(script.Outcome(1, 1, 4, failed, 1, ran=ran), timing) == "", "a failure is a result, not a gap"


def test_the_default_command_runs_the_whole_suite_or_the_timing_files() -> None:
    whole = script.pytest_command([])(Path("r.xml"))
    assert whole[:3] == ["uv", "run", "pytest"] and "-W" in whole and "--junitxml=r.xml" in whole
    assert whole[-1] == "--junitxml=r.xml", "no path: the whole suite"
    assert script.pytest_command(["tests/test_syntax.py"])(Path("r.xml"))[-1] == "tests/test_syntax.py"


def test_a_suite_that_exits_zero_without_a_report_fails_the_check(capsys: pytest.CaptureFixture[str]) -> None:
    quiet = lambda _junit: [sys.executable, "-c", "pass"]  # noqa: E731 -- exits 0 and writes nothing
    assert script.main(["--suites", "1", "--hogs", "0", "--limit", "5"], quiet) == 1
    out = capsys.readouterr().out
    assert "INCOMPLETE" in out and "no JUnit report" in out and "No test failed." not in out


def test_the_counts_must_make_sense() -> None:
    for bad in (["--suites", "0"], ["--hogs", "-1"], ["--limit", "0"], ["--limit", "inf"], ["--limit", "nan"]):
        with pytest.raises(SystemExit):
            script.main(bad, _fake_suite(JUNIT, 0))


def _sleeping_suite(seconds: float, junit_text: str = JUNIT) -> object:
    def command(junit: Path) -> list[str]:
        code = f"import pathlib, time; time.sleep({seconds}); pathlib.Path({str(junit)!r}).write_text({junit_text!r})"
        return [sys.executable, "-c", code]

    return command


def test_each_suite_is_timed_when_it_exits_not_when_it_is_waited_for() -> None:
    slow_then_fast = iter([2.0, 0.1])

    def command(junit: Path) -> list[str]:
        return _sleeping_suite(next(slow_then_fast))(junit)  # type: ignore[operator]

    first, second = script.run_side_by_side(command, 2, 0, 30)

    assert first.seconds > second.seconds + 1
    assert second.seconds < first.seconds - 1, "the fast suite is not credited with the slow one's duration"


def test_the_hogs_outlast_the_suites_and_are_stopped_after() -> None:
    outcomes = script.run_side_by_side(_sleeping_suite(1.0), 1, 2, 30)  # type: ignore[arg-type]
    assert [o.problem for o in outcomes] == [""], "no hog died before the suite ended"


def test_a_run_past_the_limit_is_abandoned_and_its_processes_are_killed(tmp_path: Path) -> None:
    pidfile = tmp_path / "pid"

    def command(_junit: Path) -> list[str]:
        code = f"import os, pathlib, time; pathlib.Path({str(pidfile)!r}).write_text(str(os.getpid())); time.sleep(60)"
        return [sys.executable, "-c", code]

    (outcome,) = script.run_side_by_side(command, 1, 0, 1.0)

    assert "abandoned" in outcome.problem
    with pytest.raises(ProcessLookupError):
        os.kill(int(pidfile.read_text()), 0)


def test_the_output_of_a_suite_without_a_report_is_kept_to_explain_it() -> None:
    def command(_junit: Path) -> list[str]:
        return [sys.executable, "-c", "print('collection exploded')"]

    (outcome,) = script.run_side_by_side(command, 1, 0, 30)

    assert "no JUnit report" in outcome.problem and "collection exploded" in outcome.problem


def test_a_launch_failure_leaves_no_suite_running(tmp_path: Path) -> None:
    pidfile = tmp_path / "pid"
    calls = []

    def command(_junit: Path) -> list[str]:
        calls.append(1)
        if len(calls) > 1:
            time.sleep(1)  # the first suite is running by now
            return ["/nonexistent/binary"]
        code = f"import os, pathlib, time; pathlib.Path({str(pidfile)!r}).write_text(str(os.getpid())); time.sleep(60)"
        return [sys.executable, "-c", code]

    with pytest.raises(FileNotFoundError):
        script.run_side_by_side(command, 2, 1, 30)

    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not pidfile.exists():
        time.sleep(0.05)
    with pytest.raises(ProcessLookupError):
        os.kill(int(pidfile.read_text()), 0)


def _gone(pid: int, seconds: float = 5) -> bool:
    """Whether ``pid`` is gone within ``seconds``: a killed orphan stays a zombie until init reaps it."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def test_what_a_suite_started_is_killed_even_when_the_suite_already_exited(tmp_path: Path) -> None:
    pidfile = tmp_path / "pid"

    def command(junit: Path) -> list[str]:
        code = (
            "import pathlib, subprocess, sys\n"
            "worker = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            f"pathlib.Path({str(pidfile)!r}).write_text(str(worker.pid))\n"
            f"pathlib.Path({str(junit)!r}).write_text({JUNIT!r})\n"
        )
        return [sys.executable, "-c", code]

    (outcome,) = script.run_side_by_side(command, 1, 0, 30)

    assert (outcome.code, outcome.problem) == (0, ""), "the suite exited on its own, with its report"
    assert _gone(int(pidfile.read_text())), "the worker it left behind was killed with its process group"


def test_a_suite_killed_by_a_signal_reports_the_signal() -> None:
    def command(_junit: Path) -> list[str]:
        return [sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGTERM)"]

    (outcome,) = script.run_side_by_side(command, 1, 0, 30)

    assert outcome.code == -signal.SIGTERM


def test_a_suite_is_timed_from_its_own_launch_not_from_the_last_one() -> None:
    calls = []

    def command(junit: Path) -> list[str]:
        calls.append(1)
        if len(calls) > 1:
            time.sleep(1.5)  # the first suite has long exited by the time the second is launched
        return _sleeping_suite(0)(junit)  # type: ignore[operator]

    first, second = script.run_side_by_side(command, 2, 0, 30)

    assert first.seconds < 1 and second.seconds < 1, (first.seconds, second.seconds)


def test_without_posix_process_groups_the_check_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(os, "waitid", raising=False)
    with pytest.raises(SystemExit):
        script.main(["--suites", "1", "--hogs", "0"], _fake_suite(JUNIT, 0))
