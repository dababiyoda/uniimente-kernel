"""Layer 5 intelligence: active inference where the generative model must be learned (``meta_active_inference_learning``).

Why this family exists (lineage). Admission v10 (``docs/evidence/greg-genome-admission/2026-11-05-v10``) recorded
``meta_active_inference`` 1.0.0 SUPERSEDED: on sequential fault diagnosis with a *known* model it lost 0-24-6 to its
own ablation, horizon-2 Bayesian decision theory without the epistemic term. On 2026-12-15 the founder rejected
reading that result as a smaller Mind ("The mind was supposed to have multitudes of complex thinking mechanisms";
board #96 comment 7743490772). The residual question was therefore not "is active inference useless" but "on which
geometry does its epistemic term causally add value". Development work on 2026-12-15 (seeds 0-9 only; every look
recorded in ``docs/evidence/greg-active-inference-learning/2026-12-15-dev/README.md``) found:

* known model, weak evidence (likelihood ratios near 1): the epistemic term still loses (0-10, 2-6-2, 0-9-1 in three
  declared generator settings), and applying it only at the planning frontier loses too (1-8-1 on v10's regimes,
  0-9-1 on weak evidence). With a known model, the expected-loss recursion already prices information exactly, and
  an information bonus can only double-count it;
* model to be learned (this genome): the epistemic term is valued *about the model's parameters*, which a horizon-2
  expected-reward planner truncates away. There the candidate beat its exact ablation 10-0 and myopic Bayes 10-0.

Native geometry: a finite-horizon Bernoulli bandit with a declared Beta prior per arm. GREG faces it whenever it must
choose repeatedly among methods, routes, vendors or offers whose success rates are themselves unknown, and every trial
both earns and teaches. K arms (2-3), horizon T pulls; arm k succeeds with unknown rate p_k ~ Beta(a_k, b_k); reward
1 per success. A policy maps the observed counts (successes, failures per arm) to the arm to pull next.

Candidate (``active_infer_explore``): receding-horizon expected-free-energy minimisation over a planning horizon
H = min(2, pulls left), with preferences declared as a Boltzmann prior: a success is 100 times preferred to a failure,
so lam = 1 / ln 100 (the same declared precision as ``meta_active_inference``; not tuned). For counts b:

    G_h(b) = min_k [ -m_k(b)/lam - IG_k(b) + m_k G_{h-1}(b_k+) + (1 - m_k) G_{h-1}(b_k-) ],   G_0 = 0
    m_k(b) = a'_k / (a'_k + b'_k)                       (posterior predictive success probability)
    IG_k(b) = H[Beta(a'_k, b'_k)] - E_o H[Beta after o]  (expected information gain about p_k, nats)

The arm minimising G is pulled (lowest index on ties). The policy is expanded over every count state reachable
under it, and its exact expected total reward is computed along the expansion.

Truth (``instance``): the Bayes-optimal expected total reward by exact backward induction over every count state
(a separate memoised recursion; it shares no helper with the solver). Quality: minus the normalised regret,
-(optimum - policy value) / T.

Categories (score): a policy is ``wrong`` when it is not a legal, complete policy (a state reachable under it that
has no action, an action that is not an arm, an entry for a state it never reaches, a malformed key) or when its
claimed expected reward differs from the exact enumeration (relative 1e-7). Every legal policy is ``correct``; its
sub-optimality is carried by its quality, as in ``meta_active_inference``.

Verifier (independent code path): the table is enumerated from the priors with its own recursion and its own key
parser; every reachable state checked to have a legal action and every entry checked reachable; the expected reward
recomputed; the declared parameters checked; and the expected-free-energy table recomputed with a different digamma
(central differences of ``math.lgamma``, not the solver's asymptotic series) at the root *and at every reachable
state*, each action checked to be its argmin. Two claims are reported as separate checks: (1) a legal policy whose
expected reward is exact under the declared priors; (2) a policy that follows the declared active-inference rule at
every reachable state. Founder review on 2026-12-15 asked for (2): before it, a policy that kept the root action and
changed a later one, with an honestly recomputed reward, was accepted on 50 of 50 dev forgeries; after it, 0 of 50.
Cost on dev: at most 0.17 s per verification, about one solve. Neither claim says the priors describe reality.

Baseline: greedy posterior mean (pull the arm with the highest m_k; lowest index on ties).

Competitor (rule declared before this genome's dev run, the same rule as ``meta_active_inference``: of the standard
Bayesian decision-theoretic policies, the one with the lowest mean dev regret on seeds 0-9, measured on the
competitors alone): ``knowledge_gradient`` (Frazier, Powell and Dayanik 2008; finite-horizon form: immediate mean plus
remaining pulls times the one-step expected gain in the best posterior mean) and ``bayes_lookahead2`` (the exact
ablation: this candidate without the epistemic term). The scratch prototype of 2026-12-15 (a different generator)
measured knowledge gradient 0.0014 and bayes_lookahead2 0.0018 and predicted knowledge gradient; the rule is applied to
this genome's own dev run, not the prototype, and that run reversed the order.
Dev result (recorded after the run, nothing changed in response): mean regret / T on seeds 0-9 was baseline 0.00349,
knowledge_gradient 0.00112, bayes_lookahead2 0.00101, candidate 0.00061; ``bayes_lookahead2`` is the competitor. The
candidate beats the baseline 10-0 and its exact ablation 9-1 (status_if_heldout_matched: DEFAULT_FOR_GEOMETRY under
the rule's significance test only if held-out replicates). Diagnostic, not the rule: knowledge gradient beats the
candidate 6-4 head to head (it wins seeds 0, 3, 4, 7, 8, 9) although its mean regret is higher: the two are
complementary, a composition candidate recorded for later, not built here. All ten answers verified; largest output
66.5 kB; slowest solve 0.16 s.

Everything here is read-only computation on a declared model: nothing observes a real system and no output creates
authority. The benchmark is synthetic. Development seeds 0-9 only; held-out seeds are fixed by an admission freeze
claimed on board #96 first.
"""
from __future__ import annotations

