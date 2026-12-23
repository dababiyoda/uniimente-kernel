"""Withdrawing a model key takes effect at the next request, without a restart (directive section 33; founder directive
of 2026-12-23, section 3).

A paid route keeps the key it was built with. These hold it to the store the founder controls: the route looks again
immediately before every request, wherever the key is kept, and a key that is gone, replaced or expired sends nothing.
Stub SDK clients and synthetic keys: nothing leaves this machine.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone

import pytest

from greg import model_child, models
from greg.body import Body, Layout
from greg.capabilities import CapabilityError, SecretBroker
from tests.greg_fixtures import make_body

KEY, OTHER = "sk-synthetic-one", "sk-synthetic-two"
CONFIG = {"order": ["anthropic", "openai"], "openai_price_per_mtok": [1.0, 2.0]}


@pytest.fixture
def sent(monkeypatch):
    """Every request that would have left, as (provider, the key it carried)."""
    out = []
    monkeypatch.setattr(model_child, "client", lambda provider, key: type("Sdk", (), {"api_key": key})())

    def call(provider, sdk, model, *a, **k):
        out.append((provider, sdk.api_key))
        return {"refusal": False, "refusal_detail": None, "text": "ok", "status": "completed", "input_tokens": 1,
                "output_tokens": 1, "served_model": model, "iterations": []}
    monkeypatch.setattr(model_child, "call", call)
    return out


class HostStore:
    """A stand-in for the host's credential store, holding what the founder put there."""

    def __init__(self, monkeypatch, **items):
        self.items, self.lookups = items, 0

        def lookup(broker, name):
            self.lookups += 1
            return self.items.get(name)
        monkeypatch.setattr(SecretBroker, "_host_copy", lookup)


def _broker(tmp_path, **values):
    broker = SecretBroker(tmp_path / "secrets.json")
    for name, value in values.items():
        broker.put(name, value)
    return broker


