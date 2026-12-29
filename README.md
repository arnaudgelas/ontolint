<p align="center">
  <img src="https://raw.githubusercontent.com/arnaudgelas/ontolint/main/logo.png" alt="ontolint logo" width="240">
</p>

# ontolint

Catch ontology-quality problems before merging changes to an RDF ontology or SKOS vocabulary. ontolint flags issues such as missing labels, conflicting ontology declarations and malformed OWL restrictions, with a rule ID and a suggested fix. Lint locally, then use the same checks in CI. Linting runs offline and never downloads ontology imports.

[![PyPI version](https://img.shields.io/pypi/v/ontolint)](https://pypi.org/project/ontolint/)
[![Python versions](https://img.shields.io/pypi/pyversions/ontolint)](https://pypi.org/project/ontolint/)
[![CI status](https://github.com/arnaudgelas/ontolint/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/arnaudgelas/ontolint/actions/workflows/ci.yml)
[![Apache-2.0 license](https://img.shields.io/badge/license-Apache--2.0-blue)](https://github.com/arnaudgelas/ontolint/blob/main/LICENSE)

## Quick start

Requires Python 3.13 or later. Install with `uv tool install ontolint` or `pipx install ontolint`. Installation normally uses PyPI.

Save this as `ontology.ttl`:

```turtle
@prefix ex: <https://example.org/transport#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

<https://example.org/transport> a owl:Ontology .
ex:Station a owl:Class .
```

Run the label check on its own:

```bash
ontolint ontology.ttl --select LEX001 --fail-on warning
```

The report includes:

```text
[WARNING] LEX001 https://example.org/transport#Station: Term has no label.
```

This command exits `1`. Change the last line to `ex:Station a owl:Class ; rdfs:label "Station"@en .` and the same command exits `0`.

For the default rule set, run `ontolint ontology.ttl`. The default gate fails on errors. Review the warnings on your own files before making warnings fail CI with `--profile ci`. Exit `0` means the run met the configured gate, `1` means findings reached the threshold or stale entries failed an explicitly enabled baseline check, and `2` means a tool or input failure. Scripts should check the process status even when they also read a report. See the [exit status reference](https://github.com/arnaudgelas/ontolint/blob/main/docs/cli.md#exit-codes).

## What to run on your project

| If you maintain… | Start here |
| --- | --- |
| An RDF/OWL ontology | Run the default checks for ontology headers, identifiers, labels, definitions, asserted hierarchies and OWL axiom patterns. |
| A SKOS vocabulary | Run the default checks or focus on `--select SKOS,LEX` to review concepts and labels. |
| An ontology with local dependencies | Use `--follow-imports` with a local catalog. By default the root file is linted on its own. Review unresolved imports before relying on closure results. |
| A SHACL shapes graph or data governed by shapes | Run `ontolint data.ttl --shapes shapes.ttl --select SHQ` for shape-quality checks. Drop the selector to also validate data with pySHACL. |
| An OBO or FAIR publishing workflow | Opt in with `--profile obo` or `--profile fair`. The FAIR profile covers offline checks. |

Findings range from structural errors to conventions that need human judgment. A clean lint run provides evidence about the checks that ran. Logical consistency requires a reasoner. The optional Docker-backed ROBOT check tests OWL profile conformance, which is a separate question. See the [rule reference](https://github.com/arnaudgelas/ontolint/blob/main/docs/rules.md) for examples and the [validation guide](https://github.com/arnaudgelas/ontolint/blob/main/docs/validation.md) for SHACL and ROBOT.

### Add a gate to an existing ontology

Review the initial findings with your intended CI options. If you decide to accept the existing findings and gate new ones, record them once and commit the baseline:

```bash
ontolint ontology.ttl --profile ci --write-baseline baseline.json
ontolint ontology.ttl --profile ci --baseline baseline.json
```

Keep the same selection and policy when writing and using the baseline. Regenerating it automatically in CI would accept new findings. See [policy and baselines](https://github.com/arnaudgelas/ontolint/blob/main/docs/policy-and-baselines.md) for tuning and matching details.

An overall coverage percentage can stay flat when one class gains a definition and another loses one. A quality snapshot tracks those terms separately. A project can then fail CI on the loss with a zero-regression budget. Try the [quality gate walkthrough](https://github.com/arnaudgelas/ontolint/blob/main/docs/quality.md#catch-a-regression-hidden-by-flat-coverage).

## GitHub Action

Save this as `.github/workflows/ontolint.yml` and set `files` to your ontology path. The Action gives reviewers a job summary and writes a SARIF file from the same run.

```yaml
name: Ontology lint
on: [push, pull_request]
permissions:
  contents: read
jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - uses: arnaudgelas/ontolint@8801788b89160dfbfdc2cb163d4c3f55cbb9c463 # v0.19.0
        with:
          files: ontology.ttl
          fail-on: error
```

When ontolint stops before writing a report (exit `2`: a usage error in `args`, a missing input, an unreadable baseline), the job summary shows a short fixed note, "No report", with the exit status, and the step log says why.

The Action supports Linux and macOS runners. The CLI also runs on Windows. See the [Action guide](https://github.com/arnaudgelas/ontolint/blob/main/docs/github-action.md) for options, release verification and the separate code scanning upload step.

## Validate a JSON report

The JSON Schema of `--format json` ships in the package, one file per `schema_version`. To check a report in Python, install `jsonschema` beside ontolint (`pip install ontolint jsonschema`; ontolint does not depend on it):

```python
import json
from importlib.resources import files
from pathlib import Path

from jsonschema import Draft202012Validator

report = json.loads(Path("report.json").read_text(encoding="utf-8"))
name = f"lint-report.v{report['schema_version']}.schema.json"  # a new version is a new file name
schema = json.loads(files("ontolint").joinpath("schemas", name).read_text(encoding="utf-8"))
Draft202012Validator(schema).validate(report)  # raises jsonschema.ValidationError
```

The schemas accept keys they do not know, so a report that gains a key in a later release, with the same `schema_version`, still validates. See the [report compatibility policy](https://github.com/arnaudgelas/ontolint/blob/main/docs/report-compatibility.md#what-the-schemas-leave-open-issue-264).

## Documentation

- [Command-line guide](https://github.com/arnaudgelas/ontolint/blob/main/docs/cli.md) for installation, profiles, rule selection and exit codes. Run `ontolint --explain RULE_ID` to look up a finding.
- [Input formats, imports and modules](https://github.com/arnaudgelas/ontolint/blob/main/docs/inputs.md) for Turtle, RDF/XML, JSON-LD and other RDF syntaxes, local catalogs, named graphs and OWL syntax conversion.
- [Reports and automation](https://github.com/arnaudgelas/ontolint/blob/main/docs/reports.md) for JSON, SARIF, Markdown, timing and quality snapshots. Pin a release when parsing reports and follow the [report compatibility policy](https://github.com/arnaudgelas/ontolint/blob/main/docs/report-compatibility.md).
- [Input safety](https://github.com/arnaudgelas/ontolint/blob/main/docs/input-safety.md) for network restrictions, resource limits and report redaction. Set a validation time budget for SHACL shapes you receive from others.
- [Development](https://github.com/arnaudgelas/ontolint/blob/main/docs/development.md) for test workflows, [contributing](https://github.com/arnaudgelas/ontolint/blob/main/CONTRIBUTING.md) for what a change needs, [changelog](https://github.com/arnaudgelas/ontolint/blob/main/CHANGELOG.md) for release changes, and [roadmap](https://github.com/arnaudgelas/ontolint/blob/main/docs/roadmap.md) for upcoming work.
- [llms.txt](https://github.com/arnaudgelas/ontolint/blob/main/llms.txt) for an index of documentation and machine-readable interfaces.

[Apache-2.0](https://github.com/arnaudgelas/ontolint/blob/main/LICENSE) · [NOTICE](https://github.com/arnaudgelas/ontolint/blob/main/NOTICE) · [Security policy](https://github.com/arnaudgelas/ontolint/blob/main/SECURITY.md) · [Catalogue sources and attribution](https://github.com/arnaudgelas/ontolint/blob/main/data/README.md)
