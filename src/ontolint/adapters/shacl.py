"""pySHACL adapter: SHACL validation results become SHACL001 findings.

Validation runs under :func:`ontolint.loader.network_disabled`, which patches process-global socket functions
under a lock: validations from several threads of one process are serialised, as parses are.  With a time budget
(:func:`bounded_shacl_issues`) it runs in a :mod:`ontolint.worker` process that is stopped when the budget is
exhausted; the worker answers with finished findings as JSON, which equal the in-process ones because blank nodes
are named by their content, never by their label, and pySHACL's text for a blank node in a message depends on the graph
alone (:mod:`ontolint.adapters.blank_node_text`).
"""

from __future__ import annotations

import contextlib
import inspect
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, fields
from typing import Any

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.extras.shacl import SHACLPathError, parse_shacl_path
from rdflib.namespace import RDF, SH
from rdflib.term import Node

from ontolint.adapters.blank_node_text import blank_node_text_by_content
from ontolint.loader import network_disabled
from ontolint.models import Evidence, EvidenceValue, Finding, plain_evidence
from ontolint.redaction import clip, redact_userinfo
from ontolint.rules.shacl_quality import (
    has_path_defect,
    has_unique_lang_scope_defect,
    is_node_shape_with_path,
    property_shape_nodes,
)
from ontolint.rules.specs import FIXES
from ontolint.rules.support import ntriples_literal, stable_blank_id
from ontolint.worker import WorkerFailed, WorkerGone, WorkerTimeout, decode_graph, encode_graph, run_bounded

MAX_LIST_LENGTH = 400
"""Longest rdf:list the SHACL backend is asked to validate (pySHACL meta-validation is quadratic in it)."""
MAX_LIST_COST = 160_000
"""Bound on the sum over lists of ``length ** 2`` (a few seconds of pySHACL work)."""

_BAD_IRI_CHARS = frozenset('<>" {}|\\^`')
"""The characters ``rdflib`` refuses to serialise in an IRI (``rdflib.term._is_valid_uri``)."""


SEVERITIES: dict[Node, str] = {SH.Violation: "error", SH.Warning: "warning", SH.Info: "info"}
"""Finding severity for each standard ``sh:resultSeverity``; any other (custom) severity is an error."""

MAX_PATH_DEPTH = 32
"""Deepest nesting of SHACL path constructors spelled in evidence; a deeper ``sh:resultPath`` is malformed."""
MAX_PATH_SIZE = 1_000
"""Most path nodes and list cells walked for one ``sh:resultPath``, counted again each time a shared part is."""
MAX_DETAIL_DEPTH = 8
"""Deepest ``sh:detail`` nesting copied into evidence; results below it are not copied: the evidence of the deepest
one kept says ``detailTruncated`` and text says ``(further nested results omitted)``.  Their top-level result is
still a finding, and the background filter still looks at them (:data:`MAX_DETAIL_WALK`)."""
MAX_DETAIL_WALK = 100_000
"""Most results the background filter walks through ``sh:detail`` for one report, all its results together; a result
whose walk would exceed it is kept (:attr:`ShaclResult.complete`)."""
MALFORMED_PATH = "(malformed path)"
"""The ``resultPath`` evidence of a path that is not a well-formed, bounded SHACL path."""

_FIELDS = (
    ("focusNode", SH.focusNode),
    ("resultPath", SH.resultPath),
    ("value", SH.value),
    ("sourceShape", SH.sourceShape),
    ("sourceConstraintComponent", SH.sourceConstraintComponent),
    ("sourceConstraint", SH.sourceConstraint),
    ("detail", SH.detail),
    ("resultMessage", SH.resultMessage),
    ("resultSeverity", SH.resultSeverity),
)
"""Each evidence key and the result property it holds, in the order of the SHACL result table (SHACL 3.6.2).

SHACL-AF result annotations (``sh:resultAnnotation``, SHACL Advanced Features section 4) are not here: pySHACL 0.40.2
does not write them.  When the annotation canaries of ``tests/test_shacl_evidence.py`` fail, a pySHACL upgrade writes
them: map them here, update the evidence key list in README "Optional SHACL validation" and ``rules/external.py``,
and update ``test_each_evidence_key_is_the_local_name_of_its_shacl_property``.
"""
EVIDENCE_FIELDS = frozenset(predicate for _key, predicate in _FIELDS)
"""Every validation result property SHACL001 keeps (all but ``rdf:type``)."""
_RESULT_KEY = ("sourceShape", "sourceConstraintComponent", "resultPath", "value", "sourceConstraint")
_PATH_LINKS = (SH.inversePath, SH.alternativePath, SH.zeroOrMorePath, SH.oneOrMorePath, SH.zeroOrOnePath, RDF.first)
"""The path constructors (and the list items of a sequence or alternative) nested one level below a path node."""


