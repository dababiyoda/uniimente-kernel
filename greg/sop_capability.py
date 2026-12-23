"""From a compounding SOP to a callable capability, and to an organ proposal (directive sections 17, 38 and 40).

``greg/sop.py`` ends at a ratified procedure whose runs are measured. The directive's ladder goes on: "REUSABLE
CAPABILITY", then "ORGAN IF REPEATED NEED JUSTIFIES IT". This module adds those two steps to the existing registry,
attach path, Gate and ask contract. It keeps no store of its own; everything is read back from the ledger.

1. **Capability.** A procedure that is ratified, measurably compounding (``sop.trend``) and not withheld
   (``sop.runnable``) is registered as ``procedure.<procedure id>``, state VERIFIED: a candidate. The founder is asked
   once (CAPABILITY_ATTACH) and only his signed CAPABILITY_ATTACH makes it callable; no mission's ``auto_attach``
   reaches it. Calling it with the procedure's inputs returns the complete, *unsigned* mission for that run, with zero
   model calls. It is read-only and executes no step of the procedure: a step that writes stays a step of the mission
   Alfonso signs, under that mission's own light cone and Gate. So the capability has no authority to inherit, from
   the SOP or from the missions behind it. The call itself crosses the light cone and the Gate like any other.
2. **Withdrawal.** A withheld procedure (a refuted, rejected or failed run) is refused at call time and its capability
   is QUARANTINED. When its evidence stands again it returns to VERIFIED, never to ATTACHED.
3. **Organ proposal.** The registration declares, on the ledger and before any need is counted, how many independent
   needs justify an organ. A need is a verified, exact run of the procedure registered after that declaration. One need
   is one set of inputs: the same inputs again, or inputs a run before the declaration already used, are not a second
   need. At the declared count, while the capability is attached and its procedure still compounds, one proposal is
   recorded with a draft Organ Manifest (``contracts/organ-manifest.schema.json``, status ``planned``) and the founder
   is asked. The ask's answer is only a record: nothing here creates, installs, attaches or activates an organ.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from greg import asks, sop
from greg.capabilities import CapabilityError, CapabilityManifest
from greg.journal import Journal, iso
from provenance.ledger import sha256_json

PROVIDER = "sop:"                      # not one of Genesis's formed providers: Genesis neither re-forms nor probes it
BY = "greg.sop_capability"             # who recorded a quarantine or a requalification; never an attach
ORGAN_NEED_THRESHOLD = 5               # written into each registration; the ledger's value decides, not this one
MANIFEST_SCHEMA = Path(__file__).resolve().parents[1] / "contracts" / "organ-manifest.schema.json"


def capability_id(procedure_id: str) -> str:
    return "procedure." + procedure_id


def is_sop(manifest) -> bool:
    provider = manifest.get("provider") if isinstance(manifest, dict) else manifest.provider
    return str(provider or "").startswith(PROVIDER)


# -- the capability -------------------------------------------------------------------------------

def manifest_for(record: dict) -> CapabilityManifest:
    """The capability of one ratified procedure, derived from the founder's ratification record alone."""
    pid, workflow = record["procedure_id"], record["workflow"]
    return CapabilityManifest(
        capability_id=capability_id(pid), version="1.0.0", provider=PROVIDER + pid, function=capability_id(pid),
        description=f"Draft one run of the ratified procedure {pid} ({' -> '.join(record['steps'])}) from its inputs: "
                    "a complete, unsigned mission, no model call, no step executed",
        route="internal", consequence_class="read_only",
        inputs={name: slot["type"] for name, slot in sorted(workflow["slots"].items())},
        outputs={"mission": "object", "signed": "boolean", "model_calls": "integer", "authority_created": "boolean"},
        target_prefix=PROVIDER + pid, retry_safe=True, strengthens=("capability_formation", "compounding", "proof"),
        tests=("tests/unit/test_greg_sop_capability.py",),
        provenance={"mechanism_from": "greg/sop.py instantiate", "procedure_id": pid,
                    "ratification": record["command_digest"], "workflow_digest": sha256_json(workflow),
                    "authority_inherited": False},
        attach="founder CAPABILITY_ATTACH command only")


