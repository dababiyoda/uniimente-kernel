"""GREG remote channel: the phone reaches the body without becoming a second authority.

    iPhone (Safari, non-extractable Ed25519 device key)
        -> HTTPS on the tailnet (Tailscale Serve terminates TLS on the Mac)
        -> greg serve on 127.0.0.1 (this module)
        -> signed envelope dropped into the body inbox
        -> the body re-verifies, applies, records

What this server is allowed to do, and nothing else:

* serve the static phone client;
* answer reads (status, decisions, VEPMC) from the ledger opened READ-ONLY, and
  only for a request signed by the founder key or a delegated, unexpired device key
  that no founder revocation waiting in the inbox names (a device key is refused
  outright while the ledger ends inside a record not yet complete: it may be the
  key's revocation);
* accept a signed command envelope, pre-verify it (so unauthenticated traffic
  cannot flood the inbox), and drop it atomically into the inbox;
* answer ``/api/alerts`` with the founder alert policy below.

Founder alerts (directive section 28, "receive alerts"). One policy, ``alerts()``, derives the
alerts from what the body has recorded (its ledger read-only, plus the heartbeat and the
STOP/PAUSE files in its home). Both surfaces call that one function: the phone reads it over the
same signed read as status, and the local desktop gets it from ``python -m greg.remote alerts
--notify``, which hands each new alert to the platform notifier (``notify-send`` on Linux and
ChromeOS, ``osascript`` on macOS). An alert is information, never a command: nothing here answers,
lifts or grants anything. An alert's id depends only on what raised it, so both surfaces agree on
it, a client that was closed sees every alert still standing when it opens again, and an alert
clears when its cause clears in the record.

It never opens the ledger for writing, never holds a private key, never issues a
grant and never decides anything. The body verifies every command again. It binds
to loopback only: the supported off-machine route is an authenticated TLS proxy
on the same machine (``tailscale serve --bg --https=443 http://127.0.0.1:8765``),
because WebCrypto requires a secure context and the tailnet admits only
Alfonso's enrolled devices.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
from greg import untrusted_json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import threading

from events.spine import EventSpine
from greg import asks
from greg.body import (BREAKER, Layout, arrival_name, body_pauses, consumed_nonces, device_delegations, inbox_stamp,
                       observe, pending_revocations, revocation_candidates, status)
from greg.founder import FounderAuthError, FounderVerifier, instant
from greg.journal import Journal
from provenance.ledger import EvidenceLedger

PHONE = Path(__file__).resolve().parent / "phone"
ASSETS = {"/": ("index.html", "text/html; charset=utf-8"),
          "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/core.js": ("core.js", "text/javascript; charset=utf-8")}
MAX_COMMAND_BYTES = 64 * 1024
MAX_PENDING = 100
_DELIVERY = threading.Lock()          # one delivery at a time, so the bound and the duplicate check hold together
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'self' "
                               "'unsafe-inline'; img-src 'self' data:; base-uri 'none'; form-action 'none'; "
                               "frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
    "Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Resource-Policy": "same-origin",
}


class RemoteError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


UNREADABLE = "the body's history cannot be read right now; run greg status on the body's computer"
DEVICE_WAITS = ("the body's history ends with a record that is not complete yet, which may change what this device "
                "key may do; device keys are refused until it is complete. Try again shortly; if this persists, the "
                "body must be restarted on its computer")


class _Reader:
    """A read-only view of the body's ledger for one request (revocation is immediate).

    The body is usually running while this reads, and its last line may be one it is still writing: the kernel
    grows the file a page at a time while it copies one write, so the file can end inside that line. The line was
    never acknowledged, so it is left out (``tail="ignore"``), as every other observer of a running body does
    (greg.body.observe), and ``torn`` says it was there. Each request reads again, so what this request did not see
    yet the next one does: a delegation or a key enrolled by that line verifies on the next read, a command accepted
    by it shows in the next /api/commands, and a replayed nonce it spends is refused by the body, which verifies
    every command again.

    That line may be a revocation, and when a crash tore it, it never completes: the body records it again only
    when it restarts. So while ``torn``, ``handle`` refuses every device key (DEVICE_WAITS) and serves only the
    founder key, whose status shows the incomplete line. A revocation still waiting in the inbox counts as well:
    the founder's DEVICE_REVOKE files there are read before the ledger (greg.body.pending_revocations), so a
    revocation the body records between the two reads is in one or the other, and the key it names verifies
    nothing. A complete line that is not a record is still corruption: the read is refused with 503 and a fixed
    message, never the ledger's own text (it names paths on the body's computer)."""

    def __init__(self, home: Path, *, now: datetime):
        self.layout = Layout(home)
        self.config = self.layout.read_config()
        self.now = now

    def __enter__(self):
        # Read first: a revocation file is moved out of the inbox only after its record is acknowledged.
        candidates = revocation_candidates(sorted(self.layout.inbox.glob("*.json")))
        try:
            self.ledger = EvidenceLedger(self.config["constitution_hash"], str(self.layout.ledger), read_only=True,
                                         tail="ignore")
        except (OSError, ValueError):
            raise RemoteError(503, UNREADABLE) from None
        try:
            self.journal = Journal(EventSpine(self.ledger), actor="spiffe://uniimente.internal/greg/remote-reader")
            founder = {}
            for event in self.journal.replay("founder."):
                if event.type == "greg.founder.enrolled":
                    founder[event.payload["key_id"]] = event.payload["public_key"]
                elif event.type == "greg.founder.key_rotated":
                    founder.pop(event.payload["old_key_id"], None)
                    founder[event.payload["new_key_id"]] = event.payload["new_public_key"]
            nonces = consumed_nonces(self.journal)
            devices = device_delegations(self.journal)
            settled = FounderVerifier(body_id=self.config["body_id"], enrolled=founder,
                                      seen_nonce=nonces.__contains__, devices=devices)
            self.verifier = FounderVerifier(body_id=self.config["body_id"], enrolled=founder,
                                            seen_nonce=nonces.__contains__, devices=devices,
                                            revoking=pending_revocations(candidates, settled, now=self.now))
            self.torn = self.ledger.unacknowledged_tail is not None
        except BaseException:
            self.ledger.close()        # __exit__ never runs when __enter__ raises
            raise
        return self

    def __exit__(self, *exc):
        self.ledger.close()


def handle(home: Path, method: str, path: str, headers, body: bytes, *, now: datetime | None = None):
    """Pure request handler (tested without sockets). Returns (status, content_type, bytes)."""
    now = now or datetime.now(timezone.utc)
    layout = Layout(home)
    if method == "GET" and path in ASSETS:
        name, ctype = ASSETS[path]
        return 200, ctype, (PHONE / name).read_bytes()
    if method == "GET" and path == "/api/hello":
        config = layout.read_config()
        return _json(200, {"protocol": "greg-remote-v1", "body_id": config["body_id"],
                           "server_time": now.isoformat().replace("+00:00", "Z")})
    if method == "GET" and path == "/api/alerts":
        with _Reader(home, now=now) as reader:
            try:
                principal = reader.verifier.verify_read(headers, method=method, path=path, now=now)
            except (FounderAuthError, ValueError) as exc:
                raise RemoteError(401, str(exc))
            if reader.torn and principal != "founder":
                raise RemoteError(503, DEVICE_WAITS)
        return _json(200, {"principal": principal, "policy": ALERT_POLICY,
                           "alerts": alerts(home, now=now, principal=principal)})
    if method == "GET" and path in ("/api/status", "/api/decisions", "/api/vepmc", "/api/commands"):
        with _Reader(home, now=now) as reader:
            try:
                principal = reader.verifier.verify_read(headers, method=method, path=path, now=now)
            except (FounderAuthError, ValueError) as exc:
                raise RemoteError(401, str(exc))
            if reader.torn and principal != "founder":
                raise RemoteError(503, DEVICE_WAITS)
            from greg.presentation import cognitive_summaries
            cognitive = cognitive_summaries(reader.journal) if path == "/api/status" else []
            if path == "/api/vepmc":
                from greg import metrics
                return _json(200, {"principal": principal, **metrics.vepmc(reader.journal)})
            if path == "/api/commands":
                recent = [{"kind": e.payload["kind"], "nonce": e.payload["nonce"], "signer": e.payload.get("signer"),
                           "status": "APPLIED"} for e in reader.journal.replay("command.accepted")][-20:]
                return _json(200, {"principal": principal, "recent": recent,
                                   "rejected": [{"file": e.payload["file"], "reason": e.payload["reason"]}
                                                for e in reader.journal.replay("command.rejected")][-10:]})
        full = status(home)
        # a device is offered no answer to an ask only the founder key answers: the body would refuse it
        from greg import asks
        full["decisions_required"] = asks.for_signer(full["decisions_required"], principal)
        if path == "/api/status":
            full["cognitive"] = cognitive
        data = full["decisions_required"] if path == "/api/decisions" else full
        return _json(200, {"principal": principal, "data": data})
    if method == "POST" and path == "/api/command":
        if len(body) > MAX_COMMAND_BYTES:
            raise RemoteError(413, "command too large")
        try:
            envelope = untrusted_json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):   # nested too deep is not a command either
            raise RemoteError(400, "command must be JSON")
        with _Reader(home, now=now) as reader:
            try:  # pre-verification only; the body verifies again before anything happens
                reader.verifier.verify(envelope, now=now)
                principal = reader.verifier.principal(envelope, now=now)
            except (FounderAuthError, ValueError, KeyError, TypeError) as exc:
                raise RemoteError(403, str(exc))
            if reader.torn and principal != "founder":
                raise RemoteError(503, DEVICE_WAITS)
        # The founder's commands keep their signing order; a device's is named by when it arrived here, never by the
        # issued_at the device wrote itself (greg.body.arrival_name)
        placed = inbox_stamp(envelope["issued_at"]) if principal == "founder" else arrival_name(now)
        target = _deliver(layout.inbox, envelope, placed)
        return _json(202, {"delivered_to_inbox": target.name, "signer": principal, "nonce": envelope["nonce"],
                           "note": "the body verifies and applies it; check /api/commands"})
    raise RemoteError(404, "not found")


def _deliver(inbox: Path, envelope: dict, placed: str) -> Path:
    """Put one verified command in the inbox at ``placed``, or return where the same one already waits.

    The server answers each request on its own thread. Counting and then writing without a lock let concurrent
    deliveries pass the bound together (16 at once put 9 behind a bound of 3), and a phone that resent a command
    after a lost reply queued it twice, so the body applied one and reported the other as a rejected replay.
    The lock covers this server only; the body's nonce history stays the authority on replay.
    """
    with _DELIVERY:
        waiting = sorted(inbox.glob("*.json"))
        for path in waiting:
            try:
                if untrusted_json.loads(path.read_text(encoding="utf-8")) == envelope:
                    return path
            except (OSError, ValueError, RecursionError):
                continue              # taken by the body meanwhile, or unreadable: it still counts below
        if len(waiting) >= MAX_PENDING and envelope["kind"] != "BODY_STOP":     # a backlog never blocks a stop
            raise RemoteError(429, "inbox full; the body is not keeping up")
        name = f"{placed}-remote-{envelope['kind'].lower()}-{envelope['nonce'][:8]}"
        target = inbox / f"{name}-{secrets.token_hex(4)}.json"
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(envelope))
        tmp.replace(target)
        return target
ALERT_POLICY = "greg-alerts-v1"
SILENT_AFTER = timedelta(minutes=10)      # a heartbeat older than this, on a body not stopped, is an alert
DEVICE_EXPIRY_NOTICE = timedelta(days=3)  # a phone delegation this close to expiry is an alert
REJECTION_WINDOW = timedelta(hours=24)  # a refused signed command is an alert for this long after it was refused
SEVERITIES = ("critical", "high", "notice")


def _alert(rule: str, key, severity: str, title: str, detail: str, action: str, source: str) -> dict:
    digest = hashlib.sha256(json.dumps([rule, key], sort_keys=True, default=str).encode()).hexdigest()
    return {"alert_id": f"alert-{rule}-{digest[:16]}", "rule": rule, "severity": severity, "title": title,
            "detail": detail or "", "action": action, "source": source}


def alerts(home: str | Path, *, now: datetime | None = None, principal: str = "founder") -> list[dict]:
    """The founder alert policy: every alert standing in the body's record, most severe first.

    Read-only and deterministic for a given record and ``now``. ``principal`` only changes what a decision alert
    says (a delegated device is told when an ask needs the founder key), never which alerts exist."""
    now = now or datetime.now(timezone.utc)
    layout = Layout(home)
    full = status(home)
    out: list[dict] = []
    beat = full.get("heartbeat") or full.get("background")
    if full.get("state") == "NEVER_STARTED" or not layout.ledger.exists():
        return [_alert("never_started", full.get("body_id"), "notice", "GREG has never started",
                       "The body has no history yet.", "start it on the body's computer (greg start)", "home")]
    security = full["security"]
    if not security["chain_verified"]:
        out.extend([_alert("chain_broken", security.get("chain"), "critical", "History chain does not verify",
                          f"The ledger's hash chain failed verification: {security.get('chain')}",
                          "stop using this body's record until it is restored from a verified copy", "ledger")])
    if security.get("crash_loop_hold"):
        out.extend([_alert("crash_loop_hold", security["crash_loop_hold"], "critical", "GREG is held after repeated "
                          "crashes", str(security["crash_loop_hold"]),
                          "read the body's error log, fix the cause, then sign BODY_RESUME", "ledger")])
    if security.get("stop_file_present"):
        out.extend([_alert("body_stopped", "STOP", "high", "GREG is stopped",
                          "A founder stop is in force; the supervisor does not restart the body.",
                          "on the body's computer, clear it with greg start", "home")])
    with observe(home, actor="spiffe://uniimente.internal/greg/alert-reader") as journal:
        pauses = body_pauses(journal, pause_file=layout.pause_file.exists())
        rejected = [e.payload for e in journal.replay("command.rejected")]
    for pause in pauses:
        if pause.get("by") == BREAKER and security.get("crash_loop_hold"):
            continue   # already the critical hold alert above
        out.extend([_alert("body_paused", pause.get("by"), "notice", "GREG is paused",
                          f"{pause.get('by')}" + (f": {pause['why']}" if pause.get("why") else ""),
                          pause.get("lifted_by", "a signed BODY_RESUME"), "ledger")])
    for ask in asks.for_signer(full.get("decisions_required", []), principal):
        if ask.get("answered"):
            continue
        out.extend([_alert("decision_required", ask["request_id"], "high",
                          f"Decision needed: {ask.get('kind')}" + (f" · {ask['mission_id']}"
                                                                  if ask.get("mission_id") else ""),
                          ask.get("why_now", ""),
                          ask.get("answer_effect") if ask.get("answerable") is False
                          else "answer it under Decisions", "ledger")])
    for fault in security.get("contained_faults") or []:
        key = fault.get("file") or [fault.get("error"), fault.get("site"), fault.get("boot_id")]
        out.extend([_alert("contained_fault", key, "high", "A fault is contained",
                          fault.get("file") or str(fault.get("error", "")), fault.get("clear_with", ""), "ledger")])
    for item in rejected:
        try:
            if now - instant(item["at"]) > REJECTION_WINDOW:
                continue   # a refusal changed nothing; it is news for a day, not a standing alert
        except (KeyError, TypeError, ValueError, FounderAuthError):
            continue
        out.extend([_alert("command_rejected", [item.get("file"), item.get("reason")], "notice",
                          "The body refused a signed command", f"{item.get('file')}: {item.get('reason')}",
                          "sign it again if you meant it; a refused command changed nothing", "ledger")])
    for device in security.get("devices") or []:
        left = instant(device["expires_at"]) - now
        if left <= DEVICE_EXPIRY_NOTICE:   # expired is a new alert, so a surface that showed "soon" shows it again
            out.extend([_alert("device_expiring", [device["device_key_id"], device["expires_at"], left <= timedelta(0)],
                              "high" if left <= timedelta(0) else "notice",
                              f"Device {device['label']} " + ("has expired" if left <= timedelta(0)
                                                              else "expires soon"),
                              f"Its delegation ends at {device['expires_at']}.",
                              "delegate it again with greg device enroll and the founder key", "ledger")])
    if beat and beat.get("state") != "STOPPED" and not security.get("stop_file_present"):
        try:
            age = now - instant(beat["at"])
        except (KeyError, TypeError, ValueError, FounderAuthError):
            age = None
        if age is not None and age > SILENT_AFTER:
            out.extend([_alert("body_silent", beat.get("at"), "high", "GREG has gone silent",
                              f"Last heartbeat {beat.get('at')} ({int(age.total_seconds() // 60)} minutes ago), "
                              f"state {beat.get('state')}.",
                              "check the body's computer is on and its supervisor is running", "heartbeat")])
    return sorted(out, key=lambda a: (SEVERITIES.index(a["severity"]), a["rule"], a["alert_id"]))


DELIVERED_FILE = "alerts-delivered.json"   # this desktop's own note of what it already showed; never the ledger


def desktop_notifier():
    """The argv builder for this machine's notifier, or None: notify-send (Linux, ChromeOS Linux), osascript (macOS)."""
    if shutil.which("notify-send"):
        return "notify-send", lambda a: ["notify-send", "--app-name=GREG",
                                         "--urgency=" + ("critical" if a["severity"] == "critical" else "normal"),
                                         "GREG: " + a["title"], (a["detail"] + "\n" + a["action"]).strip()]
    if shutil.which("osascript"):
        return "osascript", lambda a: ["osascript", "-e", "display notification " + json.dumps(
            (a["detail"] + " " + a["action"]).strip(), ensure_ascii=False) + " with title "
            + json.dumps("GREG: " + a["title"], ensure_ascii=False)]
    return None


