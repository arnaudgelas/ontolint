"""The subject contract: every rule says what its findings are about, so identity never needs the message.

A baseline matches a finding by its rule, focus and subject (``Finding.subject``), not by its message, so a
rule that could report two problems about one focus and leaves them the same subject would let one baselined
problem hide the other. Three layers keep that from happening:

* statically, every ``ctx.add`` in ``src/ontolint/rules`` passes ``subject=`` when its message is computed,
  its rule code is not a literal, or its rule code has more than one add site (``subject=()`` is the explicit
  statement "at most one finding per focus");
* on the corpus (every graph case of ``tests/rule_cases``, every Turtle fixture, and every Turtle fixture validated
  against each shapes fixture, ``*shapes*.ttl``, of its directory or one above it, as ``--shapes`` does; all rules
  selected), no two findings of one run share a rule, focus and subject, but for :data:`KNOWN_SHARED`;
* the same over random graphs (Hypothesis).

One shared identity is known and kept (#375, maintainer decision of 2026-12-24: accept the limit and document it):
the results of a SHACL ``sh:sparql`` constraint on one focus that agree on path and value, such as those of a ``SELECT``
that binds neither ``?value`` nor ``?path``, are told apart by their message only, which the subject never holds.  It
is pinned by name, so a change that tells them apart, or that makes more findings collide, fails here.
"""

from __future__ import annotations

import ast
import json
import re
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis_strategies import budget, roundtrip_triple_lists
from hypothesis_strategies import build_graph as build
from rdflib import Graph
from rule_cases import load_cases
from rule_harness import graph

from ontolint import Linter, main
from ontolint.models import Finding
from ontolint.rules.registry import default_registry

ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "src" / "ontolint" / "rules"
FIXTURES = ROOT / "tests" / "fixtures"
ALL_RULES = [spec.rule_id for spec in default_registry().all()]


# --- static: every add site states its subject -------------------------------------------------------


def _add_calls(tree: ast.AST) -> Iterator[ast.Call]:
    """``ctx.add(code, focus, message, ...)``: the only ``add`` with three positional arguments in the rules."""
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if node.func.attr == "add" and len(node.args) >= 3:  # noqa: PLR2004 -- code, focus, message
            yield node


def subject_violations(sources: dict[str, str]) -> list[str]:
    """``file:line`` of every add site that must pass ``subject=`` and does not, with the reason."""
    calls = [(name, call) for name, text in sorted(sources.items()) for call in _add_calls(ast.parse(text))]
    sites = Counter(c.args[0].value for _name, c in calls if isinstance(c.args[0], ast.Constant))
    problems: list[str] = []
    for name, call in calls:
        if any(keyword.arg == "subject" for keyword in call.keywords):
            continue
        code, message = call.args[0], call.args[2]
        if not isinstance(code, ast.Constant):
            reason = "its rule code is computed"
        elif not (isinstance(message, ast.Constant) and isinstance(message.value, str)):
            reason = "its message is computed"
        elif sites[code.value] > 1:
            reason = f"{code.value!s} has {sites[code.value]} add sites"
        else:
            continue
        problems.append(f"{name}:{call.lineno}: pass subject= ({reason})")
    return problems


def _rule_sources() -> dict[str, str]:
    return {path.name: path.read_text(encoding="utf-8") for path in sorted(RULES.glob("*.py"))}


def test_every_add_site_that_needs_a_subject_states_one() -> None:
    assert subject_violations(_rule_sources()) == []


def test_the_contract_finds_the_add_sites_of_the_rules() -> None:
    calls = [call for text in _rule_sources().values() for call in _add_calls(ast.parse(text))]
    assert len(calls) > 200  # noqa: PLR2004 -- a broken walker would pass vacuously
    assert all(any(k.arg == "subject" for k in c.keywords) for c in calls if not isinstance(c.args[2], ast.Constant))


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        ('def run(ctx):\n    ctx.add("X001", f, f"m {x}")\n', "its message is computed"),
        ('def run(ctx):\n    ctx.add(code, f, "m")\n', "its rule code is computed"),
        ('def run(ctx):\n    ctx.add("X001", f, "m")\n    ctx.add("X001", g, "n", subject=())\n', "X001 has 2"),
    ],
)
def test_the_contract_names_the_file_line_and_reason(source: str, reason: str) -> None:
    (problem,) = subject_violations({"x.py": source})
    assert problem.startswith("x.py:2: pass subject=")
    assert reason in problem


