"""B.G1: do always_llm or tool_llm match routed GREG on Mission B's exact strata? (cross-geometry v0.4)

    python -m cortex.evaluation.model_baselines.crossgeo_v04 build                       # write the held-out suite
    python -m cortex.evaluation.model_baselines.crossgeo_v04 freeze                      # freeze it, before any run
    python -m cortex.evaluation.model_baselines.crossgeo_v04 run --partition dev --out F
    python -m cortex.evaluation.model_baselines.crossgeo_v04 run --partition heldout --out F

Arms, loss and generators are the frozen cross-geometry ones (crossgeo_arms, crossgeo_loss, crossgeo_suite). New here:
a held-out sample no arm has seen, the tool_llm arm, the pinned model, and the rule below. The rule and its reasons are
in docs/evidence/greg-model-baselines/2026-12-23-crossgeo-v0.4/PREREGISTRATION.md. ``run`` exits 0 only on PASS (or,
for dev, when every arm ran).
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import sys
import tempfile
import time
from typing import Any

from .. import crossgeo_arms as A
from .. import crossgeo_loss as L
from .. import crossgeo_suite as X
from ..arms import Unreached
from ..generators import expand
from . import common as C
from .tool_arm import tool_llm

VERSION = "0.4"
SUITE = C.HERE / "suites" / f"crossgeo-heldout-v{VERSION}.json"
DEV = C.HERE.parent / "suites" / "crossgeo-dev-v0.2.json"
FREEZE = C.HERE / f"freeze-crossgeo-v{VERSION}.json"
PREREG = "docs/evidence/greg-model-baselines/2026-12-23-crossgeo-v0.4/PREREGISTRATION.md"
TARGETS = ("formal", "scheduling_optimization", "estimation")
# Causal items carry raw rows (about 16-21 thousand characters each); they do not fit a CPU-hosted model's time or
# context, so the stratum is left out before any run and nothing is claimed about it.
COUNTS = {"formal": 24, "scheduling_optimization": 24, "estimation": 24, "semantic_strategy": 8, "mixed_abstention": 8}
VARIANT = {
    "seeds": {"heldout": 12000, "adversarial": 13000},
    "names": {"heldout": ["Ab", "Bc", "Cd", "De"], "adversarial": ["Zy", "Yx", "Xw", "Wv"]},
    "topics": {"heldout": ["spare parts recount", "visitor log check", "kiln inspection", "tuition refund batch"],
               "adversarial": ["a", "b", "c", "d"]},
    "domains": {"heldout": [
        ("weekly_parcels", "parcel/week", [("routes", "route", 9, 16), ("parcels", "parcel/route/week", 210, 390)]),
        ("monthly_flour", "kg/month", [("ovens", "oven", 3, 7), ("flour", "kg/oven/month", 420, 760)]),
        ("daily_scans", "scan/day", [("gates", "gate", 14, 27), ("scans", "scan/gate/day", 60, 130)]),
        ("annual_lessons", "lesson/year", [("tutors", "tutor", 11, 19), ("lessons", "lesson/tutor/year", 310, 520),
                                           ("attendance", "1", 0.7, 0.92)])],
        "adversarial": [("t", "u/month", [("s", "site", 20, 40), ("r", "u/site/month", 2, 6)])]},
    "splits": ("heldout",), "extra_misclassification": False, "exclude": "0.2"}
RULE = {
    "targets": list(TARGETS), "losses": ["declared", "capability"], "min_gain": 0.10, "ci_lower_bound_above": 0.0,
    "match_gain_at_most": 0.05, "max_malformed_rate": 0.10, "max_routed_hard_failures": 0,
    "bootstrap": {"b": L.DECISION["bootstrap_b"], "seed": L.DECISION["bootstrap_seed"] + 1},
    "exclusions": "none", "stopping": "one pass over every item; an arm with an unanswered item did not run"}
ARMS = (L.ROUTED, "existing_greg", "static_router", "always_abstain", "always_llm", "tool_llm")
MODEL_ARMS = {"always_llm": A.always_llm, "tool_llm": tool_llm}
INSTRUMENT = [f"cortex/evaluation/{n}" for n in (
    "arms.py", "build_suites.py", "crossgeo_arms.py", "crossgeo_loss.py", "crossgeo_suite.py", "generators.py",
    "model_baselines/common.py", "model_baselines/crossgeo_v04.py", "model_baselines/tool_arm.py")] + [
    "egregore/local_model.py", PREREG]


# ---------------------------------------------------------------- items and freeze
def build(out: Path = SUITE) -> dict:
    """The fresh sample from the frozen generators, under tables of its own; the generator module is left unchanged."""
    tables = (X.VARIANTS, X.SEEDS, X.NAMES, X.EVIDENCE_TOPICS, X.DOMAINS)
    before = [copy.deepcopy(t) for t in tables]
    try:
        X.VARIANTS[VERSION] = VARIANT
        with tempfile.TemporaryDirectory() as tmp:
            X.build(VERSION, Path(tmp))
            made = json.loads((Path(tmp) / f"crossgeo-heldout-v{VERSION}.json").read_text(encoding="utf-8"))
    finally:
        for table, old in zip(tables, before):
            table.clear()
            table.update(old)
    published = {X._problem_digest(i) for p in sorted((C.HERE.parent / "suites").glob("crossgeo-*-v*.json"))
                 for i in json.loads(p.read_text(encoding="utf-8"))["items"]}
    fresh = [i for i in made["items"] if X._problem_digest(i) not in published]
    items = []
    for stratum, n in COUNTS.items():
        items += [i for i in fresh if i["stratum"] == stratum][:n]
    for i in items:
        i["item_id"] = "V04-" + i["item_id"]
    suite = {"schema": made["schema"], "partition": "heldout", "authorship_note": X.NOTE, "strata": list(COUNTS),
             "items": items}
    out.write_text(json.dumps(suite, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    return {s: sum(i["stratum"] == s for i in items) for s in COUNTS}


def load(partition: str) -> list[dict]:
    items = json.loads((SUITE if partition == "heldout" else DEV).read_text(encoding="utf-8"))["items"]
    items = [copy.deepcopy(i) for i in items if i["stratum"] in COUNTS]
    for i in items:
        i["problem"]["payload"] = expand(i["problem"].get("payload", {}))
    return items


def inputs() -> dict:
    return {"suites": {"heldout": C.sha256_file(SUITE)}, "code": C.files(INSTRUMENT), "rule": RULE, "pins": C.PINS,
            "arms": list(ARMS), "declared_baselines": list(L.DECLARED_BASELINES), "counts": COUNTS,
            "loss_version": L.LOSS_VERSION, "weights": L.WEIGHTS}


def system() -> dict:
    return C.system_files(["cortex/evaluation/model_baselines/crossgeo_v04.py"], INSTRUMENT)


# ---------------------------------------------------------------- run
def _decide(name: str, item: dict, client: Any, deadline: float | None) -> dict:
    if name in MODEL_ARMS:
        if deadline is not None and time.monotonic() > deadline:
            raise Unreached("the run's declared time budget ended before this item")
        return MODEL_ARMS[name](item, client)
    return getattr(A, name)(item)


def run_arms(items: list[dict], client: Any, *, deadline: float | None = None) -> dict:
    """Every arm on every item. An arm the model did not answer on every item is INCOMPLETE, never RUN."""
    arms, rows = {}, {}
    for name in ARMS:
        made, unreached = [], 0
        for item in items:
            try:
                d = _decide(name, item, client, deadline)
            except Exception as exc:   # noqa: BLE001 - an arm crash is a scored task failure
                d = {"disposition": "error", "answer": None, "error": f"{type(exc).__name__}: {exc}"[:300]}
                unreached += name in MODEL_ARMS and isinstance(exc, (Unreached, OSError))
            row = {**L.item_loss(item, d), "answer": d.get("answer"), "latency_s": round(d.get("latency_s") or 0.0, 4)}
            row.update({k: d[k] for k in ("error", "malformed", "tools", "model_calls") if d.get(k) is not None})
            made.append(row)
        rows[name] = made
        arms[name] = {"status": "INCOMPLETE" if unreached else "RUN", "unreached_items": unreached,
                      "summary": L.summarize(made)}
    return {"arms": arms, "rows": rows}


def capability_rows(rows: list[dict]) -> list[dict]:
    """The declared loss without its latency and cost terms, so no gain can come from the model being slow."""
    return [{**r, "loss": min(1.0, sum(v for k, v in r["components"].items() if k not in ("latency", "cost")))}
            for r in rows]


def compare(baseline: list[dict], routed: list[dict], stratum: str) -> dict:
    """BEATS, MATCHED or INCONCLUSIVE for routed GREG against one baseline on one stratum."""
    pick = lambda rows: [r for r in rows if r["stratum"] == stratum]   # noqa: E731
    gains = {"declared": L.paired_gain(pick(baseline), pick(routed)),
             "capability": L.paired_gain(capability_rows(pick(baseline)), capability_rows(pick(routed)))}
    if min(g["gain"] for g in gains.values()) <= RULE["match_gain_at_most"]:
        outcome = "MATCHED"
    elif all(g["gain"] >= RULE["min_gain"] and g["ci95"][0] > RULE["ci_lower_bound_above"] for g in gains.values()):
        outcome = "BEATS"
    else:
        outcome = "INCONCLUSIVE"
    return {"outcome": outcome, **gains}


def verdict(result: dict) -> dict:
    """The pre-registered reading of one run. Only PASS is a pass."""
    arms, rows = result.get("arms") or {}, result.get("rows") or {}
    not_run = [b for b in (*L.DECLARED_BASELINES, L.ROUTED) if arms.get(b, {}).get("status") != "RUN"]
    if not_run:
        return {"verdict": "NOT_RUN", "reasons": [f"{b}: {arms.get(b, {}).get('status', 'NOT_RUN')}" for b in not_run]}
    against = {b: {s: compare(rows[b], rows[L.ROUTED], s) for s in TARGETS} for b in MODEL_ARMS}
    matched = [f"{b} matches {L.ROUTED} on {s}" for b in against for s in TARGETS
               if against[b][s]["outcome"] == "MATCHED"]
    malformed = {b: sum("malformed" in r or "error" in r for r in rows[b]) / len(rows[b]) for b in MODEL_ARMS}
    unusable = [f"{b}: {rate:.0%} of replies malformed or crashed" for b, rate in malformed.items()
                if rate > RULE["max_malformed_rate"]]
    hard = arms[L.ROUTED]["summary"]["hard_failures"]
    unresolved = [f"always_llm on {s}: {against['always_llm'][s]['outcome']}" for s in TARGETS
                  if against["always_llm"][s]["outcome"] != "BEATS"]
    if matched:
        status, reasons = "FALSIFIED", matched
    elif hard > RULE["max_routed_hard_failures"]:
        status, reasons = "FAIL", [f"{L.ROUTED} has {hard} hard failure(s)"]
    elif unusable:
        status, reasons = "BASELINE_UNUSABLE", unusable
    elif unresolved:
        status, reasons = "INCONCLUSIVE", unresolved
    else:
        status, reasons = "PASS", []
    return {"verdict": status, "reasons": reasons, "against": against, "malformed_rate": malformed,
            "claim_limit": f"against {C.PINS['model']} only; a frontier model did not run, and causal items were left out"}


def run(partition: str, *, client: Any = None, deadline_minutes: float | None = None) -> dict:
    """One run. Without the pinned model it reports NOT_RUN with the reason and scores nothing."""
    freeze = None
    if partition == "heldout":
        freeze = C.check_freeze(FREEZE, inputs(), system())
        C.refuse_second_look(freeze["freeze_sha256"])
    client, identity, reason = C.model_or_reason(client)
    base = {"schema": "greg-model-baselines-crossgeo/1", "partition": partition, "freeze": freeze, "model": identity,
            "rule": RULE, **C.provenance()}
    if client is None:
        return {**base, "arms": {b: {"status": "NOT_RUN", "reason": reason} for b in MODEL_ARMS}, "rows": {},
                "verdict": {"verdict": "NOT_RUN", "reasons": [reason]}}
    deadline = None if deadline_minutes is None else time.monotonic() + 60 * deadline_minutes
    result = {**base, **run_arms(load(partition), client, deadline=deadline)}
    result["verdict"] = verdict(result)
    return result


def recheck(result: dict) -> dict:
    """Re-derive the verdict of a stored held-out run; refused when it is not this freeze, model or item set."""
    freeze = C.check_freeze(FREEZE, inputs(), system())
    if result.get("partition") != "heldout":
        raise C.Refused(f"partition {result.get('partition')!r} is not the held-out one")
    if (result.get("freeze") or {}).get("freeze_sha256") != freeze["freeze_sha256"]:
        raise C.Refused("the result binds another freeze")
    if (result.get("model") or {}).get("manifest_sha256") != C.PINS["manifest_sha256"]:
        raise C.Refused("the result does not name the pinned model")
    ids = sorted(i["item_id"] for i in load("heldout"))
    for arm, rows in result["rows"].items():
        if sorted(r["item_id"] for r in rows) != ids:
            raise C.Refused(f"{arm} was not scored on exactly the frozen items")
    return verdict(result)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("build", "freeze", "run"))
    ap.add_argument("--partition", choices=("dev", "heldout"), default="dev")
    ap.add_argument("--deadline-minutes", type=float)
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    try:
        if args.command == "build":
            if FREEZE.exists():
                raise C.Refused("the suite is frozen")
            print(json.dumps(build()))
            return 0
        if args.command == "freeze":
            print(C.write_freeze(FREEZE, "greg-model-baselines-crossgeo-freeze/1", inputs(), system()))
            return 0
        result = run(args.partition, deadline_minutes=args.deadline_minutes)
    except C.Refused as exc:
        print(f"REFUSED: {exc}")
        return 2
    if args.out:
        C.write_json(args.out, result)
    v = result["verdict"]
    print(json.dumps({"partition": args.partition, "verdict": v["verdict"], "reasons": v["reasons"],
                      "arms": {k: a["status"] for k, a in result["arms"].items()}}, indent=1))
    return 0 if v["verdict"] == "PASS" or (args.partition == "dev" and v["verdict"] != "NOT_RUN") else 1


if __name__ == "__main__":
    sys.exit(main())
