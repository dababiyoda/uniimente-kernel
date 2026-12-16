"""Causal propagation of a revised decision to every organ whose state depends on it.

A pilot decision (``greg.pilots``) delivers a consequences file naming each dependent and the disposition it
must take. Until now no organ read that file. This module delivers it: each affected organ receives one signed
``decision.supersede`` message (``contracts/decision-supersession.schema.json``), applies it through its own
code to its own durable inbox (``adapters.supersession_inbox`` in Python organs; a TypeScript port in
PumpStation), and answers with one signed ``supersession.ack``. The Kernel verifies each acknowledgment and
records it on the canonical ledger. No new bus, treasury or authority: the transport is the pinned bridge
transport, the record is the body's journal, and the message states that it creates no authority.

Capabilities:

``consequence.propagate`` (internal_write, target ``organ:propagation``)
    Re-derives the current decision and consequences from the same evidence ``pilot.decide`` used, refuses if
    that consequences file has not been delivered, and sends each affected organ its message. Organs are
    independent: one that is not configured, unreachable or failing is recorded as ``pending`` with its reason
    and the others still receive theirs (causal containment). An organ already acknowledged for the current
    revision is not sent again. Each organ deduplicates by ``supersession_id``, so a redelivery after an
    interrupted run changes nothing a second time; this is what lets the founder's standing mandate settle an
    interrupted propagation without a question (``redelivery_proof``).

``consequence.status`` (read_only sensor, retry-safe)
    Whether every affected organ has acknowledged the current revision, and which have not.

Organ code runs from a snapshot of its committed HEAD, network-denied, with per-invocation keys passed only in
that organ's environment: the Kernel's key (to verify the message) and the organ's own key (to sign the ack).
HMAC lets a verifier forge: the organ holds the Kernel's key, and the Kernel holds every organ's key.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets as _secrets
import tempfile
import time
from pathlib import Path

from adapters import bridge_transport as bt
from adapters import supersession_inbox as si
from greg import pilots
from greg.capabilities import KERNEL_ROOT, CapabilityError, InvocationContext, _inside, run_isolated
from greg.workers import WorkerInterrupted

TARGET = "organ:propagation"
ORGANS = ("wealthmachine", "daleobanks", "pumpstation")
OWNER_OF_KIND = {"draft": "daleobanks", "outreach": "wealthmachine", "delivery_prep": "wealthmachine",
                 "commitment": "pumpstation"}
CHECKOUT_MARKER = {"wealthmachine": "src/services/decision_supersession.py",
                   "daleobanks": "services/decision_supersession.py",
                   "pumpstation": "server/src/kernel/supersession.ts"}
PY_STAGE = {"wealthmachine": "from src.services.decision_supersession import serve_stdin; serve_stdin()",
            "daleobanks": "from services.decision_supersession import serve_stdin; serve_stdin()"}
KEY_HOLDERS = {"decision.supersede": ["kernel", "the receiving organ (verifies, so could forge)"],
               "supersession.ack": ["the sending organ", "kernel (verifies, so could forge)"]}


def lineage_for(packets_dir: str) -> str:
    folder = str(Path(packets_dir).expanduser().resolve())
    return "pilot:" + hashlib.sha256(folder.encode()).hexdigest()[:12]


def _revision(folder: Path, name: str) -> tuple[int, dict | None]:
    """The decision's revision in its lineage (1 = first) and the decision it directly superseded."""
    chain, current = [], name
    while current is not None:
        if current in chain:
            raise CapabilityError("the decision chain loops; its files were edited")
        chain.append(current)
        try:
            doc = json.loads((folder / current).read_text())
        except (OSError, ValueError):
            raise CapabilityError(f"the decision {current} in this lineage cannot be read") from None
        if len(chain) == 2:
            superseded = {"id": current, "verdict": doc["decision"]["verdict"]}
        current = doc.get("supersedes")
    return len(chain), (superseded if len(chain) > 1 else None)


