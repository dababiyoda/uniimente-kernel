"""DALEOBANKS work surface: GREG runs DALEOBANKS's own checks and publishing gate in DALEOBANKS's interpreter.

The real organ is found, in this order:

1. UNIIMENTE_DALEOBANKS_ROOT and UNIIMENTE_DALEOBANKS_PYTHON (as CI job 8 sets them);
2. GREG_TEST_DALEOBANKS, a DALEOBANKS checkout, as the other real-organ tests take it (test_greg_organ_exchange's
   test_real_organs), with its interpreter at GREG_TEST_DALEOBANKS_PYTHON or else the checkout's .venv;
3. a checkout with a .venv beside this repository (``../DALEOBANKS/.venv``).

When none names a usable interpreter the real-organ tests skip, and say what was looked for; under
UNIIMENTE_REQUIRE_ORGANS=1 (CI's no-skip gate) they fail instead. The tests that stand in for the organ's interpreter
need no checkout and always run. No platform credentials or LIVE arming are ever supplied here.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from greg import daleobanks_bridge as bridge
from greg.capabilities import BUILTINS, InvocationContext, SecretBroker


def _locate(env, sibling: Path) -> tuple[Path, Path, str]:
    """(checkout, interpreter, where the pair came from). Pure, so the order above is itself tested."""
    if env.get("UNIIMENTE_DALEOBANKS_ROOT"):
        root = Path(env["UNIIMENTE_DALEOBANKS_ROOT"])
        return root, Path(env.get("UNIIMENTE_DALEOBANKS_PYTHON") or root / ".venv/bin/python"), \
            "UNIIMENTE_DALEOBANKS_ROOT"
    if env.get("GREG_TEST_DALEOBANKS"):
        root = Path(env["GREG_TEST_DALEOBANKS"])
        return root, Path(env.get("GREG_TEST_DALEOBANKS_PYTHON") or root / ".venv/bin/python"), "GREG_TEST_DALEOBANKS"
    return sibling, Path(env.get("UNIIMENTE_DALEOBANKS_PYTHON") or sibling / ".venv/bin/python"), "../DALEOBANKS"


DALEOBANKS, PYTHON, FOUND_BY = _locate(os.environ, Path(__file__).resolve().parents[3] / "DALEOBANKS")
_MISSING = (f"no DALEOBANKS interpreter at {PYTHON} (from {FOUND_BY}); set GREG_TEST_DALEOBANKS to a checkout with a "
            ".venv, or GREG_TEST_DALEOBANKS_PYTHON to an interpreter with its requirements installed")


@pytest.fixture
def real_organ():
    """Every test that runs the real DALEOBANKS takes this; a skip under the CI no-skip gate is a failure."""
    if not (PYTHON.exists() and DALEOBANKS.is_dir()):
        if os.environ.get("UNIIMENTE_REQUIRE_ORGANS") == "1":
            pytest.fail(_MISSING)
        pytest.skip(_MISSING)
    return DALEOBANKS


def ctx(tmp_path, capability):
    return InvocationContext(workspace=tmp_path / "ws", read_roots=(tmp_path, DALEOBANKS),
                             secrets=SecretBroker(tmp_path / "s.json"), manifest=BUILTINS[capability][0],
                             mission_id="m:test", grant_id="grant-test")


def files(tmp_path, draft: str):
    (tmp_path / "source.txt").write_text("z3-solver 5.1.0.0 released; previous 5.0.0.0.\n")
    (tmp_path / "draft.txt").write_text(draft)
    return {"daleobanks_root": str(DALEOBANKS), "python": str(PYTHON), "draft": str(tmp_path / "draft.txt"),
            "source": str(tmp_path / "source.txt")}


def test_verified_draft_and_publish_request_is_truthfully_blocked_by_daleobanks(tmp_path, real_organ):
    params = files(tmp_path, "z3-solver 5.1.0.0 is on PyPI, after 5.0.0.0.")
    verdict = bridge.verify(params, ctx(tmp_path, "daleobanks.verify"))
    assert verdict["verdict"] == "VERIFIED", verdict["findings"]
    out = bridge.publish(params, ctx(tmp_path, "daleobanks.publish"))
    assert out["status"] == "BLOCKED_BY_DALEOBANKS" and out["published"] == {}
    assert out["kill_switch_armed"] is False and all(r["dry_run"] for r in out["dry_run"].values())
    # Disarmed: the kill switch decided and no grant was asked. DALEOBANKS since its #98 also ledgers that refusal.
    assert {g["reason"] for g in out["publish_gated"]} <= {"disarmed_or_disabled"}
    assert out["daleobanks_ledger"]["chain_ok"] is True
    # The outcome sensor projects this mission's canonical publish receipt; the organ file only confirms it.
    from dataclasses import replace
    from events.spine import EventSpine
    from greg.journal import Journal
    from provenance.ledger import EvidenceLedger
    journal = Journal(EventSpine(EvidenceLedger("sha256:" + "6" * 64)), actor="spiffe://uniimente.internal/greg/test")
    receipt = journal.ledger.append("receipt", {"result": {"result_class": "positive", "output": out}}).hash
    journal.record("mission.action", {"mission_id": "m:test", "action_id": "publish", "status": "DONE",
                                      "capability": "daleobanks.publish", "receipt": receipt}, key=["publish"])
    outcome = bridge.publish_status({}, replace(ctx(tmp_path, "daleobanks.outcome"), journal=journal))
    assert outcome["requested"] and outcome["outcome"] == "BLOCKED_DRY_RUN" and outcome["organ_consistent"]


def test_figures_absent_from_the_source_are_rejected(tmp_path, real_organ):
    params = files(tmp_path, "z3-solver 6.0 is out and 90% faster.")
    verdict = bridge.verify(params, ctx(tmp_path, "daleobanks.verify"))
    assert verdict["verdict"] == "REJECTED" and any("not found in the source" in f for f in verdict["findings"])


@pytest.mark.parametrize("ethics, issues, risk, verdict, internal", [
    ([], [], 0.0, "VERIFIED", "VERIFIED"),
    (["Contains potentially harmful language"], ["no_specifics"], 0.0, "REJECTED", "VERIFIED"),
    ([], [], 0.9, "REJECTED", "REJECTED")])
def test_style_findings_block_publishing_but_not_an_internal_read(tmp_path, monkeypatch, ethics, issues, risk, verdict,
                                                                  internal):
    monkeypatch.setattr(bridge, "_run", lambda *a: {"ethics": {"approved": not ethics, "reasons": ethics},
                                                    "critic": {"blocking_issues": issues},
                                                    "firewall": {"risk": risk, "patterns": ["ignore"]}})
    out = bridge.verify(files(tmp_path, "z3-solver 5.1.0.0 is out."), ctx(tmp_path, "daleobanks.verify"))
    assert (out["verdict"], out["internal_verdict"]) == (verdict, internal)
    assert len(out["style_findings"]) == bool(ethics) + bool(issues) and set(out["style_findings"]) <= set(out["findings"])
    long = bridge.verify({**files(tmp_path, "word " * 80)}, ctx(tmp_path, "daleobanks.verify"))
    assert long["internal_verdict"] == "REJECTED"               # over the length limit


def test_live_arming_is_never_forwarded_by_greg(tmp_path, real_organ, monkeypatch):
    monkeypatch.setenv("LIVE", "true")                      # even if the body's environment says LIVE...
    params = files(tmp_path, "z3-solver 5.1.0.0 is on PyPI.")
    out = bridge.publish(params, ctx(tmp_path, "daleobanks.publish"))
    assert out["kill_switch_armed"] is False and out["published"] == {}   # ...GREG never arms DALEOBANKS


def test_the_real_organ_runs_inside_the_confined_namespace_and_reaches_nothing_while_disarmed(tmp_path, real_organ):
    """#26: on a confined body DALEOBANKS's own interpreter runs in a network namespace behind the relay. Its checks
    and its disarmed publishing gate work unchanged there; anything it tried to reach would be journaled."""
    from foundry.systems.segmentation import Journal, Relay
    from greg.worker_isolation import WorkerIsolationError, _backend
    try:
        _backend(require_bubblewrap=True)
    except WorkerIsolationError as exc:
        pytest.skip(f"no bubblewrap network namespaces here: {exc}")
    journal = Journal(tmp_path / "egress-journal.jsonl")
    relay = Relay({}, journal)
    params = files(tmp_path, "z3-solver 5.1.0.0 is on PyPI, after 5.0.0.0.")

    def confined(capability):
        return InvocationContext(workspace=tmp_path / "ws", read_roots=(tmp_path, DALEOBANKS),
                                 secrets=SecretBroker(tmp_path / "s.json"), manifest=BUILTINS[capability][0],
                                 mission_id="m:test", grant_id="grant-test", egress=relay)
    assert bridge.verify(params, confined("daleobanks.verify"))["verdict"] == "VERIFIED"
    out = bridge.publish(params, confined("daleobanks.publish"))
    assert out["status"] == "BLOCKED_BY_DALEOBANKS" and out["published"] == {}
    assert out["daleobanks_ledger"]["chain_ok"] is True
    assert journal.read() == []                         # the disarmed organ asked the relay for nothing


# -- Next-wave item 4: the organ's own gate reason, and the DALEOBANKS grant the founder signed ------------------


def _armed_interpreter(tmp_path) -> str:
    """The founder arms DALEOBANKS (its own LIVE switch) through the interpreter the signed mission names. GREG's
    bridge never sets or forwards LIVE; this shim stands for the founder's own DALEOBANKS environment."""
    shim = tmp_path / "armed-daleobanks" / "python"
    shim.parent.mkdir()
    shim.write_text(f"#!/bin/sh\nLIVE=true exec {PYTHON} \"$@\"\n")
    shim.chmod(0o755)
    return str(shim)


