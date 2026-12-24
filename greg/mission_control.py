"""Mission Control: the founder's first view of GREG as one working institution.

It is not a second interface or a dashboard of decorative cards. Every number and row on it is a
projection of state GREG already keeps, read through the console's read-only observer:

  body status (``greg.body.status``)       capabilities with attachment state and health, security,
                                           presence, compute, decisions, developmental position,
                                           cognition receipts, the VEPMC conditions
  the mission book (``MissionBook``)       what GREG is doing, under which light cone and budget
  the morning projection                   Night Shift / Morning Tribunal (thirteen questions)
  the Foundry completion contract          which of the 55 systems are runnable, partial, or have
                                           registered alternates
  the genome admission evidence            the Mind's measured verdicts, not a feature list
  worker providers and the browser         whether GREG's hands can actually run on this body

The first page answers five questions (what GREG is, what it can do now, what it is doing, what it can
be commanded to do, what needs Alfonso's authority). Each capability carries one of five truthful
classes: RUNNABLE, NEEDS_FOUNDER_ATTACH, BLOCKED (with the missing dependency), PARTIAL (with its gap)
and SPENDS_MONEY (available, but needs a signed budget). A view with nothing to show says so and names
what would fill it; nothing is invented to fill space.

Founder mode (directive 26.A3 and 32, MU-B) adds the readiness ladder beside those classes: each capability's
KNOWN, INSTALLED, CREDENTIALLED, GRANTED, EXERCISED or VERIFIED rung, computed cumulatively from retained evidence by
``greg.capabilities.capability_readiness``, with a typed blocker for the first missing rung and its governed
contract. Success there is capabilities VERIFIED, never the number of tools known.

Writes stay where the console already puts them: founder-signed command files, and the same
review-and-sign page for proposals. Mission Control adds no write path of its own.
"""
from __future__ import annotations

import html
import json
from pathlib import Path

VIEWS = (("overview", "Overview"), ("command", "Command"), ("mind", "Mind"), ("body", "Body"), ("organs", "Organs"),
         ("goals", "Goal Chase"), ("ventures", "Ventures"), ("proof", "Proof & Memory"), ("authority", "Authority"),
         ("night", "Night Shift"), ("readiness", "Founder mode"))
KERNEL_ROOT = Path(__file__).resolve().parents[1]
ADMISSION = KERNEL_ROOT / "docs/evidence/greg-genome-admission/2026-10-13-v1/results.json"
REALITY = ("PROPOSED", "SIMULATED", "LOCAL-REAL", "EXPERIMENTALLY-VERIFIED", "FOUNDER-DEVICE-VERIFIED", "EXTERNALLY-VERIFIED")


def _e(value) -> str:
    return html.escape(str(value), quote=True)


# -- projection ---------------------------------------------------------------------------------

def classify_capability(c: dict, providers: dict) -> dict:
    """One truthful class per capability, from its own manifest state and health."""
    cid, state, health = c["capability_id"], c.get("state", ""), c.get("health", "")
    if cid == "worker.commission":
        ready = [n for n, ok in providers.items() if ok]
        if not ready:
            return {"class": "BLOCKED", "why": "no worker provider is installed on this body (Claude Code, Codex or Aider)"}
        return {"class": "SPENDS_MONEY", "why": f"providers ready: {', '.join(ready)}; each work order needs a signed budget"}
    if state in ("VERIFIED", "DETACHED", "REGISTERED", "WITHHELD"):
        return {"class": "NEEDS_FOUNDER_ATTACH", "why": f"{state.lower()}: attaching it is your decision"}
    if state == "QUARANTINED":
        return {"class": "BLOCKED", "why": "quarantined after a failure; see Proof & Memory"}
    if health and health != "available":
        return {"class": "BLOCKED", "why": str(health)}
    if c.get("credentials"):
        return {"class": "BLOCKED", "why": "needs credentials: " + ", ".join(map(str, c["credentials"]))}
    if c.get("consequence_class") in ("external_contact", "financial", "irreversible"):
        return {"class": "RUNNABLE", "why": f"{c['consequence_class']}: every use asks you or needs a signed standing mandate"}
    return {"class": "RUNNABLE", "why": "attached and available" + (" (asks before writing)" if c.get("consequence_class") == "internal_write" else "")}


def _providers() -> dict:
    try:
        from greg.workers import PROVIDERS
        return {name: bool(p.available()[0]) for name, p in PROVIDERS.items()}
    except Exception:  # a missing optional dependency is a fact about the body, not a crash of the view
        return {}


def _foundry() -> dict:
    import yaml
    from foundry.systems import ALTERNATES, SYSTEMS
    rows = yaml.safe_load((KERNEL_ROOT / "foundry/completion.yaml").read_text())
    from foundry.arsenal import technology
    systems = []
    for sid in range(1, 56):
        row = rows.get(sid, {})
        systems.append({"id": sid, "name": technology(sid).name, "state": row.get("state", "UNKNOWN"),
                        "module": SYSTEMS.get(sid), "alternates": list(ALTERNATES.get(sid, ())),
                        "gap": (row.get("gap") or "")[:300], "interface": (row.get("interface") or "")[:200]})
    counts = {}
    for s in systems:
        counts[s["state"]] = counts.get(s["state"], 0) + 1
    return {"counts": counts, "systems": systems,
            "note": "COMPLETE is bounded local contract evidence re-derived by re-running each system; never full-machine completion"}


def vpl() -> dict:
    """The Mind's bottleneck metric, Verified Polyintelligence Lift: distinct held-out problem families where a frozen
    P6 verdict says a composition beat the strongest single intelligence, counted only while that verdict still binds
    the recipe code it measured (greg.cognition.compiler.recipe_stale). A lift whose code has changed is listed as
    stale and not counted. VPL measures the Mind; VEPMC measures the embodied body. They are never added together."""
    from greg.cognition.compiler import evidence_index, recipe_stale
    lifted, stale = {}, []
    for name, record in sorted(evidence_index().get("recipes", {}).items()):
        if record.get("status") != "VPL_LIFT":
            continue
        why = recipe_stale(name, record)
        if why:
            stale.append({"recipe": name, "family": record.get("family"), "why": why})
        else:
            lifted.setdefault(record.get("family"), []).append(name)
    return {"VPL": len(lifted), "families": sorted(lifted), "recipes": lifted, "stale_lifts": stale,
            "measures": "the Mind: held-out families where composition beats the best single intelligence",
            "kept_apart_from": "VEPMC, which measures embodied mission closure; neither is added to the other"}


def _mind() -> dict:
    if not ADMISSION.is_file():
        return {"genomes": [], "missing": str(ADMISSION), "vpl": vpl()}
    data = json.loads(ADMISSION.read_text())
    out = []
    for family, g in sorted(data.get("genomes", {}).items()):
        vb = g.get("vs_baseline", {})
        out.append({"family": family, "layer": g.get("layer"), "status": g.get("status"), "intelligence_id": g.get("intelligence_id"),
                    "baseline": g.get("baseline", ""), "wins": vb.get("wins"), "losses": vb.get("losses")})
    counts = {}
    for g in out:
        counts[g["status"]] = counts.get(g["status"], 0) + 1
    return {"genomes": out, "counts": counts, "frozen": data.get("freeze_sha256", "")[:16], "source_commit": data.get("source_commit"),
            "vpl": vpl()}


def _community(journal) -> list[dict]:
    """Per intake channel, what retained community items say as typed evidence (greg.dataplane.community_evidence):
    one source is one unit per claim, a coordinated campaign is flagged and capped, minority reports are kept.
    Evidence only: nothing here changes a priority, a mission or a permission."""
    from greg import dataplane
    channels = sorted({e.payload.get("channel") for e in journal.replay("external.ingested")
                       if e.payload.get("channel") and not e.payload.get("quarantined")})
    return [dataplane.community_evidence(journal, channel) for channel in channels]


