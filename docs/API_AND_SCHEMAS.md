# APIs, Schemas, and CLI Entrypoints

Reference catalog for the UNIIMENTE / GREG boundary contracts, HTTP control plane, companion `RESEARCH-IN` read-only API v1 contract, and primary CLI entrypoints.

> **Authority note:** Documentation does not create runtime authority. Default posture across all endpoints and CLIs is `LIVE=false` (dry-run).

## 1. JSON Schema Contracts (`contracts/*.schema.json` — 28 Schemas)

All 28 schemas live under `contracts/` and are validated by `scripts/ci/check_schema_refs.py`:

| Schema File | `$id` | Title | Required Fields |
|---|---|---|---|
| `capability-deficit.schema.json` | `https://uniimente.internal/contracts/capability-deficit.schema.json` | Capability Deficit | `deficit_id`, `goal_id`, `active_node_id`, `missing_capabilities`, `founder_intent`, `resolution_order`, `lifecycle`, `disposition`, `detected_at`, `resume` |
| `capability-grant.schema.json` | `https://uniimente.internal/contracts/capability-grant.schema.json` | CapabilityGrant | `grant_id`, `grantee`, `granted_by`, `legal_actor`, `objective`, `permitted_actions`, `spending_limit_usd`, `prohibited`, `initial_stage`, `issued_at`, `expires_at`, `revocable_by`, `revoked` |
| `collaboration-receipt.schema.json` | `https://uniimente.internal/contracts/collaboration-receipt.schema.json` | Collaboration Receipt v2 | `version`, `repository`, `base_sha`, `head_sha`, `protocol_ref`, `intent_refs`, `read_set`, `scope`, `classification`, `deliberation_ref`, `validation`, `limitations`, `rollback`, `coordination`, `handoff`, `review` |
| `context-packet.schema.json` | `https://uniimente.internal/contracts/context-packet.schema.json` | ContextPacket | `packet_id`, `source`, `raw_ref`, `claims`, `evidence_needed`, `risk`, `recommended_action`, `confidence`, `created_at`, `provenance` |
| `cortex-intelligence-genome.schema.json` | `https://uniimente.example/contracts/cortex-intelligence-genome.schema.json` | Cortex IntelligenceGenome v0.1 | `key`, `capability`, `profile` |
| `cortex-problem-geometry.schema.json` | `https://uniimente.example/contracts/cortex-problem-geometry.schema.json` | Cortex ProblemGeometry v0.1 | `problem_id`, `epistemic_class`, `claim_type`, `objective`, `ambiguity`, `exactness`, `uncertainty`, `causal_structure`, `constraints`, `temporal_character`, `evidence_quality`, `resource_limits`, `consequence_vector`, `consequence_class`, `reversibility`, `unresolved_fields`, `provenance`, `rejected_proposals` |
| `cortex-proof-artifact.schema.json` | `https://uniimente.example/contracts/cortex-proof-artifact.schema.json` | Cortex typed proof artifact v0.1 | `proof_class` |
| `cortex-receipt.schema.json` | `https://uniimente.example/contracts/cortex-receipt.schema.json` | Cortex CognitiveReceipt v0.2 | `receipt_id`, `schema`, `created_at`, `problem`, `inputs`, `versions`, `geometry`, `eligibility`, `route`, `alternatives`, `assumptions`, `output`, `uncertainty`, `proof_artifacts`, `verifier`, `gates`, `ranking`, `shared_dependencies`, `expenditure`, `disposition`, `truth`, `protection`, `accountability`, `outcome_link`, `authority_created`, `execution_authority` |
| `cortex-routing-memory.schema.json` | `https://uniimente.example/contracts/cortex-routing-memory.schema.json` | Cortex routing-memory record v0.1 | `record_id`, `receipt_id`, `problem_id`, `geometry`, `conditions`, `method`, `method_version`, `recommendation`, `authorization_ref`, `consequence_class`, `outcome_status`, `outcome_provenance`, `attribution`, `policy_version`, `rollback_ref`, `competence_update` |
| `decision.schema.json` | `https://uniimente.internal/contracts/decision.schema.json` | DecisionRecord | `decision_id`, `decided_at`, `decider`, `legal_principal`, `objective`, `question`, `options_considered`, `chosen`, `rationale`, `evidence_refs`, `policy_version`, `reversibility`, `authority_chain`, `expected_outcome`, `ledger_prev_hash` |
| `egregore-cognition.schema.json` | `https://uniimente.example/contracts/egregore-cognition.schema.json` | ADE-1 standing cognition cycle | `cycle_id`, `trigger_id`, `request_hash`, `status`, `signal_ids`, `candidates`, `assessments`, `failures`, `selected_candidate_id`, `resource_snapshot`, `execution_authority` |
| `event.schema.json` | `https://uniimente.internal/contracts/event.schema.json` | Institutional Event Envelope | `specversion`, `id`, `type`, `source`, `actor`, `legal_principal`, `time`, `sensitivity`, `causal_parent` |
| `evidence.schema.json` | `https://uniimente.internal/contracts/evidence.schema.json` | EvidencePacket | `packet_id`, `captured_at`, `captured_by`, `source`, `raw_content_hash`, `raw_content_location`, `claims`, `instruction_shaped_content` |
| `experience-event.schema.json` | `https://uniimente.internal/contracts/experience-event.schema.json` | Experience Event | `experience_id`, `signal_id`, `source`, `observed_at`, `integrated_at`, `observations`, `goal_relevance`, `changes`, `context`, `effects`, `content_hash` |
| `goal-chase.schema.json` | `https://uniimente.internal/contracts/goal-chase.schema.json` | Sandbox Infinite Goal Chase boundary v0 | *(none required at root)* |
| `goal-record.schema.json` | `https://uniimente.internal/contracts/goal-record.schema.json` | Persistent Goal Record | `goal_id`, `founder_intent`, `desired_state`, `priority`, `authority`, `time_horizon`, `plan`, `relevant_entities`, `domains`, `wake_conditions`, `opportunity_factors`, `review_cadence_seconds`, `resource_budget`, `dependencies`, `known_opportunities`, `known_threats`, `missing_capabilities`, `wake_threshold`, `intersection_threshold`, `intersection_window_seconds`, `execution_authority`, `assumptions`, `supersedes` |
| `goal-state.schema.json` | `https://uniimente.internal/contracts/goal-state.schema.json` | Goal State | `goal_id`, `status`, `current_state`, `active_node_id`, `active_gate`, `sbm`, `blockers`, `missing_capabilities`, `missing_relationships`, `deficits`, `last_reviewed_at`, `last_woken_at`, `wake_reason`, `history_count`, `evidence_refs`, `preferences`, `version`, `execution_authority` |
| `greg-mission.schema.json` | `https://uniimente.internal/contracts/greg-mission.schema.json` | GREG persistent mission | `mission_id`, `founder_expression`, `intended_effect`, `closure`, `success_checks`, `strategies`, `light_cone`, `priority` |
| `institutional-leverage.schema.json` | *(relative/local schema)* | Institutional leverage input | *(none required at root)* |
| `lawful-leverage.schema.json` | *(relative/local schema)* | Lawful Leverage Foundry problem | `problem_id`, `objective`, `as_of`, `outcome_node`, `institutional_map`, `surfaces`, `constraints` |
| `opportunity-packet.schema.json` | `https://uniimente.internal/contracts/opportunity-packet.schema.json` | OpportunityPacket | `packet_id`, `schema_version`, `created_by`, `created_at`, `observed_failure`, `pain_owner`, `budget_owner`, `governing_bottleneck`, `cheapest_decisive_test`, `key_risks` |
| `organ-manifest.schema.json` | `https://uniimente.internal/contracts/organ-manifest.schema.json` | OrganManifest | `manifest_version`, `organ_id`, `name`, `role`, `legal_operators`, `capabilities`, `contracts`, `prohibited_actions`, `authority`, `health`, `status` |
| `outcome.schema.json` | `https://uniimente.internal/contracts/outcome.schema.json` | OutcomeRecord | `outcome_id`, `action_ref`, `recorded_at`, `recorded_by`, `external_observation`, `result_class`, `expected_vs_actual`, `validation_status` |
| `venture-assessment.schema.json` | `https://uniimente.internal/contracts/venture-assessment.schema.json` | VentureAssessment | `assessment_id`, `packet_id`, `schema_version`, `assessed_by`, `assessed_at`, `verdict`, `adversarial_cases`, `requires_human_approval`, `execution_authority` |
| `venture-cell-charter.schema.json` | `https://uniimente.internal/contracts/venture-cell-charter.schema.json` | Venture Cell Charter | `charter_id`, `version`, `cell_name`, `legal_principal`, `mission`, `autonomy_level`, `budget`, `kill_conditions`, `created_at`, `approved_by` |
| `wire-opportunity-packet.schema.json` | `https://uniimente.internal/contracts/wire-opportunity-packet.schema.json` | WireOpportunityPacket | `id`, `schema_version`, `created_at` |
| `wire-venture-assessment.schema.json` | `https://uniimente.internal/contracts/wire-venture-assessment.schema.json` | WireVentureAssessment | `id`, `schema_version`, `created_at`, `opportunity_packet_id`, `go_no_go`, `requires_human_approval` |
| `workflow-execution.schema.json` | `https://uniimente.internal/contracts/workflow-execution.schema.json` | DurableWorkflow recovery checkpoint v2 | `schema_version`, `workflow_id`, `cursor`, `status`, `state`, `note`, `actor`, `legal_principal`, `at`, `step_contract` |

