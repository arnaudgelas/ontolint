"""``scripts/mutation_layer.py``: what the mutation-driven tests kill that no other test kills (#318).

The runs cannot be made in a test.  What is tested is the reading of two ``gremlins.json`` files, on samples shaped as
pytest-gremlins 1.15 writes them (``killing_test`` is ``"unknown"`` under ``--gremlin-parallel``; ``selected_tests`` is
what was run against the mutant), and the reasoning itself: against a brute-force model of who kills what, the tests
the script calls necessary are only killers, and the tests it calls candidates are the only killer of nothing.
"""

# ruff: noqa: PLR2004

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

ROOT = Path(__file__).parent.parent


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("mutation_layer", ROOT / "scripts" / "mutation_layer.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["mutation_layer"] = module
    spec.loader.exec_module(module)
    return module


script = _script()

L1 = "tests/test_mutation_core.py::test_a"
L2 = "tests/test_coverage_gaps.py::test_b[x]"
L3 = "tests/test_mutation_rules.py::test_c"
L_UNUSED = "tests/test_mutation_rules.py::test_unused"
R1 = "tests/test_owl_specification.py::test_r1"
R2 = "tests/test_owl_specification.py::test_r2"


def _result(
    gremlin_id: str, status: str, selected: Sequence[str], line: int, path: str = "src/ontolint/x.py"
) -> dict[str, Any]:
    return {
        "gremlin_id": gremlin_id,
        "file_path": path,
        "line_number": line,
        "status": status,
        "operator": "comparison",
        "description": ">= to >",
        "killing_test": "unknown",
        "selected_tests": list(selected),
    }


def _write(tmp_path: Path, name: str, rows: Sequence[tuple[str, str, Sequence[str]]]) -> dict[str, Any]:
    path = tmp_path / name
    results = [_result(gid, status, selected, line) for line, (gid, status, selected) in enumerate(rows)]
    path.write_text(json.dumps({"summary": {}, "results": results}), encoding="utf-8")
    return script.load(path)


BASE = [
    ("g1", "zapped", [L1, R1]),  # layer-only below: one layer test selected, so L1 is its only killer
    ("g2", "zapped", [L1, L2, L3]),  # layer-only: three layer tests share it, undetermined
    ("g3", "zapped", [L2, R2]),  # the rest kills it too
    ("g4", "survived", [L3]),
    ("g5", "zapped", [L3, R1]),  # a timeout without the layer: unclear
]
WITHOUT = [
    ("g1", "survived", [R1]),
    ("g2", "survived", [R1]),
    ("g3", "zapped", [R2]),
    ("g4", "survived", []),
    ("g5", "timeout", [R1]),
]


def _reading(tmp_path: Path, **kwargs: Any) -> Any:
    return script.compare(_write(tmp_path, "b.json", BASE), _write(tmp_path, "w.json", WITHOUT), **kwargs)


def test_the_layer_only_mutants_are_those_zapped_in_the_baseline_and_surviving_without_the_layer(
    tmp_path: Path,
) -> None:
    reading = _reading(tmp_path)

    assert [m.gremlin_id for m in reading.layer_only] == ["g1", "g2"]
    assert (reading.zapped, reading.also_rest, reading.unclear, reading.not_zapped) == (4, 1, 1, 1)


def test_a_layer_test_alone_in_the_selection_of_a_layer_only_mutant_is_proven_necessary(tmp_path: Path) -> None:
    reading = _reading(tmp_path)

    assert reading.necessary == {L1: ["g1"]}
    assert reading.undetermined == [L2, L3]


def test_a_layer_test_selected_for_no_layer_only_mutant_is_the_only_killer_of_nothing(tmp_path: Path) -> None:
    reading = _reading(tmp_path, full_scope=True, collected=[L1, L2, L3, L_UNUSED, R1])

    assert reading.candidates == [L_UNUSED]
    assert reading.layer_tests_seen == 4


def test_without_the_layers_listing_only_the_tests_the_report_selected_are_judged(tmp_path: Path) -> None:
    reading = _reading(tmp_path, full_scope=True)

    assert reading.candidates == []  # L1, L2 and L3 are each selected for a layer-only mutant
    assert "--collect" in reading.candidates_note


def test_candidates_are_not_computed_for_a_narrowed_run(tmp_path: Path) -> None:
    reading = _reading(tmp_path, collected=[L1, L_UNUSED])

    assert reading.candidates is None
    assert "not declared full-scope" in reading.candidates_note


def test_a_layer_only_mutant_with_no_layer_test_selected_is_reported_as_a_disagreement(tmp_path: Path) -> None:
    base = _write(tmp_path, "b.json", [("g1", "zapped", [R1])])
    without = _write(tmp_path, "w.json", [("g1", "survived", [R1])])

    reading = script.compare(base, without)

    assert reading.without_layer_test == ["g1"]
    assert "the two runs disagree" in script.render(reading)


def test_reports_of_different_mutants_are_refused(tmp_path: Path) -> None:
    base = _write(tmp_path, "b.json", [("g1", "zapped", [L1]), ("g2", "zapped", [L1])])
    other = _write(tmp_path, "w.json", [("g1", "survived", [])])

    with pytest.raises(script.ReportError, match="different mutants"):
        script.compare(base, other)


def test_the_same_ids_on_other_source_are_refused(tmp_path: Path) -> None:
    base = _write(tmp_path, "b.json", [("g1", "zapped", [L1])])
    moved = tmp_path / "m.json"
    moved.write_text(json.dumps({"results": [_result("g1", "survived", [], line=9)]}), encoding="utf-8")

    with pytest.raises(script.ReportError, match="the source differs"):
        script.compare(base, script.load(moved))


def test_two_checkouts_of_one_commit_give_the_same_mutants(tmp_path: Path) -> None:
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    a.write_text(
        json.dumps({"results": [_result("g1", "zapped", [L1], 1, "/home/runner/work/ontolint/src/ontolint/x.py")]}),
        encoding="utf-8",
    )
    b.write_text(
        json.dumps({"results": [_result("g1", "survived", [], 1, "/Users/me/ontolint/src/ontolint/x.py")]}),
        encoding="utf-8",
    )

    reading = script.compare(script.load(a), script.load(b))

    assert [m.file_path for m in reading.layer_only] == ["src/ontolint/x.py"]


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        json.dumps({"results": []}),
        json.dumps([]),
        json.dumps({"results": [{"gremlin_id": "g1"}]}),
        json.dumps({"results": [{**_result("g1", "zapped", [], 1), "selected_tests": "tests/x.py::t"}]}),
    ],
)
def test_a_report_that_is_not_one_is_refused(tmp_path: Path, text: str) -> None:
    path = tmp_path / "bad.json"
    path.write_text(text, encoding="utf-8")

    with pytest.raises(script.ReportError):
        script.load(path)


