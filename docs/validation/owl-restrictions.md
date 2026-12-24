# OWL035 on OWL 1 era files

Issue #196 asked how often the OWL 1 and Protege 3 idiom "one restriction with both a minimum and a maximum cardinality" occurs,
because OWL035 reports a restriction with more than one constraint as an error ([`../severity-decisions.md`](../severity-decisions.md),
"OWL035"). The OWL 2 era files of corpus A (1,075 restrictions) had none, which cannot decide it. **This page changes no rule, severity or default.**

## Method

Five public repositories, pinned by commit and licence in [`owl-restrictions-corpus.json`](owl-restrictions-corpus.json). Three
hold the test data of OWL tools (issue #196): Apache Jena's core test data (the W3C OWL 1 test cases among them), the OWL API's
contract resources and Pellet's test data. Two hold published OWL 1 era ontologies (issue #280): BioPAX Level 3
(`biopax-level3.owl`, the OWL DL ontology of the pathway exchange standard; the file says it is "freely available under the LGPL")
and the Erlangen CRM / OWL (`ecrm`, the "OWL DL 1.0 implementation" of the CIDOC CRM, CC BY-SA 3.0 in 40 of its 47 files, from
`ecrm_101001.owl` on; see Limits). Only the listed directories are checked out (all of `ecrm`, whose files are at its top), and
nothing is vendored:

```sh
uv run python scripts/owl_restriction_count.py fetch DIR    # checks each repository out at its commit, refuses another
uv run python scripts/owl_restriction_count.py count DIR    # parses every RDF file, rewrites the results and this table
uv run python scripts/owl_restriction_count.py check DIR    # fails when the counts differ from the recorded results
```

Every `.owl`, `.rdf`, `.xml`, `.ttl`, `.n3` and `.nt` file of at most 5 MiB is parsed with rdflib; the ones it cannot read (OWL/XML,
functional syntax, RDF/XML with a malformed literal) are counted as not parsed, and a file named like RDF that the size cap or a link
leaves out is listed as skipped (the results name it), so none is dropped. The script counts the restrictions
(nodes typed `owl:Restriction`, the nodes OWL035 visits) independently of the rule and checks the rule against its own count: the rule
reports "more than one constraint" for some restriction exactly when one has several constraint triples, and never for more than there are.
The second table keeps the files that use no OWL 2 vocabulary (qualified cardinalities, `owl:hasSelf`, `owl:NamedIndividual`, property
chains and so on), so an OWL 1 only reading does not depend on the repository's date. The results are of one ontolint and one rdflib version
([`owl-restrictions-results.json`](owl-restrictions-results.json) records both, and `check` names them when it fails). `check` itself runs offline on the checkouts, but reproducing it means first fetching
the five external pinned repositories (`fetch`), so it is not part of the mandatory CI.

## Results

<!-- owl_restriction_count.py: begin -->

### All files

| Repository | RDF files parsed (not parsed, skipped) | Files with a restriction | Restrictions | Several constraints | Minimum and maximum together | Min and max as two restrictions of one intersection | OWL035 findings |
| --- | --- | --- | --- | --- | --- | --- | --- |
| jena-core-testing | 1940 (198, 0) | 272 | 3529 | 1 | 0 | 13 | 6 |
| owlapi-contract | 100 (14, 0) | 34 | 514 | 0 | 0 | 0 | 0 |
| pellet-tests | 1408 (20, 1) | 265 | 4215 | 0 | 0 | 6 | 4 |
| biopax-level3 | 1 (0, 0) | 1 | 56 | 0 | 0 | 0 | 0 |
| ecrm | 47 (0, 0) | 35 | 2737 | 0 | 0 | 0 | 0 |
| **all** | 3496 (232, 1) | 607 | 11051 | 1 | 0 | 19 | 10 |

### Files that use no OWL 2 vocabulary

| Repository | RDF files parsed (not parsed, skipped) | Files with a restriction | Restrictions | Several constraints | Minimum and maximum together | Min and max as two restrictions of one intersection | OWL035 findings |
| --- | --- | --- | --- | --- | --- | --- | --- |
| jena-core-testing | 1940 (198, 0) | 272 | 3529 | 1 | 0 | 13 | 6 |
| owlapi-contract | 100 (14, 0) | 24 | 438 | 0 | 0 | 0 | 0 |
| pellet-tests | 1408 (20, 1) | 245 | 3895 | 0 | 0 | 6 | 3 |
| biopax-level3 | 1 (0, 0) | 1 | 56 | 0 | 0 | 0 | 0 |
| ecrm | 47 (0, 0) | 34 | 2660 | 0 | 0 | 0 | 0 |
| **all** | 3496 (232, 1) | 576 | 10578 | 1 | 0 | 19 | 9 |

<!-- owl_restriction_count.py: end -->

## Reading

* **The idiom does not occur in this corpus.** 0 of 11,051 restrictions (0 of 10,578 in files with no OWL 2 vocabulary) carry a
  minimum and a maximum cardinality together: 0 of 8,258 in the tool test data and 0 of 2,793 in the two published ontologies. The
  corpus is not a random sample, so this is the absence of a counterexample here and not an estimate of how often people write the
  idiom: no rate is derived from it.
* **The published ontologies are two, not 36.** BioPAX Level 3 is one file with 56 restrictions. The 2,737 restrictions of `ecrm` are
  one ontology counted in 35 files (32 dated versions from 2009 to 2024, the current, ISO 2014 and `101001-fu` files), 74 to 88
  restrictions each, so they repeat one another and are not 2,737 independent spellings. It is still a fair place to look for the
  idiom: the CIDOC CRM states a quantifier, a lower and an upper bound, for its properties, and 26 of the 35 files say they were
  saved by the Protege 3 OWL plugin (versions 3.4.1 to 3.5), so this is a Protege 3 ontology as published. None of its restrictions
  carries a minimum and a maximum together, and none of its intersections holds the two as a pair.
* **The same bounds do occur as two restrictions.** 19 `owl:intersectionOf` lists hold a minimum and a maximum restriction on one
  property, the form OWL035 accepts. That shows the two-restriction form is used; it does not show that a tool rewrote a
  one-restriction spelling, or that each pair was meant as the idiom.
* **The ten OWL035 findings are not the idiom.** Seven are in files named `bad...` (the W3C negative tests `I3.2/bad001` to `bad003`, in
  Jena and in Pellet, and a Jena bug report, `reasoners/bugs/bad-intersection.owl`): a restriction with no constraint. One more is a
  restriction with no constraint in a test of cardinality (`wg/cardinality/conclusions005-mod.rdf`). One is the only restriction with
  several constraint triples, a node typed both `owl:Class` and `owl:Restriction` in a cardinality test case
  (`wg/description-logic/premises905.rdf`). One is an `owl:hasSelf` value of false in an OWL 2 file (`OWL2Primer.owl`).

## Limits

* Most of the corpus is the test data of three tools, not a sample of ontologies people publish. It contains genuine OWL 1 files (the
  W3C test cases, wine, food) and deliberately malformed ones, so the count of findings is not a rate on real ontologies.
* Issue #280 added two published OWL 1 era ontologies, BioPAX Level 3 and the Erlangen CRM / OWL, each with a licence stated by its
  publisher (BioPAX: in the ontology file, as "the LGPL" with no version; the repository has no licence file. Erlangen CRM: "The
  Erlangen CRM / OWL implementation [...] is licensed under a Creative Commons Attribution-ShareAlike 3.0 Unported License" in
  40 of its 47 files, from `ecrm_101001.owl` on; the repository has no licence file, and the six files dated before October 2010 and
  `ecrm_101001-fu.owl`, 592 of its 2,737 restrictions, state none. They are counted under the statement the later files make about
  the implementation, which names no version, and the CC BY-SA 3.0 badge (`rel="license"`) in the footer of erlangen-crm.org). Two
  ontologies, one of them saved by Protege 3, are not a sample of what was published in the OWL 1 era or with Protege 3.
* Other candidates were not counted because no git repository with a stated licence and a pinned commit was found for them. The
  Protege 3 sample ontologies (pizza, travel, koala, family) are in a git repository of Protege 3's source (`NCIEVS/nci-protege3`)
  that states no licence, and `owlcs/pizza-ontology` states none either. BioPAX Levels 1 and 2 are published only on biopax.org, not
  in a repository. No git repository on GitHub was found for OWL-S, an OWL 1 era NCI Thesaurus or OpenGALEN in OWL. SWEET is OWL 2
  era with no `maxCardinality`, and the history of OBI's repository starts in 2017.
* 232 of the 3,728 RDF files within the size cap were not parsed (6.2%), mostly formats rdflib does not read, and one file over the
  cap was not read (`vicodi.ttl` in Pellet's test data, 23 MB). A file in such a format that held the idiom is not counted, and 3,728
  is not the number of RDF documents in the five repositories. Every file of the two published ontologies parsed and none is over the
  cap, so the questions of #280 on raising the cap for a named file and on converting OWL/XML did not arise for them and stay open.
* The era of a file is judged by its vocabulary, not by a date. A file that uses no OWL 2 term may still have been written for OWL 2.
* `check` runs every week in [`corpus.yml`](../../.github/workflows/corpus.yml), which reports a difference and blocks nothing
  ([`../ci-schedule.md`](../ci-schedule.md)): run it by hand too when a rule or the manifest changes.