def supersession_plan(params: dict, ctx: InvocationContext) -> dict:
    """The current decision, its delivered consequences and one message body per affected organ. Pure reads."""
    packets = pilots.read_packets(pilots._folder(params, ctx))
    decision = pilots._decide(packets)
    folder = pilots._out_dir(ctx.deliver_root, create=False)
    name = pilots._name(decision)
    if not (folder / name).is_file():
        raise CapabilityError("the current evidence has no delivered decision yet; pilot.decide runs first")
    dependents = pilots._dependents(params, ctx) or []
    decision_doc = json.loads((folder / name).read_text())
    revised_from = pilots._revised_from(folder, decision_doc.get("supersedes"))
    consequences = pilots.consequences(decision, name, revised_from, dependents)
    cpath = folder / pilots._consequences_name(consequences)
    if not cpath.is_file() or cpath.read_bytes() != pilots._render_doc(consequences):
        raise CapabilityError("the consequences for the current decision and dependents were not delivered as "
                              "derived; pilot.decide runs first")
    revision, superseded = _revision(folder, name)
    lineage = lineage_for(str(pilots._folder(params, ctx)))
    per_organ: dict[str, list] = {"wealthmachine": [{
        "id": f"recommendation:{lineage}", "kind": "recommendation",
        "disposition": "revised" if consequences["recommendation"]["revised"] else "stands"}]}
    for row in consequences["dependents"]:
        organ = OWNER_OF_KIND[row["kind"]]
        dep = {"id": row["name"], "kind": row["kind"], "basis": row["basis"], "disposition": row["disposition"]}
        for k in ("replacement_text", "amount_cents", "state", "resource"):
            if k in row:
                dep[k] = row[k]
        per_organ.setdefault(organ, []).append(dep)
    provenance = {"consequences_sha256": "sha256:" + hashlib.sha256(cpath.read_bytes()).hexdigest(),
                  "decision_sha256": "sha256:" + hashlib.sha256((folder / name).read_bytes()).hexdigest(),
                  "mission_id": ctx.mission_id or None}
    bodies = {}
    for organ, deps in per_organ.items():
        bodies[organ] = {"schema": si.SCHEMA, "supersession_id": si.supersession_id(lineage, revision, organ),
                         "lineage": lineage, "recipient": organ,
                         "decision": {"id": name, "revision": revision, "verdict": decision["verdict"],
                                      "basis_digest": decision["basis_digest"], "economics": decision["economics"]},
                         "superseded": superseded, "reason": decision["reason"], "dependents": deps,
                         "provenance": provenance,
                         "authority": {"authority_created": False, "financial_authority": False,
                                       "note": "a recommendation or disposition; never a grant, payment or contact"}}
    return {"lineage": lineage, "revision": revision, "decision": name, "bodies": bodies}


# -- transport -------------------------------------------------------------------------------------------------

def _sign_headers(body: bytes, *, identity: str, recipient: str, operation: str, key: str, request_digest: str = "",
                  trace_id: str = "", idempotency: str = "") -> dict:
    """The pinned transport's construction for an identity the pinned package does not list (PumpStation)."""
    ts, nonce = str(int(time.time())), _secrets.token_hex(16)
    idem = idempotency or _secrets.token_hex(16)
    values = dict(recipient=recipient, operation=operation, request_digest=request_digest, direction="request",
                  status="", trace_id=trace_id)
    return {bt.H_PROTOCOL: bt.PROTOCOL_VERSION, bt.H_IDENTITY: identity, bt.H_RECIPIENT: recipient,
            bt.H_TIMESTAMP: ts, bt.H_NONCE: nonce, bt.H_IDEMPOTENCY: idem, bt.H_SCHEMA: si.WIRE_VERSION,
            bt.H_TRACE: trace_id, bt.H_OPERATION: operation, bt.H_REQUEST: request_digest, bt.H_DIRECTION: "request",
            bt.H_STATUS: "", bt.H_KEY_SCOPE: "identity",
            bt.H_SIGNATURE: bt.sign(key, identity, ts, nonce, idem, si.WIRE_VERSION, body, key_scope="identity",
                                    **values)}


