"""The ROBOT behaviour ADR 0001 observes, committed as fixtures with what ROBOT 1.9.11 printed for each (#177).

``tests/fixtures/robot/expected.json`` was recorded by ``scripts/robot_fixtures.py record`` with the ROBOT image.  The
first tests read it and state, in code, each row of the ADR's tables that these fixtures can show: no container is
needed.  The last test runs the real image and compares, and runs only when ``ONTOLINT_ROBOT_IMAGE`` names one (the
Validation workflow sets it), so a ROBOT release that rewords a message fails there first.

The roots that declare an import are also run on the copy Option F of the ADR's section 6 reasons over (#371): the
offline tests make that copy again from the committed original and check it is the one the image was given.

Nothing here is an adapter or defines a verdict: ADR 0001 is Accepted (#176), but the SEM002 and SEM003 adapter that
applies its outcome table does not exist yet.
"""

# ruff: noqa: PLR2004

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import stat
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("robot_fixtures", ROOT / "scripts" / "robot_fixtures.py")
assert spec is not None
assert spec.loader is not None
fixtures = importlib.util.module_from_spec(spec)
sys.modules["robot_fixtures"] = fixtures
spec.loader.exec_module(fixtures)

EXPECTED: dict[str, Any] = json.loads(fixtures.EXPECTED.read_text(encoding="utf-8"))
RECORDED: dict[str, Any] = EXPECTED["cases"]
MATERIALISED: dict[str, Any] = EXPECTED["materialised"]
LABELS = [label for label, _command in fixtures.COMMANDS]
HERMIT, ELK = "reason-HermiT", "reason-ELK"
ADVERSE = "ERROR org.obolibrary.robot.ReasonerHelper - "
INCONSISTENT = ADVERSE + "The ontology is inconsistent. TIP: use a tool like Protege to find explanations"


def case(name: str) -> dict[str, Any]:
    return RECORDED[name]


def test_every_fixture_file_is_a_case_or_an_import_of_one() -> None:
    files = {path.name for path in fixtures.FIXTURES.iterdir() if path.name != "expected.json"}
    assert set(fixtures.CASES) <= files
    assert files - set(fixtures.CASES) == {
        "catalog-v001.xml",
        "import-inconsistent-part.ttl",
        "import-el-outside-part.ttl",
    }
    assert set(RECORDED) == set(fixtures.CASES)
    assert all(set(RECORDED[name]) == set(LABELS) for name in RECORDED)
    assert set(MATERIALISED) == set(fixtures.MATERIALISED) <= set(fixtures.CASES)
    assert all(set(MATERIALISED[name]["commands"]) == set(LABELS) for name in MATERIALISED)


def test_a_consistent_file_inside_both_profiles_is_silent_and_writes_the_reasoned_ontology() -> None:
    result = case("consistent-dl.ttl")
    for label in ("profile-DL", "profile-EL"):
        assert result[label]["accepted"] is True
        assert result[label]["violation_kinds"] == {}
    for label in (HERMIT, ELK):
        assert result[label] == {"exit": 0, "log": [], "wrote_output": True}


def test_an_unsatisfiable_class_is_a_message_on_exit_1_and_writes_nothing() -> None:
    expected = [
        ADVERSE + "There are 1 unsatisfiable classes in the ontology.",
        ADVERSE + "    unsatisfiable: https://e.test/robot#U",
    ]
    for label in (HERMIT, ELK):
        assert case("unsatisfiable.ttl")[label] == {"exit": 1, "log": expected, "wrote_output": False}
    assert case("unsatisfiable.ttl")["profile-DL"]["accepted"] is True


def test_an_inconsistent_ontology_is_one_message_on_exit_1_and_writes_nothing() -> None:
    for label in (HERMIT, ELK):
        assert case("inconsistent.ttl")[label] == {"exit": 1, "log": [INCONSISTENT], "wrote_output": False}


def test_owl_full_input_is_silent_success_for_both_reasoners_and_rejected_by_the_profile_run() -> None:
    result = case("owl-full.ttl")
    for label in (HERMIT, ELK):
        assert result[label] == {"exit": 0, "log": [], "wrote_output": True}  # indistinguishable from a clean file
    assert result["profile-DL"]["accepted"] is False
    assert result["profile-DL"]["exit"] == 1
    assert result["profile-DL"]["violation_kinds"] != {}


