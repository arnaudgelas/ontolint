"""Which terms a closure's root decides ownership with (issue #328, found reviewing the EMMO closure).

In an import closure the root file's own declarations decide which terms the run owns, "so a large import never
outweighs them".  A root that declares nothing of its own but the annotation properties it uses (OWL 2 DL makes a file
declare them: ``bibo:doi a owl:AnnotationProperty``) has no terms of its own, and its borrowed declarations must not
decide: EMMO's ``emmo.ttl`` made the ``bibo:`` namespace the owned one, so the 2,044 terms of EMMO were not judged and
two annotation properties of another vocabulary were reported as unlabelled.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from rdflib import Graph, URIRef

from ontolint.cli import main
from ontolint.engine import build_context
from ontolint.imports import load_closure, read_catalog
from ontolint.loader import LoadedGraph, load_document
from ontolint.paths import resolve_inputs
from ontolint.policy import Policy

PREFIXES = """\
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix dcterms: <http://purl.org/dc/terms/> .
@prefix bibo: <http://purl.org/ontology/bibo/> .
@prefix ex: <https://x.example/onto#> .
@prefix other: <https://y.example/vocab#> .
"""
BORROWED = ("https://x.example/onto#", "http://purl.org/ontology/bibo/doi", "http://purl.org/ontology/bibo/status")


def _closure(directory: Path, root: str, module: str) -> Path:
    (directory / "catalog-v001.xml").write_text(
        '<catalog xmlns="urn:oasis:names:tc:entity:xmlns:xml:catalog">'
        '<uri name="https://x.example/mod" uri="mod.ttl"/></catalog>',
        encoding="utf-8",
    )
    (directory / "mod.ttl").write_text(PREFIXES + module, encoding="utf-8")
    (directory / "root.ttl").write_text(PREFIXES + root, encoding="utf-8")
    return directory / "root.ttl"


def _lex001(capsys: pytest.CaptureFixture[str], root: Path) -> set[str]:
    catalog = str(root.parent / "catalog-v001.xml")
    arguments = ["--follow-imports", "--import-root", str(root.parent), "--catalog", catalog]
    code = main([str(root), *arguments, "--format", "json", "--fail-on", "never", "--select", "LEX001"])
    assert code == 0
    return {f["focus"] for f in json.loads(capsys.readouterr().out)["findings"] if f["rule"] == "LEX001"}


# A root that only declares the annotation properties it uses; the module holds the ontology's own terms.
BORROWING_ROOT = """\
<https://x.example/root> a owl:Ontology ; owl:imports <https://x.example/mod> .
bibo:doi a owl:AnnotationProperty .
bibo:status a owl:AnnotationProperty .
dcterms:created a owl:AnnotationProperty .
"""
OWN_TERMS = "<https://x.example/mod> a owl:Ontology .\n" + "".join(
    f'ex:C{i} a owl:Class ; rdfs:label "C{i}"@en .\n' for i in range(5)
)


def test_a_root_that_only_borrows_annotation_properties_does_not_decide_ownership(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _closure(tmp_path, BORROWING_ROOT, OWN_TERMS + "ex:Unlabelled a owl:Class .\n")

    assert _lex001(capsys, root) == {"https://x.example/onto#Unlabelled"}


def test_the_borrowed_declarations_are_not_owned_and_the_namespace_of_the_closure_is(tmp_path: Path) -> None:
    root = _closure(tmp_path, BORROWING_ROOT, OWN_TERMS)
    policy = Policy()
    item = resolve_inputs([str(root)], tmp_path)[0]
    document = load_document(item, policy, tmp_path)
    catalog = read_catalog(tmp_path / "catalog-v001.xml", policy.max_input_bytes)
    closure = load_closure(
        LoadedGraph(document.graph, document.source_index), root, policy, catalog, item, import_root=tmp_path
    )
    graph = closure.loaded.graph

    ctx = build_context(graph, None, Policy(root_terms=closure.loaded.modules[0].declared))

    assert ctx.context.ownership.dominant_namespace == "https://x.example/onto#"
    assert not any(str(term).startswith(BORROWED[1:]) for term in ctx.terms)
    assert {str(t) for t in ctx.terms} == {f"https://x.example/onto#C{i}" for i in range(5)}


# --- what must not change ----------------------------------------------------------------------------------------


def test_a_root_with_its_own_terms_still_decides_so_that_a_large_import_never_outweighs_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _closure(
        tmp_path,
        "<https://x.example/root> a owl:Ontology ; owl:imports <https://x.example/mod> .\n"
        "bibo:doi a owl:AnnotationProperty .\n"
        'ex:Mine a owl:Class ; rdfs:label "Mine"@en .\nex:Bare a owl:Class .\n',
        "<https://x.example/mod> a owl:Ontology .\n" + "".join(f"other:T{i} a owl:Class .\n" for i in range(20)),
    )

    assert _lex001(capsys, root) == {"https://x.example/onto#Bare"}


def test_an_annotation_property_the_root_mints_in_its_own_namespace_is_its_own_even_when_bare(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _closure(
        tmp_path,
        "<https://x.example/onto> a owl:Ontology ; owl:imports <https://x.example/mod> .\n"
        "<https://x.example/onto#note> a owl:AnnotationProperty .\n",
        "<https://x.example/mod> a owl:Ontology .\n" + "".join(f"other:T{i} a owl:Class .\n" for i in range(20)),
    )

    assert _lex001(capsys, root) == {"https://x.example/onto#note"}


def test_a_root_with_no_term_at_all_leaves_the_decision_to_the_closure(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _closure(
        tmp_path,
        "<https://x.example/root> a owl:Ontology ; owl:imports <https://x.example/mod> .\n",
        OWN_TERMS + "ex:Unlabelled a owl:Class .\n",
    )

    assert _lex001(capsys, root) == {"https://x.example/onto#Unlabelled"}


def test_the_graph_of_a_single_file_is_not_touched_by_the_rule() -> None:
    """Without a closure there are no root terms: the borrowed declarations are the well-known list's business."""
    graph = Graph().parse(data=PREFIXES + BORROWING_ROOT + OWN_TERMS, format="turtle")

    ctx = build_context(graph, None, Policy())

    assert {str(t) for t in ctx.terms} == {f"https://x.example/onto#C{i}" for i in range(5)} | set()
    assert URIRef("http://purl.org/ontology/bibo/doi") not in ctx.terms
