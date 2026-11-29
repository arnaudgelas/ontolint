"""Every ``uses:`` of every workflow and of ``action.yml`` is local, this release of the repository, or a commit.

The pin tests were one per file (the corpus, benchmark and Jena jobs, the Action definition, the observation), so a
workflow added without one could use ``actions/checkout@v5`` (test audit B).  This test parses each file with a YAML
parser, finds every ``uses`` key wherever it sits (a step, a job that calls a reusable workflow), and refuses a tag,
a branch, a short SHA, a Docker image without a digest and a version of this repository other than the one the
release script maintains.  A pinned third-party action also keeps its ``# vX.Y.Z`` comment: Dependabot reads it, and a
reader needs the version a SHA means.
"""

# ruff: noqa: PLR2004

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).parent.parent
FILES = sorted([*(ROOT / ".github" / "workflows").glob("*.yml"), ROOT / "action.yml"])
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
COMMIT = re.compile(r"[\w.-]+/[\w.-]+(?:/[\w./-]+)?@[0-9a-f]{40}")
DIGEST = re.compile(r"docker://[\w./:-]+@sha256:[0-9a-f]{64}")


def uses_of(node: Any) -> Iterator[str]:
    """The value of every ``uses`` key in a parsed YAML document, at any depth."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "uses":
                yield str(value)
            else:
                yield from uses_of(value)
    elif isinstance(node, list):
        for item in node:
            yield from uses_of(item)


def unpinned(uses: str, version: str = VERSION) -> bool:
    """True when ``uses`` could run code that changed since it was reviewed."""
    if uses.startswith("./"):
        return False
    if uses == f"arnaudgelas/ontolint@v{version}":
        return False
    return not (COMMIT.fullmatch(uses) or DIGEST.fullmatch(uses))


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_every_use_is_local_this_release_or_a_commit(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    found = list(uses_of(yaml.safe_load(text)))

    assert [u for u in found if unpinned(u)] == []
    for use in found:
        if COMMIT.fullmatch(use):
            assert re.search(re.escape(use) + r" +# v\d+(?:\.\d+)*", text), f"{use} lost its version comment"


def test_the_files_checked_are_every_workflow_and_the_action() -> None:
    names = {p.name for p in FILES}

    assert {"ci.yml", "release.yml", "validation.yml", "fuzz.yml", "action.yml"} <= names
    assert sum(len(list(uses_of(yaml.safe_load(p.read_text(encoding="utf-8"))))) for p in FILES) > 40, (
        "the walk found almost no uses"
    )


@pytest.mark.parametrize(
    "use",
    [
        "./",
        "./.github/workflows/ci.yml",
        "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
        "github/codeql-action/upload-sarif@33d7b85da1a04171e211befe2c739303b9a4c066",
        "arnaudgelas/ontolint@v1.2.3",
        "docker://alpine@sha256:" + "a" * 64,
    ],
)
def test_a_local_path_this_release_and_a_commit_are_pinned(use: str) -> None:
    assert not unpinned(use, version="1.2.3")


@pytest.mark.parametrize(
    "use",
    [
        "actions/checkout@v5",
        "actions/checkout@main",
        "actions/checkout",
        "actions/checkout@3d3c42e",
        "actions/checkout@" + "G" * 40,
        "actions/checkout@" + "a" * 41,
        "arnaudgelas/ontolint@v1.2.2",
        "arnaudgelas/ontolint@main",
        "docker://alpine:3.20",
        "docker://alpine@sha256:abc",
        "owner/repo/path@refs/heads/main",
    ],
)
def test_a_tag_a_branch_a_short_sha_and_another_version_are_not(use: str) -> None:
    assert unpinned(use, version="1.2.3")


def test_a_uses_key_is_found_in_a_job_that_calls_a_workflow_and_in_a_composite_step() -> None:
    document = yaml.safe_load(
        "jobs:\n  a:\n    uses: org/repo/.github/workflows/x.yml@main\n"
        "  b:\n    steps:\n      - uses: actions/checkout@v5\n"
        "runs:\n  steps:\n    - uses: x/y@v1\n"
    )

    assert sorted(uses_of(document)) == ["actions/checkout@v5", "org/repo/.github/workflows/x.yml@main", "x/y@v1"]
