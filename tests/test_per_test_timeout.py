"""A test that blocks fails by name with a stack, instead of holding a runner until the job timeout.

The audit of 2026-11-29 found no per-test timeout: ``pytest-timeout`` was not installed, so a test that never returned
held a CI runner until the job limit and reported nothing about which test it was.  The nested run below uses a private
ini file, so it tests the plugin and the method, not the repository's coverage options.
"""

from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# The slowest test measured on 2026-11-29 takes 65 s; a blocked test must not wait longer than the suite is allowed to.
LOWEST_DEFAULT, HIGHEST_DEFAULT = 120, 900

BLOCKED = """
import threading


def test_blocked_forever():
    threading.Event().wait()


def test_fine():
    assert True
"""


def _run_nested(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "test_blocked.py").write_text(BLOCKED, encoding="utf-8")
    return subprocess.run(  # noqa: S603 -- the interpreter running this test, a file this test wrote
        [
            sys.executable,
            "-m",
            "pytest",
            "-c",
            str(tmp_path / "pytest.ini"),
            "--rootdir",
            str(tmp_path),
            "-p",
            "no:cacheprovider",
            "-p",
            "no:randomly",
            "-p",
            "no:xdist",
            "-p",
            "no:cov",
            "-q",
            *args,
            str(tmp_path / "test_blocked.py"),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=tmp_path,
    )


def test_a_blocked_test_fails_by_name_with_a_stack(tmp_path: Path) -> None:
    done = _run_nested(tmp_path, "--timeout=2")
    out = done.stdout + done.stderr
    assert done.returncode == 1, out
    assert "test_blocked_forever" in out, out
    assert "Timeout" in out, out
    assert "threading.py" in out or "wait" in out, out  # the stack names where it blocked
    assert "1 failed, 1 passed" in out, out  # the other test of the file still ran


def test_the_default_timeout_is_configured_and_fits_the_slowest_tests() -> None:
    options = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["pytest"]["ini_options"]
    assert "timeout" in options, "no per-test timeout is configured: a blocked test holds a runner until the job limit"
    assert LOWEST_DEFAULT <= int(options["timeout"]) <= HIGHEST_DEFAULT
