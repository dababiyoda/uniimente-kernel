"""Mission G (business operating loop) on a real Body process: acceptance gaps G.G1 and G.G5.

Directive 2026-10-13 section 33, Mission G: "demonstrate demand intake, eligibility, routing, fulfillment, proof,
quality control, settlement state, and learning. Label synthetic customers and synthetic money as synthetic."

One founder-signed MISSION runs on `python -m greg run` (its own OS process, its own ledger.jsonl). Every step is a
Gate-executed capability:

  intake        #37 post_request: a buyer's signed request is admitted to the market (foundry.apply)
  eligibility   #37 award refuses a bid over the ceiling, and (cycle 2) a supplier below the buyer's minimum
  routing       #37 award: sealed bids, commit then reveal, cheapest eligible wins and is paid the second price
  fulfillment   #49 assemble and #54 fulfill place the deliverable's bytes in the deliveries store; the supplier's
                signed #37 delivery cites the #54 receipt hash that binds those bytes
  proof / QC    a verifier other than the supplier records VERIFIED for one match and REFUTED for another
  settlement    market.settle (financial) charges the verified match on the #38 rail: a light cone cannot admit the
                financial class, so it runs only after the founder's signed DECISION (`greg decide`, its own process)
                on that exact case and amount; the refuted match is never charged
  learning      cycle 2: a strict request (min_reputation) excludes the refuted supplier for its standing, a reason
                derived from cycle 1's evidenced outcome and kept in the award's Gate receipt

Synthetic only: every party is enrolled without an identity observation (mode synthetic), every match is synthetic,
and the rail is the official Stripe SDK against a loopback Stripe-shaped emulator with a test-mode key
(livemode False, money synthetic). The founder key and every party key are per-test keys, not Alfonso's. Passing
proves the mechanism on this tree at the BODY tier; it is not founder acceptance and no money or customer is real.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import pytest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from foundry.systems import marketplace, media_company, offers, payments
from greg.body import Body, observe
from greg.founder import public_bytes, sign_command
from tests.greg_fixtures import drop, make_body, mission, workspace
from tests.unit.test_greg_owned_company import order, spec

pytestmark = pytest.mark.usefixtures("signed_checkout")

ROOT = Path(__file__).resolve().parents[2]
ENV = {**os.environ, "PYTHONPATH": str(ROOT), "GREG_FOUNDER_PASSPHRASE": ""}
MID = "m:mission-g"
KEYS = {name: Ed25519PrivateKey.from_private_bytes(bytes([seed]) * 32)
        for name, seed in (("buyer", 41), ("x", 42), ("y", 43), ("verifier", 44))}
PID = {name: f"party:{name}" for name in KEYS}
T = {"c1": "2026-10-13T09:00:00Z", "close1": "2026-10-13T10:00:00Z", "a1": "2026-10-13T10:05:00Z",
     "v1": "2026-10-13T11:00:00Z", "c2": "2026-10-13T10:30:00Z", "close2": "2026-10-13T10:55:00Z",
     "a2": "2026-10-13T11:00:00Z"}     # cycle 2 is awarded when cycle 1's verdicts are recorded
BIDS = {"r1a": {"x": 9000, "y": 7000}, "r1b": {"x": 6000}, "r2": {"x": 5000, "y": 8000}}


def _signed(who: str, body: dict) -> dict:
    return marketplace.sign(KEYS[who], body)


def deliverable(tmp_path: Path) -> str:
    """The #54 receipt hash the live fulfill will produce, computed by a deterministic dry run (not a Body proof)."""
    preview = tmp_path / "preview"
    media_company.assemble(preview / "system-49", spec())
    return offers.fulfill(preview / "system-54", order(preview / "system-54"))["receipt_hash"]


def view_check(check_id: str, field: str, value=None, op: str = "equals") -> dict:
    return {"check_id": check_id, "description": f"market {field} {op} {value}",
            "sensor": {"capability": "market.view", "target": "market:37", "params": {"system": 37}},
            "predicate": {"op": op, "field": field, **({} if op == "exists" else {"value": value})}}


def settlement_check(check_id: str, field: str, value, base: str) -> dict:
    return {"check_id": check_id, "description": f"settlement {field} is {value}",
            "sensor": {"capability": "market.settlement", "target": "settlement:rail", "params": {"base": base}},
            "predicate": {"op": "equals", "field": field, "value": value}}


