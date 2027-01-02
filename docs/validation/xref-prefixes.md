# What OBO017 reports on five OBO ontologies (issue #123)

OBO015 checks the *shape* of an `oboInOwl:hasDbXref` value, OBO016 the URL form, and OBO017 whether the prefix of a
`PREFIX:local` value is a database a registry knows. This page records what that last check says about real ontologies
and why the list behind it is Bioregistry's and not the Gene Ontology's.

## Inputs

Five OBO releases, fetched on 2026-12-06 and identified by their version IRI and SHA-256. They are not kept in the
repository; the commands below fetch the same files again from versioned HTTPS URLs and check their digests (the
unversioned PURLs, such as `obo/cl/cl-base.owl`, move with each release). GO's archive has no directory for the
2026-07-26 version: the `2026-08-05` release directory serves the `go.owl` whose version IRI is 2026-07-26.

| file | version IRI release | bytes | SHA-256 |
|---|---|---:|---|
| `cl-base.owl` | 2026-11-13 | 15,896,997 | `bd8254a7c1728141844eb4265b1b335f257d33676e0392086f43c1ef0015fccc` |
| `envo-base.owl` | 2026-10-23 | 7,582,775 | `9c9e73faf92eea1dcf545aac2ad5461378553598d01f78a9093f2e375a00ecb1` |
| `go.owl` | 2026-07-26 | 129,926,009 | `653ce47cd7b02304e67eb67c54d3be02ec5b0ba5e00eb7384dfa0da00f9682ec` |
| `hp-base.owl` | 2026-09-01 | 48,335,979 | `42c7e775d590837d838701d264740c79c8f343fd67ef0f5a68d6569965445558` |
| `pato-base.owl` | 2026-10-01 | 3,178,797 | `bff51a75e9be788a955a0a88c1b9a6930f23dfb3c71bbf68193d3fb69ae8535e` |

```sh
curl -fsSL -o cl-base.owl https://purl.obolibrary.org/obo/cl/releases/2026-11-13/cl-base.owl
curl -fsSL -o envo-base.owl https://purl.obolibrary.org/obo/envo/releases/2026-10-23/envo-base.owl
curl -fsSL -o hp-base.owl https://purl.obolibrary.org/obo/hp/releases/2026-09-01/hp-base.owl
curl -fsSL -o pato-base.owl https://purl.obolibrary.org/obo/pato/releases/2026-10-01/pato-base.owl
curl -fsSL -o go.owl https://release.geneontology.org/2026-08-05/ontology/go.owl
cat > SHA256SUMS <<'SUMS'
bd8254a7c1728141844eb4265b1b335f257d33676e0392086f43c1ef0015fccc  cl-base.owl
9c9e73faf92eea1dcf545aac2ad5461378553598d01f78a9093f2e375a00ecb1  envo-base.owl
653ce47cd7b02304e67eb67c54d3be02ec5b0ba5e00eb7384dfa0da00f9682ec  go.owl
42c7e775d590837d838701d264740c79c8f343fd67ef0f5a68d6569965445558  hp-base.owl
bff51a75e9be788a955a0a88c1b9a6930f23dfb3c71bbf68193d3fb69ae8535e  pato-base.owl
SUMS
shasum -a 256 -c SHA256SUMS  # fails, and the files must not be used, if any digest differs
```

The versioned URLs redirect to the projects' release assets (GitHub release files or tagged sources, GO's release
archive); the digest, not the URL, is what identifies the input.

MONDO and OBI, in the earlier survey, were not re-run: MONDO had no unknown prefix and OBI no xref.

## Method

`scripts/xref_prefix_survey.py` reads each RDF/XML file incrementally with a namespace-aware pull parser
(`xml.etree.ElementTree.iterparse`, finished elements cleared), reads every `oboInOwl:hasDbXref` value and counts it
under the first rule that applies: a URL or an `rdf:resource` (OBO016), not a `PREFIX:local` CURIE (OBO015), a prefix
the embedded list lacks, compared without regard to case (OBO017). A literal is read with its whitespace. A file that
is not well-formed or not UTF-8 stops the script with an error.

