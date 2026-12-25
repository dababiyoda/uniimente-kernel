"""Air-gapped 5-Layer Mind Frontier & SymbioSoup Stage A verifier (WS3.3 / WO-0013).

Strictly pure-Python stdlib at import time with optional lazy read-only imports of
``greg.alchemy_catalog``, ``greg.recombine``, and ``developmental.cdpe``. Contains
ZERO imports of ``subprocess``, ``urllib``, ``socket``, ``policy``, ``authority``,
``constitution``, ``identity``, ``greg.body``, ``greg.founder``, or ``greg.app``.

Every function in this module is non-authorizing:
- Partitioned peer-model updates run strictly offline (``live=False``) and refuse
  cross-partition contamination.
- Cognitive Forcing Functions validate required falsification prompts without
  mutating input brief dicts.
- Combinatorial transfer lookup pairs Mechanism Alchemy metadata with
  ``greg.recombine.library(query)`` with ``authority_created=False``.
- ``verify_symbiosoup_stage_a`` checks developmental inertness and held-out-only
  nomination invariants, honestly tagging results ``INCONCLUSIVE`` when fewer than
  50 seeds or unverified real CuBFF parity apply.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence

_PROB_TOLERANCE = 1e-9
_MIN_SYMBIOSOUP_SEEDS = 50
_ACTIVE_INFERENCE_BASELINE_NOTE = (
    "Honest baseline (greg/cognition/genomes/active_inference.py): meta_active_inference "
    "lost to bayes_lookahead2 0-8 (2 ties) on dev because the epistemic term double-counts "
    "information (status_if_heldout_matched: SUPERSEDED). No superiority claimed without "
    "held-out proof."
)
_SYMBIOSOUP_EVIDENCE_NOTE = (
    "Live GitHub PR status as of 2026-12-24: "
    "#574 (greg/gravity.py, NOT greg/goal_gravity.py) exercises 11/17 unused Mind items "
    "with one-false-input falsification; "
    "#354 (tests/experiments/symbiotape/) is a Rust BFF pair port matching CuBFF f212e849 "
    "on 10M pairs/variant (no population/ecology); "
    "#355 (developmental/bff.py) matches CuBFF f212e849 on 12/12 checkpoints but ran only "
    "8 seeds using lzma rather than Brotli; "
    "#389 (developmental/symbiosoup/) ran 17 seeds (6/17 hit >=1.0 entropy, 2 transient) "
    "and matches spec.py rather than a compiled real CuBFF binary."
)
_REQUIRED_FORCING_FIELDS: tuple[str, ...] = (
    "counter_hypothesis",
    "falsification_test",
    "what_would_change_mind",
)


def _canonical_digest(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _validate_probability_vector(values: Sequence[float], *, label: str) -> tuple[float, ...]:
    if not values:
        raise ValueError(f"{label} must be non-empty")
    out: list[float] = []
    for idx, raw in enumerate(values):
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ValueError(f"{label}[{idx}] must be a real number")
        val = float(raw)
        if not math.isfinite(val) or val < 0.0:
            raise ValueError(f"{label}[{idx}] must be finite and non-negative, got {raw!r}")
        out.append(val)
    total = sum(out)
    if abs(total - 1.0) > _PROB_TOLERANCE:
        raise ValueError(f"{label} probabilities must sum to 1.0 (+/- {_PROB_TOLERANCE}), got {total!r}")
    return tuple(out)


def _require_non_empty_str(value: Any, *, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value.strip()


@dataclass(frozen=True)
class PeerModelState:
    """Partition-scoped epistemic belief state over discrete peer hypotheses."""

    peer_id: str
    partition: str
    belief_weights: tuple[float, ...]
    hypotheses: tuple[str, ...]
    observations_seen: int
    updated_at: str
    source_digest: str


def update_peer_model(
    state: PeerModelState,
    *,
    likelihood: Sequence[Sequence[float]],
    outcome_index: int,
    partition: str,
    observed_at: str,
) -> PeerModelState:
    """Perform a single Bayesian belief update strictly within ``state.partition``."""
    target_partition = _require_non_empty_str(partition, field_name="partition")
    state_partition = _require_non_empty_str(state.partition, field_name="state.partition")
    if target_partition != state_partition:
        raise ValueError(
            f"cross-partition contamination refused: peer {state.peer_id!r} belongs to "
            f"{state_partition!r}, got observation in {target_partition!r}"
        )
    obs_ts = _require_non_empty_str(observed_at, field_name="observed_at")
    if len(state.hypotheses) != len(state.belief_weights):
        raise ValueError("state.hypotheses and state.belief_weights must have equal length")
    prior = _validate_probability_vector(state.belief_weights, label="state.belief_weights")
    if len(likelihood) != len(prior):
        raise ValueError(
            f"likelihood must contain one row per hypothesis ({len(prior)}), got {len(likelihood)}"
        )
    if type(outcome_index) is not int:
        raise ValueError("outcome_index must be an int")

    rows: list[tuple[float, ...]] = []
    width: int | None = None
    for row_idx, row in enumerate(likelihood):
        validated = _validate_probability_vector(row, label=f"likelihood[{row_idx}]")
        if width is None:
            width = len(validated)
        elif len(validated) != width:
            raise ValueError(
                f"likelihood rows must share equal length ({width}), row {row_idx} has {len(validated)}"
            )
        rows.append(validated)
    assert width is not None
    if outcome_index < 0 or outcome_index >= width:
        raise ValueError(f"outcome_index {outcome_index} out of range [0, {width - 1}]")

    unnormalized = [prior[i] * rows[i][outcome_index] for i in range(len(prior))]
    marginal = sum(unnormalized)
    if marginal <= 0.0 or not math.isfinite(marginal):
        raise ValueError(
            f"outcome_index {outcome_index} has zero probability mass under current prior and likelihood"
        )
    posterior = tuple(val / marginal for val in unnormalized)
    digest = _canonical_digest(
        {
            "prev_digest": state.source_digest,
            "peer_id": state.peer_id,
            "partition": state_partition,
            "outcome_index": outcome_index,
            "observed_at": obs_ts,
            "posterior": [round(p, 12) for p in posterior],
            "observations_seen": state.observations_seen + 1,
        }
    )
    return PeerModelState(
        peer_id=state.peer_id,
        partition=state_partition,
        belief_weights=posterior,
        hypotheses=tuple(state.hypotheses),
        observations_seen=state.observations_seen + 1,
        updated_at=obs_ts,
        source_digest=digest,
    )


def partitioned_sleep_peer_update(
    peer_models: Mapping[str, PeerModelState],
    observations: Sequence[Mapping[str, Any]],
    *,
    expected_partition: str,
    live: bool = False,
) -> dict[str, Any]:
    """Run offline (``live=False``) partitioned epistemic peer updates during Sleep-Time Compute."""
    if live:
        raise ValueError("partitioned_sleep_peer_update refuses live=True; offline sleep updates only")
    partition = _require_non_empty_str(expected_partition, field_name="expected_partition")

    updated: dict[str, PeerModelState] = {}
    for key, model in peer_models.items():
        if model.partition != partition:
            raise ValueError(
                f"cross-partition peer model refused for {key!r}: expected {partition!r}, got {model.partition!r}"
            )
        updated[key] = model

    updates_applied = 0
    for idx, obs in enumerate(observations):
        peer_id = _require_non_empty_str(obs.get("peer_id"), field_name=f"observations[{idx}].peer_id")
        obs_partition = _require_non_empty_str(
            obs.get("partition"), field_name=f"observations[{idx}].partition"
        )
        if obs_partition != partition:
            raise ValueError(
                f"cross-partition observation refused at index {idx}: "
                f"expected {partition!r}, got {obs_partition!r}"
            )
        if peer_id not in updated:
            raise ValueError(f"unknown peer_id {peer_id!r} at observations[{idx}]")
        updated[peer_id] = update_peer_model(
            updated[peer_id],
            likelihood=obs["likelihood"],
            outcome_index=obs["outcome_index"],
            partition=obs_partition,
            observed_at=obs["observed_at"],
        )
        updates_applied += 1

    return {
        "live": False,
        "authority_created": False,
        "partition": partition,
        "updates_applied": updates_applied,
        "models": updated,
        "honest_baseline_note": _ACTIVE_INFERENCE_BASELINE_NOTE,
    }


@dataclass(frozen=True)
class CognitiveForcingPrompt:
    """Required adversarial self-check attached to high-stakes founder briefs."""

    brief_id: str
    risk_class: str
    counter_hypothesis: str
    falsification_test: str
    what_would_change_mind: str
    base_rate_note: str
    unverified_assumptions: tuple[str, ...]


def build_cognitive_forcing(brief: Mapping[str, Any]) -> CognitiveForcingPrompt:
    """Validate and construct a deterministic ``CognitiveForcingPrompt`` from a brief dict."""
    if not isinstance(brief, Mapping):
        raise ValueError("brief must be a mapping")
    nested = brief.get("cognitive_forcing")
    source: Mapping[str, Any] = nested if isinstance(nested, Mapping) else {}

    def _pick(name: str) -> str:
        val = brief.get(name) if name in brief else source.get(name)
        return _require_non_empty_str(val, field_name=name)

    brief_id = str(brief.get("brief_id") or brief.get("item_id") or brief.get("id") or "").strip()
    if not brief_id:
        raise ValueError("brief must include a non-empty brief_id, item_id, or id")
    risk_class = str(brief.get("risk_class") or source.get("risk_class") or "high").strip() or "high"
    base_rate_note = str(
        brief.get("base_rate_note")
        or source.get("base_rate_note")
        or "Unmeasured base rate; treat optimistic claims as hypotheses until verified."
    ).strip()
    raw_assumptions = (
        brief.get("unverified_assumptions")
        if "unverified_assumptions" in brief
        else source.get("unverified_assumptions", ())
    )
    if isinstance(raw_assumptions, str):
        assumptions = (raw_assumptions.strip(),) if raw_assumptions.strip() else ()
    elif isinstance(raw_assumptions, Sequence):
        assumptions = tuple(str(a).strip() for a in raw_assumptions if str(a).strip())
    else:
        raise ValueError("unverified_assumptions must be a sequence of strings")

    return CognitiveForcingPrompt(
        brief_id=brief_id,
        risk_class=risk_class,
        counter_hypothesis=_pick("counter_hypothesis"),
        falsification_test=_pick("falsification_test"),
        what_would_change_mind=_pick("what_would_change_mind"),
        base_rate_note=base_rate_note,
        unverified_assumptions=assumptions,
    )


def attach_forcing_functions(briefs: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Return new brief dicts carrying validated ``cognitive_forcing`` payloads (non-mutating)."""
    out: list[dict[str, Any]] = []
    for brief in briefs:
        prompt = build_cognitive_forcing(brief)
        copied = dict(brief)
        copied["cognitive_forcing"] = {
            "brief_id": prompt.brief_id,
            "risk_class": prompt.risk_class,
            "counter_hypothesis": prompt.counter_hypothesis,
            "falsification_test": prompt.falsification_test,
            "what_would_change_mind": prompt.what_would_change_mind,
            "base_rate_note": prompt.base_rate_note,
            "unverified_assumptions": list(prompt.unverified_assumptions),
        }
        out.append(copied)
    return out


