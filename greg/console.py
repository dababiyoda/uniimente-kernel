"""GREG console: the one founder-facing interface, on this computer.

    python -m greg console --key ~/.greg-founder.pem        (prints a private link on 127.0.0.1:8766; the phone channel keeps 8765)

Alfonso says what he wants in plain words, reviews what GREG proposes and exactly
what signing it would let GREG do, signs, and closes the window. The body keeps
working under its supervisor. The console is not the body and not a second Kernel:

* it reads retained history only through the read-only observer (never the writer);
* its only write is a founder-signed command file dropped into the body inbox;
* the founder key is decrypted once at start and held in this process's memory only;
  without a key the console is read-only;
* it binds to 127.0.0.1 and refuses any other Host header (DNS rebinding);
* private reads and every POST require the owner's private session, established once from the
  single-use link ``greg console`` prints, in addition to the per-process CSRF token and same-origin
  POSTs. Loopback reachability alone never authorizes use of the unlocked founder key: any local
  process (a worker keeps host networking for its provider) can reach 127.0.0.1. Extracted from #157;
  the session cookie is scoped to a random path because cookies are not port-scoped;
* it caps request sizes. Owned public pages (/owned) stay readable without the session.

Mechanism lineage: #112 egregore/local_console.py (loopback page, Host check, CSRF,
head-bound review), now driving the canonical #113 body with real Ed25519 signatures
instead of synthetic development authority. That module left the active tree on 2026-09-30
(directive section 76; last in commit 6e0533f).
"""
from __future__ import annotations

from datetime import datetime, timezone
import html
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import threading
import time
from urllib.parse import parse_qs, quote, urlsplit

from cryptography.exceptions import InvalidSignature

from greg import asks, metrics, planner
from greg.body import Layout, morning_projection, observe, send_signed, status

MAX_BODY = 16 * 1024
OWNER_COOKIE = "greg_console_owner"
PRIVATE = b"private owner session required; open the link printed by greg console"
STYLE = """
:root{--bg:#f5f6f4;--fg:#18242b;--muted:#5d6b73;--card:#fff;--line:#d5dcd9;--accent:#1f5f8b;--warn:#9a3b12;--ok:#2f6b3a}
@media (prefers-color-scheme:dark){:root{--bg:#121719;--fg:#e4e9eb;--muted:#9aa7ad;--card:#1b2226;--line:#2d383d;
--accent:#7ab7e0;--warn:#f0a07a;--ok:#8fd19e}}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,-apple-system,sans-serif;background:var(--bg);color:var(--fg)}
main{max-width:1000px;margin:0 auto;padding:16px;overflow-wrap:anywhere}h1{font-size:22px;margin:4px 0 12px}h2{font-size:17px;margin:0 0 8px}
section{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px;margin:12px 0}
.muted{color:var(--muted)}.warn{color:var(--warn)}.ok{color:var(--ok)}table{border-collapse:collapse;width:100%}
td,th{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
textarea,input{width:100%;font:inherit;padding:8px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--fg)}
button{font:inherit;padding:7px 12px;border-radius:6px;border:1px solid var(--accent);background:var(--accent);color:#fff;cursor:pointer}
button.secondary{background:transparent;color:var(--accent)}button.danger{border-color:var(--warn);background:var(--warn)}
button[disabled]{opacity:.45;cursor:not-allowed}form.inline{display:inline}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px}
.pill{display:inline-block;padding:1px 8px;border-radius:99px;border:1px solid var(--line);font-size:13px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px}.stat b{display:block;font-size:20px}
.brief{white-space:pre-wrap;unicode-bidi:isolate;border-left:3px solid var(--line);padding:2px 0 2px 12px;margin:10px 0;font-size:16px}
.choices{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:14px;align-items:start}
.choices form{display:grid;gap:6px}.choices button{min-height:44px;width:100%}.choices label{display:block}
summary{cursor:pointer;padding:6px 0}.scroll{overflow-x:auto}.scroll table{min-width:620px}.lines{white-space:pre-wrap}
@media (max-width:600px){td,th{padding:4px}main{padding:10px}textarea,input,button{font-size:16px}}
"""


def _e(value) -> str:
    return html.escape(str(value), quote=True)


class Console:
    """State held by one console process: the unlocked key, CSRF token, pending proposals."""

    def __init__(self, home: str | Path, *, key=None, transport=None, planner_context=None,
                 transport_factory=None):
        self.home = Path(home).expanduser().resolve()
        self.layout = Layout(self.home)
        self.key = key
        self.transport = self._held(transport)
        self.transport_factory = transport_factory
        self._route_revision = None
        self.csrf = secrets.token_urlsafe(32)
        # Interface authentication only: commands still carry the founder's Ed25519 signature and pass the
        # body and Gate. None of these values reaches argv, the environment, body events or a public page.
        self._bootstrap = secrets.token_urlsafe(32)
        self._session = secrets.token_urlsafe(32)
        self.owner_path = "/owner/" + secrets.token_urlsafe(24) + "/"
        self.proposals: dict[str, dict] = {}
        self.lock = threading.Lock()
        self.planner_context = planner_context
        self.flash: list[str] = []
        self.grades_sent: dict[str, dict] = {}      # file name -> the grade signed here

    def owner_url(self, port: int) -> str:
        """The private, single-use link for the local owner who started this console."""
        return f"http://127.0.0.1:{port}{self.owner_path}?access={self._bootstrap}"

    def bootstrap(self, token: str) -> bool:
        with self.lock:
            if self._bootstrap is None or not secrets.compare_digest(token.encode(), self._bootstrap.encode()):
                return False
            self._bootstrap = None
            return True

    # -- reading ----------------------------------------------------------------------
    def snapshot(self) -> dict:
        state = status(self.home)
        with observe(self.home, actor="spiffe://uniimente.internal/greg/console") as journal:
            from greg.missions import MissionBook
            book = MissionBook(journal)
            missions = [{"mission_id": mid, "status": m.status, "paused": m.paused, "blocker": m.blocker,
                         "next_observe_at": m.next_observe_at, "actions_done": m.actions_done,
                         "intended_effect": m.spec["intended_effect"], "closure": m.spec["closure"]["kind"]}
                        for mid, m in sorted(book.missions.items())]
            from greg.presentation import cognitive_summaries
            cognitive = cognitive_summaries(journal)
            vepmc = metrics.vepmc(journal)
            recent = [{"type": e.type[len("greg."):], "at": e.occurred_at,
                       "mission_id": e.payload.get("mission_id"), "summary": _summary(e)}
                      for e in journal.replay()[-25:]][::-1]
        deliveries = []
        folder = self.deliver_root() / "briefs"
        if folder.is_dir():
            deliveries = [p.name for p in sorted(folder.glob("*.md"), key=lambda p: p.stat().st_mtime,
                                                   reverse=True)[:10]]
        return {"status": state, "missions": missions, "vepmc": vepmc, "recent": recent, "deliveries": deliveries, "cognitive": cognitive}

    def deliver_root(self) -> Path:
        config = self.layout.read_config()
        return Path(config.get("deliver_root") or self.home / "deliveries")

    def context(self) -> planner.PlannerContext:
        if self.planner_context is not None:
            return self.planner_context
        config = self.layout.read_config()
        return planner.PlannerContext(read_roots=tuple(Path(r) for r in config["read_roots"]),
                                      capabilities=status(self.home)["capabilities"],
                                      workspace=self.layout.workspace, hosted=self._hosted(),
                                      procedures=self._procedures())

    def _procedures(self) -> dict:
        """The procedures the founder ratified whose evidence still stands (greg/sop.py runnable): the founder's
        words that fit one are drafted from it, with no model call. Read only; a ratification grants nothing."""
        from greg import sop
        with observe(self.home, actor="spiffe://uniimente.internal/greg/console-sop-reader") as journal:
            return {pid: r["record"] for pid, r in sop.runnable(journal).items() if r["withheld"] is None}

    def _hosted(self) -> dict:
        """The hosted MCP servers GREG holds a login or token for, as the founder's words may name them: public
        fields only (server, tools as listed, renewal host); no value leaves the secret broker."""
        from greg import mcp_login
        from greg.capabilities import SecretBroker
        broker = SecretBroker(self.layout.secrets)
        out = {}
        for handle in broker.names():
            login = mcp_login.record(broker, handle) if handle.startswith("mcp:") else None
            if login:
                out[handle[len("mcp:"):]] = {**mcp_login.public(login), "handle": handle}
        return out

    # -- acting (signed files only) -----------------------------------------------------
    def sign(self, kind: str, body: dict) -> Path:
        if self.key is None:
            raise PermissionError("this console has no founder key; restart it with --key to sign")
        return send_signed(self.home, self.key, kind, body)

    @staticmethod
    def _held(transport):
        """A key a vendor refuses while drafting here is not offered to that vendor again in this console."""
        if transport is not None and hasattr(transport, "routes"):
            from greg import model_keys
            model_keys.hold(transport)
        return transport

    def _keys_stamp(self):
        try:
            stat = self.layout.secrets.stat()
        except OSError:
            return None
        return stat.st_mtime_ns, stat.st_size

    def _refresh_transport(self):
        """A signed detach also invalidates drafts in an already open console; a newly stored key is picked up."""
        if self.transport_factory is None:
            return
        with observe(self.home, actor="spiffe://uniimente.internal/greg/console-model-reader") as journal:
            from greg.models import effective_route_config
            events = journal.replay("model.configured")
            revision = (events[-1].event_id if events else None, self._keys_stamp())
            if revision == self._route_revision:
                return
            base = self.layout.read_config().get("models")
            selected = effective_route_config(base, journal)
        replacement = self._held(self.transport_factory(selected))
        with self.lock:
            self.transport = replacement
            self.proposals.clear()
            self._route_revision = revision

    def _unrefused(self):
        """The drafting router without a route whose current key its vendor refused (the body's record says so)."""
        transport = self.transport
        if transport is None or not hasattr(transport, "routes"):
            return transport, []
        from greg import model_keys
        with observe(self.home, actor="spiffe://uniimente.internal/greg/console-model-reader") as journal:
            routed = [e.payload for e in journal.replay("model.route")]
            model_keys.bench_refused(transport, routed)
            if hasattr(transport, "qualified"):   # a route the body already qualified is not probed again here
                transport.qualified.update(p["qualification"] for p in routed
                                           if p.get("outcome") == "qualified" and p.get("qualification"))
        if transport.routes:
            return transport, []
        return None, [name for name in transport.health]

    def ask(self, text: str) -> str:
        self._refresh_transport()
        revision = self._route_revision
        transport, refused = self._unrefused()
        proposal = planner.propose(text, self.context(), transport=transport)
        if refused and proposal.get("status") == "NO_ROUTE":
            proposal["why"] = ("the vendor refused the stored key for " + ", ".join(refused) + "; store a new one "
                               "(greg secret set <handle>; Mission Control's Authority view names the handle)")
        self._refresh_transport()
        if self._route_revision != revision:
            proposal = {"status": "FAILED", "why": "model route changed during drafting; ask again"}
        pid = secrets.token_urlsafe(9)
        with self.lock:
            self.proposals[pid] = {"text": text, "proposal": proposal, "at": time.time()}
            for old in sorted(self.proposals, key=lambda k: self.proposals[k]["at"])[:-20]:
                self.proposals.pop(old)
        return pid

    def first_mission(self, effort_budget: str) -> str:
        """Draft the Founder's First Mission for review; nothing runs until it is signed."""
        try:
            effort = int(effort_budget)
        except (TypeError, ValueError):
            raise ValueError("the effort budget is a whole number from 1 to 200") from None
        text = (f"Run the Founder's First Mission with effort budget {effort}: understand where I am trying to go, "
                "find the highest-value unfinished work you can advance now, compare the ways to do it, produce "
                "something useful, verify it and tell me what is next.")
        proposal = planner._first_mission_route(text, self.context()) if 1 <= effort <= 200 else {
            "status": "NEEDS_INPUT", "origin": "template:first-mission",
            "questions": ["An effort budget is a whole number of units from 1 to 200."]}
        pid = secrets.token_urlsafe(9)
        with self.lock:
            self.proposals[pid] = {"text": text, "proposal": proposal, "at": time.time()}
        return pid

    def venture_rehearsal(self) -> str:
        """Draft the FIXTURE commerce rehearsal of the latest First Mission dossier, for review before signing."""
        from greg.venture_rehearsal import latest_canon, venture_rehearsal
        canon, source = latest_canon(self.deliver_root())
        text = f"[FIXTURE] Rehearse selling and delivering my latest First Mission dossier ({Path(source).name})."
        proposal = {"status": "PROPOSED", "origin": "template:venture-rehearsal", "spec": venture_rehearsal(canon=canon),
                    "notes": ["FIXTURE: the buyer is a published test key and the consideration is a fixture amount; "
                              "no payment rail is called and nothing is published",
                              "every step runs through the Foundry bridge inside this mission's workspace",
                              "the appraisal re-observes the company, the delivery, the acceptance and the books"]}
        pid = secrets.token_urlsafe(9)
        with self.lock:
            self.proposals[pid] = {"text": text, "proposal": proposal, "at": time.time()}
        return pid

    def attach(self, request_id: str, capability_id: str) -> Path:
        """Sign CAPABILITY_ATTACH only for a verified candidate an open capability ask names, or one a
        blocked mission is still waiting on after its ask was answered (``status()["attach_waiting"]``)."""
        st = status(self.home)
        open_asks = {r["request_id"]: r for r in st["decisions_required"]}
        waiting = {w["capability_id"] for w in st.get("attach_waiting", [])}
        if capability_id not in {c["capability_id"] for c in _attachable(open_asks.get(request_id, {}))} | waiting:
            raise ValueError("that capability is not a verified candidate of an open capability ask")
        return self.sign("CAPABILITY_ATTACH", {"capability_id": capability_id})

    def sign_proposal(self, pid: str) -> Path:
        self._refresh_transport()
        with self.lock:
            entry = self.proposals.get(pid)
        if entry is None or entry["proposal"].get("status") != "PROPOSED":
            raise ValueError("unknown or unsignable proposal")
        path = self.sign("MISSION", entry["proposal"]["spec"])
        with self.lock:
            self.proposals.pop(pid, None)
        return path


