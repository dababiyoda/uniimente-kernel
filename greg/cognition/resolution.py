"""Abstention-to-resolution: the one founder decision that would let an abstaining cognition step answer.

A cognition receipt that abstains already says why (the cortex's disposition and eligibility, the compiler's missing
information, derived geometry and capability deficit), but in a form only a careful reader can act on. ``derive``
turns that into one typed ``resolution`` on the receipt:

* ``SUPPLY_INPUTS``: a route that answers the declared class exists, and the request lacks its input: every one of
  ``inputs`` when ``needs_all`` (one compiled method reads them all), else the first (each cortex part has its own
  route, so the parts are alternatives);
* ``CORRECT_DECLARATION``: the request's own inputs fit another class than the one declared;
* ``ATTACH``: the capability that answers is built and verified, and only the founder's detach withholds it;
* ``SELECT_LOCAL_MODEL``: the answering route needs a local model no one has selected;
* ``HUMAN_HANDOFF``: the question belongs to a person (victim protection, human authority, contested judgment);
* ``FORM``: nothing catalogued answers; Capability Genesis searches, unchanged.

A resolution is a proposal read from the receipt, never a verified fact and never authority (``verified`` is always
False). The mission engine (``MissionEngine._resolution_ask``) turns it into one ask of an existing kind carrying an
unsigned prepared command; only the founder's signature acts. ``read`` is the one place the engine reads it.

Mechanism: #167's typed deficit (the Seed Cortex reports what is missing; nothing consumed it at runtime) recombined
with this line's mission engine and Capability Genesis (which consumed abstentions untyped). Pre-registered at
``docs/evidence/greg-abstention-resolution/2026-11-13/PREREGISTRATION.md``.
"""
from __future__ import annotations

import json

KINDS = ("SUPPLY_INPUTS", "CORRECT_DECLARATION", "ATTACH", "SELECT_LOCAL_MODEL", "HUMAN_HANDOFF", "FORM")
AUTHORITY = "none: a proposal read from the receipt; GREG acts only on a signed founder command"
# The payload part each cortex solver organ reads, by the cortex's own route policy (cortex/routing.py _route_parts;
# CP-SAT is the second engine behind the one formal_model contract). tests/unit/test_greg_resolution.py keeps this
# equal to greg/cognition/bridge.py ORGANS (no silent drift).
PART_OF = {
    "cortex.formal.z3@0.2.0": "formal_model",
    "cortex.optimization.cpsat@0.2.0": "formal_model",
    "cortex.extraction.schedule@0.1.0": "schedule_request",
    "cortex.estimation.fermi@0.1.0": "estimation_model",
    "cortex.deterrence.accountability@0.1.0": "deterrence_model",
    "cortex.evidence_causal@0.1.0": "claim",
    "cortex.semantic@0.1.0": "sources",
}
# route policy order: the organ a part is routed to first comes first
POLICY = tuple(PART_OF)
_WITHHELD = "withheld by host registry"
_HANDOFF_STATES = ("REQUIRES_HUMAN_AUTHORITY", "CONTESTED", "GATE_UNRESOLVED")


def _resolution(kind: str, why: str, **fields) -> dict:
    return {"kind": kind, "why": why[:400], "verified": False, "authority": AUTHORITY, **fields}


def _supported(organ: str) -> tuple:
    from cortex.genome import seed_registry
    profile = seed_registry().profiles().get(organ)
    return tuple(profile.supported_geometries) if profile else ()


def _compile_class(cortex_class: str) -> str:
    from .bridge import _CLASS
    return _CLASS.get(cortex_class, cortex_class)


def _parts_for(compile_class: str) -> list:
    """The cortex parts whose organs serve ``compile_class`` (a compiler geometry name), in route policy order."""
    out = []
    for organ in POLICY:
        if any(_compile_class(c) == compile_class for c in _supported(organ)) and PART_OF[organ] not in out:
            out.append(PART_OF[organ])
    return out


