"""Decision supersession: one shared contract and one inbox, used by every organ that holds dependents.

Canonical source: uniimente-kernel adapters/supersession_inbox.py (shipped in uniimente-kernel-boundaries).
Semantic owner: Kernel adapters/contracts. Consumers: WealthMachineIntelligence, DALEOBANKS (Python, through
the pinned package) and PumpStation (a TypeScript port that must keep the same wire and the same rules).

When a decision that other organs depend on is revised, the Kernel sends each affected organ one signed
``decision.supersede`` message (``contracts/decision-supersession.schema.json``). The organ answers with one
signed ``supersession.ack`` (``contracts/supersession-ack.schema.json``). This module is the organ side:

- **transport**: the message must verify under the pinned bridge transport (v2), sent by ``kernel`` to this
  organ with operation ``decision.supersede``; the ack is signed by the organ for ``kernel``;
- **version**: an unknown schema or a malformed body is refused, never guessed;
- **idempotency**: the same ``supersession_id`` with the same body returns the stored ack (``duplicate``); the
  same id with a different body is a conflict and is refused;
- **monotonic revisions**: per decision ``lineage``, an older revision is acknowledged ``stale_ignored`` and
  changes nothing (an out-of-order or delayed message cannot resurrect a withdrawn commitment); a second,
  different message at the same revision is refused as conflicting;
- **durability**: the inbox is event-sourced on the organ's own EvidenceLedger/EventSpine. Applying a message
  is one append, so a crash leaves it either applied or not; a redelivery after restart is idempotent.

The organ supplies a pure ``apply(body) -> results`` for its own domain. Its current view of every dependent is
the fold of applied messages (``disposition_of``, ``basis_status``). A consumer that cannot establish whether
its decision basis is current (``basis_status`` returns ``unknown``) must withhold the consequential action.

Nothing here grants authority: the message states ``authority_created: false`` and
``financial_authority: false``, and an inbox refuses a body that claims otherwise. HMAC proves key
possession; a verifier holding a sender's key could forge it (see bridge_transport).
"""
from __future__ import annotations

import hashlib
import json

from adapters import bridge_transport as bt
from events.spine import Event, EventSpine
from provenance.ledger import EvidenceLedger

SCHEMA = "uniimente-decision-supersession/1"
ACK_SCHEMA = "uniimente-supersession-ack/1"
OPERATION = "decision.supersede"
ACK_OPERATION = "supersession.ack"
WIRE_VERSION = "1.1"
DISPOSITIONS = frozenset({"stands", "corrected", "withdrawn", "cancelled", "suspended", "held_for_founder",
                          "zeroed", "pending_founder", "reconcile_required", "revised"})
ACK_STATUSES = ("applied", "duplicate", "stale_ignored")


class SupersessionError(ValueError):
    """A message this inbox refuses: malformed, conflicting, or claiming authority."""


def digest(obj) -> str:
    return "sha256:" + hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def supersession_id(lineage: str, revision: int, recipient: str) -> str:
    return digest({"lineage": lineage, "revision": revision, "recipient": recipient})[:39]


def validate(body: dict, recipient: str) -> dict:
    """The contract's rules, checked in code (the JSON Schema is the shared description)."""
    if not isinstance(body, dict) or body.get("schema") != SCHEMA:
        raise SupersessionError(f"unknown or missing schema; this inbox reads {SCHEMA}")
    for field in ("supersession_id", "lineage", "recipient", "reason"):
        if not isinstance(body.get(field), str) or not body[field]:
            raise SupersessionError(f"{field} must be a non-empty string")
    if body["recipient"] != recipient:
        raise SupersessionError(f"addressed to {body['recipient']}, not {recipient}")
    decision = body.get("decision")
    if not isinstance(decision, dict) or not all(isinstance(decision.get(k), str) and decision[k]
                                                 for k in ("id", "verdict", "basis_digest")):
        raise SupersessionError("decision names id, verdict and basis_digest")
    revision = decision.get("revision")
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        raise SupersessionError("decision.revision is a positive integer")
    if body["supersession_id"] != supersession_id(body["lineage"], revision, recipient):
        raise SupersessionError("supersession_id is not derived from lineage, revision and recipient")
    superseded = body.get("superseded")
    if superseded is not None and not (isinstance(superseded, dict) and isinstance(superseded.get("id"), str)):
        raise SupersessionError("superseded is null or names the decision it replaces")
    if (superseded is None) != (revision == 1):
        raise SupersessionError("only revision 1 supersedes nothing")
    deps = body.get("dependents")
    if not isinstance(deps, list):
        raise SupersessionError("dependents is a list")
    for d in deps:
        if not (isinstance(d, dict) and isinstance(d.get("id"), str) and isinstance(d.get("kind"), str)
                and d.get("disposition") in DISPOSITIONS):
            raise SupersessionError(f"a dependent names id, kind and a known disposition: {d!r}"[:200])
    authority = body.get("authority")
    if not isinstance(authority, dict) or authority.get("authority_created") is not False \
            or authority.get("financial_authority") is not False:
        raise SupersessionError("a supersession creates no authority and no financial authority")
    if not isinstance(body.get("provenance"), dict):
        raise SupersessionError("provenance is an object")
    return body


