"""SG-A42: selective disclosure, challenge by re-derivation, and a recorded institutional response."""
from __future__ import annotations

import json

import pytest

from greg.cognition import challenge as ch
from greg.cognition.contracts import CognitionError
from greg.cognition.cortex import reason, registry_view

REQUEST = {"problem_id": "pkg:demo", "operation": "estimate",
           "data": {"factors": [{"name": "n", "low": 2, "central": 3, "high": 4}, {"name": "p", "low": 5, "central": 6, "high": 7}]}}


@pytest.fixture(scope="module")
def receipt():
    return reason(REQUEST, registry=registry_view())


def test_disclosed_fields_travel_clear_withheld_ones_only_as_commitments(receipt):
    pkg, salts = ch.package(receipt, ["output"])
    assert ch.verify_package(pkg) and pkg["authority_created"] is False
    assert pkg["disclosed"]["output"] == receipt["output"] and pkg["disclosed"]["receipt_id"] == receipt["receipt_id"]
    assert "proof_artifact" in pkg["withheld_commitments"] and "proof_artifact" not in pkg["disclosed"]
    assert json.dumps(receipt["proof_artifact"]) not in json.dumps(pkg)
    assert ch.reveal_matches(pkg, "proof_artifact", receipt["proof_artifact"], salts["proof_artifact"])
    forged = json.loads(json.dumps(receipt["proof_artifact"])); forged["range"]["central"] = 99
    assert not ch.reveal_matches(pkg, "proof_artifact", forged, salts["proof_artifact"])
    assert not ch.reveal_matches(pkg, "proof_artifact", receipt["proof_artifact"], "wrong-salt")


def test_a_tampered_package_fails_and_unknown_fields_cannot_be_disclosed(receipt):
    pkg, _ = ch.package(receipt, ["output"])
    tampered = json.loads(json.dumps(pkg)); tampered["disclosed"]["output"]["central"] = 1
    assert not ch.verify_package(tampered)
    with pytest.raises(CognitionError, match="does not have"):
        ch.package(receipt, ["salary"])


def test_a_challenge_upholds_a_true_receipt_and_refutes_a_forged_one(receipt):
    upheld = ch.challenge(receipt, REQUEST)
    assert upheld["verdict"] == "UPHELD" and upheld["differing_fields"] == [] and upheld["authority_created"] is False
    forged = {**receipt, "output": {**receipt["output"], "central": 99}}
    refuted = ch.challenge(forged, REQUEST)
    assert refuted["verdict"] == "REFUTED" and refuted["differing_fields"] == ["output"]
    other = {**REQUEST, "data": {"factors": [{"name": "n", "low": 1, "central": 1, "high": 1}]}}
    assert ch.challenge(receipt, other)["verdict"] == "NOT_REPRODUCIBLE"


def test_an_institution_may_accept_dispute_or_decline_and_proof_never_compels(receipt):
    pkg, _ = ch.package(receipt, ["output"])
    base = {"actor": "county clerk (role)", "process": "records review", "date": "2026-12-15",
            "appeal_path": "written appeal to the clerk's supervisor"}
    accepted = ch.institutional_response(pkg, response="accepted", **base)
    assert accepted["proof_compels_acceptance"] is False and accepted["package_id"] == pkg["package_id"]
    disputed = ch.institutional_response(pkg, response="disputed", grounds=["jurisdiction"], **base)
    assert disputed["grounds"] == ["jurisdiction"] and disputed["record_id"] != accepted["record_id"]
    with pytest.raises(CognitionError, match="names its grounds"):
        ch.institutional_response(pkg, response="disputed", **base)
    with pytest.raises(CognitionError, match="names its actor"):
        ch.institutional_response(pkg, response="declined", **{**base, "appeal_path": ""})
    with pytest.raises(CognitionError, match="must be one of"):
        ch.institutional_response(pkg, response="compelled", **base)
    tampered = {**pkg, "disclosed": {}}
    with pytest.raises(CognitionError, match="digest"):
        ch.institutional_response(tampered, response="accepted", **base)


def test_the_cli_challenges_and_packages_without_writing(tmp_path, receipt, capsys):
    from greg.cli import main
    rpath, qpath = tmp_path / "receipt.json", tmp_path / "request.json"
    rpath.write_text(json.dumps(receipt)); qpath.write_text(json.dumps(REQUEST))
    before = sorted(p.name for p in tmp_path.iterdir())
    assert main(["--home", str(tmp_path / "home"), "cognition", "challenge", "--receipt", str(rpath), "--request", str(qpath)]) == 0
    assert json.loads(capsys.readouterr().out)["verdict"] == "UPHELD"
    assert main(["--home", str(tmp_path / "home"), "cognition", "package", "--receipt", str(rpath), "--disclose", "output"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert ch.verify_package(out["package"]) and "proof_artifact" in out["keep_private_salts"]
    assert sorted(p.name for p in tmp_path.iterdir()) == before
