"""Outcome competence is a replayed projection of canonical receipts and appraisals."""
from __future__ import annotations

import re
import weakref
from fractions import Fraction
from collections import defaultdict
from types import SimpleNamespace

from .contracts import CognitiveReceipt, ProblemGeometry, digest
from . import condition_competence


IDENTITY_VERSION = "signed-claim/1"
IDENTITY_FIELDS = ("identity_version", "mission_id", "command_digest", "check_id", "check_digest",
                   "input_digest", "problem_id", "method", "method_version", "geometry_key")


# Present in every receipt version ever retained (#140 onward).
REQUIRED_RECEIPT_FIELDS = frozenset({"problem_id", "geometry", "method", "input_digest", "output",
                                     "abstention_state", "authority_created"})

def _claim_fields(registration, check, receipt):
    """The registered, signed check defines the claim; a method label does not."""
    return {"identity_version": IDENTITY_VERSION,
            "mission_id": registration["mission_id"], "command_digest": registration["command_digest"],
            "check_id": check["check_id"], "check_digest": digest(check),
            # The signed sensor params, not the receipt's own input digest: a compiled answer's inner request
            # carries the latency its thinking budget allotted, so each re-observation of one claim would hash
            # differently and settle twice. For an uncompiled receipt the two are equal (measured_outcomes checks).
            "input_digest": digest(check["sensor"].get("params", {})), "problem_id": receipt["problem_id"]}


def _outcome_identity(outcome):
    """The claim an outcome settles. A construction's outcome also names the certified answer it settles
    (``answer_version``): two different answers to one signed check are two claims, so a world outcome reported on
    one is never credited to the other, while re-observing one unchanged answer still settles once."""
    fields = {field: outcome[field] for field in IDENTITY_FIELDS}
    if outcome.get("answer_version") is not None:
        fields["answer_version"] = outcome["answer_version"]
    return digest(fields)


def _base_identity(outcome):
    """The signed claim without the answer version: how construction outcomes were keyed before it."""
    return digest({field: outcome[field] for field in IDENTITY_FIELDS})


# Certificate-output fields that describe how an answer was produced, not what it is: re-qualifying the engine at a
# new package version changes them for an unchanged answer (review of #210, S10).
ANSWER_PROVENANCE_FIELDS = ("engine", "composed_of", "authority_created")


def _answer_version(built) -> str:
    """The certified answer a construction receipt carries: the digest of its certificate output without its
    provenance fields (``ANSWER_PROVENANCE_FIELDS``) and without timing, so every re-observation of one unchanged
    answer has the same version, also across an engine upgrade, and a changed answer a new one."""
    result = built.get("result")
    if isinstance(result, dict):
        result = {k: v for k, v in result.items() if k not in ANSWER_PROVENANCE_FIELDS}
    return digest(result)


def _valid_receipt(value):
    if not isinstance(value, dict) or value.get("authority_created") is not False:
        return False
    copy = dict(value)
    identity = copy.pop("receipt_id", None)
    try:
        fields = set(CognitiveReceipt.__dataclass_fields__)
        # Converged #143/#145: retained receipts may predate additive fields (``outcome``,
        # the 0.2 envelope); no unknown field is accepted and the identity digest must hold.
        if identity != digest(copy) or set(copy) - fields or not REQUIRED_RECEIPT_FIELDS <= set(copy):
            return False
        CognitiveReceipt(**copy)
    except (TypeError, ValueError, KeyError):
        return False
    return True


# 0.3 adds ``host_stop``, which is None on every receipt that carries an answer: 0.2 receipts settle as before
COMPILE_SCHEMAS = ("greg-competency-compilation/0.2", "greg-competency-compilation/0.3")


def _compiled(value, states=("ANSWERED",)):
    """A retained compile receipt whose selected method answered, or None. Its identity digest must hold, it creates
    no authority, its state is one of ``states``, and the method it executed is credited through its own receipt
    (``selected_receipt``, listed among its intermediate receipts), never through the compiler's label.
    Compositions and abstentions settle nothing here. Competence settles ANSWERED compilations only: a
    WORLD_UNVERIFIED one is a conditional result even when the organ it ran answered NONE."""
    if not isinstance(value, dict) or value.get("schema") not in COMPILE_SCHEMAS:
        return None
    copy = dict(value)
    identity = copy.pop("receipt_id", None)
    if (identity != digest(copy) or value.get("authority_created") is not False or value.get("state") not in states
            or not isinstance(value.get("selected_receipt"), dict)
            or value["selected_receipt"].get("receipt_id") not in value.get("intermediate_receipts", [])):
        return None
    return value


FORMED_SELECTION = "formed_by_capability_genesis"


def _formed_versions(journal) -> set:
    """(capability id, pinned package version) of every installed open-source mechanism Capability Genesis
    registered on this body (``greg.genesis``). A formed mechanism has no BUILTINS entry; it is credited only as
    the identity its own registration pinned."""
    out = set()
    for event in journal.replay("capability.registered"):
        manifest = event.payload.get("manifest") or {}
        if str(manifest.get("provider", "")).startswith("installed:python:") \
                and (event.payload.get("origin") or {}).get("kind") == "package":
            out.add((manifest.get("capability_id"), str((manifest.get("provenance") or {}).get("version"))))
    return out


def _constructed_versions(journal) -> dict:
    """capability id -> pinned version of every construction Capability Genesis registered on this body
    (``greg.recombine``: a ``composed:`` provider with a ``composed`` origin). Its id carries the reduction chain's
    digest, so a construction whose reduction code changed is a different capability and never inherits credit."""
    out = {}
    for event in journal.replay("capability.registered"):
        manifest = event.payload.get("manifest") or {}
        if str(manifest.get("provider", "")).startswith("composed:") \
                and (event.payload.get("origin") or {}).get("kind") == "composed":
            out[manifest.get("capability_id")] = str(manifest.get("version"))
    return out


def _constructed_functions(journal) -> dict:
    """capability id -> the function (``recombine.REDUCTIONS`` key) of every construction Genesis registered here."""
    return {e.payload["manifest"].get("capability_id"): (e.payload.get("origin") or {}).get("function")
            for e in journal.replay("capability.registered")
            if (e.payload.get("origin") or {}).get("kind") == "composed" and e.payload.get("manifest")}


def _constructed(value, constructed):
    """A retained compile receipt that one of this body's constructions answered with its problem-level
    certificate, or None. A construction's answer has no cognitive receipt (``selected_receipt`` is None), so it is
    credited through the compile receipt itself: its identity digest must hold, it creates no authority, it is
    ANSWERED and certified, and the method it names is a construction Genesis registered here. A WORLD_UNVERIFIED
    or abstaining compilation settles nothing, as on every other route."""
    if not isinstance(value, dict) or value.get("schema") not in COMPILE_SCHEMAS:
        return None
    copy = dict(value)
    identity = copy.pop("receipt_id", None)
    if (identity != digest(copy) or value.get("authority_created") is not False or value.get("state") != "ANSWERED"
            or value.get("selected_receipt") is not None
            or value.get("method_or_composition_selected") not in constructed
            or not str(value.get("confidence_type", "")).startswith("certified")):
        return None
    return value


def _constructed_outcome(built, constructed, registration, check, producer, data, event, appraisal):
    """The settled outcome of a construction's answer, under the signed check's identity, or None when the check
    does not bind this receipt (another sensor, producer or input)."""
    if (not check or producer != "cognition.solve" or check["sensor"].get("capability") != producer
            or digest(check["sensor"].get("params", {})) != built["inputs_digest"]):
        return None
    method = built["method_or_composition_selected"]
    cost = built.get("cost") or {}
    return {**_claim_fields(registration, check, built), "receipt": data["receipt"],
            "cognitive_receipt": built["receipt_id"], "method": method, "method_version": constructed[method],
            "answer_version": _answer_version(built),
            "geometry_key": digest({"compiled_geometry": built.get("geometry"),
                                    "subgeometry": built.get("subgeometry"),
                                    "consequence_class": built.get("consequence_class")}),
            "correct": data["passed"], "observation_event": event.event_id, "appraisal_event": appraisal.event_id,
            "cost_usd": float(cost.get("money_usd") or 0.0), "latency": float(built.get("latency_s") or 0.0),
            "causal_credit": "construction: its problem-level certificate, checked independently of its engine",
            "evidence_tier": "locally reobserved and appraised computation; external outcome unproven",
            "authority_created": False, "compile_receipt": built["receipt_id"], "selected_by": "competency_compiler"}


def _known_method(receipt, compiled, builtins, formed) -> bool:
    """The receipt's method is one GREG can credit: a builtin cognitive capability at its manifest version, or,
    for a compiled request the compiler served by a formed mechanism, that mechanism at its pinned version."""
    if compiled is not None and compiled.get("selection_level") == FORMED_SELECTION:
        return (receipt["method"] == compiled.get("method_or_composition_selected")
                and (receipt["method"], receipt["method_version"]) in formed)
    method = builtins.get(receipt["method"], (None,))[0]
    return method is not None and bool(method.cognitive_profile) and method.version == receipt["method_version"]


def _settling_appraisals(journal) -> dict:
    """mission id -> the appraisal under which its observations settle: its latest one, when that is a verified
    success or a verified failure closure (an outcome ledger that heard only successes would score every method by
    its survivors; directive section 11: censored outcomes are not success). Any later other verdict withdraws it.
    A bounded mission's achievement is terminal, so it comes after any failure closure of the same mission: once it
    is recorded, that failure's appraisal no longer settles the mission's observations, and they wait for the
    achievement's own appraisal (TXT-R4-1)."""
    from greg.sop import REQUIRED_CHECKS
    achieved = {e.payload["mission_id"] for e in journal.replay("mission.achieved")}
    latest = {}
    for event in journal.replay("mission.appraised"):
        data = event.payload
        if (data.get("verdict") in ("VERIFIED", "VERIFIED_UNMET")
                and all(data.get("checks", {}).get(k) is True for k in REQUIRED_CHECKS)):
            latest[data["mission_id"]] = event
        else:
            latest.pop(data["mission_id"], None)
    for mid in [m for m, e in latest.items() if e.payload.get("verdict") == "VERIFIED_UNMET" and m in achieved]:
        del latest[mid]
    return latest


def _mission_positions(journal):
    if hasattr(journal, "positions"):
        return journal.positions("mission.")
    return {e.event_id: i for i, e in enumerate(journal.replay("mission."))}


def _closure_scoped_appraisals(journal) -> dict:
    """mission id -> (closures, appraisals) for a bounded mission that closed unmet and was later achieved.

    Each observation belongs to the first closure recorded at or after it: one before a failure closure settles
    under that closure's own VERIFIED_UNMET, one after it waits for the achievement's own VERIFIED. A refuted
    achievement then withdraws only what it claimed, never the failure the appraiser verified (TXT-R5-1), and a
    failure's appraisal never credits the success that followed it (TXT-R4-1). ``closures`` is a list of
    (position, closure event id, settling appraisal or None) in ledger order."""
    from greg.sop import REQUIRED_CHECKS
    achieved = {e.payload["mission_id"]: e for e in journal.replay("mission.achieved")}
    unmet = defaultdict(list)
    for e in journal.replay("mission.unmet"):
        if e.payload["mission_id"] in achieved:
            unmet[e.payload["mission_id"]].append(e)
    if not unmet:
        return {}
    position = _mission_positions(journal)
    verdicts = {}                         # (mission id, closure event id) -> its latest appraisal
    for event in journal.replay("mission.appraised"):
        data = event.payload
        if data["mission_id"] in unmet:
            closure = data.get("closure_event") or achieved[data["mission_id"]].event_id
            verdicts[data["mission_id"], closure] = event

    def settling(mid, closure, wanted):
        event = verdicts.get((mid, closure))
        if event is None or event.payload.get("verdict") != wanted:
            return None
        return event if all(event.payload.get("checks", {}).get(k) is True for k in REQUIRED_CHECKS) else None

    scoped = {}
    for mid, failures in unmet.items():
        closures = [(position[f.event_id], f.event_id, settling(mid, f.event_id, "VERIFIED_UNMET")) for f in failures]
        win = achieved[mid]
        closures.append((position[win.event_id], win.event_id, settling(mid, win.event_id, "VERIFIED")))
        scoped[mid] = sorted(closures)
    return scoped


def _observation_appraisal(journal, settling: dict):
    """The appraisal an observation settles under: its own closure's for a mission that closed unmet and was later
    achieved, otherwise the mission's settling appraisal (``_settling_appraisals``)."""
    scoped = _closure_scoped_appraisals(journal)
    position = _mission_positions(journal) if scoped else {}

    def appraisal(event):
        mid = event.payload.get("mission_id")
        if mid not in scoped:
            return settling.get(mid)
        at = position.get(event.event_id)
        for closure_at, _, appraised in scoped[mid]:
            if at is not None and at <= closure_at:
                return appraised
        return scoped[mid][-1][2]
    return appraisal


def contained_receipts(journal) -> dict:
    """Observation receipts whose measurement a recorded correction impugns and no evidence has requalified
    (``greg.corrections``, S45-A: REPLICATION_FAILED, APPRAISAL_REFUTED, FOUNDER_REJECTED), as receipt -> {cause,
    cause_id, event, path}. An outcome resting on one is withheld from competence, neither credited nor counted wrong;
    ``reconcile`` then closes its settlement once, naming the cause. Other outcomes, of the same method too, still count.
    A body without that module contains nothing."""
    try:
        from greg.corrections import contained_receipts as corrections_contained
    except ImportError:
        return {}
    return corrections_contained(journal) or {}


def measured_outcomes(journal):
    return _measure(journal)[0]


def impugned_identities(journal) -> dict:
    """Claim identity -> the correction that contains any receipt observed for it (S45-A, #270). The outcome is per
    identity, so containing one receipt of an answer withholds the answer, not only that receipt (skeptic P2)."""
    return _measure(journal)[1]


READER_ATTRIBUTION = ("a report counts for or against a reader only when the founder-signed REALIZATION that carried "
                      "it names, in its signed note, the receipt of exactly one reader's observation; GREG does not "
                      "infer the attribution from a value or a source label")


def reader_rulings(journal) -> dict:
    """capability -> what founder-signed resolutions decided about the reports attributed to its readings.

    A reader's observation is a capability receipt (``mission.observed`` naming the capability). The founder turns it
    into a report by signing a REALIZATION whose note names that receipt (``_investigation``'s ``after``); this reads
    the note from the signed body, never from the recorded fact. Each such report is then ruled as ``_world_state``
    rules it for its answer, by the latest resolution naming it: ``refuted`` when that resolution rejected it (an
    invalidation included), ``upheld`` when it accepted it. A later resolution that reverses the ruling reverses the
    count. Unruled reports count for nothing. Read-only; it grants nothing (``READER_ATTRIBUTION``)."""
    if journal is None:
        return {}
    readings = {}                        # observation receipt -> the capability that observed it
    for event in journal.replay("mission.observed"):
        data = event.payload if isinstance(event.payload, dict) else {}
        if data.get("capability") and isinstance(data.get("receipt"), str) and len(data["receipt"]) >= 16:
            readings[data["receipt"]] = data["capability"]
    if not readings:
        return {}
    rulings = _measure(journal)[2]
    if not rulings:
        return {}
    signed = _signed_realizations(journal)
    out: dict = {}
    for event in journal.replay("cognition.realization"):
        data = event.payload
        if data.get("kind") != "objective" or event.event_id not in rulings:
            continue
        note = str(((signed.get(data.get("command_digest")) or {}).get("body") or {}).get("note") or "")
        named = {capability for receipt, capability in readings.items() if receipt in note}
        if len(named) != 1:
            continue                     # no reader named, or more than one: attributed to nobody
        [capability] = named
        row = out.setdefault(capability, {"refuted": 0, "upheld": 0, "reports": []})
        kept = rulings[event.event_id]
        row["upheld" if kept else "refuted"] += 1
        row["reports"].append({"event": event.event_id, "realized": data.get("realized"),
                               "ruling": "accepted" if kept else "rejected"})
    return out


