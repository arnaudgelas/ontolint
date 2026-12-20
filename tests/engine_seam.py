"""The one place where the tests replace the runner of a rule family (``engine.FAMILY_RUNNERS``).

A test that breaks a rule module, or opts a family in, goes through :func:`use_family_runner`.  The seam is the
engine's registry of family runners: if it is renamed, or becomes immutable, this function is the only line to
change, and the tests that use it fail by name, not by the thirty places that each wrote into the dictionary.
"""

from __future__ import annotations

import pytest

from ontolint import engine
from ontolint.engine import RuleFamily


def use_family_runner(monkeypatch: pytest.MonkeyPatch, module: str, runner: RuleFamily) -> None:
    """Run ``runner`` for the family ``module`` until the test ends, on a copy of the engine's dict."""
    monkeypatch.setattr(engine, "FAMILY_RUNNERS", {**engine.FAMILY_RUNNERS, module: runner})
