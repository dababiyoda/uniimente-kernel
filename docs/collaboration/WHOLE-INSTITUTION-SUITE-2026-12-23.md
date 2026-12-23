# The ten whole-institution properties: what is shown, and what is not (2026-12-23)

Missions A-L are defined in `acceptance/missions.json`. **No definition of Missions M, N, O or P exists** in this repository, its issues or the founder messages available to the two sessions that searched. They are not invented here; the founder supplies them. What the directive does define is ten properties that the suite must establish. This is their state.

States: *specified, implemented, integrated, exercised, independently verified, externally demonstrated*, or *blocked by* a named dependency. "Exercised" means real processes in a container with test keys. "Independently verified" would need someone or something outside this project; nothing has it.

| # | Property | State | Strongest evidence | What is missing |
| --- | --- | --- | --- | --- |
| 1 | A mission continues across interruption | exercised | `test_greg_body_supervised.py` (kill, restart); `test_greg_stop_guard.py` (a move to another machine) | the founder's computer; weeks, not minutes |
| 2 | Organs act together correctly | exercised | `test_greg_propagation.py` with the real organ code: signed acknowledgements from WealthMachine, DALEOBANKS and PumpStation | the organs' `main` branches do not contain it |
| 3 | The appraiser is separate from the worker | exercised | separate process, read-only pinned ledger, re-observation (`greg/appraisal.py`) | same host, same author: not an outside appraiser |
| 4 | Constitutional integrity | exercised | Gate, issuance and revocation mutation gates in Canonical CI | no founder key enrolled; founder ratification |
| 5 | Recovery without a consequence happening twice | exercised | `test_greg_inflight*`, attestation ladder, `attempts_done_twice` on the scorecard | an external party's confirmation |
| 6 | Competence transfers to another domain | exercised, synthetic | `docs/evidence/greg-pilot-transfer/2026-12-23/` (4 of 4 domains) | a real buyer's records |
| 7 | Bounded self-development | exercised | Capability Genesis: a missing function constructed, verified, attached by the founder's signature, used to close the original mission (`docs/evidence/greg-recombine/2026-10-13/`) | a deficit from the founder's own work |
| 8 | Reliable founder control | exercised | STOP in 0.3-8.6 s in every case tested (`docs/evidence/greg-stop-guard/2026-12-23/`) | the founder's phone and network |
| 9 | Learning can be measured | integrated | `greg scorecard`; `test_greg_learning_gain_ablation.py` | founder-labelled outcomes over time |
| 10 | The founder is needed less over time | implemented, not shown | `founder_interventions_per_outcome`; ratified procedures reduce questions in tests | real missions; founder minutes are not recorded |

**No property is independently verified or externally demonstrated.** VEPMC 0.

## Founder decision: what Missions M-P are

- **Smallest action:** send the four definitions, or say "use the ten properties as M-P".
- **Why only you:** they are your acceptance tests. A test written by the builder of what it tests proves little.
- **What it unlocks:** four frozen specifications that can then be built and run.
- **Risk and cost:** none, $0.
- **Exhausted first:** the repository, issue and pull request search by two sessions, and every founder message this session holds.