def _credentials(home, handles) -> list[dict]:
    """Every credential GREG holds, by handle and kind; for an OAuth login, what the founder authorized and where it
    may renew. Values are never read into the page."""
    from greg import mcp_login
    from greg.body import Layout
    from greg.capabilities import CapabilityError, SecretBroker, _expiry
    broker = SecretBroker(Layout(home).secrets)
    rows = []
    for handle in handles:
        login = mcp_login.record(broker, handle) if handle.startswith("mcp:") else None
        try:
            bound = broker.bounds(handle)
        except CapabilityError as exc:           # one damaged entry must not take the whole page away
            rows.append({"handle": handle, "kind": "token or key", "server": f"refused: {exc}"})
            continue
        rows.append({"handle": handle, "kind": "token or key",
                     **({"server": "only " + ", ".join(bound["hosts"])} if bound.get("hosts") else {}),
                     **({"expires_at": _expiry(bound["expires_at"]).timestamp()} if bound.get("expires_at") else {}),
                     **(mcp_login.public(login) if login else {})})
    return rows


def _tool_servers(home) -> dict:
    """MCP servers the founder installed under the body's read roots (a directory scan; nothing is started)."""
    from greg.body import Layout
    from greg.mcp_tools import installed_servers
    try:
        return installed_servers(json.loads(Layout(home).config.read_text())["read_roots"])
    except (OSError, ValueError, KeyError):
        return {}


def cost_rows(actions: list[dict], missions: list[dict], fixtures: list[dict], builds: list[dict] = ()) -> list[dict]:
    """Per mission, money kept in distinct columns, never netted: the signed budget; what was booked; how much of
    that a provider measured; how much was booked at the signed cap because the true spend was unknown or not
    reported; what Capability Genesis builds were billed (part of the booked total: the build budget is carved
    from the same cone); and fixture amounts that moved no money. Read from recorded facts, never estimated."""
    rows = {m["mission_id"]: {"mission_id": m["mission_id"], "budget_usd": float(m["cone"].get("budget_usd") or 0),
                              "booked_usd": 0.0, "measured_usd": 0.0, "unknown_at_cap_usd": 0.0, "build_usd": 0.0,
                              "fixture_cents": 0, "money_moved": False} for m in missions}
    for b in builds:
        row = rows.get(b.get("mission_id"))
        if row is not None:
            row["build_usd"] += float(b.get("cost_usd") or 0.0)
            row["booked_usd"] += float(b.get("cost_usd") or 0.0)
            if b.get("at_cap"):
                row["unknown_at_cap_usd"] += float(b.get("cost_usd") or 0.0)
    for a in actions:
        row = rows.get(a.get("mission_id"))
        # A metered dispatch the founder reconciled as not executed keeps its signed cap booked (H.G4).
        if row is None or a.get("status") not in ("DONE", "RECONCILED_NOT_EXECUTED"):
            continue
        cost = float(a.get("cost_usd") or 0.0)
        row["booked_usd"] += cost
        basis = a.get("spend_basis")
        if basis == "provider_reported":
            row["measured_usd"] += float(a.get("provider_reported_usd") or 0.0)
        elif basis and basis.startswith("signed_cap"):
            row["unknown_at_cap_usd"] += cost
    for f in fixtures:
        if f.get("mission_id") in rows:
            rows[f["mission_id"]]["fixture_cents"] += int((f.get("totals") or {}).get("revenue") or 0)
    return [{k: (round(v, 6) if isinstance(v, float) else v) for k, v in r.items()} for r in rows.values()]


def _resilience(console) -> dict:
    from greg.body import observe
    from greg import resilience
    try:
        with observe(console.home, actor="spiffe://uniimente.internal/greg/mission-control-resilience") as journal:
            return resilience.summary(journal)
    except Exception as exc:             # a projection failure is shown, never hidden
        return {"error": type(exc).__name__}


def _books(home, mission_id):
    from greg.venture_rehearsal import books
    return books(home, mission_id)


