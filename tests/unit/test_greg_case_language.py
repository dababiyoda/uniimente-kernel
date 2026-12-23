"""Rulebook language 2 (greg/case_language.py): rules over many items, each waiting only on what decides it.

SYNTHETIC — not a real party. The case-2 folders are development material for this language, not held-out evidence: it
was built against the gaps RESULT-case-2.md records. The body tests sign with a test key, not the founder's.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil

import pytest

from greg.body import drop_intake
from greg.business_loop import reconcile
from greg.capabilities import BUILTINS, CapabilityError, InvocationContext
from greg.cases import assess, load_rulebook, packet, verify_delivery
from greg.missions import validate_mission
from greg.templates import request_case
from tests.unit.request_case_2_grading import CASES, CHANNEL, COLUMNS, FIXTURE, LABELS, REF, NoHistory, params
from tests.unit.test_greg_request_case_2 import Draw

RULEBOOK_2 = FIXTURE / "rulebook-2.json"
ROUTING = [{"state": s, "route": f"to-{s}", "action": s} for s in ("ineligible", "disputed", "undetermined", "eligible")]


def context(tmp_path, capability="case.assess", mission_id="m:language"):
    return InvocationContext(workspace=tmp_path / "ws", read_roots=(FIXTURE, tmp_path), secrets=None,
                             manifest=BUILTINS[capability][0], deliver_root=tmp_path / "out", journal=NoHistory(),
                             mission_id=mission_id)


def book(condition="total == 3", **changes):
    """A small rulebook: an order of items, a price list, an optional note."""
    return {"rulebook": "order", "version": "1", "language": 2, "label": "SYNTHETIC", "case_reference": "ref",
            "request": {"channel": "orders"},
            "documents": {"order": {"file": "order.txt", "required": True}, "prices": {"file": "prices.txt", "required": True},
                          "note": {"file": "note.txt", "required": False}},
            "facts": {"ref": {"type": "text", "from": {"order": "reference"}},
                      "total": {"type": "amount", "from": {"order": "total"}},
                      "currency": {"type": "text", "from": {"order": "currency"}},
                      "day": {"type": "date", "from": {"order": "day"}},
                      "status": {"type": "text", "from": {"order": "status"}, "values": ["open", "closed"]},
                      "word": {"type": "text", "from": {"note": "word"}}},
            "tables": {"item": {"document": "order", "id": "I-\\d+", "columns": {
                           "n": {"key": "quantity", "type": "number"}, "code": {"key": "code", "type": "text"}}},
                       "price": {"document": "prices", "id": "[A-Z]", "columns": {"each": {"key": "each", "type": "amount"}}},
                       "extra": {"document": "note", "id": "E-\\d+", "columns": {"cost": {"key": "cost", "type": "amount"}}}},
            "rules": [{"id": "R", "description": "the rule", "condition": condition}],
            "acceptance": {"condition": "word == 'yes'"},
            "settlement": {"amount": "total", "currency": "currency"}, "routing": ROUTING, **changes}


ORDER = """reference: ORDER-0001
total: 11.00
currency: USD
day: 2026-11-02
status: open
I-1 quantity: 2
I-1 code: A
I-2 quantity: 0
I-2 code: Z
I-3 quantity: 1
I-3 code: B
"""
PRICES = "A each: 4.00\nB each: 3.00\n"


def judged(tmp_path, condition, *, order=ORDER, prices=PRICES, note=None, **changes):
    """The one rule of ``book(condition)`` read on these documents."""
    folder = tmp_path / "case"
    folder.mkdir(exist_ok=True)
    for name, text in (("order.txt", order), ("prices.txt", prices), ("note.txt", note)):
        (folder / name).unlink(missing_ok=True)
        if text is not None:
            (folder / name).write_text(text)
    rulebook = tmp_path / "book.json"
    rulebook.write_text(json.dumps(book(condition, **changes)))
    return assess({"rulebook": str(rulebook), "rulebook_sha256": hashlib.sha256(rulebook.read_bytes()).hexdigest(),
                   "folder": str(folder), "reference": "ORDER-0001", "statement": str(folder / "statement.csv")},
                  context(tmp_path))


def rule(tmp_path, condition, **kw):
    return judged(tmp_path, condition, **kw)["rules"][0]


# -- the withheld case-2 folders, as development material ----------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(LABELS["cases"]))
def test_the_second_case_needs_one_rulebook_for_any_schedule_and_every_label_is_met(tmp_path, name):
    label = LABELS["cases"][name]
    a = assess(params(CASES / name, RULEBOOK_2), context(tmp_path, mission_id=""))
    words = {"met": "pass", "not_met": "fail"}
    outcomes = {r["id"]: words.get(r["state"], r["state"]) for r in a["rules"]}
    outcomes["R9"] = {"met": "fail", "not_met": "pass"}.get(a["duplicate_check"]["state"], "unknown")
    assert (a["route"]["state"], a["route"]["route"]) == (label["expected_eligibility"], label["expected_route"])
    assert outcomes == label["rule_outcomes"]
    assert (a["payment"]["state"] == "not_applicable") == (label["expected_payment_status"] == "not-applicable")


def test_the_second_cases_rulebook_names_no_line_and_no_draw_of_the_contract():
    text = RULEBOOK_2.read_text()
    assert len(text.splitlines()) < 100
    assert not any(name in text for name in ("L1", "L5", "CO-01", "CO-02", "draw 4", "SYN-SC"))


def test_a_ninth_line_and_an_eighth_draw_need_no_other_rulebook(tmp_path):
    """The generated language-1 rulebook read lines L1 to L5 and draws 1 to 6 only."""
    folder = tmp_path / "draw"
    shutil.copytree(CASES / "01-alder", folder)

    def swap(file, *pairs, add=""):
        path = folder / file
        text = path.read_text()
        for old, new in pairs:
            assert old in text
            text = text.replace(old, new)
        path.write_text(text + add)
    swap("pay_application.txt", ("draw_number: 4", "draw_number: 8"), add="L9 percent_complete_to_date: 0\nL9 previously_billed: 0.00\n")
    swap("schedule_of_values.txt", add="L9 scheduled_value: 5000.00\n")
    swap("inspection_signoff.txt", ("draw_number: 4", "draw_number: 8"))
    swap("lien_waiver_prior_draw.txt", ("draw_number: 3", "draw_number: 7"))
    swap("draw_register.txt", ("draw 3 ", "draw 7 "))
    assert assess(params(folder, RULEBOOK_2), context(tmp_path))["route"]["state"] == "eligible"
    swap("pay_application.txt", ("L9 percent_complete_to_date: 0", "L9 percent_complete_to_date: 40"))
    a = assess(params(folder, RULEBOOK_2), context(tmp_path))
    states = {r["id"]: r["state"] for r in a["rules"]}
    assert states["R4"] == "unknown" and states["R5"] == "not_met"      # L9 was never inspected; its amount is not asked
    assert [m["fact"] for r in a["rules"] if r["id"] == "R4" for m in r["missing"]] == ["seen[L9].pct"]


def test_a_payment_is_never_read_for_a_case_that_is_not_eligible(tmp_path):
    """Probe P1 of case 2: a statement row of the right amount on a declined draw read as paid."""
    folder = tmp_path / "draw"
    shutil.copytree(CASES / "06-fir", folder)
    (folder / "statement.csv").write_text(f"date,reference,amount,currency,memo\n2026-11-20,X,36720.00,USD,{REF}\n")
    a = assess(params(folder, RULEBOOK_2), context(tmp_path))
    assert a["route"]["state"] == "ineligible" and a["payment"]["state"] == "not_applicable"
    assert a["payment_observed"] is False and a["projection"]["actual"] == []


def test_a_decline_carries_the_computed_amounts_and_the_line_that_failed(tmp_path):
    fir = assess(params(CASES / "06-fir", RULEBOOK_2), context(tmp_path))
    assert "R6" in fir["failed_rules"] and "CO-02" in fir["route"]["reason"] and "net: " in fir["route"]["reason"]
    assert {v["name"] for v in fir["values"] if v["state"] == "known"} >= {"gross", "retainage", "net"}
    elm = assess(params(CASES / "05-elm", RULEBOOK_2), context(tmp_path))
    [failed] = [r for r in elm["rules"] if r["state"] == "not_met"]
    assert failed["id"] == "R4" and {v["name"]: v.get("value") for v in elm["values"]}["within_observed"] is False


# -- three-valued reading ----------------------------------------------------------------------------------------------

MET, NOT, UNKNOWN = "met", "not_met", "unknown"


@pytest.mark.parametrize("condition, state", [
    ("sum(i.n * price[i.code].each for i in item if i.n > 0) == total", MET),
    ("all(i.n >= 0 for i in item)", MET),
    ("all(i.n > 0 for i in item)", NOT),
    ("any(i.n == 2 and i.code == 'a' for i in item)", MET),                # text is compared case-folded
    ("count(item) == 3 and count(i for i in item if i.n > 0) == 2", MET),
    ("max(i.n for i in item) == 2 and min(i.n for i in item) == 0", MET),
    ("price['A'].each == 4 and 'B' in price and 'Z' not in price", MET),
    ("round(0.125, 2) == 0.13 and round(-0.125, 2) == -0.13 and round(2.5, 0) == 3", MET),
    ("day - date('2026-10-30') == 3 and day + 1 == date('2026-11-03')", MET),
    ("(1 if status == 'open' else total) == 1", MET),
    ("all(count(j for j in item if j.code == i.code) == 1 for i in item)", MET),
    ("count(price) == 2 and total != None", MET),
    # an unknown never decides, and never hides what is decided without it
    ("all(price[i.code].each > 0 for i in item)", UNKNOWN),                 # I-2's code Z has no price
    ("all(price[i.code].each > 3 for i in item)", NOT),                     # B's price already fails it
    ("any(price[i.code].each > 3 for i in item)", MET),
    ("sum(price[i.code].each for i in item) == 7", UNKNOWN),
    ("price['Z'].each == 0", UNKNOWN),
    ("price['Z'].each == 0 or total == 11", MET),
    ("price['Z'].each == 0 and total == 12", NOT),
    ("not price['Z'].each == 0", UNKNOWN),
    ("price['Z'].each != price['Z'].each", UNKNOWN),
    ("given(price['Z'].each, 0) == 0", MET),
    ("unknown('a second signature')", UNKNOWN),
    ("total == 11 or unknown('a second signature')", MET),
    ("(unknown('x') if total == 11 else True)", UNKNOWN),
    ("total / 0 == 1", UNKNOWN),
    ("min(i.n for i in item if i.n > 9) == 1", UNKNOWN),                    # nothing to take the least of
])
def test_a_condition_reads_as_strong_three_valued_logic(tmp_path, condition, state):
    seen = rule(tmp_path, condition)
    assert seen["state"] == state, seen
    assert state != UNKNOWN or seen["missing"] or seen.get("reason")


def test_a_rule_waits_on_exactly_what_its_outcome_depends_on(tmp_path):
    a = judged(tmp_path, "all(price[i.code].each > 0 for i in item if i.n > 0)", prices="A each: 4.00\n")
    assert a["unresolved"] == ["price[B].each from prices: prices.txt has no 'B each' line"]      # not Z: quantity 0
    a = judged(tmp_path, "all(price[i.code].each > 0 for i in item if i.n > 0)", prices="A each: 4.00\nB each: four\n")
    assert a["unresolved"] == ["price[B].each from prices: prices.txt line 2: the value is not a number"]
    assert a["complete"] is False and "eligibility" not in a["decided"]
    seen = rule(tmp_path, "sum(price[i.code].each for i in item) == 7")
    assert [m["fact"] for m in seen["missing"]] == ["price[Z].each"] and "reason" not in seen


def test_an_item_whose_filter_is_unknown_matters_only_where_it_could(tmp_path):
    order = ORDER.replace("I-3 quantity: 1\n", "")
    kept = "for i in item if i.n > 0)"
    assert rule(tmp_path, f"all(i.code == 'A' {kept}", order=order)["state"] == UNKNOWN      # B fails if it is kept
    assert rule(tmp_path, f"all(i.code != 'Q' {kept}", order=order)["state"] == MET          # B passes either way
    assert rule(tmp_path, f"any(i.code == 'Q' {kept}", order=order)["state"] == NOT
    assert rule(tmp_path, f"any(i.code == 'B' {kept}", order=order)["state"] == UNKNOWN
    assert rule(tmp_path, f"count(i {kept} == 2", order=order)["state"] == UNKNOWN


def test_a_document_that_lists_nothing_is_not_an_empty_list(tmp_path):
    every = "all(i.n > 0 for i in item)"
    bare = "reference: ORDER-0001\ntotal: 11.00\ncurrency: USD\n"
    seen = rule(tmp_path, every, order=bare)
    assert seen["state"] == UNKNOWN and seen["missing"][0]["reason"] == "order.txt lists no item of item"
    tables = book()["tables"]
    tables["item"]["may_be_empty"] = True
    assert rule(tmp_path, every, order=bare, tables=tables)["state"] == MET
    # absent and required, or unreadable: unknown, and given() does not answer for a document nobody read
    assert rule(tmp_path, "given(price['A'].each, 0) == 0", prices=None)["state"] == UNKNOWN
    assert rule(tmp_path, "'A' in price", prices=None)["state"] == UNKNOWN
    # optional and not on file: it lists nothing, and the rulebook chose that by calling it optional
    assert rule(tmp_path, "sum(e.cost for e in extra) == 0 and word == None")["state"] == MET
    assert rule(tmp_path, "sum(e.cost for e in extra) == 2", note="E-1 cost: 2\n")["state"] == MET


def test_a_line_written_twice_two_ways_is_not_known(tmp_path):
    assert rule(tmp_path, "price['A'].each == 4", prices=PRICES + "A each: 4\n")["state"] == MET
    seen = rule(tmp_path, "price['A'].each == 4", prices=PRICES + "A each: 5.00\n")
    assert seen["state"] == UNKNOWN and "not the same way (lines 1 and 3)" in seen["missing"][0]["reason"]
    seen = rule(tmp_path, "price['A'].each == 4", prices=PRICES + "A each: 5.00\nA each: 5.00\n")
    assert seen["state"] == UNKNOWN                       # a third line does not outvote the first


def test_ids_can_follow_a_word_be_numbers_and_have_a_line_of_their_own(tmp_path):
    tables = {**book()["tables"], "draw": {"document": "order", "prefix": "draw", "id": "\\d+", "id_type": "number",
                                           "columns": {"what": {"key": "", "type": "text"}, "net": {"key": "net", "type": "amount"}}}}
    order = ORDER + "draw 9: first\ndraw 9 net: 5.00\ndraw 10: second\ndraws 11 net: 1.00\n"
    assert rule(tmp_path, "max(d.id for d in draw) == 10 and draw[10 - 1].net == 5", order=order, tables=tables)["state"] == MET
    assert rule(tmp_path, "all(d.net > 0 for d in draw)", order=order, tables=tables)["missing"][0]["fact"] == "draw[10].net"


def test_what_a_failed_rule_reports_is_the_item_that_failed_it(tmp_path):
    a = judged(tmp_path, "all(i.n > 0 for i in item)")
    assert a["rules"][0]["decided_by"] == {"item[I-2].n": "0"}
    assert a["route"]["reason"] == "rule R not met: the rule [item[I-2].n: 0]"


def test_a_document_cannot_make_a_rulebook_run_away(tmp_path, monkeypatch):
    from greg import case_language
    monkeypatch.setattr(case_language, "MAX_STEPS", 200)
    order = ORDER + "".join(f"I-{n} quantity: 1\nI-{n} code: Q{n}\n" for n in range(4, 40))
    seen = rule(tmp_path, "all(count(j for j in item if j.code == i.code) == 1 for i in item)", order=order)
    assert seen["state"] == UNKNOWN and "too large" in seen["reason"]


# -- signing -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("condition, why", [
    ("missing == 1", "does not declare"), ("item['I-1'].colour == 'x'", "does not declare"),
    ("total == 'eleven'", "compares a number"), ("status > item['I-1'].code", "orders a text"), ("status == 'opne'", "values it declares"),
    ("item[1].n == 2", "looks item up by"), ("1 in item", "looks in item for"), ("total and True", "combines with and/or"),
    ("sum(i.code for i in item) == 1", "sums"), ("sum(item) == 1", "whole table"), ("all(i for i in item)", "the item"),
    ("total", "not a truth value"), ("sum(i.n for i in item for j in item) == 1", "more than one list"),
    ("all(total > 0 for total in item)", "reuses the name"), ("(i.n for i in item)", "outside all, any"),
    ("__import__('os') == 1", "calls something other"), ("total.real == 1", "not a table's item"),
    ("[i.n for i in item] == 1", "outside the rulebook language"), ("(lambda: 1) == 1", "outside the rulebook language"),
    ("round(total, total) == 1", "literal"), ("item['I-1'] == 1", "names no column"), ("day + day == day", "moves a date by"),
    ("unknown(status) == 'x'", "literal text"), ("(1 if total == 1 else 'a') == 1", "chooses between"),
    ("total ** 2 == 1", "outside the rulebook language"), ("total ==", "does not parse"),
])
def test_a_condition_that_could_never_mean_anything_is_refused_when_signed(condition, why):
    with pytest.raises(CapabilityError, match=why):
        load_rulebook(json.dumps(book(condition)).encode())


@pytest.mark.parametrize("change, why", [
    ({"language": 3}, "language is 1"), ({"language": True}, "language is 1"),
    ({"tables": {"item": {"document": "order", "id": "(I)-\\d", "columns": {"n": {"key": "n", "type": "number"}}}}}, "no groups"),
    ({"tables": {"total": {"document": "order", "id": "I", "columns": {"n": {"key": "n", "type": "number"}}}}}, "no fact"),
    ({"tables": {"item": {"document": "nowhere", "id": "I", "columns": {"n": {"key": "n", "type": "number"}}}}}, "documents"),
    ({"values": [{"name": "a", "value": "b"}, {"name": "b", "value": "total"}]}, "does not declare"),    # no later one
    ({"duplicate": {"condition": "total == 1"}}, "routing table gives each"),
    ({"duplicate": {"condition": "total == 1"}, "routing": ROUTING + [{"state": "duplicate", "route": "x", "action": "x"}]}, "first"),
    ({"disputes": [{"id": "D", "rule": "nope", "condition": "total == 1"}]}, "does not have"),
    ({"rules": [{"id": "R", "condition": "total == 1", "needs": {"total": "order"}}]}, "lists needs"),
    ({"settlement": {"amount": "total", "currency": "currency", "not_before": "status"}}, "date fact"),
])
def test_a_rulebook_with_a_broken_part_is_refused_when_signed(change, why):
    with pytest.raises(CapabilityError, match=why):
        load_rulebook(json.dumps(book(**change)).encode())


def test_language_1_rulebooks_do_not_silently_carry_language_2():
    old = json.loads((FIXTURE / "rulebook.json").read_text())
    assert load_rulebook(json.dumps(old).encode())
    for extra in ({"tables": {}}, {"values": []}, {"duplicate": {}}):
        with pytest.raises(CapabilityError, match='needs "language": 2'):
            load_rulebook(json.dumps({**old, **extra}).encode())
    old["disputes"][0]["rule"] = "R1"
    with pytest.raises(CapabilityError, match='needs "language": 2'):
        load_rulebook(json.dumps(old).encode())


# -- the states a rulebook decides -------------------------------------------------------------------------------------

def test_a_dispute_leaves_its_rule_open_and_a_second_failure_still_declines(tmp_path):
    disputes = [{"id": "D", "rule": "R", "description": "contested", "condition": "status == 'open'"}]
    a = judged(tmp_path, "total == 3", disputes=disputes)
    assert a["rules"][0]["state"] == "disputed" and a["route"]["state"] == "disputed" and a["failed_rules"] == []
    assert a["payment"]["state"] == "not_applicable"
    two = [{"id": "R", "condition": "total == 3"}, {"id": "S", "condition": "total == 4"}]
    a = judged(tmp_path, "total == 3", disputes=disputes, rules=two)
    assert a["failed_rules"] == ["S"] and a["route"]["state"] == "ineligible"


def test_a_duplicate_is_decided_before_every_rule_and_an_undecided_one_waits(tmp_path):
    routing = [{"state": "duplicate", "route": "refer", "action": "refer"}] + ROUTING
    twice = {"duplicate": {"hold_if_unknown": True, "description": "already on file", "condition": "status == 'closed'"}, "routing": routing}
    a = judged(tmp_path, "total == 3", order=ORDER.replace("status: open", "status: closed"), **twice)
    assert (a["eligibility"], a["route"]["route"], a["duplicate"]) == ("duplicate", "refer", True)
    assert [r["state"] for r in a["rules"]] == ["not_evaluated"] and a["unresolved"] == [] and a["disputes"] == []
    assert a["route"]["reason"] == "already on file (status: closed)" and a["payment"]["state"] == "not_applicable"
    a = judged(tmp_path, "total == 3", order=ORDER.replace("status: open\n", ""), **twice)
    assert a["eligibility"] == "undetermined" and a["route"]["state"] == "undetermined"        # never declined on it
    assert a["unresolved"] == ["status from order: order.txt has no 'status' line"]
    assert not {"duplicate", "eligibility"} & set(a["decided"])


def test_the_acceptance_line_says_what_is_on_file_and_what_is_not(tmp_path):
    """The low left open by the round-2 re-check: a written refusal beside an absent countersignature was shown as 'no
    written acceptance is on file', and a condition that read nothing ended in empty brackets."""
    from greg.cases import _accepted_line
    docs = {"acc": {"file": "acceptance.txt"}, "sign": {"file": "countersign.txt"}}
    line = lambda used, absent: _accepted_line({"accepted": False, "documents": docs, "acceptance": {
        "facts_used": used, "absent": [{"fact": f, "documents": [d]} for f, d in absent]}})
    assert line({"decision": "refused", "countersigned": None}, [("countersigned", "sign")]) == \
        "no: on file, decision: refused; not on file, countersign.txt"
    assert line({"decision": None}, [("decision", "acc")]) == \
        "not yet: no written acceptance is on file (acceptance.txt not on file)"
    assert line({}, []) == "no: the rulebook's acceptance condition is not met"