def foundry_check(check_id: str, system: int, field: str, value) -> dict:
    return {"check_id": check_id, "description": f"#{system} {field} is {value}",
            "sensor": {"capability": "foundry.query", "target": "foundry:company",
                       "params": {"system": system, "op": "inspect"}},
            "predicate": {"op": "equals", "field": "result." + field, "value": value}}


def mission_spec(tmp_path: Path, base: str) -> tuple[dict, dict]:
    """One check per step, each monotone (it never fails again once the step has run), and each step requiring the
    previous step's check, so the signed order is the order the Body runs them in."""
    receipt = deliverable(tmp_path)
    native = order(tmp_path / "preview" / "system-54")
    steps, checks = [], []

    def step(action_id, check, op, args=None, *, system=37, capability="foundry.apply", target="foundry:market",
             params=None, requires=None):
        prior = [steps[-1]["advances"][0]] if steps and requires is None else list(requires or [])
        steps.append({"action_id": action_id, "capability": capability, "target": target,
                      "params": params if params is not None else {"system": system, "op": op, "args": args or {}},
                      "advances": [check["check_id"]], "rationale": f"Mission G: {op or capability}",
                      **({"requires": prior} if prior else {})})
        checks.append(check)

    step("a00-open", view_check("market_open", "rules.take_bps", 400), "open_market",
         {"rules": {"newcomer_ceiling_cents": 25000, "take_bps": 400}})
    for i, who in enumerate(KEYS):
        step(f"a0{i + 1}-enroll-{who}", view_check(f"enrolled_{who}", f"parties.{PID[who]}", "synthetic"), "enroll",
             {"party_id": PID[who], "public_key": public_bytes(KEYS[who].public_key()).hex()})
    step("b0-assemble", foundry_check("assembled", 49, "intact", True), "assemble", {"spec": spec()}, system=49)
    step("b1-fulfill", foundry_check("fulfilled", 54, "delivered", 1), "fulfill", {"order": native}, system=54)

    def auction(prefix, rid, *, ceiling, closes, commit_at, award_at, min_rep=None, outcome="awarded"):
        step(f"{prefix}0-post", view_check(f"{rid}_posted", f"requests.{rid}", op="exists"), "post_request",
             {"signed": _signed("buyer", {"request_id": rid, "buyer": PID["buyer"], "produces": "evidence",
                                          "ceiling_cents": ceiling, "closes_at": closes,
                                          "verification_methods": ["external_receipt", "human_review"],
                                          "min_reputation": min_rep})})
        for who, amount in BIDS[rid].items():
            step(f"{prefix}1-commit-{who}", view_check(f"{rid}_sealed_{who}", f"bids.{rid}.{PID[who]}", op="exists"),
                 "commit_bid", {"now": commit_at, "signed": _signed(who, {
                     "request_id": rid, "supplier": PID[who],
                     "commitment": marketplace.commitment(rid, PID[who], amount, f"nonce-{rid}-{who}")})})
        for who, amount in BIDS[rid].items():
            step(f"{prefix}2-reveal-{who}", view_check(f"{rid}_revealed_{who}", f"bids.{rid}.{PID[who]}", "revealed"),
                 "reveal_bid", {"now": award_at, "signed": _signed(who, {
                     "request_id": rid, "supplier": PID[who], "amount_cents": amount,
                     "nonce": f"nonce-{rid}-{who}"})})
        step(f"{prefix}3-award", view_check(f"{rid}_{outcome}", f"requests.{rid}", outcome), "award",
             {"request_id": rid, "now": award_at})

    def finish(prefix, rid, who, verdict):
        step(f"{prefix}4-deliver", view_check(f"{rid}_delivered", f"matches.match:{rid}.delivered", True), "deliver",
             {"signed": _signed(who, {"match_id": f"match:{rid}", "supplier": PID[who], "delivery_receipt": receipt})})
        step(f"{prefix}5-verify", view_check(f"{rid}_{verdict.lower()}", f"matches.match:{rid}.verdict", verdict),
             "verify", {"now": T["v1"], "signed": _signed("verifier", {
                 "match_id": f"match:{rid}", "verifier": PID["verifier"], "method": "external_receipt",
                 "verdict": verdict})})

    # cycle 1: x bids over the ceiling on r1a and is refused; y, the sole eligible bidder, wins at the ceiling,
    # delivers the #54 bytes and is VERIFIED. x wins r1b alone and is REFUTED.
    auction("c", "r1a", ceiling=8500, closes=T["close1"], commit_at=T["c1"], award_at=T["a1"])
    finish("c", "r1a", "y", "VERIFIED")
    auction("d", "r1b", ceiling=8500, closes=T["close1"], commit_at=T["c1"], award_at=T["a1"])
    finish("d", "r1b", "x", "REFUTED")
    # cycle 2 (learning): a strict buyer; x's refuted outcome now keeps it out, whatever it bids
    auction("f", "r2", ceiling=9000, closes=T["close2"], commit_at=T["c2"], award_at=T["a2"], min_rep=0.1,
            outcome="unfilled")
    # settlement last: the only step outside the cone, run only on the founder's signed approve
    step("z0-settle", settlement_check("settled", "charges.match:r1a.status", "settled", base), None,
         capability="market.settle", target="buyer:match:r1a",
         params={"case_id": "match:r1a", "amount_cents": 8500, "base": base},
         requires=["r1a_verified", "r1b_refuted"])
    checks.append(settlement_check("reconciled", "reconciled", True, base))
    steps[-1]["advances"].append("reconciled")
    planned = mission(MID, checks=checks, strategies=steps,
                      capabilities=["foundry.query", "foundry.apply", "market.view", "market.settle",
                                    "market.settlement"],
                      targets=("foundry:*", "market:*", "buyer:*", "settlement:*"), ceiling="internal_write")
    return planned, {"receipt": receipt}


