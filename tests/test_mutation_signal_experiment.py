"""``scripts/mutation_signal_experiment.py``: the project it builds, the command it runs and where it sends the signal.

A run takes minutes and signals real processes, so it is not made here (#298 records its output).  What is tested is
what decides a mode's outcome before any run: when a mutant's test fails, which Python runs pytest, and whether the
signal goes to the process or to its group.
"""

from __future__ import annotations

import importlib.util
import signal
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).parent.parent

# the script names SIGKILL and signals process groups, so it cannot even be imported on Windows; its runs are POSIX only
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the signal experiment is POSIX only (SIGKILL, killpg)")


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "mutation_signal_experiment", ROOT / "scripts" / "mutation_signal_experiment.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["mutation_signal_experiment"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def experiment() -> ModuleType:
    return _script()


def _test_of_f0(root: Path) -> list[str]:
    text = (root / "tests" / "test_m.py").read_text(encoding="utf-8")
    body = text.split("def test_f0():\n", 1)[1].split("\n\n", 1)[0]
    return [line.strip() for line in body.splitlines()]


def test_a_mutant_fails_at_once_by_default(experiment: ModuleType, tmp_path: Path) -> None:
    """The assert comes first, so 8 mutants finish before the plugin's first timed commit is due."""
    experiment.build(tmp_path)
    assert _test_of_f0(tmp_path) == ["assert m.f0(1) == 1", "time.sleep(3)"]


def test_term_late_mutants_sleep_before_they_fail(experiment: ModuleType, tmp_path: Path) -> None:
    """``term-late`` puts the sleep first, so 8 mutants take longer than the 5 s between timed commits."""
    experiment.build(tmp_path, slow_mutants=True)
    assert _test_of_f0(tmp_path) == ["time.sleep(3)", "assert m.f0(1) == 1"]


def test_the_project_has_one_mutable_function_per_test(experiment: ModuleType, tmp_path: Path) -> None:
    experiment.build(tmp_path)
    module = (tmp_path / "m.py").read_text(encoding="utf-8")
    tests = (tmp_path / "tests" / "test_m.py").read_text(encoding="utf-8")
    assert module.count("def f") == tests.count("def test_f") == experiment.MUTANTS
    assert "cache = true" in (tmp_path / "pyproject.toml").read_text(encoding="utf-8")


@pytest.mark.parametrize("mode", [None, "int", "int-group", "term", "term-late", "kill"])
def test_pytest_runs_under_this_interpreter(experiment: ModuleType, mode: str | None) -> None:
    command = experiment.pytest_command(mode)
    assert command[:3] == [sys.executable, "-m", "pytest"]
    assert {"--gremlins", "--gremlin-parallel", "--gremlin-cache"} <= set(command)


def test_int_group_uv_runs_pytest_under_uv_with_this_repository(experiment: ModuleType) -> None:
    """The temporary project is no uv project, so uv is pointed at the repository, without a sync."""
    command = experiment.pytest_command("int-group-uv")
    assert command[: command.index("-m")] == ["uv", "run", "--no-sync", "--project", str(ROOT.resolve()), "python"]
    assert command[command.index("-m") :] == experiment.pytest_command(None)[1:]


@pytest.mark.parametrize(
    ("mode", "call", "sig"),
    [
        ("int", "kill", "SIGINT"),
        ("int-group", "killpg", "SIGINT"),
        ("int-group-uv", "killpg", "SIGINT"),
        ("term", "kill", "SIGTERM"),
        ("term-late", "kill", "SIGTERM"),
        ("kill", "kill", "SIGKILL"),
    ],
)
def test_the_signal_goes_to_the_process_or_its_group(
    experiment: ModuleType, monkeypatch: pytest.MonkeyPatch, mode: str, call: str, sig: str
) -> None:
    sent: list[tuple[str, int, int]] = []
    monkeypatch.setattr(experiment.os, "kill", lambda pid, s: sent.append(("kill", pid, s)))
    monkeypatch.setattr(experiment.os, "killpg", lambda pid, s: sent.append(("killpg", pid, s)))
    experiment.send(4242, mode)
    assert sent == [(call, 4242, getattr(signal, sig))]  # named: Windows has no SIGKILL


def test_every_mode_is_covered_above(experiment: ModuleType) -> None:
    assert set(experiment.MODES) == {"int", "int-group", "int-group-uv", "term", "term-late", "kill"}


def test_the_runs_the_policy_records_had_30_mutants_two_workers_and_the_signal_at_the_eighth(
    experiment: ModuleType,
) -> None:
    """docs/mutation-policy.md records each mode's outcome for this shape; another shape would need new runs."""
    assert (experiment.MUTANTS, experiment.SEND_AT) == (30, 8)
    for mode in [None, *experiment.MODES]:
        assert "--gremlin-workers=2" in experiment.pytest_command(mode)
