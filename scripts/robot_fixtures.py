"""What ROBOT 1.9.11 prints for the reasoner fixtures of ADR 0001: record it, check it (issue #177).

    uv run python scripts/robot_fixtures.py record IMAGE    # rewrite tests/fixtures/robot/expected.json
    uv run python scripts/robot_fixtures.py check IMAGE     # exit 1 and print what differs when ROBOT says otherwise

Each fixture of ``tests/fixtures/robot`` is run with the four commands of the ADR (``validate-profile --profile DL``
and ``EL``, ``reason --reasoner HermiT`` and ``ELK``), in the container ``ontolint.adapters.robot`` uses (no network,
2 GiB, the input read-only).  The file holds what each run did, reduced to what is stable:

* a ``validate-profile`` run: the exit status, whether the accepting line (``in profile``, not ``NOT in profile``) was
  printed, the count of violations of each kind and the first line.  The text and the order of the violations are not
  recorded: ROBOT prints them in a different order on every run, and a blank node label differs too (#348);
* a ``reason`` run: the exit status, its log without timestamps, and whether the reasoned ontology was written.

Some roots are also run as Option F of the ADR's section 6 runs them (#371): :func:`materialise` writes a copy
without the root's ``owl:imports`` declarations to a fresh directory, and the four commands run on that copy, mounted
alone.  The file records the SHA-256 of the original's bytes, the SHA-256 of the copy, the import IRIs dropped, and what
each command did on the copy.  The step is this script's, a stand-in for the one the SEM002/SEM003 adapter must add.

This records ROBOT's behaviour, which the ADR's tables only observe; it is not an adapter and defines no verdict.
"""

# ruff: noqa: S603 -- runs docker through reasoner_measure with arguments built here

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import reasoner_measure as measure  # noqa: E402 -- the sibling script; its directory is first on the path when run

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "robot"
EXPECTED = FIXTURES / "expected.json"
# the file ROBOT is given for each case; the others in the directory are imports or catalogues
CASES = (
    "consistent-dl.ttl",
    "unsatisfiable.ttl",
    "inconsistent.ttl",
    "owl-full.ttl",
    "el-outside.ttl",
    "malformed.ttl",
    "truncated.ttl",
    "import-unresolvable.ttl",
    "import-inconsistent-root.ttl",
    "import-inconsistent-root-without-import.ttl",
    "import-remote.ttl",
    "import-el-outside-root.ttl",
)
# the roots that are also run as Option F runs them: materialised without their owl:imports, then the four commands
MATERIALISED = (
    "import-inconsistent-root.ttl",
    "import-el-outside-root.ttl",
    "import-unresolvable.ttl",
    "import-remote.ttl",
)
COMMANDS = measure.COMMANDS
OWL_IMPORTS = "http://www.w3.org/2002/07/owl#imports"


def reduce(command: Sequence[str], run: Mapping[str, Any]) -> dict[str, Any]:
    """What is kept of a container run: see the module docstring."""
    log = [line for line in run["log"] if not line.startswith(("\tat ", "at "))]
    if command[0] == "validate-profile":
        header = next((line for line in log if "Profile Report" in line), "")
        return {
            "exit": run["exit"],
            "accepted": run["exit"] == 0 and "in profile" in header and "NOT in profile" not in header,
            "violation_kinds": measure.violation_kinds(log),
            "first_line": log[0][:200] if log else "",
        }
    return {"exit": run["exit"], "log": [line[:300] for line in log], "wrote_output": "output_sha256" in run}


