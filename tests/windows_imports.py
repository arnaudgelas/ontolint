"""Known ways a test module fails to import on Windows, caught by reading the source on any system (#378).

The smoke workflow runs ``pytest -m smoke`` on Windows, and pytest imports every test module to find the smoke tests.
A module that imports ``fcntl`` (or another module CPython does not ship on Windows) while it is being imported
therefore fails both Windows jobs, smoke tests or not, and the local gate, on macOS or Linux, cannot see it (PR #360:
``tests/test_mutation_watchdog.py`` loaded ``.github/scripts/mutation_watchdog.py`` at module scope).

:class:`WindowsImports` reads the code that runs when a module is imported, as Windows would run it, and names each
import of a module from :data:`POSIX_ONLY` that it reaches.  The code that runs is

* the module's top level and its class bodies, the decorators and default values of its functions;
* the body of each function that this code calls by name (defined in the module or imported from a local module);
* each local module it imports (from the importer's folder, ``tests/`` or ``src/``), read the same way;
* each file it loads with ``importlib.util.spec_from_file_location`` (or ``runpy.run_path``), whose path is read from
  the literal parts and the names assigned in reach that build it (``ROOT / "scripts" / "x.py"``,
  ``Path(__file__).parent``).

What Windows does not run is left out: the branch of an ``if`` or a conditional expression that a test of
``sys.platform``, ``os.name`` or ``platform.system()`` rules out on Windows (and the right of an ``and`` or ``or``
that it decides), ``if TYPE_CHECKING:``, ``if __name__ == "__main__":``, the body of a
``try`` whose ``except`` catches ``ImportError``, and what follows ``pytest.importorskip`` of a POSIX-only module.
A ``skipif`` marker is no guard: the module is imported before any marker is read.

What it cannot read is reported too, since it cannot vouch for it: a load whose path it cannot build, an
``import_module`` or ``__import__`` of a computed name (except ``f"{__name__}.{x}"`` in a package's ``__init__.py``,
read as any of the package's modules), ``exec`` and ``eval``.

This is a fast local net for these forms, not a proof that a module imports on Windows.  The authority is the Windows
smoke job, which imports every test module on each pull request.  Not seen, so they pass here and fail there: a call
through an attribute (``helper.setup()``, ``os.fork``, ``Thing().method()``), a function defined inside another one,
``from os import fork`` and the other names a module lacks on Windows, ``pytest_plugins``, and a POSIX-only module
missing from :data:`POSIX_ONLY`.  Refused although Windows imports it (rewrite it in a form read here): a platform test
through a name (``WINDOWS = sys.platform == "win32"``), and code after a module-level ``pytest.skip`` on Windows.
"""

from __future__ import annotations

import ast
import os
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

POSIX_ONLY = frozenset(
    {"curses", "fcntl", "grp", "posix", "pty", "pwd", "readline", "resource", "syslog", "termios", "tty"}
)
"""Standard-library modules that CPython does not ship on Windows (importing one raises ``ModuleNotFoundError``)."""

WINDOWS = {"sys.platform": "win32", "os.name": "nt", "platform.system()": "Windows", "__name__": "<imported>"}
"""What each platform probe reads on Windows (and ``__name__``, which is never ``"__main__"`` in an imported module)."""

IMPORT_ERRORS = frozenset({"ImportError", "ModuleNotFoundError", "Exception", "BaseException"})
LOADERS = frozenset({"spec_from_file_location", "run_path"})
MAX_DEPTH = 20
"""How many names a path may be built through before the check gives up on reading it."""

Chain = tuple[str, ...]
"""The steps from a module to a POSIX-only import, each ``path:line what``."""
Key = tuple[Path, str]
"""A module (its path and ``""``) or one of its top-level functions (its path and the function's name)."""
Edge = tuple[str, Key | None]
"""A step and the code it runs, or ``None`` when the step is the import of a POSIX-only module."""

Function = ast.FunctionDef | ast.AsyncFunctionDef


@dataclass
class _Source:
    path: Path
    tree: ast.Module
    functions: dict[str, Function] = field(init=False)
    names: dict[str, ast.expr] = field(init=False)
    imported: dict[str, tuple[ast.ImportFrom, str]] = field(init=False)

    def __post_init__(self) -> None:
        self.functions = {node.name: node for node in self.tree.body if isinstance(node, Function)}
        self.imported = {
            alias.asname or alias.name: (node, alias.name)
            for node in self.tree.body
            if isinstance(node, ast.ImportFrom)
            for alias in node.names
        }
        self.names = _assignments(self.tree.body)


