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

- Each timed run repeats the callable enough times that the run at the small size lasts at least
  ``MIN_MEASURED_SECONDS``, and the run at the large size repeats it as many times. A scan of microseconds is
  therefore compared on milliseconds of work, where the timer and start-up costs no longer decide the ratio, and the
  limit is a plain ratio at every size: there is no absolute allowance under which quadratic growth passes.
- The small and large runs alternate, and the best of ``REPEATS`` of each is kept: a spike that hits one run is left
  out, and load that changes during the test affects both sizes alike.  ``scripts/contention_check.py`` runs the suite
  twice at once beside CPU-bound loops to check that this holds (#362).
- A small run that turns out shorter than ``MIN_MEASURED_SECONDS`` once warm is measured again with twice the calls,
  at most ``MAX_RECALIBRATIONS`` times; after that the last measurement stands and the ratio decides, so a callable
  that keeps getting cheaper cannot make the test run away.
- The test is an "any of ``ATTEMPTS`` measurements is under the limit" test (#460). Hosted runners gave single ratios
  of 6.8x and 7.5x for linear scans that passed on the next run; the cause was not reproduced. Three is a judgement,
  not a measurement: if a disturbance hit one measurement with probability p and the measurements were independent,
  a false failure would need p cubed. A passing test costs what it did, unless
  the first ratio is over the limit. A failing one runs up to ``ATTEMPTS`` measurements, and each can take up to
  ``2 ** (MAX_RECALIBRATIONS + 1) - 1`` (31) times the calls of a single round when the small run keeps coming out
  short: a bound, not the usual cost. What the
  retry costs in detection: a quadratic scan is over the limit in every measurement, so it still fails (the negative
  controls of ``scripts/run_timing_controls.py`` fail at 8.7x to 16.4x); a term near the 0.8 bound below, whose ratio
  straddles the limit, is seen less often; a regression that comes and goes with load or cache state is not what a
  ratio guards, and an exact operation count is (see the held-line stream). Each measurement keeps its own best small
  and best large run, as before: the pair is compared inside one measurement, never across two.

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
REPEATS = 3
# A warm small run may fall this far short of the calibrated minimum before it is measured again.
SHORTEST_KEPT_SECONDS = 0.9 * MIN_MEASURED_SECONDS
# How many measurements in a row must be over the limit before the test fails.
ATTEMPTS = 3
# How many times the calls of a too-short small run are doubled before the measurement stands as it is.
MAX_RECALIBRATIONS = 4


def _seconds(run: Callable[[], object], times: int) -> float:
    started = CLOCK()
    for _ in range(times):
        run()
    return CLOCK() - started


def repeats_for(run: Callable[[], object], least: float = MIN_MEASURED_SECONDS) -> int:
    """How many calls of ``run`` take at least ``least`` seconds (a power of two)."""
    times = 1
    while _seconds(run, times) < least:
        times *= 2
    return times


def measure(small: Callable[[], object], large: Callable[[], object]) -> tuple[float, float]:
    """The best time of ``small`` and of ``large``, each called the same number of times, the runs alternating."""
    times = repeats_for(small)
    recalibrations = 0
    while True:
        small_seconds = large_seconds = float("inf")
        for _ in range(REPEATS):
            small_seconds = min(small_seconds, _seconds(small, times))
            large_seconds = min(large_seconds, _seconds(large, times))
        # The calibration timed cold calls; warm ones can be faster and leave the small run too short to compare.
        if small_seconds >= SHORTEST_KEPT_SECONDS or recalibrations == MAX_RECALIBRATIONS:
            return small_seconds, large_seconds
        times *= 2
        recalibrations += 1


def assert_linear(small: Callable[[], object], large: Callable[[], object], what: str = "") -> None:
    """Fail when ``large`` (``SIZE_FACTOR`` times the work of ``small``) takes ``LINEAR_RATIO_LIMIT`` times as long.

    Build the inputs before calling: only the two callables are timed, and each runs several times.
    """
    small_seconds, large_seconds = measure(small, large)
    for _ in range(ATTEMPTS - 1):
        if large_seconds < small_seconds * LINEAR_RATIO_LIMIT:
            break
        small_seconds, large_seconds = measure(small, large)
    assert large_seconds < small_seconds * LINEAR_RATIO_LIMIT, (
        f"{what + ': ' if what else ''}{SIZE_FACTOR} times the input took {large_seconds:.3f}s against "
        f"{small_seconds:.3f}s: {large_seconds / max(small_seconds, 1e-9):.1f}x, not about {SIZE_FACTOR}x, "
        f"(the last of {ATTEMPTS} measurements; the test passes if any one is under the limit)"
    )
