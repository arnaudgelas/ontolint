"""The helper that tells a linear scan from a quadratic one must do both (#338)."""

from __future__ import annotations

import time
from collections.abc import Callable

import pytest
import timing_support
from timing_support import CONFIRMED_RATIO_LIMIT, LINEAR_RATIO_LIMIT, MIN_MEASURED_SECONDS, SIZE_FACTOR, assert_linear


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
    best = timing_support.measure(clock.costing(small), clock.costing(large))
    assert best == pytest.approx((4 * small, 4 * large, LINEAR_RATIO_LIMIT))


def test_the_best_run_of_each_size_is_kept(clock: FakeClock) -> None:
    costs = iter([MIN_MEASURED_SECONDS, 0.5, 4.0, 0.1, 0.4, 0.3, 1.2])  # calibration, then small and large in turn

    def run() -> None:
        clock.now += next(costs)

    assert timing_support.measure(run, run) == pytest.approx((0.1, 0.4, LINEAR_RATIO_LIMIT))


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
    monkeypatch.setattr(timing_support, "measure", lambda _small, _large: (small, large, LINEAR_RATIO_LIMIT))
    if passes:
        assert_linear(lambda: None, lambda: None)
    else:
        with pytest.raises(AssertionError, match="times the input"):
            assert_linear(lambda: None, lambda: None)


def test_the_message_names_what_was_timed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(timing_support, "measure", lambda _small, _large: (0.01, 0.16, LINEAR_RATIO_LIMIT))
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


def test_the_two_sizes_alternate(clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []
    monkeypatch.setattr(timing_support, "repeats_for", lambda run: 1)

    def timed(name: str) -> Callable[[], None]:
        def run() -> None:
            order.append(name)
            clock.now += 1.0

        return run

    timing_support.measure(timed("small"), timed("large"))
    assert order == ["small", "large"] * timing_support.REPEATS


def _costs(clock: FakeClock, *seconds: float) -> Callable[[], None]:
    each = iter(seconds)

    def run() -> None:
        clock.now += next(each)

    return run


def test_a_disturbance_longer_than_the_first_rounds_is_outlasted(
    clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(timing_support, "repeats_for", lambda run: 1)
    rounds = timing_support.MAX_REPEATS
    large = _costs(clock, *[7.0] * (rounds - 1), 4.0)  # over the limit in every round but the last
    assert_linear(_costs(clock, *[1.0] * rounds), large)


def test_a_round_under_the_limit_after_the_first_ones_does_not_end_the_measurement(
    clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    # After round four the best times are 2 and 11 (5.5x); a later small round of 1 makes them 11x.  Only the best of
    # all the rounds is judged, so a scan near the limit does not get a chance to pass at every round.
    monkeypatch.setattr(timing_support, "repeats_for", lambda run: 1)
    first, rest = timing_support.REPEATS + 1, timing_support.MAX_REPEATS - timing_support.REPEATS - 1
    small = _costs(clock, *[2.0] * first, *[1.0] * rest)
    large = _costs(clock, *[13.0] * timing_support.REPEATS, *[11.0] * (rest + 1))
    with pytest.raises(AssertionError, match="11.0x"):
        assert_linear(small, large)


def test_a_scan_over_the_limit_in_every_round_fails_after_the_most_rounds(
    clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(timing_support, "repeats_for", lambda run: 1)
    rounds = timing_support.MAX_REPEATS
    with pytest.raises(AssertionError, match="16.0x"):
        assert_linear(_costs(clock, *[1.0] * rounds), _costs(clock, *[16.0] * rounds))
    assert clock.now == 17.0 * rounds


@pytest.mark.parametrize(("confirmed", "passes"), [(CONFIRMED_RATIO_LIMIT - 0.1, True), (CONFIRMED_RATIO_LIMIT, False)])
def test_the_extra_rounds_are_judged_by_the_lower_limit(
    clock: FakeClock, monkeypatch: pytest.MonkeyPatch, confirmed: float, passes: bool
) -> None:
    # A scan over 6x after the first rounds is not acquitted by one that falls just under 6x: it has to come near 4x.
    monkeypatch.setattr(timing_support, "repeats_for", lambda run: 1)
    rounds = timing_support.MAX_REPEATS
    small, large = _costs(clock, *[1.0] * rounds), _costs(clock, *[7.0] * (rounds - 1), confirmed)
    if passes:
        assert_linear(small, large)
    else:
        with pytest.raises(AssertionError, match=r"5\.5x, not about 4x"):
            assert_linear(small, large)


def test_a_first_look_at_the_limit_itself_takes_the_extra_rounds(
    clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(timing_support, "repeats_for", lambda run: 1)
    rounds = timing_support.MAX_REPEATS
    large = _costs(clock, *[LINEAR_RATIO_LIMIT] * (rounds - 1), 4.0)
    assert_linear(_costs(clock, *[1.0] * rounds), large)


def test_the_rounds_and_limits_are_those_the_documented_detection_was_simulated_with() -> None:
    # The figures in the docstring of timing_support hold for these values only: simulate again when one changes.
    rule = timing_support.REPEATS, LINEAR_RATIO_LIMIT, timing_support.MAX_REPEATS, CONFIRMED_RATIO_LIMIT
    assert rule == (3, 6.0, 10, 5.5)


def test_a_first_look_between_the_two_limits_passes_without_more_rounds(
    clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(timing_support, "repeats_for", lambda run: 1)
    between = (CONFIRMED_RATIO_LIMIT + LINEAR_RATIO_LIMIT) / 2
    assert_linear(clock.costing(1.0), clock.costing(between))
    assert clock.now == pytest.approx(timing_support.REPEATS * (1.0 + between))
