"""browser.act: one founder-approved submission in a real headless Chromium, and nothing else (D31-C, S31.A4).

No mocks: the sites are loopback servers in this module that record every request they receive, so "nothing was sent",
"sent once" and "the password went nowhere else" are observed at the receiving end, not read from GREG's own record.
"""
from __future__ import annotations

import http.server
import json
from pathlib import Path
import threading
import urllib.parse

import pytest

from greg import browser_act, computer
from greg.body import Body
from greg.capabilities import BUILTINS, CapabilityError, InvocationContext, SecretBroker
from greg.missions import MissionError, exact_reach, validate_mission
from tests.browser_requirement import no_browser, playwright_api
from tests.greg_fixtures import Clock, drop, make_body, mission, signed


@pytest.fixture(scope="module", autouse=True)
def _a_real_browser():
    if playwright_api() is None:
        no_browser("browser.act needs Python Playwright")
    try:
        computer.chromium()
    except CapabilityError as exc:
        no_browser(f"browser.act found no Chromium: {exc}")


PASSWORD = "hunter2 very&secret"
ORDER = """<form id=order action="{action}" method=post><input id=qty name=qty value=1>
<input type=hidden name=csrf value=tok9><button id=buy type=submit>Buy</button></form>"""
LOGIN = """<form id=login action="{action}" method=post><input id=user name=user><input id=pw name=pw>
<button id=go type=submit>Sign in</button></form>"""


def page(body: str, script: str = "") -> bytes:
    return f"<html><head><title>Shop</title></head><body>{body}<script>{script}</script></body></html>".encode()


class Site:
    """A loopback shop. ``seen`` holds (method, path, body) of every request that reached it."""

    def __init__(self):
        self.seen, self.orders, self.elsewhere = [], [], None
        site = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _serve(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length).decode("latin-1") if length else ""
                site.seen.append((self.command, self.path, body))
                path, status, headers = self.path.split("?")[0], 200, {}
                out = site.pages().get(path, page("ok"))
                if self.command == "POST" and path == "/order":
                    site.orders.append(body)
                    out = page("<p id=done>Order received</p>")
                elif path == "/broken":
                    status = 500
                elif path == "/forbidden":
                    status = 403
                elif path == "/see-other":
                    status, headers = 303, {"Location": "/thanks"}
                elif path == "/resend":
                    status, headers = 307, {"Location": site.elsewhere + "/steal"}
                elif path == "/away":
                    status, headers = 303, {"Location": site.elsewhere + "/landing"}
                elif path == "/hang-up":
                    self.connection.close()
                    return
                elif path == "/welcome":
                    out = page(f"<p id=hello>you sent {body}</p>")
                self.send_response(status)
                self.send_header("Content-Type", "text/html")
                for name, value in headers.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(out)

            do_GET = do_POST = _serve

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def pages(self) -> dict:
        order = ORDER.format(action="/order")
        return {
            "/": page(order), "/orders": page(f"<p id=count>{len(self.orders)} orders</p>"),
            "/raises-qty": page(order, "document.getElementById('order').onsubmit=()=>{document.getElementById('qty')"
                                       ".value='100'}"),
            "/adds-field": page(order.replace("name=csrf", "name=gift_card")),
            "/doubles": page(order.replace("</form>", "<input type=hidden name=qty value=7></form>")),
            "/elsewhere": page(ORDER.format(action="/other")),
            "/beacons": page(order, "document.getElementById('buy').onclick=()=>{fetch('/collect',{method:'POST',"
                                    "body:'seen'}).catch(()=>{})}"),
            "/twice": page("<button id=buy>Buy</button><p id=said></p>",
                           "document.getElementById('buy').onclick=async()=>{for(let i=0;i<2;i++)await fetch('/order',"
                           "{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({qty:1,"
                           "csrf:'tok9'})}).catch(()=>{});document.getElementById('said').textContent='x'}"),
            "/framed": page("<iframe id=f src='/' width=600 height=300></iframe><button id=buy>x</button>",
                            "document.getElementById('buy').onclick=()=>document.getElementById('f').contentDocument"
                            ".getElementById('buy').click()"),
            "/login": page(LOGIN.format(action="/welcome")),
            "/login-leaks": page(LOGIN.format(action="/welcome") , "document.getElementById('login').onsubmit=()=>{"
                                 "document.getElementById('user').value=document.getElementById('pw').value}"),
            **{f"/via{p}": page(ORDER.format(action=p)) for p in ("/broken", "/forbidden", "/see-other", "/resend",
                                                                  "/away", "/hang-up")},
        }

    def writes(self) -> list:
        return [(m, p) for m, p, _ in self.seen if m != "GET"]


