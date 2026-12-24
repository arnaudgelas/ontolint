"""Every rule's severity is held by a test that names the rule, not only by a golden or by "regenerate the docs".

A severity is a decision (``docs/severity-decisions.md``): it is what ``--fail-on`` gates a build on.
``RuleSpec.severity`` is the only place that declares it for most rules, and the generated rule reference
(``docs/rules/*.md``), the goldens and the SARIF rules all derive from it, so a changed ``Severity.X`` used to surface
as a failure to regenerate ("run ``tests/rule_docs_generator.py``") or as a diff of a golden.  Five checks say what is
wrong instead:

* the registered severity of every rule is the one the committed reference publishes, and a mismatch names the rule and
  both values (the published reference is what a user reads, so it is the contract; regenerating is a conscious step);
* an ``error`` is a rule whose condition is exact (D1 of the record: ``deterministic``), except rules that grade
  each finding (D2, :data:`PER_FINDING`);
* a finding reports the registered severity, except the D2 rules, whose findings may report another one; nothing else
  grades per finding by accident, and a D2 rule that stopped doing it is noticed;
* every rule a graph evaluates has a positive case that is run (:data:`NOT_A_GRAPH_RULE` lists the thirteen that do not,
  and must equal the set found), so that no rule escapes the third check for want of a case;
* the "keep error" / "keep warning" rows of the decision record, which no other test pins
  (``tests/test_severity_decisions.py`` and ``tests/test_shq_severity_decisions.py`` pin the rest), are read from the
  record's table, not copied, and checked against the registry;
* a rule that reports a severity of its own for some finding is one of :data:`PER_FINDING`: a finding that no case
  reaches cannot show it, so the calls that pass ``severity=`` are read from the source.

None of these restates the registry: the first reads what the reference publishes, the second a rule of the record,
the third what the rules emit, the fifth the record's own rows, the sixth the source of the rules.

Collecting this module runs no rule: the emitted severities are computed once, by a fixture, and the parametrisation
reads the rule ids of the cases (issue #350).
"""

from __future__ import annotations

import ast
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
#: The verbs a decision uses to leave a severity as it is; a row that retains, preserves or keeps is read alike.
RETAIN = r"(?:keeps?|retains?|preserves?)"
KEEP = re.compile(rf"^{RETAIN}\s+(?:the\s+)?(error|warning|info)\b")
SEVERITY_WORD = re.compile(r"\b(?:error|warning|info)\b")
RETAIN_WORD = re.compile(rf"\b{RETAIN}\b")
RULE_ID = re.compile(r"\b[A-Z]+[0-9]+\b")
SEVERITY = re.compile(r"^- \*\*Severity:\*\* (error|warning|info)$")
REGENERATE = "uv run python tests/rule_docs_generator.py"

#: D2 of the record: one rule, two severities.  The registered severity is the default; a finding may report another.
PER_FINDING = {
    "SHQ011": {"error", "warning"},  # `\/` and `[]a]` are warnings, `[[a]` and every other malformed pattern an error
    "SHQ015": {"error", "warning"},  # an unknown letter is an error, flags without a pattern a warning
    "SKOS001": {"error", "warning"},  # a concept's pair is an error, any other resource's a warning (#281)
}
#: The D2 rules whose condition is exact (category ``deterministic``): they grade by the kind of resource, not by
#: confidence (#281), so D1 does not need them as an exception.
DETERMINISTIC_PER_FINDING = frozenset({"SKOS001"})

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
    """D1: an error needs an exact condition.  The allow-list is the D2 rules, so a new exception is a decision.

    The D2 rules that are exact (:data:`DETERMINISTIC_PER_FINDING`) are no exception, so they are taken out of the
    allow-list: a D2 rule that changes category either way is noticed.
    """
    errors = {
        spec.rule_id for spec in RULE_SPECS if spec.severity.value == "error" and spec.category != "deterministic"
    }
    allowed = set(PER_FINDING) - DETERMINISTIC_PER_FINDING
    assert errors == allowed, (
        f"errors that are not deterministic: {sorted(errors - allowed)} (an error needs an exact condition, "
        f"D1 of docs/severity-decisions.md); D2 rules no longer registered as such: {sorted(allowed - errors)}"
    )


