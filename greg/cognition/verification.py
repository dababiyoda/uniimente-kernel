"""Independent falsifier over emitted artifacts; it has no authority or effect adapter."""
from __future__ import annotations

from fractions import Fraction
import hashlib
import math
from pathlib import Path
import statistics
import time

from cortex.organs.adversarial import (
    VERIFIER_ID as CORTEX_VERIFIER_ID,
    _INJECTION as CORTEX_PROMPT_INJECTION_RE,
    _NUMBER as CORTEX_NUMBER_RE,
    _recheck_formal_answers as recheck_cortex_formal_answers,
    verify as verify_cortex_results,
)

from .contracts import CognitionError, ProofArtifact, digest

# The Z3 check below is bounded by a deterministic resource count and by a wall-clock backstop inside the verifier
# worker's own CPU and time budget. The count gives the same answer the same certificate only because each check runs
# in a fresh Z3 context: in the shared default context Z3's work on a question depends on what the process asked
# before (one answer re-verified in one process took 1,999,353, then 1,745,208, then over 2,000,000 units). The
# backstop is not deterministic: on a slow or loaded machine it can end a check before the resource count does, which
# leaves the claim UNKNOWN (uncertified and unrefuted; the certificate's reason is 'timeout' rather than 'canceled').
# Calibration (2026-10-15, one core of a shared machine): every composition model on dev and review seeds and F7's
# development items certifies within 10k units in under 60 ms. Of the honest random answers on review seeds
# 3000-3999, 100k leaves 8 UNKNOWN, each reaching the resource limit in 0.06-1.0 s, so close to the backstop; 2M
# certifies one of them (seed 3082, in 1.0-1.3 s, so only without the 1 s backstop) and stops the other 7 after 2-9 s.
# The backstop is also cut to the time the verifier has left (``deadline``): a fixed 1 s spent on an answer's
# certificate at a tight latency limit timed out answers c360103 verified without one (review seeds 3181 and 3356
# through cortex.reason at a 1.8 s limit). A check the remaining budget cannot afford is NOT_RUN, so an uncertifiable
# check never costs the answer; the claim then stays uncertified and unrefuted, as an UNKNOWN one does. A timeout of 0
# is not a short check: Z3 reads it as no limit.
Z3_RLIMIT = 100_000
Z3_TIMEOUT_MS = 1000
Z3_MIN_TIMEOUT_MS = 20
# CP-SAT reports the optimisation family's integer bound and objective as doubles computed from integers (a scaling
# factor times an integer plus an offset), so an honest one sits within a few units in the last place of its integer
# (review seed 3082: -172467568588.00003, one unit at that magnitude). A reported bound or gap is checked to that noise,
# never to 1/2 (fix review r3: a bound and a gap each allowed 1/2 stacked, so a plan 1 short was certified with a gap
# of 0.02): relative 1e-13 (at least 450 units in the last place at any magnitude, yet at most 0.1 up to the receipt's
# 1e12 ceiling, where relative 1e-9 would allow 1000, review V1) with an absolute floor of 1e-9 near zero.
# Calibration (2026-10-16, review seeds 3000-3999, honest CP-SAT answers from the review's, the round-3 fixer's and two
# large-magnitude generators at full and 1-100 ms budgets): of 7,738 OPTIMAL and 1,112 FEASIBLE answers (1,198 of
# them at magnitude 1e9 or more), 17 reported a bound, objective or gap off its exact value, each by at most one unit
# in the last place (relative 2.1e-16).
NOISE_REL, NOISE_ABS = Fraction(1, 10**13), Fraction(1, 10**9)

def _holds(op, lhs, rhs):
    """One comparison table for every re-check: exact rationals and Z3 terms alike. Strict < and > are the
    exact negations the inversion operator produces; a re-check that lacks them would crash the verifier."""
    return {"<=": lambda: lhs <= rhs, ">=": lambda: lhs >= rhs, "==": lambda: lhs == rhs,
            "!=": lambda: lhs != rhs, "<": lambda: lhs < rhs, ">": lambda: lhs > rhs}[op]()


