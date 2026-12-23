"""The phone path, end to end with real processes and a real browser engine.

supervisord keeps the body alive; `greg serve` is its own process; Chromium, emulating an
iPhone viewport, runs the actual phone page, which generates a non-extractable Ed25519 key.
The founder delegates that key from the CLI. The approval and the stop then come from taps
on the page. Nothing is simulated except the founder key (per test) and the browser engine
(Chromium stands in for iOS Safari, which is not available here).
"""
from contextlib import contextmanager
import json
import os
import signal
import socket
import subprocess
import sys

import pytest

from greg import service
from greg.founder import accepted_body
from tests.browser_requirement import chromium_path, playwright_api, require_browser
from tests.integration.test_greg_body_supervised import (ROOT, SUPERVISORD, events, greg, heartbeat,
                                                         supervisor_endpoint, wait_for)

playwright = playwright_api()
CHROMIUM = chromium_path()
pytestmark = pytest.mark.skipif(SUPERVISORD is None, reason="needs supervisord (requirements-dev)")


@pytest.fixture(autouse=True)
def _a_real_browser():
    """A skip without Playwright or Chromium, a failure under GREG_REQUIRE_BROWSER=1 (tests/browser_requirement.py)."""
    require_browser(playwright, CHROMIUM, "the phone page runs in Chromium")


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def _supervised_body(tmp_path):
    """A supervised Body (tick 0.3 s) and its own `greg serve`; yields (home, founder key, supervisord.conf, port)."""
    home, key = tmp_path / "body", tmp_path / "founder.pem"
    greg(home, "init", "--read-root", str(tmp_path))
    greg(home, "founder", "enroll", "--pubkey",
         greg(home, "founder", "keygen", "--key", str(key), "--no-passphrase").stdout.strip())
    (home / "logs").mkdir(exist_ok=True)
    conf = tmp_path / "supervisord.conf"
    endpoint, ctl = supervisor_endpoint(tmp_path)
    conf.write_text(
        f"[supervisord]\nnodaemon=true\nlogfile={tmp_path / 'sd.log'}\npidfile={tmp_path / 'sd.pid'}\n"
        + endpoint +
        "[rpcinterface:supervisor]\nsupervisor.rpcinterface_factory = supervisor.rpcinterface:make_main_rpcinterface\n"
        + ctl + service.supervisord_program(home, tick_seconds=0.3))
    port = _free_port()
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    supervisor = subprocess.Popen(["supervisord", "-c", str(conf)], cwd=ROOT,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    server = subprocess.Popen([sys.executable, "-m", "greg", "--home", str(home), "serve", "--port", str(port)],
                              cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        wait_for(lambda: heartbeat(home)["state"] == "RUNNING", what="body start")
        yield home, key, conf, port
    finally:
        server.send_signal(signal.SIGTERM)
        server.wait(timeout=10)
        supervisor.send_signal(signal.SIGTERM)
        try:
            supervisor.wait(timeout=20)
        except subprocess.TimeoutExpired:
            supervisor.kill()


def test_phone_page_approves_a_real_decision_and_stops_the_body(tmp_path):
    with _supervised_body(tmp_path) as (home, key, conf, port):
        with playwright.sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=CHROMIUM)
            page = browser.new_context(**pw.devices["iPhone 13"]).new_page()
            page.on("dialog", lambda dialog: dialog.accept())
            wait_for(lambda: _open(page, port), what="phone page served")
            page.wait_for_selector("body[data-ready=true]", timeout=20000)
            public_hex = page.text_content("#pubkey").strip()
            # The private key exists only inside the browser and cannot be exported.
            exported = page.evaluate("""async () => { const db = await new Promise(r => { const q = indexedDB.open('greg-phone', 1); q.onsuccess = () => r(q.result); });
                const k = await new Promise(r => { const g = db.transaction('keys').objectStore('keys').get('device'); g.onsuccess = () => r(g.result); });
                if (!k || !(k.privateKey instanceof CryptoKey)) return {present: false};
                let exported = true; try { await crypto.subtle.exportKey('pkcs8', k.privateKey); } catch (e) { exported = false; }
                return {present: true, type: k.privateKey.type, extractable: k.privateKey.extractable, exported,
                        algorithm: k.privateKey.algorithm.name, public_matches: k.publicHex}; }""")
            assert exported == {"present": True, "type": "private", "extractable": False, "exported": False,
                                "algorithm": "Ed25519", "public_matches": public_hex} and len(public_hex) == 64
            assert "Not authorized" in page.inner_text("#state")  # an unknown phone reads nothing

            greg(home, "device", "enroll", "--pubkey", public_hex, "--label", "iphone", "--key", str(key),
                 "--no-passphrase")
            wait_for(lambda: events(home, "device.enrolled"), what="device delegation")
            greg(home, "mission", "new", "workspace-note", "--text", "approved from my phone",
                 "--must-contain", "phone", "--key", str(key), "--no-passphrase")
            request = wait_for(lambda: events(home, "decision.requested"), what="approval boundary")[0]
            note = home.resolve() / "workspace" / "m_first-note" / "note.txt"
            assert not note.exists()

            page.click("#refresh")
            card = f"article[data-request-id='{request['request_id']}']"
            page.wait_for_selector(card, timeout=20000)
            page.fill(f"{card} input", "aprobado desde el teléfono ✓")
            page.click(f"{card} button.approve")
            try:
                appraisal = wait_for(lambda: events(home, "mission.appraised"), what="closure appraisal")[0]
            except AssertionError as exc:
                raise AssertionError(f"{exc}; page says {page.text_content('#note')!r}; "
                                     f"rejected={events(home, 'command.rejected')}; "
                                     f"inbox={sorted(p.name for p in (home / 'inbox').glob('*.json'))}; "
                                     f"rejected_bodies={[json.loads(p.read_text())['body'] for p in (home / 'inbox' / 'rejected').glob('*.json')]}; "
                                     f"requests={[(r['request_id'], r['kind']) for r in events(home, 'decision.requested')]}; "
                                     f"answered={events(home, 'decision.answered')}") from None
            assert appraisal["verdict"] == "VERIFIED", appraisal["findings"]
            assert note.read_text() == "approved from my phone"
            decision = [e for e in events(home, "command.accepted") if e["kind"] == "DECISION"]
            assert decision[0]["signer"] == "device:iphone" and decision[0]["channel"] == "inbox"
            # the signed body lives in the record's envelope since e166308c (stored once); accepted_body reads it
            assert "teléfono" in accepted_body(decision[0])["reason"]

            page.click("#refresh")
            page.wait_for_function("document.querySelector('#who').textContent.includes('device:iphone')")
            page.click("#stop")
            wait_for(lambda: heartbeat(home)["state"] == "STOPPED", what="stop from the phone")
            stops = [e for e in events(home, "command.accepted") if e["kind"] == "BODY_STOP"]
            assert stops and stops[0]["signer"] == "device:iphone"
            browser.close()
        ctl = subprocess.run(["supervisorctl", "-c", str(conf), "status"], capture_output=True, text=True)
        assert "EXITED" in ctl.stdout  # a stop from the phone is honored by the supervisor: no restart
        if os.environ.get("GREG_RECORD_EVIDENCE"):
            out = ROOT / "tests" / "evidence" / "greg-body"
            (out / "phone-e2e-summary.json").write_text(json.dumps({
                "browser": "Chromium (iPhone 13 emulation), not iOS Safari", "chromium": CHROMIUM,
                "device_enrolled": events(home, "device.enrolled"), "decision": decision, "stop": stops,
                "appraisal": appraisal, "private_key_export": exported, "supervisor": ctl.stdout.strip(),
                "founder_key": "per-test Ed25519 key; NOT Alfonso"}, indent=1, ensure_ascii=False))


def test_closing_the_phone_after_its_approval_does_not_stall_the_mission(tmp_path):
    """Acceptance A.G5 (Mission A R7 and R8 on the phone surface). The phone-delegated key answers the real
    approval boundary, then the whole phone UI closes: the page, its browser context and the browser process. The
    body is frozen (SIGSTOP) from before the tap until after the close, so everything it does with that answer it
    does with no phone open. It then pursues the goal unattended to a VERIFIED closure. Reopening the phone's profile
    finds the same delegated key, which reads the result and stops the body."""
    with _supervised_body(tmp_path) as (home, key, conf, port):
        profile = tmp_path / "phone-profile"           # the phone's own storage: its key outlives a closed page
        with playwright.sync_playwright() as pw:
            phone = _phone(pw, profile)
            page = phone.new_page()
            page.on("dialog", lambda dialog: dialog.accept())
            wait_for(lambda: _open(page, port), what="phone page served")
            page.wait_for_selector("body[data-ready=true]", timeout=20000)
            public_hex = page.text_content("#pubkey").strip()
            greg(home, "device", "enroll", "--pubkey", public_hex, "--label", "iphone", "--key", str(key),
                 "--no-passphrase")
            wait_for(lambda: events(home, "device.enrolled"), what="device delegation")
            greg(home, "mission", "new", "workspace-note", "--text", "finished after the phone closed",
                 "--must-contain", "phone", "--key", str(key), "--no-passphrase")
            request = wait_for(lambda: events(home, "decision.requested"), what="approval boundary")[0]
            note = home.resolve() / "workspace" / "m_first-note" / "note.txt"

            body_pid = heartbeat(home)["pid"]
            os.kill(body_pid, signal.SIGSTOP)              # the body acts on nothing until the phone is gone
            try:
                page.click("#refresh")
                card = f"article[data-request-id='{request['request_id']}']"
                page.wait_for_selector(card, timeout=20000)
                page.click(f"{card} button.approve")
                wait_for(lambda: "delivered" in page.text_content("#note"), what="the phone delivered its answer")
                page.close()
                phone.close()                              # every page, the context and the browser process
                assert not note.exists()
                assert not events(home, "decision.answered") and not events(home, "mission.appraised")
                assert len(list((home / "inbox").glob("*.json"))) == 1     # the signed answer waits in the inbox
            finally:
                os.kill(body_pid, signal.SIGCONT)

            appraisal = wait_for(lambda: events(home, "mission.appraised"), what="closure with no phone open")[0]
            assert appraisal["verdict"] == "VERIFIED", appraisal["findings"]
            assert note.read_text() == "finished after the phone closed"
            assert heartbeat(home)["pid"] == body_pid and heartbeat(home)["state"] == "RUNNING"
            decision = [e for e in events(home, "command.accepted") if e["kind"] == "DECISION"]
            assert len(decision) == 1 and decision[0]["signer"] == "device:iphone"
            assert len(events(home, "decision.requested")) == 1          # never re-asked while it waited

            phone = _phone(pw, profile)
            page = phone.new_page()
            page.on("dialog", lambda dialog: dialog.accept())
            wait_for(lambda: _open(page, port), what="phone page reopened")
            page.wait_for_selector("body[data-ready=true]", timeout=20000)
            assert page.text_content("#pubkey").strip() == public_hex   # the same delegated key, not a new one
            wait_for(lambda: "device:iphone" in page.text_content("#who"), what="the reopened phone signed in")
            page.click("#stop")
            wait_for(lambda: heartbeat(home)["state"] == "STOPPED", what="stop from the reopened phone")
            stops = [e for e in events(home, "command.accepted") if e["kind"] == "BODY_STOP"]
            assert stops and stops[0]["signer"] == "device:iphone"
            phone.close()


def _phone(pw, profile):
    """Chromium with an iPhone 13 profile whose storage (IndexedDB, where the page keeps its key) lives in ``profile``."""
    device = {k: v for k, v in pw.devices["iPhone 13"].items() if k != "default_browser_type"}
    return pw.chromium.launch_persistent_context(str(profile), executable_path=CHROMIUM, **device)


def _open(page, port):
    try:
        page.goto(f"http://127.0.0.1:{port}/", timeout=3000)
        return True
    except Exception:
        return False
