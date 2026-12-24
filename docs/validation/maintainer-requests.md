# Asking the maintainers of CCO, EMMO and automatce to review the closure findings

Issue #330, part of the epic #39. [`closure-review.md`](closure-review.md) is the review this repository can do and check
itself. It found no false positive of a rule. Whether a finding is something the ontology's own maintainers would act on, or
a convention they chose, only they can say. This page holds the three requests and the place where each answer is
recorded. A request is ready to post only once step 3 below has been run on the day it is sent: the drafts are measured at
pinned commits and go stale as the upstreams move.

**Nothing on this page has been sent.** Each request posts on a repository that is not this one, in the name of the
ontolint maintainer, so whether to send it and what to say is that person's decision. The texts below are drafts for that
decision, not an announcement.

## What is asked, and what is not

* Only findings that are true for the ontology are asked about. What the review found in ontolint itself (the defect in the
  ownership of a closure, and the decisions D1 to D3 on OWL005 and OWL006, IRI004 and LEX015) was ontolint's to settle and
  was settled there; it is not put to anyone.
* LEX002 on the CCO named individuals (301) is not asked: it is a decision of ontolint's about individuals, and CCO-style unit
  individuals can be baselined.
* GOV001 on EMMO (22) is not asked. Every one of the 22 findings is a reference *from* a term that is itself deprecated (5
  deprecated annotation properties under the deprecated `metrologicalReference`, and 17 uses of the deprecated `elucidation`
  and `note` on deprecated annotation properties of `foundation/annotations-deprecated.ttl`). Whether GOV001 should report
  that is a question about the rule, so it is ontolint's.
* LEX002 (202) and LEX020 (41) on EMMO are left out of the EMMO request: lists that long are not read, and 19 of the 41
  LEX020 findings are on the deprecated annotation properties above. The automatce request keeps its LEX002 because there
  it is one group (56 concepts of one classification).
* LEX020 on automatce (15) is not asked. The repeated text ("Expected value datatype: …; expected unit: …") is an
  `rdfs:comment`, and each of the 51 terms the 15 findings name has a `skos:definition` of its own. The finding exists
  because LEX020 reads `rdfs:comment` as a definition, which is a question about the rule.
* GOV001 on automatce (27) is not asked. 14 findings are PMDCo's own `DifferentIndividuals` axiom over `PMD_0020006` to
  `PMD_0020019`, in the ODK-extracted module `src/ontology/imports/pmdco_import.owl` (line 4713), which the run reports
  under the root file `automatce-edit.owl`. The 13 others (`rdfs:subClassOf` a deprecated PMDCo class) are no longer
  reported on automatce's `main` (`c6a6eeb`). What is left is about PMDCo, not AUTOMATCE.
* The informative findings (thresholds, style conventions) are left out except where noted. A request that lists 40
  preferences is not read.
* Each request says that the measurement is at a pinned commit, which is older than the default branch of the upstream, so
  a finding may be fixed already.

## How to send a request

1. Read the draft and the upstream's own contribution guidance (named in each section). Change what is wrong or what you
   would not say.
2. Check that the counts still hold: `uv run python scripts/corpus.py fetch DIR` then `uv run python scripts/corpus_counts.py check DIR`
   exits 0 (Docker is needed for automatce). If the rules or the ontolint version have moved, update the version and the
   counts in the draft first.
3. Run the request's command on a clone of the upstream's **default branch** too, and take out of the draft what is no
   longer reported there: step 2 checks the pinned commit only. On 2026-12-24 automatce's `main` (`c6a6eeb`) was 4
   commits ahead of the pin ("cleaning up hierarchy to match up pmdco 3.1.2"). They change four components
   (`dismantling_information`, `engineering_data`, `material_data`, `transactional_data`) and `imports/pmdco_import.owl`,
   but not `automatce-edit.owl`, `product_data`, `sustainability_data` or `usage_data`. The same command on `c6a6eeb`
   reports 93 findings, not 109: GOV001 27 to 14 and LEX020 15 to 12. LEX002 (56), LEX015 (2) and LEX016 (1), the
   findings asked about, are unchanged. CCO's `develop` (8 commits ahead) and EMMO's `master` (3 ahead) changed none of
   the findings cited.
4. Post it from the maintainer's own account. Copy the link of the issue or discussion into the table at the end of this
   page, with the date, in the same commit as any other change to this page.
5. When the upstream answers, write the answer in the table (a link and one line, not a copy) and what was done in
   ontolint, if anything.
