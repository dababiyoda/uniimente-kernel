"""Layer 4 developmental intelligence: bounded, selective membranes between compartments of a tissue under damage.

The 2026-10-21 coverage record (``docs/collaboration/MIND-COVERAGE-2026-10-21.json``, item ``L4.bounded_membranes``)
lists bounded membranes as INVENTORIED: "isolation is process/Landlock confinement, not a developmental membrane"
(``greg/isolation.py`` confines processes; nothing decides how much a compartment should exchange with its
neighbours). Effect, not metaphor: a system made of compartments that share a resource keeps more of its function
under damage when every boundary passes a *bounded* flux and closes *selectively* (inflow from a neighbour that looks
contaminated, never its own help to that neighbour) than when its compartments are fully isolated or fully mixed.
Nothing here is a simulated cell; "membrane" is a per-boundary flux bound plus a one-way closure rule. The
engineering analogues are bulkheads and circuit breakers (Nygard 2007) and controlled islanding of power grids.

Native geometry (a *simulated world*, synthetic): K compartments on a declared graph of boundaries. Each compartment
has a supply and a demand per step; a compartment in deficit receives surplus from its neighbours through open
boundaries (one round per step, proportional to requests, capped by each boundary's bound). Two kinds of damage,
drawn from a declared model whose realisations are hidden from every arm:

* supply failure: a compartment loses its whole supply for a few steps (sharing is what saves it);
* contamination: an agent injected into a compartment grows with an Allee threshold a (Allee 1931): below a it is
  cleared, above a it takes over. Exchange carries it: inflow f from neighbour j at concentration c_j mixes into the
  receiver's volume (its demand). Neighbours see a compartment's contamination only after a detection lag L.

Function of a compartment in a step: min(1, (supply + inflow) / demand) x (1 - contamination). The quality of a
membrane design is the demand-weighted function over all steps, averaged over hidden damage realisations.

A design is, per directed boundary j -> k: ``bound`` (maximum inflow per step, or null for unbounded),
``close_on_source`` (the boundary closes while j's observed contamination is at least this) and ``close_on_target``
(closes while k's observed contamination is at least this). The exchange protocol is fixed and declared; arms differ
only in their design.

* ``develop_membranes`` (``design_bounded_membranes``). Mechanism:

  1. a safe-dose cap per receiver, from the declared growth g and Allee threshold a: an agent below a is cleared at
     rate at most h* = g a^2 / 4 per step (the maximum of g c (a - c), the low-concentration decay of the Allee
     law); sustained inflow F from fully contaminated neighbours adds at most F / (V + F) per step, so total inflow
     at most SAFETY x V h* / (1 - h*) keeps a clean receiver below a (the continuous-time argument; SAFETY = 0.5
     covers the discrete step). Each of a receiver's boundaries gets an equal share of that cap;
  2. the permeability grid ``MB_GRID`` spans the whole range: multiples of the safe cap (0.5 and 1 carry the
     guarantee; 4 and 16 trade it for sharing), shares of the receiver's demand per boundary (0.25 to 2, the scale at
     which a compartment that lost its supply can be carried) and unbounded; selective closure shuts inflow from a
     neighbour observed contaminated and keeps outflow to it open (mode "inflow"), or closes both ways ("both");
  3. the permeability and the closure mode are chosen by simulating the declared damage model on the candidate's
     own sampled realisations (``MB_SAMPLES``, seeded by the request's digest), ties to the most bounded design. The
     search contains the competitor's design (unbounded, both directions), so the candidate can lose to it only
     through sampling error.

Development finding, recorded before any held-out run (disclosure in ``notes``): on seeds 0-9 the search chose
inflow-only closure on every seed and unbounded permeability on 8; on seed 8 (no contamination) the bound 2 x demand
share tied unbounded and won the tie-break, and on seed 7 it scored 0.8132 against unbounded's 0.8131. No tighter
bound paid in this world (supply failures are frequent and contamination events rare, so a bound costs more sharing
than the dose it blocks once inflow closes on detection). The measured edge over the competitor is the one-way
(selective) closure, not the bound.

Arms (declared before any development run):
* baseline: fully isolated compartments (every bound 0); no damage spreads and nothing is shared;
* competitor: open sharing with circuit-breaker quarantine, the established practice: unbounded boundaries that
  close in both directions while either side is observed contaminated (detection threshold of the model). Fully
  open sharing without quarantine is reported as an alternative arm (``membranes_open``), not used by the rule.

Verification (independent of the solver's search): every directed boundary of the graph appears exactly once with
well-formed fields; h* is recomputed in closed form (the solver maximises numerically); every bound is recomputed
from the declared design and the closed-form cap; the thresholds follow the declared closure mode; the declared
choice is the maximum of the certificate's search table under the tie rule and the table covers the declared grid;
the guarantee flag holds exactly when m <= 1. The verifier cannot recompute the function (the damage realisations are
hidden); ``score`` does, by its own simulation of the generator's hidden realisations.

Everything is read-only computation: no files, network, subprocesses or environment access, and no output of any
method here creates authority. Development seeds 0-9 only.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import time

from .contract import Executable, GenomeError, IntelligenceGenome, answer, bounded_int, finite

LINEAGE = ("INTENT-20261007-POLYINTELLIGENCE-MIND-CONTINUATION", "INTENT-20261007-VERIFIED-POLYINTELLIGENCE-LIFT",
           "INTENT-20261021-MIND-MAXIMUM-CONTINUATION section 4 (restore the full five-layer scope)",
           "INTENT-0030 effect-not-metaphor",
           "MIND-COVERAGE-2026-10-21: L4.bounded_membranes INVENTORIED ('isolation is process/Landlock confinement, "
           "not a developmental membrane'; precursor develop_repair)",
           "v11 coverage-gap wave, lane A (board claim on issue #96)")
MB_MAX_COMPARTMENTS, MB_MAX_STEPS = 40, 200
# The design grid, in tie-break order (most bounded first): (rule, level). "safe_cap": level x the receiver's
# safe-dose share; "demand_share": level x the receiver's demand / its number of boundaries; "unbounded".
MB_GRID = (("safe_cap", 0.5), ("safe_cap", 1.0), ("safe_cap", 4.0), ("safe_cap", 16.0), ("demand_share", 0.25),
           ("demand_share", 0.5), ("demand_share", 1.0), ("demand_share", 2.0), ("unbounded", None))
MB_CLOSURES = ("inflow", "both")
MB_SAMPLES = 8
MB_TRUTH_SCENARIOS = 8
SAFETY = 0.5
_DEV = "seeds 0-9 dev, held-out seeds fixed by the admission freeze"
_MODEL_KEYS = ("steps", "failure_rate", "failure_steps", "injection_rate", "injection_size", "growth", "allee",
               "detection_lag", "detection_threshold")


# ------------------------------------------------------------------ request
def _inputs(data):
    if not isinstance(data, dict) or set(data) != {"compartments", "membranes", "damage_model"}:
        raise GenomeError("data: {'compartments', 'membranes', 'damage_model'}")
    comps = data["compartments"]
    if not isinstance(comps, list) or not 2 <= len(comps) <= MB_MAX_COMPARTMENTS:
        raise GenomeError(f"compartments: 2-{MB_MAX_COMPARTMENTS}")
    supply, demand = [], []
    for c in comps:
        if not isinstance(c, dict) or set(c) != {"supply", "demand"}:
            raise GenomeError("compartment: {'supply', 'demand'}")
        supply.append(finite(c["supply"], low=0.0, high=1e6, name="supply"))
        demand.append(finite(c["demand"], low=1e-6, high=1e6, name="demand"))
    k = len(comps)
    edges = data["membranes"]
    if not isinstance(edges, list) or not edges or len(edges) > k * (k - 1) // 2:
        raise GenomeError("membranes: a non-empty list of [j, k] pairs")
    pairs = set()
    for e in edges:
        if not isinstance(e, list) or len(e) != 2:
            raise GenomeError("membrane: [j, k]")
        j, i = (bounded_int(x, low=0, high=k - 1, name="membrane end") for x in e)
        if j == i or (min(j, i), max(j, i)) in pairs:
            raise GenomeError("membranes: distinct pairs of distinct compartments")
        pairs.add((min(j, i), max(j, i)))
    m = data["damage_model"]
    if not isinstance(m, dict) or set(m) != set(_MODEL_KEYS):
        raise GenomeError(f"damage_model: {_MODEL_KEYS}")
    model = {"steps": bounded_int(m["steps"], low=1, high=MB_MAX_STEPS, name="steps"),
             "failure_rate": finite(m["failure_rate"], low=0.0, high=1.0, name="failure_rate"),
             "injection_rate": finite(m["injection_rate"], low=0.0, high=1.0, name="injection_rate"),
             "growth": finite(m["growth"], low=0.0, high=10.0, name="growth"),
             "allee": finite(m["allee"], low=1e-3, high=0.9, name="allee"),
             "detection_lag": bounded_int(m["detection_lag"], low=0, high=MB_MAX_STEPS, name="detection_lag"),
             "detection_threshold": finite(m["detection_threshold"], low=0.0, high=1.0,
                                           name="detection_threshold")}
    for key, low, high in (("failure_steps", 1, MB_MAX_STEPS), ("injection_size", 0.0, 1.0)):
        v = m[key]
        if not isinstance(v, list) or len(v) != 2:
            raise GenomeError(f"{key}: [low, high]")
        if key == "failure_steps":
            a, b = (bounded_int(x, low=low, high=high, name=key) for x in v)
        else:
            a, b = (finite(x, low=low, high=high, name=key) for x in v)
        if a > b:
            raise GenomeError(f"{key}: low <= high")
        model[key] = (a, b)
    return supply, demand, sorted(pairs), model


def _directed(pairs):
    return sorted([(j, i) for j, i in pairs] + [(i, j) for j, i in pairs])


# ------------------------------------------------------------------ the declared world
def _scenario(model, k, rng):
    """One damage realisation: failures [(compartment, start, end)] and injections [(compartment, step, amount)]."""
    failures, injections, busy_until = [], [], [0] * k
    for t in range(model["steps"]):
        for c in range(k):
            if t >= busy_until[c] and model["failure_rate"] > 0 and rng.random() < model["failure_rate"]:
                end = t + rng.randint(*model["failure_steps"])
                failures.append([c, t, end])
                busy_until[c] = end
            if model["injection_rate"] > 0 and rng.random() < model["injection_rate"]:
                injections.append([c, t, rng.uniform(*model["injection_size"])])
    return {"failures": failures, "injections": injections}


def simulate(supply, demand, pairs, model, design, scenario):
    """Demand-weighted function of one realisation under ``design``: {(j, k): (bound, close_src, close_tgt)}."""
    k, steps = len(supply), model["steps"]
    g, a, lag = model["growth"], model["allee"], model["detection_lag"]
    out_edges = [[] for _ in range(k)]
    for (j, i) in design:
        out_edges[j].append(i)
    failed = [[False] * k for _ in range(steps)]
    for c, start, end in scenario["failures"]:
        for t in range(start, min(end, steps)):
            failed[t][c] = True
    inject = [[0.0] * k for _ in range(steps)]
    for c, t, amount in scenario["injections"]:
        if t < steps:
            inject[t][c] += amount
    conc = [0.0] * k
    history = []
    served, total = 0.0, steps * sum(demand)
    for t in range(steps):
        history.append(conc[:])
        observed = history[t - lag] if t >= lag else [0.0] * k
        s = [0.0 if failed[t][c] else supply[c] for c in range(k)]
        surplus = [max(0.0, s[c] - demand[c]) for c in range(k)]
        deficit = [max(0.0, demand[c] - s[c]) for c in range(k)]
        requests = {}
        asked = [0.0] * k
        for (j, i), (bound, close_src, close_tgt) in design.items():
            if deficit[i] <= 0 or surplus[j] <= 0:
                continue
            if close_src is not None and observed[j] >= close_src:
                continue
            if close_tgt is not None and observed[i] >= close_tgt:
                continue
            q = deficit[i] if bound is None else min(bound, deficit[i])
            if q > 0:
                requests[(j, i)] = q
                asked[j] += q
        got = [0.0] * k
        flows = {}
        for (j, i), q in requests.items():
            f = q * min(1.0, surplus[j] / asked[j])
            flows[(j, i)] = f
            got[i] += f
        inflow = [0.0] * k
        dose = [0.0] * k
        for (j, i), f in flows.items():
            if got[i] > deficit[i]:
                f *= deficit[i] / got[i]
            inflow[i] += f
            dose[i] += f * conc[j]
        for c in range(k):
            served += demand[c] * min(1.0, (s[c] + inflow[c]) / demand[c]) * (1.0 - conc[c])
        nxt = []
        for c in range(k):
            v = demand[c]
            x = (v * conc[c] + dose[c]) / (v + inflow[c]) if inflow[c] > 0 else conc[c]
            x = x + g * x * (x - a) * (1.0 - x)
            x = min(1.0, max(0.0, x + inject[t][c]))
            nxt.append(x)
        conc = nxt
    return served / total


def _design_map(output):
    return {(m["from"], m["to"]): (m["bound"], m["close_on_source"], m["close_on_target"])
            for m in output["membranes"]}


# ------------------------------------------------------------------ the candidate
def _h_star_numeric(g, a):
    """max over c in [0, a] of g c (a - c), by ternary search (the verifier uses the closed form)."""
    lo, hi = 0.0, a
    for _ in range(200):
        m1, m2 = lo + (hi - lo) / 3, hi - (hi - lo) / 3
        if g * m1 * (a - m1) < g * m2 * (a - m2):
            lo = m1
        else:
            hi = m2
    c = (lo + hi) / 2
    return g * c * (a - c)


def _caps(demand, pairs, h):
    """Per receiver: total safe inflow cap and the share of each of its boundaries."""
    degree = [0] * len(demand)
    for j, i in pairs:
        degree[j] += 1
        degree[i] += 1
    total = [SAFETY * v * h / (1.0 - h) if h < 1 else float("inf") for v in demand]
    return total, [total[c] / degree[c] if degree[c] else 0.0 for c in range(len(demand))]


def _bound(rule, level, share, demand, degree, receiver):
    if rule == "unbounded":
        return None
    if rule == "safe_cap":
        return level * share[receiver]
    return level * demand[receiver] / degree[receiver] if degree[receiver] else 0.0


def _degrees(k, pairs):
    degree = [0] * k
    for j, i in pairs:
        degree[j] += 1
        degree[i] += 1
    return degree


def _design_output(pairs, share, demand, rule, level, closure, theta):
    degree = _degrees(len(demand), pairs)
    rows = []
    for j, i in _directed(pairs):
        rows.append({"from": j, "to": i, "bound": _bound(rule, level, share, demand, degree, i),
                     "close_on_source": theta if closure in ("inflow", "both") else None,
                     "close_on_target": theta if closure == "both" else None})
    return {"membranes": rows}


def _digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def membranes_solve(data, budget):
    supply, demand, pairs, model = _inputs(data)
    deadline = time.perf_counter() + float(budget.get("latency_s", 5.0))
    h = _h_star_numeric(model["growth"], model["allee"])
    total, share = _caps(demand, pairs, h)
    theta = model["detection_threshold"]
    rng = random.Random(f"membranes:design:{_digest(data)}")
    samples = [_scenario(model, len(supply), rng) for _ in range(MB_SAMPLES)]
    table = []
    for rule, level in MB_GRID:
        for closure in MB_CLOSURES:
            if time.perf_counter() > deadline:
                return answer(None, {"reason": "latency budget exhausted during the design search"},
                              status="UNKNOWN", missing=["latency budget"])
            design = _design_map(_design_output(pairs, share, demand, rule, level, closure, theta))
            value = sum(simulate(supply, demand, pairs, model, design, s) for s in samples) / len(samples)
            table.append({"rule": rule, "level": level, "closure": closure, "estimate": value})
    best = _choice(table)
    output = _design_output(pairs, share, demand, best["rule"], best["level"], best["closure"], theta)
    output["design"] = {"rule": best["rule"], "level": best["level"], "closure": best["closure"]}
    certificate = {"h_star": h, "safety": SAFETY, "receiver_caps": total, "search": table, "samples": MB_SAMPLES,
                   "guarantee": best["rule"] == "safe_cap" and best["level"] <= 1.0,
                   "guarantee_statement": "with the safe cap at level <= 1, sustained inflow from fully "
                                          "contaminated neighbours stays within the safe-dose cap of every "
                                          "receiver (continuous approximation of the Allee clearance; not a proof "
                                          "for the discrete step)"}
    return answer(output, certificate)


def _choice(table):
    """The maximum estimate; ties (within 1e-12) to the earliest grid entry (most bounded), then inflow-only."""
    top = max(row["estimate"] for row in table)
    tied = [row for row in table if row["estimate"] >= top - 1e-12]
    return min(tied, key=lambda r: (MB_GRID.index((r["rule"], r["level"])), MB_CLOSURES.index(r["closure"])))


# ------------------------------------------------------------------ baseline, competitor, alternatives
def _uniform(data, bound, close_src, close_tgt):
    _, _, pairs, _ = _inputs(data)
    return {"membranes": [{"from": j, "to": i, "bound": bound, "close_on_source": close_src,
                           "close_on_target": close_tgt} for j, i in _directed(pairs)]}


def membranes_isolated(data):
    """Baseline: every boundary closed (bound 0)."""
    return _uniform(data, 0.0, None, None)


def membranes_breaker(data):
    """Competitor: unbounded sharing, quarantined in both directions while either side is observed contaminated."""
    theta = _inputs(data)[3]["detection_threshold"]
    return _uniform(data, None, theta, theta)


def membranes_one_way_breaker(data):
    """Ablation (reported, not used by the rule): unbounded sharing, inflow closed while the source is observed
    contaminated, outflow kept open: the candidate's selectivity without its permeability search."""
    theta = _inputs(data)[3]["detection_threshold"]
    return _uniform(data, None, theta, None)


