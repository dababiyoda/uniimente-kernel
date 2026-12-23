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
from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import io
from pathlib import Path
import re
import unicodedata

from greg.capabilities import CapabilityError, InvocationContext, _inside, bounded_read, faithful_text
from greg.textform import canon

DEFAULT_COLUMNS = {"amount": "amount", "currency": "currency", "reference": "description"}
_STRIP = str.maketrans("", "", " ,$€£¥ ")
_MINUS = {"\u2212", "\u2043", "\u2796"}   # minus sign, hyphen bullet, heavy minus: dashes outside category Pd


def reference_key(text) -> str:
    """A case reference as GREG compares it: compatibility forms folded (NFKC, so a full-width digit is the digit),
    case-folded, invisible format characters dropped, every dash and minus written '-', whitespace runs as one space.
    A reference that differs only in those (LD-240117 written with a non-breaking hyphen) is the same reference."""
    folded = unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", str(text)).casefold())
    kept = ("-" if unicodedata.category(c) == "Pd" or c in _MINUS else c for c in folded
            if unicodedata.category(c) != "Cf")
    return " ".join("".join(kept).split())


def carries_reference(text, reference) -> bool:
    """``text`` names ``reference`` as a whole (reference_key on both): a longer reference that only contains it does
    not (LD-2401170 does not carry LD-240117), so a letter or digit may not touch either end of it. Nor may a
    reference joiner ('-', '/' or '_') that leads on to a letter or digit: LD-240117-B, LD-240117/2 and A-LD-240117
    are other references (re-check of #314 round 2: a posting for LD-240117-B settled LD-240117's case, so one
    posting could settle two). Sentence punctuation after it (LD-240117., LD-240117,) still carries it."""
    wanted = reference_key(reference)
    if not wanted:
        return False
    before = r"(?<![^\W_])(?<![^\W_][-/_])" if re.match(r"[^\W_]", wanted[0]) else ""
    after = r"(?![^\W_])(?![-/_][^\W_])" if re.match(r"[^\W_]", wanted[-1]) else ""
    return re.search(before + re.escape(wanted) + after, reference_key(text)) is not None


def parse_amount(text: str, *, minor_units: bool = False) -> Decimal | None:
    """'1,234.50', '$99', '(12.00)' -> Decimal; None when it is not a number."""
    raw = str(text or "").strip()
    negative = raw.startswith("(") and raw.endswith(")")
    raw = raw.strip("()").translate(_STRIP)
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return None
    if not value.is_finite() or value.adjusted() > 20 or value.as_tuple().exponent < -20:
        return None         # not an amount anyone writes, and its digits alone could exhaust the process
    value = -value if negative else value
    return value / 100 if minor_units else value


def _row_digest(row: dict) -> str:
    return hashlib.sha256(repr(sorted(row.items(), key=lambda kv: str(kv[0]))).encode()).hexdigest()


def _claimed_indexes(rows, columns, claims, reference, minor) -> set[int]:
    """The rows other cases already settled: each claim takes one row, the same row where the export still holds it, or
    else one of the same amount and currency on the same date, or else one whose date does not say otherwise."""
    taken: set[int] = set()
    carrying = [i for i, row in enumerate(rows) if claims and carries_reference(row.get(columns["reference"]) or "", reference)]
    later = []
    for claim in claims:
        same = next((i for i in carrying if i not in taken and _row_digest(rows[i]) == claim.get("row_sha256")), None)
        later += [claim] if same is None else []
        taken |= {same} - {None}
    def take(claim, dates) -> bool:
        for i in carrying:
            row = rows[i]
            if i not in taken and parse_amount(row.get(columns["amount"]), minor_units=minor) == parse_amount(claim.get("amount")) \
                    and (row.get(columns["currency"]) or "").strip().upper() == str(claim.get("currency") or "").strip().upper() \
                    and dates(_row_date(claim.get("date")), _row_date(row.get(columns.get("date", "date")))):
                taken.add(i)
                return True
        return False

    # Surest first, so that a claim whose date decides nothing never takes the row another claim's date names.
    later = [c for c in later if not take(c, lambda when, held: when is not None and when == held)]
    for claim in sorted(later, key=lambda c: _row_date(c.get("date")) is None):
        take(claim, lambda when, held: when is None or held is None)
    return taken


def _row_date(text) -> date | None:
    try:
        return date.fromisoformat(str(text or "").strip())
    except ValueError:
        return None


