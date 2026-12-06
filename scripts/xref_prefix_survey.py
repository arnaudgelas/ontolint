"""Count how many ``oboInOwl:hasDbXref`` prefixes of OBO files the embedded list (OBO017) does not know.

Reads each RDF/XML file incrementally with a namespace-aware pull parser (OBO ontologies in ``-base.owl`` form run to
hundreds of MB, too large to parse into a graph for a count), keeping only the element being read in memory, and applies
OBO015's grammar, OBO016's URL shape and OBO017's list to each value.  It is an approximation of the rules, not their
output: it counts XML occurrences, where the rules apply graph ownership, the mapping of axiom annotations to their
sources and RDF graph de-duplication.  A literal is read as written (lexical whitespace kept), and an
``rdf:resource`` cross-reference is a URL (OBO016), as in the graph.  A file that is not well-formed XML or not valid
UTF-8 stops the survey with an error; nothing is replaced or skipped.  Usage::

    uv run python scripts/xref_prefix_survey.py cl-base.owl go-base.owl ...
"""

from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET  # noqa: S405 -- local, trusted OBO files; expat bounds entity expansion itself.
from collections import Counter
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

XREF = "{http://www.geneontology.org/formats/oboInOwl#}hasDbXref"
VERSION_IRI = "{http://www.w3.org/2002/07/owl#}versionIRI"
RESOURCE = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}resource"
CURIE = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*[A-Za-z0-9_]:\S+")  # OBO015's grammar
URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S", re.IGNORECASE)  # OBO016's shape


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
    """Count the file's cross-references; memory is bounded by the largest top-level element, not the file."""
    result = Survey(path.name)
    depth = 0
    root: ET.Element | None = None
    for event, element in ET.iterparse(path, events=("start", "end")):  # noqa: S314 -- local OBO files
        if event == "start":
            depth += 1
            if root is None:
                root = element
            continue
        depth -= 1
        if element.tag == VERSION_IRI and not result.version:
            result.version = element.get(RESOURCE, "")
        elif element.tag == XREF:
            value = element.text or ""
            result.values += 1
            if element.get(RESOURCE) is not None or URL.match(value):
                result.urls += 1
            elif not CURIE.fullmatch(value):
                result.malformed += 1
            elif value.partition(":")[0].casefold() not in known:
                result.unknown[value.partition(":")[0]] += 1
        if depth == 1 and root is not None:
            root.clear()  # a finished top-level element and everything under it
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
