"""Earned autonomy (directive sections 59-60): failure regresses a standing approval; the earned level is reported.

Neither part grants anything.

1. ``regress``: a standing approval falls as soon as failure evidence names a run it allowed. A founder APPROVAL of
   an exact unpaid scope stands until it is withdrawn: greg/missions.py keeps it in ``approved_scopes`` and voids it
   only on a paid run or a restore. When the evidence says a run under it failed, it is withdrawn the way
   greg/recovery.py withdraws an approval after a restore: one ``decision.withdrawn`` with ``voids_approval``, which
   the mission fold already reads. The next selection of that scope asks the founder again. Failure evidence is:

   - **refuted:** the independent appraisal REFUTED the closure whose window holds the run (greg/appraisal.py's
     window: since the registration, or the mission's previous hold, up to the closure);
   - **ineffective:** the run executed, the world was re-observed and the check it advances still failed, as the
     mission's own loop judged it (the ``routing.outcome`` ``ineffective`` record the engine writes). A run the
     founder reconciled as executed has no receipt, so the engine writes no such record for it; its effect is read
     from the observations after it, as the mission fold reads them.

   Each regression is recorded first as ``autonomy.regressed`` (the evidence), then as the withdrawal. Only approvals
   asked before the failed run are withdrawn, so an approval the founder gives after the regression stands. A
   withdrawal narrows authority; it never widens it. A live mission only: a closed one selects nothing more.

2. ``report``: a read-only fold of the journal per (capability, action class, target pattern, budget band). It names
   the level the evidence has earned: SHADOW, RECOMMENDER or SUPERVISED_CANARY, by the thresholds below. A refuted or
   ineffective run drops the tuple back at once: only verified runs after the latest such run count towards a level.
   Runs are ordered by where each run itself sits on the ledger, not by when its verdict was recorded (an appraisal
   retried after an unavailable run lands late). A run the founder reconciled as executed is counted apart and never
   verified (no Gate receipt shows it), but failure evidence naming it counts like any other. A regression always
   names a run that ``failures`` names, which the fold already counts as refuted or ineffective at that run's place,
   so it is counted but drops nothing a second time. Compensations (``mission.compensation_required``, closed by
   ``mission.compensated``) are counted against the run's tuple, never judged: the mission ended, which does not show
   the run failed. BOUNDED_AUTONOMY and MANAGE_BY_EXCEPTION are never earned from evidence: they would need a
   founder-signed grant, which does not exist (NEEDS_FOUNDER_DECISION). A level changes nothing: every action still
   needs its light cone, its exact-scope approvals and the Gate.

3. ``organ_stages``: the stage a founder-signed AUTONOMY_GRADUATE gave one organ on one tuple, lowered since by
   founder rejects, drift, failed runs, an ended duration, a restore or a signed command that takes it away
   (``narrowing``, which needs no evidence). **A stage is a label with no effect on what the Gate allows.** Neither
   the Gate, the engine nor a light cone reads it, and an A8 tuple asks for exactly the approvals an unstaged one does.
   What a demotion does change is narrower: it withdraws the tuple's standing approvals, so GREG asks again.
   Connecting a stage to the Gate is a founder decision, not made here. Before any code reads a stage as authority,
   the fold must re-verify graduations and grades against their signed commands, as greg/goal_gravity.py
   ``founder_facts`` does for missions: today code that holds the Journal can write either record.

Limits: a strategy the founder pre-approved inside the signed mission (``pre_approved_steps``) is part of the signed
mission and is not withdrawn here. A capability failure (a REFUSED receipt) counts against the level but does not
regress an approval: the mission's loop already keeps that strategy out of selection. An approval already standing on
a body when this code first runs is regressed by the failure evidence already on its ledger.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import timedelta
import math
import re
import unicodedata
import weakref

from autonomy.levels import (
    LEVELS as A_LEVELS,
    MAX_GRANTABLE as A_MAX_GRANTABLE,
    PROMOTION_CRITERIA as A_PROMOTION_CRITERIA,
    SEVERE_FAILURES as A_SEVERE_FAILURES,
    AutonomyTuple,
    PromotionEvidence,
    _authorizer_refusal,
)
from greg.capabilities import BUILTINS
from greg.founder import instant
from greg.journal import fact_id, iso
from greg.missions import TERMINAL, blames_strategy
from greg import routing
from greg.routing import founder_reconciled
from identity.text import fold
from provenance.ledger import sha256_json

LEVELS = ("SHADOW", "RECOMMENDER", "SUPERVISED_CANARY", "BOUNDED_AUTONOMY", "MANAGE_BY_EXCEPTION")
EARNED_CEILING = "SUPERVISED_CANARY"    # the highest level evidence alone reaches
RECOMMENDER_MIN_VERIFIED = 1            # verified runs since the latest failure
CANARY_MIN_VERIFIED = 5
CANARY_MIN_WILSON = 0.5                 # Wilson lower bound of the verified share of every judged run
WILSON_Z = 1.96
BUDGET_BANDS = ((0.0, "$0"), (1.0, "up to $1"), (10.0, "up to $10"), (100.0, "up to $100"))
SEVERE = ("refuted", "ineffective")
TUPLE = ("capability", "action_class", "target_pattern", "budget_band")
ABOVE_CEILING = ("needs a founder-signed grant for this exact tuple; no such grant exists yet "
                 "(NEEDS_FOUNDER_DECISION), so no evidence reaches it")


def _closure_windows(journal, pos) -> dict:
    """appraisal event id -> (mission id, verdict, window start, closure position, appraisal position), as
    greg/appraisal.py windows a closure: from the registration or the mission's previous hold to the closure the
    appraisal names. One pass over the marks in ledger order, so a long standing history costs n log n, not n^2."""
    marks = sorted((pos.get(e.event_id, -1), e.event_id, kind, e.payload.get("mission_id"))
                   for kind in ("mission.registered", "mission.held", "mission.achieved", "mission.unmet")
                   for e in journal.replay(kind))
    opened, closures, achieved = {}, {}, {}
    for at, eid, kind, mid in marks:
        if kind != "mission.registered" and mid in opened:     # a closure: its window opened at the latest start
            closures[eid] = (mid, opened[mid], at)
            if kind == "mission.achieved":
                achieved.setdefault(mid, eid)    # a bounded mission's appraisal names no closure: its achievement
        if kind in ("mission.registered", "mission.held"):
            opened[mid] = at
    windows = {}
    for e in journal.replay("mission.appraised"):
        p = e.payload
        closure = closures.get(p["closure_event"] if p.get("closure_event") else achieved.get(p.get("mission_id")))
        if closure is not None and closure[0] == p.get("mission_id"):
            mid, start, at = closure
            windows[e.event_id] = (mid, p.get("verdict"), start, at, pos.get(e.event_id, -1))
    return windows


def failures(journal) -> list[dict]:
    """Every completed run that failure evidence names, with that evidence (``refuted`` or ``ineffective``)."""
    pos = journal.positions("")
    runs = [e for e in journal.replay("mission.action") if e.payload.get("status") == "DONE"]
    by_receipt = {e.payload["receipt"]: e for e in runs if e.payload.get("receipt")}
    own = {}                            # mission id -> its completed runs and their positions, in ledger order
    for e in runs:
        mine = own.setdefault(e.payload["mission_id"], ([], []))
        mine[0].append(pos.get(e.event_id, -1))
        mine[1].append(e)
    out = []
    # Each judged run once, by its current record, at the place it was first judged (a revision corrects the
    # outcome; it does not move when the run was found ineffective).
    for first, e in routing.outcome_chains(journal):
        p = e.payload
        run = by_receipt.get(p.get("receipt"))
        if p.get("verdict") == "ineffective" and run is not None \
                and (run.payload["mission_id"], run.payload["action_id"]) == (p.get("mission_id"), p.get("action_id")):
            out.append({"kind": "ineffective", "run": run, "evidence": e.event_id, "at": pos.get(first.event_id, -1),
                        "why": f"it executed and the check it advances still failed ({str(p.get('reason'))[:160]})"})
    out += _reconciled_ineffective(journal, pos, runs, own)
    for appraisal, (mid, verdict, start, closure, at) in _closure_windows(journal, pos).items():
        if verdict != "REFUTED" or mid not in own:
            continue
        ats, ran = own[mid]             # the runs strictly inside the window: after its start, before its closure
        for run in ran[bisect_right(ats, start):bisect_left(ats, closure)]:
            out.append({"kind": "refuted", "run": run, "evidence": appraisal, "at": at,
                        "why": "the independent appraisal refuted the closure this run belongs to"})
    return sorted(out, key=lambda f: (f["at"], pos.get(f["run"].event_id, -1)))


def _reconciled_ineffective(journal, pos, runs, own) -> list[dict]:
    """The founder-reconciled runs the mission's own loop judged ineffective.

    The engine writes ``routing.outcome`` for a receipted run only: a reconciliation has no receipt and never moves
    routing. Its effect is still judged, as the mission fold judges any DONE run: each check the strategy advances is
    decided by its first observation after the run (before the strategy's next run) that passed or measured the
    world. A measured failure there is the fold's "executed but ... still failing", read through the engine's own
    ``blames_strategy``. A strategy whose output another strategy binds is done, not ineffective, as in the fold.
    The fold's one other exception (a run already blamed for damaging another check) is not followed: that run counts
    as ineffective here too, which only narrows."""
    reconciled = [e for e in runs if founder_reconciled(e.payload)]
    if not reconciled:                  # the common case costs nothing more
        return []
    specs = {e.payload["mission_id"]: e.payload.get("spec") or {} for e in journal.replay("mission.registered")}
    observed = {}                       # (mission id, check id) -> its observations and their positions, in order
    for e in journal.replay("mission.observed"):
        mine = observed.setdefault((e.payload.get("mission_id"), e.payload.get("check_id")), ([], []))
        mine[0].append(pos.get(e.event_id, -1))
        mine[1].append(e)
    out = []
    for run in reconciled:
        mid, aid = run.payload["mission_id"], run.payload["action_id"]
        strategies = specs.get(mid, {}).get("strategies", [])
        strategy = next((s for s in strategies if s.get("action_id") == aid), None)
        if strategy is None or any(b.get("from", {}).get("action_id") == aid
                                   for s in strategies for b in s.get("bind", [])):
            continue
        ats, ran = own[mid]
        at = pos.get(run.event_id, -1)
        end = next((ats[i] for i in range(bisect_right(ats, at), len(ats)) if ran[i].payload["action_id"] == aid),
                   None)                # the strategy's next run sets its pending effect afresh
        blamed = []
        for check in strategy.get("advances", []):
            seen, obs = observed.get((mid, check), ((), ()))
            for i in range(bisect_right(seen, at), len(seen)):
                if end is not None and seen[i] > end:
                    break
                o = obs[i].payload
                if o.get("passed"):
                    break
                reason = f"executed but {check} still failing: {o.get('detail')}"[:300]
                if blames_strategy(reason):
                    blamed.append((seen[i], obs[i].event_id, reason))
                    break               # an unmeasured read decides nothing: the next observation does
        if blamed:
            seen_at, evidence, reason = min(blamed)
            out.append({"kind": "ineffective", "run": run, "evidence": evidence, "at": seen_at,
                        "why": "the founder reconciled it as executed and the check it advances still failed "
                               f"({reason[:160]})"})
    return out


def regress(journal, book, now) -> list[dict]:
    """Withdraw every standing approval a failed run ran under (see the module docstring); returns what it recorded.

    Called by the body before any mission selects its next action, so a regressed scope is asked about again."""
    book.rebuild()
    if not any(m.approved_scopes for m in book.missions.values() if m.status not in TERMINAL):
        return []                       # nothing stands, so nothing can fall
    pos = journal.positions("")
    asks = {}                           # (mission id, scope) -> the APPROVAL asks of that exact scope
    for rid, request in sorted(book.requests.items()):
        if request.get("kind") == "APPROVAL":
            asks.setdefault((request.get("mission_id"), request.get("scope_digest")), []).append(rid)
    recorded, handled = [], set()
    for failure in failures(journal):
        run = failure["run"].payload
        m = book.missions.get(run["mission_id"])
        scope = run.get("scope_digest")
        if m is None or m.status in TERMINAL or scope not in m.approved_scopes:
            continue
        ran_at = pos.get(failure["run"].event_id, -1)
        for rid in asks.get((m.mission_id, scope), ()):
            if ((book.answers.get(rid) or {}).get("answer") != "approve"
                    or rid in book.withdrawn or rid in book.consumed or rid in handled
                    or not pos.get(fact_id("decision.requested", rid), ran_at) < ran_at):
                continue
            handled.add(rid)
            key = [rid, "regressed"]
            regression = journal.retained("autonomy.regressed", key) or journal.record("autonomy.regressed", {
                "request_id": rid, "mission_id": m.mission_id, "action_id": run["action_id"], "scope_digest": scope,
                "tuple": tuple_of(journal, m.spec, run["action_id"], capability=run.get("capability")),
                "evidence": {"kind": failure["kind"], "event_id": failure["evidence"],
                             "run": failure["run"].event_id, "receipt": run.get("receipt")},
                "why": failure["why"], "at": iso(now)}, key=key)
            held = regression.payload        # the withdrawal is derived from the regression alone, so it re-records
            journal.record("decision.withdrawn", {
                "request_id": rid, "mission_id": m.mission_id, "voids_approval": True,
                "why": (f"a run of {held['action_id']} under this approval failed: {held['why']}; the approval no "
                        "longer stands, and GREG asks again before running it")[:400],
                "regression": regression.event_id, "at": held["at"]}, key=[rid, "withdrawn", "regressed"])
            recorded.append(regression.payload)
    if recorded:
        book.rebuild()
    return recorded


def _registered_manifest(journal, capability) -> dict:
    registered = [e.payload.get("manifest") or {} for e in journal.replay("capability.registered")
                  if (e.payload.get("manifest") or {}).get("capability_id") == capability]
    return registered[-1] if registered else {}


def _consequence_class(journal, capability) -> str:
    if capability in BUILTINS:
        return BUILTINS[capability][0].consequence_class
    return _registered_manifest(journal, capability).get("consequence_class", "unknown")


def engine_tuple(journal, tuple_: dict) -> dict | None:
    """``tuple_`` with the class and target pattern the engine itself derives for its capability, or None when no
    such capability is known. A target lies under its manifest's ``target_prefix``, so the prefix's scheme decides."""
    t = canonical_tuple(tuple_)
    capability = t["capability"]
    if capability in BUILTINS:
        prefix = BUILTINS[capability][0].target_prefix
    else:
        prefix = _registered_manifest(journal, capability).get("target_prefix")
    action_class = _consequence_class(journal, capability)
    if action_class == "unknown":
        return None
    return {**t, "action_class": action_class,
            "target_pattern": target_pattern(prefix if ":" in str(prefix or "") else t["target_pattern"])}


def target_pattern(target) -> str:
    """The target's scheme as a pattern: ``workspace:c.txt`` -> ``workspace:*``."""
    scheme, sep, _ = str(target or "").partition(":")
    return f"{scheme}:*" if sep else "*"


def budget_band(cost_usd) -> str:
    cost = float(cost_usd or 0.0)
    return next((label for limit, label in BUDGET_BANDS if cost <= limit), f"over ${BUDGET_BANDS[-1][0]:g}")


def tuple_of(journal, spec: dict, action_id: str, *, capability: str | None = None) -> dict:
    """(capability, action class, target pattern, budget band) of one signed strategy."""
    s = next((x for x in spec.get("strategies", []) if x.get("action_id") == action_id), {})
    capability = capability or s.get("capability") or f"function:{s.get('function', '?')}"
    return {"capability": capability, "action_class": _consequence_class(journal, capability),
            "target_pattern": target_pattern(s.get("target")), "budget_band": budget_band(s.get("cost_usd"))}


def wilson_lower(successes: int, trials: int, z: float = WILSON_Z) -> float:
    if trials <= 0:
        return 0.0
    p = successes / trials
    centre = p + z * z / (2 * trials)
    spread = z * math.sqrt(p * (1 - p) / trials + z * z / (4 * trials * trials))
    return max(0.0, (centre - spread) / (1 + z * z / trials))


def earned_level(evidence: dict) -> str:
    """The level the evidence has earned, never above EARNED_CEILING."""
    recent = evidence["verified_since_last_failure"]
    if recent >= CANARY_MIN_VERIFIED and evidence["wilson_lower"] >= CANARY_MIN_WILSON:
        return "SUPERVISED_CANARY"
    if recent >= RECOMMENDER_MIN_VERIFIED:
        return "RECOMMENDER"
    return "SHADOW"


def _blank(t: dict) -> dict:
    return {"tuple": t, "strategies": 0, "asked": 0, "approved": 0, "rejected": 0, "runs": 0, "reconciled": 0,
            "verified": 0, "refuted": 0, "ineffective": 0, "failed": 0, "unappraised": 0, "regressed": 0,
            "compensation_required": 0, "compensated": 0, "compensation_open": 0, "outcomes": []}


def report(journal) -> dict:
    """The earned level of every tuple a signed strategy names, from the journal alone. Writes nothing."""
    from greg.missions import MissionBook
    book = MissionBook(journal)          # founder answers count only as re-verified from signed DECISIONs
    pos = journal.positions("")
    rows = {}

    def row(t: dict) -> dict:
        key = tuple(t[k] for k in TUPLE)
        return rows.setdefault(key, _blank(dict(zip(TUPLE, key))))

    def strategy_row(mid, aid, capability=None):
        m = book.missions.get(mid)
        return row(tuple_of(journal, m.spec, aid, capability=capability)) if m is not None else None

    for mid, m in sorted(book.missions.items()):
        for s in m.spec.get("strategies", []):
            strategy_row(mid, s["action_id"])["strategies"] += 1
    for rid, request in book.requests.items():
        asked = request.get("authority_requested") if isinstance(request.get("authority_requested"), dict) else {}
        if request.get("kind") != "APPROVAL" or not asked.get("capability"):
            continue
        # the exact scope asked about (a compensation names its own capability, not its strategy's)
        r = row({"capability": asked["capability"],
                 "action_class": asked.get("consequence_class") or _consequence_class(journal, asked["capability"]),
                 "target_pattern": target_pattern(asked.get("target")),
                 "budget_band": budget_band(asked.get("cost_usd"))})
        r["asked"] += 1
        answer = (book.answers.get(rid) or {}).get("answer")
        if answer == "approve":
            r["approved"] += 1
        elif answer == "reject":
            r["rejected"] += 1
    judging = {}                        # mission id -> (closure positions, windows) of its appraised closures
    for w in sorted(_closure_windows(journal, pos).values(), key=lambda w: w[3]):
        at_closure, own = judging.setdefault(w[0], ([], []))
        at_closure.append(w[3])
        own.append(w)
    severe = {}                         # run event id -> the failure evidence naming it; ineffective outranks refuted
    for f in failures(journal):
        if severe.get(f["run"].event_id) != "ineffective":
            severe[f["run"].event_id] = f["kind"]
    for e in journal.replay("mission.action"):
        p = e.payload
        reconciled = p.get("status") == "DONE" and founder_reconciled(p)
        if not reconciled and (not p.get("receipt") or p.get("status") not in ("DONE", "REFUSED")):
            continue                    # neither a receipted run nor the founder's word that one ran
        r = strategy_row(p.get("mission_id"), p.get("action_id"), p.get("capability"))
        if r is None:
            continue
        at = pos.get(e.event_id, -1)
        if reconciled:                  # the founder says it ran; no Gate receipt shows it, so it is never verified,
            r["reconciled"] += 1        # but failure evidence naming it counts, as for any run
            kind = severe.get(e.event_id)
            if kind is not None:
                r[kind] += 1
                r["outcomes"].append((at, kind))
            continue
        if p["status"] == "REFUSED":    # the Gate ran it and the capability failed
            r["failed"] += 1
            r["outcomes"].append((at, "failed"))
            continue
        r["runs"] += 1
        # failure evidence first (an ineffective run's closure may still verify: the run itself changed nothing);
        # otherwise the first appraised closure whose window holds it judges it. Window starts never fall as closures
        # climb, so that is the first closure after the run, if its window opened before the run. An unmet or
        # unavailable closure judges nothing.
        kind, judged = severe.get(e.event_id), None
        closures, windows = judging.get(p["mission_id"], ((), ()))
        if kind is None:
            i = bisect_right(closures, at)
            judged = windows[i] if i < len(windows) and windows[i][2] < at else None
            kind = "verified" if judged is not None and judged[1] == "VERIFIED" else None
        if kind is None:
            r["unappraised"] += 1
            continue
        r[kind] += 1
        r["outcomes"].append((at, kind))  # the run's own place: runs in the order they ran, not their verdicts' order
    # A compensation is counted, not judged: the mission ended (abandoned or superseded), which does not show the run
    # failed. compensated: undone through the Gate, or the founder decided; open: neither yet.
    closed = {(e.payload.get("mission_id"), e.payload.get("action_id")): e.payload.get("status")
              for e in journal.replay("mission.compensated")}
    for e in journal.replay("mission.compensation_required"):
        p = e.payload
        r = strategy_row(p.get("mission_id"), p.get("action_id"), p.get("capability"))
        if r is None:
            continue
        r["compensation_required"] += 1
        settled = closed.get((p.get("mission_id"), p.get("action_id"))) in ("DONE", "FOUNDER_DECIDED")
        r["compensated" if settled else "compensation_open"] += 1
    for e in journal.replay("autonomy.regressed"):
        # counted against the run it names, which the fold above already counts as refuted or ineffective
        t = e.payload.get("tuple") if isinstance(e.payload.get("tuple"), dict) else {}
        r = strategy_row(e.payload.get("mission_id"), e.payload.get("action_id"), t.get("capability"))
        if r is not None:
            r["regressed"] += 1
    tuples = []
    for key in sorted(rows):
        r = rows[key]
        outcomes = sorted(r.pop("outcomes"))
        last_failure = max([at for at, kind in outcomes if kind in SEVERE], default=-1)
        judged = r["verified"] + r["refuted"] + r["ineffective"] + r["failed"]
        interventions = r["approved"] + r["rejected"]
        evidence = {**{k: v for k, v in r.items() if k != "tuple"},
                    "verified_since_last_failure": sum(1 for at, kind in outcomes
                                                       if kind == "verified" and at > last_failure),
                    "wilson_lower": round(wilson_lower(r["verified"], judged), 4),
                    "founder_interventions": interventions,
                    "interventions_per_verified_run": (round(interventions / r["verified"], 4)
                                                       if r["verified"] else None)}
        level = earned_level(evidence)
        above = LEVELS.index(level) + 1
        tuples.append({"tuple": r["tuple"], "level": level, "evidence": evidence,
                       "next_level": LEVELS[above] if above < len(LEVELS) else None,
                       "next_needs": _needs(level, evidence)})
    return {"levels": list(LEVELS), "earned_ceiling": EARNED_CEILING,
            "thresholds": {"RECOMMENDER": {"verified_since_last_failure": RECOMMENDER_MIN_VERIFIED},
                           "SUPERVISED_CANARY": {"verified_since_last_failure": CANARY_MIN_VERIFIED,
                                                 "wilson_lower": CANARY_MIN_WILSON, "z": WILSON_Z},
                           "BOUNDED_AUTONOMY": ABOVE_CEILING, "MANAGE_BY_EXCEPTION": ABOVE_CEILING},
            "grants": "none: a level is a report; every action still needs its light cone, its exact-scope approvals "
                      "and the Gate, whatever its tuple has earned",
            "tuples": tuples}


def _needs(level: str, evidence: dict) -> str:
    if level == "SHADOW":
        return f"{RECOMMENDER_MIN_VERIFIED} appraiser-verified run since the latest failure"
    if level == "RECOMMENDER":
        return (f"{CANARY_MIN_VERIFIED} appraiser-verified runs since the latest failure (has "
                f"{evidence['verified_since_last_failure']}) and a Wilson lower bound of at least {CANARY_MIN_WILSON} "
                f"(has {evidence['wilson_lower']})")
    return ABOVE_CEILING


# -- graduated 8w-8m autonomy (WO-0009, bridged with autonomy.levels A0-A8) -----------------------------------

STAGE_A_LEVEL_RANGE = {
    "SHADOW": (0, 1),                # A0 observe, A1 classify (0 external effects)
    "RECOMMENDER": (2, 4),           # A2 recommend, A3 simulate, A4 prepare
    "SUPERVISED_CANARY": (5, 5),     # A5 execute reversible low-risk actions
    "BOUNDED_AUTONOMY": (6, 7),      # A6 bounded recurring workflows, A7 temporary subordinate organs
    "MANAGE_BY_EXCEPTION": (8, 8),   # A8 steward one bounded operating domain (A9 ALWAYS reserved!)
}
_BUDGET_BAND_LABELS = tuple(label for _, label in BUDGET_BANDS) + (f"over ${BUDGET_BANDS[-1][0]:g}",)
_GRAD_REQUIRED = frozenset({
    "subject", "authorized_by", "tuple", "target_stage", "target_a_level",
    "held_out_quality_score", "quality_floor", "zero_gate_violations",
    "criteria", "independent_verifier", "missing_outcome_records",
    "founder_intervention_trend", "duration",
})
_GRAD_OPTIONAL = frozenset({"domain", "environment", "reason"})
_GRAD_ALLOWED = _GRAD_REQUIRED | _GRAD_OPTIONAL
_GRAD_TRENDS = ("declining", "flat", "rising")
_GRAD_WINDOW = 10
_GRAD_DRIFT_REMEDIATION_MIN = 5
MIN_QUALITY_FLOOR = 0.50
DEMOTION_KINDS = frozenset({"drift", "failed_run", "regression", "duration_expired", "founder_narrowing"})
EVIDENCE_DEMOTION_KINDS = frozenset({"drift", "failed_run", "regression"})
_DISALLOWED_UNICODE_CATS = frozenset(("Cf", "Cc", "Cs"))


def _is_evidence_demotion(payload: dict) -> bool:
    """True only for evidence-based demotions that require 5 new held-out grades to remediate."""
    kind = payload.get("demotion_kind")
    if isinstance(kind, str) and kind:
        return kind in EVIDENCE_DEMOTION_KINDS
    # Legacy events without demotion_kind: exclude duration expiry and non-evidence founder narrowing.
    if payload.get("withdraws_approvals") is False:
        return False
    why = str(payload.get("why") or "")
    if why.startswith("the signed duration (") or why.startswith("taken away by the founder"):
        return False
    return True


def _has_forbidden_unicode(text: str) -> bool:
    return any(unicodedata.category(ch) in _DISALLOWED_UNICODE_CATS for ch in text)


def _fold_identity(text: str) -> str:
    """Fold text for anti-self/anti-spoofing comparison: NFKD, drop Mn/Cf/Cc/Cs, then identity.text.fold."""
    decomposed = "".join(
        ch for ch in unicodedata.normalize("NFKD", text)
        if unicodedata.category(ch) not in _DISALLOWED_UNICODE_CATS and unicodedata.category(ch) != "Mn"
    )
    folded = fold(decomposed)
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", folded)
        if unicodedata.category(ch) not in _DISALLOWED_UNICODE_CATS and unicodedata.category(ch) != "Mn"
    )