def test_a_report_without_the_selected_tests_says_which_version_writes_them(tmp_path: Path) -> None:
    path = tmp_path / "old.json"
    entry = {k: v for k, v in _result("g1", "zapped", [], 1).items() if k != "selected_tests"}
    path.write_text(json.dumps({"results": [entry]}), encoding="utf-8")

    with pytest.raises(script.ReportError, match="pytest-gremlins 1.15"):
        script.load(path)


def test_the_same_id_twice_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "dup.json"
    path.write_text(
        json.dumps({"results": [_result("g1", "zapped", [], 1), _result("g1", "zapped", [], 2)]}), encoding="utf-8"
    )

    with pytest.raises(script.ReportError, match="twice"):
        script.load(path)


def test_the_layer_is_decided_by_the_file_of_the_test_not_by_its_name() -> None:
    assert script.in_layer("tests/test_mutation_core.py::test_x[a-b]", script.DEFAULT_LAYER)
    assert script.in_layer("tests/test_coverage_gaps.py::test_x", script.DEFAULT_LAYER)
    assert not script.in_layer("tests/test_owl_specification.py::test_mutation_core", script.DEFAULT_LAYER)
    assert script.in_layer("tests/test_owl_specification.py::test_x", ("tests/test_owl_*.py",))


def test_the_output_is_deterministic_and_says_what_it_cannot_say(tmp_path: Path) -> None:
    def text() -> str:
        return script.render(_reading(tmp_path, full_scope=True, collected=[L1, L2, L3, L_UNUSED]))

    out = text()

    assert out == text()
    assert "(**layer-only**) | 2 |" in out
    assert "2 of 4 zapped mutants (50.0%)" in out
    assert f"| `{L1}` | 1 |" in out
    assert f"* `{L_UNUSED}`" in out
    assert "A bound, not a verdict" in out
    assert "| one | 1 |" in out


