"""Every rule's severity is held by a test that names the rule, not only by a golden or by "regenerate the docs".

A severity is a decision (``docs/severity-decisions.md``): it is what ``--fail-on`` gates a build on.
``RuleSpec.severity`` is the only place that declares it for most rules, and the generated rule reference
(``docs/rules/*.md``), the goldens and the SARIF rules all derive from it, so a changed ``Severity.X`` used to surface
as a failure to regenerate ("run ``tests/rule_docs_generator.py``") or as a diff of a golden.  Five checks say what is
wrong instead:

* the registered severity of every rule is the one the committed reference publishes, and a mismatch names the rule and
  both values (the published reference is what a user reads, so it is the contract; regenerating is a conscious step);
* an ``error`` is a rule whose condition is exact (D1 of the record: ``deterministic``), except the two rules that
  grade each finding (D2, :data:`PER_FINDING`);
* a finding reports the registered severity, except the D2 rules, whose findings may report another one; nothing else
  grades per finding by accident, and a D2 rule that stopped doing it is noticed;
* every rule a graph evaluates has a positive case that is run (:data:`NOT_A_GRAPH_RULE` lists the thirteen that do not,
  and must equal the set found), so that no rule escapes the third check for want of a case;
* the rows of the decision record that no other test pins (``tests/test_severity_decisions.py`` and
  ``tests/test_shq_severity_decisions.py`` pin the rest) are checked against the registry, and against the record.

None of these restates the registry: the first reads what the reference publishes, the second a rule of the record,
the third what the rules emit, the fifth the record's own rows.

Collecting this module runs no rule: the emitted severities are computed once, by a fixture, and the parametrisation
reads the rule ids of the cases (issue #350).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from rule_cases import load_cases
from rule_harness import graph

from ontolint import Linter
from ontolint.models import RuleBackend
from ontolint.rules.specs import RULE_SPECS

ROOT = Path(__file__).resolve().parent.parent
PAGES = sorted((ROOT / "docs" / "rules").glob("*.md"))
RECORD = (ROOT / "docs" / "severity-decisions.md").read_text(encoding="utf-8")
HEADING = re.compile(r"^#### ([A-Z]+[0-9]+): ")
SEVERITY = re.compile(r"^- \*\*Severity:\*\* (error|warning|info)$")
REGENERATE = "uv run python tests/rule_docs_generator.py"

#: D2 of the record: one rule, two severities.  The registered severity is the default; a finding may report another.
PER_FINDING = {
    "SHQ011": {"error", "warning"},  # `\/` and `[]a]` are warnings, `[[a]` and every other malformed pattern an error
    "SHQ015": {"error", "warning"},  # an unknown letter is an error, flags without a pattern a warning
}

#: Rows of the record that no other test pins: the severity kept ("keep error", "keep warning").
RECORDED = {
    "OWL035": "error",  # keep error; 0 of 8,258 restrictions in OWL 1 era test data carry both a minimum and a maximum
    "OWL038": "error",  # keep error
    "METRIC001": "warning",  # keep warning: no curated file fails
    "METRIC002": "warning",  # keep warning
}

#: Rules that no graph evaluates: the CLI front end, ROBOT and pySHACL report them, so their cases are probes (a
#: command line, a mocked container), not a graph for ``Linter.execute``.  Equal to the set found: it cannot go stale.
NOT_A_GRAPH_RULE = frozenset(
    {
        "INPUT001", "SEC001", "SEC002", "SEC003", "SEC006", "SEC009", "SEC010", "SEC011", "SEC013", "SEC015",
        "SEM001", "SHACL001", "TOOL001",
    }
)  # fmt: skip

SPECS = {spec.rule_id: spec for spec in RULE_SPECS}
CASES = load_cases()
#: The rules with a positive case that builds a graph: what ``_emitted`` runs (cheap to compute, unlike running it).
WITH_POSITIVE_CASE = sorted(
    rule_id for rule_id, cases in CASES.items() if rule_id in SPECS and any(c.probe is None for c in cases.positive)
)


def published() -> dict[str, tuple[str, str]]:
    """Each rule's severity as the committed reference shows it, and the page that shows it."""
    found: dict[str, tuple[str, str]] = {}
    for page in PAGES:
        rule = ""
        for line in page.read_text(encoding="utf-8").splitlines():
            if heading := HEADING.match(line):
                rule = heading.group(1)
            elif (severity := SEVERITY.match(line)) and rule:
                found[rule] = (severity.group(1), f"docs/rules/{page.name}")
                rule = ""
    return found


PUBLISHED = published()


def test_the_reference_publishes_a_severity_for_every_rule() -> None:
    """A guard against the parser reading nothing: every registered rule has a published severity, and no other has."""
    assert set(PUBLISHED) == set(SPECS)


