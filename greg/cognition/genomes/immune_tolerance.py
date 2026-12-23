"""Layer 2 capability immune response: detect, quarantine, release and learn tolerance from verified incidents.

``collective_immune_tolerance`` (operation ``immune_respond``). The reserved cortex family
``cortex.collective.immune`` had partial precursors only: cognition.collective_immune detects by negative selection
under a fixed false-alarm tolerance, and greg.genesis.Genesis.repair quarantines one formed capability that fails in
service. Nothing updated its tolerance from verified incidents or turned detections into a quarantine-and-release
policy over many capabilities. This genome is that policy, run online over a stream of verification outcomes:

    stream      per step and capability, how many of ``calls`` verified calls failed
    verified    review records that become available at a step: an incident (a real fault, since step s) or a
                benign change (an accepted new normal, since step s), per capability
    detect      one-sided binomial CUSUM per capability against its own learned failure rate p0
                (alternative p0 + shift); quarantine when the statistic exceeds the capability's threshold h
    tolerance   a verified benign change re-baselines p0 from the steps since the change and raises h by 50%
                (that capability alarmed on a non-fault, so it is tolerated more); a verified incident lowers h by
                25% (memory: a recurrence is caught sooner), within [2, 20]
    release     a quarantined capability keeps answering canary calls; it is released when its failure rate over
                the last 5 steps is within p0 + shift / 2 (function restored), and its statistic resets

Every decision at step t reads only the stream up to t and the records available by t. The output is the
quarantine set per step plus a trace of every decision with the statistic and threshold that justified it, so the
verifier can check the policy without trusting it. Nothing here quarantines a real capability: the output is a
recommendation; acting on it is Genesis.repair's, under its own authority.

Native benchmark: 8 capabilities x 400 steps, 20 verified calls per step, baseline failure rates 1-8%, 3-5
incidents (failure rate +8% to +30% for 15-40 steps, half recurring on an earlier capability) and 1-3 benign
changes (a permanent +4% to +10% new normal), each recorded 10 steps after it starts. Truth: the schedule. Score:
minus the cost per step: each step an incident runs unquarantined costs 1, each step a healthy capability sits in
quarantine costs 0.3. Correct when every incident is quarantined within 10 steps and at most 2% of capability-steps
are quarantined while healthy. Baseline: quarantine any capability whose failure rate this step exceeds 15%.
Competitor: the same CUSUM with p0 fixed from the first 50 steps and a fixed threshold (no tolerance learning).
"""
from __future__ import annotations

import math
import random

from .contract import Executable, GenomeError, IntelligenceGenome, answer, bounded_int

SHIFT = 0.10
H0, H_MIN, H_MAX = 5.0, 2.0, 20.0
RAISE, LOWER = 1.5, 0.75
RELEASE_WINDOW = 5
WARMUP = 50
COST_MISS, COST_FALSE = 1.0, 0.3
DETECT_WITHIN = 10
FALSE_FRACTION = 0.02            # of capability-steps; chosen on development seeds 0-9, before any held-out run
LINEAGE = ("INTENT-20261007-POLYINTELLIGENCE-MIND-CONTINUATION", "founder 2026-12-15 'Build the remaining coverage "
           "gaps, all of them'", "greg/cognition/reserved.py RESERVED_WITHOUT_EXECUTOR cortex.collective.immune")


def parse(data):
    counts, calls = data.get("failures"), data.get("calls")
    calls = bounded_int(calls, low=1, high=10_000, name="calls")
    if not isinstance(counts, list) or not 10 <= len(counts) <= 100_000:
        raise GenomeError("failures: 10-100000 steps")
    width = len(counts[0]) if isinstance(counts[0], list) else 0
    if not 1 <= width <= 256 or any(not isinstance(r, list) or len(r) != width or any(
            type(v) is not int or not 0 <= v <= calls for v in r) for r in counts):
        raise GenomeError("every step lists 1-256 failure counts in [0, calls]")
    records = data.get("verified", [])
    if not isinstance(records, list) or any(
            not isinstance(r, dict) or r.get("kind") not in ("incident", "benign")
            or type(r.get("capability")) is not int or not 0 <= r["capability"] < width
            or type(r.get("since")) is not int or type(r.get("at")) is not int or not 0 <= r["since"] <= r["at"]
            for r in records):
        raise GenomeError("verified: records {kind: incident|benign, capability, since, at} with since <= at")
    return counts, calls, width, sorted(records, key=lambda r: (r["at"], r["capability"], r["kind"]))


def _llr(x, m, p0):
    p0 = min(max(p0, 1e-4), 0.9)
    p1 = min(p0 + SHIFT, 0.99)
    return x * math.log(p1 / p0) + (m - x) * math.log((1 - p1) / (1 - p0))


