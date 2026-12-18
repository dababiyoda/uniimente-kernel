"""The phone page shows a section-60 ask the way the founder must see it: costs, effect, uncertainty.

Real GREG code produces the asks (a compute bottleneck and a withheld plea) and the status
projection the phone reads; the real phone page (greg/phone) renders them in Chromium with an
iPhone profile. Only the transport is replaced: API reads are served from that projection
instead of through signed device reads, which tests/integration/test_greg_phone_e2e.py covers.
Chromium stands in for iOS Safari, which is not available here.
"""
import json
from pathlib import Path
from urllib.parse import unquote

import pytest

from greg import asks, compute
from greg.body import Body, status
from tests.browser_requirement import require_browser
from tests.greg_fixtures import make_body
from tests.integration.test_greg_phone_e2e import CHROMIUM, playwright


@pytest.fixture(autouse=True)
def _a_real_browser():
    """A skip without Playwright or Chromium, a failure under GREG_REQUIRE_BROWSER=1 (tests/browser_requirement.py)."""
    require_browser(playwright, CHROMIUM, "the phone page runs in Chromium")

PHONE = Path(__file__).resolve().parents[2] / "greg/phone"
TYPES = {".html": "text/html", ".js": "text/javascript"}


def _asks(tmp_path):
    home, *_ = make_body(tmp_path)
    with Body(home) as body:
        for i in range(compute.SUSTAINED_SAMPLES):
            compute.record_telemetry(body.journal, body.layout.home, telemetry={
                "at": f"2026-09-30T00:0{i}:00Z", "cores": 4, "load1": 5.0, "load_ratio": 1.25, "disk_free_ratio": 0.5,
                "memory_bytes": 1, "disk_total": 1, "disk_free": 1, "machine": "x86_64", "system": "Linux"})
        compute.recommend(body.journal)
        plea = asks.resource_request(
            request_id="req-plea", kind="RESOURCE", resource="account_access", why_now="Please, I need you",
            recommendation="grant the account", evidence={"failed_reads": 3},
            options=[{"option": "grant read access", "cost": "the account's exposure to GREG",
                      "expected_effect": "reads succeed"},
                     {"option": "do nothing", "cost": "none", "expected_effect": "the mission waits"}],
            expected_effect="reads succeed", uncertainty="3 failures observed",
            authority_requested={"spend": "none requested"}, consequence_of_no_response="the mission waits",
            created_at="2026-09-30T00:10:00Z")
        asks.record(body.journal, plea)
        asks.record(body.journal, asks.resource_request(
            request_id="req-lawyer", kind="HUMAN_WORK", resource="professional",
            why_now="strategy review needs professional.legal_review, which only a licensed professional may do",
            recommendation="arrange the review and place the deliverable", evidence={"function": "professional.legal_review"},
            options=[{"option": "engage a licensed professional you choose",
                      "cost": "their fee, unknown to GREG; you contract and pay them directly",
                      "expected_effect": "observed at the next check"},
                     {"option": "abandon", "cost": "none", "expected_effect": "the mission ends"}],
            expected_effect="the ask is withdrawn when the deliverable is observed", uncertainty="no price looked up",
            authority_requested={"spend": "none requested", "contact": "none; GREG contacts no one"},
            consequence_of_no_response="the mission waits", created_at="2026-09-30T00:11:00Z"))
    return status(home)


def test_the_phone_shows_what_each_option_costs_and_never_the_withheld_plea(tmp_path):
    st = _asks(tmp_path)
    api = {"/api/hello": {"protocol": "greg-remote-v1", "body_id": st["body_id"]},
           "/api/status": {"principal": "device:iphone", "data": st},
           "/api/decisions": {"principal": "device:iphone", "data": st["decisions_required"]},
           "/api/vepmc": {"principal": "device:iphone", "VEPMC": 0, "missions": []},
           "/api/commands": {"principal": "device:iphone", "recent": [], "rejected": []}}

    def serve(route):
        path = "/" + route.request.url.split("://", 1)[1].split("/", 1)[1].split("?")[0]
        if path in api:
            return route.fulfill(status=200, content_type="application/json", body=json.dumps(api[path]))
        name = "index.html" if path == "/" else path.lstrip("/")
        file = PHONE / name
        if file.is_file():
            return route.fulfill(status=200, content_type=TYPES[file.suffix], body=file.read_bytes())
        return route.fulfill(status=404, body="")

    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROMIUM)
        try:
            page = browser.new_context(**pw.devices["iPhone 13"]).new_page()
            page.route("http://localhost:9/**", serve)
            page.goto("http://localhost:9/")
            page.wait_for_selector("article.card", timeout=20000)
            cards = {c.get_attribute("data-request-id"): c.inner_text() for c in page.query_selector_all("article.card")}
            stop_text = page.evaluate("() => document.getElementById('stop').onclick.toString()")
        finally:
            browser.close()
    compute_card = next(text for rid, text in cards.items() if rid.startswith("req-compute-"))
    assert "metered provider price" in compute_card and "Uncertainty: prices and workload growth" in compute_card
    assert "Expected effect: missions stop queueing" in compute_card and "undefined" not in compute_card
    plea_card = cards["req-plea"]
    assert "Please, I need you" not in plea_card and "wording was withheld (emotional_manipulation)" in plea_card
    assert "the account's exposure to GREG" in plea_card                        # the facts and costs remain
    assert "on the Mac" not in stop_text                                          # Body 1 is a Chromebook
    assert "What your answer does: Your answer is only recorded; GREG contacts, hires and pays no one" in cards["req-lawyer"]
    assert "What your answer does" not in compute_card                            # only where an answer is a record