class ShapesRejected(ValueError):
    """An input graph would make pySHACL crash or run for minutes; it is refused before validation."""


MAX_RESULT_LINES = 20
"""Most MetaSHACL results :class:`ShapesNotWellFormed` lists; the rest are counted."""
MAX_RESULT_LINE = 300
"""Longest result line before its pointer, as many characters as a rule run's detail takes in the Markdown summary."""
ELLIPSIS = "..."
_SHQ_COMPONENT_PATHS: dict[tuple[str, URIRef], str] = {
    **{("DatatypeConstraintComponent", p): "SHQ008" for p in (SH.minCount, SH.maxCount, SH.minLength, SH.maxLength)},
    **{("NodeKindConstraintComponent", p): "SHQ022" for p in (SH.targetClass, SH.targetSubjectsOf, SH.targetObjectsOf)},
    ("NodeKindConstraintComponent", SH.severity): "SHQ014",
    ("MaxCountConstraintComponent", SH.severity): "SHQ014",
}
"""``(constraint component, result path)`` of a MetaSHACL result and the SHQ rule that reports the same defect on the
same shape (see :func:`_pointer`); a pair that is not here has no rule, or one that does not always fire."""


class ShapesNotWellFormed(RuntimeError):
    """The shapes graph does not conform to SHACL-SHACL (SHACL's own shapes for shapes graphs).

    pySHACL refuses it before validating any data, so SHACL001 has no verdict (the rule is ``failed``, exit ``2``),
    but the defect is the user's, not a tool crash: the message is :attr:`summary` and one line per result, so the
    report prints each result once instead of pySHACL's whole validation report.  A line is ``<focus>: <path>:
    <message>`` (no path for a node-level result), masked, cut at :data:`MAX_RESULT_LINE` characters and ended by
    ``(SHQnnn)`` when that rule reports the same defect.

    A shapes graph that pySHACL's loader refuses for a node shape with ``sh:path`` (``ShapeLoadError``: SHACL-SHACL
    accepts it) is the same kind of user defect and is raised the same way, with its own :attr:`summary`.
    """

    summary = "the shapes graph does not conform to SHACL-SHACL"

    def __init__(self, results: tuple[str, ...], summary: str | None = None) -> None:
        self.summary = summary or self.summary
        super().__init__("\n".join((self.summary, *results)))
        self.results = results


def _first_unserialisable_iri(graph: Graph) -> str | None:
    seen: set[str] = set()
    for triple in graph:
        for term in triple:
            if isinstance(term, URIRef) and term not in seen:
                seen.add(term)
                if not _BAD_IRI_CHARS.isdisjoint(term):
                    return str(term)
    return None


def _check_iris(graph: Graph, name: str) -> None:
    bad = _first_unserialisable_iri(graph)
    if bad is not None:
        raise ShapesRejected(f"{name} contains an IRI that cannot be serialised: {clip(bad, 80)!r}")


@dataclass
class _Lists:
    """The rdf:list structure of one graph and the cells the checks have walked so far."""

    name: str
    rest: dict[Node, Node]
    cells: set[Node]
    reached: set[Node] = field(default_factory=set[Node])


def _walk_list(head: Node, lists: _Lists, *, strict: bool) -> int:
    """Walk one list from ``head`` and return its length; reject cycles, and in strict mode sharing and length."""
    length, cell = 0, head
    walk: set[Node] = set()
    while cell != RDF.nil and cell in lists.cells:
        if cell in walk:
            raise ShapesRejected(f"{lists.name} contains a cyclic rdf:list (rdf:rest loops back)")
        if cell in lists.reached:
            if strict:
                raise ShapesRejected(f"{lists.name} contains an rdf:list cell shared by several lists")
            break  # a shared tail is legal RDF; the cells beyond it were already walked
        walk.add(cell)
        lists.reached.add(cell)
        length += 1
        if strict and length > MAX_LIST_LENGTH:
            raise ShapesRejected(f"{lists.name} contains an rdf:list longer than {MAX_LIST_LENGTH} items")
        cell = lists.rest.get(cell, RDF.nil)
    return length


def _check_lists(graph: Graph, name: str, *, strict: bool) -> None:
    rest: dict[Node, Node] = {}
    indegree: Counter[Node] = Counter()
    for cell, _, tail in graph.triples((None, RDF.rest, None)):
        if cell in rest and rest[cell] != tail:
            raise ShapesRejected(f"{name} contains an rdf:list cell with several rdf:rest values")
        rest[cell] = tail
        indegree[tail] += 1
    lists = _Lists(name, rest, set(rest) | {s for s, _, _ in graph.triples((None, RDF.first, None))})
    cost = 0
    for head in (c for c in lists.cells if indegree[c] == 0):
        length = _walk_list(head, lists, strict=strict)
        cost += length * length
        if strict and cost > MAX_LIST_COST:
            raise ShapesRejected(f"{name} contains too many long rdf:lists to validate in reasonable time")
    if lists.reached != lists.cells - {RDF.nil}:
        raise ShapesRejected(f"{name} contains a cyclic rdf:list (rdf:rest loops back)")


