"""Whether a test over real organ checkouts may skip for want of them.

The real-organ tests of the venture bridge (tests/unit/test_greg_ventures.py, tests/integration/
test_greg_cross_organ_mission.py, test_greg_daleobanks_venture_mission.py) run RailScout's, WealthMachine's and
DALEOBANKS's own code from checkouts named by GREG_TEST_RAILSCOUT, GREG_TEST_WMI and GREG_TEST_DALEOBANKS. Where a
name is unset they skip, and pytest exits 0 on a skip, so CI job 8 (which had no RailScout) read as a pass. With
UNIIMENTE_REQUIRE_ORGANS=1 (Canonical CI job 8), or GREG_REQUIRE_RAILSCOUT=1 (the RailScout consumer workflow), the
same condition fails and names what is missing.

A name that is set but is not that organ's checkout always fails: RAILSCOUT's main has no ``railscout/`` package, and
a skip there would hide a wrong revision.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

SWITCHES = ("UNIIMENTE_REQUIRE_ORGANS", "GREG_REQUIRE_RAILSCOUT")
ENTRY = {"GREG_TEST_RAILSCOUT": "railscout/appraise.py",
         "GREG_TEST_WMI": "src/services/opportunity_intake.py",
         "GREG_TEST_DALEOBANKS": "services/ledger.py"}


def organs_required() -> bool:
    return any(os.environ.get(switch) == "1" for switch in SWITCHES)


def absent(reason: str):
    """Skip with ``reason``, or fail with it when the organs are required. Never returns."""
    if organs_required():
        pytest.fail(f"the real organs are required here and may not be skipped: {reason}", pytrace=False)
    pytest.skip(reason)


def require_organs(*names: str) -> tuple[Path, ...]:
    """The checkouts ``names`` point at, in that order; see the module docstring for what happens without them."""
    unset = [name for name in names if not os.environ.get(name)]
    if unset:
        absent(f"set {', '.join(unset)} to real organ checkouts (RailScout: RAILSCOUT PR #9's revision)")
    roots = tuple(Path(os.environ[name]).resolve() for name in names)
    wrong = [f"{name}={root} has no {ENTRY[name]}" for name, root in zip(names, roots)
             if not (root / ENTRY[name]).is_file()]
    if wrong:
        pytest.fail(f"not that organ's checkout: {'; '.join(wrong)}", pytrace=False)
    return roots
