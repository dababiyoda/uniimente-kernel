"""How much a changed premise moves each result that rests on it.

``greg.corrections`` says *which* claims, actions and decisions rest on a reading that a later record contradicts. It
does not say whether the change matters: a price that moved by a cent and one that doubled mark the same claims. This
module sizes the change, by doing the dependent work again with the corrected value.

Mechanism (founder directive 2026-12-15, section XI: propagation of a premise change, with no new graph store and no
causal authority). Diffusion over the dependency graph would give every descendant a plausible score that measures only
its distance from the change; the graph-diffusion genome was REJECTED at admission v5. Every edge here already carries
its exact value, so the change is followed exactly instead:

1. the corrected reading replaces the one the claim rested on. It must have asked the same question (same tool, same
   signed parameters) of the source as it is now. All open causes are applied together, because two changes can flip
   a claim that neither flips alone;
2. a dependent action's inputs are rebuilt from the signed mission spec and the values its record bound. The rebuild
   counts only if it reproduces the digest recorded for every bound value; otherwise the action is UNSIZED;
3. if no input changes, neither does the action, and the chain stops there. If one does, a pure computation
   (``cognition.solve``) runs twice through the same entry, on the old inputs and on the new. The old run must give the
   retained answer again: otherwise the method has changed since, and the action is UNSIZED;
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
LONGEST_RUN_S = 30.0                       # the most time a cognition request may declare (cognition.contracts)
MAX_CHANGES = 20                           # changed values listed for one action (the largest change is always kept)
VOLATILE = ("latency", "compute_cost", "problem_id", "input_digest")      # differ between two runs of one question
ORDER = {"FLIPPED": 0, "UNSIZED": 1, "MOVED": 2, "UNCHANGED": 3}


def _references(value) -> list[dict]:
    """Every ``$from_action`` reference in signed parameters."""
    if isinstance(value, dict) and set(value) == {"$from_action"}:
        return [value["$from_action"]]
    items = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return [r for v in items for r in _references(v)]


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
    return type(v) is int or type(v) is float and math.isfinite(v)


def _relative(a, b) -> float | None:
    try:
        return float(abs(b - a) / abs(a)) if a else None
    except OverflowError:                              # more than a double can hold
        return None


def difference(before, after) -> dict:
    """Which values differ, and by how much. ``largest_relative`` is |after - before| / |before| over the numbers that
    differ (None when a number moved from zero, or by more than a float can hold, or a non-number changed, and
    nothing else did)."""
    old, new = dict(_leaves(before)), dict(_leaves(after))
    rows = []
    for path in sorted(old.keys() | new.keys()):
        if path in old and path in new:
            a, b = old[path], new[path]
            if a == b and isinstance(a, bool) == isinstance(b, bool):
                continue
            row = {"field": path, "before": a, "after": b}
            if _number(a) and _number(b):
                row["relative"] = _relative(a, b)
                try:
                    row["change"] = b - a
                except OverflowError:                  # one of them is an integer no float can be taken from
                    row["change"] = None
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
    def __init__(self, journal, causes: list[dict], all_open: list[dict], solve):
        self.journal, self.ledger, self.solve = journal, journal.ledger, solve
        self.causes, self.all_open = causes, all_open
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
        from greg.cognition.cortex import BAD_REQUEST
        if self.runs >= MAX_RUNS:
            raise Unsized(f"the limit of {MAX_RUNS} recomputations was reached")
        self.runs += 1
        try:
            out = self.solve(params)
            if isinstance(out, dict) and "operation" in params and out.get("abstention_state") == "UNKNOWN" \
                    and out.get("missing_information") == ["TIMEOUT"]:
                # The mission's limit fits a mission; a busy machine must not turn a review into "unknown". One more
                # try with the most time a request may declare: how long the method may run, not what it is asked.
                out = self.solve({**params,
                                  "geometry": {**(params.get("geometry") or {}), "latency_limit": LONGEST_RUN_S}})
        except BAD_REQUEST as exc:
            raise Unsized(f"the method cannot take these inputs: {str(exc)[:200]}") from exc
        if not isinstance(out, dict) or out.get("output") is None:
            raise Unsized("the method gave no answer on these inputs: "
                          + str((out or {}).get("abstention_state", "no receipt"))[:80])
        if (out.get("evaluator_result") or {}).get("verdict") == "REFUTED":
            raise Unsized("the recomputed answer failed its own verification")
        return out

    def action(self, payload: dict, seq: int) -> dict:
        node = {"action_id": payload["action_id"], "mission_id": payload["mission_id"], "receipt": payload["receipt"],
                "capability": payload.get("capability"), "seq": seq}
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
            old = self._run(before)
            retained = self._output(payload["receipt"])
            if not isinstance(retained, dict) or difference(retained.get("output"), old.get("output"))["changed"]:
                raise Unsized("the method no longer gives the retained answer on the old inputs, so it cannot say what "
                              "the premise changes")
            new = self._run(after)
        except Unsized as exc:
            self.unsized[payload["receipt"]] = str(exc)[:300]
            return {**node, "effect": "UNSIZED", "why": str(exc)[:300]}
        self.new[payload["receipt"]] = new
        change = difference(_answer(old).get("output"), _answer(new).get("output"))
        return {**node, "effect": "MOVED" if change["changed"] else "UNCHANGED", "answer": change,
                "method": {"before": old.get("method"), "after": new.get("method")}}

    # -- a check that reads a recomputed action -------------------------------------------------------------------
    def _reread(self, reading: dict, sensor: dict, acted: list[dict]):
        """The check's output with the corrected premise, or None when it does not depend on one. Raises Unsized."""
        capability, params = sensor.get("capability"), sensor.get("params") or {}
        refs = [params] if capability == "pipeline.inspect" else _references(params)
        before = [a for a in acted if a["seq"] < reading["seq"]]         # a later one changed nothing it read
        # by inputs, not by answer: a check may read a part of the receipt that moves while the answer does not
        touched = {a["action_id"] for a in before if a["effect"] == "UNSIZED" or a["inputs"]["changed"]}
        used = {r["action_id"] for r in refs} & touched
        if capability not in RECOMPUTABLE + ("pipeline.inspect",):
            if used:
                raise Unsized(f"what {capability} was asked depends on {sorted(used)[0]}, whose result changes")
            # a pure computation does not touch the world, so only the other actions can have changed what it read
            world = sorted(a["action_id"] for a in before
                           if a["effect"] == "UNSIZED" and a["capability"] not in RECOMPUTABLE)
            if world:
                raise Unsized(f"{capability} read the world after {world[0]} acted on the old premise")
            return None
        if not used:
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

    def _corrected(self, cause: dict, impugned: set) -> str:
        """The latest reading that asked the claim's question of the source as it is now. Raises Unsized."""
        root, trigger = self.index.by_receipt[cause["root"]["receipt"]], cause["trigger"]
        if trigger.get("kind") != "reading":
            raise Unsized(f"{cause['class']} says the reading no longer counts, not what the right value is")
        first = self.index.by_receipt[trigger["receipt"]]
        key = (first["source"] or {}).get("key")
        later = [r for r in self.index.readings if key and (r["source"] or {}).get("key") == key
                 and r["seq"] >= first["seq"] and not r["inconclusive"] and not r["source"]["server_error"]] or [first]
        now = later[-1]
        if (now["source"] or {}).get("absent"):
            raise Unsized("the source is gone; there is no corrected value")
        if now["inconclusive"]:
            raise Unsized("the later reading decided nothing")
        # Another tool, or the same tool asked something else (a different phrase), does not answer this question.
        # Neither does a reading from before the source moved again.
        question = self._question(root)
        same = [r for r in later if question is not None and self._question(r) == question
                and r["source"]["digest"] == now["source"]["digest"] and r["receipt"] not in impugned]
        if not same:
            raise Unsized("no later reading asked the same question of the source as it is now")
        return same[-1]["receipt"]

    def _question(self, reading: dict):
        """(capability, signed sensor parameters), or None when the parameters came from another action's output."""
        checks = [c for c in (self.index.specs.get(reading["mission_id"]) or {}).get("success_checks", [])
                  if c["check_id"] == reading["check_id"]]
        params = (checks[0].get("sensor") or {}).get("params") or {} if len(checks) == 1 else None
        return None if params is None or _references(params) else (reading["capability"], sha256_json(params))

    def report(self) -> dict:
        impugned = {r for c in self.all_open if c["trigger"].get("kind") != "reading"
                    for r in self.index.same_reading(c["root"]["receipt"])}
        premises, affected = [], [self.index.descendants(c) for c in self.causes]
        for c in self.causes:
            root = c["root"]["receipt"]
            row = {"cause_id": c["cause_id"], "class": c["class"], "why": c["why"]}
            try:
                corrected = self._output(self._corrected(c, impugned))
                self.new.update({r: corrected for r in self.index.same_reading(root)})
                premises.append({**row, "premise": difference(self._output(root), corrected)})
            except Unsized as exc:
                self.unsized.update({r: str(exc) for r in self.index.same_reading(root)})
                premises.append({**row, "no_corrected_value": str(exc)})

        def union(kind, key):
            return list({x[key]: x for a in affected for x in a[kind]}.values())
        touched = {a["event_id"]: a for a in union("actions", "event_id")}
        actions = [self.action(e.payload, seq) for e, seq in sorted(self.index.actions, key=lambda x: x[1])
                   if e.event_id in touched]                                     # ledger order: inputs first
        claims = [self.claim(x, [a for a in actions if a["mission_id"] == x["mission_id"]])
                  for x in union("claims", "claim")]

        def order(row):
            moved = [row.get("answer") or {}] + [r["reading"] for r in row.get("checks", [])]
            size = [d.get("largest_relative") or 0.0 for d in moved]
            return ORDER[row["effect"]], -max(size), row.get("claim") or row["receipt"]
        claims.sort(key=order)
        effect_of = {a["receipt"]: a["effect"] for a in actions}
        scope = {a["scope_digest"]: a["receipt"] for a in touched.values() if a.get("scope_digest")}
        approved = {e.payload["request_id"]: e.payload.get("scope_digest")
                    for e in self.journal.replay("decision.requested")}
        decisions = [{**d, "approved_action_effect": effect_of.get(scope.get(approved.get(d["request_id"])))}
                     for d in union("decisions", "request_id")]
        mine = {c["cause_id"] for c in self.causes}
        others = [c["cause_id"] for c in self.all_open if c["cause_id"] not in mine
                  and {x["claim"] for x in self.index.descendants(c)["claims"]} & {x["claim"] for x in claims}]
        return {"causes": premises, "claims": claims, "actions": sorted(actions, key=order), "decisions": decisions,
                "counts": {k: sum(x["effect"] == k for x in claims) for k in ORDER}, "recomputations": self.runs,
                # set only when one cause was asked for: these open causes touch the same claims and are left out, so
                # an effect here may differ from the effect of everything that is open
                **({"left_out_causes_on_these_claims": others} if others else {}),
                "unaffected_claims": len(self.index.claims) - len(claims), "recorded": False,
                "authority_created": False}


def _solver(journal):
    """The cognition entry a signed mission uses, on this body's registry: read-only, and nothing is recorded."""
    from greg.cognition.cortex import reason, registry_view
    registry = registry_view(journal)
    return lambda params: reason(copy.deepcopy(params), registry=registry, journal=journal, trusted_clock=True)


class UnknownCause(LookupError):
    """No evidence correction has this id."""


def assess(journal, *, cause_id: str | None = None, solve=None) -> dict:
    """What every open cause does to the results that rest on it, all applied together: two changes can flip a claim
    that neither flips alone. ``cause_id`` asks about one cause (open or requalified) by itself."""
    requalified = {e.payload["cause_id"] for e in journal.replay("evidence.requalified")}
    recorded = [e.payload for e in journal.replay("evidence.invalidated")]
    still_open = [c for c in recorded if c["cause_id"] not in requalified]
    chosen = [c for c in recorded if c["cause_id"] == cause_id] if cause_id else still_open
    if cause_id and not chosen:
        raise UnknownCause(cause_id)
    return Assessment(journal, chosen, still_open, solve or _solver(journal)).report()
