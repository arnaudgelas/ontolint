"""Rerun the negative controls of the linear-time tests: each guarded test must fail when its callable turns quadratic.

``tests/timing_controls.py`` wraps one callable with a quadratic cost; this script runs each test of :data:`ROWS`
once without a control (it must pass) and once with its control (it must fail), each in a pytest of its own, and
prints a Markdown table (#338, #361):

    uv run python scripts/run_timing_controls.py                 # every row, about three minutes
    uv run python scripts/run_timing_controls.py --control _scan # the rows of one control
    uv run python scripts/run_timing_controls.py --base 1000000  # a smaller quadratic term

It exits 1 when a test passes under its control (the control is not seen), fails without it, or when a run is
broken.  Without the control, only exit 0 with this one test run and passed is a pass, not a skip or a deselection;
with it, only exit 1 with this one test failed on the ratio of ``assert_linear``, labelled with this control's
callable when the test labels it, counts as seen.  A collection error, an internal error, another assertion or the
ratio of another callable is reported, not taken for a detection.  It is not part of the gate: the timing tests take
seconds each, and a control measures what a test can see, not whether the code is right.
Run it after changing ``tests/timing_support.py``, a guarded test, or a size in one.

What was decided on #361 (2026-12-07):

- Every guarded callable has a control and at least one row; a parametrized test is run with one parameter, since
  its parameters time the same callable on other inputs.  The rows are what #338 asked of each converted test.
- The held-line stream also has an operation count (``test_the_stream_scans_each_held_line_a_bounded_number_of_times``):
  its control fails the ratio at 11x to 12x (2026-12-08; 6x, at the limit, before the control kept its count on the
  stream), and a rescan of what the stream holds is counted exactly, whatever the clock says.
- The dot inputs ``trailing``, ``empty-name`` and ``run-then-names`` passed a control that added 0.2 of the linear work
  (PR #358).  They stay ratio tests: the backtracking they guard costs minutes against milliseconds at their size, and
  a term under 0.8 of the linear work is the documented limit of a ratio (``tests/timing_support.py``).
- Every guarded callable also has an operation count (``tests/test_linear_counts.py``, #463), which the gate tries with
  the same controls: here it is the clock check that is tried.

On 2026-12-07 every row passed without its control and failed with it, at 9.4x to 17.7x (the held-line control, on
2026-12-08, at 11x to 12x).
"""

# ruff: noqa: S603, S607 -- runs the project's own pytest.

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROWS: tuple[tuple[str, str], ...] = (
    ("redact_userinfo", "tests/test_redaction.py::test_the_scan_is_linear[redact_userinfo-scheme-run]"),
    ("redact_rendered", "tests/test_redaction.py::test_the_scan_is_linear[redact_rendered-scheme-run]"),
    ("has_userinfo", "tests/test_redaction.py::test_the_scan_is_linear[has_userinfo-scheme-run]"),
    ("userinfo_password", "tests/test_redaction.py::test_the_scan_is_linear[userinfo_password-scheme-run]"),
    (
        "userinfo_without_password",
        "tests/test_redaction.py::test_the_scan_is_linear[userinfo_without_password-scheme-run]",
    ),
    ("stream_scan", "tests/test_redaction.py::test_the_stream_scan_is_linear[scheme-run]"),
    ("stream_held", "tests/test_redaction.py::test_the_stream_holds_lines_behind_an_open_authority_in_linear_time"),
    ("sniff", "tests/test_syntax.py::test_sniff_is_linear_on_a_run_of_hashes_after_a_brace"),
    ("build_source_index", "tests/test_region_ends.py::test_finding_the_ends_of_a_long_xml_line_is_linear"),
    (
        "build_source_index",
        "tests/test_source_locations.py::test_the_scan_is_linear_on_a_long_word_outside_strings[ttl]",
    ),
    (
        "build_source_index",
        "tests/test_source_locations.py::test_the_scan_is_linear_on_a_long_word_outside_strings[trig]",
    ),
    ("_scan", "tests/test_region_ends.py::test_finding_the_ends_in_a_long_turtle_file_is_linear"),
    ("_scan", "tests/test_source_locations.py::test_the_scan_is_linear_on_long_runs_of_dots[inner]"),
    ("_json_id_values", "tests/test_region_ends.py::test_finding_the_ends_in_a_long_jsonld_file_is_linear"),
    ("_metashacl_lines", "tests/test_shapes_not_well_formed.py::test_the_cost_is_linear_in_the_number_of_results"),
)
"""Each control and a test that guards its callable; one row per test, one parameter of a parametrized test.  A test
guards one callable: a test shared by two controls could fail on one and be counted as having seen the other."""
RATIO = re.compile(r"^E\s+AssertionError: (?:(\w+): )?\d+ times the input took .*: (\d+(?:\.\d+)?)x, not about", re.M)
"""The failure of ``assert_linear``: the label it was given, if any, and the ratio."""
SUMMARY = re.compile(r"(\d+) (passed|failed|skipped|xfailed|xpassed|deselected|errors?)\b")
"""The counts on the last line of a pytest run; warnings are left out."""


