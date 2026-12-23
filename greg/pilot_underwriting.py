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

The units are domain-neutral: a record lists either ``loads`` (``load_id``; a freight pilot) or ``cases``
(``case_id``; any other exception queue, such as warranty claims), and its reconciliation names the same unit
(``resolved_load_ids`` or ``resolved_case_ids``). A freight record keeps exactly the content, and so the basis, it
had before cases were added.

A case may carry its own ``value_cents`` (then the record needs no ``value_per_case_cents``). None means that the
evidence states no value for it. If the decision turns on such a case the verdict is ABSTAIN: a value is asked for,
never estimated. A ``domain.records`` packet is a buyer's own export, read into a record by greg/pilot_domains.py.
An export has errors, so what it flags is a lead: PROPOSE then needs the buyer to have confirmed cases worth more
than the fee (``case.confirmation``). The decision names the fewest that would settle it, largest first.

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

from greg import pilot_domains
from provenance.digests import sha256_json as _digest

SCHEMA = "greg-pilot-underwriting/1"
UNITS = {"loads": "load_id", "cases": "case_id"}                  # unit list -> its id field
RESOLVED = {"resolved_load_ids": "loads", "resolved_case_ids": "cases"}
MONEY = ("value_per_case_cents", "fee_cents", "delivery_cost_cents")
CONFIRMATION = ("confirmed_case_ids", "refuted_case_ids")
KINDS = ("pilot.record", "incumbent.reconciliation", "case.confirmation")


class UnderwritingError(ValueError):
    pass


def _fields(packet: dict) -> tuple[str, ...]:
    """The economic fields of this packet: its one unit list (or resolved list) and, for a record, its money."""
    kind = packet.get("kind")
    if kind not in KINDS:
        raise UnderwritingError(f"unknown packet kind {kind!r}")
    if kind == "case.confirmation":
        return CONFIRMATION
    names = UNITS if kind == "pilot.record" else RESOLVED
    present = [n for n in names if n in packet]
    if len(present) != 1:
        raise UnderwritingError(f"{packet.get('event_id')}: a {kind} names exactly one of {sorted(names)}")
    if kind != "pilot.record":
        return (present[0],)
    items = packet[present[0]]
    valued = isinstance(items, list) and items and all(isinstance(x, dict) and "value_cents" in x for x in items)
    return (present[0], *(MONEY[1:] if valued else MONEY))


def _economic(packet: dict) -> dict:
    fields = _fields(packet)
    if not isinstance(packet.get("event_id"), str) or not packet["event_id"]:
        raise UnderwritingError("every packet needs an event_id")
    missing = [f for f in fields if f not in packet]
    if missing:
        raise UnderwritingError(f"{packet['event_id']}: missing {missing}")
    content = {f: packet[f] for f in fields}
    if packet["kind"] == "pilot.record":
        for f in fields[1:]:
            if type(content[f]) is not int or content[f] < 0:
                raise UnderwritingError(f"{packet['event_id']}: {f} must be a non-negative integer (cents)")
        unit = fields[0]
        key = UNITS[unit]
        if not isinstance(content[unit], list) or not all(isinstance(x, dict) for x in content[unit]):
            raise UnderwritingError(f"{packet['event_id']}: {unit} must be a list of objects")
        ids = [x.get(key) for x in content[unit]]
        if len(set(ids)) != len(ids) or not all(isinstance(i, str) for i in ids):
            raise UnderwritingError(f"{packet['event_id']}: {key}s must be unique strings")
        own = "value_per_case_cents" not in fields
        for x in content[unit] if own else ():
            if x["value_cents"] is not None and (type(x["value_cents"]) is not int or x["value_cents"] < 0):
                raise UnderwritingError(f"{packet['event_id']}: value_cents is a non-negative integer or null")
        content[unit] = sorted(({key: x[key], "exception": bool(x.get("exception")),
                                 **({"value_cents": x["value_cents"]} if own else {})}
                                for x in content[unit]),
                               key=lambda x: x[key])
    else:
        for name in fields:
            ids = content[name]
            if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
                raise UnderwritingError(f"{packet['event_id']}: {name} must be a list of ids")
            content[name] = sorted(set(ids))
        if len(fields) > 1 and set(content[fields[0]]) & set(content[fields[1]]):
            raise UnderwritingError(f"{packet['event_id']}: a case is both confirmed and refuted")
    return content


