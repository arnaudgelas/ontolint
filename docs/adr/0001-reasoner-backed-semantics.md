# ADR 0001: Reasoner-backed semantics (SEM\*)

- **Status:** Proposed (issue #176). It becomes Accepted when the maintainer says so; nothing below is implemented by it.
- **Decides:** which reasoners and profiles, who owns the container image, what a report records, the budgets and failure
  classes, the separation of profile and consistency checks, and what COMP016, COMP017 and ALIGN010 may expect.
- **Does not decide:** the wording, severity or category of SEM002 to SEM007 (each gets its own specification when it is
  implemented), or any other decision gate (#33 and the rest stay closed to work, as #35 says).

## Context

What exists today (0.18.1), and nothing more:

- `docker/robot/Dockerfile`: ROBOT 1.9.11 on a distroless Java 21 image, `robot.jar` fetched by URL and checked against a
  SHA-256 in the file. The image is built locally or by the workflow (`ontolint-robot:1.9.11`); ontolint publishes none.
- `ontolint.adapters.robot`: `robot_profile_issues` (SEM001, `--owl-profile`) and `robot_convert` (`--convert-with-robot`).
  Both run `docker run --rm --network none --memory 2g --pids-limit 256 --cpus 2 --cap-drop ALL
  --security-opt no-new-privileges`, with the input directory mounted read-only, and map every outcome other than a
  parsed report to a failure (`ProfileCheckFailed`, `ConversionFailed`, TOOL001, exit 2). This is the contract of the
  0.10.2 fix of SEM001, which had read ROBOT's exit status as a verdict.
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

The commands are `docker run --rm --network none -v DIR:/w:ro ontolint-robot:1.9.11 reason --input /w/F.ttl --reasoner R`
and `validate-profile --profile DL --input /w/F.ttl`. The input files are not committed yet; #177 commits them as fixtures,
and until then this table is an observation, not evidence the acceptance table can cite.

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

- **HermiT** is the reasoner for SEM002 and SEM003 on OWL 2 DL input. **ELK** is allowed only on an input that
  `robot validate-profile --profile EL` accepts (SEM001's machinery); on any other input ELK is not run and the rule is
  `unsupported`, never "consistent" and never "no finding". A reasoner is chosen by the user (`--reasoner`, default
  HermiT); there is no automatic fallback from one to the other, because the two give different completeness.
- Input outside OWL 2 DL (a `Full` ontology) is `unsupported` for every reasoner. The adapter must establish this itself,
  by running `robot validate-profile --profile DL` (or `EL` for ELK) first: the reasoners do not report it (measured
  above). The profile check is therefore a precondition of every pass, and costs a second container run.
- Whelk, JFact, EMR and Structural, which ROBOT ships, are not supported until someone needs them and a fixture says what
  they return.

### 2. Who owns the image

- ontolint owns `docker/robot/Dockerfile`; the supported image is the one it builds, `ontolint-robot:<ROBOT version>`.
  It publishes no image, so a user or a CI job builds it (as `corpus.yml` and `validation.yml` do).
- The ROBOT version is the one in the Dockerfile and the report names it. The image digest is recorded when the user
  passes a digest-pinned `--robot-image`; ontolint does not invent one for a locally built tag.
- A local Java is not supported. It would drop the isolation of the container (no network, bounded memory, no
  capabilities), and a second way to run the reasoner is a second set of results to keep equal.

### 3. Reproducibility

- Every SEM verdict records, in the report, the reasoner name, the ROBOT version and the image reference, so that two
  reports can be compared. The baseline identity of a finding stays the rule and its subject (the class IRI, or none for
  inconsistency); the reasoner is not part of it.
- Findings are sorted by IRI. ROBOT's own order is not trusted.
- A reasoner result that depends on time or on a random seed is a failure of this requirement and is reported as `failed`.
  (Neither HermiT nor ELK is known to be nondeterministic; the fixtures below must show it, over repeated runs.)

### 4. Budgets and failure classes

- The existing bounds apply unchanged: `--robot-timeout` (default 120 s), 2 GB of memory, 256 processes, 2 CPUs.
  Reasoning may need more than conversion does; raising a default is a separate decision and needs a measurement on the
  corpus (`docs/validation/`), not a guess.
- Exactly four outcomes, and each is computed from a parsed report:
  - **verdict:** ROBOT printed one of the two known problem messages (SEM002 or SEM003), or exited 0 with a reasoner
    that is complete for the input (HermiT on DL; ELK on EL). A verdict is a finding or a pass.
  - **`unsupported`:** the input is outside the reasoner's profile, the reasoner is not available, or Docker is absent.
    Reported, not a pass; whether it gates the exit status is open question 3.
  - **`failed`:** malformed input, a crashed Java process, an unrecognised message with a non-zero exit, or a missing
    image. TOOL001, exit 2.
  - **`failed` (timeout):** the budget was exceeded.
- A zero exit with empty output is a pass only after the profile precondition of section 1 held; ROBOT prints nothing on
  success, so the adapter must not read silence as success on its own.
- Anything not matching a known message is `failed`. A new ROBOT wording therefore fails loudly instead of passing.

### 5. Profile compliance and consistency stay apart

SEM001 says whether the file is inside a profile. SEM002 and SEM003 say what a reasoner concludes. They are separate rules
with separate switches (`--owl-profile`, `--reasoner`); one never implies the other. The README must say it in one sentence:
a file can be inside OWL 2 DL and inconsistent, and consistent and outside DL.

### 6. What COMP016, COMP017 and ALIGN010 may expect

They may expect the adapter contract of section 4 and a classified (inferred) hierarchy as ROBOT writes it, and nothing
else: no explanation output, no import-closure reasoning (the adapter reasons over the file it is given, as SEM001
does), no incremental reasoning. Each of them states its own need when its gate is opened.

## Acceptance table

Each row becomes a fixture in #177; "expected" is the outcome the adapter must produce.

| Case | Reasoner | Expected rule | Expected status |
|---|---|---|---|
| unsatisfiable class in a consistent ontology | HermiT; ELK on an EL file | SEM003, one finding per class | verdict |
| inconsistent ontology | HermiT; ELK on an EL file | SEM002, one finding | verdict (read from the message, not the exit code) |
| consistent and coherent, in the profile | HermiT; ELK on an EL file | none | verdict (pass) |
| input outside the reasoner's profile (ELK with `owl:unionOf`) | ELK | none | `unsupported` |
| input outside OWL 2 DL (reasoner exits 0, silent; measured) | any | none | `unsupported`, from the profile precondition |
| malformed input | any | none | `failed` |
| Java process crashed (killed, non-zero, no message) | any | none | `failed` |
| timeout | any | none | `failed` |
| unknown ROBOT message with a non-zero exit | any | none | `failed` |

## Consequences

- No reasoning is run by default; SEM rules are opt-in, as SEM001 is.
- Reasoning needs Docker. Without it the rule is `unsupported`, and a run that asked for it cannot pass (the existing
  rule for `--owl-profile`).
- ROBOT is pinned by checksum, so an upgrade is one reviewed change to the Dockerfile together with the parser and its
  fixtures.
- The cost is a second adapter next to the first, with the same isolation, so the container arguments should be shared
  (one `docker run` builder) when SEM002 is implemented.

## Risks and limits

- The messages are parsed from ROBOT's log. A reworded message makes the rule `failed`, not wrong; the weekly validation
  job (which builds the image) is where that shows first.
- The observations above were measured on seven small files, not on a corpus. How long reasoning takes on EMMO or CCO is
  unknown and is the first measurement of #177, before any default is chosen.
- HermiT cannot reason over some very large ontologies in 2 GB. The outcome is then a timeout or an out-of-memory exit,
  both `failed`.

## Open questions for the maintainer

1. Is HermiT the right default, or should the first supported reasoner be ELK only (cheaper, EL ontologies such as many
   OBO ones, and the profile check already exists)?
2. Should ontolint publish a digest-pinned image, or keep building it in each CI job?
3. Is `unsupported` allowed to pass a run, or must a run that asked for a reasoner fail on it (as `--owl-profile` does)?
4. May the ontology reasoned over be the import closure, with the cost that implies, or the single file only (this
   ADR's choice)?
