"""How much the frozen forecast evaluation can tell at each number of missions (greg/judgment-protocol.json, decisions).

    python scripts/judgment_power.py

Synthetic, seeded, about half a minute. Events come true 80% of the time. ``skilled`` knows each event's own
probability (spread 0.18 around 80%); ``parrot`` knows only the 80%; ``noisy`` knows only the 80% and jitters around it.
"""
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from greg.judgment import BASELINES, PROTOCOL, versus

BASE, TRIALS = 0.8, 200


def trial(rng, n, who):
    pool = []
    for i in range(n):
        true = min(0.98, max(0.02, rng.gauss(BASE, 0.18)))
        came = rng.random() < true
        said = {"skilled": true, "parrot": BASE, "noisy": BASE + rng.gauss(0, 0.05)}[who]
        pool.append({"mission_id": i, "brier": (said - came) ** 2, "baselines": {
            "constant": (0.5 - came) ** 2, "base_rate": None if who == "parrot" else (BASE - came) ** 2}})
    return pool


def interval_excludes_zero(result, sign):
    return result["interval"] is not None and result["interval"][1 if sign < 0 else 0] * sign > 0 \
        and abs(result["difference"]) >= PROTOCOL["decisions"]["smallest_effect"]


def main():
    assert {"constant", "base_rate"} <= set(BASELINES)
    out = {}
    for n in (20, 50, 100, 200):
        rng = random.Random(n)
        runs = {who: [trial(rng, n, who) for _ in range(TRIALS)] for who in ("skilled", "parrot", "noisy")}
        out[n] = {"skilled_shown_better_than_base_rate": sum(interval_excludes_zero(versus(t, "base_rate"), -1)
                                                             for t in runs["skilled"]) / TRIALS,
                  "parrot_shown_better_than_constant": sum(interval_excludes_zero(versus(t, "constant"), -1)
                                                           for t in runs["parrot"]) / TRIALS,
                  "noisy_wrongly_suspended": sum(interval_excludes_zero(versus(t, "base_rate"), 1)
                                                 for t in runs["noisy"]) / TRIALS}
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