@pytest.mark.parametrize("rule_id", sorted(SPECS))
def test_the_registered_severity_is_the_published_one(rule_id: str) -> None:
    registered = SPECS[rule_id].severity.value
    expected, page = PUBLISHED[rule_id]
    assert registered == expected, (
        f"{rule_id}: registered as {registered} but {page} publishes {expected}. A severity is a decision "
        f"(docs/severity-decisions.md): record it there, then regenerate the reference with `{REGENERATE}`"
    )


def test_an_error_is_a_deterministic_rule_or_one_that_grades_each_finding() -> None:
    """D1: an error needs an exact condition.  The allow-list is the D2 rules, so a new exception is a decision."""
    errors = {
        spec.rule_id for spec in RULE_SPECS if spec.severity.value == "error" and spec.category != "deterministic"
    }
    assert errors == set(PER_FINDING), (
        f"errors that are not deterministic: {sorted(errors - set(PER_FINDING))} (an error needs an exact condition, "
        f"D1 of docs/severity-decisions.md); D2 rules no longer registered as such: {sorted(set(PER_FINDING) - errors)}"
    )


def _emitted() -> dict[str, set[str]]:
    """The severities that the positive cases of each rule report for it."""
    emitted: dict[str, set[str]] = {}
    for rule_id, cases in CASES.items():
        if rule_id not in SPECS:
            continue
        for case in cases.positive:
            if case.probe is not None:
                continue
            data = case.build() if case.build else graph(case.turtle)
            shapes = graph(case.shapes) if case.shapes is not None else None
            findings = Linter(data, shapes, **case.options).execute([rule_id]).findings
            emitted.setdefault(rule_id, set()).update(f.severity for f in findings if f.rule == rule_id)
    return emitted


@pytest.fixture(scope="module")
def emitted() -> dict[str, set[str]]:
    """Computed once, when a test asks for it, and not when the module is collected."""
    return _emitted()


def test_every_rule_a_graph_evaluates_has_a_positive_case_that_is_run() -> None:
    """Without a case a rule is not parametrised below, and a severity it reports would go unseen."""
    without = set(SPECS) - set(WITH_POSITIVE_CASE)

    assert without == NOT_A_GRAPH_RULE, (
        f"rules with no positive case that builds a graph: {sorted(without - NOT_A_GRAPH_RULE)} (add one, or, if no "
        f"graph evaluates the rule, add it to NOT_A_GRAPH_RULE); listed but now with a case: "
        f"{sorted(NOT_A_GRAPH_RULE - without)}"
    )
    assert {SPECS[rule_id].backend for rule_id in without}.isdisjoint({RuleBackend.RDFLIB})


def test_the_cases_reach_rules_of_every_family(emitted: dict[str, set[str]]) -> None:
    """A guard against the cases collapsing: the check below sees rules of the families that have any."""
    assert {"ALIGN", "CLS", "DATA", "IRI", "LEX", "OWL", "SEC", "SHQ", "SKOS"} <= {
        r.rstrip("0123456789") for r in emitted
    }
    assert set(emitted) <= set(WITH_POSITIVE_CASE)


@pytest.mark.parametrize("rule_id", WITH_POSITIVE_CASE)
def test_a_finding_reports_the_registered_severity(rule_id: str, emitted: dict[str, set[str]]) -> None:
    registered = SPECS[rule_id].severity.value
    severities = emitted.get(rule_id, set())
    if rule_id in PER_FINDING:
        assert registered in PER_FINDING[rule_id]
        assert severities <= PER_FINDING[rule_id], (
            f"{rule_id} reports {sorted(severities)}, D2 allows {sorted(PER_FINDING[rule_id])}"
        )
    else:
        assert severities <= {registered}, (
            f"{rule_id} is registered as {registered} and reports {sorted(severities)}: "
            "a rule that grades each finding is a decision (D2 of docs/severity-decisions.md), and joins "
            "PER_FINDING with its row"
        )


@pytest.mark.parametrize("rule_id", sorted(PER_FINDING))
def test_a_rule_that_grades_each_finding_still_does(rule_id: str, emitted: dict[str, set[str]]) -> None:
    """The D2 rows are not stale: the cases of the rule reach each of its severities."""
    assert emitted[rule_id] == PER_FINDING[rule_id]


@pytest.mark.parametrize(("rule_id", "severity"), sorted(RECORDED.items()))
def test_a_recorded_severity_is_the_registered_one(rule_id: str, severity: str) -> None:
    assert re.search(rf"\b{rule_id}\b", RECORD), (
        f"{rule_id} is not in docs/severity-decisions.md: the row has no record"
    )
    assert SPECS[rule_id].severity.value == severity, (
        f"{rule_id}: docs/severity-decisions.md keeps {severity}, registered as {SPECS[rule_id].severity.value}"
    )