def _verify_ack(headers: dict, body: bytes, *, organ: str, key: str, request_digest: str) -> None:
    lower = {k.lower(): v for k, v in headers.items()}
    get = lambda h: lower.get(h.lower(), "")                                             # noqa: E731
    if (get(bt.H_PROTOCOL), get(bt.H_IDENTITY), get(bt.H_RECIPIENT), get(bt.H_OPERATION), get(bt.H_KEY_SCOPE),
            get(bt.H_DIRECTION), get(bt.H_REQUEST), get(bt.H_SCHEMA)) != \
            (bt.PROTOCOL_VERSION, organ, "kernel", si.ACK_OPERATION, "identity", "request", request_digest,
             si.WIRE_VERSION):
        raise bt.BridgeSecurityError(f"{organ}'s acknowledgment is not addressed and bound as required")
    ts = get(bt.H_TIMESTAMP)
    if not (ts.isdigit() and abs(time.time() - int(ts)) <= bt.MAX_SKEW_SECONDS):
        raise bt.BridgeSecurityError(f"{organ}'s acknowledgment is outside the accepted time window")
    expected = bt.sign(key, organ, ts, get(bt.H_NONCE), get(bt.H_IDEMPOTENCY), si.WIRE_VERSION, body,
                       recipient="kernel", operation=si.ACK_OPERATION, request_digest=request_digest,
                       direction="request", status="", trace_id=get(bt.H_TRACE), key_scope="identity")
    if not hmac.compare_digest(get(bt.H_SIGNATURE), expected):
        raise bt.BridgeSecurityError(f"{organ}'s acknowledgment signature does not verify")


# -- organ stages ---------------------------------------------------------------------------------------------

def _organ_roots(params: dict, ctx: InvocationContext) -> dict:
    """Configured organs only; a missing organ is not an error here (it stays pending)."""
    roots = {}
    for organ in ORGANS:
        root, runtime = params.get(f"{organ}_root"), params.get(f"{organ}_runtime")
        if not root:
            continue
        r = _inside(Path(str(root)), ctx.read_roots)
        if not (r / CHECKOUT_MARKER[organ]).is_file():
            roots[organ] = {"error": f"{organ}_root has no supersession receiver ({CHECKOUT_MARKER[organ]})"}
            continue
        if not isinstance(runtime, str) or not Path(runtime).is_absolute():
            roots[organ] = {"error": f"{organ}_runtime must name the organ's own interpreter by absolute path"}
            continue
        rt = _inside(Path(runtime).parent, ctx.read_roots) / Path(runtime).name
        if not (rt.is_file() and os.access(rt, os.X_OK)):
            roots[organ] = {"error": f"{organ}_runtime {runtime} is not executable"}
            continue
        roots[organ] = {"root": r, "runtime": rt}
    return roots


def _argv(organ: str, runtime: Path, code: Path) -> tuple[list, Path]:
    if organ == "pumpstation":
        # tsx is the server's own loader; its node_modules come from the founder's checkout (as a venv does).
        return [str(runtime), "--import", "tsx", "src/kernel/supersessionCli.ts"], code / "server"
    return [str(runtime), "-s", "-c", PY_STAGE[organ]], code


def _anchor(ctx: InvocationContext) -> str:
    from greg.organs import _body_home
    try:
        return json.loads((_body_home(ctx.workspace) / "body.json").read_text())["constitution_hash"]
    except (OSError, ValueError, KeyError):
        return "sha256:" + hashlib.sha256(b"uniimente-supersession-inbox/1").hexdigest()


