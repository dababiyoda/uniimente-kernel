"""Enrolled nodes that work: a lease, a node-signed receipt, admission inside the node's cone, keep only if verified.

NODE_ENROLL admits another machine under its own Ed25519 identity and a bounded light cone (greg/compute.py). This
module is what makes that machine do work, and decides whether it is worth keeping:

    body: lease(node, workload)        -> node.leased            the node is ACTIVE; its cone admits the work
    node: perform(lease, node key)     -> a signed receipt       the node runs the workload as its own process
    body: admit(receipt)               -> node.receipt_admitted  or node.receipt_refused, with every reason
    body: evaluate(lease)              -> node.evaluated         RETAIN only when the improvement is VERIFIED

What the body checks before it admits a receipt (``admit``):

* the receipt answers a lease this body recorded, that is unexpired and not already answered;
* its signature verifies under the public key of the enrollment the lease was made under, and that enrollment is
  still the node's ACTIVE one (a revoked, expired or re-enrolled node cannot answer an old lease);
* its capability, target and consequence class are the lease's, and the node's cone still admits them;
* the work is the work: the receipt's output digest equals the digest the body computed itself for the same
  workload, so a node that skipped or changed the work is refused.

What the body cannot check, and says so: a node's timings are the node's own signed measurement
(``MEASURED_ON_THAT_NODE``). The signature proves which enrolled machine claims them, not that they are true. The
evaluation therefore names its basis, and ``verify_improvement`` still refuses to credit a faster run made on a
quieter host.

Keep only if verified (``evaluate``): the node's benchmark of the lease's workload is compared with the body's own
benchmark of the same workload (the lease's ``before``) by ``compute.verify_improvement``. VERIFIED is RETAIN;
NOT_IMPROVED and INCONCLUSIVE are REGRESS. A ``work`` lease goes only to a node whose latest evaluation is RETAIN.

Nothing here buys, rents, installs or enrolls anything, uses the network, or moves money. Leases are read-only
compute. Enrollment stays founder-only (NODE_ENROLL), and a node never inherits founder authority.
"""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta

from capabilities.genome import CONSEQUENCE_CLASSES
from greg import compute
from greg.founder import instant, key_id, stamp
from greg.journal import Journal, iso, utcnow
from greg.lightcone import LightCone
from provenance.ledger import sha256_json

CAPABILITY = "compute.benchmark"          # the one workload a node is leased here: read-only, no network
CONSEQUENCE_CLASS = "read_only"
PURPOSES = ("evaluate", "work")
LEASE_TTL = timedelta(hours=1)
RECEIPT_VERSION = 1
RECEIPT_DOMAIN = b"greg-node-receipt/1\n"
TIMING_BASIS = "MEASURED_ON_THAT_NODE"     # the node's own signed measurement; the body verifies the output only
# What the body keeps to itself. A lease that carried the expected output let a node copy it, hash nothing, invent its
# timings and be kept (found 2026-12-23).
KEPT_BY_THE_BODY = ("before", "expected_output_digest")
CLOCK_CONFIRMED, NODE_CLAIM = "CONFIRMED_BY_BODY_CLOCK", "NODE_CLAIM_ONLY"
RETAIN, REGRESS = "RETAIN", "REGRESS"


class NodeWorkError(ValueError):
    """A lease the body will not make."""


def target(node_id: str) -> str:
    """The target a lease to ``node_id`` names. A node's cone admits work only on targets it lists."""
    return f"node:{node_id}"


def fresh_workload(**size) -> dict:
    """A workload no one has the answer to yet: ``size`` overrides, and a random seed. Benchmark the body on it
    (``compute.benchmark(workload=...)``), then lease the same workload for the evaluation."""
    return {**size, "seed": "greg-node-work/" + secrets.token_hex(16)}


def _answer_is_known(journal: Journal, workload: dict, digest: str) -> bool:
    """Could a node already hold this workload's output? Yes for the published seed, or once any node answered it."""
    if workload["seed"] == compute.BENCHMARK_WORKLOAD["seed"]:
        return True
    made = leases(journal)
    return any(made[lease_id]["workload_digest"] == digest for lease_id in _answers(journal) if lease_id in made)