def test_a_language_2_packet_shows_its_tables_and_computed_values_and_re_derives(tmp_path):
    out = packet(params(CASES / "01-alder", RULEBOOK_2), context(tmp_path, "case.packet"))
    text = Path(out["path"]).read_text()
    for part in ("## Computed", "- gross: 39000.00", "### billed (pay_application.txt: read)", "Duplicate, decided first: **not_met**"):
        assert part in text
    assert verify_delivery(out, tmp_path / "out")[0]
    changed = json.loads(json.dumps(out))
    changed["packet"]["assessment"]["values"][2]["value"] = "1.00"
    assert not verify_delivery(changed, tmp_path / "out")[0]


# -- several cases under one reference ------------------------------------------------------------------------------------

def test_a_posting_settles_one_case_and_none_dated_before_the_work(tmp_path):
    statement = tmp_path / "statement.csv"
    row = "2026-11-10,DRAW-REF-1,100.00,USD,pay\n"
    ask = {"path": str(statement), "amount": "100.00", "currency": "USD", "reference": "DRAW-REF-1",
           "columns": {"reference": "reference"}}
    ctx = context(tmp_path, "business.reconcile")

    def read(rows, **more):
        statement.write_text("date,reference,amount,currency,memo\n" + rows)
        return reconcile({**ask, **more}, ctx)
    first = read(row)
    assert first["matched"]
    claimed = {"claimed_rows": [first["row_sha256"]]}
    assert read(row, **claimed)["matches"] == 0
    assert read(row + row, **claimed)["row"] == 3           # two identical postings settle two cases
    assert read(row, not_before="2026-11-10")["matched"] and read(row, not_before="2026-11-11")["matches"] == 0
    unread = read(row.replace("2026-11-10", "Nov 10"), not_before="2026-11-01")
    assert not unread["matched"] and unread["near_misses"] and "date cannot be read" in unread["detail"]


