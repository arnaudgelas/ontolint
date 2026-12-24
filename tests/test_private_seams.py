"""The private names no test patches any more, and what the tests use instead (#429, after #315 and #316).

Three private names were still patched by tests after #315.  Each got a decision, recorded here:

* ``RuleContext._message_text`` (``test_baseline_identity.py``, the rewording of every message): **public API**.  The
  tests wrap ``RuleContext.add``, the documented call through which every rule reports (``docs/adding-rules.md``),
  and prefix the message there (``reword_every_message``).  ``_message_text`` is called from ``add`` only, so every
  finding a rule reports is still reworded, and the tests still check that every message carries the prefix.
* ``source_locations._locations`` (a failure inside the locator): **public API** for a test of one index, which calls
  ``build_source_index`` with a ``Graph`` subclass whose prefixes cannot be read, so the failure goes through the
  whole path of the index; **a named test seam** for a test of a whole run, ``locator_seam.break_the_locator``,
  because no input file makes the locator fail (a failure there is a bug, which is why the run guards against it)
  and the run parses its own graphs.  The seam patches only public names: the loader's ``build_source_index``, made
  to return a ``SourceIndex(build=...)`` whose build raises.
* ``worker._stop`` (to learn the pid of each worker, and that it was stopped): **public API**.  The ``started_pids``
  fixtures of ``test_worker.py`` and ``test_parse_budget.py`` watch the process boundary (``Process.start`` of the
  standard library) and check that each worker's handle was released (``Process.close``), which ``_stop`` does last:
  a worker that is not stopped fails the test as it did.  ``test_worker.py`` still calls ``_stop`` itself on a fake
  process, to test it; it does not replace it.

No product code changed: the seams are the public names the tests reach.  The audit below reads the test sources, so
it holds a convention, as ``test_engine_seam.py`` does for the family runners.  It sees a retired name however a
test spells the replacement: a patching call (``monkeypatch``, ``mock.patch`` and its ``object`` and ``multiple``
forms, the ``setattr`` builtin), an assignment or ``del`` of the attribute, an item of a module's ``__dict__``, and
the name written as a string anywhere (``"_stop"``, ``"ontolint.worker._stop"``), which a test needs only to replace
the name through a variable or a helper that takes a module and a name.  It does not see a name built at run time.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

TESTS = Path(__file__).parent
RETIRED = frozenset({"_message_text", "_locations", "_stop"})
SEAMED = frozenset({"build_source_index"})
_PATCHERS = frozenset(
    {"setattr", "delattr", "setitem", "delitem", "patch", "object", "multiple", "__setattr__", "__delattr__"}
)
_OWN = frozenset({"self", "cls"})  # a test's own class may name an attribute ``_stop``; that replaces nothing of ours
_DOTTED = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*")


def _spelled(node: ast.AST) -> str | None:
    """The last name ``node`` spells: ``x.name``, ``name``, or a string ``"name"`` or ``"a.b.name"``."""
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and _DOTTED.fullmatch(node.value):
        return node.value.rsplit(".", 1)[-1]
    return None


def _written(target: ast.expr) -> str | None:
    """The name an assignment or ``del`` replaces: ``module.name`` or ``module.__dict__["name"]``."""
    if isinstance(target, ast.Attribute):
        own = isinstance(target.value, ast.Name) and target.value.id in _OWN
        return None if own else target.attr
    if isinstance(target, ast.Subscript):
        return _spelled(target.slice) if isinstance(target.slice, ast.Constant) else None
    return None


def patched_names(source: str) -> list[tuple[int, str]]:
    """The lines and names of ``source`` that replace a retired or seamed name, or spell a retired one as a string."""
    watched = RETIRED | SEAMED
    found: set[tuple[int, str]] = set()
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, (ast.expr, ast.stmt)):
            continue
        names: set[str | None] = set()
        if isinstance(node, ast.Call) and _spelled(node.func) in _PATCHERS:
            names = {_spelled(arg) for arg in node.args[:2]} | {keyword.arg for keyword in node.keywords}
        elif isinstance(node, (ast.Assign, ast.Delete)):
            names = {_written(target) for target in node.targets}
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            names = {_written(node.target)}
        elif isinstance(node, ast.Constant) and _spelled(node) in RETIRED:
            names = {_spelled(node)}
        found |= {(node.lineno, name) for name in names if name in watched}
    return sorted(found)


@pytest.mark.parametrize(
    ("source", "name"),
    [
        ('monkeypatch.setattr(runtime.RuleContext, "_message_text", f)', "_message_text"),
        ('monkeypatch.setattr(source_locations, "_locations", f)', "_locations"),
        ('patch.setattr("ontolint.worker._stop", f)', "_stop"),
        ('mock.patch("ontolint.worker._stop", f)', "_stop"),
        ('mock.patch.object(worker, "_stop", f)', "_stop"),
        ("mock.patch.multiple(worker, _stop=f)", "_stop"),
        ('monkeypatch.delattr(worker, "_stop")', "_stop"),
        ('monkeypatch.setitem(vars(worker), "_stop", f)', "_stop"),
        ('object.__setattr__(worker, "_stop", f)', "_stop"),
        ("worker._stop = f", "_stop"),
        ("runtime.RuleContext._message_text = f", "_message_text"),
        ("del source_locations._locations", "_locations"),
        ('worker.__dict__["_stop"] = f', "_stop"),
        ('name = "_stop"', "_stop"),  # kept for a setattr through a variable
        ('Control("ontolint.worker", "_stop", f)', "_stop"),  # a helper handed a module and a name
        ('monkeypatch.setattr(loader, "build_source_index", f)', "build_source_index"),
        ("monkeypatch.setattr(loader.build_source_index, '__code__', g)", "build_source_index"),
        ("loader.build_source_index = f", "build_source_index"),
        ('loader.__dict__["build_source_index"] = f', "build_source_index"),
    ],
)
def test_the_audit_sees_a_patch_of_a_retired_or_seamed_name(source: str, name: str) -> None:
    assert patched_names(source) == [(1, name)]


@pytest.mark.parametrize(
    "source",
    [
        "worker._stop(process)",  # a unit test of the helper calls it; it does not replace it
        'monkeypatch.setattr(runtime.RuleContext, "add", f)',
        'monkeypatch.setattr(worker, "_worker_main", f)',  # a private name outside #429
        "break_the_locator(monkeypatch, RuntimeError())",
        "source_locations.build_source_index(data, 'nt', uri, _BrokenGraph())",
        'monkeypatch.setattr(BaseProcess, "start", f)',
        "self._stop = threading.Event()",  # a test's own class
        "def _locations(path):\n    return {}",  # a test's own helper (test_region_ends.py)
        "found = _locations(tmp_path, 'a.ttl', text)",
        '"""Stop the worker through ``worker._stop``."""',  # prose, not a name
        'Control("ontolint.source_locations", "build_source_index", wrap)',  # the timing controls wrap the real one
    ],
)
def test_the_audit_lets_a_test_use_the_public_names(source: str) -> None:
    assert patched_names(source) == []


def test_no_test_patches_a_retired_private_name_and_only_the_seam_replaces_the_index_builder() -> None:
    patches = {
        path.relative_to(TESTS).as_posix(): patched_names(path.read_text(encoding="utf-8"))
        for path in sorted(TESTS.rglob("*.py"))
        if path.name != Path(__file__).name
    }
    offenders = {path: [name for _line, name in found] for path, found in patches.items() if found}
    assert offenders == {"locator_seam.py": ["build_source_index"]}, (
        "replace RuleContext.add, BaseProcess.start, or go through locator_seam.break_the_locator"
    )
