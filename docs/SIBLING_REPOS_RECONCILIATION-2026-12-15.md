# Sibling repositories: what is actually there (2026-12-15)

`FOUNDER-RULING-2026-08-23` asked that RailScout, PumpStation, RESEARCH-IN and
build-your-own-x be inspected as part of continuing from repository truth. The
August session did not do it. This is that inspection, read from the clones on
branch `claude/uniimente-infinite-goal-chase-rjxvzo`, with code run where code
exists. Executable evidence outranks the names.

## Summary

| Repo | Commits | Code | Tests | What it is today |
|---|---|---|---|---|
| RAILSCOUT | 2 | none | none | An agent-entry contract and a README. The research-refinery *code* lives in kernel PRs #72/#76/#77, unmerged. |
| PumpStation | 4 | 125 lines (Express server, one HTML page) | none (`"No tests yet"`) | A wallet-connect prototype. **Has a replay vulnerability** — below. |
| RESEARCH-IN | 16 | Turborepo scaffold: Next.js example page, 16-line Rust service, small TS utils, one SQL migration | 2 Rust tests, **pass** | A scaffold. The "ingest" service ingests nothing. |
| build-your-own-x | 179 | none (curated link list) | n/a | The upstream tutorial index, re-scoped by its AGENTS.md as a mechanism atlas. |

None of the four is a running organ. Each carries an AGENTS.md that correctly
subordinates it to the kernel's authority and carries the founder rule
*preserve the effect, do not literalize the metaphor*. That rule is the right
lens for this table: a repository named for a capability is not the capability.

## PumpStation — security finding (not fixed here)

`server/index.js`, `POST /api/connect-wallet`:

```js
const CONNECT_MESSAGE = 'Connect PumpStation';
const recovered = ethers.verifyMessage(CONNECT_MESSAGE, signature);
```

The signed message is a **constant**: no nonce, no domain, no issued-at, no
expiry. A signature anyone has observed once — in a log, a proxy, a browser
extension — authenticates as that address forever. Worse, the handler then
does `else if (email && !user.email) { user.email = email; }`, so a replayed
signature can attach an attacker-chosen email to an existing account that has
none: account binding through replay. This is the same defect class as the
kernel's replay protection that did not survive restart (fixed 2026-08-23).

Also: `cors()` with no origin list (any website may call it);
`express.static('../client')` resolved against the working directory rather
than `__dirname`; `npm start` and `npm run dev` invoke `next`, which is not a
dependency of this Express app, so both fail; no tests.

**Why not fixed in this pass.** The correct fix changes the user-facing sign-in
flow on both client and server, and the mature mechanism for it is EIP-4361
(Sign-In with Ethereum: server-issued single-use nonce, domain binding,
issued-at and expiry, consumed on verify). PumpStation's own AGENTS.md says to
prefer mature mechanisms and to justify each against simpler ones; choosing the
authentication standard for a product is a decision for its owner, not a build
step in a coverage sweep. **The service is not deployed from this repository,
so the exposure today is zero; it becomes real the moment it is.**

## RESEARCH-IN — what runs

`services/ingest`: `cargo test` → 2 passed. The handler accepts any URL
beginning with the string `"http"` (so `"httpgarbage"` is accepted) and returns
`"ingested"` without fetching or storing anything. It is a correct stub and an
incorrect capability; nothing should cite it as ingestion.

`apps/web` is the stock Next.js example; `packages/utils/orcid.ts` and
`priority.ts` are small helpers with no tests; `packages/db/migrations/
001_initial_schema.sql` defines a schema nothing writes to.

## RailScout

Two commits: AGENTS.md, CLAUDE.md, README. The intent — a research, evidence
and cognitive-refinery organ that finds real mechanisms before UNIIMENTE
invents any — is preserved there and in kernel PRs #72/#76/#77. The founder
ruling's instruction stands: "RailScout's research-refinery intent stays
preserved and subsequently built, not silently replaced."

## What this changes in the goal chase

Nothing becomes closed. Three things become precise:

1. **The organism has three organs with running code** (kernel, DALEOBANKS,
   WealthMachineIntelligence). The other four repositories are intent and
   scaffolding. A plan that counts them as organs is counting names.
2. **The attach-a-reasoning-organ item** (recompute §4 item 5) cannot be served
   by RESEARCH-IN or RailScout as they stand; WMI remains the only candidate,
   and it remains blocked on the CI-coupling decision recorded 2026-08-24.
3. **PumpStation's replay defect** is the first security finding in a sibling
   repository, and is raised for the founder with the mechanism named.