def notify_desktop(home: str | Path, *, now: datetime | None = None) -> dict:
    """Deliver each alert this desktop has not yet shown to the local notifier, once.

    The note of what was shown is kept in the body home beside the ledger, never in it; an alert that clears is
    dropped from the note, so the same cause raised again is shown again."""
    current = alerts(home, now=now)
    note = Layout(home).home / DELIVERED_FILE
    try:
        shown = set(json.loads(note.read_text())["shown"])
    except (OSError, ValueError, KeyError, TypeError):
        shown = set()
    notifier = desktop_notifier()
    delivered, failed = [], []
    if notifier is not None:
        for alert in current:
            if alert["alert_id"] in shown:
                continue
            try:
                done = subprocess.run(notifier[1](alert), capture_output=True, timeout=15, check=False)
                ok = done.returncode == 0
            except (OSError, subprocess.SubprocessError):
                ok = False
            (delivered if ok else failed).extend([alert["alert_id"]])
        standing = {a["alert_id"] for a in current}
        keep = sorted((shown & standing) | set(delivered))
        tmp = note.with_suffix(".tmp")
        tmp.write_text(json.dumps({"policy": ALERT_POLICY, "shown": keep}))
        os.chmod(tmp, 0o600)
        tmp.replace(note)
    return {"policy": ALERT_POLICY, "notifier": notifier[0] if notifier else None, "alerts": current,
            "delivered": delivered, "failed": failed,
            **({} if notifier else {"note": "no desktop notifier found (notify-send or osascript); printed only"})}


