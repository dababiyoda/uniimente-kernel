"""Pilot decisions on GREG's mission path: underwrite a fixed-fee pilot from evidence packets, deliver one
private decision for the founder, and re-decide when the evidence changes.

Capabilities:

- ``pilot.status`` (read_only): underwrites the packets currently in ``packets_dir`` and reports whether a
  decision for exactly that evidence basis has been delivered. A standing mission's check fails whenever new
  evidence changes the basis, and holds when a replayed packet or a cosmetic change leaves it unchanged.
- ``pilot.decide`` (internal_write, ``deliver:``): writes the decision for the current basis under
  ``<deliver_root>/pilots/``. A new basis writes a new file that names the decision it supersedes; no earlier
  decision is edited or removed, so the history that explains a withdrawal stays readable.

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
    target = _out_dir(ctx.deliver_root, create=False) / _name(decision)
    return {"decided": target.is_file(), "basis_digest": decision["basis_digest"], "verdict": decision["verdict"],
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
    if not target.exists():
        temporary = folder / f".{target.name}.{os.getpid()}.tmp"
        with open(temporary, "wb") as fh:
            fh.write(data)
        os.replace(temporary, target)
    elif target.read_bytes() != data:
        raise CapabilityError(f"{target.name} exists with different content; refusing to overwrite a decision")
    return {"path": str(target), "sha256": sha256_tagged(data), "decision": decision, "supersedes": supersedes,
            "packets": packets}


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
    return True, "delivered decision equals the underwriting of the receipted packets"
