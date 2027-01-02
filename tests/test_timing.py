"""Opt-in ``--timing`` (issue #174): ``timing`` in JSON, ``ontolintTiming`` in SARIF, a footer in text.

What is measured: ``load_ms`` is the time spent reading the inputs (ontologies, shapes graph, pattern library);
``units_ms`` is the time of each unit that ran rules (a rule module for the graph rules, one adapter per adapter
rule), failed or not; ``rules_ms`` gives each rule that ran the time of its unit (rules of one module share it: do
not add them up); ``total_ms`` is the wall time from the start of loading to the end of the last rule, writing the
report and comparing the baselines and the quality excluded; it is at least ``load_ms`` plus the sum of ``units_ms``,
not equal to it.  All integers, milliseconds, rounded to the nearest.  The flag is off by default and the output
without it is byte for byte what it was; the timing is in no baseline, fingerprint, quality snapshot, DQV file or
Markdown summary; where no report of the run would hold it (Markdown only, ``--compare-quality``), the flag is a
usage error (#536).  The clock is a parameter (``main(argv, clock=...)``), so these tests are deterministic.
"""

from __future__ import annotations

import contextlib
import io
import json
from collections.abc import Callable
from importlib import resources
from pathlib import Path
from typing import Any

import pytest
from engine_seam import use_family_runner
from jsonschema.validators import validator_for
from test_differential import FIXTURES

from ontolint import cli, engine
from ontolint.cli import main
from ontolint.timing import Recorder

ROOT = Path(__file__).parent.parent
SCHEMA = json.loads(
    (resources.files("ontolint") / "schemas" / "lint-report.v1.schema.json").read_text(encoding="utf-8")
)
LINT = ["kitchen_sink.ttl", "--format", "json", "--fail-on", "never"]


class FakeClock:
    """A clock that advances by one millisecond per reading, so every duration is a count of readings."""

    def __init__(self, step: float = 0.001) -> None:
        self.calls = 0
        self.step = step

    def __call__(self) -> float:
        self.calls += 1
        return self.calls * self.step


def _run(argv: list[str], monkeypatch: pytest.MonkeyPatch, clock: Callable[[], float] | None = None) -> tuple[int, str]:
    monkeypatch.chdir(FIXTURES)
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = main(argv, clock=clock) if clock is not None else main(argv)
    return code, out.getvalue()


def _json(argv: list[str], monkeypatch: pytest.MonkeyPatch, clock: Callable[[], float] | None = None) -> dict[str, Any]:
    return json.loads(_run(argv, monkeypatch, clock)[1])


# --- the flag is off by default ---


