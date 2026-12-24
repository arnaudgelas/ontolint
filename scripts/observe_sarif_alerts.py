"""The alert bookkeeping of ``.github/workflows/observe-sarif-fingerprints.yml`` (issues #149, #297).

The workflow uploads SARIF reports to code scanning and asks what GitHub did with them.  The reading is done here,
not in shell, so that it is tested on the shape of the API's answers.

    check-clean SNAPSHOT            exit 1, and say how to start over, when the ref already holds an alert of the run
    snapshot --name N [--stage S]   write the alerts of the ref and the analyses of the experiment's categories, to
             [--sarif-id ID]        ``N-S.json``; with the upload step's ``sarif-id`` and outcome, also the analysis of
             [--upload-outcome O]   that upload and nothing else (#376); with ``--with-instances``, also the instances
             [--with-instances]     of each open alert, which only ``check-clean`` reads
    watermark --name N              write ``N-watermark.json``: the highest alert number the ref and the default
                                    branch list, read just before an experiment's second upload (#402)
    summarize DIR --names N ...     print the Markdown table of what each experiment did to its alerts, its hosted
              [--pinned FILE]       reports compared with the findings ``FILE`` pins for them (#402)

An alert belongs to a ref, a rule and a location; the same result uploaded to two categories is one alert with two
*instances*.  A category's "alerts" are therefore the alerts that have an instance in it, read from the instances, and
not those whose most recent instance is in it (which is how run 46123087281 was first read).  Experiments that must
not share alerts upload different paths.

A count of kept alert numbers does not say that the same finding kept its number: with ``primaryLocationLineHash`` a
sibling that ranks first takes over the value another finding had (#289, #368).  Each alert of an upload is therefore
recorded with its rule, message and start line, and the table counts the kept numbers that now hold another finding.
It also reads the analyses of each category, so that an upload code scanning rejected or truncated is seen.

The analysis of an upload is the one whose ``sarif_id`` is the id the upload step returned, never the latest of its
category: an earlier run on the ref, or a cleanup upload, can be newer than a processing that failed (#376).  Each
upload therefore has one state (:data:`STATES`), and only a *complete* upload feeds the alert columns of the table.

The alerts of an upload are read from that analysis too: its SARIF, as code scanning serves it, names the alert of each
result (``github/alertNumber``).  The alert and instance lists are the ref's, read by separate calls that carry no
upload id, so an instance there can be an older upload's at the same commit; they stay in the snapshot as context (what
is open on the ref, what was fixed), never as the finding behind a number of the upload (#376).

The instances cost one request per open alert, and the ref gathers alerts as the run goes on: run 51367090830 had made
4,579 such requests when its token's rate limit refused every call, half an hour in, with its second uploads still to
come and more alerts open before each.  Only the snapshot ``check-clean`` reads is therefore taken with them; every
other snapshot keeps each open alert's most recent instance, which the alert list returns at no cost, and says it did
not read the rest.  A reading that needs the instances of such a snapshot fails rather than finding none
(:func:`instances`).

Alert numbers are taken to belong to the repository, not to the ref, and to be handed out in increasing order (the
premise of #402; the REST docs say neither, so a hosted run checks it, #401); the lists the snapshots read are the
ref's.  A number on none of them after the first upload is therefore not new by that alone: it may have
been opened and fixed since by another job, or belong to an alert of another ref.  Just before a second upload the
workflow records the highest number the ref and the default branch list (:func:`watermark`, two requests); an added
finding is on a *new* number only above it (#402).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

PREFIX = "ontolint-observe-"
SHOWN = 10  # alert numbers named in the refusal; the rest are counted
PAGE = 100  # the most items the API returns in one page
TOOL = "ontolint"
Gh = Callable[[Sequence[str]], str]
Alert = dict[str, Any]
COMPLETE = "complete"
LOOKUP_FAILED = "lookup failed"
UNREADABLE = "unreadable"
STATES = (
    "missing",
    UNREADABLE,
    "unbound",
    LOOKUP_FAILED,
    "not uploaded",
    "rejected",
    "no analysis found",
    "truncated",
    "mismatch",
    COMPLETE,
)
"""What a stage's upload came to, worst first.  *missing*: no snapshot was kept (the job did not get that far);
*unreadable*: its report or its snapshot was kept but is not what the table reads (cut short, or of another shape);
*unbound*: the snapshot names no upload (taken without ``--sarif-id``), or did not read the alerts of its analysis;
*lookup failed*: the upload step succeeded but reading what code scanning made of it did not (the snapshot keeps the
upload and the error, nothing else);
*not uploaded*: the upload step did not run; *rejected*: the step failed, or the analysis has an ``error``;
*no analysis found*: no analysis of the ref carries the upload's ``sarif_id``; *truncated*: code scanning kept fewer
results than the report holds, or warned; *mismatch*: it kept more than the report holds (another file); *complete*:
exactly the report's results."""
ONCE = frozenset({"plain", "pair", "line-plain", "line-fp"})
"""The experiments that upload once; every other one uploads twice, whatever files an early failure left behind."""


def category(name: str) -> str:
    """The code-scanning category the experiment ``name`` uploads to."""
    return f"{PREFIX}{name}"


