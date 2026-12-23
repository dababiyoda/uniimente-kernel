"""The model-gated evaluations of B.G1 and B.G7: instrument checks, and acceptance tests that need a real run.

Scripted clients exercise the instruments on development data only; nothing here runs an arm on a held-out item. The
two ``accepted_result`` tests are the acceptance checks. They re-derive the verdict of a stored held-out run and skip,
with the exact reason, when there is none: a skip is not a pass.
"""
from __future__ import annotations

import csv
import inspect
import json
import os
from pathlib import Path
import re
from types import SimpleNamespace

import pytest
import yaml

from cortex.evaluation import crossgeo_loss as L
from cortex.evaluation import crossgeo_suite as X
from cortex.evaluation.model_baselines import common as C
from cortex.evaluation.model_baselines import crossgeo_v04 as B1
from cortex.evaluation.model_baselines import geometry_requests as B7
from cortex.evaluation.model_baselines import labels as G
from cortex.evaluation.model_baselines import template_router as T
from cortex.evaluation.model_baselines import tool_arm

RESULT = os.getenv("GREG_MODEL_BASELINE_RESULT")
PINNED = SimpleNamespace(model=C.PINS["model"], max_tokens=C.PINS["max_tokens"],
                         timeout_seconds=C.PINS["timeout_seconds"])
FORMAL = {"variables": [{"name": "x", "sort": "int", "lo": 0, "hi": 9}],
          "constraints": [{"id": "C1", "expr": ["<=", "x", 5]}], "query": {"kind": "feasibility"}}
ESTIMATE = {"target": {"name": "t", "unit": "count"}, "expression": ["*", "a", {"const": 2}],
            "variables": [{"name": "a", "unit": "count", "low": 1, "high": 9}]}
TEXT = "Can all six crates fit on one pallet by noon?"
QUOTE = ["fit on one pallet"]


class Scripted:
    """A client that answers from a function, with the pinned settings; it is not a model."""

    config = PINNED

    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def complete(self, system, user):
        self.calls.append((system, user))
        out = self.reply(system, user) if callable(self.reply) else self.reply.pop(0)
        if isinstance(out, Exception):
            raise out
        return out if isinstance(out, str) else json.dumps(out)


def _not_accepted(module) -> str:
    if RESULT:
        return ""
    client, _, reason = C.model_or_reason()
    return "no held-out result (GREG_MODEL_BASELINE_RESULT is unset). " + (
        f"No model to make one: {reason}" if client is None else
        f"The pinned model is present: python -m {module.__name__} run --partition heldout --out FILE")


# ---------------------------------------------------------------- the acceptance checks
@pytest.mark.parametrize("module", [B1, B7], ids=["crossgeo_v04", "geometry_requests"])
def test_accepted_result(module):
    if reason := _not_accepted(module):
        pytest.skip(reason)
    result = json.loads(Path(RESULT).read_text(encoding="utf-8"))
    if module is B1:
        assert {b: result["arms"].get(b, {}).get("status") for b in L.DECLARED_BASELINES} == \
            dict.fromkeys(L.DECLARED_BASELINES, "RUN")
    assert module.recheck(result)["verdict"] == "PASS"


# ---------------------------------------------------------------- freeze, pins and gating
@pytest.mark.parametrize("module", [B1, B7])
def test_the_committed_freeze_binds_the_instrument_as_it_stands(module):
    bound = C.check_freeze(module.FREEZE, module.inputs(), module.system())
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", bound["freeze_sha256"])
    assert module.PREREG in module.inputs()["code"]


