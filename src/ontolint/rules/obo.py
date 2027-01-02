"""OBO Foundry convention rules: OBO001-OBO017.

These rules encode conventions of the OBO Foundry (identifiers, textual definitions, obsolescence,
scoped synonyms, PURLs, naming).  They only make sense for ontologies that follow those conventions,
so the ``OBO`` family is *opt-in*: see :data:`ontolint.profiles.OPT_IN_FAMILIES`.  It runs with
``--select OBO`` / ``--select OBO0xx`` or ``--profile obo`` and never as part of the default selection.

* **OBO017.** An ``oboInOwl:hasDbXref`` literal on the same terms and axiom annotations as OBO015 that is a
  ``PREFIX:local`` cross-reference (OBO015's grammar, and not a URL, which is OBO016's) whose ``PREFIX``, compared
  without regard to case, is none of the ~3,700 names of the embedded list ``data/xref_prefixes.txt`` (every prefix,
  synonym and preferred prefix of the Bioregistry entries at the commit its header names; no network is used).  One
  finding per prefix as written, not per value: its focus is the lexically first ontology IRI of the graph (else
  ``urn:ontolint:graph``), its subject the prefix, and its message counts the values (distinct term and value
  pairs) and the terms and quotes the first three by term IRI, which are also its related terms.  A value on an axiom
  annotation counts once per ``owl:annotatedSource`` term.  OBO015 and OBO016 report such a value once, on the first
  source, because each of their findings is a result; here a pair only adds to a count, so a malformed axiom with
  many sources and many values counts their product; the pairs are counted, not stored, and the memory
  is bounded by the graph.  The report grows with the number of distinct unknown prefixes, not values (one finding
  per value gave 61,067 on a ``go.owl``; per prefix, 2 to 64 on the five releases measured), but it has no cap: a
  graph with 25,001 distinct unknown prefixes gets 25,001 results, over the 25,000 GitHub accepts in a SARIF run,
  and ``--ignore OBO017`` (or ``ignored_rules`` in the ``--config`` policy) is then the switch.  ``--profile obo`` and
  ``--select OBO`` select it, so existing OBO runs report it from this release on.  A baseline
  entry is the prefix: a new value with a prefix already reported changes the counts, not the identity, and is not
  reported apart; a new prefix is a new finding.  Info and opt-in with the family: the list says which databases a
  registry knows, not which are correct.  An ontology's own prefixes and non-database sources (``GOC`` for a
  curator, ``PATOC``, ``WordNet``) are reported, because nothing in the graph tells them from a misspelling.
  Measured in ``docs/validation/xref-prefixes.md``.

* **OBO016.** An ``oboInOwl:hasDbXref`` on the same terms and axiom annotations as OBO015 whose value is written as a
  URL or an IRI, not as a ``PREFIX:local`` cross-reference: a literal that starts with a URI scheme and ``//``
  (``http://example.org/x``, ``https://...``, ``ftp://...``; the scheme is matched case-insensitively), or an IRI
  object.  One finding per term and value; on a malformed axiom with several sources, one per value as in OBO015.
  OBO015 accepts these values (they match ROBOT's ``invalid_xref`` grammar), so the two rules never report the same
  value.  Info and opt-in with the family: the OBO Flat File Format 1.4 expects an
  xref to be an identifier that translates to an IRI (``PREFIX:local``), but ROBOT accepts URLs, so a URL is a style
  deviation from the convention and not a malformed value.  A literal such as ``mailto:x@y`` or ``urn:isbn:1`` has
  no ``//`` and is a ``PREFIX:local`` shape, so it is not reported.

* **OBO015.** An ``oboInOwl:hasDbXref`` literal on a term (a local class, object property or datatype property;
  an ontology header, an annotation property, an individual or an untyped resource is not one), or on an
  ``owl:Axiom`` whose ``owl:annotatedSource`` is such a term, must be a ``PREFIX:local`` cross-reference with no
  whitespace, using ROBOT's ``invalid_xref`` grammar
  ``[A-Za-z_][A-Za-z0-9_.-]*[A-Za-z0-9_]:\\S+``.  A URL-shaped literal (``http://...``) is accepted, as in ROBOT:
  its prefix is ``http`` and its reference ``//...`` is a valid CURIE reference (W3C CURIE Syntax 1.0, section 3).
  The lexical form is checked whatever the datatype or language; an IRI or blank-node value is not read.
  One finding per term and value.  OWL 2 gives an annotated axiom one source: on a malformed axiom with several such
  terms as sources, each value is reported once, on the first by IRI, and the message counts the others, so the
  findings are bounded by the triples and not by sources times values.

Every rule is an asserted-graph check: nothing is entailed, no import is followed and no network is
used.  Rules that would need outside data (a registry lookup, the full RO term list, a reasoner) are
not implemented; ``OBO005`` is deliberately narrowed to a small embedded table of well-known RO and
BFO relations.  Annotation properties are the IAO and oboInOwl ones used by OBO ontologies.

Specifications:

* **OBO013.** A non-obsolete term with an ``obo:IAO_0000115`` literal whose first character after leading
  whitespace is a lowercase letter (a character Unicode says is lowercase, ``str.islower``).  A digit, a
  quote, a symbol, an uncased letter (CJK, Arabic, Hebrew) or a titlecase letter does not count, so such a
  definition is not reported, and neither is one that is blank.  ``obo:IAO_0000600`` is not judged.  One
  finding per offending literal; its subject is the literal in N-Triples with its language.
  *Info:* ROBOT's ``lowercase_definition`` is INFO; the capitalisation convention is a style norm, and a
  definition may legitimately open with a symbol or a gene name such as ``p53``.

* **OBO014.** A class, object property or datatype property has two or more distinct non-blank
  ``obo:IAO_0000115`` values in the same language, where a value without a language tag is a
  language of its own.  OBO policy is one textual definition per term.  The same text in two
  languages is a translation, not a second definition, so only values sharing a language (or
  all untagged) count together; language tags compare case-insensitively, whole (``en`` and
  ``en-US`` are two languages).  Values are compared by lexical form with whitespace runs
  collapsed and the ends trimmed, so a datatype does not make a value distinct and a text that
  differs only in spacing is one definition.  One finding per
  term and language, identified by the language tag (empty for untagged).  Obsolete terms are
  checked too, as ``robot report`` does for ``multiple_definitions``.  ``obo:IAO_0000600``
  (elucidation) is not a definition for this rule.  The severity is a warning, not ROBOT's error.
"""