def _assignments(body: Sequence[ast.stmt]) -> dict[str, ast.expr]:
    """``NAME = value`` anywhere in ``body`` outside nested functions and classes (the last one wins)."""
    found: dict[str, ast.expr] = {}
    stack = list(body)
    while stack:
        node = stack.pop(0)
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            found[node.targets[0].id] = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            found[node.target.id] = node.value
        elif not isinstance(node, Function | ast.ClassDef):
            stack.extend(child for child in ast.iter_child_nodes(node) if isinstance(child, ast.stmt))
    return found


def _dotted(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    if isinstance(node, ast.Call) and not node.args and not node.keywords:
        return f"{_dotted(node.func)}()"
    return ""


def _probe(node: ast.expr) -> str | None:
    """What ``node`` reads on Windows when it is a platform probe, else ``None``."""
    return WINDOWS.get(_dotted(node))


def _constants(node: ast.expr) -> list[object] | None:
    if isinstance(node, ast.Constant):
        return [node.value]
    if isinstance(node, ast.Tuple | ast.List | ast.Set) and all(isinstance(e, ast.Constant) for e in node.elts):
        return [e.value for e in node.elts if isinstance(e, ast.Constant)]
    return None


def on_windows(test: ast.expr) -> bool | None:
    """The value of ``test`` while a module is imported on Windows, or ``None`` when the platform does not decide it.

    ``TYPE_CHECKING`` is false, and so is ``__name__ == "__main__"``: an imported or loaded module is not the main one.
    """
    if _dotted(test) in {"TYPE_CHECKING", "typing.TYPE_CHECKING"}:
        return False
    if isinstance(test, ast.Constant):
        return bool(test.value)
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        inner = on_windows(test.operand)
        return None if inner is None else not inner
    if isinstance(test, ast.BoolOp):
        values = [on_windows(value) for value in test.values]
        decisive = isinstance(test.op, ast.Or)  # True decides an ``or``, False an ``and``
        return decisive if decisive in values else None if None in values else not decisive
    if isinstance(test, ast.Compare):
        return _compare(test)
    return _startswith(test) if isinstance(test, ast.Call) else None


def _compare(test: ast.Compare) -> bool | None:
    """``sys.platform == "win32"``, ``os.name != "nt"``, ``sys.platform in ("linux", "darwin")`` and the like."""
    if len(test.ops) != 1:
        return None
    left, op, right = test.left, test.ops[0], test.comparators[0]
    value, other = (_probe(left), right) if _probe(left) is not None else (_probe(right), left)
    options = _constants(other)
    if value is None or options is None:
        return None
    if isinstance(op, ast.Eq | ast.NotEq) and isinstance(other, ast.Constant):
        return (value == other.value) == isinstance(op, ast.Eq)
    if isinstance(op, ast.In | ast.NotIn) and other is right:
        return (value in options) == isinstance(op, ast.In)
    return None


def _startswith(test: ast.Call) -> bool | None:
    """``sys.platform.startswith("linux")`` or ``sys.platform.startswith(("linux", "darwin"))``."""
    if not isinstance(test.func, ast.Attribute) or test.func.attr != "startswith" or len(test.args) != 1:
        return None
    value, prefixes = _probe(test.func.value), _constants(test.args[0])
    if value is None or prefixes is None or not all(isinstance(prefix, str) for prefix in prefixes):
        return None
    return any(isinstance(prefix, str) and value.startswith(prefix) for prefix in prefixes)


def _catches_import_errors(node: ast.Try | ast.TryStar) -> bool:
    for handler in node.handlers:
        if handler.type is None:
            return True
        caught = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
        if any(_dotted(kind).rsplit(".", 1)[-1] in IMPORT_ERRORS for kind in caught):
            return True
    return False


def _skips_on_windows(node: ast.stmt) -> bool:
    """``pytest.importorskip("fcntl")``: the module is skipped there, and what follows does not run."""
    value = node.value if isinstance(node, ast.Expr | ast.Assign) else None
    return (
        isinstance(value, ast.Call)
        and _dotted(value.func).endswith("importorskip")
        and bool(value.args)
        and isinstance(value.args[0], ast.Constant)
        and str(value.args[0].value).split(".")[0] in POSIX_ONLY
    )


class WindowsImports:
    """Follow what importing a module runs and name each POSIX-only import it reaches on Windows."""

    def __init__(self, repo: Path, roots: Iterable[Path]) -> None:
        self.repo = repo
        self.roots = tuple(roots)
        self._sources: dict[Path, _Source] = {}
        self._edges: dict[Key, list[Edge]] = {}

    def problems(self, path: Path, source: str | None = None) -> list[str]:
        """Each POSIX-only import that importing ``path`` reaches on Windows, named once by the shortest chain to it.

        ``source``, when given, stands in for the text of ``path`` from then on.
        """
        if source is not None:
            self._sources[path] = _Source(path, ast.parse(source))
            self._edges.clear()
        start: Key = (path, "")
        before: dict[Key, tuple[Key, str] | None] = {start: None}
        found: dict[str, Chain] = {}
        queue: list[Key] = [start]
        for key in queue:  # breadth first: the queue grows while it is read
            for step, target in self._edges_of(key):
                if target is None:
                    found.setdefault(step, (*self._chain(before, key), step))
                elif target not in before:
                    before[target] = (key, step)
                    queue.append(target)
        return [" -> ".join(chain) for chain in found.values()]

    @staticmethod
    def _chain(before: dict[Key, tuple[Key, str] | None], key: Key) -> Chain:
        steps: list[str] = []
        while (link := before[key]) is not None:
            key, step = link
            steps.append(step)
        return tuple(reversed(steps))

    def _source(self, path: Path) -> _Source:
        if path not in self._sources:
            self._sources[path] = _Source(path, ast.parse(path.read_text(encoding="utf-8")))
        return self._sources[path]

    def _step(self, source: _Source, node: ast.AST, what: str) -> str:
        where = source.path.relative_to(self.repo) if source.path.is_relative_to(self.repo) else source.path
        return f"{where.as_posix()}:{getattr(node, 'lineno', 0)} {what}"

    def _edges_of(self, key: Key) -> list[Edge]:
        """What running ``key`` (a module, or one of its functions by name) does: its steps to other code and to a
        POSIX-only import (the target is then ``None``)."""
        if key not in self._edges:
            path, name = key
            source = self._source(path)
            if name:
                function = source.functions[name]
                body, names = function.body, source.names | _assignments(function.body)
            else:
                body, names = source.tree.body, source.names
            self._edges[key] = list(dict.fromkeys(self._body(source, body, names)))
        return self._edges[key]

    def _body(self, source: _Source, body: Sequence[ast.stmt], names: dict[str, ast.expr]) -> Iterator[Edge]:
        for node in body:
            yield from self._statement(source, node, names)
            if _skips_on_windows(node):
                return

    def _statement(self, source: _Source, node: ast.stmt, names: dict[str, ast.expr]) -> Iterator[Edge]:
        if isinstance(node, ast.Import | ast.ImportFrom):
            yield from self._import_statement(source, node)
        elif isinstance(node, Function | ast.ClassDef):
            yield from self._definition(source, node, names)
        elif isinstance(node, ast.If):
            yield from self._expression(source, node.test, names)
            runs = on_windows(node.test)
            yield from self._body(source, node.body if runs is not False else [], names)
            yield from self._body(source, node.orelse if runs is not True else [], names)
        elif isinstance(node, ast.Try | ast.TryStar):
            guarded = _catches_import_errors(node)
            for statements in [[] if guarded else node.body, *(h.body for h in node.handlers), node.orelse]:
                yield from self._body(source, statements, names)
            yield from self._body(source, node.finalbody, names)
        else:
            for part in _parts(node):
                if isinstance(part, ast.stmt):
                    yield from self._statement(source, part, names)
                else:
                    yield from self._expression(source, part, names)

    def _definition(self, source: _Source, node: Function | ast.ClassDef, names: dict[str, ast.expr]) -> Iterator[Edge]:
        """A function's decorators and default values run where it is defined; a class's bases and body too."""
        if isinstance(node, ast.ClassDef):
            header = [*node.decorator_list, *node.bases, *(k.value for k in node.keywords)]
        else:
            header = [*node.decorator_list, *node.args.defaults, *(d for d in node.args.kw_defaults if d is not None)]
        for expression in header:
            yield from self._expression(source, expression, names)
        if isinstance(node, ast.ClassDef):
            yield from self._body(source, node.body, names)

    def _import_statement(self, source: _Source, node: ast.Import | ast.ImportFrom) -> Iterator[Edge]:
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield from self._import(source, node, alias.name, self._files(source, alias.name, 0))
            return
        module = node.module or ""
        files = self._files(source, module, node.level)
        for alias in node.names:  # ``from package import module`` runs the module too
            files += self._files(source, f"{module}.{alias.name}" if module else alias.name, node.level)[-1:]
        yield from self._import(source, node, module if node.level == 0 else "", list(dict.fromkeys(files)))

    def _import(self, source: _Source, node: ast.AST, name: str, files: list[Path]) -> Iterator[Edge]:
        top = name.split(".", maxsplit=1)[0]
        if top in POSIX_ONLY:
            yield self._step(source, node, f"imports {top}, which Windows does not have"), None
        for path in files:
            yield self._step(source, node, f"imports {path.relative_to(self.repo).as_posix()}"), (path, "")

    def _files(self, source: _Source, name: str, level: int) -> list[Path]:
        """The local files that importing ``name`` runs, packages first (empty for the standard library and others)."""
        parts = [part for part in name.split(".") if part]
        bases = [source.path.parents[level - 1]] if level else [source.path.parent, *self.roots]
        for base in bases:
            files: list[Path] = []
            folder = base
            for part in parts:
                if (folder / part / "__init__.py").is_file():
                    folder = folder / part
                    files.append(folder / "__init__.py")
                elif (folder / part).with_suffix(".py").is_file():
                    files.append((folder / part).with_suffix(".py"))
                    break
                else:
                    break
            if files or level:
                return files
        return []

    def _expression(self, source: _Source, node: ast.expr, names: dict[str, ast.expr]) -> Iterator[Edge]:
        if isinstance(node, ast.IfExp | ast.BoolOp):
            yield from self._short_circuit(source, node, names)
        elif not isinstance(node, ast.Lambda):  # a lambda's body runs when it is called, which this check does not see
            for part in _parts(node):
                if isinstance(part, ast.expr):
                    yield from self._expression(source, part, names)
            if isinstance(node, ast.Call):
                yield from self._call(source, node, names)

    def _short_circuit(
        self, source: _Source, node: ast.IfExp | ast.BoolOp, names: dict[str, ast.expr]
    ) -> Iterator[Edge]:
        """Only the operands that run on Windows: ``a and b`` runs ``b`` when ``a`` is true, ``a or b`` when false."""
        if isinstance(node, ast.IfExp):
            yield from self._expression(source, node.test, names)
            runs = on_windows(node.test)
            yield from [] if runs is False else self._expression(source, node.body, names)
            yield from [] if runs is True else self._expression(source, node.orelse, names)
            return
        for value in node.values:
            yield from self._expression(source, value, names)
            if on_windows(value) is isinstance(node.op, ast.Or):
                return

    def _call(self, source: _Source, node: ast.Call, names: dict[str, ast.expr]) -> Iterator[Edge]:
        called = _dotted(node.func)
        if isinstance(node.func, ast.Name) and called in source.functions:
            yield self._step(source, node, f"calls {called}()"), (source.path, called)
        elif isinstance(node.func, ast.Name) and called in source.imported:
            imported, attribute = source.imported[called]
            files = self._files(source, imported.module or "", imported.level)
            if files and attribute in self._source(files[-1]).functions:
                yield self._step(source, node, f"calls {called}()"), (files[-1], attribute)
        elif called.rsplit(".", 1)[-1] in {"import_module", "__import__"}:
            yield from self._dynamic_import(source, node)
        elif called in {"exec", "eval"}:
            yield self._step(source, node, f"runs code through {called}(), which this check cannot read"), None
        elif called.rsplit(".", 1)[-1] in LOADERS:
            yield from self._load(source, node, names)

    def _dynamic_import(self, source: _Source, node: ast.Call) -> Iterator[Edge]:
        """``import_module(name)`` or ``__import__(name)``: a literal name, a package's own module, or unreadable."""
        name = node.args[0] if node.args else None
        if isinstance(name, ast.Constant):
            yield from self._import(source, node, str(name.value), self._files(source, str(name.value), 0))
        elif name is not None and _submodule_of_package(source, name):
            folder = source.path.parent
            for path in sorted({*folder.glob("*.py"), *folder.glob("*/__init__.py")} - {source.path}):
                yield self._step(source, node, f"may import {path.relative_to(self.repo).as_posix()}"), (path, "")
        else:
            yield self._step(source, node, "imports a module whose name this check cannot read"), None

    def _load(self, source: _Source, node: ast.Call, names: dict[str, ast.expr]) -> Iterator[Edge]:
        """``spec_from_file_location(name, location)`` or ``run_path(path_name)``: the file runs (or will)."""
        position, keyword = (
            (1, "location") if _dotted(node.func).endswith("spec_from_file_location") else (0, "path_name")
        )
        given = {k.arg: k.value for k in node.keywords}
        location = node.args[position] if len(node.args) > position else given.get(keyword)
        path = None if location is None else self._path(source, location, names, 0)
        if path is None:
            yield self._step(source, node, "loads a file whose path this check cannot read"), None
        elif path.is_file() and path.suffix == ".py":
            yield self._step(source, node, f"loads {path.relative_to(self.repo).as_posix()}"), (path, "")

    def _path(self, source: _Source, node: ast.expr, names: dict[str, ast.expr], depth: int) -> Path | None:
        """The file ``node`` names, read from literals, ``__file__`` and the names assigned in reach."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return self.repo / node.value  # relative to where the gate runs; an absolute path stays as it is
        if isinstance(node, ast.Name):
            value = names.get(node.id)
            if node.id == "__file__" or value is None or depth > MAX_DEPTH:
                return source.path if node.id == "__file__" else None
            return self._path(source, value, names, depth + 1)
        built = _path_step(node)
        inner = None if built is None else self._path(source, built[0], names, depth + 1)
        try:
            return None if built is None or inner is None else built[1](inner)
        except (IndexError, ValueError):  # ``parents[9]``, ``with_suffix("x")``
            return None


def _submodule_of_package(source: _Source, name: ast.expr) -> bool:
    """``f"{__name__}.{x}"`` in a package's ``__init__.py``: one of the package's own modules, whichever it is."""
    if source.path.name != "__init__.py" or not isinstance(name, ast.JoinedStr):
        return False
    first, dot = (*name.values[:2], None, None)[:2]
    return (
        isinstance(first, ast.FormattedValue)
        and _dotted(first.value) == "__name__"
        and isinstance(dot, ast.Constant)
        and dot.value == "."
    )


def _parts(node: ast.AST) -> Iterator[ast.stmt | ast.expr]:
    """The statements and expressions directly in ``node``, looking through what is neither (a keyword, a
    comprehension, a ``with`` item, a ``match`` case)."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.stmt | ast.expr):
            yield child
        else:
            yield from _parts(child)


def _literal[T](node: ast.expr, kind: type[T]) -> T | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, kind) else None


