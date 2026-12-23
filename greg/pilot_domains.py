"""What each kind of business record says about its exceptions, for the one pilot rule (greg/pilot_underwriting.py).

A ``domain.records`` packet carries a buyer's own export and names its domain. Each function here turns one export
row into a case: whether something recoverable is left in it, and how many cents, or None when the export does not
establish a value. Everything after that (what the buyer's process already resolved, who gains at which fee, the
verdict, its supersession, its appraisal) is the shared rule. A value the records do not state is never estimated:
the rule then abstains.
"""
from __future__ import annotations


def _cents(row: dict, *names: str) -> list[int]:
    values = [row.get(n) for n in names]
    if any(type(v) is not int or v < 0 for v in values):
        raise ValueError(f"{', '.join(names)} must be non-negative integers")
    return values


def invoice_discrepancies(rows: list[dict], packet: dict) -> list[tuple]:
    """Three-way match: billed beyond what was received at the price ordered (or at an agreed amendment of it)."""
    out = []
    for r in rows:
        ordered, billed, received, quantity = _cents(r, "ordered_price_cents", "billed_price_cents", "received",
                                                     "billed_quantity")
        price = r.get("amended_price_cents", ordered)
        out.append((r["invoice_line"], max(0, billed * quantity - price * min(received, quantity))))
    return out


def supplier_credits(rows: list[dict], packet: dict) -> list[tuple]:
    """A credit owed and not taken, while the contract still lets it be claimed (ISO dates compare as text)."""
    return [(r["credit_id"], _cents(r, "amount_cents")[0] if not r.get("taken") and r["claim_by"] >= packet["as_of"]
             else 0) for r in rows]


def duplicate_payments(rows: list[dict], packet: dict) -> list[tuple]:
    """Procurement reconciliation: a second payment of the same supplier invoice, unless the first was returned."""
    out, paid = [], set()
    for r in rows:
        amount, = _cents(r, "amount_cents")
        invoice = (r["supplier"], r["invoice"].strip().upper(), amount)
        out.append((r["payment_id"], amount if invoice in paid and not r.get("returned") else 0))
        if not r.get("returned"):
            paid.add(invoice)
    return out


def maintenance_documents(rows: list[dict], packet: dict) -> list[tuple]:
    """A missing work record is a gap. The export does not say what closing it is worth, so neither does GREG."""
    return [(r["work_order"], 0 if r.get("signed_off") else r.get("contract_penalty_cents")) for r in rows]


DOMAINS = {f.__name__: f for f in (invoice_discrepancies, supplier_credits, duplicate_payments, maintenance_documents)}
CARRIED = ("event_id", "fee_cents", "delivery_cost_cents")


def as_record(packet: dict) -> dict:
    """The ``pilot.record`` one export amounts to. ``value_cents`` None means: a gap, and no stated value."""
    reader = DOMAINS.get(packet.get("domain"))
    if reader is None:
        raise ValueError(f"unknown domain {packet.get('domain')!r}; known: {sorted(DOMAINS)}")
    rows = packet.get("rows")
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError("rows must be a list of objects")
    try:
        cases = reader(rows, packet)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"{packet['domain']}: a row lacks or malforms {exc}") from None
    return {"kind": "pilot.record", **{k: packet[k] for k in CARRIED if k in packet},
            "cases": [{"case_id": i, "exception": v != 0, "value_cents": v} for i, v in cases]}