def _measure(journal):
    if journal is None:
        return [], {}, {}
    from .cortex import geometry_key
    from greg.capabilities import BUILTINS
    formed = _formed_versions(journal)
    constructed = _constructed_versions(journal)
    functions = _constructed_functions(journal) if constructed else {}
    world = _world_realizations(journal)
    world_seen = defaultdict(dict)        # claim identity -> objective realizations on any receipt observed for it
    claim_receipts = defaultdict(set)     # claim identity -> the ledger receipts its observations carried
    registrations = {e.payload["mission_id"]: e.payload for e in journal.replay("mission.registered")}
    witnesses = {r.payload["witness_id"]: r.payload for r in journal.ledger.by_type("witness")}
    observations = {}
    appraisal_of = _observation_appraisal(journal, _settling_appraisals(journal))
    contained = contained_receipts(journal)
    impugned = {}                         # claim identity -> the correction containing a receipt observed for it
    rulings = {}                          # objective fact -> kept (True) / rejected (False) by its latest resolution
    for event in journal.replay("mission.observed"):
        data = event.payload
        appraisal = appraisal_of(event)
        if appraisal is None or not data.get("receipt"):
            continue
        cause = contained.get(data["receipt"])
        record = journal.ledger.find(data["receipt"])
        if record is None or record.record_type != "receipt":
            continue
        receipt = record.payload.get("result", {}).get("output")
        compiled = _compiled(receipt)
        built = _constructed(receipt, constructed) if compiled is None else None
        if built is not None:             # a construction's certified answer: credited through its compile receipt
            registration = registrations.get(data["mission_id"], {})
            outcome = _constructed_outcome(
                built, constructed, registration,
                next((c for c in registration.get("spec", {}).get("success_checks", [])
                      if c["check_id"] == data["check_id"]), None),
                witnesses.get(record.payload.get("witness_id"), {}).get("capability"),
                data, event, appraisal)
            if outcome is not None:
                identity = _outcome_identity(outcome)
                if cause:
                    impugned.setdefault(identity, cause)
                    continue
                observations[identity] = outcome
                claim_receipts[identity].add(data["receipt"])
                promise = _promise(built, functions.get(outcome["method"]))
                world_seen[identity].update({e.event_id: e for e in world.get(data["receipt"], {}).values()
                                             if e.payload.get("compile_receipt") == built["receipt_id"]
                                             and promise is not None and _promised(e.payload) == promise})
            continue
        if compiled is not None:
            receipt = compiled["selected_receipt"]
        if (not _valid_receipt(receipt) or receipt["abstention_state"] != "NONE" or
                receipt["evaluator_result"].get("verdict") != "STRUCTURALLY_VERIFIED"):
            continue
        witness = witnesses.get(record.payload.get("witness_id"), {})
        producer = witness.get("capability")
        registration = registrations.get(data["mission_id"], {})
        check = next((c for c in registration.get("spec", {}).get("success_checks", [])
                      if c["check_id"] == data["check_id"]), None)
        if (not _known_method(receipt, compiled, BUILTINS, formed) or
                producer not in ("cognition.solve", receipt["method"]) or not check or
                check["sensor"].get("capability") != producer or
                digest(check["sensor"].get("params", {})) != (compiled or receipt)[
                    "inputs_digest" if compiled else "input_digest"]):
            continue  # an arbitrary adapter's self-labelled receipt is not cognitive competence
        outcome = {**_claim_fields(registration, check, receipt), "receipt": data["receipt"],
                             "cognitive_receipt": receipt["receipt_id"], "method": receipt["method"],
                             "method_version": receipt["method_version"], "geometry_key": geometry_key(ProblemGeometry(**receipt["geometry"])),
                             "correct": data["passed"], "observation_event": event.event_id,
                             "appraisal_event": appraisal.event_id,
                             "cost_usd": receipt["money_cost"], "latency": receipt["latency"],
                             "causal_credit": receipt["causal_credit"],
                             "evidence_tier": "locally reobserved and appraised computation; external outcome unproven",
                             "authority_created": False,
                             **({"compile_receipt": compiled["receipt_id"],
                                 "selected_by": "competency_compiler"} if compiled else {}),
                             **condition_competence.settlement_fields(compiled, check, data["passed"])}
        # Reobservations revise this signed claim; another check/input is not its duplicate.
        if cause:
            impugned.setdefault(_outcome_identity(outcome), cause)
            continue
        observations[_outcome_identity(outcome)] = outcome
    for identity in impugned:             # withheld per answer: an earlier receipt of it does not stand in
        observations.pop(identity, None)
        world_seen.pop(identity, None)
    if world_seen:
        order = _realization_order(journal)
        signed = _signed_realizations(journal)
        resolutions, signed_facts = _resolutions(journal, signed), _signed_facts(journal, signed)
        for identity, events in world_seen.items():
            if identity in observations and events:
                facts = sorted(events.values(), key=lambda e: order[e.event_id])
                state = _world_state(facts, resolutions, claim_receipts[identity], signed_facts)
                rulings.update({fact: False for fact in state["rejected"]})
                rulings.update({fact: True for fact in state["accepted"]})
                settled = _world_settled(observations[identity], state)
                if settled is None:
                    observations.pop(identity)    # a live dispute about one answer: scored as neither
                else:
                    observations[identity] = settled
    return list(observations.values()), impugned, rulings


def competence(journal):
    # Recompute from current evidence instead of trusting a stale settlement cache.
    rows = defaultdict(lambda: {"count": 0, "correct": 0, "cost_usd": 0.0, "latency_seconds": 0.0,
                                "evidence_tier": "local separate-process appraisal"})
    for outcome in measured_outcomes(journal):
        row = rows[outcome["method"], outcome["method_version"], outcome["geometry_key"]]
        row["count"] += 1
        row["correct"] += int(outcome["correct"])
        row["cost_usd"] += outcome["cost_usd"]
        row["latency_seconds"] += outcome["latency"]
    return dict(rows)


def _historical_identity(payload, registrations, observations, journal):
    """Project old records onto claim identities without altering retained bytes.

    Legacy outcome IDs collapsed different inputs. Their exact observation and
    receipt pointers can disambiguate them, even after an appraisal is refuted.
    Unresolvable history retains its old identity and is invalidated, not credited.
    """
    if all(field in payload for field in IDENTITY_FIELDS):
        current = _current_answer_version(payload, journal)
        return _outcome_identity({**payload, "answer_version": current} if current is not None else payload)
    observation = observations.get(payload.get("observation_event"), {})
    registration = registrations.get(observation.get("mission_id"), {})
    check = next((c for c in registration.get("spec", {}).get("success_checks", [])
                  if c["check_id"] == observation.get("check_id")), None)
    record = journal.ledger.find(observation.get("receipt")) if observation.get("receipt") else None
    receipt = record.payload.get("result", {}).get("output") if record is not None and record.record_type == "receipt" else None
    if (check and isinstance(receipt, dict) and registration.get("command_digest") and
            payload.get("mission_id") == observation.get("mission_id") and
            payload.get("receipt") == observation.get("receipt") and
            payload.get("method") == receipt.get("method") and
            payload.get("method_version") == receipt.get("method_version") and
            isinstance(receipt.get("problem_id"), str) and
            digest(check["sensor"].get("params", {})) == receipt.get("input_digest")):
        return _outcome_identity({**payload, **_claim_fields(registration, check, receipt)})
    return payload.get("outcome_id", payload.get("observation_event"))


def _current_answer_version(payload, journal):
    """The answer version the current rule gives a retained construction settlement, re-derived from the compile
    receipt its ledger receipt carries; None when the row has no answer version or its receipt does not hold. A row
    written under an earlier ``_answer_version`` (before S10 dropped the provenance fields) is then the prior of its
    successor, a revision, instead of an orphan that ``reconcile`` invalidates (second review of #219, F1)."""
    if not payload.get("answer_version") or not payload.get("compile_receipt") or not payload.get("receipt"):
        return None
    record = journal.ledger.find(payload["receipt"])
    output = (record.payload.get("result") or {}).get("output") if record is not None and record.record_type == "receipt" else None
    if not isinstance(output, dict) or output.get("receipt_id") != payload["compile_receipt"]:
        return None
    copy = dict(output)
    if copy.pop("receipt_id") != digest(copy):
        return None
    return _answer_version(output)


def reconcile(journal):
    # Append revisions/invalidation. Never silently rewrite historical credit.
    registrations = {e.payload["mission_id"]: e.payload for e in journal.replay("mission.registered")}
    observations = {e.event_id: e.payload for e in journal.replay("mission.observed")}
    outcomes = measured_outcomes(journal)
    measured_ids = {_outcome_identity(o) for o in outcomes}
    every = journal.replay("cognition.settled")
    superseded = {e.payload.get("supersedes") for e in every}          # a merge closure supersedes its shadow too
    settled = [e for e in every if not e.payload.get("merged_into")]
    current, heads = {}, defaultdict(list)
    for event in settled:
        payload = event.payload
        stored = _outcome_identity(payload) if all(f in payload for f in IDENTITY_FIELDS) else None
        # re-derive the answer version only where the stored identity is not measured now (review of #221, F1-b)
        identity = (stored if stored in measured_ids else
                    _historical_identity(payload, registrations, observations, journal))
        identity = identity if identity is not None else event.event_id
        current[identity] = event
        if event.event_id not in superseded and not payload.get("invalidated"):
            heads[identity].append(event)
    # A construction settled before claims named their answer was keyed by its signed claim alone; its successor
    # is the answer-versioned outcome of that claim, which supersedes it instead of appearing beside it.
    legacy = {_base_identity(e.payload): (identity, e) for identity, e in current.items()
              if e.payload.get("compile_receipt") and "answer_version" not in e.payload
              and all(field in e.payload for field in IDENTITY_FIELDS)}
    measured, succeeded, final = {}, set(), {}
    for outcome in outcomes:
        identity = _outcome_identity(outcome)
        outcome = {**outcome, "outcome_id": identity, "evidence_class": "validated_local_computation", "invalidated": False}
        measured[identity] = outcome
        prior = current.get(identity)
        if outcome.get("answer_version") and _base_identity(outcome) in legacy:
            old_identity, legacy_event = legacy[_base_identity(outcome)]
            succeeded.add(old_identity)       # on every pass, so a later pass never invalidates it (review, S5)
            if prior is None:
                prior = legacy_event
        if prior is None or digest({k:v for k,v in prior.payload.items() if k != "supersedes"}) != digest(outcome):
            written = journal.record("cognition.settled", {**outcome, "supersedes": prior.event_id if prior else None},
                                     key=[identity, "revision", digest(outcome), prior.event_id if prior else None],
                                     causal_parent=outcome["observation_event"])
            if getattr(written, "event_id", None):
                final[identity] = written.event_id
    # Chains that an earlier answer-version rule kept apart and the current rule merges (one answer re-observed across
    # an engine-label change, or a body whose earlier pass wrote the new row before invalidating the old head): every
    # live head but the identity's current row is closed, saying so, so no second live row outlasts the claim (review
    # of #221, F1-a; round 3, F1-r3-1). A measured claim's duplicate is merged into this pass's final row (F1-r3-2);
    # an unmeasured claim's is invalidated with it. Merged rows are kept and never read as the claim's settlement.
    for identity, chain_heads in heads.items():
        keep = current[identity].event_id
        for shadow in chain_heads:
            if shadow.event_id == keep:
                continue
            if identity in measured:
                journal.record("cognition.settled", {
                    **shadow.payload, "invalidated": True, "supersedes": shadow.event_id,
                    "merged_into": final.get(identity, keep),
                    "reason": "merged: the same answer under the current answer-version rule; its settlement "
                              "continues in the merged chain"}, key=[identity, "merged", shadow.event_id],
                    causal_parent=shadow.event_id)
            else:
                journal.record("cognition.settled", {
                    **shadow.payload, "invalidated": True, "supersedes": shadow.event_id,
                    "reason": "current appraisal no longer supports competence; a duplicate chain of the claim, "
                              "history retained"}, key=[identity, "invalidate", shadow.event_id],
                    causal_parent=shadow.event_id)
    contained = contained_receipts(journal) if current else {}
    impugned = impugned_identities(journal) if contained else {}
    for identity, prior in current.items():
        if identity not in measured and identity not in succeeded and not prior.payload.get("invalidated"):
            cause = impugned.get(identity) or contained.get(prior.payload.get("receipt"))
            revision = {**prior.payload, "invalidated": True, "supersedes": prior.event_id,
                        "reason": "current appraisal no longer supports competence; history retained"}
            if cause:      # withheld, not wrong: the evidence it rests on was impugned by a recorded correction
                revision.update(reason=f"withheld: the evidence it rests on was invalidated ({cause['cause']}, "
                                       f"{cause.get('event')}); neither credited nor counted wrong; history retained",
                                contained_by={k: cause.get(k) for k in ("cause", "cause_id", "event")})
            journal.record("cognition.settled", revision, key=[identity, "invalidate", prior.event_id], causal_parent=prior.event_id)


def decisions_to_recheck(journal) -> list[dict]:
    """Compile decisions made while evidence that a resolution later rejected was in force.

    Dependency-aware memory for corrections: a founder-signed resolution rejects facts, and every compile receipt
    retained between the earliest rejected fact and the resolution, that considered the affected method, rested on
    settled competence that no longer holds. It is listed with why, until a later compile of the same problem
    exists. Read-only: it recompiles nothing and changes no decision; the time comparison uses the retained UTC
    stamps of the ledger and the journal."""
    if journal is None:
        return []
    facts = {e.event_id: e for e in journal.replay("cognition.realization") if e.payload.get("kind") == "objective"}
    windows = []
    for resolution in _resolutions(journal):
        data = resolution.payload
        rejected = [facts[f] for f in data.get("resolves", []) if f != data.get("accept") and f in facts]
        if rejected:
            windows.append({"method": rejected[0].payload.get("method"), "resolution": resolution.event_id,
                            "start": min(e.occurred_at for e in rejected), "end": resolution.occurred_at,
                            "rejected": sorted(e.event_id for e in rejected)})
    if not windows:
        return []
    compiles = [r for r in journal.ledger.by_type("receipt")
                if isinstance((r.payload.get("result") or {}).get("output"), dict)
                and r.payload["result"]["output"].get("schema") in COMPILE_SCHEMAS]
    out = []
    for record in compiles:
        output = record.payload["result"]["output"]
        considered = set(output.get("methods_considered") or []) | {output.get("method_or_composition_selected")}
        hits = [w for w in windows if w["method"] in considered and w["start"] <= record.ts_utc <= w["end"]
                and not any(r.payload["result"]["output"].get("problem_id") == output.get("problem_id")
                            and r.ts_utc > w["end"] for r in compiles)]
        if hits:                          # one row per decision, however many resolutions touched its evidence
            out.append({"receipt": record.hash, "problem_id": output.get("problem_id"),
                        "selected": output.get("method_or_composition_selected"),
                        "affected_methods": sorted({w["method"] for w in hits}),
                        "rejected_events": sorted({f for w in hits for f in w["rejected"]}),
                        "resolution_events": sorted({w["resolution"] for w in hits}),
                        "why": "decided while settled outcomes of the affected method included reports a "
                               "founder-signed resolution later rejected",
                        "recheck_by": "recompile the problem under current evidence (a new signed mission)",
                        "authority_created": False})
    return out


def receipt_links(journal) -> dict:
    """outcome_link and later_appraisal for every settled receipt, as a projection of the canonical journal.

    A receipt is immutable once its identity digest is taken, so its own ``outcome_link`` / ``later_appraisal``
    fields stay as issued; the link lives here, keyed by the cognitive receipt and, for a compiled request, by the
    compile receipt too. The latest settlement decides; an invalidated one links its invalidation. A merge closure
    (F1-a) links its receipts to the chain it merged into, followed to that chain's latest row, so a merged chain's
    receipt reads the claim's current settlement (round 3, R3-N33)."""
    events = journal.replay("cognition.settled")
    by_id = {e.event_id: e for e in events}
    successor = {}
    for event in events:
        if event.payload.get("supersedes"):
            successor[event.payload["supersedes"]] = event.event_id

    def latest(event_id):
        seen = set()
        while event_id in successor and event_id not in seen:
            seen.add(event_id)
            event_id = successor[event_id]
        return by_id.get(event_id)

    def link_of(event):
        data = event.payload
        return {"outcome_link": event.event_id, "later_appraisal": data.get("appraisal_event"),
                "correct": data.get("correct"), "invalidated": bool(data.get("invalidated")),
                "method": data.get("method"), "method_version": data.get("method_version")}

    links = {}
    for event in events:
        data = event.payload
        target = latest(data["merged_into"]) if data.get("merged_into") else None
        link = link_of(target if target is not None else event)
        for key in (data.get("cognitive_receipt"), data.get("compile_receipt")):
            if key:
                links[key] = link
    return links


REALIZATION_SOURCES = ("sensor_observation", "external_record", "founder_reported")
MIN_CALIBRATION_N = 20

# The objective each construction's answer promises (``recombine`` certify outputs): field and sense. A function
# absent here, or an answer with no finite value in that field (an impossible deadline), promises nothing realizable.
OBJECTIVES = {"selection.closure": ("profit", "max"), "selection.budgeted": ("profit", "max"),
              "assignment.staffing": ("staffed", "max"), "assignment.matching": ("size", "max"),
              "project.crash": ("cost", "min")}
# Declared before any outcome and never set per realization: the world fell short of the promise when the realized
# objective is worse than the promised one by more than this fraction of |promised| (at least this much absolute).
REALIZATION_RELATIVE_TOLERANCE = 0.05