# ---- Voice (S28-C) ----
#
# S28-C: the founder speaks a question on the phone and hears the cited answer; speech stays on the phone.
#
# The real phone page (greg/phone) runs in Chromium with an iPhone profile. The platform speech objects are
# replaced by recording stand-ins, because the effect under test is which of them the page is willing to use:
# recognition only through ``SpeechRecognition`` with ``processLocally`` confirmed ``available``, never a
# recognizer that may send audio to a speech service; answers read only in a voice marked ``localService``.
# Spoken words reach GREG as the signed ``/api/question/`` read that typing uses, and voice never sends a command.
# API reads are served from fixed data, as in tests/integration/test_greg_phone_asks.py; signed device reads are
# covered by tests/integration/test_greg_phone_e2e.py.
#
# These run here because job 11 runs this file with the browser required.

ANSWER = {"known": True, "answer": [{"text": "m:brief waits on your decision req-1.", "evidence": ["e-7"]}],
          "you_can_ask": []}

# Stand-ins for the browser's speech objects. `mode` picks what this browser offers:
#   "cloud"        only a webkitSpeechRecognition with no on-device API, which may send audio to a speech service
#   "no-promise"   a SpeechRecognition whose available() says yes but which has no processLocally to set
#   "webkit:<s>"   the on-device API under the prefixed name, available(...) answering <s>
#   "ignores"      available() says yes, but setting processLocally does not take effect on the instance
#   "no-check"     processLocally exists but available() does not
#   "<state>"      SpeechRecognition.available(...) answers <state>
FAKES = """
(() => {
  const cfg = %s;
  window.__speech = {starts: [], available: [], installs: [], spoken: [], constructed: 0};
  const S = window.__speech;
  class Rec {
    constructor() { S.constructed += 1; }
    start() {
      S.starts.push({processLocally: this.processLocally, lang: this.lang});
      setTimeout(() => this.onresult({results: [[{transcript: cfg.say}]]}), 20);
    }
    stop() {}
  }
  delete window.SpeechRecognition;
  delete window.webkitSpeechRecognition;
  const prefixed = cfg.mode === "cloud" || cfg.mode.startsWith("webkit:");
  let state = ["no-promise", "ignores"].includes(cfg.mode) ? "available" : cfg.mode.replace("webkit:", "");
  if (cfg.mode === "no-check") Rec.prototype.processLocally = false;
  else if (cfg.mode === "ignores") {
    Object.defineProperty(Rec.prototype, "processLocally", {get: () => false, set: () => {}});
    Rec.available = async (o) => { S.available.push(o); return state; };
  } else if (cfg.mode !== "cloud") {
    Rec.available = async (o) => { S.available.push(o); return state; };
    Rec.install = async (o) => { S.installs.push(o); state = "available"; return true; };
    if (cfg.mode !== "no-promise") Rec.prototype.processLocally = false;
  }
  if (prefixed) window.webkitSpeechRecognition = Rec; else window.SpeechRecognition = Rec;
  window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
  Object.defineProperty(window, "speechSynthesis", {configurable: true, value: {
    getVoices: () => cfg.voices,
    speak: (u) => S.spoken.push({text: u.text, voice: u.voice && u.voice.name}),
    cancel() {},
  }});
})();
"""
LOCAL = {"name": "On-device English", "lang": "en-US", "localService": True, "default": False}
REMOTE = {"name": "Cloud English", "lang": "en-US", "localService": False, "default": True}


