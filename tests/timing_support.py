"""How the tests that pin a scan to linear time decide that it is linear.

Each such test guards a fix for quadratic or exponential backtracking. An absolute limit measures the machine and
the scan together: a busy laptop or a slow runner fails a correct change (#338). The helper instead times the same
scan at one size and at ``SIZE_FACTOR`` (four) times that size, on the same machine in the same process, and compares
the two. A linear scan takes four times as long; a quadratic one sixteen times; an exponential one far longer.

How the comparison is made:

- The clock is the CPU time of the calling thread (``time.thread_time``), not wall time. Other processes on a busy
  machine take wall time from the scan but no CPU time of its thread: under two full suites running side by side, a
  linear scan of 20 ms measured 2.0x to 2.4x on this clock and 2x to 8x on ``perf_counter``. The timed callable must
  therefore do its work in the calling thread; work in another thread or process is not counted.
- The timed callables must give the same work on every call: build the input outside, and do not consume an
  iterator, fill a sink or warm a cache that the next call reads. The small one is called ``SIZE_FACTOR`` times as
  often as the large one, so a callable whose cost changes with the number of calls makes the ratio measure that
  change, not the size of the input.

- Each timed run repeats the callable enough times to last at least ``MIN_MEASURED_SECONDS``. A scan of
  microseconds is therefore compared on milliseconds of work, where the timer and start-up costs no longer decide the
  ratio, and the limit is a plain ratio at every size: there is no absolute allowance under which quadratic growth
  passes.
- The two runs that are compared last as long as each other. The large input is called ``n`` times and the small one
  ``SIZE_FACTOR * n`` times (its time is divided by ``SIZE_FACTOR``), so a linear scan gives two runs of the same
  length, each about ``MIN_MEASURED_SECONDS``. Runs of 20 ms against 80 ms were what this helper compared before:
  the short run finds a quiet slot that the long one cannot, and the best of each, taken separately, then reads
  high. On one real scan beside twice as many CPU-bound loops as cores (macOS, 80 measurements each), the median
  ratio was 4.24 where 4.00 is exact, and 3.99 to 4.02 with runs of equal length.
- The small and large runs alternate, and the best of ``REPEATS`` of each is kept: a spike that hits one run is left
  out, and load that changes during the test affects both sizes alike. Eight runs of 20 ms cost about what three
  of 20 ms and 80 ms did, and the standard deviation of the ratio fell from 0.31 to 0.13, the largest ratio from
  4.78 to 4.46 (five runs of 20 ms: 0.25; five of 80 ms: 0.19, at two and a half times the cost). The median of
  paired ratios was tried and not kept: its spread was as large as the old rule's and its lowest ratio fell to 2.8,
  so a regression could read as linear on a noisy sample. A limit of this design: each size keeps its own best, so
  the two can come from different rounds, and the ratio is not of a pair measured side by side. With runs of equal
  length a quiet slot is as likely for either size, but that is an argument, not a measurement: that the two minima
  neither hide nor invent a regression on the hosted runners is not shown (a comparison of estimators is #465).
  The cost above holds only when the runs last about the minimum. The calibration doubles the calls until a run
  lasts the minimum, so a calibrated run lasts less than twice it, and a round of two runs less than four times it.
  A callable that takes longer than its share in one call makes every run longer still, so a measurement starts no
  round after ``MIN_REPEATS`` once its runs have measured ``MEASURED_BUDGET_SECONDS``, what ``REPEATS`` calibrated
  rounds cost at most. A calibrated callable never reaches it before the last round and keeps all ``REPEATS``; one
  whose single call is far over its share keeps ``MIN_REPEATS``. ``scripts/contention_check.py`` runs the suite
  twice at once beside CPU-bound loops to check that this holds (#362).
- A run that turns out shorter than ``MIN_MEASURED_SECONDS`` once warm is measured again with twice the calls,
  at most ``MAX_RECALIBRATIONS`` times, and no run is asked for more than ``MAX_CALLS`` calls: a callable that
  keeps getting cheaper, or one that never moves the clock, ends the measurement (the last stands, or the test
  fails with the count) instead of running on. This bounds the number of calls, not the wall time: a callable that
  waits (I/O, a lock, a sleep) spends no CPU time of its thread, so each call can last any time before the count is
  reached; ``pytest-timeout`` is the only wall-clock bound.
- A ratio passes only below the limit; exactly the limit fails. A ratio at or over it is measured once more, and the
  test fails when both are at or over it (#460). The hosted runners
  gave single ratios of 6.8x and 7.5x for linear scans that passed on the next run; the cause was not reproduced, and
  nothing above reproduces it either, so this is a guard against what was not explained, not a fix for it. It costs
  detection only in a narrow band: a quadratic scan is over the limit every time and fails (the negative controls of
  ``scripts/run_timing_controls.py`` fail at about 8.5x to 16.6x from run to run), while a term whose ratio straddles
  the limit is seen less often. Two measurements assume a disturbance does not last through both. The failure message
  lists every ratio.
- What the helper is for, and what it no longer promises: its safety envelope is gross, repeatable regressions. It
  fails a scan whose ratio is at or over the limit in every measurement, which is what the backtracking regressions it
  guards do (seconds against milliseconds). It does not
  promise to fail a scan whose ratio is within about a tenth of the limit (under a model of independent noise of 5 %,
  one 3 % over it fails about half the time and one 10 % over about nine times in ten; ``test_timing_support.py``
  pins that model, not the runners), nor one whose cost is superlinear only under some cache or load states. Those
  need an operation count, not a clock.
  A passing test costs what it did unless the first ratio is at or over the limit; a failing one costs two
  measurements, each at most ``MAX_CALLS`` calls per run. A regression that comes and goes with load or cache state
  is not what a ratio guards; an exact operation count is (see the held-line stream).

What a ratio can see: a cost ``L + Q`` at the small size (linear part ``L``, quadratic part ``Q``) becomes
``4L + 16Q`` at four times the size, which stays under the 6x limit while ``Q < L / 5``. At the large size, where the
quadratic part has four times the share it has at the small one, the check fails a regression whose quadratic part
is at least 0.8 of the linear work. Twice the size against a 3x limit needed 2: for the same large input and the
same margin over a linear scan (4x against 6x, as 2x against 3x), four times the size sees a term 2.5 times smaller.
The backtracking regressions these tests guard cost seconds against milliseconds at these sizes, far above either
bound. A quadratic term smaller still is not seen; only a larger input or an operation count would see it.
"""

