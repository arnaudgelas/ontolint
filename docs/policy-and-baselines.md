# Policy and baselines

Use a JSON policy to decide which checks apply and how to gate them. Use a finding baseline to adopt that policy incrementally on an existing ontology.

## JSON policy


A JSON policy can supply a base IRI, label-language requirements, thresholds,
ignored rules, and severity overrides.

```json
{
  "base": "https://example.org/ont#",
  "languages": ["en"],
  "depth_limit": 10,
  "inheritance_limit": 5,
  "soup_limit": 15,
  "subclass_limit": 50,
  "ignored_rules": ["CLS002"],
  "severity_overrides": {"ONT003": "error", "OWL005": "info"},
  "required_annotations": {"class": ["http://www.w3.org/2004/02/skos/core#definition"]},
  "alignment_namespaces": ["http://purl.obolibrary.org/obo/"],
  "alignment_min_coverage": 0.5,
  "max_parse_seconds": 60,
  "max_validation_seconds": 120,
  "module_by": "namespace"
}
```

The optional keys switch rules on only when set: `required_annotations` maps a term kind
(`class`, `property`, `individual`, `concept`) to the predicates every owned term of that
kind must carry (`GOV016`); `alignment_namespaces` lists the namespaces mapping targets
must belong to (`ALIGN012`); `alignment_min_coverage` is the share of classes and
properties that must have a mapping (`ALIGN016`). `subclass_limit` (also `--subclass-limit`,
default 50) is the most direct subclasses a class may have before `CLS011` reports it.
Unknown keys are reported by `GOV020`,
and an unsupported `policy_version` rejects the file. `max_parse_seconds` (also
`--max-parse-seconds`) limits the time spent parsing one input and reports `SEC003`
when it is exceeded; it parses in a worker process, so leave it unset for the fastest
in-process load. `max_validation_seconds` (also `--max-validation-seconds`) does the same for
SHACL validation: past it the validation is stopped and `SHACL001` is `failed` (no finding,
`TOOL001` on stderr, exit `2`, as for a ROBOT timeout). It counts from the moment the worker
process has imported pySHACL, once per linted file, and includes handing the data and shapes
graphs to the worker. It has no effect without shapes. Neither key inherits the other.

