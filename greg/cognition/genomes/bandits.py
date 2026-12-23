"""Choosing repeatedly among options with unknown success rates: three genomes for three sizes of the problem.

v13 (docs/evidence/greg-genome-admission/2026-12-15-v13) admitted an expected-free-energy planner for small bandits
and left three gaps in its own diagnostics: exact dynamic programming was optimal and cheap wherever that genome runs
but could not be routed; nothing answered a bandit too large for a policy table; and the information term was not
scaled by the pulls remaining, so it lost to knowledge gradient with three arms. This module closes them.

``bandit_exact_dp`` (L3, operation ``bandit_plan_exact``). Geometry: a finite-horizon Beta-Bernoulli bandit small
enough for every count state. Method: backward induction over count states, one total at a time. Same inputs, bounds
and policy-table contract as ``meta_active_inference_learning``. Verifier: a separate top-down recursion; every
reachable action must attain the Bellman maximum at its own state (not only on average) under the lowest-index tie rule.

``bandit_gittins_next`` (L3, operation ``bandit_index_next``). Geometry: many *independent* options and long
horizons, one next pull per open campaign. Method: the finite-horizon Gittins index of each option (the largest
expected reward per pull any stopping rule can earn from it within the pulls left), found by Dinkelbach's
reward/time iteration on an optimal-stopping recursion; the option with the highest index is pulled. The index is
optimal for discounted infinite horizons (Gittins 1979) and a near-optimal heuristic for finite ones; no optimality is
claimed here. Verifier: at the claimed index the option's optimal-stopping value must be zero (it is strictly
decreasing in the index, so the zero is unique), by its own recursion.

``meta_active_inference_probe`` (L5, operation ``active_infer_probe_next``). Geometry: options that *share a hidden
cause*. A finite set of hypotheses, each fixing every option's success rate; pulling one option therefore teaches
about the others, a poorly paid probe can be the best next pull, and no per-option index exists. Method: expected free
energy of the next pull with the epistemic term aimed at the decision-relevant state, the identity of the best option,
and weighted by the horizon:

    -G_k = m_k ln(100) + 2 sqrt(L) I(best option ; outcome of k)        m_k predictive success, L pulls remaining

ln(100) is the declared preference (a success is 100 times preferred to a failure, as in both earlier active-inference
genomes). Without the second term the rule is exactly greedy, so the baseline is also the exact ablation.
Verifier: posterior, predictive rates and information recomputed in pure Python through the relative-entropy form.

How the L5 rule was chosen (all on exploration streams that no benchmark here uses; record in
docs/evidence/greg-genome-admission/2026-12-23-v15/exploration/):

* independent arms: sqrt(L) scaling cut regret about 14x against the unscaled term, but the Gittins index was better on
  12 of 12 problems. So Gittins, not active inference, is the genome for independent options.
* drifting arms: the same rule lost narrowly to a Gittins index with a drift-aware horizon on most of 16 problems
  (negative).
* shared hidden cause: on 40 problems, 12 variants of weight and target were compared. The one above had the lowest
  mean regret and beat information-directed sampling 33-7 and knowledge gradient 29-11. It was selected as the best of
  12, so those counts are optimistic; the held-out admission is what tests it.

Live and replay. A next-action request lists open campaigns. A campaign without a record is live: one next pull is
returned. A campaign may carry ``outcomes``, a record per option of what its next pulls give; the genome then runs the
campaign to its end, seeing each outcome only after choosing the pull, and returns every pull. The verifier replays
the campaign from the past alone, so a rule that used the record ahead of time is refuted.

Benchmarks for the two next-action genomes are closed-loop replays: every arm of the comparison runs the same recorded
campaigns, and quality is minus the mean gap between the best option's true rate and the pulled options' true rates.
A first benchmark valued a single next action and let a competent policy continue; it was discarded on development
seeds because that policy did the exploring for a rule that never explores (record in the exploration folder).

Read-only computation on declared models. The priors, hypotheses and rates are trusted, never checked against real
options. No output creates authority. Development seeds 0-9 only.
"""
from __future__ import annotations

import math
import random
import time

from . import active_inference_learning as ail
from .contract import Executable, GenomeError, IntelligenceGenome, answer, bounded_int, finite

LINEAGE = ("INTENT-20261215-AMBITION-NOT-REDUCTION (multi-mechanism Mind is the destination)",
           "INTENT-20261021-MIND-MAXIMUM-CONTINUATION section 4",
           "docs/evidence/greg-genome-admission/2026-12-15-v13 (diagnostics: DP dominates, KG wins with three arms)",
           "board #96 claim 7995941899")
LN_PREFERENCE = math.log(100.0)
INFORMATION_WEIGHT = 2.0
TIE = 1e-9
MAX_CAMPAIGNS = 256
MAX_INDEX_ARMS, MAX_INDEX_HORIZON = 64, 200
MAX_HYPOTHESES, MAX_PROBE_ARMS, MAX_PROBE_HORIZON = 32, 12, 1000
MAX_PAST = 100_000


def _first_best(values):
    """Lowest index whose value is within TIE of the maximum."""
    top = max(values)
    return next(k for k, v in enumerate(values) if v >= top - TIE)


class _Clock:
    def __init__(self, budget):
        self.deadline = time.perf_counter() + max(0.05, float(budget.get("latency_s", 5.0)))

    def check(self):
        if time.perf_counter() > self.deadline:
            raise TimeoutError


def _late(what):
    return answer(None, {"reason": "exceeded the latency budget"}, status="UNKNOWN",
                  missing=[f"latency budget for {what}"])


