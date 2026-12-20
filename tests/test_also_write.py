"""``--also-write FORMAT=FILE``: a second report from the same run (issue #189).

The Action lints the same files twice, once for the Markdown summary and once for SARIF, and keeps the worse exit
status.  A secondary file renders the report object the primary output renders: the same findings, the same baseline
and the same exit status, from one run.
"""

# ruff: noqa: PLR2004

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from ontolint import cli
from ontolint.cli import FORMATS, main

FIXTURES = Path(__file__).parent / "fixtures"
KITCHEN = str(FIXTURES / "kitchen_sink.ttl")
CLEAN = str(FIXTURES / "clean.ttl")
BROKEN = str(FIXTURES / "broken.ttl")
TOOL_FAILURE = 2


def _run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = main(list(argv))
    out, err = capsys.readouterr()
    return code, out, err


@pytest.fixture(scope="module")
def separate_renders(tmp_path_factory: pytest.TempPathFactory) -> dict[str, str]:
    """What a run of its own writes with ``--output``, per format: the text a secondary file must equal."""
    directory = tmp_path_factory.mktemp("separate")
    renders = {}
    for fmt in FORMATS:
        target = directory / f"report.{fmt}"
        main([KITCHEN, "--format", fmt, "--output", str(target)])
        renders[fmt] = target.read_text(encoding="utf-8")
    return renders


