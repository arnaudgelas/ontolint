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

**Profile precondition (author recommendation, supported by measurement):** HermiT and ELK exit 0 and print nothing on an
OWL Full file, so a pass is only meaningful if `robot validate-profile --profile DL` (or `EL` for ELK) accepted the input
first. Without that run, input outside OWL 2 DL can only be reported as a pass. The cost is a second container run per
file, not yet measured on a corpus. The alternative, running no profile check and documenting that a pass is not valid for
Full input, is cheaper and unsafe. This is a recommendation, not a decision.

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
  reports can be compared. The baseline identity of a finding stays the rule and its subject (the class IRI, or none for
  inconsistency); the reasoner is not part of it.
- Findings are sorted by IRI. ROBOT's own order is not trusted.
- A reasoner result that depends on time or on a random seed is a failure of this requirement and is reported as `failed`.
  (Neither HermiT nor ELK is known to be nondeterministic; the fixtures below must show it, over repeated runs.)

### 4. Budgets and failure classes (proposed; open: question 3)

- Proposed: the existing bounds apply unchanged: `--robot-timeout` (default 120 s), 2 GB of memory, 256 processes, 2 CPUs.
  Reasoning may need more than conversion does; raising a default is a separate decision and needs a measurement on the
  corpus (`docs/validation/`), not a guess.
- Proposed: exactly four outcomes, each computed from a parsed report:
  - **verdict:** ROBOT printed one of the two known problem messages (SEM002 or SEM003), or exited 0 with a reasoner
    that is complete for the input (HermiT on DL; ELK on EL). A verdict is a finding or a pass.
  - **`unsupported`:** the input is outside the reasoner's profile, the reasoner is not available, or Docker is absent.
    Reported, not a pass. Whether it gates the exit status is open question 3: options are to fail the run (as
    `--owl-profile` does, which cannot hide a missing check) or to report it and let the run pass (which can hide that
    nothing was checked).
  - **`failed`:** malformed input, a crashed Java process, an unrecognised message with a non-zero exit, or a missing
    image. TOOL001, exit 2.
  - **`failed` (timeout):** the budget was exceeded.
- Proposed: a zero exit with empty output is a pass only if the profile precondition of section 1 is adopted and held; ROBOT prints nothing on
  success, so the adapter must not read silence as success on its own.
- Proposed: anything not matching a known message is `failed`. A new ROBOT wording therefore fails loudly instead of passing.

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

The author leans to Option F for a first implementation because its cost can be bounded, but this is not a decision.
Dependent rules (COMP016, COMP017, ALIGN010) may expect only what the adopted contract provides: a classified (inferred)
hierarchy as ROBOT writes it, and no explanation output and no incremental reasoning. Each states its own need when its
gate is opened.

## Acceptance table (non-normative)

This table is a draft, not a contract and not evidence. It is non-normative until fixtures exist (#177) and a parser
contract for ROBOT's messages is written and accepted. Rows that depend on an open option say so. Each row is intended to
become a fixture; "expected" is the outcome the adapter would produce if the options above were adopted.

| Case | Reasoner | Expected rule | Expected status |
|---|---|---|---|
| unsatisfiable class in a consistent ontology | HermiT; ELK on an EL file | SEM003, one finding per class | verdict |
| inconsistent ontology | HermiT; ELK on an EL file | SEM002, one finding | verdict (read from the message, not the exit code) |
| consistent and coherent, in the profile | HermiT; ELK on an EL file | none | verdict (pass) |
| input outside the reasoner's profile (ELK with `owl:unionOf`) | ELK | none | `unsupported` |
| input outside OWL 2 DL (reasoner exits 0, silent; measured) | any | none | `unsupported`, if the profile precondition is adopted |
| malformed input | any | none | `failed` |
| Java process crashed (killed, non-zero, no message) | any | none | `failed` |
| timeout | any | none | `failed` |
| unknown ROBOT message with a non-zero exit | any | none | `failed` |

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
- The observations above were measured on seven small files, not on a corpus. How long reasoning takes on EMMO or CCO is
  unknown and is the first measurement of #177, before any default is chosen, and the cost of the profile precondition is unmeasured as well.
- HermiT cannot reason over some very large ontologies in 2 GB. The outcome is then a timeout or an out-of-memory exit,
  both `failed`.

## Open questions for the maintainer

Each is open; the options are in the sections cited.

1. Default reasoner: HermiT, or ELK only first (section 1)?
2. Image distribution: publish a digest-pinned image, or keep building it in each CI job (section 2)?
3. Is `unsupported` allowed to pass a run, or must a run that asked for a reasoner fail on it (section 4)?
4. Scope: single file or import closure (section 6)?
5. Is the profile precondition adopted, given its extra container run (section 1)?
