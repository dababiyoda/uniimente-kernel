"""Layer 3 causal digital twin: calibrate a structural simulator of a declared causal system, then answer do-queries.

``simulation_causal_twin`` (operation ``twin_intervene``). The reserved cortex family ``cortex.simulation.twin`` had
no executor: cognition.simulation is an uncalibrated iid Bernoulli Monte Carlo and cognition.mc_expectation
estimates expectations of declared distributions. A twin, in the effect the founder language asks for, is a
simulator of a specific system, calibrated to that system's records, that can be run under conditions the records
never showed - interventions. This genome builds one for a declared causal graph:

    graph        nodes in causal order, each with its parents (a DAG); the declared structure is an input, never
                 learned here (structure discovery is a different capability)
    records      observational rows of every node
    calibrate    each node's structural equation by least squares on [1, parent, parent^2 per parent]; residuals
                 kept as that node's empirical noise
    intervene    do(node = value) for one or more nodes: cut their equations, simulate every descendant forward
                 from resampled records (ancestors and non-descendants keep their recorded joint values),
                 adding resampled residuals, 4,000 simulated rows
    answer       the interventional mean of the target, with a bootstrap-free standard error of the simulation

Native benchmark: random 7-node DAGs in causal order with additive quadratic structural equations and Gaussian
noise, 600 records, a treatment with at least one confounding path to the outcome and a mediator, an intervention
value at the 80th-95th percentile of the treatment's records. Truth: the generating system's interventional mean by
a 400,000-row simulation of the true equations. Score: minus the absolute error in units of the outcome's recorded
standard deviation; correct within 0.1. Baseline: the outcome's mean among the 50 records whose treatment is nearest
the intervention value (association, confounded). Competitor: the g-formula by quadratic backdoor regression -
regress the outcome on [treatment, treatment^2, each parent of the treatment and its square], average the
prediction at the intervention value over the records (the standard adjustment estimator).
"""
from __future__ import annotations

import hashlib
import json
import math
import random


from .contract import Executable, GenomeError, IntelligenceGenome, answer, finite

SIMULATIONS = 4_000
VERIFIER_SIMULATIONS, VERIFIER_SEED = 20_000, 20_261_223
ERROR_CORRECT = 0.1
MAX_NODES = 32
LINEAGE = ("INTENT-20261007-POLYINTELLIGENCE-MIND-CONTINUATION", "founder 2026-12-15 'Build the remaining coverage "
           "gaps, all of them'", "greg/cognition/reserved.py RESERVED_WITHOUT_EXECUTOR cortex.simulation.twin")


def parse(data):
    import numpy as np
    graph = data.get("graph")
    if not isinstance(graph, list) or not 2 <= len(graph) <= MAX_NODES:
        raise GenomeError(f"graph: 2-{MAX_NODES} nodes in causal order")
    names, parents = [], {}
    for node in graph:
        if not isinstance(node, dict) or not isinstance(node.get("name"), str) or node["name"] in parents:
            raise GenomeError("each node has a new string name")
        ps = node.get("parents", [])
        if not isinstance(ps, list) or any(p not in parents for p in ps) or len(set(ps)) != len(ps):
            raise GenomeError(f"{node['name']}: parents are distinct earlier nodes (causal order)")
        names.append(node["name"])
        parents[node["name"]] = list(ps)
    records = data.get("records")
    if not isinstance(records, list) or not 30 <= len(records) <= 100_000:
        raise GenomeError("records: 30-100000 rows")
    rows = []
    for r in records:
        if not isinstance(r, list) or len(r) != len(names):
            raise GenomeError("every record lists one value per node, in graph order")
        rows.append([finite(v, low=-1e9, high=1e9, name="record value") for v in r])
    do = data.get("do")
    if not isinstance(do, dict) or not do or any(k not in parents for k in do):
        raise GenomeError("do: {node: value} for one or more nodes")
    do = {k: finite(v, low=-1e9, high=1e9, name="do value") for k, v in do.items()}
    target = data.get("target")
    if target not in parents or target in do:
        raise GenomeError("target names a node that is not intervened on")
    return names, parents, np.asarray(rows, dtype=float), do, target


