"""P6 composition: a parallel portfolio of the two formal engines, measured against the fixed route.

Mechanism (algorithm portfolios; Gomes & Selman 2001): when two engines answer the same question with
uncorrelated running times, running both and taking the first verified answer approaches the
per-instance best engine, at the cost of the compute both consume. The frozen comparison of 2026-10-14
showed the gap (fixed route 0.0959 mean loss, hindsight best engine 0.0511); this tests whether a real
composition captures it after its own overhead.

Freeze first, then run; the runner refuses a suite whose digest differs from its freeze.

Declared before any result:
- Problems: the routing_eval generator with a new seed (90 items: one-machine schedules, half
  feasibility, half optimization), exact truth by brute force.
- Policies, timed the same way (wall clock around the call, alternating order per item):
  static = the routing policy's first engine alone; portfolio = both engines in parallel threads, the
  first non-abstaining STRUCTURALLY_VERIFIED receipt wins.
- Loss per item: 1.0 if wrong, else min(wall_s, 5) / 5.
- Verdict: GAIN if relative gain >= 0.10, paired 95% lower bound > 0, and the portfolio is wrong on no
  item where the static route is right; NO_GAIN if the interval lies within +-0.01 of zero; else
  INCONCLUSIVE.
- Overhead reported, never hidden: compute seconds consumed (both engines run to completion) against
  the static route's, and correlated failure (items both engines get wrong; latency correlation).
"""
from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import time

from .contracts import digest
from .routing_eval import ENGINES, ROOT, correct, suite

DECLARATION = {
    "generator": "greg.cognition.portfolio/0.1 over routing_eval items", "items": 90,
    "loss": "1.0 if wrong, else min(wall_s, 5) / 5",
    "verdict": "GAIN if relative gain >= 0.10, paired 95% lower bound > 0 and no item the static route gets "
               "right is wrong under the portfolio; NO_GAIN if the interval lies within +-0.01; else INCONCLUSIVE",
}
SEED = 20261215


def portfolio(params: dict, *, registry, engines=ENGINES) -> dict:
    """Run every engine at once; return the first verified answer, annotated with the race."""
    from .cortex import reason
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=len(engines)) as pool:
        futures = {pool.submit(reason, params, registry=registry, forced_family=e): e for e in engines}
        pending, finished = set(futures), []
        winner = None
        while pending and winner is None:
            done, pending = wait(pending, return_when=FIRST_COMPLETED)
            for f in done:
                receipt = f.result()
                finished.append((futures[f], receipt, time.monotonic() - started))
                if (winner is None and receipt["abstention_state"] == "NONE"
                        and receipt["evaluator_result"].get("verdict") == "STRUCTURALLY_VERIFIED"):
                    winner = (futures[f], receipt, time.monotonic() - started)
        wall = time.monotonic() - started
        # The executor waits for the slower engine on exit: its compute is spent either way and is reported.
    total_wall = time.monotonic() - started
    rest = [(e, r) for e, r, _ in finished]
    if winner is None:
        engine, receipt = rest[0] if rest else (None, None)
        return {"receipt": receipt, "winner": None, "answer_wall_s": wall, "drain_wall_s": total_wall}
    return {"receipt": winner[1], "winner": winner[0], "answer_wall_s": winner[2], "drain_wall_s": total_wall}


