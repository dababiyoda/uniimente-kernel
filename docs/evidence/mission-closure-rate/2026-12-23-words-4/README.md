# Ordinary words, fourth set: the word gate met its rule

Scored once on 2026-12-23, by Rule D in [`PROTOCOL.md`](../../../../acceptance/closure_trial/PROTOCOL.md). The rule and the commit to score (`cdce7c30`) were
pushed before the set was opened, and the hashes match the ones declared there. No model was used in either arm, so a repeat gives the same answer.

| 144 requests by two authors who had read nothing | Right at once, of 96 | Asked | No route | Became another mission |
| --- | --- | --- | --- | --- |
| The line at `321f3aac` | 16 | 10 | 106 | **12** |
| This branch, with `greg/wordgate.py` | 0 | 33 | 111 | **0** |

| Rule D | Needed | Got | |
| --- | --- | --- | --- |
| Becomes another mission | at most 3 of 144 | 0 | met |
| Compared with the line | at most half of 12 | 0 | met |
| Of the 16 the line gets right: still right at once, or offered back exactly right | at least two in three | 14 | met |

## What it costs

**None of those 16 starts at once any more.** Fourteen now take one more reply: GREG quotes what it would leave out and shows the right sentence to send back.
Two have to be written again, although nothing was wrong with them:

- "Before I forward this to our bookkeeper Tomasz I want to be 100% sure nobody swapped it out on us. Take ... release.tar.gz, work out its SHA-256, and tell me ..."
- "need to know if the blurb in ... draft.txt comes in at fewer than 300 words becuase the print shop charges extra as soon as you hit 300"

These authors were asked for requests as people talk, with the reasons around them. Short, plain requests mostly still start at once: 228 of 342
written by reviewing AI agents, against 317 on the line. That is a practice figure; those requests were read while the gate was written.

## What it does not fix

- **Most requests still find no route**: 111 of 144, among them 74 of the 96 that could be understood. On the line it is 106 and 71. The gate was not meant to change that; the difference is requests the line had misread or asked about.
- **Six questions carry a sentence that is not the answer.** They are among the 48 that should get a question, and did. Three offer the harmless half and quote the rest
  ("install it on all three registers", "fix whatever tests are failing and push it" twice). One offers the check although a second value was mentioned. Two are a poor guess:
  an engineering brief for "write a short paragraph for our help page" and for a sign painter's brief. Accepting one is a mistake a person can still make, though he signs the mission too.
- The code was not changed after this. Repairs for these would need a new set.

`line-no-model.json` and `word-gate-no-model.json` hold every request's outcome.
