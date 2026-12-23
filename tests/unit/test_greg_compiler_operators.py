"""The 19 section-6 mental models as executable Competency Compiler operators (v11 lane D).

Each operator applies exactly when the request declares its inputs under ``compile.models.<operator_id>``, computes
the model's quantity on hand-checked cases (or, for a stance, adds its typed slot), appears in the receipt, and
creates no authority. Requests without ``models`` compile exactly as before. The effect benchmark is re-run and its
one-line summary must be the one each operator quotes.
"""
import importlib.util
import math
from pathlib import Path

import pytest

pytest.importorskip("networkx")

from greg.cognition import compiler  # noqa: E402
from greg.cognition.contracts import CognitionError, digest  # noqa: E402
from greg.cognition.cortex import reason, registry_view  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
NEW = ("first_principles", "bayesian_updating", "fermi_decomposition", "expected_value", "opportunity_cost",
       "optionality", "counterfactuals", "steelmanning", "constraint_analysis", "systems_thinking",
       "control_point_analysis", "dependency_analysis", "backcasting", "weakest_link_reasoning", "marginal_analysis",
       "power_law_reasoning", "portfolio_concentration", "asymmetry_analysis", "regenerative_impact_analysis")
STANCES = ("first_principles", "steelmanning")
ROUTES = ("fermi_decomposition",)

# one well-formed declaration per operator (the hand-checked cases below)
CASES = {
    "first_principles": {"claim": "the wedge sells", "premises": ["buyers have the problem", "they pay for it"],
                         "analogies": ["it worked for a competitor"]},
    "bayesian_updating": {"prior": {"sick": 0.01, "well": 0.99}, "likelihoods": [{"sick": 0.99, "well": 0.05}]},
    "fermi_decomposition": {"factors": [{"name": "x", "low": 1, "central": 2, "high": 4},
                                        {"name": "y", "low": 10, "central": 20, "high": 30}]},
    "expected_value": {"options": {"a": [[0.6, 1], [0.4, -1]], "b": [[0.1, 20], [0.9, 0]]}},
    "opportunity_cost": {"options": {"a": 5, "b": 8, "c": 2}, "chosen": "a"},
    "optionality": {"probabilities": {"up": 0.5, "down": 0.5},
                    "actions": {"build": {"up": 10, "down": -4}, "small": {"up": 2, "down": 2}}, "delay_cost": 1},
    "counterfactuals": {"interventions": {"x": {"outcome": 10, "counterfactual": 9},
                                          "y": {"outcome": 6, "counterfactual": 1}}},
    "steelmanning": {"position": "ship now"},
    "constraint_analysis": {"capacities": {"cpu": 100, "mem": 60}, "per_unit": {"cpu": 2, "mem": 3}},
    "systems_thinking": {"links": [["a", "b", 2], ["b", "a", 0.5], ["b", "c", -1]]},
    "control_point_analysis": {"edges": [["s", "a", 3], ["a", "t", 1], ["s", "t", 2]], "source": "s", "sink": "t"},
    "dependency_analysis": {"depends_on": {"app": ["db", "auth"], "auth": ["db"], "db": [], "ui": ["app"]}},
    "backcasting": {"goal": "ship", "requires": {"ship": ["build", "test"], "test": ["build"], "build": ["design"],
                                                 "design": [], "marketing": []},
                    "done": ["design"], "durations": {"build": 3, "test": 2, "ship": 1}},
    "weakest_link_reasoning": {"chain": {"a": 0.9, "b": 0.5, "c": 0.8}},
    "marginal_analysis": {"levels": [{"quantity": 0, "benefit": 0, "cost": 0}, {"quantity": 1, "benefit": 10, "cost": 4},
                                     {"quantity": 2, "benefit": 16, "cost": 9},
                                     {"quantity": 3, "benefit": 19, "cost": 15}]},
    "power_law_reasoning": {"samples": [math.exp(3), math.exp(2), math.exp(1)] + [1.0] * 7},
    "portfolio_concentration": {"weights": {"a": 2, "b": 1, "c": 1}, "k": 1},
    "asymmetry_analysis": {"options": {"safe": [[1, 1]], "risky": [[0.5, 10], [0.5, -6]]}, "ruin_bound": 5},
    "regenerative_impact_analysis": {"plans": {"A": {"p": 5, "q": -1}, "B": {"p": 2, "q": 1}}},
}


