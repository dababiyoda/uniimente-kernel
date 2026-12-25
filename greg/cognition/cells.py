"""Bounded competency cells are projections of the existing body, never another OS."""
from .contracts import digest
from .settlement import measured_outcomes


def cells(journal, registry):
    grouped = {}
    for outcome in measured_outcomes(journal):
        key = (outcome["method"], outcome["method_version"], outcome["geometry_key"])
        grouped.setdefault(key, []).append(outcome)
    result = []
    for (method, version, geometry), observations in sorted(grouped.items()):
        manifest = registry.manifests.get(method)
        if manifest is None or not manifest.cognitive_profile:
            continue
        active, reason = registry.usable(method)
        successes = sum(o["correct"] for o in observations)
        failed = len(observations) - successes
        result.append({
            "cell_id": digest({"method": method, "version": version, "geometry": geometry}),
            "problem_geometry": geometry,
            "observations": [o["observation_event"] for o in observations[-32:]],
            "local_state": {"observed": len(observations), "correct": successes, "failed": failed},
            "target_state": "satisfy the founder's mission predicate within the supplied problem model",
            "allowed_transitions": ["sense", "bounded_compute", "abstain", "report_deficit", "settle_appraised_outcome"],
            "reasoner": {"capability_id": method, "version": version},
            "memory_scope": "last 32 observation refs projected from the canonical journal; no second store",
            "resource_budget": {"money_usd": 0, "latency_seconds": 30, "memory_bytes": 2 * 1024**3},
            "confidence": {"local_predicate_rate": successes / len(observations), "world_confidence": None},
            "abstention_conditions": manifest.cognitive_profile["abstention_conditions"],
            "cognitive_light_cone": "intersection of the existing signed mission light cone and capability manifest",
            "authority_ceiling": "read_only",
            "health_state": "DETACHED" if not active else "DEGRADED" if failed else "AVAILABLE",
            "failure_signatures": (["local predicate failed"] if failed else []) + ([reason] if not active else []),
            "escalation_boundary": "existing mission deficit, authority request or founder review; never self-enlarge",
            "feedback_rule": "replay appraised outcomes to update local predicate counts and routing rank",
            "authority_created": False,
            "limits": "bounded computation cell; not autonomous persistent goal pursuit, general homeostasis or external calibration",
        })
    return result


# ---------------------------------------------------------------------------
# Layer 2: Journal-backed DigitalCell contracts, Stigmergic Blackboard,
#          Honeybee Quorum early-exit, Dawid-Skene, ECON pooling & Bertsekas
# ---------------------------------------------------------------------------

from dataclasses import dataclass, field  # noqa: E402
import math  # noqa: E402

STIGMERGY_HYPOTHESIS_EVENT = "stigmergy.hypothesis"
STIGMERGY_PHEROMONE_EVENT = "stigmergy.pheromone"
STIGMERGY_EVAPORATED_EVENT = "stigmergy.evaporated"
STIGMERGY_QUORUM_EVENT = "stigmergy.quorum_reached"
ECON_LIKELIHOOD_EVENT = "econ.likelihood_update"
AUCTION_ALLOCATED_EVENT = "auction.allocated"


@dataclass(frozen=True)
class DigitalCellContract:
    """Typed contract for a bounded Layer 2 competency cell backed by ``greg.journal.Journal``."""

    cell_id: str
    role: str
    scope: str
    allowed_events: tuple[str, ...] = (
        STIGMERGY_HYPOTHESIS_EVENT,
        STIGMERGY_PHEROMONE_EVENT,
        STIGMERGY_EVAPORATED_EVENT,
        STIGMERGY_QUORUM_EVENT,
        ECON_LIKELIHOOD_EVENT,
        AUCTION_ALLOCATED_EVENT,
    )
    authority_ceiling: str = "read_only"
    authority_created: bool = False
    metadata: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.authority_created is not False or self.authority_ceiling != "read_only":
            raise ValueError("DigitalCellContract cannot create or escalate authority")

    def to_dict(self) -> dict:
        return {
            "cell_id": self.cell_id,
            "role": self.role,
            "scope": self.scope,
            "allowed_events": list(self.allowed_events),
            "authority_ceiling": self.authority_ceiling,
            "authority_created": False,
            "metadata": dict(self.metadata),
        }