# =================================================================== bandit_exact_dp
def _layer(arms, total):
    """Every count vector (s_1, f_1, ..., s_K, f_K) with the given total."""
    def go(slots, left):
        if slots == 1:
            yield (left,)
            return
        for first in range(left + 1):
            for rest in go(slots - 1, left - first):
                yield (first,) + rest
    return go(2 * arms, total)


def dp_solve(data, budget):
    priors, horizon = ail._model(data)
    arms, clock = len(priors), _Clock(budget)
    after, choice = None, {}
    try:
        for total in range(horizon - 1, -1, -1):
            clock.check()
            now = {}
            for i, state in enumerate(_layer(arms, total)):
                if not i % 4096:
                    clock.check()
                q = []
                for k in range(arms):
                    s, f = state[2 * k], state[2 * k + 1]
                    a, b = priors[k][0] + s, priors[k][1] + f
                    m = a / (a + b)
                    if after is None:
                        q.append(m)
                        continue
                    up = state[:2 * k] + (s + 1,) + state[2 * k + 1:]
                    down = state[:2 * k + 1] + (f + 1,) + state[2 * k + 2:]
                    q.append(m * (1.0 + after[up]) + (1.0 - m) * after[down])
                best = max(q)
                choice[state] = next(k for k, v in enumerate(q) if v >= best - 1e-12)
                now[state] = best
            after = now
    except TimeoutError:
        return _late("backward induction over every count state")
    root = (0,) * (2 * arms)
    policy, frontier = {}, {root}
    for _ in range(horizon):
        following = set()
        for state in frontier:
            k = choice[state]
            policy[".".join(map(str, state))] = k
            following.add(state[:2 * k] + (state[2 * k] + 1,) + state[2 * k + 1:])
            following.add(state[:2 * k + 1] + (state[2 * k + 1] + 1,) + state[2 * k + 2:])
        frontier = following
    return answer({"policy": policy, "expected_reward": after[root]},
                  {"method": "backward induction over every count state", "expected_reward": after[root],
                   "states_solved": len(choice), "states_reachable": len(policy),
                   "scope": "Bayes-optimal under the declared Beta priors only"})


def dp_verify(data, output, certificate):
    if (not isinstance(output, dict) or set(output) != {"policy", "expected_reward"}
            or type(output["expected_reward"]) not in (int, float) or not math.isfinite(output["expected_reward"])):
        return {"output_shape": False}
    total, problems = ail._enumerate(data, output["policy"])
    claim = output["expected_reward"]
    close = lambda x, y: type(x) in (int, float) and abs(x - y) <= 1e-9 * max(1.0, abs(y))   # noqa: E731
    checks = {"policy_legal_and_complete": not problems,
              "expected_reward_recomputed": not problems and close(claim, total),
              "certificate_reward_matches": isinstance(certificate, dict)
              and close(certificate.get("expected_reward"), claim)}
    if problems:
        return checks
    priors, horizon = ail._model(data)
    memo = {}

    def options(state, left):
        out = []
        for k, (s, f) in enumerate(state):
            a, b = priors[k][0] + s, priors[k][1] + f
            win = state[:k] + ((s + 1, f),) + state[k + 1:]
            lose = state[:k] + ((s, f + 1),) + state[k + 1:]
            out.append((a * (1.0 + value(win, left - 1)) + b * value(lose, left - 1)) / (a + b))
        return out

    def value(state, left):
        if left == 0:
            return 0.0
        if state not in memo:
            memo[state] = max(options(state, left))
        return memo[state]
    checks["reward_is_the_bellman_optimum"] = close(claim, value(tuple((0, 0) for _ in priors), horizon))
    good = True
    for key, arm in output["policy"].items():
        state = ail._parse(key, len(priors))
        q = options(state, horizon - sum(s + f for s, f in state))
        best = max(q)
        if q[arm] < best - 1e-10 or any(q[j] >= best - 1e-13 for j in range(arm)):
            good = False
            break
    checks["every_action_attains_the_bellman_maximum"] = good
    return checks


def dp_instance(seed):
    """Synthetic. Regime by seed mod 3, the bandit genome's native shapes: two arms with T 18-24 (0 and 1 mod 3), three
    arms with T 12-14 (2 mod 3); each prior Beta(a, b), a, b from {1, 1, 2, 3}. Its own random stream."""
    r = random.Random(f"genome:bandit_exact_dp:{seed}")
    arms = 3 if seed % 3 == 2 else 2
    horizon = r.randint(12, 14) if arms == 3 else r.randint(18, 24)
    data = {"arm_priors": [[float(r.choice((1, 1, 2, 3))), float(r.choice((1, 1, 2, 3)))] for _ in range(arms)],
            "horizon": horizon}
    return data, {"optimal_reward": ail.optimal_reward(data)}


def dp_competitor(data):
    """The expected-free-energy planner on the same inputs (library family meta_active_inference_learning)."""
    return ail.solve(data, {"latency_s": 300.0})["output"]


# =================================================================== campaigns (next-action inputs, live or replay)
def _campaigns(data, arms, max_horizon):
    """[(counts, remaining, record or None)]; a record is one '0'/'1' string of length ``remaining`` per option."""
    rows = data.get("campaigns")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_CAMPAIGNS:
        raise GenomeError(f"campaigns: 1-{MAX_CAMPAIGNS} of {{counts, remaining[, outcomes]}}")
    out = []
    for row in rows:
        if not isinstance(row, dict) or set(row) - {"outcomes"} != {"counts", "remaining"}:
            raise GenomeError("a campaign is {counts, remaining} with an optional outcomes record")
        counts = row["counts"]
        if not isinstance(counts, list) or len(counts) != arms or not all(
                isinstance(c, list) and len(c) == 2 for c in counts):
            raise GenomeError("counts: one [successes, failures] pair per option")
        counts = tuple((bounded_int(s, high=MAX_PAST, name="successes"), bounded_int(f, high=MAX_PAST, name="failures"))
                       for s, f in counts)
        left = bounded_int(row["remaining"], low=1, high=max_horizon, name="remaining")
        record = row.get("outcomes")
        if "outcomes" in row and (not isinstance(record, list) or len(record) != arms or not all(
                isinstance(r, str) and len(r) == left and not set(r) - {"0", "1"} for r in record)):
            raise GenomeError("outcomes: per option, one 0/1 character for each remaining pull")
        out.append((counts, left, record))
    return out