def _change(broker, how):
    if how == "removed":
        broker.remove("anthropic_api_key")
    elif how == "replaced":
        broker.put("anthropic_api_key", OTHER)
    else:
        broker.put("anthropic_api_key", KEY, expires_at=(datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat())


@pytest.mark.parametrize("how", ["removed", "replaced", "expired"])
def test_a_route_sends_nothing_with_a_key_withdrawn_since_it_was_built(tmp_path, sent, how):
    broker = _broker(tmp_path, anthropic_api_key=KEY)
    (route,), _ = models.available_routes(broker, config={"order": ["anthropic"]})
    route.complete("s", "u")
    assert sent == [("anthropic", KEY)]
    _change(broker, how)
    with pytest.raises(models.RouteError) as refused:
        route.complete("s", "u")
    assert refused.value.kind == models.WITHDRAWN and refused.value.cost_usd is None
    assert KEY not in str(refused.value) and OTHER not in str(refused.value)
    assert sent == [("anthropic", KEY)]                          # no second request


def test_a_key_removed_from_the_host_store_stops_at_the_next_request(tmp_path, sent, monkeypatch):
    store = HostStore(monkeypatch, anthropic_api_key=KEY)
    (route,), _ = models.available_routes(_broker(tmp_path), config={"order": ["anthropic"]})
    route.complete("s", "u")
    del store.items["anthropic_api_key"]
    with pytest.raises(models.RouteError):
        route.complete("s", "u")
    assert sent == [("anthropic", KEY)]


def test_the_other_selected_route_goes_on_and_the_withdrawn_one_is_not_marked_unhealthy(tmp_path, sent):
    """Only a route the founder already put in the order is asked next, and a withdrawal is not an outage: the route
    is not demoted for it, so a new key is used at once."""
    broker = _broker(tmp_path, anthropic_api_key=KEY, openai_api_key=OTHER)
    routes, _ = models.available_routes(broker, config=CONFIG)
    events = []
    router = models.ModelRouter(routes, record=events.append)
    broker.remove("anthropic_api_key")
    for _ in range(3):
        assert router.complete("s", "u", budget_usd=1.0)["route"].startswith("openai")
    assert {p for p, _ in sent} == {"openai"}
    assert [e["class"] for e in events if e["provider"] == "anthropic"] == [models.WITHDRAWN] * 3
    assert router.health[routes[0].name]["consecutive_failures"] == 0


def test_a_withdrawn_only_key_never_reaches_a_route_the_founder_did_not_select(tmp_path, sent):
    broker = _broker(tmp_path, anthropic_api_key=KEY, openai_api_key=OTHER)
    routes, _ = models.available_routes(broker, config={"order": ["anthropic"]})
    broker.remove("anthropic_api_key")
    with pytest.raises(models.RouteError):
        models.ModelRouter(routes).complete("s", "u", budget_usd=1.0)
    assert sent == []


def _builder(secrets, config):
    routes, _ = models.available_routes(secrets, config=config.get("models"))
    return type("Builder", (), {"router": models.ModelRouter(routes)})() if routes else None


def test_a_running_body_drops_and_takes_up_a_host_stored_key_without_a_restart(tmp_path, sent, monkeypatch):
    home, *_ = make_body(tmp_path)
    path = Layout(home).config
    config = json.loads(path.read_text())
    path.write_text(json.dumps({**config, "models": {"order": ["anthropic"]}}))
    store = HostStore(monkeypatch, anthropic_api_key=KEY)
    with Body(home, builder=_builder) as body:
        body.boot()
        body.tick()
        first = body.builder
        assert first is not None
        looked = store.lookups
        body.tick()
        assert store.lookups == looked and body.builder is first  # not asked on every turn, nothing rebuilt
        del store.items["anthropic_api_key"]
        body._host_keys_due = 0
        body.tick()
        assert body.builder is None
        store.items["anthropic_api_key"] = OTHER
        body._host_keys_due = 0
        body.tick()
        body.builder.router.complete("s", "u")
        assert sent == [("anthropic", OTHER)] and body.ledger is not None
        uses = [e.payload["handle"] for e in body.journal.replay("credential.used")]
        assert uses.count("anthropic_api_key") >= 2


def test_two_writers_never_bring_back_a_removed_credential_or_show_a_half_written_file(tmp_path):
    """The founder removes a handle while the body stores a refreshed login: neither write may undo the other."""
    path = tmp_path / "secrets.json"
    broker = _broker(tmp_path, **{f"h{i}": "v" for i in range(60)})
    broken = []

    def refresh():
        for i in range(120):
            SecretBroker(path).put("mcp:login", f"token-{i}")

    def read(stop):
        while not stop.is_set():
            try:
                SecretBroker(path).names()
            except ValueError as exc:
                broken.append(exc)
    stop = threading.Event()
    threads = [threading.Thread(target=refresh), threading.Thread(target=read, args=(stop,))]
    for t in threads:
        t.start()
    for i in range(60):
        assert SecretBroker(path).remove(f"h{i}")
    threads[0].join()
    stop.set()
    threads[1].join()
    assert broker.names() == ["mcp:login"] and broken == []
    assert path.stat().st_mode & 0o777 == 0o600


def test_a_removed_handle_stays_removed_even_where_the_host_store_holds_an_older_copy(tmp_path, monkeypatch):
    """The lookup falls through from the file to the host's store. A removal must not turn into the release of an
    older copy, with the bounds the founder had set gone."""
    HostStore(monkeypatch, **{"mcp:svc": "old-copy", "mcp:only-there": "host-only"})
    seen = []
    broker = SecretBroker(tmp_path / "secrets.json", audit=seen.append)
    broker.put("mcp:svc", "new", hosts=["service.test"])
    for handle in ("mcp:svc", "mcp:only-there"):
        assert broker.remove(handle) and not broker.remove(handle)
        with pytest.raises(CapabilityError, match="was removed at"):
            broker.resolve(handle, declared=(handle,), hosts={"elsewhere.test"})
        with pytest.raises(CapabilityError):
            broker.inspect(handle)
        assert broker.usable(handle, host_store=True) is None
    assert broker.withdrawn() == ["mcp:only-there", "mcp:svc"] and broker.names() == []
    assert [s["outcome"] for s in seen] == ["refused", "refused"] and "old-copy" not in json.dumps(seen)
    broker.put("mcp:svc", "newer")                                   # storing a value is what brings a handle back
    assert broker.resolve("mcp:svc", declared=("mcp:svc",)) == "newer"
    assert broker.remove("mcp:only-there", use_host_copy=True)       # or saying so
    assert broker.resolve("mcp:only-there", declared=("mcp:only-there",)) == "host-only"
    assert not broker.remove("mcp:never-stored") and broker.withdrawn() == []


DAMAGED = [[], "", {}, {"hosts": []}, {"hosts": None}, {"hosts": ""}, {"hosts": ["service.test", 1]},
           {"host": ["service.test"]}, {"expires_at": ""}, {"expires_at": 0}, {"expires_at": "soon"}, {"expires_at": "9999-12-31"},
           {"expires": "2020-01-01"}, None]


@pytest.mark.parametrize("entry", DAMAGED, ids=json.dumps)
def test_limits_that_cannot_be_read_refuse_the_credential_and_record_it(tmp_path, entry):
    path, seen = tmp_path / "secrets.json", []
    broker = SecretBroker(path, audit=seen.append)
    broker.put("mcp:svc", "value")
    path.write_text(json.dumps({"mcp:svc": "value", "_bounds": {"mcp:svc": entry}}))
    with pytest.raises(CapabilityError):
        broker.resolve("mcp:svc", declared=("mcp:svc",), hosts={"elsewhere.test"})
    assert [s["outcome"] for s in seen] == ["refused"]
    with pytest.raises(CapabilityError):                             # a new value does not quietly drop the limits
        broker.put("mcp:svc", "newer")
    broker.put("mcp:svc", "newer", hosts=["service.test"])           # saying them again repairs the entry
    assert broker.resolve("mcp:svc", declared=("mcp:svc",), hosts={"service.test"}) == "newer"


@pytest.mark.parametrize("bounds", [None, [], "x", {"MCP:SVC": {"hosts": ["service.test"]}}], ids=json.dumps)
def test_a_damaged_or_misnamed_limits_section_refuses_too(tmp_path, bounds):
    path, seen = tmp_path / "secrets.json", []
    broker = SecretBroker(path, audit=seen.append)
    broker.put("mcp:svc", "value")
    path.write_text(json.dumps({"mcp:svc": "value", "_bounds": bounds}))
    with pytest.raises(CapabilityError):
        broker.resolve("mcp:svc", declared=("mcp:svc",), hosts={"elsewhere.test"})
    assert [s["outcome"] for s in seen] == ["refused"]
    if isinstance(bounds, dict):
        broker.put("mcp:svc", "newer", hosts=["service.test"])
        assert broker.resolve("mcp:svc", declared=("mcp:svc",), hosts={"service.test"}) == "newer"


@pytest.mark.parametrize("content", ["", "{", '{"_bounds": null}', '{"openai_api_key": "k", "_bounds": {"openai_api_key": 1}}'])
def test_a_credential_file_that_cannot_be_read_costs_the_model_route_and_not_the_body(tmp_path, sent, content):
    home, *_ = make_body(tmp_path)
    path = Layout(home).config
    path.write_text(json.dumps({**json.loads(path.read_text()), "models": {"order": ["openai"]}}))
    SecretBroker(Layout(home).secrets).put("openai_api_key", KEY)
    with Body(home, builder=_builder) as body:
        body.boot()
        body.tick()
        assert body.builder is not None
        Layout(home).secrets.write_text(content)
        body.tick()
        assert body.builder is None and sent == []
        Layout(home).secrets.write_text(json.dumps({"openai_api_key": KEY}))
        body.tick()
        assert body.builder is not None                              # repaired, and taken up without a restart


@pytest.mark.parametrize("founder", ["removed", "replaced"])
def test_a_renewal_that_finishes_after_the_founder_removed_or_replaced_the_login_is_dropped(tmp_path, founder):
    from greg import mcp_login
    broker = SecretBroker(tmp_path / "secrets.json")
    login = {"kind": mcp_login.KIND, "server": "https://service.test/mcp", "tokens": {"access_token": "old"}}
    broker.put("mcp:l", json.dumps(login))
    started_with = broker.inspect("mcp:l")
    if founder == "removed":
        broker.remove("mcp:l")
    else:
        broker.put("mcp:l", "the founder's new login")
    assert not mcp_login.store_renewal(broker, "mcp:l", login, {"access_token": "renewed"}, expected=started_with)
    assert broker.names() == ([] if founder == "removed" else ["mcp:l"])
    assert "renewed" not in (tmp_path / "secrets.json").read_text()


@pytest.mark.parametrize("provider", ["anthropic", "openai"])
def test_a_model_key_does_not_follow_a_redirect_to_another_host(monkeypatch, provider):
    """The Anthropic SDK sends the key as X-Api-Key, which an HTTP client does not drop on the way to another host."""
    import http.server
    pytest.importorskip(provider)
    seen = {"vendor": [], "other": []}

    def server(name, reply):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                seen[name].append(dict(self.headers))
                reply(self)
                self.end_headers()

            def log_message(self, *a):
                pass
        made = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=made.serve_forever, daemon=True).start()
        return made

    def redirect(handler):
        handler.send_response(307)
        handler.send_header("Location", f"http://localhost:{other.server_port}{handler.path}")
    other = server("other", lambda handler: handler.send_response(500))
    vendor = server("vendor", redirect)
    monkeypatch.setitem(model_child.BASE_URLS, provider, f"http://127.0.0.1:{vendor.server_port}")
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    try:
        with pytest.raises(Exception):
            model_child.call(provider, model_child.client(provider, KEY), "m", "s", "u", 16)
    finally:
        vendor.shutdown(), other.shutdown()
    assert seen["vendor"] and seen["other"] == []


