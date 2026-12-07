"""The negative controls of the linear-time tests stay runnable (#361).

``scripts/run_timing_controls.py`` runs each control against its tests in pytest processes of their own, which is too
slow for the gate.  What is checked here is that it can run: every row names a control and a test that exist, every
control names a callable its tests time, and a control installed on a linear callable makes ``assert_linear`` fail.
"""

from __future__ import annotations

import importlib
import importlib.util
import re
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
    spec.loader.exec_module(module)
    return module


runner = _runner()


def test_every_control_has_a_row_and_every_row_a_control() -> None:
    assert {control for control, _ in runner.ROWS} == set(timing_controls.CONTROLS)


@pytest.mark.parametrize(("control", "test"), runner.ROWS, ids=[f"{c}-{t.split('::')[1]}" for c, t in runner.ROWS])
def test_every_row_names_a_test_and_a_parameter_that_exist(control: str, test: str) -> None:
    path, name = test.split("::")
    function, _, parameter = name.partition("[")
    source = (ROOT / path).read_text(encoding="utf-8")
    assert re.search(rf"^def {re.escape(function)}\(", source, re.MULTILINE), test
    if parameter:
        assert f'"{parameter.rstrip("]")}"' in source, test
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
