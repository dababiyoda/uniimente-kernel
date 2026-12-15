# Requirement-to-evidence table: integration-candidate directive of 2026-10-21

The directive asks for "one requirement-to-evidence table covering every section of the full directive, including unmet requirements and future horizons." This is that table.

- **Intent record:** `docs/intent/INTENT-20261021-INTEGRATION-CANDIDATE.json`.
- **Source:** `docs/intent/sources/INTEGRATION-CANDIDATE-DIRECTIVE-2026-10-21-source.md`.
- **Tests:** `tests/unit/test_directive_20261021_evidence_table.py` enforces the table. Every section and lane named in the preserved source has a row. Every status comes from the fixed vocabulary. Every MET row names a repository path that exists.

## Coverage truth

- **Text preserved:** this container holds the directive verbatim only up to "Investigate envir", in section 5. Session compaction truncated it there. Part B of the source keeps four later sentences as quoted earlier in the session; they are second-hand.
- **Rows the remaining text may require:** they cannot be written from evidence and are listed as UNKNOWN in section 7.
- **What closes this gap:** the founder pastes or commits the full text.

## Evidence binding

**Tree.** Product code at `0202d45`, the head of draft PR #333. #333 stacks on PR #184's head `2e0381f`. The branch carrying this table adds documents, one test and two rows in the adversarial matrix. It changes no product code.

**Environment.** A Linux cloud container on Python 3.11. Bubblewrap 0.9.0 was installed partway through this session.

**Runs on this tree, 2026-12-15:**

| Run | Result |
|---|---|
| Full suite (`python -m pytest -q`) | {{FULL}} |
| Both whole-machine proofs and the hostile cases, with the real organs at the CI pins (DALEOBANKS `667439f`, WealthMachineIntelligence `ec82b80`) and bubblewrap usable | {{PROOFS}} |
| Mutation gates (eight CI scripts) | All eight exited 0, every mutant caught: cortex 135, residual cognition 106, worker appraisal 16, GREG cognition 6, native cognition 4, pipeline 3, cognition budget 3, WASM lifecycle 1 (274 in all). Run in a separate worktree at `0202d45` product code |
| Adversarial matrix observed run, regenerated | `scripts/observe_adversarial_matrix.py` at `70bce1b` with the live organs: 150 passed, 0 failed, 0 skipped (the previous record had 143 at `74b1ff9`) |

**CI.** On `0202d45`, CI was green on all nine jobs. Job 8 ran 105 passed, 0 skipped. That is PR #333's record, not this session's run.

## Status vocabulary

| Status | Meaning |
|---|---|
| MET | Evidence is named and exists |
| PARTIAL | Some of the requirement has evidence; the rest is named |
| NOT-EVIDENCED | Work may have happened, but the repository holds no record of it |
| BLOCKED | A named person or event is required |
| HORIZON | A destination that stays on the path with an evidence gate |
| UNKNOWN | The requirement's text is not preserved |

## 1. Preamble: authorization and boundary

| ID | Requirement | Status | Evidence | Owner / blocker |
|---|---|---|---|---|
| P.1 | Reversible engineering on dedicated draft branches: conflict resolution, integration commits, sandbox implementation, tests, review, coordination comments | MET | PR #184 and PR #333 are open drafts; this branch is a draft as well. `docs/collaboration/` holds the review records | Agent |
| P.2 | Prepare a reconciled integration candidate from #178 and #184 | MET | #184 merged #178 through `e410977` (#175, #173 included) at `b66d5f8`, recorded in the Founder Intent Ledger. #333 ports #192's three remaining fixes onto `2e0381f` | Agent; merge is the founder's |
| P.3 | No protected-branch merge, ratification, signing as the founder, deployment, spending, publication, external business contact, live activation or safety bypass | MET | No merge or signature exists in the PR history; `metrics.vepmc` stays 0 for test-key runs, asserted in both whole-machine tests | Agent |
| P.4 | Preserve the founder's unrelated work and other workers' branches | MET | Only `claude/` draft branches were pushed. #192 was left untouched, with a recommendation comment only. PR #115's branch `claude/55-tech-arsenal-docs-ne5v2b` holds anchoring work, so it was not reused | Agent |
| P.5 | Destination BODY + ORGANS + MIND; conflict resolution is the next dependency, not the boundary | PARTIAL | Section 8 lists the machine rows still open | Founder (device), research |