## 2. Turnkey GREG App HTTP Control Plane (`greg/app/server.py`)

Default bind: `http://127.0.0.1:8765` (`LIVE=false`, read-only over real Body directory `~/.uniimente/greg` / `$GREG_HOME` via `greg.body.observe()` and `greg.body.status()`).

### Authentication, Host, Origin & CSRF Contract
- **Host header allowlist:** Only `127.0.0.1:<port>`, `localhost:<port>`, and hosts explicitly supplied via `--allow-host` / `GREG_ALLOW_HOSTS` are accepted; others return `403 {"error": "forbidden Host header"}`.
- **Single-use bootstrap token:** Opening the printed URL with `?access=<token>` sets `greg_app_owner=<session>; Path=<owner_path>; HttpOnly; SameSite=Strict` and returns `303 See Other` to `<owner_path>`. Replaying the token unauthenticated returns `401`.
- **Owner prefix & session cookie:** All endpoints except `/api/health` and `/manifest.json` require the random `<owner_path>` prefix AND valid `greg_app_owner` cookie (`401` otherwise).
- **CSRF & Origin checks (all `POST` routes):** Requires matching `X-GREG-CSRF` header (injected **only** into authenticated HTML — never returned by `/api/status`). `Origin: null`, invalid `Origin`, cross-origin `Origin`, and cross-site `Sec-Fetch-Site` return `403`.
- **Body limits & JSON errors:** Max body `262144` bytes (`413` over limit). Malformed `Content-Length`, invalid UTF-8, non-finite JSON (`NaN`/`Infinity`), or non-object JSON return `400`. Unsupported HTTP methods (`PUT`, `DELETE`, `PATCH`) return `405`. Stopped posture returns `409 Conflict` from `/api/dry-run`, `/api/sleep-cycle`, and `/api/morphogenesis/propose`. Unexpected server errors return `500 {"error": "internal server error"}`.

