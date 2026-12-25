"""P4: GREG learns which formal engine to lead with, from its own settled outcomes.

The cortex router (``cortex/routing.py``) already accepts a competence memory that may
reorder *eligible* formal engines and nothing else (``cortex.memory.CompetenceLedger``).
This module is the one projection that feeds that memory on GREG's canonical path:

    signed mission -> Gate receipt (cognition.solve or a pinned cortex organ)
      -> lead engine of the receipt's formal plan (the only engine ``route.selected`` names)
      -> outcome of that signed claim, once per claim (retries do not multiply it):
           answered and the separate-process appraisal is VERIFIED
               -> verified_success, or observed_failure if the signed check failed
               (``settlement.measured_outcomes``, unchanged)
           the lead engine returned TIMEOUT or INCONCLUSIVE under the signed budget
               -> observed_failure (the router observed it; nothing was answered)
           anything else (dependency outage, contested, unappraised) -> not settled
      -> ``CompetenceLedger.settle``: provenance ``internal_observation`` /
         ``internally_observed`` (weight 0.6), bounded, attributed, content-addressed.

Mode is a field of the founder-signed request (``routing``), never a body setting:

    static   the fixed route policy; memory is not consulted
    shadow   (default) the fixed policy executes; the receipt records the order memory
             would have chosen, so the founder can see disagreement before allowing it
    learned  memory may reorder eligible engines inside the worker

No mode can make an engine eligible, skip a gate or the verifier, raise a budget or a
consequence ceiling, or create authority. The cortex code that applies the order is
the frozen 0.2.1 router; this module adds evidence, not a second router.

Exploration is explicit: an engine that never leads never gets competence evidence. A
founder-signed mission that pins one organ (``cognition.cortex.<organ>``) is the lawful
way to gather it; GREG never spends budget on hidden counterfactual runs.
"""
from __future__ import annotations

from types import SimpleNamespace

from cortex.contracts import CortexError, digest as cortex_digest
from cortex.memory import CompetenceLedger, RoutingMemoryRecord

from .conditional_competence import ConditionalCompetence, conditions, features
from .contracts import CognitionError

MODES = ("static", "shadow", "learned")
DEFAULT_MODE = "shadow"
POLICY = "greg-learned-routing/0.2 (conditional competence, hierarchical fallback)"
FAILING_STATES = ("TIMEOUT", "INCONCLUSIVE")
MAX_RECORDS = 20000
PROVENANCE = {"kind": "internal_observation", "validation_status": "internally_observed"}


def _formal_engines():
    from cortex.routing import FORMAL_ENGINES
    return FORMAL_ENGINES


def _cortex_receipt(receipts, receipt_hash):
    from .settlement import _valid_receipt
    from .bridge import check_receipt
    record = receipts.get(receipt_hash) if receipt_hash else None
    if record is None:
        return None, None, None
    value = record.payload.get("result", {}).get("output")
    if not _valid_receipt(value) or value.get("proof_type") != "cortex_receipt":
        return None, None, None
    try:
        artifact = check_receipt(value["proof_artifact"])
    except Exception:  # noqa: BLE001 - an invalid artifact is simply not evidence
        return None, None, None
    return record, value, artifact


def _lead(artifact):
    plan = (artifact.get("route") or {}).get("formal_plan") or {}
    order = plan.get("order") or []
    selected = (artifact.get("route") or {}).get("selected") or []
    if not order or order[0] not in _formal_engines() or order[0] not in selected:
        return None
    return order[0]


def _lead_failed(artifact, lead):
    """The lead engine's own result, as the router recorded it (final or superseded)."""
    rows = list(artifact["output"].get("per_route") or []) + list(artifact["route"].get("attempts") or [])
    return any(r.get("organ_id") == lead and r.get("state") in FAILING_STATES and r.get("answer") is None
               for r in rows)


def _claim(journal, registrations, observation, receipt):
    """The signed claim this observation belongs to, or None if it is not a signed cognition claim."""
    from .settlement import _claim_fields
    registration = registrations.get(observation.get("mission_id"))
    if not registration:
        return None
    check = next((c for c in registration.get("spec", {}).get("success_checks", [])
                  if c["check_id"] == observation.get("check_id")), None)
    if not check:
        return None
    from .contracts import digest
    if digest(check["sensor"].get("params", {})) != receipt["input_digest"]:
        return None
    capability = check["sensor"].get("capability", "")
    if capability != "cognition.solve" and not capability.startswith("cognition.cortex"):
        return None
    payload = ((check["sensor"].get("params") or {}).get("problem") or {}).get("payload") or {}
    return digest(_claim_fields(registration, check, receipt)), conditions(features(payload))


