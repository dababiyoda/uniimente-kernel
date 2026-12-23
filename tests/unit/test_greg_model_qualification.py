"""A model route the founder's signed selection names is qualified before mission use (directive section 50, S50-A).

Before this, ``MODEL_ROUTE_SET`` put a newly selected route straight into use: the first prompt it ever saw was a
mission's. Now the router sends such a route one known-answer probe (a fresh nonce it must echo exactly) before its
first real prompt, pays for it from the same call's budget, records the outcome on the ledger (``model.route``,
``qualified`` or ``unqualified``), and never sends the caller's prompt to a route that failed."""
import pytest

from greg import builders, models
from greg.body import Body
from tests.greg_fixtures import make_body, signed
from tests.unit.test_greg_ollama import LocalOllama, server  # noqa: F401  (the fixture is used by name)


class Route:
    """A scripted route: ``mode`` 'echo' answers a probe with its token, 'liar' answers everything with ANSWER."""
    provider = "fake"

    def __init__(self, name, mode="echo", *, model=None, cost=0.0, substituted=None):
        self.name, self.mode, self.model, self.cost, self.substituted = name, mode, model, cost, substituted
        self.seen = []

    def complete(self, system, user, *, budget_usd=None):
        self.seen.append((system, user))
        probe = system == models.QUALIFY_SYSTEM
        text = user if probe and self.mode == "echo" else "ANSWER"
        return {"text": text, "cost_usd": self.cost, "substituted": self.substituted if probe else None}


def selected(route):
    route.needs_qualification = True
    return route


def prompts(route):
    return [u for s, u in route.seen if s != models.QUALIFY_SYSTEM]


def probes(route):
    return [u for s, u in route.seen if s == models.QUALIFY_SYSTEM]


def test_a_selected_route_that_fails_its_probe_never_receives_the_mission_prompt():
    liar, honest = selected(Route("liar", "liar")), selected(Route("honest"))
    events = []
    router = models.ModelRouter([liar, honest], record=events.append)
    out = router.complete("sys", "the mission prompt")
    assert out["route"] == "honest" and out["text"] == "ANSWER"
    assert prompts(liar) == [] and len(probes(liar)) == 1
    assert [t["outcome"] for t in out["tried"]] == ["unqualified", "ok"]
    outcomes = [(e["route"], e["outcome"]) for e in events]
    assert ("liar", "unqualified") in outcomes and ("honest", "qualified") in outcomes
    assert next(e for e in events if e["outcome"] == "unqualified")["class"] == models.BAD_OUTPUT


def test_the_probe_is_a_fresh_nonce_so_a_canned_reply_cannot_pass():
    a, b = selected(Route("a")), selected(Route("b"))
    models.ModelRouter([a]).complete("s", "u")
    models.ModelRouter([b]).complete("s", "u")
    (ta,), (tb,) = probes(a), probes(b)
    assert ta != tb and ta.startswith("GREG-QUALIFY-")

    class Replay(Route):          # answers every probe with a token it saw earlier
        def complete(self, system, user, *, budget_usd=None):
            self.seen.append((system, user))
            return {"text": ta if system == models.QUALIFY_SYSTEM else "ANSWER", "cost_usd": 0.0}
    replay = selected(Replay("replay"))
    with pytest.raises(models.RouteError, match="did not echo"):
        models.ModelRouter([replay]).complete("s", "u")
    assert prompts(replay) == []


def test_a_route_is_probed_once_and_the_probe_is_paid_from_the_same_budget():
    route = selected(Route("r", cost=0.01))
    router = models.ModelRouter([route])
    first = router.complete("s", "one", budget_usd=1.0)
    second = router.complete("s", "two", budget_usd=1.0)
    assert len(probes(route)) == 1 and prompts(route) == ["one", "two"]
    assert first["cost_usd"] == pytest.approx(0.02) and second["cost_usd"] == pytest.approx(0.01)


def test_a_qualification_survives_a_restart_through_the_recorded_evidence():
    events = []
    models.ModelRouter([selected(Route("r", model="m1"))], record=events.append).complete("s", "u")
    again = selected(Route("r", model="m1"))
    router = models.ModelRouter([again])
    for event in events:               # what Body._refresh_builder replays from the ledger
        router.observe(event)
    router.complete("s", "u")
    assert probes(again) == [] and prompts(again) == ["u"]
    changed = selected(Route("r", model="m2"))    # another model on the same route is a new route
    router = models.ModelRouter([changed])
    for event in events:
        router.observe(event)
    router.complete("s", "u")
    assert len(probes(changed)) == 1


