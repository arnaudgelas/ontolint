"""Rule-engine coordinator: builds the run context, runs rule families, de-duplicates and sorts."""

from __future__ import annotations

import contextlib
import shutil
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path

from rdflib import BNode, Graph, Literal

from .adapters.robot import inspect_image, robot_profile_issues
from .adapters.shacl import (
    ShaclResult,
    ShapesNotWellFormed,
    bounded_shacl_issues,
    bounded_shacl_results,
    shacl_issues,
    shacl_results,
)
from .context import GraphContext
from .models import (
    ExecutionStatus,
    Finding,
    ImageRecord,
    Requirement,
    RuleBackend,
    RuleExecution,
    RuleSpec,
    RunResult,
    UnsupportedKind,
)
from .policy import Policy
from .profiles import is_opt_in
from .redaction import redact_userinfo
from .reporting import SEVERITY_ORDER
from .rules.builtin import RULE_MODULES, module_name, module_runners, module_specs
from .rules.registry import RuleRegistry, default_registry
from .rules.runtime import RuleContext
from .rules.support import ntriples_literal, stable_blank_id
from .timing import Recorder
from .worker import WorkerFailed, is_timeout

type RuleFamily = Callable[[RuleContext], None]

# Execution order is part of the observable contract (first emission wins de-duplication).
# Keys match ``RuleSpec.module``; the order comes from ``rules.builtin.RULE_MODULES``.
FAMILY_RUNNERS: dict[str, RuleFamily] = module_runners()
# Modules whose rules are all opt-in never run unless a selection names them.
OPT_IN_MODULES: frozenset[str] = frozenset(
    module_name(m) for m in RULE_MODULES if all(is_opt_in(spec.family) for spec in module_specs(m))
)
# Modules whose rules all need a shapes graph report on its shapes: their blank nodes are named in it.
SHAPES_MODULES: frozenset[str] = frozenset(
    module_name(m) for m in RULE_MODULES if all(spec.requires is Requirement.SHAPES for spec in module_specs(m))
)


@dataclass(frozen=True)
class RobotRequest:
    """An explicit request for ROBOT OWL-profile validation of an ontology file.

    ``inspect`` reads the image the run used (:func:`~ontolint.adapters.robot.inspect_image`); the command line passes
    one cached for the whole invocation, so ``docker image inspect`` runs once per run, not once per file.
    """

    ontology: Path
    profile: str
    image: str = "ontolint-robot:1.9.11"
    timeout: int = 120
    inspect: Callable[[str, int], ImageRecord] = inspect_image


def build_context(graph: Graph, shapes_graph: Graph | None, policy: Policy) -> RuleContext:
    """Index ``graph`` once and bundle it with ``policy`` for rule execution."""
    graph_context = GraphContext.build(
        graph, base=policy.base, imported_ontologies=policy.imported_ontologies, root_terms=policy.root_terms
    )
    return RuleContext(graph, shapes_graph, policy, graph_context)


def sort_findings(findings: list[Finding]) -> list[Finding]:
    """Order by severity, then rule, focus and message."""
    return sorted(findings, key=lambda x: (SEVERITY_ORDER.index(x.severity), x.rule, x.focus, x.message))


def _run_family(module: str, family: RuleFamily, ctx: RuleContext) -> None:
    """Run one rule module, naming blank nodes in the graph its findings are about."""
    if module in SHAPES_MODULES:
        with ctx.naming_shapes():
            family(ctx)
    else:
        family(ctx)


def run_rules(ctx: RuleContext) -> list[Finding]:
    """Run every rule family against ``ctx`` and return its sorted, de-duplicated findings."""
    for name, family in FAMILY_RUNNERS.items():
        if name not in OPT_IN_MODULES:
            _run_family(name, family, ctx)
    return sort_findings(ctx.findings)


