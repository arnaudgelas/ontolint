"""``scripts/mutation_runs.py``: what each run of the mutation job came to (#357, #365).

The runs cannot be made in a test.  What is tested is the reading of the evidence a run leaves (the job's steps, its
log, ``mutation.log`` and ``gremlins.json``), on samples shaped as the supervisor and the runner write them.
"""

# ruff: noqa: PLR2004

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).parent.parent


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("mutation_runs", ROOT / "scripts" / "mutation_runs.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["mutation_runs"] = module
    spec.loader.exec_module(module)
    return module


script = _script()

PROGRESS = "Progress 3157/3158\nProgress 3158/3158\n"
TRAILER = "\nmutation run: 1 attempt 1 commit abcdef12\nmutation scope: full\nmutation command exit status: {}\n"
FINISHED_LOG = PROGRESS + "== gremlins: 2900 zapped, 258 survived ==\n" + TRAILER.format(1)
HANG_LOG = (
    PROGRESS + "::error::no output for 25 minutes; dumping 2 processes\n"
    "--- stacks of process 4242 ---\n"
    'Thread 0x1 (most recent call first):\n  File "/usr/lib/python3.13/threading.py", line 359 in wait\n'
    '  File "/w/pytest_gremlins/worker.py", line 80 in run\n'
    "--- stacks of process 4300 ---\n"
    'Thread 0x2 (most recent call first):\n  File "/w/xdist/remote.py", line 12 in serve\n'
    "::error::the command was ended after 25 silent minutes\n" + TRAILER.format(124)
)
CANCELLED_LOG = PROGRESS + "::error::the supervisor got SIGTERM and ended the command; this is not a hang\n"
REPORT = {
    "summary": {"total": 2},
    "results": [{"status": "zapped", "operator": "comparison"}, {"status": "survived", "operator": "boolean"}],
}
REPORT_JSON = json.dumps(REPORT)


def _job_log(status: int | None, gate: bool = True) -> str:
    """The mutation job's log as ``gh run view --log`` prints it, from the policy step on."""
    prefix = "Mutation testing\tUNKNOWN STEP\t2026-12-08T00:00:00.0Z "
    lines = [] if status is None else [f"mutation policy judged exit status: {status}"]
    lines += ["overall: 91.2% (minimum 85.0%)"] if gate and status is not None else []
    lines += ["##[group]Run actions/upload-artifact@v7", "Cleaning up orphan processes"]
    return "".join(prefix + line + "\n" for line in lines)


def _job(conclusion: str = "success", **steps: str) -> dict[str, Any]:
    names = {"run": "Run mutation tests", "policy": "Enforce mutation policy", "upload": "Upload mutation reports"}
    values = {"run": "success", "policy": "success", "upload": "success"} | steps
    return {
        "name": "Mutation testing",
        "databaseId": 7,
        "conclusion": conclusion,
        "steps": [{"name": names[k], "conclusion": v} for k, v in values.items()],
    }


def _cut_at_the_limit() -> dict[str, Any]:
    """A job the limit cut, read from its duration (the evidence of :func:`_evidence` has no annotations read): it
    lasted the limit and 18 seconds, as run 46433430634 did (13:55:58 to 16:56:16 under the 180 minutes of then)."""
    start = datetime(2026, 11, 30, 13, 55, 58, tzinfo=UTC)
    end = start + timedelta(minutes=script.JOB_TIMEOUT_MINUTES, seconds=18)
    return _job("cancelled", run="cancelled") | {"startedAt": start.isoformat(), "completedAt": end.isoformat()}


def _evidence(
    log: str | None, job: dict[str, Any] | None = None, report: bool = True, job_log: str | None = None
) -> Any:
    """One run's evidence; by default the policy step judged the status the log ends with, and read the report."""
    run = {
        "databaseId": 1,
        "attempt": 1,
        "createdAt": "2026-12-08T00:00:00Z",
        "event": "workflow_dispatch",
        "headSha": "abcdef12",
    }
    job_log = _job_log(script.exit_status(log)) if job_log is None else job_log
    return script.Evidence(run, job or _job(), job_log, log, REPORT if report else None)


@pytest.mark.parametrize(
    ("log", "job", "report", "verdict"),
    [
        (FINISHED_LOG, _job(), True, "finished"),
        (FINISHED_LOG.replace("status: 1", "status: 0"), _job(), True, "finished"),
        (PROGRESS, _job(), True, "finished"),  # before #365 the status was not in the log: the step's success says it
        (FINISHED_LOG, _job("failure", policy="failure"), False, "failed"),  # no gremlins.json: not a finished run
        (HANG_LOG, _job("failure", run="success", policy="failure"), False, "hang ended by the supervisor"),
        (CANCELLED_LOG, _job("cancelled", run="cancelled"), False, "cancelled, the supervisor ended the command"),
        (
            CANCELLED_LOG.replace("SIGTERM", "SIGINT") + TRAILER.format(130),
            _cut_at_the_limit(),
            False,
            "cut at the time limit, the supervisor ended the command",
        ),
        (PROGRESS, _cut_at_the_limit(), False, "hung before the supervisor"),
        (PROGRESS, _job("cancelled", run="cancelled"), False, "cancelled"),  # cut by hand, not by the limit
        ("collecting ...\n", _job("cancelled", run="cancelled"), False, "cancelled"),
        (None, _job("cancelled"), False, "no evidence"),
    ],
)
def test_each_run_gets_one_verdict(log: str | None, job: dict[str, Any], report: bool, verdict: str) -> None:
    assert script.classify(_evidence(log, job, report)) == verdict
    assert verdict in script.VERDICTS


def _reading(run_id: int, verdict: str = "finished", *, ok: bool = True, day: int | None = None, **fields: str) -> Any:
    """A full dispatch read on day ``run_id``, unless ``fields`` (``scope``, ``event``) say otherwise."""
    event = fields.pop("event", "workflow_dispatch")
    checks = {"artifact uploaded": ok, "no orphan left": True}
    scope = fields.pop("scope", "full")
    return script.Reading(run_id, f"2026-12-{day or run_id:02d}", event, "abc", verdict, None, "", scope, checks=checks)


def test_only_a_finished_full_run_with_every_check_counts_and_a_hang_resets_the_streak() -> None:
    older = [_reading(1), _reading(2), _reading(3, "hang ended by the supervisor")]
    newer = [_reading(4), _reading(5), _reading(6)]

    assert script.clean_streak([*newer, *older]) == 3
    assert script.clean_streak(older) == 0
    assert script.clean_streak([_reading(d) for d in range(1, 11)]) == 10


def test_a_narrowed_run_a_run_without_scope_or_with_a_failed_check_does_not_count_and_a_duplicate_counts_once() -> None:
    assert script.clean_streak([_reading(d, scope="src/ontolint/imports.py") for d in range(1, 11)]) == 0
    assert script.clean_streak([_reading(d, scope="") for d in range(1, 11)]) == 0, "a run before #365 has no scope"
    assert script.clean_streak([_reading(1), _reading(2, ok=False), _reading(3)]) == 1
    assert script.clean_streak([_reading(1, day=1), _reading(1, day=2), _reading(1, day=3)]) == 1


def test_the_stacks_name_where_each_dumped_process_sat() -> None:
    assert script.stacks(HANG_LOG) == ["4242: threading.py:359 in wait", "4300: remote.py:12 in serve"]
    assert script.stacks(FINISHED_LOG) == []
    assert script.stacks("--- stacks of process 9 ---\nnothing\n") == ["9: no frame"]


def test_the_exit_status_and_the_last_progress_are_read_from_the_end_of_the_log() -> None:
    assert script.exit_status(HANG_LOG) == 124
    assert script.exit_status(PROGRESS) is None
    assert script.exit_status(None) is None
    assert script.last_progress(HANG_LOG) == "3158/3158"
    assert script.last_progress("") == ""


def test_the_checks_of_365_hold_for_a_supervised_run_whose_status_the_policy_judged() -> None:
    finished = script.checks(_evidence(FINISHED_LOG))
    assert finished == {
        "artifact uploaded": True,
        "artifact of this attempt": True,
        "exit status in the log": True,
        "policy judged that status": True,
        "no orphan left": True,
    }
    hang = script.checks(_evidence(HANG_LOG, _job("failure", policy="failure"), report=False))
    assert hang["policy judged that status"], "124 fails the policy in every mode"
    passed_a_hang = script.checks(_evidence(HANG_LOG, _job(), report=False))
    assert not passed_a_hang["policy judged that status"], "a 124 the policy let pass is a defect"
    orphan = "Cleaning up orphan processes\nTerminate orphan process: pid (3048) (pytest)\n"
    assert not script.checks(_evidence(FINISHED_LOG, job_log=orphan))["no orphan left"]
    assert not script.checks(_evidence(None))["artifact uploaded"]


def test_the_table_names_each_run_the_streak_and_the_stacks() -> None:
    hang = script.read(
        _evidence(
            HANG_LOG, _job("failure", policy="failure"), report=False, job_log="Terminate orphan process: pid (5) (uv)"
        )
    )

    text = script.render([hang])

    row = "| 1 | 2026-12-08T00:00:00Z | workflow_dispatch | abcdef1 | hang ended by the supervisor | full | 124 |"
    assert row + " 3158/3158 |" in text
    assert "Consecutive finished full dispatches with every check passing, newest first: 0 (#357 asks for 10)." in text
    assert "* stack of 4242: threading.py:359 in wait" in text
    assert "* orphan ended by the runner: 5 (uv)" in text


def _stamped(*lines: tuple[str, str]) -> str:
    """A job log as ``gh run view --log`` prints it: job, step, a stamp to the nanosecond, the text."""
    return "\n".join(f"Mutation testing\tUNKNOWN STEP\t2026-12-14T{stamp}Z {text}" for stamp, text in lines) + "\n"


PHASED = _stamped(
    ("19:33:54.1000000", "python3 .github/scripts/mutation_watchdog.py mutation.log 0 -- uv run pytest"),
    ("19:53:53.8000000", "pytest-gremlins: Progress 1/3"),
    ("19:53:59.0000000", "pytest-gremlins: Progress 2/3"),
    ("20:03:53.8000000", "pytest-gremlins: Progress 3/3::error::no output for 25 minutes; dumping 4 processes"),
)


def test_the_phases_are_read_from_the_stamps_of_the_job_log() -> None:
    found = script.phases(PHASED)
    assert found is not None
    assert found.prescan == pytest.approx(19 * 60 + 59.7)
    assert found.mutants == pytest.approx(5.2)
    assert found.tail == pytest.approx(10 * 60 - 5.2)


def test_a_log_that_stops_before_the_last_progress_has_no_tail_and_one_without_three_has_no_phases() -> None:
    cut = _stamped(*_lines(PHASED)[:-1], ("20:03:53.8000000", "pytest-gremlins: Progress 3/9"))
    found = script.phases(cut)
    assert found is not None
    assert found.tail is None
    assert script.phases(_stamped(*_lines(PHASED)[:3])) is None  # the start and two progress lines
    assert script.phases(None) is None
    assert script.phases("") is None
    assert script.phases("no stamps here\nProgress 1/3\nProgress 2/3\nProgress 3/3\n") is None


def _lines(log: str) -> list[tuple[str, str]]:
    return [(row.split("\t")[2][11:27], row.split("\t")[2][29:]) for row in log.splitlines()]


def test_the_phases_are_read_from_an_excerpt_of_a_real_job_log() -> None:
    """Ten unedited lines of what ``gh run view --job ... --log`` printed for run 49374035799: the echo of the step's
    command with its colour codes, the first and last ``Progress`` lines, and the supervisor's line glued to the
    last."""
    log = (ROOT / "tests" / "fixtures" / "mutation_job_log_49374035799.txt").read_text(encoding="utf-8")
    found = script.phases(log)
    assert found is not None
    assert found.tail is not None
    minutes = (found.prescan / 60, found.mutants / 60, found.tail / 60)
    assert [round(m, 1) for m in minutes] == [20.0, 117.7, 25.3]
    # The evidence that the wait holds no mutant: pytest-gremlins writes "\rpytest-gremlins: Progress k/N" with no
    # newline, so the runner stamps the line of the last Progress only when the next output ends it, here the
    # supervisor's line glued to it 25 minutes on; the stamp of the line before (3187/3188) is the last mutant's result.
    stamped = [line for line in log.splitlines() if "Progress 318" in line]
    assert stamped[-1].endswith("Progress 3188/3188::error::no output for 25 minutes; dumping 4 processes")
    assert "Progress 3187/3188" in stamped[-2]


def test_the_workflow_still_runs_the_command_the_phases_start_at() -> None:
    workflow = (ROOT / ".github" / "workflows" / "validation.yml").read_text(encoding="utf-8")
    assert script.START_MARK in workflow


def test_the_table_gives_the_phases_and_the_timeouts_of_a_run() -> None:
    reading = script.read(_evidence(HANG_LOG, _job("failure", policy="failure"), report=False, job_log=PHASED))
    text = script.render([reading])
    assert (
        "Run 1 phases (read from the runner's stamps, so approximate): "
        "20.0 min before the first mutant, 0.1 min on the mutants, then 9.9 min from the last mutant to the output "
        "after it (the wait alone)"
    ) in text
    assert "timeouts" not in text  # no report, no count
    reading.timed_out_mutants = 12
    reading.too_slow_unmutated = 4
    assert (
        "; at least 16 mutants timed out in the pool (the report counts 12 timeouts and 4 too slow even without the "
        "mutant; one that then finished alone is reported zapped or survived, #299)."
    ) in script.render([reading])


NONCE = "0123456789abcdef"
SAID = (
    "the command ended 157.2 min after its last output; started in between: 120 mutant runs, 40 unmutated runs, "
    "900 other processes; the first after 0.0 min, the last after 156.9 min"
)


def test_what_started_after_the_last_output_is_read_from_the_supervisors_line() -> None:
    log = (
        f"mutation supervisor token: {NONCE}\n"
        f"pytest-gremlins: Progress 3/3mutation supervisor {NONCE}: {SAID}\n::error::the supervisor got SIGINT\n"
    )
    assert script.starts(log) == SAID
    assert script.starts("pytest-gremlins: Progress 3/3\n") == ""  # a run before #485
    assert script.starts(None) == ""
    reading = script.read(_evidence(log, report=False))
    assert f"Run 1, as the supervisor saw it: {SAID}." in script.render([reading])
    assert "as the supervisor saw it" not in script.render([script.read(_evidence(FINISHED_LOG))])


def test_what_the_command_printed_is_not_taken_for_the_supervisors_line() -> None:
    """A failed test of the supervisor prints a log of its own inside the log of the run, before or after its line."""
    other = f"mutation supervisor token: {'f' * 16}\nmutation supervisor {'f' * 16}: {SAID.replace('120', '1')}\n"
    bare = f"mutation supervisor: {SAID.replace('120', '2')}\n"
    first, real = f"mutation supervisor token: {NONCE}\n", f"mutation supervisor {NONCE}: {SAID}\n"
    assert script.starts(first + other + bare + real + other + bare) == SAID
    assert script.starts(first + other + bare) == ""  # the supervisor was killed before its line
    assert script.starts(PROGRESS + other) == ""  # the token is the log's first line or there is none


@pytest.mark.skipif(sys.platform == "win32", reason="the supervisor imports fcntl")
def test_the_line_read_is_the_one_the_supervisor_writes(tmp_path: Path) -> None:
    """The writer and the reader are two scripts: a reworded line would otherwise be dropped without a word."""
    log = tmp_path / "mutation.log"
    supervisor = str(ROOT / ".github" / "scripts" / "mutation_watchdog.py")
    command = [sys.executable, supervisor, str(log), "60", "--", sys.executable, "-c", "print('done')"]
    subprocess.run(command, check=True, stdout=subprocess.DEVNULL, timeout=60)  # noqa: S603
    assert script.starts(log.read_text(encoding="utf-8")).startswith(
        "the command ended 0.0 min after its last output; "
    )


def test_a_timeout_the_plugin_did_not_count_as_a_kill_is_counted_with_the_timeouts() -> None:
    """Verification of #478: run 46262810575's report has ``summary.timeout`` 0 and four errors, each "timeout not
    counted as a kill: the gremlin's tests are too slow even without the mutant".  Read as 0 timeouts, it would size
    option 5 of #300 on nothing.  An error of another kind is not a timeout."""
    slow = "timeout not counted as a kill: the gremlin's tests are too slow even without the mutant (selection: x)"
    report = {
        "summary": {"total": 6, "timeout": 0, "error": 5},
        "results": [{"status": "error", "error_output": slow}] * 4
        + [{"status": "error", "error_output": "ImportError: no module"}, {"status": "zapped"}],
    }
    assert script._too_slow_unmutated(report) == 4
    assert script._too_slow_unmutated({"results": "not a list"}) == 0
    assert script._too_slow_unmutated(None) == 0
    reading = script.read(_evidence(FINISHED_LOG))
    reading.timed_out_mutants, reading.too_slow_unmutated = 0, 4
    reading.phases = script.Phases(60.0, 60.0, 60.0)
    assert "at least 4 mutants timed out in the pool" in script.render([reading])


def test_the_timeouts_are_the_reports_summary_and_nothing_else_is_taken_for_them() -> None:
    assert script._timed_out({"summary": {"timeout": 12}}) == 12  # noqa: PLR2004
    assert script._timed_out({"summary": {"timeout": True}}) is None
    assert script._timed_out({"summary": []}) is None
    assert script._timed_out(None) is None


class FakeGh:
    """``gh`` for one run: its jobs, the mutation job's log, and an artifact (or none)."""

    def __init__(self, job: dict[str, Any] | None, files: dict[str, str] | None, failing: Sequence[str] = ()) -> None:
        self.job, self.files, self.failing = job, files, failing
        self.annotations = ""
        self.calls: list[list[str]] = []

    def __call__(self, argv: Sequence[str]) -> str:
        self.calls.append(list(argv))
        if any(word in argv for word in self.failing):
            raise RuntimeError("HTTP 502")
        if argv[:3] == ["gh", "run", "list"]:
            return json.dumps([{"databaseId": 1, "status": "completed", "createdAt": "2026-12-08T00:00:00Z"}])
        if argv[:2] == ["gh", "api"]:
            return self.annotations
        if script.RUN_FIELDS in argv:  # a named run
            return json.dumps({"databaseId": int(argv[3]), "status": "completed", "createdAt": "2026-12-08T00:00:00Z"})
        if "--log" in argv:
            return "Terminate orphan process: pid (3) (python)\n"
        if "download" in argv:
            if self.files is None:
                raise RuntimeError("no artifact")
            target = Path(argv[argv.index("--dir") + 1])
            for name, text in self.files.items():
                (target / name).parent.mkdir(parents=True, exist_ok=True)
                (target / name).write_text(text, encoding="utf-8")
            return ""
        return json.dumps({"jobs": [] if self.job is None else [self.job]})


def test_the_evidence_is_the_job_its_log_and_the_files_of_its_artifact(tmp_path: Path) -> None:
    files = {"mutation.log": FINISHED_LOG, "coverage/gremlins/gremlins.json": REPORT_JSON}

    evidence = script.fetch(FakeGh(_job(), files), {"databaseId": 1}, tmp_path)

    assert evidence.mutation_log == FINISHED_LOG and evidence.report == REPORT
    assert "orphan" in evidence.job_log
    assert script.classify(evidence) == "finished"


def test_a_run_without_the_mutation_job_is_left_out_and_one_without_an_artifact_has_no_evidence(tmp_path: Path) -> None:
    pull_request = {"databaseId": 1, "event": "pull_request"}
    assert script.fetch(FakeGh(None, {}), pull_request, tmp_path) is None
    assert script.fetch(FakeGh(_job("skipped"), {}), pull_request, tmp_path) is None
    for job in (None, _job("skipped")):  # a dispatch or a schedule always runs it: a missing job is unknown
        missing = script.fetch(FakeGh(job, {}), {"databaseId": 1, "event": "schedule"}, tmp_path)
        assert missing is not None and script.classify(missing) == "no evidence"
    evidence = script.fetch(FakeGh(_job("cancelled"), None), {"databaseId": 1}, tmp_path)
    assert evidence is not None and script.classify(evidence) == "no evidence"


def test_main_reads_the_latest_runs_and_names_one_it_cannot_read(capsys: pytest.CaptureFixture[str]) -> None:
    files = {"mutation.log": FINISHED_LOG, "coverage/gremlins/gremlins.json": REPORT_JSON}
    assert script.main(["--limit", "5"], FakeGh(_job(), files)) == 0
    out = capsys.readouterr().out
    assert "| finished | full | 1 | 3158/3158 |" in out and "with every check passing, newest first: 0" in out

    assert script.main(["--limit", "5"], FakeGh(_job(), files, failing=["view"])) == 0
    captured = capsys.readouterr()
    assert "run 1 not read: HTTP 502" in captured.err
    assert "| no evidence |" in captured.out, "an unreadable run stays in the table, and breaks the streak"


def test_since_keeps_the_runs_of_the_supervisor(capsys: pytest.CaptureFixture[str]) -> None:
    assert script.main(["--since", "2026-12-09"], FakeGh(_job(), {"mutation.log": FINISHED_LOG})) == 0
    assert "Verdicts: none." in capsys.readouterr().out


def test_a_log_that_could_not_be_fetched_does_not_confirm_that_no_orphan_was_left(tmp_path: Path) -> None:
    evidence = script.fetch(
        FakeGh(_job(), {"mutation.log": FINISHED_LOG}, failing=["--log"]), {"databaseId": 1}, tmp_path
    )

    assert evidence is not None and evidence.job_log is None
    assert not script.checks(evidence)["no orphan left"]
    assert script.checks(_evidence(FINISHED_LOG))["no orphan left"]


def test_a_malformed_report_is_no_report_and_hides_no_other_run(tmp_path: Path) -> None:
    files = {"mutation.log": FINISHED_LOG, "coverage/gremlins/gremlins.json": "{not json"}

    evidence = script.fetch(FakeGh(_job(), files), {"databaseId": 1}, tmp_path)

    assert evidence is not None and evidence.report is None
    assert script.classify(evidence) == "failed"


def test_a_run_the_limit_cut_while_the_supervisor_watched_is_not_read_as_cancelled_by_hand(tmp_path: Path) -> None:
    """Run 50783913446 (2026-12-21): the 180 minute limit cut it 44.6 minutes after its last mutant, the runner sent
    SIGINT, the step's shell passed it on and the supervisor ended the command with 130.  Nobody cancelled it: the
    verdict says the limit cut it, which is what #300's budget is read from."""
    log = "Progress 3183/3183::error::the supervisor got SIGINT and ended the command; this is not a hang\n"
    log += TRAILER.format(130)
    by_hand = _job("cancelled", run="cancelled", policy="skipped") | {
        "startedAt": "2026-12-21T10:49:01Z",
        "completedAt": "2026-12-21T11:30:00Z",
    }
    gh = FakeGh(by_hand, {"mutation.log": log})
    cancelled = script.classify(script.fetch(gh, {"databaseId": 1}, tmp_path))
    assert cancelled == "cancelled, the supervisor ended the command"

    gh.annotations = "The job has exceeded the maximum execution time of 3h0m0s\nThe operation was canceled.\n"
    evidence = script.fetch(gh, {"databaseId": 1}, tmp_path / "limit")
    assert evidence is not None
    assert script.classify(evidence) == "cut at the time limit, the supervisor ended the command"

    whole = _cut_at_the_limit() | {"steps": by_hand["steps"]}
    assert script.classify(_evidence(log, whole, report=False)) == script.SUPERVISED_LIMIT, "the duration alone says it"
    wrong_status = log.replace("status: 130", "status: 143")
    assert script.classify(_evidence(wrong_status, whole, report=False)) == "uncertain", "SIGINT is 130, not 143"


def test_the_policy_step_a_cancelled_run_never_reached_is_not_a_failed_check() -> None:
    """A step without ``if: always()`` is skipped when the job is cancelled, so the policy step of a cancelled or cut
    run prints nothing.  Run 50783913446 was read with *policy judged that status* failed, which pointed at a defect
    that was not there.  The check is left out when the run step itself was cancelled and the policy step said
    nothing."""
    log = CANCELLED_LOG.replace("SIGTERM", "SIGINT") + TRAILER.format(130)
    cut = _job("cancelled", run="cancelled", policy="skipped")
    checks = script.checks(_evidence(log, cut, report=False, job_log=_job_log(None)))
    assert checks == {
        "artifact uploaded": True,
        "artifact of this attempt": True,
        "exit status in the log": True,
        "policy judged that status": None,
        "no orphan left": True,
    }
    reading = script.read(_evidence(log, cut, report=False, job_log=_job_log(None)))
    table = script.render([reading], streak=False)
    assert "| none; not run: policy judged that status |" in table, "a check left out is named, not shown as passed"
    assert not script.clean(reading), "a cut run is never a clean one"
    finished = script.read(_evidence(FINISHED_LOG))
    assert script.clean(finished)
    finished.checks["policy judged that status"] = None
    assert not script.clean(finished), "a check that was not run is not a passed one"

    skipped_after_success = script.checks(_evidence(FINISHED_LOG, _job(policy="skipped"), job_log=_job_log(None)))
    assert skipped_after_success["policy judged that status"] is False, "a step that ran to its end must be judged"
    said = script.checks(_evidence(log, cut, report=False, job_log=_job_log(130)))
    assert said["policy judged that status"] is False, "a policy step that ran is held to the check"


def test_the_policy_check_is_not_run_only_when_the_job_log_says_the_policy_step_printed_nothing() -> None:
    """Verification of #477: "not run" rests on the job log showing a silent policy step.  A job log that could not be
    fetched shows nothing, so the check stays failed (it confirms nothing, like *no orphan left*)."""
    log = CANCELLED_LOG.replace("SIGTERM", "SIGINT") + TRAILER.format(130)
    cut = _job("cancelled", run="cancelled", policy="skipped")
    unfetched = script.checks(script.Evidence(_evidence(log).run, cut, None, log, None))
    assert unfetched["policy judged that status"] is False
    assert unfetched["no orphan left"] is False


def test_a_job_cancelled_after_its_run_step_finished_holds_the_policy_step_to_the_check() -> None:
    """Verification of #477: "not run" is keyed on the run step, not on the job.  A cancel that lands after the run
    step finished (while the policy step waits or runs) leaves a status the policy step should have judged: the job is
    cancelled, its run step is not, and the check fails rather than being not run."""
    late = _job("cancelled", run="success", policy="cancelled")
    found = script.checks(_evidence(FINISHED_LOG, late, job_log=_job_log(None)))
    assert found["policy judged that status"] is False


def test_a_cancellation_in_the_middle_of_the_run_is_not_the_hang_after_its_last_mutant() -> None:
    job = _cut_at_the_limit()
    assert script.classify(_evidence("Progress 1/10\n", job, report=False)) == "cancelled"
    assert script.classify(_evidence("Progress 10/10\n", job, report=False)) == "hung before the supervisor"


def test_the_scope_is_what_the_step_wrote() -> None:
    assert script.scope(FINISHED_LOG) == "full"
    assert script.scope("mutation scope: src/a.py,src/b.py\n") == "src/a.py,src/b.py"
    assert script.scope(PROGRESS) == ""


def test_the_status_survives_a_command_that_ends_without_a_newline() -> None:
    assert script.exit_status("last child text\n\nmutation command exit status: 0\n") == 0


def test_a_failed_and_partial_run_with_an_empty_report_is_not_finished_and_does_not_count() -> None:
    """The review of 2026-12-11: ``{}``, ``Progress 1/500``, status 1, failed steps and an uploaded artifact."""
    log = "Progress 1/500\n\nmutation scope: full\nmutation command exit status: 1\n"
    job = _job("failure", run="failure", policy="failure")
    evidence = script.Evidence(_evidence(log).run, job, _job_log(1, gate=False), log, {})

    reading = script.read(evidence)

    assert reading.verdict == "failed"
    assert not reading.checks["policy judged that status"], "the gate never read a report"
    assert script.clean_streak([reading]) == 0


@pytest.mark.parametrize(
    ("report", "log", "run_step"),
    [
        ({}, FINISHED_LOG, "success"),
        ({"summary": {"total": 0}, "results": []}, FINISHED_LOG, "success"),
        ({"summary": {"total": 3}, "results": REPORT["results"]}, FINISHED_LOG, "success"),  # a partial file
        ({"summary": {"total": 1}, "results": ["zapped"]}, FINISHED_LOG, "success"),
        ({"results": REPORT["results"]}, FINISHED_LOG, "success"),
        (REPORT, FINISHED_LOG.replace("3158/3158\n==", "3158/3200\n=="), "success"),  # stopped before the last one
        (REPORT, FINISHED_LOG, "failure"),
    ],
)
def test_a_missing_partial_or_uncorroborated_result_is_not_finished(report: Any, log: str, run_step: str) -> None:
    evidence = script.Evidence(_evidence(log).run, _job(run=run_step), _job_log(1), log, report)
    assert script.classify(evidence) == "failed"


def test_a_run_whose_every_gremlin_was_cached_finishes_without_progress() -> None:
    log = "\nmutation scope: full\nmutation command exit status: 0\n"
    assert script.classify(_evidence(log)) == "finished"


def test_a_completed_run_that_fails_the_blocking_gate_is_finished_and_its_policy_judged_it() -> None:
    reading = script.read(_evidence(FINISHED_LOG, _job("failure", policy="failure")))

    assert reading.verdict == "finished"
    assert all(reading.checks.values())


def test_the_policy_judged_the_status_only_when_its_step_says_so_and_the_gate_read_the_report() -> None:
    def judged(job_log: str | None, policy: str = "success") -> bool:
        evidence = _evidence(FINISHED_LOG, _job(policy=policy), job_log=job_log)
        evidence.job_log = job_log
        return bool(script.checks(evidence)["policy judged that status"])

    assert judged(_job_log(1))
    assert not judged(_job_log(0)), "another status than the artifact's"
    assert not judged(_job_log(1, gate=False), "failure"), "the gate did not read the report"
    assert not judged(_job_log(None)), "a policy step that did not say (before #365, or skipped)"
    assert not judged(None), "a job log that could not be fetched"
    assert not judged(_job_log(1), "skipped")
    later = _job_log(1, gate=False) + "Mutation testing\tUNKNOWN STEP\t2026-12-08T00:00:01Z overall: 1% (minimum 85%)\n"
    assert not judged(later, "failure"), "a line of another step is not the gate's"


def test_the_supervisor_text_alone_is_not_its_verdict() -> None:
    """The review of 2026-12-11: the words in a log with a status-0 trailer made a hang."""
    log = PROGRESS + "a test printed: the command was ended after 25 silent minutes\n" + FINISHED_LOG[len(PROGRESS) :]
    assert script.classify(_evidence(log.replace("status: 1", "status: 0"))) == "finished"
    worded = PROGRESS + "the supervisor got SIGTERM and ended the command\n" + FINISHED_LOG[len(PROGRESS) :]
    assert script.classify(_evidence(worded)) == "finished"


@pytest.mark.parametrize(
    ("log", "job", "job_log", "verdict"),
    [
        (HANG_LOG.replace("status: 124", "status: 0"), _job(), "", "uncertain"),  # its line, another status
        (
            HANG_LOG[: HANG_LOG.index("\nmutation scope")],
            _job("failure"),
            _job_log(124),
            "hang ended by the supervisor",
        ),
        (HANG_LOG[: HANG_LOG.index("\nmutation scope")], _job("failure"), None, "uncertain"),  # nothing says 124
        (CANCELLED_LOG + "\nmutation scope: full\nmutation command exit status: 143\n", _job("cancelled"), "", None),
        (
            CANCELLED_LOG + "\nmutation scope: full\nmutation command exit status: 0\n",
            _job("cancelled"),
            "",
            "uncertain",
        ),
        (CANCELLED_LOG, _job("failure"), "", "uncertain"),  # its line, no status, and nothing was cancelled
        (HANG_LOG + CANCELLED_LOG, _job("failure"), "", "uncertain"),  # it writes one or the other
        (FINISHED_LOG.replace("status: 1", "status: 124"), _job(), "", "uncertain"),  # its status, not its line
    ],
)
def test_the_supervisor_verdict_needs_its_whole_line_and_a_status_that_agrees(
    log: str, job: dict[str, Any], job_log: str | None, verdict: str | None
) -> None:
    evidence = _evidence(log, job, report=False)
    evidence.job_log = job_log
    assert script.classify(evidence) == (verdict or "cancelled, the supervisor ended the command")


def test_the_supervisor_line_is_found_after_progress_that_ends_without_a_newline() -> None:
    log = (
        "pytest-gremlins: Progress 1/2\rpytest-gremlins: Progress 2/2::error::no output for 25 minutes; dumping 0\n"
        "::error::the command was ended after 25 silent minutes\n"
        "\nmutation scope: full\nmutation command exit status: 124\n"
    )
    assert script.classify(_evidence(log, _job("failure"), report=False)) == "hang ended by the supervisor"


def test_the_time_limit_read_is_the_mutation_job_s() -> None:
    workflow = (ROOT / ".github" / "workflows" / "validation.yml").read_text(encoding="utf-8")
    job = workflow[workflow.index("\n  mutation:") :]
    assert f"timeout-minutes: {script.JOB_TIMEOUT_MINUTES}\n" in job


def _lasted(minutes: float) -> dict[str, Any]:
    start = datetime(2026, 12, 21, 10, 49, tzinfo=UTC)
    end = start + timedelta(minutes=minutes)
    return _job("cancelled", run="cancelled") | {"startedAt": start.isoformat(), "completedAt": end.isoformat()}


@pytest.mark.parametrize(
    ("minutes", "cut"),
    [
        (160.3, True),  # the present limit, as the runner ends a job it cut (180.3 minutes under a former one)
        (159.5, True),
        (120.2, False),  # a run of the present job cancelled by hand where a former limit was
        (158.0, False),
        (180.05, False),  # longer than the present limit allows: a job under a former one
        (300.3, False),
    ],
)
def test_without_annotations_only_the_present_limit_is_read_from_the_duration(minutes: float, cut: bool) -> None:
    """The review of #478: a duration at a former limit (120, 180 or 300 minutes) cannot tell a run that limit cut from
    a run of the present job cancelled by hand at the same minute, and nothing in a run says which limit it ran
    under.  The runs those limits cut carry the runner's annotation, which decides when it is read (each of the seven
    did, 2026-11-23 to 2026-12-21); the duration is read only against the present limit."""
    assert script.JOB_TIMEOUT_MINUTES == 160
    assert script._ran_to_the_limit(_lasted(minutes)) is cut
    exceeded = "The job has exceeded the maximum execution time of 3h0m0s\nThe operation was canceled.\n"
    assert script._ran_to_the_limit(_lasted(180.05), exceeded), "run 50783913446, cut at the former 180 minutes"
    assert not script._ran_to_the_limit(_lasted(160.3), "The operation was canceled.\n"), "read, the annotations decide"


def test_only_dispatches_count_and_a_scheduled_run_breaks_the_streak_unless_it_is_clean() -> None:
    """The review of 2026-12-11: a scheduled run passed for one of the ten dispatches #357 asks for."""
    assert script.clean_streak([_reading(d, event="schedule") for d in range(1, 11)]) == 0
    between = [_reading(1), _reading(2, event="schedule"), _reading(3)]
    assert script.clean_streak(between) == 2, "a clean scheduled run neither counts nor breaks"
    hung = [_reading(1), _reading(2, "hang ended by the supervisor", event="schedule"), _reading(3)]
    assert script.clean_streak(hung) == 1, "a scheduled hang is a hang"


def test_named_runs_are_read_but_not_counted(capsys: pytest.CaptureFixture[str]) -> None:
    """A list of ids could leave out the run that broke the streak, or mix branches: only discovery counts."""
    files = {"mutation.log": FINISHED_LOG, "coverage/gremlins/gremlins.json": REPORT_JSON}

    assert script.main(["1", "1"], FakeGh(_job(), files)) == 0

    out = capsys.readouterr().out
    assert "| finished | full |" in out
    assert "Consecutive" not in out and "Not counted: named runs are read, not counted" in out


@pytest.mark.parametrize(
    ("run", "counted"),
    [
        ({"databaseId": 1, "attempt": 1, "headSha": "abcdef12"}, True),
        ({"databaseId": 1, "attempt": 2, "headSha": "abcdef12"}, False),  # the artifact of the first attempt
        ({"databaseId": 1, "headSha": "abcdef12"}, True),  # a run that was never re-run
        ({"databaseId": 2, "attempt": 1, "headSha": "abcdef12"}, False),
        ({"databaseId": 1, "attempt": 1, "headSha": "fedcba98"}, False),
    ],
)
def test_the_artifact_must_name_the_run_attempt_and_commit_read(run: dict[str, Any], counted: bool) -> None:
    assert script.same_attempt(run, FINISHED_LOG) is counted
    assert not script.same_attempt(run, FINISHED_LOG.replace("mutation run:", "before #365:"))


def test_the_jobs_are_those_of_the_attempt_read(tmp_path: Path) -> None:
    gh = FakeGh(_job(), {"mutation.log": FINISHED_LOG})

    script.fetch(gh, {"databaseId": 1, "attempt": 2}, tmp_path)

    assert ["gh", "run", "view", "1", "--attempt", "2", "--json", "jobs"] in gh.calls


def test_the_runner_s_annotation_says_the_limit_cut_the_job_whatever_it_was(tmp_path: Path) -> None:
    """Run 46122669870 was cut at the former limit of 120 minutes; only its annotation says so."""
    job = _job("cancelled", run="cancelled") | {
        "startedAt": "2026-11-28T07:45:40Z",
        "completedAt": "2026-11-28T09:45:50Z",
    }
    gh = FakeGh(job, {"mutation.log": "Progress 3104/3104\n"})
    assert script.classify(script.fetch(gh, {"databaseId": 1}, tmp_path)) == "cancelled"

    gh.annotations = "The job has exceeded the maximum execution time of 2h0m0s\nThe operation was canceled.\n"
    assert script.classify(script.fetch(gh, {"databaseId": 1}, tmp_path)) == "hung before the supervisor"
    unread = FakeGh(job, {"mutation.log": "Progress 3104/3104\n"}, failing=["api"])
    evidence = script.fetch(unread, {"databaseId": 1}, tmp_path / "unread")
    assert evidence is not None and evidence.annotations is None, "no annotations: the duration alone is read"
    assert script.classify(evidence) == "cancelled"


def test_a_cancel_by_hand_at_the_limit_is_not_read_as_the_limit_when_the_annotations_say_otherwise(
    tmp_path: Path,
) -> None:
    """The review of #477: a job cancelled by hand in the last minute of the limit lasted as long as one the limit
    cut.  The annotations decide when they were read; only when they could not be is the duration used, and the table
    then says the verdict rests on the duration alone."""
    log = "Progress 3183/3183::error::the supervisor got SIGINT and ended the command; this is not a hang\n"
    log += TRAILER.format(130)
    job = _cut_at_the_limit()
    end = datetime.fromisoformat(job["startedAt"]) + timedelta(minutes=script.JOB_TIMEOUT_MINUTES - 0.5)
    job["completedAt"] = end.isoformat()
    gh = FakeGh(job, {"mutation.log": log})
    gh.annotations = "The run was canceled by @maintainer.\nThe operation was canceled.\n"
    by_hand = script.fetch(gh, {"databaseId": 1}, tmp_path)
    assert by_hand is not None
    assert script.classify(by_hand) == script.SUPERVISED_CANCEL
    gh.annotations = ""  # read, and the runner wrote nothing: still not the limit
    assert script.classify(script.fetch(gh, {"databaseId": 1}, tmp_path / "empty")) == script.SUPERVISED_CANCEL
    assert all("--paginate" in call for call in gh.calls if call[:2] == ["gh", "api"]), "every page is read"

    unread = script.fetch(FakeGh(job, {"mutation.log": log}, failing=["api"]), {"databaseId": 1}, tmp_path / "unread")
    assert unread is not None
    reading = script.read(unread)
    assert reading.verdict == script.SUPERVISED_LIMIT
    assert reading.limit_from_duration
    assert "Run 1: its annotations could not be read, so only the job's duration says" in script.render(
        [reading], streak=False
    )
    read_ok = FakeGh(job, {"mutation.log": log})
    read_ok.annotations = "The job has exceeded the maximum execution time of 3h0m0s\n"
    reading = script.read(script.fetch(read_ok, {"databaseId": 1}, tmp_path / "read"))
    assert reading.verdict == script.SUPERVISED_LIMIT
    assert not reading.limit_from_duration
    assert "could not be read" not in script.render([reading], streak=False)
