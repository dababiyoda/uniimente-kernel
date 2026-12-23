# Four amendment records, with their evidence, for the founder to ratify or correct

**Status: NOT RATIFIED.** Alfonso Lopez said on 2026-12-23 that none of the four is ratified, and asked for all four
and their evidence in one place. This document is an agent's comparison. It decides nothing. A GitHub account name,
a merged pull request and an agent's file are all listed as what they are, not as authority.

The records live in `governance/integrity/__init__.py` (`AMENDMENTS`) on draft #87. The integration line (#196) does
not use them: it accepts only a signature from an enrolled founder key, and no key is enrolled.

## Summary

| # | File | Change | Meaning preserved? | Recommended answer |
|---|---|---|---|---|
| 1 | `authority/legal-principals.yaml` | removes `IVIO_NEMT_LLC` | yes | ratify, with the citation corrected |
| 2 | `identity/agent-registry.yaml` | removes `ivio_sales_agent` | yes | ratify, with the citation corrected |
| 3 | `identity/organ-registry.yaml` | removes the `ivio_nemt` organ | yes | ratify, with the citation corrected |
| 4a | `policy/consequence_gate.py`, SR-001 step | a grant must exist before execution; no blind retry | yes, stricter | ratify |
| 4b | `policy/consequence_gate.py`, witness v2 step | Gate records keep confidence, class, ceiling and forecast | yes, stricter | review the exact bytes, then sign |

One finding applies to all four: `constitution/amendment-policy.ucl` asks for a written proposal, an adversarial
review, a 72-hour wait and a **signed** decision record with the hash before and after. No evidence was found that
this ceremony was followed for any of them. Whether these files fall under "constitutional amendment" or under the
lighter rule is itself for the founder to say; the policy names clauses, not files.

## Records 1 to 3: retirement of IVIO-NEMT

