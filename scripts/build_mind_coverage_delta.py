"""Build docs/collaboration/MIND-COVERAGE-2026-12-18.json and .md: the 2026-10-21 coverage record, carried forward.

    python scripts/build_mind_coverage_delta.py

The 2026-10-21 record (``MIND-COVERAGE-2026-10-21.json``) is frozen evidence and is not rewritten. Admissions v5 to
v11 built genomes for the items it listed below ADMITTED, and each of those genomes says so in its own ``lineage``.
This successor reads five things and nothing else:

1. the frozen 2026-10-21 record (every item and its status then);
2. ``GENOME_ITEMS`` below: which coverage item each later genome was built for, written by hand and checked
   (the genome must exist in the library and its lineage must cite the 2026-10-21 record; the item must exist);
3. ``docs/evidence/greg-mind-evidence-index.json``: each genome's current admission verdict, at its exact version;
4. ``greg.cognition.compiler.OPERATORS`` and ``DIRECTIVE_MODELS``: a directive mental model ``MM.<id>`` is INTEGRATED
   when an operator with that id runs on the compile path (the v11 wave added the 19 that had none);
5. ``CONSUMERS`` below: Layer 5 items connected to a named consumer on GREG's path, each with the file and symbol
   that does it and the test that exercises it (checked by the test).

An item's new status is the higher of its 2026-10-21 status and what its mapped genomes now hold: ADMITTED when one
is DEFAULT_FOR_GEOMETRY or NICHE_CAPABILITY at the genome's current version, BENCHMARKED when one has any frozen
verdict. Nothing else moves: ATTACHED and EXERCISED are not re-audited here (no genome has been founder-attached; the
record says so), and no Section 31 verdict is changed by this script. Condition 1's list of families with no
executor is recomputed from the same map, so its remaining gap is a computed list, not a typed one.

``build_exercised`` then carries that record forward to 2026-12-23 without changing it: an INTEGRATED item becomes
EXERCISED when ``greg_mind_exercise_trace.exercised`` finds its mechanism at work on a receipt retained in the
committed trace. Every item that stays INTEGRATED has its reason in ``NOT_EXERCISED``; a missing reason is an error.
``build_gravity`` carries that one forward again, by the same rule, with ``greg_mind_gravity_trace`` and its trace.

Read-only apart from the six record files. Deterministic: the same inputs give byte-identical output.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

PRIOR = ROOT / "docs" / "collaboration" / "MIND-COVERAGE-2026-10-21.json"
INDEX = ROOT / "docs" / "evidence" / "greg-mind-evidence-index.json"
OUT = ROOT / "docs" / "collaboration" / "MIND-COVERAGE-2026-12-18"
DATE = "2026-12-18"
STATUSES = ["ABSENT", "INVENTORIED", "IMPLEMENTED", "INTEGRATED", "BENCHMARKED", "ADMITTED", "ATTACHED", "EXERCISED"]
RANK = {s: i for i, s in enumerate(STATUSES)}
ADMITTED = ("DEFAULT_FOR_GEOMETRY", "NICHE_CAPABILITY")

# genome -> (coverage items it was built for, facet note). Each genome's lineage cites the 2026-10-21 record; the
# test checks that, and that every item id exists there.
GENOME_ITEMS = {
    "basal_cusum_detect": (["L1.local_sensing"], "change detection on a local signal"),
    "basal_hamming_correct": (["L1.local_error_correction"], ""),
    "basal_token_bucket": (["L1.rate_control"], ""),
    "basal_nlms": (["L1.eval.small_local_learners"], "normalised LMS, one small local learner"),
    "basal_hopfield": (["L1.eval.associative_networks", "L1.associative_microcircuits"], ""),
    "collective_ecology_bidding": (["L2.ecological"], "PARTIAL: the bidding/niche-allocation facet only"),
    "collective_ecology_dynamics": (["L2.ecological"], "niches, replicator succession, invasion, extinction, "
                                                       "migration and an immigration floor for rare strategies; "
                                                       "simulated world"),
    "collective_auction": (["L2.ecological"], "PARTIAL: the bidding facet; superseded"),
    "maxsat_cpsat": (["L3.con.sat"], "MaxSAT (weighted); plain SAT is its zero-soft-clause case"),
    "binpack_cpsat": (["L3.opt.packing"], "bin packing"),
    "convex_qp_dual": (["L3.opt.convex"], "convex QP with a duality certificate"),
    "reconcile_qp": (["L3.opt.convex"], "QP reconciliation"),
    "community_louvain": (["L3.graph.community_topology"], "communities; other topology analysis not covered"),
    "graph_betweenness_topk": (["L3.graph.centrality"], "exact top-k betweenness"),
    "control_robust_tube": (["L3.ctl.robust"], "robust tube MPC"),
    "search_beam": (["L3.search.beam"], ""),
    "search_mcts": (["L3.search.mcts"], ""),
    "search_ida_star": (["L3.search.iterative_deepening"], "IDA*"),
    "evo_ga_factored": (["L3.evo.ga"], ""),
    "evo_map_elites": (["L3.evo.quality_diversity"], "MAP-Elites"),
    "evo_novelty_search": (["L3.evo.novelty"], ""),
    "hyper_select_lowlevel": (["L3.evo.hyperheuristics"], ""),
    "mdl_model_select": (["L3.info.mdl"], ""),
    "game_repeated_sustain": (["L3.game.repeated"], ""),
    "game_nash_bargaining": (["L3.game.bargaining"], ""),
    "game_stackelberg_commit": (["L3.game.commitment"], "Stackelberg commitment"),
    "prove_resolution": (["L3.formal.theorem_proving"], "propositional resolution proofs; no proof assistant"),
    "formal_property_search": (["L3.formal.property_based"], ""),
    "forecast_judgment_pool": (["L3.fc.judgmental"], ""),
    "forecast_scenarios": (["L3.fc.scenario"], ""),
    "develop_differentiate": (["L4.differentiation"], "role differentiation"),
    "develop_ca_repair": (["L4.now.cellular_automata"], ""),
    "develop_diffusion": (["L4.now.graph_diffusion"], ""),
    "formal_type_infer": (["L3.formal.type_level"], "Hindley-Milner principal types with minimal-blame refutation"),
    "develop_membranes": (["L4.bounded_membranes"], "admitted for selective one-way closure; development data do "
                                                    "not support bounded permeability as the cause"),
}
# Layer 5 item -> (consumer file, symbol defined there, test file and test function that exercise it, what changed).
CONSUMERS = {
    "L5.antifragility": ("greg/routing.py", "ANTIFRAGILE_EVIDENCE", "tests/unit/test_greg_l5_integration.py",
                         "routing stops counting failures a capability measurably learned from"),
    "L5.community": ("greg/mission_control.py", "def _community(", "tests/unit/test_greg_l5_integration.py",
                     "Mission Control shows typed community evidence per intake channel"),
    "L5.metrics_distinct": ("greg/mission_control.py", "def vpl(", "tests/unit/test_greg_l5_integration.py",
                            "VPL is its own row, never added to VEPMC"),
    "L5.reality_ledger": ("greg/cognition/compiler.py", "reality_ledger", "tests/unit/test_greg_l5_integration.py",
                          "every compile receipt carries the method's reality tier"),
    "L5.buildability": ("greg/cognition/genome_library.py", "def buildability_of(",
                        "tests/unit/test_greg_l5_integration.py",
                        "receipts and capability deficits carry buildability to Genesis"),
    "L5.interp.victim_protection": ("greg/cognition/protection.py", "def victim_exposure(",
                                    "tests/unit/test_greg_l5_integration.py",
                                    "the human route receives a victim-first review order"),
}
# Section 31 condition 1's "families with no executor" (2026-10-21), each with the genomes built for it since.
CONDITION_1_FAMILIES = {
    "associative microcircuits/networks": ["basal_hopfield"],
    "small local learners": ["basal_nlms"],
    "rate control": ["basal_token_bucket"],
    "beam/MCTS/iterative deepening": ["search_beam", "search_mcts", "search_ida_star"],
    "GA/QD/novelty/hyperheuristics": ["evo_ga_factored", "evo_map_elites", "evo_novelty_search",
                                      "hyper_select_lowlevel"],
    "MDL": ["mdl_model_select"],
    "repeated games/bargaining/commitment": ["game_repeated_sustain", "game_nash_bargaining",
                                             "game_stackelberg_commit"],
    "theorem proving": ["prove_resolution"],
    "robust control": ["control_robust_tube"],
    "centrality": ["graph_betweenness_topk"],
    "community/topology analysis": ["community_louvain"],
    "convex optimization": ["convex_qp_dual", "reconcile_qp"],
    "judgmental and scenario forecasting": ["forecast_judgment_pool", "forecast_scenarios"],
    "global workspace": ["meta_global_workspace"],
    "active inference": ["meta_active_inference"],
    "ecology bidding": ["collective_ecology_bidding"],
    "differentiation": ["develop_differentiate"],
    "cellular automata": ["develop_ca_repair"],
    "graph diffusion": ["develop_diffusion"],
}

OUT_EXERCISED = ROOT / "docs" / "collaboration" / "MIND-COVERAGE-2026-12-23"
TRACE = ROOT / "docs" / "evidence" / "greg-mind-exercise" / "2026-12-23" / "trace.json"
_FOUNDRY = "`foundry.lawful_leverage` has no mission capability: only read-only CLI commands and tests call it"
# INTEGRATED item -> why no recorded mission exercised it.
NOT_EXERCISED = {
    "L3.semantic": "needs a language model; none is configured and none was called",
    "L3.adv.red_team": "the rule-based verifier ran, but nothing searched for abuse cases or exploit paths; the "
                       "Foundry half is not reachable from a mission",
    "L3.human_adjudication": "the question reached the human route, but a test key signed the answer; no person judged",
    "L4.organ_formation": "Genesis formed one function, not an organ; the item stays a precursor",
    "L5.loop.observe_outcome_credit": "methods were credited from an independent re-derivation; no real-world outcome "
                                      "was observed",
    "L5.leverage_compiler": _FOUNDRY, "L5.asymmetric_objective": _FOUNDRY, "L5.interp.meniscus": _FOUNDRY,
    "L5.asymmetry_production_line": _FOUNDRY,
    "L5.new_intelligence": "Genesis acquired an installed algorithm; it generated no new intelligence",
    "L5.goal_gravity": "missions were ordered and a deficit asked for its attach, but the goal loop itself "
                       "(`greg.gravity.step`) runs only from the read-only CLI and no persistent goal was signed",
    "L5.antifragility": "routing credits a failure only after measured learning from it; nothing failed in the run",
    "L5.community": "served by a Mission Control projection; no community evidence entered a mission",
    "L5.metrics_distinct": "served by a Mission Control projection, not by a mission",
    "L5.interp.deterrence": "a CI question has no misconduct to deter; a staged case would not be a real use",
    "L5.interp.victim_protection": "a CI question has no affected person; a staged case would not be a real use",
    "L5.interp.collateral_vector": "no request declared harm to anyone, so the vector was empty on every receipt",
}

OUT_GRAVITY = ROOT / "docs" / "collaboration" / "MIND-COVERAGE-2026-12-23-GRAVITY"
TRACE_GRAVITY = ROOT / "docs" / "evidence" / "greg-mind-exercise" / "2026-12-23-gravity" / "trace.json"
# INTEGRATED item -> why neither recorded trace exercised it.
STILL_NOT_EXERCISED = {
    "L3.semantic": "needs a language model; none is configured, and choosing or paying for one is the founder's",
    "L3.human_adjudication": "a question reached the human route and waits; only a qualified person can judge it",
    "L4.organ_formation": "GREG formed two functions, not an organ; draft #550 proposes an organ from a proven procedure",
    "L5.new_intelligence": "GREG constructed a solver from a reduction someone wrote; it generated no new intelligence",
    "L5.antifragility": "needs a real failure, a signed lesson and later improvement of the same capability; a failure "
                        "staged for the record would not be one",
    "L5.interp.deterrence": "no real misconduct is in front of GREG; a staged case would not be a real use",
}


def load():
    from greg.cognition.genomes import library
    prior = json.loads(PRIOR.read_text(encoding="utf-8"))
    index = json.loads(INDEX.read_text(encoding="utf-8"))["genomes"]
    executables = library.executables()
    return prior, index, executables


def genome_state(name, index, executables):
    """(rung, verdict, version, evidence) for one genome from the evidence index, or None when it has no row."""
    row = index.get(name)
    if row is None or name not in executables:
        return None
    current = executables[name].genome.version
    verdict = row.get("status")
    if verdict in ADMITTED and row.get("version") == current:
        rung = "ADMITTED"
    elif row.get("evidence"):
        rung = "BENCHMARKED"
    else:
        return None
    return {"genome": name, "rung": rung, "verdict": verdict, "version": row.get("version"),
            "current_version": current, "evidence": row.get("evidence")}


def operator_items():
    """MM.<id> -> operator id, for every directive mental model whose operator runs on the compile path."""
    from greg.cognition import compiler
    present = {o.operator_id for o in compiler.OPERATORS}
    return {f"MM.{op}": op for op in compiler.DIRECTIVE_MODELS.values() if op in present}


def build():
    prior, index, executables = load()
    operators = operator_items()
    by_item = {}
    for name, (ids, facet) in GENOME_ITEMS.items():
        state = genome_state(name, index, executables)
        for item in ids:
            by_item.setdefault(item, []).append({**(state or {"genome": name, "rung": None}), "facet": facet})
    layers, changes = {}, []
    for layer, L in prior["layers"].items():
        rows = []
        for i in L["items"]:
            new = i["status"]
            mapped = sorted(by_item.get(i["id"], []), key=lambda m: m["genome"])
            for m in mapped:
                if m["facet"].startswith("PARTIAL") or not m["rung"]:
                    continue  # a genome that covers one facet of a broader item is recorded, never raises it
                if RANK[m["rung"]] > RANK[new]:
                    new = m["rung"]
            wired = None
            if i["id"] in operators:
                wired = {"consumer": "greg/cognition/compiler.py", "operator": operators[i["id"]],
                         "change": "runs on the compile path; its analysis is on the receipt's operator_analyses"}
            elif i["id"] in CONSUMERS:
                path, symbol, test, change = CONSUMERS[i["id"]]
                wired = {"consumer": path, "symbol": symbol, "test": test, "change": change}
            if wired and RANK["INTEGRATED"] > RANK[new]:
                new = "INTEGRATED"
            row = {"id": i["id"], "requirement": i["requirement"], "status_2026_10_21": i["status"], "status": new}
            if mapped:
                row["mechanisms_since"] = mapped
            if wired:
                row["integrated_by"] = wired
            if new != i["status"]:
                changes.append(row)
            rows.append(row)
        counts = {s: sum(r["status"] == s for r in rows) for s in STATUSES}
        layers[layer] = {"source_label": L["source_label"], "counts": {s: c for s, c in counts.items() if c},
                         "items": rows}
    families = []
    for family, genomes in CONDITION_1_FAMILIES.items():
        states = [genome_state(g, index, executables) or {"genome": g, "rung": None} for g in genomes]
        families.append({"family": family, "executors": states,
                         "has_executor": any(s["rung"] for s in states),
                         "admitted": any(s["rung"] == "ADMITTED" for s in states)})
    record = {
        "schema": "mind-coverage-delta/1", "date": DATE, "supersedes_nothing": True,
        "prior": "docs/collaboration/MIND-COVERAGE-2026-10-21.json",
        "evidence_index": "docs/evidence/greg-mind-evidence-index.json",
        "rules": [
            "An item's status is the higher of its 2026-10-21 status and what the genomes built for it now hold.",
            "ADMITTED only when the genome's admission verdict is DEFAULT_FOR_GEOMETRY or NICHE_CAPABILITY at its "
            "current version; any other frozen verdict is BENCHMARKED (a refuted genome still counts as tried).",
            "ATTACHED and EXERCISED are carried forward, not re-audited. No genome is founder-attached.",
            "Section 31 verdicts are carried forward unchanged; condition 1's executor list is recomputed below.",
            "A genome marked PARTIAL covers one facet of a broader item: it is recorded beside the item and never "
            "raises its status (ecology bidding: the bidding facet only).",
            "INTEGRATED when the item has a consumer on GREG's path: a directive mental model whose operator runs in "
            "the Competency Compiler, or a Layer 5 item in CONSUMERS (file, symbol and test checked).",
        ],
        "layers": layers, "changes": changes,
        "condition_1_families": families,
        "condition_1_still_without_executor": [f["family"] for f in families if not f["has_executor"]],
        "condition_1_executor_not_admitted": [f["family"] for f in families
                                              if f["has_executor"] and not f["admitted"]],
        "section_31_carried": [{"n": c["n"], "verdict": c["verdict"]} for c in prior["section_31"]],
    }
    return record


def markdown(record):
    out = [f"# GREG Mind coverage, carried forward to {DATE}", "",
           "Successor to [`MIND-COVERAGE-2026-10-21.md`](MIND-COVERAGE-2026-10-21.md), which is frozen and unchanged. "
           "Built by `scripts/build_mind_coverage_delta.py` from that record, the genome library and "
           "[the evidence index](../evidence/greg-mind-evidence-index.json); checked by "
           "`tests/unit/test_mind_coverage_delta.py`. Machine-readable: "
           f"[`MIND-COVERAGE-{DATE}.json`](MIND-COVERAGE-{DATE}.json).", "",
           "This record changes no code, routing, rule or authority, and attaches nothing.", "", "## Rules", ""]
    out += [f"- {r}" for r in record["rules"]]
    out += ["", "## Counts by layer, then and now", "",
            "| Layer | ABSENT | INVENTORIED | IMPLEMENTED | INTEGRATED | BENCHMARKED | ADMITTED | ATTACHED | EXERCISED |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    prior = json.loads(PRIOR.read_text(encoding="utf-8"))
    for layer, L in record["layers"].items():
        before = prior["layers"][layer]["counts"]
        cells = []
        for s in STATUSES:
            a, b = before.get(s, 0), L["counts"].get(s, 0)
            cells.append("" if not a and not b else (str(b) if a == b else f"{a} → {b}"))
        out.append(f"| {layer}: {L['source_label']} | " + " | ".join(cells) + " |")
    out += ["", f"## Items whose status moved ({len(record['changes'])})", "",
            "| Item | Requirement | 2026-10-21 | Now | Genome (verdict, version) or consumer | Facet or change |",
            "|---|---|---|---|---|---|"]
    for r in record["changes"]:
        g = "; ".join(f"`{m['genome']}` ({m.get('verdict')}, {m.get('version')})" for m in r.get("mechanisms_since", [])
                      if m.get("rung"))
        facet = "; ".join(m["facet"] for m in r.get("mechanisms_since", []) if m["facet"])
        w = r.get("integrated_by")
        if w and r["status"] == "INTEGRATED":
            g = g or f"`{w['consumer']}` {w.get('operator') or w.get('symbol')}"
            facet = facet or w["change"]
        out.append(f"| `{r['id']}` | {r['requirement'][:60]} | {r['status_2026_10_21']} | **{r['status']}** | {g} | "
                   f"{facet} |")
    partial = [(r, m) for L in record["layers"].values() for r in L["items"]
               for m in r.get("mechanisms_since", []) if m["facet"].startswith("PARTIAL")]
    out += ["", "## Recorded but not counted (one facet of a broader item)", "",
            "| Item | Stays | Genome (verdict) | Facet |", "|---|---|---|---|"]
    for r, m in partial:
        out.append(f"| `{r['id']}` | {r['status']} | `{m['genome']}` ({m.get('verdict')}) | {m['facet']} |")
    out += ["", "## Section 31, condition 1: the families that had no executor", "",
            "| Family (2026-10-21 wording) | Executors now | Admitted |", "|---|---|---|"]
    for f in record["condition_1_families"]:
        ex = "; ".join(f"`{s['genome']}` {s.get('verdict') or 'no row'}" for s in f["executors"])
        out.append(f"| {f['family']} | {ex} | {'yes' if f['admitted'] else 'no'} |")
    still = record["condition_1_still_without_executor"]
    out += ["", f"Still without an executor: {', '.join(still) if still else 'none of the listed families'}. "
            f"Executed but not admitted: {', '.join(record['condition_1_executor_not_admitted']) or 'none'}.", "",
            "## What did not move", "",
            "- **ATTACHED: empty.** No genome is founder-attached; attaching is the founder's decision.",
            "- **EXERCISED: carried forward, not re-audited.** No new genome is claimed to have run inside a recorded "
            "mission.",
            "- **Section 31 verdicts: unchanged** (" + ", ".join(f"{c['n']} {c['verdict']}"
                                                          for c in record["section_31_carried"]) + "). Condition 1 "
            "stays PARTLY_MET: its executor list is closed or narrowed as above, but most Layer 1, 2 and 4 "
            "admissions are on simulated worlds, ecological dynamics included.",
            "- **Items still below INTEGRATED** are listed in the JSON with their 2026-10-21 notes; nothing here "
            "claims them.",
            "- **INTEGRATED is not BENCHMARKED.** A consumer exists and is tested; no effect on a held-out or real "
            "outcome is claimed for these items.", ""]
    return "\n".join(out)


def build_exercised(record: dict, trace: dict) -> dict:
    """The 2026-12-18 record with each INTEGRATED item raised to EXERCISED where the trace's receipts show it."""
    import greg_mind_exercise_trace as exercise
    ok, why = exercise.verify(trace)
    if not ok:
        raise ValueError(f"the trace does not verify: {why}")
    shown, layers, moved, stay = exercise.exercised(trace), {}, [], []
    for layer, L in record["layers"].items():
        items = []
        for i in L["items"]:
            row = {"id": i["id"], "requirement": i["requirement"], "status_2026_12_18": i["status"],
                   "status": i["status"]}
            if i["status"] == "INTEGRATED" and i["id"] in shown:
                row.update(status="EXERCISED", exercised_by=shown[i["id"]])
                moved.append(row)
            elif i["status"] == "INTEGRATED":
                row["not_exercised_because"] = NOT_EXERCISED[i["id"]]
                stay.append(row)
            items.append(row)
        layers[layer] = {"source_label": L["source_label"], "items": items, "counts": {
            s: n for s in STATUSES if (n := sum(r["status"] == s for r in items))}}
    return {"schema": "mind-coverage-delta/2", "date": "2026-12-23",
            "prior": OUT.with_suffix(".json").relative_to(ROOT).as_posix(),
            "trace": TRACE.relative_to(ROOT).as_posix(), "trace_head": trace["trace_head"],
            "signer": trace["signer"], "reality": trace["reality"], "layers": layers,
            "exercised": [r["id"] for r in moved], "still_integrated": [r["id"] for r in stay]}