def test_input_outside_el_is_silent_for_elk_and_rejected_by_the_el_profile_run() -> None:
    result = case("el-outside.ttl")
    assert result[ELK] == {"exit": 0, "log": [], "wrote_output": True}  # ELK says nothing about what it ignored
    assert result["profile-EL"]["accepted"] is False
    assert result["profile-EL"]["violation_kinds"] == {"Class expressions not allowed in profile": 2}
    assert result["profile-DL"]["accepted"] is True


def test_every_profile_report_names_the_profile_it_was_run_for() -> None:
    """ADR 0001 section 4, point 2 (#370): an accepting report is checked for the requested profile from its own header.

    That is only possible because ROBOT names the profile in the report.  Here, for every case and every materialised
    copy (#371): a run that accepted starts with its own profile's header, and every report header names the profile of
    the command, never the other.
    """
    headers = {"profile-DL": "OWL 2 DL Profile Report: ", "profile-EL": "OWL 2 EL Profile Report: "}
    runs = list(RECORDED.items())
    runs += [(f"{name} materialised", entry["commands"]) for name, entry in MATERIALISED.items()]
    accepted = 0
    for name, commands in runs:
        for label, header in headers.items():
            first = commands[label]["first_line"]
            other = next(text for key, text in headers.items() if key != label)
            assert not first.startswith(other), (name, label)
            if commands[label]["accepted"]:
                accepted += 1
                assert first == header + "[Ontology and imports closure in profile]", (name, label)
            elif "Profile Report" in first:
                assert first.startswith(header + "Ontology and imports closure NOT in profile."), (name, label)
    # DL accepts 7 cases, EL the same but el-outside and import-el-outside-root; the other 5 load-fail or are OWL Full.
    # Both profiles accept each of the 4 materialised copies.
    assert accepted == 7 + 5 + 4 * 2


@pytest.mark.parametrize("name", ["malformed.ttl", "truncated.ttl"])
def test_input_ROBOT_cannot_read_ends_on_exit_1_with_no_verdict_and_no_output(name: str) -> None:
    for label in LABELS:
        assert case(name)[label]["exit"] == 1
    for label in ("profile-DL", "profile-EL"):
        assert case(name)[label]["accepted"] is False
        assert case(name)[label]["violation_kinds"] == {}
    for label in (HERMIT, ELK):
        assert case(name)[label]["wrote_output"] is False
        assert not any(line.startswith(ADVERSE) for line in case(name)[label]["log"])


@pytest.mark.parametrize(
    ("name", "iri"),
    [
        ("import-unresolvable.ttl", "file:/w/absent.ttl"),
        ("import-remote.ttl", "http://purl.obolibrary.org/obo/bfo.owl"),
    ],
)
def test_a_declared_import_ROBOT_cannot_load_fails_every_command(name: str, iri: str) -> None:
    # an absent file on the read-only mount, and a remote IRI the container cannot reach with --network none
    for label in LABELS:
        record = case(name)[label]
        assert record["exit"] == 1
        first = record["first_line"] if label.startswith("profile") else record["log"][0]
        assert first.startswith(
            f"org.semanticweb.owlapi.model.UnloadableImportException: Could not load imported ontology: <{iri}>"
        )
    for label in (HERMIT, ELK):
        assert case(name)[label]["wrote_output"] is False


def test_a_loaded_import_decides_the_verdict_and_the_same_root_without_it_passes_for_the_file_alone() -> None:
    for label in (HERMIT, ELK):
        assert case("import-inconsistent-root.ttl")[label] == {"exit": 1, "log": [INCONSISTENT], "wrote_output": False}
        assert case("import-inconsistent-root-without-import.ttl")[label] == {
            "exit": 0,
            "log": [],
            "wrote_output": True,
        }
    assert case("import-inconsistent-root.ttl")["profile-DL"]["accepted"] is True  # profile and reasoner see one graph


def test_the_profile_run_loads_the_import_the_reasoner_run_loads() -> None:
    # the import is outside EL: the EL profile run on the root names it, ELK on the same root says nothing (#371)
    result = case("import-el-outside-root.ttl")
    assert result["profile-EL"]["accepted"] is False
    assert result["profile-EL"]["violation_kinds"] == {"Class expressions not allowed in profile": 1}
    assert result[ELK] == {"exit": 0, "log": [], "wrote_output": True}
    assert MATERIALISED["import-el-outside-root.ttl"]["commands"]["profile-EL"]["accepted"] is True


