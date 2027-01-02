# Releasing

The version lives in `pyproject.toml` and, as a fallback for uninstalled use, in
`src/ontolint/_version.py` (a test keeps them equal); `uv.lock` records it too. Do not edit them by
hand: `scripts/bump_version.py` changes all three, moves the pin of the Action in `release.yml` (step 6 of
the release run, below) and writes the changelog.

```bash
uv run python scripts/bump_version.py patch --dry-run   # show what would change
uv run python scripts/bump_version.py patch             # or minor, major, or X.Y.Z
```

The script edits files only. It never commits, tags or pushes, and it refuses to run when tracked files
have uncommitted changes, when the two version lines disagree, or when the new version is not greater
than the current one. Pre-release versions (`1.0.0rc1`) are not supported.

`CHANGELOG.md` is generated from the conventional-commit subjects since the previous `vX.Y.Z` tag,
grouped as Breaking changes (`type!:`, or a line of the body that starts with `BREAKING CHANGE:` or `BREAKING-CHANGE:`), Added (`feat`), Fixed (`fix`),
Performance (`perf`), Documentation (`docs`) and Maintenance (everything else). `chore: release` commits
are left out. When the file does not exist yet it is built from the whole tag history. Edit the new
section by hand if a subject reads badly; the script will not touch earlier sections.

## Steps