def _is_uri(text: str) -> bool:
    folded = _fold_identity(text)
    return "://" in folded or "mailto:" in folded or "urn:" in folded


def stage_for_a_level(level: int) -> str:
    """Map an A0..A8 autonomy level to its 5-stage operational name; A9 is always refused."""
    if not isinstance(level, int) or isinstance(level, bool):
        raise ValueError("target_a_level must be an integer, not a bool or float")
    if level == 9:
        raise ValueError("A9 is reserved human sovereignty and may never be granted")
    if not 0 <= level <= A_MAX_GRANTABLE:
        raise ValueError(f"target_a_level must be between 0 and {A_MAX_GRANTABLE}")
    for stage, (lo, hi) in STAGE_A_LEVEL_RANGE.items():
        if lo <= level <= hi:
            return stage
    raise ValueError(f"no operational stage mapped for A{level}")


def a_level_range(stage: str) -> tuple[int, int]:
    """Return the inclusive (low, high) A-level range for one operational stage."""
    if not isinstance(stage, str) or stage not in STAGE_A_LEVEL_RANGE:
        raise ValueError(f"unknown autonomy stage {stage!r}")
    return STAGE_A_LEVEL_RANGE[stage]


def canonical_tuple(tuple_: dict) -> dict:
    """Validate and canonicalize an exact 4-tuple matching TUPLE and BUDGET_BANDS."""
    if not isinstance(tuple_, dict):
        raise ValueError("tuple must be a mapping")
    keys = set(tuple_)
    if keys != set(TUPLE):
        missing = sorted(set(TUPLE) - keys)
        extra = sorted(keys - set(TUPLE))
        raise ValueError(f"tuple keys mismatch (missing={missing}, extra={extra})")
    out = {}
    for k in TUPLE:
        v = tuple_[k]
        if not isinstance(v, str) or not v.strip():
            raise ValueError(f"tuple.{k} must be a non-empty string")
        if _has_forbidden_unicode(v):
            raise ValueError(f"tuple.{k} contains forbidden control, format or surrogate characters")
        cleaned = v.strip()
        if k in ("capability", "action_class") and ("*" in cleaned or "?" in cleaned):
            raise ValueError(f"tuple.{k} may not contain wildcards ('*' or '?')")
        out[k] = cleaned
    if out["budget_band"] not in _BUDGET_BAND_LABELS:
        raise ValueError(f"tuple.budget_band {out['budget_band']!r} is not in {_BUDGET_BAND_LABELS}")
    return out