def _expected_output(workload: dict) -> str:
    return compute._sha256_chain(workload["seed"], int(workload["sha256_rounds"]))


def leases(journal: Journal) -> dict[str, dict]:
    return {e.payload["lease_id"]: e.payload for e in journal.replay("node.leased")}


def _answers(journal: Journal) -> dict[str, dict]:
    out = {}
    for e in journal.replay("node.receipt_"):
        if e.type == "greg.node.receipt_admitted":
            out[e.payload["lease_id"]] = e.payload
    return out


def evaluations(journal: Journal) -> list[dict]:
    return [e.payload for e in journal.replay("node.evaluated")]


def decision(journal: Journal, node_id: str, enrollment_digest: str | None = None) -> str | None:
    """The latest RETAIN or REGRESS for ``node_id`` (for this enrollment, when given), or None if never evaluated."""
    found = [e for e in evaluations(journal) if e["node_id"] == node_id
             and (enrollment_digest is None or e["enrollment_digest"] == enrollment_digest)]
    return found[-1]["decision"] if found else None


def retained(journal: Journal, *, now: datetime | None = None) -> list[str]:
    """Read-only: the ACTIVE nodes whose current enrollment's latest evaluation is RETAIN. Only these take work."""
    return sorted(node_id for node_id, node in compute.active_nodes(journal, now=now).items()
                  if decision(journal, node_id, node["command_digest"]) == RETAIN)


def lease(journal: Journal, node_id: str, *, purpose: str = "evaluate", workload: dict | None = None,
          runs: int = compute.BENCHMARK_RUNS, before: dict | None = None, now: datetime | None = None,
          ttl: timedelta = LEASE_TTL) -> dict:
    """Lease one bounded read-only workload to an ACTIVE node, inside its cone. Records ``node.leased``.

    ``evaluate`` carries ``before``: the body's own ``compute.benchmark`` of the same workload, against which the
    node's result is judged. ``work`` goes only to a node whose latest evaluation is RETAIN. A lease the body will not
    make records ``node.lease_refused`` with its reasons and raises NodeWorkError."""
    now = now or utcnow()
    spec = {**compute.BENCHMARK_WORKLOAD, **(workload or {})}
    reasons = []
    if purpose not in PURPOSES:
        raise NodeWorkError(f"purpose must be one of {PURPOSES}")
    if not isinstance(runs, int) or isinstance(runs, bool) or runs < 1:
        raise NodeWorkError("runs must be a positive integer")
    node = compute.node_states(journal, now=now).get(node_id)
    if node is None:
        reasons.append("no node is enrolled under this node_id")
    elif node["state"] != "ACTIVE":
        reasons.append(f"node is {node['state']}")
    else:
        cone = LightCone.from_dict(node["light_cone"])
        reasons += cone.admits(capability=CAPABILITY, target=target(node_id), consequence_class=CONSEQUENCE_CLASS,
                               cost_usd=0, at=now)
        if purpose == "work" and decision(journal, node_id, node["command_digest"]) != RETAIN:
            reasons.append("work goes only to a node whose latest evaluation is RETAIN")
    if purpose == "evaluate":
        if _answer_is_known(journal, spec, sha256_json(spec)):
            reasons.append("the answer to this workload is already known; evaluate on a fresh one (fresh_workload)")
        if not isinstance(before, dict) or before.get("workload_digest") != sha256_json(spec):
            reasons.append("an evaluation lease needs the body's own benchmark of the same workload (before)")
        else:
            try:
                compute._seconds(before)
            except ValueError as exc:
                reasons.append(f"before: {exc}")
    if reasons:
        journal.record("node.lease_refused", {"node_id": node_id, "purpose": purpose, "reasons": reasons,
                                              "at": iso(now)}, key=[node_id, purpose, iso(now), sha256_json(reasons)])
        raise NodeWorkError("; ".join(reasons))
    record = {"lease_id": "lease-" + secrets.token_hex(8), "node_id": node_id,
              "enrollment_digest": node["command_digest"], "node_public_key": node["node_public_key"],
              "purpose": purpose, "capability": CAPABILITY, "target": target(node_id),
              "consequence_class": CONSEQUENCE_CLASS, "workload": spec, "workload_digest": sha256_json(spec),
              "runs": runs, "expected_output_digest": _expected_output(spec),
              "before": before if purpose == "evaluate" else None,
              "issued_at": stamp(now), "expires_at": stamp(now + ttl), "founder_authority_inherited": False}
    journal.record("node.leased", record, key=record["lease_id"])
    return record