@pytest.fixture
def registry():
    return registry_view()


@pytest.fixture(autouse=True)
def no_index(tmp_path, monkeypatch):
    monkeypatch.setattr(compiler, "EVIDENCE_INDEX", tmp_path / "index.json")


def analysis(op, block=None):
    return compiler.MODEL_FUNCTIONS[op](CASES[op] if block is None else block)


def plan():
    return {"requirements": [], "prefer": [], "notes": [], "dissent": [], "evaluate": []}


def compile_(registry, models=None, data=None, geometry=None, **extra):
    body = {"geometry": geometry or {}, "data": data or {}, **extra}
    if models is not None:
        body["models"] = models
    return reason({"problem_id": "p", "compile": body}, registry=registry)


# ------------------------------------------------------------------ registration and signatures
def test_every_section_6_model_is_now_an_executable_operator():
    ops = {op.operator_id: op for op in compiler.OPERATORS}
    assert set(NEW) <= set(ops) and len(NEW) == 19 and compiler.MODEL_KEYS == NEW
    assert len(compiler.DIRECTIVE_MODELS) == 33
    for model, target in compiler.DIRECTIVE_MODELS.items():
        assert target in ops, model                       # executed, no longer only "carried elsewhere"
    for op_id in NEW:
        op = ops[op_id]
        assert op.effect_kind in ("representation", "candidate_set", "evidence_request", "evaluation")
        assert all([op.problem_signatures, op.transformation, op.required_inputs, op.outputs, op.evidence_type,
                    op.cost, op.latency, op.benchmark]), op_id
        assert op.problem_signatures[0].startswith(f"compile.models.{op_id}")


@pytest.mark.parametrize("op_id", NEW)
def test_operator_applies_exactly_when_its_inputs_are_declared(op_id):
    op = {o.operator_id: o for o in compiler.OPERATORS}[op_id]
    g = compiler.CompetencyGeometry.parse({"consequence_class": "financial", "multi_actor": True,
                                           "graph_structure": True})
    other = next(k for k in NEW if k != op_id)
    assert op.applies(g, {"models": {op_id: CASES[op_id]}})
    assert not op.applies(g, {})
    assert not op.applies(g, {"data": {op_id: CASES[op_id], **CASES[op_id]}})     # data never triggers it
    assert not op.applies(g, {"models": {other: CASES[other]}})
    p = plan()
    op.apply(g, {"models": {op_id: CASES[op_id]}}, p)
    assert p["analyses"][op_id] == analysis(op_id)["analysis"]
    assert p["prefer"] == [] and p["evaluate"] == []                # no operator here reroutes a method


# ------------------------------------------------------------------ hand-checked numbers
def test_expected_value():
    a = analysis("expected_value")["analysis"]
    assert a["expected_value"] == pytest.approx({"a": 0.2, "b": 2.0})
    assert a["standard_deviation"] == pytest.approx({"a": math.sqrt(0.96), "b": 6.0})
    assert a["most_probable_payoff"] == {"a": 1.0, "b": 0.0}
    assert (a["best_by_expected_value"], a["best_by_most_probable_payoff"], a["changes_choice"]) == ("b", "a", True)


