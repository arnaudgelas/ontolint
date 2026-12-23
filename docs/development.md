# Development and quality checks

Run these commands from a repository checkout.

## Development setup

```bash
uv sync --group dev
```

In a development checkout run the command through uv, for example
`uv run ontolint ontology.ttl`. For a standard `pip` environment, install the
package and its test tools:

```bash
python -m pip install -e .
python -m pip install pytest hypothesis pytest-gremlins pytest-xdist pytest-randomly pytest-archon pytest-timeout
```

## Local checks

The gates CI enforces on every change: Ruff (lint and format), pyright in strict mode and mypy
(host and Windows), tests with at least 95 % coverage, a dependency audit, and a distribution
build; scheduled/manual mutation testing targets at least 85 % of mutants killed
([policy](https://github.com/arnaudgelas/ontolint/blob/main/docs/mutation-policy.md)). Dependencies
are managed with [uv](https://docs.astral.sh/uv/).

```bash
# The full validation gate, exactly as CI runs it (add --fix to apply Ruff fixes first)
uv run python scripts/gate.py

# The small cross-platform suite (tests marked `smoke`: parsing, the spawn worker, the command line, the built
# wheel); pull requests run it on Linux, macOS and Windows (.github/workflows/smoke.yml). A test that only means
# something on one system carries a `skipif` marker with a reason, and tests/test_platform_skips.py refuses a
# platform skip without one
uv run python scripts/gate.py --smoke

# Unit and property-based tests (coverage must stay at or above 95%)
uv run pytest -q

# Run tests in parallel
uv run pytest -q -n auto

# Skip the slow Hypothesis and fuzz tests
uv run pytest -q -n auto -m 'not slow'

# The order is shuffled on every run (pytest-randomly); the seed is in the header. Replay a failing
# order with it, or switch shuffling off
uv run pytest -q -p randomly --randomly-seed=12345
uv run pytest -q -p no:randomly

# A test that runs longer than 600 s (the `timeout` of pyproject.toml, pytest-timeout) fails with its name and a stack
# instead of holding the run. Raise it for one test with @pytest.mark.timeout(N), or for a run with --timeout=N
uv run pytest -q --timeout=60

# The linear-time tests under load (#362): the suite twice at once beside CPU-bound loops. Run it after changing
# tests/timing_support.py or a test that calls assert_linear, and paste its table into the pull request; it is local
# on purpose, since a hosted runner's neighbours would be measured as much as the tests. POSIX only (Linux, macOS):
# it stops each suite's pytest-xdist workers through their process group
uv run python scripts/contention_check.py                 # two full suites, one hog per two cores
uv run python scripts/contention_check.py --timing-only   # only the files that call assert_linear

# Writing a linear-time test (tests/timing_support.py): build the input outside the two callables, and make each
# call do the same work as the last; the small one is called four times as often. A callable that consumes an
# iterator, grows a sink or fills a cache a later call reads gives a ratio of its own history; this is not checked,
# so a reviewer reads it. A fresh stream, index or scan per call is what every current caller does (audited in #459).
# What the helper guards is gross, repeatable regressions: a ratio of at least 6x in two measurements in a row. A ratio
# within about a tenth of the limit, or one superlinear only under some cache or load states, needs an operation
# count, not a clock (#463). After a change, the negative controls must still fail
uv run python scripts/run_timing_controls.py

# The package's layering (pytest-archon): rule modules never import the CLI, and so on
uv run pytest -q --no-cov tests/test_architecture.py

# Metamorphic tests (tests/test_metamorphic_*.py, helpers in tests/metamorphic_support.py): each applies a
# transformation whose effect is known and asserts that relation, with no expected findings to maintain.
# Serialisation, Turtle noise, duplicate triples and islands, multi-file runs, policy knobs, baseline round
# trips, report formats and namespace renaming each have a file
uv run pytest -q --no-cov tests/test_metamorphic_*.py

# Type checks
uv run pyright && uv run mypy && uv run mypy --platform win32

# Mutation testing (opt-in; the order stays fixed)
uv run pytest -p no:randomly -m 'not slow' --gremlins --no-cov --gremlin-parallel --gremlin-cache

# Lint and format the project
uv run ruff check . && uv run ruff format --check .
```

Hypothesis tests generate RDF graphs and check properties of the linter, such as
deterministic output and agreement of cycle diagnostics with an independent
reachability oracle. A mutation-based fuzzer (`tests/fuzz/`) feeds mutated
files to the loader, the rules and the CLI. Both are marked `slow`; run the
longer profile with `HYPOTHESIS_PROFILE=ci-deep`. Mutation testing targets the
engine, linter, CLI, loader, reporting, source locations, adapters and rules (see
[docs/mutation-policy.md](https://github.com/arnaudgelas/ontolint/blob/main/docs/mutation-policy.md)).
To add rules, see [docs/adding-rules.md](https://github.com/arnaudgelas/ontolint/blob/main/docs/adding-rules.md).

## Releasing

`uv run python scripts/bump_version.py {major|minor|patch|X.Y.Z}` updates the version files and
`CHANGELOG.md`; it never commits, tags or pushes. See
[docs/releasing.md](https://github.com/arnaudgelas/ontolint/blob/main/docs/releasing.md).

## CI workflows

`.github/workflows/ci.yml` runs `scripts/gate.py`: Ruff, Pyright, mypy (host and
Win32), tests with coverage and warnings as errors, `pip-audit` and the package build. All actions are pinned to
commit SHAs and the uv version is pinned; Renovate keeps both current (its one configuration is
`renovate.json`, which automerges only non-major updates of the dev tools and the pinned actions once CI passes; the monthly lock file refresh
is reviewed by hand, because the Action's two exported requirements files must be regenerated with it).

`.github/workflows/fuzz.yml` runs the mutation fuzzer weekly with a longer
budget per target and uploads any crashing input.

`.github/workflows/release.yml` runs on a `vX.Y.Z` tag: it calls the CI
workflow, requires a green CodeQL scan of the tagged commit, checks that the
tag matches the version in `pyproject.toml`, builds the distributions,
publishes them to PyPI with Trusted Publishing from the `pypi` environment,
installs the published version from PyPI and lints a file with it, and
finally runs the [GitHub Action](github-action.md#github-action) at the new tag on a fixture.

`.github/workflows/validation.yml` runs weekly and on manual dispatch:

- ROBOT Docker image build and smoke test (also on pull requests that touch
  `docker/` and carry the `validation` label). Logs are uploaded as artifacts.
- Mutation testing with the command above plus JSON/HTML reports, followed by
  `.github/scripts/mutation_gate.py`, which enforces the per-operator and
  overall thresholds. Reports are uploaded as artifacts.

The operators, thresholds, scope, waiver process and blocking/advisory rules
are defined in [docs/mutation-policy.md](https://github.com/arnaudgelas/ontolint/blob/main/docs/mutation-policy.md).

## Rule reference

[docs/rules.md](https://github.com/arnaudgelas/ontolint/blob/main/docs/rules.md) is the index of every rule,
by family. Each family's page under `docs/rules/` documents its rules with
their severity and fix, their specification (quoted from the docstring of the
module that implements them, with the notes the module's rules share), then
every flagged and every clean test case, each flagged graph case with the
message the linter reports (a case run through the command line or an
adapter shows none). Rules that are not implemented yet are listed as TODO.
The pages are generated; regenerate them with
`uv run python tests/rule_docs_generator.py`.

## Logo provenance

See [LICENSE](../LICENSE) and [NOTICE](../NOTICE) for licensing terms.

The logo (`logo.png`) was made with an AI image generator and added by the maintainer on
2026-11-07 (`84045cc`); which generator was used is not recorded. It is in the repository only,
not in the sdist or the wheel. Some jurisdictions, the United States among them, do not grant
copyright to images made without human authorship, so the copyright line above may not cover the
logo; whatever rights in it the project holds are under the same Apache-2.0 licence.