def start(home: Path, log: Path) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-m", "greg", "--home", str(home), "run", "--tick-seconds", "0.1"],
                            cwd=ROOT, env=ENV, stdout=log.open("a"), stderr=subprocess.STDOUT)


def stop(body: subprocess.Popen) -> None:
    body.send_signal(signal.SIGTERM)
    try:
        body.wait(timeout=30)
    except subprocess.TimeoutExpired:
        body.kill()
        body.wait(timeout=10)


def events(home: Path, prefix: str) -> list[dict]:
    with observe(home, actor="spiffe://uniimente.internal/greg/mission-g-test") as journal:
        return [e.payload for e in journal.replay(prefix)]


def wait_for(predicate, *, timeout=240, what="condition", log: Path | None = None):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            value = predicate()
        except (FileNotFoundError, json.JSONDecodeError, ValueError, KeyError):
            value = None
        if value:
            return value
        time.sleep(0.3)
    tail = log.read_text()[-3000:] if log and log.exists() else ""
    raise AssertionError(f"timed out waiting for {what}\n{tail}")


def settle_asks(home: Path) -> list[dict]:
    return [r for r in events(home, "decision.requested")
            if r.get("mission_id") == MID and r.get("action_id") == "z0-settle"]


def receipts_of(home: Path, capability: str) -> list[dict]:
    with observe(home, actor="spiffe://uniimente.internal/greg/mission-g-test") as journal:
        ledger = journal.spine.ledger
        out = []
        for a in journal.replay("mission.action"):
            p = a.payload
            if p.get("mission_id") == MID and p.get("capability") == capability and p.get("receipt"):
                out.append({"action": p, "receipt": ledger.find(p["receipt"]).payload})
        return out