**The survey approximates the rules; it is not their output.** It counts XML occurrences of `hasDbXref`. The rules
read the RDF graph, where one value written twice on a term is one triple, an xref on an axiom annotation belongs to
the axiom's source terms, and only the linted ontology's own terms count. OBO017 is then compared with the survey
below, on the same files.

```sh
uv run python scripts/xref_prefix_survey.py cl-base.owl envo-base.owl go.owl hp-base.owl pato-base.owl
uv run ontolint --select OBO017 --max-input-bytes 1000000000 --max-triples 50000000 --format json --output x.json FILE
```

## The two candidate registries

The list reads only the keys, `synonyms` and `preferred_prefix` of the entries of the curated `bioregistry.json`; the pinned README (commit `c4b5e94b9d08…`) releases the manually curated data under CC0 1.0 and says aggregated data keep their original terms. The `obofoundry` block of an entry is metadata aligned from the OBO Foundry registry, whose terms were not verified, so it is not read: at that commit it gave only four names no other field gives (`apollo_sv`, `nif_cell`, `nif_dysfunction`, `nif_grossanatomy`), none used as an xref prefix in the five files below. Regenerating from that commit reproduces the committed list.

| | prefixes | licence | pinned |
|---|---:|---|---|
| Bioregistry `bioregistry.json` | 3,745 names (keys, synonyms, preferred prefixes) | CC0 1.0 for the manually curated data; MIT is its code | commit `c4b5e94b9d08…`, 2026-11-28 |
| Gene Ontology `db-xrefs.yaml` | 250 databases | BSD-3-Clause | commit `4672076c7a53…`, 2026-11-11 |

Unknown CURIE prefixes (values, case-insensitive) against each. **These figures, and only these, come from the earlier whole-file regex reader of 2026-11-29 (it stripped whitespace and skipped `rdf:resource` xrefs) and were not regenerated; the GO row is `go-base.owl`.** They size the difference between the two lists, 225,336 unknown values against 0 on MONDO; they are not rule output.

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

## What the survey counts (parser version, pinned files)

| ontology | xrefs | URL (OBO016) | not a CURIE (OBO015) | unknown prefix | distinct prefixes | most frequent |
|---|---:|---:|---:|---:|---:|---|
| CL | 13,481 | 1,423 | 53 | 2,862 | 15 | GOC 1,980, CCN20251031 331, GO_REF 217, FBC 199 |
| ENVO | 7,645 | 3,748 | 24 | 1,249 | 21 | USGS 543, ADL 382, Getty 131, NASA 54 |
| GO (`go.owl`) | 198,861 | 183 | 0 | 115,273 | 22 | GOC 111,344, GO_REF 3,838, MITRE 29, PubChem_Compound 23 |
| HP | 25,387 | 16,592 | 1 | 622 | 2 | HPO_CONTRIBUTOR 619, ICD-9 3 |
| PATO | 2,031 | 203 | 10 | 1,431 | 64 | PATOC 1,043, WordNet 86, thefreedictionary.com 34, url 32 |

