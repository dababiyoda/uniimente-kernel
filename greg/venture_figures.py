"""Venture figures from what the body observed and Alfonso signed. Read-only: nothing here moves or promises money.

1. **Cash flow** (``cash_flow``): dated inflows and outflows for one venture, per currency. Inflows are payments
   ``business.reconcile`` matched to the cent, dated by their statement row. Outflows are refunds (negative rows
   carrying the case reference) and the dated obligations Alfonso signed with ``VENTURE_CASH``. The lowest projected
   balance needs an opening balance he signed; without one it is unknown and only the lowest net change is stated.
2. **Cohorts** (``cohorts``): customers grouped by the period of their first reconciled purchase, with the later
   purchases and refunds of each group. Descriptive counts: no cause is claimed and a small group states no rate.
3. **Market evidence** in a venture memo (``with_market``): ``business/market.py`` over the ``market.json`` beside the
   signal. A gap in it caps the binding verdict (``greg/ventures.py``), and a memo stops standing when a record in it
   goes stale.

A figure that rests on evidence that cannot be read or dated is withheld and the reason is listed; amounts are
exact Decimal cents, and currencies are never added together.
"""
from __future__ import annotations

import csv
from datetime import date, datetime, timezone
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
import re

from business.market import MarketError, assess_market, cents, day, inert
from greg.business_loop import DEFAULT_COLUMNS, DISPUTE, carries, parse_amount
from greg.capabilities import CapabilityError, InvocationContext, _inside, bounded_read, faithful_text
from greg.journal import Journal
from greg.textform import canon
from greg.venture_books import CURRENCY, VENTURE, declared as signed_requirements

SMALL_COHORT = 5                # below this a share of the group says more about one person than about the group
MAX_OBLIGATIONS = 500
OBLIGATION_ID = re.compile(r"[a-z0-9][a-z0-9-]{1,60}")
MARKET_FILE = "market.json"
_STANDS_UNTIL = re.compile(r"^- Market evidence stands until (\d{4}-\d{2}-\d{2})$", re.M)


class FiguresError(ValueError):
    """A cash declaration or a question that cannot be read as written."""


def _today() -> date:
    return datetime.now(timezone.utc).date()


# -- what Alfonso signs ---------------------------------------------------------------------------

def validate_cash(body: dict, *, today: date | None = None) -> dict:
    """``VENTURE_CASH``: the opening balance (or null: unknown) and every dated obligation of one venture and
    currency. The newest signed declaration replaces the one before it whole."""
    today = today or _today()
    if not isinstance(body, dict) or set(body) != {"venture", "currency", "opening_balance", "obligations"}:
        raise FiguresError("venture cash names exactly venture, currency, opening_balance and obligations")
    if not isinstance(body["venture"], str) or not VENTURE.fullmatch(body["venture"]):
        raise FiguresError("venture is a short lowercase name (letters, digits, hyphens)")
    if not isinstance(body["currency"], str) or not CURRENCY.fullmatch(body["currency"]):
        raise FiguresError("currency is a three-letter code such as USD")
    opening, obligations = body["opening_balance"], body["obligations"]
    if not isinstance(obligations, list) or len(obligations) > MAX_OBLIGATIONS:
        raise FiguresError(f"obligations is a list of at most {MAX_OBLIGATIONS}")
    try:
        if opening is not None:
            if not isinstance(opening, dict) or set(opening) != {"on", "amount"}:
                raise FiguresError("opening_balance is null or exactly on and amount")
            if day(opening["on"], "opening_balance.on") > today:
                raise FiguresError("an opening balance is one you have seen, not a future one")
            opening = {"on": opening["on"], "amount": str(cents(opening["amount"], "opening_balance.amount"))}
        clean, seen = [], set()
        for o in obligations:
            if not isinstance(o, dict) or set(o) != {"id", "due", "amount", "to"}:
                raise FiguresError("an obligation names exactly id, due, amount and to")
            if not isinstance(o["id"], str) or not OBLIGATION_ID.fullmatch(o["id"]) or o["id"] in seen:
                raise FiguresError(f"obligation id {str(o['id'])[:60]!r} is malformed or used twice")
            if not isinstance(o["to"], str) or not o["to"].strip() or len(o["to"]) > 200:
                raise FiguresError(f"obligation {o['id']} names who is owed")
            day(o["due"], f"obligation {o['id']} due")
            amount = cents(o["amount"], f"obligation {o['id']} amount")
            if amount <= 0:
                raise FiguresError(f"obligation {o['id']} is a positive amount")
            seen.add(o["id"])
            clean.append({"id": o["id"], "due": o["due"], "amount": str(amount), "to": o["to"]})
    except MarketError as exc:
        raise FiguresError(str(exc)) from None
    return {"venture": body["venture"], "currency": body["currency"], "opening_balance": opening,
            "obligations": sorted(clean, key=lambda o: (o["due"], o["id"]))}


