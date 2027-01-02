# Contributing to ontolint

Thank you for helping. This page says what a change needs before it is merged. The commands and their details are in
[docs/development.md](docs/development.md); it is not repeated here.

What it says about workflows and repository settings was read from them on 2027-01-01 and is kept up to date by hand: a
test checks that the links resolve, not that the statements are still true. Where the two disagree, the files in
[.github/workflows](.github/workflows) and [scripts/gate.py](scripts/gate.py) are right; please correct this page.

**Security problems are reported privately**, never in a public issue or pull request: see [SECURITY.md](SECURITY.md).

## Set up

ontolint needs Python 3.13 or later and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --group dev
```

## The gate

Run it on the exact commit you push:

```bash
uv run python scripts/gate.py          # add --fix to apply Ruff's formatting and fixes first
```

It runs, in this order, and stops at the first failure: `ruff format --check`, `ruff check`, pyright (strict), mypy
for your system and for Windows, the tests with warnings as errors and at least 95 % coverage (Hypothesis property
tests included), `pip-audit` (needs the network) and `uv build`. CI runs this same script. A bare `pytest` run does not
turn warnings into errors, so it can pass where the gate fails.

### The checks of a pull request

Every pull request to `main` gets these. All of them are green on its last commit before it is merged:

- `Lint, Audit & Test`: the gate above, on Linux
- `Smoke (ubuntu-latest)`, `Smoke (windows-latest)` and `Smoke (macos-latest)`: the small cross-platform suite
- `CodeQL`, `Analyze (actions)` and `Analyze (python)`: the security scan

GitHub does not enforce this: on 2027-01-02 the rules of `main` required no check
([#543](https://github.com/arnaudgelas/ontolint/issues/543)), so a pull request can be merged while one is red or still
running. Whoever merges reads them first. A timing test that fails on a busy runner ("Tests" below) and a macOS job
that [never got a runner](docs/ci-schedule.md#a-smoke-job-that-never-got-a-runner) are run again, not ignored.

## Branches and commits

- Branch from `main` and open the pull request against `main`. On a pull request, CI and the smoke jobs run only when
  its base is `main`, so one stacked on another branch gets neither, and merging it puts it on that branch, not on
  `main`. (They have other triggers, which do not help there: CI also runs on a push to `main` and in the release, the
  smoke jobs on a push to a `ci/**` branch.) If one change needs another, say which merges first.
- `main` has a linear history: rebase on `origin/main`, do not merge it into your branch. By convention the maintainer
  merges pull requests with GitHub's "Rebase and merge" and does not squash, so write each commit to stand on `main` by
  itself. This is a convention: the repository settings allow a squash too.
- Subjects follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat`, `fix`, `docs`, `test`,
  `refactor`, `perf`, `ci`, `build`, `chore`, `style`); mark a breaking change with `!` or `BREAKING CHANGE`. The
  changelog is generated from them.
- Do not change version numbers or `CHANGELOG.md`: [the release](docs/releasing.md) does.

## Tests

- **Show that a new or changed test can fail**: on `main`, with your fix reverted, or on a deliberate mutant. A bug fix
  starts from a failing test and says what the root cause was.
- **Do not weaken a check silently.** List every test or check you skip, retry, give a longer timeout or a lower
  threshold, or silence, with the reason and a tracking issue.
- CI runs the whole suite on Linux only. macOS and Windows run the tests marked `smoke` (`gate.py --smoke`), but import
  every test module, so a green pull request does not show that an unmarked test passes there. A test that only means
  something on one system needs a `skipif` with a reason; importing a POSIX-only module at import time breaks the
  Windows job whatever the marker.
- Do not add wall-clock limits. To test that something is linear, use `assert_linear` from `tests/timing_support.py`;
  after changing it or a test that calls it, run `scripts/contention_check.py` (Linux or macOS) and paste its
  table into the pull request.
- A timing test can fail on a busy runner although the code is linear
  ([#460](https://github.com/arnaudgelas/ontolint/issues/460)). Check the failing test's name before you blame or
  change your code, and say what you saw in the pull request. Do not loosen the test to get a green run.
- Pull requests do not run mutation testing (see the [mutation policy](docs/mutation-policy.md)), and they
  build the Docker image of `docker/` only when they change a file `validation.yml` watches and carry the `validation`
  label. That label did not exist on 2027-01-01 ([#511](https://github.com/arnaudgelas/ontolint/issues/511)), so test
  such a change yourself, or ask the maintainer to dispatch `validation.yml` on your branch, and say how it was tested.

## Changes users notice

- **Rules**: follow [docs/adding-rules.md](docs/adding-rules.md) (cases, catalogue row, registration, docstring
  specification) and regenerate the rule pages with `uv run python tests/rule_docs_generator.py`.
- **Severity and confidence** are decisions: record them in [docs/severity-decisions.md](docs/severity-decisions.md)
  and pin them with a test of the rule.
- **Baselines**: a finding's identity is built from its rule, focus and subject, so changing those breaks users'
  baselines. Put variable text in the message, not the subject, and explain any changed entry of
  `tests/golden/identities.json`. A change of message alone still breaks version 1 baselines (written by 0.10.x), so say
  that too. An upgrade note is an `Upgrade note` paragraph or a `BREAKING CHANGE` trailer in the commit message
  ([releasing](docs/releasing.md)). Do not regenerate golden files to make a test pass.
- **Reports, schemas, exit codes, options and the Python API** follow the
  [compatibility and deprecation policy](docs/report-compatibility.md).
- A rule change can move the finding counts on the validation corpus, which no pull request check sees
  ([#439](https://github.com/arnaudgelas/ontolint/issues/439)): say so in the pull request.
- A change that makes `action/entrypoint.py` need an ontolint option that is not released yet is not merged on its own;
  see [docs/releasing.md](docs/releasing.md).
- If `uv.lock` changes, regenerate the Action's requirements files with the commands in
  [docs/releasing.md](docs/releasing.md).

## The pull request

Fill in the [template](.github/pull_request_template.md) that GitHub offers; no check enforces it, reviewers do.

- Use `Closes #n` only when the issue is fully resolved, otherwise `Refs #n` and what is left. Give each thing you leave
  out an issue.
- **Claim only what you observed.** Say what you did not run or could not prove, label estimates as estimates, and bring
  the description and the documentation up to date after every push.
- Behaviour of other systems (GitHub, Docker, a reasoner) is an observation: say when, with which version, on what
  input, and keep the evidence or its identifiers, since run logs and artifacts expire.
