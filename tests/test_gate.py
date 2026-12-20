"""The validation gate script is the single definition of "green", for CI and developers alike."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
PYRIGHT_FAILURE = 3
SCRIPT = ROOT / "scripts" / "gate.py"
spec = importlib.util.spec_from_file_location("gate", SCRIPT)
assert spec is not None
assert spec.loader is not None
gate = importlib.util.module_from_spec(spec)
sys.modules["gate"] = gate
spec.loader.exec_module(gate)


def _commands(steps: tuple[tuple[str, tuple[str, ...]], ...]) -> list[str]:
    return [" ".join(argv) for _title, argv in steps]


def test_the_gate_runs_every_required_check_in_check_only_mode() -> None:
    """The checks CI cannot do without; the order, flags and extra steps of ``STEPS`` are the script's to change."""
    commands = _commands(gate.STEPS)
    for tool in ("ruff format --check", "ruff check", "pyright", "mypy", "pytest", "pip-audit", "uv build"):
        assert any(command.startswith(tool) for command in commands), tool
    assert "mypy --platform win32" in commands, "the Windows type check is the only one of its kind"
    assert all("-W error" in c for c in commands if c.startswith("pytest")), "warnings fail every pytest step"


def test_fix_mode_only_adds_autofixes_before_the_same_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[str] = []
    monkeypatch.setattr(gate, "run_step", lambda _title, argv: ran.append(" ".join(argv)) or 0)
    assert gate.main(["--fix"]) == 0
    assert ran == ["ruff format", "ruff check --fix", *_commands(gate.STEPS)]


def test_the_gate_stops_at_the_first_failing_step(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[str] = []

    def run_step(_title: str, argv: tuple[str, ...]) -> int:
        ran.append(" ".join(argv))
        return PYRIGHT_FAILURE if argv == ("pyright",) else 0

    monkeypatch.setattr(gate, "run_step", run_step)
    assert gate.main([]) == PYRIGHT_FAILURE
    assert ran == ["ruff format --check", "ruff check", "pyright"]


def test_tools_run_in_the_locked_environment_except_uv_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[list[str]] = []
    monkeypatch.setattr(
        gate.subprocess, "run", lambda argv, **_: ran.append(argv) or subprocess.CompletedProcess(argv, 0)
    )
    assert gate.run_step("type check", ("mypy", "--platform", "win32")) == 0
    assert gate.run_step("build", ("uv", "build")) == 0
    assert ran == [["uv", "run", "mypy", "--platform", "win32"], ["uv", "build"]]
