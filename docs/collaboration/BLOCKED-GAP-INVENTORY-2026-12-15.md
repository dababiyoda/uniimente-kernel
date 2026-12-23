# The 23 "blocked" acceptance gaps, one by one (2026-12-15)

Founder directive of 2026-12-15, section XII: "I do not accept a collective designation of 23 items as
founder-blocked without a precise dependency analysis." This record is the analysis. The machine-readable form is
the `dependency_analysis` field of each gap in `acceptance/missions.json`; `python -m acceptance check` holds it to
four rules (below). Section XIII's request for Missions M–P is answered at the end.

- **Reconciled against:** line `claude/greg-full-machine-completion-whgiee` at
  `6cc647ac8f8162ec55dd30ec8087128ed5891594`, the open pull requests of 2026-12-15 (titles and bodies searched for
  each gap id and topic), board #96 claims 7743252484 and 7745263681, and RAILSCOUT PR #9.
- **What this record does:** it classifies. It closes no gap and raises no tier. A test double never stands in for
  a real-world result here.
- **Author:** wave-2 lane B, session `session_012cg2bknzWBFYr1ZucX4Bru`. Every founder key mentioned in the evidence
  is a per-test key.

## Result

| | Count |
|---|---|
| Gaps marked `buildable_now: false` on the line | 23 |
| Relabelled buildable now: every component is engineering this repository can do (A.G5, D.G10) | 2 |
| Still blocked, each by at least one named non-engineering component | 21 |
| Dependency corrected from `external` to `founder` (G.G6, L.G2): the RailScout source exists on RAILSCOUT PR #9; its merge is the founder's | 2 |
| Blocked gaps that still contain buildable components | 21 of 21 |

The 21 still-blocked gaps break down by their blocking classes (a gap can have several):

| Blocking class | Gaps |
|---|---|
| Founder-device acceptance | A.G6, B.G8, C.G13, E.G8, F.G5, H.G9, J.G11, K.G3 |
| Founder authority | A.G6, B.G8, C.G13, D.G9, E.G8, F.G4, F.G5, G.G6, G.G7, H.G8, I.G1, I.G3, I.G4, J.G9, J.G11, L.G2 |
| Credentials | B.G1, C.G2, D.G9, E.G8, F.G5, G.G7 |
| Dependency or available software (a model runtime this container cannot fetch) | B.G1, B.G7, C.G2 |
| Independent verification | A.G6, E.G8, I.G3 |
| Real-world evidence | E.G8, G.G7, H.G8 |
| Specialist expertise | I.G3 |
| Demonstrated technological limitation | none |

No gap is blocked by a demonstrated technological limitation. The model-dependent gaps (B.G1, B.G7, C.G2) are
blocked by a runtime this container cannot download (the Ollama binary redirects to github.com releases, which the
egress proxy refused with 403 on 2026-12-15) and, for the strongest baseline, by credentials. Neither is a limit of
the technology.

## The four rules `acceptance check` now enforces

1. An open gap that cannot be built now carries its `dependency_analysis`, component by component.
2. Implementation, integration and test infrastructure are engineering; they are never a blocker.
3. A gap labelled blocked has at least one component that cannot be built now, and a gap labelled buildable has none.
4. The declared `dependency` is justified by a blocking component of a matching class (founder: founder authority or
   founder-device acceptance; credential: credentials; external: dependency, independent verification, real-world
   evidence or specialist expertise; technical: dependency or technological limitation).

Tests: `tests/unit/test_acceptance_blocked_gaps.py` (8 tests; all 8 fail on `6cc647ac`). Mutant gate:
`scripts/ci/check_acceptance_mutants.py`, five new mutants, all caught.

## Gap by gap

The reconciliation text for each gap (what exists on the line, which open PRs touch it, what was run here) is in
its `dependency_analysis.reconciliation`. The components:

