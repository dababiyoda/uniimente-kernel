"""A dependency outage is a transient failure, never a failed strategy (section 11, behaviour 7; packet W7).

    python scripts/ci/check_organ_outage_mutants.py

Each part of the rule, removed in a scratch copy, must make tests/unit/test_greg_organ_outage.py FAIL:
- greg/organ_exchange.py types an organ timeout and an organ that cannot start as ``transient``;
- greg/organs.py, the signed bridge a mission's organ step uses, types a stage that runs out of time the same way, and
  never types a founder STOP as one;
- greg/missions.py records the type on the action, keeps a transiently refused strategy out of ``m.failed``, waits
  out its back-off (no hammering), grows and caps the back-off, and waits instead of asking NO_STRATEGY;
- greg/routing.py does not count an outage against the capability's track record.
Exit status 1 if any mutant survives or no longer applies.
"""
from pathlib import Path

from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

ROOT = Path(__file__).resolve().parents[2]
ORGAN, MISSIONS, ROUTING = "greg/organ_exchange.py", "greg/missions.py", "greg/routing.py"
BRIDGE = "greg/organs.py"
TESTS = "tests/unit/test_greg_organ_outage.py"
MUTANTS = [
    (ORGAN, "an organ timeout is an untyped refusal: the strategy fails for good",
     'timed out after {ORGAN_TIMEOUT_SECONDS}s", failure_class="transient")',
     'timed out after {ORGAN_TIMEOUT_SECONDS}s")'),
    (ORGAN, "an organ that cannot start escapes as an OSError, not a typed outage",
     "        except OSError as exc:\n", "        except ZeroDivisionError as exc:\n"),
    (BRIDGE, "a hung bridge stage is an untyped refusal: the strategy fails for good",
     "exceeded the exchange's time bound\",\n                              failure_class=\"transient\") from None",
     "exceeded the exchange's time bound\") from None"),
    (BRIDGE, "a stage left with no time is an untyped refusal",
     'exceeded its time bound", failure_class="transient")', 'exceeded its time bound")'),
    (BRIDGE, "a founder STOP reads as an outage and would be retried",
     "process group was killed\") \\\n            from None",
     "process group was killed\", failure_class=\"transient\") \\\n            from None"),
    (MISSIONS, "the action record drops the failure type: the fold cannot tell an outage from a refusal",
     '            record["failure_class"] = outcome.failure_class\n', ""),
    (MISSIONS, "a transient refusal fails the strategy like any other",
     'elif data["status"] in ("REFUSED", "UNAVAILABLE") and data.get("failure_class") == "transient":',
     'elif False:'),
    (MISSIONS, "a cooling strategy is selected again at once: the dependency is hammered every tick",
     '            if outage is not None and instant(outage["retry_at"]) > now:',
     '            if False:'),
    (MISSIONS, "the back-off does not grow",
     "    return min(TRANSIENT_BACKOFF_SECONDS * 2 ** (max(streak, 1) - 1), TRANSIENT_BACKOFF_CAP)",
     "    return TRANSIENT_BACKOFF_SECONDS"),
    (MISSIONS, "the back-off has no cap",
     "    return min(TRANSIENT_BACKOFF_SECONDS * 2 ** (max(streak, 1) - 1), TRANSIENT_BACKOFF_CAP)",
     "    return TRANSIENT_BACKOFF_SECONDS * 2 ** (max(streak, 1) - 1)"),
    (MISSIONS, "a mission whose only route is cooling asks NO_STRATEGY instead of waiting",
     "        if not candidates and cooling:\n", "        if False:\n"),
    (MISSIONS, "a later success does not end the outage streak: the next outage starts at a long back-off",
     '            if data.get("failure_class") != "transient":\n                m.transient.pop(aid, None)\n', ""),
    (ROUTING, "an outage counts against the capability's track record",
     '        elif data["status"] in FAILURE and data.get("failure_class") == "transient":\n'
     '            continue', '        elif False:\n            continue'),
]


def main() -> int:
    return run(MUTANTS, TESTS, "greg-organ-outage-mutants-", root=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
