"""What a SEM001 verdict records about the image it ran in (issue #373).

``docker/robot/Dockerfile`` labels the image with the ROBOT version and the SHA-256 of ``robot.jar`` it checks, from the
same build arguments; the adapter reads the image ID and those labels with ``docker image inspect`` after the run and
the JSON report records them, ``unknown`` for anything the image does not say. Every test but the last replaces
``subprocess.run``; the last reads a real image and runs only when ``ONTOLINT_ROBOT_IMAGE`` names one built from the
Dockerfile (the Validation workflow sets it).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
from importlib import resources
from pathlib import Path
from typing import Any

import pytest
from jsonschema.validators import validator_for
from rdflib import Graph

from ontolint import engine
from ontolint.adapters import robot
from ontolint.adapters.robot import JAR_SHA256_LABEL, VERSION_LABEL, inspect_image
from ontolint.cli import main
from ontolint.linter import Linter
from ontolint.models import UNKNOWN, ExecutionStatus, ImageRecord, RuleExecution

ROOT = Path(__file__).parent.parent
DOCKERFILE = ROOT / "docker" / "robot" / "Dockerfile"
TTL = "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n<http://e/o> a owl:Ontology .\n"
IMAGE_ID = "sha256:" + "c4" * 32
JAR = "53cd275c8e4c0dad1fc2c1c34174876795cd7d6b6926e1444adcbb0cb3c7ab26"
LABELLED = [{"Id": IMAGE_ID, "Config": {"Labels": {VERSION_LABEL: "1.9.11", JAR_SHA256_LABEL: JAR, "other": "x"}}}]


# --- the Dockerfile ---------------------------------------------------------------------------------------------


def _instructions() -> list[tuple[str, str]]:
    """``(INSTRUCTION, arguments)`` of the Dockerfile, continuation lines joined and comments dropped."""
    text = re.sub(r"\\\n", " ", DOCKERFILE.read_text(encoding="utf-8"))
    lines = (line.strip() for line in text.splitlines())
    return [
        (word.upper(), rest.strip())
        for word, _, rest in (line.partition(" ") for line in lines if line and not line.startswith("#"))
    ]


def _stages() -> tuple[list[str], list[list[tuple[str, str]]]]:
    """The arguments of the ARGs declared before the first FROM, and the instructions of each stage."""
    preamble: list[str] = []
    stages: list[list[tuple[str, str]]] = []
    for word, rest in _instructions():
        if word == "FROM":
            stages.append([])
        elif stages:
            stages[-1].append((word, rest))
        else:
            assert word == "ARG", f"only ARG may precede the first FROM, not {word}"
            preamble.append(rest)
    return preamble, stages


def _build_arguments() -> dict[str, str]:
    """The build arguments the Dockerfile declares before its first FROM, with their defaults."""
    preamble, _stages_ = _stages()
    return dict(arg.split("=", 1) for arg in preamble)


def test_the_build_arguments_are_declared_once_before_every_stage_with_their_defaults() -> None:
    arguments = _build_arguments()
    assert set(arguments) == {"ROBOT_VERSION", "ROBOT_SHA256"}
    assert re.fullmatch(r"\d+\.\d+\.\d+", arguments["ROBOT_VERSION"])
    assert re.fullmatch(r"[0-9a-f]{64}", arguments["ROBOT_SHA256"])
    _preamble, (download, final) = _stages()  # the download, then the image that runs
    for stage in (download, final):
        # Redeclared without a default in every stage: a default inside a stage could differ from the label's.
        assert sorted(rest for word, rest in stage if word == "ARG") == ["ROBOT_SHA256", "ROBOT_VERSION"]


def test_the_download_checks_robot_jar_against_the_build_arguments() -> None:
    _preamble, (download, _final) = _stages()
    (command,) = [rest for word, rest in download if word == "RUN"]
    assert "/releases/download/v${ROBOT_VERSION}/robot.jar" in command
    assert 'echo "${ROBOT_SHA256}  /robot.jar" | sha256sum -c -' in command


def test_the_image_that_runs_is_labelled_with_the_build_arguments_the_adapter_reads() -> None:
    _preamble, (_download, final) = _stages()
    (labels,) = [rest for word, rest in final if word == "LABEL"]
    assert dict(pair.split("=", 1) for pair in shlex.split(labels)) == {
        VERSION_LABEL: "${ROBOT_VERSION}",
        JAR_SHA256_LABEL: "${ROBOT_SHA256}",
    }
    assert ("COPY", "--from=download /robot.jar /robot.jar") in final  # the jar the download stage checked


def test_the_default_image_is_named_after_the_robot_version_of_the_dockerfile() -> None:
    assert engine.RobotRequest(Path("a.ttl"), "DL").image == f"ontolint-robot:{_build_arguments()['ROBOT_VERSION']}"


# --- reading the image ------------------------------------------------------------------------------------------


def _answer(monkeypatch: pytest.MonkeyPatch, *answers: Any) -> list[tuple[list[str], dict[str, Any]]]:
    """Replace ``subprocess.run``: each call gets the next answer (a CompletedProcess or an exception to raise)."""
    calls: list[tuple[list[str], dict[str, Any]]] = []
    queue = list(answers)

    def fake(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append((command, kwargs))
        answer = queue.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer if isinstance(answer, subprocess.CompletedProcess) else answer(command)

    monkeypatch.setattr(robot.subprocess, "run", fake)
    return calls


def _done(stdout: str, returncode: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], returncode, stdout, "")


def test_inspect_reads_the_image_id_and_the_two_labels(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _answer(monkeypatch, _done(json.dumps(LABELLED)))
    assert inspect_image("-oddly:named", 7) == ImageRecord("-oddly:named", IMAGE_ID, "1.9.11", JAR)
    # ``--`` ends the options, so a reference can never read as one; Docker gets the timeout the run gets.
    assert calls == [
        (
            ["docker", "image", "inspect", "--", "-oddly:named"],
            {"capture_output": True, "text": True, "timeout": 7, "check": False},
        )
    ]


@pytest.mark.parametrize(
    "described",
    [
        [{"Id": IMAGE_ID, "Config": {"User": "nonroot"}}],  # Docker 29 leaves out Labels when there are none
        [{"Id": IMAGE_ID, "Config": {"Labels": None}}],
        [{"Id": IMAGE_ID, "Config": {"Labels": {VERSION_LABEL: "", JAR_SHA256_LABEL: 1}}}],
        [{"Id": IMAGE_ID}],
    ],
    ids=["no-labels-key", "null-labels", "empty-or-not-text", "no-config"],
)
def test_a_label_the_image_does_not_carry_is_unknown(monkeypatch: pytest.MonkeyPatch, described: Any) -> None:
    _answer(monkeypatch, _done(json.dumps(described)))
    assert inspect_image("img", 5) == ImageRecord("img", IMAGE_ID, UNKNOWN, UNKNOWN)


@pytest.mark.parametrize(
    "answer",
    [
        _done("[]\n", 1),  # what Docker 29 prints for a missing image, with ``No such image`` on stderr
        _done(json.dumps(LABELLED), 1),  # a failed inspection is not read, whatever it printed
        _done("not json"),
        _done(""),
        _done(json.dumps(LABELLED * 2)),  # one reference, one image: two are not a description of it
        _done(json.dumps({"Id": IMAGE_ID})),
        _done(json.dumps([["nested"]])),
        subprocess.TimeoutExpired(["docker"], 5),
        FileNotFoundError("docker"),
        PermissionError("docker"),
    ],
    ids=[
        "missing",
        "non-zero",
        "not-json",
        "empty",
        "two",
        "not-a-list",
        "not-an-object",
        "timeout",
        "no-docker",
        "denied",
    ],
)
def test_a_failed_inspection_is_unknown_and_never_raises(monkeypatch: pytest.MonkeyPatch, answer: Any) -> None:
    _answer(monkeypatch, answer)
    assert inspect_image("img", 5) == ImageRecord("img")
    assert ImageRecord("img").to_dict() == {
        "reference": "img",
        "id": UNKNOWN,
        "robot_version": UNKNOWN,
        "robot_jar_sha256": UNKNOWN,
    }


# --- the engine: a record, never a verdict ----------------------------------------------------------------------


def _ontology(tmp_path: Path) -> Path:
    path = tmp_path / "a.ttl"
    path.write_text(TTL, encoding="utf-8")
    return path


def _execute(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: engine.RobotRequest) -> tuple[Any, ...]:
    monkeypatch.setattr(engine.shutil, "which", lambda _name: "/usr/bin/docker")
    result = Linter(_graph(tmp_path)).execute(["SEM001"], robot=request)
    return result.executions, result.findings


def _graph(tmp_path: Path) -> Graph:
    return Graph().parse(_ontology(tmp_path), format="turtle")


DL_REPORT = (
    "OWL 2 DL Profile Report: Ontology and imports closure NOT in profile. The following violations are present:\n"
    "Use of undeclared class: <http://e/C> [SubClassOf(<http://e/A> <http://e/C>)]\n"
)


def _profile_run(returncode: int, report: str = "") -> Any:
    def run(command: list[str]) -> subprocess.CompletedProcess[str]:
        assert command[:2] == ["docker", "run"]
        return subprocess.CompletedProcess(command, returncode, "", report)

    return run


def test_an_executed_sem001_records_the_image_it_ran_in_after_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _answer(monkeypatch, _profile_run(1, DL_REPORT), _done(json.dumps(LABELLED)))
    (execution,), findings = _execute(tmp_path, monkeypatch, engine.RobotRequest(tmp_path / "a.ttl", "DL", "img", 9))
    assert execution == RuleExecution(
        "SEM001", ExecutionStatus.EXECUTED, image=ImageRecord("img", IMAGE_ID, "1.9.11", JAR)
    )
    assert [f.rule for f in findings] == ["SEM001"]
    # Read after the run: a run that pulled the image can be described, and the record is of what ran.
    assert [command[:3] for command, _kwargs in calls] == [["docker", "run", "--rm"], ["docker", "image", "inspect"]]


@pytest.mark.parametrize("returncode", [0, 1])
def test_a_failed_inspection_changes_neither_the_status_nor_the_findings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, returncode: int
) -> None:
    _answer(monkeypatch, _profile_run(returncode, DL_REPORT), subprocess.TimeoutExpired(["docker"], 9))
    (execution,), findings = _execute(tmp_path, monkeypatch, engine.RobotRequest(tmp_path / "a.ttl", "DL", "img", 9))
    assert (execution.status, execution.image) == (ExecutionStatus.EXECUTED, ImageRecord("img"))
    assert len(findings) == returncode


def test_an_inspector_that_raises_still_leaves_the_verdict_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_image: str, _timeout: int) -> ImageRecord:
        raise RuntimeError("a caller's own inspector")

    _answer(monkeypatch, _profile_run(1, DL_REPORT))
    request = engine.RobotRequest(tmp_path / "a.ttl", "DL", "img", 9, broken)
    (execution,), findings = _execute(tmp_path, monkeypatch, request)
    assert (execution.status, execution.image, len(findings)) == (ExecutionStatus.EXECUTED, ImageRecord("img"), 1)


def test_a_failed_sem001_records_no_image(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No verdict, nothing to attribute: the rule did not say what ran, and the run may never have started."""
    calls = _answer(monkeypatch, _profile_run(125, ""))
    (execution,), findings = _execute(tmp_path, monkeypatch, engine.RobotRequest(tmp_path / "a.ttl", "DL", "img", 9))
    assert (execution.status, execution.image, findings) == (ExecutionStatus.FAILED, None, ())
    assert len(calls) == 1  # no inspection


