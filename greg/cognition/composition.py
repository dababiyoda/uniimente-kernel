"""P6 cognitive composition: typed chains of cortex intelligences, routed by problem geometry.

A composite problem names what it knows (an estimation model, causal studies, a formal model with
typed parameter slots). The router recognises which recipe the geometry calls for; each stage is an
ordinary cortex request through ``cognition.reason`` (the same bounded, network-isolated worker,
verifier and receipt), and a typed translation step carries one stage's verified answer into the next
stage's model. Nothing here is a new solver or a new authority:

    composite problem
      -> route(payload)                       geometry -> recipe (or none: no composition)
      -> stage 1..k (cortex receipts)          estimate / identify
      -> translate                             {"$param": "<stage>.<field>"} -> number (typed,
                                               rounded as declared; any failure is recorded)
      -> final stage (cortex receipt)          optimize, certified by the cortex as usual
      -> composition receipt                   stage receipt ids, bindings, failures, latency

A stage that abstains, a translation that fails, or a chain that exceeds its latency budget makes
the composition abstain; the receipt says which. ``recipe`` in the request pins one chain (a static
composition); without it the geometry router chooses.

Recipes live in ``RECIPES``; each declares the payload keys that identify its geometry. A recipe is
eligible only when exactly its geometry is present, so two recipes never claim the same problem.
When no single recipe fits, ``derive`` builds the chain by dataflow from typed stage signatures
(``PRODUCERS``): every ``$param`` root in the formal template must be produced by a stage whose input
the payload carries (for example estimate + identify -> optimize, which no recipe lists). A root
without a producer makes the composition abstain; nothing is guessed.

0.2 (P6 v2, INTENT-20261007-POLYINTELLIGENCE-MIND-CONTINUATION) adds three recipes whose stages run on
the operation path of the same ``cognition.reason`` (isolated worker, independent verifier,
CognitiveReceipt per stage; families from the executable IntelligenceGenome library):

* ``graph_then_allocate``    compile_capacity_expansion -> optimize (CP-SAT) -> max_flow on the
                             reinforced network, an independent graph intelligence that must reproduce
                             the optimiser's claimed flow (a cross-intelligence translation check);
* ``bayes_then_voi``         beta_update -> preposterior_scenarios -> value_of_information -> act
                             (pilot, launch or abandon: next-best test selection);
* ``forecast_then_allocate`` forecast_distribution per product -> compile_newsvendor per week ->
                             optimize (sample-average approximation under a shared capacity).

v1's two recipes execute exactly as before.

0.3 (P6 v3) adds ``forecast_then_staff``: forecast_distribution per arrival block at the critical
fractile q* = 1 - c/P of a staffing cost (c per agent, P per agent short of the Erlang requirement at the
realised rate) -> erlang_c_staffing on that rate. Because the Erlang requirement rises monotonically with
the arrival rate, staffing to the q* forecast quantile is the expected-cost minimiser under the
predictive distribution; neither intelligence can produce it alone (the forecaster has no queueing model,
the queueing model has no predictive distribution).

0.4 (P6 v5) adds ``track_then_staff``, the first recipe whose first stage is a Layer 1 (basal) genome:
kalman_track follows today's demand multiplier z_j = N_j / plan_j against a standing plan (the observed blocks
whose plan is at least half the day's mean plan; fewer than 3 such blocks abstains), and the q* = 1 - c/P
quantile of the predicted multiplier, m = position + z(q*) sqrt(position variance + r), scales the plan of the
decision block into an arrival rate -> erlang_c_staffing at that rate. The tracker has no queueing model; the
queueing model has no view of how today departs from the plan. An observed count may be null: a block with no
observation (for example the local hour that does not exist when daylight saving time starts) gives no measurement,
never a zero. The staffing plan's own numbers (block length, agent cost, shortage penalty) are checked before any
stage runs, and a critical fractile that rounds to 0 or 1 is refused: both staffing recipes share that check.

0.5 (P6 v7) adds ``forecast_then_pack``, the first recipe on GREG's own operating data: the jobs of one CI run are
laid onto K runners so the run finishes as early as possible. forecast_distribution gives each job's duration at a
declared quantile from that job's own history; bin_packing_min_bins then finds, by integer bisection over the
runner capacity, the smallest capacity whose jobs fit on K runners, and the packing at that capacity is the plan.
The forecaster has no notion of runners; the packer has no notion of what a job will take. Every packing the chain
accepts is re-checked here (each job exactly once, no runner over the capacity, at most K runners), and a probe that
CP-SAT cannot decide makes the chain abstain rather than guess.
"""
from __future__ import annotations

import copy
import math
from statistics import NormalDist, fmean
import time

from .contracts import CognitionError, canonical, digest, strict_data

SCHEMA = "greg-composition/0.5"
MAX_REQUEST_BYTES = 192 * 1024
DECL = {"consequence_class": "read_only", "reversibility": "reversible"}

RECIPES = {
    # Fermi estimate -> robust optimisation: the optimiser's demand slot takes an estimate quantile.
    # ``stage_classes``: the epistemic class of each problem-path stage (a cortex organ, not a catalogued
    # operation), so a declared geometry is checked against the recipe as against any operation.
    "estimate_then_optimize": {"requires": ("estimation_model", "formal_template"),
                               "stages": ("estimate", "optimize"), "stage_classes": ("estimate", "optimization")},
    # Causal identification of each intervention -> allocation over the identified effects.
    "identify_then_optimize": {"requires": ("causal_studies", "formal_template"),
                               "stages": ("identify", "optimize"), "stage_classes": ("causal", "optimization")},
    # Graph bottleneck structure -> integer allocation; graph intelligence re-checks the answer.
    "graph_then_allocate": {"requires": ("capacity_network",),
                            "stages": ("compile", "optimize", "cross_check"),
                            "operations": ("compile_capacity_expansion", "optimize", "max_flow")},
    # Bayesian posterior -> preposterior analysis -> value of information -> next action.
    "bayes_then_voi": {"requires": ("beta_evidence", "pilot_option"),
                       "stages": ("posterior", "preposterior", "value_of_information", "act"),
                       "operations": ("beta_update", "preposterior_scenarios", "value_of_information")},
    # Calibrated predictive distribution -> SAA newsvendor allocation under shared capacity.
    "forecast_then_allocate": {"requires": ("demand_histories", "newsvendor"),
                               "stages": ("forecast", "compile", "optimize"),
                               "operations": ("forecast_distribution", "compile_newsvendor", "optimize")},
    # Predictive arrival distribution -> critical-fractile rate -> Erlang C staffing per block.
    "forecast_then_staff": {"requires": ("arrival_histories", "staffing"),
                            "stages": ("forecast", "staff"),
                            "operations": ("forecast_distribution", "erlang_c_staffing")},
    # Basal tracker of today's multiplier against a standing plan -> critical-fractile rate -> Erlang C staffing.
    "track_then_staff": {"requires": ("observed_today", "standing_plan", "staffing"),
                         "stages": ("track", "staff"),
                         "operations": ("kalman_track", "erlang_c_staffing")},
    # Per-job duration quantile -> fewest-makespan assignment of one run's jobs to K runners (capacity bisection
    # over one-dimensional bin packing).
    "forecast_then_pack": {"requires": ("job_histories", "runners"),
                           "stages": ("forecast", "pack"),
                           "operations": ("forecast_distribution", "bin_packing_min_bins")},
}
OPERATION_STAGE_LATENCY_S = 20.0


# Typed stage signatures: what each stage needs from the payload and which template root it produces.
# A chain absent from RECIPES is derived from these by dataflow (the template's ``$param`` roots).
PRODUCERS = {"estimate": ("estimate", "estimation_model"), "effect": ("identify", "causal_studies")}
STAGE_ORDER = ("estimate", "identify")


def matching(payload: dict) -> list[str]:
    """Every recipe whose required inputs the payload carries."""
    keys = set(payload)
    return [name for name, r in RECIPES.items() if set(r["requires"]) <= keys]


def route(payload: dict) -> str | None:
    """The recipe whose geometry the payload has, or None when no single recipe fits."""
    matches = matching(payload)
    return matches[0] if len(matches) == 1 else None


def _reads(recipe: str) -> set:
    """Payload keys a recipe reads (its required inputs plus every ``payload[...]``/``payload.get(...)`` key in its
    operation function), so a receipt can name what the chain never consumed."""
    import ast
    import inspect
    keys = set(RECIPES.get(recipe, {}).get("requires", ()))
    fn = OPERATION_RECIPES.get(recipe)
    if fn is not None:
        for node in ast.walk(ast.parse(inspect.getsource(fn))):
            if isinstance(node, ast.Subscript) and getattr(node.value, "id", None) == "payload" \
                    and isinstance(node.slice, ast.Constant):
                keys.add(node.slice.value)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" \
                    and getattr(node.func.value, "id", None) == "payload" and node.args \
                    and isinstance(node.args[0], ast.Constant):
                keys.add(node.args[0].value)
    return keys


def _roots(template, out: set) -> set:
    if isinstance(template, dict) and "$param" in template:
        out.add(str(template["$param"]).split(".", 1)[0])
    elif isinstance(template, dict):
        for v in template.values():
            _roots(v, out)
    elif isinstance(template, list):
        for v in template:
            _roots(v, out)
    return out


