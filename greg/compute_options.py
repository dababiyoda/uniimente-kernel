"""What a COMPUTE ask can say about its options: whether the optimization it recommended helped, and what cloud and
an additional node would cost at this body's own measured use (directive sections 48 and 71: "TEST SOFTWARE
OPTIMIZATION", then "COMPARE LOCAL / CLOUD / NEW HARDWARE").

Read-only. Prices are the founder's: GREG reads them from ``<home>/compute-prices.json``, fetches none and invents
none, and an option without one stays "unpriced". The file is information for one recommendation; it grants nothing,
and nothing here buys, rents or enrolls anything.

    {"cloud": {"usd_per_hour": 0.68, "source": "provider price page", "as_of": "2026-12-23"},
     "node":  {"usd": 900, "life_months": 36, "source": "shop quote", "as_of": "2026-12-23"}}
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import statistics

from greg import compute
from greg.journal import Journal

PRICES_FILE = "compute-prices.json"
PRICES_MAX_BYTES = 64 * 1024
PRICE_MAX_AGE_DAYS = 90             # declared: past this a price is shown as stale and decides nothing
FIELDS = {"cloud": ("usd_per_hour",), "node": ("usd", "life_months")}
MONTH_HOURS = 720.0                 # 30 days
HISTORY_DAYS = 30
MIN_HISTORY_HOURS = 24.0            # less history than a day is not projected to a month
GAP_FACTOR = 3.0                    # telemetry further apart than this many usual gaps: the body was down between
STEPS_COMPARED = 20                 # per side, the latest before the answer and the latest after it
# More memory, cores or IO bandwidth can be rented or added as a node; free disk on this body cannot.
COMPARABLE = ("memory", "io", "cpu")
NOT_COUNTED = "not counted: power, your installation time, data transfer and the cost of data leaving this body"


def read_prices(home: Path | None, *, now: datetime) -> dict:
    """{"cloud": entry or None, "node": entry or None, "problems": [...]}. A malformed entry is a named problem and
    is not used; reading never raises, because the body's loop calls it."""
    out = {"cloud": None, "node": None, "problems": []}
    path = Path(home) / PRICES_FILE if home is not None else None
    if path is None or not path.exists():
        return out
    try:
        if not path.is_file() or path.stat().st_size > PRICES_MAX_BYTES:
            raise ValueError(f"not a file of at most {PRICES_MAX_BYTES} bytes")
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
    except (OSError, ValueError, RecursionError) as exc:
        out["problems"].append(f"{PRICES_FILE}: {str(exc)[:160] or type(exc).__name__}")
        return out
    for option, fields in FIELDS.items():
        if option not in data:
            continue
        entry = data[option]
        try:
            out[option] = _entry(entry, fields, now.date())
        except ValueError as exc:
            out["problems"].append(f"{PRICES_FILE} {option}: {exc}")
    return out


def _entry(entry, fields: tuple, today: date) -> dict:
    if not isinstance(entry, dict):
        raise ValueError("not an object")
    kept = {}
    for field in fields:
        value = entry.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value < 1e12:
            raise ValueError(f"{field} must be a positive number")
        kept[field] = value
    source = entry.get("source")
    if not isinstance(source, str) or not source.strip():
        raise ValueError("source must say where the price comes from")
    try:
        as_of = date.fromisoformat(entry.get("as_of"))
    except (TypeError, ValueError):
        raise ValueError("as_of must be a date, YYYY-MM-DD") from None
    if as_of > today:
        raise ValueError("as_of is in the future")
    return {**kept, "source": source.strip()[:200], "as_of": as_of.isoformat(),
            "stale": today - as_of > timedelta(days=PRICE_MAX_AGE_DAYS)}


def constrained_use(journal: Journal, resource: str) -> dict:
    """Measured hours this resource was constrained, from telemetry, and their projection to 30 days. An interval
    counts when the samples at both its ends meet the resource's rule and the body was sampling between them."""
    rows = [(compute._when(e.occurred_at), e.payload) for e in journal.replay("compute.telemetry")]
    rows = [r for r in rows if rows[-1][0] - r[0] <= timedelta(days=HISTORY_DAYS)] if rows else []
    gaps = [(b[0] - a[0]).total_seconds() for a, b in zip(rows, rows[1:])]
    usual = statistics.median([g for g in gaps if g > 0] or [0])
    held = compute.RULES[resource][0]
    seconds = sum(g for g, a, b in zip(gaps, rows, rows[1:])
                  if 0 < g <= GAP_FACTOR * usual and held(a[1]) and held(b[1]))
    span = (rows[-1][0] - rows[0][0]).total_seconds() / 3600 if rows else 0.0
    out = {"resource": resource, "constrained_hours": round(seconds / 3600, 3), "history_hours": round(span, 3),
           "hours_per_30_days": None}
    if span < MIN_HISTORY_HOURS:
        return {**out, "note": f"less than {MIN_HISTORY_HOURS:.0f} hours of telemetry, so nothing is projected"}
    return {**out, "hours_per_30_days": round(seconds / 3600 / span * MONTH_HOURS, 2),
            "note": "a projection: the next 30 days are assumed to look like the measured ones"}


