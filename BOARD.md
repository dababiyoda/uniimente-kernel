# UNIIMENTE / GREG — Live 6-Station Factory Board

> **Updated:** 2026-12-24 (Wave 1A Launch)  
> **Canonical Alignment:** [`docs/FOUNDER_CANONICAL_ALIGNMENT.md`](docs/FOUNDER_CANONICAL_ALIGNMENT.md)  
> **Production-Line SOP:** [`docs/collaboration/PRODUCTION_LINE_SOP.md`](docs/collaboration/PRODUCTION_LINE_SOP.md)  
> **Private Context Repo:** `dababiyoda/uniimente-context` (authorized workspaces only)  
> **Quick Boot:** `python3 scripts/factory_boot.py --status`

## Active Work Orders by Wave

| ID | Station | Lane | Repo | Title |
|---|---|---|---|---|
| `WO-0001` | `S2` | `factory` | `uniimente-kernel` | Tier 0–3 Fast CI, Job 6 duplicate fix & concurrency auto-cancel |
| `WO-0002` | `S2` | `factory` | `uniimente-kernel` | Git-native 6-Station Factory OS, locks, leak guard & Alchemy engine |
| `WO-0003` | `S1` | `factory` | `all-14-repos` | Sync AGENTS/CLAUDE/GEMINI contracts & run zero-deletion PR archival |
| `WO-0004` | `S1` | `core` | `uniimente-kernel` | Fix 3 residual STOP termination bugs & restore #542 supervisor record |
| `WO-0005` | `S1` | `core` | `uniimente-kernel` | Land converged #196 onto main (merge commit, non-linear ruleset) |
| `WO-0006` | `S1` | `organs` | `RAILSCOUT` | Verify & merge #9/#13 (first executable code on RAILSCOUT/main) |
| `WO-0007` | `S1` | `organs` | `DALEOBANKS`+`WMI` | Converge signed per-organ bridge (#96/#44/#48/#49/#50/#51/#106/#107/#109/#110) |
| `WO-0008` | `S1` | `organs` | `PumpStation`+`RESEARCH-IN` | Land wallet fix + exchange (#16/#23/#24), RESEARCH-IN #24 & gods-eye #4 |
| `WO-0009` | `S1` | `app` | `uniimente-kernel` | Graduated 8w–8m Autonomy (`AUTONOMY_GRADUATE`) + Founder Grading Desk |
| `WO-0010` | `S1` | `core` | `uniimente-kernel` | Shared Regenerative Treasury & Per-Organ Metabolic Homeostasis |
| `WO-0011` | `S1` | `tools` | `uniimente-kernel` | Governed MCP/WIT tool adapters (VoiceStudio, hyperframes, gods-eye, REA) |
| `WO-0012` | `S1` | `app` | `uniimente-kernel` | Turnkey "Press Turn On" Desktop App, Docker Compose & 72h Dry-Run Proof |
| `WO-0013` | `S2` | `organs` | `uniimente-kernel` | Graded dry-run cycle: real organs -> Grading Desk -> proposed brief form |

## Coordination Rules

- **Why not Projects v2 API?** GitHub Projects v2 GraphQL returns `403 FORBIDDEN` to GitHub App tokens. `work_orders/*.yaml` + Issues/Labels + CI checks work identically for every human and AI model.
- **Zero-Collision Locks:** `python3 scripts/ci/check_work_order_locks.py --verify-all`
- **Anti-Self-Review:** `S2 != S3 != S4` for `Standard`/`Constitutional` changes.
- **Zero Deletion:** Tag (`archive/lineage/*`) & catalog in `docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json` before closing any git-verified contained PR.
