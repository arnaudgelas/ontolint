"""The helper that tells a linear scan from a quadratic one must do both (#338)."""

from __future__ import annotations

import time
from collections.abc import Callable

import pytest
import timing_support
from timing_support import MIN_MEASURED_SECONDS, SIZE_FACTOR, assert_linear


def _linear(n: int) -> int:
    return sum(1 for _ in range(n))


def _quadratic(n: int) -> int:
    return sum(1 for i in range(n) for _ in range(i))


class FakeClock:
    """A thread clock that advances only by what the timed calls say they cost: no test depends on the real one."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def costing(self, seconds: float) -> Callable[[], None]:
        def run() -> None:
            self.now += seconds

        return run


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> FakeClock:
    fake = FakeClock()
    monkeypatch.setattr(timing_support, "CLOCK", fake)
    return fake


def test_a_linear_scan_passes() -> None:
    assert_linear(lambda: _linear(1_000_000), lambda: _linear(1_000_000 * SIZE_FACTOR))


def test_a_quadratic_scan_fails() -> None:
    with pytest.raises(AssertionError, match="times the input"):
        assert_linear(lambda: _quadratic(750), lambda: _quadratic(750 * SIZE_FACTOR))


def test_a_quadratic_scan_of_microseconds_fails() -> None:
    # Once each timed run repeats the call to reach the measured minimum, a cheap scan is compared on its ratio too.
    with pytest.raises(AssertionError, match="times the input"):
        assert_linear(lambda: _quadratic(30), lambda: _quadratic(30 * SIZE_FACTOR))


@pytest.mark.parametrize(
    ("cost", "times"),
    [
        (MIN_MEASURED_SECONDS * 3 / 8, 4),  # 3/8, 6/8, then 12/8 of the minimum
        (MIN_MEASURED_SECONDS / 1_000, 1_024),
        (MIN_MEASURED_SECONDS, 1),  # exactly the minimum is enough
        (MIN_MEASURED_SECONDS * 2, 1),
    ],
)
def test_a_cheap_run_is_repeated_until_it_is_measurable(clock: FakeClock, cost: float, times: int) -> None:
    assert timing_support.repeats_for(clock.costing(cost)) == times


def test_both_sizes_are_called_as_many_times_as_the_small_one_needs(clock: FakeClock) -> None:
    small, large = MIN_MEASURED_SECONDS / 4, MIN_MEASURED_SECONDS  # the small run needs 4 calls, the large 1
    assert timing_support.measure(clock.costing(small), clock.costing(large)) == pytest.approx((4 * small, 4 * large))


def test_the_best_run_of_each_size_is_kept(clock: FakeClock) -> None:
    costs = iter([MIN_MEASURED_SECONDS, 0.5, 4.0, 0.1, 0.4, 0.3, 1.2])  # calibration, then small and large in turn

    def run() -> None:
        clock.now += next(costs)

    assert timing_support.measure(run, run) == pytest.approx((0.1, 0.4))


def test_a_warm_run_shorter_than_the_minimum_is_measured_again_with_more_calls(clock: FakeClock) -> None:
    # The calibration call is slow (cold), the later ones four times as fast: 1 call is too short, then 2, then 4.
    costs = iter([MIN_MEASURED_SECONDS])
    calls = {"small": 0, "large": 0}

    def small() -> None:
        calls["small"] += 1
        clock.now += next(costs, MIN_MEASURED_SECONDS / 4)

    def large() -> None:
        calls["large"] += 1
        clock.now += MIN_MEASURED_SECONDS

    measured = timing_support.measure(small, large)
    assert measured == pytest.approx((MIN_MEASURED_SECONDS, 4 * MIN_MEASURED_SECONDS))
    # One calibration call, then REPEATS runs of 1, of 2 and of 4 calls; the large run follows the small one each time.
    assert calls == {"small": 1 + timing_support.REPEATS * 7, "large": timing_support.REPEATS * 7}


def test_the_recalibration_stops_for_a_callable_that_keeps_getting_cheaper(clock: FakeClock) -> None:
    costs = iter([MIN_MEASURED_SECONDS])
    calls = {"small": 0}

    def small() -> None:
        calls["small"] += 1
        clock.now += next(costs, MIN_MEASURED_SECONDS / 10_000)

    small_seconds, large_seconds = timing_support.measure(small, clock.costing(MIN_MEASURED_SECONDS))
    doublings = sum(2**n for n in range(timing_support.MAX_RECALIBRATIONS + 1))
    assert calls["small"] == 1 + timing_support.REPEATS * doublings
    assert small_seconds < timing_support.SHORTEST_KEPT_SECONDS  # the last measurement stands, short as it is
    assert large_seconds == pytest.approx(MIN_MEASURED_SECONDS * 2**timing_support.MAX_RECALIBRATIONS)


def test_one_disturbed_measurement_does_not_fail_a_linear_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    results = iter([(0.012, 0.084), (0.012, 0.048)])
    monkeypatch.setattr(timing_support, "measure", lambda _small, _large: next(results))
    assert_linear(lambda: None, lambda: None)


def test_a_ratio_over_the_limit_fails_after_every_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def over(_small: object, _large: object) -> tuple[float, float]:
        calls.append(1)
        return 0.01, 0.16

    monkeypatch.setattr(timing_support, "measure", over)
    with pytest.raises(AssertionError, match="the last of"):
        assert_linear(lambda: None, lambda: None)
    assert len(calls) == timing_support.ATTEMPTS


@pytest.mark.parametrize(
    ("small", "large", "passes"),
    [
        (0.005, 0.025, True),  # 5x: linear with some fixed cost of its own
        (0.1, 0.59, True),
        (0.125, 0.75, False),  # the limit itself fails
        (0.005, 0.080, False),  # 16x: quadratic
        (0.001, 0.016, False),  # under what used to be the 20 ms allowance
        (0.1, 0.7, False),
    ],
)
def test_the_limit_is_a_plain_ratio(monkeypatch: pytest.MonkeyPatch, small: float, large: float, passes: bool) -> None:
    monkeypatch.setattr(timing_support, "measure", lambda _small, _large: (small, large))
    if passes:
        assert_linear(lambda: None, lambda: None)
    else:
        with pytest.raises(AssertionError, match="times the input"):
            assert_linear(lambda: None, lambda: None)


def test_the_message_names_what_was_timed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(timing_support, "measure", lambda _small, _large: (0.01, 0.16))
    with pytest.raises(AssertionError, match=r"^has_userinfo: 4 times the input took 0\.160s against 0\.010s: 16\.0x"):
        assert_linear(lambda: None, lambda: None, "has_userinfo")


RESOLUTION = time.get_clock_info("thread_time").resolution


def test_the_clock_does_not_count_this_thread_s_waiting() -> None:
    # Waiting stands in for a machine busy with other processes: it takes wall time, not this thread's CPU time. The
    # wait is long against the clock's resolution (about 15 ms on Windows), so a tick that lands in it does not fail.
    slept = max(0.05, 20 * RESOLUTION)
    assert timing_support._seconds(lambda: time.sleep(slept), 1) < slept / 5  # noqa: SLF001


def test_the_clock_counts_this_thread_s_work() -> None:
    # Work until the thread clock moves, however coarse it is, or until a deadline far beyond any tick.
    started, deadline = timing_support.CLOCK(), time.perf_counter() + max(5.0, 100 * RESOLUTION)
    while timing_support.CLOCK() == started and time.perf_counter() < deadline:
        _linear(10_000)
    assert timing_support.CLOCK() > started


def test_the_two_sizes_alternate(monkeypatch: pytest.MonkeyPatch, clock: FakeClock) -> None:
    order: list[str] = []
    monkeypatch.setattr(timing_support, "repeats_for", lambda run: 1)

    def timed(name: str) -> Callable[[], None]:
        def run() -> None:
            order.append(name)
            clock.now += MIN_MEASURED_SECONDS

        return run

    timing_support.measure(timed("small"), timed("large"))
    assert order == ["small", "large"] * timing_support.REPEATS
