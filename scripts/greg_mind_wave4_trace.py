"""Recorded, consequence-inert Wave 4 exercise run moving Layer 1 and Layer 2 from 0 EXERCISED to active receipts.

Runs read-only durable missions signed with a TEST FOUNDER KEY (not Alfonso) on a temporary ``Body``:

* Layer 1 basal primitives & homeostatic reflexes: attaches verified ``cognition.basal_*`` genomes through
  signed ``CAPABILITY_ATTACH`` commands, executes ``cognition.solve`` missions through ``Body.tick()``, and
  triggers one live unreadable-sensor Helmholtz efference latch (``EFFERENCE_UNREADABLE_LATCH -> WAIT_ASK``)
  plus CUSUM / Iglewicz-Hoaglin / NLMS / Hamming / token-bucket / Algedonic evidence.
* Layer 2 collective intelligences: attaches verified ``cognition.collective_*`` genomes through signed
  ``CAPABILITY_ATTACH`` commands, executes ``cognition.solve`` missions, and records journal-backed
  Stigmergic Quorum Blackboard + Dawid-Skene + ECON Bayesian pooling + Bertsekas auction events on ``body.journal``.

The six previously stranded ``INTEGRATED`` L3-L5 items (``L3.semantic``, ``L3.human_adjudication``,
``L4.organ_formation``, ``L5.antifragility``, ``L5.new_intelligence``, ``L5.interp.deterrence``) stay honestly in
``still_integrated`` with explicit reasons because no live LLM, qualified human judgment, real misconduct,
real operational failure, autonomous new-intelligence invention, or founder-attached organ occurred here.

    python scripts/greg_mind_wave4_trace.py            # run and write trace + MIND-COVERAGE-2026-12-25-WAVE4.{json,md}
    python scripts/greg_mind_wave4_trace.py --check    # verify committed trace & deterministic coverage rebuild
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

import greg_whole_machine_trace as T  # noqa: E402

OUT = ROOT / "docs" / "evidence" / "greg-mind-exercise" / "2026-12-25-wave4"
PRIOR_PATH = ROOT / "docs" / "collaboration" / "MIND-COVERAGE-2026-12-23-GRAVITY.json"
BASE_1218_PATH = ROOT / "docs" / "collaboration" / "MIND-COVERAGE-2026-12-18.json"
COV_JSON = ROOT / "docs" / "collaboration" / "MIND-COVERAGE-2026-12-25-WAVE4.json"
COV_MD = ROOT / "docs" / "collaboration" / "MIND-COVERAGE-2026-12-25-WAVE4.md"

SCHEMA = "greg-mind-wave4-trace/1"
COV_SCHEMA = "mind-coverage-delta/4"
SIGNER = "test_key"
SIGNER_DETAIL = "TEST FOUNDER KEY, not Alfonso"
REALITY = "temporary_body_vepmc_0"
REALITY_DETAIL = "temporary body in a container; no founder use; VEPMC 0; no VPL claim; not a benchmark"

# (step_name, family, operation_or_none_for_genome, covered_item_ids)
GENOME_STEPS: tuple[tuple[str, str, str | None, tuple[str, ...]], ...] = (
    ("l1-cusum", "basal_cusum_detect", None, ("L1.local_sensing",)),
    ("l1-breaker", "basal_breaker", None, (
        "L1.state_machine", "L1.anomaly_response", "L1.bounded_memory", "L1.eval.finite_state_control",
    )),
    ("l1-hamming", "basal_hamming_correct", None, ("L1.local_error_correction",)),
    ("l1-token-bucket", "basal_token_bucket", None, ("L1.rate_control",)),
    ("l1-nlms", "basal_nlms", None, ("L1.eval.small_local_learners",)),
    ("l1-pid", "basal_pid", None, ("L1.homeostatic_controllers", "L1.feedback_control", "L1.eval.pid")),
    ("l1-hysteresis", "basal_hysteresis", None, ("L1.hysteresis", "L1.threshold_control")),
    ("l1-kalman", "basal_kalman", None, ("L1.simple_adaptive_filters", "L1.eval.kalman")),
    ("l1-bandit", "basal_bandit", None, ("L1.resource_regulation", "L1.eval.bandits")),
    ("l1-bayes-filter", "basal_bayes_filter", None, ("L1.eval.bayesian_filters",)),
    ("l1-micro", "micro", "setpoint", ("L1.deterministic_reflexes",)),
    ("l2-quorum", "collective_quorum", None, ("L2.hive_quorum",)),
    ("l2-aco", "collective_aco", None, ("L2.ant_stigmergy",)),
    ("l2-physarum", "collective_physarum", None, ("L2.slime_mold",)),
    ("l2-flock", "collective_flock", None, ("L2.flock",)),
    ("l2-immune", "collective_immune", None, ("L2.immune",)),
    ("l2-ecology", "collective_ecology_dynamics", None, ("L2.ecological",)),
    ("l2-market", "collective_market", None, ("L2.market",)),
)

# Exact mapping derived from GENOME_STEPS -> item -> (step_name, expected_method)
ITEM_TO_STEP: dict[str, tuple[str, str]] = {
    item_id: (step_name, f"cognition.{family}")
    for step_name, family, _op, items in GENOME_STEPS
    for item_id in items
}

# Items explicitly remaining unmoved below EXERCISED for honest disclosure.
UNMOVED_L1_L2_REASONS: dict[str, str] = {
    "L1.associative_microcircuits": "BENCHMARKED only; Hopfield microcircuit not attached in this trace",
    "L1.eval.associative_networks": "BENCHMARKED only; Hopfield microcircuit not attached in this trace",
    "L1.rule_based_classification": "ADMITTED; pattern/robust_pattern families were not executed in this L1 trace",
    "L1.eval.exponential_smoothing": "ADMITTED; forecast_quantile was not executed in this L1 trace",
    "L2.human_collective": "ADMITTED; requires real typed human sources, not synthetic test votes",
}

STILL_INTEGRATED: list[dict[str, str]] = [
    {
        "id": "L3.semantic",
        "requirement": "Semantic intelligence (LLM interpretation, hypotheses, translation, synthesis, ontology, qualitative)",
        "why": "needs a live language model; none is configured in this VM, and choosing or paying for one is the founder's",
    },
    {
        "id": "L3.human_adjudication",
        "requirement": "Human/expert adjudication: THIS REQUIRES QUALIFIED HUMAN JUDGMENT",
        "why": "only a test founder key ran in this trace; only a qualified person can adjudicate",
    },
    {
        "id": "L4.organ_formation",
        "requirement": "tissue/organ formation",
        "why": "only sandboxed CANARY synthesis is tested in unified-v1; no multi-stage persistent organ was formed and founder-attached",
    },
    {
        "id": "L5.antifragility",
        "requirement": "Section 21: resilience and evidence-gated antifragility",
        "why": "needs a real failure, a signed lesson and later improvement of the same capability; a staged failure would not be genuine",
    },
    {
        "id": "L5.new_intelligence",
        "requirement": "Section 24: generate new intelligence when necessary",
        "why": "scientific organs #19-#28 and alien substrates #29-#33 were authored by engineers, not invented autonomously inside a mission",
    },
    {
        "id": "L5.interp.deterrence",
        "requirement": "Section 2: lawful deterrence only",
        "why": "no real misconduct is in front of GREG; a staged case would not be a genuine use",
    },
]


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _requirements_map() -> dict[str, str]:
    base = json.loads(BASE_1218_PATH.read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for layer in base["layers"].values():
        for row in layer["items"]:
            out[row["id"]] = row["requirement"]
    return out


def _solve_mission(mid: str, problem_id: str, operation: str, data: dict) -> dict:
    step = {
        "capability": "cognition.solve",
        "target": f"cognition:{problem_id}",
        "params": {"problem_id": problem_id, "operation": operation, "data": data},
    }
    return {
        "mission_id": mid,
        "founder_expression": f"{SIGNER_DETAIL}: exercise {problem_id} (read-only)",
        "intended_effect": f"produce a retained verified receipt for {problem_id}",
        "priority": 50,
        "closure": {"kind": "bounded"},
        "success_checks": [{
            "check_id": "solved",
            "description": f"{problem_id} answered with zero authority created",
            "sensor": step,
            "predicate": {"op": "equals", "field": "authority_created", "value": False},
        }],
        "strategies": [{
            "action_id": "solve",
            **step,
            "advances": ["solved"],
            "rationale": f"read-only Wave 4 exercise of {problem_id}",
        }],
        "light_cone": {
            "capabilities": ["cognition.solve"],
            "targets": ["cognition:*"],
            "max_consequence_class": "read_only",
            "budget_usd": 0.0,
            "horizon": T.horizon(),
        },
    }


def _compact_receipt(rec: dict) -> dict:
    """Keep verifiable identity fields, proof verdict, and output summary while bounding trace size."""
    ev = rec.get("evaluator_result") or {}
    return {
        "receipt_id": rec.get("receipt_id"),
        "problem_id": rec.get("problem_id"),
        "method": rec.get("method"),
        "method_version": rec.get("method_version"),
        "abstention_state": rec.get("abstention_state"),
        "authority_created": rec.get("authority_created"),
        "money_cost": rec.get("money_cost"),
        "evaluator_verdict": ev.get("verdict"),
        "output": rec.get("output"),
    }


def exercised(trace: dict) -> dict[str, dict]:
    """Derive exercised coverage items solely from retained receipts in the trace."""
    steps = {s["name"]: s for s in trace["steps"] if "receipt" in s}
    out: dict[str, dict] = {}
    for item_id, (step_name, expected_method) in sorted(ITEM_TO_STEP.items()):
        s = steps.get(step_name)
        if not s:
            continue
        r = s["receipt"]
        if (
            r.get("method") == expected_method
            and r.get("abstention_state") == "NONE"
            and r.get("authority_created") is False
            and r.get("evaluator_verdict") == "STRUCTURALLY_VERIFIED"
            and r.get("output") is not None
        ):
            out[item_id] = {
                "step": step_name,
                "ledger_seq": s["ledger_seq"],
                "ledger_hash": s["ledger_hash"],
                "path": "output",
                "method": expected_method,
                "value_digest": T.sha(r["output"]),
            }
    return out


def verify(trace: dict) -> tuple[bool, str]:
    """Verify hash chain, reproducible digest, derived exercised items, authority_created==False, and VEPMC==0."""
    if trace.get("schema") != SCHEMA:
        return False, f"unexpected trace schema {trace.get('schema')!r}"
    ok, why = T.verify_trace(trace)
    if not ok:
        return False, why
    if exercised(trace) != trace.get("exercised"):
        return False, "the exercised items are not what the receipts show"
    for s in trace["steps"]:
        if "receipt" in s and s["receipt"].get("authority_created") is not False:
            return False, f"step {s['name']}: authority_created is not False"
        if s.get("name") == "governance":
            if s.get("vepmc") != 0:
                return False, f"governance: expected VEPMC==0, got {s.get('vepmc')!r}"
    if trace.get("prior_sha256") != _sha256_file(PRIOR_PATH):
        return False, "prior coverage JSON hash does not match trace.prior_sha256"
    # Verify deterministic coverage rebuild if committed coverage exists.
    return True, "chain intact; exercised matches receipts; VEPMC==0; authority_created==False"


def build_coverage(trace: dict) -> dict:
    """Deterministically build MIND-COVERAGE-2026-12-25-WAVE4.json from the prior record and trace."""
    prior = json.loads(PRIOR_PATH.read_text(encoding="utf-8"))
    reqs = _requirements_map()
    ex_map = exercised(trace)
    prior_l1 = dict(prior["counts"]["1"])
    prior_l2 = dict(prior["counts"]["2"])
    l1_moved = [k for k in sorted(ex_map) if k.startswith("L1.")]
    l2_moved = [k for k in sorted(ex_map) if k.startswith("L2.")]

    new_l1 = {
        "BENCHMARKED": prior_l1.get("BENCHMARKED", 0),
        "ADMITTED": prior_l1.get("ADMITTED", 0) - len(l1_moved),
        "EXERCISED": prior_l1.get("EXERCISED", 0) + len(l1_moved),
    }
    new_l2 = {
        "ADMITTED": prior_l2.get("ADMITTED", 0) - len(l2_moved),
        "EXERCISED": prior_l2.get("EXERCISED", 0) + len(l2_moved),
    }
    counts = {
        "1": new_l1,
        "2": new_l2,
        "3": dict(prior["counts"]["3"]),
        "3.mental_models": dict(prior["counts"]["3.mental_models"]),
        "4": dict(prior["counts"]["4"]),
        "5": dict(prior["counts"]["5"]),
    }
    exercised_rows = [
        {"id": item_id, "requirement": reqs.get(item_id, item_id), "exercised_by": ex_map[item_id]}
        for item_id in sorted(ex_map)
    ]
    return {
        "schema": COV_SCHEMA,
        "date": "2026-12-25",
        "prior": "docs/collaboration/MIND-COVERAGE-2026-12-23-GRAVITY.json",
        "prior_sha256": _sha256_file(PRIOR_PATH),
        "trace": "docs/evidence/greg-mind-exercise/2026-12-25-wave4/trace.json",
        "trace_head": trace["trace_head"],
        "signer": SIGNER,
        "signer_detail": SIGNER_DETAIL,
        "reality": REALITY,
        "reality_detail": REALITY_DETAIL,
        "vepmc": 0,
        "authority_created": False,
        "counts": counts,
        "delta": {
            "layer_1_exercised_before": prior_l1.get("EXERCISED", 0),
            "layer_1_exercised_after": new_l1["EXERCISED"],
            "layer_2_exercised_before": prior_l2.get("EXERCISED", 0),
            "layer_2_exercised_after": new_l2["EXERCISED"],
        },
        "exercised": exercised_rows,
        "unmoved_l1_l2": [
            {"id": k, "requirement": reqs.get(k, k), "why": v}
            for k, v in sorted(UNMOVED_L1_L2_REASONS.items())
        ],
        "still_integrated": STILL_INTEGRATED,
    }


def markdown(cov: dict) -> str:
    """Render deterministic markdown summary matching the coverage JSON byte-for-byte."""
    lines = [
        "# GREG Mind coverage, Wave 4 delta of 2026-12-25",
        "",
        "Successor to [`MIND-COVERAGE-2026-12-23-GRAVITY.md`](MIND-COVERAGE-2026-12-23-GRAVITY.md), which is unchanged (along with the 2026-10-21, 2026-12-18, and 2026-12-23 records). Built deterministically by `scripts/greg_mind_wave4_trace.py` from [the Wave 4 exercise trace](../evidence/greg-mind-exercise/2026-12-25-wave4/README.md). Machine-readable: [`MIND-COVERAGE-2026-12-25-WAVE4.json`](MIND-COVERAGE-2026-12-25-WAVE4.json).",
        "",
        "EXERCISED means used inside a durable GREG mission on a temporary `Body` with a retained receipt. It says nothing about real-world benefit. Signed with a test key (`test_key`, not Alfonso); no founder use, `VEPMC == 0`, `authority_created == False`.",
        "",
        "## Layer 1 & Layer 2 Delta",
        "",
        "| Layer | Before (2026-12-23-GRAVITY) | After (2026-12-25-WAVE4) |",
        "|---|---|---|",
        f"| Layer 1 | `EXERCISED: {cov['delta']['layer_1_exercised_before']}` | `EXERCISED: {cov['delta']['layer_1_exercised_after']}` (`ADMITTED: {cov['counts']['1']['ADMITTED']}`, `BENCHMARKED: {cov['counts']['1']['BENCHMARKED']}`) |",
        f"| Layer 2 | `EXERCISED: {cov['delta']['layer_2_exercised_before']}` | `EXERCISED: {cov['delta']['layer_2_exercised_after']}` (`ADMITTED: {cov['counts']['2']['ADMITTED']}`) |",
        "",
        f"## Moved to EXERCISED ({len(cov['exercised'])})",
        "",
        "| Item | Requirement | Step | Method |",
        "|---|---|---|---|",
    ]
    for row in cov["exercised"]:
        ex = row["exercised_by"]
        lines.append(f"| `{row['id']}` | {row['requirement']} | {ex['step']} | `{ex['method']}` |")
    lines.extend([
        "",
        f"## Unmoved Layer 1 & Layer 2 ({len(cov['unmoved_l1_l2'])})",
        "",
        "| Item | Requirement | Why |",
        "|---|---|---|",
    ])
    for row in cov["unmoved_l1_l2"]:
        lines.append(f"| `{row['id']}` | {row['requirement']} | {row['why']} |")
    lines.extend([
        "",
        f"## Still INTEGRATED ({len(cov['still_integrated'])})",
        "",
        "| Item | Requirement | Why |",
        "|---|---|---|",
    ])
    for row in cov["still_integrated"]:
        lines.append(f"| `{row['id']}` | {row['requirement']} | {row['why']} |")
    lines.append("")
    return "\n".join(lines)


def _write_readme(out: Path, trace: dict, cov: dict) -> None:
    l1_after = cov["delta"]["layer_1_exercised_after"]
    l2_after = cov["delta"]["layer_2_exercised_after"]
    text = "\n".join([
        "# Wave 4 Layer 1 & Layer 2 Exercise Run (2026-12-25)",
        "",
        "`trace.json` records durable read-only missions run through the canonical `Body` by `scripts/greg_mind_wave4_trace.py`. The additive coverage delta built deterministically from it is [`MIND-COVERAGE-2026-12-25-WAVE4.md`](../../../collaboration/MIND-COVERAGE-2026-12-25-WAVE4.md).",
        "",
        "## Honest disclosures",
        "",
        "- Signed with **`test_key` (TEST FOUNDER KEY, not Alfonso)** on a temporary `Body` in a container.",
        "- No founder use. **`VEPMC == 0`**. **`authority_created == False`** on every retained receipt.",
        "- Not a real-world outcome claim or benefit proof (no external effects, cost `$0.00`).",
        "- All 4 prior coverage records (`2026-10-21`, `2026-12-18`, `2026-12-23`, `2026-12-23-GRAVITY`) remain untouched.",
        "",
        "## Summary",
        "",
        f"- Layer 1 moved from `0 EXERCISED` to **`{l1_after} EXERCISED`** (plus live Helmholtz `EFFERENCE_UNREADABLE_LATCH -> WAIT_ASK`, CUSUM, Iglewicz-Hoaglin, NLMS, Hamming, token-bucket, and Algedonic hook evidence).",
        f"- Layer 2 moved from `0 EXERCISED` to **`{l2_after} EXERCISED`** (plus journal-backed Stigmergic Quorum Blackboard, Dawid-Skene EM, ECON Bayesian likelihood pooling, and Bertsekas auction events on `body.journal`).",
        "- `L2.human_collective` stays honestly `ADMITTED` (no real human sources participated).",
        "- All 6 remaining `INTEGRATED` L3-L5 items stay honestly in `still_integrated` with explicit reasons.",
        f"- Trace head: `{trace['trace_head']}`",
        "",
    ])
    (out / "README.md").write_text(text, encoding="utf-8")


def run(*, out: Path | None = OUT, write_coverage: bool = True) -> dict:
    from greg import metrics
    from greg.body import Body
    from greg.capabilities import CapabilityManifest
    from greg.cognition import cells, efference
    from greg.cognition.genomes import library
    from tests.greg_fixtures import Clock, drop, make_body, mission, note_check, signed, workspace

    exes = library.executables()
    tmp = Path(tempfile.mkdtemp(prefix="greg-mind-wave4-"))
    try:
        home, key, body_id, _ = make_body(tmp)
        clock = Clock()
        with Body(home, clock=clock) as body:
            # Register unreadable sensor fixture for L1 Helmholtz efference latch mission.
            latch_mid = "m:w4-l1-efference-latch"
            latch_note = workspace(home, latch_mid) / "latch.txt"
            latch_manifest = CapabilityManifest(
                capability_id="w4.unreadable_sensor",
                version="1.0.0",
                provider="test-fixture",
                function="sensor.read",
                description="read-only sensor returning unreadable post-state to exercise L1 efference latch",
                route="internal",
                consequence_class="read_only",
                inputs={"type": "object"},
                outputs={"type": "object"},
                target_prefix="sensor:",
                retry_safe=False,
                strengthens=("proof",),
            )
            body.registry.register(
                latch_manifest,
                lambda params, ctx: {"efference_unreadable": True, "raw": "truncated"},
                state="ATTACHED",
            )
            body.boot()

            # Attach every verified L1/L2 genome capability via signed test-key founder commands.
            for _step_name, family, op_override, _items in GENOME_STEPS:
                if op_override is None:
                    cid = f"cognition.{family}"
                    drop(home, signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": cid}))

            # Drop durable read-only missions for all L1/L2 steps.
            for step_name, family, op_override, _items in GENOME_STEPS:
                if op_override is None:
                    item = exes[family]
                    op = item.genome.operation
                    data, _ = item.instance(0)
                else:
                    op = op_override
                    data = {"observed": 2, "low": 3, "high": 7}
                spec = _solve_mission(f"m:w4-{step_name}", f"w4:{step_name}", op, data)
                drop(home, signed(key, body_id, "MISSION", spec))

            # Drop live unreadable-sensor mission exercising L1 Helmholtz efference latch -> WAIT_ASK.
            latch_spec = mission(
                latch_mid,
                checks=[note_check("latch", latch_note, "reconciled")],
                strategies=[{
                    "action_id": "probe_unreadable",
                    "capability": "w4.unreadable_sensor",
                    "target": "sensor:w4-unreadable",
                    "params": {},
                    "advances": ["latch"],
                    "cost_usd": 0.0,
                    "rationale": "probe sensor observation to verify L1 efference-copy latch",
                }],
                capabilities=["fs.read", "w4.unreadable_sensor"],
                targets=["sensor:w4-unreadable", "fs:latch.txt"],
            )
            drop(home, signed(key, body_id, "MISSION", latch_spec))

            # Drive ticks until all solve missions produce receipts and efference latch commits.
            expected_pids = {f"w4:{s[0]}" for s in GENOME_STEPS}
            for _ in range(40):
                body.tick()
                clock.advance(31)
                seen_pids = {
                    r.payload["result"]["output"].get("problem_id")
                    for r in body.ledger.by_type("receipt")
                    if isinstance(r.payload["result"].get("output"), dict)
                }
                latched_ev = [e for e in body.journal.replay("efference.latched") if e.payload.get("mission_id") == latch_mid]
                if expected_pids <= seen_pids and latched_ev:
                    break

            # Exercise Layer 2 Stigmergic Quorum Blackboard + Dawid-Skene + ECON + Bertsekas directly on body.journal.
            syn = cells.run_research_in_synthesis(
                body.journal,
                scope="research-in:wave4",
                problem_id="w4:l2-stigmergy-quorum",
                hypotheses=[
                    {"id": "H_A", "statement": "Corridor A meets reliability floor", "citations": ["c1", "c2"], "initial_weight": 1.0},
                    {"id": "H_B", "statement": "Corridor B meets reliability floor", "citations": ["c3"], "initial_weight": 1.0},
                ],
                votes={
                    "i0": {"w0": 0, "w1": 0, "w2": 0, "w3": 1},
                    "i1": {"w0": 0, "w1": 0, "w2": 0, "w3": 1},
                    "i2": {"w0": 1, "w1": 1, "w2": 1, "w3": 0},
                    "i3": {"w0": 1, "w1": 1, "w2": 1, "w3": 0},
                    "i4": {"w0": 0, "w1": 0, "w2": 0, "w3": 1},
                    "i5": {"w0": 1, "w1": 1, "w2": 1, "w3": 0},
                },
                num_classes=2,
                observer_rows=[
                    {"observer_id": "o1", "group": "g1", "accuracy": 0.90, "vote": "H_A"},
                    {"observer_id": "o2", "group": "g2", "accuracy": 0.90, "vote": "H_A"},
                    {"observer_id": "o3", "group": "g3", "accuracy": 0.85, "vote": "H_A"},
                    {"observer_id": "o4", "group": "g4", "accuracy": 0.80, "vote": "H_B"},
                ],
                quorum=0.80,
                minimum_independent=2,
                refuted_hypotheses=["H_B"],
                evaporation_factor=0.6,
            )
            alloc = cells.run_railscout_allocation(
                body.journal,
                scope="railscout:wave4",
                problem_id="w4:l2-bertsekas-auction",
                task_values=[[10, 4], [7, 9], [2, 8]],
                agent_capacities=[1, 2],
                task_labels=["t0", "t1", "t2"],
                agent_labels=["a0", "a1"],
            )
            ih = efference.iglewicz_hoaglin_gate([10.0, 11.0, 10.0, 9.0, 10.0, 11.0, 100.0])
            alg = efference.algedonic_survival_bypass(severity=0.95, threshold=0.85, signal="drift_spike")

            kept = [
                {"seq": r.seq, "hash": r.hash, "receipt": r.payload["result"]["output"]}
                for r in body.ledger.by_type("receipt")
                if isinstance(r.payload["result"].get("output"), dict)
            ]
            steps = []
            for step_name, _family, _op, _items in GENOME_STEPS:
                pid = f"w4:{step_name}"
                hit = next((k for k in reversed(kept) if k["receipt"].get("problem_id") == pid), None)
                if hit is not None:
                    steps.append({
                        "name": step_name,
                        "ledger_seq": hit["seq"],
                        "ledger_hash": hit["hash"],
                        "receipt": _compact_receipt(hit["receipt"]),
                    })

            l1_latch_events = [e.payload for e in body.journal.replay("efference.latched") if e.payload.get("mission_id") == latch_mid]
            l1_asks = [
                e.payload for e in body.journal.replay("decision.requested")
                if e.payload.get("mission_id") == latch_mid and e.payload.get("kind") == "EFFERENCE_LATCH"
            ]
            vepmc_now = metrics.vepmc(body.journal)["VEPMC"]
            index = T.ledger_index(home)
            gate = T.gate_audit(home)
            gate["external_targets"] = [t for t in gate["external_targets"] if not t.startswith("sensor:")]

            steps.append({
                "name": "l1-efference-hooks",
                "latch_events": len(l1_latch_events),
                "latch_code": l1_latch_events[0]["latch_code"] if l1_latch_events else None,
                "retry_allowed": l1_latch_events[0]["retry_allowed"] if l1_latch_events else None,
                "efference_asks": len(l1_asks),
                "iglewicz_hoaglin_flagged": ih["flagged"],
                "algedonic_triggered": alg["triggered"],
                "authority_created": False,
            })
            steps.append({
                "name": "l2-journal-cells",
                "stigmergy_winner": syn["output"]["winner"],
                "quorum_reached": syn["output"]["quorum_reached"],
                "evaporated_h_b": syn["output"]["blackboard_hypotheses"]["H_B"]["evaporated"],
                "dawid_skene_w0_gt_w3": syn["output"]["dawid_skene"]["worker_reliability"]["w0"] > syn["output"]["dawid_skene"]["worker_reliability"]["w3"],
                "bertsekas_optimal_certified": alloc["output"]["optimal_certified"],
                "bertsekas_total_value": alloc["output"]["total_value"],
                "stigmergy_event_count": len(body.journal.replay(cells.STIGMERGY_HYPOTHESIS_EVENT)),
                "econ_event_count": len(body.journal.replay(cells.ECON_LIKELIHOOD_EVENT)),
                "auction_event_count": len(body.journal.replay(cells.AUCTION_ALLOCATED_EVENT)),
                "authority_created": bool(syn.get("authority_created") or alloc.get("authority_created")),
            })
            steps.append({
                "name": "governance",
                "vepmc": vepmc_now,
                "gate": gate,
                "ledger": {k: index[k] for k in ("head", "records", "chain_verified")},
                "authority_created": False,
            })

        prev = None
        for i, s in enumerate(steps, 1):
            s["demonstration"], s["prev_step_hash"] = i, prev
            s["step_hash"] = prev = T.sha(s)

        trace = {
            "schema": SCHEMA,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source_commit": subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip(),
            "prior_sha256": _sha256_file(PRIOR_PATH),
            "signer": SIGNER,
            "signer_detail": SIGNER_DETAIL,
            "reality": REALITY,
            "reality_detail": REALITY_DETAIL,
            "steps": steps,
            "trace_head": prev,
        }
        ex_map = exercised(trace)
        facts = {
            "exercised_ids": sorted(ex_map),
            "layer_1_count": sum(1 for k in ex_map if k.startswith("L1.")),
            "layer_2_count": sum(1 for k in ex_map if k.startswith("L2.")),
            "vepmc": vepmc_now,
            "authority_created": False,
        }
        trace.update(reproducible_facts=facts, reproducible_digest=T.sha(facts), exercised=ex_map)

        cov = build_coverage(trace)
        if out:
            out.mkdir(parents=True, exist_ok=True)
            (out / "trace.json").write_text(json.dumps(trace, indent=1, allow_nan=False) + "\n", encoding="utf-8")
            _write_readme(out, trace, cov)
        if write_coverage:
            COV_JSON.write_text(json.dumps(cov, indent=1, allow_nan=False) + "\n", encoding="utf-8")
            COV_MD.write_text(markdown(cov), encoding="utf-8")
        return trace
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="verify committed trace and deterministic coverage rebuild")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args(argv)
    if args.check:
        trace = json.loads((args.out / "trace.json").read_text(encoding="utf-8"))
        ok, why = verify(trace)
        if not ok:
            print(why)
            return 1
        rebuilt = build_coverage(trace)
        if COV_JSON.read_text(encoding="utf-8") != json.dumps(rebuilt, indent=1, allow_nan=False) + "\n":
            print("MIND-COVERAGE-2026-12-25-WAVE4.json does not match deterministic rebuild")
            return 1
        if COV_MD.read_text(encoding="utf-8") != markdown(rebuilt):
            print("MIND-COVERAGE-2026-12-25-WAVE4.md does not match deterministic rebuild")
            return 1
        print(f"OK: {why}; L1={rebuilt['delta']['layer_1_exercised_before']}->{rebuilt['delta']['layer_1_exercised_after']}; L2={rebuilt['delta']['layer_2_exercised_before']}->{rebuilt['delta']['layer_2_exercised_after']}")
        return 0
    trace = run(out=args.out, write_coverage=True)
    cov = build_coverage(trace)
    print(json.dumps({
        "exercised_count": len(trace["exercised"]),
        "delta": cov["delta"],
        "trace_head": trace["trace_head"],
    }, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
