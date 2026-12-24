"""The helper that tells a linear scan from a quadratic one must do both (#338)."""

from __future__ import annotations

import random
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


@pytest.fixture
def _all_rounds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every measurement takes REPEATS rounds: these tests count calls of the calibration, not of the budget."""
    monkeypatch.setattr(timing_support, "MEASURED_BUDGET_SECONDS", float("inf"))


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


def counting(clock: FakeClock, calls: dict[str, int], name: str, costs: Callable[[int], float]) -> Callable[[], None]:
    """A callable that counts its calls in ``calls[name]`` and costs ``costs(call number)`` fake seconds."""

    def run() -> None:
        calls[name] += 1
        clock.now += costs(calls[name])

    return run


def test_the_large_size_is_called_n_times_and_the_small_one_four_times_as_many(
    clock: FakeClock, _all_rounds: None
) -> None:
    calls = {"small": 0, "large": 0}
    small, large = MIN_MEASURED_SECONDS / 10, MIN_MEASURED_SECONDS / 2  # the small size needs 4 calls for a fourth
    measured = timing_support.measure(
        counting(clock, calls, "small", lambda _n: small), counting(clock, calls, "large", lambda _n: large)
    )
    assert measured == pytest.approx((4 * small, 4 * large))  # the time of 4 calls of each
    # Calibration takes 1, 2 and 4 calls (a fourth of the minimum); then REPEATS runs of 16 calls of the small size and
    # of 4 of the large one.
    assert calls == {"small": 7 + timing_support.REPEATS * 16, "large": timing_support.REPEATS * 4}


def test_the_best_of_all_eight_runs_of_each_size_is_kept_each_size_on_its_own(
    monkeypatch: pytest.MonkeyPatch, clock: FakeClock, _all_rounds: None
) -> None:
    monkeypatch.setattr(timing_support, "repeats_for", lambda *_args: 1)
    # The time of the four calls of each run of the small size, and of the one call of each run of the large one. The
    # best small run is the seventh and the best large one the sixth: past the fewest rounds, neither first nor last
    # (keeping the first or the last run would not pass), and not of the same round, since each size keeps its own
    # best (the ratio is not of a pair measured side by side).
    small_runs = iter([2.0, 0.6, 1.2, 0.8, 0.9, 1.0, 0.4, 0.5])
    large_runs = iter([4.0, 3.0, 1.1, 5.0, 1.5, 0.9, 2.0, 1.2])
    count = {"small": 0, "large": 0}

    def small() -> None:
        if count["small"] % timing_support.SIZE_FACTOR == 0:
            small.current = next(small_runs) / timing_support.SIZE_FACTOR  # type: ignore[attr-defined]
        count["small"] += 1
        clock.now += small.current  # type: ignore[attr-defined]

    def large() -> None:
        count["large"] += 1
        clock.now += next(large_runs)

    best_small, best_large = timing_support.measure(small, large)
    assert count == {"small": timing_support.REPEATS * SIZE_FACTOR, "large": timing_support.REPEATS}
    assert best_small == pytest.approx(0.4 / timing_support.SIZE_FACTOR)  # the best run of four calls, for one call
    assert best_large == pytest.approx(0.9)


def test_a_warm_run_shorter_than_the_minimum_is_measured_again_with_more_calls(
    clock: FakeClock, _all_rounds: None
) -> None:
    # The calibration call is slow (cold), the later ones sixteen times as fast: 1 call is too short, then 2, then 4.
    calls = {"small": 0, "large": 0}
    small = counting(clock, calls, "small", lambda n: MIN_MEASURED_SECONDS if n == 1 else MIN_MEASURED_SECONDS / 16)
    large = counting(clock, calls, "large", lambda _n: MIN_MEASURED_SECONDS)
    measured = timing_support.measure(small, large)
    assert measured == pytest.approx((MIN_MEASURED_SECONDS / 4, 4 * MIN_MEASURED_SECONDS))
    # One calibration call, then REPEATS runs of 1, of 2 and of 4 calls of the large size (4 times as many: small).
    assert calls == {"small": 1 + timing_support.REPEATS * 4 * 7, "large": timing_support.REPEATS * 7}


def test_the_recalibration_stops_for_a_callable_that_keeps_getting_cheaper(clock: FakeClock, _all_rounds: None) -> None:
    calls = {"small": 0, "large": 0}
    small = counting(clock, calls, "small", lambda n: MIN_MEASURED_SECONDS if n == 1 else MIN_MEASURED_SECONDS / 10_000)
    large = counting(clock, calls, "large", lambda _n: MIN_MEASURED_SECONDS)
    small_seconds, large_seconds = timing_support.measure(small, large)
    doublings = sum(2**n for n in range(timing_support.MAX_RECALIBRATIONS + 1))
    assert calls["small"] == 1 + timing_support.REPEATS * 4 * doublings
    assert small_seconds < timing_support.SHORTEST_KEPT_SECONDS  # the last measurement stands, short as it is
    assert large_seconds == pytest.approx(MIN_MEASURED_SECONDS * 2**timing_support.MAX_RECALIBRATIONS)


def test_no_run_asks_for_more_calls_than_the_maximum(
    monkeypatch: pytest.MonkeyPatch, clock: FakeClock, _all_rounds: None
) -> None:
    monkeypatch.setattr(timing_support, "MAX_CALLS", 32)
    calls = {"small": 0, "large": 0}
    small = counting(clock, calls, "small", lambda n: MIN_MEASURED_SECONDS if n == 1 else MIN_MEASURED_SECONDS / 10_000)
    timing_support.measure(small, counting(clock, calls, "large", lambda _n: MIN_MEASURED_SECONDS))
    # Runs of 4, 8, 16 and 32 calls of the small size; the next one, of 64, is not made.
    assert calls["small"] == 1 + timing_support.REPEATS * (4 + 8 + 16 + 32)


def test_a_callable_that_never_moves_the_clock_fails_with_the_count_instead_of_running_on(clock: FakeClock) -> None:
    calls = {"n": 0}

    def free() -> None:
        calls["n"] += 1

    with pytest.raises(AssertionError, match=r"not reached in \d+ calls"):
        timing_support.repeats_for(free)
    assert calls["n"] < 2 * timing_support.MAX_CALLS


def test_a_warm_run_a_little_short_of_its_share_is_measured_again(clock: FakeClock, _all_rounds: None) -> None:
    # Warm calls cost 0.7 of their share: under the 0.9 that SHORTEST_KEPT_SECONDS allows, so the calls double once.
    calls = {"small": 0, "large": 0}
    share = MIN_MEASURED_SECONDS / SIZE_FACTOR
    small = counting(clock, calls, "small", lambda n: share if n == 1 else 0.7 * share)
    small_seconds, _ = timing_support.measure(small, counting(clock, calls, "large", lambda _n: MIN_MEASURED_SECONDS))
    assert small_seconds == pytest.approx(2 * 0.7 * share)
    assert calls["small"] == 1 + timing_support.REPEATS * (4 + 8)


def test_the_budget_starts_again_after_a_recalibration(clock: FakeClock) -> None:
    # Warm small calls cost half their share, so the first pass (eight rounds of 0.5 + 1.25 minimums, 14 in all) is
    # measured again with twice the calls. That pass, of rounds of 1 + 2.5 minimums, keeps all eight (24.5 measured
    # after seven, under the 32 of the budget) only if the 14 of the first pass are not counted: with them it would
    # stop after six (31.5 after five).
    calls = {"small": 0, "large": 0}
    share = MIN_MEASURED_SECONDS / SIZE_FACTOR
    small = counting(clock, calls, "small", lambda n: share if n == 1 else share / 2)
    large = counting(clock, calls, "large", lambda _n: 1.25 * MIN_MEASURED_SECONDS)
    assert timing_support.measure(small, large) == pytest.approx((share, 2.5 * MIN_MEASURED_SECONDS))
    assert calls == {"small": 1 + timing_support.REPEATS * (4 + 8), "large": timing_support.REPEATS * (1 + 2)}


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The number of calls each timed run is asked for, with MAX_CALLS at 64: a fourth of it is 16."""
    monkeypatch.setattr(timing_support, "MAX_CALLS", 64)
    counts: list[int] = []
    seconds = timing_support._seconds  # noqa: SLF001

    def spied(run: Callable[[], object], times: int) -> float:
        counts.append(times)
        return seconds(run, times)

    monkeypatch.setattr(timing_support, "_seconds", spied)
    return counts


