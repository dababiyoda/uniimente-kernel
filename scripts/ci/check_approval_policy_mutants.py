"""Each safeguard of the founder's approval setting (acceptance F.G4, greg/approval_policy.py) must fail its tests.

    python scripts/ci/check_approval_policy_mutants.py

Mutants are applied in a scratch copy of the repository, never to the working tree. A mutant is caught only when
tests/unit/test_greg_approval_policy.py reports a FAILED test. Exit status 1 if any mutant survives or no longer
applies.
"""
from pathlib import Path

from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

ROOT = Path(__file__).resolve().parents[2]
POLICY = "greg/approval_policy.py"
MISSIONS = "greg/missions.py"
GRAVITY = "greg/goal_gravity.py"
BODY = "greg/body.py"
FOUNDER = "greg/founder.py"
REVOCATION = "greg/revocation.py"
CONSOLE = "greg/console.py"
BLOCKERS = "greg/blockers.py"
TESTS = "tests/unit/test_greg_approval_policy.py"
MUTANTS = [
    (POLICY, "each_run is the default without any signed command",
     "    return book.approval_setting is not None and book.approval_setting[FIELD] == EACH_RUN\n",
     "    return book.approval_setting is None or book.approval_setting[FIELD] == EACH_RUN\n"),
    (POLICY, "a completed run does not use the approve up",
     "        if rid in book.one_run:\n            _use(book, rid, event_id)\n", "        pass\n"),
    (POLICY, "every approve is one run, setting or not",
     "        if rid in book.one_run:\n            _use(book, rid, event_id)\n", "        _use(book, rid, event_id)\n"),
    (POLICY, "a dispatch that did not complete uses the approve up",
     '    if data.get("status") != "DONE" or data.get("scope_digest") not in m.approved_scopes:\n',
     '    if data.get("scope_digest") not in m.approved_scopes:\n'),
    (POLICY, "the approve is marked used but its scope stays approved",
     '        m.approved_scopes.discard(request["scope_digest"])\n', "        pass\n"),
    (POLICY, "the used request is asked under its old id",
     "    book.consumed.add(rid)               #", "    pass               #"),
    (POLICY, "using an act up drops the standing observation of the same scope",
     'if m is not None and not _live(book, m.mission_id, request["scope_digest"], "SENSOR_SCOPE"):',
     "if m is not None:"),
    (POLICY, "asks raised while it holds are not one run",
     '        book.one_run.setdefault(request["request_id"], None)\n', "        pass\n"),
    (POLICY, "asks and approvals from before the change stay standing",
     "    if value == EACH_RUN:\n        for rid, request", "    if False:\n        for rid, request"),
    (POLICY, "an approve that already ran funds one more run after the change",
     "                if rid in book._ran:\n                    _use(book, rid, event_id)\n", ""),
    (POLICY, "an unused approve is lost at the change",
     "                if rid in book._ran:\n                    _use(book, rid, event_id)\n",
     "                _use(book, rid, event_id)\n"),
    (POLICY, "switching back widens approvals given under each_run",
     "    if value == EACH_RUN:\n        for rid, request",
     "    if value == STANDING:\n        book.one_run.clear()\n    if value == EACH_RUN:\n        for rid, request"),
    (POLICY, "the fold takes a record whose signature did not verify",
     '        if not isinstance(digest, str) or book._signed_at.get(digest) != event_id:\n            return\n'
     '        cmd = book._signed[digest]\n', "        pass\n"),
    (POLICY, "an older command replaces a newer choice",
     "    if signed < held or (signed", "    if (signed"),
    (POLICY, "a standing command of the same second widens",
     "or (signed == held and value == STANDING and current[FIELD] == EACH_RUN)", "or (False)"),
    (POLICY, "any body is taken as a setting",
     "set(body) != {FIELD} or body[FIELD] not in (STANDING, EACH_RUN)", "False"),
    (POLICY, "an open ask from before the change still reads as standing",
     '        out["evidence"] = {**evidence, "approve_means": APPROVE_MEANS_EACH_RUN}\n', "        pass\n"),
    (POLICY, "a paid ask is shown as one unpaid run",
     " or (isinstance(cost, (int, float)) and cost > 0):", ":"),
    (MISSIONS, "a completed compensation does not use its approve up",
     '        elif kind == "mission.compensated":\n            approval_policy.ran(self, m, data, event_id)\n', ""),
    (MISSIONS, "the mission asks for the next run while one is still running",
     "if approval_policy.each_run(self.book) and self.background is not None and", "if False and"),
    (MISSIONS, "the signed setting never reaches the mission fold",
     "            if policies:   ", "            if False:   "),
    (GRAVITY, "the goal's ask says standing under each_run",
     "approval_policy.each_run(book))}", "False)}"),
    (GRAVITY, "the goal list says standing under each_run",
     '"free": approve_means(0.0, None, approval_policy.each_run(book))', '"free": APPROVE_MEANS'),
    (GRAVITY, "the evidence of a one-run ask says standing",
     "_approve_means_of(book.requests[rid], rid in book.one_run)", "_approve_means_of(book.requests[rid])"),
    (BODY, "the body accepts an outdated setting",
     "            if refused is not None:\n                raise MissionError(\"this approval setting",
     "            if False:\n                raise MissionError(\"this approval setting"),
    (FOUNDER, "a device key may be delegated the setting",
     '"BODY_STOP", "GOAL_CONTROL")\n', '"BODY_STOP", "GOAL_CONTROL", "APPROVAL_POLICY")\n'),
    (REVOCATION, "a review attributes later runs to a used-up approve",
     "for x in [book.one_run.get(rid)] if", "for x in [] if"),
    (CONSOLE, "the console does not say an approve covers one run",
     '    elif r.get("one_run") is True:\n', "    elif False:\n"),
    (BLOCKERS, "a typed blocker does not say an approve covers one run",
     'approval_policy.shown(book.requests.get(b.get("request_id")) or {}, book)',
     'book.requests.get(b.get("request_id")) or {}'),
]


def main() -> int:
    return run(MUTANTS, TESTS, prefix="approval-policy-mutants-", root=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
