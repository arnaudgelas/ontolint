# Performance profile

Reproduce: `uv run python tests/benchmarks/profile_linter.py {chain|tree|dag|labels} SIZE [TOP]`
and `ONTOLINT_BENCH=1 uv run pytest tests/benchmarks --no-cov`.
Numbers: Python 3.13, Apple-silicon laptop, in-memory rdflib graph, graph construction excluded,
measured on the commit `1f4698e` code (cProfile roughly doubles wall time).

| Scenario | Size | Before (`1f4698e`) | After | Peak tracemalloc (after) |
|---|---|---|---|---|
| Deep chain | 400 / 5k classes | 0.03 s (500) / `RecursionError` past ~1k | 0.01 s / 0.13 s | - |
| Deep chain | 100k classes (400k triples) | `RecursionError` | 8.8 s profiled, ~4.5 s of it in lexical/rdflib | 245 MB |
| Wide tree (fan-out 10) | 20k classes (80k triples) | ~1.0 s | 0.62 s | 52 MB |
| Dense DAG (5 parents) | 2k classes (16k triples) | 2.9 s | 0.09 s | - |
| Dense DAG (5 parents) | 4k classes (32k triples) | 8.5 s (24.6 s profiled) | 0.24 s (0.53 s profiled) | 21 MB |
| SKOS vocabulary | 50k concepts (350k triples) | 2.1 s | 2.1 s (unchanged) | 75 MB |

## Import closures

An `owl:imports` closure (`--follow-imports`, `--catalog`, `--import-dir`) merges every module into one graph. Until
0.19.0 it also kept each module's own parsed graph, twice over: as `Module.graph` and inside the lazy source index
of the module. Both pointed at the same graph, so dropping either freed nothing (measured: 2,695 MiB with both, 2,687
with the module's graph dropped, 2,645 with the index's dropped, 1,800 with both dropped). A module now keeps its triples
as one tuple that the module and its index share (about 70 bytes a triple, against about 900 for a graph).

Peak memory of one run, `uv run python scripts/measure_closure_memory.py --files N --classes M --findings few|many`
(Python 3.13, Apple-silicon macOS, synthetic closures, the whole `ontolint ... --format json` run, measured 2026-11-29):

| Closure | Findings | Before (0.18.0) | After | Saved |
| --- | --- | --- | --- | --- |
| 30 x 2,000 classes (about 240,000 triples) | few (4,011) | 722 MiB | 519 MiB | 28 % |
| 60 x 4,000 classes (about 960,000 triples) | few (about 16,000) | 2,689 MiB | 1,911 MiB | 29 % |
| 30 x 2,000 classes | many (122,011) | 653 MiB | 557 MiB | 15 % |
| 60 x 4,000 classes | many (about 488,000) | 2,340 MiB | 2,036 MiB | 13 % |

The findings of the 30 x 2,000 closures were counted; those of the 60 x 4,000 ones are four times as many, the closure being four times as large. With many findings the report and the findings dominate the memory, so the saving is smaller. The test
`tests/test_closure_memory.py` pins the structure (no module keeps a parsed graph; the positions of a module are those of
its file alone) and the ratio of what a closure retains to what one file of the same triples retains (under 1.5; it was
about 2); the weekly benchmark repeats the ratio on 120,000 triples.

**What `max_triples` bounds.** The default `max_triples` (5,000,000, `SEC002` for a file and `SEC015` for a closure) bounds
the triples of the graph that is linted, not the memory of the run. The runs above cost about 2 KiB of peak memory
for each triple, the report included, at 960,000 triples; if that held at the limit, a closure of 5,000,000 triples would
need on the order of 10 GiB. That is an extrapolation, not a measurement, and the figure depends on the rules and the
findings. The default is unchanged: lowering it would refuse closures that lint today, and a memory-aware refusal would
make a result depend on the machine. Set `max_triples` in the policy file when a runner has less memory than that.

## Blank-node identities in SHACL with a background (issue #28)

When the shapes import an ontology, SHACL validates the linted file merged with it, and `engine._shacl_with_background`
keeps only the results that are the file's. To compare, it names every node the file mentions, each blank one by its
`stable_blank_id` in the merged graph. Measured with
`uv run python tests/benchmarks/blank_identity_cost.py DATA BACKGROUND --repeat 7` (median of 7 calls of the whole
step, and of the time spent in `stable_blank_id` within it; Python 3.13.7, rdflib 7.6.0, pySHACL 0.40.2, Apple M4 Pro,
14 cores, macOS, on `2b10bc9`, measured 2026-12-24). The machine was shared with other jobs, so the script prints
process CPU time next to wall time: the table gives wall time, the CPU shares were within 1.2 points of it, and
earlier runs under heavier load gave shares within 2 points of these (PATO 5.9 to 6.7 %). The files are the ones
pinned, by commit and SHA-256, in [`validation/metric-corpus.json`](validation/metric-corpus.json)
(`uv run python scripts/metric_corpus.py fetch DIR`). The shapes are the script's `TBOX_SHAPES`, two shapes that
visit every restriction and every class: few shapes make validation cheap, so the shares are an upper bound for
real shapes.

