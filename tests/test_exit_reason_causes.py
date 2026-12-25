"""Which exit reason a rule that delivered no verdict gives, and from what (issue #268).

A timeout is ``rule_timeout`` because the backend raised a timeout (``RuleExecution.timed_out``, set where the
exception's class is known), not because its message reads like one: a reworded message keeps the kind, and a message
that merely quotes "timed out" does not make one.  The wording of ``detail`` is read only for a record whose builder
left ``timed_out`` unset, which no record of the engine is.  ``budget_unmeasured`` comes from a rule attribute
(``RuleSpec.evaluates_budgets``), not from a rule id in :mod:`ontolint.exit_reasons`.  The exit status is 2 in every
case, and the flag is in no report.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from engine_seam import use_family_runner
from rdflib import Graph
from test_validation_budget import SLOW_DATA, SLOW_SHAPES

from ontolint import engine, exit_reasons, worker
from ontolint.adapters import shacl
from ontolint.cli import main
from ontolint.exit_reasons import TOOL_FAILURE_EXIT, execution_reason, report_reasons
from ontolint.models import ExecutionStatus, RuleExecution
from ontolint.policy import Policy
from ontolint.reporting import FileReport, RunReport, render_report, run_exit_code, to_json, to_sarif_report
from ontolint.rules.registry import RuleRegistry, default_registry

ROOT = Path(__file__).resolve().parent.parent
KITCHEN = str(ROOT / "tests" / "fixtures" / "kitchen_sink.ttl")
SHAPES = "@prefix sh: <http://www.w3.org/ns/shacl#> .\n@prefix ex: <http://example.org/> .\nex:S a sh:NodeShape ."
FAILED = ExecutionStatus.FAILED
RULE_ID = r"\b[A-Z]{2,}\d{3}\b"
DOCUMENTED = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


class Halted(TimeoutError):
    """A timeout whose class name and message share no word with the old wording markers."""


class Stopped(subprocess.TimeoutExpired):
    """A subprocess timeout that a newer runtime words differently."""

    def __str__(self) -> str:
        return "the container was stopped"


def _reads_like_a_timeout(detail: str) -> bool:
    return any(marker in detail for marker in exit_reasons._TIMEOUT_MARKERS)


def _kind(execution: RuleExecution) -> str:
    return execution_reason("a.ttl", execution).kind


def _shacl_execution(monkeypatch: pytest.MonkeyPatch, raised: BaseException) -> RuleExecution:
    def outcome(*_args: object, **_kwargs: object) -> dict[str, Any]:
        raise raised

    monkeypatch.setattr(shacl, "run_bounded", outcome)
    shapes = Graph().parse(data=SHAPES, format="turtle")
    ctx = engine.build_context(Graph(), shapes, Policy(max_validation_seconds=0.25))
    (execution,) = engine.execute(ctx, ["SHACL001"]).executions
    return execution


def _robot_reason(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], fake: Any) -> dict[str, Any]:
    monkeypatch.setattr("ontolint.engine.shutil.which", lambda _: "docker")
    monkeypatch.setattr("ontolint.adapters.robot.subprocess.run", fake)
    capsys.readouterr()
    code = main([KITCHEN, "--owl-profile", "EL", "--format", "json", "--fail-on", "never"])
    assert code == TOOL_FAILURE_EXIT
    (reason,) = json.loads(capsys.readouterr().out)["exit"]["reasons"]
    assert isinstance(reason, dict)
    return reason


# --- a timeout comes from where it happened -----------------------------------------------------------------------


def test_a_shacl_budget_timeout_is_flagged_where_the_worker_is_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    execution = _shacl_execution(monkeypatch, worker.WorkerTimeout("the validation worker did not answer"))
    assert (execution.status, execution.timed_out) == (FAILED, True)
    assert _kind(execution) == "rule_timeout"


def test_a_real_shacl_budget_timeout_is_a_rule_timeout_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "data.ttl").write_text(SLOW_DATA, encoding="utf-8")
    (tmp_path / "shapes.ttl").write_text(SLOW_SHAPES, encoding="utf-8")
    argv = [str(tmp_path / "data.ttl"), "--shapes", str(tmp_path / "shapes.ttl"), "--format", "json"]
    assert main([*argv, "--max-validation-seconds", "0.3"]) == TOOL_FAILURE_EXIT
    reasons = json.loads(capsys.readouterr().out)["exit"]["reasons"]
    assert [(r["kind"], r["rule"]) for r in reasons] == [("rule_timeout", "SHACL001")]
    assert reasons[0]["message"].startswith("ValidationTimeout: SHACL validation did not finish within")


def test_a_timeout_raised_inside_the_worker_crosses_the_process_boundary_as_a_flag() -> None:
    class Pipe:
        def __init__(self) -> None:
            self.sent: list[bytes] = []

        def send_bytes(self, data: bytes) -> None:
            self.sent.append(data)

        def close(self) -> None:
            pass

    class HaltingTask:
        def prepare(self) -> None:
            pass

        def run(self) -> bytes:
            raise Halted("gave up")

    pipe = Pipe()
    worker._worker_main(pipe, HaltingTask())
    assert json.loads(pipe.sent[1]) == {"worker_error": ["Halted", "gave up", True]}


def test_a_worker_failure_is_a_timeout_only_when_the_worker_said_so(monkeypatch: pytest.MonkeyPatch) -> None:
    halted = _shacl_execution(monkeypatch, worker.WorkerFailed("Halted", "gave up", timed_out=True))
    assert (halted.detail, halted.timed_out, _kind(halted)) == ("Halted: gave up", True, "rule_timeout")
    named = _shacl_execution(monkeypatch, worker.WorkerFailed("TimeoutError", "socket", timed_out=False))
    assert (named.timed_out, _kind(named)) == (False, "rule_failed")


def test_a_rule_module_that_times_out_is_a_rule_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def halt(_ctx: Any) -> None:
        raise Halted("gave up")

    use_family_runner(monkeypatch, default_registry().get("LEX004").module, halt)
    (execution,) = engine.execute(engine.build_context(Graph(), None, Policy()), ["LEX004"]).executions
    assert (execution.status, execution.detail, execution.timed_out) == (FAILED, "Halted: gave up", True)
    assert _kind(execution) == "rule_timeout"


def test_a_robot_timeout_is_flagged_by_its_class(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def slow(command: list[str], **_: Any) -> Any:
        raise subprocess.TimeoutExpired(command, 1)

    reason = _robot_reason(monkeypatch, capsys, slow)
    assert (reason["kind"], reason["rule"]) == ("rule_timeout", "SEM001")
    assert reason["message"].startswith("TimeoutExpired: Command '")
    assert reason["message"].endswith("' timed out after 1 seconds")


def test_a_reworded_backend_timeout_is_still_a_rule_timeout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The wording markers would have demoted both to ``rule_failed``; the class keeps them timeouts."""

    def stopped(command: list[str], **_: Any) -> Any:
        raise Stopped(command, 1)

    reason = _robot_reason(monkeypatch, capsys, stopped)
    assert (reason["kind"], reason["message"]) == ("rule_timeout", "Stopped: the container was stopped")
    assert not _reads_like_a_timeout(reason["message"])
    halted = _shacl_execution(monkeypatch, Halted("gave up"))
    assert not _reads_like_a_timeout(halted.detail)
    assert _kind(halted) == "rule_timeout"