from __future__ import annotations

import heapq
import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from functools import cache
from importlib import resources
from typing import TYPE_CHECKING

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import DC, DCTERMS, OWL, RDF, RDFS, SKOS, XSD
from rdflib.term import Node

from ontolint.catalogue import category_of
from ontolint.models import RuleBackend, RuleScope, RuleSpec, Severity
from ontolint.redaction import clip

from .support import META_LICENSE, list_items, ntriples_literal, value_text

if TYPE_CHECKING:
    from .runtime import RuleContext

OBO_NS = "http://purl.obolibrary.org/obo/"
OIO_NS = "http://www.geneontology.org/formats/oboInOwl#"
BFO_PREFIX = OBO_NS + "BFO_"

IAO_DEFINITION = URIRef(OBO_NS + "IAO_0000115")
IAO_DEFINITION_SOURCE = URIRef(OBO_NS + "IAO_0000119")
IAO_OBSOLESCENCE_REASON = URIRef(OBO_NS + "IAO_0000231")
IAO_REPLACED_BY = URIRef(OBO_NS + "IAO_0100001")
IAO_ELUCIDATION = URIRef(OBO_NS + "IAO_0000600")
IAO_TERM_TRACKER = URIRef(OBO_NS + "IAO_0000233")
OIO_DB_XREF = URIRef(OIO_NS + "hasDbXref")
OIO_CONSIDER = URIRef(OIO_NS + "consider")
OIO_SYNONYM = URIRef(OIO_NS + "hasSynonym")

DEFINITION_PROVENANCE = (OIO_DB_XREF, IAO_DEFINITION_SOURCE, DCTERMS.source, DC.source)
TERM_PROVENANCE = (IAO_DEFINITION_SOURCE, DCTERMS.source, DC.source)
DEFINITION_PREDICATES = (IAO_DEFINITION, IAO_ELUCIDATION)
OBSOLESCENCE_REMEDIES = (IAO_OBSOLESCENCE_REASON, IAO_TERM_TRACKER, IAO_REPLACED_BY, OIO_CONSIDER)
UNSCOPED_SYNONYMS = (OIO_SYNONYM, SKOS.altLabel)
MAX_QUOTE = 60  # Characters of a label or synonym quoted in a message.
XREF_EXAMPLES = 3  # Values an OBO017 finding quotes; the others are counted.
XREF_FOCUS_FALLBACK = "urn:ontolint:graph"  # OBO017's focus in a graph that declares no ontology.

