"""A routing outcome is recorded once per receipted execution; a material change supersedes it, wording churn does not.

Found while building Mission G on a real Body (draft #435, G.G5): ``_record_routing_outcomes`` re-recorded
``routing.outcome`` under the execution's fact identity on every tick, with the blame's wording taken from the
latest observation. A second, differently worded record raised EventError ("fact identity reused with different
content") out of ``Body.tick`` and stopped a ``greg run`` Body.

#435's repair kept the first record and dropped every later one. Founder directive 2026-12-15, section VII: "It must
not conceal a materially changed outcome, a newly discovered contradiction, or a later evidence correction. Use
explicit supersession or correction semantics for genuine changes." The rule here (``greg.routing.material``):

- identical outcome: recorded once (the journal's own idempotence);
- the same verdict, capability, receipt and blamed check with only the observation's wording changed: not material,
  nothing new is recorded;
- anything else (the blame moves to another check, the verdict or capability differs): a revision is appended that
  names the record it ``supersedes`` (the ``cognition.settled`` revision pattern), and only the current record of an
  execution counts in routing and autonomy.
"""
from __future__ import annotations

from greg import autonomy, routing
from greg.body import Body
from tests.greg_fixtures import Clock, drop, make_body, mission, note_check, signed, workspace, write_strategy


def _ticks(body, clock, n):
    for _ in range(n):
        body.tick()
        clock.advance(30)


def test_wording_churn_is_recorded_once_and_the_body_keeps_running(tmp_path):
    """The #435 reproduction: steps that each move one check part way. Fails on 6cc647ac with EventError."""
    home, key, body_id, _ = make_body(tmp_path)
    ws = workspace(home, "m:steps")
    check = note_check("all", ws / "n.txt", "abc")
    check["predicate"] = {"op": "equals", "field": "text", "value": "abc"}
    strategies = [write_strategy(f"s{i}", "n.txt", text, ["all"]) for i, text in enumerate(("a", "ab", "abc"))]
    drop(home, signed(key, body_id, "MISSION", mission("m:steps", checks=[check], strategies=strategies,
                                                       capabilities=["fs.read", "fs.write"],
                                                       targets=("fs:*", "workspace:*"))))
    clock = Clock()
    with Body(home, clock=clock) as body:
        _ticks(body, clock, 12)              # raised EventError at the second blamed step on 6cc647ac
        events = [e for e in body.journal.replay("routing.outcome") if e.payload["mission_id"] == "m:steps"]
        assert body.appraise("m:steps")["verdict"] == "VERIFIED"
        assert routing.track_record(body.journal)["fs.write"]["ineffective"] == 2
    assert (ws / "n.txt").read_text() == "abc"
    assert sorted(e.payload["action_id"] for e in events) == ["s0", "s1"]     # one each
    assert not [e for e in events if "supersedes" in e.payload]              # churn is not a revision