def tuple_key(tuple_: dict) -> tuple[str, ...]:
    """Return the hashable canonical 4-tuple key."""
    c = canonical_tuple(tuple_)
    return tuple(c[k] for k in TUPLE)


def map_to_license_tuple(t: dict, *, domain: str, resource: str, environment: str,
                         budget_usd: float, duration: str) -> AutonomyTuple:
    """Deterministically bridge a 4-tuple into autonomy.levels.AutonomyTuple (9 dimensions)."""
    c = canonical_tuple(t)
    for name, value in (("domain", domain), ("resource", resource),
                        ("environment", environment), ("duration", duration)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be a non-empty string")
    if isinstance(budget_usd, bool) or not isinstance(budget_usd, (int, float)) \
            or not math.isfinite(float(budget_usd)) or float(budget_usd) < 0.0:
        raise ValueError("budget_usd must be a finite non-negative number")
    return AutonomyTuple(
        capability=c["capability"],
        domain=domain.strip(),
        action=c["action_class"],
        resource=resource.strip(),
        target=c["target_pattern"],
        consequence_class=c["action_class"],
        environment=environment.strip(),
        budget_usd=float(budget_usd),
        duration=duration.strip(),
    )


def _folded_words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", _fold_identity(text))


def _verifier_refusal(subject: str, verifier) -> str | None:
    """Same anti-self / anti-URI / anti-UNIIMENTE checks as autonomy.levels._authorizer_refusal, plus NFKD/mailto/urn."""
    if not isinstance(verifier, str) or not _folded_words(verifier):
        return "independent_verifier must be a non-empty named verifier"
    words = _folded_words(verifier)
    if "uniimente" in "".join(words):
        return "UNIIMENTE may not act as its own independent verifier"
    if _is_uri(verifier):
        return "a workload identity (URI) is not an independent verifier"
    own = _folded_words(str(subject))
    if own and ("".join(own) == "".join(words)
                or any(words[i:i + len(own)] == own for i in range(len(words) - len(own) + 1))):
        return "subject may not act as its own independent verifier"
    return None


def _unit_float(name: str, value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number in [0.0, 1.0]")
    fval = float(value)
    if not math.isfinite(fval) or not 0.0 <= fval <= 1.0:
        raise ValueError(f"{name} must be a finite number in [0.0, 1.0]")
    return fval


def _event_tuple_key(payload) -> tuple[str, ...] | None:
    if not isinstance(payload, dict) or not isinstance(payload.get("tuple"), dict):
        return None
    try:
        return tuple_key(payload["tuple"])
    except ValueError:
        return None


def organ_name(subject) -> str:
    """One spelling per organ: the signed subject ``organ:daleobanks`` and an item's ``DALEOBANKS`` are the same."""
    words = _folded_words(str(subject or ""))
    return "".join(words[1:] if len(words) > 1 and words[0] == "organ" else words)


def distinct_item_grades(journal, grades, *, not_in=()) -> list:
    """The latest grade of each distinct artifact in ``grades`` (ledger order), without the artifacts graded in
    ``not_in``. Grading one item five times is one piece of evidence, and so is one artifact queued five times."""
    digests = {e.payload.get("item_id"): e.payload.get("artifact_sha256") for e in journal.replay("grading.item")}

    def artifact(e):
        item_id = e.payload.get("item_id")
        return digests.get(item_id) or item_id

    seen, latest = {artifact(e) for e in not_in}, {}
    for e in grades:
        if artifact(e) not in seen:
            latest.pop(artifact(e), None)       # keep the order of the latest grades
            latest[artifact(e)] = e
    return list(latest.values())


def _verified_run_positions(journal, tkey: tuple[str, ...]) -> list[int]:
    """Ledger positions of appraiser-VERIFIED receipted runs for ``tkey``."""
    from greg.missions import MissionBook
    book = MissionBook(journal)
    pos = journal.positions("")
    judging = {}
    for w in sorted(_closure_windows(journal, pos).values(), key=lambda x: x[3]):
        at_closure, own = judging.setdefault(w[0], ([], []))
        at_closure.append(w[3])
        own.append(w)
    failed_runs = {f["run"].event_id for f in failures(journal)}
    verified = []
    for e in journal.replay("mission.action"):
        p = e.payload
        if p.get("status") != "DONE" or founder_reconciled(p) or not p.get("receipt"):
            continue
        if e.event_id in failed_runs:
            continue
        m = book.missions.get(p.get("mission_id"))
        if m is None:
            continue
        try:
            etk = tuple_key(tuple_of(journal, m.spec, p.get("action_id"), capability=p.get("capability")))
        except ValueError:
            continue
        if etk != tkey:
            continue
        at = pos.get(e.event_id, -1)
        closures, windows = judging.get(p["mission_id"], ((), ()))
        idx = bisect_right(closures, at)
        judged = windows[idx] if idx < len(windows) and windows[idx][2] < at else None
        if judged is not None and judged[1] == "VERIFIED":
            verified.append(at)
    return verified


def _first_by_item(events: list) -> list:
    """Deduplicate chronologically ordered grading.graded events, keeping the first grade per item_id."""
    seen: set[str] = set()
    unique = []
    for e in events:
        iid = e.payload.get("item_id")
        if not isinstance(iid, str) or iid in seen:
            continue
        seen.add(iid)
        unique.append(e)
    return unique


def _journal_graduation_blockers(journal, validated: dict) -> list[str]:
    """Check journal-backed drift, held-out quality anti-spoofing, and unresolved failure evidence."""
    from greg.grading import VERDICT_SCORES

    blockers = []
    tkey = tuple_key(validated["tuple"])
    known = engine_tuple(journal, validated["tuple"])
    if known is None:
        return [f"capability {validated['tuple']['capability']!r} is not known to this body"]
    if known != validated["tuple"]:     # refused, not corrected: the founder signed exactly this tuple
        return [f"tuple does not match what the engine derives for this capability: {known}"]
    floor = validated["quality_floor"]
    attested = validated["held_out_quality_score"]
    pos = journal.positions("")

    organ = organ_name(validated["subject"])
    last_drift_pos = max(
        (pos.get(e.event_id, -1) for e in journal.replay("grading.drift_detected")
         if _event_tuple_key(e.payload) == tkey
         and (not e.payload.get("organ") or organ_name(e.payload["organ"]) == organ)),
        default=-1,
    )
    last_demote_pos = max(
        (pos.get(e.event_id, -1) for e in journal.replay("autonomy.regressed")
         if _event_tuple_key(e.payload) == tkey
         and _is_evidence_demotion(e.payload)
         and (not e.payload.get("subject") or organ_name(e.payload["subject"]) == organ)),
        default=-1,
    )
    remediation_pos = max(last_drift_pos, last_demote_pos)

    # Only this organ's own cryptographically verified founder grades speak for positive metrics:
    # unsigned actor="founder" and device grades never count as approvals or remediation.
    verified_grades = _verified_founder_grades(journal)
    verified_rejects = _verified_reject_grades(journal)
    grades = [e for e in verified_grades
              if _event_tuple_key(e.payload) == tkey and organ_name(e.payload.get("organ")) == organ]
    reject_grades = [e for e in verified_rejects
                     if _event_tuple_key(e.payload) == tkey and organ_name(e.payload.get("organ")) == organ]
    post_reset_raw = [
        e for _, e in sorted(
            ((pos.get(e.event_id, -1), e) for e in grades if pos.get(e.event_id, -1) > remediation_pos),
            key=lambda pair: pair[0],
        )
    ]
    post_reset_rejects = [e for e in reject_grades if pos.get(e.event_id, -1) > remediation_pos]
    post_grades = list(post_reset_raw)
    post_held_out = distinct_item_grades(journal, [e for e in post_grades if e.payload.get("held_out")])

    if remediation_pos >= 0:
        # New work only: approving the rejected artifact again, or one item five times, remedies nothing.
        drift_grades = [e for e in grades if pos.get(e.event_id, -1) > remediation_pos]
        drift_held_out = distinct_item_grades(
            journal, [e for e in drift_grades if e.payload.get("held_out")],
            not_in=[e for e in verified_grades if pos.get(e.event_id, -1) <= remediation_pos])
        if len(drift_held_out) < _GRAD_DRIFT_REMEDIATION_MIN:
            blockers.append(
                f"active grading drift or demotion detected for tuple; requires at least {_GRAD_DRIFT_REMEDIATION_MIN} "
                f"clean founder-graded held-out items after drift/demotion (has {len(post_held_out)})"
            )
        elif post_reset_rejects or any(e.payload.get("verdict") == "reject" for e in post_reset_raw):
            blockers.append("unresolved reject recorded after grading drift or demotion")
        else:
            remed_mean = sum(
                VERDICT_SCORES.get(e.payload.get("verdict"), 0.0) for e in post_held_out
            ) / len(post_held_out)
            if remed_mean < floor:
                blockers.append(
                    f"post-drift held-out quality {remed_mean:.4f} is below floor {floor:.4f}"
                )

    if post_reset_rejects or any(e.payload.get("verdict") == "reject" for e in post_reset_raw):
        blockers.append("unresolved reject verdict exists for tuple since last reset")

    if post_held_out:
        recent_ho = post_held_out[-_GRAD_WINDOW:]
        measured_ho = sum(VERDICT_SCORES.get(e.payload.get("verdict"), 0.0) for e in recent_ho) / len(recent_ho)
        if measured_ho < floor:
            blockers.append(
                f"journal held-out rolling quality {measured_ho:.4f} is below floor {floor:.4f}"
            )
        if attested > measured_ho + 1e-9:
            blockers.append(
                f"attested held_out_quality_score ({attested:.4f}) exceeds journal-measured "
                f"held-out quality ({measured_ho:.4f})"
            )
    if post_grades:
        recent_all = distinct_item_grades(journal, post_grades)[-_GRAD_WINDOW:]
        measured_all = sum(
            VERDICT_SCORES.get(e.payload.get("verdict"), float(e.payload.get("quality_score", 0.0)))
            for e in recent_all
        ) / len(recent_all)
        if measured_all < floor:
            blockers.append(
                f"journal rolling quality {measured_all:.4f} is below floor {floor:.4f}"
            )

    specs = {e.payload["mission_id"]: e.payload.get("spec") or {} for e in journal.replay("mission.registered")}
    last_failure_run_pos = -1
    for failure in failures(journal):
        run = failure["run"].payload
        spec = specs.get(run.get("mission_id"), {})
        try:
            ftk = tuple_key(tuple_of(journal, spec, run.get("action_id"), capability=run.get("capability")))
        except ValueError:
            continue
        if ftk == tkey:
            last_failure_run_pos = max(last_failure_run_pos, pos.get(failure["run"].event_id, -1))
    if last_failure_run_pos >= 0:
        verified_after = [p for p in _verified_run_positions(journal, tkey) if p > last_failure_run_pos]
        if not verified_after:
            blockers.append("active failure evidence (refuted/ineffective run) exists for tuple with no verified recovery")

    return blockers


def narrowing(journal, body) -> dict | None:
    """The stage a signed AUTONOMY_GRADUATE takes away, or None when it is not a narrowing.

    A0 always is; so is any level below the one the named organ holds. The founder needs no evidence for it: only
    ``tuple`` and ``target_stage`` are read (``subject`` limits it to one organ; without it, or when that organ holds
    no stage here, A0 covers every organ on the tuple). A valid ``duration`` on a level above A0 is kept too, and the
    lowered stage ends with it or with the one it had, whichever comes first. The other graduation fields are ignored,
    whatever they say."""
    if not isinstance(body, dict) or set(body) - _GRAD_ALLOWED or body.get("target_stage") not in LEVELS:
        return None
    stage = body["target_stage"]
    level = body.get("target_a_level", STAGE_A_LEVEL_RANGE[stage][0])
    subject = body.get("subject")
    if type(level) is not int or not STAGE_A_LEVEL_RANGE[stage][0] <= level <= STAGE_A_LEVEL_RANGE[stage][1] \
            or not (subject is None or isinstance(subject, str)):
        return None
    try:
        t = canonical_tuple(body.get("tuple"))
    except ValueError:
        return None
    stages = organ_stages(journal)
    if not any(k == tuple_key(t) for _, k in stages):       # as signed when it holds a stage (its capability may be
        t = engine_tuple(journal, t) or t                   # gone since); otherwise as the engine spells it
    own = stages.get((organ_name(subject), tuple_key(t)))
    if level > 0 and (own is None or own["a_level"] <= level):
        return None
    return {"tuple": t, "target_stage": stage, "target_a_level": level,
            "subject": subject.strip() if own is not None and subject else None,
            "duration": body["duration"].strip() if level > 0 and isinstance(body.get("duration"), str)
            and _duration(body["duration"]) is not None else None}


def _journal_evidence(journal, validated: dict) -> dict:
    """What this body itself has seen behind a graduation, so an attested score is never read as a measured one."""
    tkey, organ = tuple_key(validated["tuple"]), organ_name(validated["subject"])
    held_out = [e for e in _verified_founder_grades(journal) if e.payload.get("held_out")
                and _event_tuple_key(e.payload) == tkey and organ_name(e.payload.get("organ")) == organ]
    return {"held_out_items": len(distinct_item_grades(journal, held_out)),
            "verified_runs": len(_verified_run_positions(journal, tkey))}


def validate_graduation(body: dict, *, journal=None) -> dict:
    """Validate an AUTONOMY_GRADUATE command body against A0-A8, all 10 criteria, and optional journal state.

    With a journal, a command that only takes a stage away (``narrowing``) is valid as it stands."""
    if not isinstance(body, dict):
        raise ValueError("graduation body must be a mapping")
    if journal is not None:
        narrowed = narrowing(journal, body)
        if narrowed is not None:
            return narrowed
    keys = set(body)
    missing = sorted(_GRAD_REQUIRED - keys)
    extra = sorted(keys - _GRAD_ALLOWED)
    if missing or extra:
        raise ValueError(f"graduation body keys mismatch (missing={missing}, extra={extra})")

    subject = body["subject"]
    if not isinstance(subject, str) or not subject.strip() or len(subject.strip()) > 200:
        raise ValueError("subject must be a non-empty string (<= 200 chars)")
    subject = subject.strip()

    target_stage = body["target_stage"]
    if not isinstance(target_stage, str) or target_stage not in LEVELS:
        raise ValueError(f"target_stage must be one of {LEVELS}")

    target_a_level = body["target_a_level"]
    mapped_stage = stage_for_a_level(target_a_level)
    lo, hi = STAGE_A_LEVEL_RANGE[target_stage]
    if not lo <= target_a_level <= hi:
        raise ValueError(
            f"target_a_level A{target_a_level} ({mapped_stage}) does not match target_stage {target_stage} "
            f"(allowed A{lo}..A{hi})"
        )

    auth_err = _authorizer_refusal(subject, body["authorized_by"], target_a_level)
    if auth_err is not None:
        raise ValueError(auth_err)
    if _is_uri(body["authorized_by"]):
        raise ValueError("a workload identity (URI) may not authorize graduation")
    auth_words = _folded_words(body["authorized_by"])
    if not auth_words or "uniimente" in "".join(auth_words):
        raise ValueError("UNIIMENTE may not authorize its own graduation")

    ver_err = _verifier_refusal(subject, body["independent_verifier"])
    if ver_err is not None:
        raise ValueError(ver_err)
    if ("".join(auth_words) == "".join(_folded_words(body["independent_verifier"]))
            or _verifier_refusal(body["authorized_by"], body["independent_verifier"]) is not None
            or _verifier_refusal(body["independent_verifier"], body["authorized_by"]) is not None):
        raise ValueError("independent_verifier may not be the person who authorizes the graduation")

    t = canonical_tuple(body["tuple"])
    score = _unit_float("held_out_quality_score", body["held_out_quality_score"])
    floor = _unit_float("quality_floor", body["quality_floor"])
    if floor < MIN_QUALITY_FLOOR:
        raise ValueError(f"quality_floor ({floor:.4f}) must be at least {MIN_QUALITY_FLOOR:.4f}")
    if score < floor:
        raise ValueError(f"held_out_quality_score ({score:.4f}) is below quality_floor ({floor:.4f})")

    if body["zero_gate_violations"] is not True:
        raise ValueError("zero_gate_violations must be literally True")

    criteria = body["criteria"]
    if not isinstance(criteria, dict):
        raise ValueError("criteria must be a mapping containing all 10 PROMOTION_CRITERIA")
    expected_criteria = set(A_PROMOTION_CRITERIA)
    c_keys = set(criteria)
    if c_keys != expected_criteria:
        raise ValueError(
            f"criteria keys mismatch (missing={sorted(expected_criteria - c_keys)}, "
            f"extra={sorted(c_keys - expected_criteria)})"
        )
    failing_criteria = [c for c in A_PROMOTION_CRITERIA if criteria[c] is not True]
    if failing_criteria:
        raise ValueError(f"all 10 promotion criteria must be literally True (failed: {failing_criteria})")

    missing_outcomes = body["missing_outcome_records"]
    if not isinstance(missing_outcomes, int) or isinstance(missing_outcomes, bool) or missing_outcomes != 0:
        raise ValueError("missing_outcome_records must be integer 0")

    trend = body["founder_intervention_trend"]
    if not isinstance(trend, str) or trend not in _GRAD_TRENDS:
        raise ValueError(f"founder_intervention_trend must be one of {_GRAD_TRENDS}")
    if trend == "rising":
        raise ValueError("founder_intervention_trend 'rising' blocks graduation")

    duration = body["duration"]
    if not isinstance(duration, str) or not duration.strip() or len(duration.strip()) > 120:
        raise ValueError("duration must be a non-empty bounded string (<= 120 chars)")
    duration = duration.strip()
    if _duration(duration) is None:
        raise ValueError("duration must be a number of hours, days or weeks, such as '30 days', so that it can end")

    evidence = PromotionEvidence(
        criteria={c: True for c in A_PROMOTION_CRITERIA},
        independent_verifier=body["independent_verifier"].strip(),
        founder_intervention_trend=trend,
        missing_outcome_records=missing_outcomes,
    )
    ev_failures = evidence.failures()
    if ev_failures:
        raise ValueError(f"promotion evidence failed: {ev_failures}")

    domain = body.get("domain", "")
    if not isinstance(domain, str) or len(domain) > 200:
        raise ValueError("domain must be a string (<= 200 chars)")
    environment = body.get("environment", "dry_run")
    if not isinstance(environment, str) or not environment.strip() or len(environment) > 200:
        raise ValueError("environment must be a non-empty string (<= 200 chars)")
    reason = body.get("reason", "")
    if not isinstance(reason, str) or len(reason) > 1000:
        raise ValueError("reason must be a string (<= 1000 chars)")

    validated = {
        "subject": subject,
        "authorized_by": body["authorized_by"].strip(),
        "tuple": t,
        "target_stage": target_stage,
        "target_a_level": target_a_level,
        "held_out_quality_score": score,
        "quality_floor": floor,
        "zero_gate_violations": True,
        "criteria": {c: True for c in A_PROMOTION_CRITERIA},
        "independent_verifier": body["independent_verifier"].strip(),
        "missing_outcome_records": 0,
        "founder_intervention_trend": trend,
        "duration": duration,
        "domain": domain.strip(),
        "environment": environment.strip(),
        "reason": reason.strip(),
    }
    if journal is not None:
        blockers = _journal_graduation_blockers(journal, validated)
        if blockers:
            raise ValueError("; ".join(blockers))
    return validated


def apply_graduation(journal, body: dict, command_digest: str, *, envelope: dict, now, book=None) -> dict:
    """Validate and record a founder-signed AUTONOMY_GRADUATE event without bypassing the Consequence Gate."""
    if not isinstance(command_digest, str) or not command_digest.strip():
        raise ValueError("command_digest is required")
    if not isinstance(envelope, dict):
        raise ValueError("signed envelope is required")
    founder_key_id = envelope.get("founder_key_id")
    nonce = envelope.get("nonce")
    if not isinstance(founder_key_id, str) or not founder_key_id.strip():
        raise ValueError("signed envelope must include founder_key_id")
    if not isinstance(nonce, str) or len(nonce) < 16:
        raise ValueError("signed envelope must include a nonce of at least 16 characters")

    retained = journal.retained("autonomy.graduated", command_digest)
    if retained is not None:
        return retained.payload

    # Taking a stage away: recorded as a demotion, with its withdrawals. Applied again after a crash, the retained
    # one is finished (the stage it lowered no longer shows that the command was a narrowing).
    key = ["founder", command_digest]
    prior = journal.retained("autonomy.regressed", key)
    narrowed = prior.payload if prior is not None else narrowing(journal, body)
    if narrowed is not None:
        said = body.get("reason") if isinstance(body.get("reason"), str) else ""
        return demote_tuple(
            journal, narrowed["tuple"], reason="taken away by the founder" + (f": {said.strip()}" if said.strip() else ""),
            evidence={"command_digest": command_digest, "founder_key_id": founder_key_id.strip(), "nonce": nonce},
            now=now, book=book, target_stage=narrowed["target_stage"], target_a_level=narrowed["target_a_level"],
            subject=narrowed.get("subject"), key=key, duration=narrowed.get("duration"),
            demotion_kind="founder_narrowing")

    validated = validate_graduation(body, journal=journal)
    tkey = tuple_key(validated["tuple"])
    organ = organ_name(validated["subject"])
    bad_events = [
        e for ev_kind in ("autonomy.regressed", "grading.drift_detected")
        for e in journal.replay(ev_kind)
        if _event_tuple_key(e.payload) == tkey
        and (
            (ev_kind == "grading.drift_detected"
             and (not (e.payload.get("subject") or e.payload.get("organ"))
                  or organ_name(e.payload.get("subject") or e.payload["organ"]) == organ))
            or (ev_kind == "autonomy.regressed"
                and (not e.payload.get("subject") or organ_name(e.payload["subject"]) == organ))
        )
    ]
    if bad_events:
        from greg.founder import instant
        issued_raw = envelope.get("issued_at")
        if not isinstance(issued_raw, str) or not issued_raw.strip():
            raise ValueError("graduation envelope must include issued_at when prior demotion or drift exists")
        try:
            issued_dt = instant(issued_raw)
            latest_bad_dt = max(instant(e.payload["at"]) for e in bad_events)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"unreadable timestamp comparing graduation envelope against demotion/drift: {exc}") from exc
        if issued_dt < latest_bad_dt:
            raise ValueError("graduation envelope predates latest demotion or drift event")

    record = {
        "command_digest": command_digest,
        "envelope_sha256": sha256_json(envelope),
        "founder_key_id": founder_key_id.strip(),
        "nonce": nonce,
        "subject": validated["subject"],
        "authorized_by": validated["authorized_by"],
        "tuple": validated["tuple"],
        "stage": validated["target_stage"],
        "a_level": validated["target_a_level"],
        "a_level_name": A_LEVELS[validated["target_a_level"]],
        "quality_score": validated["held_out_quality_score"],
        "quality_floor": validated["quality_floor"],
        "zero_gate_violations": True,
        "criteria": validated["criteria"],
        "independent_verifier": validated["independent_verifier"],
        "missing_outcome_records": 0,
        "founder_intervention_trend": validated["founder_intervention_trend"],
        "duration": validated["duration"],
        "domain": validated["domain"],
        "environment": validated["environment"],
        "reason": validated["reason"],
        "journal_evidence": _journal_evidence(journal, validated),
        "gate_bypass": False,
        "at": iso(now),
    }
    return journal.record("autonomy.graduated", record, key=command_digest).payload


_APPROVE_WITH_EDITS_PREFIX = "approve_with_edits: "
_FOUNDER_CMD_CACHE: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def _accepted_founder_commands(
    journal,
    *,
    kinds: tuple[str, ...] = ("AUTONOMY_GRADUATE",),
    allow_devices: bool = False,
) -> dict[str, dict]:
    """Return digest -> verified command.accepted payload for signed envelopes of ``kinds``.

    Root/rotated founder keys are always verified. When ``allow_devices`` is True, active
    delegated device keys (from verified founder-signed ``DEVICE_ENROLL``, not revoked,
    not expired, and respecting ``signed_not_before`` on re-delegation) are also accepted
    for kinds permitted by both ``DEVICE_KINDS`` and their delegation grant.
    """
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from greg.founder import (
        CLOCK_SKEW,
        DEVICE_KINDS,
        MAX_TTL,
        instant,
        key_id,
        signed_before_delegation,
        signing_bytes,
        spent_nonce,
        validate_device_grant,
    )

    allowed_kinds = frozenset(kinds)
    device_flag = bool(allow_devices)
    bucket_key = (allowed_kinds, device_flag)
    enrolled_raw = journal.replay("founder.enrolled")
    if not enrolled_raw:
        return {}
    accepted_raw = journal.replay("command.accepted")
    rejected_raw = journal.replay("command.rejected")
    dev_enrolled_raw = journal.replay("device.enrolled")
    dev_revoked_raw = journal.replay("device.revoked")
    restored_raw = journal.replay("body.restored")

    cache_key = None
    event_hash_fn = getattr(journal, "event_hash", None)
    if callable(event_hash_fn):
        def _sig(evs):
            return (len(evs), evs[-1].event_id, event_hash_fn(evs[-1].event_id)) if evs else (0, "", "")
        try:
            cache_key = (
                allowed_kinds,
                device_flag,
                _sig(enrolled_raw),
                _sig(accepted_raw),
                _sig(rejected_raw),
                _sig(dev_enrolled_raw),
                _sig(dev_revoked_raw),
                _sig(restored_raw),
            )
        except Exception:
            cache_key = None
    if cache_key is not None:
        try:
            cached = _FOUNDER_CMD_CACHE.get(journal, {}).get(bucket_key)
            if cached is not None and cached[0] == cache_key:
                return dict(cached[1])
        except TypeError:
            cache_key = None

    pos = journal.positions("")
    enrolled = sorted(
        ((pos.get(e.event_id, -1), e) for e in enrolled_raw),
        key=lambda pair: pair[0],
    )
    root_payload = enrolled[0][1].payload
    root_kid = root_payload.get("key_id")
    root_pub = root_payload.get("public_key")
    body_id = str(root_payload.get("body_id") or "")
    if not (isinstance(root_kid, str) and root_kid and isinstance(root_pub, str) and root_pub and body_id):
        return {}
    founders: dict[str, str] = {root_kid: root_pub}
    devices: dict[str, dict] = {}
    revoked_devices: set[str] = set()
    ever_devices: set[str] = set()
    enrolled_at: dict[tuple[str, str], object] = {}
    restored_at = None
    restored_unreadable = False
    seen_nonces: set[str] = set()
    accepted: dict[str, dict] = {}

    stream = sorted(
        [
            (pos.get(e.event_id, -1), e)
            for e in (*accepted_raw, *rejected_raw, *dev_enrolled_raw, *dev_revoked_raw, *restored_raw)
        ],
        key=lambda pair: pair[0],
    )
    for _, e in stream:
        p = e.payload
        if not isinstance(p, dict):
            continue
        if e.type == "greg.command.rejected":
            rej_nonce = spent_nonce(e.type, p)
            if rej_nonce is not None:
                seen_nonces.add(rej_nonce)
            continue
        if e.type == "greg.device.revoked":
            rkid = p.get("device_key_id")
            if isinstance(rkid, str) and rkid:
                revoked_devices.add(rkid)
                ever_devices.add(rkid)
                devices.pop(rkid, None)
            continue
        if e.type == "greg.device.enrolled":
            ekid = p.get("device_key_id")
            edig = p.get("command_digest")
            if isinstance(ekid, str) and ekid:
                ever_devices.add(ekid)
                if isinstance(edig, str) and edig:
                    enrolled_at[(ekid, edig)] = p.get("at")
            continue
        if e.type == "greg.body.restored":
            try:
                restored_at = instant(p["restored_at"])
                restored_unreadable = False
            except (KeyError, TypeError, ValueError):
                restored_at = None
                restored_unreadable = True
            continue
        if e.type != "greg.command.accepted":
            continue
        digest = p.get("digest")
        if not isinstance(digest, str) or not digest:
            continue
        if e.event_id != fact_id("command.accepted", digest):
            continue
        env = p.get("envelope")
        if not isinstance(env, dict):
            continue
        ckind = p.get("kind")
        if env.get("kind") != ckind or sha256_json(env) != digest:
            continue
        if env.get("body_id") != body_id:
            continue
        nonce = p.get("nonce")
        if not isinstance(nonce, str) or len(nonce) < 16 or nonce != env.get("nonce"):
            continue
        kid = env.get("founder_key_id")
        if kid != p.get("founder_key_id") or not isinstance(kid, str):
            continue
        try:
            issued = instant(env["issued_at"])
            expires = instant(env["expires_at"])
            accepted_at = instant(p["accepted_at"])
        except (ValueError, KeyError, TypeError):
            continue
        if kid in founders:
            pub_hex = founders[kid]
            principal = "founder"
        elif device_flag and kid in devices:
            grant = devices[kid]
            if ckind not in DEVICE_KINDS or ckind not in grant["kinds"]:
                continue
            try:
                if not accepted_at < instant(grant["expires_at"]):
                    continue
            except (KeyError, TypeError, ValueError):
                continue
            if signed_before_delegation(grant, issued):
                continue
            pub_hex = grant["public_key"]
            principal = "device:" + grant["label"]
        else:
            continue
        try:
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex)).verify(
                bytes.fromhex(env["signature"]), signing_bytes(env)
            )
        except (InvalidSignature, ValueError, KeyError, TypeError):
            continue
        if expires <= issued or expires - issued > MAX_TTL:
            continue
        if not (issued - CLOCK_SKEW <= accepted_at < expires):
            continue
        if restored_unreadable or (restored_at is not None and issued < restored_at):
            continue
        if nonce in seen_nonces:
            continue
        seen_nonces.add(nonce)
        if p.get("signer") != principal:
            continue
        env_body = env.get("body")
        if ckind == "ROTATE_FOUNDER_KEY" and principal == "founder":
            if isinstance(env_body, dict) and isinstance(env_body.get("new_public_key"), str):
                try:
                    new_pub = env_body["new_public_key"]
                    new_kid = key_id(new_pub)
                    if new_kid not in ever_devices:
                        founders = {new_kid: new_pub}
                except ValueError:
                    pass
            continue
        if ckind == "DEVICE_ENROLL" and principal == "founder":
            if isinstance(env_body, dict):
                try:
                    grant = validate_device_grant(env_body, now=accepted_at)
                except (ValueError, KeyError, TypeError):
                    continue
                dkid = grant["device_key_id"]
                if dkid in founders or dkid in devices:
                    continue
                if dkid in revoked_devices:
                    stated = []
                    for candidate in (p.get("accepted_at"), enrolled_at.get((dkid, digest))):
                        try:
                            if isinstance(candidate, str):
                                instant(candidate)
                                stated.append(candidate)
                        except ValueError:
                            continue
                    grant["signed_not_before"] = max(stated, key=instant) if stated else None
                devices[dkid] = grant
                ever_devices.add(dkid)
            continue
        if ckind == "DEVICE_REVOKE" and principal == "founder":
            if isinstance(env_body, dict) and isinstance(env_body.get("device_key_id"), str):
                rkid = env_body["device_key_id"]
                if rkid:
                    revoked_devices.add(rkid)
                    ever_devices.add(rkid)
                    devices.pop(rkid, None)
            continue
        if ckind not in allowed_kinds:
            continue
        accepted[digest] = p
    if cache_key is not None:
        try:
            bucket = _FOUNDER_CMD_CACHE.setdefault(journal, {})
            bucket[bucket_key] = (cache_key, dict(accepted))
        except TypeError:
            pass
    return accepted


