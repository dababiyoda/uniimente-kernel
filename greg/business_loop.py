"""One business case, run as a founder-signed GREG mission (developmental node N3).

The Kernel's commercial loop (business/commercial_loop.py) fixes the order a customer case
must close in: problem -> buyer -> offer -> payment -> delivery -> customer outcome ->
retention or termination. This module makes that order a durable GREG mission on the body:

* GREG drafts the offer inside the mission workspace (an internal write);
* every act that reaches a person outside the body (sending the offer, collecting payment,
  delivering, asking the buyer to confirm the outcome) is ``human.*`` work: GREG raises one
  costed ask, contacts and pays no one, and continues only when it observes the evidence;
* payment is never taken on the buyer's word or GREG's: ``business.reconcile`` matches the
  signed price, currency and case reference against a statement Alfonso exports from his
  payment account, exactly, to the cent, and refuses an ambiguous match;
* the settlement record is written only after payment, delivery and the buyer's confirmation
  are all observed (strategy preconditions), and the separate appraiser re-checks that order.

Mechanism sources (open-source harvest, DISCOVER only): exact-amount, single-posting matching
as plain-text double-entry tools (beancount, hledger) reconcile statements; implemented with
the Python standard library (csv, decimal), so no dependency is added. Vendor export formats
are not assumed: the signed mission names which columns hold amount, currency and reference.
"""
from __future__ import annotations

import csv
from decimal import Decimal, InvalidOperation
import hashlib
import io
import re
from pathlib import Path

from greg.capabilities import CapabilityError, InvocationContext, _inside, bounded_read, faithful_text
from greg.textform import canon

DEFAULT_COLUMNS = {"amount": "amount", "currency": "currency", "reference": "description"}
_STRIP = str.maketrans("", "", " ,$€£¥ ")


def parse_amount(text: str, *, minor_units: bool = False) -> Decimal | None:
    """'1,234.50', '$99', '(12.00)' -> Decimal; None when it is not a number."""
    raw = str(text or "").strip()
    negative = raw.startswith("(") and raw.endswith(")")
    raw = raw.strip("()").translate(_STRIP)
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return None
    if not value.is_finite():
        return None
    value = -value if negative else value
    return value / 100 if minor_units else value


def reconcile(params: dict, ctx: InvocationContext) -> dict:
    """Match exactly one statement row to the signed price, currency and case reference."""
    path = _inside(Path(params["path"]), ctx.read_roots + (ctx.workspace,))
    expected = parse_amount(str(params["amount"]))
    if expected is None or expected <= 0:
        raise CapabilityError("the signed amount must be a positive number")
    currency = str(params["currency"]).strip().upper()
    reference = str(params["reference"]).strip()
    if len(reference) < 6:
        raise CapabilityError("the case reference must be at least 6 characters, or unrelated rows could match")
    columns = {**DEFAULT_COLUMNS, **(params.get("columns") or {})}
    if not path.is_file():   # no statement yet is a measurement of the world, not a sensor failure
        return {"path": str(path), "exists": False, "matched": False, "matches": 0, "rows_read": 0,
                "detail": "no statement exported yet"}
    data = bounded_read(path, "statement exceeds read ceiling")
    text, how = faithful_text(data)
    if text is None:
        # a statement read with replacement characters could hide the reference and report no match (§VI-8): it is
        # not read at all, and the check stays undecided with the reason
        return {"path": str(path), "exists": True, "sha256": hashlib.sha256(data).hexdigest(), "text_unreadable": how,
                "detail": f"statement is not readable text ({how})", "complete": False,
                "decided": ["exists", "path", "sha256", "text_unreadable"]}
    rows = list(csv.DictReader(io.StringIO(text)))
    missing = [c for c in columns.values() if rows and c not in rows[0]]
    if missing:
        return {"path": str(path), "exists": True, "matched": False, "matches": 0, "rows_read": len(rows),
                "sha256": hashlib.sha256(data).hexdigest(),
                "detail": f"statement lacks the signed columns {missing}; header is {sorted(rows[0])}"}
    minor = bool(params.get("minor_units"))
    hits, near = [], []
    wanted = canon(reference)          # one text, whichever normalization form either side is in
    for index, row in enumerate(rows):
        if wanted not in canon(row.get(columns["reference"]) or ""):
            continue
        amount = parse_amount(row.get(columns["amount"]), minor_units=minor)
        same_currency = (row.get(columns["currency"]) or "").strip().upper() == currency
        if amount == expected and same_currency:
            hits.append((index, row))
        else:
            near.append({"row": index + 2, "amount": str(amount), "currency": row.get(columns["currency"])})
    result = {"path": str(path), "exists": True, "rows_read": len(rows), "matches": len(hits),
              "sha256": hashlib.sha256(data).hexdigest(), "expected": {"amount": str(expected),
                                                                     "currency": currency, "reference": reference}}
    if len(hits) == 1:
        index, row = hits[0]
        return {**result, "matched": True, "row": index + 2,
                "row_sha256": hashlib.sha256(repr(sorted(row.items())).encode()).hexdigest(),
                "detail": f"one posting of {expected} {currency} carries {reference}"}
    if hits:
        return {**result, "matched": False, "rows": [i + 2 for i, _ in hits],
                "detail": f"ambiguous: {len(hits)} postings match; GREG will not pick one or count twice"}
    return {**result, "matched": False, "near_misses": near[:5],
            "detail": ("rows carry the reference but differ in amount or currency" if near
                       else "no posting carries the case reference")}


