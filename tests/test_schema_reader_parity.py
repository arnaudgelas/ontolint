"""Where a published schema and ontolint's own reader of the same document disagree (issue #265).

``quality-snapshot.v1`` is closed "exactly where the reader is", but a schema cannot express a count equal to its
term set, unique ids, ascending buckets or an integer that is not a float. This test mutates a real snapshot, asks the
schema and ``quality.loads`` about each mutation, and pins the three lists: refused by both, accepted by the schema
and refused by the reader (the gap: ``--compare-quality`` is the full validator), and accepted by both. A schema that
starts to accept what the reader refuses, or the reverse, changes a list here and has to be decided, not drift.

The baseline schema describes only what ontolint writes (``docs/report-compatibility.md``): its reader accepts a
file the schema refuses, and that is pinned too.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from importlib import resources
from pathlib import Path
from typing import Any

import pytest
from jsonschema.validators import validator_for

from ontolint import baseline, quality

SAMPLES = Path(__file__).parent / "fixtures" / "reports" / "0.16.0"


def _schema(name: str) -> dict[str, Any]:
    return json.loads((resources.files("ontolint") / "schemas" / name).read_text(encoding="utf-8"))


def _accepts(schema: dict[str, Any], document: Any) -> bool:
    return validator_for(schema)(schema).is_valid(document)


def _mutations(document: dict[str, Any]) -> dict[str, Callable[[dict[str, Any]], None]]:
    def at(d: dict[str, Any], measurement: str) -> dict[str, Any]:
        return next(m for m in d["measurements"] if m["id"] == measurement)  # type: ignore[no-any-return]

    def twice_denominator(d: dict[str, Any]) -> None:
        label = at(d, "class_label_coverage")
        label["denominator_terms"].append(label["denominator_terms"][-1])
        label["denominator"] += 1

    def outside(d: dict[str, Any]) -> None:
        label = at(d, "class_label_coverage")
        label["numerator_terms"].append("https://example.test/zzz")  # sorted, counted, and not in the denominator
        label["numerator"] += 1

    return {
        "no change": lambda d: None,
        # refused by the schema, and by the reader
        "an unknown top-level key": lambda d: d.update(generated="today"),
        "a version the reader does not read": lambda d: d.update(version=2),
        "a term that is not text": lambda d: at(d, "class_label_coverage")["numerator_terms"].append(3),
        "a negative count": lambda d: at(d, "class_label_coverage").update(numerator=-1),
        # accepted by the schema, refused by the reader: what only quality.loads checks
        "a numerator that disagrees with its terms": lambda d: at(d, "class_label_coverage").update(
            numerator=at(d, "class_label_coverage")["numerator"] + 1
        ),
        "a numerator term outside the denominator": outside,
        "denominator terms out of order": lambda d: at(d, "class_label_coverage")["denominator_terms"].reverse(),
        "a denominator term twice": twice_denominator,
        "a measurement id twice": lambda d: d["measurements"].append(copy.deepcopy(at(d, "class_fanout"))),
        "buckets in descending order": lambda d: at(d, "class_depth")["buckets"].reverse(),
        "a bucket value twice": lambda d: at(d, "class_depth")["buckets"].append(
            copy.deepcopy(at(d, "class_depth")["buckets"][-1])
        ),
        "a namespace split that does not sum to the numerator": lambda d: at(d, "foreign_references").update(
            numerator=1
        ),
        "a count written as a float": lambda d: at(d, "class_label_coverage").update(
            numerator=float(at(d, "class_label_coverage")["numerator"])
        ),
        "a version written as a float": lambda d: d.update(version=1.0),
        # accepted by both: the reader does not check a ratio without term sets against itself
        "a numerator above its denominator without term sets": lambda d: at(d, "class_fanout").update(
            numerator=at(d, "class_fanout")["denominator"] + 1
        ),
    }


def _verdicts() -> dict[str, tuple[bool, bool]]:
    """Per mutation, whether (the schema accepts it, the reader reads it)."""
    schema = _schema("quality-snapshot.v1.schema.json")
    original = json.loads((SAMPLES / "quality-snapshot.json").read_text(encoding="utf-8"))
    found: dict[str, tuple[bool, bool]] = {}
    for name, change in _mutations(original).items():
        document = copy.deepcopy(original)
        change(document)
        try:
            quality.loads(json.dumps(document))
            reads = True
        except quality.SnapshotError:
            reads = False
        found[name] = (_accepts(schema, document), reads)
    return found


def test_the_snapshot_schema_and_reader_disagree_on_exactly_these_mutations() -> None:
    verdicts = _verdicts()
    assert [n for n, (schema, reader) in verdicts.items() if not schema and not reader] == [
        "an unknown top-level key",
        "a version the reader does not read",
        "a term that is not text",
        "a negative count",
    ]
    assert [n for n, (schema, reader) in verdicts.items() if schema and not reader] == [
        "a numerator that disagrees with its terms",
        "a numerator term outside the denominator",
        "denominator terms out of order",
        "a denominator term twice",
        "a measurement id twice",
        "buckets in descending order",
        "a bucket value twice",
        "a namespace split that does not sum to the numerator",
        "a count written as a float",
        "a version written as a float",
    ]
    assert [n for n, (schema, reader) in verdicts.items() if schema and reader] == [
        "no change",
        "a numerator above its denominator without term sets",
    ]


def test_the_schema_never_refuses_what_the_reader_reads() -> None:
    """The schema is at most as strict as the reader: a snapshot the reader reads is never a false negative."""
    assert [n for n, (schema, reader) in _verdicts().items() if reader and not schema] == []


def test_a_baseline_the_reader_accepts_is_refused_by_the_schema_of_what_is_written() -> None:
    """``baseline.v2`` is a writer-only schema (``docs/report-compatibility.md``): the reader reads version 1, a file
    without a version and a version it does not know yet, and the schema validates none of them."""
    schema = _schema("baseline.v2.schema.json")
    current = json.loads((SAMPLES / "baseline.json").read_text(encoding="utf-8"))
    assert _accepts(schema, current)
    older = {"fingerprints": current["fingerprints"]}
    for name, document in {
        "version 1": {"version": 1, **older},
        "no version": older,
        "a later version": {**current, "version": baseline.BASELINE_VERSION + 1},
    }.items():
        assert baseline.loads(json.dumps(document)).fingerprints == frozenset(current["fingerprints"]), name
        assert not _accepts(schema, document), name


@pytest.mark.parametrize("version", [0, -1, True, "2", 1.5, None])
def test_the_baseline_reader_still_refuses_a_version_that_is_not_a_positive_integer(version: object) -> None:
    with pytest.raises(baseline.BaselineError):
        baseline.loads(json.dumps({"version": version, "fingerprints": []}))
