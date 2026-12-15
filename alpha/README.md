# Internal UNIIMENTE Alpha (consequence-inert)

Founder lineage: FOUNDER-RULING-2026-08-22 ruling 7 (drive toward UNIIMENTE Alpha),
ruling 9 (no self-expansion; simulation ≠ reality), SR-001 (no founder authentication
from chat text, hashes or shared keys). Founder execution order step: "internal
UNIIMENTE Alpha".

## Effect, not metaphor

Target effect: one institution that keeps its state across restarts, acts only
inside a standing bounded mandate through the canonical Gate, escalates reserved
matters to Alfonso instead of acting, refuses absolute prohibitions, can be killed
by anyone and cannot resume itself, and shows all of that in one founder view.

Mechanism: composition only. No new authority plane, ledger, identity system or
transport. `EvidenceLedger` (file-backed) is the state; `ConsequenceGate` is the
only action path; Bridge A is the intake; `authority/reserved-matters.yaml` is read,
never edited.

## Run

```
python -m alpha demo    --state DIR    # one write, one escalation, one refusal
python -m alpha cockpit --state DIR    # re-open (= restart) and render
python -m alpha kill    --state DIR --by NAME --reason TEXT
python -m alpha cockpit --state DIR --expected-head sha256:...   # anchored open
```

## What is proven (tests/integration/test_alpha_institution.py, 18 tests)

- mandated internal writes run through the real Gate and emit signed witness v2;
- state survives restart with nothing lost or invented; tampered ledgers refuse to open;
  one writer at a time;
- out-of-mandate class, non-zero cost, reserved matters, unclassified matters and
  sandbox escapes escalate and never reach the Gate;
- absolute prohibitions are refused, not escalated;
- kill persists across restart and refuses action and intake; resume and mandate
  ratification raise `FounderAuthenticationUnavailable`;
- the institution cannot create, ratify or widen its own mandate;
- Bridge A intake lands on the same ledger and requires isolated identity;
- internal runs leave CVO = 0 and HARDENED = 0.

## Known limits (negative evidence, preserved)

- Removing records from the **end** of the ledger (for example a trailing kill)
  leaves a valid chain. It is detected only when the opener supplies a head kept
  outside the directory (`--expected-head`). The cockpit prints the head for that.
- Witnesses are signed with the development HMAC key. A production key is a
  credential act and is founder-gated.
- The one standing mandate's ratification is the founder's chat directive, recorded
  as such. It is not cryptographic founder authentication; no such path exists.
- Nothing here is external reality. No public surface, spend, counterparty contact
  or publication is reachable from this package.