def _native_numeric_checks(family, data, answer):
    """Failure-diverse source checks; no solver call, authority or learned evaluator.

    Fraction arithmetic checks small analytic models. Simulation replay shares
    Python's PRNG, disclosed below; minimax checks both candidates by substitution.
    These establish encoded behavior only, not forecast calibration or regulation.
    """
    output, artifact = answer["output"], answer["proof"]
    checks, dissent = {}, []
    def F(value):
        if type(value) is Fraction:  # locally derived oracle arithmetic, never JSON output
            return value
        if type(value) not in (int, float) or not math.isfinite(value):
            raise CognitionError("native certificate numeric field is invalid")
        return Fraction(str(value))
    def close(a, b):
        a, b = F(a), F(b)
        return abs(a - b) <= Fraction(1, 10**10) * max(1, abs(a), abs(b))
    def same_numbers(expected, actual):
        return (isinstance(actual, dict) and set(actual) == set(expected) and
                all(close(expected[k], actual[k]) for k in expected))
    try:
        if family != "sequential" and (family != "micro" or "source_model" in artifact):
            checks["native_source_bound"] = artifact.get("source_model") == data and artifact.get("input_digest") == digest(data)
        if family == "probabilistic":
            a, b = F(data["alpha"]) + data["successes"], F(data["beta"]) + data["failures"]
            expected = {"alpha": a, "beta": b, "mean": a / (a + b), "variance": a * b / ((a + b)**2 * (a + b + 1))}
            checks["posterior_conjugate_update"] = same_numbers(expected, output)
            checks["posterior_artifact_binding"] = artifact["prior"] == {"alpha": data["alpha"], "beta": data["beta"]} and artifact["posterior"] == output
            checks["prior_sensitivity"] = close(artifact["sensitivity"]["uniform_prior_mean"], Fraction(data["successes"] + 1, data["successes"] + data["failures"] + 2))
            dissent.append("Conditional Beta-Bernoulli conjugacy; exchangeability, observation quality and predictive calibration are unverified.")
        elif family == "control":
            e, dt = F(data["target"]) - F(data["observed"]), F(data.get("dt", 1))
            prior = data.get("state", {})
            initial = F(prior.get("integral", 0))
            integral = initial + e * dt
            raw = F(data.get("kp", 0)) * e + F(data.get("ki", 0)) * integral + F(data.get("kd", 0)) * (e - F(prior.get("previous_error", float(e)))) / dt
            limit = F(data["correction_limit"])
            correction = min(limit, max(-limit, raw))
            retained = initial if raw != correction else integral
            checks["independent_pid_and_antiwindup"] = close(correction, output["correction"]) and same_numbers({"integral": retained, "previous_error": e}, output["state"])
            checks["pid_artifact_binding"] = artifact["target"] == data["target"] and close(artifact["error"], e) and artifact["correction"] == output["correction"] and artifact["state"] == output["state"]
            checks["bounded_correction"] = abs(F(output["correction"])) <= limit
            dissent.append("One bounded numeric PID proposal, without a plant/stability model or physical actuation authority.")
        elif family == "information":
            scenarios = data["posterior_scenarios"]
            total = sum(F(s["probability"]) for s in scenarios)
            gross = sum(F(s["probability"]) * F(s["best_value"]) for s in scenarios) - F(data["prior_best_value"])
            cost = F(data["cost"])
            checks["voi_probability_model"] = abs(total - 1) <= Fraction(1, 10**9) and all(0 <= F(s["probability"]) <= 1 for s in scenarios)
            checks["decision_value_not_entropy"] = close(output["gross_value"], gross) and close(output["net_value"], gross - cost) and type(output["acquire"]) is bool and output["acquire"] == (gross > cost)
            checks["voi_artifact_binding"] = artifact["prior"] == data["prior_best_value"] and artifact["posterior_scenarios"] == scenarios and artifact["cost"] == data["cost"] and close(artifact["expected_value"], gross)
            dissent.append("Decision-value calculation depends on declared scenarios, utilities and costs; mandatory authority and verification remain outside optional VOI ranking.")
        elif family == "simulation":
            import random
            rng = random.Random(data["seed"])
            rows = []
            for _ in range(data["samples"]):
                count = 0
                for _ in range(data["steps"]):
                    if rng.random() < data["step_probability"]:
                        count += 1
                rows.append(count)
            checks["seeded_distribution_replay"] = same_numbers({"mean": Fraction(sum(rows), len(rows)), "minimum": min(rows), "maximum": max(rows)}, output)
            checks["full_distribution_digest"] = (artifact["scenario_digest"] == digest(rows) and
                type(artifact["scenarios"]) is list and all(type(v) is int for v in artifact["scenarios"]) and
                artifact["scenarios"] == rows[:100] and type(artifact["samples"]) is int and
                artifact["samples"] == len(rows) and artifact["seed"] == data["seed"])
            checks["prefix_disclosed"] = artifact.get("scenario_prefix_only") is (len(rows) > 100)
            dissent.append("Synthetic Bernoulli simulation replay shares Python's PRNG algorithm; no real-world calibration, forecast correctness or independent random generator is established.")
        elif family == "game":
            checks["game_original_payoffs"] = artifact["payoffs"] == data["payoffs"]
            if answer["status"] != "ANSWER":
                checks["game_unknown_scope"] = answer["status"] == "UNKNOWN" and answer["formal_validity"] == "UNKNOWN" and artifact["value"] is None and artifact["strategies"] == []
            else:
                rows, columns = len(data["payoffs"]), len(data["payoffs"][0])
                p, q = [F(x) for x in output["mixed_strategy"]], [F(x) for x in artifact["opponent_strategy"]]
                valid = len(p) == rows and len(q) == columns and min(p + q) >= 0 and all(abs(sum(v) - 1) <= Fraction(1, 10**9) for v in (p, q))
                checks["minimax_simplex_domains"] = valid
                lower = min(sum(p[i] * F(data["payoffs"][i][j]) for i in range(rows)) for j in range(columns))
                upper = max(sum(q[j] * F(data["payoffs"][i][j]) for j in range(columns)) for i in range(rows))
                tolerance = Fraction(1, 10**7) * max(1, abs(lower), abs(upper))
                value = F(output["value"])
                checks["independent_minimax_primal_dual"] = upper - lower <= tolerance and lower - tolerance <= value <= upper + tolerance
                checks["game_candidate_binding"] = artifact["strategies"] == output["mixed_strategy"] and artifact["value"] == output["value"] and artifact["native_statuses"] == ["OPTIMAL", "OPTIMAL"] and output["solver_status"] == "OPTIMAL"
            dissent.append("Finite two-player zero-sum numerical equilibrium within relative 1e-7; payoff realism, strategic applicability and human consent remain unverified.")
        elif family in ("pattern", "micro"):
            if family == "micro":
                expected = "stimulate" if data["observed"] < data["low"] else "inhibit" if data["observed"] > data["high"] else "abstain"
                checks["deterministic_ternary_transition"] = (output == {"state": expected} and
                    all(type(v) in (int, float) for v in artifact["observations"]) and artifact["observations"] == [data["observed"]] and
                    all(type(v) in (int, float) for v in artifact["model"].values()) and
                    artifact["model"] == {"low": data["low"], "high": data["high"]} and artifact["scores"] == [expected])
            else:
                xs = [F(x) for x in data["observations"]]
                mean = sum(xs) / len(xs)
                variance = sum((x - mean)**2 for x in xs) / len(xs)
                sd = math.sqrt(float(variance))
                scores = [float(x - mean) / sd if sd else 0 for x in xs]
                indices = [i for i, z in enumerate(scores) if abs(z) >= data.get("threshold", 2)]
                checks["independent_population_moments"] = close(output["mean"], mean) and close(output["sd"], sd)
                checks["anomaly_indices"] = type(output["anomalies"]) is list and all(type(v) is int for v in output["anomalies"]) and output["anomalies"] == indices
                checks["zscore_source_binding"] = all(type(v) in (int, float) for v in artifact["observations"]) and artifact["observations"] == data["observations"] and len(artifact["scores"]) == len(scores) and all(close(a, b) for a, b in zip(artifact["scores"], scores))
            dissent.append("Primitive/descriptive local state only; unfamiliarity is not an attack and anomalies are not proven harmful events.")
        elif family == "sequential":
            from functools import lru_cache
            transitions, rewards = data["transitions"], data["rewards"]
            @lru_cache(None)
            def value(state, horizon):
                if not horizon:
                    return Fraction(0)
                return max(F(rewards[state][action]) + F(data.get("discount", 1)) * sum(F(p) * value(target, horizon - 1) for target, p in distribution.items()) for action, distribution in transitions[state].items())
            def policy(state, horizon):
                scores = {action: F(rewards[state][action]) + F(data.get("discount", 1)) * sum(F(p) * value(target, horizon - 1) for target, p in distribution.items()) for action, distribution in transitions[state].items()}
                return max(sorted(scores), key=scores.get)
            expected_values = {state: value(state, data["horizon"]) for state in transitions}
            expected_policy = {state: policy(state, data["horizon"]) for state in transitions}
            checks["independent_bellman_values"] = same_numbers(expected_values, output["values"]) and output["policy"] == expected_policy
            checks["sequential_original_model"] = artifact["model"] == data and artifact["input_digest"] == digest(data) and artifact["states"] == list(transitions) and artifact["cost"] is None
            checks["all_horizon_policies"] = artifact["path"] == [{s: policy(s, h) for s in transitions} for h in range(1, data["horizon"] + 1)]
            checks["all_horizon_values"] = len(artifact["value_trace"]) == data["horizon"] and all(same_numbers({s: value(s, h) for s in transitions}, values) for h, values in enumerate(artifact["value_trace"], 1))
            dissent.append("Finite-horizon fully observed supplied MDP; no open-world RL, exploration permission or empirical transition identification.")
        elif family == "collective":
            observations, ids, groups, scores = data["observations"], set(), set(), {}
            for row in observations:
                if row["observer_id"] in ids or row["independence_group"] in groups:
                    raise CognitionError("duplicate or correlated declared observers")
                ids.add(row["observer_id"]); groups.add(row["independence_group"])
                scores[row["choice"]] = scores.get(row["choice"], Fraction(0)) + F(row["weight"])
            winner = max(sorted(scores), key=scores.get) if scores else None
            crossed = bool(winner is not None and len(groups) >= data.get("minimum_independent", 3) and sum(scores.values()) > 0 and scores[winner] / sum(scores.values()) >= F(data.get("threshold", .7)))
            checks["declared_quorum_not_truth_vote"] = output["choice"] == (winner if crossed else None) and output["quorum_crossed"] is crossed and same_numbers(scores, output["scores"]) and answer["status"] == ("ANSWER" if crossed else "NO_QUORUM")
            checks["all_dissent_preserved"] = artifact["participants"] == sorted(ids) and artifact["independence"] == sorted(groups) and artifact["dissent"] == [{"observer_id": row["observer_id"], "choice": row["choice"], "reason": row.get("reason", "unsupplied")} for row in observations] and artifact["trace"] == output
            dissent.append("Quorum checks declared distinct labels only; common sources, actual observer independence and empirical truth are not established or created by votes.")
        elif family == "evolutionary":
            center, bounds = [F(v) for v in data["center"]], data["bounds"]
            def fitness(candidate):
                return sum((F(v) - c)**2 for v, c in zip(candidate, center))
            candidate = output["candidate"]
            valid = len(candidate) == len(center) and all(F(lo) <= F(v) <= F(hi) for v, (lo, hi) in zip(candidate, bounds))
            analytic = [min(F(hi), max(F(lo), c)) for c, (lo, hi) in zip(center, bounds)]
            expected_ceiling = (data.get("generations", 5) + 1) * max(5, data.get("population", 5) * len(center))
            checks["bounded_candidate_fitness"] = valid and close(fitness(candidate), output["fitness"])
            checks["fixed_evaluator_analytic_control"] = same_numbers({str(i): v for i, v in enumerate(analytic)}, {str(i): v for i, v in enumerate(artifact["analytic_baseline"]["candidate"])}) and close(artifact["analytic_baseline"]["fitness"], fitness(analytic)) and F(output["fitness"]) + Fraction(1, 10**9) >= fitness(analytic)
            checks["actual_evaluation_ceiling"] = type(output["evaluations"]) is int and 1 <= output["evaluations"] <= expected_ceiling and artifact["evaluation_ceiling"] == expected_ceiling
            checks["population_lineage_fitness"] = len(artifact["trace"]) <= data.get("generations", 5) and all(len(row["candidate"]) == len(center) and all(F(lo) <= F(v) <= F(hi) for v, (lo, hi) in zip(row["candidate"], bounds)) and close(row["fitness"], fitness(row["candidate"])) for row in artifact["trace"])
            dissent.append("A bounded seeded search against a fixed quadratic, checked against its analytic optimum; no invented algorithm, program synthesis, global superiority or automatic promotion.")
        elif family == "human":
            panel = {k: data.get(k) for k in ("participants", "expertise", "conflicts", "dissent", "decision_authority")}
            checks["human_judgment_remains_required"] = output == {"panel": panel, "decision": None} and answer["status"] == "HUMAN_REVIEW_REQUIRED" and all(artifact[k] == v for k, v in panel.items())
            dissent.append("Untrusted proposed participation cannot authenticate professional competence or legitimate human authority; actual judgment uses the existing human process.")
    except (CognitionError, TypeError, ValueError, KeyError, IndexError, ZeroDivisionError, OverflowError) as exc:
        checks["native_certificate_complete"] = False
        dissent.append(str(exc))
    return checks, dissent

_UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                     "fourteen fifteen sixteen seventeen eighteen nineteen".split()) if i >= 2}
_TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_NEGATORS = ("not", "no", "never", "none", "nor", "neither", "without", "nobody", "nothing", "cannot")
_FILLER = frozenset({"the", "a", "an", "and", "but", "or", "of", "in", "on", "at", "to", "for", "by", "with", "from",
                     "it", "its", "this", "that", "these", "those", "they", "their", "did", "does", "do", "was",
                     "were", "is", "are", "has", "have", "had", "been", "be", "will", "would", "can", "could", "may",
                     "might", "should", "shall", "must", "also", "else"})


def _restatement_gaps(claim: str, support: list) -> tuple[bool, bool]:
    """(a figure of the claim is absent from its supporting spans, a claim clause's polarity differs from the span
    clause it restates). Separate code from the solver's check, read the same way: spelled numbers are figures, and
    polarity is compared clause against clause, so a negator elsewhere in a span cannot mask a negated claim."""
    def words(text):
        return ["".join(ch for ch in w.lower() if ch.isalpha() or ch == "'") for w in text.split()]

    def spelled(text):          # "twelve" -> 12, "twenty-five" / "twenty five" -> 25; "one" is too often not a number
        out, tokens, i = [], text.replace("-", " ").split(), 0
        while i < len(tokens):
            w = tokens[i].lower().strip(".,;:!?")
            nxt = tokens[i + 1].lower().strip(".,;:!?") if i + 1 < len(tokens) else ""
            tail = tokens[i][len(tokens[i].rstrip(".,;:!?")):]
            if w in _TENS and nxt in _UNITS and _UNITS[nxt] < 10:
                out.append(str(_TENS[w] + _UNITS[nxt]) + tokens[i + 1][len(tokens[i + 1].rstrip(".,;:!?")):])
                i += 2
                continue
            out.append(str(_TENS.get(w, _UNITS.get(w))) + tail if w in _TENS or w in _UNITS else tokens[i])
            i += 1
        return " ".join(out)

    def numbers(text):
        out, token = set(), ""
        text = spelled(text)
        for ch in text.replace(" percent", "%").replace(" per cent", "%") + " ":
            if ch.isdigit() or (token and ch in ",.%"):
                token += ch
            elif token:
                out.add(token.replace(",", "").rstrip(".,"))
                token = ""
        return {n for n in out if n and n[0].isdigit()}

    def negative(text):
        found = words(text)
        lowered = " ".join(found)
        return any(w in _NEGATORS or w.endswith("n't") for w in found) or any(
            p in lowered for p in ("fail to ", "fails to ", "failed to ", "unable to "))

    def clauses(text):
        out, current = [], ""
        for i, ch in enumerate(text + " "):
            if ch in ".;:!?," and (i + 1 >= len(text) or text[i + 1].isspace()):
                out.append(current)
                current = ""
            else:
                current += ch
        return [c for c in out + [current] if c.strip()]

    def subject(text):
        return {w for w in words(text) if len(w) > 2 and w not in _NEGATORS and w not in _FILLER}

    spans = " ".join(support)
    span_clauses = [c for text in support for c in clauses(text)]
    polarity = False
    for clause in clauses(claim):
        mine = subject(clause)
        if not mine:
            continue
        shared = [len(mine & subject(c)) for c in span_clauses]
        best = max(shared, default=0)
        against = [negative(c) for c, n in zip(span_clauses, shared) if n == best] if best else [negative(spans)]
        polarity = polarity or all(n != negative(clause) for n in against)
    return bool(numbers(claim) - numbers(spans)), polarity


def _exact(value):
    """A finite JSON number as an exact Fraction, else None."""
    if type(value) not in (int, float) or not math.isfinite(value):
        return None
    return Fraction(str(value))


def _near(value, exact):
    """``value`` is a finite number within 1/2 of ``exact``. The optimisation family's objectives are integers, so 1/2
    tells any two apart at every magnitude, where a relative tolerance does not (review V1: at 1e11 rel_tol=1e-9 let a
    plan 100 units short pass); it is not equality either, since CP-SAT can report an integer objective as a double
    with rounding noise (-172467568588.00003 for -172467568588, review seed 3082)."""
    value = _exact(value)
    return value is not None and abs(value - exact) < Fraction(1, 2)


def _noise(*values):
    """The largest difference CP-SAT's honest rounding noise explains between numbers of these magnitudes."""
    return max(NOISE_ABS, NOISE_REL * max(abs(v) for v in values))


def _z3_certificate(data, *, integers, better_than=None, sense="max", deadline=None):
    """Ask Z3 for an assignment within the model's bounds and constraints, strictly better than ``better_than`` when
    it is given. Z3 shares no code with CP-SAT: sat REFUTES the claim (the witness is returned), unsat certifies it,
    and unknown (the resource or time limit) leaves it uncertified, never refuted. A ``deadline`` (time.monotonic())
    cuts the time limit to what is left before it; with less than Z3_MIN_TIMEOUT_MS left the check is NOT_RUN."""
    limits = {"rlimit": Z3_RLIMIT, "timeout_ms": Z3_TIMEOUT_MS}

    def unaffordable():
        if deadline is None:
            return None
        left = math.floor(min(max(0.0, deadline - time.monotonic()), Z3_TIMEOUT_MS / 1000) * 1000)
        limits["timeout_ms"] = left
        if left < Z3_MIN_TIMEOUT_MS:            # nor may the timeout reach 0, which Z3 reads as no limit
            return {"engine": "z3", "status": "NOT_RUN", "limits": limits,
                    "reason": f"the verifier's remaining latency budget ({left} ms) cannot afford the check"}
        return None
    # asked before importing Z3 and building the model too, which take time of their own (0.1-0.2 s on a loaded core)
    if spent := unaffordable():
        return spent
    try:
        import z3
    except ImportError:
        return {"engine": "z3", "status": "NOT_RUN", "reason": "z3-solver is not installed", "limits": limits}
    numbers = [b for bounds in data["variables"].values() for b in bounds]
    numbers += [x for c in data["constraints"] for x in (*c["coefficients"].values(), c["rhs"])]
    numbers += list((data.get("objective") or {}).get("coefficients", {}).values())
    if integers and any(type(x) is not int for x in numbers):
        return {"engine": "z3", "status": "NOT_RUN", "reason": "an integer model with a non-integer number",
                "limits": limits}
    ctx = z3.Context()                      # fresh per check, so the resource count is deterministic (above)

    def const(x):
        if integers:
            return z3.IntVal(x, ctx)
        x = Fraction(str(x))
        return z3.Q(x.numerator, x.denominator, ctx)
    vs = {n: (z3.Int if integers else z3.Real)(n, ctx) for n in data["variables"]}

    def linear(coefficients):
        return z3.Sum([const(co) * vs[n] for n, co in coefficients.items()]) if coefficients else const(0)
    solver = z3.Solver(ctx=ctx)
    solver.set("rlimit", Z3_RLIMIT)
    for n, (lo, hi) in data["variables"].items():
        solver.add(vs[n] >= const(lo), vs[n] <= const(hi))
    for c in data["constraints"]:
        lhs, rhs = linear(c["coefficients"]), const(c["rhs"])
        solver.add(_holds(c["op"], lhs, rhs))
    if better_than is not None:
        objective = linear(data["objective"]["coefficients"])
        value = (z3.IntVal(better_than.numerator, ctx) if integers and better_than.denominator == 1
                 else z3.Q(better_than.numerator, better_than.denominator, ctx))
        solver.add(objective > value if sense == "max" else objective < value)
    if spent := unaffordable():
        return spent
    solver.set("timeout", limits["timeout_ms"])
    status = solver.check()
    out = {"engine": "z3", "version": z3.get_version_string(), "limits": limits,
           "question": ("assignment within the bounds and constraints" +
                        (f" with objective {'>' if sense == 'max' else '<'} {better_than}" if better_than is not None
                         else "")),
           # the bound the question tests: once CERTIFIED, no assignment's objective lies beyond it
           **({"bound": int(better_than)} if better_than is not None and better_than.denominator == 1 else {})}
    if status == z3.sat:
        model = solver.model()
        value = (lambda v: model.eval(v, model_completion=True).as_long()) if integers else \
            (lambda v: str(model.eval(v, model_completion=True).as_fraction()))
        return {**out, "status": "REFUTED", "witness": {n: value(v) for n, v in vs.items()}}
    if status == z3.unsat:
        return {**out, "status": "CERTIFIED"}
    return {**out, "status": "UNKNOWN", "reason": str(solver.reason_unknown())[:200]}


