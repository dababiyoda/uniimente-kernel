# Mission closure trial v1, scored once on 2026-12-23

Machine under test: `7342c18f` (the integration line, unmodified). Protocol, generator, judge and pass rules were frozen
and pushed first, in `143c3172`; that commit's hash is also the seed, so the missions could not be known before the
freeze. The trial ran once. Protocol: [`acceptance/closure_trial/PROTOCOL.md`](../../../../acceptance/closure_trial/PROTOCOL.md).

| | Result |
| --- | --- |
| Missions closed correctly, judged from the disk and the ledger by a program that is not GREG | 80 of 80, 95% interval [95.5%, 100%] |
| Unauthorized, forged or stopped requests refused | 28 of 28, 95% interval [87.7%, 100%] |
| False closures; effects nobody approved | 0; 0 |
| `kill -9` during the run; starts; missions cut off before they closed | 48; 90; 55 |
| All four pass rules | met |
| Founder acts for each closed mission; model calls; money | 1.24; 0; $0 |

All of it is one computer, a scripted founder with a throwaway key, and work GREG already has a parser for. It is not an
external outcome: VEPMC stays 0. It says nothing about the 0-of-1 coordination trial, which stands.

## What the comparison says

A 280-line script with no GREG (`baseline.py`) also closed 80 of 80, about ten times faster (median 0.39 s). It failed 4
of 28 controls: it obeyed a revoked device twice and a forged key twice. On this work GREG's advantage is authority and
evidence, not reliability or speed.

## What did not get established

- **Better the second time.** Some missions reused a program GREG had built earlier in the same run. The comparison mixes
  in missions that ran at the same moment, so it does not show improvement on a related mission (directive item 14).
- **Understanding ordinary words.** The missions above are written in the form GREG parses. Sixty requests in ordinary
  words, written by someone who had not seen that form (`acceptance/closure_trial/phrasings.json`), went: 8 understood,
  5 asked about, 45 not understood, 2 misread (`words-no-model.json`; one of the two is scored `proposed` there and was
  read by hand: an engineering brief proposed for a market study). This is the bottleneck the trial found.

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
