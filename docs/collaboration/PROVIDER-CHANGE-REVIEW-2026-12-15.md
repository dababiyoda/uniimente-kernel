# Provider change review — 2026-12-15

Window: 2026-12-08 17:37 UTC through 2026-12-15 17:37 UTC. Only material changes are recorded. Provider documentation establishes provider claims, not verified UNIIMENTE behavior.

## Decision

**NEEDS_FOUNDER_DECISION.** Add this evidence packet and its machine-readable deliberation to draft PR #105; leave `docs/RECURSIVE_COLLABORATION_PROTOCOL.md` unchanged. Existing section 7 already governs exact provider contracts, leased sessions and tools, canonical identities and receipts, receipt-gated recovery, independent evaluation, bounded credentials/data scope, complete cost, and one canonical runtime. No model, fine-tune, provider agent, CLI, route, credential, account, billing state, authority, or production behavior is adopted.

## Default-branch exposure

| Repository | Inspected default head | Direct exposure |
|---|---:|---|
| `dababiyoda/uniimente-kernel` | `d64a6c931bb05aba4e3454847b665e73384bbdfa` | Local/loopback model route. No GPT-6.3, OpenAI fine-tuning, Anthropic API, Kimi CLI, provider-owned scheduler, or reviewed new runtime found. |
| `dababiyoda/DALEOBANKS` | `667439f49442bd898d3655666a389f53114f1412` | Local by default; optional OpenAI `gpt-4o-mini` Chat Completions and `text-embedding-3-small`. No GPT-6.3, persistent reasoning, video tool, or fine-tuning endpoint found. |
| `dababiyoda/WealthMachineIntelligence` | `ec82b8027d987c865dc123215afb53d20916908f` | No direct OpenAI, Anthropic, or Kimi runtime route found. |
| `dababiyoda/PumpStation` | `db6758dfa8621a4f6fb0504c20343e60db5336c1` | No direct OpenAI, Anthropic, or Kimi runtime route found. |

Exact default-branch searches returned no `gpt-6.3`, `video_read`, OpenAI fine-tuning job, Anthropic API, Kimi Code CLI, or provider-owned agent runtime. Historical Claude/Kimi collaboration records and contributor provenance are not provider API/runtime exposure. Repository inspection cannot establish non-repository account or operator use.

## Material changes and bounded response

### OpenAI GPT-6.3 Astra and persistent reasoning — 2026-12-11

OpenAI released `gpt-6.3-astra` in Responses and Chat Completions. In Responses it adds native audio input, an agentic `video_read` tool, and beta persistent reasoning: a background response can work toward one goal, use tools, check itself and retry approaches for up to 24 hours. Persistent mode requires the hosted `clock` tool, supports only a `24h` deadline, cannot be combined with a fixed reasoning effort, and counts queue time toward that deadline. The model has a 1.05M-token context and costs $8/M input and $40/M output tokens at Standard rates; repeated video segment reads are billed again. Official sources: https://developers.openai.com/api/docs/changelog, https://developers.openai.com/api/docs/models/gpt-6.3-astra, https://developers.openai.com/api/docs/guides/persistent-reasoning, https://developers.openai.com/api/docs/guides/tools-video-understanding, and https://developers.openai.com/api/docs/pricing

