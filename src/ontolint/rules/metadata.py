"""Ontology-header rules: ONT001-ONT006."""

from __future__ import annotations

from typing import TYPE_CHECKING

from rdflib import URIRef
from rdflib.namespace import DCTERMS, OWL

from ontolint.catalogue import category_of
from ontolint.models import RuleBackend, RuleScope, RuleSpec, Severity

from .support import META_CREATOR, META_LICENSE, describing_nodes

if TYPE_CHECKING:
    from collections.abc import Iterable

    from rdflib.term import Node

    from .runtime import RuleContext

# Creator-like provenance: the shared creator predicates plus contributors and PAV authorship.
CREATOR_PREDICATES = (
    *META_CREATOR,
    DCTERMS.contributor,
    URIRef("http://purl.org/dc/elements/1.1/contributor"),
    URIRef("http://purl.org/pav/createdBy"),
)
# What ONT005 requires, named the way its message names what is missing.
_PROVENANCE = (("creator", CREATOR_PREDICATES), ("dcterms:created", (DCTERMS.created,)))


SPECS: tuple[RuleSpec, ...] = (
    RuleSpec(
        "ONT001",
        "ONT",
        "Missing ontology declaration",
        Severity.WARNING,
        "Declare a stable ontology IRI using rdf:type owl:Ontology.",
        category_of("ONT001"),
        RuleBackend.RDFLIB,
        RuleScope.ONTOLOGY,
        "metadata",
    ),
    RuleSpec(
        "ONT002",
        "ONT",
        "Multiple ontology declarations",
        Severity.WARNING,
        "Prefer one primary owl:Ontology declaration per standalone ontology document.",
        category_of("ONT002"),
        RuleBackend.RDFLIB,
        RuleScope.ONTOLOGY,
        "metadata",
    ),
    RuleSpec(
        "ONT003",
        "ONT",
        "Missing ontology license",
        Severity.WARNING,
        "Add dcterms:license (or an agreed equivalent) to the ontology.",
        category_of("ONT003"),
        RuleBackend.RDFLIB,
        RuleScope.ONTOLOGY,
        "metadata",
    ),
    RuleSpec(
        "ONT004",
        "ONT",
        "Missing ontology version",
        Severity.INFO,
        "Add owl:versionIRI or owl:versionInfo according to your release policy.",
        category_of("ONT004"),
        RuleBackend.RDFLIB,
        RuleScope.ONTOLOGY,
        "metadata",
    ),
    RuleSpec(
        "ONT005",
        "ONT",
        "Missing ontology creator or creation date",
        Severity.INFO,
        "Add creator and creation date provenance (e.g. dcterms:creator and dcterms:created).",
        category_of("ONT005"),
        RuleBackend.RDFLIB,
        RuleScope.ONTOLOGY,
        "metadata",
    ),
    RuleSpec(
        "ONT006",
        "ONT",
        "Missing ontology description",
        Severity.WARNING,
        "Describe the ontology with dcterms:description or rdfs:comment.",
        category_of("ONT006"),
        RuleBackend.RDFLIB,
        RuleScope.ONTOLOGY,
        "metadata",
    ),
)


def run(ctx: RuleContext) -> None:
    """Check that ontology declarations carry identification and provenance metadata."""
    g = ctx.g
    if not ctx.ontologies:
        ctx.add("ONT001", "(ontology)", "Missing owl:Ontology declaration.", confidence="certain")
    if len(ctx.ontologies) > 1:  # in an import closure, module headers are not counted (GraphContext.build)
        ctx.add("ONT002", "(ontology)", f"{len(ctx.ontologies)} owl:Ontology declarations found.", subject=())
    for ont in sorted(ctx.ontologies, key=str):
        nodes = describing_nodes(g, ont)  # the header, and any node naming it with owl:ontologyIRI

        def has(predicates: Iterable[Node], nodes: list[Node] = nodes) -> bool:
            return any((node, p, None) in g for node in nodes for p in predicates)

        if not has(META_LICENSE):
            spdx = ctx.policy.source.comment_license
            hint = f" The file names {spdx} only in an SPDX comment; state it with dcterms:license." if spdx else ""
            ctx.add("ONT003", ont, f"Ontology has no license annotation.{hint}", confidence="certain", subject=())
        if not has((OWL.versionIRI, OWL.versionInfo)):
            ctx.add("ONT004", ont, "No versionIRI/versionInfo.")
        missing = [(name, found) for name, found in _PROVENANCE if not has(found)]
        if missing:
            names = " and ".join(name for name, _found in missing)
            # The subject is the first predicate of each missing kind, not its name in the message.
            ctx.add("ONT005", ont, f"Missing {names} provenance.", subject=[found[0] for _name, found in missing])
        if not has(ctx.descriptions):
            ctx.add("ONT006", ont, "Missing ontology description.")
