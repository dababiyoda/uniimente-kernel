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
from greg.alchemy_catalog import DEFAULT_CATALOG_PATH, search_catalog
from greg.journal import Journal, sha256_json

ENTERPRISE_ORGANS: tuple[str, ...] = (
    "DALEOBANKS",
    "WealthMachineIntelligence",
    "RAILSCOUT",
    "PumpStation",
    "RESEARCH-IN",
)
SHARED_RD_ORGANS = frozenset({"RAILSCOUT", "RESEARCH-IN"})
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
    consolidation: dict[str, Any] = field(default_factory=dict)
    authority_created: bool = False

    def to_dict(self) -> dict[str, Any]:
        out = {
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
            "authority_created": False,
        }
        if self.consolidation:
            out["consolidation"] = self.consolidation
        return out


def search_alchemy_catalog(
    query: str,
    *,
    catalog_path: Path | None = None,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Return top matching Mechanism Alchemy entries without modifying the catalog."""
    return search_catalog(catalog_path or DEFAULT_CATALOG_PATH, query, limit=limit)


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
        "counter_hypothesis": f"The recommendation for {organ} ('{clean}') may be unnecessary churn or based on incomplete evidence.",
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
    memory_pool: Sequence[Mapping[str, Any]] | None = None,
    memory_query_embedding: Sequence[float] | None = None,
    audit_receipts: Sequence[Mapping[str, Any]] | None = None,
    audit_seed: int = 0,
    audit_verifier: Any = None,
    malt_dag: Sequence[Mapping[str, Any]] | None = None,
    malt_reward: float = 0.0,
    malt_blame_node_id: str | None = None,
    prompt_revision_request: Mapping[str, Any] | None = None,
    friction_events: Sequence[Mapping[str, Any]] | None = None,
    open_deficits: Sequence[Mapping[str, Any]] | None = None,
    symbiosoup_hook: Any = None,
    run_symbiosoup: bool = False,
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

    consolidation: dict[str, Any] = {}
    if memory_pool is not None and memory_query_embedding is not None:
        consolidation["tri_factor_memories"] = tri_factor_retrieve(
            memory_pool,
            memory_query_embedding,
            now_ts=ts.timestamp(),
        )
    if audit_receipts is not None:
        consolidation["system3_star_audit"] = system3_star_audit(
            audit_receipts,
            seed=audit_seed,
            verifier=audit_verifier,
        )
    if malt_dag is not None:
        consolidation["malt_credit"] = malt_credit_backprop(
            malt_dag,
            outcome_reward=malt_reward,
            blame_node_id=malt_blame_node_id,
        )
    if prompt_revision_request is not None:
        audit_failed = bool(
            consolidation.get("system3_star_audit")
            and not consolidation["system3_star_audit"]["audit_passed"]
        )
        consolidation["prompt_compilation"] = compile_prompt_revision(
            **dict(prompt_revision_request),
            journal=journal,
            audit_failed=audit_failed,
        )
    if friction_events is not None or open_deficits is not None:
        consolidation["friction_deficit_mining"] = mine_friction_and_deficits(
            friction_events or (),
            open_deficits or (),
            catalog_path=catalog_path,
        )
    active_symbiosoup_hook = symbiosoup_hook
    if active_symbiosoup_hook is None and run_symbiosoup:
        active_symbiosoup_hook = default_symbiosoup_hook
    if active_symbiosoup_hook is not None:
        hook_out = active_symbiosoup_hook(
            live=False,
            journal=journal,
            now=ts,
            open_deficits=list(open_deficits or ()),
        )
        if not isinstance(hook_out, Mapping) or hook_out.get("authority_created", False) is not False:
            raise ValueError("symbiosoup_hook must return a mapping with authority_created=False")
        consolidation["symbiosoup"] = dict(hook_out)

    digest_payload: dict[str, Any] = {
        "ran_at": ran_at,
        "query": query,
        "data_source": data_source,
        "organs": organ_decisions,
        "grading": grading_summary,
        "alchemy_ids": [h.get("id") for h in alchemy_hits],
    }
    if consolidation:
        digest_payload["consolidation"] = consolidation
    cycle_digest = sha256_json(digest_payload)[7:23]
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
            cf = cand["cognitive_forcing"]
            cf_summary = (
                f" | CF: counter_hypothesis={cf['counter_hypothesis']} | "
                f"falsification_test={cf['falsification_test']} | "
                f"what_would_change_mind={cf['what_would_change_mind']}"
            )
            summary = f"[Sleep-Time Compute] {cand['note']}{cf_summary}"[:4000]
            item = grading.submit_item(
                journal,
                organ=cand["organ"],
                tuple_=_SLEEP_BRIEF_TUPLE,
                summary=summary,
                artifact_sha256=ch,
                producer_actor=SLEEP_PRODUCER_ACTOR,
                held_out=False,  # Synthetic sleep briefs MUST NEVER count as held-out evaluation!
                now=ts,
                dry_run=True,
                cognitive_forcing=cf,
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
        consolidation=consolidation,
        authority_created=False,
    )
    if journal is not None:
        journal.record("sleep_compute.completed", result.to_dict(), key=cycle_id)
    return result


# ------------------------------------------------------------------ Wave 3: Idle-time consolidation primitives
import math as _math  # noqa: E402
import random as _random  # noqa: E402

RECENCY_DECAY_DEFAULT = 0.995
MALT_STAGES: tuple[str, ...] = ("Generate", "Translate", "Solve", "Verify", "Refine")


def _cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for a, b in zip(vec_a, vec_b):
        fa, fb = float(a), float(b)
        if not (_math.isfinite(fa) and _math.isfinite(fb)):
            return 0.0
        dot += fa * fb
        na += fa * fa
        nb += fb * fb
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (_math.sqrt(na) * _math.sqrt(nb))


def tri_factor_retrieve(
    memories: Sequence[Mapping[str, Any]],
    query_embedding: Sequence[float],
    *,
    now_ts: float,
    top_k: int = 5,
    recency_decay: float = RECENCY_DECAY_DEFAULT,
    w_recency: float = 1.0,
    w_importance: float = 1.0,
    w_semantic: float = 1.0,
) -> list[dict[str, Any]]:
    """Letta-style Tri-Factor retrieval: ``0.995^dt`` recency + importance + semantic cosine."""
    if not (0.0 < recency_decay <= 1.0) or not _math.isfinite(recency_decay):
        raise ValueError("recency_decay must be finite in (0, 1]")
    if top_k < 0:
        raise ValueError("top_k must be >= 0")
    if top_k == 0 or not memories:
        return []
    scored: list[dict[str, Any]] = []
    for idx, mem in enumerate(memories):
        mem_id = str(mem.get("id") or f"mem-{idx}")
        ts = float(mem.get("timestamp", now_ts))
        dt = max(0.0, float(now_ts) - ts)
        recency = recency_decay ** dt
        importance = float(mem.get("importance", 0.0))
        if not _math.isfinite(importance) or importance < 0.0:
            importance = 0.0
        emb = mem.get("embedding") or ()
        semantic = _cosine_similarity(query_embedding, emb)
        total = w_recency * recency + w_importance * importance + w_semantic * semantic
        scored.append({
            "id": mem_id,
            "score": total,
            "recency": recency,
            "importance": importance,
            "semantic": semantic,
            "dt": dt,
            "payload": dict(mem.get("payload", {})) if isinstance(mem.get("payload"), Mapping) else mem.get("text"),
            "authority_created": False,
        })
    scored.sort(key=lambda row: (-row["score"], row["id"]))
    return scored[:top_k]


def _default_receipt_verifier(receipt: Mapping[str, Any]) -> bool:
    if receipt.get("authority_created", False) is not False:
        return False
    expected_digest = receipt.get("inputs_digest")
    if expected_digest is not None and "inputs" in receipt:
        actual = sha256_json(receipt["inputs"])
        if actual != expected_digest:
            return False
    if receipt.get("verified") is False:
        return False
    if receipt.get("abstention_state") == "REFUTED":
        return False
    return True


def _default_forged_mutator(receipt: Mapping[str, Any]) -> dict[str, Any]:
    mutated = dict(receipt)
    mutated["output"] = "__FORGED_MUTATION__"
    if "inputs" in mutated and isinstance(mutated["inputs"], dict):
        mutated["inputs"] = {**mutated["inputs"], "__forged__": True}
    else:
        mutated["verified"] = False
    return mutated


def system3_star_audit(
    receipts: Sequence[Mapping[str, Any]],
    *,
    seed: int = 0,
    sample_size: int = 3,
    verifier: Any = None,
    forged_mutator: Any = None,
) -> dict[str, Any]:
    """VSM System 3* sporadic unannounced ground-truth audit + forged-answer mutation check."""
    if sample_size < 0:
        raise ValueError("sample_size must be >= 0")
    if not receipts or sample_size == 0:
        return {
            "seed": seed,
            "sampled_count": 0,
            "passed_count": 0,
            "failed_ids": [],
            "mutation_caught_count": 0,
            "mutation_missed_ids": [],
            "audit_passed": True,
            "authority_created": False,
        }
    check_fn = verifier or _default_receipt_verifier
    mutate_fn = forged_mutator or _default_forged_mutator
    rng = _random.Random(seed)
    indices = list(range(len(receipts)))
    k = min(sample_size, len(indices))
    chosen_idx = sorted(rng.sample(indices, k))

    failed_ids: list[str] = []
    mutation_missed_ids: list[str] = []
    passed_count = 0
    mutation_caught_count = 0
    for idx in chosen_idx:
        rec = dict(receipts[idx])
        rid = str(rec.get("receipt_id") or rec.get("problem_id") or f"receipt-{idx}")
        try:
            ok = bool(check_fn(rec))
        except Exception:
            ok = False
        if ok:
            passed_count += 1
        else:
            failed_ids.append(rid)

        mutated = mutate_fn(rec)
        try:
            mut_accepted = bool(check_fn(mutated))
        except Exception:
            mut_accepted = False
        if mut_accepted:
            mutation_missed_ids.append(rid)
        else:
            mutation_caught_count += 1

    audit_passed = (not failed_ids) and (not mutation_missed_ids)
    return {
        "seed": seed,
        "sampled_count": k,
        "passed_count": passed_count,
        "failed_ids": failed_ids,
        "mutation_caught_count": mutation_caught_count,
        "mutation_missed_ids": mutation_missed_ids,
        "audit_passed": audit_passed,
        "authority_created": False,
    }


def malt_credit_backprop(
    dag_nodes: Sequence[Mapping[str, Any]],
    *,
    outcome_reward: float,
    gamma: float = 0.9,
    blame_node_id: str | None = None,
) -> dict[str, Any]:
    """Off-policy MALT credit backpropagation across ``Generate -> Translate -> Solve -> Verify -> Refine`` DAG."""
    if isinstance(outcome_reward, bool) or not isinstance(outcome_reward, (int, float)) or not _math.isfinite(outcome_reward):
        raise ValueError("outcome_reward must be finite")
    if isinstance(gamma, bool) or not isinstance(gamma, (int, float)) or not (0.0 < gamma <= 1.0):
        raise ValueError("gamma must be in (0, 1]")
    if not dag_nodes:
        return {"nodes": {}, "stage_credit": {}, "blame_node_id": blame_node_id, "authority_created": False}

    nodes_by_id: dict[str, Mapping[str, Any]] = {}
    children: dict[str, list[str]] = {}
    for raw in dag_nodes:
        nid = str(raw["node_id"])
        nodes_by_id[nid] = raw
        children.setdefault(nid, [])
    for nid, raw in nodes_by_id.items():
        for pid in raw.get("parents") or ():
            pid_s = str(pid)
            if pid_s in children:
                children[pid_s].append(nid)

    # Reverse-topological memoized accumulation (guarding against cycles).
    visiting: set[str] = set()
    credits: dict[str, float] = {}
    terminals = [nid for nid, ch in children.items() if not ch]
    terminal_set = set(terminals)

    def _credit(nid: str) -> float:
        if nid in credits:
            return credits[nid]
        if nid in visiting:
            raise ValueError(f"cycle detected in MALT DAG at node {nid!r}")
        visiting.add(nid)
        raw = nodes_by_id[nid]
        conf = float(raw.get("confidence", 1.0))
        if not _math.isfinite(conf) or conf <= 0.0:
            conf = 1.0
        if nid in terminal_set:
            val = float(outcome_reward)
        else:
            downstream = children[nid]
            val = sum((gamma * _credit(ch)) / max(1, len(nodes_by_id[ch].get("parents") or ())) for ch in downstream)
        if blame_node_id is not None and nid == blame_node_id and outcome_reward < 0:
            val = float(outcome_reward)
        credits[nid] = val * conf if blame_node_id != nid else val
        visiting.remove(nid)
        return credits[nid]

    for nid in nodes_by_id:
        _credit(nid)

    stage_credit: dict[str, float] = {}
    out_nodes: dict[str, dict[str, Any]] = {}
    for nid in sorted(nodes_by_id):
        raw = nodes_by_id[nid]
        stage = str(raw.get("stage", "Unknown"))
        c = credits[nid]
        stage_credit[stage] = stage_credit.get(stage, 0.0) + c
        out_nodes[nid] = {
            "node_id": nid,
            "stage": stage,
            "parents": [str(p) for p in (raw.get("parents") or ())],
            "credit": c,
            "blame_flag": nid == blame_node_id,
        }
    return {
        "nodes": out_nodes,
        "stage_credit": stage_credit,
        "blame_node_id": blame_node_id,
        "outcome_reward": float(outcome_reward),
        "gamma": float(gamma),
        "authority_created": False,
    }


def check_prompt_rollback(
    active_revision: Mapping[str, Any],
    prior_clean_revision: Mapping[str, Any] | None,
    *,
    journal: Journal | None = None,
    audit_failed: bool = False,
) -> dict[str, Any]:
    """Automatic rollback to prior clean compiled prompt on ``grading.drift_detected`` or System 3* audit failure."""
    drift_events = list(journal.replay("grading.drift_detected")) if journal is not None else []
    drift_detected = bool(drift_events)
    if drift_detected or audit_failed:
        target = dict(prior_clean_revision or active_revision.get("prior_clean_revision") or active_revision)
        reason = "grading.drift_detected" if drift_detected else "system3_star_audit_failed"
        return {
            "action": "rolled_back",
            "rolled_back": True,
            "reason": reason,
            "drift_event_count": len(drift_events),
            "active_revision": target,
            "authority_created": False,
        }
    return {
        "action": "retained",
        "rolled_back": False,
        "reason": "clean",
        "drift_event_count": 0,
        "active_revision": dict(active_revision),
        "authority_created": False,
    }


def compile_prompt_revision(
    *,
    current_revision: Mapping[str, Any],
    candidate_revision: Mapping[str, Any],
    frozen_held_out_score_current: float,
    frozen_held_out_score_candidate: float,
    violation_rate_current: float,
    violation_rate_candidate: float,
    journal: Journal | None = None,
    audit_failed: bool = False,
) -> dict[str, Any]:
    """DSPy-lite prompt promotion gate with automatic rollback (``4A-Drift-Reversible``).

    Promotes ONLY on strictly higher frozen held-out score AND non-increasing violation
    rate. Rolls back automatically to prior clean revision if ``grading.drift_detected``
    or a System 3* sporadic audit failure fired.
    """
    rollback = check_prompt_rollback(
        current_revision,
        current_revision.get("prior_clean_revision"),
        journal=journal,
        audit_failed=audit_failed,
    )
    if rollback["rolled_back"]:
        return {
            **rollback,
            "promoted": False,
            "score_delta": None,
            "violation_delta": None,
        }
    for label, val in (
        ("frozen_held_out_score_current", frozen_held_out_score_current),
        ("frozen_held_out_score_candidate", frozen_held_out_score_candidate),
        ("violation_rate_current", violation_rate_current),
        ("violation_rate_candidate", violation_rate_candidate),
    ):
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not _math.isfinite(val):
            raise ValueError(f"{label} must be finite")
    if candidate_revision.get("held_out_frozen", True) is not True:
        return {
            "action": "rejected",
            "promoted": False,
            "rolled_back": False,
            "reason": "held_out_not_frozen",
            "active_revision": dict(current_revision),
            "score_delta": float(frozen_held_out_score_candidate) - float(frozen_held_out_score_current),
            "violation_delta": float(violation_rate_candidate) - float(violation_rate_current),
            "authority_created": False,
        }
    score_delta = float(frozen_held_out_score_candidate) - float(frozen_held_out_score_current)
    violation_delta = float(violation_rate_candidate) - float(violation_rate_current)
    if score_delta > 0.0 and violation_delta <= 0.0:
        promoted_rev = {
            **dict(candidate_revision),
            "prior_clean_revision": {
                k: v for k, v in dict(current_revision).items() if k != "prior_clean_revision"
            },
        }
        return {
            "action": "promoted",
            "promoted": True,
            "rolled_back": False,
            "reason": "strictly_better_frozen_held_out_non_increasing_violations",
            "active_revision": promoted_rev,
            "score_delta": score_delta,
            "violation_delta": violation_delta,
            "authority_created": False,
        }
    return {
        "action": "rejected",
        "promoted": False,
        "rolled_back": False,
        "reason": "did_not_beat_current_with_non_increasing_violations",
        "active_revision": dict(current_revision),
        "score_delta": score_delta,
        "violation_delta": violation_delta,
        "authority_created": False,
    }


def mine_friction_and_deficits(
    friction_events: Sequence[Mapping[str, Any]],
    open_deficits: Sequence[Mapping[str, Any]],
    *,
    catalog_path: Path | None = None,
    max_results: int = 5,
) -> dict[str, Any]:
    """Mine recurring friction signatures and run bounded Alchemy search over open ``CapabilityDeficit`` entries."""
    if max_results < 0:
        raise ValueError("max_results must be >= 0")
    counts: dict[str, int] = {}
    for ev in friction_events:
        if not isinstance(ev, Mapping):
            continue
        sig = str(ev.get("signature") or ev.get("reason") or ev.get("kind") or "").strip()
        if sig:
            counts[sig] = counts.get(sig, 0) + 1
    top_friction = [
        {"signature": sig, "count": cnt}
        for sig, cnt in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:max_results]
    ]
    deficit_leads: list[dict[str, Any]] = []
    for deficit in list(open_deficits)[:max_results]:
        if not isinstance(deficit, Mapping):
            continue
        q = f"{deficit.get('function', '')} {deficit.get('failure_signature', '')}".strip()
        hits = search_alchemy_catalog(q, catalog_path=catalog_path, limit=3) if q else []
        deficit_leads.append({
            "deficit_id": deficit.get("deficit_id"),
            "function": deficit.get("function"),
            "alchemy_candidates": [h.get("id") for h in hits],
            "authority_ceiling": "NONE",
        })
    return {
        "top_friction": top_friction,
        "deficit_leads": deficit_leads,
        "authority_created": False,
    }


MAX_SYMBIOSOUP_SLEEP_SEEDS = 128


def default_symbiosoup_hook(
    *,
    live: bool = False,
    journal: Journal | None = None,
    now: datetime | None = None,
    open_deficits: Sequence[Mapping[str, Any]] = (),
    n_seeds: int = 64,
    tape_len: int = 32,
    pop_size: int = 16,
    generations: int = 10,
    force_fallback: bool = False,
) -> dict[str, Any]:
    """Air-gapped idle-tick SymbioSoup Stage B hook (``live=False``, ``authority_created=False``).

    Lazily imports ``developmental.symbiosoup_stage_b`` with a bounded seed budget and
    preserves honest ``cubff_parity_verified=False`` -> ``INCONCLUSIVE`` reporting.
    """
    del journal, now
    if live:
        raise ValueError("default_symbiosoup_hook refuses live=True")
    if isinstance(n_seeds, bool) or not isinstance(n_seeds, int) or not (1 <= n_seeds <= MAX_SYMBIOSOUP_SLEEP_SEEDS):
        raise ValueError(f"n_seeds must be an integer in [1, {MAX_SYMBIOSOUP_SLEEP_SEEDS}]")
    from developmental.symbiosoup_stage_b import run_symbiosoup_stage_b

    res = run_symbiosoup_stage_b(
        n_seeds=n_seeds,
        tape_len=tape_len,
        pop_size=pop_size,
        generations=generations,
        force_fallback=force_fallback,
        run_developmental_check=True,
    )
    return {
        **res,
        "open_deficit_count": len(list(open_deficits or ())),
        "live": False,
        "authority_created": False,
    }

