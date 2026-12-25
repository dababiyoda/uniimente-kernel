# UNIIMENTE / GREG — 6-Station Parallel Production-Line SOP

> **Governing Engineering Operating System — Effective December 24, 2026**  
> Applies to every human engineer and every AI session (**Claude Code, Codex, Kimi, Gemini, Antigravity**) across all 14 public repositories.

## 1. Why Git-Native Work Orders (Not Projects v2 API)

GitHub Projects v2 GraphQL returns `403 FORBIDDEN` to GitHub App tokens. Coordination therefore lives **100% in Git + standard GitHub Issues/Labels + Actions**, which every human and AI model can read and operate cleanly:

- **`work_orders/WO-XXXX.yaml`** — machine-validated Work Order contracts & file locks.
- **`BOARD.md`** + **Issue `#554`** — auto-generated live status board across stations and lanes.
- **`scripts/factory_boot.py`** — 10-second boot CLI (`--status`, `--next-task`, `--check-locks`, `--search-alchemy`).
- **`docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json`** — searchable zero-deletion index of archived PRs, reusable primitives, and negative evidence.

## 2. The 6 Specialist Stations

Every change moves sequentially through six stations. **No single session or model may act as both Implementer (`S2`) and Red-Team (`S3`) or Verifier (`S4`) on `Standard`/`Constitutional` Work Orders (at `S4`, `S5`, `S6`, and `DONE`).** `Lightweight` Work Orders reaching `S4`/`S5`/`S6`/`DONE` require `author_session` plus at least one distinct reviewer (`red_team_session` or `verifier_session`). Session IDs are self-declared text strings normalized with NFKC, `Cc`/`Cf` stripping, `.strip()`, and `.casefold()` — this gate records declared independence and catches trivial/invisible reuse, and does **not** cryptographically prove independent identity or defeat all Unicode homoglyphs.

| Station | Role | Hard Exit Gate |
|---|---|---|
| **`S1`** | **Architect & Spec** | Declares target effect, runs `alchemy_search.py`, locks exact `owned_paths`, defines acceptance/falsification commands, sets `authority_tier`. Zero overlap with active `S2` locks. |
| **`S2`** | **Specialist Implementer** | Works on `wo/<id>-<slug>` strictly inside `owned_paths`. Runs fast suite locally before pushing ONCE. Tier 1 Fast PR CI (`<5 min`) green. |
| **`S3`** | **Adversarial Red-Team QA** *(distinct session)* | Attacks hostile inputs, gate/authority bypasses, replay, prompt injection, STOP child leaks, and mutants. Zero unresolved high/critical findings. |
| **`S4`** | **Independent Verifier** *(distinct session)* | Clean-checkout replay of exact commit SHA, zero skipped gates, truthful evidence tier stamped. |
| **`S5`** | **Release Integrator** | Runs Tier 2 Merge Queue CI (`<15 min`), keeps Kernel ↔ Organ pins synchronized, archives superseded branches via annotated `archive/lineage/*` tags (treated as permanent under zero-deletion policy; ruleset `30362853` does not yet cover `refs/tags/archive/lineage/*`). |
| **`S6`** | **Docs, Packaging & Release** | Synchronizes READMEs, Docker/app installers, CHANGELOG, SBOM, `BOARD.md`, and verifies zero private leaks. |

## 3. Parallel File-Lock & Anti-Stall Rules