def test_an_answer_that_repeats_a_credential_is_kept_without_it():
    from greg.mcp_tools import _without_credentials
    keyfile = "apiVersion: v1\nuser: deployer\ntoken: ab12cd34ef56ab78cd90\n"
    answer = {"who": "authenticated as Bearer sk-live-0001", "notes": ["user: deployer", "ab12cd34ef56ab78cd90"], "n": 3}
    assert _without_credentials(answer, ["sk-live-0001", keyfile]) == {
        "who": "authenticated as Bearer [credential]", "notes": ["user: deployer", "[credential]"], "n": 3}


def test_a_vendors_masked_quote_of_the_key_is_not_recorded():
    refused = Exception("Incorrect API key provided: sk-ab***************wxyz. You can find it at ...")
    refused.status_code = 401
    failure = models._route_failure(refused)
    assert failure.kind == models.AUTH and "sk-ab" not in str(failure) and "wxyz" not in str(failure)


@pytest.mark.parametrize("when", ["9999-12-31", "0001-01-01T00:00:00+14:00"])
def test_an_expiry_past_the_calendar_is_refused_in_words(tmp_path, when):
    broker = SecretBroker(tmp_path / "secrets.json")
    with pytest.raises(CapabilityError, match="not an ISO date"):
        broker.put("mcp:x", "v", expires_at=when)
    assert broker.names() == []
