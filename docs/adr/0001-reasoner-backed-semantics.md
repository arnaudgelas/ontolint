# ADR 0001: Reasoner-backed semantics (SEM\*)

- **Status:** Accepted (issue #176): the design is approved, nothing of it is implemented. The maintainer answered the
  questions this ADR put on 2026-12-26 (questions 1 to 4, 6, 7a, 7b, 8, 9a, 9b) and accepted the ADR in the change that
  records the answers and removes the options not picked ("Rejected options"). Two points decided earlier stand: a
  disagreement between the image labels and `robot --version` refuses a verdict (2026-12-24, issue #370) and every check
  pays for the profile run (2026-12-26, issue #369, PR #519). No open question remains. "Accepted" says what the
  SEM002 and SEM003 adapter must do; it is not evidence that anything does it.
- **Binds:** SEM002 and SEM003, the adapter that runs them, and the rules that consume its classification (COMP016,
  COMP017, ALIGN010). It does not change SEM001's own contract (`docs/rules/sem.md`: when it runs, on which graph, with
  which profile, and that it gives its verdict on any image), and a SEM002 or SEM003 check never reports SEM001
  (question 9a, section 5); section 7 lists where SEM001 differs from the rules below.
- **Question:** which reasoners and profiles, who owns the container image, what a report records, the budgets and failure
  classes, the separation of profile and consistency checks, and what COMP016, COMP017 and ALIGN010 may expect.
- **Not in scope:** the wording, severity or category of SEM002 to SEM007 (each gets its own specification when it is
  implemented), or any other decision gate (#33 and the rest stay closed to work, as #35 says).
- **How to read this document:** only the "Decision" section (sections 1 to 7) and the "Acceptance table" are
  normative. The Context (observations, with their limits), "Rejected options", "Consequences" and "Risks and limits"
  are not: an observation is evidence and never becomes a rule by acceptance. Inside "Decision", the points marked
  "maintainer, 2026-12-26, question N" (Q1 to Q4, Q6, Q7a, Q7b, Q8, Q9a, Q9b) and the two marked with issue #369 or #370
  are the maintainer's own answers. A point marked "consequence of question N" follows from such an answer and adds no
  choice. Every other point of "Decision", marked "adopted with the ADR" or not marked, was proposed in this ADR before
  acceptance without being put as a question, and accepting the ADR makes it binding, as accepting any ADR makes its
  decision binding. "Rejected options" records what was not picked and why.

## Context

What exists on `main` after 0.20.0, and nothing more:

- `docker/robot/Dockerfile`: ROBOT 1.9.11 on a distroless Java 21 image, `robot.jar` fetched by URL and checked against a
  SHA-256 in the file. The image is built locally or by the workflow (`ontolint-robot:1.9.11`); ontolint publishes none.
  Since #373 the image carries two labels set from the same build arguments: `org.opencontainers.image.version` (the
  ROBOT version) and `io.github.arnaudgelas.ontolint.robot-jar-sha256`. An image built before #373 has neither.
- `ontolint.adapters.robot`: `robot_profile_issues` (SEM001, `--owl-profile`) and `robot_convert` (`--convert-with-robot`).
  Both run `docker run --rm --network none --memory 2g --pids-limit 256 --cpus 2 --cap-drop ALL
  --security-opt no-new-privileges`, with the input directory mounted read-only. `robot_profile_issues` returns a clean
  result directly on exit 0; on a non-zero exit it reads the report (or, failing that, stderr and stdout) and reports the
  violations it can summarise, and raises `ProfileCheckFailed` (TOOL001, exit 2) when there is no violation list to
  summarise. `robot_convert` raises `ConversionFailed` on any non-zero exit. So today a non-zero exit is a verdict only
  when a parsed report says so; exit 0 is trusted, which is safe for `validate-profile` (it exits 1 on a violation) but is
  exactly what the observations below show is not safe for `reason`. An executed SEM001 records the image ID and the two
  labels (`inspect_image`, #373), `unknown` for what the image does not say, and that record never changes its verdict.
- Docker absent is not a failure of the adapter: the engine records the rule as `unsupported` ("the docker executable was
  not found on PATH") before any container starts, and a requested rule that is `unsupported` or `failed` already exits 2
  (README, exit codes). A missing image reaches the adapter and is `failed`, also exit 2. Both therefore gate today.
- The catalogue lists SEM002 to SEM007 as `proposed` (backend "OWL reasoner"); no `robot reason` adapter exists.

Measured on 2026-11-29 with the image above (`robot reason --input FILE --reasoner R`, `--network none`), on four small
Turtle files:

| Input | Reasoner | Exit | What ROBOT printed (ERROR level) |
|---|---|---|---|
| a class `U` under two disjoint classes | ELK, HermiT | 1 | `There are 1 unsatisfiable classes in the ontology.` and `unsatisfiable: <U>` |
| an individual of two disjoint classes | ELK, HermiT | 1 | `The ontology is inconsistent. TIP: use a tool like Protege to find explanations` |
| an ontology with `owl:unionOf` and `owl:allValuesFrom` (outside EL) | ELK | 1 | `There are 1 unsatisfiable classes` for `D`; no message about any axiom ELK left out, at INFO or at `-vv` |
| a truncated Turtle file | ELK, HermiT | 1 | `INVALID ONTOLOGY FILE ERROR Could not load a valid ontology from file` |

(The third row is not reproduced by the committed fixture `el-outside.ttl`, on which ELK exits 0 silently; #445.)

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
and `validate-profile --profile DL --input /w/F.ttl` (the `--output` probe mounts DIR writable). The inputs are committed
as fixtures (#177): `consistent-dl.ttl`, `owl-full.ttl`, `unsatisfiable.ttl` and `inconsistent.ttl` in
`tests/fixtures/robot`, whose `expected.json` records, for each, every command's exit status, the first line of each
profile report and whether `reason` wrote its output.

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

Consequences that shape the decision:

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

## Decision

### 1. Reasoners and profiles

- **HermiT is the default; ELK runs only on request** (maintainer, 2026-12-26, question 1). SEM002 and SEM003 run HermiT
  unless the user asks for ELK (`--reasoner ELK`). HermiT's profile run is `--profile DL`, ELK's `--profile EL`, so ELK
  gives a verdict only on input the EL profile run accepts; on any other input its check is `unsupported` (`unsupported_kind`: `input`), never
  a pass or a finding (row 7 of section 4). Evidence (#348): both are far inside the budget, so speed did not decide;
  the DL gate accepts 9 of the 21 corpus files, the EL gate 2.
- No automatic fallback from one reasoner to the other, because the two give different completeness and a fallback
  would silently change the guarantee (adopted with the ADR). Whelk, JFact, EMR and Structural, which ROBOT ships, stay
  out until someone needs them and a fixture says what they return.

**Profile precondition (an invariant of a pass, supported by measurement):** HermiT and ELK exit 0 and print nothing on an
OWL Full file, so no pass is reported unless `robot validate-profile --profile DL` (or `EL` for ELK) accepted the same
graph first. There is no route to a pass without it.

**Every check pays for the profile run (maintainer, issue #369, question 5).** SEM002 and SEM003 have no
findings-only mode that skips it. Each check makes two container runs on the same graph, the profile run and then the
reasoner run (besides the `robot --version` run of section 3, which reads no input), and a semantic outcome of the
reasoner run (rows 9 and 10 of section 4) counts only when the profile run
accepted the input (rows 7 and 8 come first). So a finding, like a pass, is only ever about input that the profile run
accepted, and a check that finds nothing is either a `pass` or not `executed`; there is no third result. The reasons:

- The run is cheap: 0.8 to 1.3 s on the corpus, 10 to 70 % on top of `reason` (#348, Context).
- A findings-only mode would need a status contract of its own that the profile run otherwise gives for free: a
  coherent file with no finding would have no row in the outcome table (not `pass`, which needs the profile run; not
  `unsupported` (`unsupported_kind`: `input`), which only the profile run can establish), the dependent rules of section 6 could consume none
  of its results, and its findings would be about input no run had checked against the profile, which observation 2 (ELK
  on the EL part of a non-EL file) and observation 3 (silence on OWL Full) show is not the same evidence.
- On input the profile run accepts, a findings-only mode gives the same findings; the only ones it would add are
  findings on input the profile run rejects, which this ADR does not report ("Rejected options").

### 2. Who owns the image

**Build per job, publish none** (maintainer, 2026-12-26, question 2):

- ontolint owns `docker/robot/Dockerfile`; the supported image is the one it builds, `ontolint-robot:<ROBOT version>`.
  It publishes no image, so a user or a CI job builds it (as `corpus.yml` and `validation.yml` do).
- The ROBOT version is the one in the Dockerfile and the report names it. The image digest is recorded when the user
  passes a digest-pinned `--robot-image`; ontolint does not invent one for a locally built tag.
- A local Java is not supported. It would drop the isolation of the container (no network, bounded memory, no
  capabilities), and a second way to run the reasoner is a second set of results to keep equal.
- Consequence of questions 2 and 7b: the image must be one built from this Dockerfile at the pinned version: a digest-pinned
  `--robot-image` is that image pushed to the user's own registry. Any other image (an upstream ROBOT image, or an
  `ontolint-robot` built before #373, which has no labels) gives SEM002 and SEM003 the status `failed` until it is rebuilt.

### 3. Reproducibility

- Every SEM002 or SEM003 verdict records, in the report, the reasoner name, the image reference, the image ID (and the
  digest when the reference carries one), the two labels the image was built with, the output of `robot --version`
  (measured: `ROBOT version 1.9.11`) and the budget that applied (adopted with the ADR). A tag such as
  `ontolint-robot:1.9.11` is mutable, so the reference alone does not identify what produced a verdict. HermiT and ELK
  are bundled inside `robot.jar`, so the jar's SHA-256 identifies the reasoner implementations as well as ROBOT. The
  baseline identity of a finding stays the rule and its subject (the class IRI, or none for inconsistency); the reasoner
  is not part of it.
- **A verdict needs an image whose provenance agrees with the parser.** The check gives no verdict, and its status is
  `failed` with a reason that names the values it read, when:
  1. the ROBOT version in the image labels and the one `robot --version` prints disagree (maintainer, 2026-12-24, issue
     #370), for example "image labels say ROBOT 1.9.11, `robot --version` says 1.9.12";
  2. they agree, but on a version other than the one the parser is pinned for (maintainer, 2026-12-26, question 7a);
  3. the image has no provenance labels, so a label reads `unknown` (maintainer, 2026-12-26, question 7b). Either label
     read `unknown` counts (consequence of question 7b: an image with one label is not one the Dockerfile built). A
     label that is absent is not filled from the Dockerfile or from `robot --version`;
  4. the version label is the pinned one, but the `robot.jar` SHA-256 label is not the Dockerfile's `ROBOT_SHA256`
     (maintainer, 2026-12-26, question 8): another binary under the same version. The reason names both SHA-256 values.

  The reason is the same for all four: the strict message parser of section 4 is written for one ROBOT version, so a
  binary that is not shown to be that version is not read, and neither value is corrected to match the other. The
  pinned version is the `ROBOT_VERSION` of `docker/robot/Dockerfile`, the only version ontolint pins today; the parser
  carries it, and a test ties the two, as `tests/test_robot_image.py` ties the labels to the build arguments (adopted
  with the ADR). The `robot --version` run is a container the check starts, so it counts against the check's one budget
  (consequence of question 6). Reading the labels (`docker image inspect`, not a container run) counts against the same
  budget (maintainer, 2026-12-26, question 9b), so no part of the check runs outside it.
- Findings are sorted by IRI. ROBOT's own order is not trusted.
- A reasoner result that depends on time or on a random seed is a failure of this requirement and is reported as `failed`.
  (Neither HermiT nor ELK is known to be nondeterministic. Measured: `reason` repeats exactly on EMMO and CCO, see the
  Context; a profile report does not, in order or in blank node labels.) The verdict of a profile run is its exit status,
  the accepting line, and the count of violations of each kind; the text of the violations is evidence, shown sorted and
  never compared byte for byte (adopted with the ADR).

### 4. Budgets and failure classes

- The existing bounds apply unchanged: `--robot-timeout` (default 120 s), 2 GB of memory, 256 processes, 2 CPUs.
  Reasoning may need more than conversion does; raising a default is a separate decision and needs a measurement on the
  corpus (`docs/validation/`), not a guess.
- **One budget for the whole check** (maintainer, 2026-12-26, question 6): every container the check starts (the
  profile run and the reasoner run, and the `robot --version` run as a consequence), and the label read (question 9b),
  count against one `--robot-timeout`, so the
  precondition cannot double the time a user asked for. Exceeding it is `failed` (timeout).
- A pass is never inferred from exit status or silence alone. It is built from two positive records, both read back and
  parsed by the adapter: the profile report that accepts the input (`[Ontology and imports closure in profile]`, measured
  above) and the reasoned ontology that `reason --output` writes to a writable output mount, as `robot_convert` already
  does. Both runs load the same graph (section 6), each must exit 0 inside the budget, and the reasoner run must print
  nothing. The written ontology is also the classification the dependent rules of section 6 consume.
- The two records are bound to one invocation and one set of input bytes (proposed in issue #370 from the PR #336
  review, adopted with the ADR; the maintainer's decision in #370 is the label disagreement of section 3), because a
  parseable file alone does not prove that this check produced it from this input. Each of these is a requirement of
  the adapter, checked by it, not a property of today's code that it relies on:
  1. **A fresh, empty output path for every container run.** Each run (the profile run and the reasoner run alike)
     writes to an output directory created for that run and checked to be empty before the container starts, so an
     ontology a previous run wrote can never be read back as this run's pass. A non-empty output directory before a run
     is `failed`. Today `robot_profile_issues` and `robot_convert` each create a private `tempfile.TemporaryDirectory`
     per call; `robot_convert` reuses its directory across its own retries (it reads the output only after an exit 0),
     so "per call" is not "per container run", and the adapter of SEM002 and SEM003 must not inherit that.
  2. **The accepting report is for the profile requested.** HermiT needs a report that accepts OWL 2 DL, ELK one that
     accepts OWL 2 EL. The adapter reads the profile from the report's own header (`OWL 2 DL Profile Report:` or
     `OWL 2 EL Profile Report:`, recorded in the #177 fixtures for every case ROBOT loads), not from the command line it
     built; a report for another profile, accepting or not, is `failed`.
  3. **Both runs read the same immutable bytes.** Today the input directory is mounted read-only, but it is the user's
     directory: a file can change between the profile run and the reasoner run. So both runs read the materialised copy
     of section 6, which ontolint writes once into a directory of its own mounted read-only into both containers, and
     never the user's files. The adapter records the SHA-256 of the copy before the first run and again after the last;
     a difference is `failed`. A change to the user's file between the runs then has no effect on the verdict.
- #177's contract "a verdict only from a parsed report" is amended (adopted with the ADR) to "a verdict only from parsed
  ROBOT output (a report, the written ontology or a complete log message, as ADR 0001 section 4 defines)": a pass comes
  from the two parsed records above, and a finding from parsed log lines, because ROBOT writes no report file for an
  unsatisfiable class or an inconsistent ontology.
- Two things are reported, and kept apart. The **execution status** is the existing `ExecutionStatus` (`executed`,
  `unsupported`, `failed`; `skipped` when not requested), unchanged. The **semantic outcome** exists only when the status
  is `executed`: `pass`, or one or more findings of SEM002 or SEM003.
- A **complete adverse verdict** is a reasoner run that exits 1 and whose whole output (stdout and stderr, after dropping
  the timestamp and logger prefix) is exactly one of:
  - SEM002: the single line `The ontology is inconsistent.` followed by ROBOT's fixed `TIP:` text, and nothing else;
  - SEM003: one line `There are N unsatisfiable classes in the ontology.` followed by exactly N lines
    `unsatisfiable: IRI`, each IRI distinct and absolute, and nothing else.

  Measured: both messages go to stdout at ERROR level from `org.obolibrary.robot.ReasonerHelper`, with nothing on stderr
  and no stack trace. No routine output is allowed today, because none was observed: a line that is not part of the
  message is grounds for `failed`. A line seen in the #177 fixtures may be added to an allow-list that lives with the
  parser and its pinned ROBOT version, each entry with the fixture that shows it.
- The outcomes are applied in this order, the first match wins. Any evidence of an incomplete run outranks a semantic
  message, so a recognised message never rescues a crashed or truncated run:

  | Order | Condition | Status | Outcome |
  |---|---|---|---|
  | 1 | Docker or the requested reasoner is not available | `unsupported` (`unsupported_kind`: `environment`) | none |
  | 2 | the one budget of the check exceeded | `failed` (timeout) | none |
  | 3 | evidence of an abnormal end: image missing, an exit other than 0 or 1, a Java exception, a stack trace or `OutOfMemoryError` on either stream, even next to a known message | `failed` | none |
  | 4 | the image's provenance does not agree with the parser (section 3: labels absent, labels and `robot --version` disagree, both name a version other than the pinned one, or the jar SHA-256 label is not the pinned one); the reason names the values read | `failed` | none |
  | 5 | the binding of the runs is broken: an output directory not empty before a run, or the SHA-256 of the input copy after the last run differs from the one recorded before the first (points 1 and 3 above) | `failed` | none |
  | 6 | the input cannot be loaded: `INVALID ONTOLOGY FILE`, `UnloadableImportException` | `failed` | none |
  | 7 | profile run exits 1 with a report for the requested profile that says `NOT in profile` and lists violations | `unsupported` (`unsupported_kind`: `input`) | none |
  | 8 | profile run gives anything but exit 0 with the accepting report for the requested profile (`OWL 2 DL Profile Report: [Ontology and imports closure in profile]` for HermiT, `OWL 2 EL Profile Report: ...` for ELK; point 2 above) | `failed` | none |
  | 9 | reasoner run is a complete adverse verdict (above) | `executed` | SEM002 or SEM003 findings |
  | 10 | reasoner run exits 0, prints nothing, and the ontology it wrote to its fresh output path is read back and parsed | `executed` | `pass` |
  | 11 | anything else: an unknown message, an incomplete or miscounted class list, a known message with extra lines, exit 0 with output or without the written ontology | `failed` | none |

  Rows 4 and 5 come before every semantic row because they say the evidence is not this check's: a verdict read from
  an unverified binary, an earlier run or other bytes is not one. Rows 7 and 8 decide on the profile run, which runs
  before the reasoner; a finding from a reasoner run on input the profile run rejected is not reported, even an
  inconsistency ELK finds in the EL part of a non-EL file (observation 2), to keep one rule: a verdict is only about
  input inside the profile. Row 6 keeps `UnloadableImportException` although the copy of section 6 declares no import:
  if it appears anyway, the run did not load the graph it was given (consequence of question 4).
- Two kinds of `unsupported` are kept apart in the report, because they differ in what the user can do: the environment
  cannot run the check (row 1, fix the environment) and the input is outside the reasoner's profile (row 7, change the
  input or the reasoner) (adopted with the ADR). The report records them as `unsupported_kind`, `environment` or
  `input` (SARIF `ontolintUnsupportedKind`), which exists on `main` since #372; only the `input` kind waits for this
  adapter.
- **A run that asked for a reasoner fails when the check gives no verdict** (maintainer, 2026-12-26, question 3):
  `unsupported` of either kind and `failed`, a timeout included, are gated alike and exit 2 for a requested rule, as
  every requested rule that is `unsupported` or `failed` does today. The same request therefore never gates differently
  by deployment.
- Reasoner choice (section 1), the gating of the outcomes and the budget are three separate decisions; the table fixes
  only the precedence between outcomes.

### 5. Profile compliance and consistency stay apart

SEM001 says whether the file is inside a profile. SEM002 and SEM003 say what a reasoner concludes. They are separate rules
with separate switches (`--owl-profile`, `--reasoner`), and one never implies the other (adopted with the ADR).

**The profile run inside a SEM002 or SEM003 check does not report SEM001** (maintainer, 2026-12-26, question 9a,
revised the same day: the first answer, report SEM001, conflicts with SEM001's contract on input graph, profile,
trigger and provenance; see section 7). That run reads the materialised copy without imports, where SEM001 reads the
original file with the imports ROBOT resolves beside it (measured: `import-el-outside-root.ttl` is rejected for EL as
given and accepted as a copy); its profile is the reasoner's (DL or EL), not the user's `--owl-profile`; it runs
without `--owl-profile`, under which SEM001 is `skipped`; and it refuses an image SEM001 accepts (section 3). Its
rejection is reported as SEM002 or SEM003 `unsupported` (`unsupported_kind`: `input`), with the profile report in its
detail. SEM001's contract, trigger and fingerprints are unchanged, and a SEM001 the user excluded (`--ignore`, a
`--select` without it, `ignored_rules`) stays excluded.

The README
already says the two are separate questions; when `--reasoner` ships, it also says, in one sentence, that a file can be
inside OWL 2 DL and inconsistent, and consistent and outside DL.

### 6. Scope of reasoning, and what COMP016, COMP017 and ALIGN010 may expect

**The single file given, as a materialised copy without its imports** (maintainer, 2026-12-26, question 4, "Option F"):
bounded cost and provenance. It misses axioms from imports, so unsatisfiability caused by an import is not seen and a
"pass" holds for the file alone, and says so. Evidence (#348): on the original files, 4 of 21 fail to load for a declared
import; the copy removes those load failures, not the declaration violations.

A mount and `--network none` do not make a run single-file: a resolvable import is loaded, and an unresolvable one fails
the run (both measured above, and committed as fixtures). So:

- **A materialisation step is required.** ontolint writes a copy of the input with its `owl:imports` declarations
  removed, once, to a directory of its own mounted read-only into both containers (section 4, point 3), and runs both
  `validate-profile` and `reason` on that copy, never on the original. Running on the original is not this scope: it
  reasons over whatever the catalogue resolves, or fails. The fixtures show the step on four roots (#371):
  `scripts/robot_fixtures.py` writes the copy from the committed original (its triples without `owl:imports`, as sorted
  N-Triples) into a directory that holds only the copy, mounted read-only, runs the four commands on it, each with a
  fresh output directory, and checks that the copy's SHA-256 after the last run is the one taken when it was written. On
  every copy both profile runs accept and HermiT and ELK exit 0 silently, writing the reasoned ontology. On the originals
  the same commands fail (`import-unresolvable.ttl`, `import-remote.ttl`), or HermiT and ELK report `The ontology is
  inconsistent` (`import-inconsistent-root.ttl`), or the EL profile run rejects the root
  (`import-el-outside-root.ttl`) for an axiom of its import, while ELK on the
  same root, with the import loaded, exits 0 silently and writes its output (observation 2 on the closure).
  The same original file therefore gets two verdicts, one per scope; this ADR adopts the copy's. The copy in the fixtures
  is made by the fixture script, a stand-in: ontolint has no materialisation step yet.
- **What the report records**, for each SEM002 or SEM003 verdict: the input path and the SHA-256 of its bytes, the
  SHA-256 of the materialised copy and the import IRIs it dropped (an empty list when there were none). The copy's
  SHA-256 is taken before the first run and checked after the last (section 4, point 3). The profile report names
  "Ontology and imports closure", so it covers the same graph when both runs read the same file. No code records these
  report fields yet. For each materialised root the fixtures record what the report would carry, recomputed by an
  offline test from the committed file: the SHA-256 of the original, the SHA-256 of the copy and the dropped import IRIs.

Dependent rules (COMP016, COMP017, ALIGN010) may expect only what this contract provides: a classified (inferred)
hierarchy of the file alone, the ontology `reason --output` writes, and no explanation output and no incremental
reasoning. They consume it only when the status is `executed` and the outcome is `pass`, which means the file without its
imports is consistent and has no unsatisfiable class. Every other case gives them no classification, and they report
themselves `unsupported`, never an empty hierarchy: status `unsupported` (either kind) or `failed`, the check not
requested, a SEM002 finding (an inconsistent ontology has no usable classification), and a SEM003 finding. For SEM003 this
is measured, not chosen: ROBOT exits 1 and writes no output ontology when a class is unsatisfiable, so a consistent
ontology with an unsatisfiable class yields no classification for any rule. Getting one anyway (for instance by removing
the unsatisfiable classes first) would be a new option, with its own fixture. Each dependent rule states its own need
when its gate is opened.

### 7. SEM001 is not bound

SEM001 (`--owl-profile`) runs the same image and the same `validate-profile` command, but this ADR does not change it
(the scope of its acceptance, not a maintainer answer). On `main` (2026-12-26) it differs from sections 3, 4 and 6 in
four ways:

1. It gives its verdict whatever the image labels say: an image without labels is recorded `unknown` and the verdict and
   exit code stand (`engine._ran_in`, `docs/rules/sem.md`, `tests/test_robot_image.py`). Measured on an
   `ontolint-robot:1.9.11` built before #373: SEM001 executed, one finding, exit 1, `robot_version: unknown`.
2. It never runs `robot --version`, so it cannot see a disagreement or a version other than the pinned one.
3. It runs on the original file with its directory mounted, so ROBOT loads the imports a `catalog-v001.xml` beside it
   resolves, and fails (TOOL001) on one it cannot. Measured: `--owl-profile EL` on `import-el-outside-root.ttl` reports
   the `ObjectUnionOf` axiom of the imported `el-part`. `docs/rules/sem.md` says so since the change that accepted
   this ADR; it said before that SEM001 did not judge an `owl:imports` closure.
4. It trusts exit 0 without reading the accepting line or the profile header (section 4, point 2).

SEM001 is left out because its contract is released behaviour that users gate on: applying 1 and 2 would turn runs that
pass today into exit 2 for every user whose image predates #373, which needs its own decision and release note. Whether
SEM001 adopts any of the four is a separate decision, not part of this acceptance. So the same unlabelled image is
accepted by SEM001 and refused by SEM002 and SEM003 on purpose: SEM001 shipped accepting any image and users rely on it,
while SEM002 and SEM003 have no users yet, so the strict rule takes no passing run from anyone. The two would agree only
after that separate decision.

## Rejected options

Kept so that a later reader does not reopen them without new evidence:

- **ELK only, or ELK as the default** (question 1): its EL gate accepts 2 of 21 corpus files and neither closure, so most
  real ontologies would get no verdict.
- **Automatic fallback** between reasoners, or between scopes: either would change the guarantee silently.
- **Publishing a digest-pinned registry image** (question 2): an image for ontolint to publish, sign and keep in step with
  the Dockerfile, for a build that each job already does.
- **Passing a run whose reasoner check ends `unsupported` or `failed`** (question 3): a request for a check would pass
  without the check, and the same request would gate differently by deployment.
- **The import closure, "Option C"** (question 4): cost and provenance grow with the closure, a missing or changed
  import changes the verdict, and reading it from ontolint's own bytes needs a materialised closure and a catalogue over
  it, new work that `robot_convert`'s stub catalogue does not do. Its report could not list the documents loaded from
  ROBOT's output either: ROBOT prints nothing about what it loaded when it succeeds.
- **A findings-only mode** that skips the profile run (question 5, issue #369): it has no status for a file with no
  finding, and its findings are about input no run checked against the profile.
- **Reporting an ELK finding on input the EL profile run rejects**: excluded by the maintainer's decision of #369 (a
  semantic outcome counts only when the profile run accepted the input; section 1). The observation it would rest on is
  not reproduced (#445).
- **One timeout per container** (question 6): simpler, but lets a check take a multiple of the time the user asked for.
- **Recording the provenance and giving the verdict anyway** when the labels disagree with `robot --version` (issue #370),
  name a version other than the pinned one (question 7a) or are absent (question 7b): the parser is not written for that
  binary. Deciding absent labels "with question 2" is superseded by the answer to 7b.

## Acceptance table (normative)

**This table is the definition of done for an adapter that does not exist yet; it is not evidence that anything passes
it.** It is normative (adopted with the ADR): the SEM002 and SEM003 adapter is not done until every row is a test that
gives the expected status and outcome. No row is tested today at the adapter, record or command-line level. What is
recorded today is only ROBOT's own behaviour on the fixtures (#177, #371), cited in a row where it exists. The table was
non-normative while the options it depended on were open; they are now chosen. It does not fix message wording or
severity.

The status column is the execution status of section 4; the outcome column is filled only when the status is `executed`.
"HermiT" rows hold for ELK too when the input is inside EL. Every row whose status is `unsupported` or `failed` also exits
2 when the rule was requested (question 3).

| Case | Reasoner | Expected status | Expected outcome |
|---|---|---|---|
| unsatisfiable class in a consistent ontology (`unsatisfiable.ttl`) | HermiT; ELK on an EL file | `executed` | SEM003, one finding per class; no classification |
| inconsistent ontology (`inconsistent.ttl`) | HermiT; ELK on an EL file | `executed` | SEM002, one finding (read from the message, not the exit code) |
| consistent and coherent, in the profile (`consistent-dl.ttl`) | HermiT; ELK on an EL file | `executed` | `pass`; classification available |
| input outside EL (`el-outside.ttl`: the EL profile run rejects it, ELK exits 0 silently; the 2026-11-29 finding on similar input is not reproduced, #445) | ELK | `unsupported` (`unsupported_kind`: `input`), row 7 before rows 9 and 10 | none |
| input outside OWL 2 DL (`owl-full.ttl`: reasoner exits 0, silent) | any | `unsupported` (`unsupported_kind`: `input`), row 7 before row 10: never `pass` | none |
| a known SEM002 or SEM003 message with a stack trace, an extra line or a miscounted class list | any | `failed` | none |
| a root that declares imports (`import-inconsistent-root.ttl`, `import-unresolvable.ttl`, `import-remote.ttl`, `import-el-outside-root.ttl`): the check runs on the materialised copy. Expected, to verify when the adapter exists; recorded today: ROBOT on the fixture script's copy (the `materialised` entries of `expected.json`): both profile runs accept, HermiT and ELK exit 0 with an empty log and write their output | any | `executed` (expected) | `pass` for the file alone, naming the dropped import IRIs and the copy's SHA-256 (expected) |
| Docker absent | any | `unsupported` (`unsupported_kind`: `environment`) | none |
| image missing | any | `failed` | none |
| malformed input (`malformed.ttl`, `truncated.ttl`) | any | `failed` | none |
| Java process crashed (killed, non-zero, no message) | any | `failed` | none |
| timeout: one run alone exceeds `--robot-timeout` | any | `failed` (timeout) | none |
| timeout: the runs of one check together exceed `--robot-timeout`, though each alone is within it (question 6) | any | `failed` (timeout) | none |
| timeout: the label read (`docker image inspect`) takes the rest of the budget, so the runs after it exceed `--robot-timeout` (question 9b) | any | `failed` (timeout) | none |
| unknown ROBOT message with a non-zero exit | any | `failed` | none |
| fake runner: the reasoner run exits 0, prints nothing and writes nothing, while a valid ontology from an earlier run sits in the output path it is given (#370, point 1) | any | `failed` (row 5 when the earlier ontology is in the path before the run; row 11 when the run's fresh path holds nothing), never `pass` | none |
| fake runner: the profile run exits 0 with a report accepting another profile than the one requested (an EL report for HermiT, a DL report for ELK) (#370, point 2) | HermiT; ELK | `failed` (row 8) | none |
| fake runner: the user's file is changed between the profile run and the reasoner run (#370, point 3) | any | as for the unchanged input: no run reads the user's file | as for the unchanged input |
| fake runner: the input copy ontolint wrote is changed between the two runs (#370, point 3) | any | `failed` (row 5) | none |
| fake image: the labels say one ROBOT version and `robot --version` prints another (#370) | any | `failed` (row 4), the reason naming both values | none |
| fake image: labels and `robot --version` agree on a version other than the pinned one (question 7a) | any | `failed` (row 4), the reason naming it and the pinned version | none |
| fake image: no provenance labels, each read `unknown` (question 7b); and one label only | any | `failed` (row 4) | none |
| fake image: version label the pinned one, jar SHA-256 label not the Dockerfile's `ROBOT_SHA256` (question 8) | any | `failed` (row 4), the reason naming both SHA-256 values | none |

The `fake runner` and `fake image` rows test the adapter, not ROBOT: no ROBOT release behaves that way on demand, so
they replace the container run with a stand-in that does, as do the crash and timeout rows. What #177 committed
(`tests/fixtures/robot`, `tests/test_robot_reasoner_fixtures.py`) records what ROBOT itself prints for each input and
defines no verdict, so it holds only the part of these rows that is ROBOT's behaviour, including that every profile
report names its profile in its header, which is what makes point 2 checkable.

Each row is tested at three levels: the adapter result, the execution record (`status`, reason and outcome in the JSON
report) and the command line (exit code and text). The raw ROBOT logs for semantic failures contain timestamps, so the
tests compare parsed verdicts, not log bytes.

## Consequences

- No reasoning is run by default; SEM rules are opt-in, as SEM001 is.
- Every SEM002 or SEM003 check runs three containers within one budget, `robot --version`, the profile run and the
  reasoner run: about a second more per file on the corpus for the profile run (#348), plus one JVM start. A file the
  profile run rejects gets no finding and no pass, only `unsupported` (`unsupported_kind`: `input`); one it cannot load is `failed`; both exit 2
  when requested. With HermiT on the files as given (#348), 8 of the 21 single files and both closures are `unsupported`.
  Expectation, not measured: the 4 that failed to load for an import load as materialised copies; how they then fare
  is unknown until the adapter (or a census on copies) runs on them.
- Reasoning needs Docker and an image built from `docker/robot/Dockerfile` at the pinned version, labels included.
  Without Docker the rule is `unsupported` and a run that asked for it exits 2; with an older or foreign image it is
  `failed`, also exit 2.
- ROBOT is pinned by checksum, so an upgrade is one reviewed change to the Dockerfile together with the parser, its
  pinned version and its fixtures.
- The cost is a second adapter next to the first, with the same isolation, so the container arguments should be shared
  (one `docker run` builder) when SEM002 is implemented.

## Risks and limits

- The messages are parsed from ROBOT's log. A reworded message makes the rule `failed`, not wrong; the weekly validation
  job (which builds the image) is where that shows first.
- The first observations above were made on a dozen small files. The corpus measurements (#348) are one host, one image,
  three repeats and a sampled memory figure; they show the budget has room on EMMO and CCO, not that it has on every
  ontology. The census runs on the files as given, not on materialised copies.
- HermiT cannot reason over some very large ontologies in 2 GB. The outcome is then a timeout or an out-of-memory exit,
  both `failed`.
- A pass is about the file without its imports. A user who reads it as a verdict on the import closure is misled; the
  report names the dropped imports so that it says what it covers.

## Open questions

None remain: every question this ADR put is answered (questions 1 to 9b, sections 1 to 6).