def derive(payload: dict) -> tuple[str, ...] | None:
    """Derive a chain by dataflow when no single recipe fits: every ``$param`` root the formal template
    references must be produced by a stage whose input the payload carries. None when any root has no
    producer (the composition abstains rather than guessing)."""
    if not isinstance(payload.get("formal_template"), dict):
        return None
    roots = _roots(payload["formal_template"], set())
    if not roots or any(r not in PRODUCERS or PRODUCERS[r][1] not in payload for r in roots):
        return None
    needed = {PRODUCERS[r][0] for r in roots}
    return tuple(stage for stage in STAGE_ORDER if stage in needed) + ("optimize",)


def derived_inputs(payload: dict) -> set:
    """The payload keys a derived chain consumes: each producer stage's input and the formal template."""
    if not isinstance(payload.get("formal_template"), dict):
        return set()
    roots = _roots(payload["formal_template"], set())
    return {PRODUCERS[r][1] for r in roots if r in PRODUCERS} | {"formal_template"}


class TranslationError(CognitionError):
    """A stage's answer could not be carried into the next stage's model."""


def _lookup(values: dict, path: str):
    node = values
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            raise TranslationError(f"no value at {path}")
        node = node[part]
    if isinstance(node, bool) or not isinstance(node, (int, float)) or not math.isfinite(node):
        raise TranslationError(f"{path} is not a finite number")
    return float(node)


def substitute(template, values: dict, bindings: list):
    """Replace every {"$param": path, "scale": s, "round": r} node with a number."""
    if isinstance(template, dict) and "$param" in template:
        if set(template) - {"$param", "scale", "round"}:
            raise TranslationError("a parameter slot takes $param, scale and round only")
        value = _lookup(values, template["$param"]) * float(template.get("scale", 1))
        rounding = template.get("round", "ceil")
        if rounding == "ceil":
            out = int(math.ceil(value - 1e-9))
        elif rounding == "floor":
            out = int(math.floor(value + 1e-9))
        elif rounding == "nearest":
            out = int(round(value))
        else:
            raise TranslationError(f"unknown rounding {rounding!r}")
        bindings.append({"slot": template["$param"], "value": value, "scale": template.get("scale", 1),
                         "round": rounding, "bound": out})
        return out
    if isinstance(template, dict):
        return {k: substitute(v, values, bindings) for k, v in template.items()}
    if isinstance(template, list):
        return [substitute(v, values, bindings) for v in template]
    return template


def _stage(reason, pid: str, question: str, payload: dict, *, registry, journal, model_config, **window) -> dict:
    receipt = reason({"problem_id": pid[:128], "problem": {"question": question, "payload": payload}},
                     registry=registry, journal=journal, model_config=model_config, **window)
    return receipt


def _summary(name: str, receipt: dict) -> dict:
    output = receipt.get("output") or {}
    return {"stage": name, "receipt_id": receipt["receipt_id"], "method": receipt["method"],
            "abstention_state": receipt["abstention_state"], "answer": output.get("answer"),
            "state": output.get("state"), "latency_s": round(receipt["latency"], 4),
            "counterargument": receipt.get("strongest_counterargument")}


def _operation(reason, pid: str, operation: str, data: dict, *, registry, journal, model_config, **window) -> dict:
    """One operation-path stage on the same canonical cognition (isolated worker + independent verifier).
    ``window`` carries the caller's grant window and the chain's shared deadline into the stage."""
    return reason({"problem_id": pid[:128], "operation": operation, "data": data,
                   "geometry": {"latency_limit": OPERATION_STAGE_LATENCY_S}},
                  registry=registry, journal=journal, model_config=model_config, **window)


def _op_summary(name: str, receipt: dict) -> dict:
    output = receipt.get("output")
    status = output.get("solver_status") if isinstance(output, dict) else None
    return {"stage": name, "receipt_id": receipt["receipt_id"], "method": receipt["method"],
            "abstention_state": receipt["abstention_state"], **({"solver_status": status} if status else {}),
            "verifier": (receipt.get("evaluator_result") or {}).get("verdict"),
            "latency_s": round(receipt["latency"], 4), "counterargument": receipt.get("strongest_counterargument")}


# The forecaster both forecast recipes bind (solver.forecast.damped_trend_quantiles) declares "strong seasonality" a
# counterindication and "seasonality is not modelled" a known failure mode; nothing checked either at runtime, so a
# history with an exact weekly pattern answered with an order labelled "proven" (delegated rehearsal 2026-11-22, task B,
# #358 RESULTS.md). The screen is classical additive decomposition: a centred moving average of length m removes the
# trend, the mean detrended value at each phase is the seasonal index, and the strength of a period m is
# F_S = 1 - Var(remainder) / Var(seasonal + remainder) (Wang, Smith & Hyndman 2006), adjusted for the m - 1 phase
# means fitted, as R^2 is adjusted, so a period with few cycles per phase does not read as seasonal by chance. It is
# computed for every period that fits three full cycles in the forecaster's fit window; the strongest is kept.
# Calibration on the forecaster's own M4 Weekly admission series (241; the 118 reserved Micro/Industry series are
# excluded; 13-week test horizon): at F_S >= 0.9 the forecaster's point forecast was worse than repeating the last
# cycle on 12 of 16 series, against 51 of 225 below the limit. The limit is not confirmed out of sample: the
# development exploration also read the reserved series' outcomes, and only 2 of them cross the limit (1 worse).
# Evidence: tests/unit/test_greg_chain_counterindication.py.
SEASONAL_LIMIT = 0.9
SEASONAL_WINDOW = 260               # the forecaster's fit window: the screen reads what the forecaster would fit
SEASONAL_MAX_PERIOD = 52


def _variance(xs: list) -> float:
    mu = fmean(xs)
    return fmean([(x - mu) ** 2 for x in xs])


def _seasonal_strength_at(y: list, m: int) -> float:
    n, half = len(y), m // 2
    detrended = []
    for i in range(half, n - half):
        window = y[i - half:i + half + 1]
        trend = fmean(window) if m % 2 else (0.5 * window[0] + sum(window[1:-1]) + 0.5 * window[-1]) / m
        detrended.append((i, y[i] - trend))
    phases: dict = {}
    for i, v in detrended:
        phases.setdefault(i % m, []).append(v)
    index = {p: fmean(v) for p, v in phases.items()}
    centre = fmean(index.values())
    seasonal_plus_remainder = [v for _, v in detrended]
    remainder = [v - (index[i % m] - centre) for i, v in detrended]
    total, k = _variance(seasonal_plus_remainder), len(detrended)
    if total <= 0 or k <= m:
        return 0.0
    # adjusted for the m - 1 phase means fitted: with few cycles per phase, noise alone explains about (m - 1) / k
    return max(0.0, 1.0 - (_variance(remainder) / total) * (k - 1) / (k - m))


