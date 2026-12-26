"""pySHACL's text for a blank node in a result message, made a function of the graph alone (issue #400).

pySHACL spells a blank node in a message (``More than 1 values on [ ex:link [ ... ] ; ex:v ... ]->ex:v``) with
``pyshacl.rdfutil.stringify.stringify_blank_node``.  It nests the blank nodes a node links to, two levels of
``recursion`` per blank node, and writes ``<http://recursion.too.deep>`` once ``recursion`` reaches 12.  It also
memoises each text in one process-global dict keyed by ``(id(graph), str(bnode))``, not by ``recursion``, so a text
computed at one depth is served at another.  When the text reaches the depth limit (the node sits on a cycle, or six
blank nodes deep), the text served depends on the depth pySHACL met the node at first, which follows the order of a
set of focus nodes, which follows the hash of their labels: new on every parse.  The same file then gave two messages,
and two version 1 fingerprints, from one run to the next, and the worker (whose decoded graph lists its triples in
another order) could disagree with an in-process run.

:func:`blank_node_text_by_content` replaces the function, for the duration of one validation, by
:class:`_TextByDepth`: pySHACL's own undecorated function, which still writes every text, behind a memo keyed by the
depth as well.  A text is then the one pySHACL computes with no memo at all: a function of the graph, whatever the
order.  It is the text pySHACL wrote before wherever pySHACL's memo never served a text that reaches the limit at
another depth than its own, as for every text that stays within the limit, unless the bound below applies.

With no memo serving a shorter text, a text unrolls every path of the cycles it is on up to the limit, which grows as
the number of linked blank nodes to the sixth power (a megabyte per message for five of them).  So a *nested* blank
node whose text reaches the limit and is longer than :data:`MAX_CUT_TEXT` characters is written
``<http://recursion.too.deep>`` instead, as pySHACL writes what it does not unroll; a text within the limit is never
shortened.  The memo stores what pySHACL stores (no list cell, no empty node) and lives for one validation: pySHACL's
process-global dict is neither read nor written meanwhile.
"""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable, Generator
from dataclasses import dataclass
from typing import Any

TOO_DEEP = "<http://recursion.too.deep>"
"""pySHACL's text for a blank node at its depth limit; here also for a long nested text that reaches the limit."""
MAX_CUT_TEXT = 16_384
"""The longest text of a nested blank node, reaching pySHACL's depth limit, that is written out (characters)."""
_LIMIT = 12
"""pySHACL's depth limit: ``stringify_blank_node`` returns :data:`TOO_DEEP` from ``recursion >= 12``."""


@dataclass
class _Open:
    """A text being computed: whether it reaches the depth limit, and whether pySHACL keeps it in its memo."""

    cut: bool = False
    kept: bool = False


class _Writes(dict[Any, str]):
    """Stands for pySHACL's memo while :class:`_TextByDepth` is installed: every read misses, a write is recorded.

    pySHACL reads ``stringify_blank_node.dict_cache[(id(graph), str(bnode))]`` before it spells a node and writes the
    text there when it is done.  The read must miss, since that key has no depth; the write says that pySHACL keeps
    this text, which :class:`_TextByDepth` then keeps under a key with the depth.
    """

    def __init__(self, owner: _TextByDepth) -> None:
        super().__init__()
        self._owner = owner

    def __setitem__(self, key: Any, value: str) -> None:
        """Keep nothing here: mark the text being computed as one pySHACL memoises."""
        if open_texts := self._owner.open_texts():
            open_texts[-1].kept = True


class _TextByDepth:
    """``stringify_blank_node``: pySHACL's undecorated function behind a memo keyed by graph, namespaces, label, depth.

    The function reads its memo as ``stringify_blank_node.dict_cache`` from its module, which is this object while it
    is installed, hence :attr:`dict_cache`.  The memo holds each graph and namespace manager it keys by ``id``, so no
    other object can take that ``id`` while it is in use.  The texts being computed are tracked per thread.
    """

    def __init__(self, render: Callable[..., str]) -> None:
        self._render = render
        self.dict_cache = _Writes(self)
        self._memo: dict[tuple[int, int, str, int], tuple[object, object, str, bool]] = {}
        self._local = threading.local()

    def open_texts(self) -> list[_Open]:
        """The texts this thread is computing, innermost last."""
        if not hasattr(self._local, "open"):
            self._local.open = []
        open_texts: list[_Open] = self._local.open
        return open_texts

    def __call__(self, graph: Any, bnode: Any, ns_manager: Any = None, recursion: int = 0) -> str:
        open_texts = self.open_texts()
        key = (id(graph), id(ns_manager), str(bnode), recursion)
        if recursion >= _LIMIT:
            text, cut = TOO_DEEP, True  # pySHACL's answer there, which it gives before it reads its memo
        elif (hit := self._memo.get(key)) is not None:
            text, cut = hit[2], hit[3]
        else:
            open_texts.append(_Open())
            try:
                text = self._render(graph, bnode, ns_manager=ns_manager, recursion=recursion)
            finally:
                done = open_texts.pop()
            cut = done.cut
            if done.kept:
                self._memo[key] = (graph, ns_manager, text, cut)
        if open_texts and cut:  # nested in the text of another blank node, which then reaches the limit too
            open_texts[-1].cut = True
            if len(text) > MAX_CUT_TEXT:
                return TOO_DEEP
        return text


@contextlib.contextmanager
def blank_node_text_by_content() -> Generator[bool]:
    """Spell blank nodes in pySHACL's messages by :class:`_TextByDepth` inside the block; the original is restored.

    Yields whether it is installed.  It patches a module global of pySHACL: run it under the lock
    :func:`ontolint.loader.network_disabled` holds, as every ontolint validation is.  A pySHACL whose function is not
    the memoised one of 0.40 (pyproject bounds it to ``>=0.40.2,<0.41``), or one already patched, is left as it is;
    a test fails when the installed pySHACL is not patched.
    """
    try:
        from pyshacl.rdfutil import stringify  # noqa: PLC0415 -- optional dependency, imported with ``validate``.
    except ImportError:
        yield False
        return
    original = getattr(stringify, "stringify_blank_node", None)
    render = getattr(original, "__wrapped__", None)
    if render is None or not isinstance(getattr(original, "dict_cache", None), dict):
        yield False
        return
    stringify.stringify_blank_node = _TextByDepth(render)
    try:
        yield True
    finally:
        stringify.stringify_blank_node = original