def underwrite(packets: list[dict]) -> dict:
    applied, duplicates, ignored, seen = [], [], [], {}
    record, resolved, reconciled, units = None, set(), False, set()
    exported, said = False, {name: set() for name in CONFIRMATION}
    for packet in packets:
        if packet.get("kind") == "domain.records":
            exported = True
            try:
                packet = pilot_domains.as_record(packet)
            except ValueError as exc:
                raise UnderwritingError(f"{packet.get('event_id')}: {exc}") from None
        content = _economic(packet)
        event = packet["event_id"]
        if event in seen:
            if seen[event] != _digest(content):
                raise UnderwritingError(f"{event}: replayed with different economic content; refusing to decide")
            duplicates.append(event)
            continue
        seen[event] = _digest(content)
        applied.append(event)
        ignored += [f"{event}:{k}" for k in sorted(packet) if k not in content and k not in ("kind", "event_id")]
        if packet["kind"] == "pilot.record":
            if record is not None:
                raise UnderwritingError(f"{event}: a second pilot record; one decision per pilot")
            record = content
        elif packet["kind"] == "case.confirmation":
            for name in CONFIRMATION:
                said[name] |= set(content[name])
        else:
            reconciled = True
            (name, ids), = content.items()
            units.add(RESOLVED[name])
            resolved |= set(ids)
    if record is None:
        raise UnderwritingError("no pilot.record: nothing to underwrite")

    unit = next(u for u in UNITS if u in record)
    key = UNITS[unit]
    if units - {unit}:
        raise UnderwritingError(f"a reconciliation names {sorted(units - {unit})} but the record lists {unit}")
    known = {x[key] for x in record[unit]}
    confirmed, refuted = (said[name] for name in CONFIRMATION)
    if (confirmed | refuted) - known or confirmed & refuted:
        raise UnderwritingError(f"a confirmation names {unit} the record does not hold, or contradicts an earlier one")
    unknown = sorted(resolved - known)
    if unknown:
        raise UnderwritingError(f"reconciliation names {unit} the record does not hold: {unknown}")
    flagged = sorted(x[key] for x in record[unit] if x["exception"])
    eligible = [i for i in flagged if i not in resolved and i not in refuted]
    value, fee, cost = record.get("value_per_case_cents"), record["fee_cents"], record["delivery_cost_cents"]
    values = {x[key]: x.get("value_cents", value) for x in record[unit]}
    unvalued = [i for i in eligible if values[i] is None]
    benefit = sum(values[i] or 0 for i in eligible)      # what the evidence supports; an unvalued case adds nothing
    buyer_net, contribution = benefit - fee, fee - cost
    proven = sum(values[i] or 0 for i in eligible if i in confirmed)
    ask = []                                            # the fewest further cases that would prove the buyer's gain
    for i in sorted((i for i in eligible if i not in confirmed and values[i]), key=lambda i: (-values[i], i)):
        if proven + sum(values[j] for j in ask) > fee:
            break
        ask.append(i)
    # The fee range in which both parties strictly gain: cost < fee < benefit.
    mutual = {"min_exclusive_cents": cost, "max_exclusive_cents": benefit} if benefit - cost > 1 else None
    need = fee // value + 1 if value else None       # cases needed for the buyer to strictly gain at this fee
    if not reconciled:
        verdict, why = "CONDITIONAL", ("an exception flag does not establish that work remains; no reconciliation "
                                       "from the buyer's own process has been seen")
    elif unvalued and buyer_net <= 0 and contribution > 0:
        verdict, why = "ABSTAIN", (f"{len(unvalued)} of {len(eligible)} remaining cases have no value in the evidence, "
                                   "and the decision turns on it; GREG does not estimate it")
    elif buyer_net > 0 and contribution > 0 and exported and ask:
        verdict, why = "CONDITIONAL", (f"an export flags {len(eligible)} cases; the buyer has confirmed {proven} of the "
                                       f"more than {fee} cents that would show it gains. Ask it to confirm {len(ask)} "
                                       "named cases")
    elif buyer_net > 0 and contribution > 0:
        verdict, why = "PROPOSE", "both parties gain at this fee; the founder decides whether to offer it"
    else:
        losers = [p for p, v in (("buyer", buyer_net), ("us", contribution)) if v <= 0]
        verdict = "WALK_AWAY"
        why = (f"at this fee {' and '.join(losers)} would not gain; "
               + ("no fee leaves both parties better off" if mutual is None
                  else f"a fee strictly between {cost} and {benefit} cents would"))
    economics = {"flagged": len(flagged), "resolved_by_incumbent": len(set(flagged) & resolved),
                 "eligible": len(eligible), f"eligible_{key}s": eligible,
                 "buyer_benefit_cents": benefit, "fee_cents": fee, "buyer_net_cents": buyer_net,
                 "delivery_cost_cents": cost, "our_contribution_cents": contribution,
                 "cash_collected_cents": 0, **({"cases_without_a_value": unvalued} if unvalued else {}),
                 **({"confirmed_value_cents": proven, "confirm_next": ask} if exported and verdict == "CONDITIONAL"
                    and reconciled else {})}
    return {"schema": SCHEMA, "verdict": verdict, "reason": why, "economics": economics,
            "mutual_fee_range": mutual,
            "reopen_when": (f"verified incremental resolutions exceed {need - 1} at {value} cents each and the "
                            f"buyer's recoverable value exceeds our delivery cost of {cost} cents"
                            if need is not None else
                            "a positive value per resolved case is established" if value is not None or unvalued else
                            f"verified recoverable value exceeds the fee of {fee} cents"),
            "basis_digest": _digest({"record": record, "resolved": sorted(resolved), "reconciled": reconciled,
                                     **({"exported": True, "confirmed": sorted(confirmed), "refuted": sorted(refuted)}
                                        if exported or confirmed or refuted else {})}),
            "applied_events": applied, "duplicate_events": duplicates, "ignored_fields": ignored,
            "authority_created": False}
