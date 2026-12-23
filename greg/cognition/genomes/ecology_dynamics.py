"""Layer 2 collective intelligence: ecology dynamics (niches, diversity, succession, extinction) among solver strategies.

The 2026-10-21 coverage record (``docs/collaboration/MIND-COVERAGE-2026-10-21.md``, item ``L2.ecological``: "Ecological
intelligence (diversity, niches, succession, extinction, rare-niche preservation)") found admission statuses acting
as niche and extinction labels, and no executor. ``collective_ecology_bidding`` (``ecology.py``) executes the bidding
facet: a fixed batch, a compute budget, a stationary competence table. It has no niches that come and go, no species
that arrive, decline or go extinct, and no diversity it must keep alive. This genome executes those facets.

Effect, not metaphor: "ecology" is translated as *a population of solver strategies whose shares in each task niche
grow or shrink with their measured fitness there; diversity is kept by immigration and by crowding (a species' gain
falls as its own share rises); a niche that opens is colonised from the regional pool; a species that keeps losing in
a niche goes extinct there and stops costing trials; a species that is fit elsewhere can re-colonise a niche where the
residents do worse; a new strategy invades from rare*. Nothing here simulates an organism. The decision problem is an
online, non-stationary contextual allocation: each round one task of a declared niche (context) arrives, one strategy
is run on it, and only that run's outcome is seen.

* ``collective_ecology_dynamics`` (``allocate_by_niche_ecology``). Per round t, task niche c:

  1. arrivals: a strategy whose declared arrival round is t invades every visited niche at share ``ED_INVADE``;
  2. colonisation: a niche seen for the first time is seeded with shares proportional to exp(``ED_ETA`` x fitness),
     mixed with immigration (succession: the niches of the task mix change and are colonised as they open);
  3. migration: a strategy extinct in c whose global fitness exceeds c's share-weighted mean fitness by
     ``ED_MIGRATE`` re-colonises c at share ``ED_MU`` (a source population rescuing a poor niche);
  4. the strategy that runs is drawn from c's shares (probability matching, seeded); its outcome is read;
  5. evidence: every (strategy, niche) count and every global count is discounted by ``ED_DELTA`` per round
     (calendar forgetting, so competence drift is tracked); the run's outcome is added;
  6. fitness in c: f = (S + ``ED_SHRINK`` x G) / (N + ``ED_SHRINK``), the niche record shrunk towards the strategy's
     global Beta mean G (niches share evidence through the regional pool); crowding subtracts ``ED_LAMBDA`` x share
     (negative frequency dependence, Lotka-Volterra intraspecific competition);
  7. selection: discrete replicator dynamics x_m <- x_m exp(``ED_ETA`` (f_m - sum_j x_j f_j)), normalised; then
     immigration x <- (1 - ``ED_MU``) x + ``ED_MU`` / alive (mutation keeps rare strategies sampled);
  8. extinction: a strategy whose share in c is below ``ED_EXTINCT`` with at least ``ED_MIN_EVIDENCE`` discounted
     trials there is removed from c (never the last one). Extinct in every visited niche is reported as global
     extinction; it can still return by migration once forgetting has made its global record uncertain.

Native geometry (declared in ``greg/cognition/worlds.py``; synthetic, a *simulated world*): 5-8 strategies, 6-10
niches, 300-500 rounds; each run of strategy m on a task of niche c succeeds independently with probability
p_t[m][c], hidden from every allocator. Four regimes by seed mod 4: succession (the task mix slides across the niches,
so niches open and close; strong specialists), invasion (a strong new strategy arrives a quarter to a half of the way
in), collapse (the incumbent best strategy's competence falls to 20-40% at an unannounced round) and stable with dead
strategies (half the pool is poor everywhere; a stationary world in which forgetting costs). A small warm-up history
covers the niches present at the start.

Replay environment: the request carries the task niche sequence and, per round, the outcome every strategy's run
would have had (common random numbers). An allocator may read round t's niche at round t and only the outcome of the
strategy it ran, after choosing. Non-anticipation of every arm is a unit-tested property (changing any later niche or
any unrevealed outcome never changes an earlier choice), not something the verifier can see.

Truth and score: quality = sum_t p_t[m_t][c_t] / sum_t max_{m arrived} p_t[m][c_t] (expected successes of the arm's
choices over the clairvoyant per-round optimum), in [0, 1]. The realised successes on the tape are verified, not
scored.

Arms (declared before any development run, with their parameters):
* baseline: fixed portfolio. Each niche gets, for good, the strategy with the best Laplace-smoothed warm-up rate there
  (the pooled warm-up rate for a niche without warm-up); a strategy that arrives later is never used. No learning.
* competitor: the strongest standard non-stationary bandit, one independent bandit per niche, warm-up history counted
  as earlier plays and an arriving strategy an unplayed arm. Pre-registered rule: discounted UCB (Garivier and
  Moulines 2011; gamma = 1 - 1/(4 sqrt(T)), padding 2 B sqrt(xi log n / N), xi = 0.6, B = 1), sliding-window UCB (same
  paper; window 4 sqrt(T log T), xi = 0.6) and discounted Thompson sampling (Raj and Kalyani 2017; gamma as above)
  were measured on development seeds 0-9 and the strongest by mean quality is the competitor, chosen before the
  candidate's development result was compared: sliding-window UCB (``notes`` records the three means).

Verification (independent of every solver code path): the choices are re-parsed (one per round, an arrived strategy);
the realised successes are recomputed from the tape; the extinction log is replayed against the choices (a strategy
is never chosen in a niche between its extinction there and a later migration or invasion into it); the final shares
of every visited niche are a distribution, zero exactly on the strategies the logs leave extinct there; and a second
implementation of the declared mechanism, written apart from the solver, replays the request from its seed and must
reproduce every choice and the three logs (same algorithm, separate code: it refutes a choice the mechanism did not
draw, even one the tape scores the same, but not an error in the declared mechanism itself).

Disclosure (directive requirement 4): the constants, the regimes, the generator, the baseline and the competitor
selection rule above were written before any development run. Changes made after seeing development results are
recorded in ``notes["disclosures"]``.

Everything is read-only computation: no files, network, subprocesses or environment access; no output creates
authority. Development seeds 0-9 only.
"""
from __future__ import annotations

