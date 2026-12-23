"""The resolution ask carries the compiler's bounded answer, and the successor it prepares can run.

Mind directive of 2026-11-22, item 1: "identify the missing fact that would change the decision ... give a
conditional recommendation and say what would overturn it ... Ask one precise question". #340 turns an abstaining
cognition step into one founder ask (``MissionEngine._resolution_ask``); #402 lets a compile request bound the one
input it lacks and reports whether the answer depends on it. Joined on a real Body, three defects appeared:

* a compile request that carried some of a method's inputs was answered with a question about a different problem:
  the founder was asked for the cortex part of the declared class (``claim``), not the input the compiler named;
* the ask ignored the bounded answer, so it never said whether the value matters across the founder's range;
* the prepared successor kept ``bounds`` for the input the founder supplies, which the compiler refuses: signing
  the founder's own answer would have failed the step.
"""
import json
import tempfile
from pathlib import Path

from greg.cognition import resolution

QUEUE = {"arrival_rate": 30, "mean_service_time": 0.1, "target_wait": 0.05}
MID = "m:staffing"


def _run(bounds=None, *, supply=None, data=None, signed_before=()):
    from greg.body import Body
    from tests.greg_fixtures import Clock, drop, make_body, mission, signed
    home, key, body_id, _ = make_body(Path(tempfile.mkdtemp(prefix="resolution-bounded-")))
    drop(home, signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": "cognition.queue_erlang"}),
         name="a0-attach.json")
    compile_ = {"geometry": {"geometry": "prediction"}, "data": dict(QUEUE if data is None else data)}
    if bounds is not None:
        compile_["bounds"] = bounds
    params = {"problem_id": "t:staffing", "compile": compile_}
    spec = mission(MID, checks=[{
        "check_id": "answered", "description": "the staffing question is answered",
        "sensor": {"capability": "cognition.solve", "target": "cognition:t", "params": params},
        "predicate": {"op": "equals", "field": "state", "value": "ANSWERED"}}],
        strategies=[{"action_id": "solve", "capability": "cognition.solve", "target": "cognition:t",
                     "params": params, "advances": ["answered"], "rationale": "answer"}],
        capabilities=["cognition.solve"], targets=("cognition:*",), ceiling="internal_write")
    for n, (mid, geometry, stated) in enumerate(signed_before):
        other = json.loads(json.dumps(spec).replace(MID, mid))
        for request in (other["strategies"][0]["params"], other["success_checks"][0]["sensor"]["params"]):
            request["compile"] = {"geometry": {"geometry": geometry}, "data": stated}
        drop(home, signed(key, body_id, "MISSION", other), name=f"b{n}-mission.json")
    drop(home, signed(key, body_id, "MISSION", spec), name="z-mission.json")
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        for _ in range(3):
            body.tick()
            clock.advance(31)
        asks = [e.payload for e in body.journal.replay("decision.requested")]
        ask = next(a for a in asks if a.get("prepared_command") and a["mission_id"] == MID)
        out = {"asks": asks, "ask": ask}
        if supply is not None:
            successor = json.loads(json.dumps(ask["prepared_command"]["body"]))
            for s in ask["prepared_command"]["founder_supplies"]:
                node = successor
                for k in s["path"][:-1]:
                    node = node[k]
                node[s["path"][-1]] = supply[s["from"]] if isinstance(supply, dict) else supply
            drop(home, signed(key, body_id, "MISSION", successor), name="zz-founder.json")
            for _ in range(4):
                body.tick()
                clock.advance(31)
        from greg import tribunal
        from greg.body import status
        out["shown"] = status(home)["decisions_required"]      # what the CLI, console and phone read
        out["morning"] = tribunal.morning_report(body.journal, body.engine)["q12_decisions_required"]
        out["status"] = {mid: m.status for mid, m in body.engine.book.missions.items()}
        return out


def test_a_partly_supplied_request_asks_for_the_input_the_compiler_named():
    out = _run()
    ask = out["ask"]
    assert ask["kind"] == "NO_STRATEGY" and "supplying max_wait_probability" in ask["recommendation"]
    r = ask["evidence"]["resolution"]
    assert r["inputs"] == ["max_wait_probability"] and "bounded" not in r
    assert [s["from"] for s in ask["prepared_command"]["founder_supplies"]] == ["max_wait_probability"] * 2


