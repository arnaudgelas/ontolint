"""The counters behind ``tests/test_linear_counts.py`` count what they say they do (#463)."""

from __future__ import annotations

import random
import re
import threading
from collections.abc import Callable
from types import ModuleType
from typing import Any

import pytest
from operation_counts import CountedBytes, CountedStr, Work, assert_count_linear, counted, instructions, reading
from regex_steps import CountedPattern, Steps
from timing_support import SIZE_FACTOR

from ontolint import redaction, source_locations, syntax
from ontolint.adapters import shacl


def _steps(pattern: str, text: str) -> int:
    steps = Steps()
    CountedPattern(re.compile(pattern), steps).match(text)
    return steps.taken


# --- regular expression steps ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("pattern", "text", "steps"),
    [
        ("ab", "ab", 3),  # two characters and the end of the pattern
        ("ab", "ax", 2),
        ("a*", "aaa", 3 * 3 + 3),  # a choice, a character and a jump for each, then a choice, a failure and the end
        ("ab|cd", "cd", 5),  # a choice, a failure, two characters and the end
        ("(?=a)a", "a", 1 + 2 + 2),  # the look-ahead and the two steps of its own, then the character and the end
    ],
)
def test_the_steps_of_a_match_are_its_tests_and_choices(pattern: str, text: str, steps: int) -> None:
    assert _steps(pattern, text) == steps


def test_the_steps_show_linear_quadratic_and_exponential_backtracking() -> None:
    def growth(pattern: str, size: int) -> float:
        return _steps(pattern, "a" * size * 2) / _steps(pattern, "a" * size)

    assert growth("a*+b", 200) == pytest.approx(2, rel=0.05)
    assert growth("a*b", 200) == pytest.approx(2, rel=0.05)
    assert growth("a*a*b", 200) == pytest.approx(4, rel=0.05)
    assert growth("(?:a+)+b", 8) > 2**7
    with pytest.raises(AssertionError, match="over the budget"):
        _steps("(?:a+)+b", "a" * 100)


def _patterns(module: ModuleType) -> list[re.Pattern[Any]]:
    return [value for value in vars(module).values() if isinstance(value, re.Pattern)]


def test_both_matchers_find_the_same_matches_of_the_guarded_patterns() -> None:
    """On texts made of pieces that the patterns look for; :class:`CountedPattern` raises when the two differ."""
    pieces = [
        *"aZ09_-+.:/\\@#?%<>\"'{}[]() \t\r\n=&;,é",
        *(
            "http:",
            "//",
            "https://u:p@h/",
            "ex:a..b",
            "_:b1",
            "@prefix ",
            "&#64;",
            "\\u0040",
            "line 12",
            "<?xml ",
            "Ontology(",
        ),
    ]
    dice, matches = random.Random(463), 0  # noqa: S311 -- the same texts on every run
    texts = ["".join(dice.choices(pieces, k=dice.randint(0, 25))) for _ in range(300)]
    for pattern in [p for module in (redaction, source_locations, syntax, shacl) for p in _patterns(module)]:
        matcher = CountedPattern(pattern, Steps())
        for text in texts:
            subject = text if isinstance(pattern.pattern, str) else text.encode()
            start = dice.randint(0, len(subject))
            matches += sum(m is not None for m in (matcher.match(subject), matcher.search(subject, start)))
    assert matches > len(texts), "the texts are ones that the patterns match"


@pytest.mark.parametrize("pattern", [r"(a)\1", "(?:a*)*", "(a)?(?(1)b|c)"])
def test_a_pattern_the_counter_cannot_follow_is_refused(pattern: str) -> None:
    with pytest.raises(NotImplementedError):
        CountedPattern(re.compile(pattern), Steps())


def test_a_match_that_differs_from_that_of_re_is_an_error() -> None:
    matcher = CountedPattern(re.compile("ab"), Steps())
    matcher.pattern = re.compile("a")
    with pytest.raises(AssertionError, match="the step counter matched"):
        matcher.match("ab")