def compare(use: dict, prices: dict) -> dict:
    """Cloud against an additional node per 30 days at the measured use, or the reason there is no comparison."""
    cloud, node, hours = prices["cloud"], prices["node"], use["hours_per_30_days"]
    out = {"cheaper": None, "cloud_usd_per_30_days": None, "node_usd_per_30_days": None, "break_even_hours": None}
    if use["resource"] not in COMPARABLE:
        return {**out, "reason": f"cloud or another node does not add {use['resource']} to this body"}
    missing = [o for o, p in (("cloud", cloud), ("node", node)) if p is None]
    if cloud and hours is not None:
        out["cloud_usd_per_30_days"] = round(hours * cloud["usd_per_hour"], 2)
    if node:
        out["node_usd_per_30_days"] = round(node["usd"] / node["life_months"], 2)
    if missing:
        return {**out, "reason": "no price for " + " and ".join(missing)}
    out["break_even_hours"] = round(node["usd"] / node["life_months"] / cloud["usd_per_hour"], 2)
    stale = [o for o, p in (("cloud", cloud), ("node", node)) if p["stale"]]
    if stale:
        return {**out, "reason": f"the {' and '.join(stale)} price is more than {PRICE_MAX_AGE_DAYS} days old"}
    if hours is None:
        return {**out, "reason": use["note"]}
    if hours == out["break_even_hours"]:
        return {**out, "reason": "the two cost the same at the measured use"}
    cheaper = "cloud" if hours < out["break_even_hours"] else "node"
    return {**out, "cheaper": cheaper, "reason": f"{hours} constrained hours per 30 days against a break-even of "
                                                 f"{out['break_even_hours']}"}


def optimization_result(journal: Journal, standing: dict) -> dict:
    """Did the workload the last closed ask named get faster after it closed? ``result`` is IMPROVED, NOT_IMPROVED or
    UNTESTED. It compares recorded step times, so a change in inputs or load moves it too: it says what was measured,
    not that the optimization caused it."""
    if standing["closed_at"] is None:
        return {"result": "UNTESTED", "reason": "no earlier ask has been answered"}
    earlier = [e.payload for e in journal.replay("decision.requested") if e.payload.get("request_id")
               in standing["closed"]]
    work = ((earlier[-1].get("evidence") or {}).get("workload") or {}) if earlier else {}
    name = (work.get("heaviest") or {}).get("capability")
    if name is None:
        return {"result": "UNTESTED", "reason": "the earlier ask named no workload"}
    steps = [s for s in compute.step_times(journal) if s["capability"] == name and s["position"] is not None]
    before = [s["seconds"] for s in steps if s["position"] <= standing["closed_at"]][-STEPS_COMPARED:]
    after = [s["seconds"] for s in steps if s["position"] > standing["closed_at"]][-STEPS_COMPARED:]
    out = {"workload": name, "steps_before": len(before), "steps_after": len(after)}
    if min(len(before), len(after)) < compute.MIN_REPLICATES:
        return {**out, "result": "UNTESTED", "reason": f"fewer than {compute.MIN_REPLICATES} timed steps of {name} "
                                                       "before or after the last answer"}
    p, method = compute._rank_sum_p(before, after)
    faster = p <= compute.ALPHA and statistics.median(after) < statistics.median(before)
    return {**out, "median_before": round(statistics.median(before), 3),
            "median_after": round(statistics.median(after), 3), "p_value": round(p, 6), "method": method,
            "result": "IMPROVED" if faster else "NOT_IMPROVED",
            "reason": "step times fell beyond chance" if faster else "step times did not fall beyond chance"}


def facts(journal: Journal, resource: str, standing: dict, home: Path | None, *, now: datetime | None = None) -> dict:
    """Everything the ask says about its options, from the ledger and the founder's price file."""
    prices = read_prices(home, now=now or datetime.now(timezone.utc))
    use = constrained_use(journal, resource)
    return {"optimization": optimization_result(journal, standing), "use": use, "prices": prices,
            "comparison": compare(use, prices)}


def recommendation(found: dict) -> str:
    """Optimization first until it has been measured; then the cheaper priced option, or the prices that are missing."""
    tested, comparison = found["optimization"], found["comparison"]
    if tested["result"] == "UNTESTED":
        return ("optimize the heaviest measured workload first (named in the first option); if still constrained, "
                "compare cloud burst with an additional enrolled node at measured use and price")
    lead = (f"{tested['workload']} was measured since the last answer: median {tested['median_before']} s to "
            f"{tested['median_after']} s ({tested['reason']}), and the constraint remains. ")
    if comparison["cheaper"] is None:
        where = f". Prices belong in {PRICES_FILE} in this body's home" if "price" in comparison["reason"] else ""
        return lead + f"No option is recommended on cost: {comparison['reason']}{where}"
    name = {"cloud": "temporary cloud compute", "node": "an additional local node"}[comparison["cheaper"]]
    return lead + f"On cost, {name} is the cheaper option: {comparison['reason']}; {NOT_COUNTED}"


def cost_of(option: str, found: dict) -> str:
    """The cost line of one capacity option."""
    price, comparison = found["prices"][option], found["comparison"]
    if price is None:
        return {"cloud": "metered provider price, unpriced; data leaves this body",
                "node": "hardware price, unpriced, and your installation time"}[option]
    dated = f"{price['source']}, {price['as_of']}" + (", stale" if price["stale"] else "")
    if option == "node":
        monthly = price["usd"] / price["life_months"]
        return (f"${price['usd']:,.2f} once, ${monthly:,.2f} per 30 days over {price['life_months']} "
                f"months ({dated}), and your installation time")
    monthly = comparison["cloud_usd_per_30_days"]
    return (f"${price['usd_per_hour']:,.4f} an hour ({dated})"
            + (f", about ${monthly:,.2f} per 30 days at measured use" if monthly is not None else "")
            + "; data leaves this body")
