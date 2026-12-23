"""How much a changed premise moves what rests on it (greg/impact.py): exact recomputation, no invented scores.

Scenarios run on a real Journal and ledger with the real solvers; the last runs signed missions on a real body.
"""
from __future__ import annotations

import pytest

from greg import corrections, impact
from provenance.ledger import sha256_json
from tests.unit.test_greg_evidence_corrections import World, file_read, run, sha

LINEAR = "cap * 4 + 20"                          # 50 -> 220, 30 -> 140
FLAT = "(cap - 50) * (cap - 30) + 220"           # 50 -> 220, 30 -> 220


def stock(path, capacity):
    """A reading whose source carries a number."""
    return {"path": path, "sha256": sha(str(capacity)), "capacity": capacity}


def solve(params):
    from greg.cognition.cortex import reason, registry_view
    return reason(params, registry=registry_view(), trusted_clock=True)


@pytest.fixture(scope="module", autouse=True)
def solvers_loaded():
    """A cold machine loads the solver libraries during the first solve, which can use up its 5-second limit; a
    scenario would then start from an answer that was never given."""
    for params in (request("warm", 1), repack(10)):
        solve({**params, "geometry": {"latency_limit": 30}})


def request(name, capacity, expression=LINEAR):
    return {"problem_id": name, "operation": "calculate",
            "data": {"expression": expression, "variables": {"cap": capacity}}}


def repack(total):
    """The largest x + y within a total, each at most 5: any total of 10 or more gives 10."""
    return {"problem_id": "repack", "operation": "optimize", "data": {
        "variables": {"x": [0, 5], "y": [0, 5]},
        "constraints": [{"coefficients": {"x": 1, "y": 1}, "op": "<=", "rhs": total}],
        "objective": {"coefficients": {"x": 1, "y": 1}, "sense": "max"}}}


class Chain(World):
    """m:plan's check reads a capacity, an action computes a total from it, a second action optimises within that total,
    and a last check reads the total."""

    def __init__(self, floor=100, capacity=50, expression=LINEAR, field="output.numerator"):
        super().__init__()
        ref = {"action_id": "pack", "field": field, "type": "integer"}

        def check(cid, cap, params, pred):
            return {"check_id": cid, "sensor": {"capability": cap, "params": params}, "predicate": pred}
        gte = {"op": "gte", "field": "capacity", "value": 1}
        spec = {"mission_id": "m:plan", "success_checks": [
            check("cap", "table.read", {"path": "/cap"}, gte),
            check("total", "pipeline.inspect", ref, {"op": "gte", "field": "value", "value": floor})],
            "strategies": [
                {"action_id": "pack", "capability": "cognition.solve", "params": request("pack", 0, expression),
                 "bind": [{"param": "data.variables.cap", "from": {"check_id": "cap", "field": "capacity"},
                           "type": "integer"}]},
                {"action_id": "repack", "capability": "cognition.solve",
                 "params": repack({"$from_action": ref})},
                {"action_id": "note", "capability": "fs.write", "params": {"content": {"$from_action": ref}}}]}
        self.journal.record("mission.registered", {"mission_id": "m:plan", "spec": spec, "command_digest": "sha256:x"},
                            key="m:plan")
        self.mission("m:w", ("w", "table.read", {"path": "/cap"}, {**gte, "value": 2}))
        self.cap = self.read("m:plan", "cap", stock("/cap", capacity), capability="table.read")
        self.packed = solve(request("pack", capacity, expression))
        self.pack = self.act("pack", self.packed, bindings=[
            {"param": "data.variables.cap", "from_check": "cap", "from_receipt": self.cap, "field": "capacity",
             "value_sha256": sha256_json({"v": capacity})}])
        self.ref, self.total = ref, self.packed
        for part in field.split("."):
            self.total = self.total[part]

    def act(self, action_id, output, **links):
        self.n += 1
        receipt = self.ledger.append("receipt", {"action_id": action_id, "result": {"output": output}}).hash
        self.record("mission.action", {"mission_id": "m:plan", "action_id": action_id, "receipt": receipt,
                                       "status": "DONE", "scope_digest": "sha256:" + action_id, **links},
                    key=["m:plan", action_id, self.n])
        return receipt

    def link(self):
        return [{**self.ref, "mission_id": "m:plan", "receipt": self.pack, "value_digest": sha256_json(self.total)}]

    def finish(self, *extra):
        total = self.read("m:plan", "total", {"available": True, "value": self.total, "bindings": []},
                          capability="pipeline.inspect")
        self.achieve("m:plan", self.cap, total, *extra)

    def change(self, capacity):
        self.read("m:w", "w", stock("/cap", capacity), capability="table.read")
        self.tick()

    def assess(self):
        before = len(self.ledger.records)
        report = impact.assess(self.journal, solve=solve)
        assert len(self.ledger.records) == before and report["recorded"] is False      # nothing is written
        assert report["authority_created"] is False
        return report