def test_opportunity_cost():
    out = analysis("opportunity_cost")
    a = out["analysis"]
    assert (a["best_forgone"], a["opportunity_cost"], a["economic_profit"], a["best"]) == ("b", 8.0, -3.0, "b")
    assert len(out["requirements"]) == 1 and "forgoes 'b'" in out["requirements"][0]
    b = analysis("opportunity_cost", {**CASES["opportunity_cost"], "chosen": "b"})
    assert b["analysis"]["economic_profit"] == 3.0 and b["analysis"]["chosen_is_best"] and not b["requirements"]


def test_optionality():
    a = analysis("optionality")["analysis"]
    assert (a["commit_now"], a["commit_now_value"], a["wait_value"], a["option_value"]) == ("build", 3.0, 5.0, 2.0)
    assert a["recommendation"].startswith("keep the option open")
    costly = analysis("optionality", {**CASES["optionality"], "delay_cost": 3})["analysis"]
    assert costly["option_value"] == 0.0 and costly["recommendation"] == "commit now"


def test_counterfactuals():
    out = analysis("counterfactuals")
    assert out["analysis"]["effect"] == {"x": 1.0, "y": 5.0}
    assert (out["analysis"]["best_by_effect"], out["analysis"]["best_by_outcome_alone"]) == ("y", "x")
    assert out["requirements"]


def test_constraint_analysis():
    a = analysis("constraint_analysis")["analysis"]
    assert (a["binding_constraint"], a["max_units"]) == ("mem", 20.0)
    assert a["slack"] == {"cpu": 60.0, "mem": 0.0} and a["limit_by_resource"] == {"cpu": 50.0, "mem": 20.0}


def test_systems_thinking():
    out = analysis("systems_thinking")
    a = out["analysis"]
    assert a["loops"] == [{"nodes": ["a", "b"], "polarity": "reinforcing", "gain": 1.0, "gain_per_link": 1.0}]
    assert a["can_amplify"] and a["variables_in_reinforcing_loops"] == ["a", "b"] and out["requirements"]
    damped = analysis("systems_thinking", {"links": [["a", "b", 0.5], ["b", "a", -0.5]]})["analysis"]
    assert damped["loops"][0]["polarity"] == "balancing" and damped["max_loop_gain_per_link"] == pytest.approx(0.5)
    assert not damped["can_amplify"] and damped["balancing"] == 1


def test_control_point_analysis_routes_to_the_flow_genomes_and_their_verifiers():
    a = analysis("control_point_analysis")["analysis"]
    assert a["max_flow"] == 3 and a["control_points"] == [["a", "t", 1], ["s", "t", 2]]
    assert a["independently_verified"] and "flow_maxflow" in a["routed_to"]
    v = analysis("control_point_analysis", {"edges": [["s", "a"], ["a", "t"], ["s", "b"], ["b", "t"]],
                                            "source": "s", "target": "t"})["analysis"]
    assert v["kind"] == "vertex" and v["control_points"] == ["a", "b"] and v["separating_size"] == 2
    assert v["independently_verified"] and "graph_node_cut_exact" in v["routed_to"]


def test_dependency_analysis():
    out = analysis("dependency_analysis")
    a = out["analysis"]
    # failure propagates: db takes down app and auth directly and ui through app (3, though only 2 are direct)
    assert a["transitive_dependents"] == {"app": 1, "auth": 2, "db": 3, "ui": 0}
    assert a["direct_dependents"] == {"app": 1, "auth": 1, "db": 2, "ui": 0}
    assert a["most_critical"] == "db" and a["build_order"] == ["db", "auth", "app", "ui"] and a["acyclic"]
    assert a["articulation_points"] == ["app"] and out["requirements"]
    cyc = analysis("dependency_analysis", {"depends_on": {"a": ["b"], "b": ["a"]}})
    assert not cyc["analysis"]["acyclic"] and cyc["analysis"]["build_order"] is None
    assert any("cycle" in r for r in cyc["requirements"])


def test_backcasting():
    a = analysis("backcasting")["analysis"]
    assert a["plan"] == ["build", "test", "ship"] and a["not_needed"] == ["marketing"]
    assert (a["work"], a["critical_path_length"], a["already_done"]) == (6.0, 6.0, ["design"])


