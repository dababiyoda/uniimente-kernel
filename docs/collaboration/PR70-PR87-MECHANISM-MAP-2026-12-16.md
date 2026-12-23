# #70 and #87: mechanism map against the integration line (2026-12-16)

Founder directive of 2026-12-15 ("OPUS MAXIMUS ABSOLUTUM"), section VIII: metabolize #70 (runtime spine) and #87 (constitutional mechanisms) through a mapping and bounded changes, coordinated with their owners. This record is the mapping. It changes no code, closes no PR and grants nothing.

| | Head | Not contained in the line | Files vs line |
|---|---|---|---|
| #70 `claude/track-a-runtime-spine` | `933ce8e9b51fe78966ff3de566e3768155b74324` | 25 commits | 66 absent, 2 differ |
| #87 `claude/uniimente-infinite-goal-chase-rjxvzo` | `464e26dbbf991c4f81b0a668a3a2426d84116b3c` | 102 commits | 64 absent, 31 differ, 1 identical |
| Line `claude/greg-full-machine-completion-whgiee` (#196) | `0b19c2eab72eb5606d9afb81111a8d726713414c` | | |

Method: for every file each PR changes against its own base, check whether the line has the same path, and whether the blob is identical. Then look for each named mechanism under other names (grep plus reading). "Absent" means no path and no equivalent found. It does not mean the mechanism is worthless.

## #70: runtime spine (Track A)

Already placed: `GREG-RECONCILIATION-2026-09-30.json` classifies #70 as SUPERSEDED_IMPLEMENTATION_ASSUMPTION at node N2. The canonical runtime is `greg/body.py`, supervised.

| Mechanism (#70 path) | On the line | Disposition |
|---|---|---|
| Verified-deficit rule (`capabilities/deficit.py`: required + failed + unserviceable before any search) | `greg/genesis.py` `deficit.opened.verification` | EXTRACTED (REPOSITORY-METABOLISM-2026-09-25) |
| Runtime spine, mission, contract events (`runtime/*.py`) | `greg/body.py`, `greg/missions.py`, `greg/journal.py` | SUPERSEDED by the canonical Body; branch kept |
| P3 Route B seam (two implementations, `runtime/seam/`) | none | HISTORICAL evidence of linker-controlled routing; no line consumer |
| Protected evaluator, held-out cases, chamber (`runtime/evaluator/`) | none on the line | **Frozen experiment: preserved untouched on #70's branch.** Not ported, not re-run, its evaluator not modified, its references not copied |
| Closure spec and episodes (`runtime/closure/`, `runtime/evidence/*.json`) | none | HISTORICAL. #70's twelfth closure condition is **not manufactured** here |
| Event transport (`events/transport.py`) | none | OPEN, shared with #87 (below) |
| Knowledge graph, state fabric, versioning, module loader, discovery, implementation router | none under these names; routing in `greg/routing.py`, capability registry in `greg/capabilities.py` | FUTURE_NODE: build only against a measured deficit (Final Build Order, 2026-09-11 correction) |

## #87: constitutional mechanisms (section VIII items)

#87 is active: its owner continued it on 2026-12-15 (comment 7744448525). Nothing here supersedes that work.

| Item | #87 | On the line | Disposition / next |
|---|---|---|---|
| Historical reproducibility apart from live integrity (CONTRADICTION-0002 A) | per-path frozen copies under `evolution/repair/continuity/*.frozen` | `evolution/repair/continuity/` content-addressed store; `governance/integrity/` with founder-signed authorization | EXTRACTED 2026-10-14, re-expressed (Founder Intent Ledger, "CONTRADICTION-0002 Option A"); #87's path-string authorization superseded by signed envelopes |
| Append-only amendments | `docs/release/package-3/AMENDMENT-002`, `Amendment(...)` | append-only witness, `docs/mechanisms/MC-0001-append-only-witness.md` | PARTLY on the line: witness append-only yes; amendment records not ported |
| Witness v2 (belief, confidence, authority, exposure kept on the record) | `provenance/witness_v2.py` | **absent** (`provenance/witness.py`, `commit_witness.py` v1) | OPEN. A port touches every Gate commit and changes the record contract: needs #87's owner and the integration owner |
| Workload identity adopted in live bridges | `identity/mesh.py` (SPIFFE, mutual TLS from the declared registry) | SPIFFE names in adapters and `autonomy/levels.py`; no mesh | OPEN |
| No shared-secret impersonation between organs | `identity/mesh.py` | **open on the line**: Founder Intent Ledger, 2026-10-23 failure evidence, "WealthMachine holds DALEOBANKS's key in order to verify it, and HMAC lets a verifier forge" | OPEN; #87's mesh is the candidate mechanism |
| Peer-organ identity and transport parity | `adapters/bridge_transport.py` (differs), `events/transport.py` | `adapters/bridge_transport.py` (older); no transport interface | OPEN |
| Predicted success apart from evidence confidence (CONTRADICTION-0003 A) and containment requirements (B) | `policy/engine.py` `predicted_success_probability`, `CONTAINMENT_REQUIREMENTS` | **absent**; the founder ruling that ratified A+B *is* on the line, byte-identical | OPEN. **Measured 2026-12-16:** applying #87's `policy/engine.py` diff to the line fails 10 tests (7 in `test_consequence_gate.py`), because every external-class proposal, GREG's `mcp.act` included via `greg/authority.py`, is refused until its caller declares containment. Option A alone (a field never read by `evaluate`) is separable and inert |
| Fail-closed | throughout | throughout (57 files) | No gap found at this granularity |
| Autonomy issuance authorizer | caller string | `autonomy/levels.py` founder-signed `AUTONOMY_GRANT` (acceptance I.G5 CLOSED) | Line is ahead of #87 here |

## Bounded changes, and why none landed in this record

- **CONTRADICTION-0003 B** is not bounded. It narrows admission for every external action on the canonical Gate, so the callers must declare containment first. It is a founder-ratified narrowing, so it is wanted; it needs a plan for its callers, not a file copy.
- **Option A alone** is bounded and inert, but on its own it changes no behaviour (the field is never read when deciding). It is worth landing only with its consumer, Bridge D scoring, which the line lacks.
- **Witness v2, identity mesh, event transport** each change a shared contract and have an active owner on #87.

Proposed split (for #87's owner and the #196 integration owner to accept or change):
1. #87's owner ports the identity mesh onto the line first, because it closes the open HMAC verifier-can-forge gap.
2. Then Witness v2.
3. Then CONTRADICTION-0003 A+B together with the caller declarations.
4. #70 stays on its branch as history and frozen evidence.

Authority delta: none. VEPMC: 0.
