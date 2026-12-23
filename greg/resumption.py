"""What a founder's resume does with evidence that arrived while a mission was paused.

Founder decision, 2026-12-23 (docs/intent/INTENT-20261223-RESUMPTION.json): "Pause execution without unnecessarily
suspending awareness. Resume cognition without automatically expanding authority."

While a mission is paused the body keeps recording evidence and the mission does nothing. On its first step after
the resume, once a dispatch the body died inside is settled and before anything new runs, the mission engine calls
``weigh_resume`` once. It weighs what the ledger holds since the pause, restates the authority that is left, and
records one ``mission.resumption``. That record may bring the mission's next read-only observation forward to now.
It is the only thing it can do: nothing that arrived during the pause is replayed, no strategy is chosen here and
nothing is approved. What follows is the mission's ordinary step: an open question about an interrupted dispatch
comes first, the world is re-read through the Gate, and every act takes a fresh single-action grant inside the
signed mandate or asks the founder.

The record is one ledger fact keyed by the resume, so a body killed at any point either has it or makes it again.
"""
from __future__ import annotations

from datetime import datetime
import hashlib

from greg.journal import iso

REASSESS, KEEP_CADENCE, RENEW = "REASSESS_NOW", "KEEP_CADENCE", "RENEWAL_REQUIRED"
LISTED = 20          # evidence items named in one record; the counts always cover all of them

# One vocabulary over the states the body already has. Nothing here is a new state: each row names the record that
# puts something into it and what the body then does. tests/unit/test_greg_resumption.py holds every mission,
# capability and goal status to exactly one row.
LIFECYCLE = {
    "ACTIVE": {"means": "does legitimate work inside its current authority",
               "mission": ("ACTIVE",), "capability": ("ATTACHED",), "goal": ("awake", "dormant", "blocked")},
    "PAUSED": {"means": "does nothing; evidence and state are kept; only a signed resume lifts it",
               "mission": ("PAUSED",), "goal": ("paused",), "body": ("BODY_PAUSE", "PAUSE file", "crash-loop hold")},
    "RESUMED": {"means": "reconciles what arrived, restates authority, then continues as ACTIVE",
                "mission": ("mission.resumption",), "body": ("BODY_RESUME",)},
    "CANCELLED": {"means": "never restarts by itself; what it already did is compensated or kept",
                  "mission": ("ABANDONED", "SUPERSEDED"), "goal": ("superseded",)},
    "REVOKED": {"means": "the authority or capability cannot be used again until the founder grants it anew; "
                         "what was learned with it stays on the ledger",
                "capability": ("DETACHED", "QUARANTINED"), "goal": ("revoked",),
                "body": ("device.revoked", "node.revoked")},
    "COMPLETED": {"means": "results are kept and completed work is not repeated",
                  "mission": ("ACHIEVED",), "goal": ("completed",)},
    "TERMINATED": {"means": "the body is off and no restart brings it back; a person at the machine runs greg start",
                   "body": ("BODY_STOP",)},
    "NOT_ADMITTED": {"means": "known, and not usable until the founder attaches it",
                     "capability": ("DISCOVERED", "VERIFIED")},
}


def _capabilities(m) -> set[str]:
    spec = m.spec
    named = {(c.get("sensor") or {}).get("capability") for c in spec.get("success_checks", [])}
    named |= {s.get("capability") for s in spec.get("strategies", [])}
    return {c for c in named if c}


def _functions(m) -> set[str]:
    spec = m.spec
    named = {(c.get("sensor") or {}).get("function") for c in spec.get("success_checks", [])}
    named |= {s.get("function") for s in spec.get("strategies", [])} | {(m.blocker or {}).get("function")}
    return {f for f in named if f}


def _relevant(event, m, terms: set[str], capabilities: set[str], functions: set[str], registry) -> dict | None:
    """What this fact is evidence of for the mission, or None. Text is matched as Goal Gravity matches intake."""
    from greg.goal_gravity import _norm
    kind, p = event.type, event.payload
    if kind == "greg.external.ingested":
        named = sorted(t for t in terms if f" {t} " in f" {_norm(p.get('content', ''))} ")
        if not named:
            return None
        return {"kind": "external report", "trust": "untrusted", "source": p.get("source"), "names": named,
                "content_sha256": p.get("content_sha256")}
    if kind in ("greg.capability.state", "greg.capability.registered"):
        cid = p.get("capability_id") or (p.get("manifest") or {}).get("capability_id")
        manifest = registry.manifests.get(cid)
        if cid in capabilities or (manifest is not None and manifest.function in functions):
            return {"kind": "capability change", "trust": "attributed", "capability": cid, "state": p.get("state")}
    if kind == "greg.mission.appraised" and p.get("mission_id") == m.mission_id:
        return {"kind": "appraisal", "trust": "attributed", "verdict": p.get("verdict")}
    return None


