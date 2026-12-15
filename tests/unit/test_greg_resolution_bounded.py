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


def _run(bounds=None, *, supply=None):
    from greg.body import Body
    from tests.greg_fixtures import Clock, drop, make_body, mission, signed
    home, key, body_id, _ = make_body(Path(tempfile.mkdtemp(prefix="resolution-bounded-")))
    drop(home, signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": "cognition.queue_erlang"}),
         name="a0-attach.json")
    compile_ = {"geometry": {"geometry": "prediction"}, "data": dict(QUEUE)}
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
    drop(home, signed(key, body_id, "MISSION", spec), name="z-mission.json")
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        for _ in range(3):
            body.tick()
            clock.advance(31)
        asks = [e.payload for e in body.journal.replay("decision.requested")]
        ask = next(a for a in asks if a.get("prepared_command"))
        out = {"asks": asks, "ask": ask}
        if supply is not None:
            successor = json.loads(json.dumps(ask["prepared_command"]["body"]))
            for s in ask["prepared_command"]["founder_supplies"]:
                node = successor
                for k in s["path"][:-1]:
                    node = node[k]
                node[s["path"][-1]] = supply
            drop(home, signed(key, body_id, "MISSION", successor), name="zz-founder.json")
            for _ in range(4):
                body.tick()
                clock.advance(31)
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
