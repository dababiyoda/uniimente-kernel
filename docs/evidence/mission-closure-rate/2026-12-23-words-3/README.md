# Ordinary words, third set: neither rule was met

Scored once on 2026-12-23, by rules written in [`PROTOCOL.md`](../../../../acceptance/closure_trial/PROTOCOL.md) and pushed before the set was
opened. The hashes of the two halves match the ones declared there. The code is `6016306c`; the machine is a four-core container. ("Authors" and
"review" on this page mean AI agents started by the same session, not people.)

| 144 requests by two authors who had read nothing | Right at once, of 96 | Asked | No route | Became another mission |
| --- | --- | --- | --- | --- |
| The line at `321f3aac`, no model | 16 | 10 | 107 | 11 |
| `greg/restate.py` with the free local model `qwen3.5:4b` | **45** | 73 | 23 | 3 |

| Rule A: it understands ordinary words | Needed | Got | |
| --- | --- | --- | --- |
| Right at once | 48 of 96 | 45 | **not met** |
| More than the line without a model | 24 more | 29 more | met |
| Becomes another mission | at most 6 of 144 | 3 | met |

| Rule B: it reads a request back for confirmation | Needed | Got | |
| --- | --- | --- | --- |
| Right at once, or offered back exactly right | 64 of 96 | 57 | **not met** |
| Readings offered for those 96 that are right | 2 in 3 | 12 of 23 | **not met** |
| Becomes another mission | at most 6 of 144 | 3 | met |

**So `greg/restate.py` is not proposed.** It nearly tripled what the line understands, and it still failed: a reading that is wrong half the
time is one a busy person will accept by mistake. Counting the five readings offered for requests that should have got a question, 12 of 28
were right. The code stays in the branch's history (last at `af0bff9c`) with its tests.

It was also slow here: 6,537 seconds for 144 requests, 30 seconds for the middle one.

## What went wrong, read afterwards

- **The eleven wrong readings are the model's own errors**, not the scorer's. Read by hand against the words: a rule dropped or halved in all four plans
  (`plan-2` 50 for 500 pounds, `plan-3` minutes counted as jars, `plan-5` takings for profit and no flour, `plan-6` crew hours lost and hedges for lawns);
  a need left out (`portfolio-1`, `portfolio-4`) or one item bought twice (`portfolio-2`); "can only run once" turned round (`schedule-4`);
  roads given both ways as well as one way, or a link on the wrong pair (`network-1`, `network-4`, `network-6`; the last has the same answer).
  The scorer's known faults touch none of them, and every schedule it called right has its goal.
- **The three that became another mission used no model.** "Keep it brief: what do I say to a customer ..." twice, and "sort out whatever tests are
  failing and push it live", all became an engineering brief through GREG's own keyword route. The line does the same. That finding is
  what `greg/wordgate.py` was written for.
- **A third outside review**, by AI agents, then showed how the rewriting could still mislead: the model's own text could stand unquoted beside
  GREG's. That was not repaired, because the module is withdrawn.

## Not run

The line with the model, a sample of 24 requests that was to enter no rule, was not run after the module was withdrawn. It would have said little: see
the protocol. The restart of the second half is described there too.

`line-no-model.json` and `new-with-model.json` hold every request's outcome.
