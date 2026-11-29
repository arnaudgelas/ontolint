# Inputs of the SARIF fingerprint observation

Small files that `.github/workflows/observe-sarif-fingerprints.yml` uploads to code scanning to answer the questions the
kitchen sink cannot (issues #289, #297).  `tests/test_observe_sarif_alerts.py` pins what each file does to the findings, so a rule
change that moves them is noticed before a run is read against them.

| File | Experiment | What it is |
| --- | --- | --- |
| `line.ttl` | `line` | three classes on one line: three results of one rule that start on the same line |
| `sibling-first.ttl`, `sibling-second.ttl` | `sibling` | two classes on one line, then a third added on that line: a sibling that comes |
| `move-first.ttl`, `move-second.ttl` | `move` | three classes, then four comment lines above them: every finding moves, none changes |

The `adopt` experiment uploads `tests/fixtures/kitchen_sink.ttl` once without the flag and once with it, to one category.
