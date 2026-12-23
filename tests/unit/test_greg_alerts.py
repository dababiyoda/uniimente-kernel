"""Founder alerts (directive section 28, "receive alerts"; unit S28-A).

One ledger-derived alert policy (greg/remote.py ``alerts``) delivered to two surfaces: the phone, over the same
signed read as status, and the local desktop, through the platform notifier. Each test runs a real Body with its
real ledger in-process; the desktop delivery runs the real ``python -m greg.remote alerts --notify`` process
against a notifier on PATH, and the phone test runs the real phone page code against a real HTTP server.
Every founder and device key here is a per-test key, none of them Alfonso's.
"""
import json
import os
import shutil
import subprocess
import sys
import threading
from datetime import timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from greg import remote
from greg.founder import public_bytes, sign_command, sign_read, stamp
from tests.greg_fixtures import (
    Clock,
    drop,
    make_body,
    mission,
    note_check,
    workspace,
    write_strategy,
)
from tests.unit.test_greg_missions import run, submit

ROOT = Path(__file__).resolve().parents[2]
PHONE_KINDS = ["DECISION", "CRITIQUE", "BODY_PAUSE", "BODY_RESUME", "BODY_STOP"]


def _enroll(home, key, body_id, clock, public_hex, days=30):
    submit(home, key, body_id, "DEVICE_ENROLL", {"public_key": public_hex, "label": "phone", "kinds": PHONE_KINDS,
                                                 "expires_at": stamp(clock.now + timedelta(days=days))})
    run(home, clock, ticks=1)


def _body_with_phone(tmp_path, days=30):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    phone = Ed25519PrivateKey.generate()
    _enroll(home, key, body_id, clock, public_bytes(phone.public_key()).hex(), days=days)
    return home, key, body_id, phone, clock


def _ask_for_approval(home, key, body_id, clock):
    note = workspace(home, "m:alert") / "n.txt"
    submit(home, key, body_id, "MISSION", mission(
        "m:alert", checks=[note_check("n", note, "approved")],
        strategies=[write_strategy("w", "n.txt", "approved", ["n"])],
        capabilities=["fs.read"], ceiling="read_only"))   # the write is outside the cone: it needs a decision
    _, requests = run(home, clock, ticks=3)
    assert [r["kind"] for r in requests] == ["APPROVAL"]
    return requests[0]["request_id"]


def _rules(alerts):
    return sorted(a["rule"] for a in alerts)


def test_one_alert_policy_derives_alerts_from_the_record_and_clears_them(tmp_path):
    home, key, body_id, phone, clock = _body_with_phone(tmp_path)
    assert remote.alerts(home, now=clock.now) == []                  # a quiet body raises nothing
    ledger = home / "ledger.jsonl"
    request_id = _ask_for_approval(home, key, body_id, clock)
    before = ledger.read_bytes()
    first = remote.alerts(home, now=clock.now)
    assert [a["rule"] for a in first] == ["decision_required"] and first[0]["severity"] == "high"
    assert first == remote.alerts(home, now=clock.now)               # deterministic: the same record, the same ids
    assert ledger.read_bytes() == before                             # deriving alerts never writes history

    # Answered from the phone: the alert clears because its cause cleared in the record.
    drop(home, sign_command(phone, "DECISION", {"request_id": request_id, "answer": "approve", "reason": "ok"},
                            body_id=body_id, now=clock.now))
    run(home, clock, ticks=4)
    assert "decision_required" not in _rules(remote.alerts(home, now=clock.now))

    # A signed pause, a founder stop file and a silent heartbeat each raise their own alert.
    drop(home, sign_command(phone, "BODY_PAUSE", {}, body_id=body_id, now=clock.now))
    run(home, clock, ticks=1)
    assert "body_paused" in _rules(remote.alerts(home, now=clock.now))
    (home / "heartbeat.json").write_text(json.dumps({"at": stamp(clock.now), "state": "RUNNING"}))
    assert "body_silent" not in _rules(remote.alerts(home, now=clock.now + timedelta(minutes=5)))
    assert "body_silent" in _rules(remote.alerts(home, now=clock.now + timedelta(minutes=30)))
    (home / "STOP").write_text("founder stop")
    stopped = remote.alerts(home, now=clock.now + timedelta(minutes=30))
    assert "body_stopped" in _rules(stopped) and "body_silent" not in _rules(stopped)   # a stopped body is not silent

    # A refused signed command is news for a day; a phone delegation close to expiry is flagged.
    stranger = Ed25519PrivateKey.generate()
    drop(home, sign_command(stranger, "BODY_RESUME", {}, body_id=body_id, now=clock.now))
    (home / "STOP").unlink()
    run(home, clock, ticks=1)
    assert "command_rejected" in _rules(remote.alerts(home, now=clock.now))
    assert "command_rejected" not in _rules(remote.alerts(home, now=clock.now + timedelta(days=2)))
    assert "device_expiring" in _rules(remote.alerts(home, now=clock.now + timedelta(days=28)))
    soon, gone = ([a for a in remote.alerts(home, now=clock.now + timedelta(days=d)) if a["rule"] == "device_expiring"]
                  for d in (28, 31))
    assert [a["severity"] for a in soon + gone] == ["notice", "high"]
    assert soon[0]["alert_id"] != gone[0]["alert_id"]                # expiring, then expired: each is shown once
    ranked = remote.alerts(home, now=clock.now + timedelta(days=28))
    assert [remote.SEVERITIES.index(a["severity"]) for a in ranked] == sorted(
        remote.SEVERITIES.index(a["severity"]) for a in ranked)     # most severe first


