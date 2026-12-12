# SHACL and OWL profile validation

Use SHACL to validate data against shapes. Use ROBOT to check whether an ontology conforms to an OWL profile. The built-in rules also lint ontology and shape authoring conventions.

## Lint a shapes graph

Supply the shapes with `--shapes` so the shape-quality rules can see them. Select `SHQ` if you only want these checks.

```bash
ontolint data.ttl --shapes shapes.ttl --select SHQ
```

## Optional SHACL validation

Pass a shapes graph with `--shapes` to enable pySHACL validation:

```bash
ontolint ontology.ttl --shapes shapes.ttl
```

The integration meta-validates the shapes graph once (ontolint calls pySHACL's `meta_validate`, then
`validate` with `meta_shacl=False`), with `advanced=True`, `inference="none"` and the
network disabled (see [input safety](input-safety.md)). Newer SHACL draft
features are not guaranteed to be supported. ontolint supports pySHACL `>=0.40.2,<0.41` (the declared range): the meta-validation calls
`pyshacl.entrypoints.meta_validate`, which is not pySHACL's public API, so a new pySHACL series is
adopted by raising the bound after the tests, including the canaries, pass on it. Shapes can make validation run for a long time;
`--max-validation-seconds` (or `max_validation_seconds` in the policy) stops it, and `SHACL001`
then fails (exit `2`).

A shapes graph that breaks SHACL-SHACL (SHACL's own shapes for shapes graphs: a property shape
without `sh:path`, a non-IRI `sh:targetClass`, a `sh:minCount` that is not an `xsd:integer`, ...) is
refused before any data is validated, so `SHACL001` has no verdict: it is `failed` and the
run exits `2`, as for any rule run without a verdict. The rule-execution line says only
`the shapes graph does not conform to SHACL-SHACL`; stderr has the `TOOL001` line and, under it, one
line per MetaSHACL result (`<shape>: <path>: <message>`, at most 20 then a count, each cut at 300
characters, userinfo masked, control characters escaped), once. A line ends with `(SHQ023)`, `(SHQ008)`,
`(SHQ014)` or `(SHQ022)` when that rule reports the same defect, so
`--select SHQ,SHACL` shows the finding that names it; the other defects, which no SHQ rule
reports (`sh:uniqueLang` on a node shape), have no pointer, and neither
has a typed `sh:NodeShape` with `sh:path`, which SHACL-SHACL accepts and pySHACL then refuses with its
own load error. JSON and SARIF keep the same lines as `results` of the execution
(`executions[].results`, `toolExecutionNotifications[].properties.results`), present only when there are
some; the text summary and the Markdown summary show the one line. Fix the shapes graph and run again.

