"""market.settle's rule, unit level: a charge inside a Gate's executor is honoured only for that Gate's own open,
founder-approved dispatch of exactly this case and amount (acceptance G.G1). The Body run is
tests/integration/test_mission_g_business_loop.py. Synthetic only: a loopback emulator, test-mode key."""
from __future__ import annotations

from pathlib import Path

import pytest

from foundry.systems import payments
from foundry.systems.kernel_stack import ClaimedDispatch
from greg import market_settlement
from greg.capabilities import BUILTINS, CapabilityError, InvocationContext, SecretBroker
from provenance.commit_witness import sha256_obj
from provenance.ledger import EvidenceLedger

RECEIPT = "sha256:" + "ab" * 32
ACTION = "greg.market.settle"
TARGET = "buyer:match:r1a"


def payload(case="match:r1a", amount=8500):
    return {"capability": "market.settle", "params": {"case_id": case, "amount_cents": amount, "base": "x"},
            "manifest_digest": "sha256:" + "0" * 64}


def ledger_with(*, claim=True, claim_payload=None, approved=True, receipted=False, claims=1):
    ledger = EvidenceLedger("sha256:" + "c" * 64, None)
    for _ in range(claims if claim else 0):
        ledger.append("grant_dispatch", {"proposal_id": "p1", "grant_id": "g1", "witness_id": "w1",
                                         "effect_digest": sha256_obj({"payload": claim_payload or payload(),
                                                                      "target": TARGET, "action_class": ACTION})})
    ledger.append("event", {"type": "greg.authority.grant_issued", "grant_id": "g1", "proposal_id": "p1",
                            "founder_approved_scope": approved})
    if receipted:
        ledger.append("receipt", {"grant_id": "g1", "result": {}})
    return ledger


@pytest.fixture
def emulator():
    server, emu = payments.start_emulator()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", emu
    finally:
        server.shutdown()
        server.server_close()


def charge(tmp_path, base, ledger, *, case="match:r1a", amount=8500, gate=None, grant=None, root="rail"):
    rail = payments.Rail(tmp_path / root, api_key="sk_test_emulator", base=base, gate=gate)
    dispatch = ClaimedDispatch(ledger, grant_id="g1", action_class=ACTION, target=TARGET, payload=payload())
    return rail.charge(case_id=case, customer="party:buyer", amount_cents=amount, delivery_receipt=RECEIPT,
                       dispatch=dispatch, grant=grant)


@pytest.mark.parametrize("ledger_kw, why", [
    (dict(claim=False), "holds 0 dispatch claims"),
    (dict(claims=2), "holds 2 dispatch claims"),
    (dict(claim_payload=payload(amount=9999)), "different effect"),
    (dict(approved=False), "not issued on a founder approval"),
    (dict(receipted=True), "already receipted"),
])
def test_a_dispatch_the_governing_ledger_does_not_hold_open_and_approved_moves_no_money(tmp_path, emulator, ledger_kw,
                                                                                         why):
    base, emu = emulator
    with pytest.raises(payments.PaymentError, match=why):
        charge(tmp_path, base, ledger_with(**ledger_kw))
    assert emu.intents == {}


def test_the_dispatch_binds_case_and_amount(tmp_path, emulator):
    base, emu = emulator
    for case, amount in (("match:r1b", 8500), ("match:r1a", 100)):
        with pytest.raises(payments.PaymentError, match="different case or amount"):
            charge(tmp_path, base, ledger_with(), case=case, amount=amount)
    assert emu.intents == {}


def test_one_gate_governs_a_charge(tmp_path, emulator):
    base, emu = emulator
    from foundry.systems.kernel_stack import gate_stack
    with pytest.raises(payments.PaymentError, match="governed by one Gate"):
        charge(tmp_path, base, ledger_with(), gate=gate_stack()[0])
    assert emu.intents == {}


