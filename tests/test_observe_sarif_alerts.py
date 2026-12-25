"""The bookkeeping of the SARIF fingerprint observation, and the inputs it uploads (issues #149, #297).

``scripts/observe_sarif_alerts.py`` reads what code scanning did.  The workflow cannot run in a test, so what is tested
is the shape of the API's answers (as run 46123087281 recorded them) and what the script makes of them.
"""

# ruff: noqa: PLR2004

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from rdflib import Graph

from ontolint.cli import main as ontolint_main

ROOT = Path(__file__).parent.parent
INPUTS = ROOT / "tests" / "fixtures" / "sarif_observation"
REPO = "octo/ontolint"
REF = "refs/heads/observe"


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("observe_sarif_alerts", ROOT / "scripts" / "observe_sarif_alerts.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["observe_sarif_alerts"] = module
    spec.loader.exec_module(module)
    return module


script = _script()


def _alert(number: int, rule: str = "LEX001", *categories: str, message: str = "m") -> dict[str, Any]:
    return {
        "number": number,
        "rule": rule,
        "instances": [{"category": c, "path": "obs/x.ttl", "start_line": 6, "message": message} for c in categories],
    }


def _snap(open_alerts: Sequence[dict[str, Any]] = (), fixed: Sequence[dict[str, Any]] = ()) -> dict[str, Any]:
    return {"open": list(open_alerts), "fixed": list(fixed)}


def _bound(snap: dict[str, Any], name: str, results: int, outcome: str = "success", **extra: str) -> dict[str, Any]:
    """``snap`` as a stage's snapshot holds it: bound to the upload that preceded it and to that upload's analysis,
    whose ``warning`` or ``error`` ``extra`` sets.  The analysis names the alerts that ``snap`` has open in the category
    (one result per instance there), as its SARIF would."""
    cat = f"ontolint-observe-{name}"
    alerts = [
        {"number": a["number"], "rule": a["rule"], "message": i["message"], "start_line": i["start_line"]}
        for a in snap["open"]
        for i in a["instances"]
        if i["category"] == cat and i.get("state", "open") in {"open", ""}
    ]
    analysis = {
        "id": 1,
        "category": cat,
        "commit_sha": "c0",
        "created_at": "2026-12-01T10:00:00Z",
        "sarif_id": "s1",
        "results_count": results,
        "warning": "",
        "error": "",
    } | extra
    upload = {
        "category": analysis["category"],
        "sarif_id": "s1",
        "outcome": outcome,
        "analyses": [analysis],
        "alerts": alerts,
    }
    return snap | {"upload": upload}


def _rows(table: str) -> dict[str, list[str]]:
    """The cells of each experiment's row, by experiment."""
    return {
        line.split("|")[1].strip(): [c.strip() for c in line.split("|")[2:-1]]
        for line in table.split("\n")
        if line.startswith("| `")
    }


class FakeGh:
    """The ``gh api`` answers for a set of alerts: pages as ``--paginate`` prints them (one array per page)."""

    def __init__(
        self,
        open_alerts: Sequence[dict[str, Any]],
        fixed: Sequence[dict[str, Any]] = (),
        analyses: Sequence[dict[str, Any]] = (),
        sarif: dict[int, list[dict[str, Any]]] | None = None,
    ) -> None:
        self.open_alerts = list(open_alerts)
        self.fixed = list(fixed)
        self.analyses = list(analyses)
        self.sarif = sarif or {}
        """The results of each analysis id, as its SARIF download serves them."""
        self.calls: list[list[str]] = []

    def __call__(self, argv: Sequence[str]) -> str:
        self.calls.append(list(argv))
        path = argv[-1]
        if "/analyses/" in path:
            assert "Accept: application/sarif+json" in argv
            return json.dumps({"runs": [{"results": self.sarif.get(int(path.rsplit("/", 1)[1]), [])}]})
        if "/instances" in path:
            number = int(path.split("/alerts/")[1].split("/")[0])
            alert = next(a for a in self.open_alerts if a["number"] == number)
            return json.dumps(
                [
                    {
                        "ref": REF,
                        "commit_sha": "c0",
                        "category": i["category"],
                        "location": {"path": i["path"], "start_line": i["start_line"], "end_line": i["start_line"]},
                        "message": {"text": i["message"]},
                    }
                    for i in alert["instances"]
                ]
            )
        if "/analyses?" in path:
            return json.dumps(self.analyses)
        if "state=fixed" in path:
            return json.dumps(
                [{"number": a["number"], "most_recent_instance": {"category": a["category"]}} for a in self.fixed]
            )
        pages = [self.open_alerts[i : i + 2] for i in range(0, len(self.open_alerts), 2)] or [[]]
        return "".join(json.dumps([self._listed(a) for a in page]) for page in pages)

    @staticmethod
    def _listed(alert: dict[str, Any]) -> dict[str, Any]:
        """An open alert as the alert list returns it: with its most recent instance, the first one here."""
        latest = alert["instances"][0] if alert["instances"] else None
        return {
            "number": alert["number"],
            "rule": {"id": alert["rule"]},
            **({"created_at": alert["created_at"]} if "created_at" in alert else {}),
            "most_recent_instance": {}
            if latest is None
            else {
                "ref": REF,
                "commit_sha": "c0",
                "category": latest["category"],
                "state": "open",
                "location": {"path": latest["path"], "start_line": latest["start_line"]},
                "message": {"text": latest["message"]},
            },
        }


# --- reading the API ---------------------------------------------------------------------------------------------


def test_the_pages_of_a_paginated_answer_are_concatenated_arrays() -> None:
    assert script.parse_pages('[{"a":1},{"a":2}][{"a":3}]\n[]') == [{"a": 1}, {"a": 2}, {"a": 3}]
    assert script.parse_pages("") == []
    assert script.parse_pages(' \n[{"a":1}]\n ') == [{"a": 1}]


def test_the_listing_asks_for_this_tool_this_ref_and_this_state() -> None:
    gh = FakeGh([])

    script.list_alerts(gh, REPO, REF, "open")

    (argv,) = gh.calls
    assert argv[:3] == ["gh", "api", "--paginate"]
    assert argv[3] == f"repos/{REPO}/code-scanning/alerts?tool_name=ontolint&ref={REF}&per_page=100&state=open"


def test_a_snapshot_holds_the_instances_of_every_open_alert_and_the_category_of_each_fixed_one() -> None:
    alerts = [_alert(n, "LEX001", "ontolint-observe-a") for n in range(1, 6)]
    gh = FakeGh(alerts, fixed=[{"number": 9, "category": "ontolint-observe-b"}])

    taken = script.snapshot(gh, REPO, REF, with_instances=True)

    assert [a["number"] for a in taken["open"]] == [1, 2, 3, 4, 5], "all pages are read"
    assert all(
        a["instances"]
        == [
            {
                "category": "ontolint-observe-a",
                "state": "",
                "commit_sha": "c0",
                "path": "obs/x.ttl",
                "start_line": 6,
                "message": "m",
            }
        ]
        for a in taken["open"]
    )
    assert taken["fixed"] == [{"number": 9, "category": "ontolint-observe-b"}]
    instance_calls = [c[-1] for c in gh.calls if "/instances" in c[-1]]
    assert instance_calls == [
        f"repos/{REPO}/code-scanning/alerts/{n}/instances?ref={REF}&per_page=100" for n in range(1, 6)
    ]


def test_the_default_runner_reports_a_failed_command(monkeypatch: pytest.MonkeyPatch) -> None:
    def failing(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 1, stdout="", stderr="HTTP 403")

    monkeypatch.setattr(script.subprocess, "run", failing)
    with pytest.raises(RuntimeError, match="HTTP 403"):
        script.run_gh(["gh", "api", "x"])

    def working(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 0, stdout="[]", stderr="")

    monkeypatch.setattr(script.subprocess, "run", working)
    assert script.run_gh(["gh", "api", "x"]) == "[]"


# --- a category's alerts are read from the instances (#297) ----------------------------------------------------------


def test_an_alert_with_an_instance_in_two_categories_is_counted_in_both() -> None:
    """Run 46123087281: 135 alerts had their latest instance in `plain` and an older one in `fp`; counting by the latest
    instance made `fp` look as if its upload had created alerts that were already there."""
    shared = _alert(5, "LEX001", "ontolint-observe-plain", "ontolint-observe-fp")
    snap = _snap([shared, _alert(6, "LEX001", "ontolint-observe-fp"), _alert(7, "LEX001", "other")])

    assert script.in_category(snap, "plain") == {5}
    assert script.in_category(snap, "fp") == {5, 6}
    assert script.in_category(snap, "pair") == set()


def test_the_alerts_of_the_experiment_are_those_with_an_instance_in_one_of_its_categories() -> None:
    snap = _snap([_alert(1, "R", "ontolint-observe-fp", "other"), _alert(2, "R", "codeql"), _alert(3, "R")])

    assert script.of_the_experiment(snap) == {1: ["ontolint-observe-fp"]}


# --- the clean start -------------------------------------------------------------------------------------------------


def test_a_ref_without_alerts_of_the_experiment_is_a_clean_start() -> None:
    assert script.check_clean(_snap()) == []
    assert (
        script.check_clean(_snap([_alert(1, "R", "codeql")], fixed=[{"number": 2, "category": "ontolint-observe-fp"}]))
        == []
    )


def test_an_open_alert_in_any_category_of_the_experiment_refuses_the_start_and_says_how_to_begin_again() -> None:
    reasons = script.check_clean(
        _snap([_alert(4, "R", "ontolint-observe-plain"), _alert(31, "R", "ontolint-observe-fp"), _alert(8, "R", "x")])
    )

    text = "\n".join(reasons)
    assert "2 alert(s)" in text and "4, 31" in text
    assert "ontolint-observe-fp" in text and "ontolint-observe-plain" in text
    assert "new throwaway branch" in text and "empty SARIF report" in text
    assert "4, 31." in text, "an alert of another category (8) is not blamed"


def test_an_open_alert_with_a_fixed_instance_in_the_experiment_refuses_the_start_though_the_table_skips_it() -> None:
    """#376 review: preflight and the table use different category rules, on purpose.  The table counts an alert in a
    category through an open instance there; preflight refuses one whose instance there is fixed, because a later upload
    to that category would bring it back under its number, and it is in no fixed list to read it as reopened."""
    alert = _alert(12, "R", "ontolint-observe-fp", "codeql")
    alert["instances"][0]["state"] = "fixed"
    snap = _snap([alert])

    assert script.in_category(snap, "fp") == set()
    assert script.of_the_experiment(snap) == {12: ["ontolint-observe-fp"]}
    assert "1 alert(s)" in script.check_clean(snap)[0]


def test_a_long_list_of_alerts_is_cut_short_in_the_message() -> None:
    reasons = script.check_clean(_snap([_alert(n, "R", "ontolint-observe-fp") for n in range(1, 139)]))

    assert "1, 2, 3, 4, 5, 6, 7, 8, 9, 10 and 128 more" in reasons[0]


# --- the table -------------------------------------------------------------------------------------------------------


def _write(directory: Path, name: str, value: Any) -> None:
    (directory / name).write_text(json.dumps(value), encoding="utf-8")


def _sarif(*regions: bool) -> dict[str, Any]:
    results = [
        {"ruleId": "R", "locations": [{"physicalLocation": {"region": {"startLine": 1}} if has else {}}]}
        for has in regions
    ]
    return {"runs": [{"results": results}]}


def test_the_table_counts_kept_new_and_no_longer_open_alerts_by_instance(tmp_path: Path) -> None:
    cat = "ontolint-observe-fp"
    _write(tmp_path, "before.json", _snap(fixed=[{"number": 1, "category": cat}]))
    _write(tmp_path, "fp-first.sarif", _sarif(True, True, False))
    _write(tmp_path, "fp-second.sarif", _sarif(True, True, False))
    _write(
        tmp_path, "fp-1.json", _bound(_snap([_alert(1, "R", cat), _alert(2, "R", cat), _alert(3, "R", cat)]), "fp", 3)
    )
    _write(
        tmp_path,
        "fp-2.json",
        _bound(_snap([_alert(1, "R", cat), _alert(2, "R", "x"), _alert(4, "R", cat), _alert(5, "R", cat)]), "fp", 3),
    )
    _write(tmp_path, "pair-first.sarif", _sarif(True, True))
    _write(tmp_path, "pair-1.json", _bound(_snap([_alert(9, "R", "ontolint-observe-pair")]), "pair", 2))

    table = script.summarize(tmp_path, ["fp", "pair"])

    assert "0 open" in table.split("\n")[2] and "1 fixed" in table.split("\n")[2]
    rows = _rows(table)
    # upload, results, kept by code scanning, without a region, alerts in the category, kept, other finding, new,
    # no longer open, open on the ref
    assert rows["`fp`"] == [
        "complete / complete", "3 / 3", "3 / 3", "1 / 1", "3 / 3", "1", "ambiguous", "2", "2", "3 / 4", "ambiguous"
    ]  # fmt: skip
    assert rows["`pair`"] == ["complete", "2", "2", "0", "1", "", "", "", "", "1", ""], "one upload: nothing expected"
    assert "docs/sarif-fingerprints-observation.md" in table


def test_a_kept_number_whose_instance_holds_another_finding_is_counted_and_named(tmp_path: Path) -> None:
    """#289, #368: a sibling that ranks first takes over the value of the finding that had it alone.  If code scanning
    keeps the alert by that value, the number is kept and the counts look like a pass; the finding behind it changed."""
    cat = "ontolint-observe-handoff-fp"
    _write(tmp_path, "before.json", _snap())
    _write(tmp_path, "handoff-fp-first.sarif", _reported(("SHACL001", "TODO m")))
    _write(tmp_path, "handoff-fp-second.sarif", _reported(("SHACL001", "TODO b"), ("SHACL001", "TODO m")))
    _write(
        tmp_path, "handoff-fp-1.json", _bound(_snap([_alert(1, "SHACL001", cat, message="TODO m")]), "handoff-fp", 1)
    )
    _write(
        tmp_path,
        "handoff-fp-2.json",
        _bound(
            _snap([_alert(1, "SHACL001", cat, message="TODO b"), _alert(2, "SHACL001", cat, message="TODO m")]),
            "handoff-fp",
            2,
        ),
    )

    assert script.reassigned(
        json.loads((tmp_path / "handoff-fp-1.json").read_text(encoding="utf-8")),
        json.loads((tmp_path / "handoff-fp-2.json").read_text(encoding="utf-8")),
        "handoff-fp",
    ) == [(1, "TODO m", "TODO b")]
    table = script.summarize(tmp_path, ["handoff-fp"])

    row = next(line for line in table.split("\n") if line.startswith("| `handoff-fp`"))
    # kept 1, other finding 1, new 1, no longer open 0
    assert [c.strip() for c in row.split("|")[7:11]] == ["1", "1", "1", "0"]
    assert "* `handoff-fp` #1: TODO m → TODO b" in table


def test_a_kept_number_that_holds_the_same_finding_on_another_line_is_not_another_finding() -> None:
    """The `move` experiments move every finding: the line changes, the finding behind the number does not."""
    one = _snap([_alert(3, "LEX001", "ontolint-observe-move-fp", message="ex:A")])
    two = _snap([_alert(3, "LEX001", "ontolint-observe-move-fp", message="ex:A")])
    two["open"][0]["instances"][0]["start_line"] = 10

    assert script.reassigned(one, two, "move-fp") == []
    assert script.reassigned(one, _snap([_alert(3, "LEX002", "ontolint-observe-move-fp", message="ex:A")]), "move-fp")


def _analysis(category: str, created_at: str, sarif_id: str, results: int, **extra: Any) -> dict[str, Any]:
    return {
        "id": sum(map(ord, sarif_id)),
        "category": category,
        "commit_sha": "c0",
        "created_at": created_at,
        "sarif_id": sarif_id,
        "results_count": results,
        "warning": "",
        "error": "",
    } | extra


def test_a_snapshot_keeps_the_latest_analysis_of_each_category_of_the_experiment() -> None:
    analyses = [
        _analysis("ontolint-observe-fp", "2026-12-01T10:00:00Z", "a", 138),
        _analysis("ontolint-observe-fp", "2026-12-01T11:00:00Z", "b", 100, warning="w"),
        _analysis("codeql", "2026-12-01T12:00:00Z", "c", 5),
    ]

    taken = script.snapshot(FakeGh([], analyses=analyses), REPO, REF, with_instances=False)

    assert taken["analyses"] == [analyses[1]]
    assert "upload" not in taken, "a snapshot that follows no upload names none"


@pytest.mark.parametrize(
    "other",
    [
        _analysis("ontolint-observe-fp", "2026-12-01T09:00:00Z", "earlier-run", 138),
        _analysis("ontolint-observe-fp", "2026-12-01T12:00:00Z", "cleanup", 0),
    ],
    ids=["an earlier run", "a newer cleanup upload"],
)
def test_an_upload_is_read_from_its_own_analysis_and_never_from_another_upload_of_its_category(
    other: dict[str, Any],
) -> None:
    """#376: the latest analysis of a category may be another upload's.  The analysis of an upload is the one that
    carries the ``sarif_id`` its upload step returned."""
    own = _analysis("ontolint-observe-fp", "2026-12-01T10:00:00Z", "own", 3)
    upload = {"category": "ontolint-observe-fp", "sarif_id": "own", "outcome": "success"}

    taken = script.snapshot(FakeGh([], analyses=[other, own]), REPO, REF, upload, with_instances=False)

    assert taken["upload"]["analyses"] == [own]
    assert script.accepted(taken) == own
    assert script.upload_state(taken, 3) == "complete"
    alone = script.snapshot(FakeGh([], analyses=[other]), REPO, REF, upload, with_instances=False)
    assert script.accepted(alone) is None, "another upload's analysis is never attributed to this one"
    assert script.upload_state(alone, 3) == "no analysis found"


@pytest.mark.parametrize(
    ("changes", "state"),
    [
        ({}, "complete"),
        ({"results_count": 2}, "truncated"),
        ({"warning": "1 result dropped"}, "truncated"),
        ({"results_count": None}, "truncated"),
        ({"error": "invalid SARIF"}, "rejected"),
        ({"outcome": "failure"}, "rejected"),
        ({"outcome": "skipped", "sarif_id": ""}, "not uploaded"),
        ({"outcome": "cancelled"}, "not uploaded"),
        ({"sarif_id": "", "outcome": ""}, "not uploaded"),
        ({"sarif_id": "another"}, "no analysis found"),
    ],
)
def test_each_upload_gets_one_state(changes: dict[str, Any], state: str) -> None:
    analysis = _analysis("ontolint-observe-fp", "2026-12-01T10:00:00Z", "own", 3)
    for key in ("results_count", "warning", "error"):
        if key in changes:
            analysis[key] = changes[key]
    upload = {
        "category": "ontolint-observe-fp",
        "sarif_id": changes.get("sarif_id", "own"),
        "outcome": changes.get("outcome", "success"),
    }

    taken = script.snapshot(FakeGh([], analyses=[analysis]), REPO, REF, upload, with_instances=False)

    assert script.upload_state(taken, 3) == state
    assert state in script.STATES


def test_a_snapshot_or_a_report_that_was_not_kept_is_missing_and_an_unbound_one_says_so() -> None:
    assert script.upload_state(None, 3) == "missing"
    assert script.upload_state(_snap(), None) == "missing"
    assert script.upload_state(_snap(), 3) == "unbound"


def test_the_table_shows_what_code_scanning_kept_of_each_upload_and_its_warnings(tmp_path: Path) -> None:
    """An upload code scanning rejected or truncated makes every other figure of its row unreadable: its state is
    shown, and its alerts are not counted."""
    cat = "ontolint-observe-fp"
    _write(tmp_path, "before.json", _snap())
    _write(tmp_path, "fp-first.sarif", _sarif(True, True, True))
    _write(tmp_path, "fp-second.sarif", _sarif(True, True, True))
    _write(tmp_path, "fp-1.json", _bound(_snap([_alert(1, "R", cat)]), "fp", 3))
    _write(tmp_path, "fp-2.json", _bound(_snap([_alert(1, "R", cat)]), "fp", 2, warning="1 result | dropped"))
    _write(tmp_path, "pair-first.sarif", _sarif(True))
    _write(tmp_path, "pair-1.json", _bound(_snap([_alert(2, "R", "ontolint-observe-pair")]), "pair", 1, error="bad"))

    table = script.summarize(tmp_path, ["fp", "pair"])

    rows = _rows(table)
    assert rows["`fp`"][:3] == ["complete / truncated", "3 / 3", "3 / 2"]
    assert rows["`fp`"][4:9] == ["1 / not read", "not read", "not read", "not read", "not read"]
    assert rows["`pair`"][:5] == ["rejected", "1", "1", "0", "not read"]
    assert "* `fp` (upload 2): 1 result \\| dropped" in table
    assert "* `pair` (upload 1): bad" in table


def test_an_experiment_whose_files_were_not_kept_gets_a_row_and_the_table_is_still_written(tmp_path: Path) -> None:
    """#376: an upload that fails stops the jobs after it.  The table must still be written, with a row that says
    which files are missing, and the experiments that ran must still be counted."""
    _write(tmp_path, "plain-first.sarif", _sarif(True))
    _write(tmp_path, "plain-1.json", _bound(_snap([_alert(1, "R", "ontolint-observe-plain")]), "plain", 1))
    _write(tmp_path, "sibling-fp-first.sarif", _sarif(True, True))
    _write(tmp_path, "sibling-fp-1.json", _bound(_snap(), "sibling-fp", 2, outcome="failure"))

    table = script.summarize(tmp_path, ["plain", "sibling-fp", "move-fp"])

    rows = _rows(table)
    assert "Alerts of the ref before the run: not recorded." in table
    assert rows["`plain`"][:5] == ["complete", "1", "1", "0", "1"]
    # The plan says sibling-fp uploads twice: its second stage is reported missing, not forgotten.
    assert rows["`sibling-fp`"][:2] == ["rejected / missing", "2 / missing"]
    assert rows["`move-fp`"][:2] == ["missing / missing", "missing / missing"]
    assert rows["`plain`"][0] == "complete"


def test_an_unreadable_file_costs_its_own_stage_and_the_table_goes_on(tmp_path: Path) -> None:
    """#376 review: a truncated report raised and no row after it was written; a report of ``{}`` read as zero
    results.  Each is now its stage's state, named under the table, and the experiments after it are still read."""
    for name in ("plain", "pair", "line-fp"):
        _write(tmp_path, f"{name}-first.sarif", _sarif(True))
        _write(tmp_path, f"{name}-1.json", _bound(_snap([_alert(1, "R", f"ontolint-observe-{name}")]), name, 1))
    (tmp_path / "plain-first.sarif").write_text('{"runs": [{"results": [', encoding="utf-8")
    _write(tmp_path, "pair-first.sarif", {})
    (tmp_path / "before.json").write_text("[]", encoding="utf-8")
    _write(tmp_path, "sibling-fp-first.sarif", _sarif(True))
    _write(tmp_path, "sibling-fp-second.sarif", _sarif(True))
    _write(
        tmp_path, "sibling-fp-1.json", _bound(_snap([_alert(1, "R", "ontolint-observe-sibling-fp")]), "sibling-fp", 1)
    )
    _write(tmp_path, "sibling-fp-2.json", {"open": [{"number": 1}], "fixed": []})

    table = script.summarize(tmp_path, ["plain", "pair", "line-fp", "sibling-fp"])

    rows = _rows(table)
    assert "Alerts of the ref before the run: unreadable." in table
    assert rows["`plain`"][:5] == ["unreadable", "unreadable", "1", "unreadable", "not read"]
    assert rows["`pair`"][:2] == ["unreadable", "unreadable"]
    assert rows["`line-fp`"][:5] == ["complete", "1", "1", "0", "1"], "the experiments after it are still read"
    assert rows["`sibling-fp`"][:2] == ["complete / unreadable", "1 / 1"]
    assert rows["`sibling-fp`"][5] == "not read"
    unreadable = table.split("### Unreadable evidence")[1]
    assert "* `before.json`: not a snapshot" in unreadable
    assert "* `plain-first.sarif`: not JSON" in unreadable
    assert "* `pair-first.sarif`: not a SARIF report" in unreadable
    assert "* `sibling-fp-2.json`: not a snapshot" in unreadable
    assert "unreadable" in script.STATES


def test_a_report_whose_run_has_an_empty_results_list_has_no_results_and_is_readable(tmp_path: Path) -> None:
    """The cleanup uploads ``runs[0].results: []``: an empty list is a report of nothing, ``{}`` is not a report."""
    _write(tmp_path, "empty.sarif", {"runs": [{"results": []}]})
    _write(tmp_path, "no-run.sarif", {"runs": []})

    assert script._results(tmp_path / "empty.sarif") == []  # noqa: SLF001 -- the reader the table uses
    with pytest.raises(script.UnreadableError):
        script._results(tmp_path / "no-run.sarif")  # noqa: SLF001


def test_a_rejected_upload_stays_rejected_when_its_report_was_lost() -> None:
    taken = _bound(_snap(), "fp", 1, outcome="failure")

    assert script.upload_state(taken, None) == "rejected"
    assert script.upload_state({"upload": {"outcome": "failure"}, "open": [], "fixed": []}, None) == "rejected"


def test_an_analysis_that_kept_more_results_than_the_report_holds_is_a_mismatch_not_complete() -> None:
    assert script.upload_state(_bound(_snap(), "fp", 2), 1) == "mismatch"
    assert script.upload_state(_bound(_snap(), "fp", 1), 1) == "complete"
    assert "mismatch" in script.STATES


def test_snapshots_are_read_where_download_artifact_puts_them(tmp_path: Path) -> None:
    """An artifact of a report and ``snapshots/N-1.json`` keeps ``snapshots/`` in its path, and one of a snapshot alone
    does not (the workflow's two shapes, merged into one directory)."""
    (tmp_path / "snapshots").mkdir()
    _write(tmp_path, "before.json", _snap())
    _write(tmp_path, "plain-first.sarif", _sarif(True))
    _write(
        tmp_path / "snapshots", "plain-1.json", _bound(_snap([_alert(1, "R", "ontolint-observe-plain")]), "plain", 1)
    )

    rows = _rows(script.summarize(tmp_path, ["plain"]))

    assert rows["`plain`"][:5] == ["complete", "1", "1", "0", "1"]


def _reported(*findings: tuple[str, str]) -> dict[str, Any]:
    """A SARIF report of results with these rules and messages."""
    results = [
        {"ruleId": rule, "message": {"text": text}, "locations": [{"physicalLocation": {"region": {"startLine": 1}}}]}
        for rule, text in findings
    ]
    return {"runs": [{"results": results}]}


def _two_stage(
    tmp_path: Path,
    name: str,
    reports: tuple[list[tuple[str, str]], list[tuple[str, str]]],
    alerts: tuple[Any, Any],
    created: Mapping[int, str | None] | None = None,
) -> dict[str, list[str]]:
    """Write a complete two-stage experiment whose alerts after each upload are ``{number: (rule, message)}``.

    Each upload's analysis is created at ``UPLOADED[stage]``.  An alert is created, as code scanning dates it, with the
    first upload that holds it.  ``created`` overrides that; ``None`` keeps no creation time, as a snapshot taken before
    #402 did."""
    cat = f"ontolint-observe-{name}"
    _write(tmp_path, "before.json", _snap())
    for stage, (report, held) in enumerate(zip(reports, alerts, strict=True), 1):
        _write(tmp_path, f"{name}-{('first', 'second')[stage - 1]}.sarif", _reported(*report))
        snap = _snap([_alert(n, rule, cat, message=text) for n, (rule, text) in held.items()])
        for alert in snap["open"]:
            born = (created or {}).get(alert["number"], UPLOADED[0 if alert["number"] in alerts[0] else stage - 1])
            if born is not None:
                alert["created_at"] = born
        _write(tmp_path, f"{name}-{stage}.json", _bound(snap, name, len(report), created_at=UPLOADED[stage - 1]))
    return _rows(script.summarize(tmp_path, [name]))


UPLOADED = ("2026-12-01T10:00:00Z", "2026-12-01T10:05:00Z")
"""When the analysis of each upload of :func:`_two_stage` was created."""


B, M = ("SHACL001", "TODO b"), ("SHACL001", "TODO m")


def test_the_expected_findings_are_read_from_the_two_reports_by_rule_and_message() -> None:
    first, second = _reported(M, ("LEX001", "x"))["runs"][0]["results"], _reported(B, M)["runs"][0]["results"]

    assert script.expected(first, second) == {"retained": [M], "removed": [("LEX001", "x")], "added": [B]}
    assert script.expected(first, _reported(M, M)["runs"][0]["results"]) is None, "two results of one key"


def test_a_handback_that_fixes_the_finding_that_went_and_keeps_the_one_that_stayed_is_as_expected(
    tmp_path: Path,
) -> None:
    """#377: `handback` uploads two findings, then only one.  The alert of the one that went must be fixed, and the one
    that stayed must keep its number."""
    rows = _two_stage(tmp_path, "handback-fp", ([B, M], [M]), ({1: B, 2: M}, {2: M}))

    assert rows["`handback-fp`"][-1] == "yes"
    text = script.summarize(tmp_path, ["handback-fp"])
    assert '* `handback-fp` removed SHACL001 "TODO b": #1 no longer open' in text
    assert '* `handback-fp` retained SHACL001 "TODO m": kept #2' in text


def test_a_new_alert_for_the_finding_that_stayed_is_not_read_as_the_one_that_went_re_opening(tmp_path: Path) -> None:
    """The counts (another finding 0, new 1, no longer open 1) are the same whichever finding's alert is new.  The
    per-finding check tells them apart: here the finding that stayed lost its number."""
    rows = _two_stage(tmp_path, "handback-fp", ([B, M], [M]), ({1: B, 2: M}, {3: M}))

    assert rows["`handback-fp`"][5:9] == ["0", "0", "1", "2"], "kept, other finding, new, no longer open"
    assert rows["`handback-fp`"][-1] == "no (1 of 2)"
    text = script.summarize(tmp_path, ["handback-fp"])
    assert (
        '* `handback-fp` retained SHACL001 "TODO m": replaced: was #2 (#2 no longer open), now new #3 (not as expected)'
        in text
    )


def test_an_adoption_that_keeps_every_number_but_hands_one_to_another_finding_is_not_free(tmp_path: Path) -> None:
    """#377: kept = alerts and new = 0 is not enough for `adopt`; a kept number must still name its finding."""
    a, b = ("LEX001", "A"), ("LEX001", "B")

    rows = _two_stage(tmp_path, "adopt", ([a, b], [a, b]), ({1: a, 2: b}, {1: b, 2: a}))

    assert rows["`adopt`"][5:8] == ["2", "2", "0"], "kept = alerts, new = 0, and both numbers name another finding"
    assert rows["`adopt`"][-1] == "no (2 of 2)"


def test_two_findings_with_one_rule_and_one_message_make_the_row_ambiguous(tmp_path: Path) -> None:
    rows = _two_stage(tmp_path, "sibling-fp", ([M, M], [M, M, B]), ({1: M, 2: M}, {1: M, 2: M, 3: B}))

    assert rows["`sibling-fp`"][-1] == "ambiguous"
    text = script.summarize(tmp_path, ["sibling-fp"])
    assert '* `sibling-fp` ambiguous, not compared: the first report holds SHACL001 "TODO m" 2 times' in text
    assert "alerts #1, #2 hold SHACL001" in text
    assert rows["`sibling-fp`"][5:9] == ["2", "ambiguous", "1", "0"], "number counts stay, finding figures do not"
    assert "### Kept numbers that name another finding\n\nNone." in text


def test_an_added_finding_that_takes_a_number_another_finding_held_is_named(tmp_path: Path) -> None:
    rows = _two_stage(tmp_path, "handoff-fp", ([M], [B, M]), ({1: M}, {1: B, 2: M}))

    assert rows["`handoff-fp`"][-1] == "no (2 of 2)"
    text = script.summarize(tmp_path, ["handoff-fp"])
    assert '* `handoff-fp` added SHACL001 "TODO b": held: #1, which held TODO m (not as expected)' in text


def test_an_alert_that_holds_a_finding_no_report_has_is_not_as_expected(tmp_path: Path) -> None:
    """A retained finding that kept its number still fails the row when a further alert appears in the category."""
    rows = _two_stage(tmp_path, "sibling-fp", ([M], [M]), ({1: M}, {1: M, 99: B}))

    assert rows["`sibling-fp`"][-1] == "no (1 of 2)"
    assert "unexpected in the second upload: #99 holds SHACL001 TODO b (not as expected)" in script.summarize(
        tmp_path, ["sibling-fp"]
    )


def test_two_instances_of_one_alert_in_the_category_make_the_row_ambiguous(tmp_path: Path) -> None:
    """The last instance used to win, so a hidden second instance read as `yes`."""
    cat = "ontolint-observe-sibling-fp"
    _two_stage(tmp_path, "sibling-fp", ([M], [M]), ({1: M}, {1: M}))
    twice = _alert(1, M[0], cat, cat, message=M[1])
    _write(tmp_path, "sibling-fp-2.json", _bound(_snap([twice]), "sibling-fp", 1))

    rows = _rows(script.summarize(tmp_path, ["sibling-fp"]))

    assert rows["`sibling-fp`"][-1] == "ambiguous"


def test_a_removed_finding_whose_alert_is_open_elsewhere_on_the_ref_is_not_fixed(tmp_path: Path) -> None:
    cat = "ontolint-observe-handback-fp"
    _two_stage(tmp_path, "handback-fp", ([B, M], [M]), ({1: B, 2: M}, {2: M}))
    after = _snap([_alert(2, M[0], cat, message=M[1]), _alert(1, B[0], "ontolint-observe-other", message=B[1])])
    _write(tmp_path, "handback-fp-2.json", _bound(after, "handback-fp", 1))

    text = script.summarize(tmp_path, ["handback-fp"])

    assert "#1 left the category and is still open on the ref (not as expected)" in text


@pytest.mark.parametrize(
    ("open_elsewhere", "fixed", "verdict", "reads"),
    [
        ((), (), "yes", "new #3"),
        ((), (3,), "no (1 of 2)", "reopened: #3, reopened (fixed on the ref after the first upload) (not as expected)"),
        ((3,), (), "no (1 of 2)", "open elsewhere: #3, open on the ref outside the category after the first upload"),
    ],
    ids=["new", "reopened", "open elsewhere"],
)
def test_an_added_finding_is_as_expected_only_on_a_number_new_to_the_ref(
    tmp_path: Path, open_elsewhere: tuple[int, ...], fixed: tuple[int, ...], verdict: str, reads: str
) -> None:
    """#377 review: an incumbent #2 kept, and the added sibling on #3.  Whether #3 was open in another category, fixed,
    or never seen on the ref after the first upload, the counts read the same; only a new number is as expected, as
    the others carry an existing alert's history into the added finding."""
    cat = "ontolint-observe-handoff-fp"
    _two_stage(tmp_path, "handoff-fp", ([M], [B, M]), ({2: M}, {2: M, 3: B}))
    held = [_alert(2, M[0], cat, message=M[1])] + [_alert(n, "R", "ontolint-observe-plain") for n in open_elsewhere]
    first = _bound(_snap(held, fixed=[{"number": n, "category": cat} for n in fixed]), "handoff-fp", 1)
    _write(tmp_path, "handoff-fp-1.json", first)

    text = script.summarize(tmp_path, ["handoff-fp"])

    assert _rows(text)["`handoff-fp`"][-1] == verdict
    assert f'added SHACL001 "TODO b": {reads}' in text


@pytest.mark.parametrize(
    ("fixed", "reads"),
    [((), "now new #3"), ((3,), "now #3, reopened (fixed on the ref after the first upload)")],
    ids=["new", "reopened"],
)
def test_a_retained_finding_on_another_number_says_whether_that_number_is_new_or_reopened(
    tmp_path: Path, fixed: tuple[int, ...], reads: str
) -> None:
    """#377 review: the handback incumbent moving from #2 to #3 read the same whether #3 was fixed before or not."""
    cat = "ontolint-observe-handback-fp"
    _two_stage(tmp_path, "handback-fp", ([B, M], [M]), ({1: B, 2: M}, {3: M}))
    held = [_alert(1, B[0], cat, message=B[1]), _alert(2, M[0], cat, message=M[1])]
    first = _bound(_snap(held, fixed=[{"number": n, "category": cat} for n in fixed]), "handback-fp", 2)
    _write(tmp_path, "handback-fp-1.json", first)

    text = script.summarize(tmp_path, ["handback-fp"])

    assert f'retained SHACL001 "TODO m": replaced: was #2 (#2 no longer open), {reads} (not as expected)' in text


def test_a_retained_finding_whose_old_number_now_holds_another_finding_is_reassigned(tmp_path: Path) -> None:
    rows = _two_stage(tmp_path, "handoff-fp", ([M], [B, M]), ({1: M}, {1: B, 2: M}))

    assert rows["`handoff-fp`"][6] == "1", "another finding"
    text = script.summarize(tmp_path, ["handoff-fp"])
    assert 'retained SHACL001 "TODO m": reassigned: was #1 (#1 still open, now TODO b), now new #2' in text


def test_an_alert_with_two_messages_is_ambiguous_and_named_for_what_it_holds(tmp_path: Path) -> None:
    """#377 review: a number with two results was reduced to one by the last one, and the reason given was a shared
    rule and message even when the messages differ."""
    rows = _two_stage(tmp_path, "sibling-fp", ([M, B], [M, B]), ({1: M, 2: B}, {1: M, 2: B}))
    snap = _snap([_alert(1, M[0], "ontolint-observe-sibling-fp", message=M[1])])
    two = _bound(snap, "sibling-fp", 2)
    two["upload"]["alerts"].append({"number": 1, "rule": B[0], "message": B[1], "start_line": 3})
    _write(tmp_path, "sibling-fp-2.json", two)

    text = script.summarize(tmp_path, ["sibling-fp"])

    rows = _rows(text)
    assert rows["`sibling-fp`"][6] == "ambiguous" and rows["`sibling-fp`"][-1] == "ambiguous"
    assert (
        '* `sibling-fp` ambiguous, not compared: alert #1 holds 2 results after the second upload (SHACL001 "TODO m"; '
        'SHACL001 "TODO b")' in text
    )
    assert "one rule and one message" not in text


def test_a_result_without_a_region_is_one_whose_locations_hold_no_region() -> None:
    results = _sarif(True, False, False)["runs"][0]["results"] + [{"ruleId": "R"}]

    assert script._without_region(results) == 3  # noqa: SLF001 -- the figure the table prints


# --- the command line ------------------------------------------------------------------------------------------------


def test_check_clean_exits_with_one_and_names_the_alerts(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    clean, dirty = tmp_path / "clean.json", tmp_path / "dirty.json"
    clean.write_text(json.dumps(_snap()), encoding="utf-8")
    dirty.write_text(json.dumps(_snap([_alert(7, "R", "ontolint-observe-fp")])), encoding="utf-8")

    assert script.main(["check-clean", str(clean)], {}) == 0
    assert capsys.readouterr().err == ""
    assert script.main(["check-clean", str(dirty)], {"GITHUB_ACTIONS": "true"}) == 1
    assert capsys.readouterr().err.startswith("::error::1 alert(s)")
    assert script.main(["check-clean", str(dirty)], {}) == 1
    assert capsys.readouterr().err.startswith("1 alert(s)")


def test_snapshot_binds_the_upload_it_is_given(tmp_path: Path) -> None:
    analysis = _analysis("ontolint-observe-line-fp", "2026-12-01T10:00:00Z", "abc", 3)
    env = {"GITHUB_REPOSITORY": REPO, "GITHUB_REF": REF}
    argv = ["snapshot", "--name", "line-fp", "--stage", "1", "--out", str(tmp_path)]

    result = {"ruleId": "R", "message": {"text": "m"}, "properties": {"github/alertNumber": 4}}
    gh = FakeGh([], analyses=[analysis], sarif={analysis["id"]: [result]})

    assert script.main([*argv, "--sarif-id", "abc", "--upload-outcome", "success"], env, gh) == 0

    upload = json.loads((tmp_path / "line-fp-1.json").read_text(encoding="utf-8"))["upload"]
    assert upload == {
        "category": "ontolint-observe-line-fp",
        "sarif_id": "abc",
        "outcome": "success",
        "analyses": [analysis],
        "alerts": [{"number": 4, "rule": "R", "message": "m", "start_line": None}],
    }


def test_the_alerts_of_an_upload_are_read_from_its_own_analysis_not_from_the_ref_wide_instances() -> None:
    """#376 review: the instances are listed per ref, by calls that name no upload.  An older upload at the same commit
    can leave an open instance in the category with another message; the upload's own analysis names its alerts."""
    cat = "ontolint-observe-handoff-fp"
    own = _analysis(cat, "2026-12-01T10:00:00Z", "own", 2)
    results = [
        {
            "ruleId": "SHACL001",
            "message": {"text": "TODO b"},
            "locations": [{"physicalLocation": {"region": {"startLine": 7}}}],
            "properties": {"github/alertNumber": 1},
        },
        {"ruleId": "SHACL001", "message": {"text": "TODO m"}, "properties": {"github/alertNumber": 2}},
        {"ruleId": "SHACL001", "message": {"text": "no alert"}},
    ]
    stale = _alert(1, "SHACL001", cat, message="TODO m")  # what the ref-wide instance still says
    upload = {"category": cat, "sarif_id": "own", "outcome": "success"}

    gh = FakeGh([stale], analyses=[own], sarif={own["id"]: results})
    taken = script.snapshot(gh, REPO, REF, upload, with_instances=True)

    assert script.findings_in_category(taken, "handoff-fp") == {1: ("SHACL001", "TODO b"), 2: ("SHACL001", "TODO m")}
    assert script.in_category(taken, "handoff-fp") == {1, 2}, "a result without an alert number names no alert"
    assert taken["upload"]["alerts"][0]["start_line"] == 7
    assert taken["open"][0]["instances"][0]["commit_sha"] == "c0", "the instances keep their provenance"
    assert taken["upload"]["analyses"][0]["commit_sha"] == "c0"
    assert script.upload_state(taken, 1) == "mismatch"
    assert script.upload_state(taken, 2) == "complete"


def test_a_complete_analysis_whose_alerts_were_not_read_is_unbound() -> None:
    """Without the analysis's own alert numbers the table would fall back on the ref-wide lists: not counted."""
    taken = _bound(_snap(), "fp", 1)
    del taken["upload"]["alerts"]

    assert script.upload_state(taken, 1) == "unbound"
    assert script.upload_state(_bound(_snap(), "fp", 1), 1) == "complete"


def _failing(argv: Sequence[str]) -> str:
    raise RuntimeError("gh api failed: HTTP 502")


@pytest.mark.parametrize(("outcome", "state"), [("failure", "rejected"), ("success", "lookup failed")])
def test_a_failed_lookup_keeps_the_upload_and_says_why_its_evidence_is_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], outcome: str, state: str
) -> None:
    """#376 review: the step knows the upload's outcome before any call.  A lookup that fails must not turn a rejected
    upload into *missing*, nor a successful one into a row that looks as if its job never ran."""
    env = {"GITHUB_REPOSITORY": REPO, "GITHUB_REF": REF}
    argv = ["snapshot", "--name", "fp", "--stage", "2", "--out", str(tmp_path), "--sarif-id", "s9"]

    assert script.main([*argv, "--upload-outcome", outcome], env, _failing) == 1

    written = json.loads((tmp_path / "fp-2.json").read_text(encoding="utf-8"))
    assert written["upload"] == {
        "category": "ontolint-observe-fp",
        "sarif_id": "s9",
        "outcome": outcome,
        "analyses": [],
    }
    assert written["lookup_error"] == "RuntimeError: gh api failed: HTTP 502"
    assert "HTTP 502" in capsys.readouterr().err
    assert script.upload_state(written, 3) == state
    assert script.upload_state(written, None) == state
    assert script.check_clean(written), "a snapshot that read nothing is never a clean start"
    _write(tmp_path, "fp-first.sarif", _sarif(True))
    _write(tmp_path, "fp-1.json", _bound(_snap([_alert(1, "R", "ontolint-observe-fp")]), "fp", 1))
    table = script.summarize(tmp_path, ["fp"])
    assert _rows(table)["`fp`"][0] == f"complete / {state}"
    assert "* `fp` (upload 2): the lookup failed: RuntimeError: gh api failed: HTTP 502" in table