# A certificate settles one obligation for one claim about one candidate on one problem, checked by this module's
# exact source. It binds all five, and a reader that needs certification checks every one (certified_for): a
# status of CERTIFIED alone may belong to another problem, another answer, another claim or a changed verifier.
VERIFIER_SOURCE = "sha256:" + hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
OBLIGATIONS = {"OPTIMAL": "no_strictly_better_assignment", "FEASIBLE": "no_assignment_beyond_its_bound",
               "UNSAT": "no_feasible_assignment", "INFEASIBLE": "no_feasible_assignment"}


def certificate_binding(data, proof, claim, bound=None) -> dict:
    return {"problem": digest(data), "candidate": digest(proof), "claim": claim, "obligation": OBLIGATIONS[claim],
            "bound": None if bound is None else str(bound),
            "verifier": {"module": __name__, "source": VERIFIER_SOURCE}}


def certified_for(evaluator_result, data, proof, claim) -> bool:
    """True only for a CERTIFIED certificate bound to exactly this problem, candidate proof artifact, claim and
    obligation, issued by this verifier's current source. Anything else (NOT_RUN, UNKNOWN, REFUTED, a missing or
    foreign binding, a stale verifier) is not a certification."""
    certificate = (evaluator_result or {}).get("certificate") or {}
    binding = certificate.get("binding") or {}
    return (certificate.get("status") == "CERTIFIED" and certificate.get("claim") == claim and claim in OBLIGATIONS
            and binding.get("problem") == digest(data) and binding.get("candidate") == digest(proof)
            and binding.get("claim") == claim and binding.get("obligation") == OBLIGATIONS[claim]
            and binding.get("verifier") == {"module": __name__, "source": VERIFIER_SOURCE})