def test_the_phone_receives_the_same_alerts_over_a_signed_read(tmp_path):
    home, key, body_id, phone, clock = _body_with_phone(tmp_path)
    _ask_for_approval(home, key, body_id, clock)
    before = (home / "ledger.jsonl").read_bytes()
    with pytest.raises(remote.RemoteError) as unsigned:
        remote.handle(home, "GET", "/api/alerts", {}, b"", now=clock.now)
    assert unsigned.value.status == 401
    stranger = Ed25519PrivateKey.generate()
    with pytest.raises(remote.RemoteError):
        remote.handle(home, "GET", "/api/alerts",
                      sign_read(stranger, body_id=body_id, method="GET", path="/api/alerts", now=clock.now), b"",
                      now=clock.now)
    for signer, principal in ((phone, "device:phone"), (key, "founder")):
        headers = sign_read(signer, body_id=body_id, method="GET", path="/api/alerts", now=clock.now)
        code, ctype, payload = remote.handle(home, "GET", "/api/alerts", headers, b"", now=clock.now)
        data = json.loads(payload)
        assert code == 200 and ctype == "application/json" and data["principal"] == principal
        assert data["policy"] == remote.ALERT_POLICY
        assert data["alerts"] == remote.alerts(home, now=clock.now, principal=principal)
        assert [a["rule"] for a in data["alerts"]] == ["decision_required"]
    assert (home / "ledger.jsonl").read_bytes() == before            # the server never writes history


