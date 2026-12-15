# Provider change review — 2026-12-08

Window: 2026-12-01 17:52 UTC through 2026-12-08 17:52 UTC. Only material changes are recorded. Provider documentation establishes provider claims, not verified UNIIMENTE behavior.

## Decision

**NEEDS_FOUNDER_DECISION.** Add this evidence packet and its machine-readable deliberation to draft PR #105; leave `docs/RECURSIVE_COLLABORATION_PROTOCOL.md` unchanged. Existing section 7 already governs provider administration, leased agents and memory, permission telemetry, exact contracts, canonical identities and receipts, receipt-gated recovery, independent evaluation, bounded credentials/data scope, complete cost, and one canonical runtime. No provider setting, model, infrastructure resource, alert, watermark, security hook, credential, route, authority, billing state, or production behavior is adopted.

## Default-branch exposure

| Repository | Inspected default head | Direct exposure |
|---|---:|---|
| `dababiyoda/uniimente-kernel` | `d64a6c931bb05aba4e3454847b665e73384bbdfa` | Local/loopback model route. No reviewed provider infrastructure, admin, alert, watermark, file-check, Bedrock Managed Agents, or Kimi runtime found. |
| `dababiyoda/DALEOBANKS` | `667439f49442bd898d3655666a389f53114f1412` | Local by default; optional OpenAI `gpt-4o-mini` Chat Completions and `text-embedding-3-small`. No reviewed new control plane or agent surface is used. |
| `dababiyoda/WealthMachineIntelligence` | `ec82b8027d987c865dc123215afb53d20916908f` | No direct OpenAI, Anthropic, or Kimi runtime route found. |
| `dababiyoda/PumpStation` | `db6758dfa8621a4f6fb0504c20343e60db5336c1` | No direct OpenAI, Anthropic, or Kimi runtime route found. |

Exact default-branch searches returned no OpenAI organization settings endpoints or Terraform provider, `anthropics/anthropic`, Claude Managed Agents on Bedrock, Inference hooks file checks, provider health-alert integration, text-watermark dependency, or Kimi runtime. Historical Kimi/Claude collaboration records and local routes are provenance, not provider control planes. Repository inspection cannot establish non-repository account or operator use.

## Material changes and bounded response

### Provider infrastructure-as-code control planes — Anthropic 2026-12-03; OpenAI 2026-12-04

Anthropic launched a beta Terraform provider (`anthropics/anthropic`) for organization resources and Managed Agents resources, including agents, environments, vaults, skills, memory stores, and memories. Its state can contain organization/member metadata, agent prompts, tool schemas, memory content, and skill content; some destroy operations permanently archive or delete resources. OpenAI released organization profile, service-tier, and API-key-creation settings through the Admin API and its official Terraform provider. The OpenAI provider can also manage projects, access, service accounts, certificates, limits, spend alerts, model/tool controls, and data controls. Official sources: https://platform.claude.com/docs/en/release-notes/overview, https://platform.claude.com/docs/en/cli-sdks-libraries/sdks/terraform, https://platform.claude.com/docs/en/cli-sdks-libraries/sdks/terraform/behavior, https://developers.openai.com/api/docs/changelog, and https://developers.openai.com/api/docs/guides/terraform