def test_the_calibration_goes_up_to_a_fourth_of_the_maximum_calls(clock: FakeClock, asked: list[int]) -> None:
    # 16 calls of a sixtieth reach a fourth of the minimum, 8 do not: 16 is MAX_CALLS // 4, the largest it may give.
    assert timing_support.repeats_for(clock.costing(MIN_MEASURED_SECONDS / 60), MIN_MEASURED_SECONDS / 4) == (
        timing_support.MAX_CALLS // SIZE_FACTOR
    )
    assert asked == [1, 2, 4, 8, 16]


def test_the_calibration_fails_rather_than_go_past_a_fourth_of_the_maximum_calls(
    clock: FakeClock, asked: list[int]
) -> None:
    # 16 calls of a seventieth fall short of a fourth of the minimum; 32 would reach it, but would ask a small run of
    # 128 calls, twice MAX_CALLS.
    with pytest.raises(AssertionError, match=r"not reached in 16 calls"):
        timing_support.repeats_for(clock.costing(MIN_MEASURED_SECONDS / 70), MIN_MEASURED_SECONDS / 4)
    assert asked == [1, 2, 4, 8, 16]


def test_a_small_run_at_the_largest_calibration_asks_for_exactly_the_maximum(
    clock: FakeClock, asked: list[int], _all_rounds: None
) -> None:
    timing_support.measure(clock.costing(MIN_MEASURED_SECONDS / 60), clock.costing(MIN_MEASURED_SECONDS))
    assert max(asked) == timing_support.MAX_CALLS  # the small runs: 4 times the 16 calls of the calibration
    assert asked[5:] == [64, 16] * timing_support.REPEATS


