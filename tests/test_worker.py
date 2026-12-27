"""The bounded worker (:mod:`ontolint.worker`): lifecycle, budget, replies and the JSON graph codec.

The tasks are stubs, so these cases prove the lifecycle for any task (the parse, the SHACL validation and a
future SPARQL query); ``test_parse_budget.py`` and ``test_validation_budget.py`` check how each caller maps it.
"""

# ruff: noqa: PLR2004, SLF001

from __future__ import annotations

import io
import json
import multiprocessing
import os
import sys
import time
from collections.abc import Iterator
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from multiprocessing.process import BaseProcess

import pytest
from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import XSD

from ontolint import worker
from ontolint.worker import WorkerFailed, WorkerGone, WorkerTimeout, run_bounded

GENEROUS = 120.0


@dataclass(frozen=True)
class EchoTask:
    """Answers with what it was given."""

    text: str

    def prepare(self) -> None:
        pass

    def run(self) -> bytes:
        return json.dumps({"echo": self.text}).encode()


@dataclass(frozen=True)
class HangTask:
    """Stand-in for an endless computation: ready, then never answers."""

    def prepare(self) -> None:
        pass

    def run(self) -> bytes:
        time.sleep(600)
        return b"{}"  # pragma: no cover - killed first


@dataclass(frozen=True)
class ExitTask:
    """Exits with ``code`` after ready (``before_ready``: while preparing)."""

    code: int
    before_ready: bool = False

    def prepare(self) -> None:
        if self.before_ready:
            os._exit(self.code)

    def run(self) -> bytes:
        os._exit(self.code)


@dataclass(frozen=True)
class SlowStartTask:
    """Never becomes ready."""

    def prepare(self) -> None:
        time.sleep(600)

    def run(self) -> bytes:  # pragma: no cover - never reached
        return b"{}"


@dataclass(frozen=True)
class RaiseTask:
    """Raises ``ValueError("bad input")``, or ``KeyboardInterrupt`` with ``interrupt``."""

    interrupt: bool = False

    def prepare(self) -> None:
        pass

    def run(self) -> bytes:
        if self.interrupt:
            raise KeyboardInterrupt
        raise ValueError("bad input")


@dataclass(frozen=True)
class RawTask:
    """Answers with ``raw`` as is."""

    raw: bytes

    def prepare(self) -> None:
        pass

    def run(self) -> bytes:
        return self.raw


class Pipe:
    """The worker's end of the pipe, in this process."""

    def __init__(self) -> None:
        self.sent: list[bytes] = []
        self.closed = False

    def send_bytes(self, data: bytes) -> None:
        self.sent.append(data)

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def started_pids(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[int]]:
    """Record the pid of every worker process started, to check afterwards that none survives.

    It watches the process boundary (``Process.start``), not the worker's own stop (#429).  At the end it checks
    that the handle of each was released (``Process.close``, after which ``is_alive`` raises ``ValueError``): the
    worker was stopped and reaped, not only gone.
    """
    started: list[BaseProcess] = []
    pids: list[int] = []
    real_start = BaseProcess.start

    def recording_start(process: BaseProcess) -> None:
        real_start(process)
        started.append(process)
        assert process.pid is not None  # a started process has one
        pids.append(process.pid)

    monkeypatch.setattr(BaseProcess, "start", recording_start)
    yield pids
    for process in started:
        with pytest.raises(ValueError, match="closed"):
            process.is_alive()


def pid_exists(pid: int) -> bool:
    if sys.platform == "win32":  # pragma: no cover - os.kill(pid, 0) means CTRL_C_EVENT there
        return any(child.pid == pid for child in multiprocessing.active_children())
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


# --- the lifecycle, in a real worker process ----------------------------------------------------------------------


def test_a_task_answers_with_its_json_object(started_pids: list[int]) -> None:
    assert run_bounded(EchoTask("héllo"), GENEROUS, name="echo") == {"echo": "héllo"}
    (pid,) = started_pids
    assert not pid_exists(pid)
    assert multiprocessing.active_children() == []


def test_a_hanging_task_is_killed_at_the_budget_and_leaves_no_process(started_pids: list[int]) -> None:
    started = time.monotonic()
    with pytest.raises(WorkerTimeout, match=r"^the x worker did not answer within 0\.3 seconds$"):
        run_bounded(HangTask(), 0.3, name="x")
    assert time.monotonic() - started < 60
    (pid,) = started_pids
    assert not pid_exists(pid)
    assert multiprocessing.active_children() == []


def test_a_task_that_dies_after_ready_is_gone_with_its_exit_code(started_pids: list[int]) -> None:
    with pytest.raises(WorkerGone) as info:
        run_bounded(ExitTask(3), GENEROUS, name="validation")
    assert str(info.value) == "the validation worker exited without a result (exit code 3)"
    assert not pid_exists(started_pids[0])


