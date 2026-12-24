> **Reading order:** one canonical sequence for every entry file is in [AGENTS.md § Canonical reading order](AGENTS.md#canonical-reading-order). The lists below are kept as written.

# Contributing to UNIIMENTE

Before material work, read:

1. `AGENTS.md`
2. `docs/PROJECT_COGNITION_SOP.md`
3. `docs/PROJECT_COGNITION_CONTINUITY.md`
4. `docs/PROJECT_SOURCE_CENSUS_2026-09-26.md`
5. `docs/FOUNDER_INTENT_LEDGER.md`
6. relevant active intent records and verbatim sources
7. `docs/RECURSIVE_COLLABORATION_PROTOCOL.md`

Cross-agent coordination began on GitHub issue #117, which still carries the corpus-metabolism directive thread. Live work claims and handoffs are on board #96; see `docs/collaboration/START_HERE.md` and `docs/collaboration/PRODUCTION_LINE_SOP.md`.

## 6-Station Production-Line Workflow

1. **S1 (Spec & Search):** Check `scripts/alchemy_search.py "<topic>"` before inventing new mechanisms. Create or claim a schema-valid `work_orders/WO-XXXX.yaml` declaring exact `owned_paths`, `authority_tier`, and falsification commands. Post a concise claim on issue `#96` before editing.
2. **S2 (Implement):** Work on a dedicated branch strictly inside `owned_paths`. Keep `LIVE=false` by default and never modify founder-only paths (`constitution/*`, `authority/*`, `identity/*`, `policy/consequence_gate.py`, `policy/engine.py`, `governance/integrity/*`, `.github/CODEOWNERS`, or base-branch gate scripts/workflows).
3. **S3 (Adversarial Red-Team) & S4 (Independent Verification):** Must use distinct session IDs (NFKC/casefold normalized) for `Standard`/`Constitutional` Work Orders (at least one distinct reviewer for `Lightweight`). Post pushed commit SHAs on `#96` and the PR.
4. **S5 (Release Integration) & S6 (Docs/Packaging/Release):** Run Tier 2 merge gates, refresh `BOARD.md`, docs, `CHANGELOG.md`, `requirements.lock`, and SBOM outputs.

## Local Verification Commands

Run these before pushing (using Python 3.11+, e.g., the repository venv):

```bash
python -m pytest -q tests/unit/test_factory_os.py tests/unit/test_factory_gate_hardening.py
python -m pytest -q tests/unit/test_developmental_inertness.py tests/unit/test_developmental_isolation.py
python -m pytest -q tests/unit/test_import_layering.py tests/unit/test_repository_map.py tests/unit/test_section5_disposition_index.py
python -m pytest -q tests/unit/test_effect_call_allowlist.py tests/unit/test_no_structural_duplicates.py tests/unit/test_provenance_digests.py
python scripts/ci/check_work_order_locks.py --verify-all
python scripts/ci/check_station_gate.py --verify-all
python scripts/ci/check_private_leaks.py
python scripts/ci/check_authority_singleton.py
python scripts/ci/check_schema_refs.py
python scripts/ci/check_sealed_developmental.py
python -m governance.integrity --check
python scripts/generate_sbom.py --requirements requirements.lock --format cyclonedx --check
python scripts/generate_sbom.py --requirements requirements.lock --format spdx --check
bash -n scripts/founder_merge_queue.sh && bash scripts/founder_merge_queue.sh --dry-run
```

## Non-Negotiable Rules

- **Zero deletion:** Never delete branches, code, experiments, or negative results. Prove `git merge-base --is-ancestor`, push and remotely verify an annotated `archive/lineage/<repo>-pr-<NUM>-<SHORTSHA>` tag, and catalog it in `docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json` before closing any superseded PR. Never force-push.
- **Zero private leaks:** Strictly keep public commits, PRs, docs, tests, and comments scoped to the Kernel and the five Enterprise Organs. Never commit secrets, tokens, private keys, or personal/offline context; store private notes only in private `dababiyoda/uniimente-context`.
- **Single authority & evidence plane:** Do not create a second authority/evidence plane or trust unsigned `actor="founder"` writes. Preserve founder intent, dissent, negative evidence, and provenance.
- **Product delta:** A substantial session must state **what can GREG do now that it could not do before?**

Do not infer the project from one document, branch, PR, experiment, or model summary. State source coverage and unavailable context for material decisions.

No contributor or agent may infer merge, deployment, spending, publishing, credential, financial, or other external-consequence authority from this file.