**Original decision.** The founder's directive of 2026-09-13 to remove IVIO-NEMT as an active venture. The directive's
own text was not found in the repository. What survives is the message of merge commit `d7c235ae` (#103):
"Founder-authorized removal of IVIO-NEMT as an active venture (2026-09-13)... PR is for founder review; do not merge
without explicit approval." GitHub shows #103 opened and merged by the account `dababiyoda` on 2026-09-13T04:14:31Z.
That is consistent with the founder merging it. It is not proof of who acted.

**Exact change.** Every changed line in the three files:

| File | Lines removed | sha256 before | sha256 after |
|---|---|---|---|
| `authority/legal-principals.yaml` | the `IVIO_NEMT_LLC` entry (an LLC, status `proving_ground`) | `bdbe881c...` | `bff91ae68dcf54aed7e4021c30d5230a25b35a2167928ddd70842702a2bd732b` |
| `identity/agent-registry.yaml` | the `ivio_sales_agent` entry (level 0, no grants) | `5c8b7b47...` | `533e919e6c1cb918cfd249765f35ab24efc24729d79af804d09d96d65d45d20e` |
| `identity/organ-registry.yaml` | the `ivio_nemt` entry (status `planned`); two blank lines added | `7a789552...` | `995810a39c21f7e8da811598fdd83e2fe07127c51656c9652d2283d98c3f1085` |

Reproduce with `git diff d7c235ae^ d7c235ae -- authority/legal-principals.yaml identity/`.

- **Who had authority:** the founder. Only `alfonso` may ratify.
- **Meaning preserved:** yes. No other principal, agent, organ, grant or rule changed.
- **Conflict with later instructions:** none found.
- **Unintended expansion or contraction:** none. The one contraction (a retired venture can no longer act) is the point.
  IVIO still appears in frozen experiment copies and historical documents, as the preservation rule requires.
- **Proportionate enforcement:** yes. The live files equal the "after" digests, which are also the integration line's
  baseline, so nothing is blocked today.
- **What is wrong with the records:** they cite `docs/release/package-3/AMENDMENT-002-subject-binding.md`. That file is
  about test bindings, was written by an agent, and only mentions this change in passing. The right source is the
  founder's 2026-09-13 directive, evidenced by #103.

## Record 4: the Consequence Gate, in two steps

The record treats one jump as a single amendment. It is two changes with different authority.

The record starts from `3b78eb2f...`, the Gate as #87 had changed it in August. On main the Gate never had those bytes:
it went from `0b133b57...` to SR-001's `1c189be5...`. The record describes a merge of two lines of work, so its "before"
is true of #87 only. An earlier record in the same list (`0b133b57...` to `3b78eb2f...`, 2026-08-23) covers that August
change. It is not one of the four, was also written by an agent, and is not ratified either; ratifying 4a and 4b makes
it unnecessary, because its bytes are in no current branch head but #87's history.

### 4a. SR-001 (main: `0b133b57...` to `1c189be5...`, merge `b2f101a9`, #98, 2026-09-10)

**Original decision.** `docs/SR001_MERGE_STATUS.md` quotes the founder: "Yes merge and push" and "Continue until done".
The packet the founder was answering had recommended HOLD, and said so. The same page limits the approval: no
deployment, activation, credentials, external effects or authority expansion. #98 was merged by the account
`Artificial-Egregore-Uniimente`. The quotation was recorded by an agent.

**Exact change.** (1) An executor runs only under a grant that already exists and is registered; the Gate no longer
issues one to itself. (2) A supplied grant must match the registered one exactly and be bound to this actor, objective
and target. (3) A dispatch claim is written before anything runs, so the same proposal or grant cannot run twice.
(4) An executor that raises becomes `reconciliation_required`, not `failed`, and keeps its budget reservation.

- **Who had authority:** the founder.
- **Meaning preserved:** yes, and stricter. Each of the four removes a way through.
- **Conflict with later instructions:** none found. (1) is what "models do not manufacture authority" requires.
- **Unintended effect:** (1) covers internal reversible actions too, so those callers must obtain a grant first. The
  integration line does (`greg/authority.py`).
- **Proportionate:** yes. These bytes are the integration line's baseline.

### 4b. Witness contract v2 (`1c189be5...` to `f735b8e6...`)

**Original decision.** The founder's ruling of 2026-08-22 (ruling 3) and of 2026-08-23, CONTRADICTION-0002: "authorize
the minimum necessary migration of policy/consequence_gate.py so new actions emit Witness Contract v2", and "Missing
historical fields remain UNRECORDED". Text: `docs/deliberations/FOUNDER-RULING-2026-08-23-infinite-goal-chase.md` on #87.

**Exact change.** The Gate writes evidence confidence, consequence class, exposure ceiling and the forecast into its
signed record instead of dropping them, signs all of them, and refuses at commit a v2 record stripped back to v1.
Reproduce with `git diff b2f101a9 -- policy/consequence_gate.py` on the port branch.

- **Who had authority:** the founder authorized this *kind* of change. An agent chose these exact bytes on 2026-12-15.
  The rulings are older than the SR-001 Gate the change was applied to. `AMENDMENT-003`, which the record cites, was
  written by an agent and cannot authorize anything.
- **Meaning preserved:** yes. No decision became easier to pass; one refusal was added.
- **Conflict with later instructions:** none in substance. Draft #182 changes the same file differently and waits for the
  same signature. The two must be combined, and only the combined bytes signed, or the second signature undoes the first.
- **Proportionate:** the integrity check rejects these bytes until they are signed, and a running body withholds external
  action. That is correct: an unsigned change to the Gate should not be able to act on the world.

## What the founder does

For records 1 to 3 and 4a, a reply is enough to correct the record ("ratified", or what is wrong). They need no
signature on the integration line, because its baseline already holds those bytes. For 4b the founder signs:

```
python -m greg founder keygen --key ~/.greg-founder.pem
python -m governance.integrity enroll --key ~/.greg-founder.pem --label alfonso
python -m governance.integrity authorize --artifact policy/consequence_gate.py \
  --sha256 f735b8e68909d76734f37924509dd08057458172bc0d557be816357b105dccbd \
  --key ~/.greg-founder.pem --reason "<your reason>"
```

and personally commits `founder-keys.json` and `authorizations.json`. Enrollment is trust on first
use, so the first commit must be the founder's own. No agent may do either step. Settle the order with #182 first.

## Protection gap found while comparing

`policy/engine.py`, `policy/disclosure.py`, `greg/authority.py` and `greg/containment.py` decide who may act and are
**not** in the protected list. An agent can change them with no founder signature. Adding them is an amendment, so it is
recommended here and not done.