# -- case after-life: what happened to the money after the case closed -----------------------------------
#
# A closed case counted its signed price once, reconciled to the cent. Money can still go back: the buyer is
# refunded (in part or whole), or disputes the charge with their bank (a chargeback), which the merchant may
# later win back. Payment processors carry the original charge's reference on those postings, so they land in
# the statement Alfonso exports, under the same reference. ``after_life`` re-reads that statement, the path and
# columns Alfonso signed in the mission, and nets every later posting against the price:
#
# Postings are matched on the reference as a whole token, so one case never nets another case's reversals
# whose reference merely begins with its own (CASE-X-1 and CASE-X-10).
#
# * the payment: still exactly one posting of the signed amount and currency carrying the reference;
# * a refund: a negative posting in the signed currency carrying the reference;
# * a chargeback: a negative posting marked as a chargeback or dispute (in the reference text, or in a signed
#   ``kind`` column); a positive posting so marked is a chargeback reversed in the merchant's favour and
#   restores at most what was charged back;
# * any other positive posting carrying the reference is not revenue (only the signed price is): it is
#   reported as unreconciled and not counted.
#
# Retention or termination is read from the money: a case whose reversals leave nothing is TERMINATED (the
# buyer was made whole); one with something left is RETAINED, wholly or in part. A relationship that ended
# without money going back keeps its revenue: the work was paid for and delivered.
#
# The net is undecided, never guessed, when the statement is gone or unreadable, the payment no longer matches
# exactly once, or a posting carrying the reference is in another currency (nothing nets across currencies).
# Nothing here moves money or contacts anyone; it is a reading of a file Alfonso exports.

DISPUTE = re.compile(r"charge\s*-?\s*back|dispute", re.IGNORECASE)
RETAINED, PARTIALLY_RETAINED, TERMINATED, UNDECIDED = "RETAINED", "PARTIALLY_RETAINED", "TERMINATED", "UNDECIDED"


def _undecided(path: Path, why: str, **extra) -> dict:
    return {"path": str(path), "state": UNDECIDED, "net": None, "why": why, **extra}


def carries(reference: str, others=()):
    """Whether a posting's text belongs to ``reference``: it carries it as a whole token, and carries none of the
    ``others`` that merely extend it (CASE-A and CASE-A-2). The one rule books and venture figures both read by."""
    def token(ref):
        return re.compile(r"(?<!\w)" + re.escape(canon(ref)) + r"(?!\w)")
    own = canon(reference)
    mine, longer = token(own), [token(o) for o in set(map(canon, others)) if o != own and own in o]
    return lambda text: bool(mine.search(text)) and not any(o.search(text) for o in longer)


