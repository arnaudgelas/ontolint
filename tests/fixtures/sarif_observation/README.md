# Inputs of the SARIF fingerprint observation

Small files that `.github/workflows/observe-sarif-fingerprints.yml` uploads to code scanning to answer the questions the
kitchen sink cannot (issues #289, #297, #368).  `tests/test_observe_sarif_alerts.py` pins what each file does to the findings, so a rule
change that moves them is noticed before a run is read against them.

| File | Experiment | What it is |
| --- | --- | --- |
| `line.ttl` | `line` | three classes on one line: three results of one rule that start on the same line |
| `sibling-first.ttl`, `sibling-second.ttl` | `sibling` | two classes on one line, then a third added on that line: a sibling that comes |
| `move-first.ttl`, `move-second.ttl` | `move` | three classes, then four comment lines above them: every finding moves, none changes |
| `handoff-one.ttl`, `handoff-two.ttl`, `handoff-shapes.ttl` | `handoff`, `handback` | with the shapes, one SHACL001 result per `TODO` comment, all of one identity (shape, constraint, focus) and told apart only by the message; `two` adds a note whose result ranks first, so it takes the `primaryLocationLineHash` the other had alone. `handoff` uploads `one` then `two`, `handback` `two` then `one` |

The `adopt` experiment uploads `tests/fixtures/kitchen_sink.ttl` once without the flag and once with it, to one category.

`expected.json` counts, by rule, the findings each two-stage experiment is expected to retain, remove and add, as this
checkout's ontolint reports them (`fp` is the kitchen sink and its re-serialization). The workflow lints with the release
`pyproject.toml` names, so its summary compares the hosted reports with these counts and marks a row whose rule counts
drifted (#402); `test_the_pinned_findings_are_those_this_checkout_reports` keeps the file true of this checkout.
