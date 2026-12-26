"""The report compatibility policy (``docs/report-compatibility.md``, issue #170) against the frozen 0.16.0 samples.

``tests/fixtures/reports/0.16.0/`` holds real outputs of the ``v0.16.0`` tag, one per report shape, and a manifest
of the command behind each. The tests run the same commands with the current code and compare key paths and JSON
types: a key of a sample that is gone or has another type is a breaking change, and a key the current output adds
must be named in the ledger of the policy page. Keys that hold data (the severity names under ``summary``, the
hashes of a baseline) are compared as ``{*}``.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import subprocess
from pathlib import Path
from typing import Any

import doc_links
import pytest

from ontolint.cli import main
from ontolint.models import UnsupportedKind

ROOT = Path(__file__).parent.parent
FIXTURES = ROOT / "tests" / "fixtures"
REPORTS = FIXTURES / "reports"
SAMPLES = REPORTS / "0.16.0"
POLICY = ROOT / "docs" / "report-compatibility.md"
# A shape the 0.16.0 tag could not write gets a sample from the tag that first could (never from newer code): the
# 0.19.0 set holds the SARIF fingerprints, which carry ``primaryLocationLineHash`` only since #289.
SAMPLE_SETS = {"0.16.0": SAMPLES, "0.19.0": REPORTS / "0.19.0"}
MANIFESTS = {
    version: json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    for version, folder in SAMPLE_SETS.items()
}
FOLDER_OF = {
    entry["file"]: SAMPLE_SETS[version] for version, manifest in MANIFESTS.items() for entry in manifest["samples"]
}
ENTRIES = {entry["file"]: entry for manifest in MANIFESTS.values() for entry in manifest["samples"]}

# Objects whose keys are data, not names: compared as ``{*}``.
MAPS = frozenset(
    {
        "$.summary",
        "$.files[].summary",
        "$.files[].module_summary",
        "$.findings[].evidence",
        "$.identities",
        "$.identities.{*}",
        "$.timing.units_ms",
        "$.timing.rules_ms",
        "$.runs[].invocations[].properties.ontolintTiming.units_ms",
        "$.runs[].invocations[].properties.ontolintTiming.rules_ms",
    }
)

# Keys that only an option adds, which no sample command passes: (sample to compare with, extra arguments, exit status,
# whether Docker is on PATH). The ill-formed shapes make a SARIF run exit 2, which is the only way to see
# ``ontolintExit`` (#175). ``--owl-profile`` runs SEM001 on a fake Docker (see :func:`current_document`): its execution
# names the image (#373); without Docker it is ``unsupported`` and says of which kind (#372).
SHAPES_FAIL = ("--shapes", "reports/inputs/illformed_shapes.ttl")
type OptionRun = tuple[str, tuple[str, ...], int, bool]
OPTION_RUNS: list[OptionRun] = [
    ("lint-clean.json", ("--timing",), 0, True),
    ("sarif-default.sarif", ("--timing",), 0, True),
    ("sarif-shapes.sarif", SHAPES_FAIL, 2, True),
    ("lint-clean.json", ("--owl-profile", "DL"), 0, True),
    ("lint-clean.json", ("--owl-profile", "DL"), 2, False),
    ("sarif-default.sarif", ("--owl-profile", "DL"), 2, False),
]


def option_entry(name: str, extra: tuple[str, ...], code: int, docker: bool = True) -> dict[str, Any]:
    """The sample command of ``name`` with ``extra`` arguments, its exit status, and whether Docker is on PATH."""
    return {**ENTRIES[name], "args": [*ENTRIES[name]["args"], *extra], "exit": code, "docker": docker}


type Shape = set[tuple[str, str]]


def shape_of(document: Any) -> Shape:
    """Every (key path, JSON type) of ``document``; arrays are ``[]`` and a map's keys are ``{*}``."""
    found: Shape = set()

    def walk(value: Any, path: str) -> None:
        if isinstance(value, dict):
            found.add((path, "object"))
            for key, child in value.items():
                walk(child, f"{path}.{'{*}' if path in MAPS else key}")
        elif isinstance(value, list):
            found.add((path, "array"))
            for child in value:
                walk(child, f"{path}[]")
        else:
            found.add((path, "null" if value is None else type(value).__name__))

    walk(document, "$")
    return found


