"""Measure what blank-node identities cost SHACL with a background (issue #28).

``engine._shacl_with_background`` names every node the linted file mentions, each blank one by its
:func:`~ontolint.rules.support.stable_blank_id` in the merged graph, to keep the results that are the file's.
This times the whole call and, separately, the time spent in ``stable_blank_id`` during it (the function is
wrapped where the engine looks it up, so nothing else is counted), several times, and prints the medians of
wall-clock time (``time.perf_counter``) and of process CPU time (``time.process_time``, steadier on a loaded
machine).  It also counts the results, before the filter, whose focus has the identity of a blank node of the
background: for each, a filter that computed identities only when a result needs them would still compute those of
the file's blank nodes, since a background node with the content and owner of one of the file's has its identity.

Usage::

    uv run python tests/benchmarks/blank_identity_cost.py DATA BACKGROUND [--shapes FILE] [--repeat N]
    uv run python tests/benchmarks/blank_identity_cost.py --synthetic CLASSES [--repeat N]

``DATA`` is the linted file and ``BACKGROUND`` the ontology the shapes import.  Without ``--shapes``, the shapes
are :data:`TBOX_SHAPES`: every restriction has one ``owl:onProperty`` and every class (blank class expressions
included) has a label, so the validator visits every restriction and reports on blank foci.  ``--synthetic``
generates the linted file (:func:`restriction_tbox`) and a small background.
"""

from __future__ import annotations

import argparse
import platform
import statistics
import sys
import time
import tracemalloc
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.collection import Collection
from rdflib.namespace import OWL, RDF, RDFS

from ontolint import engine
from ontolint.loader import load_graph
from ontolint.paths import resolve_inputs
from ontolint.policy import Policy
from ontolint.rules.support import stable_blank_id

TBOX_SHAPES = """
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix ex: <https://bench.example/shapes#> .

ex:RestrictionShape a sh:NodeShape ; sh:targetClass owl:Restriction ;
    sh:property [ sh:path owl:onProperty ; sh:minCount 1 ; sh:maxCount 1 ] .
ex:ClassShape a sh:NodeShape ; sh:targetClass owl:Class ;
    sh:property [ sh:path rdfs:label ; sh:minCount 1 ] .
"""

EX = Namespace("https://bench.example/tbox/")


def restriction_tbox(classes: int, restrictions: int = 4) -> Graph:
    """``classes`` labelled classes, each a subclass of ``restrictions`` existential restrictions, one of them
    on a union of two classes (an anonymous ``owl:Class`` and its RDF list): mostly blank nodes, as in a TBox."""
    graph = Graph()
    for index in range(classes):
        term = EX[f"C{index}"]
        graph.add((term, RDF.type, OWL.Class))
        graph.add((term, RDFS.label, Literal(f"class {index}", lang="en")))
        for slot in range(restrictions):
            restriction = BNode()
            graph.add((term, RDFS.subClassOf, restriction))
            graph.add((restriction, RDF.type, OWL.Restriction))
            graph.add((restriction, OWL.onProperty, EX[f"p{slot}"]))
            filler: URIRef | BNode = EX[f"C{(index * 7 + slot + 1) % classes}"]
            if slot == 0:
                filler, head = BNode(), BNode()
                graph.add((filler, RDF.type, OWL.Class))
                graph.add((filler, OWL.unionOf, head))
                Collection(graph, head, [EX[f"C{(index + 1) % classes}"], EX[f"C{(index + 2) % classes}"]])
            graph.add((restriction, OWL.someValuesFrom, filler))
    return graph


def _load(path: Path) -> Graph:
    """``path`` parsed as ontolint parses an input, under the default policy."""
    return load_graph(resolve_inputs([str(path)], Path.cwd())[0], Policy())


def _background() -> Graph:
    graph = Graph()
    for slot in range(4):
        graph.add((EX[f"p{slot}"], RDF.type, OWL.ObjectProperty))
    return graph


