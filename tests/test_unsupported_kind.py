"""The two kinds of ``unsupported`` in the execution record, and the outcomes a requested check can end in (issue #372).

ADR 0001 section 4 keeps apart the environment that cannot run a check (row 1 of its outcome table: fix the machine)
and the input that is outside what the check can judge (row 7: change the input or the reasoner).  The record says
which as ``unsupported_kind`` (JSON ``executions[].unsupported_kind``, SARIF ``ontolintUnsupportedKind``); the gating
does not depend on it (question 3): every requested rule that is ``unsupported``, of either kind, or ``failed``, a
timeout included, exits 2, even with ``--fail-on never``.

Each outcome a rule reaches today is tested at three levels: what the engine records for the adapter's result, the
execution record of the JSON and SARIF reports, and the exit status and text of the command line.  The SEM001 cases
stand for rows 1, 2, 3 and 6 of the table, which SEM001 meets the same way; rows 4, 5 and 7 to 11 belong to the
SEM002 and SEM003 adapter, which does not exist yet, so the ``input`` kind is tested on a record built by hand, at the
record and gating levels only.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from jsonschema.validators import validator_for
from rdflib import Graph
from test_report_schema import SCHEMA

from ontolint import engine
from ontolint.cli import main
from ontolint.exit_reasons import TOOL_FAILURE_EXIT, execution_reason
from ontolint.models import ExecutionStatus, RuleExecution, UnsupportedKind
from ontolint.policy import Policy
from ontolint.reporting import FileReport, RunReport, render_report, run_exit_code, to_json, to_sarif_report
from ontolint.rules.registry import default_registry

FIXTURES = Path(__file__).resolve().parent / "fixtures"
KITCHEN = str(FIXTURES / "kitchen_sink.ttl")
SHAPES = str(FIXTURES / "kitchen_shapes.ttl")
UNSUPPORTED, FAILED = ExecutionStatus.UNSUPPORTED, ExecutionStatus.FAILED
ENVIRONMENT = UnsupportedKind.ENVIRONMENT

type Answer = Callable[..., subprocess.CompletedProcess[str]]


def _answer(returncode: int, stdout: str = "", stderr: str = "") -> Answer:
    def run(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, returncode, stdout, stderr)

    return run


def _timeout(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
    raise subprocess.TimeoutExpired(command, 120)


@dataclass(frozen=True)
class Outcome:
    """One way a requested rule ends without a verdict, and what each level must say about it."""

    row: str
    rule: str
    status: ExecutionStatus
    kind: UnsupportedKind | None
    reason: str
    detail: str
    docker: bool = True
    pyshacl: bool = True
    robot: Answer | None = None


OUTCOMES = [
    Outcome(
        "1: Docker missing", "SEM001", UNSUPPORTED, ENVIRONMENT, "rule_unsupported", "docker executable", docker=False
    ),
    Outcome("1: pySHACL missing", "SHACL001", UNSUPPORTED, ENVIRONMENT, "rule_unsupported", "pySHACL", pyshacl=False),
    Outcome("2: the budget exceeded", "SEM001", FAILED, None, "rule_timeout", "timed out after 120", robot=_timeout),
    Outcome(
        "3: image missing",
        "SEM001",
        FAILED,
        None,
        "rule_failed",
        "ROBOT exited 125",
        robot=_answer(125, stderr="Unable to find image 'ontolint-robot:1.9.11' locally\npull access denied"),
    ),
    Outcome(
        "3: a Java exception",
        "SEM001",
        FAILED,
        None,
        "rule_failed",
        "OutOfMemoryError",
        robot=_answer(1, stderr='Exception in thread "main" java.lang.OutOfMemoryError: Java heap space\n\tat x.y(Z)'),
    ),
    # Docker on PATH but its daemon not reachable is Docker's own error, which SEM001 reads like any other: ``failed``,
    # not ``unsupported``.  It gates the same (exit 2); whether it should be row 1 is a question for the maintainer.
    Outcome(
        "3: the Docker daemon not reachable",
        "SEM001",
        FAILED,
        None,
        "rule_failed",
        "Cannot connect to the Docker daemon",
        robot=_answer(1, stderr="docker: Cannot connect to the Docker daemon at unix:///var/run/docker.sock."),
    ),
    Outcome(
        "6: the input cannot be loaded",
        "SEM001",
        FAILED,
        None,
        "rule_failed",
        "INVALID ONTOLOGY FILE",
        robot=_answer(1, stdout="INVALID ONTOLOGY FILE ERROR Could not load a valid ontology from file: /input/x.ttl"),
    ),
]
IDS = [outcome.row for outcome in OUTCOMES]


def _pin(monkeypatch: pytest.MonkeyPatch, outcome: Outcome) -> None:
    """The machine of ``outcome``: Docker on PATH or not, pySHACL installed or not, and what ``docker run`` answers."""
    monkeypatch.setattr("ontolint.engine.shutil.which", lambda _: "docker" if outcome.docker else None)
    if not outcome.pyshacl:
        monkeypatch.setattr("ontolint.engine.find_spec", lambda name: None if name == "pyshacl" else object())

    def unexpected(command: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        raise AssertionError(f"no container should start for {outcome.row}: {command}")

    monkeypatch.setattr("ontolint.adapters.robot.subprocess.run", outcome.robot or unexpected)


def _argv(outcome: Outcome, *extra: str) -> list[str]:
    selector = ["--owl-profile", "EL"] if outcome.rule == "SEM001" else ["--shapes", SHAPES]
    return [KITCHEN, *selector, "--select", outcome.rule, "--fail-on", "never", *extra]


def _run(capsys: pytest.CaptureFixture[str], argv: list[str]) -> tuple[int, str, str]:
    capsys.readouterr()
    code = main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


# --- level 1: the engine's record of the adapter's result ---------------------------------------------------------


@pytest.mark.parametrize("outcome", OUTCOMES, ids=IDS)
def test_the_engine_records_the_status_and_the_kind(outcome: Outcome, monkeypatch: pytest.MonkeyPatch) -> None:
    _pin(monkeypatch, outcome)
    shapes = Graph().parse(SHAPES) if outcome.rule == "SHACL001" else None
    robot = engine.RobotRequest(Path(KITCHEN), "EL") if outcome.rule == "SEM001" else None
    ctx = engine.build_context(Graph().parse(KITCHEN), shapes, Policy())
    (execution,) = engine.execute(ctx, [outcome.rule], robot=robot).executions
    assert (execution.status, execution.unsupported_kind) == (outcome.status, outcome.kind)
    assert outcome.detail in execution.detail
    assert execution.image is None
    assert execution_reason("a.ttl", execution).kind == outcome.reason


def test_every_unsupported_record_of_the_engine_says_its_kind_and_no_other_record_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With neither Docker nor pySHACL, every rule of the catalogue runs: only the two backends are ``unsupported``."""
    monkeypatch.setattr("ontolint.engine.shutil.which", lambda _: None)
    monkeypatch.setattr("ontolint.engine.find_spec", lambda name: None if name == "pyshacl" else object())
    ctx = engine.build_context(Graph().parse(KITCHEN), Graph().parse(SHAPES), Policy())
    every_rule = [spec.rule_id for spec in default_registry().all()]
    result = engine.execute(ctx, every_rule, robot=engine.RobotRequest(Path(KITCHEN), "EL"))
    kinds = {x.rule_id: x.unsupported_kind for x in result.executions if x.status is UNSUPPORTED}
    assert kinds == {"SEM001": ENVIRONMENT, "SHACL001": ENVIRONMENT}
    assert all(x.unsupported_kind is None for x in result.executions if x.status is not UNSUPPORTED)