from __future__ import annotations

import time
from collections.abc import Callable

# The large input is SIZE_FACTOR times the small one. A linear scan then takes about 4 times as long, a quadratic one
# about 16 times; the limit keeps the margin of 1.5 over the linear ratio.
SIZE_FACTOR = 4
LINEAR_RATIO_LIMIT = 1.5 * SIZE_FACTOR
CLOCK = time.thread_time
# The least work a timed run measures; below it, the clock's resolution (about 15 ms on Windows) and start-up costs
# dominate.
MIN_MEASURED_SECONDS = max(0.02, 10 * time.get_clock_info("thread_time").resolution)
REPEATS = 8
# The fewest rounds a measurement takes, and the measured work after which it starts no more: what REPEATS calibrated
# rounds cost at most. A calibrated run lasts less than twice the minimum (its calls double until it lasts the
# minimum), so a round of two runs less than four times it; after REPEATS - 1 rounds a calibrated callable has
# measured less than the budget and keeps every round. A callable slower than its share in one call is called 4 times
# per small run however long that is; without the budget eight of its rounds cost up to four times what three rounds
# of the old 1-and-4 calls did, and with it such a callable keeps MIN_REPEATS rounds.
MIN_REPEATS = 3
MEASURED_BUDGET_SECONDS = REPEATS * 2 * 2 * MIN_MEASURED_SECONDS
# A warm run of the small size may fall this far short of its share of the minimum (a fourth: it is called four times
# as often in the run that is timed) before it is measured again.
SHORTEST_KEPT_SECONDS = 0.9 * MIN_MEASURED_SECONDS / SIZE_FACTOR
# How many measurements may be at or over the limit, in a row, before the test fails.
ATTEMPTS = 2
# How many times the calls of a too-short small run are doubled before the measurement stands as it is.
MAX_RECALIBRATIONS = 4
# The most calls one timed run makes of a callable.
MAX_CALLS = 2**20