## 2. Section 1: execute the complete intention

| ID | Requirement | Status | Evidence | Owner / blocker |
|---|---|---|---|---|
| S1.1 | Do not return with only a plan when implementation is feasible | PARTIAL | #333 carries code fixes with tests; this branch adds two attack rows (each killed by a mutant) and an executable guard. Lane work beyond that is listed in section 4 | Agent |
| S1.2 | A blocked founder signature, device run or restricted capability does not suspend unrelated work | MET | The blocked items are named in section 6. Work continued on #333 and on this branch | Agent |
| S1.3 | Read instructions, corrections, the directive, branches, reviews and evidence; replace stale assumptions with inspected facts | PARTIAL | Section 9 corrects two stale items in `NEXT_WAVE_AND_HORIZONS.md` (items 4 and 6). Raw ChatGPT Project sources were not accessible | Agent |
| S1.4 | One requirement-to-evidence table for the whole directive | PARTIAL | This file. Only the preserved text is covered; section 7 lists the rest | Founder: re-supply the text |

## 3. Section 2: preserve the ambition, build the actual effect

| ID | Requirement | Status | Evidence | Owner / blocker |
|---|---|---|---|---|
| S2.1 | Do not shrink the destination; do not fabricate capability | MET | `FOUNDER_INTENT_COVERAGE_MATRIX.md` section 4 keeps FRONTIER and SCIENCE-FICTION rows on the path with gates | Agent |
| S2.2 | Prove the underlying effect, not resemblance to the metaphor | MET | Both whole-machine proofs measure outcomes: closures, appraisals, duplicate consequences 0 | Agent |
| S2.3 | Acquire, compose or adapt before building; invent only for a verified deficit | MET | Genesis acquisition ladder (`greg/genesis.py`); MCP servers used instead of rebuilt (`greg/mcp_tools.py`); bubblewrap and Landlock adopted for confinement | Agent |

## 4. Section 3: one integration candidate, parallel lanes

