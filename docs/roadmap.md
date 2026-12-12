# Project roadmap

GitHub Issues are the authoritative backlog. Use milestone and label views for current priority,
ownership, dependencies and acceptance criteria.

- [v0.20.0 work](https://github.com/arnaudgelas/ontolint/issues?q=is%3Aissue+is%3Aopen+milestone%3Av0.20.0)
- [v0.21.0 work](https://github.com/arnaudgelas/ontolint/issues?q=is%3Aissue+is%3Aopen+milestone%3Av0.21.0)
- [v0.22.0 work](https://github.com/arnaudgelas/ontolint/issues?q=is%3Aissue+is%3Aopen+milestone%3Av0.22.0)
- [v0.23.0 work](https://github.com/arnaudgelas/ontolint/issues?q=is%3Aissue+is%3Aopen+milestone%3Av0.23.0)
- [Unscheduled open issues](https://github.com/arnaudgelas/ontolint/issues?q=is%3Aissue+is%3Aopen+no%3Amilestone)

The project preserves these product constraints while issues are selected and implemented.

- Keep the default analysis offline and deterministic. Network-dependent checks require an
  explicitly accepted isolated design with bounded requests, evidence and safe failure semantics.
- Treat JSON, SARIF, baselines, quality snapshots and exit statuses as public contracts. A report
  or identity change needs compatibility analysis, fixtures and release notes.
- Require a written specification, positive and negative fixtures, severity and confidence decisions,
  and an identified backend before implementing proposed rule families.
- Prefer measurements and explicit quality budgets to a single quality score. Do not present
  generated suggestions as deterministic findings.
- Defer automatic fixes, editor integration, changed-line filtering, inline suppressions and result
  caching until their identity, source-region and invalidation contracts are sound.

Permanent evidence belongs beside the subject it documents. Validation measurements live under
`docs/validation/`, semantic decisions live in ADRs and decision records, shipped behavior belongs
in `CHANGELOG.md`, and issue-specific implementation work belongs in GitHub Issues.