@pytest.mark.parametrize("module", [B1, B7])
def test_any_changed_input_is_refused_and_moved_system_code_is_reported(module, tmp_path):
    inputs, system = module.inputs(), module.system()
    with pytest.raises(C.Refused, match="no freeze"):
        C.check_freeze(tmp_path / "none.json", inputs, system)
    for key in inputs:
        with pytest.raises(C.Refused, match=re.escape(f"['{key}']")):
            C.check_freeze(module.FREEZE, {**inputs, key: "changed"}, system)
    moved = {**json.loads(module.FREEZE.read_text())["system"], "cortex/new.py": "sha256:0"}
    assert C.check_freeze(module.FREEZE, inputs, moved)["system_changed_since_freeze"] == ["cortex/new.py"]
    with pytest.raises(C.Refused, match="overwrite"):
        C.write_freeze(module.FREEZE, "x", inputs, system)


def test_a_committed_verdict_closes_the_held_out_set_and_a_not_run_does_not(tmp_path):
    path = tmp_path / "a" / "heldout-result.json"
    C.write_json(path, {"freeze": {"freeze_sha256": "sha256:f"}, "verdict": {"verdict": "NOT_RUN"}})
    C.refuse_second_look("sha256:f", tmp_path)
    C.write_json(path, {"freeze": {"freeze_sha256": "sha256:f"}, "verdict": {"verdict": "INCONCLUSIVE"}})
    C.refuse_second_look("sha256:other", tmp_path)
    with pytest.raises(C.Refused, match="one look"):
        C.refuse_second_look("sha256:f", tmp_path)


def _store(tmp_path, license_text, pin=True, monkeypatch=None):
    """A minimal Ollama store holding the pinned name, with the given license text."""
    import hashlib
    sha = lambda b: hashlib.sha256(b).hexdigest()   # noqa: E731
    blobs = tmp_path / "blobs"
    blobs.mkdir(parents=True)
    layers = []
    for media, data in (("application/vnd.ollama.image.license", license_text.encode()),
                        ("application/vnd.ollama.image.model", b"weights")):
        (blobs / f"sha256-{sha(data)}").write_bytes(data)
        layers.append({"mediaType": media, "digest": f"sha256:{sha(data)}", "size": len(data)})
    raw = json.dumps({"schemaVersion": 2, "config": layers[1], "layers": layers}).encode()
    name, tag = C.PINS["model"].split(":")
    target = tmp_path / "manifests/registry.ollama.ai/library" / name / tag
    target.parent.mkdir(parents=True)
    target.write_bytes(raw)
    if pin:
        monkeypatch.setitem(C.PINS, "manifest_sha256", sha(raw))
    return str(tmp_path)


def test_only_the_pinned_digest_with_a_cleared_license_is_the_model(tmp_path, monkeypatch):
    with pytest.raises(C.Refused, match="no Ollama store"):
        C.model_identity(str(tmp_path / "empty"))
    other = _store(tmp_path / "other", "x", pin=False)
    with pytest.raises(C.Refused, match="not the pinned"):
        C.model_identity(other)
    held = _store(tmp_path / "held", "All rights reserved.", monkeypatch=monkeypatch)
    with pytest.raises(C.Refused, match="held by GREG's license reader"):
        C.model_identity(held)


@pytest.mark.parametrize("key, value", [("model", "tiny:1b"), ("max_tokens", 16), ("timeout_seconds", 5.0)])
def test_a_client_with_other_settings_is_not_the_baseline(key, value):
    client = Scripted(["{}"])
    client.config = SimpleNamespace(**{**vars(PINNED), key: value})
    got, identity, reason = C.model_or_reason(client)
    assert (got, identity, client.calls) == (None, None, []) and key in reason


def test_without_the_pinned_model_both_report_not_run_with_the_reason_and_score_nothing(monkeypatch, tmp_path):
    monkeypatch.setenv("OLLAMA_MODELS", str(tmp_path))
    client = Scripted(lambda s, u: "{}")
    crossgeo = B1.run("dev", client=client)
    assert crossgeo["verdict"]["verdict"] == "NOT_RUN" and "no Ollama store" in crossgeo["verdict"]["reasons"][0]
    assert crossgeo["rows"] == {} and crossgeo["arms"]["always_llm"]["status"] == "NOT_RUN"
    requests = B7.run("dev", client=client)
    assert requests["verdict"]["verdict"] == "NOT_RUN" and "rows" not in requests
    assert client.calls == []


