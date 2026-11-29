"""The fuzz workflow refuses a budget its jobs cannot honour and keeps what a cut run found.

#284 and #285 are the budget and the oracle (which knows every shapes refusal); #305 is the upload of the crashers
after a job was cut short.
"""

# ruff: noqa: PLR2004

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import cast

import pytest
from fuzz import fuzzer

from ontolint.adapters import shacl
from ontolint.models import ExecutionStatus, RuleExecution

WORKFLOW = (Path(__file__).parent.parent / ".github" / "workflows" / "fuzz.yml").read_text(encoding="utf-8")
STEP = re.compile(r"- name: Check the time budget\n\s+run: \|\n(?P<script>(?:\s{10}.*\n)+)")
TIMEOUT_MINUTES = int(re.search(r"timeout-minutes: (\d+)", WORKFLOW)[1])  # type: ignore[index]
MAX_SECONDS = 6000
OVERHEAD_SECONDS = 600  # checkout, dependencies, shrinking a crasher, the upload


def _script() -> str:
    match = STEP.search(WORKFLOW)
    assert match, "fuzz.yml has no 'Check the time budget' step"
    return match["script"]


needs_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="the workflow step is a bash script")


def _check(seconds: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 -- the fixed script of the workflow, a test value in the environment
        ["bash", "-c", _script()],  # noqa: S607
        env={"FUZZ_SECONDS": seconds, "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )


@needs_bash
@pytest.mark.parametrize("seconds", ["1", "600", str(MAX_SECONDS)])
def test_a_budget_that_fits_the_job_is_accepted(seconds: str) -> None:
    assert _check(seconds).returncode == 0


@needs_bash
@pytest.mark.parametrize("seconds", ["7000", str(MAX_SECONDS + 1), "0", "", "-5", "10m", "1.5", "99999999999999999999"])
def test_a_budget_that_does_not_fit_or_is_not_a_number_is_refused_with_a_reason(seconds: str) -> None:
    result = _check(seconds)
    assert result.returncode != 0
    assert "::error::" in result.stdout + result.stderr


def test_the_check_runs_before_anything_is_installed_or_fuzzed() -> None:
    assert WORKFLOW.index("Check the time budget") < WORKFLOW.index("Check out repository")


def test_the_largest_accepted_budget_fits_the_job_timeout() -> None:
    bound = re.search(r"-gt (\d+) \]", _script())  # the test of the script, not the figure in its message
    assert bound, "the step has no upper bound"
    assert int(bound[1]) == MAX_SECONDS
    assert MAX_SECONDS + OVERHEAD_SECONDS <= TIMEOUT_MINUTES * 60


# --- a job that is cut short still hands over what it found (#305) --------------------------------------------------

UPLOAD = re.compile(r"- name: Upload crashers\n(?P<body>(?:[ ]{8,}.*\n)+)")
FUZZ_STEP = re.compile(r"- name: Fuzz \$\{\{ matrix.target \}\}\n(?P<body>(?:[ ]{8,}.*\n)+)")


def _step(pattern: re.Pattern[str]) -> str:
    match = pattern.search(WORKFLOW)
    assert match, f"fuzz.yml has no step matching {pattern.pattern}"
    return match["body"]


def test_the_upload_runs_whatever_became_of_the_fuzz_step() -> None:
    # A job cut at its timeout and a run cancelled by hand end the fuzz step as "cancelled"; only ``always()`` (or
    # ``cancelled()``) still runs the step after that.  ``failure()`` and the default ``success()`` would lose them.
    # Observed: run 46123869697 (cancelled at 40 minutes, artifact fuzz-crashes-lint-seed-5) and, for the same
    # condition on a job cut at its 120 minute limit, "Upload mutation reports" of run 46122669870 in validation.yml.
    assert re.search(r"^\s+if: always\(\)\s*$", _step(UPLOAD), re.MULTILINE)


def test_the_upload_follows_the_fuzz_step_and_reads_the_directory_it_writes_to() -> None:
    assert WORKFLOW.index("- name: Fuzz ${{ matrix.target }}") < WORKFLOW.index("- name: Upload crashers")
    written = re.search(r"--out (\S+)", _step(FUZZ_STEP))
    uploaded = re.search(r"^\s+path: (\S+)\s*$", _step(UPLOAD), re.MULTILINE)
    assert written and uploaded
    assert uploaded[1].rstrip("/") == written[1].rstrip("/")


def test_a_run_that_found_nothing_does_not_fail_the_upload() -> None:
    assert re.search(r"^\s+if-no-files-found: ignore\s*$", _step(UPLOAD), re.MULTILINE)


def test_the_artifact_names_are_distinct_per_target_so_one_upload_cannot_clash_with_another() -> None:
    assert "${{ matrix.target }}" in _step(UPLOAD)


class _Recording:
    """A runner that fails every case alike and records, at each run, which crashers are already saved."""

    def __init__(self, out: Path) -> None:
        self.out = out
        self.saved_at_each_run: list[int] = []

    def run(self, case: fuzzer.Case) -> fuzzer.Outcome:
        self.saved_at_each_run.append(len(list(self.out.glob("*.bin"))))
        return fuzzer.Outcome("crash:ValueError", fuzzer.Failure("ValueError", "boom", "same-site"))


def test_a_crasher_is_on_disk_as_soon_as_it_is_found_not_at_the_end_of_the_budget(tmp_path: Path) -> None:
    runner = _Recording(tmp_path)
    stats, crashes = fuzzer.fuzz_target(
        "loader",
        seed=1,
        seconds=None,
        iterations=2,
        runner=cast("fuzzer.Runner", runner),
        out=tmp_path,
        shrink_seconds=5.0,
    )
    assert stats.executions == 2
    assert len(crashes) == 1
    assert runner.saved_at_each_run[0] == 0  # the first case, nothing found yet
    assert runner.saved_at_each_run[-1] == 1  # the second case is run with the first crasher already saved


# --- the oracle (#284) ---------------------------------------------------------------------------------------------


def _summaries() -> list[str]:
    names = sorted(n for n in dir(shacl) if n.endswith("_SUMMARY"))
    return [*(getattr(shacl, n) for n in names), shacl.ShapesNotWellFormed.summary]


def test_there_is_a_summary_constant_to_check() -> None:
    assert len(_summaries()) >= 5


@pytest.mark.parametrize("summary", _summaries())
def test_the_fuzzer_takes_each_shapes_refusal_summary_for_a_reported_refusal(summary: str) -> None:
    assert summary in shacl.SHAPES_REFUSAL_SUMMARIES
    assert fuzzer.is_shapes_refusal(RuleExecution("SHACL001", ExecutionStatus.FAILED, summary))


def test_a_failure_of_another_rule_or_an_unknown_detail_is_not_a_refusal() -> None:
    assert not fuzzer.is_shapes_refusal(RuleExecution("SHQ001", ExecutionStatus.FAILED, shacl.NODE_SHAPE_PATH_SUMMARY))
    assert not fuzzer.is_shapes_refusal(RuleExecution("SHACL001", ExecutionStatus.FAILED, "KeyError: 'x'"))
