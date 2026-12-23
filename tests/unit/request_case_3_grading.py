"""Case 3 of the operational slice (a monthly invoice of medical trips; SYNTHETIC: no real party, payer or payment):
one fixed translation from a ``case.assess`` reading to SPEC.md's vocabulary, used the same way on every case. Written
from SPEC.md and one clean example, and committed before any other folder or any label was opened."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

from greg.capabilities import BUILTINS, InvocationContext
from greg.cases import assess
from tests.unit.request_case_2_grading import NoHistory

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "request_case" / "trip_invoice"
RULEBOOK = FIXTURE / "rulebook.json"
COLUMNS = {"reference": "reference", "date": "booking date"}
RULES = [f"R{i}" for i in range(1, 11)]
WORDS = {"met": "pass", "not_met": "fail"}


def spec_name(fact: str, book: dict) -> str:
    """The SPEC names a fact by its key, with the item id filled in."""
    row = re.fullmatch(r"(\w+)\[(.+)\]\.(\w+)", fact)
    if row:
        return f"{row[2]} {book['tables'][row[1]]['columns'][row[3]]['key']}"
    return next(iter(book["facts"][fact]["from"].values())) if fact in book["facts"] else fact


def payment_status(a: dict) -> str:
    payment = a["payment"]
    if payment["state"] in ("observed", "not_applicable"):
        return "paid" if payment["state"] == "observed" else "not-applicable"
    seen = payment.get("reconcile") or {}
    if seen.get("exists") is False:
        return "unknown-no-statement"
    return "unknown-unreadable" if seen.get("text_unreadable") or seen.get("missing_columns") else "unknown-ambiguous"


def read(folder: Path, root: Path) -> dict:
    invoice = (folder / "invoice.txt").read_bytes().decode("utf-8", "replace") if (folder / "invoice.txt").is_file() else ""
    number = re.search(r"^invoice number:\s*(\S.*?)\s*$", invoice, re.MULTILINE)     # signed by the founder in a mission
    context = InvocationContext(workspace=root / "ws", read_roots=(folder,), secrets=None,
                                manifest=BUILTINS["case.assess"][0], deliver_root=root, journal=NoHistory(), mission_id="")
    context = InvocationContext(**{**context.__dict__, "read_roots": (folder, FIXTURE)})
    return assess({"rulebook": str(RULEBOOK), "rulebook_sha256": hashlib.sha256(RULEBOOK.read_bytes()).hexdigest(),
                   "folder": str(folder), "reference": number[1] if number and len(number[1]) >= 6 else "not stated",
                   "statement": str(folder / "statement.csv"), "columns": COLUMNS}, context)


def answer(a: dict) -> dict:
    book = json.loads(RULEBOOK.read_text(encoding="utf-8"))
    outcomes = {r["id"]: WORDS.get(r["state"], r["state"]) for r in a["rules"]}
    first = a["duplicate_check"]
    outcomes["R10"] = {"met": "fail", "not_met": "pass"}.get(first["state"], first["state"])
    state = a["route"]["state"]
    wanted = {"duplicate": "fail", "ineligible": "fail", "disputed": "disputed", "undetermined": "unknown",
              "eligible": "pass"}[state]
    missing = {spec_name(m["fact"], book) for r in [*a["rules"], first] if r["state"] == "unknown" for m in r["missing"]}
    return {"eligibility": state, "route": a["route"]["route"], "rule_outcomes": outcomes,
            "deciding_rules": [r for r in RULES if outcomes[r] == wanted],
            "missing_facts": sorted(missing) if state == "undetermined" else [], "payment_status": payment_status(a)}


def grade(got: dict, label: dict) -> dict:
    """The same comparison for GREG and for the baseline."""
    settled = [r for r in RULES if label["rule_outcomes"][r] == "unknown" and got["rule_outcomes"].get(r) in ("pass", "fail")]
    return {"eligibility": got["eligibility"] == label["expected_eligibility"], "route": got["route"] == label["expected_route"],
            "deciding_rules": sorted(got["deciding_rules"]) == sorted(label["deciding_rules"]),
            "rule_outcomes": got["rule_outcomes"] == label["rule_outcomes"],
            "missing_facts": sorted(got["missing_facts"]) == sorted(label["missing_facts"]),
            "payment_status": got["payment_status"] == label["expected_payment_status"], "unknown_reported_decided": settled}