def test_a_chain_is_followed_exactly_and_the_deciding_check_is_judged_again():
    w = Chain(floor=200)
    w.act("repack", solve(repack(w.total)), input_bindings=w.link())
    w.finish()
    w.change(30)
    r = w.assess()
    [cause] = r["causes"]
    assert {v["field"] for v in cause["premise"]["values"]} == {"capacity", "sha256"}
    acts = {a["action_id"]: a for a in r["actions"]}
    [value] = [v for v in acts["pack"]["answer"]["values"] if v["field"] == "numerator"]
    assert (value["before"], value["after"]) == (220, 140)
    assert value["relative"] == pytest.approx(80 / 220)
    assert acts["repack"]["inputs"]["values"] == [{"field": "data.constraints[0].rhs", "before": 220, "after": 140,
                                                   "change": -80, "relative": pytest.approx(80 / 220)}]
    assert acts["repack"]["effect"] == "UNCHANGED"                 # both totals allow 10: the change stops here
    [claim] = r["claims"]
    assert claim["effect"] == "FLIPPED" and r["counts"]["FLIPPED"] == 1
    assert {c["check_id"]: c["with_the_corrected_premise"] for c in claim["checks"]} == {"cap": "TRUE",
                                                                                              "total": "FALSE"}


def test_a_change_that_does_not_reach_the_answer_is_unchanged_and_the_mark_stays():
    w = Chain(floor=200, expression=FLAT)
    w.finish()
    w.change(30)                                                   # the total is 220 at 30 as at 50
    r = w.assess()
    [pack] = r["actions"]
    assert pack["effect"] == "UNCHANGED" and pack["inputs"]["changed"] == 1 and r["recomputations"] == 2
    assert r["claims"][0]["effect"] == "MOVED"                     # its own capacity reading moved; no check failed
    assert w.state("m:plan")["state"] == "NEEDS_REVIEW"            # sizing is not requalification


def test_the_latest_corrected_reading_is_used_when_the_source_moves_twice():
    w = Chain()
    w.finish()
    w.change(30)
    w.change(10)
    r = w.assess()
    [cap] = [v for v in r["causes"][0]["premise"]["values"] if v["field"] == "capacity"]
    assert cap["after"] == 10


def test_an_action_on_the_world_is_unsized_never_zero_and_so_is_what_rests_on_it():
    w = Chain()
    w.act("note", {"written": True}, input_bindings=w.link())
    w.mission("m:x")
    later = w.read("m:plan", "cap", stock("/other", 1), capability="table.read")     # a world reading after the write
    w.finish(later)
    w.change(30)
    r = w.assess()
    acts = {a["action_id"]: a for a in r["actions"]}
    assert acts["note"]["effect"] == "UNSIZED" and "acts on or reads the world" in acts["note"]["why"]
    assert r["claims"][0]["effect"] == "UNSIZED" and r["claims"][0]["unsized"]


def test_a_reading_taken_before_an_action_on_the_world_is_not_blamed_on_it():
    w = Chain()
    w.mission("m:x")
    earlier = w.read("m:plan", "cap", stock("/other", 1), capability="table.read")
    w.act("note", {"written": True}, input_bindings=w.link())
    w.finish(earlier)
    w.change(30)
    assert w.assess()["claims"][0]["effect"] == "MOVED"