def _environment_arms(interpreter: str) -> bool:
    """Whether this DALEOBANKS lets an inherited LIVE=true arm a new process: asked of its own config, not assumed."""
    code = "from config import get_config; print('ARMED' if get_config().LIVE is True else 'DISARMED')"
    done = subprocess.run([interpreter, "-c", code], cwd=DALEOBANKS, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-500:]
    return done.stdout.split()[-1] == "ARMED"


def test_an_armed_daleobanks_without_its_grant_is_reported_with_its_own_gate_reason(tmp_path, real_organ):
    """Armed and under its rate limit, DALEOBANKS still needs a grant a human approved there for this exact draft.
    Without one its publish authority refuses before any platform call and ledgers why; GREG reports that reason,
    not a guess (before: "rate governor or credentials")."""
    params = {**files(tmp_path, "z3-solver 5.1.0.0 is on PyPI."), "python": _armed_interpreter(tmp_path)}
    out = bridge.publish(params, ctx(tmp_path, "daleobanks.publish"))
    if not _environment_arms(params["python"]):
        # Since DALEOBANKS #98 every process starts disarmed and only an authenticated operator arms a running one.
        # The bridge starts a new process per request, so it cannot post there at all, and must say why.
        assert out["kill_switch_armed"] is False and out["published"] == {}
        assert out["status"] == "BLOCKED_BY_DALEOBANKS" and "disarmed" in out["why"]
        assert [g["reason"] for g in out["publish_gated"]] == ["disarmed_or_disabled"] * len(out["platforms"])
        assert all(r["dry_run"] for r in out["dry_run"].values()) and out["daleobanks_ledger"]["chain_ok"] is True
        return
    assert out["kill_switch_armed"] is True and out["published"] == {}
    assert out["status"] == "BLOCKED_BY_DALEOBANKS" and out["platforms"]
    if not (DALEOBANKS / "services/publish_authority.py").exists():
        # An organ older than DALEOBANKS's publish authority has no grant gate; the report must say so, not invent one.
        assert out["publish_gated"] == [] and "no gate recorded a refusal" in out["why"]
        return
    assert [g["reason"] for g in out["publish_gated"]] == ["no_capability_grant"] * len(out["platforms"])
    assert "no_capability_grant" in out["why"] and "daleobanks_grant" in out["why"]
    assert all(r["dry_run"] for r in out["dry_run"].values())
    assert out["daleobanks_ledger"]["chain_ok"] is True