def _accepted_graduation_commands(journal) -> dict[str, dict]:
    """Return digest -> verified command.accepted payload for founder AUTONOMY_GRADUATE envelopes."""
    return _accepted_founder_commands(journal, kinds=("AUTONOMY_GRADUATE",), allow_devices=False)


def _graded_matches_item_and_verdict(p: dict, item_payload: dict, expected_verdict: str) -> bool:
    if item_payload.get("item_id") != p.get("item_id"):
        return False
    item_tk = _event_tuple_key(item_payload)
    if item_tk is None or item_tk != _event_tuple_key(p):
        return False
    if organ_name(item_payload.get("organ")) != organ_name(p.get("organ")):
        return False
    if bool(item_payload.get("held_out")) != bool(p.get("held_out")):
        return False
    return p.get("verdict") == expected_verdict


def _verified_founder_grades(journal, *, accepted_critiques: dict[str, dict] | None = None) -> list:
    """Return grading.graded events backed by an accepted founder-signed CRITIQUE command.

    Matches against the full accepted CRITIQUE map because Body.apply() can commit
    grading.graded before or after command.accepted for the same digest.
    """
    critiques = (
        _accepted_founder_commands(journal, kinds=("CRITIQUE",), allow_devices=False)
        if accepted_critiques is None
        else accepted_critiques
    )
    if not critiques:
        return []
    items_by_eid = {e.event_id: e.payload for e in journal.replay("grading.item")}
    verified = []
    for e in journal.replay("grading.graded"):
        p = e.payload
        if p.get("actor") != "founder":
            continue
        cmd_digest = p.get("command_digest")
        if not isinstance(cmd_digest, str) or not cmd_digest:
            continue
        if e.event_id != fact_id("grading.graded", cmd_digest):
            continue
        acc = critiques.get(cmd_digest)
        if acc is None or acc.get("signer") != "founder":
            continue
        acc_env = acc.get("envelope")
        env_body = acc_env.get("body") if isinstance(acc_env, dict) else None
        if not isinstance(env_body, dict):
            continue
        target_eid = env_body.get("target_event_id")
        if not isinstance(target_eid, str) or target_eid not in items_by_eid:
            continue
        raw_verdict = env_body.get("verdict")
        if raw_verdict == "accept":
            mapped = "approve"
        elif raw_verdict == "reject":
            mapped = "reject"
        elif raw_verdict == "note":
            raw_text = env_body.get("text")
            if not isinstance(raw_text, str) or not raw_text.startswith(_APPROVE_WITH_EDITS_PREFIX):
                continue
            mapped = "approve_with_edits"
        else:
            continue
        if not _graded_matches_item_and_verdict(p, items_by_eid[target_eid], mapped):
            continue
        verified.append(e)
    return verified