def test_a_withdrawn_source_has_no_corrected_value_and_everything_on_it_is_unsized():
    w = Chain()
    w.finish()
    w.read("m:w", "w", {"path": "/cap", "exists": False}, capability="table.read")
    w.tick()
    r = w.assess()
    assert r["causes"][0]["class"] == "SOURCE_RETRACTED" and "gone" in r["causes"][0]["no_corrected_value"]
    assert {x["effect"] for x in r["actions"] + r["claims"]} == {"UNSIZED"} and r["recomputations"] == 0


def test_a_rejection_names_no_right_value():
    w = Chain()
    w.finish()
    [achieved] = w.journal.replay("mission.achieved")
    w.record("critique.recorded", {"target_event_id": achieved.event_id, "verdict": "reject", "text": "no"}, key=["c"])
    w.tick()
    r = w.assess()
    assert {c["class"] for c in r["causes"]} == {"FOUNDER_REJECTED"}
    assert all("not what the right value is" in c["no_corrected_value"] for c in r["causes"])
    assert {c["effect"] for c in r["claims"]} == {"UNSIZED"}


def test_a_binding_that_cannot_be_reproduced_is_unsized():
    w = Chain()
    link = [{**w.link()[0], "value_digest": "sha256:" + "0" * 64}]
    w.act("repack", solve(repack(w.total)), input_bindings=link)
    w.finish()
    w.change(30)
    acts = {a["action_id"]: a for a in w.assess()["actions"]}
    assert acts["repack"]["effect"] == "UNSIZED" and "cannot be reproduced" in acts["repack"]["why"]
    assert acts["pack"]["effect"] == "MOVED"


def test_a_signed_binding_whose_recorded_value_does_not_match_is_unsized():
    w = Chain()
    w.act("pack", w.packed, bindings=[{"param": "data.variables.cap", "from_check": "cap", "from_receipt": w.cap,
                                       "field": "capacity", "value_sha256": sha256_json({"v": 51})}])
    w.finish()
    w.change(30)
    first, second = sorted(w.assess()["actions"], key=lambda a: a["effect"])
    assert first["effect"] == "MOVED" and second["effect"] == "UNSIZED" and "cannot be reproduced" in second["why"]


def test_a_refuted_or_missing_recomputation_is_unsized():
    w = Chain()
    w.finish()
    w.change(30)
    for broken in (lambda p: {"output": None, "abstention_state": "ABSTAIN"},
                   lambda p: {"output": {"numerator": 1}, "evaluator_result": {"verdict": "REFUTED"}}):
        r = impact.assess(w.journal, solve=broken)
        assert r["actions"][0]["effect"] == "UNSIZED" and r["claims"][0]["effect"] == "UNSIZED"


@pytest.mark.parametrize("capacity", (10 ** 13, 10 ** 400))
def test_a_corrected_value_the_method_cannot_take_is_unsized(capacity):
    """The method refuses the request itself: a report on every other change must not end there."""
    w = Chain()
    w.finish()
    w.change(capacity)
    r = w.assess()
    assert {x["effect"] for x in r["actions"] + r["claims"]} == {"UNSIZED"}
    assert "cannot take these inputs" in r["actions"][0]["why"]


def test_the_recomputation_limit_leaves_the_rest_unsized(monkeypatch):
    monkeypatch.setattr(impact, "MAX_RUNS", 1)
    w = Chain()
    w.finish()
    w.change(30)
    r = w.assess()
    assert r["actions"][0]["effect"] == "UNSIZED" and "limit of 1" in r["actions"][0]["why"]


def test_an_action_that_bound_an_earlier_reading_of_the_same_bytes_is_reached():
    """A closure cites the last reading of a check; the action bound an earlier one."""
    w = Chain(floor=200)
    first = w.cap
    w.cap = w.read("m:plan", "cap", stock("/cap", 50), capability="table.read")
    w.finish()
    w.change(30)
    [correction] = [e.payload for e in w.journal.replay("evidence.correction")]
    assert correction["root"]["receipt"] == w.cap != first
    assert [a["action_id"] for a in correction["affected"]["actions"]] == ["pack"]
    assert w.assess()["claims"][0]["effect"] == "FLIPPED"


