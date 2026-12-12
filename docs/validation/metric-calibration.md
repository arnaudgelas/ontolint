# METRIC calibration corpus (ontolint 0.13.1)

The `METRIC001`-`METRIC013` defaults are first estimates ([`docs/metric-thresholds.md`](../metric-thresholds.md)).
This page measures them on 21 pinned, licensed public files and counts outcomes under labels that
say, for each file and rule, whether the rule *should* fire (issue #8).

**This is an exploratory snapshot, not a calibration.** Three things limit it:

- **The labels are approved, and not independent.** The maintainer approved them as the working labels (issue #152,
  `"label_status": "approved"` in the manifest), two pairs left `unknown` on purpose. The author of this page wrote them with the
  measurements in view, so every count below is still a preliminary observation conditioned on those labels,
  not a measurement of precision.
- **Most negatives are presumed.** Of the 273 (file, rule) pairs, 211 are labelled silent only
  because the file is a curated, widely reused ontology with no known aggregate problem. That is an
  assumption, not something checked in the file. Every true positive, false positive and false
  negative rests instead on a label whose reason was verified in the file (a test enforces it).
- **Recall is not measured for METRIC004 to METRIC013, except METRIC008's single case.** Only METRIC001,
  METRIC002 and METRIC003 have several files labelled `fire`; METRIC008 has one (PAO).

The results are a one-time snapshot of ontolint 0.13.1. Mandatory CI does not rerun them (the corpus needs the
network), so a later change to a rule, to ownership, to rdflib or to a default can leave them stale until
`check` runs: [`../releasing.md`](../releasing.md) runs it at every release and a weekly advisory job between
releases ([`../ci-schedule.md`](../ci-schedule.md), issue #169).

**Observed under the approved labels:**
- **METRIC001, METRIC002 and METRIC003:** no false positive, and no false negative among the
  labelled cases, which are few: 1 to 2 true positives each.
- **The other rules:** each of the 13 false positives comes from a modelling choice the rule does
  not see, not from where its limit sits. For each of the six rules concerned, only a limit that
  switches the rule off on this corpus would remove them, and for METRIC008 no limit is consistent with the labels. METRIC005 had a twelfth, DCMI Terms, caused by CLS001 not
  reading `dcam:rangeIncludes`; it went with the fix for issue #66 and METRIC005 now fires on no file.

No default is changed here, and **this snapshot must not, on its own, justify changing any METRIC
threshold, severity or confidence.** That needs two things it lacks: labels redone
independently of the measurements (issue #8), and measurements that are rerun at release (issue #31). The choices are
in "For the maintainer" below.

## Corpus

[`metric-corpus.json`](metric-corpus.json) names every file by URL, commit, path, licence and
SHA-256. No corpus file is committed. Twenty files are fixed by a commit in their URL; SKOS Core
is the W3C namespace document and is fixed by its checksum only. The script reads the manifest
through `load_manifest`, which refuses:
- an id that is not a plain file name;
- a source that is not pinned: no 64-hex SHA-256, no https URL, or a commit that is malformed or
  missing from the URL;
- a missing licence, or an id given twice;
- a label whose expectation and basis disagree.

`fetch` and `measure` also refuse a corpus file that is a symbolic link or not a regular file,
and treat one with a second hard link as missing. A file swapped for a link between that check and
the open is refused before it is read: by `O_NOFOLLOW` where the platform has it, and everywhere
by comparing the opened file with the one checked (device and inode), which is what holds on
Windows. `fetch` writes a download by renaming a new file over the old name, which replaces a
link instead of writing through it, and `measure` lints a private copy of the bytes whose
checksum it checked. So neither reads or writes outside DIR through a name in it. DIR itself is
yours: if it is a link, they follow it. These checks have run on macOS; the Windows path (no
`O_NOFOLLOW`) is exercised by a test that removes the flag, not on Windows itself.

Each `measure` run must also report on the file it was asked to lint, alone, with every METRIC
rule executed once and at most one finding each: a rule that did not run reports nothing, which
would otherwise read as a measured silence. `load_manifest` also refuses a `label_status` other
than `proposed` or `approved`, since the page prints it as the standing of the labels.

The corpus mixes:

- *known-good*: W3C and DCMI Recommendations (SOSA, SSN, PROV-O, SKOS, DCMI Terms), OBO Foundry
  ontologies (RO core, IAO, PATO base), BFO 2020, CCO 2.2, schema.org 30.1 and curated domain
  models (Software Description Ontology, MOD, Tractus-X, IDS, AutomaTCE);
- *known-poor*, for some rules only: research ontologies from the 2026-11-09 validation corpus
  whose files show the gap on reading: the MOMo food-traceability schema
  (no label, no definition, no property documentation), MFTO (no definition) and the Personality
  Assessment Ontology (no property documentation); and the Hohfeldian Rights Ontology, labelled
  only where its file is unambiguous.

There is no known-poor example for METRIC004 to METRIC013 but one (PAO, for METRIC008): no other file is
labelled `fire` for them, so their recall is not measured here, and their false-positive counts rest mostly on presumed labels.

Every rule of every file has a label, named or through `*`, and `load_manifest` refuses an entry that
leaves one out, so an omission cannot pass for a judgement. A label is `fire` or `silent` (counted),
`unknown` (assessed, left to the maintainer: 2 pairs) or `unassessed` (not looked at: 0 pairs, since issue #152 assessed
the 37 pairs of the four research files against the files and their measurements). Its `basis` is `checked` (the reason was
verified in the file: 62 pairs), `presumed` (from the file's standing: 211) or `none`.

## Method

```sh
uv run python scripts/metric_corpus.py fetch DIR     # download, refuse a changed checksum
uv run python scripts/metric_corpus.py measure DIR   # lint, rewrite the results and this page's tables
uv run python scripts/metric_corpus.py check DIR     # fail if the measurements changed
```

ontolint 0.13.1 (`f584f01`), Python 3.13.7, rdflib 7.6.0, from the locked environment, on
2026-11-13. Every file is linted alone, without `--follow-imports`, twice with `--select METRIC`:

- with the default policy, which decides whether a rule fires as shipped (**bold** below);
- with a *forced* policy (every limit at the end of its range, `metric_min_sample` 1), so that every
  rule with a non-empty population reports, and its message gives the value. A rule silent under
  the forced policy measured the boundary or had an empty population, which the run cannot tell
  apart: `0` (no member has the property), `no parent`, `no class`, `none untagged`, `no definition`.
  METRIC007 reads the ratio METRIC006 reports.

Every run exits 0 and executes all 13 rules. The results are in
[`metric-corpus-results.json`](metric-corpus-results.json); `check` reproduced them byte for byte.

## Results

<!-- metric_corpus.py: begin -->
### Measurements

Each cell is the forced measurement; **bold** means the rule fires at its default. The label is
in brackets: `F` expected to fire, `S` expected silent (`Sp`: presumed from the file's standing,
not checked), `?` assessed and left open, `-` not assessed. A cell whose outcome contradicts its
label is marked FP or FN.

| File | METRIC001 | METRIC002 | METRIC003 | METRIC004 | METRIC005 | METRIC006 | METRIC007 | METRIC008 | METRIC009 | METRIC010 | METRIC011 | METRIC012 | METRIC013 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `bfo-2020-core.ttl` | 0 [Sp] | 0 [Sp] | 0 [Sp] | 2.19 over 16 [Sp] | 0 [Sp] | 40 / 36 [Sp] | 40 / 36 [Sp] | 0 [Sp] | none untagged [Sp] | 0 [Sp] | 0 [Sp] | 28.06 over 36 [Sp] | 0 [Sp] |
| `ro-core.owl` | 0 [Sp] | 0 [Sp] | 2 / 25 [Sp] | no parent [Sp] | 0 [Sp] | no class [Sp] | no class [Sp] | 10 / 24 [Sp] | none untagged [Sp] | 0 [Sp] | 0 [Sp] | no definition [Sp] | 16 / 76 [Sp] |
| `cco-merged.ttl` | 0 [Sp] | 0 [Sp] | 1 / 172 [Sp] | 3.30 over 382 [Sp] | 0 [Sp] | 148 / 1400 [Sp] | 148 / 1400 [Sp] | 1 / 148 [Sp] | none untagged [Sp] | 303 / 1667 [Sp] | 0 [Sp] | 21.59 over 1400 [Sp] | 1 / 2020 [Sp] |
| `iao.owl` | 0 [Sp] | 13 / 210 [Sp] | 10 / 57 [Sp] | 4.07 over 45 [Sp] | 0 [Sp] | 23 / 210 [Sp] | 23 / 210 [Sp] | 4 / 23 [Sp] | 255 / 267 [Sp] | 16 / 230 [Sp] | 0 [Sp] | 24.69 over 197 [Sp] | 16 / 457 [Sp] |
| `pato-base.owl` | 0 [Sp] | 959 / 2931 [Sp] | 0 [Sp] | 4.36 over 521 [Sp] | 0 [Sp] | **0 / 2931** [S FP] | 0 / 2931 [Sp] | 0 [Sp] | **0 / 2847** [S FP] | 0 [Sp] | 0 [Sp] | 19.33 over 1972 [Sp] | 0 [Sp] |
| `sosa.ttl` | 0 [Sp] | 0 [Sp] | 0 [Sp] | no parent [Sp] | 0 [Sp] | 23 / 13 [Sp] | 23 / 13 [Sp] | 0 [Sp] | none untagged [Sp] | 0 [Sp] | 0 [Sp] | 31.69 over 13 [Sp] | 1 / 55 [Sp] |
| `ssn.ttl` | 0 [Sp] | 0 [Sp] | 0 [Sp] | no parent [Sp] | 0 [Sp] | 15 / 6 [Sp] | 15 / 6 [Sp] | **15 / 15** [S FP] | none untagged [Sp] | 0 [Sp] | 1 [Sp] | 19.50 over 6 [Sp] | 10 / 81 [Sp] |
| `prov-o.ttl` | 0 [Sp] | 0 [Sp] | 10 / 65 [Sp] | 3.11 over 9 [Sp] | 0 [Sp] | 50 / 30 [Sp] | 50 / 30 [Sp] | 1 / 50 [Sp] | **1 / 80** [S FP] | 0 [Sp] | 0 [Sp] | 42.20 over 30 [Sp] | 0 [Sp] |
| `skos-core.rdf` | 0 [Sp] | 0 [Sp] | 0 [Sp] | 1.00 over 1 [Sp] | 0 [Sp] | 18 / 4 [Sp] | 18 / 4 [Sp] | 1 / 18 [S] | none untagged [Sp] | 0 [Sp] | 0 [Sp] | 10.00 over 4 [Sp] | 0 [Sp] |
| `schemaorg-30.1.ttl` | 0 [Sp] | 0 [Sp] | 0 [Sp] | 5.37 over 183 [Sp] | 0 [Sp] | 1538 / 939 [Sp] | 1538 / 939 [Sp] | 0 [Sp] | **7 / 2477** [S FP] | 10 / 992 [Sp] | 0 [Sp] | 22.19 over 939 [Sp] | 0 [Sp] |
| `sdo-1.9.0.ttl` | 0 [Sp] | 0 [Sp] | 0 [Sp] | 1.62 over 8 [Sp] | 0 [Sp] | 103 / 25 [Sp] | 103 / 25 [Sp] | 1 / 103 [Sp] | 125 / 128 [Sp] | 8 / 139 [Sp] | 0 [Sp] | 21.80 over 25 [Sp] | 0 [Sp] |
| `mod.ttl` | 0 [Sp] | 0 [Sp] | 0 [Sp] | 2.00 over 2 [Sp] | 0 [Sp] | 68 / 15 [Sp] | 68 / 15 [Sp] | 0 [Sp] | none untagged [Sp] | 8 / 104 [Sp] | 0 [Sp] | 14.80 over 15 [Sp] | 0 [Sp] |
| `automatce-base.ttl` | 0 [Sp] | 0 [Sp] | 0 [Sp] | 1.70 over 27 [Sp] | 0 [Sp] | **11 / 309** [S FP] | 11 / 309 [Sp] | 0 [Sp] | none untagged [Sp] | **271 / 331** [S FP] | 0 [Sp] | 16.94 over 309 [Sp] | 0 [Sp] |
| `mfto.ttl` | 0 [S] | **18 / 18** [F] | 2 / 2 [S] | no parent [S] | 4 / 18 [?] | 2 / 18 [?] | 2 / 18 [S] | 2 / 2 [S] | none untagged [S] | **14 / 14** [S FP] | 2 [S] | no definition [S] | 0 [S] |
| `rights-ontology.ttl` | 0 [S] | 0 [S] | 0 [S] | 2.50 over 4 [S] | 1 / 12 [S] | **0 / 12** [S FP] | 0 / 12 [S] | 0 [S] | none untagged [S] | 0 [S] | 0 [S] | 22.67 over 12 [S] | 0 [S] |
| `pao.owl` | 0 [S] | 10 / 103 [S] | **13 / 13** [F] | **13.57 over 7** [S FP] | 0 [S] | 13 / 103 [S] | 13 / 103 [S] | **10 / 13** [F] | none untagged [S] | 12 / 107 [S] | 2 [S] | 12.11 over 93 [S] | 0 [S] |
| `ids-ontology.ttl` | 0 [Sp] | 0 [Sp] | 0 [Sp] | no parent [Sp] | 0 [Sp] | no class [Sp] | no class [Sp] | 0 [Sp] | none untagged [Sp] | 0 [Sp] | **80** [S FP] | no definition [Sp] | 2 / 16 [Sp] |
| `tractusx-ontology.ttl` | 0 [Sp] | 0 [Sp] | 2 / 156 [Sp] | 2.60 over 10 [Sp] | 0 [Sp] | 139 / 32 [Sp] | 139 / 32 [Sp] | 0 [Sp] | 183 / 186 [Sp] | 6 / 236 [Sp] | 0 [Sp] | 15.72 over 32 [Sp] | 0 [Sp] |
| `tractusx-taxonomy.ttl` | 0 [Sp] | 0 [Sp] | 0 [Sp] | no parent [Sp] | 0 [Sp] | no class [Sp] | no class [Sp] | 0 [Sp] | none untagged [Sp] | 0 [Sp] | 0 [Sp] | no definition [Sp] | 0 [Sp] |
| `food-traceability.ttl` | **43 / 43** [F] | **43 / 43** [F] | **31 / 31** [F] | 6.00 over 3 [S] | 0 [S] | 31 / 43 [S] | 31 / 43 [S] | **31 / 31** [S FP] | none untagged [S] | 0 [S] | 0 [S] | no definition [S] | 58 / 137 [S] |
| `dcterms.ttl` | 0 [Sp] | 0 [Sp] | 0 [Sp] | 2.00 over 4 [Sp] | 1 / 22 [S] | 55 / 22 [Sp] | 55 / 22 [Sp] | 0 [Sp] | none untagged [Sp] | 3 / 11 [Sp] | 0 [Sp] | 10.91 over 22 [Sp] | 0 [Sp] |

### Outcomes under the approved labels

Counts of (file, rule) pairs. A true negative is *checked* when its label's reason was verified in
the file, *presumed* when it rests on the file's standing alone.

| Rule | Fires (of 21) | True positive | False positive | True negative, checked | True negative, presumed | False negative | Left open | Not assessed |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| METRIC001 | 1 | 1 | 0 | 3 | 17 | 0 | 0 | 0 |
| METRIC002 | 2 | 2 | 0 | 2 | 17 | 0 | 0 | 0 |
| METRIC003 | 2 | 2 | 0 | 2 | 17 | 0 | 0 | 0 |
| METRIC004 | 1 | 0 | 1 | 3 | 17 | 0 | 0 | 0 |
| METRIC005 | 0 | 0 | 0 | 4 | 16 | 0 | 1 | 0 |
| METRIC006 | 3 | 0 | 3 | 2 | 15 | 0 | 1 | 0 |
| METRIC007 | 0 | 0 | 0 | 4 | 17 | 0 | 0 | 0 |
| METRIC008 | 3 | 1 | 2 | 3 | 15 | 0 | 0 | 0 |
| METRIC009 | 3 | 0 | 3 | 4 | 14 | 0 | 0 | 0 |
| METRIC010 | 2 | 0 | 2 | 3 | 16 | 0 | 0 | 0 |
| METRIC011 | 1 | 0 | 1 | 4 | 16 | 0 | 0 | 0 |
| METRIC012 | 0 | 0 | 0 | 4 | 17 | 0 | 0 | 0 |
| METRIC013 | 0 | 0 | 0 | 4 | 17 | 0 | 0 | 0 |

### The approved labels

| File | Rules | Label | Basis | Why |
| --- | --- | --- | --- | --- |
| `bfo-2020-core.ttl` | all | silent | presumed | ISO/IEC 21838-2 upper ontology. Curated and widely reused; no aggregate quality problem is known for it. |
| `ro-core.owl` | all | silent | presumed | An OBO Foundry ontology, curated and widely reused; no aggregate quality problem is known for it. |
| `cco-merged.ttl` | all | silent | presumed | Curated and widely reused; no aggregate quality problem is known for it. |
| `iao.owl` | all | silent | presumed | An OBO Foundry ontology, curated and widely reused; no aggregate quality problem is known for it. |
| `pato-base.owl` | every other rule | silent | presumed | An OBO Foundry ontology, curated and widely reused; no aggregate quality problem is known for it. |
| `pato-base.owl` | METRIC006 | silent | checked | A quality taxonomy by design: its relations come from RO, so it owns none. |
| `pato-base.owl` | METRIC009 | silent | checked | Untagged labels are the OBO convention. An English-only vocabulary whose untagged labels are a deliberate convention, not a defect. |
| `sosa.ttl` | all | silent | presumed | A W3C Recommendation vocabulary, reviewed and widely reused; no aggregate quality problem is known for it. |
| `ssn.ttl` | every other rule | silent | presumed | A W3C Recommendation vocabulary, reviewed and widely reused; no aggregate quality problem is known for it. |
| `ssn.ttl` | METRIC008 | silent | checked | SSN states its signatures as class restrictions instead of global domains and ranges, by design. |
| `prov-o.ttl` | every other rule | silent | presumed | A W3C Recommendation vocabulary, reviewed and widely reused; no aggregate quality problem is known for it. |
| `prov-o.ttl` | METRIC009 | silent | checked | An English-only vocabulary whose untagged labels are a deliberate convention, not a defect. |
| `skos-core.rdf` | every other rule | silent | presumed | A W3C Recommendation vocabulary, reviewed and widely reused; no aggregate quality problem is known for it. |
| `skos-core.rdf` | METRIC008 | silent | checked | The SKOS Reference leaves domains and ranges open on purpose; sub-properties inherit them from skos:semanticRelation. |
| `schemaorg-30.1.ttl` | every other rule | silent | presumed | Curated and widely reused; no aggregate quality problem is known for it. |
| `schemaorg-30.1.ttl` | METRIC009 | silent | checked | An English-only vocabulary whose untagged labels are a deliberate convention, not a defect. |
| `sdo-1.9.0.ttl` | all | silent | presumed | Curated and widely reused; no aggregate quality problem is known for it. |
| `mod.ttl` | all | silent | presumed | Curated and widely reused; no aggregate quality problem is known for it. |
| `automatce-base.ttl` | every other rule | silent | presumed | Curated and widely reused; no aggregate quality problem is known for it. |
| `automatce-base.ttl` | METRIC006 | silent | checked | An ODK base release: its relations are imported from PMD core and RO, not owned. |
| `automatce-base.ttl` | METRIC010 | silent | checked | An application ontology that extends PMD core and BFO by subclassing: reuse by design. |
| `mfto.ttl` | METRIC001 | silent | checked | Every class is labelled. |
| `mfto.ttl` | METRIC002 | fire | checked | No class has a definition (18 of 18). |
| `mfto.ttl` | METRIC003 | silent | checked | 2 properties, below metric_min_sample (10): the gate silences the rule, and two properties cannot support a conclusion. Both are undocumented. |
| `mfto.ttl` | METRIC004 | silent | checked | None of its 14 subclass assertions points to an owned class (every parent is a BFO class), so there is no fan-out to measure. |
| `mfto.ttl` | METRIC005 | unknown | checked | 4 of 18 classes (22%) have no parent or subclass (sex, process of birth, two MFQ variables): unfinished alignment under BFO or deliberate, and the limit 0.3 is the question, so the label is the maintainer's. |
| `mfto.ttl` | METRIC006 | unknown | checked | 2 relation properties for 18 classes (0.11, limit 0.1) and neither has a domain or a range: a survey-variable model that may need no relations, or an unfinished one. |
| `mfto.ttl` | METRIC007 | silent | checked | 0.11 relation properties per class, far below the upper limit of 5. |
| `mfto.ttl` | METRIC008 | silent | checked | 2 properties, below metric_min_sample (10): the gate silences the rule. Both lack a domain and a range. |
| `mfto.ttl` | METRIC009 | silent | checked | All 18 labels carry the language tag @en. |
| `mfto.ttl` | METRIC010 | silent | checked | Every class sits under a BFO class: alignment to an upper ontology is the intended reuse. |
| `mfto.ttl` | METRIC011 | silent | checked | 2 imports (BFO classes-only and RO core). |
| `mfto.ttl` | METRIC012 | silent | checked | No class has a definition, so there is no length to measure; the defect is METRIC002's, labelled fire. |
| `mfto.ttl` | METRIC013 | silent | checked | Every blank-node subject (13 of 35 subjects) is structural; the rule counts none of them (measured 0). |
| `rights-ontology.ttl` | METRIC001 | silent | checked | Every class is labelled. |
| `rights-ontology.ttl` | METRIC002 | silent | checked | Every class is defined. |
| `rights-ontology.ttl` | METRIC003 | silent | checked | No owned property, so no population. |
| `rights-ontology.ttl` | METRIC004 | silent | checked | 2.5 subclasses per parent on average over 4 parents, far below 8. |
| `rights-ontology.ttl` | METRIC005 | silent | checked | 1 of 12 classes is unconnected. |
| `rights-ontology.ttl` | METRIC006 | silent | checked | No owned relation by design: its 28 restrictions all use one property, BFO has part (BFO_0000051), from the upper ontology it imports. The same reuse as PATO's, checked in the file. |
| `rights-ontology.ttl` | METRIC007 | silent | checked | No owned relation, ratio 0. |
| `rights-ontology.ttl` | METRIC008 | silent | checked | No owned object or datatype property, so no population. |
| `rights-ontology.ttl` | METRIC009 | silent | checked | All 12 labels carry the language tag @en. |
| `rights-ontology.ttl` | METRIC010 | silent | checked | No subclass, domain or range reference to a foreign namespace. |
| `rights-ontology.ttl` | METRIC011 | silent | checked | No owl:imports. |
| `rights-ontology.ttl` | METRIC012 | silent | checked | All 12 classes are defined, 22.7 words on average, far above 4. |
| `rights-ontology.ttl` | METRIC013 | silent | checked | Every blank-node subject (99 of 112) is structural, restriction and list nodes; the rule counts none of them (measured 0). |
| `pao.owl` | METRIC001 | silent | checked | Every class is labelled. |
| `pao.owl` | METRIC002 | silent | checked | Most classes are defined (93 of 103). |
| `pao.owl` | METRIC003 | fire | checked | None of its 13 owned properties is documented. |
| `pao.owl` | METRIC004 | silent | checked | The 50 subclasses of one parent are named questionnaires (Absorption, Achievement via Independence, Adjective, ... Questionnaire) and its next two parents have 9 and 8: a catalogue of instruments is flat by nature, so a default that fires on it (13.57) is a false positive. Verified in the file; a different reading is legitimate. |
| `pao.owl` | METRIC005 | silent | checked | No orphan class. |
| `pao.owl` | METRIC006 | silent | checked | 13 owned relation properties for 103 classes (0.126), and 132 restrictions in the file: relations exist, though the limit 0.1 is close. |
| `pao.owl` | METRIC007 | silent | checked | 0.126 relation properties per class, far below 5. |
| `pao.owl` | METRIC008 | fire | checked | 15 of the 18 declared properties have neither a domain nor a range, and 9 of those appear in no restriction either, so they carry no signature at all: an unfinished research ontology (the rule counts 10 of 13 owned). Counted in the file. |
| `pao.owl` | METRIC009 | silent | checked | All labels carry a language tag but one class (112 of 113). |
| `pao.owl` | METRIC010 | silent | checked | 12 of 107 references are foreign (0.11), against a limit of 0.5. |
| `pao.owl` | METRIC011 | silent | checked | 2 imports. |
| `pao.owl` | METRIC012 | silent | checked | The 93 defined classes average 12.1 words, above 4. |
| `pao.owl` | METRIC013 | silent | checked | Every blank-node subject (138 of 272) is structural, restriction and list nodes; the rule counts none of them (measured 0). |
| `ids-ontology.ttl` | every other rule | silent | presumed | Curated and widely reused; no aggregate quality problem is known for it. |
| `ids-ontology.ttl` | METRIC011 | silent | checked | The 80 imports are the model's own modules, by relative IRI: a modular header, not 80 dependencies. |
| `tractusx-ontology.ttl` | all | silent | presumed | Curated and widely reused; no aggregate quality problem is known for it. |
| `tractusx-taxonomy.ttl` | all | silent | presumed | A SKOS taxonomy: no class or property, so no METRIC rule has anything to judge. |
| `food-traceability.ttl` | METRIC001 | fire | checked | No class has a label: a diagram export that was never annotated. |
| `food-traceability.ttl` | METRIC002 | fire | checked | No class has a definition. |
| `food-traceability.ttl` | METRIC003 | fire | checked | No property is documented. |
| `food-traceability.ttl` | METRIC004 | silent | checked | 6.0 subclasses per parent on average over 3 parents, below 8. |
| `food-traceability.ttl` | METRIC005 | silent | checked | No orphan class. |
| `food-traceability.ttl` | METRIC006 | silent | checked | 31 relation properties for 43 classes (0.72): relations are the content of this model. |
| `food-traceability.ttl` | METRIC007 | silent | checked | 0.72 relation properties per class, far below 5. |
| `food-traceability.ttl` | METRIC008 | silent | checked | MOMo states its signatures as scoped restrictions (109 of them) instead of global domains and ranges, by design. |
| `food-traceability.ttl` | METRIC009 | silent | checked | No class has a label, so there is no labelled population; the defect is METRIC001's, labelled fire. |
| `food-traceability.ttl` | METRIC010 | silent | checked | No foreign reference. |
| `food-traceability.ttl` | METRIC011 | silent | checked | No owl:imports. |
| `food-traceability.ttl` | METRIC012 | silent | checked | No class has a definition, so there is no length to measure; the defect is METRIC002's, labelled fire. |
| `food-traceability.ttl` | METRIC013 | silent | checked | 58 of 137 subjects (0.42, limit 0.6) are non-structural blank nodes: 42 are CoModIDE diagram-layout annotations (entityPositionX and Y) and 16 are anonymous inverse-property expressions. A tool artefact, not a hidden individual; counted in the file. |
| `dcterms.ttl` | every other rule | silent | presumed | A DCMI Recommendation. Curated and widely reused; no aggregate quality problem is known for it. |
| `dcterms.ttl` | METRIC005 | silent | checked | The classes that are targets of dcam:rangeIncludes are connected, not orphans, and CLS001 reads that predicate since #66: 1 of 22 (BibliographicResource) is an orphan, 0.045. |
<!-- metric_corpus.py: end -->

## Reading the false positives

| Rule | Files | Why the rule fires | Would another default help? |
| --- | --- | --- | --- |
| METRIC006 | PATO base (0 / 2931), AutomaTCE base (11 / 309) | Both own no or few relations because they reuse RO and PMD core: the rule counts owned properties only. | No: 0 fires at any limit above 0, and CCO (0.106), IAO (0.110) and MFTO (0.111) sit just above 0.1. |
| METRIC008 | SSN (15 / 15), MOMo food traceability (31 / 31) | SSN and MOMo state signatures as class restrictions (73 and 109). The rule reads neither. SKOS (12 / 18 at definition version 1) gave them to `skos:semanticRelation`, which its sub-properties inherit: since issue #339 the measurement follows `rdfs:subPropertyOf` (definition version 2, 1 / 18) and SKOS no longer fires. | No: both are at 1.0, which only the limit 1.0 (the rule off) leaves silent. |
| METRIC009 | PATO base (0.00), schema.org (0.003), PROV-O (0.013) | English-only vocabularies with untagged labels, the OBO and W3C convention. | No: every tagged file is above 0.95 and every untagged one below 0.02. The rule separates the two conventions perfectly; the question is whether untagged is a defect. |
| METRIC010 | AutomaTCE base (271 / 331), MFTO (14 / 14) | Both place their classes under BFO or PMD core classes: alignment to an upper ontology, which the rule counts as foreign. | No: MFTO is at 1.0, which only the limit 1.0 (the rule off) leaves silent; every other file is at most 0.27. |
| METRIC011 | IDS header (80 imports) | Its 86 `owl:imports` (80 distinct IRIs) all name the model's own modules by relative IRI; only `--follow-imports` subtracts resolved imports. | No limit below 80 that a modular header would not cross. |

METRIC004's only finding (PAO, 13.57: 50 questionnaires under one parent) is left unlabelled: a
catalogue may be flat on purpose. METRIC006 on the Rights Ontology (0 relations for 12 classes) and
METRIC008 on PAO (10 of 13) are left unlabelled for the same reason.

## Margins

The closest silent value to each default, and the closest firing one, where the corpus has them.
A value below the sample gate (`metric_min_sample`, 10 terms) is left out.

| Rule | Default | Closest silent | Closest firing |
| --- | --- | --- | --- |
| METRIC001 | > 0.5 | 0, every other file | 1.0, food traceability |
| METRIC002 | > 0.5 | 0.33, PATO base | 1.0, MFTO and food traceability |
| METRIC003 | > 0.5 | 0.18, IAO | 1.0, PAO and food traceability |
| METRIC004 | > 8.0 | 6.0, food traceability | 13.57, PAO |
| METRIC005 | > 0.3 | 0.22, MFTO | none |
| METRIC006 | < 0.1 | 0.106, CCO | 0.036, AutomaTCE base |
| METRIC007 | > 5.0 | 4.53, MOD | none |
| METRIC008 | > 0.5 | 0.42, RO core | 0.67, SKOS |
| METRIC009 | < 0.5 | 0.955, IAO | 0.013, PROV-O |
| METRIC010 | > 0.5 | 0.27, DCMI Terms | 0.82, AutomaTCE base |
| METRIC011 | > 10 | 2, MFTO and PAO | 80, IDS header |
| METRIC012 | < 4.0 | 10.0, SKOS | none |
| METRIC013 | > 0.6 | 0.42, food traceability | none |

## Decided (issue #152)

1. **The labels are approved** as they stand in `metric-corpus.json` (`label_status` is `approved`): 62 pairs checked in the file, 211
   presumed from the file's standing, two left `unknown` (METRIC005 and METRIC006 on MFTO), which take no part in any count. A changed
   label changes only the counts, never a measurement. The presumed ones remain the weakest evidence.
2. **The open labels are decided**: METRIC004 on PAO `silent` (a flat catalogue of 50 named questionnaires), METRIC006 on the Rights Ontology
   `silent` (it reuses BFO's has-part and owns no relation), METRIC008 on PAO `fire` (15 of 18 properties carry no signature).
3. **No default is changed here.** Nothing observed argues for changing METRIC001, METRIC002 or METRIC003, but 1 or 2 true
   positives each, against mostly presumed negatives, cannot confirm their limits either. METRIC008's sweep prefers a limit of 1.0, which
   would miss its one `fire` file: one true positive against three false positives is evidence about the rule (a property used in a
   restriction counts as unsigned), not about the limit, and the same holds for the other five rules with false positives; each would need
   a scope change (reading restrictions, `dcam:` or inherited signatures, upper-ontology alignment, own-module imports), a product decision
   for its own issue. No threshold, severity or confidence changes on this snapshot alone.
4. **Known-poor files stay missing** for METRIC004 to METRIC013 but one (PAO, METRIC008): their recall is accepted as unmeasured. The ten
   candidates of `metric-candidates.md` stay unlabelled candidates; a synthetic fixture shows a boundary, not a real ontology.
5. **Rerun or retire the snapshot.** `check` runs at every release and weekly (issue #169) and says when the results
   are stale; a stale snapshot is rerun with `measure` and reviewed, not left.
