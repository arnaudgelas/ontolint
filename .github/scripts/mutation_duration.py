"""Say how long the step "Run mutation tests" took, and warn when it came near the job's time limit (#453).

A run that the limit cuts leaves no report and no score, so the warning comes before: above 80% of the limit, or when
the step ended otherwise than by running its command to its end, whatever the time.  It is an annotation and never
changes the job's result: this script always exits 0.

The limit is ``timeout-minutes`` of the job in the workflow file, the only place it is written, so a changed limit
moves the warning with it.  In a job with a matrix each job measures its own step against that limit.

``scripts/mutation_runs.py`` prints the same line from the job's log.  The step gives, in the environment:

    MUTATION_STARTED  when the step started, in seconds since the epoch
    STEP_OUTCOME      the step's outcome: success, failure or cancelled
    PYTEST_STATUS     the exit status the step recorded for its command, if it came to that
"""

from __future__ import annotations

import os
import re
import sys
import time
from collections.abc import Mapping
from pathlib import Path

WORKFLOW = Path(".github") / "workflows" / "validation.yml"
JOB = "mutation"
SHARE = 80  # percent of the limit
RAN = ("0", "1")  # pytest's statuses of a run that went to its end: 124 is a hang, 128 + N a signal


def job_limit(workflow: str) -> int:
    """``timeout-minutes`` of the mutation job, in minutes."""
    job = re.search(rf"^  {JOB}:\n((?:    .*\n|[ \t]*\n|  #.*\n)*)", workflow, re.MULTILINE)
    limit = re.search(r"^    timeout-minutes: (\d+)\s*(?:#.*)?$", job[1], re.MULTILINE) if job else None
    if limit is None:
        raise ValueError(f"no whole timeout-minutes in the job '{JOB}' of {WORKFLOW.as_posix()}")
    return int(limit[1])


def line(seconds: float, limit: int, outcome: str, status: str) -> str:
    """What the step prints: how long it took, as a warning when that was long or when it was cut short."""
    share = 100 * seconds / (limit * 60)
    said = (
        f'"Run mutation tests" lasted {seconds / 60:.1f} minutes, {share:.0f}% of the {limit} minute limit of the job'
    )
    ended = outcome if outcome != "success" else "" if status in RAN else f"exit status {status or 'unknown'}"
    if ended:
        said += f"; it did not run to its end ({ended})"
    if share > SHARE:
        said += f"; above {SHARE}%, the next run may be cut (docs/mutation-policy.md, Growth of the run)"
    return f"::warning::{said}" if ended or share > SHARE else said


def main(env: Mapping[str, str], now: float) -> int:
    try:
        seconds = now - float(env.get("MUTATION_STARTED", ""))
        limit = job_limit(WORKFLOW.read_text(encoding="utf-8"))
        print(line(seconds, limit, env.get("STEP_OUTCOME", ""), env.get("PYTEST_STATUS", "")))
    except (OSError, ValueError) as exc:
        print(f"::warning::the time of the mutation tests was not measured: {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main(os.environ, time.time()))
