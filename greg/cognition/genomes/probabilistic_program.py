"""Layer 3 probabilistic programming: exact posterior queries over a declared discrete generative program.

``probabilistic_program_exact`` (operation ``probabilistic_program_posterior``). The reserved cortex family
``cortex.probabilistic.bayes`` had conjugate updates and a two-state filter but no executor for a general generative
model. This genome takes a straight-line discrete probabilistic program - each statement draws one variable from a
distribution conditioned on earlier variables (a table, or a deterministic operation) - plus ``observe`` statements,
and answers a posterior query exactly:

    program     [{"name", "values": k, "parents": [...], "cpt": rows} | {"name", "values", "parents", "op"}]
                cpt rows are indexed by the parents' joint value, first parent most significant; op is a
                deterministic and / or / xor / max / min / sum_mod over the parents (values must fit)
    observe     {name: value}
    query       name
    inference   variable elimination (numpy factors, greedy min-weight elimination order): the posterior of the
                query and the evidence probability P(observe), both exact up to float rounding

What a mature probabilistic-programming system would add (continuous variables, unbounded recursion, MCMC/VI) is
not here: this is the exact discrete core, the regime where an answer can be certified. Programs whose elimination
would build a factor above ``MAX_FACTOR`` entries abstain instead of approximating.

Native benchmark: random programs of 22-28 variables of 2-3 values, each with up to three parents among the six
statements before it (a banded program: low treewidth, joint space far beyond enumeration), Dirichlet(0.5) tables,
some deterministic statements, 4-6 observations sampled from the program itself on late variables and a query on
an early one (diagnostic reasoning against the generative direction). Truth: the independent verifier's own
elimination (pure-Python factors, a different order). Score: minus the total-variation distance to the truth;
correct within 0.01. Baseline: the query's prior by ancestral sampling (ignores the observations). Competitor:
likelihood weighting with 20,000 samples, the default importance-sampling inference of general-purpose PPLs.
"""
from __future__ import annotations

import itertools
import math
import random


from .contract import Executable, GenomeError, IntelligenceGenome, answer, bounded_int

MAX_VARIABLES = 64
MAX_VALUES = 4
MAX_PARENTS = 4
MAX_FACTOR = 200_000            # entries; elimination that would exceed it abstains
TV_CORRECT = 0.01
LW_SAMPLES = 20_000
OPS = ("and", "or", "xor", "max", "min", "sum_mod")
LINEAGE = ("INTENT-20261007-POLYINTELLIGENCE-MIND-CONTINUATION", "founder 2026-12-15 'Build the remaining coverage "
           "gaps, all of them'", "greg/cognition/reserved.py RESERVED_WITHOUT_EXECUTOR cortex.probabilistic.bayes")


# ------------------------------------------------------------------ program parsing (shared input contract)
def _op_value(op, vals, k):
    if op == "and":
        return int(all(vals))
    if op == "or":
        return int(any(vals))
    if op == "xor":
        return sum(1 for v in vals if v) % 2
    if op == "max":
        return max(vals)
    if op == "min":
        return min(vals)
    return sum(vals) % k                       # sum_mod


