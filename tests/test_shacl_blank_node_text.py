"""pySHACL's text for a blank node in a SHACL001 message is a function of the graph alone (issue #400).

pySHACL memoises the text of a blank node without its depth, so a blank node on a cycle got the text of whichever depth
pySHACL met it at first: an order that follows the hash of the labels.  One file gave two messages, and two version 1
fingerprints, from one run to the next.  Under :func:`blank_node_text_by_content` a text is the one pySHACL computes
without a memo, and a long nested text that reaches the depth limit is written as pySHACL's marker.
"""

# ruff: noqa: S603, SLF001 -- runs this interpreter with fixed arguments; reads the patched function's memo

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from typing import Any

import pytest
from pyshacl.rdfutil import stringify
from rdflib import BNode, Graph, Literal, URIRef
from rdflib.collection import Collection
from rdflib.namespace import RDF

from ontolint import worker
from ontolint.adapters import blank_node_text, shacl
from ontolint.adapters.blank_node_text import MAX_CUT_TEXT, TOO_DEEP, blank_node_text_by_content

EX = "https://example.test/"
UNROLLED = 6
"""How many times pySHACL writes a blank node on a cycle, at ``recursion`` 1, 3, ... 11, before its marker."""
K, V, LINK = URIRef(EX + "K"), URIRef(EX + "v"), URIRef(EX + "link")
SHAPES = (
    "@prefix sh: <http://www.w3.org/ns/shacl#> . @prefix ex: <https://example.test/> .\n"
    "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n"
    "ex:S a sh:NodeShape ; sh:targetClass ex:K ;\n"
    "  sh:property [ sh:path ex:v ; sh:datatype xsd:integer ; sh:maxCount 1 ] .\n"
)
# a has two values and links to b; b has a value that is no integer and links to itself.  pySHACL spells b for the
# datatype result and a for the count result, in an order that follows the hash of their labels.
DRIVER = """
import json, sys
from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import RDF
from ontolint.adapters.shacl import shacl_issues
EX = "https://example.test/"
K, V, LINK = URIRef(EX + "K"), URIRef(EX + "v"), URIRef(EX + "link")
a, b, g = BNode("a"), BNode("b"), Graph()
for triple in [(a, RDF.type, K), (a, V, Literal(1)), (a, V, Literal(2)), (a, LINK, b),
               (b, RDF.type, K), (b, V, Literal("bad", lang="en")), (b, LINK, b)]:
    g.add(triple)
print(json.dumps(sorted(f.message for f in shacl_issues(g, Graph().parse(data=sys.argv[1], format="turtle")))))
"""


def cycle(*, reverse: bool = False) -> tuple[Graph, BNode, BNode]:
    """The graph of :data:`DRIVER`, with new labels, its triples added in that order or reversed, and a and b."""
    a, b, g = BNode(), BNode(), Graph()
    triples = [(a, RDF.type, K), (a, V, Literal(1)), (a, V, Literal(2)), (a, LINK, b)]
    triples += [(b, RDF.type, K), (b, V, Literal("bad", lang="en")), (b, LINK, b)]
    for triple in triples[::-1] if reverse else triples:
        g.add(triple)
    return g, a, b


def _messages(seed: str) -> list[str]:
    env = {**os.environ, "PYTHONHASHSEED": seed}
    done = subprocess.run(
        [sys.executable, "-c", DRIVER, SHAPES], env=env, capture_output=True, text=True, timeout=120, check=True
    )
    messages: list[str] = json.loads(done.stdout)
    return messages


def test_a_cyclic_blank_node_has_one_message_whatever_the_hash_seed() -> None:
    """The reproduction: without the patch seeds 0 and 1 give one count message and seeds 2 and 3 another."""
    runs = {seed: _messages(seed) for seed in ("0", "1", "2", "3")}

    assert len({json.dumps(messages) for messages in runs.values()}) == 1, runs


def _alone(build: Callable[[], tuple[Any, ...]], node: int = 1) -> str:
    """pySHACL's own text of a node of a new graph, spelled first: its memo then serves no text at another depth."""
    built = build()
    return stringify.stringify_node(built[0], built[node])


def test_the_patch_writes_the_text_pyshacl_writes_for_a_node_it_spells_first() -> None:
    """The text a node got when pySHACL met it first, and so its message and version 1 fingerprint, do not move."""
    g, a, b = cycle()
    with blank_node_text_by_content():
        texts = (stringify.stringify_node(g, a), stringify.stringify_node(g, b))

    assert texts == (_alone(cycle), _alone(cycle, 2))
    assert texts[1].count(f"<{LINK}>") == UNROLLED  # b down to pySHACL's limit, then its marker
    assert texts[1].count(TOO_DEEP) == 1


