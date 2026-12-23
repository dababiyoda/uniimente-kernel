"""How much a changed premise moves each result that rests on it.

``greg.corrections`` says *which* claims, actions and decisions rest on a reading that a later record contradicts. It
does not say whether the change matters: a price that moved by a cent and one that doubled mark the same claims. This
module sizes the change, by doing the dependent work again with the corrected value.

Mechanism (founder directive 2026-12-15, section XI: propagation of a premise change, with no new graph store and no
causal authority). Diffusion over the dependency graph would give every descendant a plausible score that measures only
its distance from the change; the graph-diffusion genome was REJECTED at admission v5. Every edge here already carries
its exact value, so the change is followed exactly instead:

1. the corrected reading replaces the one the claim rested on;
2. a dependent action's inputs are rebuilt from the signed mission spec and the values its record bound. The rebuild
   counts only if it reproduces the digest recorded for every bound value; otherwise the action is UNSIZED;
3. if no input changes, neither does the action, and the chain stops there. If one does, a pure computation
   (``cognition.solve``) runs twice through the same entry, on the old inputs and on the new, so a difference comes from
   the premise and not from a method that has changed since;
4. its new output feeds the next action, and every signed check is judged again on the new output.

A result this cannot recompute (an action on the world, a model call, a withdrawn source, a value the receipt did not
keep whole) is UNSIZED, never zero, and so is everything that rests on it. The review order puts what flipped first,
then what is unsized, then what moved, then what did not.

Read-only. It records nothing, asks nothing and lifts no mark: a claim whose answer survives the change stays
NEEDS_REVIEW until evidence requalifies it (``corrections``). An authority decision is never judged here, only listed
with the actions it approved.
"""
from __future__ import annotations

import copy
import math

from greg import corrections
from greg.missions import Unbound, bound_value, judge
from greg.pipeline import TYPES
from provenance.ledger import sha256_json

RECOMPUTABLE = ("cognition.solve",)       # deterministic, read-only, no model: the same entry the mission used
MAX_RUNS = 32                              # solver runs for one cause; what is left over is UNSIZED, with that reason
MAX_CHANGES = 20                           # changed values listed for one action (the largest change is always kept)
VOLATILE = ("latency", "compute_cost", "problem_id", "input_digest")      # differ between two runs of one question
ORDER = {"FLIPPED": 0, "UNSIZED": 1, "MOVED": 2, "UNCHANGED": 3}


class Unsized(ValueError):
    """Why the effect on a result cannot be computed."""


def _leaves(value, path=""):
    if isinstance(value, dict):
        for k in sorted(value, key=str):
            yield from _leaves(value[k], f"{path}.{k}" if path else str(k))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _leaves(v, f"{path}[{i}]")
    else:
        yield path, value


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def difference(before, after) -> dict:
    """Which values differ, and by how much. ``largest_relative`` is |after - before| / |before| over the numbers that
    differ (None when a number moved from zero or a non-number changed and nothing else did)."""
    old, new = dict(_leaves(before)), dict(_leaves(after))
    rows = []
    for path in sorted(old.keys() | new.keys()):
        if path in old and path in new:
            a, b = old[path], new[path]
            if a == b and isinstance(a, bool) == isinstance(b, bool):
                continue
            row = {"field": path, "before": a, "after": b}
            if _number(a) and _number(b):
                row["change"] = b - a
                row["relative"] = abs(b - a) / abs(a) if a else None
        else:
            row = {"field": path, **({"before": old[path]} if path in old else {"after": new[path]})}
        rows.append(row)
    sizes = [r["relative"] for r in rows if r.get("relative") is not None]
    rows.sort(key=lambda r: (-(r.get("relative") if r.get("relative") is not None else math.inf), r["field"]))
    return {"changed": len(rows), "largest_relative": max(sizes) if sizes else None, "values": rows[:MAX_CHANGES]}


def _answer(output):
    """The part of a computation's receipt that is its answer: not its timings or its identity."""
    return {k: v for k, v in output.items() if k not in VOLATILE} if isinstance(output, dict) else output