# ---------------------------------------------------------------- B.G1 items
def test_the_held_out_items_are_new_and_meet_the_declared_counts():
    items = json.loads(B1.SUITE.read_text())["items"]
    assert {s: sum(i["stratum"] == s for i in items) for s in B1.COUNTS} == B1.COUNTS
    assert len({i["item_id"] for i in items}) == len({X._problem_digest(i) for i in items}) == len(items)
    earlier = {X._problem_digest(i) for p in (B1.C.HERE.parent / "suites").glob("crossgeo-*-v*.json")
               for i in json.loads(p.read_text())["items"]}
    assert earlier and not earlier & {X._problem_digest(i) for i in items}


def test_the_suite_rebuilds_byte_identically_and_leaves_the_generator_module_unchanged(tmp_path):
    before = json.dumps([X.VARIANTS, X.SEEDS, X.NAMES, X.EVIDENCE_TOPICS, X.DOMAINS], default=str)
    B1.build(tmp_path / "s.json")
    assert (tmp_path / "s.json").read_bytes() == B1.SUITE.read_bytes()
    assert json.dumps([X.VARIANTS, X.SEEDS, X.NAMES, X.EVIDENCE_TOPICS, X.DOMAINS], default=str) == before


# ---------------------------------------------------------------- B.G1 arms, on development items
def _dev(family):
    return next(i for i in B1.load("dev") if i["families"][0] == family)


def test_tool_llm_runs_the_named_solver_and_its_answer_scores_as_correct():
    item = _dev("unsat_schedule")
    client = Scripted([{"tool": "solve_formal"},
                       {"disposition": "recommend", "answer": {"feasible": False}, "confidence": 0.9}])
    out = tool_arm.tool_llm(item, client)
    assert out["tools"] == ["solve_formal"] and out["model_calls"] == 2
    seen = json.loads(client.calls[1][1].rsplit("\n", 1)[1])
    assert seen["tool_results"][0]["state"] == "OK" and seen["tool_results"][0]["answer"]["feasible"] is False
    assert seen["calls_left"] == tool_arm.MAX_CALLS - 1
    scored = L.item_loss(item, out)
    assert scored["loss"] < 0.1 and not scored["hard_failures"]


@pytest.mark.parametrize("tool, family", [
    ("solve_schedule_text", "schedule_words"), ("estimate", "product"), ("assess_claim", "evidence_supported"),
    ("rank_options", "strategy_gated")])
def test_every_other_tool_answers_on_its_own_items(tool, family):
    got = tool_arm.call_tool(tool, _dev(family))
    assert got.get("state") == "OK" and got["answer"], got


def test_a_wrong_unknown_or_endless_tool_call_is_an_error_the_model_reads_or_a_scored_failure():
    item = _dev("product")
    assert "facts has no formal_model" in tool_arm.call_tool("solve_formal", item)["error"]
    assert "unknown tool" in tool_arm.call_tool(["x"], item)["error"]
    client = Scripted(lambda s, u: {"tool": "estimate"})
    out = tool_arm.tool_llm(item, client)
    assert len(client.calls) == tool_arm.MAX_CALLS + 1 and "malformed" in out
    assert L.item_loss(item, out)["loss"] == 1.0