def test_the_contract_accepts_an_explicit_subject_and_a_lone_constant_message() -> None:
    lone = 'def run(ctx):\n    ctx.add("X001", f, "m")\n    ctx.add("X002", f, f"{m}", subject=())\n'
    assert subject_violations({"x.py": lone}) == []


def test_removing_one_subject_from_a_rule_module_is_caught_with_its_line() -> None:
    source = (RULES / "obo.py").read_text(encoding="utf-8")
    edited = re.sub(r",?\s*subject=\(OWL\.versionIRI, version\),?", "", source, count=1)
    assert edited != source
    (problem,) = subject_violations({"obo.py": edited})
    assert problem.startswith("obo.py:")
    assert problem.endswith("(its message is computed)")


# --- run time: no two findings of one run share an identity -------------------------------------------


def _shared(findings: tuple[Finding, ...]) -> list[tuple[str, str, tuple[str, ...]]]:
    identities = Counter((f.rule, f.focus, f.subject) for f in findings)
    return sorted(key for key, count in identities.items() if count > 1)


TODO_SHAPE = "https://example.test/obs#TodoShape"
SPARQL_COMPONENT = "http://www.w3.org/ns/shacl#SPARQLConstraintComponent"
FOCUS_A = "https://example.test/obs#A"
# The two results of ``TodoShape`` on ``ex:A`` (one per ``TODO`` comment): its SELECT binds neither ``?value`` nor
# ``?path``, so pySHACL reports the focus as the value and no path, and both have one subject (#375).  The last part is
# the content-stable id of the ``sh:sparql`` blank node.
TODO_KEY = ("SHACL001", FOCUS_A, (TODO_SHAPE, SPARQL_COMPONENT, "", FOCUS_A, "_:338bc62520b4"))
KNOWN_SHARED: dict[str, list[tuple[str, str, tuple[str, ...]]]] = {
    "tests/fixtures/reports/inputs/shared_identity.ttl --shapes shared_identity_shapes.ttl": [TODO_KEY],
    "tests/fixtures/sarif_observation/handoff-two.ttl --shapes handoff-shapes.ttl": [TODO_KEY],
}


def _turtle(path: Path) -> Graph | None:
    try:
        return Graph().parse(path, format="turtle")
    except Exception:  # noqa: BLE001 -- fixtures of malformed input are not graphs to lint
        return None


def _shapes_corpus() -> Iterator[tuple[str, Graph, Graph | None, dict[str, object]]]:
    """Every Turtle fixture of a shapes fixture's directory, or of one below it, validated against those shapes."""
    for shapes_path in sorted(FIXTURES.rglob("*shapes*.ttl")):
        if (shapes := _turtle(shapes_path)) is None:
            continue
        for path in sorted(shapes_path.parent.rglob("*.ttl")):
            if "shapes" not in path.name and (data := _turtle(path)) is not None:
                yield f"{path.relative_to(ROOT)} --shapes {shapes_path.name}", data, shapes, {}


def _corpus() -> Iterator[tuple[str, Graph, Graph | None, dict[str, object]]]:
    for rule_id, cases in sorted(load_cases().items()):
        for case in (*cases.positive, *cases.negative):
            if case.probe is not None:
                continue
            data = case.build() if case.build is not None else graph(case.turtle)
            shapes = graph(case.shapes) if case.shapes is not None else None
            yield f"{rule_id}:{case.name}", data, shapes, dict(case.options)
    for path in sorted(FIXTURES.rglob("*.ttl")):
        if (parsed := _turtle(path)) is not None:
            yield str(path.relative_to(ROOT)), parsed, None, {}
    yield from _shapes_corpus()


@pytest.mark.slow
def test_no_two_findings_of_a_corpus_run_share_rule_focus_and_subject() -> None:
    shared: dict[str, list[tuple[str, str, tuple[str, ...]]]] = {}
    runs = validated = shacl_findings = 0
    for label, data, shapes, options in _corpus():
        try:
            findings = Linter(data, shapes, **options).execute(ALL_RULES).findings  # type: ignore[arg-type]
        except Exception:  # noqa: BLE001,S112 -- hostile cases are checked for crashes elsewhere
            continue
        runs += 1
        validated += "--shapes" in label
        shacl_findings += sum(f.rule == "SHACL001" for f in findings)
        if found := _shared(findings):
            shared[label] = found
    assert runs > 1000  # noqa: PLR2004 -- the corpus was found and linted
    assert validated > 100  # noqa: PLR2004 -- the shapes fixtures were found and validated against
    assert shacl_findings >= 10  # noqa: PLR2004 -- ... and SHACL001 reported on them
    assert shared == KNOWN_SHARED