def projection(console) -> dict:
    """Everything Mission Control shows, from retained state only."""
    from greg.body import morning_projection, observe, status
    from greg.missions import MissionBook
    from greg import templates
    st = status(console.home)
    providers = _providers()
    caps = []
    for c in st["capabilities"]:
        k = classify_capability(c, providers)
        caps.append({"capability_id": c["capability_id"], "description": c.get("description", ""),
                     "consequence_class": c.get("consequence_class"), "state": c.get("state"), **k})
    by_class = {}
    for c in caps:
        by_class[c["class"]] = by_class.get(c["class"], 0) + 1
    with observe(console.home, actor="spiffe://uniimente.internal/greg/mission-control") as journal:
        book = MissionBook(journal)
        missions = []
        for mid, m in sorted(book.missions.items()):
            cone = m.spec.get("light_cone", {})
            missions.append({"mission_id": mid, "status": m.status, "paused": m.paused, "blocker": (m.blocker or {}).get("why"),
                             "intended_effect": m.spec.get("intended_effect", ""), "closure": m.spec.get("closure", {}).get("kind"),
                             "actions_done": m.actions_done, "next_observe_at": m.next_observe_at,
                             "cone": {"capabilities": cone.get("capabilities", []), "ceiling": cone.get("max_consequence_class"),
                                      "budget_usd": cone.get("budget_usd"), "horizon": cone.get("horizon")}})
        # One row per appraisal. A mission can hold several (each hold or failure closure has its own, and a closure
        # whose sensor was detached is appraised again after the re-attach), so each row says which closure it is
        # for; an UNAVAILABLE row carries the appraiser's own reason, because the word alone does not say whether a
        # run was killed, a capability was not attached, or the closure was appraised too late to refute.
        closure_kinds = {e.event_id: label for kind, label in (("mission.held", "hold"), ("mission.unmet", "failure closure"))
                         for e in journal.replay(kind)}
        appraisals = [_appraisal_row(e, closure_kinds) for e in journal.replay("mission.appraised")][-20:]
        receipts = len(journal.ledger.by_type("receipt")) if hasattr(journal, "ledger") else None
        retained = journal.replay()
        events = len(retained)
        # Per-mission traces are #44's correlation over retained events: every row is a ledger fact.
        from foundry.systems import observability
        from greg import metrics as _metrics
        order = {r.payload.get("event_id"): r.seq for r in journal.ledger.by_type("event")}
        traces = {mid: t["spans"][-200:] for mid, t in observability.correlate(
            [{"type": e.type, "event_id": e.event_id, "payload": e.payload, "seq": order.get(e.event_id, -1),
              "at": e.payload.get("at") or e.occurred_at} for e in retained])["missions"].items()}
        sandbox = _metrics.sandbox_whole_machine(journal)
        quarantined = [e.payload for e in journal.replay("capability.quarantined")][-10:]
        action_rows = [e.payload for e in journal.replay("mission.action")]
        from greg.ventures import changes
        venture_changes = changes(journal)[-10:][::-1] if hasattr(journal, "ledger") else []
        tool_answers = []                       # the latest answers from installed MCP servers, from their receipts
        for r in reversed(journal.ledger.by_type("receipt") if hasattr(journal, "ledger") else []):
            out = (r.payload.get("result") or {}).get("output")
            if isinstance(out, dict) and {"server", "tool", "trust"} <= set(out):
                text = out.get("text")
                tool_answers.append({"server": out["server"], "tool": out["tool"], "trust": out["trust"],
                                     "text": text if isinstance(text, str) else json.dumps(text, default=str),
                                     "receipt": r.hash, "at": r.ts_utc})
            if len(tool_answers) >= 5:
                break
        payer = {e.payload["deficit_id"]: e.payload.get("mission_id") for e in journal.replay("deficit.opened")}
        build_rows = [{"mission_id": payer.get(e.payload.get("deficit_id")), "cost_usd": e.payload.get("cost_usd")}
                      for kind in ("genesis.built", "genesis.unbuilt") for e in journal.replay(kind)]
        # A builder call the body died inside is charged at the ceiling it was given (Genesis._build_spend).
        from greg.genesis import SETTLES_BUILD
        settled = {(e.payload["deficit_id"], e.payload.get("build"))
                   for kind in SETTLES_BUILD for e in journal.replay(kind)}
        build_rows += [{"mission_id": payer.get(e.payload["deficit_id"]), "cost_usd": e.payload.get("reserved_usd"),
                        "at_cap": True} for e in journal.replay("genesis.build_started")
                       if (e.payload["deficit_id"], e.payload.get("build")) not in settled]
        toggles = [e.type for e in journal.replay("body.") if e.type in ("greg.body.paused", "greg.body.resumed")]
        signed_pause = bool(toggles) and toggles[-1] == "greg.body.paused"
        from greg.body import crash_loop_hold
        hold = crash_loop_hold(journal)
        community = _community(journal)
        from greg.capabilities import readiness_evidence
        ladder_evidence = readiness_evidence(journal)      # MU-B: the readiness ladder's retained evidence
    morning = morning_projection(console.home)
    dossiers = []
    folder = console.deliver_root() / "first-mission"
    if folder.is_dir():
        dossiers = [p.name for p in sorted(folder.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)[:10]]
    ventures = []
    vfolder = console.deliver_root() / "ventures"
    if vfolder.is_dir():
        ventures = [p.name for p in sorted(vfolder.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True)[:10]]
    heartbeat = dict(st.get("background") or {})
    if heartbeat.get("at"):                     # a heartbeat older than three minutes is not a running body
        from datetime import datetime, timezone
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(heartbeat["at"].replace("Z", "+00:00"))).total_seconds()
        if age >= 180:
            heartbeat["state"] = f"NOT RUNNING (last seen {int(age // 60)} min ago)"
    active = [m for m in missions if m["status"] not in ("ACHIEVED", "ABANDONED", "FAILED", "STOPPED")]
    out = {
        "identity": {"body_id": st["body_id"], "version": st.get("version"), "boots": st.get("boots"),
                     "founder_keys": len(st["security"]["founder_keys_enrolled"]), "chain_verified": st["security"]["chain_verified"],
                     "background": heartbeat.get("state", "NOT RUNNING"), "signer": console.key is not None,
                     "stop": st["security"]["stop_file_present"], "pause": st["security"]["pause_file_present"],
                     "paused": signed_pause and hold is None, "held": (hold or {}).get("why")},
        "capabilities": caps, "capability_classes": by_class, "providers": providers,
        "missions": missions, "active_missions": len(active),
        "decisions": st["decisions_required"], "goals": st.get("goals", []),
        "position": st.get("developmental_position", {}), "vepmc": st.get("single_bottleneck_metric", {}),
        "founder_tier": st.get("founder_tier", {}),
        "presence": st.get("presence", {}), "compute": st.get("compute", {}), "devices": st["security"].get("devices", []),
        "anchor": st.get("external_anchor", {}), "cognition": st.get("cognition", {}),
        "appraisals": appraisals, "receipts": receipts, "events": events, "quarantined": quarantined,
        "morning": {k: morning.get(k) for k in ("q1_goals_worked_on", "q3_what_i_did", "q4_intentionally_not_done", "q6_what_failed",
                                                 "q7_surprises", "q9_learned", "q12_decisions_required", "q13_tonight", "claims_not_made")},
        "templates": sorted(templates.TEMPLATES), "dossiers": dossiers, "ventures": ventures,
        "venture_changes": venture_changes,
        "rehearsals": [b for b in (_books(console.home, m["mission_id"]) for m in missions
                                   if m["mission_id"].startswith("m:venture-rehearsal-")) if b],
        "foundry": _foundry(), "mind": _mind(), "read_roots": st.get("permissions", {}).get("read_roots", []),
        "tool_servers": _tool_servers(console.home), "tool_answers": tool_answers,
        "resilience": _resilience(console), "community": community, "credentials": _credentials(console.home, st.get("secret_handles", [])),
        "refused_keys": st.get("refused_model_keys", []),
        "traces": traces, "sandbox_integration": sandbox,
        "blockers": morning["blockers"],    # greg/blockers.py section: the records, or why they could not be computed
    }
    out["costs"] = cost_rows(action_rows, out["missions"], out["rehearsals"], build_rows)
    out["readiness"] = readiness_rows(caps, st, ladder_evidence)
    return out


def readiness_rows(caps: list[dict], st: dict, evidence: dict) -> dict:
    """Directive sections 26.A3 and 32 (MU-B): each capability's KNOWN..VERIFIED rung, computed from evidence by
    ``greg.capabilities.capability_readiness``, with its typed blocker and governed contract; added to each row of
    ``caps`` and summarised per rung. Credential handles are compared by name; no secret value is read."""
    from greg.capabilities import BUILTINS, capability_readiness, governed_contract, readiness_summary, READINESS_RULES
    held = st.get("secret_handles", [])
    health = {c["capability_id"]: c.get("health") for c in st.get("capabilities", [])}
    rows = []
    for c in caps:
        entry = BUILTINS.get(c["capability_id"])
        if entry is None:                    # status lists only catalog manifests; anything else is shown as unknown
            continue
        manifest = entry[0]
        r = capability_readiness(manifest, state=c.get("state") or "", health=health.get(c["capability_id"]),
                                 held_handles=held, evidence=evidence)
        c.update(readiness=r["readiness"], rungs=r["rungs"], readiness_blocker=r["blocker"],
                 contract=governed_contract(manifest, state=c.get("state") or "", health=health.get(c["capability_id"]),
                                            held_handles=held, failure=evidence.get("failures", {}).get(c["capability_id"])))
        rows.append(r)
    return {**readiness_summary(rows), "rules": READINESS_RULES,
            "rows": [{"capability_id": r["capability_id"], "grant_live_in": r["grant_live_in"]} for r in rows]}


# -- rendering ---------------------------------------------------------------------------------

STYLE_EXTRA = """
nav.mc{display:flex;gap:4px;overflow-x:auto;padding:4px 0 8px;margin:0 0 4px;border-bottom:1px solid var(--line)}
nav.mc a{white-space:nowrap;padding:6px 10px;border-radius:6px;text-decoration:none;color:var(--fg);border:1px solid transparent}
nav.mc a.on{border-color:var(--accent);color:var(--accent);font-weight:600}
.q{border-left:3px solid var(--accent);padding-left:10px;margin:10px 0}.q h2{margin:0 0 4px}
.cls{font-size:12px;font-weight:600;padding:1px 7px;border-radius:99px;border:1px solid var(--line);white-space:nowrap}
.cls.RUNNABLE,.cls.COMPLETE,.cls.DEFAULT_FOR_GEOMETRY,.cls.VERIFIED{color:var(--ok);border-color:var(--ok)}
.cls.BLOCKED,.cls.REFUTED,.cls.OUTSTANDING{color:var(--warn);border-color:var(--warn)}
.cls.SPENDS_MONEY,.cls.NEEDS_FOUNDER_ATTACH,.cls.PARTIAL{color:var(--accent);border-color:var(--accent)}
.reality{font-size:12px;color:var(--muted)}.empty{color:var(--muted);font-style:italic}
section{overflow-x:auto}
"""


