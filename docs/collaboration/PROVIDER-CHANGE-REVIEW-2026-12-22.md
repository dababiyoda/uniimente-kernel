# Provider change review — 2026-12-22

Window: 2026-12-15 17:49 UTC through 2026-12-22 17:49 UTC. Only material changes are recorded. Provider documentation establishes provider claims, not verified UNIIMENTE behavior.

## Decision

**NEEDS_FOUNDER_DECISION.** Add this evidence packet and its machine-readable deliberation to draft PR #105; leave `docs/RECURSIVE_COLLABORATION_PROTOCOL.md` unchanged. Existing section 7 already governs exact model/tool contracts, leased sessions and provider runtimes, canonical identities and receipts, receipt-gated recovery, independent evaluation, bounded credentials/data scope, complete cost, and one canonical runtime. No model, live session, plugin, webhook, Terraform resource, Kimi CLI, provider route, credential, account, billing state, authority, or production behavior is adopted.

## Default-branch exposure

| Repository | Inspected default head | Direct exposure |
|---|---:|---|
| `dababiyoda/uniimente-kernel` | `d64a6c931bb05aba4e3454847b665e73384bbdfa` | Local/loopback model route. No Claude 5.6, GPT-Live 1.2, organization webhook, Anthropic Terraform/Managed Agents, Kimi CLI, or reviewed provider runtime found. |
| `dababiyoda/DALEOBANKS` | `c706091dbdfe262581a98cacc02eda83d2e91345` | Local-first. The explicit OpenAI chat route and hosted embeddings now refuse billed transport and fall back locally/templates even when configured with a key. No reviewed model, live/video, webhook, Anthropic, or Kimi surface is used. |
| `dababiyoda/WealthMachineIntelligence` | `ec82b8027d987c865dc123215afb53d20916908f` | No direct OpenAI, Anthropic, or Kimi runtime route found. |
| `dababiyoda/PumpStation` | `db6758dfa8621a4f6fb0504c20343e60db5336c1` | No direct OpenAI, Anthropic, or Kimi runtime route found. |

Exact default-branch searches returned no `claude-opus-5-6`, `claude-sonnet-5-6`, `gpt-live-1.2`, OpenAI organization webhook endpoint, Anthropic provider runtime, or Kimi CLI integration. Historical Claude/Kimi collaboration records and contributor provenance are not provider API/runtime exposure. Repository inspection cannot establish non-repository account or operator use.

## Material changes and bounded response

### Claude Opus 5.6 and Sonnet 5.6 — 2026-12-21

Anthropic released `claude-opus-5-6` and `claude-sonnet-5-6` for long-running agentic coding and knowledge work. Both expose a 1M-token context, 128K maximum output and adaptive thinking that is always on with default `medium` effort. Opus costs $4/M input and $20/M output and requires 30-day data retention unless the organization is eligible for ZDR; Sonnet costs $2/M input and $10/M output. The migration contracts include rejected thinking budgets/disabled thinking, rejected forced tool use and sampling/prefill settings, account/model-bound thinking blocks, limited cross-model reasoning carryover, no warning before context editing clears old tool results, model-specific advisor/fallback compatibility, new streaming/output requirements, and possible silent retention of removed tools unless a `tool_removal` block is used. Anthropic also states that some high-risk requests may be redirected to an earlier model and announced an updated Claude constitution. Official sources: https://platform.claude.com/docs/en/release-notes/overview, https://platform.claude.com/docs/en/models/opus-5-6/overview, https://platform.claude.com/docs/en/models/opus-5-6/migration-guide, https://platform.claude.com/docs/en/models/sonnet-5-6/overview, https://platform.claude.com/docs/en/models/sonnet-5-6/migration-guide, and https://www.anthropic.com/claude-opus-5-6-and-sonnet-5-6

