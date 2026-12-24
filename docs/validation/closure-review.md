# Closure review: what ontolint reports on CCO, EMMO and automatce

Issue #328, part of the epic #39. The recorded closure runs of the pinned corpus
([`rule-counts.json`](rule-counts.json), [`corpus.md`](corpus.md)) report 1,518 findings on four runs. This page says, for every
rule that reports on each of them, whether the finding is right, and what was done where it is not. It is the review this
repository can do and check itself; asking the maintainers of the three ontologies is a separate, optional step (#330).

| Run | Source | Closure | Findings |
| --- | --- | --- | --- |
| `cco-umbrella/umbrella` | Common Core Ontologies `662f3a6f`, `AllCoreOntology.ttl` | 12 files, 14,014 triples | 339 |
| `cco-umbrella/modules` | the same, the eleven modules linted as eleven inputs | each input is its own closure | 691 |
| `emmo/closure` | EMMO 1.0.4 `ad9b707c`, `emmo.ttl` | 43 files, 19,303 triples | 379 |
| `automatce-edit/closure` | automatce `7b9e9880`, the ODK edit file read through ROBOT | 12 files, 11,290 triples | 109 |

ontolint 0.19.0 plus the change of this review (below) and the decision D2 (#340). Reproduce a run with `scripts/corpus.py fetch DIR` and
`scripts/corpus_counts.py check DIR`; the findings of one run are `ontolint` with the arguments of its manifest entry and
`--format json --fail-on never`.

## Method

For each (rule, run) pair with findings: the rule's specification (`docs/rules/*.md`) was read, and every finding whose claim
is a fact about the graph was **checked against the merged closure graph by a query** (the label really is another term's
label, the term really is deprecated, the property really has no domain, the edge really is implied by another asserted path,
the header really lacks the predicate). Where the claim is a count or a threshold, the count was recomputed or, for the
measurements, the arithmetic is the metrics engine's own (`tests/test_measurements*.py`) and is not recomputed here. The
"Checked" column says which.

| Class | Meaning |
| --- | --- |
| true positive | the finding is right and a maintainer could act on it |
| true positive, by decision | right, and the rule's behaviour for this kind of input is recorded in the project decision records |
| true positive, informative | right and not an error: a metric or a style review against a threshold or the ontology's own convention |
| unclear | the specification says what the rule does, the finding follows from it, and the result is doubtful for these ontologies: a decision is needed (D1 to D3 below) |

No finding was found to be a false positive of a rule. One **defect of the closure** was found: with it, the findings of
EMMO were wrong in the other direction (below).

## A defect found and fixed: a root that only borrows decides the ownership of a closure

In an import closure the root file's own declarations decide which terms the run owns, so that a large import never outweighs
them. EMMO's `emmo.ttl` declares no term of its own: it declares the annotation properties it uses (`dcterms:created`,
`bibo:doi`, `vann:preferredNamespacePrefix`, ...), as OWL 2 DL requires. `bibo` is not on the well-known list, so `bibo:` became the
dominant namespace of the *deciding* terms, and the owned namespace of the whole run. Consequences on the recorded run, which
had **7 findings**:

* the 2,044 terms of EMMO (`https://w3id.org/emmo#`) were not owned, so no term-level rule judged any of them;
* `bibo:doi` and `bibo:status`, two borrowed declarations, were reported as unlabelled (LEX001) and undefined (LEX002).

Root cause: `GraphContext.build` took every declared term of the root as an own term. A bare declaration of an annotation property
outside the namespaces the ontology IRIs derive is a borrowed one. The fix (`ownership.borrowed_declarations`) leaves such
declarations out of the deciding terms of a closure root; a root that declares its own terms, its own annotation
properties (in a namespace its IRI derives), or none at all behaves as before. The test is `tests/test_closure_ownership.py`
(two tests failed first; four tests guard what must not change). Of the 25 recorded runs only `emmo/closure` changes:
**7 findings become 594**, all of them about its own terms. The CCO and automatce runs, and every single-file run, are unchanged.

## `cco-umbrella/umbrella`: 339 findings

| Rule | Findings | Class | Checked |
| --- | ---: | --- | --- |
| `LEX002` | 301 | true positive, by decision | all 301 foci are named individuals (currencies, units); none has a definition-like annotation. LEX002 judges individuals, and CCO-style unit individuals can be baselined |
| `LEX016` | 23 | true positive | all 23 alternative labels are exactly another term's label (`Book` on a document class, `Book` the label of another class); none of the other terms is deprecated |
| `LEX009` | 5 | true positive, informative | a style review against the ontology's own convention: 3 classes with a lower-case first letter and 2 properties with an upper-case one among 1,400 and 172 |
| `OWL005` | 3 | true positive | 3 datatype properties with no asserted domain, none inherits one |
| `OWL006` | 2 | true positive | 2 datatype properties with no asserted range, none inherits one |
| `CLS011` | 2 | true positive, informative | 55 and 57 named direct subclasses, recounted (threshold 50) |
| `GOV004` | 1 | true positive, informative | the header names no contact, publisher or maintainer |
| `GOV017` | 1 | true positive, informative | a versioned header without review or approval metadata |
| `ONT005` | 1 | true positive, informative | the header has no creator and no `dcterms:created` |

## `cco-umbrella/modules`: 691 findings

The eleven modules are eleven inputs, each linted with its own closure (its imports are the other modules it needs). A finding
about a term of a module is therefore reported **once for each input whose closure contains it**: the term-level findings here are
those of the umbrella run, repeated, with no new focus (checked by comparing the sets of foci), which is how a report per input
works and is not a defect. What is specific to this run is the header of each module.

| Rule | Findings | Class | Checked |
| --- | ---: | --- | --- |
| `LEX002` | 532 | true positive, by decision | the 301 foci of the umbrella run, repeated; no new focus |
| `LEX016` | 43 | true positive | the 22 foci of the umbrella run (23 alternative labels), repeated |
| `LEX009` | 29 | true positive, informative | the 5 foci of the umbrella run, repeated |
| `OWL005` | 27 | true positive | the 3 foci of the umbrella run, repeated |
| `OWL006` | 17 | true positive | the 2 foci of the umbrella run, repeated |
| `CLS011` | 4 | true positive, informative | the 2 foci of the umbrella run, repeated |
| `GOV004` | 11 | true positive, informative | each of the eleven headers names no contact, publisher or maintainer |
| `GOV017` | 11 | true positive, informative | each of the eleven headers is versioned and records no review or approval |
| `ONT005` | 11 | true positive, informative | each of the eleven headers has no creator and no `dcterms:created` |
| `GOV011` | 3 | true positive, informative | `ExtendedRelationOntology`, `GeospatialOntology` and `TimeOntology` carry `owl:versionInfo` and no change history |
| `METRIC010` | 3 | true positive, informative | read, not recomputed: 51 of 51, 98 of 124 and 118 of 128 structural references point to another namespace (threshold 0.5) |

## `emmo/closure`: 379 findings (after the fix above and the decisions D1, D2 and D3)

| Rule | Findings | Class | Checked |
| --- | ---: | --- | --- |
| `LEX002` | 202 | true positive | 125 classes and 77 properties, none with any definition-like annotation (EMMO's `elucidation` is below `rdfs:comment` and is accepted) |
| `OWL005` | 1 | true positive | `hasDimensionString`, a datatype property with no super-property and no asserted domain (D1 removed the other 118) |
| `OWL006` | 13 | true positive | 13 datatype properties (`hasDimensionString`, `dataValue`, `uncertainty`, ...) with no range asserted on them or on a super-property, none with an `owl:inverseOf`, rechecked on the graph (D1 removed the other 93) |
| `LEX020` | 41 | true positive | the definition is the same text on several terms |
| `CLS004` | 26 | true positive | all 26 edges are implied by another asserted path, rechecked |
| `GOV001` | 22 | true positive | all 22 referenced terms carry `owl:deprecated true` (17 uses of a deprecated property, 5 as the object of `rdfs:subPropertyOf`). Every one of the 22 foci is itself deprecated, so whether GOV001 should report a reference from a deprecated term is a question about the rule; it is not put to EMMO's maintainers ([`maintainer-requests.md`](maintainer-requests.md)) |
| `LEX016` | 18 | true positive | all 18 alternative labels are exactly another term's label |
| `OWL011` | 14 | true positive, informative | 14 universal restrictions with no existential restriction on the same node, as the specification says |
| `GOV008` | 13 | true positive | all 13 carry `owl:deprecated true` (12 annotation properties, 1 datatype property); their notes are `elucidation` and `note`, both below `rdfs:comment`: no replacement and no obsolescence reason |
| `LEX010` | 12 | true positive, informative | the label is the identifier: `inchiKey`, `qudtReference`, `EMMC_ASBL`, `OWL2DLRestrictedAxiom`, ... |
| `CLS011` | 6 | true positive, informative | 161, 108, 118, 199, 60 and 120 named direct subclasses, recounted (threshold 50) |
| `OWL004` | 3 | true positive | two domains (two properties) or two ranges (one): an intersection, as the message says |
| `CLS007` | 3 | true positive, informative | single-child chains of 3 edges |
| `DATA003` | 1 | true positive | `rdfs:comment "Implementation of equality based on mereology."^^rdfs:Literal`: `rdfs:Literal` has no lexical space in OWL 2. It is on a SWRL rule in `foundation/mereocausality.ttl`; the run reports it under `emmo.ttl` because the focus is a blank node |
| `LEX025` | 1 | true positive | a `note` value with trailing whitespace and a line break |
| `CLS005` | 1 | true positive, informative | asserted subtree depth 23 (threshold 10) |
| `LEX007` | 1 | true positive, informative | 2,021 underscore identifiers, 11 camel case, 12 other |
| `GOV017` | 1 | true positive, informative | the header is versioned and records no review or approval |

## `automatce-edit/closure`: 109 findings

| Rule | Findings | Class | Checked |
| --- | ---: | --- | --- |
| `LEX002` | 56 | true positive | 56 SKOS concepts of a material classification (label, German alternative label, notation, broader), no definition |
| `GOV001` | 27 | true positive | all 27 referenced PMDCo terms carry `owl:deprecated true` (14 in a list such as `owl:distinctMembers`, 13 as the object of `rdfs:subClassOf`). The 14 are PMDCo's own `DifferentIndividuals` axiom in the extracted module `imports/pmdco_import.owl`, reported under the root file because the focus is a blank node |
| `LEX020` | 15 | true positive | generated text (`Expected value datatype: xsd:float; expected unit: %.`) repeated on terms that differ in what they describe. It is an `rdfs:comment`, not a definition: each of the 51 terms named has its own `skos:definition`, and LEX020 counts `rdfs:comment` as one, which is a question about the rule, not put to automatce's maintainers ([`maintainer-requests.md`](maintainer-requests.md)) |
| `LEX009` | 3 | true positive, informative | three upper-case class labels among 307 lower-case ones |
| `LEX015` | 2 | true positive | `vehicle identification number` and `original equipment manufacturer` are both the label and an alternative label |
| `LEX016` | 1 | true positive | `recycling` is the alternative label of one term and the label of another |
| `METRIC006` | 1 | true positive, informative | 11 relation properties for 307 classes (0.04 < 0.10), recounted |
| `METRIC010` | 1 | true positive, informative | read, not recomputed: 269 of 329 structural references point to another namespace (0.82 > 0.50); an application ontology built on PMDCo and BFO |
| `ONT004` | 1 | true positive, informative | no version IRI or version info. It is the **edit file**: ODK adds them to the release artifacts, which are the `automatce-base.ttl` entry of the corpus |
| `ONT005` | 1 | true positive, informative | creators and contributors, no `dcterms:created` |
| `OWL011` | 1 | true positive, informative | one universal restriction that implies no value (two blank nodes with the same content, reported once) |

## Open decisions

None. D1 and D3 were open when this review was written and were decided in #339 and #341; they are below with D2.

## Decided

* **D1. Should OWL005 and OWL006 count a domain or range inherited from an asserted super-property?** The specification says no
  ("a domain implied through `owl:inverseOf` or a superproperty is not considered", and the whole OWL family reads the asserted
  graph only, `docs/rules/owl.md`). In EMMO, which has deep
  property hierarchies, 118 of 119 OWL005 findings and 93 of 106 OWL006 findings are properties that do have an entailed domain or
  range: 225 of its 593 findings at the time. RDFS entailment gives the sub-property the domain; the labels, definitions and notes
  already follow `rdfs:subPropertyOf` (PREDICATE-CLOSURE). A change would only remove findings.

  **Decided (issue #339): follow `rdfs:subPropertyOf` and `owl:equivalentProperty`, with no option.** The finding says a
  property is open, and a property under a super-property that states a domain is not: RDFS entails it (for `rdfs:domain` and `rdfs:range`; a schema.org or dcam `domainIncludes` hint is inherited the same way because the rules already count a hint as a domain, which is a heuristic and not entailment), the advice
  ("declare a domain") would restate the super-property's, and the rule's own severity (info, heuristic) is the
  admission that it is a hint about an unconstrained property. `owl:equivalentProperty` is read both ways because two
  equivalent properties have the same extension, so a domain stated on either one holds for both; a hint is inherited
  on purpose and not by accident of reusing the closure: it is what the rules already count as a domain, so a
  sub-property that inherits one is as signed as a property that states one. It reuses the closure the labels and definitions use,
  so it is deterministic, ends on a cycle and costs one walk over the `rdfs:subPropertyOf` triples per run. Kept
  asserted-only: `owl:inverseOf` (a range is the inverse's domain, a separate decision), superclasses, restrictions, and
  a super-property the graph does not contain. METRIC008 reads the same set, so its measurement
  `unsigned_properties` moves to definition version 2. An option was rejected: it forks every baseline and report into
  two populations to protect a reading (the sub-property must repeat the domain) that no corpus finding supports.
  The removal is large only where hierarchies are deep (the issue reported EMMO at up to 211 of 225 findings). Measured on the pinned closure when the counts were re-recorded (#423):
  OWL005 119 to 1 and OWL006 106 to 13, 211 of 225 findings, the issue's figure.

  Provenance of the corpus refresh in the same change (issue #339): `uv run python scripts/metric_corpus.py fetch DIR`
  then `measure DIR` on the files pinned in `metric-corpus.json` (each verified against its SHA-256), and `check DIR`
  exits 0 on the tip. Against `main`, `metric-corpus-results.json` differs in 30 values: the `definition_version` of
  `unsigned_properties` (2) in every vector, and the numerator of that measurement and of METRIC008 for `iao.owl`,
  `mod.ttl` and `skos-core.rdf` (`skos-core.rdf` stops firing METRIC008, 12/18 to 1/18). No other rule or measurement moved.
* **D3. Should LEX015 compare a `skos:hiddenLabel` with the preferred label after case folding?** A hidden label exists to hold
  variants for search, and a case variant is one; SKOS S13 only forbids the same literal. The message calls it an "alternative
  label". Three findings in EMMO, none in the other closures.
  **Decided in #341: no.** LEX015 folds an `skos:altLabel` and compares an `skos:hiddenLabel` as the same text only, so the three
  EMMO findings disappear (they were re-recorded in #423: EMMO has no LEX015 finding left); a hidden label identical to a label is still reported (and by SKOS002 as an error when
  that label is `skos:prefLabel`).
* **D2. Is "no term IRI starts with the ontology IRI" (IRI004) right for ontologies whose terms sit beside their ontology IRI?
  Decided (#340): no, exempt them.** IRI004 reported 12 of the 12 CCO headers (terms `https://www.commoncoreontologies.org/ont…`,
  ontology IRI `…/AgentOntology`) and EMMO (terms in `https://w3id.org/emmo#`, ontology IRI `https://w3id.org/emmo/emmo`), the
  only finding on those headers that was a fault of the rule. A term whose namespace is exactly the directory the ontology IRI
  sits in, or that directory written with `#`, now relates the term to the ontology, and so does an ontology IRI that differs from
  the terms' namespace only by a file extension (the namespace ownership derives). The rows of IRI004 are removed above
  (1, 11 and 1 findings, 13 in all; 1,745 findings become 1,732; #339 and #341 then make it 1,518 on the four runs). The specification is `docs/rules/iri.md`; the pinned cases are in
  `tests/test_iri_specification.py`.

## Not done

* The maintainers of the three ontologies have not been asked (#330). The requests are drafted, and the place for their
  answers is a table, in [`maintainer-requests.md`](maintainer-requests.md).
* The METRIC figures of the CCO modules and of automatce (METRIC010) were read and not recomputed.
* The single-file corpus (`rule-counts.json`, the other 21 runs) is not part of this review; only closures are.