def settled_claims(journal) -> list[dict]:
    """One settlement candidate per signed claim, in journal order (latest observation wins)."""
    if journal is None:
        return []
    from .settlement import measured_outcomes
    registrations = {e.payload["mission_id"]: e.payload for e in journal.replay("mission.registered")}
    verified = {o["observation_event"]: o for o in measured_outcomes(journal)}
    receipts = {r.hash: r for r in journal.ledger.by_type("receipt")}
    claims: dict[str, dict] = {}
    for position, event in enumerate(journal.replay("mission.observed")):
        data = event.payload
        record, receipt, artifact = _cortex_receipt(receipts, data.get("receipt"))
        if artifact is None:
            continue
        lead = _lead(artifact)
        claim = _claim(journal, registrations, data, receipt) if lead else None
        if claim is None:
            continue
        identity, conds = claim
        outcome = verified.get(event.event_id)
        if outcome is not None and artifact["output"]["per_route"] and \
                artifact["output"]["per_route"][0].get("organ_id") == lead and not _lead_failed(artifact, lead):
            status = "verified_success" if outcome["correct"] else "observed_failure"
            basis = "separate-process appraisal VERIFIED the signed check against the answered receipt"
            attribution = [{"method": lead.split("@")[0], "role": "final_answer", "uncertainty": "medium"},
                           {"method": "cortex.verifier.adversarial", "role": "flaw_detection",
                            "uncertainty": "medium"}]
            appraisal = outcome["appraisal_event"]
        elif _lead_failed(artifact, lead):
            status = "observed_failure"
            basis = "the router observed the lead engine return no decision within the signed budget"
            attribution = [{"method": lead.split("@")[0], "role": "resource_consumption", "uncertainty": "low"}]
            appraisal = None
        else:
            claims.pop(identity, None)      # a later unsettled observation supersedes an earlier one
            continue
        claims.pop(identity, None)
        claims[identity] = {"position": position, "claim": identity, "lead": lead, "status": status,
                            "receipt": artifact, "provenance": {**PROVENANCE, "basis": basis,
                                                                "observation_event": event.event_id,
                                                                "appraisal_event": appraisal,
                                                                "gate_receipt": data["receipt"]},
                            "attribution": attribution, "conditions": conds}
    # One receipt is one observation of its lead (cortex 0.2.2): checks that share one sensor share one Gate receipt,
    # so their claims collapse to one decision, and a failure on any of them is the decision (review of the port).
    decided: dict[tuple, dict] = {}
    for claim in sorted(claims.values(), key=lambda c: c["position"]):
        key = (claim["receipt"]["receipt_id"], claim["lead"])
        prior = decided.pop(key, None)
        if prior is not None and prior["status"] == "observed_failure" and claim["status"] != "observed_failure":
            claim = {**prior, "position": claim["position"]}
        decided[key] = claim
    return sorted(decided.values(), key=lambda c: c["position"])


def ledger(journal) -> CompetenceLedger:
    """Recompute the competence ledger from current evidence (never a stale cache)."""
    out = CompetenceLedger()
    for claim in settled_claims(journal)[-MAX_RECORDS:]:
        method, _, version = claim["lead"].partition("@")
        try:
            out.settle(receipt=claim["receipt"], method=method, method_version=version,
                       outcome_status=claim["status"], provenance=claim["provenance"],
                       attribution=claim["attribution"], conditions=claim["conditions"])
        except CortexError:
            # A claim the ledger refuses (a receipt already settled, a content address that no longer holds) is
            # evidence that does not count; it never stops every later request on this body from reasoning.
            continue
    return out


