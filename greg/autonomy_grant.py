"""Bounded autonomy on a running body: the founder's signed AUTONOMY_GRANT, enforced (directive section 59, WU-09).

The question section 59 asks is "for capability X, performing action class Y, against target Z, under budget B,
what level of autonomy has evidence earned?" ``greg/autonomy.py`` answers it from evidence up to SUPERVISED_CANARY and
regresses a standing approval after a failed run. Above that, a level needs the founder's signature for that exact
tuple. ``autonomy/levels.py`` verifies such a signature; until now no running body accepted one (the body refused the
kind). This module is the body's command path for it, and the one place a mission consults it.

What a grant is. One founder-key ``AUTONOMY_GRANT`` (a device key cannot sign the kind) whose body is
``{"subject", "tuple", "level", "bounds"}``: the subject is this body, the tuple is ``autonomy.levels.AutonomyTuple``,
the level is A5 ("execute reversible low-risk actions", which on this body means the lowest write class,
``internal_write``: a write inside the body's own workspace, never anything external), and ``bounds`` carries what the tuple's free-text duration
could not enforce: ``grant_id``, ``not_before``, ``expires_at`` (at most ``MAX_WINDOW`` later) and ``max_uses``. It is
issued through ``AutonomyAuthority.issue`` on the body's own ledger, so the signature, subject, tuple, level, bounds and
single-use nonce are checked by that one issuer, not a second one here.

What it admits, and nothing more. A mission step is admitted under a grant only when every one of these holds:

* the grant is ACTIVE (see ``status``);
* the step's capability is the tuple's capability, resolved to the manifest the body holds, whose consequence class is
  the tuple's, with no network, no credentials and a zero spending ceiling, at zero cost;
* the step's target matches the tuple's target pattern (``fnmatch``);
* the founder-signed mission already names the capability and the target in its light cone, and the only reason the
  step falls outside that cone is its consequence ceiling (a grant never adds a capability, a target, money or time
  to a mission the founder signed);
* the founder has not rejected this exact scope in this mission.

The admission goes where the mission's own ``pre_approved_steps`` go (``signed_scopes`` of ``AuthorityOffice.act``):
past the light cone for that one action only. A constitutional requirement for a human is still answered by an
exact-scope founder DECISION alone, and the policy, the Gate and the receipt are unchanged. Each use is recorded
before dispatch (``autonomy.grant_used``, keyed by the proposal) and named in the Gate grant record
(``admitted_by``), so a crash after the record still counts the use.

It ends at once. A grant is REVOKED by a founder ``CAPABILITY_GRANT_REVOKE`` naming it; ENDED by any of a pause,
a ``BODY_STOP``, a restore, or one refuted or ineffective run in its tuple after it was applied
(``greg.autonomy.failures``); EXPIRED at ``expires_at``; EXHAUSTED at ``max_uses``. Every state but ACTIVE and
NOT_YET is final: nothing brings a grant back, a restart included, because the state is read from the journal.

Authority. A grant is the founder's own authority, bounded by its tuple and its bounds. Building this grants nothing:
no grant exists until the founder signs one, and these tests sign with test keys only.
"""
from __future__ import annotations

from dataclasses import asdict, fields
from datetime import datetime, timedelta
from fnmatch import fnmatchcase

from greg.founder import instant
from greg.journal import iso
from greg.missions import MissionError

GRANT_KIND = "AUTONOMY_GRANT"
BODY_SUBJECT = "spiffe://uniimente.internal/greg/body"
LEVEL = 5                                   # autonomy.levels A5: execute reversible low-risk actions
ENVIRONMENT = "developmental-sandbox"
CONSEQUENCES = ("internal_write",)           # the lowest write class (capabilities.genome); nothing external
MAX_WINDOW = timedelta(days=30)
MAX_USES = 1000
BOUNDS_KEYS = {"grant_id", "not_before", "expires_at", "max_uses"}
FINAL = ("REVOKED", "ENDED", "EXPIRED", "EXHAUSTED")


class _Checked:
    """The body's own verifier already checked this envelope at the body's clock, before its nonce was spent;
    ``AutonomyAuthority`` re-reads it through this view, which answers only for that same envelope."""

    def __init__(self, envelope: dict, principal: str):
        self._envelope, self._principal = envelope, principal

    def verify(self, authorization, *, expected_kind: str):
        if authorization is not self._envelope or self._envelope.get("kind") != expected_kind:
            raise ValueError("not the envelope this body verified")
        return self._envelope

    def principal(self, envelope):
        return self._principal


def _bounds(raw) -> dict:
    if not isinstance(raw, dict) or set(raw) != BOUNDS_KEYS:
        raise MissionError(f"an autonomy grant's bounds take exactly {sorted(BOUNDS_KEYS)}: without an end date and a "
                           "use limit it could not be bounded, so it is refused")
    gid, uses = raw["grant_id"], raw["max_uses"]
    if not isinstance(gid, str) or not 1 <= len(gid) <= 64:
        raise MissionError("grant_id names the grant in 1 to 64 characters")
    if isinstance(uses, bool) or not isinstance(uses, int) or not 1 <= uses <= MAX_USES:
        raise MissionError(f"max_uses is a whole number from 1 to {MAX_USES}")
    start, end = instant(raw["not_before"]), instant(raw["expires_at"])
    if not end > start or end - start > MAX_WINDOW:
        raise MissionError(f"the window runs forward and lasts at most {MAX_WINDOW.days} days")
    return {"grant_id": gid, "not_before": iso(start), "expires_at": iso(end), "max_uses": uses}