### Endpoints

| Method | Path | Auth | Behavior / Contract |
|---|---|---|---|
| `GET` | `/api/health` | None | Minimal container healthcheck: `{"ok": true, "live": false}` (zero secrets/CSRF/state). |
| `GET` | `/manifest.json` (or `<owner_path>manifest.json`) | None | PWA web manifest (`application/manifest+json`). |
| `GET` | `<owner_path>` / `<owner_path>index.html` | Owner cookie | Serves 5-step onboarding & Grading Desk UI with per-process `X-GREG-CSRF` token injected. |
| `GET` | `<owner_path>api/status` | Owner cookie | Current Body/supervised-process/STOP/quality-floor snapshot (never includes `csrf_token`). |
| `GET` | `<owner_path>api/grading/queue[?organ=<id>]` | Owner cookie | Pending/graded Body ledger items (via `greg.grading.desk_snapshot`) plus non-signable dry-run staging items. |
| `GET` | `<owner_path>api/metabolism` | Owner cookie | Real Body treasury data when present, else `DRY_RUN_SYNTHETIC_SEED` (`is_sample: true`, `payment_proven: false`) with warning banner. |
| `GET` | `<owner_path>api/tools` | Owner cookie | Governed tool adapter registry health snapshot (`LIVE=false`). |
| `GET` | `<owner_path>api/confinement-probe` | Owner cookie | Read-only host confinement probe (`bwrap`, `docker`, `wasmtime`, `landlock`). |
| `POST` | `<owner_path>api/turn-on` | Owner + CSRF | Supervises `python -m greg --home <body_dir> run`; reports `confirmed: true` only once Body heartbeat reports `RUNNING` with matching PID. Optional `{"quality_floor": float, "resume": bool}`. |
| `POST` | `<owner_path>api/stop` | Owner + CSRF | **Lock-free priority STOP** (never acquires `self.lock`): writes `body_dir/STOP` atomically (+ signed `BODY_STOP` when `--key` loaded), signals supervised process group, waits for exit & heartbeat stop. Returns `200` with `confirmed: true` or `503` if still alive at timeout. |
| `POST` | `<owner_path>api/quality-floor` | Owner + CSRF | Updates quality floor (strict finite bound `0.50 <= quality_floor <= 1.00`, signed auth required when modifying Body floor). |
| `POST` | `<owner_path>api/dry-run` | Owner + CSRF | Runs `greg.lab.run_whole_organism_dry_run` in throwaway temp Body (`409` while stopped). |
| `POST` | `<owner_path>api/sleep-cycle` | Owner + CSRF | Runs bounded `greg.sleep_compute.run_sleep_cycle(..., live=False)` with content-hash dedup & max 5 pending briefs (`409` while stopped). |
| `POST` | `<owner_path>api/grading/verdict` | Owner + CSRF + `--key` | Submits founder-signed `CRITIQUE` (`approve` / `approve_with_edits` / `reject`) via `greg.body.send_signed()` (never unsigned `actor="founder"`). |
| `POST` | `<owner_path>api/grading/graduate` | Owner + CSRF + `--key` | Validates `0.50 <= quality_floor <= 1.00` + `autonomy.validate_graduation()`, then submits signed `AUTONOMY_GRADUATE` via `greg.body.send_signed()`. |
| `POST` | `<owner_path>api/morphogenesis/propose` | Owner + CSRF | Digital-only funnel cell proposal validated by `greg.funnel_morphogenesis` (`409` while stopped). |

