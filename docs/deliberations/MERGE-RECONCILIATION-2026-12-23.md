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
