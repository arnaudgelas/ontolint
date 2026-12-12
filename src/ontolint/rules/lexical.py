"""Label, definition, and naming-style rules: LEX001-LEX009.

Every rule reads the asserted graph only (no reasoner, no network).  A *term* is an owned declared class,
property, individual or SKOS concept or scheme (``RuleContext.terms``).  A *label* is a ``Literal`` under
``rdfs:label``, ``skos:prefLabel``, a configured extra label predicate or a predicate below one of them
(``rdfs:subPropertyOf`` and ``owl:equivalentProperty``, ``RuleContext.labels``); ``skos:altLabel`` and
``skos:hiddenLabel`` are below ``rdfs:label`` in the SKOS schema (SKOS Reference 5.3, S11) but never name a
term, so they are not labels here.  A *main* label is a label under ``rdfs:label``, ``skos:prefLabel`` or an
extra, or below ``skos:prefLabel``; a term with none is named by its other labels
(``RuleContext.main_label_predicates``).
A *language* is the lower-cased tag of a literal, ``und`` when it has none.  A *definition* is a value of
``rdfs:comment``, ``skos:definition``, ``dcterms:description``, ``dc:description``, the OBO and PROV
definition predicates, a configured extra and every predicate below one.  Every finding is ``heuristic``
unless said otherwise.  The standards are the SKOS Reference (W3C 2009-08-18), RDF Schema 1.1 (5.4.1
``rdfs:label``, 5.4.2 ``rdfs:comment``: the range of both is ``rdfs:Literal``), RDF 1.1 Concepts (3.3:
literals) and RFC 4647 (3.3.1: basic filtering).  Specifications:

* **LEX001.** An owned term with no ``Literal`` value under a label predicate; a blank label counts (LEX005
  reports it) and a non-literal label does not (LEX013 reports it).  Excluded: a term with
  ``owl:deprecated true`` (METRIC001 counts the same terms).  Confidence ``certain``, but ``heuristic`` when
  the term has a literal under a predicate whose local name contains ``label``, ``name`` or ``title`` that is not
  a label predicate (``ex:hasName``).  Warning: RDFS 5.4.1 makes a label optional, so this is a documentation
  convention.
* **LEX002.** An owned term with no triple under a definition predicate or a SKOS documentation note
  (``skos:note``, ``skos:scopeNote`` and what is below them; the change, editorial and history notes and
  ``skos:example`` document no term, SKOS Reference 7.3 S17 puts them below ``skos:note``).  Any value counts,
  a blank one included (LEX019) and a non-literal one (LEX013).  Excluded: nothing, a deprecated term is judged.
  Confidence ``certain``.  Info: RDFS 5.4.2 makes a comment optional.
* **LEX003.** Per owned term, a language with more than one distinct literal in the *preferred family*:
  ``skos:prefLabel`` and below, or when the term has none, its main labels.  Two literals are one when their
  text, datatype and lower-cased language are equal, so ``"A"`` and
  ``"A"^^xsd:string`` count once (RDF 1.1 Concepts 3.3).
  SKOS Reference 5.4 S14: "A resource has no more than one value of skos:prefLabel per language tag".  Excluded:
  an ``rdfs:label`` beside a ``skos:prefLabel`` (a notation or a specialised label), a sub-property of
  ``rdfs:label`` beside a main label.  Warning: in SKOS the term is then inconsistent (S14 is an integrity
  condition); outside SKOS it is a convention.
* **LEX004.** Several owned terms of one kind (class, property, or other) that share a main label with the same
  language, compared as LEX015, LEX016, LEX017 and LEX020 compare (case folded, inner whitespace collapsed;
  decided in issue #155). One finding per label, focused on the first term and naming the least stripped
  spelling of the group, so identical labels keep the label and the identity they had. Excluded: a blank label,
  a label starting with ``obsolete``, a deprecated term, a SKOS collection or scheme. Info: a repeated label may
  be intended (homonyms in separate namespaces).
* **LEX005.** A label (labels as above, ``skos:altLabel`` excluded, see LEX025) that is empty, whitespace or
  differs from its stripped form (any character ``str.strip`` removes).  Confidence ``certain``.  Warning: a
  padded label breaks matching and rendering.
* **LEX006.** An owned term whose main labels hold untagged and language-tagged literals.  Info: policy.
* **LEX007.** Once per vocabulary: the local names of the owned terms, opaque names (IRI015) left out, are sorted
  into ``underscore`` (contains ``_``), ``hyphen`` (contains ``-``), ``camel`` (a lower-case letter followed by
  an upper-case one) and ``other``; the rule fires when more than one style besides ``other`` occurs and there
  are at least ``MINIMUM_STYLE_SAMPLE_SIZE`` names.  There is no configuration, the suggestion's "configured"
  is a leftover.  Info.
* **LEX008.** For each configured language, an owned term with no label (``ctx.labels``) in it.  A tag
  satisfies a range by RFC 4647 3.3.1 basic filtering: ``en-GB`` satisfies ``en``, ``eng`` and a shorter tag do
  not.  An untagged label satisfies none (decided in issue #155: an untagged label is in no language, so a
  vocabulary of untagged labels is reported term by term once a language is configured).  Silent when no
  language is configured.  Info.
* **LEX009.** Per kind (classes, properties), the terms whose first ``rdfs:label`` (sorted by language,
  datatype, text) starts with a letter of the minority case, when at least ``MINIMUM_CAPITALIZATION_SAMPLE``
  labels begin with a letter and ``MAJORITY_PERCENT`` percent of them share one case.  Info: a style review
  of the ontology against its own convention.

Fixtures: ``tests/rule_cases/lexical.py``, ``tests/test_precision_lex_iri.py``, ``tests/test_mutation_rules.py``
and ``tests/test_lex_specification.py``.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import TYPE_CHECKING

from rdflib import Literal, URIRef
from rdflib.namespace import OWL, RDFS, SKOS

from ontolint.catalogue import category_of
from ontolint.models import RuleBackend, RuleScope, RuleSpec, Severity

from .iri_lexical_extras import OPAQUE_NAME
from .support import MINIMUM_STYLE_SAMPLE_SIZE, literal_identity, local_name

if TYPE_CHECKING:
    from .runtime import RuleContext


type LabelIndex = defaultdict[tuple[str, str, str], set[URIRef]]

# LEX009 judges capitalization against the convention the ontology itself follows: it only reports
# deviations from a clear majority (at least ``MAJORITY_PERCENT`` percent of at least
# ``MINIMUM_CAPITALIZATION_SAMPLE`` labels of one term kind).
MINIMUM_CAPITALIZATION_SAMPLE = 10
MAJORITY_PERCENT = 80
LABEL_LIKE = ("label", "name", "title")
# LEX002 also accepts SKOS documentation notes and the predicates below them (``RuleContext.closure``);
# other rules keep ``ctx.descriptions`` (definitions only).  Both closures follow rdfs:subPropertyOf and
# owl:equivalentProperty.  The SKOS schema puts its change, editorial and history notes and
# skos:example below skos:note too; they and the predicates below them document no term, as in 0.12.0,
# where only skos:note and skos:scopeNote did.
DOCUMENTATION_NOTES = (SKOS.scopeNote, SKOS.note)
RECORD_NOTES = frozenset({SKOS.changeNote, SKOS.editorialNote, SKOS.historyNote, SKOS.example})
# Collections (microthesauri) and schemes are named like the concepts they group, so LEX004 skips them.
GROUPING_TYPES = frozenset({SKOS.Collection, SKOS.ConceptScheme})


SPECS: tuple[RuleSpec, ...] = (
    RuleSpec(
        "LEX001",
        "LEX",
        "Term without label",
        Severity.WARNING,
        "Add rdfs:label or an accepted alternative to the declared local term.",
        category_of("LEX001"),
        RuleBackend.RDFLIB,
        RuleScope.TERM,
        "lexical",
    ),
    RuleSpec(
        "LEX002",
        "LEX",
        "Term without definition",
        Severity.INFO,
        "Add a natural-language definition (rdfs:comment, skos:definition, or dcterms:description).",
        category_of("LEX002"),
        RuleBackend.RDFLIB,
        RuleScope.TERM,
        "lexical",
    ),
    RuleSpec(
        "LEX003",
        "LEX",
        "Multiple labels in one language",
        Severity.WARNING,
        "Use one language-specific primary label per term and language.",
        category_of("LEX003"),
        RuleBackend.RDFLIB,
        RuleScope.TERM,
        "lexical",
    ),
    RuleSpec(
        "LEX004",
        "LEX",
        "Duplicate label across terms",
        Severity.INFO,
        "Differentiate labels or formally document and link genuinely equivalent concepts.",
        category_of("LEX004"),
        RuleBackend.RDFLIB,
        RuleScope.VOCABULARY,
        "lexical",
    ),
    RuleSpec(
        "LEX005",
        "LEX",
        "Blank or whitespace-padded label",
        Severity.WARNING,
        "Trim whitespace or replace empty labels.",
        category_of("LEX005"),
        RuleBackend.RDFLIB,
        RuleScope.TERM,
        "lexical",
    ),
    RuleSpec(
        "LEX006",
        "LEX",
        "Mixed plain and language-tagged labels",
        Severity.INFO,
        "Use a consistent label language-tag policy.",
        category_of("LEX006"),
        RuleBackend.RDFLIB,
        RuleScope.VOCABULARY,
        "lexical",
    ),
    RuleSpec(
        "LEX007",
        "LEX",
        "Mixed identifier naming styles",
        Severity.INFO,
        "Use one configured naming convention for comparable term identifiers.",
        category_of("LEX007"),
        RuleBackend.RDFLIB,
        RuleScope.VOCABULARY,
        "lexical",
    ),
    RuleSpec(
        "LEX008",
        "LEX",
        "Missing label in a required language",
        Severity.INFO,
        "Add the required preferred language label.",
        category_of("LEX008"),
        RuleBackend.RDFLIB,
        RuleScope.TERM,
        "lexical",
    ),
    RuleSpec(
        "LEX009",
        "LEX",
        "Label capitalization inconsistent with term kind",
        Severity.INFO,
        "Review capitalization and wording relative to the namespace policy.",
        category_of("LEX009"),
        RuleBackend.RDFLIB,
        RuleScope.TERM,
        "lexical",
    ),
)


def run(ctx: RuleContext) -> None:
    """Run all lexical rules."""
    label_index = _term_labels(ctx)
    _duplicate_labels(ctx, label_index)
    _capitalization(ctx)
    _naming_styles(ctx)


def is_unlabelled(ctx: RuleContext, term: URIRef) -> bool:
    """Return whether LEX001 reports ``term``: no Literal label and not deprecated (METRIC001 counts the same)."""
    has_label = any(isinstance(o, Literal) for p in ctx.labels for o in ctx.g.objects(term, p))
    return not has_label and (term, OWL.deprecated, Literal(True)) not in ctx.g


def _term_labels(ctx: RuleContext) -> LabelIndex:
    """Check per-term labels and descriptions; return an index of normalized labels."""
    g = ctx.g
    label_index: LabelIndex = defaultdict(set)
    documentation = dict.fromkeys((*ctx.descriptions, *ctx.closure.below(DOCUMENTATION_NOTES, RECORD_NOTES)))
    for term in sorted(ctx.terms, key=str):
        labels = {o for p in ctx.labels for o in g.objects(term, p) if isinstance(o, Literal)}
        main = {o for p in ctx.main_label_predicates(term) for o in g.objects(term, p) if isinstance(o, Literal)}
        if is_unlabelled(ctx, term):
            ctx.add("LEX001", term, "Term has no label.", confidence=_missing_label_confidence(ctx, term))
        if not any((term, p, None) in g for p in documentation):
            ctx.add("LEX002", term, "Term has no description or definition.", confidence="certain")
        _language_checks(ctx, term, labels, main, label_index)
    return label_index


def _missing_label_confidence(ctx: RuleContext, term: URIRef) -> str:
    """Return ``certain`` unless the term has a literal under a label-like predicate we do not recognise."""
    for predicate, value in ctx.g.predicate_objects(term):
        if (
            isinstance(value, Literal)
            and predicate not in ctx.labels
            and any(word in str(predicate).rsplit("/", 1)[-1].rsplit("#", 1)[-1].casefold() for word in LABEL_LIKE)
        ):
            return "heuristic"
    return "certain"


def _language_checks(
    ctx: RuleContext, term: URIRef, labels: set[Literal], main: set[Literal], label_index: LabelIndex
) -> None:
    """LEX005 and LEX008 read every label (``ctx.labels``); LEX003, LEX004 and LEX006 the main ones.

    See ``RuleContext.main_label_predicates`` for which labels are main.
    """
    for o in sorted(labels, key=str):
        if not str(o).strip() or str(o) != str(o).strip():
            ctx.add("LEX005", term, f"Blank or padded label: {str(o)!r}.", confidence="certain", subject=(str(o),))
    by_language: defaultdict[str, list[Literal]] = defaultdict(list)
    for o in main:
        language = (o.language or "und").lower()
        by_language[language].append(o)
        text = str(o).strip()
        if _indexable_label(ctx, term, text):
            for kind in _kinds(ctx, term):
                label_index[(text, language, kind)].add(term)
    _multiple_labels(ctx, term, main)
    if len(by_language) > 1 and "und" in by_language:
        ctx.add("LEX006", term, "Mixed plain and language-tagged preferred labels.")
    present = {(o.language or "und").lower() for o in labels}
    for lang in ctx.policy.languages:
        # RFC 4647 3.3.1 basic filtering: the range ``en`` matches ``en-GB`` (LEX022 and LEX023 agree).
        if not any(tag == lang or tag.startswith(lang + "-") for tag in present):
            ctx.add("LEX008", term, f"Missing preferred label in language {lang}.", subject=(lang,))


def _multiple_labels(ctx: RuleContext, term: URIRef, labels: set[Literal]) -> None:
    """LEX003 counts one label family: skos:prefLabel, or the other label properties when there is none.

    A notation-prefixed rdfs:label next to a prefLabel is the same label, not a second one.  ``labels``
    are the main labels (see ``_language_checks``); the preferred family is skos:prefLabel and the
    predicates below it (``ctx.preferred_labels``).
    """
    preferred = {o for p in ctx.preferred_labels for o in ctx.g.objects(term, p) if isinstance(o, Literal)}
    family: defaultdict[str, set[tuple[str, str | None]]] = defaultdict(set)
    for o in preferred or labels:
        # RDF 1.1 Concepts 3.3: "A" and "A"^^xsd:string are one literal, counted once.
        family[(o.language or "und").lower()].add(literal_identity(o))
    for lang, values in family.items():
        if (count := len(values)) > 1:
            ctx.add("LEX003", term, f"{count} labels for language {lang}.", subject=(lang,))


def _kinds(ctx: RuleContext, term: URIRef) -> tuple[str, ...]:
    kinds = tuple(kind for kind, group in (("class", ctx.classes), ("property", ctx.properties)) if term in group)
    return kinds or ("other",)


def _indexable_label(ctx: RuleContext, term: URIRef, text: str) -> bool:
    """Deprecated terms, collections, schemes and labels starting with ``obsolete`` legitimately repeat labels."""
    return (
        bool(text)
        and not text.casefold().startswith("obsolete")
        and (term, OWL.deprecated, Literal(True)) not in ctx.g
        and not ctx.context.types_by_subject.get(term, frozenset()) & GROUPING_TYPES
    )


def _duplicate_labels(ctx: RuleContext, label_index: LabelIndex) -> None:
    """One finding per label shared by several terms, compared as LEX015, LEX016, LEX017 and LEX020 do (case
    folded, inner whitespace collapsed; issue #155).  The label shown, and the subject, is the least stripped
    spelling in the group, so a group of identical labels keeps the label and the identity it had when only
    stripped text was compared.
    """
    groups: defaultdict[tuple[str, str, str], tuple[set[str], set[URIRef]]] = defaultdict(lambda: (set(), set()))
    for (label, lang, kind), terms in label_index.items():
        spellings, owners = groups[(" ".join(label.split()).casefold(), lang, kind)]
        spellings.add(label)
        owners.update(terms)
    for _key, (spellings, terms) in sorted(groups.items(), key=lambda item: (min(item[1][0]), item[0][1], item[0][2])):
        if len(terms) > 1:
            lang, kind = _key[1], _key[2]
            duplicate_label = min(spellings)
            ctx.add(
                "LEX004",
                sorted(terms, key=str)[0],
                f"Duplicate label {duplicate_label!r}@{lang} for " + ", ".join(map(str, sorted(terms, key=str)[:5])),
                related=terms,
                subject=(duplicate_label, lang, kind),
            )


def _label_sort_key(label: Literal) -> tuple[str, str, str]:
    language = label.language if label.language is not None else ""
    datatype = str(label.datatype) if label.datatype is not None else ""
    return language, datatype, str(label)


def _first_label(ctx: RuleContext, term: URIRef) -> str:
    labels = sorted(
        (label for label in ctx.g.objects(term, RDFS.label) if isinstance(label, Literal)),
        key=_label_sort_key,
    )
    return str(labels[0]) if labels else ""


def _capitalization(ctx: RuleContext) -> None:
    # Conventions differ per ontology (OBO labels are lower case, FOAF's are sentence case), so only
    # labels deviating from a clear majority of the ontology's own labels are reported.
    for kind, terms in (("Class", ctx.classes), ("Property", ctx.properties)):
        initials: dict[URIRef, str] = {}
        for term in sorted(terms, key=str):
            label = _first_label(ctx, term)
            if label and label[0].isalpha():
                initials[term] = "upper" if label[0].isupper() else "lower"
        total = len(initials)
        if total < MINIMUM_CAPITALIZATION_SAMPLE:
            continue
        counts = Counter(initials.values())
        dominant, count = counts.most_common(1)[0]
        if count * 100 < total * MAJORITY_PERCENT:
            continue
        for term, case in initials.items():
            if case != dominant:
                ctx.add(
                    "LEX009",
                    term,
                    f"{kind} label begins with {case} case, but {count} of {total} {kind.lower()} labels "
                    f"begin with {dominant} case (style review).",
                    subject=(kind,),
                )


def _naming_styles(ctx: RuleContext) -> None:
    # Naming is a configurable, non-blocking quality indicator.
    names = [n for n in (local_name(x) for x in ctx.terms) if not OPAQUE_NAME.match(n)]
    styles = Counter(
        "underscore" if "_" in n else "hyphen" if "-" in n else "camel" if re.search(r"[a-z][A-Z]", n) else "other"
        for n in names
    )
    meaningful = [style for style in styles if style != "other"]
    if len(meaningful) > 1 and len(names) >= MINIMUM_STYLE_SAMPLE_SIZE:
        ctx.add("LEX007", "(vocabulary)", f"Mixed identifier styles: {dict(sorted(styles.items()))}.", subject=())