def _index_model(data):
    if not isinstance(data, dict) or set(data) != {"arm_priors", "campaigns"}:
        raise GenomeError("data is {arm_priors, campaigns}")
    arms = data["arm_priors"]
    if not isinstance(arms, list) or not 2 <= len(arms) <= MAX_INDEX_ARMS or not all(
            isinstance(p, list) and len(p) == 2 for p in arms):
        raise GenomeError(f"arm_priors: 2-{MAX_INDEX_ARMS} [alpha, beta] pairs")
    priors = [(finite(a, low=0.5, high=50.0, name="alpha"), finite(b, low=0.5, high=50.0, name="beta"))
              for a, b in arms]
    return priors, _campaigns(data, len(priors), MAX_INDEX_HORIZON)


def _probe_model(data):
    if not isinstance(data, dict) or set(data) != {"hypothesis_prior", "success_rates", "campaigns"}:
        raise GenomeError("data is {hypothesis_prior, success_rates, campaigns}")
    prior, rates = data["hypothesis_prior"], data["success_rates"]
    if not isinstance(prior, list) or not 2 <= len(prior) <= MAX_HYPOTHESES:
        raise GenomeError(f"hypothesis_prior: 2-{MAX_HYPOTHESES} probabilities")
    prior = [finite(p, low=1e-9, high=1.0, name="prior probability") for p in prior]
    if abs(sum(prior) - 1.0) > 1e-6:
        raise GenomeError("hypothesis_prior must sum to 1")
    if not isinstance(rates, list) or not 2 <= len(rates) <= MAX_PROBE_ARMS or not all(
            isinstance(row, list) and len(row) == len(prior) for row in rates):
        raise GenomeError(f"success_rates: 2-{MAX_PROBE_ARMS} options, one rate per hypothesis")
    rates = [[finite(p, low=1e-3, high=1 - 1e-3, name="success rate") for p in row] for row in rates]
    return prior, rates, _campaigns(data, len(rates), MAX_PROBE_HORIZON)


def _run(campaigns, values, clock=None):
    """Run every campaign with one rule. ``values(counts [n, K, 2], left [n]) -> [n, K]``; the highest is pulled (lowest
    index within TIE). Returns (pulls per campaign, the values at each campaign's first pull)."""
    import numpy as np
    n, arms = len(campaigns), len(campaigns[0][0])
    counts = np.array([c for c, _, _ in campaigns], float)
    total = np.array([left if record else 1 for _, left, record in campaigns])
    left0 = np.array([left for _, left, _ in campaigns])
    longest = int(total.max())
    record = np.zeros((n, arms, longest), np.int8)
    for i, (_, _, rows) in enumerate(campaigns):
        if rows:
            record[i, :, :total[i]] = np.frombuffer("".join(rows).encode(), np.uint8).reshape(arms, -1) - 48
    used = np.zeros((n, arms), int)
    pulls, first = [[] for _ in range(n)], None
    for t in range(longest):
        if clock:
            clock.check()
        on = np.flatnonzero(total > t)
        v = values(counts[on], left0[on] - t)
        k = (v >= v.max(axis=1, keepdims=True) - TIE).argmax(axis=1)
        if first is None:
            first = v
        won = record[on, k, used[on, k]]
        used[on, k] += 1
        counts[on, k, 1 - won] += 1
        for i, choice in zip(on.tolist(), k.tolist()):
            pulls[i].append(choice)
    return pulls, first


def _pulls_ok(output, campaigns, arms):
    return (isinstance(output, dict) and set(output) == {"pulls"} and isinstance(output["pulls"], list)
            and len(output["pulls"]) == len(campaigns)
            and all(isinstance(p, list) and len(p) == (left if record else 1)
                    and all(type(k) is int and 0 <= k < arms for k in p)
                    for p, (_, left, record) in zip(output["pulls"], campaigns)))


def _number_rows(rows, count, arms):
    return (isinstance(rows, list) and len(rows) == count and all(
        isinstance(r, list) and len(r) == arms and all(type(v) in (int, float) and math.isfinite(v) for v in r)
        for r in rows))


# =================================================================== bandit_gittins_next
def _gittins(a, b, horizon):
    """Finite-horizon Gittins index per option (arrays a, b): max over stopping rules of expected reward / expected
    pulls, by Dinkelbach iteration. Each step solves the stopping problem at the current index exactly and moves to that
    rule's reward/time ratio; the sequence increases to the index and stops when it no longer moves."""
    import numpy as np
    index = a / (a + b)
    if horizon == 1:
        return index
    means = [(a[:, None] + np.arange(n + 1)) / (a + b + n)[:, None] for n in range(horizon)]
    for _ in range(100):
        lam = index[:, None]
        reward = np.zeros((len(a), horizon + 1))
        pulls = np.zeros_like(reward)
        for n in range(horizon - 1, -1, -1):
            m = means[n]
            r = m * (1.0 + reward[:, 1:n + 2]) + (1.0 - m) * reward[:, :n + 1]
            t = 1.0 + m * pulls[:, 1:n + 2] + (1.0 - m) * pulls[:, :n + 1]
            if n:
                go = r - lam * t > 0.0
                r, t = r * go, t * go
            reward, pulls = r, t
        new = reward[:, 0] / pulls[:, 0]
        if np.all(new - index <= 1e-13):
            break
        index = np.maximum(new, index)
    return index