| Linted file (background) | Triples | Blank nodes | Step | Identities | Share | Results on a background blank's identity |
| --- | --- | --- | --- | --- | --- | --- |
| `cco-merged.ttl` (`bfo-2020-core.ttl`) | 13,875 | 689 | 0.30 s | 0.012 s | 3.9 % | 96 of 207 |
| `pato-base.owl` (`ro-core.owl`) | 36,224 | 3,200 | 0.63 s | 0.042 s | 6.7 % | 6 of 409 |
| `iao.owl` (`ro-core.owl`) | 5,210 | 371 | 0.09 s | 0.006 s | 6.5 % | 12 of 38 |
| synthetic, 1,000 classes x 4 restrictions (`--synthetic 1000`) | 24,000 | 7,000 | 0.97 s | 0.118 s | 12.1 % | 0 of 1,000 |
| synthetic, 4,000 classes (`--synthetic 4000`) | 96,000 | 28,000 | 2.86 s | 0.373 s | 13.0 % | 0 of 4,000 |

The whole run of `ontolint pato-base.owl --shapes ... --timing` (the same shapes, importing `ro-core.owl` through a
catalog) took 3.6 s (median of 3), 0.9 s of it in `adapter:SHACL001`: the identities are about 1 % of the run. They
add one 14-character string per blank node (3,200 on PATO), little beside the step's peak of 76 MiB (tracemalloc).

**Decision: no optimisation.** The issue proposed computing identities only for the blank foci of the results. A
prototype of that filter (not merged; a property test held it to the current filter, with identical findings) removes
the cost only when no result names a blank node of the background. A result about one of the file's blank nodes is
the file's by the node itself, but a result about a background blank node is kept exactly when one of the file's
blank nodes has the same identity, and that takes the identities of the file's blank nodes. The case is common, not a
corner: CCO's merged file holds BFO's axioms and IAO holds RO's, so 166 of the 175 blank nodes of `bfo-2020-core.ttl`
and 44 of the 50 of `ro-core.owl` have the identity of a blank node of the linted file (none for PATO). Every corpus
run above has results on a background blank node's identity (last column: the background has restrictions of its
own, and the shapes visit them), so the prototype computed all 689, 3,200 and 371 identities as before; only the
synthetic run, whose background has no blank nodes, skipped them. A filter that also spared those runs would have to
find the file's blank nodes that could share an owner and content with the background's without computing their
identities: more code in the filter that decides which findings a user sees, to save at most 0.04 s, about 1 % of a
run, on these files. Measure again if a report shows this step dominating a run.

## Findings and fixes

1. **Recursion limit (fixed).** CLS005 raised `RecursionError` beyond roughly 500-1000 classes.
   It now uses the iterative `ontolint.graph.hierarchy_depths` (hypothesis-verified against the
   recursive original; `tests/test_differential.py` golden unchanged). 100k-deep chains lint.
2. **Quadratic CLS004 (fixed).** One BFS per asserted edge (20k BFS runs, 85M `URIRef.__eq__`
   calls, 98% of dense-DAG time). Replaced by `graph.transitively_redundant_edges`: per-component
   reachability bitsets over the SCC condensation (built only for nodes reachable from classes
   with more than one superclass, so trees and chains cost nothing); edges whose source sits on a
   cycle keep the per-edge search. A hypothesis test (`tests/test_graph_algorithms.py`) keeps the
   old per-edge BFS as the reference and checks identical edge sets, cycles and self-loops
   included. Dense DAG 4k: 8.5 s to 0.24 s (35x), growth now roughly linear.
3. **Quadratic CLS007 (fixed).** The chain walk from every class is now memoised
   (`_chain_lengths`, same cycle semantics, checked against the legacy walk by a hypothesis
   test). It was invisible below ~5k depth; a 5k chain now lints in 0.13 s.
4. **Tree (20k classes).** Remaining time is flat: `lexical` 0.5 s (260k `Graph.triples` calls),
   `GraphContext.build` 0.3 s, `classes` 0.29 s. No single hotspot.
5. **50k-term vocabulary / 100k chain.** Remaining cost is rdflib `triples()` dispatch:
   `skos` 2.2 s, context build 1.4 s, `lexical` 1.2 s of 4.2 s profiled (1.3M `triples` calls,
   650k `Graph.objects`). In the 100k chain, `lexical` is 2.9 s of 7.2 s (1.3M `triples` calls).

## Cache-index conclusion

- Justified: none. After the algorithmic fixes every scenario finishes in a few seconds
  (the 100k-class chain in ~9 s) and the fresh profiles show no repeated-lookup hotspot above
  rdflib's own cost.
- Weak candidate (only if vocabularies of 100k+ terms matter): a `(subject, predicate) -> objects`
  index in `GraphContext` for SKOS/label predicates would remove ~1.3M rdflib `triples()` calls
  (about 40-45% of profiled time in the labels scenario). Measure again after wiring before adding.
- Not justified: further indexes for class hierarchy facts (already indexed once in `context.py`).
- CLS004 was an algorithmic problem, fixed without any index.

## Running the benchmarks

The `benchmark` marker is registered in `pyproject.toml`. The benchmarks are skipped
unless `ONTOLINT_BENCH=1` is set (a `skipif` in `tests/benchmarks/test_linter_benchmarks.py`).

They run every Monday and on demand in `.github/workflows/benchmarks.yml` (`docs/ci-schedule.md`), with the
profile of each scenario kept as an artifact for 30 days. Memory is asserted as a budget, because the peak of Python
allocations does not depend on the machine. Time is asserted only as a **growth ratio**: the whole linter runs at two
sizes (the second eight times the first) and the larger run must cost under 32 times the smaller (a linear step costs
about 8, a quadratic one 64 or more), so the check holds on any runner. There is no budget in seconds: a hosted runner
cannot promise one, and the seconds of each run are in the job log (`--durations=0`). A step that should be linear and
is not is added to `tests/test_scaling.py`, which runs in the normal suite.