@pytest.mark.parametrize("name", fixtures.MATERIALISED)
def test_the_materialised_copy_is_made_from_the_committed_original_without_its_imports(
    name: str, tmp_path: Path
) -> None:
    from rdflib import Graph, URIRef  # noqa: PLC0415

    imports = URIRef(fixtures.OWL_IMPORTS)
    original = fixtures.FIXTURES / name
    copy = tmp_path / "copy.nt"
    made = fixtures.materialise(original, copy)
    recorded = {key: value for key, value in MATERIALISED[name].items() if key != "commands"}
    assert made == recorded  # the step recorded with the image is the one run here, on the committed file
    assert made["input_sha256"] == hashlib.sha256(original.read_bytes()).hexdigest()
    assert made["copy_sha256"] == hashlib.sha256(copy.read_bytes()).hexdigest()
    given, written = Graph().parse(original, format="turtle"), Graph().parse(copy, format="nt")
    assert sorted(str(iri) for iri in given.objects(None, imports)) == made["dropped_imports"] != []
    assert not list(written.triples((None, imports, None)))
    given.remove((None, imports, None))
    assert set(given) == set(written)  # only the declarations are dropped


def test_a_root_with_a_blank_node_is_refused_because_its_copy_would_not_repeat(tmp_path: Path) -> None:
    source = tmp_path / "root.ttl"
    source.write_text("<urn:a> <urn:p> [ <urn:q> <urn:b> ] .\n", encoding="utf-8")
    with pytest.raises(ValueError, match="blank node"):
        fixtures.materialise(source, tmp_path / "copy.nt")
    assert not (tmp_path / "copy.nt").exists()


def _fake_runs(monkeypatch: pytest.MonkeyPatch, change: bool) -> list[tuple[list[str], str, list[str]]]:
    """Replace the container run: record what each run was given, and, if asked, change the copy during the runs."""
    seen: list[tuple[list[str], str, list[str]]] = []

    def run_once(directory: Path, source: str, command: list[str]) -> dict[str, Any]:
        seen.append((sorted(path.name for path in directory.iterdir()), source, command))
        if change and len(seen) == 2:
            (directory / source).write_bytes(b"<urn:x> <urn:y> <urn:z> .\n")
        return {"exit": 0, "log": []}

    monkeypatch.setattr(fixtures.measure, "run_once", run_once)
    monkeypatch.setattr(fixtures.measure, "IMAGE", fixtures.measure.IMAGE)
    return seen


