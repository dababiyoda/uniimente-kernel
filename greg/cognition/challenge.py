"""Challenge-resistant proof without compelled acceptance (directive section 9; requirement SG-A42).

Three read-only mechanisms over the one receipt envelope:

- ``package``: a selective-disclosure evidence package. Disclosed fields travel in the clear; each
  withheld field travels only as a salted SHA-256 commitment, so a recipient can later check a
  disclosed value against it without the sender re-issuing the package. The receipt's own content
  address (receipt_id) is carried so the package can be tied to the canonical record.
- ``challenge``: anyone holding the original request can re-derive the receipt through GREG's entry
  point and its independent falsifier. The verdict is UPHELD, REFUTED or NOT_REPRODUCIBLE, with the
  fields that differ; a challenge never edits the receipt, it produces a separate record.
- ``institutional_response``: the record of what a named accepting actor actually did with the
  package: accepted, disputed (data, model, jurisdiction, completeness or relevance) or declined,
  with its process, date and appeal path. Proof does not compel acceptance; the record says so.

Nothing here contacts anyone, publishes anything or creates authority.
"""
from __future__ import annotations

import hashlib
import json
import secrets

from .contracts import CognitionError, canonical, digest

PACKAGE_VERSION = "greg.cognition.package/0.1"
ALWAYS_DISCLOSED = ("receipt_id", "problem_id", "method", "method_version", "epistemic_class", "proof_type",
                    "abstention_state", "input_digest", "falsification_condition", "authority_created")
RESPONSES = ("accepted", "disputed", "declined")
DISPUTE_GROUNDS = ("data", "model", "jurisdiction", "completeness", "relevance")


def _commit(field: str, value, salt: str) -> str:
    return "sha256:" + hashlib.sha256(f"{salt}|{field}|{canonical(value)}".encode()).hexdigest()


def package(receipt: dict, disclose=(), *, salts: dict | None = None) -> tuple[dict, dict]:
    """Return (package, salts). Keep the salts private; reveal one to prove a withheld field later."""
    if not isinstance(receipt, dict) or "receipt_id" not in receipt:
        raise CognitionError("a package needs a receipt with its content address")
    unknown = set(disclose) - set(receipt)
    if unknown:
        raise CognitionError(f"cannot disclose fields the receipt does not have: {sorted(unknown)}")
    shown = {k: receipt[k] for k in (*ALWAYS_DISCLOSED, *disclose) if k in receipt}
    salts = dict(salts or {})
    withheld = {}
    for field in sorted(set(receipt) - set(shown)):
        salts.setdefault(field, secrets.token_hex(16))
        withheld[field] = _commit(field, receipt[field], salts[field])
    body = {"version": PACKAGE_VERSION, "disclosed": shown, "withheld_commitments": withheld,
            "limits": ["a digest proves integrity, not factual truth",
                       "formal results hold for the encoded model only",
                       "the recipient may dispute or decline; nothing here compels acceptance"],
            "authority_created": False}
    body["package_id"] = digest(body)
    return body, salts


def verify_package(pkg: dict) -> bool:
    body = {k: v for k, v in pkg.items() if k != "package_id"}
    return pkg.get("package_id") == digest(body) and pkg.get("authority_created") is False


def reveal_matches(pkg: dict, field: str, value, salt: str) -> bool:
    """Check a later-disclosed value against the package's commitment for that field."""
    return verify_package(pkg) and pkg["withheld_commitments"].get(field) == _commit(field, value, salt)


def challenge(receipt: dict, request: dict, *, registry=None, grounds: str = "recomputation") -> dict:
    """Re-derive the receipt from its original request; compare what can be compared deterministically."""
    from .cortex import reason, registry_view
    if digest(request) != receipt.get("input_digest"):
        return {"verdict": "NOT_REPRODUCIBLE", "reason": "the supplied request is not the receipt's input",
                "receipt_id": receipt.get("receipt_id"), "grounds": grounds, "authority_created": False}
    again = reason(request, registry=registry or registry_view())
    compared = ("method", "abstention_state", "output")
    differs = [k for k in compared if canonical(again.get(k)) != canonical(receipt.get(k))]
    refuted = again["evaluator_result"].get("verdict") == "REFUTED"
    from .transforms import falsify                      # mental-model operators attack the claimed answer too
    transforms = falsify(request, receipt, registry=registry)
    verdict = "REFUTED" if differs or refuted or transforms["state"] == "REFUTED" else "UPHELD"
    return {"verdict": verdict, "receipt_id": receipt["receipt_id"], "rederived_receipt_id": again["receipt_id"],
            "differing_fields": differs, "falsifier": again["evaluator_result"].get("verdict"),
            "transforms": transforms["operators"], "grounds": grounds,
            "note": "a challenge produces this separate record; the original receipt is never edited",
            "authority_created": False}


def institutional_response(pkg: dict, *, actor: str, response: str, process: str, date: str,
                           appeal_path: str, grounds=(), terms: str | None = None) -> dict:
    """Record what a named accepting actor did. Disputes name their grounds; acceptance is never assumed."""
    if not verify_package(pkg):
        raise CognitionError("the package does not match its digest")
    if response not in RESPONSES:
        raise CognitionError(f"response must be one of {RESPONSES}")
    if not all(isinstance(v, str) and v.strip() for v in (actor, process, date, appeal_path)):
        raise CognitionError("a response names its actor, process, date and appeal path")
    grounds = list(grounds)
    if response == "disputed" and (not grounds or set(grounds) - set(DISPUTE_GROUNDS)):
        raise CognitionError(f"a dispute names its grounds from {DISPUTE_GROUNDS}")
    record = {"package_id": pkg["package_id"], "actor": actor, "response": response, "grounds": grounds,
              "process": process, "terms": terms, "date": date, "appeal_path": appeal_path,
              "proof_compels_acceptance": False, "authority_created": False}
    record["record_id"] = digest(record)
    return record


if __name__ == "__main__":                  # read-only: package a receipt file, disclosing named fields
    import sys
    receipt = json.load(open(sys.argv[1]))
    pkg, salts = package(receipt, sys.argv[2:])
    print(json.dumps({"package": pkg, "keep_private_salts": salts}, indent=1))
