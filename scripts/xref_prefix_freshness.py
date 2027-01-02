"""Say whether ``src/ontolint/data/xref_prefixes.txt``, the database prefixes OBO017 knows, needs a refresh.

``.github/workflows/prefix-list.yml`` runs this every week (issue #380).  It reads the commit and date in the list's
header, asks GitHub for the last commit of Bioregistry's default branch that changed ``bioregistry.json``, fetches the
file at that commit and generates the names as ``scripts/xref_prefixes.py`` would.  The list is stale when it is more
than ``MAX_AGE_DAYS`` old and those names differ from it: age alone asks for nothing, and a recent list may differ.

Exit status: 0 when no refresh is needed, 1 when the list is stale (how to refresh it: ``scripts/xref_prefixes.py``),
2 when the question could not be answered: no network, an answer of another shape, a header that cannot be read, a
date in the future.  Never 0 for lack of an answer::

    python3 scripts/xref_prefix_freshness.py

The data is public.  ``GITHUB_TOKEN``, when set, is sent to ``api.github.com`` only, for its higher rate limit.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from http.client import HTTPException
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import xref_prefixes  # noqa: E402 -- the sibling script; its directory is first on the path when this one is run

MAX_AGE_DAYS = 90
TIMEOUT_SECONDS = 60
SHOWN = 40  # names printed of each of the added and removed ones; the others are counted
FILE = "src/bioregistry/data/bioregistry.json"
API = "https://api.github.com/"
LATEST = f"{API}repos/biopragmatics/bioregistry/commits?path={FILE}&per_page=1"  # without `sha`: the default branch
RAW = "https://raw.githubusercontent.com/biopragmatics/bioregistry/{commit}/" + FILE
COMMIT = re.compile(r"[0-9a-f]{40}")
HEADER = re.compile(r"^# Commit: ([0-9a-f]{40}) \(([0-9]{4}-[0-9]{2}-[0-9]{2})\)$", re.MULTILINE)
ENTRIES = re.compile(r"^# Entries: ([0-9]+)$", re.MULTILINE)

Fetch = Callable[[str], bytes]


class Unanswered(ValueError):
    """Whether the list is stale cannot be told."""


def fetch(url: str) -> bytes:
    """The body of a public https URL; the token, if any, goes to GitHub's API and not along a redirect."""
    request = urllib.request.Request(url)  # noqa: S310 -- the two fixed https URLs above
    token = os.environ.get("GITHUB_TOKEN", "")
    if token and url.startswith(API):
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 -- as above
        return response.read()


def read_list(text: str, today: date) -> tuple[str, date, set[str]]:
    """The commit, the date and the names of the committed list."""
    headers, entries = HEADER.findall(text), ENTRIES.findall(text)
    if len(headers) != 1 or len(entries) != 1:
        raise Unanswered("the list's header does not name one commit with its date and one number of entries")
    commit, written = headers[0]
    try:
        day = date.fromisoformat(written)
    except ValueError as error:
        raise Unanswered(f"the list's header has no valid date: {written}") from error
    if day > today:
        raise Unanswered(f"the list's header is dated {day}, after today ({today})")
    names = {line for line in text.splitlines() if line and not line.startswith("#")}
    if not names or len(names) != int(entries[0]):
        raise Unanswered(f"the list's header says {entries[0]} entries, the list has {len(names)}")
    return commit, day, names


def _json(url: str, get: Fetch) -> Any:  # noqa: ANN401 -- any JSON value; the callers check its shape
    try:
        return json.loads(get(url))
    except (OSError, HTTPException) as error:
        raise Unanswered(f"cannot fetch {url}: {error!r}") from error
    except (ValueError, RecursionError) as error:
        raise Unanswered(f"the answer of {url} is not JSON: {error!r}") from error


def latest_commit(get: Fetch) -> tuple[str, str]:
    """The last commit of the default branch that changed the registry file, and its date (YYYY-MM-DD)."""
    try:
        (entry,) = _json(LATEST, get)
        commit = entry["sha"]
        day = str(datetime.fromisoformat(entry["commit"]["committer"]["date"]).date())
        if not COMMIT.fullmatch(commit):
            raise ValueError("not a commit")
    except Unanswered:
        raise
    except (ValueError, TypeError, KeyError) as error:
        raise Unanswered(f"the answer of {LATEST} is not a list of one commit: {error!r}") from error
    return commit, day


def upstream_names(commit: str, listed: set[str], get: Fetch) -> set[str]:
    """The names the generator would write at ``commit``."""
    url = RAW.format(commit=commit)
    registry = _json(url, get)
    if not isinstance(registry, dict) or not all(isinstance(entry, dict) for entry in registry.values()):
        raise Unanswered(f"{url} is not an object of entries")
    names = set(xref_prefixes.prefixes(registry))
    if len(names & listed) * 2 < len(listed):  # a database goes now and then; half of them gone is another file format
        raise Unanswered(f"{url} holds {len(names & listed)} of the {len(listed)} listed names: its format changed")
    return names


def _some(names: set[str]) -> str:
    shown = ", ".join(ascii(name) for name in sorted(names)[:SHOWN])
    return f"{len(names)}" + (f": {shown}" if names else "") + (", ..." if len(names) > SHOWN else "")


def check(text: str, today: date, get: Fetch) -> tuple[bool, str]:
    """Whether the list is stale, and a report that says why; raises :class:`Unanswered` when it cannot be told."""
    commit, day, listed = read_list(text, today)
    newest, newest_day = latest_commit(get)
    names = upstream_names(newest, listed, get)
    if newest == commit and names != listed:
        raise Unanswered(f"the list is not what scripts/xref_prefixes.py writes at its own commit {commit}")
    age = (today - day).days
    stale = age > MAX_AGE_DAYS and names != listed
    lines = [
        f"The list is from {commit} ({day}), {age} days old; a refresh is asked for after {MAX_AGE_DAYS}.",
        f"Bioregistry's last change of {FILE} is {newest} ({newest_day}).",
        f"Names it would add: {_some(names - listed)}",
        f"Names it would remove: {_some(listed - names)}",
        "STALE: refresh the list as the header of scripts/xref_prefixes.py says." if stale else "No refresh is needed.",
    ]
    return stale, "\n".join(f"- {line}" for line in lines)


def main(argv: Sequence[str] | None = None, *, get: Fetch = fetch, today: date | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", type=Path, default=xref_prefixes.TARGET, help="the list to check")
    args = parser.parse_args(argv)
    try:
        text = args.list.read_text(encoding="utf-8")
        stale, report = check(text, today or datetime.now(UTC).date(), get)
    except (Unanswered, OSError, UnicodeDecodeError) as error:
        print(f"cannot tell whether the list is stale: {error}", file=sys.stderr)  # noqa: T201
        return 2
    print(report)  # noqa: T201 -- a command-line tool
    return int(stale)


if __name__ == "__main__":
    raise SystemExit(main())