class Contract(Draw):
    """Two draws of one contract on one body, each its own case under the contract's reference."""

    def __init__(self, tmp_path):
        super().__init__(tmp_path)
        shutil.copyfile(RULEBOOK_2, self.rulebook)
        self.open_draw(4)

    def open_draw(self, number):
        self.spec = validate_mission(request_case(reference=REF, request=f"pay application, draw {number}",
                                                  case=f"draw {number}", rulebook=self.rulebook, folder=self.folder,
                                                  columns=COLUMNS))
        self.mid = self.spec["mission_id"]

    def next_draw(self):
        """Draw 5: the same amount again, on its own folder, with the register showing draw 4 settled."""
        source, self.folder = self.folder, self.data / "draw-5"
        shutil.copytree(source, self.folder)
        (self.folder / "payer_acceptance.txt").unlink()
        for name, pairs in {
            "pay_application.txt": [("draw_number: 4", "draw_number: 5")],
            "inspection_signoff.txt": [("draw_number: 4", "draw_number: 5")],
            "lien_waiver_prior_draw.txt": [("draw_number: 3", "draw_number: 4")],
        }.items():
            path = self.folder / name
            text = path.read_text()
            for old, new in pairs:
                assert old in text
                text = text.replace(old, new)
            path.write_text(text)
        # the arithmetic of draw 5: nothing billed before counts twice, so the register's gross equals it
        register = (self.folder / "draw_register.txt")
        register.write_text(register.read_text().replace("draw 3 status", "draw 4 status").replace("draw 3 ", "draw 4 "))
        self.statement = self.folder / "statement.csv"


