"""Rerun the negative controls of the linear-time tests: each guarded test must fail when its callable turns quadratic.

``tests/timing_controls.py`` wraps one callable with a quadratic cost; this script runs each test of :data:`ROWS`
once without a control (it must pass) and once with its control (it must fail), each in a pytest of its own, and
prints a Markdown table (#338, #361):

    uv run python scripts/run_timing_controls.py                 # every row, about three minutes
    uv run python scripts/run_timing_controls.py --control _scan # the rows of one control
    uv run python scripts/run_timing_controls.py --base 1000000  # a smaller quadratic term

It exits 1 when a test passes under its control (the control is not seen), fails without it, or when a run is
broken: with the control, only exit 1 with this test among the failures, on the ratio of ``assert_linear``, counts
as seen; a collection error, an internal error or another assertion is reported, not taken for a detection.  It is
not part of the gate: the timing tests take seconds each, and a control measures what a test can see, not whether
the code is right.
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
RATIO = re.compile(r"(\d+(?:\.\d+)?)x, not about")


@dataclass(frozen=True)
class Outcome:
    """What one pytest run said: its exit status, the ratio a failed timing assertion reported, and the output."""

    code: int
    ratio: str
    output: str
    test: str

    @property
    def passed(self) -> bool:
        return self.code == 0

    @property
    def detected(self) -> bool:
        """Exit 1 with the guarded test among the failures, on the ratio assertion of ``assert_linear``."""
        failed = f"FAILED {self.test}" in self.output
        return self.code == 1 and failed and bool(self.ratio)

    @property
    def broken(self) -> bool:
        """The run did not say anything about the control: not 0 or 1, or 1 without the ratio failure of this test."""
        return not (self.passed or self.detected)

    def describe(self) -> str:
        if self.passed:
            return "passes"
        if self.detected:
            return f"fails, {self.ratio}"
        reason = {2: "interrupted", 3: "internal error", 4: "usage error", 5: "no test collected"}.get(self.code)
        return f"BROKEN: {reason or 'a failure other than the ratio of this test'} (exit {self.code})"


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
    output = done.stdout + done.stderr
    found = RATIO.findall(done.stdout)
    return Outcome(done.returncode, f"{found[-1]}x" if found else "", output, test)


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