def _refusal(event) -> str | None:
    """Why this fact may not count, or None: text shaped like instructions, or content that is not what was hashed."""
    p = event.payload
    if event.type != "greg.external.ingested":
        return None
    if p.get("quarantined"):
        return "quarantined: shaped like instructions"
    if not p.get("truncated") and hashlib.sha256(p.get("content", "").encode()).hexdigest() != p.get("content_sha256"):
        return "content does not match its recorded digest"
    return None


def weigh(events: list, m, registry) -> dict:
    """The evidence since the pause: what counts, and why each other relevant item does not.

    Order is the ledger's, not a clock's: an item older than the mission's latest reading is stale, because that
    reading already saw the world it describes. Two items that disagree both count. Neither is believed: the
    mission's own sensor decides."""
    from greg.goal_gravity import _mission_terms
    terms, capabilities, functions = _mission_terms(m.spec), _capabilities(m), _functions(m)
    read = max((i for i, e in enumerate(events) if e.type == "greg.mission.observed"
                and e.payload.get("mission_id") == m.mission_id), default=-1)
    counts = {"counted": 0, "duplicate": 0, "stale": 0, "refused": 0, "irrelevant": 0}
    items, seen = [], set()
    for i, event in enumerate(events):
        about = _relevant(event, m, terms, capabilities, functions, registry)
        if about is None:
            counts["irrelevant"] += event.type == "greg.external.ingested"
            continue
        refused = _refusal(event)
        same = about.get("content_sha256")
        verdict = "refused" if refused else "stale" if i < read else \
            "duplicate" if same is not None and same in seen else "counted"
        if verdict == "counted" and same is not None:
            seen.add(same)
        counts[verdict] += 1
        items.append({"event_id": event.event_id, **about, "verdict": verdict,
                      **({"why": refused} if refused else {})})
    items.sort(key=lambda item: item["verdict"] != "counted")      # what counted is always among those listed
    return {"counts": counts, "items": items[:LISTED]}


def authority_left(m, registry, open_asks: list, now: datetime) -> dict:
    """The mission's authority as it stands at the resume. A statement for the record: the Gate decides each act."""
    unusable = {}
    for cid in sorted(_capabilities(m)):
        ok, why = registry.usable(cid)
        if not ok:
            unusable[cid] = why
    return {"mandate_expires_at": m.cone.horizon,
            "mandate_expired": datetime.fromisoformat(m.cone.horizon.replace("Z", "+00:00")) <= now,
            "budget_usd": m.cone.budget_usd,
            "budget_left_usd": round(max(0.0, m.cone.budget_usd - m.committed_usd), 9),
            "unusable_capabilities": unusable, "unsettled_dispatches": sorted(m.uncertain),
            "open_asks": sorted(r["request_id"] for r in open_asks if r.get("mission_id") == m.mission_id),
            "grants": "none carried over: every act takes a fresh single-action grant"}


def weigh_resume(engine, m, now: datetime) -> dict:
    """Record what the resume found and whether the mission looks at the world now. Once per resume."""
    history = engine.journal.replay()
    start = next((i for i, e in enumerate(history) if e.event_id == m.paused_event), len(history))
    evidence = weigh(history[start + 1:], m, engine.registry)
    authority = authority_left(m, engine.registry, engine.book.open_requests(), now)
    if authority["mandate_expired"]:
        decision, why = RENEW, "the signed mandate expired: the founder is asked to renew it, and nothing else runs"
    elif evidence["counts"]["counted"]:
        decision, why = REASSESS, "evidence about this mission arrived while it was paused: it looks again now"
    else:
        decision, why = KEEP_CADENCE, "nothing about this mission arrived while it was paused"
    return engine.journal.record("mission.resumption", {
        "mission_id": m.mission_id, "paused_event": m.paused_event, "resumed_event": m.resumed_event,
        "decision": decision, "why": why, "evidence": evidence, "authority": authority,
        "waiting_on": (m.blocker or {}).get("type"),
        "reassess_at": iso(now) if decision == REASSESS else None, "at": iso(now)},
        key=[m.mission_id, "resumption", m.resumed_event]).payload


def latest(journal) -> dict[str, dict]:
    """Each mission's latest resumption for ``greg status``: the decision, its counts and what it read first."""
    out: dict[str, dict] = {}
    for e in journal.replay("mission."):
        p = e.payload
        if e.type == "greg.mission.resumption":
            out[p["mission_id"]] = {"at": p["at"], "decision": p["decision"], "why": p["why"],
                                    "evidence": p["evidence"]["counts"], "authority": p["authority"], "then_read": {}}
        elif e.type == "greg.mission.observed" and p.get("mission_id") in out:
            out[p["mission_id"]]["then_read"].setdefault(p["check_id"], p["passed"])
    return out