def check_graph(graph: Graph, name: str, *, strict: bool = True) -> None:
    """Raise :class:`ShapesRejected` unless pySHACL can process ``graph`` safely (linear time, no recursion).

    Every check looks for IRIs rdflib cannot serialise and for cyclic lists. ``strict`` (the shapes graph)
    additionally rejects shared, overlong or numerous long lists, because pySHACL's meta-validation of the
    shapes walks each list once per internal result, which is quadratic in the list length.
    """
    _check_iris(graph, name)
    _check_lists(graph, name, strict=strict)


def _name(graph: Graph, node: Node | None) -> str:
    """Name a report node: a blank node by its content-stable identity in ``graph``, never its parser label.

    Inline shapes (``sh:property [ ... ]``) and blank focus nodes get new labels on every parse; using the
    label would change the message, and so the baseline fingerprint, from one run to the next.
    """
    if node is None:
        return "(unknown)"
    if isinstance(node, BNode):
        return stable_blank_id(graph, node)
    return str(node)


def _term(graph: Graph, node: Node) -> str:
    """A data term as evidence: a literal in N-Triples (never confused with an IRI), any other node as :func:`_name`."""
    return ntriples_literal(node) if isinstance(node, Literal) else _name(graph, node)


def _check_path(graph: Graph, node: Node) -> None:
    """Raise :class:`SHACLPathError` unless the path below ``node`` is acyclic and within the depth and size bounds.

    rdflib's parser recurses once per nesting level and expands a shared part each time it is reached, and
    the report is input like any other graph, so this walk comes first (iteratively).
    """
    stack: list[tuple[Node, int, frozenset[Node]]] = [(node, 0, frozenset())]
    size = 0
    while stack:
        current, depth, above = stack.pop()
        size += 1
        if size > MAX_PATH_SIZE or depth > MAX_PATH_DEPTH or current in above:
            raise SHACLPathError("the path is cyclic, too deep or too large")
        if isinstance(current, BNode):
            above |= {current}
            stack.extend((child, depth + 1, above) for link in _PATH_LINKS for child in graph.objects(current, link))
            stack.extend((tail, depth, above) for tail in graph.objects(current, RDF.rest))


def _path_text(report: Graph, sg: Graph, node: Node) -> str:
    """``sh:resultPath`` as evidence: a predicate path's IRI, any other path in SPARQL 1.1 property-path syntax."""
    if isinstance(node, URIRef):
        return str(node)
    for graph in (report, sg):  # pySHACL copies a complex path into the report; the shapes graph is a fallback
        try:
            _check_path(graph, node)
            return parse_shacl_path(graph, node).n3()
        except (SHACLPathError, TypeError, ValueError):
            continue
    return MALFORMED_PATH


def _canonical(evidence: Evidence) -> str:
    """The sort key of an evidence object: its JSON, keys in field order, characters unescaped (code-point order)."""
    return json.dumps(evidence, ensure_ascii=False)


@dataclass(frozen=True)
class _Report:
    """A validation report with the graphs its terms are named in."""

    graph: Graph
    data: Graph
    shapes: Graph


def _evidence(report: _Report, result: Node, depth: int = 0, above: frozenset[Node] = frozenset()) -> Evidence:
    """Every result property of :data:`_FIELDS` of one validation result, keyed by its SHACL name; one the report
    lacks is omitted.

    Data terms (focus node, value) are named in the data graph and shapes terms in the shapes graph, as the
    finding names them.  ``sh:detail`` results are nested, sorted, at most :data:`MAX_DETAIL_DEPTH` deep and
    never around a cycle; ``detailTruncated`` (``"true"``) marks the result whose nested results were cut at the bound.
    """
    evidence: dict[str, EvidenceValue] = {}
    for key, predicate in _FIELDS:
        values = list(report.graph.objects(result, predicate))
        if not values:
            continue
        if key == "resultMessage":  # the lexical forms, as in the finding's message (language tags dropped)
            evidence[key] = tuple(sorted(map(str, values)))
        elif key == "detail":
            inside = above | {result}
            nested = (
                [_evidence(report, d, depth + 1, inside) for d in values if d not in inside]
                if depth < MAX_DETAIL_DEPTH
                else []
            )
            if nested:
                evidence[key] = tuple(sorted(nested, key=_canonical))
            if depth >= MAX_DETAIL_DEPTH and any(d not in inside for d in values):
                evidence["detailTruncated"] = "true"  # a result was cut here; one only going back up is no cut
        # The single-valued fields below take one value, arbitrarily, if a (non-pySHACL) report gives several.
        elif key in ("focusNode", "value"):
            evidence[key] = _term(report.data, values[0])
        elif key == "resultPath":
            evidence[key] = _path_text(report.graph, report.shapes, values[0])
        else:
            evidence[key] = _name(report.shapes, values[0])
    return evidence