def parse(data):
    """-> (names, arity {name: k}, parents {name: tuple}, cpt {name: list[list[float]]}, observe, query)."""
    program = data.get("program")
    if not isinstance(program, list) or not 1 <= len(program) <= MAX_VARIABLES:
        raise GenomeError(f"program: 1-{MAX_VARIABLES} statements")
    names, arity, parents, cpt = [], {}, {}, {}
    for st in program:
        if not isinstance(st, dict) or not isinstance(st.get("name"), str) or st["name"] in arity:
            raise GenomeError("each statement has a new string name")
        name = st["name"]
        k = bounded_int(st.get("values"), low=2, high=MAX_VALUES, name=f"{name}.values")
        ps = st.get("parents", [])
        if not isinstance(ps, list) or len(ps) > MAX_PARENTS or len(set(ps)) != len(ps) \
                or any(p not in arity for p in ps):
            raise GenomeError(f"{name}: parents are distinct earlier statements (at most {MAX_PARENTS})")
        rows = 1
        for p in ps:
            rows *= arity[p]
        if "op" in st:
            if st["op"] not in OPS or not ps:
                raise GenomeError(f"{name}: op is one of {OPS} over at least one parent")
            table = []
            for assignment in itertools.product(*[range(arity[p]) for p in ps]):
                v = _op_value(st["op"], assignment, k)
                if not 0 <= v < k:
                    raise GenomeError(f"{name}: op {st['op']} yields {v}, outside {k} values")
                table.append([1.0 if j == v else 0.0 for j in range(k)])
        else:
            table = st.get("cpt")
            if not isinstance(table, list) or len(table) != rows:
                raise GenomeError(f"{name}: cpt has one row per parent assignment ({rows})")
            for row in table:
                if not isinstance(row, list) or len(row) != k or any(
                        type(x) not in (int, float) or not math.isfinite(x) or x < 0 for x in row) \
                        or abs(sum(row) - 1.0) > 1e-6:
                    raise GenomeError(f"{name}: every cpt row is {k} non-negative probabilities summing to 1")
            table = [[float(x) for x in row] for row in table]
        names.append(name)
        arity[name], parents[name], cpt[name] = k, tuple(ps), table
    observe = data.get("observe", {})
    if not isinstance(observe, dict) or any(n not in arity or type(v) is not int or not 0 <= v < arity[n]
                                            for n, v in observe.items()):
        raise GenomeError("observe maps statement names to one of their values")
    query = data.get("query")
    if query not in arity or query in observe:
        raise GenomeError("query names an unobserved statement")
    return names, arity, parents, cpt, dict(observe), query


# ------------------------------------------------------------------ solver: variable elimination on numpy factors
def _factor(name, arity, parents, cpt):
    import numpy as np
    vs = parents[name] + (name,)
    return vs, np.asarray(cpt[name], dtype=float).reshape([arity[v] for v in vs])


def _multiply(fs):
    import numpy as np
    out_vars = []
    for vs, _ in fs:
        out_vars.extend(v for v in vs if v not in out_vars)
    letters = {v: chr(97 + i) if i < 26 else chr(65 + i - 26) for i, v in enumerate(out_vars)}
    spec = ",".join("".join(letters[v] for v in vs) for vs, _ in fs) + "->" + "".join(letters[v] for v in out_vars)
    return tuple(out_vars), np.einsum(spec, *[a for _, a in fs])


def _order(factors, keep, arity):
    """Greedy min-weight elimination order over the variables not kept."""
    scopes = [set(vs) for vs, _ in factors]
    todo = {v for s in scopes for v in s} - set(keep)
    order, width = [], 0
    while todo:
        best, best_w = None, None
        for v in sorted(todo):
            joined = set().union(*[s for s in scopes if v in s])
            w = math.prod(arity[u] for u in joined)
            if best_w is None or w < best_w:
                best, best_w = v, w
        order.append(best)
        width = max(width, best_w)
        joined = set().union(*[s for s in scopes if best in s])
        scopes = [s for s in scopes if best not in s] + [joined - {best}]
        todo.discard(best)
    return order, width