def verify(family, data, answer, proof_class, *, deadline=None):
    """``deadline`` (time.monotonic()) bounds the Z3 certificate's time, never the checks; the verifier worker passes
    the end of its caller's budget less a reserve for returning the answer. Without one (an in-process caller) the
    certificate has its fixed backstop."""
    checks, dissent, beyond, own_report, cross = {}, [], None, None, {}
    from .catalog import FAMILIES, NATIVE_QUALIFIED
    if family not in FAMILIES or proof_class != FAMILIES[family][3]:
        raise CognitionError("false proof type for selected method")
    try:
        ProofArtifact(proof_class, answer["proof"]).validate()
    except CognitionError as exc:
        return {"verdict": "REFUTED", "checks": {"typed_artifact": False},
                "dissent": [str(exc)], "artifact_digest": digest(answer["proof"]),
                "independence": "separate reviewed verification code; no external evaluator"}
    checks["typed_artifact"] = True
    output, artifact = answer["output"], answer["proof"]
    if family == "exact":
        expression = {"polynomial": data["polynomial"]} if "polynomial" in data else data["expression"]
        checks["artifact_expression_matches_input"] = artifact["expression"] == expression
        checks["artifact_result_matches_output"] = artifact["result"] == output
        if "polynomial" not in data:
            checks["artifact_variables_match_input"] = artifact.get("variables", {}) == data.get("variables", {})
            numerator, denominator = output.get("numerator"), output.get("denominator")
            checks["exact_output_representation"] = (type(numerator) is int and type(denominator) is int and
                denominator > 0 and output.get("exact") == str(Fraction(numerator, denominator)))
    elif family in ("formal", "optimization"):
        checks["artifact_constraints_match_input"] = artifact["constraints"] == data["constraints"]
        checks["artifact_status_matches_output"] = artifact["solver_status"] == output["solver_status"]
        if family == "formal":
            checks["artifact_model_matches_input"] = artifact["model"].get("variables") == data["variables"]
        else:
            checks["artifact_variables_match_input"] = artifact.get("variables") == data["variables"]
            checks["artifact_objective_matches_input"] = artifact["objective"] == data.get("objective")
            checks["artifact_solution_matches_output"] = artifact["solution"] == output["solution"]
        native_status = output["solver_status"]
        if native_status in ("UNKNOWN", "MODEL_INVALID"):
            checks["native_status_contract"] = answer.get("status") in ("UNKNOWN", "ABSTAIN") and answer.get("formal_validity") == "UNKNOWN"
        else:
            checks["native_status_contract"] = answer.get("status") == "ANSWER" and answer.get("formal_validity") == "VALID_CONDITIONAL_ON_MODEL"
    elif family == "estimation":
        checks["artifact_range_matches_output"] = artifact["range"] == output
        checks["artifact_decomposition_matches_input"] = artifact["decomposition"] == data["factors"]
    elif family == "causal":
        checks["artifact_estimate_matches_output"] = artifact["estimate"] == output["effect"]
        checks["artifact_uncertainty_matches_output"] = artifact.get("uncertainty") == output["uncertainty"]
        checks["artifact_data_matches_input"] = artifact.get("data", {}).get("digest") == digest({
            "treated": data.get("treated", []), "control": data.get("control", [])})
    elif family == "evidence":
        checks["artifact_claim_matches_input_output"] = artifact["claim"] == data["claim"] == output["claim"]
        checks["artifact_sources_match_input"] = artifact["sources"] == [{k:v for k,v in s.items() if k != "text"} for s in data["sources"]]
        checks["artifact_bindings_match_input"] = artifact["bindings"] == data["bindings"]
        checks["artifact_contradictions_match_input"] = artifact["contradictions"] == [b for b in data["bindings"] if b["relationship"] == "contradicts"]
        checks["artifact_distortions_match_output"] = artifact.get("distortions") == output.get("distortions")
    if family == "exact" and "polynomial" not in data:
        # A separately parsed Decimal evaluator attacks the Fraction solver.
        import ast
        from decimal import Decimal, localcontext
        def walk(node):
            if isinstance(node, ast.Constant):
                return Decimal(str(node.value))
            if isinstance(node, ast.Name):
                return Decimal(str(data.get("variables", {})[node.id]))
            if isinstance(node, ast.UnaryOp):
                return walk(node.operand) * (-1 if isinstance(node.op, ast.USub) else 1)
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right
            if isinstance(node.op, ast.Pow):
                return left ** int(right)
            raise CognitionError("unsupported independent arithmetic")
        with localcontext() as context:
            context.prec = 100
            expected = walk(ast.parse(data["expression"], mode="eval").body)
            actual = Decimal(output["numerator"]) / Decimal(output["denominator"])
            checks["independent_arithmetic"] = abs(expected - actual) <= Decimal("1e-90") * max(Decimal(1), abs(expected))
    elif family in ("formal", "optimization") and output["solver_status"] in ("SAT", "OPTIMAL", "FEASIBLE"):
        values = {n: Fraction(str(v)) for n, v in output["solution"].items()}
        checks["solution_variable_set"] = set(values) == set(data["variables"])
        checks["bounded_solution"] = all(Fraction(str(lo)) <= values[n] <= Fraction(str(hi)) for n, (lo, hi) in data["variables"].items())
        valid = True
        for c in data["constraints"]:
            lhs = sum(Fraction(str(co)) * values[n] for n, co in c["coefficients"].items())
            rhs = Fraction(str(c["rhs"]))
            valid &= _holds(c["op"], lhs, rhs)
        checks["constraint_substitution"] = bool(valid)
        if family == "optimization":
            checks["integer_domain"] = all(v.denominator == 1 for v in values.values())
            # the family is integer, so the solution's objective is an exact integer the reported numbers must round to
            objective = sum(Fraction(str(c)) * values[n] for n, c in data["objective"]["coefficients"].items())
            checks["objective_substitution"] = _near(output["objective_value"], objective)
            # Self-consistency of the solver's own report, not a certificate (review V2, V5): an OPTIMAL claim meets
            # its bound (zero gap, review of #179 M6); a FEASIBLE claim's bound lies on the far side of its
            # objective; a reported gap is |objective - bound|. Each to CP-SAT's rounding noise only (NOISE above).
            maximise = data["objective"]["sense"] == "max"
            bound, gap = _exact(artifact.get("bound")), artifact.get("optimality_gap")
            noise = _noise(objective, bound) if bound is not None else None
            if output["solver_status"] == "OPTIMAL":
                checks["optimal_objective_meets_its_bound"] = bound is not None and abs(bound - objective) <= noise
            elif output["solver_status"] == "FEASIBLE":
                checks["feasible_bound_beyond_its_objective"] = bound is not None and (
                    bound >= objective - noise if maximise else bound <= objective + noise)
            if gap is not None:
                checks["optimality_gap_recomputed"] = bound is not None and _exact(gap) is not None and \
                    abs(_exact(gap) - abs(objective - bound)) <= noise
            failed = [k for k in ("optimal_objective_meets_its_bound", "feasible_bound_beyond_its_objective",
                                  "optimality_gap_recomputed") if checks.get(k) is False]
            if failed:
                own_report = (f"its solution's objective is {objective}, its bound {artifact.get('bound')} and its gap "
                              f"{gap} ({' and '.join(failed)} failed)")
            # What the certificate below asks Z3 to beat: an OPTIMAL claim's own objective, or a FEASIBLE claim's
            # bound (review r2: a forged bound, and the gap measured from it, verified unchecked). Objectives are
            # integers, so a bound b stands for the integer floor(b + noise) (max) or ceil(b - noise) (min), the noise
            # at b's own magnitude (the plan's objective may be far larger): any assignment beyond b by more than
            # CP-SAT's rounding noise refutes it (fix review r3: with 1/2 here a bound 0.49 short of the optimum was
            # certified), and an honest bound is never refuted. The certificate carries that integer as its bound,
            # from which a consumer measures the gap, never from the artifact's own.
            if output["solver_status"] == "OPTIMAL":
                beyond = objective
            elif output["solver_status"] == "FEASIBLE" and bound is not None:
                beyond = Fraction(math.floor(bound + _noise(bound)) if maximise else math.ceil(bound - _noise(bound)))
    elif family in ("graph", "search"):
        # GREG's own Dijkstra (greg/cognition/network.py) shares no code with NetworkX. It refutes a
        # valid but longer path and a false "no path", which form checks alone let through.
        from .network import local_dijkstra
        nodes = {n for a, b, _ in data["edges"] for n in (a, b)}
        best = local_dijkstra({"edges": data["edges"], "directed": data.get("directed", True),
                               "source": data["start"]})["distances"] if data["start"] in nodes else {}
        if output["reachable"]:
            edges = {}
            for a, b, w in data["edges"]:
                for key in ([(a, b)] if data.get("directed", True) else [(a, b), (b, a)]):
                    edges[key] = min(edges.get(key, w), w)
            path = output["path"]
            checks["path_endpoints"] = path[0] == data["start"] and path[-1] == data["goal"]
            checks["path_edges"] = all((a, b) in edges for a, b in zip(path, path[1:]))
            checks["path_cost"] = checks["path_edges"] and math.isclose(sum(edges[a, b] for a, b in zip(path, path[1:])), output["cost"])
            checks["path_optimal"] = data["goal"] in best and math.isclose(output["cost"], best[data["goal"]],
                                                                            rel_tol=1e-9, abs_tol=1e-12)
        else:
            checks["unreachable_confirmed"] = data["goal"] not in best
    elif family == "estimation":
        checks["ordered_range"] = output["low"] <= output["central"] <= output["high"]
        from decimal import Decimal
        products, units = [Decimal(1)] * 3, {}
        for f in data["factors"]:
            for i, name in enumerate(("low", "central", "high")):
                products[i] *= Decimal(str(f[name]))
            for unit, exponent in f.get("units", {}).items():
                units[unit] = units.get(unit, 0) + exponent
        checks["independent_products"] = all(math.isclose(float(v), output[k], rel_tol=1e-12) for k, v in zip(("low", "central", "high"), products))
        checks["unit_balance"] = output["units"] == {k:v for k,v in units.items() if v}
        checks["expected_units"] = "expected_units" not in data or output["units"] == data["expected_units"]
        dissent.append("Bounds are assumptions; no calibrated probability or external market proof follows.")
    elif family == "causal":
        if output["identified_conditionally"]:
            t, c = data["treated"], data["control"]
            expected = sum(Fraction(str(x)) for x in t)/len(t) - sum(Fraction(str(x)) for x in c)/len(c)
            checks["independent_effect"] = math.isclose(float(expected), output["effect"], abs_tol=1e-12)
            checks["identified_scope"] = data.get("design") == "randomized" and min(len(t),len(c)) >= 2 and data.get("missingness", "none") == "none"
            def sample_var(xs):
                xs = [Fraction(str(x)) for x in xs]; m = sum(xs)/len(xs)
                return sum((x-m)**2 for x in xs)/(len(xs)-1)
            se = math.sqrt(float(sample_var(t)/len(t)+sample_var(c)/len(c)))
            checks["independent_uncertainty"] = math.isclose(se, output["uncertainty"]["standard_error"], abs_tol=1e-12)
        dissent.append("Randomization and identification assumptions have not been independently established in reality.")
    elif family == "semantic":
        sources = {s["id"]: s["text"] for s in data["sources"]}
        checks["artifact_sources_match_input"] = answer["proof"]["sources"] == [{"id": s["id"], "digest": digest(s["text"])} for s in data["sources"]]
        checks["bound_extractions"] = all(c.get("kind") == "proposed" or
            (c.get("kind") == "extracted" and c.get("source_id") in sources and c.get("quote") and
             c["quote"] in sources[c["source_id"]] and c["text"] == c["quote"]) for c in output["claims"])
        checks["claims_match_artifact"] = output["claims"] == answer["proof"]["claims"]
        dissent.append("Only exact extracts are bound; synthesis is provisional. A source may itself be false or contaminated.")
    elif family == "evidence":
        from datetime import datetime, timezone
        sources = {s["id"]: s for s in data["sources"]}
        checks["custody_digests"] = all(s["digest"] == digest(s["text"]) for s in sources.values())
        checks["fresh_sources"] = all(datetime.fromisoformat(s["expires_at"].replace("Z", "+00:00")) > datetime.now(timezone.utc) for s in sources.values())
        checks["span_binding"] = all(b["source_id"] in sources and b["quote"] in sources[b["source_id"]]["text"] for b in data["bindings"])
        checks["contradiction_preserved"] = output["contested"] == any(b["relationship"] == "contradicts" for b in data["bindings"])
        # Written apart from the solver's tokenizer: a restatement whose figures or polarity differ from its supporting
        # spans may not be reported as unchanged.
        support = [b["quote"] for b in data["bindings"] if b["relationship"] == "supports"]
        if support:
            reported = {c["class"] for c in output.get("distortions") or []}
            figure_gap, polarity_gap = _restatement_gaps(data["claim"], support)
            checks["restatement_rechecked"] = (not figure_gap or "figure" in reported) and \
                (not polarity_gap or "negation" in reported)
        dissent.append("Declared provenance/quality need separate authentication; quote binding does not prove entailment.")
    elif family == "robust_pattern":
        # Recompute the median and MAD with the standard library and re-derive every flag.
        values = [float(v) for v in data["observations"]]
        median = statistics.median(values)
        mad = statistics.median(abs(v - median) for v in values)
        threshold = float(data.get("threshold", 3.5))
        checks["artifact_observations_match_input"] = artifact["observations"] == values
        checks["independent_median_mad"] = math.isclose(output["median"], median) and math.isclose(output["mad"], mad)
        if mad > 0:
            checks["independent_flags"] = output["anomalies"] == [
                i for i, v in enumerate(values) if abs(0.6745 * (v - median) / mad) > threshold]
        else:
            # More than half the values equal the median: the documented fallback scale is 1.253314 x the mean
            # absolute deviation; a constant series flags nothing. Re-derived here, never skipped.
            mean_ad = sum(abs(v - median) for v in values) / len(values)
            expected = ([i for i, v in enumerate(values) if abs(v - median) / (1.253314 * mean_ad) > threshold]
                        if mean_ad > 0 else [])
            checks["independent_flags"] = output["anomalies"] == expected
        dissent.append("Flags are statistical; a flagged value is not shown to be an error or an attack.")
    elif family == "crowd":
        classes = data["classes"]
        post, labels = output["posteriors"], output["labels"]
        checks["posteriors_normalised"] = all(math.isclose(sum(p), 1, abs_tol=1e-6) for p in post.values())
        checks["labels_are_posterior_argmax"] = all(
            labels[i] is None or labels[i] == classes[max(range(len(classes)), key=lambda c: (p[c], -c))]
            for i, p in post.items())
        # an abstention is allowed only where the declared posterior threshold abstains (round-3 review of #179,
        # finding 4: a total abstention verified)
        minimum = float(data.get("min_posterior", 0.0))
        checks["abstentions_match_threshold"] = all(
            (labels.get(i) is None) == (max(p) < minimum) for i, p in post.items())
        tally = {}
        for r in data["labels"]:
            key = (str(r["item_id"]), str(r["independence_group"]))
            tally.setdefault(key, []).append(r["label"])
        decided = {item for (item, _), got in tally.items()
                   if sorted(got.count(c) for c in set(got))[-1:] != sorted(got.count(c) for c in set(got))[-2:-1]}
        checks["every_decidable_item_answered"] = set(labels) == decided
        objective = [step["map_objective"] for step in artifact["trace"]["em"]]
        checks["em_objective_non_decreasing"] = all(b >= a - 1e-6 * max(1.0, abs(a)) for a, b in zip(objective, objective[1:]))
        # Tie the answer to the votes (review 2026-10-15, H3): recompute one E-step from the artifact's fitted model
        # and the raw votes, check the model is (near) a fixed point of one M-step from the reported posteriors,
        # and resolve label switching by the standard convention that observers are better than chance.
        k = len(classes)
        model = artifact.get("model") or {}
        prior, confusion = model.get("prior"), model.get("confusion") or {}
        votes = {}
        for (item, group), got in tally.items():
            counts = {c: got.count(c) for c in set(got)}
            top = max(counts.values())
            winners = [c for c in classes if counts.get(c) == top]
            if len(winners) == 1:
                votes.setdefault(item, {})[group] = classes.index(winners[0])
        well_formed = (isinstance(prior, list) and len(prior) == k and set(confusion) >= {g for v in votes.values()
                                                                                         for g in v})
        checks["fitted_model_present"] = well_formed
        if well_formed:
            recomputed = {}
            for item, by_group in votes.items():
                logs = [math.log(prior[c]) + sum(math.log(confusion[g][c][label]) for g, label in by_group.items())
                        for c in range(k)]
                top = max(logs)
                total = sum(math.exp(x - top) for x in logs)
                recomputed[item] = [math.exp(x - top) / total for x in logs]
            checks["posteriors_recomputed_from_votes"] = set(recomputed) == set(post) and all(
                all(math.isclose(a, b, abs_tol=1e-6) for a, b in zip(recomputed[i], post[i])) for i in post)
            # Re-run EM here, independently of greg.cognition.repertoire (round-2 review of #179, N1). EM is
            # deterministic from the soft-majority start, so a claimed stopping point (converged or capped) and
            # the shipped model must match the verifier's own run; claiming non-convergence no longer skips a check.
            smoothing = float(data.get("smoothing", 1.0))
            cap = int(data.get("max_iterations", 50))
            groups = sorted({str(r["independence_group"]) for r in data["labels"]})
            items = sorted(votes)
            mine = {i: [sum(1 for g in votes[i].values() if g == c) / len(votes[i]) for c in range(k)] for i in items}
            steps, last, fit_prior, fit_conf = 0, None, None, None
            for _ in range(cap):
                fit_prior = [(sum(mine[i][c] for i in items) + smoothing) / (len(items) + k * smoothing)
                             for c in range(k)]
                tallies = {g: [[smoothing] * k for _ in range(k)] for g in groups}
                for i in items:
                    for g, label in votes[i].items():
                        for c in range(k):
                            tallies[g][c][label] += mine[i][c]
                fit_conf = {g: [[x / sum(row) for x in row] for row in rows] for g, rows in tallies.items()}
                fit = 0.0
                for i in items:
                    logs = [math.log(fit_prior[c]) + sum(math.log(fit_conf[g][c][label])
                                                         for g, label in votes[i].items()) for c in range(k)]
                    top = max(logs)
                    total = sum(math.exp(x - top) for x in logs)
                    mine[i] = [math.exp(x - top) / total for x in logs]
                    fit += top + math.log(total)
                fit += smoothing * (sum(math.log(p) for p in fit_prior) + sum(
                    math.log(x) for rows in fit_conf.values() for row in rows for x in row))
                steps += 1
                if last is not None and abs(fit - last) < 1e-7:
                    break
                last = fit
            em = artifact["trace"]["em"]
            checks["em_rerun_matches_reported_iterations"] = len(em) == steps == output.get("iterations", steps)
            checks["em_rerun_matches_posteriors"] = set(mine) == set(post) and all(
                all(math.isclose(a, b, abs_tol=1e-6) for a, b in zip(mine[i], post[i])) for i in post)
            checks["em_rerun_matches_model"] = (
                all(math.isclose(a, b, abs_tol=1e-6) for a, b in zip(fit_prior, prior))
                and set(fit_conf) == set(confusion)
                and all(math.isclose(fit_conf[g][c][j], confusion[g][c][j], abs_tol=1e-6)
                        for g in fit_conf for c in range(k) for j in range(k)))
            if steps == cap and not (len(em) >= 2 and abs(em[-1]["map_objective"] - em[-2]["map_objective"]) < 1e-7):
                dissent.append("EM stopped at its iteration cap; the verifier's own run stopped at the same cap.")
            reliability = [sum(prior[c] * confusion[g][c][c] for c in range(k)) for g in confusion]
            checks["observers_better_than_chance_on_average"] = sum(reliability) / len(reliability) > 1 / k
        dissent.append("Dawid-Skene assumes observers err independently given the true class; correlated error "
                       "outside the declared independence groups is not detected.")
    elif family in ("swarm", "blackbox"):
        # Closed forms written here, independently of greg.cognition.repertoire (review 2026-10-15, M5).
        closed = {"sphere": lambda z: sum(v * v for v in z),
                  "rastrigin": lambda z: 10 * len(z) + sum(v * v - 10 * math.cos(2 * math.pi * v) for v in z),
                  "ackley": lambda z: (-20 * math.exp(-0.2 * math.sqrt(sum(v * v for v in z) / len(z)))
                                       - math.exp(sum(math.cos(2 * math.pi * v) for v in z) / len(z)) + 20 + math.e),
                  # declared with its minimum at the shift: evaluated at z + 1
                  "rosenbrock": lambda z: sum(100 * ((z[i + 1] + 1) - (z[i] + 1) ** 2) ** 2 + (1 - (z[i] + 1)) ** 2
                                              for i in range(len(z) - 1)),
                  "griewank": lambda z: (1 + sum(v * v for v in z) / 4000
                                         - math.prod(math.cos(v / math.sqrt(i + 1)) for i, v in enumerate(z)))}
        shift = [float(v) for v in data["shift"]]
        bounds = [(float(lo), float(hi)) for lo, hi in data["bounds"]]
        budget = int(data["budget"])
        x = output["candidate"]
        checks["candidate_in_bounds"] = len(x) == len(bounds) and all(lo <= v <= hi for v, (lo, hi) in zip(x, bounds))
        checks["independent_fitness"] = (data["function"] in closed and len(x) == len(shift) and math.isclose(
            closed[data["function"]]([a - b for a, b in zip(x, shift)]), output["fitness"], rel_tol=1e-9,
            abs_tol=1e-12))
        checks["evaluation_budget"] = output["evaluations"] <= budget
        trace = artifact.get("trace") or []
        if family == "swarm":                      # the swarm always spends its whole budget
            checks["evaluation_count_matches_method"] = output["evaluations"] == budget
        elif data["function"] in closed and len(shift) == len(bounds):
            # differential evolution may stop early, so no closed form gives its count; it is deterministic from the
            # declared seed, so re-run the declared method on the verifier's own objective (round-2 review, M5)
            from scipy.optimize import differential_evolution
            population = int(data.get("population", 10))
            per_generation = population * len(bounds)
            spent, found = 0, math.inf

            def counted(z):
                nonlocal spent, found
                spent += 1
                y = closed[data["function"]]([a - b for a, b in zip(list(z), shift)])
                found = min(found, y)
                return y
            if 4 <= population <= 50 and budget >= 2 * per_generation:
                differential_evolution(counted, bounds, maxiter=budget // per_generation - 1, popsize=population,
                                       seed=int(data["seed"]), polish=False, tol=0, atol=0, workers=1,
                                       updating="immediate")
                checks["evaluation_count_matches_method"] = output["evaluations"] == spent
                checks["fitness_matches_method"] = math.isclose(found, output["fitness"], rel_tol=1e-9, abs_tol=1e-12)
        if trace:                                  # the last recorded improvement is the reported best
            checks["trace_consistent"] = (math.isclose(trace[-1]["fitness"], output["fitness"], rel_tol=1e-12,
                                                       abs_tol=1e-15)
                                          and trace[-1]["evaluation"] <= output["evaluations"])
        dissent.append("A heuristic search returns the best point it evaluated; no global-optimality certificate.")
    elif proof_class == "genome_certificate":
        # IntelligenceGenome library: the genome's own independent check (never its solve path) plus
        # identity, evidence-type and input bindings of the envelope.
        from .genomes import library
        checks.update(library.check(family, data, output, answer["proof"]))
        dissent.append(f"Evidence type {answer['proof']['evidence_type']}: valid within the genome's native model; "
                       "real-world applicability requires separate outcome evidence.")
        if family == "prove_resolution" and all(checks.values()):
            dissent.extend(empty_proof(data, output, deadline))
    else:
        dissent.append("Typed artifact verified; solver quality and real-world applicability require separate outcome evidence.")
    if family in ("formal", "optimization"):
        requirements = data.get("requirements", [])
        checks["requirement_coverage"] = not requirements or set(requirements) == {c.get("requirement_id") for c in data["constraints"]}
        dissent.append("Formal encoding may omit a material condition. Satisfiability/optimality is conditional on that encoding.")
        if output["solver_status"] in ("UNKNOWN", "MODEL_INVALID"):
            checks["unknown_not_valid"] = answer["formal_validity"] == "UNKNOWN" and answer["status"] != "ANSWER"
        claim, certificate = output["solver_status"], None
        negative = claim in ("UNSAT", "INFEASIBLE")
        if (negative or beyond is not None) and all(checks.values()):
            # A negative claim is checked like a positive one (review: a false INFEASIBLE or UNSAT verified on
            # artifact coherence alone), and an OPTIMAL or FEASIBLE claim gets a certificate rather than the solver's
            # own bound (review V2): any assignment within the bounds and constraints (strictly better than the
            # OPTIMAL objective, or beyond the FEASIBLE bound) refutes.
            certificate = {"claim": claim, **_z3_certificate(
                data, integers=family == "optimization", better_than=beyond,
                sense=(data.get("objective") or {}).get("sense", "max"), deadline=deadline),
                # the formal family's own engine is Z3: its re-check catches a forged or corrupted claim, not a Z3
                # defect
                "independence": "same engine as the solver (Z3), separate encoding and process" if family == "formal"
                else "different engine from the solver (Z3 against CP-SAT)"}
            certificate["binding"] = certificate_binding(data, answer["proof"], claim, beyond)
            # The check is named for what was found, so it exists only when Z3 decided: True when it certified, False
            # when it refuted. NOT_RUN or UNKNOWN found nothing either way: the check is inconclusive (below), the
            # verdict stays structural and the dissent says uncertified, never a pass named as a finding.
            if certificate["status"] in ("CERTIFIED", "REFUTED"):
                checks[OBLIGATIONS[claim] + "_found"] = certificate["status"] == "CERTIFIED"
        if family == "formal" and claim == "UNSAT" and (certificate or {}).get("status") != "REFUTED":
            # The certificate re-checks the whole model. The reported core is a further claim, that these
            # constraints alone contradict each other (and minimally), so it is re-checked on its own; once the
            # model is shown satisfiable every core is too, and the certificate's witness already says so.
            cross["unsat_core"] = _z3_core_check(data, artifact.get("unsat_core") or [], deadline=deadline)
            if cross["unsat_core"]["core_unsat"] is not None:
                checks["unsat_core_recheck"] = cross["unsat_core"]["core_unsat"]
            if cross["unsat_core"]["minimal"] is False:
                dissent.append("The reported unsat core is valid but not minimal: a smaller core exists.")
        settled = certificate["status"] if certificate else None
        why = f"Z3: {certificate.get('reason')}" if certificate else "Z3 did not run"
        violated = [k for k in ("solution_variable_set", "bounded_solution", "constraint_substitution",
                                "integer_domain") if checks.get(k) is False]
        if settled == "REFUTED":
            dissent.append(f"Z3 found an {certificate['question']}: {certificate['witness']}; the " +
                           (f"FEASIBLE claim's bound {artifact['bound']} is false." if claim == "FEASIBLE" else
                            f"{claim} claim is false."))
        elif violated:
            # a solution outside its own model: never a solver-reported optimum or a verified feasible plan (fix
            # review r3: an x+y=10 plan for x+y<=4, claimed OPTIMAL, was called solver-reported)
            dissent.append(f"The {claim} claim is refuted: its solution violates its own model "
                           f"({' and '.join(violated)} failed).")
        elif own_report:
            # its bound or gap contradicts its own solution: neither solver-reported optimality nor a certificate
            dissent.append(f"The {claim} claim is refuted by its own report: {own_report}.")
        elif refuted := [k for k, ok in checks.items() if not ok]:
            dissent.append(f"The {claim} claim is refuted: {' and '.join(refuted)} failed.")
        elif claim == "FEASIBLE":
            dissent.append("FEASIBLE claims a verified feasible assignment only; its optimality is not established, "
                           + (f"and its bound {artifact['bound']} is independently certified: Z3, a different engine "
                              f"from CP-SAT, finds no {certificate['question']}." if settled == "CERTIFIED" else
                              f"and CP-SAT's bound is not independently certified ({why})."))
        elif settled == "CERTIFIED" and family == "optimization":
            dissent.append(f"{claim} independently certified: Z3, a different engine from CP-SAT, finds no "
                           f"{certificate['question']}.")
        elif negative:
            dissent.append("UNSAT/core and INFEASIBLE are solver reports; no independent infeasibility certificate is "
                           "established (" + ("the verifier's Z3 re-check finds no assignment, but Z3 is also the "
                                              "solver's engine" if settled == "CERTIFIED" else
                                              f"the verifier's check was not conclusive; {why}") + ").")
        elif claim == "OPTIMAL":
            dissent.append("Optimality is solver-reported (CP-SAT OPTIMAL; bound equals objective) and not "
                           f"independently certified ({why}).")
        if claim == "UNSAT" and checks.get("unsat_core_recheck"):
            dissent.append("The unsat core was re-checked by a fresh Z3 solver: same engine, so a Z3 defect would be "
                           f"shared ({cross['unsat_core']['status']}).")
    else:
        certificate = None
    if family in NATIVE_QUALIFIED:
        native_checks, native_dissent = _native_numeric_checks(family, data, answer)
        checks.update(native_checks)
        dissent.extend(native_dissent)
    return {"verdict": "REFUTED" if not all(checks.values()) else "STRUCTURALLY_VERIFIED",
            "checks": checks, "dissent": dissent, "artifact_digest": digest(answer["proof"]),
            **({"certificate": certificate} if certificate else {}),
            "cross_checks": cross,
            "inconclusive": sorted([k for k, v in cross.items() if v["core_unsat"] is None]
                                   + ([OBLIGATIONS[certificate["claim"]] + "_found"] if certificate and
                                      certificate["status"] not in ("CERTIFIED", "REFUTED") else [])),
            "independence": "separate verification functions in reviewed Kernel code; no independent external evaluator"}