import math
import random

from .contract import Executable, GenomeError, IntelligenceGenome, answer, bounded_int

LINEAGE = ("INTENT-20261007-POLYINTELLIGENCE-MIND-CONTINUATION", "INTENT-20261007-VERIFIED-POLYINTELLIGENCE-LIFT",
           "INTENT-20261021-MIND-MAXIMUM-CONTINUATION section 4 (restore the full five-layer scope)",
           "docs/collaboration/MIND-COVERAGE-2026-10-21.md item L2.ecological (diversity, niches, succession, "
           "extinction: no executor beyond ecology bidding)",
           "v11 coverage-gap wave, lane B (uniimente-kernel issue #96 claim 7743142928)")

ED_ETA = 8.0             # replicator selection strength per niche visit
ED_MU = 0.02             # immigration (mutation) mass spread over a niche's living strategies per visit
ED_LAMBDA = 0.05         # crowding: fitness falls by ED_LAMBDA x own share (negative frequency dependence)
ED_DELTA = 0.98          # calendar discount of all evidence per round (memory about 50 rounds)
ED_SHRINK = 2.0          # pseudo-trials pulling a niche estimate towards the strategy's global Beta mean
ED_EXTINCT = 0.01        # share below which a strategy with enough evidence goes extinct in a niche
ED_MIN_EVIDENCE = 5.0    # discounted trials in the niche required before extinction
ED_MIGRATE = 0.05        # global fitness margin over a niche's mean fitness that lets an extinct strategy re-colonise
ED_INVADE = 0.1          # share an arriving strategy takes in every visited niche
ED_MAX_STRATEGIES, ED_MAX_NICHES, ED_MAX_ROUNDS = 16, 32, 5000
ED_MAX_TRIALS = 10_000
ED_MAX_WORK = 400_000    # rounds x strategies x niches: above it the allocator reports UNKNOWN
ED_REGIMES = ("succession", "invasion", "collapse", "stable_with_dead")
DUCB_XI, SWUCB_XI = 0.6, 0.6
_DEV = "seeds 0-9 dev, held-out seeds fixed by the admission freeze"


# ------------------------------------------------------------------ input
def _input(data):
    """Validated request: K strategies (arrival rounds), C niches, niche sequence [T], warm-up counts s/n [K][C],
    outcome tape [T] strings of K characters, rng seed."""
    if not isinstance(data, dict):
        raise GenomeError("data must be a JSON object")
    strategies = data.get("strategies")
    if not isinstance(strategies, list) or not 1 <= len(strategies) <= ED_MAX_STRATEGIES:
        raise GenomeError(f"strategies: 1-{ED_MAX_STRATEGIES} objects {{name, arrives}}")
    n_ctx = bounded_int(data.get("niches"), low=1, high=ED_MAX_NICHES, name="niches")
    seq = data.get("task_contexts")
    if not isinstance(seq, list) or not 1 <= len(seq) <= ED_MAX_ROUNDS:
        raise GenomeError(f"task_contexts: 1-{ED_MAX_ROUNDS} niche indices in arrival order")
    ctx = [bounded_int(c, low=0, high=n_ctx - 1, name="task context") for c in seq]
    t_max = len(ctx)
    arrives = []
    for s in strategies:
        if not isinstance(s, dict) or set(s) != {"name", "arrives"} or not isinstance(s["name"], str):
            raise GenomeError("each strategy is {name, arrives}")
        arrives.append(bounded_int(s["arrives"], low=0, high=t_max - 1, name="strategy arrival round"))
    if 0 not in arrives:
        raise GenomeError("at least one strategy must be present from round 0")
    k = len(arrives)
    hs = [[0] * n_ctx for _ in range(k)]
    hn = [[0] * n_ctx for _ in range(k)]
    history, seen = data.get("warmup_history"), set()
    if not isinstance(history, list) or len(history) > k * n_ctx:
        raise GenomeError("warmup_history: a list of [strategy, niche, successes, trials], one per cell")
    for row in history:
        if not isinstance(row, list) or len(row) != 4:
            raise GenomeError("warmup_history rows are [strategy, niche, successes, trials]")
        m = bounded_int(row[0], low=0, high=k - 1, name="history strategy")
        c = bounded_int(row[1], low=0, high=n_ctx - 1, name="history niche")
        n = bounded_int(row[3], low=0, high=ED_MAX_TRIALS, name="history trials")
        s = bounded_int(row[2], low=0, high=n, name="history successes")
        if (m, c) in seen:
            raise GenomeError("warmup_history repeats a (strategy, niche) cell")
        if n and arrives[m] > 0:
            raise GenomeError("warm-up history for a strategy that has not arrived")
        seen.add((m, c))
        hs[m][c], hn[m][c] = s, n
    tape = data.get("outcome_tape")
    if not isinstance(tape, list) or len(tape) != t_max:
        raise GenomeError("outcome_tape: one string per round")
    for row in tape:
        if not isinstance(row, str) or len(row) != k or set(row) - {"0", "1"}:
            raise GenomeError("each outcome_tape row holds one 0/1 character per strategy")
    seed = bounded_int(data.get("rng_seed"), low=0, high=2 ** 31 - 1, name="rng_seed")
    return arrives, n_ctx, ctx, hs, hn, tape, seed


