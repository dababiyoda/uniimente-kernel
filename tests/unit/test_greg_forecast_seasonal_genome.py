"""The seasonal forecaster genome (forecast_seasonal_quantile): the capability #374's refusal names as missing."""
import copy
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from greg.cognition import composition  # noqa: E402
from greg.cognition.genomes import forecasting as F  # noqa: E402
from greg.cognition.genomes import forecasting_seasonal as S  # noqa: E402

LEVELS = list(F.LEVELS)


def weekly(n):
    return [40 + 0.25 * d + (6, -3, 2, -5, 4, -1, 0)[d % 7] for d in range(n)]


def data(history, horizon=13):
    return {"history": [round(v, 4) for v in history], "horizon": horizon, "levels": LEVELS}


def test_one_definition_of_seasonal_strength_serves_the_refusal_and_the_genome():
    assert composition.seasonality is S.seasonality and composition.SEASONAL_LIMIT == S.STRONG == 0.9
    assert S.seasonality(weekly(120)) == (7, S.seasonality(weekly(120))[1]) and S.seasonality(weekly(120))[1] > 0.99


def test_a_seasonal_answer_is_independently_verified_on_every_check():
    d = data(weekly(150))
    r = S.solve(d, {})
    assert r["status"] == "ANSWER" and r["certificate"]["period"] == 7
    checks = S.verify(d, r["output"], r["certificate"])
    assert checks and all(checks.values()), checks


def test_tampered_answers_are_refuted():
    d = data(weekly(150))
    r = S.solve(d, {})
    out, cert = r["output"], r["certificate"]
    bumped = copy.deepcopy(out)
    bumped["quantiles"]["0.9"][3] *= 1.05
    assert S.verify(d, bumped, cert)["quantiles_recomputed"] is False
    moved = copy.deepcopy(out)
    moved["point"][0] += 1.0
    assert S.verify(d, moved, cert)["point_recomputed"] is False
    for period in (14, 5):                                    # a multiple of the true cycle, and a wrong one
        assert S.verify(d, out, {**cert, "period": period})["period_is_the_strongest"] is False
    shifted = {**cert, "log_indices": cert["log_indices"][1:] + cert["log_indices"][:1]}
    assert S.verify(d, out, shifted)["indices_recomputed"] is False
    assert S.verify(d, out, {**cert, "alpha": 0.9 if cert["alpha"] != 0.9 else 0.1})[
        "parameters_are_the_grid_selection"] is False


def test_it_answers_the_rehearsal_shape_the_damped_trend_genome_misreads():
    """The 2026-11-22 task-B history (72 days, an exact weekly pattern on a slow trend): the continuation is known."""
    history, truth = weekly(72), weekly(72 + 13)[72:]
    d = data(history)
    seasonal = S.solve(d, {})["output"]
    trend = S.damped_trend(d)

    def loss(out):
        return F.score({**d, "history": history}, {"actual": truth}, out)["quality"]
    assert loss(seasonal) > loss(trend)
    worst = max(abs(p - a) for p, a in zip(seasonal["point"], truth))
    assert worst < 3.0 and worst < 0.5 * max(abs(p - a) for p, a in zip(trend["point"], truth))   # 2.66 vs 8.85


def test_a_declared_period_is_used_and_checked():
    d = {**data(weekly(150)), "period": 7}
    r = S.solve(d, {})
    assert r["certificate"]["period"] == 7 and r["certificate"]["period_declared"] is True
    assert all(S.verify(d, r["output"], r["certificate"]).values())
    assert S.verify(d, r["output"], {**r["certificate"], "period": 14})["period_is_the_declared_one"] is False


def test_the_benchmark_reads_only_training_splits_and_its_heldout_seeds_draw_unused_data():
    from greg.cognition.genomes import admission as A
    pool = S.pool()
    assert len(pool) == 1260 and len({sid for sid, _ in pool}) == 40
    train = {s["id"]: s["train"] for s in F.admission_series()}
    reserved = {s["id"] for s in F.m4_weekly()["series"] if s["category"] in F.RESERVED}
    for seed in range(10):
        d, truth = S.instance(seed)
        sid, o = d["series_id"], d["origin"]
        assert sid not in reserved and o + 13 <= len(train[sid])                    # never a test split
        assert d["history"] == train[sid][:o] and truth["actual"] == train[sid][o:o + 13]
        assert S.seasonality(d["history"])[1] >= S.STRONG                           # the native geometry
    # v11's held-out seeds were fresh against every freeze made before it, and v11's own freeze now spends them. A later
    # freeze may use the same integers for other families (#496 did): that cannot unmake this family's freshness.
    heldout, v11 = range(2100, 2130), A.EVIDENCE / "2026-12-15-v11"
    freezes = {p.parent: json.loads(p.read_text()) for p in A.EVIDENCE.glob("*/freeze.json")}
    seeds = {d: set(f["inputs"].get("heldout_seeds", [])) for d, f in freezes.items()}
    earlier = set().union(*(seeds[d] for d, f in freezes.items() if f["frozen_at"] < freezes[v11]["frozen_at"]))
    later = set().union(*(seeds[d] for d, f in freezes.items() if f["frozen_at"] > freezes[v11]["frozen_at"]))
    others = earlier | (A.spent_seeds(exclude=v11) - later)          # operation freezes included
    assert A.reused_instances(["forecast_seasonal_quantile"], heldout, others) == {}
    assert not set(heldout) & (others | set(A.DEV_SEEDS) | set(A.P8_RESERVED))
    assert set(heldout) <= A.spent_seeds()
