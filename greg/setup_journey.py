"""The founder's setup journey (directive section 26) as one checklist read from the body's own state.

DOWNLOAD -> INSTALL -> AUTHENTICATE AS FOUNDER -> ENROLL BODY -> CONNECT MODELS -> CONNECT TOOLS / APIS / PLUGINS ->
CONNECT ACCOUNTS -> GRANT SELECTED PERMISSIONS -> CONFIGURE AUTHORITY / BUDGETS -> ACTIVATE -> GREG RUNS.

Each step already has its own command; this joins them. A step is done only on evidence the body holds: its config,
a founder-signed command the body accepted (``command.accepted``), what the body recorded on accepting it, the MCP
servers installed under its read roots, the names (never the values) of the credentials in its broker, the record of
a boot in its main loop, and a fresh heartbeat. The first step not done is NEXT and carries the exact command that does
it; the steps after it are listed as waiting, since most need the one before (a model route is signed with the
enrolled key; a mission's light cone is the authority and budget it runs under). Reading this writes, signs and grants
nothing: it is a projection for the founder, like ``greg status``.

Download is reported for what it is: GREG running from a source tree. A downloaded, signature-verified bundle is not
built yet (directive unit S26-A), so that step carries its gap even though everything after it can proceed.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

RUN_WINDOW = timedelta(minutes=10)      # a body ticking every 30 s writes its heartbeat well inside this
STEPS = (
    ("download", "Download GREG"),
    ("install", "Install"),
    ("founder", "Authenticate as founder"),
    ("enroll_body", "Enroll body"),
    ("models", "Connect models"),
    ("tools", "Connect tools / APIs / plugins"),
    ("accounts", "Connect accounts"),
    ("permissions", "Grant selected permissions"),
    ("authority_budgets", "Configure authority / budgets"),
    ("activate", "Activate"),
    ("runs", "GREG runs"),
)


def _accepted(journal, kind: str) -> list[dict]:
    return [e.payload for e in journal.replay("command.accepted") if e.payload.get("kind") == kind]


def _step(done: bool, evidence, next_command: str, gap: str | None = None) -> dict:
    return {"done": bool(done), "evidence": evidence, "next": next_command, **({"gap": gap} if gap else {})}


def _source_tree() -> dict:
    root = Path(__file__).resolve().parents[1]
    head = root / ".git" / "HEAD"
    return {"source": str(root), "git": head.is_file()}


def journey(home: str | Path, *, now: datetime | None = None) -> dict:
    """The eleven setup steps in order, each with its evidence, and the one to do next."""
    from greg import mcp_tools, metrics
    from greg.body import Layout, founder_keys, observe
    from greg.capabilities import BUILTINS, CapabilityError, SecretBroker
    now = now or datetime.now(UTC)
    home = Path(home)
    layout = Layout(home)
    h = f"--home {home}"
    key = "--key FOUNDER_KEY.pem"
    steps = {"download": _step(True, _source_tree(), "",
                               gap="running from a source tree; a downloaded, signature-verified bundle is not built "
                                   "yet (S26-A)")}
    if not layout.config.is_file():
        steps["install"] = _step(False, None, f"greg {h} init --read-root DIR")
        return _ordered(steps)
    config = json.loads(layout.config.read_text())
    steps["install"] = _step(True, {"body_id": config["body_id"], "read_roots": config["read_roots"]}, "")
    heartbeat = json.loads(layout.heartbeat.read_text()) if layout.heartbeat.is_file() else None
    try:
        names, why = SecretBroker(layout.secrets).names(), None
    except (CapabilityError, OSError, ValueError) as exc:
        names, why = [], str(exc)
    if not layout.ledger.exists():
        journal_steps = None
    else:
        with observe(home, actor="spiffe://uniimente.internal/greg/setup-reader") as journal:
            enrolled = list(founder_keys(journal))
            tier = metrics.tier_status(journal, enrolled)
            designated = [e.payload for e in journal.replay("body.designated")]
            models = [e.payload["selection"] for e in journal.replay("model.configured")]
            attached = sorted({e.payload["capability_id"] for e in journal.replay("capability.state")
                               if e.payload.get("state") == "ATTACHED" and e.payload.get("by") == "founder command"})
            grants = [p["digest"] for p in _accepted(journal, "AUTONOMY_GRANT")]
            missions = [{"mission_id": p["envelope"]["body"].get("mission_id"),
                         "budget_usd": (p["envelope"]["body"].get("light_cone") or {}).get("budget_usd"),
                         "max_consequence_class": (p["envelope"]["body"].get("light_cone") or {})
                         .get("max_consequence_class")} for p in _accepted(journal, "MISSION")]
            treasury = [p["digest"] for p in _accepted(journal, "TREASURY_REQUIREMENTS")]
            booted = [e.payload.get("boot_id") for e in journal.replay("body.booted") if e.payload.get("main_loop")]
            extra = sorted({e.payload["capability_id"] for e in journal.replay("capability.registered")
                            if e.payload.get("capability_id") not in BUILTINS})
        journal_steps = True
    if journal_steps is None:
        enrolled, tier, designated, models, attached, grants, missions, treasury, booted, extra = \
            [], {}, [], [], [], [], [], [], [], []
    steps["founder"] = _step(enrolled, {"founder_keys": enrolled, "founder_tier": tier},
                             f"greg founder keygen {key} && greg {h} founder enroll --pubkey FOUNDER_KEY.pub")
    steps["enroll_body"] = _step(designated, designated[-1:] or None, f"greg {h} body designate {key}")
    steps["models"] = _step(models, models[-1:] or None,
                            f"greg {h} model set --route ollama --local-model MODEL {key}")
    servers = sorted(mcp_tools.installed_servers(config["read_roots"]))
    steps["tools"] = _step(servers or extra, {"mcp_servers": servers, "registered_capabilities": extra},
                           f"install an MCP server under a read root ({', '.join(config['read_roots'])}), then "
                           f"greg {h} mcp list --tools")
    steps["accounts"] = _step(names, {"credential_names": names, **({"unreadable": why} if why else {})},
                              f"greg {h} secret set NAME")
    steps["permissions"] = _step(attached or grants, {"attached_by_founder": attached, "autonomy_grants": grants,
                                                      "read_roots": config["read_roots"]},
                                 f"greg {h} attach CAPABILITY_ID {key}")
    steps["authority_budgets"] = _step(missions or treasury, {"signed_missions": missions,
                                                              "treasury_requirements": treasury},
                                       f"greg {h} mission new TEMPLATE ... {key}  (its light cone is the authority "
                                       "and budget it runs under)")
    steps["activate"] = _step(booted, {"main_loop_boots": len(booted)},
                              f"greg {h} service install --platform linux|macos|supervisord  (or: greg {h} run)")
    fresh = None
    if heartbeat:
        try:
            fresh = now - datetime.fromisoformat(str(heartbeat.get("at")))
        except ValueError:
            fresh = None
    running = bool(heartbeat and heartbeat.get("state") == "RUNNING" and fresh is not None
                   and timedelta(0) <= fresh <= RUN_WINDOW and missions)
    steps["runs"] = _step(running, {"heartbeat": {k: heartbeat.get(k) for k in ("state", "at", "pid")}
                                    if heartbeat else None, "missions": len(missions)},
                          f"greg {h} status  (the body ticks in its main loop and its heartbeat is under "
                          f"{int(RUN_WINDOW.total_seconds() // 60)} minutes old)")
    return _ordered(steps)


def _ordered(steps: dict) -> dict:
    rows, next_step = [], None
    for name, title in STEPS:
        step = steps.get(name) or _step(False, None, "")
        if step["done"]:
            status = "DONE"
        elif next_step is None:
            status, next_step = "NEXT", name
        else:
            status = "WAITING"
        rows.append({"step": name, "title": title, "status": status, **step})
    return {"steps": rows, "next": next_step, "complete": next_step is None,
            "gaps": [r["gap"] for r in rows if r.get("gap")],
            "grants": "none: this checklist reads state and signs nothing"}


def render(result: dict) -> str:
    lines = []
    for n, row in enumerate(result["steps"], 1):
        mark = {"DONE": "x", "NEXT": ">", "WAITING": " "}[row["status"]]
        lines.append(f"[{mark}] {n:2}. {row['title']}" + (f"  -- {row['next']}" if row["status"] == "NEXT" else ""))
        if row.get("gap"):
            lines.append(f"        gap: {row['gap']}")
    lines.append("GREG runs." if result["complete"] else f"next: {result['next']}")
    return "\n".join(lines)
