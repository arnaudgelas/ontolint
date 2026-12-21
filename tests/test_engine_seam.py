"""The seam that replaces a rule family's runner is the only way the tests change the engine's registry (#316).

``engine_seam.use_family_runner`` is worth its place only while two things hold, and nothing else says so:

* the engine reads ``FAMILY_RUNNERS`` when it runs, on both paths that run a family (``Linter.run`` and
  ``Linter.execute``); a refactor that captured the mapping earlier would leave the tests that use the seam passing
  against the real runner and proving nothing;
* no other test writes into the registry, which is the coupling the seam replaced.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from engine_seam import use_family_runner
from rdflib import Graph
from test_differential import FIXTURES

from ontolint import engine
from ontolint.linter import Linter

TESTS = Path(__file__).parent
BASE = "https://example.org/"


def _linter() -> Linter:
    return Linter(Graph().parse(FIXTURES / "kitchen_sink.ttl"), None, base=BASE)


def test_the_replaced_runner_is_the_one_the_engine_runs_on_both_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    real = engine.FAMILY_RUNNERS["lexical"]
    calls: list[str] = []

    def spy(_ctx: object) -> None:
        calls.append("spy")

    use_family_runner(monkeypatch, "lexical", spy)

    _linter().run()
    assert calls == ["spy"]
    _linter().execute(["LEX"])
    assert calls == ["spy", "spy"]
    assert engine.FAMILY_RUNNERS["lexical"] is spy
    assert real is not spy


def test_the_seam_replaces_the_registry_on_a_copy_and_gives_the_real_one_back(monkeypatch: pytest.MonkeyPatch) -> None:
    original = engine.FAMILY_RUNNERS
    real = dict(original)

    def spy(_ctx: object) -> None:
        raise AssertionError("not run")

    with monkeypatch.context() as scope:
        use_family_runner(scope, "owl", spy)
        assert engine.FAMILY_RUNNERS is not original
        assert original == real

    assert engine.FAMILY_RUNNERS is original
    assert real == engine.FAMILY_RUNNERS


def _names_the_registry(node: ast.AST) -> bool:
    """Whether ``node`` is the registry by name, as an attribute, a name or a string (``monkeypatch.setattr``)."""
    if isinstance(node, ast.Attribute):
        return node.attr == "FAMILY_RUNNERS"
    if isinstance(node, ast.Name):
        return node.id == "FAMILY_RUNNERS"
    return isinstance(node, ast.Constant) and node.value == "FAMILY_RUNNERS"


def writes_to_the_registry(source: str) -> list[int]:
    """The lines that assign into, delete from, replace or patch ``FAMILY_RUNNERS``."""
    lines: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Delete)):
            targets = node.targets if isinstance(node, (ast.Assign, ast.Delete)) else [node.target]
            for target in targets:
                if isinstance(target, ast.Subscript) and _names_the_registry(target.value):
                    lines.append(node.lineno)
                if _names_the_registry(target):
                    lines.append(node.lineno)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            patches = node.func.attr in {"setattr", "setitem", "delitem", "update", "pop", "clear", "setdefault"}
            if patches and any(_names_the_registry(arg) for arg in [node.func.value, *node.args]):
                lines.append(node.lineno)
    return sorted(set(lines))


@pytest.mark.parametrize(
    "source",
    [
        "engine.FAMILY_RUNNERS['owl'] = f",
        "del engine.FAMILY_RUNNERS['owl']",
        "FAMILY_RUNNERS = {}",
        "monkeypatch.setitem(engine.FAMILY_RUNNERS, 'owl', f)",
        "monkeypatch.setattr(engine, 'FAMILY_RUNNERS', {})",
        "monkeypatch.delitem(engine.FAMILY_RUNNERS, 'owl')",
        "engine.FAMILY_RUNNERS.update(x)",
    ],
)
def test_the_audit_sees_every_way_to_write_into_the_registry(source: str) -> None:
    assert writes_to_the_registry(source) == [1]


@pytest.mark.parametrize(
    "source",
    [
        "list(engine.FAMILY_RUNNERS)",
        "for m, r in engine.FAMILY_RUNNERS.items(): pass",
        "assert tuple(engine.FAMILY_RUNNERS)[:2] == x",
        "use_family_runner(monkeypatch, 'owl', f)",
    ],
)
def test_the_audit_lets_a_test_read_the_registry(source: str) -> None:
    assert writes_to_the_registry(source) == []


def test_only_the_seam_writes_into_the_registry() -> None:
    offenders = {
        f"{path.name}:{line}"
        for path in sorted(TESTS.glob("*.py"))
        if path.name not in {"engine_seam.py", Path(__file__).name}
        for line in writes_to_the_registry(path.read_text(encoding="utf-8"))
    }
    assert not offenders, f"go through engine_seam.use_family_runner: {sorted(offenders)}"