def _by_state(function, a, b, left):
    """Evaluate ``function(a, b, horizon)`` once per distinct (a, b, pulls left)."""
    import numpy as np
    out = np.empty(a.shape)
    for h in np.unique(left):
        rows = left == h
        pairs, back = np.unique(np.stack([a[rows].ravel(), b[rows].ravel()], axis=1), axis=0, return_inverse=True)
        out[rows] = function(pairs[:, 0], pairs[:, 1], int(h))[back.ravel()].reshape(-1, a.shape[1])
    return out


def _index_rule(priors, rule):
    import numpy as np
    prior = np.array(priors)
    return lambda counts, left: rule(prior[None, :, 0] + counts[:, :, 0], prior[None, :, 1] + counts[:, :, 1], left)


def index_solve(data, budget):
    priors, campaigns = _index_model(data)
    try:
        pulls, first = _run(campaigns, _index_rule(priors, lambda a, b, left: _by_state(_gittins, a, b, left)),
                            _Clock(budget))
    except TimeoutError:
        return _late("the index of every option at every pull")
    return answer({"pulls": pulls},
                  {"method": "finite-horizon Gittins index by Dinkelbach iteration", "first_index": first.tolist(),
                   "scope": "independent options under the declared Beta priors; near-optimal heuristic at a finite "
                            "horizon, not a proof of optimality"})


def _stopping_value(a, b, horizon, charge):
    """Value of pulling once, then continuing or stopping optimally, when each pull costs ``charge``; and how fast it
    falls as the charge rises (verifier side: weights instead of means, one combined value instead of two)."""
    import numpy as np
    charge = np.asarray(charge, float)[:, None]
    value, slope = np.zeros((len(a), horizon + 1)), np.zeros((len(a), horizon + 1))
    for n in range(horizon - 1, -1, -1):
        up = a[:, None] + np.arange(n + 1)
        down = b[:, None] + n - np.arange(n + 1)
        mass = (a + b + n)[:, None]
        go = (up * (1.0 + value[:, 1:n + 2]) + down * value[:, :n + 1]) / mass - charge
        fall = 1.0 + (up * slope[:, 1:n + 2] + down * slope[:, :n + 1]) / mass
        if n:
            keep = go > 0.0
            go, fall = np.where(keep, go, 0.0), np.where(keep, fall, 0.0)
        value, slope = go, fall
    return value[:, 0], slope[:, 0]


def _index_by_root(a, b, horizon):
    """The charge at which the stopping value is zero, from above: start at charge 1 (value <= 0) and bracket."""
    import numpy as np
    low, high = a / (a + b), np.ones(len(a))
    guess = low.copy()
    for _ in range(80):
        value, slope = _stopping_value(a, b, horizon, guess)
        low = np.where(value >= 0.0, guess, low)
        high = np.where(value < 0.0, guess, high)
        if np.all((np.abs(value) <= 1e-12) | (high - low <= 1e-13)):
            break
        step = guess + value / slope
        guess = np.where((step >= low) & (step <= high), step, 0.5 * (low + high))
    return guess


def index_verify(data, output, certificate):
    priors, campaigns = _index_model(data)
    arms = len(priors)
    if not _pulls_ok(output, campaigns, arms):
        return {"output_shape": False}
    rows = certificate.get("first_index") if isinstance(certificate, dict) else None
    if not _number_rows(rows, len(campaigns), arms):
        return {"certificate_shape": False}
    need = {}                                       # remaining -> distinct (alpha, beta) met anywhere at that point
    paths = []
    for (counts, left, record), pulls in zip(campaigns, output["pulls"]):
        state, seen, path = [list(c) for c in counts], [0] * arms, []
        for t, k in enumerate(pulls):
            here = tuple((p[0] + c[0], p[1] + c[1]) for p, c in zip(priors, state))
            need.setdefault(left - t, set()).update(here)
            path.append((left - t, here, k))
            if record:
                state[k][0 if record[k][seen[k]] == "1" else 1] += 1
                seen[k] += 1
        paths.append(path)
    import numpy as np
    table = {}
    for h, states in need.items():
        states = sorted(states)
        found = _index_by_root(np.array([s[0] for s in states]), np.array([s[1] for s in states]), h)
        table[h] = dict(zip(states, found.tolist()))
    claims = all(abs(table[h][s] - v) <= 1e-8 for path, row in zip(paths, rows)
                 for (h, here, _) in path[:1] for s, v in zip(here, row))
    follows = True
    for path in paths:
        for h, here, k in path:
            v = [table[h][s] for s in here]
            follows &= v[k] >= max(v) - 2 * TIE and not any(v[j] >= max(v) - TIE / 2 for j in range(k))
    return {"output_shape": True, "first_index_recomputed": claims, "every_pull_has_the_highest_index": bool(follows)}


# --------------------------------------------------------------- rules that compete on independent options
def _means(a, b, left):
    return a / (a + b)


def _kg_independent(a, b, left):
    """Finite-horizon knowledge gradient (Frazier, Powell and Dayanik 2008)."""
    import numpy as np
    m = a / (a + b)
    order = np.sort(m, axis=1)
    top = order[:, -1:]
    other = np.where(m >= top, order[:, -2:-1], top)
    gain = m * np.maximum((a + 1) / (a + b + 1), other) + (1 - m) * np.maximum(a / (a + b + 1), other) - top
    return m + (left[:, None] - 1) * gain