def test_a_deterministic_rule_that_grades_each_finding_is_a_deterministic_error() -> None:
    """The exact D2 rules are D2 rules, each catalogued ``deterministic`` and registered at error."""
    assert set(PER_FINDING) >= DETERMINISTIC_PER_FINDING
    wrong = {
        rule_id: (SPECS[rule_id].category, SPECS[rule_id].severity.value)
        for rule_id in sorted(DETERMINISTIC_PER_FINDING)
        if (SPECS[rule_id].category, SPECS[rule_id].severity.value) != ("deterministic", "error")
    }
    assert not wrong, f"expected (deterministic, error), found {wrong}"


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


def _recorded(record: str = RECORD) -> tuple[dict[str, str], list[str]]:
    """The severity each row of the decision table that keeps one states, and the rows that cannot be read.

    A clause of a decision (split at ";" and ",") that starts with "keep", "retain" or "preserve", in any case and
    markup, and names a severity right after it is read.  A clause that starts with a rule id is a keep scoped to part
    of that rule and is skipped.  One that mentions a severity but not right after the verb is a problem, since it is
    not clear what it keeps; one that keeps something else (``keep heuristic``) is not a severity row.  A rule that is
    not registered is a problem, so a renamed or removed rule cannot drop out silently, and so is a row that keeps a
    severity but names no rule.  A record without the ``### The rows`` heading raises, so that a renamed heading is a
    diagnostic and not an ``IndexError``.
    """
    if "### The rows" not in record:
        raise AssertionError("docs/severity-decisions.md has no '### The rows' heading: the parser has nothing to read")
    section = record.split("### The rows", 1)[1].split("\n## ", 1)[0]
    kept: dict[str, str] = {}
    problems: list[str] = []
    for line in section.splitlines():
        if not line.startswith("|"):
            continue
        rules, _, rest = line.strip().strip("|").partition("|")
        decision = re.sub(r"\s+", " ", re.sub(r"[`*_]", "", rest.split("|")[0])).strip().lower()
        ids = RULE_ID.findall(rules)
        for clause in (c.strip() for c in re.split(r"[;,]", decision)):
            if not RETAIN_WORD.search(clause):
                continue
            if RULE_ID.match(clause.upper()):
                # "SHQ008 derived integer types keep the error": the keep is scoped to part of a rule, so the row does
                # not state the rule's severity; the test of that rule pins it.
                continue
            keep = KEEP.search(clause)
            if keep is None:
                if SEVERITY_WORD.search(clause):
                    problems.append(f"row {rules.strip()!r}: cannot tell which severity it keeps in {clause!r}")
                continue
            if not ids:
                problems.append(f"row {rules.strip()!r}: keeps {keep.group(1)} but names no rule")
            problems += [
                f"row {rules.strip()!r}: {rule_id} is not a registered rule" for rule_id in ids if rule_id not in SPECS
            ]
            kept.update({rule_id: keep.group(1) for rule_id in ids if rule_id in SPECS})
    return kept, problems


RECORDED, UNREADABLE = _recorded()


def test_every_row_that_keeps_a_severity_can_be_read() -> None:
    """The parser reads at least one row, and every row that keeps a severity names a registered rule and one word."""
    assert RECORDED, "no row of docs/severity-decisions.md keeps a severity: the parser reads nothing"
    assert not UNREADABLE, UNREADABLE


def _table(*rows: str) -> str:
    return "### The rows\n\n| Rule | Decision |\n|---|---|\n" + "\n".join(rows) + "\n\n## After\n"


def test_a_row_that_keeps_a_severity_and_names_no_rule_is_a_problem() -> None:
    kept, problems = _recorded(_table("| — | keep error | no rule id |"))
    assert kept == {}
    assert problems == ["row '—': keeps error but names no rule"]


def test_a_row_that_names_an_unregistered_rule_is_a_problem() -> None:
    kept, problems = _recorded(_table("| ZZZ999 | keep info | gone |"))
    assert kept == {}
    assert problems == ["row 'ZZZ999': ZZZ999 is not a registered rule"]


def test_a_well_formed_row_is_read_and_a_row_that_keeps_something_else_is_not() -> None:
    kept, problems = _recorded(_table("| OWL005 | keep info | ok |", "| OWL006 | keep heuristic | not a severity |"))
    assert (kept, problems) == ({"OWL005": "info"}, [])