def test_weakest_link_reasoning():
    a = analysis("weakest_link_reasoning")["analysis"]
    assert (a["weakest_link"], a["chain_strength"]) == ("b", 0.5)
    assert a["gap_to_next"] == pytest.approx(0.3) and a["series_reliability"] == pytest.approx(0.36)


def test_marginal_analysis():
    out = analysis("marginal_analysis")
    a = out["analysis"]
    assert [(s["marginal_benefit"], s["marginal_cost"]) for s in a["steps"]] == [(10, 4), (6, 5), (3, 6)]
    assert (a["recommended_quantity"], a["net_at_recommended"], a["max_net_quantity"]) == (2.0, 7.0, 2.0)
    assert a["agrees_with_max_net"] and not out["dissent"]
    bumpy = analysis("marginal_analysis", {"levels": [{"quantity": 0, "benefit": 0, "cost": 0},
                                                      {"quantity": 1, "benefit": 1, "cost": 2},
                                                      {"quantity": 2, "benefit": 20, "cost": 4}]})
    assert bumpy["analysis"]["recommended_quantity"] == 0.0 and bumpy["analysis"]["max_net_quantity"] == 2.0
    assert bumpy["dissent"]                                   # a non-concave case is reported, not hidden


def test_power_law_reasoning_is_the_hill_estimator():
    out = analysis("power_law_reasoning")
    a = out["analysis"]
    # k = int(sqrt(10)) = 3, threshold 1: H = (3 + 2 + 1) / 3 = 2, alpha = 0.5
    assert (a["k"], a["threshold"]) == (3, 1.0) and a["tail_index"] == pytest.approx(0.5)
    assert a["mean_unreliable"] and a["mean_undefined"] and out["requirements"]
    thin = analysis("power_law_reasoning", {"samples": [1.1, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0], "k": 2})
    assert thin["analysis"]["tail_index"] == pytest.approx(2 / math.log(1.1)) and not thin["requirements"]


def test_portfolio_concentration():
    out = analysis("portfolio_concentration")
    a = out["analysis"]
    assert a["shares"] == {"a": 0.5, "b": 0.25, "c": 0.25} and a["hhi"] == pytest.approx(0.375)
    assert a["effective_number"] == pytest.approx(1 / 0.375) and (a["top_k"], a["top_k_share"]) == (["a"], 0.5)
    assert a["concentrated"] and out["requirements"]
    even = analysis("portfolio_concentration", {"weights": {f"h{i}": 1 for i in range(8)}})
    assert even["analysis"]["hhi"] == pytest.approx(0.125) and not even["requirements"]


def test_asymmetry_analysis():
    out = analysis("asymmetry_analysis")
    a = out["analysis"]
    assert a["options"]["risky"]["expected_value"] == 2.0 and a["options"]["risky"]["max_loss"] == 6.0
    assert (a["recommended"], a["best_by_expected_value"], a["changes_choice"]) == ("safe", "risky", True)
    assert out["requirements"]
    free = analysis("asymmetry_analysis", {"options": CASES["asymmetry_analysis"]["options"]})["analysis"]
    assert free["options"]["risky"]["gain_to_loss"] == pytest.approx(5 / 3) and free["recommended"] == "safe"


def test_regenerative_impact_analysis():
    out = analysis("regenerative_impact_analysis")
    a = out["analysis"]
    assert a["plans"]["A"]["worse_off"] == ["q"] and a["plans"]["B"]["no_one_worse_off"]
    assert (a["recommended"], a["best_by_total"]) == ("B", "A") and out["requirements"]
    none = analysis("regenerative_impact_analysis", {"plans": {"A": {"p": 5, "q": -1}}})
    assert none["analysis"]["recommended"] is None and "every plan" in none["requirements"][0]