1. Run the script, then review `git diff` and edit `CHANGELOG.md` if needed.
   When `CHANGELOG.md` has an `[Unreleased]` section, the script leaves it below the new one: move its text to the top of
   the new section and delete its heading. The gate fails until that is done.
   Check that the notes are complete: read each commit of `git log vPREV..HEAD -- src action action.yml docker` and file it
   as needing a note (a user must act, or will read an output differently), as an ordinary fix or addition (its generated
   line is enough), or as invisible to users. Notes written before the release cover only the commits up to then.
   Write the upgrade notes by hand from the `Upgrade note` paragraphs and `BREAKING CHANGE`
   trailers of the `!` commits. A commit that changes a finding's focus or subject changes its
   baseline identity: name each such rule under the baseline entries that stop matching once. A
   commit that changes only a message breaks only version 1 (0.10.x) baselines: say so.
   `git diff vPREV..HEAD -- tests/golden/identities.json` lists the changed identities, SHACL001's
   included; it does not cover the probe cases of SEM001, INPUT001 and TOOL001, so check a change
   to their subject by hand.
   Name each Python name or option the release deprecates in the upgrade notes, with its replacement, and each one it removes
   under Breaking changes, as [the deprecation rule](report-compatibility.md#the-python-api-and-the-command-line-options-issue-498)
   requires; the generator files a removal there only when its commit is a `type!:` commit or has a `BREAKING CHANGE` trailer.
   Copy the rows of the ledger of `docs/report-compatibility.md` ("Ledger: additions since the 0.16.0 samples") into the changelog under the name of each
   report, and increment a document's version key for any breaking change the policy lists; `tests/test_report_compatibility.py` fails for a key that
   is added without a ledger row or removed from a frozen sample.
2. **Review the corpus diff.** The release owner fetches the pinned corpus and runs the four checks; each needs the
   network once, for `fetch`, and none is part of the mandatory CI:

   ```bash
   uv run python scripts/corpus.py fetch DIR                # the 21 calibration files and the CCO umbrella, by commit
   uv run python scripts/corpus_counts.py check DIR         # findings per rule and file; exit 1 and the diff when they differ
   uv run python scripts/metric_corpus.py check DIR         # the METRIC measurements; exit 1 when one changed
   uv run python scripts/shq_scope_count.py fetch DIR_SHQ   # five production shapes graphs, by commit
   uv run python scripts/shq_scope_count.py check DIR_SHQ   # SHQ001-SHQ003 scope counts; exit 1 when they differ
   uv run python scripts/owl_restriction_count.py fetch DIR_OWL   # OWL 1 era test data and published ontologies
   uv run python scripts/owl_restriction_count.py check DIR_OWL   # OWL035 counts; exit 1, what moved and the versions
   ```

   The release owner reads each diff. A rule that **doubled** is flagged by `corpus_counts.py diff` and needs a cause,
   a change of status (a file that now exits 2) needs one before anything else. Every change is explained in the
   changelog under the rule that moved (a commit that changed it, or a defect it now reports), and then recorded
   with `corpus_counts.py record DIR`, `metric_corpus.py measure DIR`, `shq_scope_count.py count DIR_SHQ` and `owl_restriction_count.py count DIR_OWL`, committed
   with the release. A difference nobody can explain stops the release; the checks themselves block nothing, the
   reviewer does. The weekly `corpus.yml` job (`docs/ci-schedule.md`) runs the same checks between releases, so a
   change shows up in a red weekly run before the release, not for the first time at it (the job compares with the
   committed counts, so it stays red until the change is recorded).
   Then re-record the outputs that hold the version, and read the diff: only `sha256:` values may change, each with the same
   number of characters.

   ```bash
   ONTOLINT_UPDATE_GOLDEN=1 uv run pytest tests/test_differential.py tests/test_single_graph_reports.py --no-cov
   ```
3. `git commit -am 'chore: release X.Y.Z'`, then run `uv run python scripts/gate.py` on that commit. **Do not tag while it
   fails.** The release run repeats it and publishes nothing when it fails, but a pushed tag cannot be moved, so a
   failure that a re-run does not clear costs the version number.
4. `git tag -a vX.Y.Z -m 'ontolint X.Y.Z'`
5. `git push && git push origin vX.Y.Z`, with the release commit as the head of `main`: do not push
   it together with later commits. CodeQL scans only the head of each push, so a tagged commit
   with commits pushed on top of it is never scanned and its release run fails at **CodeQL**
   (0.9.0 did). To release several versions, push `main` up to each release commit and its tag,
   one at a time, and wait for CodeQL to finish on each before the next push.

Pushing the tag starts `.github/workflows/release.yml`:

1. **Test** runs the CI workflow, that is the validation gate (`scripts/gate.py`).
2. **CodeQL** waits for the CodeQL scans of the tagged commit and fails unless every one succeeded.
   CodeQL scans the head of each push to `main`, so tag the head and push both together (step 5
   above); a tag on an unscanned commit never releases, and the tag cannot be moved afterwards.
3. **Build** checks that the tag equals the version in `pyproject.toml`, writes the text of the GitHub release (the tag's
   section of `CHANGELOG.md`, `scripts/release_notes.py`; no section, no release) and builds the distributions.
4. **Publish** uploads them to PyPI from the `pypi` environment (Trusted Publishing).
5. **Verify** installs that exact version from PyPI in a fresh virtual environment, retrying while
   the index catches up, checks `ontolint --version`, lints a one-line file and lists the rules.
   It then checks that PyPI holds exactly the files **Build** made, and verifies each file's PEP 740
   attestation with `pypi-attestations` (the `release` dependency group, locked in `uv.lock`): the
   attestation must name this repository and sign those exact bytes. PyPI's JSON and provenance
   APIs lag an upload too, so both checks retry (20 attempts, 30 s apart) and fail only when the
   file list still differs, or an attestation still does not verify, after the last one.
6. **Action** runs the GitHub Action at the new tag, as a user resolves it
   (`uses: arnaudgelas/ontolint@vX.Y.Z`), on `tests/fixtures/kitchen_sink.ttl`, and checks that the step exited
   `0` and wrote a SARIF 2.1.0 report with results and a Markdown summary. It then runs the Action again from the
   checkout of the tag (`uses: ./`, how this repository's own workflows use it: it reads the checkout's
   `pyproject.toml`), with the same inputs apart from the SARIF file, and the same checks (#363). The pin is in
   `.github/workflows/release.yml`; `scripts/bump_version.py` moves it with the version, and a test fails when
   it differs from `pyproject.toml`. Both runs install `ontolint==X.Y.Z` from PyPI, so the job runs after
   **Verify**. The Action has no release of its own (no Marketplace listing): the tag is the release.
7. **GitHub release** creates the release of the tag with the text **Build** wrote. It is the only job whose token may
   write to the repository, so it runs no code of the repository. It runs last, so a broken release is not announced, and it leaves a release that exists
   as it is. Write a user name or a language tag such as `@en` in code in the changelog: GitHub notifies the user otherwise.

PyPI refuses to overwrite a version, so a failed publish needs a new version. A failure in
**Verify** or **Action** means the release is on PyPI but broken: fix it and release the next patch version.

`action/requirements.txt` and `action/verify-requirements.txt` are the Action's hash-locked dependency lists
(what ontolint needs, and what checks the PyPI attestation of the ontolint wheel). Regenerate them whenever
`uv.lock` moves (a test compares each with the lock). Renovate's monthly lock file refresh changes `uv.lock`
only, and the hosted Renovate app cannot run these commands for it (`postUpgradeTasks` needs a self-hosted
Renovate with `allowedCommands`), so that pull request does not automerge: check out its branch, run the two
commands, commit the files and push (`git commit -am 'build(deps): regenerate the Action requirements'`), and
merge once CI passes. A runtime-dependency bump is reviewed by hand already and needs the same step:

```bash
uv export --frozen --no-dev --no-emit-project --format requirements-txt --no-header > action/requirements.txt
uv export --frozen --only-group release --no-emit-project --format requirements-txt --no-header > action/verify-requirements.txt
```

The Action cannot pin the wheel it installs by hash: the hash does not exist when the tag's commit is made.
It checks the wheel's PyPI attestation instead (see the README, "GitHub Action"), so the **Action** job above is
also the first proof that the attestation of the release just published verifies from a fresh runner.

## A change that makes the Action need a newer ontolint

The Action installs the release named by `pyproject.toml`, and `uses: ./` installs that same release from PyPI.
A change to `action/entrypoint.py` that needs an option the published release lacks (the one-run Action needs
`--also-write`, #190) makes every `uses: ./` run fail with exit 2 from the moment it is on `main` until the next
release is on PyPI (#342). Do not merge it on its own. Land it in the release flow:

1. Put the change on top of `main` locally (rebase the branch, or merge it without pushing), then run steps 1 to 4
   above on top of it. The release commit is then the head, the tag points at it, and the changelog lists the
   change among the commits since the previous tag. Push as in step 5: `main` and the tag together, nothing after
   the release commit.
2. Step 5 does not remove the window, it only keeps it as short as a release is. Every release has it: the pin
   in `pyproject.toml` is on `main` before the wheel is on PyPI, so `uses: ./` fails from the push until **Verify**
   has passed (tests, CodeQL, build, publish, then PyPI catching up). The only checkout-based consumer that can
   run in the window is `observe-sarif-fingerprints.yml`, a manual experiment started from a throwaway branch (the
   `uses: ./` run of **Action** comes after **Verify**, so after the window); the Action at a tag
   (`uses: arnaudgelas/ontolint@vX.Y.Z`, what users run) is not affected. Do not start a checkout-based run in the
   window. If the release fails and needs a new version, the window lasts until that version is published.
3. **Action** runs the Action at the tag, which now contains the change, both as a user resolves it
   (`uses: arnaudgelas/ontolint@vX.Y.Z`) and from the checkout of the tag (`uses: ./`), so a green **Action** is the
   hosted run of the new Action against the released wheel on both paths. Close the issue with that run as the
   evidence, not with the version bump.
