"""What the mutation-driven tests kill that no other test kills: the layer ablation of #318.

What ``gremlins.json`` records, and what it does not (pytest-gremlins 1.15.1, read on a narrowed run of the project):

* ``killing_test`` is ``"unknown"`` on every result of a ``--gremlin-parallel`` run, which is how the job runs, so
  the report does not say which test killed a mutant;
* ``selected_tests`` lists, for each mutant, the tests that were run against it (those that cover the mutated line,
  or the whole suite when the selection fell back).  A test that is not in that list did not kill the mutant.

So the kill matrix of #318 (every test against every mutant) cannot be read from one run.  Two runs and the
selected tests bound it from both sides, with no assumption about which test failed first:

    # 1. the baseline: the whole suite
    uv run pytest -p no:randomly -m 'not slow' --gremlins --no-cov --gremlin-parallel --gremlin-clear-cache \\
        --gremlin-report=json --gremlin-targets=PATHS
    cp coverage/gremlins/gremlins.json baseline.json
    # 2. the same run without the layer (default layer: tests/test_mutation_*.py and tests/test_coverage_*.py)
    uv run pytest -p no:randomly -m 'not slow' --gremlins --no-cov --gremlin-parallel --gremlin-clear-cache \\
        --gremlin-report=json --gremlin-targets=PATHS \\
        --ignore-glob='tests/test_mutation_*.py' --ignore-glob='tests/test_coverage_*.py'
    cp coverage/gremlins/gremlins.json without-layer.json
    # 3. say what each report is a report of, right after its run, on the same tree (the reports do not say)
    uv run python scripts/mutation_layer.py provenance baseline.json --role baseline --targets PATHS
    uv run python scripts/mutation_layer.py provenance without-layer.json --role without-layer --targets PATHS
    # 4. read them
    uv run python scripts/mutation_layer.py compare baseline.json without-layer.json [--full-scope --collect]

A mutant zapped in the baseline that survives without the layer is killed **only** by the layer ("layer-only").  Then:

* *Proven necessary*: a layer-only mutant with exactly one layer test among its selected tests is killed by that
  test and by no other, so that test is the only killer of it.  It must stay while the mutant is worth killing.
* *Proven redundant for mutation purposes*: a layer test that is in the selected tests of no layer-only mutant is
  the only killer of no mutant.  Were it the only killer of a mutant M, M would survive without it, hence without the
  whole layer (a larger removal), so M would be layer-only, and the test would be among M's selected tests.  These are
  the deletion candidates of the issue, and only for a full-scope run (``--full-scope``): in a narrowed run a test
  that kills mutants elsewhere looks useless.
* *Undetermined*: the other layer tests are selected for a layer-only mutant that has several layer tests.  Which
  of them kills it is not in the reports; the next step is a run with the one test deselected, or the group of them.

Limits, said in the output too:

* This reads mutants, not specifications: a candidate may still be the only test that states a behaviour.
* A mutant that times out or errors without the layer is *unclear*, never counted as layer-only.
* A selection that fell back to the whole suite widens the bound (every layer test is then "selected"), never
  narrows it.
* Reports of another scope, commit or operator list are refused: the mutants must be the same.

Provenance.  A ``gremlins.json`` holds no commit, no test tree and no tool version, so two reports of two trees can
carry the same mutants.  ``compare`` therefore requires a sidecar for each report (``REPORT.provenance.json``,
written by ``provenance`` after the run) and refuses two that differ in the pytest-gremlins version, the Python
version, the targets, the operators, the hash of ``src/``, the hash of ``pyproject.toml`` and ``uv.lock``, the hash
of the tests outside the layer, the hash of the layer's own files (it is on disk in both runs; the second run only
ignores it) or the layer globs.  It also refuses a sidecar that belongs to another report file, or that is not the
baseline's or the other's.  The commit is shown and not compared: the hashes of the content are the stricter test, and
a rebase changes the commit alone.  What a sidecar cannot show is that the tree stayed as it was between the run and
the ``provenance`` command: write it straight after the run and do not edit the tree in between.  The reading stays
advisory: it is a bound on mutants, it says so, and it is not a gate for deleting a test.

Exit status: 0 on a reading, 2 when the input is not two comparable reports.
"""

from __future__ import annotations

