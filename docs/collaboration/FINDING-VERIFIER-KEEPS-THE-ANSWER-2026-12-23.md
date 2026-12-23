# Finding: a verifier must keep the answer, and a green branch says nothing about a line that moved (2026-12-23)

Two weaknesses found while checking pull requests #443, #445 and #512 against the line at `7342c18f`. Each is a class,
not one bug. Runs were in a cloud container with test keys.

## 1. The party being checked was handed the answer

**What happened.** N8 keeps an enrolled node only if it did the leased work and did it faster. The lease sent to the node
carried `expected_output_digest`. A node that computed nothing copied that value, invented its timings, was kept, and
closed N8 structurally. The module's own text said the body had verified the work.

**Principle.** What a check compares against stays with the checker, and is new for each check. An answer that is
published, sent along or used before proves nothing.

**Corrected in #443.** The expected output never leaves the body. An evaluation needs a workload whose answer no one
has: not the published seed, not one already answered.

**Neighbours read for the same weakness**

| Place | Result |
|---|---|
| Held-out cases in a work order (`greg/workers.py`, `greg/acceptance_oracle.py`) | safe: the worker is told they exist and not what they are |
| Held-out vectors for a built capability (`greg/genesis.py`) | safe: `test_greg_genesis_builder.py` asserts they reach neither the request nor the feedback |
| Node timings (`greg/node_work.py`) | decided by the founder on 2026-12-23: N8 counts at the founder tier only when the body's own clock confirms the speed. The node's own statement still shows as structural progress |

Any new check of outside work should be tested with a party that does nothing and returns whatever it was given.

## 2. Each branch passed; together they fail

**What happened.** #445 adds a test that every intent record uses a declared format. The line gained
`INTENT-20261215-OPUS-MAXIMUS-ABSOLUTUM.json`, with three keys #445 does not declare. Both pass alone and merge without a
conflict. Merged, the intent-ledger tests fail. Job 11 on `4227a8ac` was the same class: a bridge changed, and a stand-in
for it in another branch's test did not.

**Principle.** A pass is evidence about one base. When the base moves, that evidence is stale. CI runs on a push, so an
open pull request is not checked again when the line moves, and a stacked one is checked only against its parent.

**The tool exists.** `scripts/compose_rehearsal.py`, run on #445 and `7342c18f`, reported the failures and their cause:
"the line has moved since it branched". Nothing was missing but running it. The earliest cheap moment is when the line
moves, before intake, on the heads next in line. The intake composer claimed on #96 (7997515315) is the place for that;
no second tool is needed.
