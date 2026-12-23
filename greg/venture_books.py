"""Venture books: reconciled revenue through the founder's waterfall, and capability transfer (node N7).

Two measurements from the body ledger. GREG moves no money and allocates nothing; these are books.

1. **Books.** Revenue counts only from business cases that closed node N3 (founder-signed, paid to
   the cent by ``business.reconcile``, people did every outward act, appraised VERIFIED, accepted
   by Alfonso). Per venture and currency it runs through the Kernel's own allocation waterfall
   (``capital/treasury.py`` over ``capital/allocation-policy.yaml``) against the per-tier amounts
   Alfonso signed with ``TREASURY_REQUIREMENTS``. Surplus for founder-authorized reinvestment
   exists only after every tier above reinvestment is fully funded; with no signed requirements
   there is no surplus figure at all, not a zero. The waterfall runs on revenue **net of each case's
   after-life** (``greg/business_loop.after_life``): refunds and chargebacks found under the case's
   reference in the statement Alfonso exports are taken off, a case refunded in full counts as
   terminated and keeps nothing, and while any case's after-life is undecided there is no surplus
   figure for its venture, because what is owed back is unknown.
2. **Transfer.** A procedure ratified from one venture's verified cases (``greg/sop.py``) and run in
   a second venture is a capability transplant. It counts when at least two of its runs there
   closed N3 and they cost fewer founder interventions, less model spend or less time per verified
   outcome than the runs that taught it, with no run failing appraisal or being rejected.

A venture whose trust floor is broken (``greg/trust_floors.py``) has no surplus figure, whatever it earned.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re

from capital.treasury import RegenerativeTreasury, TreasuryError, load_waterfall
from greg.journal import Journal

REINVESTMENT_TIER = "high_return_reinvestment_in_validated_operations"
VENTURE = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")
CURRENCY = re.compile(r"^[A-Z]{3}$")
CENT = Decimal("0.01")
MIN_TRANSFER_RUNS = 2


def reinvestable(row: dict) -> bool:
    """True only when a signed waterfall leaves a positive surplus (an amount, never a string match)."""
    value = row.get("surplus_for_reinvestment")
    return value is not None and Decimal(value) > 0


class BooksError(ValueError):
    """A treasury declaration that cannot be read as written."""


def protected_tiers() -> list[str]:
    """Obligation and reserve tiers that must be fully funded before any reinvestment."""
    tiers = load_waterfall()
    return tiers[:tiers.index(REINVESTMENT_TIER)]


def validate_requirements(body: dict) -> dict:
    """``TREASURY_REQUIREMENTS``: Alfonso's per-tier amounts for one venture and currency."""
    if set(body) != {"venture", "currency", "requirements"}:
        raise BooksError("treasury requirements name exactly venture, currency and requirements")
    if not isinstance(body["venture"], str) or not VENTURE.fullmatch(body["venture"]):
        raise BooksError("venture is a short lowercase name (letters, digits, hyphens)")
    if not isinstance(body["currency"], str) or not CURRENCY.fullmatch(body["currency"]):
        raise BooksError("currency is a three-letter code such as USD")
    tiers, requirements = load_waterfall(), body["requirements"]
    if not isinstance(requirements, dict) or not requirements:
        raise BooksError("requirements map waterfall tiers to amounts")
    unknown = sorted(set(requirements) - set(tiers))
    if unknown:
        raise BooksError(f"unknown waterfall tiers {unknown}; the order is capital/allocation-policy.yaml")
    clean = {}
    for tier, amount in requirements.items():
        try:
            value = Decimal(str(amount))
        except InvalidOperation:
            raise BooksError(f"{tier}: {amount!r} is not an amount") from None
        if not value.is_finite() or value < 0 or value != value.quantize(CENT):
            raise BooksError(f"{tier}: an amount is zero or more, to the cent")
        clean[tier] = str(value.quantize(CENT))
    return {"venture": body["venture"], "currency": body["currency"],
            "requirements": {t: clean[t] for t in tiers if t in clean}}


