"""Functional Morphogenesis engine for autonomous digital venture cells (WO-0012).

Evaluates audience-funnel / opportunity signals strictly inside the 5 UNIIMENTE
enterprise organs and proposes bounded, ``LIVE=false`` digital venture cells to
the Founder Grading Desk when metabolic health and underwriting rules permit.

Strict invariants enforced here:
- Rejects any proposal outside the 5 enterprise organs or containing offline /
  physical / brick-and-mortar terms in channel, title, or evidence.
- Rejects ``audience_size < 100``, ``estimated_monthly_cost_usd <= 0``, and
  unrealistic revenue/audience ratios (``> $1000/mo`` per audience member
  without explicit ``revenue_per_audience_evidence``).
- Screens untrusted text and optional ``user_feedback`` through
  ``greg.dataplane`` (prompt-injection safe quarantine).
- Persists rejected-proposal content-hash fingerprints from verified founder
  rejections and ``morphogenesis.cell_rejected`` events so rejected proposals
  cannot be re-proposed unless materially revised with new evidence.
- Never sets ``LIVE=true``, never spends real funds, never publishes externally.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import re
from typing import Any, Mapping

from capital.metabolism import MetabolicState, OrganMetrics, evaluate_organ
from greg import dataplane
from greg.journal import Journal, sha256_json
from greg.sleep_compute import ENTERPRISE_ORGANS

MAX_DRY_RUN_BUDGET_USD = Decimal("250.00")
MIN_AUDIENCE_SIZE = 100
MAX_MONTHLY_REVENUE_PER_AUDIENCE_USD = Decimal("1000.00")

_DISALLOWED_CHANNELS = frozenset({
    "offline_physical",
    "in_person_clinic",
    "field_fleet",
    "brick_and_mortar",
    "retail_shop",
    "physical_store",
    "restaurant",
})

_OFFLINE_PHRASE_PATTERNS = tuple(
    re.compile(pat, re.IGNORECASE)
    for pat in (
        r"\boffline\b",
        r"\bphysical\s+(store|shop|location|clinic|office|branch|warehouse|venue)\b",
        r"\bretail\s+(shop|store|outlet|space|location)\b",
        r"\b(5th|fifth)\s+avenue\b",
        r"\bbrick[-_ ]and[-_ ]mortar\b",
        r"\bin[-_ ]person\b",
        r"\bfield[-_ ]fleet\b",
        r"\brestaurant\b",
        r"\bcoffee\s+shop\b",
        r"\bcafe\b",
        r"\bstorefront\b",
        r"\bclinic\b",
        r"\bsalon\b",
        r"\bfood\s+truck\b",
        r"\bfarmers?\s+market\b",
        r"\bpop[-_ ]up\s+shop\b",
        r"\bwarehouse\b",
    )
)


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
    revenue_per_audience_evidence: str = ""
    user_feedback: str = ""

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
            "revenue_per_audience_evidence": self.revenue_per_audience_evidence,
            "user_feedback": self.user_feedback,
        }


def _to_dec(value: Any, *, field: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a valid decimal amount")
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"{field} must be a valid decimal amount") from exc
    if not dec.is_finite() or dec < Decimal("0"):
        raise ValueError(f"{field} must be a finite non-negative amount")
    return dec.quantize(Decimal("0.01"))


def _check_offline_terms(*texts: str) -> None:
    for text in texts:
        for pat in _OFFLINE_PHRASE_PATTERNS:
            if pat.search(text):
                raise ValueError(
                    f"proposal text matched offline/physical term ({pat.pattern}); outside UNIIMENTE's 100% digital enterprise scope"
                )


def _screen_untrusted_text(signal: FunnelSignal, journal: Journal | None) -> list[str]:
    flags: list[str] = []
    fields = (
        ("title", signal.title),
        ("evidence_summary", signal.evidence_summary),
        ("source_ref", signal.source_ref),
        ("user_feedback", signal.user_feedback),
        ("revenue_per_audience_evidence", signal.revenue_per_audience_evidence),
    )
    for field_name, text in fields:
        if not text:
            continue
        found = dataplane.instruction_shaped(text)
        if found:
            flags.extend(f"{field_name}:{f}" for f in found)
            if dataplane.quarantines(found):
                if journal is not None:
                    dataplane.ingest(
                        journal,
                        source=f"morphogenesis:{signal.signal_id}:{field_name}",
                        content=text,
                        channel="morphogenesis_feedback",
                    )
                raise ValueError(
                    f"untrusted text in {field_name} quarantined as instruction-shaped content"
                )
    return flags


def proposal_fingerprint(signal: FunnelSignal) -> str:
    """Stable content-hash fingerprint identifying a venture proposal idea."""
    norm_title = " ".join(signal.title.strip().lower().split())
    norm_channel = " ".join(signal.digital_channel.strip().lower().split())
    return sha256_json({
        "organ_id": signal.organ_id,
        "title": norm_title,
        "digital_channel": norm_channel,
    })


def rejected_proposal_fingerprints(journal: Journal) -> set[str]:
    """Return content-hash fingerprints of proposals rejected by verified founder grades or explicit records."""
    from greg import autonomy

    rejected: set[str] = set()
    for e in journal.replay("morphogenesis.cell_rejected"):
        fp = e.payload.get("proposal_fingerprint")
        if isinstance(fp, str) and fp:
            rejected.add(fp)

    verified_reject_item_ids = {
        e.payload.get("item_id")
        for e in autonomy._verified_founder_grades(journal)
        if e.payload.get("verdict") == "reject"
    }
    if not verified_reject_item_ids:
        return rejected
    for e in journal.replay("morphogenesis.cell_proposed"):
        p = e.payload
        if p.get("grading_item_id") in verified_reject_item_ids:
            fp = p.get("proposal_fingerprint")
            if isinstance(fp, str) and fp:
                rejected.add(fp)
            else:
                sig = p.get("signal")
                if isinstance(sig, Mapping):
                    norm_title = " ".join(str(sig.get("title") or "").strip().lower().split())
                    norm_channel = " ".join(str(sig.get("digital_channel") or "").strip().lower().split())
                    rejected.add(
                        sha256_json({
                            "organ_id": str(sig.get("organ_id") or ""),
                            "title": norm_title,
                            "digital_channel": norm_channel,
                        })
                    )
    return rejected


def _norm_text(text: Any) -> str:
    return " ".join(str(text or "").strip().lower().split())


def _signal_metrics_snapshot(sig: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "audience_size": sig.get("audience_size"),
        "conversion_estimate": sig.get("conversion_estimate"),
        "estimated_monthly_revenue_usd": str(sig.get("estimated_monthly_revenue_usd") or ""),
        "estimated_monthly_cost_usd": str(sig.get("estimated_monthly_cost_usd") or ""),
    }


def _prior_rejected_records(journal: Journal | None, fp: str) -> list[dict[str, Any]]:
    if journal is None:
        return []
    out: list[dict[str, Any]] = []
    for e in journal.replay("morphogenesis.cell_rejected"):
        p = e.payload
        if p.get("proposal_fingerprint") == fp:
            out.append(dict(p))
    return out


def validate_revision_evidence(
    revision_evidence: str,
    signal: FunnelSignal,
    *,
    prior_records: tuple[Mapping[str, Any], ...] | list[dict[str, Any]] = (),
) -> str:
    """Require substantive, non-trivial, non-identical revision evidence before retrying a rejected proposal."""
    rev_clean = str(revision_evidence or "").strip()
    if len(rev_clean) < 24:
        raise ValueError(
            "proposal was previously rejected; revision_evidence must be substantive (at least 24 characters and 4 distinct words of 3+ alphanumeric chars)"
        )
    distinct_words = {w for w in re.findall(r"[a-z0-9]{3,}", rev_clean.lower())}
    if len(distinct_words) < 4:
        raise ValueError(
            "proposal was previously rejected; revision_evidence must contain at least 4 distinct alphanumeric words of length >= 3"
        )
    rev_flags = dataplane.instruction_shaped(rev_clean)
    if dataplane.quarantines(rev_flags):
        raise ValueError("revision_evidence quarantined as instruction-shaped content")
    norm_rev = _norm_text(rev_clean)
    if norm_rev in {_norm_text(signal.evidence_summary), _norm_text(signal.revenue_per_audience_evidence)}:
        raise ValueError("revision_evidence must supply new evidence distinct from the proposal's existing evidence_summary")
    for rec in prior_records:
        prior_ev = _norm_text(rec.get("evidence_summary"))
        prior_rev = _norm_text(rec.get("revision_evidence"))
        if norm_rev in (prior_ev, prior_rev) and norm_rev:
            raise ValueError("revision_evidence matches previously rejected proposal evidence")
        prior_metrics = rec.get("metrics")
        if (
            isinstance(prior_metrics, Mapping)
            and prior_metrics == _signal_metrics_snapshot(signal.to_dict())
            and _norm_text(signal.evidence_summary) == prior_ev
            and norm_rev == prior_ev
        ):
            raise ValueError("revised proposal matches prior rejected evidence and metrics")
    return rev_clean


def record_rejected_proposal(
    journal: Journal,
    proposal: Mapping[str, Any],
    *,
    reason: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Persist a rejected-proposal fingerprint and prior evidence snapshot into the journal."""
    sig = proposal.get("signal") or {}
    fp = proposal.get("proposal_fingerprint")
    if not isinstance(fp, str) or not fp:
        norm_title = " ".join(str(sig.get("title") or "").strip().lower().split())
        norm_channel = " ".join(str(sig.get("digital_channel") or "").strip().lower().split())
        fp = sha256_json({
            "organ_id": str(sig.get("organ_id") or proposal.get("organ_id") or ""),
            "title": norm_title,
            "digital_channel": norm_channel,
        })
    ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    rec = {
        "cell_id": proposal.get("cell_id"),
        "proposal_fingerprint": fp,
        "organ_id": proposal.get("organ_id"),
        "evidence_summary": str(sig.get("evidence_summary") or "").strip()[:500],
        "revision_evidence": str(proposal.get("revision_evidence") or "").strip()[:500],
        "metrics": _signal_metrics_snapshot(sig) if isinstance(sig, Mapping) else {},
        "reason": str(reason or "rejected").strip()[:500],
        "rejected_at": ts.isoformat().replace("+00:00", "Z"),
    }
    journal.record("morphogenesis.cell_rejected", rec, key=[fp, rec["rejected_at"]])
    return rec