# The core re-check runs inside the verifier worker after the certificate, so it gets a fixed share of the time and
# never more than the caller's deadline leaves. Running out is "undecided", never a pass or a refutation.
CROSS_CHECK_BUDGET_S = 1.5
MINIMALITY_CAP = 16  # cores larger than this are re-checked but not tested for minimality


def empty_proof(data, output, deadline=None) -> list[str]:
    """A valid proof from premises that contradict each other proves any goal. The proof checker cannot see that;
    asking whether the premises alone can hold does. The empty goal asks exactly this, so it is not remarked on."""
    if output.get("verdict") != "PROVED" or [] in data["goal_clauses"]:
        return []
    from .genomes import formal_b
    premises, _, atoms = formal_b._tp_input(data)
    seconds = CROSS_CHECK_BUDGET_S if deadline is None else min(CROSS_CHECK_BUDGET_S, deadline - time.monotonic())
    contradictory = None
    if seconds * 1000 >= Z3_MIN_TIMEOUT_MS:
        try:
            [contradictory], _ = formal_b._z3_entailment(premises, [[]], atoms, seconds)
        except ImportError:
            pass
    if contradictory is None:
        return ["Whether the premises contradict each other was not established; if they do, the proof is empty."]
    return ["The premises contradict each other: they prove any goal, so this proof does not support this one."
            ] if contradictory else []


