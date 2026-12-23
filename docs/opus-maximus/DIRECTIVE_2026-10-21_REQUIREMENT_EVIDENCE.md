# Requirement-to-evidence table: integration-candidate directive of 2026-10-21

The directive asks for "one requirement-to-evidence table covering every section of the full directive, including unmet requirements and future horizons." This is that table, for the live integration line (draft PR #196).

- **Intent record:** `docs/intent/INTENT-20261021-INTEGRATION-CANDIDATE.json`.
- **Source:** `docs/intent/sources/INTEGRATION-CANDIDATE-DIRECTIVE-2026-10-21-source.md`.
- **Check:** `tests/unit/test_directive_20261021_evidence_table.py`. It fails if a section, lane or named attack class loses its row, a status leaves the vocabulary, or a cited path does not exist.
- **Finer detail:** the open items behind the PARTIAL rows are tracked in `acceptance/missions.json` and `acceptance/directive-sections.json`. This table points to them and does not copy them.

## Coverage truth

- **Text preserved:** the source holds the directive verbatim only up to "Investigate envir", in section 5. Session compaction cut it there. Four later sentences survive as quotations and are second-hand.
- **What may be missing:** any requirement in the lost text. It is listed as UNKNOWN in section 7.
- **What closes the gap:** the founder pastes or commits the full text.

## Evidence binding

**Tree:** product code at `4227a8ac`, #196's head on 2026-12-23. The branch that carries this table adds records, two adversarial-matrix rows and one test. It changes no product code.
**Since then:** #504 and this table were merged into #196 at `321f3aac` on 2026-12-23, so every row that calls #504 a draft describes `4227a8ac`. The bridge that failed job 11 was repaired by `13a08b2c`. Results stay bound to the commit they name.

| Run | Whose | Result |
|---|---|---|
| Canonical CI on `4227a8ac` | CI | Every job green except job 11 (browser tests) |
| Job 11 on `4227a8ac` | CI, reproduced by this session | Fails. The test's stand-in DALEOBANKS ledger has no `record()`, which the bridge calls. The repair is claimed on #96 (comment 7995215696) |
| Full suite with the real organs | #196's receipt, not re-run here | 12,380 passed, 60 skipped, 9 expected failures, 0 failed |
| Adversarial matrix, every row, with the real organs at CI's pins | This session | 150 passed, 0 failed, 0 skipped at `6d0ab1f4`. The record it replaces was from `74b1ff9`. A first attempt failed 2 cases because an organ environment still held an older boundary package; the pinned one was installed and every row run again |
| #184's regression tests that #196 lacks by name (59), on `4227a8ac` | This session | Several fail on behaviour. Draft #504 combines the seven open PRs that fix them |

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
| P.1 | Reversible engineering on dedicated draft branches | MET | #196, #504 and the PRs stacked on #196 are drafts | Agent |
| P.2 | Prepare a reconciled integration candidate from #178 and #184 | PARTIAL | #196 contains #178 and most of #184 (`docs/collaboration/INTEGRATION-178-184-HANDOFF-2026-10-21.md`, `docs/collaboration/INTEGRATION-196-HANDOFF-2026-10-22.md`). #184's later review fixes are not in it yet; draft #504 carries them | Integrator: take #504 or its seven sources |
| P.3 | No protected-branch merge, ratification, signing as the founder, deployment, spending, publication, external contact, live activation or safety bypass | MET | No such act is recorded; VEPMC stays 0 | Agent |
| P.4 | Preserve the founder's unrelated work and other workers' branches | MET | #504 merges its seven source branches without changing them | Agent |
| P.5 | Destination BODY + ORGANS + MIND; conflict resolution is the next dependency, not the boundary | PARTIAL | Section 8 lists what is still open | Section 8 |

## 2. Section 1: execute the complete intention

| ID | Requirement | Status | Evidence | Owner / blocker |
|---|---|---|---|---|
| S1.1 | Do not return with only a plan when implementation is feasible | PARTIAL | Built and tested work is on #196. For the founder's later master directive (2026-10-28), `python -m acceptance check` on `4227a8ac` reports 83 of 272 asks met, 124 open asks that building can still close, and "prompt completely built: NO" (`acceptance/directive-sections.json`) | Sessions named on #96 |
| S1.2 | A blocked signature, device run or restricted capability does not suspend unrelated work | MET | `docs/collaboration/BLOCKED-GAP-INVENTORY-2026-12-15.md` splits each blocked gap into its buildable and blocked parts | Agent |
| S1.3 | Read instructions, branches, reviews and evidence; replace stale assumptions with inspected facts | PARTIAL | `docs/collaboration/INTAKE-AUDIT-2026-10-22.md` compares every open PR head with the line. Raw ChatGPT Project sources are not accessible | Agent |
| S1.4 | One requirement-to-evidence table for the whole directive | PARTIAL | This file covers the preserved text only | Founder: re-supply the text |

## 3. Section 2: preserve the ambition, build the actual effect

| ID | Requirement | Status | Evidence | Owner / blocker |
|---|---|---|---|---|
| S2.1 | Do not shrink the destination; do not fabricate capability | MET | `greg/path.json` keeps the later horizons with their evidence gates; `docs/opus-maximus/FOUNDER_INTENT_COVERAGE_MATRIX.md` keeps the frontier rows | Agent |
| S2.2 | Prove the underlying effect, not resemblance to the metaphor | MET | `tests/integration/test_one_mission_fifteen_steps.py` measures one mission's outcomes across the machine; `acceptance/missions.json` binds each claim to a test and a tier | Agent |
| S2.3 | Acquire, compose or adapt before building; invent only for a verified deficit | MET | Genesis tries existing, composed and installed software before it builds (`greg/genesis.py`) | Agent |

## 4. Section 3: one integration candidate, parallel lanes

| ID | Requirement | Status | Evidence | Owner / blocker |
|---|---|---|---|---|
| S3.1 | One integration candidate | PARTIAL | #196 is the active line. #184, #192 and #333 are still open beside it | Founder: close or merge the older candidates |
| S3.2 | Inspect who is doing what; extend existing assignments before competing implementations | MET | Claims are posted on #96 before edits (`docs/collaboration/START_HERE.md`). #504 merges the existing ports instead of rewriting them | Agent |
| S3.3 | Work packets name requirement, base, owned paths, dependencies, acceptance evidence, reviewer and handoff | PARTIAL | Each PR's receipt records all of these except dependencies (`docs/collaboration/RECEIPT.md`), and CI checks its shape | Agent |
| S3.4 | Shared files have one owner; integration sequential where dependencies require | MET | One named integrator takes changes into #196 in order; stacked PRs declare their base | Integrator |
| S3.5 | Reviewers challenge behavior independently | PARTIAL | Reviews by other sessions are recorded on #196's intake. Many open PRs, #504 included, still read "review pending" | Reviewers |
| L.Integration | Reconcile #178, #184 and later work; preserve defenses from every lineage; one reviewable candidate | PARTIAL | See P.2 and S3.1 | Integrator; founder for the merge |
| L.Mind | Verify admission and routing on the integrated code; baselines; construction-to-settlement bindings; remaining cognition defects; keep negative results | PARTIAL | Admission and joined-code re-measurements are in `docs/evidence/greg-genome-admission/` and `docs/evidence/greg-composition-lift/`, negatives kept. Open: natural families F5 to F8 are not re-measured on the joined code, and model baselines have not run | Environment (network policy) for models and data |
| L.Foundry | Intention, deficit, discovery or construction, verification, governed attachment, resumption of the original goal | PARTIAL | `greg foundry status`: 51 of 55 complete; #10, #26, #28 and #52 are partial (`foundry/completion.yaml`) | #10 restricted; #26 and #28 need the founder's device |
| L.Hands | Automatic typed handoffs; per-step authority, budget and evidence records; truthful dry-run bridges | PARTIAL | `greg/pipeline.py`, `greg/daleobanks_bridge.py` and their tests. Open: no multi-worker run with a real frontier worker (`acceptance/missions.json`) | Founder: provider credentials |
| L.Adversarial | The complete attack matrix: stale evidence, forged packages, replay, interruption, reconciliation, credential exposure, duplicate consequences | PARTIAL | Every named class has observed rows in `tests/evidence/one-machine-20261014/adversarial-matrix.json` (mapping below). Open: the reconciliation defects #504 fixes, and no outside red team has attacked the machine | Integrator (#504); founder for an outside red team |
| L.Founder | Onboarding, installation, recovery, acceptance reporting, device-run preparation | PARTIAL | `greg/chromebook/install.sh`, `greg/CHROMEBOOK_FIRST_MISSION.md` and `greg acceptance`. The device run itself is the founder's | Founder: device and key |

**Attack-class mapping (L.Adversarial):**

| Class named in the directive | Matrix rows |
|---|---|
| Stale evidence | "stale Mission Control observation"; "a binding falls back to an older receipt after a reconciled execution" |
| Forged packages | "forged bridge message"; **new:** "a forged or tampered selective-disclosure evidence package presented to a recipient" |
| Replay | "replayed worker order" |
| Interruption | "interrupted external-effect acknowledgement"; "kill the body inside a paid builder call, then spend the cone" |
| Reconciliation | "a later executed reconciliation vouches for facts the founder declared not executed" |
| Credential exposure | **new:** "a credential's value written to GREG's records or sent to a host it was not issued for" |
| Duplicate consequences | "duplicate Genesis escalation"; "interrupted external-effect acknowledgement" |

**Do the new rows' tests catch a removed defense?** Three defenses were removed one at a time on `0202d45` (2026-12-15), and the matching test failed each time: the package-digest check, the disclosure commitment check, and stripping credentials on a redirect to another host. The other credential tests were not checked this way.

## 5. Section 4: resolve duplication upward

| ID | Requirement | Status | Evidence | Owner / blocker |
|---|---|---|---|---|
| S4.1 | Identify mechanisms, strengths, failures and provenance of overlapping implementations | MET | `docs/opus-maximus/REPOSITORY_CONVERGENCE_MAP.md`; `docs/collaboration/INTAKE-AUDIT-2026-10-22.md` | Agent |
| S4.2 | Recombine where it produces a stronger function; otherwise keep with a clear role | MET | Settled constructions now reorder later compiles, recorded in `docs/collaboration/INTEGRATION-196-HANDOFF-2026-10-22.md` | Agent |
| S4.3 | No competing active authority paths | PARTIAL | CI job 3 checks for one authority in the tree. The older open candidates (#184, #192, #333) remain | Founder: close or merge them |
| S4.4 | Do not manufacture novelty to justify preservation | MET | Negative results are kept, for example the protected-evolution rejections under `docs/evidence/greg-protected-evolution/` | Agent |

## 6. Section 5: prove on the exact tree

| ID | Requirement | Status | Evidence | Owner / blocker |
|---|---|---|---|---|
| S5.1 | Pin source heads before integration; record conflict decisions and preserved behavior | MET | `docs/collaboration/INTEGRATION-196-HANDOFF-2026-10-22.md` | Integrator |
| S5.2 | Pin the candidate commit; run the full checks, whole-machine proofs, hostile cases and mutation gates | PARTIAL | See "Evidence binding". Job 11 is red on `4227a8ac` | Claimed on #96 |
| S5.3 | Bind results to commit and environment; older greens stay historical | MET | Each result above names its commit and who ran it. The matrix's earlier observed run was from `74b1ff9`; it is now from this tree | Agent |
| S5.4 | Do not weaken tests, relabel failures or expand skips | MET | This branch changes no existing test or skip. Job 11 is reported as failing | Agent |
| S5.5 | Investigate environmental failures (text truncated here) | UNKNOWN | The sentence is cut off in the preserved text | Founder: re-supply the text |

## 7. Part B and the text that is not preserved

| ID | Requirement | Status | Evidence | Owner / blocker |
|---|---|---|---|---|
| B.1 | #182's protected-artifact authorization stays reserved; no manufactured signature, no changed integrity pins | MET | #182 is open and untouched. `governance/integrity` is checked in CI job 3 | Founder: authenticated decision on #182 |
| B.2 | Respect the session restriction on #9/#10; no evasion through another worker, provider, environment or renamed task | PARTIAL | This session ran no #9/#10 code. On #196, system 9 was completed by other work (#208). Whether that respected the restriction is the founder's judgment | Founder |
| B.3 | VEPMC stays 0; commerce and publication stay inert | MET | #196's receipt records VEPMC 0; no live post or payment is recorded | Founder |
| U.1 | Rest of section 5 and every later section | UNKNOWN | Not preserved in any accessible source | Founder: paste or commit the full directive |

## 8. Machine rows still open (unmet and horizon)

| ID | Requirement | Status | Evidence gate | Owner / blocker |
|---|---|---|---|---|
| H.1 | VEPMC 0 to 1 on the founder's designated device | BLOCKED | `greg vepmc` reports 1 from that body's ledger and the founder accepts the closure | Founder: device, key, acceptance |
| H.2 | Merge the integration line; close the older candidates | BLOCKED | Founder review | Founder |
| H.3 | Evidence above the body tier: founder-accepted, authorized-live, externally verified, commercial | BLOCKED | The matching open gaps in `acceptance/missions.json` close | Founder; outside parties |
| H.4 | First real Venture Cell transaction | HORIZON | One accepted delivery with reconciled payment and independent appraisal | Founder authorization, buyer, payment rail |
| H.5 | Verified lift on every admitted family, natural families included | HORIZON | Lift per family, or demotion | Research; data and models blocked by network policy |
| H.6 | Several bodies; laboratories and physical bodies | HORIZON | `docs/opus-maximus/NEXT_WAVE_AND_HORIZONS.md` sections 2 and 3 | Research, hardware, law |
| H.7 | Civilizational infrastructure | HORIZON | No gate can be claimed now; it stays on the path | None today |