def reconcile(params: dict, ctx: InvocationContext) -> dict:
    """Match exactly one statement row to the signed price, currency and case reference.

    ``not_before`` (YYYY-MM-DD): a posting dated earlier is not this case's; one whose date cannot be read is a near
    miss, never a match. ``claimed_rows``: the postings other cases of the reference already settled ({row_sha256,
    amount, currency, date}), each taken out once, so two identical postings still settle two cases. A posting is the
    same one in a later export whose other columns changed: its amount, currency and date say so. ``alone``: the match must also be the only row that
    could be this case's. A row for the reference with an amount, currency or date that cannot be read, or one of the
    same amount that names no reference, leaves it open; and a file without a header row is not a statement."""
    path = _inside(Path(params["path"]), ctx.read_roots + (ctx.workspace,))
    expected = parse_amount(str(params["amount"]))
    if expected is None or expected <= 0:
        raise CapabilityError("the signed amount must be a positive number")
    currency = str(params["currency"]).strip().upper()
    reference = str(params["reference"]).strip()
    if len(reference) < 6:
        raise CapabilityError("the case reference must be at least 6 characters, or unrelated rows could match")
    columns = {**DEFAULT_COLUMNS, **(params.get("columns") or {})}
    not_before = date.fromisoformat(str(params["not_before"])) if params.get("not_before") else None
    if not_before:
        columns.setdefault("date", "date")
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
    alone, open_rows, set_aside = bool(params.get("alone")), [], 0
    reader = csv.DictReader(io.StringIO(text))
    try:
        rows = list(reader)
    except csv.Error as exc:
        return {"path": str(path), "exists": True, "sha256": hashlib.sha256(data).hexdigest(), "text_unreadable": str(exc),
                "detail": f"statement is not a readable table ({exc})", "complete": False,
                "decided": ["exists", "path", "sha256", "text_unreadable"]}
    cells = [*(reader.fieldnames or []), *(cell for row in rows for value in row.values()
                                           for cell in (value if isinstance(value, list) else [value]))]
    if alone and any("\n" in str(cell) or "\r" in str(cell) for cell in cells):
        why = "a cell runs over a line end, so a stray quote may be hiding rows"
        return {"path": str(path), "exists": True, "sha256": hashlib.sha256(data).hexdigest(), "text_unreadable": why,
                "detail": f"statement is not a readable table ({why})", "complete": False,
                "decided": ["exists", "path", "sha256", "text_unreadable"]}
    header = rows[0] if rows else (reader.fieldnames or []) if alone else columns.values()
    missing = [c for c in columns.values() if c not in header]
    if missing:
        return {"path": str(path), "exists": True, "matched": False, "matches": 0, "rows_read": len(rows),
                "sha256": hashlib.sha256(data).hexdigest(), "missing_columns": missing,
                "detail": f"statement lacks the signed columns {missing}; header is {sorted(map(str, header))}"}
    minor = bool(params.get("minor_units"))
    hits, near = [], []
    wanted = canon(reference)          # one text, whichever normalization form either side is in
    claimed = _claimed_indexes(rows, columns, params.get("claimed_rows") or [], reference, minor)
    for index, row in enumerate(rows):
        if index in claimed:
            set_aside += 1
            continue        # another case of this reference already settled on it
        if alone:
            amount, held = parse_amount(row.get(columns["amount"]), minor_units=minor), row.get(columns["currency"]) or ""
            when = _row_date(row.get(columns["date"])) if not_before else None
            named = (row.get(columns["reference"]) or "").strip()
            unread = amount is None or not held.strip() or (not_before and when is None) or not named
            if unread and amount in (None, expected) and held.strip().upper() in ("", currency) \
                    and not (when and when < not_before) and (not named or carries_reference(named, reference)):
                open_rows.append(index + 2)
                continue
        if not alone and wanted not in canon(row.get(columns["reference"]) or ""):
            continue
        if not carries_reference(row.get(columns["reference"]) or "", reference):
            continue        # only inside a longer reference: another case's posting (LD-2401170 for LD-240117)
        dated = _row_date(row.get(columns["date"])) if not_before else None
        if dated is not None and dated < not_before:
            set_aside += 1
            continue        # before this case's work was done: an earlier case's posting
        amount = parse_amount(row.get(columns["amount"]), minor_units=minor)
        if not_before and dated is None:
            near.append({"row": index + 2, "amount": str(amount), "currency": row.get(columns["currency"]),
                         "date": "not readable"})
            continue
        same_currency = (row.get(columns["currency"]) or "").strip().upper() == currency
        if amount == expected and same_currency:
            hits.append((index, row))
        else:
            near.append({"row": index + 2, "amount": str(amount), "currency": row.get(columns["currency"])})
    result = {"path": str(path), "exists": True, "rows_read": len(rows), "matches": len(hits),
              "sha256": hashlib.sha256(data).hexdigest(), "expected": {"amount": str(expected),
                                                                     "currency": currency, "reference": reference}}
    if open_rows:
        return {**result, "matched": False, "open_rows": open_rows[:5],
                "detail": f"row {open_rows[0]} could be this case's posting and cannot be read as it or as another's"}
    if len(hits) == 1:
        index, row = hits[0]
        return {**result, "matched": True, "row": index + 2,
                "row_sha256": _row_digest(row),
                # the row's own values as exported, so an actual is read from the statement, never from the estimate
                "posting": {name: row.get(column) for name, column in columns.items()},
                "detail": f"one posting of {expected} {currency} carries {reference}"}
    if hits:
        return {**result, "matched": False, "rows": [i + 2 for i, _ in hits],
                "detail": f"ambiguous: {len(hits)} postings match; GREG will not pick one or count twice"}
    return {**result, "matched": False, "near_misses": near[:5],
            "detail": ("rows carry the reference but their date cannot be read" if any("date" in n for n in near)
                       else "rows carry the reference but differ in amount or currency" if near
                       else "every posting that carries the case reference is dated before this case's work or settled another"
                       if set_aside else "no posting carries the case reference")}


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


def after_life(params: dict) -> dict:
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
    wanted = re.compile(r"(?<!\w)" + re.escape(canon(reference)) + r"(?!\w)")
    payments, refunds, chargebacks, reversed_, unreconciled, foreign = [], [], [], [], [], []
    for index, row in enumerate(rows):
        described = canon(row.get(columns["reference"]) or "")
        if not wanted.search(described):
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