When a [W3C PROF](https://www.w3.org/TR/dx-prof/) profile names the shapes (`prof:hasResource [
prof:hasRole role:validator ; prof:hasArtifact <…/validator> ]`), let the profile say which:

```bash
ontolint ontology.ttl --shapes-from-profile profile.ttl
```

Each SHACL validator of the profile (a descriptor whose `dct:conformsTo` names SHACL, or nothing)
is found offline, in this order: the catalog next to the profile or `--catalog`, `--import-dir` by
ontology or version IRI, or a file beside the profile named after the IRI's last path segment
(`…/validator` → `validator.ttl`). It must lie inside the import root (`SEC009`). Several
validators are merged; a validator of another standard is passed over with a `TOOL007` note. A
profile that names no SHACL validator, or one with no local copy, fails the run (`TOOL001`, exit
`2`). `--shapes` and `--shapes-from-profile` are alternatives.

Each result the SHACL report lists (`sh:result`) becomes a `SHACL001` finding at its own severity,
which for an `sh:node` violation is the referencing shape's:
`sh:Violation` is `error`, `sh:Warning` is `warning` and `sh:Info` is `info`, so
warnings-only data passes the default `--fail-on error`. A custom severity is
reported as `error` and named in the message. Blank-node shapes and focus nodes
are named by a content-stable identity, in the focus and in a finding's baseline identity alike,
so baselines keep matching across runs. A report that has a `sh:ValidationReport` node but no
result listed by one that is the object of no triple (never pySHACL's) gives one `error` on `(shapes)`,
"SHACL returned nonconformant without individual result nodes", and no finding from the typed
`sh:ValidationResult` nodes it holds; only a report with no `sh:ValidationReport` node at all falls back to those.

In JSON and SARIF, each `SHACL001` finding also carries every SHACL result property
listed below as `evidence` (`properties.evidence` in SARIF), so two violations of one shape on one node, which
share their message, still say which value or path to fix. Its keys are the SHACL names of the
result's properties, in this order, each present only when the report has it: `focusNode`,
`resultPath`, `value`, `sourceShape`, `sourceConstraintComponent`, `sourceConstraint` (SPARQL-based
constraints), `detail`, `resultMessage` (every message, sorted, without language tags) and
`resultSeverity` (the original IRI, also for a custom severity). SHACL-AF result annotations
(`sh:resultAnnotation` on a SPARQL-based constraint or constraint component; SHACL Advanced
Features, section 4 "Annotation Properties") are not implemented by pySHACL 0.40.2, so they appear
neither in its report nor in the evidence; a canary test fails when a pySHACL upgrade starts
writing them. An IRI is written as is, a blank
node by the same content-stable `_:` identity as a focus, and a literal as one N-Triples term
on one line (`"x"`, `"5"^^<http://www.w3.org/2001/XMLSchema#integer>`, `"chat"@fr`, with `\"`,
`\\`, `\n` and `\r` escaped), so a literal focus is `"x"` in the evidence but `x` in `focus`.
A path other than a single predicate is written in SPARQL property-path syntax (`^<p>`,
`<a>/<b>`, `<a>|<b>*`); a malformed, cyclic, or over-deep or over-large one is
`(malformed path)`. `detail` lists the nested results of a `sh:node` (or
similar) violation as evidence objects, sorted, at most 8 levels deep. A nested result explains
its parent (SHACL 3.5): it is part of the parent's evidence, not a finding of its own, although
pySHACL types it as a validation result too. Only a report that lists no result through
`sh:result` (never pySHACL's) has each typed result as a finding. Only the report node pySHACL
writes, the object of no triple, is read: pySHACL copies into its report every triple reachable
from a blank value, so data shaped like a report or a result adds no finding. A result nested
deeper than 8 levels is not copied: the evidence of the deepest result kept carries
`detailTruncated: "true"` (after `detail`, before `resultMessage`; absent everywhere else, and
absent when the only `sh:detail` left leads back to a result above it), so a reader knows a
cause was dropped. The top-level result still is a finding, and still fails the run. The
evidence copies each value in full, so a report with many results on long literals
grows accordingly.
Findings with the same message are ordered by their evidence, so the output no longer depends on
pySHACL's hash-seed-dependent result order. The message, focus, severity and fingerprint are
unchanged. A baseline identity is made of the source shape, constraint component, path, value and
SPARQL constraint, so a pySHACL upgrade that rewords its messages keeps results accepted. The
version 1 fingerprint (by message) still accepts a result, but only in place of an accepted one that
is gone: a new result whose message equals an accepted one's (another bad value of the same shape
on the same node) is reported while that one is still found, and a bad value replaced by another
with the same message stays accepted, as in 0.10. See [finding baselines](policy-and-baselines.md#finding-baselines).

Text prints part of the evidence after the `Fix:` line and any `In:` line: `Path:` (the
`resultPath`), `Value:` (the `value`, left out only for a node-level result, one without a path,
whose value is its focus) and, for each result nested in `detail`, in evidence order, a `Detail:`
line that reads like that result's own finding header (`<focus>: <messages> [shape: <source
shape>]`, the focus spelled as in the evidence, so a literal is `"x"`), followed by that result's
own lines two spaces further in, and `(further nested results omitted)` after the lines of a
result whose evidence is `detailTruncated`:

```text
[ERROR  ] SHACL001 https://example.test/a: Value does not conform to Shape <https://example.test/N>. See details for more information. [shape: https://example.test/Knows]
    Fix: Fix the supplied SHACL shapes or data, and inspect the SHACL report.
    Path: https://example.test/knows
    Value: https://example.test/b
    Detail: https://example.test/b: Value is not Literal with datatype xsd:integer [shape: https://example.test/Age]
      Path: https://example.test/age
      Value: "old"
    Detail: https://example.test/b: Less than 1 values on ex:b-><https://example.test/name> [shape: https://example.test/Name]
      Path: https://example.test/name