def eliminate(names, arity, parents, cpt, observe, query):
    """-> (posterior list, P(observe), order, max factor entries); GenomeError above MAX_FACTOR."""
    import numpy as np
    factors = []
    for n in names:
        vs, a = _factor(n, arity, parents, cpt)
        for i, v in enumerate(vs):                       # reduce by the evidence
            if v in observe:
                a = np.take(a, [observe[v]], axis=i)
        factors.append((vs, a))
    order, width = _order(factors, (query,), arity)
    if width > MAX_FACTOR:
        raise GenomeError(f"elimination needs a factor of {width} entries (limit {MAX_FACTOR})")
    for v in order:
        touching = [f for f in factors if v in f[0]]
        factors = [f for f in factors if v not in f[0]]
        vs, a = _multiply(touching)
        i = vs.index(v)
        factors.append((vs[:i] + vs[i + 1:], a.sum(axis=i)))
    vs, a = _multiply(factors)
    for i in range(len(vs) - 1, -1, -1):                 # observed variables remain as size-1 axes
        if vs[i] != query:
            a = a.sum(axis=i)
    evidence = float(a.sum())
    if not evidence > 0 or not math.isfinite(evidence):
        raise GenomeError("the observations have probability zero under the program")
    return [float(x) for x in a / evidence], evidence, order, width


def solve(data, budget):
    names, arity, parents, cpt, observe, query = parse(data)
    try:
        post, evidence, order, width = eliminate(names, arity, parents, cpt, observe, query)
    except GenomeError as exc:
        if "probability zero" in str(exc):
            raise
        return answer(None, {"reason": str(exc)}, status="ABSTAIN", missing=["tractable elimination"])
    return answer({"query": query, "posterior": post},
                  {"evidence_probability": evidence, "log_evidence": math.log(evidence), "order": order,
                   "max_factor_entries": width, "method": "variable elimination, greedy min-weight order"})


# ------------------------------------------------------------------ independent verifier: pure-Python factors
def _py_factor(name, arity, parents, cpt, observe):
    vs = parents[name] + (name,)
    table = {}
    for assignment in itertools.product(*[range(arity[v]) for v in vs]):
        if any(v in observe and assignment[i] != observe[v] for i, v in enumerate(vs)):
            continue
        row = 0
        for i, p in enumerate(parents[name]):
            row = row * arity[p] + assignment[i]
        table[assignment] = cpt[name][row][assignment[-1]]
    return vs, table


def _py_product_sum(fs, v, arity, observe):
    scope = []
    for vs, _ in fs:
        scope.extend(u for u in vs if u not in scope)
    rest = [u for u in scope if u != v]
    out = {}
    ranges = [[observe[u]] if u in observe else range(arity[u]) for u in scope]
    for assignment in itertools.product(*ranges):
        val = dict(zip(scope, assignment))
        prod = 1.0
        for vs, t in fs:
            prod *= t.get(tuple(val[u] for u in vs), 0.0)
            if prod == 0.0:
                break
        key = tuple(val[u] for u in rest)
        out[key] = out.get(key, 0.0) + prod
    return tuple(rest), out


def reference_posterior(data):
    """The verifier's own exact posterior: dict factors, elimination in reverse statement order."""
    names, arity, parents, cpt, observe, query = parse(data)
    factors = [_py_factor(n, arity, parents, cpt, observe) for n in names]
    for v in reversed(names):
        if v == query:
            continue
        touching = [f for f in factors if v in f[0]]
        if not touching:
            continue
        factors = [f for f in factors if v not in f[0]]
        factors.append(_py_product_sum(touching, v, arity, observe))
    weights = [0.0] * arity[query]
    for x in range(arity[query]):
        prod = 1.0
        for vs, t in factors:
            prod *= t.get(tuple(x if u == query else observe.get(u) for u in vs), 0.0) if vs else t.get((), 1.0)
        weights[x] = prod
    z = sum(weights)
    return [w / z for w in weights], z