def test_a_later_draw_under_the_same_contract_is_its_own_case_and_settles_on_its_own_posting(tmp_path):
    """Probe P2 of case 2: once one draw of a contract had settled, no later draw could ever be paid."""
    d = Contract(tmp_path)
    try:
        d.to_first_packet()
        d.accept()
        d.tick()
        d.statement.write_bytes(d.held)
        d.tick(5)
        assert len(d.events("mission.achieved")) == 1 and d.latest()["case"] == "draw 4"
        first = d.latest()["projection"]["actual"][0]

        d.next_draw()
        d.open_draw(5)
        d.send("MISSION", d.spec)                                       # the contract's request is on file already
        d.tick()
        [approval] = d.asks("APPROVAL")
        d.send("DECISION", {"request_id": approval["request_id"], "answer": "approve"})
        d.tick()
        assert d.latest()["duplicates"] == [] and d.latest()["route"]["state"] == "eligible"
        assert d.latest()["payment_observed"] is False                  # draw 4's posting is still on the statement
        d.accept()
        d.tick()
        assert d.human() == ["human.obtain_acceptance", "human.pay"]
        d.statement.write_text(d.statement.read_text().rstrip("\n") + f"\n2026-12-02,ACH-60001,35100.00,USD,{REF}\n")
        d.tick(5)
        assert len(d.events("mission.achieved")) == 1
        second = d.latest()["projection"]["actual"][0]
        assert second["amount"] == first["amount"] and second["row_sha256"] != first["row_sha256"]
        [appraisal] = d.events("mission.appraised")
        assert appraisal["verdict"] == "VERIFIED", appraisal["findings"]
    finally:
        d.close()