@pytest.mark.parametrize("decision", ["retain error", "Preserves **error**", "KEEP  `error`", "keep the error"])
def test_a_retain_wording_and_any_markup_is_read_like_keep(decision: str) -> None:
    kept, problems = _recorded(_table(f"| OWL038 | {decision} | none |"))
    assert (kept, problems) == ({"OWL038": "error"}, [])


def test_a_retain_row_that_does_not_say_what_it_retains_is_a_problem() -> None:
    kept, problems = _recorded(_table("| OWL038 | retain it at error level | none |"))
    assert kept == {}
    assert len(problems) == 1


@pytest.mark.parametrize("rules", ["SHQ008, SHQ018", "`SHQ008`, `SHQ018`", "SHQ008 ,  SHQ018"])
def test_a_scoped_keep_is_skipped_whatever_the_markup_of_the_rule_cell(rules: str) -> None:
    row = f"| {rules} | `certain`; SHQ008 derived integer types keep the error | none |"
    kept, problems = _recorded(_table(row, "| OWL038 | keep error | none |"))
    assert (kept, problems) == ({"OWL038": "error"}, [])


def test_a_record_without_the_rows_heading_fails_with_a_diagnostic() -> None:
    with pytest.raises(AssertionError, match="no '### The rows' heading"):
        _recorded("## Something else\n")


@pytest.mark.parametrize(("rule_id", "severity"), sorted(RECORDED.items()))
def test_a_recorded_severity_is_the_registered_one(rule_id: str, severity: str) -> None:
    assert SPECS[rule_id].severity.value == severity, (
        f"{rule_id}: docs/severity-decisions.md keeps {severity}, registered as {SPECS[rule_id].severity.value}"
    )


def _rules_that_pass_a_severity() -> set[str]:
    """The rule ids of the ``add(...)`` calls that pass ``severity=`` in the rule modules.

    This is a direct-call audit.  It relies on a convention of the rule modules that a maintainer keeps: a rule reports
    through ``ctx.add("RULE", ..., severity=...)`` with a literal rule id and ``severity`` by name.  It is not a
    proof of coverage of every runtime severity branch; a shape outside the convention is refused, not guessed at.

    Fails loudly on a shape it cannot read: ``severity=`` on a call that is not ``<x>.add("LITERAL", ...)`` (a wrapper,
    an alias, ``getattr``), an alias of ``.add`` (``report = ctx.add``), a ``getattr(..., "add")`` call, and a ``**``
    splat into ``.add``.  It does not follow a severity that a wrapper receives positionally or builds elsewhere.
    """
    found: set[str] = set()
    for module in sorted((ROOT / "src" / "ontolint" / "rules").glob("*.py")):
        for node in ast.walk(ast.parse(module.read_text(encoding="utf-8"))):
            where = f"{module.name}:{getattr(node, 'lineno', 0)}"
            if isinstance(node, ast.Assign | ast.AnnAssign) and _is_add(node.value):
                pytest.fail(f"{where} binds .add to a name: call it as ctx.add so that severity= can be read")
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Call) and _is_getattr_add(node.func):
                pytest.fail(f"{where} calls getattr(..., 'add'): call it as ctx.add so that severity= can be read")
            keywords = {keyword.arg for keyword in node.keywords}
            is_add = isinstance(node.func, ast.Attribute) and node.func.attr == "add"
            if is_add and None in keywords:
                pytest.fail(f"{where} splats ** into .add: pass severity= by name so that it can be read")
            if "severity" not in keywords:
                continue
            code = node.args[0] if node.args else None
            if not (is_add and isinstance(code, ast.Constant) and isinstance(code.value, str)):
                pytest.fail(f"{where} passes severity= other than as <x>.add('RULE', ...): it cannot be checked")
            found.add(code.value)
    return found


def _is_add(node: ast.AST | None) -> bool:
    return (isinstance(node, ast.Attribute) and node.attr == "add") or (
        isinstance(node, ast.Call) and _is_getattr_add(node)
    )


def _is_getattr_add(node: ast.Call) -> bool:
    return (
        isinstance(node.func, ast.Name)
        and node.func.id == "getattr"
        and len(node.args) > 1
        and isinstance(node.args[1], ast.Constant)
        and node.args[1].value == "add"
    )


def test_the_direct_add_calls_that_pass_a_severity_are_the_rules_that_grade_each_finding() -> None:
    """A branch that reports another severity for an input that no case reaches is invisible to the emitted check."""
    assert _rules_that_pass_a_severity() == set(PER_FINDING)
