"""``docs/mutation-policy.md`` describes pytest-gremlins as one version has it (#299).

It explains the wait after the last mutant from that version's functions and constants, and says what the plugin can
and cannot do.  ``pyproject.toml`` allows any version from 1.13.2, so an upgrade of ``uv.lock`` could make that false
without a word changing.  These tests make the upgrade fail until the text is read again and the versions it names are
updated.  A dated record of a measurement, or of what an older version did, keeps its version, so it is listed here
instead.  What is checked is a version written after the package's name, as ``pytest-gremlins 1.15.1`` or
``pytest-gremlins (1.13.2)``; a bare version (``In 1.13.2, …``) is read as history and is not checked.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).parent.parent
VERSION = r"\d+(?:\.(?:\d+|x))+(?:[-.]?(?:a|b|c|rc|alpha|beta|pre|preview|dev|post)\.?\d*)*(?:\+[\w.]+)?"
MENTION = re.compile(rf"pytest-gremlins \(?(?P<version>{VERSION})")
READING = re.compile(rf"What the wait is made of \(#299\), read in pytest-gremlins (?P<version>{VERSION}), the version")
# Measurements made with a given version, and what an older version did: facts about the past, not about the lock.
RECORDS = (
    "(#365, 2026-12-20; macOS, CPython 3.13.7, pytest-gremlins 1.15.1)",
    "`uv run python scripts/mutation_signal_experiment.py MODE`, pytest-gremlins 1.15.1,",
    "#298 was opened when pytest-gremlins (1.13.2) committed the verdicts only when the session closed",
)


def _policy() -> str:
    return " ".join((ROOT / "docs" / "mutation-policy.md").read_text(encoding="utf-8").split())


def _locked_version(package: str) -> str:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    (version,) = [entry["version"] for entry in lock["package"] if entry["name"] == package]
    return version


def test_the_reading_of_the_wait_names_the_version_uv_lock_pins() -> None:
    readings = [match["version"] for match in READING.finditer(_policy())]
    assert readings == [_locked_version("pytest-gremlins")], (
        "uv.lock pins another pytest-gremlins: read its confirmation of pooled results again "
        "(docs/mutation-policy.md, 'What the wait is made of') before updating the version named there"
    )


def test_every_other_version_of_pytest_gremlins_the_policy_names_is_the_locked_one() -> None:
    text = _policy()
    for record in RECORDS:
        text = text.replace(record, "")
    stale = sorted({m["version"] for m in MENTION.finditer(text)} - {_locked_version("pytest-gremlins")})
    assert not stale, (
        f"docs/mutation-policy.md names pytest-gremlins {', '.join(stale)}, uv.lock pins another: check what it "
        "says of that version against the locked one, or list a dated measurement in RECORDS"
    )


def test_the_version_pattern_reads_release_and_pre_release_versions() -> None:
    for version in ("1.15.1", "1.13.x", "2.0.0rc1", "2.0.0.dev3", "2.0.0b2", "1.16.0-alpha.1", "1.15.1.post1"):
        assert MENTION.fullmatch(f"pytest-gremlins {version}") is not None, version
        assert MENTION.match(f"pytest-gremlins ({version})") is not None, version