def test_collect_expands_the_globs_and_reads_the_node_ids_sorted_and_unique(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "tests").mkdir()
    for name in ("test_mutation_b.py", "test_mutation_a.py", "test_other.py"):
        (tmp_path / "tests" / name).write_text("", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    seen: list[Sequence[str]] = []

    def runner(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        seen.append(argv)
        out = "tests/b.py::t2\ntests/a.py::t1\ntests/a.py::t1\n\n3 tests collected in 0.1s\n"
        return subprocess.CompletedProcess(argv, 0, out, "")

    assert script.collect_layer(("tests/test_mutation_*.py",), runner) == ["tests/a.py::t1", "tests/b.py::t2"]
    assert "--collect-only" in seen[0]
    assert list(seen[0][-2:]) == ["tests/test_mutation_a.py", "tests/test_mutation_b.py"]  # files, not the pattern
    assert "tests/test_mutation_*.py" not in seen[0]


def test_a_layer_that_matches_no_file_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)

    with pytest.raises(script.ReportError, match="no test file matches"):
        script.collect_layer(("tests/test_mutation_*.py",), lambda argv: subprocess.CompletedProcess(argv, 0, "", ""))


def test_a_failed_collection_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "x.py").write_text("", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    def runner(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 2, "", "boom")

    with pytest.raises(script.ReportError, match="status 2"):
        script.collect_layer(("x.py",), runner)


def _fake_git(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
    out = {"rev-parse": "abc123\n", "status": ""}[argv[1]]
    return subprocess.CompletedProcess(argv, 0, out, "")


def _tree(root: Path) -> Path:
    """A small repository layout: the code, the run configuration, one layer test and one other test."""
    for name, text in (
        ("src/ontolint/x.py", "X = 1\n"),
        ("pyproject.toml", "[project]\n"),
        ("uv.lock", "lock\n"),
        ("tests/test_mutation_core.py", "def test_a(): pass\n"),
        ("tests/test_owl_specification.py", "def test_r(): pass\n"),
    ):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def _sidecar(report: Path, root: Path, role: str, **kwargs: Any) -> dict[str, Any]:
    options: dict[str, Any] = {"role": role, "targets": "src/ontolint/x.py", "root": root, "runner": _fake_git}
    options.update(kwargs)
    sidecar = script.provenance(report, **options)
    script.sidecar_path(report).write_text(json.dumps(sidecar), encoding="utf-8")
    return sidecar


def _pair(tmp_path: Path, **second: Any) -> tuple[Path, Path, Path]:
    """Two reports and their sidecars, written on one tree; ``second`` changes what the second sidecar is told."""
    root = _tree(tmp_path / "repo")
    paths = []
    for name, rows in (("b.json", BASE), ("w.json", WITHOUT)):
        results = [_result(gid, status, selected, line) for line, (gid, status, selected) in enumerate(rows)]
        (tmp_path / name).write_text(json.dumps({"results": results}), encoding="utf-8")
        paths.append(tmp_path / name)
    _sidecar(paths[0], root, "baseline")
    _sidecar(paths[1], root, "without-layer", **second)
    return paths[0], paths[1], root


def _compare(base: Path, without: Path, *extra: str) -> int:
    return int(script.main(["compare", str(base), str(without), *extra]))


def test_main_prints_the_reading_and_exits_2_on_reports_that_do_not_match(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base, without, _root = _pair(tmp_path)
    other = tmp_path / "o.json"
    other.write_text(json.dumps({"results": [_result("g9", "survived", [], 0)]}), encoding="utf-8")
    baseline_sidecar = script.sidecar_path(base).read_text(encoding="utf-8")
    script.sidecar_path(other).write_text(baseline_sidecar.replace('"baseline"', '"without-layer"'), encoding="utf-8")
    tests = tmp_path / "tests.txt"
    tests.write_text("\n".join([L1, L2, L3, L_UNUSED]) + "\n", encoding="utf-8")

    assert _compare(base, without, "--full-scope", "--tests", str(tests)) == 0
    out = capsys.readouterr().out
    assert f"* `{L_UNUSED}`" in out
    assert out.startswith("# Mutation-driven layer")
    assert "Advisory:" in out
    assert "Provenance: pytest-gremlins" in out
    assert "commit abc123 in both" in out
    assert _compare(base, other) == 2
    assert _compare(base, tmp_path / "missing.json") == 2


def test_the_output_names_both_commits_when_the_content_is_identical_but_the_commits_differ(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base, without, root = _pair(tmp_path)

    def other_commit(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 0, "def456\n" if argv[1] == "rev-parse" else "", "")

    _sidecar(without, root, "without-layer", runner=other_commit)

    assert _compare(base, without) == 0
    assert "commits abc123 and def456 with identical content" in capsys.readouterr().out


# What must match between the two runs, and what may differ: each case changes one thing after the baseline's sidecar.
MISMATCHES = {
    "targets": ({"targets": "src/ontolint/y.py"}, "targets:"),
    "operators": ({"operators": "comparison"}, "operators:"),
    "layer": ({"layer": ("tests/test_other_*.py",)}, "layer"),
}


@pytest.mark.parametrize("case", sorted(MISMATCHES))
def test_a_run_made_with_other_options_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], case: str
) -> None:
    changed, expected = MISMATCHES[case]
    base, without, _root = _pair(tmp_path, **changed)

    assert _compare(base, without) == 2
    assert expected in capsys.readouterr().err


@pytest.mark.parametrize(
    ("relative", "key"),
    [
        ("src/ontolint/x.py", "src_sha256"),
        ("pyproject.toml", "config_sha256"),
        ("uv.lock", "config_sha256"),
        ("tests/test_owl_specification.py", "tests_outside_layer_sha256"),
        ("tests/test_mutation_core.py", "layer_sha256"),
    ],
)
def test_a_tree_that_changed_between_the_two_runs_is_refused_whichever_part_of_it_changed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], relative: str, key: str
) -> None:
    base, without, root = _pair(tmp_path)
    (root / relative).write_text("changed = True\n", encoding="utf-8")
    _sidecar(without, root, "without-layer")

    assert _compare(base, without) == 2
    err = capsys.readouterr().err
    assert f"{key}:" in err
    assert "not runs of one tree and one command" in err