def markdown_exercised(record: dict, before: dict) -> str:
    rows = [r for L in record["layers"].values() for r in L["items"]]
    out = [f"# GREG Mind coverage, carried forward to {record['date']}", "",
           "Successor to [`MIND-COVERAGE-2026-12-18.md`](MIND-COVERAGE-2026-12-18.md), which is unchanged. Built by "
           "`scripts/build_mind_coverage_delta.py` from that record and "
           "[one recorded trace](../evidence/greg-mind-exercise/2026-12-23/README.md). Machine-readable: "
           "[`MIND-COVERAGE-2026-12-23.json`](MIND-COVERAGE-2026-12-23.json).", "",
           "EXERCISED means used inside a GREG mission on the durable mission path, with a retained receipt. It says "
           "nothing about benefit. The missions were signed with a test key on a temporary body: no founder use, "
           "VEPMC 0. Every other status is carried forward; no genome is founder-attached.", "",
           "| Layer | INTEGRATED | BENCHMARKED | ADMITTED | EXERCISED |", "|---|---:|---:|---:|---:|"]
    for layer, L in record["layers"].items():
        a, b = before["layers"][layer]["counts"], L["counts"]
        out.append(f"| {layer}: {L['source_label']} | " + " | ".join(
            str(b.get(s, 0)) if a.get(s, 0) == b.get(s, 0) else f"{a.get(s, 0)} → {b.get(s, 0)}"
            for s in ("INTEGRATED", "BENCHMARKED", "ADMITTED", "EXERCISED")) + " |")
    out += ["", f"## Moved to EXERCISED ({len(record['exercised'])})", "",
            "| Item | Trace step | Ledger seq | Receipt field |", "|---|---|---:|---|"]
    out += [f"| `{r['id']}` | {e['step']} | {e['ledger_seq']} | `{e['path']}` |"
            for r in rows if (e := r.get("exercised_by"))]
    out += ["", f"## Still INTEGRATED ({len(record['still_integrated'])})", "", "| Item | Why |", "|---|---|"]
    out += [f"| `{r['id']}` | {r['not_exercised_because']} |" for r in rows if "not_exercised_because" in r]
    return "\n".join(out) + "\n"


