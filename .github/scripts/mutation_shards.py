"""The shards of the full mutation run: plan them, check each, and merge their reports (#356).

    mutation_shards.py plan             the matrix of the mutation job, written to $GITHUB_OUTPUT
    mutation_shards.py check SHARD DIR  what one shard left in DIR (mutation.log, coverage/gremlins/gremlins.json)
    mutation_shards.py merge DIR FILE   the artifacts of all the shards, below DIR, merged into the report FILE

The partition is ``.github/mutation-shards.toml``.  ``plan`` refuses one that does not hold each file of the mutation
scope exactly once, so that the scope never shrinks in silence.  A dispatch narrowed by ``paths`` is planned as one
job without a shard, which the policy step judges as before.

``check`` runs in the shard's own job, so that a shard without a usable report is red there and "Re-run failed jobs"
runs it again.  ``merge`` checks them all once more: the gate's minimums hold for the whole scope, so a union with a
hole is refused, whatever the gate mode.  Each artifact is named ``mutation-reports-SHARD-attempt-N``.  After a re-run
of some shards the others keep the artifact of an earlier attempt, so the latest attempt of each shard is read; this is
sound only when every shard job succeeded, since a shard run again that left no artifact would be read from its earlier
attempt.  Hence ``merge`` also refuses a ``SHARDS_RESULT`` (``needs.mutation.result``) other than ``success``.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tomllib
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from mutation_targets import configured_scope

PARTITION = Path(".github") / "mutation-shards.toml"
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
ARTIFACT = re.compile(rf"mutation-reports-({NAME.pattern})-attempt-([1-9][0-9]*)")
# What the step "Run mutation tests" appends to mutation.log; the last one counts, as tests can print lines like them.
TRAILER = re.compile(
    r"^mutation run: (\S*) attempt (\S*) commit (\S*)\nmutation scope: (.*)\nmutation command exit status: (\d+)$",
    re.MULTILINE,
)
RAN = ("0", "1")  # pytest's statuses of a run that went to its end: 2 and above, 124 and 128 + N did not
COUNTED = ("zapped", "survived", "timeout", "error", "pardoned")
Partition = Mapping[str, list[str]]


def partition(root: Path) -> dict[str, list[str]]:
    """Each shard's files, by the shard's name."""
    return dict(tomllib.loads((root / PARTITION).read_text(encoding="utf-8"))["shards"])


def scope_files(root: Path) -> set[str]:
    """Every Python file the configured mutation scope covers."""
    found: set[str] = set()
    for entry in configured_scope(root):
        path = root / entry
        files = path.rglob("*.py") if path.is_dir() else [path]
        found |= {file.relative_to(root).as_posix() for file in files}
    return found


def partition_problems(shards: Partition, scope: set[str]) -> list[str]:
    """Why ``shards`` is not a partition of ``scope``; empty when it is one."""
    found = [f"shard '{name}' is not named with a-z, 0-9 and single hyphens" for name in shards if not _named(name)]
    found += [f"shard '{name}' is empty" for name, files in shards.items() if not files]
    times = Counter(file for files in shards.values() for file in files)
    found += [f"{file} stands in the partition {n} times" for file, n in sorted(times.items()) if n > 1]
    found += [f"{file} is in the mutation scope and in no shard" for file in sorted(scope - set(times))]
    found += [f"{file} is in a shard and is no file of the mutation scope" for file in sorted(set(times) - scope)]
    return found


def _named(name: str) -> bool:
    return NAME.fullmatch(name) is not None


def plan(shards: Partition, *, narrowed: bool) -> str:
    """The outputs of the plan job: the matrix, and whether the run is sharded."""
    jobs = [{"shard": name, "paths": ",".join(files)} for name, files in shards.items()]
    if narrowed:
        jobs = [{"shard": "", "paths": ""}]
    return f"sharded={str(not narrowed).lower()}\nmatrix={json.dumps({'include': jobs})}\n"


def _report(directory: Path) -> dict[str, Any] | str:
    """The report below ``directory``, or why it is none."""
    path = directory / "coverage" / "gremlins" / "gremlins.json"
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
        results, total = report["results"], report["summary"]["total"]
        complete = len(results) == total and all(r["status"] in COUNTED and r["operator"] for r in results)
        files_named = all(isinstance(r["file_path"], str) for r in results)
    except FileNotFoundError:
        return "its report is missing"
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return f"its report cannot be read ({type(exc).__name__}: {exc})"
    if not results:
        return "its report holds no mutant"
    if not complete or not files_named:
        return f"its report is incomplete: {len(results)} results, {total} in its summary"
    return report


def _outside(report: Mapping[str, Any], files: list[str]) -> list[str]:
    """The mutated files that are not the shard's; the report names them by their absolute path on the runner."""
    mutated = {str(r["file_path"]).replace("\\", "/") for r in report["results"]}
    return sorted(m for m in mutated if not any(m == f or m.endswith(f"/{f}") for f in files))