def test_a_text_edit_that_leaves_the_checked_phrase_is_told_from_one_that_removes_it():
    for text, effect in (("alpha v2", "MOVED"), ("omega", "FLIPPED")):
        w = World()
        pred = {"op": "contains", "field": "text", "value": "alpha"}
        w.mission("m:a", ("a", "fs.read", {"path": "/a"}, pred))
        w.mission("m:w", ("w", "fs.read", {"path": "/a"}, {**pred, "value": text}))
        w.achieve("m:a", w.read("m:a", "a", file_read("/a", "alpha v1")))
        w.read("m:w", "w", file_read("/a", text))
        w.tick()
        r = impact.assess(w.journal, solve=solve)
        assert r["claims"][0]["effect"] == effect


# -- defects an adversarial review reproduced on 3b20b3d1 --------------------------------------------------------

def _asked(before, after, capability="fs.search", **params):
    """m:a's claim rests on finding alpha in a file; a watcher then reads the changed file, asking ``params``."""
    w = World()
    found = {"op": "equals", "field": "found", "value": True}
    w.mission("m:a", ("a", "fs.search", {"path": "/a", "phrase": "alpha"}, found))
    w.mission("m:w", ("w", capability, {"path": "/a", **params}, found))
    w.achieve("m:a", w.read("m:a", "a", {"path": "/a", "sha256": sha(before), "found": True}, capability="fs.search"))
    w.read("m:w", "w", {"path": "/a", "sha256": sha(after), "found": True}, capability=capability)
    w.tick()
    return impact.assess(w.journal, solve=solve)


@pytest.mark.parametrize("capability,phrase", (("fs.search", "omega"), ("fs.read", "alpha")))
def test_a_reading_that_asked_something_else_is_not_the_corrected_value(capability, phrase):
    r = _asked("alpha", "omega", capability, phrase=phrase)
    assert r["claims"][0]["effect"] == "UNSIZED" and "same question" in r["causes"][0]["no_corrected_value"]
    assert _asked("alpha", "alpha and more", phrase="alpha")["claims"][0]["effect"] == "MOVED"


def test_a_reading_from_before_the_source_moved_again_is_not_the_corrected_value():
    w = Chain()
    w.finish()
    w.change(30)
    w.mission("m:v", ("v", "table.read", {"path": "/cap", "sheet": 2}, {"op": "exists", "field": "capacity"}))
    w.read("m:v", "v", stock("/cap", 7), capability="table.read")
    r = w.assess()
    assert "same question" in r["causes"][0]["no_corrected_value"] and r["claims"][0]["effect"] == "UNSIZED"


class Two(World):
    """An action multiplies two shortfalls: either source may move alone without changing the result."""

    def __init__(self):
        super().__init__()
        some = {"op": "exists", "field": "capacity"}
        params = {"problem_id": "m", "operation": "calculate", "data": {
            "expression": "10 - (10 - p) * (10 - c)", "variables": {}}}
        spec = {"mission_id": "m:two", "success_checks": [
            {"check_id": n, "sensor": {"capability": "table.read", "params": {"path": f"/{n}"}}, "predicate": some}
            for n in "pc"] + [{"check_id": "total", "sensor": {"capability": "pipeline.inspect", "params": {
                "action_id": "m", "field": "output.numerator", "type": "integer"}},
                "predicate": {"op": "gte", "field": "value", "value": 5}}],
            "strategies": [{"action_id": "m", "capability": "cognition.solve", "params": params, "bind": [
                {"param": f"data.variables.{n}", "from": {"check_id": n, "field": "capacity"}, "type": "integer"}
                for n in "pc"]}]}
        self.journal.record("mission.registered", {"mission_id": "m:two", "spec": spec, "command_digest": "sha256:x"},
                            key="m:two")
        self.mission("m:w", *[(n, "table.read", {"path": f"/{n}"}, some) for n in "pc"])
        reads = {n: self.read("m:two", n, stock(f"/{n}", 10), capability="table.read") for n in "pc"}
        params["data"]["variables"] = {"p": 10, "c": 10}
        out = solve(params)
        receipt = self.ledger.append("receipt", {"action_id": "m", "result": {"output": out}}).hash
        self.record("mission.action", {
            "mission_id": "m:two", "action_id": "m", "receipt": receipt, "status": "DONE", "bindings": [
                {"param": f"data.variables.{n}", "from_check": n, "from_receipt": reads[n], "field": "capacity",
                 "value_sha256": sha256_json({"v": 10})} for n in "pc"]}, key=["m:two", "m"])
        self.achieve("m:two", *reads.values(), self.read("m:two", "total", {"available": True, "value": 10},
                                                         capability="pipeline.inspect"))

    def change(self, *names):
        for n in names:
            self.read("m:w", n, stock(f"/{n}", 3), capability="table.read")
        self.tick()
        return impact.assess(self.journal, solve=solve)