def shacl_result_key(evidence: Evidence) -> tuple[str, ...]:
    """What tells one SHACL result from another of the same shape on the same focus, ``""`` for a missing part.

    ``(sourceShape, sourceConstraintComponent, resultPath, value, sourceConstraint)``: the structured subject of a
    SHACL001 finding, independent of the message wording.
    """
    return tuple(value if isinstance(value := evidence.get(key, ""), str) else "" for key in _RESULT_KEY)


@dataclass
class _Walk:
    """What is left of :data:`MAX_DETAIL_WALK` for one report."""

    left: int = field(default_factory=lambda: MAX_DETAIL_WALK)


@dataclass(frozen=True)
class ShaclResult:
    """A SHACL001 finding with the foci of the results nested in its ``sh:detail``, at every depth."""

    finding: Finding
    foci: frozenset[str]
    """The ``sh:focusNode`` of each result nested below the finding's, spelled as the evidence spells a term and
    masked as it is (an IRI as is, a blank node by its content-stable id, a literal in N-Triples)."""
    complete: bool
    """False when the walk ran over :data:`MAX_DETAIL_WALK`: ``foci`` then holds only what it reached."""


def _detail_foci(report: _Report, result: Node, walk: _Walk) -> tuple[frozenset[str], bool]:
    """The foci of every result below ``result`` through ``sh:detail``, read from the report and not from the
    evidence, so the depth bound of the evidence does not hide any.

    Iterative, each result once (a cycle ends), and bounded by what is left of ``walk``: ``False`` when it ran out.
    """
    foci: set[str] = set()
    seen = {result}
    stack = [result]
    while stack:
        for nested in report.graph.objects(stack.pop(), SH.detail):
            if nested in seen:
                continue
            if walk.left <= 0:
                return frozenset(foci), False
            walk.left -= 1
            seen.add(nested)
            stack.append(nested)
            foci.update(
                redact_userinfo(_term(report.data, focus)) for focus in report.graph.objects(nested, SH.focusNode)
            )
    return frozenset(foci), True


def _results(report: Graph) -> set[Node]:
    """The validation results of ``report``: the ``sh:result`` values of its ``sh:ValidationReport`` (SHACL 3.6.1.2).

    A result nested with ``sh:detail`` explains another (SHACL 3.5, 4.7.1) and is only that result's evidence,
    although pySHACL types it ``sh:ValidationResult`` too.  Only a report node that is the object of no triple is
    read: pySHACL copies into the report every triple reachable from a blank ``sh:value`` or ``sh:focusNode``,
    so a data value shaped like a report (always the object of the triple that holds it) must not add findings.
    Only a report with no ``sh:ValidationReport`` node at all (never pySHACL's) falls back to every node typed
    ``sh:ValidationResult``: one that has a report node and no root listing a result has no result to read.
    """
    reports = set(report.subjects(RDF.type, SH.ValidationReport))
    if not reports:
        return set(report.subjects(RDF.type, SH.ValidationResult))
    return {r for node in reports if (None, None, node) not in report for r in report.objects(node, SH.result)}


def _short(iri: str) -> str:
    """A result path as the SHACL vocabulary's ``sh:`` name when it is one."""
    return "sh:" + iri.removeprefix(str(SH)) if iri.startswith(str(SH)) else iri


def _pointer(
    sg: Graph, focus: Node | None, component: str, path: Node | None, property_shapes: set[Node]
) -> str | None:
    """The SHQ rule that reports the defect of one MetaSHACL result on its shape, or ``None``.

    A shapes graph that breaks SHACL-SHACL through a pair of :data:`_SHQ_COMPONENT_PATHS` breaks the condition of
    exactly that rule.  SHQ023 is told by its own condition (:func:`has_path_defect`), because the results that
    follow from a shape's paths do not name one pair: a node shape with a path (``sh:maxCount 0`` of SHACL 2.2) has
    the same result as a property shape with two.  They are the ``sh:path`` cardinality results and the ``sh:xone``
    of a shape that is neither a node nor a property shape, which has no path.
    That ``sh:xone`` is also SHQ012's when the shape has ``sh:uniqueLang`` and is no property shape (SHACL 4.4.5), a
    defect no other rule reports, whatever else the shape lacks.
    """
    if focus is None:
        return None
    if path is None:
        follows = component == "XoneConstraintComponent"
    else:
        follows = path == SH.path and component in ("MinCountConstraintComponent", "MaxCountConstraintComponent")
    if follows and has_path_defect(sg, focus, property_shapes):
        return "SHQ023"
    if (
        path is None
        and component == "XoneConstraintComponent"
        and has_unique_lang_scope_defect(sg, focus, property_shapes)
    ):
        return "SHQ012"
    return _SHQ_COMPONENT_PATHS.get((component, path)) if isinstance(path, URIRef) else None


