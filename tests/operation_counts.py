"""Count the work of a guarded scan, so that a test can hold it linear without a clock (#463).

``assert_linear`` (``tests/timing_support.py``) decides from a ratio of CPU times, which on a shared runner can be wrong
(#460).  The counts here are the same on every run and machine with the same Python and packages.  There are two
measurements, each of its own run of the scan:

- :func:`instructions`: the bytecode instructions the calling thread executes, in ontolint and in the packages it
  calls.  It sees every loop written in Python, and nothing that one C call does.
- :func:`reading`: what the scan does to its input in C.  ``characters`` are those that the methods, slices and searches
  of the input read or copy (:class:`CountedText`), and that ``JSONDecoder.raw_decode`` reads.  ``steps`` are those of
  the module's regular expressions, backtracking included (``tests/regex_steps.py``).

What neither counts: sorting, hashing, joining, comparing, allocating, what expat and the rest of the C library do, a
text built by joining others, a regular expression that another module compiled, and CPython's own ``re`` engine.  A
quadratic cost there is seen only by the clock, which is why the clock checks stay.
"""

from __future__ import annotations

import gc
import json
import re
import sys
import threading
import urllib.parse
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from types import CodeType, FunctionType, ModuleType, SimpleNamespace
from typing import Any

import pytest
from regex_steps import CountedPattern, Steps, plain
from timing_support import SIZE_FACTOR

TOLERANCE = 1.01
"""What the limit allows over ``SIZE_FACTOR``: the seams of an input joined from four copies cost a few steps."""


def instructions(run: Callable[[], object]) -> int:
    """The bytecode instructions ``run`` executes in this thread.

    ``run`` is called once before it is counted, for what only a first call does (an import, a compiled pattern), and
    the cache of ``urllib.parse`` is then emptied: it holds 128 URLs, so a small input would be answered from it and a
    large one not.  The garbage collector is off meanwhile: it would run other objects' finalizers at a time of its own.
    """
    run()
    urllib.parse.clear_cache()  # pyright: ignore[reportAttributeAccessIssue] -- public, but not in typeshed
    monitoring, thread, executed = sys.monitoring, threading.get_ident(), 0

    def count(_code: CodeType, _offset: int) -> None:
        nonlocal executed
        if threading.get_ident() == thread:
            executed += 1

    tool = next(i for i in (3, 4) if monitoring.get_tool(i) is None)  # the two ids that belong to no kind of tool
    collecting = gc.isenabled()
    gc.disable()
    monitoring.use_tool_id(tool, "operation counts")
    try:
        monitoring.register_callback(tool, monitoring.events.INSTRUCTION, count)
        monitoring.set_events(tool, monitoring.events.INSTRUCTION)
        run()
    finally:
        monitoring.set_events(tool, 0)
        monitoring.register_callback(tool, monitoring.events.INSTRUCTION, None)
        monitoring.free_tool_id(tool)
        if collecting:
            gc.enable()
    return executed


class Work(Steps):
    """What one scan read: the characters of its input, and the steps (``taken``) of its regular expressions."""

    def __init__(self) -> None:
        super().__init__()
        self.characters = 0


class CountedText:
    """What :class:`CountedStr` and :class:`CountedBytes` share: each method charges the characters it reads.

    A search is charged up to what it finds, ``startswith`` its prefix, a slice its length, and every other method the
    whole text.  What a method returns is counted in turn, so a piece cut from the input is still the input.
    """

    plain: Any
    work: Work


class CountedStr(CountedText, str):  # noqa: SLOT000 -- it has attributes
    """A ``str`` that counts."""


class CountedBytes(CountedText, bytes):
    """``bytes`` that count."""


def counted(value: Any, work: Work) -> Any:  # noqa: ANN401 -- text, a container of texts, or anything else
    """``value`` with every text in it counted on ``work``."""
    if isinstance(value, CountedText):
        return value
    if isinstance(value, str | bytes):
        text = CountedStr(value) if isinstance(value, str) else CountedBytes(value)
        text.plain, text.work = value, work
        return text
    return type(value)(counted(part, work) for part in value) if type(value) in {list, tuple} else value


def _charge(name: str, text: Any, args: Sequence[Any], result: Any) -> int:  # noqa: ANN401
    """The characters of ``text`` that the method ``name`` read to give ``result``."""
    if name in {"find", "index", "rfind", "rindex"}:
        start, end, _ = slice(*(*args[1:3], None, None)[:2]).indices(len(text))
        if result < 0:
            return max(0, end - start)
        return result - start + len(args[0]) if name in {"find", "index"} else end - result
    if name in {"startswith", "endswith"}:
        return max(map(len, args[0])) if isinstance(args[0], tuple) else len(args[0])
    if name == "__getitem__":
        return len(result) if isinstance(args[0], slice) else 1
    return len(text)


