"""The guarded scans are linear by an operation count, whatever the clock says (#463).

:data:`CALLERS` lists every test that decides with ``assert_linear`` and says what else, if anything, holds its scan
linear.  A caller listed with an operation count has its cases in :data:`CASES`: the same scan on the same kind of
input, at a size of hundreds to thousands of characters and at four times that, counted by
``tests/operation_counts.py``.  Its counts are exact, so a scan that becomes quadratic fails on every run.

Two kinds of control show that a count can fail: the added cost of ``tests/timing_controls.py``, which the clock checks
are tried with too, and :data:`DEFECTS`, real ways to lose the linear scan, most of them once in this repository.
"""

from __future__ import annotations

import ast
import importlib.util
import inspect
import io
import json
import re
import sys
import textwrap
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import test_redaction
import test_source_locations
import test_syntax
import timing_controls
from operation_counts import assert_count_linear, counted, instructions, reading, replace_patterns
from rdflib import Graph, URIRef
from rdflib.term import Node
from timing_support import SIZE_FACTOR

from ontolint import redaction, source_locations, syntax
from ontolint.adapters import shacl

TESTS = Path(__file__).parent
EX = "https://example.test/onto#"

COUNT = "operation count"
CALLERS = {
    "test_redaction.py::test_the_scan_is_linear": COUNT,
    "test_redaction.py::test_the_stream_holds_lines_behind_an_open_authority_in_linear_time": COUNT,
    "test_redaction.py::test_the_stream_scan_is_linear": COUNT,
    "test_region_ends.py::test_finding_the_ends_of_a_long_xml_line_is_linear": COUNT,
    "test_region_ends.py::test_finding_the_ends_in_a_long_turtle_file_is_linear": COUNT,
    "test_region_ends.py::test_finding_the_ends_in_a_long_jsonld_file_is_linear": COUNT,
    "test_shapes_not_well_formed.py::test_the_cost_is_linear_in_the_number_of_results": COUNT,
    "test_source_locations.py::test_the_scan_is_linear_on_a_long_word_outside_strings": COUNT,
    "test_source_locations.py::test_the_scan_is_linear_on_long_runs_of_dots": COUNT,
    "test_syntax.py::test_sniff_is_linear_on_a_run_of_hashes_after_a_brace": COUNT,
    "test_timing_controls.py::test_a_control_makes_a_linear_callable_fail_the_ratio": (
        "clock only, because it tests that the clock check sees a control; no scan of ontolint is timed"
    ),
    "test_timing_support.py": "clock only, because these tests are about the clock check itself",
}
"""Each caller of ``assert_linear`` (``file::test``, or a file for all its tests): :data:`COUNT`, or ``clock only,
because ...``.  The clock check stays beside a count: what a count does not see is said in ``operation_counts.py``."""


@dataclass(frozen=True)
class Case:
    """A scan and how to make its input.  ``scan`` takes the input and, where it needs more than that, ``rest``."""

    caller: str
    name: str
    module: ModuleType  # whose reading is counted
    size: int
    prepare: Callable[[int], tuple[Any, ...]]  # the arguments of ``scan``; its texts are counted
    scan: Callable[..., object]

    @property
    def id(self) -> str:
        return f"{self.caller.split('::')[1]}[{self.name}]"


def _inputs(test: Callable[..., None]) -> list[tuple[str, Callable[[int], str]]]:
    """The names and builders of the inputs that the clock check ``test`` is parametrized with."""
    mark = next(m for m in test.pytestmark if m.args[0] == "build")  # type: ignore[attr-defined]
    return list(zip(mark.kwargs["ids"], mark.args[1], strict=True))


def _written(*texts: str) -> None:
    stream = redaction.RedactingStream(io.StringIO())
    for text in texts:
        stream.write(text)
    stream.drain()


def _held(lines: int) -> tuple[str, ...]:
    return "see https://example.test\n", *["a note without an end of authority\n"] * lines, "/x\n"


def _located(data: bytes, fmt: str, graph: Graph) -> None:
    index = source_locations.build_source_index(data, fmt, "file:///a", graph)
    assert index.locations, index.problem