def test_two_changes_that_flip_a_claim_only_together_are_applied_together():
    w = Two()
    r = w.change("p", "c")
    assert len(r["causes"]) == 2 and r["counts"] == {"FLIPPED": 1, "UNSIZED": 0, "MOVED": 0, "UNCHANGED": 0}
    [value] = [v for v in r["actions"][0]["answer"]["values"] if v["field"] == "numerator"]
    assert (value["before"], value["after"]) == (10, -39)
    first, second = w.causes()
    alone = impact.assess(w.journal, cause_id=first, solve=solve)          # asked by itself, it says what it leaves out
    assert alone["claims"][0]["effect"] == "MOVED" and alone["left_out_causes_on_these_claims"] == [second]


def test_a_reading_taken_before_the_action_is_not_blamed_on_it():
    r = Two().change("p")                                          # c was read before m ran, and m touches no world
    assert r["claims"][0]["effect"] == "MOVED" and "unsized" not in r["claims"][0]


def test_a_method_that_no_longer_gives_the_retained_answer_sizes_nothing():
    w = Chain(floor=200)
    w.finish()
    w.change(30)
    r = impact.assess(w.journal, solve=lambda p: {"output": {"numerator": 999}, "abstention_state": "NONE"})
    assert r["actions"][0]["effect"] == r["claims"][0]["effect"] == "UNSIZED"
    assert "no longer gives the retained answer" in r["actions"][0]["why"]


def test_a_run_that_only_ran_out_of_time_is_tried_once_more_with_the_longest_limit():
    def busy(limits, last):
        def run(params):
            limits.append(params.get("geometry", {}).get("latency_limit"))
            return solve(params) if limits[-1] == last else {
                "output": None, "abstention_state": "UNKNOWN", "missing_information": ["TIMEOUT"]}
        return run
    w = Chain()
    w.finish()
    w.change(30)
    limits = []
    assert impact.assess(w.journal, solve=busy(limits, 30.0))["claims"][0]["effect"] == "MOVED"
    assert limits == [None, 30.0, None, 30.0]                       # the old inputs, then the new
    limits = []
    r = impact.assess(w.journal, solve=busy(limits, "never"))       # still out of time: unknown, and no third try
    assert r["claims"][0]["effect"] == "UNSIZED" and limits == [None, 30.0]


def test_a_check_on_a_part_of_the_receipt_that_moves_while_the_answer_does_not():
    w = Chain(expression=FLAT, field="proof_artifact.variables.cap", floor=40)
    w.finish()
    w.change(30)
    r = w.assess()
    assert r["actions"][0]["effect"] == "UNCHANGED" and r["claims"][0]["effect"] == "FLIPPED"        # 30 < 40


def test_approvals_are_listed_with_the_effect_on_what_they_approved_and_never_judged():
    w = Chain()
    w.record("decision.requested", {"request_id": "req", "kind": "APPROVAL", "mission_id": "m:plan",
                                    "scope_digest": "sha256:pack", "evidence": {}}, key="req")
    w.finish()
    w.change(30)
    [d] = w.assess()["decisions"]
    assert d["request_id"] == "req" and d["approved_action_effect"] == "MOVED" and d["answered"] is None