def test_a_failure_that_quotes_timed_out_is_not_a_timeout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """ROBOT's container failed and its output says so in words: a failure of the rule, not its time budget."""

    def refused(command: list[str], **_: Any) -> Any:
        return subprocess.CompletedProcess(command, 125, "", "docker: Error response from daemon: timed out.")

    reason = _robot_reason(monkeypatch, capsys, refused)
    assert reason["kind"] == "rule_failed"
    assert _reads_like_a_timeout(reason["message"])


def test_the_engine_says_whether_every_failed_record_timed_out(monkeypatch: pytest.MonkeyPatch) -> None:
    """So the wording fallback is never reached from a run."""

    def boom(_ctx: Any) -> None:
        raise ValueError("it broke")

    use_family_runner(monkeypatch, default_registry().get("LEX004").module, boom)
    shapes = Graph().parse(data=SHAPES, format="turtle")
    monkeypatch.setattr(shacl, "run_bounded", lambda *_a, **_k: (_ for _ in ()).throw(worker.WorkerGone("gone")))
    ctx = engine.build_context(Graph(), shapes, Policy(max_validation_seconds=0.25))
    failed = [x for x in engine.execute(ctx, ["LEX004", "SHACL001"]).executions if x.status is FAILED]
    assert {x.rule_id for x in failed} == {"LEX004", "SHACL001"}
    assert all(x.timed_out is False for x in failed)
    assert [_kind(x) for x in failed] == ["rule_failed", "rule_failed"]


# --- the field decides; the wording only when it is unset ----------------------------------------------------------


@pytest.mark.parametrize(
    ("timed_out", "detail", "kind"),
    [
        (True, "Halted: gave up", "rule_timeout"),
        (False, "ProfileCheckFailed: ROBOT exited 125 without a profile report: timed out", "rule_failed"),
        (None, "ValidationTimeout: SHACL validation did not finish", "rule_timeout"),
        (None, "TimeoutExpired: Command 'docker' timed out after 1 seconds", "rule_timeout"),
        (None, "ValueError: it broke", "rule_failed"),
    ],
)
def test_the_flag_decides_and_the_wording_is_only_a_fallback(timed_out: bool | None, detail: str, kind: str) -> None:
    assert _kind(RuleExecution("SHACL001", FAILED, detail, timed_out=timed_out)) == kind