def _xml(count: int) -> tuple[bytes, str, Graph]:
    head = f'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:e="{EX}">'
    text = head + "".join(f'<e:K rdf:about="{EX}k{i:04}"/>' for i in range(count)) + "</rdf:RDF>"
    return text.encode(), "xml", Graph().parse(data=text, format="xml")


def _word(suffix: str, letters: int) -> tuple[bytes, str, Graph]:
    statement = 'ex:A ex:p "x"@' + "a" * letters + " . ex:B a ex:A ."
    text = "@prefix ex: <https://example.test/> .\n" + (statement if suffix == "ttl" else f"{{ {statement} }}")
    graph = Graph()  # by hand: a dataset for TriG adds nothing to what is counted
    graph.bind("ex", "https://example.test/")
    graph.add((URIRef("https://example.test/A"), URIRef("https://example.test/p"), URIRef("https://example.test/B")))
    return text.encode(), "turtle" if suffix == "ttl" else "trig", graph


def _turtle(count: int) -> tuple[str, str, str, set[Node], dict[str, str]]:
    body = "".join(f"ex:s{i:04} ex:p ex:o{i:04}, <{EX}n{i:04}> ; ex:q _:b{i:04} .\n" for i in range(count))
    nodes: set[Node] = {URIRef(f"{EX}{name}{i:04}") for i in range(count) for name in "son"}
    return f"@prefix ex: <{EX}> .\n{body}", "turtle", "", nodes, {"ex": EX}


def _jsonld(count: int) -> tuple[str, object]:
    text = json.dumps([{"@id": f"{EX}n{i:04}", "@type": f"{EX}K"} for i in range(count)])
    return text, json.loads(text, object_pairs_hook=source_locations._Pairs)  # noqa: SLF001


def _spans(text: str, document: object) -> None:
    lines = source_locations._Lines(text)  # noqa: SLF001
    for _value, start, stop in source_locations._json_id_values(text, document, "file:///a.jsonld"):  # noqa: SLF001
        lines.span(start, stop)


def _report(count: int) -> tuple[Graph, Graph]:
    from pyshacl.entrypoints import meta_validate  # noqa: PLC0415 -- what _metashacl_verdict calls

    shapes = "".join(f":P{i:04} a sh:PropertyShape ; sh:minCount 1 .\n" for i in range(count))
    prefixes = f"@prefix : <{EX}> .\n@prefix sh: <http://www.w3.org/ns/shacl#> .\n"
    sg = Graph().parse(data=prefixes + shapes, format="turtle")
    _conforms, report, _ = meta_validate(sg, inference="none", advanced=True, abort_on_first=False)
    assert isinstance(report, Graph)
    return report, sg


def _redacting(entry: str) -> Callable[[str], object]:
    def scan(text: str) -> object:
        return getattr(test_redaction, entry)(text)  # looked up when called: a control may wrap it

    return scan


