"""The founder-mode acceptance driver: every predicated path node judged by one rule on one body (MU-G, S57.A4).

    greg acceptance --path [--node N3 ...]

Read-only. It runs the exit predicate of each node ``greg/path.json`` gives one, in path order, and answers per node:

    ACCEPTED            the path itself counts it: the predicate is met at the founder tier and every earlier node is
    MET_AHEAD           met at the founder tier while an earlier node is not; reported, never counted
    AWAITING_EXTERNAL   met at the founder tier, but the node's gate needs recorded external evidence as well
    REFUSED             the structure is there and it is not the founder's: ``why`` names each reason
    NOT_YET             the closure is not on this ledger; ``missing`` is the predicate's own account
    NO_PREDICATE        nothing can measure it yet, so it is never accepted

The same command judges a rehearsal and the founder's device. ``refusals`` are the driver's own checks of the body
(rehearsal body, no passphrase-attested key, no first-body designation, a ledger chain that does not verify). They
do not rely on the predicates: a predicate that reported ``met`` on a refused body is overruled here and the row says
so, so one weakened predicate cannot accept a rehearsal. A node added to the path is judged without a change here.

It signs, asks, starts and grants nothing, and it moves nothing: ``greg path`` alone says where the path stops. A
ledger shows which enrolled key signed, not who held it; ``limits`` repeats that on every report.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

from greg import metrics
from greg import path as devpath

KIND = "greg-path-acceptance/1"
ACCEPTED, MET_AHEAD, AWAITING_EXTERNAL = "ACCEPTED", "MET_AHEAD", "AWAITING_EXTERNAL"
REFUSED, NOT_YET, NO_PREDICATE = "REFUSED", "NOT_YET", "NO_PREDICATE"
EXIT = {"accepted": 0, "not_yet": 1, "refused": 2}
NO_ATTESTED_KEY = metrics.NOT_FOUNDER_TIER
NOT_DESIGNATED = ("no founder-signed first-body designation is on this ledger: greg body designate --key "
                  "~/.greg-founder.pem")
BROKEN_CHAIN = "the ledger's hash chain does not verify, so nothing on it can be accepted"
LIMITS = ("ledger evidence only: it shows which enrolled key signed, not that Alfonso held it or that the machine is "
          "his")
GAP_FIELDS = ("missing", "incomplete", "closest_closure", "not_yet_measurable")


def refusals(journal, enrolled: list) -> list[str]:
    """Why nothing on this body can be the founder's acceptance, read without asking any predicate."""
    why = []
    if not journal.ledger.verify_chain()[0]:
        why.append(BROKEN_CHAIN)
    if metrics.rehearsal_body(journal):
        why.append(metrics.REHEARSAL_BODY)
    else:
        at_tier = any(row["tier"] == metrics.FOUNDER_TIER for row in metrics.founder_tier(journal).values())
        # A mission an earlier, attested key signed stays the founder's after he rotates keys.
        if not at_tier and not metrics.tier_status(journal, enrolled)["attested"]:
            why.append(NO_ATTESTED_KEY)
    if not any(e.payload.get("purpose") == "first_founder_body" for e in journal.replay("body.designated")):
        why.append(NOT_DESIGNATED)
    return why


def _row(node: dict, measured: dict, refused: list[str], achieved: list) -> dict:
    row = {"id": node["id"], "title": node["title"], "predicate": node.get("predicate"),
           "evidence_level": measured.get("evidence_level", "NONE")}
    if not node.get("predicate"):
        return {**row, "verdict": NO_PREDICATE, "why": [measured["not_yet_measurable"]]}
    level = measured.get("evidence_level")
    claimed, founders = measured.get("met") is True, level == metrics.FOUNDER_TIER
    if claimed and founders and not refused:
        if node["id"] in achieved:
            return {**row, "verdict": ACCEPTED}
        if measured.get("external_gate"):
            return {**row, "verdict": AWAITING_EXTERNAL, "why": [measured["external_gate"]]}
        return {**row, "verdict": MET_AHEAD, "why": ["an earlier node on the path is not accepted yet"]}
    if claimed or measured.get("structurally_met"):
        why = list(refused)
        why += sorted(set((measured.get("not_founder_tier") or {}).values()) - set(why))
        if claimed:
            why.append(f"{node['predicate']} reported met at {level}; overruled by the driver")
        return {**row, "verdict": REFUSED, "why": why, "overruled_predicate": claimed,
                "missions": sorted(measured.get("not_founder_tier") or {})}
    return {**row, "verdict": NOT_YET,
            "missing": {k: measured[k] for k in GAP_FIELDS if measured.get(k)} or {"value": measured.get("value", 0)},
            "next": node.get("smallest_next_build")}


def judge(journal, enrolled: list, nodes: list[str] | None = None, data: dict | None = None) -> dict:
    """Every predicated node's acceptance on this ledger (all of them, or the ones named in ``nodes``)."""
    data = data or devpath.load()
    ledger_nodes = [n for n in data["nodes"] if n["evidence_source"] != "repository"]
    unknown = sorted(set(nodes or []) - {n["id"] for n in ledger_nodes})
    if unknown:
        raise devpath.PathError(f"no body acceptance for {unknown}; known: {[n['id'] for n in ledger_nodes]}")
    refused = refusals(journal, enrolled)
    achieved, active, measurements = devpath._walk(journal, data)
    rows = [_row(n, measurements[n["id"]], refused, achieved) for n in ledger_nodes if not nodes or n["id"] in nodes]
    judged = [r for r in rows if r["predicate"]]
    if refused or any(r["verdict"] == REFUSED for r in judged):
        result = "refused"
    else:
        result = "accepted" if judged and all(r["verdict"] == ACCEPTED for r in rows) else "not_yet"
    return {"kind": KIND, "result": result, "founder_mode": not refused, "refusals": refused, "nodes": rows,
            "accepted": [r["id"] for r in rows if r["verdict"] == ACCEPTED],
            "path_stops_at": None if active is None else active["id"], "ledger_head": journal.ledger.head,
            "limits": LIMITS, "authority_created": False}


def report(home: str | Path, nodes: list[str] | None = None) -> dict:
    """``judge`` on one body, with the commit of the code that judged it."""
    from greg.acceptance import _code
    from greg.body import Layout, observe, status
    layout = Layout(home)
    st = status(home)
    with observe(home, actor="spiffe://uniimente.internal/greg/path-acceptance-reader") as journal:
        out = judge(journal, list(st["security"]["founder_keys_enrolled"]), nodes)
    return {**out, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "body_id": st["body_id"],
            "home": str(layout.home), "code": _code(layout.home)}


def main(home: str | Path, nodes: list[str] | None = None) -> int:
    from greg.body import Layout
    result = report(home, nodes)
    config = json.loads(Layout(home).config.read_text())
    folder = Path(config.get("deliver_root") or Path(home) / "deliveries") / "acceptance"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / ("path-" + result["at"].replace(":", "") + ".json")
    path.write_text(json.dumps(result, indent=1, default=str))
    print(json.dumps({**result, "kept_at": str(path)}, indent=1, default=str))
    return EXIT[result["result"]]
