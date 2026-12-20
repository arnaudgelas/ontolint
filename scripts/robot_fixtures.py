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

This records ROBOT's behaviour, which the ADR's tables only observe; it is not an adapter and defines no verdict.
"""

# ruff: noqa: S603 -- runs docker through reasoner_measure with arguments built here

from __future__ import annotations

import argparse
import json
import sys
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
)
COMMANDS = measure.COMMANDS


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


def observe_all(image: str) -> dict[str, Any]:
    return {"image": image, "cases": {name: observe(image, name) for name in CASES}}


def _dump(value: object) -> str:
    return json.dumps(value, sort_keys=True)


def differences(expected: Mapping[str, Any], observed: Mapping[str, Any]) -> list[str]:
    """One line for each case and command whose record is not the expected one; the image tag is not compared."""
    lines: list[str] = []
    for name, commands in expected["cases"].items():
        for label, record in commands.items():
            seen = observed["cases"].get(name, {}).get(label)
            if seen != record:
                lines.append(f"{name} {label}: expected {_dump(record)}, got {_dump(seen)}")
    for name in observed["cases"]:
        if name not in expected["cases"]:
            lines.append(f"{name}: observed but not recorded")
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