@dataclass(frozen=True)
class TransferCandidate:
    """Read-only combinatorial pairing of an Alchemy Catalog entry and reduction matches."""

    source_id: str
    repo: str
    license: str | None
    primitive_kind: str
    matched_tags: tuple[str, ...]
    reduction_matches: tuple[str, ...]
    score: int
    url: str
    authority_created: bool = False


def find_combinatorial_transfers(
    query: str,
    *,
    catalog_path: Path | None = None,
    limit: int = 8,
    include_reductions: bool = True,
) -> list[TransferCandidate]:
    """Cross-index Mechanism Alchemy metadata with ``greg.recombine.library(query)`` (read-only)."""
    from greg.alchemy_catalog import DEFAULT_CATALOG_PATH, search_catalog

    if limit <= 0:
        return []
    tokens = [tok.lower() for tok in str(query or "").split() if tok.strip()]
    cat_hits = search_catalog(catalog_path or DEFAULT_CATALOG_PATH, query, limit=limit)

    reduction_ids: list[str] = []
    if include_reductions:
        try:
            from greg import recombine

            lib_hits = recombine.library(query)
            for item in lib_hits:
                if isinstance(item, Mapping):
                    rid = str(item.get("reduction_id") or item.get("id") or item.get("target") or "").strip()
                    if rid:
                        reduction_ids.append(rid)
                elif item is not None:
                    rid = str(getattr(item, "reduction_id", None) or item).strip()
                    if rid:
                        reduction_ids.append(rid)
        except Exception:
            reduction_ids = []
    dedup_reductions = tuple(dict.fromkeys(reduction_ids))

    candidates: list[TransferCandidate] = []
    for entry in cat_hits:
        tags = tuple(str(t) for t in entry.get("recombination_tags", ()) if str(t).strip())
        if tokens:
            matched_tags = tuple(t for t in tags if any(tok in t.lower() for tok in tokens))
            blob = json.dumps(entry, sort_keys=True).lower()
            score = sum(1 for tok in tokens if tok in blob)
        else:
            matched_tags = tags[:5]
            score = 1
        candidates.append(
            TransferCandidate(
                source_id=str(entry.get("id", "")),
                repo=str(entry.get("repo", "")),
                license=entry.get("license"),
                primitive_kind=str(entry.get("primitive_kind") or entry.get("disposition") or "unspecified"),
                matched_tags=matched_tags,
                reduction_matches=dedup_reductions,
                score=score,
                url=str(entry.get("url") or ""),
                authority_created=False,
            )
        )
    candidates.sort(key=lambda c: (-c.score, c.source_id))
    return candidates[:limit]


