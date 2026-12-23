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
| `cognition/flow.py` | Least-cost delivery, supplies to demands | `genomes/flow.py` (maximum flow, minimum cut, expansion), a different question | **OPEN**: no equivalent for minimum-cost transport confirmed |
| `cognition/spanning.py` | Cheapest connecting network | no spanning-tree code found | **OPEN**: no equivalent; build when a mission needs it |
| `cognition/consolidate.py` (SG-A40) | Replays outcomes; names contradictions and thin evidence | intervals exist in `characterize.py` and `settlement.py`; no replay that lists contradictions found | **OPEN** |
| `cognition/transforms.py` (SG-B28) | Transforms a problem to falsify an answer | relabelling and negation appear inside solvers; no such falsifier found | **OPEN** |

The four OPEN rows are real mechanisms with tests in #143. None is on the shortest path to a customer outcome, so none is
ported here. They are the reason not to close #143 as "fully absorbed".

## #145

263 of its 418 changed files are absent, and most are frozen evidence for its own runs. Absent code:

| Absent | On the line | Proposed disposition |
|---|---|---|
| `greg/command_queue.py` | the command inbox is served elsewhere; the name is not used | **UNVERIFIED**: compare its bound on queued commands before closing |
| controlled-words tests | `greg/planner.py`, `greg/templates.py`, `test_greg_schedule_words.py` | **SUPERSEDED** by name; cases not compared |
| Foundry extraction and fault-simulation tests | `foundry/` and its own tests | **UNVERIFIED**: the wholesale route was rejected by an earlier deliberation; the cases were not compared |
| native network and linear qualification tests | `cognition/network.py`, `linear.py` (extracted from #143) | **SUPERSEDED** |

## #154

| Absent | On the line | Proposed disposition |
|---|---|---|
| `cortex/organs/{continuous,formed,graphsearch}.py` | routes to founder-attached formed functions through `greg/genesis.py`, `cognition/linear.py` | **SUPERSEDED**; one entry (`greg.cognition.cortex`) |
| n-part composition test, verifier v3 and v4 | later composition evaluations (`composition_lift/run_v5.py`, `run_v6.py`) | **SUPERSEDED** |

The audit #143 made of #154 (`tests/evidence/one-mind-reconciliation-audit-2026-10-07/` on that branch) named schedule,
network and plan in words as capability lost by #154. Schedule words are on the line; the other two were not re-checked.

## Negative results kept

- **Learned routing, 60 held-out schedules: NO_GAIN.** Both routes lost 0.0959. The ledger learns from correctness only, so
  it cannot see that one engine was faster.
- **Parallel portfolio, 90 items: GAIN as declared, not adopted.** One engine won 90 of 90 races, so the lift was not from
  diversity, and it bought speed with a weaker proof. At equal proof strength it was slower (-0.0107) at about 1.6x the compute.
