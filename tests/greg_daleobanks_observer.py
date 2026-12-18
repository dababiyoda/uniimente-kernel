"""An observer outside the Body: reconcile DALEOBANKS's own record of a publish request with the Body's receipts.

Usage: python -m tests.greg_daleobanks_observer BODY_HOME MISSION_ID DALEOBANKS_ROOT DALEOBANKS_PYTHON

It never ticks the Body and writes nothing. It opens the Body's evidence ledger read-only, and it reads DALEOBANKS's
DecisionLedger with DALEOBANKS's own code in DALEOBANKS's own interpreter (``services.ledger.DecisionLedger``:
``verify_chain`` and ``replay``). Then it checks that the organ's record and the Kernel's receipts tell one story:

- the Body chain verifies, and exactly one ``daleobanks.publish`` action of the mission is DONE with a receipt;
- the organ chain verifies by the organ's own code;
- the organ holds exactly one ``greg_publish_request`` for this mission, and its ``greg_grant`` is the grant id on the
  Body's publish receipt;
- its ``content_sha256`` is the digest the Body receipted for the draft (``fs.write``), the digest
  ``daleobanks.verify`` receipted, and the digest of the draft file now on disk;
- every ``publish_attempt`` the organ's gate wrote after that request counts the same number of characters, and every
  ``publish_result`` matches what the Body's receipt says DALEOBANKS returned (post ids and dry-run flags);
- every organ entry the Body's receipt witnessed is still present, unchanged, in the organ's ledger.

Each disagreement is a named contradiction in the printed report; none is silently accepted. Exit status 0 means the
report was produced (read the ``contradictions`` list), 2 means the observer could not read one side at all.
WealthMachine writes no BridgeState on this path (``venture.assess`` only calls its intake engine), so there is no
WealthMachine-side record to reconcile here.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys

from events.spine import EventSpine
from greg.journal import Journal
from provenance.ledger import EvidenceLedger

READ_ORGAN = r'''
import json, sys
from services.ledger import DecisionLedger
ledger = DecisionLedger(sys.argv[1])
ok = ledger.verify_chain()
print(json.dumps({"chain_ok": ok if isinstance(ok, bool) else bool(ok[0]),
                  "broken_at": None if isinstance(ok, bool) else ok[1],
                  "entries": ledger.replay()}, default=str))
'''


def body_side(home: Path, mission_id: str) -> dict:
    config = json.loads((home / "body.json").read_text())
    ledger = EvidenceLedger(config["constitution_hash"], str(home / "ledger.jsonl"), read_only=True)
    try:
        chain = ledger.verify_chain()
        journal = Journal(EventSpine(ledger), actor="spiffe://uniimente.internal/greg/daleobanks-observer")
        done = {}
        for event in journal.replay("mission.action"):
            p = event.payload
            if p.get("mission_id") == mission_id and p.get("status") == "DONE" and p.get("receipt"):
                record = ledger.find(p["receipt"])
                done.setdefault(p["capability"], []).append({
                    "receipt": p["receipt"], "grant_id": record.payload.get("grant_id") if record else None,
                    "output": (record.payload.get("result") or {}).get("output") if record else None})
        checks = {}
        for event in journal.replay("mission.observed"):
            p = event.payload
            if p.get("mission_id") == mission_id and p.get("receipt"):
                record = ledger.find(p["receipt"])
                output = (record.payload.get("result") or {}).get("output") if record else None
                checks.setdefault(p.get("check_id"), []).append(output)
        return {"chain_ok": bool(chain[0]), "chain_detail": chain[1], "done": done, "observed": checks,
                "workspace": str(home / "workspace" / mission_id.replace(":", "_"))}
    finally:
        ledger.close()


def organ_side(ledger_path: Path, root: Path, python: Path) -> dict:
    proc = subprocess.run([str(python), "-c", READ_ORGAN, str(ledger_path)], cwd=root, capture_output=True,
                          text=True, timeout=60,
                          env={"PATH": f"{python.parent}:/usr/bin:/bin", "LANG": "C.UTF-8", "PYTHONPATH": str(root),
                               "HOME": str(ledger_path.parent), "LEDGER_PATH": str(ledger_path)})
    if proc.returncode:
        raise RuntimeError("DALEOBANKS could not read its own ledger: " + (proc.stderr or proc.stdout)[-400:])
    return json.loads(proc.stdout.strip().splitlines()[-1])


def reconcile(body: dict, organ: dict, mission_id: str, draft_bytes: bytes | None) -> list[str]:
    """Every way the two records disagree, as sentences. Empty only when they tell one story."""
    found = []
    if not body["chain_ok"]:
        found.append(f"Body ledger chain does not verify: {body['chain_detail']}")
    if not organ["chain_ok"]:
        found.append(f"DALEOBANKS ledger chain does not verify by its own code (broken at {organ['broken_at']})")
    publishes = body["done"].get("daleobanks.publish", [])
    if len(publishes) != 1:
        return found + [f"expected one receipted daleobanks.publish for {mission_id}, the Body holds {len(publishes)}"]
    receipt = publishes[0]
    output = receipt["output"] if isinstance(receipt["output"], dict) else {}
    entries = organ["entries"]
    requests = [(i, e) for i, e in enumerate(entries) if e.get("event") == "greg_publish_request"
                and (e.get("payload") or {}).get("greg_mission") == mission_id]
    if len(requests) != 1:
        return found + [f"DALEOBANKS holds {len(requests)} greg_publish_request entries for {mission_id}, not one"]
    at, request = requests[0]
    asked = request.get("payload") or {}
    if asked.get("greg_grant") != receipt["grant_id"]:
        found.append(f"grant mismatch: DALEOBANKS recorded greg_grant {asked.get('greg_grant')!r}, the Body's "
                     f"publish receipt carries {receipt['grant_id']!r}")
    digests = {"organ": asked.get("content_sha256")}
    writes = body["done"].get("fs.write", [])
    if len(writes) == 1 and isinstance(writes[0]["output"], dict):
        digests["fs.write receipt"] = writes[0]["output"].get("sha256")
    else:
        found.append(f"expected one receipted fs.write of the draft, the Body holds {len(writes)}")
    verified = [o for o in body["observed"].get("draft_verified", []) if isinstance(o, dict)
                and o.get("verdict") == "VERIFIED"]
    if verified:
        digests["daleobanks.verify receipt"] = str(verified[-1].get("draft_sha256", "")).removeprefix("sha256:")
    else:
        found.append("no receipted VERIFIED daleobanks.verify observation of the draft")
    if draft_bytes is not None:
        digests["draft on disk"] = hashlib.sha256(draft_bytes).hexdigest()
    if len(set(digests.values())) != 1:
        found.append(f"draft digest mismatch: {digests}")
    after = entries[at + 1:]
    attempts = [e for e in after if e.get("event") == "publish_attempt"]
    results = [e.get("payload") or {} for e in after if e.get("event") == "publish_result"]
    if not attempts:
        found.append("DALEOBANKS's gate recorded no publish_attempt after GREG's request")
    if any((e.get("payload") or {}).get("chars") != asked.get("chars") for e in attempts):
        found.append(f"publish_attempt character counts {[(e.get('payload') or {}).get('chars') for e in attempts]} "
                     f"differ from the requested draft's {asked.get('chars')}")
    told = {k: (v.get("post_id"), v.get("dry_run")) for k, v in (output.get("dry_run") or {}).items()}
    seen = {r.get("platform"): (r.get("post_id"), r.get("dry_run")) for r in results}
    if told != seen:
        found.append(f"publish results differ: the Body's receipt says {told}, DALEOBANKS's ledger says {seen}")
    if output.get("published") and any(dry for _, dry in seen.values()):
        found.append("the Body's receipt reports a post that DALEOBANKS's ledger records as dry-run")
    present = {e.get("hash"): e for e in entries}
    for witnessed in (output.get("daleobanks_ledger") or {}).get("tail") or []:
        mine = present.get(witnessed.get("hash"))
        if mine is None or mine.get("payload") != witnessed.get("payload"):
            found.append(f"organ entry {witnessed.get('hash', '')[:12]} witnessed by the Body receipt is missing "
                         "or changed in DALEOBANKS's ledger")
    return found


def observe(home: Path, mission_id: str, root: Path, python: Path) -> dict:
    body = body_side(home, mission_id)
    workspace = Path(body["workspace"])
    organ = organ_side(workspace / "daleobanks" / "decision_ledger.jsonl", root, python)
    draft = workspace / "venture-post.txt"
    contradictions = reconcile(body, organ, mission_id, draft.read_bytes() if draft.is_file() else None)
    return {"mission_id": mission_id, "contradictions": contradictions, "consistent": not contradictions,
            "body_chain_ok": body["chain_ok"], "organ_chain_ok": organ["chain_ok"],
            "organ_events": [e.get("event") for e in organ["entries"]],
            "observer": "separate process; Body ledger read-only; DALEOBANKS ledger read by DALEOBANKS's own code"}


if __name__ == "__main__":
    try:
        report = observe(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4]))
    except Exception as exc:                                     # one side unreadable: say so, never a pass
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}))
        sys.exit(2)
    print(json.dumps(report, indent=1))