def _local(report: Graph, result: Node) -> str:
    """The local name of a result's constraint component (``MinCountConstraintComponent``), ``""`` if it has none."""
    component = next(report.objects(result, SH.sourceConstraintComponent), None)
    return str(component).rpartition("#")[2] if component is not None else ""


def _metashacl_lines(report: Graph, sg: Graph) -> tuple[str, ...]:
    """One sorted line per MetaSHACL result of ``report``, at most :data:`MAX_RESULT_LINES` and a count of the rest."""
    property_shapes = property_shape_nodes(sg)
    lines: list[str] = []
    for result in _results(report):
        path_node = next(report.objects(result, SH.resultPath), None)
        path = _short(_path_text(report, sg, path_node)) if path_node is not None else None
        component = _local(report, result)
        message = "; ".join(sorted(map(str, report.objects(result, SH.resultMessage)))) or component or "(no message)"
        focus_node = next(report.objects(result, SH.focusNode), None)
        parts = (_name(sg, focus_node), path, " ".join(message.split()))  # one line, whatever pySHACL wrote
        line = clip(": ".join(part for part in parts if part), MAX_RESULT_LINE, ELLIPSIS)
        rule = _pointer(sg, focus_node, component, path_node, property_shapes)
        lines.append(line if rule is None else f"{line} ({rule})")
    return _capped(lines)


def _capped(lines: list[str]) -> tuple[str, ...]:
    """``lines`` sorted, at most :data:`MAX_RESULT_LINES` and a count of the rest."""
    lines.sort()
    if len(lines) > MAX_RESULT_LINES:
        lines[MAX_RESULT_LINES:] = [f"... and {len(lines) - MAX_RESULT_LINES} more result(s) not shown"]
    return tuple(lines)


def _meta_validate() -> Callable[..., Any] | None:
    """pySHACL's ``meta_validate``; ``None`` when this pySHACL does not export it or it does not take the arguments
    :func:`_metashacl_verdict` passes, and only then: the caller has ``meta_shacl=True`` instead.  Nothing runs here,
    so a fault raised while ``meta_validate`` runs, an ``ImportError`` included, is never taken for a missing entry
    point (#505)."""
    try:
        from pyshacl.entrypoints import meta_validate  # noqa: PLC0415 -- the same module as ``validate``.
    except ImportError:  # a pySHACL that does not export it
        return None
    try:
        inspect.signature(meta_validate).bind(None, inference="none", advanced=True, abort_on_first=False)
    except TypeError:  # a changed signature is a missing entry point, not a fault to report
        return None
    return meta_validate


def _metashacl_verdict(meta_validate: Callable[..., Any], sg: Graph) -> ShapesNotWellFormed | None:
    """:class:`ShapesNotWellFormed` when ``sg`` does not conform to SHACL-SHACL, ``None`` when it does.

    The one MetaSHACL run of a validation (issue 97).  ``pyshacl.validate(meta_shacl=True)`` runs the same
    ``meta_validate`` but raises with text only, so the results had to be read by running it a second time: the
    failure path cost twice a conforming one, and pySHACL's own copy of the report had to be kept off stderr by a
    process-global logger filter on a prefix match of its message.  Calling ``meta_validate`` here, with the options
    ``validate`` passes it (``inference="none"``; ``advanced`` and ``abort_on_first`` do not change SHACL-SHACL's
    verdict), and then ``validate(meta_shacl=False)`` does the same check once.  It also judges the shapes graph,
    which ``validate``'s ``shacl_graph or data_graph`` does not when that graph is empty.  A report that is no graph
    still refuses the shapes graph, with the summary only.  The price is an import
    from ``pyshacl.entrypoints`` (``meta_validate`` is not in ``pyshacl.__all__``), which is why pyproject bounds
    pySHACL to the series it was verified on (``>=0.40.2,<0.41``) and ``tests/test_metashacl_once.py`` fails when an
    upgrade moves it or changes what it judges.  :func:`_meta_validate` gives the entry point; any fault raised while
    it runs is not caught here.
    """
    conforms, report, _ = meta_validate(sg, inference="none", advanced=True, abort_on_first=False)
    if conforms:
        return None
    return ShapesNotWellFormed(_metashacl_lines(report, sg) if isinstance(report, Graph) else ())


