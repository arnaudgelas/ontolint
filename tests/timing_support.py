"""How the tests that pin a scan to linear time decide that it is linear.

Each such test guards a fix for quadratic or exponential backtracking. An absolute limit measures the machine and
the scan together: a busy laptop or a slow runner fails a correct change (#338). The helper instead times the same
scan at one size and at twice that size, on the same machine in the same process, and compares the two. A linear
scan doubles; a quadratic one quadruples; an exponential one grows far faster.

How the comparison is made:

- The clock is the CPU time of the calling thread (``time.thread_time``), not wall time. Other processes on a busy
  machine take wall time from the scan but no CPU time of its thread: under two full suites running side by side, a
  linear scan of 20 ms measured 2.0x to 2.4x on this clock and 2x to 8x on ``perf_counter``. The timed callable must
  therefore do its work in the calling thread; work in another thread or process is not counted.

- Each timed run repeats the callable enough times that the run at the small size lasts at least
  ``MIN_MEASURED_SECONDS``, and the run at the large size repeats it as many times. A scan of microseconds is
  therefore compared on milliseconds of work, where the timer and start-up costs no longer decide the ratio, and the
  limit is a plain ratio at every size: there is no absolute allowance under which 4x growth passes.
- The small and large runs alternate, and the best of ``REPEATS`` of each is kept: a spike that hits one run is left
  out, and load that changes during the test affects both sizes alike.

What a ratio can see: a cost ``L + Q`` at the small size (linear part ``L``, quadratic part ``Q``) becomes
``2L + 4Q`` at twice the size, which stays under 3x while ``Q < L``. The check catches a regression whose quadratic
part is at least as large as the linear work at the tested size, which is what the backtracking regressions it
guards cost (seconds against milliseconds at these sizes). It does not see a quadratic term still smaller than the
linear work; only a larger size or an operation count would.
"""

from __future__ import annotations

import time
from collections.abc import Callable

# A linear scan takes about 2 times as long at twice the size, a quadratic one about 4 times.
LINEAR_RATIO_LIMIT = 3.0
CLOCK = time.thread_time
# The least work a timed run measures; below it, the clock's resolution (about 15 ms on Windows) and start-up costs
# dominate.
MIN_MEASURED_SECONDS = max(0.02, 10 * time.get_clock_info("thread_time").resolution)
REPEATS = 3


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
    small_seconds = large_seconds = float("inf")
    for _ in range(REPEATS):
        small_seconds = min(small_seconds, _seconds(small, times))
        large_seconds = min(large_seconds, _seconds(large, times))
    return small_seconds, large_seconds


def assert_linear(small: Callable[[], object], large: Callable[[], object], what: str = "") -> None:
    """Fail when ``large`` (twice the work of ``small``) takes ``LINEAR_RATIO_LIMIT`` times as long or more.

    Build the inputs before calling: only the two callables are timed, and each runs several times.
    """
    small_seconds, large_seconds = measure(small, large)
    assert large_seconds < small_seconds * LINEAR_RATIO_LIMIT, (
        f"{what + ': ' if what else ''}twice the input took {large_seconds:.3f}s against {small_seconds:.3f}s: "
        f"{large_seconds / max(small_seconds, 1e-9):.1f}x, not about 2x"
    )