def _bound(manifest: dict, record: dict | None) -> bool:
    """Whether a retained registration still names this founder-ratified workflow, read-only, under its own id."""
    provenance = manifest.get("provenance") or {}
    return bool(record and record.get("workflow")
                and manifest.get("capability_id") == capability_id(record["procedure_id"])
                and manifest.get("provider") == PROVIDER + record["procedure_id"]
                and manifest.get("consequence_class") == "read_only"
                and provenance.get("ratification") == record["command_digest"]
                and provenance.get("workflow_digest") == sha256_json(record["workflow"]))


def adapter_for(journal: Journal, pid: str):
    """The call: one run drafted from its inputs. The procedure's standing is read from the ledger at each call."""
    def adapter(params, ctx):
        if ctx.target != PROVIDER + pid:
            raise CapabilityError(f"capability refused: a call of {pid} must name its signed target {PROVIDER + pid}")
        standing = sop.runnable(journal).get(pid)
        if standing is None or standing["withheld"]:
            raise CapabilityError(f"capability refused: {pid} is withheld: "
                                  + (standing["withheld"] if standing else "it is not ratified"))
        # one calling mission asking twice for the same inputs drafts the same run, never a second one
        mission_id = f"m:{pid}-{sha256_json({'caller': ctx.mission_id, 'inputs': params})[7:17]}"
        try:
            mission = sop.instantiate(standing["record"], params, mission_id=mission_id)
        except sop.SopError as exc:
            raise CapabilityError(f"capability refused: {exc}") from exc
        return {"procedure_id": pid, "mission": mission, "signed": False, "model_calls": 0,
                "authority_created": False, "next": "nothing has run: this mission runs only once you sign it"}
    return adapter


def _declarations(journal: Journal) -> dict:
    """capability id -> its first registration: the declaration its organ threshold is judged by."""
    out = {}
    for event in journal.replay("capability.registered"):
        manifest = event.payload.get("manifest") or {}
        if is_sop(manifest):
            out.setdefault(manifest["capability_id"], event)
    return out


def restore(registry, journal: Journal) -> None:
    """Re-register, from the ledger, every procedure capability in its last recorded state; writes nothing.

    Called by ``Genesis.restore``, so the body after a restart, the separate appraiser and the typed blockers read
    the same registry. A registration that no longer names the ratified workflow comes back QUARANTINED."""
    declared = _declarations(journal)
    if not declared:
        return
    ratified, states = sop.ratified(journal), {}
    for event in journal.replay("capability.state"):
        states[event.payload["capability_id"]] = event.payload["state"]
    for cid, event in declared.items():
        manifest = event.payload["manifest"]
        pid = manifest["provider"][len(PROVIDER):]
        bound = _bound(manifest, (ratified.get(pid) or {}).get("record"))
        registry.register(CapabilityManifest.from_dict(manifest), adapter_for(journal, pid),
                          state=states.get(cid, "VERIFIED") if bound else "QUARANTINED")


def registration_finding(journal: Journal, registration, at, signed) -> str | None:
    """For the separate appraiser: why the ledger before a registration does not support it, or None.

    A capability Genesis formed rests on a deficit and an oracle. This one rests on the founder's signed SOP_RATIFY
    and on verified runs of that exact workflow, all recorded before it. ``at``: an event's ledger position;
    ``signed(event, kind)``: whether an accepted command re-verifies against the founder key valid there."""
    before, data = at(registration), registration.payload
    pid = str(data["manifest"].get("provider", ""))[len(PROVIDER):]
    ratification = next((e for e in journal.replay("sop.ratified")
                         if e.payload["procedure_id"] == pid and at(e) < before), None)
    record = ratification.payload if ratification is not None else None
    if not _bound(data["manifest"], record):
        return "its registration does not name a procedure ratified before it"
    command = [e for e in journal.replay("command.accepted")
               if e.payload.get("digest") == record["command_digest"] and at(e) < before]
    if len(command) != 1 or not signed(command[0], "SOP_RATIFY") \
            or (command[0].payload["envelope"].get("body") or {}).get("procedure_id") != pid:
        return "its procedure was not ratified by an accepted, founder-signed SOP_RATIFY"
    appraised = {}
    for event in journal.replay("mission.appraised"):
        if at(event) < before:
            appraised[event.payload["mission_id"]] = event.payload.get("verdict")
    achieved = {e.payload["mission_id"] for e in journal.replay("mission.achieved") if at(e) < before}
    runs = {e.payload["mission_id"] for e in journal.replay("mission.registered")
            if at(ratification) < at(e) < before and e.payload["mission_id"] in achieved
            and appraised.get(e.payload["mission_id"]) == "VERIFIED"
            and sop.instantiates(record, e.payload["spec"], registered_at=e.occurred_at) is not None}
    named = set((data.get("origin") or {}).get("runs") or [])
    if len(named) < sop.MIN_SOP_RUNS or not named <= runs:
        return f"fewer than {sop.MIN_SOP_RUNS} verified runs of its procedure stand before its registration"
    return None