NODE_SHAPE_PATH_SUMMARY = "the shapes graph has a node shape with sh:path, which SHACL forbids"
"""The summary of a shapes graph that pySHACL's loader refuses for a node shape with ``sh:path`` (SHACL 2.2)."""
DUAL_TYPE_SUMMARY = "the shapes graph has a shape typed both sh:NodeShape and sh:PropertyShape, which pySHACL refuses"
"""The summary when the loader refuses a shape typed as both kinds and without ``sh:path`` (issue #137)."""
PROPERTY_SHAPE_NO_PATH_SUMMARY = "the shapes graph has a property shape with no sh:path, which pySHACL refuses"
"""The summary when the loader refuses a shape typed ``sh:PropertyShape`` for its missing ``sh:path``."""
LOADER_REFUSAL_SUMMARY = "the shapes graph has shapes that pySHACL refuses to load"
"""The summary when the shapes graph holds more than one of the three kinds."""
SHAPES_REFUSAL_SUMMARIES = frozenset(
    {
        ShapesNotWellFormed.summary,
        NODE_SHAPE_PATH_SUMMARY,
        DUAL_TYPE_SUMMARY,
        PROPERTY_SHAPE_NO_PATH_SUMMARY,
        LOADER_REFUSAL_SUMMARY,
    }
)
"""Every detail SHACL001 reports for a shapes graph it refuses as the user's defect (``failed``, not a crash).
A new ``*_SUMMARY`` belongs here; ``tests/test_fuzz_workflow.py`` fails when one is missing."""


def _loader_refusal(sg: Graph, failure: Exception) -> ShapesNotWellFormed | None:
    """``failure`` as a :class:`ShapesNotWellFormed` when it is pySHACL's ``ShapeLoadError`` and the shapes graph has
    a shape of one of the three kinds the loader refuses and SHACL-SHACL accepts; ``None`` otherwise.

    * a node shape with an ``sh:path`` (SHACL 2.2 forbids it; SHQ023 reports it, the pointer on its line);
    * a shape typed both ``sh:NodeShape`` and ``sh:PropertyShape`` without ``sh:path`` (issue #137): no pointer, since
      SHQ023 reports the missing path and a path gives the first refusal;
    * a shape typed ``sh:PropertyShape`` with no ``sh:path`` (a bare one, a targeted one, a deactivated one; SHACL-SHACL
      only sees one that carries a constraint): SHQ023 reports the same defect, the pointer on its line.

    The shapes graph, not the exception's text, tells these from another load error (and from a bug): the loader
    refuses exactly these shapes.  Another ``ShapeLoadError`` on a graph without one keeps its own detail.  One kind
    gives its own summary; several kinds give :data:`LOADER_REFUSAL_SUMMARY` and every line, sorted and capped.
    """
    try:
        from pyshacl.errors import ShapeLoadError  # noqa: PLC0415 -- the same package as ``validate``.
    except ImportError:  # a pySHACL without it: no way to tell the load error, the failure keeps its text
        return None
    if not isinstance(failure, ShapeLoadError):
        return None
    summaries: dict[str, list[str]] = {}

    def line(shape: Node, text: str, pointer: bool) -> str:
        return f"{clip(f'{_name(sg, shape)}: {text}', MAX_RESULT_LINE, ELLIPSIS)}{' (SHQ023)' if pointer else ''}"

    for shape in set(sg.subjects(RDF.type, SH.NodeShape)):
        if is_node_shape_with_path(sg, shape):
            text = "sh:path: a node shape must not have sh:path"
            summaries.setdefault(NODE_SHAPE_PATH_SUMMARY, []).append(line(shape, text, True))
        elif (shape, RDF.type, SH.PropertyShape) in sg:
            text = "a shape must not be typed both sh:NodeShape and sh:PropertyShape"
            summaries.setdefault(DUAL_TYPE_SUMMARY, []).append(line(shape, text, False))
    for shape in set(sg.subjects(RDF.type, SH.PropertyShape)):
        if (shape, RDF.type, SH.NodeShape) not in sg and (shape, SH.path, None) not in sg:
            text = "sh:path: a property shape must have one sh:path"
            summaries.setdefault(PROPERTY_SHAPE_NO_PATH_SUMMARY, []).append(line(shape, text, True))
    if not summaries:
        return None
    summary = next(iter(summaries)) if len(summaries) == 1 else LOADER_REFUSAL_SUMMARY
    return ShapesNotWellFormed(_capped([text for lines in summaries.values() for text in lines]), summary)