import argparse
import fnmatch
import glob
import hashlib
import importlib.metadata
import json
import platform
import subprocess
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_LAYER = ("tests/test_mutation_*.py", "tests/test_coverage_*.py")
ZAPPED = "zapped"
SURVIVED = "survived"
SPREAD_LIMIT = 10  # a label of the table of the spread, not a threshold of the reading
NEEDED = ("gremlin_id", "file_path", "line_number", "status", "operator", "description", "selected_tests")
Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]
ROOT = Path(__file__).resolve().parent.parent
PROVENANCE_VERSION = 1
PROVENANCE_SUFFIX = ".provenance.json"
ROLES = ("baseline", "without-layer")
CONFIG_FILES = ("pyproject.toml", "uv.lock")
MUST_MATCH = (
    "pytest_gremlins",
    "python",
    "targets",
    "operators",
    "layer",
    "src_sha256",
    "config_sha256",
    "tests_outside_layer_sha256",
    "layer_sha256",
)
PROVENANCE_KEYS = (*MUST_MATCH, "version", "role", "report_sha256", "commit", "dirty")
ADVISORY = (
    "Advisory: a bound on what mutants show, not a specification and not a gate for deleting a test; the provenance "
    "below is what the two sidecars say, and it cannot show that the tree stayed unchanged between a run and its "
    "sidecar."
)


class ReportError(ValueError):
    """The input is not a report this script can compare."""


@dataclass(frozen=True)
class Mutant:
    gremlin_id: str
    file_path: str
    line_number: int
    operator: str
    description: str
    status: str
    selected: tuple[str, ...]

    def key(self) -> tuple[str, int, str, str]:
        return (self.file_path, self.line_number, self.operator, self.description)


@dataclass
class Reading:
    """The result of comparing a baseline with a run without the layer."""

    layer: tuple[str, ...]
    total: int
    zapped: int
    not_zapped: int
    layer_only: list[Mutant]
    also_rest: int
    unclear: int
    necessary: dict[str, list[str]] = field(default_factory=dict)  # test -> the layer-only mutants it alone kills
    undetermined: list[str] = field(default_factory=list)
    without_layer_test: list[str] = field(default_factory=list)  # layer-only mutants with no layer test selected
    layer_tests_seen: int = 0
    candidates: list[str] | None = None
    candidates_note: str = ""
    spread: Counter[str] = field(default_factory=Counter)
    provenance: list[str] = field(default_factory=list)  # what the two sidecars agreed on, for the output


def _relative(path: str) -> str:
    """``src/ontolint/x.py`` of an absolute path: two checkouts of the same commit give the same key."""
    cut = path.rfind("/src/")
    return path[cut + 1 :] if cut >= 0 else path