@dataclass(frozen=True)
class Outcome:
    """What one pytest run of ``test`` said, under ``control`` if given: its exit status, the counts of its summary
    line, the label and ratio of a failed ``assert_linear``, and the output."""

    code: int
    counts: dict[str, int]
    label: str
    ratio: str
    output: str
    test: str
    control: str | None = None

    @property
    def passed(self) -> bool:
        """Exit 0 with the one test run and passed: a skipped, xfailed or deselected test shows nothing."""
        return self.code == 0 and self.counts == {"passed": 1}

    @property
    def detected(self) -> bool:
        """Exit 1 with the guarded test the one failure, on the ratio of ``assert_linear``; when the assertion names
        what it timed, it names this control's callable."""
        failed = re.search(rf"^FAILED {re.escape(self.test)}(?: - |$)", self.output, re.MULTILINE)
        own = not self.label or self.label == self.control
        return self.code == 1 and self.counts == {"failed": 1} and bool(failed) and bool(self.ratio) and own

    @property
    def broken(self) -> bool:
        """The run did not say anything about the control: not one test passed, nor its own ratio failure."""
        return not (self.passed or self.detected)

    def describe(self) -> str:
        if self.passed:
            return "passes"
        if self.detected:
            return f"fails, {self.ratio}"
        if self.code == 0:
            counts = ", ".join(f"{n} {what}" for what, n in self.counts.items()) or "nothing"
            return f"BROKEN: exit 0 without one test run and passed ({counts})"
        if self.code == 1 and self.ratio and self.label and self.label != self.control:
            return f"BROKEN: the ratio of {self.label}, not of {self.control} (exit 1)"
        reason = {2: "interrupted", 3: "internal error", 4: "usage error", 5: "no test collected"}.get(self.code)
        return f"BROKEN: {reason or 'a failure other than the ratio of this test'} (exit {self.code})"


def _counts(output: str) -> dict[str, int]:
    """The counts of the last line that has any, ``error`` spelled ``errors``."""
    for line in reversed(output.splitlines()):
        if found := SUMMARY.findall(line):
            return {("errors" if what == "error" else what): int(n) for n, what in found}
    return {}


def run(test: str, control: str | None, base: int | None) -> Outcome:
    """Run ``test`` alone, under ``control`` if given."""
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, ["tests", os.environ.get("PYTHONPATH", "")]))}
    env.pop("CONTROL", None)
    if control:
        env["CONTROL"] = control
    if base is not None:
        env["BASE"] = str(base)
    argv = ["uv", "run", "pytest", "-q", "-p", "timing_controls", "-p", "no:randomly", "--no-cov", "-x", test]
    done = subprocess.run(argv, cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    found = RATIO.findall(done.stdout)
    label, ratio = found[-1] if found else ("", "")
    output = done.stdout + done.stderr
    return Outcome(done.returncode, _counts(done.stdout), label, f"{ratio}x" if ratio else "", output, test, control)


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point; returns 1 when a control is not seen, a test fails without one, or a run is broken."""
    parser = argparse.ArgumentParser(description="Rerun the negative controls of the linear-time tests (#361).")
    parser.add_argument("--control", help="only the rows of this control")
    parser.add_argument("--base", type=int, help="the control's iterations at the small size (default 4,000,000)")
    args = parser.parse_args(argv)
    rows = [row for row in ROWS if args.control in (None, row[0])]
    if not rows:
        parser.error(f"no row has the control {args.control!r}")
    lines = ["| Control | Test | Without | With the control |", "| --- | --- | --- | --- |"]
    bad: list[Outcome] = []
    without: dict[str, Outcome] = {}  # a test shared by several controls runs once without one
    for control, test in rows:
        if test not in without:
            without[test] = run(test, None, None)
        clean = without[test]
        controlled = run(test, control, args.base)
        # Without the control the test must pass; with it, it must fail on its ratio.  Anything else is bad.
        bad += [o for o in (clean, controlled) if (o is clean and not o.passed) or (o is controlled and not o.detected)]
        without_cell = "passes" if clean.passed else clean.describe().replace("fails, ", "FAILS ")
        with_cell = "passes: not seen" if controlled.passed else controlled.describe()
        lines.append(f"| `{control}` | `{test.split('::', 1)[1]}` | {without_cell} | {with_cell} |")
    print("\n".join(lines))
    for outcome in bad:
        if outcome.broken:
            print(
                f"\n--- exit {outcome.code}, {outcome.test}: last output ---\n{outcome.output[-1500:]}", file=sys.stderr
            )
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