def verify(data, output, certificate):
    names, arity, parents, cpt, observe, query = parse(data)
    post = output.get("posterior") if isinstance(output, dict) else None
    shaped = (isinstance(post, list) and len(post) == arity[query] and output.get("query") == query
              and all(type(p) is float and math.isfinite(p) and -1e-12 <= p <= 1 + 1e-12 for p in post))
    if not shaped:
        return {"shape": False}
    ref, z = reference_posterior(data)
    ev = certificate.get("evidence_probability")
    return {"shape": True, "normalised": abs(sum(post) - 1.0) <= 1e-9,
            "posterior_matches_independent_elimination": max(abs(a - b) for a, b in zip(post, ref)) <= 1e-7,
            "evidence_probability_matches": type(ev) is float and abs(ev - z) <= 1e-9 * max(1.0, z) + 1e-300,
            "order_eliminates_every_other_variable": sorted(certificate.get("order", [])) == sorted(
                set(names) - {query})}


# ------------------------------------------------------------------ benchmark
def _program(rng):
    n = rng.randint(22, 28)
    program = []
    for i in range(n):
        k = rng.choice((2, 2, 3))
        window = [s["name"] for s in program[max(0, i - 6):i]]
        ps = rng.sample(window, min(len(window), rng.randint(0 if i < 2 else 1, 3)))
        name = f"v{i}"
        binary_parents = all(next(s for s in program if s["name"] == p)["values"] == 2 for p in ps)
        if ps and k == 2 and binary_parents and rng.random() < 0.15:
            program.append({"name": name, "values": 2, "parents": ps, "op": rng.choice(("and", "or", "xor"))})
            continue
        rows = math.prod(next(s for s in program if s["name"] == p)["values"] for p in ps)
        table = []
        for _ in range(rows):
            g = [rng.gammavariate(0.5, 1.0) + 1e-3 for _ in range(k)]
            table.append([x / sum(g) for x in g])
        program.append({"name": name, "values": k, "parents": ps, "cpt": table})
    return program


def _ancestral(program, rng):
    names, arity, parents, cpt, _, _ = parse({"program": program, "observe": {}, "query": program[0]["name"]})
    val = {}
    for n in names:
        row = 0
        for p in parents[n]:
            row = row * arity[p] + val[p]
        val[n] = rng.choices(range(arity[n]), weights=cpt[n][row])[0]
    return val