class StigmergicBlackboard:
    """Typed stigmergic blackboard projected purely from ``greg.journal.Journal``.

    No external database or daemon. Every write uses deterministic idempotent revisioned
    keys ``[scope, event_tag, item_id, rev]`` so replaying identical writes returns the
    retained event and conflicting overwrites of the same revision are rejected by
    ``Journal.record()``.
    """

    def __init__(self, journal, scope: str):
        if not isinstance(scope, str) or not scope.strip():
            raise ValueError("blackboard scope must be a non-empty string")
        self.journal = journal
        self.scope = scope.strip()

    def _next_rev(self, kind: str, item_id: str) -> int:
        revs = [
            int(e.payload.get("rev", 0))
            for e in self.journal.replay(kind)
            if e.payload.get("scope") == self.scope and e.payload.get("item_id") == item_id
        ]
        return (max(revs) + 1) if revs else 1

    def post_hypothesis(
        self,
        hypothesis_id: str,
        statement: str,
        *,
        citations: list[str] | tuple[str, ...] = (),
        initial_weight: float = 1.0,
        author_cell: str = "cell.research",
        rev: int | None = None,
    ):
        weight = float(initial_weight)
        if not math.isfinite(weight) or weight < 0.0:
            raise ValueError("initial_weight must be finite and non-negative")
        r = self._next_rev(STIGMERGY_HYPOTHESIS_EVENT, hypothesis_id) if rev is None else int(rev)
        payload = {
            "scope": self.scope,
            "item_id": hypothesis_id,
            "hypothesis_id": hypothesis_id,
            "statement": str(statement),
            "citations": sorted({str(c) for c in citations}),
            "weight": round(weight, 9),
            "author_cell": str(author_cell),
            "rev": r,
            "authority_created": False,
        }
        return self.journal.record(
            STIGMERGY_HYPOTHESIS_EVENT,
            payload,
            key=[self.scope, "hypothesis", hypothesis_id, r],
        )

    def update_pheromone(
        self,
        hypothesis_id: str,
        weight: float,
        *,
        reason: str = "evidence_update",
        rev: int | None = None,
    ):
        val = float(weight)
        if not math.isfinite(val) or val < 0.0:
            raise ValueError("pheromone weight must be finite and non-negative")
        r = self._next_rev(STIGMERGY_PHEROMONE_EVENT, hypothesis_id) if rev is None else int(rev)
        payload = {
            "scope": self.scope,
            "item_id": hypothesis_id,
            "hypothesis_id": hypothesis_id,
            "weight": round(val, 9),
            "reason": str(reason),
            "rev": r,
            "authority_created": False,
        }
        return self.journal.record(
            STIGMERGY_PHEROMONE_EVENT,
            payload,
            key=[self.scope, "pheromone", hypothesis_id, r],
        )

    def evaporate_branch(
        self,
        hypothesis_id: str,
        *,
        factor: float = 0.5,
        reason: str = "refuted",
        rev: int | None = None,
    ):
        f = float(factor)
        if not math.isfinite(f) or not 0.0 <= f <= 1.0:
            raise ValueError("evaporation factor must be in [0, 1]")
        r = self._next_rev(STIGMERGY_EVAPORATED_EVENT, hypothesis_id) if rev is None else int(rev)
        key = [self.scope, "evaporated", hypothesis_id, r]
        if rev is not None:
            retained = self.journal.retained(STIGMERGY_EVAPORATED_EVENT, key)
            if retained is not None:
                p = retained.payload
                if (
                    p.get("hypothesis_id") == hypothesis_id
                    and p.get("evaporation_factor") == round(f, 9)
                    and p.get("reason") == str(reason)
                ):
                    return retained
                # Conflicting replay for same revision: delegate to Journal.record() to raise EventError.
                return self.journal.record(
                    STIGMERGY_EVAPORATED_EVENT,
                    {
                        **p,
                        "evaporation_factor": round(f, 9),
                        "new_weight": round(float(p["prior_weight"]) * (1.0 - f), 9),
                        "reason": str(reason),
                    },
                    key=key,
                )
        state = self.project_state()
        current = float((state["hypotheses"].get(hypothesis_id) or {}).get("weight", 0.0))
        new_weight = round(current * (1.0 - f), 9)
        payload = {
            "scope": self.scope,
            "item_id": hypothesis_id,
            "hypothesis_id": hypothesis_id,
            "prior_weight": round(current, 9),
            "evaporation_factor": round(f, 9),
            "new_weight": new_weight,
            "reason": str(reason),
            "rev": r,
            "authority_created": False,
        }
        return self.journal.record(
            STIGMERGY_EVAPORATED_EVENT,
            payload,
            key=key,
        )

    def record_likelihood_update(
        self,
        group_id: str,
        log_likelihoods: dict[str, float],
        *,
        step: int,
        rev: int | None = None,
    ):
        item_id = f"{group_id}:{step}"
        r = self._next_rev(ECON_LIKELIHOOD_EVENT, item_id) if rev is None else int(rev)
        payload = {
            "scope": self.scope,
            "item_id": item_id,
            "group_id": str(group_id),
            "step": int(step),
            "log_likelihoods": {str(k): round(float(v), 9) for k, v in sorted(log_likelihoods.items())},
            "rev": r,
            "authority_created": False,
        }
        return self.journal.record(
            ECON_LIKELIHOOD_EVENT,
            payload,
            key=[self.scope, "econ", item_id, r],
        )

    def record_quorum(
        self,
        winner: str,
        *,
        posterior: dict[str, float],
        support_log_odds: dict[str, float],
        quorum_threshold: float,
        stopped_at_step: int,
        total_groups: int,
        early_exit: bool,
        rev: int | None = None,
    ):
        r = self._next_rev(STIGMERGY_QUORUM_EVENT, "quorum") if rev is None else int(rev)
        payload = {
            "scope": self.scope,
            "item_id": "quorum",
            "winner": str(winner),
            "posterior": {str(k): round(float(v), 12) for k, v in sorted(posterior.items())},
            "support_log_odds": {str(k): round(float(v), 9) for k, v in sorted(support_log_odds.items())},
            "quorum_threshold": float(quorum_threshold),
            "stopped_at_step": int(stopped_at_step),
            "total_groups": int(total_groups),
            "early_exit": bool(early_exit),
            "rev": r,
            "authority_created": False,
        }
        return self.journal.record(
            STIGMERGY_QUORUM_EVENT,
            payload,
            key=[self.scope, "quorum", r],
        )

    def record_allocation(
        self,
        problem_id: str,
        allocation_result: dict,
        *,
        task_labels: list[str] | None = None,
        agent_labels: list[str] | None = None,
        rev: int | None = None,
    ):
        r = self._next_rev(AUCTION_ALLOCATED_EVENT, problem_id) if rev is None else int(rev)
        out = allocation_result.get("output") or {}
        payload = {
            "scope": self.scope,
            "item_id": problem_id,
            "problem_id": str(problem_id),
            "allocation": list(out.get("allocation") or []),
            "total_value": out.get("total_value"),
            "dual_bound": allocation_result.get("dual_bound"),
            "duality_gap": allocation_result.get("duality_gap"),
            "optimal_certified": bool(allocation_result.get("optimal_certified")),
            "task_labels": list(task_labels) if task_labels is not None else None,
            "agent_labels": list(agent_labels) if agent_labels is not None else None,
            "rev": r,
            "authority_created": False,
        }
        return self.journal.record(
            AUCTION_ALLOCATED_EVENT,
            payload,
            key=[self.scope, "auction", problem_id, r],
        )

    def project_state(self) -> dict:
        """Deterministically rebuild blackboard state by replaying ``self.journal``."""
        hypotheses: dict[str, dict] = {}
        econ_updates: list[dict] = []
        quorums: list[dict] = []
        allocations: list[dict] = []

        for e in self.journal.replay(STIGMERGY_HYPOTHESIS_EVENT):
            p = e.payload
            if p.get("scope") != self.scope:
                continue
            hid = p["hypothesis_id"]
            hypotheses[hid] = {
                "hypothesis_id": hid,
                "statement": p["statement"],
                "citations": list(p.get("citations") or []),
                "weight": float(p["weight"]),
                "author_cell": p.get("author_cell"),
                "evaporated": False,
                "rev": int(p["rev"]),
            }

        for e in self.journal.replay(STIGMERGY_PHEROMONE_EVENT):
            p = e.payload
            if p.get("scope") != self.scope:
                continue
            hid = p["hypothesis_id"]
            if hid in hypotheses:
                hypotheses[hid]["weight"] = float(p["weight"])
                hypotheses[hid]["pheromone_reason"] = p.get("reason")
            else:
                hypotheses[hid] = {
                    "hypothesis_id": hid,
                    "statement": "",
                    "citations": [],
                    "weight": float(p["weight"]),
                    "evaporated": False,
                    "rev": int(p["rev"]),
                }

        for e in self.journal.replay(STIGMERGY_EVAPORATED_EVENT):
            p = e.payload
            if p.get("scope") != self.scope:
                continue
            hid = p["hypothesis_id"]
            entry = hypotheses.setdefault(
                hid,
                {"hypothesis_id": hid, "statement": "", "citations": [], "weight": 0.0, "rev": int(p["rev"])},
            )
            entry["weight"] = float(p["new_weight"])
            entry["evaporated"] = True
            entry["evaporation_reason"] = p.get("reason")

        for e in self.journal.replay(ECON_LIKELIHOOD_EVENT):
            if e.payload.get("scope") == self.scope:
                econ_updates.append(dict(e.payload))

        for e in self.journal.replay(STIGMERGY_QUORUM_EVENT):
            if e.payload.get("scope") == self.scope:
                quorums.append(dict(e.payload))

        for e in self.journal.replay(AUCTION_ALLOCATED_EVENT):
            if e.payload.get("scope") == self.scope:
                allocations.append(dict(e.payload))

        return {
            "scope": self.scope,
            "hypotheses": hypotheses,
            "econ_updates": econ_updates,
            "quorum": quorums[-1] if quorums else None,
            "allocations": allocations,
            "authority_created": False,
        }


