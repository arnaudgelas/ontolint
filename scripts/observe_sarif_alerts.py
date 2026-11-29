"""The alert bookkeeping of ``.github/workflows/observe-sarif-fingerprints.yml`` (issues #149, #297).

The workflow uploads SARIF reports to code scanning and asks what GitHub did with them.  The reading is done here,
not in shell, so that it is tested on the shape of the API's answers.

    check-clean SNAPSHOT            exit 1, and say how to start over, when the ref already holds an alert of the run
    snapshot --name N [--stage S]   write the alerts of the ref, and the instances of each open one, to ``N-S.json``
    summarize DIR --names N ...     print the Markdown table of what each experiment did to its alerts

An alert belongs to a ref, a rule and a location; the same result uploaded to two categories is one alert with two
*instances*.  A category's "alerts" are therefore the alerts that have an instance in it, read from the instances, and
not those whose most recent instance is in it (which is how run 46123087281 was first read).  Experiments that must
not share alerts upload different paths.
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


def snapshot(gh: Gh, repo: str, ref: str) -> dict[str, Any]:
    """What the ref holds now: the open alerts with their instances, and the fixed ones."""
    open_alerts = list_alerts(gh, repo, ref, "open")
    return {
        "open": [
            {
                "number": a["number"],
                "rule": a.get("rule", {}).get("id", ""),
                "instances": [
                    {"category": i.get("category", ""), "path": i.get("location", {}).get("path", "")}
                    for i in list_instances(gh, repo, ref, a["number"])
                ],
            }
            for a in open_alerts
        ],
        "fixed": [
            {"number": a["number"], "category": a.get("most_recent_instance", {}).get("category", "")}
            for a in list_alerts(gh, repo, ref, "fixed")
        ],
    }


def in_category(snap: Mapping[str, Any], name: str) -> set[int]:
    """The numbers of the open alerts that have an instance in the category of ``name``."""
    wanted = category(name)
    return {a["number"] for a in snap["open"] if any(i["category"] == wanted for i in a["instances"])}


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


def _pair(first: int | None, second: int | None) -> str:
    return f"{first} / {second}" if second is not None else ("" if first is None else str(first))


def _results(path: Path) -> list[dict[str, Any]]:
    return [r for run in json.loads(path.read_text(encoding="utf-8")).get("runs", []) for r in run.get("results", [])]


def _without_region(results: Iterable[dict[str, Any]]) -> int:
    return sum(
        1 for r in results if not any(loc.get("physicalLocation", {}).get("region") for loc in r.get("locations", []))
    )


def summarize(directory: Path, names: Sequence[str]) -> str:
    """The Markdown table of the experiments ``names`` read from ``directory``.

    For each name: ``N-first.sarif`` and ``N-1.json`` (the snapshot after the first upload) and, when the experiment
    uploads twice, ``N-second.sarif`` and ``N-2.json``.  ``before.json`` is the snapshot taken before anything ran.
    """
    before = json.loads((directory / "before.json").read_text(encoding="utf-8"))
    lines = [
        "## What code scanning did with the alerts",
        "",
        f"Alerts of the ref before the run: {len(before['open'])} open (a run that found any in the categories of the "
        f"experiment was refused), {len(before['fixed'])} fixed (a fixed alert that returns reopens under its number).",
        "",
        "Alerts are counted by instance: an alert is in a category when one of its instances is.",
        "",
        "| Experiment | Results (1st / 2nd upload) | Without a region | Alerts in the category (1st / 2nd) "
        "| Kept | New | No longer open | Open on the ref (1st / 2nd) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name in names:
        first_sarif = _results(directory / f"{name}-first.sarif")
        second_path = directory / f"{name}-second.sarif"
        second_sarif = _results(second_path) if second_path.is_file() else None
        one = json.loads((directory / f"{name}-1.json").read_text(encoding="utf-8"))
        two_path = directory / f"{name}-2.json"
        two = json.loads(two_path.read_text(encoding="utf-8")) if two_path.is_file() else None
        a1 = in_category(one, name)
        a2 = in_category(two, name) if two is not None else None
        kept = new = gone = ""
        if a2 is not None:
            kept, new, gone = str(len(a1 & a2)), str(len(a2 - a1)), str(len(a1 - a2))
        lines.append(
            f"| `{name}` | {_pair(len(first_sarif), None if second_sarif is None else len(second_sarif))} "
            f"| {_pair(_without_region(first_sarif), None if second_sarif is None else _without_region(second_sarif))} "
            f"| {_pair(len(a1), None if a2 is None else len(a2))} | {kept} | {new} | {gone} "
            f"| {_pair(len(one['open']), None if two is None else len(two['open']))} |"
        )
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
        target.write_text(json.dumps(snapshot(run_gh if gh is None else gh, repo, ref), indent=1), encoding="utf-8")
        print(target)
        return 0
    print(summarize(args.directory, args.names))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
