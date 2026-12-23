"""WU-06 with the node as its own process: lease, node-signed receipt, admission, keep only if verified.

The body is a real body with a real ledger; founder commands (NODE_ENROLL, NODE_REVOKE) are signed and applied
through ``Body.apply``. The node is another process, ``python -m greg.node_work perform``, holding its own Ed25519 key
file: it reads the lease, runs the real workload, and writes a signed receipt. Nothing crosses between them but the
lease file and the receipt file.

What must hold:

* a receipt from a process holding another key is refused, and the lease stays open for the real node;
* a node process SIGKILLed mid-work leaves no receipt, and the lease is answered by the next run;
* the real node's receipt is admitted, with the output digest the body computed itself;
* the evaluation is RETAIN exactly when ``verify_improvement`` says VERIFIED. On one host the node is the same
  machine, so a REGRESS is the expected outcome here, and then no work lease is made and N8 stays open.

Keys are per-test keys, never Alfonso's. Leases are read-only compute; nothing uses the network or money.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from greg import compute
from greg import node_work as nodes
from greg import path as devpath
from greg.body import Body
from greg.founder import generate_founder_key
from tests.greg_fixtures import horizon, make_body, signed

ROOT = Path(__file__).resolve().parents[2]
SMALL = {"sha256_rounds": 2000, "ledger_records": 3}
RUNS = compute.MIN_REPLICATES
NODE = "node-2"


def node_process(lease: dict, keyfile: Path, out: Path) -> subprocess.Popen:
    lease_file = out.with_name(out.stem + ".lease.json")
    lease_file.write_text(json.dumps(lease))
    return subprocess.Popen([sys.executable, "-m", "greg.node_work", "perform", str(lease_file), str(keyfile), str(out)],
                            cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)},
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def apply(home, key, body_id, kind, body):
    with Body(home) as b:
        return b.apply(signed(key, body_id, kind, body))


def test_a_node_process_answers_a_lease_and_is_kept_only_if_verified(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    node_pem, rogue_pem = tmp_path / "node.pem", tmp_path / "rogue.pem"
    node_public = generate_founder_key(node_pem, None)            # an Ed25519 key file; the public key in hex
    generate_founder_key(rogue_pem, None)                         # another machine's key, never enrolled
    apply(home, key, body_id, "NODE_ENROLL", {
        "node_id": NODE, "node_public_key": node_public,
        "light_cone": {"capabilities": ["compute.benchmark"], "targets": [nodes.target(NODE)],
                       "max_consequence_class": "read_only", "budget_usd": 0, "horizon": horizon(30)}})
    before = compute.benchmark(RUNS, workload=nodes.fresh_workload(**SMALL))
    with Body(home) as b:
        lease = nodes.lease(b.journal, NODE, workload=before["workload"], runs=RUNS, before=before)
    wire = nodes.lease_for_node(lease)
    assert not {"before", "expected_output_digest"} & set(wire)

    # Another machine's key: its receipt is refused and the lease stays open.
    rogue = node_process(wire, rogue_pem, tmp_path / "rogue-receipt.json")
    assert rogue.wait(timeout=120) == 0
    with Body(home) as b:
        refused = nodes.admit(b.journal, json.loads((tmp_path / "rogue-receipt.json").read_text()))
    assert refused["admitted"] is False and any("signature does not verify" in r for r in refused["reasons"])

    # The real node, SIGKILLed mid-work: no receipt exists, nothing is admitted.
    big = nodes.fresh_workload(**{**SMALL, "sha256_rounds": 50_000_000})
    with Body(home) as b:
        long_lease = nodes.lease(b.journal, NODE, workload=big, runs=RUNS,
                                 before={**before, "workload_digest": compute.sha256_json(
                                     {**compute.BENCHMARK_WORKLOAD, **big})})
    killed = node_process(nodes.lease_for_node(long_lease), node_pem, tmp_path / "killed-receipt.json")
    time.sleep(1.0)
    killed.send_signal(signal.SIGKILL)
    assert killed.wait(timeout=30) == -signal.SIGKILL
    assert not (tmp_path / "killed-receipt.json").exists()

    # The real node answers the first lease from its own process.
    real = node_process(wire, node_pem, tmp_path / "receipt.json")
    assert real.wait(timeout=180) == 0, real.stdout.read()
    receipt = json.loads((tmp_path / "receipt.json").read_text())
    with Body(home) as b:
        admitted = nodes.admit(b.journal, receipt)
        assert admitted["admitted"] is True and admitted["output_digest"] == lease["expected_output_digest"]
        assert admitted["timing_basis"] == "MEASURED_ON_THAT_NODE"
        assert [e.payload["lease_id"] for e in b.journal.replay("node.receipt_admitted")] == [lease["lease_id"]]
        evaluation = nodes.evaluate(b.journal, lease["lease_id"])
        verified = evaluation["verdict"]["verdict"] == "VERIFIED"
        assert evaluation["decision"] == ("RETAIN" if verified else "REGRESS")
        if verified:
            assert nodes.retained(b.journal) == [NODE]
            assert nodes.lease(b.journal, NODE, purpose="work", workload=SMALL, runs=RUNS)["purpose"] == "work"
        else:
            assert nodes.retained(b.journal) == []
            with pytest.raises(nodes.NodeWorkError, match="RETAIN"):
                nodes.lease(b.journal, NODE, purpose="work", workload=SMALL, runs=RUNS)
        n8 = devpath.infrastructure_scaling(b.journal)
    assert n8["structurally_met"] is False and n8["met"] is False      # no founder ask was ever approved here

    # The node answers a second lease, but the founder revokes it first: that receipt is refused, and the one
    # admitted before the revocation stays admitted (applying it again returns its admission).
    with Body(home) as b:
        again = compute.benchmark(RUNS, workload=nodes.fresh_workload(**SMALL))
        second = nodes.lease(b.journal, NODE, workload=again["workload"], runs=RUNS, before=again)
    answer = node_process(nodes.lease_for_node(second), node_pem, tmp_path / "second-receipt.json")
    assert answer.wait(timeout=180) == 0
    apply(home, key, body_id, "NODE_REVOKE", {"node_id": NODE})
    with Body(home) as b:
        late = nodes.admit(b.journal, json.loads((tmp_path / "second-receipt.json").read_text()))
        assert late["admitted"] is False and "node is REVOKED" in late["reasons"]
        assert nodes.admit(b.journal, receipt) == admitted
        chain_ok, why = b.ledger.verify_chain()
    assert chain_ok, why