def _summary(event) -> str:
    p = event.payload
    for key in ("state", "status", "verdict", "kind", "reason", "why_now", "check_id"):
        if key in p and isinstance(p[key], (str, int, float, bool)):
            return f"{key}={p[key]}"
    return ""


# -- rendering ------------------------------------------------------------------------------

def _page(title: str, body: str, *, refresh: bool = False) -> bytes:
    meta = '<meta http-equiv="refresh" content="15">' if refresh else ""
    return ("<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,"
            f"initial-scale=1'>{meta}<title>{_e(title)}</title><style>{STYLE}</style><main>{body}</main></html>"
            ).encode()


def _number(v) -> str:
    """JavaScript's String(n) for the double JSON.parse makes of ``v``, so the phone prints the same text."""
    from decimal import Decimal
    try:
        f = float(v)
    except OverflowError:                  # an integer past the largest double: JSON.parse makes it an infinity
        return "Infinity" if v > 0 else "-Infinity"
    if f != f or f in (float("inf"), float("-inf")):
        return "NaN" if f != f else "Infinity" if f > 0 else "-Infinity"
    if f == 0:
        return "0"
    _, digits, exponent = Decimal(repr(abs(f))).normalize().as_tuple()   # repr: the shortest round-trip digits
    s, k = "".join(map(str, digits)), len(digits)
    n = exponent + k                       # abs(f) = 0.s * 10**n (ECMA-262 Number::toString)
    if k <= n <= 21:
        text = s + "0" * (n - k)
    elif 0 < n <= 21:
        text = s[:n] + "." + s[n:]
    elif -6 < n <= 0:
        text = "0." + "0" * -n + s
    else:
        text = s[0] + ("." + s[1:] if k > 1 else "") + "e" + ("+" if n > 0 else "-") + str(abs(n - 1))
    return ("-" if f < 0 else "") + text


def _shown(v) -> str:
    """One ask value as every answer surface prints it; greg/phone/core.js shownValue prints the same text."""
    if isinstance(v, str):
        return v
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return _number(v)
    if isinstance(v, (list, tuple)):
        return ", ".join(_shown(x) for x in v)
    if isinstance(v, dict):
        return "{" + ", ".join(f"{k}: {_shown(v[k])}" for k in sorted(v, key=str)) + "}"
    return str(v)


COVERS = "Approving covers this exact scope: "


def approval_covers(r: dict) -> str:
    """What approving one APPROVAL covers: the scope its digest binds (greg/authority.py scope_digest: mission,
    capability, params, target, consequence class, cost, and a paid scope's spend state). Display only: the answer
    binds the digest, never this text. greg/phone/core.js askTerms prints the same sentence."""
    cost = (r.get("authority_requested") or {}).get("cost_usd")
    p = r.get("bound_params")
    parts = ([f"mission {r['mission_id']}"] if r.get("mission_id") else []) + \
        ["the capability, target, consequence class and cost above"]
    if isinstance(cost, (int, float)) and not isinstance(cost, bool) and cost > 0:
        parts.append("the mission's spend and budget when it was asked (one paid approval funds one run)")
    if isinstance(p, dict) and isinstance(p.get("json"), str):
        whole = p.get("length") == len(p["json"])
        size = _shown(p.get("length")) if whole else f"the first {len(p['json'])} of {_shown(p.get('length'))}"
        parts.append(f"params {p['json']}{'' if whole else '…'} ({size} characters of canonical JSON, "
                     f"{_shown(p.get('sha256'))})")
    else:
        parts.append("params: not recorded with this ask")
    return COVERS + "; ".join(parts) + "." + asked_for(r)


def is_compensation(r: dict) -> bool:
    """Whether an APPROVAL's approve runs the compensation signed with its action (greg/missions.py
    ``compensation``). Display only: nothing that decides authority reads it, and the answer binds the scope digest.
    An ask recorded before the marker existed carries none, and ``_request`` never rewrites a recorded ask, so one
    still open after an upgrade is read from its own record: only the two compensation APPROVAL sites write a
    ``why_now`` that starts "compensation of <its action>:" with ``evidence.original_receipt``."""
    if r.get("compensation") is True:
        return True
    if "compensation" in r or r.get("kind") != "APPROVAL" or not r.get("action_id"):
        return False
    evidence = r.get("evidence")
    return (str(r.get("why_now") or "").startswith(f"compensation of {r['action_id']}:")
            and isinstance(evidence, dict) and "original_receipt" in evidence)


def asked_for(r: dict) -> str:
    """The action an APPROVAL was asked for. A compensation ask's approve runs the compensation signed with that
    action, never the action again (greg/missions.py ``compensation``), so it says so."""
    if not r.get("action_id"):
        return ""
    return (f" Asked to compensate action {r['action_id']}." if is_compensation(r)
            else f" Asked for action {r['action_id']}.")


