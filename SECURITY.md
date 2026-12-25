# Security Policy

## Scope & Default Posture

UNIIMENTE / GREG runs **dry-run (`LIVE=false`) by default**. Nothing in this repository authorizes real spending, external publishing, live trading, credential use, or constitutional changes unless the founder explicitly signs and activates an authorized envelope.

Scope strictly covers the Kernel (`uniimente-kernel`) and the five Enterprise Organs (`DALEOBANKS`, `WealthMachineIntelligence`, `RAILSCOUT`, `PumpStation`, `RESEARCH-IN`).

## Supported Versions

| Version / Line | Security Support |
|---|---|
| `main` / `v0.1.x` | Security fixes via reviewed PRs |
| `v1.0.0-rc1` (unmerged Draft lanes `#577`–`#581`, `#584`) | Active adversarial S3/S4 hardening |
| Archived `archive/lineage/*` tags & historical PRs | Preserved read-only as zero-deletion provenance (not supported runtime targets) |

## Vulnerability Reporting

Do **not** open a public issue containing exploit details, secrets, private keys, tokens, or personal context.

1. Use GitHub **Private Vulnerability Reporting** (Security tab -> Report a vulnerability) on `dababiyoda/uniimente-kernel` when enabled, or contact the repository owner (`@dababiyoda`) privately through an out-of-band channel.
2. Include the exact commit SHA, affected path, reproduction steps (synthetic fixtures only), expected invariant, observed behavior, and severity estimate.
3. Expect acknowledgment and triage into a restricted fix branch before public disclosure; include a regression test that fails before the fix and passes after.

## Cryptographic Sovereignty Model

- **Founder Ed25519 keys:** High-consequence commands (`MISSION`, `CRITIQUE`, `AUTONOMY_GRADUATE`, `BODY_STOP`, key rotation, and protected-artifact authorizations) require a verified Ed25519 founder signature validated against the authorized keys under `governance/integrity/founder-keys.json`. Unsigned `actor="founder"` claims are ignored by grading, autonomy folding, and governance gates.
- **Protected constitutional & integrity artifacts:** `constitution/*`, `authority/*`, `identity/*`, `policy/consequence_gate.py`, `governance/integrity/manifest.json`, and `governance/integrity/founder-keys.json` are checked by `python -m governance.integrity --check` (13 protected artifacts). CI lock gates (`scripts/ci/check_work_order_locks.py`) also reserve `.github/CODEOWNERS` and the base-branch gate scripts/workflows as founder-only paths.
- **Zero-env `SecretBroker` & redaction:** Runtime tool adapters and external connectors do not inherit arbitrary host secret environment variables. Logs, receipts, and error responses must never print secrets, tokens, or private keys. External denylist patterns for private-context leak scanning are loaded optionally via `UNIIMENTE_PRIVATE_DENYLIST_FILE` rather than stored in this public repository.
- **Confinement & loopback control plane:** `greg/app/server.py` defaults to `127.0.0.1` (`LIVE=false`), enforces a strict `Host` header allowlist, single-use bootstrap token -> `HttpOnly; SameSite=Strict` cookie scoped to a random owner path, `Origin` / `Sec-Fetch-Site` checks, and per-process CSRF tokens injected only into authenticated HTML. Developmental and `SymbioSoup` verification (`developmental/`, `scripts/mind_frontier.py`) remain air-gapped with zero access to `policy`, `authority`, `constitution`, `greg.body`, or network/filesystem writes.

## Known Security Gaps & Honest Limitations

- `LIVE=true` production operation is **not** yet authorized; dedicated-hardware 72-hour wall-clock soak and macOS supervisor gate `H.G7` remain open.
- PR `#196` remains held out of `main` until `#445`'s WebRTC leak fixes (`--force-webrtc-ip-handling-policy=disable_non_proxied_udp` and `if tunnel:` guard for plain-HTTP `403`/`502` responses) are verified and merged.
- PR `#182` (`policy/consequence_gate.py`) requires manual founder ratification.
- Tag rulesets on `uniimente-kernel`, `DALEOBANKS`, `WealthMachineIntelligence`, and `RAILSCOUT` (`30362853`, `30362870`, `30362859`, `30362871`) do **not** yet cover `refs/tags/archive/lineage/*`.
- Ten public repositories in the broader workspace currently lack branch protection/rulesets (`scripts/founder_merge_queue.sh` tracks the complete list).
- Session IDs in Work Order YAML files are self-declared strings (NFKC/casefold normalized) and do **not** cryptographically prove independent human/model identity.