def test_pyshacl_alone_spells_a_node_by_the_order_it_met_it() -> None:
    """The canary of the workaround: when this fails, pySHACL no longer serves a text at another depth."""
    g, a, b = cycle()
    stringify.stringify_node(g, a)
    b_after_a = stringify.stringify_node(g, b)

    assert len(b_after_a) < len(_alone(cycle, 2))  # b's text, cut while spelling a, two levels down, served at the top


def test_under_the_patch_the_order_of_spelling_changes_nothing() -> None:
    g, a, b = cycle()
    with blank_node_text_by_content():
        a_first = (stringify.stringify_node(g, a), stringify.stringify_node(g, b))
    with blank_node_text_by_content():
        b_first = (stringify.stringify_node(g, b), stringify.stringify_node(g, a))

    assert a_first == b_first[::-1]


def _self_loop() -> tuple[Graph, BNode]:
    g, a = Graph(), BNode()
    g.add((a, LINK, a))
    g.add((a, V, Literal("x")))
    return g, a


def _chain() -> tuple[Graph, BNode]:
    """Nine blank nodes in a row: pySHACL writes the first six and its marker."""
    g, nodes = Graph(), [BNode() for _ in range(9)]
    for i, (outer, inner) in enumerate(zip(nodes, nodes[1:], strict=False)):
        g.add((outer, LINK, inner))
        g.add((outer, V, Literal(i)))
    return g, nodes[0]


def _acyclic() -> tuple[Graph, BNode]:
    """A blank node three levels deep, with a list: within pySHACL's limit."""
    g, top, middle, bottom, items = Graph(), BNode(), BNode(), BNode(), BNode()
    g.add((top, LINK, middle))
    g.add((top, V, Literal("t")))
    g.add((middle, LINK, bottom))
    g.add((bottom, V, items))
    Collection(g, items, [Literal(1), URIRef(EX + "x"), BNode()])
    return g, top


@pytest.mark.parametrize("build", [_self_loop, _chain, _acyclic], ids=["self-loop", "chain-of-9", "within-the-limit"])
def test_a_text_that_was_stable_is_unchanged(build: Callable[[], tuple[Graph, BNode]]) -> None:
    """A node met at one depth, past the limit or within it: its text, message and version 1 fingerprint do not move."""
    g, top = build()
    with blank_node_text_by_content():
        patched = stringify.stringify_node(g, top)

    assert patched == _alone(build)
    assert (TOO_DEEP in patched) is (build is not _acyclic)


def _complete(size: int) -> tuple[Graph, BNode]:
    """``size`` blank nodes that each link to all of them: a text without a memo has size**6 paths."""
    g, nodes = Graph(), [BNode() for _ in range(size)]
    for i, node in enumerate(nodes):
        g.add((node, V, Literal(i)))
        for other in nodes:
            g.add((node, LINK, other))
    return g, nodes[0]


def test_a_long_nested_text_that_reaches_the_limit_is_the_marker() -> None:
    """Written out, the text of four blank nodes linked to each other weighs 345 kB; the bound keeps it under 1 kB."""
    g, top = _complete(4)
    with blank_node_text_by_content():
        text = stringify.stringify_node(g, top)

    links = ", ".join([TOO_DEEP] * 4)  # each nested text is past the bound
    assert text == f'[ <{LINK}> {links} ; <{V}> Literal("0", datatype=xsd:integer) ]'


def test_a_nested_text_that_reaches_the_limit_is_kept_up_to_the_bound() -> None:
    """The bound is on the nested text: a self-loop is written out while its text two levels down is within it."""
    g, a = Graph(), BNode()
    g.add((a, LINK, a))
    g.add((a, V, Literal("x" * 3200)))
    with blank_node_text_by_content():
        short = stringify.stringify_node(g, a)
    unpatched = stringify.stringify_node(*_rebuilt(g, a))
    g.set((a, V, Literal("x" * 3300)))
    with blank_node_text_by_content():
        long = stringify.stringify_node(g, a)

    assert short.count("x" * 3200) == UNROLLED  # the nested text, five of them: 16,382 characters
    assert short == unpatched
    assert long == f'[ <{LINK}> {TOO_DEEP} ; <{V}> Literal("{"x" * 3300}") ]'  # the nested text: 16,882
    assert len(short) > MAX_CUT_TEXT


def _rebuilt(g: Graph, node: BNode) -> tuple[Graph, BNode]:
    """A copy of ``g`` that pySHACL has never spelled."""
    copy = Graph()
    for triple in g:
        copy.add(triple)
    return copy, node


