"""The helper that tells a linear scan from a quadratic one must do both (#338)."""

from __future__ import annotations

import pytest
import timing_support
from timing_support import assert_linear


def _linear(n: int) -> int:
    return sum(1 for _ in range(n))


def _quadratic(n: int) -> int:
    return sum(1 for i in range(n) for _ in range(i))


def test_a_linear_scan_passes() -> None:
    assert_linear(lambda: _linear(2_000_000), lambda: _linear(4_000_000))


def test_a_quadratic_scan_fails() -> None:
    with pytest.raises(AssertionError, match="twice the input"):
        assert_linear(lambda: _quadratic(1_500), lambda: _quadratic(3_000))


def test_a_scan_below_the_noise_floor_passes_whatever_the_ratio() -> None:
    assert_linear(lambda: _quadratic(10), lambda: _quadratic(40))


@pytest.mark.parametrize(
    ("small", "large", "passes"),
    [(0.005, 0.0125, True), (0.005, 0.050, False), (0.0001, 0.015, True), (0.1, 0.35, False)],
)
def test_the_limit_is_a_ratio_with_the_noise_floor_added(
    monkeypatch: pytest.MonkeyPatch, small: float, large: float, passes: bool
) -> None:
    measured = iter([small, large])
    monkeypatch.setattr(timing_support, "best_seconds", lambda run: next(measured))
    if passes:
        assert_linear(lambda: None, lambda: None)
    else:
        with pytest.raises(AssertionError, match="twice the input"):
            assert_linear(lambda: None, lambda: None)
