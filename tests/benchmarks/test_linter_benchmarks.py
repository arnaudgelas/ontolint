"""Opt-in large-ontology resource benchmarks (``ONTOLINT_BENCH=1``), run weekly by ``benchmarks.yml``.

Memory is asserted as a peak of Python allocations under ``tracemalloc``, roughly 5-10x the numbers measured on a
developer laptop (see docs/performance.md): allocations do not depend on the speed of the runner.  Time is asserted
only as a growth ratio between two sizes (``tests/scaling_support.py``), never as a number of seconds, which a hosted
runner cannot promise; the seconds of a run are in the job log (``--durations``) and in the retained profiles.
"""

from __future__ import annotations

import os
import tracemalloc
from pathlib import Path

import pytest
import synthetic
from closure_support import PREFIXES, load_closure_of, retained, write_closure
from rdflib import Graph
from scaling_support import GROWTH, assert_grows_linearly

from ontolint import Linter
from ontolint.loader import load_document
from ontolint.paths import resolve_inputs
from ontolint.policy import Policy

pytestmark = [
    pytest.mark.benchmark,
    pytest.mark.skipif(os.environ.get("ONTOLINT_BENCH") != "1", reason="set ONTOLINT_BENCH=1 to run benchmarks"),
]

MEGABYTE = 1024 * 1024


def _within(graph: Graph, megabytes: float) -> int:
    """Lint ``graph`` once under ``tracemalloc``; its peak must stay under ``megabytes``.  Returns the findings."""
    tracemalloc.start()
    try:
        findings = Linter(graph).run()
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < megabytes * MEGABYTE, f"{peak / MEGABYTE:.0f} MB exceeds {megabytes} MB"
    return len(findings)


def test_deep_chain_within_budget() -> None:
    assert _within(synthetic.deep_chain(500), 50) > 0


def test_very_deep_chain_has_no_recursion_error() -> None:
    """Chains far beyond the interpreter recursion limit lint without RecursionError."""
    assert _within(synthetic.deep_chain(3_000), 100) > 0


def test_hundred_thousand_deep_chain_within_budget() -> None:
    assert _within(synthetic.deep_chain(100_000), 500) > 0


def test_wide_tree_within_budget() -> None:
    _within(synthetic.wide_tree(20_000), 150)


def test_dense_multi_parent_dag_within_budget() -> None:
    _within(synthetic.dense_dag(4_000), 100)


def test_fifty_thousand_term_vocabulary_within_budget() -> None:
    _within(synthetic.many_labels(50_000), 500)


def test_an_import_closure_retains_about_one_graph_within_budget(tmp_path: Path) -> None:
    """30 modules of 2,000 classes (about 120,000 triples) keep at most half as much again as one file of them.

    Before issue #329 a closure kept every module's parsed graph beside the merged one, twice over (the module and its
    source index), and retained about twice as much; dropping one of the two holders freed nothing.  The ratio is of
    allocations, so it holds on any runner; ``docs/performance.md`` has the peak memory of the whole run.
    """
    files, classes = 30, 2_000
    umbrella = write_closure(tmp_path, files, classes)
    single = tmp_path / "single"
    single.mkdir()
    lines = [PREFIXES, "<https://closure.example/all> a owl:Ontology .\n"]
    lines += [
        f'<https://closure.example/part{i}#C{j}> a owl:Class ; rdfs:label "Part {i} class {j}"@en .\n'
        for i in range(files)
        for j in range(classes)
    ]
    (single / "all.ttl").write_text("".join(lines), encoding="utf-8")
    item = resolve_inputs([str(single / "all.ttl")], single)[0]

    one_file = retained(lambda: load_document(item, Policy(), single))
    closure = retained(lambda: load_closure_of(umbrella))

    assert closure < 1.5 * one_file, f"{closure / one_file:.2f} times the size of one graph"


# The small size of each scenario; the large one is ``GROWTH`` times as big.  The sizes keep a run to some seconds.
SCALING = {
    "deep chain": (synthetic.deep_chain, 1_000),
    "wide tree": (synthetic.wide_tree, 2_500),
    "dense DAG": (synthetic.dense_dag, 500),
    "vocabulary": (synthetic.many_labels, 5_000),
}


@pytest.mark.parametrize("name", sorted(SCALING))
def test_linting_grows_linearly_with_the_ontology(name: str) -> None:
    """The whole linter at two sizes: the quadratic steps of 0.4.0 (CLS004, CLS007) were found by exactly this."""
    factory, size = SCALING[name]
    small, large = factory(size), factory(GROWTH * size)

    assert_grows_linearly(lambda: Linter(small).run(), lambda: Linter(large).run(), name, attempts=3)