def test_bayesian_updating_discrete_and_routed_beta():
    out = analysis("bayesian_updating")
    a = out["analysis"]
    assert a["posterior"]["sick"] == pytest.approx(0.0099 / 0.0594) and a["evidence_probability"] == pytest.approx(
        0.0594)
    assert (a["most_probable"], a["most_likely_by_evidence_alone"]) == ("well", "sick") and out["notes"]
    beta = analysis("bayesian_updating", {"alpha": 1, "beta": 1, "successes": 3, "failures": 1})["analysis"]
    assert beta["posterior"]["mean"] == pytest.approx(4 / 6) and "solvers.py::bayesian" in beta["routed_to"]


def test_fermi_decomposition_routes_to_the_fermi_solver():
    from greg.cognition.solvers import fermi
    out = analysis("fermi_decomposition")
    assert out["analysis"]["range"] == fermi(CASES["fermi_decomposition"], {})["output"]
    assert out["analysis"]["range"]["central"] == 40.0 and out["analysis"]["dominant_variable"] == "x"
    assert "solvers.py::fermi" in out["analysis"]["routed_to"]


def test_stances_add_their_typed_slots():
    fp = analysis("first_principles")
    assert [p["status"] for p in fp["analysis"]["premises"]] == ["UNVERIFIED", "UNVERIFIED"]
    assert len(fp["requirements"]) == 3 and fp["analysis"]["analogies_not_premises"] == ["it worked for a competitor"]
    open_ = analysis("steelmanning")
    assert open_["analysis"]["status"] == "OPEN" and open_["dissent"] == ["steelman against 'ship now': OPEN: not yet "
                                                                           "stated"]
    stated = analysis("steelmanning", {"position": "ship now", "opposing_case": "the fix is untested"})
    assert stated["analysis"]["status"] == "STATED" and "the fix is untested" in stated["dissent"][0]


@pytest.mark.parametrize("op_id,bad", [
    ("expected_value", {"options": {"a": [[0.5, 1], [0.4, 2]]}}),             # probabilities do not sum to 1
    ("opportunity_cost", {"options": {"a": 1, "b": 2}, "chosen": "z"}),
    ("optionality", {"probabilities": {"s": 1}, "actions": {"a": {"t": 1}}}),
    ("constraint_analysis", {"capacities": {"a": 1}, "per_unit": {"a": 0}}),
    ("systems_thinking", {"links": [["a", "b", 0]]}),
    ("control_point_analysis", {"edges": [["s", "t", 1]], "source": "s", "sink": "x"}),
    ("backcasting", {"goal": "g", "requires": {"g": ["h"], "h": ["g"]}}),
    ("power_law_reasoning", {"samples": [1, 2, 3]}),
    ("bayesian_updating", {"prior": {"a": 0.5, "b": 0.5}, "likelihoods": [{"a": 0.5}]}),
    ("expected_value", {"options": {"a": [[1, 1]]}, "extra": 1}),
])
def test_malformed_declarations_are_refused_not_guessed(op_id, bad):
    with pytest.raises(CognitionError):
        compiler.MODEL_FUNCTIONS[op_id](bad)


# ------------------------------------------------------------------ the receipt and authority
def test_models_only_request_is_analyzed_with_every_operator_in_the_receipt(registry):
    from greg.missions import unanswered
    r = compile_(registry, CASES)
    assert r["state"] == "ANALYZED" and r["selection_level"] == "declared_mental_models"
    assert set(r["operator_analyses"]) == set(NEW) and r["result"]["operator_analyses"] == r["operator_analyses"]
    applied = {t["operator_id"]: t for t in r["transformations"]}
    for op_id in NEW:
        assert applied[op_id]["analysis_digest"] == digest(r["operator_analyses"][op_id])
    assert r["authority_created"] is False and r["authority_state"] == "EXISTING_KERNEL_GATE_REQUIRED"
    assert not r["intermediate_receipts"] and r["selected_receipt"] is None
    assert unanswered(r) == "ANALYZED"            # the compiler's own arithmetic is not an answer of a method
    assert any(d.startswith("steelman against") for d in r["dissent"])
    assert any(q.startswith("first principles: verify premise") for q in r["requirements"])


