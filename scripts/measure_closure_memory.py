"""Measure the peak memory of one ontolint run over an ``owl:imports`` closure (issue #329).

A closure of ``--files`` modules of ``--classes`` classes each is written to a temporary directory and linted with
``--import-dir``, once per size.  The peak resident memory of the whole run is read by a wrapper process (the way
``scripts/measure_action_runs.py`` does it), and printed as Markdown with the triples the closure holds and the bytes
the run costs per triple.

``--findings few`` gives every class a label, a definition and a parent, so the report stays small and the memory is the
closure's; ``--findings many`` leaves the classes undefined, so the findings, and a report of megabytes, dominate.
``docs/performance.md`` records the figures before and after the closure stopped holding each module's graph twice.

    uv run python scripts/measure_closure_memory.py [--files N] [--classes N] [--findings few|many]
"""

from __future__ import annotations

import argparse
import importlib.util
import shutil
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIB = 1024 * 1024
KIB = 1024
# Triples a class costs in the files written below: with few findings it is typed, labelled, defined and has a parent.
PER_CLASS = {"few": 4, "many": 2}


def _measure_action_runs() -> object:
    spec = importlib.util.spec_from_file_location("measure_action_runs", ROOT / "scripts" / "measure_action_runs.py")
    if spec is None or spec.loader is None:
        raise SystemExit("scripts/measure_action_runs.py cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules["measure_action_runs"] = module
    spec.loader.exec_module(module)
    return module


def write_closure(directory: Path, files: int, classes: int, findings: str) -> list[str]:
    """Write the closure and return the ontolint arguments that lint it (the root file and ``--import-dir``)."""
    runs = _measure_action_runs()
    scenario = runs.import_closure(directory, files, classes)  # type: ignore[attr-defined]
    if findings == "few":
        prefixes = runs.PREFIXES  # type: ignore[attr-defined]
        for i in range(files):
            iri = f"https://measure.example/part{i}"
            body = [prefixes, f"<{iri}> a owl:Ontology ; rdfs:label 'Part {i}'@en ; rdfs:comment 'Part {i}.'@en .\n"]
            for j in range(classes):
                parent = f" ; rdfs:subClassOf <{iri}#C{(j - 1) // 10}>" if j else ""
                label, comment = f'"Part {i} class {j}"@en', f'"Definition {j}."@en'
                body.append(f"<{iri}#C{j}> a owl:Class ; rdfs:label {label} ; rdfs:comment {comment}{parent} .\n")
            (directory / "imports" / f"part{i}.ttl").write_text("".join(body), encoding="utf-8")
    return [*scenario.files, *scenario.extra]


def measure(files: int, classes: int, findings: str) -> tuple[int, int, float]:
    """``(exit status, peak bytes, seconds)`` of one run over a closure of that size."""
    runs = _measure_action_runs()
    directory = Path(tempfile.mkdtemp(prefix="ontolint-closure-"))
    try:
        arguments = write_closure(directory, files, classes, findings)
        report = directory / "report.json"
        command = [sys.executable, "-m", "ontolint", *arguments, "--format", "json", "--fail-on", "never"]
        run = runs.run_one([*command, "--output", str(report)], directory, report)  # type: ignore[attr-defined]
        return run.exit, run.peak_bytes, run.wall
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def render(rows: Sequence[tuple[int, int, str, int, int, float]]) -> str:
    lines = [
        "| Modules x classes | Findings | About triples | Peak memory | Per triple | Seconds |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for files, classes, findings, triples, peak, seconds in rows:
        lines.append(
            f"| {files} x {classes:,} | {findings} | {triples:,} | {peak / MIB:,.0f} MiB "
            f"| {peak / triples / KIB:.1f} KiB | {seconds:.1f} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--files", type=int, default=30, help="modules of the closure")
    parser.add_argument("--classes", type=int, default=2000, help="classes in each module")
    parser.add_argument("--findings", choices=("few", "many"), default="few")
    args = parser.parse_args(argv)
    code, peak, seconds = measure(args.files, args.classes, args.findings)
    if code != 0:
        print(f"the run exited {code}, expected 0", file=sys.stderr)
        return 1
    triples = args.files * args.classes * PER_CLASS[args.findings]
    print(render([(args.files, args.classes, args.findings, triples, peak, seconds)]), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