def _ask_details(r: dict) -> str:
    """Section 60 on the page: what each option costs and does, how sure GREG is, what it needs."""
    parts = []
    if r.get("wording_withheld"):
        parts.append("<br><b>GREG's wording was withheld</b> (" + _e(", ".join(r["wording_withheld"]["rules"]))
                     + "); the facts and options below are unchanged.")
    places = [p for p in (r.get("evidence") or {}).get("deliverable_observed_by") or []
              if isinstance((p.get("params") or {}).get("path"), str)]
    if places:
        # The only thing that moves a person's step forward: say exactly which file, and where (#168, 3c92bc9).
        parts.append("<br><b>Where GREG looks:</b><ul>" + "".join(
            f"<li>save <code>{_e(Path(p['params']['path']).name)}</code> in "
            f"<code>{_e(str(Path(p['params']['path']).parent))}</code>"
            + (f": {_e(p['description'])}" if p.get("description") else "") + "</li>" for p in places) + "</ul>")
    if r.get("answered") is not None:
        parts.append(f"<br><b>You answered {_e(r['answered'])}; that is only recorded.</b> "
                     "The mission still waits for the file above.")
    if r.get("unsigned_answer_recorded") is not None:
        answer, cause = _e(r["unsigned_answer_recorded"]), r.get("unsigned_answer_cause")
        why = f" ({_e(r['unsigned_answer_why'])})" if r.get("unsigned_answer_why") else ""
        parts.append({
            "pending": f"<br><b>Your signed answer ({answer}) is being applied.</b>",
            "refused_by_body": f"<br><b>Your signed answer ({answer}) was refused when GREG applied it{why}.</b> "
                               "GREG does not act on it; sign your answer again.",
            "unverifiable_acceptance": f"<br><b>An answer ({answer}) is recorded as accepted, but no signed copy of it "
                                       "verifies.</b> GREG does not act on it; answer again to confirm.",
            "refused_at_acceptance": f"<br><b>Your signed answer ({answer}) does not apply to this ask{why}.</b> "
                                     "GREG does not act on it; this ask waits for your answer.",
        }.get(cause, f"<br><b>The ledger holds an answer ({answer}) that no decision this body accepted and "
                     "verified stands behind.</b> GREG does not act on it; this ask waits for your answer."))
    if r.get("answer_effect"):
        parts.append("<br><b>What your answer does:</b> " + _e(r["answer_effect"]))
    if r.get("expected_effect"):
        parts.append("<br>Expected effect: " + _e(r["expected_effect"]))
    if r.get("options"):
        parts.append("<table>" + "".join(f"<tr><td>{_e(o['option'])}</td><td>{_e(o['cost'])}</td>"
                                         f"<td class=muted>{_e(o['expected_effect'])}</td></tr>"
                                         for o in r["options"]) + "</table>")
    if r.get("uncertainty"):
        parts.append("<span class=muted>Uncertainty: " + _e(r["uncertainty"]) + "</span>")
    if r.get("advantage_summary"):
        parts.append("<br><span class=muted>Advantage case (no score): " + _e(r["advantage_summary"]) + "</span>")
    for c in _attachable(r):
        mech = c.get("mechanism") or {}
        q = mech.get("qualification") or {}
        source = (mech.get("upstream") or {}).get("source") or "upstream not declared"
        parts.append(f"<br><b>Verified candidate {_e(c['capability_id'])}</b>"
                     + (f": {_e(mech.get('distribution'))} {_e(mech.get('version'))}, license {_e(mech.get('license'))} "
                        f"({_e((mech.get('license_assessment') or {}).get('verdict') or 'not assessed')}), "
                        f"{_e(source)}; qualified on {_e(q.get('cases'))} frozen cases with {_e(q.get('failures'))} "
                        f"failures; {_e(mech.get('competence'))}" if mech else ""))
    requested = r.get("authority_requested") or {}
    reach = {k: v for k, v in requested.items()
             if k in ("tool", "remote_server", "may_write", "may_reach", "credentials")}
    if "malformed" in requested:     # first, so the reach list below never reads as a narrow reach
        parts.append("<br><b>This scope is malformed:</b> " + _e(_shown(requested["malformed"])))
    if reach:
        # The approval is bound to this exact scope; show it before the founder answers (increment 20).
        parts.append("<br><b>Approving lets it:</b><ul>"
                     + (f"<li>run <code>{_e(reach['tool'])}</code></li>" if "tool" in reach else "")
                     + (f"<li>on the remote server <code>{_e(reach['remote_server'])}</code></li>"
                        if "remote_server" in reach else "")
                     + (f"<li>write: <code>{_e(_shown(reach['may_write']))}</code> (nothing else)</li>"
                        if "may_write" in reach else "")
                     + (f"<li>reach: {_e(_shown(reach['may_reach']))}</li>" if "may_reach" in reach else "")
                     + (f"<li>credentials: {_e(_shown(reach['credentials']))}</li>" if "credentials" in reach else "")
                     + "</ul>")
    # Every key the ask requests: a withheld recommendation was the only other place most of it showed, and a key
    # outside the reach list was dropped. Neither the reach list nor the malformed line above is repeated.
    rest = {k: v for k, v in requested.items() if k not in reach and k != "malformed"}
    if rest:
        parts.append("<br><b>Authority requested:</b> "
                     + _e("; ".join(f"{k}: {_shown(v)}" for k, v in rest.items())))
    if r.get("kind") == "APPROVAL":
        parts.append("<br><b>" + _e(COVERS) + "</b>" + _e(approval_covers(r)[len(COVERS):]))
    if r.get("consequence_of_no_response"):
        parts.append("<br><b>If you do not answer:</b> " + _e(r["consequence_of_no_response"]))
    return "".join(parts)


def _attachable(r: dict) -> list[dict]:
    """Verified candidates a capability ask names; only these can be attached from this page."""
    if r.get("kind") != "CAPABILITY_ATTACH":
        return []
    return [c for c in ((r.get("evidence") or {}).get("registered") or []) if c.get("state") == "VERIFIED"]


def _form(console: Console, action: str, fields: dict, label: str, *, cls: str = "", disabled=False,
          confirm: str | None = None) -> str:
    hidden = "".join(f"<input type=hidden name='{_e(k)}' value='{_e(v)}'>" for k, v in fields.items())
    onsubmit = f" onsubmit=\"return confirm('{_e(confirm)}')\"" if confirm else ""
    return (f"<form class=inline method=post action='{_e(action)}'{onsubmit}><input type=hidden name=csrf "
            f"value='{_e(console.csrf)}'>{hidden}<button class='{cls}'{' disabled' if disabled else ''}>"
            f"{_e(label)}</button></form>")




def owned_receipts(console: Console):
    """One read-only receipt check for privately served owned product surfaces."""
    with observe(console.home, actor="spiffe://uniimente.internal/greg/owned-reader") as journal:
        ledger = journal.ledger
        ok, _ = ledger.verify_chain()
        if not ok:
            return
        witnesses = {r.payload["witness_id"]: r.payload["grant_id"] for r in ledger.by_type("witness")
                     if r.payload.get("action_class") == "greg.foundry.apply"
                     and r.payload.get("capability") == "foundry.apply"}
        dispatched = {(r.payload.get("witness_id"), r.payload.get("grant_id"))
                      for r in ledger.by_type("grant_dispatch")}
        for event in journal.replay("mission.action"):
            p = event.payload
            if p.get("status") != "DONE" or p.get("capability") != "foundry.apply":
                continue
            receipt = ledger.find(p.get("receipt"))
            if receipt is None:
                continue
            rp = receipt.payload
            wid, gid = rp.get("witness_id"), rp.get("grant_id")
            if not gid or witnesses.get(wid) != gid or (wid, gid) not in dispatched:
                continue
            result = rp.get("result", {})
            output = result.get("output") or {}
            if result.get("result_class") != "positive" or not isinstance(output, dict):
                continue
            yield p["mission_id"], output


def owned_pages(console: Console) -> list[dict]:
    """Pages must be bound to successful canonical receipts, not filesystem presence."""
    pages = {}
    for mission_id, output in owned_receipts(console):
        page = output.get("result") if output.get("system") == 31 else (
            (output.get("result") or {}).get("portal") if output.get("system") == 49 else None)
        if isinstance(page, dict) and page.get("kind") == "owned-page":
            item = {k: page.get(k) for k in ("name", "version", "address", "version_address", "title")}
            item["mission_id"] = mission_id
            pages[(mission_id, item["name"], item["version"])] = item
    return list(pages.values())


def owned_communities(console: Console):
    communities = {}
    for mission_id, output in owned_receipts(console):
        result = output.get("result") or {}
        community = result if output.get("system") == 32 else (
            result.get("community") if output.get("system") == 49 else None)
        if isinstance(community, dict) and isinstance(community.get("community"), str) and \
                isinstance(community.get("history_hash"), str):
            item = {"mission_id": mission_id, "community": community["community"],
                    "history_hash": community["history_hash"]}
            communities[(mission_id, item["community"])] = item
    return list(communities.values())


def read_owned_community(console, mission_id, name, offset, *, export=False):
    from greg.capabilities import BUILTINS, CapabilityError, InvocationContext, SecretBroker
    from greg import foundry_bridge
    approved = [p for p in owned_communities(console) if
                p["mission_id"] == mission_id and p["community"] == name]
    if not approved:
        raise FileNotFoundError("no canonical community receipt")
    root = (console.layout.workspace / mission_id.replace(":", "_")).resolve()
    if console.layout.workspace.resolve() not in root.parents:
        raise FileNotFoundError("community mission outside workspace")
    ctx = InvocationContext(root, (root,), SecretBroker(console.layout.secrets), BUILTINS["foundry.query"][0])
    try:
        result = foundry_bridge.query({"system": 32, "op": "export" if export else "render",
                                     "args": {"community": name, "offset": offset, "limit": 8}}, ctx)["result"]
    except CapabilityError as exc:
        raise FileNotFoundError("community failed integrity checks") from exc
    if result["history_hash"] != approved[-1]["history_hash"]:
        raise FileNotFoundError("community differs from canonical receipt")
    return result


def render_community(console, mission_id, name, offset):
    result = read_owned_community(console, mission_id, name, offset)
    base = "/community/" + quote(mission_id, safe="") + "/" + quote(name, safe="")
    links = []
    if offset:
        links.append(f"<a href='{base}?offset={max(0, offset-result['limit'])}'>Previous posts</a>")
    if offset + result["posts"] < result["total_posts"]:
        links.append(f"<a href='{base}?offset={offset+result['limit']}'>Next posts</a>")
    export_url = "/community-export/" + quote(mission_id, safe="") + "/" + quote(name, safe="")
    return _page(name, f"<h1>{_e(name)}</h1><p>Private signed community history. "
                 "Member signatures establish key possession.</p>" + result["html"] +
                 "<p>" + " · ".join(links) + f" · <a href='{export_url}'>Export signed history</a></p>")


def render_owned_index(console: Console) -> bytes:
    links = []
    for page in owned_pages(console):
        url = "/owned/" + quote(page["mission_id"], safe="") + "/" + quote(page["name"], safe="")
        links.append(f"<li><a href='{url}?version={page['version']}'>{_e(page['title'])}</a> "
                     f"(version {_e(page['version'])})</li>")
    return _page("Owned content", "<h1>Owned content</h1><p>Private pages produced by GREG. "
                 "Public deployment requires its own authority.</p><ul>" + "".join(links) +
                 "</ul><h2>Owned communities</h2><ul>" + "".join(
                     "<li><a href='/community/" + quote(c["mission_id"], safe="") + "/" +
                     quote(c["community"], safe="") + "'>" + _e(c["community"]) + "</a></li>"
                     for c in owned_communities(console)) + "</ul><p><a href='/'>GREG</a></p>")


def render_owned_page(console: Console, mission_id: str, name: str, version: int | None) -> bytes:
    from greg.capabilities import BUILTINS, CapabilityError, InvocationContext, SecretBroker
    from greg import foundry_bridge
    approved = [p for p in owned_pages(console) if p["mission_id"] == mission_id and p["name"] == name
                and (version is None or p["version"] == version)]
    if not approved:
        raise FileNotFoundError("no canonical owned-page receipt")
    wanted = max(approved, key=lambda p: p["version"])
    root = (console.layout.workspace / mission_id.replace(":", "_")).resolve()
    if console.layout.workspace.resolve() not in root.parents:
        raise FileNotFoundError("owned mission outside workspace")
    ctx = InvocationContext(root, (root,), SecretBroker(console.layout.secrets), BUILTINS["foundry.query"][0])
    try:
        output = foundry_bridge.query({"system": 31, "op": "retrieve", "args": {
            "name": name, "version": wanted["version"]}}, ctx)["result"]
    except CapabilityError as exc:
        raise FileNotFoundError("owned content failed integrity checks") from exc
    if (output["address"], output["version_address"]) != (wanted["address"], wanted["version_address"]):
        raise FileNotFoundError("owned content lacks a matching canonical receipt")
    return output["html"].encode()


