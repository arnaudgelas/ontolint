"""Count the work of a regular expression in steps, for the operation counts of ``tests/test_linear_counts.py`` (#463).

``re`` does not say how much it backtracked.  This module runs a pattern through a second matcher, a plain backtracking
one written in Python, and counts its steps: one for each character test, zero-width test, choice and loop it executes,
those of the attempts that fail included.  The same pattern and text give the same count on every machine.

What the count is worth.  It is the count of this matcher, not of CPython's: CPython's has shortcuts (it looks for a
literal prefix, and reads a repeated character class in a tight loop) that change what a step costs, but both try the
same alternatives in the same order, and neither remembers a position it has already failed at, so a pattern that
restarts or backtracks over its input does so here too.  That is an argument, not a proof.  What is checked on every
run is that both find the same match (:class:`CountedPattern`).

It reads the parse tree of ``re._parser``, a private module that a new Python may change, rather than a grammar of its
own: an unknown node raises :class:`NotImplementedError`, and a test compares the two matchers, so a change is seen.
No package is needed, and nothing of it is used outside the tests.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterator
from typing import Any

_parser: Any = re._parser  # type: ignore[attr-defined]  # noqa: SLF001
_compiler: Any = re._compiler  # type: ignore[attr-defined]  # noqa: SLF001

CHARACTER = {"LITERAL", "NOT_LITERAL", "ANY", "IN"}
Instruction = tuple[Any, ...]


class _Program:
    """A pattern as instructions for :func:`_run`.  ``split a b`` tries ``a`` first and goes back to ``b``."""

    def __init__(self, tree: Any, flags: int) -> None:  # noqa: ANN401 -- an untyped private tree
        self.code: list[Instruction] = []
        self._emit(tree, flags)
        self.code.append(("match",))

    def _emit(self, tree: Any, flags: int) -> None:  # noqa: ANN401
        for op, argument in tree:
            name = str(op)
            if name in CHARACTER:
                self.code.append(("char", _single(tree, op, argument, flags), {}))
            elif name == "AT":
                self.code.append(("at", _single(tree, op, argument, flags)))
            elif name == "SUBPATTERN":
                _group, added, removed, body = argument
                self._emit(body, (flags | added) & ~removed)
            elif name == "BRANCH":
                self._branch(argument[1], flags)
            elif name in {"ASSERT", "ASSERT_NOT"}:
                direction, body = argument
                behind = body.getwidth()[0] if direction < 0 else 0
                self.code.append(("look", _Program(body, flags).code, behind, name == "ASSERT"))
            elif name == "ATOMIC_GROUP":
                self.code.append(("atomic", _Program(argument, flags).code))
            elif name in {"MAX_REPEAT", "MIN_REPEAT", "POSSESSIVE_REPEAT"}:
                self._repeat(name, argument, flags)
            else:
                raise NotImplementedError(f"the step counter does not know {name}")

    def _branch(self, branches: list[Any], flags: int) -> None:
        ends: list[int] = []
        for body in branches[:-1]:
            split = len(self.code)
            self.code.append(())
            self._emit(body, flags)
            ends.append(len(self.code))
            self.code.append(())
            self.code[split] = ("split", split + 1, len(self.code))
        self._emit(branches[-1], flags)
        for end in ends:
            self.code[end] = ("jump", len(self.code))

    def _repeat(self, name: str, argument: Any, flags: int) -> None:  # noqa: ANN401
        least, most, body = argument
        endless = most == _parser.MAXREPEAT
        if endless and body.getwidth()[0] == 0:
            raise NotImplementedError("an endless repeat of what can be empty")
        if name == "POSSESSIVE_REPEAT":
            self.code.append(("possessive", _Program(body, flags).code, least, None if endless else most))
            return
        for _ in range(least):
            self._emit(body, flags)
        skips: list[int] = []
        for _ in range(1 if endless else most - least):
            skips.append(len(self.code))
            self.code.append(())
            self._emit(body, flags)
        if endless:
            self.code.append(("jump", skips[0]))
        for skip in skips:
            once_more, leave = skip + 1, len(self.code)
            self.code[skip] = ("split", *((leave, once_more) if name == "MIN_REPEAT" else (once_more, leave)))


def _single(tree: Any, op: Any, argument: Any, flags: int) -> re.Pattern[Any]:  # noqa: ANN401
    """One character test or anchor, as ``re`` itself reads it: classes, categories and case are not written again."""
    return _compiler.compile(_parser.SubPattern(tree.state, [(op, argument)]), flags)


class Steps:
    """A count of steps, shared by the patterns of one measurement; past ``BUDGET`` it fails.

    A pattern that backtracks exponentially would not end, here or in ``re``.
    """

    BUDGET = 3_000_000

    def __init__(self) -> None:
        self.taken = 0


def _run(code: list[Instruction], text: Any, at: int, end: int, steps: Steps) -> int | None:  # noqa: ANN401, C901, PLR0912
    """Where the first match of ``code`` at ``at`` ends, or ``None``."""
    stack: list[tuple[int, int]] = []
    pc = 0
    while True:
        steps.taken += 1
        if steps.taken > steps.BUDGET:
            raise AssertionError(f"over the budget of {steps.BUDGET} regular expression steps")
        instruction = code[pc]
        kind = instruction[0]
        pc += 1
        if kind == "char":
            _, test, known = instruction
            ok = at < end
            if ok:
                char = text[at : at + 1]
                if char not in known:
                    known[char] = test.match(char) is not None
                ok = known[char]
                at += 1
        elif kind == "split":
            stack.append((instruction[2], at))
            pc, ok = instruction[1], True
        elif kind == "jump":
            pc, ok = instruction[1], True
        elif kind == "match":
            return at
        elif kind == "at":
            ok = instruction[1].match(text, at, end) is not None
        elif kind == "look":
            _, body, behind, wanted = instruction
            ok = (at >= behind and _run(body, text, at - behind, end, steps) is not None) is wanted
        else:
            least, most = instruction[2:] if kind == "possessive" else (1, 1)
            count = 0
            while (most is None or count < most) and (stop := _run(instruction[1], text, at, end, steps)) is not None:
                at = stop
                count += 1
            ok = count >= least
        if not ok:
            if not stack:
                return None
            pc, at = stack.pop()


class CountedPattern:
    """A compiled pattern that also runs :func:`_run`, adds its steps to ``steps``, and returns what ``re`` returns.

    The two must agree on where each match starts and ends: a count of another match would say nothing.
    """

    def __init__(self, pattern: re.Pattern[Any], steps: Steps) -> None:
        self.pattern, self.steps = pattern, steps
        self._code = _Program(_parser.parse(pattern.pattern, pattern.flags), pattern.flags).code

    def _find(self, method: str, text: Any, at: int, end: int) -> re.Match[Any] | None:  # noqa: ANN401
        """What ``re`` finds in ``text[at:end]``, once this matcher, which has a budget, found the same."""
        found = None
        for start in range(at, end + 1) if method == "search" else (at,):
            if (stop := _run(self._code, text, start, end, self.steps)) is not None:
                found = (start, stop)
                break
        match = getattr(self.pattern, method)(text, at, end)
        if found != (match.span() if match else None):
            raise AssertionError(f"the step counter matched {found}, re {match}, with {self.pattern.pattern!r}")
        return match

    def match(self, text: Any, pos: int = 0, endpos: int = sys.maxsize) -> re.Match[Any] | None:  # noqa: ANN401
        return self._find("match", plain(text), pos, min(endpos, len(text)))

    def search(self, text: Any, pos: int = 0, endpos: int = sys.maxsize) -> re.Match[Any] | None:  # noqa: ANN401
        return self._find("search", plain(text), pos, min(endpos, len(text)))

    def finditer(self, text: Any, pos: int = 0, endpos: int = sys.maxsize) -> Iterator[re.Match[Any]]:  # noqa: ANN401
        text, end = plain(text), min(endpos, len(text))
        while (found := self._find("search", text, pos, end)) is not None:
            if found.start() == found.end():
                raise NotImplementedError("a search that goes on after an empty match")
            yield found
            pos = found.end()

    def sub(self, replacement: Any, text: Any, count: int = 0) -> Any:  # noqa: ANN401
        for number, _ in enumerate(self.finditer(text), 1):
            if number == count:
                break
        return self.pattern.sub(replacement, plain(text), count)

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401
        if name in {"pattern", "flags", "groups", "groupindex"}:
            return getattr(self.pattern, name)
        raise NotImplementedError(f"Pattern.{name} is not counted")


def plain(text: Any) -> Any:  # noqa: ANN401
    """The ``str`` or ``bytes`` a counted text (``tests/operation_counts.py``) holds, without copying it each time."""
    return getattr(text, "plain", text)
