"""``python -m ontolint`` starts without warnings; ``python -m ontolint.ontolint`` warns (test_deprecations.py)."""

from __future__ import annotations

import subprocess
import sys


def test_module_entry_point_runs_without_warnings() -> None:
    done = subprocess.run(  # noqa: S603 -- fixed interpreter and module name.
        [sys.executable, "-W", "error", "-m", "ontolint", "--version"], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("ontolint ")
    assert done.stderr == ""
