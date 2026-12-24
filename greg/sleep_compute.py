"""Sleep-Time Compute daemon for UNIIMENTE / GREG (WO-0012).

Runs bounded, offline, zero-external-effect consolidation cycles while the
always-on host is idle (``LIVE=false`` enforced by construction):

1. Queries ``docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json`` for reusable lineages
   relevant to active goals or recent friction.
2. Digests pending/graded items, drift alerts, and effective autonomy stages
   from the real ``greg.journal`` (via ``greg.grading`` and ``greg.autonomy``).
3. Evaluates organ metabolic health across the 5 enterprise organs using
   ``capital.metabolism.evaluate_organ``.
4. Writes a structured, content-addressed consolidation report and optionally
   submits crisp dry-run improvement briefs onto the Founder Grading Desk.

Hard scope invariants:
- The 5 enterprise organs only (``DALEOBANKS``, ``WealthMachineIntelligence``,
  ``RAILSCOUT``, ``PumpStation``, ``RESEARCH-IN``).
- Never modifies ``constitution/*``, ``policy/consequence_gate.py``, or live state.
- Never performs network calls, real spend, or external publishing.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from capital.metabolism import MetabolicDecision, OrganMetrics, evaluate_organ
from greg.journal import Journal, sha256_json

ENTERPRISE_ORGANS: tuple[str, ...] = (
    "DALEOBANKS",
    "WealthMachineIntelligence",
    "RAILSCOUT",
    "PumpStation",
    "RESEARCH-IN",
)
SHARED_RD_ORGANS = frozenset({"RAILSCOUT", "RESEARCH-IN"})
DEFAULT_CATALOG_PATH = Path(__file__).resolve().parents[1] / "docs" / "alchemy" / "MECHANISM_ALCHEMY_CATALOG.json"

DEFAULT_DRY_RUN_METRICS: tuple[OrganMetrics, ...] = (
    OrganMetrics(
        organ_id="DALEOBANKS",
        settled_revenue_usd="0.00",
        burn_usd="12.00",
        budget_cap_usd="100.00",
        runway_months="10.0",
        payment_proven=False,
    ),
    OrganMetrics(
        organ_id="WealthMachineIntelligence",
        settled_revenue_usd="0.00",
        burn_usd="10.00",
        budget_cap_usd="100.00",
        runway_months="12.0",
        payment_proven=False,
    ),
    OrganMetrics(
        organ_id="RAILSCOUT",
        settled_revenue_usd="0.00",
        burn_usd="8.00",
        budget_cap_usd="60.00",
        runway_months="14.0",
        is_shared_rd_organ=True,
        payment_proven=False,
    ),
    OrganMetrics(
        organ_id="PumpStation",
        settled_revenue_usd="0.00",
        burn_usd="6.00",
        budget_cap_usd="50.00",
        runway_months="12.0",
        payment_proven=False,
    ),
    OrganMetrics(
        organ_id="RESEARCH-IN",
        settled_revenue_usd="0.00",
        burn_usd="9.00",
        budget_cap_usd="70.00",
        runway_months="14.0",
        is_shared_rd_organ=True,
        payment_proven=False,
    ),
)

_SLEEP_BRIEF_TUPLE: dict[str, str] = {
    "capability": "brief.engineering",
    "action_class": "internal_write",
    "target_pattern": "deliver:*",
    "budget_band": "$0",
}


@dataclass(frozen=True)
class SleepCycleResult:
    """Immutable evidence record produced by one Sleep-Time Compute cycle."""

    cycle_id: str
    ran_at: str
    live: bool
    alchemy_hits: list[dict[str, Any]]
    organ_decisions: list[dict[str, Any]]
    grading_summary: dict[str, Any]
    queued_briefs: list[dict[str, Any]]
    recommended_focus: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "cycle_id": self.cycle_id,
            "ran_at": self.ran_at,
            "live": self.live,
            "alchemy_hits": self.alchemy_hits,
            "organ_decisions": self.organ_decisions,
            "grading_summary": self.grading_summary,
            "queued_briefs": self.queued_briefs,
            "recommended_focus": self.recommended_focus,
        }


def search_alchemy_catalog(
    query: str,
    *,
    catalog_path: Path | None = None,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Return top matching Mechanism Alchemy entries without modifying the catalog."""
    path = catalog_path or DEFAULT_CATALOG_PATH
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return []
    tokens = [tok.lower() for tok in str(query or "").split() if tok.strip()]
    if not tokens:
        return [dict(e) for e in entries[: max(0, limit)] if isinstance(e, Mapping)]
    scored: list[tuple[int, dict[str, Any]]] = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        blob = json.dumps(entry, sort_keys=True).lower()
        score = sum(1 for tok in tokens if tok in blob)
        if score > 0:
            scored.append((score, dict(entry)))
    scored.sort(key=lambda pair: (-pair[0], str(pair[1].get("id", ""))))
    return [entry for _, entry in scored[: max(0, limit)]]


