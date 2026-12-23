"""P6 v7: F9, GREG lays its own Canonical CI runs onto K runners (natural family on first-party operating data).

Item: one usable Canonical CI run of this repository and a runner count K in {2, 3}. Every arm decides, before the run,
which runner each of the run's jobs goes to; the decision is scored by the makespan that assignment would have had
with the durations the jobs actually took (``realized makespan``: the largest sum of realised durations on one runner).
A job's history is that job's durations in every usable run created before the item's run (development and earlier
held-out runs), the most recent ``HISTORY_CAP``.

Held-out items are the first ``N_HELDOUT_RUNS`` usable runs created after the freeze commit. They do not exist when the
pre-registration and the freeze are committed, so no arm, rule or parameter can have been fitted to them. The freeze
(``freeze-v7.json``) pins the sha256 of every file this runner, the recipe and the two genomes execute, both data
builders' inputs and the pre-registration; a held-out run refuses to start when any differs or the tree is dirty.

Arms (all GREG arms through ``greg.cognition.cortex.reason``: isolated workers, independent verifiers):

* ``routed``        the chain payload with no recipe pinned (the geometry router chooses);
* ``static``        the same payload with recipe ``forecast_then_pack`` pinned and the quantile chosen on development;
* ``compiled``      ``{compile: {geometry, data}}`` through the Competency Compiler;
* ``forecast_only`` constituent: forecast_distribution per job at the static quantile, jobs dealt round-robin in name
                    order (the forecaster has no packer);
* ``pack_only``     constituent: bin_packing_min_bins bisected over capacity on each job's last observed duration (the
                    packer has no forecaster);
* ``lpt_median``    practitioner, in process: longest-processing-time first on each job's median of its last 20;
* ``round_robin``   practitioner, in process: jobs dealt in name order (what a fixed runner list does);
* ``lpt_forecast``  ablation: the static arm's canonical forecasts, packed by LPT instead of exact bisection;
* ``hindsight``     the exact optimum on realised durations (CP-SAT), a bound, never an arm of the rule.

An arm that does not decide, or decides a plan that does not place every job exactly once on at most K runners, is
costed at the ``lpt_median`` plan and counted (``fallback`` / ``wrong``).

    python cortex/evaluation/composition_lift/run_v7.py --select       # development: choose the static quantile
    python cortex/evaluation/composition_lift/run_v7.py --dev OUT      # development: every arm on development items
    python cortex/evaluation/composition_lift/run_v7.py --freeze       # write freeze-v7.json (then commit it)
    python cortex/evaluation/composition_lift/run_v7.py --heldout OUT  # once: build the held-out extract and run
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA = ROOT / "cortex" / "evaluation" / "data"
DEV = DATA / "ci_jobs_dev.json.gz"
HELDOUT = DATA / "ci_jobs_heldout.json.gz"
BRIDGE = DATA / "ci_jobs_bridge.json.gz"          # development end -> freeze: history only
PREREG = HERE / "prereg-v7.json"
MANIFEST = HERE / "freeze-v7.json"
RECIPE = "forecast_then_pack"
EVAL_ATTACH = ("cognition.forecast_quantile", "cognition.binpack_cpsat")
RUNNER_COUNTS = (2, 3)
N_HELDOUT_RUNS = 30
HISTORY_CAP = 200
PRACTITIONER_WINDOW = 20
QUANTILES = (0.5, 0.6, 0.7)
SELECTION_RUNS = 20                 # the last 20 usable development runs choose the static quantile
SETTLE = timedelta(hours=3)         # a run created this long ago has finished (the builder refuses otherwise)
ALPHA = 0.05
LATENCY_LIMIT_S = 120.0
LATENCY_MULTIPLIER = 10.0
WORKERS = 3
GREG_ARMS = ("routed", "static", "compiled", "forecast_only", "pack_only", "lpt_forecast")
CONSTITUENTS = ("forecast_only", "pack_only")
PRACTITIONERS = ("lpt_median", "round_robin")
FALLBACK = "lpt_median"
FROZEN_FILES = (
    "cortex/evaluation/composition_lift/run_v7.py", "cortex/evaluation/composition_lift/prereg-v7.json",
    "cortex/evaluation/composition_lift/vpl_metrics.py",
    "cortex/evaluation/data/build_ci_jobs.py", "cortex/evaluation/data/ci_jobs_dev.json.gz",
    "greg/cognition/composition.py", "greg/cognition/cortex.py", "greg/cognition/worker.py",
    "greg/cognition/compiler.py", "greg/cognition/contracts.py", "greg/cognition/catalog.py",
    "greg/cognition/genomes/forecasting.py", "greg/cognition/genomes/library.py",
    "greg/cognition/verification.py", "greg/capabilities.py",
)
DISTRIBUTIONS = ("ortools", "numpy", "scipy", "z3-solver")


# ------------------------------------------------------------------ data
def _t(text: str) -> float:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def usable(run: dict) -> bool:
    jobs = run["jobs"]
    return len(jobs) >= 2 and len({j["name"] for j in jobs}) == len(jobs) and all(
        j["conclusion"] in ("success", "failure") and j["started_at"] and j["completed_at"] for j in jobs)


def durations(run: dict) -> dict:
    return {j["name"]: max(1, int(round(_t(j["completed_at"]) - _t(j["started_at"])))) for j in run["jobs"]}


def load_runs(path: Path) -> list[dict]:
    from cortex.evaluation.data import build_ci_jobs
    return build_ci_jobs.load(path)["runs"]


def items_from(runs: list[dict], prior: list[dict], first: int | None = None) -> list[dict]:
    """One item per (usable run, K) for ``runs``; histories from ``prior`` and the earlier ``runs``. A run whose job
    lacks the forecaster's minimum history is still an item: arms that cannot decide it fall back, and are counted."""
    history: dict[str, list] = {}
    for run in prior:
        if usable(run):
            for name, d in durations(run).items():
                history.setdefault(name, []).append(d)
    out, taken = [], 0
    for run in runs:
        if not usable(run):
            continue
        if first is not None and taken >= first:
            break
        realized = durations(run)
        hist = {name: history.get(name, [])[-HISTORY_CAP:] for name in sorted(realized)}
        for k in RUNNER_COUNTS:
            out.append({"id": f"{run['run_id']}/K{k}", "run_id": run["run_id"], "created_at": run["created_at"],
                        "k": k, "jobs": sorted(realized), "realized": realized, "history": hist})
        taken += 1
        for name, d in realized.items():
            history.setdefault(name, []).append(d)
    return out