def _validate_signal(signal: FunnelSignal) -> None:
    if signal.organ_id not in ENTERPRISE_ORGANS:
        raise ValueError(
            f"organ_id {signal.organ_id!r} is outside UNIIMENTE enterprise organs {ENTERPRISE_ORGANS}"
        )
    if not signal.signal_id.strip() or not signal.title.strip():
        raise ValueError("signal_id and title must be non-empty")
    channel_low = signal.digital_channel.strip().lower()
    if channel_low in _DISALLOWED_CHANNELS:
        raise ValueError(
            f"channel {signal.digital_channel!r} is outside UNIIMENTE's 100% digital enterprise scope"
        )
    _check_offline_terms(signal.digital_channel, signal.title, signal.evidence_summary)
    if isinstance(signal.audience_size, bool) or signal.audience_size < MIN_AUDIENCE_SIZE:
        raise ValueError(f"audience_size must be >= {MIN_AUDIENCE_SIZE}")
    conv = float(signal.conversion_estimate)
    if not 0.0 <= conv <= 1.0:
        raise ValueError("conversion_estimate must be in [0.0, 1.0]")
    if signal.estimated_monthly_cost_usd <= Decimal("0.00"):
        raise ValueError("estimated_monthly_cost_usd must be > 0.00")
    rev_per_audience = signal.estimated_monthly_revenue_usd / Decimal(signal.audience_size)
    if rev_per_audience > MAX_MONTHLY_REVENUE_PER_AUDIENCE_USD and not signal.revenue_per_audience_evidence.strip():
        raise ValueError(
            f"estimated_monthly_revenue_usd / audience_size ({rev_per_audience:.2f}) exceeds "
            f"${MAX_MONTHLY_REVENUE_PER_AUDIENCE_USD:.2f}/mo without explicit revenue_per_audience_evidence"
        )
    if not signal.evidence_summary.strip():
        raise ValueError("evidence_summary must be non-empty")


