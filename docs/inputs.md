# Input formats, imports and modules

Start here when your ontology spans several files, imports local dependencies, or uses named graphs.

## Input formats

ontolint reads Turtle, N-Triples, N3, N-Quads, TriG, RDF/XML and JSON-LD. The parser is chosen
from the file extension, unless the first bytes clearly say otherwise: Turtle saved as `.owl`,
RDF/XML as `.ttl` or JSON-LD as `.rdf` are parsed as what they are, and the RDF/XML safety checks
apply to the detected syntax. OWL Functional Syntax, Manchester Syntax and OWL/XML (common for
ODK edit files and Protégé exports, often named `.owl`) are not RDF. By default they fail with an
`INPUT001` that names the syntax and the ways forward. A parse failure in a file that contains an
HTML page (a saved web page or server error) says where that page starts. The named graphs of a
TriG, N-Quads or JSON-LD file (a node with `@id` and `@graph`) are merged with its default graph
and linted as one graph; a triple stated in several graphs counts once. Findings name their graphs
(see "Datasets: named graphs").

With `--convert-with-robot`, each such file, the input or any file of its import closure, is
converted to Turtle with the [ROBOT image](validation.md#owl-profile-validation-with-robot-in-docker)
of `--robot-image`, so an ODK edit file and its components lint directly:

```bash
ontolint src/ontology/automatce-edit.owl --follow-imports --convert-with-robot
```

Each conversion runs in the same isolated container as profile validation, but only the file
itself is mounted, read-only, and is converted on its own: every import it declares is answered by
an empty stub, and ontolint then follows the imports itself, under the usual sandbox. Two
consequences:

- A Manchester Syntax file must declare every class and property it uses. One that relies on an
  import's declarations fails with an `INPUT001` saying so; convert the closure yourself (`robot
  merge`) and lint the result.
- Findings on a converted file have no line or column (SARIF regions), because the lines of the
  Turtle are not the file's.

A conversion takes a few seconds per file, and the `--robot-timeout` limit applies to each one.

A few rules read what the file's text says and RDF does not keep. `IRI019` reports a prefix the
file declares (Turtle `@prefix`, RDF/XML `xmlns:`) for a namespace no IRI uses. A JSON-LD
`@context` never counts, and neither do the `rdf:`, `rdfs:`, `owl:`, `xsd:` and `xml:`
declarations that editors write into every file. `ONT003` mentions a licence the file names only
in an `SPDX-License-Identifier:` comment.

## Several files

```bash
ontolint ontologies/*.ttl --format sarif --output findings.sarif
```

* Globbing is the shell's job (on Windows `cmd`/PowerShell pass the pattern through; use a
  shell that expands it or list the files). Directories are rejected with an error rather than
  walked.
* Each file is linted independently with the same options and its own report; results are
  aggregated. Files are ordered by report path regardless of argument order, and duplicates
  (`./a.ttl`, a symlink, another spelling on a case-insensitive file system) collapse into one.
  If any file cannot be parsed, every parse failure is reported and the run exits `2` before
  linting. `--shapes` and `--owl-profile` apply to every file; ROBOT runs once per file.
  The one exception to independence is the set-level pair `ONT007`/`ONT008`, which compares the
  files with each other (see "One ontology in several documents").
* Report paths (JSON `path`, SARIF `artifactLocation.uri`, fingerprints) are POSIX-style:
  relative to the working directory when the file is beneath it (`onto/a.ttl`), otherwise
  absolute (`file:///C:/x/a.ttl` in SARIF), with backslashes converted. Run from a stable
  directory such as the repository root so baselines and SARIF paths are portable.
* Baselines: a baseline records each finding's identity under its report path, so a baseline
  written from one file applies to that file in a multi-file run, and a multi-file baseline to
  one of its files linted alone (the entries of the files not linted are then stale). A baseline
  written from one file still applies to a one-file run whatever the file is called. The version
  1 fingerprints written next to the identities are unchanged: a single-file run hashes `(rule,
  focus, message)` and a multi-file run adds the report path. See [finding baselines](policy-and-baselines.md#finding-baselines).

## One ontology in several documents

An ontology IRI names one ontology, and a version IRI one release of it. When two documents of a
run declare the same one (`<IRI> a owl:Ontology`, or `owl:versionIRI <IRI>` on such an ontology),
which of them a tool reads decides the result. ontolint compares the documents of a run in four
places, each on its own:

* the files given on the command line, each without its imports;
* the files of one import closure (`--follow-imports`), including a file an import resolves to but
  does not load because a module loaded earlier already declares that IRI (which module wins then
  depends on the order of the imports, and the other one is missing from the lint);
* the files of the `--import-dir` options that declare an IRI an import resolved through them: the
  import takes the first, in argument order of the directories and then path order, so the finding
  names every candidate and the one chosen;
* the graphs of one TriG, N-Quads or JSON-LD file.

Two versions of one ontology share its ontology IRI under different version IRIs, which OWL 2
allows: an ODK `x-edit.owl` (no version IRI) linted next to its release `x.owl` (a dated version
IRI), or two releases, are not reported. Among the inputs and the graphs of a dataset, a version IRI
is reported whenever two documents declare it, and an ontology IRI when two documents declare it
without a version IRI. In an import closure, which must not hold two versions of one ontology, any
ontology IRI two files declare is reported.

`ONT007` (warning) reports an IRI declared by documents whose content differs; `ONT008` (info)
reports identical copies. Content is the RDF graph, not the bytes: the syntax, the prefixes, the
triple order and blank-node labels do not count. One fact is reported once, on the first input in
report-path order (or on the input whose closure, import or dataset holds the documents), and
belongs to the first document's file; the message lists all of them, and SARIF gives that file as
the location and the others as related locations:

```text
$ ontolint root.ttl --import-dir mirror
[WARNING] ONT007 https://example.test/units: owl:imports <https://example.test/units> matches 2 files in --import-dir mirror whose content differs: mirror/units-2024.ttl, mirror/units-2025.ttl; it resolved to mirror/units-2024.ttl, the first in path order.
    Fix: Keep one document per release: remove the stale copy, give every release its own version IRI, and give a fork its own ontology IRI.
    In: mirror/units-2024.ttl
```

These are the only rules that look at more than one file, so they are the deliberate exception to
file independence above: adding a copy of a file to a run can add a finding to the run. A run of one
file without imports or named graphs never has them, and when neither rule is selected nothing is
compared. `ONT007` is a warning, so it fails a run with `--fail-on warning` (and the `ci`, `obo`,
`fair` and `strict` profiles); `--ignore ONT007,ONT008` leaves them out. Baselines accept them like
any finding; the identity is the rule, the IRI, the place and the kind, never the paths, so a
baseline keeps accepting the finding on another machine, from another working directory, and when a
copy is added, removed or renamed, even when that moves the finding to another file of the run (as long
as the run reports it once and the baseline recorded it for one file).

## Modular ontologies: following `owl:imports`

By default each file is linted alone, so an umbrella ontology that only `owl:imports` its modules
checks almost nothing (`SEC007` lists the imports that were not followed). With
`--follow-imports`, ontolint loads the import closure from local files and lints it as one graph:

```bash
ontolint ontology.ttl --follow-imports                  # uses catalog-v001.xml next to ontology.ttl
ontolint ontology.ttl --catalog path/to/catalog-v001.xml  # an explicit catalog (implies --follow-imports)
```

Imports resolve through an OASIS XML catalog (the Protégé, ROBOT and ODK `catalog-v001.xml`: `uri`
entries, also inside `group`, and `rewriteURI` prefixes) or as `file:` IRIs; the network is never
used, and imports that do not resolve stay listed by `SEC007`. The catalog next to each imported
file is consulted before the root catalog, as Protégé does, and an import naming a file already in
the closure by its ontology or version IRI needs no entry. A catalog entry whose file declares neither
the imported IRI nor a version IRI of it (a stale or mistyped entry, a file with no ontology header) is
still loaded as the import, so no other finding moves, but `ONT009` (warning) reports it once, naming the
imported IRI, the file and the ontology IRIs the file does declare. It detects without enforcing: a warning leaves
the default `--fail-on error` run at exit `0` while it lints another ontology than the one imported, so CI that relies
on catalog integrity needs `--fail-on warning` (as the `ci`, `obo`, `fair` and `strict` profiles have) or
`severity_overrides` raising `ONT009` to `error`. `file:` IRIs, which name a document, and
`--import-dir` files, matched by what they declare, are not checked. A catalog entry whose file does not exist
leaves the import unresolved, with a `TOOL004` note, rather than failing the run. Every resolved
file must lie inside the import root after symlinks are followed (`SEC009`): by default the
enclosing git repository of the catalog (or of the input without a catalog), so catalogs may point
at sibling directories (`../modules/x.ttl`), or the directory given with `--import-root DIR`. For
imports of published builds without a catalog (an upper ontology by its PURL, say), put local copies
in a folder, for example with `robot mirror`, and pass `--import-dir DIR` (repeatable): its RDF
files are matched by the ontology or version IRI they declare; when several declare one, the first
directory in argument order that holds it, and its first file in path order, is used, and `ONT007` or
`ONT008` names them all (aliases of one file, such as a `latest` symlink, count once). A file there that the safe loader
refuses is skipped with a `TOOL010` warning (an import it would have resolved is then reported by
`SEC007`), and one that does not parse, or a `catalog-v001.xml`, is skipped silently. Ownership is decided by the root
file's own terms, so an import that declares more terms than the root never becomes the linted
ontology. Each file passes the usual safe loader, and the closure is bounded by `max_import_depth`
(16), `max_imported_files` (100) and `max_triples` as a whole (`SEC015`). Cycles end and a module
imported twice is loaded once. The headers of imported modules do not count as extra ontologies for
`ONT002`.

A finding belongs to the module that declares its focus (gives it an `rdf:type`), or else to the
first module that mentions it: JSON gives that module's `path`, SARIF its `artifactLocation` and
region, and text adds an `In:` line. Baseline fingerprints and identities are unchanged, so a
closure baseline keeps matching.

The closure is linted as one published ontology, the root's: header rules (`ONT003`-`ONT006`,
`GOV004` and the like) judge the root ontology only, as the modules inherit its metadata (lint a
module on its own to check its header); owned terms are derived from the root IRI, so a vendored
vocabulary with its own namespace is background, not judged; and `METRIC011` does not count imports
that resolved to local modules. Graph-wide heuristics (`CLS002`, `METRIC*` ratios) count the whole
closure, data modules included, on purpose: a class that no module instantiates is exactly what
`CLS002` reports.

SHACL shapes often check the class of a vocabulary individual, which only the ontology states, so
instance data validated alone reports false violations (and can silently pass where a target class
is reached through a subclass). With `--follow-imports`, a shapes file that `owl:imports` the
ontology supplies it: SHACL validates the data merged with that closure (inference off), reports
only results about nodes the linted file mentions (as a subject or an object, so a
`sh:targetObjectsOf` focus counts), and the term rules still judge the data file alone. A result
also counts when one of the results nested in its `detail` is about such a node: SHACL reports an
`sh:node` violation on the referencing node, which may be the ontology's, with the linted node as
its cause. Such a finding is focused on the ontology's node, at its shape's severity, with no source
region in the linted file. Every cause is looked at, however deep: the filter reads the report's `sh:detail`
links itself and not the evidence, which keeps 8 levels. A result whose walk would pass 100,000
nested results in all (never pySHACL's) is kept, as nothing shows that it is the background's alone. An imported
file that declares shapes is a shape library: its shapes are validated with too (a `TOOL009` note
names it), and its other triples, if any, join the ontology background.

```bash
ontolint data.ttl --shapes shapes.ttl --follow-imports   # shapes.ttl imports the ontology
```

## Modules inside one file

Some ontologies keep their modules in one file. A MOMo schema marks each term with the module it is
native to; a merged release keeps one namespace per source ontology. Two options group the findings
by those modules, without changing any finding:

```bash
ontolint schema.ttl --module-annotation opla:isNativeTo   # an IRI, <IRI>, or a CURIE the file declares
ontolint release.ttl --module-by namespace                # each term's namespace is its module
```

A finding belongs to the modules of its focus; a local-name (`IRI003`) or label (`LEX004`)
collision belongs to the modules of every term involved, so a collision *between* modules lists
both. Text adds `In: module X` (or `In: modules A, B`) and a `Findings by module:` summary; JSON
adds `modules` to each finding and `module_summary` (counts by severity) to each file; SARIF adds
`properties.modules`. Findings whose focus is not an IRI, or whose term has no annotation, belong to
no module. Fingerprints, identities and baselines are the same with and without grouping. The policy keys
`module_annotation` (an absolute IRI) and `module_by` (`"namespace"`) do the same; the two are
alternatives, and a CLI option replaces the policy's choice.

## Datasets: named graphs

A TriG, N-Quads or JSON-LD file can hold named graphs. ontolint lints the union of its graphs, so
every rule runs once and a reference from one graph to a term described in another resolves. Each
finding then names the graphs it comes from:

```text
[INFO   ] LEX002 http://example.org/Thing: Term has no description or definition.
    Fix: Add a natural-language definition (rdfs:comment, skos:definition, or dcterms:description).
    In: graphs http://example.org/g1, http://example.org/g2
```

A finding names the graphs that describe its focus (state a triple with it as the subject), or, if
none does, the graphs that mention it (a superclass that is only used). A collision (`IRI003`,
`LEX004`) names the graphs of every term involved, as it names every module. A triple stated in
two graphs belongs to both, so a term described in two graphs names both; the finding is still
reported once. A finding whose focus is no node of the file (`(ontology)`, a literal) names no
graph, and neither does a finding about a pattern library member.

Graph names do not depend on where the file is read. The default graph is `(default graph)` and
is listed first. A graph IRI is printed in full, except a `file:` IRI, such as a relative
reference that resolved against the file (`<rel> { … }`, `<../g> { … }`, `<#g> { … }`): it is
shown relative to the file, `rel`, `../g` or `#g`, never as a `file:` IRI with a local path.
A blank-node graph (`_:g { … }`) has a new label on every parse, so it is named by its content:
`_:` and 12 hex digits of a digest of its triples. Two blank graphs with the same triples
therefore share one name, and editing a blank graph renames it. An empty named graph names
nothing.

Text adds `In: graph X` (or `In: graphs X, Y`), after an imported module's file and before the
modules inside the file (a `SHACL001` finding's `Path:`, `Value:` and `Detail:` lines follow
it); JSON adds `graphs` to each finding, between `path` and `modules`; SARIF adds
`properties.graphs`. All three appear only for a file with at least one triple outside its
default graph, so every other file reports exactly as before. Like modules, graphs are presentation
only: fingerprints, baselines and exit codes do not depend on them, and moving a triple to another
graph keeps its findings baselined. The exception is `ONT007`/`ONT008`, which compare the graphs: an
ontology header stated in two graphs is reported (see "One ontology in several documents"). In an
import closure, each finding names the graphs of the file it belongs to.

## Pattern libraries

A pattern library is an index ontology plus one ontology per pattern, linked by naming
conventions rather than `owl:imports`. `--pattern-library DIR` lints the input as the index and the
RDF files under `DIR` that declare an `owl:Ontology` as its members (the index itself is not one):

```bash
ontolint modl/modl.owl --pattern-library modl
```

`LIB001` reports an index entry that names no member by IRI (its IRI is not a member's ontology or
version IRI, no index triple points at one, and no member header names it); when a member has the
same name (`AgentRole` and "Agent Role"), the message names it and how to link the two. `LIB002`
reports a member no entry names, and `LIB003` a member header naming an IRI in the library
namespace that no member declares (an `opla-core:hasRelatedPattern` to a missing pattern).
Findings about a member belong to its file. Members are read like `--import-dir` files: through
the safe loader, inside the import root (`SEC009`), at most `max_imported_files` (`SEC015`). A file
that does not parse is skipped with a `TOOL008` warning, and the rules then say what they report
missing may be in one of the skipped files. Without the option the `LIB` rules are `skipped`.
