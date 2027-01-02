"""The helper that tells a linear scan from a quadratic one must do both (#338)."""

from __future__ import annotations

import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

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
    monkeypatch.setattr(timing_support, "measure", lambda _small, _large, _rounds: (small, large))
    if passes:
        assert_linear(lambda: None, lambda: None)
    else:
        with pytest.raises(AssertionError, match="times the input"):
            assert_linear(lambda: None, lambda: None)


def test_the_message_names_what_was_timed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(timing_support, "measure", lambda _small, _large, _rounds: (0.01, 0.16))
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


def test_the_two_sizes_alternate(monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []
    monkeypatch.setattr(timing_support, "repeats_for", lambda run: 1)
    timing_support.measure(lambda: order.append("small"), lambda: order.append("large"))
    assert order == ["small", "large"] * timing_support.REPEATS


# --- what a failure says (#460) -------------------------------------------------------------------


def _failure(clock: FakeClock, rounds: list[tuple[float, float]]) -> str:
    """The message of ``assert_linear`` for these seconds of each round, one call per run."""
    costs = iter([MIN_MEASURED_SECONDS, *(seconds for pair in rounds for seconds in pair)])  # the first calibrates

    def run() -> None:
        clock.now += next(costs)

    with pytest.raises(AssertionError) as failed:
        assert_linear(run, run, "scan")
    return str(failed.value)


QUADRATIC = [(0.1, 1.9), (0.2, 1.6), (0.3, 1.8)]
VERDICT = "scan: 4 times the input took 1.600s against 0.100s: 16.0x, not about 4x"


def test_a_failure_holds_every_round_and_what_ran_it(clock: FakeClock) -> None:
    first, rounds, *machine = _failure(clock, QUADRATIC).splitlines()
    assert first == VERDICT, "the line that scripts/run_timing_controls.py reads"
    assert rounds == (
        "  rounds: 100.000 -> 1900.000 ms (19.00x), 200.000 -> 1600.000 ms (8.00x), 300.000 -> 1800.000 ms (6.00x); "
        "1 call(s) per run"
    )
    assert [line.partition(":")[0].strip() for line in machine] == ["CPU model", "CPU count", "steal time", "Python"]


def test_a_failure_says_how_often_each_run_called_the_scan(clock: FakeClock) -> None:
    with pytest.raises(AssertionError, match=r"; 4 call\(s\) per run"):
        assert_linear(clock.costing(MIN_MEASURED_SECONDS / 4), clock.costing(MIN_MEASURED_SECONDS * 4))


def test_a_passing_run_reads_no_evidence(clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> None:
    read: list[object] = []
    monkeypatch.setattr(timing_support, "evidence", read.append)
    assert_linear(clock.costing(MIN_MEASURED_SECONDS), clock.costing(MIN_MEASURED_SECONDS * SIZE_FACTOR))
    assert read == []


@pytest.mark.parametrize("name", ["_rounds_text", "_cpu_model", "_cpu_count", "_steal"])
@pytest.mark.parametrize("error", [OSError("no"), ValueError("no"), subprocess.TimeoutExpired("sysctl", 10)])
def test_a_value_that_cannot_be_read_does_not_hide_the_failure(
    clock: FakeClock, monkeypatch: pytest.MonkeyPatch, name: str, error: Exception
) -> None:
    def broken(*_args: object) -> str:
        raise error

    monkeypatch.setattr(timing_support, name, broken)
    message = _failure(clock, QUADRATIC)
    assert message.splitlines()[0] == VERDICT
    assert message.count(f"not available ({type(error).__name__})") >= 1
    assert "Python: 3." in message, "the other values are still there"


@pytest.mark.smoke
def test_this_system_gives_its_processor_and_build() -> None:
    """Run on Linux, macOS and Windows: what each system can give is there, and only steal time may be missing."""
    values = dict(
        line.strip().split(": ", 1) for line in timing_support.evidence(timing_support.Rounds(1, [])).splitlines()
    )
    assert values["CPU model"] and "not available" not in values["CPU model"]
    assert re.fullmatch(r"\d+, \d+ usable by this process", values["CPU count"])
    assert values["Python"] == " ".join(sys.version.split())
    if sys.platform == "linux":
        assert re.fullmatch(r"\d+ of \d+ ticks since boot \(\d+\.\d\d%\)", values["steal time"])
    else:
        assert values["steal time"] == "not available (FileNotFoundError)"


@pytest.mark.parametrize(
    ("stat", "expected"),
    [
        ("cpu  10 0 10 72 0 1 2 5 9 0\ncpu0 1 1 1 1 1 1 1 1 1 1\n", "5 of 100 ticks since boot (5.00%)"),
        ("cpu  10 0 10 70 0 0 5\n", "not available (IndexError)"),  # a kernel that does not count it
        ("cpu  0 0 0 0 0 0 0 0 0 0\n", "not available (ZeroDivisionError)"),
        ("", "not available (IndexError)"),
        ("cpu  a b c d e f g h\n", "not available (ValueError)"),
    ],
)
def test_steal_time_is_read_from_the_line_of_all_processors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stat: str, expected: str
) -> None:
    (tmp_path / "stat").write_text(stat, encoding="ascii")
    monkeypatch.setattr(timing_support, "PROC", tmp_path)
    assert f"steal time: {expected}" in timing_support.evidence(timing_support.Rounds())


@pytest.mark.parametrize(
    ("cpuinfo", "expected"),
    [
        ("processor\t: 0\nmodel name\t: AMD EPYC 7763\n\nprocessor\t: 1\nmodel name\t: other\n", "AMD EPYC 7763\n"),
        ("processor\t: 0\nCPU part\t: 0xd0c\n", "aarch64\n"),  # an Arm kernel names no model
    ],
)
def test_the_processor_of_a_linux_runner_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cpuinfo: str, expected: str
) -> None:
    (tmp_path / "cpuinfo").write_text(cpuinfo, encoding="utf-8")
    monkeypatch.setattr(timing_support, "PROC", tmp_path)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("PROCESSOR_IDENTIFIER", raising=False)
    monkeypatch.setattr(timing_support.platform, "machine", lambda: "aarch64")
    assert f"CPU model: {expected}" in timing_support.evidence(timing_support.Rounds())