- **Canonical authority / one source of truth:** a Terraform plan, state file, provider resource, organization setting, or cloud object is a projection of an authorized configuration—not authority to create agents, credentials, tiers, memory, or data routes. UNIIMENTE retains the canonical grant, decision, receipt, and rollback record.
- **Provider contracts:** pin the provider version and lockfile; bind account/organization/workspace/project, exact resource schema, import identity, desired-state digest, plan digest, approval, and applied provider version. OpenAI Admin keys do not work as inference keys; Anthropic credentials and cloud IAM have platform-specific lookup and scope.
- **Replay / retry / idempotency:** a failed or interrupted apply is ambiguous. Refresh and read current provider state, reconcile partial resources and receipts, and re-plan under the same canonical change identity before retry. Never infer idempotency from Terraform syntax or repeat `apply` blindly.
- **Evaluator independence:** a clean plan or provider read cannot solely certify policy correctness, least privilege, data residency, deletion, or absence of a duplicate runtime. Require independent policy tests, state inspection, and postcondition reads.
- **Credentials / residency:** Admin credentials are high-impact. Terraform state and CI/PR plan output can expose organization topology, member/service-account metadata, prompts, tool schemas, memories, skill content, endpoints, and key identifiers. State backend location, encryption, access, retention, logging, and deletion require separate approval.
- **Cost:** IaC can change service tiers, rate/spend controls, hosted tools, agents, runtime resources, and cloud services. Include provider usage, infrastructure, state backend, CI, drift reconciliation, and accidental-resource costs; an alert or plan is not a hard spend control.
- **No duplicate runtime:** provider agents, schedulers, memory stores, skills, vaults, and projects may only be leased adapter resources under canonical tasks. IaC may not instantiate a second scheduler, memory, authority, receipt, evaluator, or recovery plane.
- **Next step:** no install, import, plan, apply, account read, or credential action. Any proposal requires founder authorization, a bounded resource inventory, encrypted remote state design, least privilege, pinned versions, plan/apply/recovery fixtures, independent postcondition checks, total-cost review, rollback, and kill criteria for unintended resources or authority expansion.

### Claude Managed Agents on Amazon Bedrock — dated 2026-12-01, first observed this cycle

Anthropic launched Claude Managed Agents in beta on Amazon Bedrock. AWS operates and bills the service; AWS IAM controls access; tools can run in per-session AgentCore containers in the customer account; MCP access can use AgentCore Gateway; EventBridge can schedule agents. Bedrock uses a different SDK client and platform-specific agent, session, and memory-store contracts. Toolsets without an explicit permission policy can default to `auto`, under which later-added MCP tools can run without human approval. Official sources: https://platform.claude.com/docs/en/release-notes/overview and https://platform.claude.com/docs/en/managed-agents/amazon-bedrock

- **Canonical authority / one source of truth:** AWS IAM, Bedrock agent configuration, `auto` decisions, schedules, sessions, containers, and memory stores remain leased execution state. They do not grant UNIIMENTE consequence authority or close canonical work.
- **Provider contracts:** bind AWS account, region, project/workspace, SDK/client, agent/version, execution identity, model, permission policy, tool manifest, gateway, schedule, memory store, and canonical lease. The Bedrock contract is not interchangeable with Anthropic-hosted Managed Agents.
- **Replay / retry / idempotency:** map every scheduled or interactive run and tool call to the canonical attempt and original idempotency identity. Reconcile AWS/Bedrock session, container, tool, EventBridge, and effect receipts before retrying a start, resume, or schedule delivery.
- **Evaluator independence:** `auto`, IAM success, session completion, or provider memory cannot approve effects or certify correctness. Use canonical gates and an evaluator outside the candidate agent route.
- **Credentials / residency:** AWS credential-chain, IAM roles, region, AgentCore runtime/gateway, tool credentials, logs, memory, and local-tool execution create distinct data boundaries. No AWS account, region, credential, or contract was inspected.
- **Cost:** AWS bills Bedrock usage, so Anthropic Managed Agents prices do not apply. Include model, AgentCore runtime, gateway, EventBridge, storage/memory, tools, networking, retries, logs, and operator cost.
- **No duplicate runtime:** EventBridge scheduling, Bedrock agents, sessions, memory, and gateway routing cannot become a second UNIIMENTE runtime, scheduler, or memory system.
- **Next step:** no adoption. A future consequence-inert canary needs explicit `always_ask` for consequence-bearing toolsets, a frozen tool manifest, deduplicated schedules, restart/resume fixtures, AWS cost and residency mapping, independent acceptance, rollback, and founder approval.

### Anthropic Inference hooks file checks — 2026-12-04