class SupersessionInbox:
    """One organ's durable, idempotent, monotonic receiver of decision supersessions."""

    def __init__(self, path: str, constitution_hash: str, *, owner: str, legal_principal: str,
                 read_only: bool = False):
        if owner not in bt.KNOWN_IDENTITIES or owner == "kernel":
            raise ValueError("an inbox belongs to one organ")
        if not path or not constitution_hash or not legal_principal or legal_principal == "UNIIMENTE":
            raise ValueError("explicit state path, anchor and an accountable legal principal are required")
        self.owner, self.legal_principal = owner, legal_principal
        # A reader (a publication gate) never writes and ignores a torn final line the writer may be appending.
        self.ledger = (EvidenceLedger(constitution_hash, path, read_only=True, tail="ignore") if read_only
                       else EvidenceLedger(constitution_hash, path))
        self.spine = EventSpine(self.ledger)

    def close(self):
        self.ledger.close()

    # -- the fold -----------------------------------------------------------------------------------------
    def applied(self) -> list[dict]:
        return [e.payload for e in self.spine.replay("supersession.applied")]

    def _by_id(self, sid: str) -> dict | None:
        return next((p for p in self.applied() if p["supersession_id"] == sid), None)

    def current(self, lineage: str) -> dict | None:
        """The highest applied revision of a decision lineage."""
        rows = [p for p in self.applied() if p["lineage"] == lineage]
        return max(rows, key=lambda p: p["revision"]) if rows else None

    def disposition_of(self, dependent_id: str) -> dict | None:
        """The latest disposition this organ applied to one dependent (highest revision wins)."""
        best = None
        for p in self.applied():
            for r in p["results"]:
                if r["id"] == dependent_id and (best is None or p["revision"] > best["revision"]):
                    best = {**r, "revision": p["revision"], "lineage": p["lineage"], "decision": p["decision"]}
        return best

    def basis_status(self, lineage: str, decision_id: str) -> str:
        """``current``, ``superseded`` or ``unknown``: whether a decision is still the lineage's latest here."""
        latest = self.current(lineage)
        if latest is None:
            return "unknown"
        if latest["decision"]["id"] == decision_id:
            return "current"
        if any(p["decision"]["id"] == decision_id for p in self.applied() if p["lineage"] == lineage):
            return "superseded"
        return "unknown"

    def state_digest(self) -> str:
        return digest([(p["supersession_id"], p["body_digest"]) for p in self.applied()])

    # -- receiving ----------------------------------------------------------------------------------------
    def receive(self, headers: dict, body_bytes: bytes, apply) -> dict:
        """Verify, validate, apply once, and return ``{"body": ack_json, "headers": signed_headers}``."""
        bt.verify_headers(headers, body_bytes, nonce_cache=bt.NonceCache(), expected_sender="kernel",
                          expected_recipient=self.owner, expected_operation=OPERATION)
        try:
            body = json.loads(body_bytes)
        except ValueError as exc:
            raise SupersessionError(f"body is not JSON: {exc}") from None
        validate(body, self.owner)
        body_digest = digest(body)
        sid, lineage, revision = body["supersession_id"], body["lineage"], body["decision"]["revision"]
        prior = self._by_id(sid)
        if prior is not None:
            if prior["body_digest"] != body_digest:
                raise SupersessionError("this supersession_id was already applied with a different body")
            return self._ack(body, "duplicate", prior["results"], body_bytes)
        latest = self.current(lineage)
        if latest is not None and revision < latest["revision"]:
            return self._ack(body, "stale_ignored", [], body_bytes,
                             reason=f"revision {revision} is older than applied revision {latest['revision']}")
        if latest is not None and revision == latest["revision"]:
            raise SupersessionError("a different message already holds this revision of the lineage")
        results = apply(body)
        if not isinstance(results, list) or not all(isinstance(r, dict) and isinstance(r.get("id"), str)
                                                    and r.get("disposition") in DISPOSITIONS for r in results):
            raise SupersessionError("the organ's apply returned malformed results")
        self.spine.emit(Event(type="supersession.applied", source=f"spiffe://uniimente.internal/adapter/{self.owner}",
                              actor=f"spiffe://uniimente.internal/organ/{self.owner}",
                              legal_principal=self.legal_principal,
                              payload={"supersession_id": sid, "lineage": lineage, "revision": revision,
                                       "decision": body["decision"], "superseded": body.get("superseded"),
                                       "body_digest": body_digest, "results": results}))
        return self._ack(body, "applied", results, body_bytes)

    def _ack(self, body: dict, status: str, results: list, body_bytes: bytes, reason: str = "") -> dict:
        ack = {"schema": ACK_SCHEMA, "supersession_id": body["supersession_id"], "organ": self.owner,
               "lineage": body["lineage"], "revision": body["decision"]["revision"], "status": status,
               "results": results, "state_digest": self.state_digest(), "request_digest": bt.body_digest(body_bytes),
               "reason": reason, "authority_created": False}
        out = json.dumps(ack, sort_keys=True).encode()
        headers = bt.build_headers(out, identity=self.owner, schema_version=WIRE_VERSION,
                                   idempotency_key=body["supersession_id"][7:39], recipient="kernel",
                                   operation=ACK_OPERATION, request_digest=bt.body_digest(body_bytes),
                                   trace_id=body["lineage"][:64])
        return {"body": out.decode(), "headers": headers}