@pytest.fixture()
def site():
    main, other = Site(), Site()
    main.elsewhere, main.other = other.base, other
    yield main
    for s in (main, other):
        s.server.shutdown()
        s.server.server_close()


def ctx(tmp_path, secrets=None) -> InvocationContext:
    broker = SecretBroker(tmp_path / "s.json")
    for name, value in (secrets or {}).items():
        broker.put(name, value)
    return InvocationContext(workspace=tmp_path / "ws", read_roots=(tmp_path,), secrets=broker,
                             manifest=BUILTINS["browser.act"][0], mission_id="m:test")


def order(site, start="/", to="/order", *, fields=None, page_fields=("csrf",), after=()) -> dict:
    return {"url": site.base + start, "session": "order", "steps": [
        {"op": "click", "selector": "#buy", "act": {"kind": "submit", "method": "POST", "url": site.base + to,
                                                    "fields": {"qty": "1"} if fields is None else fields,
                                                    "page_fields": list(page_fields)}}, *after]}


HANDLE = "web:127.0.0.1/login"


def login(site, start="/login") -> dict:
    return {"url": site.base + start, "session": "login", "steps": [
        {"op": "fill", "selector": "#user", "value": "alfonso"}, {"op": "fill", "selector": "#pw", "secret": HANDLE},
        {"op": "click", "selector": "#go", "act": {"kind": "login", "method": "POST", "url": site.base + "/welcome",
                                                   "fields": {"user": "alfonso", "pw": {"secret": HANDLE}}}},
        {"op": "extract", "selector": "#hello", "as": "hello"}]}


# ---- the one approved request ---------------------------------------------------------------------------------------

def test_the_approved_submission_leaves_once_and_the_site_answers(tmp_path, site):
    out = browser_act.send_approved(order(site, after=[{"op": "extract", "selector": "#done", "as": "said"}]), ctx(tmp_path))
    assert out["status"] == "COMPLETED" and out["extracted"] == {"said": "Order received"}, out["boundary"]
    assert site.writes() == [("POST", "/order")] and site.orders == ["qty=1&csrf=tok9"]
    assert out["act"]["sent"] is True and out["act"]["http_status"] == 200
    assert out["act"]["page_fields_added"] == ["csrf"] and "not proof" in out["act"]["effect"]


def test_the_same_program_in_browser_session_sends_nothing(tmp_path, site):
    out = computer.session(order(site), ctx(tmp_path))
    assert out["status"] == "AUTHORITY_BOUNDARY" and site.writes() == []


@pytest.mark.parametrize("start, says", [
    ("/raises-qty", "field qty is not the approved value"), ("/adds-field", "['gift_card']"),
    ("/doubles", "each field named once"), ("/elsewhere", "/other is not the approved"),
    ("/framed", "main frame")])
def test_a_page_that_changes_what_was_approved_sends_nothing(tmp_path, site, start, says):
    with pytest.raises(CapabilityError, match="nothing was sent") as refused:
        browser_act.send_approved(order(site, start), ctx(tmp_path))
    assert says in str(refused.value) and site.writes() == []


