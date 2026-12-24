"""The scheduled checks and the corpus at release: documented, wired, and not silently dropped (#169, #214).

``docs/ci-schedule.md`` is the one table of what runs on a timer; ``docs/releasing.md`` is where a release owner
runs the corpus checks by hand.  These tests keep the two true to ``.github/workflows`` and to the scripts.
"""

# ruff: noqa: PLR2004

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
SCHEDULE = (ROOT / "docs" / "ci-schedule.md").read_text(encoding="utf-8")
RELEASING = (ROOT / "docs" / "releasing.md").read_text(encoding="utf-8")
CORPUS = (WORKFLOWS / "corpus.yml").read_text(encoding="utf-8")
ROW = re.compile(
    r"^\| \[`(?P<file>[\w.-]+\.yml)`\]\([^)]*\) \| `(?P<cron>[^`]+)` \| (?P<timeouts>[\d, ]+) \|", re.MULTILINE
)
CRON = re.compile(r'^\s*- cron: "(?P<cron>[^"]+)"', re.MULTILINE)
TIMEOUT = re.compile(r"^\s*timeout-minutes: (?P<minutes>\d+)", re.MULTILINE)


def _has_no_push_or_pull_request_trigger_and_reads_only(text: str) -> None:
    """The workflow can be dispatched (a schedule is allowed), has no push or pull request trigger and reads only."""
    parsed = yaml.safe_load(text)
    triggers = parsed.get("on", parsed.get(True))  # YAML 1.1 reads the key `on` as True
    assert "workflow_dispatch" in triggers
    assert not {"push", "pull_request"} & set(triggers)
    assert parsed["permissions"] == {"contents": "read"}


def _rows() -> dict[str, tuple[str, set[int]]]:
    return {m["file"]: (m["cron"], {int(n) for n in re.findall(r"\d+", m["timeouts"])}) for m in ROW.finditer(SCHEDULE)}


def _scheduled() -> list[str]:
    return sorted(p.name for p in WORKFLOWS.glob("*.yml") if CRON.search(p.read_text(encoding="utf-8")))


def test_every_scheduled_workflow_has_a_row_and_every_row_names_a_scheduled_workflow() -> None:
    assert sorted(_rows()) == _scheduled()
    assert "corpus.yml" in _rows()


@pytest.mark.parametrize("name", sorted(_rows()))
def test_a_row_states_the_cron_and_the_timeouts_the_workflow_has(name: str) -> None:
    text = (WORKFLOWS / name).read_text(encoding="utf-8")
    cron, timeouts = _rows()[name]

    assert [m["cron"] for m in CRON.finditer(text)] == [cron]
    assert {int(m["minutes"]) for m in TIMEOUT.finditer(text)} == timeouts


def test_the_corpus_job_is_weekly_manual_read_only_and_fetches_before_it_checks() -> None:
    _has_no_push_or_pull_request_trigger_and_reads_only(CORPUS)
    assert CORPUS.index("scripts/corpus.py fetch") < CORPUS.index("scripts/corpus_counts.py check")
    assert CORPUS.index("scripts/shq_scope_count.py fetch") < CORPUS.index("scripts/shq_scope_count.py check")


def test_the_corpus_job_runs_the_checks_and_a_difference_is_a_failure() -> None:
    checks = [step for step in _corpus_steps() if re.search(r"scripts/\w+\.py check", str(step.get("run", "")))]

    assert {step["id"] for step in checks} == {"counts", "metrics", "shq", "owl035"}
    for step in checks:
        script = str(step["run"])
        # Each check keeps its own exit status, so that a difference is red whatever follows and nothing else is hidden.
        assert script.rstrip().endswith('exit "$status"'), step["id"]
        assert "2>&1 || status=$?" in script, f"{step['id']}: a refusal printed on stderr is kept"
        assert step["if"] == "${{ !cancelled() }}", f"{step['id']}: runs even when the one before it failed"
    assert not [step["name"] for step in _corpus_steps() if "continue-on-error" in step]


