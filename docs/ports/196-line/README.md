# Port of #87's wanted mechanisms onto the #196 line

**Date:** 2026-12-23. **Base:** `claude/greg-full-machine-completion-whgiee` at `7342c18f`.
**Status:** patches only. Nothing was pushed to that line; pushing there needs the founder's permission.

Apply with `git am docs/ports/196-line/*.patch` on a branch cut from the base.

| #485's order | Patch | What changes |
|---|---|---|
| 1. Organ identity | 0001 | WealthMachine can no longer forge what the Kernel accepts from DALEOBANKS |
| 2. Witness v2 | 0002, 0003 | The Gate's record keeps evidence confidence, consequence class and exposure ceiling, all signed. v1 records keep their bytes |
| 3. CONTRADICTION-0003 A | 0002 | A forecast of success is recorded; policy never reads it |
| 3. CONTRADICTION-0003 B | not included | Waits on the question below |

## Why the identity mesh itself was not ported

WealthMachine needs a DALEOBANKS key to verify the packet, and HMAC lets a verifier
forge. The mesh would fix that with certificates. In this exchange the Kernel mints
every key anyway, and DALEOBANKS' environment has no `cryptography` package, so the
mesh would add a dependency and isolate nothing more. A second key that only
DALEOBANKS and the Kernel hold closes the same gap. The mesh becomes the right tool
once an organ generates its own key, for example on its own host.

## The question that holds Option B

Option B makes every external action declare that it is contained, reversible,
observable, killable and proportionate. The rule reads "reversible" as "can be undone,
or its persistence is stated and accepted". GREG's `mcp.act` and `daleobanks.publish`
cannot be undone. Whether the founder approving an exact ask also accepts that its
effect may be permanent is the founder's to say, and the ask would have to state it.
Until then, turning Option B on refuses both.

## Effects on open PRs

- **#480** rebuilds the witness with `CommitWitness(**record)`, which fails on a v2
  record: 11 of its 13 tests fail once merged with patch 0002. Calling
  `signer.open_record(record)` instead (patch 0003) makes all 13 pass.
- **#313** conflicts on two adjacent lines in `greg/organs.py`. Keep both changes.

## Evidence

- Organ exchange tests with the real organ code at CI's pins (DALEOBANKS `664ac98c`,
  WealthMachine `0e80582d`), none skipped: 85 passed
  together with the witness tests, at patch 0002. After patch 0003: 41 witness tests pass, and
  58 pass for the organ exchange plus #480's tests with its two-line change
- Full suite: running at patch 0002 when this was committed; no result is claimed yet.
  It does not cover patch 0003.

**Related founder decision:** item B.7 of the 2026-12-16 list on #96 asks whether to provision
asymmetric keys per organ. Patch 0001 does not need that decision and does not settle it.

**Undo:** revert the three commits. v2 records already written still verify only with
patch 0002 or later, so revert before relying on new records, not after.
**Would show it wrong:** a message signed with any key WealthMachine holds being
accepted as DALEOBANKS' own by the Kernel.
