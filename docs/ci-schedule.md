# Scheduled checks

What runs on a timer, how long it may take, who owns it and what a failure means. Everything here is **advisory**:
none of it is a required status check, and a red scheduled run blocks no merge. A release is blocked by its own gate and
by the reviewer of the release (`docs/releasing.md`), not by these jobs.

| Workflow | Cron (UTC) | Timeout (minutes) | What it checks | Owner | A failure blocks | Triage |
| --- | --- | --- | --- | --- | --- | --- |
| [`fuzz.yml`](../.github/workflows/fuzz.yml) | `43 4 * * 1` | 120 | Mutation-based fuzzing of the loader, the rules, the CLI and the policy parser, a longer budget and a fresh seed per target. | maintainer | nothing | A crasher is a bug: reproduce it with the command in the workflow header, fix it, move the minimised file to `tests/fuzz/regressions/`. Within the week. |
| [`validation.yml`](../.github/workflows/validation.yml) | `17 3 * * 1` | 20, 300 | The ROBOT Docker image build, the conversion smoke test and the reasoner fixtures (what ROBOT prints for ADR 0001's cases, `tests/fixtures/robot`); mutation testing (`docs/mutation-policy.md`). | maintainer | nothing; the mutation gate is advisory unless dispatched in `blocking` mode | The ROBOT job: the image or a converter changed; a reasoner fixtures failure means ROBOT says something else than recorded (a reworded message, a changed exit status): read the difference it prints, then `uv run python scripts/robot_fixtures.py record IMAGE` once it is understood. Mutation: new survivors are killed by a test or pardoned (`docs/mutation-pardons.md`). |
| [`corpus.yml`](../.github/workflows/corpus.yml) | `11 5 * * 1` | 45 | The pinned validation corpus against what the repository recorded: findings per rule and file (`scripts/corpus_counts.py check`), the METRIC measurements (`scripts/metric_corpus.py check`), the SHQ001-SHQ003 scope counts on production shapes (`scripts/shq_scope_count.py check`) and the OWL035 restriction counts on OWL 1 era test data and published ontologies (`scripts/owl_restriction_count.py check`). | maintainer | nothing; the release owner reviews the same diff at every release (`docs/releasing.md`, step 2) | Read the diff in the job summary or the `corpus-diff-N` artifact. A rule that doubled or a file that now exits 2 needs a cause. A change that is explained is recorded (`record`, `measure`, `count`) in the next commit that touches the rule. An upstream repository that vanished fails `fetch`: the commit is pinned, so it is the hosting that changed. |
| [`benchmarks.yml`](../.github/workflows/benchmarks.yml) | `27 6 * * 1` | 45 | The large-ontology benchmarks (`tests/benchmarks`, `ONTOLINT_BENCH=1`): a peak-memory budget per scenario and the growth of the whole linter between two sizes (a ratio, never seconds). The profile of each scenario is kept as an artifact. | maintainer | nothing | A red ratio test is a complexity regression: profile the scenario with the command in `docs/performance.md`, find the quadratic step, add it to `tests/test_scaling.py`. A red memory budget: profile with `tracemalloc` and fix or re-measure and justify the new budget. Within the week. |
| [`jena.yml`](../.github/workflows/jena.yml) | `47 6 * * 1` | 15 | The tests that need Java, on Apache Jena 4.10.0 (and a second job that rebuilds, in the pinned Maven image, the OWL API 4.5.29 and RDF4J 4.3.15 exporters of the other two JSON-LD fixtures) (a pinned Temurin 11, the zip checked against its published SHA-512, each jar against the digests in the tests): `riot` still writes the committed JSON-LD fixtures of `tests/fixtures/java_jsonld` up to the order the writers leave open, and `shacl validate` still does what `tests/fixtures/jena_shacl/cases.json` records for the values behind SHQ008, SHQ011 and SHQ015. | maintainer | nothing | A red checksum step: the archive changed or the download is corrupt; do not unpack it. A red riot test: a fixture no longer equals what Jena writes; regenerate as `tests/fixtures/java_jsonld/README.md` says, or find what changed in the JVM. A red SHACL test: Jena no longer does what the severity decision rests on (`docs/severity-decisions.md`, "Engine checks"); read the case, then decide the rule's severity again. A red OWL API or RDF4J test (the second job, `owlapi-rdf4j`): a jar Maven resolves no longer matches `tests/fixtures/java_jsonld/export/*/jars.sha256`, or a tool writes another graph; regenerate as the fixture README says ("The OWL API and RDF4J files"). Within the week. |
| [`timing-controls.yml`](../.github/workflows/timing-controls.yml) | `7 7 * * 1` | 20 | The negative controls of the linear-time tests (`scripts/run_timing_controls.py`, about three minutes): each guarded test passes as it is and fails when its callable is made quadratic. The table is in the job summary. Ubuntu only: the timing check is POSIX only. | maintainer | nothing | A row that "passes: not seen" means a change to `tests/timing_support.py`, a guarded test or its sizes lost the control: restore it, or re-measure and justify the new size (`scripts/run_timing_controls.py`, header). A `BROKEN` row is a run that said nothing about the control: read the output below the table (the job summary holds the table and, after it, the diagnostics of a broken run). A timing test that fails without its control alone is a flake only if it passes when rerun by itself. Within the week. |

### A red run is reported

A scheduled run that ends `failure`, `cancelled` or `timed_out` (a failed step, a job cut at its timeout, a runner that
shut down) opens one issue titled `Scheduled run failing: <workflow>`, or comments on it when one is already open
(`scheduled-failure.yml`, #306). The first report links the run and this page; there is one open issue per workflow, so a
workflow that stays red for a month is one thread and not four. Close the issue when the cause is fixed; a red run after
that opens a new one. A run someone started by hand (`workflow_dispatch`) or a push is not reported.

The reporting workflow is the only one that may write issues (`issues: write` on its one job, nothing at the top). It
runs from the default branch, reads the run's details from the event and passes them to
`scripts/report_scheduled_failure.py` through the environment. A new scheduled workflow is added to its list; a test
fails until it is. It reacts only after it exists on the default branch, so its first real report is the first red
scheduled run after it is merged; there is no dispatch to rehearse it with, which the script's tests stand in for.

`corpus.yml` is green when nothing moved and red, with the diff, when something did. It needs the network (GitHub and the
hosts of the calibration files) and Docker (it builds the ROBOT image first: the automatce edit file is read through
ROBOT), and fetches into the runner's temporary directory; nothing it downloads is committed
(`docs/validation/corpus.md`).

### Reproduce a run

The artifact is optional: the same diff is one command away on any machine with the network.

```bash
docker build --tag ontolint-robot:1.9.11 docker/robot   # the automatce edit file is read through ROBOT
uv run python scripts/corpus.py fetch DIR
uv run python scripts/corpus_counts.py check DIR      > rule-counts.md
uv run python scripts/metric_corpus.py check DIR      > metric-corpus.txt
uv run python scripts/shq_scope_count.py fetch DIR_SHQ
uv run python scripts/shq_scope_count.py check DIR_SHQ > shq-scope.txt
uv run python scripts/owl_restriction_count.py fetch DIR_OWL
uv run python scripts/owl_restriction_count.py check DIR_OWL > owl-restrictions.txt
```

`corpus.yml` compares with the counts committed in the repository, not with the previous run: after a change that is
explained but not yet recorded, it stays red every week until `record`, `measure` or `count` is committed. A run that
is cancelled or times out still uploads what the checks had written; the job log has the rest.

### Switches

A test that is skipped unless an `ONTOLINT_*` switch is set proves nothing until something sets it or runs the same
code. Each switch the suite skips on is here with the scheduled workflow that covers it: sets it, or, for
`ONTOLINT_FUZZ`, runs the same targets by another route (`tests/test_skip_inventory.py` fails when a `skipif`
reads a switch with no row, when a row names a workflow that does not exist, is not on a schedule or does not contain,
outside a comment, the text in the last column, and when a row names no workflow without being a developer tool; it checks
the text, not that the step runs). The platform skips (Windows, POSIX permissions) are guarded by `tests/test_platform_skips.py`; a missing tool (`actionlint`, `docker`, `uv`) is
neither.

| Switch | What it turns on | Workflow | Text the workflow holds |
| --- | --- | --- | --- |
| `ONTOLINT_BENCH` | the large-ontology benchmarks (`tests/benchmarks`) | [`benchmarks.yml`](../.github/workflows/benchmarks.yml) | `ONTOLINT_BENCH` |
| `ONTOLINT_FUZZ` | `test_long_fuzz`, the fuzz targets for 60 s each; `fuzz.yml` runs the same targets through the same driver for longer, not through pytest | [`fuzz.yml`](../.github/workflows/fuzz.yml) | `tests.fuzz.fuzzer` |
| `ONTOLINT_JENA_HOME` | the Jena `riot` round-trip test and the Jena SHACL checks (need Java) | [`jena.yml`](../.github/workflows/jena.yml) | `ONTOLINT_JENA_HOME` |
| `ONTOLINT_JAVA_JSONLD_DOCKER` | the OWL API and RDF4J JSON-LD regeneration checks (need Docker and the network, once, for Maven) | [`jena.yml`](../.github/workflows/jena.yml) | `ONTOLINT_JAVA_JSONLD_DOCKER` |
| `ONTOLINT_ROBOT_IMAGE` | the ROBOT conversion test (needs Docker) | [`validation.yml`](../.github/workflows/validation.yml) | `ONTOLINT_ROBOT_IMAGE` |
| `ONTOLINT_UPDATE_GOLDEN` | regenerating the golden snapshots; a normal run compares them and skips nothing it needs: a developer tool, not a schedule | none | none |

The workflows that run on a push or a pull request (`ci.yml`, `smoke.yml`, `release.yml`) are not listed: they are not
on a timer. The tests that a switch skips are in the table above.

### A smoke job that never got a runner

A smoke job that ends `cancelled` with no step recorded and `runner_id` 0 never got a runner. GitHub says so in the
job's annotation: `The job was not acquired by Runner of type hosted even after multiple attempts`, next to the notice
that macOS arm64 runners (`macos-latest`) may queue longer. It is the macOS job each time so far: run 47881083477 on
pull request #393 (issue #399, 19 min 36 s after the job was queued), and nine of the forty smoke runs listed on
2026-12-24, each cut 15 min 1 to 2 s after the job was queued. Over the hundred smoke runs of 2026-12-20 to 2026-12-26
it was 46 of the 123 macOS job attempts, cut 15 to 31 min after they were queued; of the 23 that were re-run by hand, 14
then passed and 8 got no runner again. The workflow run then ends `failure`, so the pull request shows a red check, but
no branch rule requires the smoke checks: nothing but the reader stops the merge.

Such a job is not green and is not a failure of the change. [`smoke-rerun.yml`](../.github/workflows/smoke-rerun.yml)
re-runs it: when a smoke run ends `failure` and every red job in it is a job that got no runner (cancelled, no step,
GitHub's annotation above), `scripts/rerun_starved_smoke.py` re-runs the failed jobs of the run, up to attempt 3 of the
run. It leaves the run red when any job failed for another reason, when someone already re-ran it, and when a newer
smoke run of the same branch and event exists: a re-run joins the concurrency group below and would cancel the newer
run. That check and the re-run are two calls, so a push in the seconds between them can still be cancelled by the
re-run; its own smoke run then shows cancelled, and is re-run by hand. The workflow holds `actions: write` and reads
checks (the annotation) and contents on its one job, nothing at the top; it runs from the default branch and never
checks out the code of the run.

The cap is 3 attempts: the first one and at most 2 automatic re-runs. It is a policy, set in one place, `MAX_ATTEMPTS`
in the script. A test fails while this page or the header of the workflow gives another number, so a pull request that
changes the cap shows it here too.

After attempt 3, or when the re-run workflow did not run, a person takes over. `RUN_ID` is the smoke run, the number
after `/runs/` in the link of the red check.

1. Check why it is red: `gh run view RUN_ID` lists the jobs and their annotations. Go on only if every red job has the
   annotation above. Any other red job is a result to read, not a missing runner.
2. Check that the run is of the head commit of the pull request: `gh run view RUN_ID --json headSha` and
   `gh pr view PR --json headRefOid` give the same commit. If not, leave it and read the run of the head commit.
3. Look at <https://www.githubstatus.com>. While it reports a problem with Actions, wait.
4. Re-run the failed jobs once: `gh run rerun RUN_ID --failed` (or "Re-run failed jobs" on the page of the run), then
   `gh run watch RUN_ID --exit-status`. Nothing re-runs this attempt for you: it is past the cap.
5. If it got no runner again, stop for the day, and do steps 1 to 4 once more on the next day. If that gets no runner
   either, stop re-running: open an issue with the run, its attempts and their dates, and leave the choice of what to do
   about the runner to the maintainer.

Whatever the attempt, merge only once the three smoke jobs passed on the head commit of the pull request.

A job cancelled with `Canceling since a higher priority waiting request for Cross-platform smoke-<ref> exists` is
something else: a newer push to the same branch or pull request started another smoke run, and `concurrency` with
`cancel-in-progress` dropped this one. Nothing is re-run; the newer run is the one to read.

The job has `timeout-minutes: 15`, and its steps take about one minute (0.5 to 1.1 min over the twenty-eight macOS,
thirty-nine Windows and forty Linux jobs above that passed). GitHub documents the limit as one on the running time;
those runs do not show whether it also sets when GitHub stops looking for a runner (the nine gave up at 15 min, the #399
one at 19 min 36 s and others up to 31 min with the same limit). The workflow does not rely on it for that, and GitHub
has no setting that bounds or reports the wait in the queue: the cancelled job and its annotation are what makes a
starved runner visible, and what the re-run workflow reads.