import math
import random
import re
import time
from math import comb, lgamma

from .contract import Executable, GenomeError, IntelligenceGenome, answer, finite

LINEAGE = ("INTENT-20261021-MIND-MAXIMUM-CONTINUATION section 4 (restore the full five-layer scope)",
           "INTENT-20261007-VERIFIED-POLYINTELLIGENCE-LIFT",
           "docs/evidence/greg-genome-admission/2026-11-05-v10 (meta_active_inference SUPERSEDED, 0-24-6)",
           "founder correction 2026-12-15, board #96 comment 7743490772 (multi-mechanism Mind is the destination)",
           "docs/evidence/greg-active-inference-learning/2026-12-15-dev (development record)")

FAMILY = "meta_active_inference_learning"
MIN_ARMS, MAX_ARMS = 2, 3
MAX_HORIZON = 40
MAX_STATES = 120_000                    # comb(T + 2K, 2K): every count state; refused above this
HORIZON = 2
PREFERENCE_RATIO = 100.0                # a success is 100 times preferred to a failure
CLAIM_RTOL = 1e-7
REGIMES = ("two_arm_long", "two_arm_long", "three_arm")


# =================================================================== input
def _model(data):
    """(priors [(a, b)], T) after bound checks; raises GenomeError."""
    if not isinstance(data, dict) or set(data) - {"arm_priors", "horizon"}:
        raise GenomeError("data is {arm_priors, horizon}")
    arms, horizon = data.get("arm_priors"), data.get("horizon")
    if not isinstance(arms, list) or not MIN_ARMS <= len(arms) <= MAX_ARMS:
        raise GenomeError(f"arm_priors: {MIN_ARMS}-{MAX_ARMS} [alpha, beta] pairs")
    priors = []
    for pair in arms:
        if not isinstance(pair, list) or len(pair) != 2:
            raise GenomeError("an arm prior is [alpha, beta]")
        priors.append((finite(pair[0], low=0.5, high=50.0, name="alpha"),
                       finite(pair[1], low=0.5, high=50.0, name="beta")))
    if type(horizon) is not int or not 1 <= horizon <= MAX_HORIZON:
        raise GenomeError(f"horizon: integer 1-{MAX_HORIZON}")
    if comb(horizon + 2 * len(priors), 2 * len(priors)) > MAX_STATES:
        raise GenomeError(f"state space above {MAX_STATES} count states; refused")
    return priors, horizon