def from_cortex(receipt: dict, payload: dict) -> dict | None:
    """A resolution for a cortex receipt (``proof_artifact`` of a cognitive receipt) and the payload it was asked."""
    from .bridge import ORGANS
    if not isinstance(receipt, dict):
        return None
    out = receipt.get("output") or {}
    state = out.get("state")
    disposition = receipt.get("disposition") or {}
    geometry = receipt.get("geometry") or {}
    klass = geometry.get("epistemic_class")
    eligibility = [e for e in receipt.get("eligibility") or [] if isinstance(e, dict)]
    if disposition.get("kind") == "handoff" or state in _HANDOFF_STATES:
        return _resolution("HUMAN_HANDOFF", str(disposition.get("reason") or state),
                           next_step=str(disposition.get("next_step") or "")[:400])
    if state == "INSUFFICIENT_EVIDENCE":
        eligible = [e["key"] for e in eligibility if e.get("eligible")]
        parts = [PART_OF[k] for k in POLICY if k in eligible]
        parts = list(dict.fromkeys(parts))
        if parts:
            return _resolution("SUPPLY_INPUTS", f"route(s) {eligible} answer {klass} and the request carries none of "
                                                f"their inputs", inputs=parts, epistemic_class=klass)
    withheld = [e["key"] for e in eligibility
                if e.get("reasons") and all(str(r).startswith(_WITHHELD) for r in e["reasons"])]
    if withheld and (out.get("answer") is None or receipt_unanswered(receipt)):
        # an organ that reads a part the request carries comes first: that part is the one left unanswered
        ordered = sorted(withheld, key=lambda k: (PART_OF.get(k) not in payload, POLICY.index(k) if k in POLICY else 99))
        capabilities = [ORGANS[k] for k in ordered if k in ORGANS]
        if capabilities:
            return _resolution("ATTACH", f"{capabilities} answer this and are built and verified; the founder's "
                                         f"detach withholds them", capabilities=capabilities)
    if state == "DEPENDENCY_UNAVAILABLE":
        routes = [r.get("organ_id") for r in out.get("per_route") or [] if isinstance(r, dict)]
        return _resolution("SELECT_LOCAL_MODEL", f"route(s) {routes} need a local model none is selected for",
                           routes=routes)
    if state in ("NO_ELIGIBLE_METHOD", "UNSUPPORTED_GEOMETRY"):
        from cortex.routing import _structural_classes
        fits = [c for c in _structural_classes(payload) if c != klass]
        if klass and fits and klass not in _structural_classes(payload):
            return _resolution("CORRECT_DECLARATION", f"declared {klass} but the inputs fit {fits}",
                               declare=fits[0], declared=klass)
        return _resolution("FORM", f"no catalogued route answers {klass}")
    return None


RECORDED_SHOWN = 3            # distinct values quoted per input, the latest signed first
RECORDED_CHARS = 200          # a longer value is named by its mission, never quoted in part


def recorded_inputs(resolution: dict, missions, accepted: dict, revoked: set) -> dict:
    """What missions the founder signed already state for the inputs this resolution asks for: input -> the distinct
    values, each with the mission and when it was signed. A value counts only in a request of the same shape and the
    same declared class, from a mission whose signing key is not revoked. ``accepted`` maps a command digest to its
    ``command.accepted`` record. A name is all that matches: whether it is the same quantity is the founder's to say,
    so nothing here is filled in anywhere."""
    found: dict[str, dict] = {}
    for m in missions:
        signed = accepted.get(m.command_digest)
        if signed is None or signed.get("founder_key_id") in revoked:
            continue
        steps = [x.get("params") for x in m.spec.get("strategies") or [] if x.get("capability") == "cognition.solve"]
        steps += [x["sensor"].get("params") for x in m.spec.get("success_checks") or []
                  if (x.get("sensor") or {}).get("capability") == "cognition.solve"]
        for params in steps:
            for wrap, holder in (("compile", "data"), ("problem", "payload")):
                request = (params or {}).get(wrap)
                if not isinstance(request, dict) or not isinstance(request.get(holder), dict):
                    continue
                stated = request[holder]
                declared = (request.get("geometry") or {}).get("geometry") if wrap == "compile" else \
                    (stated.get("declared") or {}).get("epistemic_class")
                if declared != resolution.get("epistemic_class"):
                    continue
                for name in set(resolution.get("inputs") or []) & set(stated):
                    text = json.dumps(stated[name], sort_keys=True)
                    row = {"mission_id": m.mission_id, "signed_at": signed.get("accepted_at")}
                    if len(text) <= RECORDED_CHARS and not _has_text(stated[name]):
                        row["value"] = stated[name]
                    else:                             # words, or too long: point at the mission instead
                        text = m.mission_id
                    held = found.setdefault(name, {}).get(text)
                    if held is None or str(held["signed_at"]) < str(row["signed_at"]):
                        found[name][text] = row
    out = {}
    for name, rows in sorted(found.items()):
        latest = sorted(rows.values(), key=lambda r: (str(r["signed_at"]), r["mission_id"]), reverse=True)
        out[name] = {"distinct": len(latest), "latest": latest[:RECORDED_SHOWN]}
    return out