- **Canonical authority / one source of truth:** a 24-hour provider turn, its queue, clock, self-checks, tool loop, uploaded media, and hosted background state are revocable leased capabilities. They cannot close canonical work, own the task ledger, or become the authoritative scheduler/memory.
- **Provider contracts:** bind exact model/API, alias or snapshot, reasoning mode/deadline, background response identity, tool and clock schema, media artifact hashes, effective tool manifest, service tier/region, storage/retention mode, and canonical task/attempt/lease. Chat Completions availability does not imply parity with Responses-only capabilities.
- **Replay / retry / idempotency:** a timeout, disconnect, deadline, queue failure, or background error after dispatch is ambiguous completion. Poll or resume the same provider response and reconcile tool/effect receipts before resubmission. Preserve each provider self-retry and tool call as a subordinate attempt under the original canonical idempotency identity. Re-reading a video segment is another billable read and cannot be collapsed silently.
- **Evaluator independence:** Astra checking its own work or trying another approach is not independent evaluation. Promotion needs deterministic fixtures and an evaluator outside the candidate model/run, including long-horizon, resume, duplicate-tool, media-selection and abort cases.
- **Credentials / residency:** audio, video, speech, background sounds, health data, uploaded files, hosted tool state and 24-hour background processing widen data scope. Require classification, consent/notice, region and ZDR eligibility, retention/deletion, healthcare-contract and least-privilege review before any use.
- **Cost:** include $8/M input, $40/M output, cached-input rules, long-context/persistent token growth, repeated media reads, audio tokens, hosted tools, file storage, queue/polling, retries, evaluator calls and operator recovery. Persistent reasoning explicitly may increase token use and cost.
- **No duplicate runtime:** persistent reasoning may execute a bounded leased turn; it may not become a second scheduler, recovery controller, memory, evidence ledger, evaluator, or task fabric.
- **Next step:** no migration or model change. If the founder authorizes investigation, first build offline contract fixtures and a consequence-inert, cost-capped canary with one canonical task identity, bounded tools, abort/reconcile tests, media hashes, independent evaluation, residency/retention proof, and kill on orphaned work, duplicate effects, missing receipts, uncontrolled spend, or provider state becoming canonical.

### OpenAI self-serve fine-tuning shutdown — effective 2026-12-15

OpenAI stopped accepting new self-serve fine-tuning jobs and removed the dashboard surface. `/v1/fine_tuning/jobs` and its history/event/checkpoint subpaths, checkpoint-permission endpoints, standalone grader endpoints, and `/model_limits` are unavailable. Existing fine-tuned model IDs remain usable for inference until their base model shuts down, and existing checkpoint permissions remain in place. OpenAI advised authorized users to retain job/file IDs, job metadata, events, checkpoint lineage and permitted files before cutoff. Official sources: https://developers.openai.com/api/docs/deprecations, https://developers.openai.com/api/docs/guides/supervised-fine-tuning, and https://developers.openai.com/api/docs/pricing

- **Canonical authority / one source of truth:** provider job history can no longer serve as the only provenance or replay record. Canonical manifests must retain base and fine-tuned model IDs, dataset/result hashes, job/event/checkpoint lineage, evaluator evidence and retirement dependencies.
- **Provider contracts:** new jobs and the listed management/grader endpoints are gone; inference availability is coupled to the base model's shutdown. Existing permissions are not proof of current authorization or residency.
- **Replay / retry / idempotency:** do not retry a training submission or infer absence from an unavailable job lookup. Any authorized archival/migration must be append-only, checksummed, and bound to the original job/file identities; an unknown prior job remains unknown.
- **Evaluator independence:** removed standalone graders cannot be the sole acceptance path. Preserve or rebuild evaluation outside the retired surface with frozen fixtures and independent approval.
- **Credentials / residency:** inventorying or exporting job history/files requires separate least-privilege authorization and data-retention/residency review. This run accessed no account, job, file, checkpoint, permission, credential, or model inventory.
- **Cost:** no new self-serve training spend is possible; existing model inference continues at its applicable price until base-model retirement. Include archive, migration, independent evaluation and replacement-inference cost.
- **No duplicate runtime:** do not respond by creating an ad hoc training/evaluation control plane that bypasses the canonical evidence, model registry, cost ledger or approval path.
- **Next step:** no repository code is exposed. Founder-authorized operators should separately inventory any non-repository fine-tunes, preserve permitted provenance/evidence, map every base-model retirement, and prepare a reversible replacement benchmark. Kill migration on missing lineage, unauthorized data export, evaluator self-certification, or unbounded replacement cost.