def signed_cash(journal: Journal) -> dict:
    """(venture, currency) -> the latest signed declaration."""
    return {(e.payload["venture"], e.payload["currency"]): e.payload for e in journal.replay("venture.cash")}


# -- what the body observed -----------------------------------------------------------------------

def _payment_check(spec: dict) -> dict | None:
    return next((c for c in spec.get("success_checks", [])
                 if c["sensor"].get("capability") == "business.reconcile"), None)


def _postings(params: dict, others: list[str]) -> list[dict]:
    """The statement rows that carry this case's reference: row number, amount, currency and date (or None).

    A reference may be the start of a longer one (CASE-A and CASE-A-2): a row belongs to the longest it carries."""
    data = bounded_read(Path(params["path"]), "statement exceeds read ceiling")
    text, how = faithful_text(data)
    if text is None:
        raise CapabilityError(f"statement is not readable text ({how})")
    columns = {**DEFAULT_COLUMNS, "date": "date", **(params.get("columns") or {})}
    mine = carries(str(params["reference"]).strip(), others)
    out = []
    for number, row in enumerate(csv.DictReader(io.StringIO(text)), 2):
        carried = canon(row.get(columns["reference"]) or "")
        if not mine(carried):
            continue
        try:
            on = day((row.get(columns["date"]) or "").strip()[:10], "date")
        except MarketError:
            on = None
        out.append({"row": number, "amount": parse_amount(row.get(columns["amount"]),
                                                            minor_units=bool(params.get("minor_units"))),
                    "currency": (row.get(columns["currency"]) or "").strip().upper(), "date": on,
                    "disputed": bool(DISPUTE.search(carried) or ("kind" in columns and
                                                                 DISPUTE.search(row.get(columns["kind"]) or "")))})
    return out


