"""``docs/validation/maintainer-requests.md`` stays true to the recorded counts and the pinned corpus (#330).

The page holds three requests meant to be posted on other people's repositories.  The tests keep what each draft (the
quoted ``>`` lines of its section) states exact:

* the total of its run, its title's count, and every ``(RULE, n)`` it cites are those of ``rule-counts.json``; a rule
  named without a count is one of a short list per draft, and a count written another way (``LEX020: 15``) fails;
* every commit it names is the upstream pin of ``metric-corpus.json`` or the one ontolint commit the drafts install
  (the ``uvx`` pin, the review links and the short form in the prose);
* the command it runs is the manifest's run.

So a change of the counts or of a pin fails here before a stale request is sent.  Not checked: the IRIs, labels and file
locations, and the sub-counts in the prose ("19 of them", "20 of the 26"); they need a run of the corpus
(``scripts/corpus.py fetch`` and the request's command), as the page's steps say.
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
UNCOUNTED = {  # rules a draft names without a "(RULE, n)": one finding each, grouped in one item
    "CCO": frozenset({"GOV004", "ONT005", "GOV017"}),
    "EMMO": frozenset(),
    "automatce": frozenset(),
}
RULE = re.compile(r"\b[A-Z]{3,6}\d{3}\b")
CITED = re.compile(r"\((?P<rule>[A-Z]{3,6}\d{3}), (?P<count>\d+)[):]")
NUMBERED = re.compile(r"\b(?P<rule>[A-Z]{3,6}\d{3})\b\W{0,3}\d")  # a rule ID followed by a number, in any form
ONTOLINT = "arnaudgelas/ontolint"
ONTOLINT_PIN = re.compile(rf"git\+https://github\.com/{ONTOLINT}@(?P<sha>[0-9a-f]{{40}})")
SHA = re.compile(r"\b[0-9a-f]{40}\b")
REVIEW_LINK = re.compile(rf"https://github\.com/{ONTOLINT}/blob/([0-9a-f]+)/docs/validation/closure-review\.md")
SHORT_SHA = re.compile(r"`(?P<sha>[0-9a-f]{7,12})`")


def _section(name: str) -> str:
    match = re.search(rf"^## {name}: (?P<body>.*?)(?=^## |\Z)", PAGE, re.MULTILINE | re.DOTALL)
    assert match, f"no section for {name}"
    return match["body"]


def _draft(name: str) -> str:
    """The text to post: the quoted lines of the section, without the quote marks."""
    lines = (line for line in _section(name).splitlines() if line.startswith(">"))
    return "\n".join(line.removeprefix("> ").removeprefix(">") for line in lines)


def _recorded(source: str, run: str) -> Counter[str]:
    total: Counter[str] = Counter()
    for file in COUNTS[f"{source}/{run}"]["files"].values():
        total.update(file["counts"])
    return total


def _command(draft: str) -> list[str]:
    """The ``ontolint`` invocation of the draft's code block, as arguments after the program name."""
    block = re.search(r"^```\n(?P<code>.*?)^```", draft, re.MULTILINE | re.DOTALL)
    assert block, "no command block"
    words = shlex.split(block["code"].replace("\\\n", " "))
    return words[words.index("ontolint") + 1 :]


def _ontolint_pin() -> str:
    (pin,) = {m["sha"] for m in ONTOLINT_PIN.finditer(PAGE)}
    return pin


@pytest.mark.parametrize("name", REQUESTS)
def test_a_request_states_the_recorded_total_and_counts_of_its_run(name: str) -> None:
    draft = _draft(name)
    recorded = _recorded(*REQUESTS[name])

    assert f"That run reports {sum(recorded.values())} findings." in draft
    cited = {(m["rule"], int(m["count"])) for m in CITED.finditer(draft)}
    assert cited, "a request cites no rule count"
    assert {(rule, count) for rule, count in cited if recorded[rule] != count} == set()


@pytest.mark.parametrize("name", REQUESTS)
def test_every_rule_a_request_names_is_cited_with_its_count_or_listed_as_uncounted(name: str) -> None:
    draft = _draft(name)
    cited = {m["rule"] for m in CITED.finditer(draft)}

    assert set(RULE.findall(draft)) - cited == UNCOUNTED[name]
    assert UNCOUNTED[name].isdisjoint(cited)
    malformed = {m.group() for m in NUMBERED.finditer(draft)} - {
        m.group()[1:] for m in re.finditer(rf"\({NUMBERED.pattern}", draft)
    }
    assert {text for text in malformed if not CITED.search(f"({text}")} == set(), "a count not written as (RULE, n)"


@pytest.mark.parametrize("name", REQUESTS)
def test_a_title_that_counts_findings_counts_the_ones_asked_about(name: str) -> None:
    draft = _draft(name)
    recorded = _recorded(*REQUESTS[name])
    title = re.search(r"\*\*Title:\*\* .*?(?P<count>\d+) findings", draft)
    cited = {m["rule"]: int(m["count"]) for m in CITED.finditer(draft)}  # a rule may be cited twice, counted once
    asked = sum(cited.values()) + sum(recorded[r] for r in UNCOUNTED[name])

    if title:
        assert int(title["count"]) == asked
        assert f"These {asked} are the ones I am asking about" in draft


@pytest.mark.parametrize("name", REQUESTS)
def test_a_request_checks_out_the_pinned_commit_and_runs_the_manifest_command(name: str) -> None:
    draft = _draft(name)
    source_id, run_name = REQUESTS[name]
    source = SOURCES[source_id]
    (run,) = (r for r in source["runs"] if r["name"] == run_name)

    assert f"git checkout {source['commit']}" in draft
    assert f"Measured at commit `{source['commit']}`" in draft
    assert f"https://github.com/{source['repository']} " in draft
    args = (arg.replace("{root}/", "").replace("{root}", ".") for arg in run["args"])  # run from the clone's root
    expected = [*run["inputs"], *args, "--fail-on", "never"]
    assert _command(draft) == expected


@pytest.mark.parametrize("name", REQUESTS)
def test_every_commit_a_request_names_is_its_upstream_pin_or_the_ontolint_pin(name: str) -> None:
    draft = _draft(name)
    upstream = SOURCES[REQUESTS[name][0]]["commit"]
    pin = _ontolint_pin()

    assert set(SHA.findall(draft)) == {upstream, pin}
    assert {m["sha"] for m in SHORT_SHA.finditer(draft) if not pin.startswith(m["sha"])} == set()
    reviews = REVIEW_LINK.findall(draft)
    assert reviews == [pin]


def test_every_request_installs_ontolint_from_one_commit() -> None:
    assert len(ONTOLINT_PIN.findall(PAGE)) == len(REQUESTS)
    assert _ontolint_pin()