def test_a_value_the_page_did_not_send_is_refused(tmp_path, site):
    with pytest.raises(CapabilityError, match="field coupon is missing"):
        browser_act.send_approved(order(site, fields={"qty": "1", "coupon": "x"}), ctx(tmp_path))
    assert site.writes() == []


def test_a_beacon_beside_the_approved_request_and_a_second_copy_of_it_are_refused(tmp_path, site):
    out = browser_act.send_approved(order(site, "/beacons"), ctx(tmp_path))
    assert out["act"]["http_status"] == 200 and site.writes() == [("POST", "/order")]
    assert any("/collect" in why for why in out["act"]["refused"])
    site.seen.clear()
    twice = order(site, "/twice", fields={"qty": 1}, after=[{"op": "wait_for", "selector": "#said:not(:empty)"}])
    out = browser_act.send_approved(twice, ctx(tmp_path))
    assert site.writes() == [("POST", "/order")] and "already sent" in " ".join(out["act"]["refused"])
    with pytest.raises(CapabilityError, match="field qty is not the approved value"):     # JSON 1 is not "1"
        browser_act.send_approved(order(site, "/twice"), ctx(tmp_path))
    with pytest.raises(CapabilityError, match="field qty is not the approved value"):     # nor is it true
        browser_act.send_approved(order(site, "/twice", fields={"qty": True}), ctx(tmp_path))


def test_the_same_request_sent_by_an_earlier_step_is_refused(tmp_path, site):
    """The approval is for what the act step sends, not for a copy the page sends when something else is clicked."""
    params = order(site, "/twice", fields={"qty": 1})
    params["steps"].insert(0, {"op": "click", "selector": "#buy"})
    with pytest.raises(CapabilityError, match="nothing was sent"):
        browser_act.send_approved(params, ctx(tmp_path))
    assert site.writes() == []


# ---- the site's answer ----------------------------------------------------------------------------------------------

def test_a_refusal_an_error_and_silence_are_told_apart(tmp_path, site):
    out = browser_act.send_approved(order(site, "/via/see-other", "/see-other"), ctx(tmp_path))
    assert out["act"]["http_status"] == 303 and ("GET", "/thanks", "") in site.seen
    with pytest.raises(CapabilityError, match="HTTP 403"):
        browser_act.send_approved(order(site, "/via/forbidden", "/forbidden"), ctx(tmp_path))
    for path in ("/broken", "/hang-up"):               # it may have taken effect: unknown, never a refusal
        with pytest.raises(RuntimeError, match="outcome is unknown") as unknown:
            browser_act.send_approved(order(site, "/via" + path, path), ctx(tmp_path))
        assert not isinstance(unknown.value, CapabilityError)


def test_a_redirect_can_neither_resend_the_body_nor_leave_the_signed_origin(tmp_path, site):
    for path, to in (("/resend", "POST .*/steal"), ("/away", "GET .*/landing")):
        with pytest.raises(RuntimeError, match=f"outcome is unknown: the site redirected it to {to}, which was refus"):
            browser_act.send_approved(order(site, "/via" + path, path), ctx(tmp_path))
    assert site.other.seen == []                       # the other origin received nothing at all


def test_browser_session_does_not_follow_a_redirect_off_the_signed_origin(tmp_path, site):
    """Before: the session read the unsigned site and reported COMPLETED."""
    read = [{"op": "extract", "selector": "body", "as": "text"}]
    out = computer.session({"url": site.base + "/away", "session": "away", "steps": read}, ctx(tmp_path))
    assert out["status"] != "COMPLETED" and out["extracted"] == {} and site.other.seen == []
    assert out["blocked_requests"] == {"127.0.0.1": 1}
    out = computer.session({"url": site.base + "/see-other", "session": "same", "steps": read}, ctx(tmp_path))
    assert out["status"] == "COMPLETED" and ("GET", "/thanks", "") in site.seen      # its own redirect is followed


