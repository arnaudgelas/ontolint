"""The one place where the tests make the source locator fail inside a whole run (``break_the_locator``, #429).

No input file makes the locator raise: a failure there is a bug, and ``SourceIndex.locations`` turns it into an empty
index and a :attr:`~ontolint.source_locations.SourceIndex.problem` so that it costs only the SARIF regions.  A test of
that guard on one index calls ``build_source_index`` with a graph whose prefixes cannot be read (the locator reads
them only when the positions are asked for).  A test of what a run does with it (the SARIF notification, one per
module of a closure) goes through :func:`break_the_locator`, which replaces the index the loader builds for every file
it parses with one whose positions cannot be computed.  It names only public names: the loader's
``build_source_index`` (where every parsed file gets its index, ``load_document``) and ``SourceIndex``.  A refactor
that built the index elsewhere would make the run keep its regions and fail the tests that use the seam, not let them
pass.
"""

from __future__ import annotations

from collections.abc import Mapping

import pytest
from rdflib import Graph
from rdflib.term import Node

from ontolint import loader
from ontolint.reporting import Location
from ontolint.source_locations import SourceIndex


def break_the_locator(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    """Until the test ends, every file the loader parses gets an index whose positions raise ``error`` when read."""

    def failing() -> Mapping[Node, Location]:
        raise error

    def build(_data: bytes, _fmt: str, _public_id: str, _graph: Graph) -> SourceIndex:
        return SourceIndex(build=failing)

    monkeypatch.setattr(loader, "build_source_index", build)