URL_SHAPED = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S", re.IGNORECASE)  # a scheme and an authority: a URL
XREF_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*[A-Za-z0-9_]:[^\s]+")  # ROBOT's invalid_xref.rq.
ID_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z][A-Za-z0-9]*)*_[A-Za-z]*[0-9]+")
ONTOLOGY_PATTERN = re.compile(re.escape(OBO_NS) + r"([a-z][a-z0-9_]*)(?:\.owl|/\S+\.owl)")
VERSION_PATTERN = re.compile(
    re.escape(OBO_NS) + r"([a-z][a-z0-9_]*)/(?:releases/)?(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]+(?:\.[0-9]+)*)/\S+\.owl"
)
FOUNDATIONAL_IMPORTS = frozenset(OBO_NS + name for name in ("bfo.owl", "omo.owl", "ro.owl"))
FULL_IMPORT_PATTERNS = (
    re.compile(re.escape(OBO_NS) + r"[^/#]+\.owl"),
    re.compile(re.escape(OBO_NS) + r"([^/#]+)/releases/[^/#]+/\1\.owl"),
)

# Well-known relation labels mapped to the BFO/RO term that already provides them.
RO_RELATIONS: dict[str, str] = {
    "part of": "BFO_0000050",
    "has part": "BFO_0000051",
    "occurs in": "BFO_0000066",
    "realizes": "BFO_0000055",
    "participates in": "RO_0000056",
    "has participant": "RO_0000057",
    "has role": "RO_0000087",
    "located in": "RO_0001025",
    "derives from": "RO_0001000",
    "develops from": "RO_0002202",
    "has input": "RO_0002233",
    "has output": "RO_0002234",
    "regulates": "RO_0002211",
    "negatively regulates": "RO_0002212",
    "positively regulates": "RO_0002213",
    "capable of": "RO_0002215",
    "adjacent to": "RO_0002220",
    "overlaps": "RO_0002131",
}


def _spec(rule_id: str, title: str, severity: Severity, suggestion: str, scope: RuleScope) -> RuleSpec:
    return RuleSpec(rule_id, "OBO", title, severity, suggestion, category_of(rule_id), RuleBackend.RDFLIB, scope, "obo")


SPECS: tuple[RuleSpec, ...] = (
    _spec(
        "OBO001",
        "OBO term IRI that does not follow the PREFIX_0000000 pattern",
        Severity.WARNING,
        "Mint OBO identifiers as http://purl.obolibrary.org/obo/PREFIX_NNNNNNN (optionally PREFIX_SUBSPACE_NNNNNNN).",
        RuleScope.TERM,
    ),
    _spec(
        "OBO002",
        "Ontology header missing OBO-required title, description or license",
        Severity.WARNING,
        "Add dc:title or dcterms:title, dc:description or dcterms:description, and dcterms:license to the header.",
        RuleScope.ONTOLOGY,
    ),
    _spec(
        "OBO003",
        "Term without an IAO textual definition",
        Severity.WARNING,
        "Add an obo:IAO_0000115 (definition) or obo:IAO_0000600 (elucidation) annotation with a non-empty text.",
        RuleScope.TERM,
    ),
    _spec(
        "OBO004",
        "Term without an rdfs:label, or with a label shared by another term",
        Severity.WARNING,
        "Give every term exactly one rdfs:label and make labels unique within each language.",
        RuleScope.TERM,
    ),
    _spec(
        "OBO005",
        "Object property duplicating a well-known RO or BFO relation",
        Severity.INFO,
        "Reuse the RO/BFO relation, or assert rdfs:subPropertyOf or owl:equivalentProperty to it.",
        RuleScope.TERM,
    ),
    _spec(
        "OBO006",
        "Definition without provenance",
        Severity.INFO,
        "Annotate the definition axiom with oboInOwl:hasDbXref, obo:IAO_0000119, dcterms:source or dc:source.",
        RuleScope.TERM,
    ),
    _spec(
        "OBO007",
        "Obsolete term without a reason or replacement annotation",
        Severity.INFO,
        "Add obo:IAO_0000231 (reason), IAO_0000233 (tracker item), IAO_0100001 (replaced by) or oboInOwl:consider.",
        RuleScope.TERM,
    ),
    _spec(
        "OBO008",
        "Class with no asserted path to a BFO class",
        Severity.WARNING,
        "Give the root class an asserted rdfs:subClassOf to a BFO class, or a named BFO genus.",
        RuleScope.TERM,
    ),
    _spec(
        "OBO009",
        "Synonym annotation without scope",
        Severity.INFO,
        "Use oboInOwl:hasExactSynonym, hasBroadSynonym, hasNarrowSynonym or hasRelatedSynonym.",
        RuleScope.TERM,
    ),
    _spec(
        "OBO010",
        "Whole OBO ontology imported instead of a module",
        Severity.INFO,
        "Import an ODK-style module (.../obo/<id>/imports/<term>_import.owl); bfo, omo and ro may be imported whole.",
        RuleScope.ONTOLOGY,
    ),
    _spec(
        "OBO011",
        "Ontology or version IRI that does not follow the OBO PURL pattern",
        Severity.WARNING,
        "Use .../obo/<id>.owl and a version IRI such as .../obo/<id>/releases/YYYY-MM-DD/<id>.owl.",
        RuleScope.ONTOLOGY,
    ),
    _spec(
        "OBO012",
        "Label that breaks OBO naming conventions",
        Severity.INFO,
        "Use labels without leading, trailing or repeated whitespace and without underscores.",
        RuleScope.TERM,
    ),
    _spec(
        "OBO013",
        "Definition starts with a lowercase letter",
        Severity.INFO,
        "Start the obo:IAO_0000115 definition with a capital letter, or with the digit or symbol the term needs.",
        RuleScope.TERM,
    ),
    _spec(
        "OBO014",
        "More than one textual definition in the same language",
        Severity.WARNING,
        "Keep one obo:IAO_0000115 per term and language; merge the texts or move the extra one to a comment.",
        RuleScope.TERM,
    ),
    _spec(
        "OBO015",
        "Malformed database cross-reference",
        Severity.WARNING,
        "Write oboInOwl:hasDbXref values as PREFIX:local CURIEs without whitespace (for example PMID:12345).",
        RuleScope.TERM,
    ),
    _spec(
        "OBO016",
        "Database cross-reference written as a URL or an IRI",
        Severity.INFO,
        "Write the cross-reference as PREFIX:local (for example PMID:12345) and keep the URL in an rdfs:seeAlso.",
        RuleScope.TERM,
    ),
    _spec(
        "OBO017",
        "Database cross-reference with a prefix no known registry lists",
        Severity.INFO,
        "Check the prefix against Bioregistry (bioregistry.io): a misspelt one cannot be resolved.",
        RuleScope.ONTOLOGY,
    ),
)


