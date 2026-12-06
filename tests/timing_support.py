"""How the tests that pin a scan to linear time decide that it is linear.

Each such test guards a fix for quadratic or exponential backtracking. An absolute limit measures the machine and
the scan together: a busy laptop or a slow runner fails a correct change (#338). The helper instead times the same
scan at one size and at twice that size, on the same machine in the same process, and compares the two. A linear
scan doubles; a quadratic one quadruples; an exponential one grows far faster. Taking the best of a few runs of
each size leaves out a spike that hits one run.
"""

from __future__ import annotations

import time
from collections.abc import Callable

# A linear scan takes about 2 times as long at twice the size, a quadratic one about 4 times.
LINEAR_RATIO_LIMIT = 3.0
# Below this, timer resolution and start-up costs dominate and a ratio says nothing.
NOISE_FLOOR_SECONDS = 0.02
REPEATS = 3


def best_seconds(run: Callable[[], object], repeats: int = REPEATS) -> float:
    best = float("inf")
    for _ in range(repeats):
        started = time.perf_counter()
        run()
        best = min(best, time.perf_counter() - started)
    return best


def assert_linear(small: Callable[[], object], large: Callable[[], object]) -> None:
    """Fail when ``large`` (twice the work of ``small``) takes much more than twice as long.

    Build the inputs before calling: only the two callables are timed, and each runs several times.
    """
    small_seconds = best_seconds(small)
    large_seconds = best_seconds(large)
    # The noise floor is added to the small run, not substituted for it: a 5 ms scan that takes 50 ms at twice the
    # size is a 10x growth and must fail, while a scan of microseconds still has the floor's room for timer noise.
    limit = max(small_seconds * LINEAR_RATIO_LIMIT, small_seconds + NOISE_FLOOR_SECONDS)
    assert large_seconds < limit, (
        f"twice the input took {large_seconds:.3f}s against {small_seconds:.3f}s: "
        f"{large_seconds / max(small_seconds, 1e-9):.1f}x, not about 2x"
    )