class _Organ:
    """Stands in for DALEOBANKS's interpreter: records the request GREG sent and answers as the organ would."""

    def __init__(self, answer):
        self.answer, self.requests = answer, []

    def __call__(self, argv, input, **kwargs):
        import json
        import subprocess
        self.requests.append(json.loads(input))
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(self.answer), stderr="")


def _stub(tmp_path, monkeypatch, answer):
    organ = _Organ(answer)
    monkeypatch.setattr(bridge.subprocess, "run", organ)
    root = tmp_path / "organ"
    (root / ".venv" / "bin").mkdir(parents=True)
    python = root / ".venv" / "bin" / "python"
    python.write_text("#!/bin/sh\n")
    python.chmod(0o755)
    (tmp_path / "draft.txt").write_text("text")
    context = InvocationContext(workspace=tmp_path / "ws", read_roots=(tmp_path,),
                                secrets=SecretBroker(tmp_path / "s.json"), manifest=BUILTINS["daleobanks.publish"][0],
                                mission_id="m:test", grant_id="grant-test")
    return organ, {"daleobanks_root": str(root), "draft": str(tmp_path / "draft.txt")}, context


ARMED = {"kill_switch_armed": True, "platforms": ["x"], "results": {"x": {"post_id": "dry-1", "dry_run": True}},
         "ethics": {}, "critic": {}}