def seasonality(history) -> tuple[int, float] | None:
    """The strongest seasonal period of ``history`` and its strength F_S, or None when the history is not a list of
    finite numbers or too short for one period of three cycles (the forecaster then judges the input itself)."""
    if not isinstance(history, list) or not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                                                and math.isfinite(v) for v in history):
        return None
    y = [float(v) for v in history[-SEASONAL_WINDOW:]]
    periods = range(2, min(SEASONAL_MAX_PERIOD, len(y) // 3) + 1)
    if not periods:
        return None
    return max(((m, _seasonal_strength_at(y, m)) for m in periods), key=lambda t: (t[1], -t[0]))


def _counterindicated(name: str, history, receipt: dict) -> str | None:
    """Screen one history against the forecaster's declared counterindication; record the screen in the receipt's
    ``screens`` (not ``stages``: a screen runs no cortex request and has no receipt) and return the abstention reason
    when it applies."""
    found = seasonality(history)
    if found is None:
        return None
    period, strength = found
    receipt.setdefault("screens", []).append({"input": name, "check": "strong seasonality (forecaster counterindication)",
                              "period": period, "strength": round(strength, 4), "limit": SEASONAL_LIMIT,
                              "counterindicated": strength >= SEASONAL_LIMIT})
    if strength >= SEASONAL_LIMIT:
        return (f"forecast {name}: COUNTERINDICATED strong seasonality (period {period}, strength {strength:.2f} >= "
                f"{SEASONAL_LIMIT}); the forecaster does not model seasonality")
    return None


def _answered(receipt: dict) -> bool:
    return receipt["abstention_state"] == "NONE" and isinstance(receipt.get("output"), dict)


# What an optimize stage's answer proves, weakest first, in the words of what was checked (review V2): "proven" only
# when the independent verifier's certificate held (Z3, a different engine, finds no strictly better assignment).
OPTIMALITY = ("unproven (feasible plan; the optimiser stopped before proving it optimal)",
              "solver-reported (CP-SAT OPTIMAL; bound equals objective); not independently certified", "proven")


def _certified(solved: dict, model: dict) -> bool:
    # A certificate counts only for this stage's own claim (its solver status), on this model, for this receipt's
    # proof artifact, from the current verifier (verification.certified_for): a CERTIFIED status alone may belong to
    # another problem, another answer or another claim.
    from .verification import certified_for
    claim = (solved.get("output") or {}).get("solver_status")
    return certified_for(solved.get("evaluator_result"), model, solved.get("proof_artifact"), claim)


def _optimality(solved: dict, model: dict) -> str:
    status = (solved.get("output") or {}).get("solver_status")
    return OPTIMALITY[0] if status != "OPTIMAL" else OPTIMALITY[2] if _certified(solved, model) else OPTIMALITY[1]


def _graph_then_allocate(payload, pid, kw, receipt, finish):
    from .cortex import reason
    network = payload["capacity_network"]
    compiled = _operation(reason, f"{pid}/compile", "compile_capacity_expansion", network, **kw)
    receipt["stages"].append(_op_summary("compile", compiled))
    if not _answered(compiled):
        return finish("STAGE_ABSTAINED", f"compile: {compiled['abstention_state']}")
    model, decode = compiled["output"]["model"], compiled["output"]["decode"]
    solved = _operation(reason, f"{pid}/optimize", "optimize", model, **kw)
    receipt["stages"].append(_op_summary("optimize", solved))
    out = solved.get("output") or {}
    if not _answered(solved) or out.get("solver_status") not in ("OPTIMAL", "FEASIBLE"):
        return finish("STAGE_ABSTAINED", f"optimize: {solved['abstention_state']} {out.get('solver_status')}")
    increments = {decode[x]: v for x, v in out["solution"].items() if x in decode}
    receipt["bindings"].append({"slot": "optimize.solution -> increments", "bound": len(increments)})
    reinforced = {"edges": [[u, v, c + increments.get(f"{u}->{v}", 0)] for u, v, c in network["edges"]],
                  "source": network["source"], "sink": network["sink"]}
    check = _operation(reason, f"{pid}/cross-check", "max_flow", reinforced, **kw)
    receipt["stages"].append(_op_summary("cross_check", check))
    if not _answered(check):
        return finish("STAGE_ABSTAINED", f"cross_check: {check['abstention_state']}")
    claimed = int(round(out["objective_value"]))
    if check["output"]["value"] != claimed:
        receipt["translation_failures"].append(f"optimiser claimed flow {claimed}; max-flow organ found "
                                               f"{check['output']['value']}")
        return finish("TRANSLATION_FAILED", "cross-intelligence flow check disagreed")
    # the composition's certificate is the optimiser's, as strong as its verifier made it: OPTIMAL is proven only
    # when the independent certificate held; FEASIBLE is a feasible plan whose flow the cross-check confirms. The
    # gap is measured from the claimed flow (the solution's exact objective, which the verifier recomputed) to the
    # bound the certificate held for (Z3 finds no assignment beyond it; an OPTIMAL claim's bound is its objective),
    # never copied from the proof artifact (fix review r3: a bound and a gap each checked to 1/2 stacked, so a plan 1
    # short answered with gap 0.02). Without the certificate the gap is only the solver's word, so it is omitted
    # (None), never reported as if verified (review r2: a FEASIBLE plan 5 short with a forged bound answered 0.0).
    gap = float(abs(claimed - solved["evaluator_result"]["certificate"]["bound"])) if _certified(solved, model) \
        else None
    return finish("ANSWERED", None, {"increments": increments, "flow_value": claimed,
                                     "control_points": check["output"]["cut_edges"],
                                     "solver_status": out["solver_status"], "optimality_gap": gap,
                                     "optimality": _optimality(solved, model)})


def _bayes_then_voi(payload, pid, kw, receipt, finish):
    from .cortex import reason
    evidence, pilot = payload["beta_evidence"], payload["pilot_option"]
    model = payload.get("decision_model")
    if not isinstance(model, dict):
        raise CognitionError("bayes_then_voi needs a decision_model (customers, value_per_success, fixed_cost)")
    posterior = _operation(reason, f"{pid}/posterior", "beta_update", evidence, **kw)
    receipt["stages"].append(_op_summary("posterior", posterior))
    if not _answered(posterior):
        return finish("STAGE_ABSTAINED", f"posterior: {posterior['abstention_state']}")
    a, b = posterior["output"]["alpha"], posterior["output"]["beta"]
    receipt["bindings"].append({"slot": "posterior.alpha,beta -> preposterior", "bound": [a, b]})
    pre = _operation(reason, f"{pid}/preposterior", "preposterior_scenarios",
                     {"alpha": a, "beta": b, **pilot, **model}, **kw)
    receipt["stages"].append(_op_summary("preposterior", pre))
    if not _answered(pre):
        return finish("STAGE_ABSTAINED", f"preposterior: {pre['abstention_state']}")
    scenarios = pre["output"]
    voi = _operation(reason, f"{pid}/voi", "value_of_information",
                     {k: scenarios[k] for k in ("posterior_scenarios", "prior_best_value", "cost")}, **kw)
    receipt["stages"].append(_op_summary("value_of_information", voi))
    if not _answered(voi):
        return finish("STAGE_ABSTAINED", f"value_of_information: {voi['abstention_state']}")
    action = "pilot" if voi["output"]["acquire"] else scenarios["act_now"]
    return finish("ANSWERED", None, {"action": action, "net_value_of_information": voi["output"]["net_value"],
                                     "posterior_mean": posterior["output"]["mean"]})


def _forecast_then_allocate(payload, pid, kw, receipt, finish):
    from .cortex import reason
    products, plan = payload["demand_histories"], payload["newsvendor"]
    if not isinstance(products, list) or not 1 <= len(products) <= 3 or not isinstance(plan, dict):
        raise CognitionError("forecast_then_allocate takes 1-3 demand histories and a newsvendor plan")
    weeks, count = int(plan.get("weeks", 1)), int(plan.get("scenarios", 10))
    if not 1 <= weeks <= 8 or not 2 <= count <= 10:
        raise CognitionError("1-8 weeks and 2-10 scenarios")
    levels = [round((j + 0.5) / count, 6) for j in range(count)]
    paths = []
    for p in products:
        if (why := _counterindicated(str(p.get("name")), p.get("history"), receipt)) is not None:
            return finish("STAGE_ABSTAINED", why)
        f = _operation(reason, f"{pid}/forecast-{p['name']}", "forecast_distribution",
                       {"history": p["history"], "horizon": weeks, "levels": levels}, **kw)
        receipt["stages"].append(_op_summary(f"forecast:{p['name']}", f))
        if not _answered(f):
            return finish("STAGE_ABSTAINED", f"forecast {p['name']}: {f['abstention_state']}")
        paths.append(f["output"]["quantiles"])
    allocation, weekly = [], []
    for t in range(weeks):
        data = {"capacity": plan["capacity"],
                "products": [{"name": p["name"], "over_cost": p["over_cost"], "under_cost": p["under_cost"],
                              "scenarios": [paths[i][f"{q:g}"][t] for q in levels]}
                             for i, p in enumerate(products)]}
        receipt["bindings"].append({"slot": f"forecast quantiles week {t + 1} -> scenarios", "bound": count})
        compiled = _operation(reason, f"{pid}/compile-{t}", "compile_newsvendor", data, **kw)
        receipt["stages"].append(_op_summary(f"compile:{t + 1}", compiled))
        if not _answered(compiled):
            return finish("STAGE_ABSTAINED", f"compile week {t + 1}: {compiled['abstention_state']}")
        solved = _operation(reason, f"{pid}/optimize-{t}", "optimize", compiled["output"]["model"], **kw)
        receipt["stages"].append(_op_summary(f"optimize:{t + 1}", solved))
        out = solved.get("output") or {}
        if not _answered(solved) or out.get("solver_status") not in ("OPTIMAL", "FEASIBLE"):
            return finish("STAGE_ABSTAINED", f"optimize week {t + 1}: {out.get('solver_status')}")
        allocation.append([out["solution"][f"q{i}"] for i in range(len(products))])
        weekly.append((solved, compiled["output"]["model"]))
    # each week's solver status and the weakest week's certificate strength, as graph_then_allocate reports its one
    # (review V3): the plan is proven only when every week's is
    return finish("ANSWERED", None, {"plan": allocation, "products": [p["name"] for p in products],
                                     "solver_status": [solved["output"]["solver_status"] for solved, _ in weekly],
                                     "optimality": min((_optimality(solved, model) for solved, model in weekly),
                                                       key=OPTIMALITY.index)})


def _real(x, name) -> float:
    """A finite real number given as a JSON number: never a bool, a string or a non-finite float."""
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
        raise CognitionError(f"{name} must be a finite number")
    return float(x)


def staffing_quantile(plan: dict) -> float:
    """Critical fractile of the staffing cost: agent cost c, shortage penalty P per missing agent (P > c).

    The fractile is rounded to 6 decimals, and a rounded fractile of 0 or 1 is refused: no normal quantile exists
    there, so a penalty barely above the agent cost or vastly above it is not a staffing plan GREG can price."""
    c, penalty = _real(plan["agent_cost"], "agent_cost"), _real(plan["shortage_penalty"], "shortage_penalty")
    if not (c > 0 and penalty > c):
        raise CognitionError("staffing needs agent_cost > 0 and shortage_penalty > agent_cost")
    level = round(1.0 - c / penalty, 6)
    if not 0.0 < level < 1.0:
        raise CognitionError(f"the critical fractile 1 - agent_cost / shortage_penalty rounds to {level:g}; it must "
                             "lie strictly between 0 and 1")
    return level


STAFF_KEYS = {"block_seconds", "mean_service_time", "target_wait", "max_wait_probability", "agent_cost",
              "shortage_penalty"}


def staffing_plan(plan, recipe: str) -> tuple[float, float]:
    """(block seconds, critical fractile) of a staffing plan, checked before any stage runs (shared by
    ``forecast_then_staff`` and ``track_then_staff``): exactly ``STAFF_KEYS``, a block length that is a finite
    number above 0, and a fractile strictly between 0 and 1. The service time, waiting target and waiting
    probability are the Erlang genome's own inputs and are checked by its contract."""
    if not isinstance(plan, dict) or set(plan) != STAFF_KEYS:
        raise CognitionError(f"{recipe} takes a staffing plan with exactly {sorted(STAFF_KEYS)}")
    seconds = _real(plan["block_seconds"], "block_seconds")
    if not seconds > 0:
        raise CognitionError("block_seconds must be above 0")
    return seconds, staffing_quantile(plan)


def _forecast_then_staff(payload, pid, kw, receipt, finish):
    from .cortex import reason
    blocks, plan = payload["arrival_histories"], payload["staffing"]
    if (not isinstance(blocks, list) or not 1 <= len(blocks) <= 48 or not isinstance(plan, dict)
            or set(plan) != STAFF_KEYS or not all(isinstance(b, dict) and set(b) == {"block", "history"}
                                                 for b in blocks)):
        raise CognitionError("forecast_then_staff takes 1-48 {block, history} arrival histories and a staffing "
                             f"plan with exactly {sorted(STAFF_KEYS)}")
    block_seconds, level = staffing_plan(plan, "forecast_then_staff")
    receipt["bindings"].append({"slot": "staffing costs -> critical fractile", "bound": level})
    agents = []
    for b in blocks:
        if (why := _counterindicated(str(b["block"]), b["history"], receipt)) is not None:
            return finish("STAGE_ABSTAINED", why)
        f = _operation(reason, f"{pid}/forecast-{b['block']}", "forecast_distribution",
                       {"history": b["history"], "horizon": 1, "levels": [level]}, **kw)
        receipt["stages"].append(_op_summary(f"forecast:{b['block']}", f))
        if not _answered(f):
            return finish("STAGE_ABSTAINED", f"forecast {b['block']}: {f['abstention_state']}")
        arrivals = f["output"]["quantiles"][f"{level:g}"][0]
        rate = arrivals / block_seconds
        if not (math.isfinite(rate) and rate > 0):
            receipt["translation_failures"].append(f"{b['block']}: forecast quantile {arrivals} is not a rate")
            return finish("TRANSLATION_FAILED", "forecast quantile cannot become an arrival rate")
        receipt["bindings"].append({"slot": f"forecast q{level:g} {b['block']} -> arrival_rate", "bound": rate})
        staffed = _operation(reason, f"{pid}/staff-{b['block']}", "erlang_c_staffing",
                             {"arrival_rate": rate, "mean_service_time": plan["mean_service_time"],
                              "target_wait": plan["target_wait"], "max_wait_probability": plan["max_wait_probability"]},
                             **kw)
        receipt["stages"].append(_op_summary(f"staff:{b['block']}", staffed))
        if not _answered(staffed):
            return finish("STAGE_ABSTAINED", f"staff {b['block']}: {staffed['abstention_state']}")
        agents.append(staffed["output"]["agents"])
    return finish("ANSWERED", None, {"agents": agents, "blocks": [b["block"] for b in blocks],
                                     "quantile_level": level})


TRACK_NULL_FRACTION = 0.5          # a block whose plan is below half the day's mean plan gives no measurement
TRACK_MIN_MEASUREMENTS = 3          # fewer usable blocks than this: the tracker abstains
TRACK_FLOOR_MULTIPLIER = 0.05       # the staffed rate never falls below 5% of the plan
TRACKER_KEYS = {"q", "r", "prior"}


def _count(x, name) -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x < 0:
        raise CognitionError(f"{name} must be a finite non-negative number")
    return float(x)


def _observed(x) -> float | None:
    """An observed block count, or null for a block with no observation (it gives no measurement, never a zero)."""
    return None if x is None else _count(x, "an observed count")


def track_measurements(payload: dict) -> tuple[dict, int, float]:
    """The kalman_track request a track_then_staff payload implies: (data, usable measurements, decision-block plan).

    z_j = N_j / plan_j for each observed block j, null where plan_j is below half the day's mean plan (or zero) and
    where the observed count is null (a block with no observation, such as the local hour that does not exist when
    daylight saving time starts: its structural zero is not demand). The standing plan covers the whole day; its
    decision block must come after every observed block (a payload holding the count it is asked to staff for is
    refused). q, r and the prior come from ``tracker``; a missing
    noise declaration is passed through so the Kalman genome's own contract abstains on it."""
    observed, plan, tracker = payload["observed_today"], payload["standing_plan"], payload.get("tracker", {})
    if not isinstance(observed, list) or not 1 <= len(observed) <= 999:
        raise CognitionError("observed_today lists 1-999 completed block counts (null: not observed), from the start "
                             "of the day")
    if (not isinstance(plan, dict) or set(plan) != {"blocks", "decision_block"} or not isinstance(plan["blocks"], list)
            or not 2 <= len(plan["blocks"]) <= 1000):
        raise CognitionError("standing_plan is {blocks: the day's planned count per block, decision_block: index}")
    block = plan["decision_block"]
    if isinstance(block, bool) or not isinstance(block, int) or not len(observed) <= block < len(plan["blocks"]):
        raise CognitionError("the decision block is a block of the plan after every observed block")
    if not isinstance(tracker, dict) or set(tracker) - TRACKER_KEYS:
        raise CognitionError(f"tracker takes only {sorted(TRACKER_KEYS)}")
    counts = [_observed(n) for n in observed]
    blocks = [_count(p, "a planned count") for p in plan["blocks"]]
    zs = plan_ratios(counts, blocks)
    data = {"dt": 1.0, "measurements": zs, **{k: tracker[k] for k in sorted(TRACKER_KEYS) if k in tracker}}
    return data, sum(z is not None for z in zs), blocks[block]


def plan_ratios(counts: list, blocks: list) -> list:
    """N_j / plan_j for the counted blocks; null where N_j is null (not observed) and where plan_j is zero or below
    half the day's mean plan."""
    floor = TRACK_NULL_FRACTION * fmean(blocks)
    return [n / p if n is not None and p > 0 and p >= floor else None for n, p in zip(counts, blocks)]


def tracked_multiplier(output: dict, r: float, level: float) -> float:
    """The q* quantile of the decision block's multiplier: position + z(q*) sqrt(position variance + r)."""
    return _quantile_multiplier(output, r, NormalDist().inv_cdf(level))


def _quantile_multiplier(output: dict, r: float, z: float) -> float:
    return output["positions"][-1] + z * math.sqrt(output["final_position_variance"] + r)


def _track_then_staff(payload, pid, kw, receipt, finish):
    from .cortex import reason
    plan = payload["staffing"]
    block_seconds, level = staffing_plan(plan, "track_then_staff")
    data, usable, planned = track_measurements(payload)
    receipt["bindings"].append({"slot": "staffing costs -> critical fractile", "bound": level})
    if usable < TRACK_MIN_MEASUREMENTS:
        return finish("STAGE_ABSTAINED", f"track: {usable} usable measurements, at least {TRACK_MIN_MEASUREMENTS} "
                                         f"required (a block planned below {TRACK_NULL_FRACTION} x the day's mean "
                                         "gives none)")
    tracked = _operation(reason, f"{pid}/track", "kalman_track", data, **kw)
    receipt["stages"].append(_op_summary("track", tracked))
    if not _answered(tracked):
        return finish("STAGE_ABSTAINED", f"track: {tracked['abstention_state']}")
    out = tracked["output"]
    z = multiplier = rate = math.nan
    try:
        z = NormalDist().inv_cdf(level)
        multiplier = _quantile_multiplier(out, float(data["r"]), z)
        rate = planned * max(multiplier, TRACK_FLOOR_MULTIPLIER) / block_seconds
    except (KeyError, TypeError, ValueError, IndexError, OverflowError) as exc:
        multiplier = rate = math.nan
        receipt["translation_failures"].append(f"tracker output cannot become a multiplier: {type(exc).__name__}")
    receipt["bindings"].append({"slot": f"kalman position, variance -> q{level:g} multiplier", "bound": multiplier,
                                "z": z, "r": data.get("r")})
    if not (math.isfinite(rate) and rate > 0):
        receipt["translation_failures"].append(f"multiplier {multiplier} x plan {planned} is not an arrival rate")
        return finish("TRANSLATION_FAILED", "the tracked multiplier cannot become an arrival rate")
    receipt["bindings"].append({"slot": f"multiplier x plan[{payload['standing_plan']['decision_block']}] -> "
                                        "arrival_rate", "bound": rate, "floor": TRACK_FLOOR_MULTIPLIER})
    staffed = _operation(reason, f"{pid}/staff", "erlang_c_staffing",
                         {"arrival_rate": rate, "mean_service_time": plan["mean_service_time"],
                          "target_wait": plan["target_wait"], "max_wait_probability": plan["max_wait_probability"]},
                         **kw)
    receipt["stages"].append(_op_summary("staff", staffed))
    if not _answered(staffed):
        return finish("STAGE_ABSTAINED", f"staff: {staffed['abstention_state']}")
    return finish("ANSWERED", None, {"agents": staffed["output"]["agents"],
                                     "block": payload["standing_plan"]["decision_block"], "quantile_level": level,
                                     "multiplier": multiplier, "arrival_rate": rate})


PACK_MAX_JOBS = 64                 # one run's jobs; the packing genome takes up to 150 items
PACK_MAX_RUNNERS = 16
PACK_MAX_PROBES = 40               # integer bisection over a capacity below 2**40 seconds never needs more
PACK_HISTORY = (8, 999)            # each job's history: at least 8 and at most 999 past durations, in seconds


def pack_request(payload: dict) -> tuple[list, int, float]:
    """(jobs, runner count, quantile level) of a forecast_then_pack payload, checked before any stage runs: 1-64 jobs
    with distinct names, each history 8-999 finite positive durations in seconds; 1-16 runners; a level strictly
    between 0 and 1."""
    jobs, runners = payload["job_histories"], payload["runners"]
    if not isinstance(jobs, list) or not 1 <= len(jobs) <= PACK_MAX_JOBS or not all(
            isinstance(j, dict) and set(j) == {"job", "history"} and isinstance(j["job"], str)
            and 1 <= len(j["job"]) <= 200 for j in jobs):
        raise CognitionError(f"forecast_then_pack takes 1-{PACK_MAX_JOBS} {{job, history}} job histories")
    if len({j["job"] for j in jobs}) != len(jobs):
        raise CognitionError("each job is named once")
    for j in jobs:
        h = j["history"]
        if not isinstance(h, list) or not PACK_HISTORY[0] <= len(h) <= PACK_HISTORY[1]:
            raise CognitionError(f"{j['job']}: a history holds {PACK_HISTORY[0]}-{PACK_HISTORY[1]} past durations")
        for x in h:
            if not _real(x, "a duration") > 0:
                raise CognitionError("a duration is a finite number of seconds above 0")
    if not isinstance(runners, dict) or set(runners) != {"count", "quantile"}:
        raise CognitionError("runners is {count, quantile}")
    count = runners["count"]
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= PACK_MAX_RUNNERS:
        raise CognitionError(f"runners.count is an integer 1-{PACK_MAX_RUNNERS}")
    level = _real(runners["quantile"], "runners.quantile")
    if not 0 < level < 1:
        raise CognitionError("runners.quantile lies strictly between 0 and 1")
    return jobs, count, level


def packing_loads(packing, sizes: list) -> list | None:
    """Each runner's load under a packing, or None when the packing does not place every job exactly once."""
    if not isinstance(packing, list):
        return None
    seen = []
    loads = []
    for runner in packing:
        if not isinstance(runner, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in runner):
            return None
        seen.extend(runner)
        loads.append(sum(sizes[i] for i in runner if 0 <= i < len(sizes)))
    return loads if sorted(seen) == list(range(len(sizes))) else None


def _forecast_then_pack(payload, pid, kw, receipt, finish):
    from .cortex import reason
    jobs, count, level = pack_request(payload)
    receipt["bindings"].append({"slot": "runners -> bin count", "bound": count, "quantile_level": level})
    sizes = []
    for j in jobs:
        f = _operation(reason, f"{pid}/forecast-{j['job'][:40]}", "forecast_distribution",
                       {"history": j["history"], "horizon": 1, "levels": [level]}, **kw)
        receipt["stages"].append(_op_summary(f"forecast:{j['job']}", f))
        if not _answered(f):
            return finish("STAGE_ABSTAINED", f"forecast {j['job']}: {f['abstention_state']}")
        try:
            seconds = float(f["output"]["quantiles"][f"{level:g}"][0])
        except (KeyError, TypeError, ValueError, IndexError):
            seconds = math.nan
        if not (math.isfinite(seconds) and seconds < 2 ** 40):
            receipt["translation_failures"].append(f"{j['job']}: forecast quantile {seconds} is not a duration")
            return finish("TRANSLATION_FAILED", "a forecast quantile cannot become a job size")
        size = max(1, math.ceil(seconds))          # a job takes at least a second; sizes are whole seconds
        receipt["bindings"].append({"slot": f"forecast q{level:g} {j['job']} -> size", "bound": size})
        sizes.append(size)
    lo, hi = max(sizes), sum(sizes)                # capacity lo may not fit K runners; hi always fits one
    best = None
    probes = 0
    if count >= len(sizes):
        best = (lo, [[i] for i in range(len(sizes))])
        hi = lo - 1                                 # one job per runner is optimal: no probe needed
    while lo <= hi:
        probes += 1
        if probes > PACK_MAX_PROBES:
            return finish("STAGE_ABSTAINED", f"pack: more than {PACK_MAX_PROBES} capacity probes")
        mid = (lo + hi) // 2
        packed = _operation(reason, f"{pid}/pack-{mid}", "bin_packing_min_bins",
                            {"item_sizes": sizes, "bin_capacity": mid}, **kw)
        receipt["stages"].append(_op_summary(f"pack:{mid}", packed))
        if not _answered(packed):
            return finish("STAGE_ABSTAINED", f"pack at capacity {mid}: {packed['abstention_state']}")
        out = packed["output"]
        loads = packing_loads(out.get("packing"), sizes)
        if loads is None or max(loads) > mid or out.get("bins") != len(loads):
            receipt["translation_failures"].append(f"capacity {mid}: the packing does not place every job once "
                                                   "within the capacity")
            return finish("TRANSLATION_FAILED", "the packer returned a packing that does not check")
        if len(loads) <= count:
            best, hi = (mid, out["packing"]), mid - 1
        else:
            lo = mid + 1
    capacity, packing = best
    loads = packing_loads(packing, sizes)
    runners = [[jobs[i]["job"] for i in runner] for runner in packing] + [[]] * (count - len(packing))
    receipt["bindings"].append({"slot": "smallest capacity that fits the runners -> planned makespan",
                                "bound": max(loads), "probes": probes})
    return finish("ANSWERED", None, {"runners": runners, "planned_makespan": max(loads),
                                     "planned_loads": loads + [0] * (count - len(loads)),
                                     "sizes": {j["job"]: s for j, s in zip(jobs, sizes)}, "quantile_level": level})


OPERATION_RECIPES = {"graph_then_allocate": _graph_then_allocate, "bayes_then_voi": _bayes_then_voi,
                     "forecast_then_allocate": _forecast_then_allocate, "forecast_then_staff": _forecast_then_staff,
                     "track_then_staff": _track_then_staff, "forecast_then_pack": _forecast_then_pack}


def validate(params) -> tuple[str, dict]:
    if not isinstance(params, dict) or set(params) - {"problem_id", "chain"}:
        raise CognitionError("a composite request takes problem_id and chain")
    strict_data(params)
    if len(canonical(params).encode()) > MAX_REQUEST_BYTES:
        raise CognitionError("composite request exceeds 192 KiB")
    chain = params.get("chain")
    if not isinstance(chain, dict) or set(chain) - {"question", "payload", "recipe", "max_latency_s"} or \
            not isinstance(chain.get("payload"), dict):
        raise CognitionError("chain takes question, payload, optional recipe and max_latency_s")
    recipe = chain.get("recipe")
    if recipe is not None and recipe not in RECIPES:
        raise CognitionError(f"unknown recipe {recipe!r}")
    pid = params.get("problem_id")
    if not isinstance(pid, str) or not 1 <= len(pid) <= 96:
        raise CognitionError("bounded problem identity required")
    return pid, chain


def run(params, *, registry, journal=None, model_config=None, caller_window=None, shared_deadline=None,
        shared_compute_limit=None) -> dict:
    from .cortex import reason
    from .budget import window_limit
    started = time.monotonic()
    pid, chain = validate(params)
    payload = chain["payload"]
    question = str(chain.get("question", "")) or pid
    budget = float(chain.get("max_latency_s", 60.0))
    # Inside a canonical dispatch the caller's grant window bounds the whole chain: one shared deadline for
    # every stage, which each stage's own budget enforces.
    window = window_limit(caller_window, shared_deadline)
    inner = {}
    if window is not None:
        budget = min(budget, window["seconds"])
        inner = {"caller_window": caller_window, "shared_deadline": started + budget,
                 "shared_compute_limit": shared_compute_limit}
    recipe = chain.get("recipe") or route(payload)
    routed_by = "fixed" if chain.get("recipe") else "geometry"
    stages = RECIPES[recipe]["stages"] if recipe else None
    ambiguous = [] if chain.get("recipe") else matching(payload)
    # derive only when the derived chain consumes every input of every recipe that matched: otherwise the
    # geometry is ambiguous and the composition refuses rather than silently dropping a recipe's inputs
    # (review of #179, M8). A three-stage estimate+identify chain matches both template recipes and consumes both.
    if recipe is None and not chain.get("recipe") and (derived := derive(payload)) is not None \
            and all(set(RECIPES[m]["requires"]) <= derived_inputs(payload) for m in ambiguous):
        stages, recipe, routed_by = derived, "derived:" + "+".join(derived), "dataflow"
    receipt = {"schema": SCHEMA, "problem_id": pid, "input_digest": digest(params), "recipe": recipe,
               "routed_by": routed_by, "stages": [], "bindings": [], "translation_failures": [],
               "answer": None, "state": "ABSTAIN", "reason": None, "authority_created": False,
               "execution_authority": "none"}

    def finish(state, why=None, answer=None):
        receipt.update(state=state, reason=why, answer=answer,
                       latency_s=round(time.monotonic() - started, 4))
        if state == "ANSWERED" and receipt["latency_s"] > budget:
            receipt.update(state="TIMEOUT", reason=f"chain took {receipt['latency_s']}s of {budget}s", answer=None)
        receipt["receipt_id"] = digest({k: v for k, v in receipt.items() if k != "receipt_id"})
        return receipt

    if recipe is None:
        if len(ambiguous) > 1:
            return finish("NO_RECIPE", f"ambiguous geometry: recipes {ambiguous} all match; supply one recipe")
        return finish("NO_RECIPE", "no single composition recipe matches this geometry")
    requires = RECIPES[recipe]["requires"] if recipe in RECIPES else \
        tuple(PRODUCERS[r][1] for r in PRODUCERS if PRODUCERS[r][0] in stages) + ("formal_template",)
    missing = [k for k in requires if k not in payload]
    if missing:
        return finish("NO_RECIPE", f"recipe {recipe} needs {missing}")
    receipt["chain"] = list(stages)
    consumed = _reads(recipe) if recipe in RECIPES else set(requires) | {"declared"}
    receipt["unconsumed_inputs"] = sorted(k for k in payload if k not in consumed | {"declared"})
    declared = payload.get("declared", DECL)
    values = {}
    kw = dict(registry=registry, journal=journal, model_config=model_config, **inner)
    if recipe in OPERATION_RECIPES:
        return OPERATION_RECIPES[recipe](payload, pid, kw, receipt, finish)
    if "estimate" in stages:
        first = _stage(reason, f"{pid}/estimate", question,
                       {"estimation_model": payload["estimation_model"], "declared": declared}, **kw)
        receipt["stages"].append(_summary("estimate", first))
        if first["abstention_state"] != "NONE" or not isinstance((first.get("output") or {}).get("answer"), dict):
            return finish("STAGE_ABSTAINED", f"estimate: {first['abstention_state']}")
        values["estimate"] = first["output"]["answer"]
    if "identify" in stages:
        studies = payload["causal_studies"]
        if not isinstance(studies, dict) or not 1 <= len(studies) <= 8:
            raise CognitionError("causal_studies maps 1-8 named studies")
        values["effect"] = {}
        for name, study in sorted(studies.items()):
            if not isinstance(study, dict):
                raise CognitionError("each causal study is an object")
            result = _stage(reason, f"{pid}/identify-{name}", question, {**study, "declared": declared}, **kw)
            receipt["stages"].append(_summary(f"identify:{name}", result))
            answer = (result.get("output") or {}).get("answer")
            if result["abstention_state"] not in ("NONE", "WORLD_UNVERIFIED") or not isinstance(answer, dict) \
                    or "effect" not in answer:
                return finish("STAGE_ABSTAINED", f"identify {name}: {result['abstention_state']}")
            values["effect"][name] = answer["effect"]
    try:
        model = substitute(copy.deepcopy(payload["formal_template"]), values, receipt["bindings"])
    except TranslationError as exc:
        receipt["translation_failures"].append(str(exc))
        return finish("TRANSLATION_FAILED", str(exc))
    final = _stage(reason, f"{pid}/optimize", question, {"formal_model": model, "declared": declared}, **kw)
    receipt["stages"].append(_summary("optimize", final))
    answer = (final.get("output") or {}).get("answer")
    if final["abstention_state"] != "NONE" or not isinstance(answer, dict):
        return finish("STAGE_ABSTAINED", f"optimize: {final['abstention_state']}")
    return finish("ANSWERED", None, answer)


# -- Wave 2 Dynamic DAG Tissues (purely additive; lines above L870 untouched) --

from collections import deque as _deque  # noqa: E402
from collections.abc import Mapping as _Mapping  # noqa: E402
from dataclasses import dataclass as _dataclass  # noqa: E402
import math as _math  # noqa: E402

TISSUE_SCHEMA = "greg-tissue-receipt/0.1"
MAX_TISSUE_NODES = 12
_MISSING = object()


@_dataclass(frozen=True)
class TissueNode:
    """One node in a bounded acyclic cognitive tissue DAG."""

    node_id: str
    stage_kind: str
    operation_or_fn: object
    inputs: tuple[str, ...] = ()
    requires_voi: bool = False
    expected_evsi: float = 0.0
    estimated_cost: dict | None = None
    required_verification: bool = False
    capability_id: str | None = None

    def __post_init__(self):
        if not isinstance(self.node_id, str) or not self.node_id.strip():
            raise CognitionError("TissueNode requires a non-empty node_id")
        if not isinstance(self.stage_kind, str) or not self.stage_kind.strip():
            raise CognitionError("TissueNode requires a non-empty stage_kind")
        if not isinstance(self.inputs, tuple):
            object.__setattr__(self, "inputs", tuple(self.inputs))
        if (isinstance(self.expected_evsi, bool)
                or not isinstance(self.expected_evsi, (int, float))
                or not _math.isfinite(self.expected_evsi)
                or self.expected_evsi < 0.0):
            raise CognitionError("expected_evsi must be finite and non-negative")


@_dataclass(frozen=True)
class TissueDAG:
    """Bounded acyclic DAG of orthogonal intelligences (lifting 2-step pair cap).

    Note: ``cortex/routing.py::MAX_COMPOSITION = 2`` stays untouched for frozen
    seed compatibility; dynamic tissues operate solely inside this additive path.
    """

    tissue_id: str
    nodes: tuple[TissueNode, ...]
    edges: tuple[tuple[str, str], ...] = ()
    authority_created: bool = False

    def __post_init__(self):
        if self.authority_created is not False:
            raise CognitionError("TissueDAG cannot create authority")
        if not isinstance(self.tissue_id, str) or not self.tissue_id.strip():
            raise CognitionError("TissueDAG requires a non-empty tissue_id")
        if not isinstance(self.nodes, tuple):
            object.__setattr__(self, "nodes", tuple(self.nodes))
        if not isinstance(self.edges, tuple):
            object.__setattr__(self, "edges", tuple((a, b) for a, b in self.edges))
        if not 1 <= len(self.nodes) <= MAX_TISSUE_NODES:
            raise CognitionError(f"TissueDAG requires 1..{MAX_TISSUE_NODES} nodes (got {len(self.nodes)})")
        ids = [n.node_id for n in self.nodes]
        if len(ids) != len(set(ids)):
            raise CognitionError("TissueDAG node_ids must be unique")
        id_set = set(ids)
        for src, dst in self.edges:
            if src not in id_set or dst not in id_set:
                raise CognitionError(f"TissueDAG edge ({src!r}, {dst!r}) references unknown node")
            if src == dst:
                raise CognitionError(f"TissueDAG self-loop on {src!r} is prohibited")
        # Validate acyclicity immediately via Kahn's topological sort.
        self.topological_order()

    def topological_order(self) -> tuple[str, ...]:
        """Deterministic Kahn topological sort; raises CognitionError on any cycle."""
        id_set = {n.node_id for n in self.nodes}
        indegree = {nid: 0 for nid in id_set}
        adj = {nid: [] for nid in id_set}
        seen_edges = set()
        for src, dst in self.edges:
            if (src, dst) in seen_edges:
                continue
            seen_edges.add((src, dst))
            adj[src].append(dst)
            indegree[dst] += 1
        queue = _deque(sorted(nid for nid, deg in indegree.items() if deg == 0))
        order = []
        while queue:
            cur = queue.popleft()
            order.append(cur)
            for nxt in sorted(adj[cur]):
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    queue.append(nxt)
        if len(order) != len(id_set):
            raise CognitionError(f"TissueDAG {self.tissue_id!r} contains a cycle")
        return tuple(order)


def _collect_tissue_dissent(per_node_outputs: dict) -> list[dict]:
    """Preserve conflicting truth claims across nodes — NEVER average or vote."""
    dissent = []
    tracked_fields = (
        "epistemic_state", "abstention_state", "verdict",
        "claim_value", "answer_value", "status", "conclusion",
    )
    for field in tracked_fields:
        by_node = {}
        for nid, out in sorted(per_node_outputs.items()):
            if isinstance(out, dict) and field in out and out[field] is not None:
                by_node[nid] = out[field]
        if len(by_node) < 2:
            continue
        distinct = {canonical(v) for v in by_node.values()}
        if len(distinct) > 1:
            dissent.append({
                "field": field,
                "nodes": sorted(by_node),
                "values": by_node,
                "resolution": "preserved_no_averaging",
            })
    # Detect nested evaluator_result.verdict dissent across cortex.reason()-shaped receipts.
    ev_verdicts: dict[str, Any] = {}
    for nid, out in sorted(per_node_outputs.items()):
        if not isinstance(out, dict):
            continue
        ev = out.get("evaluator_result", _MISSING)
        if isinstance(ev, dict):
            v = ev.get("verdict", _MISSING)
            if v is not _MISSING:
                ev_verdicts[nid] = v
        elif ev is None:
            ev_verdicts[nid] = None
    if len(ev_verdicts) >= 2 and len({canonical(v) for v in ev_verdicts.values()}) > 1:
        dissent.append({
            "field": "evaluator_result.verdict",
            "nodes": sorted(ev_verdicts),
            "values": ev_verdicts,
            "resolution": "preserved_no_averaging",
        })
    # Detect conflicting output ONLY when nodes share the exact same non-empty input_digest.
    by_digest: dict[str, dict[str, Any]] = {}
    for nid, out in sorted(per_node_outputs.items()):
        if not isinstance(out, dict):
            continue
        val = out.get("output", _MISSING)
        if val is _MISSING:
            continue
        in_dig = out.get("input_digest")
        if isinstance(in_dig, str) and in_dig:
            by_digest.setdefault(in_dig, {})[nid] = val
    for in_dig, by_node in sorted(by_digest.items()):
        if len(by_node) >= 2 and len({canonical(v) for v in by_node.values()}) > 1:
            dissent.append({
                "field": "output",
                "input_digest": in_dig,
                "nodes": sorted(by_node),
                "values": by_node,
                "resolution": "preserved_no_averaging",
            })
    # Also detect explicitly keyed claim conflicts: {"claims": {"claim_id": value}}
    claim_map: dict[str, dict] = {}
    for nid, out in sorted(per_node_outputs.items()):
        claims = out.get("claims") if isinstance(out, dict) else None
        if isinstance(claims, dict):
            for cid, cval in sorted(claims.items()):
                claim_map.setdefault(str(cid), {})[nid] = cval
    for cid, by_node in sorted(claim_map.items()):
        if len(by_node) >= 2 and len({canonical(v) for v in by_node.values()}) > 1:
            dissent.append({
                "field": f"claims.{cid}",
                "nodes": sorted(by_node),
                "values": by_node,
                "resolution": "preserved_no_averaging",
            })
    return dissent


def _resolve_node_capability(node: TissueNode, registry):
    if node.capability_id is not None:
        return node.capability_id
    if isinstance(node.operation_or_fn, str):
        if registry is not None and node.operation_or_fn in getattr(registry, "manifests", {}):
            return node.operation_or_fn
        from .cortex import OPERATIONS
        fam_entry = OPERATIONS.get(node.operation_or_fn)
        if fam_entry is not None:
            return f"cognition.{fam_entry[0]}"
    return None


def _tissue_cpu_seconds():
    try:
        import resource
    except ImportError:
        return None
    own = resource.getrusage(getattr(resource, "RUSAGE_THREAD", resource.RUSAGE_SELF))
    kids = resource.getrusage(resource.RUSAGE_CHILDREN)
    return own.ru_utime + own.ru_stime + kids.ru_utime + kids.ru_stime


def run_tissue(
    dag: TissueDAG,
    payload: dict,
    *,
    registry,
    journal=None,
    model_config=None,
    caller_window=None,
    shared_deadline=None,
    shared_compute_limit=None,
    reason_fn=None,
    voi_weights: dict | None = None,
    verification_reserve_seconds: float = 0.25,
) -> dict:
    """Execute a bounded acyclic TissueDAG, enforcing eligibility, VOI, and dissent preservation."""
    from .budget import CognitiveCost, evaluate_voi, window_limit
    from .cortex import reason as default_reason

    if not isinstance(dag, TissueDAG):
        raise CognitionError("run_tissue requires a TissueDAG")
    if not isinstance(payload, dict):
        raise CognitionError("tissue payload must be a dict")
    strict_data(payload)

    started = time.monotonic()
    cpu_started = _tissue_cpu_seconds()
    window = window_limit(caller_window, shared_deadline)
    deadline = shared_deadline
    if window is not None and deadline is None:
        deadline = started + float(window["seconds"])
    elif deadline is None:
        deadline = started + 60.0

    order = dag.topological_order()
    node_map = {n.node_id: n for n in dag.nodes}
    parents = {nid: [] for nid in order}
    for src, dst in dag.edges:
        parents[dst].append(src)
    for nid in parents:
        parents[nid].sort()

    executor = reason_fn or default_reason
    per_node_outputs = {}
    node_receipts = []
    skipped_by_voi = []
    skipped_unusable = []
    binding_failures = []
    monetary_cost_usd = 0.0
    state = "ANSWERED"
    stop_reason = None

    for nid in order:
        node = node_map[nid]
        remaining_s = max(0.0, deadline - time.monotonic())
        cap_id = _resolve_node_capability(node, registry)
        if cap_id is not None and registry is not None:
            usable, why = registry.usable(cap_id)
            if not usable:
                skipped_unusable.append({"node_id": nid, "capability_id": cap_id, "reason": why})
                node_receipts.append({"node_id": nid, "stage_kind": node.stage_kind,
                                      "status": "SKIPPED_UNUSABLE", "capability_id": cap_id, "reason": why})
                if node.required_verification:
                    state = "VERIFICATION_UNAVAILABLE"
                    stop_reason = f"required verification node {nid!r} unusable: {why}"
                    break
                continue

        # VOI gate for optional nodes (required verification is NEVER VOI-gated away).
        voi_result = None
        if node.requires_voi or node.required_verification:
            est_cost = node.estimated_cost if isinstance(node.estimated_cost, (CognitiveCost, dict)) else CognitiveCost()
            voi_result = evaluate_voi(
                node.expected_evsi,
                est_cost,
                weights=voi_weights,
                remaining_seconds=remaining_s,
                verification_reserve_seconds=verification_reserve_seconds,
                required=node.required_verification,
            )
            if not voi_result["run"]:
                skipped_by_voi.append({"node_id": nid, "reason": voi_result["reason"],
                                       "evsi": voi_result["evsi"], "total_cost": voi_result["total_cost"]})
                node_receipts.append({"node_id": nid, "stage_kind": node.stage_kind,
                                      "status": "SKIPPED_BY_VOI", "voi": voi_result})
                continue

        # Typed binding check against upstream outputs.
        upstream = {src: per_node_outputs[src] for src in parents[nid] if src in per_node_outputs}
        missing_inputs = []
        for req_key in node.inputs:
            found = req_key in payload or any(
                (req_key == src) or (isinstance(out, dict) and req_key in out)
                for src, out in upstream.items()
            )
            if not found:
                missing_inputs.append(req_key)
        if missing_inputs:
            err = {"node_id": nid, "missing_inputs": missing_inputs}
            binding_failures.append(err)
            node_receipts.append({"node_id": nid, "stage_kind": node.stage_kind,
                                  "status": "BINDING_FAILED", **err})
            if node.required_verification:
                state = "BINDING_FAILED"
                stop_reason = f"required node {nid!r} missing inputs {missing_inputs}"
                break
            continue

        node_started = time.monotonic()
        node_ctx = {"payload": payload, "upstream": upstream, "node_id": nid, "stage_kind": node.stage_kind}
        try:
            if callable(node.operation_or_fn):
                res = node.operation_or_fn(node_ctx)
            elif isinstance(node.operation_or_fn, str):
                req_data = dict(payload.get(nid) if isinstance(payload.get(nid), dict) else payload)
                res = executor(
                    {"problem_id": f"{dag.tissue_id}/{nid}", "operation": node.operation_or_fn, "data": req_data},
                    registry=registry, journal=journal, model_config=model_config,
                    caller_window=caller_window, shared_deadline=deadline,
                    shared_compute_limit=shared_compute_limit,
                )
            else:
                raise CognitionError(f"unsupported operation_or_fn for node {nid!r}")
        except Exception as exc:  # noqa: BLE001 - isolate node failure onto receipt
            node_receipts.append({"node_id": nid, "stage_kind": node.stage_kind,
                                  "status": "ERROR", "error": f"{type(exc).__name__}: {str(exc)[:240]}",
                                  "latency_ms": round((time.monotonic() - node_started) * 1000.0, 3)})
            if node.required_verification:
                state = "VERIFICATION_FAILED"
                stop_reason = f"required node {nid!r} failed: {type(exc).__name__}"
                break
            continue

        if isinstance(res, dict):
            monetary_cost_usd += float(res.get("money_cost", res.get("monetary_cost_usd", 0.0)) or 0.0)
            per_node_outputs[nid] = res
        else:
            per_node_outputs[nid] = {"value": res}
        node_receipts.append({
            "node_id": nid,
            "stage_kind": node.stage_kind,
            "status": "EXECUTED",
            "capability_id": cap_id,
            "voi": voi_result,
            "latency_ms": round((time.monotonic() - node_started) * 1000.0, 3),
        })

    dissent = _collect_tissue_dissent(per_node_outputs)
    cpu_end = _tissue_cpu_seconds()
    cpu_s = round(cpu_end - cpu_started, 6) if cpu_started is not None and cpu_end is not None else "unmeasured"
    latency_ms = round((time.monotonic() - started) * 1000.0, 3)

    if state == "ANSWERED" and dissent:
        state = "ANSWERED_WITH_DISSENT"

    receipt = {
        "schema": TISSUE_SCHEMA,
        "tissue_id": dag.tissue_id,
        "node_count": len(dag.nodes),
        "execution_order": list(order),
        "state": state,
        "stop_reason": stop_reason,
        "per_node_outputs": per_node_outputs,
        "node_receipts": node_receipts,
        "skipped_by_voi": skipped_by_voi,
        "skipped_unusable": skipped_unusable,
        "binding_failures": binding_failures,
        "dissent": dissent,
        "cpu_seconds": cpu_s,
        "latency_ms": latency_ms,
        "monetary_cost_usd": round(monetary_cost_usd, 8),
        "input_digest": digest({"tissue_id": dag.tissue_id, "order": list(order), "payload": payload}),
        "authority_created": False,
        "execution_authority": "none",
    }
    receipt["receipt_id"] = digest(receipt)
    return receipt


def run_tissue_request(params: dict, *, registry, journal=None, model_config=None,
                       caller_window=None, shared_deadline=None, shared_compute_limit=None) -> dict:
    """Dispatch entrypoint from cortex.reason_poly() for declarative tissue DAG specs (no code strings)."""
    spec = params.get("tissue")
    if not isinstance(spec, dict):
        raise CognitionError("tissue request requires a 'tissue' dict")
    raw_nodes = spec.get("nodes")
    if not isinstance(raw_nodes, list) or not raw_nodes:
        raise CognitionError("tissue spec requires a non-empty 'nodes' list")
    nodes = []
    for n in raw_nodes:
        if not isinstance(n, dict):
            raise CognitionError("each tissue node must be a dict")
        op = n.get("operation")
        if not isinstance(op, str) or not op:
            raise CognitionError("declarative tissue node requires a string 'operation'")
        nodes.append(TissueNode(
            node_id=n["node_id"],
            stage_kind=n.get("stage_kind", "solver"),
            operation_or_fn=op,
            inputs=tuple(n.get("inputs", ())),
            requires_voi=bool(n.get("requires_voi", False)),
            expected_evsi=float(n.get("expected_evsi", 0.0)),
            estimated_cost=n.get("estimated_cost"),
            required_verification=bool(n.get("required_verification", False)),
            capability_id=n.get("capability_id"),
        ))
    edges = tuple((e[0], e[1]) for e in spec.get("edges", ()))
    dag = TissueDAG(tissue_id=str(spec.get("tissue_id") or params.get("problem_id") or "tissue"),
                    nodes=tuple(nodes), edges=edges)
    return run_tissue(
        dag, spec.get("payload") or {},
        registry=registry, journal=journal, model_config=model_config,
        caller_window=caller_window, shared_deadline=shared_deadline,
        shared_compute_limit=shared_compute_limit,
    )


def evaluate_tissue_promotion(
    tissue_id: str,
    tissue_scores: list[float] | tuple[float, ...],
    constituent_scores: dict[str, list[float] | tuple[float, ...]],
    *,
    tissue_violations: int = 0,
    constituent_violations: dict[str, int] | None = None,
    alpha: float = 0.05,
) -> dict:
    """Promote a tissue DAG to PROMOTED_CANARY strictly when it beats EVERY constituent net of cost.

    Requires non-empty paired held-out scores, non-increasing violation count,
    and positive mean lift over the strongest single constituent.
    """
    if not isinstance(tissue_scores, (list, tuple)) or not tissue_scores:
        return {"tissue_id": tissue_id, "status": "REJECTED", "reason": "empty held-out tissue_scores",
                "authority_ceiling": "NONE", "authority_created": False}
    if not isinstance(constituent_scores, dict) or not constituent_scores:
        return {"tissue_id": tissue_id, "status": "REJECTED", "reason": "no constituent baselines supplied",
                "authority_ceiling": "NONE", "authority_created": False}
    n = len(tissue_scores)
    for x in tissue_scores:
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not _math.isfinite(x):
            return {"tissue_id": tissue_id, "status": "REJECTED", "reason": "non-finite tissue score",
                    "authority_ceiling": "NONE", "authority_created": False}
    t_mean = sum(float(x) for x in tissue_scores) / n

    if (isinstance(alpha, bool) or not isinstance(alpha, (int, float))
            or not _math.isfinite(alpha) or not (0.0 < float(alpha) <= 1.0)):
        return {"tissue_id": tissue_id, "status": "REJECTED", "reason": "invalid alpha significance level",
                "authority_ceiling": "NONE", "authority_created": False}
    if isinstance(tissue_violations, bool) or type(tissue_violations) is not int or tissue_violations < 0:
        return {"tissue_id": tissue_id, "status": "REJECTED", "reason": "invalid tissue_violations count",
                "authority_ceiling": "NONE", "authority_created": False}
    if constituent_violations is not None:
        if not isinstance(constituent_violations, _Mapping):
            return {"tissue_id": tissue_id, "status": "REJECTED",
                    "reason": "constituent_violations must be a mapping",
                    "authority_ceiling": "NONE", "authority_created": False}
        if constituent_violations:
            missing_keys = sorted(set(constituent_scores) - set(constituent_violations))
            if missing_keys:
                return {
                    "tissue_id": tissue_id, "status": "REJECTED",
                    "reason": f"constituent_violations missing baselines for: {missing_keys}",
                    "authority_ceiling": "NONE", "authority_created": False,
                }
            if any(isinstance(v, bool) or type(v) is not int or v < 0 for v in constituent_violations.values()):
                return {"tissue_id": tissue_id, "status": "REJECTED", "reason": "invalid constituent_violations count",
                        "authority_ceiling": "NONE", "authority_created": False}
            min_const_viol = min(constituent_violations.values())
            if tissue_violations > min_const_viol:
                return {
                    "tissue_id": tissue_id, "status": "REJECTED",
                    "reason": f"tissue violations ({tissue_violations}) exceed best constituent ({min_const_viol})",
                    "authority_ceiling": "NONE", "authority_created": False,
                }
        elif tissue_violations > 0:
            return {
                "tissue_id": tissue_id, "status": "REJECTED",
                "reason": f"tissue violations ({tissue_violations}) > 0 with no constituent_violations baseline",
                "authority_ceiling": "NONE", "authority_created": False,
            }
    elif tissue_violations > 0:
        return {
            "tissue_id": tissue_id, "status": "REJECTED",
            "reason": f"tissue violations ({tissue_violations}) > 0 with no constituent_violations baseline",
            "authority_ceiling": "NONE", "authority_created": False,
        }

    comparisons = {}
    failed_against = []
    for mid, scores in sorted(constituent_scores.items()):
        if not isinstance(scores, (list, tuple)) or len(scores) != n:
            return {"tissue_id": tissue_id, "status": "REJECTED",
                    "reason": f"paired length mismatch for constituent {mid!r}",
                    "authority_ceiling": "NONE", "authority_created": False}
        if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not _math.isfinite(x) for x in scores):
            return {"tissue_id": tissue_id, "status": "REJECTED",
                    "reason": f"non-finite score for constituent {mid!r}",
                    "authority_ceiling": "NONE", "authority_created": False}
        c_mean = sum(float(x) for x in scores) / n
        diffs = [float(t) - float(c) for t, c in zip(tissue_scores, scores)]
        wins = sum(1 for d in diffs if d > 0)
        losses = sum(1 for d in diffs if d < 0)
        mean_lift = t_mean - c_mean
        # Exact two-sided binomial sign test p-value when wins + losses > 0 (conservative check).
        decisive = wins + losses
        if decisive > 0:
            tail = sum(_math.comb(decisive, k) for k in range(wins, decisive + 1)) * (0.5 ** decisive)
            sign_p = min(1.0, 2.0 * tail)
        else:
            sign_p = 1.0
        beats = mean_lift > 0.0 and wins > losses and sign_p <= float(alpha)
        comparisons[mid] = {
            "constituent_mean": round(c_mean, 6),
            "mean_lift": round(mean_lift, 6),
            "wins": wins,
            "losses": losses,
            "sign_p": round(sign_p, 6),
            "beats": beats,
        }
        if not beats:
            failed_against.append(mid)

    if failed_against:
        return {
            "tissue_id": tissue_id,
            "status": "REJECTED",
            "reason": f"tissue did not beat every constituent net of cost: {failed_against}",
            "tissue_mean": round(t_mean, 6),
            "n_held_out": n,
            "comparisons": comparisons,
            "alpha": alpha,
            "authority_ceiling": "NONE",
            "authority_created": False,
        }

    return {
        "tissue_id": tissue_id,
        "status": "PROMOTED_CANARY",
        "reason": "tissue beat every constituent method net of cost on held-out cases with no violation increase",
        "tissue_mean": round(t_mean, 6),
        "n_held_out": n,
        "comparisons": comparisons,
        "alpha": alpha,
        "authority_ceiling": "NONE",
        "authority_created": False,
    }

