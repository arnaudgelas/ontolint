"""What the privileged re-run workflow may do, and that a wider one fails here (#522).

``.github/workflows/smoke-rerun.yml`` holds ``actions: write`` and reacts to runs that anyone who opens a pull request
can start.  ``audit`` reads the parsed workflow against the whole of what is allowed, so a key, a step or an input
nobody thought of is a finding too.  Each case below is the real workflow with one edit that would cross the boundary.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
RERUN = WORKFLOWS / "smoke-rerun.yml"
SCRIPT = ROOT / "scripts" / "rerun_starved_smoke.py"
TEXT = RERUN.read_text(encoding="utf-8")
ON = True  # YAML 1.1 reads the key `on` as True


def audit(text: str) -> set[str]:
    """The parts of the workflow that are not exactly what is allowed."""
    workflow: dict[Any, Any] = yaml.safe_load(text)
    job: dict[str, Any] = workflow["jobs"].get("rerun", {})
    steps: list[dict[str, Any]] = job.get("steps", [])
    checkout, command = [*steps, {}, {}][:2]
    parts: dict[str, tuple[object, object]] = {
        "workflow keys": (set(workflow), {"name", ON, "permissions", "concurrency", "jobs"}),
        "trigger": (
            workflow.get(ON),
            {"workflow_run": {"workflows": ["Cross-platform smoke"], "types": ["completed"]}},
        ),
        "workflow permissions": (workflow.get("permissions"), {}),
        "jobs": (list(workflow["jobs"]), ["rerun"]),
        "job keys": (set(job), {"name", "if", "runs-on", "timeout-minutes", "permissions", "steps"}),
        "job condition": (job.get("if"), "github.event.workflow_run.conclusion == 'failure'"),
        "runner": (job.get("runs-on"), "ubuntu-latest"),
        "time limit": (job.get("timeout-minutes", 360) <= 5, True),  # noqa: PLR2004
        # the annotations of a job need `checks`, the checkout needs `contents`
        "job permissions": (job.get("permissions"), {"actions": "write", "checks": "read", "contents": "read"}),
        "steps": (len(steps), 2),
        "checkout keys": (set(checkout), {"name", "uses", "with"}),
        "checkout action": (bool(re.fullmatch(r"actions/checkout@[0-9a-f]{40}", checkout.get("uses", ""))), True),
        # no `ref` and no `repository`: the default branch of this repository
        "checkout inputs": (checkout.get("with"), {"persist-credentials": False}),
        "command keys": (set(command), {"name", "run", "env"}),
        "command": (command.get("run"), "python3 scripts/rerun_starved_smoke.py"),
        "command environment": (
            command.get("env"),
            {
                "GH_REPO": "${{ github.repository }}",
                "GH_TOKEN": "${{ secrets.GITHUB_TOKEN }}",
                "RUN_ID": "${{ github.event.workflow_run.id }}",
                "RUN_ATTEMPT": "${{ github.event.workflow_run.run_attempt }}",
            },
        ),
    }
    return {part for part, (found, allowed) in parts.items() if found != allowed}


def test_the_workflow_does_only_what_is_allowed() -> None:
    assert audit(TEXT) == set()


INPUTS = "          persist-credentials: false\n"
COMMAND = "        run: python3 scripts/rerun_starved_smoke.py\n"
BEARER = "          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}\n"
TYPES = "    types: [completed]\n"
GRANT = "      actions: write\n"
TOP = "permissions: {}\n"
LIMIT = "    timeout-minutes: 5\n"
LAST = "          RUN_ATTEMPT: ${{ github.event.workflow_run.run_attempt }}\n"
HEAD = "github.event.workflow_run.head_"


@pytest.mark.parametrize(
    ("old", "new", "finding"),
    [
        # code of the run that triggered this one
        pytest.param(INPUTS, INPUTS + "          ref: ${{ " + HEAD + "sha }}\n", "checkout inputs", id="ref"),
        pytest.param(INPUTS, INPUTS + "          ref: main\n", "checkout inputs", id="any ref"),
        pytest.param(
            INPUTS,
            INPUTS + "          repository: ${{ " + HEAD + "repository.full_name }}\n",
            "checkout inputs",
            id="repository",
        ),
        pytest.param(INPUTS, "          persist-credentials: true\n", "checkout inputs", id="token left on disk"),
        pytest.param(INPUTS, INPUTS + "        env:\n          GIT_DIR: pr\n", "checkout keys", id="checkout variable"),
        pytest.param("actions/checkout@", "someone/checkout@", "checkout action", id="another checkout action"),
        pytest.param(
            LAST,
            LAST + "      - uses: actions/download-artifact@v4\n        with:\n"
            "          run-id: ${{ github.event.workflow_run.id }}\n",
            "steps",
            id="artifact of the run",
        ),
        pytest.param(LAST, LAST + "      - run: gh pr checkout 1\n", "steps", id="one more command"),
        pytest.param(COMMAND, "        run: gh run download && python3 scripts/x.py\n", "command", id="command"),
        pytest.param(COMMAND, COMMAND + "        shell: bash -c {0}\n", "command keys", id="shell"),
        pytest.param(COMMAND, COMMAND + "        working-directory: pr\n", "command keys", id="directory"),
        # event data in a command or a variable
        pytest.param(
            COMMAND,
            "        run: python3 scripts/rerun_starved_smoke.py ${{ " + HEAD + "branch }}\n",
            "command",
            id="event data in the command",
        ),
        pytest.param(
            BEARER, BEARER + "          BRANCH: ${{ " + HEAD + "branch }}\n", "command environment", id="head branch"
        ),
        pytest.param(LIMIT, LIMIT + "    env:\n      PYTHONPATH: pr\n", "job keys", id="job environment"),
        pytest.param(TOP, TOP + "env:\n  X: ${{ " + HEAD + "branch }}\n", "workflow keys", id="workflow environment"),
        pytest.param(TOP, TOP + "defaults:\n  run:\n    shell: sh\n", "workflow keys", id="default shell"),
        # permissions and secrets
        pytest.param(TOP, "permissions: write-all\n", "workflow permissions", id="everything at the top"),
        pytest.param(TOP, "", "workflow keys, workflow permissions", id="the repository's default at the top"),
        pytest.param(TOP, "permissions:\n  contents: read\n", "workflow permissions", id="a read at the top"),
        pytest.param(GRANT, GRANT + "      pull-requests: write\n", "job permissions", id="one more write"),
        pytest.param("contents: read", "contents: write", "job permissions", id="a read made a write"),
        pytest.param(GRANT, GRANT + "      id-token: write\n", "job permissions", id="an identity token"),
        pytest.param(BEARER, BEARER + "          X: ${{ secrets.PYPI }}\n", "command environment", id="a secret"),
        pytest.param("secrets.GITHUB_TOKEN", "secrets.PAT", "command environment", id="a stronger token"),
        pytest.param(LIMIT, LIMIT + "    environment: pypi\n", "job keys", id="a deployment environment"),
        # what starts it, and what it may re-run
        pytest.param(TYPES, TYPES + "  pull_request_target:\n", "trigger", id="pull_request_target"),
        pytest.param(TYPES, TYPES + "  workflow_dispatch:\n", "trigger", id="a dispatch"),
        pytest.param("[completed]", "[completed, requested]", "trigger", id="another event type"),
        pytest.param("[Cross-platform smoke]", "[Cross-platform smoke, CI]", "trigger", id="another workflow"),
        pytest.param("== 'failure'", "!= 'success'", "job condition", id="runs that did not fail"),
        pytest.param("runs-on: ubuntu-latest", "runs-on: self-hosted", "runner", id="a runner that keeps state"),
        pytest.param(LIMIT, "    timeout-minutes: 50\n", "time limit", id="a longer job"),
        pytest.param(
            "jobs:\n", "jobs:\n  more:\n    runs-on: ubuntu-latest\n    steps: [{run: id}]\n", "jobs", id="another job"
        ),
    ],
)
def test_an_edit_that_crosses_the_boundary_is_found(old: str, new: str, finding: str) -> None:
    assert TEXT.count(old) == 1, f"{old!r} must name one place"

    assert audit(TEXT.replace(old, new)) == set(finding.split(", "))


def may_write_actions(workflow: dict[Any, Any]) -> list[str]:
    """The jobs that may re-run or cancel runs.  Without any ``permissions`` a job has the repository's default, a
    setting no file shows, so it counts."""
    top = workflow.get("permissions")
    grants = {name: job.get("permissions", top) for name, job in workflow["jobs"].items()}
    return [
        name
        for name, grant in grants.items()
        if grant is None or grant == "write-all" or (isinstance(grant, dict) and grant.get("actions") == "write")
    ]


def test_no_other_workflow_may_re_run_or_cancel_runs() -> None:
    files = sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")])
    found = {path.name: may_write_actions(yaml.safe_load(path.read_text(encoding="utf-8"))) for path in files}

    assert {name: jobs for name, jobs in found.items() if jobs} == {RERUN.name: ["rerun"]}


@pytest.mark.parametrize(
    ("text", "jobs"),
    [
        ("{permissions: {contents: read}, jobs: {a: {}}}", []),
        ("{permissions: write-all, jobs: {a: {}, b: {permissions: {}}}}", ["a"]),
        ("{permissions: {}, jobs: {a: {permissions: {'actions': 'write'}}}}", ["a"]),
        ("{permissions: {}, jobs: {a: {permissions: write-all}}}", ["a"]),
        ("{permissions: {actions: write}, jobs: {a: {}}}", ["a"]),
        ("{jobs: {a: {}}}", ["a"]),
    ],
)
def test_a_write_grant_is_found_however_it_is_written(text: str, jobs: list[str]) -> None:
    assert may_write_actions(yaml.safe_load(text)) == jobs


def script_audit(source: str) -> set[str]:
    """What the script could do besides asking ``gh``: start another program, run text as code, or write twice."""
    nodes = list(ast.walk(ast.parse(source)))
    imported = {alias.name for node in nodes if isinstance(node, ast.Import) for alias in node.names}
    imported |= {str(node.module) for node in nodes if isinstance(node, ast.ImportFrom)}
    uses = [(n.value.id, n.attr) for n in nodes if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)]
    names = {node.id for node in nodes if isinstance(node, ast.Name)}
    writes = [n.value for n in nodes if isinstance(n, ast.Constant) and n.value in ("POST", "PUT", "PATCH", "DELETE")]
    allowed = {"__future__", "collections.abc", "datetime", "json", "os", "re", "subprocess", "sys", "typing"}
    parts = {
        "imports": imported <= allowed,
        "programs": [attr for name, attr in uses if name == "subprocess"] == ["run"],
        "os": {attr for name, attr in uses if name == "os"} == {"environ"},
        "code from text": not names & {"eval", "exec", "compile", "__import__"},
        "writes": writes == ["POST"] and source.count("/rerun-failed-jobs") == 1,
    }
    return {part for part, holds in parts.items() if not holds}


def test_the_script_starts_gh_only_and_makes_one_kind_of_write() -> None:
    source = SCRIPT.read_text(encoding="utf-8")

    assert script_audit(source) == set()
    for edit, finding in {
        "import urllib.request": "imports",
        "subprocess.Popen(['sh'])": "programs",
        "os.system('sh')": "os",
        "exec('')": "code from text",
        "run_gh(['gh', 'api', '--method', 'DELETE', 'x'])": "writes",
    }.items():
        assert script_audit(f"{source}\n{edit}\n") == {finding}


def test_the_maintainer_owns_the_workflow_the_script_their_tests_and_the_list_itself() -> None:
    """A later line of CODEOWNERS wins over an earlier one, so the whole list is compared."""
    lines = (ROOT / ".github" / "CODEOWNERS").read_text(encoding="utf-8").splitlines()
    owners = [line.split() for line in lines if line.strip() and not line.startswith("#")]

    assert owners == [
        ["/.github/CODEOWNERS", "@arnaudgelas"],
        ["/.github/workflows/smoke-rerun.yml", "@arnaudgelas"],
        ["/scripts/rerun_starved_smoke.py", "@arnaudgelas"],
        ["/tests/test_smoke_rerun.py", "@arnaudgelas"],
        ["/tests/test_smoke_rerun_audit.py", "@arnaudgelas"],
    ]
    assert [path for path, _owner in owners if not (ROOT / path.removeprefix("/")).is_file()] == []
