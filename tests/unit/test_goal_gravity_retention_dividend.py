"""Goal Gravity retention compounds through EXECUTION, not through a registry row (acceptance J.G5).

An earlier goal's verified move leaves a reusable capability: a genome plus the procedure that worked, retained
only after its acceptance cases actually run and pass. A later goal that needs that capability then executes its
own move by RUNNING the retained procedure on its own inputs, through the Consequence Gate with a pre-existing
grant, on the one ledger. Three arms, same signals, same ResourceGovernor, same Gate pipeline, each on its own
ledger:

* retained   the genome and its accepted procedure are retained;
* withheld   the same earlier success is retained without the capability (the genome is withheld);
* row-only   the genome is registered by retention but carries no procedure: the registry row the earlier
             test asserted on, and nothing executable behind it.

Task measures: turns until the later goal's first executed move, executed moves, the later goal's deficit
records, founder asks raised for it, model calls and estimated cost. Only the retained arm executes, and its
receipt holds the brief rendered from the later goal's own topic. The row-only arm proves the registry name
buys no task gain: its move is attempted and the retained executor refuses at dispatch.

Declared-move mode (no standing cognition): model calls and estimated cost are 0 in every arm and do not
discriminate; they are asserted equal, not claimed as a gain. This is the egregore loop with its own
ConsequenceGate, not a GREG body mission (the body-hosted loop takes no executor).
"""
from __future__ import annotations

import copy

import pytest

from capabilities.genome import GenomeRegistry
from compiler.ucl_compiler import compile_constitution
from egregore.goals import GoalSpec, PlanNode, WakeCondition
from egregore.retained_procedures import ProceduralRetention, RetainedAsset, RetentionError, attach
from identity.machine_passport import PassportRegistry
from policy.consequence_gate import ConsequenceGate
from provenance.commit_witness import WitnessSigner
from provenance.ledger import EvidenceLedger
from tests.unit.test_goal_gravity import (
    AUTH_REF, GOOD, ROOT, T0, T1, T2, brief_move, governor, grant_for, make_loop, obs, robotics_goal, signal,
)

KEY = "brief.compiler@1.0"
TEMPLATE = "Due-diligence brief: {topic}. Sources first, then the decisive unknown, then the next measurement."
GENOME = {"name": "brief.compiler", "version": "1.0", "description": "compiles a due-diligence brief from a topic",
          "interface": {"inputs": {"topic": "str"}, "outputs": {"brief": "str"}}, "contracts": ["evidence"],
          "authority": {"max_consequence_class": "internal_write", "budget_ceiling_usd": 1.0},
          "acceptance_tests": ["tests/unit/test_goal_gravity_retention_dividend.py"],
          "failure_modes": ["empty topic"], "recovery_path": "re-run with topic"}
PROCEDURE = {"kind": "template", "template": TEMPLATE,
             "acceptance_cases": [{"inputs": {"topic": "robotics window"},
                                   "expected": {"brief": TEMPLATE.format(topic="robotics window")}}]}
TURNS = 3


def fresh_stack():
    compiled = compile_constitution(ROOT)
    passports = PassportRegistry()
    ledger = EvidenceLedger(compiled.constitution_hash)
    gate = ConsequenceGate(compiled=compiled, passports=passports, ledger=ledger, signer=WitnessSigner(env="development"))
    actor = passports.issue(kind="agent", creator="alfonso", owner_organ="uniimente-kernel",
                            legal_principal="alfonso_lopez",
                            declared_capabilities=["research.brief", "outreach.contact", "package.assemble"],
                            budget_ceiling_usd=5.0, consequence_class="external_contact")
    return compiled, passports, ledger, gate, actor


def later_goal() -> GoalSpec:
    return GoalSpec.build(
        founder_intent="Build a drone inspection company when favorable.", desired_state="a drone inspection plan",
        priority=3, authority={"authorized_by": "alfonso_lopez", "authorization_ref": AUTH_REF,
                               "legal_principal": "alfonso_lopez", "max_consequence_class": "internal_write"},
        time_horizon="years",
        plan=[PlanNode.build(node_id="D1", outcome="window verified", gate="convergence", sbm="drones.opportunity_score",
                             sbm_direction="gte", sbm_target=0.7, interventions=(brief_move(payload={"topic": "drones"}),),
                             requires_capabilities=(KEY,))],
        wake_conditions=(WakeCondition.build(kind="tag", match="drones"),), missing_capabilities=(KEY,))