1. Every active `S2..S6` Work Order declares exact `owned_paths` in `work_orders/WO-XXXX.yaml` (never locking the whole `work_orders/` directory; newly added, schema-valid, non-colliding `work_orders/WO-*.yaml` files are self-covering).
2. Tier 1 CI runs `check_work_order_locks.py --verify-all` plus PR-diff checks (`--base-ref ... --branch ...`) and `check_station_gate.py --base-ref ... --min-station S2`, failing immediately if active `S2..S6` Work Orders overlap (segment-safe `PurePosixPath` matching), if any changed file lacks an active `S2..S6` owner on the PR branch (or if a renamed source path is locked), if a non-`Constitutional` Work Order claims or encloses a founder-only path, or if any session ID repeats. Tier 2 Merge Queue CI raises the diff floor to `--min-station S5`. Locks held on the base by another branch count too. Submodules are refused, and the leak guard reads every commit of the PR.
3. Any `S2` claim idle for **>24 hours** (`expires_utc` passed) is flagged for lock release; `S3..S6` locks remain active while unmerged, and **branches are preserved, never deleted**. The owning branch releases its own order in place, to `DONE` or back to `S1`, with its scope unchanged.
4. **Legacy PRs & fleet PRs:** Pre-Wave-1 open PRs (e.g., `#549`, `#551`) need a Work Order or explicit founder grandfather exemption before passing Tier 1 diff gates (the gate is not weakened). Merge the 13 fleet alignment PRs after `#577` lands and repoint their doc links from `factory/wave1-alignment-and-ci` to a permanent ref.

## 4. Tiered CI Architecture (Zero Tests Removed)

- **Tier 0 (`concurrency: cancel-in-progress: ${{ github.event_name == 'pull_request' }}`):** Cancels superseded PR runs on new pushes while never auto-cancelling pushes to `main` / integration line, tags, nightly runs, or manual dispatches (Dec 23 `#548` ruling).
- **PR Gate (`.github/workflows/pr-base-gate.yml`):** The check to require in the branch ruleset. It enforces an explicit PR base-branch allowlist (`main`, `claude/greg-full-machine-completion-whgiee`), runs the lock, station, leak, singleton and integrity checks with `PYTHONSAFEPATH=1` / `python -P` from the **base** branch over the PR as files, so a PR cannot change or shadow its own judge, and never runs PR code. GitHub reads this workflow from the default branch, so it starts once it is on `main`; until then (and until a founder-activated GitHub ruleset restricts PR base targets and switches checkout `ref:` to `default_branch`), Tier 1 and Tier 2 run the PR's own copy of the gates and prove nothing against a PR that edits them.
- **Tier 1 (`.github/workflows/tier1-fast-pr.yml`, `<5 min`):** Runs on every PR (with `PYTHONSAFEPATH=1` / `python -P` and base-branch allowlist) — Work Order locks, PR-diff coverage & branch collision check, Station separation (`>= S2`), private-leak guard (optional external `UNIIMENTE_PRIVATE_DENYLIST_FILE`), authority singleton, schema refs, and tests mapped to changed source/test files via `scripts/ci/select_tests_for_diff.py`.
- **Tier 2 (`.github/workflows/tier2-merge-gate.yml`, `<15 min`):** Runs on `station:s5-merge-ready` PRs (passing `--base-ref` to `--verify-all` and enforcing PR-diff `--min-station S5`) and pushes to `main` / integration line (passing `--base-ref HEAD` so merged signed founder WOs stay green) — core integration, STOP process cleanup, and factory tests.
- **Tier 3 (`.github/workflows/canonical-ci.yml`, Nightly `02:00 UTC` once on `main` + Release Tags + `ci:full` / `station:s5-merge-ready` PRs on `labeled`/`synchronize`/`reopened`):** Full 13,800+ test suite, deduplicated Job 6 mutation checks, Playwright Chromium, and real macOS/Linux supervisor verification.

## 5. Zero-Deletion Mechanism Alchemy Protocol

Never delete branches, experiments, or negative results. Before closing any PR proven 100% contained via `git merge-base --is-ancestor`:

1. Create and push annotated tag `archive/lineage/<repo>-pr-<NUM>-<SHORTSHA>` (treated as permanent under zero-deletion policy; note GitHub ruleset `30362853` does not yet cover `refs/tags/archive/lineage/*`).
2. Verify remote tag presence with `git ls-remote --tags origin`.
3. Record provenance, transferable primitives, and known failures in `docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json`.
4. Close the PR with a provenance comment linking the archive tag and catalog ID (`scripts/alchemy_archive.py --close-prs` requires an explicit `--allowlist-file` and always protects `#182`, `#196`, and `#582`).

## 6. Recursive Self-Improvement Loop

