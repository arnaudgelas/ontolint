"""The seam that replaces a rule family's runner is the only way the tests change the engine's registry (#316).

``engine_seam.use_family_runner`` is worth its place only while two things hold:

* the engine reads ``FAMILY_RUNNERS`` when it runs, on both paths that run a family (``Linter.run`` and
  ``Linter.execute``); a refactor that captured the mapping earlier would leave the tests that use the seam passing
  against the real runner and proving nothing;
* no other test writes into the registry by name, which is the coupling the seam replaced.

The second is checked by reading the source, so it holds a convention and does not make the registry immutable.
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


def test_the_seam_refuses_a_family_the_registry_does_not_have(monkeypatch: pytest.MonkeyPatch) -> None:
    before = dict(engine.FAMILY_RUNNERS)
    with pytest.raises(KeyError, match="not a family"):
        use_family_runner(monkeypatch, "no_such_family", lambda *_a, **_k: None)
    assert before == engine.FAMILY_RUNNERS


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


_MUTATORS = {"update", "pop", "popitem", "clear", "setdefault", "__setitem__", "__delitem__", "__ior__"}
_PATCHERS = {"setattr", "setitem", "delattr", "delitem"}


def _names_the_registry(node: ast.AST) -> bool:
    """Whether ``node`` is the registry by name, as an attribute, a name or a string (``monkeypatch.setattr``)."""
    if isinstance(node, ast.Attribute):
        return node.attr == "FAMILY_RUNNERS"
    if isinstance(node, ast.Name):
        return node.id == "FAMILY_RUNNERS"
    return isinstance(node, ast.Constant) and str(node.value).split(".")[-1] == "FAMILY_RUNNERS"


def writes_to_the_registry(source: str) -> list[int]:
    """The lines that write into ``FAMILY_RUNNERS`` under that name.

    A convention check, not a proof: it reads names, so a write through an alias (``runners = engine.FAMILY_RUNNERS``),
    a helper that is handed the mapping, or ``getattr`` with a built name is not seen.
    """
    lines: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Delete)):
            targets = node.targets if isinstance(node, (ast.Assign, ast.Delete)) else [node.target]
            for target in targets:
                written = target.value if isinstance(target, ast.Subscript) else target
                if _names_the_registry(written):
                    lines.append(node.lineno)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            # A mutating method writes its receiver; a patching function writes what it is handed.
            mutates = node.func.attr in _MUTATORS and _names_the_registry(node.func.value)
            patches = node.func.attr in _PATCHERS and any(_names_the_registry(arg) for arg in node.args[:2])
            if mutates or patches:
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
        "engine.FAMILY_RUNNERS |= x",
        "engine.FAMILY_RUNNERS.popitem()",
        "monkeypatch.setattr('ontolint.engine.FAMILY_RUNNERS', {})",
        "monkeypatch.delattr(engine, 'FAMILY_RUNNERS')",
    ],
)
def test_the_audit_sees_a_write_that_names_the_registry(source: str) -> None:
    assert writes_to_the_registry(source) == [1]


@pytest.mark.parametrize(
    "source",
    [
        "list(engine.FAMILY_RUNNERS)",
        "for m, r in engine.FAMILY_RUNNERS.items(): pass",
        "assert tuple(engine.FAMILY_RUNNERS)[:2] == x",
        "use_family_runner(monkeypatch, 'owl', f)",
        "snapshot.update(engine.FAMILY_RUNNERS)",
    ],
)
def test_the_audit_lets_a_test_read_the_registry(source: str) -> None:
    assert writes_to_the_registry(source) == []


def test_only_the_seam_writes_into_the_registry() -> None:
    offenders = {
        f"{path.name}:{line}"
        for path in sorted(TESTS.rglob("*.py"))
        if path.name not in {"engine_seam.py", Path(__file__).name}
        for line in writes_to_the_registry(path.read_text(encoding="utf-8"))
    }
    assert not offenders, f"go through engine_seam.use_family_runner: {sorted(offenders)}"
