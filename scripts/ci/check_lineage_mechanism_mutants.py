"""Each safeguard of the mechanisms carried from #143 and #145 must fail its unit tests when removed.

    python scripts/ci/check_lineage_mechanism_mutants.py

Mutants run in scratch copies, never in the working tree. Exit status 1 if one survives or no longer applies.
"""
from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

FLOW, TREE, WORDS = "greg/cognition/flow.py", "greg/cognition/spanning.py", "greg/templates.py"
REVIEW, REMOTE = "greg/cognition/outcome_review.py", "greg/remote.py"
GATES = [
    ("tests/unit/test_greg_flow_genesis.py", [
        (FLOW, "a dearer plan is certified", "    if prices is None:", "    if False:"),
        (FLOW, "an engine's false 'no plan exists' is believed", "        if value == total_supply:", "        if False:"),
        (FLOW, "a site may ship more than its supply", "        if balance[n] != b:", "        if False:"),
        (WORDS, "an unlimited route beside a negative cost gets a made-up limit",
         "    if any(a[2] is None for a in arcs) and any(a[3] < 0 for a in arcs):", "    if False:"),
        (WORDS, "one site written two ways becomes two sites",
         "    _one_spelling([*supplies, *(name for a in arcs for name in a[:2])])", "    pass"),
    ]),
    ("tests/unit/test_greg_spanning_genesis.py", [
        (TREE, "a heavier network is certified",
         "        if (u, v) not in in_forest and Fraction(w) < path_max(u, v):", "        if False:"),
        (TREE, "a cycle passes for a network", "        if not union.join(u, v):", "        if union.join(u, v) is None:"),
        (TREE, "a gap in the network is not noticed", "        if union.find(u) != union.find(v):", "        if False:"),
        (WORDS, "one site written two ways becomes two networks",
         "        _one_spelling(name for e in edges for name in e[:2])", "        pass"),
    ]),
    ("tests/unit/test_greg_outcome_review.py", [
        (REVIEW, "a contradiction is averaged away", "        if not right or not wrong:", "        if True:"),
        (REVIEW, "different checks read as nondeterminism", '"same_check": bool(shared)', '"same_check": True'),
        (REVIEW, "thin evidence is not marked", '"thin": n < SETTLED_MIN_N', '"thin": False'),
    ]),
    ("tests/unit/test_greg_remote.py", [
        (REMOTE, "concurrent deliveries pass the bound together", "    with _DELIVERY:", "    if True:"),
        (REMOTE, "a resent command queues twice",
         '                if untrusted_json.loads(path.read_text(encoding="utf-8")) == envelope:', "                if False:"),
        (REMOTE, "a full inbox refuses the founder's stop", ' and envelope["kind"] != "BODY_STOP"', ""),
    ]),
]

if __name__ == "__main__":
    # every gate runs, so one survivor does not hide another file's
    raise SystemExit(max([run(mutants, tests, prefix="greg-lineage-mutants-") for tests, mutants in GATES]))