def test_the_hashes_ignore_bytecode_caches_and_the_order_of_the_files(tmp_path: Path) -> None:
    base, _without, root = _pair(tmp_path)
    before = script.provenance(base, role="baseline", targets="t", root=root, runner=_fake_git)
    cache = root / "src" / "ontolint" / "__pycache__"
    cache.mkdir()
    (cache / "x.cpython-313.pyc").write_bytes(b"\0")
    (root / "tests" / ".hypothesis").mkdir()
    (root / "tests" / ".hypothesis" / "junk").write_text("x", encoding="utf-8")

    assert script.provenance(base, role="baseline", targets="t", root=root, runner=_fake_git) == before


def test_a_report_without_a_sidecar_is_refused_with_the_command_that_writes_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base, without, _root = _pair(tmp_path)
    script.sidecar_path(without).unlink()

    assert _compare(base, without) == 2
    err = capsys.readouterr().err
    assert "no provenance" in err
    assert "mutation_layer.py provenance" in err
    assert "--role without-layer" in err


def test_a_sidecar_of_another_report_or_role_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base, without, _root = _pair(tmp_path)

    assert _compare(without, base) == 2  # the two reports given in the other order: the roles are swapped
    assert "written for the" in capsys.readouterr().err
    results = [_result("g1", "zapped", [L1], 1)]
    without.write_text(json.dumps({"results": results}), encoding="utf-8")  # the report changed after its sidecar
    assert _compare(base, without) == 2
    assert "belongs to another" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("not json", "not a readable provenance file"),
        ("[1]", "not a provenance file of this script"),
        ('{"version": 1}', "not a provenance file of this script"),
    ],
)
def test_a_sidecar_that_is_not_one_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], text: str, message: str
) -> None:
    base, without, _root = _pair(tmp_path)
    script.sidecar_path(base).write_text(text, encoding="utf-8")

    assert _compare(base, without) == 2
    assert message in capsys.readouterr().err


def test_a_sidecar_of_another_version_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base, without, _root = _pair(tmp_path)
    data = json.loads(script.sidecar_path(base).read_text(encoding="utf-8"))
    data["version"] = 99
    script.sidecar_path(base).write_text(json.dumps(data), encoding="utf-8")

    assert _compare(base, without) == 2
    assert "provenance version 99" in capsys.readouterr().err


