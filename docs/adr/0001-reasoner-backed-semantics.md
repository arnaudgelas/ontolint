# ADR 0001: Reasoner-backed semantics (SEM\*)

- **Status:** Proposed (issue #176). Non-binding: nothing below is implemented, and #176 stays open. Two points are
  decided by the maintainer: a disagreement between the image labels and `robot --version` refuses a verdict (2026-12-24,
  issue #370; section 3), and every check pays for the profile run, so there is no findings-only mode (issue #369, by
  merging the change that states it; section 1 and question 5). Nothing else is decided. The ADR becomes Accepted only
  when the maintainer says so, in a change that also removes the options the maintainer did not pick.
- **Question:** which reasoners and profiles, who owns the container image, what a report records, the budgets and failure
  classes, the separation of profile and consistency checks, and what COMP016, COMP017 and ALIGN010 may expect.
- **Not in scope:** the wording, severity or category of SEM002 to SEM007 (each gets its own specification when it is
  implemented), or any other decision gate (#33 and the rest stay closed to work, as #35 says).
- **How to read this document:** the Context section (observations, with their limits) is evidence. Everything under
  "Proposed options" is an option or an author recommendation, marked as such, except the one maintainer decision, which
  says so where it stands; no sentence in it fixes a default, a scope or a gating rule. The acceptance table is
  non-normative.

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
and exits 0. The verdict therefore depends on which graph is loaded, and a "pass" holds for that graph only. Both files
are fixtures in [`tests/fixtures/robot`](../../tests/fixtures/robot) (`import-inconsistent-root.ttl` with
`catalog-v001.xml`, and `import-inconsistent-root-without-import.ttl`); `expected.json` there holds each command's exit
status and parsed message.

Measured on 2026-12-06, same image, `--network none`: a root that keeps an `owl:imports` declaration ROBOT cannot resolve
(a remote IRI, or a `file:` IRI naming a file absent from the mount) is not reasoned over as a single file. `reason` and
`validate-profile --profile DL` both exit 1 with `org.semanticweb.owlapi.model.UnloadableImportException`. ROBOT has no
switch, in the commands used here, that ignores a missing import, so a declared import is either loaded or the run fails.
Both roots are fixtures (#371): `import-unresolvable.ttl` (`file:/w/absent.ttl`) and `import-remote.ttl` (a PURL the
container cannot reach: `Cause: purl.obolibrary.org`). Every command fails on them, with `--profile EL` and ELK as well:
exit 1, `UnloadableImportException: Could not load imported ontology: <IRI>`, and no reasoned ontology written.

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
graph first. This is not one of the options: there is no route to a pass without it.

**Maintainer decision (issue #369, question 5): every check pays for the profile run.** SEM002 and SEM003 have no
findings-only mode that skips it. Each check makes two container runs on the same graph, the profile run and then the
reasoner run, and a semantic outcome of the reasoner run (rows 9 and 10 of section 4) counts only when the profile run
accepted the input (rows 7 and 8 come first). So a finding, like a pass, is only ever about input that the profile run
accepted, and a check that finds nothing is either a `pass` or not `executed`; there is no third result. The reasons:

- The run is cheap: 0.8 to 1.3 s on the corpus, 10 to 70 % on top of `reason` (#348, Context).
- A findings-only mode would need a status contract of its own that the profile run otherwise gives for free: a
  coherent file with no finding would have no row in the outcome table (not `pass`, which needs the profile run; not
  `unsupported` (input), which only the profile run can establish), the dependent rules of section 6 could consume none
  of its results, and its findings would be about input no run had checked against the profile, which observation 2 (ELK
  on the EL part of a non-EL file) and observation 3 (silence on OWL Full) show is not the same evidence.
- On input the profile run accepts, a findings-only mode gives the same findings; the only ones it would add are
  findings on input the profile run rejects. Reporting those is the separate alternative named under the outcome table
  (section 4), and this decision does not take it.

### 2. Who owns the image (open: question 2)

Proposed, author recommendation unless stated:

- ontolint owns `docker/robot/Dockerfile`; the supported image is the one it builds, `ontolint-robot:<ROBOT version>`.
  It publishes no image, so a user or a CI job builds it (as `corpus.yml` and `validation.yml` do).
- The ROBOT version is the one in the Dockerfile and the report names it. The image digest is recorded when the user
  passes a digest-pinned `--robot-image`; ontolint does not invent one for a locally built tag.
- A local Java is not supported. It would drop the isolation of the container (no network, bounded memory, no
  capabilities), and a second way to run the reasoner is a second set of results to keep equal.

### 3. Reproducibility (proposed; one point decided)

- Every SEM verdict records, in the report, the reasoner name, the ROBOT version and the image reference, so that two
  reports can be compared. A tag such as `ontolint-robot:1.9.11` is mutable and the version comes from the Dockerfile, not
  from the binary that ran, so neither identifies what produced a verdict: record the image ID or digest when it can be
  read, and the value `unknown` otherwise, never a guess. HermiT and ELK are bundled inside `robot.jar`, so the jar's
  SHA-256 (checked by the Dockerfile) identifies the reasoner implementations as well as ROBOT. The proposal is that the
  image carries the ROBOT version and that SHA-256 as labels set at build time, and that the report records the labels it
  read from the image that ran (`unknown` when they are absent, as on an image ontolint did not build), next to the output
  of `robot --version` (measured: `ROBOT version 1.9.11`). The report also records the budget that applied and whether
  it covered the whole check or each container (question 6). The baseline identity of a finding stays the rule and its
  subject (the class IRI, or none for inconsistency); the reasoner is not part of it.
- **Maintainer decision (2026-12-24, issue #370):** when the ROBOT version in the image labels and the one `robot
  --version` prints disagree, the check gives no verdict: its status is `failed`, and the reason names both values (for
  example "image labels say ROBOT 1.9.11, `robot --version` says 1.9.12"). The strict message parser of section 4 is
  written for one ROBOT version, so a binary that is not the one the labels claim is not read; neither value is corrected
  to match the other. A label that is absent (recorded `unknown`) is not a disagreement and this decision does not cover
  it, nor a `--version` that agrees with the labels but is not the version the parser is pinned for: both are open
  (question 7). This replaces the earlier proposal to record a disagreement as it is and still report the verdict.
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
  must print nothing. The written ontology is also the classification the dependent rules of section 6 consume. The
  profile run is part of every check (maintainer decision, question 5), so no check is `executed`, with findings or a
  pass, unless its profile run accepted the input.
- Proposed (issue #370, from the PR #336 review): the two records are bound to one invocation and one set of input
  bytes, because a parseable file alone does not prove that this check produced it from this input. Each of these is a
  requirement of the adapter, checked by it, not a property of today's code that it relies on:
  1. **A fresh, empty output path for every container run.** Each run (the profile run and the reasoner run alike)
     writes to an output directory created for that run and checked to be empty before the container starts, so an
     ontology a previous run wrote can never be read back as this run's pass. A non-empty output directory before a run
     is `failed`. Today `robot_profile_issues` and `robot_convert` each create a private `tempfile.TemporaryDirectory`
     per call; `robot_convert` reuses its directory across its own retries (it reads the output only after an exit 0),
     so "per call" is not "per container run", and the adapter of SEM002 and SEM003 must not inherit that.
  2. **The accepting report is for the profile requested.** HermiT needs a report that accepts OWL 2 DL, ELK one that
     accepts OWL 2 EL. The adapter reads the profile from the report's own header (`OWL 2 DL Profile Report:` or
     `OWL 2 EL Profile Report:`, recorded in the #177 fixtures for every case ROBOT loads), not from the command line it built; a
     report for another profile, accepting or not, is `failed`.
  3. **Both runs read the same immutable bytes.** Today the input directory is mounted read-only, but it is the user's
     directory: a file (or, under Option C, an import) can change between the profile run and the reasoner run. So both
     runs read a copy that ontolint writes once, into a directory of its own mounted read-only into both containers, and
     never the user's files. Under Option F that copy is the materialised file of section 6; under Option C it is a
     materialised closure (every document loaded, written once with the catalogue that maps to them). The adapter records
     the SHA-256 of each file of the copy before the first run and again after the last; a difference is `failed`. A
     change to the user's file between the runs then has no effect on the verdict, because no run reads it.

  Every check makes both runs (question 5), so points 1 to 3 apply to every check, a finding included: there is no
  single-run mode to which they would not apply.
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
  | 4 | the ROBOT version in the image labels disagrees with `robot --version` (maintainer decision, section 3); the reason names both values | `failed` | none |
  | 5 | the binding of the runs is broken: an output directory not empty before a run, or the SHA-256 of the input copy after the last run differs from the one recorded before the first (points 1 and 3 above) | `failed` | none |
  | 6 | the input cannot be loaded: `INVALID ONTOLOGY FILE`, `UnloadableImportException` | `failed` | none |
  | 7 | profile run exits 1 with a report for the requested profile that says `NOT in profile` and lists violations | `unsupported` (input) | none |
  | 8 | profile run gives anything but exit 0 with the accepting report for the requested profile (`OWL 2 DL Profile Report: [Ontology and imports closure in profile]` for HermiT, `OWL 2 EL Profile Report: ...` for ELK; point 2 above) | `failed` | none |
  | 9 | reasoner run is a complete adverse verdict (above) | `executed` | SEM002 or SEM003 findings |
  | 10 | reasoner run exits 0, prints nothing, and the ontology it wrote to its fresh output path is read back and parsed | `executed` | `pass` |
  | 11 | anything else: an unknown message, an incomplete or miscounted class list, a known message with extra lines, exit 0 with output or without the written ontology | `failed` | none |

  Rows 4 and 5 come before every semantic row because they say the evidence is not this check's: a verdict read from
  another binary, an earlier run or other bytes is not one. Rows 7 and 8 decide on the profile run, which runs before
  the reasoner; a finding from a reasoner run on input the profile run rejected is not reported. (An inconsistency ELK finds in the EL part of a non-EL file is real, observation
  2, but it is dropped here to keep one rule: a verdict is only about input inside the profile. Reporting it is an
  alternative.)
- Proposed: two kinds of `unsupported` are kept apart in the report, because they differ in what the user can do: the
  environment cannot run the check (row 1, fix the environment) and the input is outside the reasoner's profile (row 7,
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
resolvable import is loaded, and an unresolvable one fails the run (both measured above, and committed as fixtures).
So:

- **Option F needs a materialisation step.** ontolint writes a copy of the input with its `owl:imports` declarations
  removed, once, to a directory of its own mounted read-only into both containers (section 4, point 3), and runs both
  `validate-profile` and `reason` on that copy, never on the original. A pass then holds for the file alone and says so,
  naming the declarations it dropped. Running on the original is not Option F: it reasons over whatever the catalogue
  resolves, or fails. The fixtures show the step on four roots (#371): `scripts/robot_fixtures.py` writes the copy from
  the committed original (its triples without `owl:imports`, as sorted N-Triples) into a directory that holds only the
  copy, mounted read-only, runs the four commands on it, each with a fresh output directory, and checks that the copy's
  SHA-256 after the last run is the one taken when it was written. On every copy both profile runs accept and HermiT and
  ELK exit 0 silently, writing the reasoned ontology; on the originals the same commands fail (`import-unresolvable.ttl`,
  `import-remote.ttl`), or HermiT and ELK report `The ontology is inconsistent` (`import-inconsistent-root.ttl`), or the
  EL profile run rejects the root (`import-el-outside-root.ttl`). The same original file therefore gets two verdicts, one
  per scope. The copy in the fixtures is made by the fixture script, a stand-in: ontolint has no materialisation step
  yet.
- **Option C** loads the closure through a catalogue that ontolint writes, as `robot_convert` does today, but over a
  materialised closure: every document of the closure copied once into ontolint's own read-only directory, the catalogue
  mapping each import IRI to its copy (section 4, point 3), so that no run reads the user's files or the network. Today's
  `robot_convert` catalogue points at empty stubs, not at copies, so this is new work. An import that cannot be loaded
  is `failed` (row 6 of the table in section 4).
- **What the report records**, for each SEM verdict: the input path and the SHA-256 of its bytes, and the graph that was
  reasoned over: under Option F the SHA-256 of the materialised copy and the dropped import IRIs; under Option C the IRI
  and SHA-256 of every document loaded. Each SHA-256 is taken before the first run and checked after the last (section 4,
  point 3). The profile report names "Ontology and imports closure", so it covers the same graph when both runs read the
  same file. The fixtures show it for the closure: `import-el-outside-root.ttl` imports a file outside EL through the
  catalogue, and `validate-profile --profile EL` rejects the root for that import's axiom while ELK on the same root
  exits 0 silently; on the materialised copy the EL profile run accepts. No code records these report fields yet. For
  each materialised root the fixtures record what Option F's report would carry, recomputed by an offline test from the
  committed file: the SHA-256 of the original, the SHA-256 of the copy and the dropped import IRIs. Option C's list of
  loaded documents is not recorded: ROBOT prints nothing about what it loaded when it succeeds, and the fixtures load the
  user's files through the catalogue, not a materialised closure.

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
| input outside the reasoner's profile (ELK with `owl:unionOf`; measured: ELK still reports the unsatisfiable class `D`) | ELK | `unsupported` (input), row 7 before row 9: the finding is not reported (question 5) | none |
| input outside OWL 2 DL (reasoner exits 0, silent; measured) | any | `unsupported` (input), row 7 before row 10: never `pass` (question 5) | none |
| a known SEM002 or SEM003 message with a stack trace, an extra line or a miscounted class list | any | `failed` | none |
| a declared import that holds an inconsistency, loaded (fixture: `import-inconsistent-root.ttl`) | any | `executed` | SEM002, one finding; the import graph is part of the input |
| a declared import that ROBOT cannot resolve, run on the original file (fixtures: `import-unresolvable.ttl`, `import-remote.ttl`; `UnloadableImportException`, exit 1, `reason` and `validate-profile`) | any | `failed` | none |
| the same root, materialised without its import declaration (fixtures: the materialised runs of `expected.json`; profile accepted, silent exit 0) | any | `executed` | `pass` for the file alone, naming the dropped import (Option F) |
| Docker absent | any | `unsupported` (environment) | none |
| image missing | any | `failed` | none |
| malformed input | any | `failed` | none |
| Java process crashed (killed, non-zero, no message) | any | `failed` | none |
| timeout | any | `failed` | none |
| unknown ROBOT message with a non-zero exit | any | `failed` | none |
| fake runner: the reasoner run exits 0, prints nothing and writes nothing, while a valid ontology from an earlier run sits in the output path it is given (#370, point 1) | any | `failed` (row 5 when the earlier ontology is in the path before the run; row 11 when the run's fresh path holds nothing), never `pass` | none |
| fake runner: the profile run exits 0 with a report accepting another profile than the one requested (an EL report for HermiT, a DL report for ELK) (#370, point 2) | HermiT; ELK | `failed` (row 8) | none |
| fake runner: the user's file (Option C: an import) is changed between the profile run and the reasoner run (#370, point 3) | any | as for the unchanged input: no run reads the user's file, so the change has no effect | as for the unchanged input |
| fake runner: the input copy ontolint wrote is changed between the two runs (#370, point 3) | any | `failed` (row 5) | none |
| fake image: the labels say one ROBOT version and `robot --version` prints another (#370, point 4; maintainer decision) | any | `failed` (row 4), the reason naming both values | none |

The five `fake runner` and `fake image` rows test the adapter, not ROBOT: no ROBOT release behaves that way on demand, so
they replace the container run with a stand-in that does. They exist once the SEM002 and SEM003 adapter exists. What #177
committed (`tests/fixtures/robot`, `tests/test_robot_reasoner_fixtures.py`) records what ROBOT itself prints for each
input and defines no verdict, so it holds only the part of these rows that is ROBOT's behaviour: every profile report
names its profile in its header, which is what makes point 2 checkable.

When #177 turns these rows into fixtures, each is tested at three levels: the adapter result, the execution record
(`status`, reason and outcome in the JSON report) and the command line (exit code and text). The raw ROBOT logs for semantic
failures contain timestamps, so the fixtures compare parsed verdicts, not log bytes.

## Consequences if the proposal is adopted

- No reasoning is run by default; SEM rules are opt-in, as SEM001 is.
- Every SEM002 or SEM003 check runs two containers, the profile run and the reasoner run (question 5, decided): about a
  second more per file on the corpus (#348). A file the profile run rejects gets no finding and no pass, only
  `unsupported` (input); one it cannot load is `failed`. With HermiT on the files as given (#348), that is 8 of the 21
  single files and both closures `unsupported`, and 4 files `failed`.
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

Each is open except question 5, which the maintainer decided (issue #369); the options are in the sections cited.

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
5. Decided by the maintainer (issue #369): ontolint pays for the profile run on every check, and SEM002 and SEM003 have
   no findings-only mode (section 1). A pass without the profile run was never an option.
   Evidence (#348): the run costs about a second. A pass stays attainable (9 of 21 files accepted for DL, including
   `cco-merged.ttl`); only 2 of 21 for EL.
6. Is the timeout one budget for the whole check or one per container (section 4)?
   Evidence (#348): the longest check measured (profile plus reason, HermiT on EMMO) is under 15 s of a 120 s budget; the two
   choices differ only on inputs the corpus does not contain. Author's recommendation: one budget, as proposed.
7. Section 3: the maintainer decided that labels disagreeing with `robot --version` refuse a verdict. What do an image
   without the labels (`unknown`, as on an image ontolint did not build) and a `--version` that agrees with the labels
   but is not the version the parser is pinned for do: record the provenance and give the verdict, or `failed`? Author's
   recommendation, not a decision: `failed` for a version other than the pinned one, since the parser is not written for
   it; for absent labels, decide with question 2, because the answer depends on who builds the image.
