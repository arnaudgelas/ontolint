"""Time, memory and determinism of ROBOT's reasoners on the pinned corpus (issue #348, input of ADR 0001).

    uv run python scripts/corpus.py fetch DIR
    uv run python scripts/reasoner_measure.py run DIR OUT.json [--repeats 3]
    uv run python scripts/reasoner_measure.py show OUT.json         # a Markdown table of a results file
    uv run python scripts/reasoner_measure.py census DIR OUT.json   # DL and EL profile verdicts of every ontology file

Every command is the one ``ontolint.adapters.robot`` runs (``docker run --rm --network none --memory 2g
--pids-limit 256 --cpus 2 --cap-drop ALL --security-opt no-new-privileges``, the input mounted read-only), with a hard
stop at 120 s.  For each case and command the file records, per repeat: the exit status, the wall time, the memory
``docker stats`` showed (about one sample a second: a floor of the peak, nothing more), the ROBOT log with
its timestamps dropped, and, for ``reason``, a SHA-256 of the canonical form of the ontology written, so two repeats
are equal when the exit, the log and the hash are.  ``reason`` is also run once at 256 MiB, 512 MiB and 1 GiB: the exit
status of each says how much headroom the 2 GiB budget has (137 is the kernel killing the container for memory).
Timings are those of the machine that ran them (recorded in ``host``), not a property of ROBOT.
"""

# ruff: noqa: S603, S607 -- runs docker with arguments built here

from __future__ import annotations

import argparse
import hashlib
import json
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

IMAGE = "ontolint-robot:1.9.11"
TIMEOUT = 120


def limits(memory: str = "2g") -> list[str]:
    """The isolation flags of ``ontolint.adapters.robot``, with the memory limit as a parameter."""
    flags = ["--network", "none", "--memory", memory, "--pids-limit", "256", "--cpus", "2", "--cap-drop", "ALL"]
    return [*flags, "--security-opt", "no-new-privileges"]


PROBES = ("256m", "512m", "1g")
# name, directory of the corpus mounted read-only, input below it
CASES = (
    ("emmo-closure", "emmo", "emmo.ttl"),
    ("cco-umbrella-closure", "cco-umbrella/src", "cco-merged/AllCoreOntology.ttl"),
    ("cco-merged-single-file", ".", "cco-merged.ttl"),
)
COMMANDS = (
    ("profile-DL", ["validate-profile", "--profile", "DL"]),
    ("profile-EL", ["validate-profile", "--profile", "EL"]),
    ("reason-HermiT", ["reason", "--reasoner", "HermiT"]),
    ("reason-ELK", ["reason", "--reasoner", "ELK"]),
)
_UNITS = {"B": 1, "KIB": 1024, "MIB": 1024**2, "GIB": 1024**3, "KB": 1000, "MB": 1000**2, "GB": 1000**3}
_STAMP = re.compile(r"^\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d[.,\d]*\s*")


# What Java says when it may not open a file of the two mounts.
_DENIED = re.compile(r"FileNotFoundException: (/(?:w|out)/.*) \(Permission denied\)")


class Unreadable(SystemExit):
    """The container could not read its input or write its output: what it printed is no result about the ontology."""


def parse_memory(text: str) -> int | None:
    """Bytes of the first figure of a ``docker stats`` MemUsage cell (``812.4MiB / 2GiB``), or None."""
    match = re.match(r"\s*([\d.]+)\s*([A-Za-z]+)", text)
    if not match or match.group(2).upper() not in _UNITS:
        return None
    return int(float(match.group(1)) * _UNITS[match.group(2).upper()])


def normalise_log(text: str) -> list[str]:
    """The lines of a ROBOT log without their timestamps and without blank lines."""
    return [line for line in (_STAMP.sub("", raw).rstrip() for raw in text.splitlines()) if line]


def canonical_hash(path: Path) -> str:
    """SHA-256 of the canonical N-Triples of a graph: equal for two files that differ only in blank node names."""
    from rdflib import Graph  # noqa: PLC0415 -- only this command needs it
    from rdflib.compare import to_canonical_graph  # noqa: PLC0415

    graph = to_canonical_graph(Graph().parse(path))
    lines = sorted(graph.serialize(format="nt").splitlines())
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def _text(value: str | bytes | None) -> str:
    return value.decode(errors="replace") if isinstance(value, bytes) else (value or "")


