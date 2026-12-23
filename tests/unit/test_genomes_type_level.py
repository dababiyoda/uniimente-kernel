"""Type-level guarantees genome (Hindley-Milner principal types with certificates): contract, withheld registration,
canonical path, known principal types and refutations, the independent algorithm W, the typing-derivation checker,
refutation of corrupted answers and forged certificates, the monomorphic baseline, the compiler-style competitor,
abstention, invalid input, scoring and determinism.

Development seeds 0-9 only; held-out admission seeds are never generated here.
"""
from __future__ import annotations

import copy
import json

import pytest

from greg.cognition import catalog, worlds
from greg.cognition.genomes import formal_types as ft
from greg.cognition.genomes import library
from greg.cognition.genomes.contract import GenomeError, IntelligenceGenome

FAMILY = "formal_type_infer"
ITEM = ft.INTELLIGENCES[0]
BUDGET = {"latency_s": 8.0, "compute": 100000}
_CACHE: dict = {}


def dev(seed):
    assert 0 <= seed < 10                                      # never a held-out seed
    if seed not in _CACHE:
        _CACHE[seed] = ITEM.instance(seed)
    data, truth = _CACHE[seed]
    return copy.deepcopy(data), truth


def req(term):
    return {"term": ft.wire_term(term), "constants": copy.deepcopy(ft.CONSTANTS)}


def node(term, path):
    """The wire node index of the subterm at ``path`` (child positions from the root)."""
    return ft._inputs(req(term)).index[tuple(path)]


def V(x):
    return ["var", x]


def app(*xs):
    out = xs[0]
    for x in xs[1:]:
        out = ["app", out, x]
    return out


def lam(x, body):
    return ["lam", x, body]


def _ok(data, out):
    return all(ITEM.verify(data, out["output"], out["certificate"]).values())


ID_TWICE = ["let", "id", lam("x", V("x")),
            app(V("pair"), app(V("id"), ["int", 1]), app(V("id"), ["bool", True]))]
S_COMB = lam("x", lam("y", lam("z", app(V("x"), V("z"), app(V("y"), V("z"))))))
LENGTH = ["letrec", "len", lam("l", ["if", app(V("null"), V("l")), ["int", 0],
                                     app(V("plus"), ["int", 1], app(V("len"), app(V("tail"), V("l"))))]), V("len")]
# x is used as an int in the left component and as a bool in the right: each half is well typed on its own
NONLOCAL = lam("x", app(V("pair"), app(V("plus"), V("x"), ["int", 1]), ["if", V("x"), ["int", 1], ["int", 2]]))


# ------------------------------------------------------------------ genome contract and registration
def test_genome_validates_with_declared_identity():
    g = ITEM.genome
    assert isinstance(g, IntelligenceGenome) and g.validate() is g
    assert (g.family, g.layer, g.operation, g.epistemic_class, g.evidence_type, g.dependency) == (
        FAMILY, 3, "infer_principal_type", "deductive", "exact_calculation", None)
    assert g.buildability == "BUILDABLE_NOW" and g.standalone_decision and g.version == "1.0.0"
    assert g.authority_ceiling == g.consequence_limit == "read_only"
    assert any("L3.formal.type_level" in x and "MIND-COVERAGE-2026-10-21" in x for x in g.lineage)
    assert "INTENT-20261007-POLYINTELLIGENCE-MIND-CONTINUATION" in g.lineage
    assert "seeds 0-9 dev" in g.benchmark_suite
    assert g.known_failure_modes and g.counterindications and g.abstention_conditions
    assert ITEM.subregion is not None and ITEM.competitor_deployable
    assert ITEM.competitor is ft.formal_type_compiler and ITEM.baseline is ft.formal_type_monomorphic


def test_registered_in_the_one_catalog_and_withheld():
    assert library.executables()[FAMILY] is ITEM
    assert catalog.FAMILIES[FAMILY] == (3, ("infer_principal_type",), ("deductive",), "genome_certificate", None)
    assert catalog.initial_state(f"cognition.{FAMILY}") == "VERIFIED"       # registered, never auto-attached
    assert worlds.world("genome", FAMILY) == "mathematical_instance"