def _finite(value) -> bool:
    return type(value) in (int, float) and value == value and abs(value) != float("inf")


def _promise(built, function) -> tuple | None:
    """(objective field, sense, promised value) a construction's certified answer commits to, or None."""
    spec = OBJECTIVES.get(function)
    result = built.get("result") if isinstance(built.get("result"), dict) else {}
    if spec is None or result.get("feasible") is False or not _finite(result.get(spec[0])):
        return None
    return spec[0], spec[1], result[spec[0]]


def _promised(fact) -> tuple:
    return fact.get("objective"), fact.get("sense"), fact.get("promised")


def realization_tolerance(promised) -> float:
    return REALIZATION_RELATIVE_TOLERANCE * max(abs(promised), 1.0)


def world_met(promised, realized, sense) -> bool:
    """Whether the world kept the answer's promise. Wrong in the world means the realized objective is worse than
    promised by more than the declared tolerance (below it for a maximum, above it for a minimum); doing better is
    not a failure. It is evidence about the method on this geometry, not proof the certificate was false: the
    certificate proves the answer from the declared inputs, and the world can still disagree with those inputs."""
    tolerance = realization_tolerance(promised)
    return realized >= promised - tolerance if sense == "max" else realized <= promised + tolerance


def _world_realizations(journal) -> dict:
    """ledger receipt -> {event id: objective realization fact} (``record_realization`` on a construction)."""
    out = defaultdict(dict)
    for event in journal.replay("cognition.realization"):
        if event.payload.get("kind") == "objective":
            out[event.payload["receipt"]][event.event_id] = event
    return out


# Source labels a resolution may accept: a reporter's declaration that the value came from an observation or a record
# outside the reports themselves. GREG does not verify that declaration: ``source`` is whatever the REALIZATION
# command said, so this narrows which reports are eligible, it never makes one verified. A founder-reported value
# is evidence that the founder reported it; a signature proves who said it, not that it is true.
DECLARED_INDEPENDENT_SOURCES = ("sensor_observation", "external_record")
SOURCE_INDEPENDENCE = "declared by the reporter, not verified by GREG"
# The knowledge state of one answer's world outcome. Every fact stays on the record in every state.
WORLD_STATES = ("unreported", "reported", "verdict_concordant", "disputed", "adjudicated", "invalidated")


def _realization_order(journal) -> dict:
    """event id -> position in journal order. Event ids are random (uuid4), so order is never read from them."""
    return {e.event_id: i for i, e in enumerate(journal.replay("cognition.realization"))}


# _signed_realizations memo: ledger -> (records seen, hash of the last one, the verified REALIZATIONs), refreshed
# only when a founder record lands, as goal_gravity._decisions is (second review of #219, F8)
_SIGNED: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()


def _signed_realizations(journal) -> dict:
    """digest -> {body, issued_at, principal} of every REALIZATION command whose retained envelope verifies under
    this body's founder keys (``goal_gravity.founder_facts``: re-derived from the ledger, never trusted from a bare
    ``command.accepted`` record) and that the founder, not a delegated device, signed (F6). A journal with no
    verifiable ledger yields none."""
    try:
        from greg.founder import accepted_body
        from greg.goal_gravity import _founder_record, founder_facts
        ledger = journal.ledger
        records = ledger.records
        cached = _SIGNED.get(ledger)
        if cached is not None:
            seen, tail, out = cached
            if 0 < seen <= len(records) and records[seen - 1].hash == tail \
                    and not any(_founder_record(r) for r in records[seen:]):
                _SIGNED[ledger] = (len(records), records[-1].hash, out)
                return out
        seen, tail = len(records), (records[-1].hash if records else None)
        commands = {d: c for d, c in founder_facts(ledger).signed.items() if c["kind"] == "REALIZATION"}
    except Exception:                     # no body ledger (a bare projection): nothing is signed
        return {}
    out = {d: {"body": accepted_body(c) or {}, "issued_at": str((c.get("envelope") or {}).get("issued_at") or ""),
               "principal": c.get("principal")} for d, c in commands.items() if c.get("principal") == "founder"}
    if seen:
        _SIGNED[ledger] = (seen, tail, out)
    return out


def _instant(issued_at):
    """A signed issued_at as an instant, so stamps that print differently (a whole second has no fraction) still
    order by time, not as strings (F4). An unreadable stamp sorts first; a verified envelope always has one."""
    from greg.founder import instant
    try:
        return instant(issued_at)
    except Exception:
        from datetime import datetime, timezone
        return datetime.min.replace(tzinfo=timezone.utc)


def _signed_body_matches(fact_payload, body, fields) -> bool:
    return isinstance(body, dict) and all(body.get(f) == fact_payload.get(f) for f in fields)


def _resolutions(journal, signed=None) -> list:
    """Founder-signed resolutions, ordered by when the founder signed them (then journal order): realization facts
    of kind ``resolution`` whose command digest names a verified REALIZATION envelope whose signed body is this
    resolution (same receipt, resolves and accept), at most one per signed command. One written any other way,
    or carrying the digest of another signed command, resolves nothing (review of #210, S1); an older-signed
    resolution delivered later never overrides a newer one (S4)."""
    signed = _signed_realizations(journal) if signed is None else signed
    seen, out = set(), []
    for position, event in enumerate(journal.replay("cognition.realization")):
        data = event.payload
        command = signed.get(data.get("command_digest"))
        if (data.get("kind") != "resolution" or command is None or data["command_digest"] in seen
                or not _signed_body_matches(data, command["body"], ("receipt", "resolves", "accept"))):
            continue
        seen.add(data["command_digest"])
        out.append((_instant(command["issued_at"]), position, event))
    return [event for _, _, event in sorted(out, key=lambda item: (item[0], item[1]))]


def _signed_facts(journal, signed=None) -> set:
    """Event ids of objective facts carried by a verified REALIZATION envelope whose signed body is that report
    (receipt, realized, source). Only these are eligible to be accepted by a resolution (review of #210, S9)."""
    signed = _signed_realizations(journal) if signed is None else signed
    return {e.event_id for e in journal.replay("cognition.realization")
            if e.payload.get("kind") == "objective" and e.payload.get("command_digest") in signed
            and _signed_body_matches(e.payload, {"source": "founder_reported",       # Body.apply's default (F7)
                                                 **signed[e.payload["command_digest"]]["body"]},
                                     ("receipt", "realized", "source"))}


def _world_state(facts: list, resolutions: list, receipts, signed_facts=frozenset()) -> dict:
    """The knowledge state of one answer's world outcome, from its objective facts (journal order) and the
    founder-signed resolutions.

    A resolution counts for this answer when it was made on one of the answer's receipts, names only facts about
    this answer, and accepts either nothing (it invalidates the facts it names) or one of them that a verified
    founder-signed REALIZATION carried (``signed_facts``) and whose reporter declared an independent source
    (``DECLARED_INDEPENDENT_SOURCES``; the declaration is not verified). ``resolutions`` come ordered by signing
    time (``_resolutions``). Each fact is ruled by the latest such resolution that names it, so a correction can
    itself be corrected, and a later resolution never revives a fact it does not name. Rejected facts are kept and
    listed; they stop counting.

    unreported: no fact. reported: one value. adjudicated: one value left, held by a fact a resolution accepted
    (an invalidation that leaves an unaccepted report standing adjudicates nothing). invalidated: every
    fact was rejected (the answer awaits a new report). verdict_concordant: the live values differ but every one of
    them gives the same verdict under the declared tolerance, so which is true cannot change competence. disputed:
    the live values give different verdicts: scored as neither until resolved."""
    by_id = {e.event_id: e for e in facts}
    applied, ruling = None, {}            # fact -> True (kept) / False (rejected), by the latest resolution naming it
    for event in resolutions:
        data = event.payload
        named, accept = data.get("resolves") or [], data.get("accept")
        if (data.get("receipt") in receipts and named and set(named) <= set(by_id)
                and (accept is None or (accept in named and accept in signed_facts
                                        and by_id[accept].payload.get("source") in DECLARED_INDEPENDENT_SOURCES))):
            applied = event
            ruling.update({fact: fact == accept for fact in named})
    rejected = {fact for fact, kept in ruling.items() if not kept}
    accepted = {fact for fact, kept in ruling.items() if kept}
    live = [e for e in facts if e.event_id not in rejected]
    values = sorted({e.payload["realized"] for e in live if _finite(e.payload.get("realized"))})
    state = {"live": live, "rejected": sorted(rejected), "accepted": sorted(accepted), "values": values,
             "sources": {e.event_id: e.payload.get("source") for e in facts},
             "resolution": applied.event_id if applied is not None else None}
    if not facts:
        return {**state, "state": "unreported"}
    if not values:
        return {**state, "state": "invalidated"}
    if len(values) == 1:
        held_by_acceptance = any(e.event_id in accepted for e in live)
        return {**state, "state": "adjudicated" if held_by_acceptance else "reported"}
    objective, sense, promised = _promised(live[0].payload)
    verdicts = {world_met(promised, v, sense) for v in values}
    return {**state, "state": "verdict_concordant" if len(verdicts) == 1 else "disputed"}


def _world_settled(outcome, state) -> dict | None:
    """The construction outcome as the world settled it; None while its outcome is disputed (scored as neither).

    For competence the world verdict supersedes the certificate's: ``correct`` is true only when the answer passed
    its signed check and the world kept its promise. Both stay on the record (``certificate_correct``, ``world``).
    An unreported or invalidated answer keeps its certificate-only outcome; an invalidated one says so."""
    if state["state"] == "disputed":
        if not outcome["correct"]:        # the signed check failed: wrong whatever the world value (review, S6)
            return {**outcome, "world": {"state": "disputed", "scored": "wrong: the signed check failed, so no "
                                         "reported world value can make the answer right"}}
        return None
    if state["state"] == "unreported":
        return outcome
    if state["state"] == "invalidated":
        return {**outcome, "world": {"state": "invalidated", "rejected_events": state["rejected"],
                                     "resolution_event": state["resolution"]}}
    live = state["live"]
    first = live[0]
    objective, sense, promised = _promised(first.payload)
    values = state["values"]
    met = world_met(promised, values[0], sense)
    realized = values[0] if len(values) == 1 else None
    sources = sorted({e.payload["source"] for e in live})
    return {**outcome, "correct": bool(outcome["correct"] and met), "certificate_correct": outcome["correct"],
            "world": {"state": state["state"], "objective": objective, "sense": sense, "promised": promised,
                      "realized": realized, **({"realized_values": values} if realized is None else {}),
                      "tolerance": realization_tolerance(promised), "met": met, "source": first.payload["source"],
                      "realization_events": sorted(e.event_id for e in live),
                      **({"rejected_events": state["rejected"], "resolution_event": state["resolution"]}
                         if state["resolution"] else {})},
            "evidence_tier": f"realized objective bound to the receipt ({', '.join(sources)}); the certificate "
                             "was checked locally"
                             + ("; a founder-signed resolution accepted a report whose source is "
                                f"{SOURCE_INDEPENDENCE}" if state["state"] == "adjudicated" else "")
                             + ("; the reported values differ but agree on the verdict"
                                if state["state"] == "verdict_concordant" else "")}


def _record_objective(journal, *, receipt, built, realized, source, note, command_digest) -> dict:
    """One fact per report. A repeat of a live report (same receipt, source and value) returns the fact already kept
    when the call is unsigned, or when that fact carries this command or is itself a signed fact; a signed report is
    never absorbed by an unsigned fact, so it is kept as its own (review of #221, F5). The same value under another
    source label is kept as corroboration; a different value is kept as a conflict; a value that only matches a
    rejected fact is a new report. ``_world_state`` decides what the facts do to the claim."""
    promise = _promise(built, _constructed_functions(journal).get(built["method_or_composition_selected"]))
    if promise is None:
        raise ValueError("this construction's answer promises no realizable objective")
    objective, sense, promised = promise
    if not _finite(realized):
        raise ValueError(f"realized takes one finite number: the realized {objective} the answer promised")
    if source not in REALIZATION_SOURCES:
        raise ValueError(f"source is one of {list(REALIZATION_SOURCES)}")
    payload = {"receipt": receipt, "kind": "objective", "compile_receipt": built["receipt_id"],
               "method": built["method_or_composition_selected"], "objective": objective, "sense": sense,
               "promised": promised, "realized": realized, "tolerance": realization_tolerance(promised),
               "tolerance_rule": f"{REALIZATION_RELATIVE_TOLERANCE} x max(|promised|, 1), declared in code",
               "met": world_met(promised, realized, sense), "source": source, "note": str(note)[:300],
               "authority_created": False, **({"command_digest": command_digest} if command_digest else {})}
    existing = [e for e in journal.replay("cognition.realization")
                if e.payload.get("kind") == "objective" and e.payload.get("receipt") == receipt]
    signed = _signed_realizations(journal)
    ruling = {}
    for resolution in _resolutions(journal, signed):
        ruling.update({f: f == resolution.payload.get("accept") for f in resolution.payload.get("resolves") or []})
    live = [e for e in existing if ruling.get(e.event_id, True)]
    signed_facts = _signed_facts(journal, signed) if command_digest else set()
    # A repeat of a live report is idempotent, but a signed report is never absorbed by an unsigned fact with the
    # same source and value (an in-process write, or a fact whose command never reached acceptance): it is kept as
    # its own fact, so it can be accepted (second review of #219, F5).
    same = next((e for e in live if e.payload.get("source") == source and e.payload.get("realized") == realized
                 and (not command_digest or e.payload.get("command_digest") == command_digest
                      or e.event_id in signed_facts)), None)
    if same is not None:
        return same.payload
    # Each new report is its own fact, keyed by source and value (review of #210, S3): a value that matches a rejected
    # fact, or one reported under another source label, is recorded, never deduplicated away.
    key = receipt if not existing else [receipt, "fact", source, repr(realized), len(existing),
                                        *([command_digest] if command_digest else [])]
    agreeing = next((e for e in live if e.payload.get("realized") == realized), None)
    differing = next((e for e in live if e.payload.get("realized") != realized), None)
    payload = {**payload, **({"corroborates": agreeing.event_id} if agreeing is not None else {}),
               **({"conflicts_with": differing.event_id} if differing is not None else {})}
    journal.record("cognition.realization", payload, key=key, sensitivity="confidential")
    return payload


def _claim_facts(seen, world) -> list:
    """The objective facts about one claim's answer, from every receipt that carried it (journal order kept by the
    caller): a fact counts only when it was recorded on that receipt for that compile receipt and promise."""
    return [e for receipt, built, promise, *_ in seen for e in world.get(receipt, {}).values()
            if _promised(e.payload) == promise and e.payload.get("compile_receipt") == built["receipt_id"]]