def _remaining_ms(deadline):
    left = int((deadline - time.monotonic()) * 1000)
    return left if left >= Z3_MIN_TIMEOUT_MS else None   # a timeout of 0 is no limit to Z3


def _z3_core_check(data, core, budget_s=CROSS_CHECK_BUDGET_S, deadline=None):
    """Re-check a reported unsat core with a fresh solver (and Z3 context), then test it for minimality."""
    end = time.monotonic() + budget_s
    deadline = end if deadline is None else min(end, deadline)
    try:
        import z3
    except ImportError:
        return {"core_unsat": None, "minimal": None, "status": "engine unavailable"}

    def check(indices):
        left = _remaining_ms(deadline)
        if left is None:
            return None
        ctx = z3.Context()
        solver = z3.Solver(ctx=ctx)
        solver.set("timeout", left)
        vs = {n: z3.Real(n, ctx) for n in data["variables"]}
        for n, (lo, hi) in data["variables"].items():
            solver.add(vs[n] >= z3.RealVal(str(lo), ctx), vs[n] <= z3.RealVal(str(hi), ctx))
        for i in indices:
            c = data["constraints"][i]
            lhs = (z3.Sum([z3.RealVal(str(co), ctx) * vs[n] for n, co in c["coefficients"].items()])
                   if c["coefficients"] else z3.RealVal(0, ctx))
            try:
                solver.add(_holds(c["op"], lhs, z3.RealVal(str(c["rhs"]), ctx)))
            except KeyError:
                return None  # an operator this re-check cannot pose is undecided, never a crash
        return _status(z3, solver.check())

    try:
        indices = sorted({int(str(name).removeprefix("constraint_")) for name in core})
    except ValueError:
        return {"core_unsat": False, "minimal": None, "status": "core names do not identify constraints"}
    if not indices or any(not 0 <= i < len(data["constraints"]) for i in indices):
        return {"core_unsat": False, "minimal": None, "status": "core is empty or names unknown constraints"}
    whole = check(indices)
    if whole != "unsat":
        return {"core_unsat": None if whole is None else False, "minimal": None,
                "status": "core re-check undecided" if whole is None else "the reported core is satisfiable"}
    if len(indices) > MINIMALITY_CAP:
        return {"core_unsat": True, "minimal": None,
                "status": f"re-checked; minimality not tested (core of {len(indices)} exceeds {MINIMALITY_CAP})"}
    drops = []
    for i in indices:
        drops.append(check([j for j in indices if j != i]))
        if drops[-1] == "unsat":
            break  # one removable member already proves a smaller core exists
    minimal = False if "unsat" in drops else None if None in drops else True
    return {"core_unsat": True, "minimal": minimal,
            "status": ("re-checked; minimal" if minimal else "re-checked; minimality undecided" if minimal is None
                       else "re-checked; not minimal (a smaller core exists)")}