Anthropic added beta file checks for Claude Enterprise Inference hooks. A customer AI security server can allow or deny some uploads before storage, optionally receiving the entire file plus member and conversation metadata. Coverage is incomplete; one file can generate multiple unlinked frames; file, prompt, and tool checks share failure handling and a circuit breaker; some failures can let content proceed unchecked even in nominal fail-closed mode. Zero data retention and customer-managed keys do not change file-check behavior. Official sources: https://platform.claude.com/docs/en/release-notes/overview, https://platform.claude.com/docs/en/manage-claude/inference-hooks-file-checks, and https://platform.claude.com/docs/en/manage-claude/inference-hooks-configuration

- **Canonical authority / one source of truth:** `allow` or `deny` is provider/security telemetry, not canonical authorization. A denial does not prove the file, extracted text, duplicate frame, or another route was absent; an allow does not make content trusted.
- **Provider contracts:** bind organization, rollout, covered surface, frame type/schema, request ID, content/label digest, size, timeout, failure mode, circuit-breaker state, signing key version, verdict, and canonical upload attempt. Record uncovered surfaces explicitly.
- **Replay / retry / idempotency:** the same file can produce multiple unlinked frames and a replacement is not identified as such. Deduplicate only at the canonical upload/effect layer; do not equate frame count with files or retry an upload until storage and canonical receipts are reconciled.
- **Evaluator independence:** the security server cannot be the sole evaluator of file safety, completeness, provenance, or policy compliance. Test coverage gaps, fail-open/closed behavior, bypasses, label manipulation, duplicate frames, and circuit-breaker recovery independently.
- **Credentials / residency:** frames can contain file bytes, names, member IDs/emails, app and conversation IDs, labels, and extracted content. The security endpoint, signing secret, logs, retention, residency, consent/notice, and deletion require separate approval.
- **Cost:** include security-server infrastructure, transfer, storage/logging, latency on each checked request/upload, false blocks, incident handling, and circuit-breaker recovery. No public unit-price change was announced.
- **No duplicate runtime:** the AI security server may return a bounded verdict but cannot become a second task ledger, policy authority, scheduler, evidence store, or evaluator.
- **Next step:** no configuration change. Any proposal needs a data-flow inventory, coverage matrix, signature and replay protection, deterministic duplicate/bypass/failure fixtures, load and latency tests, independent policy review, staged shadow rollout, rollback, and kill on unlogged gaps or authority substitution.

### OpenAI health alerts — 2026-12-03

OpenAI released organization/project health alerts for error rate, cache hit rate, rate-limit utilization, service-tier spillover, spend thresholds, and API-key expiration. Notifications can use email or signed webhooks; details are retrieved with an Admin API key. Spend alerts notify but do not stop requests. Official sources: https://developers.openai.com/api/docs/changelog and https://developers.openai.com/api/docs/guides/health-alerts

- **Canonical authority / one source of truth:** alert state and provider measurements are telemetry, not permission to fail over, rotate keys, stop work, or change tiers. Canonical health, cost, and incident decisions remain in UNIIMENTE.
- **Provider contracts:** bind alert owner/scope, rule/version, filters, metric formula, threshold, evaluation window, notification ID, webhook event/signature, affected dimensions, observed time, and canonical incident record.
- **Replay / retry / idempotency:** deduplicate webhook deliveries by notification/event identity. Re-read the alert and current route state before action; repeated or missing notifications must not cause duplicate failover, key rotation, or spend-control changes.
- **Evaluator independence:** provider measurements cannot solely prove service health, cache correctness, cost, or recovery. Confirm with canonical attempts, receipts, independent probes, and reconciled usage.
- **Credentials / residency:** configuring rules requires organization/project write permission; investigation and notification retrieval can require usage or Admin access. Email recipients, webhook endpoints, signatures, alert payloads, and retention create data/access boundaries.
- **Cost:** alerts may reduce incident cost but are not hard limits. Include alert allowance, webhook/on-call infrastructure, false positives, missed alerts, and the cost of any independently authorized response.
- **No duplicate runtime:** an alert receiver cannot become an autonomous failover, credential, routing, billing, or scheduling plane.
- **Next step:** no alert/account action. A future integration needs signed-webhook fixtures, duplicate/missing/out-of-order handling, measurement reconciliation, consequence-inert notification-only rollout, explicit owners, and founder-approved mappings for any automated response.

