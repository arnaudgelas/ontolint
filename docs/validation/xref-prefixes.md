# What OBO017 reports on six OBO ontologies (issue #123)

OBO015 checks the *shape* of an `oboInOwl:hasDbXref` value, OBO016 the URL form, and OBO017 whether the prefix of a
`PREFIX:local` value is a database a registry knows. This page records what that last check says about real ontologies
and why the list behind it is Bioregistry's and not the Gene Ontology's.

## Method

`scripts/xref_prefix_survey.py` reads each OBO ontology's RDF/XML incrementally with a namespace-aware pull parser
(`xml.etree.ElementTree.iterparse`, finished elements cleared; the `-base.owl` files run to 240 MB, too large to
parse into a graph for a count), reads every `oboInOwl:hasDbXref` value and counts it under the first rule that applies:
a URL (OBO016), not a `PREFIX:local` CURIE (OBO015), a prefix the embedded list lacks, compared without regard to case
(OBO017). Everything else is a known prefix. The ontologies are the current releases fetched from `purl.obolibrary.org`
on 2026-11-29; the version column is the release. Numbers move with each release. A file that is not well-formed or not UTF-8 stops the script with an error.

**The survey approximates the rules.** It counts XML occurrences of `hasDbXref`; the rules count terms and axiom annotations per value after RDF graph de-duplication and ownership. An `rdf:resource` xref counts as a URL and a literal is read with its whitespace, as the rules do (an earlier version of the script stripped it and skipped `rdf:resource`, so it disagreed with OBO015 and OBO016 on such values). Agreement of the rule with the survey on the six corpus files was not measured; the rule's own boundaries are tested in `tests/rule_cases/obo.py`.

**Provenance of the figures below.** They were produced on 2026-11-29 by an earlier version of the script that read
each file whole and matched `hasDbXref` elements with a regular expression, replacing undecodable bytes. They were not
regenerated with the parser version (the corpus is not kept in the repository). The two methods should agree on
well-formed OBO files, but that was not re-checked on these six files; treat the counts as rough until it is.

```sh
uv run python scripts/xref_prefix_survey.py cl-base.owl envo-base.owl go-base.owl hp-base.owl mondo-base.owl pato-base.owl
```

## The two candidate registries

The list reads only keys, `synonyms` and `preferred_prefix` (also under `obofoundry`) of the curated `bioregistry.json`; the pinned README (commit `c4b5e94b9d08…`) releases the manually curated data under CC0 1.0 and says aggregated data keep their original terms. Regenerating from that commit reproduces the committed list byte for byte apart from the header. Not verified: whether the `obofoundry` block of an entry was copied from the OBO Foundry registry (names only, a bare identifier).

| | prefixes | licence | pinned |
|---|---:|---|---|
| Bioregistry `bioregistry.json` | 3,749 names (prefixes, synonyms, preferred prefixes) | CC0 1.0 for the manually curated data; MIT is its code | commit `c4b5e94b9d08…`, 2026-11-28 |
| Gene Ontology `db-xrefs.yaml` | 250 databases | BSD-3-Clause | commit `4672076c7a53…`, 2026-11-11 |

Unknown CURIE prefixes (values, case-insensitive) against each, same files:

| ontology | CURIE xrefs | not in the GO list | not in Bioregistry's list |
|---|---:|---:|---:|
| CL 2026-11-13 | 12,006 | 1,182 | 2,862 |
| ENVO 2026-10-23 | 3,873 | 3,539 | 1,249 |
| GO 2026-07-26 | 198,683 | 342 | 115,276 |
| HP 2026-09-01 | 8,794 | 1,389 | 622 |
| MONDO 2026-11-03 | 265,033 | 225,336 | 0 |
| PATO 2026-10-01 | 1,818 | 1,474 | 1,431 |

(The Bioregistry column of CL and GO counts also the prefix `GOC`, which is not a database; see below.)

The Gene Ontology list is GO's own: it knows almost nothing of what disease and anatomy ontologies cite (`NCIT`, `UMLS`,
`DOID`, `Orphanet`, `GARD` give MONDO 225,336 unknown values, 85 % of them). Bioregistry covers all of MONDO and
leaves 622 of HP's 8,794. **Bioregistry is the list OBO017 embeds.**

## What the embedded list reports