def test_a_task_that_dies_before_ready_did_not_start() -> None:
    with pytest.raises(WorkerGone) as info:
        run_bounded(ExitTask(1, before_ready=True), GENEROUS, name="validation")
    assert str(info.value) == "the validation worker did not start"


def test_slow_start_is_not_counted_against_the_budget_but_has_its_own_limit(
    monkeypatch: pytest.MonkeyPatch, started_pids: list[int]
) -> None:
    monkeypatch.setattr(worker, "WORKER_START_TIMEOUT", 0.3)
    with pytest.raises(WorkerGone, match=r"^the x worker did not start$"):
        run_bounded(SlowStartTask(), GENEROUS, name="x")
    assert not pid_exists(started_pids[0])


def test_a_task_that_raises_is_a_worker_failure_naming_the_exception() -> None:
    with pytest.raises(WorkerFailed) as info:
        run_bounded(RaiseTask(), GENEROUS, name="x")
    assert (info.value.cause_type, info.value.detail) == ("ValueError", "bad input")
    assert str(info.value) == "ValueError: bad input"


@pytest.mark.parametrize("raw", [b"not json", b"[1, 2]", b'"text"'])
def test_a_reply_that_is_not_a_json_object_is_gone(raw: bytes) -> None:
    with pytest.raises(WorkerGone, match=r"^the x worker sent a reply that is not a JSON object$"):
        run_bounded(RawTask(raw), GENEROUS, name="x")


@pytest.mark.parametrize(
    "error",
    [["ValueError", "bad input"], ["ValueError", "bad input", "true"], ["ValueError", "bad input", False, 1], "boom"],
)
def test_an_error_reply_of_another_shape_is_a_broken_worker(error: object) -> None:
    """Not an unpacking error of the parent's, nor a timeout read from a truthy value that is not ``true``."""
    raw = json.dumps({"worker_error": error}).encode()
    with pytest.raises(WorkerGone, match=r"^the x worker sent an error that is not \[type, detail, timed out\]$"):
        run_bounded(RawTask(raw), GENEROUS, name="x")


@pytest.mark.parametrize("timed_out", [True, False])
def test_an_error_reply_carries_the_worker_s_timeout_flag(timed_out: bool) -> None:
    raw = json.dumps({"worker_error": ["Halted", "gave up", timed_out]}).encode()
    with pytest.raises(WorkerFailed) as info:
        run_bounded(RawTask(raw), GENEROUS, name="x")
    assert (info.value.cause_type, info.value.detail, info.value.timed_out) == ("Halted", "gave up", timed_out)


# --- the worker's entry point, in this process --------------------------------------------------------------------


def test_worker_main_prepares_then_announces_ready_then_answers_once() -> None:
    pipe = Pipe()
    worker._worker_main(pipe, EchoTask("a"))
    assert pipe.sent == [b"ready", b'{"echo": "a"}']
    assert pipe.closed


def test_worker_main_always_answers_even_on_an_interrupt() -> None:
    pipe = Pipe()
    worker._worker_main(pipe, RaiseTask(interrupt=True))
    assert pipe.sent[0] == b"ready"
    assert json.loads(pipe.sent[1]) == {"worker_error": ["KeyboardInterrupt", "", False]}
    pipe = Pipe()
    worker._worker_main(pipe, RaiseTask())
    assert json.loads(pipe.sent[1]) == {"worker_error": ["ValueError", "bad input", False]}


@dataclass(frozen=True)
class NoisyTask:
    """Writes a credentialed IRI to stderr, as rdflib's warnings about a term do, then answers."""

    def prepare(self) -> None:
        pass

    def run(self) -> bytes:
        print("https://alice:WorkerSecret@example.test/x does not look like a valid URI", file=sys.stderr)
        return b"{}"


def test_worker_main_masks_what_it_writes_to_stderr_and_restores_it(capsys: pytest.CaptureFixture[str]) -> None:
    stderr = sys.stderr
    worker._worker_main(Pipe(), NoisyTask())
    assert sys.stderr is stderr
    assert capsys.readouterr().err == "https://****@example.test/x does not look like a valid URI\n"


def test_worker_main_without_stderr_drops_the_warning_and_still_answers(
    monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture[bytes]
) -> None:
    normal = Pipe()
    worker._worker_main(normal, NoisyTask())
    captured = capsysbinary.readouterr()
    assert captured.err and captured.out == b""

    pipe = Pipe()
    monkeypatch.setattr(sys, "stderr", None)
    worker._worker_main(pipe, NoisyTask())
    assert sys.stderr is None
    assert capsysbinary.readouterr().out == captured.out
    assert pipe.sent == normal.sent == [b"ready", b"{}"]
    assert pipe.closed