def build_gravity(before: dict, trace: dict) -> dict:
    """The exercised record with each remaining INTEGRATED item raised where the second trace's receipts show it."""
    import greg_mind_gravity_trace as gravity
    ok, why = gravity.verify(trace)
    if not ok:
        raise ValueError(f"the trace does not verify: {why}")
    shown, moved, stay, counts = gravity.exercised(trace), [], [], {}
    for layer, L in before["layers"].items():
        rows = [dict(i) for i in L["items"]]
        for i in rows:
            if i["status"] == "INTEGRATED" and i["id"] in shown:
                i["status"] = "EXERCISED"
                moved.append({"id": i["id"], "requirement": i["requirement"], "exercised_by": shown[i["id"]]})
            elif i["status"] == "INTEGRATED":
                stay.append({"id": i["id"], "requirement": i["requirement"], "why": STILL_NOT_EXERCISED[i["id"]]})
        counts[layer] = {s: n for s in STATUSES if (n := sum(r["status"] == s for r in rows))}
    return {"schema": "mind-coverage-delta/3", "date": "2026-12-23",
            "prior": OUT_EXERCISED.with_suffix(".json").relative_to(ROOT).as_posix(),
            "trace": TRACE_GRAVITY.relative_to(ROOT).as_posix(), "trace_head": trace["trace_head"],
            "signer": trace["signer"], "reality": trace["reality"], "counts": counts,
            "exercised": moved, "still_integrated": stay}