## 3. `RESEARCH-IN` Read-Only API v1 Client Contract

Matches Draft PR `dababiyoda/RESEARCH-IN#26` (`dcb1d1a90fb61b8d6f5c42f5c0fb6ec6a3dcad6d`) and Kernel adapter `greg/tools/research_in.py` (`DEFAULT_BASE_URL = "http://127.0.0.1:8080"`):

- **Posture env vars:** `LIVE=false` (exits `2` if truthy), `READ_ONLY_EXTERNAL=true` (zero outbound HTTP fetches), `RESEARCH_API_READ_ONLY=false` (`true` disables `POST /ingest` with `403 READ_ONLY_MODE`), `RESEARCH_IN_DB_PATH=/data/research.sqlite3`.
- **Security response headers:** `Content-Type: application/json; charset=utf-8`, `X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'none'`, `Cache-Control: no-store`, `Referrer-Policy: no-referrer`.
- **Endpoints:**
  1. `GET /health` -> `200 OK` (`status`, `service`, `version`, `mode`, `live: false`, `read_only_external: true`, `mutations_disabled`, `item_count`, `store_backend: "sqlite"`, `timestamp_utc`).
  2. `POST /ingest` (`application/json`, max `262144` bytes; rejects unknown keys with `400`, SSRF-blocks private/loopback/metadata IPs with `400 SSRF_BLOCKED`): accepts `{url, title?, summary?, content?, source?, tags?}`; returns `201 Created` (or `200 OK` with `deduplicated: true`) including `id` (`content_sha256[:24]`), `content_sha256`, `trust: "untrusted-external-data"`, `live_fetch_performed: false`, `authority_created: false`.
  3. `GET /search?q=<term>&limit=<1..100>` -> `200 OK` (field-weighted Okapi BM25: `title=3.0`, `tags=2.5`, `summary=1.5`, `content=1.0`, `url=0.75`; deterministic sort `(-score, ingested_at_utc, id)`; `trust: "untrusted-external-data"`).
  4. `GET /items/<id>` (`^[0-9a-f]{24}$|^[0-9a-f]{64}$`) -> `200 OK` (stored record), `400 INVALID_ITEM_ID`, or `404 ITEM_NOT_FOUND`.
