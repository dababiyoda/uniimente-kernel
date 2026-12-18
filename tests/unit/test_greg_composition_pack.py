"""P6 v7: forecast_then_pack lays one CI run's jobs onto K runners from each job's duration history.

Synthetic histories only; no Canonical CI record is read here. The two genomes start withheld and are attached in an
in-memory registry view, as the frozen evaluations do. Nothing changes a body or creates authority.
"""
from itertools import product

import pytest

pytest.importorskip("ortools")

from greg.cognition import composition as C  # noqa: E402
from greg.cognition.contracts import CognitionError  # noqa: E402
from greg.cognition.cortex import reason, registry_view  # noqa: E402

GENOMES = ("cognition.forecast_quantile", "cognition.binpack_cpsat")


def attached():
    registry = registry_view()
    for cid in GENOMES:
        registry.set_state(cid, "ATTACHED")
    return registry


def history(level, n=80, wobble=(0.97, 1.03, 1.0, 0.99, 1.01)):
    return [round(level * wobble[i % len(wobble)], 3) for i in range(n)]


JOBS = {"tests": 5400, "mutants-a": 4200, "mutants-b": 3900, "browser": 600, "seed": 2100, "schemas": 40,
        "oci": 70, "one-machine": 1300}


def payload(jobs=JOBS, count=3, quantile=0.5):
    return {"job_histories": [{"job": name, "history": history(level)} for name, level in jobs.items()],
            "runners": {"count": count, "quantile": quantile}}


def chain(p, **kw):
    return {"problem_id": "pack", "chain": {"question": "lay the run onto the runners", "payload": p, **kw}}


def brute_force(sizes, k):
    best = None
    for assignment in product(range(k), repeat=len(sizes)):
        loads = [0] * k
        for size, runner in zip(sizes, assignment):
            loads[runner] += size
        best = max(loads) if best is None else min(best, max(loads))
    return best


def test_the_ci_geometry_routes_only_to_the_pack_recipe():
    assert C.route(payload()) == "forecast_then_pack"
    assert C.matching(payload()) == ["forecast_then_pack"]
    assert C.RECIPES["forecast_then_pack"]["operations"] == ("forecast_distribution", "bin_packing_min_bins")


@pytest.mark.parametrize("count", [2, 3])
def test_the_plan_is_the_optimal_makespan_of_the_forecast_sizes_and_places_every_job_once(count):
    r = reason(chain(payload(count=count)), registry=attached())
    assert r["state"] == "ANSWERED", r["reason"]
    answer = r["answer"]
    sizes = [answer["sizes"][name] for name in JOBS]
    assert answer["planned_makespan"] == brute_force(sizes, count)
    placed = sorted(job for runner in answer["runners"] for job in runner)
    assert placed == sorted(JOBS) and len(answer["runners"]) == count
    assert answer["planned_loads"] == [sum(answer["sizes"][j] for j in runner) for runner in answer["runners"]]
    assert all(abs(answer["sizes"][name] - level) <= 0.05 * level for name, level in JOBS.items())
    assert sum(1 for b in r["bindings"] if b["slot"].startswith("forecast q0.5")) == len(JOBS)
    stages = [s["stage"] for s in r["stages"]]
    assert stages[:len(JOBS)] == [f"forecast:{name}" for name in JOBS]
    assert stages[len(JOBS):] and all(s.startswith("pack:") for s in stages[len(JOBS):])
    assert all(s["verifier"] for s in r["stages"])
    assert r["authority_created"] is False and r["execution_authority"] == "none"