def record_resolution(journal, *, receipt: str, resolves, accept, note: str, command_digest: str | None,
                      issued_at: str | None = None) -> dict:
    """Resolve a disputed world outcome of one construction answer: a founder-signed, traceable correction.

    ``resolves`` names the recorded facts the resolution rules on, all about the answer carried by ``receipt``.
    ``accept`` is one of them whose reporter declared an independent source (``DECLARED_INDEPENDENT_SOURCES``: the
    label is the reporter's, never verified, so this restricts eligibility and proves nothing), or None, which
    invalidates every named fact (the answer then awaits a new report). An accepting resolution must name every
    live fact whose value differs from the accepted one, or the dispute would stay open behind it. ``note`` states
    the basis. Nothing is deleted: rejected facts stay on the record and stop counting. Only a founder-signed
    REALIZATION command carries it (``command_digest``); settlement ignores one written any other way.

    Resolutions take effect in the order the founder signed them (``issued_at``, then journal order). One signed
    before a resolution already recorded that names any of the same facts is refused with the reason, never applied
    as a silent no-op, so for each fact the resolutions naming it replay in the order they were checked in (second
    review of #219, F4). An equal stamp is accepted: journal order then puts it last, so it takes effect (review of
    #221, G4-d)."""
    if not command_digest:
        raise ValueError("a resolution is a founder-signed REALIZATION command")
    if not isinstance(note, str) or not note.strip():
        raise ValueError("a resolution states its basis in note: what record decides it")
    if (not isinstance(resolves, list) or not resolves or len(set(resolves)) != len(resolves)
            or not all(isinstance(x, str) for x in resolves)):
        raise ValueError("resolves names one or more distinct realization events")
    record = journal.ledger.find(receipt)
    retained = (record.payload.get("result", {}).get("output") if record is not None and
                record.record_type == "receipt" else None)
    constructed = _constructed_versions(journal)
    built = _constructed(retained, constructed) if _compiled(retained) is None else None
    if built is None:
        raise ValueError("resolutions bind only to a certified construction answer")
    world = _world_realizations(journal)
    claim = next((seen for seen in _construction_claims(journal, constructed, _constructed_functions(journal)).values()
                  if receipt in {r for r, *_ in seen}), None)
    if claim is None:
        raise ValueError("no signed check observed this answer, so it has no settled outcome to resolve")
    facts = {e.event_id: e for e in _claim_facts(claim, world)}
    if set(resolves) - set(facts):
        raise ValueError("resolves names only realization facts recorded about this answer")
    signed = _signed_realizations(journal)
    signed_facts = _signed_facts(journal, signed)
    resolutions = _resolutions(journal, signed)
    own = issued_at or (signed.get(command_digest) or {}).get("issued_at")
    if own:
        for prior in resolutions:
            overlap = sorted(set(prior.payload.get("resolves") or []) & set(resolves))
            prior_at = signed[prior.payload["command_digest"]]["issued_at"]
            if overlap and prior.payload["command_digest"] != command_digest and _instant(prior_at) > _instant(own):
                # the instruction first: the rejection record keeps 500 characters and the ingest result 300 (G4-b)
                raise ValueError(f"sign a new resolution if still wanted: this one, signed at {own}, would never take "
                                 f"effect, because a resolution signed later ({prior_at}, event {prior.event_id}) "
                                 f"already rules on {len(overlap)} of its facts, first {overlap[0]}. If a clock was "
                                 "off (the verifier accepts envelopes up to 5 minutes ahead), sign after that time")
    order = _realization_order(journal)   # once, not per fact (F8)
    current = _world_state(sorted(facts.values(), key=lambda e: order[e.event_id]),
                           resolutions, {r for r, *_ in claim}, signed_facts)
    if accept is None:
        # an invalidation must name every live report: one that leaves a report standing would turn that
        # report, never accepted, into the answer's outcome (review of #210, S2)
        standing = [e.event_id for e in current["live"] if e.event_id not in resolves]
        if standing:
            raise ValueError(f"an invalidation names every live report about this answer; still standing: {standing}")
    else:
        if accept not in resolves:
            raise ValueError("accept is one of the facts the resolution names")
        if facts[accept].payload.get("source") not in DECLARED_INDEPENDENT_SOURCES:
            raise ValueError(f"a resolution accepts only a report declared as an independent source "
                             f"({', '.join(DECLARED_INDEPENDENT_SOURCES)}): a signed report proves who reported it, not "
                             "that it is true")
        if accept not in signed_facts:
            raise ValueError("a resolution accepts only a report a verified founder-signed REALIZATION carried")
        kept = facts[accept].payload["realized"]
        unnamed = [e.event_id for e in current["live"] if e.event_id not in resolves and e.payload["realized"] != kept]
        if unnamed:
            raise ValueError(f"name every live report that disagrees with the accepted one: {unnamed}")
    payload = {"receipt": receipt, "kind": "resolution", "compile_receipt": built["receipt_id"],
               "answer_version": _answer_version(built), "resolves": list(resolves), "accept": accept,
               "note": note[:300], "command_digest": command_digest, "authority_created": False}
    key = [receipt, "resolution", sorted(resolves), accept, command_digest]
    kept_event = journal.retained("cognition.realization", key)
    if kept_event is not None:
        return kept_event.payload
    journal.record("cognition.realization", payload, key=key, sensitivity="confidential")
    return payload


def record_realization(journal, *, receipt: str, realized, source: str, note: str = "",
                       command_digest: str | None = None) -> dict:
    """Bind the realized values of a forecast to the ledger receipt that carried it (one fact per receipt).

    ``receipt`` is the ledger hash of the action receipt whose output is the cognitive receipt; ``realized`` is
    one finite number per forecast horizon step, observed after the forecast was made. The source is labelled,
    never upgraded: a founder-reported value is evidence of that report, not a sensor reading. No authority.

    On a construction's certified answer (``_constructed``) ``realized`` is one finite number instead: the realized
    value of the objective the answer promised (``OBJECTIVES``), scored by ``world_met`` and settled once per receipt
    as that method's world outcome on its geometry (``measured_outcomes``)."""
    record = journal.ledger.find(receipt)
    retained = (record.payload.get("result", {}).get("output") if record is not None and
                record.record_type == "receipt" else None)
    cognitive, compiled = _forecast_of(retained)
    if cognitive is None:
        built = _constructed(retained, _constructed_versions(journal))
        if built is None:
            raise ValueError("realizations bind only to a retained, valid, unrefuted forecast receipt or a "
                             "certified construction answer")
        return _record_objective(journal, receipt=receipt, built=built, realized=realized, source=source,
                                 note=note, command_digest=command_digest)
    horizon = len(cognitive["output"]["point"])
    if (not isinstance(realized, list) or len(realized) != horizon
            or not all(type(v) in (int, float) and v == v and abs(v) != float("inf") for v in realized)):
        raise ValueError(f"realized takes {horizon} finite numbers, one per forecast horizon step")
    if source not in REALIZATION_SOURCES:
        raise ValueError(f"source is one of {list(REALIZATION_SOURCES)}")
    payload = {"receipt": receipt, "cognitive_receipt": cognitive["receipt_id"], "realized": list(realized),
               "source": source, "note": str(note)[:300], "authority_created": False,
               **({"compile_receipt": compiled["receipt_id"]} if compiled else {}),
               **({"command_digest": command_digest} if command_digest else {})}
    journal.record("cognition.realization", payload, key=receipt, sensitivity="confidential")
    return payload


USABLE_STATES = ("NONE", "WORLD_UNVERIFIED")   # an answered forecast, or the conditional high-consequence one


def _forecast_receipt(cognitive) -> bool:
    """A retained, valid receipt whose forecast was answered: a refuted, timed-out or abstained receipt keeps its
    output for audit only and is never scored."""
    return (_valid_receipt(cognitive) and cognitive.get("abstention_state") in USABLE_STATES
            and isinstance((cognitive.get("output") or {}).get("quantiles"), dict))


COMPILED_FORECAST_STATES = ("ANSWERED", "WORLD_UNVERIFIED")     # the compile states of USABLE_STATES answers


def _forecast_of(retained) -> tuple:
    """(forecast receipt, compile receipt or None) for a retained receipt, else (None, None). A forecast made
    through the Competency Compiler is the selected method's own receipt inside the compile receipt: it is
    scored as that method's forecast, and the compile receipt is kept as the link."""
    compiled = _compiled(retained, COMPILED_FORECAST_STATES)
    cognitive = compiled["selected_receipt"] if compiled is not None else retained
    if not _forecast_receipt(cognitive):
        return None, None
    return cognitive, compiled


def _forecast_identity(cognitive) -> tuple:
    """One forecast is one (method, version, inputs): re-running it mints a new receipt id (latency is part of
    the receipt), never a new observation."""
    return cognitive["method"], cognitive["method_version"], cognitive["input_digest"]


def _construction_claims(journal, constructed, functions) -> dict:
    """claim identity -> [(ledger receipt, compile receipt, promise, mission id, check passed, observation event)], in observation order, for every observation
    ``measured_outcomes`` would credit to a construction once its mission is appraised (the same identity, from
    ``_constructed_outcome``). A construction answer no signed check observed is in no claim: a realization bound to
    it is recorded but never settles."""
    registrations = {e.payload["mission_id"]: e.payload for e in journal.replay("mission.registered")}
    witnesses = {r.payload["witness_id"]: r.payload for r in journal.ledger.by_type("witness")}
    claims = defaultdict(list)
    for event in journal.replay("mission.observed"):
        data = event.payload
        record = journal.ledger.find(data["receipt"]) if data.get("receipt") else None
        if record is None or record.record_type != "receipt":
            continue
        retained = (record.payload.get("result") or {}).get("output")
        built = _constructed(retained, constructed) if _compiled(retained) is None else None
        if built is None:
            continue
        registration = registrations.get(data.get("mission_id"), {})
        check = next((c for c in registration.get("spec", {}).get("success_checks", [])
                      if c["check_id"] == data.get("check_id")), None)
        outcome = _constructed_outcome(built, constructed, registration, check,
                                       witnesses.get(record.payload.get("witness_id"), {}).get("capability"),
                                       data, event, SimpleNamespace(event_id=None))
        promise = _promise(built, functions.get(built["method_or_composition_selected"]))
        if outcome is not None and promise is not None:
            claims[_outcome_identity(outcome)].append((record.hash, built, promise, data["mission_id"],
                                                        bool(data.get("passed")), event))
    return claims


def _terminal_missions(journal) -> set:
    """Missions that will never close again: achieved, abandoned or superseded."""
    return ({e.payload["mission_id"] for e in journal.replay("mission.achieved")}
            | {e.payload["mission_id"] for e in journal.replay("mission.lifecycle")
               if e.payload.get("state") in ("ABANDONED", "SUPERSEDED")})


def _awaiting_appraisal(journal) -> set:
    """Missions with a closure no appraisal has judged yet: an achievement with no appraisal of its own (one that
    names no closure_event, as ``Body._close_out`` judges it; an appraisal of an earlier failure or hold names that
    closure, TXT-R4-1), or a held or unmet closure no ``mission.appraised`` names. The body appraises these on a later
    tick."""
    own = {e.payload["mission_id"] for e in journal.replay("mission.appraised") if not e.payload.get("closure_event")}
    judged = {e.payload.get("closure_event") for e in journal.replay("mission.appraised")}
    return ({e.payload["mission_id"] for e in journal.replay("mission.achieved") if e.payload["mission_id"] not in own}
            | {e.payload["mission_id"] for kind in ("mission.held", "mission.unmet") for e in journal.replay(kind)
               if e.event_id not in judged})


def _unsettled_why(verdict, terminal, awaiting=False) -> str:
    """Why a mission's answers earn no competence, said as it is (review of #221, F7-a, F7-b; round 3, G4F7-3)."""
    if awaiting:
        return "pending: a closure of this mission awaits appraisal, so nothing is credited until that appraisal settles"
    if terminal:
        return ("final: the mission ended (abandoned or superseded) without an appraisal, so nothing is credited "
                "for this answer"
                if verdict is None else
                f"final: the mission is closed and its latest appraisal ({verdict}) settles nothing, so nothing is "
                "credited for this answer")
    if verdict is None:
        return "pending: the mission has no closure yet, so nothing is credited until one is appraised"
    return (f"none: the mission's latest appraisal ({verdict}) settles nothing, so nothing is credited until a new "
            "closure is appraised")


def _investigation(identity, seen, state, mission_id, receipts, signed_facts=frozenset(), settles=True,
                   unsettled_why=None, observers=None) -> dict:
    """A disputed world outcome as actionable work: what is disputed, what evidence would decide it, and whether a
    resolution can be prepared now from evidence already on the record. It prepares; it never signs or applies."""
    live = state["live"]
    first = live[0]
    objective, sense, promised = _promised(first.payload)
    tolerance = realization_tolerance(promised)
    threshold = promised - tolerance if sense == "max" else promised + tolerance
    side = "at or above" if sense == "max" else "at or below"
    reports = [{"event": e.event_id, "realized": e.payload.get("realized"),
                "met": world_met(promised, e.payload["realized"], sense), "receipt": e.payload.get("receipt"),
                "declared_source": e.payload.get("source"), "independence": SOURCE_INDEPENDENCE,
                "signed_command": e.payload.get("command_digest") if e.event_id in signed_facts else None,
                "eligible_to_accept": e.event_id in signed_facts
                and e.payload.get("source") in DECLARED_INDEPENDENT_SOURCES} for e in live]
    independent = sorted({r["realized"] for r in reports if r["eligible_to_accept"]})
    rejected_eligible = sorted(f for f in state.get("rejected", []) if f in signed_facts
                               and state.get("sources", {}).get(f) in DECLARED_INDEPENDENT_SOURCES)
    row = {"kind": "objective_conflict", "world_state": "disputed", "claim": identity, "mission_id": mission_id,
           "method": first.payload.get("method"), "answer_version": _answer_version(seen[-1][1]),
           "objective": objective, "sense": sense, "promised": promised, "realized_values": state["values"],
           "realization_events": sorted(e.event_id for e in live), "receipts_for_claim": receipts,
           "reports": reports, "rejected_events": state["rejected"], "check_passed": seen[-1][4],
           "scored_as": (f"nothing: {unsettled_why or _unsettled_why(None, False)}" if not settles else
                         "neither correct nor wrong: the reported values disagree on the verdict" if seen[-1][4] else
                         "wrong: the signed check failed, so the dispute cannot change this answer's score"),
           "competence_claim": ((unsettled_why or _unsettled_why(None, False)) if not settles else
                                "withheld: no competence is credited for this answer while it is disputed"
                                if seen[-1][4] else "the signed check failed, so the dispute decides nothing about "
                                "this answer's score"),
           "distinguishing_observation": (f"an observation of the realized {objective} for this answer from outside "
                                          f"the disputed reports: "
                                          f"{side} {threshold:g} it kept its promise, otherwise it did not"),
           "acceptable_sources": list(DECLARED_INDEPENDENT_SOURCES), "source_independence": SOURCE_INDEPENDENCE,
           "resolution": "a founder-signed resolution accepting one report declared as an independent source, or "
                         "invalidating the reports; every value stays recorded", "authority_created": False}
    if len(independent) == 1:
        accept = next(r["event"] for r in reports if r["eligible_to_accept"] and r["realized"] == independent[0])
        row["resolvable_now"] = True
        row["prepared_resolution"] = {
            "command": "REALIZATION", "signing": "founder key only; nothing applies until the founder signs it",
            "body": {"receipt": next(r["receipt"] for r in reports if r["event"] == accept),
                     "resolves": [r["event"] for r in reports], "accept": accept,
                     "note": "<basis: the record that decides it, and why its source label can be trusted>"}}
    else:
        row["resolvable_now"] = False
        row["evidence_request"] = {
            "needed": row["distinguishing_observation"],
            "why": ("none of the live reports is a signed report declared as an independent source"
                    + (f" (rejected by a resolution: {rejected_eligible})" if rejected_eligible else "")
                    if not independent else
                    f"the reports declared as independent sources disagree too: {independent}"),
            "how": (f"greg realize {seen[-1][0]} --objective-value <observed> --source external_record "
                    f"--note <reference> --key <founder key>"),
            "acquirable_by_body": [o["capability_id"] for o in observers or ()]}
        if observers:
            from greg.templates import dispute_verification
            row["evidence_request"]["acquisition_limit"] = None
            row["prepared_verification"] = {
                "observer": observers[0], **_chosen(observers),
                "mission": dispute_verification(claim=identity, receipt=seen[-1][0], mission_id=mission_id,
                                                objective=objective, sense=sense, threshold=threshold,
                                                answer_version=row["answer_version"], observer=observers[0]),
                "signing": "founder key only: nothing runs until the founder signs this MISSION",
                "after": "the observation is a capability receipt, not a resolution: the founder reads it and signs a "
                         "REALIZATION (--source external_record, its note naming the receipt), then the prepared "
                         "resolution; a signature attributes the report, it does not make the reading true"}
        else:
            row["evidence_request"]["acquisition_limit"] = (
                f"no capability attached on this body declares a read-only observation of {objective} "
                f"({OBSERVE_FUNCTION}{objective}), so GREG asks for the record rather than guessing it")
    return row


OBSERVE_FUNCTION = "world.observe."      # a capability's function tag: it observes this realized world quantity


def _observers(journal, objective) -> list[dict]:
    """The capabilities this body could use to obtain the deciding observation of ``objective``: ATTACHED now (the
    founder's attach, never a registration alone), read-only, and declaring ``world.observe.<objective>``. Built-ins
    start in their initial state; the journal's registrations and later state changes (attach, detach, quarantine)
    are replayed over them. Read-only: it records nothing, and a listed capability is a route, not a permission."""
    from greg.capabilities import BUILTINS
    from .catalog import initial_state
    manifests = {cid: (manifest.to_dict(), initial_state(cid)) for cid, (manifest, _) in BUILTINS.items()}
    for event in journal.replay("capability.registered"):
        manifest = event.payload.get("manifest") or {}
        if manifest.get("capability_id"):
            manifests[manifest["capability_id"]] = (manifest, event.payload.get("state"))
    states = {cid: state for cid, (_, state) in manifests.items()}
    for event in journal.replay("capability.state"):
        if event.payload.get("capability_id") in states:
            states[event.payload["capability_id"]] = event.payload.get("state")
    out = []
    for cid, (manifest, _) in sorted(manifests.items()):
        if (manifest.get("function") == OBSERVE_FUNCTION + str(objective) and states[cid] == "ATTACHED"
                and manifest.get("consequence_class") == "read_only"):
            out.append({"capability_id": cid, "version": manifest.get("version"),
                        "target_prefix": manifest.get("target_prefix", ""),
                        "budget_ceiling_usd": float(manifest.get("budget_ceiling_usd") or 0.0),
                        "network": manifest.get("network", "none"), "data_classes": list(manifest.get("data_classes") or ())})
    return _rank_observers(journal, out)