def home_parts(console: Console) -> dict:
    """The classic page's sections by name; Mission Control reuses the actionable ones."""
    parts = {}

    def add(name, html_text):
        parts[name] = parts.get(name, "") + html_text
    snap = console.snapshot()
    st = snap["status"]
    heartbeat = st.get("background") or {}
    age = None
    if heartbeat.get("at"):
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(heartbeat["at"].replace("Z", "+00:00"))).total_seconds()
    alive = heartbeat.get("state") in ("RUNNING", "PAUSED") and age is not None and age < 180
    body_state = (f"<span class=ok>{_e(heartbeat['state'])}</span> (pid {_e(heartbeat.get('pid'))}, {int(age)}s ago)"
                  if alive else f"<span class=warn>{_e(heartbeat.get('state', 'NOT RUNNING'))}</span>")
    signer = ("<span class=ok>founder key unlocked in this console</span>" if console.key is not None
              else "<span class=warn>read-only (start with --key to sign)</span>")
    can = console.key is not None
    egress = st.get("egress") or {}
    network = ((f"network confined: {egress['decisions']} relay decisions, {egress['denied']} denied"
                + ("" if egress.get("chain_intact") else " · <b class=warn>relay journal FAILED</b>"))
               if egress.get("confined") else "<span class=warn>network not confined</span>")
    add("header", f"<h1>GREG</h1><p class=muted>Body {_e(st['body_id'])} · {body_state} · {signer} · "
           f"chain {'verified' if st['security']['chain_verified'] else '<b class=warn>FAILED</b>'} · {network}</p>")
    tier = st.get("founder_tier") or {}
    if tier and not tier.get("enrolled_key_attested"):
        add("founder_tier", "<section class=warn><b>Founder tier: not attested.</b> " + _e(tier.get("consequence", ""))
            + ". Run <code>" + _e(tier.get("how", "")) + "</code> once.</section>")
    for message in console.flash[-3:]:
        add("flash", f"<section class=ok>{_e(message)}</section>")
    console.flash.clear()
    vepmc = snap["vepmc"]
    add("stats", "<section><div class=grid>"
               f"<div class=stat><b>{vepmc['VEPMC']}</b>structural candidates (VEPMC; ledger checks only)</div>"
               f"<div class=stat><b>{vepmc.get('founder_tier_count', 0)}</b>at the founder tier</div>"
               f"<div class=stat><b>{len(snap['missions'])}</b>missions</div>"
               f"<div class=stat><b>{len(st['decisions_required'])}</b>decisions waiting</div>"
               f"<div class=stat><b>{len(snap['deliveries'])}</b>recent deliveries</div></div></section>")
    add("ask", "<section><h2>Ask GREG</h2><form method=post action=/ask><input type=hidden name=csrf "
               f"value='{_e(console.csrf)}'><textarea name=text rows=3 maxlength=4000 placeholder='For example: "
               "Every morning tell me which of my pull requests are failing checks and what is stale.'></textarea>"
               "<p><button>Propose a mission</button> <span class=muted>Nothing runs until you review and sign."
               "</span></p></form></section>")
    if st["decisions_required"]:
        rows = []
        for r in st["decisions_required"]:
            # On a capability ask Approve would only record an answer, never attach (greg/asks.py), and answering
            # removes the ask; offer Attach and Reject instead (#168).
            approve = "" if _attachable(r) else _form(console, "/decide", {"request_id": r["request_id"],
                                                                           "answer": "approve"}, "Approve",
                                                      disabled=not can) + " "
            if r["kind"] in asks.OPEN_UNTIL_OBSERVED:
                # Answering changes nothing for the mission; only the file does. No button to mistake for it.
                actions = "<span class=muted>Nothing to click: save the file, and GREG notices it.</span>"
            else:
                actions = "" if r.get("answerable") is False else (approve +
                       _form(console, "/decide", {"request_id": r["request_id"], "answer": "reject"}, "Reject",
                             cls="secondary", disabled=not can)) if r["kind"] != "RECONCILIATION" else (
                       _form(console, "/decide", {"request_id": r["request_id"], "answer": "reconcile_executed"},
                             "It happened", disabled=not can) + " " +
                       _form(console, "/decide", {"request_id": r["request_id"], "answer": "reconcile_not_executed"},
                             "It did not happen", cls="secondary", disabled=not can))
            actions += "".join(" " + _form(console, "/attach", {"request_id": r["request_id"],
                                                                "capability_id": c["capability_id"]},
                                           f"Attach {c['capability_id']}", disabled=not can,
                                           confirm=f"Sign CAPABILITY_ATTACH for {c['capability_id']}?")
                               for c in _attachable(r))
            rows.append(f"<tr><td><span class=pill>{_e(r['kind'])}</span></td><td>{_e(r['why_now'])}<br>"
                        f"<span class=muted>{_e(r['recommendation'])}</span>{_ask_details(r)}</td>"
                        f"<td>{actions}</td></tr>")
        add("decisions", "<section><h2>Decisions waiting for you</h2><table>" + "".join(rows) + "</table></section>")
    # A capability ask answered without an attach (e.g. approved from the phone, which can never attach)
    # leaves its mission blocked; keep the one signed way forward in the same "decisions" part, so the
    # classic page and Mission Control both show it (#168, 8531595).
    asked = {c["capability_id"] for r in st["decisions_required"] for c in _attachable(r)}
    waiting = [w for w in st.get("attach_waiting", []) if w["capability_id"] not in asked]
    if waiting:
        rows = [f"<tr><td><span class=pill>ATTACH</span></td><td>{_e(w['mission_id'] or '')} is waiting for "
                f"{_e(w['capability_id'])}<br><span class=muted>Verified by Genesis; your earlier answer did not "
                "attach it. Attaching is a signed command.</span></td><td>"
                + _form(console, "/attach", {"request_id": "", "capability_id": w["capability_id"]},
                        f"Attach {w['capability_id']}", disabled=not can,
                        confirm=f"Sign CAPABILITY_ATTACH for {w['capability_id']}?") + "</td></tr>"
                for w in waiting]
        add("decisions", "<section><h2>Waiting for an attach</h2><table>" + "".join(rows) + "</table></section>")
    closures = [r for r in vepmc["missions"]]
    if closures:
        rows = []
        for r in closures:
            accept = ("" if r["founder_accepted"] else
                      _form(console, "/accept", {"event_id": r["closure_event_id"]}, "Accept result", disabled=not can))
            rows.append(f"<tr><td>{_e(r['mission_id'])}</td><td>{'counts' if r['counts'] else 'missing: ' + _e(', '.join(r['missing']))}"
                        f"</td><td>{accept}</td></tr>")
        add("closures", "<section><h2>Closures (VEPMC)</h2><table>" + "".join(rows) + "</table>"
                   "<p class=muted>A closure counts only when every condition holds, including your acceptance "
                   "and a run on the body you designated as your first body.</p></section>")
    if snap["missions"]:
        rows = "".join(
            f"<tr><td>{_e(m['mission_id'])}<br><span class=muted>{_e(m['intended_effect'])}</span></td>"
            f"<td>{_e(m['status'])}{' (paused)' if m['paused'] else ''}</td>"
            f"<td>{_e((m['blocker'] or {}).get('why', '')) if m['blocker'] else _e(m['next_observe_at'] or '')}</td>"
            f"<td>{m['actions_done']}</td></tr>" for m in snap["missions"])
        add("missions", "<section><h2>Missions</h2><table><tr><th>Mission</th><th>State</th><th>Blocker / next look"
                   "</th><th>Actions</th></tr>" + rows + "</table></section>")
    gravity = (st.get("gravity") or {}).get("goals") or []
    if gravity:
        rows = "".join(
            f"<tr><td>{_e(g['desired_state'])}<br><span class=muted>{_e(g['goal_id'][:23])}</span></td>"
            f"<td>{_e(g.get('stop_label') or g['status'])}</td>"
            f"<td>{_e(g['active_gate'] or '')}</td><td>{_e(', '.join(g['missions']))}</td>"
            f"<td>{len(g['open_requests'])}</td></tr>" for g in gravity)
        add("gravity", "<section><h2>Persistent goals</h2><table><tr><th>Goal</th><th>State</th><th>Active gate</th>"
                   "<th>Missions</th><th>Decisions</th></tr>" + rows + "</table><p class=muted>A goal wakes on "
                   "relevant evidence and pulls its missions' next look forward; the missions act, through the "
                   "Gate. Decisions about a goal's moves appear above as the missions' own approvals. Goal "
                   "completion is observation-tier, not external verification.</p></section>")
    cognitive = snap['status'].get('cognition', {}).get('receipts', [])
    if cognitive:
        rows = []
        for r in cognitive:
            methods = ', '.join(c['kind'] for c in r['claims'])
            explanation = '; '.join(c['selection_rationale'] for c in r['claims'])
            rows.append(f"<tr><td>{_e(r['problem_id'])}<br>{_e(methods)}</td>"
                        f"<td>{'Checked conditional result' if r['answered'] else 'Needs evidence or review'}<br>"
                        f"{_e(r['next_step'])}<details><summary>Evidence and limits</summary>"
                        f"<p>{_e(explanation)}</p><pre>{_e(json.dumps(r['claims'], indent=2))}</pre>"
                        f"<p>{_e(r['cost_limits'])}; {_e(r['elapsed_ms'])} ms</p></details></td></tr>")
        add("reasoning", '<section><h2>Checked reasoning</h2><p>These results check computation and source binding. '
                   'Real-world assumptions and consequential decisions still need review.</p><table>' + ''.join(rows) + '</table></section>')
    if snap.get("cognitive"):
        cards = []
        for answer in snap["cognitive"]:
            cards.append("<section><h2>" + _e(answer["problem_id"]) + "</h2><p>Method: " + _e(answer["method"]) +
                         " · Result: " + _e(answer["outcome_state"]) + "</p><p>" + _e(answer["selection_rationale"]) +
                         "</p><pre>" + _e(json.dumps(answer["output"], ensure_ascii=False)) + "</pre><p>Evidence: " +
                         _e(answer["proof_class"]) + " · Receipt: " + _e(answer["receipt_id"]) + "</p><p>Uncertainty: " +
                         _e(answer["uncertainty"]) + "</p><p>Time: " + _e(answer["latency"]) + " seconds · Cost: $" +
                         _e(answer["money_cost"]) + "</p><p>Next permitted step: " +
                         _e('; '.join(answer["missing_information"] or []) or "Review this scoped result; any effect still requires the existing authority path.") + "</p></section>")
        add("cognitive", "".join(cards))
    if snap["deliveries"]:
        links = "".join(f"<li><a href='/delivery/{quote(n)}'>{_e(n)}</a></li>" for n in snap["deliveries"])
        add("deliveries", f"<section><h2>Deliveries</h2><ul>{links}</ul></section>")
    add("history", "<section><h2>Recent history</h2><table>" + "".join(
        f"<tr><td class=muted>{_e(r['at'][11:19])}</td><td>{_e(r['type'])}</td><td>{_e(r['mission_id'] or '')}</td>"
        f"<td>{_e(r['summary'])}</td></tr>" for r in snap["recent"]) + "</table>"
        "<p><a href=/morning>Morning report</a> · <a href=/grading>Grading Desk</a> · <a href=/api/state>JSON state</a> · <a href=/owned>Owned content</a></p></section>")
    add("stop", "<section><h2>Stop</h2><p class=muted>Shutdown always wins. A signed stop is recorded as your "
               "command; the local stop file works even without a key.</p>" +
               _form(console, "/stop", {"mode": "signed"}, "Stop GREG (signed)", cls="danger", disabled=not can,
                     confirm="Stop the GREG body?") + " " +
               _form(console, "/stop", {"mode": "local"}, "Stop GREG (local stop file)", cls="danger",
                     confirm="Write the local STOP file?") + "</section>")
    return parts