### OpenAI text watermarking — effective 2026-12-02

Eligible ChatGPT and Codex text generated in the EU now carries OpenAI's invisible textGrain watermark; API organizations can opt in by organization or project for supported models, and eligible cloud-platform customers can opt in. The watermark changes the statistical pattern of word choices, not hidden characters or token count. It can be weakened by paraphrasing or translation, may be unreliable for short text, code, or highly constrained factual output, and does not establish authorship, ownership, accuracy, or the extent of model involvement. Detector access requires separate approval. Official sources: https://openai.com/index/eu-text-provenance/ and https://help.openai.com/en/articles/8912793-provenance-signals-in-content-processed-by-openai-tools

- **Canonical authority / one source of truth:** a detected or absent watermark is bounded provenance evidence, never identity, authority, authorship, ownership, truth, or proof that an attempt occurred exactly once. Preserve canonical contributor, task, model, receipt, and transformation lineage separately.
- **Provider contracts:** bind product/API/cloud platform, geography, model, watermark setting, detector/version when available, prompt/response receipt, and transformations. Exact-output baselines must record whether watermarking was active.
- **Replay / retry / idempotency:** watermark-driven sampling can change wording and content hashes without changing the canonical task. Use canonical attempt/idempotency identities and semantic/deterministic checks; never retry merely because a watermark is absent or output bytes differ.
- **Evaluator independence:** the provider's detector cannot be the sole evaluator of provenance, plagiarism, disclosure compliance, correctness, or contribution. Preserve source records and use independent review.
- **Credentials / residency:** API opt-in is an organization/project data-control change; detector access is separately approved. Watermark presence does not prove inference region, retention, or legal responsibility.
- **Cost:** OpenAI says the watermark adds no tokens and negligible latency; operational costs remain for configuration, detector access, false-positive/negative review, provenance storage, and regression testing.
- **No duplicate runtime:** watermark detection may annotate evidence but cannot become a second identity, attribution, evaluation, or authority system.
- **Next step:** no setting change. Update future exact-output/evaluator fixtures only if exposure is authorized; preserve unmodified originals and transformations; test watermark-on/off quality and detector limitations independently; require founder/legal review before using it for contributor policy.

### Material provider incidents — 2026-12-02 through 2026-12-07

OpenAI reported elevated Agents API errors on December 4 and intermittent failures starting or resuming Codex Cloud tasks from December 4 until resolution on December 7. Anthropic reported delayed purchased credits on December 2 and elevated errors across claude.ai, the Claude API, Claude Code, and Cowork on December 7. Moonshot/Kimi reported no incident in the window. Official sources: https://status.openai.com/history, https://status.openai.com/incidents/01M917EE0Y1DMFPWYC5PNV4KP1, https://status.claude.com/history, and https://status.moonshot.cn/

- **Canonical authority / one source of truth:** recovery notices, restored credits, resumed tasks, session history, and status pages are evidence, not proof of individual completion, absence, spend, or canonical state.
- **Provider contracts / replay / idempotency:** starts, resumes, tool steps, and post-dispatch errors are ambiguous completion. Reconcile provider session/task, canonical receipts, commits, effects, original idempotency identity, and cost before retry or failover.
- **Evaluator independence:** provider recovery permits a bounded canary, not automatic promotion. Confirm the exact route and result with independent current-state reads and normal review gates.
- **Credentials / residency:** incidents authorize no new key, account, region, provider, balance purchase, or data route. Use only pre-approved fallbacks.
- **Cost:** delayed credits can block service after purchase; failed/retried agent tasks can incur hidden model, tool, runtime, and operator cost. Preserve original purchases and usage, then append corrections after authorized reconciliation.
- **No duplicate runtime:** do not create a second task store, resume controller, credit ledger, retry scheduler, or failover runtime in response to an outage.
- **Next step:** no runtime change. Before repeating an affected operation, re-read task/session/PR/effect state; retain the original identity; run a consequence-inert canary after recovery; reconcile credit and usage evidence only through separately authorized account access.