def lease_for_node(record: dict) -> dict:
    """What travels to the node: the lease without the body's own measurement or the answer it expects."""
    return {k: v for k, v in record.items() if k not in KEPT_BY_THE_BODY}


def _receipt_bytes(receipt: dict) -> bytes:
    body = {k: v for k, v in receipt.items() if k != "signature"}
    return RECEIPT_DOMAIN + json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def receipt_digest(receipt: dict) -> str:
    return sha256_json({k: v for k, v in receipt.items() if k != "signature"})


def perform(lease_record: dict, key, *, measure=None) -> dict:
    """Run on the node: do the leased work and sign a receipt with the node's own key.

    ``measure`` defaults to ``compute.benchmark``; it is called with the lease's runs and workload."""
    from greg.founder import public_bytes
    result = (measure or compute.benchmark)(lease_record["runs"], workload=lease_record["workload"])
    receipt = {"version": RECEIPT_VERSION, "lease_id": lease_record["lease_id"], "node_id": lease_record["node_id"],
               "node_key_id": key_id(public_bytes(key.public_key()).hex()),
               "capability": lease_record["capability"], "target": lease_record["target"],
               "consequence_class": lease_record["consequence_class"],
               "workload_digest": result.get("workload_digest"), "output_digest": result.get("output_digest"),
               "result": result, "timing_basis": TIMING_BASIS, "completed_at": iso(utcnow())}
    receipt["signature"] = key.sign(_receipt_bytes(receipt)).hex()
    return receipt


def _verify_signature(public_hex: str, receipt: dict) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_hex)).verify(
            bytes.fromhex(receipt["signature"]), _receipt_bytes(receipt))
        return True
    except (InvalidSignature, ValueError, TypeError, KeyError):
        return False


def admit(journal: Journal, receipt: dict, *, now: datetime | None = None) -> dict:
    """Admit one node-signed receipt into the body's history, or refuse it with every reason (both are recorded)."""
    now = now or utcnow()
    if not isinstance(receipt, dict):
        raise NodeWorkError("a receipt is a JSON object")
    try:
        digest = receipt_digest(receipt)
    except (TypeError, ValueError):
        raise NodeWorkError("a receipt must be plain JSON") from None
    record = leases(journal).get(receipt.get("lease_id"))
    answered = _answers(journal)
    reasons = []
    if record is None:
        reasons.append("no lease of this body has this lease_id")
    else:
        done = answered.get(record["lease_id"])
        if done is not None:
            if done["receipt_digest"] == digest:
                return done                                     # the same receipt, applied again
            reasons.append("this lease was already answered")
        node = compute.node_states(journal, now=now).get(record["node_id"])
        if node is None or node["state"] != "ACTIVE":
            reasons.append(f"node is {(node or {}).get('state', 'not enrolled')}")
        elif node["command_digest"] != record["enrollment_digest"]:
            reasons.append("the node was enrolled again since this lease; an old lease is not its to answer")
        if not isinstance(receipt.get("signature"), str) or \
                not _verify_signature(record["node_public_key"], receipt):
            reasons.append("signature does not verify under the key of the enrollment this lease was made under")
        for field in ("node_id", "capability", "target", "consequence_class", "workload_digest"):
            if receipt.get(field) != record[field]:
                reasons.append(f"{field} is not the lease's")
        if receipt.get("consequence_class") not in CONSEQUENCE_CLASSES:
            reasons.append("unknown consequence class")
        elif node is not None and node["state"] == "ACTIVE":
            outside = LightCone.from_dict(node["light_cone"]).admits(
                capability=str(receipt.get("capability", "")), target=str(receipt.get("target", "")),
                consequence_class=receipt["consequence_class"], cost_usd=0, at=now)
            reasons += [f"outside the node's cone: {r}" for r in outside]
        if now >= instant(record["expires_at"]):
            reasons.append("the lease expired")
        result = receipt.get("result") if isinstance(receipt.get("result"), dict) else {}
        if receipt.get("output_digest") != record["expected_output_digest"] or \
                result.get("output_digest") != record["expected_output_digest"] or result.get("deterministic") is not True:
            reasons.append("the work's output is not the leased workload's output")
        if result.get("workload_digest") != record["workload_digest"]:
            reasons.append("the result is for another workload")
        try:
            compute._seconds(result)
        except ValueError as exc:
            reasons.append(f"result: {exc}")
    if reasons:
        refused = {"lease_id": receipt.get("lease_id"), "node_id": receipt.get("node_id"), "receipt_digest": digest,
                   "reasons": reasons, "at": iso(now)}
        journal.record("node.receipt_refused", refused, key=[str(receipt.get("lease_id")), digest, iso(now),
                                                             sha256_json(reasons)])
        return {**refused, "admitted": False}
    admitted = {"lease_id": record["lease_id"], "node_id": record["node_id"],
                "enrollment_digest": record["enrollment_digest"], "purpose": record["purpose"],
                "receipt_digest": digest, "node_key_id": receipt.get("node_key_id"),
                "output_digest": receipt["output_digest"], "result": receipt["result"],
                "timing_basis": TIMING_BASIS, "signature": receipt["signature"], "at": iso(now), "admitted": True,
                # from issuing the lease to admitting the answer, on the body's own clock
                "turnaround_seconds": round((now - instant(record["issued_at"])).total_seconds(), 3)}
    journal.record("node.receipt_admitted", admitted, key=[record["lease_id"], digest])
    return admitted