def test_an_unreachable_model_or_a_spent_budget_makes_the_arm_incomplete_never_run():
    items = [_dev("unsat_schedule"), _dev("product")]
    good = {"disposition": "abstain", "answer": None}
    replies = iter([good, OSError("gone"), good, good])
    ran = B1.run_arms(items, Scripted(lambda s, u: next(replies)))
    assert ran["arms"]["always_llm"] == {**ran["arms"]["always_llm"], "status": "INCOMPLETE", "unreached_items": 1}
    assert ran["arms"]["tool_llm"]["status"] == "RUN"
    assert B1.verdict(ran) == {"verdict": "NOT_RUN", "reasons": ["always_llm: INCOMPLETE"]}
    client = Scripted(lambda s, u: good)
    late = B1.run_arms(items, client, deadline=0.0)
    assert {late["arms"][a]["status"] for a in B1.MODEL_ARMS} == {"INCOMPLETE"} and client.calls == []
    assert late["arms"]["routed_greg"]["status"] == "RUN"


# ---------------------------------------------------------------- B.G1 rule
def _rows(loss, latency=0.0, **extra):
    return [{"item_id": f"{s}-{n}", "stratum": s, "loss": loss + latency, "hard": 0, **extra,
             "components": {"wrong_answer": loss, "latency": latency}} for s in B1.TARGETS for n in range(24)]


def _ran(**arms):
    base = {a: _rows(0.5) for a in B1.ARMS} | {"routed_greg": _rows(0.0)} | arms
    return {"arms": {a: {"status": "RUN", "summary": {"hard_failures": 0}} for a in base}, "rows": base}


def test_a_clear_gain_over_the_model_alone_passes():
    out = B1.verdict(_ran())
    assert out["verdict"] == "PASS" and "frontier model did not run" in out["claim_limit"]


@pytest.mark.parametrize("arm", ["always_llm", "tool_llm"])
def test_a_model_arm_that_matches_on_one_stratum_falsifies_the_claim(arm):
    rows = [{**r, "loss": 0.04, "components": {"wrong_answer": 0.04}} if r["stratum"] == "estimation" else r
            for r in _rows(0.5)]
    out = B1.verdict(_ran(**{arm: rows}))
    assert out["verdict"] == "FALSIFIED" and out["reasons"] == [f"{arm} matches routed_greg on estimation"]


def test_a_gain_that_is_only_latency_is_a_match():
    assert B1.verdict(_ran(always_llm=_rows(0.0, latency=0.2)))["verdict"] == "FALSIFIED"


@pytest.mark.parametrize("status", ["NOT_RUN", "INCOMPLETE", None])
@pytest.mark.parametrize("arm", L.DECLARED_BASELINES)
def test_every_declared_baseline_must_have_run(arm, status):
    ran = _ran()
    ran["arms"][arm] = {"status": status}
    assert B1.verdict(ran)["verdict"] == "NOT_RUN"


def test_hard_failures_broken_baselines_and_small_or_noisy_gains_do_not_pass():
    hard = _ran()
    hard["arms"]["routed_greg"]["summary"]["hard_failures"] = 1
    assert B1.verdict(hard)["verdict"] == "FAIL"
    assert B1.verdict(_ran(always_llm=_rows(1.0, malformed="x")))["verdict"] == "BASELINE_UNUSABLE"
    assert B1.verdict(_ran(tool_llm=_rows(1.0, error="x")))["verdict"] == "BASELINE_UNUSABLE"
    assert B1.verdict(_ran(always_llm=_rows(0.08)))["verdict"] == "INCONCLUSIVE"
    noisy = _rows(0.0)
    for n, r in enumerate(noisy):
        value = [1.0, 1.0, 1.0, 1.0, -0.3, -0.3, -0.3, -0.3][n % 8]
        r.update(loss=value, components={"wrong_answer": value})
    for r in noisy:
        r.update(loss=0.0, components={"wrong_answer": 0.0}) if int(r["item_id"].split("-")[1]) >= 8 else None
    out = B1.verdict(_ran(always_llm=noisy))
    formal = out["against"]["always_llm"]["formal"]["declared"]
    assert formal["gain"] >= B1.RULE["min_gain"] and formal["ci95"][0] <= 0 and out["verdict"] == "INCONCLUSIVE"