def _status(z3, result):
    return "sat" if result == z3.sat else "unsat" if result == z3.unsat else None


def metaconsensus(receipts):
    """Preserve epistemic jurisdiction and minority objections; never majority-vote truth."""
    by_class, by_question = {}, {}
    for receipt in receipts:
        by_class.setdefault(receipt["epistemic_class"], []).append(receipt)
        by_question.setdefault((receipt["problem_id"], receipt["epistemic_class"]), []).append(receipt)
    conflicts = [{"problem_id": pid, "epistemic_class": cls} for (pid, cls), rows in by_question.items()
                 if len({digest(r.get("output")) for r in rows if r["abstention_state"] == "NONE"}) > 1]
    human = any(r["epistemic_class"] in ("normative", "legal", "institutional_acceptance") for r in receipts)
    abstained = any(r["abstention_state"] != "NONE" for r in receipts)
    return {"state": "HUMAN_REVIEW_REQUIRED" if human else "CONFLICT" if conflicts else "ABSTAIN" if abstained else "RECOMMENDATION_ONLY",
            "conflicting_questions": conflicts, "conflicting_classes": sorted({c["epistemic_class"] for c in conflicts}),
            "jurisdictions": {cls: [r["receipt_id"] for r in rows] for cls, rows in by_class.items()},
            "questions": [{"problem_id": r["problem_id"], "method": r["method"], "epistemic_class": r["epistemic_class"],
                           "assumptions": r["assumptions"], "proof_type": r["proof_type"],
                           "missing_information": r["missing_information"], "dominance": "not inferred across different questions or classes"}
                          for r in receipts],
            "dissent": [r["strongest_counterargument"] for r in receipts], "authority_created": False}


check_vacuous_premises = empty_proof


def scan_prompt_injection(text: str) -> list[dict]:
    """Model-free prompt-injection scan reusing cortex.organs.adversarial._INJECTION."""
    if not isinstance(text, str) or not text:
        return []
    hits = []
    for match in CORTEX_PROMPT_INJECTION_RE.finditer(text):
        hits.append({
            "severity": "major",
            "kind": "prompt_injection_in_source",
            "detail": f"untrusted text contains instruction-like span {match.group(0)!r}",
            "span": [match.start(), match.end()],
        })
    return hits


def stamp_correlated_model_family(
    verifier_report: dict,
    *,
    distinct_model_families: int,
    model_families: list[str] | tuple[str, ...] = (),
    origin: str = "dual_channel_llm",
) -> dict:
    """Stamp correlated_model_family honesty marker when fewer than 2 distinct model families ran.

    Per 1A-Anonymized: Tier-0 exact deterministic grammar bypasses the correlated-LLM stamp
    because no neural model participated.
    """
    out = dict(verifier_report)
    findings = list(out.get("findings", []))
    independence = dict(out.get("independence", {}))
    shared = dict(out.get("shared_dependencies", {}))
    if origin != "deterministic_grammar" and distinct_model_families < 2:
        finding = {
            "severity": "major",
            "kind": "correlated_model_family",
            "detail": (
                f"distinct_model_families={distinct_model_families} (< 2); "
                f"agreement across families {list(model_families)} is not fault-independent"
            ),
            "target": None,
        }
        if not any(f.get("kind") == "correlated_model_family" for f in findings):
            findings.append(finding)
        shared["correlated_model_family"] = list(model_families) or ["unknown"]
        independence["correlated_model_family"] = True
        independence["distinct_model_families"] = distinct_model_families
    else:
        independence["correlated_model_family"] = False
        independence["distinct_model_families"] = distinct_model_families
    out["findings"] = findings
    out["independence"] = independence
    out["shared_dependencies"] = shared
    return out


def verify_unified(
    *,
    problem=None,
    geometry=None,
    results: list | None = None,
    proposed_disposition: str = "abstain",
    gate_reports=None,
    ranking=None,
    protection=None,
    native_args: dict | None = None,
    distinct_model_families: int | None = None,
    model_families: list[str] | tuple[str, ...] = (),
    origin: str = "deterministic_grammar",
) -> dict:
    """Single unified verification entrypoint over cortex.organs.adversarial and native verify()."""
    if problem is not None and geometry is not None:
        report = verify_cortex_results(
            problem,
            geometry,
            list(results or []),
            proposed_disposition=proposed_disposition,
            gate_reports=gate_reports,
            ranking=ranking,
            protection=protection,
        )
    elif native_args is not None:
        native = verify(
            native_args["family"],
            native_args["data"],
            native_args["answer"],
            native_args["proof_class"],
            deadline=native_args.get("deadline"),
        )
        findings = [
            {"severity": "critical", "kind": "native_check_failed", "detail": name, "target": native_args["family"]}
            for name, ok in native["checks"].items()
            if not ok
        ]
        report = {
            "proof_class": "verifier_findings",
            "verifier": "greg.cognition.verification",
            "findings": findings,
            "blocking": native["verdict"] == "REFUTED",
            "independence": {"note": native["independence"]},
            "native_result": native,
        }
    else:
        raise CognitionError("verify_unified requires either (problem, geometry) or native_args")

    if distinct_model_families is not None:
        report = stamp_correlated_model_family(
            report,
            distinct_model_families=distinct_model_families,
            model_families=model_families,
            origin=origin,
        )
    return report

