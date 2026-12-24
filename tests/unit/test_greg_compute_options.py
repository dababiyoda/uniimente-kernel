"""S48.A2, S71.A2: a COMPUTE ask tests the optimization first, then compares priced options at measured use.

Real ledgers; telemetry and step times are emitted at fixed ledger times, so every figure is exact.
"""
import ast
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path

import pytest

from greg import asks, compute, compute_options as co
from greg.body import Body
from tests.greg_fixtures import Clock, make_body
from tests.unit.test_greg_compute_closure import CPU, compute_asks, emit, fixture_journal, step, window

ROOT = Path(__file__).resolve().parents[2]
TODAY = datetime.now(timezone.utc).date()
NOW = datetime.now(timezone.utc)
CLOUD = {"usd_per_hour": 0.5, "source": "provider price page", "as_of": TODAY.isoformat()}
NODE = {"usd": 900, "life_months": 36, "source": "shop quote", "as_of": TODAY.isoformat()}    # $25 a month: 50 h
START = datetime(2026, 11, 1, tzinfo=timezone.utc)


def at(hours: float) -> str:
    return (START + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def sampled(journal, hours, busy, *, resource="cpu", first=0.0):
    """One sample an hour; ``busy(h)`` says whether the resource is constrained at hour h."""
    field, high, low = {"cpu": ("load_ratio", 1.5, 0.2), "disk": ("disk_free_ratio", 0.05, 0.5)}[resource]
    base = {"cores": 4, "load_ratio": 0.2, "disk_free_ratio": 0.5}
    for i in range(int(hours) + 1):
        h = first + i
        emit(journal, "compute.telemetry", {**base, "at": at(h), field: high if busy(h) else low}, at(h), f"t{h}")


def prices(home, **entries):
    (home / co.PRICES_FILE).write_text(json.dumps(entries))


def steps(journal, name, seconds, hour, tag):
    for i, s in enumerate(seconds):
        begin = START + timedelta(hours=hour, minutes=i)
        step(journal, f"m:{tag}", f"{tag}{i}", name, begin.strftime("%Y-%m-%dT%H:%M:%SZ"),
             (begin + timedelta(seconds=s)).strftime("%Y-%m-%dT%H:%M:%SZ"))


def asked_twice(home, after, *, before=(20, 21, 22, 23, 24, 25), busy_until=80):
    """A first ask naming cognition.solve, withdrawn at hour 50, then ``after`` step times and a new window."""
    journal = fixture_journal()
    sampled(journal, 48, lambda h: h >= 44)
    steps(journal, "cognition.solve", before, 48 - 1 + 0.1, "b")        # inside the window's last hour
    emit(journal, "compute.telemetry", {"at": at(49), "cores": 4, "load_ratio": 1.5, "disk_free_ratio": 0.5},
         at(49), "close")
    first = compute.recommend(journal, home)
    assert first["evidence"]["workload"]["heaviest"]["capability"] == "cognition.solve"
    emit(journal, "decision.withdrawn", {"request_id": first["request_id"], "reason": "optimized"}, at(50), "w")
    steps(journal, "cognition.solve", after, 51, "a")
    sampled(journal, busy_until - 52, lambda h: True, first=52)
    return first, compute.recommend(journal, home)


# --- the optimization is tested before capacity is compared --------------------------------------------------------

def test_the_first_ask_recommends_optimizing_and_never_hardware_even_when_prices_are_known(tmp_path):
    prices(tmp_path, cloud=CLOUD, node=NODE)
    journal = fixture_journal()
    sampled(journal, 48, lambda h: True)
    ask = compute.recommend(journal, tmp_path)
    assert ask["evidence"]["options"]["optimization"]["result"] == "UNTESTED"
    assert ask["recommendation"].startswith("optimize the heaviest measured workload first")
    assert ask["evidence"]["options"]["comparison"]["cheaper"] == "node"         # shown, not yet recommended
    asks.validate(ask)
    assert asks.screen(ask) == []


def test_a_helpful_optimization_is_reported_before_the_cheaper_option_is_named(tmp_path):
    prices(tmp_path, cloud=CLOUD, node=NODE)
    _first, ask = asked_twice(tmp_path, (5, 5, 6, 6, 7, 7))
    tested = ask["evidence"]["options"]["optimization"]
    assert tested["result"] == "IMPROVED" and tested["p_value"] <= compute.ALPHA
    assert (tested["median_before"], tested["median_after"]) == (22.5, 6.0)
    assert "22.5 s to 6.0 s" in ask["recommendation"] and "is the cheaper option" in ask["recommendation"]
    asks.validate(ask)
    assert asks.screen(ask) == [] and "no ROI claim" not in ask["uncertainty"]


def test_an_optimization_that_changed_nothing_is_said_to_have_changed_nothing(tmp_path):
    _first, ask = asked_twice(tmp_path, (20, 21, 22, 23, 24, 25))
    assert ask["evidence"]["options"]["optimization"]["result"] == "NOT_IMPROVED"
    assert "did not fall beyond chance" in ask["recommendation"]
    assert "no price for cloud and node" in ask["recommendation"] and co.PRICES_FILE in ask["recommendation"]
    assert "unpriced: no ROI claim" in ask["uncertainty"]


def test_too_few_steps_after_the_answer_keep_optimization_first(tmp_path):
    prices(tmp_path, cloud=CLOUD, node=NODE)
    _first, ask = asked_twice(tmp_path, (5, 5))
    assert ask["evidence"]["options"]["optimization"]["result"] == "UNTESTED"
    assert ask["recommendation"].startswith("optimize the heaviest measured workload first")


# --- the comparison ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("busy_of_24, cheaper", [(1, "cloud"), (12, "node")])
def test_the_cheaper_option_follows_measured_hours_against_the_break_even(tmp_path, busy_of_24, cheaper):
    journal = fixture_journal()
    sampled(journal, 48, lambda h: h % 24 <= busy_of_24)
    use = co.constrained_use(journal, "cpu")
    # two full days: busy_of_24 whole intervals each day, projected to 30 days
    assert use["constrained_hours"] == 2.0 * busy_of_24 and use["hours_per_30_days"] == 30.0 * busy_of_24
    prices(tmp_path, cloud=CLOUD, node=NODE)
    found = co.compare(use, co.read_prices(tmp_path, now=NOW))
    assert found["break_even_hours"] == 50.0 and found["node_usd_per_30_days"] == 25.0
    assert found["cloud_usd_per_30_days"] == 15.0 * busy_of_24 and found["cheaper"] == cheaper


def test_time_the_body_was_down_is_not_constrained_time():
    journal = fixture_journal()
    sampled(journal, 24, lambda h: True)
    sampled(journal, 24, lambda h: True, first=100)                  # 76 hours without a sample between
    use = co.constrained_use(journal, "cpu")
    assert use["constrained_hours"] == 48.0 and use["history_hours"] == 124.0


def test_less_than_a_day_of_history_is_not_projected(tmp_path):
    journal = fixture_journal()
    sampled(journal, 23, lambda h: True)
    prices(tmp_path, cloud=CLOUD, node=NODE)
    found = co.compare(co.constrained_use(journal, "cpu"), co.read_prices(tmp_path, now=NOW))
    assert found["cheaper"] is None and "less than 24 hours" in found["reason"]


def test_a_full_disk_is_not_answered_with_cloud_or_a_node(tmp_path):
    prices(tmp_path, cloud=CLOUD, node=NODE)
    journal = fixture_journal()
    sampled(journal, 48, lambda h: True, resource="disk")
    found = co.compare(co.constrained_use(journal, "disk"), co.read_prices(tmp_path, now=NOW))
    assert found["cheaper"] is None and "does not add disk" in found["reason"]


def test_a_stale_price_is_shown_and_decides_nothing(tmp_path):
    old = (TODAY - timedelta(days=co.PRICE_MAX_AGE_DAYS + 1)).isoformat()
    prices(tmp_path, cloud={**CLOUD, "as_of": old}, node=NODE)
    journal = fixture_journal()
    sampled(journal, 48, lambda h: True)
    ask = compute.recommend(journal, tmp_path)
    found = ask["evidence"]["options"]["comparison"]
    assert found["cheaper"] is None and "cloud price is more than 90 days old" in found["reason"]
    assert "stale" in ask["options"][1]["cost"] and "$0.5000 an hour" in ask["options"][1]["cost"]


# --- the founder's price file --------------------------------------------------------------------------------------

@pytest.mark.parametrize("entry, says", [
    ({**CLOUD, "usd_per_hour": 0}, "positive number"), ({**CLOUD, "usd_per_hour": True}, "positive number"),
    ({**CLOUD, "usd_per_hour": "0.5"}, "positive number"), ({**CLOUD, "usd_per_hour": float("nan")}, "positive number"),
    ({**CLOUD, "usd_per_hour": float("inf")}, "positive number"), ({**CLOUD, "source": " "}, "source"),
    ({k: v for k, v in CLOUD.items() if k != "source"}, "source"), ({**CLOUD, "as_of": "yesterday"}, "YYYY-MM-DD"),
    ({**CLOUD, "as_of": 5}, "YYYY-MM-DD"), ({**CLOUD, "as_of": (TODAY + timedelta(days=2)).isoformat()}, "future"),
    ([1], "not an object")])
def test_a_malformed_price_is_named_and_not_used(tmp_path, entry, says):
    prices(tmp_path, cloud=entry, node=NODE)
    found = co.read_prices(tmp_path, now=NOW)
    assert found["cloud"] is None and found["node"] and says in found["problems"][0]


@pytest.mark.parametrize("text", ["not json", "[]", "[" * 100_000, "{}" + " " * co.PRICES_MAX_BYTES, "\xff"])
def test_a_price_file_that_cannot_be_read_never_stops_the_ask(tmp_path, text):
    (tmp_path / co.PRICES_FILE).write_bytes(text.encode("latin-1"))
    journal = fixture_journal()
    sampled(journal, 48, lambda h: True)
    ask = compute.recommend(journal, tmp_path)
    assert ask["evidence"]["options"]["prices"]["problems"] and "unpriced" in ask["options"][1]["cost"]


def test_a_running_body_reads_the_price_file_in_its_own_home(tmp_path, monkeypatch):
    home, *_ = make_body(tmp_path)
    prices(home, cloud=CLOUD, node=NODE)
    busy = {"at": "2026-10-30T01:00:00Z", "cores": 4, "disk_free_ratio": 0.5, **CPU}
    monkeypatch.setattr(compute, "sample", lambda _home: dict(busy))      # this host's own load must not decide
    with Body(home) as body:
        window(body.journal, "2026-10-30T00:00", **CPU)
    # An awake goal keeps the turn active; a body with nothing live measures nothing (directive section 29).
    monkeypatch.setattr(Body, "tick", lambda self: {"missions": [], "gravity": {}})
    Body(home, clock=Clock()).run(tick_seconds=0, max_ticks=1, telemetry_every=2)
    with Body(home) as body:
        ask = compute_asks(body.journal)[-1]
    assert "$900.00 once" in ask["options"][2]["cost"] and "shop quote" in ask["options"][2]["cost"]


def test_the_options_module_reads_only_and_reaches_no_network():
    tree = ast.parse((ROOT / "greg/compute_options.py").read_text())
    names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert names <= {"__future__", "datetime", "json", "pathlib", "statistics", "greg"}
    called = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not called & {"emit", "record", "write_text", "write_bytes", "open", "run"}