### Kimi Code CLI 2.10.0 — 2026-12-10

Kimi released CLI 2.10.0. It experimentally batch-schedules Tower subagents through scripts, changes parallel tool ordering, hot-reloads hook changes, removes the global full-text-search endpoint/configuration, and fixes MCP/background processes remaining after CLI exit, tasks continuing when stopped immediately after command approval/message send, and some compaction or multimodal-session resume failures. Official source: https://www.kimi.com/code/docs/en/kimi-code-cli/changelog.html

- **Canonical authority / one source of truth:** Tower batches, hook reloads, compaction and resumed sessions remain non-canonical execution artifacts. Search removal means any workflow that treated provider full-text search as evidence retrieval must migrate explicitly.
- **Provider contracts:** pin CLI 2.10.0, Tower mode/script, effective hooks/config digest, tool ordering, MCP manifest, session/compaction state and absence of `/api/v1/search`. A hot-reloaded hook change is a new contract, not the same run.
- **Replay / retry / idempotency:** earlier versions demonstrate that exit/stop did not prove task or process termination. Reconcile process, subagent, tool and effect receipts before restart; preserve child identities under one canonical attempt. Verify kill propagation and orphan cleanup rather than trusting UI/CLI state.
- **Evaluator independence:** reduced token use, fixed ordering or a clean exit must not be self-certified by the same Kimi run. Use external process observation, deterministic stop/resume fixtures and canonical effect checks.
- **Credentials / residency:** scripted subagents, MCP servers, hooks, compaction and multimodal history can widen credential and data access. Bind exact worktree/path, environment allowlist, MCP credentials, logs, retention and region before use.
- **Cost:** batch scheduling may reduce tokens but can multiply concurrent attempts, tools and retries. Measure parent plus every child, MCP/tool, compaction, resume and operator-recovery cost.
- **No duplicate runtime:** Tower/subagent scheduling cannot become a second task fabric or authority plane. Kimi processes must remain leased workers under one canonical scheduler and kill boundary.
- **Next step:** no Kimi CLI dependency exists on the inspected defaults. If proposed, require a founder-approved inert canary that proves one parent identity, child/receipt accounting, hook-version capture, stop/exit kill propagation, orphan detection, deterministic parallel-tool ordering, session recovery, search-removal handling, cost ceilings and rollback to the pinned prior CLI.

### Material provider incidents — 2026-12-10 through 2026-12-15

OpenAI reported repeated ChatGPT Work/Codex start, resume and availability incidents on December 10–14, a US-residency GPT-5.4 Scale Tier 503 incident on December 14, and elevated Responses API background-mode errors on December 15; the background incident was resolved at 08:48 ET. Anthropic reported elevated errors for Claude Fable 5.2, Mythos 5.2 and Opus 5.5 fast mode from 00:26–00:48 UTC on December 11. Kimi reported no incident. Official sources: https://status.openai.com/history, https://status.openai.com/incidents/01M9WHGEF3X6GW7EP189WBZ7A3, https://status.claude.com/history, and https://status.moonshot.cn/

- **Canonical authority / one source of truth:** provider status, mitigation and recovery are evidence, not proof that an individual background response, thread, model call, tool step or external effect did or did not complete.
- **Provider contracts / replay / idempotency:** start/resume/background errors and HTTP 503 after dispatch can be ambiguous. Re-read current provider and canonical state, preserve the original idempotency identity, reconcile receipts/cost, and resume the same operation where supported before any retry or failover.
- **Evaluator independence:** recovery permits only a bounded canary; confirm exact route, region, tier and result independently.
- **Credentials / residency:** incidents authorize no new key, account, region, tier, provider or data route. A US-residency-specific incident is not permission to leave the approved region.
- **Cost:** long-running background work, duplicate starts/resumes, hidden tool attempts and failover can duplicate cost. Preserve original usage and append later reconciliation rather than overwriting it.
- **No duplicate runtime:** do not add a second resume controller, retry scheduler, task store or failover runtime in response to an outage.
- **Next step:** no production change. For any affected external work, reconcile exact response/session/effect state before replay and require a consequence-inert canary after recovery.