def _efe_independent(a, b, left):
    """Expected free energy with information about each option's rate, scaled by the square root of the pulls left."""
    import numpy as np
    from scipy.special import betaln, digamma

    def h(x, y):
        return betaln(x, y) - (x - 1) * digamma(x) - (y - 1) * digamma(y) + (x + y - 2) * digamma(x + y)
    m = a / (a + b)
    info = h(a, b) - m * h(a + 1, b) - (1 - m) * h(a, b + 1)
    return m * LN_PREFERENCE + np.sqrt(left[:, None]) * info


def _ucb_independent(a, b, left):
    """Bayesian upper bound at level 1 - 1/(pulls left + 1): the horizon-aware form of Bayes-UCB."""
    from scipy.special import betaincinv
    return betaincinv(a, b, 1.0 - 1.0 / (left[:, None] + 1.0))


def _index_arm(rule):
    def act(data):
        priors, campaigns = _index_model(data)
        return {"pulls": _run(campaigns, _index_rule(priors, rule))[0]}
    return act


index_greedy = _index_arm(_means)
index_knowledge_gradient = _index_arm(_kg_independent)
index_scaled_information = _index_arm(_efe_independent)
index_bayes_ucb = _index_arm(_ucb_independent)

REPLAYS = 200


def _record(rng, rates, horizon):
    import numpy as np
    draws = rng.random((len(rates), horizon)) < np.asarray(rates)[:, None]
    return ["".join("1" if x else "0" for x in row) for row in draws]


def index_instance(seed):
    """Synthetic closed-loop replay. 4-6 independent options on even seeds, 7-10 on odd; 200 recorded campaigns of 30-60
    pulls from the start, each with its own true rates drawn from the declared priors."""
    import numpy as np
    r = random.Random(f"genome:bandit_gittins_next:{seed}")
    rng = np.random.default_rng([1523, 1, seed])
    arms = r.randint(4, 6) if seed % 2 == 0 else r.randint(7, 10)
    priors = [[float(r.choice((1, 1, 2, 3))), float(r.choice((1, 1, 2, 3)))] for _ in range(arms)]
    horizon = r.randint(30, 60)
    rates = rng.beta([p[0] for p in priors], [p[1] for p in priors], size=(REPLAYS, arms)).tolist()
    return ({"arm_priors": priors,
             "campaigns": [{"counts": [[0, 0] for _ in priors], "remaining": horizon,
                            "outcomes": _record(rng, row, horizon)} for row in rates]}, {"rates": rates})


def replay_score(data, truth, output):
    """Minus the mean gap, per pull, between the best option's true rate and the pulled option's true rate."""
    if not isinstance(output, dict):
        return {"quality": -1e6, "category": "abstain"}
    rates, rows = truth["rates"], data["campaigns"]
    campaigns = [(None, c["remaining"], c.get("outcomes")) for c in rows]
    if not _pulls_ok(output, campaigns, len(rates[0])):
        return {"quality": -2e6, "category": "wrong"}
    loss = [max(p) - math.fsum(p[k] for k in pulls) / len(pulls) for p, pulls in zip(rates, output["pulls"])]
    return {"quality": -math.fsum(loss) / len(loss), "category": "correct"}


# =================================================================== meta_active_inference_probe
def _h2(q):
    import numpy as np
    q = np.clip(q, 1e-300, 1.0)
    r = np.clip(1.0 - q, 1e-300, 1.0)
    return -(q * np.log(q) + r * np.log(r))


def _best_option_information(belief, rates):
    """(predictive success, I(best option; outcome)) per option, for beliefs [n, M] and rates [K, M]."""
    import numpy as np
    best = rates.argmax(axis=0)
    m = belief @ rates.T
    info = _h2(m)
    for j in np.unique(best):
        member = best == j
        mass = belief[:, member].sum(axis=1, keepdims=True)                      # P(option j is best)
        given = (belief[:, member] @ rates[:, member].T) / np.maximum(mass, 1e-300)
        info = info - mass * _h2(given)
    return m, np.maximum(info, 0.0)


def _probe_efe(belief, rates, left):
    import numpy as np
    m, info = _best_option_information(belief, rates)
    return m * LN_PREFERENCE + INFORMATION_WEIGHT * np.sqrt(left[:, None]) * info


def _probe_rule(prior, rates, rule):
    """A rule on beliefs as a rule on counts: posterior over hypotheses in log space."""
    import numpy as np
    table = np.array(rates)
    start, win, lose = np.log(np.array(prior)), np.log(table), np.log1p(-table)

    def values(counts, left):
        logs = start + counts[:, :, 0] @ win + counts[:, :, 1] @ lose
        belief = np.exp(logs - logs.max(axis=1, keepdims=True))
        return rule(belief / belief.sum(axis=1, keepdims=True), table, left)
    return values


def probe_solve(data, budget):
    prior, rates, campaigns = _probe_model(data)
    try:
        pulls, first = _run(campaigns, _probe_rule(prior, rates, _probe_efe), _Clock(budget))
    except TimeoutError:
        return _late("expected free energy at every pull")
    return answer({"pulls": pulls},
                  {"method": "one-step expected free energy, epistemic term on the identity of the best option",
                   "first_neg_efe": first.tolist(), "ln_preference": LN_PREFERENCE,
                   "information_weight": INFORMATION_WEIGHT,
                   "scope": "the declared hypotheses, prior and rates are trusted; a heuristic next action, not a "
                            "proof of optimality"})


