# SKOS001 on non-concept preferred labels

SKOS integrity condition S14 ("a resource has no more than one value of `skos:prefLabel` per language tag") binds any resource.
SKOS001 read only owned resources typed `skos:Concept`, so a scheme, a collection or an `owl:Class` with two preferred labels in one
language was not reported. Issue #181 (question 3) left open whether to widen the rule, and issue #195 asked what a widened rule would
report on real vocabularies, because the finding is an error and a widening at error would start to fail `--fail-on error` for files
that passed. The metric corpus could not say: of its 68 labelled resources 17 are not concepts and none has two labels in one language.

**Decision (#281, the maintainer, 2026-12-24):** SKOS001 reads every owned resource or blank node with a `skos:prefLabel`; a
concept's pair stays an error and any other resource's is a warning (the per-finding severity, D2 of
[`severity-decisions.md`](../severity-decisions.md)). The count below was made before the change and `check` gives the same counts
after it, so the widening adds no finding on these vocabularies.

## Method

17 public vocabularies: 13 SKOS vocabularies (the data and test data of vocabulary tools, published thesauri and one set of OWL
ontologies) and, for the OWL-style case (issue #282), four repositories of the EMMO family (its core and three domain ontologies) that
each label about 300 classes or more with `skos:prefLabel`, all pinned by commit and licence in
[`skos-preflabel-corpus.json`](skos-preflabel-corpus.json). Nothing is vendored:

```sh
uv run python scripts/skos_preflabel_count.py fetch DIR    # checks each repository out at its commit, refuses another
uv run python scripts/skos_preflabel_count.py count DIR    # parses every RDF file, rewrites the results and this table
uv run python scripts/skos_preflabel_count.py check DIR    # fails when the counts differ from the recorded results
```

A *labelled resource* is a subject of at least one literal `skos:prefLabel`. Each is given the first kind its asserted types name
(concept, scheme, collection, class, other, untyped), and a *pair* is a (resource, language) with more than one preferred label,
languages compared as SKOS001 compares them. The count reads every concept, the rule only the owned ones, so the rule's findings
at error (checked on every file) are at most the concept pairs, and its warnings at most the pairs it does not report at error, so
where no such pair is recorded `check` passing means the widened rule adds no finding. The reading of RDF files is that of the OWL035 count
([`owl-restrictions.md`](owl-restrictions.md)); the results are of one ontolint and one rdflib version, which `check` names when it
fails. [`tests/fixtures/skos_nonconcept_preflabels.ttl`](../../tests/fixtures/skos_nonconcept_preflabels.ttl) holds one pair of each
kind, which no real vocabulary does, and `tests/test_skos_preflabel_count.py` pins what the rule reports on it: the concept's pair
at error and the six others at warning, one finding each (flipped on purpose by #281). `check` itself runs offline on the checkouts, but reproducing it means first fetching the
17 external pinned repositories (`fetch`), so it is not part of the mandatory CI.

## Results

<!-- skos_preflabel_count.py: begin -->

### Per repository

| Repository | RDF files parsed (not parsed, skipped) | Files with a preferred label | Labelled concepts | Labelled non-concepts | Concept pairs with several labels in one language | SKOS001 errors | Non-concept pairs (SKOS001 warnings since #281, unless of another namespace) | Files that newly fail a warning gate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| skosify | 4 (1, 0) | 3 | 18 | 0 | 0 | 0 | 0 | 0 |
| skohub-vocabs | 11 (0, 0) | 9 | 707 | 4 | 0 | 0 | 0 | 0 |
| skos-play | 11 (27, 0) | 7 | 9645 | 105 | 2 | 2 | 0 | 0 |
| ga-vocabs | 49 (0, 0) | 46 | 2129 | 46 | 0 | 0 | 0 | 0 |
| voc4cat | 618 (0, 0) | 617 | 610 | 7 | 0 | 0 | 0 | 0 |
| tate-skos | 1 (0, 0) | 1 | 2409 | 1 | 0 | 0 | 0 | 0 |
| universalevidence-interventions | 2 (0, 0) | 1 | 2784 | 0 | 0 | 0 | 0 | 0 |
| universalevidence-conditions-outcomes | 3 (0, 0) | 2 | 7130 | 3 | 0 | 0 | 0 | 0 |
| togaf-content-metamodel | 3 (0, 0) | 1 | 43 | 1 | 0 | 0 | 0 | 0 |
| vocprez | 1 (0, 0) | 1 | 235 | 1 | 0 | 0 | 0 | 0 |
| skosprovider | 3 (0, 0) | 3 | 46 | 9 | 0 | 0 | 0 | 0 |
| vocview | 4 (3, 0) | 2 | 5 | 2 | 0 | 0 | 0 | 0 |
| sweet | 234 (3, 0) | 1 | 0 | 1 | 0 | 0 | 0 | 0 |
| emmo | 71 (6, 0) | 49 | 0 | 3850 | 0 | 0 | 0 | 0 |
| emmo-electrochemistry | 8 (4, 0) | 6 | 0 | 1065 | 0 | 0 | 0 | 0 |
| emmo-chemical-substance | 2 (1, 0) | 1 | 0 | 701 | 0 | 0 | 0 | 0 |
| emmo-battery | 9 (4, 0) | 5 | 0 | 304 | 0 | 0 | 0 | 0 |
| **all** | 1034 (49, 0) | 755 | 25761 | 6100 | 2 | 2 | 0 | 0 |

### By kind of resource, all repositories

| Kind of resource | Labelled resources | (Resource, language) pairs with several preferred labels |
| --- | --- | --- |
| concept | 25761 | 2 |
| scheme | 68 | 0 |
| collection | 108 | 0 |
| class | 3896 | 0 |
| other | 2026 | 0 |
| untyped | 2 | 0 |

<!-- skos_preflabel_count.py: end -->

## Reading

* **The widened rule adds no finding here.** Of 31,861 resources with a preferred label, 6,100 are not typed `skos:Concept` (68
  schemes, 108 collections, 3,896 classes, 2,026 of another type, 2 untyped) and none has two labels in one language: no file of the
  755 with a preferred label newly fails, at `--fail-on warning` or at `--fail-on error`. The two pairs that exist belong to concepts (in SKOS Play's examples), which SKOS001
  already reports.
* **The classes are one family, and its zero is enforced.** 3,895 of the 3,896 classes are in the four EMMO ontologies (the other in
  SWEET), and so are 5,920 of the 6,100 non-concepts (besides the classes, 1,634 named individuals, 385 properties, 5 resources of
  another type and one untyped resource). Each of the four runs EMMO's `emmocheck` in its CI, and none of their configurations skips
  its `test_number_of_labels`, which fails a class it checks that does not have exactly one `skos:prefLabel` in any language: stricter
  than S14. Their zero is what their CI keeps out, not an observation of how often a class written by hand carries two labels: the
  cost of widening measured here is zero findings and zero newly failing files, and its benefit, a report on a defect the
  specification names, is not measured by this count, which finds no instance of it.
* **No rate is derived.** The vocabularies are the ones whose repositories could be found with a stated licence, not a random sample
  of published SKOS. The count says that this corpus holds no counterexample.

## Limits

* The OWL-style case (`owl:Class` or `rdfs:Class` resources labelled with `skos:prefLabel`) is covered by 3,896 classes, but by one
  community: the EMMO family, whose CI requires one preferred label per class, and one class in SWEET. No other public vocabulary with
  a stated licence that labels a few hundred classes with `skos:prefLabel` was found (issue #282). Checked and not added, at the
  commit given: Gist (`semanticarts/gist` `5ec06a1`, CC-BY-4.0) labels 96 classes, the Common Core Ontologies (`be687ae`,
  BSD-3-Clause) 108, BFO 2020 (`d8144f4`, CC-BY-4.0 in its README) 72, the Industrial Ontologies Foundry ontologies (`6031d1c`,
  CC-BY-4.0) 38, QUDT (`ee5d4dd`, CC-BY-4.0) 2, EMMO's microstructure (`2f5db1b`, CC-BY-4.0) 144 and atomistic (`a9b77c5`) 25 domains:
  too few. FIBO (`c1a1fc1`, MIT), Brick (`104c81a`, BSD-3-Clause) and the Platform MaterialDigital core ontology (`9749f9c`,
  CC-BY-4.0, in the files rdflib reads) label no class with `skos:prefLabel`; ENVO's edit file, PROV-O, SOSA and SSN use `rdfs:label`
  only. The Data Privacy Vocabulary (`w3c-cg/dpv` `8c34220`) types its classes `skos:Concept` too, so they are counted as concepts,
  and is generated from tables. EMMO's characterisation methodology domain (`01520fd`) has no licence file (its files state CC-BY-4.0)
  and holds one ontology in eight copies. OBO-style files label classes with `rdfs:label`, so a hand-written OWL file with two
  preferred labels in one language is still not observed.
* 49 of the 1,083 RDF files within the size cap were not parsed (the formats rdflib does not read, and XML catalogues), and no file
  was over the cap. A vocabulary in such a format that held a pair is not counted. 1,083 is not the number of RDF documents in the
  repositories.
* SKOS-XL (`skosxl:prefLabel`) and sub-properties of `skos:prefLabel` are not counted; neither does SKOS001 read them.
* Five repositories hold 81% of the labelled resources (SKOS Play's examples alone 31%, then the Universal Evidence conditions and
  outcomes thesaurus, EMMO, the interventions thesaurus and tate-skos), so the zero is mostly the zero of those five.
* The results are not checked weekly: run `check` by hand when the rule, the manifest or rdflib changes.