### Anthropic and Kimi platform threshold

Anthropic published no platform/API release-note, deprecation, pricing or policy change in the window beyond the status incident above. Kimi published no API/platform pricing, policy or status change beyond Kimi Code CLI 2.10.0. Consumer-product scheduled-task/memory updates were screened out because no canonical repository integration exists and they add no provider contract beyond existing leased-state rules.

## Alternatives, five-role review, dissent, and exactly two strengthening passes

Baseline: local-first default routes; one optional legacy OpenAI surface; no direct Claude/Kimi runtime; provider-neutral controls in draft section 7.

Alternatives considered: (1) brief only and no repository change; (2) add two dated evidence files; (3) add vendor-specific protocol clauses; (4) immediately migrate to GPT-6.3, replace fine-tuning, or adopt Kimi CLI; (5) let provider persistent reasoning or Tower own scheduling and recovery. The strongest competing design centralizes long-horizon work in provider runtimes; it is rejected because it duplicates canonical scheduling, evidence, retry, evaluation and cost authority.

Five distinct review roles are recorded in the paired deliberation: Founder-Intent Steward, Systems Architect, Adversarial Reviewer, Operator and Maintainer, and Evidence and Welfare Guardian. One automated reviewer performed the perspectives; this is structured self-review, not independent human approval.

**Strengthening pass 1 — structural inversion:** keep the durable value of exact effective dates, long-running/background contracts, fine-tune provenance loss and Kimi stop semantics while bounding the response to two evidence files. Convert the new runtime/cost risk into explicit identity, receipt, abort, resume, media, provenance, evaluator and cost fixtures. Leave vendor-neutral law unchanged.

**Strengthening pass 2 — adversarial compounding:** re-attack the evidence-only design for review debt, mutable beta docs, negative direct exposure, hidden non-repository fine-tunes, provider self-evaluation, orphaned work and misleading stop/recovery signals. Preserve dissent; require authorized inventory for external use; pin dated sources and exact branch SHAs; prohibit account/runtime action; kill any future adoption on missing receipts, unbounded cost/data, duplicate runtime, orphaned work, unauthorized export or same-provider sole evaluation.

Unresolved dissent: the Adversarial Reviewer recommends brief-only reporting because direct feature exposure is negative, existing section 7 already covers the invariants, and PR #105 is large. The hard fine-tuning cutoff, a new 24-hour provider execution mode, and Kimi evidence that stopped tasks could continue justify durable evidence, but the objection controls scope: no protocol amendment, adapter, fixture, provider call, account inventory, model migration, CLI install, or activation.

## Verification, migration, rollback, and kill criteria

- **Verification performed:** official-source review; current default-head inspection and exact token searches; draft PR #105 state/head inspection; JSON syntax and bundled five-role/two-pass validator. No provider account or runtime call was made.
- **Migration:** none. Any future proposal starts with authorized external-use inventory, pinned contracts, deterministic fixtures, independent evaluation, complete data/residency/cost review, and a founder-approved consequence-inert canary.
- **Rollback:** leave draft PR #105 unmerged or revert only the two 2026-12-15 evidence commits/files while preserving dissent and source lineage.
- **Kill criteria:** any default-branch write or unapproved merge; provider/account/credential/billing/production/model/route change; unauthorized fine-tune export; background or subagent state treated as canonical; retry without current-state/receipt/idempotency reconciliation; provider self-evaluation as sole approval; orphaned work; duplicate effect; missing media/provenance lineage; ineligible residency/retention; unbounded cost; or creation of a second scheduler, memory, evidence, retry or authority plane.

Founder decision remains required to retain/merge this evidence lineage, authorize any account inventory or migration, or adopt any provider feature. This packet grants none of those actions.
