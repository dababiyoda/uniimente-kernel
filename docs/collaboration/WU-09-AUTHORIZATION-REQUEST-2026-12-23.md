# WU-09: authorization request for bounded autonomy, 2026-12-23

**Status: prepared, unsigned. Recommendation: do not sign yet.** The code that would obey the grant is not built. Asks:
S59.A1 (sandbox) and S59.A3 (founder tier).

## What exists

- `greg/autonomy.py` reports the level the evidence has earned, up to SUPERVISED_CANARY, and withdraws a standing
  approval as soon as a run it allowed is refuted or ineffective. The map said neither existed; corrected here.
- `autonomy/levels.py` verifies a founder-signed `AUTONOMY_GRANT` for one exact subject, tuple and level, once.
- **Missing:** the running Body does not accept the command. And `duration` is a text label: nothing in
  `autonomy/levels.py` reads it, so a grant signed today would never expire.

## What is requested

| | |
|---|---|
| **Capability** | `fs.write`: write one text file inside a mission's own workspace |
| **Purpose** | Stop asking you to approve the same reversible workspace write in every new mission |
| **Scope** | That capability, that action, that target pattern. A new mission still needs your signature, and must already allow `fs.write` |
| **Level** | A5, "execute reversible, low risk" |
| **Resources** | $0. No network, no credentials, no path outside the workspace |
| **What it could do** | Write a wrong or unwanted file in a mission workspace. It could not send, publish, spend or change your other files |
| **Limits** | 30 days; at most 50 uses; developmental sandbox only |
| **Ends at once** | You revoke it; pause, stop or restore; one refuted or ineffective run; expiry; the 50th use |
| **Sandbox fit** | Local and reversible, and no outside effect. It does not graduate GREG or raise any other capability |

## What you would sign

Shown so that you can judge it. It carries no signature, nonce or key, and is not a grant.

```json
{"subject": "spiffe://uniimente.internal/greg/body",
 "tuple": {"capability": "fs.write", "domain": "mission-workspace", "action": "write", "resource": "text-file",
           "target": "fs:<mission workspace>/*", "consequence_class": "reversible_local",
           "environment": "developmental-sandbox", "budget_usd": 0.0, "duration": "30 days"},
 "level": 5}
```

The use limit and end date have no field in this body. The builder must add both, or the grant cannot be bounded.

## Evidence to require before signing

1. On a real `greg run`: with the grant, a second mission's matching write runs without an ask; without it, it asks.
2. Refused: another capability, target or environment; any cost; a mission that does not allow `fs.write`; a device
   key; a replayed grant; an expired, exhausted or revoked one.
3. One refuted run ends the grant before the next dispatch, and a restart or restore does not bring it back.
4. Every use names the grant in its receipt. A mutation gate shows each limit is tested.

All four can be built with test keys, which prove enforcement and grant nothing. #358 has already built expiry, use
limits and revocation for read-only methods, so the builder should extend that, not start a second grant path.

## Your decision

Whether you want this grant at all, and whether `fs.write` is the right first one. Neither blocks building the
enforcement in the sandbox.
