"""What one approval of an exact scope covers after its first run (INTENT-20261223-REPEAT-APPROVAL-LIMITS).

The rule: one approval covers repeats of the same action only when the action is read-only or reversible work inside
the body. It then ends at the first of 7 days after the founder signed it, 20 runs, or one failed run. Every other
action (money, publishing, messages, credentials, anything irreversible) gets one run per approval.

This narrows only. ``end_used`` finds the approvals of one mission that have ended and withdraws each with the record
greg/autonomy.py and greg/recovery.py already use (``decision.withdrawn`` with ``voids_approval``), which the mission
fold reads: the scope leaves ``approved_scopes`` and its next selection asks again. Nothing here adds a scope, answers
a request or runs anything. The engine calls it at the start of every live mission step, before anything is observed
or dispatched, so the step that follows sees only approvals that still stand. A step dispatches at most one action, and
its sensors run once each, so no action runs past its limit. A body killed inside a dispatch settles that dispatch
from the Gate's record first (``_recover_dispatch``), so an interrupted run is counted before the next one is decided.

What counts, from the ledger alone:

- **the approval's time** is ``issued_at`` in the signed DECISION, not when the body read it;
- **a run** is a dispatch of this exact scope after that DECISION was accepted which the Gate receipted, or which the
  founder reconciled as executed. A refusal before the Gate ran anything (a detached capability, a wrong target) is
  not a run, nor is an interrupted dispatch later settled as not executed. While such a dispatch is unsettled the
  engine asks about it and dispatches nothing for it, so the approval waits with it;
- **a failed run** is a run that did not end DONE, a transient outage included, and an unknown outcome of a
  ``retry_safe`` read, which the engine would otherwise try again without asking. A run that ended DONE and did not
  change what it should have, or whose closure was refuted, is failure evidence greg/autonomy.py ``regress`` acts on.

Not covered here: a step the founder pre-approved inside the signed MISSION (it is part of the mission, not an
approval), what the light cone admits, and a compensation, which the Gate dispatches once whatever stands.
"""
from __future__ import annotations

from datetime import timedelta

from greg.founder import instant
from greg.journal import iso

MAX_RUNS = 20
MAX_AGE = timedelta(days=7)
# The internal writes that are reversible and stay inside the body: a file in the mission's own workspace, or a copy
# in the body's artifact store, or one new memo in the founder's delivery folder that never overwrites another. Each
# was read before it was listed. A capability not listed gets one run, so a new internal write starts at the narrow
# side. Notifications, backups, Foundry writes, workers and browser sessions are left out: they send, record elsewhere
# or can reach outside.
REVERSIBLE_LOCAL = frozenset({"fs.write", "artifact.store", "artifact.materialize", "venture.assess"})
# FOUNDER POINT, not a ruling: these two only read GitHub (GET), with a token already stored for it; the brief also
# writes one new local file. The daily brief is approved once and repeats today. Read strictly, "never credentials"
# would make it ask every morning; here the words are read as handing out, changing or acting with a credential.
# Emptying this set applies the strict reading.
READS_WITH_STORED_TOKEN = frozenset({"brief.engineering", "github.pulls"})
ONE_RUN = "one run; GREG asks you again before another"
REPEATS = (f"repeats of this exact action, until {MAX_AGE.days} days after you sign, {MAX_RUNS} runs or the first "
           "failed run, whichever comes first")


def repeats(manifest, cost_usd) -> bool:
    """Whether one approval of this action covers more than one run. Unknown means no."""
    if manifest is None or float(cost_usd or 0.0) > 0:
        return False
    if manifest.capability_id in READS_WITH_STORED_TOKEN:
        return manifest.consequence_class in ("read_only", "internal_write")
    if manifest.credentials:
        return False
    return manifest.consequence_class == "read_only" or (
        manifest.consequence_class == "internal_write" and manifest.network == "none"
        and manifest.capability_id in REVERSIBLE_LOCAL)