def _is_valid_legacy_critique_event(journal, crit_event, items_by_eid: dict) -> bool:
    """True for a pre-upgrade interrupted critique.recorded reject with matching id and target hash."""
    cp = crit_event.payload
    if not isinstance(cp, dict):
        return False
    cmd_digest = cp.get("command_digest")
    if not (isinstance(cmd_digest, str) and cmd_digest.startswith("sha256:") and len(cmd_digest) == 71):
        return False
    if crit_event.event_id != fact_id("critique.recorded", "crit-" + cmd_digest[7:31]):
        return False
    if cp.get("target_type") != "greg.grading.item" or cp.get("verdict") != "reject":
        return False
    signer = cp.get("signer") or "founder"
    if not isinstance(signer, str) or not (signer == "founder" or signer.startswith("device:")):
        return False
    target_eid = cp.get("target_event_id")
    if not isinstance(target_eid, str) or target_eid not in items_by_eid:
        return False
    event_hash_fn = getattr(journal, "event_hash", None)
    if not callable(event_hash_fn):
        return False
    return cp.get("target_event_hash") == event_hash_fn(target_eid)


def _verified_reject_grades(journal, *, accepted_critiques: dict[str, dict] | None = None) -> list:
    """Return reject grading.graded events authorized to lower stages and revoke approvals.

    Accepts rejects backed by:
    1. Any verified enrolled signer (root/rotated founder key OR active delegated ``device:*``
       key permitted to sign ``CRITIQUE``), OR
    2. A pre-upgrade interrupted ``critique.recorded`` reject that has NO ``command.accepted``
       or ``command.rejected`` record anywhere in the ledger (matching legacy ``08135898``
       crash points before ``command.accepted`` was persisted).

    Rejects can only lower autonomy and withdraw approvals; they never count toward positive
    quality metrics, floor calibration, critic agreement, or drift remediation.
    """
    critiques = (
        _accepted_founder_commands(journal, kinds=("CRITIQUE",), allow_devices=True)
        if accepted_critiques is None
        else accepted_critiques
    )
    items_by_eid = {e.event_id: e.payload for e in journal.replay("grading.item")}
    raw_cmd_digests = {
        e.payload.get("digest")
        for kind in ("command.accepted", "command.rejected")
        for e in journal.replay(kind)
        if isinstance(e.payload, dict) and isinstance(e.payload.get("digest"), str)
    }
    legacy_rejects = {}
    for ce in journal.replay("critique.recorded"):
        cp = ce.payload
        if not isinstance(cp, dict):
            continue
        cd = cp.get("command_digest")
        if cd in critiques or cd in raw_cmd_digests:
            continue
        if _is_valid_legacy_critique_event(journal, ce, items_by_eid):
            legacy_rejects[cd] = cp

    if not critiques and not legacy_rejects:
        return []

    verified = []
    for e in journal.replay("grading.graded"):
        p = e.payload
        if not isinstance(p, dict) or p.get("verdict") != "reject":
            continue
        cmd_digest = p.get("command_digest")
        if not isinstance(cmd_digest, str) or not cmd_digest:
            continue
        if e.event_id != fact_id("grading.graded", cmd_digest):
            continue
        acc = critiques.get(cmd_digest)
        if acc is not None:
            signer = acc.get("signer")
            if not isinstance(signer, str) or not (signer == "founder" or signer.startswith("device:")):
                continue
            if p.get("actor") != signer:
                continue
            acc_env = acc.get("envelope")
            env_body = acc_env.get("body") if isinstance(acc_env, dict) else None
            if not isinstance(env_body, dict) or env_body.get("verdict") != "reject":
                continue
            target_eid = env_body.get("target_event_id")
        elif cmd_digest in legacy_rejects:
            cp = legacy_rejects[cmd_digest]
            signer = cp.get("signer") or "founder"
            if p.get("actor") != signer:
                continue
            target_eid = cp.get("target_event_id")
        else:
            continue
        if not isinstance(target_eid, str) or target_eid not in items_by_eid:
            continue
        if not _graded_matches_item_and_verdict(p, items_by_eid[target_eid], "reject"):
            continue
        verified.append(e)
    return verified