def _refusal(body, tuple_) -> str | None:
    """Why this body will not enforce a grant for ``tuple_``, or None."""
    if tuple_.environment != ENVIRONMENT:
        return f"this body enforces grants for the {ENVIRONMENT} environment only, not {tuple_.environment!r}"
    if tuple_.consequence_class not in CONSEQUENCES:
        return f"{tuple_.consequence_class} is not the lowest local write class; a grant covers {list(CONSEQUENCES)}"
    if isinstance(tuple_.budget_usd, bool) or not isinstance(tuple_.budget_usd, (int, float)) \
            or float(tuple_.budget_usd) != 0.0:
        return "a grant covers unpaid actions only: spending keeps its own authority"
    if not isinstance(tuple_.target, str) or not tuple_.target.strip() or tuple_.target.strip("*/ ") == "":
        return "the target pattern must name a place, not everything"
    manifest = body.registry.manifests.get(tuple_.capability)
    if manifest is None:
        return f"{tuple_.capability} is not registered on this body"
    if manifest.consequence_class != tuple_.consequence_class:
        return f"{tuple_.capability} is {manifest.consequence_class}, not {tuple_.consequence_class}"
    if manifest.network != "none":
        return f"{tuple_.capability} uses the network ({manifest.network}); sending needs its own authority"
    if manifest.credentials:
        return f"{tuple_.capability} needs credentials; sensitive access needs its own authority"
    if float(manifest.budget_ceiling_usd or 0) != 0.0:
        return f"{tuple_.capability} may spend; spending needs its own authority"
    return None


def grants(journal) -> dict:
    """grant id -> its record (as applied) and its revocation, if any."""
    out = {e.payload["grant_id"]: {**e.payload, "revoked": None, "event_id": e.event_id}
           for e in journal.replay("autonomy.granted")}
    for e in journal.replay("autonomy.grant_revoked"):
        if e.payload["grant_id"] in out:
            out[e.payload["grant_id"]]["revoked"] = e.payload
    return out


def apply(body, payload, *, envelope: dict, principal: str, digest: str, now: datetime) -> dict:
    """The body's AUTONOMY_GRANT command: checked, issued once, recorded. Refuses whole or applies whole."""
    from autonomy.levels import AutonomyAuthority, AutonomyTuple
    if principal != "founder":
        raise MissionError("an autonomy grant is signed by the founder key itself, never a device")
    if not isinstance(payload, dict) or set(payload) != {"subject", "tuple", "level", "bounds"}:
        raise MissionError("an autonomy grant takes exactly subject, tuple, level and bounds")
    if payload["subject"] != BODY_SUBJECT:
        raise MissionError(f"this body enforces grants for itself ({BODY_SUBJECT}) only")
    if type(payload["level"]) is not int or payload["level"] != LEVEL:
        raise MissionError(f"this body enforces A{LEVEL} grants only (execute reversible low-risk actions)")
    names = {f.name for f in fields(AutonomyTuple)}
    if not isinstance(payload["tuple"], dict) or set(payload["tuple"]) != names:
        raise MissionError(f"the tuple takes exactly {sorted(names)}")
    tuple_ = AutonomyTuple(**payload["tuple"])
    bounds = _bounds(payload["bounds"])
    from greg.method_grant import grants as method_grants
    if bounds["grant_id"] in grants(body.journal) or bounds["grant_id"] in method_grants(body.journal):
        raise MissionError(f"grant {bounds['grant_id']} already exists; grants are never re-issued under one id")
    why = _refusal(body, tuple_)
    if why:
        raise MissionError("autonomy grant refused, nothing applied: " + why)
    authority = AutonomyAuthority(body.ledger, verifier=_Checked(envelope, principal))
    try:
        authority.issue(BODY_SUBJECT, tuple_, LEVEL, authorized_by=f"founder key {envelope['founder_key_id']}",
                        authorization=envelope, bounds=payload["bounds"])
    except ValueError as exc:
        raise MissionError(f"autonomy grant refused by the issuer: {exc}") from None
    record = {**bounds, "tuple": asdict(tuple_), "level": LEVEL, "subject": BODY_SUBJECT, "command_digest": digest,
              "founder_key_id": envelope["founder_key_id"], "applied_at": iso(now),
              "admits": "past the mission's consequence ceiling only, for this tuple; never a capability, target, "
                        "money or time the signed mission lacks, and never a constitutional requirement for a human"}
    body.journal.record("autonomy.granted", record, key=bounds["grant_id"])
    return {"grant_id": bounds["grant_id"], "state": status(body.journal, grants(body.journal)[bounds["grant_id"]],
                                                            now)}


