"""``docs/validation/maintainer-requests.md`` stays true to the recorded counts and the pinned corpus (#330).

The page holds three requests meant to be posted on other people's repositories.  The tests keep what each one states
exact: the total of its run, every ``(RULE, n)`` it cites, the upstream commit it checks out and the command it runs are
those of ``rule-counts.json`` and the corpus manifest, so a change of the counts or of a pin fails here before a stale
request is sent.
"""

from __future__ import annotations

import json
import re
import shlex
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
VALIDATION = ROOT / "docs" / "validation"
PAGE = (VALIDATION / "maintainer-requests.md").read_text(encoding="utf-8")
COUNTS = json.loads((VALIDATION / "rule-counts.json").read_text(encoding="utf-8"))["runs"]
SOURCES = {s["id"]: s for s in json.loads((VALIDATION / "metric-corpus.json").read_text(encoding="utf-8"))["sources"]}
REQUESTS = {  # section heading prefix -> (source id, run name)
    "CCO": ("cco-umbrella", "umbrella"),
    "EMMO": ("emmo", "closure"),
    "automatce": ("automatce-edit", "closure"),
}
CITED = re.compile(r"\((?P<rule>[A-Z]+\d{3}), (?P<count>\d+)\b")
ONTOLINT_PIN = re.compile(r"git\+https://github\.com/arnaudgelas/ontolint@(?P<sha>[0-9a-f]{40})")


def _section(name: str) -> str:
    match = re.search(rf"^## {name}: (?P<body>.*?)(?=^## |\Z)", PAGE, re.MULTILINE | re.DOTALL)
    assert match, f"no section for {name}"
    return match["body"]


def _recorded(source: str, run: str) -> Counter[str]:
    total: Counter[str] = Counter()
    for file in COUNTS[f"{source}/{run}"]["files"].values():
        total.update(file["counts"])
    return total


def _command(body: str) -> list[str]:
    """The ``ontolint`` invocation of the request's code block, as arguments after the program name."""
    block = re.search(r"^> ```\n(?P<code>.*?)^> ```", body, re.MULTILINE | re.DOTALL)
    assert block, "no command block"
    code = "\n".join(line.removeprefix("> ").removeprefix(">") for line in block["code"].splitlines())
    words = shlex.split(code.replace("\\\n", " "))
    return words[words.index("ontolint") + 1 :]


@pytest.mark.parametrize("name", REQUESTS)
def test_a_request_states_the_recorded_total_and_counts_of_its_run(name: str) -> None:
    body = _section(name)
    recorded = _recorded(*REQUESTS[name])

    assert f"That run reports {sum(recorded.values())} findings." in body
    cited = {(m["rule"], int(m["count"])) for m in CITED.finditer(body)}
    assert cited, "a request cites no rule count"
    assert {(rule, count) for rule, count in cited if recorded[rule] != count} == set()


@pytest.mark.parametrize("name", REQUESTS)
def test_a_request_checks_out_the_pinned_commit_and_runs_the_manifest_command(name: str) -> None:
    body = _section(name)
    source_id, run_name = REQUESTS[name]
    source = SOURCES[source_id]
    (run,) = (r for r in source["runs"] if r["name"] == run_name)

    assert f"git checkout {source['commit']}" in body
    assert f"https://github.com/{source['repository']} " in body
    args = (arg.replace("{root}/", "").replace("{root}", ".") for arg in run["args"])  # run from the clone's root
    expected = [*run["inputs"], *args, "--fail-on", "never"]
    assert _command(body) == expected


def test_every_request_installs_ontolint_from_one_commit() -> None:
    pins = {m["sha"] for m in ONTOLINT_PIN.finditer(PAGE)}

    assert len(pins) == 1
    assert len(ONTOLINT_PIN.findall(PAGE)) == len(REQUESTS)