def _ordered(nodes: Iterable[Node]) -> list[Node]:
    return sorted(nodes, key=str)


def _quote(text: str) -> str:
    return repr(clip(text, MAX_QUOTE, "..."))


def _texts(g: Graph, subject: Node, predicate: Node) -> list[Literal]:
    """Non-blank literal objects of ``(subject, predicate, ?)``."""
    return [o for o in g.objects(subject, predicate) if isinstance(o, Literal) and str(o).strip()]


def _has_value(g: Graph, subject: Node, predicates: Iterable[Node]) -> bool:
    """Whether any predicate has a non-blank literal or any non-literal value."""
    return any(not isinstance(o, Literal) or str(o).strip() for p in predicates for o in g.objects(subject, p))


def _is_true(value: Node) -> bool:
    lexical = str(value).strip().lower()
    return isinstance(value, Literal) and (lexical == "true" or (value.datatype == XSD.boolean and lexical == "1"))


def _deprecated(ctx: RuleContext) -> frozenset[URIRef]:
    return frozenset(s for s, o in ctx.g.subject_objects(OWL.deprecated) if isinstance(s, URIRef) and _is_true(o))


def _terms(ctx: RuleContext) -> list[URIRef]:
    """Local classes plus object and datatype properties, in IRI order."""
    by_type = ctx.context.subjects_by_type
    properties = by_type.get(OWL.ObjectProperty, frozenset()) | by_type.get(OWL.DatatypeProperty, frozenset())
    found = set(ctx.classes) | {p for p in properties if isinstance(p, URIRef) and ctx.local(p)}
    return sorted(found, key=str)


def _identifier_pattern(ctx: RuleContext, terms: list[URIRef], deprecated: frozenset[URIRef]) -> None:
    for term in terms:
        iri = str(term)
        if term not in deprecated and iri.startswith(OBO_NS) and not ID_PATTERN.fullmatch(iri[len(OBO_NS) :]):
            ctx.add(
                "OBO001",
                term,
                f"OBO identifier {iri[len(OBO_NS) :]!r} does not follow the PREFIX_0000000 pattern.",
                confidence="certain",
                subject=(),
            )


def _required_metadata(ctx: RuleContext) -> None:
    required = (
        ("title", "dcterms:title", (DCTERMS.title, DC.title)),
        ("description", "dcterms:description", (DCTERMS.description, DC.description)),
        ("license", "dcterms:license", META_LICENSE),
    )
    for ontology in sorted(ctx.ontologies, key=str):
        for name, curie, predicates in required:
            if not _has_value(ctx.g, ontology, predicates):
                ctx.add(
                    "OBO002",
                    ontology,
                    f"Ontology header has no {name} ({curie}).",
                    confidence="certain",
                    subject=(predicates[0],),
                )


