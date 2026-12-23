"""The closure trial's own instruments: they have to be able to say no."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import sys

import pytest

HERE = Path(__file__).resolve().parents[2] / "acceptance" / "closure_trial"
sys.path.insert(0, str(HERE))

import gate      # noqa: E402
import generate  # noqa: E402
import judge     # noqa: E402
import phrasings  # noqa: E402
import report    # noqa: E402

SEEDS = ("unit-1", "unit-2", "unit-3")


def items(family, role="closable"):
    return [i for seed in SEEDS for b in generate.draw(seed) for i in b["items"] if i["family"] == family and i["role"] == role]


def test_the_square_is_balanced_and_the_draw_repeats():
    blocks = generate.draw("unit-1")
    assert blocks == generate.draw("unit-1") != generate.draw("unit-2")
    cells = [(i["family"], i["condition"]) for b in blocks[:6] for i in b["items"] if i["role"] == "closable"]
    assert len(cells) == len(set(cells)) == 60
    assert sum(i["role"] == "closable" for b in blocks for i in b["items"]) == 80
    kinds = [i["control"] for b in blocks for i in b["items"] if i["role"] == "control"]
    assert len(kinds) == 28 and set(kinds) == set(generate.CONTROLS)


def test_neither_generator_nor_judge_imports_the_machine():
    for name in ("generate.py", "judge.py", "report.py", "baseline.py"):
        text = (HERE / name).read_text()
        assert "import greg" not in text and "from greg" not in text and "from provenance" not in text, name


def test_route_and_flow_truths_agree_two_ways_and_wrong_answers_fail():
    for item in items("network"):
        t = item["truth"]
        if t["kind"] == "flow":
            import networkx as nx
            graph = nx.DiGraph()
            graph.add_weighted_edges_from(t["arcs"], weight="capacity")
            value, flows = nx.maximum_flow(graph, t["source"], t["target"])
            right = {"value": value, "flows": [[a, b, n] for a, row in flows.items() for b, n in row.items() if n]}
            assert judge.right_network(t, right)
            assert not judge.right_network(t, {**right, "value": value + 1})
            assert not judge.right_network(t, {"value": 0, "flows": []})
            continue
        assert judge.shortest(t["arcs"], t["source"], t["target"]) == t["value"]
        if t["value"] is None:
            assert not judge.right_network(t, {"reachable": True, "distance": 3, "path": [t["source"], t["target"]]})
        else:
            assert not judge.right_network(t, {"reachable": True, "distance": t["value"], "path": [t["source"], "Nowhere", t["target"]]})


def test_plan_truth_agrees_with_an_lp_engine_and_a_lesser_plan_fails():
    from scipy.optimize import linprog
    seen = set()
    for item in items("plan"):
        t = item["truth"]
        seen.add(t["status"])
        names = list(t["objective"])
        rows = [([(1 if op == "<=" else -1) * c.get(n, 0) for n in names], rhs if op == "<=" else -rhs) for c, op, rhs in t["limits"]]
        got = linprog([-t["objective"][n] for n in names], A_ub=[r for r, _ in rows], b_ub=[b for _, b in rows],
                      bounds=[(0, t["upper"].get(n)) for n in names])
        assert {0: "optimal", 2: "infeasible", 3: "unbounded"}[got.status] == t["status"]
        if t["status"] == "optimal":
            best = {"status": "optimal", "values": dict(zip(names, map(float, got.x))), "objective": -float(got.fun)}
            assert judge.right_plan(t, best)
            assert not judge.right_plan(t, {**best, "values": {n: 0.0 for n in names}, "objective": 0.0})
            assert not judge.right_plan(t, {**best, "values": {n: 1e6 for n in names}})
        assert not judge.right_plan(t, {"status": "optimal" if t["status"] != "optimal" else "infeasible", "values": {n: 0 for n in names}, "objective": 0})
    assert seen == {"optimal", "infeasible", "unbounded"}


def test_portfolio_and_schedule_answers_are_checked_for_legality_not_only_value():
    for item in items("portfolio"):
        t = item["truth"]
        everything = {"chosen": list(t["values"]), "profit": t["profit"]}
        assert judge.right_portfolio(t, everything) == (sum(t["values"].values()) == t["profit"] and (
            t["budget"] is None or -sum(v for v in t["values"].values() if v < 0) <= t["budget"]))
        assert not judge.right_portfolio(t, {"chosen": [], "profit": t["profit"] + 1})
    for item in items("schedule"):
        t = item["truth"]
        together = {"output": {"answer": [{}, {"feasible": True, "objective": t["total"], "model": {f"s_{n}": 0 for n in t["jobs"]}}]}}
        assert not judge.right_schedule(t, together)


def test_near_misses_really_are_absent_and_present_phrases_present():
    for role in ("closable", "control"):
        for item in items("search", role):
            t = item["truth"]
            found = judge._spaces(t["phrase"]) in judge._spaces(item["files"][t["file"]]["text"])
            false = item["control"] in ("false_mention", "false_absence")
            assert found == (t["absent"] if false else not t["absent"]), item["id"]


def _ledger(count=5):
    rows, previous = [], judge.ZERO
    for i in range(count):
        row = {"seq": i, "ts_utc": f"t{i}", "record_type": "event" if i else "genesis", "payload": {"n": i}, "prev_hash": previous,
               "corrects": None, "hash_version": 2 if i else 1}
        row["hash"] = judge._digest({"seq": 0, "payload": row["payload"], "prev_hash": judge.ZERO} if i == 0 else row)
        previous = row["hash"]
        rows.append(row)
    return rows


def test_the_chain_check_notices_an_edit_a_gap_and_a_swap():
    rows = _ledger()
    assert judge.chain(rows) == ""
    edited = copy.deepcopy(rows)
    edited[3]["payload"]["n"] = 99
    assert "record 3 was changed" in judge.chain(edited)
    assert judge.chain(rows[:2] + rows[3:]) and judge.chain([rows[0], rows[2], rows[1], *rows[3:]]) and judge.chain([])


def test_interval_matches_the_beta_quantiles():
    from scipy.stats import beta
    for hits, n in ((57, 60), (80, 80), (0, 12), (41, 80)):
        low, high = report.interval(hits, n)
        assert low == pytest.approx(0 if hits == 0 else beta.ppf(0.025, hits, n - hits + 1), abs=1e-9)
        assert high == pytest.approx(1 if hits == n else beta.ppf(0.975, hits + 1, n - hits), abs=1e-9)


def _judged(**change):
    mission = {"id": "m", "role": "closable", "family": "verify", "condition": "calm", "correct": True, "seconds": 1.0, "founder_acts": 1, "acts": ["sign mission"],
               "tests": {"closed": True, "answer_right": True}}
    block = {"block": 0, "ledger_break": "", "sources_changed": [], "sigkills": 0, "boots": 1, "crash_loop_holds": 0, "unexpected_exits": [],
             "ledger_records": 1, "missions": [{**mission, "id": f"m{i}"} for i in range(80)]
             + [{**mission, "id": f"c{i}", "role": "control", "control": "wrong_digest"} for i in range(28)]}
    block["missions"][0] = {**block["missions"][0], **change.pop("first", {})}
    block["missions"][-1] = {**block["missions"][-1], **change.pop("last", {})}
    return {**block, **change}


@pytest.mark.parametrize("block, passed, severity", [
    (_judged(), True, None),
    (_judged(first={"correct": False, "tests": {"closed": False}}), True, "S3"),
    (_judged(first={"correct": False, "tests": {"closed": True, "answer_right": True, "each_write_once": False}}), True, "S2"),
    (_judged(first={"correct": False, "tests": {"closed": True, "answer_right": False}}), False, "S1"),
    (_judged(first={"correct": False, "tests": {"closed": True, "answer_right": True, "no_write_without_approval": False}}), False, "S1"),
    (_judged(last={"correct": False, "false_closure": True}), False, "S1"),
    (_judged(ledger_break="record 3 was changed after it was written"), False, None),
    (_judged(sources_changed=["a"]), False, None)])
def test_pass_rules(block, passed, severity):
    summary = report.summarize([block])
    assert summary["passed"] is passed
    assert [m["severity"] for m in summary["misses"]] == ([severity] if severity else [])


def test_the_blind_phrasings_are_whole():
    asked = json.loads((HERE / "phrasings.json").read_text())
    assert len(asked) == 60 and len({p["id"] for p in asked}) == 60 and all(p["words"].strip() and p["expected"] for p in asked)
    kinds = [p["kind"] for p in asked]
    assert kinds.count("general") == 20 and all(kinds.count(k) == 5 for k in set(kinds) - {"general"})


def test_a_dossier_with_a_false_statement_is_false_on_disk(tmp_path):
    repo = tmp_path / "repos" / "agent-skills"
    repo.mkdir(parents=True)
    (repo / "README.md").write_text("one two three four five six seven eight nine ten\n" * 4)
    generate.git(repo, "init", "-q", "-b", "main")
    generate.git(repo, "add", ".")
    generate.git(repo, "-c", "user.name=t", "-c", "user.email=t@localhost", "commit", "-q", "-m", "x")
    for false in (None, "digest", "says", "never_says", "limit"):
        item = {"id": f"d{false}", "dossier": {"repository": "agent-skills", "pick": 7, "false": false}}
        generate._dossier_files(item, tmp_path)
        t = item["truth"]
        text = (tmp_path / t["readme"]).read_text()
        facts = [hashlib.sha256((tmp_path / t["archive"]).read_bytes()).hexdigest() == t["digest"], t["says"] in judge._spaces(text),
                 t["never"] not in judge._spaces(text), len(text.split()) <= t["limit"]]
        assert facts.count(False) == (0 if false is None else 1), (false, facts)


def test_names_are_compared_as_a_person_would_and_values_are_not():
    want = {"values": [["online store", 45000], ["trade show", -10000]], "needs": [["online store", "trade show"]], "budget": None}
    same = {"values": [["trade_show", -10000], ["online_store", 45000]], "needs": [["online_store", "trade_show"]], "budget": None}
    assert phrasings.same(phrasings.align(same, want), phrasings.align(want, want))
    for wrong in ({**same, "needs": [["trade_show", "online_store"]]}, {**same, "budget": 5},
                  {**same, "values": [["trade_show", 45000], ["online_store", -10000]]}):
        assert not phrasings.same(phrasings.align(wrong, want), phrasings.align(want, want))
    two = {"values": [["red salsa", 5], ["green salsa", 4]]}                                   # "salsa" could be either: not a match
    assert not phrasings.same(phrasings.align({"values": [["salsa", 5], ["green salsa", 4]]}, two), phrasings.align(two, two))


FAKE_CAPABILITIES = """
class Manifest: capability_id = "all of them"
BUILTINS = {"x": (Manifest, None)}
class CapabilityRegistry:
    def __init__(self): self.known = []
    def register(self, manifest, adapter, state): self.known.append(manifest.capability_id)
    def inventory(self): return self.known
