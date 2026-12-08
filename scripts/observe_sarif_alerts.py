"""The alert bookkeeping of ``.github/workflows/observe-sarif-fingerprints.yml`` (issues #149, #297).

The workflow uploads SARIF reports to code scanning and asks what GitHub did with them.  The reading is done here,
not in shell, so that it is tested on the shape of the API's answers.

    check-clean SNAPSHOT            exit 1, and say how to start over, when the ref already holds an alert of the run
    snapshot --name N [--stage S]   write the alerts of the ref, the instances of each open one and the analyses of
             [--sarif-id ID]        the experiment's categories, to ``N-S.json``; with the upload step's ``sarif-id``
             [--upload-outcome O]   and outcome, also the analysis of that upload and nothing else (#376)
    summarize DIR --names N ...     print the Markdown table of what each experiment did to its alerts

An alert belongs to a ref, a rule and a location; the same result uploaded to two categories is one alert with two
*instances*.  A category's "alerts" are therefore the alerts that have an instance in it, read from the instances, and
not those whose most recent instance is in it (which is how run 46123087281 was first read).  Experiments that must
not share alerts upload different paths.

A count of kept alert numbers does not say that the same finding kept its number: with ``primaryLocationLineHash`` a
sibling that ranks first takes over the value another finding had (#289, #368).  Each instance is therefore recorded
with its rule, message and start line, and the table counts the kept numbers whose instance now holds another finding.
It also reads the analyses of each category, so that an upload code scanning rejected or truncated is seen.

The analysis of an upload is the one whose ``sarif_id`` is the id the upload step returned, never the latest of its
category: an earlier run on the ref, or a cleanup upload, can be newer than a processing that failed (#376).  Each
upload therefore has one state (:data:`STATES`), and only a *complete* upload feeds the alert columns of the table.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

PREFIX = "ontolint-observe-"
SHOWN = 10  # alert numbers named in the refusal; the rest are counted
TOOL = "ontolint"
Gh = Callable[[Sequence[str]], str]
Alert = dict[str, Any]
COMPLETE = "complete"
STATES = ("missing", "unbound", "not uploaded", "rejected", "no analysis found", "truncated", "mismatch", COMPLETE)
"""What a stage's upload came to, worst first.  *missing*: no snapshot was kept (the job did not get that far);
*unbound*: the snapshot names no upload (taken without ``--sarif-id``); *not uploaded*: the upload step did not run;
*rejected*: the step failed, or the analysis has an ``error``; *no analysis found*: no analysis of the ref carries the
upload's ``sarif_id``; *truncated*: code scanning kept fewer results than the report holds, or warned;
*mismatch*: it kept more than the report holds (another file); *complete*: exactly the report's results."""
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


def _instance(i: Mapping[str, Any]) -> dict[str, Any]:
    """What an instance says about the finding behind its alert: where it is and what its message says."""
    location = i.get("location", {})
    return {
        "category": i.get("category", ""),
        "state": i.get("state", ""),
        "path": location.get("path", ""),
        "start_line": location.get("start_line"),
        "message": i.get("message", {}).get("text", ""),
    }


def _analysis(analysis: Mapping[str, Any]) -> dict[str, Any]:
    """What the table reads of one analysis: when, of which upload, how many results code scanning kept, and why not."""
    return {
        "category": analysis.get("category", ""),
        "created_at": analysis.get("created_at", ""),
        "sarif_id": analysis.get("sarif_id", ""),
        "results_count": analysis.get("results_count"),
        "warning": analysis.get("warning", "") or "",
        "error": analysis.get("error", "") or "",
    }