def test_without_the_flag_there_is_no_timing_anywhere(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "timing" not in _json(LINT, monkeypatch)
    sarif = _json(["kitchen_sink.ttl", "--format", "sarif", "--fail-on", "never"], monkeypatch)
    assert "ontolintTiming" not in sarif["runs"][0]["invocations"][0]["properties"]
    assert "Timing:" not in _run(["kitchen_sink.ttl", "--fail-on", "never"], monkeypatch)[1]


def test_the_flag_is_in_the_help_and_the_reports_guide() -> None:
    assert "--timing" in (ROOT / "docs" / "reports.md").read_text(encoding="utf-8")
    help_text = io.StringIO()
    with contextlib.redirect_stdout(help_text), pytest.raises(SystemExit):
        main(["--help"])
    assert "--timing" in help_text.getvalue()


# --- the keys ---


def test_with_the_flag_the_json_report_has_a_timing_object_that_validates(monkeypatch: pytest.MonkeyPatch) -> None:
    document = _json([*LINT, "--timing"], monkeypatch, FakeClock())
    timing = document["timing"]
    assert set(timing) == {"total_ms", "load_ms", "units_ms", "rules_ms"}
    assert all(isinstance(timing[key], int) and timing[key] >= 0 for key in ("total_ms", "load_ms"))
    assert timing["units_ms"] and timing["rules_ms"]
    validator_for(SCHEMA)(SCHEMA).validate(document)


def test_a_fake_clock_gives_the_same_values_every_run_and_they_nest(monkeypatch: pytest.MonkeyPatch) -> None:
    document = _json([*LINT, "--timing"], monkeypatch, FakeClock())
    assert _json([*LINT, "--timing"], monkeypatch, FakeClock())["timing"] == document["timing"]
    timing = document["timing"]
    assert timing["load_ms"] >= 1
    assert all(ms >= 1 for ms in timing["units_ms"].values())  # a unit is read twice, 1 ms apart at least
    assert set(timing["rules_ms"].values()) <= set(timing["units_ms"].values())
    # the total covers the loading and the units, and also what runs between them: at least their sum, not equal to it
    assert timing["total_ms"] >= timing["load_ms"] + sum(timing["units_ms"].values())


def test_the_total_ends_with_the_last_rule_and_not_after_the_baseline_and_quality_comparison(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FakeClock()
    plain = _json([*LINT, "--timing"], monkeypatch, FakeClock())["timing"]["total_ms"]

    original = cli._apply_baselines

    def slow(*args: Any, **kwargs: Any) -> Any:
        for _ in range(50):
            clock()  # the baseline comparison takes fifty readings of the clock
        return original(*args, **kwargs)

    monkeypatch.setattr(cli, "_apply_baselines", slow)
    assert _json([*LINT, "--timing"], monkeypatch, clock)["timing"]["total_ms"] == plain


def test_a_rule_that_ran_has_the_time_of_its_unit_and_a_rule_that_did_not_run_has_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = _json([*LINT, "--timing", "--select", "OWL001,OWL002,SHACL001"], monkeypatch, FakeClock())
    timing = document["timing"]
    assert timing["rules_ms"]["OWL001"] == timing["rules_ms"]["OWL002"] == timing["units_ms"]["owl"]
    assert "SHACL001" not in timing["rules_ms"]  # no shapes graph: skipped, never zero
    assert "LEX001" not in timing["rules_ms"]  # not selected


def test_recorder_rounds_to_the_nearest_millisecond_and_adds_a_unit_that_runs_twice() -> None:
    readings = iter([0.0, 0.0, 0.0004, 0.0004, 0.0006, 0.0006, 0.0011, 0.01])
    recorder = Recorder(lambda: next(readings))
    with recorder.load():
        pass  # 0.0 -> 0.0004: 0 ms
    with recorder.unit("owl", ["OWL001"]):
        pass  # 0.0004 -> 0.0006: 0.2 ms
    with recorder.unit("owl", ["OWL002"]):
        pass  # 0.0006 -> 0.0011: 0.5 ms; the unit totals 0.7 ms
    timing = recorder.finish()
    assert (timing.load_ms, timing.units_ms, timing.rules_ms, timing.total_ms) == (
        0,
        {"owl": 1},
        {"OWL001": 1, "OWL002": 1},
        10,
    )


# --- nothing else changes ---


def _without_timing(document: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in document.items() if key != "timing"}


def test_two_runs_differ_only_in_the_timing_subtree(monkeypatch: pytest.MonkeyPatch) -> None:
    plain = _json(LINT, monkeypatch)
    timed = _json([*LINT, "--timing"], monkeypatch)
    again = _json([*LINT, "--timing"], monkeypatch)
    assert _without_timing(timed) == plain == _without_timing(again)


def test_timing_with_a_baseline_changes_neither_findings_nor_exit_status(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    baseline = tmp_path / "baseline.json"
    monkeypatch.chdir(FIXTURES)
    assert main(["populated.ttl", "--write-baseline", str(baseline), "--fail-on", "never"]) == 0
    argv = ["kitchen_sink.ttl", "--format", "json", "--baseline", str(baseline), "--fail-on", "error"]
    code_plain, out_plain = _run(argv, monkeypatch)
    code_timed, out_timed = _run([*argv, "--timing"], monkeypatch)
    assert code_plain == code_timed
    assert _without_timing(json.loads(out_timed)) == json.loads(out_plain)


@pytest.mark.parametrize(
    "extra",
    [
        ["--also-write", "markdown={out}"],
        ["--write-baseline", "{out}"],
        ["--write-quality-snapshot", "{out}"],
        ["--write-dqv", "{out}"],
    ],
    ids=["markdown", "baseline", "quality-snapshot", "dqv"],
)
def test_the_timing_is_in_no_baseline_snapshot_dqv_or_markdown_file(
    extra: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def written(timing: bool) -> str:
        out = tmp_path / f"out{int(timing)}"
        argv = [
            "clean.ttl",
            "--fail-on",
            "never",
            *(a.replace("{out}", str(out)) for a in extra),
            *(["--timing"] if timing else []),
        ]
        _run(argv, monkeypatch)
        return out.read_text(encoding="utf-8")

    plain, timed = written(False), written(True)
    assert plain
    assert plain == timed


# --- a --timing that no report holds is refused (#536, after the warning of 0.21.0, #267) ---

NO_REPORT_HOLDS_IT = "--timing requires --format text, json or sarif (or --also-write text, json or sarif=FILE)"
USAGE = 2
COMPARISON = "--timing belongs to a lint run, not to --compare-quality"


def _streams(argv: list[str], monkeypatch: pytest.MonkeyPatch) -> tuple[int, str, str]:
    """Exit status, stdout and stderr of one run in the fixtures directory."""
    monkeypatch.chdir(FIXTURES)
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv, clock=FakeClock())
    return code, out.getvalue(), err.getvalue()


def _snapshots(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    paths = [str(tmp_path / "old.json"), str(tmp_path / "new.json")]
    for name, path in zip(("clean.ttl", "kitchen_sink.ttl"), paths, strict=True):
        assert _streams([name, "--fail-on", "never", "--write-quality-snapshot", path], monkeypatch)[0] == 0
    return paths


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["clean.ttl", "--format", "markdown"], NO_REPORT_HOLDS_IT),
        (["clean.ttl", "--format", "markdown", "--output", "{dir}/written"], NO_REPORT_HOLDS_IT),
        (["clean.ttl", "--format", "markdown", "--also-write", "markdown={dir}/written"], NO_REPORT_HOLDS_IT),
        (["clean.ttl", "--format", "markdown", "--write-baseline", "{dir}/written"], NO_REPORT_HOLDS_IT),
        (["--compare-quality", "{old}", "{new}"], COMPARISON),
        (["--compare-quality", "{old}", "{new}", "--format", "json", "--output", "{dir}/written"], COMPARISON),
        (["--compare-quality", "{old}", "{new}", "--format", "markdown"], COMPARISON),
    ],
    ids=[
        "markdown",
        "markdown-output",
        "markdown-twice",
        "markdown-baseline",
        "compare-quality",
        "compare-quality-json-output",
        "compare-quality-markdown",
    ],
)
def test_a_timing_no_report_holds_is_a_usage_error_and_nothing_is_run_or_written(
    argv: list[str], message: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    old, new = _snapshots(tmp_path, monkeypatch)
    argv = [a.replace("{dir}", str(tmp_path)).replace("{old}", old).replace("{new}", new) for a in argv]
    assert _streams(argv, monkeypatch)[0] == 0  # the same command line without --timing is a valid one
    written = tmp_path / "written"
    written.unlink(missing_ok=True)
    out, err = io.StringIO(), io.StringIO()
    with (
        contextlib.redirect_stdout(out),
        contextlib.redirect_stderr(err),
        pytest.raises(SystemExit) as exit_,
    ):
        main([*argv, "--timing"])
    assert exit_.value.code == USAGE
    assert out.getvalue() == ""
    assert err.getvalue().splitlines()[-1].endswith(f": error: {message}")
    assert not written.exists()


def test_a_command_that_lints_nothing_still_answers_with_the_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    """``--version`` and its like answer before the options of a run are checked, as with every other option."""
    plain = _streams(["--version", "--format", "markdown"], monkeypatch)
    assert plain[0] == 0
    assert _streams(["--version", "--format", "markdown", "--timing"], monkeypatch) == plain


def _holds_timing(fmt: str, text: str) -> bool:
    """Whether a report of format ``fmt`` holds the timing, where that format puts it."""
    if fmt == "json":
        return "timing" in json.loads(text)
    if fmt == "sarif":
        return "ontolintTiming" in json.loads(text)["runs"][0]["invocations"][0]["properties"]
    return any(line.startswith("Timing: total ") for line in text.splitlines())  # the text footer


@pytest.mark.parametrize(
    ("primary", "secondary"),
    [
        ("text", None),
        ("json", None),
        ("sarif", None),
        ("markdown", "json"),
        ("markdown", "sarif"),
        ("markdown", "text"),
        ("json", "markdown"),
    ],
    ids=["text", "json", "sarif", "markdown-beside-json", "markdown-beside-sarif", "markdown-beside-text", "json-md"],
)
def test_a_timing_some_report_holds_is_accepted_and_every_report_but_markdown_holds_it(
    primary: str, secondary: str | None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    second = tmp_path / "second"
    also = ["--also-write", f"{secondary}={second}"] if secondary else []

    def run(timing: bool) -> tuple[int, str, str, str]:
        second.unlink(missing_ok=True)
        argv = ["clean.ttl", "--fail-on", "never", "--format", primary, *also, *(["--timing"] if timing else [])]
        code, out, err = _streams(argv, monkeypatch)
        return code, out, err, second.read_text(encoding="utf-8") if secondary else ""

    plain, timed = run(False), run(True)
    assert timed[0] == 0
    assert timed[2] == plain[2]
    reports = [(primary, timed[1], plain[1]), *([(secondary, timed[3], plain[3])] if secondary else [])]
    for fmt, with_timing, without in reports:
        if fmt == "markdown":  # never holds it: byte for byte the run without --timing
            assert with_timing == without
        else:
            assert _holds_timing(fmt, with_timing), fmt
            assert not _holds_timing(fmt, without), fmt


# --- failures still have a time ---


def test_a_rule_module_that_raises_still_records_its_time(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(_ctx: object) -> None:
        raise RuntimeError("boom")

    use_family_runner(monkeypatch, "owl", boom)
    document = _json([*LINT, "--timing", "--select", "OWL001"], monkeypatch, FakeClock())
    execution = next(x for x in document["files"][0]["executions"] if x["rule"] == "OWL001")
    assert execution["status"] == "failed"
    assert document["timing"]["units_ms"]["owl"] >= 1
    assert document["timing"]["rules_ms"]["OWL001"] >= 1


def test_an_adapter_that_times_out_still_records_its_time(monkeypatch: pytest.MonkeyPatch) -> None:
    def slow(_ctx: object) -> list[object]:
        raise TimeoutError("shapes validation exceeded the time budget")

    monkeypatch.setattr(engine, "_shacl_with_background", slow)
    argv = ["clean.ttl", "--format", "json", "--fail-on", "never", "--shapes", "clean_shapes.ttl", "--timing"]
    document = _json(argv, monkeypatch, FakeClock())
    execution = next(x for x in document["files"][0]["executions"] if x["rule"] == "SHACL001")
    assert execution["status"] == "failed"
    assert document["timing"]["rules_ms"]["SHACL001"] >= 1
    assert document["timing"]["units_ms"]["adapter:SHACL001"] >= 1


# --- SARIF and text ---


def test_sarif_carries_the_timing_in_the_invocation_properties(monkeypatch: pytest.MonkeyPatch) -> None:
    sarif = _json(["kitchen_sink.ttl", "--format", "sarif", "--fail-on", "never", "--timing"], monkeypatch, FakeClock())
    properties = sarif["runs"][0]["invocations"][0]["properties"]
    assert set(properties["ontolintTiming"]) == {"total_ms", "load_ms", "units_ms", "rules_ms"}
    assert properties["executionSummary"]  # the existing property is untouched


def test_the_text_report_ends_with_a_timing_footer(monkeypatch: pytest.MonkeyPatch) -> None:
    text = _run(["kitchen_sink.ttl", "--fail-on", "never", "--timing"], monkeypatch, FakeClock())[1]
    footer = text.rstrip("\n").splitlines()[-1]
    assert footer.startswith("Timing: total ") and " ms; load " in footer and "slowest: " in footer