def render_home(console: Console) -> bytes:
    """The classic page, kept whole as the baseline Mission Control is measured against."""
    return _page("GREG", "".join(home_parts(console).values()), refresh=True)


def render_mission_control(console: Console, view: str = "overview", query: str = "") -> bytes:
    """The founder's first page: five questions answered from retained state, with the real controls."""
    from greg import mission_control
    if view not in dict(mission_control.VIEWS):
        raise FileNotFoundError(view)
    parts = home_parts(console)
    parts["_query"] = query[:200]
    body = parts.get("flash", "") + parts.get("founder_tier", "") + mission_control.render_view(console, view, parts)
    body += "<p class=muted><a href=/classic>Classic page</a> · <a href=/morning>Morning report</a> · <a href=/grading>Grading Desk</a> · <a href=/api/mc>JSON</a></p>"
    return _page("GREG Mission Control", f"<style>{mission_control.STYLE_EXTRA}</style>" + body,
                 refresh=view == "overview")


def render_first_mission(console: Console, name: str) -> bytes:
    folder = (console.deliver_root() / "first-mission").resolve()
    path = (folder / name).resolve()
    if path.parent != folder or not path.is_file() or path.suffix != ".md":
        raise FileNotFoundError(name)
    return _page(name, f"<p><a href=/>Mission Control</a></p><section><pre>{_e(path.read_text(errors='replace'))}</pre></section>")


def render_proposal(console: Console, pid: str) -> bytes:
    entry = console.proposals.get(pid)
    if entry is None:
        return _page("GREG proposal", "<section>That proposal is gone (signed, discarded or expired). "
                     "<a href=/>Back</a></section>")
    p = entry["proposal"]
    out = [f"<h1>Proposal</h1><section><p class=muted>You asked:</p><p>{_e(entry['text'])}</p>"
           f"<p class=muted>Route: {_e(p.get('origin'))} · status <b>{_e(p['status'])}</b></p></section>"]
    if p["status"] != "PROPOSED":
        detail = p.get("why") or "; ".join(p.get("questions", []))
        problems = "".join(f"<li>{_e(x)}</li>" for x in p.get("problems", []))
        out.append(f"<section><p>{_e(detail)}</p><ul>{problems}</ul><a href=/>Back</a></section>")
        from greg.discover import discover
        found = discover(entry["text"], limit=6)
        if found:
            out.append("<section><h2>Machinery your words name</h2><p class=muted>GREG could not draft a mission from "
                       "this sentence. These installed paths, capabilities and Foundry systems match its words; "
                       "lexical matching, not a feasibility judgment.</p><ul>" + "".join(
                           f"<li>{_e(r['kind'])} <code>{_e(r['id'])}</code>: {_e(r['title'])} "
                           f"<span class=muted>({_e(r['state'] or 'see the capability map')})</span></li>" for r in found)
                       + f"</ul><p><a href='/mc/organs?q={quote(entry['text'][:200])}'>Explore in Mission Control</a></p></section>")
        return _page("GREG proposal", "".join(out))
    spec = p["spec"]
    summary = planner.authority_summary(spec, console.context().capabilities)
    out.append(f"<section><h2>{_e(spec['intended_effect'])}</h2><p class=muted>{_e(spec['mission_id'])} · "
               f"{_e(summary['closure'])}</p><ul>" + "".join(f"<li>{_e(n)}</li>" for n in p.get("notes", []))
               + "</ul></section>")
    out.append("<section><h2>What signing lets GREG do</h2><table>"
               f"<tr><th>Without asking</th><td>{'<br>'.join(_e(x) for x in summary['may_do_without_asking'])}</td></tr>"
               f"<tr><th>Must ask you first</th><td>{'<br>'.join(_e(x) for x in summary['must_ask_you_first']) or '—'}</td></tr>"
               f"<tr><th>Budget</th><td>${_e(summary['budget_usd'])}</td></tr>"
               + "".join(f"<tr><th>Bounded retry</th><td>{_e(r['words'])}</td></tr>"
                         for r in summary.get("bounded_retry", []))
               + (f"<tr><th>Maximum exposure</th><td>${_e(summary['max_exposure_usd'])}</td></tr>"
                  if "max_exposure_usd" in summary else "") +
               f"<tr><th>Mandate expires</th><td>{_e(summary['expires'])}</td></tr>"
               f"<tr><th>Never</th><td>{'<br>'.join(_e(x) for x in summary['never'])}</td></tr></table></section>")
    checks = "".join(f"<li><b>{_e(c['check_id'])}</b>: {_e(c['description'])} "
                     f"<span class=muted>({_e(c['sensor'].get('capability') or c['sensor'].get('function'))} "
                     f"{_e(c['predicate'])})</span></li>" for c in spec["success_checks"])
    out.append(f"<section><h2>How GREG will know it is done</h2><ul>{checks}</ul>"
               f"<details><summary>Full mission JSON (this is exactly what you sign)</summary>"
               f"<pre>{_e(json.dumps(spec, indent=1))}</pre></details></section>")
    out.append("<section>" + _form(console, "/sign", {"proposal": pid}, "Sign and send to GREG",
                                   disabled=console.key is None) + " " +
               _form(console, "/discard", {"proposal": pid}, "Discard", cls="secondary") + "</section>")
    return _page("GREG proposal", "".join(out))


def render_delivery(console: Console, name: str) -> bytes:
    folder = (console.deliver_root() / "briefs").resolve()
    path = (folder / name).resolve()
    if path.parent != folder or not path.is_file() or path.suffix != ".md":
        raise FileNotFoundError(name)
    return _page(name, f"<p><a href=/>Back</a></p><section><pre>{_e(path.read_text(errors='replace'))}</pre></section>")


def render_morning(console: Console) -> bytes:
    report = morning_projection(console.home)
    keep = {k: report[k] for k in ("q1_goals_worked_on", "q3_what_i_did", "q6_what_failed", "q7_surprises",
                                   "q9_learned", "q12_decisions_required", "q13_tonight", "goal_gravity", "metrics",
                                   "claims_not_made")}
    return _page("GREG morning", "<p><a href=/>Back</a></p><section><h2>Morning report</h2><pre>"
                 + _e(json.dumps(keep, indent=1, default=str)) + "</pre></section>")


def _grading_snapshot(console: Console, organ: str | None = None) -> dict:
    from greg import grading as _desk
    with observe(console.home, actor="spiffe://uniimente.internal/greg/console-grading-reader") as journal:
        return _desk.desk_snapshot(journal, organ=organ)


GRADE_WORDS = {"approve": "Approve", "approve_with_edits": "Approve with edits", "reject": "Reject"}
MAX_GRADE_REASON, MAX_GRADE_EDITS = 1000, 2000      # what greg/grading.py keeps


def _sent_grades(console: Console) -> dict[str, list[dict]]:
    """Target event id -> the grades signed with this console's key that wait in the inbox or were refused, oldest
    first. Read from the signed files, so a restart or a second open console knows them too. A file changed since is
    known only by the name this console gave it."""
    if console.key is None:
        return {}
    from greg.founder import instant, signing_bytes
    from greg.grading import APPROVE_WITH_EDITS_PREFIX
    out: dict[str, list[dict]] = {}
    for folder, waiting in ((console.layout.inbox, True), (console.layout.rejected, False)):
        for path in sorted(folder.glob("*-critique-*.json")):
            row = dict(console.grades_sent.get(path.name) or {})
            try:
                envelope = json.loads(path.read_text(encoding="utf-8"))
                console.key.public_key().verify(bytes.fromhex(envelope["signature"]), signing_bytes(envelope))
                body = envelope["body"]
                noted = body["verdict"] == "note" and body["text"].startswith(APPROVE_WITH_EDITS_PREFIX)
                verdict = "approve_with_edits" if noted else {"accept": "approve", "reject": "reject"}.get(body["verdict"])
                late = instant(envelope["expires_at"]) <= datetime.now(timezone.utc)
                row = {"target": body["target_event_id"], "verdict": verdict, "issued": envelope["issued_at"]}
            except (OSError, ValueError, KeyError, TypeError, AttributeError, InvalidSignature):
                late = False
            if row.get("verdict"):
                out.setdefault(row["target"], []).append({
                    **row, "file": path.name, "waiting": waiting and not late,
                    "refused": "it waited more than 24 hours" if waiting and late else None})
    return out


