"""Pilot decisions on GREG's mission path: underwrite a fixed-fee pilot from evidence packets, deliver one
private decision for the founder, and re-decide when the evidence changes.

Capabilities:

- ``pilot.status`` (read_only): underwrites the packets currently in ``packets_dir`` and reports whether a
  decision for exactly that evidence basis has been delivered. A standing mission's check fails whenever new
  evidence changes the basis, and holds when a replayed packet or a cosmetic change leaves it unchanged.
- ``pilot.decide`` (internal_write, ``deliver:``): writes the decision for the current basis under
  ``<deliver_root>/pilots/``. A new basis writes a new file that names the decision it supersedes; no earlier
  decision is edited or removed, so the history that explains a withdrawal stays readable.

Dependents (optional ``dependents_dir``): the private artifacts prepared downstream of a decision, one JSON
file each, naming the decision file they were prepared from (``basis``) and their ``kind``: a DALEOBANKS
``draft``, a venture cell ``outreach`` step or ``delivery_prep``, or a treasury ``commitment``. Deciding also writes, for the
current decision and the current dependents, one consequences file that WealthMachine's recommendation and
each dependent follow: a draft built on an older or non-PROPOSE decision is corrected (its replacement text is
derived from the current decision), outreach is cancelled (and, even under PROPOSE, only held for the founder:
GREG contacts no one), and a commitment is zeroed. The treasury figure GREG reports is the committed and
collected cash, which is 0: nothing here can commit money. Dependents are read, never edited.

The receipt retains every packet it read, so the independent appraiser re-derives the decision from the
receipt alone (``verify_delivery``) and refutes a decision file edited after the fact. Nothing is sent,
billed or contacted; the decision grants nothing.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from greg.capabilities import CapabilityError, InvocationContext, _inside
from greg.pilot_underwriting import UnderwritingError, underwrite
from provenance.digests import sha256_tagged

MAX_PACKETS, MAX_PACKET_BYTES = 200, 1 << 20


def read_packets(folder: Path) -> list[dict]:
    """Every ``*.json`` packet in the folder, in file-name order (the order they arrived in)."""
    files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix == ".json" and not p.name.startswith("."))
    if len(files) > MAX_PACKETS:
        raise CapabilityError(f"more than {MAX_PACKETS} packets")
    packets = []
    for path in files:
        data = path.read_bytes()
        if len(data) > MAX_PACKET_BYTES:
            raise CapabilityError(f"{path.name} is larger than {MAX_PACKET_BYTES} bytes")
        try:
            packet = json.loads(data)
        except ValueError as exc:
            raise CapabilityError(f"{path.name} is not JSON: {exc}") from None
        if not isinstance(packet, dict):
            raise CapabilityError(f"{path.name} is not a packet object")
        packets.append({"name": path.name, "sha256": sha256_tagged(data), "packet": packet})
    return packets


DEPENDENT_KINDS = ("draft", "outreach", "delivery_prep", "commitment")
# A dependent that already acted in the world: it is never silently cancelled or zeroed. Money collected, an
# obligation executed or a message sent needs reconciliation, lawful cancellation or settlement instead.
ACTED_STATES = ("sent", "executed", "committed", "collected")


def read_dependents(folder: Path) -> list[dict]:
    """Every dependent artifact in the folder; the same limits and refusals as the packets."""
    found = read_packets(folder)
    for d in found:
        dep = d["packet"]
        if dep.get("kind") not in DEPENDENT_KINDS:
            raise CapabilityError(f"{d['name']}: kind must be one of {list(DEPENDENT_KINDS)}")
        if not isinstance(dep.get("basis"), str):
            raise CapabilityError(f"{d['name']}: names no basis decision")
        if dep["kind"] == "commitment" and not (isinstance(dep.get("amount_cents"), int)
                                                and not isinstance(dep["amount_cents"], bool)):
            raise CapabilityError(f"{d['name']}: a commitment states amount_cents as an integer")
    return found


def corrected_text(decision: dict) -> str:
    e = decision["economics"]
    return (f"Correction: the pilot decision is now {decision['verdict']}: {decision['reason']}. At a fee of "
            f"{e['fee_cents']} cents the buyer nets {e['buyer_net_cents']} cents and we contribute "
            f"{e['our_contribution_cents']} cents; {e['eligible']} of {e['flagged']} flagged cases remain after the "
            f"buyer's own process. Cash collected: 0. Nothing was sent.")


def consequences(decision: dict, name: str, revised_from: str | None, dependents: list[dict]) -> dict:
    """What every downstream artifact must become under the current decision. Pure; the appraiser re-runs it."""
    go = decision["verdict"] == "PROPOSE"
    rows, pending = [], 0
    for d in dependents:
        dep = d["packet"]
        current = dep["basis"] == name
        row = {"name": d["name"], "sha256": d["sha256"], "kind": dep["kind"], "basis": dep["basis"],
               "basis_current": current}
        if isinstance(dep.get("resource"), str):        # the organ's own id for it (a DALEOBANKS draft id)
            row["resource"] = dep["resource"]
        if dep.get("state") in ACTED_STATES:
            row["state"] = dep["state"]
            if dep["kind"] == "commitment":
                row["amount_cents"] = dep["amount_cents"]
            row["disposition"] = "stands" if current and go else "reconcile_required"
        elif dep["kind"] == "draft":
            row["disposition"] = "stands" if current and go else "corrected"
            if row["disposition"] == "corrected":
                row["replacement_text"] = corrected_text(decision)
        elif dep["kind"] == "outreach":
            row["disposition"] = "held_for_founder" if current and go else "cancelled"
        elif dep["kind"] == "delivery_prep":
            row["disposition"] = "held_for_founder" if current and go else "suspended"
        else:
            row["disposition"] = "pending_founder" if current and go else "zeroed"
            row["amount_cents"] = dep["amount_cents"]
            if row["disposition"] == "pending_founder":
                pending += dep["amount_cents"]
        rows.append(row)
    acted = sum(r.get("amount_cents", 0) for r in rows
                if r["kind"] == "commitment" and r.get("state") in ("committed", "collected"))
    return {"schema": "greg-pilot-consequences/1", "decision": name, "basis_digest": decision["basis_digest"],
            "recommendation": {"verdict": decision["verdict"], "revised_from": revised_from,
                               "revised": revised_from is not None and revised_from != decision["verdict"]},
            "dependents": rows,
            # Committed or collected money GREG did not cause still appears, for reconciliation; GREG commits none.
            "treasury": {"committed_cents": 0, "cash_collected_cents": 0, "pending_founder_cents": pending,
                         "acted_outside_greg_cents": acted},
            "notice": "Nothing was sent, billed, committed or contacted; dependents were read, never edited."}


def _consequences_name(doc: dict) -> str:
    return f"consequences-{doc['basis_digest'][7:23]}-{sha256_tagged(json.dumps(doc['dependents'], sort_keys=True).encode())[7:15]}.json"


def _render_doc(doc: dict) -> bytes:
    return (json.dumps(doc, indent=1, sort_keys=True) + "\n").encode("utf-8")


def _write_once(folder: Path, name: str, data: bytes) -> Path:
    target = folder / name
    if not target.exists():
        temporary = folder / f".{name}.{os.getpid()}.tmp"
        with open(temporary, "wb") as fh:
            fh.write(data)
        os.replace(temporary, target)
    elif target.read_bytes() != data:
        raise CapabilityError(f"{name} exists with different content; refusing to overwrite a decision")
    return target


def _revised_from(folder: Path, supersedes: str | None) -> str | None:
    if supersedes is None:
        return None
    try:
        return json.loads((folder / supersedes).read_text())["decision"]["verdict"]
    except (OSError, ValueError, KeyError, TypeError):
        raise CapabilityError(f"the superseded decision {supersedes} cannot be read") from None


def _dependents(params, ctx: InvocationContext) -> list[dict] | None:
    if not params.get("dependents_dir"):
        return None
    folder = _inside(Path(str(params["dependents_dir"])), ctx.read_roots)
    if not folder.is_dir():
        raise CapabilityError(f"{folder} is not a directory")
    return read_dependents(folder)


def _decide(packets: list[dict]) -> dict:
    try:
        return underwrite([p["packet"] for p in packets])
    except UnderwritingError as exc:
        raise CapabilityError(f"cannot underwrite: {exc}") from None


def _folder(params, ctx: InvocationContext) -> Path:
    folder = _inside(Path(str(params.get("packets_dir", ""))), ctx.read_roots)
    if not folder.is_dir():
        raise CapabilityError(f"{folder} is not a directory")
    return folder


def _out_dir(deliver_root, create: bool) -> Path:
    if deliver_root is None:
        raise CapabilityError("this body has no delivery root configured")
    folder = Path(deliver_root).resolve() / "pilots"
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    return folder


def _name(decision: dict) -> str:
    return f"pilot-{decision['basis_digest'][7:23]}.json"


def render(decision: dict, packets: list[dict], supersedes: str | None) -> bytes:
    doc = {"schema": "greg-pilot-decision/1", "decision": decision,
           "evidence": [{"name": p["name"], "sha256": p["sha256"]} for p in packets],
           "supersedes": supersedes,
           "notice": "Private decision for the founder. Nothing was sent, billed or contacted."}
    return (json.dumps(doc, indent=1, sort_keys=True) + "\n").encode("utf-8")


def _latest(folder: Path) -> Path | None:
    found = sorted(folder.glob("pilot-*.json"), key=lambda p: (p.stat().st_mtime_ns, p.name)) if folder.is_dir() else []
    return found[-1] if found else None


def pilot_status(params, ctx: InvocationContext) -> dict:
    decision = _decide(read_packets(_folder(params, ctx)))
    folder = _out_dir(ctx.deliver_root, create=False)
    target = folder / _name(decision)
    decided = target.is_file()
    dependents = _dependents(params, ctx)
    if decided and dependents is not None:
        supersedes = json.loads(target.read_text()).get("supersedes")
        doc = consequences(decision, target.name, _revised_from(folder, supersedes), dependents)
        decided = (folder / _consequences_name(doc)).is_file()
    return {"decided": decided, "basis_digest": decision["basis_digest"], "verdict": decision["verdict"],
            "duplicate_events": decision["duplicate_events"]}


def pilot_decide(params, ctx: InvocationContext) -> dict:
    packets = read_packets(_folder(params, ctx))
    decision = _decide(packets)
    folder = _out_dir(ctx.deliver_root, create=True)
    target = folder / _name(decision)
    latest = _latest(folder)
    supersedes = latest.name if latest is not None and latest.name != target.name else None
    if target.exists():                      # the same evidence again: the decision already stands
        supersedes = json.loads(target.read_text()).get("supersedes")
    data = render(decision, packets, supersedes)
    _write_once(folder, target.name, data)
    out = {"path": str(target), "sha256": sha256_tagged(data), "decision": decision, "supersedes": supersedes,
           "packets": packets}
    dependents = _dependents(params, ctx)
    if dependents is not None:
        revised_from = _revised_from(folder, supersedes)
        doc = consequences(decision, target.name, revised_from, dependents)
        cdata = _render_doc(doc)
        cpath = _write_once(folder, _consequences_name(doc), cdata)
        out["consequences"] = {"path": str(cpath), "sha256": sha256_tagged(cdata), "revised_from": revised_from,
                               "dependents": dependents, "document": doc}
    return out


def verify_delivery(output: dict, deliver_root: Path | None, ledger=None, *, confined: bool = False):
    """Appraiser check: re-underwrite the receipted packets and compare with the delivered file."""
    if not isinstance(output, dict) or not isinstance(output.get("packets"), list):
        return False, "receipt does not retain the packets it decided from"
    if not all(isinstance(p, dict) and isinstance(p.get("packet"), dict) and isinstance(p.get("sha256"), str)
               and isinstance(p.get("name"), str) for p in output["packets"]):
        return False, "a retained packet is malformed"
    try:
        decision = underwrite([p["packet"] for p in output["packets"]])
    except UnderwritingError as exc:
        return False, f"the retained packets do not underwrite: {exc}"
    if decision != output.get("decision"):
        return False, "the receipted decision is not the underwriting of its packets"
    expected = render(decision, output["packets"], output.get("supersedes"))
    if sha256_tagged(expected) != output.get("sha256"):
        return False, "receipt digest is not the render of its decision"
    path = Path(output.get("path", ""))
    if deliver_root is None or Path(deliver_root).resolve() not in path.resolve().parents:
        return False, "delivered decision is outside the delivery root"
    if not path.is_file() or path.read_bytes() != expected:
        return False, "delivered decision differs from the underwriting of the receipted packets"
    c = output.get("consequences")
    if c is not None:
        if not isinstance(c, dict) or not isinstance(c.get("dependents"), list):
            return False, "receipt does not retain the dependents its consequences follow from"
        try:
            doc = consequences(decision, path.name, c.get("revised_from"), c["dependents"])
        except (KeyError, TypeError):
            return False, "a retained dependent is malformed"
        supersedes = output.get("supersedes")
        if (supersedes is None) != (c.get("revised_from") is None):
            return False, "the receipt's revision does not match what the decision supersedes"
        if supersedes is not None:
            try:
                prior = json.loads((path.parent / supersedes).read_text())["decision"]["verdict"]
            except (OSError, ValueError, KeyError, TypeError):
                return False, "the superseded decision cannot be read"
            if prior != c["revised_from"]:
                return False, "the superseded decision does not say what the receipt revised from"
        cexpected = _render_doc(doc)
        cpath = Path(c.get("path", ""))
        if sha256_tagged(cexpected) != c.get("sha256") or cpath.name != _consequences_name(doc):
            return False, "receipted consequences are not the derivation of the decision and its dependents"
        if cpath.parent.resolve() != path.parent.resolve() or not cpath.is_file() or cpath.read_bytes() != cexpected:
            return False, "delivered consequences differ from the derivation of the decision and its dependents"
        return True, "delivered decision and consequences equal their derivation from the receipted evidence"
    return True, "delivered decision equals the underwriting of the receipted packets"