def revoke(body, payload, digest: str, now: datetime) -> dict:
    known = grants(body.journal)
    if known[payload["grant_id"]]["revoked"] is None:
        body.journal.record("autonomy.grant_revoked", {"grant_id": payload["grant_id"],
                                                       "reason": payload["reason"].strip(),
                                                       "command_digest": digest, "at": iso(now)},
                            key=payload["grant_id"])
    return {"grant_id": payload["grant_id"], "state": "REVOKED"}


def _matches(record: dict, capability: str, target) -> bool:
    t = record["tuple"]
    return capability == t["capability"] and isinstance(target, str) and fnmatchcase(target, t["target"])


def uses(journal, grant_id: str) -> int:
    return sum(1 for e in journal.replay("autonomy.grant_used") if e.payload.get("grant_id") == grant_id)


def ended_by(journal, record: dict) -> str | None:
    """What ended this grant after it was applied, or None: a pause, a BODY_STOP, a restore, or one refuted or
    ineffective run in its tuple."""
    from greg.autonomy import failures
    pos = journal.positions("")
    start = pos.get(record["event_id"], -1)
    for e in journal.replay("body."):
        if e.type in ("greg.body.paused", "greg.body.restored") and pos.get(e.event_id, -1) > start:
            return f"{e.type.rsplit('.', 1)[-1]} after the grant"
    for e in journal.replay("command.accepted"):
        if e.payload.get("kind") == "BODY_STOP" and pos.get(e.event_id, -1) > start:
            return "stopped after the grant"
    for f in failures(journal):
        run = f["run"]
        if pos.get(run.event_id, -1) > start and _matches(record, run.payload.get("capability"),
                                                           _target_of(journal, run.payload)):
            return f"a {f['kind']} run in its tuple ({run.payload.get('action_id')}): {f['why']}"[:300]
    return None


def _target_of(journal, action: dict):
    """The target a recorded action ran against: its strategy's signed target."""
    for e in journal.replay("mission.registered"):
        if e.payload.get("mission_id") == action.get("mission_id"):
            for s in e.payload.get("spec", {}).get("strategies", []):
                if s.get("action_id") == action.get("action_id"):
                    return s.get("target")
    return None


def status(journal, record: dict, now: datetime) -> str:
    if record["revoked"] is not None:
        return "REVOKED"
    if ended_by(journal, record) is not None:
        return "ENDED"
    if now >= instant(record["expires_at"]):
        return "EXPIRED"
    if uses(journal, record["grant_id"]) >= record["max_uses"]:
        return "EXHAUSTED"
    if now < instant(record["not_before"]):
        return "NOT_YET"
    return "ACTIVE"


def covering(journal, m, manifest, *, target, cost_usd: float, scope: str, now: datetime) -> dict | None:
    """The active grant that admits this one mission step past its consequence ceiling, or None (module docstring)."""
    if float(cost_usd or 0) != 0.0 or scope in m.rejected_scopes:
        return None
    if manifest.network != "none" or manifest.credentials or float(manifest.budget_ceiling_usd or 0) != 0.0:
        return None
    outside = m.cone.admits(capability=manifest.capability_id, target=target,
                            consequence_class=manifest.consequence_class, cost_usd=0.0, spent_usd=m.committed_usd,
                            at=now)
    ceiling = f"{manifest.consequence_class} exceeds scope ceiling {m.cone.max_consequence_class}"
    if outside != [ceiling]:
        return None                      # inside already, or outside for a reason a grant never covers
    for gid, record in sorted(grants(journal).items()):
        if (record["tuple"]["consequence_class"] == manifest.consequence_class
                and _matches(record, manifest.capability_id, target) and status(journal, record, now) == "ACTIVE"):
            return record
    return None


def use(journal, record: dict, *, mission_id: str, action_id: str, scope: str, proposal_id: str,
        now: datetime) -> dict:
    """Count one use before dispatch, keyed by the proposal: a crash after this record still counts it, and a
    recovered dispatch of the same proposal is not counted twice."""
    key = [record["grant_id"], proposal_id]
    held = journal.retained("autonomy.grant_used", key)
    if held is not None:
        return held.payload
    return journal.record("autonomy.grant_used", {
        "grant_id": record["grant_id"], "mission_id": mission_id, "action_id": action_id, "scope_digest": scope,
        "proposal_id": proposal_id, "tuple": record["tuple"], "at": iso(now)}, key=key).payload


def report(journal, now: datetime) -> list[dict]:
    """Every grant, its state now, its uses and what ended it: for the founder's surfaces. Writes nothing."""
    out = []
    for gid, r in sorted(grants(journal).items()):
        state = status(journal, r, now)
        out.append({"grant_id": gid, "state": state, "tuple": r["tuple"], "level": f"A{r['level']}",
                    "window": [r["not_before"], r["expires_at"]], "uses": uses(journal, gid),
                    "max_uses": r["max_uses"],
                    "ended_by": (r["revoked"] or {}).get("reason") if state == "REVOKED"
                    else ended_by(journal, r) if state == "ENDED" else None})
    return out