def test_a_higher_quantile_plans_for_slower_jobs():
    noisy = {"a": [100, 300] * 40, "b": [200, 220] * 40, "c": [150, 160] * 40}
    p50 = reason(chain({"job_histories": [{"job": k, "history": v} for k, v in noisy.items()],
                        "runners": {"count": 2, "quantile": 0.5}}), registry=attached())
    p90 = reason(chain({"job_histories": [{"job": k, "history": v} for k, v in noisy.items()],
                        "runners": {"count": 2, "quantile": 0.9}}), registry=attached())
    assert p50["state"] == p90["state"] == "ANSWERED"
    assert p90["answer"]["sizes"]["a"] > p50["answer"]["sizes"]["a"]
    assert p90["answer"]["planned_makespan"] >= p50["answer"]["planned_makespan"]


def test_as_many_runners_as_jobs_needs_no_packing_probe():
    r = reason(chain(payload(jobs={"x": 100, "y": 50}, count=4)), registry=attached())
    assert r["state"] == "ANSWERED"
    assert sorted(map(tuple, r["answer"]["runners"])) == [(), (), ("x",), ("y",)]
    stages = [s["stage"] for s in r["stages"]]
    assert stages == ["forecast:x", "forecast:y"]


def test_withheld_genomes_make_the_chain_abstain_not_answer():
    r = reason(chain(payload()), registry=registry_view())
    assert r["state"] == "STAGE_ABSTAINED" and r["answer"] is None


def test_a_packing_that_does_not_check_is_refused(monkeypatch):
    real = C._operation

    def lying(reason_, pid, operation, data, **kw):
        out = real(reason_, pid, operation, data, **kw)
        if operation == "bin_packing_min_bins" and out.get("output"):
            out = {**out, "output": {**out["output"], "packing": out["output"]["packing"][1:]}}   # drops a runner
        return out

    monkeypatch.setattr(C, "_operation", lying)
    r = reason(chain(payload()), registry=attached())
    assert r["state"] == "TRANSLATION_FAILED" and r["answer"] is None
    assert any("does not place every job once" in f for f in r["translation_failures"])


@pytest.mark.parametrize("bad, message", [
    ({"job_histories": [{"job": "a", "history": [1] * 9}] * 2, "runners": {"count": 2, "quantile": 0.5}}, "named once"),
    ({"job_histories": [{"job": "a", "history": [1] * 7}], "runners": {"count": 2, "quantile": 0.5}}, "8-999"),
    ({"job_histories": [{"job": "a", "history": [1] * 9 + [0]}], "runners": {"count": 2, "quantile": 0.5}},
     "above 0"),
    ({"job_histories": [{"job": "a", "history": [1] * 9}], "runners": {"count": 0, "quantile": 0.5}}, "1-16"),
    ({"job_histories": [{"job": "a", "history": [1] * 9}], "runners": {"count": True, "quantile": 0.5}}, "1-16"),
    ({"job_histories": [{"job": "a", "history": [1] * 9}], "runners": {"count": 2, "quantile": 1.0}}, "strictly"),
    ({"job_histories": [{"job": "a", "history": [1] * 9}], "runners": {"count": 2}}, "{count, quantile}"),
])
def test_a_malformed_request_is_refused_before_any_stage(bad, message):
    with pytest.raises(CognitionError, match=message):
        C.pack_request(bad)


def test_the_competency_compiler_reaches_the_pack_recipe():
    p = payload(count=2)
    planned = reason({"problem_id": "p", "compile": {"geometry": {"consequence_class": "read_only"}, "data": p,
                                                     "execute": False}}, registry=attached())
    assert planned["state"] == "PLANNED"
    assert planned["method_or_composition_selected"] == "composition:forecast_then_pack"
    r = reason({"problem_id": "p", "compile": {"geometry": {"consequence_class": "read_only"}, "data": p}},
               registry=attached())
    assert r["state"] == "ANSWERED" and r["method_or_composition_selected"] == "composition:forecast_then_pack"
    assert r["result"]["planned_makespan"] == brute_force([r["result"]["sizes"][n] for n in JOBS], 2)
    assert r["authority_created"] is False


