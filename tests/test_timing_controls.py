"""The negative controls of the linear-time tests stay runnable (#361).

``scripts/run_timing_controls.py`` runs each control against its tests in pytest processes of their own, which is too
slow for the gate.  What is checked here is that it can run: every row names a control and a test that exist, every
control names a callable its tests time, and a control installed on a linear callable makes ``assert_linear`` fail.
"""

from __future__ import annotations

import importlib
import importlib.util
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest
import timing_controls
from timing_support import SIZE_FACTOR, assert_linear

ROOT = Path(__file__).parent.parent


def _runner() -> ModuleType:
    spec = importlib.util.spec_from_file_location("timing_controls_runner", ROOT / "scripts" / "run_timing_controls.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # a dataclass looks its module up
    spec.loader.exec_module(module)
    return module


runner = _runner()


def test_every_control_has_a_row_and_every_row_a_control() -> None:
    assert {control for control, _ in runner.ROWS} == set(timing_controls.CONTROLS)


def test_no_two_rows_share_a_test() -> None:
    # A test that times two callables could fail on one and be counted as having seen the other's control (PR #393).
    tests = [test for _, test in runner.ROWS]
    assert len(set(tests)) == len(tests)


def _ids(parameter: str, source: str) -> bool:
    """Whether ``parameter`` is ids written in ``source`` joined by "-", as pytest joins stacked parametrizations."""
    if f'"{parameter}"' in source:
        return True
    return any(
        f'"{parameter[:i]}"' in source and _ids(parameter[i + 1 :], source) for i, c in enumerate(parameter) if c == "-"
    )


@pytest.mark.parametrize(("control", "test"), runner.ROWS, ids=[f"{c}-{t.split('::')[1]}" for c, t in runner.ROWS])
def test_every_row_names_a_test_and_a_parameter_that_exist(control: str, test: str) -> None:
    path, name = test.split("::")
    function, _, parameter = name.partition("[")
    source = (ROOT / path).read_text(encoding="utf-8")
    assert re.search(rf"^def {re.escape(function)}\(", source, re.MULTILINE), test
    if parameter:
        assert _ids(parameter.rstrip("]"), source), test
    module = timing_controls.CONTROLS[control].module
    assert module.startswith("ontolint.") or Path(path).stem == module, "a test module's name wraps its own import"


@pytest.mark.parametrize("name", sorted(timing_controls.CONTROLS))
def test_every_control_wraps_a_callable_that_exists(name: str) -> None:
    control = timing_controls.CONTROLS[name]
    *path, attribute = control.attribute.split(".")
    if control.module.startswith("ontolint."):
        owner: object = importlib.import_module(control.module)
        for part in path:
            owner = getattr(owner, part)
        assert callable(getattr(owner, attribute))
    else:  # a test module: the name is imported into it, and the control wraps that import
        source = (ROOT / "tests" / f"{control.module}.py").read_text(encoding="utf-8")
        assert re.search(rf"^from ontolint[\w.]* import [^\n]*\b{attribute}\b|^    {attribute},$", source, re.MULTILINE)


def _linear(data: str) -> int:
    return sum(1 for c in data if c == "a")


def test_a_control_makes_a_linear_callable_fail_the_ratio(monkeypatch: pytest.MonkeyPatch) -> None:
    guarded = ModuleType("guarded_for_the_control")
    guarded.scan = _linear  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, guarded.__name__, guarded)
    small, large = "a" * 20_000, "a" * 20_000 * SIZE_FACTOR
    assert_linear(lambda: guarded.scan(small), lambda: guarded.scan(large))  # type: ignore[attr-defined]

    monkeypatch.setitem(
        timing_controls.CONTROLS,
        "probe",
        timing_controls.Control(guarded.__name__, "scan", lambda: timing_controls.quadratic(timing_controls._first)),  # noqa: SLF001
    )
    monkeypatch.setattr(timing_controls, "BASE", 300_000)
    timing_controls.install("probe")

    with pytest.raises(AssertionError, match="times the input took"):
        assert_linear(lambda: guarded.scan(small), lambda: guarded.scan(large))  # type: ignore[attr-defined]


def test_an_unknown_control_or_a_module_that_is_not_imported_is_named() -> None:
    with pytest.raises(KeyError):
        timing_controls.install("no-such-control")
    with pytest.raises(LookupError, match="not imported"):
        timing_controls._module("module_nobody_imported")  # noqa: SLF001


TEST = "tests/test_x.py::test_the_scan_is_linear"
RATIO_FAILURE = (
    f"E   AssertionError: 4 times the input took 1s against 0.1s: 10.0x, not about 4x\nFAILED {TEST} - AssertionError"
)


def _outcome(monkeypatch: pytest.MonkeyPatch, code: int, stdout: str = "", stderr: str = "") -> object:
    done = subprocess.CompletedProcess([], code, stdout, stderr)
    monkeypatch.setattr(runner.subprocess, "run", lambda *_a, **_k: done)
    return runner.run(TEST, "sniff", None)


@pytest.mark.parametrize(
    ("code", "stdout", "stderr", "detected"),
    [
        (1, RATIO_FAILURE, "", True),
        (0, "1 passed", "", False),
        (1, f"E   assert 1 == 2\nFAILED {TEST} - assert 1 == 2", "", False),  # another assertion
        (1, "E   AssertionError: 5.0x, not about 4x\nFAILED tests/other.py::test_y - x", "", False),  # another test
        (1, "ERROR collecting tests/test_x.py", "", False),
        (2, "interrupted", "", False),
        (3, "INTERNALERROR> boom", "", False),
        (4, "", "usage: pytest", False),
        (5, "no tests ran", "", False),
    ],
)
def test_a_control_is_seen_only_by_the_ratio_failure_of_its_own_test(
    monkeypatch: pytest.MonkeyPatch, code: int, stdout: str, stderr: str, detected: bool
) -> None:
    outcome = _outcome(monkeypatch, code, stdout, stderr)
    assert outcome.detected is detected  # type: ignore[attr-defined]
    assert outcome.passed is (code == 0)  # type: ignore[attr-defined]
    assert outcome.broken is (code != 0 and not detected)  # type: ignore[attr-defined]


@pytest.mark.parametrize("code", [2, 3, 4, 5])
def test_the_runner_exits_nonzero_and_says_why_when_pytest_itself_fails(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], code: int
) -> None:
    """A run that exits 0 without a control and ``code`` with it is not a detection."""
    monkeypatch.setattr(runner, "ROWS", (("sniff", TEST),))
    clean = subprocess.CompletedProcess([], 0, "1 passed", "")
    broken = subprocess.CompletedProcess([], code, "INTERNALERROR> boom", "")
    monkeypatch.setattr(runner.subprocess, "run", lambda _argv, env, **_k: broken if "CONTROL" in env else clean)

    assert runner.main([]) == 1
    captured = capsys.readouterr()
    assert "BROKEN" in captured.out and f"exit {code}" in captured.out
    assert "INTERNALERROR> boom" in captured.err


def test_the_runner_accepts_a_control_that_fails_its_ratio(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "ROWS", (("sniff", TEST),))
    clean = subprocess.CompletedProcess([], 0, "1 passed", "")
    seen = subprocess.CompletedProcess([], 1, RATIO_FAILURE, "")
    monkeypatch.setattr(runner.subprocess, "run", lambda _argv, env, **_k: seen if "CONTROL" in env else clean)

    assert runner.main([]) == 0