# ------------------------------------------------------------------ plans and costs
def realized_makespan(plan: list, item: dict) -> int:
    return max(sum(item["realized"][j] for j in runner) for runner in plan) if plan else 0


def valid(plan, item) -> bool:
    if not isinstance(plan, list) or len(plan) > item["k"] or not all(isinstance(r, list) for r in plan):
        return False
    placed = [j for r in plan for j in r]
    return sorted(placed) == item["jobs"]


def lpt(sizes: dict, k: int) -> list:
    loads, plan = [0] * k, [[] for _ in range(k)]
    for name in sorted(sizes, key=lambda n: (-sizes[n], n)):
        r = min(range(k), key=lambda i: (loads[i], i))
        loads[r] += sizes[name]
        plan[r].append(name)
    return plan


def round_robin(jobs: list, k: int) -> list:
    plan = [[] for _ in range(k)]
    for i, name in enumerate(jobs):
        plan[i % k].append(name)
    return plan


def lpt_median_plan(item: dict) -> list | None:
    if any(not item["history"][j] for j in item["jobs"]):
        return None
    return lpt({j: statistics.median(item["history"][j][-PRACTITIONER_WINDOW:]) for j in item["jobs"]}, item["k"])


def fallback_plan(item: dict) -> list:
    """The declared fallback: lpt_median; a job with no history at all is planned at the run's median job."""
    known = [statistics.median(item["history"][j][-PRACTITIONER_WINDOW:]) for j in item["jobs"] if item["history"][j]]
    default = statistics.median(known) if known else 1.0
    sizes = {j: (statistics.median(item["history"][j][-PRACTITIONER_WINDOW:]) if item["history"][j] else default)
             for j in item["jobs"]}
    return lpt(sizes, item["k"])