def _deliver_one(organ: str, conf: dict, body: dict, ctx: InvocationContext, keys: dict, deadline: float) -> dict:
    from greg.organs import _body_home, _snapshot
    store = _body_home(ctx.workspace) / "organ-state" / organ
    (store / "tmp").mkdir(parents=True, exist_ok=True)
    raw = json.dumps(body, sort_keys=True).encode()
    kernel_key, organ_key = keys["kernel"], keys[organ]
    headers = _sign_headers(raw, identity="kernel", recipient=organ, operation=si.OPERATION, key=kernel_key,
                            trace_id=body["lineage"][:64], idempotency=body["supersession_id"][7:39])
    env = {"HOME": str(store), "TMPDIR": str(store / "tmp"), "PYTHONDONTWRITEBYTECODE": "1",
           "UNIIMENTE_SUPERSESSION_STATE": str(store / "inbox.jsonl"),
           "UNIIMENTE_CONSTITUTION_HASH": _anchor(ctx), "UNIIMENTE_LEGAL_PRINCIPAL": "alfonso_lopez",
           "UNIIMENTE_BRIDGE_KEY_KERNEL": kernel_key, f"UNIIMENTE_BRIDGE_KEY_{organ.upper()}": organ_key}
    (ctx.workspace / "organs" / "code").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=organ + "-", dir=ctx.workspace / "organs" / "code") as tmp:
        snap = _snapshot(conf["root"], Path(tmp) / organ)
        if organ == "pumpstation":
            modules = conf["root"] / "server" / "node_modules"
            if not modules.is_dir():
                raise CapabilityError("pumpstation_root has no installed server/node_modules")
            (snap["path"] / "server" / "node_modules").symlink_to(modules)
        argv, cwd = _argv(organ, conf["runtime"], snap["path"])
        left = deadline - time.monotonic()
        if left <= 0:
            raise CapabilityError("propagation exceeded its time bound")
        try:
            proc = run_isolated(argv, cwd=cwd, isolate_network=True, timeout=left, extra_env=env,
                                stop_check=ctx.stop_check or (lambda: False),
                                input_bytes=json.dumps({"headers": headers, "body": raw.decode()}).encode())
        except WorkerInterrupted:
            raise CapabilityError("founder STOP ended the propagation; the organ stage was killed") from None
        if proc.returncode:
            raise CapabilityError(f"{organ} refused or failed: " + proc.stderr.decode("utf-8", "replace")[-400:])
        try:
            answer = json.loads(proc.stdout.decode().strip().splitlines()[-1])
        except (ValueError, IndexError):
            raise CapabilityError(f"{organ} returned no acknowledgment") from None
    ack_raw = answer["body"].encode()
    _verify_ack(answer["headers"], ack_raw, organ=organ, key=organ_key, request_digest=bt.body_digest(raw))
    ack = json.loads(ack_raw)
    if (ack.get("schema") != si.ACK_SCHEMA or ack.get("supersession_id") != body["supersession_id"]
            or ack.get("organ") != organ or ack.get("status") not in si.ACK_STATUSES
            or ack.get("authority_created") is not False):
        raise CapabilityError(f"{organ}'s acknowledgment does not answer this supersession")
    return {"ack": ack, "ack_sha256": "sha256:" + hashlib.sha256(ack_raw).hexdigest(),
            "message_sha256": "sha256:" + hashlib.sha256(raw).hexdigest(), "organ_head": snap["head"]}


def acknowledged(journal, lineage: str) -> dict:
    """organ -> the latest acknowledgment recorded for this lineage (highest revision)."""
    out = {}
    for e in (journal.replay("propagation.ack") if journal is not None else []):
        p = e.payload
        if p.get("lineage") == lineage and p["revision"] >= out.get(p["organ"], {}).get("revision", 0):
            out[p["organ"]] = p
    return out


