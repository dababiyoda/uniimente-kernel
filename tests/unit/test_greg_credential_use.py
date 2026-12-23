"""The secret broker's bounds and record (directive section 33, ask S33.A2), without a Body.

The Body half, a real mission whose credential use is refused or recorded, is
tests/integration/test_greg_credential_use_mission.py.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import subprocess
import sys

import pytest

from greg import mcp_login
from greg.capabilities import BUILTINS, CapabilityError, InvocationContext, SecretBroker

VALUE = "VALUE-FIXTURE-credential-use-7a20"
H = "mcp:svc"


@pytest.fixture
def broker(tmp_path):
    seen = []
    made = SecretBroker(tmp_path / "secrets.json", audit=seen.append)
    made.seen = seen
    return made


def ctx(tmp_path, broker, capability, target=""):
    return InvocationContext(workspace=tmp_path / "ws", read_roots=(tmp_path,), secrets=broker,
                             manifest=BUILTINS[capability][0], target=target, mission_id="m:x")


def test_a_bound_handle_is_released_only_inside_its_hosts(broker):
    broker.put(H, VALUE, hosts=["API.service.test"])
    assert broker.resolve(H, declared=(H,), hosts=["api.service.test"]) == VALUE
    assert broker.resolve(H, declared=(H,), hosts=[]) == VALUE                    # a use that reaches no host
    for hosts in (["other.test"], ["api.service.test", "other.test"], None):     # None: the caller cannot say
        with pytest.raises(CapabilityError, match="bound to api.service.test"):
            broker.resolve(H, declared=(H,), hosts=hosts)
    assert [u["outcome"] for u in broker.seen] == ["released", "released", "refused", "refused", "refused"]


def test_an_expired_handle_is_refused_and_a_date_lasts_to_its_end(broker):
    today = datetime.now(timezone.utc)
    broker.put(H, VALUE, expires_at=(today - timedelta(days=1)).date().isoformat())
    with pytest.raises(CapabilityError, match="expired"):
        broker.resolve(H, declared=(H,))
    broker.put(H, VALUE, expires_at=(today + timedelta(minutes=5)).isoformat())
    assert broker.resolve(H, declared=(H,)) == VALUE
    from greg.capabilities import _expiry
    assert _expiry("2027-03-31") == datetime(2027, 4, 1, tzinfo=timezone.utc)
    with pytest.raises(CapabilityError, match="ISO date"):
        broker.put(H, VALUE, expires_at="next week")


def test_every_use_and_refusal_is_recorded_without_the_value(broker):
    broker.put(H, VALUE)
    broker.resolve(H, declared=(H,), hosts=["a.test"], use={"capability": "mcp.act", "mission_id": "m:1", "target": "mcp:s"})
    with pytest.raises(CapabilityError, match="not declared"):
        broker.resolve(H, declared=())
    with pytest.raises(CapabilityError, match="unavailable"):
        broker.resolve("mcp:absent", declared=("mcp:absent",))                    # nothing stored: nothing was used
    assert broker.seen[0] == {"handle": H, "outcome": "released", "hosts": ["a.test"], "capability": "mcp.act",
                              "mission_id": "m:1", "target": "mcp:s"}
    assert [u["outcome"] for u in broker.seen] == ["released", "refused"] and VALUE not in json.dumps(broker.seen)
    broker.inspect(H)
    assert len(broker.seen) == 2                                                  # looking is not using


def test_a_use_that_cannot_be_recorded_is_not_made(tmp_path):
    def broken(use):
        raise OSError("disk full")
    broker = SecretBroker(tmp_path / "secrets.json", audit=broken)
    broker.put(H, VALUE)
    with pytest.raises(OSError):
        broker.resolve(H, declared=(H,))


def test_bounds_live_beside_the_values_and_older_files_still_open(tmp_path, broker):
    broker.path.write_text(json.dumps({H: VALUE}))                                # a file from before bounds existed
    broker.path.chmod(0o600)
    assert broker.resolve(H, declared=(H,)) == VALUE and broker.bounds(H) == {}
    broker.put(H, VALUE, hosts=["a.test"], expires_at="2099-01-01")
    broker.put(H, "NEW")                                                         # a new key for the same service
    assert broker.bounds(H) == {"hosts": ["a.test"]}                              # stays bound; the old expiry is gone
    assert broker.names() == [H]                                                  # the bounds are not a handle
    with pytest.raises(CapabilityError):
        broker.resolve("_bounds", declared=("_bounds",))
    with pytest.raises(CapabilityError, match="reserved"):
        broker.put("_bounds", "x")
    broker.put(H, "NEW", hosts=[])
    assert broker.bounds(H) == {} and json.loads(broker.path.read_text()) == {H: "NEW"}
    broker.put(H, "NEW", hosts=["a.test"])
    assert broker.remove(H) and not broker.path.read_text().count("a.test")       # nothing outlives the handle
    assert not broker.remove("_bounds")


def test_a_login_is_never_given_to_a_local_server(tmp_path, broker):
    from greg.mcp_tools import _local_secret
    broker.put(H, json.dumps({"kind": mcp_login.KIND, "server": "https://issuer.test/mcp",
                              "tokens": {"access_token": VALUE, "refresh_token": "R"}}))
    with pytest.raises(CapabilityError, match="login for https://issuer.test/mcp") as refused:
        _local_secret(ctx(tmp_path, broker, "mcp.act", "mcp:local"), H, ["issuer.test"])
    [use] = broker.seen
    assert use["outcome"] == "refused" and use["mission_id"] == "m:x" and VALUE not in str(refused.value) + json.dumps(use)


def test_a_builtin_credential_is_released_for_the_hosts_its_manifest_allows(tmp_path, broker):
    capability = next(c for c, (m, _) in BUILTINS.items() if "github_token" in m.credentials)
    broker.put("github_token", VALUE)
    assert ctx(tmp_path, broker, capability).secret("github_token") == VALUE
    [use] = broker.seen
    assert use["hosts"] == ["api.github.com"] and use["capability"] == capability


def greg(home, *args, value=None):
    return subprocess.run([sys.executable, "-m", "greg", "--home", str(home), "secret", *args], input=value,
                          capture_output=True, text=True)


def test_the_founder_binds_a_credential_and_reads_its_uses(tmp_path):
    from greg.body import Body, init_body
    home = tmp_path / "body"
    init_body(home, read_roots=[str(tmp_path)])
    done = greg(home, "set", H, "--host", "api.service.test", "--expires", "2099-01-01", value=VALUE + "\n")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["bounds"] == {"hosts": ["api.service.test"], "expires_at": "2099-01-01"}
    with Body(home) as body:
        body.secrets.resolve(H, declared=(H,), hosts=["api.service.test"])
        with pytest.raises(CapabilityError):
            body.secrets.resolve(H, declared=(H,), hosts=["other.test"])
    uses = greg(home, "uses")
    assert [u["outcome"] for u in json.loads(uses.stdout)] == ["released", "refused"] and VALUE not in uses.stdout
    assert json.loads(greg(home, "list").stdout)["bounds"][H]["hosts"] == ["api.service.test"]
    for bad in (["set", H, "--host", "https://x.test"], ["set", H, "--host", "*"], ["set", H, "--host", "any", "--host", "a.test"],
                ["set", H, "--expires", "2020-01-01"], ["set", H, "--expires", "soon"],
                ["set", "github_token", "--host", "a.test"]):
        out = greg(home, *bad, value="SHOULD-NOT-BE-STORED\n")
        assert out.returncode == 2 and "Traceback" not in out.stderr, (bad, out.stderr)
    assert "SHOULD-NOT-BE-STORED" not in (home / "secrets.json").read_text()
    assert greg(home, "set", H, "--host", "any", value=VALUE + "\n").returncode == 0
    assert SecretBroker(home / "secrets.json").bounds(H) == {}


def test_a_running_body_stops_using_a_model_key_that_is_removed_replaced_or_expires(tmp_path, monkeypatch):
    """A route keeps the key it was built with; the next turn after the key is withdrawn rebuilds without it."""
    from types import SimpleNamespace
    from greg.body import Body, init_body
    home = tmp_path / "body"
    init_body(home, read_roots=[str(tmp_path)])
    founder = SecretBroker(home / "secrets.json")                                # another process, as `greg secret` is
    founder.put("openai_api_key", "K1")
    held = []

    def factory(secrets, config):
        held.append(secrets.resolve("openai_api_key", declared=("openai_api_key",)))
        return SimpleNamespace(build=lambda request: None, key=held[-1])
    with Body(home, builder=factory) as body:
        body.boot()
        body.tick()
        body.tick()
        assert held == ["K1"]                                                    # an unchanged key is not taken again
        founder.put("openai_api_key", "K2")
        body.tick()
        assert body.builder.key == "K2" and body.genesis.builder is body.builder
        founder.put("openai_api_key", "K2", expires_at="2020-01-01")
        body.tick()
        assert body.builder is None and body.genesis.builder is None
        founder.put("openai_api_key", "K3")
        body.tick()
        assert body.builder.key == "K3"
        founder.remove("openai_api_key")
        body.tick()
        assert body.builder is None and held == ["K1", "K2", "K3"]
        uses = [e.payload["outcome"] for e in body.journal.replay("credential.used")]
    assert uses == ["released", "released", "refused", "released"]               # a removed key: nothing was used