def hindsight(item: dict) -> int:
    from ortools.sat.python import cp_model
    d, k = [item["realized"][j] for j in item["jobs"]], item["k"]
    m = cp_model.CpModel()
    x = [[m.NewBoolVar("") for _ in range(k)] for _ in d]
    for row in x:
        m.AddExactlyOne(row)
    c = m.NewIntVar(max(d), sum(d), "c")
    for r in range(k):
        m.Add(sum(d[i] * x[i][r] for i in range(len(d))) <= c)
    m.Minimize(c)
    s = cp_model.CpSolver()
    s.parameters.max_time_in_seconds = 30.0
    s.parameters.num_workers = 1
    status = s.Solve(m)
    if status != cp_model.OPTIMAL:
        raise RuntimeError(f"hindsight optimum not proven for {item['id']}")
    return int(s.Value(c))


# ------------------------------------------------------------------ GREG arms
def registry():
    from greg.cognition.cortex import registry_view
    view = registry_view()
    for cid in EVAL_ATTACH:
        view.set_state(cid, "ATTACHED")
    return view


def payload(item: dict, quantile: float) -> dict:
    return {"job_histories": [{"job": j, "history": [float(x) for x in item["history"][j]]} for j in item["jobs"]],
            "runners": {"count": item["k"], "quantile": quantile}}


def _ready(item: dict) -> bool:
    from greg.cognition.composition import PACK_HISTORY
    return all(len(item["history"][j]) >= PACK_HISTORY[0] for j in item["jobs"])


def _chain_plan(receipt: dict):
    answer = receipt.get("answer") if "answer" in receipt else receipt.get("result")
    if not isinstance(answer, dict):
        return None
    return [r for r in answer.get("runners", []) if r]


def arm_chain(item, quantile, pinned: bool):
    from greg.cognition.cortex import reason
    if not _ready(item):
        return {"state": "HISTORY_TOO_SHORT", "plan": None}
    chain = {"question": "lay this CI run's jobs onto the runners", "payload": payload(item, quantile)}
    if pinned:
        chain["recipe"] = RECIPE
    r = reason({"problem_id": f"f9/{item['id']}", "chain": chain}, registry=registry())
    return {"state": r["state"], "plan": _chain_plan(r) if r["state"] == "ANSWERED" else None,
            "receipt_id": r.get("receipt_id"), "recipe": r.get("recipe")}


def arm_compiled(item, quantile):
    from greg.cognition.cortex import reason
    if not _ready(item):
        return {"state": "HISTORY_TOO_SHORT", "plan": None}
    r = reason({"problem_id": f"f9c/{item['id']}", "compile": {"geometry": {"consequence_class": "read_only"},
                                                               "data": payload(item, quantile)}}, registry=registry())
    plan = _chain_plan(r) if r.get("state") == "ANSWERED" else None
    return {"state": r.get("state"), "plan": plan, "selected": r.get("method_or_composition_selected")}


def _forecasts(item, quantile, view):
    from greg.cognition.cortex import reason
    sizes = {}
    for j in item["jobs"]:
        r = reason({"problem_id": f"f9f/{item['id']}/{j[:40]}", "operation": "forecast_distribution",
                    "data": {"history": [float(x) for x in item["history"][j]], "horizon": 1, "levels": [quantile]},
                    "geometry": {"latency_limit": 20.0}}, registry=view)
        if r["abstention_state"] != "NONE":
            return None
        sizes[j] = max(1, math.ceil(r["output"]["quantiles"][f"{quantile:g}"][0]))
    return sizes


def arm_forecast_only(item, quantile):
    if not _ready(item):
        return {"state": "HISTORY_TOO_SHORT", "plan": None}
    sizes = _forecasts(item, quantile, registry())
    return {"state": "ANSWERED" if sizes else "STAGE_ABSTAINED",
            "plan": [r for r in round_robin(item["jobs"], item["k"]) if r] if sizes else None}