def test_a_duplicate_is_referred_to_the_draw_on_file_and_nobody_is_asked_to_decline_or_pay(tmp_path):
    d = Draw(tmp_path, "08-hazel")
    try:
        shutil.copyfile(RULEBOOK_2, d.rulebook)
        d.spec = validate_mission(request_case(reference=REF, request="pay application, again", rulebook=d.rulebook,
                                               folder=d.folder, columns=COLUMNS))
        d.mid = d.spec["mission_id"]
        steps = {s["action_id"]: s for s in d.spec["strategies"]}
        assert "first_request" in steps["decline"]["requires"]          # a duplicate is never also declined
        d.to_first_packet()
        assert d.human() == ["human.refer_to_existing"]
        assert d.latest()["route"]["route"] == "refer_to_existing_draw"
    finally:
        d.close()


# -- lists, certain parts of a sum, contests, and a posting that must stand alone -----------------------------------------

LISTED = {"facts": {**book()["facts"], "codes": {"type": "list", "from": {"order": "codes"}},
                    "disputed": {"type": "list", "from": {"note": "contests"}}},
          "tables": {**book()["tables"], "contest": {"document": "note", "id": "C\\d", "columns": {
              "about": {"key": "about", "type": "text"}, "ours": {"key": "ours", "type": "text"},
              "theirs": {"key": "theirs", "type": "text"}}}},
          "contested": {"ids": "disputed", "table": "contest", "fact": "about", "positions": ["theirs", "ours"],
                        "settle": "ours"}}