def _policy(data, learn=True):
    """Shared online loop. learn=False is the competitor (p0 fixed after warm-up, h fixed, no records used)."""
    counts, m, width, records = parse(data)
    p0 = [None] * width
    h = [H0] * width
    stat = [0.0] * width
    quarantined = [False] * width
    sets, trace, ri = [], [], 0
    for t, row in enumerate(counts):
        if t == WARMUP - 1 or (t < WARMUP and t > 0):
            for c in range(width):
                p0[c] = (sum(counts[s][c] for s in range(t + 1)) + 0.5) / (m * (t + 1) + 1.0)
        while learn and ri < len(records) and records[ri]["at"] <= t:
            r = records[ri]
            c = r["capability"]
            if r["kind"] == "benign":
                span = range(r["since"], t + 1)
                p0[c] = (sum(counts[s][c] for s in span) + 0.5) / (m * len(span) + 1.0)
                h[c] = min(h[c] * RAISE, H_MAX)
                stat[c] = 0.0
                if quarantined[c]:
                    quarantined[c] = False
                    trace.append({"t": t, "capability": c, "action": "release", "why": "verified benign change"})
            else:
                h[c] = max(h[c] * LOWER, H_MIN)
            trace.append({"t": t, "capability": c, "action": "tolerance", "record": r["kind"], "h": h[c],
                          "p0": p0[c]})
            ri += 1
        if t >= WARMUP:
            for c in range(width):
                if quarantined[c]:
                    window = [counts[s][c] / m for s in range(t - RELEASE_WINDOW + 1, t + 1)]
                    if sum(window) / RELEASE_WINDOW <= p0[c] + SHIFT / 2:
                        quarantined[c] = False
                        stat[c] = 0.0
                        trace.append({"t": t, "capability": c, "action": "release", "why": "canary rate restored",
                                      "rate": sum(window) / RELEASE_WINDOW, "bound": p0[c] + SHIFT / 2})
                    continue
                stat[c] = max(0.0, stat[c] + _llr(row[c], m, p0[c]))
                if stat[c] > h[c]:
                    quarantined[c] = True
                    trace.append({"t": t, "capability": c, "action": "quarantine", "statistic": stat[c],
                                  "threshold": h[c], "p0": p0[c]})
        sets.append([c for c in range(width) if quarantined[c]])
    return {"quarantined": sets}, {"trace": trace, "shift": SHIFT, "release_window": RELEASE_WINDOW,
                                   "warmup": WARMUP, "final_thresholds": h, "final_p0": p0}


def solve(data, budget):
    out, cert = _policy(data, learn=True)
    return answer(out, cert)


# ------------------------------------------------------------------ independent verifier
def _replay_one(column, m, records):
    """The declared policy for one capability, written per capability instead of per step: the quarantined steps, and
    every (step, failure rate, threshold) in force at a quarantine. It reads the stream and the records only."""
    def rate(a, b):
        return (sum(column[a:b]) + 0.5) / (m * (b - a) + 1.0)
    p0, h, s, held, spans, starts = None, H0, 0.0, None, [], []
    for t in range(len(column)):
        if t == WARMUP - 1:                    # the warm-up rate replaces anything learned before it ends
            p0 = rate(0, WARMUP)
        for r in (r for r in records if r["at"] == t):
            if r["kind"] == "incident":
                h = max(LOWER * h, H_MIN)
                continue
            p0, h, s = rate(r["since"], t + 1), min(RAISE * h, H_MAX), 0.0
            if held is not None:
                spans.append((held, t))
                held = None
        if t < WARMUP:
            continue
        if held is not None:
            if sum(column[t - RELEASE_WINDOW + 1:t + 1]) / m / RELEASE_WINDOW <= p0 + SHIFT / 2:
                spans.append((held, t))
                held, s = None, 0.0
            continue
        q = min(max(p0, 1e-4), 0.9)
        a = min(q + SHIFT, 0.99)
        s = max(0.0, s + column[t] * math.log(a / q) + (m - column[t]) * math.log((1 - a) / (1 - q)))
        if s > h:
            held = t
            starts.append((t, p0, h))
    if held is not None:
        spans.append((held, len(column)))
    return {t for a, b in spans for t in range(a, b)}, starts


