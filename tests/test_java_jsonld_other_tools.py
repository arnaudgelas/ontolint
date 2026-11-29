"""Source regions for JSON-LD written by the OWL API and by RDF4J (issue #67).

``tests/fixtures/java_jsonld/`` holds what Jena's ``riot`` writes (``test_source_locations.py``).  The OWL API (as
Protégé writes JSON-LD) and RDF4J's Rio writer print JSON their own way: both write the *expanded* form, a top-level
array of nodes with no ``@context`` and no ``@graph``, laid out by Jackson's default pretty printer.  The files are real
output of those tools (``export/`` holds the Maven projects that wrote them), kept byte for byte.
"""

# ruff: noqa: PLR2004

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from rdflib import Graph, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import OWL, RDF, SKOS

from ontolint.cli import main
from ontolint.loader import load_document
from ontolint.paths import resolve_inputs
from ontolint.policy import Policy

FIXTURES = Path(__file__).parent / "fixtures" / "java_jsonld"
TOOLS = ("owlapi", "rdf4j")
EXPORTS = {tool: f"pets.{tool}.jsonld" for tool in TOOLS}
# The committed bytes: neither writer is deterministic (blank-node labels differ on every run).
DIGESTS = {
    "pets.owlapi.jsonld": "001de77640e28b1c0768a7c85fdd9eb1b1ce762f6a3031174d824f39dd221aea",
    "pets.rdf4j.jsonld": "ec4ae88441d9f0f91342d1ddda83724828e02928a41b0e66090650c691736281",
}
SEPARATOR = '"@id" : '  # Jackson's DefaultPrettyPrinter puts a space before the colon


def _text(fixture: str) -> str:
    return (FIXTURES / fixture).read_text(encoding="utf-8")


def _graph(tmp_path: Path, fixture: str) -> Graph:
    (tmp_path / "a.jsonld").write_text(_text(fixture), encoding="utf-8")
    return load_document(resolve_inputs(["a.jsonld"], tmp_path)[0], Policy(), tmp_path).graph


@pytest.mark.parametrize("fixture", DIGESTS)
def test_a_fixture_is_the_committed_export(fixture: str) -> None:
    """Worth keeping only as written: a reformatted copy no longer tests the tool's layout."""
    assert hashlib.sha256((FIXTURES / fixture).read_bytes()).hexdigest() == DIGESTS[fixture]


@pytest.mark.parametrize("fixture", DIGESTS)
def test_a_fixture_has_the_layout_of_jacksons_default_pretty_printer_on_the_expanded_form(fixture: str) -> None:
    text = _text(fixture)
    data = json.loads(text)

    assert isinstance(data, list), "the expanded form is a top-level array, with no @graph and no @context"
    assert all(isinstance(node, dict) and "@id" in node for node in data)
    assert SEPARATOR in text and '"@id": ' not in text
    assert "[ {" in text and any(line.strip() == "}, {" for line in text.splitlines())
    assert "\t" not in text
    indents = {len(line) - len(line.lstrip(" ")) for line in text.splitlines()}
    assert {indent % 2 for indent in indents} == {0} and 2 in indents
    ids = [node["@id"] for node in data]
    assert len(ids) == len(set(ids)), "each node is written once"


def test_the_rdf4j_export_is_the_graph_of_the_turtle_it_was_made_from(tmp_path: Path) -> None:
    exported = _graph(tmp_path, EXPORTS["rdf4j"])

    assert isomorphic(exported, Graph().parse(FIXTURES / "pets.ttl", format="turtle"))


def test_the_owlapi_export_is_that_graph_plus_the_declaration_the_owl_api_adds(tmp_path: Path) -> None:
    """The OWL API declares every entity it sees used: ``skos:definition`` becomes an annotation property."""
    exported = _graph(tmp_path, EXPORTS["owlapi"])
    original = Graph().parse(FIXTURES / "pets.ttl", format="turtle")
    declaration = (SKOS.definition, RDF.type, OWL.AnnotationProperty)

    assert declaration in exported and declaration not in original
    assert len(exported) == len(original) + 1
    exported.remove(declaration)
    assert isomorphic(exported, original)