def test_module_imports_no_heavy_package_at_top_level():
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(ft))
    top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    names = {a.name.split(".")[0] for n in top for a in n.names} | {
        n.module.split(".")[0] for n in top if isinstance(n, ast.ImportFrom) and n.module}
    assert not names & {"numpy", "scipy", "networkx", "ortools", "z3"}


def test_instances_are_deterministic_and_cover_every_regime():
    seen = set()
    for seed in range(10):
        a, ta = ITEM.instance(seed)
        b, tb = ITEM.instance(seed)
        assert a == b and ta == tb
        seen.add(ta["regime"])
        assert ta["typable"] == (ta["principal"] is not None)
        assert ITEM.subregion(a).split("/")[0] in ("let_bound", "let_free")
        assert len(json.dumps(a)) < 64 * 1024
    assert seen == set(ft.REGIMES)


# ------------------------------------------------------------------ known principal types and refutations
@pytest.mark.parametrize("term, expected", [
    (ID_TWICE, "pair int bool"),
    (lam("f", lam("x", app(V("f"), app(V("f"), V("x"))))), "('t0 -> 't0) -> 't0 -> 't0"),
    (S_COMB, "('t0 -> 't1 -> 't2) -> ('t0 -> 't1) -> 't0 -> 't2"),
    (LENGTH, "list 't0 -> int"),
    (app(V("map"), app(V("compose"), V("not"), V("not"))), "list bool -> list bool"),
])
def test_principal_types_of_known_programs(term, expected):
    data = req(term)
    out = ITEM.solve(data, BUDGET)
    assert out["status"] == "ANSWER" and out["output"] == {"typable": True, "type": expected}
    assert ft.w_principal(data) == expected                      # the independent algorithm agrees
    assert _ok(data, out)


@pytest.mark.parametrize("term, blame, kind", [
    (app(V("plus"), ["bool", True], ["int", 1]), [1], "clash"),
    (lam("x", app(V("x"), V("x"))), [2], "occurs"),
    (["var", "nope"], [], "unbound"),
    (NONLOCAL, [2], "clash"),
])
def test_refutations_name_the_minimal_ill_typed_subterm(term, blame, kind):
    data = req(term)
    out = ITEM.solve(data, BUDGET)
    assert out["status"] == "ANSWER" and out["output"] == {"typable": False, "blame": node(term, blame)}
    assert out["certificate"]["refutation"]["kind"] == kind
    assert out["certificate"]["refutation"]["node"] == node(term, blame)
    assert ft.w_minimal(ft.CONSTANTS_NESTED, term, blame)
    assert _ok(data, out)


def test_the_compiler_blames_a_subterm_well_typed_on_its_own_where_the_conflict_is_nonlocal():
    data = req(NONLOCAL)
    assert ft.formal_type_compiler(data)["blame"] == node(NONLOCAL, [2, 2])  # "if x ...", where unification failed
    assert ft.w_context_ok(ft.CONSTANTS_NESTED, NONLOCAL, [2, 2]) is True
    truth = {"typable": False, "principal": None}
    assert ft.formal_type_score(data, truth, ft.formal_type_compiler(data)) == {"quality": 0.5, "category": "correct"}
    assert ft.formal_type_score(data, truth, ITEM.solve(data, BUDGET)["output"]) == {
        "quality": 1.0, "category": "correct"}


def test_the_monomorphic_baseline_rejects_let_polymorphism_and_the_competitor_accepts_it():
    data = req(ID_TWICE)
    assert ft.formal_type_monomorphic(data)["typable"] is False
    assert ft.formal_type_compiler(data) == {"typable": True, "type": "pair int bool"}
    truth = {"typable": True, "principal": "pair int bool"}
    assert ft.formal_type_score(data, truth, ft.formal_type_monomorphic(data))["category"] == "wrong"


def test_a_less_general_type_scores_half_and_an_unrelated_type_is_wrong():
    data = req(lam("x", V("x")))
    truth = {"typable": True, "principal": "'t0 -> 't0"}
    assert ft.formal_type_score(data, truth, {"typable": True, "type": "int -> int"})["quality"] == 0.5
    assert ft.formal_type_score(data, truth, {"typable": True, "type": "int -> bool"}) == {
        "quality": -1.0, "category": "wrong"}
    assert ft.formal_type_score(data, truth, {"typable": True, "type": "int ->"})["category"] == "wrong"
    assert ft.formal_type_score(data, truth, None) == {"quality": 0.0, "category": "abstain"}
    assert ft.formal_type_score(data, truth, {"typable": False, "blame": 0})["category"] == "wrong"