def snapshot(gh: Gh, repo: str, ref: str, upload: Mapping[str, str] | None = None) -> dict[str, Any]:
    """What the ref holds now: the open alerts with their instances, the fixed ones, and the latest analysis of each
    category of the experiment.

    ``upload`` is the upload this snapshot follows (``category``, ``sarif_id`` and the step's ``outcome``).  Its
    analyses are those of that category whose ``sarif_id`` is the upload's: the latest of the category may be another
    upload's (#376), so it is kept for context only."""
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
        bound = {
            "upload": {
                "category": upload.get("category", ""),
                "sarif_id": sarif_id,
                "outcome": upload.get("outcome", ""),
                "analyses": [
                    a
                    for a in analyses
                    if sarif_id and a["sarif_id"] == sarif_id and a["category"] == upload.get("category")
                ],
            }
        }
    return bound | {
        "open": [
            {
                "number": a["number"],
                "rule": a.get("rule", {}).get("id", ""),
                "instances": [_instance(i) for i in list_instances(gh, repo, ref, a["number"])],
            }
            for a in open_alerts
        ],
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


def in_category(snap: Mapping[str, Any], name: str) -> set[int]:
    """The numbers of the open alerts that have an instance in the category of ``name``."""
    wanted = category(name)
    return {a["number"] for a in snap["open"] if any(_open_in(i, wanted) for i in a["instances"])}


def findings_in_category(snap: Mapping[str, Any], name: str) -> dict[int, tuple[str, str]]:
    """The finding behind each open alert in the category of ``name``: its rule and its instance's message there."""
    wanted = category(name)
    return {
        a["number"]: (a.get("rule", ""), i.get("message", ""))
        for a in snap["open"]
        for i in a["instances"]
        if _open_in(i, wanted)
    }


def reassigned(one: Mapping[str, Any], two: Mapping[str, Any], name: str) -> list[tuple[int, str, str]]:
    """The alert numbers of the category of ``name`` open after both uploads whose instance holds another finding after
    the second: ``(number, message before, message after)``.  A kept number is not evidence that its finding kept it."""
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
    return "missing" if results is None else _analysis_state(accepted(snap), results)


def of_the_experiment(snap: Mapping[str, Any]) -> dict[int, list[str]]:
    """The open alerts that have an instance in any category of the experiment, with those categories."""
    found: dict[int, list[str]] = {}
    for alert in snap["open"]:
        names = sorted({i["category"] for i in alert["instances"] if i["category"].startswith(PREFIX)})
        if names:
            found[alert["number"]] = names
    return found


def check_clean(snap: Mapping[str, Any]) -> list[str]:
    """The reasons the ref is not a clean start (no line when it is).  Fixed alerts are reported, not refused."""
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


def _load(path: Path) -> Any:
    """The JSON of ``path``, ``None`` when the job that writes it did not get that far (#376)."""
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _results(path: Path) -> list[dict[str, Any]] | None:
    report = _load(path)
    if report is None:
        return None
    return [r for run in report.get("runs", []) for r in run.get("results", [])]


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


def _size(results: list[dict[str, Any]] | None) -> int | str:
    return "missing" if results is None else len(results)


def _regionless(results: list[dict[str, Any]] | None) -> int | str:
    return "missing" if results is None else _without_region(results)


def summarize(directory: Path, names: Sequence[str]) -> str:
    """The Markdown table of the experiments ``names`` read from ``directory``.

    For each name: ``N-first.sarif`` and ``N-1.json`` (the snapshot after the first upload) and, when the experiment
    uploads twice, ``N-second.sarif`` and ``N-2.json``.  ``before.json`` is the snapshot taken before anything ran.
    A file that is not there (an upload failed and the jobs after it did not run) gives its experiment a row that says
    so, never a failure of the whole table (#376).
    """
    before = _load(_snapshot_file(directory, "before.json"))
    lines = [
        "## What code scanning did with the alerts",
        "",
        "Alerts of the ref before the run: not recorded."
        if before is None
        else f"Alerts of the ref before the run: {len(before['open'])} open (a run that found any in the categories of "
        f"the experiment was refused), {len(before['fixed'])} fixed (a fixed alert that returns reopens under its "
        "number).",
        "",
        "Each upload is read from its own analysis, the one with the `sarif_id` its upload step returned. "
        f"*Upload* is what it came to: {', '.join(f'*{state}*' for state in STATES)}; only a *complete* upload is "
        "counted in the alert columns. "
        "Alerts are counted by instance: an alert is in a category when one of its instances is. "
        "*Other finding* counts the kept numbers whose instance holds another rule or message after the second "
        "upload than after the first. "
        "*Kept by code scanning* is the `results_count` of the upload's analysis.",
        "",
        "| Experiment | Upload (1st / 2nd) | Results (1st / 2nd upload) | Kept by code scanning (1st / 2nd) "
        "| Without a region | Alerts in the category (1st / 2nd) | Kept | Other finding | New | No longer open "
        "| Open on the ref (1st / 2nd) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    handed: list[str] = []
    warnings: list[str] = []
    for name in names:
        first_sarif = _results(directory / f"{name}-first.sarif")
        second_path = directory / f"{name}-second.sarif"
        one = _load(_snapshot_file(directory, f"{name}-1.json"))
        two = _load(_snapshot_file(directory, f"{name}-2.json"))
        twice = name not in ONCE or second_path.is_file() or two is not None
        second_sarif = _results(second_path) if twice else None
        states = [upload_state(one, None if first_sarif is None else len(first_sarif))]
        if twice:
            states.append(upload_state(two, None if second_sarif is None else len(second_sarif)))
        complete = [state == COMPLETE for state in states]
        a1 = in_category(one, name) if one is not None and complete[0] else None
        a2 = in_category(two, name) if twice and two is not None and complete[1] else None
        kept = other = new = gone = ""
        if twice and a1 is not None and a2 is not None and one is not None and two is not None:
            moved = reassigned(one, two, name)
            kept, other, new, gone = str(len(a1 & a2)), str(len(moved)), str(len(a2 - a1)), str(len(a1 - a2))
            handed += [f"* `{name}` #{n}: {_short(b)} → {_short(a)}" for n, b, a in moved]
        elif twice:
            kept = other = new = gone = "not read"
        analyses = [accepted(one), accepted(two)]
        warnings += [
            f"* `{name}` (upload {k}): {_short(text)}"
            for k, analysis in enumerate(analyses, 1)
            if analysis
            for text in (analysis.get("error", ""), analysis.get("warning", ""))
            if text
        ]
        alerts = ["not read" if a is None else len(a) for a in (a1, a2)]
        open_count = [None if snap is None else len(snap["open"]) for snap in (one, two)]
        lines.append(
            f"| `{name}` | {_pair(*states) if twice else states[0]} "
            f"| {_pair(_size(first_sarif), _size(second_sarif) if twice else None)} "
            f"| {_pair(_count(analyses[0]), _count(analyses[1]) if twice else None)} "
            f"| {_pair(_regionless(first_sarif), _regionless(second_sarif) if twice else None)} "
            f"| {_pair(alerts[0], alerts[1] if twice else None)} "
            f"| {kept} | {other} | {new} | {gone} "
            f"| {_pair(open_count[0], open_count[1] if twice else None)} |"
        )
    lines += ["", "### Kept numbers that name another finding", ""]
    lines += handed or ["None."]
    lines += ["", "### Upload errors and warnings", ""]
    lines += warnings or ["None."]
    lines += ["", "How to read it: docs/sarif-fingerprints-observation.md.", ""]
    return "\n".join(lines)


def _repo_and_ref(env: Mapping[str, str]) -> tuple[str, str]:
    repo, ref = env.get("GITHUB_REPOSITORY", ""), env.get("GITHUB_REF", "")
    if not repo or not ref:
        raise SystemExit("GITHUB_REPOSITORY and GITHUB_REF must be set")
    return repo, ref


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
    table = commands.add_parser("summarize")
    table.add_argument("directory", type=Path)
    table.add_argument("--names", nargs="+", required=True)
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
        taken = snapshot(run_gh if gh is None else gh, repo, ref, upload)
        target.write_text(json.dumps(taken, indent=1), encoding="utf-8")
        print(target)
        return 0
    print(summarize(args.directory, args.names))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
