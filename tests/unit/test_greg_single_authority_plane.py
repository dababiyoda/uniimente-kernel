"""Acceptance E.G6(b, c): no second constitutional plane, statically over every bridge and at run time over real organs.

(b) Only ``greg/authority.py`` constructs the Consequence Gate or issues single-action grants among GREG's modules
    (recursively, its subpackages included), the Kernel adapters and the bridge transport/state modules every
    organ crosses. The guardrail in tests/unit/test_greg_platform.py scans ``greg/*.py`` only.
(c) The repository guardian, run as a founder-signed mission on a Body over the real Kernel, DALEOBANKS and
    WealthMachineIntelligence checkouts, finds all three on one Kernel boundary pin (``organs-consistent``). Gated on
    GREG_TEST_DALEOBANKS and GREG_TEST_WMI. The run-time census of ledgers is in tests/unit/test_greg_organ_observer.py.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from greg import templates
from tests.greg_fixtures import Clock, drop, make_body, signed
from tests.unit.test_greg_missions import events, run

ROOT = Path(__file__).resolve().parents[2]
PIN = "4999acff1a69502c05af455fbccfca380cad18ee"
BRIDGES = [*sorted((ROOT / "greg").rglob("*.py")), *sorted((ROOT / "adapters").rglob("*.py")),
           ROOT / "events" / "bridge_state.py"]


def test_no_bridge_or_adapter_constructs_a_gate_or_issues_a_grant():
    assert any(p.name == "daleobanks_bridge.py" for p in BRIDGES) and any(p.parent.name == "adapters" for p in BRIDGES)
    assert any(p.parent.name == "cognition" for p in BRIDGES)          # subpackages too, not only greg/*.py
    offenders = [str(p.relative_to(ROOT)) for p in BRIDGES if p != ROOT / "greg" / "authority.py"
                 and ("ConsequenceGate(" in p.read_text() or "issue_single_action" in p.read_text())]
    assert offenders == []
    source = (ROOT / "greg" / "authority.py").read_text()
    assert "ConsequenceGate(" in source and "issue_single_action" in source


@pytest.mark.skipif(not (os.environ.get("GREG_TEST_DALEOBANKS") and os.environ.get("GREG_TEST_WMI")),
                    reason="set GREG_TEST_DALEOBANKS and GREG_TEST_WMI to real organ checkouts")
def test_the_guardian_mission_finds_the_real_organs_on_one_kernel_pin(tmp_path):
    repositories = {"kernel": Path(os.environ.get("GREG_TEST_KERNEL") or ROOT),
                    "dale": Path(os.environ["GREG_TEST_DALEOBANKS"]), "wmi": Path(os.environ["GREG_TEST_WMI"])}
    home, key, body_id, _ = make_body(tmp_path, read_roots=list(repositories.values()))
    spec = templates.repo_guardian(repositories={r: str(p) for r, p in repositories.items()}, expected_pin=PIN,
                                   expected_version="0.1.2", cadence_seconds=60)
    drop(home, signed(key, body_id, "MISSION", spec))
    missions, requests = run(home, Clock(), ticks=3)
    observed = [o for o in events(home, "mission.observed") if o["check_id"] == "organs-consistent"]
    assert observed and observed[-1]["passed"] is True, observed[-1:]
    assert missions["m:repo-guardian"].status == "ACTIVE" and not requests
    assert not events(home, "mission.action")                          # read-only: the guardian touches nothing