def _fake_notifier(tmp_path):
    """A notify-send on PATH that records each call: the real subprocess path, minus a desktop session."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "notified.jsonl"
    script = bin_dir / "notify-send"
    script.write_text(f"#!{sys.executable}\nimport json, sys\n"
                      f"open({str(calls)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n")
    script.chmod(0o755)
    return bin_dir, calls


def _notified(calls):
    return [json.loads(line) for line in calls.read_text().splitlines()] if calls.exists() else []


def test_the_desktop_gets_each_new_alert_once_through_the_platform_notifier(tmp_path):
    home, key, body_id, _phone, clock = _body_with_phone(tmp_path)
    _ask_for_approval(home, key, body_id, clock)
    bin_dir, calls = _fake_notifier(tmp_path)
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}", "PYTHONPATH": str(ROOT)}
    before = (home / "ledger.jsonl").read_bytes()

    def desktop():
        out = subprocess.run([sys.executable, "-m", "greg.remote", "alerts", "--home", str(home), "--notify"],
                             cwd=ROOT, env=env, capture_output=True, text=True, timeout=120, check=False)
        assert out.returncode == 0, out.stderr
        return json.loads(out.stdout)

    first = desktop()
    assert first["notifier"] == "notify-send" and [a["rule"] for a in first["alerts"]] == ["decision_required"]
    assert first["delivered"] == [first["alerts"][0]["alert_id"]] and not first["failed"]
    shown = _notified(calls)
    assert len(shown) == 1 and shown[0][0] == "--app-name=GREG" and shown[0][2].startswith("GREG: Decision needed")
    assert desktop()["delivered"] == [] and len(_notified(calls)) == 1   # shown once, not on every poll

    (home / "STOP").write_text("founder stop")                         # a new cause: one more notification
    third = desktop()
    assert len(third["delivered"]) == 1 and len(_notified(calls)) == 2
    assert _notified(calls)[1][2] == "GREG: GREG is stopped"
    assert (home / "ledger.jsonl").read_bytes() == before             # the desktop never writes history
    assert json.loads((home / remote.DELIVERED_FILE).read_text())["shown"] == sorted(
        a["alert_id"] for a in third["alerts"])


def test_without_a_notifier_the_desktop_prints_and_remembers_nothing(tmp_path, monkeypatch):
    home, key, body_id, _phone, clock = _body_with_phone(tmp_path)
    _ask_for_approval(home, key, body_id, clock)
    monkeypatch.setattr(remote.shutil, "which", lambda name: None)
    result = remote.notify_desktop(home, now=clock.now)
    assert result["notifier"] is None and result["delivered"] == [] and "no desktop notifier" in result["note"]
    assert [a["rule"] for a in result["alerts"]] == ["decision_required"]
    assert not (home / remote.DELIVERED_FILE).exists()               # shown nowhere, so nothing marked shown


def _node_major():
    try:
        return int(subprocess.run(["node", "--version"], capture_output=True, text=True, check=False).stdout.strip()
                   .lstrip("v").split(".")[0])
    except (OSError, ValueError):
        return 0


HARNESS = r"""
// The phone page's own app.js and core.js, run in node with a minimal DOM, IndexedDB, localStorage and
// Notification in place of Safari's. fetch goes to the real `greg serve` handler over HTTP.
import { readFileSync } from "node:fs";
import { createInterface } from "node:readline";
const [base, appjs, indexHtml] = process.argv.slice(2);
const ids = new Map();
class El {
  constructor(tag) { this.tagName = tag; this.children = []; this.textContent = ""; this.dataset = {}; this.className = ""; this.parent = null; }
  append(...c) { for (const x of c) { x.parent = this; this.children.push(x); } }
  replaceChildren(...c) { this.children = []; this.append(...c); }
  after(...c) { const p = this.parent; const i = p.children.indexOf(this); for (const x of c) x.parent = p; p.children.splice(i + 1, 0, ...c); }
  setAttribute() {}
  get id() { return this._id; } set id(v) { this._id = v; ids.set(v, this); }
  text() { return [this.textContent, ...this.children.map((c) => c.text())].filter(Boolean).join(" "); }
}
const root = new El("body");
for (const m of readFileSync(indexHtml, "utf8").matchAll(/id="([^"]+)"/g)) { const e = new El("div"); e.id = m[1]; root.append(e); }
globalThis.document = { getElementById: (id) => ids.get(id) || null, createElement: (t) => new El(t), body: { dataset: {} }, title: "" };
const stores = new Map();
globalThis.indexedDB = { open() { const req = {}; setTimeout(() => {
  req.result = { createObjectStore(n) { stores.set(n, stores.get(n) || new Map()); },
    transaction(n) { if (!stores.has(n)) stores.set(n, new Map()); const tx = { objectStore: () => ({
      get(k) { const r = {}; setTimeout(() => { r.result = stores.get(n).get(k); r.onsuccess && r.onsuccess(); }); return r; },
      put(v, k) { stores.get(n).set(k, v); setTimeout(() => tx.oncomplete && tx.oncomplete()); } }) }; return tx; } };
  req.onupgradeneeded && req.onupgradeneeded(); req.onsuccess && req.onsuccess(); }); return req; } };
