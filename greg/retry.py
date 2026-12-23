"""Bounded recovery for a worker strategy: one disclosed retry, reconciled first (founder Decision 1, 2026-12-15).

A founder may sign a ``worker.commission`` strategy with a ``retry`` block (``offer`` builds one):

* ``per_attempt_usd``: the strategy's signed cost, the most one attempt may spend;
* ``retries`` (at most 1) and ``max_attempts`` (= retries + 1);
* ``cumulative_usd`` (= per_attempt_usd x max_attempts): the most the strategy may spend in all, shown before signing
  (``disclosure``) and contained in the mission's budget, so a retry never needs a budget the founder did not sign;
* ``deadline``: no retry is dispatched at or after it;
* ``eligible_when: non_execution_established`` and ``reconcile_first: true``: an interrupted attempt is reconciled
  before anything runs again. GREG reconciles it itself only when its own retained evidence establishes that the
  attempt collected and committed nothing (``proof``); otherwise the founder is asked, exactly as without the block;
* ``verified_by: worker.appraise``: the eventual result is still appraised independently.

Nothing here creates authority. A retry is a new dispatch through the Gate under its own fresh single-action grant;
the interrupted attempt's grant is never reused, and its signed cap stays booked as spent (a metered provider may have
spent while it ran). A strategy without the block keeps one attempt per signed decision: an old signature is never
read as allowing more.
"""
from __future__ import annotations

from datetime import datetime
import json
import math
from pathlib import Path

RETRY_CAPABILITIES = ("worker.commission",)
ELIGIBLE_WHEN = "non_execution_established"
MAX_RETRIES = 1
_RERUNNABLE_STATUS = (None, "UNCERTAIN")   # evidence a run left when it collected nothing: none, or stopped mid-run
_EPS = 1e-9


def _instant(text) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else None


def config(strategy: dict) -> dict | None:
    """The strategy's signed retry block, or None (one attempt per signed decision)."""
    value = strategy.get("retry") if isinstance(strategy, dict) else None
    return value if isinstance(value, dict) else None


def offer(*, per_attempt_usd: float, retries: int, deadline: str) -> dict:
    """The retry block a template offers for one worker strategy: every figure derived, none hidden."""
    if not isinstance(retries, int) or isinstance(retries, bool) or not 0 <= retries <= MAX_RETRIES:
        raise ValueError(f"retries is 0 or {MAX_RETRIES}")
    per = float(per_attempt_usd)
    if not math.isfinite(per) or per <= 0:
        raise ValueError("a retry needs a positive per-attempt cost")
    return {"per_attempt_usd": per, "retries": retries, "max_attempts": retries + 1,
            "cumulative_usd": round(per * (retries + 1), 6), "deadline": deadline,
            "eligible_when": ELIGIBLE_WHEN, "reconcile_first": True, "verified_by": "worker.appraise"}


def validate(strategy: dict, cone_budget_usd: float, horizon: str) -> list[str]:
    """Why a signed retry block is inconsistent (empty = sound). The schema fixes the shape; this fixes the sums."""
    cfg = config(strategy)
    if cfg is None:
        return []
    aid, problems = strategy.get("action_id"), []
    if strategy.get("capability") not in RETRY_CAPABILITIES:
        problems.append(f"a retry is offered only for {', '.join(RETRY_CAPABILITIES)}")
    cost = float(strategy.get("cost_usd", 0.0) or 0.0)
    per, cumulative = float(cfg["per_attempt_usd"]), float(cfg["cumulative_usd"])
    if abs(per - cost) > _EPS:
        problems.append(f"per_attempt_usd {per} must equal the strategy's signed cost_usd {cost}")
    max_budget = (strategy.get("params") or {}).get("max_budget_usd")
    if isinstance(max_budget, (int, float)) and not isinstance(max_budget, bool) and max_budget > per + _EPS:
        problems.append(f"the worker's max_budget_usd {max_budget} exceeds per_attempt_usd {per}")
    if cfg["max_attempts"] != cfg["retries"] + 1:
        problems.append("max_attempts must be retries + 1")
    if abs(cumulative - per * cfg["max_attempts"]) > 1e-6:
        problems.append(f"cumulative_usd {cumulative} must be per_attempt_usd x max_attempts "
                        f"({per * cfg['max_attempts']:.6g})")
    if cumulative > float(cone_budget_usd) + _EPS:
        problems.append(f"cumulative_usd {cumulative} exceeds the mission budget {cone_budget_usd}: the retry the "
                        "founder is shown would still need another decision")
    deadline, end = _instant(cfg["deadline"]), _instant(horizon)
    if deadline is None or (end is not None and deadline > end):
        problems.append("the retry deadline must be a timezone-aware time no later than the mission horizon")
    return [f"strategy {aid} retry: {p}" for p in problems]


def may_dispatch(strategy: dict, next_attempt: int, now: datetime) -> tuple[bool, str]:
    """Whether the signed retry block admits dispatching attempt ``next_attempt`` (0-based) now."""
    cfg = config(strategy)
    if cfg is None:
        return True, ""
    if next_attempt >= cfg["max_attempts"]:
        return False, f"its signed retry allowance is spent ({cfg['max_attempts']} attempts)"
    deadline = _instant(cfg["deadline"])
    if next_attempt > 0 and (deadline is None or now >= deadline):
        return False, f"its signed retry deadline {cfg['deadline']} has passed"
    return True, ""


