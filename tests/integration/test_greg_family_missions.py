"""P5 integrated mission value: one founder-signed mission per executable family closes through the real body."""
import pytest

pytest.importorskip("z3")
pytest.importorskip("ortools")

from greg.body import Body  # noqa: E402
from greg.cognition import family_bench as fb  # noqa: E402
from greg.cognition.settlement import competence  # noqa: E402
from tests.greg_fixtures import Clock, drop, make_body, mission, signed  # noqa: E402
from tests.unit.test_greg_family_bench import first_answered  # noqa: E402


def test_every_family_closes_a_signed_read_only_mission_and_settles_once(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    for family in fb.FAMILIES:
        op, data, _ = first_answered(family)
        step = {"capability": "cognition.solve", "target": f"cognition:{family}",
                "params": {"problem_id": f"family:{family}", "operation": op, "data": data}}
        spec = mission(f"m:family-{family}", checks=[{
            "check_id": "answered", "description": f"a verified {family} answer", "sensor": step,
            "predicate": {"op": "equals", "field": "abstention_state", "value": "NONE"}}],
            strategies=[{"action_id": "solve", **step, "advances": ["answered"], "rationale": f"run {family}"}],
            capabilities=["cognition.solve"], targets=("cognition:*",), ceiling="read_only")
        drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        states = {}
        for _ in range(12):
            for m in body.tick()["missions"]:
                states[m["mission_id"]] = m["state"]
            clock.advance(31)
            if len(states) == len(fb.FAMILIES) and set(states.values()) == {"ACHIEVED"}:
                break
        assert states == {f"m:family-{f}": "ACHIEVED" for f in fb.FAMILIES}, states
        verdicts = {}
        for e in body.journal.replay("mission.appraised"):
            verdicts[e.payload["mission_id"]] = e.payload["verdict"]
        assert set(verdicts.values()) == {"VERIFIED"} and len(verdicts) == len(fb.FAMILIES)
        methods = {k[0] for k in competence(body.journal)}
        assert methods == {f"cognition.{f}" for f in fb.FAMILIES}, methods
        receipts = [r.payload["result"].get("output") for r in body.ledger.by_type("receipt")]
        assert all(r.get("authority_created") is False for r in receipts if isinstance(r, dict) and "method" in r)