def test_unsupported_wins_over_a_timeout_flag() -> None:
    unsupported = RuleExecution("SEM001", ExecutionStatus.UNSUPPORTED, "no docker", timed_out=True)
    assert _kind(unsupported) == "rule_unsupported"


# --- budget_unmeasured comes from a rule attribute ------------------------------------------------------------------


def test_the_catalogue_marks_metric014_as_the_rule_that_evaluates_budgets() -> None:
    assert [s.rule_id for s in default_registry().all() if s.evaluates_budgets] == ["METRIC014"]


def test_a_failed_budget_rule_is_budget_unmeasured_whatever_stopped_it() -> None:
    for timed_out in (True, False, None):
        assert _kind(RuleExecution("METRIC014", FAILED, "ValueError: x", timed_out=timed_out)) == "budget_unmeasured"


def test_budget_unmeasured_follows_the_attribute_not_the_rule_id(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the run's rules (a record classified on its own), the built-in catalogue says."""
    moved = [replace(s, evaluates_budgets=s.rule_id == "LEX004") for s in default_registry().all()]
    monkeypatch.setattr(exit_reasons, "default_registry", lambda: RuleRegistry(moved))
    assert _kind(RuleExecution("LEX004", FAILED, "ValueError: x", timed_out=False)) == "budget_unmeasured"
    assert _kind(RuleExecution("METRIC014", FAILED, "ValueError: x", timed_out=False)) == "rule_failed"
    assert _kind(RuleExecution("NOT001", FAILED, "ValueError: x", timed_out=False)) == "rule_failed"


def test_budget_unmeasured_comes_from_the_registry_the_run_used(monkeypatch: pytest.MonkeyPatch) -> None:
    """A run on a registry of its own is classified from that registry's specs, which the report carries, not from
    the built-in catalogue: there, LEX004 does not evaluate the budgets and METRIC014 does."""

    def boom(_ctx: Any) -> None:
        raise ValueError("it broke")

    custom = RuleRegistry(replace(s, evaluates_budgets=s.rule_id == "LEX004") for s in default_registry().all())
    for rule in ("LEX004", "METRIC014"):
        use_family_runner(monkeypatch, custom.get(rule).module, boom)
    selected = custom.select(["LEX004", "METRIC014"])
    ctx = engine.build_context(Graph(), None, Policy())
    result = engine.execute(ctx, ["LEX004", "METRIC014"], registry=custom)
    report = RunReport((FileReport("a.ttl", "a.ttl", result.findings, result.executions),), selected)
    kinds = {r.rule: r.kind for r in report_reasons(report)}
    assert kinds == {"LEX004": "budget_unmeasured", "METRIC014": "rule_failed"}


def test_exit_reasons_names_no_rule_in_its_code() -> None:
    """No string the module computes with is a rule id (its prose may name one, as the module docstring does)."""
    tree = ast.parse((ROOT / "src" / "ontolint" / "exit_reasons.py").read_text(encoding="utf-8"))
    prose = {
        id(n.body[0].value)
        for n in ast.walk(tree)
        if isinstance(n, DOCUMENTED) and ast.get_docstring(n) and isinstance(n.body[0], ast.Expr)
    }
    strings = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    code = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and id(n) not in prose]
    assert any(re.search(RULE_ID, s) for s in strings)  # the check can see one: the docstring names GOV020
    assert not [s for s in code if isinstance(s, str) and re.search(RULE_ID, s)]


# --- the flag is internal: the reports and the exit status are those of the wording ---------------------------------


def test_the_flag_is_in_no_report_and_changes_no_exit_status() -> None:
    detail = "ValidationTimeout: SHACL validation did not finish"

    def report(timed_out: bool | None) -> RunReport:
        execution = RuleExecution("SHACL001", FAILED, detail, timed_out=timed_out)
        return RunReport((FileReport("a.ttl", "a.ttl", (), (execution,)),), ())

    flagged, worded = report(True), report(None)
    assert to_json(flagged) == to_json(worded)
    assert to_sarif_report(flagged) == to_sarif_report(worded)
    for fmt in ("text", "markdown"):
        assert render_report(flagged, fmt) == render_report(worded, fmt)
    assert "timed_out" not in json.dumps(to_json(flagged)) + json.dumps(to_sarif_report(flagged))
    assert run_exit_code(flagged, "never") == run_exit_code(report(False), "never") == TOOL_FAILURE_EXIT
