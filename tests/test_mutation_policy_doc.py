"""``docs/mutation-policy.md`` explains the wait after the last mutant from one version of pytest-gremlins (#299).

The explanation names the plugin's functions and constants as that version has them.  ``pyproject.toml`` allows any
version from 1.13.2, so an upgrade of ``uv.lock`` could make it false without a word changing.  This test makes the
upgrade fail until the reading is done again and the version it names is updated.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).parent.parent
READING = re.compile(r"What the wait is made of \(#299\), read in pytest-gremlins (?P<version>[\d.]+), the version")


def _locked_version(package: str) -> str:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    (version,) = [entry["version"] for entry in lock["package"] if entry["name"] == package]
    return version


def test_the_reading_of_the_wait_names_the_version_uv_lock_pins() -> None:
    policy = (ROOT / "docs" / "mutation-policy.md").read_text(encoding="utf-8")
    readings = [match["version"] for match in READING.finditer(" ".join(policy.split()))]
    assert len(readings) == 1, "the policy says once which version of pytest-gremlins its reading of the wait is of"
    assert readings[0] == _locked_version("pytest-gremlins"), (
        "uv.lock pins another pytest-gremlins: read its confirmation of pooled results again "
        "(docs/mutation-policy.md, 'What the wait is made of') before updating the version named there"
    )