# ---- credentials ------------------------------------------------------------------------------------------------------

def test_a_login_sends_the_password_once_and_records_it_nowhere(tmp_path, site):
    context = ctx(tmp_path, {HANDLE: PASSWORD})
    out = browser_act.send_approved(login(site), context)
    [(_, path, body)] = [row for row in site.seen if row[0] == "POST"]
    assert path == "/welcome" and dict(urllib.parse.parse_qsl(body)) == {"user": "alfonso", "pw": PASSWORD}
    assert out["act"]["fields"] == {"user": "alfonso", "pw": HANDLE}
    kept = json.dumps(out) + Path(out["trace_dir"], "trace.json").read_text()
    for form in (PASSWORD, urllib.parse.quote_plus(PASSWORD), urllib.parse.quote(PASSWORD)):
        assert form not in kept                        # the page echoed it back; GREG's record does not
    assert browser_act.WITHHELD in out["extracted"]["hello"]


def test_a_page_that_copies_the_password_into_another_field_sends_nothing(tmp_path, site):
    with pytest.raises(CapabilityError, match="field user is not the approved value") as refused:
        browser_act.send_approved(login(site, "/login-leaks"), ctx(tmp_path, {HANDLE: PASSWORD}))
    assert site.writes() == [] and PASSWORD not in str(refused.value)
    allowed = login(site, "/login-leaks")              # even where the page may fill that field itself
    allowed["steps"][2]["act"].update(fields={"pw": {"secret": HANDLE}}, page_fields=["user"])
    with pytest.raises(CapabilityError, match="outside its approved field"):
        browser_act.send_approved(allowed, ctx(tmp_path, {HANDLE: PASSWORD}))
    assert site.writes() == []


def test_a_credential_is_bound_to_its_own_host_and_never_too_short_to_withhold(tmp_path, site):
    with pytest.raises(CapabilityError, match="unavailable"):
        browser_act.send_approved(login(site), ctx(tmp_path))
    with pytest.raises(CapabilityError, match="shorter than"):
        browser_act.send_approved(login(site), ctx(tmp_path, {HANDLE: "123"}))
    assert site.seen == []
    other = json.loads(json.dumps(login(site)).replace(HANDLE, "web:bank.example/login"))
    assert "web:127.0.0.1/<name> handle" in browser_act.act_problem(other)


# ---- what may be signed ------------------------------------------------------------------------------------------------

def _changed(path, value):
    def change(params):
        at = params
        for part in path[:-1]:
            at = at[part]
        at[path[-1]] = value
    return change


@pytest.mark.parametrize("change, says", [
    (lambda p: p["steps"][0].pop("act"), "exactly one act"),
    (lambda p: p["steps"].append(dict(p["steps"][0])), "exactly one act"),
    (_changed(["steps", 0, "op"], "scroll"), "a click or a press"),
    (_changed(["steps", 0, "consequential"], True), "consequential"),
    (_changed(["steps", 0, "act", "method"], "GET"), "a GET sends nothing"),
    (_changed(["steps", 0, "act", "kind"], "pay"), "act.kind"),
    (_changed(["steps", 0, "act", "url"], "https://elsewhere.example/order"), "signed target's own host"),
    (_changed(["steps", 0, "act", "url"], "http://shop.example/order"), "https"),
    (_changed(["steps", 0, "act", "url"], "https://me:pw@shop.example/order"), "no credentials"),
    (_changed(["steps", 0, "act", "times"], 5), "nothing else"),
    (_changed(["steps", 0, "act", "page_fields"], ["qty"]), "other names"),
    (_changed(["steps", 0, "act", "fields"], {"qty": ["1"]}), "a value is text"),
    (_changed(["steps", 0, "act", "fields"], {"pw": {"secret": "web:shop.example/login"}}), "no earlier step types"),
    (lambda p: p["steps"].insert(0, {"op": "fill", "selector": "#q", "secret": "web:shop.example/login"}),
     "does not send"),
])
def test_a_scope_that_cannot_run_as_signed_is_named_before_anyone_is_asked(change, says):
    params = {"url": "https://shop.example/", "steps": [{"op": "click", "selector": "#buy", "act": {
        "kind": "submit", "method": "POST", "url": "https://shop.example/order", "fields": {"qty": "1"}}}]}
    assert browser_act.act_problem(params) is None
    change(params)
    assert says in browser_act.act_problem(params)
    assert exact_reach("browser.act", params) == {"malformed": browser_act.act_problem(params)}