OBSERVER_ORDER = ("a reader whose latest observation measured the world before one whose latest did not; then the "
                  "higher Laplace reliability over every retained observation, where a reading that a "
                  "founder-signed resolution rejected counts against the reader and not for it; then the lower "
                  "declared budget ceiling; then the capability id")


def _rank_observers(journal, observers: list[dict]) -> list[dict]:
    """Order the attached readers of a disputed quantity by what this body has seen them do (greg.routing):
    ``observation_competence`` (the latest in-window observation failed to measure) and ``reliability`` over
    ``observation_record``. Each reader carries the figures it was ranked by. Nothing is removed: every
    attached reader stays a route, and the order grants nothing."""
    from greg.routing import observation_competence, observation_record, reliability
    latest, record = observation_competence(journal), observation_record(journal)
    ruled = reader_rulings(journal) if observers else {}
    for o in observers:
        ruling = ruled.get(o["capability_id"], {"refuted": 0, "upheld": 0})
        counts = {**record.get(o["capability_id"], {"done": 0, "failed": 0}), "refuted": ruling["refuted"]}
        o["record"] = {"measured": counts["done"], "did_not_measure": counts["failed"],
                       "refuted_by_resolution": ruling["refuted"], "upheld_by_resolution": ruling["upheld"],
                       "reliability": round(reliability(counts), 6),
                       "latest_failed": bool(latest.get(o["capability_id"], {}).get("method_failed"))}
    return sorted(observers, key=lambda o: (o["record"]["latest_failed"], -o["record"]["reliability"],
                                            o["budget_ceiling_usd"], o["capability_id"]))


def _chosen(observers: list[dict]) -> dict:
    """Why the first reader was prepared, and the others it was preferred to."""
    first = observers[0]
    return {"chosen_because": (f"{first['capability_id']}: reliability {first['record']['reliability']:g} over "
                               f"{first['record']['measured']} measured and {first['record']['did_not_measure']} "
                               f"unmeasured observations"
                               + (f", {first['record']['refuted_by_resolution']} of its readings rejected by a "
                                  f"founder-signed resolution" if first["record"]["refuted_by_resolution"] else "")
                               + f", budget ceiling ${first['budget_ceiling_usd']:g}"
                               + ("; its latest observation did not measure" if first["record"]["latest_failed"]
                                  else "")),
            "order": OBSERVER_ORDER, "attribution": READER_ATTRIBUTION,
            "alternatives": [{"capability_id": o["capability_id"], "budget_ceiling_usd": o["budget_ceiling_usd"],
                              **o["record"]} for o in observers[1:]],
            "founder_may_choose": "draft the same verification with another listed reader; the order grants nothing"}


# Above this many co-eligible challengers the preference check reads the pairs and the whole family instead of every
# subset; above this many other disputed methods, or this many joint states of them, it holds them at their current
# counts. Either way the row is marked for investigation with the limit stated, never read as a clean hold (review
# of #221, F2-a, F2-c; round 3, F2R-1, F2R-3).
PREFERENCE_SUBSET_LIMIT = 8
JOINT_DISPUTE_LIMIT = 3
JOINT_STATE_LIMIT = 256
# Above this many evaluations of the compiler's preference rule for one method, the walk stops where it is: a count
# of rule evaluations, so the cut is deterministic, unlike a clock (round 5, W4-1). Changes found before the cut are
# kept; the row is marked for investigation with the limit stated.
PREFERENCE_EVALUATION_LIMIT = 100_000
# How _rank reads a fit with no settled outcome on this body (compiler._rank: competence.get(method, 0.5)).
UNSETTLED_LAPLACE = Fraction(1, 2)


def _resolution_states(n, k, d):
    """Every settled count a method can reach from (n, k) when its d open disputes all resolve: now, and each
    number j of them kept. The compiler's pick is not monotone in the kept count (it breaks Holm ties on rounded p,
    then the name), so the extremes alone can miss a change (review of #221, F2-b)."""
    return [(n, k)] + [(n + d, k + j) for j in range(d + 1)]


def _reachable_states(n, k, d):
    """Every settled count another disputed method can be at while this one's disputes resolve: any a of its d
    disputes resolved, j of them kept (round 3, F2R-1)."""
    return [(n + a, k + j) for a in range(d + 1) for j in range(a + 1)]


def _preference_changes(method, states, counts, joint, inhibit) -> tuple[list[str], list[str]]:
    """Whether the compiler's settled-outcome preference (``compiler._settled_preference``: one-sided Fisher, Holm
    over every co-eligible challenger) can select differently as ``method``'s disputes resolve (``states``), for any
    evidence-ranked first fit, any family of co-eligible fits with enough settled outcomes to be tested, and any
    reachable state of the other disputed methods (``joint``: method -> every count it can be at), settled or not
    (round 4, W4-4). Fits are ordered as ``compiler._rank`` orders them, demoted last (``inhibit``, memoized), so a
    demoted fit is never tested as first (F2-d); the selected fit is the preferred one, or else the first (F2-f).
    The Holm family is the whole co-eligible set, so a pair alone can hide a change (second review of #219, F2). A
    fit demoted at every count it can reach is never a challenger and never first, so it is left out (W4-1).
    Returns the changes found and the limits of the walk; a limit marks the row for investigation but is not itself
    a change found."""
    from itertools import combinations, product
    from .compiler import SETTLED_MIN_N, _settled_preference
    limits = []
    if max(n for n, _ in states) < SETTLED_MIN_N:
        return [], limits
    reach = {m: joint[m] if m in joint else [counts[m]] for m in set(counts) | set(joint) if m != method}
    tested = sorted(m for m, at in reach.items()
                    if max(n for n, _ in at) >= SETTLED_MIN_N and any(inhibit(*s) is None for s in at))
    if len(tested) <= PREFERENCE_SUBSET_LIMIT:
        families = [c for size in range(1, len(tested) + 1) for c in combinations(tested, size)]
    else:
        families = [(m,) for m in tested] + [tuple(tested)]
        limits.append(f"the preference was weighed over pairs and the whole family only: {len(tested)} co-eligible "
                      f"fits exceed the subset limit ({PREFERENCE_SUBSET_LIMIT}), and a family in between could "
                      "select differently")
    others = [m for m in tested if m in joint]
    if len(others) > JOINT_DISPUTE_LIMIT:
        limits.append(f"{len(others)} other disputed methods exceed the joint method limit ({JOINT_DISPUTE_LIMIT}); "
                      "they were held at their current counts, and a joint resolution could select differently")
        others = []
    cut = set()
    spent = [0, False]                              # rule evaluations so far; whether the evaluation limit was hit

    def selected(first, members, world):
        spent[0] += 1
        eligible = [{"method": m, "demoted": inhibit(*world.get(m, (0, 0)))}
                    for m in (first, *sorted(set(members) - {first}))]
        eligible.sort(key=lambda r: 1 if r["demoted"] else 0)        # _rank's leading key; stable otherwise
        top = eligible[0]["method"]
        return (_settled_preference(eligible, world) or {}).get("preferred") or top, top

    found = {}
    for family in families:
        if spent[1]:
            break
        members = (method, *family)
        in_family = [m for m in others if m in members]
        size = 1
        for m in in_family:
            size *= len(joint[m])
        if size > JOINT_STATE_LIMIT:                # per family: only this family's other methods are held (W4-7)
            cut.add((len(in_family), size))
            in_family = []
        for first in members:
            if spent[1]:
                break
            if first in found:
                continue
            for combo in product(*(joint[m] for m in in_family)):
                base = {**counts, **{m: joint[m][0] for m in others if m not in in_family},
                        **dict(zip(in_family, combo))}
                if first != method and inhibit(*base.get(first, (0, 0))):
                    continue                        # a demoted first is ranked last; another fit is first (W4-9)
                if spent[0] + len(states) > PREFERENCE_EVALUATION_LIMIT:
                    spent[1] = True
                    break
                picks = {state: selected(first, members, {**base, method: state}) for state in states}
                if len({pick for pick, _ in picks.values()}) > 1:
                    found[first] = (members, picks, dict(zip(in_family, combo)))
                    break
    if spent[1]:
        limits.append(f"the walk stopped at the evaluation limit ({PREFERENCE_EVALUATION_LIMIT} evaluations of the "
                      "preference rule); the families and states not reached could select differently")
    if cut:
        worst = max(cut, key=lambda c: c[1])
        limits.append(f"a family's {worst[0]} other disputed methods reach {worst[1]} joint states, above the joint "
                      f"state limit ({JOINT_STATE_LIMIT}); in such families they were held at their current counts, "
                      "and a joint resolution could select differently")
    reasons = []
    for first, (members, picks, held) in sorted(found.items()):
        tops = sorted({top for _, top in picks.values()})
        shown = ", ".join(f"{k} of {n} -> {pick}" for (n, k), (pick, _) in picks.items())
        others_at = "; ".join(f"{m} at {k} of {n}" for m, (n, k) in held.items())
        reasons.append(f"the settled-outcome preference with {' or '.join(tops)} ranked first among {sorted(members)} "
                       f"(the compiler's Fisher rule, Holm over that whole family) selects differently as the "
                       f"disputes resolve: {shown}" + (f"; with {others_at}" if others_at else ""))
    return reasons, limits


def _weigh_investigations(journal, rows, settling=None) -> None:
    """Whether resolving each dispute could change a selection the compiler makes from settled outcomes, so the
    work is prioritized by its decision value. Only disputes that a resolution can settle are weighed: the mission
    must hold a settling appraisal (review of #210, S7) and the signed check must have passed (S6). For each method it
    takes every settled count its disputes can resolve to (now, and each number of them kept) and asks, with the
    compiler's own rules, whether any of these differs across them: the inhibition rule, the minimum-evidence floor,
    the settled preference over any family of co-eligible fits with the other disputed methods at any reachable
    count (``_preference_changes``), or the Laplace rank against a settled fit, a reachable value of another
    disputed method, or an unsettled fit (which ``compiler._rank`` reads at 1/2), including a tie, which ``_rank``
    breaks by its later keys (F3). Read-only; an estimate of decision value, since which methods are co-eligible
    depends on the request: where the walk is cut short it says so and errs toward ``investigate``, whose cost is
    one outside record."""
    from functools import lru_cache
    from .compiler import SETTLED_MIN_N, _settled_counts, _settled_inhibition
    inhibit = lru_cache(maxsize=None)(_settled_inhibition)     # one Wilson bound per count, per weighing (F2R-4)
    settling = _settling_appraisals(journal) if settling is None else settling
    counts = _settled_counts(journal)
    def settles(row):         # the claim's own appraisal when awaiting_realization resolved it (TXT-R6-1)
        return row["claim_settles"] if "claim_settles" in row else row["mission_id"] in settling
    weighable = [r for r in rows if settles(r) and r.get("check_passed", True)]
    open_by_method = defaultdict(int)
    for row in weighable:
        open_by_method[row["method"]] += 1
    states = {m: _resolution_states(*counts.get(m, (0, 0)), d) for m, d in open_by_method.items()}
    reachable = {m: _reachable_states(*counts.get(m, (0, 0)), d) for m, d in open_by_method.items()}

    def laplace(pairs):
        return sorted({Fraction(k + 1, n + 2) for n, k in pairs})

    impact = {}
    for method, d in open_by_method.items():
        n, k = counts.get(method, (0, 0))
        low, high = (n + d, k), (n + d, k + d)
        reasons = []
        if len({inhibit(*state) is not None for state in states[method]}) > 1:      # the flag, not its text (W4-3)
            reasons.append("the inhibition rule (demotion) differs between the possible resolutions")
        if n < SETTLED_MIN_N <= n + d:
            reasons.append(f"resolving lifts the method to the {SETTLED_MIN_N}-outcome floor live evidence needs")
        joint = {m: reachable[m] for m in reachable if m != method}
        preference, limits = _preference_changes(method, states[method], counts, joint, inhibit)
        reasons += preference
        own = laplace(states[method])
        lo, hi = own[0], own[-1]
        # Laplace order (it orders fits tied on earlier keys; inclusive, since at a tie later keys decide, F3): a
        # settled fit at its value, another disputed method at each value it can reach (F2-c, exact values rather
        # than their hull, F2R-2), and an unsettled fit at 1/2
        # _rank compares Laplace only within a demotion class, so values of the other class never tie (W4-5)
        classes = {inhibit(*state) is not None for state in states[method]}
        others = [(other, [Fraction(k_o + 1, n_o + 2)]) for other, (n_o, k_o) in sorted(counts.items())
                  if other != method and other not in states and (inhibit(n_o, k_o) is not None) in classes]
        others += [(other, laplace([s for s in reachable[other] if (inhibit(*s) is not None) in classes]))
                   for other in sorted(states) if other != method]
        others = [(other, values) for other, values in others if values]
        if False in classes:
            others.append(("an unsettled co-eligible fit", [UNSETTLED_LAPLACE]))
        for other, values in others:
            inside = [v for v in values if lo <= v <= hi]
            if inside:
                where = (f"{float(values[0]):.3f}" if len(values) == 1 else
                         f"{', '.join(f'{float(v):.3f}' for v in inside[:3])}"
                         + (f" and {len(inside) - 3} more" if len(inside) > 3 else "")
                         + " among the values its own disputes reach")
                reasons.append(f"the Laplace rank against {other} ({where}) flips or ties as the disputes resolve "
                               f"({float(lo):.3f} to {float(hi):.3f}); it orders fits tied on earlier keys")
        impact[method] = {"settled_now": [k, n], "open_disputes": d, "if_all_kept": [high[1], high[0]],
                          "if_all_failed": [low[1], low[0]], "could_change": reasons, "walk_limits": limits,
                          "compared_with": "every other method with settled outcomes on this body, every other "
                                           "disputed method at each count it can reach, and an unsettled fit"}
    for row in rows:
        if not settles(row):
            row["priority"], row["decision_impact"] = "hold", None
            row["priority_why"] = ("no resolution changes competence now: "
                                   + (row.get("competence_claim") or _unsettled_why(row.get("mission_appraisal"),
                                                                                     False)))
        elif not row.get("check_passed", True):
            row["priority"], row["decision_impact"] = "hold", None
            row["priority_why"] = "the signed check failed: the answer is scored wrong whatever the world value"
        else:
            weighed = impact[row["method"]]
            row["decision_impact"] = weighed
            row["priority"] = "investigate" if weighed["could_change"] or weighed["walk_limits"] else "hold"
            row["priority_why"] = (
                "resolving it can change a selection the compiler makes from settled outcomes"
                if weighed["could_change"] else
                "the walk could not be completed, so a change is not ruled out: " + "; ".join(weighed["walk_limits"])
                if weighed["walk_limits"] else
                "on current evidence no resolution changes a selection rule; it stays recorded and unscored, and is "
                "weighed again as evidence accrues")
        row["cost"] = "one outside record and one founder-signed resolution; no spend, no contact by GREG"