def markdown_gravity(record: dict) -> str:
    out = ["# GREG Mind coverage, second step of 2026-12-23", "",
           "Successor to [`MIND-COVERAGE-2026-12-23.md`](MIND-COVERAGE-2026-12-23.md), which is unchanged. Built by "
           "`scripts/build_mind_coverage_delta.py` from that record and "
           "[a second recorded run](../evidence/greg-mind-exercise/2026-12-23-gravity/README.md). Machine-readable: "
           "[`MIND-COVERAGE-2026-12-23-GRAVITY.json`](MIND-COVERAGE-2026-12-23-GRAVITY.json).", "",
           "EXERCISED means used inside a GREG mission with a retained receipt. It says nothing about benefit. The "
           "missions were signed with a test key on a temporary body: no founder use, VEPMC 0, nothing attached.", "",
           f"## Moved to EXERCISED ({len(record['exercised'])})", "", "| Item | Requirement | Step | Receipt field |",
           "|---|---|---|---|"]
    out += [f"| `{r['id']}` | {r['requirement']} | {r['exercised_by']['step']} | `{r['exercised_by']['path']}` |"
            for r in record["exercised"]]
    out += ["", f"## Still INTEGRATED ({len(record['still_integrated'])})", "", "| Item | Requirement | Why |", "|---|---|---|"]
    out += [f"| `{r['id']}` | {r['requirement']} | {r['why']} |" for r in record["still_integrated"]]
    return "\n".join(out) + "\n"


