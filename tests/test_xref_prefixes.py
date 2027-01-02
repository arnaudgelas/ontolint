"""The embedded list of database prefixes behind OBO017 (issue #123)."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import tracemalloc
import xml.etree.ElementTree as ET  # noqa: S405 -- test only
from importlib import resources
from pathlib import Path
from types import ModuleType

import pytest
from engine_seam import use_family_runner
from rdflib import Graph

from ontolint import engine
from ontolint.models import Finding
from ontolint.policy import Policy
from ontolint.rules import obo

PAIR_FREE_PEAK = 20_000_000  # bytes traced while OBO017 runs on a 3,002-triple graph
SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


@pytest.fixture(scope="module")
def generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("xref_prefixes", SCRIPTS / "xref_prefixes.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _text() -> str:
    return resources.files("ontolint").joinpath("data/xref_prefixes.txt").read_text(encoding="utf-8")


def test_the_list_names_its_source_and_is_sorted_lower_case_and_unique() -> None:
    lines = _text().splitlines()
    header = [line for line in lines if line.startswith("#")]
    names = [line for line in lines if not line.startswith("#")]

    assert re.search(r"^# Commit: [0-9a-f]{40} \(\d{4}-\d{2}-\d{2}\)$", "\n".join(header), re.MULTILINE)
    assert (
        "biopragmatics/bioregistry" in "\n".join(header)
        and "CC0" in "\n".join(header)
        and "MIT" not in "\n".join(header)
    )
    assert f"# Entries: {len(names)}" in header
    assert names == sorted(set(names))
    assert all(name == name.lower() and name.strip() == name and ":" not in name and name for name in names)


def test_the_databases_a_curator_writes_are_in_the_list() -> None:
    names = set(_text().splitlines())

    assert {"pmid", "doi", "go", "chebi", "ncit", "umls", "mesh", "wikipedia", "isbn", "orcid"} <= names


def test_the_generator_writes_the_names_synonyms_and_preferred_prefixes_lower_cased(generator: ModuleType) -> None:
    """Keys, synonyms and the entry's preferred prefix; not the obofoundry block, whose terms were not verified."""
    registry = {
        "Pmid": {"synonyms": ["PubMed", "MEDLINE"], "obofoundry": {"preferred_prefix": "OBOONLY"}},
        "go": {"preferred_prefix": "GO"},
        "x.y": {},
        "odd": {"synonyms": "not a list", "obofoundry": "not a dict"},
        "titled": {"synonyms": ["a database title", "has:colon"]},
    }

    assert generator.prefixes(registry) == ["go", "medline", "odd", "pmid", "pubmed", "titled", "x.y"]


def test_the_generator_is_deterministic(
    generator: ModuleType,
    tmp_path: Path,
) -> None:
    registry = {"b": {"synonyms": ["a"]}, "c": {}}
    source = tmp_path / "bioregistry.json"
    source.write_text(json.dumps(registry), encoding="utf-8")
    target = tmp_path / "out.txt"

    assert generator.main([str(source), "--commit", "a" * 40, "--date", "2026-01-02", "--output", str(target)]) == 0

    first = target.read_text(encoding="utf-8")
    assert first.endswith("\na\nb\nc\n") and "# Entries: 3" in first
    generator.main([str(source), "--commit", "a" * 40, "--date", "2026-01-02", "--output", str(target)])
    assert target.read_text(encoding="utf-8") == first


