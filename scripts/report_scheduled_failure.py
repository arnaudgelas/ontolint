"""Open, or comment on, the tracking issue of a scheduled workflow run that ended red (issue #306).

``.github/workflows/scheduled-failure.yml`` runs this when a scheduled workflow completes.  The run's details arrive
in the environment, never on a command line:

    GH_REPO          owner/name of the repository
    GH_TOKEN         a token that may write issues (the workflow gives it to this one job)
    RUN_WORKFLOW     the workflow's name
    RUN_CONCLUSION   failure, cancelled or timed_out report; anything else is ignored
    RUN_EVENT        schedule reports; a run someone started by hand or a push is ignored
    RUN_URL          the run's page, which must be this repository's /actions/runs/RUN_ID
    RUN_ID, RUN_SHA  the run number and the commit it ran

There is one open issue per workflow, titled ``Scheduled run failing: <workflow>``.  A red run with no such open
issue opens one; a red run with one comments on it.  Nobody closes it for the maintainer: once it is closed the next
red run opens a new one.  Exit status: 0 reported or ignored, 1 when ``gh`` failed, 2 for a value that is not what
GitHub sends (nothing is written).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence

TITLE_PREFIX = "Scheduled run failing: "
RED = frozenset({"failure", "cancelled", "timed_out"})
REPOSITORY = re.compile(r"[\w.-]+/[\w.-]+")
WORKFLOW_NAME = re.compile(r"[\w][\w .-]{0,79}")
COMMIT = re.compile(r"[0-9a-f]{40}")
LISTED = 1000  # open issues read to find the tracking issue; far above the handful a repository keeps open

Gh = Callable[..., str]


class RefusedInput(ValueError):
    """A value is not what GitHub sends for a workflow run; nothing is written."""


class GhError(RuntimeError):
    """``gh`` failed."""


def run_gh(argv: Sequence[str], *, input_text: str | None = None) -> str:
    """Run ``gh`` (on the Actions runner, authenticated by ``GH_TOKEN``) and return what it printed."""
    result = subprocess.run(  # noqa: S603 -- a fixed command; the values are checked and passed as arguments
        list(argv), input=input_text, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise GhError(f"{' '.join(argv[:3])} failed: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout


def _field(env: Mapping[str, str], name: str, pattern: re.Pattern[str]) -> str:
    value = env.get(name, "")
    if not pattern.fullmatch(value):
        raise RefusedInput(f"{name} is not what GitHub sends: {value!r}")
    return value


def _body(workflow: str, conclusion: str, url: str, sha: str, *, first: bool) -> str:
    lines = [f"The scheduled run of **{workflow}** ended `{conclusion}`: {url}", "", f"Commit `{sha}`.", ""]
    lines.append(
        "What the workflow checks and how to triage a red run: the row of this workflow in `docs/ci-schedule.md`."
    )
    if first:
        lines += [
            "",
            "This issue is opened by `.github/workflows/scheduled-failure.yml` (#306).  Another red scheduled run of "
            "the same workflow comments here.  Close it when the cause is fixed; a red run after that opens a new one.",
        ]
    return "\n".join(lines) + "\n"


def report(env: Mapping[str, str], gh: Gh) -> str:
    """Open or comment on the tracking issue of the run in ``env``; return ``opened``, ``commented`` or ``ignored``."""
    conclusion = env.get("RUN_CONCLUSION", "")
    if env.get("RUN_EVENT", "") != "schedule" or conclusion not in RED:
        return "ignored"
    _field(env, "GH_REPO", REPOSITORY)
    workflow = _field(env, "RUN_WORKFLOW", WORKFLOW_NAME)
    run_id = _field(env, "RUN_ID", re.compile(r"\d{1,20}"))
    sha = _field(env, "RUN_SHA", COMMIT)
    url = env.get("RUN_URL", "")
    if url != f"https://github.com/{env['GH_REPO']}/actions/runs/{run_id}":
        raise RefusedInput(f"RUN_URL is not the page of run {run_id} of {env['GH_REPO']}: {url!r}")

    title = TITLE_PREFIX + workflow
    listing = gh(["gh", "issue", "list", "--state", "open", "--limit", str(LISTED), "--json", "number,title"])
    existing = [issue["number"] for issue in json.loads(listing) if issue["title"] == title]
    if existing:
        gh(
            ["gh", "issue", "comment", str(existing[0]), "--body-file", "-"],
            input_text=_body(workflow, conclusion, url, sha, first=False),
        )
        return "commented"
    gh(
        ["gh", "issue", "create", "--title", title, "--body-file", "-"],
        input_text=_body(workflow, conclusion, url, sha, first=True),
    )
    return "opened"


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None, gh: Gh | None = None) -> int:
    """Entry point; returns the exit status."""
    if argv:
        print("usage: report_scheduled_failure.py (the run is read from the environment)", file=sys.stderr)
        return 2
    try:
        outcome = report(os.environ if env is None else env, run_gh if gh is None else gh)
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