def main() -> int:
    record = build()
    OUT.with_suffix(".json").write_text(json.dumps(record, indent=1, sort_keys=False) + "\n", encoding="utf-8")
    OUT.with_suffix(".md").write_text(markdown(record), encoding="utf-8")
    later = build_exercised(record, json.loads(TRACE.read_text(encoding="utf-8")))
    OUT_EXERCISED.with_suffix(".json").write_text(json.dumps(later, indent=1) + "\n", encoding="utf-8")
    OUT_EXERCISED.with_suffix(".md").write_text(markdown_exercised(later, record), encoding="utf-8")
    last = build_gravity(later, json.loads(TRACE_GRAVITY.read_text(encoding="utf-8")))
    OUT_GRAVITY.with_suffix(".json").write_text(json.dumps(last, indent=1) + "\n", encoding="utf-8")
    OUT_GRAVITY.with_suffix(".md").write_text(markdown_gravity(last), encoding="utf-8")
    print(f"second trace: {len(last['exercised'])} more exercised; {len(last['still_integrated'])} still INTEGRATED")
    print(f"{len(later['exercised'])} items exercised; {len(later['still_integrated'])} still INTEGRATED")
    print(f"{len(record['changes'])} items moved; still without executor: {record['condition_1_still_without_executor']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