def run_research_in_synthesis(
    journal,
    *,
    scope: str,
    problem_id: str,
    hypotheses: list[dict],
    votes: dict[str, dict[str, int]],
    num_classes: int,
    observer_rows: list[dict],
    shared_noise: dict[str, dict] | None = None,
    quorum: float = 0.80,
    minimum_independent: int = 2,
    refuted_hypotheses: list[str] | tuple[str, ...] = (),
    evaporation_factor: float = 0.5,
) -> dict:
    """Mission-callable Layer 2 ``RESEARCH-IN`` high-noise synthesis over ``greg.journal.Journal``.

    Coordinates: StigmergicBlackboard -> evaporation on refuted branches -> Dawid-Skene EM
    worker reliability -> ECON compact Bayesian log-likelihood pooling -> Honeybee quorum
    early-exit. Returns a CognitiveReceipt-compatible dict with ``authority_created=False``.
    """
    from greg.cognition.genomes.crowd import vote_solve

    board = StigmergicBlackboard(journal, scope)
    event_ids: list[str] = []
    alt_ids = [str(h["id"]) for h in hypotheses]

    for h in hypotheses:
        ev = board.post_hypothesis(
            str(h["id"]),
            str(h.get("statement", "")),
            citations=h.get("citations") or (),
            initial_weight=float(h.get("initial_weight", 1.0)),
            author_cell=str(h.get("author_cell", "cell.research_in")),
            rev=h.get("rev", 1),
        )
        event_ids.append(ev.event_id)

    evaporated = []
    for hid in refuted_hypotheses:
        ev = board.evaporate_branch(str(hid), factor=evaporation_factor, reason="refuted_branch", rev=1)
        event_ids.append(ev.event_id)
        evaporated.append(ev.payload)

    ds = dawid_skene_reliability({"crowd_votes": votes, "num_classes": num_classes})
    weighted = vote_solve({"crowd_votes": votes, "num_classes": num_classes}, {})

    quorum_data = {
        "alternatives": alt_ids,
        "observers": observer_rows,
        "groups": dict(shared_noise or {}),
        "quorum": quorum,
        "minimum_independent": minimum_independent,
    }
    q_res = quorum_early_exit(quorum_data)
    q_cert = q_res.get("certificate") or {}
    group_ll = q_cert.get("group_log_likelihood") or {}
    ordered_groups = list((q_cert.get("groups") or {}).keys())
    ll_list = []
    for step, g in enumerate(ordered_groups, 1):
        if g not in group_ll:
            continue
        ev = board.record_likelihood_update(g, group_ll[g], step=step, rev=1)
        event_ids.append(ev.event_id)
        ll_list.append(group_ll[g])
    econ = econ_pool_log_likelihoods(alt_ids, ll_list)

    q_out = q_res.get("output")
    abstention_state = "NONE" if (q_res.get("status") == "ANSWER" and q_out) else "NO_QUORUM"
    if q_out:
        ev = board.record_quorum(
            q_out["choice"],
            posterior=q_out["posterior"],
            support_log_odds=q_out["support_log_odds"],
            quorum_threshold=quorum,
            stopped_at_step=q_res["stopped_at_step"],
            total_groups=q_res["total_groups"],
            early_exit=q_res["early_exit"],
            rev=1,
        )
        event_ids.append(ev.event_id)
        # Reinforce winning hypothesis pheromone weight deterministically from posterior.
        win_id = q_out["choice"]
        ev_p = board.update_pheromone(
            win_id,
            max(0.0, float(q_out["posterior"][win_id])),
            reason="quorum_winner_posterior",
            rev=1,
        )
        event_ids.append(ev_p.event_id)

    snapshot = board.project_state()
    output = {
        "winner": q_out["choice"] if q_out else None,
        "quorum_reached": bool(q_out),
        "early_exit": q_res["early_exit"],
        "stopped_at_step": q_res["stopped_at_step"],
        "total_groups": q_res["total_groups"],
        "groups_saved": q_res["groups_saved"],
        "dawid_skene": {
            "labels": ds["labels"],
            "worker_reliability": ds["worker_reliability"],
            "converged": ds["converged"],
            "sweeps": ds["sweeps"],
        },
        "weighted_vote": weighted.get("output"),
        "econ_posterior": econ["posterior"],
        "econ_support_log_odds": econ["support_log_odds"],
        "evaporated_branches": evaporated,
        "blackboard_hypotheses": snapshot["hypotheses"],
    }
    return {
        "schema_version": "greg-cognition/0.2",
        "receipt_type": "layer2_stigmergy_synthesis",
        "problem_id": problem_id,
        "scope": scope,
        "method": "cognition.layer2.research_in_synthesis",
        "method_version": "1.0.0",
        "epistemic_class": "estimate",
        "proof_type": "collective_trace",
        "input_digest": digest({
            "scope": scope,
            "hypotheses": alt_ids,
            "num_classes": num_classes,
            "quorum": quorum,
            "observers": len(observer_rows),
        }),
        "evidence_refs": event_ids,
        "output": output,
        "abstention_state": abstention_state,
        "outcome_state": "ANSWERED_WITHIN_SCOPE" if abstention_state == "NONE" else "ABSTAIN",
        "legitimate_authority": "EXISTING_KERNEL_GATE_REQUIRED",
        "empirical_validity": "WORLD_UNVERIFIED",
        "money_cost": 0.0,
        "authority_created": False,
    }