- **Canonical authority / one source of truth:** model reasoning, compaction, context edits, safety routing, advisor calls and long-running agent state remain provider artifacts. They cannot close canonical work, authorize actions, replace raw history or become the task/evidence ledger.
- **Provider contracts:** bind requested and serving model/platform/region, effort, headers, tool manifest and removals, thinking-block account/model binding, compaction limits, context-edit operations, advisor/fallback pair, retention eligibility, safety redirect/refusal state and canonical cursor. HTTP success after dropped thinking or a routed model is a semantic migration, not equivalent replay.
- **Replay / retry / idempotency:** replay through the originating or linked account. Preserve full history and raw thinking/compaction artifacts; do not infer absence after context editing clears a result. A fallback/redirect, advisor subcall, resumed turn or refetch of cleared tool data is a distinct subordinate attempt under the original canonical identity and receipt gate.
- **Evaluator independence:** the same model's self-check, safety system, advisor or redirected earlier model is not independent promotion evidence. Use deterministic fixtures and an evaluator outside the candidate/fallback route.
- **Credentials / residency:** Opus's 30-day-retention requirement, linked-account replay, cloud-platform/region differences and long-lived histories require explicit ZDR eligibility, residency, retention, deletion, consent and least-privilege review before use.
- **Cost:** include model tokens, always-on thinking, potentially larger token counts/output ceilings, compaction, advisor/fallback calls, tool refetches, cache, cloud platform, retries and independent evaluation. Safety redirects and advisor failures must not disappear from cost lineage.
- **No duplicate runtime:** long-running Claude agents, compaction, advisor and fallback loops may only be leased workers under canonical tasks; they may not become a second scheduler, memory, evaluator or recovery plane.
- **Next step:** no migration. If authorized, build provider-neutral fixtures for rejected request settings, thinking replay/account moves, model/fallback switches, context clearing/tool removal, parallel tools, compaction limits, retention/region and complete cost; then run a founder-approved consequence-inert canary with independent evaluation and rollback.

### Anthropic control-plane and tracing changes — 2026-12-15/16, first observed this cycle

Claude Managed Agents cloud sandboxes with `limited` network access now reject more cross-organization API keys/tokens. Anthropic's Terraform provider introduced breaking string-to-object field changes: setting old string values stops `terraform plan`, while comparing an object to a string can fail silently and cause Terraform to change, destroy or create resources. API tracing now represents advisor model calls separately and moves compaction model/token usage from compaction spans to the compaction model-request spans. Official source: https://platform.claude.com/docs/en/release-notes/overview

- **Canonical authority / one source of truth:** network denials, plans, state and traces are telemetry/projections, not authority or complete execution truth.
- **Provider contracts:** pin provider/schema version; bind object shapes, plan/state digests, organization identity, sandbox network policy and tracing query/schema version.
- **Replay / retry / idempotency:** a rejected credential call or interrupted apply is ambiguous only after dispatch; refresh current resources, reconcile receipts and re-plan under the same change identity. Do not retry by weakening network policy or converting objects back to strings.
- **Evaluator independence:** a clean plan, successful trace query or provider denial cannot solely certify least privilege, no destruction, complete cost or absence of execution.
- **Credentials / residency:** cross-organization tokens must fail closed; state/traces can expose identifiers, prompts, tools, token usage and resource topology. No account, key, state or trace was accessed.
- **Cost:** tracing queries must move with the schema or compaction/advisor usage will be undercounted. Include IaC drift, apply/recovery and agent/advisor/compaction costs.
- **No duplicate runtime:** Terraform resources, Managed Agents and trace backends remain subordinate configuration/execution evidence, never a second authority or scheduler.
- **Next step:** no install/plan/apply. Any proposal needs a pinned provider upgrade, saved-plan diff, object-shape fixtures, destroy-denial policy, limited-network negative tests, tracing-query parity and founder-approved rollback.

### OpenAI GPT-Live 1.2 — 2026-12-18