```

Each of these lines, and the focus and the message of every finding's header, is one line of
visible characters: control (a line break, the escape of a terminal sequence), format (bidi,
zero-width), surrogate, private-use and separator characters other than a space are written as
N-Triples escapes, `\uXXXX` or `\UXXXXXXXX`, so a lone surrogate in a value, a focus or a message
does not make the text report unwritable, and a message that quotes input (a `sh:message`, a
literal an `owl:imports` points to) cannot add a line that reads like a finding or reorder the
line. Ordinary text, accents, CJK and single emoji included, is printed as it is (a joiner
between the emoji of a sequence is a format character, so it is written as an escape). The escape is made when
the text is rendered: a finding's `message`, JSON, SARIF, the Markdown summary (which escapes on
its own), baselines and fingerprints keep the raw string. The other lines that quote input are
escaped the same way: a file's heading in a multi-file report, the `In:` line (module file, graph and
module names), the module names of `Findings by module:`, the rule-execution lines (the file name and
the detail, which can quote an exception) and the `TOOL001` lines on stderr (the file name and the
detail); JSON and SARIF keep their raw values. `Fix:` is trusted rule metadata and is printed as it is. The
other stderr diagnostics (`INPUT001` parse errors, configuration and policy errors, `SEC009`, `TOOL004`, `TOOL010`) quote
their input as it is for now. A literal value of an evidence line is still an N-Triples term that reads back as itself,
except a lone surrogate: it is not a valid RDF string, it is shown as its code unit, and an
escaped high and low surrogate side by side read back as one character. IRIs and messages are
printed bare, so a backslash in one (`\u001B` written literally in a JSON-LD IRI) reads like an
escape. Text shows neither a nested result's severity nor `sourceConstraint`, so two SPARQL
constraints of one shape whose results share path and value read alike in text; JSON tells them
apart. Fingerprints, baselines and exit codes do not depend on these lines.

The data graph of a TriG, N-Quads or JSON-LD dataset is the union of its graphs, as for every
other rule: SHACL defines the validation of one data graph, and a value typed in one graph and
referenced from another conforms to `sh:class`. A `SHACL001` finding names the graphs of its
focus node. See [datasets and named graphs](inputs.md#datasets-named-graphs). To validate each graph on its own, write each one to
its own file and lint the files together; each file is validated separately.

## OWL profile validation with ROBOT in Docker

Build the minimal project image once. Its final stage contains only the ROBOT
JAR and a non-root Java runtime:

```bash
docker build --tag ontolint-robot:1.9.11 docker/robot
ontolint ontology.ttl --owl-profile DL
```

The profile run mounts the ontology directory read-only, disables container
networking, drops Linux capabilities, and applies CPU, memory, process, and
timeout limits. The image build verifies the ROBOT JAR against a pinned
SHA-256. Supply a digest-pinned image with `--robot-image` in CI.

`SEM001` is reported only when ROBOT lists profile violations. Any other failure (a missing
image, a Docker, Java or permission error) is no verdict on the ontology: the rule is `failed`,
with ROBOT's output in its detail, and the run exits `2`, as for a timeout. A profile pass says
the ontology fits the profile; it does not say the ontology is consistent.

## Interpretation principles

1. RDF syntax validity and OWL logical consistency are different properties.
2. SHACL validation does not establish ontology-design quality.
3. Multiple RDFS domains or ranges are conjunctive, not alternative choices.
4. Under OWL's open-world assumption, missing evidence is not falsehood.
5. A subclass cycle is a review warning, not automatically an inconsistency.
6. `owl:allValuesFrom` does not imply the existence of a value.
7. A SKOS `broader` cycle is informational; it is not universally prohibited.
8. The linter never fetches URLs; it resolves `owl:imports` only to local files, and when [local import resolution](inputs.md#modular-ontologies-following-owlimports) is enabled.
9. Semantic OWL axioms are never auto-fixed because intent cannot be inferred
   reliably.