def measure(data: Graph, background: Graph, shapes: Graph, repeat: int) -> dict[str, Any]:
    """Medians over ``repeat`` runs of the whole call and of its identity time, and the run's counts."""
    spent = [0.0, 0.0]  # wall, CPU
    calls = [0]

    def timed(graph: Graph, node: Any) -> str:
        start, cpu = time.perf_counter(), time.process_time()
        try:
            return stable_blank_id(graph, node)
        finally:
            spent[0] += time.perf_counter() - start
            spent[1] += time.process_time() - cpu
            calls[0] += 1

    ctx: Any = SimpleNamespace(g=data, shapes=shapes, shacl_background=background, policy=Policy())
    totals, identities, cpu_totals, cpu_identities = [], [], [], []
    with mock.patch.object(engine, "stable_blank_id", timed):
        for _ in range(repeat):
            spent[0], spent[1], calls[0] = 0.0, 0.0, 0
            start, cpu = time.perf_counter(), time.process_time()
            findings = engine._shacl_with_background(ctx)  # noqa: SLF001 -- the step being measured
            totals.append(time.perf_counter() - start)
            cpu_totals.append(time.process_time() - cpu)
            identities.append(spent[0])
            cpu_identities.append(spent[1])
        count = calls[0]
        tracemalloc.start()
        engine._shacl_with_background(ctx)  # noqa: SLF001
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    blanks = {n for s, _p, o in data for n in (s, o) if isinstance(n, BNode)}
    merged = data | background
    background_ids = {stable_blank_id(merged, n) for s, _p, o in background for n in (s, o) if isinstance(n, BNode)}
    results = engine._validate_results(merged, shapes, None)  # noqa: SLF001 -- before the filter
    total, identity = statistics.median(totals), statistics.median(identities)
    cpu_total, cpu_identity = statistics.median(cpu_totals), statistics.median(cpu_identities)
    return {
        "triples": len(data),
        "background": len(background),
        "blank_nodes": len(blanks),
        "identity_calls": count,
        "findings": len(findings),
        "blank_foci": sum(f.focus.startswith("_:") for f in findings),
        "background_blank_foci": sum(r.finding.focus in background_ids for r in results),
        "total_s": total,
        "identity_s": identity,
        "share": identity / total,
        "cpu_total_s": cpu_total,
        "cpu_identity_s": cpu_identity,
        "cpu_share": cpu_identity / cpu_total,
        "peak_mib": peak / 2**20,
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Time blank-node identities in SHACL with a background (issue #28).")
    parser.add_argument("files", nargs="*", type=Path, help="DATA BACKGROUND")
    parser.add_argument("--synthetic", type=int, metavar="CLASSES")
    parser.add_argument("--shapes", type=Path)
    parser.add_argument("--repeat", type=int, default=5)
    args = parser.parse_args(argv)
    shapes = _load(args.shapes) if args.shapes else Graph().parse(data=TBOX_SHAPES, format="turtle")
    if args.synthetic:
        data, background, name = restriction_tbox(args.synthetic), _background(), f"synthetic {args.synthetic}"
    elif len(args.files) == 2:  # noqa: PLR2004 -- DATA and BACKGROUND
        data, background, name = _load(args.files[0]), _load(args.files[1]), args.files[0].name
    else:
        parser.error("give DATA BACKGROUND or --synthetic CLASSES")
    result = measure(data, background, shapes, args.repeat)
    print(f"# Python {platform.python_version()}, {platform.platform()}, {platform.machine()}, repeat {args.repeat}")
    print(
        f"{name}: {result['triples']} triples (+{result['background']} background), {result['blank_nodes']} blank "
        f"nodes, {result['identity_calls']} identities, {result['findings']} findings ({result['blank_foci']} on "
        f"blank foci, {result['background_blank_foci']} results on the identity of a background blank node); "
        f"total {result['total_s']:.3f} s, identities {result['identity_s']:.3f} s "
        f"({result['share']:.1%}); CPU {result['cpu_total_s']:.3f} s, {result['cpu_identity_s']:.3f} s "
        f"({result['cpu_share']:.1%}); peak {result['peak_mib']:.0f} MiB"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