class Assessment:
    def __init__(self, journal, cause: dict, solve):
        self.journal, self.ledger, self.cause, self.solve = journal, journal.ledger, cause, solve
        self.index = corrections.Index(journal)
        self.new = {}                                  # receipt -> its output with the corrected premise
        self.unsized = {}                              # receipt -> why nothing can be said about its new output
        self.runs = 0

    # -- reading what was recorded --------------------------------------------------------------------------------
    def _output(self, receipt: str):
        record = self.ledger.find(receipt)
        if record is None or record.record_type != "receipt":
            raise Unsized("its input's receipt is not on the ledger")
        return (record.payload.get("result") or {}).get("output")

    def _strategy(self, mission_id: str, action_id: str) -> dict:
        found = [s for s in (self.index.specs.get(mission_id) or {}).get("strategies", [])
                 if s.get("action_id") == action_id]
        if len(found) != 1:
            raise Unsized("the signed mission does not name this action once")
        return found[0]

    # -- rebuilding an action's inputs ----------------------------------------------------------------------------
    def _inputs(self, payload: dict, strategy: dict, corrected: bool) -> dict:
        """The parameters as they were bound, or as they would have been with the corrected premise. ``strategy``: a
        signed action, or a signed sensor (its record keeps no digest of what it bound; ``_reread`` checks its answer
        instead)."""
        def source(receipt):
            if corrected and receipt in self.unsized:
                raise Unsized("it uses a result that could not be recomputed: " + self.unsized[receipt])
            return self.new[receipt] if corrected and receipt in self.new else self._output(receipt)
        links = list(payload.get("input_bindings") or [])

        def visit(value):
            if isinstance(value, dict) and set(value) == {"$from_action"}:
                ref = value["$from_action"]
                hits = [b for b in links if all(b.get(k) == ref.get(k) for k in ("action_id", "field", "type"))]
                if not hits or len({b["receipt"] for b in hits}) != 1:
                    raise Unsized("the record of what it bound is missing or ambiguous")
                out = source(hits[0]["receipt"])
                for part in ref["field"].split("."):
                    if not isinstance(out, dict) or part not in out:
                        raise Unsized(f"the corrected input has no {ref['field']}")
                    out = out[part]
                kind = TYPES[ref["type"]]
                if type(out) not in (kind if isinstance(kind, tuple) else (kind,)):
                    raise Unsized(f"the corrected {ref['field']} is not {ref['type']}")
                if not corrected and "value_digest" in hits[0] and sha256_json(out) != hits[0]["value_digest"]:
                    raise Unsized("what it bound cannot be reproduced from the retained receipt")
                return copy.deepcopy(out)
            if isinstance(value, dict):
                return {k: visit(v) for k, v in value.items()}
            return [visit(v) for v in value] if isinstance(value, list) else value
        from greg.missions import _set_path
        params = copy.deepcopy(strategy.get("params") or {})
        edges = {e["param"]: e for e in strategy.get("bind") or []}
        bound = payload.get("bindings") or []
        if {b["param"] for b in bound} != set(edges):
            raise Unsized("the record of what it bound does not match the signed bindings")
        for b in bound:
            if b.get("from_artifact"):
                raise Unsized("it bound a whole artifact, which is not re-read here")
            try:
                value = bound_value(edges[b["param"]], source(b["from_receipt"]))
            except Unbound as exc:
                raise Unsized("the corrected input cannot be bound: " + str(exc)) from None
            if not corrected and sha256_json({"v": value}) != b.get("value_sha256"):
                raise Unsized("what it bound cannot be reproduced from the retained receipt")
            _set_path(params, b["param"], value)
        return visit(params)

    # -- one action -----------------------------------------------------------------------------------------------
    def _run(self, params: dict):
        if self.runs >= MAX_RUNS:
            raise Unsized(f"the limit of {MAX_RUNS} recomputations was reached")
        self.runs += 1
        out = self.solve(params)
        if not isinstance(out, dict) or out.get("output") is None:
            raise Unsized("the method gave no answer on these inputs: "
                          + str((out or {}).get("abstention_state", "no receipt"))[:80])
        if (out.get("evaluator_result") or {}).get("verdict") == "REFUTED":
            raise Unsized("the recomputed answer failed its own verification")
        return out

    def action(self, payload: dict) -> dict:
        node = {"action_id": payload["action_id"], "mission_id": payload["mission_id"], "receipt": payload["receipt"],
                "capability": payload.get("capability")}
        try:
            strategy = self._strategy(payload["mission_id"], payload["action_id"])
            capability = payload.get("capability") or strategy.get("capability")
            before, after = self._inputs(payload, strategy, False), self._inputs(payload, strategy, True)
            moved = difference(before, after)
            node["inputs"] = moved
            if not moved["changed"]:
                self.new[payload["receipt"]] = self._output(payload["receipt"])
                return {**node, "effect": "UNCHANGED", "why": "the corrected premise does not change its inputs"}
            if capability not in RECOMPUTABLE:
                raise Unsized(f"{capability} acts on or reads the world; it is not run again here")
            old, new = self._run(before), self._run(after)
        except Unsized as exc:
            self.unsized[payload["receipt"]] = str(exc)[:300]
            return {**node, "effect": "UNSIZED", "why": str(exc)[:300]}
        self.new[payload["receipt"]] = new
        change = difference(_answer(old).get("output"), _answer(new).get("output"))
        retained = self._output(payload["receipt"])
        return {**node, "effect": "MOVED" if change["changed"] else "UNCHANGED", "answer": change,
                "method": {"before": old.get("method"), "after": new.get("method")},
                # False: the method answers the old question differently today; the change above is still like for like
                "retained_answer_reproduced": isinstance(retained, dict)
                and not difference(retained.get("output"), old.get("output"))["changed"]}

    # -- a check that reads a recomputed action -------------------------------------------------------------------
    def _reread(self, reading: dict, sensor: dict, acted: list[dict]):
        """The check's output with the corrected premise, or None when it does not depend on one. Raises Unsized."""
        capability, params = sensor.get("capability"), sensor.get("params") or {}
        refs = [params] if capability == "pipeline.inspect" else []

        def collect(value):
            if isinstance(value, dict) and set(value) == {"$from_action"}:
                refs.append(value["$from_action"])
            elif isinstance(value, (dict, list)):
                for v in value.values() if isinstance(value, dict) else value:
                    collect(v)
        collect(params)
        moved = {a["action_id"]: a for a in acted if a["effect"] != "UNCHANGED"}
        if capability not in RECOMPUTABLE + ("pipeline.inspect",):
            if not moved:
                return None
            raise Unsized(f"{capability} read the world after {sorted(moved)[0]} acted on the old premise")
        if not {r["action_id"] for r in refs} & set(moved):
            return None
        latest = {}
        for e, seq in self.index.actions:
            if e.payload["mission_id"] == reading["mission_id"] and e.payload.get("status") == "DONE" \
                    and seq < reading["seq"]:
                latest[e.payload["action_id"]] = e.payload["receipt"]
        if any(r["action_id"] not in latest for r in refs):
            raise Unsized("the action it reads has no retained receipt before it")
        links = [{**r, "receipt": latest[r["action_id"]]} for r in refs]
        if capability == "pipeline.inspect":
            wanted = {"params": {"value": {"$from_action": params}}}
            return {**self._output(reading["receipt"]), **self._inputs({"input_bindings": links}, wanted, True)}
        old, new = [self._run(self._inputs({"input_bindings": links}, sensor, c)) for c in (False, True)]
        if difference(self._output(reading["receipt"]).get("output"), old.get("output"))["changed"]:
            raise Unsized("the check's own retained answer cannot be reproduced")
        return new

    # -- one claim -----------------------------------------------------------------------------------------------
    def claim(self, claim: dict, acted: list[dict]) -> dict:
        checks = {c["check_id"]: c for c in (self.index.specs.get(claim["mission_id"]) or {}).get("success_checks", [])}
        full = next(c for c in self.index.claims if c["claim"] == claim["claim"])
        rows, unsized = [], []
        for receipt in full["receipts"]:
            reading = self.index.by_receipt[receipt]
            check = checks.get(reading["check_id"]) or {}
            try:
                if receipt in self.unsized:
                    raise Unsized(self.unsized[receipt])
                new = self.new.get(receipt)
                if new is None:
                    new = self._reread(reading, check.get("sensor") or {}, acted)
                if new is None:
                    continue                                       # this check does not rest on the premise
            except Unsized as exc:
                unsized.append(f"{reading['check_id']}: {exc}")
                continue
            old = self._output(receipt)
            rows.append({"check_id": reading["check_id"],
                         "with_the_corrected_premise": judge(check["predicate"], new)[0] if check.get("predicate")
                         else "INSUFFICIENT",
                         "reading": difference(*((_answer(old).get("output"), _answer(new).get("output"))
                                                 if "output" in new and "abstention_state" in new else (old, new)))})
        if any(r["with_the_corrected_premise"] == "FALSE" for r in rows):
            effect = "FLIPPED"
        elif unsized or any(r["with_the_corrected_premise"] == "INSUFFICIENT" for r in rows):
            effect = "UNSIZED"
        else:
            effect = "MOVED" if any(r["reading"]["changed"] for r in rows) else "UNCHANGED"
        return {**claim, "effect": effect, "checks": rows, **({"unsized": unsized} if unsized else {})}

    def report(self) -> dict:
        c = self.cause
        root, trigger = c["root"]["receipt"], c["trigger"]
        try:
            if trigger.get("kind") != "reading":
                raise Unsized(f"{c['class']} says the reading no longer counts, not what the right value is")
            first = self.index.by_receipt[trigger["receipt"]]
            source = (first["source"] or {}).get("key")           # the source may have moved again since the cause
            later = [r for r in self.index.readings if source and (r["source"] or {}).get("key") == source
                     and r["capability"] == c["root"]["capability"] and r["seq"] >= first["seq"]
                     and not r["inconclusive"] and not r["source"]["server_error"]] or [first]
            later = later[-1]
            if (later["source"] or {}).get("absent"):
                raise Unsized("the source is gone; there is no corrected value")
            if later["inconclusive"]:
                raise Unsized("the later reading decided nothing")
            corrected = self._output(later["receipt"])
            self.new.update({r: corrected for r in self.index.same_reading(root)})
        except Unsized as exc:
            self.unsized.update({r: str(exc) for r in self.index.same_reading(root)})
        affected = self.index.descendants(c)
        events = {e.event_id: e.payload for e, _ in sorted(self.index.actions, key=lambda x: x[1])}
        rows = {a["event_id"] for a in affected["actions"]}
        actions = [self.action(p) for i, p in events.items() if i in rows]      # ledger order: inputs first
        claims = [self.claim(x, [a for a in actions if a["mission_id"] == x["mission_id"]])
                  for x in affected["claims"]]

        def key(row):
            moved = [row.get("answer") or {}] + [r["reading"] for r in row.get("checks", [])]
            size = [d.get("largest_relative") or 0.0 for d in moved]
            return ORDER[row["effect"]], -max(size), row.get("claim") or row["receipt"]
        claims.sort(key=key)
        effect_of = {a["receipt"]: a["effect"] for a in actions}
        scope = {a["scope_digest"]: a["receipt"] for a in affected["actions"] if a.get("scope_digest")}
        approved = {e.payload["request_id"]: e.payload.get("scope_digest")
                    for e in self.journal.replay("decision.requested")}
        decisions = [{**d, "approved_action_effect": effect_of.get(scope.get(approved.get(d["request_id"])))}
                     for d in affected["decisions"]]
        return {"cause_id": c["cause_id"], "class": c["class"], "why": c["why"], "corrected_value_known": root in self.new,
                **({"no_corrected_value": self.unsized[root]} if root in self.unsized else
                   {"premise": difference(self._output(root), self.new[root])}),
                "claims": claims, "actions": sorted(actions, key=key), "decisions": decisions,
                "counts": {k: sum(x["effect"] == k for x in claims) for k in ORDER}, "recomputations": self.runs,
                "unaffected_claims": affected["unaffected_claims"], "recorded": False, "authority_created": False}


def _solver(journal):
    """The cognition entry a signed mission uses, on this body's registry: read-only, and nothing is recorded."""
    from greg.cognition.cortex import reason, registry_view
    registry = registry_view(journal)
    return lambda params: reason(copy.deepcopy(params), registry=registry, journal=journal, trusted_clock=True)


def assess(journal, *, cause_id: str | None = None, solve=None) -> list[dict]:
    """One report per open cause (or the one named), the ones that flip a claim first."""
    requalified = {e.payload["cause_id"]: e.payload for e in journal.replay("evidence.requalified")}
    recorded = [e.payload for e in journal.replay("evidence.invalidated")]
    chosen = [c for c in recorded if (c["cause_id"] == cause_id if cause_id else c["cause_id"] not in requalified)]
    if cause_id and not chosen:
        raise KeyError(cause_id)
    solve = solve or _solver(journal)
    reports = [{**Assessment(journal, c, solve).report(), "requalified": c["cause_id"] in requalified} for c in chosen]
    return sorted(reports, key=lambda r: (min((ORDER[x["effect"]] for x in r["claims"]), default=9), r["cause_id"]))