6. After 30 days without an answer, write "no answer" and the date. The request blocks nothing.

The version to name in a request is the one that holds the counts below: they need the fixes of #339, #340 and #341, which
the 0.19.0 release does not have (it has the ownership fix of #328). Run on the same pinned commits, 0.19.0 reports 340
findings on CCO (one more, IRI004) and 594 on EMMO, not 339 and 379. Until a release carries them, the drafts install
ontolint from the commit that was measured, which still prints `ontolint 0.19.0`; the drafts say so.

## CCO: `CommonCoreOntology/CommonCoreOntologies`

Venue: a **GitHub Discussion**, in the category "Ontology Terms and Class Schema". CCO's contribution guide (`documentation/contributing/README.md`, "Forums") keeps the issue
tracker for "specific, targeted suggestions" with a proposed solution, sends "open-ended comments or questions" to the
discussion board, and says that posts which do not follow this "will be removed or converted to a discussion". This
request is a question. If it is posted as an issue instead, use the "CCO issue" form (added on 2026-12-22) and give a
proposed change for each item. Default branch `develop`, licence BSD-3-Clause.

> **Title:** Review request: 31 findings from an offline linter run on `AllCoreOntology.ttl`
>
> Hello, and thank you for CCO. I maintain an open-source ontology linter, [ontolint](https://github.com/arnaudgelas/ontolint),
> and I use CCO as one of the pinned ontologies I check it against. Each finding below was checked against the merged
> graph of the closure ([the review, as recorded at the measured ontolint commit](https://github.com/arnaudgelas/ontolint/blob/3cf1407456af4f91ffabbdfa9ce2f8d6b14a067d/docs/validation/closure-review.md)),
> and I am not asking you to fix anything. I would like to know which of the findings below you would call correct, so that
> I know what the linter should and should not say about an ontology like yours.
>
> Measured at commit `662f3a6fbb4de40804f970863e0ac0dbd2153460`, which is older than `develop`: please ignore what is fixed.
> ontolint is installed from commit `3cf1407`, which comes after the 0.19.0 release and still prints 0.19.0; the release
> itself gives one more finding.
>
> ```
> git clone https://github.com/CommonCoreOntology/CommonCoreOntologies && cd CommonCoreOntologies
> git checkout 662f3a6fbb4de40804f970863e0ac0dbd2153460
> uvx --from "git+https://github.com/arnaudgelas/ontolint@3cf1407456af4f91ffabbdfa9ce2f8d6b14a067d" ontolint \
>   src/cco-merged/AllCoreOntology.ttl --follow-imports --import-root . \
>   --catalog src/cco-merged/catalog-v001.xml --fail-on never
> ```
>
> That run reports 339 findings. These 31 are the ones I am asking about: (LEX016, 23), (OWL005, 3), (OWL006, 2) and three
> header findings.
>
> 1. **Alternative label equal to another term's label (LEX016, 23).** 19 of them follow one pattern: a class labelled
>    "Material Copy of a X" has the alternative label "X", which is the label of another class. For example `ont00000064`
>    "Material Copy of a Book" has "Book", the label of `ont00002040`; `ont00000069` has "Transcript" (`ont00002041`);
>    `ont00000189` has "Certificate" (`ont00002002`), all in `ArtifactOntology.ttl`. The other four are "Unguided Rocket"
>    and "Rocket", "Explosive Mine" and "Mine", "Attitude Control Artifact Function" and "Orientation Control Artifact
>    Function", and, in `QualityOntology.ttl`, "Pitch Orientation" and "Pitch". Is one name for both classes intended?
> 2. **Datatype properties with no asserted domain or range (OWL005, 3) (OWL006, 2).** `ont00001763` "has altitude value"
>    (no domain and no range), `ont00001764` "has longitude value" and `ont00001766` "has latitude value" (no domain) in
>    `GeospatialOntology.ttl`, and `ont00001771` "has date value" (no range) in `InformationEntityOntology.ttl`. None
>    inherits one from a super-property. Is the omission deliberate?
> 3. **Header metadata on `AllCoreOntology` (GOV004, ONT005, GOV017).** No contact, publisher or maintainer; no creator and
>    no `dcterms:created`; a version with no review or approval metadata. Informative only.
>
> A reply of "intended" is as useful as a fix. If you would rather not be asked, tell me and I will not ask again.

## EMMO: `emmo-repo/EMMO`

Venue: a GitHub issue. EMMO's governance document (`doc/EMMO_governance.md`, "Community contributions and interactions")
says requests are raised as issues, to be managed by the EMMO Editors; there is no `CONTRIBUTING.md` or issue template.
Discussions are also on. Default branch `master`, licence CC-BY-4.0.

> **Title:** Review request: findings from an offline linter run on EMMO 1.0.4
>
> Hello, and thank you for EMMO. I maintain an open-source ontology linter, [ontolint](https://github.com/arnaudgelas/ontolint),
> and EMMO is one of the pinned ontologies I check it against (the closure of `emmo.ttl`, 43 files). Each finding below was
> checked against the merged graph of the closure ([the review, as recorded at the measured ontolint commit](https://github.com/arnaudgelas/ontolint/blob/3cf1407456af4f91ffabbdfa9ce2f8d6b14a067d/docs/validation/closure-review.md)),
> and I am not asking for any change. I would like to know which of the ones below you would call correct, so that the
> linter says only what is useful about an ontology built the way EMMO is.
>
> Measured at commit `ad9b707c2e368aaa9f5b90da83818d6fcf6a661c`, which is older than `master`: please ignore what is fixed.
> ontolint is installed from commit `3cf1407`, which comes after the 0.19.0 release and still prints 0.19.0; the release
> itself gives different counts on EMMO.
>
> ```
> git clone https://github.com/emmo-repo/EMMO && cd EMMO
> git checkout ad9b707c2e368aaa9f5b90da83818d6fcf6a661c
> uvx --from "git+https://github.com/arnaudgelas/ontolint@3cf1407456af4f91ffabbdfa9ce2f8d6b14a067d" ontolint \
>   emmo.ttl --follow-imports --import-root . --catalog catalog-v001.xml --fail-on never
> ```
>
> That run reports 379 findings. These are the ones I am asking about (the IRIs are `https://w3id.org/emmo#`).
>
> 1. **Deprecated with neither a replacement nor a reason (GOV008, 13).** For example `EMMO_1246b120_abbe_4840_b0f8_3e4348b24a17`,
>    `EMMO_157fdf31_6387_42be_8e72_10530519214a`, `EMMO_31252f35_c767_4b97_a877_1235076c3e13`. Their notes are `elucidation`
>    and `note`, which ontolint does not read as a reason. Is there a convention I should read as one?
> 2. **Subclass edges implied by another asserted path (CLS004, 26).** For example `EMMO_0b3295fa_f4bf_4f83_a603_9d98c03da5bb`
>    to `EMMO_dae32a4a_d8da_4047_81b0_36a9713fdce1`, `EMMO_137c6f65_f393_43ca_9c6d_ac765de56a5a` to
>    `EMMO_3b1b64d1_60c9_4689_a300_eb9cd56e368b` (both in `disciplines/isq.ttl`, where 20 of the 26 are). Are the extra
>    edges kept on purpose, for example for readability in the ISQ hierarchy?
> 3. **Alternative label equal to another term's label (LEX016, 18).** `EMMO_00b85655_f20c_4e83_b90e_094e8ea7e48f`
>    (`CommercialProduct`) has "Product", the label of its superclass `EMMO_82fc8506_1f84_4add_9683_abea077bd1e3`;
>    `EMMO_06448f64_8db6_4304_8b2c_e785dba82044` (`Density`) has "MassConcentration" (label of
>    `EMMO_16f2fe60_2db7_43ca_8fee_5b3e416bfe87`); `EMMO_21205421_5783_4d3e_81e5_10c5d894a88a` (`MolecularEntity`) has
>    "ChemicalEntity" (label of `EMMO_47338839_6cca_4a8e_b565_3c4d5517e2c0`). Is one name for both terms intended?
> 4. **Datatype properties with no asserted domain or range (OWL005, 1) (OWL006, 13).** None on them or on a super-property:
>    `EMMO_19d925d0_2cf1_40e5_a391_1a99d68409c9` (`hasDimensionString`, neither), `EMMO_23b579e1_8088_45b5_9975_064014026c42`
>    (`symbolValue`, no range), `EMMO_2594a687_b888_4878_b51b_63563ce7e6d3` (`coverageInterval`, no range).
> 5. **Two domains or two ranges, which mean an intersection (OWL004, 3).** `EMMO_2eb10b5b_900b_44d7_af85_4de9a3729474`
>    (`hasInterval`) and `EMMO_b1daa610_64c6_4935_94b8_a19db586a2f6` (`hasPortion`) have two domains,
>    `EMMO_62a1601d_0d97_4103_b972_3bbc30839f91` (`hasIterativeTask`) two ranges. Is the intersection what you mean?
> 6. **Two small ones.** An `rdfs:comment "Implementation of equality based on mereology."^^rdfs:Literal` on a SWRL rule
>    in `foundation/mereocausality.ttl` (DATA003, 1: `rdfs:Literal` has no lexical space in OWL 2; the datatype may well be
>    written by the serialiser, not by hand); and `EMMO_9895a1b4_f0a5_4167_ac5e_97db40b8bfcc`, whose
>    `emmo:note` ("In SI are the physical dimensions of the base quantities ...") has trailing whitespace (LEX025, 1)
>    (`disciplines/units/sidimensionalunits.ttl`).
>
> A reply of "intended" is as useful as a fix. If you would rather not be asked, tell me and I will not ask again.

## automatce: `materialdigital/automatce`

Venue: a GitHub issue on the issue tracker. Its `CONTRIBUTING.md` asks for the tracker and for issue templates where there
are any (there are none). Its links to the tracker are mistyped (`materialdigital/materialdigital/automatce`); the tracker is
`https://github.com/materialdigital/automatce/issues`. Discussions are off. Default branch `main`, licence CC-BY-4.0.

The edit file is OWL Functional Syntax, so the run converts it through ROBOT in Docker. It was run from a fresh clone of
the pinned commit with the command below and gives the counts of `rule-counts.json`; the IRIs are read from that run (they
are in `https://w3id.org/pmd/automatce/`). The same command on `main` (`c6a6eeb`) reports the three families asked
about with the same counts.

> **Title:** Review request: findings from an offline linter run on `automatce-edit.owl`
>
> Hello, and thank you for AUTOMATCE. I maintain an open-source ontology linter, [ontolint](https://github.com/arnaudgelas/ontolint),
> and the AUTOMATCE edit file is one of the pinned ontologies I check it against. Each finding below was checked against the
> merged graph of the closure ([the review, as recorded at the measured ontolint commit](https://github.com/arnaudgelas/ontolint/blob/3cf1407456af4f91ffabbdfa9ce2f8d6b14a067d/docs/validation/closure-review.md)),
> and I am not asking for any change. I would like to know which of the findings below you would call correct.
>
> Measured at commit `7b9e9880ff22ed86e076c505ee22c02a19873508`, which is older than `main`: please ignore what is fixed.
> ontolint is installed from commit `3cf1407`, which comes after the 0.19.0 release and still prints 0.19.0. The edit file
> is in OWL Functional Syntax, so the run needs Docker for ROBOT:
>
> ```
> git clone https://github.com/materialdigital/automatce && cd automatce
> git checkout 7b9e9880ff22ed86e076c505ee22c02a19873508
> uvx --from "git+https://github.com/arnaudgelas/ontolint@3cf1407456af4f91ffabbdfa9ce2f8d6b14a067d" ontolint \
>   src/ontology/automatce-edit.owl --follow-imports --convert-with-robot --import-root . \
>   --catalog src/ontology/catalog-v001.xml --fail-on never
> ```
>
> That run reports 109 findings. These are the ones I am asking about.
>
> 1. **Concepts with no definition (LEX002, 56).** The SKOS concepts of the material classification in
>    `automatce-material_data.owl` (label, German alternative label, notation, `skos:broader`), none with a definition: for
>    example `AUTOMATCE_1060001` "1. steel and iron materials" and `AUTOMATCE_1060002` "2. light alloys, cast and wrought
>    alloys". Is the classification meant to be read from its labels and notations alone?
> 2. **A label that is also an alternative label (LEX015, 2).** "vehicle identification number" (`AUTOMATCE_0010093`) and
>    "original equipment manufacturer" (`AUTOMATCE_0010162`) are both the label and an alternative label of their term; and
>    (LEX016, 1) "recycling" is the alternative label of `AUTOMATCE_0010031` "recycling lifecycle stage" and the label of
>    `AUTOMATCE_0010054`. Are these intended?
>
> A reply of "intended" is as useful as a fix. If you would rather not be asked, tell me and I will not ask again.

## Replies

Fill in one row when a request is sent and complete it when the answer comes. "No answer" is a valid outcome after 30 days,
and it blocks nothing.

| Ontology | Venue and link | Sent | Answered | Answer | Done in ontolint |
| --- | --- | --- | --- | --- | --- |
| CCO | not sent | | | | |
| EMMO | not sent | | | | |
| automatce | not sent | | | | |

#330 is done when each of the three has been asked and the answer, or its absence after 30 days, is in the table above.
