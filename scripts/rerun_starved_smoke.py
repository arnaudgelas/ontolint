"""Re-run a cross-platform smoke job that GitHub cancelled because no runner took it (issue #399).

``.github/workflows/smoke-rerun.yml`` runs this when a run of ``smoke.yml`` completes.  The run arrives in the
environment, never on a command line:

    GH_REPO       owner/name of the repository
    GH_TOKEN      a token that may re-run workflows (the workflow gives ``actions: write`` to this one job)
    RUN_ID        the smoke run that completed
    RUN_ATTEMPT   its attempt, as the event saw it

A job that never got a runner ends ``cancelled`` with no step, and GitHub annotates it with ``NOT_ACQUIRED``; the
macOS job lost about a third of its attempts that way in December 2026 (docs/ci-schedule.md).  The failed jobs of the
run are re-run only when every red job is such a job, the attempt is the run's latest and is below ``MAX_ATTEMPTS``,
and no newer smoke run of the same branch and event exists: re-running a superseded run would join the concurrency
group of the newer one and cancel it.  Anything else is left as it is, red, for a person to read.  Exit status: 0
re-ran or left alone, 1 when ``gh`` failed, 2 for a value that is not what GitHub sends (nothing is re-run).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from typing import Any

WORKFLOW = ".github/workflows/smoke.yml"
NOT_ACQUIRED = "The job was not acquired by Runner of type hosted even after multiple attempts"
MAX_ATTEMPTS = 3  # the first attempt included; set here only, and a test compares what docs/ci-schedule.md says
NOT_RED = frozenset({"success", "skipped", "neutral"})
REPOSITORY = re.compile(r"[\w.-]+/[\w.-]+")
NUMBER = re.compile(r"[1-9]\d{0,19}")
LISTED = 100  # newest smoke runs of the branch read to find a newer one; one page, the newest first

Gh = Callable[[Sequence[str]], str]


class RefusedInput(ValueError):
    """A value is not what GitHub sends for a smoke run; nothing is re-run."""


class GhError(RuntimeError):
    """``gh`` failed."""


def run_gh(argv: Sequence[str]) -> str:
    """Run ``gh`` (on the Actions runner, authenticated by ``GH_TOKEN``) and return what it printed."""
    result = subprocess.run(  # noqa: S603 -- a fixed command; the values are checked and passed as arguments
        list(argv), capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise GhError(f"{' '.join(argv[:3])} failed: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout


def _field(env: Mapping[str, str], name: str, pattern: re.Pattern[str]) -> str:
    value = env.get(name, "")
    if not pattern.fullmatch(value):
        raise RefusedInput(f"{name} is not what GitHub sends: {value!r}")
    return value


def _get(gh: Gh, path: str, *query: str) -> Any:
    fields = [arg for item in query for arg in ("-f", item)]
    return json.loads(gh(["gh", "api", "--method", "GET", path, *fields]))


def starved(job: Mapping[str, Any], annotations: Sequence[Mapping[str, Any]]) -> bool:
    """Whether a job ended because GitHub gave it no runner: cancelled, no step, and GitHub's annotation saying so."""
    return (
        job.get("conclusion") == "cancelled"
        and not job.get("steps")
        and any(a.get("message") == NOT_ACQUIRED for a in annotations)
    )


def _head(run: Mapping[str, Any]) -> tuple[Any, Any, Any]:
    return run.get("event"), run.get("head_branch"), (run.get("head_repository") or {}).get("full_name")


def _left_as_a_run(run: Mapping[str, Any], attempt: int) -> str | None:
    """Why the run itself is not re-run, or None: someone re-ran it, it did not fail, or it reached the cap."""
    if run.get("run_attempt") != attempt or run.get("status") != "completed":
        return f"attempt {attempt} is no longer the latest, or the run is not finished"
    if run.get("conclusion") != "failure":
        return f"the run ended {run.get('conclusion')!r}, not 'failure'"
    if attempt >= MAX_ATTEMPTS:
        return f"attempt {attempt} of {MAX_ATTEMPTS}; docs/ci-schedule.md says what a person does next"
    return None


def rerun(env: Mapping[str, str], gh: Gh) -> str:
    """Re-run the starved jobs of the run in ``env``; return what was done, starting with ``re-ran`` or ``left``."""
    repo = _field(env, "GH_REPO", REPOSITORY)
    run_id = _field(env, "RUN_ID", NUMBER)
    attempt = int(_field(env, "RUN_ATTEMPT", NUMBER))

    run = _get(gh, f"repos/{repo}/actions/runs/{run_id}")
    if run.get("path") != WORKFLOW:
        raise RefusedInput(f"run {run_id} is not a run of {WORKFLOW}: {run.get('path')!r}")
    if reason := _left_as_a_run(run, attempt):
        return f"left: {reason}"

    jobs = _get(gh, f"repos/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs", f"per_page={LISTED}")["jobs"]
    red = [job for job in jobs if job.get("conclusion") not in NOT_RED]
    if not red:
        return "left: no job is red"
    for job in red:
        if not starved(job, _get(gh, f"repos/{repo}/check-runs/{job['id']}/annotations")):
            return f"left: {job.get('name')} is red for another reason than a missing runner"

    newer = _get(
        gh,
        f"repos/{repo}/actions/workflows/smoke.yml/runs",
        f"branch={run.get('head_branch')}",
        f"event={run.get('event')}",
        f"per_page={LISTED}",
    )["workflow_runs"]
    if any(other["id"] > run["id"] and _head(other) == _head(run) for other in newer):
        return "left: a newer smoke run of the same branch exists; read that one"

    gh(["gh", "api", "--method", "POST", f"repos/{repo}/actions/runs/{run_id}/rerun-failed-jobs"])
    return "re-ran: " + ", ".join(str(job.get("name")) for job in red)


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None, gh: Gh | None = None) -> int:
    """Entry point; returns the exit status."""
    if argv:
        print("usage: rerun_starved_smoke.py (the run is read from the environment)", file=sys.stderr)
        return 2
    try:
        outcome = rerun(os.environ if env is None else env, run_gh if gh is None else gh)
    except RefusedInput as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2
    except GhError as error:
        print(str(error), file=sys.stderr)
        return 1
    print(outcome)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