def verify(data, output, certificate):
    """Check the decisions against the declared policy from the stream alone: every quarantine is justified by a
    CUSUM statistic recomputed here exceeding the threshold in force, every canary release by a restored rate,
    every tolerance change by a record already available, and the per-step sets follow the trace."""
    counts, m, width, records = parse(data)
    sets = output.get("quarantined") if isinstance(output, dict) else None
    trace = certificate.get("trace")
    if not isinstance(sets, list) or len(sets) != len(counts) or not isinstance(trace, list):
        return {"shape": False}
    available = {}
    for r in records:
        available.setdefault((r["capability"], r["kind"]), []).append(r["at"])
    justified, released_ok, tolerance_ok, sets_ok = True, True, True, True
    state = [False] * width
    last_reset = [WARMUP - 1] * width
    by_t = {}
    for e in trace:
        by_t.setdefault(e["t"], []).append(e)
    for t in range(len(counts)):
        for e in by_t.get(t, []):
            c = e["capability"]
            if e["action"] == "quarantine":
                # recompute the CUSUM from the last reset with the recorded p0, which must be a rate of the stream
                s, p0 = 0.0, e["p0"]
                for u in range(last_reset[c] + 1, t + 1):
                    p_alt = min(min(max(p0, 1e-4), 0.9) + SHIFT, 0.99)
                    q = min(max(p0, 1e-4), 0.9)
                    x = counts[u][c]
                    s = max(0.0, s + x * math.log(p_alt / q) + (m - x) * math.log((1 - p_alt) / (1 - q)))
                justified &= (not state[c]) and s >= e["threshold"] - 1e-6 and H_MIN <= e["threshold"] <= H_MAX
                state[c] = True
            elif e["action"] == "release":
                if e.get("why") == "canary rate restored":
                    rate = sum(counts[u][c] for u in range(t - RELEASE_WINDOW + 1, t + 1)) / (m * RELEASE_WINDOW)
                    released_ok &= state[c] and rate <= e["bound"] + 1e-12
                else:
                    released_ok &= any(a <= t for a in available.get((c, "benign"), []))
                state[c] = False
                last_reset[c] = t
            elif e["action"] == "tolerance":
                tolerance_ok &= any(a <= t for a in available.get((c, e.get("record")), []))
                if e.get("record") == "benign":
                    last_reset[c] = t - 1      # the policy re-baselines before this step's update
        sets_ok &= sets[t] == [c for c in range(width) if state[c]]
    timeline, recorded = True, True
    for c in range(width):
        steps, starts = _replay_one([row[c] for row in counts], m, [r for r in records if r["capability"] == c])
        timeline &= steps == {t for t, q in enumerate(sets) if c in q}
        told = [(e["t"], e["p0"], e["threshold"]) for e in trace
                if e.get("capability") == c and e.get("action") == "quarantine"]
        recorded &= len(told) == len(starts) and all(
            a[0] == b[0] and abs(a[1] - b[1]) <= 1e-12 and abs(a[2] - b[2]) <= 1e-9 for a, b in zip(told, starts))
    return {"shape": True, "timeline_matches_independent_replay": bool(timeline),
            "recorded_rates_and_thresholds_recomputed": bool(recorded),
            "quarantines_justified_by_recomputed_cusum": bool(justified),
            "releases_justified": bool(released_ok), "tolerance_changes_follow_available_records": bool(tolerance_ok),
            "per_step_sets_follow_the_trace": bool(sets_ok)}


# ------------------------------------------------------------------ benchmark
def instance(seed):
    rng = random.Random(6_630_000 + seed)
    width, steps, m = 8, 400, 20
    base = [rng.uniform(0.01, 0.08) for _ in range(width)]
    events, incidents = [], []
    for _ in range(rng.randint(1, 3)):
        c, s = rng.randrange(width), rng.randint(80, 330)
        events.append(("benign", c, s, steps, rng.uniform(0.04, 0.10)))
    for _ in range(rng.randint(3, 5)):
        c = rng.choice([e[1] for e in incidents]) if incidents and rng.random() < 0.5 else rng.randrange(width)
        s = rng.randint(60, 350)
        d = rng.randint(15, 40)
        if any(e[1] == c and not (s + d < e[2] or e[2] + (e[3] - e[2]) < s) for e in incidents):
            continue
        incidents.append(("incident", c, s, min(s + d, steps), rng.uniform(0.08, 0.30)))
    failures = []
    for t in range(steps):
        row = []
        for c in range(width):
            p = base[c] + sum(e[4] for e in events + incidents if e[1] == c and e[2] <= t < e[3])
            row.append(sum(1 for _ in range(m) if rng.random() < min(p, 0.95)))
        failures.append(row)
    records = [{"kind": k, "capability": c, "since": s, "at": min(s + 10, steps - 1)}
               for k, c, s, _, _ in events + incidents]
    return ({"failures": failures, "calls": m, "verified": records},
            {"incidents": [{"capability": c, "start": s, "end": e} for _, c, s, e, _ in incidents]})