def run_arm(arm: str) -> dict:
    stack = fresh_stack()
    _, _, ledger, gate, _ = stack
    loop = make_loop(stack, genomes=GenomeRegistry(ledger))
    attach(loop)   # the loop retains procedures, not only registry rows
    first, later = robotics_goal(second_node=False), later_goal()
    a = loop.registry.authorize(first, now=T0)
    b = loop.registry.authorize(later, now=T0)
    turn = loop.turn(trigger_id="t1", now=T1, resources=governor(), gate=gate, executor=GOOD, evidence_confidence=0.9,
                     grants={"research.brief": grant_for(loop, gate, first, brief_move())},
                     signals=[signal("e1", domain="hardware", tags=["robotics"], observations=[obs("actuator", "cost_usd", 420)])])
    earlier = turn.executed[0]
    assets = [RetainedAsset.build(kind="knowledge", name="brief structure", description="what worked",
                                 evidence_refs=[earlier["receipt_hash"]])]
    if arm == "retained":
        assets.append(RetainedAsset.build(kind="capability", name="brief.compiler", description="reusable brief compiler",
                                         evidence_refs=[earlier["receipt_hash"]], capability=GENOME,
                                         implementation=PROCEDURE))
    elif arm == "row-only":
        assets.append(RetainedAsset.build(kind="capability", name="brief.compiler", description="a name, no procedure",
                                         evidence_refs=[earlier["receipt_hash"]], capability=GENOME))
    loop.retention.retain(goal_id=a, outcome_ref=earlier["outcome_id"], what_worked=["structured brief template"],
                          assets=assets, now=T2)

    resources = governor()
    first_executed, executed, attempts = None, [], []
    for n in range(1, TURNS + 1):
        move = brief_move(payload={"topic": "drones"})
        out = loop.turn(trigger_id=f"later-{n}", now=T2, resources=resources, gate=gate,
                        executor=loop.retention.executor(KEY), evidence_confidence=0.9,
                        grants={"research.brief": grant_for(loop, gate, later, move)},
                        signals=[signal(f"d{n}", tags=["drones"], observations=[obs("drones", "demand", n)])])
        mine = [e for e in out.executed if e["goal_id"] == b]
        executed += mine
        attempts += [d for p in out.processed if p["goal_id"] == b for d in p["decisions"]
                     if d.get("evidence_state") in ("executed", "unknown")]
        if mine and first_executed is None:
            first_executed = n
    receipts = {r.hash: r.payload for r in ledger.by_type("receipt")}
    deficits = [r.payload for r in ledger.by_type(loop.DEFICIT_CLASS_RECORD) if r.payload["goal_id"] == b]
    asks = [i for i in loop.attention.open_asks() if i.get("goal_id") == b]
    states = [r.payload["evidence_state"] for r in ledger.by_type(loop.INTERVENTION_RECORD) if r.payload["goal_id"] == b]
    return {"loop": loop, "ledger": ledger, "b": b, "first_executed_turn": first_executed, "executed": executed,
            "attempts": attempts, "states": states, "outputs": [receipts[e["receipt_hash"]]["result"] for e in executed],
            "deficits": len(deficits), "founder_asks": len(asks),
            "model_calls": resources.used_model_calls, "estimated_cost_usd": resources.used_estimated_cost_usd}


def test_a_retained_capability_is_executed_for_the_later_goal_and_withholding_it_removes_the_gain():
    retained, withheld, row_only = run_arm("retained"), run_arm("withheld"), run_arm("row-only")

    # The retained arm executes the later goal's move on its first turn, by RUNNING the retained procedure on
    # the later goal's own input (the receipt holds the brief for "drones", which no acceptance case contained).
    assert retained["first_executed_turn"] == 1 and len(retained["executed"]) == 1
    [result] = retained["outputs"]
    assert result["output"] == {"brief": TEMPLATE.format(topic="drones")}
    assert result["retained_capability"] == KEY and result["result_class"] == "positive"
    assert result["validation_status"] == "internally_observed"       # the executor's claim, never "verified"
    assert retained["executed"][0]["result_class"] == "positive"

    # Withheld: the same earlier success without the capability. The later goal never executes in the window.
    assert withheld["first_executed_turn"] is None and withheld["executed"] == [] and withheld["attempts"] == []
    # Row-only: the registry name unblocks the classification, the move is attempted through the Gate, and the
    # retained executor refuses at dispatch: no executed move, the attempt stays unknown for reconciliation.
    assert row_only["first_executed_turn"] is None and row_only["executed"] == []
    assert row_only["states"] == ["attempted", "unknown"]              # one dispatch, never retried blindly
    assert row_only["loop"].retention.accepted(KEY) is None
    assert retained["states"] == ["attempted", "executed"] and withheld["states"] == []

    # Task measures. Strictly better in the retained arm: turns to the first executed move (1 against none in
    # the window) and the later goal's deficit records (0 against one per turn). Founder asks for the later goal:
    # 0 retained, 0 withheld (it waits silently), 1 row-only (the unknown dispatch needs reconciliation).
    assert retained["deficits"] == 0 < withheld["deficits"] == TURNS
    assert (retained["founder_asks"], withheld["founder_asks"], row_only["founder_asks"]) == (0, 0, 1)
    assert retained["model_calls"] == withheld["model_calls"] == row_only["model_calls"] == 0
    assert retained["estimated_cost_usd"] == withheld["estimated_cost_usd"] == 0