@pytest.mark.slow
@budget(0.3)
@given(roundtrip_triple_lists())
def test_no_two_findings_of_a_random_graph_share_rule_focus_and_subject(triples: list) -> None:
    findings = Linter(build(triples)).execute(ALL_RULES).findings
    assert _shared(findings) == []


# --- SHACL001: the known shared identity and the way out of it (#375) ---------------------------------------

TODO_DATA = """@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> . @prefix ex: <https://example.test/obs#> .
ex:A rdfs:comment "TODO m", "TODO b" ; rdfs:label "TODO l" .
"""
TODO_SHAPES = """@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> . @prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix ex: <https://example.test/obs#> .
ex:TodoShape a sh:NodeShape ; sh:targetSubjectsOf rdfs:comment ; sh:sparql %(constraint)s .
%(constraint)s sh:message "%(message)s" ; sh:select \"\"\"
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
    SELECT %(select)s WHERE { %(where)s FILTER(STRSTARTS(STR(?note), "TODO")) } \"\"\" .
"""
COMMENTS = "$this rdfs:comment ?note ."
PREDICATES = "$this ?path ?note . FILTER(?path IN (rdfs:comment, rdfs:label))"
# How each SELECT spells its results, and how many identities the two comments (and, by ``?path``, the label) get.
SELECTS = {
    "neither ?value nor ?path (#375)": ("$this ?note", COMMENTS, 2, 1),
    "?value, the note": ("$this ?note (?note AS ?value)", COMMENTS, 2, 2),
    "?path, one for every result": ("$this ?note (rdfs:comment AS ?path)", COMMENTS, 2, 1),
    "?path, one per predicate": ("$this ?note ?path", PREDICATES, 3, 2),
}


def _todo_shapes(select: str, where: str, message: str = "{?note}", constraint: str = "_:todo") -> str:
    return TODO_SHAPES % {"select": select, "where": where, "message": message, "constraint": constraint}


@pytest.mark.parametrize(("select", "where", "results", "identities"), SELECTS.values(), ids=list(SELECTS))
def test_a_sparql_constraint_tells_its_results_apart_only_by_the_value_or_path_it_binds(
    select: str, where: str, results: int, identities: int
) -> None:
    """The workaround the SHACL001 page gives: bind ``?value`` to what tells the results apart.  A ``?path`` tells
    apart only results whose paths differ: the two comments still share one identity beside the label's."""
    findings = Linter(graph(TODO_DATA), graph(_todo_shapes(select, where))).execute(["SHACL001"]).findings
    assert len(findings) == results
    assert len({(f.focus, f.subject) for f in findings}) == identities
    assert len({f.message for f in findings}) == results, "the message tells every result apart"


def _lint(tmp_path: Path, shapes: str, *argv: str) -> list[str]:
    (tmp_path / "data.ttl").write_text(TODO_DATA, encoding="utf-8")
    (tmp_path / "shapes.ttl").write_text(shapes, encoding="utf-8")
    report = tmp_path / "report.json"
    common = [str(tmp_path / "data.ttl"), "--shapes", str(tmp_path / "shapes.ttl"), "--select", "SHACL001"]
    main([*common, "--format", "json", "--output", str(report), *argv])
    return sorted(f["message"] for f in json.loads(report.read_text(encoding="utf-8"))["findings"])


@pytest.mark.parametrize(
    ("select", "constraint", "reopened"),
    [
        ("$this ?note", "ex:TodoConstraint", 2),
        ("$this ?note (?note AS ?value)", "ex:TodoConstraint", 0),
        ("$this ?note (?note AS ?value)", "_:todo", 2),
    ],
    ids=["shared identity", "?value bound", "?value bound, blank constraint"],
)
def test_rewording_the_message_reopens_the_results_of_a_shared_identity(
    tmp_path: Path, select: str, constraint: str, reopened: int
) -> None:
    """A baseline matches results that share an identity by their version 1 fingerprint (rule, focus, message) only,
    so a reworded ``sh:message`` reopens them; bound to ``?value``, each has an identity that the rewording keeps, as
    long as the constraint is an IRI: a blank one is named by its content, its message included."""
    baseline_file = str(tmp_path / "baseline.json")
    shapes = _todo_shapes(select, COMMENTS, constraint=constraint)
    assert len(_lint(tmp_path, shapes, "--write-baseline", baseline_file)) == 2  # noqa: PLR2004
    assert _lint(tmp_path, shapes, "--baseline", baseline_file) == []
    reworded = _todo_shapes(select, COMMENTS, "Note: {?note}", constraint)
    assert len(_lint(tmp_path, reworded, "--baseline", baseline_file)) == reopened
