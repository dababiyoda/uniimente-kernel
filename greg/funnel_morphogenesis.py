"""Functional Morphogenesis engine for autonomous digital venture cells (WO-0012).

Evaluates audience-funnel / opportunity signals strictly inside the 5 UNIIMENTE
enterprise organs and proposes bounded, ``LIVE=false`` digital venture cells to
the Founder Grading Desk when metabolic health and quality-floor rules permit.

Rules enforced here:
- Rejects any proposal outside the 5 enterprise organs or marked offline/non-digital.
- Never sets ``LIVE=true``, never spends real funds, never publishes externally.
- Every proposed cell is routed as a dry-run item onto ``greg.grading`` for
  Alfonso's review before any capital or autonomy progression is considered.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping

from capital.metabolism import MetabolicState, OrganMetrics, evaluate_organ
from greg.journal import Journal, sha256_json
from greg.sleep_compute import ENTERPRISE_ORGANS

MAX_DRY_RUN_BUDGET_USD = Decimal("250.00")

_DISALLOWED_CHANNELS = frozenset({"offline_physical", "in_person_clinic", "field_fleet", "brick_and_mortar"})


@dataclass(frozen=True)
class FunnelSignal:
    """One structured audience-funnel or digital-demand signal."""

    signal_id: str
    organ_id: str
    title: str
    digital_channel: str
    audience_size: int
    conversion_estimate: float
    estimated_monthly_revenue_usd: Decimal
    estimated_monthly_cost_usd: Decimal
    evidence_summary: str
    source_ref: str = "dry-run://signals"

    def to_dict(self) -> dict[str, Any]:
        return {
            "signal_id": self.signal_id,
            "organ_id": self.organ_id,
            "title": self.title,
            "digital_channel": self.digital_channel,
            "audience_size": self.audience_size,
            "conversion_estimate": self.conversion_estimate,
            "estimated_monthly_revenue_usd": f"{self.estimated_monthly_revenue_usd:.2f}",
            "estimated_monthly_cost_usd": f"{self.estimated_monthly_cost_usd:.2f}",
            "evidence_summary": self.evidence_summary,
            "source_ref": self.source_ref,
        }


def _to_dec(value: Any, *, field: str) -> Decimal:
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"{field} must be a valid decimal amount") from exc
    if not dec.is_finite() or dec < Decimal("0"):
        raise ValueError(f"{field} must be a finite non-negative amount")
    return dec.quantize(Decimal("0.01"))


def _validate_signal(signal: FunnelSignal) -> None:
    if signal.organ_id not in ENTERPRISE_ORGANS:
        raise ValueError(
            f"organ_id {signal.organ_id!r} is outside UNIIMENTE enterprise organs {ENTERPRISE_ORGANS}"
        )
    if not signal.signal_id.strip() or not signal.title.strip():
        raise ValueError("signal_id and title must be non-empty")
    if signal.digital_channel.strip().lower() in _DISALLOWED_CHANNELS:
        raise ValueError(
            f"channel {signal.digital_channel!r} is outside UNIIMENTE's 100% digital enterprise scope"
        )
    if signal.audience_size < 0:
        raise ValueError("audience_size must be >= 0")
    if not 0.0 <= float(signal.conversion_estimate) <= 1.0:
        raise ValueError("conversion_estimate must be in [0.0, 1.0]")
    if not signal.evidence_summary.strip():
        raise ValueError("evidence_summary must be non-empty")


def build_signal_from_dict(raw: Mapping[str, Any]) -> FunnelSignal:
    """Validate and construct a ``FunnelSignal`` from an untrusted API/UI mapping."""
    return FunnelSignal(
        signal_id=str(raw.get("signal_id") or "").strip(),
        organ_id=str(raw.get("organ_id") or "").strip(),
        title=str(raw.get("title") or "").strip(),
        digital_channel=str(raw.get("digital_channel") or "newsletter_funnel").strip(),
        audience_size=int(raw.get("audience_size", 0)),
        conversion_estimate=float(raw.get("conversion_estimate", 0.0)),
        estimated_monthly_revenue_usd=_to_dec(
            raw.get("estimated_monthly_revenue_usd", "0.00"),
            field="estimated_monthly_revenue_usd",
        ),
        estimated_monthly_cost_usd=_to_dec(
            raw.get("estimated_monthly_cost_usd", "0.00"),
            field="estimated_monthly_cost_usd",
        ),
        evidence_summary=str(raw.get("evidence_summary") or "").strip(),
        source_ref=str(raw.get("source_ref") or "dry-run://signals").strip(),
    )


def propose_venture_cell(
    signal: FunnelSignal,
    *,
    organ_metrics: OrganMetrics | None = None,
    journal: Journal | None = None,
    now: datetime | None = None,
    held_out: bool = False,
    live: bool = False,
) -> dict[str, Any]:
    """Evaluate one digital funnel signal and queue a bounded dry-run cell proposal."""
    if live:
        raise ValueError("Functional Morphogenesis refuses live=True; cells launch as dry-run proposals only")
    _validate_signal(signal)

    ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    proposed_at = ts.isoformat().replace("+00:00", "Z")

    metrics = organ_metrics or OrganMetrics(
        organ_id=signal.organ_id,
        settled_revenue_usd="0.00",
        burn_usd="10.00",
        budget_cap_usd="100.00",
        runway_months="12.0",
        payment_proven=False,
    )
    decision = evaluate_organ(metrics, evaluated_at=proposed_at)
    expected_margin = signal.estimated_monthly_revenue_usd - signal.estimated_monthly_cost_usd
    cost_capped = signal.estimated_monthly_cost_usd <= MAX_DRY_RUN_BUDGET_USD

    hold_reasons: list[str] = []
    if decision.state in (MetabolicState.HIBERNATING, MetabolicState.APOPTOSIS):
        hold_reasons.append(f"parent organ {signal.organ_id} is {decision.state.value}")
    if expected_margin <= Decimal("0.00"):
        hold_reasons.append(f"non-positive projected monthly margin ({expected_margin:.2f} USD)")
    if not cost_capped:
        hold_reasons.append(
            f"estimated monthly cost ({signal.estimated_monthly_cost_usd:.2f}) exceeds dry-run cap ({MAX_DRY_RUN_BUDGET_USD:.2f})"
        )

    status = "PROPOSED_DRY_RUN" if not hold_reasons else "HELD_FOR_EVIDENCE"
    band = "$0" if signal.estimated_monthly_cost_usd == 0 else ("up to $100" if signal.estimated_monthly_cost_usd <= Decimal("100.00") else "over $100")
    cell_tuple = {
        "capability": "venture.assess",
        "action_class": "internal_write",
        "target_pattern": "deliver:*",
        "budget_band": band,
    }

    current_stage = "SHADOW"
    if journal is not None:
        from greg import autonomy

        stage_entry = autonomy.organ_stages(journal).get(
            (autonomy.organ_name(signal.organ_id), autonomy.tuple_key(cell_tuple))
        )
        if stage_entry is not None:
            current_stage = str(stage_entry.get("stage", "SHADOW"))

    cell_id = "cell-" + sha256_json({
        "signal": signal.to_dict(),
        "proposed_at": proposed_at,
        "status": status,
    })[7:23]
    proposal = {
        "cell_id": cell_id,
        "status": status,
        "live": False,
        "organ_id": signal.organ_id,
        "organ_metabolic_state": decision.state.value,
        "autonomy_stage": current_stage,
        "projected_margin_usd": f"{expected_margin:.2f}",
        "hold_reasons": hold_reasons,
        "tuple": cell_tuple,
        "signal": signal.to_dict(),
        "proposed_at": proposed_at,
    }

    grading_item = None
    if journal is not None:
        from greg import grading

        grading_item = grading.submit_item(
            journal,
            organ=signal.organ_id,
            tuple_=cell_tuple,
            summary=f"[Morphogenesis {status}] {signal.title} (margin ${expected_margin:.2f}/mo)"[:240],
            artifact_sha256=sha256_json(proposal),
            producer_actor=f"morphogenesis-{signal.organ_id.lower()}",
            held_out=held_out,
            now=ts,
            dry_run=True,
        )
        proposal["grading_item_id"] = grading_item["item_id"]
        journal.record("morphogenesis.cell_proposed", proposal, key=cell_id)
    return proposal