OpenAI released `gpt-live-1.2` with microphone plus live camera input in a WebRTC voice session, new voices, speech-eagerness controls and optional delegation to a Responses backend. Delegation can include the caller's latest audio and up to eight sampled camera frames, use tools and parallel tool calls, and change backend model/instructions/tools during a running session. Live pricing is $0.05/minute for active audio, $0.07/minute with video and $0.02/minute on standby; delegated model and tool usage is additional. Official sources: https://developers.openai.com/api/docs/changelog, https://developers.openai.com/api/docs/models/gpt-live-1.2, https://developers.openai.com/api/docs/guides/live-delegation, and https://developers.openai.com/api/docs/pricing

- **Canonical authority / one source of truth:** the live session, sampled frames, speech timing and delegated backend are one leased interaction surface. Camera events or a delegated model may propose work but cannot authorize tools or become canonical history.
- **Provider contracts:** bind session ID/model, WebRTC offer, audio/video consent and on/off intervals, voice/eagerness, delegation type/backend model, frame/audio inclusion, exact tools/approvals, configuration updates, region/tier and canonical task/attempt.
- **Replay / retry / idempotency:** a reconnect, delegated continuation, sampled frame or pending tool result can be ambiguous. Reconcile the existing session, canonical receipts, caller confirmation and pending approvals before replay; never duplicate a physical/device action because the voice session disconnected.
- **Evaluator independence:** conversational confidence, vision recognition and backend result do not independently verify identity, consent, scene interpretation or action success.
- **Credentials / residency:** microphone, camera, biometric/ambient content, sampled frames and backend tools materially widen data scope. Require clear consent indicators, data minimization, retention/residency/deletion mapping and least-privilege tool credentials.
- **Cost:** meter active audio/video and standby per second plus backend model, frame tokens, tools, network, reconnects, retries and evaluator calls.
- **No duplicate runtime:** the live frontend and delegated Responses backend must map to one canonical task/lease; they cannot create separate schedulers, memories, permission systems or recovery loops.
- **Next step:** no adoption. A future inert canary needs explicit camera/mic consent, frame/audio receipts, session/delegation identity mapping, disconnect/reconnect and duplicate-tool fixtures, cost ceilings, independent confirmation and kill on unconsented capture or unreceipted action.

### OpenAI organization webhooks — dated 2026-12-15, first observed this cycle

OpenAI added Admin API endpoints to enumerate organization webhook event types, create endpoints and send test events. A test result can return `success: true` even when the receiver returned HTTP 500; consumers must inspect `status_code`. Normal webhook delivery can retry for up to 72 hours, can be duplicated and should be deduplicated with `webhook-id`. Official sources: https://developers.openai.com/api/docs/changelog, https://developers.openai.com/api/reference/resources/admin/subresources/organization/subresources/webhooks/methods/test/, and https://developers.openai.com/api/docs/guides/webhooks

- **Canonical authority / one source of truth:** webhook/test state is notification telemetry, never canonical resource/effect state or permission to recover automatically.
- **Provider contracts:** bind endpoint/event type, organization/project, signature/version, `webhook-id`, test `status_code`, observed time, retries and canonical incident/effect identity.
- **Replay / retry / idempotency:** deduplicate by provider delivery identity and canonical effect key; do not acknowledge before durable receipt. `success: true` does not prove receiver success, and a delayed/duplicate delivery cannot create a duplicate effect.
- **Evaluator independence:** provider delivery status cannot solely certify processing, current resource state or successful action; re-read the canonical/provider resource separately.
- **Credentials / residency:** endpoint administration requires an Admin API key and exposes callback/signature metadata. No endpoint, event catalog, key or account was accessed.
- **Cost:** include public receiver, queue, signature verification, 72-hour retries, dead-letter reconciliation and authorized downstream processing.
- **No duplicate runtime:** the webhook receiver may enqueue canonical evidence but cannot become an autonomous recovery, routing or scheduling plane.
- **Next step:** no endpoint creation. Any future integration needs signed duplicate/out-of-order/delay fixtures, durable-ack semantics, `status_code` assertions, current-state reconciliation and founder-approved action mappings.