@pytest.mark.parametrize("before,after,changed,largest", (
    ({"a": 1}, {"a": 1}, 0, None), ({"a": 100}, {"a": 101}, 1, 0.01), ({"a": 0}, {"a": 5}, 1, None),
    ({"a": True}, {"a": 1}, 1, None), ({"a": [1, 2]}, {"a": [1]}, 1, None), ({"a": "x"}, {"a": "y"}, 1, None),
    ({"a": -4.0, "b": 10}, {"a": -2.0, "b": 11}, 2, 0.5)))
def test_differences_are_counted_and_sized(before, after, changed, largest):
    d = impact.difference(before, after)
    assert d["changed"] == changed and d["largest_relative"] == (None if largest is None else pytest.approx(largest))


def test_an_unknown_cause_is_refused_and_a_requalified_one_is_shown_only_by_name():
    w = Chain()
    w.finish()
    w.change(30)
    [cid] = w.causes()
    with pytest.raises(impact.UnknownCause):
        impact.assess(w.journal, cause_id="cause-none", solve=solve)
    w.record("evidence.requalified", {"cause_id": cid, "root": w.cap, "by": {"receipt": w.cap}},
             key=[cid, "requalified"])
    assert impact.assess(w.journal, solve=solve)["claims"] == []
    assert impact.assess(w.journal, cause_id=cid, solve=solve)["claims"][0]["mission_id"] == "m:plan"


def test_on_a_real_body_a_signed_chain_is_recomputed_and_the_cli_reports_it(tmp_path, capsys):
    from greg.body import Body
    from tests.greg_fixtures import Clock, drop, make_body, mission, signed
    docs = tmp_path / "docs"
    docs.mkdir()
    a = docs / "a.txt"
    a.write_text("x" * 50)                                          # its size is the number the plan uses
    (tmp_path / "body").mkdir()
    home, key, body_id, _ = make_body(tmp_path / "body", read_roots=[docs])

    def spec(mid, size, *, plan=False):
        size_check = {"check_id": "size", "description": "size", "sensor": {"capability": "fs.read", "target": "fs:a",
                      "params": {"path": str(a)}}, "predicate": {"op": "gte", "field": "bytes", "value": size}}
        checks, strategies = [size_check], []
        if plan:
            ref = {"action_id": "pack", "field": "output.numerator", "type": "integer"}
            checks.append({"check_id": "total", "description": "total", "sensor": {
                "capability": "pipeline.inspect", "target": "pipeline:pack", "params": ref},
                "predicate": {"op": "gte", "field": "value", "value": 200}})
            params = request("pack", 0)
            del params["data"]["variables"]["cap"]                  # bound below: one source per parameter
            strategies = [{"action_id": "pack", "capability": "cognition.solve", "target": "cognition:pack",
                           "params": params, "requires": ["size"], "advances": ["total"],
                           "rationale": "pack",
                           "bind": [{"param": "data.variables.cap", "from": {"check_id": "size", "field": "bytes"},
                                     "type": "integer"}]}]
        return mission(mid, checks=checks, strategies=strategies, ceiling="read_only",
                       capabilities=["fs.read", "pipeline.inspect", "cognition.solve"],
                       targets=("fs:*", "pipeline:pack", "cognition:pack"))
    clock = Clock()
    drop(home, signed(key, body_id, "MISSION", spec("m:plan", 1, plan=True)))
    with Body(home, clock=clock) as body:
        body.boot()
        run(body, clock, ["m:plan"], n=12)
        assert body.engine.book.missions["m:plan"].status == "ACHIEVED"
        a.write_text("x" * 30)
        drop(home, signed(key, body_id, "MISSION", spec("m:watch", 2)))
        run(body, clock, ["m:watch"], n=12)
        report = impact.assess(body.journal)
    [value] = [v for v in report["actions"][0]["answer"]["values"] if v["field"] == "numerator"]
    assert (value["before"], value["after"]) == (220, 140)
    assert report["claims"][0]["mission_id"] == "m:plan" and report["claims"][0]["effect"] == "FLIPPED"
    from greg import cli
    assert cli.main(["--home", str(home), "cognition", "impact"]) == 0
    import json
    shown = json.loads(capsys.readouterr().out)
    assert shown["claims"][0]["effect"] == "FLIPPED" and shown["authority_created"] is False