def read_shard(
    name: str, directory: Path, shards: Partition, run: tuple[str, str, str]
) -> tuple[dict[str, Any], str, list[str]]:
    """One shard's report, its exit status and its problems; ``run`` is the run's id, the attempt and the commit."""
    log = directory / "mutation.log"
    trailers = TRAILER.findall(log.read_text(encoding="utf-8", errors="replace")) if log.is_file() else []
    if not trailers:
        return {}, "", [f"shard {name}: no mutation.log that says how its command ended"]
    *origin, scope, status = trailers[-1]
    found: list[str] = []
    if tuple(origin) != run:
        found.append("its log is of run {} attempt {} commit {}, not of {} {} {}".format(*origin, *run))
    if scope != f"shard {name} of {len(shards)}":
        found.append(f"its log is of the scope '{scope}'")
    if status not in RAN:
        found.append(f"its command did not run to its end (exit status {status})")
    report = _report(directory)
    if isinstance(report, str):
        return {}, status, [f"shard {name}: {reason}" for reason in [*found, report]]
    if outside := _outside(report, shards[name]):
        found.append(f"its report holds mutants of files it does not have: {', '.join(outside)}")
    return report, status, [f"shard {name}: {reason}" for reason in found]


def latest(directory: Path, shards: Partition) -> tuple[dict[str, int], list[str]]:
    """The latest attempt each shard left an artifact of, and the directories that are no shard's artifact."""
    attempts: dict[str, int] = {}
    unknown: list[str] = []
    for entry in sorted(directory.iterdir()) if directory.is_dir() else []:
        match = ARTIFACT.fullmatch(entry.name)
        if match is None or match[1] not in shards:
            unknown.append(f"{entry.name} is not the artifact of a shard")
            continue
        attempts[match[1]] = max(attempts.get(match[1], 0), int(match[2]))
    return attempts, unknown


def union(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """One report of all the shards, in the form pytest-gremlins writes, without the tests run against each mutant:
    they are nearly all of a report (190 MB in one shard), and the gate does not read them."""
    results = [result for report in reports for result in report["results"]]
    statuses = Counter(result["status"] for result in results)
    effective = len(results) - statuses["pardoned"]
    killed = statuses["zapped"] + statuses["timeout"]
    merged: dict[str, Any] = {
        "summary": {
            "total": len(results),
            **{status: statuses[status] for status in COUNTED},
            "percentage": 100.0 * killed / effective if effective else 100.0,
        },
        "files": {file: stats for report in reports for file, stats in report.get("files", {}).items()},
        "results": results,
    }
    skipped = {file: why for report in reports for file, why in report.get("skipped_files", {}).items()}
    return merged | ({"skipped_files": skipped} if skipped else {})


def merge(directory: Path, output: Path, shards: Partition, env: Mapping[str, str]) -> list[str]:
    """Write the union of the shards to ``output``; the reasons it cannot be judged, and then nothing is written."""
    attempts, found = latest(directory, shards)
    if (result := env.get("SHARDS_RESULT", "")) != "success":
        found.append(f"the shard jobs ended '{result}', not 'success': the red ones say why")
    reports: list[dict[str, Any]] = []
    nonzero: list[str] = []
    for name in shards:
        if name not in attempts:
            found.append(f"shard {name}: no artifact")
            continue
        attempt = attempts[name]
        run = (env["GITHUB_RUN_ID"], str(attempt), env["GITHUB_SHA"])
        where = directory / f"mutation-reports-{name}-attempt-{attempt}"
        report, status, reasons = read_shard(name, where, shards, run)
        found += reasons
        if not reasons:
            print(f"shard {name}: {len(report['results'])} mutants, exit status {status}, attempt {attempt}")
            for result in report["results"]:
                result.pop("selected_tests", None)
            reports.append(report)
            nonzero += [name] if status != "0" else []
    if found:
        return found
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(union(reports), indent=2), encoding="utf-8")
    _output(env, f"nonzero={' '.join(nonzero)}\n")
    return []


def _output(env: Mapping[str, str], text: str) -> None:
    with Path(env["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
        stream.write(text)


def main(argv: list[str]) -> int:
    root, env = Path.cwd(), os.environ
    shards = partition(root)
    found = partition_problems(shards, scope_files(root))
    match argv:
        case _ if found:
            pass
        case ["plan"]:
            _output(env, plan(shards, narrowed=bool(env.get("MUTATION_PATHS"))))
        case ["check", name, directory] if name in shards:
            run = (env["GITHUB_RUN_ID"], env["GITHUB_RUN_ATTEMPT"], env["GITHUB_SHA"])
            found = read_shard(name, Path(directory), shards, run)[2]
        case ["merge", directory, output]:
            found = merge(Path(directory), Path(output), shards, env)
        case _:
            found = [f"usage: plan | check SHARD DIR | merge DIR FILE, not {argv}"]
    for reason in found:
        print(f"::error::mutation shards: {reason}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
