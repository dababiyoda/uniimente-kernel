"""Single-purpose checker for the trip-invoice SPEC. Usage: python baseline.py CASE_FOLDER"""
import csv
import datetime
import itertools
import json
import os
import re
import sys
from fractions import Fraction
from math import floor

RULES = ["R%d" % i for i in range(1, 11)]
MISSING = {"", "illegible", "unknown", "n/a", "tbd", "?"}
# document -> (facts of the document, facts of one item); each maps a field to its kind
DOCS = {
    "invoice.txt": (
        {"invoice number": "text", "provider id": "text", "invoice date": "date",
         "billing period start": "date", "billing period end": "date", "currency": "text",
         "trips": "list", "subtotal": "num", "discount amount": "num", "total due": "num"},
        {"member": "text", "authorization": "text", "trip date": "date", "pickup time": "time",
         "billed miles": "num", "wait minutes": "num", "charge": "num"}),
    "authorizations.txt": (
        {"contract currency": "text", "contract discount percent": "num", "authorizations": "list"},
        {"authorized provider": "text", "authorized member": "text", "valid from": "date",
         "valid to": "date", "authorized base fare": "num", "authorized mile rate": "num",
         "authorized wait rate": "num", "trip limit": "num", "mile limit": "num",
         "trips used before": "num", "miles used before": "num"}),
    "driver-log.txt": (
        {"logged trips": "list"},
        {"logged member": "text", "logged date": "date",
         "trip status": ("completed", "no-show", "cancelled"),
         "odometer start": "num", "odometer end": "num", "logged wait minutes": "num"}),
    "register.txt": (
        {"received date": "date", "earlier invoices": "list"},
        {"earlier provider id": "text", "earlier invoice number": "text",
         "earlier period start": "date", "earlier period end": "date", "earlier total due": "num",
         "disposition": ("paid", "accepted", "open", "rejected")}),
}


def read(folder, name):
    """Text of a document, or None. Bad bytes become U+FFFD, which no value may contain."""
    try:
        with open(os.path.join(folder, name), "rb") as f:
            return f.read().decode("utf-8-sig", "replace").replace("\0", "\ufffd")
    except OSError:
        return None


def clean(s):
    return "\ufffd" not in s and s.replace("\t", " ").isprintable()


def parse(raw, kind):
    """The value of the required kind, or None when it is missing."""
    raw = raw.strip()
    if raw in MISSING or not clean(raw):
        return None
    if kind == "text":
        return raw
    if kind == "list":
        if raw == "none":
            return []
        ids = sorted(p.strip() for p in raw.split(","))
        bad = any(p in MISSING or p == "none" or re.search(r"\s", p) for p in ids)
        return None if bad else ids
    try:
        if kind == "date" and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
            return datetime.date.fromisoformat(raw).toordinal()
        if kind == "time" and re.fullmatch(r"[0-9]{1,2}:[0-9]{2}", raw):
            h, m = map(int, raw.split(":"))
            return h * 60 + m if h < 24 and m < 60 else None
        if kind == "num" and re.fullmatch(r"[0-9]+(\.[0-9]+)?", raw):
            return Fraction(raw)
    except ValueError:
        return None
    return raw if isinstance(kind, tuple) and raw in kind else None


def lines(text):
    """key -> list of raw values"""
    out = {}
    for line in re.split(r"\r\n|\r|\n", text or ""):
        key, colon, value = line.partition(":")
        if colon:
            out.setdefault(key, []).append(value)
    return out


def single(raws, kind):
    """One value, or None when absent, unreadable or in conflict."""
    values = [parse(r, kind) for r in raws]
    return values[0] if values and all(v == values[0] for v in values) else None


def locate(key):
    """(document, kind) of a fact name, or None when it names no fact."""
    item, _, field = key.partition(" ")
    for doc, (top, per_item) in DOCS.items():
        if key in top:
            return doc, top[key]
        if item and field in per_item:
            return doc, per_item[field]
    return None


def cents(x):
    return Fraction(floor(x * 100 + Fraction(1, 2)), 100)


def eq(a, b):
    return a == b


def le(a, b):
    return a <= b


