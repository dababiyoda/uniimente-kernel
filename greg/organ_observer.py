"""A separate observer that reconciles organ-side records with the Body's Kernel receipts (acceptance E.G5, E.G6).

GREG's appraiser re-runs organ code to check a closure; that is the same code observing itself. This observer is
the other half: it runs in its own process (``python -m greg.organ_observer --home H``), opens the Body ledger
read-only through ``greg.body.observe`` (no writer lock, never a tick), and reads each organ's OWN record:

* DALEOBANKS: the hash-chained DecisionLedger its gate wrote. The chain is re-derived here from the organ's
  documented rule (sha256 of the canonical entry without its hash, ``prev_hash`` linking from 64 zeros), by this
  module's own code: not DALEOBANKS's ``verify_chain`` and not the bridge's projection. Every entry a
  ``daleobanks.publish`` receipt witnessed must be in that chain unchanged, the witnessed range must hold a
  ``publish_attempt``, a live ``publish_result`` must agree with what the receipt counted as published, and when
  the organ records ``greg_mission``/``greg_grant`` they must name the receipt's mission and Gate grant.
  Each publish call's entries share one ``attempt_id``; the observer reports the attempt's lifecycle as the organ
  recorded it (attempted, refused, outcome unknown, provider acknowledged) and never as a verified publication: no
  platform read-back exists. A ``daleobanks.verify`` receipt is matched with the organ's ``content_verified`` entry
  (same content digest, same check results).
* WealthMachine: its receiving interface (``src/services/kernel_assessment_record.py``) claims and completes the
  ``venture.assess`` operation in its own durable bridge state (``events.bridge_state.BridgeState``,
  owner ``wealthmachine``). The observer reads that state with the canonical ledger verifier, read-only, and the
  completed record must name the receipt's mission and Gate grant and hold the digests of the packet and assessment
  the receipt retained. A claim never completed is an unknown outcome; a performed assessment no receipt witnesses
  is reported. A WealthMachine checkout without the interface leaves the receipt UNRECONCILED, never CONSISTENT.
  Every venture receipt must still assert no authority.

Anything that does not reconcile is reported as a contradiction with the evidence; nothing is accepted silently.

It also takes a census of constitutional planes under the Body home and any further roots (E.G6a): the Body ledger
must be the only EvidenceLedger holding grant or receipt records, no ledger there may be anchored to another
constitution hash, and every organ output in a receipt must carry no execution authority.

The observer reads and reports. It grants, writes and authorizes nothing.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ORGAN_CAPABILITIES = ("venture.assess", "daleobanks.publish", "daleobanks.verify")
PLANE_RECORDS = frozenset({"grant", "grant_dispatch", "receipt", "outcome"})
GENESIS = "0" * 64


def _entry_hash(entry: dict) -> str:
    material = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(json.dumps(material, sort_keys=True, separators=(",", ":"), default=str)
                          .encode("utf-8")).hexdigest()


def decision_chain(path: Path) -> dict:
    """The DALEOBANKS DecisionLedger at ``path``, its chain re-derived independently of DALEOBANKS's code."""
    try:
        lines = [line for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    except OSError:
        return {"present": False, "chain_ok": False, "first_bad_seq": None, "entries": []}
    entries, prev, bad = [], GENESIS, None
    for expected, line in enumerate(lines, 1):
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            entry = None
        if bad is None and not (isinstance(entry, dict) and entry.get("seq") == expected
                                and entry.get("prev_hash") == prev and _entry_hash(entry) == entry.get("hash")):
            bad = expected
        if isinstance(entry, dict):
            entries.append(entry)
            prev = entry.get("hash")
    return {"present": True, "chain_ok": bad is None, "first_bad_seq": bad, "entries": entries}


def _workspace(home: Path, mission_id: str) -> Path:
    return home / "workspace" / mission_id.replace(":", "_")


def _receipted(journal, capabilities) -> list[dict]:
    """Each DONE mission action of these capabilities with the Gate receipt it cites."""
    out = []
    for event in journal.replay("mission.action"):
        p = event.payload
        if p.get("capability") not in capabilities or p.get("status") != "DONE":
            continue
        record = journal.ledger.find(p["receipt"]) if p.get("receipt") else None
        out.append({"mission_id": p.get("mission_id"), "action_id": p.get("action_id"),
                    "capability": p.get("capability"), "receipt_hash": p.get("receipt"),
                    "receipt": record.payload if record is not None and record.record_type == "receipt" else None})
    return out


def _lifecycle(held: list[dict]) -> dict:
    """What the organ recorded for each publish attempt, in the organ's own words. Never 'verified': no read-back."""
    attempts: dict[str, dict] = {}
    for e in held:
        p = e.get("payload") or {}
        aid = p.get("attempt_id")
        if not isinstance(aid, str) or e.get("event") not in ("publish_attempt", "publish_gated", "publish_result",
                                                                "external_execution_result"):
            continue
        a = attempts.setdefault(aid, {"attempt_id": aid, "platform": p.get("platform"), "attempted": False,
                                      "refused": None, "outcome_unknown": False, "acknowledgment": None,
                                      "publication_verified": False})
        if e["event"] == "publish_attempt":
            a["attempted"] = True
        elif e["event"] == "publish_gated":
            a["refused"] = p.get("reason")
        elif e["event"] == "external_execution_result" and p.get("outcome") == "unknown":
            a["outcome_unknown"] = True
        elif e["event"] == "publish_result":
            a["acknowledgment"] = p.get("acknowledgment")
    for a in attempts.values():
        a["state"] = ("OUTCOME_UNKNOWN" if a["outcome_unknown"] else "REFUSED" if a["refused"] else
                      "ACKNOWLEDGED" if a["acknowledgment"] == "provider_identifier" else
                      "ATTEMPTED" if a["attempted"] else "INCOMPLETE")
    return attempts


def _reconcile_publish(home: Path, item: dict, organ_path: Path | None) -> dict:
    contradictions = []
    receipt = item["receipt"]
    if receipt is None:
        return {**_ident(item), "correlation": None, "contradictions": [
            "the mission action cites no Gate receipt in the Body ledger"]}
    grant = receipt.get("grant_id")
    output = (receipt.get("result") or {}).get("output")
    if not isinstance(output, dict):
        return {**_ident(item), "grant_id": grant, "correlation": None, "contradictions": [
            "the receipt retained no publish output to reconcile"]}
    path = organ_path or _workspace(home, item["mission_id"]) / "daleobanks" / "decision_ledger.jsonl"
    organ = decision_chain(path)
    claimed = output.get("daleobanks_ledger") or {}
    witnessed = [e for e in claimed.get("tail") or [] if isinstance(e, dict)]
    if not organ["present"]:
        contradictions.append(f"the organ's own record {path} is absent")
    elif not organ["chain_ok"]:
        contradictions.append(f"the organ's chain breaks at seq {organ['first_bad_seq']} (re-derived here)")
    if claimed.get("chain_ok") is True and organ["present"] and not organ["chain_ok"]:
        contradictions.append("the receipt says the organ chain verified; the organ's own record does not")
    by_hash = {e.get("hash"): e for e in organ["entries"]}
    for e in witnessed:
        held = by_hash.get(e.get("hash"))
        if held is None or any(held.get(k) != e.get(k) for k in ("seq", "event", "payload")):
            contradictions.append(f"witnessed organ entry seq {e.get('seq')} is absent from or rewritten in the "
                                  f"organ's record")
    attempts = [by_hash.get(e.get("hash")) or e for e in witnessed if e.get("event") == "publish_attempt"]
    if not attempts:
        contradictions.append("no publish_attempt among the organ entries this receipt witnessed")
    tagged = [a for a in attempts if "greg_mission" in (a.get("payload") or {})
              or "greg_grant" in (a.get("payload") or {})]
    for a in tagged:
        payload = a.get("payload") or {}
        if payload.get("greg_mission") != item["mission_id"] or payload.get("greg_grant") != grant:
            contradictions.append(f"organ publish_attempt seq {a.get('seq')} names mission "
                                  f"{payload.get('greg_mission')!r} grant {payload.get('greg_grant')!r}; the receipt "
                                  f"is mission {item['mission_id']!r} grant {grant!r}")
    if organ["present"] and attempts and tagged == attempts:
        # An organ that records the correlation: any publish it attributes to this mission must be one a receipt
        # witnessed. An unwitnessed one is a publish the Kernel never receipted.
        seen = {a.get("hash") for a in attempts}
        for e in organ["entries"]:
            p = e.get("payload") or {}
            if e.get("event") == "publish_attempt" and p.get("greg_mission") == item["mission_id"] \
                    and p.get("greg_grant") == grant and e.get("hash") not in seen:
                contradictions.append(f"organ publish_attempt seq {e.get('seq')} for this grant is witnessed by no "
                                      f"receipt")
    # What the organ's own record holds at the witnessed positions (the witnessed copy where it holds nothing).
    by_seq = {e.get("seq"): e for e in organ["entries"]}
    held = [by_seq.get(e.get("seq")) or e for e in witnessed]
    live_in_organ = {(e.get("payload") or {}).get("platform") for e in held
                     if e.get("event") == "publish_result" and (e.get("payload") or {}).get("dry_run") is False}
    published = set((output.get("published") or {}).keys())
    if published - live_in_organ:
        contradictions.append(f"the receipt counts {sorted(published - live_in_organ)} as published; the organ "
                              f"recorded no live publish_result there")
    if live_in_organ - published and output.get("status") != "ORGAN_CONTRADICTION":
        contradictions.append(f"the organ recorded a live publish_result on {sorted(live_in_organ - published)} "
                              f"that the receipt does not count")
    if output.get("authority_created") is not False:
        contradictions.append("the publish output does not assert authority_created False")
    lifecycle = _lifecycle(held)
    for a in lifecycle.values():
        if a["attempted"] and a["state"] == "ATTEMPTED" and a["acknowledgment"] is None:
            contradictions.append(f"organ attempt {a['attempt_id']} records no result, refusal or unknown outcome")
        if a["state"] == "ACKNOWLEDGED" and a["platform"] not in published and output.get("status") != "ORGAN_CONTRADICTION":
            contradictions.append(f"organ attempt {a['attempt_id']} was acknowledged by {a['platform']}; the "
                                  f"receipt does not count it")
        if a["state"] == "OUTCOME_UNKNOWN" and a["platform"] in published:
            contradictions.append(f"the receipt counts {a['platform']} as published; the organ recorded the outcome "
                                  f"of attempt {a['attempt_id']} as unknown")
    return {**_ident(item), "grant_id": grant, "organ_record": str(path), "organ_chain_ok": organ["chain_ok"],
            "witnessed_entries": len(witnessed), "receipt_status": output.get("status"),
            "correlation": "metadata" if attempts and tagged == attempts else "content_addressed",
            "attempts": sorted(lifecycle.values(), key=lambda a: a["attempt_id"]),
            "reconciliation": "CONTRADICTED" if contradictions else "RECONCILED",
            "contradictions": contradictions}


def _reconcile_verify(home: Path, item: dict, organ_path: Path | None) -> dict:
    """A daleobanks.verify receipt against the organ's own content_verified entry."""
    receipt = item["receipt"] or {}
    output = (receipt.get("result") or {}).get("output")
    if not isinstance(output, dict) or not output.get("present"):
        return {**_ident(item), "organ_record": None, "reconciliation": "NOTHING_TO_RECONCILE",
                "contradictions": []}
    claimed = (output.get("daleobanks") or {}).get("content_verified")
    if not isinstance(claimed, dict):
        return {**_ident(item), "organ_record": None, "reconciliation": "NO_ORGAN_RECORD",
                "organ_record_reason": "this DALEOBANKS checkout records no content_verified entry", "contradictions": []}
    path = organ_path or _workspace(home, item["mission_id"]) / "daleobanks" / "decision_ledger.jsonl"
    organ = decision_chain(path)
    contradictions = []
    if not organ["present"]:
        contradictions.append(f"the organ's own record {path} is absent")
    elif not organ["chain_ok"]:
        contradictions.append(f"the organ's chain breaks at seq {organ['first_bad_seq']} (re-derived here)")
    entry = next((e for e in organ["entries"] if e.get("hash") == claimed.get("hash")), None)
    if entry is None or entry.get("event") != "content_verified":
        contradictions.append("the content_verified entry the receipt cites is not in the organ's record")
    else:
        p, checks = entry.get("payload") or {}, output.get("daleobanks") or {}
        if "sha256:" + str(p.get("content_sha256")) != output.get("draft_sha256"):
            contradictions.append("the organ verified other content than the draft the receipt names")
        if p.get("ethics_approved") is not (checks.get("ethics") or {}).get("approved") \
                or p.get("critic_blocking_issues") != (checks.get("critic") or {}).get("blocking_issues") \
                or p.get("checks_passed") is not claimed.get("checks_passed"):
            contradictions.append("the organ's recorded check results differ from the receipt's")
        if p.get("greg_mission", item["mission_id"]) != item["mission_id"]:
            contradictions.append(f"the organ's content_verified names mission {p.get('greg_mission')!r}")
    return {**_ident(item), "organ_record": str(path), "reconciliation": "CONTRADICTED" if contradictions
            else "RECONCILED", "contradictions": contradictions}


def _ident(item: dict) -> dict:
    return {"mission_id": item["mission_id"], "action_id": item["action_id"], "capability": item["capability"],
            "receipt_hash": item["receipt_hash"]}


def _wmi_state(home: Path, mission_id: str, path: Path | None, anchor: str) -> dict:
    """WealthMachine's durable bridge state for a mission: its chain checked by the canonical ledger verifier,
    read-only, and its venture.assess operations grouped by Gate grant."""
    from provenance.ledger import EvidenceLedger
    path = path or _workspace(home, mission_id) / "wealthmachine" / "assessment_state.jsonl"
    if not path.is_file():
        return {"present": False, "path": str(path), "chain_ok": False, "operations": {}}
    try:
        ledger = EvidenceLedger(anchor, str(path), read_only=True)
    except ValueError as exc:       # the canonical verifier refuses a rewritten chain at load
        return {"present": True, "path": str(path), "chain_ok": False, "operations": {}, "load_error": str(exc)}
    try:
        ok, _ = ledger.verify_chain()
        events = [r.payload for r in ledger.by_type("event")]
    finally:
        ledger.close()
    operations: dict[str, dict] = {}
    for e in events:
        body = e.get("payload") or {}
        if e.get("type") not in ("bridge.operation.claimed", "bridge.operation.completed") \
                or body.get("operation") != "venture.assess":
            continue
        op = operations.setdefault(body.get("key"), {"claimed": None, "completed": None, "owner_ok": True})
        op["claimed" if e["type"].endswith("claimed") else "completed"] = body
        op["owner_ok"] = op["owner_ok"] and e.get("source", "").endswith("/adapter/wealthmachine") \
            and e.get("actor", "").endswith("/organ/wealthmachine")
    return {"present": True, "path": str(path), "chain_ok": ok is True, "operations": operations}


def _venture(home: Path, item: dict, state: dict) -> dict:
    from provenance.ledger import sha256_json
    contradictions = []
    output = ((item["receipt"] or {}).get("result") or {}).get("output")
    inputs = (output or {}).get("inputs") if isinstance(output, dict) else None
    canonical = (inputs or {}).get("canonical")
    if not isinstance(canonical, dict):
        contradictions.append("the venture receipt retained no canonical organ view")
    else:
        if canonical.get("assessment_execution_authority") is not False:
            contradictions.append("the WealthMachine assessment does not carry execution_authority False")
        if canonical.get("assessment_requires_human_approval") is not True:
            contradictions.append("the WealthMachine assessment does not carry requires_human_approval True")
    grant = (item["receipt"] or {}).get("grant_id")
    claimed = (output or {}).get("organ_record") if isinstance(output, dict) else None
    op = state["operations"].get(grant) if grant else None
    base = {**_ident(item), "grant_id": grant, "organ_record": state["path"] if state["present"] else None}
    if op is None and not (isinstance(claimed, dict) and claimed.get("record")):
        reason = (claimed or {}).get("reason") if isinstance(claimed, dict) else None
        return {**base, "organ_record": None, "reconciliation": "NO_ORGAN_RECORD",
                "organ_record_reason": reason or "the receipt cites no WealthMachine record and none is held for "
                                                 "this grant", "contradictions": contradictions}
    if not state["present"]:
        contradictions.append(f"the receipt cites a WealthMachine record; the organ's state {state['path']} is absent")
    elif not state["chain_ok"]:
        contradictions.append("WealthMachine's durable state fails its chain check")
    if op is None:
        contradictions.append(f"WealthMachine holds no operation for grant {grant!r}")
    elif op["completed"] is None:
        contradictions.append(f"WealthMachine's claim for grant {grant!r} never completed: its outcome is unknown "
                              f"(reconciliation required); the receipt cannot stand on it")
    else:
        done = op["completed"]
        result = done.get("result") or {}
        record = result.get("record") or {}
        if not op["owner_ok"]:
            contradictions.append("the WealthMachine operation was not recorded by the wealthmachine workload")
        if done.get("result_digest") != sha256_json(result):
            contradictions.append("WealthMachine's retained result does not match its own digest")
        expect = {"mission_id": item["mission_id"], "grant_id": grant, "attempt_id": grant,
                  "requested_operation": "venture.assess", "outcome": "assessment_performed",
                  "authority_created": False, "proof_of_demand": False, "requires_human_approval": True}
        for key, value in expect.items():
            if record.get(key) != value:
                contradictions.append(f"WealthMachine's record has {key} {record.get(key)!r}; expected {value!r}")
        if isinstance(inputs, dict):
            if record.get("packet_digest") != sha256_json(inputs.get("packet")):
                contradictions.append("WealthMachine assessed another packet than the receipt retains")
            if record.get("assessment_digest") != sha256_json(inputs.get("assessment")):
                contradictions.append("the assessment the receipt retains is not the one WealthMachine recorded")
            if record.get("decision") != (inputs.get("assessment") or {}).get("go_no_go"):
                contradictions.append("WealthMachine's recorded decision differs from the receipt's")
        if isinstance(claimed, dict) and claimed.get("record") not in (None, record):
            contradictions.append("the record the receipt cites differs from the one WealthMachine holds")
    return {**base, "reconciliation": "CONTRADICTED" if contradictions else "RECONCILED",
            "decision": ((op or {}).get("completed") or {}).get("result", {}).get("record", {}).get("decision"),
            "limitations": ((op or {}).get("completed") or {}).get("result", {}).get("record", {}).get("limitations"),
            "contradictions": contradictions}


def _unwitnessed_assessments(states: dict, receipted: dict) -> list[str]:
    """A performed WealthMachine assessment for a mission that no venture.assess receipt witnesses."""
    out = []
    for mission_id, state in states.items():
        for grant, op in state["operations"].items():
            record = ((op.get("completed") or {}).get("result") or {}).get("record") or {}
            if grant not in receipted.get(mission_id, set()) and record.get("outcome") == "assessment_performed":
                out.append(f"{mission_id}: WealthMachine assessed under grant {grant!r}, which no venture.assess "
                           f"receipt witnesses")
            elif grant not in receipted.get(mission_id, set()) and op.get("completed") is None:
                out.append(f"{mission_id}: WealthMachine's claim under grant {grant!r} never completed and no "
                           f"receipt witnesses it (outcome unknown)")
    return out


def _evidence_ledger(path: Path) -> dict | None:
    """The constitution anchor and record types of an EvidenceLedger file, or None if it is not one."""
    try:
        with open(path, encoding="utf-8") as fh:
            first = json.loads(fh.readline() or "null")
            if not (isinstance(first, dict) and first.get("record_type") == "genesis"):
                return None
            types = {first["record_type"]}
            for line in fh:
                try:
                    types.add(json.loads(line).get("record_type"))
                except (json.JSONDecodeError, AttributeError):
                    continue
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    return {"path": str(path), "constitution_hash": (first.get("payload") or {}).get("constitution_hash"),
            "record_types": sorted(t for t in types if isinstance(t, str))}


def census(home: Path, constitution_hash: str, roots=()) -> dict:
    """Every EvidenceLedger under the Body home and ``roots``: only the Body's may hold grant or receipt records,
    and none may be anchored to another constitution."""
    body_ledger = (home / "ledger.jsonl").resolve()
    found, duplicates = [], []
    for root in (home, *map(Path, roots)):
        for path in sorted(Path(root).rglob("*.jsonl")):
            if path.resolve() == body_ledger or not path.is_file():
                continue
            info = _evidence_ledger(path)
            if info is None:
                continue
            found.append(info)
            if info["constitution_hash"] != constitution_hash:
                duplicates.append(f"{path} is anchored to {info['constitution_hash']}, not the Body's constitution")
            if PLANE_RECORDS & set(info["record_types"]):
                duplicates.append(f"{path} holds {sorted(PLANE_RECORDS & set(info['record_types']))} records: a "
                                  f"second grant/receipt plane")
    return {"body_ledger": str(body_ledger), "other_evidence_ledgers": found, "duplicate_planes": duplicates}


def observe(home: str | Path, *, daleobanks_ledgers: dict | None = None, wmi_states: dict | None = None,
            roots=()) -> dict:
    """Reconcile every organ receipt in the Body ledger at ``home`` with the organs' own records, read-only."""
    from greg.body import observe as body_observe
    home = Path(home).resolve()
    config = json.loads((home / "body.json").read_text())
    with body_observe(home, actor="spiffe://uniimente.internal/greg/organ-observer") as journal:
        items = _receipted(journal, ORGAN_CAPABILITIES)
        counts = {t: len(journal.ledger.by_type(t)) for t in ("grant_dispatch", "receipt", "outcome")}
        head = journal.ledger.head
    organs, states, receipted = [], {}, {}
    for item in items:
        if item["capability"] == "daleobanks.publish":
            organs.append(_reconcile_publish(home, item, (daleobanks_ledgers or {}).get(item["mission_id"])))
        elif item["capability"] == "daleobanks.verify":
            organs.append(_reconcile_verify(home, item, (daleobanks_ledgers or {}).get(item["mission_id"])))
        elif item["capability"] == "venture.assess":
            mid = item["mission_id"]
            if mid not in states:
                states[mid] = _wmi_state(home, mid, (wmi_states or {}).get(mid), config["constitution_hash"])
            receipted.setdefault(mid, set()).add((item["receipt"] or {}).get("grant_id"))
            organs.append(_venture(home, item, states[mid]))
    planes = census(home, config["constitution_hash"], roots)
    contradictions = [f"{o['mission_id']}/{o['action_id']}: {c}" for o in organs for c in o["contradictions"]]
    contradictions += _unwitnessed_assessments(states, receipted)
    contradictions += planes["duplicate_planes"]
    unreconciled = [f"{o['mission_id']}/{o['action_id']}" for o in organs
                    if o.get("reconciliation") == "NO_ORGAN_RECORD"]
    verdict = ("CONTRADICTED" if contradictions else "NOTHING_TO_OBSERVE" if not organs
               else "UNRECONCILED" if unreconciled else "CONSISTENT")
    return {"observer": "greg.organ_observer", "read_only": True, "body_ledger_head": head,
            "constitution_hash": config["constitution_hash"], "kernel_records": counts, "organs": organs,
            "planes": planes, "contradictions": contradictions, "unreconciled": unreconciled, "verdict": verdict,
            "authority_created": False}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m greg.organ_observer", description=__doc__.split("\n\n")[0])
    parser.add_argument("--home", required=True, help="the Body home whose ledger is observed (read-only)")
    parser.add_argument("--daleobanks-ledger", action="append", default=[], metavar="MISSION=PATH",
                        help="the DALEOBANKS DecisionLedger for a mission, when it is not in the mission workspace")
    parser.add_argument("--wmi-state", action="append", default=[], metavar="MISSION=PATH",
                        help="WealthMachine's durable bridge state for a mission, when it is not in the workspace")
    parser.add_argument("--root", action="append", default=[], help="a further tree to census for ledgers")
    args = parser.parse_args(argv)
    ledgers = dict(item.split("=", 1) for item in args.daleobanks_ledger)
    wmi = dict(item.split("=", 1) for item in args.wmi_state)
    report = observe(args.home, daleobanks_ledgers={k: Path(v) for k, v in ledgers.items()},
                     wmi_states={k: Path(v) for k, v in wmi.items()}, roots=args.root)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 3 if report["verdict"] == "CONTRADICTED" else 0


if __name__ == "__main__":
    sys.exit(main())