def freeze(seed: int = SEED) -> dict:
    s = suite(seed)
    items = s["development"] + s["heldout"]
    return {"schema": "greg-portfolio-p6/0.1", "declaration": DECLARATION, "seed": seed,
            "suite_digest": digest(items), "items": len(items),
            "frozen_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


def _loss(item, receipt, wall):
    return 1.0 if receipt is None or not correct(item, receipt) else min(wall, 5.0) / 5.0


def run(frozen: dict, *, registry=None) -> dict:
    from .cortex import reason, registry_view
    s = suite(frozen["seed"])
    items = s["development"] + s["heldout"]
    if digest(items) != frozen["suite_digest"]:
        raise ValueError("suite does not match its freeze; refusing to run")
    registry = registry or registry_view()
    portfolio(items[0]["params"], registry=registry)                 # warm-up, discarded
    rows = []
    for k, item in enumerate(items):
        def static():
            t = time.monotonic()
            r = reason(item["params"], registry=registry)
            return r, time.monotonic() - t
        def composed():
            t = time.monotonic()
            p = portfolio(item["params"], registry=registry)
            return p, time.monotonic() - t
        if k % 2:
            (s_r, s_w), (p, p_w) = static(), composed()
        else:
            (p, p_w), (s_r, s_w) = composed(), static()
        solo = {e: reason(item["params"], registry=registry, forced_family=e) for e in ENGINES}
        rows.append({"id": item["id"], "kind": item["kind"],
                     "static_first": s_r["proof_artifact"]["route"].get("formal_plan", {}).get("policy_order", [None])[0]
                     if isinstance(s_r.get("proof_artifact"), dict) else None,
                     "static_loss": _loss(item, s_r, s_w), "static_wall_s": round(s_w, 4),
                     "portfolio_loss": _loss(item, p["receipt"], p["answer_wall_s"]),
                     "portfolio_answer_wall_s": round(p["answer_wall_s"], 4), "portfolio_drain_wall_s": round(p["drain_wall_s"], 4),
                     "winner": p["winner"],
                     "engine_correct": {e.removeprefix("cognition.cortex."): correct(item, r) for e, r in solo.items()},
                     "engine_compute_s": {e.removeprefix("cognition.cortex."): round(r["latency"], 4) for e, r in solo.items()},
                     "authority_claims": sum(r.get("authority_created") is not False for r in solo.values())})
    n = len(rows)
    diffs = [r["static_loss"] - r["portfolio_loss"] for r in rows]
    mean = sum(diffs) / n
    sd = math.sqrt(sum((d - mean) ** 2 for d in diffs) / (n - 1))
    ci = [mean - 1.96 * sd / math.sqrt(n), mean + 1.96 * sd / math.sqrt(n)]
    static_mean = sum(r["static_loss"] for r in rows) / n
    relative = mean / static_mean if static_mean else 0.0
    regressions = [r["id"] for r in rows if r["static_loss"] < 1 <= r["portfolio_loss"]]
    if relative >= 0.10 and ci[0] > 0 and not regressions:
        verdict = "GAIN"
    elif ci[0] >= -0.01 and ci[1] <= 0.01:
        verdict = "NO_GAIN"
    else:
        verdict = "INCONCLUSIVE"
    a = [r["engine_compute_s"]["formal.z3"] for r in rows]
    b = [r["engine_compute_s"]["optimization.cpsat"] for r in rows]
    ma, mb = sum(a) / n, sum(b) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    corr = cov / math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b) or 1)
    both_wrong = [r["id"] for r in rows if not any(r["engine_correct"].values())]
    return {"schema": frozen["schema"], "freeze_digest": digest(frozen), "suite_digest": frozen["suite_digest"],
            "verdict": verdict, "gain": mean, "ci95": ci, "relative_gain": relative, "n": n,
            "static_mean_loss": static_mean, "portfolio_mean_loss": sum(r["portfolio_loss"] for r in rows) / n,
            "regressions": regressions,
            "overhead": {"static_mean_wall_s": sum(r["static_wall_s"] for r in rows) / n,
                         "portfolio_mean_answer_wall_s": sum(r["portfolio_answer_wall_s"] for r in rows) / n,
                         "portfolio_mean_drain_wall_s": sum(r["portfolio_drain_wall_s"] for r in rows) / n,
                         "compute_s_both_engines_mean": (sum(a) + sum(b)) / n},
            "correlated_failure": {"both_engines_wrong": both_wrong, "latency_correlation": round(corr, 4)},
            "winners": {w: sum(r["winner"] == w for r in rows) for w in {r["winner"] for r in rows}},
            "hard_failures": sum(r["authority_claims"] for r in rows), "rows": rows,
            "run_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "claim_limit": "container CPU, one run; synthetic schedules; the portfolio spends both engines' compute"}


if __name__ == "__main__":
    import sys
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "tests" / "evidence" / "greg-portfolio-p6-v0.1"
    out.mkdir(parents=True, exist_ok=True)
    if sys.argv[1] == "freeze":
        (out / "freeze.json").write_text(json.dumps(freeze(), indent=1) + "\n")
    else:
        result = run(json.loads((out / "freeze.json").read_text()))
        (out / "results.json").write_text(json.dumps(result, indent=1) + "\n")
        print(json.dumps({k: v for k, v in result.items() if k != "rows"}, indent=1))