def _probe_table(prior, rates, counts, left):
    """-G per option in pure Python: information as an expected relative entropy, not a difference of entropies."""
    hyps, options = range(len(prior)), range(len(rates))
    logs = [math.log(prior[h]) + math.fsum(s * math.log(rates[k][h]) + f * math.log(1.0 - rates[k][h])
                                           for k, (s, f) in enumerate(counts) if s or f) for h in hyps]
    top = max(logs)
    weight = [math.exp(v - top) for v in logs]
    total = math.fsum(weight)
    groups = {}
    for h in hyps:
        groups.setdefault(max(options, key=lambda k: (rates[k][h], -k)), []).append((h, weight[h] / total))
    out = []
    for k in options:
        joint = [(math.fsum(p for _, p in g), math.fsum(p * rates[k][h] for h, p in g)) for g in groups.values()]
        m = math.fsum(x for _, x in joint)
        info = 0.0
        for mass, x in joint:
            if mass > 0.0:
                q = min(max(x / mass, 1e-300), 1.0 - 1e-16)
                info += mass * (q * math.log(q / m) + (1.0 - q) * math.log((1.0 - q) / (1.0 - m)))
        out.append(m * math.log(100.0) + 2.0 * left ** 0.5 * info)
    return out


def probe_verify(data, output, certificate):
    prior, rates, campaigns = _probe_model(data)
    arms = len(rates)
    if not _pulls_ok(output, campaigns, arms):
        return {"output_shape": False}
    cert = certificate if isinstance(certificate, dict) else {}
    rows = cert.get("first_neg_efe")
    if not _number_rows(rows, len(campaigns), arms):
        return {"certificate_shape": False}
    known, claims, follows = {}, True, True
    for (counts, left, record), pulls, row in zip(campaigns, output["pulls"], rows):
        state, seen = [list(c) for c in counts], [0] * arms
        for t, k in enumerate(pulls):
            key = (left - t, tuple(map(tuple, state)))
            if key not in known:
                known[key] = _probe_table(prior, rates, key[1], left - t)
            v = known[key]
            if t == 0:
                claims &= all(abs(x - y) <= 1e-8 for x, y in zip(row, v))
            follows &= v[k] >= max(v) - 2 * TIE and not any(v[j] >= max(v) - TIE / 2 for j in range(k))
            if record:
                state[k][0 if record[k][seen[k]] == "1" else 1] += 1
                seen[k] += 1
    return {"output_shape": True, "declared_parameters": cert.get("ln_preference") == LN_PREFERENCE
            and cert.get("information_weight") == INFORMATION_WEIGHT,
            "first_neg_efe_recomputed": bool(claims), "every_pull_minimises_expected_free_energy": bool(follows)}


# --------------------------------------------------------------- rules that compete on shared-cause options
def _probe_means(belief, rates, left):
    return belief @ rates.T


def _probe_after(belief, rates):
    """(m, best mean after success, best mean after failure) per option, each already weighted by its probability."""
    options, count = rates.shape
    m = belief @ rates.T
    pairs = (rates[:, None, :] * rates[None, :, :]).reshape(-1, count)
    both = (belief @ pairs.T).reshape(len(belief), options, options)
    return m, both.max(axis=-1), (m[:, None, :] - both).max(axis=-1)


def _probe_kg(belief, rates, left):
    m, up, down = _probe_after(belief, rates)
    return m + (left[:, None] - 1) * (up + down - m.max(axis=1, keepdims=True))


def _probe_lookahead(belief, rates, left):
    m, up, down = _probe_after(belief, rates)
    return m + (up + down) * (left[:, None] > 1)


def _probe_ids(belief, rates, left):
    """Deterministic information-directed sampling (Russo and Van Roy 2014): least squared regret per nat."""
    import numpy as np
    m, info = _best_option_information(belief, rates)
    gap = np.maximum((belief @ rates.max(axis=0))[:, None] - m, 1e-12)
    return np.log(np.maximum(info, 1e-18)) - 2.0 * np.log(gap)


def _probe_arm(rule):
    def act(data):
        prior, rates, campaigns = _probe_model(data)
        return {"pulls": _run(campaigns, _probe_rule(prior, rates, rule))[0]}
    return act


probe_greedy = _probe_arm(_probe_means)
probe_knowledge_gradient = _probe_arm(_probe_kg)
probe_lookahead2 = _probe_arm(_probe_lookahead)
probe_information_directed = _probe_arm(_probe_ids)


def _probe_world(r):
    """Shared-cause options: 6-16 hypotheses, 4-8 options, one or two of them informative but poorly paid probes."""
    count, options = r.randint(6, 16), r.randint(4, 8)
    rates = [[0.1 + 0.8 * r.betavariate(1.2, 1.2) for _ in range(count)] for _ in range(options)]
    for k in range(r.randint(1, 2)):
        rates[k] = [0.05 if r.random() < 0.5 else r.uniform(0.30, 0.45) for _ in range(count)]
    weight = [r.gammavariate(2.0, 1.0) for _ in range(count)]
    prior = [max(w / sum(weight), 1e-6) for w in weight]
    return [p / sum(prior) for p in prior], rates


def probe_instance(seed):
    """Synthetic closed-loop replay of shared-cause options (``_probe_world``): 200 recorded campaigns of 20-60 pulls
    from the start, each with its own true hypothesis drawn from the declared prior."""
    import numpy as np
    r = random.Random(f"genome:meta_active_inference_probe:{seed}")
    rng = np.random.default_rng([1523, 2, seed])
    prior, rates = _probe_world(r)
    horizon = r.randint(20, 60)
    worlds = rng.choice(len(prior), size=REPLAYS, p=prior)
    truth = [[row[h] for row in rates] for h in worlds.tolist()]
    return ({"hypothesis_prior": prior, "success_rates": rates,
             "campaigns": [{"counts": [[0, 0] for _ in rates], "remaining": horizon,
                            "outcomes": _record(rng, row, horizon)} for row in truth]}, {"rates": truth})