def contest(about, theirs, ours, name="C1"):
    return f"{name} about: {about}\n{name} theirs: {theirs}\n{name} ours: {ours}\n"


def test_a_list_names_its_items_and_the_word_none_names_no_item(tmp_path):
    every = "all(c in price for c in codes)"
    for codes, state in (("A, B", MET), ("A, Z", NOT), ("none", MET), ("A,,B", UNKNOWN)):
        assert rule(tmp_path, every, order=ORDER + f"codes: {codes}\n", **LISTED)["state"] == state, codes
    assert rule(tmp_path, every, **LISTED)["state"] == UNKNOWN                          # no list is not an empty one
    assert rule(tmp_path, "count(codes) == 3", order=ORDER + "codes: A, A, B\n", **LISTED)["state"] == MET


def test_a_limit_the_known_part_already_breaks_is_broken_whatever_is_missing(tmp_path):
    parts = "price[i.code].each for i in item"                                          # 4, unknown, 3
    for limit, state in ((6, NOT), (7, UNKNOWN)):
        condition = f"sum_known({parts}) <= {limit} and sum({parts}) <= {limit}"
        assert rule(tmp_path, condition)["state"] == state
    assert rule(tmp_path, f"sum_known([price['Z'].each, total]) == 11 and sum_known({parts}) == 7")["state"] == MET


