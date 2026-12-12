"""OWL class-expression, restriction and individual-assertion rules: OWL031-OWL045.

Every rule is purely graph-local and sound without a reasoner: each reports a structural defect or a direct
contradiction visible in the asserted triples (no entailment is materialised, so nothing is inferred through
``rdfs:subClassOf`` chains, equivalences or imports that are not in the graph). Scope is the whole graph: ownership
(``ctx.local``) is not consulted, so imported or borrowed axioms present in the graph are checked too. "Restriction"
below means a subject with an asserted ``rdf:type owl:Restriction``; a restriction-shaped node without that type is
not judged. RDF lists are read with :func:`~.support.list_items`: a list is *malformed* when its head is neither
``rdf:nil`` nor a node with exactly one ``rdf:first`` and one ``rdf:rest`` (this includes literal and plain-IRI
heads), when it is cyclic, or when it exceeds a million cells; list cells may be IRIs. Every finding is certain. A
blank-node focus is printed as its stable content-based identity. Terms in messages print as IRIs, ``_:`` stable
ids, or literals in one-line N-Triples (``"-1"^^<http://www.w3.org/2001/XMLSchema#integer>``, ``"x"@en``; a line
break is escaped), never as Python reprs. Section and table numbers and quoted phrases of the cited specifications
were not independently verified (issues #182 and #247). The specifications:

* **OWL031.** For every subject of ``owl:unionOf``, ``owl:intersectionOf``, ``owl:oneOf`` or
  ``owl:disjointUnionOf`` (named or anonymous, class or data range), one finding per subject,
  operator and kind (a malformed list, or the empty list ``()``, ``rdf:nil``), focused on that subject: two
  malformed triples of one operator on one subject give one finding.  Error:
  OWL 2 requires at least two operands for unions, intersections and disjoint unions and at least one
  for enumerations (Structural Specification sections 8, 7 and 9.1.4), so the triple does not map to
  an OWL 2 DL expression or axiom.  A one-member list is OWL032's.
* **OWL032.** An ``owl:unionOf``, ``owl:intersectionOf`` or ``owl:disjointUnionOf`` whose well-formed
  list has exactly one member, focused on the subject; the message names the operand.  ``owl:oneOf``
  with one member is a valid enumeration and is not reported.  Warning: the expression means its operand
  (a one-member disjoint union only makes the class equivalent to it), so it is redundant rather than
  wrong, but it is outside the OWL 2 DL grammar, which requires two operands (SS 8.1 and 9.1.4); OWL033's
  repeated operand, harmless too, is a warning.
* **OWL033.** An ``owl:unionOf``, ``owl:intersectionOf``, ``owl:oneOf`` or ``owl:disjointUnionOf`` whose
  well-formed, non-empty list holds the same RDF term twice (RDF term equality: ``"1"`` and ``"1"^^xsd:integer``
  differ, ``"x"`` and ``"x"^^xsd:string`` are one; structurally equal blank-node expressions are not compared), one
  finding per list, focused on the subject. Warning: in a union, intersection or enumeration the repeat is
  semantically harmless but usually a copy-paste slip where another operand was meant; in a disjoint union it is a
  defect either way, as read as a set it may leave one operand (SS 9.1.4 needs two) and read as a list it makes the
  repeated class disjoint with itself, so empty.
* **OWL034.** A restriction with neither ``owl:onProperty`` nor ``owl:onProperties``; with more than
  one ``owl:onProperty`` value; with both ``owl:onProperty`` and ``owl:onProperties``; with more than
  one ``owl:onProperties`` value; or (one finding per value) whose ``owl:onProperty`` is a literal.
  A blank-node property (an ``owl:inverseOf`` expression) is accepted, one ``owl:onProperties``
  alone satisfies the rule and its list is not checked, and an IRI property is not checked against
  the property declarations.  The focus is the restriction; when it belongs to a named term (see
  :func:`~.support.owning_term`) the message starts with that term and the restricted IRIs, as for
  every restriction rule up to OWL040.  Error: the RDF mapping (section 3.2) parses a restriction
  only with exactly one property, so it is not an OWL 2 class expression.
* **OWL035.** A restriction with none of ``owl:someValuesFrom``, ``owl:allValuesFrom``,
  ``owl:hasValue``, ``owl:hasSelf`` or the six (qualified) cardinality predicates, whatever their
  values (``owl:onClass`` or ``owl:onDataRange`` alone does not count); with two or more of them,
  counted as distinct triples (two values of one predicate count twice, and the message lists the
  predicates); and, one finding per value, an ``owl:hasSelf`` that is not an ``xsd:boolean`` literal
  whose value is true (``"1"^^xsd:boolean`` is true and is accepted; ``false``, a string, an integer
  and an IRI are not).  Invalid cardinality values are OWL036's; a restriction with a minimum above
  its maximum also gets OWL037's finding, a distinct defect.  Error: every restriction pattern of MAP
  Table 15 consumes exactly one constraint triple, and ``ObjectHasSelf`` is mapped from
  ``owl:hasSelf "true"^^xsd:boolean``, so the restriction does not map to any OWL 2 class
  expression.
* **OWL036.** For each of ``owl:minCardinality``, ``owl:maxCardinality``, ``owl:cardinality`` and their
  ``Qualified`` forms, one finding per value that is not a literal whose stripped lexical form is in
  the xsd:nonNegativeInteger lexical space (digits with an optional ``+``, or ``-`` before zeros);
  the literal's datatype is not checked.  Separately, one finding when a qualified cardinality is
  present without ``owl:onClass`` and without ``owl:onDataRange``, and one when it has more than one
  filler value over the two (both predicates, or two values of one; the message lists them).
  ``owl:onClass`` or ``owl:onDataRange`` next to an unqualified cardinality only is not judged.
  Error: a negative, fractional or non-literal cardinality, or a qualified cardinality without
  exactly one filler, has no OWL 2 mapping (MAP Table 15 consumes one ``owl:onClass`` or one
  ``owl:onDataRange`` triple).
* **OWL037.** Within one restriction and separately for the unqualified and the qualified predicates,
  the largest of the minimum and exact values exceeds the smallest of the maximum and exact values
  (so two different exact values also conflict); and, across the two groups, the largest qualified
  minimum or exact value exceeds the smallest unqualified maximum or exact value (``owl:maxCardinality
  0`` against ``owl:minQualifiedCardinality 1``).  Only valid values (as in OWL036) are compared; an
  unqualified minimum against a qualified maximum is no conflict, and bounds on different restrictions
  are not combined.  One restriction carrying two bounds is also OWL035's (several constraints).
  Error: no individual can satisfy the bounds (under the Direct Semantics the values that satisfy a
  qualified filler are among all the values, so they are at most as many), which is a contradiction
  in the asserted triples.
* **OWL038.** A restriction with ``owl:someValuesFrom owl:Nothing``, or with ``owl:onClass
  owl:Nothing`` and a valid ``owl:minQualifiedCardinality`` or ``owl:qualifiedCardinality`` above 0.
  ``owl:allValuesFrom owl:Nothing``, a 0 or maximum bound, and an unqualified cardinality next to
  ``owl:onClass owl:Nothing`` are not reported; a filler that is merely equivalent to ``owl:Nothing``
  is not inferred.  Error: under the Direct Semantics the restriction denotes the empty set, so a
  class that it describes or restricts is unsatisfiable.
* **OWL039.** A restriction with ``owl:allValuesFrom owl:Thing``, or with a valid
  ``owl:minCardinality`` or ``owl:minQualifiedCardinality`` of 0 (one finding each).  Exact or
  maximum 0 and ``owl:someValuesFrom owl:Thing`` are not vacuous.  Info: the restriction is
  equivalent to ``owl:Thing`` and adds nothing, which is redundant but not wrong.
* **OWL040.** For every IRI ``owl:onProperty`` value with an asserted ``rdf:type`` of exactly one of
  ``owl:ObjectProperty`` and ``owl:DatatypeProperty`` (undeclared, punned and blank-node properties
  and ``owl:onProperties`` are not judged).  On an object property: a literal ``owl:hasValue``; a
  ``owl:someValuesFrom``/``owl:allValuesFrom`` filler that is datatype-like (an IRI in the XSD
  namespace; ``rdfs:Literal``, ``rdf:langString``, ``rdf:PlainLiteral``, ``rdf:XMLLiteral``,
  ``rdf:HTML``, ``rdf:JSON``, ``owl:real`` or ``owl:rational``, the OWL 2 datatype map's, RDF 1.1's and
  JSON-LD 1.1's datatypes outside it, as OWL011 and OWL022 read them; or a node typed
  ``rdfs:Datatype``, even when it is also typed ``owl:Class``, as OWL022 exempts such a range; an untyped
  ``owl:onDatatype`` node is not, as MAP types every data range ``rdfs:Datatype``); any ``owl:onDataRange``.  On a
  datatype property: a non-literal ``owl:hasValue``; a filler that is class-like (``owl:Thing``,
  ``owl:Nothing``, an owned declared class, or a node typed ``owl:Class`` or ``owl:Restriction``) and
  not datatype-like; any ``owl:onClass``.  One finding per offending value; fillers of unknown kind
  are not judged.  Error: OWL 2 DL keeps the object and data property vocabularies apart, so the
  restriction has no OWL 2 DL mapping.
* **OWL041.** Treat each ``owl:complementOf`` triple with a non-literal object as an undirected edge
  (``A = not B`` iff ``B = not A``) and two-colour every connected component iteratively (no depth
  bound); one finding per component that contains an odd cycle, a self-loop included, focused on the
  first node of the walk, when it is scanned, that has an already coloured neighbour of its own colour.  The
  walk starts at the least node (a blank node sorts by its stable identity, never its label) and uses a
  stack, so it goes on with the greatest unvisited neighbour first: the triangle ``a``, ``b``, ``c`` is
  focused on ``c``, not ``a``.  Even cycles (``A = not B``, ``B = not A``)
  are consistent and not reported; ``owl:equivalentClass`` edges are not part of the graph.  Error, certain: an
  odd cycle entails ``X = not X`` for a class in it, which has no model, so the ontology is
  inconsistent under the Direct Semantics.
* **OWL042.** For each ``E owl:complementOf C`` with a non-literal ``C``: ``C rdfs:subClassOf E``
  ("subclass of its own complement"), and ``C owl:equivalentClass E`` asserted in either direction
  ("equivalent"), focused on ``C``; ``E`` may be named or anonymous.  ``E rdfs:subClassOf C`` (it
  makes ``C`` equal to ``owl:Thing``) and paths through intermediate classes are not reported.
  Error: ``C`` is unsatisfiable (subclass case) or the ontology is inconsistent (equivalence case).
* **OWL043.** For every ``owl:unionOf`` or ``owl:intersectionOf`` with a well-formed, non-empty list
  (one-member lists included): one finding per pair of members where one is asserted
  ``owl:complementOf`` the other, or, for an intersection only, ``owl:disjointWith`` the other (either
  direction); and a finding for a union containing ``owl:Thing`` or an intersection containing
  ``owl:Nothing``.  Disjointness from ``owl:AllDisjointClasses`` or ``owl:disjointUnionOf``, nested
  operands and ``owl:oneOf`` are not considered.  The focus is the owning named term of the expression
  and, when that term uses the expression directly, the message names where it is used (``in the
  rdfs:subClassOf of ex:C``); an expression nested in another (a union inside an intersection) is
  reported on the owning term without that clause.  Warning: the union is
  equivalent to ``owl:Thing`` or the intersection is unsatisfiable; this is valid OWL but almost
  always a modelling slip.  The two operands of a pair are written in lexical order, a blank node by its
  content-stable identity rather than a parser's label.  Disjoint classes linked by a subclass or equivalence
  axiom are OWL025's.
* **OWL044.** Build the ``owl:sameAs`` equivalence classes (union-find over all non-literal objects,
  so chains through blank nodes and through a shared individual count).  Report each ``a
  owl:differentFrom b`` (``b`` not a literal) whose ends are in one class, focused on ``a``, except a
  direct conflict (``a = b``, or ``owl:sameAs`` asserted between them in either direction), which is
  OWL026's.  Also report, on the axiom, each member of an ``owl:AllDifferent`` list
  (``owl:members`` or ``owl:distinctMembers``) that is in the same class as an earlier member of the list,
  including directly ``owl:sameAs`` members, naming the first member of that class in the list (a class
  of three members gives two findings, not three); repeated members and malformed lists are OWL045's.
  Error: ``owl:sameAs``
  is an equivalence relation, so the ontology is inconsistent under the Direct Semantics.
* **OWL045.** For each node typed ``owl:AllDifferent`` (member lists on ``owl:members`` or
  ``owl:distinctMembers``) or ``owl:AllDisjointClasses`` (``owl:members`` only), focused on the
  axiom: no member list; more than one; and per list, malformed, fewer than two members, or a
  repeated member; one finding per axiom and kind, so two malformed lists give one.
  ``owl:AllDisjointProperties`` and untyped nodes are not judged.  Error, as OWL031: an
  OWL 2 parser cannot map the axiom (RDF mapping section 3.2) and drops it, so the intended
  distinctness or disjointness silently disappears.  One severity covers the five kinds: the first four
  make a parser drop the axiom; a repeated member does not, but ``AllDifferent(a a)`` asserts ``a`` different
  from itself (an inconsistent ontology) and ``AllDisjointClasses(C C)`` makes ``C`` empty, so it is graded with them.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from typing import TYPE_CHECKING

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import OWL, RDFS, XSD
from rdflib.term import Node

from ontolint.catalogue import category_of
from ontolint.models import RuleBackend, RuleScope, RuleSpec, Severity

from .support import is_datatype_iri, list_items, owning_term, term_key, term_text, value_text

if TYPE_CHECKING:
    from .runtime import RuleContext


def _spec(rule_id: str, title: str, severity: Severity, suggestion: str) -> RuleSpec:
    return RuleSpec(
        rule_id,
        "OWL",
        title,
        severity,
        suggestion,
        category_of(rule_id),
        RuleBackend.RDFLIB,
        RuleScope.AXIOM,
        "owl_expressions",
    )


SPECS: tuple[RuleSpec, ...] = (
    _spec(
        "OWL031",
        "Malformed or empty class-expression list",
        Severity.ERROR,
        "Give owl:unionOf, owl:intersectionOf, owl:oneOf and owl:disjointUnionOf a well-formed, non-empty RDF list.",
    ),
    _spec(
        "OWL032",
        "Single-operand union, intersection or disjoint union",
        Severity.WARNING,
        "Replace an owl:unionOf or owl:intersectionOf with one operand by that operand.",
    ),
    _spec(
        "OWL033",
        "Duplicate operand in class-expression list",
        Severity.WARNING,
        "Remove the repeated member from the owl:unionOf, owl:intersectionOf or owl:oneOf list.",
    ),
    _spec(
        "OWL034",
        "Restriction with missing or invalid owl:onProperty",
        Severity.ERROR,
        "Give every owl:Restriction exactly one owl:onProperty (or owl:onProperties) pointing to a property.",
    ),
    _spec(
        "OWL035",
        "Restriction without exactly one valid constraint",
        Severity.ERROR,
        "Add an owl:someValuesFrom, owl:allValuesFrom, owl:hasValue, owl:hasSelf or cardinality constraint.",
    ),
    _spec(
        "OWL036",
        "Invalid cardinality restriction",
        Severity.ERROR,
        "Use a non-negative integer for cardinalities and add owl:onClass/owl:onDataRange to qualified ones.",
    ),
    _spec(
        "OWL037",
        "Minimum cardinality exceeds maximum cardinality",
        Severity.ERROR,
        "Make the lower cardinality bound at most the upper bound within one restriction.",
    ),
    _spec(
        "OWL038",
        "Existential restriction on owl:Nothing",
        Severity.ERROR,
        "Remove the restriction or use a satisfiable filler; no individual can be an instance of owl:Nothing.",
    ),
    _spec(
        "OWL039",
        "Vacuous restriction",
        Severity.INFO,
        "Remove a restriction that every individual satisfies (allValuesFrom owl:Thing, minimum cardinality 0).",
    ),
    _spec(
        "OWL040",
        "Restriction mixes object and datatype property kinds",
        Severity.ERROR,
        "Use class fillers and resources with object properties, and datatypes and literals with datatype properties.",
    ),
    _spec(
        "OWL041",
        "Contradictory owl:complementOf cycle",
        Severity.ERROR,
        "Break the odd-length owl:complementOf cycle; a class cannot be the complement of itself.",
    ),
    _spec(
        "OWL042",
        "Class subclass of or equivalent to its own complement",
        Severity.ERROR,
        "Remove the axiom relating a class to its own owl:complementOf expression.",
    ),
    _spec(
        "OWL043",
        "Contradictory or tautological operands in union or intersection",
        Severity.WARNING,
        "Review an intersection of complements/disjoint classes or a union of a class and its complement.",
    ),
    _spec(
        "OWL044",
        "Individuals identical through owl:sameAs chains but asserted different",
        Severity.ERROR,
        "Remove the conflicting owl:sameAs or owl:differentFrom assertion; nothing differs from itself.",
    ),
    _spec(
        "OWL045",
        "Malformed owl:AllDifferent or owl:AllDisjointClasses",
        Severity.ERROR,
        "Give the axiom one well-formed member list with at least two distinct members.",
    ),
)

_MAX_LIST = 1_000_000
_MIN_DISTINCT_MEMBERS = 2
# The xsd:nonNegativeInteger lexical space: an optional "+", or "-" before a zero, then digits.
_COUNT = re.compile(r"\+?[0-9]+|-0+")

_UNQUALIFIED = (OWL.minCardinality, OWL.maxCardinality, OWL.cardinality)
_QUALIFIED = (OWL.minQualifiedCardinality, OWL.maxQualifiedCardinality, OWL.qualifiedCardinality)
_CARDINALITIES = (*_UNQUALIFIED, *_QUALIFIED)
_CONSTRAINTS = (OWL.allValuesFrom, OWL.someValuesFrom, OWL.hasValue, OWL.hasSelf, *_CARDINALITIES)
_SET_OPERATORS = (OWL.unionOf, OWL.intersectionOf, OWL.oneOf, OWL.disjointUnionOf)


def _short(predicate: Node) -> str:
    return "owl:" + str(predicate).removeprefix(str(OWL))


def _count(value: Node) -> int | None:
    """Return a cardinality value if its lexical form is a non-negative integer (``-0`` is zero)."""
    if isinstance(value, Literal) and _COUNT.fullmatch(str(value).strip()):
        return int(str(value).strip())
    return None


def _counts(ctx: RuleContext, restriction: Node, predicate: Node) -> list[int]:
    return [n for o in ctx.g.objects(restriction, predicate) if (n := _count(o)) is not None]


def run(ctx: RuleContext) -> None:
    """Run all class-expression, restriction and individual rules."""
    _operator_lists(ctx)
    restrictions = sorted(ctx.context.subjects_by_type.get(OWL.Restriction, frozenset()), key=str)
    for restriction in restrictions:
        _restriction(ctx, restriction)
    _complements(ctx)
    _identity(ctx)
    _pairwise_axioms(ctx)


# --- operator lists (OWL031-OWL033, OWL043) --------------------------------------------------


def _operator_lists(ctx: RuleContext) -> None:
    g = ctx.g
    for predicate in _SET_OPERATORS:
        label = _short(predicate)
        for subject, head in sorted(g.subject_objects(predicate), key=lambda pair: (str(pair[0]), str(pair[1]))):
            items = list_items(g, head, limit=_MAX_LIST)
            if items is None:
                ctx.add(
                    "OWL031",
                    subject,
                    f"{label} does not point to a well-formed RDF list.",
                    confidence="certain",
                    subject=(predicate, "malformed"),
                )
                continue
            if not items:
                ctx.add(
                    "OWL031", subject, f"{label} list is empty.", confidence="certain", subject=(predicate, "empty")
                )
                continue
            if predicate != OWL.oneOf and len(items) == 1:
                ctx.add(
                    "OWL032",
                    subject,
                    f"{label} has a single operand ({term_text(items[0])}).",
                    confidence="certain",
                    subject=(predicate, items[0]),
                )
            if len({term_key(item) for item in items}) != len(items):
                ctx.add(
                    "OWL033", subject, f"{label} list repeats a member.", confidence="certain", subject=(predicate,)
                )
            if predicate in (OWL.unionOf, OWL.intersectionOf):
                _operands(ctx, subject, predicate, items)


def _use(g: Graph, expression: Node) -> tuple[URIRef, Node] | None:
    """``(ex:p, rdfs:range)`` for an anonymous expression used by a named term, else ``None``."""
    if not isinstance(expression, BNode):
        return None
    uses = sorted((s, p) for s, p in g.subject_predicates(expression) if isinstance(s, URIRef))
    return uses[0] if uses else None


def _where(use: tuple[URIRef, Node] | None) -> str:
    """`` in the rdfs:range of ex:p`` for the named term that uses an anonymous expression, else ``""``."""
    return f" in the {_curie(use[1])} of {term_text(use[0])}" if use is not None else ""


def _curie(predicate: Node) -> str:
    """``rdfs:range``, ``owl:equivalentClass``, ... for the predicates that use class expressions, else the IRI.

    A blank predicate, which only a graph built through the API can hold, is ``_:label`` (:func:`value_text`).
    """
    for prefix, namespace in (("owl", OWL), ("rdfs", RDFS)):
        if str(predicate).startswith(str(namespace)):
            return prefix + ":" + str(predicate).removeprefix(str(namespace))
    return value_text(predicate)


def _operands(ctx: RuleContext, subject: Node, predicate: Node, items: list[Node]) -> None:
    """OWL043: a union or intersection whose operands make the expression trivial or unsatisfiable.

    Boundary with OWL025: disjoint classes that are also asserted subclasses or equivalents of each other
    are an axiom conflict, reported there; this rule only judges the operand list of one expression.
    """
    g = ctx.g
    members = set(items)
    union = predicate == OWL.unionOf
    use = _use(g, subject)
    label = _short(predicate) + _where(use)
    # The expression is told from another of its owner by its operator and where the owner uses it.
    place = (predicate, *(use or ()))
    subject = owning_term(g, subject)  # an anonymous expression is reported on the term that uses it
    pairs: dict[tuple[str, str], tuple[Node, Node]] = {}
    for member in members:
        others = [*g.objects(member, OWL.complementOf), *([] if union else g.objects(member, OWL.disjointWith))]
        for other in others:
            if other in members:
                first, second = sorted((member, other), key=ctx.order_key)
                pairs[term_text(first), term_text(second)] = (first, second)
    effect = "is equivalent to owl:Thing" if union else "is unsatisfiable"
    for (left, right), nodes in sorted(pairs.items()):
        kind = "complementary" if union else "complementary or disjoint"
        ctx.add(
            "OWL043",
            subject,
            f"{label} contains {kind} operands {left} and {right}; it {effect}.",
            confidence="certain",
            subject=(*place, *nodes),
        )
    if union and OWL.Thing in members:
        ctx.add(
            "OWL043",
            subject,
            f"{label} contains owl:Thing; it is equivalent to owl:Thing.",
            confidence="certain",
            subject=(*place, OWL.Thing),
        )
    if not union and OWL.Nothing in members:
        ctx.add(
            "OWL043",
            subject,
            f"{label} contains owl:Nothing; it is unsatisfiable.",
            confidence="certain",
            subject=(*place, OWL.Nothing),
        )


# --- restrictions (OWL034-OWL040) ------------------------------------------------------------


def _report(  # noqa: PLR0913 -- RuleContext.add's parts, with the restriction as focus.
    ctx: RuleContext, code: str, restriction: Node, message: str, *, confidence: str, subject: Iterable[object]
) -> None:
    """Emit a restriction finding; the focus stays the stable blank-node identity, the message names the owner.

    ``subject`` tells the finding from another of the same rule on the same restriction (see ``RuleContext.add``).
    """
    owner = owning_term(ctx.g, restriction)
    if isinstance(owner, URIRef):
        properties = sorted({str(p) for p in ctx.g.objects(restriction, OWL.onProperty) if isinstance(p, URIRef)})
        where = f"restriction on {', '.join(properties)}" if properties else "restriction"
        message = f"{owner} ({where}): {message}"
    ctx.add(code, restriction, message, confidence=confidence, subject=subject)


def _restriction(ctx: RuleContext, restriction: Node) -> None:
    g = ctx.g
    on_property = list(g.objects(restriction, OWL.onProperty))
    on_properties = list(g.objects(restriction, OWL.onProperties))
    if not on_property and not on_properties:
        _report(
            ctx,
            "OWL034",
            restriction,
            "Restriction has no owl:onProperty.",
            confidence="certain",
            subject=(OWL.onProperty, "none"),
        )
    elif len(on_property) > 1:
        _report(
            ctx,
            "OWL034",
            restriction,
            "Restriction has more than one owl:onProperty.",
            confidence="certain",
            subject=(OWL.onProperty, "several"),
        )
    if on_property and on_properties:
        _report(
            ctx,
            "OWL034",
            restriction,
            "Restriction has both owl:onProperty and owl:onProperties.",
            confidence="certain",
            subject=(OWL.onProperty, OWL.onProperties),
        )
    if len(on_properties) > 1:
        _report(
            ctx,
            "OWL034",
            restriction,
            "Restriction has more than one owl:onProperties.",
            confidence="certain",
            subject=(OWL.onProperties, "several"),
        )
    for value in on_property:
        if isinstance(value, Literal):
            _report(
                ctx,
                "OWL034",
                restriction,
                f"owl:onProperty points to literal {term_text(value)}.",
                confidence="certain",
                subject=(OWL.onProperty, value),
            )
    _constraints(ctx, restriction)
    _cardinalities(ctx, restriction)
    _existential_nothing(ctx, restriction)
    _vacuous(ctx, restriction)
    _property_kind(ctx, restriction, on_property)


def _constraints(ctx: RuleContext, restriction: Node) -> None:
    """OWL035: every restriction pattern of MAP Table 15 consumes exactly one constraint triple."""
    g = ctx.g
    constraints = sorted((_short(p), o) for p in _CONSTRAINTS for o in g.objects(restriction, p))
    if not constraints:
        _report(
            ctx,
            "OWL035",
            restriction,
            "Restriction has no value, cardinality or self constraint.",
            confidence="certain",
            subject=(),
        )
    elif len(constraints) > 1:
        _report(
            ctx,
            "OWL035",
            restriction,
            f"Restriction has more than one constraint ({', '.join(name for name, _value in constraints)}).",
            confidence="certain",
            subject=("several",),
        )
    for value in g.objects(restriction, OWL.hasSelf):
        if not (isinstance(value, Literal) and value.datatype == XSD.boolean and value.value is True):
            _report(
                ctx,
                "OWL035",
                restriction,
                f"owl:hasSelf value {term_text(value)} is not true.",
                confidence="certain",
                subject=(OWL.hasSelf, value),
            )


def _cardinalities(ctx: RuleContext, restriction: Node) -> None:
    g = ctx.g
    for predicate in _CARDINALITIES:
        for value in g.objects(restriction, predicate):
            if _count(value) is None:
                _report(
                    ctx,
                    "OWL036",
                    restriction,
                    f"{_short(predicate)} value {term_text(value)} is not a non-negative integer.",
                    confidence="certain",
                    subject=(predicate, value),
                )
    qualified = any((restriction, p, None) in g for p in _QUALIFIED)
    fillers = sorted(_short(p) for p in (OWL.onClass, OWL.onDataRange) for _o in g.objects(restriction, p))
    if qualified and not fillers:
        _report(
            ctx,
            "OWL036",
            restriction,
            "Qualified cardinality has neither owl:onClass nor owl:onDataRange.",
            confidence="certain",
            subject=(OWL.onClass, OWL.onDataRange),
        )
    elif qualified and len(fillers) > 1:
        _report(
            ctx,
            "OWL036",
            restriction,
            f"Qualified cardinality has more than one filler ({', '.join(fillers)}).",
            confidence="certain",
            subject=("several fillers",),
        )
    bounds: dict[str, tuple[int | None, int | None]] = {}
    for kind, group in (("unqualified", _UNQUALIFIED), ("qualified", _QUALIFIED)):
        minimum, maximum, exact = (_counts(ctx, restriction, p) for p in group)
        lower = max([*minimum, *exact], default=None)
        upper = min([*maximum, *exact], default=None)
        bounds[kind] = lower, upper
        if lower is not None and upper is not None and lower > upper:
            _report(
                ctx,
                "OWL037",
                restriction,
                f"Lower cardinality bound {lower} exceeds upper bound {upper}.",
                confidence="certain",
                subject=(kind,),
            )
    # The values that satisfy the qualified filler are among all values, so they are at most as many.
    lower, upper = bounds["qualified"][0], bounds["unqualified"][1]
    if lower is not None and upper is not None and lower > upper:
        _report(
            ctx,
            "OWL037",
            restriction,
            f"Qualified lower cardinality bound {lower} exceeds unqualified upper bound {upper}.",
            confidence="certain",
            subject=("qualified against unqualified",),
        )


def _existential_nothing(ctx: RuleContext, restriction: Node) -> None:
    g = ctx.g
    if (restriction, OWL.someValuesFrom, OWL.Nothing) in g:
        _report(
            ctx,
            "OWL038",
            restriction,
            "owl:someValuesFrom owl:Nothing can never be satisfied.",
            confidence="certain",
            subject=(OWL.someValuesFrom,),
        )
    if (restriction, OWL.onClass, OWL.Nothing) in g:
        for predicate in (OWL.minQualifiedCardinality, OWL.qualifiedCardinality):
            if any(n > 0 for n in _counts(ctx, restriction, predicate)):
                _report(
                    ctx,
                    "OWL038",
                    restriction,
                    f"{_short(predicate)} above 0 on owl:Nothing can never be satisfied.",
                    confidence="certain",
                    subject=(predicate,),
                )


def _vacuous(ctx: RuleContext, restriction: Node) -> None:
    g = ctx.g
    if (restriction, OWL.allValuesFrom, OWL.Thing) in g:
        _report(
            ctx,
            "OWL039",
            restriction,
            "owl:allValuesFrom owl:Thing holds for every individual.",
            confidence="certain",
            subject=(OWL.allValuesFrom,),
        )
    for predicate in (OWL.minCardinality, OWL.minQualifiedCardinality):
        if 0 in _counts(ctx, restriction, predicate):
            _report(
                ctx,
                "OWL039",
                restriction,
                f"{_short(predicate)} 0 holds for every individual.",
                confidence="certain",
                subject=(predicate,),
            )


def _datatype_like(ctx: RuleContext, node: Node) -> bool:
    if is_datatype_iri(node):
        return True
    return RDFS.Datatype in ctx.context.types_by_subject.get(node, frozenset())


def _class_like(ctx: RuleContext, node: Node) -> bool:
    if node in (OWL.Thing, OWL.Nothing) or node in ctx.classes:
        return True
    return bool(ctx.context.types_by_subject.get(node, frozenset()) & {OWL.Class, OWL.Restriction})


def _property_kind(ctx: RuleContext, restriction: Node, on_property: list[Node]) -> None:
    g = ctx.g
    for prop in on_property:
        types = ctx.context.types_by_subject.get(prop, frozenset())
        is_object, is_data = OWL.ObjectProperty in types, OWL.DatatypeProperty in types
        if not isinstance(prop, URIRef) or is_object == is_data:
            continue
        # Each problem with its subject: the predicate (or "filler") and the offending value.
        problems: list[tuple[str, tuple[object, ...]]] = []
        fillers = [o for p in (OWL.someValuesFrom, OWL.allValuesFrom) for o in g.objects(restriction, p)]
        values = list(g.objects(restriction, OWL.hasValue))
        if is_object:
            problems += [
                (f"literal hasValue {term_text(v)}", (OWL.hasValue, v)) for v in values if isinstance(v, Literal)
            ]
            problems += [(f"datatype filler {term_text(f)}", ("filler", f)) for f in fillers if _datatype_like(ctx, f)]
            problems += [
                (f"owl:onDataRange {term_text(f)}", (OWL.onDataRange, f))
                for f in g.objects(restriction, OWL.onDataRange)
            ]
        else:
            problems += [
                (f"resource hasValue {term_text(v)}", (OWL.hasValue, v)) for v in values if not isinstance(v, Literal)
            ]
            problems += [
                (f"class filler {term_text(f)}", ("filler", f))
                for f in fillers
                if _class_like(ctx, f) and not _datatype_like(ctx, f)
            ]
            problems += [(f"owl:onClass {term_text(f)}", (OWL.onClass, f)) for f in g.objects(restriction, OWL.onClass)]
        kind = "object" if is_object else "datatype"
        for problem, about in problems:
            _report(
                ctx,
                "OWL040",
                restriction,
                f"Restriction on {kind} property {prop} uses {problem}.",
                confidence="certain",
                subject=(prop, *about),
            )


# --- complements (OWL041, OWL042) ------------------------------------------------------------


def _complements(ctx: RuleContext) -> None:
    g = ctx.g
    adjacent: dict[Node, set[Node]] = defaultdict(set)
    for expression, operand in g.subject_objects(OWL.complementOf):
        if isinstance(operand, Literal):
            continue
        adjacent[expression].add(operand)
        adjacent[operand].add(expression)
        if (operand, RDFS.subClassOf, expression) in g:
            ctx.add(
                "OWL042",
                operand,
                f"Class is a subclass of its own complement {term_text(expression)}.",
                confidence="certain",
                subject=(RDFS.subClassOf, expression),
            )
        if (operand, OWL.equivalentClass, expression) in g or (expression, OWL.equivalentClass, operand) in g:
            ctx.add(
                "OWL042",
                operand,
                f"Class is equivalent to its own complement {term_text(expression)}.",
                confidence="certain",
                subject=(OWL.equivalentClass, expression),
            )
    _odd_cycles(ctx, adjacent)


def _odd_cycles(ctx: RuleContext, adjacent: dict[Node, set[Node]]) -> None:
    order = ctx.order_key  # by identity, not label: the walk and its culprit are the same in every syntax

    color: dict[Node, int] = {}
    for start in sorted(adjacent, key=order):
        if start in color:
            continue
        color[start] = 0
        stack, culprit = [start], None
        while stack:
            node = stack.pop()
            for neighbour in sorted(adjacent[node], key=order):
                if neighbour not in color:
                    color[neighbour] = 1 - color[node]
                    stack.append(neighbour)
                elif color[neighbour] == color[node] and culprit is None:
                    culprit = node
        if culprit is not None:
            ctx.add(
                "OWL041",
                culprit,
                "owl:complementOf assertions form an odd cycle (a class equals its complement).",
                confidence="certain",
            )


# --- individuals (OWL044, OWL045) ------------------------------------------------------------


def _find(parent: dict[Node, Node], node: Node) -> Node:
    root = node
    while parent.get(root, root) != root:
        root = parent[root]
    while parent.get(node, node) != root:
        parent[node], node = root, parent[node]
    return root


def _members(ctx: RuleContext, axiom: Node, predicates: Iterable[Node]) -> list[list[Node] | None]:
    return [list_items(ctx.g, head, limit=_MAX_LIST) for p in predicates for head in ctx.g.objects(axiom, p)]


def _identity(ctx: RuleContext) -> None:
    """OWL044: identity conflicts that need the ``owl:sameAs`` closure or an ``owl:AllDifferent`` axiom.

    A direct conflict (``a owl:differentFrom a``, or ``owl:sameAs`` and ``owl:differentFrom`` asserted
    between the same two individuals) is OWL026's; reporting it here too would flag one defect twice.
    """
    g = ctx.g
    parent: dict[Node, Node] = {}
    for a, b in g.subject_objects(OWL.sameAs):
        if not isinstance(b, Literal):
            parent[_find(parent, a)] = _find(parent, b)
    for a, b in sorted(g.subject_objects(OWL.differentFrom), key=lambda pair: (str(pair[0]), str(pair[1]))):
        direct = a == b or (a, OWL.sameAs, b) in g or (b, OWL.sameAs, a) in g
        if isinstance(b, Literal) or direct:
            continue
        if _find(parent, a) == _find(parent, b):
            ctx.add(
                "OWL044",
                a,
                f"Individual is asserted different from {term_text(b)}, but a chain of owl:sameAs makes them the same.",
                confidence="certain",
                subject=(b,),
            )
    _all_different_conflicts(ctx, parent)


def _all_different_conflicts(ctx: RuleContext, parent: dict[Node, Node]) -> None:
    for axiom in sorted(ctx.context.subjects_by_type.get(OWL.AllDifferent, frozenset()), key=str):
        for items in _members(ctx, axiom, (OWL.members, OWL.distinctMembers)):
            roots: dict[Node, Node] = {}
            for item in dict.fromkeys(items or ()):
                root = _find(parent, item)
                if root in roots:
                    ctx.add(
                        "OWL044",
                        axiom,
                        f"owl:AllDifferent contains {term_text(roots[root])} and {term_text(item)}, asserted the same.",
                        confidence="certain",
                        subject=(roots[root], item),
                    )
                roots.setdefault(root, item)


def _pairwise_axioms(ctx: RuleContext) -> None:
    kinds = (
        (OWL.AllDifferent, "owl:AllDifferent", (OWL.members, OWL.distinctMembers)),
        (OWL.AllDisjointClasses, "owl:AllDisjointClasses", (OWL.members,)),
    )
    for type_, label, predicates in kinds:
        for axiom in sorted(ctx.context.subjects_by_type.get(type_, frozenset()), key=str):
            lists = _members(ctx, axiom, predicates)
            if not lists:
                ctx.add(
                    "OWL045",
                    axiom,
                    f"{label} has no member list.",
                    confidence="certain",
                    subject=(type_, "no member list"),
                )
            elif len(lists) > 1:
                ctx.add(
                    "OWL045",
                    axiom,
                    f"{label} has more than one member list.",
                    confidence="certain",
                    subject=(type_, "several member lists"),
                )
            for items in lists:
                if items is None:
                    ctx.add(
                        "OWL045",
                        axiom,
                        f"{label} member list is malformed.",
                        confidence="certain",
                        subject=(type_, "malformed"),
                    )
                elif len(items) < _MIN_DISTINCT_MEMBERS:
                    ctx.add(
                        "OWL045",
                        axiom,
                        f"{label} has fewer than two members.",
                        confidence="certain",
                        subject=(type_, "fewer than two members"),
                    )
                elif len(set(items)) != len(items):
                    ctx.add(
                        "OWL045",
                        axiom,
                        f"{label} repeats a member.",
                        confidence="certain",
                        subject=(type_, "repeated member"),
                    )
