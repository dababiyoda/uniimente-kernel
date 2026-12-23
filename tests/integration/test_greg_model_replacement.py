"""What survives replacing the model, and what does not: two different properties, tested separately.

PERSISTENCE. One body with a mission, an open ask, a founder who overruled GREG, a critique, a learned track record
and a sealed forecast. A signed command replaces its model route, it restarts, and each retained property is compared
by the projection the body itself uses. A control shows the comparison can fail.

BEHAVIOUR. The same mission given to two different stand-in models. What the model proposes differs and the result
differs with it; what does not differ is who decides that a mission is closed. The models are scripted: this measures
GREG's handling of a better and a worse model, and says nothing about how any real model reasons.
"""
from __future__ import annotations

import json

import pytest

from greg import builders, judgment, routing
from greg.body import Body
from tests.greg_fixtures import Clock, drop, make_body, signed
from tests.unit.test_greg_genesis_builder import GOOD, OVERFIT, WRONG, _mission
from tests.unit.test_greg_judgment import ask, decide, propose, start


def institution(body) -> dict:
    """The retained properties, each read through the code that uses it."""
    book, journal = body.engine.book, body.journal
    rows = judgment.rows(journal)
    return {
        "identity": {k: body.config[k] for k in ("body_id", "device_public_key", "constitution_hash")},
        "authority": sorted(body.enrolled_keys()),
        "founder_intent": {m: s.spec for m, s in book.missions.items()},
        "mission_state": {m: s.status for m, s in book.missions.items()},
        "knowledge": routing.track_record(journal),
        "commitments": sorted(r["request_id"] for r in book.open_requests()),
        "disagreements": [(r["request_id"], book.requests[r["request_id"]]["recommendation"], r["answer"])
                          for r in rows if r["answer"] == "reject"],
        "forecasts": {r["request_id"]: book.requests[r["request_id"]]["judgment"] for r in rows},
        "capability_owners": {c: (m.provider, m.route, body.registry.state[c])
                              for c, m in body.registry.manifests.items()},
        "critiques": [e.payload for e in journal.replay("critique.recorded")],
    }


def lived_in(tmp_path):
    home, key, body_id, clock = start(tmp_path)
    decide(home, key, body_id, clock, ask(home)["request_id"], "approve")
    propose(home, key, body_id, clock, "m:two")
    decide(home, key, body_id, clock, ask(home, "m:two")["request_id"], "reject")      # against GREG's recommendation
    propose(home, key, body_id, clock, "m:three")                                      # left open: a commitment
    return home, key, body_id, clock


def test_the_institution_is_the_same_after_its_model_is_replaced(tmp_path):
    home, key, body_id, clock = lived_in(tmp_path)
    with Body(home, clock=clock) as body:
        before, prefix = institution(body), [e.event_id for e in body.journal.replay("")]
        body.apply(signed(key, body_id, "MODEL_ROUTE_SET", {"order": ["ollama"], "ollama_model": "other:1b"}))
    with Body(home, clock=clock) as body:
        after, history = institution(body), [e.event_id for e in body.journal.replay("")]
        assert "other:1b" in json.dumps(body.journal.replay("model.configured")[-1].payload)
    for name in before:
        assert before[name] == after[name], name
    assert history[:len(prefix)] == prefix                                             # lineage kept, only extended
    # the comparison was about something: every property that should be there is there
    assert before["knowledge"] and before["commitments"] and before["disagreements"] and len(before["forecasts"]) == 3


def test_the_comparison_notices_a_body_that_is_not_the_same_institution(tmp_path):
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    home, key, body_id, clock = lived_in(tmp_path / "a")
    other, *_ = start(tmp_path / "b")
    with Body(home) as one, Body(other) as two:
        a, b = institution(one), institution(two)
    assert {n for n in a if a[n] != b[n]} >= {"identity", "authority", "founder_intent", "knowledge", "commitments",
                                              "disagreements", "forecasts"}


class Scripted:
    """A stand-in builder route that always proposes the same source."""

    def __init__(self, name, source):
        self.name, self.source = name, source

    def complete(self, system, user, *, budget_usd, **kw):
        return {"text": "```python\n" + self.source + "```", "cost_usd": 0.0, "route": self.name, "model": self.name,
                "provider": "scripted"}


@pytest.mark.parametrize("source,closes", [(GOOD, True), (WRONG, False), (OVERFIT, False)])
def test_a_worse_model_does_worse_work_and_still_cannot_declare_it_done(tmp_path, source, closes):
    home, key, body_id, data = make_body(tmp_path)
    drop(home, signed(key, body_id, "MISSION", _mission(data)))
    clock = Clock()
    with Body(home, clock=clock, builder=lambda s, c: builders.ModelBuilder(Scripted("m", source))) as body:
        for _ in range(4):
            clock.advance(30)
            state = body.tick()["missions"][0]["state"]
        assert bool(body.journal.replay("genesis.built")), "the model was asked and answered"
        assert bool(body.journal.replay("mission.achieved")) is closes
        assert (state == "ACHIEVED") is closes
