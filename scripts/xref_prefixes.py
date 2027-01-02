"""Write ``src/ontolint/data/xref_prefixes.txt``, the database prefixes OBO017 knows, from a Bioregistry export.

The list is the lower-cased union of every key, synonym and preferred prefix of the entries in Bioregistry's
``bioregistry.json`` (the manually curated file: CC0 1.0 per the README, MIT being its code licence), one per line,
sorted, under a header that names the source commit.  The ``obofoundry`` block of an entry is not read: it holds
metadata aligned from the OBO Foundry registry, whose terms were not verified, and at commit ``c4b5e94b`` it added
only four names (``apollo_sv``, ``nif_cell``, ``nif_dysfunction``, ``nif_grossanatomy``).  A name with whitespace or
a colon (a database's title filed as a synonym) can never be the prefix of a cross-reference and is left out.  The
list is committed, so a run needs no network; this script renews it.

To refresh the list (the maintainer does; ``.github/workflows/prefix-list.yml`` goes red when it is due):

1. Read the newest commit, its date and the names that change::

    uv run python scripts/xref_prefix_freshness.py

2. Fetch the file at that commit and write the list::

    curl -fsSL -o /tmp/bioregistry.json https://raw.githubusercontent.com/biopragmatics/bioregistry/<COMMIT>/src/bioregistry/data/bioregistry.json
    uv run python scripts/xref_prefixes.py /tmp/bioregistry.json --commit <COMMIT> --date <YYYY-MM-DD>

3. Read the added and removed names, and look up each removed one: Bioregistry renamed or dropped it::

    git diff -U0 src/ontolint/data/xref_prefixes.txt

4. Run the gate, and correct the number of names in the OBO017 text of ``src/ontolint/rules/obo.py`` if it is off.
5. Commit with an ``Upgrade note`` paragraph, which the release copies to the changelog.  It lists the added and the
   removed names and says what they do to a user's baseline, whose OBO017 entry is the prefix.  An added name ends
   the finding for that prefix, so its baseline entry is stale and ``--fail-on-stale-baseline`` fails until the
   baseline is written again.  A removed name gives a new finding, which no baseline accepts yet.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

TARGET = Path(__file__).resolve().parent.parent / "src" / "ontolint" / "data" / "xref_prefixes.txt"
USABLE = re.compile(r"[^\s:]+")  # a prefix has neither whitespace nor a colon
SOURCE = "https://github.com/biopragmatics/bioregistry (src/bioregistry/data/bioregistry.json, curated data: CC0 1.0)"


def prefixes(registry: dict[str, dict[str, object]]) -> list[str]:
    """Every name an entry of the registry is known by, lower-cased, sorted, without duplicates."""
    names: set[str] = set()
    for key, entry in registry.items():
        names.add(key)
        synonyms = entry.get("synonyms")
        if isinstance(synonyms, list):
            names.update(s for s in synonyms if isinstance(s, str))
        preferred = entry.get("preferred_prefix")
        if isinstance(preferred, str):
            names.add(preferred)
    return sorted({name.lower() for name in names if USABLE.fullmatch(name)})


def render(registry: dict[str, dict[str, object]], commit: str, date: str) -> str:
    names = prefixes(registry)
    header = [
        "# Database prefixes of OBO017: the names in Bioregistry, lower-cased, one per line.",
        f"# Source: {SOURCE}",
        f"# Commit: {commit} ({date})",
        f"# Entries: {len(names)}",
        "# Written by scripts/xref_prefixes.py; do not edit by hand.",
    ]
    return "\n".join([*header, *names]) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("registry", type=Path, help="a downloaded bioregistry.json")
    parser.add_argument("--commit", required=True, help="the commit of Bioregistry the file was fetched at")
    parser.add_argument("--date", required=True, help="the date of that commit (YYYY-MM-DD)")
    parser.add_argument("--output", type=Path, default=TARGET)
    args = parser.parse_args(argv)
    registry = json.loads(args.registry.read_text(encoding="utf-8"))
    args.output.write_text(render(registry, args.commit, args.date), encoding="utf-8")
    print(f"wrote {args.output}", file=sys.stderr)  # noqa: T201 -- a command-line tool
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
