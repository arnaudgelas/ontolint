"""``scripts/mutation_runs.py`` reads a sharded run as one run: finished only when every shard is (#356)."""

# ruff: noqa: PLR2004

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).parent.parent


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("mutation_runs_of_shards", ROOT / "scripts" / "mutation_runs.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["mutation_runs_of_shards"] = module
    spec.loader.exec_module(module)
    return module


script = _script()
RUN = {
    "databaseId": 1,
    "attempt": 1,
    "createdAt": "2027-01-04T03:17:00Z",
    "event": "workflow_dispatch",
    "headSha": "abcdef12",
    "status": "completed",
}
REPORT = json.dumps(
    {"summary": {"total": 1, "timeout": 1}, "results": [{"status": "timeout", "operator": "comparison"}]}
)
STAMP = "Mutation testing (core)\tUNKNOWN STEP\t2027-01-04T03:{:02d}:00.0Z {}\n"


def _log(shard: str, *, status: int = 0, attempt: int = 1, of: int = 2, said: str = "") -> str:
    return (
        f"Progress 9/10\nProgress 10/10\n{said}\nmutation run: 1 attempt {attempt} commit abcdef12\n"
        f"mutation scope: shard {shard} of {of}\nmutation command exit status: {status}\n"
    )


class FakeGh:
    """``gh`` for one sharded run: two shard jobs, the last job, their logs and the artifacts."""

    def __init__(self) -> None:
        names = {"core": "Mutation testing (core)", "rules-owl": "Mutation testing (rules-owl)"}
        self.jobs: dict[str, dict[str, Any]] = {key: self._job(name, key) for key, name in names.items()}
        self.jobs["last"] = self._job("Mutation policy on the shards", "last")
        self.logs = {key: self._judged(0) for key in names}
        self.logs["last"] = STAMP.format(50, "mutation policy judges the union of the shards")
        self.logs["last"] += STAMP.format(50, "overall: 91.2% (minimum 85.0%)")
        self.artifacts = {f"mutation-reports-{key}-attempt-1": (_log(key), REPORT) for key in names}
        self.failing = ""
        self.annotations = dict.fromkeys(self.jobs, "")

    @staticmethod
    def _job(name: str, key: str) -> dict[str, Any]:
        steps = ("Run mutation tests", "Enforce mutation policy", "Upload mutation reports")
        return {
            "name": name,
            "databaseId": key,
            "conclusion": "success",
            "steps": [{"name": step, "conclusion": "success"} for step in steps],
        }

    @staticmethod
    def _judged(status: int) -> str:
        return STAMP.format(40, f"mutation policy judged exit status: {status}")

    def end(self, key: str, conclusion: str, run: str, policy: str) -> None:
        self.jobs[key]["conclusion"] = conclusion
        for step, value in zip(self.jobs[key]["steps"], (run, policy), strict=False):
            step["conclusion"] = value

    def __call__(self, argv: Sequence[str]) -> str:  # noqa: PLR0911 -- one answer for each command
        text = " ".join(argv)
        if self.failing and self.failing in text:
            raise RuntimeError("HTTP 502")
        if argv[:3] == ["gh", "run", "list"]:
            return json.dumps([RUN])
        if "actions/runs/1/artifacts" in text:
            return "\n".join(["docker-validation-logs", *self.artifacts]) + "\n"
        if argv[:2] == ["gh", "api"]:
            return self.annotations[argv[3].split("/")[-2]]
        if "--log" in argv:
            return self.logs[argv[argv.index("--job") + 1]]
        if "download" in argv:
            log, report = self.artifacts[argv[argv.index("--name") + 1]]
            target = Path(argv[argv.index("--dir") + 1])
            (target / "coverage" / "gremlins").mkdir(parents=True)
            (target / "mutation.log").write_text(log, encoding="utf-8")
            (target / "coverage" / "gremlins" / "gremlins.json").write_text(report, encoding="utf-8")
            return ""
        return json.dumps({"jobs": [{"name": "ROBOT Docker image build and smoke test"}, *self.jobs.values()]})


def _read(gh: FakeGh, tmp_path: Path, **run: Any) -> Any:
    evidence = script.fetch(gh, RUN | run, tmp_path)
    assert evidence is not None
    return script.read(evidence)


def test_a_sharded_run_whose_shards_all_finished_is_one_finished_full_run_that_counts(tmp_path: Path) -> None:
    gh = FakeGh()
    gh.logs["rules-owl"] = gh._judged(1)
    gh.artifacts["mutation-reports-rules-owl-attempt-1"] = (_log("rules-owl", status=1), REPORT)
    reading = _read(gh, tmp_path)
    assert (reading.verdict, reading.scope, reading.status, reading.progress) == ("finished", "full", 1, "20/20")
    assert all(ok is True for ok in reading.checks.values()), reading.checks
    assert script.clean_streak([reading]) == 1
    table = script.render([reading])
    assert "| 1 | 2027-01-04T03:17:00Z | workflow_dispatch | abcdef1 | finished | full | 1 | 20/20 | none |" in table
    assert "Run 1, shard core: finished, exit status 0.\n" in table
    assert "Run 1, shard rules-owl: finished, exit status 1.\n" in table
    assert "Verdicts: finished: 1." in table


def test_one_shard_the_limit_cut_makes_the_run_cut(tmp_path: Path) -> None:
    gh = FakeGh()
    gh.end("core", "cancelled", "cancelled", "skipped")
    gh.end("last", "failure", "success", "skipped")
    gh.logs["core"], gh.logs["last"] = "", "::error::mutation shards: refused\n"
    gh.annotations["core"] = "The job has exceeded the maximum execution time of 2h40m0s\n"
    said = "::error::the supervisor got SIGINT and ended the command; this is not a hang"
    gh.artifacts["mutation-reports-core-attempt-1"] = (_log("core", status=130, said=said), "{}")
    reading = _read(gh, tmp_path)
    assert reading.verdict == script.SUPERVISED_LIMIT
    assert reading.status == 130
    assert reading.checks["policy judged that status"] is None
    assert reading.checks["policy judged the union"] is None, "not run: nothing could be merged"
    assert script.clean_streak([reading]) == 0
    table = script.render([reading])
    assert f"Run 1, shard core: {script.SUPERVISED_LIMIT}, exit status 130.\n" in table


def test_a_hang_in_one_shard_is_the_run_s_verdict_and_its_stacks_name_the_shard(tmp_path: Path) -> None:
    gh = FakeGh()
    gh.end("rules-owl", "failure", "success", "failure")
    gh.logs["rules-owl"] = gh._judged(124) + "Terminate orphan process: pid (3) (python)\n"
    said = '--- stacks of process 9 ---\n  File "/x/a.py", line 3 in wait\n'
    said += "::error::the command was ended after 25 silent minutes"
    gh.artifacts["mutation-reports-rules-owl-attempt-1"] = (_log("rules-owl", status=124, said=said), "")
    reading = _read(gh, tmp_path)
    assert reading.verdict == "hang ended by the supervisor"
    assert reading.checks["policy judged that status"] is True
    table = script.render([reading])
    assert "Run 1, shard rules-owl:\n* stack of 9: a.py:3 in wait\n* orphan ended by the runner: 3 (python)" in table
    assert "exit status 124.  Checks failed: no orphan left." in table


def test_a_shard_s_policy_step_must_end_as_its_status_asks(tmp_path: Path) -> None:
    gh = FakeGh()
    gh.end("core", "failure", "success", "failure")  # status 0, and the step refused the report
    assert _read(gh, tmp_path).checks["policy judged that status"] is False
    gh = FakeGh()
    gh.logs["core"] = gh._judged(2)
    gh.artifacts["mutation-reports-core-attempt-1"] = (_log("core", status=2), REPORT)
    reading = _read(gh, tmp_path / "two")
    assert reading.checks["policy judged that status"] is False, "a command that did not end well was let through"
    assert reading.verdict == "failed"


@pytest.mark.parametrize("change", ["no job", "no artifact", "count", "name", "download", "listing"])
def test_a_shard_that_is_missing_or_cannot_be_read_leaves_the_run_unfinished(tmp_path: Path, change: str) -> None:
    gh = FakeGh()
    name = "mutation-reports-core-attempt-1"
    if change == "no job":
        del gh.jobs["core"]
    elif change == "no artifact":
        del gh.artifacts[name]
    elif change in {"count", "name"}:
        gh.artifacts[name] = (_log("core", of=3) if change == "count" else _log("other"), REPORT)
    else:
        gh.failing = "run download" if change == "download" else "/artifacts"
    reading = _read(gh, tmp_path)
    assert reading.verdict == "no evidence"
    assert reading.scope != "full" and reading.checks["every shard read"] is False
    assert script.clean_streak([reading]) == 0
    assert script.render([reading])


@pytest.mark.parametrize("change", ["missing", "skipped", "silent", "no gate", "log", "step"])
def test_a_finished_run_whose_union_was_not_judged_is_not_clean(tmp_path: Path, change: str) -> None:
    gh = FakeGh()
    if change == "missing":
        del gh.jobs["last"]
    elif change == "skipped":
        gh.jobs["last"]["conclusion"] = "skipped"
    elif change == "silent":
        gh.logs["last"] = "overall: 91.2% (minimum 85.0%)\n"
    elif change == "no gate":
        head = gh.logs["last"].splitlines(keepends=True)[0]
        gh.logs["last"] = head + "##[group]Run x\noverall: 91.2% (minimum 85.0%)\n"
    elif change == "log":
        gh.failing = "--job last"
    else:
        gh.end("last", "cancelled", "", "cancelled")
    reading = _read(gh, tmp_path)
    assert reading.verdict == "finished"
    assert reading.checks["policy judged the union"] is False
    assert script.clean_streak([reading]) == 0


def test_after_a_re_run_each_shard_is_read_from_its_latest_attempt(tmp_path: Path) -> None:
    gh = FakeGh()
    gh.artifacts["mutation-reports-core-attempt-1"] = (_log("core", status=130), "")
    gh.artifacts["mutation-reports-core-attempt-2"] = (_log("core", attempt=2), REPORT)
    gh.artifacts["mutation-reports-core-attempt-3"] = (_log("core", attempt=3, status=130), "")
    reading = _read(gh, tmp_path, attempt=2)
    assert reading.verdict == "finished" and script.clean(reading), reading.checks
    gh.artifacts["mutation-reports-core-attempt-2"] = (_log("core", attempt=1), REPORT)
    stale = _read(gh, tmp_path / "stale", attempt=2)
    assert stale.checks["artifact of this attempt"] is False


def test_the_phases_are_given_for_each_shard(tmp_path: Path) -> None:
    gh = FakeGh()
    command = "python3 .github/scripts/mutation_watchdog.py mutation.log 0 -- uv run pytest"
    lines = [(1, command), (21, "Progress 1/3"), (26, "Progress 2/3"), (38, "Progress 3/3")]
    gh.logs["core"] = "".join(STAMP.format(*line) for line in lines) + gh._judged(0)
    table = script.render([_read(gh, tmp_path)])
    assert "Run 1, shard core phases" in table and "Run 1, shard rules-owl phases" not in table
    assert "20.0 min before the first mutant, 5.0 min on the mutants, then 12.0 min from the last mutant" in table


def test_main_reads_a_sharded_run_from_the_listing(capsys: pytest.CaptureFixture[str]) -> None:
    assert script.main([], FakeGh()) == 0
    assert "newest first: 1 (#357 asks for 10)." in capsys.readouterr().out


def test_every_verdict_has_a_rank() -> None:
    assert sorted(script.WORST_FIRST) == sorted(script.VERDICTS)


def test_the_names_read_are_those_the_workflow_gives() -> None:
    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "validation.yml").read_text(encoding="utf-8"))["jobs"]
    shard, last = jobs["mutation"], jobs["mutation-policy"]
    assert shard["name"] == f"{script.JOB}${{{{ matrix.shard && format(' ({{0}})', matrix.shard) }}}}"
    assert script.SHARD_JOB.fullmatch(f"{script.JOB} (rules-owl)")
    assert last["name"] == script.UNION_JOB
    run = next(step["run"] for step in last["steps"] if step["name"] == script.POLICY_STEP)
    assert script.UNION_LINE.search(run.splitlines()[0].removeprefix("echo ").strip('"'))