def test_a_contest_matters_only_to_a_rule_whose_outcome_turns_on_it(tmp_path):
    def read(condition, note):
        return judged(tmp_path, condition, note=note, **LISTED)
    one = "contests: C1\n"
    a = read("total <= 12", one + contest("total", "12.00", "11.00"))
    assert a["rules"][0]["state"] == MET and a["contested"][0]["positions"] == {"theirs": "12.00", "ours": "11.00"}
    a = read("total <= 11", one + contest("total", "12.00", "11.00"))
    assert a["rules"][0]["state"] == "disputed" and a["route"]["state"] == "disputed" and a["failed_rules"] == []
    assert "total is contested (theirs: 12.00, ours: 11.00)" in a["route"]["reason"]
    assert read("total <= 10", one + contest("total", "12.00", "11.00"))["route"]["state"] == "ineligible"
    # the printed value is set aside: 11.00 is on the order and nobody maintains it
    assert read("total == 11", one + contest("total", "12.00", "13.00"))["rules"][0]["state"] == NOT
    # one item's cell; two contests at once; an entry that names nothing the rulebook reads
    assert read("item['I-1'].n == 2", one + contest("I-1 quantity", "2", "3"))["rules"][0]["state"] == "disputed"
    two = "contests: C1, C2\n" + contest("total", "1", "2") + contest("I-1 quantity", "1", "2", "C2")
    assert read("total + item['I-1'].n == 3", two)["rules"][0]["state"] == "disputed"
    assert read("total + item['I-1'].n <= 4", two)["rules"][0]["state"] == MET
    assert read("total == 11", one + contest("the weather", "1", "2"))["rules"][0]["state"] == MET