@pytest.mark.parametrize("secondary", FORMATS)
@pytest.mark.parametrize("primary", FORMATS)
def test_a_secondary_file_equals_the_primary_render_of_a_separate_run(
    primary: str, secondary: str, separate_renders: dict[str, str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    second = tmp_path / "second.out"

    code, out, _ = _run(capsys, KITCHEN, "--format", primary, "--also-write", f"{secondary}={second}")

    assert code == 1
    assert second.read_text(encoding="utf-8") == separate_renders[secondary]
    assert out == separate_renders[primary], "the primary report on stdout is what it was"


def test_several_secondary_files_are_written_from_the_one_run(
    separate_renders: dict[str, str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    md, sarif = tmp_path / "s.md", tmp_path / "s.sarif"

    code, _, _ = _run(
        capsys, KITCHEN, "--format", "json", "--also-write", f"markdown={md}", "--also-write", f"sarif={sarif}"
    )

    assert code == 1
    assert md.read_text(encoding="utf-8") == separate_renders["markdown"]
    assert sarif.read_text(encoding="utf-8") == separate_renders["sarif"]


# --- the exit status comes from the one run -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "files",
    [[CLEAN], [KITCHEN], [KITCHEN, CLEAN], [CLEAN, BROKEN], [BROKEN]],
    ids=["clean", "findings", "two files", "one broken", "broken"],
)
def test_the_option_does_not_change_the_exit_status(
    files: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    without, _, _ = _run(capsys, *files, "--format", "sarif")

    with_it, _, _ = _run(capsys, *files, "--format", "sarif", "--also-write", f"markdown={tmp_path / 'm.md'}")

    assert with_it == without


def test_the_secondary_report_carries_the_exit_status_the_primary_one_does(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    both = tmp_path / "both.sarif"
    alone = tmp_path / "alone.sarif"

    _run(capsys, KITCHEN, "--format", "markdown", "--also-write", f"sarif={both}")
    _run(capsys, KITCHEN, "--format", "sarif", "--output", str(alone))

    assert both.read_text(encoding="utf-8") == alone.read_text(encoding="utf-8")
    assert '"exitCode": 1' in both.read_text(encoding="utf-8")


def test_a_fail_on_that_turns_findings_into_a_pass_is_the_same_for_both_reports(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    second = tmp_path / "second.sarif"

    code, _, _ = _run(capsys, KITCHEN, "--format", "markdown", "--fail-on", "never", "--also-write", f"sarif={second}")

    assert code == 0
    assert '"exitCode": 0' in second.read_text(encoding="utf-8")


# --- the baseline applies to both ----------------------------------------------------------------------------------


def test_with_a_baseline_both_reports_show_the_findings_after_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    baseline = tmp_path / "baseline.json"
    _run(capsys, KITCHEN, "--write-baseline", str(baseline))
    separate_md = tmp_path / "separate.md"
    _run(capsys, KITCHEN, "--baseline", str(baseline), "--format", "markdown", "--output", str(separate_md))
    separate_sarif = tmp_path / "separate.sarif"
    _run(capsys, KITCHEN, "--baseline", str(baseline), "--format", "sarif", "--output", str(separate_sarif))
    second = tmp_path / "second.md"
    primary = tmp_path / "primary.sarif"

    code, _, _ = _run(
        capsys,
        KITCHEN,
        "--baseline",
        str(baseline),
        "--format",
        "sarif",
        "--output",
        str(primary),
        "--also-write",
        f"markdown={second}",
    )

    assert code == 0, "everything is in the baseline"
    assert second.read_text(encoding="utf-8") == separate_md.read_text(encoding="utf-8")
    assert primary.read_text(encoding="utf-8") == separate_sarif.read_text(encoding="utf-8")
    assert '"results": []' in primary.read_text(encoding="utf-8")


# --- what is refused ----------------------------------------------------------------------------------------------


def test_a_secondary_path_equal_to_output_is_refused_and_nothing_is_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "same.out"

    with pytest.raises(SystemExit) as stop:
        main([KITCHEN, "--output", str(target), "--also-write", f"markdown={target}"])

    assert stop.value.code == TOOL_FAILURE
    assert "must differ" in capsys.readouterr().err
    assert not target.exists()


def test_two_secondary_files_with_one_path_are_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = tmp_path / "same.out"

    with pytest.raises(SystemExit) as stop:
        main([KITCHEN, "--also-write", f"markdown={target}", "--also-write", f"json={target}"])

    assert stop.value.code == TOOL_FAILURE
    assert "must differ" in capsys.readouterr().err


def test_another_spelling_of_the_same_path_is_the_same_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    with pytest.raises(SystemExit) as stop:
        main([KITCHEN, "--output", "r.out", "--also-write", f"markdown={tmp_path}/sub/../r.out"])

    assert stop.value.code == TOOL_FAILURE
    assert "must differ" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("yaml=x.out", "invalid choice"),
        ("markdown", "FORMAT=FILE"),
        ("=x.out", "FORMAT=FILE"),
        ("markdown=", "FORMAT=FILE"),
        ("Markdown=x.out", "invalid choice"),
    ],
)
def test_a_value_that_is_not_a_known_format_and_a_path_is_an_argparse_error(
    value: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stop:
        main([KITCHEN, "--also-write", value])

    assert stop.value.code == TOOL_FAILURE
    err = capsys.readouterr().err
    assert "--also-write" in err and message in err
    if "invalid choice" in message:
        assert all(fmt in err for fmt in FORMATS)


def test_the_option_does_not_belong_to_a_comparison_of_snapshots(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["--compare-quality", "a.json", "b.json", "--also-write", f"json={tmp_path / 'x'}"])

    assert stop.value.code == TOOL_FAILURE
    assert "--compare-quality" in capsys.readouterr().err


def test_a_secondary_sarif_file_lets_sarif_fingerprints_apply_to_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    second = tmp_path / "second.sarif"

    code, _, _ = _run(capsys, KITCHEN, "--sarif-fingerprints", "--also-write", f"sarif={second}")

    assert code == 1
    assert "partialFingerprints" in second.read_text(encoding="utf-8")


def test_sarif_fingerprints_still_need_a_sarif_report_somewhere(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        main([KITCHEN, "--sarif-fingerprints", "--also-write", "markdown=x.md"])

    assert stop.value.code == TOOL_FAILURE
    assert "--sarif-fingerprints requires --format sarif" in capsys.readouterr().err


# --- a secondary file that cannot be written ------------------------------------------------------------------------


def test_an_unwritable_secondary_path_exits_2_after_the_results_are_printed(
    tmp_path: Path, separate_renders: dict[str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "no-such-directory" / "summary.md"
    good = tmp_path / "good.sarif"

    code, out, err = _run(
        capsys, KITCHEN, "--format", "text", "--also-write", f"markdown={missing}", "--also-write", f"sarif={good}"
    )

    assert code == TOOL_FAILURE
    assert out == separate_renders["text"], "the primary report is complete"
    assert re.search(r"^TOOL001: --also-write markdown output failed: ", err, re.MULTILINE)
    assert good.read_text(encoding="utf-8") == separate_renders["sarif"], "the other secondary file is still written"


def test_an_unwritable_primary_and_secondary_are_both_reported(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = _run(
        capsys,
        KITCHEN,
        "--output",
        str(tmp_path / "no" / "a.out"),
        "--also-write",
        f"markdown={tmp_path / 'no' / 'b.md'}",
    )

    assert code == TOOL_FAILURE
    assert err.count("TOOL001:") == 2


def test_an_output_failure_does_not_change_the_verdict_a_report_records(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A file cannot record a failed write: it records the lint verdict (1 here)."""
    good = tmp_path / "good.sarif"

    code, _, _ = _run(capsys, KITCHEN, "--output", str(tmp_path / "no" / "a.out"), "--also-write", f"sarif={good}")

    assert code == TOOL_FAILURE, "the process reports the failed write"
    assert '"exitCode": 1' in good.read_text(encoding="utf-8"), "the report keeps the lint verdict"


def test_every_format_keeps_the_lint_verdict_when_another_file_cannot_be_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """#343: with ``--output ok.sarif --also-write markdown=/nonexistent/x.md`` the SARIF says what the lint found.

    The contract (docs/reports.md, "Multiple reports from one run") is that the process exits 2 for the
    failed write while each file that was written holds the verdict of the findings, in every format that has one.
    """
    sarif, markdown, report = tmp_path / "ok.sarif", tmp_path / "ok.md", tmp_path / "ok.json"
    unwritable = tmp_path / "no-such-directory" / "x.md"

    code, _, err = _run(
        capsys,
        KITCHEN,
        "--format",
        "sarif",
        "--output",
        str(sarif),
        "--also-write",
        f"markdown={unwritable}",
        "--also-write",
        f"markdown={markdown}",
        "--also-write",
        f"json={report}",
    )

    assert code == TOOL_FAILURE
    assert "--also-write markdown output failed" in err
    invocation = json.loads(sarif.read_text(encoding="utf-8"))["runs"][0]["invocations"][0]
    assert (invocation["exitCode"], invocation["executionSuccessful"]) == (1, True)
    assert "ontolintExit" not in invocation["properties"]
    assert "**Failed** (exit 1)" in markdown.read_text(encoding="utf-8")
    written = json.loads(report.read_text(encoding="utf-8"))
    assert "exit" not in written, "the JSON report has no exit object"
    code, _, _ = _run(capsys, KITCHEN, "--format", "json", "--output", str(tmp_path / "alone.json"))
    assert code == 1, "the lint alone has findings, which is the verdict the files above must hold"
    alone = json.loads((tmp_path / "alone.json").read_text(encoding="utf-8"))
    assert written["summary"] == alone["summary"]
    assert written["summary"]["error"] > 0
    assert written["findings"] == alone["findings"], "the JSON report holds the findings of a run with no failed write"


def test_a_closed_stdout_still_leaves_the_secondary_file(
    tmp_path: Path, separate_renders: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def gone(_: str) -> None:
        raise cli._StdoutClosed  # noqa: SLF001 -- the reader of stdout has left

    monkeypatch.setattr(cli, "_write_stdout", gone)
    second = tmp_path / "second.md"

    code = main([KITCHEN, "--also-write", f"markdown={second}"])

    assert code == cli.EXIT_PIPE_CLOSED
    assert second.read_text(encoding="utf-8") == separate_renders["markdown"]


# --- nothing else moves ---------------------------------------------------------------------------------------------


def test_without_the_option_no_file_is_written_and_the_report_is_what_it_was(
    tmp_path: Path,
    separate_renders: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)

    code, out, _ = _run(capsys, KITCHEN, "--format", "markdown")

    assert code == 1
    assert out == separate_renders["markdown"]
    assert list(tmp_path.iterdir()) == []


def test_the_option_is_in_the_help_and_names_the_formats(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--help"])

    text = capsys.readouterr().out
    assert "--also-write FORMAT=FILE" in text
    assert "same run" in text
