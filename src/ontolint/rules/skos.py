"""SKOS concept-scheme rules: SKOS001-SKOS006.

All rules read asserted triples only.  "Integrity condition Sn" refers to the SKOS Reference (W3C
Recommendation, 18 August 2009).  A concept is an owned resource explicitly typed ``skos:Concept`` (no
subclass typing, ``RuleContext.concepts``).  Specifications:

* **SKOS001.** Scope: every resource with a ``skos:prefLabel`` that is an owned IRI or a blank node (the subjects
  SKOS002 reads), the owned concepts (``ctx.concepts``) among them.  Condition: two or more distinct literal values
  of ``skos:prefLabel`` share a language tag.  Tags compare case-insensitively (``@en`` and ``@EN`` are one tag, as
  in RDF 1.1), and untagged labels (plain or ``xsd:string``) form one group reported as ``und``; an explicit
  ``@und`` tag joins that group.  Literals are compared as RDF 1.1 terms: ``"a"`` equals ``"a"^^xsd:string``, and
  ``"a"@en`` equals ``"a"@EN``, so a repeated label is not counted twice.  Other datatypes count as untagged labels
  (SKOS013 reports them).  Exclusions: non-literal values; IRIs that are not owned (a concept or a scheme of another
  vocabulary); a sub-property of ``skos:prefLabel`` (not entailed).  A deprecated resource is checked.  One finding
  per resource and language.  LEX003 reports the owned declared terms among them (a concept, a scheme, an unordered
  collection, a class) as a warning.  Severity: error for a concept; warning for any other resource (a scheme, a
  collection, a class, a resource of another type, an untyped resource, a blank node, a resource typed with a
  subclass of ``skos:Concept``), through the per-finding severity (D2), decided by the maintainer on 2026-12-24
  (#281): S14 binds them all, but reporting them at error would fail ``--fail-on error`` on files it passed, for a
  benefit the counts of #195 and #282 did not measure (17 vocabularies, 6,100 labelled non-concepts, none with a
  pair).  The error is kept to the resources the rule read before #281, the concepts of this module, so a blank
  node typed ``skos:Concept`` is a warning too: it is not a concept for any SKOS rule (SKOS004 and SKOS005 do not
  read it either), and an error would fail ``--fail-on error`` on a file that passed.  ``severity_overrides``
  replaces both severities: it cannot keep the concepts at error and lower the others.
  Confidence certain, category deterministic: the triples violate integrity condition S14 ("A resource has no more
  than one value of skos:prefLabel per language tag").  Fixtures: tests/test_skos_specification.py,
  tests/test_spec_skos_errors.py and tests/fixtures/skos_nonconcept_preflabels.ttl.
* **SKOS002.** Scope: the owned concepts plus every resource that is the subject of
  ``skos:prefLabel``, ``skos:altLabel`` or ``skos:hiddenLabel`` and is either an owned IRI or a blank
  node.  Condition: the same literal is a value of two or three of those properties of one resource.
  Literals compare as RDF 1.1 terms: lexical form and language tag (case-insensitively) must both match,
  ``"a"`` equals ``"a"^^xsd:string``, but ``"a"`` and ``"a"@en`` differ.  Case and whitespace are not
  folded (LEX015 folds them for an ``altLabel``, never for a ``hiddenLabel`` (#341), and reports only the pairs
  that involve ``rdfs:label`` or ``skos:prefLabel``, so an ``altLabel`` and a ``hiddenLabel`` that differ
  only in case are reported by no rule: decided in #155).  Exclusions: same text with a different language tag;
  non-owned IRIs; sub-properties of the label properties (not entailed).  A deprecated resource is checked.  One
  finding per resource and literal.  Severity error, confidence certain, category deterministic: the
  triples violate integrity condition S13 (the three label properties are pairwise disjoint).
  Fixtures: tests/test_skos_specification.py and tests/test_spec_skos_errors.py.
* **SKOS003.** Scope: the concepts.  Condition: a strongly connected component of the graph of asserted
  ``skos:broader`` edges between concepts that has two or more members or a member broader than itself.
  ``skos:narrower``, ``skos:broaderTransitive`` and the mapping properties are not read.  One finding per
  component, focused on its smallest IRI.  Severity info, confidence heuristic: the SKOS Reference states no
  integrity condition against a cycle of ``skos:broader`` (it only says ``skos:broaderTransitive`` is
  transitive), but a cycle makes the concepts equivalent in the closure, which is rarely meant.
  Fixtures: tests/test_skos_specification.py.
* **SKOS004.** Scope: the concepts.  Condition: no literal value under any label predicate
  (``rdfs:label``, ``skos:prefLabel``, a configured extra and what is below them, never ``altLabel`` or
  ``hiddenLabel``).  Exclusions: a concept with ``owl:deprecated true`` or a ``skos:historyNote``.  Severity
  info, confidence heuristic: the SKOS Reference makes ``skos:prefLabel`` optional, so this is a
  documentation convention.  Fixtures: tests/test_skos_specification.py.
* **SKOS005.** Scope: the concepts.  Condition: no asserted ``skos:inScheme`` triple with the concept as
  subject.  ``skos:topConceptOf`` and an inverse ``skos:hasTopConcept`` are not read, although the Reference
  makes them imply membership (SKOS015, SKOS011 and SKOS019 do read them: a known gap, counted in the
  pull request of this specification).  Severity warning, confidence heuristic: the Reference leaves
  scheme membership optional (convention).  Fixtures: tests/test_skos_specification.py.
* **SKOS006.** Scope: any subject of an asserted ``skos:topConceptOf`` (owned or not, a blank node too).
  Condition: the subject also has an asserted ``skos:broader`` value.  An inverse ``skos:hasTopConcept``
  on the scheme and an inverse ``skos:narrower`` are not read.  One finding per concept and scheme.
  Severity info, confidence heuristic: a top concept is by convention one without a broader concept
  (convention; the Reference states no integrity condition).  Fixtures:
  tests/test_skos_specification.py.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from rdflib import Literal, URIRef
from rdflib.namespace import OWL, SKOS, XSD
from rdflib.term import Node

from ontolint.catalogue import category_of
from ontolint.graph import strongly_connected_components
from ontolint.models import RuleBackend, RuleScope, RuleSpec, Severity

from .support import directed_edges, quoted_text, value_text

if TYPE_CHECKING:
    from .runtime import RuleContext


SPECS: tuple[RuleSpec, ...] = (
    RuleSpec(
        "SKOS001",
        "SKOS",
        "Multiple preferred labels in one language",
        Severity.ERROR,
        "Keep only one skos:prefLabel per language tag for a given resource.",
        category_of("SKOS001"),
        RuleBackend.RDFLIB,
        RuleScope.TERM,
        "skos",
    ),
    RuleSpec(
        "SKOS002",
        "SKOS",
        "Same literal in disjoint SKOS label properties",
        Severity.ERROR,
        "Do not reuse the same literal across prefLabel, altLabel and hiddenLabel of one resource.",
        category_of("SKOS002"),
        RuleBackend.RDFLIB,
        RuleScope.TERM,
        "skos",
    ),
    RuleSpec(
        "SKOS003",
        "SKOS",
        "Cycle in skos:broader hierarchy",
        Severity.INFO,
        "Inspect hierarchical cycles; SKOS does not universally prohibit them.",
        category_of("SKOS003"),
        RuleBackend.RDFLIB,
        RuleScope.VOCABULARY,
        "skos",
    ),
    RuleSpec(
        "SKOS004",
        "SKOS",
        "Concept without preferred label",
        Severity.INFO,
        "Give a concept a preferred label in your supported language(s).",
        category_of("SKOS004"),
        RuleBackend.RDFLIB,
        RuleScope.TERM,
        "skos",
    ),
    RuleSpec(
        "SKOS005",
        "SKOS",
        "Concept not in a concept scheme",
        Severity.WARNING,
        "Use skos:Concept with skos:inScheme and an appropriate scheme policy.",
        category_of("SKOS005"),
        RuleBackend.RDFLIB,
        RuleScope.TERM,
        "skos",
    ),
    RuleSpec(
        "SKOS006",
        "SKOS",
        "Top concept with a broader concept",
        Severity.INFO,
        "Review whether a scheme top concept should also have a broader concept.",
        category_of("SKOS006"),
        RuleBackend.RDFLIB,
        RuleScope.TERM,
        "skos",
    ),
)


def run(ctx: RuleContext) -> None:
    """Run all SKOS rules."""
    _concept_labels(ctx)
    _label_overlaps(ctx)
    _broader_cycles(ctx)
    _top_concepts(ctx)


def _concept_labels(ctx: RuleContext) -> None:
    g = ctx.g
    for c in ctx.concepts:
        if not _preferred_labels(ctx, c, None) and _needs_label(ctx, c):
            ctx.add("SKOS004", c, "Concept has no skos:prefLabel.")
        if (c, SKOS.inScheme, None) not in g:
            ctx.add("SKOS005", c, "Concept is not explicitly in a scheme.")
    # S14 binds any resource (#281): a scheme, a collection, a class, a blank node or an untyped resource is reported
    # too, at warning, so that widening the rule fails no build that ``--fail-on error`` passed.
    others = {s for s in g.subjects(SKOS.prefLabel, None) if not isinstance(s, URIRef) or ctx.local(s)}
    for resource in sorted(others - ctx.concepts, key=str):
        _preferred_labels(ctx, resource, "warning")


def _preferred_labels(ctx: RuleContext, resource: Node, severity: str | None) -> bool:
    """Report SKOS001 once per language with several preferred labels; return whether ``resource`` has a literal one.

    ``severity`` is ``None`` for a concept (the rule's error) and ``"warning"`` for any other resource.
    """
    # Language tags compare case-insensitively (RDF 1.1, BCP 47); an untagged label is in "und".
    by_lang: defaultdict[str, set[Literal]] = defaultdict(set)
    spellings: defaultdict[str, set[str]] = defaultdict(set)
    for label in ctx.g.objects(resource, SKOS.prefLabel):
        if isinstance(label, Literal):
            tag = label.language or "und"
            by_lang[tag.lower()].add(_plain(label))
            spellings[tag.lower()].add(tag)
    for language, labels in by_lang.items():
        if len(labels) > 1:
            # A tag written one way is reported as written; mixed spellings are reported in lower case.
            tags = spellings[language]
            shown = next(iter(tags)) if len(tags) == 1 else language
            ctx.add(
                "SKOS001",
                resource,
                f"{len(labels)} prefLabels in language {shown}.",
                confidence="certain",
                subject=(language,),
                severity=severity,
            )
    return bool(by_lang)


def _plain[T: Node](node: T) -> T | Literal:
    """``node`` with an ``xsd:string`` datatype dropped: in RDF 1.1 ``"a"`` and ``"a"^^xsd:string`` are one literal."""
    if isinstance(node, Literal) and node.datatype == XSD.string:
        return Literal(str(node))
    return node


def _needs_label(ctx: RuleContext, concept: URIRef) -> bool:
    """Return whether an unlabelled concept is a defect: retired concepts and rdfs:label users are exempt."""
    g = ctx.g
    if (concept, OWL.deprecated, Literal(True)) in g or (concept, SKOS.historyNote, None) in g:
        return False
    return not any(isinstance(o, Literal) for p in ctx.labels for o in g.objects(concept, p))


def _label_overlaps(ctx: RuleContext) -> None:
    properties = (SKOS.prefLabel, SKOS.altLabel, SKOS.hiddenLabel)
    labelled_resources: set[Node] = set(ctx.concepts)
    for p in properties:
        labelled_resources.update(s for s in ctx.g.subjects(p, None) if not isinstance(s, URIRef) or ctx.local(s))
    for resource in sorted(labelled_resources, key=str):
        holders: defaultdict[Node, list[str]] = defaultdict(list)
        for p in properties:
            for value in {_plain(o) for o in ctx.g.objects(resource, p)}:
                holders[value].append("skos:" + p.removeprefix(str(SKOS)))
        for value, names in sorted(
            holders.items(), key=lambda item: (str(item[0]), str(getattr(item[0], "language", "")))
        ):
            if len(names) > 1:
                language = getattr(value, "language", None) or "no language"
                ctx.add(
                    "SKOS002",
                    resource,
                    f"Literal {quoted_text(value, 60)} ({language}) appears in {' and '.join(names)}.",
                    confidence="certain",
                    subject=(value,),
                )


def _broader_cycles(ctx: RuleContext) -> None:
    broader_edges = directed_edges(ctx.g, SKOS.broader, ctx.concepts)
    for component in strongly_connected_components(ctx.concepts, broader_edges):
        if len(component) > 1 or any((c, c) in broader_edges for c in component):
            ctx.add(
                "SKOS003",
                sorted(component, key=str)[0],
                "SKOS broader cycle: " + ", ".join(map(str, sorted(component, key=str))),
                subject=(),
            )


def _top_concepts(ctx: RuleContext) -> None:
    for concept, scheme in ctx.g.subject_objects(SKOS.topConceptOf):
        if (concept, SKOS.broader, None) in ctx.g:
            ctx.add(
                "SKOS006",
                concept,
                f"Top concept of {value_text(scheme)} also has an asserted broader concept.",
                subject=(scheme,),
            )
