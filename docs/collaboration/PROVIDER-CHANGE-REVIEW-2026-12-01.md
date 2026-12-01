# Provider change review — 2026-12-01

Window: 2026-11-24 17:24 UTC through 2026-12-01 17:24 UTC. Only material changes are recorded. Provider documentation establishes provider claims, not verified UNIIMENTE behavior.

## Decision

**NEEDS_FOUNDER_DECISION.** Add this evidence packet and its machine-readable deliberation to draft PR #105; leave `docs/RECURSIVE_COLLABORATION_PROTOCOL.md` unchanged. Existing section 7 already requires exact provider contracts, append-only corrections, leased provider state, canonical identities and receipts, receipt-gated recovery, independent evaluation, bounded credentials/data scope, complete cost, and one canonical runtime. No provider model, platform, account setting, credential, route, authority, billing state, or production behavior is adopted.

## Default-branch exposure

| Repository | Inspected default head | Direct exposure |
|---|---:|---|
| `dababiyoda/uniimente-kernel` | `d64a6c931bb05aba4e3454847b665e73384bbdfa` | Local/loopback model route. No Claude Sonnet 4.5 runtime, Anthropic analytics client, OpenAI Organization Usage API, or Kimi provider route found. |
| `dababiyoda/DALEOBANKS` | `667439f49442bd898d3655666a389f53114f1412` | Local by default; optional OpenAI `gpt-4o-mini` Chat Completions and `text-embedding-3-small`. No affected model or usage-reporting endpoint found. |
| `dababiyoda/WealthMachineIntelligence` | `ec82b8027d987c865dc123215afb53d20916908f` | No direct OpenAI, Anthropic, or Kimi runtime route found. |
| `dababiyoda/PumpStation` | `db6758dfa8621a4f6fb0504c20343e60db5336c1` | No direct OpenAI, Anthropic, or Kimi runtime route found. |

Exact default-branch searches returned no `claude-sonnet-4-5`, `claude-sonnet-4-5-20250929`, Anthropic Enterprise Analytics endpoint, Organization Usage API, Moonshot endpoint, or Kimi runtime. Kimi and Claude collaboration records are provenance, not provider API routes. Repository inspection cannot establish non-repository account or operator use.

## Material changes and bounded response

### Claude Sonnet 4.5 retirement — effective 2026-11-30

Anthropic retired `claude-sonnet-4-5-20250929` on Anthropic-operated platforms on November 30, 2026 and recommends `claude-sonnet-5-5`. The retired model remains available as a deprecated model on Amazon Bedrock, so model availability is now platform-specific rather than a single provider-wide fact. Official source: https://platform.claude.com/docs/en/about-claude/model-deprecations

- **Canonical authority / one source of truth:** a provider replacement or Bedrock continuation is not authorized by the retirement. Canonical task, actor, grant, evidence, receipt, cursor, and decision state stay in UNIIMENTE.
- **Provider contract:** bind exact model ID, serving platform, account/region, API version, tool schemas, thinking/replay behavior, token accounting, rate tier, and deprecation status. The same model name on Anthropic and Bedrock is not one interchangeable contract.
- **Replay / retry / idempotency:** replacing Sonnet 4.5 with Sonnet 5.5 or moving platforms is a semantic migration, not a retry. Reuse the canonical work identity while recording a new subordinate attempt; do not replay effectful work until prior receipts prove it is safe.
- **Evaluator independence:** the replacement cannot approve its own parity. Use frozen fixtures, deterministic contract checks, and an evaluator outside the candidate route.
- **Credentials / residency:** Anthropic and Bedrock have different credentials, regions, retention, logging, procurement, and data-processing contracts. Retirement does not authorize credential creation, platform switching, or a residency claim.
- **Cost:** re-baseline input/output, cache, thinking, tools, retries, platform markup, observability, and migration labor. Published unit price alone is not total cost.
- **No duplicate runtime:** temporary coexistence may be a bounded shadow comparison only. It may not create a second scheduler, memory, authority, receipt, evaluation, or retry plane.
- **Next step:** no repository migration because no matching identifier or Anthropic adapter exists. An authorized owner should inventory non-repository use; if found, freeze fixtures, compare Sonnet 5.5 and any approved platform route, define rollback, and obtain founder approval before a canary.