def _submit_grade_form(console: Console, form: dict) -> Path:
    if console.key is None:
        raise PermissionError("this console has no founder key; restart it with --key to sign")
    item_id = form.get("item_id", "").strip()
    if not item_id:
        raise ValueError("item_id is required")
    verdict = form.get("verdict", "").strip()
    if verdict not in ("approve", "approve_with_edits", "reject"):
        raise ValueError("verdict must be approve, approve_with_edits or reject")
    reason = form.get("reason", "").replace("\r\n", "\n").strip()
    edits = form.get("edits", "").replace("\r\n", "\n").strip()
    if verdict == "reject" and not reason:
        raise ValueError("a reject needs a reason: write what is wrong with it, then press Reject again")
    if verdict == "approve_with_edits" and not (edits or reason):
        raise ValueError("write what should change, then press Approve with edits again; "
                         "if nothing should change, press Approve")
    # The ledger keeps this much. Longer text is refused here, never cut without a word.
    for name, text, limit in (("reason", reason, MAX_GRADE_REASON), ("change", edits, MAX_GRADE_EDITS)):
        if len(text) > limit:
            raise ValueError(f"the {name} is {len(text)} characters long; the limit is {limit}. Please shorten it")
    from greg import grading as _desk
    if verdict == "approve":
        crit_verdict = "accept"
        text = reason or "approved in grading desk"
    elif verdict == "reject":
        crit_verdict = "reject"
        text = reason
    else:
        crit_verdict = "note"
        text = _desk.APPROVE_WITH_EDITS_PREFIX + json.dumps({"reason": reason, "edits": edits}, ensure_ascii=False)
        # Quotes, backslashes and line breaks are stored as two characters, so the kept form can be longer than the typed one.
        if len(text) - len(_desk.APPROVE_WITH_EDITS_PREFIX) > _desk.MAX_EDIT_TEXT_LEN:
            raise ValueError("the change and the reason are too long together once quotes and line breaks are stored; "
                             "please shorten them")
    with console.lock:                      # a double tap, or two open pages, signs one grade
        sent = _sent_grades(console)
        # Read after the inbox: the body records a grade first and moves its file afterwards.
        with observe(console.home, actor="spiffe://uniimente.internal/greg/console-grading-reader") as journal:
            number, item_ev = next(((n, e) for n, e in enumerate(journal.replay(_desk.ITEM_EVENT), 1)
                                    if e.payload.get("item_id") == item_id), (0, None))
            if item_ev is None:
                raise ValueError(f"unknown grading item {item_id!r}")
            # a reject always goes through, also over an approve that is still being recorded
            waiting = [g["verdict"] for g in sent.get(item_ev.event_id, []) if g["waiting"]]
            if "reject" in waiting or (waiting and verdict != "reject"):
                word = GRADE_WORDS["reject" if "reject" in waiting else waiting[-1]]
                raise ValueError(f"you already signed \"{word}\" for this one and it is still being recorded, so nothing "
                                 "new was signed. Reload the page in a moment")
            if verdict != "reject" and _desk._has_verified_founder_grade(journal, item_id):
                raise ValueError("this item already has your recorded grade, so nothing new was signed. You find it "
                                 "under \"Grades on the record\", where you can still reject it")
            # the body applies the same check when it reads the signed file
            _desk.validate_signed_critique(journal, target_event_id=item_ev.event_id, verdict=crit_verdict,
                                           evidence_type="founder_judgment", text=text, principal="founder")
        from greg.founder import stamp
        target = console.sign("CRITIQUE", {
            "target_event_id": item_ev.event_id,
            "verdict": crit_verdict,
            "evidence_type": "founder_judgment",
            "text": text,
        })
        console.grades_sent[target.name] = {"target": item_ev.event_id, "verdict": verdict,
                                            "issued": stamp(datetime.now(timezone.utc))}
        console.flash.append(f"You signed \"{GRADE_WORDS[verdict]}\" for item {number}.")
    return target


def _submit_graduate_form(console: Console, form: dict) -> Path:
    if console.key is None:
        raise PermissionError("this console has no founder key; restart it with --key to sign")
    from greg import autonomy as _grad_mod
    raw_json = form.get("payload_json", "").strip()
    if raw_json:
        try:
            body = json.loads(raw_json)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid payload_json: {exc}") from exc
        form_stage = form.get("target_stage", "").strip()
        if form_stage and isinstance(body, dict) and body.get("target_stage") != form_stage:
            raise ValueError(
                f"target_stage {form_stage!r} was chosen, but payload_json target_stage says "
                f"{body.get('target_stage')!r}"
            )
    else:
        raw_criteria = form.get("criteria_json", "").strip()
        if raw_criteria:
            try:
                criteria = json.loads(raw_criteria)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid criteria_json: {exc}") from exc
        else:
            criteria = {
                name: form.get(f"criteria_{name}", "").strip().lower() in ("true", "1", "on", "yes")
                for name in _grad_mod.A_PROMOTION_CRITERIA
            }
        try:
            target_a_level = int(form["target_a_level"].strip())
            missing_outcomes = int(form.get("missing_outcome_records", "0").strip())
            held_out_score = float(form["held_out_quality_score"].strip())
            q_floor = float(form["quality_floor"].strip())
        except (KeyError, ValueError) as exc:
            raise ValueError(f"invalid numeric graduation field: {exc}") from exc
        zero_gv = form.get("zero_gate_violations", "").strip().lower() in ("true", "1", "on", "yes")
        body = {
            "subject": form.get("subject", "").strip(),
            "authorized_by": form.get("authorized_by", "").strip(),
            "tuple": {
                "capability": form.get("capability", "").strip(),
                "action_class": form.get("action_class", "").strip(),
                "target_pattern": form.get("target_pattern", "").strip(),
                "budget_band": form.get("budget_band", "").strip(),
            },
            "target_stage": form.get("target_stage", "").strip(),
            "target_a_level": target_a_level,
            "held_out_quality_score": held_out_score,
            "quality_floor": q_floor,
            "zero_gate_violations": zero_gv,
            "criteria": criteria,
            "independent_verifier": form.get("independent_verifier", "").strip(),
            "missing_outcome_records": missing_outcomes,
            "founder_intervention_trend": form.get("founder_intervention_trend", "").strip(),
            "duration": form.get("duration", "").strip(),
        }
        for opt_key in ("domain", "environment", "reason"):
            val = form.get(opt_key, "").strip()
            if val:
                body[opt_key] = val
    with observe(console.home, actor="spiffe://uniimente.internal/greg/console-grading-reader") as journal:
        _grad_mod.validate_graduation(body, journal=journal)
    return console.sign("AUTONOMY_GRADUATE", body)


def _stage_evidence(g: dict) -> str:
    seen = g.get("journal_evidence") or {}
    if not seen.get("held_out_items") and not seen.get("verified_runs"):
        return "attested only: this body has no graded held-out item and no verified run behind it"
    return f"{seen['held_out_items']} graded held-out items, {seen['verified_runs']} verified runs"


def _organ_text(value) -> str:
    """Untrusted text, shown exactly: ``=`` is encoded too, because _send rewrites ``href=/`` and ``action=/``."""
    return _e(value).replace("=", "&#61;")


def _signed_at(accepted: dict, grade: dict) -> str:
    """When the founder signed a recorded grade. The body may have recorded it much later."""
    envelope = (accepted.get(grade.get("command_digest")) or {}).get("envelope") or {}
    return envelope.get("issued_at") or grade["at"]


def _desk_items(console: Console) -> tuple[dict, list[dict]]:
    """The snapshot, and every item in the order it arrived with its check, its grade and what became of a sent one."""
    from greg import grading as _desk
    from greg.autonomy import _accepted_founder_commands
    from greg.founder import instant
    # Listed before the ledger is read: the body records a grade first and moves its file afterwards, so a grade is
    # always seen as waiting or as recorded, never as missing in between.
    sent = _sent_grades(console)
    with observe(console.home, actor="spiffe://uniimente.internal/greg/console-grading-reader") as journal:
        snap = _desk.desk_snapshot(journal)
        # Only a grade proven to be the founder's closes an item; the latest one is shown. Any other is only mentioned.
        grades = {g["item_id"]: g for g in snap["graded"] if g["verified"]}
        others = {g["item_id"]: g for g in snap["graded"] if not g["verified"]}
        accepted = _accepted_founder_commands(journal, kinds=("CRITIQUE",))
        refused = {e.payload.get("file"): e.payload.get("reason") for e in journal.replay("command.rejected")}
        items = []
        for number, event in enumerate(journal.replay(_desk.ITEM_EVENT), 1):
            item = {**event.payload, "number": number, "grade": grades.get(event.payload["item_id"]),
                    "other": others.get(event.payload["item_id"])}
            grade, signed = item["grade"], sent.get(event.event_id, [])
            if grade is not None:            # an approval stays open to a reject; a reject is final
                signed = [g for g in signed if g["verdict"] == "reject" != grade["verdict"]
                          and (g["waiting"] or instant(g["issued"]) > instant(_signed_at(accepted, grade)))]
            on_way = [g for g in signed if g["waiting"]]
            item["sent"] = next((g for g in reversed(on_way) if g["verdict"] == "reject"), (on_way or signed or [None])[-1])
            item["waiting"] = bool(on_way)
            item["refused"] = item["sent"] and not on_way and (refused.get(item["sent"]["file"]) or item["sent"]["refused"])
            if grade is None:
                item["style"] = _desk.style_findings(journal, item, console.layout.artifacts)
            items.append(item)
    return snap, items


def _style_html(item: dict) -> str:
    """DALEOBANKS's word-rule findings beside the brief they are about. An unread check is never shown as clean."""
    if item["style"] is None:
        return ("<p class=muted>No DALEOBANKS check of this text can be shown.</p>" if item.get("mission_id") else "")
    if not item["style"]:
        return "<p class=muted>DALEOBANKS style check: its word rules for public posts found nothing.</p>"
    hint = (" Text like <code>\\b(one|two)\\b</code> is its search pattern: one of those words is in the brief."
            if any("\\b" in f for f in item["style"]) else "")
    return ("<div><b>DALEOBANKS style check</b><ul>" + "".join(f"<li>{_organ_text(f)}</li>" for f in item["style"])
            + "</ul><p class=muted>These are its word rules for public posts. They do not block this brief and "
              f"nothing here is published; you decide if they matter.{hint}</p></div>")