def awaiting_realization(journal) -> list[dict]:
    """Retained forecasts and construction objectives with no realization bound yet.

    A read-only projection of the same receipts accepted by record_realization;
    listing an objective neither verifies its world outcome nor settles it. A construction is listed once per
    signed claim, as ``measured_outcomes`` settles it: a mission that re-observes one answer leaves many receipts
    for one claim, and a report on any of them settles that claim once, so the claim is offered on its latest
    receipt and leaves the list once any of its receipts carries a realization.
    """
    if journal is None:
        return []
    bound = {e.payload["receipt"] for e in journal.replay("cognition.realization")}
    world = _world_realizations(journal)
    constructed = _constructed_versions(journal)
    functions = _constructed_functions(journal)
    settling = _settling_appraisals(journal)
    latest_verdict = {e.payload["mission_id"]: e.payload.get("verdict") for e in journal.replay("mission.appraised")}
    claims = _construction_claims(journal, constructed, functions) if constructed else {}
    terminal = _terminal_missions(journal) if claims else set()
    awaiting = _awaiting_appraisal(journal) if claims else set()
    appraisal_of = _observation_appraisal(journal, settling) if claims else None

    def claim_settles(seen):  # as measured_outcomes: the claim settles under any of its observations' appraisals
        return any(appraisal_of(obs[5]) is not None for obs in seen)
    order = _realization_order(journal) if claims else {}
    signed = _signed_realizations(journal) if claims else {}
    resolutions, signed_facts = (_resolutions(journal, signed), _signed_facts(journal, signed)) if claims else ([], set())
    offered, conflicts = {}, []           # ledger receipt -> (claim identity, receipts, mission id, state); disputes
    for identity, seen in claims.items():
        facts = sorted(_claim_facts(seen, world), key=lambda e: order[e.event_id])
        receipts = {receipt for receipt, *_ in seen}
        mission_id = seen[-1][3]
        state = _world_state(facts, resolutions, receipts, signed_facts)
        if state["state"] in ("unreported", "invalidated"):
            offered[seen[-1][0]] = (identity, len(receipts), mission_id, state, claim_settles(seen))
        elif state["state"] == "disputed":    # _world_settled scores it as neither: say so where reports are made
            row = _investigation(identity, seen, state, mission_id, len(receipts), signed_facts,
                                 settles=claim_settles(seen),
                                 unsettled_why=_unsettled_why(latest_verdict.get(mission_id),
                                                              mission_id in terminal, mission_id in awaiting),
                                 observers=_observers(journal, _promised(state["live"][0].payload)[0]))
            row["mission_appraisal"] = latest_verdict.get(mission_id)
            row["claim_settles"] = claim_settles(seen)
            conflicts.append(row)
    if conflicts:
        _weigh_investigations(journal, conflicts, settling)
    out = []
    for record in journal.ledger.by_type("receipt"):
        retained = (record.payload.get("result") or {}).get("output")
        if record.hash in bound and record.hash not in offered:
            continue
        cognitive, compiled = _forecast_of(retained)
        if cognitive is None:
            if record.hash not in offered:
                continue
            built = _constructed(retained, constructed)
            method = built["method_or_composition_selected"]
            objective, sense, promised = _promise(built, functions.get(method))
            identity, receipts, mission_id, state, appraised = offered[record.hash]
            out.append({"receipt": record.hash, "recorded_at": record.ts_utc, "kind": "objective",
                        "method": method, "method_version": constructed[method],
                        "problem_id": built.get("problem_id"), "compile_receipt": built["receipt_id"],
                        "objective": objective, "sense": sense, "promised": promised,
                        "tolerance": realization_tolerance(promised), "authority_created": False,
                        "claim": identity, "receipts_for_claim": receipts, "mission_id": mission_id,
                        "mission_appraisal": latest_verdict.get(mission_id),
                        "settles": ("once for the claim" if appraised else
                                    "only once the mission's latest appraisal is an eligible settling appraisal "
                                    "(VERIFIED, or VERIFIED_UNMET for a verified failure closure, with the required "
                                    "checks): until then a report is recorded and scores nothing")
                                   + "; a second, different value on any of its receipts is a conflict scored as "
                                     "neither",
                        "world_state": state["state"],
                        **({"invalidated_events": state["rejected"], "resolution_event": state["resolution"]}
                           if state["state"] == "invalidated" else {}),
                        "evidence_limit": "the reported world outcome is not independently verified by this view",
                        "report_with": f"greg realize {record.hash} --objective-value <observed value> --key <founder key>"})
            continue
        out.append({"receipt": record.hash, "recorded_at": record.ts_utc, "method": cognitive["method"],
                    "method_version": cognitive["method_version"], "problem_id": cognitive.get("problem_id"),
                    "horizon": len(cognitive["output"]["point"]),
                    **({"compile_receipt": compiled["receipt_id"]} if compiled else {}),
                    "report_with": f"greg realize {record.hash} --value <v1> ... --value <vH> --key <founder key>"})
    return out + conflicts


# Directive section 42: community feedback becomes institutional learning only when provenance is preserved,
# manipulation is controlled, evidence strength is known and the change survives outcome evaluation. A community
# item that cites one answer's receipt and states the realized objective is an outcome claim: it is never a
# realization, never credits or debits competence, and changes nothing until a founder-signed settlement does.
COMMUNITY_RECEIPT = re.compile(r"sha256:[0-9a-f]{64}")
COMMUNITY_CAMPAIGN_SOURCES = 3       # identical text from this many sources counts as one fewer (dataplane rule)
COMMUNITY_CHALLENGE_SOURCES = 2      # independent sources needed before a claim asks for a recheck


def _community_value(text: str, objective: str):
    """The one realized value a community item states for ``objective``, or None when it states none or several. A
    percentage ("profit was 50% below plan") states no value of the objective."""
    rx = re.compile(rf"\b{re.escape(objective)}(?:\s+(?:was|is|came in at|came to|ended at|realized)|\s*[=:])\s*\$?"
                    r"(-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?)\b(?!\s*%|\.\d)", re.IGNORECASE)
    values = {float(m.group(1).replace(",", "")) for m in rx.finditer(text)}
    return values.pop() if len(values) == 1 else None


def _community_support(items) -> int:
    """One unit per independent source. Sources posting identical text in a cluster of COMMUNITY_CAMPAIGN_SOURCES or
    more are campaign sources, and all of them together count at most COMMUNITY_CAMPAIGN_SOURCES - 1 (the dataplane's
    campaign rule): volume buys nothing, the count is never negative, and an agreeing independent post never lowers
    it (skeptic pass on 4ce294ce, defect 1: excess subtracted from one global count went negative)."""
    from greg.dataplane import _normal
    from identity.text import fold
    clusters = defaultdict(set)
    for item in items:            # look-alike letters and invisible code points cannot split one text in two
        clusters[_normal(fold(item["content"]))].add(item["identity"])
    campaign = set().union(*[s for s in clusters.values() if len(s) >= COMMUNITY_CAMPAIGN_SOURCES])
    independent = {item["identity"] for item in items} - campaign
    return len(independent) + min(len(campaign), COMMUNITY_CAMPAIGN_SOURCES - 1)


def community_outcome_claims(journal) -> dict:
    """Community outcome claims about GREG's answers, with provenance, manipulation control and strength, and what
    settlement made of them (directive section 42). Read-only; it records nothing and grants nothing.

    Per cited answer and verdict: the ingested items (event, source, content digest, time), the support (one unit
    per independent source, campaigns capped) and a status against the answer's world outcome. A claim that
    contradicts an unreported or settled outcome with enough independent support is a challenge: the deciding
    observation is named and, when an attached read-only observer exists, a verification mission is prepared,
    exactly as for a dispute. Only claims weighed against an outcome a founder-signed report declared independent,
    or a resolution adjudicated, enter a source's track record."""
    empty = {"claims": [], "track_record": {}, "unbound_items": 0}
    if getattr(journal, "replay", None) is None:      # no journal to read community intake from
        return empty
    cited = [e for e in journal.replay("external.ingested") if not e.payload.get("quarantined")
             and len(set(COMMUNITY_RECEIPT.findall(e.payload.get("content", "")))) == 1]
    if not cited:                         # nothing cites one answer: settlement is not read at all
        return empty
    # every ledger receipt an answer was observed under binds to that answer's claim identity, so a re-observation
    # never orphans a claim citing an earlier receipt (skeptic pass on 4ce294ce, defect 2)
    constructed = _constructed_versions(journal)
    claim_of = {}
    if constructed:
        for identity, seen in _construction_claims(journal, constructed, _constructed_functions(journal)).items():
            for receipt, *_ in seen:
                claim_of[receipt] = identity
    answers = {}                          # claim identity (or receipt) -> what the community claim is weighed against
    for row in awaiting_realization(journal):
        if "objective" not in row:
            continue
        if row.get("kind") == "objective":
            answers[row.get("claim") or row["receipt"]] = {"objective": row["objective"], "sense": row["sense"],
                                       "promised": row["promised"], "state": "unreported",
                                       "mission_id": row.get("mission_id"), "claim": row.get("claim")}
        elif row.get("kind") == "objective_conflict":
            answers[row.get("claim")] = {"objective": row["objective"], "sense": row["sense"],
                                         "promised": row["promised"], "state": "disputed",
                                         "mission_id": row.get("mission_id"), "claim": row.get("claim"),
                                         "priority": row.get("priority")}
    signed = _signed_facts(journal)
    sources = {e.event_id: e.payload.get("source") for e in journal.replay("cognition.realization")}
    position = {getattr(e, "event_id", None): n for n, e in enumerate(journal.replay())}   # journal order, not a clock
    for outcome in measured_outcomes(journal):
        world = outcome.get("world") or {}
        if "met" in world:
            independent = [f for f in world["realization_events"]
                           if f in signed and sources.get(f) in DECLARED_INDEPENDENT_SOURCES]
            deciding = independent + ([world["resolution_event"]] if world.get("resolution_event") else [])
            answers[claim_of.get(outcome["receipt"], outcome["receipt"])] = {
                "objective": world["objective"], "sense": world["sense"], "promised": world["promised"],
                "state": "settled", "met": world["met"], "world_state": world["state"],
                "evaluated_at": min((position[f] for f in deciding if f in position), default=None),
                # weighed against an outcome evaluation: a resolution adjudicated it, or a signed report declared
                # as an independent source stands behind it (a founder's own report alone is not one)
                "evaluated": world["state"] == "adjudicated" or bool(independent),
                "source": world.get("source"), "mission_id": outcome.get("mission_id")}
    groups = defaultdict(list)            # (receipt, community verdict) -> items
    unbound = 0
    from identity.text import fold
    for event in cited:
        item = event.payload
        identity = " ".join(fold(item["source"]).split())
        if identity.startswith("organ:"):  # an organ's message is a peer system's data, not a community member's
            continue
        receipt = COMMUNITY_RECEIPT.search(item["content"]).group(0)
        key = claim_of.get(receipt, receipt)
        answer = answers.get(key)
        value = _community_value(fold(item["content"]), answer["objective"]) if answer else None
        if value is None:
            unbound += 1
            continue
        met = world_met(answer["promised"], value, answer["sense"])
        groups[(key, met)].append({"receipt": receipt, "event": event.event_id, "source": item["source"],
                                   "identity": identity, "content": item["content"],
                                       "content_sha256": item["content_sha256"], "at": item["at"],
                                       "position": position.get(event.event_id),
                                       "channel": item["channel"], "value": value})
    claims, track = [], defaultdict(lambda: {"agreed": 0, "contradicted": 0})
    verdicts = defaultdict(set)           # (answer, source) -> the verdicts that source claimed for it
    for (key, met), items in groups.items():
        for item in items:
            verdicts[(key, item["identity"])].add(met)
    for (key, met), items in sorted(groups.items(), key=lambda kv: (str(kv[0][0]), kv[0][1])):
        answer = answers[key]
        support = _community_support(items)
        cited = sorted({i["receipt"] for i in items})
        receipt = items[-1]["receipt"]                      # the latest one cited (journal order)
        row = {"receipt": receipt, "receipts_cited": cited, "claim": answer.get("claim"),
               "mission_id": answer["mission_id"], "objective": answer["objective"],
               "promised": answer["promised"], "claimed_met": met, "values": sorted({i["value"] for i in items}),
               "support_sources": support, "raw_items": len(items),
               "provenance": [{k: i[k] for k in ("event", "source", "content_sha256", "at", "channel")}
                              for i in items],
               "strength": f"{support} independent source(s), untrusted community text, never verified by GREG",
               "independence": "distinct source identities as the channel names them; accounts one person controls "
                               "are counted as one only when their text is identical",
               "authority": "none: a community claim is never a realization and changes no competence by itself"}
        if answer["state"] == "settled":
            agrees = answer["met"] == met
            row["status"] = ("agrees with" if agrees else "contradicts") + (
                " an outcome evaluated by an independent report or a resolution" if answer["evaluated"]
                else f" the settled outcome, reported as {answer['source']} (not an independent evaluation)")
            if answer["evaluated"]:
                # only a claim made before the evaluation, by a source that claimed one verdict, is a prediction the
                # outcome can grade; a copy of a settled outcome, or both verdicts, is not
                cutoff = answer.get("evaluated_at")
                graded = {i["identity"] for i in items if (cutoff is None or (i["position"] or 0) < cutoff)
                          and len(verdicts[(key, i["identity"])]) == 1}
                for source in graded:
                    track[source]["agreed" if agrees else "contradicted"] += 1
                row["graded_sources"] = sorted(graded)
            challenge = not agrees and not answer["evaluated"]
        elif answer["state"] == "disputed":
            row["status"] = "pending: the open dispute on this answer decides it"
            challenge = False
        else:
            row["status"] = "unverified: no realization stands for this answer"
            challenge = not met              # agreeing that the promise was kept contradicts nothing on the record
        if challenge and support >= COMMUNITY_CHALLENGE_SOURCES:
            objective, sense, promised = answer["objective"], answer["sense"], answer["promised"]
            tolerance = realization_tolerance(promised)
            threshold = promised - tolerance if sense == "max" else promised + tolerance
            side = "at or above" if sense == "max" else "at or below"
            row["challenge"] = {
                "why": f"{support} independent community sources claim the promise was "
                       f"{'kept' if met else 'not kept'}, against what the record holds",
                "distinguishing_observation": f"an observation of the realized {objective} for this answer from "
                                              f"outside the community claims: {side} {threshold:g} it kept its "
                                              "promise, otherwise it did not",
                "how": f"greg realize {receipt} --objective-value <observed> --source external_record "
                       "--note <reference> --key <founder key>",
                "competence_claim": "unchanged until a founder-signed report and, if they conflict, a resolution"}
            observers = _observers(journal, objective)
            row["challenge"]["acquirable_by_body"] = [o["capability_id"] for o in observers]
            if observers:
                from greg.templates import dispute_verification
                row["challenge"]["observer_choice"] = _chosen(observers)
                row["challenge"]["prepared_verification"] = dispute_verification(
                    claim=["community-challenge", answer.get("claim") or receipt], receipt=receipt, mission_id=answer["mission_id"],
                    objective=objective, sense=sense, threshold=threshold, answer_version="community-challenge",
                    observer=observers[0])
        claims.append(row)
    return {"claims": claims, "track_record": {s: dict(v) for s, v in sorted(track.items())},
            "unbound_items": unbound,
            "rule": "learning only when provenance is kept, manipulation is controlled, strength is known and an "
                    "outcome evaluation decided it; engagement is not truth"}


def _wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def outcome_calibration(journal, *, alpha: float = 0.05):
    """Coverage of forecast quantiles against realized values bound to their receipts.

    Per method and requested level, the verdict uses the one-step-ahead realization of each forecast only (one
    observation per forecast, so the interval is not inflated by the dependent later steps of the same path).
    One forecast is one (method, version, inputs): re-runs of it count once, and copies that carry different
    realized values are reported as conflicts and left out. A method is MISCALIBRATED when some level's Wilson
    interval at the Bonferroni-corrected level (alpha over 2 x the number of levels) excludes the nominal level,
    so a calibrated forecaster is called miscalibrated with probability at most about alpha, not once per level.
    Each level needs at least MIN_CALIBRATION_N forecasts. Uncorrected 95% intervals, coverage and pinball loss
    over every horizon step are reported as description. Only ``cognition.realization`` facts count."""
    from statistics import NormalDist
    if journal is None:
        return {"verdict": "unmeasured", "n": 0, "missing": "no journal"}
    forecasts, conflicts = {}, []
    for event in journal.replay("cognition.realization"):
        data = event.payload
        record = journal.ledger.find(data["receipt"])
        cognitive, compiled = _forecast_of(record.payload.get("result", {}).get("output")
                                           if record is not None and record.record_type == "receipt" else None)
        if (cognitive is None or cognitive["receipt_id"] != data.get("cognitive_receipt")
                or data.get("compile_receipt") != (compiled["receipt_id"] if compiled else None)):
            continue
        identity = _forecast_identity(cognitive)
        prior = forecasts.get(identity)
        if prior is None:
            forecasts[identity] = (cognitive, list(data["realized"]))
        elif prior[1] != list(data["realized"]) and identity not in conflicts:
            conflicts.append(identity)        # two realizations for one forecast: neither is scored
    for identity in conflicts:
        forecasts.pop(identity, None)
    cells = defaultdict(lambda: {"covered": 0, "n": 0, "pinball": 0.0, "h1_covered": 0, "h1_n": 0})
    for cognitive, realized in forecasts.values():
        quantiles = (cognitive.get("output") or {}).get("quantiles") or {}
        for key, path in quantiles.items():
            level = float(key)
            cell = cells[cognitive["method"], cognitive["method_version"], key]
            if path and realized:
                cell["h1_n"] += 1
                cell["h1_covered"] += int(realized[0] <= path[0])
            for predicted, actual in zip(path, realized):
                cell["n"] += 1
                cell["covered"] += int(actual <= predicted)
                cell["pinball"] += max(level * (actual - predicted), (level - 1) * (actual - predicted))
    conflict_rows = [{"method": m, "method_version": v, "input_digest": d} for m, v, d in conflicts]
    if not cells:
        return {"verdict": "unmeasured", "n": 0, "conflicts": conflict_rows,
                "missing": "receipt-bound realizations of the predicted quantity (cognition.realization)"}
    per_method = defaultdict(int)
    for method, version, _ in cells:
        per_method[method, version] += 1
    levels, verdicts = [], set()
    for (method, version, key), cell in sorted(cells.items()):
        m = per_method[method, version]
        z = NormalDist().inv_cdf(1 - alpha / (2 * m))
        low, high = _wilson(cell["h1_covered"], cell["h1_n"], z)
        nominal = float(key)
        state = ("INSUFFICIENT_EVIDENCE" if cell["h1_n"] < MIN_CALIBRATION_N
                 else "CALIBRATED" if low <= nominal <= high else "MISCALIBRATED")
        verdicts.add(state)
        levels.append({"method": method, "method_version": version, "level": nominal, "receipts": cell["h1_n"],
                       "one_step_coverage": round(cell["h1_covered"] / cell["h1_n"], 4) if cell["h1_n"] else None,
                       "interval_corrected": [round(low, 4), round(high, 4)],
                       "correction": f"Bonferroni over {m} levels, z = {z:.3f}",
                       "interval95_uncorrected": [round(x, 4) for x in _wilson(cell["h1_covered"], cell["h1_n"])],
                       "state": state,
                       "all_steps": {"n": cell["n"], "coverage": round(cell["covered"] / cell["n"], 4),
                                     "mean_pinball": round(cell["pinball"] / cell["n"], 6),
                                     "note": "steps of one path are dependent: description, not a test"}})
    verdict = ("MISCALIBRATED" if "MISCALIBRATED" in verdicts else "INSUFFICIENT_EVIDENCE"
               if "INSUFFICIENT_EVIDENCE" in verdicts else "CALIBRATED")
    return {"verdict": verdict, "n": len(forecasts), "levels": levels, "conflicts": conflict_rows,
            "family_error": f"at most about {alpha} per method version (Bonferroni across its levels)",
            "evidence_tier": "realized values bound to retained forecast receipts; source labelled per fact",
            "authority_created": False}


