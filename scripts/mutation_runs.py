"""Read what each run of the mutation job came to, for the ten clean runs of #357 and the checks of #365.

The mutation job of ``.github/workflows/validation.yml`` runs pytest-gremlins under ``mutation_watchdog.py`` (#360).
Whether the supervisor works on the hosted worker tree, and whether the hang of #357 is gone, is read from the runs
themselves: the steps of the job, its log (the runner's orphan cleanup) and the ``mutation-reports`` artifact
(``mutation.log`` and ``gremlins.json``).  This script fetches them with ``gh`` and prints one row per run:

    uv run python scripts/mutation_runs.py [--limit N] [--since ISO-TIME] [RUN_ID ...]

Without ``RUN_ID`` it reads the latest ``--limit`` runs of the workflow on ``--branch`` that ran the mutation job.
``--since`` keeps the runs created at or after that time (the merge of the supervisor, to count only supervised
runs).  It reads and never dispatches: the dispatches are the maintainer's (docs/mutation-policy.md, "Reading the
runs").

Since #356 a full run is one job for each shard of ``.github/mutation-shards.toml``, each with an artifact of its own,
and a last job that applies the policy to the union of their reports.  Such a run is still one row with one verdict:
it is *finished* only when every shard finished.  A narrowed run, and a run before #356, is one job.

Each run gets one verdict (:data:`VERDICTS`).  Only a *finished* full dispatch counts towards the ten clean runs, and
the count is of consecutive runs from the newest, so a hang resets it.  It is counted over the runs discovered, never
over named ones: a list of ids could leave out the run that broke it.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import re
import signal
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

WORKFLOW = "validation.yml"
JOB = "Mutation testing"
ARTIFACT = "mutation-reports"
RUN_STEP = "Run mutation tests"
POLICY_STEP = "Enforce mutation policy"
UPLOAD_STEP = "Upload mutation reports"
SHARD_JOB = re.compile(rf"{JOB} \(([a-z0-9-]+)\)")
SHARD_SCOPE = re.compile(r"shard (\S+) of (\d+)")
UNION_JOB = "Mutation policy on the shards"
UNION_LINE = re.compile(r"mutation policy judges the union of the shards$", re.MULTILINE)
STATUS_LINE = re.compile(r"^mutation command exit status: (\d+)$", re.MULTILINE)
SCOPE_LINE = re.compile(r"^mutation scope: (.+)$", re.MULTILINE)
RUN_LINE = re.compile(r"^mutation run: (\d+) attempt (\d+) commit (\S+)$", re.MULTILINE)
FULL_SCOPE = "full"
PROGRESS = re.compile(r"Progress (\d+)/(\d+)")
STACK_HEADER = re.compile(r"^--- stacks of process (\S+) ---$", re.MULTILINE)
FRAME = re.compile(r'^\s*File "([^"]+)", line (\d+) in (\S+)', re.MULTILINE)
ORPHAN = re.compile(r"Terminate orphan process: pid \((\d+)\) \(([^)]*)\)")
JUDGED_LINE = re.compile(r"mutation policy judged exit status: (\d+)$", re.MULTILINE)
GATE_READ = re.compile(r"overall: \d+(?:\.\d+)?% \(minimum ")
NEXT_STEP = "##[group]Run "
LOG_LINE = re.compile(r"^[^\t]*\t[^\t]*\t(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?)Z (.*)$")
START_MARK = "mutation_watchdog.py mutation.log"
# The supervisor's last lines (.github/scripts/mutation_watchdog.py, ``_status``), matched whole at the end of a line:
# the text alone, printed by anything else, is not the supervisor's.
HANG_LINE = re.compile(r"::error::the command was ended after [\d.]+ silent minutes$", re.MULTILINE)
CANCEL_LINE = re.compile(r"::error::the supervisor got (SIG[A-Z0-9]+) and ended the command; this is not a hang$", re.M)
# The supervisor's count of what started after the last output (#485), kept as it was written.  It can be glued to the
# last Progress, and the log also holds what the tests print, so it is taken only with the token of its first line.
TOKEN_LINE = re.compile(r"mutation supervisor token: ([0-9a-f]{16})\n")
TIMED_OUT = 124
JOB_TIMEOUT_MINUTES = 160  # timeout-minutes of the mutation job: a job cut at it was not cancelled by hand
CUT_WITHIN_MINUTES = 10  # a job the limit cut ends soon after it (run 46433430634: 18 seconds)
EXCEEDED = "has exceeded the maximum execution time"  # the runner's annotation on a job cut at its time limit
FINISHED = "finished"
UNCERTAIN = "uncertain"
SUPERVISED_CANCEL = "cancelled, the supervisor ended the command"
SUPERVISED_LIMIT = "cut at the time limit, the supervisor ended the command"
HUNG_BEFORE_THE_SUPERVISOR = "hung before the supervisor"
VERDICTS = (
    FINISHED,
    "hang ended by the supervisor",
    SUPERVISED_CANCEL,
    SUPERVISED_LIMIT,
    HUNG_BEFORE_THE_SUPERVISOR,
    "cancelled",
    UNCERTAIN,
    "no evidence",
    "failed",
)
"""*finished*: the step ran to its end, pytest-gremlins exited 0 or 1, wrote a complete ``gremlins.json`` and did not
stop at a partial ``Progress``.  *hang ended by the supervisor*: its line after 25 silent minutes, and exit 124 (or,
without the step's status, the policy step judging 124).  *cancelled, the supervisor ended the command*: its line
naming signal N, and exit 128 + N (or, without the step's status, a cancelled step).  *cut at the time limit, the
supervisor ended the command*: the same, on a job the time limit cut (the runner's cancel is a cancel too; nobody
cancelled it, and the run needed more than the limit).  *hung before the supervisor*:
the job was cut at its time limit with the log ending on ``Progress N/N`` and no supervisor line (the runs of #357).
*cancelled*: cut another way.  *uncertain*: the supervisor's line and the status disagree, or a 124 without the line.
*no evidence*: no artifact to read.  *failed*: anything else."""
Gh = Callable[[Sequence[str]], str]


@dataclass(frozen=True)
class Phases:
    """How long a run spent before its first mutant, on the mutants, and waiting for the output that follows the last.

    pytest-gremlins prints ``\rpytest-gremlins: Progress k/N`` as each mutant's result comes in, carriage return first
    and no newline, then confirms the mutants that timed out, one distinct selection after another and silently
    (#299), and only then prints its report.  The runner stamps a line when it ends, so the line of ``Progress k/N``
    is stamped when the next output arrives: the ``\r`` of mutant k + 1, or, for ``N/N``, whatever follows the wait
    (run 49374035799 stamped ``Progress 3188/3188`` with the supervisor's line glued to it, 25 minutes on).  So the
    stamp of ``Progress N-1/N`` is when the last mutant's result came in and that of ``N/N`` the end of the wait:
    ``tail`` is the wait and holds no mutant, and ``prescan`` holds the first mutant.  Since #357 a new process that
    loads the hook is activity, so the confirmation is not ended for its silence: a run ended in that wait was cut by
    the time limit (run 50783913446) or, before that change, by the supervisor's 25 minutes (run 49374035799), and its
    wait is a lower bound.
    """

    prescan: float  # seconds from the start of the command to the first stamped Progress (the second mutant's result)
    mutants: float  # seconds from that stamp to the stamp of the one before the last (the last mutant's result)
    tail: float | None  # seconds from the last mutant's result to the output after it; None: the log stops before N/N


@dataclass
class Evidence:
    """What one run left: the mutation job's steps and log, and the files of its artifact."""

    run: Mapping[str, Any]
    job: Mapping[str, Any] | None = None
    job_log: str | None = ""  # None: the log could not be fetched, which is not the same as a log without orphans
    mutation_log: str | None = None
    report: Mapping[str, Any] | None = None
    annotations: str | None = None  # the job's annotations (where the runner says it cut the job at its time limit);
    # None: they could not be read, and only the job's duration is left to say whether the limit cut it
    shard: str = ""  # the shard this is the evidence of
    shards: list[Evidence] = field(default_factory=list)  # of a sharded run, whose own job is the one on the union


@dataclass
class Reading:
    """One run, read."""

    run_id: int
    created_at: str
    event: str
    sha: str
    verdict: str
    status: int | None
    progress: str
    scope: str = ""
    branch: str = ""
    stacks: list[str] = field(default_factory=list)
    orphans: list[str] = field(default_factory=list)
    checks: dict[str, bool | None] = field(default_factory=dict)  # None: a check the run gave nothing to hold to
    limit_from_duration: bool = False  # the verdict says the limit cut the job, read from its duration alone
    phases: Phases | None = None
    starts: str = ""  # what the supervisor saw start after the last output, in its own words; "" before #485
    timed_out_mutants: int | None = None
    too_slow_unmutated: int = 0  # timeouts the plugin did not count as kills (their unmutated selection timed out too)
    shards: dict[str, Reading] = field(default_factory=dict)  # by shard name; empty for a run of one job


def starts(log: str | None) -> str:
    """What the supervisor saw start after the last output (#485); ``""`` without its line.

    In a run cut in the silent wait after its last ``Progress``, each *mutant run* is a mutant that timed out in the
    pool and was run again alone, so their number is how many had been confirmed, or were being, when the run ended."""
    token = TOKEN_LINE.match(log or "")
    if token is None:
        return ""
    found = re.search(rf"mutation supervisor {token[1]}: (.+)$", log or "", re.MULTILINE)
    return found[1] if found else ""


def _steps(job: Mapping[str, Any] | None) -> dict[str, str]:
    """Each step's conclusion by name (``""`` while one has none)."""
    return {s.get("name", ""): s.get("conclusion") or "" for s in (job or {}).get("steps", [])}


def exit_status(log: str | None) -> int | None:
    """The exit status the step wrote to the end of ``mutation.log`` (since #365); ``None`` before, or when cut."""
    found = STATUS_LINE.findall(log or "")
    return int(found[-1]) if found else None


def scope(log: str | None) -> str:
    """What the run measured, as the step wrote it since #365: ``full`` or the narrowed ``paths``; ``""`` before."""
    found = SCOPE_LINE.findall(log or "")
    return found[-1] if found else ""


def same_attempt(run: Mapping[str, Any], log: str | None) -> bool:
    """``mutation.log`` names this run, its attempt and its commit (since #365): an artifact is not taken for another
    attempt's, nor read for a run it did not come from."""
    found = RUN_LINE.findall(log or "")
    if not found:
        return False
    run_id, attempt, commit = found[-1]
    expected = (str(run.get("databaseId", "")), str(run.get("attempt", 1)), str(run.get("headSha", "")))
    return (run_id, attempt, commit) == expected


def last_progress(log: str | None) -> str:
    """The last ``Progress N/N`` of the log, ``""`` without one."""
    found = PROGRESS.findall(log or "")
    return f"{found[-1][0]}/{found[-1][1]}" if found else ""


def _stamp(value: str) -> datetime:
    """A runner stamp (nanoseconds) as a time; ``fromisoformat`` takes at most microseconds."""
    whole, _, fraction = value.partition(".")
    return datetime.fromisoformat(f"{whole}.{fraction[:6]}" if fraction else whole)


def phases(job_log: str | None) -> Phases | None:
    """The pre-scan, the mutants and the wait after the last of them, read from the stamps of the job log.

    ``None`` without the log or without three ``Progress`` lines (a run served from the cache, or a narrow one).
    """
    if not job_log:
        return None
    start: datetime | None = None
    progress: list[tuple[datetime, int, int]] = []
    for line in job_log.splitlines():
        match = LOG_LINE.match(line)
        if match is None:
            continue
        stamp, text = _stamp(match.group(1)), match.group(2)
        if start is None and START_MARK in text:
            start = stamp
        found = PROGRESS.findall(text)
        if found:
            progress.append((stamp, int(found[-1][0]), int(found[-1][1])))
    if start is None or len(progress) < 3:  # noqa: PLR2004 -- the first, the one before the last, the last
        return None
    first, before, last = progress[0][0], progress[-2][0], progress[-1]
    tail = (last[0] - before).total_seconds() if last[1] == last[2] else None
    return Phases((first - start).total_seconds(), (before - first).total_seconds(), tail)


def _ends_on_completed_progress(log: str) -> bool:
    """The last line is ``Progress N/N``: every mutant was done, so the job hung afterwards (a cut at ``1/10`` is a
    cancellation in the middle of the run)."""
    lines = [line for line in log.splitlines() if line.strip()]
    last = PROGRESS.search(lines[-1]) if lines else None
    return last is not None and last[1] == last[2]


def _ran_to_the_limit(job: Mapping[str, Any] | None, annotations: str | None = None) -> bool:
    """The time limit cut the job, not someone cancelling it.  When the annotations were read they decide, both ways:
    the runner wrote "has exceeded the maximum execution time" on each of the seven jobs its limit cut (2026-11-23 to
    2026-12-21, whatever the limit was then; run 46122669870 was cut at the former 120 minutes), so a job cancelled by
    hand a minute before the limit is not taken for one it cut.  Only when they could not be read is the job's
    duration used: it ran for the present limit, and not much longer, which a job under a former, higher limit could
    (:func:`_limit_from_duration` says so in the table)."""
    if annotations is not None:
        return EXCEEDED in annotations
    try:
        started = datetime.fromisoformat(str((job or {})["startedAt"]))
        completed = datetime.fromisoformat(str((job or {})["completedAt"]))
    except (KeyError, ValueError):
        return False
    minutes = (completed - started).total_seconds() / 60
    return JOB_TIMEOUT_MINUTES - 1 <= minutes <= JOB_TIMEOUT_MINUTES + CUT_WITHIN_MINUTES


def _limit_from_duration(evidence: Evidence) -> bool:
    """The verdict says the time limit cut the job, and only the job's duration says so: its annotations could not be
    read, so a cancel by hand in the last minute of the limit would read the same."""
    return evidence.annotations is None and classify(evidence) in {SUPERVISED_LIMIT, HUNG_BEFORE_THE_SUPERVISOR}


def complete_report(report: Mapping[str, Any] | None, log: str) -> bool:
    """``gremlins.json`` holds a result for each gremlin its summary counts (an empty or partial file does not), and
    the log, when it shows progress, shows it complete.  A run whose every gremlin came from the cache prints no
    progress: the report alone says it then."""
    results = report.get("results") if isinstance(report, Mapping) else None
    if not isinstance(results, list) or not results:
        return False
    if not all(isinstance(r, Mapping) and "status" in r and "operator" in r for r in results):
        return False
    summary = report.get("summary") if isinstance(report, Mapping) else None
    if not isinstance(summary, Mapping) or summary.get("total") != len(results):
        return False
    found = PROGRESS.findall(log)
    return not found or found[-1][0] == found[-1][1]


def policy_section(job_log: str | None) -> tuple[int | None, str]:
    """The status the policy step says it judged, and what that step printed after (up to the next step); ``None``
    when the job log is missing or the step did not print it (before #365, or it did not run)."""
    found = list(JUDGED_LINE.finditer(job_log or ""))
    return (int(found[-1][1]), _rest_of_step(job_log or "", found[-1])) if found else (None, "")


def _rest_of_step(job_log: str, line: re.Match[str]) -> str:
    """What the step that printed ``line`` printed after it."""
    rest = job_log[line.end() :]
    end = rest.find(NEXT_STEP)
    return rest if end < 0 else rest[:end]


def stacks(log: str | None) -> list[str]:
    """For each process whose stack the supervisor dumped, its innermost frame as ``file:line in function``.

    faulthandler prints the most recent call first, so the first frame after a header is where the process sat."""
    text = log or ""
    found: list[str] = []
    headers = list(STACK_HEADER.finditer(text))
    for index, header in enumerate(headers):
        end = headers[index + 1].start() if index + 1 < len(headers) else len(text)
        frame = FRAME.search(text, header.end(), end)
        where = f"{Path(frame[1]).name}:{frame[2]} in {frame[3]}" if frame else "no frame"
        found.append(f"{header[1]}: {where}")
    return found


def _supervised(log: str, status: int | None, cut: bool, job_log: str | None, *, limit: bool = False) -> str | None:
    """The verdict when the supervisor ended the command, read from its line and set against the status; ``None``
    when it did not.  Its line without a status that agrees is *uncertain*, and so is its 124 without its line.  A
    cancel on a job the time limit cut (``limit``) is told apart from one somebody made."""
    hang, cancel = HANG_LINE.search(log), CANCEL_LINE.search(log)
    if hang and cancel:  # the supervisor writes one or the other
        return UNCERTAIN
    if hang:
        judged = status if status is not None else policy_section(job_log)[0]
        return "hang ended by the supervisor" if judged == TIMED_OUT else UNCERTAIN
    if cancel:
        signum = getattr(signal, cancel[1], None)
        agrees = cut if status is None else signum is not None and status == 128 + int(signum)
        if not agrees:
            return UNCERTAIN
        return SUPERVISED_LIMIT if limit else SUPERVISED_CANCEL
    return UNCERTAIN if status == TIMED_OUT else None


def classify(evidence: Evidence) -> str:
    """The verdict of one run (:data:`VERDICTS`)."""
    log = evidence.mutation_log
    if log is None:
        return "no evidence"
    status = exit_status(log)
    run_step = _steps(evidence.job).get(RUN_STEP, "")
    cut = (evidence.job or {}).get("conclusion") == "cancelled" or run_step == "cancelled"
    limit = cut and _ran_to_the_limit(evidence.job, evidence.annotations)
    supervised = _supervised(log, status, cut, evidence.job_log, limit=limit)
    if supervised is not None:
        return supervised
    if run_step == "success" and status in {0, 1, None} and complete_report(evidence.report, log):
        return FINISHED
    if cut:
        return HUNG_BEFORE_THE_SUPERVISOR if limit and _ends_on_completed_progress(log) else "cancelled"
    return "failed"


def checks(evidence: Evidence) -> dict[str, bool | None]:
    """The checks of #365 item 1 that a run can answer: the artifact was uploaded and holds ``mutation.log``; the log
    ends with the step's exit status; the policy step printed that same status as the one it judged and, unless it was
    124 (which fails the policy in every mode), the gate read the report (its ``overall:`` line); and the runner found
    no orphan of the command to end.  A job log that could not be fetched confirms neither of the last two.

    The policy check is not run (``None``, neither passed nor failed) on a run whose run step was cancelled and whose
    policy step said nothing: that step has no ``if: always()``, so a cancelled or cut job skips it and it has nothing
    to be held to.  The table names it as not run, and :func:`clean` asks every check to have passed, so it cannot
    make a run clean."""
    steps = _steps(evidence.job)
    status = exit_status(evidence.mutation_log)
    policy = steps.get(POLICY_STEP, "")
    said, output = policy_section(evidence.job_log)
    # 124 must fail the policy in every mode (#365, decided 2026-12-07); another status is the gate's to judge.
    if status is None or said != status:
        judged = False
    elif status == TIMED_OUT:
        judged = policy == "failure"
    elif evidence.shard:  # the gate reads the union, in the last job; here the step accepts the shard or is red
        judged = policy == ("success" if status in {0, 1} else "failure")
    else:
        judged = policy in {"success", "failure"} and GATE_READ.search(output) is not None
    found: dict[str, bool | None] = {
        "artifact uploaded": evidence.mutation_log is not None and steps.get(UPLOAD_STEP, "") == "success",
        "artifact of this attempt": same_attempt(evidence.run, evidence.mutation_log),
        "exit status in the log": status is not None,
        "policy judged that status": judged,
        "no orphan left": evidence.job_log is not None and not ORPHAN.search(evidence.job_log),
    }
    if steps.get(RUN_STEP, "") == "cancelled" and said is None and evidence.job_log is not None:
        found["policy judged that status"] = None
    return found


WORST_FIRST = (
    "hang ended by the supervisor",
    SUPERVISED_LIMIT,
    HUNG_BEFORE_THE_SUPERVISOR,
    UNCERTAIN,
    "failed",
    SUPERVISED_CANCEL,
    "cancelled",
    "no evidence",
    FINISHED,
)
"""Which shard's verdict is the run's."""


def _read_sharded(evidence: Evidence) -> Reading:
    """One reading of a sharded run.  The scope is ``full`` when each job's log names its own shard and as many shards
    as the run has jobs; otherwise a shard is missing, and the run is not finished."""
    parts = {e.shard: read(e) for e in evidence.shards}
    named = [SHARD_SCOPE.fullmatch(part.scope) for part in parts.values()]
    whole = bool(parts) and all(
        m is not None and m[1] == name and int(m[2]) == len(parts) for name, m in zip(parts, named, strict=True)
    )
    worst = min((part.verdict for part in parts.values()), key=WORST_FIRST.index, default="no evidence")
    statuses = [part.status for part in parts.values()]
    counts = [part.progress.split("/") for part in parts.values() if part.progress]
    found: dict[str, bool | None] = {}
    for check in next(iter(parts.values())).checks if parts else ():
        values = [part.checks[check] for part in parts.values()]
        found[check] = False if False in values else None if None in values else True
    found["every shard read"] = whole
    found["policy judged the union"] = _union_judged(evidence, finished=worst == FINISHED)
    return Reading(
        run_id=int(evidence.run.get("databaseId", 0)),
        created_at=str(evidence.run.get("createdAt", "")),
        event=str(evidence.run.get("event", "")),
        sha=str(evidence.run.get("headSha", ""))[:7],
        branch=str(evidence.run.get("headBranch", "")),
        scope=FULL_SCOPE if whole else "shards, not all read",
        verdict="no evidence" if worst == FINISHED and not whole else worst,
        status=None if None in statuses else max((s for s in statuses if s is not None), default=None),
        progress="/".join(str(sum(int(c[i]) for c in counts)) for i in (0, 1)) if counts else "",
        checks=found,
        shards=parts,
    )


def _union_judged(evidence: Evidence, *, finished: bool) -> bool | None:
    """The last job's gate read the union; not run when a shard did not finish, since the job then refuses to merge."""
    line = UNION_LINE.search(evidence.job_log or "")
    if line is None:
        return False if finished else None
    policy = _steps(evidence.job).get(POLICY_STEP, "")
    return (
        policy in {"success", "failure"} and GATE_READ.search(_rest_of_step(evidence.job_log or "", line)) is not None
    )


def read(evidence: Evidence) -> Reading:
    """Read one run's evidence."""
    if evidence.shards:
        return _read_sharded(evidence)
    run = evidence.run
    return Reading(
        run_id=int(run.get("databaseId", 0)),
        created_at=str(run.get("createdAt", "")),
        event=str(run.get("event", "")),
        sha=str(run.get("headSha", ""))[:7],
        branch=str(run.get("headBranch", "")),
        scope=scope(evidence.mutation_log),
        verdict=classify(evidence),
        status=exit_status(evidence.mutation_log),
        progress=last_progress(evidence.mutation_log),
        stacks=stacks(evidence.mutation_log),
        orphans=[f"{pid} ({name})" for pid, name in ORPHAN.findall(evidence.job_log or "")],
        checks=checks(evidence),
        limit_from_duration=_limit_from_duration(evidence),
        phases=phases(evidence.job_log),
        starts=starts(evidence.mutation_log),
        timed_out_mutants=_timed_out(evidence.report),
        too_slow_unmutated=_too_slow_unmutated(evidence.report),
    )


def _timed_out(report: Mapping[str, Any] | None) -> int | None:
    """The mutants the report counts as timeouts (#299).

    With a cold cache, some of the ones the silent wait confirmed, not all; with a warm one, cached timeouts too, which
    the wait does not confirm again.
    """
    summary = (report or {}).get("summary")
    value = summary.get("timeout") if isinstance(summary, Mapping) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


TOO_SLOW = "timeout not counted as a kill"  # pytest-gremlins' error_output when the unmutated selection timed out too


def _too_slow_unmutated(report: Mapping[str, Any] | None) -> int:
    """The errors whose mutant timed out and whose selection timed out without the mutant too: the report files them
    as errors, not timeouts (run 46262810575: ``summary.timeout`` 0, and its 4 errors all of this kind)."""
    results = (report or {}).get("results")
    if not isinstance(results, list):
        return 0
    return sum(
        1
        for r in results
        if isinstance(r, Mapping) and r.get("status") == "error" and str(r.get("error_output", "")).startswith(TOO_SLOW)
    )


DISPATCH = "workflow_dispatch"


def clean(reading: Reading) -> bool:
    """The run finished a full run (not a narrowed one: the hang was only seen on full runs) and every check of #365
    holds, so a finished run whose artifact, attempt or policy cannot be confirmed is not clean, nor one with a check
    that was not run."""
    return (
        reading.verdict == FINISHED
        and reading.scope == FULL_SCOPE
        and all(ok is True for ok in reading.checks.values())
    )


def counts(reading: Reading) -> bool:
    """A run counts for #357 when it is a clean dispatch: #357 asks for ten dispatched runs."""
    return clean(reading) and reading.event == DISPATCH


def clean_streak(readings: Sequence[Reading]) -> int:
    """Consecutive runs that :func:`counts`, from the newest: the count #357 asks to reach ten.  A clean scheduled run
    between two dispatches neither counts nor breaks it; any other run breaks it (a scheduled hang is a hang), and so
    does a run that could not be read.  A run listed twice is taken once."""
    count = 0
    seen: set[int] = set()
    for reading in sorted(readings, key=lambda r: r.created_at, reverse=True):
        if reading.run_id in seen:
            continue
        seen.add(reading.run_id)
        if counts(reading):
            count += 1
        elif not clean(reading):
            break
    return count


def _phase_lines(label: str, r: Reading) -> list[str]:
    if r.phases is None:
        return []
    tail = (
        ""
        if r.phases.tail is None
        else (f", then {r.phases.tail / 60:.1f} min from the last mutant to the output after it (the wait alone)")
    )
    timeouts = (
        ""
        if r.timed_out_mutants is None
        else (
            f"; at least {r.timed_out_mutants + r.too_slow_unmutated} mutants timed out in the pool (the report "
            f"counts {r.timed_out_mutants} timeouts and {r.too_slow_unmutated} too slow even without the mutant; "
            "one that then finished alone is reported zapped or survived, #299)"
        )
    )
    return [
        "",
        f"{label} phases (read from the runner's stamps, so approximate): "
        f"{r.phases.prescan / 60:.1f} min before the first mutant, "
        f"{r.phases.mutants / 60:.1f} min on the mutants{tail}{timeouts}.",
    ]


def _start_lines(label: str, r: Reading) -> list[str]:
    return ["", f"{label}, as the supervisor saw it: {r.starts}."] if r.starts else []


def _limit_lines(label: str, r: Reading) -> list[str]:
    if not r.limit_from_duration:
        return []
    return [
        "",
        f"{label}: its annotations could not be read, so only the job's duration says the time limit cut "
        "it; a cancel by hand in the last minute of the limit would read the same.",
    ]


def _hang_lines(label: str, r: Reading) -> list[str]:
    if not r.stacks and not r.orphans:
        return []
    lines = ["", f"{label}:"]
    lines += [f"* stack of {s}" for s in r.stacks]
    return lines + [f"* orphan ended by the runner: {o}" for o in r.orphans]


def render(readings: Sequence[Reading], *, streak: bool = True) -> str:
    """The Markdown the maintainer pastes into #365 and #357; the streak only when the runs were discovered."""
    lines = [
        "| Run | Created | Event | Commit | Verdict | Scope | Exit status | Last progress | Checks failed |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in sorted(readings, key=lambda r: r.created_at, reverse=True):
        failed = ", ".join(name for name, ok in r.checks.items() if ok is False) or "none"
        not_run = ", ".join(name for name, ok in r.checks.items() if ok is None)
        failed += f"; not run: {not_run}" if not_run else ""
        status = "" if r.status is None else str(r.status)
        lines.append(
            f"| {r.run_id} | {r.created_at} | {r.event} | {r.sha} | {r.verdict} | {r.scope} | {status} | {r.progress} "
            f"| {failed} |"
        )
    verdicts = Counter(r.verdict for r in readings)
    count = (
        f"Consecutive finished full dispatches with every check passing, newest first: {clean_streak(readings)} "
        "(#357 asks for 10)."
        if streak
        else "Not counted: named runs are read, not counted (run without ids to count the discovered runs)."
    )
    lines += [
        "",
        count,
        "Verdicts: " + (", ".join(f"{v}: {verdicts[v]}" for v in VERDICTS if verdicts[v]) or "none") + ".",
    ]
    for r in sorted(readings, key=lambda r: r.created_at, reverse=True):
        for name, part in r.shards.items():
            failed = [check for check, ok in part.checks.items() if ok is False]
            status = "" if part.status is None else f", exit status {part.status}"
            lines += ["", f"Run {r.run_id}, shard {name}: {part.verdict}{status}."]
            lines[-1] += f"  Checks failed: {', '.join(failed)}." if failed else ""
    parts = [
        (label, part)
        for r in sorted(readings, key=lambda r: r.created_at, reverse=True)
        for label, part in (
            [(f"Run {r.run_id}, shard {name}", part) for name, part in r.shards.items()] or [(f"Run {r.run_id}", r)]
        )
    ]
    for details in (_phase_lines, _start_lines, _limit_lines, _hang_lines):
        for label, part in parts:
            lines += details(label, part)
    return "\n".join(lines) + "\n"


def run_gh(argv: Sequence[str], attempts: int = 2) -> str:
    """Run ``gh`` and return what it printed; a failure, tried ``attempts`` times (the API answers 502 at times),
    raises :class:`RuntimeError` with its message."""
    message = ""
    for _ in range(attempts):
        result = subprocess.run(list(argv), capture_output=True, text=True, check=False)  # noqa: S603
        if result.returncode == 0:
            return result.stdout
        message = result.stderr.strip() or result.stdout.strip()
    raise RuntimeError(f"{' '.join(argv[:4])} failed: {message}")


RUN_FIELDS = "attempt,databaseId,event,status,conclusion,createdAt,headSha,headBranch,url"


def list_runs(gh: Gh, limit: int, branch: str = "main") -> list[dict[str, Any]]:
    """The latest ``limit`` completed runs of the workflow on ``branch``, newest first."""
    argv = ["gh", "run", "list", "--workflow", WORKFLOW, "--limit", str(limit), "--json", RUN_FIELDS]
    argv += ["--branch", branch] if branch else []
    return [r for r in json.loads(gh(argv)) if r.get("status") == "completed"]


def fetch(gh: Gh, run: Mapping[str, Any], scratch: Path) -> Evidence | None:
    """The evidence of ``run``'s attempt, ``None`` for a pull request (it skips the mutation job).  Any other run
    without the job, or with it skipped, is kept without evidence: it breaks the streak rather than leave it."""
    run_id = str(run["databaseId"])
    attempt = ["--attempt", str(run["attempt"])] if run.get("attempt") else []
    jobs = json.loads(gh(["gh", "run", "view", run_id, *attempt, "--json", "jobs"])).get("jobs", [])
    sharded = [(m[1], j) for j in jobs if (m := SHARD_JOB.fullmatch(str(j.get("name", ""))))]
    if sharded:
        last = next((j for j in jobs if j.get("name") == UNION_JOB), None)
        attempts = _artifacts(gh, run, [name for name, _ in sharded])
        shards: list[Evidence] = []
        for name, job in sharded:
            number = attempts.get(name)
            artifact = f"{ARTIFACT}-{name}-attempt-{number}" if number else ""
            # the attempt its log must name is the one its artifact is of
            shards.append(_fetch_job(gh, {**run, "attempt": number or 1}, job, scratch / f"{run_id}-{name}", artifact))
            shards[-1].shard = name
        job_log = None if last is None or last.get("conclusion") == "skipped" else _job_log(gh, last)
        return Evidence(run, last, job_log=job_log, shards=shards)
    job = next((j for j in jobs if j.get("name") == JOB), None)
    if job is None or job.get("conclusion") == "skipped":
        return None if run.get("event") == "pull_request" else Evidence(run, job, job_log=None)
    return _fetch_job(gh, run, job, scratch / run_id, ARTIFACT)


def _job_log(gh: Gh, job: Mapping[str, Any]) -> str | None:
    try:
        return gh(["gh", "run", "view", "--job", str(job["databaseId"]), "--log"])
    except RuntimeError:
        return None


def _artifacts(gh: Gh, run: Mapping[str, Any], shards: Sequence[str]) -> dict[str, int]:
    """The attempt of each shard's latest artifact, up to the run's attempt: after "Re-run failed jobs" a shard that
    had passed keeps the artifact of an earlier attempt.  Read from the run's list of artifacts, so that a download
    that fails is not taken for an artifact that is not there."""
    listing = f"repos/{{owner}}/{{repo}}/actions/runs/{run['databaseId']}/artifacts"
    try:
        listed = gh(["gh", "api", "--paginate", listing, "--jq", ".artifacts[].name"]).split()
    except RuntimeError:
        return {}
    latest = range(int(run.get("attempt") or 1), 0, -1)
    found = {shard: next((n for n in latest if f"{ARTIFACT}-{shard}-attempt-{n}" in listed), 0) for shard in shards}
    return {shard: attempt for shard, attempt in found.items() if attempt}


def _fetch_job(gh: Gh, run: Mapping[str, Any], job: Mapping[str, Any], target: Path, artifact: str) -> Evidence:
    """What one job of the mutation run left; ``artifact`` is ``""`` when it left none."""
    evidence = Evidence(run, job, _job_log(gh, job))
    with contextlib.suppress(RuntimeError):  # without them, the job's duration still says whether the limit cut it
        check_run = f"repos/{{owner}}/{{repo}}/check-runs/{job['databaseId']}/annotations"
        # every page: the runner's line can follow the step's own annotations, and a page holds 30
        evidence.annotations = gh(["gh", "api", "--paginate", check_run, "--jq", ".[].message"])
    try:
        if artifact:
            gh(["gh", "run", "download", str(run["databaseId"]), "--name", artifact, "--dir", str(target)])
    except RuntimeError:
        return evidence
    log = target / "mutation.log"
    evidence.mutation_log = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else None
    report = target / "coverage" / "gremlins" / "gremlins.json"
    if not report.is_file():
        report = next(target.rglob("gremlins.json"), report)
    try:
        evidence.report = json.loads(report.read_text(encoding="utf-8")) if report.is_file() else None
    except ValueError:  # a malformed report is no report; it does not hide the other runs
        evidence.report = None
    return evidence


def main(argv: Sequence[str] | None = None, gh: Gh | None = None) -> int:
    """Entry point; prints the table and returns 0."""
    parser = argparse.ArgumentParser(description="Read what each run of the mutation job came to (#357, #365).")
    parser.add_argument("runs", nargs="*", type=int, help="run ids; default: the latest --limit runs")
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--branch", default="main", help="the branch whose runs are discovered (default main)")
    parser.add_argument("--since", default="", help="keep the runs created at or after this ISO 8601 time")
    args = parser.parse_args(argv)
    call = run_gh if gh is None else gh
    runs = (
        [json.loads(call(["gh", "run", "view", str(n), "--json", RUN_FIELDS])) for n in args.runs]
        if args.runs
        else list_runs(call, args.limit, args.branch)
    )
    runs = [r for r in runs if str(r.get("createdAt", "")) >= args.since]
    found: list[Evidence] = []
    with tempfile.TemporaryDirectory() as scratch:
        for run in runs:
            try:
                evidence = fetch(call, run, Path(scratch))
            except RuntimeError as exc:  # one unreadable run is named, and the others are still read
                print(f"run {run.get('databaseId')} not read: {exc}", file=sys.stderr)
                evidence = Evidence(run, job_log=None)  # kept as a run without evidence: it breaks the streak
            if evidence is not None:
                found.append(evidence)
    print(render([read(e) for e in found], streak=not args.runs), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
