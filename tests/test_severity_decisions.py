"""The severity and confidence decisions of issue #63 (``docs/severity-decisions.md``), pinned one row at a time.

Every row of ``DECISIONS`` is a rule, the severity and the finding confidence that the decision record chose, and a
fixture with exactly one finding of that rule.  A corpus cannot discriminate these changes (the one file that carries
the findings already fails for another reason), so each row is tested on its own fixture:

* the registered severity and the confidence of the finding are the decided ones;
* ``--fail-on`` decides the exit code from that severity (an error fails ``--fail-on error``, a warning only
  ``--fail-on warning``);
* ``severity_overrides`` restores the old severity, so the escape hatch that the upgrade notes promise works;
* the baseline identity does not contain the severity: a baseline written while the rule had its old severity still
  matches.

Rows of the other families are added by the pull requests that ship their decisions.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import NamedTuple

import pytest
from rule_harness import PREFIXES as RULE_PREFIXES
from rule_harness import graph

from ontolint import Linter
from ontolint.cli import main
from ontolint.rules.specs import RULE_SPECS

PREFIXES = (
    "@prefix ex: <https://example.test/> .\n"
    "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n"
    "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .\n"
)


class Decision(NamedTuple):
    """One decided row: the severity and confidence now, the severity before, and a one-finding fixture."""

    rule: str
    severity: str
    confidence: str
    old_severity: str
    body: str


DECISIONS = (
    Decision("OWL009", "error", "certain", "warning", "ex:d a owl:DatatypeProperty, owl:SymmetricProperty ."),
    Decision(
        "OWL010",
        "warning",
        "certain",
        "info",
        "ex:p a owl:ObjectProperty ; owl:propertyChainAxiom ( ex:q ) . ex:q a owl:ObjectProperty .",
    ),
    Decision("OWL013", "error", "certain", "warning", 'ex:o a owl:ObjectProperty . ex:a ex:o "text" .'),
    Decision("OWL014", "error", "certain", "warning", "ex:d a owl:DatatypeProperty . ex:a ex:d ex:b ."),
    Decision(
        "OWL023",
        "warning",
        "certain",
        "warning",
        "ex:p a owl:ObjectProperty ; owl:inverseOf ex:q, ex:r . "
        "ex:q a owl:ObjectProperty . ex:r a owl:ObjectProperty .",
    ),
    Decision(
        "OWL032",
        "warning",
        "certain",
        "info",
        "ex:C a owl:Class ; owl:unionOf ( ex:D ) . ex:D a owl:Class .",
    ),
    Decision("OWL041", "error", "certain", "error", "ex:A a owl:Class ; owl:complementOf ex:A ."),
    Decision("OWL045", "error", "certain", "warning", "[] a owl:AllDifferent ; owl:distinctMembers ( ex:a ) ."),
)

RANK = {"info": 1, "warning": 2, "error": 3}
IDS = [d.rule for d in DECISIONS]


def _source(tmp_path: Path, decision: Decision) -> Path:
    source = tmp_path / f"{decision.rule}.ttl"
    source.write_text(PREFIXES + decision.body + "\n", encoding="utf-8")
    return source


def _run(
    capsys: pytest.CaptureFixture[str], source: Path, rule: str, *extra: str, fail_on: str = "never"
) -> tuple[int, dict[str, object]]:
    code = main([str(source), "--select", rule, "--format", "json", "--fail-on", fail_on, *extra])
    return code, json.loads(capsys.readouterr().out)


def _findings(report: dict[str, object], rule: str) -> list[dict[str, object]]:
    findings = report["findings"]
    assert isinstance(findings, list)
    return [f for f in findings if f["rule"] == rule]


@pytest.mark.parametrize("decision", DECISIONS, ids=IDS)
def test_registered_severity_is_the_decided_one(decision: Decision) -> None:
    spec = next(s for s in RULE_SPECS if s.rule_id == decision.rule)
    assert spec.severity.value == decision.severity


@pytest.mark.parametrize("decision", DECISIONS, ids=IDS)
def test_fixture_has_one_finding_with_the_decided_severity_and_confidence(
    decision: Decision, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, report = _run(capsys, _source(tmp_path, decision), decision.rule)
    (finding,) = _findings(report, decision.rule)
    assert (finding["severity"], finding["confidence"]) == (decision.severity, decision.confidence)


@pytest.mark.parametrize("decision", DECISIONS, ids=IDS)
@pytest.mark.parametrize("fail_on", ["info", "warning", "error"])
def test_fail_on_follows_the_decided_severity(
    decision: Decision, fail_on: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _ = _run(capsys, _source(tmp_path, decision), decision.rule, fail_on=fail_on)
    assert code == (1 if RANK[decision.severity] >= RANK[fail_on] else 0)


@pytest.mark.parametrize("decision", [d for d in DECISIONS if d.old_severity != d.severity], ids=lambda d: d.rule)
def test_severity_overrides_restore_the_old_exit_code(
    decision: Decision, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    policy = tmp_path / "policy.json"
    policy.write_text(json.dumps({"severity_overrides": {decision.rule: decision.old_severity}}), encoding="utf-8")
    source = _source(tmp_path, decision)
    for fail_on in ("info", "warning", "error"):
        code, report = _run(capsys, source, decision.rule, "--config", str(policy), fail_on=fail_on)
        assert _findings(report, decision.rule)[0]["severity"] == decision.old_severity
        assert code == (1 if RANK[decision.old_severity] >= RANK[fail_on] else 0)


@pytest.mark.parametrize("decision", [d for d in DECISIONS if d.old_severity != d.severity], ids=lambda d: d.rule)
def test_a_baseline_written_with_the_old_severity_still_matches(
    decision: Decision, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Severity is not part of a finding's identity (``RuleContext.add``): this guards that it never becomes one."""
    source = _source(tmp_path, decision)
    policy = tmp_path / "policy.json"
    policy.write_text(json.dumps({"severity_overrides": {decision.rule: decision.old_severity}}), encoding="utf-8")
    baseline = tmp_path / "baseline.json"
    main(
        [str(source), "--select", decision.rule, "--config", str(policy), "--write-baseline", str(baseline)]
        + ["--fail-on", "never", "--output", str(tmp_path / "ignored")]
    )
    capsys.readouterr()
    assert json.loads(baseline.read_text(encoding="utf-8"))["fingerprints"]
    code, report = _run(capsys, source, decision.rule, "--baseline", str(baseline), fail_on="info")
    assert code == 0
    assert _findings(report, decision.rule) == []


