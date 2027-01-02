"""scripts/reasoner_measure.py: the parts of the ROBOT reasoner measurement that need no container (#348)."""

# ruff: noqa: PLR2004

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
spec = importlib.util.spec_from_file_location("reasoner_measure", ROOT / "scripts" / "reasoner_measure.py")
assert spec is not None
assert spec.loader is not None
measure = importlib.util.module_from_spec(spec)
sys.modules["reasoner_measure"] = measure
spec.loader.exec_module(measure)

TURTLE_A = "@prefix : <https://e.test/#> .\n:a :p [ :q 1 ] .\n"
TURTLE_B = "@prefix : <https://e.test/#> .\n:a :p _:other . _:other :q 1 .\n"
TURTLE_C = "@prefix : <https://e.test/#> .\n:a :p [ :q 2 ] .\n"


def test_memory_figures_are_read_in_binary_and_decimal_units() -> None:
    assert measure.parse_memory("812.4MiB / 2GiB") == int(812.4 * 1024**2)
    assert measure.parse_memory("1.5GiB / 2GiB") == int(1.5 * 1024**3)
    assert measure.parse_memory("12MB / 2GiB") == 12 * 1000**2
    assert measure.parse_memory("-- / --") is None
    assert measure.parse_memory("3 parsecs") is None


def test_a_log_is_compared_without_its_timestamps() -> None:
    first = "2026-12-20 10:00:01 ERROR Something\n\n2026-12-20T10:00:02,123 ERROR unsatisfiable: <urn:u>\n"
    second = "2026-12-20 11:11:11 ERROR Something\n2026-12-20T11:11:12,999 ERROR unsatisfiable: <urn:u>\n"
    assert measure.normalise_log(first) == measure.normalise_log(second)
    assert measure.normalise_log(first) == ["ERROR Something", "ERROR unsatisfiable: <urn:u>"]


def test_the_canonical_hash_ignores_blank_node_names_and_sees_a_changed_value(tmp_path: Path) -> None:
    files = {name: tmp_path / f"{name}.ttl" for name in "abc"}
    for name, text in zip("abc", (TURTLE_A, TURTLE_B, TURTLE_C), strict=True):
        files[name].write_text(text, encoding="utf-8")
    assert measure.canonical_hash(files["a"]) == measure.canonical_hash(files["b"])
    assert measure.canonical_hash(files["a"]) != measure.canonical_hash(files["c"])


def test_repeats_are_identical_only_when_exit_log_and_output_agree() -> None:
    base = {"exit": 0, "seconds": 3.0, "peak_memory_mib": 100, "log": [], "output_sha256": "x"}
    same = measure.summarise([base, {**base, "seconds": 5.0}])
    assert same["identical"] is True
    assert same["median_seconds"] == 4.0
    assert same["max_seconds"] == 5.0
    for changed in ({"output_sha256": "y"}, {"exit": 1}, {"log": ["ERROR x"]}):
        assert measure.summarise([base, {**base, **changed}])["identical"] is False


def test_a_profile_report_in_another_order_is_not_identical_but_has_the_same_verdict() -> None:
    head = "OWL 2 DL Profile Report: Ontology and imports closure NOT in profile."
    one = {
        "exit": 1,
        "seconds": 1.0,
        "peak_memory_mib": 1,
        "log": [head, "Use of undeclared class: <urn:a>", "Use of undeclared class: <urn:b>"],
    }
    other = {**one, "log": [head, "Use of undeclared class: <urn:b>", "Use of undeclared class: <urn:a>"]}
    fewer = {**one, "log": [head, "Use of undeclared class: <urn:a>"]}
    reordered = measure.summarise([one, other])
    assert reordered["identical"] is False
    assert reordered["same_verdict"] is True
    assert measure.summarise([one, fewer])["same_verdict"] is False


def test_a_results_file_is_shown_as_a_table(tmp_path: Path) -> None:
    entry = {
        "repeats": [{"exit": "timeout"}, {"exit": 0}],
        "median_seconds": 120.0,
        "max_seconds": 120.0,
        "peak_memory_mib": 2000,
        "identical": False,
        "same_verdict": True,
        "exit_at_memory": {"256m": 137, "512m": 0, "1g": 0},
    }
    path = tmp_path / "results.json"
    path.write_text(json.dumps({"cases": {"emmo-closure": {"reason-HermiT": entry}}}), encoding="utf-8")
    rows = measure.show(path).splitlines()
    assert rows[2] == "| emmo-closure | reason-HermiT | 0,timeout | 120.0 | 120.0 | 2000 | False | True | 137 / 0 / 0 |"


def test_the_violations_of_a_profile_report_are_counted_by_kind() -> None:
    log = [
        "OWL 2 DL Profile Report: Ontology and imports closure NOT in profile. The following violations are present:",
        "Use of undeclared annotation property: <urn:a> in annotation [x]",
        "Use of undeclared annotation property: <urn:b> in annotation [y]",
        "Class expressions not allowed in profile: ObjectUnionOf [z]",
        'Use of defined datatype in datatype restriction "2000-07-11"^^xsd:date',
        "PROFILE VIOLATION ERROR https://robot.obolibrary.org/errors#profile-violation-error",
        "Use the -vvv option to show the stack trace.",
        "- <https://x.test/continued-line-of-a-long-message>",
    ]
    assert measure.violation_kinds(log) == {
        "Class expressions not allowed in profile": 1,
        "Use of defined datatype in datatype restriction": 1,
        "Use of undeclared annotation property": 2,
    }
    assert measure.violation_kinds(log[:1]) == {}


# What ROBOT 1.9.11 printed for an input of mode 0600 on a Linux daemon (#542).
DENIED = (
    "org.semanticweb.owlapi.io.OWLOntologyInputSourceException: "
    "java.io.FileNotFoundException: /w/a.ttl (Permission denied)\n"
)


def _docker(monkeypatch: pytest.MonkeyPatch, status: int, log: str) -> None:
    """Every ``docker`` command ends with ``status``, having printed ``log``; no container is needed."""

    def run(argv: list[str], **_options: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, status, log, "")

    monkeypatch.setattr(measure.subprocess, "run", run)


@pytest.mark.parametrize(
    "command",
    [
        measure.census,
        lambda directory, output: measure.run(directory, output, 1),
    ],
    ids=["census", "run"],
)
def test_an_input_the_container_may_not_read_stops_the_measurement(
    command: Callable[[Path, Path], None], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It used to be recorded as an ontology the profile does not accept, with no violation."""
    (tmp_path / "a.ttl").write_text(TURTLE_A, encoding="utf-8")
    _docker(monkeypatch, 1, DENIED)
    output = tmp_path / "out.json"

    with pytest.raises(measure.Unreadable, match=r"ROBOT may not open /w/a\.ttl"):
        command(tmp_path, output)
    assert not output.exists()


@pytest.mark.parametrize(
    "log",
    [
        "java.io.FileNotFoundException: /w/a.ttl (No such file or directory)\n",
        'NOT in profile\nUse of undeclared class: "Permission denied"\n',
        "",
    ],
)
def test_any_other_failure_of_robot_is_still_a_result(
    log: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a.ttl").write_text(TURTLE_A, encoding="utf-8")
    _docker(monkeypatch, 1, log)
    output = tmp_path / "out.json"

    measure.census(tmp_path, output)

    row = json.loads(output.read_text(encoding="utf-8"))["files"]["a.ttl"]
    assert row["profile-DL"]["exit"] == 1
    assert row["profile-DL"]["accepted"] is False
