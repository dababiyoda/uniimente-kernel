"""Mutual-value underwriting of a fixed-fee pilot from ordered evidence packets.

The question it answers is the founder's (December 13 build order, section 13): would GREG put its name
behind a pilot priced at a flat fee to resolve a buyer's exceptions, once it knows what the buyer's own
process already solves? A deal is worth proposing only when BOTH parties gain: the buyer's recovered value
must exceed the fee, and the fee must exceed our direct delivery cost. A margin for us that comes out of the
buyer's loss is a walk-away, not a sale.

Evidence arrives as packets, in order. Two kinds move the economics:

- ``pilot.record``: the loads, which of them carry an exception flag, the value of resolving one genuine
  exception, the fee and our direct delivery cost (labour included);
- ``incumbent.reconciliation``: the buyer's own system reporting loads it had already resolved before the
  pilot would start.

Everything else in a packet (a report's logo, layout, prose) is ignored and listed as ignored. A packet
replayed with the same ``event_id`` and the same economic content is a duplicate and changes nothing; the
same ``event_id`` with different economic content is a conflict and the underwriting refuses to decide.
A flag alone does not establish that work remains: until a reconciliation has been seen, the verdict is
CONDITIONAL, never a go.

Money is in integer cents. Nothing here contacts, bills or commits anyone: the output is a decision record
for the founder. Underwriting is WealthMachine's domain; this is the kernel-side rehearsal of the rule until
the organ carries it, and it grants no authority.
"""
from __future__ import annotations

from provenance.digests import sha256_json as _digest

SCHEMA = "greg-pilot-underwriting/1"
ECONOMIC = {
    "pilot.record": ("loads", "value_per_case_cents", "fee_cents", "delivery_cost_cents"),
    "incumbent.reconciliation": ("resolved_load_ids",),
}


class UnderwritingError(ValueError):
    pass


def _economic(packet: dict) -> dict:
    kind = packet.get("kind")
    if kind not in ECONOMIC:
        raise UnderwritingError(f"unknown packet kind {kind!r}")
    if not isinstance(packet.get("event_id"), str) or not packet["event_id"]:
        raise UnderwritingError("every packet needs an event_id")
    missing = [f for f in ECONOMIC[kind] if f not in packet]
    if missing:
        raise UnderwritingError(f"{packet['event_id']}: missing {missing}")
    content = {f: packet[f] for f in ECONOMIC[kind]}
    if kind == "pilot.record":
        for f in ("value_per_case_cents", "fee_cents", "delivery_cost_cents"):
            if type(content[f]) is not int or content[f] < 0:
                raise UnderwritingError(f"{packet['event_id']}: {f} must be a non-negative integer (cents)")
        ids = [load.get("load_id") for load in content["loads"]]
        if len(set(ids)) != len(ids) or not all(isinstance(i, str) for i in ids):
            raise UnderwritingError(f"{packet['event_id']}: load ids must be unique strings")
        content["loads"] = sorted(({"load_id": l["load_id"], "exception": bool(l.get("exception"))}
                                   for l in content["loads"]), key=lambda l: l["load_id"])
    else:
        ids = content["resolved_load_ids"]
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            raise UnderwritingError(f"{packet['event_id']}: resolved_load_ids must be a list of load ids")
        content["resolved_load_ids"] = sorted(set(ids))
    return content


def underwrite(packets: list[dict]) -> dict:
    applied, duplicates, ignored, seen = [], [], [], {}
    record, resolved, reconciled = None, set(), False
    for packet in packets:
        content = _economic(packet)
        event = packet["event_id"]
        if event in seen:
            if seen[event] != _digest(content):
                raise UnderwritingError(f"{event}: replayed with different economic content; refusing to decide")
            duplicates.append(event)
            continue
        seen[event] = _digest(content)
        applied.append(event)
        ignored += [f"{event}:{k}" for k in sorted(packet) if k not in ECONOMIC[packet["kind"]]
                    and k not in ("kind", "event_id")]
        if packet["kind"] == "pilot.record":
            if record is not None:
                raise UnderwritingError(f"{event}: a second pilot record; one decision per pilot")
            record = content
        else:
            reconciled = True
            resolved |= set(content["resolved_load_ids"])
    if record is None:
        raise UnderwritingError("no pilot.record: nothing to underwrite")

    known = {l["load_id"] for l in record["loads"]}
    unknown = sorted(resolved - known)
    if unknown:
        raise UnderwritingError(f"reconciliation names loads the record does not hold: {unknown}")
    flagged = sorted(l["load_id"] for l in record["loads"] if l["exception"])
    eligible = [i for i in flagged if i not in resolved]
    value, fee, cost = record["value_per_case_cents"], record["fee_cents"], record["delivery_cost_cents"]
    benefit = len(eligible) * value
    buyer_net, contribution = benefit - fee, fee - cost
    # The fee range in which both parties strictly gain: cost < fee < benefit.
    mutual = {"min_exclusive_cents": cost, "max_exclusive_cents": benefit} if benefit - cost > 1 else None
    need = fee // value + 1 if value else None       # cases needed for the buyer to strictly gain at this fee
    if not reconciled:
        verdict, why = "CONDITIONAL", ("an exception flag does not establish that work remains; no reconciliation "
                                       "from the buyer's own process has been seen")
    elif buyer_net > 0 and contribution > 0:
        verdict, why = "PROPOSE", "both parties gain at this fee; the founder decides whether to offer it"
    else:
        losers = [p for p, v in (("buyer", buyer_net), ("us", contribution)) if v <= 0]
        verdict = "WALK_AWAY"
        why = (f"at this fee {' and '.join(losers)} would not gain; "
               + ("no fee leaves both parties better off" if mutual is None
                  else f"a fee strictly between {cost} and {benefit} cents would"))
    economics = {"flagged": len(flagged), "resolved_by_incumbent": len(set(flagged) & resolved),
                 "eligible": len(eligible), "eligible_load_ids": eligible,
                 "buyer_benefit_cents": benefit, "fee_cents": fee, "buyer_net_cents": buyer_net,
                 "delivery_cost_cents": cost, "our_contribution_cents": contribution,
                 "cash_collected_cents": 0}
    return {"schema": SCHEMA, "verdict": verdict, "reason": why, "economics": economics,
            "mutual_fee_range": mutual,
            "reopen_when": (f"verified incremental resolutions exceed {need - 1} at {value} cents each and the "
                            f"buyer's recoverable value exceeds our delivery cost of {cost} cents"
                            if need is not None else "a positive value per resolved case is established"),
            "basis_digest": _digest({"record": record, "resolved": sorted(resolved), "reconciled": reconciled}),
            "applied_events": applied, "duplicate_events": duplicates, "ignored_fields": ignored,
            "authority_created": False}
