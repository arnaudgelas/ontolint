"""The graph helpers on ``Linter`` are deprecated (#500): each warns, names what it calls, and returns its result.

These are the only callers of the five helpers in the repository; everything else calls the internal functions.
Pyright reports every call to a ``warnings.deprecated`` name; calling them is what this file is for, so it is off here.
"""

# pyright: reportDeprecated=false

from __future__ import annotations

import inspect

import pytest
from rdflib import BNode, Graph, URIRef
from rdflib.namespace import RDF, RDFS

from ontolint import Linter
from ontolint.graph import reachable, strongly_connected_components
from ontolint.rules.support import directed_edges, list_items, local_name

EX = "https://example.test/"
A, B, C, OUTSIDE = (URIRef(EX + name) for name in ("A", "B", "C", "Outside"))


@pytest.fixture(params=["class", "instance"])
def owner(request: pytest.FixtureRequest) -> type[Linter] | Linter:
    """The helpers are static methods: they are reached through the class and through an instance alike."""
    return Linter if request.param == "class" else Linter(Graph())


def _hierarchy() -> Graph:
    graph = Graph()
    for child, parent in ((A, B), (B, C), (C, A), (A, OUTSIDE)):
        graph.add((child, RDFS.subClassOf, parent))
    return graph


def _line() -> int:
    """The line its caller is running."""
    frame = inspect.currentframe()
    assert frame is not None and frame.f_back is not None
    return frame.f_back.f_lineno


def _check(record: pytest.WarningsRecorder, helper: str, target: str, line: int) -> None:
    """One warning, with the whole message (the user-facing contract), attributed to the line that called ``helper``."""
    expected = (
        f"Linter.{helper} is deprecated and will be removed in a later minor release. "
        f"It has no public replacement: it only calls {target}, "
        "which is internal and may change without notice; copy that function if you need it."
    )
    assert [(w.category, str(w.message)) for w in record] == [(DeprecationWarning, expected)]
    assert (record[0].filename, record[0].lineno) == (__file__, line), "the warning points at the caller"


def test_local_name_warns_and_returns_the_local_name(owner: type[Linter] | Linter) -> None:
    iri = URIRef(EX + "onto#Thing")

    with pytest.warns(DeprecationWarning) as record:
        result, line = owner.local_name(iri), _line()

    _check(record, "local_name", "ontolint.rules.support.local_name", line)
    assert result == local_name(iri) == "Thing"


def test_directed_edges_warns_and_returns_the_allowed_edges(owner: type[Linter] | Linter) -> None:
    graph, allowed = _hierarchy(), {A, B, C}

    with pytest.warns(DeprecationWarning) as record:
        result, line = owner.directed_edges(graph, RDFS.subClassOf, allowed), _line()

    _check(record, "directed_edges", "ontolint.rules.support.directed_edges", line)
    assert result == directed_edges(graph, RDFS.subClassOf, allowed) == {(A, B), (B, C), (C, A)}


def test_components_warns_and_returns_the_strongly_connected_components(owner: type[Linter] | Linter) -> None:
    nodes, edges = [A, B, C, OUTSIDE], [(A, B), (B, C), (C, A), (A, OUTSIDE)]

    with pytest.warns(DeprecationWarning) as record:
        result, line = owner.components(nodes, edges), _line()

    _check(record, "components", "ontolint.graph.strongly_connected_components", line)
    assert result == strongly_connected_components(nodes, edges)
    assert sorted(map(len, result)) == [1, 3]


def test_reachable_warns_and_answers_as_the_graph_function(owner: type[Linter] | Linter) -> None:
    adjacency = {A: {B}, B: {C}}

    with pytest.warns(DeprecationWarning) as record:
        blocked, line = owner.reachable(adjacency, A, C, ignore=(B, C)), _line()
    _check(record, "reachable", "ontolint.graph.reachable", line)
    with pytest.warns(DeprecationWarning) as record:
        found, line = owner.reachable(adjacency, A, C), _line()
    _check(record, "reachable", "ontolint.graph.reachable", line)

    assert blocked is reachable(adjacency, A, C, ignore=(B, C)) is False
    assert found is reachable(adjacency, A, C) is True


def test_list_items_warns_and_returns_the_list_members(owner: type[Linter] | Linter) -> None:
    graph, head, tail = Graph(), BNode(), BNode()
    graph.add((head, RDF.first, A))
    graph.add((head, RDF.rest, tail))
    graph.add((tail, RDF.first, B))
    graph.add((tail, RDF.rest, RDF.nil))

    with pytest.warns(DeprecationWarning) as record:
        result, line = owner.list_items(graph, head), _line()
    _check(record, "list_items", "ontolint.rules.support.list_items", line)
    with pytest.warns(DeprecationWarning) as record:
        capped, line = owner.list_items(graph, head, limit=1), _line()
    _check(record, "list_items", "ontolint.rules.support.list_items", line)

    assert result == list_items(graph, head) == [A, B]
    assert capped == list_items(graph, head, limit=1)
    assert capped is None