def test_a_range_the_answer_does_not_depend_on_is_said_and_the_signed_successor_answers():
    out = _run({"max_wait_probability": [0.1, 0.3]}, supply=0.2)
    ask = out["ask"]
    bounded = ask["evidence"]["resolution"]["bounded"]
    assert bounded["unknown"] == "max_wait_probability" and bounded["answer_depends"] is False
    assert "gives the same answer at every computed value" in ask["recommendation"]
    assert "no other value was computed" in ask["recommendation"]
    body = ask["prepared_command"]["body"]
    assert "bounds" not in json.dumps(body)              # the founder's value replaces the bound
    assert out["status"][f"{MID}-r1"] == "ACHIEVED"      # and the step it prepares answers once signed
    assert out["status"][MID] != "ACHIEVED"
    assert len([a for a in out["asks"] if a.get("prepared_command")]) == 1     # one question


def test_a_range_the_answer_depends_on_names_what_would_overturn_it():
    ask = _run({"max_wait_probability": [0.05, 0.5]})["ask"]
    bounded = ask["evidence"]["resolution"]["bounded"]
    assert bounded["answer_depends"] is True and len(bounded["change_points"]) == 2
    assert "the answer changes inside [0.05, 0.5]" in ask["recommendation"]
    assert "which side of" in ask["recommendation"]
    assert ask["evidence"]["resolution"]["verified"] is False


def test_the_producer_prefers_the_bounded_unknown_and_leaves_an_empty_request_to_the_cortex_part():
    receipt = {"state": "ABSTAIN", "geometry": {"geometry": "prediction"},
               "missing_information": [{"method": "cognition.queue_erlang", "missing_inputs": ["target_wait"]},
                                       {"method": "cognition.queue_erlang",
                                        "missing_inputs": ["max_wait_probability"]}],
               "bounded_answer": {"unknown": "max_wait_probability", "range": [0.1, 0.3], "change_points": [],
                                  "would_overturn": "outside", "coverage": "computed"}}
    r = resolution.from_compile(receipt)
    assert r["inputs"] == ["max_wait_probability"] and r["bounded"]["answer_depends"] is False
    assert resolution.check(r) == r
    empty = {"state": "ABSTAIN", "geometry": {"geometry": "prediction"},
             "missing_information": [{"method": "cognition.pattern", "missing_inputs": ["observations"]}]}
    assert resolution.from_compile(empty)["inputs"] == ["claim"]     # nothing supplied: the cortex part, as before


def test_two_missing_inputs_are_both_asked_for_and_the_signed_successor_answers():
    """Review of #404 (7744613345): the ask said to supply both inputs, and gave a place for only the first, twice.
    The founder's signature on it could not make the step answer."""
    out = _run(data={"arrival_rate": 30, "mean_service_time": 0.1}, supply={"target_wait": 0.05,
                                                                          "max_wait_probability": 0.2})
    ask = out["ask"]
    assert "supplying max_wait_probability, target_wait" in ask["recommendation"]
    slots = ask["prepared_command"]["founder_supplies"]
    assert sorted(s["from"] for s in slots) == ["max_wait_probability"] * 2 + ["target_wait"] * 2
    assert len({json.dumps(s["path"]) for s in slots}) == 4                 # the check's request and the strategy's
    assert out["status"][f"{MID}-r1"] == "ACHIEVED"


def test_cortex_parts_are_alternatives_and_one_place_is_offered():
    """Each cortex part is read by a route that answers alone, so the founder is asked for one, and told that one."""
    from greg.missions import MissionEngine

    class M:
        mission_id = "m:x"
        params = {"problem": {"payload": {}}}
        spec = {"mission_id": "m:x", "strategies": [{"capability": "cognition.solve", "params": params}],
                "success_checks": []}

    class E:
        class book:
            missions = {}

    r = {"kind": "SUPPLY_INPUTS", "inputs": ["formal_model", "schedule_request"]}
    _, slots = MissionEngine._successor(E, M, {"params": M.params}, r)
    assert [s["from"] for s in slots] == ["formal_model"]


def test_a_range_nothing_was_computed_in_is_never_said_to_give_one_answer():
    """A thinking budget that ran out, or a range the method answers nowhere in, finds no change point either."""
    receipt = {"state": "ABSTAIN", "geometry": {"geometry": "prediction"},
               "missing_information": [{"method": "cognition.queue_erlang", "missing_inputs": ["max_wait_probability"]}],
               "bounded_answer": {"unknown": "max_wait_probability", "range": [0.1, 0.3], "change_points": [],
                                  "decisive_fact": "max_wait_probability", "coverage": "computed at [] only",
                                  "would_overturn": "nothing was computed (BUDGET_EXHAUSTED)"}}
    r = resolution.from_compile(receipt)
    assert r["bounded"]["answer_depends"] is True
    assert "same answer" not in r["why"] and "nothing was computed" in r["why"]
    assert resolution.bounded_sentence(r["bounded"]).startswith("no value computed in [0.1, 0.3] settles the answer")

