"""A rule's category is declared once, in the packaged catalogue (issue #240).

``category`` reaches ``--list-rules``, ``--explain``, the SARIF rule properties, the generated rule documents and the
report's catalogue hash.  It used to be written in the catalogue (twice), in every rule module and in per-family sets of
exact rules, with tests checking that the copies agreed.  The module that declares a rule no longer says: this test
changes the category of every rule in a copy of the package and runs the copy, so a rule module that still carried its
own category would keep the old one and fail it.
"""

from __future__ import annotations

import csv
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import ontolint
from ontolint import catalogue
from ontolint.catalogue import category_of

PACKAGE = Path(ontolint.__file__).resolve().parent
CATALOGUE = PACKAGE / "data" / "rule_catalogue.csv"
ROTATED = {"heuristic": "deterministic", "deterministic": "context-dependent", "context-dependent": "heuristic"}
PROBE = """
import json
import ontolint
from ontolint.rules.specs import RULE_SPECS

print(json.dumps({"file": ontolint.__file__, "categories": {s.rule_id: s.category for s in RULE_SPECS}}))
"""


def test_every_rule_category_follows_the_catalogue(tmp_path: Path) -> None:
    copy = tmp_path / "ontolint"
    shutil.copytree(PACKAGE, copy, ignore=shutil.ignore_patterns("__pycache__"))
    with CATALOGUE.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    for row in rows:
        row["category"] = ROTATED[row["category"]]
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(rows[0]), quoting=csv.QUOTE_ALL, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    (copy / "data" / "rule_catalogue.csv").write_text(out.getvalue(), encoding="utf-8")

    result = subprocess.run(  # noqa: S603 - the interpreter running the tests, on a literal program
        [sys.executable, "-c", PROBE],
        env={**os.environ, "PYTHONPATH": str(tmp_path)},
        capture_output=True,
        text=True,
        check=True,
        cwd=tmp_path,
    )
    reported = json.loads(result.stdout)
    assert Path(reported["file"]).resolve().parent == copy.resolve()
    expected = {row["rule_id"]: row["category"] for row in rows}
    categories = reported["categories"]
    assert categories
    assert categories == {rule_id: expected[rule_id] for rule_id in categories}


def test_a_rule_the_catalogue_does_not_list_has_no_category() -> None:
    with pytest.raises(KeyError, match="ZZZ999"):
        category_of("ZZZ999")


def test_a_category_outside_the_closed_set_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(catalogue, "_categories", lambda: {"ZZZ001": "deterministc"})
    with pytest.raises(ValueError, match="deterministc"):
        category_of("ZZZ001")