# Category decisions (issue #63): the rule's category as `--list-rules`, `--explain`, SARIF and the catalogue report it.
CATEGORIES = {"SKOS001": "deterministic", "SKOS002": "deterministic"}


@pytest.mark.parametrize("rule", sorted(CATEGORIES))
def test_decided_category(rule: str, capsys: pytest.CaptureFixture[str]) -> None:
    spec = next(s for s in RULE_SPECS if s.rule_id == rule)
    assert spec.category == CATEGORIES[rule]
    assert main(["--list-rules", "--format", "json"]) == 0
    listed = {r["id"]: r for r in json.loads(capsys.readouterr().out)["rules"]}
    assert listed[rule]["category"] == CATEGORIES[rule]


@pytest.mark.parametrize("rule", sorted(CATEGORIES))
def test_decided_category_in_explain_and_sarif(rule: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--explain", rule]) == 0
    assert f"Category         {CATEGORIES[rule]}" in capsys.readouterr().out
    source = tmp_path / "labels.ttl"
    source.write_text(RULE_PREFIXES + "ex:c a skos:Concept ; skos:prefLabel 'a'@en .\n", encoding="utf-8")
    assert main([str(source), "--select", rule, "--format", "sarif", "--fail-on", "never"]) == 0
    rules = json.loads(capsys.readouterr().out)["runs"][0]["tool"]["driver"]["rules"]
    assert {r["id"]: r["properties"]["category"] for r in rules}[rule] == CATEGORIES[rule]


@pytest.mark.parametrize("rule", sorted(CATEGORIES))
def test_a_deterministic_rule_reports_certain_findings(rule: str) -> None:
    """The category records how the rule decides; every SKOS001 and SKOS002 finding is exact, so `certain`."""
    body = (
        'ex:c a skos:Concept ; skos:prefLabel "a"@en, "b"@en ; skos:altLabel "a"@en .'
        if rule == "SKOS001"
        else 'ex:c a skos:Concept ; skos:prefLabel "x"@en ; skos:altLabel "x"@en .'
    )
    findings = [f for f in Linter(graph(RULE_PREFIXES + body)).run() if f.rule == rule]
    assert findings
    assert {f.confidence for f in findings} == {"certain"}


# --- SKOS001 scope (#281, decided by the maintainer on 2026-12-24) --------------------------------------------------
# Every resource with a skos:prefLabel is read; a concept's pair is an error, any other resource's a warning (D2).

SKOS_FIXTURE = Path(__file__).parent / "fixtures" / "skos_nonconcept_preflabels.ttl"
NON_CONCEPTS = ("Cls", "collection", "ordered", "other", "scheme", "untyped")
SCHEME_ONLY = RULE_PREFIXES + 'ex:s a skos:ConceptScheme ; skos:prefLabel "a"@en, "b"@en .\n'


def _skos001(capsys: pytest.CaptureFixture[str], source: Path, *extra: str) -> tuple[int, str]:
    code = main([str(source), "--select", "SKOS001", *extra])
    return code, capsys.readouterr().out


def test_skos001_reports_a_concept_at_error_and_every_other_resource_at_warning_in_json(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, out = _skos001(capsys, SKOS_FIXTURE, "--format", "json", "--fail-on", "never")
    report = json.loads(out)
    severities = {str(f["focus"]).rpartition("#")[2]: f["severity"] for f in _findings(report, "SKOS001")}

    assert severities == {"conceptTwo": "error", **dict.fromkeys(NON_CONCEPTS, "warning")}
    assert report["summary"] == {"error": 1, "warning": 6}
    assert next(s for s in RULE_SPECS if s.rule_id == "SKOS001").severity.value == "error"


def test_skos001_sarif_gives_each_result_its_own_level_and_the_rule_its_registered_one(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, out = _skos001(capsys, SKOS_FIXTURE, "--format", "sarif", "--fail-on", "never")
    run = json.loads(out)["runs"][0]
    levels = sorted(r["level"] for r in run["results"] if r["ruleId"] == "SKOS001")
    (rule,) = (r for r in run["tool"]["driver"]["rules"] if r["id"] == "SKOS001")

    assert levels == ["error"] + ["warning"] * len(NON_CONCEPTS)
    assert rule["defaultConfiguration"]["level"] == "error"


def test_skos001_text_and_markdown_show_the_severity_of_each_finding(capsys: pytest.CaptureFixture[str]) -> None:
    _, text = _skos001(capsys, SKOS_FIXTURE, "--format", "text", "--fail-on", "never")
    _, markdown = _skos001(capsys, SKOS_FIXTURE, "--format", "markdown", "--fail-on", "never")

    assert "[ERROR  ] SKOS001 https://example.test/skos#conceptTwo" in text
    assert "[WARNING] SKOS001 https://example.test/skos#scheme" in text
    assert "- **error** ` SKOS001 ` ` https://example.test/skos#conceptTwo `" in markdown
    assert "- **warning** ` SKOS001 ` ` https://example.test/skos#scheme `" in markdown


@pytest.mark.parametrize(
    ("options", "code"),
    [
        (["--fail-on", "error"], 0),
        (["--profile", "recommended"], 0),
        (["--fail-on", "warning"], 1),
        (["--profile", "ci"], 1),
        (["--profile", "obo"], 1),
        (["--profile", "fair"], 1),
    ],
)
def test_a_non_concept_pair_fails_only_a_warning_gate(
    options: list[str], code: int, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The upgrade note of #281: the widening fails no ``--fail-on error`` run; a warning gate fails on such a pair."""
    source = tmp_path / "scheme.ttl"
    source.write_text(SCHEME_ONLY, encoding="utf-8")

    assert _skos001(capsys, source, "--format", "json", *options)[0] == code


@pytest.mark.parametrize(("options", "code"), [(["--fail-on", "error"], 0), (["--fail-on", "warning"], 1)])
def test_a_blank_node_typed_concept_fails_only_a_warning_gate(
    options: list[str], code: int, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """#281 keeps the error to the IRI concepts the rule read before, so a blank-node concept passes an error gate."""
    source = tmp_path / "blank.ttl"
    source.write_text(SCHEME_ONLY.replace("ex:s a skos:ConceptScheme", "[] a skos:Concept"), encoding="utf-8")

    assert _skos001(capsys, source, "--format", "json", *options)[0] == code


def test_a_severity_override_of_skos001_replaces_both_severities(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for severity in ("info", "error"):
        policy = tmp_path / f"{severity}.json"
        policy.write_text(json.dumps({"severity_overrides": {"SKOS001": severity}}), encoding="utf-8")
        _, out = _skos001(capsys, SKOS_FIXTURE, "--config", str(policy), "--format", "json", "--fail-on", "never")

        assert {f["severity"] for f in _findings(json.loads(out), "SKOS001")} == {severity}
