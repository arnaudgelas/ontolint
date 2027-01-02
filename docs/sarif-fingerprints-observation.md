# SARIF `partialFingerprints`: the observation and the decision

`--sarif-fingerprints` ([reports guide](reports.md#sarif-partialfingerprints)) writes `ontolintIdentity/v2` and, for
shared identities, `ontolintFingerprint/v1` on every SARIF result, and since issue #289 `primaryLocationLineHash`.
GitHub code scanning documents only that last key: it ignored the two others (issue #149) and was observed to use it,
without keeping every alert with it ("Result"). The flag is **opt-in in 0.17.0** and later (issue #191), until one run
meets every condition of "Promotion to the default"; this page says how to observe, how to read the result, and what
each reading decides.

## Why it stays opt-in

Turning the flag on changes the value code scanning is given for every alert that exists, so the next upload
may close the old alerts and open new ones. In the one adoption observed it did, once (`adopt`: 138 of 138, 2026-12-26). The benefit is
alerts that survive what moves lines; it has been observed in part: 102 of 138 alerts survived a re-serialization of a
whole ontology, against 3 without the key. A default that reopens its users' alerts is not worth shipping while the
other 36 are not explained.

## Observe

`.github/workflows/observe-sarif-fingerprints.yml` is a manual workflow, never a check. Run it from a **new throwaway branch**
of a repository with code scanning enabled (the alerts belong to that ref and to categories `ontolint-observe-*`; the last
jobs close them with empty reports):

```bash
git switch -c observe-sarif-fingerprints-2 && git push -u origin HEAD
gh workflow run observe-sarif-fingerprints.yml --ref observe-sarif-fingerprints-2
gh run watch
```

Before you cite a run on this page, keep its archive: GitHub deletes it after 30 days ("The evidence kept").

```bash
gh api repos/arnaudgelas/ontolint/actions/artifacts/ARTIFACT_ID/zip > sarif-observation-RUN_ID.zip
shasum -a 256 sarif-observation-RUN_ID.zip      # equal to the artifact's `digest`
gh release upload evidence-sarif-fingerprints sarif-observation-RUN_ID.zip
```

The first job, `preflight`, **refuses a ref that already holds an open alert in a category of the experiment** and says how to
start over. Run 46123087281 started from 138 alerts a failed run had left, so its first upload with the flag adopted them and
said nothing about what one upload does to an empty branch (#297). A refused run closes nothing: what is there was not
opened by it. Close such alerts by uploading an empty SARIF report (`runs[0].results: []`) once per category it names, or use
a branch that never ran the experiment. Alerts that were *fixed* by an earlier run are not refused; they are counted in the
table (a fixed alert that returns reopens under its old number), and a new branch has none. The refusal is stricter than the
table on purpose: it counts an alert open on the ref with an instance in a category of the experiment **whatever that
instance's state**, while the table counts an alert in a category only through an instance open there. An alert open
elsewhere with a fixed instance in an experiment's category would come back under its number when that category is uploaded
again, and it is in neither the open nor the fixed list of that category, so it would read as a new alert; refusing it keeps
every number the run reads either fixed before the run (listed) or the run's own.

Every upload is a job of its own (`plain`, `fp`, `reserialized`, `pair`, and one matrix entry per probe), chained with `needs`,
because `github/codeql-action/upload-sarif` accepts **one upload per category per job** ("only one run of the codeql/analyze or
codeql/upload-sarif actions is allowed per job per tool/category"): the experiment re-uploads to a category to see whether its
alerts stay, and closes each category it opened, which no single job can do. The last job, `cleanup`, closes every category with
an empty report, one matrix entry each. After a failed upload, the steps that keep the report and the snapshot still run, and
so does `summarize`, which gives an experiment whose files are missing or unreadable a row of its own, and keeps the evidence
even when it cannot write the table (#376). `cleanup` runs after a failed job too (`!cancelled()` is a status check, so no implicit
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
instance is. Since #376 the alerts of an upload are read from **that upload's own analysis**: its SARIF
(`GET /repos/{owner}/{repo}/code-scanning/analyses/{id}`, `Accept: application/sarif+json`) names the alert of each result
(`github/alertNumber`). The alert and instance lists belong to the ref and name no upload, so an instance there can be an
earlier upload's at the same commit (every upload of a run is at one commit, so the instance's `commit_sha` cannot tell them
apart); they stay in the snapshots as context (what is open on the ref, what was fixed, which commit an instance was seen on). The workflow does the reading in `scripts/observe_sarif_alerts.py`, which is tested on the shape of the API's answers.

**Only the snapshot taken before the run reads the instances.** Reading them costs one request per open alert, and the
ref gathers alerts as the run goes on. Run 51367090830 (2026-12-23) read them after every upload: the 25 snapshots it
took had made 4,579 instance requests (276 to 411 each once the first uploads were in) when, half an hour in, the rate
limit of its `GITHUB_TOKEN` refused every call ("API rate limit exceeded for installation"), with the second uploads,
each after more alerts than the last, still to come for the probes. The adopt jobs, every probe's second upload and
every `cleanup` job failed, and the run left 549 alerts open on its branch. Its second upload of `fp` came before the
limit and is complete; "Result" reads it. The snapshot after an upload no longer reads them (`--with-instances` is given
to `preflight`'s alone, which `check-clean` reads): it keeps each open alert's most recent instance, which the alert
list returns at no cost, and the table, which reads a complete upload from its own analysis and the ref's open alerts by
number only, reads the same cells. It costs four calls whatever the ref holds (the open and the fixed alerts, the
analyses and the upload's SARIF, plus a request per hundred alerts for the lists). A reading that needs the instances of
a snapshot taken without them fails instead of finding none.

**An added finding is on a new alert only if code scanning created that alert with the second upload** (#402). An
alert and its number belong to the repository (`GET /repos/{owner}/{repo}/code-scanning/alerts/{alert_number}` takes no
ref), while every list a snapshot reads is filtered by the ref, and the list without a ref returns the default branch's
alerts only (on 2026-12-25 it listed 290 of the repository's 876; numbers 292 to 876 belong to another branch, and #3 is a
CodeQL alert of a pull request: the tools share one numbering). A number on none of the first snapshot's lists is
therefore not new by that alone: another job may have opened and fixed it since the first snapshot, or it may be an alert
of another ref that the second upload took over. No list says what is the repository's highest number, so none is
recorded. Instead the second snapshot keeps each open alert's `created_at`, which the alert list returns at no cost, and
the table compares it with the `created_at` of the second upload's own analysis. Code scanning dates an alert with the
analysis that first reported it (all 585 alerts the run of 2026-12-23 opened carry the `created_at` of one of its
analyses, to the second), so an alert created before that analysis existed before the upload, whatever its number, ref or
state. The one premise left: no other analysis of the repository is created in the same second as the second upload and
reports the same finding (the jobs of a run upload one at a time, and the workflow's concurrency group keeps runs apart).
A snapshot that keeps no `created_at` (taken before #402) reads such a number as *unconfirmed*, never as new.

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
| one SHACL001 result of an identity, then a second of that identity whose message ranks first (`handoff-*.ttl` with `handoff-shapes.ttl`), without and with the flag | `ontolint-observe-handoff-plain`, `ontolint-observe-handoff-fp` | whether an alert that keeps its number still names the same finding when a sibling of its identity takes over its `primaryLocationLineHash` (#368) |
| the same two files in the other order: the sibling that ranked first goes | `ontolint-observe-handback-plain`, `ontolint-observe-handback-fp` | the same question when the remaining finding takes back the value the sibling had |
| the kitchen sink without the flag, then with it, to one category | `ontolint-observe-adopt` | what adopting the flag costs a category that already holds alerts: the reports guide says that it may re-open them, and gives the reading of 2026-12-26 |

The table reads, per experiment:

* what each **upload** came to, one state each (#376): *complete*, *truncated* (code scanning kept fewer results than the
  report holds, or warned), *mismatch* (it kept more: another file in that upload), *no analysis found*, *rejected* (the upload step failed, or the analysis has an `error`), *not
  uploaded* (the step did not run), *lookup failed* (the upload step succeeded, the calls that read what code scanning made of
  it did not: the snapshot step writes the upload and the error before any call, fails, and the error is listed under the
  table), *unreadable* (its report or snapshot was kept but cut short, or is not a SARIF report with `runs[].results[]` or a
  snapshot: listed under "Unreadable evidence", and the rows after it are still read), *unbound* or *missing* (no snapshot of that upload, or no report, was kept; a failed
  step is *rejected* even without its report). An experiment that uploads twice always shows both stages, the second one
  *missing* when its job did not run. A *complete* analysis whose alerts were not read is *unbound* too. An upload is read from
  its own analysis, the one whose `sarif_id` is the id the upload step returned, never from the latest analysis of its
  category, which can be an earlier run's or a cleanup upload's. Only a *complete* upload is counted in the alert columns;
  the others read *not read*;
* the results of each upload, and how many have no region (ONT002, LEX007 and SEC007 in the fixture: 3);
* how many results code scanning **kept** of each upload (the `results_count` of that upload's analysis), and its errors
  and warnings;
* the alerts in the category after each upload (the alert numbers of that upload's analysis), and how many of them **kept** their number, are **new** or are **no longer open**;
* of the kept numbers, how many hold **another finding** after the second upload (the rule or the message of the result the
  upload's analysis names under that number changed), each listed with its message before and after. A kept number is not evidence that its finding kept it;
  two findings of one rule with one message cannot be told apart this way;
* the alerts open on the ref after each upload, a running total: each experiment's figure includes the ones before it, so read
  the difference;
* for an experiment that uploads twice, whether the alert behind each finding did what the two reports say it should
  (**as expected**, #377). The findings of both reports are compared by rule and message with the results each upload's
  analysis names under each alert number, and each gets one outcome, listed under "The alert behind each expected finding"
  (all of them when there are five or fewer, otherwise the misses):
  * a finding in both reports (*retained*) is *kept* when its number is (as expected); *replaced* when it is on another
    number and its first one is no longer in the category; *reassigned* when its first number now holds another finding;
  * a finding only in the first report (*removed*) must be *no longer open* anywhere on the ref; *left the category* (still
    open elsewhere) is a miss;
  * a finding only in the second report (*added*) must be on a *new* number: one that was neither open nor fixed on the
    ref after the first upload, and whose alert was not created before the second upload's analysis. A number *held* in
    the category, *open elsewhere* on the ref, *reopened* (fixed on the ref after the first upload), or *existing* (on none
    of those lists, but its alert was created before the second upload: fixed on the ref since the first upload, or an
    alert of another ref) carries an existing alert's history into the added finding, and is a miss. When the alert's or
    the analysis's `created_at` was not kept, one on none of the lists is *unconfirmed*: the row then reads *unconfirmed
    (k of n)* unless another check missed;
  * an alert of the category that holds a finding neither report has is a miss.

  A retained finding on another number is also named *new*, *reopened* or *existing*, so a handback that replaces the incumbent says
  which. When the findings cannot be matched to the alerts one to one (a report holds one rule and message twice, an alert
  holds two results, or two alerts hold one finding), the row reads *ambiguous*, each reason is listed, and neither *Other
  finding* nor *As expected* is read; *Kept*, *New* and *No longer open* still count the analyses' alert numbers. The inputs
  and what each is expected to retain, remove and add are pinned by
  `test_what_each_two_stage_input_is_expected_to_retain_remove_and_add`, and counted by rule in
  `tests/fixtures/sarif_observation/expected.json`, which `test_the_pinned_findings_are_those_this_checkout_reports` checks
  against this checkout's ontolint;
* whether the two hosted reports of each two-stage experiment retain, remove and add as many findings of each rule as
  `expected.json` pins for it (#402). The table reads what each finding is expected to do from the two reports the run uploaded, and the run lints
  with the release `pyproject.toml` names, not with the checkout: a release whose report lacks the sibling of `handoff`
  reads *yes* on what it uploaded and says nothing about the handoff. A row whose hosted reports differ from the pin gets
  *rule counts drifted* in its *As expected* cell, and each difference (`added: SHACL001 0 hosted, 1 pinned`) is listed
  under "The hosted reports' rule counts against the pinned ones"; *inputs not pinned* and *inputs not compared* (a
  report holds one rule and one message twice, or the pin file is unreadable) say why no comparison was made. Only counts
  are compared: equal counts do not prove equal findings, since a release may change a message or a location. That is
  enough for what the pin guards, which findings move between retained, removed and added; the *As expected* check itself
  reads rule and message from the hosted reports, so a changed message cannot make it read *yes* on findings the reports
  do not hold.

## Read it

"As expected = yes" below means the cell reads `yes` and nothing else: `yes, rule counts drifted` is a run of other inputs
than the ones each row describes (#402), and *unconfirmed* is not yet a yes. The line above the table says how many
two-stage rows read `yes` alone, and names the others: a run that settled nothing does not read like one that found nothing
wrong.

| Observation | Meaning | Decision |
| --- | --- | --- |
| the re-serialized upload keeps the alert numbers, with the same finding behind each (another finding = 0), and fixes none; the pair stays two alerts | GitHub honours the keys for the re-serialization | necessary, not sufficient: the default changes only when every condition of "Promotion to the default" below holds |
| the re-serialized upload fixes and reopens alerts | the keys ontolint writes were not enough to keep those alerts, `primaryLocationLineHash` included (every `-fp` upload writes it since #289). This does not show that code scanning ignored a key, nor what it matched on (36 of 138 read this way with that value unchanged, "Result") | the flag stays opt-in (#191); record the run here. Run 46123087281 read this row before the key existed, which is why it was written |
| the pair becomes one alert | identical fingerprints collapse | keep `ontolintFingerprint/v1` out of the shared case or add the occurrence index; observe again |
| results without a region have no alerts | expected: code scanning needs a location | document it; no change |
| `adopt`: as expected = yes (every finding *kept*, so another finding = 0 and new = 0) | adopting the flag in a category that holds alerts costs nothing | the README's "may re-open" warning was too cautious for this case; say what was observed, in the README and the upgrade note |
| `adopt`: findings *replaced* (on new numbers, their first ones no longer open) | adopting the flag re-opens the alerts | turn the README's "may re-open" into what was observed (how many, once), in the README and the upgrade note |
| `adopt`: findings *reassigned* (another finding > 0) | adopting the flag keeps the numbers but moves findings between them: an alert's history and triage then belong to another finding | not free, and worse than a re-opening: say how many in the README and the upgrade note, and read the rules involved before any default |
| `line-plain` has fewer alerts than results, `line-fp` as many as results | without the flag GitHub merges results of one rule on one line, and the flag keeps them apart | the case for the flag, with the observation to cite |
| `sibling-*` or `move-*`: kept = the first upload's alerts, another finding = 0, as expected = yes for `-fp` (new = 0 for `move-fp`; for `sibling-fp`, new = the three findings of the added class), and not for `-plain` | the flag survives what moves lines and what comes to a line | the case for the flag |
| `handoff-fp` or `handback-fp`: kept > 0 and another finding > 0 | code scanning keeps an alert by the value, and the value was handed to the sibling of its identity (the rank orders by a hash of the message; pinned by `test_the_handoff_inputs_hand_the_incumbent_s_value_to_a_sibling_that_ranks_first`), so an alert that kept its number now names another finding | the cost #368 accepted for the opt-in, now observed: record how many alerts, and state it in the README and in the upgrade note of any default change. The `sibling-*` inputs share no identity and cannot show this, which is why these exist. Not a reason by itself to change the rank (see "The rank and a sibling") |
| `handoff-fp` or `handback-fp`: as expected = yes | the incumbent kept its number and its finding although its value moved: the sibling that came is on a *new* number (handoff), or the one that went is *no longer open* (handback) | the handoff cost nothing in this run; record it for condition 4 |
| `handoff-fp` or `handback-fp`: the incumbent *replaced* | code scanning did not keep the incumbent's alert by a value that moved: its first number was fixed and it is on another, *new* or *reopened* | the handoff costs a re-opened alert, not a wrong one; record how many for condition 4 and document it |
| `handoff-fp`: the added sibling *held*, *open elsewhere* or *reopened* | the sibling took an existing alert's number and history | a reassignment by another route: count it with the kept numbers that name another finding |
| `move-fp`: new > 0, or `sibling-fp` or `move-fp`: a retained finding *replaced* | the keys ontolint writes, `primaryLocationLineHash` included, did not keep that alert | not a default: the flag stays opt-in (#191); read the instances of the new alerts and record what code scanning matched them by |

## What `--sarif-fingerprints` writes since issue #289

**Status: experimental.** Code scanning was observed to use the caller-provided `primaryLocationLineHash`, and that did
not keep every alert (2026-12-23 and 2026-12-26, "Result"). The flag stays opt-in: any change of the default waits for a
run that meets every condition of "Promotion to the default".

The second row of "Read it" was the reading of run 46123087281, so the flag now also writes `primaryLocationLineHash`. The
decisions, and why:

| Decision | Choice | Why |
| --- | --- | --- |
| The value | `<first 16 hex digits of the version 2 identity>:<n>`, `n` the 1-based rank among the findings of the file that share the identity | the shape code scanning writes its own (`<hash>:<occurrence>`); the identity holds no message and no line, so a moved line or a re-serialized file keeps the value (in the one re-serialization observed, GitHub kept the alerts of the moved results whose columns did not change, and not of those whose columns did, "Result"); the rank keeps results that share an identity apart |
| The order of the rank | the path-free version 1 fingerprint (the message), then report order | never the line or the place in the report, which a re-serialization changes; findings equal in every compared field cannot be told apart; the rank is by design unstable when a sibling that shares the identity is inserted or removed, or its message changes (the alerts after it in message order shift by one): that is the price of keeping results of one identity apart without the line. **Kept for the opt-in (#368, 2026-12-07)**, see "The rank and a sibling" below |
| The switch | the existing `--sarif-fingerprints` and the Action's `sarif-fingerprints` | a second switch would leave the first one doing nothing useful; a user who already enabled the flag may see one more re-opening of their alerts, which the flag has always warned of (that upgrade itself was not observed) |
| `ontolintIdentity/v2` and `ontolintFingerprint/v1` | both stay | code scanning ignores them (observed), but removing a documented key is a break, and the full identity is useful to a consumer of the report; revisit after the second observation |
| A result without a region | it gets the key too; it can be an alert with or without the flag | observed on the three results of the kitchen sink from a ref with no alerts (2026-12-23): alerts at line 1, with and without the flag; they describe the ontology as a whole; the reports guide says so, and the release's upgrade note has to |
| The width | 16 hex digits (64 bits) of the identity | the width code scanning writes its own with; with n distinct identities in one file the chance of any two sharing a prefix is about n^2 / 2^65 (n = 10,000: 3e-12), and the rank counts per prefix so such a pair still gets two values; a collision across files is harmless, as the value is the same for the same finding in two files anyway, and code scanning was observed to keep such a pair as two alerts (`pair`, 15 alerts for 15 results) |
| The default | unchanged: off | 36 of 138 alerts did not stay with this key across a re-serialization; the default changes only when every condition of "Promotion to the default" holds (#191) |

The default SARIF report, and the goldens `sarif_default`, `sarif_shapes` and `multi_file_sarif`, did not change; the two goldens
`sarif_fingerprints` and `multi_file_sarif_fingerprints` pin the bytes of the flag.

### The rank and a sibling

Decided on #368 (2026-12-07), for the opt-in only: the rank stays ordered by the version 1 fingerprint, and the
flag stays opt-in with that cost written down. Within one identity (one rule, one focus, one subject), a sibling whose
message ranks first takes `:1` from the finding that had it alone
(`test_a_sibling_that_ranks_first_takes_over_the_hash_the_other_result_had_alone`). If code scanning keeps the alert
number with the value, as it did in the uploads below, that alert then names the other finding.

The hosted reading of `handoff-*` and `handback-*` is in (2026-12-26, "Result"): in `handoff-fp` and in `handback-fp`,
one SHACL001 alert kept its number and now names the other finding of the same identity, which is what those inputs
force. It is no reason to revisit the choice of rank: the source of the shared identity is the known one, and the
reading cannot show the other case that would be a reason (a handoff between different identities, below). The decision
for a default is still not taken: condition 4 of "Promotion to the default" leaves it to the maintainer.

Why the rank is kept:

* **It only reaches findings that share an identity's sixteen-digit prefix.** A finding whose prefix is its own always
  ranks 1, whatever comes or goes beside it (`test_a_sibling_that_comes_leaves_the_hash_of_an_unrelated_result_alone`).
  A shared prefix is nearly always a shared identity; two distinct full identities that collide on the prefix share a
  bucket too, and their ranks can then shift each other (the odds are in "The width" above). A shared identity means a
  rule's subject is incomplete; the only real source found so far is SHACL001 on a SPARQL constraint without `?value`
  (#375). A fuller subject there would give each finding an identity of its own, and no value to hand over, but #375
  was decided (maintainer, 2026-12-24) to accept and document the limit instead, so the case stays real and the rank
  question is not moot.
* **Each alternative is worse.** Ordering by the line comes back to what the key exists to avoid: a moved line or a
  re-serialized file reshuffles the values. Giving every finding of one identity the same value (`:1`, no rank) hands code
  scanning one location fingerprint for two results, which it may show as one alert: the defect the rank exists to remove.
  Ordering by report order depends on the rule's iteration order, which nothing fixes.
* **The cost is visible in the fixtures.** The observation records the rule and message of the finding behind each kept
  alert number (*Other finding*) and lists each kept number whose rule or message changed, so the hosted run of
  `handoff-*` and `handback-*` counts the handoff those fixtures force instead of assuming it. It sees only a change of
  rule or message: two findings with the same rule and message that trade a number look unchanged, and it holds no
  identity, so it cannot tell a handoff within one identity from one between two identities that collide on the prefix.

What would reopen it: a rule that is found to produce shared identities on ordinary ontologies, or a handoff between
findings whose full identities differ. The observation cannot show the second: that needs, for each alert instance before
and after, the `ontolintIdentity/v2` of the result it came from, joined by location and message to the report of the same
upload (the instances API returns location, message and commit, not the result's fingerprints), and enough instances of
real ontologies to see a collision at all. Either changes condition 4 of "Promotion to the default" from a note into a
fix. Accepting the same cost for every user of a default is a separate decision, still to be taken.

**Observed** with 0.20.0 (runs 51972897532 and 51991807160, "Result"): `move-fp` and `sibling-fp` kept their alerts with
the same finding behind each while the `-plain` experiments replaced some, and `handoff-fp` and `handback-fp` each
reassigned one. The re-serialized `fp` did not keep every alert: 36 of 138 were replaced. A further run installs the
release `pyproject.toml` names (see "Observe").

## Promotion to the default

No single row of "Read it" decides the default. `--sarif-fingerprints` becomes the default (in a minor release, with an
upgrade note that says what adoption was observed to cost, the Action input defaulting to `true`, an escape hatch
(`--no-sarif-fingerprints`, `sarif-fingerprints: "false"`) that restores today's bytes, and the goldens `sarif_default`,
`sarif_shapes` and `multi_file_sarif` changed in the same commit) only when one clean run shows **all** of:

1. every upload accepted whole: for each experiment and upload, the state is *complete* (the results kept by code scanning
   equal the results of the report, and its analysis has no error and no warning);
2. `fp` (re-serialized), `move-fp` and `sibling-fp`: kept = the first upload's alerts, another finding = 0, and as
   expected = yes (`fp` uploads the kitchen sink twice with every line moved; new = 0 for `fp` and `move-fp`, and the
   three findings of the added class on new numbers for `sibling-fp`). A row that reads *ambiguous*, *not read*,
   *missing* or *unconfirmed*, or is marked *rule counts drifted*, *inputs not pinned* or *inputs not compared*, fails the
   condition: it is evidence of nothing, or of other inputs than the ones this page reads;
3. `pair`: as many alerts in the category as results (the run of 2026-11-28 had 15 results in two files, so 15 alerts),
   which keeps the identical findings of the two files apart; `line-fp`: as many alerts as results;
4. `handoff-fp` and `handback-fp`: read, with the number of alerts that kept a number and now name another finding, or
   were re-opened, and which rules produced them; the maintainer then decides, on that reading, whether a default may carry
   the cost (#368 accepted it for the opt-in only), and the upgrade note states it;
5. `adopt`: observed with as expected = yes and another finding = 0, or, when it reads otherwise, the README and the
   upgrade note say what adoption cost;
6. the results without a region: whether each became an alert, and where, observed on the clean branch and documented.

A run that fails any of them leaves the flag opt-in; the choice itself is the maintainer's (#191).

## Result

The first observation was [run 46123087281](https://github.com/arnaudgelas/ontolint/actions/runs/46123087281),
dispatched on 2026-11-28 from the branch `observe-sarif-fingerprints` at commit `26ddd42`, every job green.
The kitchen sink gave 138 results, 3 of them without a region (ONT002, LEX007, SEC007). The job summary, and the reports
and alert lists kept as the run's artifact, say (a category is that of an alert's most recent instance):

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
  location (line 1) did not move. This was the second row of the table in "Read it", whose decision then was to write
  `primaryLocationLineHash` instead, observe again, and only then consider a default (done in #289; the row now reads a
  run that writes the key). The flag stays **opt-in**. The report carries no `primaryLocationLineHash`;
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

The outcome is recorded on issue #149 with the run's URL. The runs that wrote `primaryLocationLineHash` are below; the
answer to "should it be the default?" is still no.

### The first run that wrote the key (2026-12-23)

[Run 51367090830](https://github.com/arnaudgelas/ontolint/actions/runs/51367090830) installed `ontolint==0.19.0` on the
branch `observe-sarif-fingerprints-2`, whose ref had no alert, open or fixed, when it started. Its token ran out of
requests half way ("Observe"), so most rows are *not read*. The `fp` row was complete before that:

* first upload: 138 results, 138 alerts (numbers 430 to 567, all new);
* re-serialized upload: 138 results, **102 kept, 36 on new numbers (568 to 603), 36 no longer open**, no number naming
  another finding. The `primaryLocationLineHash` of every result was the same in both reports;
* the 36 are exactly the results whose `startColumn` or `endColumn` changed. The 99 other results with a region kept
  their columns (their lines moved), and they and the 3 without a region kept their alerts. This is a correlation in one
  input, not a known rule of code scanning: a run that changes columns alone would test it;
* its `plain` upload, without the flag, made 138 alerts (numbers 292 to 429) for 138 results, the three without a region
  included.
* the 36, by rule: LEX002 21, LEX010 6, GOV008 2, and one each of CLS007, GOV003, LEX009, LEX017, OWL001, OWL006 and
  OWL023.

Its evidence artifact `sarif-fingerprints-observation` (id 17681475345, digest
`sha256:76bd749caade1f59659178b8355934d3f1708b3b2e9f0329d6a10786ec679361`) is kept with the others, see
[The evidence kept](#the-evidence-kept). Only the `fp` row of this run is read here.

### The first runs of the repaired workflow (#401, 2026-12-26)

Two runs of the workflow as #388, #389 and #390 left it, on main `14dc203`. Each ran from a new throwaway branch,
deleted afterwards. Both runs installed `ontolint==0.20.0` (the release that `pyproject.toml` names) and uploaded with
`github/codeql-action/upload-sarif` at `33d7b85da1a04171e211befe2c739303b9a4c066` (v4.39.3), both read from the job
logs. What follows is what GitHub code scanning did with those uploads on 2026-12-26. It says nothing about other SARIF
consumers, and code scanning may change its matching later.

* [run 51972897532](https://github.com/arnaudgelas/ontolint/actions/runs/51972897532), branch
  `observe-sarif-fingerprints-401a` at `14dc203`: every job green. All 24 uploads read *complete*: each analysis kept
  as many results as its report held, with no error and no warning. Every result of every upload's analysis carried
  `github/alertNumber`: 923 results across the 24 snapshots, 923 with a number. So each upload's alerts were read from
  that upload's own analysis. The
  evidence artifact `sarif-fingerprints-observation` holds `evidence/<name>-first|second.sarif`,
  `evidence/snapshots/<name>-<stage>.json`, `evidence/before.json`, `evidence/after.json` and `summary.md`. The
  `before` and `after` snapshots sit beside `snapshots/`, not in it. The cleanup left no open alert on the branch.
* [run 51991807160](https://github.com/arnaudgelas/ontolint/actions/runs/51991807160), branch
  `observe-sarif-fingerprints-401b`: one throwaway commit (`d47a14d`, never merged) set `level` to `"fatal"` on one
  result of the `pair` report. `upload-sarif` refused it ("instance.runs[0].results[0].level is not one of enum values").
  The `pair` row reads *rejected* (its snapshot holds `"sarif_id": ""` and `"outcome": "failure"`, and the alert cells
  read *not read*). Every job after `pair` ran, `summarize` wrote the table, the evidence artifact was kept, and the
  cleanup closed every category. The other 23 snapshots hold 908 results, all 908 with `github/alertNumber` (923
  less the 15 of `pair`). Only the refusal by `upload-sarif` before the upload was tried. An analysis that code
  scanning accepts and then marks with an `error` was not.

The evidence artifact of each run is kept, see [The evidence kept](#the-evidence-kept).

The table of run 51972897532 alone:

| Experiment | Kept | Other finding | New | No longer open | As expected |
| --- | --- | --- | --- | --- | --- |
| `fp` (re-serialized) | 102 of 138 | 0 | 36 | 36 | no (36 of 138) |
| `pair` | 15 alerts for 15 results | | | | |
| `line-plain` / `line-fp` | 14 / 14 alerts for 14 results | | | | |
| `sibling-plain` | 0 of 11 | 0 | 14 | 11 | no (11 of 14) |
| `sibling-fp` | 11 of 11 | 0 | 3 | 0 | yes |
| `move-plain` | 9 of 14 | 0 | 5 | 5 | no (5 of 14) |
| `move-fp` | 14 of 14 | 0 | 0 | 0 | yes |
| `handoff-plain` | 2 of 10 | 0 | 9 | 8 | no (8 of 11) |
| `handoff-fp` | 10 of 10 | 1 | 1 | 0 | no (2 of 11) |
| `handback-plain` | 2 of 11 | 0 | 8 | 9 | no (8 of 11) |
| `handback-fp` | 10 of 11 | 1 | 0 | 1 | no (2 of 11) |
| `adopt` | 0 of 138 | 0 | 138 | 138 | no (138 of 138) |

Run 51991807160 read the same *Kept*, *Other finding*, *New* and *No longer open* on every row, including the kept
numbers #716 and #737 below. Its job summary differs only on:

* `pair`: *rejected*, alerts *not read* (on purpose);
* `sibling-plain`: as expected *no (14 of 14)*, against *no (11 of 14)*;
* `sibling-fp`: as expected *no (3 of 14)*, against *yes*;
* `handoff-plain`: as expected *no (9 of 11)*, against *no (8 of 11)*.

The added findings explain the last three: in run 51991807160 they went to alerts that run 51972897532 had created,
not to new ones (see the last point below).

What they show:

* **`upload-sarif` warns about the differing value and keeps it.** In run 51972897532, the job that uploaded `fp`
  logged 135 times "Calculated fingerprint of … but found existing inconsistent fingerprint value …" on its first
  upload with the flag (138 results, 3 without a region), then uploaded the file; processing completed.
* **Code scanning was observed to use the `primaryLocationLineHash` ontolint writes**, on these inputs, where no
  retained result changed its column. `move-fp` kept all 14 numbers with the same finding behind each, in both runs.
  `move-plain`, where code scanning computes the value itself, kept the 9 findings whose line moved and replaced the 5
  on line 5, which did not move. With the flag, `sibling-fp` kept the 11 findings that were already there. Without it,
  `sibling-plain` replaced every one.
* **The handoff of #368 happens, one alert per experiment.** In `handoff-fp`, alert #716 kept its
  number and now names the sibling that ranks first (SHACL001 "TODO b"). The finding it named before ("TODO m") went
  to a new alert, #908. In `handback-fp`, the remaining finding ("TODO m") took #737, the number of the sibling that
  went, and its own #738 was closed. In both, the message and location of "TODO m" were the same in the two reports;
  only its `partialFingerprints` differed. The incumbent's alert is not re-opened: its number, and so its history and
  triage, go to the other finding. This is the *reassigned* row of "Read it". The inputs show it for SHACL001 on a
  SPARQL constraint without `?value` (#375). The rank works the same way for any shared identity, but no other source
  has been found or observed. Run 51991807160 read the same on the same alert numbers, which
  code scanning had given it again (#716, #737 and #738 date from run 51367090830, #908 from run 51972897532), so it
  repeats that reading rather than confirm it independently.
* **Adopting the flag re-opened every alert of the category once.** All 138 findings of `adopt` moved to new numbers, and their first
  numbers were closed. This is one category in one repository, and none of its alerts had been dismissed.
* **Two files with one identity stayed two alerts, and three results of one rule on one line stayed three alerts**,
  with and without the flag.
* **The re-serialization of the kitchen sink lost 36 of 138 alerts.** `fp` read as in run 51367090830: the same 36
  findings, which are the ones whose column changed, moved to numbers 568 to 603 although their value did not change.
  Those are the numbers run 51367090830 had created for them (see the next point), and the results in the two
  reports are the same as that run's, so the runs of 2026-12-26 repeat its reading rather than confirm it independently.
* **These runs did not start from a repository without alerts.** Alert numbers are matched across refs. The
  uploads of run 51972897532 took over numbers 292 to 876, the 585 alerts run 51367090830 opened, 549 of which it left
  open on `observe-sarif-fingerprints-2`. Run 51991807160 also took over the numbers of run 51972897532's alerts, which
  its cleanup had closed on its own branch. That is why its `sibling-fp` reads *no*: the 3 added findings went to
  existing alerts #891 to #893, not new ones. A new branch is therefore not a clean baseline. `preflight` reads only its
  own ref, so it cannot see this (#534). It does not explain the 36, which run 51367090830 lost on a ref with no alerts.

For "Promotion to the default", these runs settle conditions 1 (every upload *complete*, run 51972897532), 3
(`pair` and `line-fp`) and 5 (`adopt`: every alert re-opened once). Condition 4 is read: one SHACL001 alert reassigned in
each of `handoff-fp` and `handback-fp`, in both runs. **Condition 2 reads *no*** (`fp`: 36 of 138). For condition 6, the
three results without a region (ONT002, LEX007, SEC007) were on an alert after every kitchen-sink upload, with and
without the flag, as in run 51367090830; the alert list shows each at line 1. Neither run of 2026-12-26
started from a repository without alerts, and a new branch alone does not give one (#534). The flag stays opt-in.

### The evidence kept

GitHub deletes the artifact of a run after 30 days. The archives of the three runs this page cites are therefore assets of
the release [`evidence-sarif-fingerprints`](https://github.com/arnaudgelas/ontolint/releases/tag/evidence-sarif-fingerprints),
byte for byte what GitHub kept: the SHA-256 is the digest it gave the artifact. That release is no version of ontolint; its
tag does not start with `v`, so it publishes nothing.

| Run | Artifact id | Archive and its SHA-256 |
| --- | --- | --- |
| 51367090830 | 17681475345 | [`sarif-observation-51367090830.zip`](https://github.com/arnaudgelas/ontolint/releases/download/evidence-sarif-fingerprints/sarif-observation-51367090830.zip) `76bd749caade1f59659178b8355934d3f1708b3b2e9f0329d6a10786ec679361` |
| 51972897532 | 17922241441 | [`sarif-observation-51972897532.zip`](https://github.com/arnaudgelas/ontolint/releases/download/evidence-sarif-fingerprints/sarif-observation-51972897532.zip) `2c1d44b3688bb6af9a06b34112fb58f4cec9574be3524f01bc55134fcdb98065` |
| 51991807160 | 17929920382 | [`sarif-observation-51991807160.zip`](https://github.com/arnaudgelas/ontolint/releases/download/evidence-sarif-fingerprints/sarif-observation-51991807160.zip) `de7f28a96da01ee739afe6fd4fab06d354aa1b56fd1169b252b6d6025ba6bb09` |

Run 46123087281 was not kept in time: its counts are on this page and can no longer be computed again. To compute the
table of a kept run again, unpack its archive and run the command of the workflow's step "Summarize what GitHub did". On
2027-01-02 that gave the kept `summary.md` of both runs of 2026-12-26, byte for byte. Run 51367090830 was summarized by
an older version of the script, so its table reads differently; its `fp` row is the one above, 102 kept and 36 on new numbers.
