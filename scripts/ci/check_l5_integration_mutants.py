"""Each connection that puts a Layer 5 mechanism on GREG's path must fail its tests when removed (v11 coverage wave,
lane E: L5.antifragility, L5.community, L5.metrics_distinct, L5.reality_ledger, L5.buildability,
L5.interp.victim_protection).

    python scripts/ci/check_l5_integration_mutants.py

Mutants are applied in a scratch copy of the repository, never to the working tree. A mutant is caught only when
tests/unit/test_greg_l5_integration.py reports a FAILED test (an import or collection error does not count). Exit
status 1 if any mutant survives or no longer applies.
"""
from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

ROUTING = "greg/routing.py"
RESILIENCE = "greg/resilience.py"
MISSION_CONTROL = "greg/mission_control.py"
COMPILER = "greg/cognition/compiler.py"
WORLDS = "greg/cognition/worlds.py"
LIBRARY = "greg/cognition/genome_library.py"
PROTECTION = "greg/cognition/protection.py"
TESTS = "tests/unit/test_greg_l5_integration.py"
MUTANTS = [
    # L5.antifragility -> routing reliability -> the mission's strategy ranking
    (ROUTING, "learned failures still count against the capability",
     'bad = record["failed"] - record.get("learned_from", 0) + penalties', 'bad = record["failed"] + penalties'),
    (ROUTING, "a learning record earns credit whatever the after-failure verdict",
     'if v["verdict"] == "ANTIFRAGILE_EVIDENCE" and v.get("failures_before_learning")}',
     'if v.get("failures_before_learning")}'),
    (ROUTING, "the credit is never applied to the track record",
     '            record[capability]["learned_from"] = min(learned, record[capability]["failed"])',
     '            pass'),
    (RESILIENCE, "failures after the learning artifact are credited too",
     'sum(1 for i in failures if seq[i][0] <= learned_at) if learning else 0', 'len(failures) if learning else 0'),
    # L5.community -> Mission Control
    (MISSION_CONTROL, "community evidence is not projected", '        community = _community(journal)',
     '        community = []'),
    (MISSION_CONTROL, "a minority report is shown as the most supported claim",
     '"minority report" if id(r) in minority else "most supported"', '"most supported"'),
    (MISSION_CONTROL, "a suspected campaign is not flagged on the page",
     '"<b class=warn>campaign suspected</b>" if r["campaign_suspected"] else ""', '""'),
    # L5.metrics_distinct -> Mission Control
    (MISSION_CONTROL, "a stale lift is counted as VPL", '        if why:\n            stale.append(',
     '        if False:\n            stale.append('),
    (MISSION_CONTROL, "the Proof view shows no VPL beside VEPMC",
     '["VPL (the Mind; never added to VEPMC)", _vpl_line(', '["VEPMC (again)", _vpl_line('),
    # L5.reality_ledger -> compile receipt
    (COMPILER, "the receipt carries no reality tier", '        receipt["reality_ledger"] = tier\n',
     '        pass\n'),
    (COMPILER, "a simulated method raises no dissent", '        if tier["label"] == "SIMULATED":\n',
     '        if False:\n'),
    (WORLDS, "a simulated world is labelled held-out supported",
     '    if world in SUPPORTING_WORLDS:\n        where = ', '    if world is not None:\n        where = '),
    (COMPILER, "the receipt identity is not recomputed after the ledgers",
     '    receipt["dissent"] = list(dict.fromkeys(receipt["dissent"] + notes))\n    receipt["receipt_id"] = ',
     '    receipt["dissent"] = list(dict.fromkeys(receipt["dissent"] + notes))\n    _unused = '),
    # L5.buildability -> compile receipt and capability deficit
    (COMPILER, "the receipt carries no buildability",
     '        receipt["buildability"] = {"method": method, "class": build,',
     '        _unused = {"method": method, "class": build,'),
    (COMPILER, "an experimental method answering raises no dissent", '        if build != "BUILDABLE_NOW":\n',
     '        if False:\n'),
    (COMPILER, "an experimental deficit is presented without warning",
     '        if classes and "BUILDABLE_NOW" not in classes:\n', '        if False:\n'),
    (LIBRARY, "live organs count as reserved families",
     'if profile.enabled and profile.lifecycle in ROUTABLE_LIFECYCLE or profile.lifecycle == "SUPERSEDED":',
     'if profile.lifecycle == "SUPERSEDED":'),
    # L5.interp.victim_protection -> protection model and the compiler's human route
    (PROTECTION, "deterrence outranks the victim's exposure",
     '(modeled[i]["blocked"], modeled[i]["victim_exposure"],\n',
     '(modeled[i]["blocked"],\n'),
    (PROTECTION, "an unmeasured harm to the victim counts as none",
     '1.0 if consequences.get(k) is None else', '0.0 if consequences.get(k) is None else'),
    (COMPILER, "the human route receives no protection review",
     '    if not isinstance(data.get("affected_party"), dict):\n        return False',
     '    if True:\n        return False'),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, prefix="greg-l5-integration-mutants-"))