# --- the command line: once per run, and in the JSON report -----------------------------------------------------


def _cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], *argv: str) -> Any:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(engine.shutil, "which", lambda _name: "/usr/bin/docker")
    code = main(list(argv))
    return code, capsys.readouterr().out


def test_one_inspection_serves_every_file_of_a_run_and_each_report_records_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("a.ttl", "b.ttl"):
        (tmp_path / name).write_text(TTL, encoding="utf-8")
    calls = _answer(monkeypatch, _profile_run(0), _done(json.dumps(LABELLED)), _profile_run(0))
    argv = ("a.ttl", "b.ttl", "--select", "SEM001", "--owl-profile", "DL", "--robot-image", "img:1", "--format", "json")
    code, out = _cli(tmp_path, monkeypatch, capsys, *argv)
    assert code == 0
    assert [command[1] for command, _kwargs in calls] == ["run", "image", "run"]
    report = json.loads(out)
    expected = {"reference": "img:1", "id": IMAGE_ID, "robot_version": "1.9.11", "robot_jar_sha256": JAR}
    assert [file["executions"] for file in report["files"]] == [
        [{"rule": "SEM001", "status": "executed", "detail": "", "image": expected}]
    ] * 2
    schema = json.loads(resources.files("ontolint").joinpath("schemas", "lint-report.v1.schema.json").read_text())
    validator_for(schema)(schema).validate(report)
    # A new run reads the image again: the cache is the run's, not the process's.
    _answer(monkeypatch, _profile_run(0), _done("[]", 1))
    _code, out = _cli(tmp_path, monkeypatch, capsys, "a.ttl", *argv[2:])
    assert json.loads(out)["files"][0]["executions"][0]["image"]["id"] == UNKNOWN


