"""The GitHub Action (``action.yml`` and ``action/entrypoint.py``): its inputs, its run, its pins.

The Action runs in other people's CI, so these tests pin what it must never do: install anything but one
hashed, exact version, interpolate an input into a shell, let ontolint's output become a workflow command,
hand the child process the caller's secrets, or write outside the workspace.
"""

# ruff: noqa: PLR2004

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest
import yaml

from ontolint import main
from ontolint.reporting import MARKDOWN_MAX_BYTES

ROOT = Path(__file__).parent.parent
FIXTURES = Path(__file__).parent / "fixtures"
SCRIPT = ROOT / "action" / "entrypoint.py"
spec = importlib.util.spec_from_file_location("entrypoint", SCRIPT)
assert spec is not None
assert spec.loader is not None
entrypoint = importlib.util.module_from_spec(spec)
sys.modules["entrypoint"] = entrypoint
spec.loader.exec_module(entrypoint)

ACTION = (ROOT / "action.yml").read_text()
WORKFLOWS = ROOT / ".github" / "workflows"
SHA_PIN = re.compile(r"uses: (?P<repo>[\w./-]+)@(?P<sha>[0-9a-f]{40}) # v\d+\.\d+\.\d+\n")
USES = re.compile(r"^\s*(?:- )?uses: (?P<what>\S+)", re.MULTILINE)
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
KITCHEN, CLEAN = str(FIXTURES / "kitchen_sink.ttl"), str(FIXTURES / "clean.ttl")  # the files, to lint directly
KITCHEN_NAME, CLEAN_NAME = "kitchen_sink.ttl", "clean.ttl"  # their copies in a workspace


def _env(workspace: Path, **inputs: str) -> dict[str, str]:
    """The environment a step gets: one ``INPUT_*`` per input, plus the files the runner points at."""
    for name in (KITCHEN_NAME, CLEAN_NAME):  # `files` must be inside the workspace
        shutil.copy(FIXTURES / name, workspace / name)
    env = {
        "INPUT_FILES": CLEAN_NAME,
        "INPUT_ARGS": "",
        "INPUT_FAIL_ON": "",
        "INPUT_SARIF_FILE": "ontolint.sarif",
        "INPUT_SUMMARY": "true",
        "GITHUB_WORKSPACE": str(workspace),
        "RUNNER_TEMP": str(workspace),
        "GITHUB_OUTPUT": str(workspace / "github_output"),
        "GITHUB_STEP_SUMMARY": str(workspace / "step_summary"),
    }
    env.update({f"INPUT_{name.upper()}": value for name, value in inputs.items()})
    return env


def _outputs(workspace: Path) -> dict[str, str]:
    text = (workspace / "github_output").read_text()
    return dict(line.split("=", 1) for line in text.splitlines())


def _stub(tmp_path: Path, body: str) -> list[str]:
    """A stand-in for ``python -m ontolint``: it receives the argv the Action builds."""
    script = tmp_path / "stub.py"
    script.write_text("import os, sys\n" + body)
    return [sys.executable, str(script)]


# -- the version the Action installs -------------------------------------------------------------


def test_the_action_installs_the_version_of_the_checkout_it_was_pinned_to() -> None:
    assert entrypoint.pinned_version(ROOT) == VERSION


@pytest.mark.parametrize("version", ["0.1", "1.2.3rc1", "1.2.3.dev0", "latest", "1.2.3 --pre", ">=1"])
def test_only_an_exact_release_version_is_installed(tmp_path: Path, version: str) -> None:
    (tmp_path / "pyproject.toml").write_text(f'[project]\nname = "ontolint"\nversion = "{version}"\n')
    with pytest.raises(entrypoint.InputError, match="exact release version"):
        entrypoint.pinned_version(tmp_path)


def _pypi(version: str, wheel: bytes, **changes: object) -> Callable[[str], bytes]:
    """A stand-in for the network: PyPI's JSON for ``version`` and the wheel it lists."""
    name = f"ontolint-{version}-py3-none-any.whl"
    url = f"https://files.pythonhosted.org/packages/ab/cd/{name}"
    entry = {
        "filename": name,
        "packagetype": "bdist_wheel",
        "url": url,
        "digests": {"sha256": hashlib.sha256(wheel).hexdigest()},
    } | changes
    page = json.dumps({"urls": [entry]}).encode()
    return lambda requested: {entrypoint.PYPI_JSON.format(version=version): page, url: wheel}[requested]


def test_the_wheel_is_downloaded_from_pypi_and_checked_against_the_digest_it_lists(tmp_path: Path) -> None:
    path = entrypoint.release_wheel("1.2.3", tmp_path, _pypi("1.2.3", b"wheel bytes"))
    assert path == tmp_path / "ontolint-1.2.3-py3-none-any.whl"
    assert path.read_bytes() == b"wheel bytes"


def test_a_wheel_that_differs_from_the_listed_digest_is_refused(tmp_path: Path) -> None:
    fetch = _pypi("1.2.3", b"wheel bytes", digests={"sha256": "0" * 64})
    with pytest.raises(entrypoint.InputError, match="does not match the sha256"):
        entrypoint.release_wheel("1.2.3", tmp_path, fetch)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"url": "https://evil.test/ontolint-1.2.3-py3-none-any.whl"}, "not from https://files.pythonhosted.org/"),
        ({"packagetype": "sdist"}, "expected exactly one"),
        ({"filename": "ontolint-1.2.3-cp313-cp313-linux_x86_64.whl"}, "expected exactly one"),
    ],
)
def test_only_the_universal_wheel_on_the_pypi_file_host_is_taken(tmp_path: Path, changes: dict, message: str) -> None:
    with pytest.raises(entrypoint.InputError, match=re.escape(message)):
        entrypoint.release_wheel("1.2.3", tmp_path, _pypi("1.2.3", b"x", **changes))


def test_the_attestation_must_name_this_repository_and_the_file_that_is_installed(tmp_path: Path) -> None:
    wheel = tmp_path / "ontolint-1.2.3-py3-none-any.whl"
    assert entrypoint.verify_command("/v/pypi-attestations", wheel) == [
        "/v/pypi-attestations",
        "verify",
        "pypi",
        "--repository",
        "https://github.com/arnaudgelas/ontolint",
        str(wheel),
    ]
    assert entrypoint.install_command("uv", "/venv/bin/python", wheel) == [
        "uv",
        "pip",
        "install",
        "--python",
        "/venv/bin/python",
        "--no-deps",
        "--no-index",
        str(wheel),
    ]


