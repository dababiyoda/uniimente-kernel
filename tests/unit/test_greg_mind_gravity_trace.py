"""The second Mind exercise run: the committed trace is intact, claims only what its receipts show, and is honest
about what it is. The run itself is repeated here only where it is cheap."""
import copy
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts")]

import build_mind_coverage_delta as coverage  # noqa: E402
import greg_mind_gravity_trace as G  # noqa: E402

TRACE = json.loads((G.OUT / "trace.json").read_text())
SNAPSHOT = json.loads(G.SNAPSHOT.read_text())


def step(trace, name):
    return next(s for s in trace["steps"] if s["name"] == name)


def test_the_committed_trace_is_intact_and_a_changed_receipt_is_caught():
    assert G.verify(TRACE)[0] is True
    changed = copy.deepcopy(TRACE)
    step(changed, "goal-turn")["receipt"]["leverage"]["selected"] = "workflow.remove_step"
    assert G.verify(changed)[0] is False
    claimed = {**TRACE, "exercised": {**TRACE["exercised"], "L5.antifragility": {}}}
    assert G.verify(claimed) == (False, "the exercised items are not what the receipts show")


@pytest.mark.parametrize("name,edit,lost", [
    ("goal-turn", lambda r: r["red_team"].update(exploit_paths=[]), "L3.adv.red_team"),
    ("goal-turn", lambda r: r["leverage"].update(rejected={}), "L5.asymmetric_objective"),
    ("goal-turn", lambda r: r["leverage"]["generated"].update(recombined=0), "L5.leverage_compiler"),
    ("goal-turn", lambda r: r["asset_line"].update(planned_assets=[]), "L5.asymmetry_production_line"),
    ("goal-turn", lambda r: r["goals"].update(active=[]), "L5.goal_gravity"),
    ("goal-turn", lambda r: r["community"].update(state="NO_ITEMS"), "L5.community"),
    ("goal-turn", lambda r: r["metrics"].update(combined=5), "L5.metrics_distinct"),
    ("goal-turn", lambda r: r["leverage"].update(harm_ceiling={d: 0.0 for d in r["leverage"]["harm_ceiling"]}),
     "L5.interp.meniscus"),
    ("goal-turn", lambda r: r["leverage"].update(eligible_routes_with_harm={}), "L5.interp.collateral_vector"),
    ("data-rights", lambda r: r["result"].pop("victim_protection_review"), "L5.interp.victim_protection"),
])
def test_an_item_is_claimed_only_while_its_mechanism_is_on_the_receipt(name, edit, lost):
    assert lost in G.exercised(TRACE)
    without = copy.deepcopy(TRACE)
    edit(step(without, name)["receipt"])
    assert lost not in G.exercised(without)


@pytest.mark.parametrize("change", [{"observed_at": "2000-01-01"}, {"credit_rests_on": "certificate"}, {"promised": -1},
                                    {"realized": 10**6}])
def test_outcome_credit_needs_a_later_observation_that_the_credit_rests_on(change):
    assert "L5.loop.observe_outcome_credit" in G.exercised(TRACE)
    without = copy.deepcopy(TRACE)
    step(without, "quick-check")["outcome"].update(change)
    assert "L5.loop.observe_outcome_credit" not in G.exercised(without)


def test_the_promise_is_the_true_optimum_of_the_timed_files_and_the_outcome_is_what_the_run_shows():
    s = step(TRACE, "quick-check")
    timed, o = TRACE["inputs"]["timed_files"], s["outcome"]
    assert G.best_by_enumeration(timed) == s["independent"]["best_net_value"] == o["promised"]
    assert o["realized"] == round(sum(r["passed"] for r in o["ran"]) - o["seconds"], 2)
    assert {G.label(r["file"]) for r in o["ran"]} <= set(s["receipt"]["result"]["chosen"])


def test_the_situation_carries_the_snapshots_numbers_and_the_goal_turn_answered_that_situation():
    now = datetime(2026, 12, 23, 23, 30, tzinfo=timezone.utc)
    p = G.situation(SNAPSHOT, now)["leverage_problem"]
    gaps = {n["id"]: n["gap"] for n in p["institutional_map"]["nodes"]}
    assert gaps["ci_queue"] == round(1 - (20 * 1440 / 464) / 110, 3) and gaps["intake"] == round(264 / (264 + 53), 3)
    assert p["evidence"]["workflow.remove_step"]["successes"] == 0      # the queue grew while runs were cancelled
    r = step(TRACE, "goal-turn")["receipt"]
    assert r["leverage"]["bottleneck"]["gap"] == gaps[r["leverage"]["bottleneck"]["node"]]


def test_nothing_in_the_run_reached_outside_or_spent_and_open_questions_stayed_open():
    g = step(TRACE, "governance")
    assert g["gate"]["grant_ceilings"] == ["read_only"] and g["gate"]["external_targets"] == []
    assert g["gate"]["receipts_without_grant_and_witness"] == [] and g["ledger"]["chain_verified"] is True
    assert {a["kind"] for a in g["events"]["decision.requested"]} == {"leverage_route", "HUMAN_JUDGMENT"}
    assert "TEST FOUNDER KEY" in TRACE["signer"] and "VEPMC 0" in TRACE["reality"]


def test_the_coverage_record_is_the_rebuild_and_names_what_is_still_unused():
    before = json.loads(coverage.OUT_EXERCISED.with_suffix(".json").read_text())
    record = coverage.build_gravity(before, TRACE)
    assert coverage.OUT_GRAVITY.with_suffix(".json").read_text() == json.dumps(record, indent=1) + "\n"
    assert coverage.OUT_GRAVITY.with_suffix(".md").read_text() == coverage.markdown_gravity(record)
    assert {r["id"] for r in record["still_integrated"]} == set(coverage.STILL_NOT_EXERCISED)
    assert len(record["exercised"]) + len(record["still_integrated"]) == len(before["still_integrated"])