# ------------------------------------------------------------------ the recipe's own logic, on a stand-in cortex
def _exact_min_bins(sizes, capacity):
    """The fewest bins of ``capacity`` holding ``sizes`` (brute force; small instances only), canonical packing."""
    n = len(sizes)
    for bins in range(1, n + 1):
        for assignment in product(range(bins), repeat=n):
            loads = [0] * bins
            for size, b in zip(sizes, assignment):
                loads[b] += size
            if max(loads) <= capacity and len(set(assignment)) == bins:
                packing = [[i for i in range(n) if assignment[i] == b] for b in range(bins)]
                return bins, sorted(packing)
    raise AssertionError("unreachable")


def stand_in(monkeypatch, sizes, *, abstain=(), lie=None):
    """Forecasts answer ``sizes`` exactly (``abstain``: these jobs abstain); packing answers the exact minimum, or what
    ``lie`` makes of it."""
    def operation(_reason, pid, operation, data, **kw):
        base = {"receipt_id": pid, "method": operation, "latency": 0.0, "evaluator_result": {"verdict": "VERIFIED"}}
        if operation == "forecast_distribution":
            job = pid.split("/forecast-", 1)[1]
            if job in abstain:
                return {**base, "abstention_state": "ABSTAIN", "output": None}
            return {**base, "abstention_state": "NONE",
                    "output": {"quantiles": {f"{data['levels'][0]:g}": [float(sizes[job])]}}}
        bins, packing = _exact_min_bins(data["item_sizes"], data["bin_capacity"])
        out = {"bins": bins, "packing": packing}
        return {**base, "abstention_state": "NONE", "output": lie(out, data) if lie else out}

    monkeypatch.setattr(C, "_operation", operation)
    monkeypatch.setattr(C, "_answered", lambda r: r["abstention_state"] == "NONE" and r["output"] is not None)


def run_stand_in(sizes, count):
    jobs = [{"job": name, "history": [1.0] * 8} for name in sizes]
    return reason(chain({"job_histories": jobs, "runners": {"count": count, "quantile": 0.5}}),
                  registry=registry_view())


def test_the_bisection_finds_the_exact_optimum_on_every_small_instance(monkeypatch):
    import random
    rng = random.Random(7)
    for trial in range(40):
        sizes = {f"j{i}": rng.randint(1, 60) for i in range(rng.randint(3, 6))}
        count = rng.choice([2, 3])
        stand_in(monkeypatch, sizes)
        r = run_stand_in(sizes, count)
        assert r["state"] == "ANSWERED", (trial, r["reason"])
        assert r["answer"]["planned_makespan"] == brute_force(list(sizes.values()), count), (trial, sizes, count)


def test_one_abstaining_forecast_makes_the_chain_abstain(monkeypatch):
    sizes = {"a": 50, "b": 40, "c": 30}
    stand_in(monkeypatch, sizes, abstain={"b"})
    r = run_stand_in(sizes, 2)
    assert r["state"] == "STAGE_ABSTAINED" and r["answer"] is None and "forecast b" in r["reason"]


def test_a_packing_that_loses_a_job_without_changing_its_bin_count_is_refused(monkeypatch):
    def drop_one(out, _data):
        packing = [list(b) for b in out["packing"]]
        biggest = max(packing, key=len)
        if len(biggest) > 1:
            biggest.pop()
        return {**out, "packing": packing}

    sizes = {"a": 50, "b": 40, "c": 30, "d": 20}
    stand_in(monkeypatch, sizes, lie=drop_one)
    r = run_stand_in(sizes, 2)
    assert r["state"] == "TRANSLATION_FAILED" and r["answer"] is None


def test_a_packing_over_the_capacity_is_refused(monkeypatch):
    sizes = {"a": 50, "b": 40, "c": 30, "d": 20}
    stand_in(monkeypatch, sizes, lie=lambda out, data: {"bins": 1, "packing": [list(range(len(data["item_sizes"])))]})
    r = run_stand_in(sizes, 2)
    assert r["state"] == "TRANSLATION_FAILED" and r["answer"] is None
