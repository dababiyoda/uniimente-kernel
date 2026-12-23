"""A critique's check only reads and closes only fail-before, pass-after; a signed review hides nothing newer.

    python scripts/ci/check_critique_regression_mutants.py

Each safeguard of the executable regression check (greg/improvement.py, MissionEngine.measure in greg/missions.py) and
of the founder-signed TRIBUNAL_REVIEWED (greg/tribunal.py) is removed in a scratch copy. A mutant is caught only when
tests/unit/test_greg_critique_regression.py reports a FAILED test. Exit status 1 if any mutant survives or no longer
applies.
"""
from pathlib import Path

from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/unit/test_greg_critique_regression.py"
B, C, F, I, M, T = ("greg/body.py", "greg/cli.py", "greg/founder.py", "greg/improvement.py", "greg/missions.py",
                    "greg/tribunal.py")
MUTANTS = [
    # what a check may be
    (I, "a check that is not read-only is accepted",
     '    if manifest.consequence_class != "read_only":\n', "    if False:\n"),
    (I, "a capability nobody attached is accepted", "    if manifest is None:\n        raise ImprovementError(f\"no attached",
     "    if False:\n        raise ImprovementError(f\"no attached"),
    (I, "the mission contract no longer bounds the check", "    if problem is not None:\n", "    if False:\n"),
    (I, "a sensor naming both or neither of capability and function is accepted",
     '    if ("capability" in sensor) == ("function" in sensor):\n', "    if False:\n"),
    (I, "a comparison without its value is accepted",
     '    if predicate["op"] not in ("exists", "absent") and "value" not in predicate:\n', "    if False:\n"),
    (I, "a comparison every reading fails is accepted",
     '    if predicate["op"] in ("gte", "lte", "count_gte") and type(predicate["value"]) not in (int, float):\n',
     "    if False:\n"),
    (I, "a check may read another action's output", '    if _names_binding(sensor.get("params", {})):\n', "    if False:\n"),
    (I, "a check may carry keys nobody reads",
     '            or set(check) - {"sensor", "predicate", "cadence_seconds", "horizon"}:', "            or False:"),
    (I, "a check may ask to run without pause",
     "    if type(cadence) is not int or not CHECK_CADENCE_RANGE[0] <= cadence <= CHECK_CADENCE_RANGE[1]:\n",
     "    if type(cadence) is not int:\n"),
    (I, "a boolean is a cadence", "    if type(cadence) is not int or not", "    if not isinstance(cadence, int) or cadence is not True and not"),
    (I, "a horizon in the past is accepted", "    if until <= signed_at:\n", "    if False:\n"),
    (T, "a device starts new observation", '        if signer != "founder":', "        if False:"),
    (B, "the signer never reaches the critique", "body, digest, signer=principal,\n", 'body, digest, signer="founder",\n'),
    (T, "a check joins brief labels, or stands without a regression",
     '        if epistemic or not body.get("regression"):\n', "        if False:\n"),
    # how it is measured
    (M, "a signed target's * becomes a pattern", 'targets=(escape(sensor["target"]),)', 'targets=(sensor["target"],)'),
    (M, "the cone admits writes", 'max_consequence_class="read_only", budget_usd=0.0', 'max_consequence_class="internal_write", budget_usd=0.0'),
    (M, "the cone admits spending", 'budget_usd=0.0, horizon=horizon)', 'budget_usd=1.0, horizon=horizon)'),
    (M, "a refused read counts as a failure",
     '            return unmeasured(f"sensor {outcome.status}: " + "; ".join(outcome.reasons), outcome.receipt_hash)\n',
     '            return {"reading": "FAILED", "detail": "refused", "receipt": None}\n'),
    (M, "an undecided predicate counts as a failure",
     '        if verdict not in (TRUE, FALSE):\n            return unmeasured(', '        if False:\n            return unmeasured('),
    (M, "a detached capability is read", '            return unmeasured(f"sensor {sensor.get(\'capability\')} is not attached on this body")\n',
     '            return {"reading": "PASSED", "detail": "", "receipt": None}\n'),
    (M, "an earlier receipt is read again as a new measurement", 'attempt=f"{self.journal.ledger.head}@{iso(now)}"', "attempt=1"),
    # what closes and reopens
    (I, "a first pass closes the regression",
     '        elif data["reading"] == "PASSED" and row["state"] == "FAILING":\n',
     '        elif data["reading"] == "PASSED" and row["state"] in ("FAILING", "NOT_MEASURED") and (\n'
     '                failed.setdefault(data["regression_id"], seen)):\n'),
    (I, "an outage counts as the failure before the pass", '        if data["reading"] == "FAILED":\n',
     '        if data["reading"] != "PASSED":\n'),
    (I, "a failure after closing reopens nothing", '            if row["state"] == "CLOSED":\n', "            if False:\n"),
    (I, "a second closing cites the first failure", '            if row["state"] != "FAILING":\n',
     '            if data["regression_id"] not in failed:\n'),
    (I, "a turn the killed body never wrote is lost", "        written += _settle_check(journal, row)\n    ready", "        pass\n    ready"),
    # bounded and quiet
    (I, "every measurement is recorded",
     '        if row["last"] is not None and row["last"]["reading"] == reading["reading"]:\n', "        if False:\n"),
    (I, "a check is measured every tick", "        due[rid] = now + timedelta(seconds=check[\"cadence_seconds\"])\n", ""),
    (I, "a clock set back parks a check", "now < at <= now + cadence ", "now < at "),
    (I, "one tick measures every due check", "in sorted(ready)[:CHECKS_PER_TICK]:", "in sorted(ready):"),
    (I, "a check is measured past its horizon", '        if not waits and now < instant(row["check"]["horizon"]):', "        if not waits:"),
    (I, "a stop does not end the measuring", "        if should_stop is not None and should_stop():\n", "        if False:\n"),
    (T, "a check that only passed reads as demonstrating",
     '"demonstrates_the_criticism": row["state"] == "FAILING"', '"demonstrates_the_criticism": True'),
    # the signed review
    (F, "a device may be delegated the review", 'DEVICE_KINDS = ("DECISION", "CRITIQUE", "LIFECYCLE",',
     'DEVICE_KINDS = ("TRIBUNAL_REVIEWED", "DECISION", "CRITIQUE", "LIFECYCLE",'),
    (T, "a review covers whatever arrived before it was applied", '        "through_event": through.event_id, "through_at"',
     '        "through_event": events[-1].event_id, "through_at"'),
    (T, "a digest of no report is accepted", "    if through is None:\n        raise ReviewError(", "    if through is None:\n        through = events[-1]\n    if False:\n        raise ReviewError("),
    (T, "a review digest does not commit to the history before it", '"through_record": journal.event_hash(through)', '"through_record": None'),
    (T, "a review may move the window back over reviewed events", "    events, _ = _window(journal)\n    through = next(",
     "    events = journal.replay()\n    through = next("),
    (T, "a review carries fields nobody reads", '    if set(body) != {"review_digest"} or not', '    if "review_digest" not in body or not'),
    (T, "the same signed review is refused after a restart", "    if prior is not None:        #", "    if False:        #"),
    (T, "the unsigned review reads as signed", '"through_at": review.get("through_at"), "signed": False,', '"through_at": review.get("through_at"), "signed": True,'),
    (T, "the unsigned review marks unread events", '{"through_event": review.get("through_event", window["after_event"]),',
     '{"through_event": journal.replay()[-1].event_id,'),
    (C, "a check without its regression is signed", "                if not args.regression:\n", "                if False:\n"),
]


def main() -> int:
    return run(MUTANTS, TESTS, "greg-critique-regression-mutants-", root=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
