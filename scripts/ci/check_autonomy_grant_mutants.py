"""Each limit of an enforced autonomy grant (WU-09, directive S59.A1) must fail its tests.

    python scripts/ci/check_autonomy_grant_mutants.py

Mutants are applied to greg/autonomy_grant.py, greg/missions.py and greg/appraisal.py in a scratch copy of the
repository, never to the working tree. A mutant is caught only when tests/unit/test_greg_autonomy_grant.py reports a
FAILED test. Exit status 1 if any mutant survives or no longer applies.
"""
from pathlib import Path

from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

ROOT = Path(__file__).resolve().parents[2]
GRANT = "greg/autonomy_grant.py"
MISSIONS = "greg/missions.py"
APPRAISAL = "greg/appraisal.py"
TESTS = "tests/unit/test_greg_autonomy_grant.py"
MUTANTS = [
    (GRANT, "a grant without bounds is accepted",
     '    if not isinstance(raw, dict) or set(raw) != BOUNDS_KEYS:\n',
     '    if not isinstance(raw, dict):\n'),
    (GRANT, "the window may run past 30 days",
     '    if not end > start or end - start > MAX_WINDOW:\n', '    if not end > start:\n'),
    (GRANT, "a use limit of 0 is accepted",
     'not 1 <= uses <= MAX_USES:', 'not 0 <= uses <= MAX_USES:'),
    (GRANT, "any level is enforced",
     '    if type(payload["level"]) is not int or payload["level"] != LEVEL:\n', '    if False:\n'),
    (GRANT, "any environment is enforced",
     '    if tuple_.environment != ENVIRONMENT:\n', '    if False:\n'),
    (GRANT, "any consequence class is enforced",
     '    if tuple_.consequence_class not in CONSEQUENCES:\n', '    if False:\n'),
    (GRANT, "a paid tuple is enforced",
     '            or float(tuple_.budget_usd) != 0.0:\n', '            or False:\n'),
    (GRANT, "a pattern naming everything is enforced",
     ' or tuple_.target.strip("*/ ") == "":', ':'),
    (GRANT, "a revocation does not end it",
     '    if record["revoked"] is not None:\n        return "REVOKED"\n', ''),
    (GRANT, "a pause, stop or failed run does not end it",
     '    if ended_by(journal, record) is not None:\n        return "ENDED"\n', ''),
    (GRANT, "expiry does not end it",
     '    if now >= instant(record["expires_at"]):\n        return "EXPIRED"\n', ''),
    (GRANT, "the last use does not end it",
     '    if uses(journal, record["grant_id"]) >= record["max_uses"]:\n        return "EXHAUSTED"\n', ''),
    (GRANT, "a grant admits before its start",
     '    if now < instant(record["not_before"]):\n        return "NOT_YET"\n', ''),
    (GRANT, "a grant adds what the signed mission lacks",
     '    if outside != [ceiling]:\n        return None', '    if not outside:\n        return None'),
    (GRANT, "a grant admits a paid step",
     '    if float(cost_usd or 0) != 0.0 or scope in m.rejected_scopes:\n',
     '    if scope in m.rejected_scopes:\n'),
    (GRANT, "the target pattern is not checked",
     'and isinstance(target, str) and fnmatchcase(target, t["target"])', 'and isinstance(target, str)'),
    (MISSIONS, "a use is not counted",
     '                autonomy_grant.use(self.journal, granted,', '                (lambda *a, **k: None)(self.journal, granted,'),
    (MISSIONS, "a grant-admitted step is not admitted",
     '                signed = frozenset({scope})\n                admitted_by', '                admitted_by'),
    (APPRAISAL, "the appraiser does not re-derive the grant",
     '                    outside = []                  # a founder AUTONOMY_GRANT admitted it',
     '                    pass                          # a founder AUTONOMY_GRANT admitted it'),
]


def main() -> int:
    return run(MUTANTS, TESTS, prefix="autonomy-grant-mutants-", root=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
