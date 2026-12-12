# Input safety

These safeguards apply to CLI linting. See the [Action guide](github-action.md) for installation, permissions and handling of workflow inputs.


Ontologies are untrusted input, so the loader is deliberately strict:

- Parsing runs with the network disabled. Any socket, UDP or DNS attempt is blocked
  and reported (`SEC013`); a JSON-LD file with an external `@context` is
  refused (`SEC006`). `owl:imports` is never fetched; `--follow-imports` loads only local files.
- SHACL validation runs with the network disabled too: a socket or DNS attempt
  by a shape, even one pySHACL catches, makes `SHACL001` `failed` (exit `2`).
  It runs with `inference="none"` (no RDFS or OWL entailment is added to the data)
  and `advanced=True`, which admits SHACL-AF: SPARQL-based and custom targets,
  `sh:rule` (triple and SPARQL rules, applied once to a copy of the data graph)
  and SHACL functions; JavaScript extensions stay off. SPARQL-based constraints
  (`sh:sparql`) run regardless of the advanced-features setting, so any shapes
  file, including one named by a PROF profile or imported as a shape library,
  can be slow: set `--max-validation-seconds` for shapes you did not write.
- Inputs and XML catalogs larger than `--max-input-bytes` (default 64 MiB), or inputs
  holding more than `--max-triples` triples (default 5,000,000), are rejected (`SEC001`,
  `SEC002`).
  Both can also be set in the `--config` policy file. With
  `--max-parse-seconds` a parse that runs too long is stopped (`SEC003`).
- Bounded: sizes and triple counts (always), ROBOT (`--robot-timeout`, 120 s by
  default) and, when you set a budget, parsing (`--max-parse-seconds`, `SEC003`)
  and SHACL validation (`--max-validation-seconds`, a `failed` `SHACL001`); those
  two run in a worker process that is stopped at the budget. Not bounded: the
  rule families, whose cost on large inputs is measured by `tests/test_scaling.py`.
- RDF/XML with external entities or nested entity expansion is refused
  (`SEC010`), compressed files are refused (`SEC011`), and relative paths that
  escape the working directory, or leave it through a symlink or a symlinked
  directory, are refused (`SEC009`).
- Rejected inputs are reported as `SECxxx: ...` on stderr with exit code `2`,
  like a parse failure. Post-parse hygiene checks (`SEC004`, `SEC005`,
  `SEC007`, `SEC008`, `SEC012`, `SEC014`, `SEC016`) are ordinary findings; `SEC007` is an
  info note naming the `owl:imports` that were not followed. `SEC014` (error)
  reports an IRI that embeds a password (`https://alice:secret@host`).
  `SEC016` (warning) reports an IRI whose userinfo is a user name only
  (`https://<token>@github.com/...`, `ssh://git@github.com/...`, an empty
  password `https://alice:@host`): GitHub, GitLab and Bitbucket accept a token as
  the user name, and a token cannot be told from a plain name, so every such
  userinfo is reported, whatever its length or prefix; RFC 3986 section 3.2.1
  deprecates credentials in the userinfo. Both rules read IRIs in subject,
  predicate and object position of the data graph, not an `xsd:anyURI` literal
  (`"https://u:pw@h"^^xsd:anyURI` is masked in every output but not reported),
  not an empty userinfo (`https://@host`), not an `@` after the authority
  (`https://host/a@b`) and not a scheme without an authority (`mailto:a@b`). An
  IRI that holds both kinds is reported by both. A userinfo that is a plain name
  is a false positive of `SEC016`: ignore it with `--ignore SEC016` or lower it
  with `severity_overrides`.
- No output ontolint writes repeats an IRI's userinfo, the `user:password@` or
  `token@` part of its authority. Every IRI ontolint prints, in any rule's focus
  or message, in text, JSON and SARIF reports, baselines and their hashes, blank
  node identities, module and named graph names and on stderr (its bounded
  workers' too), has its whole userinfo, user name included, replaced by `****`
  (`https://****@example.test/x`): a token sent as the user name
  (`https://<token>:x-oauth-basic@github.com/...`, `https://<token>@...`) cannot
  be told from a name. A userinfo is found by the authority's structure, up to
  the first `/ ? #`, whatever characters it holds (rdflib accepts white space,
  braces or a line break in an IRI), and `SEC014` and `SEC016` report exactly
  what the mask hides: the passwords and the user names. A message that quotes
  the start of a long value masks it before cutting it. A parser error about a file that holds a userinfo keeps its
  line number but withholds the parser's excerpt, which may quote part of one.
  The specification is in [`src/ontolint/redaction.py`](../src/ontolint/redaction.py).
- Limits. IRIs that differ only in their userinfo give one finding and one
  baseline entry, so a baseline cannot tell one credential from another: a new
  credential that replaces a baselined one at the same IRI is not reported. No
  output may hold a function of a secret that lets its reader test guesses of it
  offline, and only a key kept out of the repository could avoid that, so
  review a change to a baselined `SEC014` or `SEC016` finding's IRI in the source. Text
  that free prose mixes with an IRI may be over-masked (`https://h has 'a'@en`
  becomes `https://****@en`), and so may a scheme after a digit or a sign,
  which a reader takes for an IRI though no URL parser does (`1http:a@b`
  becomes `1http:****@b`). RDF/XML and the JSON-LD `@base` resolve an IRI that
  does not start with a scheme (`1git+https://u:p@h`, `_x://u:p@h`) as a relative
  path, which turns its `//` into `/`: the mask hides the userinfo in the
  resolved text (`file:///d/1git+https:/****@h`), but `SEC014` and `SEC016` do
  not report it, because that text has no authority for them to read, and the
  mask cannot tell it from a relative path such as `a_b:/c@d` (which it masks
  too). A "scheme" with a character other than letters, digits, `_`, `+`, `.`,
  `-` and `%` (`x@y://u:p@h`), or with no letter (`1://u:p@h`), is not read.
  Not masked: writes straight to the stderr file descriptor (a crash of the
  interpreter itself), and a library caller's own logging handlers.

To report a vulnerability, see [SECURITY.md](../SECURITY.md).
