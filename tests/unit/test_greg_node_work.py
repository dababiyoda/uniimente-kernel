"""WU-06: enrolled nodes that work (directive sections 48, 49, 58, 68, 72).

A node enrolled by NODE_ENROLL now does work: the body leases it one bounded read-only workload inside its cone, the
node signs a receipt with its own key, and the body admits that receipt only when every check holds. A node is kept
(RETAIN) only when its benchmark of the leased workload VERIFIED faster than the body's own; anything else is REGRESS
and the node gets no work. N8 (``greg.path.infrastructure_scaling``) closes on a measured ask, the founder's answer, a
node enrolled after it, and that node's RETAIN.

Node keys and the founder key are per-test keys, never Alfonso's. "Faster" nodes are test doubles that run the real
workload (so the output digest is real) and report scaled timings: a node's timings are its own signed claim, which is
exactly what the body cannot check and the module says so.
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from greg import compute
from greg import node_work as nodes
from greg import path as devpath
from greg.body import Body
from greg.founder import public_bytes
from tests.greg_fixtures import (
    TEST_PASSPHRASE,
    Clock,
    attest_founder_tier,
    drop,
    horizon,
    make_body,
    signed,
)

SMALL = {"sha256_rounds": 2000, "ledger_records": 3}
RUNS = compute.MIN_REPLICATES
NODE = "node-2"
GROW = "approve"


def node_cone(capabilities=("compute.benchmark",), targets=None) -> dict:
    return {"capabilities": list(capabilities), "targets": list(targets or [nodes.target(NODE)]),
            "max_consequence_class": "read_only", "budget_usd": 0, "horizon": horizon(30)}


def new_key():
    key = Ed25519PrivateKey.generate()
    return key, public_bytes(key.public_key()).hex()


def tick(home, clock, key, body_id, kind, body):
    with Body(home, clock=clock) as b:
        b.boot()
        drop(home, signed(key, body_id, kind, body))
        b.tick()
        return [e.payload for e in b.journal.replay("command.rejected")]


def enroll(home, clock, key, body_id, public_hex, *, cone=None, node_id=NODE):
    tick(home, clock, key, body_id, "NODE_ENROLL",
         {"node_id": node_id, "node_public_key": public_hex, "light_cone": cone or node_cone()})


def fresh() -> dict:
    return nodes.fresh_workload(**SMALL)


def steady_benchmark(samples=None, workload=None) -> dict:
    """The body's own benchmark (real workload, output digest and contention) with fixed timings. The real samples of
    so small a workload can spread past their own median on a busy host; the verifier then rightly refuses even a
    fourfold improvement, so a test of anything but that refusal must not depend on them."""
    return {**compute.benchmark(RUNS, workload=workload or fresh()), "samples_seconds": list(samples or [0.01] * RUNS)}


def scaled(before: dict, factor: float):
    """A node test double: runs the real workload (real output digest) and reports ``before``'s timings scaled by
    ``factor``, under the same contention, so only the speed differs."""
    def measure(runs, *, workload):
        real = compute.benchmark(runs, workload=workload)
        return {**real, "samples_seconds": [s * factor for s in before["samples_seconds"]],
                "contention": before["contention"]}
    return measure


@pytest.fixture
def body(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    node_key, node_public = new_key()
    enroll(home, clock, key, body_id, node_public)
    return home, key, body_id, clock, node_key, node_public


@pytest.fixture(scope="module")
def before():
    return steady_benchmark()


def journal_of(home, clock):
    return Body(home, clock=clock)


# --- leases ---------------------------------------------------------------------------------------------------

def test_a_lease_goes_only_to_an_active_node_inside_its_cone(body, before, tmp_path):
    home, key, body_id, clock, _node_key, _ = body
    with journal_of(home, clock) as b:
        record = nodes.lease(b.journal, NODE, workload=before["workload"], runs=RUNS, before=before)
        assert record["capability"] == "compute.benchmark" and record["target"] == "node:node-2"
        assert record["consequence_class"] == "read_only" and record["founder_authority_inherited"] is False
        assert not {"before", "expected_output_digest"} & set(nodes.lease_for_node(record))
        assert record["expected_output_digest"] not in str(nodes.lease_for_node(record))
        with pytest.raises(nodes.NodeWorkError, match="no node is enrolled"):
            nodes.lease(b.journal, "node-9", workload=before["workload"], runs=RUNS, before=before)
        with pytest.raises(nodes.NodeWorkError, match="needs the body's own benchmark"):
            nodes.lease(b.journal, NODE, workload=before["workload"], runs=RUNS, before=None)
        with pytest.raises(nodes.NodeWorkError, match="only to a node whose latest evaluation is RETAIN"):
            nodes.lease(b.journal, NODE, purpose="work", workload=SMALL, runs=RUNS)
    _, other = new_key()
    enroll(home, clock, key, body_id, other, node_id="node-3", cone=node_cone(capabilities=["fs.read"],
                                                                              targets=["node:node-3"]))
    with journal_of(home, clock) as b, pytest.raises(nodes.NodeWorkError,
                                                     match="capability 'compute.benchmark' outside scope"):
        nodes.lease(b.journal, "node-3", workload=before["workload"], runs=RUNS, before=before)
    tick(home, clock, key, body_id, "NODE_REVOKE", {"node_id": NODE})
    with journal_of(home, clock) as b:
        with pytest.raises(nodes.NodeWorkError, match="node is REVOKED"):
            nodes.lease(b.journal, NODE, workload=before["workload"], runs=RUNS, before=before)
        refused = [e.payload for e in b.journal.replay("node.lease_refused")]
    assert len(refused) == 5 and all(r["reasons"] for r in refused)


# --- receipts -------------------------------------------------------------------------------------------------

def test_a_receipt_the_node_signed_for_the_work_it_was_leased_is_admitted_once(body, before):
    home, _, _, clock, node_key, _ = body
    with journal_of(home, clock) as b:
        record = nodes.lease(b.journal, NODE, workload=before["workload"], runs=RUNS, before=before)
        receipt = nodes.perform(nodes.lease_for_node(record), node_key)
        admitted = nodes.admit(b.journal, receipt)
        again = nodes.admit(b.journal, receipt)
        assert admitted["admitted"] is True and again == admitted
        assert admitted["timing_basis"] == "MEASURED_ON_THAT_NODE"
        assert admitted["output_digest"] == record["expected_output_digest"]
        assert len(b.journal.replay("node.receipt_admitted")) == 1 and not b.journal.replay("node.receipt_refused")


def _resign(receipt, key, **changes):
    out = {**{k: v for k, v in receipt.items() if k != "signature"}, **changes}
    out["signature"] = key.sign(nodes._receipt_bytes(out)).hex()
    return out


DAMAGES = {
    "signed by another machine": (lambda r, k, other: _resign(r, other), "signature does not verify"),
    "changed after the node signed": (lambda r, k, other: {**r, "result": {**r["result"], "samples_seconds": [
        s / 9 for s in r["result"]["samples_seconds"]]}}, "signature does not verify"),
    "no such lease": (lambda r, k, other: _resign(r, k, lease_id="lease-0000"), "no lease of this body"),
    "skipped the work": (lambda r, k, other: _resign(r, k, output_digest="0" * 64, result={
        **r["result"], "output_digest": "0" * 64}), "not the leased workload's output"),
    "another target": (lambda r, k, other: _resign(r, k, target="node:node-9"), "target is not the lease's"),
    "a wider consequence class": (lambda r, k, other: _resign(r, k, consequence_class="external_contact"),
                                  "consequence_class is not the lease's"),
}


@pytest.mark.parametrize("damage", sorted(DAMAGES))
def test_a_forged_misdirected_or_lazy_receipt_is_refused_with_its_reason(body, before, damage):
    home, _, _, clock, node_key, _ = body
    other, _ = new_key()
    make, reason = DAMAGES[damage]
    with journal_of(home, clock) as b:
        record = nodes.lease(b.journal, NODE, workload=before["workload"], runs=RUNS, before=before)
        receipt = nodes.perform(nodes.lease_for_node(record), node_key)
        out = nodes.admit(b.journal, make(receipt, node_key, other))
        assert out["admitted"] is False and any(reason in r for r in out["reasons"]), out["reasons"]
        assert not b.journal.replay("node.receipt_admitted")
        assert nodes.admit(b.journal, receipt)["admitted"] is True      # the true receipt still answers the lease


def test_a_revoked_re_enrolled_or_late_node_cannot_answer_an_old_lease(body, before):
    home, key, body_id, clock, node_key, _ = body
    with journal_of(home, clock) as b:
        record = nodes.lease(b.journal, NODE, workload=before["workload"], runs=RUNS, before=before)
        receipt = nodes.perform(nodes.lease_for_node(record), node_key)
        late = nodes.admit(b.journal, receipt, now=clock.now + nodes.LEASE_TTL + timedelta(seconds=1))
        assert late["admitted"] is False and "the lease expired" in late["reasons"]
    tick(home, clock, key, body_id, "NODE_REVOKE", {"node_id": NODE})
    with journal_of(home, clock) as b:
        revoked = nodes.admit(b.journal, receipt)
        assert revoked["admitted"] is False and "node is REVOKED" in revoked["reasons"]
    enroll(home, clock, key, body_id, new_key()[1])                    # the same node_id, a new machine identity
    with journal_of(home, clock) as b:
        old = nodes.admit(b.journal, receipt)
        assert old["admitted"] is False and any("enrolled again since this lease" in r for r in old["reasons"])
        assert any("signature does not verify" not in r for r in old["reasons"])
        assert not b.journal.replay("node.receipt_admitted")


def test_a_lease_is_answered_once(body, before):
    home, _, _, clock, node_key, _ = body
    with journal_of(home, clock) as b:
        record = nodes.lease(b.journal, NODE, workload=before["workload"], runs=RUNS, before=before)
        first = nodes.perform(nodes.lease_for_node(record), node_key)
        second = nodes.perform(nodes.lease_for_node(record), node_key)
        assert nodes.admit(b.journal, first)["admitted"] is True
        out = nodes.admit(b.journal, second)
        assert out["admitted"] is False and "this lease was already answered" in out["reasons"]


# --- keep only when the improvement is verified ----------------------------------------------------------------

def _evaluate(b, node_key, before, factor, node_id=NODE):
    record = nodes.lease(b.journal, node_id, workload=before["workload"], runs=RUNS, before=before)
    nodes.admit(b.journal, nodes.perform(nodes.lease_for_node(record), node_key, measure=scaled(before, factor)))
    return nodes.evaluate(b.journal, record["lease_id"])


def test_a_node_is_kept_only_when_its_improvement_is_verified(body, before):
    home, key, body_id, clock, node_key, _ = body
    slow_key, slow_public = new_key()
    enroll(home, clock, key, body_id, slow_public, node_id="node-3", cone=node_cone(targets=["node:node-3"]))
    with journal_of(home, clock) as b:
        fast = _evaluate(b, node_key, before, 0.25)
        same = _evaluate(b, slow_key, steady_benchmark(), 1.0, node_id="node-3")
        assert fast["verdict"]["verdict"] == "VERIFIED" and fast["decision"] == "RETAIN"
        assert same["verdict"]["verdict"] != "VERIFIED" and same["decision"] == "REGRESS"
        assert fast["before_basis"] == "MEASURED_ON_THIS_BODY" and fast["after_basis"] == "MEASURED_ON_THAT_NODE"
        assert nodes.evaluate(b.journal, fast["lease_id"]) == fast                 # idempotent per lease
        assert nodes.retained(b.journal) == [NODE]
        work = nodes.lease(b.journal, NODE, purpose="work", workload=SMALL, runs=RUNS)
        assert work["before"] is None
        with pytest.raises(nodes.NodeWorkError, match="RETAIN"):
            nodes.lease(b.journal, "node-3", purpose="work", workload=SMALL, runs=RUNS)
    tick(home, clock, key, body_id, "NODE_REVOKE", {"node_id": NODE})
    with journal_of(home, clock) as b:
        assert nodes.retained(b.journal) == []                                     # a revoked node is not kept


def test_a_faster_node_is_not_kept_when_the_bodys_own_timings_were_too_noisy_to_tell(body):
    _, _, _, clock, node_key, _ = body
    noisy = steady_benchmark([0.01] * (RUNS - 3) + [0.02, 0.03, 0.04])
    with journal_of(body[0], clock) as b:
        result = _evaluate(b, node_key, noisy, 0.25)
        assert result["verdict"]["noise_floor"] >= result["verdict"]["relative_effect"]
        assert result["verdict"]["verdict"] == "NOT_IMPROVED" and result["decision"] == "REGRESS"
        assert nodes.retained(b.journal) == []


# --- N8 -------------------------------------------------------------------------------------------------------

def _ask(home, clock):
    with journal_of(home, clock) as b:
        for i in range(compute.SUSTAINED_SAMPLES):
            compute.record_telemetry(b.journal, home, telemetry={
                "at": f"2026-12-15T10:{i:02d}:00Z", "cores": 4, "load1": 5.0, "load_ratio": 1.25,
                "disk_free_ratio": 0.5, "memory_bytes": 1, "disk_total": 1, "disk_free": 1,
                "machine": "x86_64", "system": "Linux"})
        return compute.recommend(b.journal)["request_id"]


def _n8(tmp_path, *, answer=GROW, enroll_first=False, factor=0.25, passphrase=None, monkeypatch=None, seconds=None):
    home, key, body_id, _ = make_body(tmp_path, passphrase=passphrase)
    clock = Clock()
    before = steady_benchmark()
    if passphrase:
        with journal_of(home, clock) as b:
            b.boot()
        attest_founder_tier(home, tmp_path / "founder.pem", passphrase, monkeypatch)
        with journal_of(home, clock) as b:
            b.boot()
            b.tick()
    node_key, node_public = new_key()
    if enroll_first:
        enroll(home, clock, key, body_id, node_public)
    rid = _ask(home, clock)
    tick(home, clock, key, body_id, "DECISION", {"request_id": rid, "answer": answer})
    if not enroll_first:
        enroll(home, clock, key, body_id, node_public)
    with journal_of(home, clock) as b:
        if seconds is None:
            _evaluate(b, node_key, before, factor)
        else:                                                      # the answer is back ``seconds`` after the lease
            before["components_seconds"] = {**before["components_seconds"], "sha256_chain": [5.0] * RUNS}
            record = nodes.lease(b.journal, NODE, workload=before["workload"], runs=RUNS, before=before)
            receipt = nodes.perform(nodes.lease_for_node(record), node_key, measure=scaled(before, factor))
            assert nodes.admit(b.journal, receipt,
                               now=nodes.instant(record["issued_at"]) + timedelta(seconds=seconds))["admitted"]
            assert nodes.evaluate(b.journal, record["lease_id"])["decision"] == nodes.RETAIN
        return devpath.infrastructure_scaling(b.journal), None


def test_n8_closes_structurally_on_ask_then_decision_then_enrollment_then_verified_retain(tmp_path):
    result, _ = _n8(tmp_path)
    assert result["structurally_met"] is True and result["met"] is False
    assert result["evidence_level"] == "STRUCTURAL_CANDIDATE" and result["not_founder_tier"]
    [closure] = result["closures"]
    assert closure["node_id"] == NODE and closure["verdict"] == "VERIFIED" and closure["answer"] == GROW


@pytest.mark.parametrize("case,kwargs,missing", [
    ("the founder declined", {"answer": "reject"}, "has not authorized"),
    ("the node was enrolled before the decision", {"enroll_first": True}, "no node was enrolled after"),
    ("the node was not faster", {"factor": 1.0}, "REGRESS"),
])
def test_n8_stays_open_without_each_link(tmp_path, case, kwargs, missing):
    result, _ = _n8(tmp_path, **kwargs)
    assert result["structurally_met"] is False and result["met"] is False, case
    assert any(missing in m for m in result["missing"]), (case, result["missing"])


def test_a_node_that_did_no_work_cannot_answer_and_a_known_answer_is_never_leased(tmp_path):
    """Before: the lease carried its own answer, so a node that hashed nothing was kept and N8 closed on it."""
    home, key, body_id, _ = make_body(tmp_path)
    clock, (node_key, node_public) = Clock(), new_key()
    rid = _ask(home, clock)
    tick(home, clock, key, body_id, "DECISION", {"request_id": rid, "answer": GROW})
    enroll(home, clock, key, body_id, node_public)
    before = steady_benchmark()
    with journal_of(home, clock) as b:
        sent = nodes.lease_for_node(nodes.lease(b.journal, NODE, workload=before["workload"], runs=RUNS, before=before))

        def idle(runs, *, workload):            # runs nothing: takes any digest it can find in its lease
            return {"samples_seconds": [1e-6] * runs, "contention": before["contention"], "deterministic": True,
                    "workload_digest": sent["workload_digest"],
                    "output_digest": sent.get("expected_output_digest", sent["workload_digest"])}
        out = nodes.admit(b.journal, nodes.perform(sent, node_key, measure=idle))
        assert out["admitted"] is False and "the work's output is not the leased workload's output" in out["reasons"]
        assert devpath.infrastructure_scaling(b.journal)["structurally_met"] is False
        published = compute.benchmark(RUNS, workload=SMALL)            # the seed anyone can read in greg/compute.py
        with pytest.raises(nodes.NodeWorkError, match="already known"):
            nodes.lease(b.journal, NODE, workload=SMALL, runs=RUNS, before=published)
        assert nodes.admit(b.journal, nodes.perform(sent, node_key))["admitted"] is True
        with pytest.raises(nodes.NodeWorkError, match="already known"):       # it could now repeat its own answer
            nodes.lease(b.journal, NODE, workload=before["workload"], runs=RUNS, before=before)


def test_n8_reads_the_latest_evaluation_not_the_best_one(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock, (node_key, node_public) = Clock(), new_key()
    rid = _ask(home, clock)
    tick(home, clock, key, body_id, "DECISION", {"request_id": rid, "answer": GROW})
    enroll(home, clock, key, body_id, node_public)
    with journal_of(home, clock) as b:
        _evaluate(b, node_key, steady_benchmark(), 0.25)
        assert devpath.infrastructure_scaling(b.journal)["structurally_met"] is True
        _evaluate(b, node_key, steady_benchmark(), 2.0)
        result = devpath.infrastructure_scaling(b.journal)
        assert result["structurally_met"] is False and any("REGRESS" in m for m in result["missing"])
        _evaluate(b, node_key, steady_benchmark(), 0.25)               # measured better again: it counts again
        assert devpath.infrastructure_scaling(b.journal)["structurally_met"] is True


def test_n8_does_not_close_an_availability_decision_on_a_speed_benchmark(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock, (node_key, node_public) = Clock(), new_key()
    with journal_of(home, clock) as b:
        b.boot()
        b.journal.record("decision.requested", {"request_id": "req-presence-1", "kind": "BODY_AVAILABILITY",
                                                "options": ["approve", "reject"]}, key="req-presence-1")
    tick(home, clock, key, body_id, "DECISION", {"request_id": "req-presence-1", "answer": GROW})
    enroll(home, clock, key, body_id, node_public)
    with journal_of(home, clock) as b:
        assert _evaluate(b, node_key, steady_benchmark(), 0.25)["decision"] == "RETAIN"
        result = devpath.infrastructure_scaling(b.journal)
    assert result["structurally_met"] is False and "does not measure that" in result["missing"][0]


@pytest.mark.parametrize("seconds, evidence", [(4, "CONFIRMED_BY_BODY_CLOCK"), (6, "NODE_CLAIM_ONLY"),
                                               (24, "NODE_CLAIM_ONLY")])
def test_an_evaluation_says_whether_the_bodys_clock_confirms_the_speed(body, seconds, evidence):
    """The body's fastest chain took 5 s. An answer back in 4 s is faster on the body's clock. One in 6 s may be too,
    but only the node says so; nor does 24 s against five runs (25 s) prove it, for one chain is all the answer shows."""
    home, _, _, clock, node_key, _ = body
    own = steady_benchmark()
    own["components_seconds"] = {**own["components_seconds"], "sha256_chain": [5.0] * RUNS}
    with journal_of(home, clock) as b:
        record = nodes.lease(b.journal, NODE, workload=own["workload"], runs=RUNS, before=own)
        receipt = nodes.perform(nodes.lease_for_node(record), node_key, measure=scaled(own, 0.25))
        issued = nodes.instant(record["issued_at"])
        nodes.admit(b.journal, receipt, now=issued + timedelta(seconds=seconds))
        assert nodes.evaluate(b.journal, record["lease_id"])["timing_evidence"] == evidence


def test_n8_reaches_the_founder_tier_only_when_the_decision_and_enrollment_are_signed_at_it(tmp_path, monkeypatch):
    result, _ = _n8(tmp_path, passphrase=TEST_PASSPHRASE, monkeypatch=monkeypatch, seconds=4)
    assert result["met"] is True and result["evidence_level"] == "FOUNDER_TIER" and result["value"] == 1


def test_n8_on_the_nodes_word_alone_is_structural_even_when_the_founder_signed(tmp_path, monkeypatch):
    """Founder decision, 2026-12-23. The node claims a quarter of the body's time, but its answer took 6 s where the
    body's fastest chain takes 5 s: the body cannot tell, so the claim does not move the founder's path."""
    result, _ = _n8(tmp_path, passphrase=TEST_PASSPHRASE, monkeypatch=monkeypatch, seconds=6)
    assert result["structurally_met"] is True and result["met"] is False and result["value"] == 0
    assert result["closures"][0]["timing_evidence"] == nodes.NODE_CLAIM
    assert result["not_founder_tier"] == {NODE: devpath.N8_CLOCK_RULE}


def test_n8_has_a_ledger_predicate_and_a_fresh_body_reports_it_unmet(tmp_path):
    """The predicate is registered and greg/path.json names it for N8."""
    assert next(n for n in devpath.load()["nodes"] if n["id"] == "N8")["predicate"] == "infrastructure_scaling"
    assert devpath.PREDICATES["infrastructure_scaling"] is devpath.infrastructure_scaling
    home, *_ = make_body(tmp_path)
    with Body(home) as b:
        result = devpath.infrastructure_scaling(b.journal)
    assert result["structurally_met"] is False and result["missing"] == ["no measured COMPUTE or BODY_AVAILABILITY ask"]
