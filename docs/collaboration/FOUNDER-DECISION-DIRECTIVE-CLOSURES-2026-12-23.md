# Founder decision: 36 directive closures held out of the map (2026-12-23)

**The decision.** May the directive map (`acceptance/directive-sections.json`) record these asks as met? `acceptance/directive.py` lets one change close at most 5 asks and leaves more to the founder. The code and tests are on the integration line; only the map is held.

- **Yes:** the integrator takes the map entries from the two commits below. The count goes from 83 to 119 of 272.
- **No, or not all:** name the asks to keep open. They stay open with a stated blocker.
- **No answer:** nothing changes. The line stays at 83.

**What a yes means.** Each ask is shown at its required tier by the tests it cites, run in a sandbox with per-test keys. It is not founder use, and VEPMC stays 0. Most were reviewed only by the session that built them.

The held maps are at `dece1cb2` and `a4d548c5` (`git show <commit>:acceptance/directive-sections.json`). Both are in this branch's history.

| Ask | What it asks | Tier shown | New evidence |
| --- | --- | --- | --- |
| S5.A1 | Every material artifact carries exactly one current disposition in the section-5 vocabulary | UNIT_VERIFIED | `tests/unit/test_section5_disposition_index.py` |
| S10.A1 | A source coverage manifest records each source's reference, version, inspection status, relevance, intent, claims, contradictions, tier and open questions | UNIT_VERIFIED | `tests/unit/test_source_coverage_ledger.py` |
| S15.A3 | Work off the active node is admitted only when it clears the active gate, preserves a needed future seam, removes a blocker, protects validated capability or produces decisive evidence | UNIT_VERIFIED | `tests/unit/test_off_node_admission.py` |
| S17.A1 | Every input that broke a formed capability becomes a permanent regression vector for later candidates | SANDBOX_VERIFIED | `tests/unit/test_greg_failure_corpus.py` |
| S23.A3 | The temporary-organization scale is reachable from GREG's mission path | SANDBOX_VERIFIED | `tests/unit/test_greg_teams.py` |
| S24.A4 | A body move is detected and re-designation is asked, never assumed from stale hardware | UNIT_VERIFIED | `tests/unit/test_greg_body_move.py` |
| S26.A1 | One path from download to a running GREG: install, founder key, body enrollment, doctor, init, packaged and verified | BODY_VERIFIED | `tests/integration/test_greg_install_bundle_process.py` |
| S26.A2 | Connecting models, tools and accounts, granting permissions and setting budgets is one founder-mode journey | SANDBOX_VERIFIED | `tests/unit/test_greg_setup_journey.py` |
| S26.A3 | Founder mode shows capabilities by readiness, with blockers, models, compute, security, evidence, decisions, authority and health | SANDBOX_VERIFIED | `tests/integration/test_greg_mission_control_readiness.py` |
| S28.A4 | Remote clients receive alerts | SANDBOX_VERIFIED | `tests/unit/test_greg_alerts.py` |
| S31.A5 | An OS-automation route (windows, keyboard, pointer, screenshot, accessibility) for the Linux body | SANDBOX_VERIFIED | `tests/integration/test_greg_linux_desktop.py` |
| S32.A1 | Every capability exposes the governed contract fields, health, failure state and limitations included | UNIT_VERIFIED | `tests/unit/test_greg_capability_readiness.py` |
| S32.A2 | Readiness is KNOWN, INSTALLED, CREDENTIALLED, GRANTED, EXERCISED or VERIFIED, computed from evidence, never a raw tool count | UNIT_VERIFIED | `tests/integration/test_greg_mission_control_readiness.py`, `tests/unit/test_greg_capability_readiness.py` |
| S39.A1 | A temporary organization declares mission, workers, tasks, context, tools, data boundaries, budgets, leases, ceilings, outputs, evaluation and termination on GREG's path | SANDBOX_VERIFIED | `tests/unit/test_greg_teams.py` |
| S40.A4 | A ratified procedure answers the founder's words before any model is paid to rediscover it | SANDBOX_VERIFIED | `tests/unit/test_greg_sop_first_planning.py`, `tests/unit/test_greg_sop_from_words.py` |
| S41.A2 | GREG routes tasks, context, dependencies and handoffs across several people with roles and working hours | SANDBOX_VERIFIED | `tests/unit/test_greg_work_fabric.py` |
| S42.A1 | Engagement is not truth: community content is untrusted evidence weighted one unit per independent source | SANDBOX_VERIFIED | `tests/unit/test_greg_goal_gravity_community_intake.py` |
| S42.A2 | Community feedback becomes learning only with provenance, controlled manipulation, known strength and a change that survives testing | SANDBOX_VERIFIED | `tests/unit/test_greg_community_outcome_claims.py` |
| S43.A2 | Refund workflows: refunds, chargebacks, retention and termination are netted from verified revenue | SANDBOX_VERIFIED | `tests/unit/test_greg_case_after_life.py` |
| S44.A2 | A gain that destroys trust is failure: the venture vector holds trust floors before any compounding claim | SANDBOX_VERIFIED | `tests/unit/test_greg_trust_floors.py` |
| S45.A4 | Uncertainty is exposed and certainty never fabricated | SANDBOX_VERIFIED | `mission:B.B5` |
| S46.A1 | Verified revenue runs a waterfall: obligations and reserves first, founder benefit, then authorized investment | SANDBOX_VERIFIED | `tests/unit/test_greg_case_after_life.py` |
| S46.A2 | Surplus funds capability investment only by founder decision, with a pre-declared effect measured afterwards | SANDBOX_VERIFIED | `tests/unit/test_greg_reinvestment.py` |
| S47.A4 | A black-start core inventories obligations and shuts down safely when GREG's runtime cannot start | SANDBOX_VERIFIED | `tests/integration/test_greg_recovery_scenarios_process.py`, `tests/unit/test_greg_black_start.py` |
| S48.A3 | An enrolled resource is benchmarked before and after and kept only when the improvement is verified | SANDBOX_VERIFIED | `tests/integration/test_greg_node_work_process.py`, `tests/unit/test_greg_node_work.py` |
| S49.A2 | Every node can be revoked and its signed work is admitted only inside its cone | SANDBOX_VERIFIED | `tests/integration/test_greg_node_work_process.py`, `tests/unit/test_greg_node_work.py` |
| S50.A3 | A newly selected model route is qualified before mission use | SANDBOX_VERIFIED | `tests/unit/test_greg_model_qualification.py` |
| S51.A2 | Organs consume Kernel governance at their consequence seams and keep no competing plane | UNIT_VERIFIED | `tests/unit/test_organ_gate_decision.py` |
| S57.A4 | One founder-mode acceptance driver runs each predicated node's acceptance and refuses rehearsal and test keys | SANDBOX_VERIFIED | `tests/unit/test_greg_path_acceptance.py` |
| S58.A1 | The business whole-loop (research to causal episode) closes as one ledger predicate | SANDBOX_VERIFIED | `tests/unit/test_greg_business_whole_loop.py` |
| S60.A2 | GREG can say a human is the bottleneck and price build-versus-buy from its own build history | SANDBOX_VERIFIED | `tests/unit/test_greg_bottlenecks.py` |
| S61.A1 | One business, one verified loop, repeatable competence and a measured second-venture transfer on one body | BODY_VERIFIED | `tests/integration/test_greg_rehearse_path_process.py` |
| S62.A1 | A recurring bottleneck is detected and organizational forms are compared, cheapest sufficient first | SANDBOX_VERIFIED | `tests/unit/test_greg_bottlenecks.py` |
| S63.A2 | Each venture's position on SERVICE, PROCESS, PROOF, TRUST, DEFAULT, INFRASTRUCTURE is derived from the ledger | SANDBOX_VERIFIED | `tests/unit/test_greg_wedge_ladder.py` |
| S72.A2 | Add hardware when reality justifies it | SANDBOX_VERIFIED | `tests/integration/test_greg_node_work_process.py`, `tests/unit/test_greg_node_work.py` |
| S73.A1 | The 40-item final report is computed from evidence, with prose-only items marked | UNIT_VERIFIED | `tests/unit/test_final_report.py` |
