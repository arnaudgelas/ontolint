# Reports and automation

Choose a report for your audience. Use text and Markdown for review, JSON for automation, and SARIF for code scanning. The [compatibility policy](report-compatibility.md) defines the versioned contract.

## Machine-readable interfaces

Each interface is described in the section linked in the last column. The JSON report carries `schema_version` (currently `1`) and is described by a JSON Schema (draft 2020-12) shipped in the
wheel, `ontolint/schemas/lint-report.v1.schema.json` (`importlib.resources.files("ontolint") / "schemas"`). ontolint is still Alpha:
what may change in a report without a version bump, and what is breaking, is the
[report compatibility policy](report-compatibility.md); pin the version you parse against. The rule listing, the rule detail, the
quality snapshot and the baseline file have schemas beside it (`rule-listing.v1`, `rule-detail.v1`, `quality-snapshot.v1`,
`baseline.v2`); the last two describe what ontolint writes, and the readers check more than a schema can (`--compare-quality` validates a snapshot fully).

A lint report also names the rule catalogue it ran with and counts every rule: `catalogue` (`ontolint_version`, `rule_count`, and `sha256`, the hash of the
packaged `rule_catalogue.csv` rows, sorted, each as a JSON array of its seven columns) and `rule_counts` (per rule, sorted by id: `status`, `findings`,
`baselined`; `status` is `executed`, `skipped`, `unsupported`, `failed` or `not_selected`, the worst over the files). SARIF carries the same under the run's
`properties` as `ontolintCatalogue` and `ontolintRuleCounts`. `catalogue.rule_count` counts every catalogue row, implemented and proposed, while `rule_counts` has one entry per implemented rule, so the two lengths differ. `executed` records that a rule ran. Check `findings` and `baselined` for its results. `not_selected` records that the rule did not run.