def _seconds(run: Callable[[], object], times: int) -> float:
    started = CLOCK()
    for _ in range(times):
        run()
    return CLOCK() - started


def repeats_for(run: Callable[[], object], least: float = MIN_MEASURED_SECONDS) -> int:
    """How many calls of ``run`` take at least ``least`` seconds (a power of two, at most ``MAX_CALLS // 4``)."""
    times = 1
    while _seconds(run, times) < least:
        if times * SIZE_FACTOR >= MAX_CALLS:
            message = f"{least:.3f}s of work not reached in {times} calls: too cheap, or the clock stands"
            raise AssertionError(message)
        times *= 2
    return times


def measure(small: Callable[[], object], large: Callable[[], object]) -> tuple[float, float]:
    """The time of ``times`` calls of ``small`` and of ``large``, each the best of up to ``REPEATS`` runs, alternating.

    The large run makes ``times`` calls and the small one ``SIZE_FACTOR * times``, so that a linear scan gives runs of
    the same length; the small time is returned for ``times`` calls (divided by ``SIZE_FACTOR``). After
    ``MIN_REPEATS`` rounds, no round starts once the runs have measured ``MEASURED_BUDGET_SECONDS`` together: a
    calibrated callable (each run under twice the minimum) keeps all ``REPEATS`` rounds, one slower than its share in
    a single call fewer.
    """
    times = repeats_for(small, MIN_MEASURED_SECONDS / SIZE_FACTOR)
    recalibrations = 0
    while True:
        small_seconds = large_seconds = float("inf")
        spent = 0.0
        for rounds in range(1, REPEATS + 1):
            small_run, large_run = _seconds(small, SIZE_FACTOR * times), _seconds(large, times)
            small_seconds = min(small_seconds, small_run / SIZE_FACTOR)
            large_seconds = min(large_seconds, large_run)
            spent += small_run + large_run
            if rounds >= MIN_REPEATS and spent >= MEASURED_BUDGET_SECONDS:
                break
        # The calibration timed cold calls; warm ones can be faster and leave the small run too short to compare.
        if (
            small_seconds >= SHORTEST_KEPT_SECONDS
            or recalibrations == MAX_RECALIBRATIONS
            or 2 * SIZE_FACTOR * times > MAX_CALLS
        ):
            return small_seconds, large_seconds
        times *= 2
        recalibrations += 1


def assert_linear(small: Callable[[], object], large: Callable[[], object], what: str = "") -> None:
    """Fail when ``large`` (``SIZE_FACTOR`` times the work of ``small``) takes ``LINEAR_RATIO_LIMIT`` times as long.

    Build the inputs before calling: only the two callables are timed, and each runs many times, the small one
    ``SIZE_FACTOR`` times as often. Each callable must therefore be repeatable: the same work on every call, with no
    side effect that a later call reads (a consumed iterator, a growing sink, a cache it fills). This is not checked;
    a callable that breaks it gives a ratio of its own history, not of its input. A ratio at or over the limit is
    measured again, up to ``ATTEMPTS`` measurements in all, and the test passes if any one is below it.
    """
    measured: list[tuple[float, float]] = []
    for _ in range(ATTEMPTS):
        small_seconds, large_seconds = measure(small, large)
        measured.append((small_seconds, large_seconds))
        if large_seconds < small_seconds * LINEAR_RATIO_LIMIT:
            return
    small_seconds, large_seconds = measured[-1]
    ratios = ", ".join(f"{large / max(small, 1e-9):.1f}x" for small, large in measured)
    message = (
        f"{what + ': ' if what else ''}{SIZE_FACTOR} times the input took {large_seconds:.3f}s against "
        f"{small_seconds:.3f}s: {large_seconds / max(small_seconds, 1e-9):.1f}x, not about {SIZE_FACTOR}x "
        f"(limit {LINEAR_RATIO_LIMIT:g}x; every one of {len(measured)} measurements was at or over it: {ratios})"
    )
    raise AssertionError(message)