def declared(journal: Journal) -> dict:
    """(venture, currency) -> the latest signed requirements."""
    return {(e.payload["venture"], e.payload["currency"]): e.payload
            for e in journal.replay("treasury.requirements")}


def _closed_cases(journal: Journal) -> dict:
    """mission_id -> (venture, currency, amount) for business cases that closed N3."""
    from greg.path import business_loop_closed
    specs = {e.payload["mission_id"]: e.payload["spec"] for e in journal.replay("mission.registered")}
    out = {}
    for case in business_loop_closed(journal)["cases"]:
        spec = specs[case["mission_id"]]
        paid = next(c for c in spec["success_checks"] if c["sensor"].get("capability") == "business.reconcile")
        params = paid["sensor"]["params"]
        out[case["mission_id"]] = (spec.get("venture"), str(params["currency"]).upper(),
                                   Decimal(str(params["amount"])))
    return out


def _after_life(journal: Journal, mission_ids) -> dict:
    """mission_id -> the case's after-life, read from the statement its signed ``paid`` check names."""
    from greg.business_loop import UNDECIDED, after_life
    specs = {e.payload["mission_id"]: e.payload["spec"] for e in journal.replay("mission.registered")}
    references = [str(c["sensor"]["params"]["reference"]).strip() for s in specs.values()
                  for c in s.get("success_checks", []) if c.get("sensor", {}).get("capability") == "business.reconcile"]
    out = {}
    for mid in mission_ids:
        paid = [c for c in (specs.get(mid) or {}).get("success_checks", [])
                if c.get("sensor", {}).get("capability") == "business.reconcile"]
        out[mid] = (after_life(paid[0]["sensor"]["params"], references) if len(paid) == 1 else
                    {"state": UNDECIDED, "net": None, "why": "no single signed reconciliation for this case"})
    return out


class _Sink:
    """The treasury's ledger interface, kept in memory: these are projections, not postings."""

    def __init__(self):
        self.events = []

    def append(self, kind, payload):
        self.events.append(payload)


def books(journal: Journal, now=None) -> list[dict]:
    """Per venture and currency: verified revenue, the waterfall, and any reinvestable surplus."""
    cases, signed = _closed_cases(journal), declared(journal)
    lives = _after_life(journal, [m for m, (venture, _, _) in cases.items() if venture])
    revenue = {}
    for mid, (venture, currency, amount) in cases.items():
        if venture:
            entry = revenue.setdefault((venture, currency), {"revenue": Decimal(0), "gross": Decimal(0),
                                                             "cases": [], "after_life": {}, "undecided": []})
            life = lives[mid]
            entry["gross"] += amount
            entry["cases"].append(mid)
            entry["after_life"][mid] = {k: life[k] for k in ("state", "net", "refunded", "charged_back", "why",
                                                             "sha256") if k in life}
            if life["net"] is None:
                entry["undecided"].append(mid)
            else:
                entry["revenue"] += Decimal(life["net"])
    protected = protected_tiers()
    out = []
    for key in sorted(set(revenue) | set(signed)):
        venture, currency = key
        total = revenue.get(key, {"revenue": Decimal(0), "gross": Decimal(0), "cases": [], "after_life": {},
                                  "undecided": []})
        net = None if total["undecided"] else str(total["revenue"].quantize(CENT))
        row = {"venture": venture, "currency": currency, "verified_revenue": net,
               "gross_revenue": str(total["gross"].quantize(CENT)),
               "reversed": None if net is None else str((total["gross"] - total["revenue"]).quantize(CENT)),
               "cases": sorted(total["cases"]), "after_life": total["after_life"]}
        if total["undecided"]:
            row.update(surplus_for_reinvestment=None, undecided_cases=sorted(total["undecided"]),
                       why="the after-life of " + ", ".join(sorted(total["undecided"])) + " is undecided (refunds or "
                           "chargebacks unknown), so no net revenue and no surplus can be stated")
            out.append(row)
            continue
        if key not in signed:
            row.update(surplus_for_reinvestment=None,
                       why="no signed TREASURY_REQUIREMENTS: obligations and reserves are unknown, so no surplus "
                           "can be stated")
            out.append(row)
            continue
        requirements = {t: Decimal(v) for t, v in signed[key]["requirements"].items()}
        unprotected = [t for t in requirements if t not in protected]
        treasury = RegenerativeTreasury(_Sink())
        try:
            allocation = treasury.allocate(float(total["revenue"]),
                                           {t: float(v) for t, v in requirements.items()})
        except TreasuryError as exc:
            row.update(surplus_for_reinvestment=None, why=str(exc))
            out.append(row)
            continue
        funded = {t: Decimal(str(v)).quantize(CENT) for t, v in allocation.items()}
        short = {t: str((requirements[t] - funded.get(t, Decimal(0))).quantize(CENT))
                 for t in protected if requirements.get(t, Decimal(0)) > funded.get(t, Decimal(0))}
        held = sum((requirements.get(t, Decimal(0)) for t in protected), Decimal(0))
        # The waterfall funds protected tiers first, so any shortfall already means revenue < held.
        surplus = max(total["revenue"] - held, Decimal(0))
        row.update(requirements_signed={t: str(v) for t, v in requirements.items()},
                   funded={t: str(v) for t, v in funded.items()}, protected_shortfall=short,
                   surplus_for_reinvestment=str(surplus.quantize(CENT)),
                   requirements_below_reinvestment=unprotected)
        if short:
            row["why"] = "obligations or reserves are not fully funded; nothing is available to reinvest"
        out.append(row)
    from greg import trust_floors
    return trust_floors.hold(out, trust_floors.floors(journal, now))