def test_a_contest_that_cannot_be_read_settles_nothing_it_could_touch(tmp_path):
    a = judged(tmp_path, "total == 11", note="contests: C1\n" + contest("total", "11", "illegible"), **LISTED)
    assert [m["fact"] for m in a["rules"][0]["missing"]] == ["contest[C1].ours"]        # named by the position
    for note, fact in (("only a remark\n", "disputed"), ("contests: C1\n", "contest"),
                       ("contests: C1\nC1 ours: 11\n", "contest[C1].about")):
        a = judged(tmp_path, "total == 11", note=note, **LISTED)
        assert a["rules"][0]["state"] == UNKNOWN and [m["fact"] for m in a["rules"][0]["missing"]] == [fact]
    assert judged(tmp_path, "total == 11", **LISTED)["rules"][0]["state"] == MET        # no record: nothing is contested


def test_a_settlement_reads_the_position_the_rulebook_settles_on(tmp_path):
    note = "word: yes\ncontests: C1\n" + contest("total", "12.00", "11.00")
    (tmp_path / "case").mkdir()
    (tmp_path / "case" / "statement.csv").write_text("description,amount,currency\nORDER-0001,11.00,USD\n")
    a = judged(tmp_path, "total <= 12", note=note, order=ORDER.replace("total: 11.00", "total: 99.00"), **LISTED)
    assert a["route"]["state"] == "eligible" and a["payment_observed"] is True and a["payment"]["expected"] == "11.00"


def test_a_document_that_contradicts_itself_states_nothing_and_holds_nobody(tmp_path):
    a = judged(tmp_path, "total == 11", order=ORDER + "total: 12.00\n")
    assert a["rules"][0]["state"] == UNKNOWN and a["route"]["state"] == "undetermined" and a["disputes"] == []
    assert "not the same way (lines 2 and 12)" in a["unresolved"][0]


def test_a_match_that_must_stand_alone_waits_on_a_row_it_cannot_tell_apart(tmp_path):
    statement, head = tmp_path / "statement.csv", "description,amount,currency\n"
    hit = "ORDER-0001,11.00,USD\n"
    ask = {"path": str(statement), "amount": "11.00", "currency": "USD", "reference": "ORDER-0001"}
    ctx = context(tmp_path, "business.reconcile")

    def read(text, **more):
        statement.write_text(text)
        return reconcile({**ask, **more}, ctx)
    for doubt in ("ORDER-0001,11 or so,USD\n", ",11.00,USD\n", "ORDER-0001,11.00,\n"):
        assert read(head + hit + doubt)["matched"] and not read(head + hit + doubt, alone=True)["matched"], doubt
        assert read(head + hit + doubt, alone=True)["open_rows"] == [3]
    for other in ("ORDER-0002,11 or so,USD\n", ",12.00,USD\n", "ORDER-0001,12.00,\n", ",11.00,EUR\n"):
        assert read(head + hit + other, alone=True)["matched"], other
    assert read("", alone=True)["missing_columns"] and "missing_columns" not in read("")


@pytest.mark.parametrize("change", [{"ids": "codes", "table": "nope"}, {"positions": ["ours"]}, {"settle": "neither"},
                                    {"ids": "total"}, {"fact": "colour"}])
def test_contests_that_name_nothing_are_refused_when_signed(change):
    broken = {**LISTED, "contested": {**LISTED["contested"], **change}}
    with pytest.raises(CapabilityError, match="contested names"):
        load_rulebook(json.dumps(book(**broken)).encode())