def _counting(name: str) -> Callable[..., Any]:
    def method(self: CountedText, *args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 -- as the method it stands for
        args = tuple(map(plain, args))
        result = getattr(self.plain, name)(*args, **kwargs)
        self.work.characters += _charge(name, self.plain, args, result)
        return counted(result, self.work)

    return method


for _type, _base in ((CountedStr, str), (CountedBytes, bytes)):
    for _name in [n for n in dir(_base) if not n.startswith("_")] + [
        "__getitem__",
        "__contains__",
        "__iter__",
        "__add__",
    ]:
        setattr(_type, _name, _counting(_name))


class _Patterns:
    """The module ``re`` with every pattern counted, and the counted twin of each pattern, one for one."""

    def __init__(self, work: Work) -> None:
        self.work = work
        self.twins: dict[re.Pattern[Any], CountedPattern] = {}

    def twin(self, pattern: re.Pattern[Any]) -> CountedPattern:
        if pattern not in self.twins:
            self.twins[pattern] = CountedPattern(pattern, self.work)
        return self.twins[pattern]

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401
        if name in {"match", "search", "finditer"}:
            return lambda pattern, text, flags=0: getattr(self.twin(re.compile(pattern, flags)), name)(text)
        if name == "sub":
            return lambda pattern, to, text, count=0, flags=0: self.twin(re.compile(pattern, flags)).sub(
                to, text, count
            )
        if name in {"Match", "Pattern", "compile", "escape"} or name.isupper():
            return getattr(re, name)
        raise NotImplementedError(f"re.{name} is not counted")


def _functions(module: ModuleType) -> list[FunctionType]:
    """The functions of ``module`` and the methods of its classes, those imported from elsewhere left out."""
    owned = [v for v in vars(module).values() if getattr(v, "__module__", None) == module.__name__]
    members = [m for v in owned for m in (vars(v).values() if isinstance(v, type) else (v,))]
    return [member for member in members if isinstance(member, FunctionType)]


def _with(value: Any, twin: Callable[[re.Pattern[Any]], Any]) -> Any:  # noqa: ANN401
    """``value`` with each pattern in it, or in tuples within it, replaced by its ``twin``."""
    if isinstance(value, re.Pattern):
        return twin(value)
    return tuple(_with(part, twin) for part in value) if type(value) is tuple else value


def replace_patterns(patch: pytest.MonkeyPatch, module: ModuleType, twin: Callable[[re.Pattern[Any]], Any]) -> None:
    """Replace every pattern that the code of ``module`` can name: its globals, and the defaults of its parameters."""
    for function in _functions(module):
        patch.setattr(function, "__defaults__", _with(function.__defaults__, twin))
        named = {name: _with(value, twin) for name, value in (function.__kwdefaults__ or {}).items()}
        patch.setattr(function, "__kwdefaults__", named or None)
    for name, value in list(vars(module).items()):
        if isinstance(value, re.Pattern | tuple):
            patch.setattr(module, name, _with(value, twin))


@contextmanager
def reading(module: ModuleType) -> Generator[Work]:
    """Count what the code of ``module`` reads while the context is open; give it its input through :func:`counted`.

    Every pattern of the module is counted: its globals, those in tuples, the defaults of its parameters, and what it
    passes to ``re`` itself.
    """
    work = Work()
    patterns = _Patterns(work)

    class Decoder(json.JSONDecoder):
        def raw_decode(self, s: str, idx: int = 0) -> tuple[Any, int]:
            value, end = super().raw_decode(plain(s), idx)
            work.characters += end - idx
            return value, end

    with pytest.MonkeyPatch.context() as patch:
        replace_patterns(patch, module, patterns.twin)
        if vars(module).get("re") is re:
            patch.setattr(module, "re", patterns)
        if vars(module).get("json") is json:
            patch.setattr(module, "json", SimpleNamespace(**{**vars(json), "JSONDecoder": Decoder}))
        yield work


def assert_count_linear(small: Mapping[str, int], large: Mapping[str, int], what: str) -> None:
    """Fail when a count of ``large``, an input ``SIZE_FACTOR`` times ``small``, is over that many times as high.

    A linear cost is ``a + b * n``, and the larger input does not repeat the fixed part ``a``, so its count grows by at
    most the factor.  A part that grows with the square is seen once it is about 0.3 % of the count at the small size
    (and what the fixed part leaves room for): at the limit of 6x, the clock check needs 20 %.
    """
    for name, count in small.items():
        assert large[name] <= SIZE_FACTOR * TOLERANCE * count, (
            f"{what}: {SIZE_FACTOR} times the input took {large[name]} {name} against {count}: "
            f"{large[name] / max(count, 1):.2f}x, over {SIZE_FACTOR}x"
        )
