"""Count how many ``oboInOwl:hasDbXref`` prefixes of OBO files the embedded list (OBO017) does not know.

Streams each RDF/XML file (OBO ontologies in ``-base.owl`` form run to hundreds of MB, too large to parse into a graph
for a count) and applies OBO015's grammar, OBO016's URL shape and OBO017's list as the rules do.  Usage::

    uv run python scripts/xref_prefix_survey.py cl-base.owl go-base.owl ...
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

XREF = re.compile(r"<(?:\w+:)?hasDbXref[^>]*>([^<]*)</(?:\w+:)?hasDbXref>")
CURIE = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*[A-Za-z0-9_]:\S+")  # OBO015's grammar
URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S", re.IGNORECASE)  # OBO016's shape
VERSION = re.compile(r'owl:versionIRI rdf:resource="([^"]+)"')


@dataclass
class Survey:
    """What one file's cross-references are, by the rule that would speak about each."""

    name: str
    version: str = ""
    values: int = 0
    urls: int = 0
    malformed: int = 0
    unknown: Counter[str] = field(default_factory=Counter)

    @property
    def unknown_total(self) -> int:
        return self.unknown.total()


def known_prefixes() -> frozenset[str]:
    text = resources.files("ontolint").joinpath("data/xref_prefixes.txt").read_text(encoding="utf-8")
    return frozenset(line for line in text.splitlines() if line and not line.startswith("#"))


def survey(path: Path, known: frozenset[str]) -> Survey:
    text = path.read_text(encoding="utf-8", errors="replace")
    found = VERSION.search(text)
    result = Survey(path.name, found[1] if found else "")
    for raw in XREF.findall(text):
        value = raw.strip()
        result.values += 1
        if URL.match(value):
            result.urls += 1
        elif not CURIE.fullmatch(value):
            result.malformed += 1
        elif value.partition(":")[0].casefold() not in known:
            result.unknown[value.partition(":")[0]] += 1
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args(argv)
    known = known_prefixes()
    columns = (
        "ontology | version | xrefs | URL (OBO016) | not a CURIE (OBO015) | unknown prefix (OBO017) | distinct | top"
    )
    print(f"| {columns} |")  # noqa: T201
    print("|---|---|---:|---:|---:|---:|---:|---|")  # noqa: T201
    for path in args.files:
        s = survey(path, known)
        top = ", ".join(f"{p} {n}" for p, n in s.unknown.most_common(4))
        print(  # noqa: T201
            f"| {s.name} | {s.version.rsplit('/', 2)[-2] if s.version else ''} | {s.values} | {s.urls} | {s.malformed} "
            f"| {s.unknown_total} | {len(s.unknown)} | {top} |"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
