# Ordinary words, fourth set: the word gate met its rule

Scored once on 2026-12-23, by Rule D in [`PROTOCOL.md`](../../../../acceptance/closure_trial/PROTOCOL.md). The rule and the commit to score (`cdce7c30`) were
pushed before the set was opened, and the hashes match the ones declared there. No model was used in either arm, so a repeat gives the same answer.

**Three limits on this result.** The authors of the requests, and every reviewer mentioned below, are AI agents started by the session that wrote
the gate; no person wrote a request. The set was written for an earlier rule (Rule C) and given to this one while it was still sealed. And the
gate was changed after it was scored: see [After the score](#after-the-score).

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
Two are counted as "must be written again", although nothing was wrong with them. The question prints the right sentence to send, but not
as the one-tap reading that was scored:

- "Before I forward this to our bookkeeper Tomasz I want to be 100% sure nobody swapped it out on us. Take ... release.tar.gz, work out its SHA-256, and tell me ..."
- "need to know if the blurb in ... draft.txt comes in at fewer than 300 words becuase the print shop charges extra as soon as you hit 300"

These authors were asked for requests as people talk, with the reasons around them. Short, plain requests mostly still start at once: 228 of 342
written by a reviewing AI agent, against 317 on the line. That is a practice figure; those requests were read while the gate was written. They are in
[`tests/unit/wordgate_short.json`](../../../../tests/unit/wordgate_short.json), and the test beside them counts 229 now (318 on the line, with the same files).
On the longer practice requests hardly any does: 0 of the 63 that used to on the 352-request pool, and 3 of 32 on sets 1 to 3.

## What it does not fix

- **Most requests still find no route**: 111 of 144, among them 74 of the 96 that could be understood. On the line it is 106 and 71. The gate was not meant to change that; the difference is requests the line had misread or asked about.
- **Eight questions carry a sentence that is not the answer.** They are among the 48 that should get a question, and did. Six carry it as the one-tap reading: three offer the harmless half and quote the rest
  ("install it on all three registers", "fix whatever tests are failing and push it" twice), one offers the check although a second value was mentioned, and two are a poor guess:
  an engineering brief for "write a short paragraph for our help page" and for a sign painter's brief. Two more (4a `ask-10`, 4b `ask-3`) print such a sentence in the text of the question,
  without the button. (This page first said six; a later review counted the text too.) Accepting one is a mistake a person can still make, though he signs the mission too.

## After the score

**The code that is proposed is not the code that was scored.** Two more AI reviewers read the finished change and found what this set had not:

- GREG asked about sentences it used to start, among them two of the three checksum sentences of the project's own
  [mission trial](../2026-12-23-v1/README.md) ("... and file a verification record"). Over three seeds, 39 of 132 trial sentences.
- A phrase search in a PDF was not checked at all.
- Some orders hidden in ordinary words were dropped in silence: "take the note "x" down" wrote that note, and "open the PRs on shop and brief me" started a brief.
- Some requests to end something carried a one-tap reading that would start it: "turn off the daily brief", "every morning brief me on shop. Cancel that."

All were reproduced as failing tests and repaired. Every trial sentence starts again. Putting set 4 to the repaired code again gives the same three numbers
(0 became another mission, 14 of 16 offered back right, 0 at once), with one poor guess fewer. **That is a regression check, not a second blind result**: the set has been read. How the
repaired gate does on requests nobody has read is not known.

`line-no-model.json` and `word-gate-no-model.json` hold every request's outcome.