| Gap | Label now | Component | Class | Buildable now |
|---|---|---|---|---|
| A.G5 | buildable, none | Playwright and Chromium on the test host | test infrastructure | yes |
|  |  | Cite the phone e2e node under Mission A R7 (founder decision) and R8 (UI close) | integration | yes |
|  |  | Assert that closing the phone page mid-mission does not stall the mission | implementation | yes |
| A.G6 | blocked, founder | One Mission A harness flow to run on the founder body | integration | yes |
|  |  | Runbook steps that reproduce the #420 flow with the greg CLI only | implementation | yes |
|  |  | Alfonso runs the flow on his designated body with his own enrolled founder key and accepts the closure | founder-device acceptance | no |
|  |  | Founder authorization of a bounded live scope (AUTHORIZED_LIVE) | founder authority | no |
|  |  | An independent party observes the outcome (EXTERNALLY_VERIFIED) | independent verification | no |
| B.G1 | blocked, technical | A model-gated test that requires every DECLARED_BASELINES arm to RUN and routed_greg to beat always_llm on the formal, scheduling_optimization and estimation strata | implementation | yes |
|  |  | A pre-registration (seeds, partitions, thresholds) committed before the run | implementation | yes |
|  |  | A local model runtime and weights on a host the tests run on | dependency/software | no |
|  |  | A CI job that installs a pinned Ollama release and a pinned open-weight model | test infrastructure | yes |
|  |  | A frontier-model arm, the strongest simple baseline | credentials | no |
| B.G7 | blocked, technical | Held-out founder-style requests with gold geometry across formal, estimation, causal and strategic strata | implementation | yes |
|  |  | Gold labels from a labeller other than the agent that writes the proposer | independent verification | yes |
|  |  | A pre-registered acceptance rate and the deterministic template router as the baseline | implementation | yes |
|  |  | A model-backed proposer on a host with a local model | dependency/software | no |
| B.G8 | blocked, founder | A Mission B mission that runs on a Body and can be replayed by the founder | integration | yes |
|  |  | Alfonso runs the flow on his designated body with his own enrolled founder key and accepts the closure | founder-device acceptance | no |
|  |  | Alfonso's signed acceptance of the outcome | founder authority | no |
| C.G2 | blocked, technical | A contract generated at run time, with held-out vectors computed by a reference that only the verifier holds | implementation | yes |
|  |  | The builder mission under a supervised Body process | integration | yes |
|  |  | A live Claude Code builder under a founder-signed build budget | credentials | no |
|  |  | A local open-weight builder (ModelBuilder with OllamaRoute) | dependency/software | no |
| C.G13 | blocked, founder | N2 path and one package-route mission runnable on a Body | integration | yes |
|  |  | Alfonso runs the flow on his designated body with his own enrolled founder key and accepts the closure | founder-device acceptance | no |
|  |  | Founder authorization of any live scope (AUTHORIZED_LIVE and above) | founder authority | no |
| D.G9 | blocked, credential | Multi-worker mission on a supervised Body with a delegated CLI worker | integration | yes |
|  |  | Assert booked spend equals the provider-reported total | implementation | yes |
|  |  | Provider credentials for Claude Code, Codex or Aider | credentials | no |
|  |  | A founder-signed spend authorization | founder authority | no |
| D.G10 | buildable, none | Local static HTTP fixture and Chromium | test infrastructure | yes |
|  |  | The research_post chain test: record-facts binds the browser receipt, the worker reads the mission's facts.json, request-publish stops at one decision, mission ends publish_outcome_known | implementation | yes |
|  |  | DALEOBANKS verify against a fixture root | integration | yes |
| E.G8 | blocked, founder | Cross-organ mission on a Body over the real organs, RailScout included | integration | yes |
|  |  | Alfonso runs the flow on his designated body with his own enrolled founder key and accepts the closure | founder-device acceptance | no |
|  |  | A founder-authorized bounded external experiment with DALEOBANKS LIVE arming | founder authority | no |
|  |  | Platform credentials for the live leg | credentials | no |
|  |  | A third party observes the external outcome | independent verification | no |
|  |  | A real external or commercial outcome | real-world evidence | no |
| F.G4 | blocked, founder | Alfonso's ruling: keep standing approval, or require re-approval per execution | founder authority | no |
|  |  | A per-execution re-approval mode behind a founder-chosen setting that defaults to today's behaviour | implementation | yes |
| F.G5 | blocked, founder | Runbook steps that run the Mission F flow (a dormant goal woken on a Body) with the greg CLI only | implementation | yes |
|  |  | Alfonso runs the flow on his designated body with his own enrolled founder key and accepts the closure | founder-device acceptance | no |
|  |  | Which real sensing feeds Goal Gravity may read, and on which accounts | founder authority | no |
|  |  | Credentials for those feeds | credentials | no |
| G.G6 | blocked, founder | A CI job that checks out RailScout at the pinned PR #9 revision and runs the real-organ tests, never skipping | test infrastructure | yes |
|  |  | A consumer contract: GREG names the receipt fields it reads and refuses a receipt that lacks them, instead of failing with a KeyError | implementation | yes |
|  |  | RailScout PR #9 merged into RailScout's main | founder authority | no |
| G.G7 | blocked, credential | Mission G loop through a Body against an emulated rail | integration | yes |
|  |  | The founder's Stripe sk_test_ key against Stripe's real test-mode address | credentials | no |
|  |  | A founder-authorized bounded external experiment | founder authority | no |
|  |  | Consenting buyers, real demand and external receipts | real-world evidence | no |
| H.G8 | blocked, founder | A loopback append-only sink exposed as a test external_contact capability in a sandboxed Body, under the G3 kill matrix, asserting at most one POST per signed scope | implementation | yes |
|  |  | A founder-authorized bounded live experiment (a real payment, publish or outbound message) under interruption | founder authority | no |
|  |  | The irreversible external effect itself, observed | real-world evidence | no |
| H.G9 | blocked, founder | An operator runbook of the G3 and G4 fault scenarios using the greg CLI only | implementation | yes |
|  |  | Alfonso runs the flow on his designated body with his own enrolled founder key and accepts the closure | founder-device acceptance | no |
| I.G1 | blocked, founder | The hardening code | integration | yes |
|  |  | Alfonso's enrolled key and a signed INTEGRITY_AUTHORIZE for the hardened digest | founder authority | no |
| I.G3 | blocked, external | A machine-readable threat model: assets, trust boundaries, attack classes, each mapped to the tests that exercise it and to what is out of scope | implementation | yes |
|  |  | Reproducible attack scenarios run by one command that records head revision, environment, per-node outcomes and digests | implementation | yes |
|  |  | A reviewer package with rules of engagement (sandbox body, per-test keys, no live consequence) | implementation | yes |
|  |  | Commissioning an independent external red team (who, scope, cost) | founder authority | no |
|  |  | Attack expertise outside the building agents | specialist expertise | no |
|  |  | Findings from that independent team | independent verification | no |
| I.G4 | blocked, founder | A design record comparing evidence packets with a typed exemption for GREG's command digests, prototyped and tested on top of #182 | implementation | yes |
|  |  | Ratification of #182 (I.G1) | founder authority | no |
| J.G9 | blocked, founder | A founder-signed ADOPT decision naming the retained configuration digest, never self-applied | implementation | yes |
|  |  | A canary on a fresh later split comparing the adopted configuration with the incumbent's loss | implementation | yes |
|  |  | Rollback to the recorded incumbent digest | implementation | yes |
|  |  | Alfonso's decision to adopt a real retained configuration | founder authority | no |
| J.G11 | blocked, founder | The daily engineering brief on a standing Body over real repositories | integration | yes |
|  |  | A standing Body on founder hardware | founder-device acceptance | no |
|  |  | Alfonso's signed CRITIQUE labels on at least four real briefs and his acceptance of the report | founder authority | no |
| K.G3 | blocked, founder | STOP latency measured from the authenticated action to confirmed enforcement at every execution boundary (Body loop, workers, organs) | implementation | yes |
|  |  | Pause, revoke and stop from Alfonso's enrolled phone or console on his body | founder-device acceptance | no |
| L.G2 | blocked, founder | RailScout checked out in CI at a pinned revision | test infrastructure | yes |
|  |  | The Organs trace link cites a proof over the real organs | integration | yes |
|  |  | RailScout PR #9 merged into RailScout's main | founder authority | no |