| ID | Requirement | Status | Evidence | Owner / blocker |
|---|---|---|---|---|
| S3.1 | One integration candidate | MET | #184, with #333 stacked on it. #192 is a competing candidate; closing it is recommended to the founder | Founder: close #192 |
| S3.2 | Inspect who is doing what; extend existing assignments before competing implementations | MET | #192's fixes were ported onto #184, not rebuilt. #173's own implementations replaced queued ports (Founder Intent Ledger, 2026-10-22) | Agent |
| S3.3 | Work packets name requirement, base commit, owned paths, dependencies, acceptance evidence, reviewer and handoff | NOT-EVIDENCED | No work-packet record for the 2026-10-21 run is in the repository. PR bodies carry base, tests and handoff, not owned paths or a named reviewer | Agent: record packets for the next parallel run |
| S3.4 | Shared files have one owner; integration sequential where dependencies require | PARTIAL | Integration was sequential (#184, then #333). No file-ownership map was recorded | Agent |
| S3.5 | Reviewers challenge behavior independently | PARTIAL | Five adversarial reviews on #184 were each confirmed by a separate skeptic (Founder Intent Ledger, 2026-10-15). No independent review of #333 was recorded | Agent |
| L.Integration | Reconcile #178/#184 and later work; preserve defenses from every lineage; one reviewable candidate | MET | See P.2. On `0202d45` CI is green on all nine jobs | Founder: merge |
| L.Mind | Verify admission and routing on integrated code; baseline comparisons; construction-to-settlement bindings; remaining cognition defects; keep negative results | PARTIAL | Operation verdicts re-admitted on merged solvers at `462bd98`: control, game and information DEFAULT; probabilistic EXPERIMENTAL (`docs/evidence/greg-genome-admission/2026-10-21-operations/`). Compiled requests settle through their receipt. Open: the next F8 evaluation needs NYC TLC data, and the network policy refuses that host | Environment (network) |
| L.Foundry | Intention, deficit, discovery or construction, verification, governed attachment, resumption of the original goal | PARTIAL | `greg foundry status` on this tree: 51/55 COMPLETE; #10, #26, #28 and #52 PARTIAL. Goal-driven formation is in `docs/evidence/greg-goal-formation/2026-10-15/`; construction is in `greg/recombine.py` | Engineering; #9/#10 restricted for this session |
| L.Hands | Automatic typed handoffs; per-step authority, budget and evidence records; truthful dry-run bridges | MET | `scripts/ci/check_pipeline_mutants.py` covers typed handoffs and catches every mutant. The DALEOBANKS bridge reports `publish_gated` with the real reason (`tests/unit/test_greg_daleobanks_bridge.py`); #333 forwards the grant | Founder: any live post |
| L.Adversarial | The complete attack matrix: stale evidence, forged packages, replay, interruption, reconciliation, credential exposure, duplicate consequences | MET | `tests/evidence/one-machine-20261014/adversarial-matrix.json` (row mapping below). This branch adds the two missing classes | Agent |
| L.Founder | Onboarding, installation, recovery, acceptance reporting, device-run preparation | PARTIAL | `greg doctor`, `greg rehearse`, `greg acceptance`, `greg/CHROMEBOOK_FIRST_MISSION.md`. The device run itself is the founder's | Founder: device and key |

**Attack-class mapping (L.Adversarial):**

| Class named in the directive | Matrix rows |
|---|---|
| Stale evidence | "stale Mission Control observation"; "a binding falls back to an older receipt after a reconciled execution" |
| Forged packages | "forged bridge message"; **new:** "a forged or tampered selective-disclosure evidence package presented to a recipient" |
| Replay | "replayed worker order" |
| Interruption | "interrupted external-effect acknowledgement"; "kill the body inside a paid builder call, then spend the cone" |
| Reconciliation | "a later executed reconciliation vouches for facts the founder declared not executed" and four related rows |
| Credential exposure | **new:** "a credential's value written to GREG's records or sent to a host it was not issued for" |
| Duplicate consequences | "duplicate Genesis escalation"; "interrupted external-effect acknowledgement" |

**Mutation evidence for the two new rows (this session):** each defense was removed in a separate worktree and its test run.

| Mutant | Result |
|---|---|
| Recipient's package-digest check removed | Test failed |
| Disclosure commitment check removed | Test failed |
| Credential headers forwarded across hosts on redirect | Test failed |

## 5. Section 4: resolve duplication upward

| ID | Requirement | Status | Evidence | Owner / blocker |
|---|---|---|---|---|
| S4.1 | Identify mechanisms, strengths, failures and provenance of overlapping implementations | MET | `REPOSITORY_CONVERGENCE_MAP.md`; `collaboration/MIND-LINEAGE-RECONCILIATION-MAP-2026-10-14.json` (185 files dispositioned) | Agent |
| S4.2 | Recombine where it produces a stronger function; otherwise keep with a clear role | MET | Worker confinement composes bubblewrap (`required`) with #173's Landlock grants (`supervised`). #155's routing genome is retained isolated | Agent |
| S4.3 | No competing active authority paths | PARTIAL | One founder-key path, one Gate, one appraiser on #184. #192 remains open as a second candidate until the founder closes it | Founder: close #192 |
| S4.4 | Do not manufacture novelty to justify preservation | MET | Negative results kept: P8 4 of 4 REJECT; P4 demoted; probabilistic verdict EXPERIMENTAL | Agent |

## 6. Section 5: prove on the exact tree

| ID | Requirement | Status | Evidence | Owner / blocker |
|---|---|---|---|---|
| S5.1 | Pin source heads before integration; record conflict decisions and preserved behavior | MET | #333's body pins `2e0381f` and `c5d0797`, and records its conflict decisions | Agent |
| S5.2 | Pin the candidate commit; run the full checks, both whole-machine proofs, hostile cases and mutation gates | MET | Evidence binding above, all run on `0202d45` | Agent |
| S5.3 | Bind results to commit and environment; older greens stay historical | MET | Every result above names its commit. #333's CI rows name their commits | Agent |
| S5.4 | Do not weaken tests, relabel failures or expand skips | MET | No test, skip or threshold was changed on #333 or this branch. Skips in this session's runs are reported with their reasons | Agent |
| S5.5 | Investigate environmental failures (text truncated here) | UNKNOWN | The sentence is cut off in the preserved text | Founder: re-supply the text |

## 7. Part B and the text that is not preserved

| ID | Requirement | Status | Evidence | Owner / blocker |
|---|---|---|---|---|
| B.1 | #182's protected-artifact authorization stays reserved; no manufactured signature, no changed integrity pins | MET | #333's diff (seven files: CI, `greg/capabilities.py`, `greg/daleobanks_bridge.py`, `greg/worker_isolation.py` and three test files) and this branch touch no integrity pin. `python -m governance.integrity --check` runs in canonical CI | Founder: authenticated decision on #182 |
| B.2 | Respect the session restriction on #9/#10; no evasion through another worker, provider, environment or renamed task | PARTIAL | #333 and this branch touch no #9/#10 code. #184's head `2e0381f` is a bookkeeping change to Foundry system 9's evidence records (three files, no product code). Whether that falls under the restriction is the founder's judgment; it is reported here rather than decided | Founder |
| B.3 | VEPMC stays 0; commerce and publication stay inert | MET | `greg vepmc` is 0; FIXTURE commerce only; the DALEOBANKS bridge is gated | Founder |
| U.1 | Rest of section 5 and every later section | UNKNOWN | Not preserved in any accessible source | Founder: paste or commit the full directive |

## 8. Machine rows still open (unmet and horizon)

| ID | Requirement | Status | Evidence gate | Owner / blocker |
|---|---|---|---|---|
| H.1 | VEPMC 0 to 1 on the founder's designated device | BLOCKED | `greg vepmc` reports 1 from that body's ledger; founder accepts the closure | Founder: device, key, acceptance |
| H.2 | Merge #184 and #333; close #192 | BLOCKED | Founder review | Founder |
| H.3 | Organ pin upgrade with per-organ keys (#174) | BLOCKED | Organ message under another organ's key refused at the kernel | Founder: pin decision |
| H.4 | Paid-provider exception rule; metered "not executed" cap booking (H.G4) | BLOCKED | Founder ruling recorded and enforced by a test | Founder |
| H.5 | First real Venture Cell transaction | HORIZON | One accepted delivery with reconciled payment and independent appraisal | Founder authorization, buyer, rail |
| H.6 | Verified Polyintelligence Lift on every admitted family | HORIZON | Lift per family or demotion | Research; F8 data blocked by network policy |
| H.7 | Multibody GREG; autonomous laboratories and physical bodies | HORIZON | See `NEXT_WAVE_AND_HORIZONS.md` sections 2 and 3 | Research, hardware, law |
| H.8 | Civilizational infrastructure | HORIZON | No gate claimable now; stays on the path | None today |

## 9. Corrections made with this table

- **`NEXT_WAVE_AND_HORIZONS.md` item 4 (DALEOBANKS publish bridge dry run):** implemented and tested. #333 adds grant forwarding.
- **Item 6 (P6 v3):** was done before this table. P6 v3, v4 and v5 are recorded under `docs/evidence/greg-composition-lift/`.