def _appraisal_row(event, closure_kinds: dict) -> dict:
    data = event.payload
    closure = data.get("closure_event")
    row = {"mission_id": data.get("mission_id"), "verdict": data.get("verdict"), "at": event.occurred_at,
           "closure": f"{closure_kinds.get(closure, 'closure')} {str(closure)[:8]}" if closure else "achievement"}
    if data.get("verdict") == "UNAVAILABLE":
        row["why"] = "; ".join(str(f) for f in (data.get("findings") or [])[:3])[:900]
        fresh = (data.get("appraised_late") or {}).get("fresh_appraisal") or {}
        if fresh.get("note"):       # a stale closure: where the mission's timely appraisal comes from, or that none will
            row["fresh_appraisal"] = str(fresh["note"])[:300]
    return row


def _cls(name) -> str:
    return f"<span class='cls {_e(name)}'>{_e(name)}</span>"


def _nav(view: str) -> str:
    return "<nav class=mc>" + "".join(f"<a href='/mc/{k}' class='{'on' if k == view else ''}'>{_e(t)}</a>" for k, t in VIEWS) + "</nav>"


def _table(headers, rows) -> str:
    if not rows:
        return "<p class=empty>Nothing yet.</p>"
    return ("<table><tr>" + "".join(f"<th>{_e(h)}</th>" for h in headers) + "</tr>"
            + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>")


def _button(console, action: str, fields: dict, label: str, *, cls: str = "secondary", confirm: str | None = None) -> str:
    """Posts to the console's existing signed-command handlers; Mission Control has no write path of its own."""
    hidden = "".join(f"<input type=hidden name='{_e(k)}' value='{_e(v)}'>" for k, v in fields.items())
    onsubmit = f" onsubmit=\"return confirm('{_e(confirm)}')\"" if confirm else ""
    disabled = "" if console.key is not None else " disabled title='read-only console: no founder key'"
    return (f"<form class=inline method=post action='{_e(action)}'{onsubmit}><input type=hidden name=csrf "
            f"value='{_e(console.csrf)}'>{hidden}<button class='{cls}'{disabled}>{_e(label)}</button></form>")


def _mission_controls(console, m) -> str:
    if m["status"] in ("ACHIEVED", "ABANDONED", "SUPERSEDED"):
        return ""
    pause = (_button(console, "/lifecycle", {"mission_id": m["mission_id"], "action": "resume"}, "Resume") if m["paused"]
             else _button(console, "/lifecycle", {"mission_id": m["mission_id"], "action": "pause"}, "Pause"))
    return pause + " " + _button(console, "/lifecycle", {"mission_id": m["mission_id"], "action": "revoke"}, "Revoke",
                                 cls="danger", confirm=f"Revoke {m['mission_id']}? It stops and is not resumed.")


def _first_mission_form(console, form) -> str:
    can = console.key is not None
    return ("<form method=post action=/first-mission><input type=hidden name=csrf value='" + _e(console.csrf) + "'>"
            "<label>Effort budget (units of work GREG may plan into the selection) "
            "<input name=effort_budget type=number min=1 max=200 value=8 style='width:7em'></label> "
            "<button>Prepare the Founder's First Mission</button></form>"
            "<p class=muted>GREG drafts one mission contract and shows you exactly what signing it allows. "
            + ("Nothing runs until you sign." if can else "This console is read-only (no founder key); review works, signing needs <code>--key</code>.")
            + "</p>")


def render_view(console, view: str, form) -> str:
    p = projection(console)
    ident = p["identity"]
    head = (f"<h1>GREG Mission Control</h1><p class=muted>Body {_e(ident['body_id'])} · "
            f"{'<span class=ok>' + _e(ident['background']) + '</span>' if ident['background'] in ('RUNNING', 'PAUSED') else '<span class=warn>' + _e(ident['background']) + '</span>'}"
            f" · ledger chain {'<span class=ok>verified</span>' if ident['chain_verified'] else '<b class=warn>FAILED</b>'}"
            f" · {'founder key unlocked' if ident['signer'] else '<span class=warn>read-only (start with --key to sign)</span>'}"
            f"{' · <b class=warn>STOP file present</b>' if ident['stop'] else ''}{' · <b class=warn>paused</b>' if ident['pause'] or ident['paused'] else ''}{' · <b class=warn>held by the crash-loop breaker: ' + _e(ident['held']) + '</b>' if ident.get('held') else ''}</p>")
    body = {"overview": _overview, "command": _command, "mind": _mind_view, "body": _body_view, "organs": _organs,
            "goals": _goals, "ventures": _ventures, "proof": _proof, "authority": _authority, "night": _night, "readiness": _founder_mode}[view](console, p, form)
    return head + _nav(view) + body


def _overview(console, p, form) -> str:
    c = p["capability_classes"]
    runnable = c.get("RUNNABLE", 0)
    pos = p["position"] or {}
    decisions = p["decisions"]
    out = ["<section class=q><h2>What is GREG?</h2><p>A persistent institution on this computer that works toward the "
           "objectives you authorize. It plans with many kinds of intelligence, acts only through capabilities you have "
           "attached, keeps a hash-chained record of everything it does, and never creates authority for itself. You can "
           "pause, revoke or stop it at any time.</p></section>",
           "<section class=q><h2>What can it actually do right now?</h2><div class=grid>"
           + "".join(f"<div class=stat><b>{c.get(k, 0)}</b>{_cls(k)}</div>" for k in ("RUNNABLE", "NEEDS_FOUNDER_ATTACH", "SPENDS_MONEY", "BLOCKED"))
           + f"<div class=stat><b>{p['foundry']['counts'].get('COMPLETE', 0)}/55</b>Foundry systems with re-derived evidence</div>"
           f"<div class=stat><b>{p['mind']['counts'].get('DEFAULT_FOR_GEOMETRY', 0) + p['mind']['counts'].get('NICHE_CAPABILITY', 0)}</b>admitted intelligences (measured)</div></div>"
           f"<p class=muted>{runnable} capabilities run now on this body. Classes come from each capability's own state and health; "
           "see <a href=/mc/command>Command</a> for the full map.</p></section>",
           f"<section class=q><h2>What is it doing?</h2><p>{p['active_missions']} active mission(s) of {len(p['missions'])}. "
           + (_table(["Mission", "State", "Blocker / next", "Your control"], [[_e(m['mission_id']) + "<br><span class=muted>" + _e(m['intended_effect'][:140]) + "</span>",
                                                            _e(m['status']) + (" (paused)" if m['paused'] else ""), _e(m['blocker'] or m['next_observe_at'] or ''),
                                                            _mission_controls(console, m)]
                                                           for m in p["missions"][-6:]]) if p["missions"] else
              "<span class=empty>No mission yet. The Founder's First Mission below is the intended start.</span>") + "</p></section>",
           _question_form(),
           "<section class=q><h2>What valuable work can I command?</h2>" + _first_mission_form(console, form)
           + "<p>Or describe any goal in <a href=/mc/command>Command</a>; GREG proposes a contract you review before anything runs.</p></section>",
           f"<section class=q><h2>What needs my authority?</h2><p>{len(decisions)} decision(s) waiting. "
           + (f"Primary objective <b>{_e(pos.get('active'))}</b> ({_e(pos.get('title'))}); its gate: {_e(pos.get('gate'))}." if pos else "")
           + "</p>" + ("" if decisions else "<p class=empty>No decision is waiting. When GREG needs you, the request and "
                       "its approve, reject or attach buttons appear here.</p>") + "</section>"]
    parts = form if isinstance(form, dict) else {}
    out.append(parts.get("decisions", ""))
    if p["dossiers"]:
        out.append("<section><h2>Founder's First Mission dossiers</h2><ul>" + "".join(
            f"<li><a href='/first-mission/{_e(n)}'>{_e(n)}</a></li>" for n in p["dossiers"]) + "</ul></section>")
    out += [parts.get(k, "") for k in ("gravity", "closures", "deliveries")]
    body_paused = (p["identity"]["pause"] or p["identity"]["background"] in ("PAUSED", "HELD")
                   or p["identity"].get("paused") or p["identity"].get("held"))
    out.append("<section><h2>Pause or resume the whole body</h2><p class=muted>A signed pause holds every mission at its "
               "next step; nothing is lost and resume continues from the ledger.</p>"
               + _button(console, "/body", {"mode": "resume" if body_paused else "pause"},
                         "Resume GREG (signed)" if body_paused else "Pause GREG (signed)") + "</section>")
    out.append(parts.get("stop", ""))
    return "".join(out)


def _question_form() -> str:
    from greg.console import QUESTION_FORM
    return QUESTION_FORM


def _command(console, p, form) -> str:
    rows = [[f"<code>{_e(c['capability_id'])}</code><br><span class=muted>{_e(c['description'][:110])}</span>",
             _cls(c["class"]), _e(c["consequence_class"]), _e(c["why"])] for c in sorted(p["capabilities"], key=lambda c: (c["class"], c["capability_id"]))]
    return ("<section><h2>Ask GREG</h2><form method=post action=/ask><input type=hidden name=csrf value='" + _e(console.csrf) + "'>"
            "<textarea name=text rows=4 maxlength=4000 placeholder='GREG, inspect the project sources and capabilities I have authorized. "
            "Understand my current objectives. Identify the highest-value unfinished opportunity...'></textarea>"
            "<p><button>Propose a mission</button> <span class=muted>Plain words become a contract you review; nothing runs before you sign.</span></p></form></section>"
            "<section><h2>Founder's First Mission</h2>" + _first_mission_form(console, form) + "</section>"
            f"<section><h2>Mission templates GREG can draft without a model</h2><p>{', '.join(f'<code>{_e(t)}</code>' for t in p['templates'])}</p></section>"
            + _tool_servers_section(console, p, form) +
            "<section><h2>Capability map</h2><p class=reality>Derived from each installed capability's attachment state and health on this body; "
            "worker providers checked live.</p>" + _table(["Capability", "Class", "Consequence", "Why"], rows) + "</section>")


def _tool_servers_section(console, p, form) -> str:
    """The MCP servers the founder installed, and on request one server's tools: listing them runs that server
    exactly as a mission would, confined, with no network and nothing writable."""
    servers = p.get("tool_servers") or {}
    q = (form.get("_query") if isinstance(form, dict) else "") or ""
    out = ("<section><h2>Tool servers you installed (MCP)</h2><p class=reality>Found under GREG's read roots: a folder "
           "whose <code>bin</code> holds <code>mcp-server-&lt;name&gt;</code>. A mission may call one of their tools "
           "(<code>mcp.call</code>): the server runs with no network and a read-only view, so nothing it does can "
           "change anything; its own claims are not trusted. A tool that writes or reaches the network runs as "
           "<code>mcp.act</code>, and only after you approve its exact scope: the folders it may write, the hosts it "
           "may reach through the relay, and the credential handles it receives.</p>")
    hosted = [c for c in p.get("credentials") or [] if c.get("kind") in ("OAuth login", "registered token")]
    if hosted:
        out += ("<h3>Hosted servers GREG holds a login or token for</h3><p class=reality>Their tools as each server "
                "listed them when you logged in or registered the token (its claim, not trusted). Every call to one "
                "waits for your approval. Ask in words, naming a page that will show the change: <i>Use the notes "
                "service to add \"ship the wedge\", then check https://…</i></p>"
                + _table(["Server", "Handle", "Tools (as the server listed them)"], [
                    [f"<code>{_e(c['server'])}</code>", f"<code>{_e(c['handle'])}</code> "
                     f"<span class=muted>{_e(c['kind'])}</span>",
                     "; ".join(f"<code>{_e(t['name'])}</code>" + (f": {_e(t['description'][:80])}" if t.get("description")
                                                                  else "") for t in c.get("tools") or []) or "none listed"]
                    for c in hosted]))
    answers = p.get("tool_answers") or []
    if answers:
        out += ("<h3>Latest answers</h3>" + _table(["Server · tool", "Answer (untrusted data)", "Receipt"], [
            [f"<code>{_e(a['server'])}</code> · <code>{_e(a['tool'])}</code>", f"<pre>{_e(a['text'][:600])}</pre>",
             f"<code>{_e(str(a['receipt'])[:23])}</code><br><span class=muted>{_e(a['at'])}</span>"] for a in answers]))
    if not servers:
        return out + ("<p class=empty>None installed. Examples: <code>python3 -m venv &lt;read root&gt;/tools/git &amp;&amp; "
                      "&lt;read root&gt;/tools/git/bin/pip install mcp-server-git</code>, or <code>npm install --prefix "
                      "&lt;read root&gt;/tools/filesystem @modelcontextprotocol/server-filesystem</code> (a server that needs "
                      "launch arguments reads them from <code>greg-mcp.json</code> beside it).</p></section>")
    out += _table(["Server", "Installation", ""], [[f"<code>{_e(n)}</code>", f"<code>{_e(s['root'])}</code>",
                                                   f"<a href='/mc/command?q=tools:{_e(n)}'>List its tools</a>"]
                                                  for n, s in servers.items()])
    name = q[len("tools:"):] if q.startswith("tools:") else ""
    if name in servers:
        from greg.mcp_tools import server_tools
        try:
            tools = server_tools(servers[name], scratch_parent=console.home / "workspace" / "mcp-listing")
        except Exception as exc:
            return out + f"<p class=warn>The {_e(name)} server did not list its tools: {_e(str(exc)[:200])}</p></section>"
        rows = [[f"<code>{_e(t['name'])}</code>", _e((t["description"] or "").strip().splitlines()[0][:140]
                                                     if t["description"] else ""),
                 _e(", ".join((t.get("input_schema") or {}).get("required", [])) or "—"),
                 "claims read-only (not trusted)" if t.get("claims_read_only") else "no read-only claim"]
                for t in tools]
        out += (f"<h3>{_e(name)}: {len(tools)} tools</h3>" + _table(["Tool", "What it says it does", "Needs", "Its claim"], rows)
                + f"<p class=muted>Ask in words, e.g. <i>Use the {_e(name)} server to …</i>, naming what the tool needs.</p>")
    return out + "</section>"


def _mind_view(console, p, form) -> str:
    m = p["mind"]
    rows = [[_e(g["family"]), _e(g["layer"]), _cls(g["status"]), _e(g["baseline"][:80]), f"{_e(g['wins'])}–{_e(g['losses'])}"] for g in m["genomes"]]
    receipts = (p["cognition"] or {}).get("receipts", [])
    return ("<section><h2>Intelligences, admitted by measurement</h2><p class=reality>Held-out evaluation frozen at "
            f"{_e(m.get('frozen'))} (commit {_e(m.get('source_commit'))}). A genome is routed by default only where it beat its "
            "simplest baseline on its native geometry; SUPERSEDED genomes lost to a simpler method and are not routed. "
            "Attaching any of them is your decision.</p><div class=grid>"
            + "".join(f"<div class=stat><b>{v}</b>{_cls(k)}</div>" for k, v in sorted(m.get("counts", {}).items()))
            + "</div>" + _table(["Family", "Layer", "Verdict", "Baseline it had to beat", "Wins–losses vs baseline"], rows)
            + f"<p>Verified Polyintelligence Lift: {_vpl_line(m.get('vpl') or {})}. "
            + _e((m.get("vpl") or {}).get("kept_apart_from", "")) + ".</p></section>"
            f"<section><h2>Checked reasoning on this body</h2><p>{len(receipts)} cognitive receipt(s).</p>"
            + _table(["Problem", "Methods", "Answered"], [[_e(r.get('problem_id')), _e(', '.join(c.get('kind', '') for c in r.get('claims', []))),
                                                           'yes' if r.get('answered') else 'needs evidence'] for r in receipts[-10:]])
            + "<p class=muted>Formal results prove computation and source binding; they do not prove legality, consent, market "
            "acceptance or future success.</p></section>" + _community_section(p.get("community") or []))


def _community_section(channels: list[dict]) -> str:
    """Community evidence, typed and manipulation-resistant: support counts sources, not volume; a suspected campaign
    is capped and named; every minority report is listed. It is evidence for you, never authority."""
    if not channels:
        return ("<section><h2>What the community says</h2><p class=empty>No community items retained. Items handed to "
                "the body's <code>intake/</code> folder appear here as evidence once the body has read them.</p></section>")
    parts = ["<section><h2>What the community says</h2><p class=reality>Evidence, never authority: popularity, votes and "
             "engagement change no priority, mission or permission. One source counts once per claim; identical text "
             "from many sources is flagged as a possible campaign and capped.</p>"]
    for c in channels:
        rows = []
        for kind, k in sorted(c["by_kind"].items()):
            minority = {id(r) for r in k["minority_reports"]}
            rows += [[_e(kind), _e(r["claim"][:200]), _e(r["support_sources"]), _e(r["raw_sources"]),
                      "minority report" if id(r) in minority else "most supported",
                      "<b class=warn>campaign suspected</b>" if r["campaign_suspected"] else ""] for r in k["claims"]]
        parts.append(f"<h3>{_e(c['channel'])}</h3><p>{_e(c['items'])} item(s), {_e(c['distinct_claims'])} distinct "
                     f"claim(s), {_e(len(c['coordination_flags']))} coordination flag(s). {_e(c['classification'])}.</p>"
                     + _table(["Kind", "Claim", "Support (sources)", "Raw sources", "Standing", "Flag"], rows))
    return "".join(parts) + "</section>"


def _body_view(console, p, form) -> str:
    c, pres = p["compute"], p["presence"]
    prov = "".join(f"<li><code>{_e(n)}</code>: {'installed' if ok else 'not installed'}</li>" for n, ok in p["providers"].items())
    return ("<section><h2>Process and persistence</h2>" + _table(["Fact", "Value"], [
        ["Background body", _e(p['identity']['background'])], ["Boots recorded", _e(p['identity']['boots'])],
        ["Presence", _e(pres.get('state'))], ["Availability", _e(pres.get('availability'))],
        ["Ledger events", _e(p['events'])], ["Receipts", _e(p['receipts'])]]) + "</section>"
            "<section><h2>Machine</h2>" + _table(["Fact", "Value"], [
                ["System", _e(f"{c.get('system')} {c.get('machine')}")], ["Cores", _e(c.get('cores'))], ["Load ratio", _e(c.get('load_ratio'))],
                ["Memory", _e(round((c.get('memory_bytes') or 0) / 2**30, 1)) + " GiB"],
                ["Disk free", _e(round((c.get('disk_free_ratio') or 0) * 100)) + " %"]]) + "</section>"
            f"<section><h2>Hands</h2><ul>{prov or '<li class=empty>worker module unavailable</li>'}</ul>"
            "<p class=muted>A worker never judges its own work: GREG collects the change, re-runs acceptance with no network and "
            "appraises it independently. Workers spend only a signed budget.</p></section>")


def _discover_section(console, p, form) -> str:
    from greg.discover import discover
    q = (form.get("_query") if isinstance(form, dict) else "") or ""
    box = ("<section><h2>What outcome do you want?</h2><form method=get action=/mc/organs>"
           f"<input name=q maxlength=200 value='{_e(q)}' placeholder='e.g. sell a product and reconcile the revenue'>"
           " <button>Find what helps</button></form><p class=muted>Ranks GREG's mission paths, capabilities and Foundry "
           "systems by the words they declare (lexical retrieval with a small disclosed synonym map); it finds what the "
           "words name, it does not judge feasibility.</p>")
    if not q.strip():
        return box + "</section>"
    classes = {c["capability_id"]: c["class"] for c in p["capabilities"]}
    rows = []
    for r in discover(q, limit=10):
        state = classes.get(r["id"], "UNKNOWN") if r["kind"] == "capability" else r["state"]
        rows.append([_e(r["kind"]), f"<code>{_e(r['id'])}</code><br><span class=muted>{_e(r['title'])}</span>",
                     _cls(state) if r["kind"] != "mission path" else _e(state),
                     _e(r.get("gap") or r["how"])[:300], _e(", ".join(r["matched"]))])
    return box + _table(["Kind", "What", "State here", "How to use it / gap", "Matched"], rows) + "</section>"


def _organs(console, p, form) -> str:
    f = p["foundry"]
    rows = [[_e(s["id"]), _e(s["name"]), _cls(s["state"]), f"<code>{_e(s['module'] or '—')}</code>"
             + (f"<br><span class=muted>alternates: {_e(', '.join(s['alternates']))}</span>" if s["alternates"] else ""),
             _e(s["gap"] or s["interface"])] for s in f["systems"]]
    organs = [x.name for x in sorted((KERNEL_ROOT / "organs").glob("*.manifest.yaml"))] if (KERNEL_ROOT / "organs").is_dir() else []
    return (_discover_section(console, p, form) + "<section><h2>Foundry: the 55-system capability factory</h2><div class=grid>"
            + "".join(f"<div class=stat><b>{v}</b>{_cls(k)}</div>" for k, v in sorted(f["counts"].items()))
            + f"</div><p class=reality>{_e(f['note'])}</p>" + _table(["#", "System", "State", "Module", "Gap or interface"], rows) + "</section>"
            f"<section><h2>Organ manifests</h2><p>{', '.join(f'<code>{_e(o)}</code>' for o in organs) or '<span class=empty>none</span>'}</p>"
            "<p class=muted>Organs own domain capability, never authority: every consequence crosses the Kernel's one gate.</p></section>")


def _goals(console, p, form) -> str:
    pos = p["position"] or {}
    return ("<section><h2>Infinite Goal Chase</h2>" + _table(["", ""], [
        ["Achieved", _e(", ".join(pos.get("achieved", [])) or "none yet")],
        ["Primary objective", f"<b>{_e(pos.get('active'))}</b> {_e(pos.get('title'))}"],
        ["Its gate", _e(pos.get("gate"))], ["Next node", _e(pos.get("next"))],
        ["Measurement", f"<pre>{_e(json.dumps(pos.get('measurement'), indent=1, default=str))}</pre>"]])
            + "<p class=muted>Exactly one node is operationally primary: the first whose exit evidence does not hold on this ledger.</p></section>"
            f"<section><h2>Persistent goals</h2>{_table(['Goal'], [[_e(json.dumps(g, default=str)[:300])] for g in p['goals']])}</section>"
            "<section><h2>Blocked goals</h2>" + (_table(
                ["Mission", "Blocker", "Why", "Reconsidered when", "Evidence needed", "Authority needed", "Next move"],
                [[_e(b["mission_id"]), _cls(b["kind"]) + " " + _e(b["blocker"])]
                 + [_e(b[k]) for k in ("why", "reconsider_when", "required_evidence", "required_authority", "next_move")]
                 for b in p["blockers"]]) if isinstance(p["blockers"], list) else
                f"<p class=warn>{_e(p['blockers']['unavailable'])}: {_e(p['blockers']['error'])}</p>") + "</section>")


def _ventures(console, p, form) -> str:
    rows = [[_e(b["mission_id"]), _cls("FIXTURE"), _e(f"{(b.get('totals') or {}).get('revenue', '—')} cents"),
             "balanced" if b.get("equation_holds") and not b.get("error") else _e(b.get("error", "does not balance")),
             "no"] for b in p["rehearsals"]]
    rehearsal = ("<section><h2>Commerce rehearsal (FIXTURE)</h2><p>Take your latest First Mission dossier through GREG's "
                 "governed company loop: offer, a fixture buyer's signed order, delivery, signed acceptance, books reconciled "
                 "to the cent. Every check is re-observed by the appraisal. The buyer is a published fixture key and no "
                 "payment rail is called.</p>"
                 + (_button(console, "/venture-rehearsal", {}, "Prepare the commerce rehearsal", cls="") if p["dossiers"] else
                    "<p class=empty>Run the Founder's First Mission first; the rehearsal sells its dossier.</p>")
                 + _table(["Rehearsal", "Mode", "Revenue booked", "Books", "Money moved"], rows) + "</section>")
    return rehearsal + ("<section><h2>Ventures</h2>" + (_table(["Delivered memo"], [[_e(v)] for v in p["ventures"]]) if p["ventures"] else
            "<p class=empty>No venture memo has been delivered on this body. A <code>venture-assessment</code> mission runs RailScout "
            "and WealthMachine on one signal and delivers a memo; nothing is sent, bought or contacted.</p>")
            + ("<h3>What changed when new evidence arrived</h3>" + _table(
                ["When", "Question", "What changed", "Memo"],
                [[_e(c["at"]), _e(c["question"]), _e(c["summary"]), _e(c["memo"])] for c in p["venture_changes"]])
               if p["venture_changes"] else "")
            + "<p class=reality>Revenue, customers and business validation stay hypotheses until external evidence exists. "
            "The Foundry's company loop (#49) runs end to end only in the sandbox with fixtures.</p></section>")


def _tier_line(tier: dict, v: dict) -> str:
    if not tier:
        return "unknown"
    if tier.get("rehearsal_body"):            # attested or not, no attestation on this body counts, so none is advised
        signed = (" Its throwaway key signed FOUNDER_TIER; that does not count." if tier.get("enrolled_key_attested")
                  else "")
        return (f"<b class=warn>rehearsal body</b>: {_e(tier.get('consequence', ''))}.{signed} "
                f"<b>{_e(v.get('founder_tier_count', 0))}</b> closure(s) at the founder tier. "
                f"The tier is reached on another body: <code>{_e(tier.get('how', ''))}</code>")
    if tier.get("enrolled_key_attested"):
        since = ", ".join(a.get("issued_at") or "?" for a in tier.get("attested", []))
        return (f"attested since {_e(since)}; <b>{_e(v.get('founder_tier_count', 0))}</b> closure(s) at the founder tier"
                f" — {_e(tier.get('basis', ''))}")
    return (f"<b class=warn>not attested</b>: {_e(tier.get('consequence', ''))}. Run <code>{_e(tier.get('how', ''))}</code>"
            f" — {_e(tier.get('basis', ''))}")


def _proof(console, p, form) -> str:
    v = p["vepmc"] or {}
    a = p["anchor"] or {}
    return ("<section><h2>Proof</h2>" + _table(["", ""], [
        ["Ledger chain", "verified" if p["identity"]["chain_verified"] else "<b class=warn>FAILED</b>"],
        ["External anchors (RFC 3161)", _e(f"{a.get('verified', 0)} verified of {a.get('anchors', 0)}; configured: {a.get('configured')}")],
        ["VEPMC (structural candidates)", f"<b>{_e(v.get('VEPMC', 0))}</b> — {_e(v.get('external_confirmation_required', ''))}"],
        ["Founder tier", _tier_line(p.get("founder_tier") or {}, v)],
        ["VPL (the Mind; never added to VEPMC)", _vpl_line((p.get("mind") or {}).get("vpl") or {})],
        ["Sandbox whole-machine closures (engineering diagnostic; never VEPMC)",
         _e(f"{(p.get('sandbox_integration') or {}).get('SANDBOX_WHOLE_MACHINE_CLOSURES', 0)} — "
            f"{(p.get('sandbox_integration') or {}).get('tier', '')}")]])
            + "</section><section><h2>Independent appraisals</h2>"
            + _table(["Mission", "Verdict", "Closure", "Why it was not appraised", "At"],
                     [[_e(x["mission_id"]), _cls(x["verdict"]), _e(x.get("closure", "")),
                       _e(x.get("why", "") + (". Fresh appraisal: " + x["fresh_appraisal"] if x.get("fresh_appraisal") else "")),
                       _e(x["at"])]
                      for x in p["appraisals"][::-1]])
            + "</section>" + _traces_section(p.get("traces") or {}) + _resilience_section(p["resilience"])
            + "<section><h2>Quarantine</h2>"
            + _table(["Capability", "Why"], [[_e(q.get("capability_id")), _e(q.get("reason") or q.get("why") or "")] for q in p["quarantined"]])
            + "</section>")


def _vpl_line(m: dict) -> str:
    stale = m.get("stale_lifts") or []
    return (f"<b>{_e(m.get('VPL', 0))}</b> held-out famil{'y' if m.get('VPL') == 1 else 'ies'} "
            f"({_e(', '.join(m.get('families') or []) or 'none')}) — {_e(m.get('measures', ''))}"
            + (f"; not counted, stale since the code changed: {_e(', '.join(str(x['family']) for x in stale))}" if stale else ""))


def _traces_section(traces: dict) -> str:
    """Each mission's trace, drawn from retained events only (Foundry #44 correlation)."""
    if not traces:
        return "<section><h2>Mission traces</h2><p class=empty>No mission events retained yet.</p></section>"
    parts = ["<section><h2>Mission traces</h2><p class=reality>Every row is a retained ledger event: actions, "
             "observations, organ exchanges, capability formation, decisions and appraisals, in time order.</p>"]
    for mid, spans in sorted(traces.items()):
        rows = [[_e(s.get("at", "")[:19]), _e(s["kind"]), _e(s.get("capability") or s.get("request_id") or ""),
                 _cls(s["verdict"]) if s.get("verdict") else _e(s.get("status") or s.get("answer") or s.get("reason") or ""),
                 _e(s["event_id"][:16])] for s in spans]
        parts.append(f"<h3 id='trace-{_e(mid)}'>{_e(mid)}</h3>" + _table(["At", "Kind", "Capability / request",
                                                                           "Status / verdict", "Event"], rows))
    return "".join(parts) + "</section>"


def _resilience_section(r: dict) -> str:
    if r.get("error"):
        return f"<section><h2>Recovery and learning</h2><p class=warn>Projection failed: {_e(r['error'])}</p></section>"
    e = r.get("episodes", {})
    def rate(x):
        return "—" if x is None else f"{x:.0%}"
    verdicts = [[_e(cap), _cls(v.get("verdict", "")), _e(v.get("failures")), rate(v.get("completion_before")),
                 rate(v.get("completion_after")), "yes" if v.get("learning_artifact_after_failure") else "no"]
                for cap, v in sorted((r.get("after_failure") or {}).items())]
    median = e.get("median_recovery_seconds")
    unaided = e.get("recovered_without_founder")
    return ("<section><h2>Recovery and learning</h2>" + _table(["", ""], [
        ["Failures / recovered / open", _e(f"{e.get('failures', 0)} / {e.get('recovered', 0)} / {e.get('open', 0)}")],
        ["Median recovery", "—" if median is None else f"{median:.1f} s"],
        ["Recovered without you", rate(unaided)],
        ["Warnings", _e("; ".join(r.get("warnings") or []) or "none")]])
            + "<p class=reality>" + _e(r.get("rule", "")) + "</p>"
            + _table(["Capability", "After-failure verdict", "Failures", "Completion before", "Completion after",
                      "Learning recorded"], verdicts) + "</section>")


def _authority(console, p, form) -> str:
    rows = [[_e(m["mission_id"]), _e(", ".join(m["cone"]["capabilities"])[:200]), _e(m["cone"]["ceiling"]), f"${_e(m['cone']['budget_usd'])}",
             _e(m["cone"]["horizon"])] for m in p["missions"]]
    return ("<section><h2>Who may act, within what envelope</h2>" + _table(["", ""], [
        ["Founder keys enrolled", _e(p["identity"]["founder_keys"])], ["Delegated devices", _e(len(p["devices"]))],
        ["Read roots", _e(", ".join(p["read_roots"]))], ["Pause file", _e(p["identity"]["pause"])], ["Stop file", _e(p["identity"]["stop"])]])
            + "<h2>Mission envelopes</h2>" + _table(["Mission", "May use without asking", "Ceiling", "Budget", "Expires"], rows)
            + "<h2>Credentials GREG holds</h2><p class=reality>From this body's secret broker, by name only; values never "
            "leave it. A credential is used only inside an approved call that names it.</p>"
            + (_table(["Handle", "Kind", "Server", "Renews at", "Expires", "To revoke"], [
                [f"<code>{_e(c['handle'])}</code>", _e(c["kind"]), _e(c.get("server") or "—"), _e(c.get("renews_at") or "—"),
                 _e(_when(c.get("expires_at"))), f"<code>greg secret remove {_e(c['handle'])}</code>"
                 + (" and remove GREG's access at the service" if c["kind"] == "OAuth login" else
                    " and revoke the token at the service" if c["kind"] == "registered token" else "")]
                for c in p.get("credentials", [])]) if p.get("credentials") else "<p class=empty>None.</p>")
            + ("<h2>Model keys a vendor refused</h2><p class=warn>GREG stopped using each of these routes when the vendor "
               "refused its key, and will not try it again until a new key is stored.</p>"
               + _table(["Route", "Refused at", "What to do"], [
                   [f"<code>{_e(k['route'])}</code>", _e(k["refused_at"]),
                    "A new key is stored; GREG tries it next." if k["replaced"] else
                    f"Store a new key: <code>greg secret set {_e(k['handle'] or 'the route key')}</code>"]
                   for k in p["refused_keys"]]) if p.get("refused_keys") else "")
            + "<h2>Money, kept in separate columns</h2><p class=reality>Booked spend comes from recorded actions. "
            "Provider-measured is what a provider reported. Unknown is booked at the signed cap, never assumed lower. "
            "FIXTURE amounts are rehearsal books and moved no money.</p>"
            + _table(["Mission", "Budget", "Booked", "Provider-measured", "Unknown (booked at cap)", "FIXTURE (no money moved)"],
                     [[_e(c["mission_id"]), f"${c['budget_usd']:.2f}", f"${c['booked_usd']:.2f}", f"${c['measured_usd']:.2f}",
                       f"${c['unknown_at_cap_usd']:.2f}", f"{c['fixture_cents']} cents" if c["fixture_cents"] else "—"]
                      for c in p["costs"]])
            + "<p class=muted>Intelligence never creates authority. A recommendation becomes an action only through a signed mission or "
            "decision, and only inside its envelope.</p></section>" + (form.get("stop", "") if isinstance(form, dict) else ""))


def _when(epoch) -> str:
    if not epoch:
        return "—"
    from datetime import datetime, timezone
    return datetime.fromtimestamp(float(epoch), timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _night(console, p, form) -> str:
    m = p["morning"]
    return ("<section><h2>Night Shift / Morning Tribunal</h2>" + _table(["Question", "Answer from the ledger"], [
        [_e(k.split("_", 1)[1].replace("_", " ")), f"<pre>{_e(json.dumps(v, indent=1, default=str)[:1500])}</pre>"] for k, v in m.items()]) + "</section>")


def _founder_mode(console, p, form) -> str:
    """Directive section 26: founder mode exposes capabilities by readiness with typed blockers, and beside them the
    models, compute, security, evidence, decisions required, authority and system health this body records. Every
    value is a projection; a rung is evidence, never a permission."""
    from greg.capabilities import READINESS
    r = p["readiness"]
    caps = [c for c in p["capabilities"] if c.get("readiness")]
    order = {k: i for i, k in enumerate(READINESS)}
    live = {row["capability_id"]: row["grant_live_in"] for row in r.get("rows", [])}
    rows = [[f"<code>{_e(c['capability_id'])}</code>", _cls(c["readiness"]),
             _e(", ".join(live.get(c["capability_id"]) or []) or "none"),
             _e((c.get("readiness_blocker") or {}).get("kind") or "none: VERIFIED on evidence"),
             _e((c.get("readiness_blocker") or {}).get("who_acts") or ""),
             _e(((c.get("readiness_blocker") or {}).get("why") or "")[:200]),
             _e((c.get("readiness_blocker") or {}).get("next_move") or ""), _e(c["contract"]["health"][:120])]
            for c in sorted(caps, key=lambda c: (-order[c["readiness"]], c["capability_id"]))]
    ident, comp, mind = p["identity"], p["compute"] or {}, p["mind"]
    blockers = p["blockers"] if isinstance(p["blockers"], list) else []
    facts = [
        ["Models", _e(f"{sum(mind.get('counts', {}).values())} intelligence genome(s) measured; "
                      f"{len((p['cognition'] or {}).get('receipts', []))} cognitive receipt(s) on this body; "
                      f"{len(p.get('refused_keys') or [])} model key(s) refused by a vendor")],
        ["Compute", _e(f"{comp.get('system')} {comp.get('machine')}, {comp.get('cores')} cores, load ratio "
                       f"{comp.get('load_ratio')}")],
        ["Security", _e(f"ledger chain {'verified' if ident['chain_verified'] else 'FAILED'}; "
                        f"{ident['founder_keys']} founder key(s); {len(p['devices'])} delegated device(s); "
                        f"{len(p['quarantined'])} quarantined capability record(s)")],
        ["Evidence", _e(f"{p['events']} retained event(s); {p['receipts']} Gate receipt(s); "
                        f"{len(p['appraisals'])} appraisal(s)")],
        ["Decisions required", _e(f"{len(p['decisions'])} waiting; {len(blockers)} typed mission blocker(s)")],
        ["Authority", _e(f"{len(p['missions'])} signed mission envelope(s); {len(p.get('credentials') or [])} "
                         "credential handle(s), names only")],
        ["System health", _e(f"body {ident['background']}; stop file {'present' if ident['stop'] else 'absent'}; "
                             f"{'paused' if ident['pause'] or ident['paused'] else 'not paused'}"
                             + (f"; held: {ident['held']}" if ident.get("held") else ""))],
    ]
    return ("<section><h2>Capabilities by readiness</h2><p class=reality>Each rung is computed from retained evidence on "
            "this body, cumulatively: " + "; ".join(f"<b>{_e(k)}</b>: {_e(v)}" for k, v in r["rules"].items())
            + ". A rung never grants anything. GRANTED records that a signed light cone named the capability; the Live grant "
            "column lists only missions whose cone is unexpired and not abandoned or superseded.</p><div class=grid>"
            + "".join(f"<div class=stat><b>{r['at_least'][k]}</b>at least {_cls(k)}</div>" for k in READINESS)
            + f"</div><p>Success here is <b>{r['success']}</b> capabilities {_e(r['success_rung'])}: {_e(r['rule'])}.</p>"
            + _table(["Capability", "Readiness", "Live grant in", "Blocker", "Who acts", "Why", "Next move", "Health"], rows) + "</section>"
            "<section><h2>The rest of founder mode</h2>" + _table(["", ""], facts)
            + "<p class=muted>Goals and work: <a href=/mc/goals>Goal Chase</a>; typed mission blockers: Goal Chase; "
            "accounts and permissions: <a href=/mc/authority>Authority</a>; evidence: <a href=/mc/proof>Proof &amp; "
            "Memory</a>.</p></section>")