### Anthropic Enterprise Analytics count corrections — effective 2026-11-24

Anthropic made corrections to Enterprise Analytics. Project-chat activity began counting more messages, conversations, users, and projects, including messages after a chat moves into a Cowork cloud session. Related web-search and connector fixes apply to data from November 17 and November 19 respectively, so previously pulled counts for those dates can change. Official source: https://platform.claude.com/docs/en/release-notes/overview

- **Canonical authority / one source of truth:** provider analytics are mutable observations, not canonical task or contribution truth. Revised counts cannot retroactively grant authority, prove completion, or overwrite raw UNIIMENTE events.
- **Provider contract:** bind endpoint, metric definition, time zone, query window, extraction time, API/beta version, dimensions, pagination, and correction notice. Preserve both original and corrected pulls.
- **Replay / retry / idempotency:** re-pulling a corrected window is reconciliation, not a new agent action. Key imports by endpoint/window/dimension/extraction version and append a correction linked to the superseded observation; never double-count it as fresh activity.
- **Evaluator independence:** the same provider metric cannot be the sole evaluator of provider or agent quality. Reconcile against canonical events and independently defined success measures.
- **Credentials / residency:** analytics access can reveal user, connector, project, and activity metadata. No scope, account, or data was accessed; any use needs least privilege, classification, retention, and residency review.
- **Cost:** no public unit-price change was announced, but re-extraction, reconciliation, storage, and false decisions from stale counts have operational cost.
- **No duplicate runtime:** analytics ingestion may inform observability only. It may not become a second work ledger, scheduler, attribution system, or authority plane.
- **Next step:** no repository action beyond evidence. If an authorized external consumer exists, identify affected pulls from November 17 onward, append corrections, re-run downstream decisions, and kill automated promotion or reward logic that cannot trace metric versions.

### Material provider incidents — 2026-11-24 through 2026-12-01

OpenAI reported: conversation errors across ChatGPT, ChatGPT Work, and Codex Cloud on November 25; failures in Codex GitHub automated reviews and merge operations from November 25 into November 26 during an upstream GitHub disruption; Work/Codex conversation load or resume errors on November 30; and errors or incomplete results in the API usage dashboard and Organization Usage API for date ranges including December 1. The usage-reporting incident was resolved on December 1, but OpenAI continued verifying affected organizations' usage data. Anthropic reported elevated Haiku 5.5 errors overlapping the start of this review window and elevated errors across multiple Claude models on November 25; Fable 5.2 also had a brief claude.ai degradation on November 27. Moonshot/Kimi reported no incident in the window. Official sources: https://status.openai.com/history, https://status.openai.com/incidents/01M898HVZGXFV2XC4775CG9GF8, https://status.openai.com/incidents/01M89RGC3STKK2MT53TXHFMY4H, https://status.openai.com/incidents/01M8PEZ6ST0071XMVZ4067FTR0, https://status.openai.com/incidents/01M8R1HB3Z8JBC95KCZCD4DBJA, https://status.claude.com/history, and https://status.moonshot.cn/

- **Canonical authority / one source of truth:** a provider status page, recovered conversation, review result, merge response, or usage report is evidence, not proof that an individual attempt, review, merge, or charge was absent, completed, or canonical.
- **Provider contract:** preserve incident ID, affected component, observed interval, request or operation identity, repository/PR/commit where applicable, provider diagnostics, and the canonical attempt/receipt. Upstream GitHub failure does not collapse Codex and GitHub into one failure domain.
- **Replay / retry / idempotency:** loading/resume failures and errors after dispatch are ambiguous completion. Reconcile canonical commits, PR state, review comments, merge state, external effects, receipts, and the original idempotency identity before retry. A recovered service permits a canary, not blind resubmission.
- **Evaluator independence:** a missing automated review is not approval; a provider recovery notice is not a health proof for the exact route. Require an independent current-state read and normal review gates.
- **Credentials / residency:** incidents authorize no new credential, provider, region, session export, or data route. Recovery must use pre-approved routes and existing least-privilege boundaries.
- **Cost:** usage reports for December 1 may be incomplete or erroneous. Preserve raw usage and estimates, delay final cost decisions until reconciliation, and record corrections as append-only adjustments rather than overwriting history.
- **No duplicate runtime:** do not create a second review bot, merge controller, conversation store, usage ledger, retry scheduler, or failover runtime in response to an outage.
- **Next step:** no runtime change. Before relying on affected December 1 cost data, reconcile later provider reports against canonical attempts and invoices when separately authorized. For Codex/GitHub operations, re-read PR head, comments, checks, and merge state before repeating a review or mutation; never auto-merge from a recovery signal.