def _finish(tape, choices):
    hits = sum(1 for t, m in enumerate(choices) if tape[t][m] == "1")
    return {"choices": choices, "realised_successes": hits}


# ------------------------------------------------------------------ candidate: niche ecology
def ecology_dynamics_solve(data, budget=None):
    arrives, n_ctx, ctx, hs, hn, tape, seed = _input(data)
    k, t_max = len(arrives), len(ctx)
    if t_max * k * n_ctx > ED_MAX_WORK:
        return answer(None, {}, status="UNKNOWN",
                      missing=[f"work rounds x strategies x niches above {ED_MAX_WORK}"])
    if k == 1:
        return answer(None, {}, status="ABSTAIN", missing=["one strategy: there is no allocation to make"])
    rng = random.Random(seed)
    s = [[float(v) for v in row] for row in hs]               # discounted successes per (strategy, niche)
    n = [[float(v) for v in row] for row in hn]               # discounted trials per (strategy, niche)
    sg = [float(sum(row)) for row in hs]                      # discounted global successes per strategy
    ng = [float(sum(row)) for row in hn]
    shares = {}                                               # niche -> [K] shares (0 for absent/extinct)
    alive = {}                                                # niche -> set of strategies living there
    arrived = {m for m in range(k) if arrives[m] == 0}
    extinctions, migrations, invasions, choices = [], [], [], []

    def glob(m):
        return (sg[m] + 1.0) / (ng[m] + 2.0)

    def fit(c, m):
        return (s[m][c] + ED_SHRINK * glob(m)) / (n[m][c] + ED_SHRINK)

    def immigrate(c):
        living = alive[c]
        x = shares[c]
        for m in range(k):
            x[m] = (1.0 - ED_MU) * x[m] + (ED_MU / len(living) if m in living else 0.0)

    for t in range(t_max):
        for m in range(k):                                    # 1. invasion from rare
            if arrives[m] == t and t > 0:
                arrived.add(m)
                invasions.append([t, m])
                for c in shares:
                    x = shares[c]
                    for j in range(k):
                        x[j] *= 1.0 - ED_INVADE
                    x[m] = ED_INVADE
                    alive[c].add(m)
        c = ctx[t]
        if c not in shares:                                   # 2. colonisation of a newly opened niche
            living = sorted(arrived)
            top = max(fit(c, m) for m in living)
            weight = {m: math.exp(ED_ETA * (fit(c, m) - top)) for m in living}
            total = sum(weight.values())
            shares[c] = [weight.get(m, 0.0) / total for m in range(k)]
            alive[c] = set(living)
            immigrate(c)
        x = shares[c]
        mean_fit = sum(x[m] * fit(c, m) for m in sorted(alive[c]))
        for m in sorted(arrived - alive[c]):                  # 3. migration from the regional pool
            if glob(m) > mean_fit + ED_MIGRATE:
                alive[c].add(m)
                for j in range(k):
                    x[j] *= 1.0 - ED_MU
                x[m] = ED_MU
                migrations.append([t, c, m])
        u, acc, pick = rng.random(), 0.0, None                # 4. probability matching on the niche's shares
        living = sorted(alive[c])
        for m in living:
            acc += x[m]
            if u < acc:
                pick = m
                break
        if pick is None:
            pick = living[-1]
        choices.append(pick)
        y = 1.0 if tape[t][pick] == "1" else 0.0
        for m in range(k):                                    # 5. calendar forgetting, then the new outcome
            sg[m] *= ED_DELTA
            ng[m] *= ED_DELTA
            for j in range(n_ctx):
                s[m][j] *= ED_DELTA
                n[m][j] *= ED_DELTA
        s[pick][c] += y
        n[pick][c] += 1.0
        sg[pick] += y
        ng[pick] += 1.0
        eff = {m: fit(c, m) - ED_LAMBDA * x[m] for m in living}     # 6. fitness with crowding
        avg = sum(x[m] * eff[m] for m in living)
        top = max(eff[m] - avg for m in living)
        for m in living:                                      # 7. replicator selection, then immigration
            x[m] *= math.exp(ED_ETA * (eff[m] - avg - top))
        total = sum(x[m] for m in living)
        for m in living:
            x[m] /= total
        immigrate(c)
        for m in living:                                      # 8. extinction in the niche (never the last)
            if len(alive[c]) > 1 and x[m] < ED_EXTINCT and n[m][c] >= ED_MIN_EVIDENCE:
                alive[c].discard(m)
                extinctions.append([t, c, m])
                gone = x[m]
                x[m] = 0.0
                for j in alive[c]:
                    x[j] /= 1.0 - gone
    globally_extinct = sorted(m for m in arrived if all(m not in alive[c] for c in alive))
    diversity = {}
    for c in sorted(shares):
        h = -sum(v * math.log(v) for v in shares[c] if v > 0)
        diversity[str(c)] = round(math.exp(h), 9)
    certificate = {"mechanism": "per-niche replicator dynamics on shrunk, discounted fitness with crowding; "
                                "immigration, colonisation, migration, invasion and extinction; probability "
                                "matching on niche shares",
                   "final_shares": {str(c): [round(v, 12) for v in shares[c]] for c in sorted(shares)},
                   "extinctions": extinctions, "migrations": migrations, "invasions": invasions,
                   "globally_extinct": globally_extinct, "effective_diversity": diversity,
                   "parameters": {"eta": ED_ETA, "mu": ED_MU, "lambda": ED_LAMBDA, "delta": ED_DELTA,
                                  "shrink": ED_SHRINK, "extinct_below": ED_EXTINCT,
                                  "min_evidence": ED_MIN_EVIDENCE, "migrate_margin": ED_MIGRATE,
                                  "invade_share": ED_INVADE}}
    return answer(_finish(tape, choices), certificate)