# =================================================================== genomes
_DEV = "seeds 0-9 dev, held-out seeds fixed by the admission freeze"
_TRUST = "the declared priors are trusted; a wrong prior gives a confidently wrong choice"
_BERNOULLI = "success/failure outcomes and unchanging success rates only"
_MEMORY = "stateless (recomputed from the declared model and the observed counts on every call)"
_LIVE = ("a campaign is {counts: [[successes, failures] per option], remaining, outcomes?}: without outcomes one next "
         "pull is returned; with a record of outcomes the campaign is replayed to its end")
_COMPETITOR_RULE = ("rule declared before the dev run: of the deployable alternatives, the lowest mean dev regret on "
                    "seeds 0-9")

INTELLIGENCES = [
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="solver.bandit.exact_dp", version="1.0.0", family="bandit_exact_dp", layer=3,
            operation="bandit_plan_exact", epistemic_class="strategic",
            subgeometry="repeated choice among 2-3 options with unknown success rates, small enough for every count "
                        "state: a finite-horizon Bernoulli bandit with a declared Beta prior per arm",
            source_provenance="Bellman (1957) backward induction; Beta-Bernoulli conjugacy",
            buildability="BUILDABLE_NOW", native_representation="arm_priors [K] of [alpha, beta]; horizon T",
            required_inputs=("arm_priors", "horizon"),
            output_contract={"policy": "object: counts key 's0.f0.s1.f1[...]' -> arm index, for every count state "
                                       "reachable under the policy",
                             "expected_reward": "exact expected total successes under the declared priors"},
            algorithm_or_runtime="backward induction over all count states, one total at a time; the policy is then "
                                 "restricted to the states it reaches",
            parameters={"tie_rule": "lowest arm index within 1e-12"}, memory_model=_MEMORY,
            learning_rule="Bayesian conjugate update inside the plan; nothing is learned across calls",
            composition_inputs=("a declared prior over success rates of competing methods, routes, vendors or offers",),
            composition_outputs=("a complete optimal trial policy with its exact expected total successes",),
            evidence_type="decision_analysis",
            verification_method="policy enumerated from the priors (legal, complete, exact reward) and every reachable "
                                "action checked against a separate top-down Bellman recursion at its own state",
            confidence_semantics="optimal under the declared priors; says nothing about whether they are right",
            resource_profile=f"O(count states x K); refused above {ail.MAX_STATES} count states",
            latency_profile="tens of milliseconds to about a second within the declared bounds",
            known_strengths=("no policy earns more under the declared priors",
                             "a complete, checkable policy table rather than one next action"),
            known_failure_modes=(_TRUST, _BERNOULLI),
            counterindications=("more options or a longer horizon than the bounds (use bandit_gittins_next)",
                                "options that share a hidden cause (use meta_active_inference_probe)"),
            abstention_conditions=("latency budget exceeded (UNKNOWN, no partial policy)",
                                   f"inputs outside the declared bounds (refused above {ail.MAX_STATES} count states)"),
            benchmark_suite="synthetic Beta-Bernoulli bandits: two arms with T 18-24, three arms with T 12-14; quality "
                            "minus the regret to the exact optimum over T; " + _DEV,
            baseline="greedy posterior mean",
            competitor="expected-free-energy planner (library family meta_active_inference_learning)",
            lineage=LINEAGE),
        solve=dp_solve, verify=dp_verify, instance=dp_instance, score=ail.score, baseline=ail.baseline,
        competitor=dp_competitor, subregion=ail.subregion, competitor_family=f"{ail.FAMILY}@{ail.INTELLIGENCES[0].genome.version}",
        notes={"competitor_selection": _COMPETITOR_RULE + ": expected free energy 0.00079, two-step lookahead 0.00120, "
                                       "knowledge gradient 0.00167",
               "dev_result": "10-0 against greedy and 10-0 against the competitor, as an exact optimum must be"}),
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="solver.bandit.gittins_next", version="1.0.0", family="bandit_gittins_next", layer=3,
            operation="bandit_index_next", epistemic_class="strategic",
            subgeometry="next choice among many independent options with unknown success rates and a long horizon, "
                        "where a full policy table is out of reach",
            source_provenance="Gittins (1979) and Gittins, Glazebrook and Weber (2011) allocation indices; finite-"
                              "horizon form as in Nino-Mora (2011) and Lattimore (2016); Dinkelbach (1967)",
            buildability="BUILDABLE_NOW", native_representation="arm_priors [K] of [alpha, beta]; open campaigns",
            required_inputs=("arm_priors", "campaigns"),
            output_contract={"pulls": "per campaign, the option index of the next pull (live) or of every pull (replay)"},
            algorithm_or_runtime="per option, the largest expected reward per pull any stopping rule can earn within "
                                 "the pulls left, by Dinkelbach iteration on an optimal-stopping recursion",
            parameters={"tie_rule": "lowest option index within 1e-9"}, memory_model=_MEMORY,
            learning_rule="Bayesian conjugate update from observed successes and failures",
            composition_inputs=("a declared prior per option", _LIVE),
            composition_outputs=("the next option to try in each campaign, with every option's index",),
            evidence_type="decision_analysis",
            verification_method="each campaign replayed from its past alone; at every pull each option's index "
                                "recomputed as the root of its optimal-stopping value by a separate recursion",
            confidence_semantics="the index is exact under the declared priors; following it is a near-optimal "
                                 "heuristic at a finite horizon, not a proof of optimality",
            resource_profile="O(horizon^2) per distinct option state and pull; numpy",
            latency_profile="milliseconds for a live decision; under a second for 200 campaigns of 60 pulls",
            known_strengths=("prices each option on its own, so options add cost linearly",
                             "on dev it had the lowest mean regret of five rules"),
            known_failure_modes=(_TRUST, _BERNOULLI, "optimal only for discounted endless horizons"),
            counterindications=("options that share a hidden cause (their values are not separable)",
                                "small problems where exact DP is affordable (use bandit_exact_dp)"),
            abstention_conditions=("latency budget exceeded (UNKNOWN)",
                                   f"more than {MAX_INDEX_ARMS} options, {MAX_INDEX_HORIZON} pulls or "
                                   f"{MAX_CAMPAIGNS} campaigns (refused)"),
            benchmark_suite="synthetic closed-loop replay: 200 recorded campaigns of 30-60 pulls, 4-10 independent "
                            "options; quality minus the mean gap to the best option's true rate; " + _DEV,
            baseline="greedy posterior mean",
            competitor="expected free energy with information about each option's rate, scaled by the square root of "
                       "the pulls left",
            lineage=LINEAGE),
        solve=index_solve, verify=index_verify, instance=index_instance, score=replay_score, baseline=index_greedy,
        competitor=index_scaled_information,
        subregion=lambda data: "up_to_6_options" if len(data["arm_priors"]) <= 6 else "over_6_options",
        notes={"competitor_selection": _COMPETITOR_RULE + ": scaled information 0.05890, Bayes-UCB 0.06103, knowledge "
                                       "gradient 0.06159",
               "dev_result": "mean regret 0.05803; 10-0 against greedy, 7-3 against the competitor"}),
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="meta.active_inference.shared_cause_probe", version="1.0.0",
            family="meta_active_inference_probe", layer=5, operation="active_infer_probe_next",
            epistemic_class="strategic",
            subgeometry="next choice among options whose success rates depend on one hidden cause, so that pulling one "
                        "option teaches about the others and a poorly paid probe can be worth its cost",
            source_provenance="Friston et al. (2015, 2017) expected free energy (pragmatic plus epistemic value); "
                              "Russo and Van Roy (2014) information about the optimal action; Frazier et al. (2009) "
                              "correlated knowledge gradient",
            buildability="BUILDABLE_NOW",
            native_representation="hypothesis_prior [M]; success_rates [K][M]; open campaigns",
            required_inputs=("hypothesis_prior", "success_rates", "campaigns"),
            output_contract={"pulls": "per campaign, the option index of the next pull (live) or of every pull (replay)"},
            algorithm_or_runtime="maximise m ln(100) + 2 sqrt(L) I(best option; outcome): predictive success weighed by "
                                 "a declared preference plus information about which option is best, scaled by the "
                                 "square root of the L pulls left",
            parameters={"ln_preference": "ln 100", "information_weight": INFORMATION_WEIGHT,
                        "horizon_scaling": "sqrt(remaining)", "tie_rule": "lowest option index within 1e-9"},
            memory_model=_MEMORY,
            learning_rule="exact Bayesian update of the belief over the declared hypotheses",
            composition_inputs=("a declared set of hypotheses with each option's success rate under each", _LIVE),
            composition_outputs=("the next option to try in each campaign, with every option's expected free energy",),
            evidence_type="decision_analysis",
            verification_method="each campaign replayed from its past alone in pure Python: belief, predictive success "
                                "and information (as expected relative entropy) recomputed at every pull",
            confidence_semantics="the expected free energy is exact under the declared hypotheses; acting on it is a "
                                 "heuristic, not a proof of optimality",
            resource_profile="O(options x hypotheses) per campaign and pull; numpy",
            latency_profile="about a millisecond for a live decision; tens of milliseconds for 200 campaigns of 60 pulls",
            known_strengths=("values a probe that pays nothing itself when it reveals which option pays",
                             "the information term's contribution is directly measured: without it the rule is the "
                             "baseline"),
            known_failure_modes=("the true cause must be one of the declared hypotheses", _BERNOULLI,
                                 "the weight 2 sqrt(L) was chosen among 12 variants on exploration problems of the "
                                 "same generator; it is not derived"),
            counterindications=("independent options (use bandit_gittins_next, which was better on every exploration "
                                "problem)", "a single final decision after the tests (nothing accumulates while probing)"),
            abstention_conditions=("latency budget exceeded (UNKNOWN)",
                                   f"more than {MAX_HYPOTHESES} hypotheses, {MAX_PROBE_ARMS} options, "
                                   f"{MAX_PROBE_HORIZON} pulls or {MAX_CAMPAIGNS} campaigns (refused)"),
            benchmark_suite="synthetic closed-loop replay: 200 recorded campaigns of 20-60 pulls over 6-16 hypotheses "
                            "and 4-8 options, one or two of them informative but poorly paid; quality minus the mean gap "
                            "to the best option's true rate; " + _DEV,
            baseline="greedy predictive success (the exact ablation: the same rule without the information term)",
            competitor="deterministic information-directed sampling (least squared regret per nat about the best option)",
            lineage=LINEAGE + ("meta_active_inference (known model) and meta_active_inference_learning (learned model): "
                               "this genome keeps their preference and changes the epistemic target and its scaling",)),
        solve=probe_solve, verify=probe_verify, instance=probe_instance, score=replay_score, baseline=probe_greedy,
        competitor=probe_information_directed,
        subregion=lambda data: ("up_to_40_pulls" if data["campaigns"][0]["remaining"] <= 40 else "over_40_pulls"),
        notes={"competitor_selection": _COMPETITOR_RULE + ": information-directed sampling 0.05092, knowledge gradient "
                                       "0.05273, two-step lookahead 0.05718",
               "dev_result": "mean regret 0.04947; 8-2 against greedy, 6-4 against the competitor",
               "relation": "complements bandit_gittins_next: an index needs independent options, this rule needs a "
                           "shared cause"}),
]
