# GitHub Action

The composite Action writes SARIF and, by default, a Markdown job summary in a single lint run. The [README](../README.md#github-action) has a workflow for getting started.

## Upload SARIF to GitHub code scanning

`action.yml` at the root of this repository is a composite Action. `uses: arnaudgelas/ontolint@vX.Y.Z`
runs ontolint X.Y.Z: the Action reads the version from the `pyproject.toml` of the commit the tag
points to and installs exactly that release from PyPI (never the latest) after checking its PyPI
attestation, with its dependencies from `action/requirements.txt`, a hash-locked export of `uv.lock`. One step lints the files and writes both
reports, so a job needs no second run of its own:

```yaml
name: Ontology lint and code scanning
on: [push, pull_request]
permissions:
  contents: read
jobs:
  ontolint:
    permissions:
      contents: read
      security-events: write
    runs-on: ubuntu-latest # Linux or macOS: on a Windows runner the Action stops with one error
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - id: ontolint
        uses: arnaudgelas/ontolint@8801788b89160dfbfdc2cb163d4c3f55cbb9c463 # v0.19.0
        with:
          files: |
            ontology.ttl
            modules/
          fail-on: error
      - uses: github/codeql-action/upload-sarif@33d7b85da1a04171e211befe2c739303b9a4c066 # v4.39.3
        if: ${{ !cancelled() && hashFiles('ontolint.sarif') != '' }}
        with:
          sarif_file: ${{ steps.ontolint.outputs.sarif-file }}
```

## Inputs and outputs

| Input | Meaning |
| --- | --- |
| `files` (required) | Files or directories, one per line, inside the workspace (symlinks resolved; anything outside is refused). |
| `args` | More ontolint options, one argument per line (`--profile` and `strict` on two lines). `--format`, `--output`, `--also-write`, `--measurements`, `--list-rules`, `--explain`, `--version` and `--help` are refused, abbreviations included: the Action chooses the report format and file. |
| `fail-on` | `error`, `warning`, `info` or `never`; empty keeps ontolint's default. |
| `sarif-file` | Where to write the SARIF report (default `ontolint.sarif`); it must resolve inside the workspace. |
| `summary` | `true` (default) appends the [Markdown summary](reports.md#pull-request-summary-markdown) to the job summary. |
| `sarif-fingerprints` | `false` (default). `true` passes `--sarif-fingerprints` to the run, see [SARIF `partialFingerprints`](reports.md#sarif-partialfingerprints). `--sarif-fingerprints` in `args` is refused. |

Outputs are `sarif-file` (the intended report path), `summary-file` (the Markdown summary path if generated, kept
until the job ends) and `exit-code` (the [process exit code](cli.md#exit-codes)). When enabled, the summary shares a
lint run with SARIF through `--also-write markdown=SUMMARY`. The upload step uses `!cancelled()` so it can run
after findings fail the lint step.
When the run writes no Markdown summary, because ontolint stopped before writing a report (exit `2`: a usage error in
`args`, a missing or unreadable input, an unreadable quality baseline, a policy error), the job summary gets a fixed
note instead (#383): a `## ontolint` heading and "**No report**: ontolint exited with status 2 before writing one; see
the step log." The note never quotes ontolint's output, which is untrusted and stays in the step log, and
`summary-file` stays empty, so a consumer can tell that no report exists. With `summary: false` nothing is appended.
An input the Action itself refuses (for example `--format` in `args`) stops the step before ontolint runs, with an
error annotation and no job summary.
Earlier versions of the Action ran ontolint twice, once per format, which cost a whole second run and could make the
two reports disagree under `--max-validation-seconds` (`docs/action-run-cost.md`). A tool failure (exit `2`) can leave
no SARIF file, so the upload step checks the default file path. Update that check if you set a custom `sarif-file`.
`--quality-baseline` in `args` shows the comparison in the summary
(#367): the CLI accepts a baseline when any report of the run is json or Markdown, and the Action's summary is. With
`summary: false` SARIF is the only report, so a baseline then needs a policy with a `delta` budget. An Action pinned to a
release that predates #367 still stops that invocation with exit `2` before linting.

### More than 25,000 results

GitHub code scanning [rejects a SARIF file](https://docs.github.com/en/code-security/reference/code-scanning/sarif-files/sarif-support)
with more than 25,000 results in one run, and the Action writes one run for all its `files`. The report is then complete and the
lint step has its usual exit code, but the upload is refused and code scanning gets none of the findings, errors included. The log of
the lint step says so before the upload, with the rules that have the most results:

```text
TOOL002: warning: SARIF: 78,012 results in one run; GitHub code scanning rejects a run with more than 25,000. Rules with the most results: ...
```

The job summary does not repeat it. To get under the limit, leave rules out (`--ignore` or `--select` in `args`), accept the existing findings with
`--baseline`, or split `files` over several steps, each with its own `sarif-file` and its own `category` in the upload step.
Between 5,000 and 25,000 results the upload is accepted and GitHub includes the 5,000 of highest severity; ontolint says nothing then
([why](report-compatibility.md#more-results-than-github-code-scanning-accepts-issue-381)).

## Runner support and trust boundaries

- It runs on Linux and macOS runners only: its steps are bash and its virtual environment has the POSIX layout
  (`bin/python`). On a Windows runner, hosted or self-hosted, its first step (which uses Windows PowerShell, so it
  needs no Git Bash) fails the job with one error annotation, before anything is installed; install ontolint from PyPI and run `ontolint` in your own step there (the CLI itself is tested on
  Windows, `.github/workflows/smoke.yml`).
- It asks for no token and needs no permission. It does **not** upload the SARIF report: uploading needs
  `security-events: write`, which a caller grants to the one job that needs it, and a caller can also keep the
  report as an artifact. The upload step above is the caller's.
- Every input reaches the Action as an environment variable, never inside a shell command. The child
  process gets only `PATH`, `HOME`, locale and temporary-directory variables, not the job's secrets, and
  everything ontolint prints is wrapped in `::stop-commands::` with a token drawn for that run, so text from an
  ontology cannot become a workflow command.
- Every action it uses and the uv version are pinned; Renovate keeps them current. `uv` installs the
  dependencies, and the program that checks the attestation (`action/verify-requirements.txt`), with
  `--require-hashes`, from `https://pypi.org/simple` whatever the caller's index settings are.
- The ontolint wheel is verified, not hash-pinned: a wheel's hash cannot be in the commit that is tagged
  before the wheel is published. The Action downloads the one `ontolint-X.Y.Z-py3-none-any.whl` that PyPI
  lists (from `files.pythonhosted.org`, against the sha256 PyPI lists, which only shows the download is whole),
  runs `pypi-attestations verify pypi --repository https://github.com/arnaudgelas/ontolint` on it, and
  installs that same file, offline, only when it passes. The attestation (PEP 740, a Sigstore signature that
  Trusted Publishing makes at upload) shows that these bytes were published by this repository's release
  workflow through PyPI's Trusted Publisher, so a file that someone with a PyPI token uploaded, or that PyPI
  or a mirror altered, is refused. What you still trust: the Sigstore trust root and this repository's
  release workflow and PyPI Trusted Publisher configuration (an attestation names the repository, not the tag
  or the commit), the hash-locked verifier and dependencies, and the tag itself, which selects the
  version. If PyPI or Sigstore is unreachable the step fails; it never installs an unverified wheel.
- `files` (and `sarif-file`) must resolve inside `GITHUB_WORKSPACE`, symlinks included, and ontolint runs
  from the workspace. A file outside it (`../x`, an absolute path, a link that leaves) is refused; copy or
  check out what you lint into the workspace first.
- Code scanning ignores SARIF property bags, so `properties.evidence` and the suggestions do not reach its
  interface (the SARIF file and the `--format json` report keep them). With the default settings,
  code scanning computes fingerprints from the source line, so re-serializing an
  ontology can re-open its alerts (135 of 138 in the run of 2026-11-28, whose report held no
  `primaryLocationLineHash`, so code scanning computed it).
- `--convert-with-robot` (Docker) is not available in the Action.

There is no `--format github`: workflow commands cap the annotations per step and job, so findings reach
GitHub as SARIF and as the summary. The one workflow-command helper, `ontolint.github.escape_data`, escapes the
Action's own error annotations.
