"""The text of a GitHub release is the changelog section of its tag, and the release workflow creates it last."""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "scripts" / "release_notes.py"
spec = importlib.util.spec_from_file_location("release_notes", SCRIPT)
assert spec is not None
assert spec.loader is not None
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)

CHANGELOG = (
    "# Changelog\n\n## [0.2.1] - 2026-01-02\n\nSecond.\n\n### Fixed\n\n- a\n\n## [0.2.0] - 2026-01-01\n\nFirst.\n"
)


def test_a_tag_gets_its_own_section_and_its_links() -> None:
    assert script.release_notes(CHANGELOG, "v0.2.1") == (
        "[ontolint 0.2.1 on PyPI](https://pypi.org/project/ontolint/0.2.1/)\n\nSecond.\n\n### Fixed\n\n- a\n\n"
        "**Full changelog**: https://github.com/arnaudgelas/ontolint/compare/v0.2.0...v0.2.1\n"
    )
    oldest = script.release_notes(CHANGELOG, "v0.2.0")
    assert oldest.endswith("\n\nFirst.\n")  # nothing older to compare with


@pytest.mark.parametrize("tag", ["v0.2.2", "v9.9.9"])
def test_a_tag_without_a_section_is_an_error(tag: str) -> None:
    with pytest.raises(ValueError, match="no text for"):
        script.release_notes(CHANGELOG, tag)


@pytest.mark.parametrize("tag", ["vUnreleased", "Unreleased", "0.2.1", "v0.2", "v0.2.1rc1", "v0.2.1\n", "vv0.2.1", ""])
def test_only_a_version_tag_is_taken(tag: str) -> None:
    """Every name here but ``v0.2`` has a section it could be given by mistake."""
    changelog = CHANGELOG.replace("## [0.2.1]", "## [Unreleased]\n\nNot yet.\n\n## [0.2.1rc1]\n\nrc\n\n## [0.2.1]", 1)
    with pytest.raises(ValueError, match=r"is not a vX\.Y\.Z tag"):
        script.release_notes(changelog, tag)


def test_an_empty_section_is_an_error() -> None:
    with pytest.raises(ValueError, match="no text for"):
        script.release_notes("## [0.2.0] - 2026-01-01\n\n## [0.1.0] - 2026-01-01\n\nx\n", "v0.2.0")


def test_the_command_line_prints_the_notes_of_a_real_release_and_fails_without_one() -> None:
    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, encoding="utf-8", check=False)  # noqa: S603

    found = run("v0.21.0")
    assert found.returncode == 0
    assert "### Upgrade notes" in found.stdout
    assert "## [" not in found.stdout  # one section only
    missing = run("v9.9.9")
    assert (missing.returncode, missing.stdout) == (1, "")
    assert "v9.9.9" in missing.stderr
    assert run().returncode == 2  # noqa: PLR2004 -- a usage error


def test_every_released_version_has_notes_that_notify_nobody() -> None:
    """GitHub notifies the user for an ``@name`` outside code, and a language tag such as ``@en`` is a user's name.

    A heuristic: it drops what stands between backticks and knows no other Markdown, nor GitHub's exact rule.
    """
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    versions = [v for v in re.findall(r"^## \[([^\]]+)\]", changelog, re.MULTILINE) if v != "Unreleased"]
    assert versions
    for version in versions:
        text = re.sub(r"`[^`]*`", "", script.release_notes(changelog, f"v{version}"))
        assert re.findall(r"(?<![\w/.])@[A-Za-z0-9][\w-]*", text) == [], version


WORKFLOW = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))


def _step(job: str, name: str) -> dict[str, Any]:
    (step,) = (s for s in WORKFLOW["jobs"][job]["steps"] if s["name"] == name)
    return step


def test_the_release_is_created_last_and_only_that_job_may_write() -> None:
    jobs = WORKFLOW["jobs"]
    assert jobs["github-release"]["needs"] == "action"  # which needs verify, which needs the upload
    assert [name for name, job in jobs.items() if "write" in (job.get("permissions") or {}).get("contents", "")] == [
        "github-release"
    ]
    assert WORKFLOW["permissions"] == {"contents": "read"}


def test_the_job_that_may_write_runs_no_code_of_the_repository() -> None:
    """Without a checkout there is none to run; the one shell step may call ``gh`` and nothing else."""
    steps = WORKFLOW["jobs"]["github-release"]["steps"]
    assert [step["uses"].split("@")[0] for step in steps if "uses" in step] == ["actions/download-artifact"]
    (run,) = (step["run"] for step in steps if "run" in step)
    words = {line.split()[0] for line in run.replace("\\\n", " ").splitlines()}
    assert words == {"if", "echo", "exit", "fi", "gh"}
    assert "if gh release view " in run


def test_the_notes_are_written_before_anything_is_published_and_handed_over_by_name() -> None:
    names = [step["name"] for step in WORKFLOW["jobs"]["build"]["steps"]]
    assert names.index("Check that the tag matches the package version") < names.index("Write the release notes")
    assert "permissions" not in WORKFLOW["jobs"]["build"]  # the workflow's: read only
    assert WORKFLOW["jobs"]["pypi-publish"]["needs"] == "build"
    upload, download = _step("build", "Upload the release notes"), _step("github-release", "Download the release notes")
    assert upload["with"]["name"] == download["with"]["name"]
    assert set(download["with"]) == {"name", "path"}  # no run-id: the artifact is of this run, so of this commit


@pytest.mark.skipif(sys.platform == "win32", reason="the step is a bash script of a Linux runner")
@pytest.mark.parametrize("exists", [False, True])
def test_the_step_creates_a_release_once(tmp_path: Path, *, exists: bool) -> None:
    """The step's own script, with a ``gh`` that records its calls."""
    (tmp_path / "gh").write_text(
        f'#!/bin/sh\nprintf "%s|" "$@" >> "{tmp_path}/calls"\necho >> "{tmp_path}/calls"\n'
        f'[ "$2" = create ] || exit {0 if exists else 1}\n'
    )
    (tmp_path / "gh").chmod(0o755)
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "GITHUB_REF_NAME": "v1.2.3"}
    run = _step("github-release", "Create the release")["run"]
    subprocess.run(["bash", "-e", "-o", "pipefail", "-c", run], env=env, check=True, capture_output=True)  # noqa: S603, S607
    created = "release|create|v1.2.3|--verify-tag|--title|ontolint 1.2.3|--notes-file|release-notes/notes.md|"
    assert (tmp_path / "calls").read_text().splitlines() == ["release|view|v1.2.3|", *([] if exists else [created])]