def _install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, verify_code: int) -> tuple[int, list[list[str]]]:
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setattr(entrypoint, "_fetch", _pypi(VERSION, b"wheel bytes"))
    ran: list[list[str]] = []

    def run(argv: list[str]) -> int:
        ran.append(list(argv))
        return verify_code if "verify" in argv else 0

    return entrypoint.install(ROOT, "/venv/bin/python", "/v/pypi-attestations", run), ran


def test_the_wheel_is_installed_only_after_its_attestation_verified_and_from_the_verified_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code, ran = _install(tmp_path, monkeypatch, 0)
    assert code == 0
    assert [argv[1] for argv in ran] == ["verify", "pip"]
    assert ran[0][-1] == ran[1][-1]  # the file checked is the file installed
    assert ran[1][-1].endswith(f"ontolint-{VERSION}-py3-none-any.whl")


def test_a_wheel_whose_attestation_does_not_verify_is_never_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, ran = _install(tmp_path, monkeypatch, 1)
    assert code == 1
    assert [argv[1] for argv in ran] == ["verify"]
    assert "::error::ontolint action: the PyPI attestation of ontolint-" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("file", "selection", "excluded"),
    [
        ("requirements.txt", ["--no-dev"], "ontolint"),
        ("verify-requirements.txt", ["--only-group", "release"], "pypi-attestations"),
    ],
)
def test_dependencies_come_from_the_hash_locked_files_and_they_match_the_lock(
    file: str, selection: list[str], excluded: str
) -> None:
    if shutil.which("uv") is None:
        pytest.skip("uv is not installed")
    exported = subprocess.run(  # noqa: S603 -- fixed argv.
        ["uv", "export", "--frozen", *selection, "--no-emit-project", "--format", "requirements-txt", "--no-header"],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert (ROOT / "action" / file).read_text() == exported, (
        f"action/{file} is out of step with uv.lock: regenerate it with the commands in docs/releasing.md"
    )
    assert "--hash=sha256:" in exported
    # Every requirement line carries hashes, so --require-hashes accepts the file.
    hashed = r"^[A-Za-z][^\n]*==[^\n]*\\\n(?:    --hash=sha256:[0-9a-f]{64}(?: \\)?\n)+"
    entries = re.findall(hashed, exported, re.MULTILINE)
    assert len(entries) == len(re.findall(r"^[A-Za-z][^\n]*==", exported, re.MULTILINE))
    if excluded == "ontolint":
        assert not [line for line in exported.splitlines() if line.startswith("ontolint")], "not the project itself"
    else:
        assert exported.count(f"\n{excluded}==") + exported.startswith(f"{excluded}==") == 1


# -- the inputs ----------------------------------------------------------------------------------


def test_a_default_run_asks_for_one_run_that_writes_the_sarif_report_and_the_summary(tmp_path: Path) -> None:
    settings = entrypoint.read_settings(_env(tmp_path, files="a.ttl\nb.ttl", args="--profile\nstrict"))
    assert settings.files == ["a.ttl", "b.ttl"]
    assert entrypoint.run_command(["py", "-m", "ontolint"], settings, Path("out.md")) == [
        "py",
        "-m",
        "ontolint",
        "a.ttl",
        "b.ttl",
        "--profile",
        "strict",
        "--format",
        "sarif",
        "--output",
        str(settings.sarif_file),
        "--also-write",
        "markdown=out.md",
    ]


def test_without_a_summary_the_run_asks_for_no_second_report(tmp_path: Path) -> None:
    settings = entrypoint.read_settings(_env(tmp_path, summary="false"))
    assert "--also-write" not in entrypoint.run_command(["x"], settings, None)


def test_fail_on_is_passed_only_when_set(tmp_path: Path) -> None:
    unset = entrypoint.read_settings(_env(tmp_path))
    assert "--fail-on" not in entrypoint.run_command(["x"], unset, None)
    chosen = entrypoint.read_settings(_env(tmp_path, fail_on="warning"))
    command = entrypoint.run_command(["x"], chosen, None)
    assert command[command.index("--fail-on") : command.index("--fail-on") + 2] == ["--fail-on", "warning"]


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("files", "", "files"),
        ("files", "  \n\n", "files"),
        ("files", "-x.ttl", "starts with '-'"),
        ("files", "a.ttl\n--select", "starts with '-'"),
        ("files", "a\x00b.ttl", "control character"),
        ("files", "a\x1b[31m.ttl", "control character"),
        ("fail_on", "sometimes", "fail-on"),
        ("summary", "yes", "summary"),
        ("sarif_fingerprints", "yes", "sarif-fingerprints"),
        ("args", "--sarif-fingerprints", "--sarif-fingerprints"),
        ("sarif_file", "", "sarif-file"),
        ("sarif_file", "../escape.sarif", "outside the workspace"),
        ("sarif_file", "/etc/cron.d/x", "outside the workspace"),
        ("sarif_file", "out/../../x", "outside the workspace"),
        ("sarif_file", "a\nb", "exactly one path"),
        ("args", "--format\njson", "--format"),
        ("args", "--format=json", "--format"),
        ("args", "--form=json", "is not allowed"),
        ("args", "--output=x", "--output"),
        ("args", "--also-write=markdown=x.md", "--also-write"),
        ("args", "--also-write\nsarif=x.sarif", "--also-write"),
        ("args", "--also\nx", "is not allowed"),
        ("args", "--out\nx", "is not allowed"),
        ("args", "--list-rules", "--list-rules"),
        ("args", "--explain\nSEC001", "--explain"),
        ("args", "--version", "--version"),
        ("args", "--measurements", "--measurements"),
    ],
)
def test_inputs_that_would_break_the_action_are_refused(tmp_path: Path, name: str, value: str, message: str) -> None:
    with pytest.raises(entrypoint.InputError, match=re.escape(message)):
        entrypoint.read_settings(_env(tmp_path, **{name: value}))


def test_a_report_inside_the_workspace_is_accepted_even_when_nested(tmp_path: Path) -> None:
    settings = entrypoint.read_settings(_env(tmp_path, sarif_file="reports/out.sarif"))
    assert settings.sarif_file == (tmp_path / "reports" / "out.sarif").resolve()


@pytest.mark.parametrize("name", ["../outside.ttl", "/etc/hosts", "sub/../../outside.ttl", "ok.ttl\n../outside.ttl"])
def test_an_input_file_outside_the_workspace_is_refused(tmp_path: Path, name: str) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (tmp_path / "outside.ttl").write_text("")
    with pytest.raises(entrypoint.InputError, match="outside the workspace"):
        entrypoint.read_settings(_env(workspace, files=name))