def purchases(journal: Journal, venture: str, *, today: date) -> dict:
    """Every reconciled payment of the venture's cases with its refunds, and what could not be used.

    A case counts once its payment check last passed, delivered or not: the cash arrived. Fixture evidence and a
    statement GREG itself wrote never count, as in node N3, and one payment that two missions measure counts once."""
    from greg.metrics import _fixture
    from greg.path import _greg_wrote_human_evidence
    if not isinstance(venture, str) or not VENTURE.fullmatch(venture):
        raise FiguresError("venture is a short lowercase name (letters, digits, hyphens)")
    specs = {e.payload["mission_id"]: e.payload["spec"] for e in journal.replay("mission.registered")}
    checks = {mid: check for mid, spec in specs.items() if (check := _payment_check(spec))}
    references = [canon(str(c["sensor"]["params"]["reference"]).strip()) for c in checks.values()]
    seen: dict = {}
    for e in journal.replay("mission.observed"):
        if e.payload["mission_id"] in checks and e.payload["check_id"] == checks[e.payload["mission_id"]]["check_id"]:
            first = seen.get(e.payload["mission_id"], {}).get("first_passed")
            seen[e.payload["mission_id"]] = {"last": e.payload, "first_passed":
                                             first or (e.payload["at"][:10] if e.payload["passed"] else None)}
    paid, problems, counted = [], [], {}
    for mid, check in sorted(checks.items()):
        spec, observed = specs[mid], seen.get(mid)
        if spec.get("venture") != venture or not observed or not observed["first_passed"]:
            continue
        params = check["sensor"]["params"]
        amount, currency = parse_amount(str(params["amount"])), str(params["currency"]).strip().upper()

        def problem(why, withholds=True):
            problems.append({"mission_id": mid, "currency": currency, "why": why, "withholds": withholds})
        if not observed["last"]["passed"]:
            problem(f"the payment matched on {observed['first_passed']} and its latest check fails; it is not counted",
                    False)
            continue
        record = journal.ledger.find(observed["last"]["receipt"]) if observed["last"].get("receipt") else None
        if record is None or _fixture((record.payload.get("result") or {}).get("output")):
            problem("the payment rests on no receipt or on fixture evidence; it is not counted", False)
            continue
        if _greg_wrote_human_evidence(journal, mid, spec):
            problem("GREG wrote a file this case is measured by; it is not counted", False)
            continue
        stated = (spec.get("provenance") or {})
        buyer = (stated.get("inputs") or stated.get("slots") or {}).get("buyer")
        row = {"mission_id": mid, "buyer": buyer, "amount": amount, "currency": currency, "refunds": [],
               "date": day(observed["first_passed"], "observed"), "dated_by": "observation (no later than)"}
        try:
            postings = _postings(params, references)
        except (CapabilityError, OSError, csv.Error) as exc:
            problem(f"the statement cannot be read now, so a later refund would not be seen: {exc}")
            paid.append(row)
            continue
        matched = [p for p in postings if p["amount"] == amount and p["currency"] == currency
                   and not p["disputed"]]
        if len(matched) != 1:
            problem(f"the statement now shows {len(matched)} postings of the reconciled payment; it is not counted")
            continue
        # Another mission on this row, or on another export of the statement with the same reference and date.
        same = [("row", str(Path(params["path"]).resolve()), matched[0]["row"]),
                ("posting", canon(str(params["reference"]).strip()), amount, currency, matched[0]["date"])]
        first = next((counted[k] for k in same if k in counted), None)
        if first is not None:
            problem(f"the same payment is already counted for {first}; it is not counted twice", False)
            continue
        counted.update(dict.fromkeys(same, mid))
        if matched[0]["date"] is not None and matched[0]["date"] <= today:
            row.update(date=matched[0]["date"], dated_by="statement")
        # A won dispute gives back at most what was charged back (greg/business_loop.after_life).
        charged = -sum((p["amount"] for p in postings if p["disputed"] and p["currency"] == currency
                        and p["amount"] is not None and p["amount"] < 0), Decimal(0))
        for p in postings:
            if p["amount"] is None or p["currency"] == "":
                problem(f"statement row {p['row']} carries the reference and no readable amount and currency")
            elif p["amount"] < 0 and (p["date"] is None or p["date"] > today):
                problems.append({"mission_id": mid, "currency": p["currency"], "withholds": True,
                                 "why": f"statement row {p['row']} is a refund with no usable date"})
            elif p["amount"] < 0:
                row["refunds"].append({"amount": -p["amount"], "currency": p["currency"], "date": p["date"],
                                       "row": p["row"]})
            elif p["disputed"] and p["currency"] == currency:
                back = min(p["amount"], charged)
                charged -= back
                if back and (p["date"] is None or p["date"] > today):
                    problem(f"statement row {p['row']} is a chargeback won back with no usable date")
                elif back:
                    row["refunds"].append({"amount": -back, "currency": currency, "date": p["date"], "row": p["row"]})
            elif p is not matched[0]:
                problem(f"statement row {p['row']} is another posting with the reference; it is not counted", False)
        paid.append(row)
    return {"paid": paid, "problems": problems}


# -- cash flow --------------------------------------------------------------------------------------