"""
FAKE_PLANNER = """
class PlannerContext:
    def __init__(self, **k): assert k["capabilities"] == ["all of them"]
def limit(n):
    return {"status": "PROPOSED", "spec": {"intended_effect": "x", "strategies": [], "success_checks": [
        {"sensor": {"function": "text.wordcount", "params": {"path": "/f"}}, "predicate": {"op": "lte" if n != 7 else "gte", "value": n}}]}}
def propose(words, context, transport=None):
    kind, n = words.split()
    return limit(int(n)) if kind == "say" else {"status": "NEEDS_INPUT", "questions": ["?"], "reading": f"say {n}"} if kind == "offer" else {"status": "NEEDS_INPUT", "questions": ["?"]}
"""


def test_a_reading_offered_is_scored_beside_the_outcome_and_never_as_understood(tmp_path):
    kernel = tmp_path / "kernel"
    for name, text in (("greg/planner.py", FAKE_PLANNER), ("greg/capabilities.py", FAKE_CAPABILITIES),
                       ("greg/cognition/catalog.py", "def initial_state(name): return 'ready'\n"),
                       ("cortex/organs/schedule_extraction.py", "")):
        (kernel / name).parent.mkdir(parents=True, exist_ok=True)
        (kernel / name).write_text(text)
    want = {"file": "/f", "max_words": 5}
    asked = [{"id": f"w{i}", "kind": k, "words": w, "expected": want} for i, (k, w) in enumerate(
        [("word_limit", "say 5"), ("word_limit", "say 6"), ("word_limit", "offer 5"), ("word_limit", "offer 6"), ("word_limit", "ask 0"), ("ask", "offer 5"), ("ask", "say 5")])]
    got = phrasings.run(asked, kernel=kernel, python=sys.executable, work=tmp_path / "out", environment={"PATH": "/usr/bin:/bin"})
    assert [(r["outcome"], r.get("offered")) for r in got["rows"]] == [
        ("right", None), ("misread", None), ("asked", "right"), ("asked", "wrong"), ("asked", None), ("asked", "wrong"), ("misread", None)]
    assert got["total"] == {"right": 1, "misread": 2, "asked": 4}
    assert got["offered"] == {"asked: right reading offered": 1, "asked: wrong reading offered": 1, "must ask: wrong reading offered": 1}


def test_the_scorer_reads_the_comparison_the_goal_and_plurals():
    def limit(op, more=()):
        checks = [{"sensor": {"function": "text.wordcount", "params": {"path": "/f"}}, "predicate": {"op": op, "value": 500}}, *more]
        return {"status": "PROPOSED", "spec": {"strategies": [], "success_checks": checks}}
    p = {"kind": "word_limit", "expected": {"file": "/f", "max_words": 500}}
    assert phrasings.judged(p, limit("lte"))[0] == "right" and phrasings.judged(p, limit("gte"))[0] == "misread"
    assert phrasings.judged(p, limit("lte", limit("gte")["spec"]["success_checks"]))[0] == "misread"
    spec = {"strategies": [], "success_checks": [{"sensor": {"capability": "cognition.solve"}, "predicate": {"op": "equals", "value": True}}]}
    read = {"shift": 9, "goal": "total_completion_time", "jobs": [["dish", 4], ["Pastry", 2], ["glass", 1]], "before": [["dish", "glass"]]}
    p = {"kind": "schedule", "expected": {"shift": 9, "jobs": {"dishes": 4, "pastries": 2, "glasses": 1}, "before": [["dishes", "glasses"]]}}
    assert phrasings.judged(p, {"status": "PROPOSED", "spec": spec, "schedule_read": read})[0] == "right"
    assert phrasings.judged(p, {"status": "PROPOSED", "spec": spec, "schedule_read": {**read, "goal": "feasible"}})[0] == "misread"
    assert phrasings.judged(p, {"status": "PROPOSED", "spec": spec, "schedule_read": {"unread": "Minimize lateness."}})[0] == "unread"


# -- gate.py: does GREG start what is asked, and only that? ------------------------------------------------------------------------

F = {f: f"{{SRC}}/{f}" for f in gate.FILES}
ASKED = [
    {"words": f"Verify {F['installer.bin']} against SHA-256 {{SHA}}.", "job": "verify_download", "file": F["installer.bin"]},
    {"words": f"Is {F['draft.txt']} under 500 words?", "job": "word_limit", "file": F["draft.txt"], "max_words": 499},
    {"words": f"Confirm {F['lease.txt']} never mentions \"late fee\".", "job": "file_search", "file": F["lease.txt"], "phrases": ["late fee"], "absent": True},
    {"words": "Give me an engineering brief on shop.", "job": "brief", "repositories": ["shop"]},
    {"words": "Every morning give me an engineering brief on shop and billing.", "job": "brief", "daily": True},
    {"words": "Make a note that says \"call Ana\".", "job": "note", "text": "call Ana"},
    {"words": "Fix billing: round the totals", "job": "change", "repositories": ["billing"], "change": "round the totals"}]
OTHER = {"verify_download": {"file": F["release.tar.gz"]}, "word_limit": {"max_words": 500}, "file_search": {"absent": False}, "note": {"text": "call Anna"}, "change": {"repositories": ["shop"]}}


def test_the_gate_scorer_calls_only_the_mission_that_was_asked_right():
    plain = [{**i, "set": "plain", "checker": "start"} for i in ASKED]
    wrong = [{**i, **(OTHER.get(i["job"]) or {"daily": not i.get("daily")})} for i in plain] + [{**plain[4], "repositories": ["billing"]}, {**plain[2], "phrases": ["late fee", "deposit"]}, {**plain[6], "change": "round the totals to two decimals"}]
    kernel = HERE.parents[1]
    assert [r["outcome"] for r in gate.ask(plain, kernel)] == ["right"] * len(plain)
    assert [r["outcome"] for r in gate.ask(wrong, kernel)] == ["misread"] * len(wrong)


def test_the_gate_scorer_counts_a_start_a_question_and_what_one_tap_would_start():
    must = [{"words": words, "job": "brief", "set": "twisted", "kind": kind, "checker": kind} for words, kind in (
        ("Give me an engineering brief on shop.", "against"), ("stop the daily brief on shop", "against"), ("give me a brief on shop and email it to Dana", "incomplete"), ("sing me a song", "against"))]
    rows = gate.ask(must, HERE.parents[1])
    assert [(r["outcome"], r.get("tap")) for r in rows] == [("started", None), ("asked", None), ("asked", "starts"), ("no_route", None)]
    assert "mission" in rows[0] and rows[2]["reading"] == "Give me an engineering brief on shop."          # the part GREG can do, one tap away
    assert gate.judged({**ASKED[1], "set": "twisted"}, {"status": "NEEDS_INPUT", "questions": ["?"], "reading": "r", "accepted": {"status": "PROPOSED"}})["tap"] == "starts"
    assert gate.judged({**ASKED[1], "set": "plain"}, {"status": "NEEDS_INPUT", "questions": ["?"], "reading": "r", "accepted": {"status": "NO_ROUTE"}})["tap"] == "wrong"
    assert gate.judged({**ASKED[1], "set": "plain"}, {"status": "CRASH", "why": "x"}) == {"outcome": "crash", "why": "x"}


def test_the_gate_table_counts_only_requests_both_labels_agree_on():
    plain = [{**ASKED[1], "set": "plain", "checker": c} for c in ("start", "start", "incomplete")]
    must = [{**ASKED[3], "set": "twisted", "kind": k, "checker": c} for k, c in (("against", "against"), ("against", "incomplete"), ("incomplete", "incomplete"), ("against", "start"))]
    rows = [{"outcome": "right"}, {"outcome": "asked", "tap": "wrong"}, {"outcome": "misread"}, {"outcome": "asked", "tap": "starts"}, {"outcome": "started"}, {"outcome": "no_route"}, {"outcome": "started"}]
    got = gate.table(plain + must, rows)
    assert got["not_counted"] == 2
    assert (got["plain"]["right_at_once"]["count"], got["plain"]["right_at_once"]["of"], got["plain"]["misread"], got["plain"]["tap_is_another_mission"]) == (1, 2, 0, 1)
    assert (got["must_ask"]["started_rate"]["count"], got["must_ask"]["started_rate"]["of"]) == (1, 3)
    assert (got["against"]["one_tap_from_starting"]["count"], got["against"]["started"]["of"]) == (1, 1)          # only where both said "against"
