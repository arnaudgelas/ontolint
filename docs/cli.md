# Command-line guide

Install ontolint, select checks and interpret the process exit status. Run `ontolint --help` for the options in your installed version.

## Requirements and installation

Python 3.13 or later is required. ontolint is published on
[PyPI](https://pypi.org/project/ontolint/) and installs a command named `ontolint`.

Install it as a standalone tool, isolated from your other Python packages:

```bash
# uv (recommended)
uv tool install ontolint

# or pipx
pipx install ontolint

# or into the current environment
python -m pip install ontolint
```

Run it once without installing it:

```bash
uvx ontolint ontology.ttl
```

Upgrade with `uv tool upgrade ontolint`, `pipx upgrade ontolint` or
`python -m pip install --upgrade ontolint`. Check the installation with:

```bash
ontolint --version
ontolint --help
```

`python -m ontolint` works as well. Docker is needed for `--owl-profile` and `--convert-with-robot`.

To try the unreleased development version, install from GitHub instead, for
example `uv tool install git+https://github.com/arnaudgelas/ontolint`. From a
clone of the repository, `uv tool install .` installs the checkout and
`uv tool install --editable .` keeps it linked to your working copy.

## Run the linter

Use the library directly when integrating ontolint into Python applications:

```python
from rdflib import Graph
from ontolint import Linter

graph = Graph().parse("ontology.ttl")
findings = Linter(graph, base="https://example.org/ont#").run()
```

`Linter`, `Finding` and `main` are the public Python names; every other module path is internal. How a public name or an option
is deprecated before it goes: [the deprecation rule](report-compatibility.md#the-python-api-and-the-command-line-options-issue-498).

The CLI uses the same lint engine. In a development checkout, prefix the commands with `uv run`.

```bash
# Text report
ontolint ontology.ttl \
  --base 'https://example.org/ont#'

# JSON report written to a file
ontolint ontology.ttl \
  --base 'https://example.org/ont#' \
  --format json --output report.json

# Fail a CI job for warning- or error-level findings
ontolint ontology.ttl --fail-on warning
```

## Exit codes

| Exit code | Meaning |
| --- | --- |
| `0` | No finding meets the configured `--fail-on` threshold. |
| `1` | At least one finding meets the threshold, or `--fail-on-stale-baseline` finds unmatched baseline entries. |
| `2` | Tool failure: unreadable input or configuration, an unknown rule selector, a usage error, a report that cannot be written to `--output` (`TOOL001: report output failed: ...`) or to a file of `--also-write`, or a requested rule that `failed` or is `unsupported`, whatever its [`unsupported_kind`](reports.md#rule-execution-status) (for example `--owl-profile` without Docker, or a SHACL validation that exceeds `--max-validation-seconds`). |
| `141` | The reader of stdout or stderr closed the pipe before the output was written, as `head` does when a long report is piped into it. This is 128 plus SIGPIPE, the status a shell reports for `cat`, `grep` or `git` in the same case. Nothing is printed, and the report and the verdict are not delivered. |

**Console encoding.** A `text` or `markdown` report is written to stdout in the encoding of the stream. When that encoding cannot
hold a character of the report (a Windows pipe under cp1252, `PYTHONIOENCODING=ascii`, a lone surrogate), the character is
written as a backslash escape such as `\u65e5`, as JSON and SARIF always do, `TOOL002: warning: the console encoding cannot
represent every character of the report` goes to stderr, and the exit code is the findings': an encoding belongs to the terminal,
not to the ontology. Use `--output FILE` (always UTF-8, exact, and a failure if UTF-8 cannot hold the text) or `--format json`
for the exact text. Before 0.17.0 this was `TOOL001` and exit `2` (issue #150).

Exit `141` outranks `0` and `1` but not `2`: a run that had already failed says so, and its `TOOL001`
lines still go to stderr. It happens only when a write really fails, so a short output that
fits in the pipe before the reader leaves is delivered and exits as usual. A closed stderr
(`ontolint ... 2>&1 | head`) ends the run with `141` at its first diagnostic, before there is a
report; once the report is out it changes nothing. A report that cannot be flushed for another
reason, a full disk for example, is `TOOL001` and exit `2`, as with `--output`. `--help` and usage
errors keep argparse's `0` and `2`. A closed pipe on Windows is reported by the operating system
as `OSError` (EINVAL) and is not handled yet.

Exit `2` outranks `1`: when a requested backend did not deliver a verdict the run cannot
pass, even with `--fail-on never`. The report is still written so you can see why. Rules that
are `skipped` (no shapes supplied, no OWL profile requested, ignored) never change the exit code.

A SARIF report with more than 25,000 results is written in full with the usual exit code, and `TOOL002` warns on stderr that GitHub
code scanning would reject it; the report carries the same warning
([details](report-compatibility.md#more-results-than-github-code-scanning-accepts-issue-381)).

Advisory messages go to stderr and leave the exit code and report unchanged.
`TOOL002` warns that `--base` selects none of the declared terms, or that `--timing` does nothing
(a Markdown-only run, `--compare-quality`: see [Timing](reports.md#timing)), and `TOOL003` notes that a
linted file looks like a SHACL shapes graph (more shapes than declared terms), which should
probably be passed with `--shapes` instead. With `--follow-imports`, `TOOL004` notes a catalog
entry that names a missing file. `TOOL005` notes when most terms without a definition (`LEX002`)
carry an unrecognised predicate named like one, and suggests `extra_definition_predicates`; besides
the built-in and configured lists, any predicate the ontology declares `rdfs:subPropertyOf` or
`owl:equivalentProperty` one of them, directly or through a chain of such links (cycles are fine),
already counts. `TOOL006` says
when `--module-annotation` cannot group a file (its prefix is not declared, or no term carries the
predicate), `TOOL007` names the validator `--shapes-from-profile` uses (or passes over, when it is
not SHACL), `TOOL008` warns that a file under
`--pattern-library` does not parse and was skipped, `TOOL009` names each shape library a
shapes file imports, and `TOOL010` warns that a file under `--import-dir` was skipped because the
safe loader refused it (too large, compressed, an external DTD; the line gives the `SEC` rule and
its message), so no import resolves to it.

## Discovering rules

```bash
ontolint --version
ontolint --list-rules                 # table
ontolint --list-rules --format json   # machine-readable
ontolint --explain SHQ001             # title, severity, fix, backend, scope, requirements
```

`--list-rules` shows the catalogue *status* of every rule: `implemented` (built and run) or
`proposed` (planned only; it has no severity or scope, cannot be selected and never runs). This is
different from the per-run *execution status* below. In the JSON of `--list-rules` and `--explain`,
`selectable` says whether `--select` and `--ignore` accept the rule: it is `false` for the proposed
rules and for the pipeline rules (backend `cli`, see below), which are implemented but always apply.
Before 0.12.0 it was `true` for every implemented rule; read `status` to tell implemented rules
apart. `--explain` on an unknown identifier exits `2`.

## Selecting rules and profiles

`--select` and `--ignore` take rule identifiers (`ONT001`) or family prefixes (`ONT`),
case-insensitively, comma-separated and/or repeated. Unknown selectors, empty entries
(`ONT,`) and proposed-only rules are errors (exit `2`), so a typo never becomes an empty run.
So is a selector that names only *pipeline rules* (`TOOL001: configuration failed:
PipelineSelectorError: ...`, before any input is read): the safe-loader refusals `SEC001`,
`SEC002`, `SEC003`, `SEC006`, `SEC009`, `SEC010`, `SEC011`, `SEC013` and `SEC015`, the
diagnostics `INPUT001` and `TOOL001`, and the `INPUT` and `TOOL` families. They are not findings
and always apply, so no selection can change them (`--list-rules --format json` shows them with
backend `cli` and `"selectable": false`). The `SEC` family is accepted: it selects or ignores the graph rules `SEC004`,
`SEC005`, `SEC007`, `SEC008`, `SEC012`, `SEC014` and `SEC016`.

`--profile` picks a bundle of defaults:

| Profile | Rules | Severity overrides | Default `--fail-on` |
| --- | --- | --- | --- |
| `minimal` | `ONT`, `IRI`, `DATA`, `SKOS`, `SHACL`, `SEM` (structural integrity) | none | `error` |
| `recommended` | all (same as no profile) | none | `error` |
| `ci` | all | none | `warning` |
| `strict` | all except `SEC007` | `ONT003` becomes `error` | `info` (any finding fails) |
| `obo` | all, plus the opt-in `OBO` family | none | `warning` |
| `fair` | all, plus the opt-in `FAIR` family | none | `warning` |

**Opt-in rule families.** The `OBO` family (OBO Foundry conventions) and the `FAIR` family (offline publishing
checks) never run by default: it is excluded from running without a profile and from
`recommended`, `ci`, `strict` and `minimal`. Enable them with `--profile obo`,
`--profile fair`, `--select OBO`, `--select FAIR` or a single id such as `--select OBO003`. `--list-rules` and `--explain` mark these
rules as opt-in. An explicit `--select` replaces a profile's selection, so
`--profile obo --select LEX` runs only `LEX`.

Precedence when options combine:

1. The rule set is `--select` if given, else the profile's rules, else all rules. `--select`
   *replaces* the profile's selection.
2. Ignores always win over selection: `--ignore`, the profile's ignores and the policy file's
   `ignored_rules` are unioned and removed. Policy `ignored_rules` remain exact identifiers,
   and an identifier there or in `severity_overrides` that names no implemented rule is an error
   (`GOV020`, exit 2), so a typo cannot silently leave a rule running. So is one that names a
   pipeline rule (see above): it always applies, so the entry could not change anything.
3. Severity overrides: profile first, then the policy file's `severity_overrides` (policy wins).
4. `--fail-on`: the command line, else the profile's value, else `error`.

Other policy values (base, languages, thresholds) behave as before: explicit CLI options beat
the policy file.