def membranes_open(data):
    """Alternative (reported, not used by the rule): unbounded sharing with no closure."""
    return _uniform(data, None, None, None)


# ------------------------------------------------------------------ independent verification
def _well_formed(output, pairs, k):
    if not isinstance(output, dict) or not isinstance(output.get("membranes"), list):
        return False
    seen = []
    for m in output["membranes"]:
        if not isinstance(m, dict) or set(m) != {"from", "to", "bound", "close_on_source", "close_on_target"}:
            return False
        if type(m["from"]) is not int or type(m["to"]) is not int:
            return False
        for key in ("bound", "close_on_source", "close_on_target"):
            v = m[key]
            if v is not None and (type(v) not in (int, float) or not math.isfinite(v) or v < 0
                                  or (key != "bound" and v > 1)):
                return False
        seen.append((m["from"], m["to"]))
    return sorted(seen) == _directed(pairs) and len(set(seen)) == len(seen)


def membranes_verify(data, output, certificate):
    supply, demand, pairs, model = _inputs(data)
    cert = certificate if isinstance(certificate, dict) else {}
    if not _well_formed(output, pairs, len(supply)) or set(output) != {"membranes", "design"}:
        return {"well_formed": False}
    design = output["design"]
    grid_entries = {(rule, level) for rule, level in MB_GRID}
    if (not isinstance(design, dict) or set(design) != {"rule", "level", "closure"}
            or design["closure"] not in MB_CLOSURES or type(design["level"]) not in (float, type(None))
            or not isinstance(design["rule"], str) or (design["rule"], design["level"]) not in grid_entries):
        return {"well_formed": True, "design_declared": False}
    g, a, theta = model["growth"], model["allee"], model["detection_threshold"]
    h = g * a * a / 4.0                                         # closed form of max g c (a - c)
    degree = [0] * len(supply)
    for j, i in pairs:
        degree[j] += 1
        degree[i] += 1
    rule, level, closure = design["rule"], design["level"], design["closure"]

    def expected(receiver):
        if rule == "unbounded":
            return None
        if not degree[receiver]:
            return 0.0
        if rule == "safe_cap":
            return level * SAFETY * demand[receiver] * h / (1.0 - h) / degree[receiver]
        return level * demand[receiver] / degree[receiver]

    def close(x, y):
        return x is not None and y is not None and abs(x - y) <= 1e-9 * max(1.0, abs(y))
    bounds = all((row["bound"] is None) if rule == "unbounded" else close(row["bound"], expected(row["to"]))
                 for row in output["membranes"])
    thresholds = all(row["close_on_source"] == theta and row["close_on_target"] == (theta if closure == "both"
                                                                                     else None)
                     for row in output["membranes"])
    table = cert.get("search")
    rows = [r for r in table if isinstance(r, dict)] if isinstance(table, list) else []
    keys = [(r.get("rule"), r.get("level"), r.get("closure")) for r in rows]
    declared = [(x, y, c) for x, y in MB_GRID for c in MB_CLOSURES]
    grid = isinstance(table, list) and len(rows) == len(table) and sorted(map(repr, keys)) == sorted(
        map(repr, declared))
    estimates = grid and all(type(r.get("estimate")) in (int, float) and math.isfinite(r["estimate"]) for r in rows)
    argmax = False
    if estimates:                                               # re-derived here, not with the solver's _choice
        top = max(r["estimate"] for r in rows)
        tied = {(r["rule"], r["level"], r["closure"]) for r in rows if r["estimate"] >= top - 1e-12}
        winners = [k for k in declared if k in tied]
        argmax = winners[0] == (rule, level, closure)          # declared order: most bounded, then inflow-only
    return {"well_formed": True, "design_declared": True,
            "h_star_closed_form": type(cert.get("h_star")) in (int, float) and abs(cert["h_star"] - h) <= 1e-9,
            "bounds_follow_the_design": bounds,
            "closure_thresholds_follow_the_mode": thresholds,
            "search_covers_the_declared_grid": bool(grid and estimates),
            "choice_is_the_search_maximum": argmax,
            "guarantee_flag": cert.get("guarantee") is (rule == "safe_cap" and level <= 1.0)}


