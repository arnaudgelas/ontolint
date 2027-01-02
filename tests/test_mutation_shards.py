"""The full mutation run is split into shards, and the policy is applied to the union of their reports (#356).

Nothing hosted runs here.  The scripts are run as the workflow runs them, on what a shard leaves, and the shell of the
steps is run with a stand-in for ``uv``.
"""

# ruff: noqa: PLR2004

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).parent.parent
SCRIPTS = REPO / ".github" / "scripts"
JOBS: dict[str, Any] = yaml.safe_load((REPO / ".github" / "workflows" / "validation.yml").read_text(encoding="utf-8"))[
    "jobs"
]
FILES = {"one": ["src/ontolint/a.py", "src/ontolint/pkg/__init__.py"], "two-b": ["src/ontolint/pkg/m.py"]}
ON_RUNNER = "/home/runner/work/ontolint/ontolint/"
RUN = {"GITHUB_RUN_ID": "47", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_SHA": "c0ffee", "SHARDS_RESULT": "success"}
posix = pytest.mark.skipif(sys.platform == "win32", reason="the steps run in bash on a Linux runner")


def _partition(root: Path, shards: dict[str, list[str]]) -> None:
    lines = [f"{json.dumps(name)} = {json.dumps(files)}" for name, files in shards.items()]
    (root / ".github").mkdir(exist_ok=True)
    (root / ".github" / "mutation-shards.toml").write_text("\n".join(["[shards]", *lines]) + "\n", encoding="utf-8")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository of three modules in the mutation scope, in two shards; b.py is outside the scope."""
    (tmp_path / "pyproject.toml").write_text(
        '[tool.pytest-gremlins]\npaths = ["src/ontolint/a.py", "src/ontolint/pkg"]\n', encoding="utf-8"
    )
    (tmp_path / "src" / "ontolint" / "pkg").mkdir(parents=True)
    for name in ("a.py", "b.py", "pkg/__init__.py", "pkg/m.py"):
        (tmp_path / "src" / "ontolint" / name).write_text("x = 1\n", encoding="utf-8")
    _partition(tmp_path, FILES)
    return tmp_path


def _run(repo: Path, *args: str, **env: str) -> tuple[int, str, str]:
    """The script's exit status, its output and what it wrote to ``$GITHUB_OUTPUT``."""
    output = repo / "github_output"
    output.write_text("", encoding="utf-8")
    result = subprocess.run(  # noqa: S603 -- the checked-in script
        [sys.executable, str(SCRIPTS / "mutation_shards.py"), *args],
        cwd=repo,
        env={**os.environ, **RUN, "MUTATION_PATHS": "", "GITHUB_OUTPUT": str(output), **env},
        capture_output=True,
        text=True,
        check=False,
    )
    assert "Traceback" not in result.stderr, result.stderr
    return result.returncode, result.stdout, output.read_text(encoding="utf-8")


def _mutant(file: str, status: str = "zapped", operator: str = "comparison") -> dict[str, Any]:
    where = {"gremlin_id": f"{file}_g1", "file_path": ON_RUNNER + file, "line_number": 1}
    return {**where, "status": status, "operator": operator, "description": "< to <=", "selected_tests": ["t"]}


def _report(results: list[dict[str, Any]]) -> dict[str, Any]:
    files = {result["file_path"]: {"total": 1} for result in results}
    return {"summary": {"total": len(results)}, "files": files, "results": results}


def _trailer(shard: str, status: int = 0, **other: object) -> str:
    """The end of a shard's mutation.log; ``other`` is another ``run``, ``attempt``, ``sha`` or count (``of``)."""
    its = {"run": 47, "attempt": 1, "sha": "c0ffee", "of": 2} | other
    return (
        "Progress 1/1\n\nmutation run: {run} attempt {attempt} commit {sha}\n".format(**its)
        + f"mutation scope: shard {shard} of {its['of']}\nmutation command exit status: {status}\n"
    )


def _leave(where: Path, log: str | None, report: object) -> None:
    """What a shard's job uploads: ``report`` is written as it is when it is text, and not at all when it is None."""
    (where / "coverage" / "gremlins").mkdir(parents=True, exist_ok=True)
    if log is not None:
        (where / "mutation.log").write_text(log, encoding="utf-8")
    if report is not None:
        text = report if isinstance(report, str) else json.dumps(report)
        (where / "coverage" / "gremlins" / "gremlins.json").write_text(text, encoding="utf-8")


def _artifacts(repo: Path) -> Path:
    """Both shards' artifacts, as download-artifact puts them: a directory of its own for each."""
    shards = repo / "shards"
    _leave(shards / "mutation-reports-one-attempt-1", _trailer("one"), _report([_mutant(FILES["one"][0])]))
    two = _report([_mutant(FILES["two-b"][0], "survived", "boolean")])
    _leave(shards / "mutation-reports-two-b-attempt-1", _trailer("two-b", status=1), two)
    return shards


def _merge(repo: Path, **env: str) -> tuple[int, str, str]:
    return _run(repo, "merge", "shards", "union/gremlins.json", **env)


def test_the_shards_of_this_repository_hold_each_file_of_the_mutation_scope_once() -> None:
    """A new module fails here until it is put in a shard (.github/mutation-shards.toml).  The scope is read here on
    its own, not by the script that the workflow trusts."""
    paths = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["pytest-gremlins"]["paths"]
    scope = [f for p in paths for f in ((REPO / p).rglob("*.py") if (REPO / p).is_dir() else [REPO / p])]
    shards = tomllib.loads((REPO / ".github" / "mutation-shards.toml").read_text(encoding="utf-8"))["shards"]
    assert sorted(f for files in shards.values() for f in files) == sorted(
        f.relative_to(REPO).as_posix() for f in scope
    )


def test_the_plan_of_this_repository_is_one_job_for_each_shard(tmp_path: Path) -> None:
    for name in ("src", "pyproject.toml", ".github"):
        source = REPO / name
        (shutil.copytree if source.is_dir() else shutil.copy)(source, tmp_path / name)
    status, out, output = _run(tmp_path, "plan")
    assert status == 0, out
    sharded, matrix = output.splitlines()
    assert sharded == "sharded=true"
    jobs = json.loads(matrix.removeprefix("matrix="))["include"]
    assert len(jobs) > 1
    assert all(set(job) == {"shard", "paths"} and job["shard"] and job["paths"] for job in jobs)


def test_the_plan_passes_each_shard_its_files_and_a_narrowed_run_is_one_job_without_a_shard(repo: Path) -> None:
    status, _, output = _run(repo, "plan")
    jobs = [{"shard": "one", "paths": ",".join(FILES["one"])}, {"shard": "two-b", "paths": FILES["two-b"][0]}]
    assert (status, output) == (0, f"sharded=true\nmatrix={json.dumps({'include': jobs})}\n")
    status, _, output = _run(repo, "plan", MUTATION_PATHS="src/ontolint/a.py")
    assert (status, output) == (0, 'sharded=false\nmatrix={"include": [{"shard": "", "paths": ""}]}\n')


@pytest.mark.parametrize(
    ("shards", "said"),
    [
        ({"one": FILES["one"]}, "src/ontolint/pkg/m.py is in the mutation scope and in no shard"),
        ({**FILES, "three": ["src/ontolint/a.py"]}, "src/ontolint/a.py stands in the partition 2 times"),
        ({**FILES, "three": ["src/ontolint/b.py"]}, "src/ontolint/b.py is in a shard and is no file of the mutation"),
        ({**FILES, "three": ["src/ontolint/gone.py"]}, "src/ontolint/gone.py is in a shard and is no file"),
        ({"one": FILES["one"], "two": ["src/ontolint/pkg"]}, "src/ontolint/pkg is in a shard and is no file"),
        ({**FILES, "three": []}, "shard 'three' is empty"),
        ({"one": FILES["one"], "two b": FILES["two-b"]}, "shard 'two b' is not named with"),
    ],
)
@pytest.mark.parametrize("command", [("plan",), ("check", "one", "."), ("merge", "shards", "union/gremlins.json")])
def test_a_partition_that_does_not_cover_the_scope_once_is_refused(
    repo: Path, shards: dict[str, list[str]], said: str, command: tuple[str, ...]
) -> None:
    _partition(repo, shards)
    status, out, output = _run(repo, *command)
    assert status == 1 and output == ""
    assert f"::error::mutation shards: {said}" in out


def test_an_unknown_command_or_shard_is_refused(repo: Path) -> None:
    for args in ((), ("check", "three", "."), ("merge", "shards"), ("plan", "x")):
        assert _run(repo, *args)[0] == 1


def test_the_union_holds_the_mutants_of_every_shard_and_their_counts(repo: Path) -> None:
    _artifacts(repo)
    status, out, output = _merge(repo)
    assert status == 0, out
    assert output == "nonzero=two-b\n"
    assert "shard two-b: 1 mutants, exit status 1, attempt 1" in out
    union = json.loads((repo / "union" / "gremlins.json").read_text(encoding="utf-8"))
    assert [r["file_path"] for r in union["results"]] == [
        ON_RUNNER + "src/ontolint/a.py",
        ON_RUNNER + FILES["two-b"][0],
    ]
    assert set(union["files"]) == {r["file_path"] for r in union["results"]}
    counts = {"total": 2, "zapped": 1, "survived": 1, "timeout": 0, "error": 0, "pardoned": 0, "percentage": 50.0}
    assert union["summary"] == counts
    assert "skipped_files" not in union
    assert not [r for r in union["results"] if "selected_tests" in r], "the shard's own report keeps them"


def test_the_union_s_score_counts_a_timeout_as_a_kill_and_leaves_the_pardoned_out(repo: Path) -> None:
    results = [_mutant(FILES["one"][0], status) for status in ("zapped", "timeout", "error", "pardoned")]
    shards = _artifacts(repo)
    report = _report(results) | {"skipped_files": {"src/ontolint/a.py": "unreadable"}}
    _leave(shards / "mutation-reports-one-attempt-1", None, report)
    assert _merge(repo)[0] == 0
    union = json.loads((repo / "union" / "gremlins.json").read_text(encoding="utf-8"))
    assert union["summary"]["percentage"] == 50.0  # 2 of 4: one survives in the other shard, one is pardoned
    assert union["skipped_files"] == {"src/ontolint/a.py": "unreadable"}


GOOD = _report([_mutant("src/ontolint/a.py")])
REFUSED = [
    (None, GOOD, "no mutation.log that says how its command ended"),
    ("Progress 1/1\n", GOOD, "no mutation.log that says how its command ended"),
    (_trailer("one"), None, "its report is missing"),
    (_trailer("one"), "", "its report cannot be read"),
    (_trailer("one"), "{", "its report cannot be read"),
    (_trailer("one"), {}, "its report cannot be read"),
    (_trailer("one"), [], "its report cannot be read"),
    (_trailer("one"), {"summary": {"total": 1}, "results": ["zapped"]}, "its report cannot be read"),
    (_trailer("one"), _report([]), "its report holds no mutant"),
    (_trailer("one"), GOOD | {"summary": {"total": 2}}, "its report is incomplete: 1 results, 2 in its summary"),
    (_trailer("one"), _report([_mutant("src/ontolint/a.py", "unknown")]), "its report is incomplete"),
    (_trailer("one"), _report([_mutant(FILES["two-b"][0])]), "its report holds mutants of files it does not have"),
    (_trailer("one"), _report([_mutant("mysrc/ontolint/a.py")]), "its report holds mutants of files it does not have"),
    (_trailer("one", run="46"), GOOD, "its log is of run 46 attempt 1 commit c0ffee, not of 47 1 c0ffee"),
    (_trailer("one", attempt=2), GOOD, "its log is of run 47 attempt 2"),
    (_trailer("one", sha="decaf"), GOOD, "its log is of run 47 attempt 1 commit decaf"),
    (_trailer("two-b"), GOOD, "its log is of the scope 'shard two-b of 2'"),
    (_trailer("one", of=3), GOOD, "its log is of the scope 'shard one of 3'"),
    (_trailer("one", status=124), GOOD, "its command did not run to its end (exit status 124)"),
    (_trailer("one", status=130), None, "its command did not run to its end (exit status 130)"),
    (_trailer("one", status=2), GOOD, "its command did not run to its end (exit status 2)"),
]


@pytest.mark.parametrize(("log", "report", "said"), REFUSED)
def test_a_shard_without_a_whole_report_of_this_run_is_red_itself_and_is_not_merged(
    repo: Path, log: str | None, report: object, said: str
) -> None:
    """Red in its own job, so that "Re-run failed jobs" runs it again, and refused once more by the last job."""
    _leave(repo, log, report)
    status, out, _ = _run(repo, "check", "one", ".")
    assert status == 1 and f"::error::mutation shards: shard one: {said}" in out

    shards = _artifacts(repo)
    shutil.rmtree(shards / "mutation-reports-one-attempt-1")
    _leave(shards / "mutation-reports-one-attempt-1", log, report)
    status, out, output = _merge(repo)
    assert status == 1 and f"::error::mutation shards: shard one: {said}" in out
    assert output == "" and not (repo / "union").exists(), "no union with a hole"


def test_a_shard_with_a_whole_report_passes_its_own_check_whatever_its_score(repo: Path) -> None:
    earlier = _trailer("one", status=124)  # a test of the supervisor can print such lines: the last ones count
    for status in (0, 1):
        _leave(repo, earlier + _trailer("one", status=status), _report([_mutant("src/ontolint/a.py", "survived")]))
        assert _run(repo, "check", "one", ".") == (0, "", "")


def test_a_missing_artifact_an_unknown_one_and_an_empty_download_are_refused(repo: Path) -> None:
    status, out, _ = _merge(repo)
    assert status == 1 and "shard one: no artifact" in out and "shard two-b: no artifact" in out
    shards = _artifacts(repo)
    (shards / "mutation-reports-two-b-attempt-1").rename(shards / "mutation-reports-two-c-attempt-1")
    status, out, _ = _merge(repo)
    assert status == 1 and "shard two-b: no artifact" in out
    assert "mutation-reports-two-c-attempt-1 is not the artifact of a shard" in out


def test_after_a_re_run_of_one_shard_the_others_are_read_from_their_earlier_attempt(repo: Path) -> None:
    """ "Re-run failed jobs" on attempt 1: shard one runs again, as attempt 2; two-b keeps its artifact of attempt 1."""
    shards = _artifacts(repo)
    _leave(shards / "mutation-reports-one-attempt-1", _trailer("one", status=124), "")
    again = _report([_mutant("src/ontolint/a.py", "timeout")])
    _leave(shards / "mutation-reports-one-attempt-2", _trailer("one", attempt=2), again)
    status, out, _ = _merge(repo, GITHUB_RUN_ATTEMPT="2")
    assert status == 0, out
    union = json.loads((repo / "union" / "gremlins.json").read_text(encoding="utf-8"))
    assert [r["status"] for r in union["results"]] == ["timeout", "survived"]
    tenth = shards / "mutation-reports-one-attempt-10"  # the latest is the highest number, not the last in the alphabet
    _leave(tenth, _trailer("one", attempt=10), _report([_mutant("src/ontolint/a.py", "error")]))
    assert "attempt 10" in _merge(repo, GITHUB_RUN_ATTEMPT="10")[1]


@pytest.mark.parametrize("result", ["failure", "cancelled", "skipped", ""])
def test_the_union_is_refused_unless_every_shard_job_succeeded(repo: Path, result: str) -> None:
    """A shard run again that left nothing would otherwise be read from its earlier attempt."""
    _artifacts(repo)
    status, out, _ = _merge(repo, SHARDS_RESULT=result)
    assert status == 1 and f"the shard jobs ended '{result}', not 'success'" in out
    assert not (repo / "union").exists()


def _gate(tmp_path: Path, pardoned: int, *args: str) -> subprocess.CompletedProcess[str]:
    results = [_mutant("a.py", "pardoned")] * pardoned + [_mutant("a.py")] * (100 - pardoned)
    report = tmp_path / "gremlins.json"
    report.write_text(json.dumps(_report(results)), encoding="utf-8")
    command = [sys.executable, "-I", str(SCRIPTS / "mutation_gate.py"), str(report), *args]
    return subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603


def test_the_gate_limits_the_share_of_pardons_of_the_union_as_the_plugin_does_for_one_run(tmp_path: Path) -> None:
    limit = ("--max-pardons-pct", "5")
    assert _gate(tmp_path, 5, *limit, "--mode", "blocking").returncode == 0  # the plugin refuses more than the limit
    over = _gate(tmp_path, 6, *limit, "--mode", "blocking")
    assert over.returncode == 1 and "::error::mutation policy: pardoned mutants 6.0% > 5.0%" in over.stdout
    advisory = _gate(tmp_path, 6, *limit)
    assert advisory.returncode == 0 and "::warning::mutation policy: pardoned mutants" in advisory.stdout
    assert "pardoned" not in _gate(tmp_path, 6, "--mode", "blocking").stdout, (
        "a run of one job is limited by the plugin"
    )


def _step(job: str, name: str) -> dict[str, Any]:
    return next(step for step in JOBS[job]["steps"] if step["name"] == name)


def test_the_two_places_that_limit_the_pardons_have_one_limit() -> None:
    plugin = re.findall(r"--gremlin-max-pardons-pct=(\S+?)\)", _step("mutation", "Run mutation tests")["run"])
    gate = re.findall(r"--max-pardons-pct (\S+)", _step("mutation-policy", "Enforce mutation policy")["run"])
    assert plugin == gate == ["5"]


STEPS = (("Run", "tests"), ("Enforce", "policy"), ("Upload", "reports"))


def test_the_jobs_are_planned_run_side_by_side_and_judged_together() -> None:
    plan, shard, last = JOBS["mutation-plan"], JOBS["mutation"], JOBS["mutation-policy"]
    assert plan["outputs"] == {key: f"${{{{ steps.plan.outputs.{key} }}}}" for key in ("sharded", "matrix")}
    assert _step("mutation-plan", "Plan the shards")["id"] == "plan"
    assert shard["needs"] == "mutation-plan"
    assert shard["strategy"] == {
        "fail-fast": False,  # a shard that fails must not cancel the hours of the others
        "matrix": "${{ fromJSON(needs.mutation-plan.outputs.matrix) }}",
    }
    its = {"": "matrix.shard", "_PATHS": "matrix.paths", "_COUNT": "strategy.job-total"}
    assert {key: shard["env"][f"MUTATION_SHARD{key}"] for key in its} == {k: f"${{{{ {v} }}}}" for k, v in its.items()}
    assert set(last["needs"]) == {"mutation-plan", "mutation"}
    assert last["if"] == "always() && needs.mutation-plan.outputs.sharded == 'true'", "a hole fails, it is not skipped"
    assert last["env"]["SHARDS_RESULT"] == "${{ needs.mutation.result }}"
    assert last["env"]["MUTATION_GATE_MODE"] == shard["env"]["MUTATION_GATE_MODE"]
    judging = [*plan["steps"], *last["steps"], *(_step("mutation", f"{verb} mutation {what}") for verb, what in STEPS)]
    assert not [part for part in (plan, shard, last, *judging) if "continue-on-error" in part]


def test_an_artifact_is_named_after_its_shard_and_attempt_and_found_by_the_last_job() -> None:
    upload = _step("mutation", "Upload mutation reports")["with"]["name"]
    suffix = "format('-{0}-attempt-{1}', matrix.shard, github.run_attempt)"
    assert upload == f"mutation-reports${{{{ matrix.shard && {suffix} }}}}"
    download = _step("mutation-policy", "Download the reports of the shards")["with"]
    assert download == {"pattern": "mutation-reports-*", "path": "shards"}
    merge = _step("mutation-policy", "Merge the reports of the shards")["run"]
    assert merge == "python3 .github/scripts/mutation_shards.py merge shards union/gremlins.json"
    assert _step("mutation-policy", "Merge the reports of the shards")["id"] == "merge"
    nonzero = _step("mutation-policy", "Enforce mutation policy")["env"]["NONZERO"]
    assert nonzero == "${{ steps.merge.outputs.nonzero }}"
    union = _step("mutation-policy", "Upload the merged report")["with"]
    assert union["path"] == "union/"
    assert not union["name"].startswith("mutation-reports-"), "a re-run would download it as a shard's"


def _shell(cwd: Path, script: str, uv: str = "", python3: str = "", **env: str) -> subprocess.CompletedProcess[str]:
    """Run a step's script as GitHub does, with stand-ins for the commands it calls."""
    stubs = cwd / "bin"
    stubs.mkdir(exist_ok=True)
    for name, body in (("uv", uv), ("python3", python3)):
        if body:
            (stubs / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
            (stubs / name).chmod(0o755)
    path = os.pathsep.join((str(stubs), str(Path(sys.executable).parent), os.environ["PATH"]))
    return subprocess.run(  # noqa: S603
        ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", script],  # noqa: S607
        cwd=cwd,
        env={**os.environ, **RUN, "PATH": path, "GITHUB_ENV": str(cwd / "github_env"), "MUTATION_PATHS": "", **env},
        capture_output=True,
        text=True,
        check=False,
    )


SHARD_ENV = {"MUTATION_SHARD": "one", "MUTATION_SHARD_PATHS": ",".join(FILES["one"]), "MUTATION_SHARD_COUNT": "2"}


@posix
@pytest.mark.parametrize(
    ("env", "targets", "pardons", "scope"),
    [
        (SHARD_ENV, [f"--gremlin-targets={','.join(FILES['one'])}"], [], "shard one of 2"),
        ({"MUTATION_PATHS": "src/x.py"}, ["--gremlin-targets=src/x.py"], ["--gremlin-max-pardons-pct=5"], "src/x.py"),
    ],
)
def test_the_run_step_mutates_the_files_of_its_job_and_says_which(
    repo: Path, env: dict[str, str], targets: list[str], pardons: list[str], scope: str
) -> None:
    (repo / ".github" / "scripts").symlink_to(SCRIPTS)
    result = _shell(
        repo, _step("mutation", "Run mutation tests")["run"], uv='printf "%s\\n" "$@" > args; exit 1', **env
    )
    assert result.returncode == 0, result.stderr
    args = (repo / "args").read_text(encoding="utf-8").splitlines()
    assert [a for a in args if a.startswith("--gremlin-targets")] == targets
    assert [a for a in args if "max-pardons" in a] == pardons
    assert (
        (repo / "mutation.log")
        .read_text(encoding="utf-8")
        .endswith(
            f"\nmutation run: 47 attempt 1 commit c0ffee\nmutation scope: {scope}\nmutation command exit status: 1\n"
        )
    )


@posix
def test_the_shard_s_log_is_the_one_its_policy_step_accepts(repo: Path) -> None:
    """The writer is the shell of one step and the reader a script: run one on what the other wrote."""
    (repo / ".github" / "scripts").symlink_to(SCRIPTS)
    _shell(repo, _step("mutation", "Run mutation tests")["run"], uv="exit 1", **SHARD_ENV)
    policy = _step("mutation", "Enforce mutation policy")["run"]
    env = {**SHARD_ENV, "MUTATION_GATE_MODE": "blocking"}
    missing = _shell(repo, policy, uv="echo the gate ran; exit 1", PYTEST_STATUS="1", **env)
    assert missing.returncode == 1 and "shard one: its report is missing" in missing.stdout
    _leave(repo, None, _report([_mutant("src/ontolint/a.py", "survived")]))
    judged = _shell(repo, policy, uv="echo the gate ran; exit 1", PYTEST_STATUS="1", **env)
    assert judged.returncode == 0, "a low score in one shard is not a violation: the union is judged"
    assert judged.stdout == "mutation policy judged exit status: 1\n", "the gate does not read one shard"
    hung = _shell(repo, policy, PYTEST_STATUS="124", **env)
    assert hung.returncode == 1 and "ended after a long silence" in hung.stdout


@posix
def test_a_narrowed_run_is_judged_by_its_own_job_as_before(repo: Path) -> None:
    policy = _step("mutation", "Enforce mutation policy")["run"]
    env = {"MUTATION_GATE_MODE": "advisory", "MUTATION_SHARD": "", "PYTEST_STATUS": "1"}
    result = _shell(repo, policy, uv='echo "$@"', **env)
    assert result.returncode == 0
    gate = "run python .github/scripts/mutation_gate.py coverage/gremlins/gremlins.json --mode advisory"
    assert result.stdout == f"mutation policy judged exit status: 1\n{gate}\n"


@posix
@pytest.mark.parametrize(
    ("mode", "gate", "nonzero", "status"),
    [("advisory", 0, "one", 0), ("blocking", 0, "", 0), ("blocking", 0, "one", 1), ("blocking", 1, "", 1)],
)
def test_the_last_job_judges_the_union_and_in_blocking_mode_the_status_of_each_shard(
    repo: Path, mode: str, gate: int, nonzero: str, status: int
) -> None:
    script = _step("mutation-policy", "Enforce mutation policy")["run"]
    result = _shell(repo, script, python3=f'echo "$@"; exit {gate}', MUTATION_GATE_MODE=mode, NONZERO=nonzero)
    assert result.returncode == status
    called = f".github/scripts/mutation_gate.py union/gremlins.json --mode {mode} --max-pardons-pct 5"
    assert result.stdout.startswith(f"mutation policy judges the union of the shards\n{called}\n")
    assert ("pytest exited with status 1 in: one" in result.stdout) is (status == 1 and nonzero == "one")