| ontology | xrefs | URL (OBO016) | not a CURIE (OBO015) | unknown prefix (OBO017) | distinct prefixes | most frequent |
|---|---:|---:|---:|---:|---:|---|
| CL | 13,441 | 1,383 | 52 | 2,862 | 15 | GOC 1980, CCN20251031 331, GO_REF 217, FBC 199 |
| ENVO | 6,697 | 2,800 | 24 | 1,249 | 21 | USGS 543, ADL 382, Getty 131, NASA 54 |
| GO | 198,867 | 184 | 0 | 115,276 | 22 | GOC 111,347, GO_REF 3,838, MITRE 29, PubChem_Compound 23 |
| HP | 8,915 | 120 | 1 | 622 | 2 | HPO_CONTRIBUTOR 619, ICD-9 3 |
| MONDO | 270,683 | 5,649 | 1 | 0 | 0 | |
| PATO | 2,031 | 203 | 10 | 1,431 | 64 | PATOC 1,043, WordNet 86, thefreedictionary.com 34, url 32 |

## What this says

- **The findings are many but the prefixes few.** 15, 21, 22, 2, 0 and 64 distinct unknown prefixes in 6 ontologies.
  Nearly all the volume is one convention per ontology: `GOC` (curators' initials, GO and CL), `GO_REF`, `HPO_CONTRIBUTOR`,
  `PATOC`, `CCN20251031`. These are not misspellings and not databases; the graph cannot tell them from one. **OBO017
  sees 115,276 values on GO's base file**: an opt-in info rule with that volume is a choice, and the measure of it is below.
- **Some are errors.** In PATO, `url`, `thefreedictionary.com`, `answers.com` and `merriam-webster` are web sites written
  as prefixes, and in ENVO `USGS`, `ADL`, `Getty` and `NASA` are institutions that Bioregistry does not list as
  prefixes; each is the kind of value a curator would want to see.
- **Case is not compared** (`wikipedia` is `Wikipedia`; `doi` is `DOI`; the other lists spell `MeSH` and `MESH` both).
  Whether the case itself should be flagged is a separate question, not decided here.
- OBI is not in the table: the file the PURL served (93 KB) held no xref.

## What running the rule on GO costs

The survey counts values; the rule reports one finding per term (or axiom annotation) and value, so the two differ.
`ontolint --select OBO017 --format json` on the 161 MB `go.owl` of 2026-11-29 (a different file from the `-base.owl`
above, on a busy laptop, one run each) gave:

| | OBO016 alone | OBO017 alone |
|---|---:|---:|
| findings | 0 | 61,067 (57,150 `GOC`, 3,836 `GO_REF`, 81 others) |
| wall time | 78 s | 207 s |
| peak memory | 5.1 GB | 3.4 GB |
| JSON report | 121 KB | 29.5 MB |

Parsing the file dominates the memory; the rule adds no peak of its own. The report is about 480 bytes per finding, so
a SARIF or Markdown report of the same run is of the same order or larger. The time is the one measure that is not
cheap and was not isolated: how much of the extra 130 s is the rule and how much is building and sorting 61,067
findings is open. The 115,276 above is therefore an upper bound on a different file, not what the rule emits on `go.owl`.

## Decisions taken and open

| | |
|---|---|
| Registry | Bioregistry (above). |
| Prefix not in the list | `info`, opt-in with the family, one finding per value, confidence `heuristic`. **There is no cap and no aggregation: OBO017 is unbounded per value, and on GO-scale input it is expensive (61,067 findings, 29.5 MB JSON, 207 s on `go.owl`). `--profile obo` selects it.** |
| Currency | The list is committed with its commit and date in its header. A new one is `scripts/xref_prefixes.py` run on a fresh `bioregistry.json`; no check runs it. **Open:** a scheduled job that opens an issue when Bioregistry is newer than the list, as for the other pinned data. |
| Volume | **Open:** whether OBO017 should report once per prefix and ontology (115,276 findings on GO become 22) rather than once per value. One finding per value is OBO015's and OBO016's shape, and the baseline identity is per value; per prefix would need the ontology as focus. |
| Local prefixes | **Open:** a policy key for an ontology's own prefixes (`GOC`, `PATOC`) so that they are not reported. Not added: no policy key exists for it, and adding one is a design of its own. |

## Limits

- Six ontologies, one release each, not a sample of OBO. They are the ones that carry the most xrefs.
- A prefix being in Bioregistry says a database of that name exists, not that the local part is a valid identifier of it.
- The Bioregistry file is a snapshot of one commit; databases are added to it every week.
