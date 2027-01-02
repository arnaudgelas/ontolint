"""The checks CONTRIBUTING.md names for a merge are the ones the workflows give a pull request (#543)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).parent.parent
# GitHub's default CodeQL setup makes these; no file of the repository names them.
CODEQL = {"CodeQL", "Analyze (actions)", "Analyze (python)"}


def _named() -> set[str]:
    """The check names of the list under "The checks of a pull request"."""
    text = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    section = text.split("### The checks of a pull request\n", 1)[1].split("\n## ", 1)[0]
    return {name for item in re.findall(r"^- .*$", section, re.MULTILINE) for name in re.findall(r"`([^`]+)`", item)}


def _given(workflow: str) -> set[str]:
    """The checks of a workflow that every pull request to ``main`` gets, a matrix job once per system."""
    data: dict[Any, Any] = yaml.safe_load((ROOT / ".github/workflows" / workflow).read_text(encoding="utf-8"))
    trigger = data[True]["pull_request"]  # YAML 1.1 reads the key ``on`` as true
    assert set(trigger) <= {"branches", "types"}, f"{workflow}: a path filter would leave some pull requests without it"
    names: set[str] = set()
    for job in data["jobs"].values():
        systems = job.get("strategy", {}).get("matrix", {}).get("os", [""])
        names |= {job["name"].replace("${{ matrix.os }}", system) for system in systems}
    return names


def test_the_contributing_guide_names_the_checks_every_pull_request_gets() -> None:
    """A check that is renamed here and not in the ruleset of ``main`` would block every merge once it is required."""
    assert _named() == _given("ci.yml") | _given("smoke.yml") | CODEQL