def arm_lpt_forecast(item, quantile):
    if not _ready(item):
        return {"state": "HISTORY_TOO_SHORT", "plan": None}
    sizes = _forecasts(item, quantile, registry())
    return {"state": "ANSWERED" if sizes else "STAGE_ABSTAINED",
            "plan": [r for r in lpt(sizes, item["k"]) if r] if sizes else None}


def arm_pack_only(item, _quantile):
    """bin_packing_min_bins on the canonical path, bisected over capacity, on each job's last observed duration."""
    from greg.cognition.cortex import reason
    if any(not item["history"][j] for j in item["jobs"]):
        return {"state": "HISTORY_TOO_SHORT", "plan": None}
    names = item["jobs"]
    sizes = [max(1, int(item["history"][j][-1])) for j in names]
    if item["k"] >= len(sizes):
        return {"state": "ANSWERED", "plan": [[j] for j in names]}
    view, lo, hi, best = registry(), max(sizes), sum(sizes), None
    while lo <= hi:
        mid = (lo + hi) // 2
        r = reason({"problem_id": f"f9p/{item['id']}/{mid}", "operation": "bin_packing_min_bins",
                    "data": {"item_sizes": sizes, "bin_capacity": mid}, "geometry": {"latency_limit": 20.0}},
                   registry=view)
        if r["abstention_state"] != "NONE":
            return {"state": "STAGE_ABSTAINED", "plan": None}
        packing = r["output"]["packing"]
        if len(packing) <= item["k"]:
            best, hi = packing, mid - 1
        else:
            lo = mid + 1
    return {"state": "ANSWERED", "plan": [[names[i] for i in runner] for runner in best]}


def arm_in_process(name, item):
    plan = lpt_median_plan(item) if name == "lpt_median" else round_robin(item["jobs"], item["k"])
    return {"state": "ANSWERED" if plan else "HISTORY_TOO_SHORT", "plan": [r for r in plan if r] if plan else None}


RUNNERS = {"routed": lambda i, q: arm_chain(i, q, False), "static": lambda i, q: arm_chain(i, q, True),
           "compiled": arm_compiled, "forecast_only": arm_forecast_only, "pack_only": arm_pack_only,
           "lpt_forecast": arm_lpt_forecast}