# ------------------------------------------------------------------ score
def membranes_score(data, truth, output):
    if output is None:
        return {"quality": 0.0, "category": "abstain"}
    supply, demand, pairs, model = _inputs(data)
    if not _well_formed(output, pairs, len(supply)):
        return {"quality": -1.0, "category": "wrong"}
    design = _design_map(output)
    values = [simulate(supply, demand, pairs, model, design, s) for s in truth["scenarios"]]
    return {"quality": sum(values) / len(values), "category": "correct"}


# ------------------------------------------------------------------ the native benchmark
REGIMES = ("supply_failures", "latent_contagion", "mixed", "weak_clearance")


def membranes_instance(seed):
    r = random.Random(f"genome:develop_membranes:{seed}")
    regime = REGIMES[seed % 4]
    k = r.randint(6, 12)
    pairs = {(c, (c + 1) % k) if c < (c + 1) % k else ((c + 1) % k, c) for c in range(k)}
    for _ in range(r.randint(1, k // 2)):
        j, i = r.sample(range(k), 2)
        pairs.add((min(j, i), max(j, i)))
    comps = []
    for _ in range(k):
        d = round(r.uniform(5.0, 15.0), 3)
        comps.append({"supply": round(d * r.uniform(1.0, 1.6), 3), "demand": d})
    model = {"steps": 40, "failure_rate": round(r.uniform(0.02, 0.05), 4), "failure_steps": [3, r.randint(6, 10)],
             "injection_rate": 0.0, "injection_size": [0.3, 0.9], "growth": round(r.uniform(1.5, 3.0), 3),
             "allee": round(r.uniform(0.15, 0.35), 3), "detection_lag": r.randint(1, 3),
             "detection_threshold": 0.05}
    if regime == "latent_contagion":
        model.update(injection_rate=round(r.uniform(0.004, 0.01), 4), detection_lag=r.randint(4, 7))
    elif regime == "mixed":
        model.update(injection_rate=round(r.uniform(0.002, 0.008), 4))
    elif regime == "weak_clearance":
        model.update(injection_rate=round(r.uniform(0.003, 0.008), 4), allee=round(r.uniform(0.05, 0.1), 3))
    data = {"compartments": comps, "membranes": [list(p) for p in sorted(pairs)], "damage_model": model}
    scenario_rng = random.Random(f"genome:develop_membranes:{seed}:hidden")
    _, _, sorted_pairs, parsed = _inputs(data)
    scenarios = [_scenario(parsed, k, scenario_rng) for _ in range(MB_TRUTH_SCENARIOS)]
    return data, {"regime": regime, "scenarios": scenarios}


def membranes_subregion(data):
    """From the data alone: whether contamination is possible, and whether detection is slow (lag >= 4)."""
    m = data["damage_model"]
    if m["injection_rate"] <= 0:
        return "no_contagion"
    return "contagion/slow_detection" if m["detection_lag"] >= 4 else "contagion/fast_detection"


INTELLIGENCES = [
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="developmental.membranes.bounded_selective", version="1.0.0", family="develop_membranes",
            layer=4, operation="design_bounded_membranes", epistemic_class="optimization",
            subgeometry="per-boundary flux bounds and one-way closure for a tissue of resource-sharing compartments "
                        "under supply failures and contamination with an Allee threshold and late detection",
            source_provenance="compartmentalisation and bulkheads (Nygard 2007, Release It!) and circuit breakers; "
                              "controlled islanding of power grids; Allee (1931) threshold growth; minimal infective "
                              "dose; simulation-based design over a declared damage model",
            buildability="BUILDABLE_NOW",
            native_representation="compartments [{supply, demand}], membranes [[j, k]] (undirected boundaries), "
                                  "damage_model {steps, failure_rate, failure_steps, injection_rate, injection_size, "
                                  "growth, allee, detection_lag, detection_threshold}",
            required_inputs=("compartments", "membranes", "damage_model"),
            output_contract={"membranes": "per directed boundary: bound (max inflow per step, null unbounded), "
                                          "close_on_source and close_on_target (observed contamination thresholds)",
                             "design": "the chosen permeability rule and level, and the closure mode"},
            algorithm_or_runtime="closed-form safe-dose cap per receiver from the Allee clearance rate; design "
                                 "grid (permeability x closure mode) scored by simulating the declared damage model on "
                                 "the candidate's own samples; the maximum, ties to the smallest bound",
            parameters={"grid": [[rule, level] for rule, level in MB_GRID],
                        "closures": list(MB_CLOSURES), "samples": MB_SAMPLES, "safety": SAFETY},
            memory_model="stateless across calls",
            learning_rule="none (the damage model is declared; nothing is learned across requests)",
            composition_inputs=("a graph of resource-sharing compartments", "a declared damage model"),
            composition_outputs=("per-boundary flux bounds and closure rules", "a safe-dose cap per compartment"),
            evidence_type="developmental_trace",
            verification_method="closed-form recomputation of the clearance rate and every bound from the declared "
                                "design; closure thresholds from the mode; the choice re-derived from the search "
                                "table; boundary coverage and field shapes",
            confidence_semantics="the search estimates are Monte Carlo means over the candidate's own samples of the "
                                 "declared model; the safe-dose guarantee (m <= 1) is a continuous-time argument, "
                                 "not a proof for the discrete step; nothing is asserted about real tissues or "
                                 "systems",
            resource_profile="18 designs x 8 sampled realisations x steps x boundaries; pure Python",
            latency_profile="tens to a few hundred milliseconds at native size",
            known_strengths=("bounds the dose a compartment can receive before detection, which quarantine on "
                             "detection cannot do when detection is late",
                             "one-way closure keeps helping a contaminated compartment's healthy fraction, which a "
                             "two-way quarantine cuts off",
                             "the design search contains open sharing with quarantine, so the bound is chosen only "
                             "where the declared model says it pays"),
            known_failure_modes=(
                "every choice rests on the declared damage model: a wrong growth, threshold or detection lag makes "
                "the safe cap and the search wrong",
                "the search uses 8 sampled realisations; rare damage the samples miss is not designed for, and "
                "sampling error can pick a worse design than the competitor's",
                "one permeability for the whole tissue and an equal share per boundary: no per-boundary "
                "optimisation",
                "on development seeds a binding bound barely paid (one seed, by 1e-4): the chosen design was "
                "inflow-only closure on all 10, unbounded on 8, so the genome's measured edge is selectivity and "
                "boundedness is untested where it would matter (frequent contamination, rare supply loss)",
                "a bounded design starves a compartment that lost its whole supply when the safe cap is small "
                "(weak clearance); the search then chooses larger bounds and loses the guarantee",
                "measured only on a simulated world (synthetic); no real tissue, grid or service mesh"),
            counterindications=("no declared damage model", "exchange whose transport does not carry the damage "
                                                            "(the dose model does not apply)",
                                "systems where detection is immediate and exact (quarantine alone suffices)"),
            abstention_conditions=("latency budget exhausted during the design search (UNKNOWN)",
                                   f"malformed request or more than {MB_MAX_COMPARTMENTS} compartments or "
                                   f"{MB_MAX_STEPS} steps (GenomeError)"),
            benchmark_suite="simulated world (synthetic): 6-12 compartments on a ring with random chords, demand "
                            "5-15 and supply 1.0-1.6x demand, 40 steps, supply failures of 3-10 steps at 2-5% per "
                            "step; regimes by seed mod 4: supply failures only, latent contagion (injections, "
                            "detection lag 4-7), mixed (lag 1-3), weak clearance (Allee threshold 0.05-0.1); quality "
                            "is the demand-weighted function averaged over 8 hidden damage realisations; " + _DEV,
            baseline="fully isolated compartments: every bound 0",
            competitor="open sharing with circuit-breaker quarantine: unbounded boundaries closed in both directions "
                       "while either side is observed contaminated",
            lineage=LINEAGE),
        solve=membranes_solve, verify=membranes_verify, instance=membranes_instance, score=membranes_score,
        baseline=membranes_isolated, competitor=membranes_breaker, subregion=membranes_subregion, tolerance=1e-9,
        notes={"alternative_arms": "membranes_open (unbounded sharing, no closure) and membranes_one_way_breaker "
                                   "(unbounded, inflow-only closure: the candidate's selectivity without its search) "
                                   "are reported on development seeds, not used by the rule",
               "disclosure_grid": "changed after a development result: the first grid was multiples 0.5-32 of the "
                                  "safe-dose cap plus unbounded; on seeds 0-9 the cap was 1-2% of demand, so even 32x "
                                  "stayed far below a failed compartment's deficit and the grid never tested "
                                  "permeability at the scale where it binds. Demand-share levels 0.25-2 were added "
                                  "and the cap multiples thinned to 0.5, 1, 4, 16; the world, the arms and the "
                                  "score were not changed. Under both grids the search chose inflow-only closure "
                                  "on every development seed (unbounded on all 10 under the first grid; under this "
                                  "grid unbounded on 8 and 2 x demand share on seeds 7 and 8)",
               "disclosure_finding": "a binding bound paid on at most one development seed, by 1e-4 (a fixed "
                                     "demand-share sweep 0.25-2 with inflow-only closure was best or tied at the "
                                     "largest level on all 10); the candidate's edge over the competitor comes from "
                                     "one-way closure",
               "score": "the score simulates the generator's hidden realisations; the verifier cannot (they are "
                        "hidden) and checks the design's derivation instead",
               "search_contains_competitor": "the candidate's grid includes (unbounded, both directions), the "
                                             "competitor's design; a loss to it is sampling error of the candidate's "
                                             "8 realisations"}),
]