def run_railscout_allocation(
    journal,
    *,
    scope: str,
    problem_id: str,
    task_values: list[list[int]],
    agent_capacities: list[int],
    task_labels: list[str] | None = None,
    agent_labels: list[str] | None = None,
) -> dict:
    """Mission-callable Layer 2 ``RAILSCOUT`` capacity allocation via Bertsekas auction.

    Verifies weak-duality optimality certificate, persists ``auction.allocated`` on
    ``greg.journal.Journal``, and returns a CognitiveReceipt-compatible dict.
    """
    board = StigmergicBlackboard(journal, scope)
    alloc_res = bertsekas_allocate_checked(task_values, agent_capacities)
    event_ids: list[str] = []
    if alloc_res.get("status") == "ANSWER":
        ev = board.record_allocation(
            problem_id,
            alloc_res,
            task_labels=task_labels,
            agent_labels=agent_labels,
            rev=1,
        )
        event_ids.append(ev.event_id)
    abstention_state = "NONE" if (alloc_res.get("status") == "ANSWER" and alloc_res.get("optimal_certified")) else "ABSTAIN"
    return {
        "schema_version": "greg-cognition/0.2",
        "receipt_type": "layer2_bertsekas_allocation",
        "problem_id": problem_id,
        "scope": scope,
        "method": "cognition.layer2.railscout_allocation",
        "method_version": "1.0.0",
        "epistemic_class": "optimization",
        "proof_type": "collective_trace",
        "input_digest": digest({
            "scope": scope,
            "task_values": task_values,
            "agent_capacities": agent_capacities,
        }),
        "evidence_refs": event_ids,
        "output": {
            "allocation": (alloc_res.get("output") or {}).get("allocation"),
            "total_value": (alloc_res.get("output") or {}).get("total_value"),
            "dual_bound": alloc_res.get("dual_bound"),
            "duality_gap": alloc_res.get("duality_gap"),
            "optimal_certified": alloc_res.get("optimal_certified"),
            "task_labels": list(task_labels) if task_labels is not None else None,
            "agent_labels": list(agent_labels) if agent_labels is not None else None,
        },
        "abstention_state": abstention_state,
        "outcome_state": "ANSWERED_WITHIN_SCOPE" if abstention_state == "NONE" else "ABSTAIN",
        "legitimate_authority": "EXISTING_KERNEL_GATE_REQUIRED",
        "empirical_validity": "WORLD_UNVERIFIED",
        "money_cost": 0.0,
        "authority_created": False,
    }