def effective_graduations(journal) -> dict[tuple[str, ...], dict]:
    """The stage of each tuple: the lowest one any organ holds on it (``organ_stages`` has them one by one)."""
    lowest: dict[tuple[str, ...], dict] = {}
    for (_, tkey), entry in organ_stages(journal).items():
        if tkey not in lowest or entry["a_level"] < lowest[tkey]["a_level"]:
            lowest[tkey] = entry
    return lowest


def organ_stages(journal, *, accepted_cmds: dict[str, dict] | None = None) -> dict[tuple[str, tuple[str, ...]], dict]:
    """(organ, tuple key) -> its stage: a chronological, read-only fold of verified graduations and demotions.

    A graduation raises only the organ it names. A demotion or drift lowers every organ on the tuple unless it names
    one: the organ on a graded item is the submitter's word, and a wrong name must not shield the real one."""
    pos = journal.positions("")
    verified_cmds = _accepted_graduation_commands(journal) if accepted_cmds is None else accepted_cmds
    stream = []
    for ev_kind in ("autonomy.graduated", "autonomy.regressed", "grading.drift_detected", "body.restored"):
        for e in journal.replay(ev_kind):
            stream.append((pos.get(e.event_id, -1), ev_kind, e))
    stream.sort(key=lambda item: item[0])

    active: dict[tuple[str, tuple[str, ...]], dict] = {}
    for _, ev_kind, e in stream:
        p = e.payload
        if ev_kind == "body.restored":
            # The original may have been demoted after the recovery point, and this body cannot know: no stage
            # outlives a restore, like the approvals greg/recovery.py withdraws. The founder signs it again.
            for k, entry in active.items():
                active[k] = {**entry, "stage": "SHADOW", "a_level": 0, "a_level_name": A_LEVELS[0],
                             "status": "restored", "at": p.get("restored_at"),
                             "demoted_reason": "restored from a backup: sign the graduation again if it still holds"}
            continue
        tkey = _event_tuple_key(p)
        if tkey is None:
            continue
        t_dict = dict(zip(TUPLE, tkey))
        if ev_kind == "autonomy.graduated":
            cmd_digest = p.get("command_digest")
            env_sha = p.get("envelope_sha256")
            fkid = p.get("founder_key_id")
            nonce = p.get("nonce")
            stage = p.get("stage")
            level = p.get("a_level")
            if not (isinstance(cmd_digest, str) and cmd_digest
                    and isinstance(env_sha, str) and env_sha
                    and isinstance(fkid, str) and fkid
                    and isinstance(nonce, str) and len(nonce) >= 16):
                continue
            if not isinstance(stage, str) or stage not in STAGE_A_LEVEL_RANGE:
                continue
            if not isinstance(level, int) or isinstance(level, bool) or not 0 <= level <= A_MAX_GRANTABLE:
                continue
            lo, hi = STAGE_A_LEVEL_RANGE[stage]
            if not lo <= level <= hi:
                continue
            if e.event_id != fact_id("autonomy.graduated", cmd_digest):
                continue
            acc = verified_cmds.get(cmd_digest)
            if acc is None:
                continue
            if acc.get("signer") != "founder" or acc.get("nonce") != nonce or acc.get("founder_key_id") != fkid:
                continue
            acc_env = acc.get("envelope")
            if not isinstance(acc_env, dict) or sha256_json(acc_env) != env_sha:
                continue
            env_body = acc_env.get("body")
            if not isinstance(env_body, dict):
                continue
            if (_event_tuple_key(env_body) != tkey
                    or env_body.get("target_stage") != stage
                    or env_body.get("target_a_level") != level):
                continue
            env_subject = env_body.get("subject")
            env_duration = env_body.get("duration")
            if (not isinstance(env_subject, str) or not env_subject.strip()
                    or not isinstance(env_duration, str) or not env_duration.strip()):
                continue
            signed_subject = env_subject.strip()
            signed_duration = env_duration.strip()
            if p.get("subject") != signed_subject or p.get("duration") != signed_duration:
                continue
            active.pop(("", tkey), None)        # a demotion from before any organ held a stage here
            active[(organ_name(signed_subject), tkey)] = {
                "tuple": t_dict,
                "stage": stage,
                "a_level": level,
                "a_level_name": A_LEVELS[level],
                "quality_score": env_body.get("held_out_quality_score"),
                "quality_floor": env_body.get("quality_floor"),
                "command_digest": cmd_digest,
                "envelope_sha256": env_sha,
                "founder_key_id": fkid,
                "nonce": nonce,
                "subject": signed_subject,
                "authorized_by": env_body.get("authorized_by"),
                "independent_verifier": env_body.get("independent_verifier"),
                "duration": signed_duration,
                "environment": env_body.get("environment", "dry_run"),
                "journal_evidence": p.get("journal_evidence"),
                "gate_bypass": False,
                "status": "graduated",
                "demoted_reason": None,
                "at": p.get("at"),
                "granted_at": p.get("at"),
            }
        elif ev_kind == "autonomy.regressed":
            stage = p.get("target_stage")
            if not isinstance(stage, str) or stage not in STAGE_A_LEVEL_RANGE:
                stage = "SHADOW"
            lo, hi = STAGE_A_LEVEL_RANGE[stage]
            level = p.get("target_a_level")
            if not isinstance(level, int) or isinstance(level, bool) or not lo <= level <= hi:
                level = lo
            named = [k for k in active if k[1] == tkey
                     and (not p.get("subject") or k[0] == organ_name(p["subject"]))]
            fallback_org = organ_name(p["subject"]) if p.get("subject") else ""
            for k in named or [(fallback_org, tkey)]:
                # never up: a demotion to a stage above the one held (or above none at all) changes no stage
                prev = active.get(k) or {"tuple": t_dict, "gate_bypass": False, "stage": "SHADOW", "a_level": 0}
                held = (prev["stage"], prev["a_level"]) if prev["a_level"] <= level else (stage, level)
                active[k] = {
                    **prev,
                    "stage": held[0],
                    "a_level": held[1],
                    "a_level_name": A_LEVELS[held[1]],
                    "status": "regressed",
                    "demoted_reason": p.get("why"),
                    "at": p.get("at"),
                    **_sooner_end(prev, p),
                }
        elif ev_kind == "grading.drift_detected":
            drift_org = p.get("subject") or p.get("organ")
            for k in [k for k in active if k[1] == tkey and (not drift_org or k[0] == organ_name(drift_org))]:
                active[k] = {
                    **active[k],
                    "stage": "SHADOW",
                    "a_level": 0,
                    "a_level_name": A_LEVELS[0],
                    "status": "drifted",
                    "demoted_reason": p.get("reason"),
                    "at": p.get("at"),
                }
    return active