# ------------------------------------------------------------------ baseline and competitors
def fixed_portfolio(data):
    """Fixed portfolio: each niche's best Laplace warm-up rate (pooled for a niche without warm-up); never updated."""
    arrives, n_ctx, ctx, hs, hn, tape, _ = _input(data)
    k = len(arrives)
    present = [m for m in range(k) if arrives[m] == 0]
    pooled = max(present, key=lambda m: ((sum(hs[m]) + 1) / (sum(hn[m]) + 2), -m))
    pick = []
    for c in range(n_ctx):
        if any(hn[m][c] for m in present):
            pick.append(max(present, key=lambda m: ((hs[m][c] + 1) / (hn[m][c] + 2), -m)))
        else:
            pick.append(pooled)
    return _finish(tape, [pick[c] for c in ctx])


def _ucb_like(data, kind):
    """One independent non-stationary bandit per niche, warm-up as earlier plays; kind: ducb, swucb or dts."""
    arrives, n_ctx, ctx, hs, hn, tape, seed = _input(data)
    k, t_max = len(arrives), len(ctx)
    gamma = 1.0 - 1.0 / (4.0 * math.sqrt(t_max))
    window = max(1, int(4.0 * math.sqrt(t_max * math.log(max(t_max, 2)))))
    rng = random.Random(seed)
    s = [[float(hs[m][c]) for m in range(k)] for c in range(n_ctx)]
    n = [[float(hn[m][c]) for m in range(k)] for c in range(n_ctx)]
    plays = [[] for _ in range(n_ctx)]                        # swucb: per niche [(m, y)] in order
    for c in range(n_ctx):
        for m in range(k):
            for i in range(hn[m][c]):
                plays[c].append((m, 1.0 if i < hs[m][c] else 0.0))
    choices = []
    for t in range(t_max):
        c = ctx[t]
        live = [m for m in range(k) if arrives[m] <= t]
        if kind == "swucb":
            recent = plays[c][-window:]
            cnt = {m: 0 for m in live}
            suc = {m: 0.0 for m in live}
            for m, y in recent:
                if m in cnt:
                    cnt[m] += 1
                    suc[m] += y
            fresh = [m for m in live if cnt[m] == 0]
            if fresh:
                pick = fresh[0]
            else:
                total = min(len(plays[c]), window)
                pick = max(live, key=lambda m: (suc[m] / cnt[m] + math.sqrt(SWUCB_XI * math.log(total) / cnt[m]),
                                                -m))
        elif kind == "ducb":
            fresh = [m for m in live if n[c][m] <= 0.0]
            if fresh:
                pick = fresh[0]
            else:
                total = sum(n[c][m] for m in live)
                pick = max(live, key=lambda m: (s[c][m] / n[c][m]
                                                + 2.0 * math.sqrt(DUCB_XI * math.log(max(total, 1.0)) / n[c][m]),
                                                -m))
        else:                                                 # dts: discounted Beta posteriors, one draw each
            draws = {m: rng.betavariate(s[c][m] + 1.0, n[c][m] - s[c][m] + 1.0) for m in live}
            pick = max(live, key=lambda m: (draws[m], -m))
        y = 1.0 if tape[t][pick] == "1" else 0.0
        choices.append(pick)
        if kind == "swucb":
            plays[c].append((pick, y))
        else:
            for m in range(k):
                s[c][m] *= gamma
                n[c][m] *= gamma
            s[c][pick] += y
            n[c][pick] += 1.0
    return _finish(tape, choices)


def discounted_ucb(data):
    return _ucb_like(data, "ducb")


def sliding_window_ucb(data):
    return _ucb_like(data, "swucb")


def discounted_thompson(data):
    return _ucb_like(data, "dts")


