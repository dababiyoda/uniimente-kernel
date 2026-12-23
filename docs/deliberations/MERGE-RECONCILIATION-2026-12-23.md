# Merge reconciliation — two lineages of the same ruling

**Date:** 2026-12-23. **Branches:** `claude/uniimente-infinite-goal-chase-rjxvzo`
(PR #87) merging `claude/opus-maximus-audit-eay0ek` (PR #71), which by then
carried `main` through `d64a6c93`.
**Authority:** none. This records merge choices; nothing here ratifies anything.

Both branches implemented the 2026-08 founder rulings independently, so 33 files
conflicted. Where both had built the same thing, the stricter one was kept.

| Subject | Kept | Superseded, in git history at `464e26db` |
|---|---|---|
| Ledger, spine, workflow | PR #71 (SR-001): writer lock, fsync, strict load | this branch's versions |
| Consequence Gate | PR #71: every class needs a pre-existing registered grant | grants required for external classes only |
| Witness v2 | PR #71: raw signed record; v1 dataclass untouched | optional fields on the v1 dataclass |
| Containment (CONTRADICTION-0003 Option B) | this branch: external classes must declare it | PR #71 had no policy check |
| Canary floor input | PR #71: derived from ten packet checks | a stated 0.85 with a written basis |
| Sealed experiments | PR #71: read git at the recorded commit; seals unmoved | frozen byte copies, kept as a no-history fallback |
| Constitutional tripwire | this branch: `governance/integrity`, four records added | — |
| Peer identity | PR #71: signature over message content | channel handshake, kept as `verify_mutual_identity` |
| Changing a chain's constitution | PR #71: refused | `adopt_constitution`, which trusted a caller's string |
| Boot | this branch's `runtime/`; Alpha now boots through it | Alpha's own composition |

## Found while merging

1. **A kill could be escaped.** `python -m alpha kill` wrote its record to
   `ledger.jsonl`; `python -m runtime` opened the same file and ignored it. Boot
   now refuses a killed directory. Alpha can still open one to show the cockpit.
2. **WealthMachine was admitted unauthenticated again.** PR #71 rewrote Bridge A
   from a base that predates the 2026-08-24 fix. Both peers now sign, on Bridges
   A and F, through one function (`bridge_identity.admit_peer`).

## Cost of the stricter core

- Bridges need `WEALTHMACHINE_SIGNING_KEY` set even in-process, so
  `python -m runtime DIR --rehearse` halts without it.
- Live research search must now declare containment as well as hold a grant.

## Awaiting the founder

`governance/integrity` gained four records for changes decided elsewhere: the
retired venture's three registry entries (#103) and the merged Gate. They cite
those decisions. If any citation is wrong, revert the record and boot refuses.

## Where this branch sits (added after the merge)

The active integration line is `claude/greg-full-machine-completion-whgiee`
(#196), about 2,200 commits ahead of this branch from a shared base at
`d64a6c93`. #485 maps #87 onto it. Checked against its head `4227a8ac` by grep
and reading, not exhaustively:

| From this branch | On the line |
|---|---|
| Identity mesh, Witness v2, containment (Option B) | absent and wanted; #485 proposes porting them in that order |
| Founder authentication | the line is ahead: founder-signed envelopes. The caller-string gap recorded here is a gap of this branch |
| Backup and restore drill | the line has `greg/recovery.py`; `provenance/backup.py` duplicates its purpose and should not be ported |
| Module loader, state fabric, event transports | #485: build only against a measured deficit |
| Ledger telemetry, MCP boundary, signed manifests, content store, genome resolver | no equivalent found; no measured deficit recorded either |

So the bottleneck for this branch is porting, not more modules. Register rows
still open here were left unbuilt on purpose: a workflow or experiment DSL (#2),
a graph query language (#18), an agent-to-agent wire protocol (#29) and a broker
(#24) have no consumer, and router benchmarking (#25) needs real outcomes.