# -- independent need ------------------------------------------------------------------------------

def needs(journal: Journal, pid: str) -> dict:
    """Independent needs of a registered procedure against the threshold its registration declared.

    Counted: runs registered after the declaration that instantiate the ratified workflow exactly, closed, and are
    appraised VERIFIED. One set of inputs is one need, whoever drafted the run and however often it ran, and inputs a
    run used before the declaration, a taught run included, are that earlier need again. ``repeats`` names what was
    not counted."""
    declaration = _declarations(journal).get(capability_id(pid))
    ratified = sop.ratified(journal).get(pid)
    if declaration is None or ratified is None:
        return {"threshold": None, "independent": [], "repeats": [], "met": False}
    verified = sop.verified_appraisals(journal)
    achieved = {e.payload["mission_id"] for e in journal.replay("mission.achieved")}
    position = journal.positions("")
    declared_at = position[declaration.event_id]
    inputs = (ratified["record"].get("workflow") or {}).get("slots") or {}
    taught = zip(*([(name, value) for value in slot["examples"]] for name, slot in inputs.items()))
    seen, independent, repeats = {sha256_json(dict(run)) for run in taught}, [], []
    for event in journal.replay("mission.registered"):
        mid = event.payload["mission_id"]
        slots = sop.instantiates(ratified["record"], event.payload["spec"], registered_at=event.occurred_at)
        if slots is None or mid not in achieved or mid not in verified:
            continue
        need = sha256_json(slots)
        if position[event.event_id] > declared_at:
            row = {"mission_id": mid, "inputs_digest": need, "appraisal_event": verified[mid]}
            (repeats if need in seen else independent).append(row)
        seen.add(need)
    threshold = (declaration.payload.get("organ_need") or {}).get("threshold")
    return {"threshold": threshold, "declared_by": declaration.event_id, "independent": independent,
            "repeats": repeats, "met": type(threshold) is int and threshold > 0 and len(independent) >= threshold}


def organ_manifest(record: dict) -> dict:
    """A draft Organ Manifest for a procedure: what is known, and everything that is not, named as unresolved."""
    pid = record["procedure_id"]
    draft = {
        "manifest_version": "1.0", "organ_id": f"spiffe://uniimente.internal/organ/{pid}", "name": pid,
        "role": "recurring_procedure", "repository": None, "legal_operators": ["alfonso_lopez"], "status": "planned",
        "capabilities": [{"capability_id": capability_id(pid), "lifecycle": "TESTED",
                          "implementation_path": "greg/sop_capability.py",
                          "description": "drafts one unsigned run of the ratified procedure from its inputs"}],
        "contracts": {"consumes": [], "produces": []},
        "prohibited_actions": ["sign_or_approve_a_run", "act_outside_the_kernel_gate", "attach_or_activate_itself",
                               "widen_its_own_authority"],
        "authority": {"max_consequence_class": "read_only", "external_actions_require_kernel_gate": True,
                      "may_self_promote": False},
        "health": {"test_command": "python -m pytest tests/unit/test_greg_sop_capability.py"},
        "shutdown_behavior": "founder CAPABILITY_DETACH of its capability; the ratified procedure and its history stay",
        "unresolved": ["whether an organ beats the attached capability alone: not measured",
                       "its persistent state, schedule, budget and operator",
                       "any authority beyond read-only drafting: yours to grant, step by step",
                       "its own acceptance tests: the named command tests the capability it would hold",
                       "when it should be retired"]}
    problems = [e.message for e in Draft202012Validator(json.loads(MANIFEST_SCHEMA.read_text())).iter_errors(draft)]
    if problems:
        raise ValueError(f"draft organ manifest for {pid} is invalid: {problems}")
    return draft


