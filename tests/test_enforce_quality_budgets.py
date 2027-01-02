"""``enforce_quality_budgets``: a budget gate that a selection cannot drop (issue #213).

Decision 2 of issue #153 keeps ``TOOL002`` as the only sign that ``--profile``, ``--select``, ``--ignore`` or
``ignored_rules`` dropped METRIC014, so a CI job could lose its gate unseen.  A policy that sets
``"enforce_quality_budgets": true`` makes the budgets mandatory: a run that does not select METRIC014 is a configuration
failure, ``TOOL001: configuration failed: BudgetGateDropped``, exit 2, before any input is read.  The default is false,
and a policy without the key behaves as before.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from ontolint import cli, main
from ontolint.policy import BUDGET_RULES, Policy, PolicyBudgetError
from ontolint.rules.registry import RuleRegistry, default_registry

KITCHEN = str(Path(__file__).parent / "fixtures" / "kitchen_sink.ttl")
BUDGET = {"class_definition_coverage": {"minimum": 0.99}}
FAILURE = 2


def _policy(tmp_path: Path, **extra: Any) -> Path:
    path = tmp_path / "policy.json"
    path.write_text(json.dumps({"quality_budgets": BUDGET, "enforce_quality_budgets": True, **extra}), encoding="utf-8")
    return path


def _run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    capsys.readouterr()
    code = main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


# --- the policy key ---------------------------------------------------------------------------------------------


def test_the_key_is_off_by_default_and_is_not_an_unknown_key() -> None:
    assert Policy().enforce_quality_budgets is False
    policy = Policy.from_mapping({"quality_budgets": BUDGET, "enforce_quality_budgets": True})
    assert policy.enforce_quality_budgets is True and policy.unknown_keys == ()
    assert Policy.from_mapping({"quality_budgets": BUDGET}).enforce_quality_budgets is False


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"quality_budgets": BUDGET, "enforce_quality_budgets": "yes"}, "must be true or false"),
        ({"quality_budgets": BUDGET, "enforce_quality_budgets": 1}, "must be true or false"),
        ({"enforce_quality_budgets": True}, "sets no budget to enforce"),
        ({"quality_budgets": {}, "enforce_quality_budgets": True}, "sets no budget to enforce"),
        (
            {"quality_budgets": BUDGET, "enforce_quality_budgets": True, "ignored_rules": ["METRIC014"]},
            "ignores METRIC014",
        ),
    ],
)
def test_a_contradictory_or_malformed_key_is_a_policy_error(data: dict[str, Any], message: str) -> None:
    with pytest.raises(PolicyBudgetError, match=message):
        Policy.from_mapping(data)


def test_false_with_no_budget_is_fine() -> None:
    assert Policy.from_mapping({"enforce_quality_budgets": False}).enforce_quality_budgets is False


# --- the run ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "argv",
    [("--profile", "minimal"), ("--ignore", "METRIC014"), ("--select", "LEX"), ("--ignore", "METRIC")],
    ids=" ".join,
)
def test_a_selection_that_drops_metric014_fails_the_run_instead_of_warning(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], argv: tuple[str, ...]
) -> None:
    code, out, err = _run(capsys, "--config", str(_policy(tmp_path)), *argv, KITCHEN)
    assert (code, out) == (FAILURE, "")
    assert err.startswith("TOOL001: configuration failed: BudgetGateDropped: the policy sets enforce_quality_budgets")
    assert "TOOL002" not in err and "Traceback" not in err


def test_the_failure_comes_before_any_input_is_read(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = _run(capsys, "--config", str(_policy(tmp_path)), "--select", "LEX", str(tmp_path / "gone.ttl"))
    assert code == FAILURE and "BudgetGateDropped" in err and "INPUT001" not in err


def test_the_default_selection_runs_the_budgets_and_gates(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = _run(capsys, "--config", str(_policy(tmp_path)), "--format", "json", KITCHEN)
    assert code == 1 and err == ""
    assert any(f["rule"] == "METRIC014" for f in json.loads(out)["findings"])


@pytest.mark.parametrize("argv", [("--select", "METRIC014"), ("--select", "METRIC"), ("--profile", "strict")])
def test_a_selection_that_keeps_metric014_is_accepted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], argv: tuple[str, ...]
) -> None:
    code, _, err = _run(capsys, "--config", str(_policy(tmp_path)), *argv, KITCHEN)
    assert code == 1 and "BudgetGateDropped" not in err


def test_without_the_key_a_dropped_gate_is_still_only_a_notice(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "policy.json"
    path.write_text(json.dumps({"quality_budgets": BUDGET}), encoding="utf-8")
    code, _, err = _run(capsys, "--config", str(path), "--select", "METRIC001", KITCHEN)
    assert code == 0 and "TOOL002: warning" in err and "BudgetGateDropped" not in err


def test_a_policy_enforcing_budgets_that_does_not_exist_for_this_run_is_unaffected_without_budgets(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "policy.json"
    path.write_text(json.dumps({"enforce_quality_budgets": False}), encoding="utf-8")
    code, _, err = _run(capsys, "--config", str(path), "--select", "LEX", KITCHEN)
    assert err == "" and code in (0, 1)


# --- which rules evaluate the budgets is the registry's answer (#507) -------------------------------------------------

GOV020 = "GOV020: policy file rejected: enforce_quality_budgets is true but ignored_rules ignores {}"
REFUSED = (
    "TOOL001: configuration failed: BudgetGateDropped: the policy sets enforce_quality_budgets, but {} selected for "
    "this run (--profile, --select or --ignore); {} would be checked\n"
)
WARNED = (
    "TOOL002: warning: the policy sets quality_budgets, but {} selected for this run "
    "(--profile, --select, --ignore or ignored_rules); {} is checked.\n"
)


def _mark(monkeypatch: pytest.MonkeyPatch, *rules: str) -> None:
    """Run the command line on a registry of its own, where exactly ``rules`` evaluate the budgets."""
    specs = [replace(s, evaluates_budgets=s.rule_id in rules) for s in default_registry().all()]
    monkeypatch.setattr(cli, "default_registry", lambda: RuleRegistry(specs))


def _gate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], *argv: str, enforce: bool, ignored: tuple[str, ...] = ()
) -> tuple[int, str]:
    config = _policy(tmp_path, enforce_quality_budgets=enforce, ignored_rules=list(ignored))
    code, _, err = _run(capsys, "--config", str(config), *argv, KITCHEN)
    return code, err


def test_a_policy_read_without_a_registry_knows_the_budget_rules_of_the_catalogue() -> None:
    assert frozenset(default_registry().budget_rules()) == BUDGET_RULES


def test_the_messages_of_the_catalogue(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _gate(tmp_path, capsys, enforce=True, ignored=("METRIC014",)) == (
        FAILURE,
        GOV020.format("METRIC014, which evaluates them\n"),
    )
    assert _gate(tmp_path, capsys, "--ignore", "METRIC014", enforce=True) == (
        FAILURE,
        REFUSED.format("METRIC014 is not", "no budget"),
    )
    warned = WARNED.format("METRIC014 is not", "no budget")
    assert _gate(tmp_path, capsys, "--ignore", "METRIC014", enforce=False)[1] == warned
    assert _gate(tmp_path, capsys, enforce=False, ignored=("METRIC014",))[1] == warned


def test_both_checks_follow_the_attribute_to_another_rule(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _mark(monkeypatch, "LEX004")

    code, err = _gate(tmp_path, capsys, enforce=True, ignored=("LEX004",))
    assert code == FAILURE and GOV020.format("LEX004, which evaluates them\n") in err
    assert _gate(tmp_path, capsys, "--ignore", "LEX004", enforce=True) == (
        FAILURE,
        REFUSED.format("LEX004 is not", "no budget"),
    )
    warned = WARNED.format("LEX004 is not", "no budget")
    assert _gate(tmp_path, capsys, "--ignore", "LEX004", enforce=False)[1] == warned
    assert _gate(tmp_path, capsys, enforce=False, ignored=("LEX004",))[1] == warned

    for enforce in (True, False):  # METRIC014 is now a rule like any other
        assert _gate(tmp_path, capsys, enforce=enforce, ignored=("METRIC014",)) == (1, "")
        assert _gate(tmp_path, capsys, "--ignore", "METRIC014", enforce=enforce) == (1, "")


def test_with_several_budget_rules_the_run_must_keep_every_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Any of them may be the only one that checks a given bound, so a run that drops one drops part of the gate."""
    _mark(monkeypatch, "METRIC014", "LEX004")

    assert _gate(tmp_path, capsys, enforce=True) == (1, "")
    for dropped in ("LEX004", "METRIC014"):
        _, err = _gate(tmp_path, capsys, enforce=True, ignored=(dropped,))
        assert GOV020.format(f"{dropped}, which evaluates them\n") in err
        assert _gate(tmp_path, capsys, "--ignore", dropped, enforce=True) == (
            FAILURE,
            REFUSED.format(f"{dropped} is not", "not every budget"),
        )
        warned = WARNED.format(f"{dropped} is not", "not every budget")
        assert _gate(tmp_path, capsys, enforce=False, ignored=(dropped,))[1] == warned
    _, err = _gate(tmp_path, capsys, enforce=True, ignored=("METRIC014", "LEX004"))
    assert GOV020.format("LEX004 and METRIC014, which evaluate them\n") in err
    both = WARNED.format("LEX004 and METRIC014 are not", "no budget")
    assert _gate(tmp_path, capsys, "--ignore", "LEX004", enforce=False, ignored=("METRIC014",))[1] == both


def test_without_a_budget_rule_no_run_checks_the_budgets(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _mark(monkeypatch)
    none = "no rule that evaluates them is"
    assert _gate(tmp_path, capsys, enforce=True) == (FAILURE, REFUSED.format(none, "no budget"))
    assert _gate(tmp_path, capsys, enforce=False)[1] == WARNED.format(none, "no budget")