def observe(image: str, name: str) -> dict[str, Any]:
    """Run every command on one fixture."""
    measure.IMAGE = image
    return {label: reduce(command, measure.run_once(FIXTURES, name, command)) for label, command in COMMANDS}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def materialise(source: Path, target: Path) -> dict[str, Any]:
    """Option F's step: write ``source`` without its ``owl:imports`` to ``target``; say what went in and what came out.

    The copy is the remaining triples as sorted N-Triples, so the same original always gives the same bytes.  A blank
    node would be written under a label rdflib draws at random, so a root that has one is refused rather than recorded
    under a SHA-256 that the next run cannot repeat.
    """
    from rdflib import BNode, Graph, URIRef  # noqa: PLC0415 -- only this step needs it

    graph = Graph().parse(source, format="turtle")
    if any(isinstance(term, BNode) for triple in graph for term in triple):
        msg = f"{source.name}: a blank node has no stable N-Triples label, so its copy would not repeat"
        raise ValueError(msg)
    imports = URIRef(OWL_IMPORTS)
    dropped = sorted(str(iri) for iri in graph.objects(None, imports))
    graph.remove((None, imports, None))
    lines = sorted(line for line in graph.serialize(format="nt").splitlines() if line.strip())
    copy = ("\n".join(lines) + "\n").encode()
    target.write_bytes(copy)
    return {"input_sha256": sha256(source.read_bytes()), "copy_sha256": sha256(copy), "dropped_imports": dropped}


def observe_materialised(image: str, name: str) -> dict[str, Any]:
    """Materialise one root into a fresh directory and run every command on the copy, mounted without the others."""
    measure.IMAGE = image
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        copy = directory / f"{Path(name).stem}.materialised.nt"
        entry = materialise(FIXTURES / name, copy)
        # The image runs as ``nonroot``, not as this user, and a temporary directory is 0700: a Linux daemon enforces
        # that and ROBOT cannot open the copy (#356; Docker Desktop does not, so it passes there).  The copy is made
        # from a committed fixture, so anyone may read it; only the owner may write.
        directory.chmod(0o755)
        copy.chmod(0o644)
        entry["commands"] = {
            label: reduce(command, measure.run_once(directory, copy.name, command)) for label, command in COMMANDS
        }
        after = sha256(copy.read_bytes())
    if after != entry["copy_sha256"]:  # ADR 0001 section 4, point 3: every run read the bytes hashed before the first
        msg = f"{name}: the materialised copy changed during the runs ({entry['copy_sha256']} before, {after} after)"
        raise RuntimeError(msg)
    return entry


def observe_all(image: str) -> dict[str, Any]:
    return {
        "image": image,
        "cases": {name: observe(image, name) for name in CASES},
        "materialised": {name: observe_materialised(image, name) for name in MATERIALISED},
    }


def _dump(value: object) -> str:
    return json.dumps(value, sort_keys=True)


def _records(observation: Mapping[str, Any]) -> dict[tuple[str, str], Any]:
    """Every compared record, keyed by the case and what was done to it (a command, or Option F's step and command)."""
    records: dict[tuple[str, str], Any] = {}
    for name, commands in observation.get("cases", {}).items():
        for label, record in commands.items():
            records[name, label] = record
    for name, entry in observation.get("materialised", {}).items():
        records[name, "materialised"] = {key: value for key, value in entry.items() if key != "commands"}
        for label, record in entry.get("commands", {}).items():
            records[name, f"materialised {label}"] = record
    return records


def differences(expected: Mapping[str, Any], observed: Mapping[str, Any]) -> list[str]:
    """One line for each case and command whose record is not the expected one; the image tag is not compared."""
    seen = _records(observed)
    lines = [
        f"{name} {label}: expected {_dump(record)}, got {_dump(seen.get((name, label)))}"
        for (name, label), record in _records(expected).items()
        if seen.get((name, label)) != record
    ]
    for section in ("cases", "materialised"):
        lines += [
            f"{name}: observed but not recorded" + (" (materialised)" if section == "materialised" else "")
            for name in observed.get(section, {})
            if name not in expected.get(section, {})
        ]
    return lines


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("command", choices=("record", "check"))
    parser.add_argument("image")
    args = parser.parse_args(argv)
    observed = observe_all(args.image)
    if args.command == "record":
        EXPECTED.write_text(json.dumps(observed, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"Wrote {EXPECTED.relative_to(ROOT)}.")
        return 0
    found = differences(json.loads(EXPECTED.read_text(encoding="utf-8")), observed)
    print("\n".join(found) if found else "ROBOT says what the fixtures recorded.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