def test_the_provenance_command_writes_the_sidecar_beside_the_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    base, _without, root = _pair(tmp_path)
    script.sidecar_path(base).unlink()
    monkeypatch.setattr(script, "ROOT", root)
    monkeypatch.setattr(script, "provenance", lambda *a, **k: _real_provenance(*a, root=root, runner=_fake_git, **k))

    assert script.main(["provenance", str(base), "--role", "baseline", "--targets", "src/a.py, src/b.py"]) == 0
    assert "Wrote" in capsys.readouterr().out
    written = json.loads(script.sidecar_path(base).read_text(encoding="utf-8"))
    assert written["targets"] == ["src/a.py", "src/b.py"]
    assert written["role"] == "baseline"
    assert written["commit"] == "abc123"
    assert written["dirty"] is False


_real_provenance = script.provenance


def test_the_provenance_command_exits_2_on_an_unreadable_report_or_a_bad_role(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert script.main(["provenance", str(tmp_path / "none.json"), "--role", "baseline", "--targets", "t"]) == 2
    assert "mutation_layer:" in capsys.readouterr().err
    with pytest.raises(script.ReportError, match="the role is one of"):
        script.provenance(tmp_path / "x.json", role="both", targets="t")


def test_a_git_that_is_missing_or_fails_is_recorded_as_unknown(tmp_path: Path) -> None:
    base, _without, root = _pair(tmp_path)

    def missing(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError(argv[0])

    def failing(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 128, "", "not a repository")

    for runner in (missing, failing):
        sidecar = script.provenance(base, role="baseline", targets="t", root=root, runner=runner)
        assert sidecar["commit"] == "unknown"
        assert sidecar["dirty"] is None


def test_a_dirty_tree_is_recorded_without_refusing_it(tmp_path: Path) -> None:
    base, _without, root = _pair(tmp_path)

    def dirty(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 0, " M src/x.py\n" if argv[1] == "status" else "abc\n", "")

    assert script.provenance(base, role="baseline", targets="t", root=root, runner=dirty)["dirty"] is True


# The reasoning, against a brute-force model.  Each mutant has the tests selected for it and the subset of them that
# really fail under it (its killers).  Zapped in the baseline: it has a killer.  Zapped without the layer: a killer
# outside the layer.
LAYER_TESTS = [f"tests/test_mutation_m.py::t{n}" for n in range(5)]
REST_TESTS = [f"tests/test_other.py::t{n}" for n in range(5)]


@st.composite
def _worlds(draw: Any) -> list[tuple[list[str], set[str]]]:
    mutants = []
    for _ in range(draw(st.integers(1, 12))):
        selected = draw(st.lists(st.sampled_from(LAYER_TESTS + REST_TESTS), min_size=1, max_size=7, unique=True))
        killers = set(draw(st.lists(st.sampled_from(selected), max_size=len(selected), unique=True)))
        mutants.append((selected, killers))
    return mutants


@settings(max_examples=300, deadline=None)
@given(_worlds())
def test_what_the_script_calls_necessary_or_a_candidate_agrees_with_who_really_kills(
    world: list[tuple[list[str], set[str]]],
) -> None:
    base_rows = []
    without_rows = []
    for number, (selected, killers) in enumerate(world):
        zapped = bool(killers)
        survives_without = not any(test in killers for test in selected if test in REST_TESTS)
        base_rows.append(_result(f"g{number}", "zapped" if zapped else "survived", selected, number))
        without_rows.append(_result(f"g{number}", "survived" if survives_without else "zapped", [], number))
    base = {r["gremlin_id"]: _mutant(r) for r in base_rows}
    without = {r["gremlin_id"]: _mutant(r) for r in without_rows}

    reading = script.compare(base, without, ("tests/test_mutation_*.py",), full_scope=True, collected=LAYER_TESTS)

    only_killer_of_something = {next(iter(killers)) for _s, killers in world if len(killers) == 1}
    assert set(reading.necessary) <= only_killer_of_something  # necessary means it really is a sole killer
    assert not set(reading.candidates or ()) & only_killer_of_something  # a candidate is the sole killer of nothing


def _mutant(entry: dict[str, Any]) -> Any:
    return script.Mutant(
        gremlin_id=entry["gremlin_id"],
        file_path=entry["file_path"],
        line_number=entry["line_number"],
        operator=entry["operator"],
        description=entry["description"],
        status=entry["status"],
        selected=tuple(entry["selected_tests"]),
    )