def test_one_disturbed_measurement_does_not_fail_a_linear_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    results = iter([(0.012, 0.084), (0.012, 0.048)])
    monkeypatch.setattr(timing_support, "measure", lambda _small, _large: next(results))
    assert_linear(lambda: None, lambda: None)


def test_a_ratio_under_the_limit_is_measured_once(monkeypatch: pytest.MonkeyPatch) -> None:
    results = iter([(0.012, 0.048)])  # a second call of measure would raise StopIteration
    monkeypatch.setattr(timing_support, "measure", lambda _small, _large: next(results))
    assert_linear(lambda: None, lambda: None)


def test_a_ratio_under_the_limit_after_one_over_it_ends_the_measurements(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    results = iter([(0.01, 0.07), (0.01, 0.05)])

    def measured(_small: object, _large: object) -> tuple[float, float]:
        calls.append(1)
        return next(results)

    monkeypatch.setattr(timing_support, "measure", measured)
    assert_linear(lambda: None, lambda: None)
    assert calls == [1, 1]  # the first at or over the limit, the second below it: no third


def test_the_message_lists_every_measurement_and_the_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    results = iter([(0.01, 0.16), (0.01, 0.12)])
    monkeypatch.setattr(timing_support, "measure", lambda _small, _large: next(results))
    # The headline gives the last measurement, the one that decided; the list gives them all.
    rule = r"took 0\.120s against 0\.010s: 12\.0x.*every one of 2 measurements was at or over it: 16\.0x, 12\.0x"
    with pytest.raises(AssertionError, match=rule):
        assert_linear(lambda: None, lambda: None)


def _fails_in(true_ratio: float, sd: float, trials: int = 2_000) -> float:
    """The share of ``trials`` in which a scan of ratio ``true_ratio`` fails, each measurement being noisy by ``sd``.

    A model, not a measurement: the noise of each measurement is independent and Gaussian. It pins what the rule does
    with ``ATTEMPTS`` under that model, so a change of the rule shows; it says nothing of the noise of a real runner,
    where a disturbance can last through both measurements (#460)."""
    rng = random.Random(338)  # noqa: S311 -- a seeded noise model, not a secret
    failed = 0
    for _ in range(trials):
        failed += all(
            true_ratio * (1 + rng.gauss(0, sd)) >= timing_support.LINEAR_RATIO_LIMIT
            for _ in range(timing_support.ATTEMPTS)
        )
    return failed / trials


def test_the_policy_keeps_a_linear_scan_and_a_clear_regression_apart() -> None:
    # sd of 0.20 on a ratio of 4 (5 %), more than the 0.13 that the measurements beside twice as many busy loops as
    # cores gave.
    assert _fails_in(SIZE_FACTOR, 0.05) == 0  # linear: never
    assert _fails_in(SIZE_FACTOR * 2, 0.05) == 1  # 8x: always
    assert _fails_in(SIZE_FACTOR * 4, 0.05) == 1  # quadratic: always


def test_the_policy_catches_a_borderline_regression_about_half_the_time_not_always() -> None:
    # What the second measurement costs, pinned so that a change of ATTEMPTS shows: a ratio 3 % over the limit.
    # One measurement would fail it about 70 % of the time, two (both over) about half.
    limit = timing_support.LINEAR_RATIO_LIMIT
    share = _fails_in(limit * 1.03, 0.05)
    assert LOWEST_SHARE < share < HIGHEST_SHARE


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


LOWEST_SHARE, HIGHEST_SHARE = 0.35, 0.65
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


def test_the_two_sizes_alternate(monkeypatch: pytest.MonkeyPatch, clock: FakeClock, _all_rounds: None) -> None:
    order: list[str] = []
    monkeypatch.setattr(timing_support, "repeats_for", lambda *_args: 1)

    def timed(name: str) -> Callable[[], None]:
        def run() -> None:
            order.append(name)
            clock.now += MIN_MEASURED_SECONDS

        return run

    timing_support.measure(timed("small"), timed("large"))
    assert order == (["small"] * SIZE_FACTOR + ["large"]) * timing_support.REPEATS


@pytest.mark.parametrize(
    ("small_call", "times", "rounds"),
    [
        # Calibrated runs just under twice the minimum, the longest a calibration leaves: every round.
        (0.499 * MIN_MEASURED_SECONDS, 1, timing_support.REPEATS),  # one call: runs of 1.996 minimums
        (0.2499 * MIN_MEASURED_SECONDS, 2, timing_support.REPEATS),  # two calls: runs of 1.9992 minimums
        # One call over its share: rounds of 6 minimums, 30 after five, the budget of 32 passed after six.
        (0.75 * MIN_MEASURED_SECONDS, 1, 6),
        (10 * MIN_MEASURED_SECONDS, 1, timing_support.MIN_REPEATS),  # one call over the budget: the fewest rounds
    ],
    ids=["calibrated-one-call", "calibrated-two-calls", "between", "slow"],
)
def test_a_measurement_stops_once_its_runs_have_measured_the_budget(
    clock: FakeClock, small_call: float, times: int, rounds: int
) -> None:
    # A callable slower than its share is called 4 times per small run all the same: rounds cost more than the
    # minimum, and eight of them cost up to four times what the old three did. A calibrated one never meets the budget.
    calls = {"small": 0, "large": 0}
    small = counting(clock, calls, "small", lambda _n: small_call)
    large = counting(clock, calls, "large", lambda _n: SIZE_FACTOR * small_call)
    assert timing_support.measure(small, large) == pytest.approx((times * small_call, times * SIZE_FACTOR * small_call))
    # The calibration calls (1, then 2, ... up to times), then the rounds of 4 * times small calls and times large.
    assert calls == {"small": 2 * times - 1 + rounds * SIZE_FACTOR * times, "large": rounds * times}