# --- characters -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("use", "characters"),
    [
        (lambda t: t[3], 1),
        (lambda t: t[3:7], 4),
        (lambda t: t.find("7"), 8),
        (lambda t: t.find("7", 5), 3),  # from 5 to 7
        (lambda t: t.find("x", 5), 5),
        (lambda t: t.find("x", 5, 7), 2),
        (lambda t: t.rfind("7", 0, 9), 2),
        (lambda t: t.startswith("56", 5), 2),
        (lambda t: t.count("1"), 10),
        (lambda t: "9" in t, 10),
        (lambda t: t[2:6].count("x"), 4 + 4),  # a piece of it is counted too
        (lambda t: t.encode()[:5], 10 + 5),
        (len, 0),
    ],
)
def test_a_text_is_charged_what_each_method_reads(use: Callable[[Any], object], characters: int) -> None:
    work = Work()
    use(counted("0123456789", work))
    assert work.characters == characters


def test_a_counted_text_behaves_as_the_text_it_holds() -> None:
    text = counted(" a,b\n", Work())
    assert text.strip().split(",") == ["a", "b"]
    assert isinstance(text.split(",")[0], CountedStr) and isinstance(text.encode(), CountedBytes)
    assert {"x": 1}[counted("x", Work())] == 1
    assert counted((1, ["x"]), Work()) == (1, ["x"])


def test_reading_counts_the_patterns_and_puts_them_back() -> None:
    before, defaults = dict(vars(source_locations)), source_locations._scan.__defaults__  # noqa: SLF001
    with reading(source_locations) as work:
        source_locations._Lines("a\nb\n")  # noqa: SLF001 -- it calls re.finditer
    assert work.taken == 4 + 2 * 1 + 1  # a test at each character, the end of two matches, a test at the end
    assert dict(vars(source_locations)) == before
    assert source_locations._scan.__defaults__ == defaults  # noqa: SLF001


# --- instructions ---------------------------------------------------------------------------------


def _loop(n: int) -> int:
    total = 0
    for i in range(n):
        total += i
    return total


def test_the_instructions_are_the_same_on_every_run_and_grow_with_the_loop() -> None:
    counts = [instructions(lambda: _loop(1_000)) for _ in range(5)]
    assert len(set(counts)) == 1
    one = instructions(lambda: _loop(1))
    assert counts[0] - one == 999 * (instructions(lambda: _loop(2)) - one)


def test_the_instructions_of_another_thread_are_not_counted() -> None:
    alone = instructions(lambda: _loop(50_000))  # long enough for the two threads to take turns
    stop = threading.Event()

    def spin() -> None:
        while not stop.is_set():
            _loop(100)

    other = threading.Thread(target=spin)
    other.start()
    try:
        assert instructions(lambda: _loop(50_000)) == alone
    finally:
        stop.set()
        other.join()


def test_counting_ends_when_the_scan_fails() -> None:
    calls = [0]

    def fails_when_counted() -> None:
        calls[0] += 1
        if calls[0] > 1:
            raise OSError("no")

    for _ in range(3):  # a tool id that was not given back would run out
        calls[0] = 0
        with pytest.raises(OSError, match="no"):
            instructions(fails_when_counted)
    assert instructions(lambda: None) > 0


# --- the limit ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("small", "large", "passes"),
    [
        (1_000, 1_000 * SIZE_FACTOR, True),
        (1_000, 1_000 * SIZE_FACTOR + 40, True),  # the seams of the input
        (1_000, 1_000 * SIZE_FACTOR + 41, False),
        (1_000, 16_000, False),
        (0, 0, True),
        (0, 1, False),
    ],
)
def test_the_limit_is_the_size_factor(small: int, large: int, passes: bool) -> None:
    if passes:
        assert_count_linear({"steps": small}, {"steps": large}, "scan")
    else:
        with pytest.raises(AssertionError, match=f"^scan: 4 times the input took {large} steps against {small}"):
            assert_count_linear({"steps": small}, {"steps": large}, "scan")
