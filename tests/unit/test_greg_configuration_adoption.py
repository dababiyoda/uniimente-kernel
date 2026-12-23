"""Mission J gap G9: a configuration protected evolution retained is used only after the founder signs its digest,
every receipt names the configuration that answered, a pre-declared canary on later cases keeps it or returns the
genome to the incumbent, and the founder's own rollback always works.

The retained record is synthetic: its cycle items are the generator's seeds 910000-910003 and its later cases seeds
910100-910130, outside every admission and P8 seed. The founder key is generated per test. Cycle 6's real record is
read and checked, never adopted.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json

import pytest

from greg import asks, tribunal
from greg.body import Body, status
from greg.cognition import adoption as A
from greg.cognition import evolution as E
from greg.cognition.contracts import digest
from greg.cognition.genomes import developmental as D
from greg.founder import DEVICE_KINDS, FounderAuthError, sign_command
from greg.missions import MissionError
from tests.greg_fixtures import Clock, horizon, make_body, mission, signed

CID = "cognition.develop_constraint_release"
INCUMBENT = E.cr_target().validate(D.CR_DEFAULT_CONFIG)
CANDIDATE = E.cr_target().validate({**INCUMBENT, "p_restart": 0.6})
ADOPTED, SHIPPED = digest(CANDIDATE), digest(INCUMBENT)
WINS, LOSSES = (910100, 910102, 910103), (910104, 910105, 910111)     # what each later case measures (checked below)


def sha(path):
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def write_record(root, name="synthetic", **changes):
    """A cycle record as evolution.cycle writes one, with its freeze beside it."""
    run = root / name
    run.mkdir(parents=True)
    seals = {"train": "sha256:" + "1" * 64, "heldout": "sha256:" + "2" * 64}
    inputs = {"target": "constraint_release", "rule": E.RULE, "seals": seals,
              "split": {"train": ["s910000", "s910001"], "heldout": [f"s{910002 + i % 2}" for i in range(40)]}}
    (run / "freeze.json").write_text(json.dumps({"inputs": inputs}))
    record = {"schema": "greg-protected-evolution/1", "target": "constraint_release", "rule": E.RULE,
              "freeze": {"sha256": sha(run / "freeze.json")}, "evaluator_seals": seals,
              "execution": {"recorded": True}, "incumbent": {"id": E.config_id(INCUMBENT), "config": INCUMBENT},
              "candidate": {"id": E.config_id(CANDIDATE), "config": CANDIDATE},
              "heldout": {"n": 40, "candidate_wins": 24, "candidate_losses": 8,
                          "sign_test_p_one_sided": round(E.sign_test(24, 8), 6),
                          "candidate_mean_loss": 0.005, "incumbent_mean_loss": 0.008},
              "decision": "RETAIN", "authority_created": False,
              "proposal": {"change": {"from": INCUMBENT, "to": CANDIDATE}, "rollback": {"config": INCUMBENT}}}
    path = run / "cycle.json"
    path.write_text(json.dumps({**record, **changes}))
    return path


@pytest.fixture
def evidence(tmp_path, monkeypatch):
    root = tmp_path / "evidence"
    monkeypatch.setattr(A, "EVIDENCE", root)
    monkeypatch.setattr(A, "CANARY", {**A.CANARY, "pairs": 2})
    write_record(root)
    return root


def command(root, name="synthetic", **changes):
    return {"capability_id": CID, "configuration": ADOPTED, "record": f"{name}/cycle.json",
            "record_sha256": sha(root / name / "cycle.json"), **changes}


def solve_mission(mid, seeds):
    """A signed mission whose checks each ask the genome one later case; it closes on the answers and is appraised."""
    checks, geometry = [], {"epistemic_class": "optimization", "latency_limit": 25}
    for seed in seeds:
        data, _ = D.constraint_release_instance(seed)
        checks.append({"check_id": f"s{seed}", "description": f"case {seed}", "sensor": {
            "capability": CID, "target": f"cognition:s{seed}", "params": {
                "problem_id": f"p{seed}", "operation": "release_recombine_pipeline", "data": data,
                "geometry": geometry}}, "predicate": {"op": "equals", "field": "abstention_state", "value": "NONE"}})
    return mission(mid, checks=checks, strategies=[], capabilities=[CID], targets=("cognition:*",),
                   ceiling="read_only")


class Rig:
    def __init__(self, tmp_path):
        self.home, self.key, self.body_id, _ = make_body(tmp_path)
        self.clock = Clock()

    @contextmanager
    def open(self):
        with Body(self.home, clock=self.clock) as body:
            body.boot()
            yield body

    def sign(self, body, kind, value, key=None):
        self.clock.advance(1)
        return body.apply(signed(key or self.key, self.body_id, kind, value, now=self.clock()))

    def run(self, body, mid, seeds, ticks=1):
        self.sign(body, "MISSION", solve_mission(mid, seeds))
        for _ in range(ticks):
            body.tick()
            self.clock.advance(31)


def answered(body):
    """The configuration each cognition receipt on the ledger names, checked against the one its certificate ran."""
    out = []
    for r in body.ledger.by_type("receipt"):
        proof = (r.payload["result"].get("output") or {}).get("proof_artifact")
        if proof:
            named = proof.get("configuration")
            assert digest(proof["certificate"]["search_config"]) == (named["digest"] if named else SHIPPED)
            out.append(named)
    return out


def facts(body):
    return [e.type.removeprefix("greg.configuration.") for e in body.journal.replay("configuration.")]


@pytest.fixture
def rig(tmp_path):
    pytest.importorskip("networkx")
    return Rig(tmp_path)


# ------------------------------------------------------------------ what is refused, and why
@pytest.mark.parametrize("changes, why", [
    ({"decision": "REJECT"}, "the record's decision is REJECT, not RETAIN"),
    ({"authority_created": True}, "not a recorded cycle"),
    ({"execution": {"recorded": False}}, "not a recorded cycle"),
    ({"candidate": {"id": E.config_id(INCUMBENT), "config": CANDIDATE}}, "contradicts itself"),
    ({"proposal": {"change": {"from": INCUMBENT, "to": INCUMBENT}, "rollback": {"config": INCUMBENT}}},
     "contradicts itself"),
    ({"heldout": {"n": 40, "candidate_wins": 17, "candidate_losses": 15, "sign_test_p_one_sided":
                  round(E.sign_test(17, 15), 6), "candidate_mean_loss": 0.005, "incumbent_mean_loss": 0.008}},
     "held-out numbers do not support RETAIN"),
    ({"heldout": {"n": 40, "candidate_wins": 24, "candidate_losses": 8, "sign_test_p_one_sided": 0.001,
                  "candidate_mean_loss": 0.005, "incumbent_mean_loss": 0.008}}, "held-out numbers do not support"),
    ({"evaluator_seals": {}}, "freeze does not match its record"),
    ({"freeze": {"sha256": "sha256:" + "0" * 64}}, "freeze does not match its record"),
    ({"heldout": None}, "malformed"),
    ({"target": "nothing"}, "known target"),
])
def test_a_record_that_does_not_support_the_adoption_is_refused(evidence, changes, why):
    write_record(evidence, "bad", **changes)
    with pytest.raises(A.AdoptionError, match=why):
        A.check(**command(evidence, "bad"))


def test_a_configuration_outside_the_space_or_a_moved_incumbent_is_refused(evidence):
    outside = {**CANDIDATE, "p_restart": 1.5}
    parts = {"candidate": {"id": E.config_id(outside), "config": outside},
             "proposal": {"change": {"from": INCUMBENT, "to": outside}, "rollback": {"config": INCUMBENT}}}
    write_record(evidence, "outside", **parts)
    with pytest.raises(A.AdoptionError, match="outside the target's declared space"):
        A.check(**command(evidence, "outside", configuration=digest(outside)))
    other = {**INCUMBENT, "p_restart": 0.1}
    write_record(evidence, "moved", incumbent={"id": E.config_id(other), "config": other},
                 proposal={"change": {"from": other, "to": CANDIDATE}, "rollback": {"config": other}})
    with pytest.raises(A.AdoptionError, match="no longer the incumbent"):
        A.check(**command(evidence, "moved"))


def test_a_target_whose_later_cases_carry_no_truth_is_refused(evidence, monkeypatch):
    monkeypatch.setattr(A, "LATER_CASES", {})
    with pytest.raises(A.AdoptionError, match="a canary could not watch"):
        A.check(**command(evidence))


def test_only_the_founders_signature_on_the_exact_configuration_adopts(evidence, rig):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from greg.founder import public_bytes
    good, stranger, device = command(evidence), Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    assert "CAPABILITY_ATTACH" not in DEVICE_KINDS and "CAPABILITY_DETACH" not in DEVICE_KINDS
    with rig.open() as body:
        rig.sign(body, "DEVICE_ENROLL", {"public_key": public_bytes(device.public_key()).hex(), "label": "phone",
                                         "kinds": ["DECISION"], "expires_at": horizon(30)})
        for key in (stranger, device):
            with pytest.raises(FounderAuthError):
                rig.sign(body, "CAPABILITY_ATTACH", good, key=key)
        unsigned = sign_command(rig.key, "CAPABILITY_ATTACH", good, body_id=rig.body_id, now=rig.clock())
        with pytest.raises(FounderAuthError):
            body.apply({**unsigned, "signature": "00" * 64})
        for changed, why in (({"configuration": SHIPPED}, "not the configuration signed"),
                             ({"capability_id": "cognition.develop_repair"}, "the record is about"),
                             ({"record_sha256": "sha256:" + "0" * 64}, "not the one signed"),
                             ({"record": "../../secret.json"}, "no evolution record"),
                             ({"record": "missing/cycle.json"}, "no evolution record"),
                             ({"note": "x"}, "takes exactly")):
            with pytest.raises(ValueError, match=why):
                rig.sign(body, "CAPABILITY_ATTACH", {**good, **changed})
        with pytest.raises(MissionError, match="unknown capability"):
            rig.sign(body, "CAPABILITY_ATTACH", {**good, "capability_id": "cognition.nothing"})
        (evidence / "synthetic" / "cycle.json").write_text(
            (evidence / "synthetic" / "cycle.json").read_text().replace("0.005", "0.004"))
        with pytest.raises(ValueError, match="not the one signed"):           # tampered after the founder read it
            rig.sign(body, "CAPABILITY_ATTACH", good)
        body.tick()
        assert facts(body) == [] and body.registry.state[CID] == "VERIFIED"    # nothing adopted, nothing attached


def test_the_body_never_adopts_by_itself(evidence, rig):
    with rig.open() as body:
        rig.sign(body, "CAPABILITY_ATTACH", {"capability_id": CID})
        rig.run(body, "m:none", WINS[:1])
        assert facts(body) == [] and answered(body) == [None]     # the retained record is there; the shipped one ran


# ------------------------------------------------------------------ use, canary, rollback
def test_adopt_use_canary_keep_and_founder_rollback_across_restarts(evidence, rig):
    with rig.open() as body:
        rig.sign(body, "CAPABILITY_ATTACH", {"capability_id": CID})
        applied = rig.sign(body, "CAPABILITY_ATTACH", command(evidence))["result"]
        assert applied["configuration"] == ADOPTED and applied["incumbent"] == SHIPPED
        assert body.registry.state[CID] == "ATTACHED"                          # the capability's own state is untouched
        with pytest.raises(ValueError, match="already adopted"):
            rig.sign(body, "CAPABILITY_ATTACH", command(evidence))
        rig.run(body, "m:one", (910000, WINS[0]))                               # the first is one of the cycle's items
        assert {c["digest"] for c in answered(body)} == {ADOPTED}
        [pair] = [e.payload for e in body.journal.replay("configuration.canary_pair")]
        assert pair["adopted_loss"] < pair["incumbent_loss"] and pair["case"] not in A.adoptions(
            body.journal)[0]["cycle_items"]
    with rig.open() as body:                                                      # a restart in the middle of the canary
        assert A.summary(body.journal)[0]["state"] == "CANARY"
        rig.run(body, "m:two", WINS[:2])                                        # the first case again counts once
        assert facts(body) == ["adopted", "canary_pair", "canary_pair", "kept"]
        verdicts = [e.payload["verdict"] for e in body.journal.replay("mission.appraised")]
        assert verdicts == ["VERIFIED", "VERIFIED"]             # the separate appraiser re-ran the same configuration
        assert D.CR_DEFAULT_CONFIG == INCUMBENT                                 # no shipped constant changed
    with rig.open() as body:
        assert A.in_force(body.journal)["develop_constraint_release"]["digest"] == ADOPTED
        before = len(answered(body))
        with pytest.raises(ValueError, match="is not adopted"):
            rig.sign(body, "CAPABILITY_DETACH", {"capability_id": CID, "configuration": SHIPPED})
        back = rig.sign(body, "CAPABILITY_DETACH", {"capability_id": CID, "configuration": ADOPTED})["result"]
        assert back["configuration"] == SHIPPED and body.registry.state[CID] == "ATTACHED"
        rig.run(body, "m:three", WINS[2:])
        assert {c["digest"] for c in answered(body)[before:] if c["basis"] == "incumbent after rollback"} == {SHIPPED}
        [row] = A.summary(body.journal)
        assert row["state"] == "ROLLED_BACK" and row["ended"]["by"] == "founder command"
        assert not body.journal.replay("decision.requested")                 # the founder did it: nothing to tell
        assert body.ledger.verify_chain()[0]


def test_a_failed_canary_rolls_back_by_itself_and_tells_the_founder_once(evidence, rig):
    with rig.open() as body:
        rig.sign(body, "CAPABILITY_ATTACH", {"capability_id": CID})
        rig.sign(body, "CAPABILITY_ATTACH", command(evidence))
        rig.run(body, "m:bad", LOSSES[:2])
        assert facts(body) == ["adopted", "canary_pair", "canary_pair", "rolled_back"]
        body.tick()
        [ask] = [e.payload for e in body.journal.replay("decision.requested")]
        assert ask["capability_id"] == CID and ADOPTED in ask["why_now"] and "0 wins, 2 losses" in ask["why_now"]
        assert "only recorded" in asks.surface(ask)["answer_effect"]
        report = tribunal.morning_report(body.journal, body.engine)
        assert report["configuration_adoptions"][0]["ended"]["by"] == "canary rule"
    with rig.open() as body:
        before = len(answered(body))
        rig.run(body, "m:after", LOSSES[2:])
        assert SHIPPED in {c["digest"] for c in answered(body)[before:]}
        assert facts(body)[-1] == "rolled_back" and len(body.journal.replay("decision.requested")) == 1
        # a new founder signature starts a new canary; nothing else does
        rig.sign(body, "CAPABILITY_ATTACH", command(evidence))
        assert A.adoptions(body.journal)[-1]["state"] == "CANARY" and not A.adoptions(body.journal)[-1]["pairs"]
    assert status(rig.home)["configuration_adoptions"][0]["state"] == "ROLLED_BACK"


def test_an_adoption_lapses_when_the_genome_it_was_measured_on_changes(evidence, rig, monkeypatch):
    with rig.open() as body:
        rig.sign(body, "CAPABILITY_ATTACH", command(evidence))
        family, version, pinned = E.EVOLVABLE_CONFIG_PINS["constraint_release"]
        monkeypatch.setitem(E.EVOLVABLE_CONFIG_PINS, "constraint_release", (family, "9.9.9", pinned))
        assert A.in_force(body.journal) == {} and A.summary(body.journal)[0]["state"] == "LAPSED"


def test_a_compiled_and_a_composed_answer_name_the_configuration_too(evidence, rig):
    data, _ = D.constraint_release_instance(WINS[0])
    request = {"problem_id": "c", "operation": "release_recombine_pipeline", "data": data,
               "geometry": {"epistemic_class": "optimization", "latency_limit": 25}}
    compiled = {"check_id": "k", "description": "compiled", "sensor": {
        "capability": "cognition.solve", "target": "cognition:k", "params": {"problem_id": "k", "compile": {
            "geometry": {"geometry": "optimization", "latency_budget": 25},
            "data": D.constraint_release_instance(WINS[1])[0]}}},
        "predicate": {"op": "equals", "field": "state", "value": "none"}}
    check = {"check_id": "c", "description": "composed", "sensor": {
        "capability": "cognition.compose", "target": "cognition:c", "params": {"requests": [request]}},
        "predicate": {"op": "equals", "field": "authority_created", "value": False}}
    with rig.open() as body:
        rig.sign(body, "CAPABILITY_ATTACH", {"capability_id": CID})
        rig.sign(body, "CAPABILITY_ATTACH", command(evidence))
        rig.sign(body, "MISSION", mission("m:compose", checks=[check, compiled], strategies=[], ceiling="read_only",
                                          capabilities=["cognition.compose", "cognition.solve"], targets=("cognition:*",)))
        body.tick()
        outputs = [r.payload["result"]["output"] for r in body.ledger.by_type("receipt")]
        [composed] = [o for o in outputs if "receipts" in o]
        [answer] = [o for o in outputs if "selected_receipt" in o]
        for receipt in (composed["receipts"][0], answer["selected_receipt"]):
            assert receipt["proof_artifact"]["configuration"]["digest"] == ADOPTED
        assert len(A.adoptions(body.journal)[0]["pairs"]) == 2                  # and both are canary cases


# ------------------------------------------------------------------ the rule and the measurement
def pair(adopted, incumbent):
    return {"adopted_loss": adopted, "incumbent_loss": incumbent}


def test_the_rule():
    rule = {"pairs": 6, "harm_alpha": 0.05}
    assert A.verdict(rule, [pair(0.1, 0.2)] * 5) is None
    assert A.verdict(rule, [pair(0.1, 0.2)] * 6)[0] == "KEEP"
    assert A.verdict(rule, [pair(0.1, 0.1)] * 6)[0] == "KEEP"                  # identical answers are no harm
    assert A.verdict(rule, [pair(0.3, 0.2)] + [pair(0.1, 0.1)] * 5)[0] == "ROLL_BACK"             # a worse mean
    assert A.verdict(rule, [pair(0.1, 9.0)] + [pair(0.2, 0.1)] * 5)[0] == "KEEP"          # 5 of 6 is not significant
    assert A.verdict({**rule, "pairs": 7}, [pair(0.1, 9.0)] + [pair(0.2, 0.1)] * 6)[0] == "KEEP"
    assert A.verdict({**rule, "pairs": 8}, [pair(0.1, 9.0)] + [pair(0.2, 0.1)] * 7)[0] == "ROLL_BACK"
    assert A.verdict(rule, [pair(None, None)])[0] == "ROLL_BACK"                 # one wrong answer, at once
    assert A.verdict(rule, [pair(0.1, None)] * 6)[0] == "KEEP"
    assert A.verdict(rule, [pair(0.1, 0.2)] * 6 + [pair(9.0, 0.1)] * 6)[0] == "KEEP"    # the first six decide
    assert A.CANARY["pairs"] == 12


def test_a_later_case_withholds_its_truth_from_both_configurations():
    data, _ = D.constraint_release_instance(WINS[0])
    identity, visible, truth = A._release_case(data)
    assert truth["test"] == data["validation"][5:] and visible["validation"] == data["validation"][:5]
    assert visible["train"] == data["train"] and len(truth["optimum"]) == 5
    assert identity == A._release_case({**data, "seed": 1, "budget": 40})[0]
    assert A._release_case({**data, "validation": data["validation"][:7]}) is None
    assert A._release_case({"train": []}) is None
    assert A._release_used(f"s{WINS[0]}") == identity


def test_a_case_that_could_not_be_measured_is_recorded_and_never_a_pair(evidence, rig, monkeypatch):
    def fail(*a, **k):
        raise E.EvolutionError("sandbox exited 1")
    monkeypatch.setattr(E, "run_candidate", fail)
    with rig.open() as body:
        rig.sign(body, "CAPABILITY_ATTACH", {"capability_id": CID})
        rig.sign(body, "CAPABILITY_ATTACH", command(evidence))
        rig.run(body, "m:host", WINS[:2])
        [row] = A.summary(body.journal)
        assert row["state"] == "CANARY" and row["canary_pairs"] == 0 and row["unmeasured_cases"] == 2


def test_the_worker_refuses_a_configuration_that_is_not_its_digest():
    data, _ = D.constraint_release_instance(WINS[0])
    with pytest.raises(A.CognitionError, match="does not match its digest"):
        A.run_configured("develop_constraint_release", data, {}, {
            "target": "constraint_release", "config": CANDIDATE, "digest": SHIPPED, "adoption": "x", "basis": "x"})


def test_cycle_6_would_pass_the_check_and_nothing_here_adopts_it():
    path = "2026-10-16-cr-6/cycle-cr-6.json"
    found = A.check(CID, "sha256:4398ea71018f" + digest(json.loads((A.EVIDENCE / path).read_text())["candidate"][
        "config"])[19:], path, sha(A.EVIDENCE / path))
    assert found["incumbent"] == SHIPPED and found["config"]["p_restart"] == 0.807


def test_the_cli_signs_the_record_it_read(evidence, rig, tmp_path, capsys):
    from greg import cli
    common = ["--home", str(rig.home)]
    key = ["--key", str(tmp_path / "founder.pem"), "--no-passphrase"]
    assert cli.main([*common, "attach", CID, "--configuration", ADOPTED, "--record", "synthetic/cycle.json", *key]) == 0
    with rig.open() as body:
        body.tick()
        assert facts(body) == ["adopted"]
    assert cli.main([*common, "detach", CID, "--configuration", ADOPTED, *key]) == 0
    with rig.open() as body:
        body.tick()
        assert facts(body) == ["adopted", "rolled_back"]
    capsys.readouterr()
    assert cli.main([*common, "attach", CID, "--configuration", ADOPTED, *key]) != 0          # no record named
