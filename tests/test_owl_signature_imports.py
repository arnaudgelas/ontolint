"""OWL005 and OWL006 read a signature inherited from a super-property that an import closure brings in (issue #339).

The rules read the run's merged graph, so a super-property declared in an imported module gives its sub-property in the
root its domain and range, and one that is not imported gives nothing.  A hint (``schema:domainIncludes``) is inherited
the same way, because the rules count a hint as a domain.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from ontolint.cli import main

PREFIXES = """\
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix schema: <https://schema.org/> .
@prefix ex: <https://x.example/onto#> .
"""
ROOT = (
    "<https://x.example/root> a owl:Ontology ; owl:imports <https://x.example/mod> .\n"
    "ex:p a owl:ObjectProperty ; rdfs:subPropertyOf ex:q .\n"
)
STATED = "<https://x.example/mod> a owl:Ontology .\nex:q a owl:ObjectProperty ; rdfs:domain ex:A ; rdfs:range ex:B .\n"
HINTED = (
    "<https://x.example/mod> a owl:Ontology .\n"
    "ex:q a owl:ObjectProperty ; schema:domainIncludes ex:A ; schema:rangeIncludes ex:B .\n"
)
EQUIVALENT = (
    "<https://x.example/mod> a owl:Ontology .\n"
    "ex:q a owl:ObjectProperty ; owl:equivalentProperty ex:z .\n"
    "ex:z a owl:ObjectProperty ; rdfs:domain ex:A ; rdfs:range ex:B .\n"
)
BOTH_OPEN = 2
VERSION = 2  # the definition version of unsigned_properties since issue #339
OPEN = "<https://x.example/mod> a owl:Ontology .\nex:q a owl:ObjectProperty .\n"


def _report(directory: Path, module: str, *, follow: bool, capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    (directory / "catalog-v001.xml").write_text(
        '<catalog xmlns="urn:oasis:names:tc:entity:xmlns:xml:catalog">'
        '<uri name="https://x.example/mod" uri="mod.ttl"/></catalog>',
        encoding="utf-8",
    )
    (directory / "mod.ttl").write_text(PREFIXES + module, encoding="utf-8")
    (directory / "root.ttl").write_text(PREFIXES + ROOT, encoding="utf-8")
    arguments = [
        "--format",
        "json",
        "--fail-on",
        "never",
        "--measurements",
        "--select",
        "OWL005,OWL006",
        "--base",
        "https://x.example/onto#",
    ]
    if follow:
        arguments += [
            "--follow-imports",
            "--import-root",
            str(directory),
            "--catalog",
            str(directory / "catalog-v001.xml"),
        ]
    assert main([str(directory / "root.ttl"), *arguments]) == 0
    return json.loads(capsys.readouterr().out)  # type: ignore[no-any-return]


def _run(directory: Path, module: str, *, follow: bool, capsys: pytest.CaptureFixture[str]) -> set[tuple[str, str]]:
    report = _report(directory, module, follow=follow, capsys=capsys)
    return {(f["rule"], f["focus"]) for f in report["findings"]}


def _unsigned(directory: Path, module: str, *, follow: bool, capsys: pytest.CaptureFixture[str]) -> tuple[int, int]:
    """The numerator and denominator of ``unsigned_properties``: the measurement METRIC008 reads (version 2)."""
    report = _report(directory, module, follow=follow, capsys=capsys)
    entry = next(m for m in report["files"][0]["measurements"] if m["id"] == "unsigned_properties")
    assert entry["definition_version"] == VERSION
    return entry["numerator"], entry["denominator"]


@pytest.mark.parametrize("module", [STATED, HINTED, EQUIVALENT])
def test_a_signature_of_an_imported_super_property_is_inherited(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], module: str
) -> None:
    assert _run(tmp_path, module, follow=True, capsys=capsys) == set()


def test_without_following_the_import_the_sub_property_is_open(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    found = _run(tmp_path, STATED, follow=False, capsys=capsys)
    assert found == {("OWL005", "https://x.example/onto#p"), ("OWL006", "https://x.example/onto#p")}


def test_an_imported_super_property_that_states_nothing_gives_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    found = _run(tmp_path, OPEN, follow=True, capsys=capsys)
    assert ("OWL005", "https://x.example/onto#p") in found
    assert ("OWL006", "https://x.example/onto#p") in found


@pytest.mark.parametrize("module", [STATED, HINTED, EQUIVALENT])
def test_the_measurement_counts_the_imported_signature_as_the_rules_do(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], module: str
) -> None:
    """METRIC008 must stay in step with OWL005 and OWL006: the same signature, followed or not."""
    assert _unsigned(tmp_path, module, follow=True, capsys=capsys)[0] == 0
    assert _unsigned(tmp_path, module, follow=False, capsys=capsys)[0] == 1  # p is open until the import is read


def test_the_measurement_leaves_open_a_property_under_an_imported_super_property_that_states_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        _unsigned(tmp_path, OPEN, follow=True, capsys=capsys)[0] == VERSION
    )  # p, and q itself once it is in the graph