def after_life(params: dict, others=()) -> dict:
    """The case's revenue after refunds and chargebacks, from the statement the mission's ``paid`` check signed.

    ``params`` are the signed ``business.reconcile`` params (path, amount, currency, reference, optional columns
    and minor_units; ``columns`` may also name a ``kind`` column). Returns the price, each reversal row, the
    net kept, and the state RETAINED, PARTIALLY_RETAINED, TERMINATED or UNDECIDED (with ``why``).
    """
    path = Path(params["path"])
    price = parse_amount(str(params["amount"]))
    currency = str(params["currency"]).strip().upper()
    reference = str(params["reference"]).strip()
    if price is None or price <= 0 or len(reference) < 6:
        return _undecided(path, "the signed price or reference cannot be read")
    columns = {**DEFAULT_COLUMNS, **(params.get("columns") or {})}
    try:
        if not path.is_file():
            return _undecided(path, "the statement is no longer there; re-export it to the same file")
        data = bounded_read(path, "statement exceeds read ceiling")
    except (CapabilityError, OSError) as exc:
        return _undecided(path, f"the statement cannot be read: {exc}")
    digest = hashlib.sha256(data).hexdigest()
    text, how = faithful_text(data)
    if text is None:
        return _undecided(path, f"statement is not readable text ({how})", sha256=digest)
    rows = list(csv.DictReader(io.StringIO(text)))
    needed = [columns[c] for c in ("amount", "currency", "reference")] + ([columns["kind"]] if "kind" in columns else [])
    missing = [c for c in needed if rows and c not in rows[0]]
    if missing:
        return _undecided(path, f"statement lacks the signed columns {missing}", sha256=digest)
    minor = bool(params.get("minor_units"))
    # the reference as a whole token: CASE-X-1 must not net the refunds of CASE-X-10 (a substring would)
    wanted = carries(reference, others)
    payments, refunds, chargebacks, reversed_, unreconciled, foreign = [], [], [], [], [], []
    for index, row in enumerate(rows):
        described = canon(row.get(columns["reference"]) or "")
        if not wanted(described):
            continue
        amount = parse_amount(row.get(columns["amount"]), minor_units=minor)
        line = {"row": index + 2, "amount": str(amount), "text": described[:120]}
        if (row.get(columns["currency"]) or "").strip().upper() != currency or amount is None:
            foreign.append({**line, "currency": row.get(columns["currency"])})
            continue
        disputed = bool(DISPUTE.search(described)) or (
            "kind" in columns and bool(DISPUTE.search(row.get(columns["kind"]) or "")))
        if amount < 0:
            (chargebacks if disputed else refunds).append(line)
        elif disputed:
            reversed_.append(line)
        elif amount == price:
            payments.append(line)
        else:
            unreconciled.append(line)
    seen = {"sha256": digest, "rows_read": len(rows), "refunds": refunds, "chargebacks": chargebacks,
            "chargebacks_reversed": reversed_, "unreconciled": unreconciled}
    if foreign:
        return _undecided(path, f"{len(foreign)} posting(s) carrying {reference} are not in {currency} or have no "
                                "amount; nothing nets across currencies", foreign=foreign, **seen)
    if len(payments) != 1:
        return _undecided(path, f"{len(payments)} postings of {price} {currency} carry {reference}; the payment must "
                                "still match exactly once", payments=payments, **seen)
    refunded = -sum((Decimal(r["amount"]) for r in refunds), Decimal(0))
    charged = -sum((Decimal(r["amount"]) for r in chargebacks), Decimal(0))
    restored = min(sum((Decimal(r["amount"]) for r in reversed_), Decimal(0)), charged)
    net = price - refunded - charged + restored
    state = RETAINED if net == price else TERMINATED if net <= 0 else PARTIALLY_RETAINED
    return {"path": str(path), "state": state, "price": str(price), "currency": currency,
            "refunded": str(refunded), "charged_back": str(charged - restored), "net": str(net),
            "payment_row": payments[0]["row"], **seen}