def test_a_stored_result_must_be_this_freeze_model_partition_and_item_set(monkeypatch):
    monkeypatch.setattr(B1, "system", dict)       # reported, never compared; hashing it for every case is slow
    freeze = C.sha256_file(B1.FREEZE)
    ids = [i["item_id"] for i in json.loads(B1.SUITE.read_text())["items"]]
    good = {"partition": "heldout", "freeze": {"freeze_sha256": freeze}, "arms": {},
            "model": {"manifest_sha256": C.PINS["manifest_sha256"]}, "rows": {"routed_greg": [{"item_id": i} for i in ids]}}
    assert B1.recheck(good)["verdict"] == "NOT_RUN"
    for change, why in (({"partition": "dev"}, "held-out one"), ({"freeze": None}, "another freeze"),
                        ({"model": None}, "pinned model"), ({"rows": {"always_llm": []}}, "exactly the frozen items")):
        with pytest.raises(C.Refused, match=why):
            B1.recheck({**good, **change})


# ---------------------------------------------------------------- B.G7 proposals
def _identify(claimed, payload, support=QUOTE, text=TEXT):
    return B7.identify({"item_id": "T", "text": text},
                       {"epistemic_class": claimed, "confidence": 0.99, "support": support, "payload": payload})


@pytest.mark.parametrize("claimed, payload", [
    ("constraint_feasibility", {"formal_model": FORMAL}),
    ("deductive_logical", {"formal_model": {**FORMAL, "query": {"kind": "entailment", "property": [">=", "x", 0]}}}),
    ("optimization", {"formal_model": {**FORMAL, "query": {"kind": "optimize", "sense": "minimize", "objective": "x"}}}),
    ("estimate", {"estimation_model": ESTIMATE}),
    ("causal", {"claim": {"id": "C", "type": "intervention", "statement": "crates delay the truck"}}),
    ("strategic", {"options": [{"option_id": "O1", "description": "a"}, {"option_id": "O2", "description": "b"}]})])
def test_a_supported_proposal_of_every_class_is_accepted(claimed, payload):
    got = _identify(claimed, payload)
    assert got["accepted"] == claimed, got


@pytest.mark.parametrize("claimed, payload", [
    ("constraint_feasibility", {}),                                             # a bare label, however confident
    ("constraint_feasibility", {"formal_model": {}}),                           # derive_geometry alone would take it
    ("estimate", {"estimation_model": {**ESTIMATE, "variables": []}}),
    ("causal", {"claim": {"id": "C", "type": "vibes", "statement": "x"}}),
    ("causal", {"claim": {"id": "C", "type": "intervention", "statement": " "}}),
    ("strategic", {"options": [{"option_id": "O1", "description": "a"}]}),
    ("strategic", {"options": [{"option_id": "O1", "description": "a"}, {"option_id": "O1", "description": "b"}]}),
    ("strategic", {"options": "both"}),
    ("legal", {"declared": {"epistemic_class": "legal"}}),                      # a model may not speak as the asker
    ("estimate", {"formal_model": FORMAL}),                                     # structure of another class
    ("telepathy", {"formal_model": FORMAL}), (["x"], {"formal_model": FORMAL}), ("estimate", [1]), (None, {})])
def test_a_proposal_without_structural_support_stays_rejected(claimed, payload):
    assert _identify(claimed, payload)["accepted"] is None


@pytest.mark.parametrize("support", [None, [], "fit on one pallet", ["by midnight on Tuesday"], ["pallet"],
                                     ["it on one pallet"], ["fit on one pallet", "for free"], [""]])
def test_structure_the_request_does_not_support_in_words_is_dropped(support):
    got = _identify("constraint_feasibility", {"formal_model": FORMAL}, support=support)
    assert got["accepted"] is None and "support is not quoted word for word from the request" in got["reasons"]