@pytest.fixture(scope="module")
def survey_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("xref_prefix_survey", SCRIPTS / "xref_prefix_survey.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # a dataclass looks its module up
    spec.loader.exec_module(module)
    return module


def test_the_survey_counts_each_xref_under_the_one_rule_that_would_speak_about_it(
    survey_module: ModuleType,
    tmp_path: Path,
) -> None:
    owl = tmp_path / "x.owl"
    owl.write_text(
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:owl="http://www.w3.org/2002/07/owl#"'
        ' xmlns:oboInOwl="http://www.geneontology.org/formats/oboInOwl#">'
        '<owl:Ontology><owl:versionIRI rdf:resource="http://purl.obolibrary.org/obo/x/releases/2026-01-02/x.owl"/></owl:Ontology>'
        "<oboInOwl:hasDbXref>PMID:1</oboInOwl:hasDbXref>"
        "<oboInOwl:hasDbXref>pmid:2</oboInOwl:hasDbXref>"
        "<oboInOwl:hasDbXref>NOSUCHDB:3</oboInOwl:hasDbXref>"
        "<oboInOwl:hasDbXref>NOSUCHDB:4</oboInOwl:hasDbXref>"
        '<oboInOwl:hasDbXref rdf:datatype="x">https://example.org/5</oboInOwl:hasDbXref>'
        "<oboInOwl:hasDbXref>no curie</oboInOwl:hasDbXref></rdf:RDF>",
        encoding="utf-8",
    )

    result = survey_module.survey(owl, survey_module.known_prefixes())

    assert (result.values, result.urls, result.malformed) == (6, 1, 1)
    assert dict(result.unknown) == {"NOSUCHDB": 2}
    assert result.version.endswith("/x/releases/2026-01-02/x.owl")


def test_the_survey_reads_a_resource_xref_as_a_url_and_keeps_lexical_whitespace(
    survey_module: ModuleType, tmp_path: Path
) -> None:
    owl = tmp_path / "ws.owl"
    owl.write_text(
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"'
        ' xmlns:oboInOwl="http://www.geneontology.org/formats/oboInOwl#">'
        '<oboInOwl:hasDbXref rdf:resource="https://example.org/1"/>'
        "<oboInOwl:hasDbXref> NOSUCHDB:2 </oboInOwl:hasDbXref></rdf:RDF>",
        encoding="utf-8",
    )

    result = survey_module.survey(owl, survey_module.known_prefixes())

    assert (result.values, result.urls, result.malformed, result.unknown_total) == (2, 1, 1, 0)  # OBO016, OBO015


def test_the_survey_is_namespace_aware_and_fails_on_input_it_cannot_read(
    survey_module: ModuleType, tmp_path: Path
) -> None:
    head = (
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:a="http://www.geneontology.org/formats/oboInOwl#"'
        ' xmlns:other="http://example.org/ns#">'
    )
    known = survey_module.known_prefixes()
    owl = tmp_path / "ns.owl"
    owl.write_text(
        head + "<other:hasDbXref>NOSUCHDB:1</other:hasDbXref><a:hasDbXref>NOSUCHDB:2</a:hasDbXref></rdf:RDF>",
        encoding="utf-8",
    )

    assert dict(survey_module.survey(owl, known).unknown) == {"NOSUCHDB": 1}  # another namespace's element, any prefix

    broken = tmp_path / "broken.owl"
    broken.write_bytes(head.encode() + b"<a:hasDbXref>\xff\xfe:1</a:hasDbXref></rdf:RDF>")
    with pytest.raises(ET.ParseError):
        survey_module.survey(broken, known)
    truncated = tmp_path / "truncated.owl"
    truncated.write_text(head + "<a:hasDbXref>PMID:1</a:hasDbXref>", encoding="utf-8")
    with pytest.raises(ET.ParseError):
        survey_module.survey(truncated, known)


def _graph_with_unknown_xref():  # noqa: ANN202 -- a test helper
    return Graph().parse(
        data=(
            "@prefix ex: <http://example.org/> . @prefix owl: <http://www.w3.org/2002/07/owl#> . "
            "@prefix oio: <http://www.geneontology.org/formats/oboInOwl#> . "
            'ex:A a owl:Class ; oio:hasDbXref "NOSUCHDB:1" .'
        ),
        format="turtle",
    )


def test_obo017_collects_only_when_it_is_selected(monkeypatch: pytest.MonkeyPatch) -> None:
    """An OBO015-only run, or one that ignores OBO017, neither loads the list nor builds an OBO017 finding."""

    loaded: list[str] = []
    real = obo._known_prefixes
    monkeypatch.setattr(obo, "_known_prefixes", lambda: loaded.append("loaded") or real())
    use_family_runner(monkeypatch, "obo", obo.run)

    def lint(selectors: list[str]) -> tuple[list[str], list[str]]:
        graph = _graph_with_unknown_xref()
        ctx = engine.build_context(graph, None, Policy())
        result = engine.execute(ctx, selectors)
        return [f.rule for f in result.findings], [f.rule for f in ctx.findings if f.rule == "OBO017"]

    rules, built = lint(["OBO015"])
    assert (rules, built, loaded) == ([], [], [])  # nothing for OBO017 was collected, let alone reported

    rules, built = lint(["OBO017"])
    assert rules == ["OBO017"] and len(built) == 1 and loaded == ["loaded"]

    obo_ids = [s.rule_id for s in obo.SPECS if s.rule_id != "OBO017"]
    loaded.clear()
    rules, built = lint(obo_ids)  # the OBO family with OBO017 ignored
    assert "OBO017" not in rules and built == [] and loaded == []


def _obo017(turtle: str) -> tuple[Finding, ...]:
    prefixes = (
        "@prefix ex: <http://example.org/> . @prefix owl: <http://www.w3.org/2002/07/owl#> . "
        "@prefix oio: <http://www.geneontology.org/formats/oboInOwl#> . "
    )
    graph = Graph().parse(data=prefixes + turtle, format="turtle")
    return engine.execute(engine.build_context(graph, None, Policy()), ["OBO017"]).findings


def test_obo017_reports_each_unknown_prefix_once_on_the_ontology() -> None:
    """Values are counted under their prefix, not reported one by one: the report is bounded by the prefixes."""
    classes = " ".join(f'ex:C{i:03d} a owl:Class ; oio:hasDbXref "GOC:c{i}", "PMID:{i}" .' for i in range(50))
    findings = _obo017('ex:onto a owl:Ontology . ex:A a owl:Class ; oio:hasDbXref "GOC:a", "PATOC:x" . ' + classes)

    assert [(f.rule, f.focus, f.subject[-1]) for f in findings] == [
        ("OBO017", "http://example.org/onto", "GOC"),
        ("OBO017", "http://example.org/onto", "PATOC"),
    ]
    goc = findings[0].message
    assert "51 database cross-references (oboInOwl:hasDbXref) on 51 terms" in goc
    assert "'GOC:a' on <http://example.org/A>, 'GOC:c0' on <http://example.org/C000>" in goc
    assert goc.endswith("and 48 more.")
    assert findings[0].related == ("http://example.org/A", "http://example.org/C000", "http://example.org/C001")
    assert "1 database cross-reference (oboInOwl:hasDbXref) on 1 term: 'PATOC:x'" in findings[1].message


def test_obo017_identity_is_the_prefix_not_its_values() -> None:
    """A new value with a prefix already reported changes the message, not the baseline identity."""
    before = _obo017('ex:onto a owl:Ontology . ex:A a owl:Class ; oio:hasDbXref "GOC:a" .')
    header = 'ex:onto a owl:Ontology . ex:A a owl:Class ; oio:hasDbXref "GOC:a" .'
    after = _obo017(header + ' ex:B a owl:Class ; oio:hasDbXref "GOC:b" .')

    assert [(f.focus, f.subject) for f in before] == [(f.focus, f.subject) for f in after]
    assert before[0].message != after[0].message


def test_obo017_without_an_ontology_header_reports_on_the_graph() -> None:
    findings = _obo017('ex:A a owl:Class ; oio:hasDbXref "NOSUCHDB:1" .')
    assert [f.focus for f in findings] == ["urn:ontolint:graph"]


def _fan_out(sources: int) -> Graph:
    """One malformed ``owl:Axiom`` with ``sources`` sources and as many unknown-prefix values."""
    term = 'ex:C{0} a owl:Class . _:ax owl:annotatedSource ex:C{0} ; oio:hasDbXref "ZZZNOPE:{0}" .'
    triples = " ".join(term.format(i) for i in range(sources))
    return Graph().parse(
        data="@prefix ex: <http://example.org/> . @prefix owl: <http://www.w3.org/2002/07/owl#> . "
        "@prefix oio: <http://www.geneontology.org/formats/oboInOwl#> . "
        f"ex:onto a owl:Ontology . _:ax a owl:Axiom . {triples}",
        format="turtle",
    )


def test_obo017_counts_a_many_source_axiom_without_storing_its_pairs() -> None:
    """Each source counts, unlike in OBO015, but the source-by-value product is counted, not held in memory."""
    graph = _fan_out(1000)  # 3,002 triples, 1,000,000 (term, value) pairs
    ctx = engine.build_context(graph, None, Policy())
    tracemalloc.start()
    try:
        findings = engine.execute(ctx, ["OBO017"]).findings
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert len(findings) == 1
    assert "1,000,000 database cross-references (oboInOwl:hasDbXref) on 1,000 terms" in findings[0].message
    assert "'ZZZNOPE:0' on <http://example.org/C0>, 'ZZZNOPE:1' on <http://example.org/C0>" in findings[0].message
    assert findings[0].message.endswith("and 999,997 more.")
    assert peak < PAIR_FREE_PEAK  # storing the pairs took over 100 MB here


def test_obo017_counts_a_value_on_a_term_and_on_its_axiom_annotation_once() -> None:
    findings = _obo017(
        'ex:onto a owl:Ontology . ex:A a owl:Class ; oio:hasDbXref "GOC:a" . ex:B a owl:Class . '
        '[] a owl:Axiom ; owl:annotatedSource ex:A, ex:B ; oio:hasDbXref "GOC:a" . '
        '[] a owl:Axiom ; owl:annotatedSource ex:B ; oio:hasDbXref "GOC:a", "GOC:b" .'
    )

    assert len(findings) == 1
    assert "3 database cross-references (oboInOwl:hasDbXref) on 2 terms" in findings[0].message
    on_b = "'GOC:a' on <http://example.org/B>, 'GOC:b' on <http://example.org/B>."
    assert f"'GOC:a' on <http://example.org/A>, {on_b}" in findings[0].message
