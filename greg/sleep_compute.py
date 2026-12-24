"""Sleep-Time Compute daemon for UNIIMENTE / GREG (WO-0012).

Runs bounded, offline, zero-external-effect consolidation cycles while the
always-on host is idle (``LIVE=false`` enforced by construction):

1. Queries ``docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json`` for reusable lineages
   relevant to active goals or recent friction.
2. Digests pending/graded items, drift alerts, and effective autonomy stages
   from the real ``greg.journal`` (via ``greg.grading`` and ``greg.autonomy``).
3. Evaluates organ metabolic health across the 5 enterprise organs using
   ``capital.metabolism.evaluate_organ``, clearly tagging synthetic seed figures
   as ``DRY_RUN_SYNTHETIC_SEED`` (``is_sample=True``) and NEVER auto-queueing
   synthetic financial figures as live founder briefs.
4. Deduplicates candidate briefs by content hash across pending AND reviewed
   journal items, caps total unreviewed sleep briefs at ``MAX_PENDING_SLEEP_BRIEFS``
   (5), keeps ``held_out=False`` on all synthetic sleep briefs, and attaches
   Cognitive Forcing Function prompts (``counter_hypothesis``,
   ``falsification_test``, ``what_would_change_mind``).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import re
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
MAX_PENDING_SLEEP_BRIEFS = 5
SLEEP_PRODUCER_ACTOR = "sleep-compute-daemon"
SYNTHETIC_DATA_SOURCE = "DRY_RUN_SYNTHETIC_SEED"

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
_CYCLE_TAG_RE = re.compile(r"^\[Sleep-Time Compute[^\]]*\]\s*")
_PENDING_COUNT_RE = re.compile(r"\b\d+\s+pending brief\(s\)")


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
    data_source: str = SYNTHETIC_DATA_SOURCE
    is_sample: bool = True
    candidate_briefs: list[dict[str, Any]] = field(default_factory=list)
    skipped_duplicates: int = 0
    capped_pending: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "cycle_id": self.cycle_id,
            "ran_at": self.ran_at,
            "live": self.live,
            "data_source": self.data_source,
            "is_sample": self.is_sample,
            "alchemy_hits": self.alchemy_hits,
            "organ_decisions": self.organ_decisions,
            "grading_summary": self.grading_summary,
            "queued_briefs": self.queued_briefs,
            "candidate_briefs": self.candidate_briefs,
            "recommended_focus": self.recommended_focus,
            "skipped_duplicates": self.skipped_duplicates,
            "capped_pending": self.capped_pending,
            "max_pending_sleep_briefs": MAX_PENDING_SLEEP_BRIEFS,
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


def _decision_to_dict(dec: MetabolicDecision, *, is_sample: bool = False) -> dict[str, Any]:
    return {
        "organ_id": dec.organ_id,
        "previous_state": dec.previous_state.value,
        "next_state": dec.state.value,
        "reason": dec.reason,
        "healthy": dec.state.value == "THRIVING",
        "deficit": dec.discretionary_spend_frozen,
        "external_spend_allowed": (
            not dec.external_spend_denied
            and not dec.discretionary_spend_frozen
            and dec.external_spend_ceiling_usd > 0
        ),
        "external_spend_ceiling_usd": str(dec.external_spend_ceiling_usd),
        "archive_proposed": dec.recommend_archive_and_harvest,
        "budget_cap_usd": str(dec.spend_cap_usd),
        "is_sample": is_sample,
        "data_source": SYNTHETIC_DATA_SOURCE if is_sample else "CALLER_SUPPLIED_METRICS",
    }


def _normalize_brief_content(note: str) -> str:
    stripped = _CYCLE_TAG_RE.sub("", str(note or "")).strip()
    stripped = _PENDING_COUNT_RE.sub("N pending brief(s)", stripped)
    return " ".join(stripped.split())


def brief_content_hash(organ: str, note: str) -> str:
    """Stable content hash independent of cycle_id, timestamps, or fluctuating queue counts."""
    return sha256_json({
        "organ": organ,
        "content": _normalize_brief_content(note),
    })


def _cognitive_forcing_for(note: str, organ: str) -> dict[str, str]:
    clean = _normalize_brief_content(note)
    return {
        "counter_hypothesis": f"The recommendation for {organ} ('{clean[:100]}') may be unnecessary churn or based on incomplete evidence.",
        "falsification_test": f"Compare current {organ} journal/metrics baseline against one dry-run replay before promoting any change.",
        "what_would_change_mind": f"Signed held-out evidence showing zero defect reduction or regression against quality_floor for {organ}.",
    }


def _existing_sleep_state(journal: Journal) -> tuple[set[str], int]:
    """Return (all_seen_content_hashes_pending_or_reviewed, unreviewed_sleep_brief_count)."""
    graded_ids = {e.payload.get("item_id") for e in journal.replay("grading.graded")}
    seen_hashes: set[str] = set()
    pending_sleep = 0
    for e in journal.replay("grading.item"):
        p = e.payload
        if p.get("producer_actor") != SLEEP_PRODUCER_ACTOR:
            continue
        summary = str(p.get("summary") or "")
        organ = str(p.get("organ") or "RESEARCH-IN")
        core = summary.split(" | CF:", 1)[0]
        seen_hashes.add(brief_content_hash(organ, core))
        art = p.get("artifact_sha256")
        if isinstance(art, str) and art:
            seen_hashes.add(art)
        if e.payload.get("item_id") not in graded_ids:
            pending_sleep += 1
    for e in journal.replay("sleep_compute.completed"):
        for b in e.payload.get("queued_briefs") or []:
            ch = b.get("content_hash")
            if isinstance(ch, str) and ch:
                seen_hashes.add(ch)
    return seen_hashes, pending_sleep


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
    is_sample = organ_metrics is None
    data_source = SYNTHETIC_DATA_SOURCE if is_sample else "CALLER_SUPPLIED_METRICS"
    metrics_list = list(organ_metrics) if organ_metrics is not None else list(DEFAULT_DRY_RUN_METRICS)

    for m in metrics_list:
        if m.organ_id not in ENTERPRISE_ORGANS:
            raise ValueError(
                f"organ_id {m.organ_id!r} is outside the 5 UNIIMENTE enterprise organs {ENTERPRISE_ORGANS}"
            )

    alchemy_hits = search_alchemy_catalog(query, catalog_path=catalog_path, limit=6)
    organ_decisions = [_decision_to_dict(evaluate_organ(m, evaluated_at=ran_at), is_sample=is_sample) for m in metrics_list]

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
    # Queueable non-synthetic operational briefs only (NEVER auto-queue synthetic financials!).
    brief_notes: list[tuple[str, str]] = []
    if grading_summary["drift_alerts"] > 0:
        msg = "Remediate active grading drift alerts with fresh held-out founder grades."
        recommended_focus.append(msg)
        brief_notes.append(("RESEARCH-IN", msg))
    if grading_summary["pending"] > 0:
        msg = f"Clear {grading_summary['pending']} pending brief(s) on the Founder Grading Desk."
        recommended_focus.append(msg)
        brief_notes.append(("RESEARCH-IN", msg))
    for dec in organ_decisions:
        if is_sample:
            if dec["archive_proposed"]:
                recommended_focus.append(
                    f"[SYNTHETIC SAMPLE] Review hypothetical archival/harvest for {dec['organ_id']} ({dec['reason']})."
                )
            elif dec["next_state"] in ("CONSERVING", "HIBERNATING"):
                recommended_focus.append(
                    f"[SYNTHETIC SAMPLE] {dec['organ_id']} modeled in {dec['next_state']} dry-run posture (not live revenue)."
                )
            continue
        if dec["archive_proposed"]:
            msg = f"Review proposed archival/mechanism harvest for {dec['organ_id']} ({dec['reason']})."
            recommended_focus.append(msg)
            brief_notes.append((dec["organ_id"], msg))
        elif dec["next_state"] in ("CONSERVING", "HIBERNATING"):
            msg = f"Keep {dec['organ_id']} in {dec['next_state']} dry-run mode until settled revenue proves viability."
            recommended_focus.append(msg)
            brief_notes.append((dec["organ_id"], msg))
    if alchemy_hits:
        msg = f"Reuse {len(alchemy_hits)} indexed Alchemy lineage(s) (lead: {alchemy_hits[0].get('id')}) before new builds."
        recommended_focus.append(msg)
        brief_notes.append(("RESEARCH-IN", msg))
    if not brief_notes:
        fallback_msg = "Verify dry-run ledger hash chain and governance integrity tripwire remain green."
        brief_notes.append(("RESEARCH-IN", fallback_msg))

    candidate_briefs: list[dict[str, Any]] = []
    seen_local: set[str] = set()
    for organ, note in brief_notes[: max(max_briefs, 1)]:
        ch = brief_content_hash(organ, note)
        if ch in seen_local:
            continue
        seen_local.add(ch)
        forcing = _cognitive_forcing_for(note, organ)
        candidate_briefs.append({
            "organ": organ,
            "note": _normalize_brief_content(note),
            "content_hash": ch,
            "held_out": False,
            "is_synthetic_financial": False,
            "cognitive_forcing": forcing,
            **forcing,
        })

    cycle_digest = sha256_json({
        "ran_at": ran_at,
        "query": query,
        "data_source": data_source,
        "organs": organ_decisions,
        "grading": grading_summary,
        "alchemy_ids": [h.get("id") for h in alchemy_hits],
    })[7:23]
    cycle_id = f"sleep-{cycle_digest}"

    queued_briefs: list[dict[str, Any]] = []
    skipped_duplicates = 0
    capped_pending = False
    if journal is not None and queue_briefs and max_briefs > 0:
        from greg import grading

        seen_hashes, pending_sleep_count = _existing_sleep_state(journal)
        for cand in candidate_briefs[:max_briefs]:
            ch = cand["content_hash"]
            if ch in seen_hashes:
                skipped_duplicates += 1
                continue
            if pending_sleep_count >= MAX_PENDING_SLEEP_BRIEFS:
                capped_pending = True
                break
            cf_summary = f" | CF: {cand['counter_hypothesis'][:60]}"
            summary = f"[Sleep-Time Compute] {cand['note']}"[: 240 - len(cf_summary)] + cf_summary
            item = grading.submit_item(
                journal,
                organ=cand["organ"],
                tuple_=_SLEEP_BRIEF_TUPLE,
                summary=summary[:240],
                artifact_sha256=ch,
                producer_actor=SLEEP_PRODUCER_ACTOR,
                held_out=False,  # Synthetic sleep briefs MUST NEVER count as held-out evaluation!
                now=ts,
                dry_run=True,
            )
            enriched = {
                **item,
                "content_hash": ch,
                "held_out": False,
                "cognitive_forcing": cand["cognitive_forcing"],
                "counter_hypothesis": cand["counter_hypothesis"],
                "falsification_test": cand["falsification_test"],
                "what_would_change_mind": cand["what_would_change_mind"],
            }
            queued_briefs.append(enriched)
            seen_hashes.add(ch)
            pending_sleep_count += 1

    result = SleepCycleResult(
        cycle_id=cycle_id,
        ran_at=ran_at,
        live=False,
        alchemy_hits=alchemy_hits,
        organ_decisions=organ_decisions,
        grading_summary=grading_summary,
        queued_briefs=queued_briefs,
        recommended_focus=recommended_focus,
        data_source=data_source,
        is_sample=is_sample,
        candidate_briefs=candidate_briefs,
        skipped_duplicates=skipped_duplicates,
        capped_pending=capped_pending,
    )
    if journal is not None:
        journal.record("sleep_compute.completed", result.to_dict(), key=cycle_id)
    return result
