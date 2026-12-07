"""``scripts/contention_check.py``: the timing tests under two suites and CPU-bound loops (#362).

The real check runs the whole suite twice and takes minutes; here the suites are a stand-in command that writes a
JUnit report, so what is tested is the orchestration and the reading.
"""

from __future__ import annotations

import importlib.util
import sys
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


def test_the_timing_files_are_those_that_call_assert_linear() -> None:
    names = {p.name for p in script.timing_files()}
    assert {"test_redaction.py", "test_region_ends.py", "test_source_locations.py", "test_syntax.py"} <= names
    assert "test_timing_support.py" in names, "the helper's own tests"
    assert "test_cli.py" not in names


def test_a_junit_report_gives_the_count_the_failures_and_the_skips(tmp_path: Path) -> None:
    report = tmp_path / "r.xml"
    report.write_text(JUNIT, encoding="utf-8")

    assert script.read_junit(report) == (
        4,
        ["tests/test_redaction.py::test_the_scan_is_linear[scheme-run]", "tests/test_cli.py::test_help"],
        1,
    )
    assert script.read_junit(tmp_path / "missing.xml") == (0, [], 0), "a suite that died before writing it"


def test_the_table_lists_the_failed_timing_tests_first() -> None:
    timing = [ROOT / "tests" / "test_redaction.py"]
    outcomes = [
        script.Outcome(1, 120.4, 10, ["tests/test_cli.py::test_help", "tests/test_redaction.py::test_x"], 1),
        script.Outcome(0, 118.0, 10, [], 1),
    ]

    text = script.render(outcomes, 4, timing, "the full suite")

    assert "| 1 | 1 | 10 | 1 | 2 | 1 | 120 s |" in text
    assert "| 2 | 0 | 10 | 1 | 0 | 0 | 118 s |" in text
    assert text.index("test_redaction.py::test_x") < text.index("test_cli.py::test_help")
    assert "beside 4 CPU-bound process(es)" in text


def _fake_suite(junit_text: str, code: int) -> object:
    def command(junit: Path) -> list[str]:
        write = f"import pathlib, sys; pathlib.Path({str(junit)!r}).write_text({junit_text!r}); sys.exit({code})"
        return [sys.executable, "-c", write]

    return command


def test_the_suites_run_side_by_side_and_a_failed_one_fails_the_check(capsys: pytest.CaptureFixture[str]) -> None:
    passing = JUNIT.replace('<failure message="4 times the input took">...</failure>', "").replace(
        '<error message="boom"/>', ""
    )
    assert script.main(["--suites", "2", "--hogs", "1", "--limit", "5"], _fake_suite(passing, 0)) == 0
    out = capsys.readouterr().out
    assert "2 suites (the full suite) side by side" in out and "No test failed." in out

    assert script.main(["--suites", "2", "--hogs", "1", "--limit", "5"], _fake_suite(JUNIT, 1)) == 1
    assert "* `tests/test_redaction.py::test_the_scan_is_linear[scheme-run]`" in capsys.readouterr().out


def test_the_default_command_runs_the_whole_suite_or_the_timing_files() -> None:
    whole = script.pytest_command([])(Path("r.xml"))
    assert whole[:3] == ["uv", "run", "pytest"] and "-W" in whole and "--junitxml=r.xml" in whole
    assert whole[-1] == "--junitxml=r.xml", "no path: the whole suite"
    assert script.pytest_command(["tests/test_syntax.py"])(Path("r.xml"))[-1] == "tests/test_syntax.py"
