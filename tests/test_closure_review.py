"""``docs/validation/closure-review.md`` says what each recorded closure finding is and stays true to the counts (#328).

The page classifies every (rule, run) pair with findings on the closure runs of the pinned corpus.  The tests keep it
complete (no rule that reports is missing), exact (its counts are the recorded ones) and honest (an "unclear"
row names a decision, and each decision is named by a row).
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
PAGE = (ROOT / "docs" / "validation" / "closure-review.md").read_text(encoding="utf-8")
COUNTS = json.loads((ROOT / "docs" / "validation" / "rule-counts.json").read_text(encoding="utf-8"))["runs"]
RUNS = ("cco-umbrella/umbrella", "cco-umbrella/modules", "emmo/closure", "automatce-edit/closure")
EMMO_FINDINGS = 379  # 7 before the ownership fix (#328); 593 before #339 and #341 moved OWL005, OWL006, LEX015
CLASSES = (
    "true positive",
    "true positive, by decision",
    "true positive, informative",
    "unclear (D1)",
    "unclear (D3)",
)
HEADING = re.compile(r"^## `(?P<run>[^`]+)`: (?P<total>\d+) findings", re.MULTILINE)
ROW = re.compile(r"^\| `(?P<rule>[A-Z]+\d+)` \| (?P<count>\d+) \| (?P<kind>[^|]+?) \| ", re.MULTILINE)


def _sections() -> dict[str, tuple[int, dict[str, tuple[int, str]]]]:
    """For each run heading of the page: its stated total and ``rule -> (findings, class)`` of its table."""
    found: dict[str, tuple[int, dict[str, tuple[int, str]]]] = {}
    headings = list(HEADING.finditer(PAGE))
    for index, heading in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(PAGE)
        body = PAGE[heading.end() : end].split("\n## ", 1)[0]
        rows = {m["rule"]: (int(m["count"]), m["kind"]) for m in ROW.finditer(body)}
        found[heading["run"]] = (int(heading["total"]), rows)
    return found


def _recorded(run: str) -> Counter[str]:
    total: Counter[str] = Counter()
    for file in COUNTS[run]["files"].values():
        total.update(file["counts"])
    return total


def test_the_page_has_a_section_for_each_recorded_closure_run() -> None:
    assert sorted(_sections()) == sorted(RUNS)


@pytest.mark.parametrize("run", RUNS)
def test_the_rules_and_counts_of_a_section_are_the_recorded_ones(run: str) -> None:
    total, rows = _sections()[run]
    recorded = _recorded(run)

    assert {rule: count for rule, (count, _kind) in rows.items()} == dict(recorded), (
        "a rule is missing or its count moved"
    )
    assert total == sum(recorded.values())


@pytest.mark.parametrize("run", RUNS)
def test_every_finding_class_is_classified_with_a_known_class(run: str) -> None:
    _total, rows = _sections()[run]

    assert {kind for _count, kind in rows.values()} <= set(CLASSES)


def test_the_table_of_the_page_gives_the_findings_of_each_run() -> None:
    summary = {
        m["run"]: int(m["findings"])
        for m in re.finditer(r"^\| `(?P<run>[^`]+)` \| .* \| (?P<findings>\d+) \|$", PAGE, re.MULTILINE)
    }

    assert summary == {run: sum(_recorded(run).values()) for run in RUNS}
    assert f"report {sum(summary.values()):,} findings" in PAGE


def test_every_unclear_row_names_a_decision_and_every_decision_is_named_by_a_row() -> None:
    named = {
        kind[-3:-1]
        for _total, rows in _sections().values()
        for _count, kind in rows.values()
        if kind.startswith("unclear")
    }
    decisions = set(re.findall(r"^\* \*\*(D\d)\.", PAGE, re.MULTILINE))

    assert decisions == {"D1", "D2", "D3"}
    assert named == set()  # D1, D2 and D3 are decided (#339, #340, #341): no row is unclear, the decisions stay


def test_the_defect_the_review_found_is_described_with_its_test_and_its_effect() -> None:
    assert "tests/test_closure_ownership.py" in PAGE
    assert "7 findings become 594" in PAGE  # the defect's own effect; #340 then removed IRI004's finding
    assert sum(_recorded("emmo/closure").values()) == EMMO_FINDINGS
