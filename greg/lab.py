"""Whole-organism end-to-end Dry-Run harness for UNIIMENTE / GREG (WO-0012).

Single repeatable command:
    python -m greg.lab dry-run --state-dir <dir>

Exercises the REAL integrated stack strictly in ``LIVE=false`` dry-run mode:
1. Boots a ``Body`` with ``StopWatch`` armed (``greg.stopping``).
2. Evaluates Shared Regenerative Treasury & Per-Organ Metabolic Homeostasis
   (``capital.metabolism``) across all 5 enterprise organs.
3. Validates and health-checks all governed Tool Adapters (``greg.tools.registry``).
4. Runs Functional Morphogenesis (``greg.funnel_morphogenesis``) on a bounded
   digital audience-funnel signal.
5. Runs Sleep-Time Compute (``greg.sleep_compute``) querying the Mechanism Alchemy
   Catalog and queueing dry-run briefs onto the Founder Grading Desk.
6. Grades one dry-run brief on ``greg.grading`` and confirms autonomy stage stays
   strictly at ``SHADOW`` until a signed founder graduation envelope exists.
7. Issues and completes a real ``StopWatch`` STOP verifying zero leaked children.
8. Writes ``dry_run_receipt.json`` with verifiable pass/fail evidence.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

from capital.metabolism import allocate_regenerative, evaluate_organ
from greg import autonomy, funnel_morphogenesis, grading, sleep_compute
from greg.body import Body, init_body
from greg.journal import sha256_json
from greg.tools import registry as tool_registry

DEFAULT_DRY_RUN_SIGNAL = {
    "signal_id": "sig-wo0012-dryrun-001",
    "organ_id": "DALEOBANKS",
    "title": "Bilingual digital research digest funnel (dry-run validation)",
    "digital_channel": "newsletter_funnel",
    "audience_size": 2500,
    "conversion_estimate": 0.04,
    "estimated_monthly_revenue_usd": "400.00",
    "estimated_monthly_cost_usd": "45.00",
    "evidence_summary": "Synthetic dry-run validation signal; zero external traffic or spend.",
    "source_ref": "dry-run://greg-lab/default",
}


def run_whole_organism_dry_run(
    state_dir: Path,
    *,
    quality_floor: float = 0.85,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Execute the full WO-0012 dry-run and write ``dry_run_receipt.json``."""
    target = Path(state_dir).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    ran_at = ts.isoformat().replace("+00:00", "Z")
    steps: list[dict[str, Any]] = []

    def _record_step(name: str, ok: bool, evidence: dict[str, Any]) -> None:
        steps.append({"step": name, "ok": bool(ok), "evidence": evidence})

    # Step 1: Boot real Body + StopWatch (embedded owns_process=False so CLI/tests stay isolated)
    body_dir = target / "body"
    from greg.body import Layout
    if not Layout(body_dir).config.exists():
        init_body(body_dir, read_roots=[str(body_dir)])
    with Body(body_dir, clock=lambda: ts) as body:
        from greg.stopping import StopWatch
        watch = body.stop_watch
        created_watch = False
        if watch is None:
            watch = body.stop_watch = StopWatch(body)
            created_watch = True
        _record_step(
            "body_boot_and_stopwatch",
            watch is not None,
            {"body_id": body.config.get("body_id"), "stopwatch_armed": watch is not None, "live": False},
        )

        # Step 2: Shared Regenerative Treasury & 5-organ Metabolic Homeostasis
        organ_decisions = [
            sleep_compute._decision_to_dict(evaluate_organ(m, evaluated_at=ran_at))
            for m in sleep_compute.DEFAULT_DRY_RUN_METRICS
        ]
        alloc = allocate_regenerative(
            "1000.00",
            requirements={"hard_survival_bills": "100.00"},
            payment_proven=False,
            evaluated_at=ran_at,
        )
        _record_step(
            "metabolic_treasury",
            len(organ_decisions) == 5,
            {
                "organs_evaluated": len(organ_decisions),
                "organ_states": organ_decisions,
                "sample_waterfall_surplus_usd": str(alloc.surplus_usd),
                "sample_waterfall_held_tiers": dict(alloc.held_tiers),
                "payment_proven": False,
            },
        )

        # Step 3: Governed Tool Adapter Registry validation (no external side effects)
        manifests = tool_registry.validate_all_manifests()
        health = tool_registry.healthcheck_all()
        _record_step(
            "governed_tool_registry",
            len(manifests) >= 4,
            {
                "adapter_count": len(manifests),
                "adapters": sorted(manifests.keys()),
                "health": {k: v.get("ok") for k, v in health.items()},
            },
        )

        # Step 4: Functional Morphogenesis dry-run proposal
        sig = funnel_morphogenesis.build_signal_from_dict(DEFAULT_DRY_RUN_SIGNAL)
        cell = funnel_morphogenesis.propose_venture_cell(
            sig,
            journal=body.journal,
            now=ts,
            held_out=True,
            live=False,
        )
        _record_step(
            "functional_morphogenesis",
            cell["live"] is False and bool(cell.get("grading_item_id")),
            {
                "cell_id": cell["cell_id"],
                "status": cell["status"],
                "projected_margin_usd": cell["projected_margin_usd"],
                "grading_item_id": cell.get("grading_item_id"),
            },
        )

        # Step 5: Sleep-Time Compute cycle
        sleep_res = sleep_compute.run_sleep_cycle(
            journal=body.journal,
            query="autonomy metabolism bridge stop",
            queue_briefs=True,
            max_briefs=2,
            now=ts,
            live=False,
        )
        _record_step(
            "sleep_time_compute",
            sleep_res.live is False and len(sleep_res.organ_decisions) == 5,
            {
                "cycle_id": sleep_res.cycle_id,
                "alchemy_hits": len(sleep_res.alchemy_hits),
                "briefs_queued": len(sleep_res.queued_briefs),
            },
        )

        # Step 6: Grading Desk verdict + verify autonomy remains SHADOW without signed envelope
        item_id = cell["grading_item_id"]
        grade = grading.record_grade(
            body.journal,
            item_id,
            "approve",
            reason="WO-0012 dry-run check approved; stays SHADOW pending signed founder envelope",
            actor="founder",
            now=ts,
            quality_floor=quality_floor,
        )
        snap = grading.desk_snapshot(body.journal)
        stages_after = autonomy.effective_graduations(body.journal)
        cell_tkey = autonomy.tuple_key(cell["tuple"])
        cell_stage = stages_after.get(cell_tkey, {}).get("stage", "SHADOW")
        _record_step(
            "grading_desk_and_autonomy_gate",
            grade["verdict"] == "approve" and cell_stage == "SHADOW",
            {
                "graded_item_id": item_id,
                "verdict": grade["verdict"],
                "stage_after_grade": cell_stage,
                "desk_summary": snap["summary"],
            },
        )

        # Step 7: Real StopWatch STOP check (confirms clean exit / zero leaked children)
        try:
            watch.notice()
            watch.loop_ended()
            stop_record = watch.finish()
        finally:
            if created_watch:
                watch.close()
                body.stop_watch = None
        _record_step(
            "stop_verification",
            bool(stop_record.get("confirmed")),
            {
                "confirmed": stop_record.get("confirmed"),
                "not_confirmed": stop_record.get("not_confirmed", []),
                "seconds": stop_record.get("seconds"),
            },
        )

    all_ok = all(s["ok"] for s in steps)
    receipt = {
        "schema": "uniimente.wo0012.dry_run_receipt.v1",
        "ran_at": ran_at,
        "live": False,
        "state_dir": str(target),
        "quality_floor": quality_floor,
        "ok": all_ok,
        "steps": steps,
    }
    receipt["receipt_sha256"] = sha256_json(receipt)
    receipt_path = target / "dry_run_receipt.json"
    receipt_path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="UNIIMENTE / GREG Whole-Organism Dry-Run Lab (WO-0012)")
    sub = parser.add_subparsers(dest="command", required=True)
    dr = sub.add_parser("dry-run", help="Run an end-to-end LIVE=false dry-run across the integrated stack")
    dr.add_argument("--state-dir", type=Path, required=True, help="Directory for dry-run journal and receipt")
    dr.add_argument("--quality-floor", type=float, default=0.85, help="Founder Quality Floor [0..1]")
    args = parser.parse_args(argv)

    if args.command == "dry-run":
        receipt = run_whole_organism_dry_run(args.state_dir, quality_floor=args.quality_floor)
        status = "PASS" if receipt["ok"] else "FAIL"
        print(f"WO-0012 Dry-Run: {status} ({sum(1 for s in receipt['steps'] if s['ok'])}/{len(receipt['steps'])} steps)")
        for s in receipt["steps"]:
            print(f"  [{'OK' if s['ok'] else 'FAIL'}] {s['step']}")
        print(f"Receipt: {Path(args.state_dir).expanduser().resolve() / 'dry_run_receipt.json'}")
        print(f"SHA-256: {receipt['receipt_sha256']}")
        return 0 if receipt["ok"] else 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
