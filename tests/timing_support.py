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
- A disturbance may outlast ``REPEATS`` rounds (a hosted runner measured 6.7x for a linear scan; why is not known,
  #460), so when the best times after them are at or over the limit, the rounds go on to ``MAX_REPEATS`` and the best
  of all of them is judged, once, against the lower ``CONFIRMED_RATIO_LIMIT``.  More rounds alone would let a scan just
  over 6x pass more often, since each one is another chance of a low ratio; the lower limit takes most of that back,
  and a linear scan that is no longer disturbed (about 4x) is still well under it.  Simulated with 5 % Gaussian timing
  noise, a ratio of 6.2x fails 72 % of the time with three rounds only, 61 % with ten judged against 6x and 72 % with
  ten judged against 5.5x.  With 10 % noise it is 61 %, 45 % and 57 %, and with 20 % noise 56 %, 38 % and 44 %: a
  second look can only acquit, so some detection near the limit is lost when the noise is large.  This lowers the
  odds of a false failure; it does not remove the unknown disturbance behind it.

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
# The rounds taken when the ratio is at or over the limit after REPEATS, and the limit their best times are judged by.
MAX_REPEATS = 10
CONFIRMED_RATIO_LIMIT = 5.5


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


def measure(small: Callable[[], object], large: Callable[[], object]) -> tuple[float, float, float]:
    """The best time of ``small`` and of ``large``, and the limit their ratio is judged by.

    Each is called the same number of times, the runs alternating: ``REPEATS`` rounds against ``LINEAR_RATIO_LIMIT``,
    or, when the best times are then at or over it, ``MAX_REPEATS`` rounds in all against ``CONFIRMED_RATIO_LIMIT``.
    """
    times = repeats_for(small)
    small_seconds = large_seconds = float("inf")
    for done in range(1, MAX_REPEATS + 1):
        small_seconds = min(small_seconds, _seconds(small, times))
        large_seconds = min(large_seconds, _seconds(large, times))
        if done == REPEATS and large_seconds < small_seconds * LINEAR_RATIO_LIMIT:
            return small_seconds, large_seconds, LINEAR_RATIO_LIMIT
    return small_seconds, large_seconds, CONFIRMED_RATIO_LIMIT


def assert_linear(small: Callable[[], object], large: Callable[[], object], what: str = "") -> None:
    """Fail when ``large`` (``SIZE_FACTOR`` times the work of ``small``) takes too many times as long (:func:`measure`).

    Build the inputs before calling: only the two callables are timed, and each runs several times.
    """
    small_seconds, large_seconds, limit = measure(small, large)
    assert large_seconds < small_seconds * limit, (
        f"{what + ': ' if what else ''}{SIZE_FACTOR} times the input took {large_seconds:.3f}s against "
        f"{small_seconds:.3f}s: {large_seconds / max(small_seconds, 1e-9):.1f}x, not about {SIZE_FACTOR}x"
    )