def test_a_probe_answered_by_a_substituted_model_does_not_qualify():
    route = selected(Route("r", substituted=True))
    with pytest.raises(models.RouteError):
        models.ModelRouter([route]).complete("s", "u")
    assert prompts(route) == []


def test_a_route_no_signed_selection_named_is_not_probed():
    route = Route("plain")
    models.ModelRouter([route]).complete("s", "u")
    assert route.seen == [("s", "u")]


class Journal:
    def __init__(self, selections):
        self.selections = selections

    def replay(self, kind):
        assert kind == "model.configured"
        return [type("E", (), {"payload": {"selection": s}})() for s in self.selections]


def test_a_signed_selection_marks_exactly_its_routes():
    assert "qualify_routes" not in models.effective_route_config({"order": ["ollama"], "ollama_model": "a:b"},
                                                                 Journal([]))
    config = models.effective_route_config({}, Journal([{"order": ["ollama"], "ollama_model": "a:b"}]))
    assert config["qualify_routes"] == ["ollama"]
    routes, _ = models.available_routes(config=config)
    assert [getattr(r, "needs_qualification", False) for r in routes] == [True]
    routes, _ = models.available_routes(config={"order": ["ollama"], "ollama_model": "a:b"})
    assert [getattr(r, "needs_qualification", False) for r in routes] == [False]


def _factory(port):
    def factory(secrets, config):
        routes, _ = models.available_routes(secrets, config=dict(config["models"]))
        for route in routes:
            route.port = port
        return builders.ModelBuilder(models.ModelRouter(routes))
    return factory


def _posts(kind):
    return [c for c in LocalOllama.calls if c[0] == "POST"
            and (c[2]["messages"][0]["content"] == models.QUALIFY_SYSTEM) == (kind == "probe")]


def test_on_a_real_body_a_newly_selected_route_is_qualified_before_any_prompt_and_only_once(tmp_path, server):  # noqa: F811
    home, key, body_id, _ = make_body(tmp_path)
    LocalOllama.mode = "liar"
    with Body(home, builder=_factory(server)) as body:
        body.apply(signed(key, body_id, "MODEL_ROUTE_SET", {"order": ["ollama"], "ollama_model": "test:small"}))
        with pytest.raises(models.RouteError, match="qualification"):
            body.builder.router.complete("s", "the mission prompt", budget_usd=0)
        assert len(_posts("probe")) == 1 and _posts("prompt") == []
        assert [e.payload["outcome"] for e in body.journal.replay("model.route")] == ["unqualified"]
    LocalOllama.mode = "ok"
    LocalOllama.calls = []
    with Body(home, builder=_factory(server)) as body:
        body.builder.router.complete("s", "the mission prompt", budget_usd=0)
        assert len(_posts("probe")) == 1 and len(_posts("prompt")) == 1
        qualified = [e.payload for e in body.journal.replay("model.route") if e.payload["outcome"] == "qualified"]
        assert [q["qualification"] for q in qualified] == ["ollama:test:small|test:small"]
    LocalOllama.calls = []
    with Body(home, builder=_factory(server)) as body:      # after a restart the ledger's qualification holds
        body.builder.router.complete("s", "again", budget_usd=0)
        assert _posts("probe") == [] and len(_posts("prompt")) == 1
        body.apply(signed(key, body_id, "MODEL_ROUTE_SET", {"order": ["ollama"], "ollama_model": "test:better"}))
        body.builder.router.complete("s", "on the new model", budget_usd=0)
        assert len(_posts("probe")) == 1          # a newly selected model is probed again


def test_the_console_does_not_probe_a_route_the_body_already_qualified(tmp_path, server):  # noqa: F811
    from greg import planner
    from greg.console import Console
    from tests.unit.test_greg_interface import inventory
    home, key, body_id, _ = make_body(tmp_path)

    def transport(selection):
        routes, _ = models.available_routes(config=selection)
        for route in routes:
            route.port = server
        return models.ModelRouter(routes) if routes else None

    with Body(home, builder=_factory(server)) as body:
        body.apply(signed(key, body_id, "MODEL_ROUTE_SET", {"order": ["ollama"], "ollama_model": "test:small"}))
        body.builder.router.complete("s", "u", budget_usd=0)            # the body qualifies the route
    LocalOllama.calls = []
    ctx = planner.PlannerContext(read_roots=(), capabilities=inventory(), repositories={})
    console = Console(home, key=key, transport_factory=transport, planner_context=ctx)
    console.ask("Tell me if my repository is dirty")
    assert _posts("probe") == [] and len(_posts("prompt")) == 1