@pytest.mark.parametrize("fixture", DIGESTS)
def test_every_iri_subject_is_located_at_its_id(tmp_path: Path, fixture: str) -> None:
    text = _text(fixture)
    (tmp_path / "a.jsonld").write_text(text, encoding="utf-8")
    document = load_document(resolve_inputs(["a.jsonld"], tmp_path)[0], Policy(), tmp_path)
    index = document.source_index

    assert index.problem is None
    assert {s for s in document.graph.subjects() if isinstance(s, URIRef)} <= set(index.locations)
    lines = text.split("\n")
    for node, location in index.locations.items():
        assert location.column is not None
        at = sum(len(line) + 1 for line in lines[: location.line - 1]) + location.column - 1
        assert text[:at].endswith(SEPARATOR), (node, location)
        assert json.JSONDecoder().raw_decode(text, at)[0] == str(node), (node, location)


def _regions(path: Path, capsys: pytest.CaptureFixture[str]) -> list[tuple[str, str, object]]:
    main([str(path), "--format", "sarif", "--fail-on", "never"])
    results = json.loads(capsys.readouterr().out)["runs"][0]["results"]
    return [(r["ruleId"], r["message"]["text"], r["locations"][0]["physicalLocation"].get("region")) for r in results]


@pytest.mark.parametrize("fixture", DIGESTS)
def test_a_finding_has_a_region_that_spells_its_focus(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, fixture: str
) -> None:
    monkeypatch.chdir(FIXTURES.parent.parent.parent)
    path = FIXTURES / fixture
    regions = _regions(path, capsys)
    turtle = _regions(FIXTURES / "pets.ttl", capsys)

    assert regions
    lines = path.read_text(encoding="utf-8").split("\n")
    for _, message, region in regions:
        assert isinstance(region, dict), message
        focus = message.split("Focus: ", 1)[1].split(". Suggestion: ", 1)[0]
        spelled, end = json.JSONDecoder().raw_decode(lines[region["startLine"] - 1], region["startColumn"] - 1)
        assert spelled == focus, (message, region)
        assert region["endLine"] == region["startLine"] and region["endColumn"] == end + 1, (message, region)
    # The findings are those of the Turtle (the OWL API's one added declaration is about a vocabulary term the
    # run does not own, so it adds none).
    assert sorted(found[:2] for found in regions) == sorted(found[:2] for found in turtle)


# --- the opt-in check: what the tools write today (needs Docker and the network, once, for Maven) --------------------

REGENERATE = "ONTOLINT_JAVA_JSONLD_DOCKER"
MAVEN_IMAGE = "maven@sha256:1a352420f7aba21f5ad08df31bab55f74c013fb491f1ae8ab1dd7ff9ed698584"  # Temurin 17.0.20.1


def _run(command: list[str]) -> str:
    done = subprocess.run(command, capture_output=True, text=True, check=False, timeout=900)  # noqa: S603
    assert done.returncode == 0, done.stderr[-2000:]
    return done.stdout


@pytest.mark.skipif(
    REGENERATE not in os.environ or shutil.which("docker") is None,
    reason=f"set {REGENERATE}=1 with Docker to rebuild the exporters and compare their output",
)
@pytest.mark.parametrize("tool", TOOLS)
def test_a_fixture_is_what_the_tool_writes_today(tool: str, tmp_path: Path) -> None:
    """Resolve the Maven project, check the jars against ``jars.sha256``, export ``pets.ttl`` and compare as graphs."""
    work = tmp_path / tool
    shutil.copytree(FIXTURES / "export" / tool, work)
    shutil.copy(FIXTURES / "pets.ttl", tmp_path / "pets.ttl")
    mount = ["docker", "run", "--rm", "-v", f"{tmp_path}:/w", "-w", f"/w/{tool}"]
    resolve = ["mvn", "-q", "-B", "dependency:copy-dependencies", f"-DoutputDirectory=/w/{tool}/lib"]
    _run([*mount, MAVEN_IMAGE, *resolve])
    listing = "".join(
        f"{hashlib.sha256(jar.read_bytes()).hexdigest()}  {jar.name}\n" for jar in sorted((work / "lib").glob("*.jar"))
    )
    assert listing == (FIXTURES / "export" / tool / "jars.sha256").read_text(encoding="utf-8")
    export = ["java", "-cp", "lib/*", "Export.java", "/w/pets.ttl", "/w/out.jsonld"]
    _run([*mount, "--network", "none", MAVEN_IMAGE, *export])
    fresh = tmp_path / "out.jsonld"
    committed = _graph(tmp_path, EXPORTS[tool])
    (tmp_path / "a.jsonld").write_text(fresh.read_text(encoding="utf-8"), encoding="utf-8")
    regenerated = load_document(resolve_inputs(["a.jsonld"], tmp_path)[0], Policy(), tmp_path).graph
    assert isomorphic(regenerated, committed)
