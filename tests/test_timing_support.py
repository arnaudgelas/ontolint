"""The helper that tells a linear scan from a quadratic one must do both (#338)."""

from __future__ import annotations

import time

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


def test_a_quadratic_scan_of_microseconds_fails() -> None:
    # Once each timed run repeats the call to reach the measured minimum, a cheap scan is compared on its ratio too.
    with pytest.raises(AssertionError, match="twice the input"):
        assert_linear(lambda: _quadratic(60), lambda: _quadratic(120))


def test_a_cheap_run_is_repeated_until_it_is_measurable() -> None:
    times = timing_support.repeats_for(lambda: _linear(10))
    assert times > 1
    assert timing_support._seconds(lambda: _linear(10), times) >= timing_support.MIN_MEASURED_SECONDS  # noqa: SLF001


@pytest.mark.parametrize(
    ("small", "large", "passes"),
    [
        (0.005, 0.0125, True),
        (0.1, 0.25, True),
        (0.005, 0.050, False),
        (0.001, 0.004, False),  # 4x under what used to be the 20 ms allowance
        (0.006, 0.024, False),
        (0.1, 0.35, False),
    ],
)
def test_the_limit_is_a_plain_ratio(monkeypatch: pytest.MonkeyPatch, small: float, large: float, passes: bool) -> None:
    monkeypatch.setattr(timing_support, "measure", lambda _small, _large: (small, large))
    if passes:
        assert_linear(lambda: None, lambda: None)
    else:
        with pytest.raises(AssertionError, match="twice the input"):
            assert_linear(lambda: None, lambda: None)


def test_the_message_names_what_was_timed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(timing_support, "measure", lambda _small, _large: (0.01, 0.04))
    with pytest.raises(AssertionError, match=r"^has_userinfo: twice the input took 0\.040s against 0\.010s: 4\.0x"):
        assert_linear(lambda: None, lambda: None, "has_userinfo")


def test_the_clock_counts_this_thread_s_work_and_not_its_waiting() -> None:
    # Waiting stands in for a machine busy with other processes: it takes wall time, not this thread's CPU time.
    slept = 0.05
    assert timing_support._seconds(lambda: time.sleep(slept), 1) < slept / 5  # noqa: SLF001
    assert timing_support._seconds(lambda: _linear(200_000), 1) > 0  # noqa: SLF001


def test_the_two_sizes_alternate(monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []
    monkeypatch.setattr(timing_support, "repeats_for", lambda run: 1)
    timing_support.measure(lambda: order.append("small"), lambda: order.append("large"))
    assert order == ["small", "large"] * timing_support.REPEATS