def econ_pool_log_likelihoods(
    alternatives: list[str],
    group_log_likelihoods: list[dict[str, float]],
    *,
    prior_log_odds: dict[str, float] | None = None,
) -> dict:
    """ECON compact Bayesian belief pooling over discrete hypotheses.

    Exchanges compact per-group log-likelihood vectors instead of verbose multi-agent
    debate transcripts, producing normalized posteriors and cross-inhibition support
    log-odds with zero authority created.
    """
    import math
    from greg.cognition.genomes.collective import GenomeError, _logsumexp

    if not isinstance(alternatives, list) or len(alternatives) < 2 or len(set(alternatives)) != len(alternatives):
        raise GenomeError("alternatives must contain at least 2 distinct labels")
    acc = {a: float((prior_log_odds or {}).get(a, 0.0)) for a in alternatives}
    updates = []
    for step, gll in enumerate(group_log_likelihoods, 1):
        if not isinstance(gll, dict):
            raise GenomeError("each group log-likelihood update must be a mapping")
        delta = {}
        for a in alternatives:
            val = float(gll.get(a, 0.0))
            if not math.isfinite(val):
                raise GenomeError(f"non-finite log-likelihood for alternative {a!r}")
            acc[a] += val
            delta[a] = round(val, 9)
        z_step = _logsumexp(list(acc.values()))
        post_step = {a: math.exp(acc[a] - z_step) for a in alternatives}
        leader_step = max(alternatives, key=lambda a: (acc[a], -alternatives.index(a)))
        updates.append({
            "step": step,
            "delta_log_likelihood": delta,
            "leader": leader_step,
            "posterior": {a: round(post_step[a], 9) for a in alternatives},
        })
    z = _logsumexp(list(acc.values()))
    posterior = {a: math.exp(acc[a] - z) for a in alternatives}
    support = {a: acc[a] - _logsumexp([acc[b] for b in alternatives if b != a]) for a in alternatives}
    leader = max(alternatives, key=lambda a: (support[a], -alternatives.index(a)))
    return {
        "choice": leader,
        "log_likelihood_totals": {a: round(acc[a], 9) for a in alternatives},
        "posterior": {a: round(posterior[a], 12) for a in alternatives},
        "support_log_odds": {a: round(support[a], 9) for a in alternatives},
        "updates": updates,
        "authority_created": False,
    }