def test_the_memo_keeps_what_pyshacl_keeps_and_no_list_cell() -> None:
    """pySHACL never memoises a list cell; nor does the patch, so MetaSHACL on a long list costs what it did (#62)."""
    g, top = _acyclic()
    with blank_node_text_by_content():
        stringify.stringify_node(g, top)
        patched = stringify.stringify_blank_node
        assert isinstance(patched, blank_node_text._TextByDepth)
        kept = {label for _graph, _ns, label, _depth in patched._memo}

    middle = g.value(top, LINK)
    assert kept == {str(top), str(middle), str(g.value(middle, LINK))}  # not the list's cells, nor its empty item


def test_a_graph_that_takes_a_freed_graphs_place_reads_its_own_content() -> None:
    """The memo is keyed by ``id(graph)``; it holds the graphs it keys by, so no id is reused meanwhile."""
    label = BNode()
    with blank_node_text_by_content():
        first = Graph()
        first.add((label, V, Literal("first")))
        before = stringify.stringify_node(first, label)
        del first
        second = Graph()
        second.add((label, V, Literal("second")))
        after = stringify.stringify_node(second, label)

    assert "first" in before
    assert "second" in after


def test_pyshacls_memo_is_neither_read_nor_filled_while_patched() -> None:
    original = stringify.stringify_blank_node
    g, a, b = cycle()
    before = dict(original.dict_cache)  # type: ignore[attr-defined]
    with blank_node_text_by_content() as installed:
        patched = stringify.stringify_blank_node
        for node in (a, b):
            stringify.stringify_node(g, node)
        assert installed
        assert isinstance(patched, blank_node_text._TextByDepth)
        patched.dict_cache["outside any text"] = "kept nowhere"
        assert patched.dict_cache == {}
        assert {key[3] for key in patched._memo} == {1, 3, 5, 7, 9, 11}  # b at every depth, a at the top

    assert original.dict_cache == before  # type: ignore[attr-defined]


def test_a_validation_spells_through_the_patch() -> None:
    g, _a, _b = cycle()
    seen: list[bool] = []
    render = blank_node_text._TextByDepth.__call__

    def spy(self: blank_node_text._TextByDepth, *args: object, **kwargs: object) -> str:
        seen.append(True)
        return render(self, *args, **kwargs)  # type: ignore[arg-type]

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(blank_node_text._TextByDepth, "__call__", spy)
        shacl.shacl_issues(g, Graph().parse(data=SHAPES, format="turtle"))

    assert seen


def test_the_original_function_is_restored_even_after_an_error() -> None:
    original = stringify.stringify_blank_node
    with pytest.raises(RuntimeError), blank_node_text_by_content():
        assert isinstance(stringify.stringify_blank_node, blank_node_text._TextByDepth)
        raise RuntimeError
    assert stringify.stringify_blank_node is original


def test_a_nested_block_and_an_unknown_pyshacl_leave_the_function_as_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    with blank_node_text_by_content():
        outer = stringify.stringify_blank_node
        with blank_node_text_by_content() as installed:
            assert not installed
            assert stringify.stringify_blank_node is outer

    def plain(*_args: object, **_kwargs: object) -> str:
        return "plain"

    monkeypatch.setattr(stringify, "stringify_blank_node", plain)
    with blank_node_text_by_content() as installed:
        assert not installed
        assert stringify.stringify_blank_node is plain
    monkeypatch.setitem(sys.modules, "pyshacl.rdfutil", None)
    with blank_node_text_by_content() as installed:
        assert not installed


@pytest.mark.parametrize("order", ["as built", "reversed"])
def test_the_worker_task_answers_with_the_in_process_findings_on_a_cyclic_blank_node(order: str) -> None:
    """The example of the flaky property of ``test_validation_budget``, without Hypothesis.

    The worker's decoded graph lists its triples in another order, and pySHACL met the blank nodes in an order that
    followed it and their labels' hash; the count message must not follow it.
    """
    data, _a, _b = cycle(reverse=order == "reversed")
    shapes = Graph().parse(data=SHAPES, format="turtle")
    task = shacl._ValidationJob(worker.encode_graph(data), worker.encode_graph(shapes))

    for _ in range(3):
        decoded = shacl._results_from_json(json.loads(task.run())["results"])
        assert decoded == shacl.shacl_results(data, shapes)
    (count,) = [r.finding.message for r in decoded if r.finding.message.startswith("More than 1 values")]
    assert count.count(f"<{LINK}>") == UNROLLED  # a, then b down to pySHACL's limit
    assert count.count(TOO_DEEP) == 1