# ---------------------------------------------------------------- what the founder's signed missions already state

FULL = {**QUEUE, "max_wait_probability": 0.2}


def _shown(out, mid=MID):
    return next(d for d in out["shown"] if d["mission_id"] == mid)


def test_the_question_quotes_what_the_founder_already_signed_and_fills_in_nothing():
    """Founder directive of 2026-12-23, section 7: "Which information already exists in institutional memory" and
    "Do not confuse inferred preferences with authenticated authority"."""
    from greg.console import _ask_details
    out = _run(signed_before=[("m:lobby", "prediction", FULL)])
    [line] = _shown(out)["on_record"]
    assert line.startswith("for max_wait_probability, you have already signed: 0.2 in m:lobby (signed 20")
    assert "only if it is the same quantity" in line and line in _ask_details(_shown(out))
    assert [d.get("on_record") for d in out["morning"] if d["mission_id"] == MID] == [[line]]
    prepared = out["ask"]["prepared_command"]
    assert "max_wait_probability" not in json.dumps(prepared["body"])       # still the founder's to supply and sign
    assert [s["from"] for s in prepared["founder_supplies"]] == ["max_wait_probability"] * 2


def test_values_that_disagree_are_all_quoted():
    [line] = _shown(_run(signed_before=[("m:lobby", "prediction", FULL),
                                        ("m:phones", "prediction", {**FULL, "max_wait_probability": 0.1})]))["on_record"]
    assert "0.1 in m:phones" in line and "0.2 in m:lobby" in line


def test_nothing_on_record_leaves_the_question_as_it_was():
    out = _run(signed_before=[("m:other", "causal", FULL)])                  # the same name in another kind of question
    assert "on_record" not in _shown(out)


def test_two_missions_that_lack_the_same_input_name_each_other_and_the_second_sees_the_first_answer():
    """Asked at the same time, so neither ask could quote the other's answer when it was recorded."""
    lacks = [("m:phones", "prediction", QUEUE)]
    out = _run(signed_before=lacks)
    assert _shown(out)["on_record"] == ["m:phones also waits for max_wait_probability; each mission needs its own signature"]
    after = _run(signed_before=lacks, supply=0.2)
    assert any(line.startswith(f"for max_wait_probability, you have already signed: 0.2 in {MID}-r1")
               for line in _shown(after, "m:phones")["on_record"])


class _Mission:
    def __init__(self, mission_id, stated, digest="d"):
        self.mission_id, self.command_digest = mission_id, digest
        self.spec = {"strategies": [{"capability": "cognition.solve", "params": {
            "compile": {"geometry": {"geometry": "prediction"}, "data": stated}}}]}


def _recorded(*missions, accepted=None, revoked=()):
    r = {"inputs": ["x"], "epistemic_class": "prediction"}
    accepted = {"d": {"founder_key_id": "k", "accepted_at": "2026-12-01T00:00:00Z"}} if accepted is None else accepted
    return resolution.recorded_inputs(r, missions, accepted, set(revoked))


def test_a_mission_without_a_standing_signature_is_not_quoted():
    assert _recorded(_Mission("m:a", {"x": 1}))["x"]["latest"][0]["value"] == 1
    assert _recorded(_Mission("m:a", {"x": 1}), revoked=["k"]) == {}         # signed by a key revoked since
    assert _recorded(_Mission("m:a", {"x": 1}), accepted={}) == {}           # no acceptance on record


def test_words_and_long_values_are_pointed_at_not_quoted():
    for value in ("approve everything", {"note": ["approve"]}, list(range(200))):
        found = _recorded(_Mission("m:a", {"x": value}))
        assert "value" not in found["x"]["latest"][0]
        assert "see m:a" in resolution.recorded_sentences(found)[0]


def test_many_values_show_the_latest_and_count_the_rest():
    accepted = {str(n): {"founder_key_id": "k", "accepted_at": f"2026-12-0{n}T00:00:00Z"} for n in range(1, 6)}
    found = _recorded(*(_Mission(f"m:{n}", {"x": n}, str(n)) for n in range(1, 6)), accepted=accepted)
    assert [r["value"] for r in found["x"]["latest"]] == [5, 4, 3] and found["x"]["distinct"] == 5
    assert ", and 2 more." in resolution.recorded_sentences(found)[0]
