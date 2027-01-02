"""Which options ``--compare-quality`` takes (#406): it uses three, refuses some, and says which others it ignores.

A comparison reads two saved snapshots and lints nothing, so a lint option has no effect there.  Releases up to 0.21.0
accepted such an option and said nothing.  This release warns on stderr and changes nothing else: the same stdout, the
same files, the same exit status.  The classification below must name every option of the parser, so a new option fails
:func:`test_every_option_is_classified` until somebody decides what a comparison does with it.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from ontolint import main
from ontolint.cli import build_parser

FIXTURES = Path(__file__).parent / "fixtures" / "quality"
USAGE = TOOL_FAILURE = 2

ACCEPTED = {"--compare-quality", "--format", "--output"}
REFUSED = {"--also-write", "--write-quality-snapshot", "--quality-baseline", "--write-dqv"}
ELSEWHERE = {
    "--timing",  # a check of its own (#267, #536)
    "--help",  # these answer before any run
    "--version",
    "--list-rules",
}
# Every option a comparison ignores, with a value for the ones that take one.
IGNORED: dict[str, tuple[str, ...]] = {
    "--shapes": ("missing.ttl",),
    "--shapes-from-profile": ("missing.ttl",),
    "--follow-imports": (),
    "--catalog": ("missing.xml",),
    "--import-dir": ("missing",),
    "--import-root": ("missing",),
    "--pattern-library": ("missing",),
    "--base": ("https://example.test/",),
    "--module-annotation": ("ex:module",),
    "--module-by": ("namespace",),
    "--config": ("missing.json",),
    "--baseline": ("missing.json",),
    "--write-baseline": ("written.json",),
    "--fail-on-stale-baseline": (),
    "--language": ("en",),
    "--depth-limit": ("3",),
    "--inheritance-limit": ("3",),
    "--soup-limit": ("3",),
    "--subclass-limit": ("3",),
    "--max-input-bytes": ("1",),
    "--max-triples": ("1",),
    "--max-parse-seconds": ("1",),
    "--max-validation-seconds": ("1",),
    "--owl-profile": ("EL",),
    "--convert-with-robot": (),
    "--robot-image": ("ontolint-robot:1.9.11",),  # the default value, given
    "--robot-timeout": ("120",),  # likewise
    "--measurements": (),
    "--sarif-fingerprints": (),
    "--fail-on": ("warning",),
    "--profile": ("strict",),
    "--select": ("NO_SUCH_RULE",),
    "--ignore": ("NO_SUCH_RULE",),
    "--explain": ("",),  # with a rule it explains the rule; an empty one is no question, and the comparison runs
}

Run = Callable[..., tuple[int, str, str]]


def warning(*names: str) -> str:
    return (
        f"TOOL002: warning: --compare-quality compares two saved snapshots and ignores {', '.join(names)}; "
        "a later release refuses a comparison with such an option (exit 2)\n"
    )


@pytest.fixture
def run(capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Run:
    """Run the CLI in an empty directory that holds only the two snapshots, ``old.json`` and ``new.json``."""
    monkeypatch.chdir(tmp_path)

    def _run(*argv: str) -> tuple[int, str, str]:
        code = main(list(argv))
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    for source, target in (("before.ttl", "old.json"), ("after.ttl", "new.json")):
        assert _run(str(FIXTURES / source), "--write-quality-snapshot", target)[0] == 0
    return _run


COMPARE = ("--compare-quality", "old.json", "new.json")


def files(directory: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in directory.iterdir()}


def test_every_option_is_classified() -> None:
    """A new option must be put in one of the sets above, and every option is spelled as its destination."""
    options = {action.dest: action.option_strings for action in build_parser()._actions if action.option_strings}
    groups = (ACCEPTED, REFUSED, ELSEWHERE, set(IGNORED))
    assert sorted(name for group in groups for name in group) == sorted(f"--{d.replace('_', '-')}" for d in options)
    for dest, names in options.items():  # the warning derives the name of an option from its destination
        assert f"--{dest.replace('_', '-')}" in names


@pytest.mark.parametrize("extra", [(), ("--format", "text"), ("--format", "json"), ("--format", "markdown")])
def test_the_options_a_comparison_uses_give_no_warning(run: Run, tmp_path: Path, extra: tuple[str, ...]) -> None:
    code, out, err = run(*COMPARE, *extra)
    assert (code, err) == (0, "")  # the pair holds a regression: a comparison informs, it does not gate
    assert "regressed" in out
    assert run(*COMPARE, *extra, "--output", "trend") == (0, "", "")
    assert (tmp_path / "trend").read_text(encoding="utf-8") == out


@pytest.mark.parametrize("option", IGNORED)
def test_an_ignored_option_changes_nothing_but_a_warning_on_stderr(run: Run, tmp_path: Path, option: str) -> None:
    plain, before = run(*COMPARE), files(tmp_path)
    assert run(*COMPARE, option, *IGNORED[option]) == (plain[0], plain[1], warning(option))
    assert files(tmp_path) == before


@pytest.mark.parametrize(
    ("argv", "names"),
    [
        (("--conf", "x.json"), ["--config"]),
        (("--config=x.json",), ["--config"]),
        (("--conf=x.json",), ["--config"]),
        (("--select", "A", "--select=B", "--sel", "C"), ["--select"]),
        (("--fail-on", "never", "--select", "A", "--config", "x"), ["--config", "--fail-on", "--select"]),
        (("--base=--select",), ["--base"]),  # a value that looks like an option is not one
        (("--config", ""), ["--config"]),  # given, although empty
        (("--write-dqv", ""), ["--write-dqv"]),  # refused with a file; without one it was never used
        (("--output", "", "--format=text"), []),
    ],
    ids=["abbreviated", "equals", "both", "repeated", "several", "option-like-value", "empty", "empty-refused", "used"],
)
def test_the_warning_names_each_ignored_option_once_however_it_was_written(
    run: Run, argv: tuple[str, ...], names: list[str]
) -> None:
    plain = run(*COMPARE)
    expected = (*plain[:2], warning(*names) if names else "")
    assert run(*COMPARE, *argv) == expected
    assert run(*argv, *COMPARE) == expected


def test_the_arguments_of_the_process_are_read_when_none_are_passed(
    run: Run, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["ontolint", *COMPARE, "--config", "x.json"])
    assert run(*COMPARE)[2] == ""  # arguments passed to main win
    assert main() == 0
    assert capsys.readouterr().err == warning("--config")


@pytest.mark.parametrize("snapshot", ["gone.json", "broken.json"])
def test_an_unusable_snapshot_is_still_a_tool_failure(run: Run, tmp_path: Path, snapshot: str) -> None:
    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    plain = run("--compare-quality", "old.json", snapshot)
    assert plain[0] == TOOL_FAILURE and plain[2].startswith(f"TOOL001: quality snapshot {snapshot} cannot be used")
    with_option = run("--compare-quality", "old.json", snapshot, "--config", "x.json")
    assert with_option == (TOOL_FAILURE, "", warning("--config") + plain[2])


@pytest.mark.parametrize("option", sorted(REFUSED))
def test_a_refused_option_is_still_refused_first(
    run: Run, tmp_path: Path, capsys: pytest.CaptureFixture[str], option: str
) -> None:
    value = "json=f.json" if option == "--also-write" else "f.json"
    before = files(tmp_path)
    with pytest.raises(SystemExit) as exit_:
        run(*COMPARE, option, value, "--config", "x.json")
    assert exit_.value.code == USAGE
    assert "TOOL002" not in capsys.readouterr().err
    assert files(tmp_path) == before


def test_timing_is_not_named_by_this_warning(run: Run, capsys: pytest.CaptureFixture[str]) -> None:
    """``--timing`` has a check of its own, which warns or refuses (#536); it must never be silent, nor said twice."""
    try:
        err = run(*COMPARE, "--timing")[2]
    except SystemExit:
        err = capsys.readouterr().err
    assert "--timing" in err and "compares two saved snapshots" not in err


def test_a_lint_run_gives_no_such_warning(run: Run) -> None:
    assert "--compare-quality" not in run(str(FIXTURES / "before.ttl"), "--select", "LEX001", "--fail-on", "never")[2]


def test_with_no_stderr_the_warning_is_dropped_and_stdout_keeps_its_bytes(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    plain = run(*COMPARE)
    monkeypatch.setattr(sys, "stderr", None)  # as Python sets it when the descriptor is closed (`2>&-`)
    assert run(*COMPARE, "--config", "x.json")[:2] == plain[:2]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows reports a closed pipe as OSError (EINVAL)")
@pytest.mark.usefixtures("run")
def test_with_no_reader_on_stderr_the_comparison_is_delivered_with_its_exit_status() -> None:
    def compare(*extra: str) -> tuple[int, bytes]:
        read_end, write_end = os.pipe()
        os.close(read_end)  # before the run starts, so the write of the warning fails
        try:
            command = [sys.executable, "-m", "ontolint", *COMPARE, *extra]
            done = subprocess.run(command, stdout=subprocess.PIPE, stderr=write_end, check=False)  # noqa: S603
        finally:
            os.close(write_end)
        return done.returncode, done.stdout

    plain = compare()
    assert plain[0] == 0 and plain[1]
    assert compare("--config", "x.json") == plain
