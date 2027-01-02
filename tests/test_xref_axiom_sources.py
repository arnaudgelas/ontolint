"""OBO015 and OBO016 on a malformed ``owl:Axiom`` with several ``owl:annotatedSource`` terms (issue #382).

OWL 2 gives an annotated axiom one source.  An axiom with *n* sources and *n* values is about 3 *n* triples, so a
finding per source and value would be quadratic in the input: the two rules report each value once.
"""

from __future__ import annotations

from collections.abc import Iterable

import pytest
from rdflib import Graph
from rdflib.term import Node

from ontolint import engine
from ontolint.models import Finding
from ontolint.policy import Policy
from ontolint.rules import obo
from ontolint.rules.runtime import RuleContext

EX = "http://example.org/"
PREFIXES = (
    f"@prefix ex: <{EX}> . @prefix owl: <http://www.w3.org/2002/07/owl#> . "
    "@prefix oio: <http://www.geneontology.org/formats/oboInOwl#> . "
)
CLASSES = "ex:A a owl:Class . ex:B a owl:Class . ex:C a owl:Class . ex:D a owl:Class . "
RULES = pytest.mark.parametrize(("rule", "value"), [("OBO015", "no curie"), ("OBO016", "http://example.org/x")])


def _context(turtle: str) -> RuleContext:
    return engine.build_context(Graph().parse(data=PREFIXES + turtle, format="turtle"), None, Policy())


def _findings(rule: str, turtle: str) -> tuple[Finding, ...]:
    return engine.execute(_context(turtle), [rule]).findings


def _axiom(sources: Iterable[str], value: str) -> str:
    return f'[] a owl:Axiom ; owl:annotatedSource {", ".join(sources)} ; oio:hasDbXref "{value}" . '


def _plain(rule: str, value: str) -> str:
    """The message on well-formed input, as released before issue #382."""
    what = "is not a PREFIX:local CURIE." if rule == "OBO015" else "is a URL or an IRI, not a PREFIX:local CURIE."
    return f"Database cross-reference {value!r} (oboInOwl:hasDbXref) {what}"


@RULES
def test_a_value_on_a_many_source_axiom_is_reported_once_on_the_first_term(rule: str, value: str) -> None:
    """Sources out of scope (ex:0 is no term and sorts first) are neither the focus nor counted."""
    findings = _findings(rule, CLASSES + _axiom(["ex:C", "ex:A", "ex:B", "ex:0"], value))

    assert [(f.focus, f.message) for f in findings] == [
        (EX + "A", _plain(rule, value) + " Its owl:Axiom has 2 other owl:annotatedSource terms, not reported apart.")
    ]


@RULES
def test_the_message_says_one_other_source_in_the_singular(rule: str, value: str) -> None:
    (finding,) = _findings(rule, CLASSES + _axiom(["ex:A", "ex:B"], value))

    assert finding.message.endswith(" Its owl:Axiom has 1 other owl:annotatedSource term, not reported apart.")


@RULES
def test_an_axiom_with_one_term_as_source_keeps_its_finding_and_message(rule: str, value: str) -> None:
    """Also when another source is no term of the ontology, and when the term carries the value itself."""
    on_term = f'ex:B oio:hasDbXref "{value}" . ' + _axiom(["ex:B"], value)
    findings = _findings(rule, CLASSES + _axiom(["ex:A"], value) + on_term + _axiom(["ex:C", "ex:0"], value))

    assert [(f.focus, f.message) for f in findings] == [(EX + name, _plain(rule, value)) for name in "ABC"]


@RULES
def test_one_term_and_value_is_one_finding_whatever_holds_it(rule: str, value: str) -> None:
    """Two findings of one identity would hide each other in a baseline.  The axiom with most sources is described."""
    holders = [
        f'ex:A oio:hasDbXref "{value}" . ',
        _axiom(["ex:A"], value),
        _axiom(["ex:A", "ex:B", "ex:C"], value),
        _axiom(["ex:A", "ex:D"], value),
    ]
    for turtle in ("".join(holders), "".join(reversed(holders))):
        findings = _findings(rule, CLASSES + turtle)

        assert [f.focus for f in findings] == [EX + "A"]
        assert findings[0].message.endswith("has 2 other owl:annotatedSource terms, not reported apart.")


@RULES
def test_values_that_read_the_same_in_the_message_stay_one_finding(rule: str, value: str) -> None:
    """A text with and without a language was one finding; the note of one of them must not split it in two."""
    findings = _findings(rule, CLASSES + f'ex:A oio:hasDbXref "{value}"@en . ' + _axiom(["ex:A", "ex:B"], value))

    assert [(f.focus, f.subject[-1]) for f in findings] == [(EX + "A", f'"{value}"')]


@RULES
def test_findings_and_source_reads_are_bounded_by_the_triples(
    rule: str, value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """300 sources and 300 values (902 triples) gave 90,000 findings and read the sources 300 times."""
    size = 300
    triples = (
        f'ex:C{i} a owl:Class . _:ax owl:annotatedSource ex:C{i} ; oio:hasDbXref "{value}-{i}", "{value}{i}" . '
        for i in range(size)
    )
    ctx = _context("_:ax a owl:Axiom . " + "".join(triples))
    reads: list[Node] = []
    real = obo._xref_foci

    def counted(holder: Node, *rest: object) -> object:
        reads.append(holder)
        return real(holder, *rest)  # type: ignore[arg-type]

    monkeypatch.setattr(obo, "_xref_foci", counted)
    obo.run(ctx)

    findings = [f for f in ctx.findings if f.rule == rule]
    assert len(findings) == 2 * size
    assert {f.focus for f in findings} == {EX + "C0"}
    assert len(reads) == 1  # one holder, and only this rule has an offending value on it