# ------------------------------------------------------------------ independent verifier
def ecology_dynamics_verify(data, output, certificate):
    """Re-parse the choices, replay outcomes from the tape and the extinction log against the choices; check the final
    shares. Never calls solver code."""
    checks = {"well_formed": False, "choices_available": False, "successes_recomputed": False,
              "extinction_log_respected": False, "final_shares_consistent": False, "choices_replayed": False}
    try:
        strategies, seq, tape = data["strategies"], data["task_contexts"], data["outcome_tape"]
        arrive = [int(x["arrives"]) for x in strategies]
    except (KeyError, TypeError, ValueError):
        return checks
    k, rounds = len(arrive), len(seq)
    if not isinstance(output, dict) or set(output) != {"choices", "realised_successes"}:
        return checks
    picks = output["choices"]
    if not isinstance(picks, list) or len(picks) != rounds or not all(type(m) is int for m in picks):
        return checks
    checks["well_formed"] = True
    checks["choices_available"] = all(0 <= picks[t] < k and arrive[picks[t]] <= t for t in range(rounds))
    if not checks["choices_available"]:
        return checks
    won = 0
    for t in range(rounds):
        if tape[t][picks[t]] == "1":
            won += 1
    checks["successes_recomputed"] = type(output["realised_successes"]) is int and output["realised_successes"] == won
    cert = certificate if isinstance(certificate, dict) else {}
    ext, mig, inv, final = (cert.get("extinctions"), cert.get("migrations"), cert.get("invasions"),
                            cert.get("final_shares"))
    triple = (isinstance(ext, list) and isinstance(mig, list)
              and all(isinstance(e, list) and len(e) == 3 and all(type(v) is int for v in e) for e in ext + mig))
    if not triple or not isinstance(inv, list) or not all(
            isinstance(e, list) and len(e) == 2 and all(type(v) is int for v in e) for e in inv):
        return checks
    # a strategy is barred from a niche from its extinction there until a migration brings it back; migrations
    # precede the round's choice, extinctions follow the round's update, and both happen in that round's niche
    events = {}
    for r, c, m in mig:
        events.setdefault(r, []).append(("in", c, m))
    for r, c, m in ext:
        events.setdefault(r, []).append(("out", c, m))
    ok = all(0 <= m < k and arrive[m] == r and r > 0 for r, m in inv)
    barred = set()
    for t in range(rounds):
        for kind, c, m in events.get(t, []):
            if kind == "in":
                ok &= (c, m) in barred and c == seq[t]
                barred.discard((c, m))
        if (seq[t], picks[t]) in barred:
            ok = False
        for kind, c, m in events.get(t, []):
            if kind == "out":
                ok &= (c, m) not in barred and c == seq[t] and 0 <= m < k
                barred.add((c, m))
    ok &= all(0 <= r < rounds for r, _, _ in ext + mig)
    checks["extinction_log_respected"] = ok
    visited = {str(c) for c in set(seq)}
    if isinstance(final, dict) and set(final) == visited:
        good = True
        for key, row in final.items():
            if (not isinstance(row, list) or len(row) != k
                    or not all(type(v) in (int, float) and math.isfinite(v) and v >= 0 for v in row)
                    or abs(sum(row) - 1.0) > 1e-6):
                good = False
                continue
            # every strategy has arrived by the last round: it lives in the niche (positive share, at least the
            # immigration floor's trace) exactly when the logs do not leave it extinct there
            good &= all(((int(key), j) in barred) == (row[j] == 0) for j in range(k))
        checks["final_shares_consistent"] = good
    replay = _replay(data)
    checks["choices_replayed"] = replay is not None and replay == (picks, ext, mig, inv)
    return checks