## What the analysis frees, in order of how many gaps it moves

1. **RailScout in CI and a consumer contract** (G.G6, L.G2, and the RailScout half of E.G8's integration). The real
   RailScout appraiser on PR #9 already passes GREG's real-organ tests here; no CI job runs it.
2. **A red-team reviewer package** (I.G3): threat model, a scenario runner over the existing attack map and
   Mission I nodes, and rules of engagement for an outside team.
3. **The two relabelled gaps** (A.G5, D.G10): ordinary engineering, now unblocked.
4. **The P8 adoption path** (J.G9): a founder-signed ADOPT decision, canary and rollback, built and tested with
   per-test keys. Only the real adoption stays the founder's.
5. **Stand-ins that are labelled as stand-ins**: the loopback sink for H.G8, the runtime-generated contract for
   C.G2, model-gated tests and pre-registrations for B.G1 and B.G7, STOP latency for K.G3, the per-execution
   approval mode for F.G4 (off by default), runbooks for A.G6, H.G9, F.G5 and C.G13.

## Missions M–P (directive section XIII)

Searched: every file in `docs/intent/sources/` (including the 77-section 2026-10-28 directive and the 2026-10-13
execution directive), every intent record in `docs/intent/`, `docs/FOUNDER_INTENT_LEDGER.md`,
`acceptance/directive-sections.json`, `acceptance/completion-contract.json`, `greg/path.json` and `opus-maximus/`.

- **No governing directive defines a Mission M, N, O or P.** Section 33 of the 2026-10-13 execution directive (the
  source of `acceptance/missions.json`) lists exactly Missions A–L. The 2026-10-28 directive has no lettered
  missions. No record is proposed for M–P, because no source specifies one; inventing them would invent intent.
- **What does exist beyond A–L, and where it is tracked:**

| Source | What it specifies | Tracked |
|---|---|---|
| 2026-10-13 directive, section 32 | The dependency horizon M0–M18 (founder intent and census, authority, Body, five-level Mind, organs, end-to-end mission, Genesis, composition, human/AI teamwork, business rehearsal, Goal Gravity, community feedback, fault recovery and black-start, learned routing, cognitive evolution, organizational morphogenesis, multi-venture compounding, substrate plurality, long-range expansion). "These are dependency areas, not mandatory sequential PR sizes." | **Not tracked by any acceptance record.** `greg/path.json` holds nodes N0–N10 and P0–P13 that overlap several areas; no record maps M0–M18 to them. The likeliest reading of "M–P" is this horizon (M-numbered), not further lettered missions. |
| 2026-10-13 directive, section 35 | The full-machine completion contract | `acceptance/completion-contract.json` (18 functions, 15 conditions) |
| 2026-10-28 directive, all 77 sections | Section-by-section asks | `acceptance/directive-sections.json` (272 asks) |
| 2026-10-28 directive, section 58 | Four developmental closures after VEPMC 0→1: business whole-loop, novel capability, human + AI team, infrastructure scaling | `directive-sections.json` S58.A1–S58.A5 |
| 2026-12-15 directive, section XIII | A thirteen-step whole-machine developmental exercise with deliberate interruptions, cancellation, expiry, revocation, restoration, and unaffected missions continuing | **Not yet tracked.** The directive itself is being preserved by wave-2 lane P. Mission L's nine-link trace (L1, L3) covers part of it. |

- **Proposal, not built here:** (a) a horizon map from M0–M18 to the nodes, missions, asks and contract functions
  that carry each area, so no area is silently untracked; (b) the thirteen-step exercise of section XIII as an
  acceptance record of its own once lane P has preserved the directive and its intent record exists. Both need
  only the sources above; neither needs a new mission letter.
