"""``scripts/measure_closure_memory.py`` measures one run over a closure it writes itself (issue #329)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

pytestmark = pytest.mark.slow

ROOT = Path(__file__).parent.parent


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "measure_closure_memory", ROOT / "scripts" / "measure_closure_memory.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["measure_closure_memory"] = module
    spec.loader.exec_module(module)
    return module


script = _script()


@pytest.mark.parametrize("findings", ["few", "many"])
def test_the_closure_it_writes_lints_and_the_run_is_measured(findings: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert script.main(["--files", "3", "--classes", "20", "--findings", findings]) == 0

    row = capsys.readouterr().out.splitlines()[-1]
    assert row.startswith("| 3 x 20 | " + findings + " |")
    assert "MiB" in row and "KiB" in row


def test_few_findings_means_a_small_report_and_many_a_large_one(tmp_path: Path) -> None:
    """The two modes differ in what dominates the memory, which is the point of having both."""
    sizes = {}
    for findings in ("few", "many"):
        directory = tmp_path / findings
        directory.mkdir()
        arguments = script.write_closure(directory, 3, 50, findings)
        assert arguments[0] == "root.ttl" and "--import-dir" in arguments
        sizes[findings] = sum(len(p.read_text(encoding="utf-8")) for p in (directory / "imports").glob("*.ttl"))
    assert sizes["few"] > sizes["many"], "the few-findings files carry the definitions that silence the findings"


def test_a_run_that_fails_is_reported_not_measured(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(script, "measure", lambda *_: (2, 0, 0.0))

    assert script.main(["--files", "1", "--classes", "1"]) == 1
    assert "exited 2" in capsys.readouterr().err