def _run(mode, *, voices=(LOCAL, REMOTE), say="what is m:brief waiting on", actions=()):
    asked, commands = [], []

    def serve(route):
        request = route.request
        path = "/" + request.url.split("://", 1)[1].split("/", 1)[1].split("?")[0]
        if path == "/api/command":
            commands.append(request.post_data)
            return route.fulfill(status=200, content_type="application/json", body="{}")
        if path.startswith("/api/question/"):
            asked.append(unquote(path[len("/api/question/"):]))
            return route.fulfill(status=200, content_type="application/json",
                                 body=json.dumps({"principal": "device:iphone", "data": ANSWER}))
        api = {"/api/hello": {"protocol": "greg-remote-v1", "body_id": "b-1"},
               "/api/status": {"principal": "device:iphone", "data": {"decisions_required": []}},
               "/api/decisions": {"principal": "device:iphone", "data": []},
               "/api/vepmc": {"principal": "device:iphone", "VEPMC": 0, "missions": []},
               "/api/commands": {"principal": "device:iphone", "recent": [], "rejected": []}}
        if path in api:
            return route.fulfill(status=200, content_type="application/json", body=json.dumps(api[path]))
        file = PHONE / ("index.html" if path == "/" else path.lstrip("/"))
        if file.is_file():
            return route.fulfill(status=200, content_type=TYPES[file.suffix], body=file.read_bytes())
        return route.fulfill(status=404, body="")

    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROMIUM)
        try:
            page = browser.new_context(**pw.devices["iPhone 13"]).new_page()
            page.add_init_script(FAKES % json.dumps({"mode": mode, "voices": list(voices), "say": say}))
            page.route("http://localhost:9/**", serve)
            page.goto("http://localhost:9/")
            page.wait_for_selector("body[data-ready=true]", timeout=20000)
            page.wait_for_function("() => !document.getElementById('voice').textContent.includes('checking')",
                                   timeout=10000)
            for action in actions:
                if action == "speak":
                    page.click("#speak")
                    page.wait_for_selector("#answer article.card", timeout=10000)
                    page.wait_for_timeout(100)
                elif action == "press-speak":
                    page.click("#speak")
                    page.wait_for_timeout(200)
                elif action == "install":
                    page.click("#install-speech")
                    page.wait_for_function("() => !document.getElementById('speak').disabled", timeout=10000)
            out = {"speak_disabled": page.is_disabled("#speak"), "install_hidden": page.is_hidden("#install-speech"),
                   "voice": page.inner_text("#voice"), "answer": page.inner_text("#answer"),
                   "question": page.input_value("#question"), **page.evaluate("() => window.__speech")}
        finally:
            browser.close()
    return out | {"asked": asked, "commands": commands}


def test_loading_the_page_never_asks_the_browser_about_on_device_speech():
    # On some Chromium builds SpeechRecognition.available() crashes the renderer, taking the stop control with it,
    # so the page asks only when the founder presses Speak or Install.
    out = _run("available")
    assert out["available"] == [] and out["constructed"] == 0 and not out["speak_disabled"]


@pytest.mark.parametrize("mode", ["cloud", "no-promise", "no-check", "unavailable"])
def test_voice_input_stays_off_where_the_browser_cannot_keep_speech_on_the_phone(mode):
    out = _run(mode, actions=["press-speak"] if mode == "unavailable" else ())
    assert out["speak_disabled"] and out["install_hidden"]
    assert out["constructed"] == 0 and out["starts"] == []     # no recognizer is ever created, let alone started
    assert out["voice"].startswith("Voice: off")


def test_a_spoken_question_is_recognised_on_the_phone_asked_as_a_signed_read_and_answered_aloud_locally():
    out = _run("available", actions=["speak"])
    assert out["available"] == [{"langs": ["en"], "processLocally": True}]
    assert out["starts"] == [{"processLocally": True, "lang": "en"}]
    assert out["question"] == "what is m:brief waiting on"
    assert out["asked"] == ["what is m:brief waiting on"]       # the same signed read typing uses
    assert "m:brief waits on your decision req-1." in out["answer"] and "e-7" in out["answer"]
    assert out["spoken"] == [{"text": "m:brief waits on your decision req-1.", "voice": "On-device English"}]
    assert out["commands"] == []                                # voice sends no command


def test_an_answer_is_not_read_aloud_without_an_on_device_voice():
    out = _run("available", voices=(REMOTE,), actions=["speak"])
    assert out["asked"] == ["what is m:brief waiting on"] and "req-1" in out["answer"]
    assert out["spoken"] == []
    assert "no on-device voice" in out["voice"]


def test_a_downloadable_pack_is_installed_only_when_the_founder_presses_install():
    before = _run("downloadable", actions=["press-speak"])
    assert before["speak_disabled"] and not before["install_hidden"] and before["installs"] == []
    assert before["constructed"] == 0
    after = _run("downloadable", actions=["press-speak", "install", "speak"])
    assert after["installs"] == [{"langs": ["en"], "processLocally": True}]
    assert after["starts"] == [{"processLocally": True, "lang": "en"}] and after["asked"] == ["what is m:brief waiting on"]


def test_the_prefixed_recognizer_is_used_when_it_offers_the_same_on_device_promise():
    out = _run("webkit:available", actions=["speak"])
    assert out["starts"] == [{"processLocally": True, "lang": "en"}] and out["asked"] == ["what is m:brief waiting on"]


def test_recognition_does_not_start_when_the_browser_ignores_the_on_device_setting():
    out = _run("ignores", actions=())
    assert not out["speak_disabled"]                             # available() said yes, so the button is offered
    out = _run("ignores", actions=["press-speak"])
    assert out["starts"] == [] and out["asked"] == [] and "would not keep" in out["voice"]

