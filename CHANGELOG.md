# Changelog

All notable changes to UNIIMENTE / GREG are documented in this file.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), with truthful status labels distinguishing unmerged Draft release candidates from merged `main` history.

## [Unreleased] — v1.0.0-rc1 (Draft PRs, Unmerged)

### Added
- **6-Station Factory OS (`#577`, Draft):** Git-native Work Order contracts (`work_orders/WO-*.yaml`), `BOARD.md`, base-branch gate workflow (`.github/workflows/pr-base-gate.yml`), tiered CI (`tier1-fast-pr.yml`, `tier2-merge-gate.yml`), zero-deletion Mechanism Alchemy catalog & search (`docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json`, `scripts/alchemy_search.py`), external-denylist private-leak scanner (`scripts/ci/check_private_leaks.py`), and `scripts/alchemy_archive.py`.
- **Owned Process Registry & STOP Hardening (`#578`, Draft):** Launch-time `OwnedProcessRegistry` process-tree tracking, STOP attribution/hardening tests, and `#445@afae62af`'s `host_socket_filter` containment test isolation monkeypatch.
- **Governed Tool Adapters (`#579`, Draft):** Subprocess/MCP adapter boundaries (`greg/tools/`) for `gods-eye-view`, `hyperframes`, `REA`, and `VoiceStudio` (AGPL-3.0 kept strictly out-of-process), deduplicated `_probe_node` helper on `BaseToolAdapter`.
- **Shared Regenerative Treasury & Capital Metabolism (`#580`, Draft):** `capital/metabolism.py` homeostasis (`THRIVING -> CONSERVING -> HIBERNATING -> APOPTOSIS`) and regenerative allocation waterfall reusing `provenance.digests.compact_json_bytes`.
- **Graduated Autonomy & Founder Grading (`#581`, Draft):** Cryptographically verified founder-signed `CRITIQUE` folding in `greg/autonomy.py`, `MIN_QUALITY_FLOOR = 0.50` in `greg/grading.py`, and deduplicated score validation.
- **Turnkey GREG App & Dry-Run Lab (`#584`, Draft):** Loopback thin control plane over real Body (`greg/app/server.py`, `python -m greg.app`), lock-free Master STOP, 5-step onboarding PWA UI, bounded deduplicated Sleep-Time Compute (`greg/sleep_compute.py`), strict digital-only functional morphogenesis (`greg/funnel_morphogenesis.py`), governed Computer Use fabric (`greg/computer_use.py`), desktop/Docker scaffolding (`apps/greg-desktop/`, `deploy/`), and signed receipt verifier + soak runner (`greg/lab.py`).
- **Mechanism Alchemy Supply-Chain Index & Mind Frontier (`#584` WS3.2–WS3.3):** 25 curated supply-chain entries across `build-your-own-x` (metadata/URL links only, `license: null`), `agent-skills` (MIT), `knowledge-work-plugins` (Apache-2.0), `egregore` (MIT, preserving `ALC-egregore-kimi-clarity`), and `REA-Reverse-Engineering-Anything` (MIT, including `ADR-0002` as `NEGATIVE_EVIDENCE`); single shared `greg/alchemy_catalog.py` helper reused by `scripts/alchemy_search.py`, `greg/sleep_compute.py`, `greg/genesis.py`, and `scripts/mind_frontier.py`; air-gapped `scripts/mind_frontier.py` + `tests/unit/test_developmental_isolation.py`.
- **Enterprise Open-Source Release Gates (`#584` WS4):** `SECURITY.md`, `CHANGELOG.md`, upgraded `CONTRIBUTING.md`, `docs/collaboration/CODEOWNERS.proposed` (staged outside `FOUNDER_ONLY_PATHS`), `docs/API_AND_SCHEMAS.md`, `scripts/generate_sbom.py` (deterministic CycloneDX 1.5 & SPDX 2.3 JSON), `requirements.lock` (53 pinned venv packages), and expanded `scripts/founder_merge_queue.sh`.

### Companion Organ Draft PRs (Unmerged)
- **`PumpStation#29` (`6c57f22a`, Draft):** Reconciles `#15` Kernel contract adapter + `#22` supersession withdrawal onto `main@fe6e6d59` while keeping `origin/main`'s GPLv3 `LICENSE` and `package.json` `"MIT"` verbatim (flagged for founder/legal reconciliation) and fixing Prettier + 6 latent `#15` defects (dry-run only).
- **`RESEARCH-IN#26` (`f9d92eba`, Draft):** Runnable hardened Docker Compose + stdlib read-only BM25 SQLite API (`178MB`, non-root `uid=10001`, loopback-only, SSRF-guarded, `LIVE=false`).

### Changed
- `docs/collaboration/PRODUCTION_LINE_SOP.md`: Added `#539` identity-split runbook reference while keeping truthful Projects v2 `403` and ruleset `30362853` notes.
- `docs/collaboration/REPOSITORY-METABOLISM-2026-09-25.json`: Registered `SECURITY.md`, `CHANGELOG.md`, `requirements.lock` under `section5_index.rows`.

### Known Open Items (Not Complete in RC1)
- 72-hour continuous wall-clock unattended soak on dedicated always-on hardware (`python -m greg.lab soak --duration-hours 72`).
- macOS real supervisor gate `H.G7` (`#542` failure record kept honestly open).
- PR `#182` (`policy/consequence_gate.py`) manual founder ratification.
- PR `#196` -> `main` held until `#445` includes both WebRTC/empty-page fixes (`8013119170`) and independent S3/S4 sign-off passes.
- Held lockstep pair `DALEOBANKS #112` + `WealthMachineIntelligence #53` (`WMI #48` `needs_more_evidence` ceiling vs `#45/#47` `"go"` and diverged Kernel pin `13a68372`).
- Applying `docs/collaboration/CODEOWNERS.proposed` -> `.github/CODEOWNERS`, extending tag rulesets (`30362853`, `30362870`, `30362859`, `30362871`) to `refs/tags/archive/lineage/*`, and protecting the 10 currently unprotected public repos.
- Explicit founder `LIVE=true` transition (remains strictly `LIVE=false`).

## [0.1.2] — Pre-RC1 Boundary Baseline
- `uniimente-kernel-boundaries` (`pyproject.toml`): `adapters`, `contracts` (28 JSON Schemas), `events`, `provenance` boundary packages (`jsonschema>=4.20,<5`, `rfc3339-validator==0.1.4`).
- `developmental/` stdlib-only `TARGET_FORM_001` benchmark (`SIMULATED_NOT_AUTHORIZED`).
