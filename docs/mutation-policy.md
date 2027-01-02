# Mutation testing policy

Mutation testing measures whether the tests detect deliberate faults. This
policy defines what is mutated, the minimum scores, how survivors are handled,
and when the gate blocks. It is enforced by `.github/scripts/mutation_gate.py`
in `.github/workflows/validation.yml`.

## Tooling and command

```bash
uv run pytest -p no:randomly -m 'not slow' --gremlins --no-cov --gremlin-parallel --gremlin-cache
```

`-p no:randomly` keeps the test order fixed: the normal suite shuffles it (pytest-randomly), and a
mutation run should be repeatable.

On a large suite the coverage pre-scan can exceed its default 120 s limit, which
disables coverage-guided test selection: every mutant then runs the whole suite, and
the scheduled run does not finish within the job's timeout. `pyproject.toml`
therefore sets `coverage_timeout = 900`; raise it if the warning
`coverage pre-scan exceeded` appears in `mutation.log`.

A full run is split into shards, one job each (`.github/mutation-shards.toml`), and a last job applies this policy to the
union of their reports (#356; see "Growth of the run"). The timeout is 160 minutes for each shard, and for a narrowed
run, which is one job. What follows led there. Run 46122669870 (3104 mutants, 2026-11-28) spent 15
minutes on the pre-scan and 95 on the mutants, and the former 120 minute limit cut it before the reports were written,
so there was no `gremlins.json`. In the confirmation of the timed-out mutants, the supervisor's 25 silent minutes
ended the first supervised full run, the 180 minute limit that followed cut the second, and the 300 minute limit after
it cut the third.

Four runs printed their last `Progress N/N` and then hung until the 180 minute limit (#357). `.github/scripts/mutation_watchdog.py`
supervises pytest in a process group of its own and copies its output to `mutation.log`, then to the console. After 25
minutes without any output and without a new process registering (time since the last byte or the last new dump
file, so a quiet healthy phase shorter than that is safe, and a hung worker whose siblings keep printing is not caught) it sends SIGUSR1 to the processes that registered a dump file
(`.github/scripts/hang_dump/sitecustomize.py`, put on `PYTHONPATH` for the command, holds a lock on it for as long as the
process lives), including the test commands that pytest-gremlins starts in sessions of their own. It appends their
stacks to the log, ends the command's group, the registered processes and the groups they lead (SIGTERM, then SIGKILL)
and exits with 124. A console that stops reading loses console output, never the log or the teardown. The policy step
fails on 124 in every mode, since an incomplete run is not a run below its advisory threshold; the reports are still
uploaded. A cancelled job is not a hang: the step's shell passes the runner's SIGINT or SIGTERM to the supervisor,
which sends them SIGTERM, gives them 2 seconds to act on it before SIGKILL (a second signal cuts that short), says so
in `mutation.log` and exits with 128 plus the signal number.
Only a lock held by another process counts as a registration, and on Linux each registered process is signalled
through a pidfd opened before the check, so a pid that changes owner after the check is not signalled. The job's time
limit stays as the outer bound.

The stacks of the first hang the supervisor ended (scheduled run 49374035799, 2026-12-14, 3188 mutants, ended after
163 minutes) name the phase, and it is not a deadlock in what they show. The process that owns the run was in
`pytest_gremlins/verdicts.py` `_confirm_timeout_kill`, then `control_run.run_unmutated` and `process_tree.run_bounded`,
waiting for a subprocess; that subprocess was a pytest run of an unmutated selection, in the middle of a test
(`tests/test_report_schema.py`, in `copy.deepcopy`). pytest-gremlins prints its last `Progress N/N` when the mutants
have run, then confirms each mutant that timed out, one after another: it runs the mutant again alone, and if it times
out again, runs its selection unmutated in a new process, once per distinct selection (a timeout is a kill only if the
unmutated selection finishes within half the mutant timeout); it prints nothing while it does. Measured on a project
of four modules, each with a mutant that loops and a test of 8 s, with a mutant timeout of 5 s: the silence after
`Progress N/N` was 10, 20 and 40 s for 1, 2 and 4 such mutants, each with a selection of its own, so about twice the
timeout per mutant: once alone, once for its selection unmutated. The repository sets no `mutant_timeout`, so the plugin's
default of 30 s applies (`DEFAULT_MUTANT_TIMEOUT_SECONDS` in pytest-gremlins 1.15.1; it is scaled only for
pytest-rerunfailures, which is not installed). A stack is one sample, so this does not show that those runs would have
finished; it shows that silence after the last `Progress` does not tell a stuck run from a slow one.

What the wait is made of (#299), read in pytest-gremlins 1.15.1, the version `uv.lock` pins (`plugin.py`,
`_collect_pooled_results` then `_confirm_and_cache_pooled_results`; `verdicts.py`, `_rerun_timeout_alone` and
`_confirm_timeout_kill`). In 1.13.2, which run 46122669870 used, `_rerun_timeout_alone`, `_confirm_pooled_result` and
`_confirm_timeout_kill` have the same bodies, `_confirm_and_cache_pooled_results` differs only in skipping the verdicts
already cached, and the 30 s limit and the half of it are the same constants; the results are collected in a loop of
`plugin.py` itself, a timed-out run kills only its child process (1.15.1 kills the process tree), and there is no
hung-worker watchdog. This is a reading of those two versions: `pyproject.toml` allows any version from 1.13.2, so
`tests/test_mutation_policy_doc.py` fails when `uv.lock` pins another one, and the reading is done again before that
version is pinned. The parallel run first collects every worker's result, printing
`Progress N/N` for each. Only then, in the parent and one after another, does it confirm the results that confirmation
can change, and it prints nothing while it does:

- a mutant that timed out in the pool is run again alone, with its own selection and the same limit, since the pool may
  only have slowed it: up to 30 s, less if it finishes;
- if it times out again, its selection is run without the mutant, once per distinct selection (the outcome is kept for
  the next mutant with the same selection): up to 30 s, and the timeout stays a kill only if that run takes at most half
  the limit, otherwise the mutant is an error;
- a collection kill is checked against its unmutated selection, and these checks run concurrently first.

So each mutant that timed out in the pool adds at most about a minute to the wait after the last `Progress` (30 s alone,
then 30 s for its selection if no earlier mutant had the same one), and less when it finishes alone; the collection-kill
checks add their own time before. The reports are made from the confirmed results, after the wait, so a run cut in it
has none. The runner's stamps give the length of the wait (see "Where the time of a run goes" below); nothing a run
leaves gives how many mutants it confirmed. `gremlins.json` keeps the confirmed verdict, not the pooled one: a mutant
that timed out in the pool and then finished alone is reported zapped or survived like any other. With a cold cache, as
on the hosted runs today (no cache is restored, and their logs say `0 gremlins from cache`), the ones that timed out
alone too are kept: `summary.timeout`, and the errors whose `error_output` starts with `timeout not counted as a kill`.
Each of those took its 30 s alone, so their number times 30 s is a lower bound of the wait, not its length. A run that
serves verdicts from the cache (`--gremlin-cache`, kept as timeouts too) reports cached timeouts it does not confirm
again, and then that count bounds nothing.

A silent wait of N minutes that is all timeout confirmation therefore suggests N or more mutants that timed out in the
pool: an estimate from time, not a count. The 9 silent minutes of run 46122669870 fit this phase but do not show it:
its last mutant was collected at 09:36:41 (the stamp of `Progress 3103/3104`) and the job was cut at 09:45:49, so the
wait lasted 9.1 minutes; the run predates the supervisor, so no stack says what ran; and it is one of the runs #357
counted as hung after their last mutant, which this does not rule out (#357 is closed; how to tell such a silence from
a hang is open in #366). What the wait does to the job's budget is #300's to decide.

The supervisor therefore counts a new registered process as activity: the clock of the silence starts again when a
process that loads the hook leaves a new dump file, which each of those unmutated runs does, and it still ends a run
that prints nothing and starts nothing for 25 minutes. A hang that keeps starting processes is not caught by this;
the job's time limit bounds it. Since #485 `mutation.log` says what started in the silence, so the two can be told
apart (below, "What started after the last output"). A finished run's `gremlins.json` gives at best a lower bound of what its tail
costs, as above.

What started after the last output (#485). When the command ends, for whatever reason, the supervisor writes one line to
`mutation.log`, before the teardown of a run that was cut: how long ago the last output was, how many processes that
load the hook started since then, and when the first and the last of them did. It counts three kinds: *mutant runs* and
*unmutated runs*, which are the test commands of pytest-gremlins (`gremlin_bootstrap.py`, with and without
`ACTIVE_GREMLIN`), and *other processes*, such as those the tests start. In a run cut after its last `Progress`:

- the mutant runs are the pool's timeouts that were run again alone: a count, no longer an estimate from time, of those
  the wait had reached. It says nothing of how many were left;
- the unmutated runs are the selections run to confirm a timeout, and the checks of the collection kills before them;
- a last start long before the end means the run was stuck in one process, or waiting for none. Starts that go on to
  the end mean it was still working. They do not prove that it would have ended.

The line says when its count is not to be trusted: `incomplete: N starts of the run were not recorded` (a full disk, for
one) and `no test command of pytest-gremlins was recognized in the whole run` (the plugin starts them in another way, so
they were counted as other processes). A process killed in the instant before the hook runs is missed without a word. A
finished run prints its report after the wait, so its line says nothing of the wait.

The log also holds what the tests print, and a failed test of the supervisor prints lines worded like its own. So the log
begins with a token, new for each run, the line carries it, and `mutation_runs.py` takes no other. This guards against an
accident, not against a command that means to deceive, which can write to the log itself.

`tests/test_mutation_watchdog_plugin.py` runs the locked pytest-gremlins on a small project, on every pull request, and
cancels it in the wait: the line counts the two mutants reached and the one confirmed. The hook appends one line of
about 30 bytes for each process to one file, beside the dump file it already made for each.

### Reading the runs (#357, #365)

`scripts/mutation_runs.py` reads what each run of the job came to, from the job's steps, its log and the
`mutation-reports` artifact, and prints a Markdown table to paste into the issue:

```bash
uv run python scripts/mutation_runs.py --since 2026-12-07T16:43:49Z     # the runs since the supervisor merged
uv run python scripts/mutation_runs.py 47833940334 46433430634         # or named runs (read, not counted)
```

Since #365 the step ends `mutation.log`, after a blank line (a command may end without a newline), with
`mutation run: ID attempt N commit SHA`, `mutation scope: full` (or the narrowed paths, or the shard) and
`mutation command exit status: N`, and the policy step first prints `mutation policy judged exit status: N`.

A full run since #356 is one row: the table gives the run the verdict of its worst shard, and a line under it gives each
shard's. It is *finished* only when every shard is, and when the shards that were read are all the run has (each log says
`mutation scope: shard NAME of N`). Each check below must hold for every shard, and two more for the run: *every shard read*
and *policy judged the union* (the last job's gate read the merged report). After "Re-run failed jobs" each shard is
read from its latest artifact. A narrowed run, and a run before #356, is read from its one job.

Each run gets one verdict, from its job or from each of its shards:

- *finished*: the step ran to its end, pytest-gremlins exited 0 or 1, `gremlins.json` holds a result for each
  gremlin its summary counts, and the last `Progress`, if any, is complete (a run served wholly from the cache
  prints none). A completed run that fails the blocking gate is still *finished*.
- *hang ended by the supervisor*: the supervisor's line `::error::the command was ended after N silent minutes` and
  exit 124 (without the status in the log, the policy step judging 124), with the innermost frame of each dumped
  stack.
- *cancelled, the supervisor ended the command*: its line naming signal N and exit 128 + N (without the status, a
  cancelled step).
- *cut at the time limit, the supervisor ended the command*: the same on a job the time limit cut. The runner's own
  cancel sends the SIGINT, so nobody cancelled the run: it needed more time than the job has.
- *hung before the supervisor*: the runner cut the job at its time limit and the log ends on `Progress N/N` with no
  supervisor line (the runs of #357); a job cancelled earlier is *cancelled*.
- *uncertain*: the supervisor's line and the status disagree, or a 124 without its line.
- *no evidence* (no artifact, or no mutation job in a scheduled or dispatched run) or *failed*.

Whether the time limit cut a job is read from the runner's annotations ("has exceeded the maximum execution time"),
which it wrote on each of the seven jobs its limit cut from 2026-11-23 to 2026-12-21. When they were read they decide
both ways, so a job cancelled by hand a minute before the limit is a cancel. Only when they could not be read is the
duration used, and only against the present limit (a job that ran for 160 minutes, and at most 10 more): a duration at
a former limit (120, 180 or 300 minutes) cannot tell a run that limit cut from a run of the present job cancelled by
hand at that minute, and the runs the former limits cut all carry the annotation. The table then says, under the run, that the verdict
rests on the duration alone.

It also checks, per run, what #365 item 1 asks: the artifact was uploaded and names this run, its attempt and its
commit (the jobs are read for that attempt); the log ends with the exit status; the policy step named that same
status and, unless it was 124 (which fails it in every mode, as decided on #365: a hang is a run without a verdict,
and a red advisory job is the signal that is read), the gate read the report; and the runner ended no orphan of the
command. A job log that could not be fetched confirms neither of the last two. The policy check is not run on a run
whose run step was cancelled and whose policy step printed nothing: that step has no `if: always()`, so a cancelled
job skips it. The table names it after the failed checks (`none; not run: policy judged that status`), and a clean
run needs every check passed, so a check that was not run never makes one.

The last line counts, over the runs discovered on `--branch` (default `main`), the consecutive *finished* **full**
dispatches with every check passing, from the newest, each run once. A clean scheduled run between them neither
counts nor breaks the count; any other run ends it: a hang (scheduled or not), a narrowed run, a run without a
recorded scope (before #365), or one that could not be read. Named runs are read but not counted, since a list of
ids could leave out the run that broke the count. #357 closes at ten, or when the cause is named and fixed.

Checked without a runner (#365, 2026-12-20; macOS, CPython 3.13.7, pytest-gremlins 1.15.1): the job's command narrowed to
`src/ontolint/imports.py`, under `mutation_watchdog.py`, ran to its end. The supervisor exited 0 and
`gremlins.json` held 76 zapped of 76. Of the processes that registered with the hook, 55 were pytest-gremlins' own
test commands (`gremlin_bootstrap.py`, the first at the moment the mutants started) and the multiprocessing resource
trackers, so item 2 of #365 (does gremlins' own `sitecustomize` shadow the hook) is answered for the worker tree: it
does not. The same run first failed in the coverage pre-scan, which no hosted run showed: the hook kept its dump file
as a file object, and a Python that reports it at exit printed a `ResourceWarning` that failed
`tests/test_module_entry.py` (a child run with `-W error` and a silent stderr); pytest-gremlins then ran no mutant.
The hook holds a descriptor now. What a runner can still change is the interpreter build, the signal delivery of a
cancelled job and the full-scope run, which is what the list below asks for.

Where the time of a run goes (#299). For each run whose job log it can read, the script also prints the minutes before
the first mutant (the coverage pre-scan), the minutes on the mutants, and the minutes from the last mutant to the
output that follows it, with the number of timeouts of `gremlins.json`. It takes them from the runner's stamps on the
`Progress N/N` lines: the plugin starts each with a carriage return and the runner stamps a line when it ends, so a
line is stamped when the next mutant is collected. The stamp of the last but one is when the last mutant was collected,
and that of the last is when the output after the wait was printed, so the wait is read alone; the first mutant counts
in the pre-scan. In a run that was ended first, by the supervisor or a cancellation, that stamp is when the run was
ended, so the wait is at least what is printed. The figures are approximate and no check reads them: they depend on how
the runner stamps and on how the plugin flushes its lines. A test reads an unedited excerpt of the log of the run below
(`tests/fixtures/mutation_job_log_49374035799.txt`); it fixes the format as it was then, and cannot show that the runner
still writes it. The first supervised full run (scheduled run 49374035799, 2026-12-14, 3188 mutants) read:
20.0 minutes of pre-scan, 117.7 minutes on the mutants, then 25.3 minutes of silence, which is the supervisor's 25
minutes: before the last mutant the job had used 138 of its 180 minutes, and what came after is the confirmation of the
timed-out mutants described above. The second supervised full run (scheduled run 50783913446, 2026-12-21, 3183
mutants, on the supervisor that counts a new process as activity) read 19.3 minutes of pre-scan and 116.0 on the
mutants. Its last mutant was collected at 13:04:28 (the stamp of `Progress 3182/3183`), and the 180 minute limit cut
the wait 44.6 minutes later (13:49:01), with no report and no stack. The supervisor did not end the wait at 25 minutes,
so, unless the supervisor failed, new processes kept registering: what the confirmation does, and also what a hang that
keeps starting processes would do. If the wait was all timeout confirmation, at about a minute at most for each, some
45 or more mutants had timed out in the pool: an estimate from time, not a count. Neither run says how many in all,
nor how long the whole confirmation takes: both were ended in it.

What the maintainer runs (the token of an automated session cannot dispatch):

1. One narrowed dispatch, `gh workflow run validation.yml -f paths=src/ontolint/imports.py`: the table must show
   *finished* with every check passing.
2. One narrowed dispatch cancelled while the mutants run (`gh run cancel RUN`): *cancelled, the supervisor ended
   the command*, the artifact uploaded, and no orphan.
3. Ten full dispatches (`gh workflow run validation.yml`), one after the other: the streak must reach 10. A
   *hang ended by the supervisor* names where the processes sat; that is the cause #357 asks for.

Read on 2026-12-07, before any supervised run: every full run since 2026-11-28 (3104 to 3158 mutants: 46122669870,
46181587181, 46247844605, 46433430634 and the scheduled 47833940334, on f7ed898, which predates the supervisor) hung
after its last mutant until the 180 minute limit, and the runner ended processes of the command (`pytest` and
worker `python` processes among them) as orphans. The two runs that finished were narrowed (46162515303: 101 mutants;
46262810575: 338). So the hang has only been seen on a full run; a narrowed dispatch checks the supervisor, not the
hang.

Read on 2026-12-23, the two supervised full runs (both scheduled, so neither counts for the streak):

| Run | Commit | Verdict | Exit | Before the first mutant | Mutants | After the last mutant | Checks failed |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 49374035799 (2026-12-14) | c3f1119 | hang ended by the supervisor | 124 | 20.0 min | 117.7 min | 25.3 min | no orphan left |
| 50783913446 (2026-12-21) | 702aaa2 | cut at the time limit, the supervisor ended the command | 130 | 19.3 min | 116.0 min | at least 44.6 min | none; not run: policy judged that status |

The second run is the first on the supervisor that counts a new process as activity (#357, in 702aaa2): it was not
ended for silence, and the 180 minute limit cut it 44.6 minutes into the silent wait after the last mutant (the
confirmation of the timed-out mutants, unless it was a hang that keeps starting processes), with no `gremlins.json`. What it shows of item 2 below, on a runner: the runner's cancel reached the step's shell, the trap
passed SIGINT to the supervisor, which ended the command and exited 130 (`mutation.log` says so), the artifact was
uploaded, and the runner found no orphan to end. It was cancelled in that wait, when the command runs, one at a time, the
timed-out mutants alone and their distinct selections unmutated; a cancel while the worker pool runs the mutants is still what item 2 asks for. Item 3
cannot be met while a full run does not fit in the job's time: no full dispatch can finish, so none can count. That is
#300's to settle, not this reading's.

The first run failed *no orphan left*: 1.4 seconds after the supervisor exited with 124, the runner ended `pid (10776)
(python)`, a process that had not registered (its stack was not dumped). Which process it was is not known. One
candidate, not checked: pytest-gremlins' deadman watchdog (`process_tree._Watchdog`), which runs as `python -I -S` (so
it never loads the hook), in a session of its own, ignores SIGINT, SIGTERM and SIGHUP, and exits only when the last
holder of its pipe is gone. The cancelled run left no orphan. Until a hang ended by the supervisor leaves none, or the
process is named, the supervisor's teardown on the 124 path is not shown to end everything the command started.

To measure a few modules, dispatch with `paths` (for example
`src/ontolint/imports.py,src/ontolint/worker.py`). `.github/scripts/mutation_targets.py` checks it after the
checkout and before anything is installed, and names the bad item: at most 20 items and 500 characters, each
`src/ontolint/` and plain path segments, an existing directory or `.py` file (not a symbolic link), and within
the scope of `[tool.pytest-gremlins].paths` (a module outside it is judged by a gate and pardons written for
another scope, so it is refused). The check exists because pytest-gremlins takes a target that exists nowhere for
"No gremlins found": it exits 0 after the whole coverage pre-scan and writes no report. A narrowed run is
advisory (`blocking` is refused) and still runs the whole coverage pre-scan, so it saves the mutants, not the
20 minutes. It is one job, not sharded, under the same 160 minute limit: dispatch the slower `rules/` modules a few at a time. Read its gate output with that in mind: the per-operator minimums apply to a handful of mutants, and
`--gremlin-max-pardons-pct` is a share of the narrowed total, so a narrowed run can exit 1 on it after
`gremlins.json` is written.

The incremental cache is not kept between runs: the workflow neither restores nor saves `.gremlins_cache`. #298 was
opened when pytest-gremlins (1.13.2) committed the verdicts only when the session closed, so that a cut run would have
written none of them. Whether a stop before the timeout lets the session close was measured (#298,
`uv run python scripts/mutation_signal_experiment.py MODE`, pytest-gremlins 1.15.1, 30 mutants, two workers, the cache
on, the signal sent to the pytest process once 8 mutants had finished, the run started in a session of its own so that
nothing ignores SIGINT):

| Signal | Exit of pytest | Verdicts kept in `results.db` | Second run |
| --- | --- | ---: | --- |
| SIGINT to the process | -2 (`KeyboardInterrupt`) | 8 | 8 from the cache, 22 to test |
| SIGINT to its process group | -2 | 8 | 8 from the cache, 22 to test |
| SIGTERM to the process | -15 | 0 | all 30 again |
| SIGKILL to the process | -9 | 0 | all 30 again |

In that experiment a stop that began with SIGINT kept what was done, and SIGTERM and SIGKILL kept nothing. The SIGTERM
row says less than it seems. pytest-gremlins 1.15.1 commits a parallel run's final verdicts (not a timeout, not a
collection kill: those wait for their confirmation) once 25 are pending, or once 5 seconds have passed since the last
commit with any pending, which it checks at least every second while the pool runs (so a pool that stalls still
commits), and when the pool ends (`_collect_pooled_results` with `WATCHDOG_TICK_SECONDS`, `cache/periodic_flush.py`);
the experiment's signal came before its first commit was due. Run again on 2026-12-23 on macOS, the script now printing
when it signals: `term` sent SIGTERM 1.8 s after the pool started, 8 finished, and kept 0; `term-late`, whose tests
sleep before they assert so that 8 mutants take 13 s, kept 6 of the 8 in both of two runs, and the second run took those
6 from the cache. A SIGTERM therefore loses what the last few seconds finished, not the run, and a SIGINT (which runs
the same commit on its way out) loses no final verdict that had finished. No cache is saved for all that: it would take
a restore and save step with `if: always()`, and a cached verdict is valid only while the mutant and its covering tests
are unchanged, which the weekly run changes most weeks; whether it pays is #457's to measure. The first attempt of #298,
which found nothing, started the run in the background of a non-interactive shell (which ignores SIGINT) and then
signalled `uv`.

What a hosted cancel did (#298, scheduled run 50783913446 on 702aaa2, cut by the 180 minute limit on 2026-12-21). Read
in its log and artifact: the cancel came after `Progress 3183/3183`, that is after the pool had returned every result,
the last at 13:04:28, and 44.6 minutes into the silent wait that follows the last mutant (described above, #299; how to
tell that silence from a hang is open in #366, #357 being closed); the supervisor wrote that it got SIGINT and ended the
command, `mutation.log` records exit status 130, and the runner's cleanup listed no orphan. Not in the log, but what the
code of that commit does (#485 has since added a count before the teardown, and changed nothing else of it): the step's trap passes SIGINT to the supervisor alone, the
command runs in a session of its own, so the runner's signal does not reach it, and the supervisor's teardown sends
SIGTERM to the command's process group and to the registered processes (`end_owned` in `mutation_watchdog.py`). So
pytest got SIGTERM, not SIGINT. Not observed at all: what `results.db` held when the run was cut. The workflow neither
saves nor uploads `.gremlins_cache` (the artifact holds `mutation.log` alone), so no hosted run has measured what a cut
keeps. From the code and the runs above, that run's cache would have held every final verdict of its pool, which had
ended before the cut; that is an expectation for #457 to measure, with the cache steps, not a measurement.

`uv run` and a teardown that begins with SIGINT, checked on macOS only on 2026-12-23 (the job runs on `ubuntu-latest`,
where none of this was checked). uv 0.13.7 (the version the workflow pins) and 0.14.0 keep the Python they run in uv's
own process group, and pass a SIGINT or SIGTERM sent to uv alone on to it. The supervisor's teardown signals that group
(today with SIGTERM, then SIGKILL); a SIGINT sent to it in their place would reach that Python twice, once from the
kernel and once from uv: a Python counting its SIGINTs counted 2, three times out of three with each version, and 1 when
uv alone was signalled (a throwaway probe, not kept). With pytest started by uv 0.14.0 and SIGINT sent to the group
(`int-group-uv`), the command exited 130 and kept the 8 finished verdicts in three runs out of three. An earlier probe
of the same setup with uv 0.13.7, not kept either and run alongside two other experiments, saw the run carry on to its
end once in three (exit 0, 30 rows): a lead, not a measurement. So uv does not stop a SIGINT from reaching pytest, but a
teardown that begins with SIGINT is not shown to be a change to the supervisor alone: #457 has to choose between
signalling the group and signalling pytest alone, and check its choice on the Linux runner.

The command excludes the tests marked `slow` (the Hypothesis property tests and the
fuzz tests). They exercise every rule, so gremlins would select them for almost every
mutant and a run would take hours instead of minutes. They still run in the normal
suite (`uv run pytest`) and in the scheduled fuzz job.

One test that exercises every rule is not marked `slow`, on purpose:
`tests/test_rule_docs.py::test_rule_reference_is_current` builds the rule
reference, which runs the linter on each of the 778 flagged graph cases, and
fails when a mutant changes a message any of them reports. The build takes
about 7 s on an idle laptop (0.3 s when it ran one case per rule), most of it
in the scale cases of CLS014, CLS021, CLS025 and SEC004. gremlins selects the
test for nearly every mutant of `rules/`, but it runs a mutant's tests most
specific first (those covering the fewest lines) and stops at the first
failure, so this broad test runs only when no narrower one kills the mutant:
chiefly for survivors. If the scheduled job nears its timeout, check its share
with `--durations` before marking it `slow`, since that would give up the
messages it pins.

A class decorator runs at import, before any test, so coverage ties it to no test and gremlins
runs the whole suite for its mutant, in collection order, stopping at the first failure.
`tests/conftest.py` therefore collects `test_value_objects_are_frozen` first, which kills the
`@dataclass(frozen=True)` mutants within the mutant timeout (issue #71). Keep that name for the
test that lists the frozen classes.

Do not run any other pytest session in the same checkout while a mutation run is in
progress. The run pre-scans coverage into the repository-root `.coverage` (statement
data), and a concurrent `pytest -n auto` writes branch-coverage worker files that
cannot be combined with it, which aborts that session with `coverage.exceptions.DataError:
Can't combine branch coverage data with statement data`. If it happens, stop both runs,
delete `.coverage` and `.coverage.*`, and start again.

CI adds `--gremlin-report=console,json,html --gremlin-audit-pardons`, and
`--gremlin-max-pardons-pct=5` in a narrowed run. Reports are written to `coverage/gremlins/`
(`gremlins.json`, HTML). A narrowed run uploads them as `mutation-reports`, a shard as
`mutation-reports-SHARD-attempt-N`, and the last job uploads the merged `gremlins.json`, without the `selected_tests` of each mutant (they
are nearly all of its size), as `mutation-union-attempt-N`.

pytest-gremlins 1.15.1 has no minimum-score option. It does provide
`--strict-pardons`, `--max-pardons` and `--gremlin-max-pardons-pct` for
suppression limits. Score thresholds are therefore enforced by
`mutation_gate.py`, which reads `gremlins.json` and applies the same formula as
the library: `(zapped + timeout) / (total - pardoned)`. Survived and errored
mutants count against the score.

## Growth of the run (#300)

What was measured, from the job log of scheduled run 49374035799 (2026-12-14) and the figures the docs and issues
recorded before it:

| Date | Mutants | Pre-scan | Mutants phase | Per mutant | Source |
| --- | ---: | ---: | ---: | ---: | --- |
| 2026-11-13 | 2422 | | | | the run ended on a runner shutdown at about 1 h 45 |
| 2026-11-28 | 3104 | 15 min | 95 min | 1.8 s | run 46122669870 |
| 2026-12-14 | 3188 | 20.0 min | 117.7 min | 2.2 s | run 49374035799 (`mutation_runs.py`) |
| 2026-12-21 | 3183 | 19.3 min | 116.0 min | 2.2 s | run 50783913446 (`mutation_runs.py`) |
| 2026-12-28 | 3228 | 20.1 min | 122.5 min | 2.3 s | run 52288472377 (`mutation_runs.py`) |

- The count did not keep growing at 28% a fortnight: 3104 to 3188 is 2.7% in sixteen days. The estimate "used up in
  about a month" rested on two points and is withdrawn.
- The time grew faster than the count: 2.7% more mutants took 24% longer on the mutants and 33% longer on the
  pre-scan. The cost follows the size of the suite (each mutant runs its covering tests; the pre-scan runs them all),
  not only the number of mutants.
- Throughput fell during the run: 50, 28, 20 and 13.5 mutants a minute over its four quarters of 797 mutants. The
  log does not say why; the order of the files and the timed-out mutants (each waits the mutant timeout in a worker)
  are the candidates, and a per-file timing would tell.
- Before the confirmation of the timed-out mutants (see "Reading the runs") the step had used 138 of 180 minutes
  (77%). The confirmation after it took at least 25 minutes in that run, so the whole run needed at least 163
  minutes (91%), and the number of timed-out mutants decides the rest.
- Read again on 2026-12-23, with the second supervised run: the supervisor no longer ends the confirmation for its
  silence (#357), and the 180 minute limit cut it after at least 44.6 minutes, so a full run needs at least 180 minutes
  and no full run has written a report since 2026-11-11 (dispatch 42975786493, 2208 mutants, `overall: 96.7%`). The trigger below (144 minutes twice) could never fire: a run
  that does not finish has no step duration under the limit to compare.
- What the timed-out mutants are. The only hosted reports of runs since the plugin confirms timeouts are narrowed. In
  run 46262810575 (2026-11-29; 339 mutants in its report, one of them pardoned, so 338 in its `Progress`) every error is a timeout the plugin did not count as a kill because *the
  gremlin's tests are too slow even without the mutant*: three mutants of `cli.py` whose selections hold 1065 to 1072
  tests, and one whose selection is the whole suite (14396 tests). Their unmutated runs did not finish in 30 s. Each
  costs about 90 s: 30 in the pool, then, in the silent wait, 30 alone and 30 unmutated (the unmutated run is made
  once per distinct selection, so mutants that share one share it). It counts against the score as an error, not as
  a timeout: that run's `summary.timeout` is 0. 19 of the 339
  took more than 15 s, among them three survivors at 27 to 28 s, so near the limit that a slower runner turns them
  into timeouts. They are mutants on lines that a thousand tests cover, not mutants that hang. If the full scope has
  them at the same rate, 1 to 2% of 3183 is about 30 to 60 mutants and, at about 60 s each in the wait, as many
  minutes of confirmation, which fits the at least 44.6 minutes measured.

The four options of #300, weighed with that:

1. *Shard by module.* Every shard pays the pre-scan (20 minutes, and growing with the suite), so four shards would
   spend 80 runner minutes on it (against 20) to bring the mutants from 118 minutes to about 30 of wall clock, need the
   gate to merge four reports and compute the pardon limits on their union, and would pay the confirmation once per
   shard. It is the way out when the run does
   not fit, not before.
2. *A narrowed run on changed files, more often.* Narrowed dispatches finished in 16 to 22 minutes (76 to 338
   mutants). This is cheap and gives a verdict per change, but it does not replace the whole-scope run: the pardon
   limits and the per-operator minimums are read on the whole scope.
3. *Cut the pre-scan by running only the tests that import the target.* The pre-scan is pytest-gremlins' own
   coverage collection; there is no option for it, so this needs the plugin to change. Not decided here.
4. *Accept the limit, with an alarm.* The limit was 180 minutes. What is missing is the warning before it is
   reached.
5. *Set `mutant_timeout`.* A longer limit would turn the slow selections into verdicts (zapped or survived) and take
   them out of the errors, but a mutant that really hangs would cost twice the longer limit (in the pool, then alone);
   a shorter one would make more of them. The
   per-mutant durations of a finished full run are needed to choose a value, and no full run has finished.

Decision (2026-12-20): **4 now, 2 next, 1 only when a trigger is met, 3 not at all without the plugin.** The 180 minute
limit stays. The trigger for sharding is a full run whose step lasted more than 144 minutes (80% of the limit) twice
in a row, the alarm being the figure `mutation_runs.py` prints. The work this decides is in issues, not in this
change: a step that warns above 144 minutes; a per-file timing of the mutants phase and the count of mutants that
timed out in the pool (which, with their distinct selections, set the confirmation); and a scheduled narrowed run on the files a change touched.

Decision revised (2026-12-23): **4, with the limit raised to 300 minutes; then 5 or 1 on the first finished run.** The
decision of 2026-12-20 kept 180 minutes on a run that needed at least 163; the next run needed more than 180, and a run
that is cut gives no verdict, no score and no count of its timeouts, which is what every other option needs. A run
needs about 135 to 138 minutes before the confirmation and, at the rate above, about an hour of it: about 200 minutes.
300 is that plus half again, the rule that gave 180 from the 120 minutes run 46122669870 lasted before the limit of
then cut it (2026-11-28); GitHub's hosted runners allow
360. It costs only time on a hosted runner, which a public repository does not pay for, and a run that hangs silently
is still ended after 25 minutes by the supervisor. What would show this wrong: a full run that the 300 minute limit
cuts, or one whose step passes 240 minutes (80%). The first finished run's `gremlins.json` gives each mutant's duration
and a lower bound on the mutants that timed out in the pool: its timeouts and its errors "too slow even without the
mutant" (a pooled timeout that then finished alone is reported zapped or survived, #299). Option 5 is sized on the
durations, not on that count. It then decides between 5 (a `mutant_timeout` that the slow selections fit,
or faster tests for them) and 1 (shards), against the 80% trigger now read on 300 minutes. The warning above 80%, the
per-file timing and the narrowed run on changed files stay as issued.

The 300 minutes are an estimate from two cut runs and the narrowed reports, not a measured budget, and pull requests
skip the mutation job, so nothing before the merge runs the job under it. The acceptance is the first full run on
`main` after the merge (a dispatch, or the Monday schedule): it passes when `mutation_runs.py RUN_ID` reads it as
*finished*, with a complete `gremlins.json`, its phases and "at least N mutants timed out in the pool"; #300 stays open until it
does. A run that the 300 minutes still cut fails it, and then the timed-out mutants are capped (5) or the run is
sharded (1) without waiting for a report, since none will come.

**That run failed it (2026-12-28).** Scheduled run 52288472377, the first Monday run under the 300 minute limit,
printed `Progress 3228/3228` and then nothing for 157.2 minutes until the limit cut it: no report, no score, no count
of timeouts. The supervisor did not end it for silence, so, unless the supervisor failed, processes kept registering
with its hook (#357). That is what confirming timed-out mutants looks like, and also what a hang that keeps starting
processes would look like; that run's `mutation.log` does not tell them apart (runs since #485 say what started). By the condition above, option 5 or
option 1 was due.

**Decision (2027-01-02, #356): option 1, shards.** What was measured first, with the same job narrowed by `paths` on `main`
(minutes, `mutation_runs.py`; *timed out* counts the timeouts of the report and the errors "too slow even without the
mutant"):

| Shard | Run | Mutants | Timed out | Before the first mutant | Mutants phase | After the last mutant |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `core` | 53194627242 | 305 | 18 | 22.1 | 8.2 | 18.1 |
| `reporting` | 53200682947 | 605 | 12 | 22.7 | 11.3 | 11.1 |
| `adapters`, without `source_locations.py` | 53213623476 | 290 | 8 | 23.0 | 6.0 | 6.9 |
| `rules-shapes` | 53252652307 | 519 | 75 | 18.9 | 23.4 | 62.1 |
| `rules-owl` | 53263728022 | 533 | 64 | 23.2 | 27.9 | 53.4 |
| `rules-metadata` | 53274414255 | 434 | 18 | 18.3 | 17.8 | 21.9 |
| `rules-terms` | 53280569559 | 438 | 28 | 22.0 | 19.1 | 32.5 |

- The silent wait was the confirmation, not a hang: each of these runs finished, and the wait grows with the mutants that
  timed out, at close to a minute each.
- The seven runs hold 223 such mutants and 206 minutes of confirmation. With the 142.6 minutes the full run spent before its
  last mutant, that is 349 minutes: more than the 300 of the limit, which is why the run was cut, and too near the 360
  that GitHub allows.
- Two kinds of mutant time out, and shards remove neither. 43 of the 223 select the whole suite, since their line runs at import.
  Most of the others, nearly all in `rules/`, select one test of the registry that took 26 s; #454 takes that test out of
  the mutation run. That shortens the two slowest shards: `rules-shapes`, run again on the branch of #454 (run
  53278473364, the same 519 mutants), took 19.8 / 20.4 / 19.4 minutes instead of 18.9 / 23.4 / 62.1, with 26 mutants
  timed out instead of 75; `rules-owl` has the same cause and is not measured again. Without any confirmation the run
  still needs 142.6 minutes, so the two changes add up: #454 makes the wait shorter, and shards make the run fit whatever is left of it.
- Option 5 does not remove it. A shorter `mutant_timeout` makes each confirmation cheaper and more mutants time out; a
  longer one makes the real hangs dearer. Nearly all the timed-out mutants are errors, which count against the score.

How it works:

- `.github/mutation-shards.toml` names the files of each shard. A test, and the plan job, fail when a file of the scope
  is in no shard or in two, so **a new module must be put in a shard**.
- Each shard pays the pre-scan (about 20 minutes): seven shards spend about 140 runner minutes on it, against 20. On a
  public repository that costs nothing but runners.
- The limit, 160 minutes, is the slowest shard measured (`rules-owl`, 104.5) plus half again. It was measured
  before #454, so it is an upper bound: measure again before lowering it. When a shard nears it, move files to a
  shorter shard or add one; change the limit, its comment and `mutation_runs.py` together.
- The minimums and the limit on pardons are read on the union, in the last job. They would mean less in a shard:
  `rules-shapes` alone scores 83.6%, under the overall minimum, and pardons gathered in one module could pass 5% of a shard.
- The last job **fails in advisory mode too** when a shard has no report, an empty or partial one, one of another
  run, attempt or commit, or mutants of another shard's files, or when its command did not run to its end (124, a
  cancel, any status above 1). A union with a hole has no score.
- A shard with such a report is red itself, so "Re-run failed jobs" runs that shard and the last job again. The others
  keep their artifact, whose name holds the attempt, and the last job reads the latest of each. It trusts them only
  when every shard job succeeded. In blocking mode a shard whose pytest exited with 1 stays green and the last job fails:
  re-run that shard by its own button, which runs the last job again too.

What would show this wrong: a full run on `main` in which a shard does not finish in 160 minutes. No sharded run has
been made when this is written; #356 stays open until `mutation_runs.py` reads one on `main` as *finished* and the next
scheduled run is green.

## Operators

The operator set in `[tool.pytest-gremlins]` is the policy set. The gate fails
if a report contains an operator outside this table.

| Operator | Mutations | Minimum score |
| --- | --- | --- |
| comparison | `<`, `<=`, `>`, `>=`, `==`, `!=` swaps | 85% |
| arithmetic | `+ - * / // % **` swaps | 85% |
| boolean | `and`/`or`, `True`/`False`, `not x` removal | 90% |
| boundary | constants shifted by +/-1 in comparisons | 80% |
| return | return values replaced by `None`, empty or negated | 80% |
| **Overall** | all of the above | **85%** |

Boolean has the highest bar because it was the original gate and guards rule
logic. Boundary and return mutants produce more equivalent mutants and have the
lowest bar. Raise a threshold only after two consecutive scheduled runs exceed
it by 5 points; lowering one requires the waiver process below.

## Scope

In scope: the engine, linter, CLI, loader, the cached graph facts every rule reads (`context.py`), the bounded worker (`worker.py`), import closure, reporting, the quality snapshot (`quality.py`), source locations, `adapters/` and `rules/`
(the `paths` setting in `pyproject.toml`). Out of scope: tests, `docker/`,
`.github/`, and modules not listed in `paths`. Adding a source module
to `paths` is a policy change: it enters in advisory mode until it meets the
thresholds in a scheduled run, then becomes blocking. `paths` must be updated in the
same change that moves logic, so that scope never silently shrinks. A new module in the scope, also one added to
`adapters/` or `rules/`, is put in a shard of `.github/mutation-shards.toml`; a test fails until it is.

## Survivor triage and waivers

Every survivor or errored mutant listed in the gate output must be resolved
within the next two scheduled runs by one of:

1. Kill it: add or strengthen a test (preferred).
2. Remove dead code that makes the mutant equivalent.
3. Pardon it with a gremlins pragma carrying a reason and justification,
   on a line that holds only that mutant, with a row in `docs/mutation-pardons.md`
   (`tests/test_mutation_pardons.py` enforces both). A reviewer other than
   the author must approve the pragma in the PR. One reason is allowed:
   - `equivalent`: an equivalent mutant, or an unobservable side effect;
4. Waive a threshold temporarily: open an issue naming the operator, current
   score, owner and expiry date (at most 30 days) and link it in the PR that
   lowers the constant in `mutation_gate.py`.

Pardons are limited to 5% of mutants: of the whole scope in a full run (`mutation_gate.py --max-pardons-pct 5`, in the
last job), of the narrowed files in a narrowed one (`--gremlin-max-pardons-pct=5`). Run
`uv run pytest -m 'not slow' --gremlins --gremlin-audit-pardons` to list active pardons;
review them quarterly. `docs/mutation-pardons.md` lists them with their mutants and
records each audit.

## Blocking versus advisory

| Context | Mode |
| --- | --- |
| Pull requests | Not run (kept out of the fast path). |
| Weekly schedule | Advisory by default; blocking when the repository variable `MUTATION_GATE_MODE` is `blocking`. |
| Manual dispatch | Chosen by the `mutation_mode` input. |

Advisory mode reports violations as warnings and still uploads artifacts.
Blocking mode fails the job on any threshold violation, an out-of-policy
operator, a missing report, or a non-zero pytest exit status. In a full run that is the last job, on the union of the
shards; a shard without a usable report fails in both modes. Set
`MUTATION_GATE_MODE=blocking` once a baseline run meets every threshold; the
first scheduled runs establish that baseline, which is why the default is
advisory. A release must not be cut while the latest scheduled run is red in
blocking mode.

## Which tests only the mutation-driven layer kills (#318)

The tests in `tests/test_mutation_*.py` and `tests/test_coverage_*.py` (the *layer*) were written to kill a surviving
mutant or to cover a line. Whether they kill anything that no other test kills is read with
`scripts/mutation_layer.py`, from two runs of the same commit and scope, and it is the question before any of them is
deleted.

The report cannot give a kill matrix. With `--gremlin-parallel`, which is how the job runs, every `killing_test` of
`gremlins.json` is `"unknown"`, and even a known one would be only the first test that failed. What the report does hold
is `selected_tests`, the tests run against each mutant. Two runs and that list bound the answer from both sides:

1. The baseline (the job's command, with `--gremlin-clear-cache --gremlin-report=json`): keep `gremlins.json`.
2. The same run with `--ignore-glob='tests/test_mutation_*.py' --ignore-glob='tests/test_coverage_*.py'`: keep its
   `gremlins.json`. A mutant that is zapped in the first and survives in the second is killed by the layer only.
3. Straight after each run, on the tree it ran on, write what the report is a report of (a `gremlins.json` holds no
   commit, no tool version and no test tree):
   `uv run python scripts/mutation_layer.py provenance baseline.json --role baseline --targets PATHS`, and the same with
   `without-layer.json --role without-layer`. Give `--targets` and `--operators` exactly as the runs had them. The
   sidecar (`REPORT.provenance.json`) holds the pytest-gremlins and Python versions, the targets, the operators, the
   hashes of `src/`, of `pyproject.toml` and `uv.lock`, of the tests outside the layer and of the layer's own files (they
   are on disk in the second run, which only ignores them), and the hash of the report itself.
4. `uv run python scripts/mutation_layer.py compare baseline.json without-layer.json --full-scope --collect`. It refuses
   a report without a sidecar, a sidecar of another report or role, and two runs that differ in any of the above; the
   commit is shown and not compared, because equal content is the stricter test and a rebase changes only the commit.
   A sidecar cannot show that the tree stayed unchanged between the run and the command that wrote it: do not edit the
   tree in between.

The output has three classes of layer test. *Proven necessary*: the only layer test selected for a layer-only mutant, so
the only killer of it. *Candidates*: selected for no layer-only mutant, so the only killer of no mutant (the argument is
in the script's docstring and checked against a brute-force model in `tests/test_mutation_layer_ablation.py`).
*Undetermined*: sharing a layer-only mutant with others; one more run with the test or its file deselected settles it.
The reading is advisory and prints that: it is not a gate for deleting a test, with or without provenance. Candidates are a bound on what can go, not a verdict: the reading is of mutants, not of the behaviour a test states, and
`--full-scope` must only be given for two whole-scope runs, since in a narrowed run a test that kills mutants elsewhere
looks useless. A mutant that times out or errors without the layer is counted as unclear, never as layer-only.

A full-scope pair of runs is two runs of more than five hours each on one hosted runner (see "Growth of the run"); the job cannot yet be asked to leave the layer out
(its `paths` input narrows the mutated files, not the tests), so the second run is made by a maintainer on a machine that
can spend the time, or after the issue that adds that input. No test is deleted on the evidence of a narrowed run.