def _features(cols):
    import numpy as np
    return np.column_stack([np.ones(len(cols[0]) if cols else 1)] + [c for col in cols for c in (col, col * col)])


def calibrate(names, parents, X):
    import numpy as np
    idx = {n: i for i, n in enumerate(names)}
    eqs = {}
    for n in names:
        if not parents[n]:
            continue
        F = _features([X[:, idx[p]] for p in parents[n]])
        coef, *_ = np.linalg.lstsq(F, X[:, idx[n]], rcond=None)
        eqs[n] = (coef, X[:, idx[n]] - F @ coef)
    return eqs


def _descendants(names, parents, roots):
    out = set(roots)
    for n in names:
        if any(p in out for p in parents[n]):
            out.add(n)
    return out


def twin(data):
    import numpy as np
    names, parents, X, do, target = parse(data)
    idx = {n: i for i, n in enumerate(names)}
    eqs = calibrate(names, parents, X)
    seed = int(hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:12], 16)
    gen = np.random.default_rng(seed)
    pick = gen.integers(0, len(X), SIMULATIONS)
    sim = X[pick].copy()
    affected = _descendants(names, parents, do) - set(do)
    for n in names:
        if n in do:
            sim[:, idx[n]] = do[n]
        elif n in affected:
            coef, resid = eqs[n]
            F = _features([sim[:, idx[p]] for p in parents[n]])
            sim[:, idx[n]] = F @ coef + resid[gen.integers(0, len(resid), SIMULATIONS)]
    y = sim[:, idx[target]]
    return ({"target": target, "do": do, "mean": float(y.mean())},
            {"simulations": SIMULATIONS, "standard_error": float(y.std(ddof=1) / math.sqrt(SIMULATIONS)),
             "recomputed_nodes": [n for n in names if n in affected],
             "equations": {n: [float(c) for c in eqs[n][0]] for n in eqs},
             "residual_sd": {n: float(eqs[n][1].std()) for n in eqs},
             "feature_order": "[1, p1, p1^2, p2, p2^2, ...] in declared parent order", "seed": "sha256 of request"})


def solve(data, budget):
    names, parents, X, do, target = parse(data)
    if target not in _descendants(names, parents, do):
        out = {"target": target, "do": do, "mean": float(X[:, names.index(target)].mean())}
        return answer(out, {"simulations": 0, "note": "target is not a descendant of the intervention: its "
                                                      "recorded mean is the interventional mean"})
    out, cert = twin(data)
    return answer(out, cert)


# ------------------------------------------------------------------ independent verifier
def verify(data, output, certificate):
    """Re-derive every equation by its own normal equations, check the recomputed node set, and check the reported
    mean against the verifier's own simulation of those re-derived equations (its own draws and sample size), within
    six standard errors of the difference."""
    import numpy as np
    names, parents, X, do, target = parse(data)
    if not isinstance(output, dict) or output.get("target") != target or output.get("do") != do \
            or type(output.get("mean")) is not float:
        return {"shape": False}
    if certificate.get("simulations") == 0:
        anc = {target}
        for n in reversed(names):
            if n in anc:
                anc.update(parents[n])
        return {"shape": True, "target_not_downstream": not (anc & set(do)),
                "recorded_mean": abs(output["mean"] - float(X[:, names.index(target)].mean())) <= 1e-9}
    eq_ok, refs = True, {}
    for n, coef in certificate.get("equations", {}).items():
        cols = [X[:, names.index(p)] for p in parents[n]]
        F = np.column_stack([np.ones(len(X))] + [c for col in cols for c in (col, col * col)])
        ref = np.linalg.solve(F.T @ F + 1e-12 * np.eye(F.shape[1]), F.T @ X[:, names.index(n)])
        refs[n] = ref
        eq_ok &= len(coef) == len(ref) and bool(np.allclose(coef, ref, rtol=1e-5, atol=1e-6))
    downstream = set()
    for n in names:
        if n not in do and any(p in do or p in downstream for p in parents[n]):
            downstream.add(n)
    se = certificate.get("standard_error")
    sane = type(se) is float and 0 <= se <= 10 * float(X[:, names.index(target)].std() + 1e-12)
    mean_ok = False
    if sane and downstream <= set(refs):
        gen = np.random.default_rng(VERIFIER_SEED)
        rows = X[gen.integers(0, len(X), VERIFIER_SIMULATIONS)]
        value = {n: np.full(len(rows), do[n]) if n in do else rows[:, i] for i, n in enumerate(names)}
        for n in names:
            if n in downstream:
                own = [X[:, names.index(p)] for p in parents[n]]
                fitted = refs[n][0] + sum(refs[n][1 + 2 * k] * c + refs[n][2 + 2 * k] * c * c
                                          for k, c in enumerate(own))
                noise = X[:, names.index(n)] - fitted
                value[n] = refs[n][0] + noise[gen.integers(0, len(noise), len(rows))] + sum(
                    refs[n][1 + 2 * k] * value[p] + refs[n][2 + 2 * k] * value[p] ** 2
                    for k, p in enumerate(parents[n]))
        y = value[target]
        spread = float(y.std(ddof=1))
        mean_ok = (abs(float(y.mean()) - output["mean"])
                   <= 6 * spread * math.sqrt(1 / SIMULATIONS + 1 / VERIFIER_SIMULATIONS) + 1e-9)
    return {"shape": True, "equations_reproduced": bool(eq_ok), "mean_reproduced_by_independent_simulation": bool(mean_ok),
            "recomputed_nodes_are_the_descendants": set(certificate.get("recomputed_nodes", [])) == downstream,
            "every_parented_node_calibrated": set(certificate.get("equations", {})) == {
                n for n in names if parents[n]}, "standard_error_sane": bool(sane)}


