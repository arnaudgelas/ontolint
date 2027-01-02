# Instructions for coding agents

ontolint is a Python command line linter for RDF ontologies, SKOS vocabularies and SHACL shapes. It runs offline, and
people gate their CI on its findings, exit codes and reports, so a small change of output can break someone's build.

This file is for any coding agent, and for people who want the short version. It adds no rule:
[CONTRIBUTING.md](CONTRIBUTING.md) says what a change needs before it is merged. Read it before your first change. No
particular agent, plugin or orchestration tool is needed or expected.

## Commands

Python 3.13 or later and [uv](https://docs.astral.sh/uv/). Run everything from the root of the repository.

```bash
uv sync --group dev                              # set up
uv run ontolint tests/fixtures/clean.ttl         # run the linter
uv run pytest -q --no-cov tests/test_timing.py   # one test file, while you work
uv run python scripts/gate.py --fix              # the gate, after Ruff's formatting and fixes
uv run python scripts/gate.py                    # the gate as CI runs it, on the commit you push
```

The gate is format, lint, pyright (strict), mypy for your system and for Windows, the tests with warnings as errors and at
least 95 % coverage, a dependency audit (needs the network) and the build. It takes minutes. A `pytest` run that passes is
not the gate. More commands: [docs/development.md](docs/development.md).

## Where things are

| Path | What |
| --- | --- |
| `src/ontolint/cli.py` | the command line, the top layer: nothing below imports it |
| `src/ontolint/engine.py`, `linter.py` | run the selected rules; the `Linter` class of the Python API |
| `src/ontolint/rules/` | one module per group of rules; they judge a graph and know no report format |
| `src/ontolint/data/rule_catalogue.csv` | every rule, implemented or proposed |
| `src/ontolint/adapters/` | pySHACL and ROBOT |
| `src/ontolint/reporting.py`, `baseline.py`, `quality.py` | reports, accepted findings, quality snapshots |
| `action/`, `action.yml` | the GitHub Action, which installs a released ontolint |
| `tests/rule_cases/` | the flagged and clean examples of each rule |
| `docs/rules.md`, `docs/rules/` | **generated**: `uv run python tests/rule_docs_generator.py` |

`tests/test_architecture.py` fails when a module imports from a layer above it.

## How to work

- **Bug**: write a test, see it fail on `main`, and find the root cause before you change code.
- **Feature**: settle the intent, the scope, the test cases and the design before you write code.
- **Then** show that each new test can fail (undo the fix, or break the code on purpose), run the gate, try the change on
  a real input, and ask what could go wrong.
- Write it down in the [pull request template](.github/pull_request_template.md), heading by heading. Report only what you
  ran and saw; say what you skipped or could not prove.

## Easy to get wrong

- A finding's rule, focus and subject are its identity in users' baselines. Put variable text in the message.
- Do not regenerate `tests/golden/` to make a test pass. A changed entry is a change users see: explain it.
- Do not skip, loosen or silence a check without saying so in the pull request, with the reason and an issue.
- Options, exit codes, report fields and the names of the Python API follow the
  [deprecation policy](docs/report-compatibility.md): a release warns first, a later one refuses or removes.
- Nothing may fetch from the network while linting: see [docs/input-safety.md](docs/input-safety.md).
- Output must not depend on hash or graph order. Sort before you report.
- Test that code is linear with `assert_linear` from `tests/timing_support.py`, never with a limit in seconds.
- Leave version numbers and `CHANGELOG.md` to [the release](docs/releasing.md). A tag `v*.*.*` publishes to PyPI.

## Ask a person first

Merging, pushing to `main`, tags and releases, repository settings, and anything posted to another project. Security
problems are reported privately: [SECURITY.md](SECURITY.md).
