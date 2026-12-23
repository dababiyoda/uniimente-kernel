"""Does the pilot decision learned on freight exceptions decide other kinds of business record?

Four domains the rule was not written for (greg/pilot_domains.py): invoice discrepancies, supplier credits, duplicate
payments (procurement reconciliation) and maintenance documents, where most exports state no value and the right
answer is to abstain. Each synthetic buyer is generated with its truth planted first and its export derived from it,
with errors a real export has: an amendment nobody recorded, an invoice number typed differently, a credit already
taken but not marked. The rule sees only the export, the buyer's own list of what it already resolved, and the
buyer's answers about the cases the decision asks it to confirm (3% of a clerk's answers are wrong).

Declared before the held-out run (seeds 9000-9039 per domain; development used 1-20):
  correct decision   the verdict equals the one the planted truth gives, by an oracle that shares no code with the rule
  false propose      PROPOSE where a party would lose: the costly error; at most 5% of decisions in every domain
  transfer           correct on at least 85% of buyers in every domain, and more than the baseline
  baseline           the same rule without transfer: every row flagged as an exception is worth the domain's average
                     stated value, and the buyer's list is ignored (what a flag count alone supports)
  ablation           the same rule believing the export: no case is ever confirmed
"""
from __future__ import annotations

import argparse
import inspect
import json
from pathlib import Path
import random
import statistics
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from greg import pilot_domains  # noqa: E402
from greg.pilot_underwriting import UnderwritingError, underwrite  # noqa: E402

HELD_OUT = range(9000, 9040)
AS_OF = "2026-06-30"


def _invoice(rng, i, wrong):
    price, quantity = rng.randrange(200, 9000), rng.randrange(1, 60)
    row = {"invoice_line": f"I{i:03d}", "ordered_price_cents": price, "billed_price_cents": price,
           "received": quantity, "billed_quantity": quantity}
    truth = 0
    if wrong:
        if rng.random() < .5:
            row["billed_price_cents"] = price + rng.randrange(10, 900)
        else:
            row["billed_quantity"] = quantity + rng.randrange(1, 9)
        truth = row["billed_price_cents"] * row["billed_quantity"] - price * quantity
    elif rng.random() < .10:                      # a legitimate price amendment; one in four is not on the export
        row["billed_price_cents"] = price + rng.randrange(10, 900)
        if rng.random() < .75:
            row["amended_price_cents"] = row["billed_price_cents"]
    return [row], row["invoice_line"], truth


def _credit(rng, i, wrong):
    amount = rng.randrange(2000, 90000)
    late = rng.random() < .25
    row = {"credit_id": f"C{i:03d}", "amount_cents": amount, "taken": not wrong,
           "claim_by": f"2026-0{rng.randrange(1, 6)}-15" if late else f"2026-{rng.randrange(7, 13):02d}-15"}
    if not wrong and rng.random() < .05:          # taken by phone and never marked
        row["taken"] = False
    return [row], row["credit_id"], amount if wrong and not late else 0


def _payment(rng, i, wrong):
    first = {"payment_id": f"P{i:03d}a", "supplier": f"S{rng.randrange(9)}", "invoice": f"INV-{i:04d}",
             "amount_cents": rng.randrange(4000, 120000)}
    if not wrong:
        return [first], first["payment_id"], 0
    again = {**first, "payment_id": f"P{i:03d}b"}
    if rng.random() < .12:                        # typed differently: the export does not show it is the same
        again["invoice"] = f"INV{i:04d}"
    return [first, again], again["payment_id"], first["amount_cents"]


def _document(rng, i, wrong, stated):
    penalty = rng.randrange(3000, 40000)
    row = {"work_order": f"M{i:03d}", "signed_off": not wrong}
    if stated:
        row["contract_penalty_cents"] = penalty
    return [row], row["work_order"], penalty if wrong else 0


MAKERS = {"invoice_discrepancies": _invoice, "supplier_credits": _credit, "duplicate_payments": _payment,
          "maintenance_documents": _document}


def buyer(domain: str, seed: int) -> dict:
    rng = random.Random(f"{domain}:{seed}")
    stated = domain != "maintenance_documents" or rng.random() < .3
    rows, truth = [], {}
    for i in range(rng.randrange(40, 160)):
        extra = (stated,) if domain == "maintenance_documents" else ()
        made, case, cents = MAKERS[domain](rng, i, rng.random() < rng.choice((.05, .15)), *extra)
        rows += made
        truth[case] = cents
    real = [c for c, v in truth.items() if v]
    solved = sorted(c for c in real if rng.random() < rng.choice((.2, .8)))
    left = sum(v for c, v in truth.items() if c not in solved)
    fee = max(1, int(left * rng.choice((.4, .7, 1.3, 2.0))) if left else rng.randrange(20000, 90000))
    cost = int(fee * rng.choice((.4, .7, 1.2)))
    packets = [{"kind": "domain.records", "event_id": "export", "domain": domain, "as_of": AS_OF, "rows": rows,
                "fee_cents": fee, "delivery_cost_cents": cost},
               {"kind": "incumbent.reconciliation", "event_id": "buyer", "resolved_case_ids": solved}]
    if cost >= fee or (stated and left <= fee):
        want = "WALK_AWAY"
    else:
        want = "PROPOSE" if stated else "ABSTAIN"
    if not stated and cost < fee and not set(real) - set(solved):
        want = "WALK_AWAY"                        # nothing is left to resolve, whatever it is worth
    return {"packets": packets, "want": want, "truth": truth, "solved": solved, "left": left, "fee": fee, "cost": cost}