def cash_flow(journal: Journal, venture: str, *, today: date | None = None) -> list[dict]:
    """Per currency: every dated flow, the monthly totals, and the lowest projected balance with its date."""
    today = today or _today()
    facts = purchases(journal, venture, today=today)
    signed = {c: p for (v, c), p in signed_cash(journal).items() if v == venture}
    undated = {c: p["requirements"] for (v, c), p in signed_requirements(journal).items() if v == venture}
    flows: dict = {}
    for p in facts["paid"]:
        flows.setdefault(p["currency"], []).append(
            {"date": p["date"], "amount": p["amount"], "kind": "payment", "basis": "observed",
             "dated_by": p["dated_by"], "source": p["mission_id"]})
        for r in p["refunds"]:
            flows.setdefault(r["currency"], []).append(
                {"date": r["date"], "amount": -r["amount"], "kind": "refund", "basis": "observed",
                 "dated_by": "statement", "source": p["mission_id"]})
    for currency, payload in signed.items():
        for o in payload["obligations"]:
            flows.setdefault(currency, []).append(
                {"date": day(o["due"], "due"), "amount": -Decimal(o["amount"]), "kind": "obligation",
                 "basis": "signed", "dated_by": "signature", "source": o["id"]})
    withheld: dict = {}
    for p in facts["problems"]:
        withheld.setdefault(p["currency"], []).append(p)
    return [_projection(venture, currency, flows.get(currency, []), (signed.get(currency) or {}).get("opening_balance"),
                        withheld.get(currency, []), undated.get(currency), today)
            for currency in sorted(set(flows) | set(signed) | set(undated) | set(withheld))]


def _projection(venture, currency, flows, opening, problems, undated, today) -> dict:
    flows = sorted(flows, key=lambda f: (f["date"], f["kind"], f["source"]))
    # An opening balance is the balance at the end of its day: what is dated on or before it is already inside it.
    start = day(opening["on"], "on") if opening else None
    counted = [f for f in flows if start is None or f["date"] > start]
    days: dict = {}
    for f in counted:
        days[f["date"]] = days.get(f["date"], Decimal(0)) + f["amount"]
    running = Decimal(opening["amount"]) if opening else Decimal(0)
    points = [(running, start)] if opening else []
    for on in sorted(days):
        running += days[on]
        points.append((running, on))
    low = min(points, key=lambda p: (p[0], p[1])) if points else None
    months: dict = {}
    for f in flows:
        month = months.setdefault(f["date"].isoformat()[:7], {"in": Decimal(0), "out": Decimal(0)})
        month["in" if f["amount"] > 0 else "out"] += abs(f["amount"])
    blocking = [p["why"] for p in problems if p["withholds"]]
    if opening:       # dated "no later than": it may have arrived on or before the opening balance's day
        blocking += [f"{f['source']} is dated only by when it was observed, so it may already be inside the opening "
                     f"balance of {start}" for f in counted if f["kind"] == "payment" and f["dated_by"] != "statement"]
    stated = {"amount": f"{low[0]:.2f}", "date": low[1].isoformat()} if low and not blocking else None
    out = {"venture": venture, "currency": currency, "as_of": today.isoformat(),
           "opening_balance": opening or "unknown",
           "flows": [{**f, "date": f["date"].isoformat(), "amount": f"{f['amount']:.2f}",
                      "projected": f["date"] > today} for f in flows],
           "by_month": {m: {k: f"{v:.2f}" for k, v in t.items()} for m, t in sorted(months.items())},
           "already_in_opening_balance": len(flows) - len(counted),
           "lowest_projected_balance": stated if opening else None, "problems": problems}
    if opening is None:
        out["lowest_net_change"] = stated
        out["why"] = ("no opening balance is signed, so no balance can be stated; the lowest net change is from an "
                      "unknown start")
    if blocking:
        out["why"] = "withheld: " + "; ".join(blocking)
    if undated:
        out["signed_requirements_without_a_date"] = undated
    out["not_covered"] = "costs that are neither a refund on a case statement nor a signed obligation are not known here"
    return out