def test_a_failed_lookup_before_the_run_writes_nothing(tmp_path: Path) -> None:
    """The snapshot taken before the run follows no upload: a failure there stops preflight, as it always did."""
    with pytest.raises(RuntimeError, match="HTTP 502"):
        script.main(
            ["snapshot", "--name", "before", "--out", str(tmp_path)],
            {"GITHUB_REPOSITORY": REPO, "GITHUB_REF": REF},
            _failing,
        )
    assert not (tmp_path / "before.json").exists()


def test_snapshot_writes_the_file_the_table_reads(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    gh = FakeGh([_alert(1, "LEX001", "ontolint-observe-line-fp")])
    env = {"GITHUB_REPOSITORY": REPO, "GITHUB_REF": REF}

    argv = ["snapshot", "--name", "line-fp", "--stage", "1", "--out", str(tmp_path / "out"), "--with-instances"]

    assert script.main(argv, env, gh) == 0

    written = tmp_path / "out" / "line-fp-1.json"
    assert capsys.readouterr().out.strip() == str(written)
    assert script.in_category(json.loads(written.read_text(encoding="utf-8")), "line-fp") == {1}


def test_a_snapshot_without_a_stage_is_the_one_taken_before_the_run(tmp_path: Path) -> None:
    env = {"GITHUB_REPOSITORY": REPO, "GITHUB_REF": REF}

    assert script.main(["snapshot", "--name", "before", "--out", str(tmp_path)], env, FakeGh([])) == 0
    assert json.loads((tmp_path / "before.json").read_text(encoding="utf-8")) == {
        "instances_read": False,
        "open": [],
        "fixed": [],
        "analyses": [],
    }


def test_snapshot_needs_the_repository_and_the_ref(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="GITHUB_REPOSITORY"):
        script.main(["snapshot", "--name", "x", "--stage", "1", "--out", str(tmp_path)], {"GITHUB_REF": REF})


def test_summarize_prints_the_table(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(tmp_path, "before.json", _snap())
    _write(tmp_path, "plain-first.sarif", _sarif(True))
    _write(tmp_path, "plain-1.json", _bound(_snap([_alert(1, "R", "ontolint-observe-plain")]), "plain", 1))

    assert script.main(["summarize", str(tmp_path), "--names", "plain"], {}) == 0
    assert "| `plain` | complete | 1 | 1 | 0 | 1 |" in capsys.readouterr().out


# --- the inputs ------------------------------------------------------------------------------------------------------


def _results(capsys: pytest.CaptureFixture[str], path: Path, *extra: str) -> list[dict[str, Any]]:
    assert ontolint_main([str(path), "--format", "sarif", "--sarif-fingerprints", *extra]) in (0, 1)
    return json.loads(capsys.readouterr().out)["runs"][0]["results"]


def _line(result: dict[str, Any]) -> int:
    return result["locations"][0]["physicalLocation"]["region"]["startLine"]


def _identities(results: list[dict[str, Any]]) -> Counter[tuple[str, str]]:
    return Counter((r["ruleId"], r["partialFingerprints"]["ontolintIdentity/v2"]) for r in results)


def test_the_line_input_makes_three_results_of_one_rule_that_start_on_one_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    results = _results(capsys, INPUTS / "line.ttl")

    crowded = [r for r in results if r["ruleId"] == "LEX001"]
    assert len(crowded) == 3
    assert len({_line(r) for r in crowded}) == 1


def test_the_sibling_input_adds_a_result_on_the_line_of_the_others_and_keeps_their_identities(
    capsys: pytest.CaptureFixture[str],
) -> None:
    first = _results(capsys, INPUTS / "sibling-first.ttl")
    second = _results(capsys, INPUTS / "sibling-second.ttl")

    assert not _identities(first) - _identities(second), "nothing is lost when the sibling comes"
    assert sum(_identities(second).values()) - sum(_identities(first).values()) >= 1
    lex001 = [r for r in second if r["ruleId"] == "LEX001"]
    assert len({_line(r) for r in lex001}) == 1 and len(lex001) == 3


def test_the_move_input_moves_every_declaration_and_changes_no_identity(capsys: pytest.CaptureFixture[str]) -> None:
    first = _results(capsys, INPUTS / "move-first.ttl")
    second = _results(capsys, INPUTS / "move-second.ttl")

    assert _identities(first) == _identities(second)
    moved = [r for r in first if r["ruleId"] == "LEX001"]
    assert moved
    assert not {_line(r) for r in moved} & {_line(r) for r in second if r["ruleId"] == "LEX001"}


def _todo_hashes(capsys: pytest.CaptureFixture[str], name: str) -> dict[str, str]:
    """The ``primaryLocationLineHash`` of each SHACL001 result of a handoff input, by the note it reports."""
    results = _results(capsys, INPUTS / name, "--shapes", str(INPUTS / "handoff-shapes.ttl"))
    return {
        r["message"]["text"].split(" [", 1)[0]: r["partialFingerprints"]["primaryLocationLineHash"]
        for r in results
        if r["ruleId"] == "SHACL001"
    }


def test_the_handoff_inputs_hand_the_incumbent_s_value_to_a_sibling_that_ranks_first(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """#368: the `sibling` inputs share no identity, so they cannot show a value passed from one finding to another.
    These do: two results of one identity whose messages differ, the new one ranking first.  `handoff` uploads `one`
    then `two` (the sibling comes and takes the value), `handback` `two` then `one` (it goes and gives it back)."""
    one = _todo_hashes(capsys, "handoff-one.ttl")
    two = _todo_hashes(capsys, "handoff-two.ttl")

    assert set(one) == {"TODO m"} and set(two) == {"TODO m", "TODO b"}
    prefix = one["TODO m"].split(":")[0]
    assert {v.split(":")[0] for v in two.values()} == {prefix}, "one identity"
    assert one["TODO m"] == f"{prefix}:1"
    assert two == {"TODO b": f"{prefix}:1", "TODO m": f"{prefix}:2"}, "the newcomer takes the incumbent's value"
    lines = {
        _line(r)
        for r in _results(capsys, INPUTS / "handoff-two.ttl", "--shapes", str(INPUTS / "handoff-shapes.ttl"))
        if r["ruleId"] == "SHACL001"
    }
    assert len(lines) == 1, "both on one line, so the line cannot tell them apart either"


def test_the_handoff_inputs_change_nothing_else(capsys: pytest.CaptureFixture[str]) -> None:
    shapes = ("--shapes", str(INPUTS / "handoff-shapes.ttl"))
    one = _results(capsys, INPUTS / "handoff-one.ttl", *shapes)
    two = _results(capsys, INPUTS / "handoff-two.ttl", *shapes)

    others = [Counter(_identities([r for r in rs if r["ruleId"] != "SHACL001"])) for rs in (one, two)]
    assert others[0] == others[1]
    assert sum(_identities(two).values()) - sum(_identities(one).values()) == 1


def _expected_of(capsys: pytest.CaptureFixture[str], first: Path, second: Path, *extra: str) -> dict[str, list[Any]]:
    expect = script.expected(_results(capsys, first, *extra), _results(capsys, second, *extra))
    assert expect is not None, "no two results of one input share a rule and a message"
    return {kind: sorted(rule for rule, _ in found) for kind, found in expect.items()}


def test_what_each_two_stage_input_is_expected_to_retain_remove_and_add(capsys: pytest.CaptureFixture[str]) -> None:
    """#377: the findings the summary checks the alerts of, written down from the inputs.  A rule change that moves
    them changes what a run is read against, so it fails here first."""
    shapes = ("--shapes", str(INPUTS / "handoff-shapes.ttl"))
    move = _expected_of(capsys, INPUTS / "move-first.ttl", INPUTS / "move-second.ttl")
    sibling = _expected_of(capsys, INPUTS / "sibling-first.ttl", INPUTS / "sibling-second.ttl")
    handoff = _expected_of(capsys, INPUTS / "handoff-one.ttl", INPUTS / "handoff-two.ttl", *shapes)
    handback = _expected_of(capsys, INPUTS / "handoff-two.ttl", INPUTS / "handoff-one.ttl", *shapes)
    kitchen = ROOT / "tests" / "fixtures" / "kitchen_sink.ttl"
    adopt = script.expected(_results(capsys, kitchen), _results(capsys, kitchen))

    common = ["CLS001", "GOV004", "LEX001", "ONT003", "ONT004", "ONT005", "ONT006"]
    three = ["CLS001", "LEX001", "LEX002"]  # the three findings of one class, one class per line of these inputs
    assert move == {"retained": sorted([*three * 3, "GOV004", "ONT003", "ONT004", "ONT005", "ONT006"]), "removed": [],
                    "added": []}  # fmt: skip
    assert sibling == {
        "retained": sorted([*three * 2, "GOV004", "ONT003", "ONT004", "ONT005", "ONT006"]),
        "removed": [],
        "added": three,
    }
    assert handoff == {
        "retained": sorted([*common, "SHACL001", "SHQ003", "SHQ004"]),
        "removed": [],
        "added": ["SHACL001"],
    }
    assert handback == {"retained": handoff["retained"], "removed": ["SHACL001"], "added": []}
    assert adopt is not None, "no two results of the kitchen sink share a rule and a message"
    assert (len(adopt["retained"]), adopt["removed"], adopt["added"]) == (138, [], [])


def test_the_pinned_findings_are_those_this_checkout_reports(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """#402: the summary compares the hosted reports with ``expected.json``, so that file must say what the inputs do
    with this checkout's ontolint, experiment by experiment, including ``fp``'s re-serialized kitchen sink."""
    shapes = ("--shapes", str(INPUTS / "handoff-shapes.ttl"))
    kitchen = ROOT / "tests" / "fixtures" / "kitchen_sink.ttl"
    reserialized = tmp_path / "kitchen.ttl"
    Graph().parse(kitchen, format="turtle").serialize(reserialized, format="turtle")
    inputs = {
        "fp": (kitchen, reserialized),
        "adopt": (kitchen, kitchen),
        **dict.fromkeys(("move-plain", "move-fp"), (INPUTS / "move-first.ttl", INPUTS / "move-second.ttl")),
        **dict.fromkeys(("sibling-plain", "sibling-fp"), (INPUTS / "sibling-first.ttl", INPUTS / "sibling-second.ttl")),
        **dict.fromkeys(("handoff-plain", "handoff-fp"), (INPUTS / "handoff-one.ttl", INPUTS / "handoff-two.ttl")),
        **dict.fromkeys(("handback-plain", "handback-fp"), (INPUTS / "handoff-two.ttl", INPUTS / "handoff-one.ttl")),
    }
    pins = script._pins(INPUTS / "expected.json")

    assert sorted(pins) == sorted(inputs)
    for name, (first, second) in inputs.items():
        extra = shapes if name.startswith(("handoff", "handback")) else ()
        reports = (_results(capsys, first, *extra), _results(capsys, second, *extra))
        assert script.drift(reports, pins[name]) == [], name
    assert sum(pins["adopt"]["retained"].values()) == 138


def test_every_input_is_described_in_the_readme_of_the_directory() -> None:
    readme = (INPUTS / "README.md").read_text(encoding="utf-8")

    assert sorted(p.name for p in INPUTS.glob("*.ttl")) == [
        "handoff-one.ttl",
        "handoff-shapes.ttl",
        "handoff-two.ttl",
        "line.ttl",
        "move-first.ttl",
        "move-second.ttl",
        "sibling-first.ttl",
        "sibling-second.ttl",
    ]
    assert all(f"`{p.name}`" in readme for p in INPUTS.glob("*.ttl"))


def test_an_instance_that_is_fixed_in_a_category_does_not_put_its_alert_there() -> None:
    """An alert open in category B whose instance in category A is fixed is in B only."""
    alert = _alert(1, "R", "ontolint-observe-a", "ontolint-observe-b")
    alert["instances"][0]["state"] = "fixed"
    alert["instances"][1]["state"] = "open"
    taken = _snap([alert])

    assert script.in_category(taken, "a") == set()
    assert script.in_category(taken, "b") == {1}
    assert script.findings_in_category(taken, "a") == {}
    assert script._instance({"category": "c", "state": "fixed"})["state"] == "fixed"


# --- the token's budget (run 51367090830) ----------------------------------------------------------------------------


def _requests(gh: FakeGh) -> Counter[str]:
    """The ``gh api`` calls by kind."""
    return Counter(
        "instances"
        if "/instances" in c[-1]
        else "sarif"
        if "/analyses/" in c[-1]
        else c[-1].split("?")[0].rsplit("/")[-1]
        for c in gh.calls
    )


@pytest.mark.parametrize("held", [0, 3, 549])
def test_a_snapshot_after_an_upload_makes_the_same_calls_however_many_alerts_the_ref_holds(held: int) -> None:
    """Run 51367090830 read every open alert's instances after each upload, one request each, while the ref gathered
    alerts: 4,579 requests for the instances alone, and the token's rate limit refused every call half an hour in.
    After an upload nothing reads them, so none is asked for."""
    cat = "ontolint-observe-fp"
    own = _analysis(cat, "2026-12-01T10:00:00Z", "own", 1)
    gh = FakeGh([_alert(n, "R", cat) for n in range(1, held + 1)], analyses=[own], sarif={own["id"]: []})

    taken = script.snapshot(
        gh, REPO, REF, {"category": cat, "sarif_id": "own", "outcome": "success"}, with_instances=False
    )

    assert _requests(gh) == Counter({"alerts": 2, "analyses": 1, "sarif": 1}), "open, fixed, analyses, its SARIF"
    assert taken["instances_read"] is False
    assert [a["number"] for a in taken["open"]] == list(range(1, held + 1))
    assert all("instances" not in a for a in taken["open"])


def test_a_snapshot_without_the_instances_keeps_each_alert_s_most_recent_one_at_no_cost() -> None:
    alert = _alert(4, "LEX001", "ontolint-observe-plain", "ontolint-observe-fp", message="TODO a")
    gh = FakeGh([alert | {"created_at": "2026-12-01T10:00:00Z"}])

    taken = script.snapshot(gh, REPO, REF, with_instances=False)

    assert taken["open"] == [
        {
            "number": 4,
            "rule": "LEX001",
            "created_at": "2026-12-01T10:00:00Z",
            "latest": {
                "category": "ontolint-observe-plain",
                "state": "open",
                "commit_sha": "c0",
                "path": "obs/x.ttl",
                "start_line": 6,
                "message": "TODO a",
            },
        }
    ]
    assert "instances" not in _requests(gh)


def test_the_instances_of_a_snapshot_taken_without_them_are_never_read_as_none() -> None:
    """An empty list would read as alerts in no category: a dirty ref as a clean start, a category as empty."""
    taken = script.snapshot(FakeGh([_alert(4, "R", "ontolint-observe-fp")]), REPO, REF, with_instances=False)

    assert script.check_clean(taken) == [
        "The snapshot was taken without the instances of its alerts: take it with --with-instances."
    ]
    for read in (script.of_the_experiment, lambda snap: script.in_category(snap, "fp")):
        with pytest.raises(script.InstancesNotReadError, match="--with-instances"):
            read(taken)


def test_the_table_reads_snapshots_taken_after_an_upload_without_the_instances(tmp_path: Path) -> None:
    """The table reads a complete upload from its own analysis and the open alerts by number only: dropping the
    instances changes no cell."""

    def without(snap: dict[str, Any]) -> dict[str, Any]:
        return snap | {
            "instances_read": False,
            "open": [{"number": a["number"], "rule": a["rule"]} for a in snap["open"]],
        }

    one = _bound(_snap([_alert(1, "R", "ontolint-observe-fp", message="a"), _alert(9, "R", "x")]), "fp", 1)
    two = _bound(_snap([_alert(2, "R", "ontolint-observe-fp", message="b")]), "fp", 1)
    for name, value in (("fp-first.sarif", _sarif(True)), ("fp-second.sarif", _sarif(True))):
        _write(tmp_path, name, value)
    tables = []
    for snaps in ((one, two), (without(one), without(two))):
        _write(tmp_path, "fp-1.json", snaps[0])
        _write(tmp_path, "fp-2.json", snaps[1])
        tables.append(script.summarize(tmp_path, ["fp"]))

    assert tables[0] == tables[1]
    assert _rows(tables[1])["`fp`"][:2] == ["complete / complete", "1 / 1"]


def test_only_the_snapshot_asked_for_them_reads_the_instances(tmp_path: Path) -> None:
    env = {"GITHUB_REPOSITORY": REPO, "GITHUB_REF": REF}
    for extra, read in (([], False), (["--with-instances"], True)):
        gh = FakeGh([_alert(1, "R", "ontolint-observe-fp")])

        assert script.main(["snapshot", "--name", "before", "--out", str(tmp_path), *extra], env, gh) == 0

        taken = json.loads((tmp_path / "before.json").read_text(encoding="utf-8"))
        assert taken["instances_read"] is read
        assert ("instances" in _requests(gh)) is read


# --- a number's whole history (#402) ---------------------------------------------------------------------------------


def test_a_snapshot_keeps_when_each_open_alert_was_created_at_no_cost() -> None:
    """#402: the alert list carries ``created_at``, on every page, so the second snapshot dates the alert behind an
    added finding without a request of its own."""
    cat = "ontolint-observe-fp"
    alerts = [_alert(n, "R", cat) | {"created_at": f"2026-12-01T10:0{n}:00Z"} for n in (1, 2, 3)]
    gh = FakeGh(alerts)

    taken = script.snapshot(gh, REPO, REF, with_instances=False)

    assert [a["created_at"] for a in taken["open"]] == [a["created_at"] for a in alerts], "the second page too"
    assert len(gh.calls) == 3, "the open list, the analyses and the fixed list only"


def test_an_added_finding_on_an_alert_created_before_the_second_upload_is_not_new(tmp_path: Path) -> None:
    """#402: another job opened #5 and fixed it after the first snapshot, or #5 is an alert of another ref: either way
    it is on none of the first snapshot's lists, and it read as *new*.  It was created before the second upload."""
    rows = _two_stage(tmp_path, "handoff-fp", ([M], [B, M]), ({2: M}, {2: M, 5: B}), {5: "2026-12-01T10:04:59Z"})

    assert rows["`handoff-fp`"][-1] == "no (1 of 2)"
    assert (
        'added SHACL001 "TODO b": existing: #5, created 2026-12-01T10:04:59+00:00, before the second upload\'s '
        "analysis: an alert fixed on the ref since the first upload, or one of another ref (not as expected)"
    ) in script.summarize(tmp_path, ["handoff-fp"])


@pytest.mark.parametrize("number", [1, 8, 900])
def test_an_added_finding_on_an_alert_the_second_upload_created_is_new_whatever_its_number(
    tmp_path: Path, number: int
) -> None:
    """Code scanning dates an alert with the analysis that first reported it (585 of 585 alerts of a hosted run did).
    No premise on how numbers are handed out is needed: a number below the first upload's is new too."""
    rows = _two_stage(tmp_path, "handoff-fp", ([M], [B, M]), ({2: M}, {2: M, number: B}))

    assert rows["`handoff-fp`"][-1] == "yes"
    assert f'added SHACL001 "TODO b": new #{number}' in script.summarize(tmp_path, ["handoff-fp"])


@pytest.mark.parametrize("number", [1, 8, 900])
def test_an_added_finding_on_an_older_alert_is_not_new_whatever_its_number(tmp_path: Path, number: int) -> None:
    """The other way round: a number above every number the run saw is not new when its alert is older."""
    created = {number: "2026-11-01T00:00:00Z"}
    rows = _two_stage(tmp_path, "handoff-fp", ([M], [B, M]), ({2: M}, {2: M, number: B}), created)

    assert rows["`handoff-fp`"][-1] == "no (1 of 2)"


def test_an_alert_created_after_the_second_upload_s_analysis_is_not_one_that_existed_before(tmp_path: Path) -> None:
    rows = _two_stage(tmp_path, "handoff-fp", ([M], [B, M]), ({2: M}, {2: M, 8: B}), {8: "2026-12-01T10:05:01Z"})

    assert rows["`handoff-fp`"][-1] == "yes"


@pytest.mark.parametrize(
    "created", [None, "yesterday", "2026-12-01T10:05:00"], ids=["not kept", "not a time", "no zone"]
)
def test_an_added_finding_on_an_undated_alert_is_unconfirmed(tmp_path: Path, created: str | None) -> None:
    """Neither *yes* nor a miss: the alert may be new, or one the ref's lists did not show."""
    rows = _two_stage(tmp_path, "handoff-fp", ([M], [B, M]), ({2: M}, {2: M, 8: B}), {8: created})

    text = script.summarize(tmp_path, ["handoff-fp"])
    assert rows["`handoff-fp`"][-1] == "unconfirmed (1 of 2)"
    assert 'added SHACL001 "TODO b": unconfirmed: #8, on none of the ref\'s lists' in text
    assert text.count("(not confirmed)") == 1


def test_an_added_finding_is_unconfirmed_when_the_second_upload_s_analysis_is_undated(tmp_path: Path) -> None:
    _two_stage(tmp_path, "handoff-fp", ([M], [B, M]), ({2: M}, {2: M, 8: B}))
    two = json.loads((tmp_path / "handoff-fp-2.json").read_text(encoding="utf-8"))
    two["upload"]["analyses"][0]["created_at"] = ""
    _write(tmp_path, "handoff-fp-2.json", two)

    assert _rows(script.summarize(tmp_path, ["handoff-fp"]))["`handoff-fp`"][-1] == "unconfirmed (1 of 2)"


def test_a_miss_outweighs_an_unconfirmed_number(tmp_path: Path) -> None:
    rows = _two_stage(tmp_path, "handoff-fp", ([M], [B, M]), ({2: M}, {3: M, 8: B}), {8: None})

    assert rows["`handoff-fp`"][-1] == "no (1 of 2)"


def test_the_table_says_above_it_how_many_rows_read_yes_alone(tmp_path: Path) -> None:
    """A run that settled nothing must not look like one that found nothing wrong (#402)."""
    _two_stage(tmp_path, "move-fp", ([M], [M]), ({1: M}, {1: M}))
    _two_stage(tmp_path, "handoff-fp", ([M], [B, M]), ({2: M}, {2: M, 8: B}), {8: None})

    settled, unsettled = script.summarize(tmp_path, ["move-fp"]), script.summarize(tmp_path, ["move-fp", "handoff-fp"])

    assert "**As expected reads `yes` alone on all 1 two-stage experiments.**" in settled
    assert (
        "**Inconclusive or not as expected: As expected reads `yes` alone on 1 of 2 two-stage experiments.** "
        "The others: `handoff-fp` (unconfirmed (1 of 2))."
    ) in unsettled
    assert unsettled.index("Inconclusive") < unsettled.index("| Experiment |")
    assert "alone on" not in script.summarize(tmp_path, ["plain"]), "no two-stage experiment, no verdict"


# --- the hosted reports' rule counts against the pinned ones (#402) ---------------------------------------------------


def _pin(tmp_path: Path, **pins: dict[str, dict[str, int]]) -> Path:
    path = tmp_path / "pinned" / "expected.json"
    path.parent.mkdir(exist_ok=True)
    inputs = {name: {"experiments": [name], **dict.fromkeys(script.KINDS, {})} | pin for name, pin in pins.items()}
    path.write_text(json.dumps({"inputs": inputs}), encoding="utf-8")
    return path


def test_hosted_reports_that_change_the_pinned_rules_are_as_pinned(tmp_path: Path) -> None:
    _two_stage(tmp_path, "handoff-fp", ([M], [B, M]), ({2: M}, {2: M, 3: B}))
    pinned = _pin(tmp_path, **{"handoff-fp": {"retained": {"SHACL001": 1}, "added": {"SHACL001": 1}}})

    text = script.summarize(tmp_path, ["handoff-fp"], pinned)

    assert _rows(text)["`handoff-fp`"][-1] == "yes"
    assert "### The hosted reports' rule counts against the pinned ones\n\nRule counts as pinned." in text


def test_hosted_reports_that_change_other_rules_than_the_pinned_ones_mark_the_row_drifted(tmp_path: Path) -> None:
    """#402: the workflow lints with the release ``pyproject.toml`` names, not this checkout.  A release whose report
    lacks the sibling reads *yes* on what it uploaded, and says nothing of the handoff the experiment exists for."""
    _two_stage(tmp_path, "handoff-fp", ([M], [M]), ({2: M}, {2: M}))
    pinned = _pin(tmp_path, **{"handoff-fp": {"retained": {"SHACL001": 1}, "added": {"SHACL001": 1}}})

    text = script.summarize(tmp_path, ["handoff-fp"], pinned)

    assert _rows(text)["`handoff-fp`"][-1] == "yes, rule counts drifted"
    assert "* `handoff-fp` drifted, added: SHACL001 0 hosted, 1 pinned" in text


def test_the_drift_is_marked_when_the_uploads_were_not_read(tmp_path: Path) -> None:
    _two_stage(tmp_path, "handoff-fp", ([M], [M]), ({2: M}, {2: M}))
    _write(tmp_path, "handoff-fp-2.json", _bound(_snap(), "handoff-fp", 1, outcome="failure"))
    pinned = _pin(tmp_path, **{"handoff-fp": {"retained": {"SHACL001": 1}, "added": {"SHACL001": 1}}})

    rows = _rows(script.summarize(tmp_path, ["handoff-fp"], pinned))
    assert rows["`handoff-fp`"][-1] == "not read, rule counts drifted"


def test_a_row_without_a_pin_or_with_reports_that_cannot_be_compared_says_so(tmp_path: Path) -> None:
    _two_stage(tmp_path, "sibling-fp", ([M, M], [M, M]), ({1: M, 2: M}, {1: M, 2: M}))
    _two_stage(tmp_path, "move-fp", ([M], [M]), ({1: M}, {1: M}))
    pinned = _pin(tmp_path, **{"sibling-fp": {"retained": {"SHACL001": 2}}})

    text = script.summarize(tmp_path, ["sibling-fp", "move-fp"], pinned)

    assert _rows(text)["`sibling-fp`"][-1] == "ambiguous, inputs not compared"
    assert _rows(text)["`move-fp`"][-1] == "yes, inputs not pinned"
    assert "* `move-fp`: no findings are pinned for it" in text


def test_pinned_findings_that_are_unreadable_or_not_given_are_not_compared(tmp_path: Path) -> None:
    _two_stage(tmp_path, "move-fp", ([M], [M]), ({1: M}, {1: M}))
    pinned = tmp_path / "pinned.json"
    pinned.write_text(json.dumps({"inputs": {"move": {"experiments": ["move-fp"], "retained": []}}}), encoding="utf-8")

    unreadable, none = script.summarize(tmp_path, ["move-fp"], pinned), script.summarize(tmp_path, ["move-fp"])

    assert "* `pinned.json`: not pinned findings" in unreadable
    assert "pinned ones\n\nNot compared: unreadable." in unreadable
    assert "pinned ones\n\nNot compared: none given." in none
    assert _rows(none)["`move-fp`"][-1] == "yes"
    assert _rows(unreadable)["`move-fp`"][-1] == "yes, inputs not compared", "given, so a plain yes would overclaim"


def test_summarize_reads_the_pinned_findings_it_is_given(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _two_stage(tmp_path, "move-fp", ([M], [M]), ({1: M}, {1: M}))

    assert (
        script.main(["summarize", str(tmp_path), "--pinned", str(INPUTS / "expected.json"), "--names", "move-fp"]) == 0
    )

    assert (
        "* `move-fp` drifted, retained: CLS001 0 hosted, 3 pinned; GOV004 0 hosted, 1 pinned" in capsys.readouterr().out
    )
