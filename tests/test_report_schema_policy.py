"""What the report compatibility policy says about the shipped schemas, checked on documents (issue #264).

``docs/report-compatibility.md`` promises that the open documents accept a key they do not know, that a frozen
sample of every document validates against the schema of that document, which parts of a finding and of a quality
comparison are typed, and that a schema file names the version it pins. ``test_report_schema.py`` and
``test_document_schemas.py`` read the schemas; these tests run the promises on real documents: every frozen sample
of every manifest, and the current outputs that reach the objects added since the samples were frozen. Each
promise is also shown to fail when the schema breaks it, so a test that passes is not one that cannot fail.
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import re
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any

import pytest
from jsonschema.exceptions import ValidationError
from jsonschema.validators import validator_for
from test_differential import _fake_robot
from test_report_compatibility import CLOSED_PLACES, ENTRIES, FOLDER_OF, MAPS, current_document

from ontolint.cli import main

ROOT = Path(__file__).parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
SCHEMAS = resources.files("ontolint") / "schemas"
SARIF_SCHEMA = Path(__file__).parent / "schemas" / "sarif-schema-2.1.0.json"  # OASIS's, vendored (test_sarif_schema)

# The schema of each kind of document the manifests hold. SARIF has the OASIS schema, not one of ontolint's.
SCHEMA_OF = {
    "lint": "lint-report.v1",
    "rules-list": "rule-listing.v1",
    "rule-explain": "rule-detail.v1",
    "quality-snapshot": "quality-snapshot.v1",
    "baseline": "baseline.v2",
    "sarif": None,
}
# The documents whose objects are open. The quality snapshot is closed where its reader is (test_document_schemas).
OPEN = ("lint-report.v1", "rule-listing.v1", "rule-detail.v1", "baseline.v2")

# Objects whose key names are not field names, so a key they do not know is not "an unknown key": maps whose keys
# are data (the hashes of a baseline, the evidence of a finding) and objects keyed by a closed enumeration (the
# severity counts, the execution statuses), where a new key is a new value of that enumeration, which is breaking.
NOT_RECORDS = MAPS | {path for place in CLOSED_PLACES.values() for path in place["keys"]}

# Current outputs that reach the objects the 0.16.0 samples do not have: the run that exits 2 carries ``exit``,
# ``catalogue`` and ``rule_counts`` and, with ``--timing``, ``timing``; measurements with modules carry
# ``measurement_partitions``; a reference to another namespace fills ``by_namespace``, empty in every sample; an
# executed SEM001 (``--owl-profile``, ROBOT faked as in test_differential) carries ``image`` (0.21.0, #373), and an
# unsupported one (no Docker on PATH) its ``unsupported_kind`` (0.21.0, #372).
FOREIGN = "foreign.ttl"
CURRENT_LINT_RUNS = [
    ["clean.ttl", "--shapes", "reports/inputs/illformed_shapes.ttl", "--timing"],
    ["populated.ttl", "--module-by", "namespace", "--measurements"],
    [FOREIGN, "--measurements"],
]
ROBOT_RUN = ["kitchen_sink.ttl", "--owl-profile", "DL"]
FOREIGN_TTL = """@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
<https://example.test/o> a owl:Ontology .
<https://example.test/o#A> a owl:Class ; rdfs:subClassOf <https://other.test/x#B> .
"""

# The schema objects no document reaches with an unknown key, each for a reason: ``execution_summary`` is keyed by
# the closed execution statuses (``NOT_RECORDS``), although its definition lists them as properties.
UNREACHED = {"lint-report.v1": {"$.$defs.executionSummary"}}

UNKNOWN = "x_unknown_key_264"


@cache
def schema(name: str) -> dict[str, Any]:
    return json.loads((SCHEMAS / f"{name}.schema.json").read_text(encoding="utf-8"))


def _valid(document: Any, against: dict[str, Any]) -> bool:
    return validator_for(against)(against).is_valid(document)


def _run(argv: list[str], monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.chdir(FIXTURES)
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        main([*argv, "--format", "json", "--fail-on", "never"])
    return json.loads(out.getvalue())


def _samples(name: str) -> list[Any]:
    """The frozen samples of the document whose schema is ``name``."""
    return [
        json.loads((FOLDER_OF[file] / file).read_text(encoding="utf-8"))
        for file, entry in sorted(ENTRIES.items())
        if SCHEMA_OF[entry["kind"]] == name
    ]


def _documents(name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """The frozen samples of a document and, for the lint report, the current outputs of ``CURRENT_LINT_RUNS``."""
    if name != "lint-report.v1":
        return _samples(name)
    foreign = tmp_path / FOREIGN
    foreign.write_text(FOREIGN_TTL, encoding="utf-8")
    runs = [[str(foreign) if arg == FOREIGN else arg for arg in argv] for argv in CURRENT_LINT_RUNS]
    current = [_run(argv, monkeypatch) for argv in runs]
    with monkeypatch.context() as robot:
        robot.setattr("ontolint.engine.shutil.which", lambda _: "docker")
        robot.setattr("subprocess.run", _fake_robot(0))
        executed = _run(ROBOT_RUN, robot)
    assert any("image" in execution for file in executed["files"] for execution in file["executions"])
    with monkeypatch.context() as no_docker:
        no_docker.setattr("ontolint.engine.shutil.which", lambda _: None)
        unsupported = _run(ROBOT_RUN, no_docker)
    assert any("unsupported_kind" in execution for file in unsupported["files"] for execution in file["executions"])
    return [*_samples(name), *current, executed, unsupported]


def _with_unknown_keys(document: Any) -> Any:
    """``document`` with one key it does not know added to every object that is a record (not in ``NOT_RECORDS``)."""

    def add(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for key, child in node.items():
                add(child, f"{path}.{'{*}' if path in MAPS else key}")
            if path not in NOT_RECORDS:
                node[UNKNOWN] = {"nested": [1, "two", None]}
        elif isinstance(node, list):
            for child in node:
                add(child, f"{path}[]")

    copied = copy.deepcopy(document)
    add(copied, "$")
    return copied


def _records(node: Any, path: str = "$") -> list[tuple[str, dict[str, Any]]]:
    """Every object definition of a schema (a subschema with ``properties``), but not the condition of an ``if``."""
    found = [(path, node)] if isinstance(node, dict) and "properties" in node and not path.endswith(".if") else []
    children = node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else ()
    for key, child in children:
        found += _records(child, f"{path}[{key}]" if isinstance(key, int) else f"{path}.{key}")
    return found


# --- every frozen sample validates --------------------------------------------------------------------------------


def test_every_kind_of_document_in_the_manifests_has_a_schema() -> None:
    assert {entry["kind"] for entry in ENTRIES.values()} == set(SCHEMA_OF)
    assert set(OPEN) == {name for name in SCHEMA_OF.values() if name is not None} - {"quality-snapshot.v1"}


@pytest.mark.parametrize("file", sorted(ENTRIES))
def test_every_frozen_sample_validates_against_the_schema_of_its_document(file: str) -> None:
    name = SCHEMA_OF[ENTRIES[file]["kind"]]
    against = json.loads(SARIF_SCHEMA.read_text(encoding="utf-8")) if name is None else schema(name)
    validator_for(against)(against).validate(json.loads((FOLDER_OF[file] / file).read_text(encoding="utf-8")))


# --- no object is closed, on documents ----------------------------------------------------------------------------


@pytest.mark.parametrize("name", OPEN)
def test_an_unknown_key_in_every_object_of_every_sample_is_accepted(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Additive evolution, on every record of every sample: a consumer's schema check survives a key added later."""
    documents = _documents(name, tmp_path, monkeypatch)
    assert documents
    for document in documents:
        extended = _with_unknown_keys(document)
        assert UNKNOWN in extended
        validator_for(schema(name))(schema(name)).validate(extended)