def test_the_schema_refuses_an_image_without_one_of_its_four_keys() -> None:
    schema = json.loads(resources.files("ontolint").joinpath("schemas", "lint-report.v1.schema.json").read_text())
    image = {"$schema": schema["$schema"], "$ref": "#/$defs/image", "$defs": schema["$defs"]}
    check = validator_for(schema)(image)
    record = ImageRecord("x").to_dict()
    assert check.is_valid(record)
    for key in record:
        assert not check.is_valid({k: v for k, v in record.items() if k != key}), key
    assert not check.is_valid({**record, "id": None})


@pytest.mark.parametrize("returncode", [0, 1])
def test_the_exit_code_is_the_same_when_the_image_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], returncode: int
) -> None:
    (tmp_path / "a.ttl").write_text(TTL, encoding="utf-8")
    argv = ("a.ttl", "--select", "SEM001", "--owl-profile", "DL")
    _answer(monkeypatch, _profile_run(returncode, DL_REPORT), _done(json.dumps(LABELLED)))
    read, _out = _cli(tmp_path, monkeypatch, capsys, *argv)
    _answer(monkeypatch, _profile_run(returncode, DL_REPORT), FileNotFoundError("docker"))
    unread, _out = _cli(tmp_path, monkeypatch, capsys, *argv)
    assert read == unread == returncode


# --- the real image ---------------------------------------------------------------------------------------------

IMAGE = os.environ.get("ONTOLINT_ROBOT_IMAGE")


@pytest.mark.skipif(not IMAGE or shutil.which("docker") is None, reason="set ONTOLINT_ROBOT_IMAGE to a ROBOT image")
def test_the_robot_image_carries_the_labels_of_its_build_arguments() -> None:
    """The image built from the Dockerfile says what the Dockerfile checked: the labels reached it."""
    assert IMAGE is not None
    record = inspect_image(IMAGE, 60)
    arguments = _build_arguments()
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", record.id)
    assert (record.robot_version, record.robot_jar_sha256) == (arguments["ROBOT_VERSION"], arguments["ROBOT_SHA256"])