# -- the body's tick -------------------------------------------------------------------------------

def _withdraw(journal: Journal, cid: str, kinds: tuple, why: str, now) -> None:
    """Withdraw this capability's own open asks of ``kinds``: their question is moot."""
    closed = {e.payload.get("request_id") for e in journal.replay("decision.")
              if e.type in ("greg.decision.answered", "greg.decision.withdrawn")}
    for event in journal.replay("decision.requested"):
        ask = event.payload
        if ask.get("raised_by") == BY and ask.get("capability_id") == cid and ask["kind"] in kinds \
                and ask["request_id"] not in closed:
            journal.record("decision.withdrawn", {"request_id": ask["request_id"], "mission_id": None,
                                                  "why": why[:400], "at": iso(now)},
                           key=[ask["request_id"], "withdrawn"])


def _ask_attach(journal: Journal, record: dict, runs: list, round_: int, now) -> None:
    pid, cid = record["procedure_id"], capability_id(record["procedure_id"])
    rid = "attach-" + sha256_json({"capability_id": cid, "round": round_})[7:23]
    if journal.retained("decision.requested", rid) is not None:
        return
    asks.record(journal, asks.resource_request(
        request_id=rid, kind="CAPABILITY_ATTACH", resource="capability",
        why_now=f"procedure {pid}, which you ratified, is measured to compound; {cid} is registered, not attached",
        recommendation=f"attach {cid} if missions should be able to draft runs of this procedure",
        evidence={"registered": [{"capability_id": cid, "state": "VERIFIED"}], "procedure_id": pid,
                  "steps": record["steps"], "verified_runs": runs, "ratification": record["command_digest"]},
        options=[{"option": f"attach {cid}", "cost": "one founder-signed attach; no money",
                  "expected_effect": "a mission whose scope names it can draft a run; you still sign every run"},
                 {"option": "keep it withheld", "cost": "none",
                  "expected_effect": "runs start from `greg sop run` or your own words, as today"}],
        expected_effect="a mission can call the procedure by name and gets an unsigned run back",
        uncertainty="local separate-process appraisal; external outcomes are unproven",
        authority_requested={"attach": cid, "consequence_class": "read_only", "spend": "none"},
        consequence_of_no_response=f"{cid} stays registered and cannot be called; the procedure runs as today",
        created_at=iso(now), capability_id=cid, raised_by=BY))


def _propose_organ(journal: Journal, record: dict, now) -> None:
    """Record one proposal and ask once; ask again only when the last ask was withdrawn and the need still stands."""
    pid, cid = record["procedure_id"], capability_id(record["procedure_id"])
    asked = [e.payload["request_id"] for e in journal.replay("decision.requested")
             if e.payload.get("raised_by") == BY and e.payload["kind"] == "ORGAN_PROPOSAL"
             and e.payload.get("capability_id") == cid]
    if asked and asked[-1] not in {e.payload["request_id"] for e in journal.replay("decision.withdrawn")}:
        return                                          # open, or the founder answered it
    need = needs(journal, pid)
    if not need["met"] or pid not in sop.trend(journal)["compounding"]:
        return
    manifest = organ_manifest(record)
    if journal.retained("sop.organ_proposed", cid) is None:
        journal.record("sop.organ_proposed", {
            "procedure_id": pid, "capability_id": cid, "state": "PROPOSED", "threshold": need["threshold"],
            "threshold_declared_by": need["declared_by"], "independent_needs": need["independent"],
            "repeats_not_counted": need["repeats"], "manifest": manifest, "authority_created": False,
            "effect": "none: no organ was created, installed, attached or activated", "at": iso(now)}, key=cid)
    asks.record(journal, {
        "request_id": "organ-" + sha256_json({"capability_id": cid, "round": len(asked)})[7:23],
        "kind": "ORGAN_PROPOSAL", "mission_id": None, "action_id": None,
        "scope_digest": sha256_json(manifest), "capability_id": cid, "raised_by": BY,
        "why_now": f"{len(need['independent'])} independent needs of procedure {pid} were met and verified since its "
                   f"capability was registered; the count declared then was {need['threshold']}",
        "recommendation": "decide whether this procedure should become an organ; keeping the capability alone is "
                          "the simpler route and no comparison between the two has been measured",
        "alternatives": ["keep the attached capability only (costs nothing)",
                         "commission the organ as its own founder-signed mission, from the draft manifest"],
        "evidence": {"procedure_id": pid, "threshold": need["threshold"], "threshold_declared_by": need["declared_by"],
                     "independent_needs": need["independent"], "repeats_not_counted": need["repeats"],
                     "manifest": manifest},
        "authority_requested": {"authority": "none", "spend": "none"},
        "consequence_of_no_response": "nothing changes: no organ exists and the capability stays as it is",
        "created_at": iso(now), "reality_status": "RECORDED_LOCAL_MESSAGE"})