def test_an_open_approved_dispatch_charges_once_and_is_labelled_synthetic(tmp_path, emulator):
    base, emu = emulator
    out = charge(tmp_path, base, ledger_with())
    assert out["status"] == "settled" and out["money"] == "synthetic" and out["livemode"] is False
    with pytest.raises(payments.PaymentError, match="already charged"):
        charge(tmp_path, base, ledger_with())
    assert emu.balance()["gross_cents"] == 8500 and len(emu.intents) == 1


def ctx(tmp_path):
    return InvocationContext(tmp_path / "ws", (tmp_path,), SecretBroker(tmp_path / "vault.json"),
                             BUILTINS["market.settle"][0])


@pytest.mark.parametrize("base", ["https://api.stripe.com", "http://10.0.0.1:80", "http://127.0.0.1", "http://localhost:9",
                                  "http://127.0.0.1:9/v1", ""])
def test_settlement_reaches_only_the_loopback_emulator(tmp_path, base):
    with pytest.raises(CapabilityError, match="loopback"):
        market_settlement.settle({"case_id": "match:r1a", "amount_cents": 1, "base": base}, ctx(tmp_path))


def test_settlement_needs_the_missions_ledger(tmp_path):
    with pytest.raises(CapabilityError, match="canonical ledger"):
        market_settlement.settle({"case_id": "match:r1a", "amount_cents": 1, "base": "http://127.0.0.1:9"},
                                 ctx(tmp_path))


@pytest.mark.parametrize("match, why", [
    (None, "not a verified match"),
    ({"status": "refuted", "verification": {"verdict": "REFUTED", "verifier": "party:v"}}, "not a verified match"),
    ({"status": "verified", "verification": {"verdict": "VERIFIED", "verifier": "party:v"}, "price_cents": 1},
     "not the approved"),
    ({"status": "verified", "verification": {"verdict": "VERIFIED", "verifier": "party:y"}, "price_cents": 8500},
     "own delivery"),
])
def test_only_an_independently_verified_match_at_the_approved_price_is_charged(tmp_path, emulator, monkeypatch,
                                                                              match, why):
    base, emu = emulator
    state = {"rules": {"take_bps": 500}, "matches": {} if match is None else {
        "match:r1a": {"match_id": "match:r1a", "buyer": "party:buyer", "supplier": "party:y",
                      "delivery_receipt": RECEIPT, "price_cents": 8500, **match}}}
    monkeypatch.setattr(market_settlement, "_receipted_market", lambda c: state)
    with pytest.raises(CapabilityError, match=why):
        market_settlement.settle({"case_id": "match:r1a", "amount_cents": 8500, "base": base}, ctx(tmp_path))
    assert emu.intents == {} and not (Path(tmp_path) / "ws" / "settlement").exists()


def test_settle_is_financial_and_needs_the_founder(tmp_path):
    manifest = BUILTINS["market.settle"][0]
    assert manifest.consequence_class == "financial" and manifest.genome().authority.requires_human
    assert BUILTINS["market.settlement"][0].consequence_class == "read_only"


def test_status_reads_the_processor_for_a_settled_charge_and_reconciles(tmp_path, emulator):
    """The SDK's PaymentIntent is not a dict: reading it as one made every settled reading 'incomplete', and the Body
    blocked the mission on repeated sensor failure right after the founder-approved charge."""
    base, emu = emulator
    c = ctx(tmp_path)
    assert market_settlement.status({"base": base}, c)["detail"] == "nothing settled yet"
    charge(c.workspace, base, ledger_with(), root="settlement/rail")
    out = market_settlement.status({"base": base}, c)
    assert "complete" not in out, out.get("detail")
    assert out["charges"]["match:r1a"]["status"] == "settled" and out["charged"] == 1
    assert out["processor"]["match:r1a"] == {"amount_received": 8500, "status": "succeeded", "livemode": False}
    assert out["synthetic"] is True and out["reconciled"] is True
