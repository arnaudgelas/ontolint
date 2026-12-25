"""Public :class:`Linter` facade over the rule engine."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Set
from dataclasses import replace
from typing import LiteralString
from warnings import deprecated

from rdflib import Graph, URIRef
from rdflib.term import Identifier, Node

from . import engine
from .graph import reachable as graph_reachable
from .graph import strongly_connected_components
from .models import Finding, RunResult
from .policy import DEFAULT_DEPTH_LIMIT, DEFAULT_INHERITANCE_LIMIT, DEFAULT_SOUP_LIMIT, Policy
from .rules import support


def _internal(name: LiteralString, target: LiteralString) -> LiteralString:
    """The deprecation message of a ``Linter`` graph helper that only calls the internal function ``target``."""
    return (
        f"Linter.{name} is deprecated and will be removed in a later minor release. It has no public replacement: "
        f"it only calls {target}, which is internal and may change without notice; copy that function if you need it."
    )


class Linter:
    """Lint one RDF graph (and optionally a SHACL shapes graph) with graph-local rules."""

    def __init__(  # noqa: PLR0913 -- policy thresholds are independently configurable.
        self,
        graph: Graph,
        shapes: Graph | None = None,
        *,
        base: str | None = None,
        languages: tuple[str, ...] = (),
        depth_limit: int = DEFAULT_DEPTH_LIMIT,
        inheritance_limit: int = DEFAULT_INHERITANCE_LIMIT,
        soup_limit: int = DEFAULT_SOUP_LIMIT,
        policy: Policy | None = None,
    ):
        self.g = graph
        self.shapes = shapes
        self.base = base
        self.languages = tuple(x.lower() for x in languages)
        self.depth_limit = depth_limit
        self.inheritance_limit = inheritance_limit
        self.soup_limit = soup_limit
        built = Policy(
            base=base,
            languages=self.languages,
            depth_limit=depth_limit,
            inheritance_limit=inheritance_limit,
            soup_limit=soup_limit,
        )
        if policy is not None:  # a full policy (extra thresholds, annotations ...); explicit base/languages win
            built = replace(
                policy, base=base if base is not None else policy.base, languages=self.languages or policy.languages
            )
        self.rule_context = engine.build_context(graph, shapes, built)
        self.context = self.rule_context.context
        self.issues: list[Finding] = self.rule_context.findings
        self.seen: set[tuple[str, str, str]] = self.rule_context.seen
        self.ontologies = self.context.ontologies
        self.classes = self.context.classes
        self.properties = self.context.properties
        self.concepts = self.context.concepts
        self.terms = self.context.terms

    def local(self, node: object) -> bool:
        if self.base:
            return support.is_local(self.base, node)
        return self.rule_context.local(node)

    def add(
        self, code: str, focus: object, message: str, *, confidence: str = "heuristic", subject: Iterable[object] = ()
    ) -> None:
        """Record a finding; ``subject`` is passed to :meth:`RuleContext.add`, which says what it may hold."""
        self.rule_context.add(code, focus, message, confidence=confidence, subject=subject)

    def run(self) -> list[Finding]:
        return engine.run_rules(self.rule_context)

    def execute(self, selectors: Iterable[str] = (), *, robot: engine.RobotRequest | None = None) -> RunResult:
        """Run the selected rules (all by default) and report findings with per-rule execution status."""
        return engine.execute(self.rule_context, selectors, robot=robot)

    # The five helpers below only pass through to internal functions (``ontolint.graph``, ``ontolint.rules.support``),
    # which a release may change without notice.  They are deprecated (#500) and to be removed in a later minor
    # release (#501); ``warnings.deprecated`` also lets type checkers flag their callers.

    @staticmethod
    @deprecated(_internal("local_name", "ontolint.rules.support.local_name"))
    def local_name(iri: URIRef) -> str:
        return support.local_name(iri)

    @staticmethod
    @deprecated(_internal("directed_edges", "ontolint.rules.support.directed_edges"))
    def directed_edges(g: Graph, predicate: Identifier, allowed: Set[URIRef]) -> set[tuple[URIRef, URIRef]]:
        return support.directed_edges(g, predicate, allowed)

    @staticmethod
    @deprecated(_internal("components", "ontolint.graph.strongly_connected_components"))
    def components(nodes: Iterable[URIRef], edges: Iterable[tuple[URIRef, URIRef]]) -> list[set[URIRef]]:
        return strongly_connected_components(nodes, edges)

    @staticmethod
    @deprecated(_internal("reachable", "ontolint.graph.reachable"))
    def reachable(
        adj: Mapping[URIRef, set[URIRef]],
        source: URIRef,
        target: URIRef,
        *,
        ignore: tuple[URIRef, URIRef] | None = None,
    ) -> bool:
        return graph_reachable(adj, source, target, ignore=ignore)

    @staticmethod
    @deprecated(_internal("list_items", "ontolint.rules.support.list_items"))
    def list_items(g: Graph, head: Node, *, limit: int = 500) -> list[Node] | None:
        return support.list_items(g, head, limit=limit)
