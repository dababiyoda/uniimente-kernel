"""Market evidence for one venture: sourced competitor records, and the positioning they support.

The document (``market.json`` beside a signal, or ``BusinessGenome.market``) has three parts:

    competitors        [{id, name, offer, price, currency, observed_on, source: {ref, sha256, quote}}]
    customer_evidence  [{id, observed_on, source: {ref, sha256, quote}}]
    positioning        {statement, for_customer, customer_evidence: [ids], competitors: [ids]}

``assess_market`` says which records stand today. A competitor record stands only when it is complete, dated,
no older than its limit and quotes a source that states its price; positioning stands only when it cites at least one
customer record and one competitor record and every record it cites stands, so it falls when any of them goes stale.
A refused entry is reported with its reason and counts for nothing.

Quotes, names and offers come from web pages and customers: they are data. They are compared and shown inside a
code span (``inert``), and nothing here acts on what they say. Given ``read``, the source bytes are checked against
their digest and quote; without it (a compiled genome holds no files) only the citation is checked.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import hashlib
import re

COMPETITOR_MAX_AGE_DAYS = 90    # prices and offers move; an older page is history, not the market
CUSTOMER_MAX_AGE_DAYS = 180
MAX_RECORDS = 200
MAX_TEXT = 1000
CENT = Decimal("0.01")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,60}")
_NUMBER = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![.,]?\d)")
_SYMBOLS = {"€": {"EUR"}, "£": {"GBP"}, "₹": {"INR"}, "¥": {"JPY", "CNY"},
            "$": {"USD", "CAD", "AUD", "NZD", "SGD", "HKD", "TWD", "MXN", "ARS", "CLP", "COP"}}
_CODES = {"BRL", "CHF", "DKK", "NOK", "SEK"}.union(*_SYMBOLS.values())
_SECTIONS = {"competitors", "customer_evidence", "positioning"}
_COMPETITOR = {"id", "name", "offer", "price", "currency", "observed_on", "source"}
_CUSTOMER = {"id", "observed_on", "source"}
_POSITIONING = {"statement", "for_customer", "customer_evidence", "competitors"}


class MarketError(ValueError):
    """A market record that cannot be used as written."""


def cents(value, what: str) -> Decimal:
    """An exact amount from a decimal string. Numbers are refused: a JSON float has already lost the cents."""
    if not isinstance(value, str):
        raise MarketError(f"{what} is a decimal string such as \"49.00\"")
    if not re.fullmatch(r"-?\d{1,15}(\.\d{1,2})?", value, re.ASCII):
        raise MarketError(f"{what} {value[:40]!r} is not an amount to the cent")
    return Decimal(value).quantize(CENT)


def day(value, what: str) -> date:
    """An exact ISO date, never a guess at day and month order."""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value, re.ASCII):
        raise MarketError(f"{what} is missing or not a YYYY-MM-DD date")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise MarketError(f"{what} {value} is not a calendar date") from None


def inert(text) -> str:
    """Untrusted text on one line inside a code span: no markup, no line of its own, no hidden characters."""
    flat = "".join(c if c.isprintable() else " " for c in str(text))
    return "`" + " ".join(flat.split()).replace("`", "'")[:MAX_TEXT] + "`"


def _fields(record, wanted: set, what: str) -> None:
    if not isinstance(record, dict):
        raise MarketError(f"{what} is not an object")
    if set(record) != wanted:
        missing, extra = sorted(wanted - set(record)), sorted(map(str, set(record) - wanted))
        raise MarketError(f"{what}" + (f" lacks {', '.join(missing)}" if missing else "")
                          + (f" has unknown fields {', '.join(extra)}" if extra else ""))


def _text(value, what: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT:
        raise MarketError(f"{what} is stated in 1 to {MAX_TEXT} characters")
    return value


def _fresh(record: dict, limit: int, today: date) -> date:
    """The last day the record stands."""
    observed = day(record["observed_on"], "observed_on")
    if observed > today:
        raise MarketError(f"observed_on {observed} is in the future")
    until = observed + timedelta(days=limit)
    if today > until:
        raise MarketError(f"stale: observed {observed}, and it stood {limit} days")
    return until


def _source(source, read) -> str:
    """The quote, once the citation is complete and, with ``read``, the source bytes hold it."""
    _fields(source, {"ref", "sha256", "quote"}, "source")
    ref, quote = _text(source["ref"], "source.ref"), _text(source["quote"], "source.quote")
    if not isinstance(source["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", source["sha256"]):
        raise MarketError("source.sha256 is not a sha256 hex digest")
    if read is not None:
        data = read(ref)
        if hashlib.sha256(data).hexdigest() != source["sha256"]:
            raise MarketError("the source bytes do not match the cited digest")
        if quote not in data.decode("utf-8", "replace"):
            raise MarketError("the source does not contain the quote")
    return quote


def _marked(quote: str, number: re.Match) -> set:
    """The currencies the text next to a number allows; empty when it names none."""
    before, after = quote[:number.start()].rstrip(), quote[number.end():].lstrip()
    named = [_SYMBOLS.get(mark, set()) for mark in (before[-1:], after[:1])]
    named += [{code} & _CODES for code in (*re.findall(r"\b[A-Z]{3}$", before), *re.findall(r"^[A-Z]{3}\b", after))]
    named = [n for n in named if n]
    return set.intersection(*named) if named else set()


def _competitor(record: dict, today: date, read) -> date:
    _fields(record, _COMPETITOR, "the record")
    _text(record["name"], "name"), _text(record["offer"], "offer")
    price = cents(record["price"], "price")
    if price < 0:
        raise MarketError("price is negative")
    if not isinstance(record["currency"], str) or not re.fullmatch(r"[A-Z]{3}", record["currency"]):
        raise MarketError("currency is a three-letter code such as USD")
    until = _fresh(record, COMPETITOR_MAX_AGE_DAYS, today)
    quote = _source(record["source"], read)
    stated = [_marked(quote, n) for n in _NUMBER.finditer(quote) if Decimal(n.group().replace(",", "")) == price]
    if not stated and not (price == 0 and re.search(r"\bfree\b", quote, re.I)):
        raise MarketError(f"the quote does not state the price {price}")
    if stated and not any(not marks or record["currency"] in marks for marks in stated):
        raise MarketError(f"the quote states {price} in {' or '.join(sorted(set().union(*stated)))}, "
                          f"not {record['currency']}")
    return until


def _customer(record: dict, today: date, read) -> date:
    _fields(record, _CUSTOMER, "the record")
    until = _fresh(record, CUSTOMER_MAX_AGE_DAYS, today)
    _source(record["source"], read)
    return until


def _standing(records, kind: str, check, today: date, read, refused: list) -> dict:
    """id -> (record, last day it stands); every other record goes to ``refused`` with its reason."""
    if not isinstance(records, list) or len(records) > MAX_RECORDS:
        refused.append({"what": kind, "why": f"not a list of at most {MAX_RECORDS} records"})
        return {}
    ids = [r.get("id") if isinstance(r, dict) else None for r in records]
    out = {}
    for n, (record, rid) in enumerate(zip(records, ids), 1):
        named = isinstance(rid, str) and _ID.fullmatch(rid)
        try:
            if not named:
                raise MarketError("no usable id")
            if ids.count(rid) > 1:
                raise MarketError("the id is used more than once")
            out[rid] = (record, check(record, today, read))
        except MarketError as exc:
            refused.append({"what": f"{kind} {rid if named else n}", "why": str(exc)})
    return out


def _positioning(stated, customers: dict, competitors: dict) -> None:
    if stated is None:
        raise MarketError("no positioning statement")
    _fields(stated, _POSITIONING, "positioning")
    _text(stated["statement"], "statement"), _text(stated["for_customer"], "for_customer")
    for field, known in (("customer_evidence", customers), ("competitors", competitors)):
        cited = stated[field]
        if not isinstance(cited, list) or not cited or not all(isinstance(c, str) for c in cited):
            raise MarketError(f"it cites no {field.replace('_', ' ')}")
        fallen = sorted(set(cited) - set(known))
        if fallen:
            raise MarketError(f"it rests on {field.replace('_', ' ')} that does not stand: {', '.join(fallen)[:200]}")


def assess_market(document, *, today: date, read=None) -> dict:
    """What the market evidence supports today. ``gaps`` names what a decision still lacks."""
    refused: list[dict] = []
    if document is None:
        document = {}
    elif not isinstance(document, dict) or set(document) - _SECTIONS:
        refused.append({"what": "market evidence", "why": f"not an object with only {', '.join(sorted(_SECTIONS))}"})
        document = {}
    competitors = _standing(document.get("competitors", []), "competitor", _competitor, today, read, refused)
    customers = _standing(document.get("customer_evidence", []), "customer evidence", _customer, today, read, refused)
    positioning, why = document.get("positioning"), None
    try:
        _positioning(positioning, customers, competitors)
    except MarketError as exc:
        positioning, why = None, str(exc)
    untils = [until for _, until in (*competitors.values(), *customers.values())]
    return {"competitors": [record for record, _ in competitors.values()],
            "customer_evidence": [record for record, _ in customers.values()],
            "refused": refused, "positioning": positioning, "positioning_refused": why,
            "stands_until": min(untils).isoformat() if untils else None,
            "gaps": ([] if competitors else ["competitor_evidence"]) + ([] if positioning else ["positioning"])}