def _per_outcome(rows: list, field: str):
    values = [r[field] for r in rows if r.get(field) is not None]
    return round(sum(values) / len(values), 4) if values and len(values) == len(rows) else None


def transfers(journal: Journal) -> list[dict]:
    """Ratified procedures taught in one venture and run in another, with what the transplant cost."""
    from greg import sop
    specs = {e.payload["mission_id"]: e.payload["spec"] for e in journal.replay("mission.registered")}
    closed = _closed_cases(journal)
    out = []
    for entry in sop.trend(journal)["procedures"]:
        if entry["state"] != "RATIFIED":
            continue
        taught = entry["baseline"]["missions"]
        origin = {specs[r["mission_id"]].get("venture") for r in taught}
        if len(origin) != 1 or None in origin:
            continue
        source = origin.pop()
        by_venture = {}
        for r in entry["sop_runs"]["missions"]:
            target = specs[r["mission_id"]].get("venture")
            if target and target != source and r["mission_id"] in closed:
                by_venture.setdefault(target, []).append(r)
        for target, runs in sorted(by_venture.items()):
            measures = {}
            for field in ("interventions", "model_cost_usd", "hours_to_close"):
                before, after = _per_outcome(taught, field), _per_outcome(runs, field)
                measures[field] = {"taught_in_" + source: before, "run_in_" + target: after}
            lower = [f for f, m in measures.items() if None not in m.values()
                     and list(m.values())[1] < list(m.values())[0]]
            higher = [f for f, m in measures.items() if None not in m.values()
                      and list(m.values())[1] > list(m.values())[0] and f != "hours_to_close"]
            quality = not entry["sop_runs"]["quality_failures"]
            row = {"procedure_id": entry["procedure_id"], "from_venture": source, "to_venture": target,
                   "runs": len(runs), "missions": [r["mission_id"] for r in runs],
                   "taught": [r["mission_id"] for r in taught], "per_outcome": measures,
                   "lower": lower, "quality_held": quality,
                   "faster_or_cheaper": bool(lower) and not higher and quality and len(runs) >= MIN_TRANSFER_RUNS}
            if not row["faster_or_cheaper"]:
                row["why_not"] = ([f"{len(runs)} of {MIN_TRANSFER_RUNS} closed runs in {target}"]
                                  if len(runs) < MIN_TRANSFER_RUNS else []) + \
                                 (["no measure fell"] if not lower else []) + \
                                 ([f"{', '.join(higher)} rose"] if higher else []) + \
                                 (["quality not held"] if not quality else [])
            out.append(row)
    return out