# -- Wave 2 Proof-of-Superiority Ledger & Shapley Tissue Credit Hook (additive) --

from dataclasses import asdict as _asdict, dataclass as _dataclass  # noqa: E402
import math as _math  # noqa: E402
from .contracts import CognitionError  # noqa: E402

SUPERIORITY_SCHEMA = "greg-superiority-ledger/0.2"
_STRIP_VERDICTS = frozenset({"APPRAISAL_REFUTED", "REPLICATION_FAILED", "FOUNDER_REJECTED", "REFUTED"})


def _clamp01(value: float) -> float:
    return 0.0 if value < 0.0 else 1.0 if value > 1.0 else float(value)


def _require_finite_real(name: str, val) -> float:
    if type(val) not in (int, float):
        raise CognitionError(f"{name} must be a finite number (got {val!r})")
    try:
        ok = _math.isfinite(val)
        out = float(val)
    except (OverflowError, TypeError, ValueError) as exc:
        raise CognitionError(f"{name} must be a finite number (got {val!r})") from exc
    if not ok or not _math.isfinite(out):
        raise CognitionError(f"{name} must be a finite number (got {val!r})")
    return out


def _normalize_zero(value: float) -> float:
    return 0.0 if value == 0.0 else value


_BASELINE_METRIC_KEYS = frozenset({"verified_accuracy", "calibration_error", "latency_ms", "total_cost"})


@_dataclass(frozen=True)
class SuperiorityWeights:
    """Normalized weights for composite Proof-of-Superiority scoring."""

    accuracy: float = 0.50
    calibration: float = 0.20
    latency: float = 0.15
    cost: float = 0.15

    def __post_init__(self):
        vals = []
        for name in ("accuracy", "calibration", "latency", "cost"):
            v = _require_finite_real(f"superiority weight {name!r}", getattr(self, name))
            if v < 0.0:
                raise CognitionError(f"superiority weight {name!r} must be finite and non-negative")
            vals.append(v)
        scale = max(vals)
        if scale <= 0.0:
            raise CognitionError("superiority weights must have positive sum")
        scaled_total = _math.fsum(v / scale for v in vals)
        if not _math.isfinite(scaled_total) or scaled_total <= 0.0:
            raise CognitionError("superiority weights must have finite positive sum")

    def normalized(self) -> tuple[float, float, float, float]:
        vals = []
        for name in ("accuracy", "calibration", "latency", "cost"):
            v = _require_finite_real(f"superiority weight {name!r}", getattr(self, name))
            if v < 0.0:
                raise CognitionError(f"superiority weight {name!r} must be finite and non-negative")
            vals.append(v)
        scale = max(vals)
        if scale <= 0.0:
            raise CognitionError("superiority weights must have positive sum")
        scaled = tuple(v / scale for v in vals)
        total = _math.fsum(scaled)
        if not _math.isfinite(total) or total <= 0.0:
            raise CognitionError("superiority weights must have finite positive sum")
        return tuple(s / total for s in scaled)  # type: ignore[return-value]


def superiority_score(
    verified_accuracy: float,
    calibration_error: float,
    latency_ms: float,
    total_cost: float,
    *,
    max_latency_ms: float = 30000.0,
    max_cost: float = 1.0,
    weights: SuperiorityWeights | None = None,
) -> dict:
    """Composite [0, 1] score over (verified_accuracy, calibration, latency_ms, total_cost).

    Lower calibration_error, lower latency_ms, and lower total_cost yield higher scores.
    Wrong answers (verified_accuracy == 0.0) always earn strictly 0.0 via multiplicative
    linear accuracy gating: ``acc_s * (w_acc + w_cal * cal_s + w_lat * lat_s + w_cost * cost_s)``.
    ``accuracy_gated`` reflects exact ``verified_accuracy == 0.0`` prior to 6-decimal display rounding.
    """
    verified_accuracy_f = _require_finite_real("verified_accuracy", verified_accuracy)
    calibration_error_f = _require_finite_real("calibration_error", calibration_error)
    latency_ms_f = _require_finite_real("latency_ms", latency_ms)
    total_cost_f = _require_finite_real("total_cost", total_cost)
    max_latency_ms_f = _require_finite_real("max_latency_ms", max_latency_ms)
    max_cost_f = _require_finite_real("max_cost", max_cost)
    if max_latency_ms_f <= 0.0 or max_cost_f <= 0.0:
        raise CognitionError("max_latency_ms and max_cost must be positive")
    if verified_accuracy_f < 0.0 or verified_accuracy_f > 1.0:
        raise CognitionError(f"verified_accuracy must be in [0.0, 1.0] (got {verified_accuracy!r})")
    if calibration_error_f < 0.0:
        raise CognitionError(f"calibration_error must be non-negative (got {calibration_error!r})")
    if latency_ms_f < 0.0:
        raise CognitionError(f"latency_ms must be non-negative (got {latency_ms!r})")
    if total_cost_f < 0.0:
        raise CognitionError(f"total_cost must be non-negative (got {total_cost!r})")
    if weights is not None and type(weights) is not SuperiorityWeights:
        raise CognitionError(f"weights must be a SuperiorityWeights instance or None (got {type(weights).__name__})")
    w_acc, w_cal, w_lat, w_cost = (weights if weights is not None else SuperiorityWeights()).normalized()
    acc_s = _normalize_zero(verified_accuracy_f)
    cal_s = 1.0 - _clamp01(_normalize_zero(calibration_error_f))
    lat_s = 1.0 - _clamp01(_normalize_zero(latency_ms_f) / max_latency_ms_f)
    cost_s = 1.0 - _clamp01(_normalize_zero(total_cost_f) / max_cost_f)
    quality = w_acc + w_cal * cal_s + w_lat * lat_s + w_cost * cost_s
    score = _normalize_zero(_clamp01(0.0 if acc_s == 0.0 else acc_s * quality))
    return {
        "score": _normalize_zero(round(score, 6)),
        "accuracy_gated": acc_s == 0.0,
        "components": {
            "accuracy": _normalize_zero(round(acc_s, 6)),
            "calibration": _normalize_zero(round(cal_s, 6)),
            "latency": _normalize_zero(round(lat_s, 6)),
            "cost": _normalize_zero(round(cost_s, 6)),
        },
        "weights": {
            "accuracy": _normalize_zero(round(w_acc, 6)),
            "calibration": _normalize_zero(round(w_cal, 6)),
            "latency": _normalize_zero(round(w_lat, 6)),
            "cost": _normalize_zero(round(w_cost, 6)),
        },
    }


@_dataclass(frozen=True)
class SuperiorityEntry:
    method: str
    method_version: str
    geometry_key: str
    total_receipts: int
    verified_count: int
    correct_count: int
    refuted_or_stripped_count: int
    unverified_count: int
    credit: float
    verified_accuracy: float
    mean_calibration_error: float
    mean_latency_ms: float
    mean_cost: float
    composite_score: float
    beats_static: bool | None
    beats_llm: bool | None
    delta_vs_static: float | None
    delta_vs_llm: float | None
    authority_created: bool = False

    def to_dict(self) -> dict:
        return _asdict(self)


def _baseline_score(baseline, *, max_latency_ms: float, max_cost: float, weights: SuperiorityWeights | None):
    if baseline is None:
        return None
    if type(baseline) in (int, float):
        val = _require_finite_real("baseline score", baseline)
        if val < 0.0 or val > 1.0:
            raise CognitionError(f"baseline score must be in [0.0, 1.0] (got {baseline!r})")
        return _normalize_zero(round(val, 6))
    if type(baseline) is dict:
        if not baseline:
            raise CognitionError("baseline dict must not be empty")
        keys = frozenset(baseline.keys())
        if keys == {"score"}:
            val = _require_finite_real("baseline.score", baseline["score"])
            if val < 0.0 or val > 1.0:
                raise CognitionError(f"baseline.score must be in [0.0, 1.0] (got {baseline['score']!r})")
            return _normalize_zero(round(val, 6))
        if keys == _BASELINE_METRIC_KEYS:
            return superiority_score(
                baseline["verified_accuracy"],
                baseline["calibration_error"],
                baseline["latency_ms"],
                baseline["total_cost"],
                max_latency_ms=max_latency_ms,
                max_cost=max_cost,
                weights=weights,
            )["score"]
        raise CognitionError(
            f"baseline dict must have key set {{'score'}} or {sorted(_BASELINE_METRIC_KEYS)} (got {sorted(map(str, keys))})"
        )
    raise CognitionError("baseline must be a float, metric dict, or None")


def _extract_receipt_cpu_cost(receipt: dict | None) -> float:
    if not isinstance(receipt, dict):
        return 0.0
    raw_money = receipt.get("money_cost", 0.0)
    if raw_money is None:
        money = 0.0
    else:
        money = _require_finite_real("receipt.money_cost", raw_money)
        if money < 0.0:
            raise CognitionError(f"receipt.money_cost must be non-negative (got {raw_money!r})")
    compute = receipt.get("compute_cost")
    cpu_raw = compute.get("cpu_seconds") if isinstance(compute, dict) else None
    if cpu_raw is None:
        cpu_f = 0.0
    else:
        cpu_f = _require_finite_real("receipt.compute_cost.cpu_seconds", cpu_raw)
        if cpu_f < 0.0:
            raise CognitionError(f"receipt.compute_cost.cpu_seconds must be non-negative (got {cpu_raw!r})")
    total = money + 0.01 * cpu_f
    if not _math.isfinite(total):
        raise CognitionError("receipt total cost must be finite")
    return _normalize_zero(total)


def _superiority_entry_rank(e: dict) -> tuple:
    """Sort key: verified accurate (0) > unverified (1) > verified wrong (2), using exact correct_count."""
    if e["verified_count"] == 0:
        tier = 1
    elif e["correct_count"] > 0:
        tier = 0
    else:
        tier = 2
    return (tier, -e["composite_score"], -e["credit"], e["method"], e["method_version"])


def superiority_ledger(
    journal,
    *,
    static_baseline=None,
    llm_baseline=None,
    weights: SuperiorityWeights | None = None,
    max_latency_ms: float = 30000.0,
    max_cost: float = 1.0,
) -> dict:
    """Replay journal outcomes into a Proof-of-Superiority ledger.

    Invariants:
    - Unverified receipts earn strictly 0.0 victory credit.
    - Later refutations/corrections (APPRAISAL_REFUTED, REPLICATION_FAILED,
      FOUNDER_REJECTED, REFUTED) strip historical victory credit on replay while
      leaving the append-only journal intact.
    - Compares every method against both ``static_baseline`` and ``llm_baseline``
      when provided.
    """
    if weights is not None and type(weights) is not SuperiorityWeights:
        raise CognitionError(f"weights must be a SuperiorityWeights instance or None (got {type(weights).__name__})")
    w = weights if weights is not None else SuperiorityWeights()
    max_latency_ms_f = _require_finite_real("max_latency_ms", max_latency_ms)
    max_cost_f = _require_finite_real("max_cost", max_cost)
    if max_latency_ms_f <= 0.0 or max_cost_f <= 0.0:
        raise CognitionError("max_latency_ms and max_cost must be positive")
    static_s = _baseline_score(static_baseline, max_latency_ms=max_latency_ms_f, max_cost=max_cost_f, weights=w)
    llm_s = _baseline_score(llm_baseline, max_latency_ms=max_latency_ms_f, max_cost=max_cost_f, weights=w)
    if journal is None:
        return {
            "schema": SUPERIORITY_SCHEMA,
            "entries": [],
            "by_geometry": {},
            "static_baseline_score": static_s,
            "llm_baseline_score": llm_s,
            "stripped_identities": [],
            "contained_receipt_count": 0,
            "authority_created": False,
        }

    outcomes, impugned, _ = _measure(journal)
    contained = contained_receipts(journal)
    receipts_by_hash = {r.hash: r for r in journal.ledger.by_type("receipt")}

    # Index any appraisal events carrying explicit refutation verdicts.
    refuted_receipts = set(contained)
    for event in journal.replay("mission.appraised"):
        payload = event.payload or {}
        rec_id = payload.get("receipt")
        if payload.get("verdict") in _STRIP_VERDICTS and rec_id:
            try:
                hash(rec_id)
            except TypeError as exc:
                raise CognitionError(f"appraised receipt id must be hashable (got {rec_id!r})") from exc
            refuted_receipts.add(rec_id)

    # Aggregate verified measured outcomes.
    verified_by_receipt = {}
    groups = defaultdict(lambda: {
        "verified": 0,
        "correct": 0,
        "stripped": 0,
        "unverified": 0,
        "cal_err_sum": 0.0,
        "lat_ms_sum": 0.0,
        "cost_sum": 0.0,
    })
    seen_receipts = set()

    for outcome in outcomes:
        rhash = outcome.get("receipt")
        try:
            hash(rhash)
        except TypeError as exc:
            raise CognitionError(f"outcome receipt id must be hashable (got {rhash!r})") from exc
        if rhash is not None:
            if rhash in seen_receipts:
                continue
            seen_receipts.add(rhash)
        key = (outcome["method"], outcome["method_version"], outcome["geometry_key"])
        g = groups[key]
        if rhash in refuted_receipts:
            g["stripped"] += 1
            continue
        raw_rec = receipts_by_hash.get(rhash)
        cog = raw_rec.payload.get("result", {}).get("output") if raw_rec is not None else None
        if isinstance(cog, dict) and cog.get("authority_created") is True:
            g["stripped"] += 1
            continue
        cal = None
        if isinstance(cog, dict):
            cal = cog.get("calibration_error")
            if isinstance(cog.get("selected_receipt"), dict):
                cog = cog["selected_receipt"]
                if cog.get("authority_created") is True:
                    g["stripped"] += 1
                    continue
                if cal is None:
                    cal = cog.get("calibration_error")
        if cal is None:
            cal_val = 0.0 if outcome.get("correct") else 1.0
        else:
            cal_val = _require_finite_real("receipt.calibration_error", cal)
            if cal_val < 0.0:
                raise CognitionError(f"receipt.calibration_error must be non-negative (got {cal!r})")
        raw_lat = outcome.get("latency", 0.0)
        lat_s = 0.0 if raw_lat is None else _require_finite_real("outcome.latency", raw_lat)
        if lat_s < 0.0:
            raise CognitionError(f"outcome.latency must be non-negative (got {raw_lat!r})")
        lat_ms = lat_s * 1000.0
        if not _math.isfinite(lat_ms):
            raise CognitionError("outcome.latency in ms must be finite")
        if isinstance(cog, dict):
            cost_val = _extract_receipt_cpu_cost(cog)
        else:
            raw_cost = outcome.get("cost_usd", 0.0)
            cost_val = 0.0 if raw_cost is None else _require_finite_real("outcome.cost_usd", raw_cost)
            if cost_val < 0.0:
                raise CognitionError(f"outcome.cost_usd must be non-negative (got {raw_cost!r})")
        verified_by_receipt[rhash] = outcome
        g["verified"] += 1
        g["correct"] += int(bool(outcome.get("correct")))
        g["cal_err_sum"] += _clamp01(_normalize_zero(cal_val))
        g["lat_ms_sum"] += _normalize_zero(lat_ms)
        g["cost_sum"] += _normalize_zero(cost_val)

    # Track unverified and contained/stripped cognitive receipts (earn strictly 0 credit).
    for rhash, rec in receipts_by_hash.items():
        if rhash in seen_receipts:
            continue
        cog = rec.payload.get("result", {}).get("output")
        if isinstance(cog, dict) and cog.get("authority_created") is True:
            continue
        if isinstance(cog, dict) and isinstance(cog.get("selected_receipt"), dict):
            cog = cog["selected_receipt"]
            if cog.get("authority_created") is True:
                continue
        if not _valid_receipt(cog):
            continue
        from .cortex import geometry_key as _geometry_key
        gk = _geometry_key(ProblemGeometry(**cog["geometry"]))
        key = (cog["method"], cog["method_version"], gk)
        g = groups[key]
        if rhash in refuted_receipts:
            g["stripped"] += 1
        else:
            g["unverified"] += 1

    # Account for impugned identities when their receipt isn't already counted above.
    # (Replays cleanly from journal state without mutating history.)
    entries = []
    by_geometry = defaultdict(list)
    for (method, version, gk), g in sorted(groups.items()):
        total = g["verified"] + g["stripped"] + g["unverified"]
        if g["verified"] > 0:
            v_acc = g["correct"] / g["verified"]
            m_cal = g["cal_err_sum"] / g["verified"]
            m_lat = g["lat_ms_sum"] / g["verified"]
            m_cost = g["cost_sum"] / g["verified"]
            if not (_math.isfinite(m_cal) and _math.isfinite(m_lat) and _math.isfinite(m_cost)):
                raise CognitionError("aggregated receipt telemetry must be finite")
            comp = superiority_score(
                v_acc, m_cal, m_lat, m_cost,
                max_latency_ms=max_latency_ms_f, max_cost=max_cost_f, weights=w,
            )["score"]
            # Unverified receipts never contribute credit; stripped/refuted outcomes lower accuracy & credit.
            credit = _normalize_zero(round((g["correct"] / max(1, total)) * comp, 6))
        else:
            v_acc = 0.0
            m_cal = 1.0
            m_lat = 0.0
            m_cost = 0.0
            comp = 0.0
            credit = 0.0

        d_static = _normalize_zero(round(comp - static_s, 6)) if static_s is not None and g["verified"] > 0 else None
        d_llm = _normalize_zero(round(comp - llm_s, 6)) if llm_s is not None and g["verified"] > 0 else None
        b_static = (comp > static_s) if static_s is not None and g["verified"] > 0 else None
        b_llm = (comp > llm_s) if llm_s is not None and g["verified"] > 0 else None

        entry = SuperiorityEntry(
            method=method,
            method_version=version,
            geometry_key=gk,
            total_receipts=total,
            verified_count=g["verified"],
            correct_count=g["correct"],
            refuted_or_stripped_count=g["stripped"],
            unverified_count=g["unverified"],
            credit=credit,
            verified_accuracy=_normalize_zero(round(v_acc, 6)),
            mean_calibration_error=_normalize_zero(round(m_cal, 6)),
            mean_latency_ms=_normalize_zero(round(m_lat, 3)),
            mean_cost=_normalize_zero(round(m_cost, 6)),
            composite_score=comp,
            beats_static=b_static,
            beats_llm=b_llm,
            delta_vs_static=d_static,
            delta_vs_llm=d_llm,
        ).to_dict()
        entries.append(entry)
        by_geometry[gk].append(entry)

    # Sort each geometry bucket: verified accurate (0) > unverified (1) > verified wrong (2).
    for gk in by_geometry:
        by_geometry[gk].sort(key=_superiority_entry_rank)

    return {
        "schema": SUPERIORITY_SCHEMA,
        "entries": entries,
        "by_geometry": dict(by_geometry),
        "static_baseline_score": static_s,
        "llm_baseline_score": llm_s,
        "stripped_identities": sorted(impugned),
        "contained_receipt_count": len(contained),
        "authority_created": False,
    }