@pytest.mark.parametrize("name", OPEN)
def test_closing_any_object_of_the_schema_makes_the_unknown_key_check_fail(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check above reaches every object definition: one with ``additionalProperties: false`` refuses a sample."""
    extended = [_with_unknown_keys(document) for document in _documents(name, tmp_path, monkeypatch)]
    unreached = set()
    for path, _record in _records(schema(name)):
        closed = copy.deepcopy(schema(name))
        dict(_records(closed))[path]["additionalProperties"] = False
        if all(_valid(document, closed) for document in extended):
            unreached.add(path)
    assert unreached == UNREACHED.get(name, set())


def test_the_unknown_key_check_refuses_a_key_where_the_keys_are_a_closed_enumeration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Why the severity counts are left out of the check: a key there is a new severity, which the schema refuses."""
    document = _run(["kitchen_sink.ttl"], monkeypatch)
    document["summary"][UNKNOWN] = 0
    assert not _valid(document, schema("lint-report.v1"))


# --- what is typed: evidence, and the two sides of a comparison ---------------------------------------------------


def _findings(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    current = [
        _run(["clean.ttl", "--shapes", "clean_shapes.ttl"], monkeypatch),
        _run(["kitchen_sink.ttl"], monkeypatch),
    ]
    return [finding for document in [*_samples("lint-report.v1"), *current] for finding in document["findings"]]


def test_evidence_is_an_open_object_written_by_the_shacl_rule_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """The policy: ``evidence`` is not a typed contract; the schema checks only that it is an object."""
    evidence = schema("lint-report.v1")["$defs"]["finding"]["properties"]["evidence"]
    assert set(evidence) == {"type", "description"}
    assert evidence["type"] == "object"
    findings = _findings(monkeypatch)
    assert {finding["rule"] for finding in findings if "evidence" in finding} == {"SHACL001"}
    document = _run(["clean.ttl", "--shapes", "clean_shapes.ttl"], monkeypatch)
    finding = next(finding for finding in document["findings"] if "evidence" in finding)
    finding["evidence"] = {"anotherBackend": {"anything": [1, None]}}
    assert _valid(document, schema("lint-report.v1"))
    finding["evidence"] = ["not", "an", "object"]
    assert not _valid(document, schema("lint-report.v1"))


def _compared(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    current = _run(["populated.ttl", "--quality-baseline", "reports/0.16.0/quality-snapshot.json"], monkeypatch)
    documents = [*_samples("lint-report.v1"), current]
    return [
        entry
        for document in documents
        for entry in document.get("quality_comparison", {}).get("measurements", [])
        if entry["status"] == "compared"
    ]


def test_each_side_of_a_comparison_is_a_measurement_without_its_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """The policy: ``before`` and ``after`` hold the value keys of a measurement of the entry's kind."""
    lint = schema("lint-report.v1")
    side = lint["$defs"]["qualityComparison"]["properties"]["measurements"]["items"]["properties"]
    assert side["before"] == side["after"] == {"type": "object"}  # typed below, by the kind one level up
    measurement = {"$schema": lint["$schema"], "$defs": lint["$defs"], "$ref": "#/$defs/measurement"}
    entries = _compared(monkeypatch)
    assert {entry["kind"] for entry in entries} >= {"ratio", "count"}
    for entry in entries:
        identity = {key: entry[key] for key in ("id", "definition_version", "kind", "population")}
        for key in ("before", "after"):
            assert not set(entry[key]) & set(identity), entry["id"]
            validator_for(measurement)(measurement).validate({**identity, **entry[key]})
    ratio = next(entry for entry in entries if entry["kind"] == "ratio")
    broken = {**{key: ratio[key] for key in ("id", "definition_version", "kind", "population")}, "value": 1}
    assert not _valid(broken, measurement)  # a ratio side without numerator and denominator is refused


# --- a version bump is a new file ---------------------------------------------------------------------------------

FILE_NAME = re.compile(r"(?P<document>[a-z-]+)\.v(?P<version>[1-9][0-9]*)\.schema\.json")
VERSION_KEY = {"lint-report": "schema_version", "rule-listing": "schema_version", "rule-detail": "schema_version"}


def _shipped() -> dict[str, dict[str, Any]]:
    return {
        entry.name: json.loads(entry.read_text(encoding="utf-8"))
        for entry in SCHEMAS.iterdir()
        if entry.name.endswith(".schema.json")
    }


def _misnamed(files: dict[str, dict[str, Any]]) -> list[str]:
    """The schema files whose name does not say the version their ``const`` pins, or that are not named for one."""
    wrong = []
    for name, content in sorted(files.items()):
        match = FILE_NAME.fullmatch(name)
        pinned = match and content["properties"][VERSION_KEY.get(match["document"], "version")].get("const")
        if not match or pinned != int(match["version"]) or not content["$id"].endswith(f"/{name}"):
            wrong.append(name)
    return wrong


def test_every_schema_file_names_the_version_it_pins() -> None:
    files = _shipped()
    assert sorted(files) == sorted(f"{name}.schema.json" for name in SCHEMA_OF.values() if name is not None)
    assert _misnamed(files) == []


def test_a_bump_written_into_the_old_file_is_refused() -> None:
    """Editing the ``const`` of ``lint-report.v1`` to 2, instead of shipping ``lint-report.v2``, fails the check."""
    files = _shipped()
    files["lint-report.v1.schema.json"]["properties"]["schema_version"] = {"const": 2}
    assert _misnamed(files) == ["lint-report.v1.schema.json"]


@pytest.mark.parametrize(
    "file", ["lint-default.json", "rules-list.json", "rule-explain.json", "baseline.json", "quality-snapshot.json"]
)
def test_the_version_the_code_writes_has_a_schema_file_of_that_name(
    file: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A bump of the version the code writes fails here until ``<document>.v<N>.schema.json`` ships."""
    entry = ENTRIES[file]
    base = str(SCHEMA_OF[entry["kind"]]).rsplit(".v", 1)[0]
    document = current_document(entry, tmp_path, monkeypatch)
    version = document[VERSION_KEY.get(base, "version")]
    name = f"{base}.v{version}"
    assert f"{name}.schema.json" in _shipped(), f"the code writes {base} version {version}, and no {name} is shipped"
    assert _valid(document, schema(name))


# --- the README recipe --------------------------------------------------------------------------------------------


def _recipe() -> str:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    section = readme.split("\n## Validate a JSON report\n", 1)[1].split("\n## ", 1)[0]
    return section.split("\n```python\n", 1)[1].split("\n```", 1)[0]


def test_the_readme_recipe_validates_a_report_and_finds_the_schema_by_its_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recipe = _recipe()
    assert "importlib.resources" in recipe
    report = _run(["kitchen_sink.ttl"], monkeypatch)
    monkeypatch.chdir(tmp_path)

    def run_with(document: Any) -> None:
        (tmp_path / "report.json").write_text(json.dumps(document), encoding="utf-8")
        exec(compile(recipe, "README.md recipe", "exec"), {})  # noqa: S102 -- the README's own snippet

    run_with(report)
    with pytest.raises(ValidationError):
        run_with({**report, "findings": {}})
    with pytest.raises(FileNotFoundError):  # a later version has its own file name, so this release has no schema
        run_with({**report, "schema_version": 2})