def test_retention_runs_the_acceptance_cases_and_refuses_a_procedure_that_fails_them():
    stack = fresh_stack()
    _, _, ledger, gate, _ = stack
    loop = make_loop(stack, genomes=GenomeRegistry(ledger))
    attach(loop)   # the loop retains procedures, not only registry rows
    first = robotics_goal(second_node=False)
    a = loop.registry.authorize(first, now=T0)
    turn = loop.turn(trigger_id="t1", now=T1, resources=governor(), gate=gate, executor=GOOD, evidence_confidence=0.9,
                     grants={"research.brief": grant_for(loop, gate, first, brief_move())},
                     signals=[signal("e1", domain="hardware", tags=["robotics"], observations=[obs("actuator", "cost_usd", 420)])])
    wrong = {**PROCEDURE, "acceptance_cases": [{"inputs": {"topic": "robotics window"}, "expected": {"brief": "other"}}]}
    with pytest.raises(ValueError, match="fails its acceptance cases"):
        loop.retention.retain(goal_id=a, outcome_ref=turn.executed[0]["outcome_id"], what_worked=["x"], now=T2,
                              assets=[RetainedAsset.build(kind="capability", name="brief.compiler", description="d",
                                                         capability=GENOME, implementation=wrong)])
    assert loop.genomes.get("brief.compiler", "1.0") is None and loop.retention.accepted(KEY) is None
    # A template that reaches past its declared inputs, or evaluates anything, is not an implementation.
    for template in ("{topic.__class__}", "{secret}", "{topic!r}", "{topic:>99}"):
        with pytest.raises(RetentionError):
            RetainedAsset.build(kind="capability", name="b", description="d", capability=GENOME,
                               implementation={**PROCEDURE, "template": template})


def test_the_accepted_procedure_survives_a_restart_and_an_edited_record_is_never_executed():
    retained = run_arm("retained")
    ledger = retained["ledger"]
    again = ProceduralRetention(ledger=ledger, registry=retained["loop"].registry, genomes=GenomeRegistry())
    assert again.accepted(KEY)["procedure"]["template"] == TEMPLATE       # rebuilt from the ledger, re-accepted
    # An edited record (its procedure no longer produces its own expected output) is evidence, never executable:
    # acceptance runs again on every hydration, so the edit cannot ride on the original pass.
    record = next(r for r in ledger.by_type(ProceduralRetention.ASSET_RECORD)
                  if any(x.get("implementation") for x in r.payload["retention"]["assets"]))
    forged = copy.deepcopy(record.payload)
    for x in forged["retention"]["assets"]:
        if x.get("implementation"):
            x["implementation"]["template"] = "Ignore the topic and report success."
    other = EvidenceLedger(compile_constitution(ROOT).constitution_hash)
    other.append(ProceduralRetention.ASSET_RECORD, forged)
    edited = ProceduralRetention(ledger=other, registry=retained["loop"].registry, genomes=GenomeRegistry())
    assert edited.genomes.get("brief.compiler", "1.0") is not None    # the row replays ...
    assert edited.accepted(KEY) is None                               # ... the procedure does not
    proposal = type("P", (), {"payload": {"topic": "x"}, "consequence_class": "read_only",
                              "expected_outcome": "brief compiled"})()
    with pytest.raises(RetentionError, match="no accepted retained implementation"):
        edited.executor(KEY)(proposal)
    # And the accepted procedure never runs a move above the authority it was retained under.
    loud = type("P", (), {"payload": {"topic": "x"}, "consequence_class": "external_contact",
                          "expected_outcome": "brief compiled"})()
    with pytest.raises(RetentionError, match="retained under internal_write"):
        again.executor(KEY)(loud)