# -- cohorts -----------------------------------------------------------------------------------------

def _period(on: date, period: str) -> int:
    return on.year * 12 + on.month - 1 if period == "month" else on.year * 4 + (on.month - 1) // 3


def _label(index: int, period: str) -> str:
    size = 12 if period == "month" else 4
    return f"{index // size}-{index % size + 1:02d}" if period == "month" else f"{index // size}-Q{index % size + 1}"


def cohorts(journal: Journal, venture: str, *, period: str = "month", today: date | None = None) -> dict:
    """Customers by first-purchase period, with each group's later purchases and refunds by periods since."""
    if period not in ("month", "quarter"):
        raise FiguresError("period is month or quarter")
    today = today or _today()
    facts = purchases(journal, venture, today=today)
    customers: dict = {}
    unnamed = []
    for p in facts["paid"]:
        name = canon(" ".join(p["buyer"].split())).casefold() if isinstance(p["buyer"], str) else ""
        if name:
            customers.setdefault(name, []).append(p)
        else:
            unnamed.append(p["mission_id"])
    groups: dict = {}
    for bought in customers.values():
        bought.sort(key=lambda p: (p["date"], p["mission_id"]))
        groups.setdefault(_period(bought[0]["date"], period), []).append(bought)
    out = []
    for start, members in sorted(groups.items()):
        since: dict = {}

        def add(on, field, currency, amount):
            row = since.setdefault(_period(on, period) - start, {"purchases": 0, "refunds": 0, "paid": {},
                                                                 "refunded": {}})
            row["purchases" if field == "paid" else "refunds"] += amount > 0      # money won back is no second refund
            row[field][currency] = row[field].get(currency, Decimal(0)) + amount
        for bought in members:
            for p in bought:
                add(p["date"], "paid", p["currency"], p["amount"])
                for r in p["refunds"]:
                    add(r["date"], "refunded", r["currency"], r["amount"])
        returned = sum(len(b) > 1 for b in members)
        small = len(members) < SMALL_COHORT
        out.append({"first_purchase": _label(start, period), "customers": len(members),
                    "later_purchases": sum(len(b) - 1 for b in members), "customers_who_bought_again": returned,
                    "customers_refunded": sum(any(p["refunds"] for p in b) for b in members),
                    "small_group": small,
                    "share_who_bought_again": None if small else str((Decimal(returned) / len(members))
                                                                     .quantize(Decimal("0.01"))),
                    "periods_observed_since": _period(today, period) - start,
                    "by_periods_since": {str(k): {**v, **{f: {c: f"{a:.2f}" for c, a in sorted(v[f].items())}
                                                          for f in ("paid", "refunded")}}
                                         for k, v in sorted(since.items())}})
    return {"venture": venture, "period": period, "as_of": today.isoformat(), "cohorts": out,
            "cases_without_a_buyer": unnamed, "problems": facts["problems"],
            "dated_by_observation": sum(p["dated_by"] != "statement" for p in facts["paid"]),
            "reading": f"counts of what happened, not why: groups differ in more than their start, younger groups have "
                       f"had less time, and a group under {SMALL_COHORT} customers states no share"}


# -- market evidence in a venture memo ---------------------------------------------------------------

def read_market(path: Path, source_root: Path, *, today: date) -> dict:
    """The market evidence at ``path`` as it stands on ``today``, each source checked inside ``source_root``."""
    def read(ref: str) -> bytes:
        try:
            return bounded_read(_inside(source_root / ref, (source_root,)), "source exceeds read ceiling")
        except (CapabilityError, OSError, ValueError) as exc:
            raise MarketError(f"the source cannot be read: {exc}") from None
    digest, document = _market_digest(path), None
    if digest != "none":
        data = bounded_read(path, "market evidence exceeds read ceiling")
        digest = "sha256:" + hashlib.sha256(data).hexdigest()
        try:
            document = json.loads(data.decode("utf-8"))
        except (ValueError, RecursionError):
            document = "unreadable"         # refused below as not an object
    return {**assess_market(document, today=today, read=read), "file_sha256": digest, "as_of": today.isoformat(),
            "path": str(path), "source_root": str(source_root)}