# ------------------------------------------------------------------ benchmark
def _true_system(rng):
    """Seven nodes: U0 U1 (roots), T (treatment), M (mediator), W (other), Y (outcome), Z (downstream of Y)."""
    def edge():
        return [rng.uniform(-1.0, 1.0) * rng.choice((0.5, 1.0)), rng.uniform(-0.3, 0.3)]
    spec = [("U0", []), ("U1", []), ("T", ["U0", "U1"]), ("W", ["U1"]), ("M", ["T"]),
            ("Y", ["M", "U0", "W"] + (["T"] if rng.random() < 0.5 else [])), ("Z", ["Y"])]
    eq = {n: {"bias": rng.uniform(-1, 1), "edges": {p: edge() for p in ps}, "noise": rng.uniform(0.3, 0.8)}
          for n, ps in spec}
    eq["T"]["edges"]["U0"][0] = rng.choice((-1, 1)) * rng.uniform(0.6, 1.2)      # confounding path T <- U0 -> Y
    eq["Y"]["edges"]["U0"][0] = rng.choice((-1, 1)) * rng.uniform(0.6, 1.2)
    return spec, eq


def _simulate(spec, eq, n, gen, do=None):
    import numpy as np
    vals = {}
    for name, ps in spec:
        if do and name in do:
            vals[name] = np.full(n, do[name])
            continue
        v = eq[name]["bias"] + eq[name]["noise"] * gen.standard_normal(n)
        for p in ps:
            a, b = eq[name]["edges"][p]
            v = v + a * vals[p] + b * vals[p] ** 2
        vals[name] = v
    return vals


def instance(seed):
    import numpy as np
    rng = random.Random(8_120_000 + seed)
    spec, eq = _true_system(rng)
    gen = np.random.default_rng(8_120_000 + seed)
    obs = _simulate(spec, eq, 600, gen)
    names = [n for n, _ in spec]
    records = [[round(float(obs[n][i]), 6) for n in names] for i in range(600)]
    t_sorted = np.sort(obs["T"])
    x = float(round(t_sorted[int(len(t_sorted) * rng.uniform(0.80, 0.95))], 6))
    truth_sim = _simulate(spec, eq, 400_000, np.random.default_rng(10_000_000 + seed), do={"T": x})
    data = {"graph": [{"name": n, "parents": ps} for n, ps in spec], "records": records, "do": {"T": x},
            "target": "Y"}
    return data, {"mean": float(truth_sim["Y"].mean()), "scale": float(obs["Y"].std())}