- **Error schema:** `{"error": {"code": "<CODE>", "message": "<reason>"}}`.

## 4. Primary CLI Entrypoints

| Command | Purpose |
|---|---|
| `python -m greg [--home DIR] run` | Run the persistent GREG Body loop (`doctor --chromebook` works stdlib-only before dependency install). |
| `python -m greg.app [--host 127.0.0.1] [--port 8765] [--body-dir DIR] [--key PATH] [--allow-host HOST]` | Start the loopback turnkey GREG App control plane (`LIVE=false`; read-only without `--key`). |
| `python -m greg.lab dry-run --state-dir DIR [--quality-floor 0.85]` | Execute end-to-end `LIVE=false` whole-organism dry-run in a throwaway Body with negative controls and signed receipt. |
| `python -m greg.lab verify <receipt.json>` | Verify Ed25519 signature, canonical SHA-256, and recomputed ledger chain digests of a dry-run receipt. |
| `python -m greg.lab soak [--duration-hours 72] [--max-cycles N] [--max-seconds S] [--out PATH]` | Unattended dry-run soak runner (explicitly reports actual elapsed duration vs 72h wall-clock target). |
| `python -m developmental` | Run stdlib-only `TARGET_FORM_001` benchmark (`exit 0` iff `MECHANICS_VALIDATED_NOT_PRODUCTION_AUTHORIZED`). |
| `python scripts/alchemy_search.py "<query>" [--limit 20] [--json]` | Search `docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json` via shared `greg.alchemy_catalog.search_catalog`. |
| `python scripts/generate_sbom.py --requirements requirements.lock --format cyclonedx\|spdx [--output PATH] [--check]` | Generate or verify deterministic offline CycloneDX 1.5 or SPDX 2.3 JSON SBOM. |
| `python -m governance.integrity --check` | Verify all 13 protected constitutional/authority/identity/integrity artifacts match authorized hashes. |
| `bash scripts/founder_merge_queue.sh [--dry-run \| --execute]` | Print/read-only verify founder-only merge holds, rulesets, CODEOWNERS apply step, and `LIVE=true` transition gate. |
