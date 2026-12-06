# SARIF `partialFingerprints`: the observation and the decision

`--sarif-fingerprints` (README, "SARIF `partialFingerprints`") writes `ontolintIdentity/v2` and, for shared identities,
`ontolintFingerprint/v1` on every SARIF result. GitHub code scanning documents only `primaryLocationLineHash`, so whether it
uses these keys to match alerts across uploads is unknown until an upload shows it (issue #149). The flag therefore stays
**opt-in in 0.17.0** (issue #191); this page says how to observe, how to read the result, and what each reading decides.

## Why it stays opt-in until observed

Turning the flag on changes the fingerprint of every alert that exists, so the next upload closes the old alerts and opens new
ones once. That cost is certain; the benefit (alerts that survive a re-serialization, and results that share a rule and a line
staying apart) depends on GitHub honouring keys it does not document. A default that may do nothing for its users and reopens
their alerts is not worth shipping on an assumption, and an observation costs one manual run.

## Observe

`.github/workflows/observe-sarif-fingerprints.yml` is a manual workflow, never a check. Run it from a **new throwaway branch**
of a repository with code scanning enabled (the alerts belong to that ref and to categories `ontolint-observe-*`; the last
jobs close them with empty reports):

```bash
git switch -c observe-sarif-fingerprints-2 && git push -u origin HEAD
gh workflow run observe-sarif-fingerprints.yml --ref observe-sarif-fingerprints-2
gh run watch
```

The first job, `preflight`, **refuses a ref that already holds an open alert in a category of the experiment** and says how to
start over. Run 46123087281 started from 138 alerts a failed run had left, so its first upload with the flag adopted them and
said nothing about what one upload does to an empty branch (#297). A refused run closes nothing: what is there was not
opened by it. Close such alerts by uploading an empty SARIF report (`runs[0].results: []`) once per category it names, or use
a branch that never ran the experiment. Alerts that were *fixed* by an earlier run are not refused; they are counted in the
table (a fixed alert that returns reopens under its old number), and a new branch has none.

Every upload is a job of its own (`plain`, `fp`, `reserialized`, `pair`, and one matrix entry per probe), chained with `needs`,
because `github/codeql-action/upload-sarif` accepts **one upload per category per job** ("only one run of the codeql/analyze or
codeql/upload-sarif actions is allowed per job per tool/category"): the experiment re-uploads to a category to see whether its
alerts stay, and closes each category it opened, which no single job can do. The last job, `cleanup`, closes every category with
an empty report, one matrix entry each. It runs after a failed job too (`!cancelled()` is a status check, so no implicit
`success()` applies) and is skipped when the run is cancelled, when `cleanup` is `false`, or when `preflight` refused the start.
After a cancellation, close the alerts by hand as above, or re-run the workflow from the same branch with `cleanup` left on.

The first run (run 45125513939, 2026-11-23) failed twice before it observed anything: the Action cannot run twice in one job
(`uv venv` refused the environments the first use left in `$RUNNER_TEMP`; fixed in the Action), and the closing upload to a category
already uploaded to in the same job was refused (fixed by this layout). It left the alerts of the `plain` category open on the
branch it ran from, which is why the second run started from alerts.

**The experiments do not share alerts.** One alert is one result at one path in one ref, and holds an *instance* for every category
that uploaded it; run 46123087281 uploaded one path to two categories, so 135 alerts held an instance of each and a category's count
was not what its upload had made. Each experiment now uploads a path of its own (`obs/<name>/...`), and the tables count an alert
in a category when **one of its instances** is (`GET /repos/{owner}/{repo}/code-scanning/alerts/{n}/instances`), not when its latest
instance is. The workflow does the reading in `scripts/observe_sarif_alerts.py`, which is tested on the shape of the API's answers.

It lints `tests/fixtures/kitchen_sink.ttl` and the small files of `tests/fixtures/sarif_observation/` with the Action of the
checkout (which installs the release its `pyproject.toml` names, so that release must carry the flag: 0.16.0 and every later
release do), uploads the reports, queries the alerts API after each upload and writes a table to the job summary, with the
reports and the snapshots kept as an artifact for 30 days:

| Experiment | Category | What it answers |
| --- | --- | --- |
| the kitchen sink, no flag | `ontolint-observe-plain` | how many alerts GitHub makes from 138 results on its own |
| the kitchen sink, with the flag | `ontolint-observe-fp` | whether the alert count follows the results or the identities |
| the same graph re-serialized, same path and category | `ontolint-observe-fp` (second upload) | whether the alerts stay the same alerts (numbers) or are closed and reopened |
| two files with one rule, focus, subject and message | `ontolint-observe-pair` | whether identical fingerprints with different artifact URIs stay two alerts |
| three classes on one line (`line.ttl`), without and with the flag | `ontolint-observe-line-plain`, `ontolint-observe-line-fp` | whether results of one rule that start on one line stay three alerts |
| a third class added on the line of two others (`sibling-*.ttl`), without and with the flag | `ontolint-observe-sibling-plain`, `ontolint-observe-sibling-fp` | whether the alerts of the two stay when a sibling comes |
| four lines of comment added above three classes (`move-*.ttl`), without and with the flag | `ontolint-observe-move-plain`, `ontolint-observe-move-fp` | whether a finding that moves inside its file stays one alert |
| the kitchen sink without the flag, then with it, to one category | `ontolint-observe-adopt` | what adopting the flag costs a category that already holds alerts: the README says every alert reopens once, and no run has observed it |

The table reads, per experiment:

* the results of each upload, and how many have no region (ONT002, LEX007 and SEC007 in the fixture: 3);
* the alerts in the category after each upload, and how many of them **kept** their number, are **new** or are **no longer open**;
* the alerts open on the ref after each upload, a running total: each experiment's figure includes the ones before it, so read
  the difference.

## Read it

| Observation | Meaning | Decision |
| --- | --- | --- |
| the re-serialized upload keeps the alert numbers and fixes none; the pair stays two alerts | GitHub honours the custom keys | make the flag the default in the next minor release, with an upgrade note (every alert reopens once), the Action input defaulting to `true`, and an escape hatch (`--no-sarif-fingerprints`, `sarif-fingerprints: "false"`) that restores today's bytes; the `sarif_default`, `sarif_shapes` and `multi_file_sarif` goldens change in the same commit |
| the re-serialized upload fixes and reopens alerts | GitHub ignores the custom keys | write `primaryLocationLineHash` (identity plus an occurrence index) instead, observe again, and only then consider a default |
| the pair becomes one alert | identical fingerprints collapse | keep `ontolintFingerprint/v1` out of the shared case or add the occurrence index; observe again |
| results without a region have no alerts | expected: code scanning needs a location | document it; no change |
| `adopt`: the second upload keeps the first one's alerts (kept = alerts, new = 0) | adopting the flag in a category that holds alerts costs nothing | the README's "every alert reopens once" is wrong for this case; correct it and the upgrade note |
| `adopt`: the second upload has new alerts and the first ones are no longer open | adopting the flag reopens the alerts, as the README says | keep the sentence; it is now observed |
| `line-plain` has fewer alerts than results, `line-fp` as many as results | without the flag GitHub merges results of one rule on one line, and the flag keeps them apart | the case for the flag, with the observation to cite |
| `sibling-*` or `move-*`: kept = alerts, new = 0 for `-fp` and not for `-plain` | the flag survives what moves lines and what comes to a line | the case for the flag |
| `sibling-*`: kept = alerts, new = 0, but the instance of a kept alert (its message, read from the alert) is another finding than before | the value was handed to a sibling (the rank follows the message: a sibling that ranks first (the rank orders by a hash of the message, not alphabetically) takes the value the other had alone, pinned by a test); the counts cannot see it | not a pass: a count of kept alerts is not evidence that the same finding kept its alert. Record each alert number with its message and focus before and after, and compare the finding behind each number |
| `sibling-*` or `move-*`: new > 0 for `-fp` | an alert is not tracked by the keys ontolint writes | not a default: read the instances of the new alerts and write `primaryLocationLineHash` (#289) |

## What `--sarif-fingerprints` writes since issue #289

**Status: experimental.** That GitHub uses the caller-provided `primaryLocationLineHash` to match alerts is a hypothesis, not an
observation. The flag stays opt-in; the first observation after a release that carries it (a clean baseline, isolated
categories, the sibling, move and two-on-one-line experiments) gates any change of the default.

The second row of "Read it" was the reading of run 46123087281, so the flag now also writes `primaryLocationLineHash`. The
decisions, and why:

| Decision | Choice | Why |
| --- | --- | --- |
| The value | `<first 16 hex digits of the version 2 identity>:<n>`, `n` the 1-based rank among the findings of the file that share the identity | the shape code scanning writes its own (`<hash>:<occurrence>`); the identity holds no message and no line, so a moved line or a re-serialized file keeps the value (whether GitHub then keeps the alert is the unobserved hypothesis); the rank keeps results that share an identity apart |
| The order of the rank | the path-free version 1 fingerprint (the message), then report order | never the line or the place in the report, which a re-serialization changes; findings equal in every compared field cannot be told apart; the rank is by design unstable when a sibling that shares the identity is inserted or removed, or its message changes (the alerts after it in message order shift by one): that is the price of keeping results of one identity apart without the line |
| The switch | the existing `--sarif-fingerprints` and the Action's `sarif-fingerprints` | a second switch would leave the first one doing nothing useful; a user who already enabled the flag may see one more re-opening of their alerts, which the flag has always warned of (not observed) |
| `ontolintIdentity/v2` and `ontolintFingerprint/v1` | both stay | code scanning ignores them (observed), but removing a documented key is a break, and the full identity is useful to a consumer of the report; revisit after the second observation |
| A result without a region | it gets the key too, and may become an alert at line 1 | alerts existed for the three results of the kitchen sink (31, 109 and 138) in a run that started from open alerts, so the first clean observation must confirm it; they describe the ontology as a whole; the README and the upgrade note say so |
| The width | 16 hex digits (64 bits) of the identity | the width code scanning writes its own with; with n distinct identities in one file the chance of any two sharing a prefix is about n^2 / 2^65 (n = 10,000: 3e-12), and the rank counts per prefix so such a pair still gets two values; a collision across files is harmless, as the value is the same for the same finding in two files anyway and the design assumes code scanning also considers the artifact location (**not yet observed**) |
| The default | unchanged: off | no run has shown alerts that stay with this key; the default changes only after one does (#191) |

The default SARIF report, and the goldens `sarif_default`, `sarif_shapes` and `multi_file_sarif`, did not change; the two goldens
`sarif_fingerprints` and `multi_file_sarif_fingerprints` pin the bytes of the flag.

**Observing it** needs a release that carries the key: the Action under test installs the ontolint release `pyproject.toml`
names from PyPI, so run `observe-sarif-fingerprints.yml` (from a new branch, see "Observe") on a commit whose `pyproject.toml`
names 0.19.0 or later. The table then answers whether the alerts of `fp`, `move-fp` and `sibling-fp` keep their numbers
(`kept` = the alerts, `new` = 0) while those of the `-plain` experiments do not.

## Result

One run observed it: [run 46123087281](https://github.com/arnaudgelas/ontolint/actions/runs/46123087281), dispatched on
2026-11-28 from the branch `observe-sarif-fingerprints` at commit `26ddd42`, every job green. The kitchen sink gave 138 results,
3 of them without a region (ONT002, LEX007, SEC007). The job summary, and the reports and alert lists kept as the run's
artifact, say (a category is that of an alert's most recent instance):

| Observation | Value |
| --- | --- |
| alerts already open when the run started | 138 (numbers 4 to 141, created 2026-11-23 by the failed first run: 135 last seen in `ontolint-observe-plain`, 3 in `ontolint-observe-fp`) |
| open alerts, category `ontolint-observe-plain` (no flag) | 135 |
| open alerts, category `ontolint-observe-fp`, after the first upload | 138 (the numbers 4 to 141: none new) |
| open alerts, category `ontolint-observe-fp`, after the re-serialized upload | 138 |
| of those, numbers that were also in `ontolint-observe-fp` after the first upload | 3 (31, 109, 138: the three results without a region) |
| of those, new alerts | 135 (numbers 142 to 276) |
| alerts still open after the re-serialized upload, last seen in `ontolint-observe-plain` | 135 (the numbers 4 to 141 except 31, 109 and 138) |
| alerts listed as fixed after the re-serialized upload | 0 |
| open alerts, category `ontolint-observe-pair` (15 results in two files) | 15 |

What it shows, each point read from those lists:

* **GitHub did not use `ontolintIdentity/v2` to match alerts.** The two reports carry the same 138 identities, yet 135 of the 138
  alerts of the re-serialized upload are new alerts. The three that kept their numbers are the results without a region, whose
  location (line 1) did not move. This is the second row of the table in "Read it": write `primaryLocationLineHash` instead,
  observe again, and only then consider a default. The flag stays **opt-in**. The report carries no `primaryLocationLineHash`;
  the alerts were matched on a value GitHub computed itself (the upload prints "Adding fingerprints to SARIF file"), which this
  run did not read back.
* **The 135 alerts the re-serialized upload did not match are still open**, with their latest instance in the `plain` category, which
  that run did not upload again. That is why none was listed as fixed. The alerts of the two categories are therefore not
  independent: one alert can hold an instance of each, and a category's count is not the number of alerts that upload created.
* **The first upload with the flag did not reopen anything**: its 138 alerts are the 138 that were already open, with their numbers,
  including the 135 an upload without the flag had made. In this run the flag changed no alert number, but the upload went to another
  category than the alerts' last instance; adopting the flag in one category of an existing repository was **not** observed, so the
  README's "the next upload closes the old alerts and opens new ones once" is neither confirmed nor refuted here.
* **A result without a region is not in the 135 alerts of the upload without the flag, and is one of the 138 of the upload with it**
  (alerts 31, 109 and 138, at line 1): the fourth row of the table expected no alert, and the flag changes that. The alerts existed
  before the run, so this reads the categories of the alerts, not what one upload alone creates.
* **Identical fingerprints in two files stayed two alerts** (15 results, 15 alerts), so the third row does not apply.

Not shown: the run did not try a result that moves inside its file without a re-serialization, two results of one rule on one
line, or a sibling finding added or removed (the experiments 1, 5 and 6 of the matrix on issue #149), and it started from alerts a
previous run had left open, so it does not isolate what one upload does to an empty branch.

The outcome is recorded on issue #149 with the run's URL. Until a run that writes `primaryLocationLineHash` shows alerts that
stay, the answer to "should it be the default?" is no.