def score(data, truth, output):
    if not isinstance(output, dict) or type(output.get("mean")) is not float:
        return {"quality": -10.0, "category": "abstain"}
    err = abs(output["mean"] - truth["mean"]) / truth["scale"]
    return {"quality": -err, "category": "correct" if err <= ERROR_CORRECT else "wrong"}


def nearest_association(data, k=50):
    """Baseline: mean outcome among the k records whose treatment is nearest the intervention value."""
    import numpy as np
    names, parents, X, do, target = parse(data)
    (node, value), = list(do.items())[:1]
    order = np.argsort(np.abs(X[:, names.index(node)] - value))[:k]
    return {"target": target, "do": do, "mean": float(X[order, names.index(target)].mean())}


def backdoor_gformula(data):
    """Competitor: quadratic regression of the outcome on the treatment and its parents (the backdoor set the
    declared graph gives), averaged over the records at the intervention value (single-treatment g-formula)."""
    import numpy as np
    names, parents, X, do, target = parse(data)
    if len(do) != 1:
        return None
    (node, value), = do.items()
    cols = [X[:, names.index(node)]] + [X[:, names.index(p)] for p in parents[node]]
    F = _features(cols)
    coef, *_ = np.linalg.lstsq(F, X[:, names.index(target)], rcond=None)
    cols_do = [np.full(len(X), value)] + cols[1:]
    return {"target": target, "do": do, "mean": float((_features(cols_do) @ coef).mean())}


def subregion(data) -> str:
    direct = "T" in next(n["parents"] for n in data["graph"] if n["name"] == "Y")
    return "direct_and_mediated" if direct else "mediated_only"


INTELLIGENCES = [
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="solver.simulation.structural_causal_twin", version="1.0.1",
            family="simulation_causal_twin", layer=3, operation="twin_intervene", epistemic_class="causal",
            subgeometry="a declared causal DAG (2-32 nodes) with observational records; interventional means under "
                        "do() of one or more nodes; additive quadratic structural equations",
            source_provenance="structural causal models (Pearl 2009); calibrated simulation with empirical "
                              "residuals (the twin); compared with the g-formula (Robins 1986)",
            buildability="BUILDABLE_NOW",
            native_representation="graph in causal order, records, do-assignment, target",
            required_inputs=("graph", "records", "do", "target"),
            output_contract={"target": "name", "do": "{node: value}", "mean": "float"},
            algorithm_or_runtime="least-squares calibration of each node on [1, p, p^2]; intervene; forward "
                                 "simulation of descendants from resampled records with resampled residuals",
            parameters={"simulations": SIMULATIONS, "equation_class": "additive quadratic in each parent"},
            memory_model="stateless (recalibrates per call)",
            learning_rule="structural equations re-fitted to the records on every call",
            composition_inputs=("graph", "records"), composition_outputs=("interventional mean", "equations"),
            evidence_type="simulation",
            verification_method="equations re-derived by independent normal equations; descendant set recomputed; the "
                                "mean checked against the verifier's own 20,000-row simulation of them (six standard "
                                "errors); a non-descendant target checked against its recorded mean",
            confidence_semantics="valid when the declared graph is right and the equations are in the class; the "
                                 "standard error covers simulation noise only, not model error",
            resource_profile="numpy; one least-squares fit per node and 4,000 simulated rows",
            latency_profile="milliseconds",
            known_strengths=("joint interventions and mediated effects from one calibrated model",
                             "uses the whole declared structure, not only the backdoor set"),
            known_failure_modes=("a wrong or incomplete graph (hidden confounders) biases every answer",
                                 "equations outside the additive quadratic class",
                                 "interventions far outside the recorded range (extrapolation)"),
            counterindications=("no declared causal graph", "cyclic systems", "time-varying feedback"),
            abstention_conditions=("malformed graph or records",),
            benchmark_suite="random 7-node quadratic SCMs (confounded treatment, mediator), 600 records, "
                            "intervention at the 80th-95th percentile; dev seeds 0-9",
            baseline="outcome mean among the 50 records nearest the intervention value (association)",
            competitor="quadratic backdoor-regression g-formula averaged over the records",
            lineage=LINEAGE),
        solve=solve, verify=verify, instance=instance, score=score, baseline=nearest_association,
        competitor=backdoor_gformula, subregion=subregion, tolerance=1e-9),
]