def test_the_founder_signed_daleobanks_grant_is_forwarded_exactly_and_never_minted(tmp_path, monkeypatch):
    organ, params, context = _stub(tmp_path, monkeypatch, {**ARMED, "publish_gated": [
        {"platform": "x", "reason": "content_outside_approved_intent", "capability_grant_id": "cg_7"}]})
    out = bridge.publish({**params, "daleobanks_grant": "cg_7", "draft_id": "draft-42"}, context)
    [request] = organ.requests
    assert request["daleobanks_grant"] == "cg_7" and request["draft_id"] == "draft-42"
    assert "LIVE" not in str(request)
    assert out["status"] == "BLOCKED_BY_DALEOBANKS" and "content_outside_approved_intent" in out["why"]
    assert "no DALEOBANKS grant reached" not in out["why"]          # a grant did reach it; its reason is the truth
    organ.requests.clear()
    bridge.publish(params, context)                                   # nothing signed: nothing forwarded
    assert "daleobanks_grant" not in organ.requests[0] and "draft_id" not in organ.requests[0]


@pytest.mark.parametrize("extra", [{"daleobanks_grant": "cg_7"}, {"draft_id": "d"},
                                   {"daleobanks_grant": "cg 7; rm", "draft_id": "d"},
                                   {"daleobanks_grant": 7, "draft_id": "d"}])
def test_a_half_or_malformed_daleobanks_grant_reference_is_refused_before_daleobanks_runs(tmp_path, monkeypatch,
                                                                                          extra):
    from greg.capabilities import CapabilityError
    organ, params, context = _stub(tmp_path, monkeypatch, ARMED)
    with pytest.raises(CapabilityError, match="go together"):
        bridge.publish({**params, **extra}, context)
    assert organ.requests == []


def test_armed_with_no_gate_recorded_says_credentials_not_the_rate_governor(tmp_path, monkeypatch):
    _, params, context = _stub(tmp_path, monkeypatch, {**ARMED, "publish_gated": []})
    out = bridge.publish(params, context)
    assert out["status"] == "BLOCKED_BY_DALEOBANKS" and "no gate recorded a refusal" in out["why"]
    assert "rate governor" not in out["why"]


def test_the_real_organ_is_found_from_greg_test_daleobanks_as_the_other_organ_tests_take_it(tmp_path):
    """Acceptance E.G4: the bridge tests looked only for ../DALEOBANKS/.venv beside the Kernel checkout, so they
    skipped wherever the organ was named by GREG_TEST_DALEOBANKS (test_real_organs' variable) or lived elsewhere."""
    sibling = tmp_path / "beside" / "DALEOBANKS"
    root, python, by = _locate({"GREG_TEST_DALEOBANKS": "/o/D"}, sibling)
    assert (root, python, by) == (Path("/o/D"), Path("/o/D/.venv/bin/python"), "GREG_TEST_DALEOBANKS")
    root, python, _ = _locate({"GREG_TEST_DALEOBANKS": "/o/D", "GREG_TEST_DALEOBANKS_PYTHON": "/v/bin/python"}, sibling)
    assert (root, python) == (Path("/o/D"), Path("/v/bin/python"))
    # CI's pair wins over the test variable; with neither, the sibling checkout's .venv is the fallback.
    root, python, by = _locate({"UNIIMENTE_DALEOBANKS_ROOT": "/ci/d", "UNIIMENTE_DALEOBANKS_PYTHON": "/ci/py",
                                "GREG_TEST_DALEOBANKS": "/o/D"}, sibling)
    assert (root, python, by) == (Path("/ci/d"), Path("/ci/py"), "UNIIMENTE_DALEOBANKS_ROOT")
    assert _locate({}, sibling) == (sibling, sibling / ".venv/bin/python", "../DALEOBANKS")