REGION = "test_region_ends.py::test_finding_the_ends_"
LOCATION = "test_source_locations.py::test_the_scan_is_linear_on_"
CASES = [
    *(
        Case(f"test_redaction.py::{test.__name__}", f"{entry}-{name}", redaction, 1, lambda n, b=build: (b(n),), scan)
        for entry in timing_controls.REDACTION
        for test, scan in ((test_redaction.test_the_scan_is_linear, _redacting(entry)),)
        for name, build in _inputs(test)
    ),
    *(
        Case("test_redaction.py::test_the_stream_scan_is_linear", name, redaction, 1, lambda n, b=b: (b(n),), _written)
        for name, b in _inputs(test_redaction.test_the_stream_scan_is_linear)
    ),
    Case(
        "test_redaction.py::test_the_stream_holds_lines_behind_an_open_authority_in_linear_time",
        "held",
        redaction,
        50,
        _held,
        _written,
    ),
    Case(f"{REGION}of_a_long_xml_line_is_linear", "xml", source_locations, 50, _xml, _located),
    Case(
        f"{REGION}in_a_long_turtle_file_is_linear",
        "turtle",
        source_locations,
        50,
        _turtle,
        lambda *args: source_locations._scan(*args),  # noqa: PLW0108, SLF001 -- looked up when called
    ),
    Case(f"{REGION}in_a_long_jsonld_file_is_linear", "jsonld", source_locations, 50, _jsonld, _spans),
    *(
        Case(
            f"{LOCATION}a_long_word_outside_strings", suffix, source_locations, 1_000, partial(_word, suffix), _located
        )
        for suffix in ("ttl", "trig")
    ),
    *(
        Case(
            f"{LOCATION}long_runs_of_dots",
            name,
            source_locations,
            500,
            lambda n, b=build: (b(n), "turtle", "", {URIRef(f"{test_source_locations.EX}a")}, {"ex": EX}),
            lambda *args: source_locations._scan(*args),  # noqa: PLW0108, SLF001 -- looked up when called
        )
        for name, build in _inputs(test_source_locations.test_the_scan_is_linear_on_long_runs_of_dots)
    ),
    Case(
        "test_shapes_not_well_formed.py::test_the_cost_is_linear_in_the_number_of_results",
        "results",
        shacl,
        30,
        _report,
        lambda report, sg: shacl._metashacl_lines(report, sg),  # noqa: PLW0108, SLF001 -- looked up when called
    ),
    Case(
        "test_syntax.py::test_sniff_is_linear_on_a_run_of_hashes_after_a_brace",
        "hashes",
        syntax,
        syntax.SNIFF_BYTES // SIZE_FACTOR,
        lambda n: (b"{" + b"#" * (n - 1),),
        lambda data: test_syntax.sniff(data),  # noqa: PLW0108 -- looked up when called
    ),
]


def _counts(case: Case, size: int) -> dict[str, int]:
    args = case.prepare(size)
    # The reading comes first: its steps have a budget, and a pattern that backtracks exponentially would not end in re.
    with reading(case.module) as work:
        case.scan(*(counted(arg, work) for arg in args))
    read = sum(len(arg) for arg in args if isinstance(arg, str | bytes))
    assert work.characters + work.taken >= read, "the scan reads its input where the counts see it"
    executed = instructions(lambda: case.scan(*args))
    return {"instructions": executed, "characters": work.characters, "regular expression steps": work.taken}


def _check(case: Case) -> None:
    assert_count_linear(_counts(case, case.size), _counts(case, case.size * SIZE_FACTOR), case.id)


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.id)
def test_the_operation_counts_are_linear(case: Case) -> None:
    _check(case)


# --- the table is complete ------------------------------------------------------------------------