def _key(counts):
    return ".".join(str(c) for pair in counts for c in pair)


def pack(table):
    """{counts: arm} as a small object. One row per setting of every arm but the last, keyed 's0.f0' (three arms:
    's0.f0.s1.f1'), holding one character per count of the last arm in the order (0,0) (0,1) (1,0) (0,2) (1,1) (2,0)...:
    the arm to pull, or '-' where the policy never arrives. 1.0.x wrote one key per state, and a two-arm policy of
    more than about 31 pulls was then larger than a solver may return, so GREG got no answer at all."""
    rows = {}
    for counts, arm in table.items():
        s, f = counts[-1]
        rows.setdefault(_key(counts[:-1]), {})[(s + f) * (s + f + 1) // 2 + s] = str(arm)
    return {key: "".join(row.get(i, "-") for i in range(max(row) + 1)) for key, row in rows.items()}


def _lam():
    return 1.0 / math.log(PREFERENCE_RATIO)


# =================================================================== solver side
def _digamma(x):
    r = 0.0
    while x < 6.0:
        r -= 1.0 / x
        x += 1.0
    f = 1.0 / (x * x)
    return r + math.log(x) - 0.5 / x - f * (1.0 / 12 - f * (1.0 / 120 - f / 252))


def _beta_entropy(a, b):
    return (lgamma(a) + lgamma(b) - lgamma(a + b) - (a - 1) * _digamma(a) - (b - 1) * _digamma(b)
            + (a + b - 2) * _digamma(a + b))


def _gain(a, b):
    m = a / (a + b)
    return _beta_entropy(a, b) - (m * _beta_entropy(a + 1, b) + (1 - m) * _beta_entropy(a, b + 1))


class _Clock:
    def __init__(self, seconds):
        self.deadline = time.perf_counter() + seconds

    def check(self):
        if time.perf_counter() > self.deadline:
            raise TimeoutError


def _post(priors, counts, k):
    return priors[k][0] + counts[k][0], priors[k][1] + counts[k][1]


def _step(counts, k, success):
    s, f = counts[k]
    return counts[:k] + (((s + 1, f) if success else (s, f + 1)),) + counts[k + 1:]


def _arm_value(priors, counts, k, h, epistemic, lam):
    """Negative G of pulling arm k now, then planning h-1 more steps (maximised)."""
    a, b = _post(priors, counts, k)
    m = a / (a + b)
    v = m / lam + (epistemic * _gain(a, b) if epistemic else 0.0)
    if h > 1:
        v += m * _best(priors, _step(counts, k, True), h - 1, epistemic, lam)
        v += (1 - m) * _best(priors, _step(counts, k, False), h - 1, epistemic, lam)
    return v


def _best(priors, counts, h, epistemic, lam):
    return max(_arm_value(priors, counts, k, h, epistemic, lam) for k in range(len(priors)))


def _plan(priors, counts, left, epistemic):
    """(arm, table of -G per arm) at these counts with `left` pulls remaining."""
    lam = _lam()
    h = min(HORIZON, left)
    table = [_arm_value(priors, counts, k, h, epistemic, lam) for k in range(len(priors))]
    best = max(table)
    return next(k for k, v in enumerate(table) if v >= best), table


def _expand(priors, horizon, policy, clock):
    """Expand policy(counts, left) -> arm over its reachable states; ({counts: arm}, expected total reward)."""
    table = {}
    memo = {}

    def go(counts, left):
        if left == 0:
            return 0.0
        if counts in memo:
            return memo[counts]
        clock.check()
        k = policy(counts, left)
        table[counts] = k
        a, b = _post(priors, counts, k)
        m = a / (a + b)
        v = m * (1.0 + go(_step(counts, k, True), left - 1)) + (1 - m) * go(_step(counts, k, False), left - 1)
        memo[counts] = v
        return v
    start = tuple((0, 0) for _ in priors)
    return table, go(start, horizon)


def solve(data, budget):
    priors, horizon = _model(data)
    clock = _Clock(max(0.05, float(budget.get("latency_s", 5.0))))
    total = sum(c for pair in priors for c in pair)

    def policy(counts, left):
        return _plan(priors, counts, left, 1.0)[0]
    try:
        start = tuple((0, 0) for _ in priors)
        root, table = _plan(priors, start, horizon, 1.0)
        tree, value = _expand(priors, horizon, policy, clock)
    except TimeoutError:
        return answer(None, {"reason": "planning exceeded the latency budget"}, status="UNKNOWN",
                      missing=["latency budget for receding-horizon planning over every reachable count state"])
    return answer({"policy": pack(tree), "expected_reward": value},
                  {"method": "receding-horizon expected-free-energy minimisation (reward preference + expected "
                             "information gain about the arm rates), expanded over every reachable count state",
                   "horizon": HORIZON, "lambda": _lam(), "preference_ratio": PREFERENCE_RATIO,
                   "root_neg_efe": table, "root_action": root, "expected_reward": value, "states": len(tree),
                   "prior_mass": total,
                   "scope": "exact expected reward under the declared Beta priors only; the priors are not checked "
                            "against the real arms"})


# =================================================================== deployable arms
def _arm_policy(data, chooser):
    priors, horizon = _model(data)
    table, value = _expand(priors, horizon, lambda counts, left: chooser(priors, counts, left), _Clock(300.0))
    return {"policy": pack(table), "expected_reward": value}


def baseline(data):
    """Greedy posterior mean."""
    def chooser(priors, counts, left):
        means = [a / (a + b) for a, b in (_post(priors, counts, k) for k in range(len(priors)))]
        best = max(means)
        return next(k for k, m in enumerate(means) if m >= best)
    return _arm_policy(data, chooser)


def knowledge_gradient(data):
    """Diagnostic arm (not selected by the rule): finite-horizon knowledge gradient (immediate mean + remaining pulls x one-step gain)."""
    def chooser(priors, counts, left):
        posts = [_post(priors, counts, k) for k in range(len(priors))]
        means = [a / (a + b) for a, b in posts]
        now = max(means)
        vals = []
        for k, (a, b) in enumerate(posts):
            other = max([means[j] for j in range(len(posts)) if j != k])
            m = means[k]
            gain = m * max((a + 1) / (a + b + 1), other) + (1 - m) * max(a / (a + b + 1), other) - now
            vals.append(m + (left - 1) * gain)
        best = max(vals)
        return next(k for k, v in enumerate(vals) if v >= best)
    return _arm_policy(data, chooser)


def bayes_lookahead2(data):
    """Competitor (selected by the rule) and the exact ablation: horizon-2 expected reward without the epistemic term."""
    return _arm_policy(data, lambda priors, counts, left: _plan(priors, counts, left, 0.0)[0])


# =================================================================== independent enumeration and truth
def _real(value):
    """A claimed number as a float, or None: a forged answer may hold anything, and an integer too large for a float
    makes ``math.isfinite`` and subtraction raise."""
    try:
        return finite(value)
    except (GenomeError, OverflowError):
        return None


def claimed_reward(output):
    """The expected reward a well-formed output claims, else None."""
    return _real(output["expected_reward"]) if (
        isinstance(output, dict) and set(output) == {"policy", "expected_reward"}) else None


ROW = re.compile(r"(?:0|[1-9][0-9]?)(?:\.(?:0|[1-9][0-9]?))*")       # counts stay below MAX_HORIZON: two digits


def unpack(data, policy):
    """{counts: arm} of a packed policy. GenomeError unless it is written exactly as ``pack`` writes one, so no two
    answers say the same thing in different characters."""
    priors, horizon = _model(data)
    arms, table = len(priors), {}
    if not isinstance(policy, dict):
        raise GenomeError("policy is not an object")
    for key, row in policy.items():
        head = [int(c) for c in key.split(".")] if isinstance(key, str) and ROW.fullmatch(key) else []
        if len(head) != 2 * (arms - 1) or not isinstance(row, str) or not row or row[-1] == "-":
            raise GenomeError(f"malformed row {key!r:.60}")
        before = tuple((head[2 * i], head[2 * i + 1]) for i in range(arms - 1))
        pulls = s = 0                                                    # of the last arm: s successes in `pulls`
        for char in row:
            if char != "-":
                if char not in "012"[:arms]:
                    raise GenomeError(f"row {key!r}: {char!r} is not an arm")
                if sum(head) + pulls >= horizon:
                    raise GenomeError(f"row {key!r} lies past the horizon")
                table[before + ((s, pulls - s),)] = int(char)
            pulls, s = (pulls, s + 1) if s < pulls else (pulls + 1, 0)
    return table


def _enumerate(data, policy):
    """(expected reward, problems, {counts: arm}) of a packed policy, recomputed from the priors."""
    priors, horizon = _model(data)
    try:
        parsed = unpack(data, policy)
    except GenomeError as exc:
        return 0.0, [str(exc)], {}
    seen, problems, cache = set(), [], {}

    def value(state, left):
        if left == 0:
            return 0.0
        if state in cache:
            return cache[state]
        seen.add(state)
        if state not in parsed:
            problems.append(f"no action at reachable state {_key(state)}")
            cache[state] = 0.0
            return 0.0
        k = parsed[state]
        a = priors[k][0] + state[k][0]
        b = priors[k][1] + state[k][1]
        up = tuple((s + 1, f) if i == k else (s, f) for i, (s, f) in enumerate(state))
        dn = tuple((s, f + 1) if i == k else (s, f) for i, (s, f) in enumerate(state))
        v = (a * (1.0 + value(up, left - 1)) + b * value(dn, left - 1)) / (a + b)
        cache[state] = v
        return v
    total = value(tuple((0, 0) for _ in priors), horizon)
    stray = set(parsed) - seen
    if stray:
        problems.append(f"{len(stray)} entries for states the policy never reaches")
    return total, problems, parsed


def optimal_reward(data):
    """Bayes-optimal expected total reward by backward induction over count states (independent recursion)."""
    priors, horizon = _model(data)
    memo = {}

    def v(state, left):
        if left == 0:
            return 0.0
        hit = memo.get(state)
        if hit is not None:
            return hit
        best = 0.0
        for k in range(len(priors)):
            a = priors[k][0] + state[k][0]
            b = priors[k][1] + state[k][1]
            up = tuple((s + 1, f) if i == k else (s, f) for i, (s, f) in enumerate(state))
            dn = tuple((s, f + 1) if i == k else (s, f) for i, (s, f) in enumerate(state))
            best = max(best, (a * (1.0 + v(up, left - 1)) + b * v(dn, left - 1)) / (a + b))
        memo[state] = best
        return best
    return v(tuple((0, 0) for _ in priors), horizon)


def _neg_efe_at(priors, counts, left, lam):
    """-G per arm at one count state, recomputed with a different digamma (central differences of lgamma) and
    explicit two-step sums; shares no helper with the solver."""
    def psi(x, eps=1e-5):
        return (lgamma(x + eps) - lgamma(x - eps)) / (2 * eps)

    def ent(a, b):
        return lgamma(a) + lgamma(b) - lgamma(a + b) - (a - 1) * psi(a) - (b - 1) * psi(b) + (a + b - 2) * psi(a + b)

    def one(post):
        out = []
        for a, b in post:
            m = a / (a + b)
            out.append(m / lam + ent(a, b) - m * ent(a + 1, b) - (1 - m) * ent(a, b + 1))
        return out
    posts = [(pa + s, pb + f) for (pa, pb), (s, f) in zip(priors, counts)]
    table = []
    for k, (a, b) in enumerate(posts):
        m = a / (a + b)
        value = one([posts[k]])[0]
        if min(HORIZON, left) > 1:
            win = posts[:k] + [(a + 1, b)] + posts[k + 1:]
            lose = posts[:k] + [(a, b + 1)] + posts[k + 1:]
            value += m * max(one(win)) + (1 - m) * max(one(lose))
        table.append(value)
    return table


def _root_neg_efe(data):
    priors, horizon = _model(data)
    lam = 1.0 / math.log(PREFERENCE_RATIO)
    return _neg_efe_at(priors, tuple((0, 0) for _ in priors), horizon, lam), lam


def _follows_rule(data, table):
    """True when the action at every state of a (legal, complete) policy {counts: arm} maximises the independently
    recomputed -G there, and follows the declared tie rule (lowest arm index). An exact tie in this independent
    arithmetic arises only from arms with identical posteriors, where the solver ties exactly too, so any lower-index
    arm with an exactly equal value refutes the action. Near ties that are not exact (within 1e-7 relative) may still
    resolve either way, because two digamma implementations cannot order them reliably. (1.0.1: CI's single-leaf
    corruption audit found 1.0.0 accepting a swapped action at exact ties; reward unchanged, tie rule broken.)"""
    priors, horizon = _model(data)
    lam = 1.0 / math.log(PREFERENCE_RATIO)
    for counts, arm in table.items():
        values = _neg_efe_at(priors, counts, horizon - sum(s + f for s, f in counts), lam)
        best = max(values)
        if values[arm] < best - 1e-7 * max(1.0, abs(best)):
            return False
        if any(values[j] == values[arm] for j in range(arm)):
            return False
    return True


def verify(data, output, certificate):
    claim = claimed_reward(output)
    if claim is None:
        return {"output_shape": False}
    checks = {}
    total, problems, policy = _enumerate(data, output["policy"])
    checks["policy_legal_and_complete"] = not problems
    checks["expected_reward_recomputed"] = not problems and abs(total - claim) <= CLAIM_RTOL * max(1.0, abs(total))
    cert = certificate if isinstance(certificate, dict) else {}
    copy = _real(cert.get("expected_reward"))
    checks["certificate_reward_matches"] = copy is not None and abs(copy - claim) <= CLAIM_RTOL * max(1.0, abs(claim))
    table, lam = _root_neg_efe(data)
    checks["declared_parameters"] = (cert.get("horizon") == HORIZON and cert.get("preference_ratio") == PREFERENCE_RATIO
                                     and type(cert.get("lambda")) is float and abs(cert["lambda"] - lam) <= 1e-12)
    claimed = cert.get("root_neg_efe")
    checks["root_efe_recomputed"] = (isinstance(claimed, list) and len(claimed) == len(table) and all(
        c is not None and abs(c - t) <= 1e-6 * max(1.0, abs(t)) for c, t in zip(map(_real, claimed), table)))
    priors, _ = _model(data)
    root = policy.get(tuple((0, 0) for _ in priors))
    best = max(table)
    checks["root_action_is_efe_argmin"] = (type(root) is int and root == cert.get("root_action")
                                           and 0 <= root < len(table) and table[root] >= best - 1e-6 * max(1.0, best))
    # Two different claims, kept apart: the checks above establish a legal policy with an exactly computed reward;
    # this one establishes that every reachable action follows the declared active-inference rule.
    checks["policy_follows_declared_rule_everywhere"] = not problems and _follows_rule(data, policy)
    return checks


# =================================================================== benchmark
def instance(seed):
    """Synthetic. Regime by seed mod 3: two arms with a long horizon (T 18-24) on seeds 0 and 1 mod 3, three arms
    (T 12-14) on 2 mod 3. Each arm's prior is Beta(a, b) with a, b drawn from {1, 1, 2, 3} (uniform, weakly or
    moderately informative). Truth: the Bayes-optimal expected total reward by exact backward induction."""
    r = random.Random(f"genome:{FAMILY}:{seed}")
    regime = REGIMES[seed % 3]
    arms = 3 if regime == "three_arm" else 2
    horizon = r.randint(12, 14) if arms == 3 else r.randint(18, 24)
    priors = [[float(r.choice((1, 1, 2, 3))), float(r.choice((1, 1, 2, 3)))] for _ in range(arms)]
    data = {"arm_priors": priors, "horizon": horizon}
    return data, {"optimal_reward": optimal_reward(data), "regime": regime}


def score(data, truth, output):
    if not isinstance(output, dict) or "policy" not in output:
        return {"quality": -1e6, "category": "abstain"}
    claim = _real(output.get("expected_reward"))
    try:
        total, problems, _ = _enumerate(data, output["policy"])
    except (GenomeError, TypeError, ValueError, KeyError, AttributeError):
        return {"quality": -2e6, "category": "wrong"}
    if problems or claim is None or abs(total - claim) > CLAIM_RTOL * max(1.0, abs(total)):
        return {"quality": -2e6, "category": "wrong"}
    return {"quality": -(truth["optimal_reward"] - total) / data["horizon"], "category": "correct"}


def subregion(data):
    return "three_arms" if len(data.get("arm_priors", ())) == 3 else "two_arms"


_DEV = "seeds 0-9 dev, held-out seeds fixed by the admission freeze"

OUTPUT_CONTRACT = {
    "policy": "object: one row per setting of every arm but the last, keyed 's0.f0' (three arms: 's0.f0.s1.f1'); its "
              "characters are the arm to pull at each count of the last arm, in the order (0,0) (0,1) (1,0) (0,2) (1,1) "
              "(2,0)..., '-' where the policy never arrives (``active_inference_learning.unpack`` reads it)",
    "expected_reward": "exact expected total successes under the declared priors"}

INTELLIGENCES = [
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="meta.active_inference.efe_bandit", version="1.1.0", family="meta_active_inference_learning",
            layer=5, operation="active_infer_explore", epistemic_class="strategic",
            subgeometry="repeated choice among options whose success rates are unknown and learned from each trial: "
                        "a finite-horizon Bernoulli bandit with a declared Beta prior per arm",
            source_provenance="Friston et al. (2015, 2017) active inference and expected free energy (risk + "
                              "epistemic value); Parr, Pezzulo and Friston (2022) Active Inference; Frazier, Powell "
                              "and Dayanik (2008) knowledge gradient; Gittins (1979) and Bellman (1957) for the "
                              "exact Bayes-optimal truth by backward induction",
            buildability="BUILDABLE_NOW",
            native_representation="arm_priors [K] of [alpha, beta]; horizon T",
            required_inputs=("arm_priors", "horizon"),
            output_contract=OUTPUT_CONTRACT,
            algorithm_or_runtime="receding-horizon (H = min(2, pulls left)) minimisation of expected free energy "
                                 "G = -(predictive success)/lam - expected information gain about the arm's rate, "
                                 "expanded over every reachable count state",
            parameters={"horizon": HORIZON, "preference_ratio": PREFERENCE_RATIO, "lambda": "1 / ln 100",
                        "tie_rule": "lowest arm index"},
            memory_model="stateless (plans from the declared priors and the observed counts on every call)",
            learning_rule="Bayesian conjugate update of each arm's Beta posterior from observed successes and "
                          "failures; the policy itself is not learned",
            composition_inputs=("a declared prior over success rates of competing methods, routes, vendors or offers",),
            composition_outputs=("a complete trial policy with its exact expected total successes",),
            evidence_type="decision_analysis",
            verification_method="independent enumeration of the policy table from the priors (own recursion and key "
                                "parser): completeness on reachable states, no stray entries, legal arms, expected "
                                "reward (claim 1: legal and exact); expected-free-energy table recomputed with a "
                                "different digamma at every reachable state and each action checked as its argmin "
                                "(claim 2: follows the declared rule everywhere)",
            confidence_semantics="the expected reward is exact under the declared priors; it says nothing about "
                                 "whether the priors describe the real options",
            resource_profile="O(reachable states x K^3) arithmetic; pure Python; refused above "
                             f"{MAX_STATES} count states",
            latency_profile="tens of milliseconds to about a second within the declared bounds",
            known_strengths=("values exploration that a horizon-2 expected-reward planner truncates away: on dev it "
                             "beat its exact ablation (no epistemic term) 9-1 and had the lowest mean regret of any arm",
                             "one objective decides exploitation and exploration with a declared, untuned precision",
                             "a complete, checkable policy table rather than one next action"),
            known_failure_modes=(
                "the knowledge gradient beat it on 6 of 10 dev instances head to head (its mean regret is higher): "
                "the epistemic term is not scaled by pulls remaining",
                "the preference precision converts reward to nats by fiat; a different ratio changes the policy",
                "horizon 2 is still myopic for very long horizons; the information bonus is a heuristic correction, "
                "not the Gittins index",
                "the declared priors are trusted; a wrong prior gives a confidently wrong policy",
                "Bernoulli rewards and stationary arms only"),
            counterindications=("non-stationary or adversarial arms", "rewards that are not success/failure",
                                "small problems where exact DP is affordable (DP is optimal)",
                                "a known model with no parameters left to learn (use bayes_lookahead2 or the "
                                "meta_active_inference evidence: the epistemic term there double-counts)"),
            abstention_conditions=("planning exceeds the latency budget (UNKNOWN, no partial policy)",
                                   f"inputs outside the declared bounds (refused: {MIN_ARMS}-{MAX_ARMS} arms, horizon "
                                   f"1-{MAX_HORIZON}, at most {MAX_STATES} count states)"),
            benchmark_suite="synthetic Beta-Bernoulli bandits, regimes by seed mod 3: two arms with T 18-24 (seeds "
                            "0 and 1 mod 3), three arms with T 12-14 (2 mod 3); priors Beta(a, b), a, b in {1, 1, 2, "
                            "3}; quality minus the regret to the exact Bayes-optimal reward over T; " + _DEV,
            baseline="greedy posterior mean",
            competitor="limited-lookahead Bayesian decision theory, horizon 2, pure expected reward (the exact "
                       "active-inference ablation without the epistemic term); selected over the finite-horizon "
                       "knowledge gradient by dev regret to the DP optimum",
            lineage=LINEAGE),
        solve=solve, verify=verify, instance=instance, score=score,
        baseline=baseline, competitor=bayes_lookahead2, subregion=subregion, tolerance=1e-9,
        notes={"competitor_selection": "rule declared before this genome's dev run (same rule as "
                                       "meta_active_inference): lowest mean dev regret among knowledge_gradient and "
                                       "bayes_lookahead2, measured on the competitors alone",
               "alternative_competitors": "knowledge_gradient is exported for diagnostics; never an input to the "
                                          "rule after selection",
               "dev_result": "seeds 0-9: regret/T baseline 0.00349, knowledge_gradient 0.00112, bayes_lookahead2 "
                             "0.00101, candidate 0.00061; candidate 10-0 vs baseline, 9-1 vs bayes_lookahead2, 4-6 vs "
                             "knowledge_gradient (diagnostic)",
               "truth": "exact Bayes-optimal expected reward (backward induction); a reference, not a deployable "
                        "arm at larger horizons",
               "relation": "complements meta_active_inference (known model, SUPERSEDED in v10); does not replace it"}),
]
