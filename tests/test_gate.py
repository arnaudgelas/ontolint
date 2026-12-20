"""The validation gate script is the single definition of "green", for CI and developers alike."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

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
    """The checks CI cannot do without; the order and the extra steps of ``STEPS`` are the script's to change."""
    commands = _commands(gate.STEPS)
    for tool in ("ruff format --check", "ruff check", "pyright", "mypy", "pytest", "pip-audit", "uv build"):
        assert any(command.startswith(tool) for command in commands), tool
    assert "mypy --platform win32" in commands, "the Windows type check is the only one of its kind"


def test_the_gate_pytest_step_keeps_the_coverage_floor_the_parallelism_and_the_warnings_as_errors() -> None:
    """``pytest --no-cov -W error`` would pass a bare tool-name check and defeat the floor (review of #431)."""
    (steps,) = (argv for _title, argv in gate.STEPS if argv[0] == "pytest")
    assert "-W error" in " ".join(steps), "warnings fail the suite"
    assert "-n auto" in " ".join(steps), "the suite runs in parallel"
    for flag in steps:
        assert flag != "--no-cov", "the coverage floor is the suite's"
        assert not flag.startswith(("--cov-fail-under", "-o", "--override-ini", "-p", "-k", "-m")), flag
    addopts = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["pytest"]["ini_options"][
        "addopts"
    ]
    assert "--cov=ontolint" in addopts
    assert "--cov-fail-under=95" in addopts, "the floor lives in the options every bare pytest run reads"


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


def _workflow(name: str) -> dict[str, Any]:
    """A workflow file parsed as YAML; PyYAML reads the key ``on`` as ``True``, so it is renamed."""
    parsed = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))
    parsed["on"] = parsed.pop(True)
    return parsed


def _runs(workflow: dict[str, Any]) -> list[str]:
    return [step["run"] for job in workflow["jobs"].values() for step in job["steps"] if "run" in step]


def test_ci_and_the_contributor_docs_use_the_gate_script() -> None:
    runs = _runs(_workflow("ci.yml"))
    assert "uv run python scripts/gate.py" in [run.strip() for run in runs], "CI runs the gate"
    for tool in ("pytest", "mypy", "pyright", "ruff", "pip-audit"):
        assert not any(run.strip().startswith(f"uv run {tool}") for run in runs), f"ci.yml runs {tool} outside the gate"
    assert "scripts/gate.py" in (ROOT / "docs" / "adding-rules.md").read_text(encoding="utf-8")
    assert "scripts/gate.py" in (ROOT / "docs" / "development.md").read_text(encoding="utf-8")


def test_smoke_mode_runs_only_the_marked_cross_platform_tests_without_the_suite_wide_coverage_floor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ran: list[list[str]] = []
    monkeypatch.setattr(gate, "run_step", lambda _title, argv: ran.append(list(argv)) or 0)
    assert gate.main(["--smoke"]) == 0
    (argv,) = ran
    assert argv[0] == "pytest"
    assert argv[argv.index("-m") + 1] == "smoke", "only the marked tests"
    assert "--no-cov" in argv, "a selection cannot meet the floor of the whole suite"
    assert "-W" in argv
    assert argv[argv.index("-W") + 1] == "error"
    with pytest.raises(SystemExit):
        gate.main(["--smoke", "--fix"])


def test_the_smoke_workflow_runs_the_smoke_mode_on_all_three_systems_with_least_privilege() -> None:
    workflow = _workflow("smoke.yml")
    job = workflow["jobs"]["smoke"]
    assert [run.strip() for run in _runs(workflow) if "gate.py" in run] == ["uv run python scripts/gate.py --smoke"]
    assert not any("pytest" in run for run in _runs(workflow)), "the job does not call pytest around the gate"
    assert job["strategy"]["matrix"]["os"] == ["ubuntu-latest", "windows-latest", "macos-latest"]
    assert workflow["permissions"] == {"contents": "read"}
    assert "permissions" not in job, "a job cannot widen what the workflow grants"
    assert isinstance(job["timeout-minutes"], int)
    assert "pull_request" in workflow["on"]
