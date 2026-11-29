"""An ``owl:imports`` closure holds each module's triples once, not twice (issue #329).

The closure merges every module into one graph, and used to keep the module's own parsed graph as well: once as
``Module.graph`` and once inside the lazy source index of the module.  Dropping one of the two frees nothing, because
both point at the same graph; the measurement is in ``docs/performance.md``.  What stays of a module is its triples as
one compact tuple that the module and its source index share.
"""

# ruff: noqa: PLR2004

from __future__ import annotations

import gc
import weakref
from pathlib import Path

import pytest
from closure_support import PREFIXES, load_closure_of, retained, write_closure
from rdflib import Graph

from ontolint import imports as imports_module
from ontolint.loader import LoadedGraph, Module, load_document
from ontolint.paths import resolve_inputs
from ontolint.policy import Policy
from ontolint.source_locations import SourceIndex


def test_a_module_holds_its_triples_as_a_tuple_and_not_as_a_graph(tmp_path: Path) -> None:
    closure = load_closure_of(write_closure(tmp_path, 4, 20))

    for module in closure.loaded.modules:
        assert module.graph is not None
        assert not isinstance(module.graph, Graph), f"{module.display} keeps a second graph"
        assert isinstance(module.graph, tuple)


def test_the_triples_of_a_module_are_the_triples_of_its_file(tmp_path: Path) -> None:
    umbrella = write_closure(tmp_path, 3, 10)
    closure = load_closure_of(umbrella)

    held = {module.display: set(module.graph or ()) for module in closure.loaded.modules}

    for name in ("part0.ttl", "part1.ttl", "part2.ttl", "umbrella.ttl"):
        parsed = set(Graph().parse(tmp_path / name, format="turtle"))
        assert held[next(display for display in held if display.endswith(name))] == parsed, name
    union = set().union(*held.values())
    assert union == set(closure.loaded.graph)


def test_no_parsed_graph_of_an_imported_file_outlives_the_load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The graph a module was parsed into is garbage once the module is merged: nothing refers to it any more."""
    seen: list[weakref.ref[Graph]] = []
    original = imports_module.load_document

    def recording(*args: object, **kwargs: object) -> LoadedGraph:
        document = original(*args, **kwargs)  # type: ignore[arg-type]
        seen.append(weakref.ref(document.graph))
        return document

    monkeypatch.setattr(imports_module, "load_document", recording)

    closure = load_closure_of(write_closure(tmp_path, 5, 20))
    gc.collect()

    assert len(seen) == 5
    assert [ref for ref in seen if ref() is not None] == [], "a module graph is still referenced"
    assert closure.loaded.modules  # the closure itself is alive, so only the parsed graphs were released


def test_the_source_positions_of_a_module_are_those_of_its_file_alone(tmp_path: Path) -> None:
    closure = load_closure_of(write_closure(tmp_path, 3, 15))

    for module in closure.loaded.modules:
        name = module.display.rsplit("/", 1)[-1]
        item = resolve_inputs([str(tmp_path / name)], tmp_path)[0]
        alone = load_document(item, Policy(), tmp_path).source_index.locations
        assert alone, name
        assert dict(module.source_index.locations) == dict(alone), name


def test_the_source_positions_hold_for_the_syntaxes_that_have_them(tmp_path: Path) -> None:
    """RDF/XML and JSON-LD have their own locators; each must read the nodes of the file it was built from."""
    (tmp_path / "xml.rdf").write_text(
        '<?xml version="1.0"?>\n<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"\n'
        '  xmlns:owl="http://www.w3.org/2002/07/owl#">\n'
        '  <owl:Ontology rdf:about="https://closure.example/xml"/>\n'
        '  <owl:Class rdf:about="https://closure.example/xml#A"/>\n</rdf:RDF>\n',
        encoding="utf-8",
    )
    (tmp_path / "ld.jsonld").write_text(
        '{"@context": {"owl": "http://www.w3.org/2002/07/owl#"},\n "@graph": [\n'
        '  {"@id": "https://closure.example/ld", "@type": "owl:Ontology"},\n'
        '  {"@id": "https://closure.example/ld#A", "@type": "owl:Class"}]}\n',
        encoding="utf-8",
    )
    (tmp_path / "catalog-v001.xml").write_text(
        '<catalog xmlns="urn:oasis:names:tc:entity:xmlns:xml:catalog">'
        '<uri name="https://closure.example/xml" uri="xml.rdf"/>'
        '<uri name="https://closure.example/ld" uri="ld.jsonld"/>'
        "</catalog>",
        encoding="utf-8",
    )
    (tmp_path / "umbrella.ttl").write_text(
        PREFIXES + "<https://closure.example/umbrella> a owl:Ontology ;\n"
        "  owl:imports <https://closure.example/xml>, <https://closure.example/ld> .\n",
        encoding="utf-8",
    )

    closure = load_closure_of(tmp_path / "umbrella.ttl")

    by_name = {module.display.rsplit("/", 1)[-1]: module for module in closure.loaded.modules}
    for name in ("xml.rdf", "ld.jsonld"):
        item = resolve_inputs([str(tmp_path / name)], tmp_path)[0]
        alone = load_document(item, Policy(), tmp_path).source_index.locations
        assert alone, f"{name} has positions"
        assert dict(by_name[name].source_index.locations) == dict(alone), name


def test_a_closure_retains_about_one_graph_not_two(tmp_path: Path) -> None:
    """A closure of 12 modules keeps at most half as much again as one file with the same triples (it was twice)."""
    umbrella = write_closure(tmp_path, 12, 400)
    single = tmp_path / "single"
    single.mkdir()
    lines = [PREFIXES, "<https://closure.example/all> a owl:Ontology .\n"]
    lines += [
        f'<https://closure.example/part{i}#C{j}> a owl:Class ; rdfs:label "Part {i} class {j}"@en .\n'
        for i in range(12)
        for j in range(400)
    ]
    (single / "all.ttl").write_text("".join(lines), encoding="utf-8")
    item = resolve_inputs([str(single / "all.ttl")], single)[0]

    one_file = retained(lambda: load_document(item, Policy(), single))
    closure = retained(lambda: load_closure_of(umbrella))

    assert closure < 1.5 * one_file, f"{closure / one_file:.2f} times the size of one graph"


def test_a_module_built_with_a_graph_still_gives_that_graph_back() -> None:
    """Code that builds a ``Module`` with a graph (a library user, the tests of declarations) is not broken."""
    graph = Graph().parse(data="<https://x.example/a> a <https://x.example/B> .", format="turtle")

    module = Module("a.ttl", "file:///a.ttl", frozenset(), SourceIndex(), "", graph)

    assert module.as_graph() is graph


def test_a_module_holding_a_tuple_gives_a_graph_with_its_triples_and_one_holding_none_an_empty_graph() -> None:
    data = "<https://x.example/a> a <https://x.example/B>, <https://x.example/C> ."
    held = tuple(Graph().parse(data=data, format="turtle"))

    graph = Module("a.ttl", "file:///a.ttl", frozenset(), SourceIndex(), "", held).as_graph()

    assert isinstance(graph, Graph) and set(graph) == set(held) and len(graph) == 2
    assert len(Module("b.ttl", "file:///b.ttl", frozenset(), SourceIndex()).as_graph()) == 0