def run_gh(argv: Sequence[str]) -> str:
    """Run ``gh`` (authenticated by ``GH_TOKEN`` on the runner) and return what it printed."""
    result = subprocess.run(list(argv), capture_output=True, text=True, check=False)  # noqa: S603
    if result.returncode != 0:
        raise RuntimeError(f"{' '.join(argv[:3])} failed: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout


def parse_pages(text: str) -> list[Any]:
    """The items of ``gh api --paginate`` output: one JSON array per page, concatenated."""
    decoder = json.JSONDecoder()
    items: list[Any] = []
    index = 0
    while index < len(text):
        if text[index].isspace():
            index += 1
            continue
        page, index = decoder.raw_decode(text, index)
        items.extend(page if isinstance(page, list) else [page])
    return items


def list_alerts(gh: Gh, repo: str, ref: str, state: str) -> list[Alert]:
    """The alerts of ``TOOL`` on ``ref`` in ``state`` (``open`` or ``fixed``)."""
    query = f"tool_name={TOOL}&ref={ref}&per_page=100&state={state}"
    return parse_pages(gh(["gh", "api", "--paginate", f"repos/{repo}/code-scanning/alerts?{query}"]))


def list_instances(gh: Gh, repo: str, ref: str, number: int) -> list[dict[str, Any]]:
    """The instances of one alert on ``ref``: one per category the alert was last seen in."""
    path = f"repos/{repo}/code-scanning/alerts/{number}/instances?ref={ref}&per_page=100"
    return parse_pages(gh(["gh", "api", "--paginate", path]))


def list_analyses(gh: Gh, repo: str, ref: str) -> list[dict[str, Any]]:
    """The analyses of ``TOOL`` on ``ref``: one per upload, with the results code scanning kept and its warning."""
    query = f"tool_name={TOOL}&ref={ref}&per_page=100"
    return parse_pages(gh(["gh", "api", "--paginate", f"repos/{repo}/code-scanning/analyses?{query}"]))


def analysis_alerts(gh: Gh, repo: str, analysis_id: int) -> list[dict[str, Any]]:
    """The results of one analysis as code scanning kept them, each with the number of its alert: the SARIF of the
    analysis carries ``github/alertNumber`` on each result (#376).  ``number`` is ``None`` for a result without one."""
    path = f"repos/{repo}/code-scanning/analyses/{analysis_id}"
    sarif = json.loads(gh(["gh", "api", "-H", "Accept: application/sarif+json", path]))
    found = []
    for run in sarif.get("runs", []):
        for result in run.get("results", []) or []:
            number = result.get("properties", {}).get("github/alertNumber")
            region = next(
                (loc.get("physicalLocation", {}).get("region", {}) for loc in result.get("locations", []) or []), {}
            )
            found.append(
                {
                    "number": number if isinstance(number, int) else None,
                    "rule": result.get("ruleId") or result.get("rule", {}).get("id", ""),
                    "message": result.get("message", {}).get("text", ""),
                    "start_line": region.get("startLine"),
                }
            )
    return found


def _highest(gh: Gh, repo: str, ref: str | None) -> int | None:
    """The highest number among the alerts of ``TOOL`` most recently created on ``ref`` (the default branch when
    ``None``), whatever their state: one request, one page, newest first.  Numbers grow with creation, so the first page
    holds the highest; a full page in another order cannot say so, and raises."""
    query = f"tool_name={TOOL}&per_page={PAGE}&sort=created&direction=desc" + ("" if ref is None else f"&ref={ref}")
    page = parse_pages(gh(["gh", "api", f"repos/{repo}/code-scanning/alerts?{query}"]))
    created = [a.get("created_at", "") for a in page]
    if len(page) >= PAGE and created != sorted(created, reverse=True):
        raise ValueError("the alerts are not listed newest first: the highest number is not on the first page")
    return max((a["number"] for a in page if isinstance(a.get("number"), int)), default=None)


def watermark(gh: Gh, repo: str, ref: str) -> dict[str, Any]:
    """The highest alert number known before an upload: the ref's (open, fixed or dismissed) and the default branch's.

    A number the upload hands out is above both.  One the ref's lists never showed but that is not above them was
    opened before the upload: fixed on the ref after the first snapshot by another job, or an alert of another ref
    (#402).  Two requests, whatever the ref holds."""
    on_ref, listed = _highest(gh, repo, ref), _highest(gh, repo, None)
    return {
        "ref_highest": on_ref,
        "default_branch_highest": listed,
        "highest": max((n for n in (on_ref, listed) if n is not None), default=0),
    }


def _instance(i: Mapping[str, Any]) -> dict[str, Any]:
    """What an instance says about the finding behind its alert: where it is, what its message says, and the commit it
    was seen on (provenance only: the instances name no upload)."""
    location = i.get("location", {})
    return {
        "category": i.get("category", ""),
        "state": i.get("state", ""),
        "commit_sha": i.get("commit_sha", ""),
        "path": location.get("path", ""),
        "start_line": location.get("start_line"),
        "message": i.get("message", {}).get("text", ""),
    }


def _open_alert(gh: Gh, repo: str, ref: str, alert: Mapping[str, Any], with_instances: bool) -> dict[str, Any]:
    """An open alert as a snapshot keeps it: its number, its rule and its most recent instance, and, when asked for, all
    its instances (one request each)."""
    kept = {
        "number": alert["number"],
        "rule": alert.get("rule", {}).get("id", ""),
        "latest": _instance(alert.get("most_recent_instance", {})),
    }
    if with_instances:
        kept["instances"] = [_instance(i) for i in list_instances(gh, repo, ref, alert["number"])]
    return kept


class InstancesNotReadError(ValueError):
    """A reading asked for the instances of a snapshot that was taken without them."""


def instances(snap: Mapping[str, Any], alert: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The instances of ``alert``, an open alert of ``snap``.  Raises when ``snap`` was taken without them: an empty
    list there would read as an alert in no category, and a clean start or a count would be read from nothing."""
    if not snap.get("instances_read", True):
        raise InstancesNotReadError("this snapshot was taken without the instances of its alerts (--with-instances)")
    return list(alert["instances"])


def _analysis(analysis: Mapping[str, Any]) -> dict[str, Any]:
    """What the table reads of one analysis: when, of which upload, how many results code scanning kept, and why not."""
    return {
        "id": analysis.get("id"),
        "category": analysis.get("category", ""),
        "commit_sha": analysis.get("commit_sha", ""),
        "created_at": analysis.get("created_at", ""),
        "sarif_id": analysis.get("sarif_id", ""),
        "results_count": analysis.get("results_count"),
        "warning": analysis.get("warning", "") or "",
        "error": analysis.get("error", "") or "",
    }


def snapshot(
    gh: Gh, repo: str, ref: str, upload: Mapping[str, str] | None = None, *, with_instances: bool
) -> dict[str, Any]:
    """What the ref holds now: the open alerts (with their instances when ``with_instances``), the fixed ones, and the
    latest analysis of each category of the experiment.

    ``upload`` is the upload this snapshot follows (``category``, ``sarif_id`` and the step's ``outcome``).  Its
    analyses are those of that category whose ``sarif_id`` is the upload's: the latest of the category may be another
    upload's (#376), so it is kept for context only.  The results of the latest of its own analyses, each with its alert
    number, are its ``alerts``: what the table counts."""
    open_alerts = list_alerts(gh, repo, ref, "open")
    analyses = [_analysis(a) for a in list_analyses(gh, repo, ref)]
    latest: dict[str, dict[str, Any]] = {}
    for analysis in analyses:
        name, when = analysis["category"], analysis["created_at"]
        if name.startswith(PREFIX) and (name not in latest or when > latest[name]["created_at"]):
            latest[name] = analysis
    bound: dict[str, Any] = {}
    if upload is not None:
        sarif_id = upload.get("sarif_id", "")
        wanted = upload.get("category")
        own = [a for a in analyses if sarif_id and a["sarif_id"] == sarif_id and a["category"] == wanted]
        bound = {
            "upload": {
                "category": upload.get("category", ""),
                "sarif_id": sarif_id,
                "outcome": upload.get("outcome", ""),
                "analyses": own,
            }
        }
        latest_own = max(own, key=lambda a: a.get("created_at", ""), default=None)
        if latest_own is not None and isinstance(latest_own.get("id"), int):
            bound["upload"]["alerts"] = analysis_alerts(gh, repo, latest_own["id"])
    return bound | {
        "instances_read": with_instances,
        "open": [_open_alert(gh, repo, ref, a, with_instances) for a in open_alerts],
        "fixed": [
            {"number": a["number"], "category": a.get("most_recent_instance", {}).get("category", "")}
            for a in list_alerts(gh, repo, ref, "fixed")
        ],
        "analyses": [latest[name] for name in sorted(latest)],
    }


def _open_in(instance: Mapping[str, Any], wanted: str) -> bool:
    """Whether ``instance`` is open in the category ``wanted``: an alert can hold a fixed instance in another
    category, which does not put it there (#376).  A snapshot taken before the state was kept has none."""
    return instance["category"] == wanted and instance.get("state", "open") in {"open", ""}


def bound_alerts(snap: Mapping[str, Any], name: str) -> list[dict[str, Any]] | None:
    """The results of the upload ``snap`` follows, with their alert numbers, when that upload went to the category of
    ``name`` and its analysis was read; ``None`` otherwise (#376)."""
    upload = snap.get("upload")
    if not upload or upload.get("category") != category(name) or "alerts" not in upload:
        return None
    return list(upload["alerts"])


def in_category(snap: Mapping[str, Any], name: str) -> set[int]:
    """The numbers of the alerts in the category of ``name``: those the upload's own analysis names when ``snap``
    follows an upload to it, otherwise those of the ref's open alerts that have an instance open there."""
    bound = bound_alerts(snap, name)
    if bound is not None:
        return {r["number"] for r in bound if r["number"] is not None}
    wanted = category(name)
    return {a["number"] for a in snap["open"] if any(_open_in(i, wanted) for i in instances(snap, a))}


def findings_in_category(snap: Mapping[str, Any], name: str) -> dict[int, tuple[str, str]]:
    """The finding behind each alert in the category of ``name``: its rule and message, read from the upload's own
    analysis when ``snap`` follows an upload to it (:func:`in_category`)."""
    bound = bound_alerts(snap, name)
    if bound is not None:
        return {r["number"]: (r["rule"], r["message"]) for r in bound if r["number"] is not None}
    wanted = category(name)
    return {
        a["number"]: (a.get("rule", ""), i.get("message", ""))
        for a in snap["open"]
        for i in instances(snap, a)
        if _open_in(i, wanted)
    }


def reassigned(one: Mapping[str, Any], two: Mapping[str, Any], name: str) -> list[tuple[int, str, str]]:
    """The alert numbers of the category of ``name`` in both uploads that hold another finding after the second:
    ``(number, message before, message after)``.  A kept number is not evidence that its finding kept it."""
    before, after = findings_in_category(one, name), findings_in_category(two, name)
    return [(n, before[n][1], after[n][1]) for n in sorted(before.keys() & after.keys()) if before[n] != after[n]]


def accepted(snap: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The analysis of the upload ``snap`` follows (the latest, should code scanning list two), ``None`` without one."""
    upload = None if snap is None else snap.get("upload")
    found = [] if upload is None else upload.get("analyses", [])
    return max(found, key=lambda a: a.get("created_at", ""), default=None)


def _step_state(upload: Mapping[str, Any]) -> str | None:
    """The state the upload step alone decides, ``None`` when it uploaded and code scanning's analysis decides."""
    outcome = upload.get("outcome", "")
    if outcome in {"skipped", "cancelled"} or (not outcome and not upload.get("sarif_id")):
        return "not uploaded"
    return "rejected" if outcome == "failure" else None


def _analysis_state(analysis: Mapping[str, Any] | None, results: int) -> str:
    """The state code scanning's analysis of an upload of ``results`` results decides."""
    if analysis is None:
        return "no analysis found"
    if analysis.get("error"):
        return "rejected"
    count = analysis.get("results_count")
    if not isinstance(count, int) or count < results or analysis.get("warning"):
        return "truncated"
    return "mismatch" if count > results else COMPLETE


def upload_state(snap: Mapping[str, Any] | None, results: int | None) -> str:
    """What the upload ``snap`` follows came to (:data:`STATES`), for a report of ``results`` results."""
    if snap is None:
        return "missing"
    upload = snap.get("upload")
    if upload is None:
        return "missing" if results is None else "unbound"
    # The step's own verdict stands without the report: a rejected upload is not "missing" because its file was lost.
    state = _step_state(upload)
    if state is not None:
        return state
    if snap.get("lookup_error"):
        return LOOKUP_FAILED
    if results is None:
        return "missing"
    state = _analysis_state(accepted(snap), results)
    # A complete analysis whose alerts were not read leaves the numbers to the ref-wide lists, which name no upload.
    return "unbound" if state == COMPLETE and "alerts" not in upload else state


def of_the_experiment(snap: Mapping[str, Any]) -> dict[int, list[str]]:
    """The open alerts that have an instance in any category of the experiment, with those categories.

    Whatever the instance's state, unlike :func:`in_category`: an alert open on the ref with a fixed instance in a
    category of the experiment comes back under its number when that category is uploaded again, and is in no list the
    table could tell it from a new alert by, so it refuses the start too (#376)."""
    found: dict[int, list[str]] = {}
    for alert in snap["open"]:
        names = sorted({i["category"] for i in instances(snap, alert) if i["category"].startswith(PREFIX)})
        if names:
            found[alert["number"]] = names
    return found


def check_clean(snap: Mapping[str, Any]) -> list[str]:
    """The reasons the ref is not a clean start (no line when it is).  Fixed alerts are reported, not refused."""
    if snap.get("lookup_error"):
        return [f"The alerts of the ref could not be read: {snap['lookup_error']}"]
    if not snap.get("instances_read", True):
        return ["The snapshot was taken without the instances of its alerts: take it with --with-instances."]
    held = of_the_experiment(snap)
    if not held:
        return []
    categories = sorted({c for names in held.values() for c in names})
    numbers = sorted(held)
    shown = ", ".join(map(str, numbers[:SHOWN])) + (f" and {len(numbers) - SHOWN} more" if len(numbers) > SHOWN else "")
    return [
        f"{len(numbers)} alert(s) of this ref are open in the categories of the experiment ({', '.join(categories)}): "
        f"{shown}.",
        "Their numbers and instances would be read as this run's: a reading that starts from alerts says nothing about "
        "what one upload does (#297).",
        "Run the workflow from a new throwaway branch, or close them first by uploading an empty SARIF report "
        "(runs[0].results: []) once per category above (docs/sarif-fingerprints-observation.md).",
    ]


def _pair(first: object, second: object) -> str:
    """One cell for the two uploads of an experiment: ``a / b``, or ``a`` alone when it uploads once."""
    if second is not None:
        return f"{'' if first is None else first} / {second}"
    return "" if first is None else str(first)


def _snapshot_file(directory: Path, name: str) -> Path:
    """A snapshot is at the root of the directory, or under ``snapshots/``: an artifact that holds a report and a
    snapshot keeps the common ancestor of both, so ``download-artifact`` puts the snapshot there (#376)."""
    flat = directory / name
    return flat if flat.is_file() or not (directory / "snapshots" / name).is_file() else directory / "snapshots" / name


class UnreadableError(ValueError):
    """A kept file that is not what the table reads: its stage is *unreadable*, the table goes on (#376)."""


def _load(path: Path) -> Any:
    """The JSON of ``path``, ``None`` when the job that writes it did not get that far (#376)."""
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as error:
        raise UnreadableError(f"not JSON ({error})") from error


def _all_dicts(items: object) -> bool:
    return isinstance(items, list) and all(isinstance(item, dict) for item in items)


def _results(path: Path) -> list[dict[str, Any]] | None:
    """The results of the SARIF report ``path``, ``None`` when it was not kept."""
    report = _load(path)
    if report is None:
        return None
    runs = report.get("runs") if isinstance(report, dict) else None
    if not runs or not _all_dicts(runs) or not all(_all_dicts(run.get("results")) for run in runs):
        raise UnreadableError("not a SARIF report: no runs[], or a run without a results[] list")
    return [r for run in runs for r in run["results"]]


def _snapshot(path: Path) -> dict[str, Any] | None:
    """The snapshot ``path``, ``None`` when it was not kept."""
    snap = _load(path)
    if snap is None:
        return None
    upload = snap.get("upload") if isinstance(snap, dict) else None
    if (
        not isinstance(snap, dict)
        or not _all_dicts(snap.get("open"))
        or not _all_dicts(snap.get("fixed"))
        or not all(
            isinstance(a.get("number"), int)
            and (not snap.get("instances_read", True) or _all_dicts(a.get("instances")))
            for a in snap["open"]
        )
        or (upload is not None and (not isinstance(upload, dict) or not _all_dicts(upload.get("analyses", []))))
        or (upload is not None and "alerts" in upload and not _all_dicts(upload["alerts"]))
    ):
        raise UnreadableError("not a snapshot: no open[] of numbered alerts with instances[], or no fixed[]")
    return snap


def _read(read: Callable[[Path], Any], path: Path, problems: list[str]) -> tuple[Any, bool]:
    """What ``read`` makes of ``path``, whether it was unreadable (then ``None``, the reason in ``problems``)."""
    try:
        return read(path), False
    except UnreadableError as error:
        problems.append(f"* `{path.name}`: {error}")
        return None, True


def _without_region(results: Iterable[dict[str, Any]]) -> int:
    return sum(
        1 for r in results if not any(loc.get("physicalLocation", {}).get("region") for loc in r.get("locations", []))
    )


def _count(analysis: Mapping[str, Any] | None) -> int | None:
    count = None if analysis is None else analysis.get("results_count")
    return count if isinstance(count, int) else None


def _short(text: str, width: int = 90) -> str:
    one_line = " ".join(text.split()).replace("|", "\\|")
    return one_line if len(one_line) <= width else one_line[: width - 3] + "..."


def _size(results: list[dict[str, Any]] | None, bad: bool = False) -> int | str:
    if results is None:
        return UNREADABLE if bad else "missing"
    return len(results)


def _regionless(results: list[dict[str, Any]] | None, bad: bool = False) -> int | str:
    if results is None:
        return UNREADABLE if bad else "missing"
    return _without_region(results)


Key = tuple[str, str]
"""A finding as code scanning shows it: its rule and its message."""
SHOWN_CHECKS = 5  # an experiment with this many expected findings or fewer lists each; a larger one only its misses


def _keys(results: Iterable[Mapping[str, Any]]) -> Counter[Key]:
    return Counter((r.get("ruleId", ""), r.get("message", {}).get("text", "")) for r in results)


def expected(first: Sequence[Mapping[str, Any]], second: Sequence[Mapping[str, Any]]) -> dict[str, list[Key]] | None:
    """The findings a two-stage experiment is expected to retain, remove and add, read from its two reports (#377).

    ``None`` when a report holds two results with one rule and one message: the alerts compare findings by rule and
    message, so those two cannot be told apart and the experiment is *ambiguous*."""
    one, two = _keys(first), _keys(second)
    if any(n > 1 for n in (*one.values(), *two.values())):
        return None
    return {
        "retained": sorted(one.keys() & two.keys()),
        "removed": sorted(one.keys() - two.keys()),
        "added": sorted(two.keys() - one.keys()),
    }


def _inverse(alerts: Mapping[int, Key]) -> dict[Key, int] | None:
    """The alert number of each finding, ``None`` when two alerts hold one finding (they cannot be told apart)."""
    if len(set(alerts.values())) != len(alerts):
        return None
    return {finding: number for number, finding in alerts.items()}


class _Stages:
    """What the two snapshots of a two-stage experiment say about its alerts, built once (#377).

    The findings behind the numbers are those of each upload's own analysis (:func:`findings_in_category`); the ref-wide
    lists of the first snapshot say what a number was before the second upload: open outside the category, or fixed.
    ``highest`` is the highest alert number recorded just before the second upload (:func:`watermark`), ``None`` when
    none was: a number above it is new to the repository, not only to the ref's lists (#402)."""

    def __init__(
        self, name: str, snaps: tuple[Mapping[str, Any], Mapping[str, Any]], highest: int | None = None
    ) -> None:
        one, two = snaps
        self.highest = highest
        self.before, self.after = findings_in_category(one, name), findings_in_category(two, name)
        self.held = (_per_alert(one, name), _per_alert(two, name))
        self.old, self.new = _inverse(self.before), _inverse(self.after)
        self.open_before = {a["number"] for a in one["open"]}
        self.fixed_before = {a["number"] for a in one.get("fixed", [])}
        self.open_on_ref = {a["number"] for a in two["open"]}


def _per_alert(snap: Mapping[str, Any], name: str) -> dict[int, list[Key]]:
    """Every finding in the category of ``name`` under each alert number (``findings_in_category`` keeps one)."""
    bound = bound_alerts(snap, name)
    found: dict[int, list[Key]] = {}
    if bound is not None:
        for r in bound:
            if r["number"] is not None:
                found.setdefault(r["number"], []).append((r["rule"], r["message"]))
        return found
    wanted = category(name)
    return {
        a["number"]: held
        for a in snap["open"]
        if (held := [(a.get("rule", ""), i.get("message", "")) for i in instances(snap, a) if _open_in(i, wanted)])
    }


def _quoted(finding: Key) -> str:
    return f'{finding[0]} "{_short(finding[1], 50)}"'


STAGES = ("first", "second")


def ambiguity(reports: Sequence[Sequence[Mapping[str, Any]]], stages: _Stages) -> list[str]:
    """Why the findings of a two-stage experiment cannot be matched to its alerts one to one, each reason named; empty
    when they can.  A row with a reason is *ambiguous*: neither its *Other finding* nor its *As expected* is read."""
    reasons = []
    for stage, report, held in zip(STAGES, reports, stages.held, strict=True):
        reasons += [
            f"the {stage} report holds {_quoted(key)} {n} times" for key, n in sorted(_keys(report).items()) if n > 1
        ]
        reasons += [
            f"alert #{n} holds {len(found)} results after the {stage} upload ({'; '.join(map(_quoted, found))})"
            for n, found in sorted(held.items())
            if len(found) > 1
        ]
        numbers: dict[Key, list[int]] = {}
        for n, found in sorted(held.items()):
            for key in set(found):
                numbers.setdefault(key, []).append(n)
        reasons += [
            f"alerts {', '.join(f'#{n}' for n in ns)} hold {_quoted(key)} after the {stage} upload"
            for key, ns in sorted(numbers.items())
            if len(ns) > 1
        ]
    return reasons


UNCONFIRMED = "unconfirmed"


def _history(number: int, stages: _Stages) -> tuple[str, str]:
    """What ``number`` was before the second upload: ``(outcome, how it reads)``.  Only *new* is a number the second
    upload allocated: above the highest number recorded just before it.  The others carry an existing alert's history;
    *unconfirmed* is a number on none of the ref's lists when no highest number was recorded (#402)."""
    if number in stages.before:
        return "held", f"#{number}, which held {_short(stages.before[number][1], 50)}"
    if number in stages.open_before:
        return "open elsewhere", f"#{number}, open on the ref outside the category after the first upload"
    if number in stages.fixed_before:
        return "reopened", f"#{number}, reopened (fixed on the ref after the first upload)"
    if stages.highest is None:
        return UNCONFIRMED, f"#{number}, on none of the ref's lists, and no highest number recorded before the upload"
    if number <= stages.highest:
        return "existing", (
            f"#{number}, not above #{stages.highest}, the highest number before the second upload: an alert fixed on "
            "the ref since the first upload, or one of another ref"
        )
    return "new", f"new #{number}"


def _now(number: int, stages: _Stages) -> str:
    if number in stages.after:
        return f"#{number} still open, now {_short(stages.after[number][1], 50)}"
    if number in stages.open_on_ref:
        return f"#{number} left the category and is still open on the ref"
    return f"#{number} no longer open"


def _retained(old: int | None, new: int | None, stages: _Stages) -> tuple[bool, str]:
    """A finding in both reports: *kept* when its number is, else *replaced* (its old number fixed, another for it) or
    *reassigned* (its old number still holds another finding of the category)."""
    if old is None or new is None:
        return False, f"alert #{old or '-'} after the first upload, #{new or '-'} after the second"
    if old == new:
        return True, f"kept #{old}"
    outcome = "reassigned" if old in stages.after else "replaced"
    return False, f"{outcome}: was #{old} ({_now(old, stages)}), now {_history(new, stages)[1]}"


def _removed(old: int | None, stages: _Stages) -> tuple[bool, str]:
    if old is None:
        return False, "had no alert"
    return old not in stages.open_on_ref, _now(old, stages)


def _added(new: int | None, stages: _Stages) -> tuple[bool | None, str]:
    """A finding only in the second report: as expected only on a *new* number.  A number held in the category, open
    elsewhere on the ref, fixed there before, or not above the highest number before the upload carries another alert's
    history into this finding (#377, #402); without that highest number, one on none of the lists is not confirmed."""
    if new is None:
        return False, "has no alert"
    outcome, how = _history(new, stages)
    if outcome == "new":
        return True, how
    return None if outcome == UNCONFIRMED else False, f"{outcome}: {how}"


def _check(kind: str, finding: Key, stages: _Stages) -> tuple[bool | None, str]:
    """Whether the alert behind ``finding`` did what its ``kind`` expects (``None``: not confirmed), and what it did."""
    old, new = (stages.old or {}).get(finding), (stages.new or {}).get(finding)
    if kind == "retained":
        return _retained(old, new, stages)
    return _removed(old, stages) if kind == "removed" else _added(new, stages)


def _unexpected(stages: _Stages, reports: Sequence[Sequence[Mapping[str, Any]]]) -> list[tuple[str, str]]:
    """The alerts of the category that hold a finding no report has: ``(what, how it reads)``."""
    found = []
    for stage, held, report in zip(STAGES, (stages.before, stages.after), reports, strict=True):
        wanted = set(_keys(report))
        found += [
            (f"unexpected in the {stage} upload", f"#{n} holds {rule} {_short(message, 50)}")
            for n, (rule, message) in sorted(held.items())
            if (rule, message) not in wanted
        ]
    return found


def _line(name: str, kind: str, finding: Key, ok: bool | None, what: str) -> str:
    subject = f' {finding[0]} "{_short(finding[1], 60)}"' if finding[0] else ""
    verdict = "" if ok else " (not confirmed)" if ok is None else " (not as expected)"
    return f"* `{name}` {kind}{subject}: {what}{verdict}"


def _against_expected(
    name: str, reports: tuple[list[dict[str, Any]], list[dict[str, Any]]], stages: _Stages
) -> tuple[str, list[str]]:
    """The *As expected* cell of a two-stage experiment whose uploads are complete, and the lines that explain it."""
    expect = expected(*reports)
    reasons = ambiguity(reports, stages)
    if expect is None or stages.old is None or stages.new is None or reasons:
        return "ambiguous", [f"* `{name}` ambiguous, not compared: {reason}" for reason in reasons]
    checks: list[tuple[str, Key, bool | None, str]] = [
        (kind, finding, *_check(kind, finding, stages)) for kind, found in expect.items() for finding in found
    ]
    checks += [(what, ("", ""), False, how) for what, how in _unexpected(stages, reports)]
    misses = [c for c in checks if c[2] is False]
    unsure = [c for c in checks if c[2] is None]
    shown = checks if len(checks) <= SHOWN_CHECKS else [c for c in checks if not c[2]]
    lines = [_line(name, *check) for check in shown]
    if misses:
        return f"no ({len(misses)} of {len(checks)})", lines
    return ("yes" if not unsure else f"{UNCONFIRMED} ({len(unsure)} of {len(checks)})"), lines


def _finding_cells(
    name: str, snaps: tuple[Mapping[str, Any], Mapping[str, Any]], reports: tuple[Any, Any], highest: int | None
) -> tuple[str, str, list[str], list[str]]:
    """The *Other finding* and *As expected* cells of a two-stage experiment whose uploads are complete, with the
    lines that list its reassigned numbers and explain its verdict."""
    stages = _Stages(name, snaps, highest)
    first, second = reports
    if ambiguity((first or [], second or []), stages):
        # The numbers are the analyses' own; which finding each holds is not, so no figure is read from it (#377).
        other, moved = "ambiguous", []
    else:
        found = reassigned(*snaps, name)
        other, moved = str(len(found)), [f"* `{name}` #{n}: {_short(b)} → {_short(a)}" for n, b, a in found]
    if first is None or second is None:
        return other, "", moved, []
    verdict, explained = _against_expected(name, (first, second), stages)
    return other, verdict, moved, explained


KINDS = ("retained", "removed", "added")
Pins = dict[str, dict[str, Counter[str]]]
"""The rules each two-stage experiment is expected to retain, remove and add, counted, by experiment."""


def _pins(path: Path) -> Pins | None:
    """The findings ``path`` pins for each two-stage experiment, by rule (#402); ``None`` when it was not kept."""
    data = _load(path)
    if data is None:
        return None
    inputs = data.get("inputs") if isinstance(data, dict) else None
    pins: Pins = {}
    for pin in inputs.values() if isinstance(inputs, dict) else [None]:
        names = pin.get("experiments") if isinstance(pin, dict) else None
        counts = [pin.get(kind) for kind in KINDS] if isinstance(pin, dict) else [None]
        if (
            not isinstance(names, list)
            or not all(isinstance(n, str) for n in names)
            or not all(
                isinstance(c, dict) and all(isinstance(k, str) and isinstance(v, int) for k, v in c.items())
                for c in counts
            )
        ):
            raise UnreadableError(
                "not pinned findings: no inputs{} of experiments[] and retained, removed and added counts"
            )
        pins |= {n: {kind: Counter(c) for kind, c in zip(KINDS, counts, strict=True)} for n in names}
    return pins


def drift(reports: Sequence[Sequence[Mapping[str, Any]]], pin: Mapping[str, Counter[str]]) -> list[str] | None:
    """How the findings the two hosted reports retain, remove and add differ, rule by rule, from those ``pin`` names:
    empty when they do not, ``None`` when the reports cannot be compared (:func:`expected`)."""
    expect = expected(*reports)
    if expect is None:
        return None
    found = []
    for kind in KINDS:
        hosted, pinned = Counter(rule for rule, _ in expect[kind]), pin[kind]
        rules = sorted(hosted.keys() | pinned.keys())
        differ = [
            f"{rule} {hosted[rule]} hosted, {pinned[rule]} pinned" for rule in rules if hosted[rule] != pinned[rule]
        ]
        found += [f"{kind}: {'; '.join(differ)}"] if differ else []
    return found


def _against_pin(name: str, reports: tuple[Any, Any], pins: Pins | None) -> tuple[str, list[str]]:
    """What the *As expected* cell adds about the inputs of a two-stage experiment, and the lines that explain it."""
    if pins is None or reports[0] is None or reports[1] is None:
        return "", []
    if name not in pins:
        return "inputs not pinned", [f"* `{name}`: no findings are pinned for it"]
    found = drift(reports, pins[name])
    if found is None:
        return "inputs not compared", [f"* `{name}`: not compared, a report holds one rule and one message twice"]
    return ("inputs drifted" if found else ""), [f"* `{name}` drifted, {line}" for line in found]


def _watermark(path: Path) -> int | None:
    """The highest alert number recorded before a second upload (:func:`watermark`), ``None`` when it was not kept."""
    taken = _load(path)
    if taken is None:
        return None
    if not isinstance(taken, dict) or not isinstance(taken.get("highest"), int):
        raise UnreadableError("not a watermark: no highest number")
    return int(taken["highest"])


def summarize(directory: Path, names: Sequence[str], pinned: Path | None = None) -> str:
    """The Markdown table of the experiments ``names`` read from ``directory``.

    For each name: ``N-first.sarif`` and ``N-1.json`` (the snapshot after the first upload) and, when the experiment
    uploads twice, ``N-second.sarif`` and ``N-2.json``.  ``before.json`` is the snapshot taken before anything ran.
    A file that is not there (an upload failed and the jobs after it did not run) gives its experiment a row that says
    so, never a failure of the whole table (#376).  ``N-watermark.json`` is the highest alert number recorded just
    before the second upload, and ``pinned`` the findings each two-stage experiment is expected to retain, remove and
    add, which its hosted reports are compared with (#402).
    """
    problems: list[str] = []
    pins, pins_bad = _read(_pins, pinned, problems) if pinned is not None else (None, False)
    before, before_bad = _read(_snapshot, _snapshot_file(directory, "before.json"), problems)
    lines = [
        "## What code scanning did with the alerts",
        "",
        f"Alerts of the ref before the run: {'unreadable' if before_bad else 'not recorded'}."
        if before is None
        else f"Alerts of the ref before the run: {len(before['open'])} open (a run that found any in the categories of "
        f"the experiment was refused), {len(before['fixed'])} fixed (a fixed alert that returns reopens under its "
        "number).",
        "",
        "Each upload is read from its own analysis, the one with the `sarif_id` its upload step returned. "
        f"*Upload* is what it came to: {', '.join(f'*{state}*' for state in STATES)}; only a *complete* upload is "
        "counted in the alert columns. "
        "The alerts of an upload are those its own analysis names (`github/alertNumber` of each result), never the "
        "ref-wide lists, which name no upload. "
        "*Other finding* counts the kept numbers whose result holds another rule or message in the second upload's "
        "analysis than in the first's. "
        "*Kept by code scanning* is the `results_count` of the upload's analysis. "
        "*As expected* checks the alert behind each finding of a two-stage experiment against its two reports (rule "
        "and message): a retained finding keeps its number, a removed one is no longer open, an added one is on a "
        "new number, above the highest alert number recorded just before the second upload; *unconfirmed* when none "
        "was recorded and an added finding is on a number the ref's lists never showed; *ambiguous* when findings and "
        "alerts cannot be matched one to one (each reason is listed, and *Other finding* is not read either). "
        "*inputs drifted* marks a row whose hosted reports retain, remove or add other rules than the findings pinned "
        "for it, which the checkout's ontolint reports: the run linted with the release `pyproject.toml` names.",
        "",
        "| Experiment | Upload (1st / 2nd) | Results (1st / 2nd upload) | Kept by code scanning (1st / 2nd) "
        "| Without a region | Alerts in the category (1st / 2nd) | Kept | Other finding | New | No longer open "
        "| Open on the ref (1st / 2nd) | As expected |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    handed: list[str] = []
    behind: list[str] = []
    drifted: list[str] = []
    warnings: list[str] = []
    for name in names:
        first_sarif, first_bad = _read(_results, directory / f"{name}-first.sarif", problems)
        second_path, two_path = directory / f"{name}-second.sarif", _snapshot_file(directory, f"{name}-2.json")
        one, one_bad = _read(_snapshot, _snapshot_file(directory, f"{name}-1.json"), problems)
        twice = name not in ONCE or second_path.is_file() or two_path.is_file()
        two, two_bad = _read(_snapshot, two_path, problems) if twice else (None, False)
        second_sarif, second_bad = _read(_results, second_path, problems) if twice else (None, False)
        bad = [first_bad or one_bad, second_bad or two_bad]
        states = [UNREADABLE if bad[0] else upload_state(one, None if first_sarif is None else len(first_sarif))]
        if twice:
            states.append(
                UNREADABLE if bad[1] else upload_state(two, None if second_sarif is None else len(second_sarif))
            )
        complete = [state == COMPLETE for state in states]
        a1 = in_category(one, name) if one is not None and complete[0] else None
        a2 = in_category(two, name) if twice and two is not None and complete[1] else None
        kept = other = new = gone = verdict = ""
        if twice and a1 is not None and a2 is not None and one is not None and two is not None:
            highest, _ = _read(_watermark, _snapshot_file(directory, f"{name}-watermark.json"), problems)
            kept, new, gone = str(len(a1 & a2)), str(len(a2 - a1)), str(len(a1 - a2))
            other, verdict, moved, explained = _finding_cells(name, (one, two), (first_sarif, second_sarif), highest)
            handed += moved
            behind += explained
        elif twice:
            kept = other = new = gone = verdict = "not read"
        if twice:
            mark, lines_of_pin = _against_pin(name, (first_sarif, second_sarif), pins)
            verdict = ", ".join(cell for cell in (verdict, mark) if cell)
            drifted += lines_of_pin
        analyses = [accepted(one), accepted(two)]
        warnings += [
            f"* `{name}` (upload {k}): {_short(text)}"
            for k, analysis in enumerate(analyses, 1)
            if analysis
            for text in (analysis.get("error", ""), analysis.get("warning", ""))
            if text
        ]
        warnings += [
            f"* `{name}` (upload {k}): the lookup failed: {_short(snap['lookup_error'])}"
            for k, snap in enumerate((one, two), 1)
            if snap is not None and snap.get("lookup_error")
        ]
        alerts = ["not read" if a is None else len(a) for a in (a1, a2)]
        open_count = [None if snap is None else len(snap["open"]) for snap in (one, two)]
        lines.append(
            f"| `{name}` | {_pair(*states) if twice else states[0]} "
            f"| {_pair(_size(first_sarif, first_bad), _size(second_sarif, second_bad) if twice else None)} "
            f"| {_pair(_count(analyses[0]), _count(analyses[1]) if twice else None)} "
            f"| {_pair(_regionless(first_sarif, first_bad), _regionless(second_sarif, second_bad) if twice else None)} "
            f"| {_pair(alerts[0], alerts[1] if twice else None)} "
            f"| {kept} | {other} | {new} | {gone} "
            f"| {_pair(open_count[0], open_count[1] if twice else None)} | {verdict} |"
        )
    pinned_note = "As pinned." if pins is not None else f"Not compared: {'unreadable' if pins_bad else 'none given'}."
    sections = (
        ("Kept numbers that name another finding", handed, "None."),
        ("The alert behind each expected finding", behind, "None compared."),
        ("The hosted reports against the pinned findings", drifted, pinned_note),
        ("Upload errors and warnings", warnings, "None."),
        ("Unreadable evidence", problems, "None."),
    )
    for title, found, otherwise in sections:
        lines += ["", f"### {title}", "", *(found or [otherwise])]
    lines += ["", "How to read it: docs/sarif-fingerprints-observation.md.", ""]
    return "\n".join(lines)


def _repo_and_ref(env: Mapping[str, str]) -> tuple[str, str]:
    repo, ref = env.get("GITHUB_REPOSITORY", ""), env.get("GITHUB_REF", "")
    if not repo or not ref:
        raise SystemExit("GITHUB_REPOSITORY and GITHUB_REF must be set")
    return repo, ref


def _write_failed_lookup(target: Path, upload: Mapping[str, str], error: str) -> None:
    """A snapshot that holds the upload and why its evidence is missing (:data:`LOOKUP_FAILED`)."""
    held = {
        "upload": dict(upload) | {"analyses": []},
        "lookup_error": error,
        "instances_read": False,
        "open": [],
        "fixed": [],
        "analyses": [],
    }
    target.write_text(json.dumps(held, indent=1), encoding="utf-8")


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None, gh: Gh | None = None) -> int:
    """Entry point; returns the exit status."""
    environment = os.environ if env is None else env
    parser = argparse.ArgumentParser(description="The alert bookkeeping of the SARIF fingerprint observation (#297).")
    commands = parser.add_subparsers(dest="command", required=True)
    clean = commands.add_parser("check-clean")
    clean.add_argument("snapshot", type=Path)
    take = commands.add_parser("snapshot")
    take.add_argument("--name", required=True)
    take.add_argument("--stage", default="", help="1 or 2; none for the snapshot taken before the run")
    take.add_argument("--out", type=Path, default=Path("."))
    take.add_argument("--sarif-id", help="the sarif-id output of the upload step this snapshot follows")
    take.add_argument("--upload-outcome", default="", help="that step's outcome: success, failure, skipped, cancelled")
    take.add_argument(
        "--with-instances",
        action="store_true",
        help="also read the instances of each open alert, one request each: only for the snapshot check-clean reads",
    )
    mark = commands.add_parser("watermark")
    mark.add_argument("--name", required=True)
    mark.add_argument("--out", type=Path, default=Path("."))
    table = commands.add_parser("summarize")
    table.add_argument("directory", type=Path)
    table.add_argument("--names", nargs="+", required=True)
    table.add_argument("--pinned", type=Path, help="the findings each two-stage experiment is expected to change")
    args = parser.parse_args(argv)

    if args.command == "check-clean":
        reasons = check_clean(json.loads(args.snapshot.read_text(encoding="utf-8")))
        for reason in reasons:
            print(f"::error::{reason}" if environment.get("GITHUB_ACTIONS") == "true" else reason, file=sys.stderr)
        return 1 if reasons else 0
    if args.command == "snapshot":
        repo, ref = _repo_and_ref(environment)
        args.out.mkdir(parents=True, exist_ok=True)
        target = args.out / (f"{args.name}-{args.stage}.json" if args.stage else f"{args.name}.json")
        upload = (
            None
            if args.sarif_id is None
            else {"category": category(args.name), "sarif_id": args.sarif_id, "outcome": args.upload_outcome}
        )
        if upload is not None:
            # The upload is known before any call: should the lookup fail, the table still says what the upload step
            # did, and that its evidence could not be read (#376).
            _write_failed_lookup(target, upload, "the lookup did not finish")
        try:
            taken = snapshot(run_gh if gh is None else gh, repo, ref, upload, with_instances=args.with_instances)
        except Exception as error:
            if upload is None:
                raise
            _write_failed_lookup(target, upload, f"{type(error).__name__}: {error}")
            print(f"{target}: the lookup failed: {error}", file=sys.stderr)
            return 1
        target.write_text(json.dumps(taken, indent=1), encoding="utf-8")
        print(target)
        return 0
    if args.command == "watermark":
        repo, ref = _repo_and_ref(environment)
        args.out.mkdir(parents=True, exist_ok=True)
        target = args.out / f"{args.name}-watermark.json"
        target.write_text(json.dumps(watermark(run_gh if gh is None else gh, repo, ref), indent=1), encoding="utf-8")
        print(target)
        return 0
    print(summarize(args.directory, args.names, args.pinned))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