# -- the wedge ladder (directive section 63) ----------------------------------------------------------------------

RUNGS = ("SERVICE", "PROCESS", "PROOF", "TRUST", "DEFAULT", "INFRASTRUCTURE")
# What the body ledger can show for each rung of section 63's ladder. These are proxies: the ledger proves GREG's
# own order of events, not a market's behaviour. A rung no ledger record can show is reported as such, never met.
RUNG_RULES = {
    "SERVICE": "at least one of the venture's business cases closed N3",
    "PROCESS": "a procedure taught only by this venture's closed cases was ratified by the founder",
    "PROOF": "that procedure produced at least two verified runs that closed N3 in this venture, and no run from it "
             "failed appraisal, was rejected or ended",
    "TRUST": "a buyer the founder named in one closed case is named in a later closed case: the buyer came back",
    "DEFAULT": "no ledger record shows outside parties routing their transactions through this venture by default",
    "INFRASTRUCTURE": "no ledger record shows others building on this venture's process as infrastructure",
}
RECORDABLE = ("SERVICE", "PROCESS", "PROOF", "TRUST")
MIN_PROOF_RUNS = 2
MIN_TREND_CASES = 4             # two cases a half, or the trend is not stated


def _norm_buyer(name) -> str | None:
    return " ".join(str(name).split()).casefold() if isinstance(name, str) and name.strip() else None


def _half_means(values: list) -> tuple:
    half = len(values) // 2
    early, late = values[:half], values[-half:]
    return round(sum(early) / len(early), 4), round(sum(late) / len(late), 4)


def friction_trend(cases: list[dict]) -> dict:
    """Participant friction over a venture's closed cases, in the order they closed: founder interventions and hours
    to close per case. The earliest half is compared with the latest half; fewer than four cases state no trend.
    A falling figure is less friction; nothing here says why it fell."""
    out = {"cases": len(cases)}
    if len(cases) < MIN_TREND_CASES:
        out["trend"] = None
        out["why_not"] = f"{len(cases)} of {MIN_TREND_CASES} closed cases: no trend is stated"
        return out
    for field in ("interventions", "hours_to_close"):
        values = [c.get(field) for c in cases]
        if any(v is None for v in values):
            out[field] = {"trend": None, "why_not": "unknown for some case"}
            continue
        early, late = _half_means(values)
        out[field] = {"earliest_half": early, "latest_half": late,
                      "trend": "falling" if late < early else "rising" if late > early else "flat"}
    out["trend"] = {f: out[f]["trend"] for f in ("interventions", "hours_to_close")}
    return out


def _next_rung(position: str | None) -> str | None:
    if position is None:
        return RUNGS[0]
    i = RUNGS.index(position)
    return RUNGS[i + 1] if i + 1 < len(RUNGS) else None


