"""Cross-mission strategy learning (directive 2026-12-15, sections VI-VII; #96 claim 7745043358, package B).

A founder critique that excludes a strategy changes only its own mission. Here the same critiques, repeated
on later distinct missions, must earn a reordering of the NEXT mission's admitted strategies, judged per
mission family on missions they were not derived from, and nothing else: no strategy removed, no exclusion,
rule or approval overridden, no transfer to a family without its own held-out wins.
"""
from greg import improvement
from greg.body import Body
from greg.missions import first_choice
from tests.greg_fixtures import Clock, make_body, mission, note_check, workspace, write_strategy
from tests.unit.test_greg_missions import events, run, submit


def probe(action_id: str, path) -> dict:
    """A read-only strategy that claims to advance the check and never can: the founder rejects it."""
    return {"action_id": action_id, "capability": "fs.list", "params": {"path": str(path)},
            "target": f"fs:{path.name}", "advances": ["c"], "rationale": "look before writing"}


def spec(home, mid: str, *, extra=()):
    ws = workspace(home, mid)
    ws.mkdir(parents=True, exist_ok=True)
    strategies = [probe("probe", ws), write_strategy("write", "c.txt", "good", ["c"], cost_usd=0.9), *extra]
    return mission(mid, checks=[note_check("c", ws / "c.txt", "good")], strategies=strategies,
                   capabilities=["fs.read", "fs.list", "fs.write", "fs.search"], budget=1.0)


def judge(home, key, body_id, mid, action_id, verdict):
    """A founder-signed critique of one dispatched strategy: the only labels the lever learns from."""
    with Body(home) as body:
        target = [e for e in body.journal.replay("mission.action")
                  if e.payload["mission_id"] == mid and e.payload["action_id"] == action_id][0]
    critique = {"target_event_id": target.event_id, "verdict": verdict, "evidence_type": "founder_judgment",
                "text": "looking first wastes a step here" if verdict == "reject" else "right move"}
    if verdict == "reject":
        critique["exclude_strategy"] = True
    submit(home, key, body_id, "CRITIQUE", critique)


def first_attempt(home, mid):
    acts = [a for a in events(home, "mission.action") if a["mission_id"] == mid]
    return acts[0]["action_id"] if acts else None


def fly(home, key, body_id, clock, mid, *, probe_verdict="reject", extra=()):
    """One mission; the founder then judges what ran: the probe (if it ran) and the write (if it ran)."""
    submit(home, key, body_id, "MISSION", spec(home, mid, extra=extra))
    missions, _ = run(home, clock, ticks=8)
    ran = {a["action_id"] for a in events(home, "mission.action") if a["mission_id"] == mid}
    if probe_verdict and "probe" in ran:
        judge(home, key, body_id, mid, "probe", probe_verdict)
    if probe_verdict and "write" in ran:
        judge(home, key, body_id, mid, "write", "accept")
    run(home, clock, ticks=2)
    return missions[mid]


def decisions(home):
    out = {}
    for kind in ("proposed", "retained", "rejected"):
        out[kind] = [e for e in events(home, "improvement." + kind) if e.get("lever") == improvement.STRATEGY_LEVER]
    return out


def test_repeated_founder_rejection_reorders_a_later_mission_only_after_held_out_wins(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    m1 = fly(home, key, body_id, clock, "m:ss1")                 # derivation
    assert m1.status == "ACHIEVED" and first_attempt(home, "m:ss1") == "probe"
    d = decisions(home)
    assert len(d["proposed"]) == 1 and d["proposed"][0]["state"] == "SHADOW"
    assert d["proposed"][0]["derived_from"] == ["m:ss1"] and not d["retained"]
    for c in ("behaviour_changed", "failure_addressed", "evidence", "scope", "evaluation", "rollback", "cost"):
        assert d["proposed"][0][c]
    for i in (2, 3):                                              # held out, but fewer than HELD_OUT_MIN
        fly(home, key, body_id, clock, f"m:ss{i}")
        assert first_attempt(home, f"m:ss{i}") == "probe"          # the shadow changes nothing yet
        assert not decisions(home)["retained"]
    fly(home, key, body_id, clock, "m:ss4")
    d = decisions(home)
    assert len(d["retained"]) == 1
    retained = d["retained"][0]
    assert retained["current_errors"] == 3 and retained["candidate_errors"] == 0
    assert {c["mission_id"] for c in retained["held_out"]} == {"m:ss2", "m:ss3", "m:ss4"}   # never m:s1
    # The measurable result: the next mission of the family runs the accepted route first and needs no critique.
    m5 = fly(home, key, body_id, clock, "m:ss5", probe_verdict=None)
    assert m5.status == "ACHIEVED" and first_attempt(home, "m:ss5") == "write"
    assert not [a for a in events(home, "mission.action") if a["mission_id"] == "m:ss5" and a["action_id"] == "probe"]
    assert [r for r in events(home, "mission.strategy_excluded") if r["mission_id"] == "m:ss5"] == []


def test_no_transfer_to_another_family_without_its_own_held_out_wins(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    for i in range(1, 5):
        fly(home, key, body_id, clock, f"m:tt{i}")
    assert decisions(home)["retained"]
    ws = workspace(home, "m:other")
    peek = {"action_id": "peek", "capability": "fs.read", "params": {"path": str(ws / "c.txt")},
            "target": "fs:c.txt", "advances": ["c"], "rationale": "a third choice: another family", "cost_usd": 0.95}
    fly(home, key, body_id, clock, "m:other", probe_verdict=None, extra=[peek])
    assert first_attempt(home, "m:other") == "probe"              # a different family keeps its signed order


def test_a_tie_loses(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    fly(home, key, body_id, clock, "m:uu1")
    for i in (2, 3, 4):                     # later, the founder accepts the probe as well as the write
        fly(home, key, body_id, clock, f"m:uu{i}", probe_verdict="accept")
    d = decisions(home)
    assert not d["retained"] and len(d["rejected"]) == 1
    assert (d["rejected"][0]["current_errors"], d["rejected"][0]["candidate_errors"]) == (0, 0)   # a tie loses
    assert first_attempt(home, "m:uu4") == "probe"


def test_demotion_reorders_but_never_removes_or_overrides_an_exclusion():
    spec_ = {"strategies": [{"action_id": "a", "capability": "x.one", "advances": ["c"]},
                            {"action_id": "b", "capability": "x.two", "advances": ["c"]}]}
    fam = improvement.strategy_family(spec_)
    demoted = {fam: {"x.one"}}
    pick = lambda **kw: first_choice(spec_, {"c"}, manifest_for=lambda s: None, records={}, **kw)
    assert pick() == "a" and pick(demotions=demoted) == "b"
    assert pick(demotions=demoted, excluded={"b": "founder"}) == "a"        # still admitted, only later
    assert pick(demotions={fam: {"x.one", "x.two"}}) == "a"                 # all demoted: signed order
    assert pick(demotions={"fam-other": {"x.one"}}) == "a"                  # no transfer


def test_the_lever_touches_no_protected_surface():
    assert not improvement.protected(improvement.STRATEGY_LEVER)
    assert improvement.STRATEGY_LEVER not in improvement.LEVERS     # brief policies never see it
    assert improvement.STRATEGY_EPISTEMIC["is_truth"] is False