def instance(seed):
    rng = random.Random(9_901_000 + seed)
    program = _program(rng)
    world = _ancestral(program, rng)
    late = [s["name"] for s in program[len(program) // 2:]]
    observed = rng.sample(late, rng.randint(4, 6))
    early = [s["name"] for s in program[:len(program) // 3]]
    data = {"program": program, "observe": {v: world[v] for v in observed}, "query": rng.choice(early)}
    post, z = reference_posterior(data)
    return data, {"posterior": post, "evidence_probability": z}


def score(data, truth, output):
    post = output.get("posterior") if isinstance(output, dict) else None
    if not isinstance(post, list) or len(post) != len(truth["posterior"]):
        return {"quality": -1.0, "category": "abstain"}
    tv = 0.5 * sum(abs(a - b) for a, b in zip(post, truth["posterior"]))
    return {"quality": -tv, "category": "correct" if tv <= TV_CORRECT else "wrong"}


def _sampler(data):
    import numpy as np
    names, arity, parents, cpt, observe, query = parse(data)
    return names, arity, parents, [np.asarray(cpt[n], dtype=float) for n in names], observe, query


def prior_sampling(data, samples=2_000, seed=0):
    """Baseline: the query's prior by ancestral sampling; the observations are ignored."""
    import numpy as np
    names, arity, parents, tables, _, query = _sampler(data)
    gen = np.random.default_rng(seed)
    vals = {}
    for n, t in zip(names, tables):
        row = np.zeros(samples, dtype=np.int64)
        for p in parents[n]:
            row = row * arity[p] + vals[p]
        cum = np.cumsum(t[row], axis=1)
        vals[n] = np.minimum((gen.random(samples)[:, None] > cum).sum(axis=1), arity[n] - 1)
    counts = np.bincount(vals[query], minlength=arity[query]).astype(float)
    return {"query": query, "posterior": [float(c) for c in counts / counts.sum()]}


def likelihood_weighting(data, samples=LW_SAMPLES, seed=0):
    """Competitor: likelihood weighting - sample unobserved statements forward, weight by the observations."""
    import numpy as np
    names, arity, parents, tables, observe, query = _sampler(data)
    gen = np.random.default_rng(seed)
    vals, logw = {}, np.zeros(samples)
    for n, t in zip(names, tables):
        row = np.zeros(samples, dtype=np.int64)
        for p in parents[n]:
            row = row * arity[p] + vals[p]
        probs = t[row]
        if n in observe:
            vals[n] = np.full(samples, observe[n], dtype=np.int64)
            with np.errstate(divide="ignore"):
                logw += np.log(probs[:, observe[n]])
        else:
            cum = np.cumsum(probs, axis=1)
            vals[n] = np.minimum((gen.random(samples)[:, None] > cum).sum(axis=1), arity[n] - 1)
    if not np.isfinite(logw).any():
        return None
    w = np.exp(logw - logw[np.isfinite(logw)].max())
    w[~np.isfinite(w)] = 0.0
    post = np.bincount(vals[query], weights=w, minlength=arity[query])
    return {"query": query, "posterior": [float(x) for x in post / post.sum()]}


def subregion(data) -> str:
    return f"observations_{len(data['observe'])}"


INTELLIGENCES = [
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="solver.probabilistic.program_exact_elimination", version="1.0.0",
            family="probabilistic_program_exact", layer=3, operation="probabilistic_program_posterior",
            epistemic_class="estimate",
            subgeometry="straight-line discrete generative programs (2-4 values, <= 4 parents per statement, "
                        "table or deterministic statements) with observations, elimination width <= 200,000",
            source_provenance="variable elimination (Zhang & Poole 1994; Dechter 1999) over the factor graph a "
                              "discrete probabilistic program compiles to; greedy min-weight ordering",
            buildability="BUILDABLE_NOW", native_representation="list of sampling statements plus observe/query",
            required_inputs=("program", "observe", "query"),
            output_contract={"query": "name", "posterior": "[k] probabilities"},
            algorithm_or_runtime="compile statements to factors, reduce by observations, eliminate the other "
                                 "variables in greedy min-weight order (numpy einsum), normalise",
            parameters={"max_factor_entries": MAX_FACTOR, "max_values": MAX_VALUES, "max_parents": MAX_PARENTS},
            memory_model="stateless", learning_rule="none (exact inference on a declared program)",
            composition_inputs=("program", "observe"), composition_outputs=("posterior", "evidence_probability"),
            evidence_type="posterior",
            verification_method="independent pure-Python elimination in reverse statement order; posterior and "
                                "evidence probability recomputed; normalisation and order checked",
            confidence_semantics="exact posterior of the declared program (float rounding only); says nothing "
                                 "about whether the program models the world",
            resource_profile="numpy; factors up to 200,000 entries", latency_profile="milliseconds",
            known_strengths=("exact answers under improbable observations where sampling degenerates",
                             "evidence probability for model comparison"),
            known_failure_modes=("elimination width grows with dense dependence (abstains above the limit)",
                                 "only discrete, bounded programs"),
            counterindications=("continuous variables", "recursion or unbounded loops",
                                "programs whose elimination width exceeds the limit"),
            abstention_conditions=("elimination factor above 200,000 entries",),
            benchmark_suite="random banded discrete programs (22-28 statements, 2-3 values, <= 3 parents within "
                            "six statements back), 4-6 observations on late statements sampled from the program, "
                            "query on an early statement; dev seeds 0-9",
            baseline="the query's prior by ancestral sampling (observations ignored)",
            competitor="likelihood weighting with 20,000 samples (importance sampling, a PPL default)",
            lineage=LINEAGE),
        solve=solve, verify=verify, instance=instance, score=score, baseline=prior_sampling,
        competitor=likelihood_weighting, subregion=subregion, tolerance=1e-9),
]
