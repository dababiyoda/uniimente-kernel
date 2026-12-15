# adapters — the Universal Compatibility Membrane (first ring)

Contract-version adapters between the preserved DALEOBANKS↔WealthMachine wire
protocol v1.1 and the kernel's canonical contracts. Kernel is the sole semantic owner of
bridge transport, schema validation, event identity and durable recovery. The
organs consume the pinned `uniimente-kernel-boundaries` package (0.1.2); their
local security modules are compatibility re-exports, not independent engines.

Rules every adapter here follows (Final Build Order §8):

- **Declared mapping.** `FIELD_MAPPING`, `INFORMATION_LOST`, `INFORMATION_ADDED`
  and assumptions are module-level facts, inspectable without running anything.
- **No fabricated fields.** Canonical fields the wire cannot supply
  (`budget_owner`, `governing_bottleneck`, …) come back as explicit `unresolved`
  entries; `resolve()` completes them only with an attributed institutional
  identity, and only for the named fields.
- **Identity from transport, never payload.** `created_by`/`assessed_by` derive
  from the HMAC-verified service identity. A payload cannot name its own author.
- **No authority inflation.** `requires_human_approval` stays true and
  `execution_authority` stays false; the adapter asserts them and refuses
  payloads that argue otherwise.
- **Both sides validated.** Input against the wire schema, output against the
  canonical schema. Fail closed in both directions.

Modules:

- `bridge_transport.py` — canonical exact-context HMAC and nonce verification.
  Transport protocol 2 is distinct from wire schema 1.1. Durable application
  idempotency belongs to `events/bridge_state.py`, not the transport nonce.
  Historical mirrors remain in Git; active consumers use thin re-exports.
- `contract_validation.py` — strict JSON and Draft 2020-12 schema validation,
  including required date-time format validation.
- `daleobanks_opportunity.py` — wire OpportunityPacket 1.1 → canonical
  OpportunityPacket, with `AdaptationResult` carrying the unresolved set.
- `wealthmachine_assessment.py` — wire VentureAssessment 1.1 → canonical
  VentureAssessment, mapping the adversarial committee case-for-case.
- `daleobanks_context_packet.py` — DALEOBANKS `db.models.ContextPacket` (the
  dict form `services/context_packet.build_packet` produces) → canonical
  ContextPacket. DALEOBANKS names the sensor (mention, dm, timeline, trend,
  article, self_signal), carries injection risk as a number in [0, 1], stakes
  and incentives as single strings, and provenance as `{trust,
  injection_patterns, vault_id}`; the kernel contract wants a platform enum, a
  low/medium/high band, arrays and `{evidence_refs, sanitized}`. The adapter
  maps each with a declared rule: X for the X-fed sensors, `other` where no
  platform is on record, DALEOBANKS's own 0.4 injection line for the band, a
  `level:` tag for stakes, the raw-vault id as `raw_ref`, the sanitized text's
  sha256 as evidence. It drops the text, the payload's self-claimed trust and
  the exact risk number, and says so. `recommended_action` is unresolved for
  every real packet today, because `build_packet` never sets it. The producer
  must be the `daleobanks` transport identity. Strings carrying a character or
  role marker the organ's firewall removes are refused, never cleaned.
  `context-packet` is not in the boundary allowlist, so the module validates
  kernel-side with the same strictness, including the refusal when
  `rfc3339-validator` is missing. Experience: `egregore/organ_signals.py`
  (`context_packet_signal`, `context_gap_signal`).
- `wealthmachine_venture_signals.py` — wire VentureAssessment 1.1 → the 1.1
  core (exactly `wealthmachine_assessment.adapt`) plus a PROPOSED 1.2 object
  (`contracts/venture-assessment-1.2.proposed.schema.json`). The 1.2 object
  keeps `validation_plan`, `recommended_next_action` and `monetization_paths`,
  which the 1.1 adapter declares lost. The proposed contract is not registered
  at the boundary and the 1.1 contract is unchanged; adopting 1.2 is a
  constitutional decision. In WMI's own code two of the three plan steps are
  fixed text, the first step and the monetization paths are the DALEOBANKS
  packet's, echoed, and the next action is the first step. The adapter records
  which steps are WMI's fixed steps, so that boilerplate is never read as
  evidence. The fields become beliefs for the relevance router, the
  intersection detector and plan metrics (`organ_signals.venture_plan_signal`).
  They are not retention input: `AsymmetryRetention` takes a ledgered outcome
  bound to an executed move, and a plan is neither.