def propagate(params: dict, ctx: InvocationContext) -> dict:
    p = supersession_plan(params, ctx)
    roots = _organ_roots(params, ctx)
    timeout = params.get("timeout_seconds", 300)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 30 <= timeout <= 900:
        raise CapabilityError("timeout_seconds must be an integer in [30, 900]")
    deadline = time.monotonic() + timeout
    done = acknowledged(ctx.journal, p["lineage"])
    keys = {who: _secrets.token_hex(32) for who in ("kernel", *ORGANS)}
    delivered, pending, already = {}, {}, {}
    for organ, body in p["bodies"].items():
        prior = done.get(organ)
        if prior is not None and prior["supersession_id"] == body["supersession_id"]:
            already[organ] = prior["status"]
            continue
        conf = roots.get(organ)
        if conf is None:
            pending[organ] = "not configured on this mission"
            continue
        if "error" in conf:
            pending[organ] = conf["error"]
            continue
        try:
            got = _deliver_one(organ, conf, body, ctx, keys, deadline)
        except (CapabilityError, bt.BridgeSecurityError, OSError, KeyError, ValueError) as exc:
            if "STOP" in str(exc):
                raise
            pending[organ] = f"{type(exc).__name__}: {str(exc)[:300]}"
            continue
        row = {"mission_id": ctx.mission_id, "lineage": p["lineage"], "revision": p["revision"], "organ": organ,
               "supersession_id": body["supersession_id"], "decision": p["decision"],
               "status": got["ack"]["status"], "results": got["ack"]["results"],
               "state_digest": got["ack"]["state_digest"], "ack_sha256": got["ack_sha256"],
               "message_sha256": got["message_sha256"], "organ_head": got["organ_head"],
               "key_holders": KEY_HOLDERS}
        if ctx.journal is not None:
            ctx.journal.record("propagation.ack", row, key=[body["supersession_id"], "ack"])
        delivered[organ] = got["ack"]["status"]
    return {"lineage": p["lineage"], "revision": p["revision"], "decision": p["decision"],
            "affected": sorted(p["bodies"]), "delivered": delivered, "already_acknowledged": already,
            "pending": pending, "converged": not pending, "authority_created": False, "external_effects": None}


def status(params: dict, ctx: InvocationContext) -> dict:
    try:
        p = supersession_plan(params, ctx)
    except CapabilityError as exc:
        if "runs first" not in str(exc):
            raise
        return {"converged": False, "lineage": lineage_for(str(pilots._folder(params, ctx))), "revision": 0,
                "waiting": [], "affected": [], "reason": str(exc)}
    done = acknowledged(ctx.journal, p["lineage"])
    behind = sorted(o for o, b in p["bodies"].items()
                    if done.get(o, {}).get("supersession_id") != b["supersession_id"])
    # An affected organ this mission names no checkout for cannot be reached by it: reported, never awaited, so one
    # absent organ cannot hold the decision and every other organ's update hostage (causal containment). An organ
    # that is configured but has not acknowledged is awaited.
    configured = {o for o in ORGANS if params.get(f"{o}_root")} if any(params.get(f"{o}_root") for o in ORGANS) \
        else set(ORGANS)
    waiting = [o for o in behind if o in configured]
    return {"converged": not waiting, "lineage": p["lineage"], "revision": p["revision"], "waiting": waiting,
            "not_configured": [o for o in behind if o not in configured], "affected": sorted(p["bodies"])}


def redelivery_proof(*, spec: dict, strategy: dict, capability_id: str, consequence_class: str, prior: int,
                     limit: int) -> dict:
    """Whether an interrupted propagation may be settled without asking: every receiving inbox deduplicates by
    supersession_id, so redelivering changes nothing already applied. Holds only under the founder's mandate."""
    predicates = {
        "founder_mandate": (spec.get("standing_reconciliation") or {}).get("idempotent_delivery") is True,
        "idempotent_capability": capability_id == "consequence.propagate",
        "internal_consequence_only": consequence_class == "internal_write",
        "no_spend": float(strategy.get("cost_usd", 0.0) or 0.0) == 0.0,
        "within_limit": isinstance(prior, int) and prior < limit,
    }
    return {"holds": all(predicates.values()), "predicates": predicates, "status": "RECONCILED_REDELIVERABLE",
            "evidence": {"receiver": "adapters/supersession_inbox.py (dedupe by supersession_id; monotonic "
                                     "revisions)", "prior_standing_reconciliations": prior, "limit": limit}}