def current_document(entry: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """What the current code writes for the command of a sample.

    With ``--owl-profile``, Docker is a fake whose ROBOT accepts the file and whose image says nothing of itself, or is
    absent from PATH when the entry says so, so the report does not depend on the machine running the test.
    """
    monkeypatch.chdir(FIXTURES)
    if "--owl-profile" in entry["args"] and not entry.get("docker", True):
        monkeypatch.setattr("ontolint.engine.shutil.which", lambda _name: None)
    elif "--owl-profile" in entry["args"]:
        monkeypatch.setattr("ontolint.engine.shutil.which", lambda _name: "docker")
        monkeypatch.setattr(
            "ontolint.adapters.robot.subprocess.run",
            lambda command, **_kwargs: subprocess.CompletedProcess(command, 0, "", ""),
        )
    if entry["kind"] in {"quality-snapshot", "baseline"}:
        out = tmp_path / entry["file"]
        main([str(out) if arg == "{out}" else arg for arg in entry["args"]])
        return json.loads(out.read_text(encoding="utf-8"))
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(io.StringIO()):
        code = main(entry["args"])
    assert code == entry["exit"], entry["file"]
    return json.loads(buffer.getvalue())


def ledger() -> set[tuple[str, str]]:
    """The (document kind, key path) rows of the ledger of the policy page."""
    section = POLICY.read_text(encoding="utf-8").split("### Ledger", 1)[1]
    rows = re.findall(r"^\| `?([\w-]+)`? \| `([^`]+)` \| [^|]+\|$", section, re.MULTILINE)
    return {(kind, path) for kind, path in rows}


# --- the policy page and the samples ------------------------------------------------------------------------------


def test_the_policy_page_exists_and_the_readme_links_it() -> None:
    assert POLICY.is_file()
    assert "docs/report-compatibility.md" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_the_pull_request_template_links_the_deprecation_rule_by_a_heading_of_the_policy() -> None:
    # The link sits in an HTML comment, which the link check of the docs neither reads nor covers.
    page = "https://github.com/arnaudgelas/ontolint/blob/main/docs/report-compatibility.md#"
    template = (ROOT / ".github" / "pull_request_template.md").read_text(encoding="utf-8")
    linked = re.findall(re.escape(page) + r"([\w-]+)", template)

    assert linked == ["the-python-api-and-the-command-line-options-issue-498"]
    assert set(linked) <= doc_links.anchors(POLICY.read_text(encoding="utf-8"))


def test_the_policy_names_every_document_kind_of_the_samples_and_the_version_keys() -> None:
    page = POLICY.read_text(encoding="utf-8")
    for kind in {entry["kind"] for entry in ENTRIES.values()}:
        assert f"(`{kind}`)" in page or f"`{kind}`" in page, kind
    for key in ("schema_version", "`version`", "ontolintIdentity/v2"):
        assert key in page


@pytest.mark.parametrize("version", sorted(SAMPLE_SETS))
def test_the_manifest_lists_every_sample_and_every_sample_is_a_document(version: str) -> None:
    folder, manifest = SAMPLE_SETS[version], MANIFESTS[version]
    files = {path.name for path in folder.iterdir() if path.name != "manifest.json"}
    assert files == {entry["file"] for entry in manifest["samples"]}
    assert manifest["tool"] == f"ontolint {version}"
    assert manifest["generated_from"] == f"git tag v{version}"
    for name in files:
        document = json.loads((folder / name).read_text(encoding="utf-8"))
        assert isinstance(document, dict), name


def test_no_two_sample_sets_hold_a_file_of_the_same_name() -> None:
    names = [entry["file"] for manifest in MANIFESTS.values() for entry in manifest["samples"]]
    assert len(names) == len(set(names))


@pytest.mark.parametrize(
    ("version", "name"), [("0.16.0", "sarif-default.sarif"), ("0.19.0", "sarif-fingerprints.sarif")]
)
def test_the_samples_were_written_by_the_tool_of_their_set(version: str, name: str) -> None:
    sarif = json.loads((SAMPLE_SETS[version] / name).read_text(encoding="utf-8"))
    assert sarif["runs"][0]["tool"]["driver"]["version"] == version


def test_the_0_16_0_snapshot_is_version_1() -> None:
    assert json.loads((SAMPLES / "quality-snapshot.json").read_text(encoding="utf-8"))["version"] == 1


def test_the_fingerprint_sample_carries_every_fingerprint_key() -> None:
    sarif = json.loads((SAMPLE_SETS["0.19.0"] / "sarif-fingerprints.sarif").read_text(encoding="utf-8"))
    keys = [set(result["partialFingerprints"]) for result in sarif["runs"][0]["results"]]
    assert keys, "a sample without a result protects nothing"
    # Two results share an identity, so each of them carries the three keys the policy promises.
    assert keys == [{"primaryLocationLineHash", "ontolintIdentity/v2", "ontolintFingerprint/v1"}] * len(keys)


def test_the_opt_in_and_the_proposed_rule_samples_hold_the_keys_only_they_have() -> None:
    opt_in = json.loads((SAMPLES / "rule-explain-opt-in.json").read_text(encoding="utf-8"))["rule"]
    proposed = json.loads((SAMPLES / "rule-explain-proposed.json").read_text(encoding="utf-8"))["rule"]
    plain = json.loads((SAMPLES / "rule-explain.json").read_text(encoding="utf-8"))["rule"]
    assert opt_in["opt_in"] is True
    assert "opt_in" not in plain
    assert proposed["status"] == "proposed"
    assert proposed["severity"] is None  # the proposed row's own shape: the keys stay, their values are null


# --- additive evolution -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(ENTRIES))
def test_no_key_of_a_0_16_0_report_is_removed_or_retyped(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = shape_of(json.loads((FOLDER_OF[name] / name).read_text(encoding="utf-8")))
    new = shape_of(current_document(ENTRIES[name], tmp_path, monkeypatch))
    assert not old - new, (
        f"{name}: removed or retyped (a breaking change, docs/report-compatibility.md): {sorted(old - new)}"
    )


def unnamed_additions(name: str, document: Any) -> list[str]:
    """The key paths ``document`` has and the 0.16.0 sample ``name`` has not, that the ledger does not name."""
    kind = ENTRIES[name]["kind"]
    old = shape_of(json.loads((FOLDER_OF[name] / name).read_text(encoding="utf-8")))
    return sorted(path for path, _type in shape_of(document) - old if (kind, path) not in ledger())


@pytest.mark.parametrize("name", sorted(ENTRIES))
def test_every_key_a_report_adds_is_in_the_ledger(name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    added = unnamed_additions(name, current_document(ENTRIES[name], tmp_path, monkeypatch))
    assert not added, f"{name}: added without a ledger row in docs/report-compatibility.md: {added}"


@pytest.mark.parametrize("run", OPTION_RUNS, ids=str)
def test_every_key_an_option_adds_is_in_the_ledger(
    run: OptionRun, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name, extra = run[0], run[1]
    added = unnamed_additions(name, current_document(option_entry(*run), tmp_path, monkeypatch))
    assert not added, f"{name} {extra}: added without a ledger row in docs/report-compatibility.md: {added}"


def test_a_key_added_to_a_report_without_a_ledger_row_fails_the_check() -> None:
    document = json.loads((SAMPLES / "lint-clean.json").read_text(encoding="utf-8"))
    assert unnamed_additions("lint-clean.json", document) == []
    document["forecast"] = {"rule_count": 1}
    document["files"][0]["timing"] = {"seconds": 0.1}
    assert unnamed_additions("lint-clean.json", document) == sorted(
        ["$.forecast", "$.forecast.rule_count", "$.files[].timing", "$.files[].timing.seconds"]
    )


def test_the_ledger_has_no_row_for_a_key_that_is_not_there(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A ledger row names a key the current output has and the samples have not."""
    present: set[tuple[str, str]] = set()
    for name, entry in ENTRIES.items():
        old = shape_of(json.loads((FOLDER_OF[name] / name).read_text(encoding="utf-8")))
        new = shape_of(current_document(entry, tmp_path, monkeypatch))
        present |= {(entry["kind"], path) for path, _type in new - old}
    for name, extra, code, docker in OPTION_RUNS:
        entry = option_entry(name, extra, code, docker)
        old = shape_of(json.loads((FOLDER_OF[name] / name).read_text(encoding="utf-8")))
        new = shape_of(current_document(entry, tmp_path, monkeypatch))
        present |= {(ENTRIES[name]["kind"], path) for path, _type in new - old}
    assert ledger() <= present


# --- closed enumerations ------------------------------------------------------------------------------------------

# Where each closed enumeration of the policy appears in a JSON document: the values found at ``values`` paths and the
# key names found in the objects at ``keys`` paths.  A closed enumeration of the policy that is missing here fails
# ``test_every_closed_enumeration_of_the_policy_is_checked``, so the table cannot gain one unnoticed.
CLOSED_PLACES: dict[str, dict[str, tuple[str, ...]]] = {
    "severity": {
        "values": ("$.findings[].severity", "$.rules[].severity", "$.rules[].default_severity", "$.rule.severity"),
        "keys": ("$.summary", "$.files[].summary", "$.files[].module_summary.{*}"),
    },
    "execution status": {
        "values": ("$.files[].executions[].status",),
        "keys": ("$.execution_summary", "$.files[].execution_summary"),
    },
    "rule-count status": {
        "values": ("$.rule_counts[].status", "$.runs[].properties.ontolintRuleCounts[].status"),
        "keys": (),
    },
    "unsupported kind": {
        "values": (
            "$.files[].executions[].unsupported_kind",
            "$.runs[].invocations[].toolExecutionNotifications[].properties.ontolintUnsupportedKind",
        ),
        "keys": (),
    },
}

# The columns of the policy table of enumerations: name, where, values, adding a value.
ENUMERATION_COLUMNS = 4

# Runs that reach values the sample commands do not: a rule the user ignored is ``skipped`` and ``not_selected``.
ENUMERATION_RUNS: list[OptionRun] = [
    ("lint-default.json", ("--ignore", "OWL004"), 0, True),
    ("sarif-default.sarif", ("--ignore", "OWL004"), 0, True),
]


def closed_enumerations() -> dict[str, set[str]]:
    """The values of each enumeration the policy table calls closed, by the name in its first column."""
    heading = "### Closed and open enumerations"
    page = POLICY.read_text(encoding="utf-8")
    assert heading in page, f"{POLICY.name} has no {heading!r} heading: this check reads the table under it"
    section = page.split(heading, 1)[1]
    found: dict[str, set[str]] = {}
    for line in section.split("\n## ", 1)[0].splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) == ENUMERATION_COLUMNS and "(closed)" in cells[3] and "breaking" in cells[3]:
            found[cells[0]] = set(re.findall(r"`([^`]+)`", cells[2]))
    assert found, (
        f"no row of {ENUMERATION_COLUMNS} columns marked '**breaking** (closed)' under {heading!r} in {POLICY.name}"
    )
    return found


def observed(document: Any) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """The strings found at each key path of ``document``, and the key names found in each object (maps as ``{*}``)."""
    values: dict[str, set[str]] = {}
    keys: dict[str, set[str]] = {}

    def walk(value: Any, path: str) -> None:
        if isinstance(value, dict):
            keys.setdefault(path, set()).update(value)
            for key, child in value.items():
                walk(child, f"{path}.{'{*}' if path in MAPS else key}")
        elif isinstance(value, list):
            for child in value:
                walk(child, f"{path}[]")
        elif isinstance(value, str):
            values.setdefault(path, set()).add(value)

    walk(document, "$")
    return values, keys


def outside_closed_sets(document: Any, allowed: dict[str, set[str]]) -> dict[str, set[str]]:
    """The values and keys of ``document`` in a closed enumeration's places that the policy does not allow, by name."""
    values, keys = observed(document)
    outside: dict[str, set[str]] = {}
    for name, places in CLOSED_PLACES.items():
        found = {v for path in places["values"] for v in values.get(path, ())}
        found |= {k for path in places["keys"] for k in keys.get(path, ())}
        if found - allowed[name]:
            outside[name] = found - allowed[name]
    return outside


def test_every_closed_enumeration_of_the_policy_is_checked() -> None:
    closed = closed_enumerations()
    # Confidence is guarded where findings are made (``rules/runtime.py`` rejects a value outside ``CONFIDENCES``).
    assert set(closed) == set(CLOSED_PLACES) | {"confidence"}
    assert closed["severity"] == {"error", "warning", "info"}
    assert closed["confidence"] == {"certain", "heuristic"}
    assert closed["execution status"] == {"executed", "skipped", "unsupported", "failed"}
    assert closed["rule-count status"] == closed["execution status"] | {"not_selected"}
    assert closed["unsupported kind"] == {kind.value for kind in UnsupportedKind}


def test_a_value_or_key_outside_a_closed_set_is_seen() -> None:
    allowed = closed_enumerations()
    assert outside_closed_sets({"findings": [{"severity": "error", "confidence": "certain"}]}, allowed) == {}
    document = {
        "findings": [{"severity": "critical"}, {"severity": "info"}],
        "summary": {"error": 1, "fatal": 2},
        "execution_summary": {"executed": 1, "deferred": 1},
        "rule_counts": [{"status": "not_selected"}, {"status": "pending"}],
        "files": [{"executions": [{"status": "unknown"}, {"status": "unsupported", "unsupported_kind": "network"}]}],
    }
    assert outside_closed_sets(document, allowed) == {
        "severity": {"critical", "fatal"},
        "execution status": {"deferred", "unknown"},
        "rule-count status": {"pending"},
        "unsupported kind": {"network"},
    }


def test_the_documents_of_the_current_code_only_use_the_closed_values_of_the_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    allowed = closed_enumerations()
    documents = {name: current_document(entry, tmp_path, monkeypatch) for name, entry in ENTRIES.items()}
    for name, extra, code, docker in [*OPTION_RUNS, *ENUMERATION_RUNS]:
        entry = option_entry(name, extra, code, docker)
        documents[f"{name} {extra} docker={docker}"] = current_document(entry, tmp_path, monkeypatch)
    for name, document in documents.items():
        assert outside_closed_sets(document, allowed) == {}, f"{name}: a closed enumeration gained a value (breaking)"
    # The check must have looked at something: every enumeration is seen in at least one output, and the ignored rule
    # shows the values only an option reaches.
    seen: dict[str, set[str]] = {name: set() for name in CLOSED_PLACES}
    for document in documents.values():
        values, keys = observed(document)
        for name, places in CLOSED_PLACES.items():
            seen[name] |= {v for path in places["values"] for v in values.get(path, ())}
            seen[name] |= {k for path in places["keys"] for k in keys.get(path, ())}
    assert all(seen.values()), seen
    assert {"error", "warning", "info"} <= seen["severity"]
    assert {"executed", "failed", "skipped"} <= seen["execution status"]
    assert {"executed", "not_selected"} <= seen["rule-count status"]
    assert "unsupported" in seen["execution status"]
    assert seen["unsupported kind"] == {"environment"}  # the only kind a rule gives today; "input" needs SEM002 (#372)


# --- the checks catch what they are for ---------------------------------------------------------------------------


def test_a_removed_key_a_retyped_key_and_an_added_key_are_seen() -> None:
    old = shape_of({"a": 1, "b": {"c": "x"}, "summary": {"error": 1}})
    assert shape_of({"a": 1, "b": {"c": "x"}, "summary": {"error": 1}}) == old
    assert ("$.b.c", "str") in old - shape_of({"a": 1, "b": {}, "summary": {}})  # removed
    assert ("$.a", "int") in old - shape_of({"a": "1", "b": {"c": "x"}, "summary": {}})  # retyped
    assert ("$.d", "int") in shape_of({"a": 1, "b": {"c": "x"}, "d": 2}) - old  # added


def test_a_map_is_compared_by_its_value_types_not_its_key_names() -> None:
    assert shape_of({"summary": {"error": 1}}) == shape_of({"summary": {"info": 3}})
    assert shape_of({"summary": {"error": 1}}) != shape_of({"summary": {"error": "1"}})