def build_signal_from_dict(raw: Mapping[str, Any]) -> FunnelSignal:
    """Validate and construct a ``FunnelSignal`` from an untrusted API/UI mapping."""
    aud_raw = raw.get("audience_size", 0)
    if isinstance(aud_raw, bool):
        raise ValueError("audience_size must be an integer")
    return FunnelSignal(
        signal_id=str(raw.get("signal_id") or "").strip(),
        organ_id=str(raw.get("organ_id") or "").strip(),
        title=str(raw.get("title") or "").strip(),
        digital_channel=str(raw.get("digital_channel") or "newsletter_funnel").strip(),
        audience_size=int(aud_raw),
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
        revenue_per_audience_evidence=str(raw.get("revenue_per_audience_evidence") or "").strip(),
        user_feedback=str(raw.get("user_feedback") or "").strip(),
    )


def propose_venture_cell(
    signal: FunnelSignal,
    *,
    organ_metrics: OrganMetrics | None = None,
    journal: Journal | None = None,
    now: datetime | None = None,
    held_out: bool = False,
    live: bool = False,
    rejected_fingerprints: set[str] | None = None,
    revision_evidence: str = "",
) -> dict[str, Any]:
    """Evaluate one digital funnel signal and queue a bounded dry-run cell proposal."""
    if live:
        raise ValueError("Functional Morphogenesis refuses live=True; cells launch as dry-run proposals only")
    _validate_signal(signal)
    dataplane_flags = _screen_untrusted_text(signal, journal)

    fp = proposal_fingerprint(signal)
    all_rejected: set[str] = set(rejected_fingerprints or ())
    if journal is not None:
        all_rejected |= rejected_proposal_fingerprints(journal)
    if fp in all_rejected:
        prior_records = _prior_rejected_records(journal, fp)
        rev_clean = validate_revision_evidence(
            revision_evidence,
            signal,
            prior_records=prior_records,
        )
    else:
        rev_clean = str(revision_evidence or "").strip()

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
        from greg import autonomy, grading

        target_tkey = autonomy.tuple_key(cell_tuple)
        target_organ = autonomy.organ_name(signal.organ_id)
        for entry in grading.desk_snapshot(journal, organ=signal.organ_id).get("graduations", []):
            if (
                autonomy.organ_name(entry.get("subject")) == target_organ
                and autonomy.tuple_key(entry.get("tuple", {})) == target_tkey
            ):
                current_stage = str(entry.get("stage", "SHADOW"))
                break

    cell_id = "cell-" + sha256_json({
        "signal": signal.to_dict(),
        "proposed_at": proposed_at,
        "status": status,
        "revision_evidence": str(revision_evidence or "").strip(),
    })[7:23]
    proposal = {
        "cell_id": cell_id,
        "proposal_fingerprint": fp,
        "status": status,
        "live": False,
        "organ_id": signal.organ_id,
        "organ_metabolic_state": decision.state.value,
        "autonomy_stage": current_stage,
        "projected_margin_usd": f"{expected_margin:.2f}",
        "hold_reasons": hold_reasons,
        "dataplane_flags": dataplane_flags,
        "revision_evidence": str(revision_evidence or "").strip(),
        "tuple": cell_tuple,
        "signal": signal.to_dict(),
        "proposed_at": proposed_at,
    }

    if journal is not None:
        from greg import grading

        if signal.user_feedback:
            dataplane.ingest(
                journal,
                source=f"morphogenesis:{signal.signal_id}:user_feedback",
                content=signal.user_feedback,
                channel="morphogenesis_feedback",
            )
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