def _definitions(ctx: RuleContext, terms: list[URIRef], deprecated: frozenset[URIRef]) -> None:
    for term in terms:
        if term not in deprecated and not any(_texts(ctx.g, term, p) for p in DEFINITION_PREDICATES):
            ctx.add("OBO003", term, "Term has no textual definition (obo:IAO_0000115).", confidence="certain")


def _labels(ctx: RuleContext, terms: list[URIRef], deprecated: frozenset[URIRef]) -> None:
    users: dict[tuple[str, str], set[URIRef]] = defaultdict(set)
    for term in terms:
        if term in deprecated:
            continue
        labels = _texts(ctx.g, term, RDFS.label)
        if not labels:
            ctx.add("OBO004", term, "Term has no rdfs:label.", confidence="certain", subject=())
        for label in labels:
            users[str(label), (label.language or "").lower()].add(term)
    for (text, language), sharing in sorted(users.items()):
        for term in sorted(sharing, key=str):
            others = ", ".join(str(t) for t in sorted(sharing - {term}, key=str))
            if others:
                ctx.add(
                    "OBO004",
                    term,
                    f"Label {_quote(text)} is also used by {others}.",
                    confidence="certain",
                    subject=(text, language),
                )


def _ro_duplicates(ctx: RuleContext, deprecated: frozenset[URIRef]) -> None:
    g = ctx.g
    for prop in _ordered(ctx.context.subjects_by_type.get(OWL.ObjectProperty, frozenset())):
        if not (isinstance(prop, URIRef) and ctx.local(prop)) or prop in deprecated:
            continue
        for label in _texts(g, prop, RDFS.label):
            target = RO_RELATIONS.get(" ".join(str(label).lower().split()))
            ro = URIRef(OBO_NS + target) if target else None
            if ro is None or prop == ro:
                continue
            linked = any(
                (a, predicate, b) in g
                for predicate in (RDFS.subPropertyOf, OWL.equivalentProperty)
                for a, b in ((prop, ro), (ro, prop))
            )
            if not linked:
                ctx.add(
                    "OBO005",
                    prop,
                    f"Object property labelled {_quote(str(label))} duplicates the existing relation {ro}.",
                    subject=(str(label), ro),
                )


def _definition_sources(ctx: RuleContext, terms: list[URIRef], deprecated: frozenset[URIRef]) -> None:
    g = ctx.g
    sourced: set[tuple[Node, Node]] = set()
    for axiom in g.subjects(RDF.type, OWL.Axiom):
        if (axiom, OWL.annotatedProperty, IAO_DEFINITION) in g and any(
            (axiom, p, None) in g for p in DEFINITION_PROVENANCE
        ):
            sourced.update(
                (s, t) for s in g.objects(axiom, OWL.annotatedSource) for t in g.objects(axiom, OWL.annotatedTarget)
            )
    for term in terms:
        if term in deprecated or _has_value(g, term, TERM_PROVENANCE):
            continue
        if any((term, d) not in sourced for d in _texts(g, term, IAO_DEFINITION)):
            ctx.add(
                "OBO006",
                term,
                "Definition has no source (oboInOwl:hasDbXref, obo:IAO_0000119, dcterms:source or dc:source).",
            )


def _obsolescence(ctx: RuleContext, terms: list[URIRef], deprecated: frozenset[URIRef]) -> None:
    for term in terms:
        if term in deprecated and not _has_value(ctx.g, term, OBSOLESCENCE_REMEDIES):
            ctx.add(
                "OBO007",
                term,
                "Obsolete term has no obsolescence reason, replacement or consider annotation.",
                confidence="certain",
            )


def _superclass_edges(ctx: RuleContext) -> dict[URIRef, set[URIRef]]:
    g = ctx.g
    parents: dict[URIRef, set[URIRef]] = defaultdict(set)
    for c, p in g.subject_objects(RDFS.subClassOf):
        if isinstance(c, URIRef) and isinstance(p, URIRef):
            parents[c].add(p)
    for c, e in g.subject_objects(OWL.equivalentClass):
        if isinstance(c, URIRef) and isinstance(e, URIRef):
            parents[c].add(e)
            parents[e].add(c)
        elif isinstance(c, URIRef):
            for head in g.objects(e, OWL.intersectionOf):
                parents[c].update(i for i in list_items(g, head) or [] if isinstance(i, URIRef))
    return parents