def demote_tuple(journal, tuple_: dict, *, reason: str, evidence: dict, now,
                 book=None, target_stage: str = "SHADOW", key=None, target_a_level: int | None = None,
                 subject: str | None = None, withdraws_approvals: bool = True, duration: str | None = None,
                 demotion_kind: str = "regression") -> dict:
    """Immediately record a tuple demotion and withdraw matching standing unpaid approvals when book is passed.

    ``subject`` limits it to one organ's stage; without it every organ on the tuple is demoted.
    ``duration`` ends the lowered stage sooner than the graduation would; it never extends one.
    ``demotion_kind`` distinguishes evidence-based demotions (``drift``, ``failed_run``, ``regression``)
    from non-evidence changes (``duration_expired``, ``founder_narrowing``)."""
    if demotion_kind not in DEMOTION_KINDS:
        raise ValueError(f"demotion_kind must be one of {sorted(DEMOTION_KINDS)}")
    t = canonical_tuple(tuple_)
    tkey = tuple_key(t)
    if not isinstance(target_stage, str) or target_stage not in STAGE_A_LEVEL_RANGE:
        raise ValueError(f"target_stage must be one of {tuple(STAGE_A_LEVEL_RANGE)}")
    lo, hi = STAGE_A_LEVEL_RANGE[target_stage]
    if target_a_level is None:
        resolved_level = lo
    else:
        if not isinstance(target_a_level, int) or isinstance(target_a_level, bool) or not lo <= target_a_level <= hi:
            raise ValueError(f"target_a_level must be an integer in A{lo}..A{hi} for stage {target_stage}")
        resolved_level = target_a_level
    target_a_level = resolved_level
    prev = organ_stages(journal).get((organ_name(subject), tkey)) if subject else effective_graduations(journal).get(tkey)
    if prev is None:
        if target_stage != "SHADOW" or target_a_level > 0:
            raise ValueError("cannot escalate an ungraduated tuple via demote_tuple")
    elif (LEVELS.index(target_stage), target_a_level) > (LEVELS.index(prev["stage"]), prev["a_level"]):
        raise ValueError(
            f"cannot escalate tuple from {prev['stage']}/A{prev['a_level']} to {target_stage}/A{target_a_level}"
        )
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("demotion reason must be a non-empty string")
    if not isinstance(evidence, dict):
        raise ValueError("demotion evidence must be a mapping")
    if book is not None:
        regress(journal, book, now)
    reg_key = key if key is not None else ["demote", list(tkey), target_stage, resolved_level, sha256_json(evidence), iso(now)]
    regression = journal.retained("autonomy.regressed", reg_key) or journal.record("autonomy.regressed", {
        "tuple": t,
        "target_stage": target_stage,
        "target_a_level": target_a_level,
        "demotion_kind": demotion_kind,
        **({"subject": subject} if subject else {}),
        **({"duration": duration} if duration else {}),
        **({} if withdraws_approvals else {"withdraws_approvals": False}),
        "evidence": evidence,
        "why": reason.strip()[:400],
        "at": iso(now),
    }, key=reg_key)
    withdrawn = finish_withdrawals(journal, book)
    return {**regression.payload, "withdrawn_requests": withdrawn}


