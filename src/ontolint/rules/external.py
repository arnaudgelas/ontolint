"""Specifications for rules that are not run by a graph rule module.

SHACL001 and SEM001 are produced by adapters (pySHACL, ROBOT) and INPUT001/TOOL001 by the CLI
front end.  They carry ``module=""`` because no ``run(ctx)`` function emits them.

SHACL001 and SEM001 are findings: they appear in the report, gate the exit code through ``--fail-on`` (``1``),
and obey ``--select``/``--ignore``, baselines and ``severity_overrides``.  INPUT001 and TOOL001 are diagnostics
printed on stderr as ``<ID>: <message>`` with exit code ``2``; the selection never affects them, so naming them
in ``--select`` or ``--ignore`` (by id, or as the ``INPUT`` or ``TOOL`` family) is a configuration error
(``TOOL001``, exit ``2``), and naming them in the policy's ``ignored_rules`` or ``severity_overrides`` is ``GOV020``.

* **SHACL001.** Only with ``--shapes FILE`` (the shapes file passes the safe loader) and pySHACL installed
  (``unsupported`` otherwise, which exits ``2``).  The data graph (merged, with ``--follow-imports``, with the
  ontology the shapes import, keeping only results whose focus, or the focus of a result nested in their
  ``detail`` at any depth, the linted file mentions, as a subject or an object; one whose walk of the nested
  results passes 100,000 in all is kept) is validated with
  ``inference="none"``, ``advanced=True``, after one MetaSHACL run of the shapes graph (``meta_shacl=False``:
  ontolint calls pySHACL's ``meta_validate`` itself), with the network disabled (a socket or DNS attempt,
  even one pySHACL catches, makes the rule ``failed``).  One finding per value of the report's ``sh:result``
  (SHACL 3.6.1.2) of the report node that is the object of no triple (a blank data value shaped like a report,
  which pySHACL copies into its report, adds no finding), or, only when the report holds no
  ``sh:ValidationReport`` node at all, per typed ``sh:ValidationResult`` (a report that has one and lists no result
  gives the ``(shapes)`` error below), focused on
  its ``sh:focusNode`` (a blank node by its content-stable id), with the result messages joined by ``; `` and
  ``[shape: <source shape>]``.  A blank node inside a message (``More than 1 values on [ ex:p [ ... ] ]``) is
  spelled as pySHACL spells it without its memo, which served a text cut at its depth limit (a cycle, or six blank
  nodes deep) at another depth, in an order that changed from run to run (#400); a nested blank node whose text
  reaches that limit and is longer than 16,384 characters is written ``<http://recursion.too.deep>``, as pySHACL
  writes what it does not unroll.  The severity is that result's, so for an ``sh:node`` violation its referencing
  shape's: ``sh:Violation`` error, ``sh:Warning`` warning,
  ``sh:Info`` info, any other value error with ``(severity <value>)`` appended; the spec's ``error`` is only the
  default shown in rule listings.  Each finding's ``evidence`` (JSON ``evidence``, SARIF ``properties.evidence``)
  holds every SHACL result property listed below, under its SHACL name, in this order and only when
  present: ``focusNode``, ``resultPath``, ``value``, ``sourceShape``, ``sourceConstraintComponent``,
  ``sourceConstraint``, ``detail``, ``resultMessage`` (sorted, without language tags), ``resultSeverity`` (the
  original IRI); ``detailTruncated`` (``"true"``, not a SHACL property) comes after ``detail``, on the result whose
  nested results were cut at the bound.  SHACL-AF result annotations (``sh:resultAnnotation`` on a SPARQL-based
  constraint or constraint component; SHACL Advanced Features, section 4 "Annotation Properties") are not
  implemented by pySHACL 0.40.2, so
  they appear neither in its report nor in the evidence; a canary test fails when a pySHACL upgrade starts writing
  them.  IRIs are
  plain, blank nodes the content-stable ``_:`` id (data terms in the data graph, shapes terms in the shapes graph),
  literals one-line N-Triples, a complex path SPARQL 1.1 property-path syntax, or ``(malformed path)`` when it
  does not parse or exceeds 32 levels or 1,000 nodes; ``detail`` nests the ``sh:detail`` results, sorted, at most
  8 deep, never around a cycle; nested results are their parent's ``detail``, not findings (SHACL 3.5), and one
  nested deeper than 8 is not copied: the deepest result kept says ``detailTruncated`` and its top-level result is
  still a finding.  Findings tied on focus and message
  are ordered by their evidence, since pySHACL's result order depends on the hash seed.  The evidence is in neither
  the message nor the version 1 fingerprint; the finding's subject (its baseline identity with rule and focus, and
  the prefix of its ``primaryLocationLineHash``) is five of its fields, ``(sourceShape, sourceConstraintComponent,
  resultPath, value, sourceConstraint)``, ``""`` for a missing one.  A blank ``sourceConstraint`` is named by its
  content, so rewording the ``sh:message`` of an anonymous ``sh:sparql`` constraint changes its results' identity.
  A known limit (#375; accepted and documented, with no identity change, by the maintainer on 2026-12-24): the
  results of one ``sh:sparql`` constraint on one focus that agree on path and value share one identity and differ
  only by their message, as when its ``SELECT`` binds neither ``?value`` nor ``?path`` (pySHACL then gives a node
  shape's result the focus as its value).  It is the one source of a shared identity found so far.  A baseline
  matches such results by their version 1 fingerprint only, so a reworded message reopens them, and with
  ``--sarif-fingerprints`` their ``primaryLocationLineHash`` is ranked by message, so a result that comes or goes
  can take over another's value (#368).  To tell them apart, bind ``?value`` in the ``SELECT`` to what differs
  between them (``?path`` tells apart only results whose paths differ), and name the constraint with an IRI if
  rewording its message should keep their identity.  Text prints the evidence after ``Fix:`` and any
  ``In:`` line: ``Path: <resultPath>``, ``Value: <value>`` (left out when there is no path and the value is the
  focus) and one ``Detail: <focus>: <messages> [shape: <shape>]`` line per nested result, its own lines two spaces
  further in (and ``(further nested results omitted)`` for a result marked ``detailTruncated``); control, format,
  surrogate, private-use and non-space separator characters are written as
  ``\\uXXXX`` or ``\\UXXXXXXXX``.  A non-conforming report without result
  nodes gives one error on ``(shapes)``, without evidence.  A shapes graph refused by the pre-check
  (unserialisable IRI, cyclic, shared or overlong ``rdf:list``) or a pySHACL crash makes the rule ``failed`` (no
  finding, TOOL001 line, exit ``2``).  With ``max_validation_seconds`` (``--max-validation-seconds``; default unset,
  in process) the validation of each file runs in a worker process, with the same findings and failure details,
  and is stopped at the budget: ``failed`` with ``ValidationTimeout: SHACL validation did not finish within the
  time budget of <s> seconds (max_validation_seconds)``, the report written, exit ``2``.  Confidence ``certain``:
  the verdict is pySHACL's, on the user's own shapes.
  Why error: a violated shape is a contract the user wrote; a shape that means less says so with ``sh:severity``.
  A shapes graph that breaks SHACL-SHACL (ontolint's one MetaSHACL run refuses it before any data is validated)
  gives no verdict on the data: the rule is ``failed`` and the exit code ``2``, as for any crash, but the run
  does not print pySHACL's report.  The rule-execution line
  reads ``the shapes graph does not conform to SHACL-SHACL``; the ``TOOL001`` line is followed by one two-space
  indented line per MetaSHACL result, sorted, ``<focus>: <path>: <message>`` (no path for a node-level result),
  masked and cut at 300 characters, with control, format and separator characters escaped, at most 20 and then
  ``... and N more result(s) not shown``, each printed once.  A line ends with ``(SHQ023)``, ``(SHQ008)``,
  ``(SHQ012)``, ``(SHQ014)`` or ``(SHQ022)`` when that rule fires on the same shape for the same defect (a
  property shape with no or several ``sh:path`` or a node shape with one, a count or length that is no
  ``xsd:integer``, ``sh:uniqueLang`` on a shape that is no property shape, a non-IRI ``sh:severity``, several
  ``sh:severity`` values, a non-IRI ``sh:targetClass``, ``sh:targetSubjectsOf`` or ``sh:targetObjectsOf``), and
  has no pointer otherwise.  JSON and SARIF carry the lines as
  ``results`` of the execution (``executions[].results``, the notification's ``properties.results``), only when
  there are some.  The shapes graph is meta-validated once, a conforming one included, inside the worker and the
  ``max_validation_seconds`` budget when there is one; a pySHACL without ``meta_validate``, or whose
  ``meta_validate`` does not take the arguments ontolint passes, is asked for ``meta_shacl=True`` instead (a
  fallback for those two cases only: any other fault propagates; the supported range is pyproject's
  ``pyshacl>=0.40.2,<0.41``, because ``meta_validate`` is not pySHACL's public API), and then a refusal keeps
  pySHACL's own text as its detail.  A
  failure that is not a verdict on the shapes graph (a crash, pySHACL's own load errors) keeps its
  ``<ExceptionType>: <message>`` detail. Three load errors are a verdict, because SHACL-SHACL accepts the shape and
  pySHACL's loader refuses it: a shape typed ``sh:NodeShape`` with ``sh:path`` (SHACL 2.2 forbids it), a shape typed
  both ``sh:NodeShape`` and ``sh:PropertyShape`` with no ``sh:path`` (issue #137), and a shape typed
  ``sh:PropertyShape`` with no ``sh:path`` (SHACL-SHACL only sees one that carries a constraint). When pySHACL
  raises its ``ShapeLoadError`` and the shapes graph has such a shape, the rule is ``failed`` as above with one
  detail per kind, ``the shapes graph has a node shape with sh:path, which SHACL forbids``, ``the shapes graph has a
  shape typed both sh:NodeShape and sh:PropertyShape, which pySHACL refuses`` or ``the shapes graph has a property
  shape with no sh:path, which pySHACL refuses`` (``the shapes graph has shapes that pySHACL refuses to load`` when
  the graph has more than one kind), and one line per such shape, sorted and capped as the others: ``<shape>:
  sh:path: a node shape must not have sh:path (SHQ023)``, ``<shape>: a shape must not be typed both sh:NodeShape and
  sh:PropertyShape`` (no pointer: SHQ023 reports the missing path, and a path gives the first refusal) or ``<shape>:
  sh:path: a property shape must have one sh:path (SHQ023)``.
* **INPUT001.** An ontology argument or the ``--shapes`` file cannot be read as RDF: the file is missing or
  unreadable, is a directory, is written in a non-RDF OWL syntax (Functional, Manchester, OWL/XML) without
  ``--convert-with-robot`` (``UnsupportedSyntax``; the message names the flag and suggests ``robot convert``) or
  with it and ROBOT cannot convert it (``ConversionFailed``: no Docker, a timeout, ROBOT's first error line, and
  for Manchester Syntax the reminder that every entity must be declared in the file), or the parser raised (any
  exception, including recursion and memory exhaustion, and a parse worker that did not start or died).  So is
  a file of an ``owl:imports`` closure.  The message is ``INPUT001: RDF input parsing failed[ for <file>]:
  <ExceptionType>: <parser message>``, with a hint when the file holds an HTML page; it quotes the parser's or
  the operating system's message (which may hold a fragment of the input or the file's path), nothing else.  As
  for the SEC rules, every argument is attempted, then the run stops with no report and exit ``2``.  Why error:
  nothing can be linted.
* **TOOL001.** The linter could not do what was asked: an unknown ``--explain`` rule, an unknown ``--select`` or
  ``--ignore`` selector (the message suggests the closest valid identifiers), a selector syntax error, an
  unreadable or invalid policy file or catalog, or any other exception raised while configuring
  (``TOOL001: configuration failed: ...``) or while linting (``TOOL001: lint execution failed: ...``, for example
  an unwritable ``--write-baseline``); these exit ``2`` with no report.  A report that cannot be written to
  ``--output`` (a missing directory, a directory, no permission) or encoded as UTF-8 (a lone surrogate in a text
  report, on ``--output`` or stdout) is ``TOOL001: report output failed: <ExceptionType>: <message>``, exit ``2``
  whatever the findings, with no fallback to stdout; an existing ``--output`` file is kept when the report cannot
  be encoded.  On stdout this depends on the stream's error handler: under UTF-8 mode or a POSIX locale it is
  ``surrogateescape``, which writes a surrogate in U+DC80-U+DCFF as a raw byte instead of failing, so no TOOL001
  is printed.  A selected rule whose module or adapter
  raised (``failed``) or whose backend is missing (``unsupported``) is listed in the report, which is still
  written, and then printed as ``TOOL001: rule <ID> <status> for <file>: <detail>``; the exit code is ``2`` even
  with ``--fail-on never``.  So is a measurement whose computation raised in a run that asked for the measurements
  (``--measurements``, ``--write-quality-snapshot``, ``--quality-baseline``, ``--write-dqv``):
  ``TOOL001: measurement <id> failed for <file>: failed: <ExceptionType>: <message>``, the report written with the
  absent record.  Policy files with an unknown rule or ``policy_version`` are GOV020, not TOOL001.
  Why error: the run cannot vouch for a result.
* **SEM001.** Only with ``--owl-profile EL|QL|RL|DL|Full`` and ``docker`` on ``PATH`` (``unsupported``
  otherwise).  For each ontology argument, the original file (not the closure ``--follow-imports`` loads) is
  run through ``robot validate-profile`` in ``--robot-image`` (default ``ontolint-robot:1.9.11``), with
  ``--network none``, its directory mounted read-only, 2 GB memory, 256 processes, 2 CPUs, no capabilities and
  ``--robot-timeout`` seconds (default 120).  ROBOT itself loads every import it can resolve from that directory
  (a ``catalog-v001.xml`` there included) and judges the file with them; an import it cannot load is a Java error
  below.  Exit ``0`` is no finding.  Any other exit with a profile report that lists
  violations gives exactly one finding focused on ``(ontology)`` (the report path names the file): the
  message groups the violations by kind and subject (at most 10 kinds, 5 subjects each) and the full report
  goes in ``details``.  Any other exit without such a list (a missing image, a Docker, Java or permission
  error) is no verdict on the ontology: the rule is ``failed`` with ROBOT's output quoted up to 500 characters
  (TOOL001, exit ``2``), as are a timeout and a failure to start ``docker``.  An executed SEM001 records the image it
  ran in, as ``image`` in its execution of the JSON report: the ``--robot-image`` reference, the image ID, and the
  ROBOT version and ``robot.jar`` SHA-256 labels that ``docker/robot/Dockerfile`` sets, read with one ``docker image
  inspect`` per run after the first ROBOT run.  Anything the image does not say or that cannot be read is
  ``unknown``, never filled from elsewhere, and changes neither the verdict nor the exit code.
  Confidence ``certain``: the verdict is the OWL API's.  Why error: the user asked for this profile explicitly,
  and an ontology outside it cannot be relied on by the tools and reasoners built for that profile.
"""

