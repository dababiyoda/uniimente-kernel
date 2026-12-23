# Founder Intent Coverage Matrix

Deliverable B. Each active intention maps to the module that serves it, the code path, the strongest proof tier reached on this branch, what is still missing, the owner, the blocker and the next test that could falsify the claim. Proof tiers, weakest to strongest: CLAIMED (prose only), UNIT (unit tests), INTEGRATION (multi-module or multi-process tests), SANDBOX-WHOLE-MACHINE (one supervised body crossing Body, Mind, Hands, Genesis, two organs and the Gate), FOUNDER-DEVICE (VEPMC), EXTERNAL (an outside party accepted a real outcome). No row on this branch reaches FOUNDER-DEVICE or EXTERNAL.

## 1. Active intentions

| Intent | Canonical module and code path | Proof tier | Missing behavior | Owner | Blocker | Next falsification test |
|---|---|---|---|---|---|---|
| Full-machine completion boundary, BODY + ORGANS + MIND (`INTENT-20261001-FULL-MACHINE-COMPLETION`) | `greg/body.py` loop over `greg/missions.py`, `greg/cognition/`, `greg/genesis.py`, `greg/organs.py`, `greg/workers.py` | SANDBOX-WHOLE-MACHINE twice: the ten-step proof (required confinement) and #178's one-mission test (supervised confinement) | The same chain on a founder-designated device with Alfonso's key | Alfonso; Kernel maintainers | Founder device and key | Run `tests/integration/test_one_machine_ten_steps.py` from a clean clone on the designated device; it must pass with the founder's key |
| Effect, not metaphor (`INTENT-0030`) | Applied in every design record; morphogenesis is `greg/genesis.py`, not a cell simulation | UNIT and INTEGRATION for the mechanisms; the doctrine itself is not testable code | None at the doctrine level | All contributors | None | A PR that adds a literal biological runtime without beating a simpler baseline must be refused in review |
| Build the real product (`INTENT-2026-09-26-REAL-PRODUCT-METABOLISM`) | This branch's product deltas: worker confinement setting, standing reconciliation, Goal Gravity merged with #178's ordering | INTEGRATION | Founder use | Alfonso | Founder use | The founder runs one mission end to end on the console without editing JSON |
| Spider-Web compounding (`INTENT-2026-09-25-SPIDER-WEB-COMPOUNDING`) | `greg/capabilities.py` registration rule; `greg/routing.py` learned routing; `greg/improvement.py` | UNIT; the ten-step proof step 10 shows one founder correction changing a later decision | Compounding across real missions | Alfonso | Real missions | A capability that declares no control point must still be refused at registration (`tests/unit/test_greg_spiderweb.py`) |
| Egregore ecology, shutdown always wins (`INTENT-2026-09-25-EGREGORE-ECOLOGY`) | `greg/body.py` STOP path (mid-tick STOP ingest, `_stop_now`), `greg/lightcone.py` | INTEGRATION; signed STOP in the ten-step proof | None for STOP | Alfonso | None | A signed STOP delivered while a worker runs must stop it within one poll and record no completed action |
| First body and persistent product (`INTENT-2026-09-22-FIRST-BODY`; Chromebook correction 2026-09-26) | `greg/service.py` (supervisord, systemd user service), `greg/doctor.py` Chromebook probe | INTEGRATION under supervisord in a container | Real Chromebook run, reboot survival | Alfonso | Hardware in hand, founder action | `greg doctor` on the Chromebook reports `ready_for_linux_service`, then a reboot keeps the mission |
| Foundry 55 numbered systems (`INTENT-2026-09-27-FOUNDRY-55`) | `foundry/completion.yaml`, `foundry/systems/` | Mixed; partial items #9, #10, #26, #28, #52 as reported on #173 | Item-level completion evidence for every partial item | Alfonso | Engineering time | `foundry/completion.yaml` must never list an item COMPLETE without a test path that exists and passes |
| Asks with evidence, no manipulation (`INTENT-2026-09-30-MASTER-BUILD-DIRECTIVE` section 60) | `greg/asks.py` | UNIT | None | Alfonso | None | An ask without alternatives, costs or uncertainty must be refused by `asks.py` |
| Developmental inheritance (`INTENT-2026-09-30-DEVELOPMENTAL-INHERITANCE`) | `greg/path.json`, `greg/path.py` | UNIT (`tests/unit/test_developmental_inheritance.py`) | None | Alfonso | None | Removing a lineage node without a placement must fail the inheritance test |
| Polyintelligence Mind and Verified Polyintelligence Lift (`INTENT-20261001-greg-seed-genome`, `INTENT-20261007-*`) | `greg/cognition/` Competency Compiler, genomes, settlement | UNIT and frozen evaluations; VPL 3 of 4 families | Lift on a new natural family (P6 v3) | Alfonso; Mind maintainers | Engineering time | P6 v3 on a fresh natural family must show lift net of cost, or VPL stays where it is |
| RECOMBINE: Genesis constructs new capabilities (`INTENT-20261013-FRONTIER-LEAP-RECOMBINE`) | `greg/recombine.py`, `greg/genesis.py` construction rung | SANDBOX-WHOLE-MACHINE (#178 stage 3: `assignment.staffing` constructed over `graph.max_flow`) | Construction for a non-reduction function | Alfonso | Research | A construction whose engine lies must be quarantined and re-formed (existing test) |
| Goal Gravity (`INTENT-20261013-GOAL-GRAVITY`) | `egregore/gravity.py` loop bound to the body by `greg/goal_gravity.py` (#175); mission ordering by `greg/gravity.py` `select` (#178) | UNIT and INTEGRATION (128 tests on this branch) | Founder-signed goals in real use | Alfonso | Founder use | A forged unsigned goal record must never be admitted (`test_greg_goal_gravity_authority.py`) |
| One-machine corrective directive A-H (2026-10-14) | See section 2 | See section 2 | See section 2 | Alfonso | See section 2 | See section 2 |
| FABLE 5.1 OPUS MAXIMUS (`INTENT-20261014-FABLE-OPUS-MAXIMUS`) | This branch | INTEGRATION and SANDBOX-WHOLE-MACHINE | Founder review and merge decision | Alfonso | Founder decision | Section 12 of the prompt: the ten steps rerun from a clean setup |
| VEPMC (`greg/metrics.py`) | `metrics.vepmc` | Computed 0 | A founder-device closure | Alfonso | Device, key, acceptance | `metrics.vepmc` must stay 0 for any run signed with a test key (asserted in both whole-machine tests) |

## 2. The 2026-10-14 directive's eight capability areas

| Area | Where it runs | Proof tier | What is missing |
|---|---|---|---|
| A. Persistent self-directed goal pursuit | Missions survive restarts (`greg/missions.py` fold from the ledger); Goal Gravity goals; night shift and morning tribunal (`greg/tribunal.py`) | SANDBOX-WHOLE-MACHINE | Long unattended runs on the founder body |
| B. Polyintelligence | `greg/cognition/`; CP-SAT with a Z3 certificate in the ten-step proof | INTEGRATION | Human experts as routed workers; multi-model disagreement on real models |
| C. Real Hands | Filesystem, git, CLI workers, `browser.render` behind the relay | INTEGRATION | Visual desktop control; remote execution; physical bodies |
| D. Functional morphogenesis | Genesis and RECOMBINE | SANDBOX-WHOLE-MACHINE | Builder route against real paid workers (not authorized) |
| E. Economic and institutional organs | `organ.exchange`, `venture.assess`, FIXTURE venture rehearsal | INTEGRATION with real organ code | A real buyer, real settlement |
| F. Community and institutional feedback | Untrusted data plane (`greg/dataplane.py`); community pages behind the owner gate | UNIT | Real community input |
| G. Resilience and regeneration | Reconciliation, standing reconciliation, governed half-open recovery, STOP | SANDBOX-WHOLE-MACHINE | Backup and secure migration rehearsed on the founder body |
| H. Long-horizon expansion | Interfaces only (capability genomes, node enrollment) | CLAIMED | Everything in section 4 marked FRONTIER or SCIENCE-FICTION |

## 3. Golden 5 and Maturity Gates

The Golden 5 are evaluated per mission on this branch, as domain evaluations and not a second Kernel:

| Control | What answers it on this branch | Status |
|---|---|---|
| Performance | Mission checks close; the appraiser re-derives them | Met in sandbox |
| Money | Signed budgets, booked spend, the signed cap on unknown spend | Met in sandbox; no real money |
| Floor | Gate refusals, protected surfaces, confinement setting, confined egress | Met in sandbox |
| Proof | Separate-process appraiser; #178's independent verifier | Met in sandbox |
| Future | Held-out learning, Genesis repair, reproducible clean-setup proofs | Met in sandbox |

The master prompt names "Maturity Gates A-H" without defining them. The founder's 2026-10-14 directive, section 15 ("Institutional maturity and graduation"), lists eight gates numbered 1 to 8. This matrix maps A-H to those eight in order. **That mapping is an inference, not a founder statement.** The directive's rule governs: "Do not represent an incomplete gate as cleared. No agent may graduate itself into higher consequential autonomy."

| Gate | Directive wording | Evidence on this branch | Cleared? |
|---|---|---|---|
| A | Authority continuity | One founder key path, device delegation, key rotation, STOP; tested | No: needs founder-device proof and succession |
| B | Epistemic integrity | Typed receipts, separate-process appraisal, negative results kept | No: needs external verification |
| C | Workload and supply-chain trust | Worker envelope, confinement setting, protected surfaces, SHA-pinned dependencies where pinned; organ pin unhashed | No |
| D | Incident response and operational continuity | Reconciliation, recovery, STOP, supervisord | No: no rehearsed incident on the founder body |
| E | Participant and data rights | Untrusted data plane, consent rules in DALEOBANKS | No: no real participants |
| F | Legal and economic accountability | Founder as legal principal; FIXTURE commerce only | No |
| G | Goal and portfolio governance | Signed missions and goals, Goal Gravity narrowing controls | No: not in real use |
| H | Human and physical institutional integration | None | No |

## 4. Horizon ledger

| Capability | Label | Missing dependency | Falsifiable milestone |
|---|---|---|---|
| One supervised body running Body, Mind, Hands, Genesis, two organs and the Gate | BUILDABLE (done in sandbox) | Founder device | VEPMC 0 to 1 |
| Standing reconciliation of consequence-inert interruptions | BUILDABLE (done) | None | Ten-step 7b with the opt-in asks no founder question and completes once |
| Per-organ keys in the organs | BUILDABLE | Founder pin decision | Organ messages verify only under their own organ key |
| A first real Venture Cell transaction | EXPERIMENTAL | Buyer, payment rail, founder authorization | One accepted delivery with a reconciled payment |
| Verified Polyintelligence Lift on every admitted family | EXPERIMENTAL | Research | P6 v3 lift on a new natural family |
| Multibody GREG across several founder-owned devices | FRONTIER | Node enrollment in real use, network trust | Two enrolled nodes complete one mission with one ledger |
| Autonomous laboratories, robotics, physical bodies | FRONTIER | Hardware, safety cases, law | A bounded physical action through the Gate with an independent witness |
| Civilizational scientific and economic infrastructure | SCIENCE-FICTION for now | Decades of verified outcomes | None claimable today |
| Immortal operation, conscious life, metaphysical access | SCIENCE-FICTION | Not engineering claims | Never claimed |

## 5. Refresh on the joined tree (#196, 2026-10-22)

Sections 1-4 describe #178's branch on 2026-10-15 and are kept as written. This section re-states rows for the
integration candidate `claude/greg-full-machine-completion-whgiee`, which joins #192, #195, #194, Track B
(#180-#189), #179 and #158. Organs are pinned at DALEOBANKS `667439f` and WealthMachine `ec82b80`. Every tier names
the command that shows it on this tree. No row reaches FOUNDER-DEVICE or EXTERNAL. VEPMC is 0.

| Intent / requirement | Path on this tree | Tier | Remaining deficit | Owner, dependency | Acceptance test | Next action |
|---|---|---|---|---|---|---|
| Whole machine on one tree (`INTENT-20261001-FULL-MACHINE-COMPLETION`) | `greg/body.py` over missions, cognition, Genesis, organs, workers | SANDBOX-WHOLE-MACHINE: Canonical CI all 9 jobs success on `78da0332` (#168 joined) | founder device | Alfonso for the device | `tests/integration/test_one_machine_ten_steps.py`, `test_one_machine.py` (job 8) | device run |
| 15-step loop (directive 2026-10-22 §7) | one mission, `tests/integration/test_one_mission_fifteen_steps.py` (episode L in `LOOP-15-MAP-2026-10-22.md`) | SANDBOX-WHOLE-MACHINE (real organs, bubblewrap; CI job 8) | the test's `GAPS`: the intake is a local drop (live on the running body since `greg intake`), organs do not carry the figures into WealthMachine's assessment, the changed decision is a kept capability, synthetic work | integration owner | that test | organ consumption of the figures themselves; an outside feed through a connector |
| Learning from failures (#183/#189) | `greg/missions.py` `mission.unmet`, `greg/appraisal.py` VERIFIED_UNMET, `greg/cognition/settlement.py` | INTEGRATION (`test_greg_failure_closure.py`) | antifragility NO_GAIN four times, the last v3b; v3 (#202, frozen `4229fe1b` on `9e12b9a6`, run once) had a 20-d cell of 11-6 discordant, p 0.17 against p < 0.05, and every arm equal to PRE at 66/100; its objective split is post hoc | `session_01GRT2jX7cQXwvMkn64ZgvLk` | v3b (`533020e4`, frozen `07b9f128`): **NO_GAIN** by the frozen rule; B1 (best of 4 incumbent runs) beats every learned arm | line closed as pre-registered; the mechanism stays off by default |
| Constructed capabilities learn from outcomes (recombination: Track B settlement × #195 constructions) | `settlement._constructed`, `_constructed_outcome` | INTEGRATION (`tests/unit/test_greg_construction_settlement.py`; 2 mutants caught); world settlement from realized objectives (`4c7a3a97`, `tests/unit/test_greg_construction_realization.py`: 10 synthetic realizations reorder a compile, ablation holds) | no real realized outcome exists yet (no plan executed in the world; VEPMC 0) | Alfonso (real outcomes), integration owner | >= 10 real realizations on two competing fits change `_settled_preference` | report realized results of the first real portfolio or staffing decision with `greg realize` |
| Portfolio decisions under prerequisites and a cap (#187/#188/#191/#195) | `greg/recombine.py` `selection.closure`, `selection.budgeted`; plain-words route `greg/planner.py` | INTEGRATION; frozen baselines (greedy wrong in 38% / 11.9%) | founder-attached engine and construction in real use | Alfonso (attach) | `test_greg_portfolio_words.py`, `test_greg_budgeted_selection.py` | founder runs one plain-words portfolio question |
| Verified Polyintelligence Lift (`INTENT-20261007-VERIFIED-POLYINTELLIGENCE-LIFT`) | compiler recipe routing, `compiler.recipe_stale` | **live VPL 3 on this tree**: P6 joined v1 (frozen `8d81f342`, seeds 4640-4902) F1, F2R and F4 lift, F3 NO_LIFT; record §26 | natural-family recipes F5-F8 still bind changed code | integration owner | re-measure F5-F8 on the joined code; this needs fresh natural data | pre-register before data is drawn |
| Operation verdicts control/game/information/probabilistic | evidence index plus code binding | **DEFAULT / DEFAULT / DEFAULT / NICHE_CAPABILITY** on the joined code (re-admission frozen `3520efe6`, seeds 5920-5949, runtime dispatch recorded); record §26 | probabilistic reads differently in two runs (EXPERIMENTAL, then NICHE) | integration owner | none until the code changes; a third probabilistic run would settle it | pre-register before seeds are drawn |
| Restore from backup (#186) | `greg/recovery.py`; restore held on every reader of mission truth | INTEGRATION (`test_greg_restore*.py`, `test_greg_restore_fold.py`) | never on the founder device | Alfonso | seed restore on the Chromebook | device run |
| Founder-device acceptance names its code | `greg/acceptance.py` `code`, `code_identified`; runbook saves the report | INTEGRATION in a container (24 passed) | not run on the Chromebook | Alfonso | `docs/collaboration/FOUNDER-ACTIONS-2026-10-22.md` §1 | device run |
| Professional parallel team (`INTENT-20261021-PROFESSIONAL-PARALLEL-TEAM`) | AGENTS.md, START_HERE, board #96, the collaboration-receipt workflow | two real cloud sessions (#197: 0 duplicate edits); three external sessions claimed on #96 on 2026-10-22 | advisory claims only, no atomic exclusion | Alfonso adopts | a fresh session finds the board and claims without reconstruction | keep claims on #96 |
| Open-source license qualification before attach | claimed by `session_013k41DnwrjzpXL33r3j9BgB` | CLAIMED | its PR | that session | its fail-before tests | review its draft PR |
| Local-model comparisons | harnesses exist; network policy denies huggingface.co and ollama.com | NOT_RUN | network allowance | Alfonso (D4) | the model arms of the frozen suites | allow the hosts |
| #182 protected Gate changes | untouched | BLOCKED | founder signature | Alfonso (D1) | signature verifies | sign or reject |

## 6. The 2026-12-23 directive, on the line at `ae86c96b`

The directive itself is private; each row says in our words what should be observable. "Asks" counts are
`python -m acceptance directive` on this tree for the matching sections of the 2026-10-28 directive (83 of 272 met over all 77
sections, no test run). Highest tier anywhere: SANDBOX-WHOLE-MACHINE. FOUNDER-DEVICE and EXTERNAL: none. VEPMC: 0.
"The trial" is the mission closure trial of 2026-12-23. It ran on the older commit `7342c18f` and has not been repeated on this tree; its sentences are only checked to still start here
(`tests/unit/test_greg_wordgate.py`).

| What should be observable | Owner on this tree | Shown so far | What is missing | Next action, and what would falsify it |
|---|---|---|---|---|
| One persistent body that survives interruption without repeating an effect | `greg/body.py`, `greg/missions.py` | 80 of 80 missions closed across 40 scheduled `kill -9` (8 more ended a block) and 90 boots; no false closure ([trial](../evidence/mission-closure-rate/2026-12-23-v1/README.md)). Asks of section 29: 1 of 5 | The founder's device, a real reboot, weeks of running | Device run. Falsified by one duplicate effect or false closure in the ledger |
| STOP and revocation hold on every path | `greg/body.py`, `policy/consequence_gate.py` | In the same trial 2 forged and 2 revoked-device commands were refused and 2 missions waited out a STOP | Both holes found by review (AI agents this session started) are closed on the line since today: workers that outlive STOP (#532) and a local STOP when the runtime cannot start (#535). #551 goes further on what a worker leaves running | Run the trial's STOP missions again on this line, with a coding worker in flight. Falsified by an effect after STOP |
| Credentials reach only their own target | `greg/authority.py`, `greg/egress.py` | Section 33: 0 of 3 asks met | #520 and #521 are on the line since today, not yet counted by the ledger; #512 (one founder-approved login) is a reviewed draft | Record the two in the acceptance ledger; close #512's findings. Falsified by a key reaching a target it was not given for |
| He says what he wants in ordinary words | `greg/planner.py`, `greg/wordgate.py` | The line without a model: 16 of 96 ordinary requests understood, 11 of 144 became another mission. A free local model that rewrites them failed its rules on [set 2](../evidence/mission-closure-rate/2026-12-23-words-2/README.md) (20 of 48, 24 needed) and [set 3](../evidence/mission-closure-rate/2026-12-23-words-3/README.md) (45 of 96, 48 needed; half its readings wrong) and is withdrawn. A gate now stops missions that drop part of a request: on [set 4](../evidence/mission-closure-rate/2026-12-23-words-4/README.md), 0 of 144 became another mission against 12 on the line, and 14 of the 16 the line gets right now take one more reply, 2 have to be written again. The gate was then repaired after two more reviews, so the code on this tree has no blind result of its own. Every request and every review here is by AI agents this session started | Understanding itself: most ordinary requests still find no route | A way to read them that is right more often than half; then the founder's own requests on his device. Falsified by the rules in [`PROTOCOL.md`](../../acceptance/closure_trial/PROTOCOL.md) |
| A Mind that beats a single model | `greg/cognition/` | Lift over the strongest single solver on 3 of 4 synthetic families, and on 3 of 5 natural ones; the last natural family (F9, #383) showed none. None beat the strongest method a practitioner would use, and none was compared with a language model alone | Lift over the practitioner's method on natural work, net of cost | #553's frozen evaluations. Falsified by no lift against the same model alone |
| Memory of causes changes later work | `greg/cognition/settlement.py`, `greg/outcome_records.py` | Integration tests | A second related mission done better than the first: not shown | Paired missions with learning on and off, frozen first |
| Missing capability is found, tested, attached, repaired, retired | `greg/genesis.py`, `greg/recombine.py` | Read-only capabilities acquired and attached inside the trial. Section 22: 1 of 4 | Genesis takes minutes; a non-reduction construction; hostile-candidate coverage | #522 and #525 are on the line since today. Next: a construction that is not a reduction, and hostile candidates |
| Several agents beat one | `greg/teams.py`, `foundry/systems/teams` | The one coordination trial is **0 of 1** and stands (from the directive; no record of it was found in the repository). Section 39: 0 of 3 | A valid new trial | A new frozen trial against one worker and a fixed workflow |
| The body notices and corrects its own decline | `greg/resilience.py`, `greg/bottlenecks.py` | Projections from the ledger. Section 47: 2 of 5 | Acting on them; replacement hardware | Restore on a second machine |
| A goal is pursued for years | `greg/goal_gravity.py` | Integration tests. Section 19: 2 of 4 | A goal the founder signed and uses | First signed goal on his device |
| DALEOBANKS, WealthMachine and RailScout work one mission | `greg/ventures.py`, `greg/organ_exchange.py` | One mission through all three passed 5 runs of 5 in a container with test keys, at `7342c18f` with RAILSCOUT #9, and fails without it ([#554](https://github.com/dababiyoda/uniimente-kernel/issues/554)) | Organ pull requests on their own `main`; one key per organ | RAILSCOUT #9, then WealthMachine #44 with DALEOBANKS #96 |
| The first Venture Cell, IVIO-NEMT | none | No code found in the 14 repositories this session could read. **Recorded as retired on 2026-09-13** (issue #103, [body decision](../collaboration/GREG-BODY-DECISION-2026-09-25.md)), and the 2026-11-11 directive says a mention does not bring it back. The 2026-12-23 directive puts it first | His ruling; then buyer, rules, data, proof standard | Founder says whether it is active again and, if so, where its material is |
| Proof, eligibility, routing, settlement | `greg/market_settlement.py`, `greg/venture_books.py` | Fixtures. No money moves | A buyer, a verifier, a real delivery | Not authorized in the developmental period |
| A personal institution that asks little of him | `greg/asks.py`, `greg/briefs.py`, `greg/console.py` | 2.24 founder acts for each mission in the trial, his signature included, all scripted | His own count | Device run |
| One measure of the whole | `acceptance/closure_trial/` (missions closed), `greg/metrics.py` (VEPMC) | The first for sandbox work, the second for real work; neither feeds the other | A founder-device value for either | Any use of the sandbox rate as an outcome falsifies this row |
| About six months of development under him | `constitution/`, Body Zero off | Nothing deployed; no real key, money or public act | His graduation decision | His alone |