def _corpus_steps() -> list[dict[str, Any]]:
    return yaml.safe_load(CORPUS)["jobs"]["corpus"]["steps"]


def _step_running(command: str) -> int:
    """The index of the one step of the corpus job whose script runs ``command``."""
    found = [i for i, step in enumerate(_corpus_steps()) if command in str(step.get("run", ""))]
    assert len(found) == 1, f"{command!r} must run in exactly one step, found {len(found)}"
    return found[0]


def test_the_corpus_job_fetches_then_checks_the_owl035_restrictions_before_the_diff_is_uploaded() -> None:
    steps = _corpus_steps()
    fetch = _step_running("scripts/owl_restriction_count.py fetch")
    check = _step_running("scripts/owl_restriction_count.py check")
    upload = next(i for i, step in enumerate(steps) if str(step.get("uses", "")).startswith("actions/upload-artifact@"))

    assert fetch < check < upload
    assert steps[check]["if"] == "${{ !cancelled() }}", "it runs even when a check before it failed"
    assert steps[check]["id"] == "owl035"
    assert "continue-on-error" not in steps[check] and "continue-on-error" not in steps[fetch]


def test_the_owl035_check_writes_its_diff_where_the_upload_finds_it_and_keeps_its_exit_status() -> None:
    steps = _corpus_steps()
    script = str(steps[_step_running("scripts/owl_restriction_count.py check")]["run"])
    upload = next(step for step in steps if str(step.get("uses", "")).startswith("actions/upload-artifact@"))

    assert "$RUNNER_TEMP/diff/owl-restrictions.txt" in script
    assert "2>&1 || status=$?" in script, "a refusal on stderr, which names the versions, is kept"
    assert '>> "$GITHUB_STEP_SUMMARY"' in script
    assert script.rstrip().endswith('exit "$status"'), "a difference is red, whatever follows"
    assert upload["with"]["path"] == "${{ runner.temp }}/diff/"
    # Fetched into the same directory it is checked in, and not into the corpus the other checks read.
    fetch = str(steps[_step_running("scripts/owl_restriction_count.py fetch")]["run"])
    assert '"$RUNNER_TEMP/owl"' in fetch
    assert '"$RUNNER_TEMP/owl"' in script


def test_every_script_check_the_corpus_job_runs_is_in_the_release_steps_and_the_schedule_page() -> None:
    """Read from the workflow, not from a list kept here: a check added to the job and not documented fails."""
    row = next(line for line in SCHEDULE.splitlines() if line.startswith("| [`corpus.yml`]"))
    section = SCHEDULE[SCHEDULE.index("### Reproduce a run") :]
    step_two = RELEASING[RELEASING.index("2. **Review the corpus diff.**") : RELEASING.index("3. `git commit")]
    checks = sorted(
        {m[0] for step in _corpus_steps() for m in re.finditer(r"scripts/\w+\.py check", str(step.get("run", "")))}
    )

    assert "scripts/owl_restriction_count.py check" in checks
    for command in checks:
        assert command in row, f"{command} is not in the corpus.yml row of docs/ci-schedule.md"
        assert command in section, f"{command} is not in 'Reproduce a run' of docs/ci-schedule.md"
        assert command in step_two, f"{command} is not in step 2 of docs/releasing.md"
        fetch = command.replace(" check", " fetch")
        if fetch in str(_corpus_steps()):
            assert fetch in section and fetch in step_two, fetch


def test_the_diff_goes_to_the_job_summary_and_is_uploaded_when_the_job_fails() -> None:
    steps = _corpus_steps()
    checks = [step for step in steps if re.search(r"scripts/\w+\.py check", str(step.get("run", "")))]
    for step in checks:
        # An unchanged corpus writes nothing to the summary.
        assert re.search(
            r'if \[ "\$status" -ne 0 \]; then cat "[^"]+" >> "\$GITHUB_STEP_SUMMARY"; fi', str(step["run"])
        ), step["id"]
    upload = steps[-1]
    assert upload["name"] == "Upload the diff"
    assert upload["if"] == "${{ !success() }}"  # failure() would skip it on a cancel or a timeout
    assert upload["uses"].startswith("actions/upload-artifact@")
    assert upload["with"]["if-no-files-found"] == "ignore"  # a job that fails before a check has no diff to upload