def test_worker_restores_stderr_even_if_the_last_write_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    class PartialLine(EchoTask):
        def prepare(self) -> None:
            sys.stderr.write("a line held until the worker exits")

    stderr = io.StringIO()
    stderr.close()
    monkeypatch.setattr(sys, "stderr", stderr)
    with pytest.raises(ValueError, match="closed file"):
        worker._worker_main(Pipe(), PartialLine("x"))
    assert sys.stderr is stderr


def _run_without_output_descriptors() -> None:
    """Close the descriptors only in a fresh interpreter, leaving pytest's streams alone."""
    with redirect_stdout(None), redirect_stderr(None):
        os.close(1)
        os.close(2)
        assert run_bounded(NoisyTask(), GENEROUS, name="noisy") == {}
        # A caller's replacement stderr is still usable even when the reply pipe owns fd 2.
        receiver, sender = multiprocessing.Pipe(duplex=False)
        with receiver, sender, redirect_stderr(io.StringIO()) as captured:
            assert sender.fileno() == 2
            worker._worker_main(sender, NoisyTask())
            assert "https://****@example.test/x" in captured.getvalue()


@pytest.mark.skipif(os.name != "posix", reason="a POSIX pipe can reuse file descriptors 1 and 2")
def test_a_spawned_worker_without_stdout_or_stderr_keeps_warnings_out_of_the_reply() -> None:
    process = multiprocessing.get_context("spawn").Process(target=_run_without_output_descriptors)
    process.start()
    try:
        process.join(GENEROUS)
        assert process.exitcode == 0
    finally:
        worker._stop(process)


class FakeProcess:
    """A worker as the OS shows it: ``terminate`` ends it unless it ignores SIGTERM, ``kill`` always does."""

    def __init__(self, survives_terminate: bool) -> None:
        self.survives_terminate = survives_terminate
        self.alive = True
        self.killed = False
        self.reaped = False
        self.closed = False
        self.signalled_a_dead_worker = False  # a signal to an exited worker may reach a process that reused its pid

    def is_alive(self) -> bool:
        return self.alive

    def terminate(self) -> None:
        self.signalled_a_dead_worker |= not self.alive
        self.alive = self.survives_terminate

    def kill(self) -> None:
        self.signalled_a_dead_worker |= not self.alive
        self.killed = True
        self.alive = False

    def join(self, timeout: float | None = None) -> None:
        self.reaped = self.reaped or (timeout is None and not self.alive)

    def close(self) -> None:
        assert not self.alive, "a worker must be dead before its handle is released"
        self.closed = True


@pytest.mark.parametrize(
    ("survives_terminate", "already_gone", "needs_kill"),
    [(False, False, False), (True, False, True), (False, True, False)],
    ids=["ends on terminate", "ignores terminate", "already gone"],
)
def test_stop_always_leaves_a_dead_reaped_worker_and_kills_only_one_that_survives(
    survives_terminate: bool, already_gone: bool, needs_kill: bool
) -> None:
    process = FakeProcess(survives_terminate)
    process.alive = not already_gone
    worker._stop(process)
    assert (process.alive, process.reaped, process.closed) == (False, True, True)
    assert process.killed is needs_kill
    assert not process.signalled_a_dead_worker


# --- the graph codec ----------------------------------------------------------------------------------------------


def test_graph_survives_the_wire_format_exactly() -> None:
    graph = Graph()
    graph.bind("ex", "http://e/")
    node = BNode("keepme")
    graph.add((URIRef("http://e/a"), URIRef("http://e/p"), node))
    graph.add((node, URIRef("http://e/q"), Literal("hola", lang="es")))
    graph.add((node, URIRef("http://e/q"), Literal("abc", datatype=XSD.integer)))  # ill-typed, kept verbatim
    graph.add((node, URIRef("http://e/q"), Literal("007", datatype=XSD.integer)))
    graph.add((node, URIRef("http://e/q"), Literal("plain")))
    decoded = worker.decode_graph(json.loads(worker.encode_graph(graph)))
    assert set(decoded) == set(graph)
    assert {str(t.datatype) for _, _, t in decoded if isinstance(t, Literal) and t.datatype} == {str(XSD.integer)}
    assert Literal("007", datatype=XSD.integer) in {o for _, _, o in decoded}
    assert dict(decoded.namespaces())["ex"] == URIRef("http://e/")


def test_decoded_triples_keep_the_payload_order() -> None:
    triples = [(URIRef(f"http://e/{n}"), URIRef("http://e/p"), Literal(n)) for n in "cab"]
    graph = Graph()
    for triple in triples:
        graph.add(triple)
    payload = worker.graph_document(graph, triples)
    decoded, order = worker.decode_graph_document(json.loads(json.dumps(payload)))
    assert order == triples
    assert set(decoded) == set(triples)
