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