def test_the_release_instructions_name_each_check_and_what_to_do_with_a_difference() -> None:
    for command in (
        "scripts/corpus.py fetch",
        "scripts/corpus_counts.py check",
        "scripts/metric_corpus.py check",
        "scripts/shq_scope_count.py fetch",
        "scripts/shq_scope_count.py check",
        "corpus_counts.py record",
        "metric_corpus.py measure",
        "shq_scope_count.py count",
    ):
        assert command in RELEASING, command
    step = RELEASING[RELEASING.index("2. **Review the corpus diff.**") : RELEASING.index("3. `git commit")]
    assert "changelog" in step


def test_the_corpus_review_comes_before_the_release_commit_and_the_tag() -> None:
    assert (
        RELEASING.index("Review the corpus diff")
        < RELEASING.index("chore: release X.Y.Z")
        < RELEASING.index("git tag -a")
    )
    assert re.findall(
        r"^(\d)\. ", RELEASING[RELEASING.index("## Steps") : RELEASING.index("Pushing the tag")], re.M
    ) == [
        "1",
        "2",
        "3",
        "4",
        "5",
    ]


@pytest.mark.parametrize(
    "path",
    [
        "docs/validation/shq-scope.md",
        "docs/validation/metric-calibration.md",
        "docs/metric-calibration.md",
        "docs/metric-thresholds.md",
        "scripts/metric_corpus.py",
        "scripts/shq_scope_count.py",
    ],
)
def test_no_page_says_that_nothing_runs_the_corpus_check(path: str) -> None:
    text = (ROOT / path).read_text(encoding="utf-8")

    assert not re.search(r"nothing runs `{1,2}check`", text), path
    assert "Nothing reruns them" not in text
    assert "belongs to issue #31" not in text


def test_the_cadence_table_names_the_reviewer_of_the_corpus_diff() -> None:
    row = next(line for line in SCHEDULE.splitlines() if line.startswith("| [`corpus.yml`]"))

    assert "release owner" in row
    assert "step 2" in row


def test_the_schedule_page_gives_the_commands_that_reproduce_a_run_without_the_artifact() -> None:
    page = (ROOT / "docs" / "ci-schedule.md").read_text(encoding="utf-8")
    section = page[page.index("### Reproduce a run") :]

    for command in (
        "scripts/corpus.py fetch DIR",
        "scripts/corpus_counts.py check DIR",
        "scripts/metric_corpus.py check DIR",
        "scripts/shq_scope_count.py fetch DIR_SHQ",
        "scripts/shq_scope_count.py check DIR_SHQ",
    ):
        assert command in section, command


BENCHMARKS = (WORKFLOWS / "benchmarks.yml").read_text(encoding="utf-8")


def test_the_benchmark_job_is_weekly_manual_read_only_and_switched_on() -> None:
    _has_no_push_or_pull_request_trigger_and_reads_only(BENCHMARKS)
    assert 'ONTOLINT_BENCH: "1"' in BENCHMARKS
    assert "-m benchmark tests/benchmarks" in BENCHMARKS
    assert "benchmarks.yml" in SCHEDULE


def test_the_benchmark_job_keeps_the_profiles_and_the_log_even_when_the_run_fails() -> None:
    upload = BENCHMARKS[BENCHMARKS.index("name: Upload the logs and profiles") :]

    assert "if: ${{ !cancelled() }}" in upload  # the profiles of a red run are the evidence of a regression
    assert "actions/upload-artifact@" in upload
    assert "retention-days: 30" in upload
    assert "tee benchmark-out/benchmarks.log" in BENCHMARKS
    assert BENCHMARKS.count("set -o pipefail") == 2, "a failing pytest must not be hidden by tee"