def _replay(data):
    """A second implementation of the declared mechanism (module docstring, steps 1-8), written apart from
    ``ecology_dynamics_solve``: it re-derives, from the request and its seed alone, every round's choice and the
    extinction, migration and invasion logs. A choice that differs from the declared mechanism's draw is refuted even
    when the tape scores it the same. Same algorithm, separate code: an error in the declared mechanism itself is not
    caught. None when the request cannot be replayed."""
    try:
        arrive = [int(x["arrives"]) for x in data["strategies"]]
        seq = [int(c) for c in data["task_contexts"]]
        tape, n_ctx, seed = data["outcome_tape"], int(data["niches"]), int(data["rng_seed"])
        k = len(arrive)
        if len(seq) * k * n_ctx > ED_MAX_WORK:
            return None
        succ = {(m, c): 0.0 for m in range(k) for c in range(n_ctx)}
        tri = dict(succ)
        for m, c, sv, nv in data["warmup_history"]:
            succ[(int(m), int(c))], tri[(int(m), int(c))] = float(sv), float(nv)
    except (KeyError, TypeError, ValueError):
        return None
    gs = [sum(succ[(m, c)] for c in range(n_ctx)) for m in range(k)]
    gn = [sum(tri[(m, c)] for c in range(n_ctx)) for m in range(k)]
    draw = random.Random(seed).random
    pop, home = {}, {}                       # niche -> share list; niche -> sorted list of living strategies
    present = [m for m in range(k) if arrive[m] == 0]
    picks, ext, mig, inv = [], [], [], []

    def regional(m):
        return (gs[m] + 1.0) / (gn[m] + 2.0)

    def fitness(m, c):
        return (succ[(m, c)] + ED_SHRINK * regional(m)) / (tri[(m, c)] + ED_SHRINK)

    def seed_floor(c):
        row, live = pop[c], home[c]
        for m in range(k):
            row[m] = (1.0 - ED_MU) * row[m] + (ED_MU / len(live) if m in live else 0.0)

    for t, c in enumerate(seq):
        for m in range(k):
            if t > 0 and arrive[m] == t:
                present.append(m)
                inv.append([t, m])
                for niche, row in pop.items():
                    pop[niche] = [v * (1.0 - ED_INVADE) for v in row]
                    pop[niche][m] = ED_INVADE
                    home[niche] = sorted(set(home[niche]) | {m})
        if c not in pop:
            live = sorted(present)
            best = max(fitness(m, c) for m in live)
            w = [math.exp(ED_ETA * (fitness(m, c) - best)) for m in live]
            z = sum(w)
            pop[c] = [0.0] * k
            for m, wm in zip(live, w):
                pop[c][m] = wm / z
            home[c] = live
            seed_floor(c)
        row = pop[c]
        avg_fit = sum(row[m] * fitness(m, c) for m in home[c])
        for m in sorted(set(present) - set(home[c])):
            if regional(m) > avg_fit + ED_MIGRATE:
                home[c] = sorted(set(home[c]) | {m})
                for j in range(k):
                    row[j] *= 1.0 - ED_MU
                row[m] = ED_MU
                mig.append([t, c, m])
        live = list(home[c])
        u, cum, chosen = draw(), 0.0, live[-1]
        for m in live:
            cum += row[m]
            if u < cum:
                chosen = m
                break
        picks.append(chosen)
        hit = 1.0 if tape[t][chosen] == "1" else 0.0
        for m in range(k):
            gs[m] *= ED_DELTA
            gn[m] *= ED_DELTA
        for key in succ:
            succ[key] *= ED_DELTA
            tri[key] *= ED_DELTA
        succ[(chosen, c)] += hit
        tri[(chosen, c)] += 1.0
        gs[chosen] += hit
        gn[chosen] += 1.0
        crowded = [fitness(m, c) - ED_LAMBDA * row[m] for m in live]
        mean = sum(row[m] * e for m, e in zip(live, crowded))
        lead = max(e - mean for e in crowded)
        for m, e in zip(live, crowded):
            row[m] *= math.exp(ED_ETA * (e - mean - lead))
        z = sum(row[m] for m in live)
        for m in live:
            row[m] /= z
        seed_floor(c)
        for m in live:
            if len(home[c]) > 1 and row[m] < ED_EXTINCT and tri[(m, c)] >= ED_MIN_EVIDENCE:
                home[c] = [j for j in home[c] if j != m]
                ext.append([t, c, m])
                lost, row[m] = row[m], 0.0
                for j in home[c]:
                    row[j] /= 1.0 - lost
    return picks, ext, mig, inv


# ------------------------------------------------------------------ simulated world and score
def _logistic(v):
    return 1.0 / (1.0 + math.exp(-v))