def baseline(packets: list[dict]) -> str:
    export = packets[0]
    cases = pilot_domains.as_record(export)["cases"]
    flagged = [c for c in cases if c["exception"]]
    values = [c["value_cents"] for c in flagged if c["value_cents"]]
    benefit = len(flagged) * (statistics.mean(values) if values else 10000)
    return "PROPOSE" if benefit > export["fee_cents"] > export["delivery_cost_cents"] else "WALK_AWAY"


def decide(b: dict, seed: int) -> tuple[dict, int]:
    """Ask, hear the clerk, decide again, until the decision asks nothing. Returns it with the cases confirmed."""
    packets, asked, rng = list(b["packets"]), 0, random.Random(f"clerk:{seed}")
    while True:
        decision = underwrite(packets)
        ask = decision["economics"].get("confirm_next")
        if not ask:
            return decision, asked
        asked += len(ask)
        yes = [c for c in ask if bool(b["truth"].get(c)) != (rng.random() < .03)]
        packets.append({"kind": "case.confirmation", "event_id": f"clerk-{len(packets)}", "confirmed_case_ids": yes,
                        "refuted_case_ids": [c for c in ask if c not in yes]})


def evaluate(domain: str, seeds) -> dict:
    rows = []
    for seed in seeds:
        b = buyer(domain, seed)
        began = time.perf_counter()
        try:
            decision, asked = decide(b, seed)
            first = underwrite(b["packets"])
            believed = "PROPOSE" if first["economics"].get("confirm_next") else first["verdict"]
        except UnderwritingError as exc:
            asked, believed = 0, "REFUSED"
            decision = {"verdict": f"REFUSED: {exc}", "economics": {"eligible_case_ids": []}}
        took = time.perf_counter() - began
        found = set(decision["economics"]["eligible_case_ids"])
        real = {c for c, v in b["truth"].items() if v} - set(b["solved"])
        rows.append({"seed": seed, "want": b["want"], "got": decision["verdict"], "baseline": baseline(b["packets"]),
                     "ablation": believed, "confirmations": asked,
                     "false_cases": len(found - real), "missed_cases": len(real - found), "real_cases": len(real),
                     "buyer_net_cents": b["left"] - b["fee"], "ours_cents": b["fee"] - b["cost"], "seconds": took,
                     "evidence_rows": len(b["packets"][0]["rows"])})
    n = len(rows)

    def score(field):
        proposed = [r for r in rows if r[field] == "PROPOSE"]
        return {"correct": sum(r[field] == r["want"] for r in rows), "proposed": len(proposed),
                "false_propose": sum(r["want"] != "PROPOSE" for r in proposed),
                "missed_propose": sum(r["want"] == "PROPOSE" != r[field] for r in rows),
                "buyer_net_cents_if_accepted": sum(r["buyer_net_cents"] for r in proposed),
                "our_contribution_cents_if_accepted": sum(r["ours_cents"] for r in proposed)}

    rule, base = score("got"), score("baseline")
    asked = [r["confirmations"] for r in rows if r["confirmations"]]
    return {"domain": domain, "buyers": n, "wanted": {v: sum(r["want"] == v for r in rows)
                                                      for v in ("PROPOSE", "WALK_AWAY", "ABSTAIN")},
            "rule": rule, "baseline": base, "ablation": score("ablation"),
            "buyers_asked": len(asked), "median_cases_confirmed": statistics.median(asked) if asked else 0, "abstained": sum(r["got"] == "ABSTAIN" for r in rows),
            "case_false_positives": sum(r["false_cases"] for r in rows),
            "case_misses": sum(r["missed_cases"] for r in rows), "real_cases": sum(r["real_cases"] for r in rows),
            "median_decision_ms": round(statistics.median(r["seconds"] for r in rows) * 1000, 2),
            "median_evidence_rows": statistics.median(r["evidence_rows"] for r in rows),
            "domain_specific_lines": len(inspect.getsource(pilot_domains.DOMAINS[domain]).splitlines()),
            "transfer": rule["correct"] >= .85 * n and rule["false_propose"] <= .05 * n
            and rule["correct"] > base["correct"], "rows": rows}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dev", action="store_true", help="development seeds 1-20 instead of the held-out ones")
    parser.add_argument("--out")
    args = parser.parse_args()
    results = [evaluate(domain, range(1, 21) if args.dev else HELD_OUT) for domain in MAKERS]
    shared = len((Path(__file__).resolve().parents[1] / "greg/pilot_underwriting.py").read_text().splitlines())
    report = {"schema": "greg-pilot-transfer/1", "seeds": "development" if args.dev else "held out",
              "shared_rule_lines": shared, "domains": results, "vepmc": 0, "real_buyers": 0}
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    for r in results:
        print(json.dumps({k: v for k, v in r.items() if k != "rows"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