def _duration(text) -> timedelta | None:
    """``30 days``, ``12 hours``, ``2 weeks``; None for anything else."""
    m = re.fullmatch(r"([1-9][0-9]{0,4}) ?(hour|day|week)s?", str(text or "").strip().lower())
    return timedelta(**{m[2] + "s": int(m[1])}) if m else None


def _sooner_end(entry: dict, demotion: dict) -> dict:
    """The duration a demotion signs for the stage it leaves, when that ends before the stage would have anyway."""
    lasts, held = _duration(demotion.get("duration")), _duration(entry.get("duration"))
    if lasts is None or not entry.get("granted_at"):
        return {}
    if held is not None and instant(entry["granted_at"]) + held <= instant(demotion["at"]) + lasts:
        return {}
    return {"duration": demotion["duration"], "granted_at": demotion["at"]}


def lower_unearned(journal, now, book=None, *, accepted_cmds: dict[str, dict] | None = None) -> None:
    """Demote every stage that the tuple's own later failures refute, or whose signed duration has ended.

    Failures count from the graduation on: ``_journal_graduation_blockers`` judged the earlier ones. A run names no
    organ, so its failure demotes the tuple for all of them. An ended duration withdraws no approval: the founder's
    approvals are separate decisions, and nothing went wrong."""
    held = {k: e for k, e in organ_stages(journal, accepted_cmds=accepted_cmds).items() if e["stage"] != "SHADOW"}
    if not held:
        return
    pos = journal.positions("")
    granted = {k: pos.get(fact_id("autonomy.graduated", e["command_digest"]), -1) for k, e in held.items()}
    specs = {e.payload["mission_id"]: e.payload.get("spec") or {} for e in journal.replay("mission.registered")}
    refuted = {}                        # tuple key -> the latest failure after a stage on it was granted
    for failure in failures(journal):
        run = failure["run"].payload
        tkey = tuple_key(tuple_of(journal, specs.get(run["mission_id"], {}), run["action_id"],
                                  capability=run.get("capability")))
        if any(k[1] == tkey and failure["at"] > at for k, at in granted.items()):
            refuted[tkey] = failure
    for tkey, failure in refuted.items():
        demote_tuple(journal, dict(zip(TUPLE, tkey)), reason=f"a run of this tuple failed: {failure['why']}",
                     evidence={"kind": failure["kind"], "event_id": failure["evidence"],
                               "run": failure["run"].event_id},
                     now=now, book=book, key=["failed", list(tkey), failure["evidence"], failure["run"].event_id],
                     demotion_kind="failed_run")
    for (organ, tkey), entry in held.items():
        lasts = _duration(entry.get("duration"))
        if tkey not in refuted and lasts is not None and now >= instant(entry["granted_at"]) + lasts:
            demote_tuple(journal, entry["tuple"], reason=f"the signed duration ({entry['duration']}) ended",
                         evidence={"command_digest": entry["command_digest"]}, now=now, subject=entry["subject"],
                         withdraws_approvals=False, key=["ended", organ, list(tkey), entry["command_digest"]],
                         demotion_kind="duration_expired")


def standing_approvals(journal, book) -> list[tuple[str, tuple[str, ...], dict, object]]:
    """(request id, tuple key, answer, mission) of each unspent approval that stands on a live mission, in id order."""
    if book is None:
        return []
    book.rebuild()
    standing = []
    for rid, request in sorted(book.requests.items()):
        answer = book.answers.get(rid) or {}
        if request.get("kind") != "APPROVAL" or answer.get("answer") != "approve":
            continue
        if rid in book.withdrawn or rid in book.consumed:
            continue
        m = book.missions.get(request.get("mission_id"))
        if m is None or m.status in TERMINAL or request.get("scope_digest") not in m.approved_scopes:
            continue
        asked = request.get("authority_requested") if isinstance(request.get("authority_requested"), dict) else {}
        if not asked.get("capability"):
            continue
        standing.append((rid, (
            asked["capability"], asked.get("consequence_class") or _consequence_class(journal, asked["capability"]),
            target_pattern(asked.get("target")), budget_band(asked.get("cost_usd"))), answer, m))
    return standing


def finish_withdrawals(journal, book) -> list[str]:
    """Withdraw every standing unpaid approval that a recorded tuple demotion took down; returns their request ids.

    Derived from the demotions on the ledger alone, so a body that stopped between a demotion and its withdrawals
    finishes them on its next tick. An approval the founder gave after the demotion stands."""
    if book is None:
        return []
    pos = journal.positions("")
    demoted = {}                        # tuple key -> its latest demotion
    for e in journal.replay("autonomy.regressed"):
        tkey = _event_tuple_key(e.payload)
        # a tuple demotion, not ``regress``'s one approval
        if tkey is not None and e.payload.get("target_stage") and e.payload.get("withdraws_approvals", True):
            demoted[tkey] = e
    if not demoted:
        return []
    withdrawn = []
    for rid, tkey, answer, m in standing_approvals(journal, book):
        regression = demoted.get(tkey)
        if regression is None:
            continue
        accepted = pos.get(fact_id("command.accepted", answer.get("command_digest")), -1)
        if accepted > pos.get(regression.event_id, -1):
            continue
        held = regression.payload
        journal.record("decision.withdrawn", {
            "request_id": rid,
            "mission_id": m.mission_id,
            "why": (f"tuple demoted to {held['target_stage']}: {held.get('why')}; the approval no longer stands, "
                    "and GREG asks again before running it")[:400],
            "regression": regression.event_id,
            "at": held.get("at"),
            "voids_approval": True
        }, key=[rid, "withdrawn", "demoted", regression.event_id])
        withdrawn.append(rid)
    if withdrawn:
        book.rebuild()
    return withdrawn


def graduation_report(journal) -> dict:
    """Read-only view of signed graduations and effective tuple stages alongside the A0-A8 ladder."""
    stages = organ_stages(journal)
    return {
        "stage_a_level_range": {k: list(v) for k, v in STAGE_A_LEVEL_RANGE.items()},
        "max_grantable_a_level": A_MAX_GRANTABLE,
        "reserved_a_level": 9,
        "promotion_criteria": list(A_PROMOTION_CRITERIA),
        "severe_failures": list(A_SEVERE_FAILURES),
        "effective": [stages[k] for k in sorted(stages)],
        "history": [e.payload for e in journal.replay("autonomy.graduated")],
        "gate_bypass": False,
        "grants": "none: a stage is a label; it changes nothing the Consequence Gate allows, and connecting the two "
                  "is a founder decision",
    }