def record_from_dict(value: dict) -> RoutingMemoryRecord:
    """Rebuild a ledger record in the worker; its content address must hold."""
    if not isinstance(value, dict) or "record_id" not in value:
        raise CognitionError("routing memory record required")
    body = {k: v for k, v in value.items() if k != "record_id"}
    if cortex_digest(body) != value["record_id"]:
        raise CognitionError("routing memory record content address mismatch")
    fields = dict(value)
    fields["conditions"] = tuple(fields["conditions"])
    fields["attribution"] = tuple(fields["attribution"])
    return RoutingMemoryRecord(**fields)


def ledger_from_records(values) -> CompetenceLedger:
    return CompetenceLedger([record_from_dict(v) for v in values])


def conditional(memory: CompetenceLedger, payload: dict | None) -> ConditionalCompetence:
    """The routing memory the router consults: settled records, bound to this problem's conditions."""
    return ConditionalCompetence(memory.records()).bind(features(payload or {}))


def summary(mode: str, memory: CompetenceLedger, artifact: dict | None, payload: dict | None = None) -> dict:
    """What the receipt states about routing: the fixed order, memory's order, the executed order."""
    base = {"mode": mode, "policy": POLICY, "ledger_head": memory.head, "settled_records": len(memory.records()),
            "authority_created": False,
            "limits": "reorders eligible formal engines only; eligibility, gates, verifier, budgets, ceilings "
                      "and authority are unchanged"}
    plan = ((artifact or {}).get("route") or {}).get("formal_plan")
    if not plan or not plan.get("order"):
        return {**base, "applies": False, "static_order": [], "memory_order": [], "executed_order": [],
                "changed_execution": False, "would_change": False, "estimates": []}
    executed = list(plan["order"])
    static = [k for k in plan["policy_order"] if k in executed] + [k for k in executed if k not in plan["policy_order"]]
    # the class the lead is settled under (cortex 0.2.2 route.part_geometries), so shadow and settlement agree
    geometry = SimpleNamespace(epistemic_class=((artifact.get("route") or {}).get("part_geometries") or {}).get(
        executed[0]) or (artifact.get("geometry") or {}).get("epistemic_class"))
    bound = conditional(memory, payload)
    memory_order = bound.reorder(list(static), geometry)
    return {**base, "applies": True, "static_order": static, "memory_order": memory_order,
            "executed_order": executed, "changed_execution": executed != static,
            "would_change": memory_order != static,
            "competence": bound.explain(static, geometry.epistemic_class or "unresolved")}


def check_summary(routing) -> None:
    """Receipt invariant: memory changes execution only in a signed learned mission, and only
    by permuting the engines the fixed policy already found eligible."""
    if routing is None:
        return
    if not isinstance(routing, dict) or routing.get("mode") not in MODES:
        raise CognitionError("routing mode must be static, shadow or learned")
    if routing.get("authority_created") is not False:
        raise CognitionError("routing memory cannot create authority")
    executed, static = routing.get("executed_order", []), routing.get("static_order", [])
    if sorted(executed) != sorted(static):
        raise CognitionError("routing memory changed which engines are eligible")
    if routing["mode"] != "learned" and executed != static:
        raise CognitionError("routing memory changed execution outside a signed learned mission")


# -- Wave 2 Proof-of-Superiority ranking hook (never bypasses eligibility/gates/verifier) --

