"""Each point where a founder STOP ends a mission's running step must fail a behavioral test when removed.

    python scripts/ci/check_stop_mid_step_mutants.py

A step is many calls long (each sensor, then a repair or the action they decide). A STOP that arrives during one of
them admits nothing further. The real-process proof is tests/integration/test_greg_stop_mid_tick_process.py; this
gate runs the in-process tests. Mutants are applied in a scratch copy, never to the working tree.
"""
from __future__ import annotations

from pathlib import Path

from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/unit/test_greg_continuity.py"
M = "greg/missions.py"
MUTANTS = [
    (M, "a step's remaining sensors run after a STOP",
     "        for check in m.current_checks():\n            self._admit()\n",
     "        for check in m.current_checks():\n"),
    (M, "the step's own action is dispatched after a STOP",
     "        self._admit()            # last, before the write-ahead", "        # last, before the write-ahead"),
    (M, "a repair is formed after a STOP",
     "        self._admit()             # the sensors before it", "        # the sensors before it"),
    (M, "a capability is formed after a STOP",
     "            self._admit()         # a formation may", "            # a formation may"),
    (M, "a person's refusal is read through the Gate after a STOP",
     "        self._admit()\n        outcome = self.office.act(", "        outcome = self.office.act("),
    (M, "the stop is never consulted inside a step",
     "        if self._stop_check is not None and self._stop_check():\n            raise StopRequested()", "        pass"),
]


if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, prefix="stop-mid-step-mutants-", root=ROOT))