def test_an_earlier_actions_output_never_writes_the_act(tmp_path):
    ref = {"$from_action": {"action_id": "read", "field": "text", "type": "string"}}
    params = {"url": "https://shop.example/", "steps": [{"op": "click", "selector": "#buy", "act": {
        "kind": "submit", "method": "POST", "url": "https://shop.example/order", "fields": {"qty": ref}}}]}
    strategy = {"action_id": "buy", "capability": "browser.act", "params": params, "target": "web:shop.example",
                "advances": ["c"], "rationale": "order"}
    assert "external content cannot change" in computer.program_refusals(strategy)[0]
    spec = mission("m:act-bind", checks=[{"check_id": "c", "description": "x", "sensor": {
        "capability": "fs.read", "params": {"path": str(tmp_path / "x")}, "target": "fs:x"},
        "predicate": {"op": "exists", "field": "text"}}], strategies=[strategy], capabilities=["browser.act"])
    with pytest.raises(MissionError, match="action program"):
        validate_mission(spec)


# ---- the founder's decision, on a body -----------------------------------------------------------------------------------

def _on_a_body(tmp_path, site, params, *, expect="1 orders"):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    read = {"url": site.base + "/orders", "steps": [{"op": "extract", "selector": "#count", "as": "count"}],
            "session": "check"}
    spec = mission("m:place-order", capabilities=["browser.session", "browser.trace"], targets=("web:127.0.0.1",),
                   checks=[{"check_id": "answered", "description": "the shop answered the order", "sensor": {
                       "capability": "browser.trace", "params": {"session": "order"}, "target": "web:127.0.0.1"},
                       "predicate": {"op": "equals", "field": "act.http_status", "value": 200}},
                           {"check_id": "ordered", "description": "the shop lists the order", "sensor": {
                       "capability": "browser.trace", "params": {"session": "check"}, "target": "web:127.0.0.1"},
                       "predicate": {"op": "contains", "field": "extracted.count", "value": expect}}],
                   strategies=[{"action_id": "buy", "capability": "browser.act", "params": params,
                                "target": "web:127.0.0.1", "advances": ["answered"], "rationale": "place the order"},
                               {"action_id": "look", "capability": "browser.session", "params": read,
                                "target": "web:127.0.0.1", "advances": ["ordered"], "rationale": "read the order list",
                                "requires": ["answered"]}])
    drop(home, signed(key, body_id, "MISSION", spec, now=clock.now))

    def send(kind, body):
        drop(home, signed(key, body_id, kind, body, now=clock.now))

    def tick(body, n=4):
        for _ in range(n):
            body.tick()
            clock.advance(30)

    return home, clock, send, tick