def _closure(seeds: Iterable[URIRef], children: dict[URIRef, set[URIRef]]) -> set[URIRef]:
    seen: set[URIRef] = set()
    stack = list(seeds)
    while stack:
        node = stack.pop()
        if node not in seen:
            seen.add(node)
            stack.extend(children.get(node, ()))
    return seen


def _bfo_placement(ctx: RuleContext, deprecated: frozenset[URIRef]) -> None:
    parents = _superclass_edges(ctx)
    nodes = set(parents) | {p for ps in parents.values() for p in ps} | set(ctx.classes)
    children: dict[URIRef, set[URIRef]] = defaultdict(set)
    for child, ps in parents.items():
        for parent in ps:
            children[parent].add(child)
    bfo = {n for n in nodes if str(n).startswith(BFO_PREFIX)}
    # Only a class with no asserted superclass can be reported, and such a class is settled only by being BFO
    # itself (a chain leaving the graph at an undeclared term always gives it a superclass).
    settled = _closure(bfo, children)
    for cls in sorted(ctx.classes, key=str):
        if cls not in settled and cls not in deprecated and not parents.get(cls, set()) - {OWL.Thing}:
            ctx.add("OBO008", cls, "Class has no asserted superclass and no path to a BFO class.")


def _synonym_scope(ctx: RuleContext) -> None:
    for predicate in UNSCOPED_SYNONYMS:
        for s, o in sorted(ctx.g.subject_objects(predicate), key=lambda pair: (str(pair[0]), str(pair[1]))):
            if isinstance(s, URIRef) and ctx.local(s) and isinstance(o, Literal) and str(o).strip():
                ctx.add(
                    "OBO009", s, f"Synonym {_quote(str(o))} ({predicate}) has no scope.", subject=(predicate, str(o))
                )


def _module_imports(ctx: RuleContext) -> None:
    for ontology, target in sorted(ctx.g.subject_objects(OWL.imports), key=lambda pair: (str(pair[0]), str(pair[1]))):
        if str(target) in FOUNDATIONAL_IMPORTS:
            continue
        if isinstance(target, URIRef) and any(p.fullmatch(str(target)) for p in FULL_IMPORT_PATTERNS):
            ctx.add(
                "OBO010", ontology, f"Import {target} is a whole ontology, not an import module.", subject=(target,)
            )


def _purl_pattern(ctx: RuleContext) -> None:
    for ontology in sorted(ctx.ontologies, key=str):
        match = ONTOLOGY_PATTERN.fullmatch(str(ontology))
        if match is None:
            ctx.add(
                "OBO011",
                ontology,
                f"Ontology IRI {ontology} does not follow the OBO PURL pattern {OBO_NS}<id>.owl.",
                confidence="certain",
                subject=(),
            )
        for version in _ordered(ctx.g.objects(ontology, OWL.versionIRI)):
            found = VERSION_PATTERN.fullmatch(str(version))
            if not isinstance(version, URIRef) or found is None or (match and found.group(1) != match.group(1)):
                ctx.add(
                    "OBO011",
                    ontology,
                    f"Version IRI {value_text(version)} does not follow {OBO_NS}<id>/releases/YYYY-MM-DD/<id>.owl.",
                    confidence="certain",
                    subject=(OWL.versionIRI, version),
                )


def _label_conventions(ctx: RuleContext, terms: list[URIRef], deprecated: frozenset[URIRef]) -> None:
    for term in terms:
        if term in deprecated:
            continue
        for label in _texts(ctx.g, term, RDFS.label):
            text = str(label)
            shown = _quote(text)
            if text != text.strip() or "  " in text:
                ctx.add(
                    "OBO012",
                    term,
                    f"Label {shown} has leading, trailing or repeated whitespace.",
                    subject=(text, "whitespace"),
                )
            if "_" in text:
                ctx.add("OBO012", term, f"Label {shown} contains an underscore.", subject=(text, "underscore"))


def _definition_case(ctx: RuleContext, terms: list[URIRef], deprecated: frozenset[URIRef]) -> None:
    for term in terms:
        if term in deprecated:
            continue
        for definition in _texts(ctx.g, term, IAO_DEFINITION):
            if str(definition).lstrip()[0].islower():
                ctx.add(
                    "OBO013",
                    term,
                    f"Definition {_quote(str(definition).strip())} starts with a lowercase letter.",
                    subject=(ntriples_literal(definition),),
                )


