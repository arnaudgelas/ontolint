"""The shape of the manual SARIF observation workflow (issues #149, #297, #376, #345).

``.github/workflows/observe-sarif-fingerprints.yml`` cannot run in a test, so these tests read it as a parsed workflow
(jobs, ``needs``, matrices, steps), never as text, and settle what they can by running or evaluating its parts: its
``if:`` conditions against the results GitHub would hand them, the shell that prepares its files, and the
``observe_sarif_alerts.py`` command each job records its alerts with.  What they cannot settle (that GitHub accepts the
uploads and does what the experiment reads) stays with the one real check: a maintainer-run dispatch from a new
throwaway branch.  The bookkeeping script itself is tested in ``test_observe_sarif_alerts.py``.
"""

# ruff: noqa: PLR2004, S603, S607 -- fixed argv of bash and the workflow's own scripts.

from __future__ import annotations

import importlib.util
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).parent.parent
WORKFLOW_FILE = ROOT / ".github" / "workflows" / "observe-sarif-fingerprints.yml"
WORKFLOW = yaml.safe_load(WORKFLOW_FILE.read_text("utf-8"))
JOBS: dict[str, dict[str, Any]] = WORKFLOW["jobs"]
PREFIX = "ontolint-observe-"
UPLOAD = "github/codeql-action/upload-sarif"
CHECKOUT_ENV = {"GITHUB_REPOSITORY": "octo/ontolint", "GITHUB_REF": "refs/heads/observe"}
# The jobs that upload an experiment, in the order they run; the cleanup job closes what they open.
UPLOADING = ["plain", "fp", "reserialized", "pair", "probe-first", "probe-second"]


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("observe_sarif_alerts", ROOT / "scripts" / "observe_sarif_alerts.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("observe_sarif_alerts", module)
    spec.loader.exec_module(module)
    return module


script = _script()


# --- the workflow as data ------------------------------------------------------------------------------------------


def _entries(job: str) -> list[dict[str, str]]:
    """The matrix entries of a job (``include`` entries, or ``name: [..]``); one empty entry when it has no matrix."""
    matrix = JOBS[job].get("strategy", {}).get("matrix")
    if matrix is None:
        return [{}]
    if "include" in matrix:
        return [dict(entry) for entry in matrix["include"]]
    [(key, values)] = matrix.items()
    return [{key: value} for value in values]


def _read(value: Any, entry: Mapping[str, str]) -> Any:
    """``value`` with each ``${{ matrix.x }}`` in it read from ``entry`` (an absent key is empty, as on GitHub)."""
    if isinstance(value, str):
        return re.sub(r"\$\{\{\s*matrix\.(\w+)\s*\}\}", lambda m: str(entry.get(m[1], "")), value)
    if isinstance(value, list):
        return [_read(item, entry) for item in value]
    if isinstance(value, dict):
        return {key: _read(item, entry) for key, item in value.items()}
    return value


def _steps(job: str, entry: Mapping[str, str]) -> list[dict[str, Any]]:
    return [_read(step, entry) for step in JOBS[job]["steps"]]


def _is_upload(step: Mapping[str, Any]) -> bool:
    return str(step.get("uses", "")).startswith(UPLOAD)


def _uploads(job: str) -> list[tuple[dict[str, str], dict[str, Any]]]:
    """Every upload step of a job, once per matrix entry: the entry and the step with its matrix expressions read."""
    return [(entry, step) for entry in _entries(job) for step in _steps(job, entry) if _is_upload(step)]


def _opened() -> list[str]:
    """The category of every upload the experiments make (the cleanup's excluded), one per upload."""
    return [step["with"]["category"] for job in JOBS if job != "cleanup" for _, step in _uploads(job)]


def _needs(job: str) -> list[str]:
    needs = JOBS[job].get("needs", [])
    return [needs] if isinstance(needs, str) else list(needs)


def _lines(text: object) -> list[str]:
    return [line.strip() for line in str(text or "").splitlines() if line.strip()]


def _words(run: str, entry: Mapping[str, str]) -> list[str]:
    """The words of a shell command of a step, its line continuations joined and ``$NAME`` read from the entry."""
    words = shlex.split(run.replace("\\\n", " ").replace("$NAME", entry.get("name", "")))
    return words[words.index("python3") :] if "python3" in words else words  # after `set -euo pipefail`


def _experiments() -> list[str]:
    """The names of the experiments: the three that have a job of their own and the probes."""
    return ["plain", "fp", "pair", *(entry["name"] for entry in _entries("probe-first"))]


# --- who may start it, and with what rights ------------------------------------------------------------------------


def test_the_observation_workflow_is_manual_and_can_be_run_only_from_a_dispatch() -> None:
    assert set(WORKFLOW[True]) == {"workflow_dispatch"}  # YAML reads the key `on` as true


def test_the_observation_workflow_asks_for_write_access_to_code_scanning_only_in_the_jobs_that_upload() -> None:
    assert WORKFLOW["permissions"] == {"contents": "read"}
    for name, job in JOBS.items():
        uploads = any(_is_upload(step) for step in job["steps"])
        assert job["permissions"]["contents"] == "read", name
        assert (job["permissions"].get("security-events") == "write") == uploads, name


def test_the_first_job_refuses_a_ref_that_already_holds_alerts_of_the_experiment() -> None:
    preflight = JOBS["preflight"]
    assert "needs" not in preflight
    assert preflight["permissions"]["security-events"] == "read"
    runs = [str(step.get("run", "")) for step in preflight["steps"]]
    [taken] = [i for i, run in enumerate(runs) if "observe_sarif_alerts.py snapshot --name before" in run]
    [checked] = [i for i, run in enumerate(runs) if "observe_sarif_alerts.py check-clean" in run]
    assert taken < checked

    assert not any(_is_upload(step) for step in preflight["steps"])
    assert "preflight" in _needs("prepare")


def test_only_the_snapshot_that_check_clean_reads_asks_for_the_instances() -> None:
    """Run 51367090830: every snapshot read each open alert's instances, one request each, and the token's rate limit
    refused every call half an hour in.  ``check-clean`` alone reads them, from the snapshot taken before anything
    runs."""
    commands = [
        _lines(str(step["run"]))
        for job in JOBS.values()
        for step in job["steps"]
        if "observe_sarif_alerts.py snapshot" in str(step.get("run", ""))
    ]
    asking = [line for lines in commands for line in lines if "--with-instances" in line]
    assert len(commands) > 2
    assert [shlex.split(line)[3:5] for line in asking] == [["--name", "before"]]


def test_no_expression_is_interpolated_into_a_shell_script_of_the_observation() -> None:
    runs = [step["run"] for job in JOBS.values() for step in job["steps"] if "run" in step]
    assert runs
    assert all("${{" not in run for run in runs)


# --- the order the jobs run in, and what each does when another did not --------------------------------------------


def _atom_holds(
    atom: str, needs: Sequence[str], results: Mapping[str, str], cancelled: bool, inputs: Mapping[str, bool]
) -> bool:
    if atom == "!cancelled()":
        return not cancelled
    if atom.startswith("inputs."):
        return inputs[atom.removeprefix("inputs.")]
    match = re.fullmatch(r"needs\.([\w-]+)\.result == '(\w+)'", atom)
    if match:
        # `needs.X` is null for a job that is not in `needs`: the condition is false and the job is skipped.
        assert match[1] in needs, f"`needs.{match[1]}` is read by a job that does not need {match[1]}"
        return results[match[1]] == match[2]
    raise AssertionError(f"a condition this test cannot read: {atom!r}")


def _runs(
    job: str, results: Mapping[str, str], *, cancelled: bool = False, inputs: Mapping[str, bool] | None = None
) -> bool:
    """Whether GitHub starts ``job`` when the jobs it needs ended as ``results`` says.  A condition with a
    status-check function (here ``!cancelled()``) replaces the implicit ``success()``; one without it keeps it."""
    implicit = not cancelled and all(results[need] == "success" for need in _needs(job))
    condition = JOBS[job].get("if")
    if condition is None:
        return implicit
    atoms = [atom.strip() for atom in str(condition).strip().removeprefix("${{").removesuffix("}}").split("&&")]
    holds = all(_atom_holds(atom, _needs(job), results, cancelled, inputs or {}) for atom in atoms)
    return holds if "!cancelled()" in atoms else implicit and holds


def _all(outcome: str) -> dict[str, str]:
    return dict.fromkeys(JOBS, outcome)


def _ancestors(job: str) -> set[str]:
    found: set[str] = set()
    for need in _needs(job):
        found |= {need} | _ancestors(need)
    return found


def test_every_job_waits_only_for_jobs_that_exist_and_the_jobs_form_no_cycle() -> None:
    for name in JOBS:
        assert set(_needs(name)) <= set(JOBS), name
    done: set[str] = set()
    while len(done) < len(JOBS):
        ready = {name for name in JOBS if name not in done and set(_needs(name)) <= done}
        assert ready, f"jobs that wait for each other: {sorted(set(JOBS) - done)}"
        done |= ready


def test_the_uploads_run_one_job_after_the_other_so_each_snapshot_counts_the_alerts_before_it() -> None:
    assert {name for name in JOBS if _uploads(name) and name != "cleanup"} == set(UPLOADING)
    for previous, name in zip(UPLOADING, UPLOADING[1:], strict=False):
        assert {"preflight", "prepare", previous} <= _ancestors(name), name
    for name in ("probe-first", "probe-second"):  # and one matrix entry at a time within a job
        strategy = JOBS[name]["strategy"]
        assert strategy["max-parallel"] == 1 and strategy["fail-fast"] is False, name


def test_an_upload_that_fails_stops_neither_the_experiments_after_it_nor_the_table() -> None:
    """#376: the upload jobs stay in order but wait for the files being prepared, not for the success of the previous
    upload; the table and the evidence are made after a failed upload."""
    for previous, name in zip(UPLOADING, UPLOADING[1:], strict=False):
        failed = _all("success") | {previous: "failure"}
        assert _runs(name, failed), name
        assert not _runs(name, failed | {"prepare": "failure"}), "no files, no experiment"
        assert not _runs(name, _all("success"), cancelled=True), name
    failed_upload = _all("success") | {"probe-second": "failure"}
    assert _runs("summarize", failed_upload)
    assert not _runs("summarize", failed_upload | {"preflight": "failure"}), "a refused run has nothing to tell"
    assert not _runs("summarize", _all("success"), cancelled=True)
    steps = JOBS["summarize"]["steps"]
    [after] = [step for step in steps if step.get("name") == "Record the alerts of the ref after the run"]
    assert after["continue-on-error"] is True, "context only: its failure must not cost the table"
    [kept] = [step for step in steps if str(step.get("uses", "")).startswith("actions/upload-artifact")]
    assert kept["if"] == "${{ !cancelled() }}", "the evidence is kept even without a table"


def test_the_cleanup_job_runs_after_a_failure_but_not_after_a_cancellation_or_a_refused_start() -> None:
    # A run that preflight refused did not open the alerts that are there, so it closes none of them (#297).
    on, off = {"cleanup": True}, {"cleanup": False}
    ended = _all("success")
    assert set(_needs("cleanup")) == set(JOBS) - {"cleanup"}, "it waits for every other job"
    assert _runs("cleanup", ended, inputs=on)
    assert not _runs("cleanup", ended, inputs=off), "the input turns it off"
    for job in set(JOBS) - {"cleanup", "preflight"}:
        assert _runs("cleanup", ended | {job: "failure"}, inputs=on), f"after {job} failed"
    refused = dict.fromkeys(JOBS, "skipped") | {"preflight": "failure"}
    assert not _runs("cleanup", refused, inputs=on)
    assert not _runs("cleanup", ended, inputs=on, cancelled=True)
    assert not any("if" in step for step in JOBS["cleanup"]["steps"]), "no step of the cleanup is conditional"
    assert not any("inputs.cleanup" in str(job) for name, job in JOBS.items() if name != "cleanup"), (
        "nothing before the cleanup is conditional on it"
    )


def test_a_job_without_a_condition_does_not_run_after_a_failed_job_it_needs() -> None:
    assert _runs("prepare", _all("success"))
    assert not _runs("prepare", _all("success") | {"preflight": "failure"}), "the refusal stops the run"


# --- what each upload sends, to which category, and what is kept of it ---------------------------------------------


def test_no_job_of_the_observation_uploads_twice_to_one_category() -> None:
    """The first real run (issue #149) failed at 'Close the plain alerts': codeql-action/upload-sarif refuses a second
    upload to one category in one job ('only one run of the codeql/analyze or codeql/upload-sarif actions is allowed per
    job per tool/category').  The experiment re-uploads to a category to see whether its alerts stay, and closes each
    category it opened, so the uploads cannot share a job."""
    for job in JOBS:
        for entry in _entries(job):
            categories = [step["with"]["category"] for step in _steps(job, entry) if _is_upload(step)]
            assert len(categories) == len(set(categories)), f"{job} {entry}: {categories}"


def test_the_observation_only_writes_categories_it_owns() -> None:
    categories = _opened() + [step["with"]["category"] for _, step in _uploads("cleanup")]
    assert len(categories) >= 6
    assert all(category.startswith(PREFIX) for category in categories)


def test_the_names_of_the_experiments_are_the_same_in_the_matrices_the_cleanup_and_the_summary() -> None:
    [summarize] = [s for s in JOBS["summarize"]["steps"] if "observe_sarif_alerts.py summarize" in str(s.get("run"))]
    words = _words(summarize["run"], {})
    summary = words[words.index("--names") + 1 : words.index(">")]
    probes = [entry["name"] for entry in _entries("probe-first")]
    assert {entry["name"] for entry in _entries("probe-second")} <= set(probes), "a second upload follows a first one"
    assert len(set(_experiments())) == len(_experiments())
    assert sorted(summary) == sorted(_experiments())
    assert sorted(entry["name"] for entry in _entries("cleanup")) == sorted(_experiments())


def test_the_cleanup_closes_each_category_the_experiments_open_and_only_those() -> None:
    closed = [step["with"]["category"] for _, step in _uploads("cleanup")]
    assert len(closed) == len(set(closed)) and set(closed) == set(_opened())
    assert [step["with"]["sarif_file"] for _, step in _uploads("cleanup")] == ["empty.sarif"] * len(closed)


def test_an_experiment_uploads_as_many_times_as_the_summary_expects() -> None:
    """The table reads one stage for the experiments the script lists as uploading once and two for every other: an
    experiment that uploads otherwise is read wrongly or reported missing."""
    uploads = _opened()
    for name in _experiments():
        assert uploads.count(script.category(name)) == (1 if name in script.ONCE else 2), name
    assert set(uploads) == {script.category(name) for name in _experiments()}


def _recording(job: str, entry: Mapping[str, str]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """The upload step of a job and the two steps after it: the one that records the alerts, the one that keeps them."""
    steps = _steps(job, entry)
    [index] = [i for i, step in enumerate(steps) if _is_upload(step)]
    upload, record, keep = steps[index : index + 3]
    return upload, record, keep


def test_each_upload_is_recorded_and_kept_after_a_failure_under_the_names_the_table_reads() -> None:
    """#376: the snapshot after an upload is bound to that upload (its ``sarif-id`` and the step's outcome) and is
    taken, with the report kept, after a failed upload too.  The table reads ``N-first.sarif`` and ``N-1.json`` (and the
    ``second`` and ``2`` ones), so the report is uploaded and kept under those names."""
    for job in UPLOADING:
        for entry in _entries(job):
            upload, record, keep = _recording(job, entry)
            assert upload["id"] == "upload" and "if" not in upload, job
            assert record["if"] == "${{ !cancelled() }}" and keep["if"] == "${{ !cancelled() }}", job
            assert record["env"] == {
                "SARIF_ID": "${{ steps.upload.outputs.sarif-id }}",
                "UPLOAD_OUTCOME": "${{ steps.upload.outcome }}",
            }, job
            words = _words(record["run"], entry)
            assert words[:3] == ["python3", "scripts/observe_sarif_alerts.py", "snapshot"], job
            options = dict(zip(words[3::2], words[4::2], strict=False))
            assert options["--sarif-id"] == "$SARIF_ID", job
            assert options["--upload-outcome"] == "$UPLOAD_OUTCOME", job
            name, ordinal = options["--name"], {"1": "first", "2": "second"}[options["--stage"]]
            assert upload["with"]["category"] == script.category(name), job
            assert upload["with"]["sarif_file"] == f"{name}-{ordinal}.sarif", job
            assert _lines(keep["with"]["path"])[0] == f"{name}-{ordinal}.sarif", job


def test_the_recording_command_writes_the_snapshot_that_the_job_keeps(tmp_path: Path) -> None:
    """The ``observe_sarif_alerts.py`` command of each recording step is run, against a code scanning that holds
    nothing: the file it writes is the one the job's artifact step lists, so that the table finds it."""

    def nothing(argv: Sequence[str]) -> str:
        return "[]"

    for job in UPLOADING:
        for entry in _entries(job):
            _, record, keep = _recording(job, entry)
            argv = [
                word.replace("$SARIF_ID", "1").replace("$UPLOAD_OUTCOME", "success")
                for word in _words(record["run"], entry)
            ]
            work = tmp_path / job / entry.get("name", "-")
            work.mkdir(parents=True)
            out = argv.index("--out") + 1
            kept = Path(argv[out]) / Path(_lines(keep["with"]["path"])[1]).name
            assert Path(_lines(keep["with"]["path"])[1]) == kept, (
                "the snapshot is kept from the directory it is written to"
            )
            argv[out] = str(work / argv[out])
            script.main(argv[2:], CHECKOUT_ENV, nothing)
            assert (work / kept).is_file(), (job, entry, kept)


# --- which flag, which files ---------------------------------------------------------------------------------------


def _lint_steps(job: str, entry: Mapping[str, str]) -> list[dict[str, Any]]:
    return [step for step in _steps(job, entry) if step.get("uses") == "./"]


def test_the_probes_pass_the_flag_of_their_matrix_entry_and_no_other_job_does_it_by_expression() -> None:
    for job in ("probe-first", "probe-second"):
        [lint] = [step for step in JOBS[job]["steps"] if step.get("uses") == "./"]
        assert lint["with"]["sarif-fingerprints"] == "${{ matrix.flag }}", job
    for job in set(JOBS) - {"probe-first", "probe-second"}:
        assert "matrix.flag" not in str(JOBS[job]), job
    first = {entry["name"]: entry["flag"] for entry in _entries("probe-first")}
    second = {entry["name"]: entry["flag"] for entry in _entries("probe-second")}
    assert second["adopt"] == "true" and first["adopt"] == "false", (
        "the adoption turns the flag on for the second upload"
    )
    assert all(second[n] == first[n] for n in second if n != "adopt"), "the others keep the flag of their first upload"
    for name, flag in first.items():  # `X-plain` is read without the flag, `X-fp` with it
        if name.endswith(("-plain", "-fp")):
            assert flag == str(name.endswith("-fp")).lower(), name


def test_only_the_runs_that_study_the_flag_pass_it_and_the_plain_run_does_not() -> None:
    flags = {
        job: [step["with"].get("sarif-fingerprints") for step in JOBS[job]["steps"] if step.get("uses") == "./"]
        for job in ("plain", "fp", "reserialized", "pair")
    }
    assert flags == {"plain": [None], "fp": ["true"], "reserialized": ["true"], "pair": ["true"]}


def _lint_inputs(job: str, entry: Mapping[str, str]) -> list[str]:
    """The files a job's lint steps read: their ``files`` and the ``--shapes`` given in ``args``."""
    found: list[str] = []
    for step in _lint_steps(job, entry):
        found += _lines(step["with"]["files"])
        words = _lines(step["with"].get("args"))
        found += [path for flag, path in zip(words, words[1:], strict=False) if flag == "--shapes"]
    return found


def test_the_handoff_probes_lint_with_the_shapes_of_their_own_directory() -> None:
    """#368: the handoff inputs share an identity only with the shapes; without them they test nothing."""
    for job in ("probe-first", "probe-second"):
        for entry in _entries(job):
            name = entry["name"]
            shaped = name.startswith(("handoff-", "handback-"))
            assert (_lines(entry.get("args")) == ["--shapes", f"obs/{name}/shapes.ttl"]) == shaped, (job, name)
            [lint] = _lint_steps(job, entry)
            assert lint["with"]["args"] == entry.get("args", ""), (job, name)
            assert lint["with"]["files"] == f"obs/{name}/ontology.ttl", (job, name)


needs_bash = pytest.mark.skipif(
    shutil.which("bash") is None or sys.platform == "win32", reason="the workflow's shell needs bash and symlinks"
)


def _prepared(tmp_path: Path) -> Path:
    """The directory the ``prepare`` job works in once its script has run, in a directory that has the repository's
    ``tests`` (the files it copies).  ``uv run ... python -`` is the interpreter that runs the tests."""
    work = tmp_path / "prepared"
    work.mkdir()
    (work / "tests").symlink_to(ROOT / "tests")
    fake = tmp_path / "bin" / "uv"
    fake.parent.mkdir()
    fake.write_text(f'#!/bin/sh\nwhile [ "$1" != python ]; do shift; done; shift\nexec "{sys.executable}" "$@"\n')
    fake.chmod(0o755)
    [run] = [step["run"] for step in JOBS["prepare"]["steps"] if "run" in step]
    env = {"PATH": f"{fake.parent}:/usr/bin:/bin", "HOME": str(tmp_path)}
    done = subprocess.run(["bash", "-e", "-c", run], cwd=work, env=env, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stdout + done.stderr
    return work


@needs_bash
def test_every_file_an_experiment_lints_is_one_the_prepare_job_or_the_job_itself_makes(tmp_path: Path) -> None:
    """The prepare job's script is run, then, on a fresh copy of what it made (as a job downloads it), each job's own
    file-making steps (a version put in place, a re-serialized file): every file a lint step reads, and every shapes
    file it is given, is there.  A renamed directory or an input that was never copied fails here, not in a run that
    costs a throwaway branch and a day of code scanning."""
    prepared = _prepared(tmp_path)
    for job in UPLOADING:
        for entry in _entries(job):
            fresh = tmp_path / "jobs" / job / entry.get("name", "-")
            shutil.copytree(prepared / "obs", fresh / "obs")
            env = {"PATH": "/usr/bin:/bin", "NAME": entry.get("name", "")}
            for step in _steps(job, entry):
                if "run" in step and "observe_sarif_alerts" not in step["run"]:
                    done = subprocess.run(
                        ["bash", "-e", "-c", step["run"]],
                        cwd=fresh,
                        env=env,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    assert done.returncode == 0, (job, step["name"], done.stderr)
            wanted = _lint_inputs(job, entry)
            assert wanted, job
            for path in wanted:
                assert (fresh / path).is_file(), (job, entry, path)


def test_the_experiments_upload_different_paths_so_that_they_do_not_share_alerts() -> None:
    """Run 46123087281 uploaded one path to two categories, so one alert held an instance of each (#297).  Two uploads
    of one category may read one path (the experiment re-uploads it); no path is read by two categories."""
    categories: dict[str, set[str]] = {}
    for job in UPLOADING:
        for entry, upload in _uploads(job):
            [lint] = [s for s in _lint_steps(job, entry) if s["with"]["sarif-file"] == upload["with"]["sarif_file"]]
            for path in _lines(lint["with"]["files"]):
                categories.setdefault(path, set()).add(upload["with"]["category"])
    assert categories
    assert {path: sorted(held) for path, held in categories.items() if len(held) > 1} == {}
    assert "obs/kitchen.ttl" not in categories, "the first run's shared path"


# --- the page that reports the observation -------------------------------------------------------------------------


def test_the_observation_page_names_the_workflow_and_the_reports_guide_points_to_the_page() -> None:
    page = (ROOT / "docs" / "sarif-fingerprints-observation.md").read_text()
    assert WORKFLOW_FILE.name in page and WORKFLOW_FILE.is_file()
    assert "opt-in in 0.17.0" in page
    reports = (ROOT / "docs" / "reports.md").read_text(encoding="utf-8")
    assert "sarif-fingerprints-observation.md" in reports and "flag stays opt-in" in reports
    for category in re.findall(r"`(ontolint-observe-[\w-]+)`", page):
        assert category in set(_opened()), category


# --- a number's whole history, and the inputs the run linted (#402) --------------------------------------------------


def _second_uploads() -> list[tuple[str, dict[str, str]]]:
    """The jobs and matrix entries that upload an experiment a second time (their snapshot is stage 2)."""
    found = []
    for job in UPLOADING:
        for entry in _entries(job):
            _, record, _ = _recording(job, entry)
            words = _words(record["run"], entry)
            if dict(zip(words[3::2], words[4::2], strict=False))["--stage"] == "2":
                found.append((job, entry))
    return found


def test_the_highest_alert_number_is_recorded_just_before_each_second_upload_and_kept(tmp_path: Path) -> None:
    """The step right before each second upload records the highest number, and the job keeps the file it writes; its
    failure stops nothing (the table reads the numbers it would have settled as unconfirmed).  Two requests each, so a
    run makes two per two-stage experiment, whatever the ref holds: run 51367090830 ran out of its token's budget."""
    calls: list[str] = []

    def answer(argv: Sequence[str]) -> str:
        calls.append(argv[-1])
        return '[{"number": 3, "created_at": "2026-12-01T00:00:00Z"}]'

    seconds, named = _second_uploads(), []
    for job, entry in seconds:
        steps = _steps(job, entry)
        [index] = [i for i, step in enumerate(steps) if _is_upload(step)]
        mark, keep = steps[index - 1], _recording(job, entry)[2]
        assert mark["continue-on-error"] is True and "if" not in mark, job
        words = _words(mark["run"], entry)
        assert words[:3] == ["python3", "scripts/observe_sarif_alerts.py", "watermark"], job
        name = dict(zip(words[3::2], words[4::2], strict=False))["--name"]
        named.append(name)
        assert script.category(name) == steps[index]["with"]["category"], job
        work = tmp_path / job / name
        words[words.index("--out") + 1] = str(work / "snapshots")
        assert script.main(words[2:], CHECKOUT_ENV, answer) == 0
        assert f"snapshots/{name}-watermark.json" in _lines(keep["with"]["path"]), job
        assert (work / "snapshots" / f"{name}-watermark.json").is_file(), job
    assert sorted(named) == sorted(name for name in _experiments() if name not in script.ONCE)
    assert len(calls) == 2 * len(seconds) == 20


def test_the_summary_compares_the_hosted_reports_with_the_findings_pinned_for_every_two_stage_experiment() -> None:
    [summarize] = [s for s in JOBS["summarize"]["steps"] if "observe_sarif_alerts.py summarize" in str(s.get("run"))]
    words = _words(summarize["run"], {})
    pinned = ROOT / words[words.index("--pinned") + 1]

    pins = script._pins(pinned)

    assert pins is not None
    assert sorted(pins) == sorted(name for name in _experiments() if name not in script.ONCE)