def _has_text(value) -> bool:
    if isinstance(value, dict):
        return any(_has_text(v) for v in value.values())
    return isinstance(value, str) or isinstance(value, list) and any(_has_text(v) for v in value)


def recorded_sentences(recorded: dict) -> list[str]:
    """One line per input for the founder: the values on record and where. It quotes, and recommends none of them."""
    lines = []
    for name, found in recorded.items():
        shown = "; ".join((f"{json.dumps(r['value'])} in {r['mission_id']}" if "value" in r else f"see {r['mission_id']}")
                          + f" (signed {str(r['signed_at'])[:10]})" for r in found["latest"])
        more = f", and {found['distinct'] - len(found['latest'])} more" if found["distinct"] > len(found["latest"]) else ""
        lines.append(f"for {name}, you have already signed: {shown}{more}. Use one only if it is the same quantity here")
    return lines


def on_record(request: dict, open_requests: list, missions, accepted: dict, revoked: set) -> list[str]:
    """For an open ask about missing inputs: what the founder already signed for them, and which other open asks want
    the same ones. Read when the ask is shown, so a value signed after it was asked is there too. [] for any other."""
    wanted = _wanted(request)
    if wanted is None:
        return []
    lines = recorded_sentences(recorded_inputs(wanted, missions, accepted, revoked))
    also = {}
    for other in open_requests:
        theirs = _wanted(other)
        if theirs and other.get("request_id") != request.get("request_id") \
                and theirs.get("epistemic_class") == wanted.get("epistemic_class"):
            for name in set(theirs["inputs"]) & set(wanted["inputs"]):
                also.setdefault(name, set()).add(str(other.get("mission_id")))
    return lines + [f"{', '.join(sorted(who))} also waits for {name}; each mission needs its own signature"
                    for name, who in sorted(also.items())]


def _wanted(request: dict) -> dict | None:
    evidence = request.get("evidence")
    r = check(evidence.get("resolution")) if isinstance(evidence, dict) else None
    return r if r and r["kind"] == "SUPPLY_INPUTS" and isinstance(r.get("inputs"), list) else None


def receipt_unanswered(receipt: dict) -> bool:
    return "unanswered" in str((receipt.get("disposition") or {}).get("next_step", "")) or \
        "no eligible route" in str((receipt.get("disposition") or {}).get("reason", ""))