def _multiple_definitions(ctx: RuleContext, terms: list[URIRef]) -> None:
    for term in terms:
        by_language: dict[str, set[str]] = defaultdict(set)
        for definition in _texts(ctx.g, term, IAO_DEFINITION):
            by_language[(definition.language or "").lower()].add(" ".join(str(definition).split()))
        for language, texts in sorted(by_language.items()):
            if len(texts) > 1:
                where = f"language {language!r}" if language else "no language tag"
                ctx.add(
                    "OBO014",
                    term,
                    f"Term has {len(texts)} distinct textual definitions (obo:IAO_0000115) with {where}.",
                    confidence="certain",
                    subject=(language,),
                )


def _xref_foci(holder: Node, terms: frozenset[URIRef], ctx: RuleContext) -> list[URIRef]:
    """The in-scope terms a ``hasDbXref`` on ``holder`` is about: the holder, or every source of an axiom annotation."""
    if isinstance(holder, URIRef):
        return [holder] if holder in terms else []
    return sorted((o for o in ctx.g.objects(holder, OWL.annotatedSource) if o in terms), key=str)  # type: ignore[misc]


def _xrefs_by_term(
    ctx: RuleContext, terms: list[URIRef], offends: Callable[[Node], bool]
) -> list[tuple[URIRef, Node, str, str]]:
    """The offending ``hasDbXref`` values, once per term they are reported on: (term, value, quoted value, note).

    A value on an axiom annotation is reported on the first in-scope source only, and the note counts the others: OWL 2
    gives an annotated axiom one source, so more are malformed input, and a finding for each would be quadratic in the
    triples.  Each holder's sources are read once.  Values of one term that read the same in the message share one
    note, that of the axiom with the most sources, so they stay one finding as on well-formed input.
    """
    in_scope = frozenset(terms)
    foci: dict[Node, list[URIRef]] = {}
    found: set[tuple[URIRef, Node]] = set()
    others: dict[tuple[URIRef, str], int] = defaultdict(int)  # term and quoted value -> sources not reported
    for holder, value in ctx.g.subject_objects(OIO_DB_XREF):
        if not offends(value):
            continue
        if holder not in foci:
            foci[holder] = _xref_foci(holder, in_scope, ctx)
        if on := foci[holder]:
            found.add((on[0], value))
            key = (on[0], _quote(str(value)))
            others[key] = max(others[key], len(on) - 1)
    rows: list[tuple[URIRef, Node, str, str]] = []
    for term, value in sorted(found, key=lambda pair: (str(pair[0]), str(pair[1]))):
        shown = _quote(str(value))
        more = others[term, shown]
        note = (
            f" Its owl:Axiom has {_count(more, 'other owl:annotatedSource term')}, not reported apart." if more else ""
        )
        rows.append((term, value, shown, note))
    return rows


def _xref_syntax(ctx: RuleContext, terms: list[URIRef]) -> None:
    def offends(value: Node) -> bool:
        return isinstance(value, Literal) and not XREF_PATTERN.fullmatch(str(value))

    for term, value, shown, note in _xrefs_by_term(ctx, terms, offends):
        ctx.add(
            "OBO015",
            term,
            f"Database cross-reference {shown} (oboInOwl:hasDbXref) is not a PREFIX:local CURIE.{note}",
            confidence="certain",
            subject=(OIO_DB_XREF, value),
        )


def _url_xref(ctx: RuleContext, terms: list[URIRef]) -> None:
    def offends(value: Node) -> bool:
        return bool(URL_SHAPED.match(str(value))) if isinstance(value, Literal) else isinstance(value, URIRef)

    for term, value, shown, note in _xrefs_by_term(ctx, terms, offends):
        ctx.add(
            "OBO016",
            term,
            f"Database cross-reference {shown} (oboInOwl:hasDbXref) is a URL or an IRI,"
            f" not a PREFIX:local CURIE.{note}",
            confidence="certain",
            subject=(OIO_DB_XREF, value),
        )


@cache
def _known_prefixes() -> frozenset[str]:
    """The lower-cased database prefixes of ``data/xref_prefixes.txt``."""
    text = resources.files("ontolint").joinpath("data/xref_prefixes.txt").read_text(encoding="utf-8")
    return frozenset(line for line in text.splitlines() if line and not line.startswith("#"))