### Kimi materiality threshold

Moonshot/Kimi published no material release, deprecation, pricing, policy, or status event in the review window. Official sources: https://platform.kimi.com/blog/posts/changelog, https://forum.moonshot.ai/c/announcement/5, and https://status.moonshot.cn/

## Alternatives, five-role review, dissent, and exactly two strengthening passes

Baseline: local-first default routes; one optional legacy OpenAI surface; no Anthropic/Kimi runtime; and provider-neutral controls in draft section 7.

Alternatives considered: (1) brief only and no repository change; (2) add two dated evidence files; (3) add vendor-specific protocol clauses; (4) install provider Terraform or adopt Bedrock Managed Agents, file checks, alerts, or watermarking; (5) let provider administration, agents, memory, verdicts, alerts, watermarks, or recovery state become canonical. The strongest competing architecture centralizes orchestration and policy in provider control planes; it is rejected because it duplicates authority, task, memory, evidence, cost, evaluation, retry, and scheduling planes.

Five roles were recorded separately in the machine-readable deliberation: Founder-Intent Steward, Systems Architect, Adversarial Reviewer, Operator and Maintainer, and Evidence and Welfare Guardian.

**Pass 1:** evidence-only recording preserves new admin/IaC, agent, file-verdict, alert, provenance, and incident contracts without adopting them. Disadvantages: recurring review debt; negative direct exposure; no account, state, detector, security-server, or billing verification; mutable beta behavior; and unknown non-repository use. Response: add two unique files only; pin dates, official URLs, exact repository heads, and current PR head; require separate authorized inventory before implementation.

**Pass 2:** attack the strengthened design for bureaucracy, one-model self-review, IaC becoming an unreviewed authority path, provider agents becoming a second runtime, security verdicts replacing canonical policy, alerts driving autonomous recovery, watermark detection becoming attribution authority, and hidden state/data/cost. Strengthening: keep draft status; change no protocol or runtime; require exact contract/state binding, append-only receipts, current-state reads, independent evaluation, least privilege, complete cost/data mapping, rollback, and kill on any duplicated authority or runtime.

**Dissent:** the Adversarial Reviewer prefers brief-only reporting because direct exposure is negative and section 7 already covers every invariant. That dissent controls scope. New administrative control planes, a provider-managed scheduled-agent surface with permissive defaults, pre-storage file verdicts with coverage gaps, provenance behavior, and material incidents justify two dated evidence files only—no protocol amendment, adapter, Terraform install/plan/apply, provider call, account read, setting change, migration, or activation.

## Verification, migration, rollback, and kill criteria

- **Verification:** official provider sources; exact searches on the four listed default heads; all 49 open `main`-target PR file sets inspected for overlap; deliberation schema validation; Canonical CI on the resulting draft head. No live provider call, account, key, Terraform state, plan, cloud resource, alert, detector, security server, invoice, contract, deployment, or data-control setting was accessed.
- **Migration:** none. Future work must inventory authorized external use; pin provider/platform/IaC/API/agent/permission/tool/memory/alert/watermark/file-frame/state contracts; map operations and retries to canonical attempts and receipts; prove duplicate, delayed, missing, partial-apply, restart, resume, circuit-breaker, webhook, detector, and cost-reconciliation behavior; perform independent evaluation and complete cost/privacy/security review; then obtain founder approval for a bounded canary.
- **Rollback:** leave PR #105 unmerged or revert only the 2026-12-08 evidence commits while preserving historical evidence and dissent.
- **Kill:** any default-branch write or merge; account, credential, production, routing, model, platform, infrastructure, state, alert, watermark, detector, file-hook, billing, or authority change; any Terraform apply or import; `auto` permission or security verdict treated as canonical authorization; a watermark treated as identity or truth; an alert or recovery notice triggering unapproved action; a retry without receipt/current-state reconciliation; provider agent, scheduler, memory, vault, security server, alert receiver, detector, evaluator, cost, or retry state treated as canonical; a second runtime; missing independent evaluation; missing total cost/data mapping; or an immaterial recurring repository update.
