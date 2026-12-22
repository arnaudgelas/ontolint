"""The one place where the tests replace the runner of a rule family (``engine.FAMILY_RUNNERS``).

A test that breaks a rule module, or opts a family in, goes through :func:`use_family_runner`.  The seam is the
engine's registry of family runners: it is patched on a copy, so a registry that becomes read-only does not break
the tests that replace a runner.  A rename of the registry still reaches the tests that read it by name.  The
production dictionary stays mutable.
"""

from __future__ import annotations

import pytest

from ontolint import engine
from ontolint.engine import RuleFamily


def use_family_runner(monkeypatch: pytest.MonkeyPatch, module: str, runner: RuleFamily) -> None:
    """Run ``runner`` for the family ``module`` until the test ends, on a copy of the engine's dict."""
    if module not in engine.FAMILY_RUNNERS:
        message = f"{module!r} is not a family of the engine's registry; a typo would patch a key nothing reads"
        raise KeyError(message)
    monkeypatch.setattr(engine, "FAMILY_RUNNERS", {**engine.FAMILY_RUNNERS, module: runner})
