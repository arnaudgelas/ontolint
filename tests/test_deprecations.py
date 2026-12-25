"""The ``ontolint.ontolint`` module, deprecated in 0.21.0 (#499), warns, names its replacement and works as before.

The suite runs with warnings as errors, so these are the only tests that use the module.  They go with it (#501).
"""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
from collections.abc import Iterator

import pytest

import ontolint
from ontolint import Finding, Linter, main
from ontolint.adapters.robot import robot_profile_issues
from ontolint.adapters.shacl import shacl_issues
from ontolint.reporting import fingerprint, to_sarif
from ontolint.rules import specs

MODULE = "ontolint.ontolint"


def _forget_module() -> None:
    sys.modules.pop(MODULE, None)
    if hasattr(ontolint, "ontolint"):
        delattr(ontolint, "ontolint")


@pytest.fixture
def unimported() -> Iterator[None]:
    """``ontolint.ontolint`` is imported afresh by the test, and forgotten after it, so its warning is raised."""
    _forget_module()
    yield
    _forget_module()


def test_importing_ontolint_ontolint_warns_at_the_importer_and_keeps_its_names(unimported: None) -> None:
    with pytest.warns(DeprecationWarning, match=r"import Linter, Finding and main from ontolint") as caught:
        import ontolint.ontolint as module  # noqa: PLC0415 -- the import is what is tested.

    [warning] = caught
    message = str(warning.message)
    assert "`python -m ontolint`" in message
    assert warning.filename == __file__  # the importing line, not the module itself
    assert "later minor release" in message
    # The policy (#498): a name with no public replacement is named as such in the warning, with an alternative.
    assert (
        "Its other names (fingerprint, SEVERITY, FIXES, _sarif, _shacl_issues, _robot_profile_issues) have no public "
        "replacement: copy what you need, or import it from the internal module that defines it"
    ) in message
    assert "patch `subprocess.run` itself" in message
    assert sorted(module.__all__) == sorted(
        [
            "FIXES",
            "SEVERITY",
            "Finding",
            "Linter",
            "_robot_profile_issues",
            "_sarif",
            "_shacl_issues",
            "fingerprint",
            "main",
        ]
    )
    assert (module.Linter, module.Finding, module.main, module.fingerprint) == (Linter, Finding, main, fingerprint)
    assert (module._sarif, module._shacl_issues, module._robot_profile_issues) == (
        to_sarif,
        shacl_issues,
        robot_profile_issues,
    )
    assert module.SEVERITY is specs.SEVERITY and module.FIXES is specs.FIXES
    assert module.subprocess is subprocess  # patching ontolint.ontolint.subprocess.run still reaches the adapter


def test_importing_ontolint_ontolint_through_importlib_warns_at_the_caller(unimported: None) -> None:
    """Not at ``importlib/__init__.py``, where Python's default filters would hide it even from ``__main__``."""
    with pytest.warns(DeprecationWarning, match=r"ontolint\.ontolint is deprecated") as caught:
        importlib.import_module(MODULE)

    [warning] = caught
    assert warning.filename == __file__


def test_importing_ontolint_ontolint_from_the_package_warns_at_the_importer(unimported: None) -> None:
    """``from ontolint import ontolint`` imports it through the frozen ``_handle_fromlist`` frame, which is skipped."""
    with pytest.warns(DeprecationWarning, match=r"ontolint\.ontolint is deprecated") as caught:
        from ontolint import ontolint as module  # noqa: PLC0415 -- the import is what is tested.

    [warning] = caught
    assert warning.filename == __file__
    assert module.Linter is Linter


def test_reloading_ontolint_ontolint_warns_again_at_the_caller(unimported: None) -> None:
    with pytest.warns(DeprecationWarning):
        module = importlib.import_module(MODULE)

    with pytest.warns(DeprecationWarning, match=r"ontolint\.ontolint is deprecated") as caught:
        importlib.reload(module)

    [warning] = caught
    assert warning.filename == __file__


def _run_module(module: str, *options: str) -> subprocess.CompletedProcess[str]:
    """Run ``python [options] -m module --version`` with Python's default warning filters."""
    env = {key: value for key, value in os.environ.items() if key != "PYTHONWARNINGS"}
    return subprocess.run(  # noqa: S603 -- fixed interpreter and module names.
        [sys.executable, *options, "-m", module, "--version"], capture_output=True, text=True, check=False, env=env
    )


def test_running_python_m_ontolint_ontolint_shows_the_warning_and_still_runs() -> None:
    historical, current = _run_module(MODULE), _run_module("ontolint")

    assert (historical.returncode, historical.stdout) == (current.returncode, current.stdout)
    assert current.returncode == 0 and current.stdout.startswith("ontolint ") and current.stderr == ""
    assert "DeprecationWarning: ontolint.ontolint is deprecated" in historical.stderr
    assert "`python -m ontolint`" in historical.stderr


def test_running_python_m_ontolint_ontolint_with_warnings_as_errors_fails_before_it_runs() -> None:
    """The one behaviour change of the deprecation: ``-W error`` makes the warning an exception, so nothing runs."""
    historical, current = _run_module(MODULE, "-W", "error"), _run_module("ontolint", "-W", "error")

    assert current.returncode == 0 and current.stdout.startswith("ontolint ")
    assert historical.returncode == 1 and historical.stdout == ""
    assert "DeprecationWarning: ontolint.ontolint is deprecated" in historical.stderr