def _branch_exists(clone: Path, order: str) -> bool:
    """Whether the private clone holds GREG's review branch for the order. Read from the files, never by running git
    in a tree the worker may have changed; a ref the worker planted reads as present (the founder is then asked)."""
    git = clone / ".git"
    if not git.is_dir():
        return False
    if (git / "refs" / "heads" / "greg" / order).exists():
        return True
    try:
        packed = (git / "packed-refs").read_text(errors="replace")
    except OSError:
        return False
    return any(line.split(" ", 1)[-1].strip() == f"refs/heads/greg/{order}" for line in packed.splitlines())


def proof(*, strategy: dict, capability_id: str, consequence_class: str, mission_workspace: Path, attempt: int,
          grant_id: str | None, spent_on_strategy_usd: float, now: datetime) -> dict:
    """Whether GREG's own retained facts establish that an interrupted attempt left no result, so the signed retry may
    run without asking the founder. A pure function of the signed strategy, the work order's retained files and the
    mission's booked spend, so a separate process re-derives the same verdict.

    It establishes non-execution of the attempt's consequence (a collected change committed on ``greg/<order>``),
    not of its spend: a metered provider may have spent while it ran, so the reconciliation books its cap."""
    cfg = config(strategy) or {}
    params = strategy.get("params") or {}
    order = params.get("order")
    from greg.workers import ORDER_NAME
    root = Path(mission_workspace) / "work-orders" / order if isinstance(order, str) and ORDER_NAME.match(order) \
        else None
    status = summary_grant = lease_grant = "absent"
    commit = None
    if root is not None:
        if (root / "evidence.json").is_file():
            try:
                evidence = json.loads((root / "evidence.json").read_text())
                status = evidence.get("status")
                summary = evidence.get("summary") or {}
                summary_grant, commit = summary.get("grant_id"), summary.get("commit")
            except (OSError, ValueError, AttributeError):
                status = "unreadable"
        else:
            status = None
        if (root / "lease.json").is_file():
            try:
                lease_grant = json.loads((root / "lease.json").read_text()).get("grant_id")
            except (OSError, ValueError, AttributeError):
                lease_grant = "unreadable"
    clone = root / ("repo" if params.get("mode", "repository") == "repository" else "work") if root else None
    max_attempts = cfg.get("max_attempts", 1)
    per = float(cfg.get("per_attempt_usd", 0.0) or 0.0)
    deadline = _instant(cfg.get("deadline"))
    predicates = {
        "founder_signed_retry": bool(cfg) and cfg.get("retries", 0) >= 1
        and cfg.get("eligible_when") == ELIGIBLE_WHEN and cfg.get("reconcile_first") is True,
        "worker_commission": capability_id in RETRY_CAPABILITIES,
        "internal_consequence_only": consequence_class in ("read_only", "internal_write"),
        # The retained files belong to the interrupted grant (or it never reached the commission, leaving none).
        "evidence_of_this_attempt": root is not None and lease_grant in ("absent", grant_id)
        and summary_grant in ("absent", grant_id),
        "no_collected_result": root is not None and status in _RERUNNABLE_STATUS and commit is None,
        "no_review_branch": clone is not None and not _branch_exists(clone, order),
        "attempt_remaining": isinstance(attempt, int) and attempt + 1 < max_attempts,
        "before_deadline": deadline is not None and now < deadline,
        "within_cumulative_ceiling": spent_on_strategy_usd + per <= float(cfg.get("cumulative_usd", 0.0)) + _EPS,
    }
    return {"holds": all(predicates.values()), "predicates": predicates,
            "evidence": {"order_root": str(root) if root is not None else None, "evidence_status": status,
                         "evidence_grant": summary_grant, "lease_grant": lease_grant, "interrupted_grant": grant_id,
                         "attempt": attempt, "max_attempts": max_attempts, "deadline": cfg.get("deadline"),
                         "spent_on_strategy_usd": round(spent_on_strategy_usd, 6), "per_attempt_usd": per,
                         "cumulative_usd": cfg.get("cumulative_usd")}}


def disclosure(spec: dict) -> list[dict]:
    """What a founder is shown before signing: each strategy's bounded retry and its maximum exposure."""
    rows = []
    for strategy in spec.get("strategies", []):
        cfg = config(strategy)
        if cfg is None:
            continue
        rows.append({
            "action_id": strategy["action_id"], "per_attempt_usd": cfg["per_attempt_usd"],
            "max_attempts": cfg["max_attempts"], "max_exposure_usd": cfg["cumulative_usd"],
            "deadline": cfg["deadline"],
            "words": (f"{strategy['action_id']}: up to {cfg['max_attempts']} attempt(s) at ${cfg['per_attempt_usd']:.2f}"
                      f" each, at most ${cfg['cumulative_usd']:.2f} in all. An interrupted attempt is reconciled "
                      "first; GREG retries without asking you only when its own evidence shows the attempt collected "
                      f"and committed nothing, under a new grant, before {cfg['deadline']}; the interrupted attempt's "
                      "cap stays booked. Otherwise it asks you. The result is still appraised independently.")})
    return rows