def quorum_early_exit(data: dict, budget: dict | None = None) -> dict:
    """Honeybee quorum sensing wrapper reporting early-exit step and group savings."""
    from greg.cognition.genomes.collective import quorum_solve

    res = quorum_solve(data, budget or {})
    cert = res.get("certificate") or {}
    groups = list((cert.get("groups") or {}).keys())
    first_step = cert.get("first_quorum_step")
    early_exit = first_step is not None and first_step < len(groups)
    return {
        **res,
        "early_exit": bool(early_exit),
        "stopped_at_step": first_step if first_step is not None else len(groups),
        "total_groups": len(groups),
        "groups_saved": (len(groups) - first_step) if early_exit else 0,
        "authority_created": False,
    }


def bertsekas_allocate_checked(
    task_agent_values: list[list[int]],
    agent_capacities: list[int],
) -> dict:
    """Run Bertsekas forward epsilon-scaling auction and verify weak-duality optimality."""
    from greg.cognition.genomes.collective_b import _input, auction_solve, auction_verify, dual_bound

    data = {"task_agent_values": task_agent_values, "agent_capacities": agent_capacities}
    res = auction_solve(data, {})
    if res.get("status") != "ANSWER":
        return {
            **res,
            "dual_bound": None,
            "duality_gap": None,
            "optimal_certified": False,
            "authority_created": False,
        }
    out = res["output"]
    cert = res["certificate"]
    rows, caps = _input(data)
    bound = dual_bound(rows, caps, cert["slot_prices"], cert["null_prices"], cert["dummy_persons"])
    ver = auction_verify(data, out, cert)
    total_val = out["total_value"]
    gap = (bound - total_val) if bound is not None else None
    certified = bool(
        bound is not None
        and gap is not None
        and gap < 1.0 - 1e-9
        and all(v is True for v in ver.values())
    )
    return {
        "status": "ANSWER",
        "output": out,
        "certificate": cert,
        "verification": ver,
        "dual_bound": round(bound, 9) if bound is not None else None,
        "duality_gap": round(gap, 9) if gap is not None else None,
        "optimal_certified": certified,
        "authority_created": False,
    }


