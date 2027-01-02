"""OBO017's counts on malformed axioms with many ``owl:annotatedSource`` terms: exact, and no walk per prefix (#384)."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis_strategies import budget
from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF

from ontolint import engine
from ontolint.models import Finding
from ontolint.policy import Policy
from ontolint.rules import obo

EX = "http://example.org/"
TERMS = 6
SIZE = 200
LOOKS_PER_TRIPLE = 4


def _graph(holders: list[tuple[set[int], set[str]]]) -> Graph:
    """``TERMS`` or more classes, and each holder: the terms it is about and its values.

    A holder about one term is the term itself when its index is even, so that a term and the axiom annotations of it
    share values; every other holder is an ``owl:Axiom``.
    """
    graph = Graph()
    for i in range(max(TERMS, *(max(terms) + 1 for terms, _ in holders))):
        graph.add((URIRef(f"{EX}C{i}"), RDF.type, OWL.Class))
    for index, (terms, values) in enumerate(holders):
        holder = URIRef(f"{EX}C{min(terms)}") if len(terms) == 1 and index % 2 == 0 else BNode()
        if isinstance(holder, BNode):
            graph.add((holder, RDF.type, OWL.Axiom))
            for term in terms:
                graph.add((holder, OWL.annotatedSource, URIRef(f"{EX}C{term}")))
        for value in values:
            graph.add((holder, obo.OIO_DB_XREF, Literal(value)))
    return graph


def _expected(holders: list[tuple[set[int], set[str]]]) -> list[tuple[str, str, tuple[str, ...]]]:
    """(prefix, end of the message, related terms) from the full list of (term, value) pairs."""
    pairs = {(f"{EX}C{term}", value) for terms, values in holders for term in terms for value in values}
    rows: list[tuple[str, str, tuple[str, ...]]] = []
    for prefix in sorted({value.partition(":")[0] for _, value in pairs}):
        mine = sorted(pair for pair in pairs if pair[1].startswith(prefix + ":"))
        terms = {term for term, _ in mine}
        shown = mine[: obo.XREF_EXAMPLES]
        rest = len(mine) - len(shown)
        text = (
            f"{len(mine)} database cross-reference{'s' * (len(mine) != 1)} (oboInOwl:hasDbXref) on "
            f"{len(terms)} term{'s' * (len(terms) != 1)}: "
            + ", ".join(f"{value!r} on <{term}>" for term, value in shown)
            + (f" and {rest} more." if rest else ".")
        )
        rows.append((prefix, text, tuple(dict.fromkeys(term for term, _ in shown))))
    return rows


def _findings(graph: Graph) -> tuple[Finding, ...]:
    return engine.execute(engine.build_context(graph, None, Policy()), ["OBO017"]).findings


VALUES = st.sets(st.sampled_from([f"{prefix}:{n}" for prefix in ("XNOPE", "YNOPE") for n in range(3)]), min_size=1)
HOLDERS = st.lists(st.tuples(st.sets(st.integers(0, TERMS - 1), min_size=1), VALUES), min_size=1, max_size=6)


@budget()
@given(HOLDERS)
def test_counts_and_examples_equal_those_of_the_listed_pairs(holders: list[tuple[set[int], set[str]]]) -> None:
    """Overlapping, nested, equal and disjoint sets of sources, with values and prefixes shared between them."""
    found = [(f.subject[-1], f.message.partition("is used by ")[2], f.related) for f in _findings(_graph(holders))]

    assert found == _expected(holders)


class _CountedTerm(str):  # noqa: SLOT000 -- the counter is on the class
    """A term IRI that counts how often it is looked up in, or put into, a set or a dictionary."""

    looks = 0

    def __str__(self) -> str:  # the rule keeps ``str(term)``: stay a counted term
        return self

    def __hash__(self) -> int:
        type(self).looks += 1
        return super().__hash__()


def _looks(graph: Graph, monkeypatch: pytest.MonkeyPatch) -> int:
    """How many times OBO017 handles a source in a set while it counts the prefixes of ``graph``."""
    ctx = engine.build_context(graph, None, Policy())
    terms = [term for term in ctx.classes if isinstance(term, URIRef)]
    real = obo._xref_foci
    with monkeypatch.context() as patch:
        patch.setattr(obo, "_xref_foci", lambda *args: [_CountedTerm(term) for term in real(*args)])
        _CountedTerm.looks = 0
        obo._unknown_prefix(ctx, terms)
    assert len(ctx.findings) == SIZE
    return _CountedTerm.looks


@pytest.mark.parametrize("shape", ["one holder", "overlapping holders", "the same two holders"])
def test_the_sources_of_an_axiom_are_not_walked_once_per_prefix(shape: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """``SIZE`` sources and ``SIZE`` prefixes: a walk per prefix handles ``SIZE`` squared (40,000) terms."""
    values = [f"ZZ{i}NOPE:1" for i in range(SIZE)]
    holders = [(set(range(SIZE)), set(values))]
    if shape == "overlapping holders":  # a different set of holders for each prefix, all with the large one
        holders += [({i}, {value}) for i, value in enumerate(values)]
    elif shape == "the same two holders":
        holders += [(set(range(SIZE // 2, SIZE + SIZE // 2)), set(values))]
    graph = _graph(holders)

    assert _looks(graph, monkeypatch) <= LOOKS_PER_TRIPLE * len(graph)