def ecology_dynamics_instance(seed):
    """A seeded simulated world (module docstring). Truth: the competence tables before and after any change, the
    change round, the regime and the clairvoyant oracle."""
    r = random.Random(f"genome:collective_ecology_dynamics:{seed}")
    regime = ED_REGIMES[seed % 4]
    k, n_ctx, t_max = r.randint(5, 8), r.randint(6, 10), r.randint(300, 500)
    spread = 1.5 if regime == "succession" else 1.0
    a = [r.gauss(-0.5, 1.0) for _ in range(k)]
    b = [r.gauss(0.0, 0.7) for _ in range(n_ctx)]
    p = [[_logistic(a[m] + b[c] + spread * r.gauss(0.0, 1.0)) for c in range(n_ctx)] for m in range(k)]
    arrives, change, after = [0] * k, None, None
    if regime == "stable_with_dead":
        for m in r.sample(range(k), k // 2):
            p[m] = [r.uniform(0.02, 0.08) for _ in range(n_ctx)]
    elif regime == "invasion":
        new = r.randrange(k)
        lead = max(a[m] for m in range(k) if m != new) + 0.8
        p[new] = [_logistic(lead + b[c] + 0.5 * r.gauss(0.0, 1.0)) for c in range(n_ctx)]
        arrives[new] = r.randint(t_max // 4, t_max // 2)
    p = [[min(0.95, max(0.02, v)) for v in row] for row in p]
    if regime == "succession":
        width = 1.2
        ctx = []
        for t in range(t_max):
            centre = (n_ctx - 1) * t / (t_max - 1)
            w = [math.exp(-((c - centre) ** 2) / (2 * width * width)) for c in range(n_ctx)]
            ctx.append(r.choices(range(n_ctx), weights=w)[0])
    else:
        mix = [r.gammavariate(1.0, 1.0) for _ in range(n_ctx)]
        ctx = [r.choices(range(n_ctx), weights=mix)[0] for _ in range(t_max)]
    if regime == "collapse":
        change = r.randint(int(0.3 * t_max), int(0.6 * t_max))
        best = max(range(k), key=lambda m: sum(p[m][c] for c in ctx[:change]))
        cut = r.uniform(0.2, 0.4)
        after = [row[:] for row in p]
        after[best] = [max(0.02, v * cut) for v in p[best]]
    start = set(ctx[:max(1, t_max // 5)])
    history = []
    for m in range(k):
        if arrives[m]:
            continue
        for c in sorted(start):
            trials = r.randint(0, 3)
            history.append([m, c, sum(r.random() < p[m][c] for _ in range(trials)), trials])

    def prob(t, m, c):
        return (after if change is not None and t >= change else p)[m][c]
    tape = ["".join("1" if r.random() < prob(t, m, ctx[t]) else "0" for m in range(k)) for t in range(t_max)]
    oracle = sum(max(prob(t, m, ctx[t]) for m in range(k) if arrives[m] <= t) for t in range(t_max))
    data = {"strategies": [{"name": f"strategy_{m}", "arrives": arrives[m]} for m in range(k)], "niches": n_ctx,
            "task_contexts": ctx, "warmup_history": history, "outcome_tape": tape,
            "rng_seed": r.randrange(2 ** 31)}
    return data, {"p": p, "p_after": after, "change_round": change, "regime": regime, "oracle_value": oracle}


def expected_successes(truth, ctx, choices):
    total = 0.0
    for t, m in enumerate(choices):
        table = truth["p_after"] if truth["change_round"] is not None and t >= truth["change_round"] else truth["p"]
        total += table[m][ctx[t]]
    return total


def ecology_dynamics_score(data, truth, output):
    if output is None:
        return {"quality": 0.0, "category": "abstain"}
    arrive = [s["arrives"] for s in data["strategies"]]
    choices = output.get("choices") if isinstance(output, dict) else None
    if (not isinstance(choices, list) or len(choices) != len(data["task_contexts"])
            or not all(type(m) is int and 0 <= m < len(arrive) and arrive[m] <= t for t, m in enumerate(choices))):
        return {"quality": -1.0, "category": "wrong"}
    ev = expected_successes(truth, data["task_contexts"], choices)
    return {"quality": ev / truth["oracle_value"], "category": "correct"}


def ecology_dynamics_subregion(data):
    """From the data alone: does a strategy arrive mid-stream, and does the task mix drift (total variation between
    the niche frequencies of the first and last thirds above 0.5)?"""
    seq, n_ctx = data["task_contexts"], data["niches"]
    third = max(1, len(seq) // 3)
    head = [seq[:third].count(c) / third for c in range(n_ctx)]
    tail = [seq[-third:].count(c) / third for c in range(n_ctx)]
    drift = 0.5 * sum(abs(x - y) for x, y in zip(head, tail)) > 0.5
    arrivals = any(s["arrives"] > 0 for s in data["strategies"])
    return f"{'arrivals' if arrivals else 'fixed_pool'}/{'drifting_mix' if drift else 'stable_mix'}"


INTELLIGENCES = [
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="collective.ecology_dynamics", version="1.0.0", family="collective_ecology_dynamics",
            layer=2, operation="allocate_by_niche_ecology", epistemic_class="strategic",
            subgeometry="online allocation of one run per task among solver strategies whose per-niche competence is "
                        "unknown and drifts, while the task mix drifts (niches open and close) and strategies arrive "
                        "or collapse; bandit feedback (only the run strategy's outcome is seen)",
            source_provenance="ecological intelligence (directive L2.ecological); discrete replicator dynamics "
                              "(Taylor and Jonker 1978; Hofbauer and Sigmund 1998) with mutation as in Fixed Share / "
                              "Exp3.S (Herbster and Warmuth 1998; Auer et al. 2002); Lotka-Volterra intraspecific "
                              "crowding; hierarchical shrinkage across niches; discounted estimates for non-stationary "
                              "bandits (Garivier and Moulines 2011); Li et al. (2011) replay evaluation",
            buildability="BUILDABLE_NOW",
            native_representation="strategies [K] {name, arrives}, niches C, task_contexts [T] in arrival order, "
                                  "warmup_history [[strategy, niche, successes, trials]], outcome_tape [T] strings of "
                                  "K 0/1 characters, rng_seed",
            required_inputs=("strategies", "task_contexts", "outcome_tape"),
            output_contract={"choices": "[T] the strategy run on each task",
                             "realised_successes": "successes of those runs on the replayed tape"},
            algorithm_or_runtime="per round: invasion -> colonisation of a new niche -> migration -> probability "
                                 "matching on niche shares -> discounted evidence -> shrunk fitness with crowding -> "
                                 "replicator step -> immigration -> extinction",
            parameters={"eta": ED_ETA, "mu": ED_MU, "lambda": ED_LAMBDA, "delta": ED_DELTA, "shrink": ED_SHRINK,
                        "extinct_below": ED_EXTINCT, "min_evidence": ED_MIN_EVIDENCE, "migrate_margin": ED_MIGRATE,
                        "invade_share": ED_INVADE, "max_work": ED_MAX_WORK},
            memory_model="stateless across calls; within a call, discounted counts per (strategy, niche) and per "
                         "strategy, niche shares and the living set of each niche",
            learning_rule="online: discounted Beta evidence from every observed run; shares by replicator dynamics on "
                          "shrunk fitness; extinction and migration from shares and evidence",
            composition_inputs=("solver strategies with arrival rounds", "a stream of tasks labelled by niche"),
            composition_outputs=("per-task strategy choices", "per-niche shares, extinctions and migrations"),
            evidence_type="collective_trace",
            verification_method="independent replay of the choices' availability, the realised successes and the "
                                "extinction/migration/invasion log against the choices; final shares checked as "
                                "distributions that hold nothing for extinct strategies",
            confidence_semantics="no probability is asserted; shares are allocation weights, and quality is "
                                 "measured against the clairvoyant per-round optimum of the declared world",
            resource_profile="O(T x K x C) arithmetic for forgetting plus O(T x K) per niche update; pure Python",
            latency_profile="tens of milliseconds at native size",
            known_strengths=("a newly opened niche starts from the regional pool's fitness, not from nothing",
                             "extinction stops spending trials on strategies that keep losing in a niche",
                             "immigration and crowding keep runner-up strategies sampled, so a collapse of the "
                             "incumbent is noticed",
                             "an arriving strategy invades every niche at a declared share"),
            known_failure_modes=(
                "extinction is irreversible until forgetting makes the extinct strategy's global record uncertain "
                "or another niche shows it fit: a strategy that becomes best only in a niche where it is extinct is "
                "found late",
                "probability matching on shares keeps a cost of at least the immigration rate per round in a "
                "stationary world",
                "with two living strategies in a niche the immigration floor ED_MU / 2 equals the extinction "
                "threshold, so a pair never goes extinct; and a loser sampled at the floor rarely gathers the "
                "discounted evidence extinction needs, so extinction mostly happens early in a niche's life",
                "shrinkage to global fitness misleads where a strategy's niche competences are anti-correlated",
                "the per-round calendar discount forgets rare niches' evidence quickly",
                "measured only on a simulated world of independent Bernoulli runs; real solver competence is not "
                "Bernoulli and runs on one task may be correlated"),
            counterindications=("one strategy (nothing to allocate)",
                                "competence known in advance (use the clairvoyant choice)",
                                "several runs per task or a compute budget (use collective_ecology_bidding)",
                                "a stationary world with few strategies (a stationary bandit wastes less)"),
            abstention_conditions=("one strategy (ABSTAIN)",
                                   f"work rounds x strategies x niches above {ED_MAX_WORK} (UNKNOWN)",
                                   "malformed request (refused with a GenomeError)"),
            benchmark_suite="simulated world (synthetic): 5-8 strategies, 6-10 niches, 300-500 rounds of one task "
                            "each, Bernoulli runs from a hidden logistic competence table; regimes by seed mod 4: "
                            "succession (sliding task mix), invasion (a strong strategy arrives), collapse (the "
                            "incumbent falls to 20-40%), stable with dead strategies; quality = expected successes of "
                            "the choices over the clairvoyant per-round optimum; " + _DEV,
            baseline="fixed portfolio: per niche the best Laplace warm-up strategy (pooled for unseen niches), "
                     "never updated",
            competitor="sliding-window UCB per niche (Garivier and Moulines 2011: window 4 sqrt(T log T), xi = "
                       "0.6), the strongest on development seeds 0-9 of discounted UCB, sliding-window UCB and "
                       "discounted Thompson sampling",
            lineage=LINEAGE),
        solve=ecology_dynamics_solve, verify=ecology_dynamics_verify, instance=ecology_dynamics_instance,
        score=ecology_dynamics_score, baseline=fixed_portfolio, competitor=sliding_window_ucb,
        subregion=ecology_dynamics_subregion, tolerance=1e-9,
        notes={"competitor_selection": "pre-registered: the strongest of discounted UCB, sliding-window UCB and "
                                       "discounted Thompson sampling by mean development quality on seeds 0-9, "
                                       "measured before the candidate was compared: sliding-window UCB 0.829, "
                                       "discounted Thompson sampling 0.805, discounted UCB 0.675 (its padding "
                                       "2 sqrt(xi log n / N) over-explores at this horizon); fixed portfolio 0.740",
               "score": "expected successes of the choices under the hidden competence tables over the clairvoyant "
                        "per-round optimum; realised successes on the tape are verified, not scored",
               "replay": "niche sequence and outcome tape travel in the request; non-anticipation is a unit-tested "
                         "property of every arm",
               "related": "collective_ecology_bidding (ecology.py) allocates a compute budget over a fixed batch; this "
                          "genome runs the population dynamics over a drifting stream",
               "development_result": "seeds 0-9, admission.py's evaluate/compare: candidate mean quality 0.885, "
                                     "sliding-window UCB 0.829, fixed portfolio 0.740; 8-2 against each; not a "
                                     "verdict",
               "ablation_dev": "diagnostic on seeds 0-9 after the development run, nothing changed: removing "
                               "extinction 0.888, shrinkage 0.889, migration 0.886, forgetting 0.889, immigration "
                               "0.883, crowding 0.875 (full 0.885). Only crowding shows a measurable contribution; "
                               "extinction, migration, shrinkage and forgetting are not shown to help on these seeds "
                               "and the edge over sliding-window UCB comes from the replicator core with crowding",
               "disclosures": "the competitor was pre-registered as discounted UCB with a rule to replace it by the "
                              "strongest of three standard non-stationary bandits on seeds 0-9; that rule chose "
                              "sliding-window UCB before the candidate was compared. A unit test then showed that two "
                              "living strategies never go extinct (immigration floor ED_MU / 2 equals ED_EXTINCT); "
                              "this is recorded as a failure mode, and no constant was changed. After the development run, the "
                              "library's single-leaf mutation test found that the verifier accepted a changed choice "
                              "the tape scored the same; the verifier gained an independent replay of the declared "
                              "mechanism, and the solver's migration mean now sums its living strategies in sorted "
                              "order (bit-identical on every development instance). The development result is "
                              "unchanged"}),
]
