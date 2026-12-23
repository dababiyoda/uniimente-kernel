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