| You want | Run or read | Where it is described |
| --- | --- | --- |
| Every rule, with its id, status, severity, family, scope and backend | `ontolint --list-rules --format json` | [Discovering rules](cli.md#discovering-rules) |
| One rule's title, severity, fix and requirements | `ontolint --explain RULE_ID` | [Discovering rules](cli.md#discovering-rules) |
| The findings of a run | `ontolint FILE --format json` (keys `schema_version`, `summary`, `findings`, `execution_summary`, `rules`, `files`) | [Run the linter](cli.md#run-the-linter) |
| Findings for GitHub code scanning | `ontolint FILE --format sarif` (SARIF 2.1.0) | [Run the linter](cli.md#run-the-linter), [GitHub Action](github-action.md#github-action) |
| Which rules ran, were skipped or failed | `files[].executions` in the JSON report, and `--format text` | [Rule execution status](#rule-execution-status) |
| The measurements behind the METRIC rules, as numerators and denominators | `ontolint FILE --format json --measurements` (`files[].measurements`) | [Measurements](#measurements) |
| How long the run took, in integer milliseconds | `--timing` (JSON `timing`, SARIF `invocation.properties.ontolintTiming`, a text footer) | [Timing](#timing) |
| One run's measurements with their term sets, a committed quality baseline, a trend between two snapshots | `--write-quality-snapshot FILE`, `--quality-baseline FILE`, `--compare-quality OLD NEW` | [Quality snapshots and trends](#quality-snapshots-and-trends) |
| The measurements as W3C DQV Turtle | `--write-dqv FILE` | [Measurements as DQV](#measurements-as-dqv) |
| A pass or fail for CI | the lint exit code | [Exit codes](cli.md#exit-codes) |
| Why a run exited `2` | when a report is available, the `exit` object of the JSON report (`code`, `reasons[]` with `kind` and `message`), SARIF `invocation.properties.ontolintExit`, an `Exit status 2:` block in the text; absent when the run exits `0` or `1` | [Why a run exits 2](https://github.com/arnaudgelas/ontolint/blob/main/docs/report-compatibility.md#why-a-run-exits-2) |
| Accepted findings that stay quiet | `--write-baseline FILE`, then `--baseline FILE` | [Policy and baselines](policy-and-baselines.md#policy-and-baselines) |
| ontolint inside a Python program | `from ontolint import Linter` | [Run the linter](cli.md#run-the-linter) |
| The rule documentation and its source | [`docs/rules.md`](https://github.com/arnaudgelas/ontolint/blob/main/docs/rules.md) (generated: the index, and one page per family under `docs/rules/`), `src/ontolint/data/rule_catalogue.csv` | [Rule reference](development.md#rule-reference) |

A finding has a rule id, severity (`error`, `warning`, `info`), focus (the term it is about),
message, suggestion and confidence. A finding is a review prompt, not a proof of inconsistency
(see [Interpretation principles](validation.md#interpretation-principles)). The project map for crawlers and
agents is [`llms.txt`](https://github.com/arnaudgelas/ontolint/blob/main/llms.txt).

## Multiple reports from one run

`--also-write FORMAT=FILE` (repeatable) writes the report in another format to a file,
from the run that prints or writes the primary one: the same findings after the baseline, the same exit status, the same text a
run of its own would write with `--output` (always UTF-8). One run then gives a Markdown summary and a SARIF report:

```bash
ontolint ontology.ttl --format sarif --output ontolint.sarif --also-write markdown=summary.md
```

`FORMAT` is one of the four above; the files must differ from `--output` and from each other (the same file under two
spellings is the same file). A file that cannot be written is `TOOL001: --also-write FORMAT output failed: ...` and exit `2`,
printed after the primary report, and the other files are still written. A report records the verdict of the lint (its `exitCode` in SARIF), never a failure to write a file: if writing fails, the process exits `2` while a report already written can still say `0` or `1`. Read the process exit status to know that every file arrived: a file that exists may be left from an earlier run, so give each run an empty output directory if you must read the files alone. `--sarif-fingerprints` applies to a SARIF file
written this way; `--also-write` is not accepted with `--compare-quality`.

## Rule execution status

JSON and SARIF always say what happened to every selected rule, so "no findings" can never be
confused with "not checked": `executed`, `skipped` (not applicable or ignored, with the
reason), `unsupported` (backend unavailable, e.g. no `pyshacl` or Docker) or `failed`
(the rule or backend raised). An `unsupported` rule also says what to fix, as `unsupported_kind`
(SARIF: `ontolintUnsupportedKind` on its notification): `environment` when the machine cannot run
it, `input` when the input is outside what it can judge (the reasoner checks of ADR 0001 will be
the first to give it; no rule does yet). Both exit `2` when the rule was requested; see
[report compatibility](report-compatibility.md#closed-and-open-enumerations). Rules that were
deselected by `--select`/profile are simply absent. Text output stays unchanged unless a rule was
ignored, unsupported or failed, in which case a `Rule execution:` block is appended.

* JSON keeps `summary` and `findings` and adds `schema_version` (currently `1`), a `path` on
  each finding, `rules` (id, family, title, effective and default severity, category, backend,
  scope, requirements, suggestion), `execution_summary` and per-file `files[].executions`. A
  finding whose message abbreviates a tool's output also carries the full output in `details`
  (`SEM001`: ROBOT's profile report, whose violations the message groups by kind). A finding
  whose backend returns a structured result carries it as an `evidence` object after `details`
  (`SHACL001`: every SHACL result property listed in "Optional SHACL validation"; text prints
  its path, value and nested causes); it is not part of the message, so version 1 fingerprints
  ignore it, and the finding's identity holds only five of its fields (see the
  [SHACL001 page](rules/shacl.md#shacl001-shacl-validation-violation)). In a dataset with
  [named graphs](inputs.md#datasets-named-graphs), a finding also lists its `graphs`. With
  `--measurements`, each file also carries its `measurements` (see "Measurements").
* SARIF 2.1.0 adds `tool.driver.rules` (name, short/full description, help,
  `defaultConfiguration.level`, category/backend/scope properties), `ruleIndex` and an
  `artifactLocation` on every result (and `properties.details`, `properties.evidence` and
  `properties.graphs` where JSON has `details`, `evidence` and `graphs`), and a run `invocation`.
  Skipped, unsupported and failed rules are `toolExecutionNotifications` (levels `note`,
  `warning`, `error`); `executionSuccessful` is `false` when any rule failed or is unsupported.
  A run with more than 25,000 results, which GitHub code scanning rejects, has one more of level
  `warning` ([details](report-compatibility.md#more-results-than-github-code-scanning-accepts-issue-381)).
* SARIF findings for Turtle, N3, TriG, N-Triples, N-Quads and RDF/XML inputs include the source line
  and column of their focus term when it can be resolved; a term of a dataset is located where it is
  first spelled, whichever graph that is in. JSON-LD findings include a region for an
  explicit `@id`, including compact IRIs defined by a local context; generated JSON-LD nodes retain
  their artifact URI but omit a region rather than reporting an unreliable location.
* A SARIF region spans the token its start points at, not the statement: `startLine`/`startColumn`
  are the first character of the focus's first spelling and `endLine`/`endColumn` the position one
  past its last (the end is exclusive, SARIF 2.1.0 section 3.30.9). The token is an IRI reference
  (`<...>` with its brackets), a prefixed name (without a `.`, `;` or `,` written straight after
  it), a blank-node label, a JSON-LD `@id` string (with its quotes), or the whole start tag of the
  RDF/XML element that names the term (`<` to `>`, over as many lines as it takes). Columns count
  Unicode code points, as `columnKind` says (a tab is one, a character outside the Basic
  Multilingual Plane is one, and a line ends at `\n` in text syntaxes and at `\n`, `\r\n` or a
  lone `\r` in RDF/XML). A region has an end only when it can be told as surely as its start; if
  not, the result keeps `startLine`/`startColumn` and has no `endLine`/`endColumn`. That is the
  case for a blank-node label that may run on past what the scan reads (an inner dot, a non-ASCII
  letter) and for an RDF/XML file in an encoding other than UTF-8 or ASCII. Findings, fingerprints
  and baselines are unaffected: only the `region` of a located result gained two keys.

## Timing

`--timing` adds the run's timing, in integer milliseconds (each duration rounded to the nearest). It is off by default, and
without it the output is unchanged. With it, the JSON report has a `timing` object (`schema_version` stays 1), the SARIF run has the
property `ontolintTiming` in `invocations[0].properties`, and the text report ends with a `Timing:` line. The Markdown summary, baselines,
fingerprints, quality snapshots and DQV files never hold it. In the [Action](github-action.md#github-action), pass it as `args`.

- `total_ms`: from the start of loading to the end of the last rule, so baseline and quality comparison and writing the report are not counted. It is at least `load_ms` plus the sum of `units_ms`, not equal to it: the rest is what runs between them.
- `load_ms`: reading the ontologies, the shapes graph and the pattern library.
- `units_ms`: the time of each unit that ran rules, failed or timed out included. A unit is a rule module (`owl`, `shacl`, ...) for the graph
  rules, and one adapter (`adapter:SHACL001`) for an adapter rule. Units do not overlap, so these values can be added.
- `rules_ms`: each rule that ran, with the time of its unit. Rules of one module run together, so they share it: do not add them up. A skipped or
  unsupported rule is absent.

The values are wall-clock times of one run and vary from run to run: do not compare them with a threshold in a gate.

The timing needs a report that holds it: `--format text`, `json` or `sarif`, or an `--also-write` file in one of them. A run whose
every report is Markdown, and `--compare-quality` (which lints nothing), accept `--timing` and do nothing with it; since 0.21.0
they say so on stderr (`TOOL002: warning: --timing does nothing ...`), with the same report and exit status, and a later release
refuses them (exit `2`), as `--measurements` without `--format json` is refused (#267). The warning is best effort: with stderr
closed or read by nobody it is dropped, and the run goes on as it would without `--timing`. Keep the timing beside a Markdown
summary with `--format markdown --also-write json=run.json --timing`: only `run.json` gets it. The Action is not affected: its
report is SARIF.

The timing is of the whole run: with several ontologies, `load_ms` and each value of `units_ms` add up every file, and there is no
time per file (`files[].timing`) and no time per rule inside a module. Neither is planned until a consumer asks for it (#267): to
find a slow file, time it in a run of its own.

## Measurements

The METRIC rules compare figures of the ontology (label coverage, orphan share, imports ...) with
thresholds, and a figure shows only as a finding once it crosses its threshold. `--measurements`
publishes the figures themselves, for every file, whatever the thresholds:

```bash
ontolint onto.ttl --format json --measurements
```

Each `files[]` entry gains `measurements`: every measurement behind `METRIC001`-`METRIC013`, plus
the hierarchy-depth histogram (with the classes on a subclass cycle, which have no depth, counted
apart), the number of disconnected parts of the asserted hierarchy and the SHACL class-target
coverage. A record has an `id`, a `definition_version`, a `kind` and a `population`; a
ratio is a `numerator` and a `denominator`, never a float, and a measurement that could not be
taken (the SHACL coverage without `--shapes`) has a `reason` instead of a value, never 0. Findings,
fingerprints and baselines are the same with and without the flag, and so is the exit code, except that a
measurement whose computation raised exits 2 (`TOOL001: measurement <id> failed for <file>`, the report still
written; also with `--write-quality-snapshot`, `--quality-baseline` and `--write-dqv`). It works with
`--format json` only (otherwise a usage error, exit 2). There is no single health score. With
module grouping, named graphs or `--follow-imports`, `measurement_partitions` gives the term
measurements per module, graph or imported file, each term placed where its findings are.
[docs/measurements.md](https://github.com/arnaudgelas/ontolint/blob/main/docs/measurements.md)
gives each measurement's population and exclusions.

## Quality snapshots and trends

A quality snapshot is a file with one run's measurements and, for each coverage measure, the sorted
IRIs of its numerator and denominator, with the policy that shaped them. It serves two uses. Committed
to the repository, it is a *quality baseline* (the accepted values; not `--baseline`, which suppresses
findings). Two of them, kept by CI as artifacts, are a *trend*; ontolint reads no git history.

```bash
ontolint onto.ttl --write-quality-snapshot quality.json
ontolint onto.ttl --format json --quality-baseline quality.json   # also: --format markdown, --also-write markdown=FILE
ontolint --compare-quality last-week.json today.json              # --format text (default), json, markdown
```

The comparison tells a regression from a change of population, which aggregates cannot: for each
coverage measure it counts the terms that got worse, the new terms that are worse (dilution), the removed
terms and the terms that got better, with the exact ratio delta. A renamed term is a removal and a new
term. A measurement whose definition version, kind, population or policy differs, or that one snapshot could
not take, is reported as not comparable, measurement by measurement, never diffed. **The two options report; a `delta` budget
gates.** Neither changes a finding or the exit code (a comparison exits `0` whatever it finds; `2` for an unusable
snapshot). To fail a run on a regression, set `quality_budgets.<measurement>.delta` in the policy (for example
`{"regressed": {"maximum": 0}}`) and pass `--quality-baseline`: a breach is a `METRIC014` finding, so `--fail-on`
and `--baseline` apply, and a change that cannot be compared with the baseline exits `2`
([docs/quality-budgets.md](https://github.com/arnaudgelas/ontolint/blob/main/docs/quality-budgets.md), "Delta budgets").
A run without these options is unchanged. [docs/quality.md](https://github.com/arnaudgelas/ontolint/blob/main/docs/quality.md)
documents the versioned snapshot format and the comparison.

## Measurements as DQV

`--write-dqv FILE` writes the run's measurements as W3C DQV Turtle (one `dqv:QualityMeasurement` per
integer value, computed on the ontology, generated by the run). It is opt-in, deterministic and masked; it
is dated only when `SOURCE_DATE_EPOCH` is set, and a measurement that could not be taken is never published
as 0. Its metric IRIs are in `urn:ontolint:`, which hosts nothing.
[docs/dqv.md](https://github.com/arnaudgelas/ontolint/blob/main/docs/dqv.md) gives the mapping.

## Pull-request summary (Markdown)

`--format markdown` writes a summary of the run for the people who review a pull request, for
example as the summary of a GitHub Actions step (the [GitHub Action](github-action.md#github-action) does this
for you, and writes the SARIF report in the same step):

```yaml
- run: ontolint ontology.ttl --baseline baseline.json --format markdown >> "$GITHUB_STEP_SUMMARY"
```

It shows the verdict and the exit status, the findings per severity (new and baselined ones when
`--baseline` is given), the rule execution counts, the rule runs that delivered no verdict and the measurements that failed, which
cause exit `2`, the first 50 findings, most severe first, and the stale-baseline note. It names a
finding's file when the run has several or the finding is about an imported module. It carries no
suggestions, modules, named graphs or source regions: the SARIF report lists every finding with
them. Use `--format sarif --also-write markdown=summary.md` to produce both reports in one run. The exit code is the one every format gives, so the
step above fails on findings or a tool failure after it has written the summary. `--list-rules` and
`--explain` print their text form.

Every text the report supplies (rule ids, foci, messages, paths, the detail of a rule run) is shown
as it is, inside a code span, so a label such as `[x](https://evil.test)`, `<img src=x>` or `@team`
cannot become a link, an image, HTML or a mention, and none is placed in a table. Line breaks,
control, bidi-control, zero-width and tag characters, variation selectors, the other characters
Unicode calls default-ignorable (unassigned ones included) and lone surrogates are shown as
escapes (`\n`, `\u202e`, `\U000e0001`, `\ufe0f`), and every IRI userinfo is masked,
as in every output. A rule id is cut at 40 characters, a focus and a path at 200, a message and a
detail at 300, and at most 20 rule runs without a verdict are listed (stderr has every one), so a
summary never exceeds 512 KiB, half of GitHub's limit of 1 MiB per step. It is byte-identical
across runs for one Python version (a later Unicode database may show more characters as escapes).
The layout is for people and may change in a minor release; parse JSON or SARIF instead.

## SARIF `partialFingerprints`

Without them, GitHub code scanning computes its own fingerprint (`primaryLocationLineHash`) from the rule and about 100
characters of source from the result's start line, so re-serializing an ontology, which changes the text its results
start in, can re-open its alerts. `--sarif-fingerprints` (with `--format sarif`; the Action's `sarif-fingerprints:
true`) writes `partialFingerprints` on every result:

* `primaryLocationLineHash`: the one key code scanning documents (experimental, see below). Its value is `<16 hex digits>:<n>`, the
  shape code scanning writes itself: the first sixteen digits of the [baseline](policy-and-baselines.md#policy-and-baselines) version 2 identity of
  the finding (rule, focus and subject, never the message), and the finding's rank `n` among the findings of the same file
  that share that identity (1 for nearly every finding; the rank follows the message, never the line, so a finding of the
  same identity that comes or goes can take over another one's value: where code scanning keeps an alert number with
  this value, as it did on 2026-12-26, that alert, with its history, then names the other finding. This is accepted for
  the opt-in flag, as the cost of keeping such findings apart without the line, issue #368; the one source of such
  findings found so far is SHACL001 on an `sh:sparql` constraint
  whose results agree on path and value, a limit kept on #375). The sixteen digits are 64 bits of a hash, so the prefix
  is probabilistic: two distinct identities of one file share it with a chance of about n² / 2⁶⁵ for n identities
  (3e-12 for 10,000), and the rank counts per prefix, so such a pair still gets two values;
* `ontolintIdentity/v2`: the full version 2 identity, the same value in a one-file and a multi-file run;
* `ontolintFingerprint/v1`: the version 1 baseline hash, without the path, only on a result whose identity another
  result of the same file shares, so those results stay apart.

**Experimental.** Code scanning was observed to use the `primaryLocationLineHash` it finds in a report, and that did
**not** keep every alert across a re-serialization. What was observed, on GitHub between 2026-11-28 and 2026-12-26 (it
is not a promise of the SARIF format, and GitHub can change it):

* **Re-serialized ontology, with the key:** 102 of 138 alerts stayed. The other 36 were closed and their findings moved
  to other alert numbers, although every value of the key was the same. Those 36 are exactly the results whose column
  changed; what part that played is not known. This was one input, read on 2026-12-23 with ontolint 0.19.0 from a ref
  with no alerts. Two runs on 2026-12-26 with 0.20.0 read the same, but code scanning gave them that run's alert
  numbers, so they do not confirm it independently.
* **The same, without the key** (2026-11-28): only the three results without a region stayed.
* **Small inputs uploaded twice** (2026-12-26): with the flag, all 14 findings kept their alert when a comment was added
  above some of them, and the 11 findings already there kept theirs when a sibling class was added. Without the flag, 5
  of the 14 and all 11 got new alerts.

The flag stays opt-in, off by default, for two reasons. First, **adopting it may re-open the alerts
you already have**: in the one adoption observed (2026-12-26), the first upload with the flag into a category that
already held 138 alerts closed all of them and opened 138 new ones, so their history stayed with the closed alerts.
Plan for that; no other repository, and no alert that had been dismissed, was tried. Second, it does not yet do all it
was written for: the 36 above. A result without a region (ONT002, LEX007, SEC007 and any result of a
ROBOT-converted file) describes the ontology as a whole. The first three became alerts at line 1 with and without the
flag on 2026-12-23 and 2026-12-26 (the run of 2026-11-28 saw none without it); a ROBOT-converted file was not tried.

Expect warnings in the upload log too: `github/codeql-action/upload-sarif` computes a fingerprint of its own and warns
("found existing inconsistent fingerprint value") where a result already carries another one. The upload of the
kitchen sink on 2026-12-26 logged 135 such warnings for 138 results, 3 of them without a region, and succeeded.

The default changes only when one run meets every condition of "Promotion to the default" in the
[SARIF observation record](https://github.com/arnaudgelas/ontolint/blob/main/docs/sarif-fingerprints-observation.md),
which also says what is and is not verified (issues #191 and #289).
