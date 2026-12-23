"""Surplus to capability investment, only by founder decision, with the effect declared before and measured after.

Directive section 46 (S46.A2). A venture's books (greg/venture_books.py) state a surplus only after its signed
obligations and reserves are funded from verified revenue. From that surplus GREG may ask, never act:

    propose  -> one REINVESTMENT ask: invest part of one venture's surplus in one named capability. Before any answer,
                the ask fixes its effect: a ledger metric of that venture, its baseline measured now, the target it must
                reach and the date it is measured by. An amount above the surplus, a target that is no improvement or a
                date already past is refused and the refusal recorded.
    founder  -> answers the ask with a signed DECISION (approve or reject). An approve buys nothing: the purchase, if
                any, is the founder's own act (authority_requested says so), and the answer is in missions'
                NO_AUTHORITY_ASKS, so it authorizes no effect a revoked device could reuse.
    evaluate -> on or after the declared date, and only for an ask the founder approved with a signed DECISION, the
                same metric is measured from the ledger again: RETAIN when it reached the target, REGRESS otherwise.
                Once per ask; the first evaluation stands.

GREG moves no money and changes no authority here. Whether the investment *caused* the change is not identified:
RETAIN means the declared bar was met by the declared date, and the record says so.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation

from greg import asks, venture_books
from greg.journal import Journal, iso
from provenance.ledger import sha256_json

KIND = "REINVESTMENT"
RETAIN, REGRESS = "RETAIN", "REGRESS"
METRICS = {
    "closed_cases": "closed N3 cases of the venture (greg.venture_books cases)",
    "verified_revenue": "the venture's verified revenue, reconciled to the cent (greg.venture_books)",
}


class ReinvestmentError(ValueError):
    """A reinvestment the ledger cannot support, or an evaluation it does not allow yet."""


def _book(journal: Journal, venture: str, currency: str) -> dict | None:
    return next((b for b in venture_books.books(journal)
                 if b["venture"] == venture and b["currency"] == currency.upper()), None)


def measure(journal: Journal, venture: str, currency: str, metric: str) -> Decimal:
    if metric not in METRICS:
        raise ReinvestmentError(f"metric is one of {sorted(METRICS)}")
    book = _book(journal, venture, currency) or {"cases": [], "verified_revenue": "0"}
    return Decimal(len(book["cases"])) if metric == "closed_cases" else Decimal(book["verified_revenue"])


def _refuse(journal: Journal, proposal: dict, why: str, now: datetime):
    journal.record("reinvestment.refused", {**proposal, "why": why, "at": iso(now)},
                   key=[sha256_json(proposal), iso(now)])
    raise ReinvestmentError(why)


def dated_obligations(journal: Journal, venture: str, currency: str) -> tuple[list, str]:
    """The obligations Alfonso signed with dates (``VENTURE_CASH``), and the words that say the surplus does not hold
    them. They are disclosed, not subtracted: the same debt may already be in a waterfall tier."""
    from greg.venture_figures import signed_cash
    due = (signed_cash(journal).get((venture, currency)) or {}).get("obligations", [])
    return due, f"; your {len(due)} signed dated obligation(s), {sum(Decimal(o['amount']) for o in due)} {currency} " \
                "in all, are not taken off it" if due else ""


def propose(journal: Journal, *, venture: str, currency: str, capability: str, amount: str, metric: str,
            target: str, measure_by: datetime, now: datetime) -> dict:
    """Raise one founder ask to invest ``amount`` of the venture's surplus in ``capability``, effect pre-declared."""
    proposal = {"venture": venture, "currency": currency.upper(), "capability": capability, "amount": str(amount),
                "metric": metric, "target": str(target), "measure_by": iso(measure_by)}
    try:
        value, goal = Decimal(str(amount)), Decimal(str(target))
    except InvalidOperation:
        _refuse(journal, proposal, "amount and target are numbers", now)
    if not (str(capability).strip() and value.is_finite() and value > 0):
        _refuse(journal, proposal, "a reinvestment names a capability and a positive amount", now)
    book = _book(journal, venture, currency)
    if book is None or not venture_books.reinvestable(book):
        _refuse(journal, proposal, "no surplus: " + ((book or {}).get("why") or "the venture has no books"), now)
    surplus = Decimal(book["surplus_for_reinvestment"])
    if value > surplus:
        _refuse(journal, proposal, f"amount {value} exceeds the surplus {surplus} {proposal['currency']}", now)
    due, dated = dated_obligations(journal, venture, proposal["currency"])
    if metric not in METRICS:
        _refuse(journal, proposal, f"metric is one of {sorted(METRICS)}", now)
    baseline = measure(journal, venture, currency, metric)
    if not goal > baseline:
        _refuse(journal, proposal, f"target {goal} is no improvement on the baseline {baseline}", now)
    if measure_by <= now:
        _refuse(journal, proposal, "the effect is measured at a later date than now", now)
    effect = {"metric": metric, "meaning": METRICS[metric], "baseline": str(baseline), "target": str(goal),
              "measure_by": iso(measure_by)}
    request_id = "req-reinvest-" + sha256_json(proposal)[7:23]
    if any(e.payload["request_id"] == request_id for e in journal.replay("decision.requested")):
        raise ReinvestmentError(f"{request_id} was already asked")
    message = asks.resource_request(
        request_id=request_id, kind=KIND, resource="build", scope_digest=sha256_json({**proposal, "effect": effect}),
        why_now=f"{venture} has {surplus} {proposal['currency']} of surplus after its signed obligations and reserves{dated}",
        recommendation=f"invest {value} {proposal['currency']} in {capability} if you judge it worth the declared "
                       f"effect: {metric} from {baseline} to {goal} by {effect['measure_by']}",
        expected_effect=f"{metric} reaches {goal} by {effect['measure_by']}; measured from the ledger then, and the "
                        "investment is kept (RETAIN) only if it did",
        options=[{"option": f"invest {value} {proposal['currency']} in {capability}",
                  "cost": f"{value} {proposal['currency']} of surplus, spent by you; GREG moves no money",
                  "expected_effect": f"{metric} from {baseline} to {goal} by {effect['measure_by']}"},
                 {"option": "do nothing: keep the surplus", "cost": "none",
                  "expected_effect": "the surplus stays unspent; no evaluation is made"}],
        evidence={"books": book, "declared_effect": effect, **({"dated_obligations": due} if due else {})},
        uncertainty="the declared effect is a bar, not a forecast; meeting it would not identify the investment as "
                    "its cause",
        authority_requested={"spend": f"none by GREG; any purchase of {capability} is your own act"},
        consequence_of_no_response="nothing is bought and nothing is evaluated",
        created_at=iso(now), venture=venture, currency=proposal["currency"], capability=capability,
        amount=str(value), declared_effect=effect)
    return asks.record(journal, message)