def _not_run(spec: RuleSpec, ctx: RuleContext, robot: RobotRequest | None) -> RuleExecution | None:
    """Return a skipped/unsupported record when ``spec`` cannot run; never a silent pass.

    Every ``unsupported`` decided here is of the environment kind: it is decided before the input reaches a backend,
    from what the machine has, so it is never about the input (ADR 0001 section 4, #372).
    """
    skipped, unsupported = ExecutionStatus.SKIPPED, ExecutionStatus.UNSUPPORTED
    reason: tuple[ExecutionStatus, str] | None = None
    if spec.rule_id in ctx.policy.ignored_rules:
        reason = skipped, "ignored by policy"
    elif spec.backend is RuleBackend.CLI:
        reason = skipped, "emitted by the command-line front end on input or tool failure, not by the engine"
    elif spec.requires is Requirement.SHAPES and ctx.shapes is None:
        reason = skipped, "no SHACL shapes graph was supplied"
    elif spec.requires is Requirement.OWL_PROFILE and robot is None:
        reason = skipped, "OWL profile validation was not requested"
    elif spec.requires is Requirement.PATTERN_LIBRARY and ctx.policy.library is None:
        reason = skipped, "no pattern library was supplied (--pattern-library)"
    elif spec.backend is RuleBackend.PYSHACL and find_spec("pyshacl") is None:
        reason = unsupported, "pySHACL is not installed"
    elif spec.backend is RuleBackend.ROBOT_DOCKER and shutil.which("docker") is None:
        reason = unsupported, "the docker executable was not found on PATH"
    if reason is None:
        return None
    kind = UnsupportedKind.ENVIRONMENT if reason[0] is unsupported else None
    return RuleExecution(spec.rule_id, reason[0], reason[1], unsupported_kind=kind)


def _failure(exc: Exception) -> str:
    """``<ExceptionType>: <message>``; a failure inside a worker names the worker's exception, as in process."""
    if isinstance(exc, WorkerFailed):
        return f"{exc.cause_type}: {exc.detail}"
    return f"{type(exc).__name__}: {exc}"


def _failed(rule_id: str, exc: Exception) -> RuleExecution:
    """The ``failed`` record of an adapter's exception.

    A shapes graph that breaks SHACL-SHACL is not a crash: its detail is the one-line summary and its lines are the
    execution's ``results``, which a failure inside a validation worker reports as the text it raised (the summary,
    then one result per line).
    """
    if isinstance(exc, ShapesNotWellFormed):
        return RuleExecution(rule_id, ExecutionStatus.FAILED, exc.summary, exc.results, timed_out=False)
    if isinstance(exc, WorkerFailed) and exc.cause_type == ShapesNotWellFormed.__name__:
        summary, *results = exc.detail.split("\n")
        return RuleExecution(rule_id, ExecutionStatus.FAILED, summary, tuple(results), timed_out=False)
    return RuleExecution(rule_id, ExecutionStatus.FAILED, _failure(exc), timed_out=is_timeout(exc))


def _validate(data: Graph, shapes: Graph, seconds: float | None) -> list[Finding]:
    """Validate in this process, or with ``max_validation_seconds`` in a worker stopped at the budget."""
    if seconds is None:
        return shacl_issues(data, shapes)
    return bounded_shacl_issues(data, shapes, seconds)


def _validate_results(data: Graph, shapes: Graph, seconds: float | None) -> list[ShaclResult]:
    """:func:`_validate`, each finding with the foci of the results nested in its ``sh:detail``."""
    if seconds is None:
        return shacl_results(data, shapes)
    return bounded_shacl_results(data, shapes, seconds)


def _shacl_with_background(ctx: RuleContext) -> list[Finding]:
    """Validate ``ctx.g``, merged with the SHACL-only background when there is one.

    The background (the ontology the shapes import) only supplies context, such as the classes of
    vocabulary individuals: results about nodes that only the background mentions are not findings of
    the linted file.  A node the linted file mentions anywhere is its own, as an object too: a shape
    with ``sh:targetObjectsOf`` focuses on nodes that need not be subjects of anything.  A finding is kept
    when its focus is the file's, or the focus of any result nested in its ``sh:detail`` is: SHACL
    reports an ``sh:node`` violation on the referencing node, which may be the background's, while its
    nested result is the cause in the linted file.  The nested foci are read from the report at every depth,
    not from the evidence, which keeps eight levels; a finding whose walk ran over its budget is kept, since
    nothing shows that it is the background's alone.  A finding's focus and the nested foci are masked
    (:mod:`ontolint.redaction`), so the file's nodes are compared masked too, each spelled as the finding
    or the evidence spells a term (the evidence writes a literal in N-Triples).
    """
    assert ctx.shapes is not None  # noqa: S101 -- _not_run rules out SHACL without shapes.
    seconds = ctx.policy.max_validation_seconds
    if ctx.shacl_background is None:
        return _validate(ctx.g, ctx.shapes, seconds)
    data = ctx.g | ctx.shacl_background
    own: set[str] = set()  # as a finding names its focus
    spelled: set[str] = set()  # as evidence spells a term
    for n in {node for s, _p, o in ctx.g for node in (s, o)}:
        name = stable_blank_id(data, n) if isinstance(n, BNode) else redact_userinfo(str(n))
        own.add(name)
        spelled.add(redact_userinfo(ntriples_literal(n)) if isinstance(n, Literal) else name)
    return [
        result.finding
        for result in _validate_results(data, ctx.shapes, seconds)
        if result.finding.focus in own or not result.complete or not spelled.isdisjoint(result.foci)
    ]