The `metric_*` keys set the thresholds of `METRIC001`-`METRIC013`. Each is validated (an invalid
value is `TOOL001`, exit `2`) and has no flag or profile value;
[docs/metric-thresholds.md](https://github.com/arnaudgelas/ontolint/blob/main/docs/metric-thresholds.md)
lists every key with its default, the rationale and the offline measurements.

`quality_budgets` puts an explicit bound on a named measurement, for example
`{"unresolved_imports": {"maximum": 0}, "class_definition_coverage": {"minimum": 0.95}}`. There is no
default budget. A value strictly outside a bound (bounds are inclusive) is one `METRIC014` finding, an
error that `--baseline` accepts like any other; a budget on a measurement that could not be taken makes
the run exit `2`; an unknown name or a malformed bound is `GOV020`, exit `2`. A `delta` bound limits the change
against a quality baseline (`--quality-baseline`). A run whose selection drops `METRIC014` checks no budget and says so
with `TOOL002`; `"enforce_quality_budgets": true` makes that a failure (exit `2`) instead.
[docs/quality-budgets.md](https://github.com/arnaudgelas/ontolint/blob/main/docs/quality-budgets.md)
specifies it.

```bash
ontolint ontology.ttl --config policy.json --format sarif --output findings.sarif
```

## Finding baselines

Review the findings before recording them as accepted. Use the same input set, selection and policy when writing and applying a baseline.

```bash
ontolint ontology.ttl --profile ci --write-baseline baseline.json
ontolint ontology.ttl --profile ci --baseline baseline.json
```

Finding baselines record accepted diagnostics. [Quality baselines](quality.md) record measured values for comparing changes.

A baseline file (version 2) records every finding of the run twice. `fingerprints` lists the
version 1 hash of `(rule, focus, message)`, plus the report path in a multi-file run, exactly as
ontolint 0.10 wrote it. `identities` maps each report path to the finding's *identity*, a hash of
its rule, focus and subject. The subject is what the finding is about besides its focus: the
predicate, the other term, the literal, the language. It never includes the message, counts,
ratios or thresholds. `files` lists the report paths of the run. `--baseline` accepts a finding
when its identity is recorded for its report path, or its fingerprint is recorded, so:

* rewording a message, a pySHACL upgrade, or a measurement that changes (a `METRIC*` ratio, an
  `OWL004` count, ROBOT's `SEM001` summary) no longer reopens an accepted finding. This loosens
  gating on purpose: a metric ratio that rises further stays accepted, and `SEM001` stays accepted
  until the profile passes;
* identities are matched per [report path](inputs.md#several-files), so one-file and multi-file
  baselines carry over to each other.

Two findings of one file that share an identity are recorded and matched by fingerprint only, so
an incomplete subject does not let an accepted finding hide another with a different message.
The one source of a shared identity found so far is `SHACL001` on an `sh:sparql` constraint whose
results on one focus agree on path and value, such as a `SELECT` that binds neither `?value` nor
`?path`: those results differ only by their message, so rewording the `sh:message` reopens them.
Decided on #375 (maintainer, 2026-12-24): the limit is accepted and documented on the
[SHACL001 page](rules/shacl.md#shacl001-shacl-validation-violation), with no identity change (no
baseline moves); binding `?value` to what differs between the results gives each one an identity
of its own. `tests/test_subject_contract.py` pins the case as the one known exception.

A fingerprint that the file pairs with an identity accepts a finding only in place of an entry of
that fingerprint whose identity no finding of the run holds, each such entry once, in report order.
So a finding whose subject a later release refines stays accepted (its old identity is gone, and
its fingerprint takes the place), but a new finding whose message equals an accepted one's, such as
a second bad value of one SHACL shape on one node, is reported while the accepted one is still
found. Fingerprints the file pairs with no identity (a 0.10 file, or findings that shared an
identity) accept every finding with them, as before. The limits: a problem fixed and another with
its message introduced in one change stay accepted, as in 0.10; findings that shared an identity
when the file was written, and that become unique (a later release tells them apart, or all but one
of them is fixed), are reported once when a unique finding has their message; when a refined finding
and a new one with its message coincide, report order decides which one is reported; and new
findings that share an identity are still matched by fingerprint.

A baseline written by 0.10 (no `version`, only `fingerprints`) keeps its old behaviour until it is
regenerated once with `--write-baseline`.
ontolint 0.10 reads a version 2 file's `fingerprints` and ignores the rest, but drops `identities`
if it rewrites the file. Deleting a line from `fingerprints` withdraws that finding's identity too.
A file whose `fingerprints`, `files`, `version` or `identities` has the wrong shape (a `version`
below 1, `identities` for a path missing from `files`), or that is not JSON, exits `2` (`TOOL001: lint execution failed: BaselineError: …`). Unknown keys are ignored, and
a later `version` is read for the sections this one knows. Baselines are useful for incremental
adoption, but are not semantic version comparisons.

A baseline entry (a fingerprint and its identity) that matches no finding of the run by either hash
is *stale*: the finding was fixed, or its rule was not selected this time. Every format reports
stale entries (a note in text and SARIF, the list of their fingerprints
`baseline.stale_fingerprints` in JSON), and `--fail-on-stale-baseline` makes them exit `1` so CI
asks for the baseline to be regenerated. A reworded finding matched by its identity is not stale.
Run with the same rule selection that wrote the baseline, or entries for unselected rules will
count as stale.

## Rule scope and identity

- A blank node in a finding is named by its content, never by a parser's label: `_:` and 12 hex digits of a
  digest of the nearest named owner, the predicates that refer to it and what it reaches (to a bounded depth).
  This is not canonical labelling. Blank nodes with the same identity (a `[ ex:p "x" ]` written twice for one
  subject and predicate) are interchangeable to ontolint, so a rule that reports them in the same words reports
  **one** finding, whose message ends `(reported once for N blank nodes with the same content)`; its focus, its
  subject and so its baseline identity are those of one node, so a baseline written before the count still
  matches. Fix every occurrence, not only the first. Blank nodes that differ anywhere inside the bound have two
  identities and two findings. A rule that orders or picks among blank nodes (OWL029's lesser node, OWL041's
  walk, OWL043's operand pair) orders them by that identity, so a finding is the same in Turtle, RDF/XML,
  JSON-LD, TriG and N-Quads.
- Term-level rules only judge terms the file owns.  With `--base` the base decides (a base such as
  `http://purl.obolibrary.org/obo/RO_` is a plain prefix; a warning is printed when it selects no declared
  term).  Without it the owned namespaces are derived from the `owl:Ontology` IRI(s) (the IRI, the IRI
  without `#`/`/`/`.owl`, and for OBO ontologies the `.../obo/<NAME>_` ID space); RDF/RDFS/OWL/XSD terms
  are never owned, and if no declared term matches, every declared term is treated as owned.
- Definitions are read from `rdfs:comment`, `skos:definition`, `dcterms:description`, `dc:description`,
  `obo:IAO_0000115`, `obo:IAO_0000600`, `prov:definition` and the Common Core Ontologies 1.x
  `<http://www.ontologyrepository.com/CommonCoreOntologies/definition>`; labels from `rdfs:label` and
  `skos:prefLabel`.
  Add more with the policy lists `extra_definition_predicates` and `extra_label_predicates` (absolute IRIs).
  A predicate below a definition or label predicate, built-in or extra, is one too: one the ontology
  declares `rdfs:subPropertyOf` it or `owl:equivalentProperty` to it (either way round), directly or
  through a chain mixing both (`ex:p ≡ ex:q ⊑ skos:definition`; cycles are fine). Only asserted
  triples of the linted graph count (the merged closure under `--follow-imports`), and only downwards
  and sideways: a super-property of `skos:definition` is no definition. `skos:altLabel` and
  `skos:hiddenLabel`, which the SKOS schema puts below `rdfs:label`, and the predicates below them are
  never labels. Such a predicate gives a term a label (`LEX001`, `METRIC001`, `SKOS004`, `CLS015`,
  and an index entry's name for `LIB001` and `LIB002`) and its values are judged as labels
  (`LEX005`, `LEX010`-`LEX014`, `LEX017`, `LEX018`, `LEX021`, `LEX022`, `METRIC009`), and any
  label in a language satisfies `LEX008`. The rules that compare a term's labels (`LEX003`,
  `LEX004`, `LEX006`, `LEX015`, `LEX016`, `CLS010`) read its main labels: its values of
  `rdfs:label`, `skos:prefLabel`, `extra_label_predicates` and the predicates below
  `skos:prefLabel` (preferred labels by entailment). A sub-property of `rdfs:label` or of an extra
  beside them is a specialised label, such as BFO 2020's untagged OWL and CLIF specification labels,
  not a second label, a plain label mixed with tagged ones or a collision; only a term with no main
  label is named by its specialised labels, so it has main labels exactly when `LEX001` finds a
  label. Under `--follow-imports` an imported vocabulary's
  axioms count as well: importing MOD, which declares `mod:acronym` below `rdfs:label`, makes an
  acronym a label of the importing file's terms (judged by `LEX005`, `LEX012` and the others). The
  label readers `SKOS001`, `LEX009`, `CLS013` and `CLS020`, and the alternative labels of `LEX015`
  and `LEX016`, still read fixed predicates. `LEX002` also accepts `skos:note`, `skos:scopeNote`
  and the predicates below them, whatever their value says, except SKOS's `skos:changeNote`,
  `skos:editorialNote`, `skos:historyNote` and `skos:example` and those below them, which did not
  document a term before 0.13.0 either; to the other rules a note is no definition. The OBO rules
  keep their fixed predicates (`OBO003` reads `obo:IAO_0000115` and `obo:IAO_0000600` only).
- With `--shapes`, the SHACL step first checks the shapes graph and reports SHACL001 as failed with
  `ShapesRejected` when pySHACL would crash or stall on it: an IRI that rdflib cannot serialise (such as
  `{`, `}`, `|`, `^`, a space or a quote), a cyclic `rdf:list`, a list cell with several `rdf:rest` values,
  a list shared by several lists, a list longer than 400 items, or lists whose squared lengths sum above
  160000 (pySHACL's meta-validation re-walks each list for every internal result). The data graph is not
  refused up front: odd IRIs, large enumerations and malformed lists are accepted, and if pySHACL fails on
  one anyway the failure is reported as `ShapesRejected` with the underlying error.
- Class-hierarchy analysis uses asserted `rdfs:subClassOf` statements; it includes the local import closure when enabled. It uses the asserted edges without running a reasoner.
- `CLS002` can be noisy for TBox-only ontologies and is often disabled in that
  profile.
- Shape coverage (`SHQ006`) judges classes with directly typed instances, and credits a class target
  (`sh:targetClass` or an implicit class target) on the class or on one of its superclasses
  (`rdfs:subClassOf` asserted in the data graph). Other targets (`sh:targetNode`, `sh:targetSubjectsOf`,
  `sh:targetObjectsOf`, SHACL-AF `sh:target`) are not credited, and a deactivated targeting shape still
  counts.
- SARIF source regions are available for Turtle-family (TriG included), N-Triples-family and
  RDF/XML inputs, and for JSON-LD resources with an explicit `@id` (including local compact IRI
  contexts). Generated JSON-LD nodes remain future work.
