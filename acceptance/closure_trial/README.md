# Mission closure trial

A held-out trial of whole missions on a real `greg run` process, judged from outside. `PROTOCOL.md` says what is measured,
how, and what was fixed beforehand. Results live under `docs/evidence/mission-closure-rate/`.

| File | What it does |
| --- | --- |
| `generate.py` | Draws the missions, controls and truths from a seed; writes their files |
| `drive.py`, `trial.py` | Sign through the CLI, run the body as a separate process, answer asks by a fixed policy, kill, stop, repeat |
| `judge.py` | Judges the evidence left behind; imports nothing from the machine |
| `forge.py` | Falsifies finished evidence and checks that the judge notices |
| `baseline.py` | One careful script that knows the ten jobs, put through the same trial |
| `phrasings.py`, `phrasings*.json` | Requests in ordinary words, and what the planner makes of them with or without a local model. A set is added here only after it has been scored; until then `PROTOCOL.md` holds its SHA-256 |
| `report.py` | Rates, exact intervals, severities, pass rules |

```
python -m acceptance.closure_trial run      --seed <sha> --out <new folder> --kernel <checkout> --repositories <folder>
python -m acceptance.closure_trial baseline --seed <sha> --out <same folder> --kernel <checkout> --repositories <folder>
python -m acceptance.closure_trial words    --seed <sha> --out <same folder> --kernel <checkout> --repositories <folder>
python -m acceptance.closure_trial judge    --seed <sha> --out <same folder> --kernel <checkout> --repositories <folder>
```

A trial takes about six minutes on four cores and costs nothing. Use a new seed for every trial: missions somebody has
already seen are no longer held out.
