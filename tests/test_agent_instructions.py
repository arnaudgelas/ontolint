"""``AGENTS.md`` and ``CLAUDE.md`` name files that exist and commands that parse: an agent follows them literally."""

from __future__ import annotations

import re
import shlex
import tomllib
from pathlib import Path

import doc_links

from ontolint.cli import build_parser

ROOT = Path(__file__).parent.parent
AGENTS = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
PATH = re.compile(r"(?:src|tests|docs|scripts|action)/[\w./-]*|[\w-]+\.(?:py|yml|csv|md)")
BESIDE = ROOT / "src" / "ontolint"  # the table gives the modules of the package after the first by their name alone


def _commands() -> list[list[str]]:
    block = AGENTS.split("```bash\n", 1)[1].split("```", 1)[0]
    return [shlex.split(line, comments=True) for line in block.splitlines() if line]


def test_every_path_the_instructions_name_exists() -> None:
    spans = [*re.findall(r"`([^`\n]+)`", AGENTS), *(word for command in _commands() for word in command)]
    named = [path for span in spans for path in PATH.findall(span)]

    assert "tests/test_architecture.py" in named and "scripts/gate.py" in named
    assert [path for path in named if not (ROOT / path).exists() and not (BESIDE / path).exists()] == []


def test_the_links_resolve() -> None:
    assert doc_links.broken_links(ROOT / "AGENTS.md", ROOT) == []


def test_the_commands_use_uv_and_options_that_exist() -> None:
    gate = (ROOT / "scripts" / "gate.py").read_text(encoding="utf-8")
    groups = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["dependency-groups"]

    for command in _commands():
        assert command[0] == "uv"
        if "scripts/gate.py" in command:
            assert all(f'"{option}"' in gate for option in command if option.startswith("--"))
        if command[1] == "sync":
            assert command[3] in groups
        if command[2] == "ontolint":
            build_parser().parse_args(command[3:])


def test_claude_code_reads_the_same_instructions() -> None:
    """Claude Code reads ``AGENTS.md`` by itself only where there is no ``CLAUDE.md``, so this one must import it."""
    assert (ROOT / "CLAUDE.md").read_text(encoding="utf-8").splitlines()[0] == "@AGENTS.md"
