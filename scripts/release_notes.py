#!/usr/bin/env python3
"""Print the text of the GitHub release of a version tag: its section of ``CHANGELOG.md``, and links.

``release.yml`` runs it before anything is published.  Only the standard library is used, so the job installs nothing.
It exits 1 for anything but a ``vX.Y.Z`` tag and for a tag without a section: an empty release would look like a version
that changed nothing.

Usage: ``release_notes.py vX.Y.Z > notes.md``
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPOSITORY = "https://github.com/arnaudgelas/ontolint"
TAG = re.compile(r"v([0-9]+\.[0-9]+\.[0-9]+)")
HEADING = re.compile(r"^## \[([^\]]+)\].*\n", re.MULTILINE)


def release_notes(changelog: str, tag: str) -> str:
    """The notes of ``tag``; :class:`ValueError` when it is no version tag or the changelog has no text for it."""
    match = TAG.fullmatch(tag)
    if match is None:
        raise ValueError(f"{tag!r} is not a vX.Y.Z tag")
    version = match[1]
    headings = list(HEADING.finditer(changelog))
    for index, heading in enumerate(headings):
        if heading[1] != version:
            continue
        older = headings[index + 1] if index + 1 < len(headings) else None
        text = changelog[heading.end() : older.start() if older else len(changelog)].strip()
        if not text:
            break
        parts = [f"[ontolint {version} on PyPI](https://pypi.org/project/ontolint/{version}/)", text]
        if older:
            parts.append(f"**Full changelog**: {REPOSITORY}/compare/v{older[1]}...{tag}")
        return "\n\n".join(parts) + "\n"
    raise ValueError(f"CHANGELOG.md has no text for {tag}")


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: release_notes.py vX.Y.Z", file=sys.stderr)
        return 2
    changelog = (Path(__file__).parent.parent / "CHANGELOG.md").read_text(encoding="utf-8")
    try:
        sys.stdout.write(release_notes(changelog, argv[0]))
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
