"""Offline consolidation of cognitive competence (directive Appendix A40; requirement SG-A40).

Between missions GREG replays its own settled outcomes and writes nothing. The result names:

- per-cell statistics (method, version, problem geometry) with a Wilson 95% interval, so a cell
  that is 3/3 is visibly less certain than one that is 30/30;
- contradictions: the same method and version, given the identical input, settled both correct and
  incorrect. That is either nondeterminism or a predicate that changed; either way it is a defect
  to inspect, not noise to average away;
- under-evidenced cells (fewer than the routing threshold of outcomes) and executable families
  that have no settled outcome at all;
- unsigned mission drafts that would gather the missing evidence. A draft is inert until Alfonso
  signs it through the existing mission path; consolidation never signs, drops or runs anything.

The same journal gives the same consolidation: the digest covers the observation events used.
"""
from __future__ import annotations

import math
import random
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from .contracts import digest
from .settlement import measured_outcomes

MIN_EVIDENCE = 5            # the cortex ledger's reorder threshold: below it, routing does not move


def wilson(correct: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = correct / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4))


def cognitive_mission_spec(request: dict, mission_id: str, *, field: str = "abstention_state", expected="NONE",
                           step: dict | None = None, horizon_days: int = 1, now: datetime | None = None) -> dict:
    """The one shape of a bounded read-only cognitive mission; the CLI and consolidation both use it."""
    target = "cognition:" + request["problem_id"]
    step = step or {"capability": "cognition.solve", "target": target, "params": request}
    pinned = step["capability"] != "cognition.solve"
    now = now or datetime.now(timezone.utc)
    return {"mission_id": mission_id, "founder_expression": "Solve the supplied bounded cognitive problem with typed evidence"
            + (f", pinned to {step['capability']} so learned routing gains evidence on it" if pinned else ""),
            "intended_effect": "Reobserved computation satisfying the founder's stated predicate; no external consequence",
            "closure": {"kind": "bounded"}, "priority": 50,
            "success_checks": [{"check_id": "cognitive-answer", "description": "typed answer satisfies the requested predicate",
                                "sensor": step, "predicate": {"op": "equals", "field": field, "value": expected}}],
            "strategies": [{**step, "action_id": "recompute", "advances": ["cognitive-answer"], "rationale": "bounded recomputation"}],
            "light_cone": {"capabilities": [step["capability"]], "targets": [target], "max_consequence_class": "read_only",
                           "budget_usd": 0, "horizon": (now + timedelta(days=horizon_days)).isoformat()}}


def _probe(family: str, seed: str) -> dict:
    """A bounded request the family answers (not an expected abstention), from its benchmark generator."""
    from .family_bench import FAMILIES
    rng = random.Random(seed)
    for i in range(64):
        op, data, expected = FAMILIES[family][0](rng, i)
        if "abstain" not in expected and (family != "collective" or expected.get("crossed")):
            return {"problem_id": f"explore:{family}:{i}", "operation": op, "data": data}
    raise ValueError(f"no answered probe for {family}")


def consolidate(journal, *, min_evidence: int = MIN_EVIDENCE, max_drafts: int = 8, now: datetime | None = None) -> dict:
    """Read the journal's settled outcomes and consolidate them; nothing is written."""
    outcomes = [dict(o, input_digest=_input_digest(journal, o)) for o in measured_outcomes(journal)]
    return consolidate_outcomes(outcomes, min_evidence=min_evidence, max_drafts=max_drafts, now=now)


def consolidate_outcomes(outcomes: list[dict], *, min_evidence: int = MIN_EVIDENCE, max_drafts: int = 8,
                         now: datetime | None = None) -> dict:
    from .family_bench import FAMILIES
    cells, same = defaultdict(list), defaultdict(list)
    for o in outcomes:
        cells[o["method"], o["method_version"], o["geometry_key"]].append(o)
        same[o["method"], o["method_version"], o["input_digest"]].append(o)
    rows = []
    for (method, version, geometry), obs in sorted(cells.items()):
        n, ok = len(obs), sum(bool(o["correct"]) for o in obs)
        rows.append({"method": method, "version": version, "geometry_key": geometry, "n": n, "correct": ok,
                     "rate": round(ok / n, 4), "wilson95": wilson(ok, n), "under_evidenced": n < min_evidence})
    # Same method and version, identical input, opposite settled correctness: nondeterminism or a moved predicate.
    contradictions = [{"method": m, "version": v, "input_digest": d,
                       "correct_in": sorted(o["mission_id"] for o in obs if o["correct"]),
                       "incorrect_in": sorted(o["mission_id"] for o in obs if not o["correct"])}
                      for (m, v, d), obs in sorted(same.items()) if len({bool(o["correct"]) for o in obs}) > 1]
    exercised = {r["method"] for r in rows}
    unexercised = sorted(f for f in FAMILIES if f"cognition.{f}" not in exercised)
    thin = sorted({r["method"].removeprefix("cognition.") for r in rows if r["under_evidenced"]} & set(FAMILIES))
    drafts = []
    for family in [*unexercised, *thin][:max_drafts]:
        request = _probe(family, f"consolidate:{family}")
        drafts.append({"state": "UNSIGNED_DRAFT", "family": family,
                       "reason": "no settled outcome" if family in unexercised else f"fewer than {min_evidence} settled outcomes",
                       "signature_required": "founder, through greg mission drop; consolidation never signs or runs it",
                       "spec": cognitive_mission_spec(request, f"m:explore-{family}", now=now)})
    used = sorted(o["observation_event"] for o in outcomes)
    return {"schema": "greg-consolidation/0.1", "outcomes": len(outcomes), "cells": rows,
            "contradictions": contradictions, "unexercised_families": unexercised, "under_evidenced_families": thin,
            "drafts": drafts, "input_digest": digest(used), "writes": "none", "authority_created": False,
            "limit": "only missions appraised VERIFIED settle, so outcomes are mostly correct by construction; "
                     "a contradiction therefore signals nondeterminism or a changed predicate across missions"}


def _input_digest(journal, outcome) -> str:
    record = journal.ledger.find(outcome["receipt"])
    return record.payload["result"]["output"]["input_digest"]