def test_operators_beside_data_change_no_route_and_only_add_their_records(registry):
    from greg.cognition.genomes.flow import maxflow_instance
    for cid in ("cognition.flow_maxflow",):
        registry.set_state(cid, "ATTACHED")
    data = maxflow_instance(3)[0]
    geometry = {"geometry": "optimization", "graph_structure": True}
    before = compile_(registry, data=data, geometry=geometry)
    after = compile_(registry, {"expected_value": CASES["expected_value"],
                                "steelmanning": CASES["steelmanning"]}, data=data, geometry=geometry)
    assert "operator_analyses" not in before                  # an earlier request's receipt keeps its shape
    for key in ("state", "method_or_composition_selected", "selection_level", "methods_considered",
                "methods_rejected", "authority_state", "authority_created"):
        assert before[key] == after[key], key
    # the max-flow value is unique; one optimal flow among several is returned, so only the value is compared
    assert before["result"]["value"] == after["result"]["value"]
    assert set(after) - set(before) == {"operator_analyses"}
    assert [t for t in after["transformations"] if t["operator_id"] not in NEW] == before["transformations"]
    assert set(after["requirements"]) - set(before["requirements"]) == {
        "steelmanning: state the strongest case against 'ship now' before acting"}


def test_operators_never_create_authority_or_bypass_the_constitutional_route(registry):
    r = compile_(registry, CASES, geometry={"geometry": "legal"})
    assert r["state"] == "HUMAN_JUDGMENT_REQUIRED" and "operator_analyses" not in r
    r = compile_(registry, CASES, consequence={"lawful": False})
    assert r["state"] == "PROHIBITED" and "operator_analyses" not in r
    r = compile_(registry, CASES, geometry={"consequence_class": "financial"})
    assert r["authority_created"] is False and r["authority_state"] == "EXISTING_KERNEL_GATE_REQUIRED"
    text = repr(r["operator_analyses"]).lower()
    assert "authoriz" not in text and "grant" not in text


def test_unknown_or_empty_models_are_refused(registry):
    with pytest.raises(CognitionError):
        compile_(registry, {"omniscience": {}})
    with pytest.raises(CognitionError):
        compile_(registry, {})
    with pytest.raises(CognitionError):
        compile_(registry, {"expected_value": {"options": {"a": [[2, 1]]}}})


# ------------------------------------------------------------------ the effect benchmark
def _effects():
    spec = importlib.util.spec_from_file_location("compiler_operator_effects",
                                                  ROOT / "scripts" / "compiler_operator_effects.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_computing_operator_quotes_its_measured_effect_benchmark():
    effects = _effects()
    ops = {op.operator_id: op for op in compiler.OPERATORS}
    computing = set(NEW) - set(STANCES) - set(ROUTES)
    assert set(effects.BENCHMARKS) == computing
    for op_id in sorted(computing):
        result = effects.measure(op_id)
        assert result["n"] == 200 and result["wins"] + result["ties"] + result["losses"] == 200
        assert effects.summary(result) in ops[op_id].benchmark, op_id
        assert result == effects.measure(op_id)                 # seeded: the same numbers every run
    for op_id in STANCES:
        assert ops[op_id].benchmark.startswith("stance: no decision-quality benchmark")
    for op_id in ROUTES:
        assert ops[op_id].benchmark.startswith("routes: no operator effect benchmark")


def test_the_effect_benchmark_reports_a_loss_as_measured():
    # asymmetry under a ruin bound gave up survival on these problems; it is reported, not tuned away
    result = _effects().measure("asymmetry_analysis")
    assert result["delta"] < 0 and result["losses"] > result["wins"]