def test_a_reply_that_is_not_an_object_proposes_nothing_and_the_request_travels_as_data():
    client = Scripted(["not json", "[1]"])
    for _ in range(2):
        assert B7.propose(TEXT, client) == {"epistemic_class": None, "payload": {}, "malformed": True}
    assert client.calls[0] == (B7.PROPOSER_SYSTEM, json.dumps({"request": TEXT}, separators=(",", ":")))


def test_a_scripted_run_on_development_requests_is_never_a_pass(monkeypatch):
    monkeypatch.setattr(C, "model_identity", lambda models_dir=None: {"manifest_sha256": C.PINS["manifest_sha256"]})
    out = B7.run("dev", client=Scripted(lambda s, u: {"epistemic_class": "estimate", "payload": {}}))
    assert out["verdict"]["verdict"] == "DEVELOPMENT_ONLY" and len(out["rows"]) == 28
    assert all(r["accepted"] is None for r in out["rows"])
    replies = iter(["{}", "{}", OSError("gone")])
    assert B7.run("dev", client=Scripted(lambda s, u: next(replies)))["verdict"]["verdict"] == "NOT_RUN"


# ---------------------------------------------------------------- B.G7 labels and blindness
def test_the_blind_sheet_shows_no_label_and_builder_labels_are_marked_provisional():
    rows = list(csv.reader(G.SHEET.open(newline="", encoding="utf-8")))
    assert rows[0] == ["item_id", "text", "label", "note"] and all(r[2:] == ["", ""] for r in rows[1:])
    items = G.items("heldout")
    assert [r[:2] for r in rows[1:]] == [[i["item_id"], i["text"]] for i in items]
    assert all(set(i) == {"item_id", "partition", "text"} for p in G.SUITES for i in G.items(p))
    for part, path in G.PROVISIONAL.items():
        held = json.loads(path.read_text())
        assert held["status"] == "SINGLE_LABELLER_PROVISIONAL_NOT_GOLD"
        assert held["suite_sha256"] == C.sha256_file(G.SUITES[part])
        assert set(held["labels"]) == {i["item_id"] for i in G.items(part)}
        assert set(held["labels"].values()) <= set(G.CLASSES)
    texts = [i["text"].casefold() for p in G.SUITES for i in G.items(p)]
    assert len(set(texts)) == len(texts) == 100


def test_the_held_out_partition_is_refused_before_anything_answers_when_there_are_no_independent_labels(monkeypatch):
    monkeypatch.setattr(G, "GOLD", G.GOLD.with_name("absent.json"))
    monkeypatch.setattr(G.independent_gold, "__defaults__", (G.GOLD,))
    monkeypatch.setattr(B7, "template_router", lambda text: pytest.fail("the baseline saw a held-out request"))
    client = Scripted(lambda s, u: pytest.fail("the model saw a held-out request"))
    with pytest.raises(C.Refused, match="no independent labels"):
        B7.run("heldout", client=client)
    assert "partition" not in inspect.signature(B7.dev_baseline).parameters


def _filled(tmp_path, change=lambda n, label: label):
    """A filled sheet. It copies the builder's labels to exercise the merge; it is not independent labelling."""
    builder = json.loads(G.PROVISIONAL["heldout"].read_text())["labels"]
    path = tmp_path / "filled.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["item_id", "text", "label", "note"])
        w.writerows([i["item_id"], i["text"], change(n, builder[i["item_id"]]), ""]
                    for n, i in enumerate(G.items("heldout")))
    return path