def _uses(path: Path) -> set[str]:
    """The tests of ``path`` (``file::test``) that name ``assert_linear``, under any name it was imported as."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = {"assert_linear"} | {
        alias.asname
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
        if alias.name == "assert_linear" and alias.asname
    }
    return {
        f"{path.name}::{getattr(top, 'name', '<module>')}"
        for top in tree.body
        for node in ast.walk(top)
        if (isinstance(node, ast.Name) and node.id in names) or (isinstance(node, ast.Attribute) and node.attr in names)
    }


def test_every_caller_of_assert_linear_is_in_the_table() -> None:
    used = {use for path in TESTS.rglob("*.py") if path.name != "timing_support.py" for use in _uses(path)}
    whole = {name for name in CALLERS if "::" not in name}
    assert {use.partition("::")[0] if use.partition("::")[0] in whole else use for use in used} == set(CALLERS)


@pytest.mark.parametrize(
    "source",
    [
        "from timing_support import assert_linear\ndef test_a():\n    assert_linear(f, g)\n",
        "from timing_support import assert_linear as linear\ndef test_a():\n    linear(f, g)\n",
        "import timing_support\nasync def test_a():\n    timing_support.assert_linear(f, g)\n",
        "import timing_support as t\nclass test_a:\n    def test_b(self):\n        partial(t.assert_linear, f)(g)\n",
    ],
)
def test_a_caller_is_found_however_it_names_the_helper(tmp_path: Path, source: str) -> None:
    path = tmp_path / "test_x.py"
    path.write_text(source, encoding="utf-8")
    assert _uses(path) == {"test_x.py::test_a"}


def test_every_entry_is_an_operation_count_with_cases_or_says_why_it_has_none() -> None:
    assert {caller for caller, how in CALLERS.items() if how == COUNT} == {case.caller for case in CASES}
    assert all(how == COUNT or how.startswith("clock only, because ") for how in CALLERS.values())


# --- each count can fail --------------------------------------------------------------------------


def _rows() -> tuple[tuple[str, str], ...]:
    path = TESTS.parent / "scripts" / "run_timing_controls.py"
    spec = importlib.util.spec_from_file_location("timing_controls_rows", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # a dataclass looks its module up
    spec.loader.exec_module(module)
    return module.ROWS


ROWS = _rows()


def _case(caller: str, name: str = "") -> Case:
    """The case of ``caller`` called ``name``, or its first when no name is given."""
    return next(case for case in CASES if case.caller == caller and name in {"", case.name})


def test_every_caller_with_a_count_has_a_control() -> None:
    controlled = {test.removeprefix("tests/").partition("[")[0] for _, test in ROWS}
    assert {caller for caller, how in CALLERS.items() if how == COUNT} <= controlled


@pytest.mark.parametrize(("control", "test"), ROWS, ids=[f"{c}-{t.split('::')[1]}" for c, t in ROWS])
def test_a_quadratic_control_fails_the_count(monkeypatch: pytest.MonkeyPatch, control: str, test: str) -> None:
    caller, _, name = test.removeprefix("tests/").rstrip("]").partition("[")
    wrapped = timing_controls.CONTROLS[control]
    owner: Any = sys.modules[wrapped.module]
    *path, attribute = wrapped.attribute.split(".")
    for part in path:
        owner = getattr(owner, part)
    monkeypatch.setattr(owner, attribute, getattr(owner, attribute))  # so that the wrapper is taken off again
    monkeypatch.setattr(timing_controls, "BASE", 5_000)
    monkeypatch.setenv("HELD_FACTOR", "0.1")
    timing_controls.install(control)
    with pytest.raises(AssertionError, match=r" instructions against \d+: .*x, over 4x"):
        _check(_case(caller, name))


@dataclass(frozen=True)
class Defect:
    """A way to lose the linear scan: ``old`` replaced by ``new`` in the pattern or the code of ``name``."""

    module: ModuleType
    name: str
    old: str
    new: str
    case: Case
    seen: str  # what the failure says


ANCHOR = r"(?<![A-Za-z0-9+.\-])"
SCAN = "test_redaction.py::test_the_scan_is_linear"
STEPS = "regular expression steps"  # a ratio, or over the budget of the larger run
DEFECTS = {
    # An unanchored scheme restarts at every letter of a run (CodeQL py/polynomial-redos).
    "mask-not-anchored": Defect(
        redaction, "_MASKED_AUTHORITY", ANCHOR, "", _case(SCAN, "redact_userinfo-scheme-run"), STEPS
    ),
    "rules-not-anchored": Defect(
        redaction, "_AUTHORITY", ANCHOR, "", _case(SCAN, "userinfo_password-scheme-run"), STEPS
    ),
    # One read after the digits and signs that start a run restarts at each of them.
    "anchored-by-letters": Defect(
        redaction, "_MASKED_AUTHORITY", ANCHOR, "(?<![A-Za-z])", _case(SCAN, "has_userinfo-digit-run"), STEPS
    ),
    "relative-not-anchored": Defect(
        redaction, "_MASKED_AUTHORITY", r"(?<![\w+.\-%])", "", _case(SCAN, "redact_rendered-relative-run"), STEPS
    ),
    # Authorities that end at the same delimiter each look for it again.
    "end-not-kept": Defect(
        redaction,
        "_authorities",
        "if begin >= end:",
        "if True:",
        _case(SCAN, "userinfo_without_password-nested-special"),
        STEPS,
    ),
    "tail-not-anchored": Defect(
        redaction, "_SCHEME_TAIL", ANCHOR, "", _case("test_redaction.py::test_the_stream_scan_is_linear"), STEPS
    ),
    "held-lines-read-again": Defect(
        redaction,
        "RedactingStream.write",
        "if self._open and",
        "if False and",
        _case("test_redaction.py::test_the_stream_holds_lines_behind_an_open_authority_in_linear_time"),
        STEPS,
    ),
    # A position counted from the start of the line, or of the text, for each element.
    "column-from-the-line-start": Defect(
        source_locations,
        "_ByteCursor.move",
        'len(self.data[self.offset : offset].decode("utf-8"))',
        'len(self.data[self.offset : offset].decode("utf-8")) + 0 * len(self.data[:offset].decode("utf-8"))',
        _case(f"{REGION}of_a_long_xml_line_is_linear"),
        " characters against ",
    ),
    "line-by-counting-turtle": Defect(
        source_locations,
        "_Lines.location",
        "bisect.bisect_right(self.starts, index)",
        "sum(1 for start in self.starts if start <= index)",
        _case(f"{REGION}in_a_long_turtle_file_is_linear"),
        " instructions against ",
    ),
    "json-read-from-the-start": Defect(
        source_locations,
        "_json_id_values",
        "_key, index = decoder.raw_decode(text, index)",
        "decoder.raw_decode(text); _key, index = decoder.raw_decode(text, index)",
        _case(f"{REGION}in_a_long_jsonld_file_is_linear"),
        " characters against ",
    ),
    # A long word is tried as a prefixed name again at each of its letters.
    "word-not-skipped": Defect(
        source_locations,
        "_past_non_term",
        "index + 1 if match is None else match.end()",
        "index + 1",
        _case(f"{LOCATION}a_long_word_outside_strings"),
        STEPS,
    ),
    "dots-in-a-nested-repeat": Defect(
        source_locations,
        "_PREFIXED_NAME",
        r"(?:\.++",
        r"(?:(?:\.+)+",
        _case(f"{LOCATION}long_runs_of_dots", "trailing"),
        "over the budget",
    ),
    "shapes-read-for-each-result": Defect(
        shacl,
        "_metashacl_lines",
        "path_node, property_shapes)",
        "path_node, property_shape_nodes(sg))",
        _case("test_shapes_not_well_formed.py::test_the_cost_is_linear_in_the_number_of_results"),
        " instructions against ",
    ),
    # A comment that need not end at its line break splits a run of "#" in every way (CodeQL py/redos).
    "comment-without-its-end": Defect(
        syntax,
        "_GRAPH_BLOCK",
        r"#[^\n]*\n)",
        r"#[^\n]*)",
        _case("test_syntax.py::test_sniff_is_linear_on_a_run_of_hashes_after_a_brace"),
        "over the budget",
    ),
}


def _replaced(text: str, old: str, new: str) -> str:
    assert old in text, "the defect no longer applies: write it for the code as it is now"
    return text.replace(old, new)


def _introduce(patch: pytest.MonkeyPatch, defect: Defect) -> None:
    *path, name = defect.name.split(".")
    owner: Any = defect.module
    for part in path:
        owner = getattr(owner, part)
    value = getattr(owner, name)
    if isinstance(value, re.Pattern):
        worse = re.compile(_replaced(value.pattern, defect.old, defect.new), value.flags)
        replace_patterns(patch, defect.module, lambda pattern: worse if pattern is value else pattern)
        return
    source = _replaced(textwrap.dedent(inspect.getsource(value)), defect.old, defect.new)
    found: dict[str, Any] = {}
    exec(compile(f"from __future__ import annotations\n{source}", "<defect>", "exec"), vars(defect.module), found)  # noqa: S102
    patch.setattr(owner, name, found[name])


@pytest.mark.parametrize("defect", DEFECTS.values(), ids=DEFECTS)
def test_a_lost_linear_scan_fails_its_count(monkeypatch: pytest.MonkeyPatch, defect: Defect) -> None:
    _introduce(monkeypatch, defect)
    with pytest.raises(AssertionError, match=defect.seen):
        _check(defect.case)


def test_every_caller_with_a_count_has_a_defect() -> None:
    assert {d.case.caller for d in DEFECTS.values()} == {c for c, how in CALLERS.items() if how == COUNT}