def from_compile(receipt: dict) -> dict | None:
    """A resolution for a compile receipt (greg/cognition/compiler.py ``run``)."""
    if not isinstance(receipt, dict):
        return None
    state = receipt.get("state")
    declared = (receipt.get("geometry") or {}).get("geometry")
    derived = receipt.get("derived_geometry") or {}
    if state == "HUMAN_JUDGMENT_REQUIRED":
        return _resolution("HUMAN_HANDOFF", "the compiled question needs a human judgment it cannot make")
    if state == "CAPABILITY_DEFICIT":
        deficit = receipt.get("capability_deficit") or {}
        unserviceable = (deficit.get("verification") or {}).get("unserviceable") or []
        if any(isinstance(u, dict) and "DETACHED" in str(u.get("why", "")) for u in unserviceable):
            # A compile family the founder detached is Capability Genesis's: its awaiting-attach blocker names every
            # candidate and never re-proposes the one just detached (test_greg_cognition_genesis.py). No resolution.
            return None
        fits = derived.get("fits_by_inputs") or []
        if derived.get("agrees") is False and fits:
            return _resolution("CORRECT_DECLARATION", f"declared {declared} but the inputs fit {fits}",
                               declare=fits[0], declared=declared)
        return _resolution("FORM", f"no catalogued method answers {deficit.get('function')}")
    if state == "ABSTAIN" and receipt.get("missing_information") and declared:
        lacking = sorted((m for m in receipt["missing_information"] if isinstance(m, dict) and m.get("missing_inputs")),
                         key=lambda m: len(m["missing_inputs"]))
        bounded = _bounded(receipt.get("bounded_answer"))
        if bounded:
            lacking.sort(key=lambda m: m["missing_inputs"] != [bounded["unknown"]])
        partly = [m for m in lacking if _partly_supplied(m)]
        if partly:
            # the request carries some of a method's inputs: the compiler listed only what it lacks, and that is
            # the question (the cortex part of the declared class would ask for a different problem)
            why = f"{partly[0].get('method')} answers {declared} and lacks {partly[0]['missing_inputs']}"
            if bounded:
                why += "; " + bounded_sentence(bounded)
            return _resolution("SUPPLY_INPUTS", why, inputs=list(partly[0]["missing_inputs"]), needs_all=True,
                               epistemic_class=declared, **({"bounded": bounded} if bounded else {}))
        parts = _parts_for(declared)
        if parts:
            return _resolution("SUPPLY_INPUTS", f"{declared} is answered by the cortex route(s) that read {parts}; "
                                                f"the request carries none of them", inputs=parts,
                               epistemic_class=declared)
        if lacking:
            return _resolution("SUPPLY_INPUTS", f"{lacking[0].get('method')} answers {declared} and lacks "
                                                f"{lacking[0]['missing_inputs']}", inputs=list(lacking[0]["missing_inputs"]),
                               needs_all=True, epistemic_class=declared)
    return None


def _partly_supplied(entry: dict) -> bool:
    """True when the request carries some of the method's catalogued inputs (the entry lists a strict subset)."""
    from .compiler import _method_inputs
    inputs = next((m["inputs"] for m in _method_inputs() if m["method"] == entry.get("method")), None)
    return bool(inputs) and set(entry["missing_inputs"]) < set(inputs)


def _bounded(finding) -> dict | None:
    """The compiler's bounded answer (compile.bounds), reduced to what the founder's question needs: whether the
    answer depends on the missing value across the declared range, where it changes, and what was computed."""
    if not isinstance(finding, dict) or not isinstance(finding.get("unknown"), str):
        return None
    changes = [c.get("between") for c in finding.get("change_points") or [] if isinstance(c, dict)]
    return {"unknown": finding["unknown"], "range": finding.get("range"),
            # no change point is agreement only when something was computed and answered (decisive_fact is then None)
            "answer_depends": bool(changes) or finding.get("decisive_fact") is not None,
            "change_points": changes, "conditional_recommendation": finding.get("conditional_recommendation"),
            "would_overturn": str(finding.get("would_overturn") or "")[:400],
            "coverage": str(finding.get("coverage") or "")[:400], "not_run": finding.get("not_run")}


def bounded_sentence(bounded: dict) -> str:
    """What the bounded answer tells the founder about the value asked for: whether it matters in the range."""
    if bounded["change_points"]:
        return f"the answer changes inside {bounded['range']}: {bounded['would_overturn']}"
    if bounded["answer_depends"]:
        return f"no value computed in {bounded['range']} settles the answer: {bounded['would_overturn']}"
    return (f"any {bounded['unknown']} in {bounded['range']} gives the same answer at every computed value "
            f"({bounded['coverage']})")


def check(resolution) -> dict | None:
    """A well-formed resolution, or None. It never carries authority and is never verified."""
    if not isinstance(resolution, dict) or resolution.get("kind") not in KINDS:
        return None
    if resolution.get("verified") is not False or resolution.get("authority") != AUTHORITY:
        return None
    return resolution


def read(receipt) -> dict | None:
    """The resolution a cognition receipt carries, for the mission engine; None when it carries none."""
    return check(receipt.get("resolution")) if isinstance(receipt, dict) else None