def _pyshacl(validate: Callable[..., Any], g: Graph, sg: Graph) -> tuple[bool, object]:
    """``(conforms, report)`` from pySHACL, run with the network disabled; a failure is diagnosed, then re-raised.

    Shapes are input too: a SPARQL constraint or SHACL-AF function must not reach the network, and an attempt
    fails the rule even when pySHACL swallowed the refusal.  The shapes graph is meta-validated once, here
    (:func:`_metashacl_verdict`), and one that breaks SHACL-SHACL is raised as :class:`ShapesNotWellFormed` before any
    data is validated.  A pySHACL that does not export ``meta_validate`` is asked for ``meta_shacl=True`` instead,
    which refuses the same graphs with its own text.
    """
    failure: Exception | None = None
    not_well_formed: ShapesNotWellFormed | None = None
    with network_disabled() as attempts, blank_node_text_by_content():
        try:
            meta_validate = _meta_validate()
            meta_shacl = meta_validate is None  # a pySHACL without it: its own check, with its own text
            if meta_validate is not None:
                not_well_formed = _metashacl_verdict(meta_validate, sg)
            if not_well_formed is None:
                conforms, report, _ = validate(
                    g, shacl_graph=sg, inference="none", advanced=True, meta_shacl=meta_shacl, abort_on_first=False
                )
        except Exception as exc:  # noqa: BLE001 -- classified below, once the network guard is lifted.
            failure = exc
    if attempts.network:
        raise RuntimeError(
            f"SHACL validation tried to use the network ({attempts.network[0]}); the network is disabled"
        ) from failure
    if not_well_formed is not None:
        raise not_well_formed
    if failure is None:
        return bool(conforms), report
    if (not_loadable := _loader_refusal(sg, failure)) is not None:
        raise not_loadable from failure
    if not isinstance(failure, ShapesRejected):
        # The data graph may hold large enumerations, odd IRIs (IRI001 reports those) or malformed lists, and
        # pySHACL fails on them only when a violation message has to describe such a node: diagnose it then.
        try:
            check_graph(g, "data graph", strict=False)
        except ShapesRejected as problem:
            raise ShapesRejected(f"{problem}; pySHACL failed on it: {type(failure).__name__}: {failure}") from failure
    raise failure


def shacl_issues(g: Graph, sg: Graph) -> list[Finding]:
    """The findings of :func:`shacl_results`."""
    return [result.finding for result in shacl_results(g, sg)]


def shacl_results(g: Graph, sg: Graph) -> list[ShaclResult]:
    """Validate ``g`` against ``sg`` with pySHACL (imported lazily; required only with shapes).

    One finding per result the report lists (:func:`_results`), at that result's severity; the results nested in
    its ``sh:detail`` are its evidence, not findings.  Each comes with the foci of all those nested results.
    """
    try:
        from pyshacl import validate  # noqa: PLC0415 -- optional dependency, required only with --shapes.
    except ImportError:
        raise RuntimeError("pySHACL is needed for --shapes: pip install pyshacl") from None
    check_graph(sg, "shapes graph")
    conforms, report = _pyshacl(validate, g, sg)
    if conforms:
        return []
    if not isinstance(report, Graph):
        raise RuntimeError(f"pySHACL returned an unexpected report type: {type(report).__name__}")
    keyed: list[tuple[tuple[str, str, str], ShaclResult]] = []
    graphs = _Report(report, g, sg)
    walk = _Walk()
    for result in _results(report):
        focus = _name(g, next(report.objects(result, SH.focusNode), None))
        message = "; ".join(sorted(map(str, report.objects(result, SH.resultMessage)))) or "SHACL constraint violation"
        src = _name(sg, next(report.objects(result, SH.sourceShape), None))
        level = next(report.objects(result, SH.resultSeverity), SH.Violation)
        severity = SEVERITIES.get(level, "error")
        if level not in SEVERITIES:
            message += f" (severity {level})"
        message = f"{message} [shape: {src}]"
        evidence = _evidence(graphs, result)
        finding = Finding(
            "SHACL001",
            severity,
            focus,
            message,
            FIXES["SHACL001"],
            "certain",
            evidence=evidence,
            subject=shacl_result_key(evidence),
        )
        # Sorted by what the finding holds, masked (ontolint.redaction): the order never depends on a password.
        foci, complete = _detail_foci(graphs, result, walk)
        keyed.append(
            ((finding.focus, finding.message, _canonical(finding.evidence or {})), ShaclResult(finding, foci, complete))
        )
    # pySHACL's result order depends on the hash seed; findings tied on their message differ in evidence.
    results = [found for _key, found in sorted(keyed, key=lambda pair: pair[0])]
    if not results:
        empty = Finding(
            "SHACL001",
            "error",
            "(shapes)",
            "SHACL returned nonconformant without individual result nodes.",
            FIXES["SHACL001"],
            "certain",
        )
        results.append(ShaclResult(empty, frozenset(), True))
    return results