def test_a_symlink_cannot_carry_an_input_file_out_of_the_workspace(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (tmp_path / "secret.ttl").write_text("")
    (workspace / "link.ttl").symlink_to(tmp_path / "secret.ttl")
    (workspace / "dir").symlink_to(tmp_path, target_is_directory=True)
    for name in ("link.ttl", "dir/secret.ttl", "dir"):
        with pytest.raises(entrypoint.InputError, match="outside the workspace"):
            entrypoint.read_settings(_env(workspace, files=name))


def test_input_files_inside_the_workspace_are_accepted_as_written(tmp_path: Path) -> None:
    (tmp_path / "modules").mkdir()
    settings = entrypoint.read_settings(_env(tmp_path, files="./a.ttl\nmodules/\nnot/yet/there.ttl\n."))
    assert settings.files == ["./a.ttl", "modules/", "not/yet/there.ttl", "."]


def test_a_symlink_cannot_carry_the_report_out_of_the_workspace(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(entrypoint.InputError, match="outside the workspace"):
        entrypoint.read_settings(_env(workspace, sarif_file="link/out.sarif"))


# -- the run -------------------------------------------------------------------------------------


def test_a_run_writes_the_sarif_report_the_summary_and_the_outputs(tmp_path: Path) -> None:
    code = entrypoint.run(entrypoint.read_settings(_env(tmp_path, files=KITCHEN_NAME, fail_on="error")))
    assert code == main([KITCHEN, "--fail-on", "error", "--format", "json", "--output", str(tmp_path / "j")]) == 1
    sarif = json.loads((tmp_path / "ontolint.sarif").read_text())
    assert sarif["version"] == "2.1.0"
    assert sarif["runs"][0]["results"]
    summary = (tmp_path / "step_summary").read_text()
    assert summary.startswith("## ontolint ")
    assert "**Failed**" in summary
    outputs = _outputs(tmp_path)
    assert outputs["exit-code"] == "1"
    assert outputs["sarif-file"] == str(tmp_path / "ontolint.sarif")
    assert Path(outputs["summary-file"]).read_text() == summary


def test_a_clean_run_exits_zero(tmp_path: Path) -> None:
    assert entrypoint.run(entrypoint.read_settings(_env(tmp_path, fail_on="never"))) == 0
    assert _outputs(tmp_path)["exit-code"] == "0"


def test_the_summary_is_appended_not_replaced(tmp_path: Path) -> None:
    (tmp_path / "step_summary").write_text("earlier step\n")
    entrypoint.run(entrypoint.read_settings(_env(tmp_path)))
    text = (tmp_path / "step_summary").read_text()
    assert text.startswith("earlier step\n")
    assert "## ontolint " in text


def test_the_summary_can_be_switched_off_and_the_sarif_report_stays(tmp_path: Path) -> None:
    entrypoint.run(entrypoint.read_settings(_env(tmp_path, summary="false")))
    assert not (tmp_path / "step_summary").exists()
    assert (tmp_path / "ontolint.sarif").exists()
    assert _outputs(tmp_path)["summary-file"] == ""


def test_without_a_summary_file_the_run_still_lints_and_says_so(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = _env(tmp_path)
    del env["GITHUB_STEP_SUMMARY"]
    assert entrypoint.run(entrypoint.read_settings(env)) == 0
    assert "GITHUB_STEP_SUMMARY is not set" in capsys.readouterr().out


def test_ontolint_runs_in_the_workspace_the_input_files_were_checked_against(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    command = _stub(tmp_path, f"open({str(tmp_path / 'cwd')!r}, 'w').write(os.getcwd())\nsys.exit(0)\n")
    entrypoint.run(entrypoint.read_settings(_env(workspace)), command)
    assert Path((tmp_path / "cwd").read_text()).resolve() == workspace.resolve()


def test_a_tool_failure_is_exit_two_and_still_writes_the_outputs(tmp_path: Path) -> None:
    code = entrypoint.run(entrypoint.read_settings(_env(tmp_path, files=str(tmp_path / "missing.ttl"))))
    assert code == 2
    assert _outputs(tmp_path)["exit-code"] == "2"


def test_ontolint_is_invoked_once_with_both_reports_asked_for(tmp_path: Path) -> None:
    command = _stub(
        tmp_path,
        f"open({str(tmp_path / 'log')!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
        "out = sys.argv[sys.argv.index('--output') + 1]\n"
        "open(out, 'w').write('x')\n"
        "also = sys.argv[sys.argv.index('--also-write') + 1].split('=', 1)[1]\n"
        "open(also, 'w').write('summary\\n')\n"
        "sys.exit(1)\n",
    )
    settings = entrypoint.read_settings(_env(tmp_path))
    assert entrypoint.run(settings, command, {}) == 1, "the exit status is the one run's own"
    assert len((tmp_path / "log").read_text().splitlines()) == 1
    assert (tmp_path / "ontolint.sarif").read_text() == "x"
    assert (tmp_path / "step_summary").read_text() == "summary\n"


def test_a_failing_run_still_writes_the_outputs(tmp_path: Path) -> None:
    command = _stub(tmp_path, "sys.exit(2)\n")
    assert entrypoint.run(entrypoint.read_settings(_env(tmp_path)), command, {}) == 2
    outputs = _outputs(tmp_path)
    assert outputs["exit-code"] == "2" and outputs["summary-file"] == ""


def test_ontolint_output_cannot_inject_workflow_commands(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    command = _stub(
        tmp_path,
        "print('::set-env name=PWNED::1', flush=True)\nprint('::error::hostile', file=sys.stderr, flush=True)\n"
        "out = sys.argv[sys.argv.index('--output') + 1]\nopen(out, 'w').write('x')\n",
    )
    entrypoint.run(entrypoint.read_settings(_env(tmp_path)), command)
    captured = capfd.readouterr()
    assert captured.err == "", "stderr is merged into stdout so the runner sees one ordered stream"
    lines = captured.out.splitlines()
    stops = [line for line in lines if line.startswith("::stop-commands::")]
    assert len(stops) == 1  # one around the one run
    assert len(set(stops)) == 1
    for stop in stops:
        token = stop.removeprefix("::stop-commands::")
        assert len(token) >= 32
        begin, end = lines.index(stop), lines.index(f"::{token}::")
        assert lines[begin + 1 : end] == ["::set-env name=PWNED::1", "::error::hostile"]


# -- one run gives what the two runs of 0.18.0 gave (issue #190) ----------------------------------


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A workspace the run starts in, with the files the cases lint."""
    shutil.copy(FIXTURES / "broken.ttl", tmp_path / "broken.ttl")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _two_runs(
    workspace: Path, files: list[str], *, fingerprints: bool = False, fail_on: str = "error"
) -> tuple[int, bytes | None, bytes | None]:
    """What the Action did before #190: ontolint once per format, the worse exit status kept."""
    summary, sarif = workspace / "two-runs.md", workspace / "two-runs.sarif"
    first = main([*files, "--fail-on", fail_on, "--format", "markdown", "--output", str(summary)])
    flag = ["--sarif-fingerprints"] if fingerprints else []  # the SARIF run only, as the Action passed it
    second = main([*files, *flag, "--fail-on", fail_on, "--format", "sarif", "--output", str(sarif)])
    return (
        max(first, second),
        summary.read_bytes() if summary.exists() else None,
        sarif.read_bytes() if sarif.exists() else None,
    )


@pytest.mark.parametrize(
    ("files", "fingerprints", "fail_on"),
    [
        ([CLEAN_NAME], False, "error"),
        ([KITCHEN_NAME], False, "error"),
        ([KITCHEN_NAME], False, "never"),
        ([KITCHEN_NAME, CLEAN_NAME], False, "warning"),
        (["missing.ttl"], False, "error"),
        (["broken.ttl", CLEAN_NAME], False, "error"),
        ([KITCHEN_NAME], True, "error"),
    ],
    ids=["clean", "findings", "findings, never", "two files", "exit 2", "one broken", "fingerprints"],
)
def test_one_run_writes_the_reports_and_the_exit_status_the_two_runs_wrote(
    workspace: Path, capsys: pytest.CaptureFixture[str], files: list[str], fingerprints: bool, fail_on: str
) -> None:
    inputs = {"fail_on": fail_on, "files": "\n".join(files), "sarif_fingerprints": str(fingerprints).lower()}
    env = _env(workspace, **inputs)  # copies the fixtures into the workspace, where both flows read them
    code, markdown, sarif = _two_runs(workspace, files, fingerprints=fingerprints, fail_on=fail_on)
    capsys.readouterr()

    one = entrypoint.run(entrypoint.read_settings(env))

    capsys.readouterr()
    assert one == code
    written, appended = workspace / "ontolint.sarif", workspace / "step_summary"
    assert (written.read_bytes() if written.exists() else None) == sarif
    assert (appended.read_bytes() if appended.exists() else None) == markdown


def test_the_summary_of_thousands_of_findings_is_what_it_was_and_fits_the_step_summary(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Six thousand findings: the summary lists the first of them and stays far under ``MARKDOWN_MAX_BYTES``, the cap
    GitHub's step summary limit (1 MiB) is met with.  The byte cap itself is tested with the report (test_cli_markdown);
    here the file the run writes beside the SARIF report is the file the Markdown run wrote."""
    lines = ["@prefix owl: <http://www.w3.org/2002/07/owl#> .", "@prefix : <https://example.test/onto#> .", ""]
    lines += ["<https://example.test/onto> a owl:Ontology ."] + [f":C{i} a owl:Class ." for i in range(6000)]
    (workspace / "big.ttl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    env = _env(workspace, files="big.ttl")
    _, markdown, _ = _two_runs(workspace, ["big.ttl"])
    capsys.readouterr()

    entrypoint.run(entrypoint.read_settings(env))

    appended = (workspace / "step_summary").read_bytes()
    assert 0 < len(appended) <= MARKDOWN_MAX_BYTES
    assert appended == markdown


def test_a_quality_baseline_without_a_delta_budget_reaches_the_summary(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """#367: the Action's one run is SARIF with ``--also-write markdown``, and the CLI accepts ``--quality-baseline``
    when any report of the run can show the comparison.  The two runs it replaced exited 2 on the SARIF run; the one run
    lints, and its summary is the Markdown a run of its own prints, comparison included."""
    env = _env(workspace, files=KITCHEN_NAME, fail_on="never", args="--quality-baseline\nquality.json")
    assert main([KITCHEN_NAME, "--write-quality-snapshot", "quality.json"]) in (0, 1)
    flag = ["--quality-baseline", "quality.json", "--fail-on", "never"]
    assert main([KITCHEN_NAME, *flag, "--format", "markdown", "--output", "alone.md"]) == 0
    capsys.readouterr()

    one = entrypoint.run(entrypoint.read_settings(env))

    capsys.readouterr()
    assert one == 0
    assert (workspace / "ontolint.sarif").is_file()
    markdown = (workspace / "alone.md").read_text()
    assert "### Quality against the baseline" in markdown
    assert (workspace / "step_summary").read_text() == markdown
    assert Path(_outputs(workspace)["summary-file"]).read_text() == markdown


def test_the_release_runs_the_action_with_its_summary_so_the_tag_proves_the_one_run() -> None:
    """The **Action** job of the release is the hosted run of the Action against the wheel just published
    (docs/releasing.md).  With the summary on, the one run passes ``--also-write``, the option an older wheel lacks
    (#342), and the job checks both files; ``summary: false`` would leave that option untried.

    Read as YAML, not as text: the job runs after the attestation check and unconditionally, the step that runs the
    Action asks for the summary, and the step after it, also unconditional, reads that step's two files and its
    exit code.  A later step cannot read the step's own job summary, so ``summary-file``, the bytes the Action
    appended, is what it checks."""
    job = yaml.safe_load((WORKFLOWS / "release.yml").read_text())["jobs"]["action"]
    assert job["needs"] == "verify" and "if" not in job and "continue-on-error" not in job
    steps = job["steps"]
    [index] = [i for i, step in enumerate(steps) if str(step.get("uses", "")).startswith("arnaudgelas/ontolint@v")]
    action = steps[index]
    assert action["with"]["summary"] == "true"
    assert "if" not in action and "continue-on-error" not in action
    [check] = steps[index + 1 :]
    assert "if" not in check and "continue-on-error" not in check
    outputs = f"steps.{action['id']}.outputs."
    assert {name: value.strip("${} ") for name, value in check["env"].items()} == {
        "SARIF": outputs + "sarif-file",
        "SUMMARY": outputs + "summary-file",
        "EXIT_CODE": outputs + "exit-code",
    }
    script = check["run"]
    for name in ("SARIF", "SUMMARY", "EXIT_CODE"):
        assert f'assert os.environ["{name}"]' in script or f'open(os.environ["{name}"])' in script, name
    assert 'summary.startswith("## ontolint ")' in script and "assert results" in script


def test_the_child_gets_no_secret_of_the_caller(tmp_path: Path) -> None:
    command = _stub(
        tmp_path,
        "out = sys.argv[sys.argv.index('--output') + 1]\n"
        "open(out, 'w').write(repr(sorted(k for k in os.environ if k.startswith(('GITHUB_', 'INPUT_', 'ACTIONS_')))"
        " + [os.environ.get('TOKEN', '-'), os.environ.get('PATH', '-')]))\n",
    )
    env = _env(tmp_path) | {
        "TOKEN": "s3cret",
        "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "oidc",
        "GITHUB_TOKEN": "t",
        "PATH": "/p",
    }
    entrypoint.run(entrypoint.read_settings(env), command, env)
    seen = (tmp_path / "ontolint.sarif").read_text()
    assert seen == "[" + "'-', '/p'" + "]"


def test_the_environment_given_to_the_child_is_an_allow_list() -> None:
    env = {"PATH": "/bin", "HOME": "/h", "LANG": "C", "SECRET": "x", "GITHUB_TOKEN": "y", "INPUT_FILES": "z"}
    assert entrypoint.child_environment(env) == {"PATH": "/bin", "HOME": "/h", "LANG": "C", "PYTHONUTF8": "1"}


# -- the entry point -----------------------------------------------------------------------------


def test_main_reports_a_bad_input_as_an_escaped_error_annotation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for key, value in _env(tmp_path, files="-100%\nx").items():
        monkeypatch.setenv(key, value)
    assert entrypoint.main(["run"]) == 2
    assert (
        capsys.readouterr().out
        == "::error::ontolint action: files: '-100%25' starts with '-' and would be read as an option\n"
    )


def test_a_message_that_would_start_a_command_is_escaped(capsys: pytest.CaptureFixture[str]) -> None:
    assert entrypoint._escape_data("a%b\r\nc") == "a%25b%0D%0Ac"
    assert capsys.readouterr().out == ""


def test_main_refuses_an_unknown_command(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        entrypoint.main(["publish"])
    assert raised.value.code == 2
    assert "usage" in capsys.readouterr().err


def test_main_install_needs_the_verifier(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("ONTOLINT_ACTION_ROOT", str(ROOT))
    monkeypatch.delenv("ONTOLINT_VERIFIER", raising=False)
    assert entrypoint.main(["install"]) == 2
    assert "ONTOLINT_VERIFIER" in capsys.readouterr().out


def test_main_install_reports_a_network_failure_as_an_error_annotation(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def down(url: str) -> bytes:
        raise OSError("network is down")

    monkeypatch.setattr(entrypoint, "_fetch", down)
    monkeypatch.setenv("ONTOLINT_ACTION_ROOT", str(ROOT))
    monkeypatch.setenv("ONTOLINT_VERIFIER", "/v/pypi-attestations")
    assert entrypoint.main(["install"]) == 2
    assert capsys.readouterr().out.startswith("::error::ontolint action: network is down")


def test_fetch_refuses_a_url_that_is_not_https() -> None:
    with pytest.raises(entrypoint.InputError, match="not https"):
        entrypoint._fetch("http://pypi.org/pypi/ontolint/1.2.3/json")


# -- the definition ------------------------------------------------------------------------------


def test_action_yml_is_a_composite_action_with_documented_inputs_and_outputs() -> None:
    assert re.search(r"^runs:\n  using: composite$", ACTION, re.MULTILINE)
    for name in ("files", "args", "fail-on", "sarif-file", "summary", "sarif-fingerprints"):
        assert re.search(rf"^  {name}:\n    description: .+", ACTION, re.MULTILINE), name
    for name in ("sarif-file", "summary-file", "exit-code"):
        assert re.search(rf"^  {name}:\n    description: .+\n    value: .+", ACTION, re.MULTILINE), name
    assert re.search(r"^  files:\n(?:    .+\n)*    required: true", ACTION, re.MULTILINE)


MARKETPLACE_COLOURS = {"white", "black", "yellow", "blue", "green", "orange", "red", "purple", "gray-dark"}


def test_action_yml_carries_the_branding_the_marketplace_listing_shows() -> None:
    """The listing's icon (a Feather icon name) and badge colour (one of the nine the Marketplace accepts)."""
    branding = re.search(
        r"^branding:\n  icon: (?P<icon>[a-z0-9-]+)\n  color: (?P<color>[a-z-]+)$", ACTION, re.MULTILINE
    )
    assert branding, "action.yml has a branding block"
    assert branding["color"] in MARKETPLACE_COLOURS


def test_action_yml_pins_the_same_uv_as_the_workflows() -> None:
    ci = (WORKFLOWS / "ci.yml").read_text()
    pin = re.search(r"astral-sh/setup-uv@\w{40} # v[\d.]+", ci)
    assert pin is not None
    assert pin.group(0) in ACTION
    version = re.search(r'uv-version: "([\d.]+)"|version: "([\d.]+)"', ci)
    assert version is not None
    assert f'version: "{version.group(1) or version.group(2)}"' in ACTION


def _run_scripts() -> list[str]:
    return re.findall(r"^ +run: \|\n((?:(?: {8,}).*\n|\n)+)", ACTION, re.MULTILINE)


def test_no_expression_is_interpolated_into_a_shell_script() -> None:
    scripts = _run_scripts()
    assert len(scripts) == 3  # the refusal, the install, the run
    assert all("${{" not in script for script in scripts)
    assert len(re.findall(r"^ +run: ", ACTION, re.MULTILINE)) == len(scripts), "every run is a block scalar"


def test_inputs_reach_the_entry_point_only_through_the_environment() -> None:
    expressions = re.findall(r"\$\{\{ (.+?) \}\}", ACTION)
    assert sorted(e for e in expressions if e.startswith("inputs.")) == [
        "inputs.args",
        "inputs.fail-on",
        "inputs.files",
        "inputs.sarif-file",
        "inputs.sarif-fingerprints",
        "inputs.summary",
    ]
    for name in re.findall(r"^ +(\w+): \$\{\{ inputs\.", ACTION, re.MULTILINE):
        assert name.startswith("INPUT_")


def test_the_action_asks_for_no_secret_and_echoes_none() -> None:
    assert "secrets." not in ACTION
    assert "github.token" not in ACTION
    assert "GITHUB_TOKEN" not in ACTION
    assert "set -x" not in ACTION
    assert not re.search(r"\becho\b.*\$\{?(INPUT|GITHUB_TOKEN)", ACTION)


def test_the_action_never_installs_the_latest_or_from_anywhere_but_the_lock_and_the_pin() -> None:
    assert "--require-hashes" in ACTION
    assert "action/requirements.txt" in ACTION
    assert "action/verify-requirements.txt" in ACTION
    assert "ONTOLINT_VERIFIER" in ACTION
    assert "--upgrade" not in ACTION
    assert "git+" not in ACTION
    assert "@latest" not in ACTION


def test_the_release_proves_the_action_at_the_tag_it_is_publishing() -> None:
    release = (WORKFLOWS / "release.yml").read_text()
    pin = re.search(r"uses: arnaudgelas/ontolint@v(\d+\.\d+\.\d+)\n", release)
    assert pin is not None, "release.yml must run the Action at the new tag"
    assert pin.group(1) == VERSION, "scripts/bump_version.py rewrites this pin; run it for the release"
    assert re.search(r"^  action:\n(?:.*\n)*?    needs: verify$", release, re.MULTILINE)


def test_the_release_job_that_runs_the_action_has_read_only_permissions() -> None:
    release = (WORKFLOWS / "release.yml").read_text()
    job = re.search(r"^  action:\n((?:    .*\n|\n)+)", release, re.MULTILINE)
    assert job is not None
    assert "security-events" not in job.group(1)
    assert "write" not in job.group(1)


@pytest.mark.skipif(shutil.which("actionlint") is None, reason="actionlint is not installed")
def test_the_workflows_pass_actionlint() -> None:
    result = subprocess.run(  # noqa: S603 -- fixed argv.
        ["actionlint", *map(str, sorted(WORKFLOWS.glob("*.yml")))],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.skipif(shutil.which("shellcheck") is None, reason="shellcheck is not installed")
def test_the_shell_in_the_action_passes_shellcheck(tmp_path: Path) -> None:
    scripts = _run_scripts()
    assert scripts
    for index, script in enumerate(scripts):
        path = tmp_path / f"step{index}.sh"
        path.write_text("#!/usr/bin/env bash\n" + "\n".join(line[8:] for line in script.splitlines()) + "\n")
        result = subprocess.run(["shellcheck", str(path)], capture_output=True, text=True, check=False)  # noqa: S603, S607
        assert result.returncode == 0, result.stdout


def test_sarif_fingerprints_are_passed_to_the_run_only_when_asked_for(tmp_path: Path) -> None:
    on = entrypoint.read_settings(_env(tmp_path, sarif_fingerprints="true"))
    off = entrypoint.read_settings(_env(tmp_path))
    assert "--sarif-fingerprints" in entrypoint.run_command(["x"], on, Path("o.md"))
    assert "--sarif-fingerprints" not in entrypoint.run_command(["x"], off, Path("o.md"))


def test_a_run_with_sarif_fingerprints_writes_them(tmp_path: Path) -> None:
    entrypoint.run(entrypoint.read_settings(_env(tmp_path, files=KITCHEN_NAME, sarif_fingerprints="true")))
    results = json.loads((tmp_path / "ontolint.sarif").read_text())["runs"][0]["results"]
    assert results
    assert all("ontolintIdentity/v2" in r["partialFingerprints"] for r in results)


# --- the manual experiment of issue #149 -----------------------------------------------------------------------

OBSERVE = (WORKFLOWS / "observe-sarif-fingerprints.yml").read_text()


def test_the_observation_workflow_is_manual_and_can_be_run_only_from_a_dispatch() -> None:
    triggers = OBSERVE.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    assert triggers.strip().splitlines()[0] == "workflow_dispatch:"
    assert not re.search(r"^  (push|pull_request|schedule|workflow_run|issue_comment)", triggers, re.MULTILINE)


def test_the_observation_workflow_asks_for_write_access_to_code_scanning_only_in_the_jobs_that_upload() -> None:
    top = OBSERVE.split("\njobs:\n", 1)[0]
    assert "security-events" not in top and "contents: read" in top
    for name, text in _observe_jobs().items():
        assert ("security-events: write" in text) == ("upload-sarif" in text), name
        assert "contents: read" in text, name


def _observe_jobs() -> dict[str, str]:
    """The text of each job of the observation workflow, by name."""
    parts = re.split(r"^  ([a-z][\w-]*):\n", OBSERVE.split("\njobs:\n", 1)[1], flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def test_no_job_of_the_observation_uploads_twice_to_one_category() -> None:
    """The first real run (issue #149) failed at 'Close the plain alerts': codeql-action/upload-sarif refuses a second
    upload to one category in one job ('only one run of the codeql/analyze or codeql/upload-sarif actions is allowed per
    job per tool/category').  The experiment re-uploads to a category to see whether its alerts stay, and closes each
    category it opened, so the uploads cannot share a job."""
    jobs = _observe_jobs()
    assert len(jobs) > 1
    for name, text in jobs.items():
        categories = re.findall(r"^\s+category: (.+)$", text, re.MULTILINE)
        assert len(categories) == len(set(categories)), f"job {name} uploads twice to one category: {categories}"


def _matrix_names(job: str) -> list[str]:
    """The experiment names of a job's matrix: ``include: - name: x`` entries or ``name: [x, y]``."""
    text = _observe_jobs()[job]
    inline = re.search(r"^\s+name: \[(?P<names>[^\]]+)\]$", text, re.MULTILINE)
    if inline:
        return [n.strip() for n in inline["names"].split(",")]
    return re.findall(r"^\s+- name: (\S+)$", text, re.MULTILINE)


def _opened_categories() -> set[str]:
    opened: set[str] = set()
    for name, text in _observe_jobs().items():
        if name == "cleanup":
            continue
        for category in re.findall(r"^\s+category: (.+)$", text, re.MULTILINE):
            if "${{ matrix.name }}" in category:
                opened |= {category.replace("${{ matrix.name }}", n) for n in _matrix_names(name)}
            else:
                opened.add(category)
    return opened


def test_the_observation_closes_what_it_opened_in_a_job_that_runs_last_and_after_a_failure() -> None:
    jobs = _observe_jobs()
    assert "cleanup" in jobs
    cleanup = jobs["cleanup"]
    closed = {f"ontolint-observe-{n}" for n in _matrix_names("cleanup")}
    assert re.findall(r"^\s+category: (.+)$", cleanup, re.MULTILINE) == ["ontolint-observe-${{ matrix.name }}"]
    assert closed == _opened_categories(), "each category opened is closed, one upload per category in one job"
    needs = set(re.findall(r"^\s+- (\S+)$", cleanup.split("needs:", 1)[1].split("\n    if:", 1)[0], re.MULTILINE))
    assert needs == set(jobs) - {"cleanup"}, "it waits for every other job"


def test_the_names_of_the_experiments_are_the_same_in_the_matrices_the_cleanup_and_the_summary() -> None:
    summary = re.search(r"--names ([\w -]+?)(?: >|\n)", OBSERVE)
    assert summary
    probes = _matrix_names("probe-first")
    assert set(_matrix_names("probe-second")) <= set(probes), "a second upload follows a first one"
    assert sorted(summary[1].split()) == sorted(["plain", "fp", "pair", *probes])
    assert sorted(_matrix_names("cleanup")) == sorted(summary[1].split())


def test_the_probes_go_one_at_a_time_so_each_snapshot_counts_the_alerts_before_it() -> None:
    for job in ("probe-first", "probe-second"):
        assert "max-parallel: 1" in _observe_jobs()[job]
        assert "fail-fast: false" in _observe_jobs()[job]


def test_the_probes_pass_the_flag_of_their_matrix_entry_and_no_other_job_does_it_by_expression() -> None:
    for job in ("probe-first", "probe-second"):
        assert "sarif-fingerprints: ${{ matrix.flag }}" in _observe_jobs()[job]
    assert OBSERVE.count("sarif-fingerprints: ${{") == 2
    first = dict(re.findall(r"- name: (\S+)\n\s+flag: \"(\w+)\"", _observe_jobs()["probe-first"]))
    second = dict(re.findall(r"- name: (\S+)\n\s+flag: \"(\w+)\"", _observe_jobs()["probe-second"]))
    assert second["adopt"] == "true", "the adoption turns the flag on for the second upload to the category"
    assert all(second[n] == first[n] for n in second if n != "adopt"), "the others keep the flag of their first upload"


def test_the_handoff_probes_lint_with_the_shapes_of_their_own_directory() -> None:
    """#368: the handoff inputs share an identity only with the shapes; without them they test nothing."""
    for job in ("probe-first", "probe-second"):
        text = _observe_jobs()[job]
        assert "args: ${{ matrix.args }}" in text
        for name in ("handoff-plain", "handoff-fp", "handback-plain", "handback-fp"):
            assert re.search(rf"- name: {name}\n.*\n\s+args: \|-\n\s+--shapes\n\s+obs/{name}/shapes.ttl\n", text), (
                job,
                name,
            )
    prepare = _observe_jobs()["prepare"]
    assert 'handoff-shapes.ttl "obs/handoff-$flag/shapes.ttl"' in prepare
    assert 'handoff-shapes.ttl "obs/handback-$flag/shapes.ttl"' in prepare


def test_the_experiments_upload_different_paths_so_that_they_do_not_share_alerts() -> None:
    """Run 46123087281 uploaded one path to two categories, so one alert held an instance of each (#297)."""
    assert "obs/kitchen.ttl" not in OBSERVE
    paths = re.findall(r"^\s+files: (obs/\S+)$", OBSERVE, re.MULTILINE)
    assert len(paths) == len(set(paths)) + 1, "the second upload of a category re-uses its own path, and only that one"
    assert "files: obs/plain/kitchen.ttl" in OBSERVE and "files: obs/fp/kitchen.ttl" in OBSERVE
    assert OBSERVE.count("files: obs/fp/kitchen.ttl") == 2


def test_the_first_job_refuses_a_ref_that_already_holds_alerts_of_the_experiment() -> None:
    jobs = _observe_jobs()
    preflight = jobs["preflight"]
    assert "needs:" not in preflight
    assert "scripts/observe_sarif_alerts.py check-clean" in preflight
    assert "security-events: read" in preflight and "upload-sarif" not in preflight
    assert "- preflight" in jobs["prepare"].split("needs:", 1)[1].split("runs-on", 1)[0]
    assert preflight.index("snapshot --name before") < preflight.index("check-clean")


def test_the_observation_only_writes_categories_it_owns() -> None:
    categories = re.findall(r"^\s+category: (.+)$", OBSERVE, re.MULTILINE)
    assert len(categories) >= 6
    assert all(c.startswith("ontolint-observe-") for c in categories)
    for owned in ("plain", "fp", "pair"):  # each category it opens, it closes
        assert f"ontolint-observe-{owned}" in _opened_categories()
        assert owned in _matrix_names("cleanup")


def test_the_cleanup_job_runs_after_a_failure_but_not_after_a_cancellation_or_a_refused_start() -> None:
    # `!cancelled()` is a status-check function, so GitHub does not add the implicit `success()`: the job runs after a
    # failed job and is skipped only when the run is cancelled.  A bare `inputs.cleanup` would add `success()` back.
    # A run that preflight refused did not open the alerts that are there, so it closes none of them (#297).
    cleanup = _observe_jobs()["cleanup"]
    assert re.findall(r"^    if: (.+)$", cleanup, re.MULTILINE) == [
        "${{ inputs.cleanup && !cancelled() && needs.preflight.result == 'success' }}"
    ]
    assert not re.search(r"^        if: ", cleanup, re.MULTILINE), "no step of the cleanup job is conditional"
    assert OBSERVE.count("inputs.cleanup") == 1, "nothing before the cleanup is conditional on it"


def test_each_observation_snapshot_is_bound_to_its_upload_and_kept_after_a_failure() -> None:
    """#376: the snapshot after an upload reads the analysis of that upload (its ``sarif-id``) and the step's outcome,
    and the steps that keep the report and the snapshot, and the summary, run when an upload failed.  Read as YAML."""
    jobs = yaml.safe_load(OBSERVE)["jobs"]
    uploading = [
        name
        for name in jobs
        if name != "cleanup"
        and any(
            str(step.get("uses", "")).startswith("github/codeql-action/upload-sarif") for step in jobs[name]["steps"]
        )
    ]
    assert sorted(uploading) == ["fp", "pair", "plain", "probe-first", "probe-second", "reserialized"]
    for name in uploading:
        steps = jobs[name]["steps"]
        [index] = [i for i, s in enumerate(steps) if str(s.get("uses", "")).startswith("github/codeql-action/upload")]
        upload, record, keep = steps[index : index + 3]
        assert upload["id"] == "upload" and "if" not in upload, name
        assert record["name"] == "Record the alerts" and record["if"] == "${{ !cancelled() }}", name
        assert record["env"] == {
            "SARIF_ID": "${{ steps.upload.outputs.sarif-id }}",
            "UPLOAD_OUTCOME": "${{ steps.upload.outcome }}",
        }, name
        assert '--sarif-id "$SARIF_ID" --upload-outcome "$UPLOAD_OUTCOME"' in record["run"], name
        assert keep["name"] == "Keep the report and the alerts" and keep["if"] == "${{ !cancelled() }}", name
    summarize = jobs["summarize"]
    assert summarize["if"] == "${{ !cancelled() && needs.preflight.result == 'success' }}"
    assert "preflight" in summarize["needs"]
    guarded = {step["name"]: step["if"] for step in summarize["steps"] if "if" in step}
    assert guarded == {"Keep the evidence": "${{ !cancelled() }}"}, "the evidence is kept even without a table"


def test_an_upload_that_fails_in_the_observation_stops_neither_the_experiments_after_it_nor_the_table() -> None:
    """#376: the upload jobs stay in order (each snapshot counts the alerts of the jobs before it) but depend on the
    files being prepared, not on the success of the previous upload; the late "after" snapshot is context only."""
    jobs = yaml.safe_load(OBSERVE)["jobs"]
    order = ["plain", "fp", "reserialized", "pair", "probe-first", "probe-second"]
    for previous, name in zip(order, order[1:], strict=False):
        assert jobs[name]["needs"] == ["prepare", previous], name
        assert jobs[name]["if"] == "${{ !cancelled() && needs.prepare.result == 'success' }}", name
    [after] = [s for s in jobs["summarize"]["steps"] if s.get("name") == "Record the alerts of the ref after the run"]
    assert after["continue-on-error"] is True


def test_no_expression_is_interpolated_into_a_shell_script_of_the_observation() -> None:
    blocks = re.findall(r"^ +run: \|\n((?:(?: {10,}).*\n|\n)+)", OBSERVE, re.MULTILINE)
    assert blocks
    assert all("${{" not in block for block in blocks)
    assert len(re.findall(r"^ +run: ", OBSERVE, re.MULTILINE)) == len(blocks), "every run is a block scalar"


def test_only_the_runs_that_study_the_flag_pass_it_and_the_plain_run_does_not() -> None:
    plain = OBSERVE.split("id: plain", 1)[1].split("- name: Upload without fingerprints", 1)[0]
    assert "sarif-fingerprints" not in plain
    assert OBSERVE.count('sarif-fingerprints: "true"') == 3


def test_the_observation_page_names_the_workflow_and_the_reports_guide_points_to_the_page() -> None:
    page = (ROOT / "docs" / "sarif-fingerprints-observation.md").read_text()
    assert "observe-sarif-fingerprints.yml" in page and (WORKFLOWS / "observe-sarif-fingerprints.yml").is_file()
    assert "opt-in in 0.17.0" in page
    reports = (ROOT / "docs" / "reports.md").read_text(encoding="utf-8")
    assert "sarif-fingerprints-observation.md" in reports and "flag stays opt-in" in reports
    for category in re.findall(r"`(ontolint-observe-[\w-]+)`", page):
        assert category in _opened_categories(), category


def test_the_observation_page_quotes_the_results_the_fixture_gives(capsys: pytest.CaptureFixture[str]) -> None:
    """The page says how many results the kitchen sink makes and how many have no region; a rule change moved the first
    from 136 to 138 (LEX004, issue #155) without the page, and the experiment's numbers are read against it."""
    page = (ROOT / "docs" / "sarif-fingerprints-observation.md").read_text()
    assert main([str(ROOT / "tests" / "fixtures" / "kitchen_sink.ttl"), "--format", "sarif", "--fail-on", "never"]) == 0
    results = [r for run in json.loads(capsys.readouterr().out)["runs"] for r in run["results"]]
    quoted = re.search(r"from (\d+) results on its own", page)
    assert quoted and int(quoted.group(1)) == len(results)
    without_region = [
        r for r in results if not any("region" in loc.get("physicalLocation", {}) for loc in r.get("locations", []))
    ]
    stated = re.search(r"SEC007 in the fixture: (\d+)\)", page)
    assert stated and int(stated.group(1)) == len(without_region)
    assert sorted({r["ruleId"] for r in without_region}) == ["LEX007", "ONT002", "SEC007"]
    # Run 46123087281 observed this many results; a fixture change makes the recorded numbers another experiment.
    observed = re.search(r"The kitchen sink gave (\d+) results", page)
    assert observed and int(observed.group(1)) == len(results)


# -- runners the Action refuses ------------------------------------------------------------------


def _steps() -> list[str]:
    """The text of each step of ``action.yml``, in order."""
    return ACTION.split("  steps:\n", 1)[1].split("    - name: ")[1:]


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")
def test_the_install_step_makes_its_environments_again_when_the_action_runs_twice_in_one_job(tmp_path: Path) -> None:
    """Issue #149: the observation workflow uses the Action several times in one job, and the second use failed with
    ``error: Failed to create virtual environment ... A virtual environment already exists``: ``uv venv`` refuses an
    existing directory (uv 0.13), and the two environments live in ``$RUNNER_TEMP``, which a job keeps.  The step's own
    ``uv venv`` lines are run twice on one directory."""
    step = next(s for s in _steps() if s.startswith("Install the pinned ontolint"))
    lines = [line.strip() for line in step.splitlines() if line.strip().startswith("uv venv")]
    assert len(lines) == 2  # the verifier's environment and ontolint's
    directories = {'"$verify"': tmp_path / "verify", '"$venv"': tmp_path / "venv"}
    for _use in range(2):
        for line in lines:
            command = line
            for variable, directory in directories.items():
                command = command.replace(variable, str(directory))
            done = subprocess.run(shlex.split(command), capture_output=True, text=True, check=False)  # noqa: S603 -- the step's own line
            assert done.returncode == 0, done.stderr


def test_a_windows_runner_is_refused_before_anything_is_installed() -> None:
    step = _steps()[0]
    assert step.startswith("Refuse Windows runners")
    assert "if: runner.os == 'Windows'" in step  # the other systems never reach it
    assert "uses:" not in step  # nothing is downloaded to refuse
    assert ACTION.index("Refuse Windows runners") < ACTION.index("astral-sh/setup-uv")


def test_no_other_step_is_conditioned_on_the_operating_system() -> None:
    assert [s for s in _steps()[1:] if "runner.os" in s] == []


def _refusal_script() -> str:
    script = _steps()[0].split("      run: |\n", 1)[1]
    return "\n".join(line[8:] for line in script.splitlines())  # the block's indentation


def test_the_refusal_needs_no_bash_only_powershell() -> None:
    step = _steps()[0]
    assert "shell: powershell" in step  # on every Windows runner, Git Bash or not
    assert "bash" not in step.split("      run: |\n", 1)[0]


def test_the_refusal_script_is_one_error_annotation_then_exit_1() -> None:
    lines = _refusal_script().splitlines()
    assert len(lines) == 2
    assert lines[0].startswith('Write-Output "::error title=ontolint Action::')
    assert lines[0].endswith('"')
    assert "Linux and macOS" in lines[0] and "Windows" in lines[0]
    assert lines[1] == "exit 1"
    assert "`" not in lines[0] and "$" not in lines[0]  # no PowerShell escape or expansion in the message


@pytest.mark.skipif(shutil.which("pwsh") is None, reason="PowerShell is not installed here")
def test_the_refusal_runs_under_powershell() -> None:
    result = subprocess.run(  # noqa: S603
        [str(shutil.which("pwsh")), "-NoProfile", "-Command", _refusal_script()],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert len(result.stdout.splitlines()) == 1
    assert result.stdout.startswith("::error title=ontolint Action::")


def test_the_action_guide_says_what_the_action_refuses() -> None:
    guide = (ROOT / "docs" / "github-action.md").read_text(encoding="utf-8")
    assert "It runs on Linux and macOS runners only" in guide
    assert "on a Windows runner the Action stops with one error" in guide
    assert "PowerShell" in guide  # the refusal's shell, so the promise holds without Git Bash