def lasts(manifest, cost_usd) -> str:
    """The same rule in the words the founder is shown on the ask."""
    return REPEATS if repeats(manifest, cost_usd) else ONE_RUN


def _runs(journal, mission_id: str, scope: str, after: int, pos, *, retry_safe: bool = False) -> list[dict]:
    """The runs of this scope recorded after ledger position ``after``, in ledger order: strategy runs, each at what
    its latest record says of it, and observations made under an approved SENSOR_SCOPE (``approved_scope``)."""
    out = {}
    for kind, field in (("mission.action", "scope_digest"), ("mission.observed", "approved_scope")):
        for e in journal.replay(kind):
            p = e.payload
            if p.get("mission_id") != mission_id or p.get(field) != scope or pos.get(e.event_id, -1) <= after:
                continue
            status = p.get("status") if kind == "mission.action" else p.get("sensor_status")
            dispatch = (p.get("action_id"), p.get("attempt")) if kind == "mission.action" else e.event_id
            if status == "RECONCILED_NOT_EXECUTED" or status == "UNCERTAIN" and not retry_safe:
                out.pop(dispatch, None)     # nothing ran, or nobody knows yet and nothing more runs until they do
            elif p.get("receipt") or status in ("DONE", "UNCERTAIN"):
                out[dispatch] = {"at": pos.get(e.event_id, -1), "status": status}
    return sorted(out.values(), key=lambda r: r["at"])


def ended(*, repeatable: bool, runs: list[dict], signed_at, now) -> str | None:
    """Why an approval no longer stands, or None. ``runs``: its runs in order, each with a ``status``. ``signed_at``
    is None only on a replay stand-in that verifies no signature; a body counts signed answers alone."""
    failed = next((r for r in runs if r["status"] != "DONE"), None)
    if failed is not None:
        return f"a run under it did not succeed ({failed['status']})"
    if not repeatable:
        return "it covered one run, and that run happened" if runs else None
    if len(runs) >= MAX_RUNS:
        return f"it covered {MAX_RUNS} runs, and they happened"
    if signed_at is not None and now >= signed_at + MAX_AGE:
        return f"it was signed {MAX_AGE.days} days ago or more"
    return None


def end_used(journal, book, registry, mission_id: str, now) -> list[str]:
    """Withdraw every approval of this mission that has ended; returns the request ids. ``book`` is current."""
    m = book.missions.get(mission_id)
    if m is None or not m.approved_scopes:
        return []                       # nothing stands, so nothing can end: the common case reads no history
    from greg.missions import GATE_SCOPE_ASKS
    pos, done = journal.positions(""), []
    for rid, request in sorted(book.requests.items()):
        answer = book.answers.get(rid)
        if request.get("kind") not in GATE_SCOPE_ASKS or request.get("mission_id") != mission_id \
                or (answer or {}).get("answer") != "approve" or rid in book.withdrawn or rid in book.consumed \
                or request.get("scope_digest") not in m.approved_scopes or request.get("compensation"):
            continue
        accepted, signed_at = book.approved_at(rid)
        asked = request.get("authority_requested") or {}
        cost = asked.get("cost_usd", 0.0)
        manifest = registry.manifests.get(asked.get("capability"))
        why = ended(repeatable=repeats(manifest, cost),
                    runs=_runs(journal, mission_id, request["scope_digest"], pos.get(accepted, -1), pos,
                               retry_safe=bool(manifest is not None and manifest.retry_safe)),
                    signed_at=signed_at, now=now)
        if why is None:
            continue
        journal.record("decision.withdrawn", {
            "request_id": rid, "mission_id": mission_id, "voids_approval": True, "limit": why,
            "why": f"this approval has ended: {why}. GREG asks again before running it"[:400],
            "at": iso(now)}, key=[rid, "withdrawn", "limit"])
        done.append(rid)
    return done