@pytest.mark.parametrize("text", ["int", "'a", "list 'a", "pair int (list bool)", "('a -> 'b) -> list 'a -> list 'b",
                                  "list ('a -> 'a)", "pair ('a -> 'b) 'c -> 'a"])
def test_type_text_round_trips_in_one_canonical_form(text):
    assert ft.render_type(ft.parse_type(text)) == text
    assert ft.render_type(ft.parse_type(f" ( {text} ) ")) == text


@pytest.mark.parametrize("text", ["", "->", "'a ->", "(int", "int)", "'1a", "list 'a 'b)", "a b c ->"])
def test_unreadable_type_text_is_refused(text):
    with pytest.raises(GenomeError):
        ft.parse_type(text)


def test_wire_term_round_trips_and_names_every_subterm():
    data = req(S_COMB)
    r = ft._inputs(data)
    assert r.term == S_COMB and len(r.paths) == len(data["term"]) and r.paths[-1] == []
    assert len(json.dumps(data["term"])) < len(json.dumps(S_COMB)) * 2


# ------------------------------------------------------------------ development seeds: solve, verify, agree with W
@pytest.mark.parametrize("seed", range(10))
def test_solve_answers_verifies_and_scores_the_truth(seed):
    data, truth = dev(seed)
    out = ITEM.solve(data, BUDGET)
    assert out["status"] == "ANSWER"
    assert _ok(data, out), ITEM.verify(data, out["output"], out["certificate"])
    assert ITEM.score(data, truth, out["output"]) == {"quality": 1.0, "category": "correct"}
    assert out["output"]["typable"] == truth["typable"]
    if truth["typable"]:
        assert out["output"]["type"] == truth["principal"]
    else:
        assert out["output"]["blame"] == truth["leftmost_minimal_blame"]
    # the answer fits the cognition path: certificate lists and strings within receipt retention, under 256 KiB
    from greg.cognition.contracts import retained_data, strict_data
    retained_data(out)
    strict_data({"payload": {"certificate": out["certificate"]}})
    strict_data(data)
    assert len(json.dumps(out)) < 256 * 1024
    assert ITEM.solve(copy.deepcopy(data), BUDGET) == out                 # deterministic


@pytest.mark.parametrize("seed", range(10))
def test_competitor_decides_exactly_like_the_candidate(seed):
    data, truth = dev(seed)
    comp = ft.formal_type_compiler(data)
    assert comp["typable"] == truth["typable"]
    if truth["typable"]:
        assert comp["type"] == truth["principal"]


# ------------------------------------------------------------------ corruptions are refuted
def _typable_answer():
    for seed in range(10):
        data, truth = dev(seed)
        if truth["typable"] and ft.formal_type_subregion(data).startswith("let_bound"):
            return data, ITEM.solve(data, BUDGET)
    raise AssertionError("no typable development instance")


def _ill_typed_answer():
    term = ["let", "g", lam("y", V("y")), NONLOCAL]
    data = req(term)
    return term, data, ITEM.solve(data, BUDGET)


def _records(cert):
    return [r for chunk in cert["derivation"]["nodes"] for r in chunk]


def _table(cert):
    return [e for chunk in cert["derivation"]["types"] for e in chunk]


def _rechunk(cert, records=None, table=None):
    out = copy.deepcopy(cert)
    if records is not None:
        out["derivation"]["nodes"] = [records[i:i + ft.TI_CHUNK] for i in range(0, len(records), ft.TI_CHUNK)]
    if table is not None:
        out["derivation"]["types"] = [table[i:i + ft.TI_CHUNK] for i in range(0, len(table), ft.TI_CHUNK)]
    return out