def evaluate(get, label):
    """Checks per rule. A check is True, False, or the set of missing facts that leave it open."""
    def need(*keys):
        return {label(k) for k in keys if get(k) is None}

    def check(test, *keys):
        return need(*keys) or test(*map(get, keys))

    r = {k: [] for k in RULES}
    named = get("trips")
    trips = sorted(set(named or []))
    auths, logged, entries = get("authorizations"), get("logged trips"), get("earlier invoices")
    if named is None:
        r["R1"].append(need("trips", "authorizations", "provider id"))
        r["R2"].append(need("trips", "authorizations", "billing period start", "billing period end"))
        r["R3"].append(need("trips", "logged trips"))
        r["R4"].append(need("trips", "logged trips"))
        r["R5"].append(need("trips", "authorizations"))
        r["R7"].append(need("trips", "authorizations"))
        r["R8"].append(need("trips"))

    billed_under = {}
    for t in trips:
        t += " "
        r["R2"] += [check(le, "billing period start", t + "trip date"),
                    check(le, t + "trip date", "billing period end")]
        # against the authorization
        a = get(t + "authorization")
        trip_part = [t + "billed miles", t + "wait minutes", t + "charge"]
        if auths is None or a is None:
            link = ["authorizations", t + "authorization"]
            r["R1"].append(need(*link, "provider id", t + "member"))
            r["R2"].append(need(*link, t + "trip date"))
            r["R5"].append(need(*link, *trip_part))
            r["R7"].append(need(*link, t + "billed miles"))
        elif a not in auths:
            r["R1"].append(False)
        else:
            billed_under.setdefault(a, []).append(t)
            a += " "
            r["R1"] += [check(eq, a + "authorized provider", "provider id"),
                        check(eq, a + "authorized member", t + "member")]
            r["R2"] += [check(le, a + "valid from", t + "trip date"),
                        check(le, t + "trip date", a + "valid to")]
            keys = trip_part + [a + "authorized base fare", a + "authorized mile rate"]
            if get(t + "wait minutes") != 0:
                keys.append(a + "authorized wait rate")
            r["R5"].append(check(
                lambda miles, wait, charge, base, mile_rate, wait_rate=0:
                abs(charge - cents(base + miles * mile_rate + wait * wait_rate)) <= Fraction(1, 100),
                *keys))
        # against the log
        if logged is None:
            r["R3"].append(need("logged trips", t + "member", t + "trip date"))
            r["R4"].append(need("logged trips", t + "billed miles", t + "wait minutes"))
        elif t[:-1] not in logged:
            r["R3"].append(False)
        else:
            r["R3"] += [check(eq, t + "logged member", t + "member"),
                        check(eq, t + "logged date", t + "trip date"),
                        check(lambda s: s == "completed", t + "trip status")]
            start, end, miles = t + "odometer start", t + "odometer end", t + "billed miles"
            s, e, m = get(start), get(end), get(miles)
            # no reading is negative, so with the start missing the distance is at most the end
            most = None if e is None else e - (s or 0)
            if most is not None and (most < 0 or m is not None and m > most + max(1, most / 20)):
                r["R4"].append(False)
            else:
                r["R4"].append(need(start, end, miles) or True)
            if get(t + "wait minutes") != 0:
                r["R4"].append(check(le, t + "wait minutes", t + "logged wait minutes"))

    charges = [t + " charge" for t in trips]
    r["R6"] = [check(lambda _, sub, *c: sub == sum(c), "trips", "subtotal", *charges),
               check(lambda d, sub, p: abs(d - cents(sub * p / 100)) <= Fraction(1, 100),
                     "discount amount", "subtotal", "contract discount percent"),
               check(lambda tot, sub, d: tot == sub - d, "total due", "subtotal", "discount amount")]

    for a, ts in billed_under.items():
        for limit, used, count, keys in (
                (" trip limit", " trips used before", len(ts), []),
                (" mile limit", " miles used before", 0, [t + "billed miles" for t in ts])):
            parts = [a + used] + keys
            known = count + sum(get(k) or 0 for k in parts)
            top = get(a + limit)
            r["R7"].append(False if top is not None and known > top
                           else need(a + limit, *parts) or True)

    if len(trips) < len(named or []):
        r["R8"].append(False)
    for t, u in itertools.combinations(trips, 2):
        same = [check(eq, t + f, u + f) for f in (" member", " trip date", " pickup time")]
        r["R8"].append(True if False in same else set().union(*(c for c in same if c is not True)) or False)

    r["R9"] = [check(eq, "currency", "contract currency"),
               check(le, "billing period end", "invoice date"),
               check(le, "invoice date", "received date"),
               check(lambda end, rec: rec <= end + 45, "billing period end", "received date")]

    if entries is None:
        r["R10"].append(need("earlier invoices", "provider id", "invoice number", "billing period start",
                             "billing period end", "total due"))
    for e in sorted(set(entries or [])):
        by_number = check(eq, e + " earlier invoice number", "invoice number")
        period = [check(eq, e + " earlier period start", "billing period start"),
                  check(eq, e + " earlier period end", "billing period end"),
                  check(eq, e + " earlier total due", "total due")]
        by_period = False if False in period else set().union(*(c for c in period if c is not True)) or True
        gate = [check(lambda d: d != "rejected", e + " disposition"),
                check(eq, e + " earlier provider id", "provider id")]
        if False in gate or (by_number is False and by_period is False):
            r["R10"].append(True)
        else:
            if True not in (by_number, by_period):
                gate += [c for c in (by_number, by_period) if c is not False]
            r["R10"].append(set().union(*(c for c in gate if c is not True)) or False)

    out = {}
    for rule, checks in r.items():
        open_facts = set().union(*(c for c in checks if not isinstance(c, bool)))
        state = "fail" if False in checks else "unknown" if open_facts else "pass"
        out[rule] = (state, open_facts if state == "unknown" else set())
    return out