Every shipped Work Order logs cycle metrics to `docs/factory/throughput_log.jsonl`. Weekly workflow `.github/workflows/factory-retro.yml` runs `python3 scripts/factory_retro.py` to detect regressions in CI latency, lock collisions, or defect escape rate and outputs concrete `S1` improvement Work Order proposals.

## 7. Quick Boot Checklist (60 Seconds)

```bash
python3 scripts/factory_boot.py --status
python3 scripts/factory_boot.py --next-task --station S2
python3 scripts/alchemy_search.py "<capability-or-topic>"
```

## 8. Founder-Only Reserved Actions

`constitution/*`, `authority/*`, `identity/*`, `policy/consequence_gate.py` and its full transitive local import closure (`policy/__init__.py`, `policy/engine.py`, `compiler/__init__.py`, `compiler/ucl_compiler.py`, `compiler/ucl_parser.py`, `provenance/__init__.py`, `provenance/commit_witness.py`, `provenance/digests.py`, `provenance/ledger.py`, `adapters/__init__.py`, `adapters/contract_validation.py`), `governance/__init__.py`, `governance/integrity/*` (`manifest.json`, `founder-keys.json`, `__init__.py`, `__main__.py`), the CI gate scripts/workflows (`pr-base-gate.yml`, `tier1-fast-pr.yml`, `tier2-merge-gate.yml`), `.github/CODEOWNERS`, `LIVE=true`, real credentials/keys, real spend, external publishing, and major capital allocations require explicit founder authorization. The CI lock and station gates refuse any diff touching those paths, or shadowing any Gate closure module, unless authorized against the base branch's verifier and keys. Station and session names never unlock them.

- **`governance.integrity authorize`** signs only the 12 `manifest.json` artifacts and new `constitution/*.ucl`, `authority/*.yaml`, and `identity/*.yaml` files.
- **`governance/integrity/founder-keys.json`**: initial genesis enrollment (`python -m governance.integrity enroll`) is refused by default on PRs and requires either a direct founder commit/override or setting the founder-controlled GitHub Actions variable `FOUNDER_GENESIS_KEY_ID=<ed25519:...>` matching the single enrolled key (clear it after merge; note this variable is only as strong as who holds repo-admin access to edit Actions variables). Once a genesis key exists, every later key change must append a signed `INTEGRITY_KEYS` envelope (`python -m governance.integrity keys`).
- **Every other founder-only path** (including `policy/engine.py`, Gate closure helper modules, CI gate scripts/workflows, `manifest.json`, `.github/CODEOWNERS`) is refused by `governance.integrity authorize` and has no signature route in record version 1; Alfonso must review and merge those paths directly.

Draft PRs stage proposed ownership locks at `docs/collaboration/CODEOWNERS.proposed`; Alfonso copies and commits it as `.github/CODEOWNERS` directly via `scripts/founder_merge_queue.sh`.

## 9. `#539` Identity-Split Runbook (Founder-Executed)

Work Order session IDs are currently self-declared strings (see §2). Issue `#539` tracks moving to cryptographically distinct identities across automated coding sessions, reviewers, and the founder account:

1. **Separate founder account/key from automation:** Keep founder Ed25519 signing keys offline/hardware-backed; never expose them inside agent sandboxes or CI environment variables.
2. **Distinct GitHub identities / GitHub Apps:** Provision separate non-admin bot/App identities for `builder` (`S2`), `red-team`/`verifier` (`S3`/`S4`), and `integrator` (`S5`), so branch rulesets and `required_review_thread_resolution` enforce separation at GitHub's boundary instead of relying solely on self-declared strings.
3. **Update `CODEOWNERS` & rulesets:** After applying `docs/collaboration/CODEOWNERS.proposed` -> `.github/CODEOWNERS`, require founder code-owner review on protected paths and keep `bypass_actors: []`.
4. **Verify audit trail:** Record the resulting key/app fingerprints in `governance/integrity/` only via a founder-authorized commit (`enroll`/`keys` for `founder-keys.json`, `authorize` for manifest artifacts, or direct founder commit).