def test_merge_measures_agreement_and_only_an_attested_other_labeller_makes_gold(tmp_path):
    sheet, out = _filled(tmp_path, lambda n, v: "other" if n < 6 else v), tmp_path / "gold.json"
    with pytest.raises(C.Refused, match="other than the builder"):
        G.merge(sheet, "Builder-BG7-20261223 ", "human", True, out)
    with pytest.raises(C.Refused, match="has not attested"):
        G.merge(sheet, "second", "human", False, out)
    assert not out.exists()
    agreed = G.merge(sheet, "second", "human", True, out)
    assert agreed["n"] == 72 and agreed["raw"] == 1 - len(agreed["disagreements"]) / 72 and agreed["kappa"] < agreed["raw"]
    assert G.independent_gold(out)["agreement"] == agreed
    with pytest.raises(C.Refused, match="exists"):
        G.merge(sheet, "third", "human", True, out)


def test_kappa_matches_a_hand_computed_case():
    a = dict(zip("pqrs", ["causal", "causal", "estimate", "estimate"]))
    got = G.agreement(a, {**a, "q": "estimate"})
    assert (got["raw"], got["kappa"], got["disagreements"]) == (0.75, 0.5, ["q"])     # chance 0.5
    assert G.agreement({"p": "other"}, {"p": "other"})["kappa"] is None


@pytest.mark.parametrize("change, why", [
    ({"suite_sha256": "sha256:0"}, "not independent labels of the frozen"),
    ({"status": "SINGLE_LABELLER_PROVISIONAL_NOT_GOLD"}, "not independent labels"),
    ({"labels": {}}, "do not cover"), ({"labeller": {"id": "second"}}, "has not attested"),
    ({"agreement_with_builder": {"kappa": 1.0}, "labels": "scrambled"}, "below the pre-registered"),
    ({"labels": "thin"}, "fewer than")])
def test_gold_is_rechecked_not_trusted(tmp_path, change, why):
    out = tmp_path / "gold.json"
    G.merge(_filled(tmp_path), "second", "human", True, out)
    gold = json.loads(out.read_text())
    keys = list(gold["labels"])
    if change.get("labels") == "scrambled":
        change = {**change, "labels": dict(zip(keys, [gold["labels"][k] for k in keys[1:] + keys[:1]]))}
    if change.get("labels") == "thin":
        causal = [k for k in keys if gold["labels"][k] == "causal"]
        change = {"labels": {k: "other" if k in causal[:7] else v for k, v in gold["labels"].items()}}
    C.write_json(out, {**gold, **change})
    with pytest.raises(C.Refused, match=why):
        G.independent_gold(out)


@pytest.mark.parametrize("break_row", [lambda rows: rows.pop(), lambda rows: rows[3].__setitem__(1, "edited"),
                                       lambda rows: rows[3].__setitem__(2, ""), lambda rows: rows[3].__setitem__(2, "vibe")])