def _decision_to_dict(dec: MetabolicDecision) -> dict[str, Any]:
    return {
        "organ_id": dec.organ_id,
        "previous_state": dec.previous_state.value,
        "next_state": dec.state.value,
        "reason": dec.reason,
        "healthy": dec.state.value == "THRIVING",
        "deficit": dec.discretionary_spend_frozen,
        "external_spend_allowed": (not dec.external_spend_denied and not dec.discretionary_spend_frozen and dec.external_spend_ceiling_usd > 0),
        "external_spend_ceiling_usd": str(dec.external_spend_ceiling_usd),
        "archive_proposed": dec.recommend_archive_and_harvest,
        "budget_cap_usd": str(dec.spend_cap_usd),
    }


def run_sleep_cycle(
    *,
    journal: Journal | None = None,
    organ_metrics: Sequence[OrganMetrics] | None = None,
    query: str = "autonomy metabolism bridge stop",
    catalog_path: Path | None = None,
    queue_briefs: bool = True,
    max_briefs: int = 3,
    now: datetime | None = None,
    live: bool = False,
) -> SleepCycleResult:
    """Execute one bounded Sleep-Time Compute consolidation cycle (strictly ``LIVE=false``)."""
    if live:
        raise ValueError("Sleep-Time Compute refuses live=True; run consolidations in dry-run mode only")
    if max_briefs < 0:
        raise ValueError("max_briefs must be >= 0")

    ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    ran_at = ts.isoformat().replace("+00:00", "Z")
    metrics_list = list(organ_metrics) if organ_metrics is not None else list(DEFAULT_DRY_RUN_METRICS)

    for m in metrics_list:
        if m.organ_id not in ENTERPRISE_ORGANS:
            raise ValueError(
                f"organ_id {m.organ_id!r} is outside the 5 UNIIMENTE enterprise organs {ENTERPRISE_ORGANS}"
            )

    alchemy_hits = search_alchemy_catalog(query, catalog_path=catalog_path, limit=6)
    organ_decisions = [_decision_to_dict(evaluate_organ(m, evaluated_at=ran_at)) for m in metrics_list]

    grading_summary: dict[str, Any] = {
        "pending": 0,
        "graded": 0,
        "drift_alerts": 0,
        "quality_floor": None,
        "stages": [],
    }
    if journal is not None:
        from greg import grading

        snap = grading.desk_snapshot(journal)
        grading_summary = {
            **snap["summary"],
            "quality_floor": snap["quality_floor"],
            "stages": [
                {
                    "subject": g.get("subject"),
                    "stage": g.get("stage"),
                    "a_level": g.get("a_level"),
                    "status": g.get("status"),
                }
                for g in snap.get("graduations", [])
            ],
        }

    recommended_focus: list[str] = []
    if grading_summary["drift_alerts"] > 0:
        recommended_focus.append("Remediate active grading drift alerts with fresh held-out founder grades.")
    if grading_summary["pending"] > 0:
        recommended_focus.append(
            f"Clear {grading_summary['pending']} pending brief(s) on the Founder Grading Desk."
        )
    for dec in organ_decisions:
        if dec["archive_proposed"]:
            recommended_focus.append(
                f"Review proposed archival/mechanism harvest for {dec['organ_id']} ({dec['reason']})."
            )
        elif dec["next_state"] in ("CONSERVING", "HIBERNATING"):
            recommended_focus.append(
                f"Keep {dec['organ_id']} in {dec['next_state']} dry-run mode until settled revenue proves viability."
            )
    if alchemy_hits:
        recommended_focus.append(
            f"Reuse {len(alchemy_hits)} indexed Alchemy lineage(s) (lead: {alchemy_hits[0].get('id')}) before new builds."
        )

    cycle_digest = sha256_json({
        "ran_at": ran_at,
        "query": query,
        "organs": organ_decisions,
        "grading": grading_summary,
        "alchemy_ids": [h.get("id") for h in alchemy_hits],
    })[7:23]
    cycle_id = f"sleep-{cycle_digest}"

    queued_briefs: list[dict[str, Any]] = []
    if journal is not None and queue_briefs and max_briefs > 0:
        from greg import grading

        for idx, note in enumerate(recommended_focus[:max_briefs]):
            item = grading.submit_item(
                journal,
                organ="RESEARCH-IN",
                tuple_=_SLEEP_BRIEF_TUPLE,
                summary=f"[Sleep-Time Compute {cycle_id}] {note}"[:240],
                artifact_sha256=sha256_json({"cycle_id": cycle_id, "idx": idx, "note": note}),
                producer_actor="sleep-compute-daemon",
                held_out=(idx == 0),
                now=ts,
                dry_run=True,
            )
            queued_briefs.append(item)

    result = SleepCycleResult(
        cycle_id=cycle_id,
        ran_at=ran_at,
        live=False,
        alchemy_hits=alchemy_hits,
        organ_decisions=organ_decisions,
        grading_summary=grading_summary,
        queued_briefs=queued_briefs,
        recommended_focus=recommended_focus,
    )
    if journal is not None:
        journal.record("sleep_compute.completed", result.to_dict(), key=cycle_id)
    return result
