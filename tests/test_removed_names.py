"""The names deprecated in 0.21.0 (#499, #500) are gone, and what replaces them is still there (#501)."""

from __future__ import annotations

import importlib
import subprocess
import sys

import pytest

import ontolint
from ontolint import Linter


def test_the_historical_module_cannot_be_imported() -> None:
    with pytest.raises(ModuleNotFoundError, match=r"^No module named 'ontolint\.ontolint'$"):
        importlib.import_module("ontolint.ontolint")


def test_the_historical_module_cannot_be_run() -> None:
    done = subprocess.run(  # noqa: S603 -- fixed interpreter and module name.
        [sys.executable, "-m", "ontolint.ontolint", "--version"], capture_output=True, text=True, check=False
    )
    assert (done.returncode, done.stdout) == (1, "")
    assert "No module named ontolint.ontolint" in done.stderr


def test_the_package_exports_the_replacements() -> None:
    assert sorted(ontolint.__all__) == ["Finding", "Linter", "main"]
    assert all(hasattr(ontolint, name) for name in ontolint.__all__)


def test_linter_has_only_its_documented_methods() -> None:
    """The public methods of ``docs/report-compatibility.md``, so a graph helper cannot come back unseen."""
    assert sorted(name for name in vars(Linter) if not name.startswith("_")) == ["add", "execute", "local", "run"]