def test_no_benchmark_asserts_a_number_of_seconds() -> None:
    source = (ROOT / "tests" / "benchmarks" / "test_linter_benchmarks.py").read_text(encoding="utf-8")

    assert "perf_counter" not in source
    assert "seconds=" not in source


JENA = (WORKFLOWS / "jena.yml").read_text(encoding="utf-8")
JAVA_JSONLD_README = (ROOT / "tests" / "fixtures" / "java_jsonld" / "README.md").read_text(encoding="utf-8")
SOURCE_LOCATIONS_TESTS = (ROOT / "tests" / "test_source_locations.py").read_text(encoding="utf-8")


def test_the_jena_job_is_weekly_manual_and_read_only() -> None:
    _has_no_push_or_pull_request_trigger_and_reads_only(JENA)
    assert "jena.yml" in SCHEDULE


def test_the_jena_zip_is_checked_against_its_published_sha512_before_it_is_unpacked_or_used() -> None:
    step = JENA[JENA.index("name: Download Apache Jena") : JENA.index("name: Run the riot round-trip test")]

    assert "set -euo pipefail" in step, "a failed download or checksum must stop the step"
    assert (
        step.index("curl --fail")
        < step.index("sha512sum --check")
        < step.index("unzip")
        < step.index("ONTOLINT_JENA_HOME")
    )
    assert JENA.index("name: Download Apache Jena") < JENA.index("uv run pytest"), "no test runs before the check"
    assert "archive.apache.org/dist/jena/binaries/" in step


def test_the_jena_job_pins_the_version_the_checksum_the_jdk_and_the_test_it_runs() -> None:
    sha = re.search(r'JENA_SHA512: "([0-9a-f]{128})"', JENA)
    version = re.search(r'JENA_VERSION: "([\d.]+)"', JENA)

    assert sha and version
    assert sha[1] in JAVA_JSONLD_README, "the workflow and the fixture README give the same SHA-512"
    assert f"apache-jena-{version[1]}.zip" in JAVA_JSONLD_README
    assert f"Apache Jena RIOT version {version[1]}" in SOURCE_LOCATIONS_TESTS
    assert "distribution: temurin" in JENA
    assert 'java-version: "11"' in JENA, "4.10.0 is the last Jena release that runs on Java 11"
    assert "-k riot" in JENA
    assert "tests/test_jena_shacl.py" in JENA
    assert "def test_a_java_jsonld_fixture_is_what_riot_writes_today" in SOURCE_LOCATIONS_TESTS


def test_the_riot_test_is_skipped_without_the_switch_the_job_sets() -> None:
    assert 'skipif("ONTOLINT_JENA_HOME" not in os.environ' in SOURCE_LOCATIONS_TESTS
    assert 'echo "ONTOLINT_JENA_HOME=' in JENA
    assert "jena.yml" in JAVA_JSONLD_README, "the fixture README says what runs the check"


def _workflow(name: str) -> dict[str, Any]:
    """A workflow file parsed as YAML; PyYAML reads the key ``on`` as ``True``, so it is renamed."""
    parsed = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    parsed["on"] = parsed.pop(True)
    return parsed


def test_the_timing_controls_run_weekly_and_on_demand_and_on_no_push_or_pull_request() -> None:
    triggers = _workflow("timing-controls.yml")["on"]

    assert sorted(triggers) == ["schedule", "workflow_dispatch"]
    assert len(triggers["schedule"]) == 1
    assert _rows()["timing-controls.yml"][0] == triggers["schedule"][0]["cron"]