# --- validation under a time budget ------------------------------------------------------------------------------


class ValidationTimeout(TimeoutError):
    """SHACL validation did not finish within ``max_validation_seconds``; the worker was stopped."""


def _restore_evidence(raw: dict[str, Any]) -> Evidence:
    """The evidence :func:`plain_evidence` wrote: each list a tuple again, nested results included."""
    return {key: _restore_value(value) for key, value in raw.items()}


def _restore_value(value: Any) -> EvidenceValue:
    if isinstance(value, str):
        return value
    if all(isinstance(item, str) for item in value):
        return tuple[str, ...](value)
    return tuple(_restore_evidence(item) for item in value)


def _findings_to_json(findings: list[Finding]) -> list[dict[str, Any]]:
    """Every field of each finding as JSON (tuples become lists, evidence plain mappings)."""
    encoded = []
    for finding in findings:
        record: dict[str, Any] = {f.name: getattr(finding, f.name) for f in fields(Finding)}
        record["related"], record["subject"] = list(finding.related), list(finding.subject)
        record["evidence"] = None if finding.evidence is None else plain_evidence(finding.evidence)
        encoded.append(record)
    return encoded


def _results_to_json(results: list[ShaclResult]) -> list[dict[str, Any]]:
    """Each result as its finding's JSON, with its sorted ``foci`` and whether the walk was ``complete``."""
    findings = _findings_to_json([result.finding for result in results])
    return [
        {"finding": finding, "foci": sorted(result.foci), "complete": result.complete}
        for finding, result in zip(findings, results, strict=True)
    ]


def _results_from_json(records: list[dict[str, Any]]) -> list[ShaclResult]:
    """The results :func:`_results_to_json` wrote."""
    findings = _findings_from_json([record["finding"] for record in records])
    return [
        ShaclResult(finding, frozenset(record["foci"]), record["complete"])
        for finding, record in zip(findings, records, strict=True)
    ]


def _findings_from_json(records: list[dict[str, Any]]) -> list[Finding]:
    """The findings :func:`_findings_to_json` wrote, field for field."""
    findings = []
    for record in records:
        values: dict[str, Any] = {**record, "related": tuple(record["related"]), "subject": tuple(record["subject"])}
        values["evidence"] = None if record["evidence"] is None else _restore_evidence(record["evidence"])
        findings.append(Finding(**values))
    return findings


@dataclass(frozen=True)
class _ValidationJob:
    """A :class:`~ontolint.worker.WorkerTask`: the data and shapes graphs, encoded by the parent."""

    data: bytes
    shapes: bytes

    def prepare(self) -> None:
        """Import pySHACL before the budget starts (its absence is reported by :func:`shacl_issues`)."""
        with contextlib.suppress(ImportError):
            import pyshacl  # noqa: F401, PLC0415 -- warm-up import only

    def run(self) -> bytes:
        """Validate and answer with the findings; an exception becomes the worker's ``worker_error`` reply."""
        data, shapes = decode_graph(json.loads(self.data)), decode_graph(json.loads(self.shapes))
        return json.dumps({"results": _results_to_json(shacl_results(data, shapes))}).encode()


def bounded_shacl_issues(g: Graph, sg: Graph, seconds: float) -> list[Finding]:
    """The findings of :func:`bounded_shacl_results`."""
    return [result.finding for result in bounded_shacl_results(g, sg, seconds)]


def bounded_shacl_results(g: Graph, sg: Graph, seconds: float) -> list[ShaclResult]:
    """:func:`shacl_results` in a worker process, stopped after ``seconds``: :class:`ValidationTimeout`.

    The budget starts once the worker has imported pySHACL and includes decoding the two graphs there.  A shapes
    graph the pre-check refuses is refused here, before any worker starts.  A failure inside the worker is a
    :class:`~ontolint.worker.WorkerFailed` naming the in-process exception, so the rule's detail reads the same.
    """
    check_graph(sg, "shapes graph")
    job = _ValidationJob(encode_graph(g), encode_graph(sg))
    try:
        reply = run_bounded(job, seconds, name="validation")
    except WorkerTimeout:
        raise ValidationTimeout(
            f"SHACL validation did not finish within the time budget of {seconds:g} seconds (max_validation_seconds)"
        ) from None
    except WorkerGone as exc:
        raise WorkerFailed("WorkerError", str(exc)) from None
    return _results_from_json(reply["results"])
