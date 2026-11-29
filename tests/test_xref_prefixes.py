"""The embedded list of database prefixes behind OBO017 (issue #123)."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from importlib import resources
from pathlib import Path
from types import ModuleType

import pytest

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
    assert "biopragmatics/bioregistry" in "\n".join(header) and "MIT" in "\n".join(header)
    assert f"# Entries: {len(names)}" in header
    assert names == sorted(set(names))
    assert all(name == name.lower() and name.strip() == name and ":" not in name and name for name in names)


def test_the_databases_a_curator_writes_are_in_the_list() -> None:
    names = set(_text().splitlines())

    assert {"pmid", "doi", "go", "chebi", "ncit", "umls", "mesh", "wikipedia", "isbn", "orcid"} <= names


def test_the_generator_writes_the_names_synonyms_and_preferred_prefixes_lower_cased(generator: ModuleType) -> None:
    registry = {
        "Pmid": {"synonyms": ["PubMed", "MEDLINE"], "obofoundry": {"preferred_prefix": "PMID"}},
        "go": {"preferred_prefix": "GO"},
        "x.y": {},
        "odd": {"synonyms": "not a list", "obofoundry": "not a dict"},
        "titled": {"synonyms": ["a database title", "has:colon"]},
    }

    assert generator.prefixes(registry) == ["go", "medline", "odd", "pmid", "pubmed", "titled", "x.y"]


def test_the_generator_is_deterministic_and_the_committed_file_is_what_it_writes(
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
    committed = _text().splitlines()
    rewritten = generator.render({k: {} for k in committed if not k.startswith("#")}, "x" * 40, "2026-01-01")
    assert [line for line in rewritten.splitlines() if not line.startswith("#")] == [
        line for line in committed if not line.startswith("#")
    ]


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
        '<rdf:RDF xmlns:rdf="r" xmlns:oboInOwl="o"><owl:Ontology><owl:versionIRI rdf:resource="http://purl.obolibrary.org/obo/x/releases/2026-01-02/x.owl"/></owl:Ontology>'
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