@pytest.mark.parametrize("status", [s for s in ExecutionStatus if s is not UNSUPPORTED])
@pytest.mark.parametrize("kind", list(UnsupportedKind))
def test_only_an_unsupported_record_has_a_kind(status: ExecutionStatus, kind: UnsupportedKind) -> None:
    with pytest.raises(ValueError, match="only an unsupported record has an unsupported kind"):
        RuleExecution("SEM001", status, "why", unsupported_kind=kind)


# --- level 2: the execution record of the reports -----------------------------------------------------------------


def _execution(document: dict[str, Any], rule: str) -> dict[str, Any]:
    (execution,) = [x for file in document["files"] for x in file["executions"] if x["rule"] == rule]
    return execution


def _notifications(document: dict[str, Any], rule: str) -> list[dict[str, Any]]:
    (invocation,) = document["runs"][0]["invocations"]
    return [n for n in invocation["toolExecutionNotifications"] if n.get("associatedRule", {}).get("id") == rule]


@pytest.mark.parametrize("outcome", OUTCOMES, ids=IDS)
def test_the_json_and_sarif_records_carry_the_kind_only_when_unsupported(
    outcome: Outcome, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _pin(monkeypatch, outcome)
    code, out, _ = _run(capsys, _argv(outcome, "--format", "json"))
    document = json.loads(out)
    validator_for(SCHEMA)(SCHEMA).validate(document)
    execution = _execution(document, outcome.rule)
    assert execution["status"] == outcome.status.value
    assert execution.get("unsupported_kind") == (outcome.kind.value if outcome.kind else None)
    assert ("unsupported_kind" in execution) == (outcome.kind is not None)
    (reason,) = document["exit"]["reasons"]
    assert (reason["kind"], reason["rule"], code) == (outcome.reason, outcome.rule, TOOL_FAILURE_EXIT)

    code, out, _ = _run(capsys, _argv(outcome, "--format", "sarif"))
    sarif = json.loads(out)
    (notification,) = _notifications(sarif, outcome.rule)
    assert notification["properties"]["status"] == outcome.status.value
    assert notification["properties"].get("ontolintUnsupportedKind") == (outcome.kind.value if outcome.kind else None)
    (invocation,) = sarif["runs"][0]["invocations"]
    assert invocation["executionSuccessful"] is False
    assert [(r["kind"], r["rule"]) for r in invocation["properties"]["ontolintExit"]["reasons"]] == [
        (reason["kind"], reason["rule"])
    ]
    assert code == TOOL_FAILURE_EXIT


def test_the_schema_refuses_a_kind_on_another_status_and_a_kind_it_does_not_know(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _pin(monkeypatch, OUTCOMES[0])
    document = json.loads(_run(capsys, _argv(OUTCOMES[0], "--format", "json"))[1])
    validator = validator_for(SCHEMA)(SCHEMA)
    assert validator.is_valid(document)
    execution = _execution(document, "SEM001")
    for change in ({"unsupported_kind": "network"}, {"status": "failed"}, {"status": "executed"}):
        broken = {**execution, **change}
        assert not validator.is_valid({**document, "files": [{**document["files"][0], "executions": [broken]}]}), change


# --- level 3: the exit status and the text of the command line ----------------------------------------------------


@pytest.mark.parametrize("outcome", OUTCOMES, ids=IDS)
def test_the_command_line_exits_2_and_says_why_in_text(
    outcome: Outcome, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _pin(monkeypatch, outcome)
    code, out, err = _run(capsys, _argv(outcome))
    assert code == TOOL_FAILURE_EXIT
    (line,) = [x for x in out.splitlines() if x.startswith(f"[{outcome.status.value.upper():11}] {outcome.rule}: ")]
    assert outcome.detail in line
    assert f"  - {outcome.reason}: {outcome.rule} for " in out
    assert f"TOOL001: rule {outcome.rule} {outcome.status.value} for " in err


# --- the input kind: the same record and the same gating, before any rule gives it --------------------------------


def _report(kind: UnsupportedKind) -> RunReport:
    detail = {ENVIRONMENT: "the docker executable was not found on PATH", UnsupportedKind.INPUT: "outside OWL 2 DL"}
    execution = RuleExecution("SEM002", UNSUPPORTED, detail[kind], unsupported_kind=kind)
    return RunReport((FileReport("a.ttl", "a.ttl", (), (execution,)),), ())


@pytest.mark.parametrize("kind", list(UnsupportedKind))
def test_both_kinds_are_recorded_and_gate_alike(kind: UnsupportedKind) -> None:
    report = _report(kind)
    validator_for(SCHEMA)(SCHEMA).validate(to_json(report))  # the schema accepts each kind the code can write
    (execution,) = to_json(report)["files"][0]["executions"]
    assert execution["unsupported_kind"] == kind.value
    (notification,) = to_sarif_report(report)["runs"][0]["invocations"][0]["toolExecutionNotifications"]
    assert notification["properties"]["ontolintUnsupportedKind"] == kind.value
    assert notification["level"] == "warning"
    for fail_on in ("error", "warning", "info", "never"):
        assert run_exit_code(report, fail_on) == TOOL_FAILURE_EXIT
    assert [r["kind"] for r in to_json(report)["exit"]["reasons"]] == ["rule_unsupported"]
    assert "rule_unsupported: SEM002 for a.ttl" in render_report(report, "text")


def test_the_kind_changes_nothing_but_the_kind_and_the_detail() -> None:
    environment, input_ = (json.dumps(to_json(_report(kind))) for kind in UnsupportedKind)
    detail = ("the docker executable was not found on PATH", "outside OWL 2 DL")
    assert environment.replace('"environment"', '"input"').replace(*detail) == input_


def test_a_record_built_without_a_kind_keeps_its_old_shape() -> None:
    """A record built by hand through the Python API, with no kind, is written as before 0.21.0."""
    execution = RuleExecution("SEM001", UNSUPPORTED, "the docker executable was not found on PATH")
    report = RunReport((FileReport("a.ttl", "a.ttl", (), (execution,)),), ())
    assert to_json(report)["files"][0]["executions"] == [
        {"rule": "SEM001", "status": "unsupported", "detail": "the docker executable was not found on PATH"}
    ]
    (notification,) = to_sarif_report(report)["runs"][0]["invocations"][0]["toolExecutionNotifications"]
    assert notification["properties"] == {"status": "unsupported"}
    assert run_exit_code(report, "never") == TOOL_FAILURE_EXIT