def _run_adapter(spec: RuleSpec, ctx: RuleContext, robot: RobotRequest | None) -> tuple[RuleExecution, list[Finding]]:
    """Run the SHACL or ROBOT adapter, converting any exception into a ``failed`` record."""
    try:
        if spec.backend is RuleBackend.PYSHACL and ctx.shapes is not None:
            found = _shacl_with_background(ctx)
        elif robot is not None:
            found = robot_profile_issues(robot.ontology, robot.profile, robot.image, robot.timeout)
            return RuleExecution(spec.rule_id, ExecutionStatus.EXECUTED, image=_ran_in(robot)), found
        else:  # pragma: no cover -- _not_run rules out adapters without their inputs.
            raise RuntimeError("adapter inputs missing")
    except Exception as exc:  # noqa: BLE001 -- a backend failure is a result, not a crash.
        return _failed(spec.rule_id, exc), []
    return RuleExecution(spec.rule_id, ExecutionStatus.EXECUTED), found


def _ran_in(robot: RobotRequest) -> ImageRecord:
    """The image a ROBOT verdict came from, read after the run (which may have pulled it); unknown if reading fails.

    The record never changes the verdict: :func:`~ontolint.adapters.robot.inspect_image` does not raise, and an
    ``inspect`` that does (a caller's own) gives an all-unknown record rather than a ``failed`` rule.
    """
    try:
        return robot.inspect(robot.image, robot.timeout)
    except Exception:  # noqa: BLE001 -- provenance is a record, not a verdict.
        return ImageRecord(robot.image)


def _run_modules(
    ctx: RuleContext, modules: set[str], timer: Recorder | None = None, rules: Mapping[str, Iterable[str]] | None = None
) -> dict[str, tuple[str, bool]]:
    """Run the needed rule modules in contract order; return ``module -> (failure detail, timed out)``.

    With a ``timer``, each module's time is recorded, a failed one included, for its ``rules``."""
    failures: dict[str, tuple[str, bool]] = {}
    for module, runner in FAMILY_RUNNERS.items():
        if module in modules:
            try:
                with timer.unit(module, (rules or {}).get(module, ())) if timer else contextlib.nullcontext():
                    _run_family(module, runner, ctx)
            except Exception as exc:  # noqa: BLE001 -- one broken rule module must not abort the run.
                failures[module] = (_failure(exc), is_timeout(exc))
    return failures


def execute(
    ctx: RuleContext,
    selectors: Iterable[str] = (),
    *,
    registry: RuleRegistry | None = None,
    robot: RobotRequest | None = None,
    timer: Recorder | None = None,
) -> RunResult:
    """Run the selected rules and record an execution outcome for each of them.

    Rules whose requirements or backend are unavailable are ``skipped``/``unsupported``
    with a reason; rule modules or adapters that raise are ``failed`` and contribute no
    findings.  Unknown selectors raise :class:`~ontolint.rules.registry.UnknownSelectorError`.
    """
    specs = (registry or default_registry()).select(selectors)
    outcomes: dict[str, RuleExecution] = {}
    runnable: list[RuleSpec] = []
    for spec in specs:
        skipped = _not_run(spec, ctx, robot)
        if skipped:
            outcomes[spec.rule_id] = skipped
        else:
            runnable.append(spec)
    graph_specs = [s for s in runnable if s.backend is RuleBackend.RDFLIB]
    by_module: dict[str, list[str]] = {}
    for s in graph_specs:
        by_module.setdefault(s.module, []).append(s.rule_id)
    ctx.selected = frozenset(s.rule_id for s in graph_specs)
    try:
        failures = _run_modules(ctx, set(by_module), timer, by_module)
    finally:
        ctx.selected = None
    accepted = {s.rule_id for s in graph_specs if s.module not in failures}
    for spec in graph_specs:
        failure = failures.get(spec.module)
        outcomes[spec.rule_id] = (
            RuleExecution(spec.rule_id, ExecutionStatus.FAILED, failure[0], timed_out=failure[1])
            if failure
            else RuleExecution(spec.rule_id, ExecutionStatus.EXECUTED)
        )
    findings = [f for f in ctx.findings if f.rule in accepted]
    for spec in (s for s in runnable if s.backend is not RuleBackend.RDFLIB):
        with timer.unit(f"adapter:{spec.rule_id}", [spec.rule_id]) if timer else contextlib.nullcontext():
            outcomes[spec.rule_id], extra = _run_adapter(spec, ctx, robot)
        findings += extra
    return RunResult(tuple(sort_findings(findings)), tuple(outcomes[s.rule_id] for s in specs))