def test_a_moved_blame_is_kept_as_a_revision_that_supersedes_and_counts_once(tmp_path):
    """One execution blamed for check A, then (A fixed by another step, B still failing) for check B.

    On 6cc647ac the second blame raised EventError; with #435's repair it was dropped and the retained record kept
    naming A, a check that passes. Here it is appended as a revision of the first record."""
    home, key, body_id, _ = make_body(tmp_path)
    ws = workspace(home, "m:moved")
    b = note_check("b", ws / "a.txt", "B")               # observed first: no strategy ever writes a B
    a = note_check("a", ws / "a.txt", "A")
    a["predicate"] = {"op": "equals", "field": "text", "value": "A"}
    strategies = [write_strategy("wide", "a.txt", "zzz", ["b", "a"]),       # advances both, changes neither
                  write_strategy("fix_a", "a.txt", "A", ["a"])]
    drop(home, signed(key, body_id, "MISSION", mission("m:moved", checks=[b, a], strategies=strategies,
                                                       capabilities=["fs.read", "fs.write"],
                                                       targets=("fs:*", "workspace:*"))))
    clock = Clock()
    with Body(home, clock=clock) as body:
        _ticks(body, clock, 12)              # raised EventError when the blame moved, on 6cc647ac
        events = [e for e in body.journal.replay("routing.outcome") if e.payload["mission_id"] == "m:moved"]
        wide = [e for e in events if e.payload["action_id"] == "wide"]
        assert (ws / "a.txt").read_text() == "A"
        assert len(wide) == 2, [e.payload["reason"] for e in wide]
        first, revision = wide
        assert routing.material(first.payload)[-1] == "a" and routing.material(revision.payload)[-1] == "b"
        assert "supersedes" not in first.payload                      # the first record keeps its original shape
        assert revision.payload["supersedes"] == first.event_id       # the correction names what it corrects
        assert revision.causal_parent == first.event_id
        assert revision.payload["receipt"] == first.payload["receipt"]
        # the execution is counted once, by its current record
        current = routing.current_outcomes(body.journal)
        assert [e.event_id for e in current if e.payload["action_id"] == "wide"] == [revision.event_id]
        assert routing.track_record(body.journal)["fs.write"]["ineffective"] == 1
        # autonomy names the current record as evidence, at the place the run was first judged ineffective
        found = [f for f in autonomy.failures(body.journal) if f["run"].payload["action_id"] == "wide"]
        assert [f["evidence"] for f in found] == [revision.event_id]
        assert found[0]["at"] == body.journal.positions("")[first.event_id]
    # restart: the fold re-derives the same blame, which the revision already records
    with Body(home, clock=clock) as body:
        _ticks(body, clock, 3)
        assert len([e for e in body.journal.replay("routing.outcome") if e.payload["action_id"] == "wide"]) == 2


def test_materiality_is_verdict_capability_receipt_and_blamed_check_not_wording():
    base = {"mission_id": "m", "action_id": "s", "capability": "fs.write", "verdict": "ineffective",
            "receipt": "r1", "reason": "executed but all still failing: text 'a' != 'abc'"}
    churn = {**base, "reason": "executed but all still failing: text 'ab' != 'abc'"}
    assert routing.material(base) == routing.material(churn)
    for changed in ({**base, "reason": "executed but other still failing: text 'a' != 'abc'"},
                    {**base, "verdict": "effective"}, {**base, "capability": "fs.other"}, {**base, "receipt": "r2"}):
        assert routing.material(base) != routing.material(changed)
    # a reason that names no check in the engine's one form (truncated or foreign) is material word for word
    odd = {**base, "reason": "executed but " + "x" * 290}
    assert routing.material(odd) != routing.material({**odd, "reason": odd["reason"] + "y"})
    # a supersedes link is bookkeeping, not content
    assert routing.material({**churn, "supersedes": "e1"}) == routing.material(base)


def test_current_outcomes_keeps_legacy_records_and_drops_only_superseded_ones():
    class E:
        def __init__(self, event_id, payload):
            self.event_id, self.payload = event_id, payload

    class J:
        def __init__(self, events):
            self.events = events

        def replay(self, prefix=""):
            return list(self.events)

    legacy = [E("l1", {"mission_id": "m", "action_id": "f", "capability": None, "verdict": "ineffective",
                       "receipt": None, "reason": "executed but c still failing: x"}),
              E("l2", {"mission_id": "m", "action_id": "f", "capability": None, "verdict": "ineffective",
                       "receipt": None, "reason": "executed but c still failing: y"})]
    first = E("a", {"mission_id": "m", "action_id": "s", "capability": "fs.write", "verdict": "ineffective",
                    "receipt": "r", "reason": "executed but A still failing: x"})
    rev = E("b", {**first.payload, "reason": "executed but B still failing: x", "supersedes": "a"})
    assert [e.event_id for e in routing.current_outcomes(J(legacy + [first, rev]))] == ["l1", "l2", "b"]