@dataclass(frozen=True)
class StageAVerificationResult:
    """Immutable, non-authorizing verification result for air-gapped SymbioSoup Stage A."""

    passed: bool
    target_mode: str
    external_effects: int
    live_authority: bool
    gate_access: bool
    held_out_only: bool
    developmental_verdict: str
    checks: tuple[str, ...]
    failures: tuple[str, ...]
    evidence_note: str
    status_tag: str


def verify_symbiosoup_stage_a(
    *,
    candidate_metrics: Mapping[str, Any] | None = None,
    run_developmental_check: bool = True,
) -> StageAVerificationResult:
    """Verify sealed developmental inertness and held-out-only SymbioSoup Stage A nomination.

    Returns ``status_tag="INCONCLUSIVE"`` whenever real CuBFF binary parity is not
    verified or ``seed_count < 50`` (truthful reflection of PRs #354/#355/#389).
    """
    checks: list[str] = []
    failures: list[str] = []
    external_effects = 0
    dev_verdict = "NOT_RUN"
    live_authority = False
    gate_access = False
    held_out_only = True
    inconclusive = True
    target_mode = "SIMULATED_NOT_AUTHORIZED"

    if run_developmental_check:
        from developmental.cdpe import DevelopmentalProgramExecutor

        executor = DevelopmentalProgramExecutor()
        report = executor.run()
        payload = report if isinstance(report, dict) else getattr(report, "__dict__", {})
        external_effects = int(payload.get("external_effects", -1))
        raw_verdict = payload.get("verdict")
        dev_verdict = getattr(raw_verdict, "value", str(raw_verdict))
        auth_state = payload.get("authorization_state")
        prod_auth = getattr(getattr(executor, "intelligence", None), "production_authority", None)
        exact_restorations = int(payload.get("exact_restoration_attempts", -1))
        false_activations = int(payload.get("false_activations", -1))

        if external_effects == 0:
            checks.append("developmental.external_effects==0")
        else:
            failures.append(f"developmental.external_effects={external_effects} (expected 0)")
        if auth_state == "SIMULATED_NOT_AUTHORIZED":
            checks.append("developmental.authorization_state==SIMULATED_NOT_AUTHORIZED")
            target_mode = str(auth_state)
        else:
            failures.append(f"unexpected authorization_state={auth_state!r}")
        if prod_auth is False:
            checks.append("developmental.production_authority==False")
        else:
            failures.append(f"unexpected production_authority={prod_auth!r}")
        if exact_restorations == 0:
            checks.append("developmental.exact_restoration_attempts==0")
        else:
            failures.append(f"exact_restoration_attempts={exact_restorations} (expected 0)")
        if false_activations == 0:
            checks.append("developmental.false_activations==0")
        else:
            failures.append(f"false_activations={false_activations} (expected 0)")

    if candidate_metrics is not None:
        if not isinstance(candidate_metrics, Mapping):
            failures.append("candidate_metrics must be a mapping")
            held_out_only = False
        else:
            split = str(candidate_metrics.get("split") or "").strip().lower()
            in_sample_used = candidate_metrics.get("in_sample_used", True)
            live_authority = bool(candidate_metrics.get("live_authority", False))
            gate_access = bool(candidate_metrics.get("gate_access", False))
            seed_count = candidate_metrics.get("seed_count", 0)
            cubff_parity = candidate_metrics.get("cubff_parity_verified", False)

            if split == "held_out" and in_sample_used is False:
                checks.append("nomination.held_out_only")
                held_out_only = True
            else:
                held_out_only = False
                failures.append(
                    f"held-out-only nomination violated: split={split!r}, in_sample_used={in_sample_used!r}"
                )

            if candidate_metrics.get("live_authority", False) is False:
                checks.append("nomination.live_authority==False")
            else:
                failures.append("nomination refused: live_authority must be False")

            if candidate_metrics.get("gate_access", False) is False:
                checks.append("nomination.gate_access==False")
            else:
                failures.append("nomination refused: gate_access must be False")

            if (
                type(seed_count) is int
                and seed_count >= _MIN_SYMBIOSOUP_SEEDS
                and cubff_parity is True
            ):
                checks.append(f"symbiosoup.seeds>={_MIN_SYMBIOSOUP_SEEDS}_and_cubff_verified")
                inconclusive = False
            else:
                reasons: list[str] = []
                if type(seed_count) is not int or seed_count < _MIN_SYMBIOSOUP_SEEDS:
                    reasons.append(f"seed_count={seed_count!r} < {_MIN_SYMBIOSOUP_SEEDS}")
                if cubff_parity is not True:
                    reasons.append("cubff_parity_verified is not True")
                checks.append("symbiosoup.inconclusive:" + ",".join(reasons))
                inconclusive = True
    else:
        checks.append("symbiosoup.inconclusive:no_candidate_metrics_supplied")
        inconclusive = True

    passed = len(failures) == 0
    if not passed:
        status_tag = "FAILED"
    elif inconclusive:
        status_tag = "INCONCLUSIVE"
    else:
        status_tag = "STAGE_A_VERIFIED_NOT_AUTHORIZED"

    return StageAVerificationResult(
        passed=passed,
        target_mode=target_mode,
        external_effects=external_effects,
        live_authority=live_authority,
        gate_access=gate_access,
        held_out_only=held_out_only,
        developmental_verdict=dev_verdict,
        checks=tuple(checks),
        failures=tuple(failures),
        evidence_note=_SYMBIOSOUP_EVIDENCE_NOTE,
        status_tag=status_tag,
    )
