# What #143, #145 and #154 still hold that the full-machine line does not (2026-12-23)

The convergence itself was done on #196 (`GREG-ONE-MIND-CONVERGENCE-2026-10-02.md`,
`MIND-LINEAGE-RECONCILIATION-2026-10-14.md`, `WHOLE-MACHINE-CONVERGENCE-2026-10-14.md`). This record starts no other one.
It answers the item `INTAKE-AUDIT-2026-10-22.md` left open: which code in those three PRs reached neither the line nor a
disposition. Compared: #143 `89303f3`, #145 `680a0d4`, #154 `d282d2e` against #196 `4227a8ac`.

**Method and its limit.** Every file each PR changed was compared with the line by path and content; each absent code file was
then searched for by behaviour. "Equivalent" below means that a named module on the line states the same function. It does
not mean the two were run against each other. Closing a PR is the founder's decision; this is a proposal.

## #143

| Absent file | What it does | On the line | Proposed disposition |
|---|---|---|---|
| `greg/advantage.py` | Section 13 AdvantageCase | nothing (`cognition/advantage.py` reads old reviews; `foundry/lawful_leverage.py` ranks interventions) | **PORTED, changed**, in this PR |
| `cognition/portfolio.py` | Races two formal engines | not adopted by its own record | **REJECTED, preserved** in `lineage-archive/pr143-89303f3/` |
| `cognition/routing_eval.py`, `shadow.py` | Learned route in shadow, against the fixed one | `cognition/learned_routing.py`, `cortex/evaluation/learned_routing/` | **SUPERSEDED**; the NO_GAIN result is preserved in the archive |
| `cognition/challenge.py` | Disclosure package, challenge, institution's response | `cognition/disclosure.py` (package, response) and the appraiser (re-derivation) | **SUPERSEDED**; no command lets an outsider challenge a receipt, on either side |
| `cognition/family_bench.py` | Benchmark per family | `cognition/benchmark.py`, `characterize.py` | **SUPERSEDED** |
| `cognition/flow.py` | Least-cost delivery, supplies to demands | `genomes/flow.py` (maximum flow, minimum cut, expansion), a different question | **PORTED, two defects fixed**, on `claude/143-residual-mechanisms-20261223` |
| `cognition/spanning.py` | Cheapest connecting network | no spanning-tree code found | **PORTED**, on `claude/143-residual-mechanisms-20261223` |
| `cognition/consolidate.py` (SG-A40) | Replays outcomes; names contradictions and thin evidence | intervals exist in `characterize.py` and `settlement.py`; no replay that lists contradictions found | **PORTED, changed** (`outcome_review.py`), on `claude/143-residual-mechanisms-20261223`; its unsigned exploration drafts are not carried, because they need #143's benchmark generator |
| `cognition/transforms.py` (SG-B28) | Transforms a problem to falsify an answer | `cognition/verification.py` checks each answer independently | **COVERED, measured**: the line refuted all 123 forged answers tried in the module's five families, each with and without a proof rewritten to match, and none of the 144 honest ones; pinned by `test_forged_answers_are_refuted.py` on `claude/143-residual-mechanisms-20261223` |

The first version of this record left four rows OPEN and two UNVERIFIED. They were settled the same day; the rows name
where. That branch is a separate draft, so until it lands #143 is still not "fully absorbed".

## #145

263 of its 418 changed files are absent, and most are frozen evidence for its own runs. Absent code:

| Absent | On the line | Proposed disposition |
|---|---|---|
| `greg/command_queue.py` | `greg/remote.py` bounds the inbox at 100 | **WAS A DEFECT, fixed** on `claude/143-residual-mechanisms-20261223`: the bound was checked without a lock (16 concurrent commands put 9 behind a bound of 3), a resent command queued twice, and a full inbox refused the founder's stop |
| controlled-words tests | `greg/planner.py`, `greg/templates.py`, `test_greg_schedule_words.py`; `network-in-words` and `plan-in-words` are both on the line | **SUPERSEDED** |
| Foundry extraction and fault-simulation tests | `foundry.query` runs the emulator (#20) and the tribunal (#22) | **COVERED for reachability**, pinned on a signed mission by `test_greg_foundry_simulators.py` on `claude/143-residual-mechanisms-20261223`. The emulator's side-by-side `compare` operation is not on the line; its own input caps are not either, and the worker's 30-second and memory limits bound the work instead |
| native network and linear qualification tests | `cognition/network.py`, `linear.py` (extracted from #143) | **SUPERSEDED** |

## #154

| Absent | On the line | Proposed disposition |
|---|---|---|
| `cortex/organs/{continuous,formed,graphsearch}.py` | routes to founder-attached formed functions through `greg/genesis.py`, `cognition/linear.py` | **SUPERSEDED**; one entry (`greg.cognition.cortex`) |
| n-part composition test, verifier v3 and v4 | later composition evaluations (`composition_lift/run_v5.py`, `run_v6.py`) | **SUPERSEDED** |

The audit #143 made of #154 (`tests/evidence/one-mind-reconciliation-audit-2026-10-07/` on that branch) named schedule,
network and plan in words as capability lost by #154. All three are on the line (`TEMPLATES` in `greg/templates.py`).

## Negative results kept

- **Learned routing, 60 held-out schedules: NO_GAIN.** Both routes lost 0.0959. The ledger learns from correctness only, so
  it cannot see that one engine was faster.
- **Parallel portfolio, 90 items: GAIN as declared, not adopted.** One engine won 90 of 90 races, so the lift was not from
  diversity, and it bought speed with a weaker proof. At equal proof strength it was slower (-0.0107) at about 1.6x the compute.