const local = new Map();
globalThis.localStorage = { getItem: (k) => (local.has(k) ? local.get(k) : null), setItem: (k, v) => local.set(k, String(v)) };
const notified = [];
globalThis.Notification = class { static permission = "granted"; constructor(title, opts) { notified.push({ title, tag: opts.tag }); } };
globalThis.confirm = () => true;
const realFetch = globalThis.fetch;
let fetched = [];
globalThis.fetch = (u, o) => { fetched.push(String(u)); return realFetch(new URL(u, base), o); };
const timers = [];   // the page's poll, run on "tick" instead of after 60 s
globalThis.setInterval = (f, ms) => { timers.push({ f, ms }); return timers.length; };
await import(appjs);
while (document.body.dataset.ready !== "true" || !ids.get("state").textContent) await new Promise((r) => setTimeout(r, 20));
const lines = createInterface({ input: process.stdin })[Symbol.asyncIterator]();
const report = () => ({ pubkey: ids.get("pubkey").textContent, state: ids.get("state").textContent,
  status: ids.get("alerts-status")?.textContent, title: document.title,
  alerts: (ids.get("alerts")?.children || []).map((c) => ({ id: c.dataset.alertId, text: c.text() })), notified,
  fetched, polls: timers.map((t) => t.ms) });
console.log(JSON.stringify(report()));
for (;;) {
  const { value, done } = await lines.next();
  if (done || value === "exit") break;
  fetched = [];
  if (value === "tick") { for (const t of timers) await t.f(); } else { await ids.get("refresh").onclick(); }
  console.log(JSON.stringify(report()));
}
process.exit(0);
"""


@pytest.mark.skipif(shutil.which("node") is None or _node_major() < 20, reason="needs node >= 20 (global WebCrypto)")
def test_the_phone_page_shows_the_alerts_and_notifies_each_once(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    server = remote.make_server(home, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    harness = tmp_path / "phone.mjs"
    harness.write_text(HARNESS)
    pages = tmp_path / "served"                                  # as a phone gets them: the name is filled in on serving
    pages.mkdir()
    for path, (name, _) in remote.ASSETS.items():
        (pages / name).write_bytes(remote.handle(home, "GET", path, {}, b"")[2])
    page = subprocess.Popen(["node", str(harness), f"http://127.0.0.1:{server.server_address[1]}",
                             (pages / "app.js").as_uri(), str(pages / "index.html")],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        def step(command=None):
            if command:
                page.stdin.write(command + "\n")
                page.stdin.flush()
            line = page.stdout.readline()
            assert line, page.stderr.read()
            return json.loads(line)

        unknown = step()
        assert "Not authorized" in unknown["state"] and not unknown["notified"]   # an unknown phone reads nothing
        _enroll(home, key, body_id, clock, unknown["pubkey"])
        _ask_for_approval(home, key, body_id, clock)
        seen = step("refresh")
        expected = remote.alerts(home, principal="device:phone")
        assert [a["id"] for a in seen["alerts"]] == [a["alert_id"] for a in expected]
        assert [a["rule"] for a in expected] == ["decision_required"]
        assert "Decision needed: APPROVAL" in seen["alerts"][0]["text"] and seen["title"] == "GREG (1)"
        assert seen["notified"] == [{"title": "GREG: " + expected[0]["title"], "tag": expected[0]["alert_id"]}]
        again = step("refresh")
        assert len(again["notified"]) == 1                              # a standing alert notifies once
        assert again["polls"] == [60000]
        (home / "STOP").write_text("founder stop")
        polled = step("tick")                                           # the minute's poll, with the page left open
        assert polled["fetched"] == ["/api/alerts"]                     # only alerts: decision cards are not rebuilt
        assert [n["title"] for n in polled["notified"]][1:] == ["GREG: GREG is stopped"]
        stopped = step("refresh")
        assert len(stopped["notified"]) == 2                            # the refresh after it notifies nothing new
        assert stopped["status"] == "2 alert(s) standing"
    finally:
        try:
            page.stdin.write("exit\n")
            page.stdin.flush()
        except OSError:
            pass
        try:
            page.wait(timeout=20)
        except subprocess.TimeoutExpired:
            page.kill()
        server.shutdown()
        server.server_close()


def test_an_alert_title_takes_the_one_founder_facing_name():
    import ast
    tree = ast.parse(Path(remote.__file__).read_text(encoding="utf-8"))
    titles = [ast.unparse(a) for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_alert"
              for a in n.args]
    assert sum("{NAME}" in t for t in titles) == 5 and not [t for t in titles if "'GREG" in t]