def evaluate(journal: Journal, lease_id: str, *, now: datetime | None = None) -> dict:
    """RETAIN or REGRESS one node from its admitted evaluation receipt. Idempotent per lease."""
    for e in evaluations(journal):
        if e["lease_id"] == lease_id:
            return e
    now = now or utcnow()
    record = leases(journal).get(lease_id)
    if record is None or record["purpose"] != "evaluate":
        raise NodeWorkError("no evaluation lease of this body has this lease_id")
    admitted = _answers(journal).get(lease_id)
    if admitted is None:
        raise NodeWorkError("the lease has no admitted receipt to evaluate")
    verdict = compute.verify_improvement(record["before"], admitted["result"])
    # The one speed evidence that is not the node's word: a fresh workload answered, delivery included, in less time
    # than the body's own fastest pass over the part the answer proves. The output proves the chain was computed once,
    # not once per run, and nothing about the ledger or the spawn, so only one chain counts.
    chain = (record["before"].get("components_seconds") or {}).get("sha256_chain") or [0]
    own = min(chain)
    confirmed = 0 <= admitted["turnaround_seconds"] < own
    out = {"lease_id": lease_id, "node_id": record["node_id"], "enrollment_digest": record["enrollment_digest"],
           "receipt_digest": admitted["receipt_digest"], "verdict": verdict,
           "decision": RETAIN if verdict["verdict"] == "VERIFIED" else REGRESS,
           "before_basis": "MEASURED_ON_THIS_BODY", "after_basis": TIMING_BASIS,
           "timing_evidence": CLOCK_CONFIRMED if confirmed else NODE_CLAIM,
           "turnaround_seconds": admitted["turnaround_seconds"], "body_chain_seconds": round(own, 6), "at": iso(now)}
    journal.record("node.evaluated", out, key=lease_id)
    return out


def main(argv: list[str]) -> int:
    """``python -m greg.node_work perform LEASE.json NODE_KEY.pem RECEIPT.json``: run on the node, as its own process."""
    from pathlib import Path

    from greg.founder import load_founder_key
    if argv[:1] != ["perform"] or len(argv) != 4:
        print("usage: python -m greg.node_work perform LEASE.json NODE_KEY.pem RECEIPT.json")
        return 2
    record = json.loads(Path(argv[1]).read_text())
    receipt = perform(record, load_founder_key(argv[2], None))
    temporary = Path(argv[3]).with_suffix(".tmp")
    temporary.write_text(json.dumps(receipt))
    temporary.replace(argv[3])
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