(HP's URL column grew from 120 in the earlier reader to 16,592: its `rdf:resource` xrefs were skipped then.)

## What OBO017 reports on the same files

OBO017 gives one finding per unknown prefix, with the number of values (distinct term and value pairs in the graph) and
terms in its message.

| ontology | findings | = survey's distinct prefixes | values in the findings | survey's occurrences | terms |
|---|---:|---|---:|---:|---:|
| CL | 15 | same 15 prefixes | 2,839 | 2,862 | 2,406 |
| ENVO | 21 | same 21 | 630 | 1,249 | 623 |
| GO (`go.owl`) | 22 | same 22 | 61,067 | 115,273 | 40,793 |
| HP | 2 | same 2 | 622 | 622 | 621 |
| PATO | 64 | same 64 | 1,421 | 1,431 | 1,417 |

**The rule and the survey find the same unknown prefixes on all five files**, prefix for prefix. The values differ for
14 of the 124 prefixes, always with the rule lower: GO's `GOC` 57,150 against 111,344, ENVO's `USGS` 186 against 543
and `ADL` 191 against 382. The survey counts each XML occurrence, and the same value written on several axioms of one
term, or on a term the ontology does not own, is one pair or none in the graph; which of the two explains each
difference was not broken down. **On these five files** the survey's figure is above the rule's; it is not an
upper bound in general. A value on an `owl:Axiom` with two `owl:annotatedSource` terms is one XML occurrence and two
(term, value) pairs for the rule (as for OBO015 and OBO016): on a three-class RDF/XML file holding one such axiom, the
survey counts 1 unknown value and OBO017 reports "2 database cross-references on 2 terms". OWL 2 maps an annotated
axiom to one source, so the case is malformed, but the rule reads it as written.

## What this says

- **The prefixes are few.** 15, 21, 22, 2 and 64 distinct unknown prefixes. Nearly all the values are one convention
  per ontology: `GOC` (curators' initials, GO and CL), `GO_REF`, `HPO_CONTRIBUTOR`, `PATOC`, `CCN20251031`. These are
  not misspellings and not databases; the graph cannot tell them from one.
- **Some are errors, and per prefix they are visible.** On `go.owl`: `MetaCyx` and `MetyaCyc` (MetaCyc), `PIMD`
  (PMID), `WIki`, `GGOC`, `GOCL`, `GOV`, one value each. In PATO, `url`, `thefreedictionary.com` and `answers.com` are
  web sites written as prefixes; in ENVO `USGS`, `ADL`, `Getty` and `NASA` are institutions. One finding per value
  put these among 61,067 findings on GO; one per prefix puts them among 22.
- **Case is not compared** (`wikipedia` is `Wikipedia`). A prefix is reported as written, so `Wiki` and `WIki` are two
  findings.

## What it costs on `go.owl`

Same file, same laptop, other jobs running (other sessions ran test suites at the same time). `--timing` attributes
the engine's time to the rule (`rules_ms`); the load time includes parsing. Each report was written by the same run
(`--format json --also-write sarif=… --also-write markdown=…`). Per value is the branch before this change (`4a147cc`).

| run | results | OBO017 rule time | load | wall | peak RSS | JSON | SARIF | Markdown |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `--select OBO016` (1) | 181 | — (OBO016 18.3 s) | 143 s | 211 s | 1.63 GB | 134 KB | 218 KB | 11.5 KB |
| `--select OBO016` (2) | 181 | — (OBO016 2.3 s) | 25 s | 39 s | 2.56 GB | 134 KB | 218 KB | 11.5 KB |
| `--select OBO017` per prefix (1) | 22 | 16.8 s | 65 s | 149 s | 1.66 GB | 45 KB | 64 KB | 7.2 KB |
| `--select OBO017` per prefix (2) | 22 | 3.1 s | 42 s | 59 s | 2.34 GB | 45 KB | 64 KB | 7.2 KB |
| `--select OBO017` per value | 61,067 | 10.0 s | 29 s | 83 s | 2.24 GB | 33.7 MB | 58.8 MB | 10.7 KB |
| `--profile obo` per prefix | **10,210** (1 error, 1,001 warnings) | 9.0 s | 24 s | 146 s | 2.67 GB | 5.3 MB | 9.6 MB | 7.7 KB |
| `--profile obo` per value | **71,255** (same + 61,045) | 3.8 s | 69 s | 155 s | 2.42 GB | 39.0 MB | 68.4 MB | 7.7 KB |

- **Report size is what one finding per value cost, and it is gone.** `--profile obo` on GO crossed GitHub's 25,000
  results per SARIF run (71,255), so the upload of the whole run, its error and warnings included, would have been
  refused. Per prefix it is 10,210, OBO017 adding 22.
- **The rule's own time is seconds** (3 to 17 s here, per prefix or per value alike), against 24 to 143 s of loading.
  The spread between two identical runs (39 s and 211 s wall for OBO016) is larger than any difference between the
  rules, so this table bounds the rule's time; it does not rank the two variants.
- **Peak memory is not attributed.** It moved by up to 0.9 GB between two identical runs, more than between the
  variants, so these runs neither attribute the peak to parsing nor to a rule: the attribution is inconclusive. The
  earlier 5.1 GB against 3.4 GB was one run each and did not show one either.
- **Markdown is capped**, at about 7 to 12 KB here whatever the number of findings; the earlier claim that it was at
  least as large as JSON was wrong.

## A malformed axiom with many sources (synthetic, not the corpus)

Separate from the measurements above, and from another process: one `owl:Axiom` with *n* `owl:annotatedSource`
classes and *n* unknown-prefix values (3*n* + 2 triples) is *n*² (term, value) pairs. Before this was bounded, OBO017
stored each pair and sorted them all for three examples: at *n* = 1,200 (3,602 triples, 1.44 million pairs) the
rule took 2.2 s of thread CPU and the process peaked at 371 MB RSS (the reviewer measured 2.62 s and 392 MB). It now
keeps each holder's terms and each value's holders, both bounded by the triples, and counts the pairs: the same graph
takes 0.02 s and peaks at 51 MB; *n* = 5,000 (25 million pairs) 0.11 s and 75 MB. `tests/test_xref_prefixes.py` pins
the count and examples at *n* = 1,000 and a traced peak under 20 MB. OBO015 and OBO016 still emit one finding per
pair on such an axiom (90,000 OBO015 findings from 902 triples at *n* = 300); that is their contract, older than
OBO017 (issue draft `obo-xref-multi-source-axiom-fan-out`).

## Report volume: what is bounded and what is not

One finding per prefix bounds OBO017 by the distinct unknown prefixes as written, not by the values: 2 to 64 on the
five files. Nothing caps that number. A one-term file with 25,001 values under one unknown prefix gives one OBO017
result; with 25,001 distinct unknown prefixes it gives 25,001 results and exits 0, over GitHub's 25,000 per SARIF run
even with OBO017 alone. `--profile obo` and `--select OBO` select OBO017, so users of those selections get it with this
release; `--ignore OBO017` (or `ignored_rules` in the `--config` policy) removes it and skips its collection. A run-wide result budget is not OBO017's to
set: the default selection alone already crosses the limit on large inputs (issue draft
`sarif-run-over-github-result-limit`).

## Decisions taken and open

| | |
|---|---|
| Registry | Bioregistry (above), keys, synonyms and preferred prefixes; not the `obofoundry` block. |
| Reporting unit | **One finding per unknown prefix as written**, on the ontology (else `urn:ontolint:graph`), with counts and the first three values by term IRI. `info`, opt-in with the family, confidence `heuristic`. Proposed by the author in PR #352 after the reviewer named it a defensible option; the maintainer accepts it or asks for another by not merging. |
| Baseline identity | The rule, the ontology and the prefix. A new value with a prefix already reported changes the message only; a new prefix is a new finding. Losing value identity is the price: a baseline cannot keep one bad `GOC:` value apart from the others. |
| Local prefixes | A baseline entry, or `--ignore OBO017`, now does what a local allow-list would: one entry for `GOC` covers all 57,150 values. No policy key is added. |
| Currency | The list is committed with its commit and date in its header. A new one is `scripts/xref_prefixes.py` run on a fresh `bioregistry.json`; no check runs it. A refresh can only add names in practice, so it removes findings (the baseline entry becomes stale) and adds one only when Bioregistry drops a name. **Open:** who refreshes it and when (issue draft `xref-prefix-list-freshness-signal`). |

## Limits

- Five ontologies, one release each, not a sample of OBO. They are the ones that carry the most xrefs.
- Timings and peaks come from a shared, busy laptop: they bound the costs, they do not rank them.
- OBO017 counts the terms of each set of holders once, and looks terms up in the largest holder instead of walking it,
  so many prefixes on one malformed axiom cost time about linear in the triples (issue #384,
  `tests/test_xref_prefix_counts.py`).
  One shape still costs more: many different sets of holders that share two or more axioms with many sources each.
- A prefix being in Bioregistry says a database of that name exists, not that the local part is a valid identifier of it.
- The Bioregistry file is a snapshot of one commit; databases are added to it every week.