def rank_by_superiority(
    candidates: list[dict],
    ledger_data: dict | None,
    geometry_key: str,
    *,
    mode: str = DEFAULT_MODE,
) -> dict:
    """Rank eligible candidates using the Proof-of-Superiority ledger.

    Invariants:
    - Never makes an ineligible candidate eligible or moves it ahead of eligible ones.
    - In ``static`` and ``shadow`` modes, execution order is unchanged; ``shadow``
      reports ``memory_order`` and ``would_change``.
    - Only verified entries (``verified_count > 0``) affect ranking; unverified
      receipts carry zero superiority credit.
    """
    if mode not in MODES:
        raise CognitionError(f"routing mode must be one of {MODES} (got {mode!r})")
    rows = [dict(c) for c in candidates]
    eligible = [c for c in rows if c.get("eligible") is True]
    ineligible = [c for c in rows if c.get("eligible") is not True]
    static_order = [c.get("method") for c in eligible]

    if mode == "static" or not ledger_data or not eligible:
        return {
            "mode": mode,
            "geometry_key": geometry_key,
            "candidates": eligible + ineligible,
            "static_order": static_order,
            "memory_order": list(static_order),
            "executed_order": list(static_order),
            "would_change": False,
            "changed_execution": False,
            "authority_created": False,
            "limits": "reorders eligible methods only; eligibility, gates, verifier, and authority ceilings are unchanged",
        }

    from collections.abc import Mapping
    import math
    from .settlement import _is_measured_provider

    _MISSING = object()

    def _is_finite_real(val) -> bool:
        if type(val) not in (int, float):
            return False
        try:
            return math.isfinite(val)
        except OverflowError:
            return False

    def _hashable(val) -> bool:
        try:
            hash(val)
            return True
        except TypeError:
            return False

    def _parse_version(mapping):
        raw_ver = mapping.get("version", _MISSING)
        raw_mv = mapping.get("method_version", _MISSING)
        has_ver = raw_ver is not _MISSING and raw_ver is not None
        has_mv = raw_mv is not _MISSING and raw_mv is not None
        if has_ver and has_mv and (type(raw_ver) is not type(raw_mv) or raw_ver != raw_mv):
            return _MISSING
        ver = raw_ver if has_ver else (raw_mv if has_mv else None)
        if type(ver) is bool or not _hashable(ver):
            return _MISSING
        if isinstance(ver, float):
            try:
                if math.isnan(ver):
                    return _MISSING
            except (TypeError, ValueError, OverflowError):
                return _MISSING
        return ver

    if not isinstance(ledger_data, Mapping):
        bucket = ()
        from_entries = False
    else:
        by_geom = ledger_data.get("by_geometry")
        bucket = by_geom.get(geometry_key) if (isinstance(by_geom, Mapping) and _hashable(geometry_key)) else None
        from_entries = False
        if bucket is None:
            entries = ledger_data.get("entries")
            if isinstance(entries, (list, tuple)):
                bucket = entries
                from_entries = True
            else:
                bucket = ()
        elif not isinstance(bucket, (list, tuple)):
            bucket = ()

    by_method = {}
    for entry in bucket:
        if not isinstance(entry, Mapping):
            continue
        egk = entry.get("geometry_key", _MISSING)
        if from_entries:
            if egk is _MISSING or type(egk) is not type(geometry_key) or egk != geometry_key:
                continue
        elif egk is not _MISSING and (type(egk) is not type(geometry_key) or egk != geometry_key):
            continue
        method_id = entry.get("method")
        if type(method_id) is not str:
            continue
        # Only allowlist-check provider_mode when present (legacy mock dicts and SuperiorityEntry omit it).
        pm = entry.get("provider_mode", _MISSING)
        if pm is not _MISSING and not _is_measured_provider(pm):
            continue
        vc = entry.get("verified_count", 0)
        if type(vc) is not int or vc <= 0:
            continue
        raw_tr = entry.get("total_receipts", _MISSING)
        has_tr = raw_tr is not _MISSING
        if has_tr:
            if type(raw_tr) is not int or raw_tr < vc:
                continue
            tr = raw_tr
        else:
            tr = vc
        cs = entry.get("composite_score", 0.0)
        cr = entry.get("credit", 0.0)
        if not _is_finite_real(cs) or not _is_finite_real(cr):
            continue
        cs_f = 0.0 if float(cs) == 0.0 else float(cs)
        cr_f = 0.0 if float(cr) == 0.0 else float(cr)
        if cs_f < 0.0 or cs_f > 1.0 or cr_f < 0.0 or cr_f > 1.0:
            continue
        va = entry.get("verified_accuracy", _MISSING)
        cc = entry.get("correct_count", _MISSING)
        has_va = va is not _MISSING
        has_cc = cc is not _MISSING
        is_zero_acc = False
        va_f = 0.0
        if has_va:
            if not _is_finite_real(va):
                continue
            va_f = 0.0 if float(va) == 0.0 else float(va)
            if va_f < 0.0 or va_f > 1.0:
                continue
        if has_cc:
            if type(cc) is not int or cc < 0 or cc > vc:
                continue
        if has_cc and cc == 0:
            is_zero_acc = True
        elif has_va and va_f == 0.0:
            # Align with settlement._superiority_entry_rank(): genuine rounded-to-zero rows (e.g. 1/2_000_001)
            # stay Tier 0 when round(cc / vc, 6) == 0.0; contradictory rows (e.g. va=0.0, cc=10, vc=10) demote to Tier 2.
            is_zero_acc = not (has_cc and cc > 0 and round(cc / vc, 6) == 0.0)
        elif not has_va and not has_cc:
            # Legacy mock ledger dicts omit verified_accuracy and correct_count; treat sub-rounding/zero credit as zero-credit.
            is_zero_acc = cr_f < 1e-6
        if not is_zero_acc:
            # Cross-field & Option-C consistency checks (forged Tier-2 rows already stayed in Tier 2 above).
            if has_va and has_cc:
                if abs(va_f - (cc / vc)) > 1e-5:
                    continue
                eff_va = (cc / vc) if va_f == 0.0 else va_f
            elif has_va:
                eff_va = va_f
            elif has_cc:
                eff_va = cc / vc
            else:
                eff_va = None
            if eff_va is not None and cs_f > eff_va + 1e-5:
                continue
            if cr_f > cs_f + 1e-5:
                continue
            if has_tr and cr_f > cs_f * ((cc if has_cc else vc) / tr) + 1e-5:
                continue
            if not has_va and not has_cc:
                # Guard against legacy credit spoofing (e.g. vc=1, cs=0.99, cr=1e-6); avoid OverflowError on huge ints.
                min_cr = 0.0 if tr > 1_000_000 else (cs_f / tr)
                if cr_f + 1e-5 < min_cr:
                    continue
            if cr_f == 0.0 and cs_f > 0.0 and not (
                has_cc and cc > 0 and round((cc / tr) * cs_f, 6) == 0.0
            ):
                continue
        tier = 2 if is_zero_acc else 0
        ver = _parse_version(entry)
        if ver is _MISSING:
            continue
        rank_tuple = (tier, -cs_f, -cr_f)
        m_key = (method_id, type(ver), ver)
        # Conservative, order-independent duplicate resolution: worse tier (2 > 0) wins;
        # on the same tier, lower (composite_score, credit) wins (larger negated values).
        prev_m = by_method.get(m_key)
        if prev_m is None or rank_tuple > prev_m[0]:
            by_method[m_key] = (rank_tuple, entry)

    # Build fallback index from deduplicated per-version entries so unversioned lookup agrees
    # with conservative duplicate resolution while preventing Tier-2 sibling versions from
    # overwriting a verified Tier-0 version.
    by_fallback = {}
    for (method_id, _, _), (rank_tuple, entry) in by_method.items():
        prev = by_fallback.get(method_id)
        if prev is None or rank_tuple < prev[0]:
            by_fallback[method_id] = (rank_tuple, entry)

    def _entry_for(cand):
        method_id = cand.get("method")
        if type(method_id) is not str:
            return None
        ver = _parse_version(cand)
        if ver is _MISSING:
            return None
        if ver is None:
            return by_fallback.get(method_id)
        return by_method.get((method_id, type(ver), ver))

    any_verified = any(_entry_for(c) is not None for c in eligible)
    if not any_verified:
        ranked_eligible = list(eligible)
    else:
        indexed = list(enumerate(eligible))
        def _sort_key(pair):
            idx, cand = pair
            rec = _entry_for(cand)
            if rec is None:
                return (1, 0.0, 0.0, idx)
            rank_tuple, _ = rec
            if rank_tuple[0] == 2:
                return (2, 0.0, 0.0, idx)
            return (rank_tuple[0], rank_tuple[1], rank_tuple[2], idx)
        indexed.sort(key=_sort_key)
        ranked_eligible = [cand for _, cand in indexed]

    memory_order = [c.get("method") for c in ranked_eligible]
    would_change = memory_order != static_order
    if mode == "learned":
        executed_eligible = ranked_eligible
        executed_order = list(memory_order)
    else:
        executed_eligible = eligible
        executed_order = list(static_order)

    return {
        "mode": mode,
        "geometry_key": geometry_key,
        "candidates": executed_eligible + ineligible,
        "static_order": static_order,
        "memory_order": memory_order,
        "executed_order": executed_order,
        "would_change": would_change,
        "changed_execution": executed_order != static_order,
        "authority_created": False,
        "limits": "reorders eligible methods only; eligibility, gates, verifier, and authority ceilings are unchanged",
    }

