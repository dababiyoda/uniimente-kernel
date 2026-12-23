"""Each safeguard of the section 13 AdvantageCase must fail its unit tests when removed.

    python scripts/ci/check_advantage_mutants.py

Mutants run in scratch copies, never in the working tree. Exit status 1 if one survives or no longer applies.
"""
from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

CASE, VENTURES, ASKS = "greg/advantage.py", "greg/ventures.py", "greg/asks.py"
TESTS = "tests/unit/test_greg_advantage.py"
MUTANTS = [
    (CASE, "a signal's legal claim keeps the origin it gives itself",
     '{**c, "origin": "self_asserted"}', '{**c}'),
    (CASE, "a score is accepted", '    if _scored(case):', '    if False:'),
    (CASE, "a missing field is accepted", '    if missing:', '    if False:'),
    (CASE, "a case may say it creates authority", '    if case.get("authority_created") is not False:', '    if False:'),
    (CASE, "unreported victims count as none",
     '_outcome("unresolved", "neither organ reports affected parties;', '_outcome("addressed", "neither organ reports affected parties;'),
    (CASE, "the mildest adverse case is shown as the strongest",
     'rank = {"high": 0, "medium": 1, "low": 2}', 'rank = {"high": 2, "medium": 1, "low": 0}'),
    (CASE, "a prohibited receipt is not listed", 'if r.get("abstention_state") == "PROHIBITED"', 'if False'),
    (VENTURES, "the appraiser accepts a case it did not recompute",
     '        if composed != inputs["advantage"]:', '        if False:'),
    (VENTURES, "a memo may drop its case or claim an older renderer",
     '    if ("advantage" in inputs) != (inputs["renderer"] == RENDERER):', '    if False:'),
    (VENTURES, "a memo receipted before the case no longer verifies",
     '    if inputs.get("renderer") not in (RENDERER, RENDERER_BEFORE_CASE):', '    if inputs.get("renderer") != RENDERER:'),
    (ASKS, "the case is stored in the recorded ask",
     '    journal.record("decision.requested", shown, key=message["request_id"])',
     '    shown = surface(shown)\n    journal.record("decision.requested", shown, key=message["request_id"])'),
    (ASKS, "a malformed old ask breaks the founder's surface",
     'except (advantage.AdvantageCaseError, KeyError, TypeError, AttributeError, IndexError):',
     'except advantage.AdvantageCaseError:'),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, prefix="greg-advantage-mutants-"))