def ladder(facts: dict) -> list[dict]:
    """Each venture's position on SERVICE -> PROCESS -> PROOF -> TRUST -> DEFAULT -> INFRASTRUCTURE from ledger facts.

    ``facts``: venture -> {"cases": [{"mission_id", "buyer", "interventions", "hours_to_close"}] in close order,
    "procedures": [{"procedure_id", "verified_runs": [mission ids closed N3 here], "quality_failures": int}],
    "structural_only": [mission ids not at the founder tier]}. The position is the last rung met with every rung
    below it met; a rung above an unmet one is not reached, whatever its own evidence."""
    out = []
    for venture in sorted(facts):
        f = facts[venture]
        cases, procedures = f.get("cases", []), f.get("procedures", [])
        rungs = {}
        rungs["SERVICE"] = {"met": bool(cases), "evidence": [c["mission_id"] for c in cases]}
        rungs["PROCESS"] = {"met": bool(procedures), "evidence": [p["procedure_id"] for p in procedures]}
        proven = [p for p in procedures
                  if len(p.get("verified_runs", [])) >= MIN_PROOF_RUNS and not p.get("quality_failures")]
        rungs["PROOF"] = {"met": bool(proven),
                          "evidence": [f"{p['procedure_id']}: {len(p['verified_runs'])} verified runs" for p in proven]}
        seen, back = {}, []
        for c in cases:
            buyer = _norm_buyer(c.get("buyer"))
            if buyer is None:
                continue
            if buyer in seen:
                back.append(f"{seen[buyer]} then {c['mission_id']}")
            else:
                seen[buyer] = c["mission_id"]
        rungs["TRUST"] = {"met": bool(back), "evidence": back}
        for name in RUNGS:
            rungs.setdefault(name, {"met": False, "evidence": [], "recordable": False})
            rungs[name].setdefault("recordable", True)
            rungs[name]["rule"] = RUNG_RULES[name]
        position = None
        for name in RUNGS:
            if not rungs[name]["met"]:
                break
            position = name
        structural = sorted(f.get("structural_only", []))
        out.append({"venture": venture, "position": position,
                    "next_rung": _next_rung(position),
                    "rungs": rungs, "friction": friction_trend(cases),
                    "evidence_level": "NONE" if not cases else
                    ("STRUCTURAL_CANDIDATE" if structural else "FOUNDER_TIER"),
                    **({"not_founder_tier": structural} if structural else {}),
                    "reality": "proxies from the body ledger; whether the market treats this venture as a default "
                               "or as infrastructure needs outside parties (S63.A3), not this ledger"})
    return out


def _signed_buyer(spec: dict):
    """The buyer the founder signed: a business-case template names it in its inputs, a run of a ratified
    procedure in its slots."""
    provenance = spec.get("provenance") or {}
    for part in ("inputs", "slots"):
        buyer = (provenance.get(part) or {}).get("buyer")
        if buyer is not None:
            return buyer
    return None


def _venture_facts(journal: Journal) -> dict:
    """The ledger facts ``ladder`` reads, per venture."""
    from greg import sop
    from greg.path import business_loop_closed
    specs = {e.payload["mission_id"]: e.payload["spec"] for e in journal.replay("mission.registered")}
    registered = {e.payload["mission_id"]: e.occurred_at for e in journal.replay("mission.registered")}
    achieved = {e.payload["mission_id"]: e.occurred_at for e in journal.replay("mission.achieved")}
    closed = _closed_cases(journal)
    refused = set((business_loop_closed(journal).get("not_founder_tier") or {}))
    costs = sop._mission_costs(journal)
    facts: dict = {}
    order = sorted(closed, key=lambda m: (achieved.get(m) or "", m))
    for mid in order:
        venture = closed[mid][0]
        if not venture:
            continue
        spec = specs.get(mid, {})
        hours = None
        if mid in achieved and mid in registered:
            hours = round(max(0.0, (sop._instant(achieved[mid]) - sop._instant(registered[mid]))
                              .total_seconds() / 3600), 2)
        entry = facts.setdefault(venture, {"cases": [], "procedures": [], "structural_only": []})
        entry["cases"].append({"mission_id": mid,
                               "buyer": _signed_buyer(spec),
                               "interventions": sum(costs[mid]["interventions"].values()),
                               "hours_to_close": hours})
        if mid in refused:
            entry["structural_only"].append(mid)
    for proc in sop.trend(journal)["procedures"]:
        if proc["state"] != "RATIFIED":
            continue
        taught = {specs.get(r["mission_id"], {}).get("venture") for r in proc["baseline"]["missions"]}
        if len(taught) != 1 or None in taught:
            continue
        venture = taught.pop()
        if venture not in facts:
            continue
        runs = [r["mission_id"] for r in proc["sop_runs"]["missions"]
                if r["mission_id"] in closed and closed[r["mission_id"]][0] == venture]
        facts[venture]["procedures"].append({"procedure_id": proc["procedure_id"], "verified_runs": runs,
                                             "quality_failures": len(proc["sop_runs"]["quality_failures"])})
    return facts


def wedge_ladder(journal: Journal) -> list[dict]:
    """Directive section 63: each venture's place on the wedge ladder and its participant-friction trend."""
    return ladder(_venture_facts(journal))