def test_the_timing_controls_job_is_read_only_bounded_and_on_a_posix_runner() -> None:
    workflow = _workflow("timing-controls.yml")
    (job,) = workflow["jobs"].values()

    assert workflow["permissions"] == {"contents": "read"}
    assert "permissions" not in job, "no job widens the top-level grant"
    assert job["runs-on"] == "ubuntu-latest", "the check is POSIX only (#362)"
    assert isinstance(job["timeout-minutes"], int)
    assert job["timeout-minutes"] <= 30, "the runner takes about three minutes; a hang is cut well before an hour"


def test_a_control_that_is_not_seen_fails_the_job_and_nothing_hides_the_exit_status() -> None:
    (job,) = _workflow("timing-controls.yml")["jobs"].values()
    steps = [s for s in job["steps"] if "scripts/run_timing_controls.py" in s.get("run", "")]

    assert len(steps) == 1, "the runner runs once, in one step"
    (step,) = steps
    assert "continue-on-error" not in job
    assert "continue-on-error" not in step
    assert "if" not in step, "no condition skips the run"


@pytest.mark.skipif(sys.platform == "win32" or shutil.which("bash") is None, reason="the step is a bash script")
def test_the_step_exits_non_zero_when_the_runner_does(tmp_path: Path) -> None:
    (job,) = _workflow("timing-controls.yml")["jobs"].values()
    (step,) = [s for s in job["steps"] if "scripts/run_timing_controls.py" in s.get("run", "")]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_uv = bin_dir / "uv"
    fake_uv.write_text("#!/bin/sh\necho '| table |'\necho 'BROKEN' >&2\nexit 1\n", encoding="utf-8")
    fake_uv.chmod(0o755)
    summary = tmp_path / "summary.md"
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "GITHUB_STEP_SUMMARY": str(summary)}

    # GitHub runs `run:` with `bash -e {0}`; the exit status must survive the pipe into tee.
    done = subprocess.run(["bash", "-e", "-c", step["run"]], env=env, cwd=tmp_path, check=False)  # noqa: S603, S607

    assert done.returncode != 0
    assert summary.read_text(encoding="utf-8").splitlines() == ["| table |", "BROKEN"], "stdout and stderr are kept"


@pytest.mark.parametrize("name", ["timing-controls.yml"])
def test_the_cron_is_five_valid_fields(name: str) -> None:
    (entry,) = _workflow(name)["on"]["schedule"]
    fields = entry["cron"].split()
    limits = [(0, 59), (0, 23), (1, 31), (1, 12), (0, 7)]

    assert len(fields) == len(limits)
    for field, (low, high) in zip(fields, limits, strict=True):
        for part in field.split(","):
            base, _, step = part.partition("/")
            assert step == "" or (step.isdigit() and int(step) > 0), part
            if base != "*":
                bounds = base.split("-")
                assert len(bounds) in (1, 2)
                assert all(b.isdigit() and low <= int(b) <= high for b in bounds), part


def test_the_reporter_opens_an_issue_for_a_red_timing_controls_run() -> None:
    reporter = _workflow("scheduled-failure.yml")
    name = _workflow("timing-controls.yml")["name"]

    assert name in reporter["on"]["workflow_run"]["workflows"]


def test_the_triage_of_a_smoke_job_cancelled_without_a_runner_matches_the_workflow() -> None:
    """A smoke job GitHub gave no runner is re-run; one a newer push superseded is not; the page says which (#399)."""
    section = SCHEDULE[SCHEDULE.index("### A smoke job that never got a runner") :]
    workflow = _workflow("smoke.yml")
    (job,) = workflow["jobs"].values()

    assert "`The job was not acquired by Runner of type hosted even after multiple attempts`" in section
    assert "`gh run rerun RUN_ID --failed`" in section, "a starved job is re-run, not read as green"
    assert f"for {workflow['name']}-<ref> exists`" in section, "the message a concurrency cancel carries"
    assert workflow["concurrency"]["cancel-in-progress"] is True, "a newer push cancels the older smoke run"
    assert "github.ref" in workflow["concurrency"]["group"], "only a run of the same branch or pull request"
    assert f"`timeout-minutes: {job['timeout-minutes']}`" in section