def test_mission_g_runs_intake_to_learning_through_a_real_body_with_founder_gated_settlement(tmp_path):
    server, emulator = payments.start_emulator()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        home, key, body_id, _ = make_body(tmp_path)
        log, ws = tmp_path / "body.log", workspace(home, MID)
        planned, expected = mission_spec(tmp_path, base)
        drop(home, sign_command(key, "MISSION", planned, body_id=body_id), "a-mission.json")

        body = start(home, log)
        try:
            # Everything inside the cone runs; the financial step waits for the founder.
            [ask] = wait_for(lambda: settle_asks(home), what="the founder ask for settlement", log=log)
            time.sleep(1.5)                                   # ~15 ticks with the ask open
            assert emulator.balance()["gross_cents"] == 0, "no money moves before the founder's signed approve"
            assert not (ws / "settlement").exists()
            assert ask["scope_digest"] and ask["kind"] in ("APPROVAL", "SCOPE_EXPANSION"), ask
            decide = subprocess.run([sys.executable, "-m", "greg", "--home", str(home), "decide", ask["request_id"],
                                     "approve", "--reason", "settle the verified match on the synthetic rail",
                                     "--key", str(tmp_path / "founder.pem"), "--no-passphrase"],
                                    cwd=ROOT, env=ENV, capture_output=True, text=True, timeout=60)
            assert decide.returncode == 0, decide.stderr[-2000:]
            wait_for(lambda: [e for e in events(home, "mission.achieved") if e.get("mission_id") == MID],
                     what="Mission G closure", log=log)
            time.sleep(1.0)
        finally:
            stop(body)

        # (1) the separate appraisal re-derives every check from the world: VERIFIED
        with Body(home) as b:
            assert b.ledger.verify_chain()[0]
            assert b.appraise(MID)["verdict"] == "VERIFIED"
            actions = [e.payload for e in b.journal.replay("mission.action") if e.payload["mission_id"] == MID]
            answered = [e.payload for e in b.journal.replay("decision.answered")
                        if e.payload.get("request_id") == ask["request_id"]]
        done = {a["action_id"] for a in actions if a["status"] == "DONE"}
        assert {"c3-award", "c4-deliver", "c5-verify", "d5-verify", "z0-settle", "f3-award"} <= done
        # (2) settlement ran once, only after the founder's answer
        [settled] = [a for a in actions if a["action_id"] == "z0-settle" and a["status"] == "DONE"]
        assert len(answered) == 1 and [a for a in actions if a["action_id"] == "z0-settle"] == [settled]
        ledger_types = [e["type"] for e in _ordered(home)]
        assert ledger_types.index("decision.answered") < ledger_types.index("settle.done")
        # routing and eligibility (cycle 1): x's bid over the ceiling was refused, y won at the second price
        [award1] = [r["receipt"]["result"]["output"]["result"] for r in receipts_of(home, "foundry.apply")
                    if r["action"]["action_id"] == "c3-award"]
        assert award1["winner"] == PID["y"] and award1["price_cents"] == 8500
        assert "over the buyer's ceiling" in award1["excluded"][PID["x"]]
        # fulfillment and proof: the #37 delivery cites the #54 receipt binding the bytes placed in the store
        store = ws / "foundry"
        market = marketplace._load(store / "system-37")
        assert market["matches"]["match:r1a"]["delivery_receipt"] == expected["receipt"]
        assert offers.inspect(store / "system-54")["intact"] is True
        # (3) the refuted match produced no charge; the verified one exactly one, at the approved amount
        rail = json.loads((ws / "settlement" / "rail" / "rail.json").read_text())
        assert set(rail["charges"]) == {"match:r1a"} and rail["charges"]["match:r1a"]["amount_cents"] == 8500
        assert emulator.balance()["gross_cents"] == 8500 and len(emulator.intents) == 1
        # the charge ran inside the Body Gate's dispatch for the founder-approved grant, receipted by that Gate
        [settle_receipt] = receipts_of(home, "market.settle")
        assert rail["charges"]["match:r1a"]["grant_id"] == settle_receipt["receipt"]["grant_id"]
        # (4) learning: cycle 2 excludes x for the standing its refuted outcome earned, recorded in the receipt
        [award2] = [r["receipt"]["result"]["output"]["result"] for r in receipts_of(home, "foundry.apply")
                    if r["action"]["action_id"] == "f3-award"]
        assert "below the buyer's minimum" in award2["excluded"][PID["x"]], award2
        assert award2["status"] == "unfilled" and PID["x"] not in award2.get("eligible", {})
        # (5) synthetic labels on every party, match, charge and settlement
        assert {marketplace._party_mode(market, p) for p in market["parties"]} == {"synthetic"}
        assert {m["synthetic"] for m in market["matches"].values()} == {True}
        charge = rail["charges"]["match:r1a"]
        assert charge["money"] == "synthetic" and charge["livemode"] is False
        settled_out = settle_receipt["receipt"]["result"]["output"]
        assert settled_out["synthetic"] is True and settled_out["money"] == "synthetic"
        assert settled_out["livemode"] is False

        # (6) an edited book line refutes the mission on re-appraisal
        journal = ws / "settlement" / "rail" / "books" / "journal.jsonl"
        lines = journal.read_text().splitlines()
        fee = json.loads(lines[-1])
        fee["lines"][-1]["credit"] += 100
        fee["lines"][0]["debit"] += 100
        journal.write_text("\n".join([*lines[:-1], json.dumps(fee)]) + "\n")
        with Body(home) as b:
            assert b.appraise(MID)["verdict"] == "REFUTED"
    finally:
        server.shutdown()
        server.server_close()


def _ordered(home: Path) -> list[dict]:
    """The founder's answer and the settlement's DONE record, in ledger order."""
    out = []
    with observe(home, actor="spiffe://uniimente.internal/greg/mission-g-test") as journal:
        for e in journal.replay(""):
            if e.type.endswith("decision.answered"):
                out.append({"type": "decision.answered"})
            elif e.type.endswith("mission.action") and e.payload.get("action_id") == "z0-settle" \
                    and e.payload.get("status") == "DONE":
                out.append({"type": "settle.done"})
    return out
