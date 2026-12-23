"""A credential the founder withdraws stops being used while GREG runs, without a restart (directive 2026-12-23).

The host's keyring is a script that reads a file, so removing the file is removing the key; no real keyring is
reached. Vendors are stand-ins that note which key each call was made with.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from greg import capabilities, models
from greg.body import Body, init_body
from greg.capabilities import CapabilityError, SecretBroker

H = "openai_api_key"


@pytest.fixture
def keyring(tmp_path, monkeypatch):
    """A keyring and a clock: ``store(value)`` sets the key (None removes it); ``reads()`` counts the lookups."""
    item, log, now = tmp_path / "item", tmp_path / "log", [1000.0]
    script = f'echo x >> "{log}"; [ -e "{item}" ] && cat "{item}"'
    monkeypatch.setattr(capabilities, "host_store_lookup", lambda service, name: ["/bin/sh", "-c", script] if name == H else None)
    monkeypatch.setattr(capabilities, "_monotonic", lambda: now[0])
    return SimpleNamespace(store=lambda v: item.unlink() if v is None else item.write_text(v + "\n"),
                           reads=lambda: len(log.read_text().split()) if log.exists() else 0,
                           wait=lambda s: now.__setitem__(0, now[0] + s))


def test_a_key_removed_from_the_keyring_is_noticed_within_the_stated_time(tmp_path, keyring):
    broker = SecretBroker(tmp_path / "secrets.json")
    keyring.store("K1")
    assert broker.usable(H) is None and keyring.reads() == 0                     # never released here: not looked up
    assert broker.resolve(H, declared=(H,)) == "K1"
    first = broker.usable(H)
    assert first and "K1" not in first and keyring.reads() == 1
    keyring.store(None)
    keyring.wait(capabilities.HOST_STORE_RECHECK_SECONDS - 1)
    assert broker.usable(H) == first and keyring.reads() == 1                    # the residual, and its cost
    keyring.wait(1)
    assert broker.usable(H) is None and broker.usable(H) is None and keyring.reads() == 2
    keyring.store("K2")
    keyring.wait(capabilities.HOST_STORE_RECHECK_SECONDS)
    assert broker.usable(H) not in (None, first)


def test_a_keyring_that_stops_answering_withdraws_the_key(tmp_path, keyring, monkeypatch):
    broker = SecretBroker(tmp_path / "secrets.json")
    keyring.store("K1")
    broker.resolve(H, declared=(H,))
    monkeypatch.setattr(capabilities, "HOST_STORE_SECONDS", 0.2)
    monkeypatch.setattr(capabilities, "host_store_lookup", lambda service, name: ["/bin/sh", "-c", "exec sleep 5"])
    keyring.wait(capabilities.HOST_STORE_RECHECK_SECONDS)
    assert broker.usable(H) is None


def test_a_running_body_drops_a_keyring_key_and_takes_a_new_one(tmp_path, keyring):
    home = tmp_path / "body"
    init_body(home, read_roots=[str(tmp_path)])
    keyring.store("K1")
    held = []

    def factory(secrets, config):
        held.append(secrets.resolve(H, declared=(H,)))
        return SimpleNamespace(build=lambda request: None, key=held[-1])
    with Body(home, builder=factory) as body:
        body.boot()
        body.tick()
        body.tick()
        assert held == ["K1"]                                                    # an unchanged key is not taken again
        keyring.store(None)
        keyring.wait(capabilities.HOST_STORE_RECHECK_SECONDS)
        body.tick()
        assert body.builder is None and body.genesis.builder is None
        keyring.store("K2")
        keyring.wait(capabilities.HOST_STORE_RECHECK_SECONDS)
        body.tick()
        assert body.builder.key == "K2"
    assert '"K1"' not in (home / "ledger.jsonl").read_text()
    assert held == ["K1", "K2"]


@pytest.fixture
def vendors(tmp_path, monkeypatch):
    """Both paid routes, the founder's order naming both; each call notes the vendor and the key it used."""
    calls = []

    class Client:
        def __init__(self, provider, key):
            self.provider, self.api_key = provider, key
    from greg import model_child
    monkeypatch.setattr(model_child, "client", Client)
    monkeypatch.setattr(model_child, "call", lambda provider, client, model, *a, **k: calls.append((provider, client.api_key)) or {
        "text": "ok", "served_model": model, "input_tokens": 1, "output_tokens": 1, "stop_reason": "stop",
        "status": "completed", "refusal": None})
    broker = SecretBroker(tmp_path / "secrets.json")
    broker.put("anthropic_api_key", "A1")
    broker.put(H, "O1")
    return broker, calls


def build(broker, *order):
    routes, _ = models.available_routes(broker, config={"order": list(order)})
    return models.ModelRouter(routes)


@pytest.mark.parametrize("change", ["removed", "expired", "replaced"])
def test_a_build_already_running_makes_no_further_call_with_a_withdrawn_key(vendors, change):
    """A build holds its own copy of the router (greg.genesis), so the turn that rebuilds the routes cannot reach it."""
    broker, calls = vendors
    router = build(broker, "openai")
    router.complete("s", "u")
    assert calls == [("openai", "O1")]
    {"removed": lambda: broker.remove(H), "expired": lambda: broker.put(H, "O1", expires_at="2020-01-01"),
     "replaced": lambda: broker.put(H, "O2")}[change]()
    with pytest.raises(models.RouteError, match="withdrawn"):
        router.complete("s", "u")
    assert calls == [("openai", "O1")]
    assert [(t["route"].split(":")[0], t["outcome"]) for t in router.last["tried"]] == [("openai", "withdrawn")]


def test_a_build_already_running_drops_a_keyring_key_within_the_stated_time(vendors, keyring):
    broker, calls = vendors
    broker.remove(H)
    keyring.store("K1")
    router = build(broker, "openai")
    router.complete("s", "u")
    keyring.store(None)
    keyring.wait(capabilities.HOST_STORE_RECHECK_SECONDS)
    with pytest.raises(models.RouteError, match="withdrawn"):
        router.complete("s", "u")
    assert calls == [("openai", "K1")]


def test_a_withdrawn_key_moves_work_only_to_a_route_the_founder_named(vendors):
    broker, calls = vendors
    only, both = build(broker, "openai"), build(broker, "openai", "anthropic")
    broker.remove(H)
    with pytest.raises(models.RouteError):
        only.complete("s", "u")                                                  # an Anthropic key is stored, and unused
    assert calls == []
    answer = both.complete("s", "u")
    assert calls == [("anthropic", "A1")]
    assert [(t["route"].split(":")[0], t["outcome"]) for t in answer["tried"]] == [("openai", "withdrawn"), ("anthropic", "ok")]


def test_a_credential_that_is_not_a_model_key_is_refused_at_once(tmp_path):
    broker = SecretBroker(tmp_path / "secrets.json")
    broker.put("tool_token", "T")
    assert broker.resolve("tool_token", declared=("tool_token",)) == "T"
    broker.remove("tool_token")
    with pytest.raises(CapabilityError):
        broker.resolve("tool_token", declared=("tool_token",))