def _unknown_prefix(ctx: RuleContext, terms: list[URIRef]) -> None:
    """One OBO017 finding per unknown prefix, on the ontology, with counts and at most ``XREF_EXAMPLES`` examples.

    The finding's identity is the rule, the ontology and the prefix as written: a new value with a prefix already
    reported, or another term carrying it, changes the counts and examples of the message, not the baseline entry.

    The counts are those of the distinct (term, value) pairs, a value on an axiom annotation counting once per
    ``owl:annotatedSource`` (not once in all, as in OBO015 and OBO016, where each pair would be a finding), but the
    pairs are not stored: what is kept is each holder's terms and each value's holders, both bounded by the graph's
    triples.  A malformed ``owl:Axiom`` with many sources and many values (the product is quadratic in its triples) is
    counted, not expanded, and quoted by its first terms.
    """
    in_scope = frozenset(terms)
    known = _known_prefixes()
    foci: dict[Node, tuple[str, ...]] = {}  # holder -> its in-scope terms, sorted; computed once per holder
    holders: dict[str, dict[str, set[Node]]] = defaultdict(lambda: defaultdict(set))  # prefix -> value -> holders
    for holder, value in ctx.g.subject_objects(OIO_DB_XREF):
        text = str(value)
        if not isinstance(value, Literal) or not XREF_PATTERN.fullmatch(text) or URL_SHAPED.match(text):
            continue
        prefix = text.partition(":")[0]
        if prefix.casefold() in known:
            continue
        if holder not in foci:
            foci[holder] = tuple(str(term) for term in _xref_foci(holder, in_scope, ctx))
        if foci[holder]:
            holders[prefix][text].add(holder)
    if not holders:
        return
    ontology = min(ctx.ontologies, key=str) if ctx.ontologies else XREF_FOCUS_FALLBACK
    for prefix, by_value in sorted(holders.items()):
        pairs, examples = _xref_pairs(by_value, foci)
        on_terms = len({term for holder in set().union(*by_value.values()) for term in foci[holder]})
        shown = ", ".join(f"{_quote(text)} on <{term}>" for term, text in examples)
        more = f" and {pairs - len(examples):,} more" if pairs > len(examples) else ""
        ctx.add(
            "OBO017",
            ontology,
            f"The prefix {_quote(prefix)}, which the embedded Bioregistry list does not contain, is used by "
            f"{_count(pairs, 'database cross-reference')} (oboInOwl:hasDbXref) on {_count(on_terms, 'term')}: "
            f"{shown}{more}.",
            confidence="heuristic",
            related=[URIRef(term) for term, _ in examples],
            subject=(OIO_DB_XREF, prefix),
        )


def _xref_pairs(
    by_value: dict[str, set[Node]],
    foci: dict[Node, tuple[str, ...]],
) -> tuple[int, list[tuple[str, str]]]:
    """The number of distinct (term, value) pairs and the first ``XREF_EXAMPLES`` of them, without listing them all.

    A value on one holder has that holder's terms, already distinct; a value on several (a term and an axiom
    annotation of it) has their union, computed once per set of holders and kept as a count and its first terms.
    """
    seen: dict[frozenset[Node], tuple[int, tuple[str, ...]]] = {}
    pairs = 0
    candidates: list[tuple[str, str]] = []
    for text, on in by_value.items():
        if len(on) == 1:
            sources = foci[next(iter(on))]  # a sorted tuple of term IRIs: the slice keeps items, not characters
            count, first = len(sources), sources[:XREF_EXAMPLES]
        else:
            key = frozenset(on)
            if key not in seen:
                union = {term for holder in on for term in foci[holder]}
                seen[key] = (len(union), tuple(heapq.nsmallest(XREF_EXAMPLES, union)))
            count, first = seen[key]
        pairs += count
        candidates.extend((term, text) for term in first)
    return pairs, heapq.nsmallest(XREF_EXAMPLES, candidates)


def _count(number: int, noun: str) -> str:
    return f"{number:,} {noun}{'' if number == 1 else 's'}"


def run(ctx: RuleContext) -> None:
    """Emit OBO001-OBO017."""
    terms = _terms(ctx)
    deprecated = _deprecated(ctx)
    _identifier_pattern(ctx, terms, deprecated)
    _required_metadata(ctx)
    _definitions(ctx, terms, deprecated)
    _labels(ctx, terms, deprecated)
    _ro_duplicates(ctx, deprecated)
    _definition_sources(ctx, terms, deprecated)
    _obsolescence(ctx, terms, deprecated)
    _bfo_placement(ctx, deprecated)
    _synonym_scope(ctx)
    _module_imports(ctx)
    _purl_pattern(ctx)
    _label_conventions(ctx, terms, deprecated)
    _definition_case(ctx, terms, deprecated)
    _multiple_definitions(ctx, terms)
    _xref_syntax(ctx, terms)
    _url_xref(ctx, terms)
    if ctx.wants("OBO017"):  # loads the registry list and reads every xref: only when the rule is selected
        _unknown_prefix(ctx, terms)