def load(path: Path) -> dict[str, Mutant]:
    """The mutants of one ``gremlins.json``, by id; the fields this reading needs are checked."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ReportError(f"{path}: not a readable JSON file ({error})") from error
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list) or not results:
        raise ReportError(f"{path}: no 'results' list, or an empty one")
    mutants: dict[str, Mutant] = {}
    for entry in results:
        if not isinstance(entry, dict) or any(name not in entry for name in NEEDED):
            raise ReportError(
                f"{path}: a result without {', '.join(NEEDED)} (selected_tests needs pytest-gremlins 1.15 or later "
                f"and a json report): {str(entry)[:120]}"
            )
        selected = entry["selected_tests"]
        if not isinstance(selected, list) or not all(isinstance(test, str) for test in selected):
            raise ReportError(f"{path}: selected_tests of {entry['gremlin_id']} is not a list of test ids")
        mutant = Mutant(
            gremlin_id=str(entry["gremlin_id"]),
            file_path=_relative(str(entry["file_path"])),
            line_number=int(entry["line_number"]),
            operator=str(entry["operator"]),
            description=str(entry["description"]),
            status=str(entry["status"]),
            selected=tuple(selected),
        )
        if mutant.gremlin_id in mutants:
            raise ReportError(f"{path}: the id {mutant.gremlin_id} appears twice")
        mutants[mutant.gremlin_id] = mutant
    return mutants


def same_mutants(baseline: Mapping[str, Mutant], without: Mapping[str, Mutant]) -> None:
    """Refuse two reports that are not about the same mutants (another scope, commit or operator list)."""
    if baseline.keys() != without.keys():
        only_base = sorted(baseline.keys() - without.keys())[:3]
        only_without = sorted(without.keys() - baseline.keys())[:3]
        raise ReportError(
            f"the reports hold different mutants ({len(baseline)} and {len(without)}); "
            f"only in the baseline: {only_base}, only in the other: {only_without}. "
            "Run both on the same commit with the same --gremlin-targets and operators."
        )
    for gremlin_id, mutant in baseline.items():
        if mutant.key() != without[gremlin_id].key():
            raise ReportError(
                f"{gremlin_id} is {mutant.key()} in the baseline and {without[gremlin_id].key()} in the other: "
                "the source differs between the two runs."
            )


def _digest(root: Path, files: Iterable[Path]) -> str:
    """One hash of the relative names and the contents of some files, whatever the order they were listed in."""
    digest = hashlib.sha256()
    for path in sorted(files):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _tree(root: Path, directory: str) -> list[Path]:
    base = root / directory
    skip = ("__pycache__", ".hypothesis", ".pytest_cache")
    return sorted(
        path
        for path in base.rglob("*")
        if path.is_file() and not any(part in skip for part in path.parts) and path.suffix != ".pyc"
    )


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git(root: Path, args: Sequence[str], runner: Runner | None) -> str | None:
    run = runner or (lambda argv: subprocess.run(argv, capture_output=True, text=True, check=False, cwd=root))  # noqa: S603
    try:
        done = run(["git", *args])
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def provenance(  # noqa: PLR0913 -- the arguments are the things a sidecar names
    report: Path,
    *,
    role: str,
    targets: str,
    operators: str = "",
    layer: Sequence[str] = DEFAULT_LAYER,
    root: Path = ROOT,
    runner: Runner | None = None,
) -> dict[str, Any]:
    """What a report is a report of: the tool, the options and a hash of every input that decides its verdicts."""
    if role not in ROLES:
        raise ReportError(f"the role is one of {', '.join(ROLES)}, not {role!r}")
    try:
        version = importlib.metadata.version("pytest-gremlins")
    except importlib.metadata.PackageNotFoundError:
        version = "unknown"
    tests = _tree(root, "tests")
    layer_files = [path for path in tests if in_layer(path.relative_to(root).as_posix(), layer)]
    commit = _git(root, ["rev-parse", "HEAD"], runner)
    status = _git(root, ["status", "--porcelain"], runner)
    return {
        "version": PROVENANCE_VERSION,
        "role": role,
        "report_sha256": _file_sha256(report),
        "pytest_gremlins": version,
        "python": platform.python_version(),
        "targets": sorted(part.strip() for part in targets.split(",") if part.strip()),
        "operators": sorted(part.strip() for part in operators.split(",") if part.strip()),
        "layer": sorted(layer),
        "src_sha256": _digest(root, _tree(root, "src")),
        "config_sha256": _digest(root, [root / name for name in CONFIG_FILES if (root / name).is_file()]),
        "tests_outside_layer_sha256": _digest(root, [path for path in tests if path not in layer_files]),
        "layer_sha256": _digest(root, layer_files),
        "commit": commit or "unknown",
        "dirty": None if status is None else bool(status),
    }


def sidecar_path(report: Path) -> Path:
    return report.with_name(report.name + PROVENANCE_SUFFIX)


def load_provenance(path: Path, report: Path, role: str) -> dict[str, Any]:
    """The sidecar of a report, checked to be one, to be of this report and of this role."""
    hint = f"write it right after the run: mutation_layer.py provenance {report} --role {role} --targets PATHS"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise ReportError(f"{path}: no provenance for {report}; {hint}") from error
    except (OSError, json.JSONDecodeError) as error:
        raise ReportError(f"{path}: not a readable provenance file ({error})") from error
    if not isinstance(data, dict) or any(key not in data for key in PROVENANCE_KEYS):
        raise ReportError(
            f"{path}: not a provenance file of this script (missing {', '.join(PROVENANCE_KEYS)}); {hint}"
        )
    if data["version"] != PROVENANCE_VERSION:
        raise ReportError(f"{path}: provenance version {data['version']!r}, this script reads {PROVENANCE_VERSION}")
    if data["role"] != role:
        raise ReportError(f"{path}: written for the {data['role']} run, given as the {role} one")
    if data["report_sha256"] != _file_sha256(report):
        raise ReportError(f"{path}: belongs to another {report.name} than the one given (the hash differs)")
    return data


def same_provenance(baseline: Mapping[str, Any], without: Mapping[str, Any], layer: Sequence[str]) -> list[str]:
    """Refuse two reports of two inputs; return the lines that say what they agree on, for the output."""
    problems = [
        f"{key}: {baseline[key]!r} in the baseline, {without[key]!r} in the other"
        for key in MUST_MATCH
        if baseline[key] != without[key]
    ]
    if baseline["layer"] != sorted(layer):
        problems.append(f"layer: the sidecars name {baseline['layer']!r}, this reading uses {sorted(layer)!r}")
    if problems:
        raise ReportError(
            "the two runs are not runs of one tree and one command: " + "; ".join(problems) + ". "
            "Run both again on the same tree with the same --gremlin-targets and --gremlin-operators, and write "
            "each sidecar right after its run."
        )
    commits = (
        f"commit {baseline['commit']} in both"
        if baseline["commit"] == without["commit"]
        else f"commits {baseline['commit']} and {without['commit']} with identical content"
    )
    return [
        f"pytest-gremlins {baseline['pytest_gremlins']}, Python {baseline['python']}",
        f"targets {', '.join(map(str, baseline['targets'])) or 'none named'}; operators "
        f"{', '.join(map(str, baseline['operators'])) or 'the default'}",
        "the hashes of `src/`, of the run configuration, of the tests outside the layer and of the layer agree; "
        + commits,
    ]


def in_layer(test: str, layer: Sequence[str]) -> bool:
    """Whether the file of a test id (``tests/test_x.py`` of ``tests/test_x.py::test_y[p]``) matches a layer glob."""
    return any(fnmatch.fnmatch(test.split("::", 1)[0], pattern) for pattern in layer)


def _classify(baseline: Mapping[str, Mutant], without: Mapping[str, Mutant]) -> tuple[list[Mutant], int, int]:
    """The layer-only mutants, the count zapped in both runs and the count that timed out or erred without the layer."""
    layer_only: list[Mutant] = []
    also_rest = unclear = 0
    for gremlin_id in sorted(baseline):
        if baseline[gremlin_id].status != ZAPPED:
            continue
        after = without[gremlin_id].status
        if after == ZAPPED:
            also_rest += 1
        elif after == SURVIVED:
            layer_only.append(baseline[gremlin_id])
        else:
            unclear += 1
    return layer_only, also_rest, unclear


def _spread_label(count: int) -> str:
    if count == 0:
        return "none"
    if count == 1:
        return "one"
    return "2 to 10" if count <= SPREAD_LIMIT else "more than 10"


def compare(
    baseline: Mapping[str, Mutant],
    without: Mapping[str, Mutant],
    layer: Sequence[str] = DEFAULT_LAYER,
    *,
    collected: Sequence[str] | None = None,
    full_scope: bool = False,
) -> Reading:
    same_mutants(baseline, without)
    layer_only, also_rest, unclear = _classify(baseline, without)
    zapped = sum(1 for mutant in baseline.values() if mutant.status == ZAPPED)
    necessary: dict[str, list[str]] = defaultdict(list)
    selected_for_layer_only: set[str] = set()
    no_layer_test: list[str] = []
    spread: Counter[str] = Counter()
    for mutant in layer_only:
        layer_tests = sorted({test for test in mutant.selected if in_layer(test, layer)})
        selected_for_layer_only.update(layer_tests)
        spread[_spread_label(len(layer_tests))] += 1
        if not layer_tests:
            no_layer_test.append(mutant.gremlin_id)
        elif len(layer_tests) == 1:
            necessary[layer_tests[0]].append(mutant.gremlin_id)
    seen = {test for mutant in baseline.values() for test in mutant.selected if in_layer(test, layer)}
    seen |= {test for test in collected or () if in_layer(test, layer)}
    candidates = sorted(seen - selected_for_layer_only) if full_scope else None
    return Reading(
        layer=tuple(layer),
        total=len(baseline),
        zapped=zapped,
        not_zapped=len(baseline) - zapped,
        layer_only=layer_only,
        also_rest=also_rest,
        unclear=unclear,
        necessary={test: sorted(ids) for test, ids in sorted(necessary.items())},
        undetermined=sorted(selected_for_layer_only - set(necessary)),
        without_layer_test=no_layer_test,
        layer_tests_seen=len(seen),
        candidates=candidates,
        candidates_note=_candidates_note(full_scope=full_scope, listed=collected is not None),
        spread=spread,
    )


def _candidates_note(*, full_scope: bool, listed: bool) -> str:
    if not full_scope:
        return (
            "not computed: the run is not declared full-scope (--full-scope); in a narrowed run a test that kills "
            "mutants elsewhere looks useless."
        )
    if not listed:
        return (
            "computed over the layer tests that were selected for some mutant of the report; list the layer with "
            "--collect (or --tests FILE) to include the tests that cover no mutant at all."
        )
    return ""


def collect_layer(layer: Sequence[str], runner: Runner | None = None) -> list[str]:
    """The test ids of the layer, from ``pytest --collect-only``; sorted and unique.

    The globs are expanded here: pytest takes files, and the shell that would expand them is not involved.
    """
    files = sorted({match for pattern in layer for match in glob.glob(pattern)})  # noqa: PTH207 -- strings, cwd-relative
    if not files:
        raise ReportError(f"no test file matches {', '.join(layer)} (run from the repository root)")
    run = runner or (lambda argv: subprocess.run(argv, capture_output=True, text=True, check=False))  # noqa: S603
    done = run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "-p",
            "no:randomly",
            "-p",
            "no:cacheprovider",
            "--no-cov",
            "-m",
            "not slow",
            *files,
        ]
    )
    if done.returncode != 0:
        raise ReportError(f"pytest --collect-only failed with status {done.returncode}: {done.stderr.strip()[:200]}")
    return sorted({line.strip() for line in done.stdout.splitlines() if "::" in line and not line.startswith(" ")})


def render(reading: Reading) -> str:
    lines = [
        "# Mutation-driven layer: what it kills that nothing else kills",
        "",
        ADVISORY,
        "",
        *([f"Provenance: {line}." for line in reading.provenance] + [""] if reading.provenance else []),
        f"Layer: {', '.join(f'`{pattern}`' for pattern in reading.layer)}.  Read from a baseline run and a run without "
        "the layer; the tests that could kill a mutant are its selected tests (the report does not say which one did).",
        "",
        "| | Mutants |",
        "| --- | ---: |",
        f"| in the report | {reading.total} |",
        f"| zapped in the baseline | {reading.zapped} |",
        f"| zapped in the baseline, survive without the layer (**layer-only**) | {len(reading.layer_only)} |",
        f"| zapped in both (the rest of the suite kills them too) | {reading.also_rest} |",
        f"| zapped in the baseline, timeout or error without the layer (unclear) | {reading.unclear} |",
        f"| not zapped in the baseline | {reading.not_zapped} |",
        "",
    ]
    if reading.zapped:
        share = 100 * len(reading.layer_only) / reading.zapped
        lines += [
            f"The layer is the only killer of {len(reading.layer_only)} of {reading.zapped} zapped mutants "
            f"({share:.1f}%).",
            "",
        ]
    by_file = Counter(mutant.file_path for mutant in reading.layer_only)
    if by_file:
        lines += ["## Layer-only mutants by file", "", "| File | Mutants |", "| --- | ---: |"]
        lines += [f"| `{path}` | {count} |" for path, count in sorted(by_file.items())]
        lines.append("")
    if reading.spread:
        lines += [
            "## Layer tests selected for a layer-only mutant",
            "",
            "| Layer tests selected | Mutants |",
            "| --- | ---: |",
        ]
        lines += [
            f"| {label} | {reading.spread[label]} |"
            for label in ("none", "one", "2 to 10", "more than 10")
            if reading.spread[label]
        ]
        lines.append("")
    if reading.without_layer_test:
        lines += [
            f"{len(reading.without_layer_test)} layer-only mutants have no layer test among their selected tests "
            f"({', '.join(reading.without_layer_test[:5])}): the two runs disagree about them, read them first.",
            "",
        ]
    lines += ["## Proven necessary: the only killer of a layer-only mutant", ""]
    if reading.necessary:
        lines += ["| Test | Mutants it alone kills |", "| --- | ---: |"]
        lines += [f"| `{test}` | {len(ids)} |" for test, ids in reading.necessary.items()]
    else:
        lines.append("None.")
    lines += ["", f"## Undetermined: {len(reading.undetermined)} layer tests share a layer-only mutant with others", ""]
    lines += [f"* `{test}`" for test in reading.undetermined[:50]]
    if len(reading.undetermined) > 50:  # noqa: PLR2004 -- a page length, not a threshold of the reading
        lines.append(f"* ... and {len(reading.undetermined) - 50} more")
    lines += ["", "## Candidates for deletion: the only killer of no mutant", ""]
    if reading.candidates is None:
        lines += [reading.candidates_note, ""]
    else:
        if reading.candidates_note:
            lines += [reading.candidates_note, ""]
        lines += [
            f"{len(reading.candidates)} of {reading.layer_tests_seen} layer tests are selected for no layer-only "
            "mutant, so each is the only killer of no mutant. A bound, not a verdict: this reads mutants, not "
            "specifications; read each test before deleting it.",
            "",
        ]
        lines += [f"* `{test}`" for test in reading.candidates]
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv: Sequence[str] | None = None, runner: Runner | None = None) -> int:
    parser = argparse.ArgumentParser(description="The layer ablation of #318.")
    commands = parser.add_subparsers(dest="command", required=True)
    cmp = commands.add_parser("compare", help="read a baseline and a run without the layer")
    cmp.add_argument("baseline", type=Path)
    cmp.add_argument("without", type=Path)
    cmp.add_argument("--layer", action="append", help="a glob of test files in the layer (repeatable)")
    cmp.add_argument("--full-scope", action="store_true", help="both runs covered the whole mutation scope")
    cmp.add_argument("--collect", action="store_true", help="list the layer's tests with pytest --collect-only")
    cmp.add_argument("--tests", type=Path, help="a file of test ids, one per line, instead of --collect")
    cmp.add_argument("--baseline-provenance", type=Path, help="default: BASELINE.provenance.json")
    cmp.add_argument("--without-provenance", type=Path, help="default: WITHOUT.provenance.json")
    prov = commands.add_parser("provenance", help="write the sidecar of a report, right after its run")
    prov.add_argument("report", type=Path)
    prov.add_argument("--role", choices=ROLES, required=True)
    prov.add_argument("--targets", required=True, help="the --gremlin-targets of the run, as given")
    prov.add_argument("--operators", default="", help="the --gremlin-operators of the run, as given (default: none)")
    prov.add_argument("--layer", action="append", help="a glob of test files in the layer (repeatable)")
    prov.add_argument("--out", type=Path, help="default: REPORT.provenance.json")
    args = parser.parse_args(argv)
    layer = tuple(args.layer) if args.layer else DEFAULT_LAYER
    if args.command == "provenance":
        try:
            sidecar = provenance(
                args.report, role=args.role, targets=args.targets, operators=args.operators, layer=layer
            )
        except (ReportError, OSError) as error:
            print(f"mutation_layer: {error}", file=sys.stderr)
            return 2
        out = args.out or sidecar_path(args.report)
        out.write_text(json.dumps(sidecar, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"Wrote {out}.")
        return 0
    try:
        collected: list[str] | None = None
        if args.tests:
            lines = args.tests.read_text(encoding="utf-8").splitlines()
            collected = sorted({line.strip() for line in lines if "::" in line})
        elif args.collect:
            collected = collect_layer(layer, runner)
        agreed = same_provenance(
            load_provenance(args.baseline_provenance or sidecar_path(args.baseline), args.baseline, "baseline"),
            load_provenance(args.without_provenance or sidecar_path(args.without), args.without, "without-layer"),
            layer,
        )
        reading = compare(
            load(args.baseline), load(args.without), layer, collected=collected, full_scope=args.full_scope
        )
        reading.provenance = agreed
    except (ReportError, OSError) as error:
        print(f"mutation_layer: {error}", file=sys.stderr)
        return 2
    sys.stdout.write(render(reading))
    return 0


if __name__ == "__main__":
    sys.exit(main())
