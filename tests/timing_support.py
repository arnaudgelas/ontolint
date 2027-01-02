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

What a ratio can see: a cost ``L + Q`` at the small size (linear part ``L``, quadratic part ``Q``) becomes
``4L + 16Q`` at four times the size, which stays under the 6x limit while ``Q < L / 5``. At the large size, where the
quadratic part has four times the share it has at the small one, the check fails a regression whose quadratic part
is at least 0.8 of the linear work. Twice the size against a 3x limit needed 2: for the same large input and the
same margin over a linear scan (4x against 6x, as 2x against 3x), four times the size sees a term 2.5 times smaller.
The backtracking regressions these tests guard cost seconds against milliseconds at these sizes, far above either
bound. A quadratic term smaller still is not seen; only a larger input or an operation count would see it.

What a failure says: on hosted runners a linear scan has measured 6x to 7.5x, and the cause is not known (#460). So the
message of a failure also holds both times of every round, how often each run called the scan, the processor, the
time the hypervisor took from the machine, and the Python build (:func:`evidence`). They are read only when the
comparison has failed: a passing test reads none of them, and no value read there changes the verdict. The scans come
as two callables of fixed size, so the ratio at another size is not among them.
"""

from __future__ import annotations

import os
import platform
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

# The large input is SIZE_FACTOR times the small one. A linear scan then takes about 4 times as long, a quadratic one
# about 16 times; the limit keeps the margin of 1.5 over the linear ratio.
SIZE_FACTOR = 4
LINEAR_RATIO_LIMIT = 1.5 * SIZE_FACTOR
CLOCK = time.thread_time
# The least work a timed run measures; below it, the clock's resolution (about 15 ms on Windows) and start-up costs
# dominate.
MIN_MEASURED_SECONDS = max(0.02, 10 * time.get_clock_info("thread_time").resolution)
REPEATS = 3
PROC = Path("/proc")


@dataclass
class Rounds:
    """What :func:`measure` timed: how often each run called its callable, and both times of each round, in seconds."""

    times: int = 0
    seconds: list[tuple[float, float]] = field(default_factory=list)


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


def measure(
    small: Callable[[], object], large: Callable[[], object], rounds: Rounds | None = None
) -> tuple[float, float]:
    """The best time of ``small`` and of ``large``, each called the same number of times, the runs alternating.

    ``rounds``, if given, is filled with every time the best ones were taken from.
    """
    rounds = Rounds() if rounds is None else rounds
    rounds.times = repeats_for(small)
    for _ in range(REPEATS):
        rounds.seconds.append((_seconds(small, rounds.times), _seconds(large, rounds.times)))
    return min(s for s, _ in rounds.seconds), min(s for _, s in rounds.seconds)


def _rounds_text(rounds: Rounds) -> str:
    each = (f"{s * 1e3:.3f} -> {b * 1e3:.3f} ms ({b / max(s, 1e-9):.2f}x)" for s, b in rounds.seconds)
    return f"{', '.join(each)}; {rounds.times} call(s) per run"


def _cpu_model() -> str:
    if sys.platform == "darwin":
        argv = ["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"]
        return subprocess.run(argv, capture_output=True, text=True, check=True, timeout=10).stdout.strip()  # noqa: S603
    if sys.platform == "linux":
        for line in (PROC / "cpuinfo").read_text(encoding="utf-8", errors="replace").splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "model name":  # an Arm kernel does not give one
                return value.strip()
    return os.environ.get("PROCESSOR_IDENTIFIER") or platform.machine()


def _cpu_count() -> str:
    return f"{os.cpu_count()}, {os.process_cpu_count()} usable by this process"


def _steal() -> str:
    """The time the hypervisor gave to other machines, as Linux counts it from boot, over all processors."""
    fields = (PROC / "stat").read_text(encoding="ascii").splitlines()[0].split()
    ticks = [int(tick) for tick in fields[1:9]]  # user nice system idle iowait irq softirq steal; guests are in user
    return f"{ticks[7]} of {sum(ticks)} ticks since boot ({ticks[7] / sum(ticks):.2%})"


def _read(value: Callable[[], str]) -> str:
    """What ``value`` returns, or why it could not: nothing read for the message may hide the failure it is about."""
    try:
        return value()
    except Exception as error:  # noqa: BLE001 -- see above
        return f"not available ({type(error).__name__})"


def evidence(rounds: Rounds) -> str:
    """What #460 needs to know about a failure, one value per line; a value that cannot be read says so."""
    values: dict[str, Callable[[], str]] = {
        "rounds": lambda: _rounds_text(rounds),
        "CPU model": _cpu_model,
        "CPU count": _cpu_count,
        "steal time": _steal,
        "Python": lambda: " ".join(sys.version.split()),
    }
    return "\n".join(f"  {name}: {_read(value)}" for name, value in values.items())


def assert_linear(small: Callable[[], object], large: Callable[[], object], what: str = "") -> None:
    """Fail when ``large`` (``SIZE_FACTOR`` times the work of ``small``) takes ``LINEAR_RATIO_LIMIT`` times as long.

    Build the inputs before calling: only the two callables are timed, and each runs several times.
    """
    rounds = Rounds()
    small_seconds, large_seconds = measure(small, large, rounds)
    assert large_seconds < small_seconds * LINEAR_RATIO_LIMIT, (
        f"{what + ': ' if what else ''}{SIZE_FACTOR} times the input took {large_seconds:.3f}s against "
        f"{small_seconds:.3f}s: {large_seconds / max(small_seconds, 1e-9):.1f}x, not about {SIZE_FACTOR}x\n"
        f"{evidence(rounds)}"
    )