def _grade_controls(console: Console, item: dict, typed: dict) -> str:
    """The three grades. ``typed`` is what a refused form held, so nobody has to write it twice."""
    number, off = item["number"], "" if console.key is not None else " disabled"
    mine = typed if typed.get("item_id") == item["item_id"] else {}

    def form(verdict: str, cls: str, fields: str) -> str:
        ask = f"Sign \\'{GRADE_WORDS[verdict]}\\' for item {number}? A signed grade stays on the record."
        return (f"<form method=post action=/grading/grade onsubmit=\"return confirm('{ask}')\">"
                f"<input type=hidden name=csrf value='{_e(console.csrf)}'>"
                f"<input type=hidden name=item_id value='{_organ_text(item['item_id'])}'>"
                f"<input type=hidden name=verdict value={verdict}>{fields}"
                f"<button class='{cls}'{off}>{GRADE_WORDS[verdict]}</button></form>")

    def box(verdict: str, name: str, label: str, limit: int, required: str = " required") -> str:
        text = mine.get(name, "") if mine.get("verdict") == verdict else ""
        return (f"<label>{label}<textarea name={name} rows=2 maxlength={limit}{required}{off}>\n{_organ_text(text)}"
                "</textarea></label>")

    if item.get("grade"):                    # already approved: the founder can still take it back
        return form("reject", "danger", box("reject", "reason", "What is wrong with it:", MAX_GRADE_REASON))
    return ("<div class=choices>"
            + form("approve", "", "<span>Good as it is.</span>")
            + form("approve_with_edits", "secondary",
                   box("approve_with_edits", "edits", "Good, but change this:", MAX_GRADE_EDITS)
                   + box("approve_with_edits", "reason", "Why (you can leave this empty):", MAX_GRADE_REASON, ""))
            + form("reject", "danger", box("reject", "reason", "Not good. What is wrong with it:", MAX_GRADE_REASON))
            + "</div>")


def _sent_html(item: dict) -> str:
    """What became of a grade that was signed and is not on the record."""
    sent = item["sent"]
    if not sent:
        return ""
    if item["waiting"]:
        return (f"<p class=ok><b>You signed: {GRADE_WORDS[sent['verdict']]}.</b> It is waiting to be recorded. "
                "<a href=/grading>Reload to check</a>. If this stays, the body is not running: start it within 24 hours "
                "of signing, or the grade is refused and you have to sign it again.</p>")
    return (f"<p class=warn><b>Your grade was not recorded.</b> You signed {GRADE_WORDS[sent['verdict']]}. Please grade it "
            f"again. {_organ_text('The body refused it: ' + str(item['refused']) if item['refused'] else '')}</p>")


def _pending_html(console: Console, item: dict, typed: dict) -> str:
    out = [f"<section id=item-{item['number']}><h2>Item {item['number']}</h2>"
           f"<div class=brief>{_organ_text(item['summary'])}</div>", _style_html(item)]
    if item["other"]:
        out.append(f"<p class=muted>Also on the record, not signed with your founder key: "
                   f"{_e(GRADE_WORDS.get(item['other'].get('verdict'), 'a grade'))} by "
                   f"{_organ_text(item['other'].get('actor'))}. Your own grade is still open.</p>")
    out.append(_sent_html(item))
    if not item["waiting"]:
        out.append(_grade_controls(console, item, typed))
    guess = (f" · Critic: {_e(item['critic_verdict'])} ({_e(item.get('critic_score'))})"
             if item.get("critic_verdict") else "")
    out.append(f"<details class=muted><summary>Technical details</summary><code>{_organ_text(item['item_id'])}</code> · "
               f"{_organ_text(item['organ'])}<br>{_organ_text(json.dumps(item['tuple'], ensure_ascii=False))}<br>"
               f"Producer: {_organ_text(item['producer_actor'])} · Held-out: {_e(item['held_out'])}{guess}</details>"
               "</section>")
    return "".join(out)


def _take_back(console: Console, item: dict, typed: dict) -> str:
    opened = " open" if typed.get("item_id") == item["item_id"] else ""
    return (f"<details{opened}><summary>Changed your mind? Reject it</summary>"
            "<p class=muted>Your approval stays on the record; the reject counts once it is recorded.</p>"
            f"{_grade_controls(console, item, typed)}</details>")


DESK_HELP = """<details><summary>How to grade, and what the words mean</summary><ul>
<li><b>Approve</b>: you would use it as it is. <b>Approve with edits</b>: good, but you want a change.
<b>Reject</b>: it is wrong or useless; say why. A reject also takes back any autonomy stage this kind of work had.</li>
<li>Grade how useful and clear the text is. Two items can hold the same facts in a different order: grade each one.</li>
<li>Your grade is signed with your key and kept. It does not publish, send or spend anything.</li>
<li><b>SYNTHETIC TEST SIGNAL</b>: invented practice text, about no real person or company.</li>
<li><b>VERDICT</b>: what the assessment allows. <i>needs_more_evidence</i> means it is not a yes and not a no.</li>
<li><b>NOT EVIDENCED</b>: what no source shows yet. <i>buyer</i>: who would pay. <i>budget_owner</i>: who controls the
money. <i>pain_owner</i>: who has the problem. <i>verifier</i>: who confirms it was done. <i>accepted_decision</i>: what
they would accept as done.</li>
<li><b>WHY</b> is written by the assessment code: "unevidenced canonical fields" are those same gaps.</li>
</ul></details>"""


def render_grading_desk(console: Console, *, error: str = "", typed: dict | None = None) -> bytes:
    """Read-only Founder Grading Desk over Journal state; writes drop signed inbox commands only."""
    snap, items = _desk_items(console)
    can = console.key is not None
    agree = snap["critic_agreement"]
    summary = snap["summary"]
    pending = [i for i in items if i["grade"] is None]
    graded = [i for i in items if i["grade"] is not None]
    out = ["<p><a href=/>Mission Control</a> · <a href=/api/grading>JSON</a></p>",
           "<h1>Founder Grading Desk</h1>"]
    if error:
        out.append(f"<section role=alert><p class=warn><b>Nothing was signed.</b> {_organ_text(error[:1].upper() + error[1:])}.</p></section>")
    if console.flash:
        out.append("<section>" + "".join(f"<p class=ok>{_e(m)}</p>" for m in console.flash) + "</section>")
        console.flash.clear()
    if not can:
        out.append("<section><p class=warn>You can read here but not grade: this console was started without your key. "
                   "Restart it with --key.</p></section>")
    to_grade = [i for i in pending if not i["waiting"]]
    waiting = [i for i in pending if i["waiting"]]
    out.append(f"<section><p><b>{len(to_grade)}</b> to grade · "
               + (f"<b>{len(waiting)}</b> signed, waiting to be recorded · " if waiting else "")
               + f"<b>{len(graded)}</b> graded</p>{DESK_HELP}</section>")
    first = [i for i in to_grade if i["item_id"] == (typed or {}).get("item_id")]     # the refused form, at the top
    out += [_pending_html(console, i, typed or {}) for i in first + [i for i in to_grade if i not in first] + waiting]
    if not pending:
        out.append("<section><p class=muted>No items awaiting review.</p></section>")
    if graded:
        out.append("<section><h2>Grades on the record</h2><ul>" + "".join(
            f"<li>Item {i['number']}: <b class={'warn' if i['grade']['verdict'] == 'reject' else 'ok'}>{_e(GRADE_WORDS.get(i['grade']['verdict'], i['grade']['verdict']))}</b>"
            f"<br>{_organ_text(i['summary'].splitlines()[0][:200])}"
            + (f"<br><span class='muted lines'>Change: {_organ_text(i['grade']['edits'])}</span>" if i["grade"].get("edits") else "")
            + (f"<br><span class='muted lines'>Reason: {_organ_text(i['grade']['reason'])}</span>" if i["grade"].get("reason") not in (None, "", "approved in grading desk") else "")
            + ("" if i["grade"]["verdict"] == "reject" else _sent_html(i) + ("" if i["waiting"] else _take_back(console, i, typed or {})))
            + "</li>" for i in reversed(graded)) + "</ul></section>")
    rate = "not known yet" if agree["agreement_rate"] is None else agree["agreement_rate"]
    out.append(
        "<section><h2>Quality numbers</h2><p class=muted>You do not need these to grade.</p><div class=grid>"
        f"<div class=stat><span class=muted>Quality floor</span><b>{_e(snap['quality_floor'])}</b></div>"
        f"<div class=stat><span class=muted>Drift alerts</span><b>{_e(summary['drift_alerts'])}</b></div></div>"
        "<p class=muted>Quality floor: the lowest average grade a kind of work may have and keep its stage. Drift alert: "
        "a stage was taken back after a reject or low grades.</p>"
        "<h2>Held-out Quality Critic agreement</h2>"
        "<p class=muted>A separate critic guesses your grade before you give it. This compares its guesses with your "
        "grades, on the later (held-out) items only.</p>"
        f"<p>Paired: <b>{_e(agree['paired'])}</b> · Agreed: <b>{_e(agree['agreed'])}</b> · "
        f"Rate: <b>{_e(rate)}</b> · False approves: <b>{_e(agree['false_approves'])}</b> · "
        f"False rejects: <b>{_e(agree['false_rejects'])}</b> · "
        f"Ready: <b>{'yes' if agree['ready_for_calibration'] else 'no'}</b></p></section>"
    )
    if snap["drift_alerts"]:
        alerts = "".join(
            f"<li><b>{_e(a.get('organ'))}</b>: {_e(a.get('reason'))} "
            f"<span class=muted>(demoted to {_e(a.get('demoted_to'))})</span></li>"
            for a in snap["drift_alerts"]
        )
        out.append(f"<section><h2>Drift alerts</h2><ul>{alerts}</ul></section>")
    if snap["graduations"]:
        g_rows = "".join(
            f"<tr><td>{_e(g.get('subject') or '—')}</td><td>{_e(json.dumps(g['tuple'], ensure_ascii=False))}</td>"
            f"<td><span class=pill>{_e(g['stage'])} (A{_e(g['a_level'])})</span></td>"
            f"<td>{_e(g['status'])}</td><td>{_e(g.get('demoted_reason') or _stage_evidence(g))}</td>"
            "<td>" + ("" if g["stage"] == "SHADOW" else _form(
                console, "/grading/graduate", {"payload_json": json.dumps(
                    {"tuple": g["tuple"], "target_stage": "SHADOW", "subject": g.get("subject") or ""})},
                "Take this stage away", cls="danger", disabled=not can)) + "</td></tr>"
            for g in snap["graduations"]
        )
        out.append("<section><h2>Effective tuple stages</h2>"
                   "<p class=muted>A stage is a label: it changes nothing the Consequence Gate allows.</p><div class=scroll><table>"
                   "<tr><th>Organ</th><th>Tuple</th><th>Stage</th><th>Status</th><th>Note</th><th></th></tr>"
                   + g_rows + "</table></div></section>")
    else:
        out.append("<section><h2>Effective tuple stages</h2><p class=muted>No graduated tuples yet.</p></section>")
    from greg import autonomy as _grad_mod
    stage_opts = "<option value=''>(from JSON)</option>" + "".join(
        f"<option value='{_e(s)}'>{_e(s)}</option>" for s in _grad_mod.LEVELS
    )
    disabled_attr = " disabled" if not can else ""
    out.append(
        "<section><details><summary>Signed graduation envelope (founder key only; not needed to grade)</summary>"
        "<p class=muted>Submits a signed graduation command to the body inbox. The stage is the one in the payload. "
        "A stage is a label: it changes nothing the Consequence Gate allows. A9 is permanently reserved.</p>"
        "<form method=post action=/grading/graduate>"
        f"<input type=hidden name=csrf value='{_e(console.csrf)}'>"
        "<textarea name=payload_json rows=8 placeholder='Paste graduation JSON payload'></textarea>"
        f"<button type=submit{disabled_attr}>Sign &amp; drop graduation envelope</button>"
        "</form></details></section>"
    )
    return _page("GREG Grading Desk", "".join(out))