def read_contests(folder):
    """(fact -> [(position key, value, is payer)], unreadable keys)"""
    if not os.path.lexists(os.path.join(folder, "contests.txt")):
        return {}, set()
    doc = lines(read(folder, "contests.txt"))
    ids = single(doc.get("contests", []), "list")
    if ids is None:
        return {}, {"contests"}
    contested, broken = {}, set()
    for c in sorted(set(ids)):
        fact = single(doc.get(c + " contested fact", []), "text")
        if fact is None:
            broken.add(c + " contested fact")
            continue
        found = locate(fact)
        if found and found[1] != "list":
            for side in (" provider position", " payer position"):
                contested.setdefault(fact, []).append(
                    (c + side, single(doc.get(c + side, []), found[1]), side == " payer position"))
    return contested, broken


def payment(folder, get):
    if not os.path.lexists(os.path.join(folder, "statement.csv")):
        return "unknown-no-statement"
    text = read(folder, "statement.csv") or ""
    body = [x for x in re.split(r"\r\n|\r|\n", text)[1:] if x.strip()]
    try:
        rows = list(csv.reader(re.split(r"(?<=\n)|(?<=\r)(?!\n)", text)))
    except csv.Error:
        return "unknown-unreadable"
    header = [h.strip() for h in rows[0]] if rows else []
    columns = (("reference", "text"), ("amount", "num"), ("currency", "text"), ("booking date", "date"))
    if any(c not in header for c, _ in columns) or (body and not any(map(clean, body))):
        return "unknown-unreadable"
    wanted = [get(k) for k in ("invoice number", "total due", "currency", "received date")]
    sure = possible = 0
    for row in rows[1:]:
        if len(row) < 2 and not "".join(row).strip():
            continue
        results = []
        for (column, kind), want in zip(columns, wanted):
            i = header.index(column)
            raw = row[i].strip() if i < len(row) else ""
            if kind == "num" and re.match(r"-[0-9]", raw):
                have = parse(raw[1:], kind)
                have = None if have is None else -have
            else:
                have = parse(raw, kind)
            if have is None or want is None:
                results.append(None)
            else:
                results.append(want <= have if kind == "date" else want == have)
        if False not in results:
            possible += 1
            sure += None not in results
    return "paid" if sure == possible == 1 else "unknown-ambiguous"


def decide(folder):
    docs = {d: lines(read(folder, d)) for d in DOCS}
    contested, broken = read_contests(folder)
    cache = {}

    def printed(key):
        if key not in cache:
            doc, kind = locate(key)
            cache[key] = single(docs[doc].get(key, []), kind)
        return cache[key]

    outcomes, missing = {}, set()
    if broken:
        outcomes, missing = {k: "unknown" for k in RULES}, broken
    else:
        runs = []
        for combo in itertools.product(*contested.values()):
            chosen = dict(zip(contested, combo))
            runs.append(evaluate(lambda k: chosen[k][1] if k in chosen else printed(k),
                                 lambda k: chosen[k][0] if k in chosen else k))
        for rule in RULES:
            states = {run[rule][0] for run in runs}
            outcomes[rule] = (states.pop() if len(states) == 1
                              else "disputed" if {"pass", "fail"} <= states else "unknown")
            if outcomes[rule] == "unknown":
                missing = missing.union(*(run[rule][1] for run in runs))

    states = outcomes.values()
    if outcomes["R10"] == "fail":
        verdict, route, deciding = "duplicate", "return-as-duplicate", "fail"
        outcomes = {k: "not_evaluated" for k in RULES[:9]}
        outcomes["R10"] = "fail"
    elif "fail" in states:
        verdict, route, deciding = "ineligible", "reject-to-provider", "fail"
    elif "disputed" in states:
        verdict, route, deciding = "disputed", "disputes-desk", "disputed"
    elif "unknown" in states:
        verdict, route, deciding = "undetermined", "request-information", "unknown"
    else:
        verdict, route, deciding = "eligible", "release-for-payment", "pass"

    def payer_value(key):
        if key not in contested:
            return printed(key)
        values = {v for _, v, payer in contested[key] if payer}
        return values.pop() if len(values) == 1 else None

    return {"eligibility": verdict, "route": route, "rule_outcomes": outcomes,
            "deciding_rules": [k for k in RULES if outcomes[k] == deciding],
            "missing_facts": sorted(missing) if verdict == "undetermined" else [],
            "payment_status": payment(folder, payer_value) if verdict == "eligible" else "not-applicable"}


if __name__ == "__main__":
    print(json.dumps(decide(sys.argv[1]), indent=2))