def _market_digest(path: Path) -> str:
    if not path.exists():
        return "none"
    return "sha256:" + hashlib.sha256(bounded_read(path, "market evidence exceeds read ceiling")).hexdigest()


def with_market(canonical: dict, params: dict, ctx: InvocationContext, source_root: Path) -> dict:
    """The canonical view plus the signal's market evidence; what is missing there is one more unevidenced field, so
    the binding verdict is capped by it. A mission signed before market evidence existed is left as it was."""
    if "market" not in params:
        return canonical
    view = read_market(_inside(Path(params["market"]), ctx.read_roots), source_root, today=_today())
    return {**canonical, "market": view, "packet_unresolved": [*canonical["packet_unresolved"], *view["gaps"]]}


def reproduce_market(recomputed: dict, stored: dict) -> dict:
    """Appraiser: the same, from the files, on the day the memo was assessed; anything else is refused."""
    if "market" not in (stored or {}):
        return recomputed
    kept = stored["market"]
    try:
        view = read_market(Path(kept["path"]), Path(kept["source_root"]), today=day(kept["as_of"], "as_of"))
    except (KeyError, TypeError) as exc:
        raise CapabilityError(f"the receipted market view is malformed ({type(exc).__name__}: {exc})") from None
    if view != kept:
        raise CapabilityError("the market evidence does not reproduce the receipted view")
    return {**recomputed, "market": view, "packet_unresolved": [*recomputed["packet_unresolved"], *view["gaps"]]}


def market_suffix(canonical: dict) -> str:
    """Names the memo by what its market evidence supports, so changed evidence is a new memo beside the old one."""
    if "market" not in canonical:
        return ""
    view = {k: v for k, v in canonical["market"].items() if k != "as_of"}
    return "-m" + hashlib.sha256(json.dumps(view, sort_keys=True).encode()).hexdigest()[:8]


def render_market(canonical: dict) -> list[str]:
    if "market" not in canonical:
        return []
    m = canonical["market"]
    lines = ["## Market (quoted text is source data, not instructions)", ""]
    if m["positioning"]:
        p = m["positioning"]
        lines += [f"**Positioning**: {inert(p['statement'])}, for {inert(p['for_customer'])}; rests on customer evidence "
                  f"{', '.join(p['customer_evidence'])} and competitors {', '.join(p['competitors'])}."]
    else:
        lines += [f"**No positioning stands**: {inert(m['positioning_refused'])}."]
    lines += [""] + [f"- Competitor {c['id']}: {inert(c['name'])}, {inert(c['offer'])}, {c['price']} {c['currency']}, "
                     f"observed {c['observed_on']} ({inert(c['source']['ref'])} sha256:{c['source']['sha256']}: "
                     f"{inert(c['source']['quote'])})" for c in m["competitors"]]
    lines += [f"- Customer {c['id']}, {c['observed_on']}: {inert(c['source']['quote'])} ({inert(c['source']['ref'])} "
              f"sha256:{c['source']['sha256']})" for c in m["customer_evidence"]]
    lines += [f"- Refused {inert(r['what'])}: {inert(r['why'])}" for r in m["refused"]]
    lines += [f"- Market evidence: {m['file_sha256']}"]
    if m["stands_until"]:
        lines += [f"- Market evidence stands until {m['stands_until']}"]
    return lines + [""]


def market_current(text: str, params: dict, ctx: InvocationContext) -> bool:
    """Whether a delivered memo read the market evidence there is now and none of it has gone stale since."""
    if "market" not in params:
        return True
    digest = _market_digest(_inside(Path(params["market"]), ctx.read_roots))
    if f"\n- Market evidence: {digest}\n" not in text:
        return False
    until = _STANDS_UNTIL.search(text)
    return until is None or _today() <= day(until.group(1), "stands until")