def _poll_memory(name: str, stop: threading.Event, peak: list[int]) -> None:
    while not stop.is_set():
        done = subprocess.run(
            ["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", name],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        used = parse_memory(done.stdout) if done.returncode == 0 else None
        if used is not None:
            peak.append(used)


def run_once(directory: Path, source: str, command: Sequence[str], memory: str = "2g") -> dict[str, Any]:
    """One container; the writable output directory is created for ``reason`` and read back."""
    name = f"ontolint-measure-{time.monotonic_ns()}"
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        out.chmod(0o777)  # noqa: S103 -- the nonroot user of the image writes here; the directory is a fresh temp dir
        argv = [
            "docker",
            "run",
            "--name",
            name,
            "--rm",
            *limits(memory),
            "-v",
            f"{directory}:/w:ro",
            "-v",
            f"{out}:/out",
            IMAGE,
        ]
        argv += [command[0], "--input", f"/w/{source}", *command[1:]]
        writes = command[0] == "reason"
        if writes:
            argv += ["--output", "/out/result.ttl"]
        stop = threading.Event()
        peak: list[int] = []
        thread = threading.Thread(target=_poll_memory, args=(name, stop, peak), daemon=True)
        started = time.monotonic()
        thread.start()
        try:
            done = subprocess.run(argv, capture_output=True, text=True, check=False, timeout=TIMEOUT)
            status: int | str = done.returncode
            stdout, stderr = str(done.stdout), str(done.stderr)
        except subprocess.TimeoutExpired as error:
            subprocess.run(["docker", "kill", name], capture_output=True, check=False)
            status = "timeout"
            stdout, stderr = _text(error.stdout), _text(error.stderr)
        elapsed = time.monotonic() - started
        stop.set()
        thread.join(timeout=35)
        log = normalise_log(stdout + "\n" + stderr)
        if denied := next(filter(None, map(_DENIED.search, log)), None):
            msg = f"{source}: ROBOT may not open {denied.group(1)}; the image runs as a user of its own, see its mode"
            raise Unreadable(msg)
        entry: dict[str, Any] = {
            "exit": status,
            "seconds": round(elapsed, 1),
            "peak_memory_mib": round(max(peak) / 1024**2) if peak else None,
            "log": log,
        }
        result = out / "result.ttl"
        if writes and status == 0 and result.exists():
            entry["output_sha256"] = canonical_hash(result)
        return entry


def summarise(repeats: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Equal outputs over the repeats, equal verdicts (exit, output hash, violation kinds), and the spread of time."""
    seconds = [r["seconds"] for r in repeats]
    keys = ("exit", "log", "output_sha256")
    return {
        "identical": all(all(r.get(k) == repeats[0].get(k) for k in keys) for r in repeats),
        "same_verdict": all(_verdict(r) == _verdict(repeats[0]) for r in repeats),
        "median_seconds": statistics.median(seconds),
        "max_seconds": max(seconds),
        "peak_memory_mib": max((r["peak_memory_mib"] or 0) for r in repeats) or None,
    }


def _verdict(run: Mapping[str, Any]) -> tuple[Any, ...]:
    return run.get("exit"), run.get("output_sha256"), violation_kinds(run.get("log", [""]))


_KIND = re.compile(
    r"^(Use of [^:\"\[]+?|Cannot pun between properties|Datatype IRI also used as Class IRI"
    r"|Axiom type not allowed in profile|Class expressions not allowed in profile"
    r"|Last property in chain not in imposed data range for data range)(?::|\s*\"|\s*\[|$)"
)


def violation_kinds(log: Sequence[str]) -> dict[str, int]:
    """Count the violations of a profile report by kind; a line that is no violation (a log message) is not counted."""
    kinds: dict[str, int] = {}
    for line in log[1:]:
        match = _KIND.match(line)
        if match:
            kinds[match.group(1)] = kinds.get(match.group(1), 0) + 1
    return dict(sorted(kinds.items()))


def census(directory: Path, output: Path) -> None:
    """Which files of the corpus root ``validate-profile`` accepts, for DL (HermiT) and EL (ELK), and why not."""
    mount = directory.resolve()
    results: dict[str, Any] = {"image": IMAGE, "host": host(), "files": {}}
    for path in sorted(mount.iterdir()):
        if not path.is_file() or path.suffix not in {".ttl", ".owl", ".rdf"}:
            continue
        row: dict[str, Any] = {}
        for label, command in COMMANDS[:2]:
            once = run_once(mount, path.name, command)
            accepted = once["exit"] == 0 and any("in profile" in line and "NOT" not in line for line in once["log"])
            row[label] = {"exit": once["exit"], "accepted": accepted, "violations": violation_kinds(once["log"])}
            if accepted:  # what ROBOT said while accepting: a parse error is not a violation
                row[label]["log"] = [line[:200] for line in once["log"][:3]]
        results["files"][path.name] = row
        print(path.name, row["profile-DL"]["accepted"], row["profile-EL"]["accepted"], flush=True)
    output.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def host() -> dict[str, Any]:
    info = subprocess.run(
        ["docker", "info", "--format", "{{.NCPU}} {{.MemTotal}}"], capture_output=True, text=True, check=False
    )
    load = Path("/proc/loadavg").read_text().split()[0] if Path("/proc/loadavg").exists() else _uptime()
    version = subprocess.run(
        ["docker", "run", "--rm", *limits(), IMAGE, "--version"], capture_output=True, text=True, check=False
    )
    return {"docker_ncpu_memtotal": info.stdout.strip(), "load_average_1m": load, "robot": version.stdout.strip()}


def _uptime() -> str:
    done = subprocess.run(["uptime"], capture_output=True, text=True, check=False)
    return done.stdout.strip().rsplit(":", 1)[-1].split(",")[0].strip()


def run(directory: Path, output: Path, repeats: int) -> None:
    results: dict[str, Any] = {"image": IMAGE, "timeout_seconds": TIMEOUT, "host": host(), "cases": {}}
    for case, subdir, source in CASES:
        mount = (directory / subdir).resolve()
        for label, command in COMMANDS:
            runs = [run_once(mount, source, command) for _ in range(repeats)]
            entry = {"repeats": runs, **summarise(runs)}
            if command[0] == "reason":
                entry["exit_at_memory"] = {m: run_once(mount, source, command, m)["exit"] for m in PROBES}
            results["cases"].setdefault(case, {})[label] = entry
            print(case, label, results["cases"][case][label]["median_seconds"], flush=True)
            output.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def show(path: Path) -> str:
    return show_data(json.loads(path.read_text(encoding="utf-8")))


def show_data(data: Mapping[str, Any]) -> str:
    rows = [
        "| Case | Command | Exit | Median s | Max s | Sampled MiB | Identical | Same verdict "
        "| Exit at 256m / 512m / 1g |",
        "| --- | --- | --- | ---: | ---: | ---: | --- | --- | --- |",
    ]
    for case, commands in data["cases"].items():
        for label, entry in commands.items():
            exits = ",".join(sorted({str(r["exit"]) for r in entry["repeats"]}))
            probes = " / ".join(str(entry["exit_at_memory"][m]) for m in PROBES) if "exit_at_memory" in entry else ""
            cells = [case, label, exits, entry["median_seconds"], entry["max_seconds"], entry["peak_memory_mib"]]
            rows.append(
                "| " + " | ".join(str(c) for c in [*cells, entry["identical"], entry["same_verdict"], probes]) + " |"
            )
    return "\n".join(rows)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    runner = sub.add_parser("run")
    runner.add_argument("directory", type=Path)
    runner.add_argument("output", type=Path)
    runner.add_argument("--repeats", type=int, default=3)
    counter = sub.add_parser("census")
    counter.add_argument("directory", type=Path)
    counter.add_argument("output", type=Path)
    shower = sub.add_parser("show")
    shower.add_argument("results", type=Path)
    args = parser.parse_args(argv)
    if args.command == "show":
        print(show(args.results))
        return 0
    if args.command == "census":
        census(args.directory, args.output)
        return 0
    run(args.directory, args.output, args.repeats)
    return 0


if __name__ == "__main__":
    sys.exit(main())