def run_item(item: dict, quantile: float, arms=None) -> dict:
    row = {k: item[k] for k in ("id", "run_id", "created_at", "k", "jobs")}
    fallback = fallback_plan(item)
    row["fallback_makespan"] = realized_makespan(fallback, item)
    row["hindsight"] = hindsight(item)
    row["arms"] = {}
    for name in arms or (*GREG_ARMS, *PRACTITIONERS):
        started = time.monotonic()
        try:
            rec = RUNNERS[name](item, quantile) if name in RUNNERS else arm_in_process(name, item)
        except Exception as exc:                                     # an arm that raises decides nothing
            rec = {"state": "ARM_EXCEPTION", "plan": None, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        rec["seconds"] = round(time.monotonic() - started, 4)
        plan = rec["plan"]
        if plan is None:
            rec.update(outcome="fallback", makespan=row["fallback_makespan"])
        elif not valid(plan, item):
            rec.update(outcome="wrong", makespan=row["fallback_makespan"])
        else:
            rec.update(outcome="decided", makespan=realized_makespan(plan, item))
        row["arms"][name] = rec
    return row


def run_items(items: list[dict], quantile: float, arms=None, workers: int = WORKERS) -> list[dict]:
    with cf.ProcessPoolExecutor(workers) as pool:
        return list(pool.map(run_item, items, [quantile] * len(items), [arms] * len(items)))


# ------------------------------------------------------------------ the rule
def sign_test(rows, a, b) -> dict:
    from math import comb
    wins = sum(r["arms"][a]["makespan"] < r["arms"][b]["makespan"] for r in rows)
    losses = sum(r["arms"][a]["makespan"] > r["arms"][b]["makespan"] for r in rows)
    n = wins + losses
    p = sum(comb(n, i) for i in range(wins, n + 1)) / 2 ** n if n else 1.0
    return {"wins": wins, "losses": losses, "ties": len(rows) - n, "p_one_sided": round(p, 6)}


def summarize(rows: list[dict], quantile: float) -> dict:
    arms = list(rows[0]["arms"])
    table = {a: {"total_makespan_s": sum(r["arms"][a]["makespan"] for r in rows),
                 "decided": sum(r["arms"][a]["outcome"] == "decided" for r in rows),
                 "fallback": sum(r["arms"][a]["outcome"] == "fallback" for r in rows),
                 "wrong": sum(r["arms"][a]["outcome"] == "wrong" for r in rows),
                 "median_s": round(statistics.median(r["arms"][a]["seconds"] for r in rows), 4)} for a in arms}
    hindsight_total = sum(r["hindsight"] for r in rows)
    best = min(CONSTITUENTS, key=lambda a: (table[a]["total_makespan_s"], a))
    test = sign_test(rows, "routed", best)
    conditions = {
        "LOWER_TOTAL_THAN_BEST_CONSTITUENT": table["routed"]["total_makespan_s"] < table[best]["total_makespan_s"],
        "NO_MORE_WRONG_PLANS": table["routed"]["wrong"] <= table[best]["wrong"],
        "SIGN_TEST": test["p_one_sided"] < ALPHA,
        "LATENCY": table["routed"]["median_s"] <= LATENCY_LIMIT_S
        and table["routed"]["median_s"] <= LATENCY_MULTIPLIER * max(table[best]["median_s"], 1e-9),
    }
    return {"items": len(rows), "runs": len({r["run_id"] for r in rows}), "static_quantile": quantile,
            "arms": table, "hindsight_total_makespan_s": hindsight_total, "best_constituent": best,
            "routed_vs_best_constituent": test, "conditions": conditions, "lift": all(conditions.values()),
            "reported_not_rule": {a: sign_test(rows, "routed", a) for a in (*PRACTITIONERS, "lpt_forecast", "static",
                                                                             "compiled") if a in table},
            "by_k": {k: {a: sum(r["arms"][a]["makespan"] for r in rows if r["k"] == k) for a in arms}
                     | {"hindsight": sum(r["hindsight"] for r in rows if r["k"] == k)} for k in RUNNER_COUNTS},
            "authority_created": False}


# ------------------------------------------------------------------ development, freeze, held-out
def development_runs() -> list[dict]:
    return load_runs(DEV)


def select_quantile(workers: int = WORKERS) -> dict:
    runs = development_runs()
    use = [r for r in runs if usable(r)][-SELECTION_RUNS:]
    prior = runs[:runs.index(use[0])]
    items = items_from(use, prior)
    totals = {}
    for q in QUANTILES:
        rows = run_items(items, q, arms=("static",), workers=workers)
        totals[f"{q:g}"] = {"total_makespan_s": sum(r["arms"]["static"]["makespan"] for r in rows),
                            "fallback": sum(r["arms"]["static"]["outcome"] != "decided" for r in rows)}
    chosen = min(QUANTILES, key=lambda q: (totals[f"{q:g}"]["total_makespan_s"], q))
    return {"partition": "development", "runs": [r["run_id"] for r in use], "items": len(items), "totals": totals,
            "chosen_quantile": chosen}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _versions() -> dict:
    from importlib.metadata import PackageNotFoundError, version
    out = {}
    for d in DISTRIBUTIONS:
        try:
            out[d] = version(d)
        except PackageNotFoundError:
            out[d] = None
    return out


def current_inputs() -> dict:
    return {"files": {p: _sha(ROOT / p) for p in FROZEN_FILES}, "distributions": _versions(),
            "python": sys.version.split()[0]}


def freeze() -> dict:
    manifest = {"schema": "greg-p6-v7-freeze/1", **current_inputs(),
                "note": "commit this file; the held-out window starts at the commit's committer time"}
    MANIFEST.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    return manifest


def _git(*args) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def freeze_commit() -> tuple[str, str]:
    """(commit, committer time) of the commit that added freeze-v7.json."""
    out = _git("log", "--diff-filter=A", "--format=%H %cI", "--", str(MANIFEST.relative_to(ROOT)))
    if not out:
        raise RuntimeError("freeze-v7.json is not committed")
    commit, when = out.splitlines()[-1].split()
    return commit, datetime.fromisoformat(when).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def heldout_gate() -> list[str]:
    frozen = json.loads(MANIFEST.read_text())
    now = current_inputs()
    problems = [f"{p} changed since the freeze" for p, h in frozen["files"].items() if now["files"].get(p) != h]
    problems += [f"{d} {now['distributions'].get(d)} != frozen {v}" for d, v in frozen["distributions"].items()
                 if now["distributions"].get(d) != v]
    dirty = _git("status", "--porcelain", "--", *FROZEN_FILES)
    if dirty:
        problems.append("frozen files are modified in the working tree")
    return problems


def heldout(out: Path, workers: int = WORKERS) -> dict:
    from cortex.evaluation.data import build_ci_jobs
    problems = heldout_gate()
    if problems:
        raise SystemExit("REFUSED: " + "; ".join(problems))
    prereg = json.loads(PREREG.read_text())
    commit, start = freeze_commit()
    end = (datetime.now(timezone.utc) - SETTLE).strftime("%Y-%m-%dT%H:%M:%SZ")
    doc = build_ci_jobs.build(start, end)
    usable_runs = [r for r in doc["runs"] if usable(r)]
    if len(usable_runs) < N_HELDOUT_RUNS:
        raise SystemExit(f"NOT_YET: {len(usable_runs)} usable runs since {start}; {N_HELDOUT_RUNS} are needed")
    HELDOUT.write_bytes(build_ci_jobs.encode(doc))
    dev_doc = build_ci_jobs.load(DEV)
    # runs created between the development window's end and the freeze: history only, never items
    bridge = build_ci_jobs.build(dev_doc["window"]["end"], start)
    BRIDGE.write_bytes(build_ci_jobs.encode(bridge))
    items = items_from(doc["runs"], dev_doc["runs"] + bridge["runs"], first=N_HELDOUT_RUNS)
    quantile = prereg["static_arm"]["quantile"]
    rows = run_items(items, quantile, workers=workers)
    result = {"schema": "greg-p6-v7-results/1", "freeze_commit": commit, "heldout_window": {"start": start, "end": end},
              "heldout_extract_sha256": _sha(HELDOUT), "bridge_extract_sha256": _sha(BRIDGE), "summary": summarize(rows, quantile), "rows": rows}
    out.mkdir(parents=True, exist_ok=True)
    (out / "results-v7.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--select", action="store_true")
    g.add_argument("--dev", type=Path)
    g.add_argument("--freeze", action="store_true")
    g.add_argument("--heldout", type=Path)
    ap.add_argument("--workers", type=int, default=WORKERS)
    a = ap.parse_args(argv)
    if a.select:
        print(json.dumps(select_quantile(a.workers), indent=1))
    elif a.dev:
        runs = development_runs()
        use = [r for r in runs if usable(r)][-SELECTION_RUNS:]
        prior = runs[:runs.index(use[0])]
        quantile = json.loads(PREREG.read_text())["static_arm"]["quantile"]
        rows = run_items(items_from(use, prior), quantile, workers=a.workers)
        a.dev.mkdir(parents=True, exist_ok=True)
        (a.dev / "development-v7.json").write_text(json.dumps({"summary": summarize(rows, quantile), "rows": rows},
                                                              indent=1, sort_keys=True) + "\n")
        print(json.dumps(summarize(rows, quantile), indent=1))
    elif a.freeze:
        print(json.dumps(freeze(), indent=1))
    else:
        print(json.dumps(heldout(a.heldout, a.workers)["summary"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