def _json(status_code: int, data) -> tuple[int, str, bytes]:
    return status_code, "application/json", json.dumps(data, default=str).encode("utf-8")


def make_server(home: str | Path, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    if not ipaddress.ip_address(host).is_loopback:
        raise ValueError("greg serve binds to loopback only; expose it through an authenticated TLS proxy "
                         "such as `tailscale serve`")
    home = Path(home).expanduser().resolve()

    class Handler(BaseHTTPRequestHandler):
        server_version = "greg-remote/1"
        sys_version = ""

        def _reply(self, code, ctype, payload):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(payload)))
            for k, v in SECURITY_HEADERS.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(payload)

        def _run(self, method):
            # Every request gets an HTTP answer: an error handle() did not expect becomes 500 with a fixed message
            # (the phone never sees exception text or paths), never a connection dropped without a response.
            try:
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = -1
                if length < 0:
                    raise RemoteError(400, "invalid Content-Length")
                if length > MAX_COMMAND_BYTES:
                    raise RemoteError(413, "command too large")
                body = self.rfile.read(length) if length else b""
                reply = handle(home, method, self.path.split("?")[0], self.headers, body)
            except RemoteError as exc:
                reply = _json(exc.status, {"error": str(exc)})
            except Exception as exc:
                # The body's own computer gets the exception's type only: its text may carry request data.
                sys.stderr.write(f"greg serve: {type(exc).__name__} answering {method} {self.path.split('?')[0]}\n")
                reply = _json(500, {"error": "internal error; see the greg serve log on the body's computer"})
            self._reply(*reply)

        def do_GET(self):
            self._run("GET")

        def do_POST(self):
            self._run("POST")

        def log_message(self, fmt, *args):  # no request logging of signatures or bodies
            pass

    return ThreadingHTTPServer((host, port), Handler)


def serve(home: str | Path, host: str = "127.0.0.1", port: int = 8765) -> int:
    server = make_server(home, host, port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def main(argv=None) -> int:
    """``python -m greg.remote alerts [--home H] [--notify] [--watch SECONDS]``: the desktop end of the alert policy."""
    import argparse
    import time

    from greg.cli import DEFAULT_HOME
    parser = argparse.ArgumentParser(prog="python -m greg.remote")
    sub = parser.add_subparsers(dest="cmd", required=True)
    cmd = sub.add_parser("alerts", help="print the founder alerts; --notify shows new ones on this desktop")
    cmd.add_argument("--home", default=DEFAULT_HOME)
    cmd.add_argument("--notify", action="store_true", help="hand each alert not yet shown to the desktop notifier")
    cmd.add_argument("--watch", type=float, default=0, help="repeat every SECONDS (0: once)")
    args = parser.parse_args(argv)
    while True:
        result = notify_desktop(args.home) if args.notify else {"policy": ALERT_POLICY, "alerts": alerts(args.home)}
        print(json.dumps(result, indent=1, default=str), flush=True)
        if not args.watch:
            return 0
        time.sleep(args.watch)


if __name__ == "__main__":
    raise SystemExit(main())