### Kimi Code CLI 2.10.1 and 2.10.2 — 2026-12-15 and 2026-12-21

Kimi now hot-applies new or changed MCP server configuration, allows individual skills to be disabled, preserves the full first user message through compaction and original image resolution, and changes `/compact` during a reply to compact after the turn. Fixes address repeated/unexpected compaction, background-command crashes, persistent session failures caused by MCP tools, truncated replies and repeated empty-response retries near the context-window limit. Official source: https://www.kimi.com/code/docs/en/kimi-code-cli/changelog.html

- **Canonical authority / one source of truth:** hot-reloaded MCP/tool/skill configuration and provider compaction are mutable runtime projections, not canonical capability grants or history.
- **Provider contracts:** bind CLI version, effective MCP and skill manifest hash per attempt, config reload event, compaction source range/cursor, image digest/resolution, context-window/finish state and canonical session identity.
- **Replay / retry / idempotency:** an empty or truncated response near the limit must not trigger unbounded retries. Preserve the raw finish state, compact once under the original identity, reconcile tool/effect receipts and stop on repeated no-progress. A hot config change makes subsequent replay a new contract.
- **Evaluator independence:** Kimi session recovery, compaction success or non-empty output cannot certify semantic completeness or absence of prior execution.
- **Credentials / residency:** newly hot-applied MCP servers can expose credentials/data without restart. Require allowlisted manifests, credential isolation, data classification and explicit reauthorization on material config change.
- **Cost:** count failed/empty retries, compaction, restored image tokens, MCP calls, background commands and operator recovery; hot reload may add billable tools during a session.
- **No duplicate runtime:** Kimi sessions/MCP processes remain leased workers and cannot become a second task store, scheduler, memory or retry controller.
- **Next step:** no Kimi dependency exists on the inspected defaults. Any proposal needs frozen-config/hot-reload tests, skill-disable and compaction lineage, context-limit no-progress kill criteria, MCP credential isolation, exact child/process accounting, cost ceilings and rollback to a pinned version.

### Material provider incidents — 2026-12-15 through 2026-12-19

OpenAI reported private plugin skills failing to load despite appearing installed, ChatGPT Work errors/timeouts, delayed Codex GitHub reviews and event-triggered Automations, delayed API webhooks for Responses/Batch/agent sessions, and a partial API outage affecting Live/Realtime creation plus latency for some Chat Completions and Embeddings requests. Anthropic reported elevated errors for Fable 5.2 and Mythos 5.2 on December 18. Kimi reported no incident. Official sources: https://status.openai.com/history, https://status.openai.com/incidents/01MA5BNV2RZZF6BR4WXDGV5ECD, https://status.openai.com/incidents/01MA8FJX2WRMQ34T4AB3ATABZZ, https://status.claude.com/history, and https://status.moonshot.cn/history

- **Canonical authority / one source of truth:** an installed-looking skill, provider recovery, delivered webhook or completed review is not proof that instructions loaded, an event was processed, a PR state is current or an individual attempt/effect was absent.
- **Provider contracts / replay / idempotency:** delayed reviews, automations and webhooks plus API errors after dispatch are ambiguous. Re-read current PR/session/resource/effect state, preserve the original identity and reconcile receipts/cost before retry or failover.
- **Evaluator independence:** provider recovery permits a bounded canary, not automatic promotion. Confirm the exact route and result independently.
- **Credentials / residency:** incidents authorize no new key, account, region, provider, plugin or data route. Use only pre-approved fallbacks.
- **Cost:** delayed/duplicate webhooks, reviews, live sessions and API retries can duplicate model/tool/operator cost. Preserve original usage and append reconciliation.
- **No duplicate runtime:** do not add a second automation, review, webhook, retry or failover plane in response to provider incidents.
- **Next step:** no production change. Before repeating affected work, re-read authoritative task/PR/effect state and run a consequence-inert canary after recovery.

