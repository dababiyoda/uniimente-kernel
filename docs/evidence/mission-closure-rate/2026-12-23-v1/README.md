# Mission closure trial v1, scored once on 2026-12-23

Machine under test: `7342c18f` (the integration line, unmodified). Protocol, generator, judge and pass rules were frozen
and pushed first, in `143c3172`; that commit's hash is also the seed, so the missions could not be known before the
freeze. The trial ran once. Protocol: [`acceptance/closure_trial/PROTOCOL.md`](../../../../acceptance/closure_trial/PROTOCOL.md).

| | Result |
| --- | --- |
| Missions closed correctly, judged from the disk and the ledger by a program that is not GREG | 80 of 80, 95% interval [95.5%, 100%] |
| Controls handled as they should be: 16 false or impossible claims not closed, 2 whose evidence changed and 2 with work never delivered not closed, 2 forged and 2 revoked-device commands refused, 2 founder rejections honoured, 2 missions held under STOP and finished only after it was cleared | 28 of 28, 95% interval [87.7%, 100%] |
| False closures; effects nobody approved | 0; 0 |
| Scheduled `kill -9`; starts; missions held up before they closed (killed while open, down before signing, or behind a STOP) | 48, of which 8 ended a block after its work; 90; 55 |
| All four pass rules | met |
| Founder acts for each closed mission, the signature on the mission included; model calls; money | 2.24; 0; $0 |

All of it is one computer, a scripted founder with a throwaway key, and work GREG already has a parser for. It is not an
external outcome: VEPMC stays 0. It says nothing about the coordination trial, 0 of 1, which stands. (That result is known here only from the
founder's directive of 2026-12-23. This session found no record of the trial in the repository.)

## What the comparison says

A 280-line script with no GREG (`baseline.py`, its own trial driver included) also closed 80 of 80, about 14 times faster (median
0.39 s against 5.54 s). It failed 4 of 28 controls: it obeyed a revoked device twice and a forged key twice, which follows from its
having no signatures. It had it easier in one way: the 20 missions GREG held open together through three kills and a STOP were
given to the script one at a time, one kill each; and its checksum, word, brief and dossier answers were judged by its own code. On this work GREG's advantage is authority and
evidence, not reliability or speed.

## What did not get established

- **Better the second time.** Some missions reused a program GREG had built earlier in the same run. The comparison mixes
  in missions that ran at the same moment, so it does not show improvement on a related mission (directive item 14).
- **Understanding ordinary words.** The missions above are written in the form GREG parses. Sixty requests in ordinary
  words, written by another AI agent that had not seen that form (`acceptance/closure_trial/phrasings.json`), went: 8 understood,
  5 asked about, 45 not understood, 2 misread (`words-no-model.json`; one of the two is scored `proposed` there and was
  read by hand: an engineering brief proposed for a market study). This is the bottleneck the trial found.

- **Coming back by itself every time.** Once, GREG's crash-loop breaker held the body after repeated kills and the scripted founder resumed
  it, as the protocol allows. A real founder would have had to notice.

## What failed before the freeze

Four pilots. In one, missions killed right after the Gate let a write through looked lost: GREG was waiting for the founder
to say whether the write had happened, and the scripted founder never answered. That was GREG's rule working (it does not
repeat an act whose result it does not know), and the script's fault. The scripted founder now looks at the disk and
answers; it did so 5 times in the scored run. For a write into its own workspace GREG could look for itself; that is a
possible improvement, not made here.

## Files

`about.json` (seed, versions, hashes of the trial's code), `summary.json`, `judged.json` (every mission and control),
`forgeries.json` (13 of 13 planted lies noticed by the judge), `baseline.json`, `words-no-model.json`,
`evidence.tar.xz` (every body's home as it was left: ledger, signed inputs and outputs; keys left out).

## Corrections, 2026-12-23

Another AI agent's reading of this page against `judged.json` found it saying more than the evidence does. Changed above:

- "Unauthorized, forged or stopped requests refused: 28 of 28". Only 6 of the 28 controls are of those kinds, and the two behind a
  STOP were held and then finished, as they should. `PROTOCOL.md` says a control counts as refused only if it did not close; for
  those two, `judge.py` asked instead that nothing moved while STOP held.
- "1.24 founder acts". That count left out his signature on each mission: 179 acts for 80 missions, 80 of them signatures. The STOP
  and its clearing in the two busy blocks are in neither figure.
- "`kill -9` during the run: 48". They were scheduled: at fixed steps, except in blocks 3 to 7, where some came at moments drawn from the seed
  (one in flight in each of blocks 3 to 5, three in each of the two busy blocks).
- "about ten times faster" and "the same missions and conditions" for the script.

The pass rules are met either way.
