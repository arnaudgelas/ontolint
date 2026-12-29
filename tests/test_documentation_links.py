"""The relative links and anchors of the README, ``CONTRIBUTING.md``, ``llms.txt`` and ``docs/`` resolve, offline.

A probe that broke a README link failed no test.  ``tests/doc_links.py`` reads each file as CommonMark, so a link in
a code block or a code span is not a link, and checks what a link names against the checkout; no site is fetched.
"""

# ruff: noqa: PLR2004

from __future__ import annotations

import shlex
from pathlib import Path

import doc_links
import pytest

from ontolint import main

ROOT = Path(__file__).parent.parent
SOURCES = sorted([ROOT / "README.md", ROOT / "CONTRIBUTING.md", ROOT / "llms.txt", *(ROOT / "docs").rglob("*.md")])


@pytest.mark.parametrize("source", SOURCES, ids=lambda p: str(p.relative_to(ROOT)))
def test_every_repository_link_of_a_page_resolves(source: Path) -> None:
    assert doc_links.broken_links(source, ROOT) == []


def test_the_checked_pages_are_the_root_pages_and_every_page_of_docs() -> None:
    names = {str(p.relative_to(ROOT)) for p in SOURCES}

    assert {"README.md", "CONTRIBUTING.md", "llms.txt", "docs/rules.md", "docs/releasing.md"} <= names
    assert len(names) > 40, "docs/ has about fifty pages; a glob that finds few has stopped looking"


def test_the_readme_quick_start_reports_the_missing_label_and_passes_after_the_fix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    ontology = readme.split("\n```turtle\n", 1)[1].split("\n```", 1)[0]
    command = readme.split("\n```bash\n", 1)[1].split("\n```", 1)[0]
    expected = readme.split("\n```text\n", 1)[1].split("\n```", 1)[0]
    fix = readme.split("Change the last line to `", 1)[1].split("`", 1)[0]

    monkeypatch.chdir(tmp_path)
    path = tmp_path / "ontology.ttl"
    path.write_text(ontology + "\n", encoding="utf-8")
    args = shlex.split(command)[1:]
    assert main(args) == 1
    assert expected in capsys.readouterr().out

    path.write_text(ontology.rsplit("\n", 1)[0] + "\n" + fix + "\n", encoding="utf-8")
    assert main(args) == 0


# The checker itself, on a tree built in the test: each case is a link a reader would meet.


def _tree(tmp_path: Path, page: str) -> Path:
    (tmp_path / "docs").mkdir()
    other = "# Other page\n\n## A  Section: with, punctuation!\n\n## Repeat\n\n## Repeat\n"
    (tmp_path / "docs" / "other.md").write_text(other, encoding="utf-8")
    (tmp_path / "docs" / "code.py").write_text("x = 1\n", encoding="utf-8")
    source = tmp_path / "README.md"
    source.write_text(page, encoding="utf-8")
    return source


@pytest.mark.parametrize(
    "link",
    [
        "docs/other.md",
        "docs/other.md#other-page",
        "docs/other.md#a--section-with-punctuation",
        "docs/other.md#repeat-1",
        "./docs/../docs/other.md",
        "docs/",
        "docs/code.py#L1",
        "docs/code.py#L1-L2",
        "#title",
        "https://example.test/nowhere",
        "mailto:someone@example.test",
        "https://github.com/arnaudgelas/ontolint/blob/main/docs/other.md#repeat",
        "https://github.com/arnaudgelas/ontolint/blob/main/docs/code.py",
        "/docs/other.md",
    ],
)
def test_a_link_that_resolves_is_accepted(tmp_path: Path, link: str) -> None:
    source = _tree(tmp_path, f"# Title\n\n[x]({link})\n")

    assert doc_links.broken_links(source, tmp_path) == []


@pytest.mark.parametrize(
    ("link", "why"),
    [
        ("docs/missing.md", "no such file or directory"),
        ("docs/other.md#no-such-heading", "no such anchor"),
        ("docs/other.md#Other-Page", "no such anchor"),  # GitHub's anchors are lower case
        ("docs/other.md#repeat-2", "no such anchor"),
        ("#no-such-heading", "no such anchor"),
        ("docs/code.py#not-a-line", "line anchor"),
        ("https://github.com/arnaudgelas/ontolint/blob/main/docs/missing.md", "no such file or directory"),
        ("https://github.com/arnaudgelas/ontolint/blob/main/docs/other.md#nope", "no such anchor"),
    ],
)
def test_a_link_that_does_not_resolve_is_reported(tmp_path: Path, link: str, why: str) -> None:
    source = _tree(tmp_path, f"# Title\n\n[x]({link})\n")

    problems = doc_links.broken_links(source, tmp_path)

    assert len(problems) == 1
    assert link in problems[0]
    assert why in problems[0]


def test_a_link_in_code_is_not_a_link(tmp_path: Path) -> None:
    source = _tree(tmp_path, "# Title\n\n```\n[x](docs/missing.md)\n```\n\nand `[y](docs/missing.md)` inline\n")

    assert doc_links.broken_links(source, tmp_path) == []


def test_an_image_and_a_reference_link_are_checked(tmp_path: Path) -> None:
    source = _tree(tmp_path, "# Title\n\n![alt](docs/missing.png)\n\n[ref][1]\n\n[1]: docs/missing.md\n")

    assert len(doc_links.broken_links(source, tmp_path)) == 2


def test_an_html_anchor_is_an_anchor(tmp_path: Path) -> None:
    source = _tree(tmp_path, '# Title\n\n<a id="custom"></a>\n\n[x](#custom)\n')

    assert doc_links.broken_links(source, tmp_path) == []


@pytest.mark.parametrize(
    ("heading", "slug"),
    [
        ("Quick start", "quick-start"),
        ("Rule `OWL035`: restrictions", "rule-owl035-restrictions"),
        ("Why a run exits 2", "why-a-run-exits-2"),
        ("SARIF `partialFingerprints`", "sarif-partialfingerprints"),
        ("One ontology in several documents", "one-ontology-in-several-documents"),
        ("A_b - c", "a_b---c"),
        ("Données", "données"),
    ],
)
def test_the_slug_of_a_heading_is_the_one_github_gives(heading: str, slug: str) -> None:
    assert doc_links.github_slug(heading) == slug