def test_typable_answer_corruptions_are_refuted():
    data, out = _typable_answer()
    assert _ok(data, out)
    cert = out["certificate"]
    t = out["output"]["type"]
    recs, table = _records(cert), _table(cert)
    int_id = table.index(["int"]) if ["int"] in table else None
    bool_id = table.index(["bool"]) if ["bool"] in table else None
    forged = [({"typable": False, "blame": 0}, cert),
              ({"typable": True, "type": "int"}, cert),
              ({"typable": True, "type": t, "extra": 1}, cert),
              ({"typable": True, "type": t.replace("'t0", "'q")}, cert) if "'t0" in t else None,
              ({"typable": True, "type": f"({t})"}, cert),                              # not the canonical text
              (out["output"], {})]
    if int_id is not None and bool_id is not None:                                     # a node retyped
        k = next(k for k, r in enumerate(recs) if r["t"] == int_id)
        bad = copy.deepcopy(recs)
        bad[k]["t"] = bool_id
        forged.append((out["output"], _rechunk(cert, records=bad)))
    k = next(k for k, r in enumerate(recs) if r.get("i"))                              # an instantiation dropped
    bad = copy.deepcopy(recs)
    bad[k]["i"].popitem()
    forged.append((out["output"], _rechunk(cert, records=bad)))
    k = next(k for k, r in enumerate(recs) if "s" in r and r["s"]["forall"])           # a scheme under-quantified
    bad = copy.deepcopy(recs)
    bad[k]["s"]["forall"] = bad[k]["s"]["forall"][1:]
    forged.append((out["output"], _rechunk(cert, records=bad)))
    k = next(k for k, r in enumerate(recs) if "b" in r)                                # a binder retyped
    bad = copy.deepcopy(recs)
    bad[k]["b"] = len(table)
    forged.append((out["output"], _rechunk(cert, records=bad, table=table + [["list", recs[k]["b"]]])))
    forged.append((out["output"], _rechunk(cert, records=recs[:-1])))                 # a record missing
    forged.append((out["output"], _rechunk(cert, table=table + [["list", len(table)]])))   # a forward reference
    forged = [f for f in forged if f is not None]
    assert len(forged) >= 10
    for output, c in forged:
        assert not all(ITEM.verify(data, output, c).values()), (output, list(c))


def test_a_crafted_type_table_cannot_blow_up_the_checker():
    data, out = _typable_answer()
    table = ["a"] + [["pair", i, i] for i in range(60)]                     # 2^60 nodes if expanded naively
    recs = copy.deepcopy(_records(out["certificate"]))
    recs[-1]["t"] = len(table) - 1
    checks = ITEM.verify(data, out["output"], _rechunk(out["certificate"], records=recs, table=table))
    assert checks["derivation_checks"] is False


def test_an_instance_of_the_principal_type_is_refuted_even_with_a_valid_derivation():
    term = lam("x", V("x"))
    data = req(term)
    out = ITEM.solve(data, BUDGET)
    assert out["output"]["type"] == "'t0 -> 't0"
    cert = {"derivation": {"types": [[["int"], ["->", 0, 0]]], "nodes": [[{"t": 0, "i": {}}, {"t": 1, "b": 0}]]}}
    checks = ITEM.verify(data, {"typable": True, "type": "int -> int"}, cert)
    assert checks["derivation_checks"] and not checks["principal_type"]    # sound but not most general


def test_ill_typed_answer_corruptions_are_refuted():
    term, data, out = _ill_typed_answer()
    assert out["output"] == {"typable": False, "blame": node(term, [3, 2])} and _ok(data, out)
    cert = out["certificate"]
    for blame in ([3], [3, 2, 2], [3, 2, 2, 1], [3, 2, 1]):                # parent, well-typed parts
        assert not all(ITEM.verify(data, {"typable": False, "blame": node(term, blame)}, cert).values()), blame
    for output in ({"typable": False, "blame": len(data["term"])}, {"typable": False, "blame": -1},
                   {"typable": False, "blame": "3"}, {"typable": True, "type": "int"}, {"typable": False}):
        assert not all(ITEM.verify(data, output, cert).values()), output
    bad = copy.deepcopy(cert)
    bad["refutation"]["kind"] = "made_up"
    assert not all(ITEM.verify(data, out["output"], bad).values())
    bad = copy.deepcopy(cert)
    bad["refutation"]["node"] = 0
    assert not all(ITEM.verify(data, out["output"], bad).values())
    assert not all(ITEM.verify(data, out["output"], {}).values())