from __future__ import annotations

from ontolint.catalogue import category_of
from ontolint.models import Requirement, RuleBackend, RuleScope, RuleSpec, Severity

SPECS: tuple[RuleSpec, ...] = (
    RuleSpec(
        "SHACL001",
        "SHACL",
        "SHACL validation violation",
        Severity.ERROR,
        "Fix the supplied SHACL shapes or data, and inspect the SHACL report.",
        category_of("SHACL001"),
        RuleBackend.PYSHACL,
        RuleScope.SHAPES,
        "",
        Requirement.SHAPES,
    ),
    RuleSpec(
        "INPUT001",
        "INPUT",
        "RDF input could not be parsed",
        Severity.ERROR,
        "Fix RDF syntax or explicitly choose the input serialization format.",
        category_of("INPUT001"),
        RuleBackend.CLI,
        RuleScope.INPUT,
        "",
    ),
    RuleSpec(
        "TOOL001",
        "TOOL",
        "Linter tool or configuration failure",
        Severity.ERROR,
        "Correct the configuration or execution error and run the linter again.",
        category_of("TOOL001"),
        RuleBackend.CLI,
        RuleScope.TOOL,
        "",
    ),
    RuleSpec(
        "SEM001",
        "SEM",
        "OWL profile violation reported by ROBOT",
        Severity.ERROR,
        "Correct the reported OWL profile violations, or select the intended OWL profile.",
        category_of("SEM001"),
        RuleBackend.ROBOT_DOCKER,
        RuleScope.ONTOLOGY,
        "",
        Requirement.OWL_PROFILE,
    ),
)
