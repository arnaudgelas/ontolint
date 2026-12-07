"""Read what each run of the mutation job came to, for the ten clean runs of #357 and the checks of #365.

The mutation job of ``.github/workflows/validation.yml`` runs pytest-gremlins under ``mutation_watchdog.py`` (#360).
Whether the supervisor works on the hosted worker tree, and whether the hang of #357 is gone, is read from the runs
themselves: the steps of the job, its log (the runner's orphan cleanup) and the ``mutation-reports`` artifact
(``mutation.log`` and ``gremlins.json``).  This script fetches them with ``gh`` and prints one row per run:

    uv run python scripts/mutation_runs.py [--limit N] [--since ISO-TIME] [RUN_ID ...]

Without ``RUN_ID`` it reads the latest ``--limit`` runs of the workflow that ran the mutation job.  ``--since`` keeps
the runs created at or after that time (the merge of the supervisor, to count only supervised runs).  It reads and
never dispatches: the dispatches are the maintainer's (docs/mutation-policy.md, "Reading the runs").

Each run gets one verdict (:data:`VERDICTS`).  Only *finished* counts towards the ten clean runs, and the count is of
consecutive finished runs from the newest, so a hang resets it.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

WORKFLOW = "validation.yml"
JOB = "Mutation testing"
ARTIFACT = "mutation-reports"
RUN_STEP = "Run mutation tests"
POLICY_STEP = "Enforce mutation policy"
UPLOAD_STEP = "Upload mutation reports"
STATUS_LINE = re.compile(r"^mutation command exit status: (\d+)$", re.MULTILINE)
PROGRESS = re.compile(r"Progress (\d+)/(\d+)")
STACK_HEADER = re.compile(r"^--- stacks of process (\S+) ---$", re.MULTILINE)
FRAME = re.compile(r'^\s*File "([^"]+)", line (\d+) in (\S+)', re.MULTILINE)
ORPHAN = re.compile(r"Terminate orphan process: pid \((\d+)\) \(([^)]*)\)")
TIMED_OUT = 124
FINISHED = "finished"
VERDICTS = (
    FINISHED,
    "hang ended by the supervisor",
    "cancelled, the supervisor ended the command",
    "hung before the supervisor",
    "cancelled",
    "no evidence",
    "failed",
)
"""*finished*: pytest-gremlins exited 0 or 1 and wrote ``gremlins.json``.  *hang ended by the supervisor*: 25 silent
minutes, stacks dumped, exit 124.  *cancelled, the supervisor ended the command*: the runner's signal reached it.
*hung before the supervisor*: the job was cut with the log ending on ``Progress N/N`` and no supervisor line (the runs
of #357).  *cancelled*: cut another way.  *no evidence*: no artifact to read.  *failed*: anything else."""
Gh = Callable[[Sequence[str]], str]


@dataclass
class Evidence:
    """What one run left: the mutation job's steps and log, and the files of its artifact."""

    run: Mapping[str, Any]
    job: Mapping[str, Any] | None = None
    job_log: str = ""
    mutation_log: str | None = None
    report: Mapping[str, Any] | None = None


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
    stacks: list[str] = field(default_factory=list)
    orphans: list[str] = field(default_factory=list)
    checks: dict[str, bool] = field(default_factory=dict)


def _steps(job: Mapping[str, Any] | None) -> dict[str, str]:
    """Each step's conclusion by name (``""`` while one has none)."""
    return {s.get("name", ""): s.get("conclusion") or "" for s in (job or {}).get("steps", [])}


def exit_status(log: str | None) -> int | None:
    """The exit status the step wrote to the end of ``mutation.log`` (since #365); ``None`` before, or when cut."""
    found = STATUS_LINE.findall(log or "")
    return int(found[-1]) if found else None


def last_progress(log: str | None) -> str:
    """The last ``Progress N/N`` of the log, ``""`` without one."""
    found = PROGRESS.findall(log or "")
    return f"{found[-1][0]}/{found[-1][1]}" if found else ""


def _ends_on_progress(log: str) -> bool:
    lines = [line for line in log.splitlines() if line.strip()]
    return bool(lines) and bool(PROGRESS.search(lines[-1]))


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


def classify(evidence: Evidence) -> str:
    """The verdict of one run (:data:`VERDICTS`)."""
    log = evidence.mutation_log
    if log is None:
        return "no evidence"
    if "the command was ended after" in log:
        return "hang ended by the supervisor"
    if re.search(r"the supervisor got \w+ and ended the command", log):
        return "cancelled, the supervisor ended the command"
    status = exit_status(log)
    run_step = _steps(evidence.job).get(RUN_STEP, "")
    if evidence.report is not None and (status in {0, 1} or (status is None and run_step == "success")):
        return FINISHED
    if (evidence.job or {}).get("conclusion") == "cancelled" or run_step == "cancelled":
        return "hung before the supervisor" if _ends_on_progress(log) else "cancelled"
    return "failed"


def checks(evidence: Evidence) -> dict[str, bool]:
    """The checks of #365 item 1 that a run can answer: the artifact was uploaded and holds ``mutation.log``; the log
    ends with the step's exit status; that status is the one the policy step judged (a finished run passes the policy
    unless its gate failed, a 124 fails it); and the runner found no orphan of the command to end."""
    steps = _steps(evidence.job)
    status = exit_status(evidence.mutation_log)
    policy = steps.get(POLICY_STEP, "")
    # 124 must fail the policy in every mode (#365, decided 2026-12-07); another status is the gate's to judge.
    judged = status is not None and policy in {"success", "failure"} and (status != TIMED_OUT or policy == "failure")
    return {
        "artifact uploaded": evidence.mutation_log is not None and steps.get(UPLOAD_STEP, "") == "success",
        "exit status in the log": status is not None,
        "policy judged that status": judged,
        "no orphan left": not ORPHAN.search(evidence.job_log),
    }


def read(evidence: Evidence) -> Reading:
    """Read one run's evidence."""
    run = evidence.run
    return Reading(
        run_id=int(run.get("databaseId", 0)),
        created_at=str(run.get("createdAt", "")),
        event=str(run.get("event", "")),
        sha=str(run.get("headSha", ""))[:7],
        verdict=classify(evidence),
        status=exit_status(evidence.mutation_log),
        progress=last_progress(evidence.mutation_log),
        stacks=stacks(evidence.mutation_log),
        orphans=[f"{pid} ({name})" for pid, name in ORPHAN.findall(evidence.job_log)],
        checks=checks(evidence),
    )


def clean_streak(readings: Sequence[Reading]) -> int:
    """Consecutive finished runs, from the newest: the count #357 asks to reach ten."""
    count = 0
    for reading in sorted(readings, key=lambda r: r.created_at, reverse=True):
        if reading.verdict != FINISHED:
            break
        count += 1
    return count


def render(readings: Sequence[Reading]) -> str:
    """The Markdown the maintainer pastes into #365 and #357."""
    lines = [
        "| Run | Created | Event | Commit | Verdict | Exit status | Last progress | Checks failed |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in sorted(readings, key=lambda r: r.created_at, reverse=True):
        failed = ", ".join(name for name, ok in r.checks.items() if not ok) or "none"
        status = "" if r.status is None else str(r.status)
        lines.append(
            f"| {r.run_id} | {r.created_at} | {r.event} | {r.sha} | {r.verdict} | {status} | {r.progress} | {failed} |"
        )
    verdicts = Counter(r.verdict for r in readings)
    lines += [
        "",
        f"Consecutive finished runs, newest first: {clean_streak(readings)} (#357 asks for 10).",
        "Verdicts: " + (", ".join(f"{v}: {verdicts[v]}" for v in VERDICTS if verdicts[v]) or "none") + ".",
    ]
    hung = [r for r in readings if r.stacks or r.orphans]
    for r in hung:
        lines += ["", f"Run {r.run_id}:"]
        lines += [f"* stack of {s}" for s in r.stacks]
        lines += [f"* orphan ended by the runner: {o}" for o in r.orphans]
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


RUN_FIELDS = "databaseId,event,status,conclusion,createdAt,headSha,url"


def list_runs(gh: Gh, limit: int) -> list[dict[str, Any]]:
    """The latest ``limit`` completed runs of the workflow, newest first."""
    argv = ["gh", "run", "list", "--workflow", WORKFLOW, "--limit", str(limit), "--json", RUN_FIELDS]
    return [r for r in json.loads(gh(argv)) if r.get("status") == "completed"]


def fetch(gh: Gh, run: Mapping[str, Any], scratch: Path) -> Evidence | None:
    """The evidence of ``run``, ``None`` when it did not run the mutation job (a pull request skips it)."""
    run_id = str(run["databaseId"])
    jobs = json.loads(gh(["gh", "run", "view", run_id, "--json", "jobs"])).get("jobs", [])
    job = next((j for j in jobs if j.get("name") == JOB), None)
    if job is None or job.get("conclusion") == "skipped":
        return None
    evidence = Evidence(run, job)
    try:
        evidence.job_log = gh(["gh", "run", "view", "--job", str(job["databaseId"]), "--log"])
    except RuntimeError:
        evidence.job_log = ""
    target = scratch / run_id
    try:
        gh(["gh", "run", "download", run_id, "--name", ARTIFACT, "--dir", str(target)])
    except RuntimeError:
        return evidence
    log = target / "mutation.log"
    evidence.mutation_log = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else None
    report = target / "coverage" / "gremlins" / "gremlins.json"
    if not report.is_file():
        report = next(target.rglob("gremlins.json"), report)
    evidence.report = json.loads(report.read_text(encoding="utf-8")) if report.is_file() else None
    return evidence


def main(argv: Sequence[str] | None = None, gh: Gh | None = None) -> int:
    """Entry point; prints the table and returns 0."""
    parser = argparse.ArgumentParser(description="Read what each run of the mutation job came to (#357, #365).")
    parser.add_argument("runs", nargs="*", type=int, help="run ids; default: the latest --limit runs")
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--since", default="", help="keep the runs created at or after this ISO 8601 time")
    args = parser.parse_args(argv)
    call = run_gh if gh is None else gh
    runs = (
        [json.loads(call(["gh", "run", "view", str(n), "--json", RUN_FIELDS])) for n in args.runs]
        if args.runs
        else list_runs(call, args.limit)
    )
    runs = [r for r in runs if str(r.get("createdAt", "")) >= args.since]
    found: list[Evidence] = []
    with tempfile.TemporaryDirectory() as scratch:
        for run in runs:
            try:
                evidence = fetch(call, run, Path(scratch))
            except RuntimeError as exc:  # one unreadable run is named, and the others are still read
                print(f"run {run.get('databaseId')} not read: {exc}", file=sys.stderr)
                continue
            if evidence is not None:
                found.append(evidence)
    print(render([read(e) for e in found]), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