## Alternatives, five-role review, dissent, and exactly two strengthening passes

Baseline: all inspected defaults are local-first or provider-free; DALEOBANKS now explicitly refuses billed hosted model transports; provider-neutral controls remain in draft section 7.

Alternatives considered: (1) brief only and no repository change; (2) add two dated evidence files; (3) add vendor-specific protocol clauses; (4) immediately migrate to Claude 5.6, GPT-Live, webhooks or Kimi CLI; (5) let provider agents, live sessions, webhooks or hot-reloaded MCP own scheduling, history and recovery. The strongest competing design centralizes collaboration in provider runtimes; it is rejected because it duplicates canonical authority, task, evidence, retry, evaluation and cost systems.

Five distinct review roles are recorded in the paired deliberation: Founder-Intent Steward, Systems Architect, Adversarial Reviewer, Operator and Maintainer, and Evidence and Welfare Guardian. One automated reviewer performed the perspectives; this is structured self-review, not independent human approval.

**Strengthening pass 1 — structural inversion:** retain the durable value of exact model/replay/retention, live-media/delegation, webhook, Terraform/tracing and Kimi compaction contracts while bounding the response to two evidence files. Convert runtime and cost risks into exact contract, receipt, context-edit, tool-removal, live-session, media-consent, webhook-idempotency, manifest and no-progress fixtures. Leave provider-neutral law unchanged.

**Strengthening pass 2 — adversarial compounding:** re-attack the evidence-only design for review debt, mutable product docs, negative direct exposure, hidden external use, provider safety redirects, model self-evaluation, unconsented media, destructive IaC drift, hot-reloaded credentials and delayed/duplicate notifications. Preserve dissent; require authorized external inventory; pin dated sources and branch SHAs; prohibit account/runtime action; kill future adoption on missing receipts, unbounded cost/data, duplicate runtime, destructive plan, unconsented capture, silent model/tool change or same-provider sole evaluation.

Unresolved dissent: the Adversarial Reviewer recommends brief-only reporting because direct exposure is negative, DALEOBANKS has become more inert, existing section 7 covers the invariants and PR #105 is large. New flagship-model replay/retention contracts, live camera/delegation, destructive IaC migration risk, mutable MCP/compaction behavior and webhook/review incidents justify durable evidence, but the objection controls scope: no protocol amendment, adapter, fixture, provider call, account inventory, model migration, endpoint creation, Terraform action, CLI install or activation.

## Verification, migration, rollback, and kill criteria

- **Verification performed:** official-source review; current default-head inspection and exact token searches; DALEOBANKS prior-head comparison and provider-path inspection; draft PR #105 state/head inspection; JSON syntax and bundled five-role/two-pass validator. No provider account or runtime call was made.
- **Migration:** none. Any future proposal starts with authorized external-use inventory, pinned contracts, deterministic fixtures, independent evaluation, complete data/residency/cost review, and a founder-approved consequence-inert canary.
- **Rollback:** leave draft PR #105 unmerged or revert only the two 2026-12-22 evidence files/commits while preserving dissent and source lineage.
- **Kill criteria:** any default-branch write or unapproved merge; provider/account/credential/billing/production/model/route change; destructive Terraform plan/apply; unconsented audio/video capture; provider state, thinking, compaction, webhook or MCP manifest treated as canonical; retry without current-state/receipt/idempotency reconciliation; provider self-evaluation as sole approval; silent model/tool/account/region substitution; duplicate effect; missing lineage; ineligible retention/residency; unbounded cost; or creation of a second scheduler, memory, evidence, retry or authority plane.

Founder decision remains required to retain/merge this evidence lineage, authorize any external inventory or migration, or adopt any provider feature. This packet grants none of those actions.