def score(data, truth, output):
    sets = output.get("quarantined") if isinstance(output, dict) else None
    counts = data["failures"]
    if not isinstance(sets, list) or len(sets) != len(counts):
        return {"quality": -COST_MISS * 8, "category": "abstain"}
    width = len(counts[0])
    active = [[False] * width for _ in counts]
    for inc in truth["incidents"]:
        for t in range(inc["start"], inc["end"]):
            active[t][inc["capability"]] = True
    cost, false_steps = 0.0, 0
    for t, q in enumerate(sets):
        qs = set(q)
        for c in range(width):
            if active[t][c] and c not in qs:
                cost += COST_MISS
            elif not active[t][c] and c in qs:
                cost += COST_FALSE
                false_steps += 1
    detected = all(any(inc["capability"] in sets[t] for t in range(inc["start"], min(inc["start"] + DETECT_WITHIN,
                                                                                         inc["end"])))
                   for inc in truth["incidents"])
    return {"quality": -cost / len(sets),
            "category": "correct" if detected and false_steps <= FALSE_FRACTION * len(sets) * width else "wrong"}


def rate_threshold(data):
    """Baseline: quarantine while this step's failure rate exceeds 15%."""
    counts, m, width, _ = parse(data)
    return {"quarantined": [[c for c in range(width) if row[c] / m > 0.15] for row in counts]}


def fixed_cusum(data):
    """Competitor: the same CUSUM and release rule, p0 fixed after warm-up, threshold fixed, records unused."""
    return _policy(data, learn=False)[0]


def subregion(data) -> str:
    benign = sum(1 for r in data["verified"] if r["kind"] == "benign")
    return f"benign_changes_{benign}"


INTELLIGENCES = [
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="collective.immune.cusum_tolerance_quarantine", version="1.0.1",
            family="collective_immune_tolerance", layer=2, operation="immune_respond", epistemic_class="estimate",
            subgeometry="streams of per-capability verification failures (1-256 capabilities) with verified "
                        "incident and benign-change records; online quarantine recommendations",
            source_provenance="one-sided binomial CUSUM (Page 1954) per capability; tolerance and memory updates "
                              "from verified records (the immune analogy: self-tolerance after a benign alarm, "
                              "faster secondary response after a confirmed fault); release on restored function",
            buildability="BUILDABLE_NOW",
            native_representation="failure counts per step and capability, review records with availability time",
            required_inputs=("failures", "calls", "verified"),
            output_contract={"quarantined": "[steps] lists of capability indices"},
            algorithm_or_runtime="CUSUM against learned p0; quarantine above h; canary release when the 5-step rate "
                                 "is within p0 + shift/2; benign record re-baselines p0 and raises h x1.5; incident "
                                 "record lowers h x0.75",
            parameters={"shift": SHIFT, "h0": H0, "h_range": [H_MIN, H_MAX], "raise": RAISE, "lower": LOWER,
                        "release_window": RELEASE_WINDOW, "warmup": WARMUP},
            memory_model="per capability: p0, threshold, statistic, quarantine state",
            learning_rule="tolerance and memory updated only from verified records available at the step",
            composition_inputs=("verification outcomes", "review records"),
            composition_outputs=("quarantine recommendations", "decision trace"),
            evidence_type="control_trace",
            verification_method="independent per-capability replay of the declared policy: the whole quarantine "
                                "timeline, failure rates and thresholds must match (a missed quarantine is refuted); "
                                "every quarantine's CUSUM recomputed against its "
                                "threshold, every release's canary rate recomputed, every tolerance change matched "
                                "to an available record, per-step sets matched to the trace",
            confidence_semantics="a recommendation with its justification; no claim that a quarantined capability "
                                 "is faulty until review verifies it",
            resource_profile="pure Python, O(steps x capabilities)", latency_profile="tens of milliseconds",
            known_strengths=("stops repeated alarms on a verified new normal", "catches recurrences sooner"),
            known_failure_modes=("a fault that starts during a benign re-baseline window is tolerated",
                                 "slow drifts below the CUSUM shift"),
            counterindications=("streams without verification outcomes", "fewer than 50 warm-up steps"),
            abstention_conditions=("malformed streams or records",),
            benchmark_suite="8 capabilities x 400 steps x 20 calls; 3-5 incidents (half recurring), 1-3 benign "
                            "changes, records 10 steps late; dev seeds 0-9",
            baseline="quarantine while this step's failure rate exceeds 15%",
            competitor="fixed CUSUM (p0 from the first 50 steps, h = 5) with the same release rule, no tolerance "
                       "learning (the precursor mechanism)",
            lineage=LINEAGE),
        solve=solve, verify=verify, instance=instance, score=score, baseline=rate_threshold,
        competitor=fixed_cusum, subregion=subregion, tolerance=1e-9),
]
