"""Negative controls for the linear-time tests: a pytest plugin that adds a quadratic cost to one guarded callable.

``assert_linear`` (``tests/timing_support.py``) fails a scan whose quadratic part is at least 0.8 of its linear work at
the large size.  A control checks that a test really sees such a part: it wraps the callable the test guards and adds
``BASE`` loop iterations at the first size it sees (at least ``min_size``), times the square of the size relative to
that one.  With the control installed, the test must fail; ``scripts/run_timing_controls.py`` runs each control
against its tests and says which do (#338, #361).  The controls began as the reviewers' plugins on PR #358.

    CONTROL=<name> [BASE=<iterations>] PYTHONPATH=tests uv run pytest -p timing_controls --no-cov -p no:randomly <test>

:data:`CONTROLS` names every control; :data:`ROWS` in the runner pairs each with the tests that guard it.  The added
work runs in the calling thread, which is what the helper's clock measures.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from types import ModuleType
from typing import Any

import pytest

BASE = int(os.environ.get("BASE", "4000000"))
Size = Callable[..., int]


def burn(iterations: int) -> int:
    """Busy work in the calling thread: what a rescan or a backtracking loop would cost."""
    total = 0
    for i in range(iterations):
        total += i
    return total


def quadratic(size: Size, min_size: int = 0) -> Callable[..., None]:
    """A cost of ``BASE * (n / n0) ** 2`` iterations, ``n0`` the first size of at least ``min_size`` it sees."""
    reference: list[int] = []

    def cost(*args: Any, **kwargs: Any) -> None:  # noqa: ANN401 -- whatever the wrapped callable takes
        n = size(*args, **kwargs)
        if n < min_size:
            return
        if not reference:
            reference.append(n)
        burn(int(BASE * (n / reference[0]) ** 2))

    return cost


def held() -> Callable[..., None]:
    """A rescan of everything a stream holds on every write: per write, a cost linear in the text held behind an open
    authority.  The count lives on the stream itself, so it ends with the stream and no other one inherits it."""
    factor = float(os.environ.get("HELD_FACTOR", "4e-4"))

    def cost(stream: Any, text: str) -> None:  # noqa: ANN401 -- the stream under test
        stream._held_chars = (stream._held_chars if stream._open else 0) + len(text)  # noqa: SLF001
        burn(int(stream._held_chars * factor))  # noqa: SLF001

    return cost


def _first(*args: Any, **_kwargs: Any) -> int:  # noqa: ANN401 -- the wrapped callable's arguments
    return len(args[0])


@dataclass(frozen=True)
class Control:
    """Where a control wraps: ``module`` (a module name, or the name a test module is imported under) and ``attribute``
    (``Class.method`` for a method), and the cost it adds."""

    module: str
    attribute: str
    cost: Callable[[], Callable[..., None]]


REDACTION = ("redact_userinfo", "redact_rendered", "has_userinfo", "userinfo_password", "userinfo_without_password")
CONTROLS: dict[str, Control] = {
    **{name: Control("test_redaction", name, lambda: quadratic(_first)) for name in REDACTION},
    "stream_scan": Control(
        "ontolint.redaction", "RedactingStream.write", lambda: quadratic(lambda _s, text: len(text))
    ),
    "stream_held": Control("ontolint.redaction", "RedactingStream.write", held),
    "sniff": Control("test_syntax", "sniff", lambda: quadratic(lambda data: min(len(data), 4096))),
    "build_source_index": Control("ontolint.source_locations", "build_source_index", lambda: quadratic(_first)),
    "_scan": Control("ontolint.source_locations", "_scan", lambda: quadratic(_first)),
    "_json_id_values": Control("ontolint.source_locations", "_json_id_values", lambda: quadratic(_first)),
    "_metashacl_lines": Control(
        "ontolint.adapters.shacl", "_metashacl_lines", lambda: quadratic(lambda report, _sg: len(report), 100)
    ),
}
"""Every control, by name: the callable each guarded test times, or the name the test module imported it under."""


def _module(name: str) -> ModuleType:
    """The module ``name``, or the test module imported under a dotted name that ends with it."""
    found = sys.modules.get(name) or next((m for key, m in list(sys.modules.items()) if key.endswith("." + name)), None)
    if found is None:
        raise LookupError(f"module {name} is not imported; run the control with a test of that module")
    return found


def install(name: str) -> None:
    """Wrap the callable of control ``name`` with its cost; an unknown name raises :class:`KeyError`."""
    control = CONTROLS[name]
    owner: Any = _module(control.module)
    *path, attribute = control.attribute.split(".")
    for part in path:
        owner = getattr(owner, part)
    original = getattr(owner, attribute)
    cost = control.cost()

    def wrapped(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 -- passed through unchanged
        cost(*args, **kwargs)
        return original(*args, **kwargs)

    wrapped.__name__ = getattr(original, "__name__", attribute)
    setattr(owner, attribute, wrapped)


@pytest.hookimpl(trylast=True)
def pytest_collection_finish(session: pytest.Session) -> None:  # noqa: ARG001 -- the hook's signature
    """After collection the test modules are imported, so their names can be wrapped."""
    if name := os.environ.get("CONTROL"):
        install(name)
