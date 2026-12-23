"""Mission L (whole-machine comprehension): one founder-signed mission traced through all nine links in one run.

Directive 2026-10-13 section 33, Mission L: "From the founder interface, trace a single mission through:
Goal -> Mind -> Organs -> Body -> Action -> Evidence -> Outcome -> Learning -> Updated Goal." The per-link owners,
code paths and proofs are in acceptance/missions.json (Mission L trace). This test runs them as one chain:

- Goal: a founder-signed GOAL is admitted onto the Body ledger and binds the mission;
- Mind: the mission's `think` step runs bounded formal cognition (cognition.seed.solve) and its receipt answers;
- Organs: its `assess` step runs RailScout and WealthMachine through venture.assess (the stand-in organs of
  tests/unit/test_greg_ventures.py, with the real organs' entry points) and delivers one memo;
- Body and Action: every step is dispatched by the one mission engine through the one Consequence Gate, and
  the out-of-cone ship waits for the founder's signed approve;
- Evidence: every action is receipted on the hash-chained ledger;
- Outcome: the separate-process appraiser verifies the mission's closure;
- Learning: the appraiser's VERIFIED verdict, not the act alone, credits each capability the mission used in
  routing knowledge (greg/routing.py, which ranks the next mission's strategies); the same acts appraised
  REFUTED credit nothing;
- Updated Goal: after the outcome, the goal's active node is recalculated;
- and `greg foundry trace --mission` (the founder interface) shows the chain: the founder's approve answers
  the ask before the approved write, and the block is attributed to the capability it waited on.

In-process Body with a deterministic clock (SANDBOX tier); the founder key is a per-test key, not Alfonso's.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

from greg import cli, goal_gravity as gg, routing
from greg.body import Layout
from tests.unit.test_greg_cognition_seed_path import estimation, problem
from tests.unit.test_greg_goal_gravity import MID, World, expected_w2_request
from tests.unit.test_greg_ventures import organs  # noqa: F401  (pytest fixture: stand-in organs under data/)
from tests.greg_fixtures import mission, note_check, write_strategy

PID = "whole-machine"


class WholeWorld(World):
    """The Mission F world, whose mission also thinks (Mind) and assesses a venture (Organs)."""

    def __init__(self, tmp, organ_params):
        super().__init__(tmp)
        self.organ_params = organ_params

    def mission_spec(self, **kw):
        cognition_target = "cognition:" + PID
        think = {"action_id": "think", "capability": "cognition.seed.solve", "target": cognition_target,
                 "params": {"problem": problem("estimation", estimation(), name=PID)}, "advances": ["answered"],
                 "rationale": "smallest eligible bounded method, typed proof, independent checks"}
        assess = {"action_id": "assess", "capability": "venture.assess", "params": dict(self.organ_params),
                  "target": "deliver:ventures", "advances": ["assessed"],
                  "rationale": "run both organs read-only on source bytes; deliver one memo"}
        checks = [
            {"check_id": "answered", "description": "the bounded computation is answered",
             "sensor": {"capability": "cognition.status", "target": cognition_target, "params": {"problem_id": PID}},
             "predicate": {"op": "equals", "field": "answered", "value": True}},
            {"check_id": "assessed", "description": "a venture memo exists for this signal",
             "sensor": {"capability": "venture.status", "target": "deliver:ventures",
                        "params": {"manifest": self.organ_params["manifest"]}},
             "predicate": {"op": "equals", "field": "assessed", "value": True}},
            note_check("c", self.ws / "c.txt", "ok"), note_check("d", self.ws / "d.txt", "shipped")]
        return mission(MID, checks=checks,
                       strategies=[think, assess, write_strategy("w", "c.txt", "ok", ["c"]),
                                   write_strategy("w2", "d.txt", "shipped", ["d"])],
                       capabilities=["fs.read", "fs.write", "cognition.seed.solve", "cognition.status",
                                     "venture.assess", "venture.status"],
                       targets=("fs:*", "workspace:c.txt", cognition_target, "deliver:ventures"),
                       closure={"kind": "infinite", "ladder": [["answered", "assessed", "c"], ["d"]],
                                "cadence_seconds": 86400}, **kw)


class Reappraised:
    """The retained journal with every appraisal turned REFUTED on the re-observed world: a contrast only."""

    def __init__(self, journal):
        self.journal = journal

    def replay(self, prefix):
        events = self.journal.replay(prefix)
        if prefix != "mission.appraised":
            return events
        return [SimpleNamespace(payload={**e.payload, "verdict": "REFUTED",
                                         "checks": {**e.payload["checks"], "world_reobserved": False}}) for e in events]


def founder_trace(spans: list[dict], rid: str, shipped_receipt: str, *, blocked: bool | None = True) -> bool:
    """The founder's decision in the trace: asked (for fs.write), answered approve with a latency, then the approved
    write. Returns whether the mission recorded a block on the ask.

    The goal asks for this move ahead of the mission loop (MissionEngine.request_decision; one scope, one request,
    whichever path asks first). When the founder answers before the loop reaches the move, the loop finds the scope
    approved and never blocks; when the loop gets there first, it blocks on the open ask. ``blocked=True`` requires
    the block (a ticked body, whose order is fixed), ``None`` accepts either order (a body process racing the
    founder's answer: 1 run in 10 here, and job 1 on #295 at d0bf3c74), and a block that is recorded must lie
    between the ask and the answer and name what it awaited."""
    [asked] = [i for i, s in enumerate(spans) if s["kind"] == "decision.requested" and s["request_id"] == rid]
    [answered] = [i for i, s in enumerate(spans) if s["kind"] == "decision.answered" and s["request_id"] == rid]
    [shipped] = [i for i, s in enumerate(spans) if s["kind"] == "mission.action" and s["receipt"] == shipped_receipt]
    assert spans[asked]["capability"] == "fs.write", spans[asked]                      # what the founder approved
    assert spans[answered]["answer"] == "approve", spans[answered]
    assert spans[answered]["latency_s"] is not None and spans[answered]["latency_s"] >= 0, spans[answered]
    assert asked < answered < shipped, [s["kind"] for s in spans]
    blocks = [i for i, s in enumerate(spans) if s["kind"] == "mission.blocked"]
    assert len(blocks) <= 1, [s["kind"] for s in spans]
    if blocked is not None:
        assert bool(blocks) == blocked, [s["kind"] for s in spans]
    for i in blocks:
        assert asked < i < answered, [s["kind"] for s in spans]                         # it waited on this ask
        assert (spans[i]["capability"], spans[i]["reason"]) == ("fs.write", "decision"), spans[i]  # what it awaited
    return bool(blocks)


def test_one_signed_mission_runs_goal_to_updated_goal_and_the_founder_can_trace_it(tmp_path, organs, capsys):
    world = WholeWorld(tmp_path, organs)
    gid, _ = world.start()                                              # Goal: signed GOAL + MISSION admitted
    rid, _ = expected_w2_request(world)
    world.tick(8)
    actions = {a["action_id"]: a for a in world.events("mission.action") if a["status"] == "DONE"}
    assert {"think", "assess", "w"} <= set(actions), sorted(actions)
    assert actions["think"]["capability"] == "cognition.seed.solve"         # Mind
    assert actions["assess"]["capability"] == "venture.assess"              # Organs
    assert list((Layout(world.home).home / "deliveries" / "ventures").glob("venture-*.md"))
    assert [a["request_id"] for a in world.w2_requests()] == [rid]           # Body: the out-of-cone move asks
    world.submit("DECISION", {"request_id": rid, "answer": "approve", "reason": "ship it"})
    world.tick(4)
    assert (world.ws / "d.txt").read_text() == "shipped"                     # Action, after the signed approve

    with world.body() as b:                                                  # Evidence: receipts on the chain
        assert b.ledger.verify_chain()[0]
        done = [a for a in (e.payload for e in b.journal.replay("mission.action")) if a["status"] == "DONE"]
        assert all(b.ledger.find(a["receipt"]).record_type == "receipt" for a in done)
        assert gg.ledger_closure(b.journal)["ok"]
        verdicts = [e.payload["verdict"] for e in b.journal.replay("mission.appraised")
                    if e.payload["mission_id"] == MID]
        knowledge = {r["capability"]: r for r in routing.routing_knowledge(b.journal)}
        refuted = {r["capability"]: r for r in routing.routing_knowledge(Reappraised(b.journal))}
        shipped = next(a["receipt"] for a in done if a["action_id"] == "w2")
    assert verdicts and verdicts[-1] == "VERIFIED", verdicts                  # Outcome: separate appraiser
    for capability in ("cognition.seed.solve", "venture.assess", "fs.write"):  # Learning: routing knowledge
        assert knowledge[capability]["verified"] >= 1, knowledge.get(capability)   # credited by the VERIFIED verdict
        assert refuted[capability]["done"] == knowledge[capability]["done"]       # the same acts, appraised REFUTED,
        assert (refuted[capability]["verified"], refuted[capability]["refuted"]) == (0, knowledge[capability]["done"])
        assert routing.reliability(refuted[capability]) < routing.reliability(knowledge[capability])  # and rank lower

    world.ingest("ops", "check the watch after shipping")
    world.tick(2)
    assert world.registry().state(gid).active_node_id == "n1"                # Updated Goal: bottleneck moved

    capsys.readouterr()
    assert cli.main(["--home", str(world.home), "foundry", "trace", "--mission", MID]) == 0
    spans = json.loads(capsys.readouterr().out)["missions"][MID]["spans"]    # the founder interface's trace
    acted = {s["capability"] for s in spans if s["kind"] == "mission.action" and s["status"] == "DONE"}
    assert {"cognition.seed.solve", "venture.assess", "fs.write"} <= acted, acted
    assert [s["kind"] for s in spans].count("mission.blocked") == 1          # answered only after the mission waited
    founder_trace(spans, rid, shipped)


def test_an_answer_given_before_the_mission_waits_for_it_ships_the_write_once_and_records_no_block(
        tmp_path, organs, capsys):
    """A real body under load can be answered between the ask and the block (seen in CI on #488): nothing is lost."""
    world = WholeWorld(tmp_path, organs)
    world.start()
    rid, _ = expected_w2_request(world)
    world.tick(1)
    assert [a["request_id"] for a in world.w2_requests()] == [rid] and not world.events("mission.blocked")
    assert not (world.ws / "d.txt").exists()
    world.submit("DECISION", {"request_id": rid, "answer": "approve", "reason": "ship it"})
    world.tick(8)
    assert (world.ws / "d.txt").read_text() == "shipped" and not world.events("mission.blocked")
    [shipped] = [a for a in world.events("mission.action") if a["action_id"] == "w2" and a["status"] == "DONE"]
    capsys.readouterr()
    assert cli.main(["--home", str(world.home), "foundry", "trace", "--mission", MID]) == 0
    founder_trace(json.loads(capsys.readouterr().out)["missions"][MID]["spans"], rid, shipped["receipt"], blocked=False)
