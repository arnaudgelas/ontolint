"""The relative links and anchors of the repository's Markdown, checked offline (see ``test_documentation_links.py``).

A link is checked when it names a file of this repository: a relative path, or the absolute GitHub URL of a file on
``main`` (``https://github.com/arnaudgelas/ontolint/blob/main/PATH``), which the README, ``llms.txt`` and the docs use
for pages they want to reach from PyPI.  A link to another site is never fetched.  Anchors follow GitHub's slugs
for headings (lower case, punctuation dropped, spaces to hyphens, ``-1``, ``-2`` for a repeated heading) and its
``#L10`` and ``#L10-L20`` line anchors on files that are not Markdown.  Fenced and inline code are not links.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt
from markdown_it.token import Token

_PARSER = MarkdownIt("commonmark").enable("table")
REPOSITORY_URL = re.compile(
    r"^https://github\.com/arnaudgelas/ontolint/(?:blob|tree)/main/(?P<path>[^?#]*)(?:[?#].*)?$"
)
_LINE_ANCHOR = re.compile(r"L\d+(?:-L\d+)?")
_HTML_ANCHOR = re.compile(r"""<a\s[^>]*?\b(?:id|name)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
_EXTERNAL = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")  # a scheme: https:, mailto:, ...


def github_slug(heading: str) -> str:
    """The anchor GitHub gives a heading whose rendered text is ``heading``, before the ``-1`` of a repeat."""
    kept = [c for c in heading.strip().lower() if c in " -_" or unicodedata.category(c)[0] in "LN"]
    return "".join(kept).replace(" ", "-")


def _inline_text(token: Token) -> str:
    return "".join(c.content for c in token.children or [] if c.type in {"text", "code_inline"})


def anchors(markdown: str) -> set[str]:
    """Every anchor of a Markdown document: the slugs of its headings and its HTML ``id`` and ``name`` attributes."""
    found: set[str] = set()
    seen: dict[str, int] = {}
    tokens = _PARSER.parse(markdown)
    for index, token in enumerate(tokens):
        if token.type == "heading_open":
            slug = github_slug(_inline_text(tokens[index + 1]))
            count = seen.get(slug, 0)
            seen[slug] = count + 1
            found.add(slug if count == 0 else f"{slug}-{count}")
        elif token.type in {"html_block", "html_inline"}:
            found.update(_HTML_ANCHOR.findall(token.content))
        for child in token.children or []:
            if child.type == "html_inline":
                found.update(_HTML_ANCHOR.findall(child.content))
    return found


def links(markdown: str) -> Iterator[str]:
    """The destination of every link and image of a Markdown document, code excluded."""
    for token in _PARSER.parse(markdown):
        for child in token.children or []:
            if child.type == "link_open":
                yield str(child.attrGet("href") or "")
            elif child.type == "image":
                yield str(child.attrGet("src") or "")


def _target(destination: str, source: Path, root: Path) -> tuple[Path, str] | None:
    """The file a link names and its fragment, or ``None`` for a link that leaves the repository."""
    match = REPOSITORY_URL.match(destination)
    if match:
        return root / unquote(match["path"]), urlsplit(destination).fragment
    if destination.startswith("#"):
        return source, destination[1:]
    if not destination or _EXTERNAL.match(destination) or destination.startswith("//"):
        return None
    parts = urlsplit(destination)
    base = root if parts.path.startswith("/") else source.parent
    return (base / unquote(parts.path).lstrip("/")).resolve(), parts.fragment


def broken_links(source: Path, root: Path) -> list[str]:
    """What is wrong with the repository links of ``source`` (a file under ``root``): one message per broken link."""
    problems: list[str] = []
    cache: dict[Path, set[str]] = {}
    for destination in links(source.read_text(encoding="utf-8")):
        named = _target(destination, source, root)
        if named is None:
            continue
        target, fragment = named
        shown = f"{source.relative_to(root)}: {destination}"
        if not target.exists():
            problems.append(f"{shown}: no such file or directory")
        elif fragment and target.is_file():
            if target.suffix == ".md" or target == source:
                if target not in cache:
                    cache[target] = anchors(target.read_text(encoding="utf-8"))
                if unquote(fragment) not in cache[target]:
                    problems.append(f"{shown}: no such anchor in {target.relative_to(root)}")
            elif not _LINE_ANCHOR.fullmatch(fragment):
                problems.append(f"{shown}: a fragment on a file that is not Markdown must be a line anchor")
    return problems