def test_every_command_runs_on_the_copy_alone_in_its_own_directory(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _fake_runs(monkeypatch, change=False)
    entry = fixtures.observe_materialised("an-image", "import-inconsistent-root.ttl")
    copy = "import-inconsistent-root.materialised.nt"
    assert seen == [([copy], copy, command) for _label, command in fixtures.COMMANDS]
    assert set(entry["commands"]) == set(LABELS)
    assert {key: value for key, value in entry.items() if key != "commands"} == {
        key: value for key, value in MATERIALISED["import-inconsistent-root.ttl"].items() if key != "commands"
    }


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")
def test_the_materialised_copy_is_readable_by_a_user_other_than_the_owner(monkeypatch: pytest.MonkeyPatch) -> None:
    """The image's ``nonroot`` user does not own the mount, and a Linux daemon enforces the bits (#356).

    A temporary directory is 0700, so every run on the copy failed there with ``Permission denied``, while Docker
    Desktop, which does not enforce them on a host mount, passed.  This checks the bits only; that the image reads the
    copy is checked by the test that runs it, on a Linux daemon.
    """
    modes: list[tuple[int, int]] = []

    def run_once(directory: Path, source: str, _command: list[str]) -> dict[str, Any]:
        modes.append((directory.stat().st_mode, (directory / source).stat().st_mode))
        return {"exit": 0, "log": []}

    monkeypatch.setattr(fixtures.measure, "run_once", run_once)
    # observe_materialised assigns measure.IMAGE; registering it here puts the value back after the test
    monkeypatch.setattr(fixtures.measure, "IMAGE", fixtures.measure.IMAGE)
    previous = os.umask(0o077)  # the strictest a developer's shell is likely to have
    try:
        fixtures.observe_materialised("an-image", "import-remote.ttl")
    finally:
        os.umask(previous)

    assert len(modes) == len(fixtures.COMMANDS)
    for directory_mode, file_mode in modes:
        # exactly these: others may enter and read, and nobody but the owner may write
        assert stat.S_IMODE(directory_mode) == 0o755
        assert stat.S_IMODE(file_mode) == 0o644


def test_a_copy_changed_between_the_runs_is_not_recorded(monkeypatch: pytest.MonkeyPatch) -> None:
    # ADR 0001 section 4, point 3: the bytes every run read are the ones hashed when the copy was written
    _fake_runs(monkeypatch, change=True)
    with pytest.raises(RuntimeError, match="changed during the runs"):
        fixtures.observe_materialised("an-image", "import-remote.ttl")


@pytest.mark.parametrize("name", fixtures.MATERIALISED)
def test_every_command_on_the_materialised_copy_passes_for_the_file_alone(name: str) -> None:
    commands = MATERIALISED[name]["commands"]
    for label in ("profile-DL", "profile-EL"):
        assert commands[label]["accepted"] is True
    for label in (HERMIT, ELK):
        assert commands[label] == {"exit": 0, "log": [], "wrote_output": True}


def test_the_same_original_file_is_inconsistent_with_its_import_and_passes_as_a_single_file() -> None:
    name = "import-inconsistent-root.ttl"
    for label in (HERMIT, ELK):
        assert case(name)[label]["log"] == [INCONSISTENT]  # Option C: the closure the catalogue resolves
        assert MATERIALISED[name]["commands"][label]["exit"] == 0  # Option F: the copy without the declaration
    assert MATERIALISED[name]["dropped_imports"] == ["https://e.test/robot/part"]


def test_a_profile_report_is_reduced_to_what_is_stable() -> None:
    lines = [
        "OWL 2 DL Profile Report: Ontology and imports closure NOT in profile. The following violations are present:",
        "Use of undeclared class: <urn:b> in x [_:genid1]",
        "\tat org.example.Frame(File.java:1)",
        "Use of undeclared class: <urn:a> in y [_:genid2]",
    ]
    command = fixtures.COMMANDS[0][1]
    forward = fixtures.reduce(command, {"exit": 1, "log": lines})
    backward = fixtures.reduce(command, {"exit": 1, "log": [lines[0], *reversed(lines[1:])]})
    assert (
        forward
        == backward
        == {
            "exit": 1,
            "accepted": False,
            "violation_kinds": {"Use of undeclared class": 2},
            "first_line": lines[0],
        }
    )


def test_a_difference_names_the_case_and_the_command() -> None:
    changed = json.loads(json.dumps({"cases": RECORDED}))
    changed["cases"]["inconsistent.ttl"][HERMIT]["log"] = ["ERROR something else"]
    extra = changed["cases"]["inconsistent.ttl"]
    changed["cases"]["a-new-case.ttl"] = extra
    found = fixtures.differences({"cases": RECORDED}, changed)
    assert len(found) == 2
    assert found[0].startswith("inconsistent.ttl reason-HermiT: expected ")
    assert found[1] == "a-new-case.ttl: observed but not recorded"
    assert fixtures.differences({"cases": RECORDED}, {"cases": RECORDED}) == []


def test_a_difference_in_a_materialised_run_names_the_step_or_the_command() -> None:
    changed = json.loads(json.dumps(EXPECTED))
    changed["materialised"]["import-remote.ttl"]["commands"][ELK]["exit"] = 1
    changed["materialised"]["import-remote.ttl"]["copy_sha256"] = "0" * 64
    changed["materialised"]["a-new-root.ttl"] = changed["materialised"]["import-remote.ttl"]
    found = fixtures.differences(EXPECTED, changed)
    assert len(found) == 3
    assert found[0].startswith("import-remote.ttl materialised: expected ")
    assert found[1].startswith("import-remote.ttl materialised reason-ELK: expected ")
    assert found[2] == "a-new-root.ttl: observed but not recorded (materialised)"
    assert fixtures.differences(EXPECTED, EXPECTED) == []


IMAGE = os.environ.get("ONTOLINT_ROBOT_IMAGE")


@pytest.mark.skipif(not IMAGE or shutil.which("docker") is None, reason="set ONTOLINT_ROBOT_IMAGE to a ROBOT image")
def test_the_robot_image_says_what_the_fixtures_recorded() -> None:
    assert IMAGE is not None
    found = fixtures.differences(EXPECTED, fixtures.observe_all(IMAGE))
    assert found == []