def _path_step(node: ast.expr) -> tuple[ast.expr, Callable[[Path], Path]] | None:
    """The expression a path is built on and how it is built from it, for the forms this check reads."""
    if isinstance(node, ast.Attribute) and node.attr == "parent":
        return node.value, lambda path: path.parent
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute) and node.value.attr == "parents":
        index = _literal(node.slice, int)
        return None if index is None else (node.value.value, lambda path: path.parents[index])
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        part = _literal(node.right, str)
        return None if part is None else (node.left, lambda path: Path(os.path.normpath(path / part)))
    return _call_step(node) if isinstance(node, ast.Call) else None


def _call_step(node: ast.Call) -> tuple[ast.expr, Callable[[Path], Path]] | None:
    """``Path(x)``, ``str(x)``, ``os.path.dirname(x)``, ``x.resolve()``, ``x.with_name("y.py")`` and the like."""
    called = _dotted(node.func).rsplit(".", 1)[-1]
    if called in {"Path", "str", "abspath", "realpath", "normpath", "dirname"} and len(node.args) == 1:
        return node.args[0], (lambda path: path.parent) if called == "dirname" else (lambda path: path)
    if not isinstance(node.func, ast.Attribute):
        return None
    if called in {"resolve", "absolute"} and not node.args:
        return node.func.value, lambda path: path
    part = _literal(node.args[0], str) if len(node.args) == 1 else None
    if part is None or called not in {"with_name", "with_suffix"}:
        return None
    return node.func.value, (lambda path: path.with_name(part)) if called == "with_name" else (
        lambda path: path.with_suffix(part)
    )