def test_a_minimal_blame_that_is_not_the_leftmost_is_refuted_by_verify_but_scored_minimal():
    # two independent ill-typed components: the second one is minimal too, but the canonical blame is the first
    term = app(V("pair"), app(V("plus"), ["bool", True], ["int", 1]), app(V("not"), ["int", 2]))
    data = req(term)
    out = ITEM.solve(data, BUDGET)
    assert out["output"]["blame"] == node(term, [1, 2, 1])
    other = {"typable": False, "blame": node(term, [2])}
    assert ft.w_minimal(ft.CONSTANTS_NESTED, term, [2])
    assert not all(ITEM.verify(data, other, {"refutation": {"node": other["blame"], "kind": "clash"}}).values())
    assert ITEM.score(data, {"typable": False, "principal": None}, other)["quality"] == 1.0


# ------------------------------------------------------------------ abstention and invalid input
def test_abstains_when_a_type_exceeds_the_cap(monkeypatch):
    monkeypatch.setattr(ft, "TI_MAX_TYPE", 5)
    out = ITEM.solve(req(S_COMB), BUDGET)
    assert out["status"] == "UNKNOWN" and out["output"] is None and "type size" in out["missing"]


def test_abstains_when_the_latency_budget_is_exhausted_during_the_descent():
    out = ITEM.solve(req(NONLOCAL), {"latency_s": -1.0})
    assert out["status"] == "UNKNOWN" and "latency budget" in out["missing"]


@pytest.mark.parametrize("bad", [
    None, {}, {"term": []}, {"term": [["var"]]}, {"term": [["lam", 3, 0]]}, {"term": [["int", True]]},
    {"term": [["bool", 1]]}, {"term": [["frob", 1]]},
    {"term": [["var", "x"], ["app", 0, 0]]},                                   # a node used twice
    {"term": [["var", "x"], ["var", "y"]]},                                    # an orphan
    {"term": [["lam", "x", 0]]},                                               # a self reference
    {"term": [["app", 1, 2], ["var", "f"], ["var", "x"]]},                     # a forward reference
    {"term": [["var", "x"]], "constants": {"c": {"type": "'a"}}},
    {"term": [["var", "x"]], "constants": {"c": {"forall": [], "type": "'a"}}},          # unquantified variable
    {"term": [["var", "x"]], "constants": {"c": {"forall": ["a"], "type": "'a ->"}}},
    {"term": [["var", "x"]], "constants": {"c": {"forall": ["a"], "type": ["->", "a", "a"]}}},
    {"term": [["var", "x"]], "extra": 1},
])
def test_invalid_input_raises_a_genome_error(bad):
    with pytest.raises(GenomeError):
        ITEM.solve(bad, BUDGET)


def test_a_term_above_the_node_cap_is_refused():
    nodes = [["int", 0]]
    while len(nodes) <= ft.TI_MAX_NODES:
        nodes += [["var", "not"], ["app", len(nodes), len(nodes) - 1]]
    with pytest.raises(GenomeError):
        ITEM.solve({"term": nodes, "constants": ft.CONSTANTS}, BUDGET)


def test_abstains_when_the_answer_would_exceed_the_transport_limit(monkeypatch):
    monkeypatch.setattr(ft, "TI_MAX_ANSWER", 200)
    out = ITEM.solve(req(S_COMB), BUDGET)
    assert out["status"] == "UNKNOWN" and "answer size" in out["missing"]


# ------------------------------------------------------------------ canonical path
def test_canonical_path_withholds_until_attached_and_creates_no_authority():
    from greg.cognition.cortex import reason, registry_view
    registry = registry_view()
    data, truth = dev(0)
    request = {"problem_id": "type-level-dev", "operation": "infer_principal_type", "data": data,
               "geometry": {"latency_limit": 30}}
    assert reason(request, registry=registry)["abstention_state"] == "CAPABILITY_DEFICIT"
    registry.set_state(f"cognition.{FAMILY}", "ATTACHED")
    r = reason(request, registry=registry)
    assert r["abstention_state"] == "NONE" and r["proof_type"] == "genome_certificate"
    assert r["proof_artifact"]["evidence_type"] == "exact_calculation"
    assert r["evaluator_result"]["verdict"] == "STRUCTURALLY_VERIFIED" and r["authority_created"] is False
    assert ITEM.score(data, truth, r["output"])["category"] == "correct"