# -- HTTP -----------------------------------------------------------------------------------

def make_handler(console: Console):
    class Handler(BaseHTTPRequestHandler):
        server_version = "GREG-console/1"

        def log_message(self, *args):  # no request logging to stderr (the body keeps the evidence)
            pass

        def _host_ok(self) -> bool:
            port = self.server.server_address[1]
            return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

        def _owner_authenticated(self) -> bool:
            try:
                cookies = SimpleCookie(self.headers.get("Cookie", ""))
            except CookieError:
                return False
            value = cookies.get(OWNER_COOKIE)
            return value is not None and secrets.compare_digest(value.value.encode(), console._session.encode())

        def _send(self, code: int, data: bytes, ctype="text/html; charset=utf-8", location=None,
                  *, owner=False, public_content=False, establish_session=False):
            if owner and ctype.startswith("text/html"):
                # Keep every private link and form under the owner path the session cookie is scoped to.
                text = data.decode("utf-8")
                text = re.sub(r"\b(href|action)=(['\"]?)/(?!/)",
                              lambda match: match.group(1) + "=" + match.group(2) + console.owner_path, text)
                data = text.encode("utf-8")
            if owner and location and location.startswith("/") and not location.startswith(console.owner_path):
                location = console.owner_path + location.lstrip("/")
            self.send_response(code)
            if location:
                self.send_header("Location", location)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            policy = ("sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
                      "script-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'"
                      if public_content else
                      "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                      "form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
            self.send_header("Content-Security-Policy", policy)
            # With no-referrer a browser posts our own forms with "Origin: null", which do_POST refuses.
            self.send_header("Referrer-Policy", "no-referrer" if public_content else "same-origin")
            self.send_header("X-Content-Type-Options", "nosniff")
            if establish_session:
                self.send_header("Set-Cookie", f"{OWNER_COOKIE}={console._session}; "
                                 f"Path={console.owner_path}; HttpOnly; SameSite=Strict")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, b"loopback host required")
            parsed = urlsplit(self.path)
            path = parsed.path
            owner = path.startswith(console.owner_path)
            if owner:
                path = "/" + path[len(console.owner_path):]
                supplied = parse_qs(parsed.query).get("access", [])
                if path == "/" and len(supplied) == 1:
                    if console.bootstrap(supplied[0]):
                        return self._send(303, b"", location=console.owner_path, establish_session=True)
                    if self._owner_authenticated():
                        return self._send(303, b"", location=console.owner_path)
                if not self._owner_authenticated():
                    return self._send(403, PRIVATE, "text/plain; charset=utf-8")
            elif path != "/owned" and not path.startswith(("/owned/", "/community/", "/community-export/")):
                return self._send(403, PRIVATE, "text/plain; charset=utf-8")
            try:
                if path == "/":
                    return self._send(200, render_mission_control(console), owner=True)
                if path == "/classic":
                    return self._send(200, render_home(console), owner=True)
                if path.startswith("/mc/"):
                    q = parse_qs(parsed.query).get("q", [""])[0]
                    return self._send(200, render_mission_control(console, path.split("/", 2)[2], q), owner=True)
                if path == "/api/mc":
                    from greg.mission_control import projection
                    return self._send(200, json.dumps(projection(console), default=str).encode(), "application/json")
                if path.startswith("/first-mission/"):
                    from urllib.parse import unquote
                    return self._send(200, render_first_mission(console, unquote(path.split("/", 2)[2])), owner=True)
                if path.startswith("/proposal/"):
                    return self._send(200, render_proposal(console, path.split("/", 2)[2]), owner=True)
                if path.startswith("/delivery/"):
                    from urllib.parse import unquote
                    return self._send(200, render_delivery(console, unquote(path.split("/", 2)[2])), owner=True)
                if path == "/owned":
                    return self._send(200, render_owned_index(console), owner=owner, public_content=True)
                if path.startswith(("/community/", "/community-export/")):
                    from urllib.parse import unquote
                    parts = path.split("/")
                    if len(parts) != 4:
                        return self._send(404, b"not found")
                    query = parse_qs(urlsplit(self.path).query)
                    try:
                        offset = int(query.get("offset", ["0"])[0])
                        if not 0 <= offset <= 1024:
                            raise ValueError("bounded offset required")
                    except ValueError:
                        return self._send(400, b"invalid community offset")
                    mid, name = unquote(parts[2]), unquote(parts[3])
                    if parts[1] == "community-export":
                        data = read_owned_community(console, mid, name, offset, export=True)
                        return self._send(200, json.dumps(data).encode(), "application/json")
                    return self._send(200, render_community(console, mid, name, offset),
                                      owner=owner, public_content=True)
                if path.startswith("/owned/"):
                    from urllib.parse import unquote
                    parts = path.split("/")
                    if len(parts) != 4:
                        return self._send(404, b"not found")
                    query = parse_qs(urlsplit(self.path).query)
                    try:
                        version = int(query["version"][0]) if "version" in query else None
                    except ValueError:
                        return self._send(400, b"invalid page version")
                    return self._send(200, render_owned_page(console, unquote(parts[2]), unquote(parts[3]), version),
                                      owner=owner, public_content=True)
                if path == "/morning":
                    return self._send(200, render_morning(console), owner=True)
                if path == "/grading":
                    return self._send(200, render_grading_desk(console), owner=True)
                if path == "/api/grading":
                    return self._send(200, json.dumps(_grading_snapshot(console), default=str).encode(),
                                      "application/json")
                if path == "/api/state":
                    return self._send(200, json.dumps(console.snapshot(), default=str).encode(), "application/json")
            except FileNotFoundError:
                return self._send(404, b"not found")
            return self._send(404, b"not found")

        def do_POST(self):
            if not self._host_ok():
                return self._send(403, b"loopback host required")
            parsed = urlsplit(self.path)
            if not parsed.path.startswith(console.owner_path) or not self._owner_authenticated():
                return self._send(403, PRIVATE, "text/plain; charset=utf-8")
            origin = self.headers.get("Origin")
            port = self.server.server_address[1]
            if origin not in (None, f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
                return self._send(403, b"cross-origin request refused")
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._send(400, b"invalid Content-Length")
            if not 0 < length <= MAX_BODY:
                return self._send(413, b"bounded form required")
            form = {k: v[0] for k, v in parse_qs(self.rfile.read(length).decode("utf-8", "replace"),
                                                 keep_blank_values=True).items()}
            if not secrets.compare_digest(form.get("csrf", ""), console.csrf):
                return self._send(403, b"invalid form token; reload the page")
            path = "/" + parsed.path[len(console.owner_path):]
            try:
                if path == "/ask":
                    return self._send(303, b"", location="/proposal/" + console.ask(form.get("text", "")[:4000]),
                                      owner=True)
                if path == "/venture-rehearsal":
                    try:
                        return self._send(303, b"", location="/proposal/" + console.venture_rehearsal(), owner=True)
                    except FileNotFoundError as exc:
                        return self._send(409, str(exc).encode())
                if path == "/first-mission":
                    return self._send(303, b"", location="/proposal/" + console.first_mission(form.get("effort_budget", "8")),
                                      owner=True)
                if path == "/sign":
                    target = console.sign_proposal(form.get("proposal", ""))
                    console.flash.append(f"Signed and sent: {target.name}. You can close this window.")
                elif path == "/discard":
                    console.proposals.pop(form.get("proposal", ""), None)
                elif path == "/decide":
                    target = console.sign("DECISION", {"request_id": form["request_id"], "answer": form["answer"],
                                                       "reason": "decided in the GREG console"})
                    console.flash.append(f"Decision signed: {target.name}")
                elif path == "/attach":
                    target = console.attach(form.get("request_id", ""), form.get("capability_id", ""))
                    console.flash.append(f"Attach signed: {target.name}")
                elif path == "/accept":
                    console.sign("CRITIQUE", {"target_event_id": form["event_id"], "verdict": "accept",
                                              "evidence_type": "founder_judgment",
                                              "text": "accepted in the GREG console after review"})
                    console.flash.append("Acceptance signed.")
                elif path == "/grading/grade":
                    try:
                        _submit_grade_form(console, form)
                    except (PermissionError, ValueError) as exc:
                        return self._send(403 if isinstance(exc, PermissionError) else 400,
                                          render_grading_desk(console, error=str(exc), typed=form), owner=True)
                    return self._send(303, b"", location="/grading", owner=True)
                elif path == "/grading/graduate":
                    target = _submit_graduate_form(console, form)
                    console.flash.append(f"Graduation envelope signed and sent: {target.name}")
                    return self._send(303, b"", location="/grading", owner=True)
                elif path == "/body":
                    kind = {"pause": "BODY_PAUSE", "resume": "BODY_RESUME"}[form["mode"]]
                    console.sign(kind, {})
                    console.flash.append(f"Signed {kind.replace('_', ' ').lower()} sent.")
                elif path == "/lifecycle":
                    state = {"pause": "PAUSED", "resume": "ACTIVE", "revoke": "ABANDONED"}[form["action"]]
                    console.sign("LIFECYCLE", {"mission_id": form["mission_id"], "state": state,
                                               "reason": "founder decision in Mission Control"})
                    console.flash.append(f"Signed: mission {form['mission_id']} -> {state}.")
                elif path == "/stop":
                    if form.get("mode") == "local":
                        console.layout.stop_file.touch()
                        console.flash.append("STOP file written; the body exits at its next check.")
                    else:
                        console.sign("BODY_STOP", {})
                        console.flash.append("Signed stop sent.")
                else:
                    return self._send(404, b"not found")
            except PermissionError as exc:
                return self._send(403, str(exc).encode())
            except (KeyError, ValueError) as exc:
                return self._send(400, f"{type(exc).__name__}: {exc}".encode()[:500])
            return self._send(303, b"", location="/", owner=True)
    return Handler


def serve(console: Console, *, port: int = 8766, ready=None) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(console))
    if ready is not None:
        ready(server)
    return server