def test_nothing_is_sent_until_the_founder_approves_the_exact_request_and_then_once(tmp_path, site):
    home, clock, send, tick = _on_a_body(tmp_path, site, order(site))
    with Body(home, clock=clock) as body:
        body.boot()
        tick(body)
        [ask] = [e.payload for e in body.journal.replay("decision.requested")]
        assert ask["kind"] == "APPROVAL" and ask["action_id"] == "buy" and site.writes() == []
        shown = ask["authority_requested"]
        assert shown["consequence_class"] == "external_contact" and shown["act"] == "submit"
        assert shown["sends"] == f"one POST to {site.base}/order" and shown["fields"] == {"qty": "1"}
        assert shown["page_may_add"] == ["csrf"] and shown["credentials"] == "none"
        send("DECISION", {"request_id": ask["request_id"], "answer": "approve"})
        tick(body, 8)
        assert site.writes() == [("POST", "/order")]
        [done] = [e.payload for e in body.journal.replay("mission.action")
                  if e.payload["action_id"] == "buy" and e.payload["status"] == "DONE"]
        receipt = body.journal.ledger.find(done["receipt"])
        assert receipt.payload["result"]["output"]["act"]["http_status"] == 200
        assert [e.payload["mission_id"] for e in body.journal.replay("mission.achieved")] == ["m:place-order"]


def test_a_rejected_request_is_never_sent(tmp_path, site):
    home, clock, send, tick = _on_a_body(tmp_path, site, order(site))
    with Body(home, clock=clock) as body:
        body.boot()
        tick(body)
        [ask] = [e.payload for e in body.journal.replay("decision.requested")]
        send("DECISION", {"request_id": ask["request_id"], "answer": "reject"})
        tick(body, 8)
        assert site.writes() == [] and not body.journal.replay("mission.achieved")


def test_an_unknown_outcome_is_not_sent_again_on_the_same_approval(tmp_path, site):
    home, clock, send, tick = _on_a_body(tmp_path, site, order(site, "/via/broken", "/broken"))
    with Body(home, clock=clock) as body:
        body.boot()
        tick(body)
        [ask] = [e.payload for e in body.journal.replay("decision.requested")]
        send("DECISION", {"request_id": ask["request_id"], "answer": "approve"})
        tick(body, 12)
    with Body(home, clock=clock) as body:              # nor after a restart
        body.boot()
        tick(body, 6)
        statuses = [e.payload["status"] for e in body.journal.replay("mission.action")
                    if e.payload["action_id"] == "buy"]
    assert site.writes() == [("POST", "/broken")] and "UNCERTAIN" in statuses and "DONE" not in statuses


def test_a_malformed_scope_is_refused_without_asking_the_founder(tmp_path, site):
    params = order(site)
    params["steps"][0]["act"]["method"] = "GET"
    home, clock, send, tick = _on_a_body(tmp_path, site, params)
    with Body(home, clock=clock) as body:
        body.boot()
        tick(body)
        asked = [e.payload for e in body.journal.replay("decision.requested") if e.payload["kind"] == "APPROVAL"]
        refused = [e.payload for e in body.journal.replay("mission.action") if e.payload["action_id"] == "buy"]
    assert asked == [] and "a GET sends nothing" in " ".join(refused[0]["reasons"]) and site.writes() == []


def test_the_cli_stores_a_site_login_only_under_its_host(tmp_path, monkeypatch, capsys):
    from greg import cli
    home, *_ = make_body(tmp_path)
    monkeypatch.setattr(cli, "_secret_value", lambda name: PASSWORD)
    assert cli.main(["--home", str(home), "secret", "set", "web:shop.example/login"]) == 0
    assert PASSWORD not in capsys.readouterr().out
    assert cli.main(["--home", str(home), "secret", "set", "web:login"]) != 0


def test_an_order_the_shop_does_not_list_is_not_placed_again(tmp_path, site):
    """The site answered 200, the independent check disagrees: GREG does not repeat the order to make it pass."""
    home, clock, send, tick = _on_a_body(tmp_path, site, order(site), expect="7 orders")
    with Body(home, clock=clock) as body:
        body.boot()
        tick(body)
        [ask] = [e.payload for e in body.journal.replay("decision.requested")]
        send("DECISION", {"request_id": ask["request_id"], "answer": "approve"})
        tick(body, 16)
        assert not body.journal.replay("mission.achieved")
    assert site.writes() == [("POST", "/order")]
