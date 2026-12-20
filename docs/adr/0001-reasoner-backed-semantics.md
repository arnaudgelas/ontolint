# ADR 0001: Reasoner-backed semantics (SEM\*)

- **Status:** Proposed (issue #176). Non-binding: nothing below is decided or implemented, and #176 stays open. It
  becomes Accepted only when the maintainer says so, in a change that also removes the options the maintainer did not pick.
- **Question:** which reasoners and profiles, who owns the container image, what a report records, the budgets and failure
  classes, the separation of profile and consistency checks, and what COMP016, COMP017 and ALIGN010 may expect.
- **Not in scope:** the wording, severity or category of SEM002 to SEM007 (each gets its own specification when it is
  implemented), or any other decision gate (#33 and the rest stay closed to work, as #35 says).
- **How to read this document:** the Context section (observations, with their limits) is evidence. Everything under
  "Proposed options" is an option or an author recommendation, marked as such; no sentence in it fixes a default, a scope or
  a gating rule. The acceptance table is non-normative.

## Context

What exists today (0.18.1), and nothing more:

- `docker/robot/Dockerfile`: ROBOT 1.9.11 on a distroless Java 21 image, `robot.jar` fetched by URL and checked against a
  SHA-256 in the file. The image is built locally or by the workflow (`ontolint-robot:1.9.11`); ontolint publishes none.
- `ontolint.adapters.robot`: `robot_profile_issues` (SEM001, `--owl-profile`) and `robot_convert` (`--convert-with-robot`).
  Both run `docker run --rm --network none --memory 2g --pids-limit 256 --cpus 2 --cap-drop ALL
  --security-opt no-new-privileges`, with the input directory mounted read-only. `robot_profile_issues` returns a clean
  result directly on exit 0; on a non-zero exit it reads the report (or, failing that, stderr and stdout) and reports the
  violations it can summarise, and raises `ProfileCheckFailed` (TOOL001, exit 2) when there is no violation list to
  summarise. `robot_convert` raises `ConversionFailed` on any non-zero exit. So today a non-zero exit is a verdict only
  when a parsed report says so; exit 0 is trusted, which is safe for `validate-profile` (it exits 1 on a violation) but is
  exactly what the observations below show is not safe for `reason`.
- Docker absent is not a failure of the adapter: the engine records the rule as `unsupported` ("the docker executable was
  not found on PATH") before any container starts, and a requested rule that is `unsupported` or `failed` already exits 2
  (README, exit codes). A missing image reaches the adapter and is `failed`, also exit 2. Both therefore gate today; the
  question below is only whether SEM002 and SEM003 keep that.
- The catalogue lists SEM002 to SEM007 as `proposed` (backend "OWL reasoner"); no `robot reason` adapter exists.

Measured on 2026-11-29 with the image above (`robot reason --input FILE --reasoner R`, `--network none`), on four small
Turtle files:

| Input | Reasoner | Exit | What ROBOT printed (ERROR level) |
|---|---|---|---|
| a class `U` under two disjoint classes | ELK, HermiT | 1 | `There are 1 unsatisfiable classes in the ontology.` and `unsatisfiable: <U>` |
| an individual of two disjoint classes | ELK, HermiT | 1 | `The ontology is inconsistent. TIP: use a tool like Protege to find explanations` |
| an ontology with `owl:unionOf` and `owl:allValuesFrom` (outside EL) | ELK | 1 | `There are 1 unsatisfiable classes` for `D`; no message about any axiom ELK left out, at INFO or at `-vv` |
| a truncated Turtle file | ELK, HermiT | 1 | `INVALID ONTOLOGY FILE ERROR Could not load a valid ontology from file` |

Measured the same day, same image and flags, each run twice (identical output both times), to test the OWL Full and
silent-success cases the table above did not cover:

| Input | Reasoner | Exit | Output |
|---|---|---|---|
| OWL Full: a class also typed as a plain resource, a property that is both object and datatype property | HermiT, ELK | 0 | nothing at all |
| a consistent, coherent DL file | HermiT, ELK | 0 | nothing at all |
| the same Full file under `robot validate-profile --profile DL` | n/a | 1 | `NOT in profile` and `PROFILE VIOLATION ERROR` |

Measured the same day for the scope question (section 6): a root file importing a second file that holds an
inconsistency, with the imported file reachable through a catalogue on the read-only mount and `--network none`. HermiT and
ELK report `The ontology is inconsistent` for it. The same root with the `owl:imports` declaration removed prints nothing
and exits 0. The verdict therefore depends on which graph is loaded, and a "pass" holds for that graph only.

Measured on 2026-12-06, same image, `--network none`: a root that keeps an `owl:imports` declaration ROBOT cannot resolve
(a remote IRI, or a `file:` IRI naming a file absent from the mount) is not reasoned over as a single file. `reason` and
`validate-profile --profile DL` both exit 1 with `org.semanticweb.owlapi.model.UnloadableImportException`. ROBOT has no
switch, in the commands used here, that ignores a missing import, so a declared import is either loaded or the run fails.

Measured on 2026-12-06, same image, `--network none`, to find a positive record of success (the exit 0 above is silent):

| Input | Command | Exit | Output |
|---|---|---|---|
| clean DL file | `validate-profile --profile DL` | 0 | `OWL 2 DL Profile Report: [Ontology and imports closure in profile]` |
| the OWL Full file | `validate-profile --profile DL` | 1 | `Ontology and imports closure NOT in profile`, then one line per violation |
| clean DL file; the OWL Full file | `reason --reasoner R --output /w/out/F.ttl` (HermiT, ELK) | 0 | nothing printed; the reasoned ontology is written, for both files |
| unsatisfiable class; inconsistent ontology | the same, HermiT | 1 | the messages of the first table, on stdout only, nothing on stderr; no output file is written |

So the profile run prints a positive record when it accepts the input, and `reason --output` writes one when it completes,
but that file exists for OWL Full input too: neither record alone is a pass.

The commands are `docker run --rm --network none -v DIR:/w:ro ontolint-robot:1.9.11 reason --input /w/F.ttl --reasoner R`
and `validate-profile --profile DL --input /w/F.ttl` (the `--output` probe mounts DIR writable). The input files are not committed yet; #177 commits them as fixtures,
and until then this table is an observation, not evidence the acceptance table can cite.

Measured on 2026-12-20 on the pinned corpus (issue #348; the method, the commands and every figure are in
[`docs/validation/reasoner-measurements.md`](../validation/reasoner-measurements.md)), same image and flags, three repeats:

- **Budget.** HermiT takes 11 to 14 s on the EMMO closure and 2 to 5 s on CCO; ELK 2 to 5 s on EMMO and 1.5 to 4 s on CCO (the spread is
  the load of a shared host). Every
  `reason` run also succeeds under a 256 MiB limit, so the 2 GiB / 120 s budget is not tight on these inputs.
- **Profile precondition.** A profile run costs 0.8 to 1.3 s, 10 to 70 % on top of `reason`. It rejects most real input:
  `--profile DL` accepts 9 of the 21 single-file ontologies of the corpus and neither the EMMO nor the CCO umbrella closure
  (mostly undeclared classes, properties, datatypes and annotation properties, and reserved vocabulary used as an IRI);
  `--profile EL` accepts 2 of 21. Four of the 21 do not load at all (`UnloadableImportException`, a declared import that is
  not on the mount).
- **Determinism.** `reason` repeats exactly (exit, empty log, canonical written ontology) for both reasoners on all three
  inputs. A profile report does not: its violations come in a different order from run to run and, on EMMO, the blank node
  labels in their text move between violations. The verdict and the count of violations of each kind do repeat.

Consequences that shape the options:

1. **Exit status cannot tell the outcomes apart.** Unsatisfiable, inconsistent and unreadable input all exit 1, and a crash
   or a missing image exits non-zero too. Only the text distinguishes them. This is the trap SEM001 fell into.
2. **ELK is silent about what it ignored.** It reasons over the EL part and says nothing at the default or the verbose log
   level. A "no problem found" from ELK on a non-EL ontology is therefore not "consistent"; an inconsistency it does find
   is real (reasoning over fewer axioms cannot invent one), but the absence of one proves nothing.
3. **Neither reasoner says a file is outside OWL 2 DL.** On OWL Full input HermiT and ELK exit 0 and print nothing, exactly
   as on a clean file, so "no output, exit 0" is not a verdict. `unsupported` for Full input can only come from a
   separate `validate-profile` run before reasoning (DL for HermiT, EL for ELK), and a "pass" is only valid when that
   run accepted the input.
4. ROBOT's messages are its own wording and may change between releases. A parser of them is tied to the pinned version.

## Proposed options

Each subsection lists options and, where the author has a view, a recommendation. A recommendation is advice to the
maintainer, not a decision, and nothing here is binding until the Status line says Accepted.

### 1. Reasoners and profiles (open: question 1)

Options for the reasoner of SEM002 and SEM003:

- **Option H:** HermiT on OWL 2 DL input. Most complete; may time out or run out of memory on large ontologies.
- **Option E:** ELK only, on input that `robot validate-profile --profile EL` accepts. Faster; rejects valid DL ontologies,
  and its silence about what it ignored (observation 2) means "no finding" proves nothing on a non-EL input.
- **Option U:** the user chooses with `--reasoner`, with one of the above as the default (the default is the open choice).

Whatever is chosen, the author recommends: no automatic fallback from one reasoner to the other, because the two give
different completeness and a fallback can silently change the guarantee; and ELK never reports "consistent" or "no
finding" on input outside EL. Whelk, JFact, EMR and Structural, which ROBOT ships, stay out until someone needs them and a
fixture says what they return.

**Profile precondition (an invariant of a pass, supported by measurement):** HermiT and ELK exit 0 and print nothing on an
OWL Full file, so no pass is reported unless `robot validate-profile --profile DL` (or `EL` for ELK) accepted the same
graph first. This is not one of the options: there is no route to a pass without it. What stays open (question 5) is only
whether ontolint pays for the second container run per file, not yet measured on a corpus, or offers no pass at all, so
that SEM002 and SEM003 can only report findings.

### 2. Who owns the image (open: question 2)

Proposed, author recommendation unless stated:

- ontolint owns `docker/robot/Dockerfile`; the supported image is the one it builds, `ontolint-robot:<ROBOT version>`.
  It publishes no image, so a user or a CI job builds it (as `corpus.yml` and `validation.yml` do).
- The ROBOT version is the one in the Dockerfile and the report names it. The image digest is recorded when the user
  passes a digest-pinned `--robot-image`; ontolint does not invent one for a locally built tag.
- A local Java is not supported. It would drop the isolation of the container (no network, bounded memory, no
  capabilities), and a second way to run the reasoner is a second set of results to keep equal.

### 3. Reproducibility (proposed)

- Every SEM verdict records, in the report, the reasoner name, the ROBOT version and the image reference, so that two
  reports can be compared. A tag such as `ontolint-robot:1.9.11` is mutable and the version comes from the Dockerfile, not
  from the binary that ran, so neither identifies what produced a verdict: record the image ID or digest when it can be
  read, and the value `unknown` otherwise, never a guess. HermiT and ELK are bundled inside `robot.jar`, so the jar's
  SHA-256 (checked by the Dockerfile) identifies the reasoner implementations as well as ROBOT. The proposal is that the
  image carries the ROBOT version and that SHA-256 as labels set at build time, and that the report records the labels it
  read from the image that ran (`unknown` when they are absent, as on an image ontolint did not build), next to the output
  of `robot --version` (measured: `ROBOT version 1.9.11`). A custom tag whose labels disagree with `--version` is
  recorded as it is, not corrected. The report also records the budget that applied and whether it covered the whole
  check or each container (question 6). The baseline identity of a finding stays the rule and its subject (the class IRI, or none for
  inconsistency); the reasoner is not part of it.
- Findings are sorted by IRI. ROBOT's own order is not trusted.
- A reasoner result that depends on time or on a random seed is a failure of this requirement and is reported as `failed`.
  (Neither HermiT nor ELK is known to be nondeterministic. Measured: `reason` repeats exactly on EMMO and CCO, see the
  Context; a profile report does not, in order or in blank node labels. **Proposed:** the verdict of a profile run is its exit
  status, the accepting line, and the count of violations of each kind; the text of the violations is evidence, shown sorted
  and never compared byte for byte.)

### 4. Budgets and failure classes (proposed; open: question 3)

- Proposed: the existing bounds apply unchanged: `--robot-timeout` (default 120 s), 2 GB of memory, 256 processes, 2 CPUs.
  Reasoning may need more than conversion does; raising a default is a separate decision and needs a measurement on the
  corpus (`docs/validation/`), not a guess.
- Proposed: a pass is never inferred from exit status or silence alone. It is built from two positive records, both read
  back and parsed by the adapter: the profile report that accepts the input (`[Ontology and imports closure in profile]`,
  measured above) and the reasoned ontology that `reason --output` writes to a writable output mount, as `robot_convert`
  already does. Both runs must load the same graph (section 6), each must exit 0 inside the budget, and the reasoner run
  must print nothing. The written ontology is also the classification the dependent rules of section 6 consume. If the
  profile run is not paid for (question 5), the adapter returns no pass at all, whatever the reasoner prints.
- The contract of #177 says "a verdict only from a parsed report". Under this proposal a pass comes from the two parsed
  records above, and a finding comes from parsed log lines, because ROBOT writes no report file for an unsatisfiable class
  or an inconsistent ontology. That is a deliberate change of #177's wording, not an exception to it: #177 should be
  amended to "a verdict only from parsed ROBOT output (a report, the written ontology or a complete log message, as ADR
  0001 section 4 defines)" before it is implemented.
- Proposed: two things are reported, and kept apart. The **execution status** is the existing `ExecutionStatus`
  (`executed`, `unsupported`, `failed`; `skipped` when not requested), unchanged. The **semantic outcome** exists only when
  the status is `executed`: `pass`, or one or more findings of SEM002 or SEM003.
- Proposed: a **complete adverse verdict** is a reasoner run that exits 1 and whose whole output (stdout and stderr,
  after dropping the timestamp and logger prefix) is exactly one of:
  - SEM002: the single line `The ontology is inconsistent.` followed by ROBOT's fixed `TIP:` text, and nothing else;
  - SEM003: one line `There are N unsatisfiable classes in the ontology.` followed by exactly N lines
    `unsatisfiable: IRI`, each IRI distinct and absolute, and nothing else.

  Measured: both messages go to stdout at ERROR level from `org.obolibrary.robot.ReasonerHelper`, with nothing on stderr
  and no stack trace. No routine output is allowed today, because none was observed: a line that is not part of the
  message is grounds for `failed`. A line seen in the #177 fixtures may be added to an allow-list that lives with the
  parser and its pinned ROBOT version, each entry with the fixture that shows it.
- Proposed: the outcomes are applied in this order, the first match wins. Any evidence of an incomplete run outranks a
  semantic message, so a recognised message never rescues a crashed or truncated run:

  | Order | Condition | Status | Outcome |
  |---|---|---|---|
  | 1 | Docker or the requested reasoner is not available | `unsupported` (environment) | none |
  | 2 | budget exceeded (see below) | `failed` (timeout) | none |
  | 3 | evidence of an abnormal end: image missing, an exit other than 0 or 1, a Java exception, a stack trace or `OutOfMemoryError` on either stream, even next to a known message | `failed` | none |
  | 4 | the input cannot be loaded: `INVALID ONTOLOGY FILE`, `UnloadableImportException` | `failed` | none |
  | 5 | profile run exits 1 with `NOT in profile` and a violation list | `unsupported` (input) | none |
  | 6 | profile run gives anything but exit 0 with the accepting report (`[Ontology and imports closure in profile]`) | `failed` | none |
  | 7 | reasoner run is a complete adverse verdict (above) | `executed` | SEM002 or SEM003 findings |
  | 8 | reasoner run exits 0, prints nothing, and the ontology it wrote is read back and parsed | `executed` | `pass` |
  | 9 | anything else: an unknown message, an incomplete or miscounted class list, a known message with extra lines, exit 0 with output or without the written ontology | `failed` | none |

  Rows 5 and 6 decide on the profile run, which runs before the reasoner; a finding from a reasoner run on input the
  profile run rejected is not reported. (An inconsistency ELK finds in the EL part of a non-EL file is real, observation
  2, but it is dropped here to keep one rule: a verdict is only about input inside the profile. Reporting it is an
  alternative.)
- Proposed: two kinds of `unsupported` are kept apart in the report, because they differ in what the user can do: the
  environment cannot run the check (row 1, fix the environment) and the input is outside the reasoner's profile (row 5,
  change the input or the reasoner). Whether either may pass a run that asked for a reasoner is question 3; whatever is
  chosen applies to both and to `failed` alike, so that the same request does not gate differently by deployment. Today all
  three exit 2.
- Proposed: the timeout is one budget for the whole check, profile run and reasoner run together, not per container, so
  that the precondition cannot double the time a user asked for. The alternative, a budget per container, is simpler to
  implement and lets a check take twice the stated time.
- Proposed: reasoner choice (section 1), the gating of the outcomes (question 3) and the budget are three separate
  decisions; the table fixes only the precedence between outcomes.

### 5. Profile compliance and consistency stay apart (proposed)

SEM001 says whether the file is inside a profile. SEM002 and SEM003 say what a reasoner concludes. They are separate rules
with separate switches (`--owl-profile`, `--reasoner`); the proposal is that one never implies the other. If adopted, the
README must say it in one sentence:
a file can be inside OWL 2 DL and inconsistent, and consistent and outside DL.

### 6. Scope of reasoning, and what COMP016, COMP017 and ALIGN010 may expect (open: question 4)

Options for the ontology reasoned over:

- **Option F:** the single file given, as SEM001 does. Bounded cost and provenance; misses axioms from imports, so
  unsatisfiability caused by an import is not seen and a "pass" holds for the file alone.
- **Option C:** the import closure. More complete; cost and provenance grow with the closure, and a missing or changed
  import changes the verdict.
- Automatic fallback between the two is not proposed: it would change the guarantee silently.

Whichever option is adopted, the profile run and the reasoner run must load the same explicitly constructed graph: the
same file under Option F, the same closure under Option C. A mount and `--network none` do not make a run single-file: a
resolvable import is loaded, and an unresolvable one fails the run (both measured above). So:

- **Option F needs a materialisation step.** ontolint writes a copy of the input with its `owl:imports` declarations
  removed to the output mount, and runs both `validate-profile` and `reason` on that copy, never on the original. A pass
  then holds for the file alone and says so, naming the declarations it dropped. Running on the original is not Option F:
  it reasons over whatever the catalogue resolves, or fails.
- **Option C** loads the closure through a catalogue that ontolint writes, as `robot_convert` does today; an import that
  cannot be loaded is `failed` (row 4 of the table in section 4).
- **What the report records**, for each SEM verdict: the input path and the SHA-256 of its bytes, and the graph that was
  reasoned over: under Option F the SHA-256 of the materialised copy and the dropped import IRIs; under Option C the IRI
  and SHA-256 of every document loaded. The profile report names "Ontology and imports closure", so it covers the same
  graph when both runs read the same file; the fixtures of #177 must show it for each option.

The author leans to Option F for a first implementation because its cost can be bounded, but this is not a decision.
Dependent rules (COMP016, COMP017, ALIGN010) may expect only what the adopted contract provides: a classified (inferred)
hierarchy, the ontology `reason --output` writes, and no explanation output and no incremental reasoning. They consume it
only when the status is `executed` and the outcome is `pass`, which means the ontology is consistent and has no
unsatisfiable class. Every other case gives them no classification, and they report themselves `unsupported`, never an
empty hierarchy: status `unsupported` (either kind) or `failed`, the check not requested, a SEM002 finding (an
inconsistent ontology has no usable classification), and a SEM003 finding. For SEM003 this is measured, not chosen:
ROBOT exits 1 and writes no output ontology when a class is unsatisfiable, so a consistent ontology with an unsatisfiable
class yields no classification for any rule. Getting one anyway (for instance by removing the unsatisfiable classes
first) would be a new option, with its own fixture. Each dependent rule states its own need when its gate is opened.

## Acceptance table (non-normative)

This table is a draft, not a contract and not evidence. It is non-normative until fixtures exist (#177) and a parser
contract for ROBOT's messages is written and accepted. Rows that depend on an open option say so. Each row is intended to
become a fixture; "expected" is the outcome the adapter would produce if the options above were adopted.

The status column is the execution status of section 4; the outcome column is filled only when the status is `executed`.

| Case | Reasoner | Expected status | Expected outcome |
|---|---|---|---|
| unsatisfiable class in a consistent ontology | HermiT; ELK on an EL file | `executed` | SEM003, one finding per class; no classification |
| inconsistent ontology | HermiT; ELK on an EL file | `executed` | SEM002, one finding (read from the message, not the exit code) |
| consistent and coherent, in the profile | HermiT; ELK on an EL file | `executed` | `pass`; classification available |
| input outside the reasoner's profile (ELK with `owl:unionOf`) | ELK | `unsupported` (input) | none |
| input outside OWL 2 DL (reasoner exits 0, silent; measured) | any | `unsupported` (input), or no pass at all if the profile run is not paid for (question 5) | none |
| a known SEM002 or SEM003 message with a stack trace, an extra line or a miscounted class list | any | `failed` | none |
| a declared import that holds an inconsistency, loaded (measured) | any | `executed` | SEM002, one finding; the import graph is part of the input |
| a declared import that ROBOT cannot resolve, run on the original file (measured: `UnloadableImportException`, exit 1, `reason` and `validate-profile`) | any | `failed` | none |
| the same root, materialised without its import declaration (measured: silent exit 0) | any | `executed` | `pass` for the file alone, naming the dropped import (Option F) |
| Docker absent | any | `unsupported` (environment) | none |
| image missing | any | `failed` | none |
| malformed input | any | `failed` | none |
| Java process crashed (killed, non-zero, no message) | any | `failed` | none |
| timeout | any | `failed` | none |
| unknown ROBOT message with a non-zero exit | any | `failed` | none |

When #177 turns these rows into fixtures, each is tested at three levels: the adapter result, the execution record
(`status`, reason and outcome in the JSON report) and the command line (exit code and text). The raw ROBOT logs for semantic
failures contain timestamps, so the fixtures compare parsed verdicts, not log bytes.

## Consequences if the proposal is adopted

- No reasoning is run by default; SEM rules are opt-in, as SEM001 is.
- Reasoning needs Docker. Without it the rule is `unsupported`; whether a run that asked for it can pass is question 3.
- ROBOT is pinned by checksum, so an upgrade is one reviewed change to the Dockerfile together with the parser and its
  fixtures.
- The cost is a second adapter next to the first, with the same isolation, so the container arguments should be shared
  (one `docker run` builder) when SEM002 is implemented.

## Risks and limits

- The messages are parsed from ROBOT's log. A reworded message makes the rule `failed`, not wrong; the weekly validation
  job (which builds the image) is where that shows first.
- The first observations above were made on a dozen small files. The corpus measurements (#348) are one host, one image,
  three repeats and a sampled memory figure; they show the budget has room on EMMO and CCO, not that it has on every
  ontology. The census runs on the files as given, not on Option F copies, so how many of the four load failures would then
  pass the profile run is not measured.
- HermiT cannot reason over some very large ontologies in 2 GB. The outcome is then a timeout or an out-of-memory exit,
  both `failed`.

## Open questions for the maintainer

Each is open; the options are in the sections cited.

1. Default reasoner: HermiT, or ELK only first (section 1)?
   Evidence (#348): both are far inside the budget, so speed does not decide. ELK's EL gate accepts 2 of 21 corpus files and
   neither closure, so an ELK-only default gives most real ontologies no verdict (`unsupported`); HermiT's DL gate accepts 9
   of 21. Author's recommendation, not a decision: HermiT as the default, ELK on request for input the EL run accepts.
2. Image distribution: publish a digest-pinned image, or keep building it in each CI job (section 2)?
3. May a run that asked for a reasoner pass when the check ends `unsupported` (either kind) or `failed` (a timeout
   included), or must it fail, as all three do today (section 4)? The proposal is that the three are gated alike, so the
   question is one choice, not three; the author recommends failing, as today.
   Evidence (#348): the weight of this choice is larger than the ADR assumed. Under the profile invariant a run that asked
   for SEM002 or SEM003 would end `unsupported` on 8 of the 21 corpus files and on both closures, and `failed` on 4 (the imports that do not load).
4. Scope: single file or import closure (section 6)?
   Evidence (#348): on the original files, 4 of 21 fail to load for a declared import, and neither closure is accepted for DL.
   Option F removes the load failures and not the declaration violations.
5. Does ontolint pay for the profile run, an extra container run per file (section 1), or do SEM002 and SEM003 report
   findings only, with no pass? A pass without the profile run is not an option.
   Evidence (#348): the run costs about a second. A pass stays attainable (9 of 21 files accepted for DL, including
   `cco-merged.ttl`); only 2 of 21 for EL. Author's recommendation: pay for it.
6. Is the timeout one budget for the whole check or one per container (section 4)?
   Evidence (#348): the longest check measured (profile plus reason, HermiT on EMMO) is under 15 s of a 120 s budget; the two
   choices differ only on inputs the corpus does not contain. Author's recommendation: one budget, as proposed.
