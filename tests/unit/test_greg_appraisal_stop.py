"""A stop during an independent appraisal is no verdict on the work.

``worker.appraise`` re-runs the acceptance tests under the body's stop check. Before this, a body stopped while they
ran recorded the killed run (returncode -1) as a failed acceptance: work it had accepted seconds earlier read
REJECTED on the ledger, though nothing about the work had changed.
"""
from __future__ import annotations

import dataclasses

import pytest

from greg import workers
from greg.capabilities import BUILTINS, CapabilityError, InvocationContext, SecretBroker
from tests.greg_fixtures import founder_test
from tests.unit.test_greg_workers import GOOD, ScriptedWorker, acceptance_envelope, make_repo  # noqa: F401

BAD = {**GOOD, "pkg/calc.py": "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return a + b\n"}


@pytest.fixture
def appraise(tmp_path, monkeypatch):
    """Commission one order with the given edits, then appraise it with a chosen stop signal."""
    data = tmp_path / "data"
    data.mkdir()
    repo = make_repo(data)
    named = founder_test(repo)       # accepted on the founder's own test, never on the worker's alone (I.G10)

    def go(edits, stop):
        monkeypatch.setitem(workers.PROVIDERS, "scripted", ScriptedWorker(edits))
        ctx = InvocationContext(workspace=tmp_path / "ws", read_roots=(data,), mission_id="m:stop",
                                secrets=SecretBroker(tmp_path / "secrets.json"), manifest=BUILTINS["worker.commission"][0])
        workers.commission({"order": "add-sub", "mode": "repository", "provider": "scripted", "repo": str(repo),
                            "objective": "add sub()", "max_budget_usd": 1.0, "timeout_seconds": 60,
                            "allowed_paths": ["pkg/*", "tests/*"], "acceptance": {"run_changed_tests": True, "tests": named}}, ctx)
        return workers.appraise({"order": "add-sub"}, dataclasses.replace(ctx, stop_check=stop))
    return go


@pytest.mark.parametrize("edits, verdict", [(GOOD, "ACCEPTED"), (BAD, "REJECTED")])
def test_a_body_that_is_not_stopping_still_gets_its_verdict(appraise, edits, verdict):
    assert appraise(edits, lambda: False)["verdict"] == verdict


@pytest.mark.parametrize("edits", [GOOD, BAD])
def test_a_stop_while_the_acceptance_tests_run_gives_no_verdict(appraise, edits):
    """Typed transient, so the engine records an inconclusive reading: neither a rejection nor a pass."""
    with pytest.raises(CapabilityError, match="no verdict") as stopped:
        appraise(edits, lambda: True)
    assert stopped.value.failure_class == "transient"
