# Reasoner measurements (issue #348)

Measured for [ADR 0001](../adr/0001-reasoner-backed-semantics.md) (reasoner-backed semantics, issue #176), with the image the ADR
names (`ontolint-robot:1.9.11`, ROBOT 1.9.11, `robot.jar` checked against the SHA-256 in `docker/robot/Dockerfile`) on the
pinned corpus (`docs/validation/metric-corpus.json`, fetched by `scripts/corpus.py fetch DIR`). Every container ran with the
isolation flags of `ontolint.adapters.robot` (`--network none --memory 2g --pids-limit 256 --cpus 2 --cap-drop ALL
--security-opt no-new-privileges`, input mounted read-only) and a hard stop at 120 s. Nothing here changes a default or any rule.

Reproduce:

```
uv run python scripts/corpus.py fetch DIR
docker build --tag ontolint-robot:1.9.11 docker/robot
uv run python scripts/reasoner_measure.py run DIR out.json --repeats 3      # the three cases below
uv run python scripts/reasoner_measure.py census DIR census.json             # DL and EL verdict of every file
uv run python scripts/reasoner_measure.py show out.json                      # the table below
```

The commands are `docker run --rm <flags> -v INPUTDIR:/w:ro -v OUTDIR:/out ontolint-robot:1.9.11 validate-profile --profile
DL|EL --input /w/F` and `... reason --input /w/F --reasoner HermiT|ELK --output /out/result.ttl`. The results are
[`reasoner-measurements.json`](reasoner-measurements.json) and [`reasoner-profile-census.json`](reasoner-profile-census.json).

## Results

Three inputs: the EMMO closure (`emmo.ttl` with its catalogues, 43 files), the CCO umbrella closure (`AllCoreOntology.ttl`,
its modules and BFO through the catalogue) and the single merged file `cco-merged.ttl`. Three repeats each.

| Case | Command | Exit | Median s | Max s | Sampled MiB | Identical | Same verdict | Exit at 256m / 512m / 1g |
| --- | --- | --- | ---: | ---: | ---: | --- | --- | --- |
| cco-merged-single-file | profile-DL | 0 | 0.8 | 0.8 | None | True | True |  |
| cco-merged-single-file | profile-EL | 1 | 0.8 | 0.8 | None | False | True |  |
| cco-merged-single-file | reason-ELK | 0 | 1.5 | 1.6 | 160 | True | True | 0 / 0 / 0 |
| cco-merged-single-file | reason-HermiT | 0 | 2.0 | 2.0 | 172 | True | True | 0 / 0 / 0 |
| cco-umbrella-closure | profile-DL | 1 | 1.0 | 1.0 | None | True | True |  |
| cco-umbrella-closure | profile-EL | 1 | 1.0 | 1.0 | None | False | True |  |
| cco-umbrella-closure | reason-ELK | 0 | 1.5 | 1.6 | 156 | True | True | 0 / 0 / 0 |
| cco-umbrella-closure | reason-HermiT | 0 | 1.9 | 2.0 | 149 | True | True | 0 / 0 / 0 |
| emmo-closure | profile-DL | 1 | 1.3 | 1.5 | 138 | False | True |  |
| emmo-closure | profile-EL | 1 | 1.3 | 1.4 | 133 | False | True |  |
| emmo-closure | reason-ELK | 0 | 2.1 | 2.1 | 204 | True | True | 0 / 0 / 0 |
| emmo-closure | reason-HermiT | 0 | 11.4 | 11.5 | 244 | True | True | 0 / 0 / 0 |


* *Identical*: same exit, same log (timestamps dropped) and, for `reason`, same canonical form of the ontology written.
* *Same verdict*: same exit, same output and same count of violations of each kind. *Exit at 256m / 512m / 1g*: the
  `reason` run repeated under that memory limit (137 would be the kernel killing it).
* *Sampled MiB* is `docker stats` about once a second: a floor of the peak, not the peak (`None`: the run ended before the
  first sample).
* The host was shared with other jobs (load average 20 to 70 during the runs, 14 CPUs, 7.7 GiB for Docker): timings are an
  upper bound of what an idle machine gives. A first complete run, under a higher load, took 14.0 s for HermiT on EMMO, 4.8 s
  for ELK, and at most 5 s for everything else.

## What this said for the ADR's questions (answered 2026-12-26)

**Budget (questions 1 and 6).** Within the 2 GiB / 120 s budget by a wide margin: the slowest container is HermiT on EMMO, 11 to
14 s. Every `reason` run also succeeds at **256 MiB**, so 2 GiB has at least an eightfold headroom on these inputs. Nothing
here argues for raising a default. HermiT takes about five times as long as ELK on EMMO and 1.3 times on CCO, so the corpus gives no
ground to prefer ELK for speed; ELK's silence about what it ignored (ADR observation 2) remains the argument.

**Cost of the profile run (question 5).** A profile run is a container of its own, 0.8 to 1.3 s here, and `reason` is 1.5 to
11.4 s: the second run adds 10 to 70 % to the check, mostly the JVM start. It is not a reason to drop the precondition,
which the ADR derives from silent success on OWL Full input, and cheap beside a timeout.

**The profile run is a decisive gate on real ontologies, not a formality.** Of the 21 single-file ontologies of the corpus,
`validate-profile --profile DL` accepts 9 and `--profile EL` accepts 2. The others are rejected, and four fail to load at
all (`UnloadableImportException` on a declared import that is not on the mount, as ADR section 6 measured: `ids-ontology.ttl`,
`mfto.ttl`, `pao.owl`, `ssn.ttl`). The violations that reject the rest are mostly *declaration* violations, not exotic
constructs: use of an undeclared annotation property, class, datatype or property, reserved vocabulary used as a class or
annotation property IRI, punning between properties. Both closures are rejected for DL as well (EMMO: undeclared classes,
datatypes, annotation properties and 29 reserved-vocabulary annotation uses; the CCO umbrella: 7 uses of an undeclared
annotation property). Under the ADR's invariant, **SEM002 and SEM003 could not report `pass` on EMMO or on the CCO
umbrella**, only findings, `unsupported` or `failed`: the pass is attainable on `cco-merged.ttl` and on 9 of 21 single
files. That is the practical weight of question 5 and of option F (materialising the file without its imports removes the
four load failures, not the declaration violations); it is not a reason to drop the invariant.

**ELK on EL (question 1).** EL accepts 2 of 21 files and neither closure, so ELK would be `unsupported` on most real
ontologies; HermiT's DL gate accepts 9. An ELK-only default would have left most of the corpus without a verdict; the ADR makes HermiT the default.

**Determinism (ADR section 3).** Over three repeats:

* `reason` is deterministic on all three inputs for both reasoners: same exit, no output on stdout or stderr, and a
  written ontology with the same canonical form each time. The claim "not known to be nondeterministic" now holds on EMMO and CCO,
  not only on small files.
* **The text of a profile report is not deterministic.** Its violation lines come in a different order from run to run
  (the EL runs and EMMO; the short reports kept their order), and on EMMO the blank node labels in the text (`_:genid2147483655`) are attached to different
  violations. The verdict (exit status, the accepting line) and the count of violations of each kind were identical on every
  repeat. A parser or fixture must therefore compare the verdict and kind counts, never the bytes or the order of the
  violation list. `ontolint.adapters.robot.summarise_profile_report` already does this: its summary was identical over all six
  profile cases and their repeats (checked on the recorded logs).

## What this does not show

* One host, one image, one ROBOT version, three repeats. No claim about other machines or versions.
* Memory is sampled, not measured at the peak; the 256 MiB runs are the stronger evidence.
* The census runs on the files as given (declared imports unresolved), not on the Option F materialised copies; how many of
  the four load failures would then pass the profile is not measured.
* Whether the weekly job should run these: **not the corpus measurement.** Its figures are timings and a rejection list that
  changes with the pinned files, so a regression it could report is not a defect. What should run weekly is the small
  deterministic fixtures of #177, whose expected verdicts fail when ROBOT rewords a message; that belongs to the #177 change,
  not here.