def _approved(journal: Journal, request_id: str) -> dict | None:
    from greg.missions import signed_answer
    signed = {e.payload.get("digest"): e.payload for e in journal.replay("command.accepted")}
    for event in journal.replay("decision.answered"):
        row = event.payload
        if row.get("request_id") == request_id and signed_answer(signed, request_id, row) is not None:
            return row
    return None


def evaluate(journal: Journal, request_id: str, *, now: datetime) -> dict:
    """RETAIN or REGRESS one approved reinvestment, once, on or after its declared date."""
    done = [e.payload for e in journal.replay("reinvestment.evaluated") if e.payload["request_id"] == request_id]
    if done:
        return done[0]
    ask = next((e.payload for e in journal.replay("decision.requested")
                if e.payload["request_id"] == request_id and e.payload.get("kind") == KIND), None)
    if ask is None:
        raise ReinvestmentError(f"no reinvestment ask {request_id}")
    answer = _approved(journal, request_id)
    if answer is None or answer.get("answer") != "approve":
        raise ReinvestmentError("only a reinvestment the founder approved with a signed DECISION is evaluated")
    effect = ask["declared_effect"]
    if now < datetime.fromisoformat(effect["measure_by"]):
        raise ReinvestmentError(f"the effect is measured on or after {effect['measure_by']}, not before")
    measured = measure(journal, ask["venture"], ask["currency"], effect["metric"])
    decision = RETAIN if measured >= Decimal(effect["target"]) else REGRESS
    return journal.record("reinvestment.evaluated", {
        "request_id": request_id, "venture": ask["venture"], "capability": ask["capability"],
        "amount": ask["amount"], "currency": ask["currency"], "metric": effect["metric"],
        "baseline": effect["baseline"], "target": effect["target"], "measured": str(measured),
        "decision": decision, "approved_by": answer["command_digest"], "at": iso(now),
        "causation": "not identified: the declared bar was or was not met by the declared date"},
        key=request_id).payload


def evaluations(journal: Journal) -> list[dict]:
    return [e.payload for e in journal.replay("reinvestment.evaluated")]