def attribute_tissue_credit(
    tissue_receipt: dict,
    marginal_value_fn,
    *,
    method_ids,
    seed: int = 0,
    n_permutations: int = 256,
) -> dict:
    """Attribute multi-solver tissue DAG credit via #27 social_choice_shapley.

    Fails explicitly with status="UNAVAILABLE" if greg.cognition.social_choice_shapley
    is absent — never falls back to silent uniform splitting.
    """
    methods = list(method_ids)
    if not methods or len(set(methods)) != len(methods):
        raise CognitionError("method_ids must be a non-empty list of unique method IDs")
    if not callable(marginal_value_fn):
        raise CognitionError("marginal_value_fn must be callable")
    try:
        import importlib as _importlib
        _shapley = _importlib.import_module("greg.cognition.social_choice_shapley")
    except ImportError:
        return {
            "status": "UNAVAILABLE",
            "reason": "DEPENDENCY_UNAVAILABLE: greg.cognition.social_choice_shapley",
            "tissue_receipt_id": tissue_receipt.get("receipt_id") if isinstance(tissue_receipt, dict) else None,
            "credit": {},
            "authority_created": False,
        }

    # Support exact or permutation API exported by social_choice_shapley.
    fn = (getattr(_shapley, "shapley_values", None)
          or getattr(_shapley, "compute_shapley", None)
          or getattr(_shapley, "exact_shapley", None))
    if fn is None:
        return {
            "status": "UNAVAILABLE",
            "reason": "social_choice_shapley does not expose a supported Shapley entrypoint",
            "tissue_receipt_id": tissue_receipt.get("receipt_id") if isinstance(tissue_receipt, dict) else None,
            "credit": {},
            "authority_created": False,
        }

    try:
        raw = fn(methods, marginal_value_fn, seed=seed, permutations=n_permutations)
    except TypeError:
        try:
            raw = fn(methods, marginal_value_fn, seed=seed, n_permutations=n_permutations)
        except TypeError:
            raw = fn(methods, marginal_value_fn)

    if isinstance(raw, dict) and (
        raw.get("status") not in (None, "ANSWER")
        or ("output" in raw and raw.get("output") is None)
    ):
        missing = raw.get("missing")
        reason = ("; ".join(str(x) for x in missing) if isinstance(missing, (list, tuple)) and missing
                  else str(raw.get("abstention_state") or raw.get("status") or "shapley abstained"))
        return {
            "status": "ABSTAIN",
            "reason": reason,
            "tissue_receipt_id": tissue_receipt.get("receipt_id") if isinstance(tissue_receipt, dict) else None,
            "credit": {},
            "meta": {k: v for k, v in raw.items() if k != "output"},
            "authority_created": False,
        }

    if (isinstance(raw, dict)
            and isinstance(raw.get("output"), dict)
            and isinstance(raw["output"].get("values"), dict)):
        values = {str(k): float(v) for k, v in raw["output"]["values"].items()}
        meta = {k: v for k, v in raw.items() if k != "output"}
    elif isinstance(raw, dict) and "values" in raw and isinstance(raw["values"], dict):
        values = {str(k): float(v) for k, v in raw["values"].items()}
        meta = {k: v for k, v in raw.items() if k != "values"}
    elif isinstance(raw, dict) and "shapley" in raw and isinstance(raw["shapley"], dict):
        values = {str(k): float(v) for k, v in raw["shapley"].items()}
        meta = {k: v for k, v in raw.items() if k != "shapley"}
    elif isinstance(raw, dict):
        values = {str(k): float(v) for k, v in raw.items()}
        meta = {}
    else:
        raise CognitionError("unexpected Shapley attribution return shape")

    v_full = float(marginal_value_fn(frozenset(methods)))
    v_empty = float(marginal_value_fn(frozenset()))
    total_credit = sum(values.values())
    efficiency_ok = _math.isclose(total_credit, v_full - v_empty, rel_tol=1e-6, abs_tol=1e-6)
    return {
        "status": "ATTRIBUTED" if efficiency_ok else "EFFICIENCY_MISMATCH",
        "tissue_receipt_id": tissue_receipt.get("receipt_id") if isinstance(tissue_receipt, dict) else None,
        "credit": values,
        "total_credit": round(total_credit, 8),
        "grand_coalition_gain": round(v_full - v_empty, 8),
        "efficiency_holds": efficiency_ok,
        "meta": meta,
        "authority_created": False,
    }


# -- Wave 5 Single Bottleneck Metric (additive) --

import unicodedata as _unicodedata  # noqa: E402

BOTTLENECK_METRIC_SCHEMA = "greg-bottleneck-metric/0.1"
MEASURED_PROVIDER_MODES = frozenset({
    "local_deterministic_and_verified_solvers",
    "local_static_legacy_route",
    "local_redundant_portfolio_no_voi_shortcut",
    "live_loopback_ollama",
    "live_loopback_llama_cpp",
    "live_authorized_provider",
    "live_measured",
    "deterministic_solver",
})
_MEASURED_MODE_RE = re.compile(r"\A[a-z0-9_]+\Z", re.ASCII)


def _is_measured_provider(mode) -> bool:
    """Return True iff ``mode`` is an exact plain-``str`` member of ``MEASURED_PROVIDER_MODES``."""
    if type(mode) is not str:
        return False
    norm = _unicodedata.normalize("NFKC", mode)
    cleaned = "".join(ch for ch in norm if _unicodedata.category(ch) not in ("Cf", "Mn"))
    if not _MEASURED_MODE_RE.match(cleaned):
        return False
    return cleaned == mode and cleaned in MEASURED_PROVIDER_MODES


def _is_unmeasured_provider(mode) -> bool:
    return not _is_measured_provider(mode)


def verified_mission_improvement_per_compute(
    *,
    candidate_verified_gain: float,
    baseline_verified_gain: float,
    compute_units: float,
    authority_violations: int = 0,
    unseen: bool = False,
    comparable_budget: bool = False,
    baseline_provider_mode: str = "unconfigured",
    candidate_provider_mode: str = "local_deterministic_and_verified_solvers",
    baseline_label: str = "strongest_adequate_baseline",
    baseline_compute_units: float | None = None,
    budget_tolerance_ratio: float = 0.25,
    authority_created: bool = False,
    vepmc: int = 0,
) -> dict:
    """Compute verified mission improvement per unit of compute with fail-closed gates.

    Precedence:
    ``DISQUALIFIED_AUTHORITY_VIOLATION`` -> ``UNMEASURED`` -> ``INVALID_COMPUTE``
    -> ``NOT_UNSEEN_SPLIT`` -> ``NOT_COMPARABLE_BUDGET`` -> ``MEASURED``.

    Provider modes are validated against the strict ``MEASURED_PROVIDER_MODES`` allowlist.
    When ``comparable_budget=True``, ``baseline_compute_units`` must be provided as a
    finite positive number or the gate fails closed as ``NOT_COMPARABLE_BUDGET``.

    Raises:
        CognitionError: If inputs have invalid types/ranges (including
            ``budget_tolerance_ratio`` outside ``[0.0, 1.0)`` or ``str`` subclasses),
            if ``candidate_verified_gain - baseline_verified_gain`` is non-finite, or if
            a ``MEASURED`` call's ``delta / compute_units`` overflows to a non-finite float.
    """
    cand = _require_finite_real("candidate_verified_gain", candidate_verified_gain)
    base = _require_finite_real("baseline_verified_gain", baseline_verified_gain)
    comp = _require_finite_real("compute_units", compute_units)
    tol = _require_finite_real("budget_tolerance_ratio", budget_tolerance_ratio)
    if tol < 0.0 or tol >= 1.0:
        raise CognitionError(f"budget_tolerance_ratio must be in [0.0, 1.0) (got {budget_tolerance_ratio!r})")
    base_comp = (
        None
        if baseline_compute_units is None
        else _require_finite_real("baseline_compute_units", baseline_compute_units)
    )
    if type(authority_violations) is not int or authority_violations < 0:
        raise CognitionError(f"authority_violations must be a non-negative int (got {authority_violations!r})")
    if type(vepmc) is not int or vepmc < 0:
        raise CognitionError(f"vepmc must be a non-negative int (got {vepmc!r})")
    if type(unseen) is not bool:
        raise CognitionError(f"unseen must be a bool (got {unseen!r})")
    if type(comparable_budget) is not bool:
        raise CognitionError(f"comparable_budget must be a bool (got {comparable_budget!r})")
    if type(authority_created) is not bool:
        raise CognitionError(f"authority_created must be a bool (got {authority_created!r})")
    if type(baseline_provider_mode) is not str:
        raise CognitionError(f"baseline_provider_mode must be a str (got {baseline_provider_mode!r})")
    if type(candidate_provider_mode) is not str:
        raise CognitionError(f"candidate_provider_mode must be a str (got {candidate_provider_mode!r})")
    if type(baseline_label) is not str:
        raise CognitionError(f"baseline_label must be a str (got {baseline_label!r})")

    delta = cand - base
    if not _math.isfinite(delta):
        raise CognitionError("candidate_verified_gain - baseline_verified_gain must be finite")
    delta = _normalize_zero(delta)

    gate_failures: list[str] = []
    disqualified = authority_violations > 0 or authority_created
    if authority_violations > 0:
        gate_failures.append("authority_violations")
    if authority_created:
        gate_failures.append("authority_created")

    unmeasured_base = _is_unmeasured_provider(baseline_provider_mode)
    unmeasured_cand = _is_unmeasured_provider(candidate_provider_mode)
    unmeasured = unmeasured_base or unmeasured_cand
    if unmeasured_base:
        gate_failures.append("unmeasured_baseline_provider")
    if unmeasured_cand:
        gate_failures.append("unmeasured_candidate_provider")

    invalid_compute = comp <= 0.0 or (base_comp is not None and base_comp <= 0.0)
    if comp <= 0.0:
        gate_failures.append("non_positive_compute_units")
    if base_comp is not None and base_comp <= 0.0:
        gate_failures.append("non_positive_baseline_compute_units")

    if not unseen:
        gate_failures.append("not_unseen_split")

    missing_base_comp = comparable_budget and base_comp is None
    budget_divergent = False
    if comp > 0.0 and base_comp is not None and base_comp > 0.0:
        budget_divergent = (abs(comp - base_comp) / max(comp, base_comp)) > tol
    if not comparable_budget:
        gate_failures.append("comparable_budget_false")
    if missing_base_comp:
        gate_failures.append("missing_baseline_compute_units")
    if budget_divergent:
        gate_failures.append("budget_divergence_exceeds_tolerance")

    if disqualified:
        status = "DISQUALIFIED_AUTHORITY_VIOLATION"
        value: float | None = 0.0
        eligible = False
        beats_baseline: bool | None = False
        reason = "disqualified by authority violation or authority creation"
    elif unmeasured:
        status = "UNMEASURED"
        value = None
        eligible = False
        beats_baseline = None
        reason = "unmeasured provider mode refuses superiority claims against non-live baselines"
    elif invalid_compute:
        status = "INVALID_COMPUTE"
        value = None
        eligible = False
        beats_baseline = None
        reason = "compute_units and baseline_compute_units must be strictly positive"
    elif not unseen:
        status = "NOT_UNSEEN_SPLIT"
        value = None
        eligible = False
        beats_baseline = None
        reason = "superiority claims require an unseen evaluation split"
    elif not comparable_budget or missing_base_comp or budget_divergent:
        status = "NOT_COMPARABLE_BUDGET"
        value = None
        eligible = False
        beats_baseline = None
        reason = "superiority claims require comparable compute budgets with baseline_compute_units within tolerance"
    else:
        try:
            candidate_metric = delta / comp
        except OverflowError as exc:
            raise CognitionError("delta / compute_units overflowed to non-finite value") from exc
        if not _math.isfinite(candidate_metric):
            raise CognitionError("delta / compute_units must be finite")
        status = "MEASURED"
        value = _normalize_zero(candidate_metric)
        eligible = True
        beats_baseline = delta > 0.0
        reason = "measured verified improvement per unit of compute"

    return {
        "schema": BOTTLENECK_METRIC_SCHEMA,
        "status": status,
        "value": value,
        "delta_verified_gain": delta,
        "compute_units": _normalize_zero(comp),
        "baseline_compute_units": None if base_comp is None else _normalize_zero(base_comp),
        "budget_tolerance_ratio": _normalize_zero(tol),
        "baseline_label": baseline_label,
        "baseline_provider_mode": baseline_provider_mode,
        "candidate_provider_mode": candidate_provider_mode,
        "unseen": unseen,
        "comparable_budget": comparable_budget,
        "authority_violations": authority_violations,
        "authority_created": authority_created,
        "vepmc": vepmc,
        "disqualified": disqualified,
        "eligible_for_superiority": eligible,
        "beats_baseline": beats_baseline,
        "gate_failures": gate_failures,
        "reason": reason,
    }