def dawid_skene_reliability(data: dict, *, iterations: int = 50, smoothing: float = 1.0) -> dict:
    """Dawid-Skene EM returning inferred labels plus per-worker confusion and reliability estimates."""
    import math
    from greg.cognition.genomes.crowd import _votes

    votes, k = _votes(data)
    items = sorted(votes)
    workers = sorted({w for row in votes.values() for w in row})
    post = {i: [sum(1 for g in votes[i].values() if g == c) / len(votes[i]) for c in range(k)] for i in items}
    previous = None
    converged = False
    sweeps = 0
    prior = [1.0 / k] * k
    confusion = {g: [[1.0 / k] * k for _ in range(k)] for g in workers}
    for sweep in range(1, iterations + 1):
        sweeps = sweep
        prior = [(sum(post[i][c] for i in items) + smoothing) / (len(items) + k * smoothing) for c in range(k)]
        counts = {g: [[smoothing] * k for _ in range(k)] for g in workers}
        for i in items:
            for g, label in votes[i].items():
                for c in range(k):
                    counts[g][c][label] += post[i][c]
        confusion = {g: [[x / sum(row) for x in row] for row in rows] for g, rows in counts.items()}
        likelihood = 0.0
        for i in items:
            logs = [
                math.log(prior[c]) + sum(math.log(confusion[g][c][label]) for g, label in votes[i].items())
                for c in range(k)
            ]
            top = max(logs)
            total = sum(math.exp(x - top) for x in logs)
            post[i] = [math.exp(x - top) / total for x in logs]
            likelihood += top + math.log(total)
        objective = likelihood + smoothing * (
            sum(math.log(p) for p in prior)
            + sum(math.log(x) for rows in confusion.values() for row in rows for x in row)
        )
        if previous is not None and abs(objective - previous) < 1e-7:
            converged = True
            break
        previous = objective
    labels = {i: max(range(k), key=lambda c: (post[i][c], -c)) for i in items}
    worker_reliability = {
        g: round(sum(prior[c] * confusion[g][c][c] for c in range(k)), 9)
        for g in workers
    }
    return {
        "labels": labels,
        "posteriors": {i: [round(p, 9) for p in post[i]] for i in items},
        "class_prior": [round(p, 9) for p in prior],
        "worker_reliability": worker_reliability,
        "worker_confusion": {
            g: [[round(x, 9) for x in row] for row in rows]
            for g, rows in confusion.items()
        },
        "converged": converged,
        "sweeps": sweeps,
        "authority_created": False,
    }

