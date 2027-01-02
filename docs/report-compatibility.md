# Report compatibility policy

What may change in a JSON or SARIF document ontolint writes, in which release, and what a consumer may rely on. The same
rule for the Python API and the command-line options is [its own section](#the-python-api-and-the-command-line-options-issue-498).
Issue #170; the schemas it constrains are #171 and #172, the first enrichments #173 to #175.

ontolint is Alpha (0.x). This policy is what a consumer can pin against **now**; before 1.0 a breaking change needs a
version bump and a named changelog entry, and is never silent.

## The documents and their versions

| Document | Written by | Version key | Now | Read by ontolint? |
| --- | --- | --- | --- | --- |
| Lint report (`lint`) | `--format json` | `schema_version` | `1` | no |
| Rule listing (`rules-list`) | `--list-rules --format json` | `schema_version` | `1` | no |
| Rule detail (`rule-explain`) | `--explain RULE --format json` | `schema_version` | `1` | no |
| Quality snapshot (`quality-snapshot`) | `--write-quality-snapshot` | `format` (`ontolint-quality-snapshot`) and `version` | `1` | yes, `--quality-baseline` and `--compare-quality`: **closed**, refuses a version or a key it does not know; a version bump reads two versions, see [the two documents ontolint reads](#the-two-documents-ontolint-reads-issue-265) |
| Baseline file (`baseline`) | `--write-baseline` | `version` | `2` | yes, `--baseline`: reads any version, ignores sections it does not know; its schema is writer-only, see [the two documents ontolint reads](#the-two-documents-ontolint-reads-issue-265) |
| SARIF report (`sarif`) | `--format sarif` | SARIF's own `version` (`2.1.0`); ontolint's additions are in `properties` | n/a | no |

The version keys differ for historical reasons and are **not renamed** (a rename is a breaking change). DQV output
(`--write-dqv`, Turtle) and the text and Markdown reports are not JSON documents and are outside this policy; the text and Markdown reports are
for people and may change in any release.

## What is additive (no version bump, any minor release)

For the lint report, the rule listing, the rule detail, the `quality_comparison` object inside a lint report, and the `properties`
of a SARIF report:

1. **A new key** in an object, or a new section.
2. **A new value of an open enumeration** (below).
3. **A key that appears only under an option or a condition** ("present only with `--measurements`", "present only when a
   baseline was read"): the report of a run that does not ask for it keeps its historical shape, byte for byte.

Every addition is **named** in the changelog under the document's name (the rows of the ledger below are copied there at release), keeps the
default output deterministic (the same input gives the same bytes), and is covered by the schema of the document (#171, #172).

**Consumers must ignore keys they do not know**, and a value of an open enumeration they do not know. The shipped schemas leave objects
open (`additionalProperties` is not `false`) for exactly this reason.

### Closed and open enumerations

| Enumeration | Where | Values | Adding a value |
| --- | --- | --- | --- |
| severity | `findings[].severity`, `rules[].severity`, `default_severity`, `summary` keys | `error`, `warning`, `info` | **breaking** (closed) |
| confidence | `findings[].confidence` | `certain`, `heuristic` | **breaking** (closed) |
| execution status | `executions[].status`, `execution_summary` keys | `executed`, `skipped`, `unsupported`, `failed` | **breaking** (closed) |
| rule-count status | `rule_counts[].status`, `ontolintRuleCounts[].status` | `executed`, `skipped`, `unsupported`, `failed`, `not_selected` | **breaking** (closed) |
| unsupported kind | `executions[].unsupported_kind`, SARIF notification `ontolintUnsupportedKind` | `environment`, `input` | **breaking** (closed) |
| rule category | `rules[].category` | as the catalogue says | additive (open) |
| backend, scope, requires, family | `rules[]` | as the catalogue says | additive (open) |
| exit reason kind | `exit.reasons[].kind`, SARIF `ontolintExit` | `rule_failed`, `rule_timeout`, `rule_unsupported`, `budget_unmeasured`, `measurement_failed` | additive (open) |

A rule the user ignored is `skipped` in `executions` and `not_selected` in `rule_counts`; `not_selected` also covers a rule no selector, profile or opt-in family chose.

An `unsupported` execution says which of the two kinds it is (issue #372, ADR 0001 section 4), because they ask the user for
different things: `environment`, the machine cannot run the check (pySHACL or Docker is missing: fix the environment), and
`input`, the input is outside what the check can judge (a reasoner's profile: change the input or the reasoner). Every
`unsupported` record ontolint writes carries the key, and no record of another status does. Today every one is `environment`:
`input` is written by the reasoner checks of ADR 0001 (SEM002, SEM003), which are not implemented yet, and is listed now so that
a consumer can tell the two apart before the second appears. Both kinds exit 2 for a requested rule, as `failed` does
(ADR 0001, question 3): the key says what to fix, never whether the run passes. The detail text is for people and may be
reworded in any release; branch on the key, not on the text. The enumeration is closed because a consumer acts on each value,
and a value it did not know would leave it nothing to do.

A consumer that switches on a closed enumeration may treat an unknown value as an error; on an open one it must not.

## What is breaking (version bump, changelog "Breaking changes")

- Removing or renaming a key.
- Changing the **type** of a key, or its **meaning or unit** (a ratio that becomes a percentage, a count that starts to include something).
- Changing a **documented ordering**. The documented orderings are: the findings of one file are sorted by severity (`error`, `warning`,
  `info`), then rule id, then focus, then message; the files and executions keep the order of the arguments and of the engine; lists the
  documentation calls "sorted" are sorted (`stale_fingerprints`, the quality snapshot's term lists).
- Adding a value to a closed enumeration, or removing a value from any enumeration.
- Making a key that a consumer may rely on to be present optional.
- For a document ontolint **reads**: any change to the quality snapshot (its reader is closed: it refuses a key it does not know), and a change
  to the baseline that an older ontolint would read wrongly (a section it must not ignore).

A breaking change increments the document's version key in the same release. It needs either the deprecation window below or a changelog entry
that says why the window was impossible.

## Deprecation

A key to be removed or renamed is **kept beside its replacement for at least one minor release** and named in the changelog as deprecated in
that release; it is removed in a later minor release, named again. A change of type or meaning has no window: it is a new key plus a
deprecation of the old one.

## The Python API and the command-line options (issue #498)

The rule above, for the names a Python program imports and the options a command line passes.

**What is public.**

- The names `ontolint/__init__.py` exports (its `__all__`), and of each only these members:
  - `Linter`: its constructor and parameters (`graph`, `shapes`, `base`, `languages`, `depth_limit`, `inheritance_limit`,
    `soup_limit`, `policy`); the methods `run`, `execute`, `add` and `local`; and, until their removal (#500, #501), the static
    methods `local_name`, `directed_edges`, `components`, `reachable` and `list_items`. Its instance attributes (`g`, `rule_context`,
    `context`, `issues`, `seen`, `classes`, ...) hold the engine's state: none is documented, and none is public.
  - `Finding`: its fields (`rule`, `severity`, `focus`, `message`, `suggestion`, `confidence`, `details`, `related`, `evidence`,
    `subject`) and `to_dict`.
  - `main`: its argument list `argv` and the exit status it returns. Its keyword `clock` is for the tests and is not public.
- The `ontolint` command (`[project.scripts]` in `pyproject.toml`, which runs `ontolint:main`) and `python -m ontolint`
  (`ontolint/__main__.py`, the same `main`).
- Every command-line option. `ontolint --help` lists them all: none is hidden.

Every other module path (`ontolint.cli`, `ontolint.linter`, `ontolint.rules.specs`, `ontolint.ontolint`, ...) is internal, and a release may
change or remove it without notice. A page that names such a path to say where something is implemented (`docs/rules/`,
`docs/quality-budgets.md`) does not make it public. The rule does not forbid a window for an internal name: 0.21.0 opened one for
`ontolint.ontolint` (#499), the historical import surface of ontolint. This section does not cover the keys of a
policy file or the inputs of the GitHub Action. Nor does it yet say how far a type from an internal module is public when a public
signature uses it: `Linter(policy=...)` takes an `ontolint.policy.Policy`, `Linter.execute` takes an `ontolint.engine.RobotRequest` and
returns an `ontolint.models.RunResult`, and `Finding.evidence` holds an `ontolint.models.Evidence`.

**A Python name.** A public name to be removed or renamed keeps working for **at least one minor release**, and using it (importing the
module, calling the function or method, reading the attribute) raises a `DeprecationWarning` that names its replacement. A method
deprecated with `warnings.deprecated` warns when it is called, not when it is looked up. When there is no public replacement, the
warning says so and names an alternative (an `rdflib` call, or copying the few lines of the function). The changelog of that release
names it as deprecated in its upgrade notes, with its replacement or that alternative. It is removed in a later minor release, and named
again in that release's changelog under Breaking changes (`scripts/bump_version.py` files a commit there when it is a `type!:` commit or
has a `BREAKING CHANGE` trailer).

**An option.** An option to be removed or renamed is kept as a **deprecated alias for at least one minor release**. The alias does what it
did (the same report, the same exit status) and prints a warning on stderr that names the replacement; stdout is untouched, so a report
written there keeps its bytes. The changelog names it as for a Python name.

**Tests.** The gate runs the suite with warnings as errors (`pytest -W error` in `scripts/gate.py`, for the full suite and for the smoke
suite; a bare `uv run pytest` does not), so a test that uses a deprecated Python name fails. A deprecated name therefore has one test that
expects its warning (`pytest.deprecated_call` or `pytest.warns`), and nothing else in the repository uses it: no other test, script, workflow or example.
The stderr warning of an option is not a Python warning and `-W error` does not see it; a deprecated option has one test that reads the
warning and checks that the alias does what its replacement does, and keeping other uses out is left to review.

The first names deprecated under this rule, since 0.21.0, are the module `ontolint.ontolint` (#499), with everything it re-exports
(`SEVERITY` and `FIXES` among them, which stay in `ontolint.rules.specs`, internal), and five static helpers of `Linter` (#500). Their
removal is planned for 0.22.0 (#501).

Refusing a combination of options that a release accepted changes the exit status of a command line that worked, so it gets the
same window: the release that decides it warns on stderr and keeps the report and the exit status, and a later minor release refuses
it. The first is `--timing` with no report that holds it, or with `--compare-quality` (#267): 0.21.0 warns
([Timing](reports.md#timing)).

## SARIF

SARIF 2.1.0 fields keep their standard meaning: ontolint never changes the meaning of a standard field. It extends the report only
through property bags (`run.properties`, `result.properties`, `reportingDescriptor.properties`, `invocation.properties`,
`notification.properties`) and `partialFingerprints`. Names already in use (`details`, `evidence`, `graphs`, `modules`, `category`,
`backend`, `scope`, `executionSummary`, `status`, `results`) keep their names and meanings. **A new property name starts with `ontolint`**
(for example a future `ontolintCatalogue`), so it can never collide with a property name SARIF or a consumer reserves. Fingerprint keys carry a version in their
name (`ontolintIdentity/v2`, `ontolintFingerprint/v1`): a changed meaning is a new name with a new version, and the old one is deprecated as above.
`primaryLocationLineHash` is GitHub's own key (written experimentally; code scanning was observed to use it, and that did not keep every alert across a re-serialization), so it has no version in its name: its value is `<16 hex digits of the identity>:<rank>`, the 16 digits (64 bits) are a probabilistic prefix, not the identity (two distinct identities of one file share it with a chance of about n² / 2⁶⁵ for n identities, and the rank counts per prefix so they still get two values), and a change of that derivation moves with `IDENTITY_TAG` (a baseline break, `tests/golden/identities.json`) or is announced as one.
A new `ontolint*` property is additive; the report still validates against the SARIF 2.1.0 schema (`tests/test_sarif_schema.py`).

### More results than GitHub code scanning accepts (issue #381)

GitHub code scanning [rejects a SARIF file](https://docs.github.com/en/code-security/reference/code-scanning/sarif-files/sarif-support)
with more than 25,000 results in one run, and then shows none of them (its documentation, read on 2027-01-02). ontolint writes one
run per report. Above that number it still **writes every result, with the same exit status**, and warns twice: one `TOOL002` line
on stderr, and a `toolExecutionNotifications` entry of level `warning` in the run's invocation, which has only `level` and
`message`. Both give the number of results and the five rules with the most. Only a run that writes SARIF (`--format sarif` or
`--also-write sarif=FILE`) says it. What counts is the results in the file: those of every input together, without the findings
`--baseline` accepts, which are not written. The text is for people and may be reworded; `executionSuccessful` is unaffected.

Rejected: *exit 2* (the limit is one consumer's, and the report is valid for the others), *dropping results above the limit* (the
report would no longer say everything the run found), and *several runs in one file* (GitHub limits those too, to 20, and it
would change the shape of every consumer's report).

There is no message above 5,000 results. GitHub accepts such a run and includes the 5,000 of highest severity; its documentation calls
this a soft limit that often needs no change. A large ontology can stay there for years, so the warning would
be in every run and would hide the one that matters.

## Frozen samples and the checks

`tests/fixtures/reports/0.16.0/` holds real 0.16.0 outputs, generated from the `v0.16.0` tag (`manifest.json` records each command): the lint report in
eleven shapes (default, clean, empty ontology, `--measurements`, `--quality-baseline`, `--baseline` with stale entries, `--shapes`, a failed
rule (exit 2), several files, module grouping, a profile), the rule listing, the rule detail (for a plain rule, for an opt-in rule, which alone carries `opt_in`, and for a proposed rule, whose severity, scope and requires are null), a quality snapshot, a baseline file and two SARIF reports. They are never regenerated from newer code; a missing shape gets a new sample from its own tag.
`tests/fixtures/reports/0.19.0/` holds the SARIF `partialFingerprints`, generated from the `v0.19.0` tag with `--sarif-fingerprints` (`manifest.json` records the command): two results that share an identity, so each carries `ontolintIdentity/v2`, `ontolintFingerprint/v1` and `primaryLocationLineHash`. The 0.16.0 tag is not the source: it writes the first two only, `primaryLocationLineHash` is newer (#289), and a sample without it would leave that key unprotected. `tests/golden/differential.json` also pins the bytes of the fingerprints for the current code (`sarif_fingerprints`, `multi_file_sarif_fingerprints`).
`tests/test_report_compatibility.py` runs the same commands with the current code and requires that:

1. **every key path and type of a sample is still there** (nothing removed, renamed or retyped; keys that hold data, such as the severity
   names under `summary` or the hashes under a baseline's `identities`, are compared as `{*}`);
2. **every key path the current output adds is listed in the ledger below**, so an addition cannot ship without being named;
3. **the closed enumerations stay closed**: the severity, confidence, execution status and rule-count status values (and the `summary` and `execution_summary` keys) that the current outputs hold are all in the closed sets of the table above, which the check reads from this page; a new value fails it, as the table says it must;
4. the samples, the manifest and the ledger agree, and this page is linked from the README.

The same samples also validate against the shipped JSON Schema of the lint report, `ontolint/schemas/lint-report.v1.schema.json`
(`tests/test_report_schema.py`, issue #171); the other documents have their own (issue #172): `rule-listing.v1`, `rule-detail.v1`, `quality-snapshot.v1` (closed to unknown keys where its reader is,
since ontolint itself reads it; the reader also checks cross-field invariants a schema cannot express) and `baseline.v2` (open: its reader ignores sections it does not know; a writer-only schema, see [the two documents ontolint reads](#the-two-documents-ontolint-reads-issue-265)), all in `ontolint/schemas/`
(`tests/test_document_schemas.py`). `tests/test_report_schema_policy.py` validates every sample of every manifest against the schema of its
document (SARIF against the OASIS schema), so a sample set or a document kind added later is covered without a new test.

## What the schemas leave open (issue #264)

**Every object of an open document accepts a key it does not know, checked on documents.** For the lint report, the rule listing, the rule
detail and the baseline file, `tests/test_report_schema_policy.py` adds a key the schema does not know to every object of every frozen sample
(and of the current outputs that carry the objects added since 0.16.0: `exit`, `catalogue`, `rule_counts`, `timing`, `measurement_partitions`,
and the `image` of an executed SEM001), and each document still validates. The same test closes each object definition of each schema in turn
(`additionalProperties: false`) and requires that one of those documents then fails, so an object definition added later, and reached by no
document, fails the test until a document reaches it. Two kinds of object are left out, because their key names are not field
names: maps whose keys are data (the hashes of a baseline, the times under `timing`, the evidence of a finding, whose keys are its backend's) and objects keyed by a
closed enumeration (`summary`, the entries of `module_summary`, `execution_summary`), where a new key is a new value of that enumeration,
which is breaking (table above). The quality snapshot is closed where its reader is and is not part of this check.

**`findings[].evidence` is not a typed contract.** One rule writes it today, `SHACL001` (family `SHACL`); no other family writes one.
Its keys are pySHACL's result properties under their SHACL names ([validation guide](validation.md)): that page describes what the current
release writes, not a promise. They follow the backend (a pySHACL that writes result annotations adds keys, which a canary test is waiting
for), the lint report's schema types `evidence` only as an object, and the compatibility check above compares it as a map (`{*}`). A
consumer may display it, must not rely on its inner shape, and must expect another rule to write an `evidence` of another shape; a change
of its inner keys is not a breaking change of the lint report and bumps no version. Rejected: a typed `evidence` schema per rule family (one
family writes it, no known consumer parses it: GitHub code scanning ignores SARIF property bags, see the [Action guide](github-action.md);
and it would make the backend's vocabulary part of the report version). Revisit when a second family writes evidence or a consumer needs
to parse it.

**The `before` and `after` of a quality comparison are typed by the measurement.** Each is the measurement as `files[].measurements[]` writes
it, without the identity the comparison entry already carries (`id`, `definition_version`, `kind`, `population`): `numerator` and
`denominator` (and `by_namespace` when written) for a ratio, `value` for a count, `buckets` for a histogram. A consumer may rely on that
shape under the same rules as the measurement's own keys. The schema types the two only as objects, because the kind that decides their
keys is one level up; `tests/test_report_schema_policy.py` puts the identity back and validates each side as a measurement, and the key
paths of the samples are pinned by `tests/test_report_compatibility.py` like any other.

**A version bump is a new schema file.** A schema is named `<document>.v<N>.schema.json`, and `N` is the version its `const` pins. A
release that bumps a document's version key ships the new version under the new name (`lint-report.v2.schema.json`): the tests fail when the
code writes a version with no file of that name, and when a file pins a version its name does not say, so the `const` of
`lint-report.v1.schema.json` cannot be edited to 2 instead. A consumer finds the schema of a report from its version key, as the README
recipe does.

## The two documents ontolint reads (issue #265)

**Quality snapshot: one version at a time, and a bump reads two.** Today the reader reads exactly version 1 and refuses every other
(`quality.SNAPSHOT_VERSION`); there is no second version to read, so there is nothing to build now. The rule for the release that
bumps it: that release reads **both the new version and the one before it** (a snapshot committed as a quality baseline outlives the
release that wrote it, and refusing it would force every user to regenerate the baseline on upgrade), ships one schema per version
(`quality-snapshot.v1`, `quality-snapshot.v2`), names the bump and the release that drops the older version in the changelog, and drops the
older version one minor release later, as for any deprecation. A reader never reads a version newer than its own. Rejected:
*refuse the old version at once* (breaks committed baselines with no window), and *read every past version for ever* (the reader is
closed on purpose, so each old shape would stay a second parser to maintain and test).

**Baseline file: `baseline.v2` is a writer-only schema.** It describes what `--write-baseline` writes (`version` is the constant `2`).
It is not a validator of every file `--baseline` reads: the reader also accepts version 1 (0.10: `fingerprints` only), a file with no
`version`, and a later version, and ignores sections it does not know. A consumer that validates an old or hand-edited baseline with
this schema gets a refusal for a file ontolint reads fine; to know whether ontolint reads a file, run `--baseline` on it. Rejected: a
`baseline.v1` schema (a frozen format nothing writes any more, and a missing `version` is neither 1 nor 2 for a schema), and an
any-version schema (it would drop the constant that pins what the writer emits and describe almost nothing). Neither changes what
ontolint reads or writes, and neither is needed while the schema only claims the writer.

**What the schemas do not check.** The snapshot schema refuses what the reader refuses as a shape (an unknown key, a version other than 1, a
wrong type, a missing key) but not the cross-field rules and the number-width rules: a count equal to its term set, term sets sorted and within the denominator, unique
measurement ids, ascending buckets, a namespace split that sums to its numerator, an integer written as a float (`1.0`, in a count or in `version`). `--compare-quality`
is the full validator. `tests/test_schema_reader_parity.py` mutates a snapshot and pins which mutations the schema accepts and the
reader refuses, so the gap is a list that changes only on purpose, and it pins that the schema never refuses what the reader reads.

## Decisions on `rule_counts` and the catalogue (issue #266)

Three questions were left open when `catalogue` and `rule_counts` shipped in 0.18.0. Each is decided here, so a later change is a
change of this page and not a drift.

1. **`not_selected` stays in `rule_counts` only; `executions[].status` stays at four values.** The two lists answer different
   questions. `executions` records what happened to a rule the run selected, so a rule the user ignored is `skipped` there.
   `rule_counts` has one row for every implemented rule, including the many that no selector, profile or opt-in family chose and that
   therefore have no execution record at all; for those, "not selected" is the only honest word, and `skipped` (a rule that was selected
   and then not run) would be wrong. An ignored rule is `not_selected` in `rule_counts` because it was not run for this report, and its
   `skipped` execution says why. Unifying would mean a fifth execution status or a `skipped` with a reason in `rule_counts`; both
   change a closed enumeration, which is breaking (table above), for a difference a consumer resolves with the mapping in the previous
   sentence. Rejected for that reason. Revisit only together with a version bump of the lint report.
2. **`catalogue` and `rule_counts` stay in every report, with no opt-out flag.** Measured on 0.19.0 (indented JSON, which is what
   `--format json` and `--format sarif` write): the two take about 28 KB of the JSON report and about 37 KB of the SARIF report (one level deeper, so more
   indentation), whatever the input. On `kitchen_sink.ttl` that is 14% of the JSON report (194 KB) and 11% of the SARIF report (347 KB); on
   `clean.ttl`, the clean-run worst case, 20% of 142 KB and 15% of 241 KB. A
   report that is always present is the property that makes "never ran" distinguishable from "ran clean" for any consumer, and an
   option that removed it would give consumers two shapes to handle. No size limit of a known consumer is near: GitHub's SARIF upload
   limit is 10 MB gzipped, and the step summary is the Markdown report, which carries neither. Revisit when a real consumer
   reports a limit, with a compact form rather than an opt-out.
3. **The SARIF property names stay `ontolintCatalogue` and `ontolintRuleCounts`, and their inner keys stay `snake_case`.** The outer name
   follows the rule of the SARIF section (a new property starts with `ontolint`, camelCase like the other property bags); the inner keys
   are the keys of the JSON report, so a consumer reads one shape from both documents. Both shipped in 0.18.0, so renaming either is
   breaking and has no benefit that outweighs it.

## Why a run exits 2

Exit status 2 (a tool failure) never changes. When the run wrote a report, the report says why (issue #175): the `exit` object of the JSON lint
report (`code`, and `reasons`, each with a `kind`, a one-line `message`, and the `rule`, `path` or `measurement` it is about), the same object as
the SARIF `invocation.properties.ontolintExit`, a `toolExecutionNotifications` entry for each failed rule and each failed measurement (and
`executionSuccessful` is `false` for both), an `Exit status 2:` block under the text report, and the `Rules that delivered no verdict` and `Measurements that failed` blocks of the Markdown summary. A run that exits 0 or 1 has none of these, so its
output keeps its shape. The reasons are listed rules first (in report order), then measurements.

The exit status is decided without the `kind`; the `kind` is the tool's best account of the cause, so a consumer may show it but should not
branch on `rule_timeout` versus `rule_failed`. A rule that checks the quality budgets (`METRIC014`) gives `budget_unmeasured` whatever stopped
it. A rule gives `rule_timeout` when its backend raised a timeout (a SHACL validation stopped at `max_validation_seconds`, ROBOT stopped at
`--robot-timeout`), decided from the exception's class where it was raised, not from the message. A backend that reports running out of time
as an ordinary error (a message that only says "timed out", such as a container runtime's own error in ROBOT's output) gives `rule_failed`
(issue #268).

The `kind` is an open enumeration (table above). A run that stops before it has a report (an input that does not parse, a policy rejected as
`GOV020`, an unknown rule, a usage error, an internal error, an output that cannot be written) has nothing to put a reason in: it prints it on
stderr, and the kinds it uses are `input_unparseable`, `input_rejected`, `config_invalid`, `policy_rejected`, `snapshot_unreadable`,
`output_failed`, `unknown_rule`, `usage`, `execution_failed` and `internal_error`. `measurement` is in a reason only for `measurement_failed`; no
0.16.0 sample has one, so the ledger below does not list it (nor the `measurement` property of a failed measurement's SARIF notification).

### A report records the lint verdict, not a failure to write a file (issues #343, #344)

The primary report is written before the `--also-write` files, and a file cannot say that a file failed to be written, so the `exit`
object, SARIF `exitCode` and `executionSuccessful`, and the verdict line of the Markdown summary describe **the lint**: they say 0 or 1 for the
findings, and 2 only for a rule or measurement that delivered no verdict. When a report file cannot be written, the process exits 2
(`TOOL001`, `output_failed`) while a file that was written still says 0 or 1. A consumer that must know whether every file arrived reads the
process exit status, which is what the Action's `exit-code` output does. A file that exists does not prove it arrived: a file left by
an earlier run is still there when this run fails before rewriting it, and files written in one run can be fresh while another is
stale. A consumer that cannot read the status needs its own freshness check, or gives each run an empty output directory.

Staging every target in temporary files and renaming them only when all succeed, so that each report could carry the final status, was
considered (#344) and **rejected**:

- It changes a behaviour users may rely on: today the other files are still written when one fails, so a failed Markdown summary
  does not cost the SARIF upload.
- A rename is atomic only within one filesystem; targets in different directories or mounts cannot be committed together, so the
  all-or-nothing promise would hold only sometimes.
- No consumer is known to need it: the verdict-only contract is complete for every reader of the process status.

Revisit when a consumer reads the status from a file and cannot read the process status. Until then `tests/test_also_write.py` pins the contract.

### Ledger: additions since the 0.16.0 samples

One row per added key path; copy the rows into the changelog under the document's name at release. The keys of 0.17.0 are the same as 0.16.0's; the rows below are the catalogue identity and the per-rule counts of #173 (`catalogue`, `rule_counts`; SARIF `ontolintCatalogue`, `ontolintRuleCounts`). The `timing` rows are #174 (`--timing`: present only with the flag).

| Document | Key path | Added in |
| --- | --- | --- |
| lint | `$.catalogue` | 0.18.0 |
| lint | `$.catalogue.ontolint_version` | 0.18.0 |
| lint | `$.catalogue.rule_count` | 0.18.0 |
| lint | `$.catalogue.sha256` | 0.18.0 |
| lint | `$.rule_counts` | 0.18.0 |
| lint | `$.rule_counts[]` | 0.18.0 |
| lint | `$.rule_counts[].baselined` | 0.18.0 |
| lint | `$.rule_counts[].findings` | 0.18.0 |
| lint | `$.rule_counts[].rule` | 0.18.0 |
| lint | `$.rule_counts[].status` | 0.18.0 |
| sarif | `$.runs[].properties` | 0.18.0 |
| sarif | `$.runs[].properties.ontolintCatalogue` | 0.18.0 |
| sarif | `$.runs[].properties.ontolintCatalogue.ontolint_version` | 0.18.0 |
| sarif | `$.runs[].properties.ontolintCatalogue.rule_count` | 0.18.0 |
| sarif | `$.runs[].properties.ontolintCatalogue.sha256` | 0.18.0 |
| sarif | `$.runs[].properties.ontolintRuleCounts` | 0.18.0 |
| sarif | `$.runs[].properties.ontolintRuleCounts[]` | 0.18.0 |
| sarif | `$.runs[].properties.ontolintRuleCounts[].baselined` | 0.18.0 |
| sarif | `$.runs[].properties.ontolintRuleCounts[].findings` | 0.18.0 |
| sarif | `$.runs[].properties.ontolintRuleCounts[].rule` | 0.18.0 |
| sarif | `$.runs[].properties.ontolintRuleCounts[].status` | 0.18.0 |
| lint | `$.timing` | 0.18.0 (`--timing`, #174) |
| lint | `$.timing.total_ms` | 0.18.0 (`--timing`, #174) |
| lint | `$.timing.load_ms` | 0.18.0 (`--timing`, #174) |
| lint | `$.timing.units_ms` | 0.18.0 (`--timing`, #174) |
| lint | `$.timing.units_ms.{*}` | 0.18.0 (`--timing`, #174) |
| lint | `$.timing.rules_ms` | 0.18.0 (`--timing`, #174) |
| lint | `$.timing.rules_ms.{*}` | 0.18.0 (`--timing`, #174) |
| sarif | `$.runs[].invocations[].properties.ontolintTiming` | 0.18.0 (`--timing`, #174) |
| sarif | `$.runs[].invocations[].properties.ontolintTiming.total_ms` | 0.18.0 (`--timing`, #174) |
| sarif | `$.runs[].invocations[].properties.ontolintTiming.load_ms` | 0.18.0 (`--timing`, #174) |
| sarif | `$.runs[].invocations[].properties.ontolintTiming.units_ms` | 0.18.0 (`--timing`, #174) |
| sarif | `$.runs[].invocations[].properties.ontolintTiming.units_ms.{*}` | 0.18.0 (`--timing`, #174) |
| sarif | `$.runs[].invocations[].properties.ontolintTiming.rules_ms` | 0.18.0 (`--timing`, #174) |
| sarif | `$.runs[].invocations[].properties.ontolintTiming.rules_ms.{*}` | 0.18.0 (`--timing`, #174) |
| `lint` | `$.exit` | 0.18.0 |
| `lint` | `$.exit.code` | 0.18.0 |
| `lint` | `$.exit.reasons` | 0.18.0 |
| `lint` | `$.exit.reasons[]` | 0.18.0 |
| `lint` | `$.exit.reasons[].kind` | 0.18.0 |
| `lint` | `$.exit.reasons[].message` | 0.18.0 |
| `lint` | `$.exit.reasons[].rule` | 0.18.0 |
| `lint` | `$.exit.reasons[].path` | 0.18.0 |
| sarif | `$.runs[].invocations[].properties.ontolintExit` | 0.18.0 (#175) |
| sarif | `$.runs[].invocations[].properties.ontolintExit.code` | 0.18.0 (#175) |
| sarif | `$.runs[].invocations[].properties.ontolintExit.reasons` | 0.18.0 (#175) |
| sarif | `$.runs[].invocations[].properties.ontolintExit.reasons[]` | 0.18.0 (#175) |
| sarif | `$.runs[].invocations[].properties.ontolintExit.reasons[].kind` | 0.18.0 (#175) |
| sarif | `$.runs[].invocations[].properties.ontolintExit.reasons[].message` | 0.18.0 (#175) |
| sarif | `$.runs[].invocations[].properties.ontolintExit.reasons[].rule` | 0.18.0 (#175) |
| sarif | `$.runs[].invocations[].properties.ontolintExit.reasons[].path` | 0.18.0 (#175) |
| sarif | `$.runs[].invocations[].toolExecutionNotifications[].properties.results` | 0.16.0 (not in the samples: a failed rule's notification, #175) |
| sarif | `$.runs[].invocations[].toolExecutionNotifications[].properties.results[]` | 0.16.0 (not in the samples: a failed rule's notification, #175) |
| lint | `$.files[].executions[].image` | 0.21.0 (`--owl-profile`: an executed SEM001, #373) |
| lint | `$.files[].executions[].image.reference` | 0.21.0 (`--owl-profile`: an executed SEM001, #373) |
| lint | `$.files[].executions[].image.id` | 0.21.0 (`--owl-profile`: an executed SEM001, #373) |
| lint | `$.files[].executions[].image.robot_version` | 0.21.0 (`--owl-profile`: an executed SEM001, #373) |
| lint | `$.files[].executions[].image.robot_jar_sha256` | 0.21.0 (`--owl-profile`: an executed SEM001, #373) |
| lint | `$.files[].executions[].unsupported_kind` | 0.21.0 (an `unsupported` rule, such as `--owl-profile` without Docker, #372) |
| sarif | `$.runs[].invocations[].toolExecutionNotifications[].properties.ontolintUnsupportedKind` | 0.21.0 (an `unsupported` rule, such as `--owl-profile` without Docker, #372) |