## Alternatives, five-role review, dissent, and exactly two strengthening passes

Baseline: local-first default routes; one optional legacy OpenAI surface; no Anthropic/Kimi runtime; and provider-neutral controls in draft section 7.

Alternatives considered: (1) brief only and no repository change; (2) add two dated evidence files; (3) add vendor-specific protocol clauses; (4) migrate to Sonnet 5.5 or a Bedrock continuation; (5) make provider analytics, status, reviews, conversation state, or cost reports canonical. The strongest competing architecture centralizes collaboration and accounting in provider services; it is rejected because it duplicates canonical authority, evidence, cost, retry, evaluation, and scheduling planes.

Five roles were recorded separately in the machine-readable deliberation: Founder-Intent Steward, Systems Architect, Adversarial Reviewer, Operator and Maintainer, and Evidence and Welfare Guardian.

**Pass 1:** evidence-only recording preserves the platform-specific retirement, retroactive metric corrections, ambiguous collaboration operations, and incomplete cost reporting without adopting any provider capability. Disadvantages: recurring review debt; negative direct exposure; no account or invoice verification; mutable provider pages; and unknown non-repository use. Response: add two unique files only; pin dates, URLs, exact repository heads, and current PR head; require authorized inventory before implementation.

**Pass 2:** attack the strengthened design for bureaucracy, one-model self-review, stale status evidence, hidden external use, overwritten analytics, false merge/review recovery, and provider state becoming de facto authority. Strengthening: keep draft status; change no protocol or runtime; require append-only corrections, exact platform/model/metric/operation binding, current-state reads before mutation, independent evaluation, complete cost reconciliation, rollback, and kill on duplicate authority or runtime.

**Dissent:** the Adversarial Reviewer prefers brief-only reporting because direct exposure is negative and section 7 already covers every invariant. That dissent controls scope. A retirement effective inside the window, retroactively mutable activity counts, and incidents affecting collaboration and cost evidence justify two dated evidence files only—no protocol amendment, adapter, fixture, provider call, account or invoice access, model migration, or activation.

## Verification, migration, rollback, and kill criteria

- **Verification:** official provider sources; exact searches on the four listed default heads; all 49 open `main`-target PR file sets inspected for overlap; deliberation schema validation; Canonical CI on the resulting draft head. No live provider call, account, key, invoice, contract, deployment, analytics export, or data-control setting was accessed.
- **Migration:** none. Future work must inventory authorized external use; pin provider/model/platform/API/metric/region/tool/replay/cost contracts; map operations and retries to canonical attempts and receipts; preserve original and corrected observations; pass deterministic retirement, duplicate, delayed, missing, resume, review, merge, and cost-reconciliation fixtures; perform independent evaluation and complete cost/data review; then obtain founder approval for a bounded canary.
- **Rollback:** leave PR #105 unmerged or revert only the 2026-12-01 evidence commits while preserving historical evidence and dissent.
- **Kill:** any default-branch write or merge; account, credential, production, routing, model, platform, billing, analytics, or authority change; a replacement treated as replay-equivalent; a corrected metric overwriting history; a missing review treated as approval; a recovery signal treated as proof of completion; a retry without receipt/current-state reconciliation; provider analytics, sessions, reviews, merge state, usage reports, cost corrections, evaluators, or status treated as canonical; a second scheduler/runtime; missing independent evaluation; missing total-cost reconciliation; or an immaterial recurring repository update.
