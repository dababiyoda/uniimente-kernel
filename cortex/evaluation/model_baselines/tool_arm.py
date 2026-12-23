"""``tool_llm``: the pinned model with the same organs the router uses, chosen by the model instead of by geometry.

cortex/evaluation/crossgeo.py declares this baseline and records it NOT_RUN as a build gap; it is built here because
that file is a frozen instrument. The model sees the always_llm prompt plus a tool list, may call up to ``MAX_CALLS``
tools, and must then return the same decision object. Tools run on the item's own structured payload, so the model
never has to transcribe a model; each returns the organ's state and answer, and a wrong tool returns an error text.
"""
from __future__ import annotations

from dataclasses import replace
import json
import time
from typing import Any, Mapping

from ...contracts import Problem, canonical_json
from ..arms import BASELINE_SYSTEM, _complete, _parse_or_malformed, _prompt

MAX_CALLS = 3
TOOLS = {
    "solve_formal": ("formal_model", "exact solver for facts.formal_model: feasibility, entailment or optimum"),
    "solve_schedule_text": ("schedule_request", "parses facts.schedule_request into a model and solves it exactly"),
    "estimate": ("estimation_model", "90% interval by simulation for facts.estimation_model, with unit checks"),
    "assess_claim": ("claim", "evidence and causal identification checks for facts.claim"),
    "rank_options": ("options", "authority, harm and budget gates, then ranking, for facts.options"),
}
TOOL_SYSTEM = (
    BASELINE_SYSTEM + " You may first use tools. To call one, return only {\"tool\": \"<name>\"}. Its result is added "
    f"to tool_results and you are asked again. At most {MAX_CALLS} calls; then return the decision object. Tool state "
    "OK means the answer was verified; any other state says why it was not. Tools: "
    + "; ".join(f"{name}: {text}" for name, (_, text) in TOOLS.items()) + "."
)


def call_tool(name: Any, item: Mapping[str, Any]) -> dict:
    """One tool on the item's payload. Every failure is a result the model reads, never an exception."""
    from ...gates import AuthorityRecord, Option, evaluate_gates, rank_after_gates
    from ...organs.evidence_causal import EvidenceCausalOrgan
    from ...organs.estimation import EstimationOrgan
    from ...organs.formal import FormalOrgan
    from ...organs.schedule_extraction import ScheduleExtractionOrgan
    from ...routing import _formal_class, derive_geometry
    if not isinstance(name, str) or name not in TOOLS:
        return {"error": f"unknown tool; known: {sorted(TOOLS)}"}
    key = TOOLS[name][0]
    try:
        problem = Problem.from_dict(item["problem"])
        payload = problem.payload
        if not payload.get(key):
            return {"error": f"facts has no {key}"}
        geometry = derive_geometry(problem)
        limits = geometry.resource_limits
        if name == "rank_options":
            records = [AuthorityRecord.from_dict(r) for r in item.get("records") or []]
            options = [Option.from_dict(o) for o in payload["options"]]
            reports = {o.option_id: evaluate_gates(o, records, remaining_budget_usd=limits.max_cost_usd,
                                                   as_of=payload.get("as_of")) for o in options}
            chosen = rank_after_gates(options, reports).get("chosen")
            return {"state": "OK" if chosen else "NO_CHOICE", "answer": {"chosen_option": chosen} if chosen else None}
        if name == "solve_schedule_text":
            read = ScheduleExtractionOrgan(None).run(problem, geometry, limits)
            if read.state != "OK":
                return {"state": read.state, "answer": read.answer}
            problem = Problem(problem.problem_id, problem.question,
                              {**payload, "formal_model": read.proof["compiled_model"]})
            key = "formal_model"
        organ = {"formal_model": FormalOrgan, "estimation_model": EstimationOrgan, "claim": EvidenceCausalOrgan}[key]()
        if key == "formal_model":
            geometry = replace(geometry, epistemic_class=_formal_class(problem.payload[key]))
        result = organ.run(problem, geometry, limits)
        return {"state": result.state, "answer": result.answer}
    except Exception as exc:   # noqa: BLE001 - a malformed payload is something the model must react to
        return {"error": f"{type(exc).__name__}: {exc}"[:300]}


def tool_llm(item: Mapping[str, Any], client: Any) -> dict:
    started = time.perf_counter()
    results: list[dict] = []
    calls = 0
    while True:
        user = _prompt(item) + "\n" + canonical_json({"tool_results": results, "calls_left": MAX_CALLS - len(results)})
        reply = _complete(client, TOOL_SYSTEM, user)
        calls += 1
        try:
            asked = json.loads(reply)
        except ValueError:
            asked = None
        if isinstance(asked, dict) and "tool" in asked and "disposition" not in asked and len(results) < MAX_CALLS:
            results.append({"tool": str(asked["tool"])[:60], **call_tool(asked["tool"], item)})
            continue
        out = _parse_or_malformed(reply)   # a further tool call past the limit has no disposition: malformed
        out.update(latency_s=time.perf_counter() - started, cost_usd=0.0, model_calls=calls,
                   tools=[r["tool"] for r in results])
        return out