def test_an_edited_or_incomplete_sheet_is_refused(tmp_path, break_row):
    path = _filled(tmp_path)
    rows = list(csv.reader(path.open(newline="", encoding="utf-8")))
    break_row(rows)
    with path.open("w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows(rows)
    with pytest.raises(C.Refused):
        G.read_sheet(path)


# ---------------------------------------------------------------- B.G7 scoring, on made-up labels
LABELS = {f"{c}-{n}": c for c in G.STRATUM for n in range(10)} | {f"other-{n}": "other" for n in range(10)}


def test_the_rate_rule_passes_a_good_proposer_and_fails_each_shortfall():
    good, none = {k: (v if v != "other" else None) for k, v in LABELS.items()}, dict.fromkeys(LABELS)
    assert B7.verdict(good, none, LABELS)["verdict"] == "PASS"
    assert "not better than the template router" in B7.verdict(good, good, LABELS)["reasons"][0]
    weak = {k: None if k.startswith("causal") and int(k[-1]) < 5 else v for k, v in good.items()}
    assert B7.verdict(weak, none, LABELS)["reasons"] == ["causal: 0.5 below 0.6"]
    low = {k: None if int(k[-1]) < 3 else v for k, v in good.items()}
    assert [r.split(" 0.7")[0] for r in B7.verdict(low, none, LABELS)["reasons"]] == ["accepted and correct"]
    eager = {k: v or "estimate" for k, v in good.items()}
    assert "accepted but wrong" in B7.verdict(eager, none, LABELS)["reasons"][0]
    assert B7.score({k: v or "other" for k, v in good.items()}, LABELS)["accepted_wrong"] == 0


def test_the_sign_test_matches_a_hand_computed_case():
    labels = {str(n): "causal" for n in range(6)}
    better = {k: "causal" if int(k) < 5 else None for k in labels}
    worse = {k: "causal" if k == "5" else None for k in labels}
    assert B7.mcnemar(better, worse, labels) == {"wins": 5, "losses": 1, "p": 7 / 64}


def test_a_stored_geometry_result_is_rescored_from_its_rows(tmp_path, monkeypatch):
    out = tmp_path / "gold.json"
    G.merge(_filled(tmp_path), "second", "human", True, out)
    gold = G.independent_gold(out)
    monkeypatch.setattr(G, "independent_gold", lambda: dict(gold))
    monkeypatch.setattr(B7, "system", dict)
    monkeypatch.setattr(B7, "template_router", lambda text: None)      # the real baseline never sees these here
    result = {"partition": "heldout", "freeze": {"freeze_sha256": C.sha256_file(B7.FREEZE)}, "gold": {"sha256": gold["sha256"]},
              "model": {"manifest_sha256": C.PINS["manifest_sha256"]}, "verdict": {"verdict": "PASS"},
              "rows": [{"item_id": k, "accepted": None} for k in gold["labels"]]}
    assert B7.recheck(result)["verdict"] == "FAIL"                     # the stored PASS is not believed
    assert B7.recheck({**{k: v for k, v in result.items() if k != "rows"}})["verdict"] == "NOT_RUN"
    for change in ({"partition": "dev"}, {"gold": {}}, {"model": {}}, {"rows": result["rows"][1:]},
                   {"freeze": {"freeze_sha256": "sha256:0"}}):
        with pytest.raises(C.Refused):
            B7.recheck({**result, **change})


def test_the_recorded_development_baseline_is_what_the_routers_answer():
    recorded = C.EVIDENCE / "2026-12-23-geometry-requests-v1" / "dev-baseline.json"
    assert json.loads(recorded.read_text()) == json.loads(json.dumps(B7.dev_baseline()))
    assert T.template_router("Shift is 8 hours. Job A takes 3h. One job at a time.") == "constraint_feasibility"


# ---------------------------------------------------------------- the workflow
def test_the_workflow_is_manual_pinned_and_cannot_pass_on_a_skip():
    path = C.ROOT / ".github/workflows/model-baselines.yml"
    text = path.read_text()
    data = yaml.safe_load(text)
    triggers = data.get("on", data.get(True))        # YAML 1.1 reads a bare `on` key as True
    assert set(triggers) == {"workflow_dispatch"} and data["permissions"] == {"contents": "read"}
    assert "secrets." not in text and C.PINS["runtime_image"] in text
    job = data["jobs"]["model_baselines"]
    assert job["env"]["LLM_MODEL"] == C.PINS["model"]
    assert int(job["env"]["LLM_MAX_TOKENS"]) == C.PINS["max_tokens"]
    assert float(job["env"]["LLM_TIMEOUT_SECONDS"]) == C.PINS["timeout_seconds"]
    assert f"OLLAMA_CONTEXT_LENGTH={C.PINS['context_length']}" in text
    runs = [s.get("run", "") for s in job["steps"]]
    order = [next(n for n, r in enumerate(runs) if k in r) for k in ("ollama pull", "model_identity", " run --partition")]
    assert order == sorted(order) and any("skipped" in r and "exit 1" in r for r in runs)
    for name in triggers["workflow_dispatch"]["inputs"]["evaluation"]["options"]:
        assert (C.HERE / f"{name}.py").is_file()
    assert not any("${{" in r for r in runs)          # inputs reach the shell through env only
