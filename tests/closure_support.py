"""Closures for the tests and benchmarks of issue #329: files on disk, the loaded closure, the memory it retains."""

from __future__ import annotations

import gc
import tracemalloc
from collections.abc import Callable
from pathlib import Path

from ontolint.imports import Closure, load_closure, read_catalog
from ontolint.loader import LoadedGraph, load_document
from ontolint.paths import resolve_inputs
from ontolint.policy import Policy

PREFIXES = "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"


def write_closure(directory: Path, files: int, classes: int) -> Path:
    """An umbrella that imports ``files`` modules of ``classes`` labelled classes, mapped by a catalog."""
    iris = [f"https://closure.example/part{i}" for i in range(files)]
    for i, iri in enumerate(iris):
        lines = [PREFIXES, f"<{iri}> a owl:Ontology .\n"]
        lines += [f'<{iri}#C{j}> a owl:Class ; rdfs:label "Part {i} class {j}"@en .\n' for j in range(classes)]
        (directory / f"part{i}.ttl").write_text("".join(lines), encoding="utf-8")
    entries = "".join(f'<uri name="{iri}" uri="part{i}.ttl"/>' for i, iri in enumerate(iris))
    (directory / "catalog-v001.xml").write_text(
        '<catalog xmlns="urn:oasis:names:tc:entity:xmlns:xml:catalog">' + entries + "</catalog>", encoding="utf-8"
    )
    umbrella = directory / "umbrella.ttl"
    imports = " ;\n".join(f"    owl:imports <{iri}>" for iri in iris)
    umbrella.write_text(PREFIXES + f"<https://closure.example/umbrella> a owl:Ontology ;\n{imports} .\n", "utf-8")
    return umbrella


def load_closure_of(umbrella: Path, policy: Policy | None = None) -> Closure:
    policy = policy or Policy()
    item = resolve_inputs([str(umbrella)], umbrella.parent)[0]
    root = load_document(item, policy, umbrella.parent)
    catalog = read_catalog(umbrella.parent / "catalog-v001.xml", policy.max_input_bytes)
    return load_closure(LoadedGraph(root.graph, root.source_index), umbrella, policy, catalog)


def retained(build: Callable[[], object]) -> int:
    """The bytes Python still holds after ``build`` returned and its temporaries were collected."""
    gc.collect()
    tracemalloc.start()
    try:
        keep = build()
        gc.collect()
        retained = tracemalloc.get_traced_memory()[0]
    finally:
        tracemalloc.stop()
    del keep
    return retained