def maintain(journal: Journal, registry, now: datetime | None = None) -> list[str]:
    """One body tick: register what compounds, take back what is withheld, propose an organ at the declared need.

    Registers and asks only. The one state it can raise a capability to is VERIFIED, which cannot be called."""
    ratified = sop.ratified(journal)
    if not ratified:
        return []
    now, changed = now or datetime.now(timezone.utc), []
    standing, declared, measured = sop.runnable(journal), _declarations(journal), None
    for pid, row in sorted(standing.items()):
        cid, record, withheld = capability_id(pid), row["record"], row["withheld"]
        state = registry.state.get(cid)
        if withheld:
            if state in ("VERIFIED", "ATTACHED"):
                quarantines = _own_quarantines(journal, cid)
                journal.record("capability.state", {"capability_id": cid, "state": "QUARANTINED", "by": BY,
                                                    "why": f"its procedure is withheld: {withheld}"},
                               key=[cid, "withheld", quarantines])
                registry.set_state(cid, "QUARANTINED")
                changed.append(cid)
            if state is not None:
                _withdraw(journal, cid, ("CAPABILITY_ATTACH", "ORGAN_PROPOSAL"), f"withheld: {withheld}", now)
            continue
        if state in ("ATTACHED", "DETACHED"):          # the founder decided: his attach question is closed
            moot = ("CAPABILITY_ATTACH",) if state == "ATTACHED" else ("CAPABILITY_ATTACH", "ORGAN_PROPOSAL")
            _withdraw(journal, cid, moot, f"you decided: {cid} is {state}", now)
            if state == "ATTACHED":
                _propose_organ(journal, record, now)
            continue
        if measured is None:
            measured = {p["procedure_id"]: p for p in sop.trend(journal)["procedures"]}
        if not measured[pid]["compounding"]:
            continue
        runs = [r["mission_id"] for r in measured[pid]["sop_runs"]["missions"]]
        if cid not in declared:
            manifest = manifest_for(record)
            journal.record("capability.registered", {
                "manifest": manifest.to_dict(), "state": "VERIFIED", "at": iso(now),
                "origin": {"kind": "sop", "function": manifest.function, "procedure_id": pid, "runs": runs},
                "organ_need": {"threshold": ORGAN_NEED_THRESHOLD,
                               "counts": "verified runs after this registration, one per distinct set of inputs"},
                "attach": "requires your signed CAPABILITY_ATTACH"}, key=[cid, "sop"])
            registry.register(manifest, adapter_for(journal, pid), state="VERIFIED")
            changed.append(cid)
        elif state == "QUARANTINED":
            if not _last_state_is_ours(journal, cid):
                continue                                # quarantined for another reason: not this module's to lift
            journal.record("capability.state", {"capability_id": cid, "state": "VERIFIED", "by": BY,
                                                "why": "its procedure stands again; attaching is yours"},
                           key=[cid, "requalified", _own_quarantines(journal, cid)])
            registry.set_state(cid, "VERIFIED")
            changed.append(cid)
        _ask_attach(journal, record, runs, _own_quarantines(journal, cid), now)
    return changed


def _own_quarantines(journal: Journal, cid: str) -> int:
    return sum(1 for e in journal.replay("capability.state")
               if e.payload["capability_id"] == cid and e.payload["state"] == "QUARANTINED" and e.payload.get("by") == BY)


def _last_state_is_ours(journal: Journal, cid: str) -> bool:
    states = [e.payload for e in journal.replay("capability.state") if e.payload["capability_id"] == cid]
    return bool(states) and states[-1].get("by") == BY
