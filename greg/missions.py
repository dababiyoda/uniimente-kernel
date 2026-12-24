"""Infinite Goal Chase for the GREG body: persistent missions as feedback control.

A mission is a founder-signed target state plus the scope in which GREG may
pursue it. Each tick is one turn of a goal-directed feedback loop:

    observe (read-only sensors, through the Gate)
      -> discrepancy = failing checks of the current setpoint
      -> none failing: bounded mission closes; infinite mission advances to the
         next setpoint on its ladder, or holds and keeps re-verifying so drift is
         noticed and corrected (the practical meaning of "self-healing")
      -> otherwise choose the highest-leverage strategy that advances a failing
         check (most discrepancy closed per cost; structured routes before
         visual ones; founder critique exclusions respected)
      -> missing function  -> CapabilityDeficit -> Capability Genesis -> resume
      -> outside scope / constitution requires a human -> ONE decision request,
         then wait economically with the blocker remembered
      -> uncertain outcome -> reconcile; never blind retry of a consequential act

Mission truth is a projection of ``greg.*`` events on the canonical spine, so a
killed process, a new process or a replacement machine reconstructs the same
state. Process completion never closes a mission: only re-observed evidence does.
"""
from __future__ import annotations

import os

import dataclasses
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import fnmatch
import hashlib
import json
import math
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from jsonschema import Draft202012Validator, FormatChecker

from greg.authority import RECEIPT_LIST_LIMIT, ActionOutcome, AuthorityOffice, text_bytes
from greg.background import BACKGROUND_CAPABILITIES, BuildHandedOff
from greg.capabilities import CapabilityError, InvocationContext, ROUTES
from greg.genesis import is_capability_fault
from greg import asks, improvement, retry, routing
from greg.founder import instant
from greg.journal import Journal, fact_id, iso
from greg.lightcone import LightCone
from greg.textform import canon as _canon, stable as _stable, stable_tail as _stable_tail
from provenance.ledger import sha256_json

ROOT = Path(__file__).resolve().parents[1]
MISSION_SCHEMA = json.loads((ROOT / "contracts/greg-mission.schema.json").read_text())
TERMINAL = {"ACHIEVED", "ABANDONED", "SUPERSEDED"}
LIFECYCLE_STATES = {"ACTIVE", "PAUSED", "ABANDONED", "SUPERSEDED"}
DECISION_ANSWERS = {"approve", "reject", "reconcile_executed", "reconcile_not_executed"}
# Body._after_restore refuses a command issued before the latest restore; every reader of mission truth says so too
RESTORED_REFUSAL = "issued before this body was restored from a backup: the command path refuses it"
EPOCH = datetime.min.replace(tzinfo=timezone.utc)
# A retry-safe (read-only, idempotent) dispatch whose completion is unknown is re-attempted, but boundedly:
# at most RETRY_LIMIT consecutive unknown outcomes per strategy, the first retry at once (an interrupted read),
# later ones after an exponential backoff. Then the strategy counts as failed and the mission replans: another
# strategy, or one NO_STRATEGY ask on the founder-ask path. A non-retry-safe dispatch is never retried blindly.
RETRY_LIMIT = 3
RETRY_BACKOFF_SECONDS = 60


def retry_delay(streak: int) -> int:
    """Seconds to wait before re-attempting after ``streak`` consecutive unknown outcomes (1-based)."""
    return 0 if streak <= 1 else RETRY_BACKOFF_SECONDS * 2 ** (streak - 2)


# A dependency outage (section 11, behaviour 7): a dispatch REFUSED with ``failure_class`` "transient" (an organ that
# timed out or would not start, isolation the host cannot give now) says nothing about the strategy. The strategy is
# kept and retried after a growing back-off, capped, for as long as the outage lasts; an alternative runs meanwhile;
# no deficit, quarantine or NO_STRATEGY ask follows from it. Nothing ran to completion, so the retry is no blind
# re-execution of a consequence: the dependency refused before any effect was recorded.
TRANSIENT_BACKOFF_SECONDS = 60
TRANSIENT_BACKOFF_CAP = 3600


def transient_delay(streak: int) -> int:
    """Seconds before a strategy refused by ``streak`` consecutive dependency outages (1-based) is tried again."""
    return min(TRANSIENT_BACKOFF_SECONDS * 2 ** (max(streak, 1) - 1), TRANSIENT_BACKOFF_CAP)

# Asks no DECISION can close. An expired mandate is renewed only by a new signed MISSION, or ended by a
# LIFECYCLE abandon/supersede; an "approve" here changed nothing and left the mission blocked with no
# ask left to answer (review of 2026-10-14).
NOT_ANSWERABLE = {"SCOPE_RENEWAL": "an expired mandate is not renewed by a decision: sign a new MISSION with a "
                                   "new horizon (and supersede this one), or LIFECYCLE abandon it",
                  # greg/body.py hold_ask: an "approve" would lift nothing and close the ask on a still-held body
                  "CRASH_LOOP_HOLD": "a crash-loop hold is not lifted by a decision: sign BODY_RESUME (or BODY_STOP)"}


class MissionError(ValueError):
    """Malformed or conflicting mission input. Retained as data, never executed."""


def validate_mission(spec: dict) -> dict:
    errors = sorted(Draft202012Validator(MISSION_SCHEMA, format_checker=FormatChecker()).iter_errors(spec),
                    key=lambda e: list(e.path))
    if errors:
        raise MissionError(f"mission contract: {errors[0].message} at {list(errors[0].path)}")
    cone = LightCone.from_dict(spec["light_cone"])
    checks = {c["check_id"] for c in spec["success_checks"]}
    if len(checks) != len(spec["success_checks"]):
        raise MissionError("duplicate check ids")
    actions = [s["action_id"] for s in spec["strategies"]]
    if len(actions) != len(set(actions)):
        raise MissionError("duplicate strategy ids")
    for strategy in spec["strategies"]:
        unknown = set(strategy["advances"]) - checks
        if unknown:
            raise MissionError(f"strategy {strategy['action_id']} advances unknown checks {sorted(unknown)}")
        if ("capability" in strategy) == ("function" in strategy):
            raise MissionError("each strategy names exactly one of capability or function")
        requires = set(strategy.get("requires", []))
        if requires - checks:
            raise MissionError(f"strategy {strategy['action_id']} requires unknown checks {sorted(requires - checks)}")
        if requires & set(strategy["advances"]):
            raise MissionError(f"strategy {strategy['action_id']} cannot require a check it advances")
        if "declined_if" in strategy and not asks.human_work(strategy.get("function")):
            raise MissionError(f"strategy {strategy['action_id']}: declined_if applies only to a person's step "
                               "(human.* or professional.*)")
        _validate_bindings(strategy, set(actions))
        problems = retry.validate(strategy, cone.budget_usd, cone.horizon)
        if problems:
            raise MissionError("; ".join(problems))
        outside = compensation_outside(cone, strategy["compensate"]) if "compensate" in strategy else []
        if "compensate" in strategy and strategy["compensate"]["capability"] in METERED_SPEND:
            outside.append(f"{strategy['compensate']['capability']} spends money by itself, and a compensation "
                           "runs unpaid (cost 0): put that effect to the founder instead")
        if outside:
            raise MissionError(f"strategy {strategy['action_id']} compensation outside the light cone: "
                               + "; ".join(outside))
        from greg.computer import program_refusals
        refused = program_refusals(strategy)
        if refused:
            raise MissionError(f"strategy {strategy['action_id']}: " + "; ".join(refused))
        for ref in inline_refs(strategy.get("params", {})):
            source = ref.get("action_id")
            if source not in actions or source == strategy["action_id"]:
                raise MissionError(f"strategy {strategy['action_id']} consumes inline input from unknown or own "
                                   f"action {source!r}")
    _acyclic_bindings(spec["strategies"])
    _validate_appraised_handoffs(spec)
    by_id = {s["action_id"]: s for s in spec["strategies"]}
    pre = [p["action_id"] for p in spec.get("pre_approved_steps", [])]
    if len(pre) != len(set(pre)):
        raise MissionError("a step is pre-approved at most once")
    for step in spec.get("pre_approved_steps", []):
        strategy = by_id.get(step["action_id"])
        if (strategy is None or strategy.get("capability") != step["capability"]
                or strategy["target"] != step["target"] or float(strategy.get("cost_usd", 0) or 0) != 0):
            raise MissionError(f"pre-approved step {step['action_id']} must name one free strategy by its exact "
                               "capability and target")
    ladder = spec["closure"].get("ladder", [])
    for rung in ladder:
        if set(rung) - checks:
            raise MissionError("ladder rung names unknown checks")
    if spec["closure"]["kind"] == "bounded" and ladder:
        raise MissionError("bounded missions close on their checks; ladders are for infinite missions")
    functions = [c["function"] for c in spec.get("capability_specs", [])]
    if len(functions) != len(set(functions)):
        raise MissionError("duplicate capability_specs functions")
    if sum(c["build_budget_usd"] for c in spec.get("capability_specs", [])) > cone.budget_usd + 1e-9:
        raise MissionError("capability build budgets exceed the mission budget")
    del cone
    return spec


def compensation_outside(cone: LightCone, compensate: dict, consequence_class: str = "read_only") -> list[str]:
    """Why a signed compensating action falls outside its mission's light cone (empty = inside).

    Judged at signing, so not against the horizon: compensation runs after the mission ends, and the
    Gate re-checks the whole cone when it runs (outside it, the founder decides an exact-scope APPROVAL)."""
    return cone.admits(capability=compensate["capability"], target=compensate["target"],
                       consequence_class=consequence_class, cost_usd=0.0, at=EPOCH)


def pre_approved(spec: dict, strategy: dict, manifest) -> bool:
    """Whether the founder-signed mission pre-approves exactly this strategy as resolved to ``manifest``:
    its own action id, capability, target and consequence class, at no cost (greg/sop.py runs)."""
    return float(strategy.get("cost_usd", 0) or 0) == 0 and any(
        p["action_id"] == strategy["action_id"] and p["capability"] == manifest.capability_id
        and p["target"] == strategy["target"] and p["consequence_class"] == manifest.consequence_class
        for p in spec.get("pre_approved_steps", []))


BIND_TYPES = {"string": (str,), "number": (int, float), "integer": (int,), "boolean": (bool,),
              "object": (dict,), "array": (list,)}
DEFAULT_BIND_BYTES = 16 * 1024
RECEIPT_BIND_MAX = 64 * 1024                 # the most a value kept in a receipt may carry
DEFAULT_ARTIFACT_BIND_BYTES = 1024 * 1024    # the artifact route (by: artifact): the cognition request ceiling


def exact_reach(capability_id: str, params: dict) -> dict:
    """What approving this exact scope lets the capability touch, shown before the founder answers. The approval is
    bound to the scope digest of these params; this makes the same params readable. Credentials by handle only."""
    if capability_id != "mcp.act":
        return {}
    from urllib.parse import urlsplit
    from greg.mcp_tools import reach_problem
    problem = reach_problem(params)
    if problem is not None:       # a malformed scope is shown as such, never parsed into a misleading reach
        return {"tool": f"{params.get('server')}.{params.get('tool')}" if isinstance(params, dict) else None,
                "malformed": problem}
    hosts = params.get("hosts") or ([urlsplit(str(params["url"])).hostname] if params.get("url") else [])
    credentials = [str(v) for v in (params.get("secrets") or {}).values()] + \
                  [f"{v} (as a file)" for v in (params.get("secret_files") or {}).values()] + \
                  ([str(params["bearer"])] if params.get("bearer") else [])
    return {"tool": f"{params.get('server')}.{params.get('tool')}",
            **({"remote_server": str(params["url"])} if params.get("url") else {}),
            "may_write": list(params.get("writable") or []) or "nothing",
            "may_reach": [f"{h}:443 through the relay" for h in hosts] or "no network",
            "credentials": sorted(credentials) or "none"}


PARAMS_SHOWN = 500     # characters of an APPROVAL's params its ask keeps for the founder to read


def params_view(params) -> dict:
    """What an APPROVAL shows of the params its scope digest binds (AuthorityOffice.scope_digest): their canonical
    JSON, the exact text ``sha256_json`` hashes (ASCII, so an invisible or look-alike character shows as an escape),
    cut to PARAMS_SHOWN characters, with the length and sha256 of the whole. Display only: no authority path reads
    it, and the approval stays bound to the scope digest."""
    text = json.dumps(params, sort_keys=True, separators=(",", ":"), default=str)
    return {"json": text[:PARAMS_SHOWN], "length": len(text), "sha256": sha256_json(params)}


# Capabilities whose network access runs behind the body's #26 relay when the body confines egress. A capability
# that decides its own confinement from ``ctx.egress`` (the organ exchange runs its organs with no network at all)
# must be listed, or a confined body hands it None and it runs with the body's network.
CONFINED_EGRESS = frozenset({"http.get", "github.pulls", "brief.engineering", "browser.render",
                             "browser.session", "worker.commission", "worker.team", "daleobanks.verify", "daleobanks.publish",
                             "venture.assess", "mcp.act", "organs.exchange"})


class StopRequested(Exception):
    """A stop arrived inside a mission's step; caught by MissionEngine.tick, never recorded as a failure."""


class Unbound(Exception):
    """A bound input is not available yet (or no longer matches its declared type)."""


class CorrectionHold(Unbound):
    """A bound input is an output an evidence correction holds (greg/corrections.py ``consumption_hold``)."""

    def __init__(self, hold: dict):
        from greg.corrections import hold_text
        super().__init__(hold_text(hold))
        self.hold = hold


# Producers whose output has an independent appraiser: producer capability -> (appraiser capability, the
# appraiser's sensor param naming the instance, the producer output field naming it, the accepting verdict).
# A typed handoff consumes such an output only after the mission observed that appraisal accept it.
APPRAISED_PRODUCERS = {"worker.commission": ("worker.appraise", "order", "work_order", "ACCEPTED"),
                       # a team (greg/teams.py): one appraisal per member work order, every one of them ACCEPTED
                       "worker.team": ("worker.appraise", "order", "members", "ACCEPTED")}


def appraised_instances(capability: str | None, *, params: dict | None = None, output=None) -> list:
    """The instances an appraised producer's output must have accepted before any of it is consumed: the one work
    order of a commission, or every member work order of a team. From the signed params (validation) or from the
    retained receipt's output (the hold). Empty when nothing names an instance: the hold then refuses the handoff."""
    rule = APPRAISED_PRODUCERS.get(capability)
    if rule is None:
        return []
    _, key, field, _ = rule
    if capability == "worker.team":
        if output is not None:
            members = output.get(field) if isinstance(output, dict) else None
            return sorted(members) if isinstance(members, dict) else []
        return sorted(str((m.get("order") or {}).get(key)) for m in (params or {}).get("members") or []
                      if isinstance(m, dict))
    if output is not None:
        value = output.get(field) if isinstance(output, dict) else None
        return [value] if value is not None else []
    return [(params or {}).get(key)]


def inline_refs(params) -> list[dict]:
    """Every inline ``$from_action`` reference in a strategy's params (greg/pipeline.py syntax)."""
    found = []
    if isinstance(params, dict):
        ref = params.get("$from_action")
        if isinstance(ref, dict):
            found.append(ref)
        for key, value in params.items():
            if key != "$from_action":
                found += inline_refs(value)
    elif isinstance(params, list):
        for value in params:
            found += inline_refs(value)
    return found


def handoff_producers(strategy: dict) -> set:
    """The strategies whose output this strategy consumes through a typed handoff (bind or inline)."""
    return ({e["from"]["action_id"] for e in strategy.get("bind", []) if "action_id" in e["from"]}
            | {r.get("action_id") for r in inline_refs(strategy.get("params", {}))})


def _validate_appraised_handoffs(spec: dict):
    """A handoff from a producer that has an independent appraiser needs that appraisal in the mission:
    otherwise nothing could ever accept the output, and the consumer would only ever wait."""
    strategies = {s["action_id"]: s for s in spec["strategies"]}
    for consumer in spec["strategies"]:
        for producer in sorted(handoff_producers(consumer) & set(strategies)):
            rule = APPRAISED_PRODUCERS.get(strategies[producer].get("capability"))
            if rule is None:
                continue
            appraiser, key, _, _ = rule
            for instance in appraised_instances(strategies[producer].get("capability"),
                                                params=strategies[producer].get("params", {})):
                if not any(c["sensor"].get("capability") == appraiser
                           and (c["sensor"].get("params") or {}).get(key) == instance for c in spec["success_checks"]):
                    raise MissionError(f"strategy {consumer['action_id']} consumes {producer}'s output, which has no "
                                       f"independent appraisal ({appraiser} of {key} {instance!r}) in this mission")


def protected_param(path: str) -> str | None:
    """The protected key on ``path`` (greg/pipeline.py PROTECTED: budget, provider, scope, credentials, ...),
    if any. A typed handoff substitutes data only; it never sets authority, budget or execution scope."""
    from greg.pipeline import PROTECTED
    return next((part for part in str(path).split(".") if part in PROTECTED), None)


def _validate_bindings(strategy: dict, actions: set):
    seen = set()
    for edge in strategy.get("bind", []):
        if "check_id" in edge["from"]:
            # Only a check this strategy requires: the gate guarantees it was observed passing,
            # so the bound value is exactly the evidence that satisfied the precondition.
            if edge["from"]["check_id"] not in strategy.get("requires", []):
                raise MissionError(f"strategy {strategy['action_id']} binds from check "
                                   f"{edge['from']['check_id']!r}, which it does not require")
        else:
            source = edge["from"]["action_id"]
            if source not in actions or source == strategy["action_id"]:
                raise MissionError(f"strategy {strategy['action_id']} binds from unknown or own action {source!r}")
        if protected_param(edge["param"]):
            raise MissionError(f"strategy {strategy['action_id']} binds {edge['param']}: {protected_param(edge['param'])!r} "
                               "is protected (budget, provider, scope or credentials stay founder-signed literals)")
        if edge["param"] in seen:
            raise MissionError(f"strategy {strategy['action_id']} binds {edge['param']} twice")
        seen.add(edge["param"])
        try:
            _path(strategy.get("params", {}), edge["param"])
        except KeyError:
            pass
        else:
            raise MissionError(f"strategy {strategy['action_id']} binds {edge['param']}, which is also signed "
                               "statically; one source per param")
        if edge.get("by") != "artifact" and edge.get("max_bytes", 0) > RECEIPT_BIND_MAX:
            raise MissionError(f"strategy {strategy['action_id']} binds {edge['param']} with max_bytes over "
                               f"{RECEIPT_BIND_MAX}: a value that large comes only by artifact")
        template = edge.get("template")
        if template is not None and template.count("{value}") != 1:
            raise MissionError("a binding template needs exactly one {value} placeholder")
        if template is not None and edge["type"] != "string" and edge.get("render") != "json":
            raise MissionError("a templated binding renders text: declare type string or render json")


def _acyclic_bindings(strategies: list):
    edges = {s["action_id"]: handoff_producers(s) for s in strategies}   # signed bind and inline $from_action
    state = {}

    def visit(node):
        if state.get(node) == 1:
            raise MissionError(f"binding cycle through {node}")
        if state.get(node) == 2:
            return
        state[node] = 1
        for parent in edges.get(node, ()):
            visit(parent)
        state[node] = 2

    for node in edges:
        visit(node)


def _path(params: dict, path: str):
    node = params
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            raise KeyError(path)
        node = node[part]
    return node


def _set_path(params: dict, path: str, value):
    parts = path.split(".")
    node = params
    for part in parts[:-1]:
        node = node.setdefault(part, {})
        if not isinstance(node, dict):
            raise Unbound(f"param {path} crosses a non-object")
    node[parts[-1]] = value


def artifact_output(result: dict, artifact_root, *, source: str = "source"):
    """The whole output behind a receipt ``result`` whose output the receipt bound cut, or None when the receipt
    kept it whole (no ``output_artifact``). Read only by the address the ledger recorded, re-hashed on read, and
    checked to cut to exactly the output the receipt kept. Anything else raises Unbound: never a prefix."""
    record = result.get("output_artifact")
    if record is None:
        return None
    if not isinstance(record, dict) or not record.get("address"):
        why = record.get("unavailable") if isinstance(record, dict) else None
        raise Unbound(f"{source}'s whole output was not kept: {why or 'no artifact address'}")
    if artifact_root is None:
        raise Unbound(f"{source}'s whole output is in an artifact store this engine cannot read")
    from greg.authority import bounded, output_store
    from greg.capabilities import CapabilityError
    try:
        whole = json.loads(output_store(artifact_root).read(record["address"]).decode())
    except CapabilityError as exc:
        raise Unbound(f"{source}'s whole output {record['address'][:19]} cannot be used: {exc}") from None
    except ValueError:
        raise Unbound(f"{source}'s whole output {record['address'][:19]} is not the JSON it was kept as") from None
    if bounded(whole) != result.get("output"):
        raise Unbound(f"{source}'s artifact {record['address'][:19]} is not the output its receipt kept")
    return whole


def bound_value(edge: dict, output, whole=None, *, recorded_cut: bool = True):
    """The typed, size-bounded value one edge carries from a receipt's output. ``whole``: the receipt's whole
    output read back from the artifact store (``artifact_output``), used only by an edge that opted in with
    ``by: artifact``; every other edge reads the kept output and refuses a cut value. ``recorded_cut``: whether the
    receipt recorded cutting its output (``output_artifact``), see ``_raw_field``."""
    source = edge["from"].get("action_id") or "check " + str(edge["from"].get("check_id"))
    by_artifact = edge.get("by") == "artifact"
    from_whole = by_artifact and whole is not None   # re-hashed against the receipt's recorded address
    try:
        value = _raw_field(whole if from_whole else output, edge["from"]["field"], recorded_cut=recorded_cut)
    except KeyError:
        raise Unbound(f"{source} output has no {edge['from']['field']}") from None
    except LookupError as exc:
        raise Unbound(f"{source}: {exc}") from None
    if not from_whole and _cut(value):
        # the receipt kept a prefix; binding it would hand the next action part of a value as if it were whole
        raise Unbound(f"{source}.{edge['from']['field']} was kept as its first {len(value['prefix'])} of "
                      f"{value['length']} characters; a prefix is not bound as the whole value")
    held = None if from_whole else _held_back(value)
    if held:
        # a cut string or a list at the item limit inside the value: binding it would hand the next action a
        # wrapper or a shortened list in place of the whole (#201 review, 5b)
        raise Unbound(f"{source}.{edge['from']['field']} {held}; a part is not bound as the whole value")
    kinds = BIND_TYPES[edge["type"]]
    if not isinstance(value, kinds) or (edge["type"] in ("number", "integer") and isinstance(value, bool)):
        raise Unbound(f"{source}.{edge['from']['field']} is not {edge['type']}")
    if edge.get("render") == "json":
        value = json.dumps(value, sort_keys=True, indent=1, ensure_ascii=False)
    if edge.get("template") is not None:
        value = edge["template"].replace("{value}", value if isinstance(value, str) else json.dumps(value))
    size = len(json.dumps(value, ensure_ascii=False).encode())
    limit = edge.get("max_bytes", DEFAULT_ARTIFACT_BIND_BYTES if by_artifact else DEFAULT_BIND_BYTES)
    if size > limit:
        raise Unbound(f"bound value of {size} bytes exceeds {limit}")
    return value


# Capabilities whose own adapter measures provider spend (not a worker's self-claim):
# capability -> field of the adapter output holding the provider-reported USD.
# Producers whose output reports an interrupted worker as status UNCERTAIN (reconciled, never booked as done).
WORKER_PRODUCERS = ("worker.commission", "worker.team")

METERED_SPEND = {"worker.commission": "worker.cost_usd", "worker.team": "team.spent_usd"}

# ``mission.compensated`` statuses after which nothing is owed for the effect: undone through the Gate (DONE), or
# decided by the founder (their answer to its COMPENSATION ask, or their rejection of the compensating action).
# Any other status (REFUSED, UNAVAILABLE, UNCERTAIN) is a signed compensation that did not complete, and the
# founder is asked about the effect.
COMPENSATION_SETTLED = ("DONE", "FOUNDER_DECIDED", "DECLINED")


def compensation_attempt(action_id: str, original_receipt) -> str:
    """The attempt a compensation's one Gate proposal is derived from, with its exact scope: the strategy it undoes
    and the receipt of the effect. The dispatch and the lookup of what the Gate kept for it name it by this one
    function, so they cannot name two proposals."""
    return f"compensate:{action_id}:{original_receipt}"


def reconciliation_terms(capability: str | None, reserved: float, output=None) -> tuple[str, dict]:
    """What every RECONCILIATION ask tells the founder before they answer: what to do, and what each answer books.
    A metered capability's provider may have spent while it ran, so "not executed" does not release its cap.
    ``output`` is the interrupted run's collected output, when it left a receipt: the figures are the ones the
    settlement books (``reconciled_booking``), so an overspend it reported is in the question, not only in the books."""
    metered = capability in METERED_SPEND
    books = {a: reconciled_booking(capability, a, reserved, output) for a in ("reconcile_executed",
                                                                              "reconcile_not_executed")}
    over = books["reconcile_executed"]
    recommendation = "inspect the retained evidence, then state whether it executed"
    if metered and over["overspend_usd"] is not None:
        recommendation += (f". {capability} is metered and its interrupted run reported ${over['cost_usd']:.2f}, over its "
                           f"signed cap of ${reserved:.2f}: either answer books ${over['cost_usd']:.2f} as spent; 'not "
                           "executed' settles only whether its effect happened, and a new run spends again")
    elif metered:
        recommendation += (f". {capability} is metered: its provider may have spent while it ran, so either answer "
                           f"books ${reserved:.2f}, its signed cap, as spent; 'not executed' settles only whether its "
                           "effect happened, and a new run spends again")
    return recommendation, {answer: booking["cost_usd"] for answer, booking in books.items()}


def metered_spend(capability_id: str, output, cap_usd: float) -> dict:
    """What a DONE action books against the mission budget.

    The signed cap stays the authorization ceiling. Where GREG's adapter measured the
    provider's spend, that measurement is booked; an absent, malformed, negative or
    over-cap report books the cap (conservative), and the basis says which happened."""
    cap = float(cap_usd)
    field_path = METERED_SPEND.get(capability_id)
    reported = None
    if field_path is not None and isinstance(output, dict):
        try:
            reported = _field(output, field_path)
        except LookupError:            # KeyError included
            reported = None
    if isinstance(reported, bool) or not isinstance(reported, (int, float)) or reported != reported:
        return {"cost_usd": cap, "cost_cap_usd": cap, "spend_basis": "signed_cap" if field_path is None
                else "signed_cap: provider spend not reported", "provider_reported_usd": None}
    if reported < 0:
        return {"cost_usd": cap, "cost_cap_usd": cap, "provider_reported_usd": float(reported),
                "spend_basis": "signed_cap: provider report outside [0, cap]"}
    if reported > cap + 1e-9:     # spent more than signed: the actual spend is booked, never the cap in its place
        return {"cost_usd": round(float(reported), 6), "cost_cap_usd": cap, "provider_reported_usd": float(reported),
                "overspend_usd": round(float(reported) - cap, 6),
                "spend_basis": "provider_reported: over the signed cap"}
    return {"cost_usd": round(float(reported), 6), "cost_cap_usd": cap, "provider_reported_usd": float(reported),
            "spend_basis": "provider_reported"}


def reconciled_booking(capability: str | None, answer: str, worst: float, output=None) -> dict:
    """What the founder's reconciliation answer books for one UNCERTAIN dispatch, as the engine records it and the
    separate appraiser re-derives it (acceptance H.G4).

    "Executed" books the signed cap (its spend was never measured). "Not executed" settles the effect, not the
    money: a metered capability (a paid worker) may have spent while its provider ran, so it books the cap too;
    any other capability releases it. ``output`` is a receipted interrupt's collected output: its provider report
    is stated, and one over the cap is booked as reported, with the overspend (never below what the provider said
    it spent, as ``metered_spend`` books a DONE run; merge review of e410977), so the budget bounds a retry."""
    worst = float(worst)
    booked = answer == "reconcile_executed" or capability in METERED_SPEND
    reported = metered_spend(capability, output, worst)["provider_reported_usd"] \
        if output is not None and capability in METERED_SPEND else None
    out = {"booked": booked, "provider_reported_usd": reported, "cost_usd": worst if booked else 0.0,
           "overspend_usd": None}
    if booked and reported is not None and reported > worst + 1e-9:
        out.update(cost_usd=round(float(reported), 6), overspend_usd=round(float(reported) - worst, 6))
    return out


def disagreement(output) -> dict | None:
    """The views behind a composition that reported CONFLICT, kept side by side for the founder: which question,
    which method said what (a digest and a short preview of each output), and the dissent. Nothing is ranked."""
    meta = output.get("metaconsensus") if isinstance(output, dict) else None
    if not isinstance(meta, dict) or meta.get("state") != "CONFLICT":
        return None
    questions = {(q.get("problem_id"), q.get("epistemic_class")) for q in meta.get("conflicting_questions") or []}
    views = [{"problem_id": r.get("problem_id"), "method": r.get("method"), "receipt_id": r.get("receipt_id"),
              "output_digest": sha256_json(r.get("output")), "output_preview": json.dumps(r.get("output"),
                                                                                         default=str)[:160]}
             for r in output.get("receipts") or [] if isinstance(r, dict)
             and (r.get("problem_id"), r.get("epistemic_class")) in questions]
    return {"questions": sorted(f"{p}" for p, _ in questions), "views": views,
            "dissent": [str(d)[:200] for d in meta.get("dissent") or []][:4], "vote_taken": False}


def signed_cost(spec: dict, action_id: str) -> float:
    """The cost Alfonso signed for one strategy: its spend cap, hence the worst case of one dispatch of it."""
    strategy = next((s for s in spec["strategies"] if s["action_id"] == action_id), None)
    return float(strategy.get("cost_usd", 0.0)) if strategy else 0.0


# authority.bounded keeps receipts small: a long string becomes its first RECEIPT_TEXT_LIMIT characters plus
# its digest and length, and a list keeps its first RECEIPT_LIST_LIMIT items with no marker at all (receipts
# written before this change included). A predicate reads only what was kept, so it decides only what the kept
# part can prove; everything else is INSUFFICIENT, never FALSE or TRUE. ``judge_receipt`` then decides an
# INSUFFICIENT check over the whole output the receipt kept beside it (authority.keep_output), when it kept one.
TRUE, FALSE, INSUFFICIENT = "TRUE", "FALSE", "INSUFFICIENT"
INSUFFICIENT_EVIDENCE = "insufficient evidence: "


def _cut(value) -> dict | None:
    """The bounded form of a long string as authority.bounded writes it, or None for a whole value."""
    if isinstance(value, dict) and value.get("truncated") is True \
            and set(value) == {"prefix", "truncated", "sha256", "length"} and isinstance(value["prefix"], str) \
            and isinstance(value["length"], int) and value["length"] > len(value["prefix"]):
        return value
    return None


def _cut_equals(cut: dict, expected) -> bool | None:
    """Whether the whole string a receipt kept as ``cut`` is the text ``expected``: True by digest and length, False
    when they differ within the kept part (or ``expected`` is no string), None otherwise, since two strings with
    different code points can still be one text and the rest was not kept."""
    if not isinstance(expected, str):
        return False
    if len(expected) == cut["length"] and hashlib.sha256(text_bytes(expected)).hexdigest() == cut["sha256"]:
        return True
    return None if _canon(expected).startswith(_canon(_stable(cut["prefix"]))) else False


def _non_finite(value) -> bool:
    """The receipt's stand-in for a number that is not finite (authority.bounded)."""
    from greg.authority import NON_FINITE
    return isinstance(value, dict) and set(value) == {"non_finite"} and value["non_finite"] in NON_FINITE


def _held_back(value) -> str | None:
    """Why a value the receipt did not keep whole cannot stand for the whole, or None. It looks at every depth:
    a member kept as a prefix, a list kept to its first RECEIPT_LIST_LIMIT items, or a number kept as a marker."""
    if _cut(value):
        return "holds a member kept as a prefix"
    if _non_finite(value) or (isinstance(value, float) and value != value):
        return "holds a number that is not finite"
    if isinstance(value, list):
        if len(value) == RECEIPT_LIST_LIMIT:
            return f"is a list at the receipt's {RECEIPT_LIST_LIMIT}-item limit"
        members = value
    elif isinstance(value, dict):
        members = value.values()
    else:
        return None
    return next((why for why in map(_held_back, members) if why), None)


def _raw_field(output, path: str, *, whole: bool = False, recorded_cut: bool = True):
    """``recorded_cut``: the receipt recorded cutting this output (it carries ``output_artifact``). Only such a
    receipt made records of cut strings; in one that recorded no cut, a value shaped like one is the sensor's own data
    (pipeline.inspect returns another receipt's record), and its digest, length and flag are read as they are."""
    value = output
    for part in path.split(".") if path else []:
        if not whole and _cut(value) and (recorded_cut or part == "prefix"):
            # the receipt's own record of a string it kept as a prefix: its parts describe the cut, not the output,
            # and its prefix read as a whole string would decide what the receipt did not keep (review of #196, J9).
            # A prefix is never a whole string, whoever kept it; the record's other parts are refused only in a
            # receipt that recorded a cut (review of #209, APR-1: a pipeline.inspect check on value.sha256)
            raise LookupError(f"{path} steps into a value the receipt kept only as a prefix")
        if isinstance(value, dict):
            value = _member(value, part, path)
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        elif isinstance(value, list) and part.isdigit() and len(value) == RECEIPT_LIST_LIMIT:
            raise LookupError(f"item {part} of {path} lies past the {RECEIPT_LIST_LIMIT} items a receipt keeps")
        else:
            raise KeyError(path)
    return value


def _member(mapping: dict, part: str, path: str):
    """The value under the key of ``mapping`` that spells ``part``, in whichever normalization form either is written
    (a key from external JSON arrives in either): KeyError when no key does, LookupError when two keys spell it, since
    which of them the path means is unknown (review of #228, 3: ``exists`` used to depend on the key's form)."""
    wanted = _canon(part)
    keys = [key for key in mapping if isinstance(key, str) and _canon(key) == wanted]
    if not keys:
        raise KeyError(path)
    if len(keys) > 1:
        raise LookupError(f"{path}: {len(keys)} keys spell {part!r} in different normalization forms")
    return mapping[keys[0]]


def _field(output, path: str):
    value = _raw_field(output, path)
    cut = _cut(value)
    return cut["prefix"] if cut else value


# A Competency Compiler receipt (greg.cognition.compiler.SCHEMA, any version), and the states in which its
# ``result`` is an answer: ANSWERED; WORLD_UNVERIFIED, the conditional answer of a high-consequence question (the
# same state without a result is an abstention the executed method passed up); HUMAN_JUDGMENT_RECORDED, the
# founder's signed decision. REFUTED is a negative result and PLANNED is the whole of what ``execute: false`` asked
# for, so neither abstained. In every other state (ABSTAIN, UNKNOWN, CAPABILITY_DEFICIT, PROHIBITED,
# HUMAN_JUDGMENT_REQUIRED, FORMALIZATION_INCOMPLETE, a composition's STAGE_ABSTAINED and the rest) nothing answered.
COMPILATION = "greg-competency-compilation/"
COMPILE_ANSWERS = ("ANSWERED", "WORLD_UNVERIFIED", "HUMAN_JUDGMENT_RECORDED")
COMPILE_DECIDED = ("REFUTED", "PLANNED")


def unanswered(output) -> str | None:
    """Why a cognitive sensor receipt carries no answer; None when it answered or refuted.

    A receipt that abstained (budget exhausted, timeout, capability deficit, evidence
    expired, no quorum...) did not measure the world. Reading its missing field as a
    negative observation would book the world as unchanged and blame the strategy.
    REFUTED is a real negative result and stays one.

    Two receipt shapes reach a check through ``cognition.solve``, and each is read by its own typed fields: a
    cortex receipt by ``abstention_state``, a Competency Compiler receipt by ``schema``, ``state`` and ``result``.
    The compile receipt has no ``abstention_state``; read by that key alone it always looked answered, so a
    question the host stopped was recorded as a measured failure."""
    if not isinstance(output, dict):
        return None
    if isinstance(output.get("schema"), str) and output["schema"].startswith(COMPILATION):
        state = output.get("state")
        if state in COMPILE_DECIDED or (state in COMPILE_ANSWERS and output.get("result") is not None):
            return None
        return str(state) if isinstance(state, str) and state else "NO_STATE"
    if "abstention_state" not in output:
        return None
    if output.get("abstention_state") in ("NONE", "REFUTED"):
        return None
    return str(output.get("reason_code") or output.get("abstention_state"))


# The fields of a cognitive receipt that hold its answer, by shape. A compile receipt answers in ``result``, with
# the confidence of that result (``confidence_type``) and the executed method's own receipt (``selected_receipt``);
# a cortex receipt answers in ``output``, with its proof (``proof_type``, ``proof_artifact``) and ``uncertainty``.
# Every other field describes the receipt itself: its state (``state``, ``abstention_state``, ``reason_code``),
# why it holds no answer (``host_stop``, ``capability_deficit``, ``missing_information``) and what it did not do
# (``authority_created``). An empty path names the whole receipt, answer included.
ANSWER_FIELDS = {"compile": ("result", "confidence_type", "selected_receipt"),
                 "cortex": ("output", "proof_type", "proof_artifact", "uncertainty")}


def reads_answer(output, path: str) -> bool:
    """Whether a predicate's field reads the answer of a cognitive receipt, not the receipt's own state.

    Asked only of a receipt ``unanswered`` says carries no answer. On such a receipt a predicate about the answer
    reads nothing: ``absent result.counterexample`` is satisfied by a receipt with no result at all, and the
    mission closed ACHIEVED, appraised VERIFIED, on a question the Mind declined (review of 1c4a758c, N1). That
    reading is unmeasured on either side of its predicate. A predicate about the receipt's own state (``state``
    equals PROHIBITED: "the Mind refuses this act") reads what the receipt says and is judged as it is."""
    if not isinstance(output, dict) or not path:
        return True
    shape = "compile" if isinstance(output.get("schema"), str) and output["schema"].startswith(COMPILATION) \
        else "cortex"
    return _canon(path.split(".", 1)[0]) in {_canon(name) for name in ANSWER_FIELDS[shape]}


HOST_STOP_CLASSES = ("transient", "budget_exceeded", "executor_error")
# The reason codes a cortex receipt (the direct route: an operation or a cortex problem, with no compilation around
# it) carries for a stop the host or a resource ceiling made: its solver or worker timed out or overran the
# enclosing deadline (TIMEOUT), or its compute budget ran out (BUDGET_EXHAUSTED). The compile route reads the same
# two codes from the executed method's receipt (``compiler._host_stop``).
CORTEX_STOP_CODES = {"TIMEOUT": "transient", "BUDGET_EXHAUSTED": "budget_exceeded"}


def host_stop(output) -> str | None:
    """The failure class of the stop a cognitive receipt names when it carries no answer; None otherwise.

    A Competency Compiler receipt says in a typed field (``host_stop``) that a worker timed out, exited abnormally
    or could not be launched, or that the compute budget ran out, before any method answered. A cortex receipt on
    the direct route has no such field; it says so in its own typed ``reason_code`` (``CORTEX_STOP_CODES``). Such
    a reading establishes nothing in either direction: it is no failure of its check, and no success whatever its
    predicate. Whether a receipt carries an answer is ``unanswered``'s reading alone; this adds only the receipt's
    own word on why it does not."""
    if not unanswered(output):
        return None
    stop = output.get("host_stop")
    if isinstance(stop, dict) and stop.get("failure_class") in HOST_STOP_CLASSES:
        return stop["failure_class"]
    if "abstention_state" in output and "host_stop" not in output:
        return CORTEX_STOP_CODES.get(output.get("reason_code"))
    return None


def blames_strategy(reason: str) -> bool:
    """Whether a failed-strategy reason is evidence against the strategy's capability.

    Only "executed, re-observed, and the world measurably did not change" is. A re-observation
    that did not measure the world (a failed sensor call or an abstaining cognitive receipt,
    both recorded as "sensor ...") says nothing about the strategy's effect."""
    return reason.startswith("executed but ") and ": sensor " not in reason


def reconciled(action: dict) -> bool:
    """Whether a DONE record is the founder's reconciliation of an uncertain dispatch, not a receipted run
    (either lineage's record shape)."""
    return action.get("route") == "founder_reconciliation" or "reconciles" in action or any(
        str(r).startswith("founder reconciliation") for r in action.get("reasons", []))


def measured(observation: dict) -> bool:
    """Whether a recorded observation measured the world. The engine records a read that did not (the sensor
    call refused or failed, the host stopped it, or the receipt abstained) with a "sensor ..." detail, the
    marker its SENSOR_RETRY path and ``blames_strategy`` read; a predicate's own detail never starts so."""
    return not str(observation.get("detail", "")).startswith("sensor ")


def judge(predicate: dict, output, *, whole: bool = False, recorded_cut: bool = True) -> tuple[str, str]:
    """TRUE, FALSE or INSUFFICIENT: what the retained output proves about one predicate.

    A whole value is judged as before. From a kept prefix (a long string, or a list at the receipt's item limit)
    only monotone facts follow: a phrase or item found in the prefix is in the whole (contains TRUE, not_contains
    FALSE), and a long string's equality is decided by its digest and length. A miss proves nothing. An output
    that declares itself incomplete (``"complete": false``, e.g. a PDF page with no text layer) gets the same
    treatment for every field: more data could only add to it, unless the output names that field in
    ``"decided"`` (e.g. ``document.text``'s ``found`` once a phrase is found): a field so named, holding a value,
    is judged whole. ``decided`` vouches for fields of an incomplete output only, never for a cut list.

    ``whole``: the output is an action's complete output, never cut by a receipt (read back from the artifact store):
    a dict shaped like a receipt's prefix record is data, not a cut. A list of exactly RECEIPT_LIST_LIMIT items still
    decides only what more items could not undo, in every mode: a capability may cut its own list there without
    saying so, and the appraiser's fresh re-reading must reach the verdict the engine reached. The capability's own
    ``complete: false`` limits it too. A signed value of a type the operation does not apply to fails it."""
    op = predicate["op"]
    path = predicate.get("field", "")
    # an incomplete output states its own completeness in full (#201 review, 6); every other verdict on it keeps only
    # what more data could not undo, unless the output names the field in ``decided`` (review of #196, J8: the cut
    # string and the missing field used to be judged before this was asked)
    declared, vouched, cut_sides = _declared(output, path)
    why = _why_incomplete(output, path) if declared else None
    incomplete = "the capability reported its observation incomplete" + (f": {why}" if why else "")
    try:
        value = _raw_field(output, path, whole=whole, recorded_cut=recorded_cut)
    except KeyError:
        if declared:       # a field the observation has not reached yet is not an absent field
            return INSUFFICIENT, f"field {path!r} absent; {incomplete}"
        gone = "; the path does not exist" if isinstance(output, dict) and output.get("exists") is False else ""
        return (TRUE if op == "absent" else FALSE), f"field {path!r} absent{gone}"
    except LookupError as exc:
        return INSUFFICIENT, str(exc)
    expected = predicate.get("value")
    if op == "exists":
        return TRUE, "present"
    if op == "absent":
        return FALSE, "present"
    if (not whole and _non_finite(value)) or (isinstance(value, float) and value != value):
        # NaN, or a number the receipt kept as a marker: no reading of a number (review of #196, J6)
        return INSUFFICIENT, f"field {path!r} holds a number that is not finite"
    cut = None if whole else _cut(value)
    if cut:
        text, length = cut["prefix"], cut["length"]
        kept = f"first {len(text)} of {length} characters kept"
        if op in ("contains", "not_contains") and not isinstance(expected, str):
            # a type the operation does not apply to fails it, as over the whole text; it used to crash the tick
            # once the whole was read from the store (review of #209)
            verdict, detail = FALSE, f"{op} {expected!r:.60}: not a string, so no part of a text"
        elif op in ("contains", "not_contains"):
            # only the part of the prefix no continuation can renormalize: a phrase whose last letter the rest gives
            # an accent is not in the whole (``_stable``). A text the capability says it kept as its end (stderr's
            # last bytes) loses its leading marks too: they may belong to a letter it did not keep (review of #228, 1)
            probe = _stable(text)
            if "start" in cut_sides and not vouched:
                probe = _stable_tail(probe)
            if _canon(expected) in _canon(probe):
                return (TRUE if op == "contains" else FALSE), f"{expected!r:.60} found in the kept prefix"
            return INSUFFICIENT, f"{op} {expected!r:.60}: not in the {kept}; the rest was not retained"
        elif op == "equals":
            same = _cut_equals(cut, expected)
            if same is None:
                return INSUFFICIENT, (f"equals {expected!r:.60}: agrees with the {kept} and differs from the digest in "
                                      "code points, which another normalization form of the same text would")
            verdict, detail = (TRUE if same else FALSE), f"equals {expected!r:.60} by digest of all {length} characters"
        elif op == "count_gte" and _number(expected):
            verdict, detail = (TRUE if length >= expected else FALSE), f"len {length} >= {expected}"
        elif op in ("gte", "lte", "count_gte"):
            verdict, detail = FALSE, "not numeric"
        else:
            raise MissionError(f"unknown predicate op {op!r}")
        if declared and not vouched and not (op == "count_gte" and verdict == TRUE):
            return INSUFFICIENT, f"{detail}; {incomplete}"
        return verdict, detail
    # A list of exactly RECEIPT_LIST_LIMIT items may have been cut there, by the receipt or by the capability itself
    # (fs.list cuts its own listing there without saying so), so in every mode it decides only what more items could
    # not undo. Before, a whole read from the store took it as all of it while the appraiser's fresh re-reading did
    # not, and the same list closed or stayed open by the length of an unrelated field (review of #209, F1).
    partial = isinstance(value, list) and len(value) == RECEIPT_LIST_LIMIT
    if op == "equals":
        # decided only by what the receipt kept whole: a member kept as a prefix compares by digest and length, and a
        # list at the limit by its kept items, at every depth (review of #209: a cut below the value's own members
        # used to be compared as its wrapper, a wrong FALSE and a wrong TRUE)
        same = _compare(value, expected, whole)
        verdict, detail = (INSUFFICIENT if same is None else TRUE if same else FALSE), \
            f"{value!r:.200} == {expected!r:.200}"
        if same is None:
            return INSUFFICIENT, f"{detail}; {_held_back(value) or 'part of it was not kept'}"
    elif op in ("contains", "not_contains") and isinstance(value, list):
        found = [_compare(v, expected, whole) for v in value]
        if True in found:
            verdict = TRUE if op == "contains" else FALSE
        elif None in found or partial:
            reason = (f"the list was kept to its first {RECEIPT_LIST_LIMIT} items" if partial
                      else "a member of the list " + (_held_back(value) or "was kept only in part"))
            return INSUFFICIENT, f"{op} {expected!r:.60}: not among the members kept whole; {reason}"
        else:
            verdict = FALSE if op == "contains" else TRUE
        detail = f"{'' if op == 'contains' else 'not '}contains {expected!r}"
    else:
        if cut_sides and not vouched and isinstance(value, str) and op in ("contains", "not_contains"):
            # a text the capability says it cut (``cut_at``: stdout at its read ceiling, a page's text, stderr's tail)
            # is searched only where no continuation at that side can renormalize it: "cafe" kept before a cut that
            # falls ahead of a combining accent is not in the whole, "café" (review of #228, 1). A text whole in an
            # output that is not (document.text's words, joined at spaces) is searched whole, as before.
            value = _stable(value) if "end" in cut_sides else value
            value = _stable_tail(value) if "start" in cut_sides else value
        verdict, detail = _judge_whole(op, value, expected)
        if partial and op == "count_gte" and verdict == FALSE and _number(expected):
            return INSUFFICIENT, f"{detail}; the list was kept to its first {RECEIPT_LIST_LIMIT} items"
    if vouched and not partial and value is not None:
        return verdict, f"{detail}; decided by the capability despite an incomplete observation"
    if declared:
        monotone = (op == "contains" and verdict == TRUE) or (op == "not_contains" and verdict == FALSE) \
            or (op == "count_gte" and verdict == TRUE)
        if not monotone:
            return INSUFFICIENT, f"{detail}; {incomplete}"
    return verdict, detail


def _why_incomplete(output, path: str) -> str | None:
    """Why the observation on the way to ``path`` is incomplete, when it says: a ``<field>_unreadable`` beside the
    field, else the ``unreadable`` or ``stopped`` reason of the nearest output that declared itself incomplete."""
    parts = path.split(".") if path else []
    node, why = output, None
    for i in range(len(parts) + 1):
        if isinstance(node, dict):
            if i == len(parts) - 1 and isinstance(node.get(f"{parts[i]}_unreadable"), str):
                return node[f"{parts[i]}_unreadable"]
            if node.get("complete") is False:
                why = next((node[k] for k in ("unreadable", "stopped") if isinstance(node.get(k), str)), why)
        if i == len(parts):
            break
        try:
            if isinstance(node, dict):
                node = _member(node, parts[i], path)       # as _declared walks: a key in either form
            elif isinstance(node, list) and parts[i].isdigit() and int(parts[i]) < len(node):
                node = node[int(parts[i])]
            else:
                break
        except LookupError:
            break
    return why


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value


def _declared(output, path: str) -> tuple[bool, bool, frozenset]:
    """Whether an observation on the way to ``path`` declared itself incomplete (``complete: false``), whether every
    one that did vouches for the rest of the path in its ``decided`` list, and the sides at which one says it cut the
    text there (``cut_at``: "end" for a stream's first bytes, "start" for its last). An observation handed on or
    nested inside another output (pipeline.inspect, an organ's packet) keeps its declaration (review of #196, J3)."""
    parts = path.split(".") if path else []
    node, declared, vouched, sides = output, False, True, frozenset()
    for i in range(len(parts) + 1):
        rest = ".".join(parts[i:])
        if isinstance(node, dict) and node.get("complete") is False and rest != "complete" and not _cut(node):
            declared = True
            vouched = vouched and isinstance(node.get("decided"), list) and rest in node["decided"]
            cut_at = node.get("cut_at")
            side = cut_at.get(rest) if isinstance(cut_at, dict) else None
            sides |= {side} if side in ("start", "end") else ({"start", "end"} if side is not None else set())
        if i == len(parts):
            break
        try:
            if isinstance(node, dict):
                node = _member(node, parts[i], path)       # the key the judged path reads, in either form
            elif isinstance(node, list) and parts[i].isdigit() and int(parts[i]) < len(node):
                node = node[int(parts[i])]
            else:
                break
        except LookupError:            # KeyError included: the walk ends where the path does
            break
    return declared, declared and vouched, sides


def _compare(kept, expected, whole: bool = False) -> bool | None:
    """Whether a value the receipt kept equals ``expected``: True, False, or None when what was kept cannot tell.
    A member kept as a prefix (not in ``whole`` mode) compares by its digest and length; a list at the receipt's item
    limit compares by its kept items and differs from any shorter list; anything else by equality, at every depth.
    A NaN is no reading in every mode, at every depth: read over the whole output it used to decide (review of #209
    by a separate session, F3)."""
    if (not whole and _non_finite(kept)) or (isinstance(kept, float) and kept != kept):
        return None
    cut = None if whole else _cut(kept)
    if cut:
        return _cut_equals(cut, expected)
    if isinstance(kept, str):
        return isinstance(expected, str) and _canon(kept) == _canon(expected)
    if isinstance(kept, list):
        at_limit = len(kept) == RECEIPT_LIST_LIMIT
        if not isinstance(expected, list) or len(expected) < len(kept) or (not at_limit and len(expected) != len(kept)):
            return False
        pairs = [_compare(k, e, whole) for k, e in zip(kept, expected)]
        return False if False in pairs else None if (at_limit or None in pairs) else True
    if isinstance(kept, dict):
        if not isinstance(expected, dict):
            return False
        kept_keys, expected_keys = _text_keys(kept), _text_keys(expected)
        if kept_keys is None or expected_keys is None:     # two keys of one object are one text in two forms
            return None
        if set(kept_keys) != set(expected_keys):
            return False
        pairs = [_compare(kept[kept_keys[k]], expected[expected_keys[k]], whole) for k in kept_keys]
        return False if False in pairs else None if None in pairs else True
    return kept == expected


def _text_keys(mapping: dict) -> dict | None:
    """``mapping``'s keys by the text they spell (NFC), or None when two of them spell the same text."""
    keys = {_canon(k) if isinstance(k, str) else k: k for k in mapping}
    return keys if len(keys) == len(mapping) else None


def _judge_whole(op, value, expected) -> tuple[str, str]:
    def as_verdict(ok):
        return INSUFFICIENT if ok is None else TRUE if ok else FALSE
    if op == "equals":     # judge decides equals itself; an undecidable comparison is never a FALSE (review of #228)
        return as_verdict(_compare(value, expected, True)), f"{value!r:.200} == {expected!r:.200}"
    # a type the operation does not apply to fails it (both contains and not_contains), never raises: a signed value
    # of another type used to crash the tick (review of #209)
    searchable = isinstance(value, list) or (isinstance(value, str) and isinstance(expected, str))
    if isinstance(value, str) and searchable:         # one text, whichever normalization form either side is in
        value, expected = _canon(value), _canon(expected)
    if op == "contains":
        return as_verdict(searchable and expected in value), f"contains {expected!r}"
    if op == "not_contains":
        return as_verdict(searchable and expected not in value), f"not contains {expected!r}"
    if op in ("gte", "lte"):
        if not _number(value) or not _number(expected):
            return FALSE, "not numeric"
        return as_verdict(value >= expected if op == "gte" else value <= expected), f"{value} {op} {expected}"
    if op == "count_gte":
        return as_verdict(isinstance(value, (list, str)) and _number(expected) and len(value) >= expected), \
            f"len {op} {expected}"
    raise MissionError(f"unknown predicate op {op!r}")


def evaluate_predicate(predicate: dict, output, *, whole: bool = False) -> tuple[bool, str]:
    """Passed only on proof. INSUFFICIENT is not passed, and its detail starts with INSUFFICIENT_EVIDENCE so the
    mission treats it as an unmeasured check (re-observe, then ask), never as a strategy that failed."""
    verdict, detail = judge(predicate, output, whole=whole)
    return verdict == TRUE, (INSUFFICIENT_EVIDENCE + detail) if verdict == INSUFFICIENT else detail


def judge_receipt(predicate: dict, result: dict | None, artifact_root) -> tuple[str, str]:
    """What one receipt ``result`` proves about a predicate: its kept output first, then, for a check the kept part
    cannot decide, the whole output the receipt kept in the body's artifact store (authority.keep_output).

    The whole is read only by the address the ledger recorded, re-hashed on read and checked to cut to exactly the
    kept output (``artifact_output``), so it is the receipt's own observation, not a newer one. A receipt that kept
    no whole output (its output was never cut, the store was full, the body has none) is judged as before. A
    missing, altered or foreign artifact decides nothing: the check stays INSUFFICIENT, with the reason."""
    output = result.get("output") if isinstance(result, dict) else None
    record = result.get("output_artifact") if isinstance(result, dict) else None
    verdict, detail = judge(predicate, output, recorded_cut=record is not None)
    if verdict != INSUFFICIENT or record is None:
        return verdict, detail
    try:
        whole = artifact_output(result, artifact_root, source="the observation")
    except Unbound as exc:
        return INSUFFICIENT, f"{detail}; {exc}"
    if whole is None:
        return verdict, detail
    verdict, whole_detail = judge(predicate, whole, whole=True)
    how = "still undecided" if verdict == INSUFFICIENT else "decided"   # review of #209 by a separate session, F5
    return verdict, (f"{whole_detail}; {how} over the whole output kept at {record['address'][:19]} "
                     f"({record.get('bytes')} bytes), re-hashed and bound to its receipt")


def evaluate_receipt(predicate: dict, result: dict | None, artifact_root) -> tuple[bool, str]:
    """``evaluate_predicate`` over one receipt result: passed only on proof from the kept output or the whole output
    the receipt kept (``judge_receipt``)."""
    verdict, detail = judge_receipt(predicate, result, artifact_root)
    return verdict == TRUE, (INSUFFICIENT_EVIDENCE + detail) if verdict == INSUFFICIENT else detail


@dataclass
class MissionState:
    spec: dict
    command_digest: str
    cone: LightCone
    status: str = "ACTIVE"
    paused: bool = False
    rung: int = 0
    blocker: dict | None = None
    failed: dict = field(default_factory=dict)          # action_id -> reason
    excluded: dict = field(default_factory=dict)        # action_id -> founder critique reason
    attempts: dict = field(default_factory=dict)        # action_id -> next attempt number
    spent_usd: float = 0.0
    approved_scopes: set = field(default_factory=set)
    rejected_scopes: set = field(default_factory=set)
    observations: dict = field(default_factory=dict)    # check_id -> latest observation data
    next_observe_at: str | None = None
    actions_done: int = 0
    setpoints_reached: int = 0
    pending_effect: dict = field(default_factory=dict)  # action_id -> checks it should change
    collateral: dict = field(default_factory=dict)      # action_id -> passing checks it does not advance
    uncertain: dict = field(default_factory=dict)       # action_id -> its latest record, while that is UNCERTAIN
    # A persistent goal's pull (greg/goal_gravity.py) not yet served while the mission waits on an APPROVAL:
    # only ``observe_now`` sets it, so a mission no goal is bound to never has one.
    pull: str | None = None
    # A goal's pull that came sooner than its rate limit allows, kept until it may be made (``defer_pull``): its
    # cause and the time it falls due. The evidence behind it is never dropped.
    owed_pull: dict | None = None
    # (action_id, attempt) -> worst-case USD of a dispatch whose completion is unknown (UNCERTAIN). It counts
    # against the signed budget until a founder reconciliation settles that one dispatch: executed books it as
    # spent, not executed releases it (except a metered run's, which is booked: its provider may have spent while it
    # ran). A retry-safe dispatch is never reconciled, so its reservation stands.
    reserved: dict = field(default_factory=dict)
    uncertain_streak: dict = field(default_factory=dict)  # action_id -> consecutive dispatches of unknown outcome
    # action_id -> {"streak", "retry_at", "why"} while its latest dispatch was refused by a dependency outage
    transient: dict = field(default_factory=dict)
    ended_command: str | None = None    # digest of the command that ended the mission (ABANDONED or SUPERSEDED)
    # Set when the device key whose command ended the mission is revoked (MissionBook._revoked): from then on a
    # compensation the Gate had not dispatched runs only on an approval of its exact scope, never on that command.
    compensation_hold: dict | None = None

    @property
    def mission_id(self):
        return self.spec["mission_id"]

    @property
    def reserved_usd(self) -> float:
        return round(sum(self.reserved.values()), 9)

    @property
    def committed_usd(self) -> float:
        """What the signed budget must cover: booked spend plus every unreconciled dispatch at its worst case."""
        return round(self.spent_usd + self.reserved_usd, 9)

    def current_checks(self) -> list[dict]:
        ladder = self.spec["closure"].get("ladder") or []
        if self.spec["closure"]["kind"] == "infinite" and ladder:
            wanted = set().union(*ladder[: self.rung + 1])
        else:
            wanted = {c["check_id"] for c in self.spec["success_checks"]}
        return [c for c in self.spec["success_checks"] if c["check_id"] in wanted]


# What lifts each kind of founder ask, for the active constraint (acceptance A.G2).
CONSTRAINT_LIFTED_BY = {"APPROVAL": "authority", "SCOPE_RENEWAL": "authority", "CAPABILITY_ATTACH": "capability",
                        "HUMAN_WORK": "a person's work", "RECONCILIATION": "evidence of what happened",
                        "NO_STRATEGY": "a strategy",
                        "CORRECTED_INPUT": "a later reading that requalifies the input, the input produced again, "
                                           "or the founder's approve of this step's own ask"}


MISSION_RESUME_LIFTS = ("a signed LIFECYCLE ACTIVE for this mission: the founder key, or a device key the founder "
                        "delegated LIFECYCLE to")


def active_constraint(m: "MissionState", book: "MissionBook", *, body_paused: list | None = None) -> dict | None:
    """The one thing this mission waits on now, named for the founder (acceptance A.G2).

    Derived only from retained facts, so a restart cannot change it: the first currently pursued check whose
    latest observation did not pass (or that was never observed), the strategies held because a check they
    require has not passed, and the blocker with the kind of thing that would lift it. None when the mission is
    closed, or when it is not paused, every pursued check passes and nothing blocks it.

    A pause comes first, because nothing else moves while it holds: ``paused_by`` names each pause in force (the
    body's, from greg.body ``body_pauses``, then the mission's own) and what lifts it. A blocker whose request
    the founder already answered (a decision or reconciliation, which an answer resolves) or the body withdrew
    waits on no one any more: it is shown with that answer, lifted by the next tick. An answer to a capability
    or human-work ask is only a record, and an answer an older ledger holds to a NOT_ANSWERABLE kind (a mandate
    renewal) lifts nothing, so those blockers still name what lifts them."""
    if m.status != "ACTIVE":
        return None
    paused_by = list(body_paused or [])
    if m.paused:
        paused_by.append({"by": "mission paused (signed LIFECYCLE)", "lifted_by": MISSION_RESUME_LIFTS})
    failing = [c["check_id"] for c in m.current_checks() if not (m.observations.get(c["check_id"]) or {}).get("passed")]
    if not failing and not m.blocker and not paused_by:
        return None
    passed = {cid for cid, o in m.observations.items() if (o or {}).get("passed")}
    out = {"check_id": failing[0] if failing else None,
           "observed": (m.observations.get(failing[0]) or {}).get("detail", "never observed") if failing else None,
           "held_strategies": [s["action_id"] for s in m.spec["strategies"] if set(s.get("requires", [])) - passed]}
    if paused_by:
        out = {"paused_by": paused_by, **out}
    if m.blocker:
        rid = m.blocker.get("request_id")
        kind = (book.requests.get(rid) or {}).get("kind")
        out["blocker"] = {"type": m.blocker.get("type"), "request_id": rid, "kind": kind,
                          "lifted_by": CONSTRAINT_LIFTED_BY.get(kind, m.blocker.get("type")),
                          "why": m.blocker.get("why")}
        if rid in book.withdrawn:           # MissionEngine._finish_withdrawal lifts it at the next step
            out["blocker"].update(withdrawn=book.withdrawn[rid].get("why"), lifted_by="the next tick")
        elif rid in book.answers and m.blocker.get("type") in ("decision", "reconciliation") \
                and kind not in NOT_ANSWERABLE:    # a legacy answer to these lifts nothing: the mission asks again
            out["blocker"].update(answered=book.answers[rid].get("answer"), lifted_by="the next tick")
        elif rid in book.answers and m.blocker.get("type") == "correction":   # only an approve lets it go on
            out["blocker"].update(answered=book.answers[rid].get("answer"),
                                  **({"lifted_by": "the next tick"} if book.answers[rid].get("answer") == "approve"
                                     else {}))
        if m.blocker.get("type") == "correction":
            out["blocker"].update(cause_id=m.blocker.get("cause_id"), cause_class=m.blocker.get("class"),
                                  action_id=m.blocker.get("action_id"))
    return out


def pursued_checks(spec: dict) -> set:
    """The check ids the mission's own loop ever observes and pursues: every rung of an infinite mission's ladder,
    otherwise every success check. A strategy that advances none of them is never selected, so never run."""
    ladder = spec["closure"].get("ladder") or []
    if spec["closure"]["kind"] == "infinite" and ladder:
        return set().union(*ladder)
    return {c["check_id"] for c in spec["success_checks"]}


def rank_key(s: dict, index: int, failing: set, manifest, record: dict | None, value_per_check_usd: float) -> tuple:
    """(-expected value, route rank, signed order, reliability): the order ``MissionEngine._pursue`` selects
    candidates in (most expected discrepancy closed per cost, structured routes before visual ones, then the
    order Alfonso signed). One rule for the mission's own selection and for what a goal may ask about ahead."""
    gain = len(set(s["advances"]) & failing)
    route = ROUTES.index(manifest.route) if manifest else len(ROUTES)
    estimate = routing.reliability(record)
    expected = routing.score(gain=gain, reliability_estimate=estimate, cost_usd=float(s.get("cost_usd", 0.0)),
                             value_per_check_usd=value_per_check_usd)
    return -expected, route, index, estimate


def first_choice(spec: dict, failing: set, *, manifest_for, records: dict, failed=(), excluded=(),
                 held=(), demotions: dict | None = None) -> str | None:
    """The strategy the mission's own selection ranks first for these failing checks, or None.

    The candidates are ``_pursue``'s: strategies advancing a failing check, not failed, not excluded, whose
    signed preconditions (``requires``) are not among the failing checks, and not ``held``: strategies whose
    typed inputs cannot resolve now, which ``_pursue`` holds the same way (``MissionEngine._inputs``). A caller
    without the ledger (``goal_from_mission``) passes none and keeps the signed order."""
    value = float(spec.get("value_per_check_usd", 1.0))
    ranked = []
    for index, s in enumerate(spec["strategies"]):
        if not set(s["advances"]) & failing or s["action_id"] in failed or s["action_id"] in excluded \
                or set(s.get("requires", [])) & failing or s["action_id"] in held:
            continue
        manifest = manifest_for(s)
        key = rank_key(s, index, failing, manifest, records.get(manifest.capability_id) if manifest else None, value)
        demoted = improvement.demotion_rank(spec, s, demotions) if demotions else 0
        ranked.append((demoted, *key[:3], s["action_id"]))
    return min(ranked)[4] if ranked else None


def strategy_scope(m: "MissionState | None", manifests: dict, action_id: str, *, now: datetime) -> dict:
    """The exact Gate scope of one static strategy of mission ``m`` and the reasons it lies outside its cone.

    Pure: the mission state and the capability manifests are given, so the same answer is derived by the
    engine (live) and by greg/goal_gravity.py (the mission state at a founder command's ledger position)."""
    s = next((x for x in (m.spec["strategies"] if m else []) if x["action_id"] == action_id), None)
    if s is None or "capability" not in s or s.get("bind") or "$from_action" in json.dumps(s.get("params", {})):
        raise MissionError("only a static, capability-bound strategy of a registered mission has an exact scope")
    manifest = manifests.get(s["capability"])
    if manifest is None:
        raise MissionError(f"capability {s['capability']} is not registered on this body")
    cost = float(s.get("cost_usd", 0.0))
    # The paid budget state too, exactly as AuthorityOffice.act binds a paid scope (#157): without it a goal's
    # ahead-of-time approval of a paid strategy names a digest the mission's own dispatch never derives.
    scope = AuthorityOffice.scope_digest(mission_id=m.mission_id, capability_id=manifest.capability_id,
                                         params=s.get("params", {}), target=s["target"],
                                         consequence_class=manifest.consequence_class, cost_usd=cost,
                                         spent_usd=m.committed_usd, budget_usd=m.cone.budget_usd)
    # The move itself, whatever the mission has spent: the identity a goal links its move and its asks by. The
    # scope digest above changes whenever a paid mission spends; it stays the one an approval is checked against.
    move = AuthorityOffice.scope_digest(mission_id=m.mission_id, capability_id=manifest.capability_id,
                                        params=s.get("params", {}), target=s["target"],
                                        consequence_class=manifest.consequence_class, cost_usd=cost)
    outside = m.cone.admits(capability=manifest.capability_id, target=s["target"],
                            consequence_class=manifest.consequence_class, cost_usd=cost,
                            spent_usd=m.committed_usd, at=now)
    return {"mission_id": m.mission_id, "action_id": action_id, "capability": manifest.capability_id,
            "target": s["target"], "consequence_class": manifest.consequence_class, "cost_usd": cost,
            "scope_digest": scope, "move_digest": move, "outside_cone": outside, "strategy": s}


def signed_answer(signed: dict, request_id: str, answer: Any) -> dict | None:
    """The signature-verified DECISION behind one recorded ``decision.answered``, or None.

    It counts only when the cited digest is a verified DECISION (not a MISSION, GOAL or GOAL_CONTROL),
    for exactly this request, with exactly the recorded answer. Every reader uses this one predicate: the
    mission fold, the mirrored refusal, the attention store, the evidence view and the ledger closure."""
    if not isinstance(answer, dict) or not isinstance(answer.get("command_digest"), str):
        return None
    cmd = signed.get(answer["command_digest"])
    body = ((cmd or {}).get("envelope") or {}).get("body")
    if cmd is None or cmd.get("kind") != "DECISION" or not isinstance(body, dict):
        return None
    if body.get("request_id") != request_id or body.get("answer") != answer.get("answer"):
        return None
    return cmd


# What an answer to each kind of founder ask can still authorize once it is recorded. Every ask kind raised anywhere
# in greg/ is in exactly one class (tests/unit/test_greg_revoked_device_authority.py scans the source and pins it),
# so a new kind cannot appear without deciding what a device revocation does to its answers.
# - GATE_SCOPE_ASKS: an "approve" puts the ask's exact scope into the mission's ``approved_scopes``, where
#   AuthorityOffice.act honours it for as long as it stays: an action or a compensation outside the cone or needing
#   a human (APPROVAL), a read-only observation outside the cone (SENSOR_SCOPE).
# - RECONCILIATION_ASKS: a reconcile_* answer settles one interrupted dispatch when the engine records it.
# - NO_AUTHORITY_ASKS: an answer only lets the mission look again or closes the ask; with greg.asks
#   ANSWER_ONLY_RECORDS (an answer is a record) and NOT_ANSWERABLE (no DECISION closes it), nothing to void.
GATE_SCOPE_ASKS = ("APPROVAL", "SENSOR_SCOPE")
RECONCILIATION_ASKS = ("RECONCILIATION",)
NO_AUTHORITY_ASKS = ("NO_STRATEGY", "SENSOR_FAILURE", "COMPUTE", "BODY_AVAILABILITY")
# REINVESTMENT (greg.reinvestment) is added on its own line so the revoked-device mutants' anchor above stays exact.
NO_AUTHORITY_ASKS += ("REINVESTMENT",)
# CORRECTED_INPUT: an approve lets one step consume one input an evidence correction holds (greg/corrections.py
# ``hold_scope``). Its scope is never an act the Gate dispatches: that dispatch still needs its own authority.
GATE_SCOPE_ASKS += ("CORRECTED_INPUT",)


def post_action_deficit(output) -> dict | None:
    """The compiler's deficit in a DONE receipt (a missing function), as Genesis receives it, or None."""
    if not isinstance(output, dict) or output.get("state") != "CAPABILITY_DEFICIT":
        return None
    deficit = output.get("capability_deficit")
    if not isinstance(deficit, dict) or not deficit.get("function"):
        return None
    return {**deficit, "acquisition_candidates": output.get("acquisition_candidates") or []}


def deficit_purpose(cognition: dict) -> str:
    return f"cognition for {cognition.get('purpose', 'a cognitive request')}"[:200]


def unused_authority(request: dict, answer: dict, *, consumed: bool, reconciled: bool) -> str | None:
    """What a recorded answer still authorizes that has not happened yet, or None (founder policy 2026-11-11: a
    revoked device's unused authority authorizes no new effect; ``MissionBook`` voids exactly these).

    - ``approval``: an approve of an ask whose scope the Gate honours (``GATE_SCOPE_ASKS``). An unpaid exact scope
      stands for the mission's lifetime, so it is never used up; a paid one funds one run and is used once that run
      happened (``consumed``).
    - ``reconciliation``: a reconcile_* answer the engine has not recorded yet (``reconciled``). It would book or
      release an interrupted dispatch, and "not executed" lets the action be dispatched again.

    A rejection authorizes nothing, and neither does an answer that is only a record (greg.asks
    ANSWER_ONLY_RECORDS) or one that only lets the mission look again (``NO_AUTHORITY_ASKS``)."""
    kind, given = request.get("kind"), answer.get("answer")
    if kind in GATE_SCOPE_ASKS and given == "approve" and not consumed:
        return "approval"
    if kind in RECONCILIATION_ASKS and str(given).startswith("reconcile_") and not reconciled:
        return "reconciliation"
    return None


def answer_record(request: dict, body: dict, command_digest: str) -> dict:
    """The one shape of a ``decision.answered`` row: what ``MissionEngine.answer`` records for the signed DECISION
    ``body`` answering ``request``, and the only record the mission fold applies (re-derived from the signature,
    never read from the row)."""
    return {"request_id": body.get("request_id"), "mission_id": request.get("mission_id"),
            "answer": body.get("answer"), "reason": str(body.get("reason", ""))[:500],
            "command_digest": command_digest}


def _own(value):
    """A copy the caller owns of a mission field: dicts, lists and sets are copied all the way down.
    Strings, numbers and the frozen LightCone are immutable and shared."""
    if type(value) is dict:
        return {k: _own(v) for k, v in value.items()}
    if type(value) in (list, set):
        return type(value)(_own(v) for v in value)
    return value


class MissionBook:
    """Projection of mission truth from retained greg.* events.

    A ``decision.answered`` row is not the founder's answer by being on the ledger, whose hash chain is unkeyed: on
    a journal with a ledger it counts only as ``answer_record`` re-derives it from a founder-signed DECISION that
    ``goal_gravity.founder_facts`` counts as signed at its ``command.accepted`` position (a key valid there, this
    body, an unspent nonce, accepted inside its signed validity), and only if the command path's checks hold there.
    It takes effect at that acceptance. Any other row is kept in ``unverified`` and never moves a mission.

    An answer a device key signed keeps its place in ``answers`` as history, but from the ledger position of that
    key's ``device.revoked`` it authorizes nothing it had not already been used for (``unused_authority``): the
    approved scope leaves the mission, the request counts as withdrawn and used up, and ``voided`` says which
    revocation did it. The fold derives this from the revocation record alone, so it holds after a restart and
    whatever else was or was not written; a later re-delegation of the key revives nothing.

    ``rebuild`` folds only the events retained since its previous call into the book's own state,
    then hands out copies, so callers see exactly what a fold from the first event gives (tests pin
    that) at a cost that follows new events and the number of missions, not the whole history.
    Replaced history, or a fold that stopped part-way, is folded again from the beginning on the
    next call.

    Missions are copied afresh on every call. A decision record is copied once, when it is folded:
    copying every decision ever made on every call would grow with history again. Either way the
    fold reads only its own copies, so nothing a caller changes reaches a mission's state.
    """

    def __init__(self, journal: Journal, *, verify_answers: bool | None = None):
        self.journal = journal
        # None: verify exactly when there is a ledger to verify against (every body journal and the gravity prefix);
        # a replay-only test stand-in folds recorded rows as they are.
        self.verify_answers = getattr(journal, "ledger", None) is not None if verify_answers is None \
            else verify_answers
        self.missions: dict[str, MissionState] = {}
        self.requests: dict[str, dict] = {}
        self.answers: dict[str, dict] = {}
        self._cursor = None
        self.rebuild()

    # What the fold keeps between rebuilds (#168 bd0c17dc, joined with the verified answer fold). The first seven are
    # handed to callers as copies; the rest are the fold's own.
    _FOLD_SHOWN = ("missions", "requests", "answers", "withdrawn", "consumed", "unverified", "unverified_requests",
                   "voided")
    _FOLD_OWN = ("_restore", "_deficit_of", "_admitted", "_refused_commands", "_unverifiable", "_unverifiable_why",
                 "_pending", "_signer_of", "_reconciled", "_lifecycle_signer")

    def rebuild(self):
        """Fold the events retained since the previous rebuild into the book's own state, then hand out copies.

        Callers see exactly what a fold from the first event gives (tests/unit/test_greg_mission_book_incremental.py
        pins that, verified answers, restores and unverified rows included). The fold is begun again from the first
        event when the journal can only replay, when the history was replaced, when a fold stopped part-way, and when
        ``verify_answers`` changed, and when the verified-DECISION set moved under what was already folded: a DECISION
        acceptance folded while it did not verify (``_unverifiable``) that verifies now, or a verified DECISION whose
        counting position changed. Neither
        happens on an append-only ledger, where ``founder_facts`` judges each command at its own position; the check
        keeps the incremental fold equal to a full one even if it did."""
        from dataclasses import fields, replace
        verify = getattr(self, "verify_answers", None)
        if verify is None:
            verify = self.verify_answers = getattr(self.journal, "ledger", None) is not None
        signed, signed_at = {}, {}   # verified DECISIONs; digest -> the acceptance event each verified at
        if verify and getattr(self.journal, "ledger", None) is not None:
            from greg import goal_gravity  # goal_gravity imports this module
            signed = goal_gravity.verified_decisions(self.journal.ledger)
            signed_at = goal_gravity.decision_positions(self.journal.ledger)
        state, cursor = getattr(self, "_state", None), getattr(self, "_cursor", None)
        if state is None or state["verify"] != verify \
                or any(signed_at.get(d) != at for d, at in state["signed_at"].items()) \
                or any(d in signed for d in state["_unverifiable"]):
            cursor = None
        since = getattr(self.journal, "since", None)
        if since is None:            # a journal that can only replay: fold all of it, every time
            events, next_cursor, restarted = self.journal.replay(), None, True
        else:
            events, next_cursor, restarted = since(cursor)
        self._state, self._cursor = None, None   # if a fold below raises, the next call starts over
        if restarted or state is None:
            self._reset()
        else:
            for name in self._FOLD_SHOWN + self._FOLD_OWN:
                setattr(self, name, state[name])
        self._signed, self._signed_at = signed, signed_at
        for event in events:
            self._apply(event)
        state = {name: getattr(self, name) for name in self._FOLD_SHOWN + self._FOLD_OWN}
        state["signed_at"], state["verify"] = dict(signed_at), verify
        # finish() reads the end of the fold; the fold keeps its own pending rows and unverified table
        self.unverified, self._pending = dict(state["unverified"]), dict(state["_pending"])
        self.finish()
        unverified, self._pending = self.unverified, state["_pending"]
        self._state, self._cursor = state, next_cursor
        self.missions = {mid: replace(m, **{f.name: _own(getattr(m, f.name)) for f in fields(m)})
                         for mid, m in state["missions"].items()}
        shown = getattr(self, "_shown", None)
        if shown is None or restarted:
            shown = self._shown = {"requests": {}, "answers": {}, "withdrawn": {}}
        for table in ("requests", "answers", "withdrawn"):
            # a decision record is copied once, when the fold first holds it: the fold reads only its own
            cache, held = shown[table], state[table]
            for rid, data in held.items():
                if rid not in cache or cache[rid][0] is not data:
                    cache[rid] = (data, _own(data))
            setattr(self, table, {rid: cache[rid][1] for rid in held})
        self.consumed = set(state["consumed"])
        self.unverified = _own(unverified)
        self.unverified_requests = _own(state["unverified_requests"])
        self.voided = _own(state["voided"])

    @property
    def _requests(self) -> dict:
        return self._state["requests"]

    @property
    def _answers(self) -> dict:
        return self._state["answers"]

    @property
    def _withdrawn(self) -> dict:
        return self._state["withdrawn"]

    def _apply(self, event) -> None:
        self.fold(event.type[len("greg."):], event.payload, event_id=getattr(event, "event_id", None))

    def _reset(self) -> None:
        """The fold state before the first event."""
        self.missions, self.requests, self.answers, self.withdrawn = {}, {}, {}, {}
        self.consumed: set[str] = set()    # answered paid APPROVALs whose one funded run has happened, and approvals
                                           # a restore voided (the original may have used them)
        self._restore = None               # the latest body.restored in ledger order: the one Body._after_restore reads
        self._deficit_of = {}              # deficit_id -> the mission whose light cone pays for its builds
        self.unverified: dict[str, dict] = {}   # request_id -> {row, why}: an answer row kept as data, never applied
        self.unverified_requests: list[dict] = []  # decision.requested rows not recorded the way greg.asks records one
        self._admitted: set[str] = set()   # DECISION digests whose acceptance has been admitted (once each)
        self._refused_commands: dict[str, str] = {}   # digest -> why the body refused that command (command.rejected)
        self._unverifiable: set[str] = set()   # DECISION digests with an acceptance record that does not verify
        self._unverifiable_why: dict[str, str] = {}   # digest -> the specific reason, when the fold knows one
        self._pending: dict = {}           # cited digest -> answer rows awaiting that DECISION's signed acceptance
        self.voided: dict[str, dict] = {}  # request_id -> the withdrawal a device revocation made of its unused answer
        self._signer_of: dict = {}         # DECISION digest -> (key id, principal) it was accepted from
        self._reconciled: set[str] = set() # RECONCILIATION answers the engine has recorded (used, never voided)
        self._lifecycle_signer: dict = {}  # LIFECYCLE digest -> (key id, principal) its acceptance record states

    def finish(self) -> None:
        """End of the replay: an answer row no signed DECISION it cites was accepted after is kept as data, with the
        reason the founder is shown: the body refused the very command it cites (sign again), an acceptance record
        exists that cannot be verified, or no signed decision stands behind it at all."""
        for digest, rows in self._pending.items():
            if digest in self._refused_commands:
                cause, why = "refused_by_body", ("the body refused the signed decision it cites: "
                                                 + self._refused_commands[digest])[:300]
            elif digest in self._unverifiable:
                cause, why = "unverifiable_acceptance", self._unverifiable_why.get(digest, (
                    "a record says the body accepted the decision it cites, but it carries no signed envelope that "
                    "verifies (bodies before 2026-09-26 kept none)"))
            else:
                cause, why = "no_signed_decision", "no founder-signed DECISION it cites was accepted after it was recorded"
            for data in rows:
                self.unverified[str(data.get("request_id"))] = {"row": data, "why": why, "cause": cause}
        self._pending = {}

    def fold(self, kind: str, data: dict, *, event_id: str | None = None) -> None:
        """Fold one retained greg.* fact (``kind`` without the ``greg.`` prefix), in ledger order.

        ``rebuild`` is this fold over the whole journal; greg/goal_gravity.py folds the same facts one at a
        time to judge a founder command against the mission state at its own ledger position. ``event_id``
        identifies a ``command.accepted`` record, where a signed DECISION's answer takes effect."""
        if kind == "command.accepted":
            if data.get("kind") == "LIFECYCLE" and isinstance(data.get("digest"), str):
                # Who ended a mission is read from the acceptance the body recorded for the command, on a verifying
                # book too: ``mission.lifecycle`` itself is applied as recorded, and this reading can only hold a
                # compensation back for a decision (_revoked), never authorize one.
                self._lifecycle_signer[data["digest"]] = (data.get("founder_key_id"), str(data.get("signer") or ""))
            if self.verify_answers:
                self._admit(data, event_id)
            elif data.get("kind") == "DECISION" and isinstance(data.get("digest"), str):
                # a replay-only stand-in applies rows as they are; it reads the signer the record states
                self._signer_of[data["digest"]] = (data.get("founder_key_id"), str(data.get("signer") or ""))
            return
        if kind == "command.rejected":
            if isinstance(data.get("digest"), str):
                self._refused_commands[data["digest"]] = str(data.get("reason", ""))
            return
        if kind == "body.restored":
            self._restore = data      # a DECISION accepted after it is held to it (_refusal), as Body.apply holds it
            return
        if kind == "device.revoked":
            self._revoked(data, event_id)
            return
        mid = data.get("mission_id")
        m = self.missions.get(mid)
        if kind in ("genesis.built", "genesis.unbuilt"):
            # The build budget is carved from the light-cone budget (validate_mission), so what a
            # build was billed is spent from the cone that every later paid action is admitted against.
            payer = self.missions.get(self._deficit_of.get(data.get("deficit_id")))
            if payer is not None:
                payer.spent_usd += float(data.get("cost_usd") or 0.0)
                # either settles its call (a billed failure is booked here, before its genesis.build_failed)
                payer.reserved.pop(("genesis", data["deficit_id"], data.get("build")), None)
            return
        if kind in ("genesis.build_started", "genesis.build_failed"):
            # A builder call is reserved on the cone at the ceiling it was given until it settles (built, or
            # failed with any bill booked by genesis.unbuilt): a call the body died inside never reports its
            # cost and Genesis._build_spend charges it at that ceiling, so the cone counts it too.
            payer = self.missions.get(self._deficit_of.get(data.get("deficit_id")))
            if payer is not None:
                slot = ("genesis", data["deficit_id"], data.get("build"))
                if kind == "genesis.build_started":
                    payer.reserved[slot] = float(data.get("reserved_usd") or 0.0)
                else:
                    payer.reserved.pop(slot, None)
            return
        if kind == "deficit.opened" and mid is not None:
            self._deficit_of[data["deficit_id"]] = mid
        if kind == "mission.registered":
            self.missions[mid] = MissionState(spec=data["spec"], command_digest=data["command_digest"],
                                              cone=LightCone.from_dict(data["spec"]["light_cone"]))
        elif m is None:
            if kind == "decision.requested":
                self._requested(data, event_id)
            elif kind == "decision.answered":
                self._answered(data)
            elif kind == "decision.withdrawn":
                self.withdrawn[data["request_id"]] = data
            return
        elif kind == "mission.lifecycle":
            m.paused = data["state"] == "PAUSED"
            if m.paused:              # a founder pause ends any goal pull; a later wake pulls afresh
                m.pull = m.owed_pull = None
            if data["state"] in ("ABANDONED", "SUPERSEDED"):
                m.status = data["state"]
                m.ended_command = data.get("command_digest")
        elif kind == "mission.observed":
            m.observations[data["check_id"]] = data
            if m.blocker is None:     # an observation of the unblocked loop serves any pending goal pull
                m.pull = None
            if data["passed"]:  # drift later -> previously ineffective strategies may be tried again
                for aid in [a for a, r in m.failed.items() if r.startswith(f"executed but {data['check_id']} ")]:
                    m.failed.pop(aid)
            for aid, checks in list(m.pending_effect.items()):
                if data["check_id"] not in checks:
                    continue
                if data["passed"]:
                    checks.discard(data["check_id"])
                else:
                    # Surprise: executed, yet the world did not change. Replan
                    # instead of repeating; eligible again after a later pass.
                    # A producer whose output another strategy binds changed its consumers' input,
                    # not the world: it is done, not ineffective, and is not re-run either.
                    if m.failed.get(aid, "").startswith("regressed "):
                        pass                     # blame for damaging the whole is never washed out by drift
                    elif any(e["from"].get("action_id") == aid for s in m.spec["strategies"] for e in s.get("bind", [])):
                        m.failed[aid] = f"produced bound input; {data['check_id']} awaits its consumers"[:300]
                    else:
                        m.failed[aid] = f"executed but {data['check_id']} still failing: {data['detail']}"[:300]
                if not checks:
                    m.pending_effect.pop(aid, None)
            # Section 13, a local gain that damages the whole: a check that passed just before an action ran,
            # which that action does not advance, is re-observed failing. The action is blamed and not re-run
            # automatically; if only such trade-offs remain, the founder decides. Unmeasured is not a regression.
            for aid, watched in list(m.collateral.items()):
                if data["check_id"] not in watched or data["detail"].startswith("sensor "):
                    continue
                watched.discard(data["check_id"])
                if not data["passed"]:
                    m.failed[aid] = f"regressed {data['check_id']}, which passed before it ran: {data['detail']}"[:300]
                    watched.clear()
                if not watched:
                    m.collateral.pop(aid, None)
        elif kind == "mission.action":
            aid = data["action_id"]
            m.attempts[aid] = data["attempt"] + 1
            if data.get("failure_class") != "transient":
                m.transient.pop(aid, None)
            slot = (aid, data["attempt"])
            if data["status"] == "UNCERTAIN":
                # The dispatch may have taken effect: its signed cap is reserved until reconciled. #184-era records
                # held it as ``cost_reserved`` + ``cost_usd`` (the figure recorded then); older records carry
                # neither, and their worst case is the signed cost.
                legacy = float(data.get("cost_usd", 0.0)) if data.get("cost_reserved") else signed_cost(m.spec, aid)
                m.reserved[slot] = float(data.get("reserved_usd", legacy))
                streak = m.uncertain_streak[aid] = m.uncertain_streak.get(aid, 0) + 1
                if streak >= RETRY_LIMIT:   # bounded: no further blind re-attempt; the mission replans or asks
                    m.failed[aid] = (f"completion unknown on {streak} consecutive dispatches (retry limit "
                                     f"{RETRY_LIMIT}): " + "; ".join(data["reasons"]))[:300]
            else:                     # a later record for the same dispatch settles it (reconciled or receipted)
                m.reserved.pop(slot, None)
                m.uncertain_streak.pop(aid, None)
            # Settled by any later record about the action: its reconciliation, a standing proof, a later attempt (#184).
            if data["status"] == "UNCERTAIN":
                m.uncertain[aid] = data
            else:
                m.uncertain.pop(aid, None)
            if data.get("route") == "founder_reconciliation":
                # the founder's answer about this dispatch has been recorded: it is used, whoever signed it
                named = (data.get("reconciles") or {}).get("request_id")
                self._reconciled |= {named} if named else {
                    rid for rid, r in self.requests.items() if r.get("kind") == "RECONCILIATION"
                    and r.get("mission_id") == m.mission_id and r.get("action_id") == aid and rid in self.answers}
            if data["status"] == "DONE":
                m.actions_done += 1
                m.spent_usd += data.get("cost_usd", 0.0)
                m.failed.pop(aid, None)
                if data.get("cost_cap_usd", 0.0) > 0 and data.get("scope_digest") in m.approved_scopes:
                    # One paid approval funds one run (#157), even a run that books $0 (a provider reporting no
                    # spend leaves the spend state, and so the digest, unchanged): the next selection asks again.
                    m.approved_scopes.discard(data["scope_digest"])
                    self.consumed |= {rid for rid, r in self.requests.items()
                                      if r.get("mission_id") == m.mission_id and r.get("kind") == "APPROVAL"
                                      and r.get("scope_digest") == data["scope_digest"] and rid in self.answers}
                strategy = next((s for s in m.spec["strategies"] if s["action_id"] == aid), None)
                if strategy:
                    m.pending_effect[aid] = set(strategy["advances"])
                    current = {c["check_id"] for c in m.current_checks()}
                    m.collateral[aid] = {c for c, o in m.observations.items()
                                         if o["passed"] and c in current and c not in strategy["advances"]}
            elif data["status"] in ("REFUSED", "UNAVAILABLE") and data.get("failure_class") == "transient":
                # A dependency outage: the strategy is kept, not failed, and is selectable again at retry_at.
                streak = m.transient.get(aid, {}).get("streak", 0) + 1
                wait = (data.get("retry") or {}).get("retry_in_seconds", transient_delay(streak))
                m.transient[aid] = {"streak": streak, "why": "; ".join(data["reasons"])[:300],
                                    "retry_at": iso(instant(data["at"]) + timedelta(seconds=wait))}
            elif data["status"] in ("REFUSED", "UNAVAILABLE"):
                m.failed[aid] = "; ".join(data["reasons"])[:300]
            elif data["status"] == "RECONCILED_NOT_EXECUTED":
                m.spent_usd += data.get("cost_usd", 0.0)   # a metered run's unmeasured spend; 0.0 otherwise
        elif kind == "mission.blocked":
            m.blocker = data["blocker"]
        elif kind == "mission.unblocked":
            m.blocker = None
            m.pull = None
        elif kind == "mission.setpoint":
            m.setpoints_reached += 1
            m.rung = data["next_rung"]
        elif kind == "mission.achieved":
            m.status = "ACHIEVED"
        elif kind == "mission.schedule":
            m.next_observe_at = data["next_observe_at"]
            if "cause" in data:       # a persistent goal pulled this observation forward (observe_now)
                m.pull = data["next_observe_at"]
                m.owed_pull = None    # that observation is later than the evidence an owed pull was for
        elif kind == "mission.pull_deferred":
            m.owed_pull = {"cause": data["cause"], "due": data["due"]}
        elif kind == "mission.prepared":
            m.pull = None             # the pull was served while the mission waited on the founder
        elif kind == "mission.pull_released":
            m.pull = m.owed_pull = None   # released unserved: no open, unstopped goal binds the mission any more
        elif kind == "mission.strategy_excluded":
            m.excluded[data["action_id"]] = data["reason"]
        elif kind == "decision.requested":
            self._requested(data, event_id)
        elif kind == "decision.withdrawn":
            self.withdrawn[data["request_id"]] = data
            request = self.requests.get(data["request_id"])
            if data.get("voids_approval") and request:   # a restore from a backup: the approval is asked again
                # One a device revocation voided left the mission at the revocation itself (_revoked). Its record,
                # written afterwards, is the trail: it must not take the scope from an approval given since.
                if data["request_id"] not in self.voided:
                    m.approved_scopes.discard(request["scope_digest"])
                self.consumed.add(data["request_id"])   # used up for every reader (Goal Gravity's answer_for too)
        elif kind == "decision.answered":
            self._answered(data)

    def _requested(self, data: dict, event_id: str | None) -> None:
        """A founder ask. ``greg.asks.record`` is its one writer and keys it on its request id, so on a verifying
        book a row under any other identity (another key under the same id) is kept as data: it cannot replace the
        ask a signed DECISION answers, nor send that answer to another mission's scope. A fold given no event id
        (a test stand-in replaying payloads) cannot tell and takes the row as before."""
        rid = data.get("request_id")
        if self.verify_answers and event_id is not None and event_id != fact_id("decision.requested", rid):
            self.unverified_requests.append({"row": data, "why": "not recorded under its request id, the identity "
                                                                 "greg.asks records every founder ask under"})
            return
        self.requests[rid] = data

    def _answered(self, data: dict) -> None:
        if not self.verify_answers:
            self._apply_answer(data)
            return
        digest = data.get("command_digest")
        self._pending.setdefault(digest if isinstance(digest, str) else None, []).append(data)

    def _apply_answer(self, data: dict) -> None:
        self.answers[data["request_id"]] = data
        m = self.missions.get(data.get("mission_id"))
        request = self.requests.get(data["request_id"])
        if m is None or request is None:
            return
        if data["answer"] == "approve":
            m.approved_scopes.add(request["scope_digest"])
        elif data["answer"] == "reject":
            m.rejected_scopes.add(request["scope_digest"])
            if request.get("action_id"):
                m.failed[request["action_id"]] = "founder rejected: " + data.get("reason", "")[:200]

    def _revoked(self, data: dict, event_id: str | None) -> None:
        """A device key was revoked (a founder DEVICE_REVOKE, or a restore): from this record on, no answer that key
        signed authorizes anything it had not already been used for (founder policy 2026-11-11).

        Each such answer (``unused_authority``) is withdrawn here, at the revocation's own ledger position: an
        approved scope leaves its mission, and the request counts as withdrawn and used up, so the mission asks
        again under a new request that the founder, or a device still delegated DECISION, can answer. What the key
        approved and was already used for is untouched: its actions, receipts and reconciliations stay as recorded,
        and the answer stays in ``answers`` as history. A founder-key answer is never voided here, whatever key the
        record names. Nothing later reverses it: delegating the key again revives no voided answer.

        A mission that key's own LIFECYCLE command ended (ABANDONED or SUPERSEDED) stays ended, and its
        compensations not yet dispatched are held (``MissionState.compensation_hold``)."""
        kid = data.get("device_key_id")
        for rid, answer in list(self.answers.items()):
            key, principal = self._signer_of.get(answer.get("command_digest"), (None, ""))
            if key != kid or not principal.startswith("device:") or rid in self.voided:
                continue                     # another key's or the founder's, or one this key's revocation voided
            request = self.requests.get(rid) or {}
            unused = unused_authority(request, answer, consumed=rid in self.consumed,
                                      reconciled=rid in self._reconciled)
            if unused is None:               # used, or withdrawn before (a restore, a failed run: both use it up)
                continue
            approval = unused == "approval"
            record = {
                "request_id": rid, "mission_id": answer.get("mission_id"), "voids_answer": True,
                **({"voids_approval": True} if approval else {}),
                "why": (f"signed by {principal} ({kid}), a device key revoked at {data.get('at')}: "
                        + ("its approval no longer authorizes a new dispatch" if approval else
                           "its unrecorded reconciliation answer settles nothing")
                        + "; what already ran under it stays as recorded, and the decision is asked again")[:400],
                "voided_by": {"device_key_id": kid, "signer": principal, "revocation_event": event_id,
                              "revocation_command": data.get("command_digest"),
                              **({"restore_id": data["restore_id"]} if "restore_id" in data else {})},
                "kind": request.get("kind"), "answer": answer.get("answer"),
                "answer_command": answer.get("command_digest"), "at": data.get("at")}
            self.voided[rid] = record
            self.withdrawn[rid] = record     # every reader that honours a withdrawal honours this one
            self.consumed.add(rid)           # the same scope returning is a new request, never this answer again
            m = self.missions.get(answer.get("mission_id"))
            if m is not None and approval:
                m.approved_scopes.discard(request.get("scope_digest"))
        # Ending a mission starts the compensations signed with its executed strategies, one Gate dispatch per turn.
        # Those the Gate has not dispatched yet are future execution. When the command that ended the mission was
        # this device key's, they are held from here on: each runs only on an approval of its exact scope
        # (MissionEngine._run_compensation asks for it). The mission stays ended, and a compensation the Gate
        # already dispatched is recorded from the Gate's record as before. The acceptance record of a command
        # follows the lifecycle record it wrote, so the signer is looked up here, not when the mission ended.
        for m in self.missions.values():
            key, principal = self._lifecycle_signer.get(m.ended_command, (None, ""))
            if m.ended_command is None or m.compensation_hold is not None or key != kid \
                    or not principal.startswith("device:"):
                continue                     # not ended, held by an earlier revocation, or ended by another signer
            m.compensation_hold = {"device_key_id": kid, "signer": principal, "revocation_event": event_id,
                                   "revocation_command": data.get("command_digest"),
                                   "lifecycle_command": m.ended_command, "at": data.get("at")}

    def _admit(self, accepted: dict, event_id: str | None) -> None:
        """A signed DECISION's acceptance: the answer rows citing it count, re-derived, if the command path's own
        checks (``MissionEngine.answer``) hold here. Only at the one ``command.accepted`` record ``founder_facts``
        counts it signed at; rows recorded later, or citing anything else, never count."""
        digest = accepted.get("digest")
        if accepted.get("kind") == "DECISION" and isinstance(digest, str) and digest not in self._signed:
            self._unverifiable.add(digest)
            if self._before_restore(accepted):
                self._unverifiable_why[digest] = RESTORED_REFUSAL
        if accepted.get("kind") != "DECISION" or not isinstance(digest, str) or digest not in self._signed_at \
                or self._signed_at[digest] != event_id or digest in self._admitted:
            return
        self._admitted.add(digest)     # once: a byte-identical copy of the acceptance carries the same event id
        cmd = self._signed[digest]
        # who signed it, from the verified envelope: a device's unused answer is voided when that key is revoked
        self._signer_of[digest] = ((cmd.get("envelope") or {}).get("founder_key_id"), str(cmd.get("principal") or ""))
        for data in self._pending.pop(digest, []):
            rid = data.get("request_id")
            request = self.requests.get(rid) if isinstance(rid, str) else None
            why = self._refusal(data, request, cmd)
            if why is None:
                self._apply_answer(answer_record(request, cmd["envelope"]["body"], digest))
            else:
                self.unverified[str(rid)] = {"row": data, "why": why, "cause": "refused_at_acceptance"}

    def _before_restore(self, cmd: dict) -> bool:
        """Body._after_restore refuses a command issued before the latest restore (the original may already have
        applied it); an unreadable time refuses there too."""
        if self._restore is None:
            return False
        try:
            return instant(cmd["envelope"]["issued_at"]) < instant(self._restore.get("restored_at"))
        except (KeyError, TypeError, ValueError):
            return True

    def _refusal(self, data: dict, request: dict | None, cmd: dict) -> str | None:
        """Why a row citing a signed DECISION does not count at its acceptance (None: it counts)."""
        rid = data.get("request_id")
        if signed_answer(self._signed, rid, data) is None:
            return "the signed DECISION it cites answers another request or gives another answer"
        if self._before_restore(cmd):
            return RESTORED_REFUSAL
        if request is None:
            return "no such request was recorded before the DECISION's acceptance"
        if rid in self.withdrawn:
            return "the request was withdrawn before the DECISION's acceptance: the command path refuses it"
        if rid in self.answers:
            return "the request was already answered before this DECISION's acceptance"
        if request.get("kind") in asks.FOUNDER_KEY_ANSWERS and cmd.get("principal") != "founder":
            return "only the founder key answers this request: the command path refuses a device's answer"
        reconcile = str(data.get("answer")).startswith("reconcile_")
        if data.get("answer") not in DECISION_ANSWERS or reconcile != (request.get("kind") == "RECONCILIATION"):
            return "the answer does not fit the request's kind: the command path refuses it"
        if data != answer_record(request, cmd["envelope"]["body"], cmd["digest"]):
            return "not the record MissionEngine.answer writes for the signed DECISION (its words or mission differ)"
        return None

    def open_requests(self) -> list[dict]:
        return [r for rid, r in self.requests.items() if rid not in self.answers and rid not in self.withdrawn]


def _named_verified(ask: dict) -> set[str]:
    """The verified (withheld, attachable) capabilities an attach ask names: what the founder's answer to it decides,
    and what the console offers to attach from it."""
    return {c.get("capability_id") for c in (ask.get("evidence") or {}).get("registered") or []
            if isinstance(c, dict) and c.get("state") == "VERIFIED"}


def _mechanism_summary(provenance: dict) -> dict:
    """What the founder needs to decide whether GREG may depend on an open-source package."""
    qualification = provenance.get("qualification") or {}
    return {k: provenance.get(k) for k in ("distribution", "version", "license", "upstream", "package_digest",
                                           "primitive", "competence", "common_mode", "acquisition", "limits")} | {
        "qualification": {"cases": qualification.get("cases"), "failures": len(qualification.get("failures", [])),
                          "oracle": qualification.get("oracle"), "scale_probe": qualification.get("scale_probe")},
        "license_assessment": {k: (provenance.get("license_assessment") or {}).get(k)
                               for k in ("verdict", "class", "reason", "obligations")}}


# -- the multi-person work fabric (directive section 41, ask S41.A2) ---------------------------------------------
# A person's step (asks.human_work) used to be one ask addressed to "a person". With a roster on the ledger, GREG also
# routes that step: to someone whose role covers its function, preferring who is working now, then whose next working
# window opens first, then whoever holds the fewest open handoffs. The handoff carries the step's context (purpose,
# rationale, where the deliverable is observed) and its dependencies: the earlier person steps whose deliverables this
# one requires, with who did them and where their work sits, so work passes between people with what they need.
# A roster grants nothing: GREG contacts, hires and pays no one, and the founder's HUMAN_WORK ask stands unchanged.
# Working hours shape only when a handoff is put in front of a person (``work_queue``), never whether it exists.
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
ROSTER_LIMIT = 200


class RosterError(ValueError):
    pass


def _minutes(value, where: str) -> int:
    text = str(value)
    if len(text) != 5 or text[2] != ":" or not (text[:2] + text[3:]).isdigit():
        raise RosterError(f"{where} is HH:MM")
    hour, minute = int(text[:2]), int(text[3:])
    if hour > 23 or minute > 59:
        raise RosterError(f"{where} is HH:MM")
    return hour * 60 + minute


def _zone(name: str):
    try:
        return ZoneInfo(str(name))
    except Exception as exc:                       # ZoneInfoNotFoundError, ValueError on a malformed key
        raise RosterError(f"unknown time zone {name!r}") from exc


def validate_roster(roster: dict) -> dict:
    """The founder's roster in its canonical form, or RosterError. Each person names the roles they hold as patterns
    over person-only functions (``professional.legal_*``, ``human.photograph_meter``) and the hours they work."""
    if not isinstance(roster, dict) or not isinstance(roster.get("people"), list) or not roster["people"]:
        raise RosterError("a roster is {'people': [...]} with at least one person")
    if len(roster["people"]) > ROSTER_LIMIT:
        raise RosterError(f"a roster holds at most {ROSTER_LIMIT} people")
    people, seen = [], set()
    for index, person in enumerate(roster["people"]):
        where = f"people[{index}]"
        if not isinstance(person, dict):
            raise RosterError(f"{where} is an object")
        pid, name = str(person.get("person_id") or ""), " ".join(str(person.get("name") or "").split())
        if not pid or len(pid) > 64 or not all(c.isalnum() or c in "-_." for c in pid) or pid in seen:
            raise RosterError(f"{where}.person_id is a unique id of letters, digits, '-', '_' or '.'")
        if not name or len(name) > 200:
            raise RosterError(f"{where}.name is required (at most 200 characters)")
        roles = person.get("roles")
        if not isinstance(roles, list) or not roles or not all(isinstance(r, str) for r in roles):
            raise RosterError(f"{where}.roles is a non-empty list of function patterns")
        for role in roles:
            # a role covers work only a person may do; a pattern that could match a software function grants nothing
            literal = role[:min([role.index(c) for c in "*?[" if c in role] or [len(role)])]
            if asks.human_work(literal) is None or len(role) > 120:
                raise RosterError(f"{where}.roles: {role!r} is not a pattern over human.* or professional.* work")
        hours = person.get("hours")
        if not isinstance(hours, dict):
            raise RosterError(f"{where}.hours is {{tz, days, start, end}}")
        _zone(hours.get("tz"))
        days = hours.get("days")
        if not isinstance(days, list) or not days or any(d not in WEEKDAYS for d in days) or len(set(days)) != len(days):
            raise RosterError(f"{where}.hours.days lists distinct days among {WEEKDAYS}")
        start, end = _minutes(hours.get("start"), f"{where}.hours.start"), _minutes(hours.get("end"), f"{where}.hours.end")
        if start >= end:
            raise RosterError(f"{where}.hours: start is before end on the same day")
        seen.add(pid)
        people.append({"person_id": pid, "name": name, "roles": sorted(set(roles)),
                       "hours": {"tz": str(hours["tz"]), "days": [d for d in WEEKDAYS if d in days],
                                 "start": str(hours["start"]), "end": str(hours["end"])}})
    return {"people": people}


def holds_role(person: dict, function: str) -> bool:
    return any(fnmatch.fnmatchcase(function, role) for role in person["roles"])


def on_hours(hours: dict, now: datetime) -> bool:
    local = now.astimezone(_zone(hours["tz"]))
    minute = local.hour * 60 + local.minute
    return WEEKDAYS[local.weekday()] in hours["days"] and \
        _minutes(hours["start"], "start") <= minute < _minutes(hours["end"], "end")


def next_window(hours: dict, now: datetime) -> datetime:
    """The UTC instant this person's working hours next hold (``now`` itself when they hold now)."""
    if on_hours(hours, now):
        return now.astimezone(timezone.utc)
    zone, start = _zone(hours["tz"]), _minutes(hours["start"], "start")
    local = now.astimezone(zone)
    for offset in range(8):
        day = (local + timedelta(days=offset)).date()
        if WEEKDAYS[day.weekday()] not in hours["days"]:
            continue
        opens = datetime(day.year, day.month, day.day, start // 60, start % 60, tzinfo=zone)
        if opens > local:
            return opens.astimezone(timezone.utc)
    raise RosterError("no working window within a week")   # unreachable for a validated roster


def route_step(roster: dict, function: str, now: datetime, load: dict) -> tuple[dict | None, list[dict]]:
    """(chosen person, every candidate considered with why) for one person's step. None when no one holds the role."""
    considered = []
    for person in roster["people"]:
        if not holds_role(person, function):
            continue
        opens = next_window(person["hours"], now)
        considered.append({"person_id": person["person_id"], "on_hours": opens <= now.astimezone(timezone.utc),
                           "available_from": iso(opens), "open_handoffs": load.get(person["person_id"], 0)})
    ranked = sorted(considered, key=lambda c: (not c["on_hours"], c["available_from"], c["open_handoffs"],
                                               c["person_id"]))
    chosen = next((p for p in roster["people"] if ranked and p["person_id"] == ranked[0]["person_id"]), None)
    return chosen, ranked


OPEN_HANDOFF = ("READY", "OFF_HOURS", "WAITING")


def handoff_states(journal: Journal) -> dict:
    """request_id -> the state of every routed handoff, read in ledger order. DECLINED: the person's refusal was
    honored. DELIVERED: every check its deliverable is observed by passed after it was routed, and then its ask
    closed (or the mission was achieved). WITHDRAWN: its ask closed for another reason (a sensor read again, a
    restore, a revocation) with the deliverable not observed. ENDED: its mission was abandoned or superseded first.
    OPEN otherwise. Only an observed deliverable makes a handoff DELIVERED: a closed ask alone never does."""
    states, remaining, by_mission = {}, {}, {}
    for event in journal.replay(""):
        kind, p = event.type[len("greg."):], event.payload
        if kind == "work.handoff_routed":
            rid = p["request_id"]
            states[rid] = "OPEN"
            remaining[rid] = {c["check_id"] for c in p["context"]["deliverable_observed_by"]}
            remaining[rid] = remaining[rid] or None          # nothing observes it: it can never be DELIVERED
            by_mission.setdefault(p["mission_id"], []).append(rid)
            continue
        open_here = [r for r in by_mission.get(p.get("mission_id"), []) if states[r] == "OPEN"]
        if kind == "mission.observed" and p.get("passed") is True:
            for rid in open_here:
                if remaining[rid] is not None:
                    remaining[rid].discard(p.get("check_id"))
        elif kind == "human.refusal_honored" and states.get(p.get("request_id")) == "OPEN":
            states[p["request_id"]] = "DECLINED"
        elif kind == "decision.withdrawn" and states.get(p.get("request_id")) == "OPEN":
            rid = p["request_id"]
            states[rid] = "DELIVERED" if remaining[rid] == set() else "WITHDRAWN"
        elif kind == "mission.achieved":
            for rid in open_here:
                states[rid] = "DELIVERED" if remaining[rid] == set() else "ENDED"
        elif kind == "mission.lifecycle" and p.get("state") in ("ABANDONED", "SUPERSEDED"):
            for rid in open_here:
                states[rid] = "ENDED"
    return states


def handoff_state(journal: Journal, handoff: dict) -> str:
    """One handoff's state (``handoff_states``)."""
    return handoff_states(journal).get(handoff["request_id"], "OPEN")


def work_queue(journal: Journal, now: datetime, person_id: str | None = None, *,
               overdue_after: timedelta | None = None) -> list[dict]:
    """Every routed handoff with its state at ``now``: OPEN work is READY in the person's working hours and OFF_HOURS
    outside them (with when it becomes ready), and WAITING while a dependency from another person is undelivered.
    With ``overdue_after``, an undelivered handoff that later steps of its mission wait on (``unblocks``) and that has
    stood open longer than that since it became available is marked ``overdue_blocker``: the founder's cue, never a
    reminder GREG sends anyone. Closed work keeps its ``handoff_states`` state (DELIVERED, DECLINED, WITHDRAWN,
    ENDED) and is never READY or overdue: a handoff of an abandoned mission is not put in front of anyone. With
    ``person_id``, only that person's handoffs, oldest first. Read-only: it derives everything from the ledger."""
    routed = [e.payload for e in journal.replay("work.handoff_routed")]
    states = handoff_states(journal)
    rows = []
    for h in routed:
        if person_id is not None and h["person"]["person_id"] != person_id:
            continue
        state = states[h["request_id"]]
        waiting = [d for d in h["depends_on"] if states.get(d.get("request_id")) not in ("DELIVERED", None)]
        if state == "OPEN":
            state = "WAITING" if waiting else ("READY" if on_hours(h["person"]["hours"], now) else "OFF_HOURS")
        overdue = overdue_after is not None and state in ("READY", "OFF_HOURS") and bool(h.get("unblocks")) and \
            now - instant(h["available_from"]) > overdue_after
        rows.append({**h, "state": state, "waiting_on": waiting, "overdue_blocker": overdue,
                     **({"ready_at": iso(next_window(h["person"]["hours"], now))} if state == "OFF_HOURS" else {})})
    return rows


def chain_deficit(receipt: dict, registry) -> dict:
    """The withheld methods a composed chain's recipe needs, shaped as the receipt ``_cognition_ask`` reads.

    A chain stops at its first abstaining stage, so asking only for that stage's method would interrupt the founder
    once per stage. Every operation the recipe lists is mapped to the catalogued families that run it; those built
    and verified but not attached are named together."""
    from greg.cognition.catalog import FAMILIES
    from greg.cognition.composition import RECIPES
    recipe = receipt.get("recipe")
    operations = RECIPES.get(recipe, {}).get("operations", ()) if isinstance(recipe, str) else ()
    rows = []
    for family, spec in sorted(FAMILIES.items()):
        cid = "cognition." + family
        if set(spec[1]) & set(operations) and cid in registry.manifests and registry.state.get(cid) != "ATTACHED":
            rows.append({"method": cid, "eligible": False, "reason": f"state {registry.state.get(cid)}"})
    stage = next((st.get("stage") for st in receipt.get("stages") or []
                  if st.get("abstention_state") == "CAPABILITY_DEFICIT"), None)
    return {"alternative_methods_considered": rows, "chain_recipe": recipe, "abstained_stage": stage,
            "epistemic_class": f"composed ({recipe})", "missing_information": [str(receipt.get("reason", ""))]}


class MissionEngine:
    """One tick = one bounded turn of every active mission's feedback loop."""

    def __init__(self, *, journal: Journal, office: AuthorityOffice, registry, secrets, workspace_root: Path,
                 read_roots: tuple, genesis=None, max_actions_per_tick: int = 1, deliver_root: Path | None = None,
                 artifact_root: Path | None = None):
        self.journal, self.office, self.registry, self.secrets = journal, office, registry, secrets
        self.workspace_root, self.read_roots = Path(workspace_root), tuple(Path(p) for p in read_roots)
        self.deliver_root = Path(deliver_root) if deliver_root else None
        self.artifact_root = Path(artifact_root) if artifact_root else None
        self.genesis, self.max_actions_per_tick = genesis, max_actions_per_tick
        self.book = MissionBook(journal)
        self._stop_check = None
        self.selector = None          # the Body installs Goal Gravity here; None keeps the static order
        # greg.background.Background when the Body's main loop runs a long adapter off its turn; None runs every
        # dispatch inline (the Body's own tick() callers, the tests that drive a Body turn by turn)
        self.background = None
        # greg.background.OffTurnBuilds when the Body's main loop runs a Genesis builder call off its turn; None
        # calls every builder inline
        self.builds = None

    # -- founder inputs (already signature-verified by the body) ---------------
    def register(self, spec: dict, command_digest: str) -> str:
        spec = validate_mission(spec)
        mid = spec["mission_id"]
        existing = self.book.missions.get(mid)
        if existing:
            if existing.command_digest == command_digest or existing.spec == spec:
                return mid
            raise MissionError("mission id already bound to different founder intent; supersede explicitly")
        cone = LightCone.from_dict(spec["light_cone"])
        for s in (s for s in spec["strategies"] if "compensate" in s):   # its class is the manifest's, never claimed
            manifest = self.registry.manifests.get(s["compensate"]["capability"])
            outside = compensation_outside(cone, s["compensate"], manifest.consequence_class) if manifest \
                else ["its capability is not registered, so its consequence class is unknown"]
            if outside:
                raise MissionError(f"strategy {s['action_id']} compensation: " + "; ".join(outside))
        self.journal.record("mission.registered", {"mission_id": mid, "spec": spec,
                                                   "command_digest": command_digest}, key=mid)
        self.book.rebuild()
        return mid

    def lifecycle(self, body: dict, command_digest: str):
        mid, state = body.get("mission_id"), body.get("state")
        if mid not in self.book.missions or state not in LIFECYCLE_STATES:
            raise MissionError("unknown mission or lifecycle state")
        mission = self.book.missions[mid]
        if mission.status in TERMINAL:
            # Only this same signed end, re-applied after a body died between its record and its withdrawals below,
            # passes: it finishes them. Any other command on an ended mission is refused.
            if mission.ended_command != command_digest:
                raise MissionError("terminal mission cannot change lifecycle")
            ended = self.journal.retained("mission.lifecycle", command_digest)
        else:
            ended = self.journal.record("mission.lifecycle", {"mission_id": mid, "state": state,
                                                              "reason": body.get("reason", ""),
                                                              "command_digest": command_digest}, key=command_digest)
            self.book.rebuild()
        if state in ("ABANDONED", "SUPERSEDED"):
            # The founder ended the mission: its own attach asks, and its steps' questions about corrected inputs, no
            # longer ask for anything. Only those: an ended
            # mission's compensations still wait for approvals of their own, and a body-level attach ask (no
            # mission_id) may stand for other missions. Dated by the end itself, so a replay records the same fact.
            for request in self.book.open_requests():
                if request.get("kind") in ("CAPABILITY_ATTACH", "CORRECTED_INPUT") and request.get("mission_id") == mid:
                    rid = request["request_id"]
                    self.journal.record("decision.withdrawn", {
                        "request_id": rid, "mission_id": mid, "at": ended.occurred_at,
                        "why": f"the founder ended the mission ({state}); this "
                               + ("attach" if request["kind"] == "CAPABILITY_ATTACH" else "input")
                               + " was asked only for it",
                        "evidence": {"command_digest": command_digest}}, key=[rid, "withdrawn", "mission-ended"])
            self.book.rebuild()

    def answer(self, body: dict, command_digest: str, *, signer: str = "founder"):
        rid, answer = body.get("request_id"), body.get("answer")
        request = self.book.requests.get(rid)
        if request is None or answer not in DECISION_ANSWERS:
            raise MissionError("unknown decision request or answer")
        if request["kind"] in asks.FOUNDER_KEY_ANSWERS and signer != "founder":
            raise MissionError(asks.FOUNDER_KEY_ANSWERS[request["kind"]])
        if rid in self.book.withdrawn:
            raise MissionError("request withdrawn: " + self.book.withdrawn[rid]["why"])
        if rid in self.book.answers:
            if self.book.answers[rid]["answer"] == answer:
                return  # duplicate approval: no duplicate action
            raise MissionError("decision already answered differently")
        if request["kind"] in NOT_ANSWERABLE:
            raise MissionError(NOT_ANSWERABLE[request["kind"]])
        if request["kind"] == "RECONCILIATION" and not answer.startswith("reconcile_"):
            raise MissionError("reconciliation requests take reconcile_* answers")
        if request["kind"] != "RECONCILIATION" and answer.startswith("reconcile_"):
            raise MissionError("reconcile answers apply only to reconciliation requests")
        # The row counts once Body.apply records this command's acceptance (MissionBook re-derives it from the
        # signature). Its identity is its own content, so the only row that can hold it is this exact record: a row
        # anyone else wrote under the request id or the command's digest cannot refuse the founder's answer. A row
        # an interrupted apply already wrote under the request id (bodies before fold-time re-verification) is this
        # same record and is not written twice.
        record = answer_record(request, body, command_digest)
        retained = self.journal.retained("decision.answered", rid)
        if retained is None or retained.payload != record:
            self.journal.record("decision.answered", record)
        self.book.rebuild()

    # -- the multi-person work fabric (section 41): a roster the founder sets, read by every later routing ---------
    def set_roster(self, roster: dict, command_digest: str) -> dict:
        """Record the founder's roster (``validate_roster``). The latest one routes later handoffs; a handoff already
        routed keeps the person and hours it was routed with. A roster grants no authority and contacts no one."""
        roster = validate_roster(roster)
        self.journal.record("work.roster", {"roster": roster, "roster_digest": sha256_json(roster),
                                            "command_digest": command_digest,
                                            "authority": "none: GREG contacts, hires and pays no one"},
                            key=[command_digest, sha256_json(roster)])
        return roster

    def roster(self) -> dict | None:
        latest = self.journal.replay("work.roster")
        return latest[-1].payload if latest else None

    def exclude_strategy(self, mission_id: str, action_id: str, reason: str, critique_ref: str):
        self.journal.record("mission.strategy_excluded", {"mission_id": mission_id, "action_id": action_id,
                                                          "reason": reason[:300], "critique_ref": critique_ref},
                            key=[mission_id, action_id, critique_ref])
        self.book.rebuild()

    # -- timing and asks for a persistent goal bound to signed missions (greg/goal_gravity.py) ---
    def observe_now(self, mission_id: str, now: datetime, *, cause: str) -> bool:
        """Pull a mission's next read-only observation forward (a goal bound to it woke).

        Timing only: scope, light cone, budget and strategies are unchanged, and the observation
        still goes through the Gate. A paused or terminal mission is the founder's and is never
        touched; a mission already due needs no pull. A mission waiting on the founder's answer to
        an APPROVAL may be pulled, one pull pending at a time: it then re-observes and repairs its
        other checks inside its cone while the decision stays open (``_prepare``); the asked scope
        itself still runs only after a signed approve."""
        if not self._pullable(mission_id, now):
            return False
        self.journal.record("mission.schedule", {"mission_id": mission_id, "next_observe_at": iso(now),
                                                 "cause": str(cause)[:300]},
                            key=[mission_id, "observe-now", str(cause)[:300]])
        self.book.rebuild()
        return True

    def _pullable(self, mission_id: str, now: datetime) -> bool:
        self.book.rebuild()
        m = self.book.missions.get(mission_id)
        if m is None or m.status in TERMINAL or m.paused:
            return False
        if self._awaiting_approval(m):
            return m.pull is None
        return bool(m.next_observe_at) and datetime.fromisoformat(m.next_observe_at.replace("Z", "+00:00")) > now

    def defer_pull(self, mission_id: str, now: datetime, *, cause: str, due: datetime) -> bool:
        """Keep a pull that came too soon after the last one until ``due`` (greg/goal_gravity.py rate-limits pulls).
        One is owed at a time: the observation it leads to is later than all the evidence that arrived meanwhile.
        A mission ``observe_now`` would not touch owes none. Timing only, like ``observe_now``."""
        if not self._pullable(mission_id, now) or self.book.missions[mission_id].owed_pull is not None:
            return False
        self.journal.record("mission.pull_deferred", {"mission_id": mission_id, "cause": str(cause)[:300],
                                                      "due": iso(due), "at": iso(now)},
                            key=[mission_id, "pull-deferred", str(cause)[:300]])
        self.book.rebuild()
        return True

    def release_pull(self, mission_id: str, now: datetime, *, why: str) -> bool:
        """Release a goal's pending pull unserved (greg/goal_gravity.py: no open, admitted, unstopped goal binds
        the mission any more, e.g. the founder revoked or stopped it). The mission returns to its own loop:
        while it waits on an APPROVAL it only waits, as a mission no goal is bound to does."""
        self.book.rebuild()
        m = self.book.missions.get(mission_id)
        if m is None or (m.pull is None and m.owed_pull is None):
            return False
        pull = m.pull if m.pull is not None else m.owed_pull["due"]
        self.journal.record("mission.pull_released", {"mission_id": mission_id, "pull": pull,
                                                      "why": str(why)[:300], "at": iso(now)},
                            key=[mission_id, "pull-released", pull])
        self.book.rebuild()
        return True

    def strategy_scope(self, mission_id: str, action_id: str, *, now: datetime) -> dict:
        """The exact Gate scope of one founder-signed static strategy, and why it lies outside the cone.

        The digest is the one ``AuthorityOffice.act`` derives for the same strategy (consequence class
        from the capability manifest, never from the caller), so an approve of it is the approval the
        mission itself would ask for. Strategies bound to another action's output have no exact scope
        before they run and are refused here."""
        return strategy_scope(self.book.missions.get(mission_id), self.registry.manifests, action_id, now=now)

    def _manifest_for(self, s: dict):
        """A strategy's capability manifest: the signed capability, else one Genesis attached for its function."""
        manifest = self.registry.manifests.get(s.get("capability"))
        if manifest is None and s.get("function") and self.genesis is not None:
            manifest = self.genesis.find_attached(s["function"])
        return manifest

    def _askable(self, m: "MissionState | None", mission_id: str, action_id: str, *, now: datetime) -> dict:
        """The exact scope of a strategy the founder may be asked about ahead of the mission's loop, or
        MissionError saying why not. One predicate for ``request_decision`` and ``ask_refusal``."""
        if m is None or m.status in TERMINAL or m.paused:
            raise MissionError(f"mission {mission_id} is unknown, closed or paused: nothing to ask for it")
        scope = self.strategy_scope(mission_id, action_id, now=now)
        if not scope["outside_cone"]:
            raise MissionError(f"{action_id} is inside the mission's light cone: it needs no founder decision")
        if scope["scope_digest"] in m.rejected_scopes:
            raise MissionError("the founder already rejected this exact scope")
        # AuthorityOffice.act refuses such an act before the cone, so the mission never asks about it: an approve
        # asked for ahead of its loop could change nothing on this body.
        refused = AuthorityOffice.precheck(self.registry.manifests[scope["capability"]], target=scope["target"],
                                           params=scope["strategy"].get("params", {}))
        if refused is not None:
            raise MissionError(f"{action_id} cannot act here ({refused[0]}): {refused[1]}"[:400])
        # The mission's own selection never picks an excluded or failed strategy (tick: "in m.failed or in
        # m.excluded"), nor one that advances no check its loop pursues, so it would never ask for (or run)
        # one; asking ahead of it must not either: an approve could change nothing.
        if action_id in m.excluded:
            raise MissionError(f"the founder excluded {action_id} by a signed critique: {m.excluded[action_id]}"[:400])
        if action_id in m.failed:
            raise MissionError(f"{action_id} is not selectable now: {m.failed[action_id]}"[:400])
        pursued = pursued_checks(m.spec)
        checks = set(scope["strategy"].get("advances", [])) & pursued
        if not checks:
            raise MissionError(f"{action_id} advances {sorted(scope['strategy'].get('advances', []))}, none of which "
                               f"the mission's loop pursues ({sorted(pursued)}): it would never run it")
        # Only the move the mission's own selection would run next for these checks may be asked about ahead:
        # one consequential decision is one ask, and its approve is what the mission then runs.
        held = {s["action_id"] for s in m.spec["strategies"] if set(s["advances"]) & checks and self._held(m, s)}
        first = first_choice(m.spec, checks, manifest_for=self._manifest_for,
                             records=routing.track_record(self.journal), failed=m.failed, excluded=m.excluded,
                             held=held, demotions=improvement.strategy_demotions(self.journal))
        if first != action_id:
            raise MissionError(f"for {', '.join(sorted(checks))} the mission's own selection runs {first} first, not "
                               f"{action_id}: it would ask for (or run) {first}, so an approve of {action_id} could "
                               "change nothing")
        for rid, r in self.book.requests.items():
            other = next((x for x in m.spec["strategies"] if x["action_id"] == r.get("action_id")), None)
            if r.get("kind") == "APPROVAL" and r.get("mission_id") == mission_id and other is not None \
                    and r.get("scope_digest") != scope["scope_digest"] and rid not in self.book.answers \
                    and rid not in self.book.withdrawn and set(other["advances"]) & checks:
                raise MissionError(f"an open APPROVAL ({rid}, {other['action_id']}) already asks about "
                                   f"{', '.join(sorted(set(other['advances']) & checks))}: one decision, one ask")
        return scope

    def ask_refusal(self, mission_id: str, action_id: str, *, now: datetime) -> str | None:
        """Why ``request_decision`` would refuse to ask about this strategy now, or None. Records nothing."""
        self.book.rebuild()
        try:
            self._askable(self.book.missions.get(mission_id), mission_id, action_id, now=now)
        except MissionError as exc:
            return f"MissionError: {exc}"
        return None

    def request_decision(self, mission_id: str, action_id: str, *, why: str, recommendation: str, now: datetime,
                         evidence: dict | None = None, quoted: tuple = ()) -> str:
        """Ask the founder ahead of time about one signed strategy whose exact scope is outside the cone.

        This is the engine's own APPROVAL ask: the same deterministic request id (mission, APPROVAL,
        exact scope), the same contract and the same one-ask-per-scope rule, so when the mission's
        loop later reaches the strategy it finds this request instead of asking again. Asking grants
        nothing and executes nothing; an approve adds exactly this scope to the mission's approved
        scopes, used only when the mission's own feedback loop selects the strategy. A paid scope
        includes the mission's spend state (#157), so its approve funds one run: once that run, or
        any other spend, changes the state, the mission asks again before spending again."""
        self.book.rebuild()
        m = self.book.missions.get(mission_id)
        scope = self._askable(m, mission_id, action_id, now=now)
        s, cost = scope["strategy"], scope["cost_usd"]
        resource = None
        if cost > 0:
            from types import SimpleNamespace
            records = routing.track_record(self.journal)
            routing_decision = {"chosen": action_id, "reliability": routing.reliability(records.get(scope["capability"])),
                                "asked_ahead_of_the_mission_loop": True}
            resource = self._spend_ask(m, s, SimpleNamespace(reasons=scope["outside_cone"]), routing_decision)
            if evidence:
                resource = {**resource, "evidence": {**resource["evidence"], **evidence}}
        return self._request(
            m, kind="APPROVAL", scope_digest=scope["scope_digest"], move_digest=scope["move_digest"],
            action_id=action_id, why=(why or "; ".join(scope["outside_cone"]))[:400],
            recommendation=recommendation[:400],
            alternatives=[x["action_id"] for x in m.spec["strategies"] if x["action_id"] != action_id][:5]
            + ["reject: the mission will try alternatives or ask again"],
            requested={"capability": scope["capability"], "target": scope["target"],
                       "consequence_class": scope["consequence_class"], "cost_usd": s.get("cost_usd", 0.0),
                       # the same reach the loop's ask shows: one scope has one request, whichever path asks first
                       **exact_reach(scope["capability"], s.get("params", {})),
                       **({"spend": f"${cost:.2f} for this one action"} if cost > 0 else {})},
            now=now, resource=resource, evidence=evidence, quoted=quoted, params=s.get("params", {}))

    # -- the loop ---------------------------------------------------------------
    def tick(self, now: datetime, *, should_stop=None) -> list[dict]:
        """One turn per mission. ``should_stop`` is consulted before every mission step (from #112) and, within a
        step, before each sensor, before a repair or a capability formation and before an action (``_admit``): a stop that arrives mid-tick,
        during one of a mission's own sensors included, admits no further dispatch."""
        self._stop_check = should_stop
        self.book.rebuild()
        summary = []
        order = sorted(self.book.missions.values(), key=lambda m: (-m.spec.get("priority", 0), m.mission_id))
        if self.selector is not None:
            # Goal Gravity orders the signed missions (greg.gravity.select); it never adds or drops one.
            ranked = list(dict.fromkeys(mid for mid in self.selector(order) if mid in self.book.missions))
            order = [self.book.missions[mid] for mid in ranked] + [m for m in order if m.mission_id not in ranked]
        seen = self.background.recorded if self.background is not None else 0
        for m in order:
            if self.background is not None and self.background.recorded != seen:
                # A dispatch handed off earlier recorded its outcome while this turn handed off another one: the
                # copies sorted above predate that record, so every mission is stepped from the book as it is now
                # (integrator intake review of #273, item 1).
                seen = self.background.recorded
                self.book.rebuild()
            m = self.book.missions.get(m.mission_id, m)
            running = self.background.busy(m.mission_id) if self.background is not None else None
            if running is None and self.builds is not None:
                running = self.builds.busy(m.mission_id)
            if running is not None:
                # Its adapter (or its Genesis builder call) is still running off the turn: the mission is not
                # stepped (its write-ahead intent or its build reservation is in flight, not the trace of a body
                # killed inside a call) until the outcome is recorded or the build's result is taken.
                summary.append({"mission_id": m.mission_id, "state": "WORKING", "action": running["action_id"],
                                "attempt": running["attempt"], "since": iso(running["since"])})
                continue
            if should_stop is not None and should_stop():
                summary.append({"mission_id": m.mission_id, "state": "NOT_STEPPED", "why": "stop requested"})
                continue
            try:
                summary.append({"mission_id": m.mission_id, **self._step_off_turn_builds(m, now)})
            except StopRequested:
                # The step ends where the stop found it. Every record it made stands on its own, as it does for a
                # body killed at that point, and the next start takes the mission up from the ledger.
                summary.append({"mission_id": m.mission_id, "state": "NOT_STEPPED",
                                "why": "stop requested during this step; it dispatched nothing further"})
        return summary

    def _admit(self) -> None:
        """Called inside a step before it dispatches or repairs anything more: a stop that has arrived ends it here.

        A step is many calls long (each sensor, then the action they decide). Before this, only the start of a step
        read the stop, so a founder STOP delivered while a sensor ran still let the same step's remaining sensors
        and its action through the Gate."""
        if self._stop_check is not None and self._stop_check():
            raise StopRequested()

    def _step_off_turn_builds(self, m: MissionState, now: datetime) -> dict:
        """Step one mission; a Genesis builder call it starts runs off the turn (greg.background.OffTurnBuilds).

        The step ends at the call, as it would for a body killed inside it; the call's result is taken on the
        mission's next step, which resumes the same open deficit. Without ``builds`` every call stays inline."""
        if self.builds is None or self.genesis is None:
            return self._step(m, now)
        self.genesis.off_turn = self.builds
        try:
            self.genesis.settle_served_builds(m.mission_id, now)
            return self._step(m, now)
        except BuildHandedOff as handed:
            entry = self.builds.busy(m.mission_id) or {"action_id": f"genesis.build:{handed.function}",
                                                       "attempt": None, "since": now}
            return {"state": "WORKING", "action": entry["action_id"], "attempt": entry["attempt"],
                    "since": iso(entry["since"]), "deficit_id": handed.deficit_id, "build": handed.build}
        finally:
            self.genesis.off_turn = None

    def interrupt_withdrawn(self, now: datetime) -> list[dict]:
        """Interrupt the running dispatches whose authority the founder withdrew while they ran (caller holds the turn).

        A founder cancel of the mission (LIFECYCLE ABANDONED or SUPERSEDED) and the dispatched capability leaving the
        ATTACHED state (a founder detach, or a quarantine: either makes it unusable for a new dispatch) stop its
        adapter: the worker is terminated and its outcome recorded UNCERTAIN, then reconciled. A pause does not
        interrupt an act the Gate already admitted (greg.background). Each interruption is recorded once."""
        if self.background is None or not self.background.running:
            return []
        self.book.rebuild()
        done = []
        for mid, entry in sorted(self.background.running.items()):
            m = self.book.missions.get(mid)
            cid = entry.get("capability")
            why = (f"the founder ended the mission ({m.status}) while its worker ran" if m is not None and m.status
                   in ("ABANDONED", "SUPERSEDED") else
                   f"{cid} became {self.registry.state.get(cid)} (no longer attached) while it ran"
                   if cid is not None and cid in self.registry.manifests
                   and self.registry.state.get(cid) != "ATTACHED" else None)
            if why is not None and self.background.interrupt(mid, why):
                record = {"mission_id": mid, "action_id": entry["action_id"], "attempt": entry["attempt"],
                          "capability": cid, "why": why, "at": iso(now)}
                self.journal.record("mission.dispatch_interrupted", record,
                                    key=[mid, entry["action_id"], entry["attempt"], "interrupted"])
                done.append(record)
        return done

    def _ledger_reader(self):
        from greg.ventures import LedgerReader
        return LedgerReader(self.journal) if self.journal is not None else None

    def _context(self, m: MissionState, manifest) -> InvocationContext:
        # worker.appraise reads the ledger to bind a retained WorkOrder to its canonical commission receipt, as the
        # separate appraiser does: evidence a stopped body wrote before its receipt is never accepted (H.G11).
        return InvocationContext(workspace=self.workspace_root / m.mission_id.replace(":", "_"),
                                 read_roots=self.read_roots, secrets=self.secrets, manifest=manifest,
                                 deliver_root=self.deliver_root, learned=improvement.learned(self.journal),
                                 # ledger access: memory, artifacts, cognition and the body's own records. The organ
                                 # bridges that render or check against the Mind's receipts (the venture memo, the
                                 # DALEOBANKS restatement) and the evaluator that binds a retained WorkOrder to its
                                 # commission receipt get a reader that cannot write
                                 journal=self._ledger_reader() if manifest.capability_id in ("venture.assess",
                                                                                             "daleobanks.verify",
                                                                                             "worker.appraise")
                                 else self.journal if manifest.capability_id in ("memory.precedents", "daleobanks.outcome")
                                 or manifest.capability_id.startswith(("artifact.", "cognition.", "pipeline.", "institution.",
                                                                       "organ.", "foundry.", "market.")) else None,
                                 artifact_root=self.artifact_root, stop_check=self._stop_check,
                                 # eligibility view for the Mind, and for the evaluator that asks it
                                 capability_registry=self.registry if manifest.capability_id.startswith("cognition.")
                                 or manifest.capability_id == "worker.appraise" else None,
                                 cognition_model=getattr(self, "cognition_model", None),
                                 egress=getattr(self, "egress", None) if manifest.capability_id in CONFINED_EGRESS else None,
                                 worker_confinement=getattr(self, "worker_confinement", "required"))

    def _inert_interruption(self, m: MissionState, strategy: dict, manifest) -> dict:
        """The standing-reconciliation proof for an UNCERTAIN dispatch (greg.workers.inert_interruption_proof)."""
        from greg.workers import inert_interruption_proof
        prior = sum(1 for e in self.journal.replay("mission.action")
                    if e.payload.get("mission_id") == m.mission_id
                    and e.payload.get("action_id") == strategy["action_id"]
                    and e.payload.get("route") == "standing_reconciliation")
        return inert_interruption_proof(spec=m.spec, strategy=strategy, capability_id=manifest.capability_id,
                                        consequence_class=manifest.consequence_class,
                                        mission_workspace=self.workspace_root / m.mission_id.replace(":", "_"),
                                        prior=prior)

    def _request(self, m: MissionState, *, kind: str, scope_digest: str, action_id: str | None, why: str,
                 recommendation: str, alternatives: list | None = None, requested: dict, now: datetime,
                 resource: dict | None = None, evidence: dict | None = None, quoted: tuple = (),
                 instance: dict | None = None, consequence: str = "the mission waits; no action is taken",
                 move_digest: str | None = None, params: dict | None = None, compensation: bool = False) -> str:
        """One escalation per exact scope, recorded through the founder-ask contract (greg/asks.py).

        ``resource`` makes it a section-60 resource ask: evidence, costed options with their
        expected effects, the recommendation's expected effect and uncertainty. Everything
        Alfonso signed in the mission is exempt from the wording screen. An APPROVAL also records
        the move it asks about without the spend state (``move_digest``; the scope digest when
        none is given, which is the same for an unpaid scope), so a goal still finds its ask, and
        the answer to it, after the mission spends. ``instance`` binds the
        request to one occurrence inside its scope (a RECONCILIATION names the one dispatch it
        settles), so an answer about one occurrence is never reused for another (#178). ``params`` are the params
        an APPROVAL's scope digest binds; the ask keeps a bounded view of them for the founder (``params_view``).
        ``compensation`` marks an APPROVAL whose approve runs the compensation signed with ``action_id``, never
        that action again, so the surfaces name it that way. Display only, like the params view."""
        epoch = 0
        while True:
            rid = "req-" + sha256_json({"mission": m.mission_id, "kind": kind, "scope": scope_digest,
                                        **({"epoch": epoch} if epoch else {}),
                                        **({"instance": instance} if instance is not None else {})})[7:31]
            if rid not in self.book.withdrawn and rid not in self.book.consumed \
                    and not (kind in NOT_ANSWERABLE and rid in self.book.answers):
                break
            epoch += 1  # the same discrepancy returned after healing, a paid approval used, or a legacy answer
            # closed an unanswerable ask: a new escalation
        if rid in self.book.requests:
            return rid  # one escalation per exact scope; waiting creates no spam
        why = why.strip() or f"{kind.lower().replace('_', ' ')} needs your decision"   # never an empty ask
        message = {"request_id": rid, "mission_id": m.mission_id, "kind": kind, "action_id": action_id,
                   "scope_digest": scope_digest, "why_now": why, "recommendation": recommendation,
                   "alternatives": alternatives, "authority_requested": requested,
                   "consequence_of_no_response": consequence,
                   "created_at": iso(now), "reality_status": "RECORDED_LOCAL_MESSAGE"}
        if kind == "APPROVAL":
            message["move_digest"] = move_digest or scope_digest
            if params is not None:
                message["bound_params"] = params_view(params)
            if compensation:
                message["compensation"] = True
        if evidence is not None:
            message["evidence"] = evidence
        if resource is not None:
            message.update(resource)
            message["alternatives"] = [o["option"] for o in resource["options"]]
        founder_words = [a.get("reason", "") for a in self.book.answers.values() if a.get("mission_id") == m.mission_id]
        asks.record(self.journal, message, quoted=asks.founder_text([m.spec, m.mission_id, founder_words,
                                                                     list(m.excluded.values()), list(quoted)]))
        return rid

    def _generation(self, m: MissionState, kind: str) -> int:
        # Blocks and unblocks are facts per occurrence: the same blocker after an unblock is a new block,
        # never deduplicated into the old one (which silently left the mission unblocked).
        return sum(1 for e in self.journal.replay(kind) if e.payload["mission_id"] == m.mission_id)

    def _block(self, m: MissionState, blocker: dict):
        if m.blocker != blocker:
            self.journal.record("mission.blocked", {"mission_id": m.mission_id, "blocker": blocker},
                                key=[m.mission_id, blocker, self._generation(m, "mission.unblocked")])
            m.blocker = blocker

    def _unblock(self, m: MissionState, why: str):
        self.journal.record("mission.unblocked", {"mission_id": m.mission_id, "resolved": m.blocker, "why": why},
                            key=[m.mission_id, "unblock", m.blocker, self._generation(m, "mission.blocked")])
        m.blocker = None

    def _finish_withdrawal(self, m: MissionState) -> MissionState:
        """Lift a blocker whose request was withdrawn but whose mission was never unblocked.

        Each withdraw site (``_prepare``, ``_watch_while_blocked``, ``_honor_refusal``) records decision.withdrawn
        and then mission.unblocked as separate appends. A body that died between them left a blocker nothing could
        lift: ``answer`` refuses a withdrawn request, ``_blocker_resolved`` waits for an answer, and no ask is open,
        so the founder was told nothing is needed. The rest of the withdrawal is finished from the retained facts,
        recording exactly what the site would have (so it is idempotent): an honored refusal's exclusion, then the
        unblock. Normal handling resumes, and may raise a new ask."""
        rid = m.blocker["request_id"]
        honored = next((e.payload for e in self.journal.replay("human.refusal_honored")
                        if e.payload["mission_id"] == m.mission_id and e.payload["request_id"] == rid), None)
        if honored is not None:              # _honor_refusal: the person's refusal stands, for good
            self._exclude_refused(m, honored)
        self._unblock(m, self.book.withdrawn[rid]["why"])
        self.book.rebuild()
        return self.book.missions[m.mission_id]

    def _exclude_refused(self, m: MissionState, honored: dict):
        """The exclusion an honored refusal records, derived only from that record (so re-recording is idempotent)."""
        evidence = honored["evidence"]
        self.journal.record("mission.strategy_excluded", {
            "mission_id": m.mission_id, "action_id": honored["action_id"],
            "reason": "declined by the person: " + honored["detail"][:200],
            "critique_ref": "refusal:" + (evidence[0] if evidence else honored["request_id"])},
            key=[m.mission_id, honored["action_id"], "refusal"])

    def _blocker_resolved(self, m: MissionState) -> tuple[bool, str]:
        b = m.blocker
        if b["type"] in ("decision", "reconciliation"):
            if b["request_id"] in self.book.withdrawn:   # e.g. its signer device was revoked: the answer counts no more
                return False, "the request was withdrawn: " + str(self.book.withdrawn[b["request_id"]].get("why"))[:200]
            answer = self.book.answers.get(b["request_id"])
            return (answer is not None, f"founder answered {answer['answer']}" if answer else "awaiting founder")
        if b["type"] == "capability" and b.get("capabilities"):     # a chain's withheld methods: every one must run
            unusable = [c for c in b["capabilities"] if not self.registry.usable(c)[0]]
            return (not unusable, f"every method the chain needs is attached" if not unusable
                    else f"still withheld: {', '.join(unusable)}")
        if b["type"] == "capability":
            ok, why = self.registry.usable(b["capability_id"]) if b.get("capability_id") else (False, "none")
            if not ok and self.genesis is not None and b.get("function"):
                # the rule that decides whether a mission arriving now has this need (Genesis.serving), never only
                # what this blocker offered: a fitting method that could not run when the mission blocked (founder-
                # detached, unregistered, unavailable) serves it once it can, whatever its function name
                served = self.genesis.serving(m.mission_id, b["function"])
                if served is not None:
                    return True, f"{served} now serves {b['function']}"
                if self.genesis.construction_ready(b["function"]):
                    # once: the engine a construction needs was attached, so Genesis can now form it
                    return True, "the engine this function is constructed over is now attached"
                lifted = " ".join(e.payload.get("why", "") for e in self.journal.replay("mission.unblocked")
                                  if e.payload["mission_id"] == m.mission_id)
                fresh = [k for k in self.genesis.recovered_for(b["function"]) if k not in lifted]
                if fresh:   # once per recovery: re-admission is offered under the mission's own scope
                    return True, f"recovered and eligible again: {fresh[0]}"
                return False, why
            return ok, why
        if b["type"] == "correction":
            return self._correction_lifted(m)
        if b["type"] == "no_strategy":
            return self._reevaluate_no_strategy(m)
        if b["type"] == "outage":                # _after_outage re-runs the search when its back-off elapses
            return False, "host outage: the search re-runs after the back-off"
        if b["type"] == "human_work":            # an answer is not the work; only observing the deliverable is
            return False, f"awaiting the deliverable for {b['function']}; GREG does not perform or fake it"
        return False, "unknown blocker"

    @staticmethod
    def _unreadable(manifest) -> dict:
        return {"type": "no_strategy", "why": f"sensor {manifest.capability_id} is not read-only"}

    def _reevaluate_no_strategy(self, m: MissionState) -> tuple[bool, str]:
        """Whether observing now would stop at this same blocker again (it holds, and stays one retained fact) or
        something changed (it is lifted, and that observation says what the mission waits on now, if anything). Asked
        of the first check ``_observe`` would stop at, over the sensors resolved now. Records nothing."""
        for check in m.current_checks():
            manifest = self._resolve(check["sensor"])[0]
            if manifest is None:
                return True, "a capability an earlier check needs is missing"      # _observe reports that one first
            if manifest.consequence_class != "read_only":
                if m.blocker == self._unreadable(manifest):
                    return False, m.blocker["why"]
                return True, self._unreadable(manifest)["why"]                     # another cause: its own blocker
        return True, "every check's sensor is read-only now"

    def _schedule(self, m: MissionState, now: datetime, seconds: int):
        at = iso(now + timedelta(seconds=seconds))
        self.journal.record("mission.schedule", {"mission_id": m.mission_id, "next_observe_at": at},
                            key=[m.mission_id, "schedule", at])
        m.next_observe_at = at

    def _awaiting_approval(self, m: MissionState) -> bool:
        """Blocked on the founder's still-open answer to an APPROVAL for one exact strategy scope."""
        b = m.blocker or {}
        rid = b.get("request_id")
        return (b.get("type") == "decision" and bool(b.get("action_id")) and rid not in self.book.answers
                and rid not in self.book.withdrawn and (self.book.requests.get(rid) or {}).get("kind") == "APPROVAL")

    def _withdraw_spent_paid_asks(self, m: MissionState, now: datetime) -> MissionState:
        """A paid APPROVAL names the spend state it was asked at (#157); once the mission spends, an approve of it
        could fund nothing. Withdraw it (a body event, never a founder answer) so every open ask is one an approve
        can run; when it was the blocker, the loop goes on and asks again at the current spend."""
        stale = []
        for rid, r in self.book.requests.items():
            if r.get("kind") != "APPROVAL" or r.get("mission_id") != m.mission_id or rid in self.book.answers \
                    or rid in self.book.withdrawn or r.get("move_digest", r.get("scope_digest")) == r.get("scope_digest"):
                continue                       # another mission's, answered, withdrawn, unpaid, or recorded before
            evidence = r.get("evidence") if isinstance(r.get("evidence"), dict) else {}
            state = evidence.get("budget") if isinstance(evidence.get("budget"), dict) else None
            # The ask recorded booked spend and reservations apart (#178); what an approve must fund is their sum.
            asked_at = float(state.get("spent_usd", 0.0)) + float(state.get("reserved_usd", 0.0)) if state else 0.0
            if state is None or (abs(asked_at - m.committed_usd) < 1e-9
                                 and state.get("budget_usd") == m.cone.budget_usd):
                continue
            stale.append((rid, state))
        for rid, state in stale:
            why = (f"the mission has spent since this paid move was asked (${float(state.get('spent_usd', 0.0)) + float(state.get('reserved_usd', 0.0)):.2f} "
                   f"then, ${m.committed_usd:.2f} now): an approve of it could fund nothing, so it is asked again at the "
                   "current spend")
            self.journal.record("decision.withdrawn", {"request_id": rid, "mission_id": m.mission_id, "why": why,
                                                       "at": iso(now)}, key=[rid, "withdrawn"])
            if (m.blocker or {}).get("request_id") == rid:
                self._unblock(m, why)
        if stale:
            self.book.rebuild()
            m = self.book.missions[m.mission_id]
        return m

    def _inside_cone(self, m: MissionState, s: dict, now: datetime) -> bool:
        """A static strategy whose exact scope the mission's signed light cone admits now (no decision needed)."""
        try:
            return not strategy_scope(m, self.registry.manifests, s["action_id"], now=now)["outside_cone"]
        except MissionError:
            return False

    def _prepare(self, m: MissionState, now: datetime) -> dict:
        """Permitted preparation while the founder decides (a goal pulled this mission, Mission F; or, with no pull,
        the mission's own observation slot came due: founder directive 2026-11-22, Mind item 1).

        The mission re-observes its current checks through the Gate and pursues the failing checks the
        awaited strategy does not advance, with in-cone static strategies only. The decision stays open
        and its blocker stays in place; nothing new is asked. The pull stays pending while a repair
        awaits its re-observation and is served (``mission.prepared``) once nothing more can be done."""
        pending = m.blocker["action_id"]
        rid = m.blocker["request_id"]
        failing, evidence = self._observe(m, now)
        if failing is None:                  # the sensor itself needs a capability or a decision
            return {"state": "BLOCKED", "blocker": m.blocker}
        self.book.rebuild()
        m = self.book.missions[m.mission_id]
        self._record_routing_outcomes(m)
        awaited = next((set(s["advances"]) for s in m.spec["strategies"] if s["action_id"] == pending), set())
        observed = {c["check_id"] for c in m.current_checks()}
        if awaited and awaited <= observed and not awaited & failing:
            # The world already satisfies what the awaited move would do (no GREG action): the ask is moot.
            # Withdrawn as _watch_while_blocked withdraws one (a body event, never a founder answer); the
            # awaited move never runs on it, and the same scope returning later is a new escalation.
            why = ("world re-observed while preparing: every check the awaited move advances now passes without "
                   "any GREG action")
            self.journal.record("decision.withdrawn", {"request_id": rid, "mission_id": m.mission_id, "why": why,
                                                       "evidence": evidence, "at": iso(now)}, key=[rid, "withdrawn"])
            self._unblock(m, why)
            self.book.rebuild()
            if failing:
                return {"state": "RESUMED", "withdrawn": rid, "still_failing": sorted(failing)}
            return self._setpoint_reached(self.book.missions[m.mission_id], now, evidence)
        other = failing - awaited - set(self.sensor_errors)
        if other:
            done = self._pursue(m, now, other, evidence, prepare_for=pending)
            if done.get("state") == "ACTED":
                return {"state": "PREPARING", "awaiting": rid, "action": done["action"], "repairing": sorted(other)}
            if done.get("state") not in ("NOTHING_TO_PREPARE", "REPLANNING"):
                return done                  # e.g. an uncertain outcome now needs reconciliation
        self.journal.record("mission.prepared", {"mission_id": m.mission_id, "awaiting": rid, "pull": m.pull,
                                                 "still_failing": sorted(failing), "at": iso(now)},
                            key=[m.mission_id, "prepared", m.pull if m.pull is not None else ["cadence", iso(now)]])
        return {"state": "WAITING", "blocker": m.blocker, "prepared": True, "still_failing": sorted(failing)}

    def _observation_due(self, m: MissionState, now: datetime) -> bool:
        """An unpulled preparation pass is due once per cadence from the last one for the open question.

        Timed from its own ``mission.prepared`` record, never by moving ``next_observe_at``: an answer the founder
        signs in between is acted on at once, not after the slot a preparation pass would have pushed out."""
        if m.next_observe_at and now < datetime.fromisoformat(m.next_observe_at.replace("Z", "+00:00")):
            return False
        rid = m.blocker["request_id"]
        last = [e.payload["at"] for e in self.journal.replay("mission.prepared")
                if e.payload["mission_id"] == m.mission_id and e.payload.get("awaiting") == rid
                and e.payload.get("pull") is None]
        # The first pass is timed from the ask itself: the ask re-observed every check, so a pass on the next tick
        # would only re-read them (a cognition sensor would re-run its compile).
        since = last[-1] if last else (self.book.requests.get(rid) or {}).get("created_at")
        if not since:
            return True
        cadence = m.spec["closure"].get("cadence_seconds", 3600)
        return now >= datetime.fromisoformat(since.replace("Z", "+00:00")) + timedelta(seconds=cadence)

    def _step(self, m: MissionState, now: datetime) -> dict:
        if m.status in TERMINAL:
            if m.status == "ACHIEVED":
                return {"state": m.status}
            if self._recover_dispatch(m, now) is not None:
                # The founder ended the mission before the restarted body stepped it: a dispatch the Gate claimed
                # and the body never recorded is settled from the Gate's record first, as on a live mission. What
                # ran is then on the mission's record, so it is compensated or reconciled like any other action.
                self.book.rebuild()
                m = self.book.missions[m.mission_id]
            if (m.blocker or {}).get("type") == "reconciliation" and m.blocker["request_id"] in self.book.withdrawn:
                # Its answer no longer counts (the device that signed it was revoked before it was recorded): the
                # block is lifted and the same dispatch is asked about again, below, before anything is undone.
                m = self._finish_withdrawal(m)
            if m.uncertain and self._unsettled(m) is not None:
                # A question lost to a crash, or a reconciliation block a later decision displaced (the horizon's
                # SCOPE_RENEWAL), is asked (an open one reused) before anything is undone.
                self._resume_unsettled(m, now, displace=True)
                self.book.rebuild()
                m = self.book.missions[m.mission_id]
            if m.blocker and m.blocker.get("type") == "reconciliation":
                # Nothing is undone before the founder says what an interrupted dispatch did: compensation
                # waits for the answer, and an answer that arrives with or after the end is still recorded.
                if m.blocker["request_id"] not in self.book.answers:
                    return {"state": m.status, "compensation": [{"state": "AWAITING_RECONCILIATION",
                                                                 "request_id": m.blocker["request_id"]}]}
                asked_again = self._record_reconciliation(m, now)
                if asked_again is not None:
                    return {**asked_again, "state": m.status}
                self._unblock(m, "founder reconciliation recorded after the mission ended")
                self.book.rebuild()
                m = self.book.missions[m.mission_id]
            return {"state": m.status, **self._compensate(m, now)}
        if m.paused:
            return {"state": "PAUSED"}
        recovered = self._recover_dispatch(m, now)  # killed inside a dispatch: the Gate's record decides (#178 H3)
        if recovered is not None:
            return recovered
        resumed = self._resume_unsettled(m, now)     # no blocker: a question a crash lost comes first
        if resumed is not None:
            return resumed
        resumed = self._resume_interrupted_deficit(m, now)   # killed inside the search an action's deficit started
        if resumed is not None:
            return resumed
        m = self._withdraw_spent_paid_asks(m, now)   # a paid ask the mission's spend has made unfundable
        # A shared body-level ask is not this mission's to finish: when it lapses, _shared_ask_lapsed asks about the
        # rest of the need with every candidate kept (#184).
        if m.blocker and m.blocker.get("request_id") in self.book.withdrawn and not m.blocker.get("shared_ask"):
            reconciling = m.blocker.get("type") == "reconciliation"
            m = self._finish_withdrawal(m)
            if reconciling:
                # The answer about an interrupted dispatch no longer counts (its signer device was revoked before
                # the answer was recorded): that dispatch is asked about again before anything is observed or run.
                resumed = self._resume_unsettled(m, now)
                if resumed is not None:
                    return resumed
        # An open reconciliation stays the blocker past the horizon: its answer is recorded first, then renewal.
        if datetime.fromisoformat(m.cone.horizon.replace("Z", "+00:00")) <= now and \
                (m.blocker or {}).get("type") != "reconciliation":
            self._block(m, {"type": "decision", "request_id": self._request(
                m, kind="SCOPE_RENEWAL", scope_digest=sha256_json({"horizon": m.cone.horizon}), action_id=None,
                why="the mission mandate horizon expired", recommendation="renew with a new signed MISSION",
                requested={"horizon": "extend", "spend": "none beyond the renewed mission's own budget"}, now=now,
                resource={"resource": "mandate", "evidence": {"horizon": m.cone.horizon, "observed_at": iso(now),
                                                             "spent_usd": m.spent_usd,
                                                             **({"reserved_usd": m.reserved_usd}
                                                                if m.reserved else {}),
                                                             "budget_usd": m.cone.budget_usd},
                          "expected_effect": "the mission resumes inside a renewed, founder-signed mandate",
                          "uncertainty": "GREG cannot know whether this goal still matters to you; its value is "
                                         "not re-measured here",
                          "options": [
                              {"option": "renew with a new signed MISSION", "cost": "none in money; your signature",
                               "expected_effect": "the mission resumes with the scope and budget you sign"},
                              {"option": "renew with narrower scope", "cost": "none in money; your signature",
                               "expected_effect": "the mission resumes with less authority"},
                              self._abandon_option(m)]}),
                "why": "mandate expired", "reconsider": "founder renews or abandons"})
            return {"state": "BLOCKED", "blocker": m.blocker}
        if m.blocker and m.blocker.get("type") == "outage":
            return self._after_outage(m, now)
        if m.blocker and m.blocker.get("type") == "correction":
            return self._while_corrected(m, now)
        if m.blocker and m.blocker.get("failing_checks") and not self._blocker_resolved(m)[0]:
            return self._watch_while_blocked(m, now)
        # A no_strategy blocker that still holds is kept while the mission observes below, so its readable checks and
        # any missing capability are still seen; ``_block`` records nothing for a blocker already in place.
        holds = (m.blocker or {}).get("type") == "no_strategy" and not self._blocker_resolved(m)[0]
        if m.blocker and not holds:
            resolved, why = self._blocker_resolved(m)
            if not resolved and self._shared_ask_lapsed(m):
                # the shared ask no longer stands for this mission's need and part of it was never decided: that part
                # is asked about once, on another standing ask naming an undecided candidate or on the mission's own
                # ask naming only those; an attach of any method that fits the need still resolves it
                self._escalate_capability(m, m.blocker["function"], m.blocker.get("capability_id"),
                                          self._deficit_purpose(m, m.blocker["function"]), now,
                                          keep=m.blocker.get("attach_candidates", ()))
                return {"state": "BLOCKED", "blocker": m.blocker}
            if not resolved:
                if self._awaiting_approval(m) and (m.pull is not None or self._observation_due(m, now)):
                    # Preparation dispatches while the APPROVAL stays open: a question a crash lost comes first.
                    # A goal's pull brings it forward; without one it runs at the mission's own cadence, so the
                    # founder's one open question never idles the checks the awaited move does not advance
                    # (founder directive 2026-11-22, Mind item 1: "ask one precise question, then continue the
                    # parts that can move independently").
                    resumed = self._resume_unsettled(m, now, displace=True)
                    if resumed is not None:
                        return resumed
                    return self._prepare(m, now)
                return {"state": "WAITING", "blocker": m.blocker, "why": why}
            if m.blocker["type"] == "capability" and not m.blocker.get("shared_ask") \
                    and not self._closed(m.blocker["request_id"]):
                # this mission's own attach ask is moot once a capability resolves it; a shared ask stays open for
                # its other uses
                rid = m.blocker["request_id"]
                self.journal.record("decision.withdrawn", {"request_id": rid, "mission_id": m.mission_id,
                                                           "why": f"resolved: {why}", "evidence": [], "at": iso(now)},
                                    key=[rid, "withdrawn", "resolved"])
            if m.blocker["type"] == "reconciliation":
                asked_again = self._record_reconciliation(m, now)
                if asked_again is not None:
                    return asked_again
            lifted = m.blocker
            self._unblock(m, why)
            self.book.rebuild()
            m = self.book.missions[m.mission_id]
            if lifted["type"] == "capability" and lifted.get("function") and self.genesis is not None \
                    and self.genesis.serving(m.mission_id, lifted["function"]) is None:
                # Lifted because a construction's engine was attached (or a capability recovered): form the
                # construction now, since the step that reported the deficit does not repeat. It still waits for
                # its own attach. A need something now serves (Genesis.serving: an attached capability, or for a
                # cognition residual a fitting method that can run) is not re-formed: the next step uses it.
                function = lifted["function"]
                purpose = f"construction of {function} over its attached engine"
                formed, deferred = self._form(m, function, now, lambda: self.genesis.resolve(
                    mission=m, function=function, purpose=purpose, now=now), purpose=purpose)
                if deferred:
                    return {"state": "BLOCKED", "blocker": m.blocker}
                if formed is None:
                    waiting = [c.capability_id for c in self.registry.by_function(function)
                               if self.registry.state[c.capability_id] == "VERIFIED"]
                    self._escalate_capability(m, function, waiting[-1] if waiting else None, purpose, now,
                                              awaiting=bool(waiting))
                    return {"state": "BLOCKED", "blocker": m.blocker}
        if m.next_observe_at and now < datetime.fromisoformat(m.next_observe_at.replace("Z", "+00:00")):
            return {"state": "WAITING", "until": m.next_observe_at}

        failing, evidence = self._observe(m, now)
        if failing is None:
            return {"state": "BLOCKED", "blocker": m.blocker}
        # Fresh observations may reveal a surprise; decide on the updated truth.
        self.book.rebuild()
        m = self.book.missions[m.mission_id]
        self._record_routing_outcomes(m)
        if not failing:
            return self._setpoint_reached(m, now, evidence)
        repaired = self._self_repair(m, now)
        if repaired is not None:
            return repaired
        # What this pass may pursue. A reading the evidence could not decide is not pursued (below). Neither is a
        # check whose formed sensor capability itself faulted, whichever way the fault reached this pass (the sensor
        # call failed, or the Mind's answer named the construction that faulted): no strategy mends the instrument
        # that reads it, and self-repair replaces that capability on its second strike.
        pursuable = failing - self.inconclusive - set(self.capability_faults)
        # The pass re-observes, and pursues nothing, in two cases. Every failing check is a sensor error other than
        # a fault the Mind named: the rule as it was, which a Mind-named fault never met because it was recorded as
        # measured. Or nothing is left to pursue. A sensor the capability refused beside a Mind-named fault keeps
        # its route, as it did when that fault counted as a measured failure.
        errors = set(failing) if not pursuable or failing <= set(self.sensor_errors) - self.mind_faults else set()
        if errors and errors == failing:
            # The world was not measured; that is not a failed goal. Back off and
            # re-observe; escalate once after repeated measurement failure.
            # Readings of the mission's other checks (measured and passing) neither extend nor break the streak:
            # before, one passing check beside one unmeasurable check reset it every tick, so the founder was never
            # asked and the mission re-observed forever.
            # The streak counts observation rounds, not readings: three unmeasurable checks are one round, not
            # three (review of #209, E3).
            # A round the Mind declined (``declined``: a compile receipt with no answer and no host stop) ends the
            # streak like a measured reading. It is recorded as unmeasured so that nobody is blamed for it, but the
            # sensor did not fail to read: counted, a deficit followed by one stalled pass would be two rounds.
            rounds = []
            for obs in reversed([e.payload for e in self.journal.replay("mission.observed")
                                 if e.payload["mission_id"] == m.mission_id]):
                if obs["check_id"] not in errors:
                    continue
                if measured(obs) or obs.get("declined"):
                    break
                if obs.get("at") not in rounds or obs.get("at") is None:
                    rounds.append(obs.get("at"))
            streak = len(rounds)
            if streak >= 3:
                rid = self._request(m, kind="SENSOR_FAILURE", scope_digest=sha256_json(sorted(errors)), action_id=None,
                                    why="the mission cannot measure its success checks",
                                    recommendation="repair or replace the sensor capability, or revise the check",
                                    alternatives=["attach another capability for this function", "abandon"],
                                    requested={"checks": sorted(errors)}, now=now)
                # watched like a NO_STRATEGY block: re-read at the mission's cadence, and resumed when the sensor
                # reads again (section IX scenario 7: before, a fixed world stayed unread until the founder answered)
                self._block(m, {"type": "decision", "request_id": rid, "why": "repeated sensor failure",
                                "reconsider": "founder repairs sensing, or the sensor reads again",
                                "failing_checks": sorted(errors), "sensing": True})
                return {"state": "BLOCKED", "blocker": m.blocker}
            self._schedule(m, now, 30 * streak or 30)
            return {"state": "SENSOR_RETRY", "checks": sorted(errors)}
        # A reading the evidence could not decide (INSUFFICIENT, or a construction the host stopped) is not pursued
        # and closes nothing. Before, it rode along with another check's real failure: its strategies were dispatched
        # and the failure closure named it as "re-observed failing" (review of #196, J1). A sensor the capability
        # refused keeps its route: a strategy may create what it reads (a catalog's offer before its discover).
        # A check whose formed sensor capability itself faulted is left out too (``pursuable`` above). Before, such a
        # check rode along with another check's real failure, and the completed write that advances it was dispatched
        # a second time, over whatever the world then held.
        return self._pursue(m, now, pursuable, evidence)

    def _settle_uncertain(self, m: MissionState, s: dict, manifest, aid: str, attempt: int, scope_digest: str,
                          now: datetime, record: dict | None = None) -> dict:
        """An UNCERTAIN dispatch of a non-retry-safe action, never retried blind: settled by the founder's standing
        mandate when the retained facts prove it inert, else one reconciliation question for exactly this attempt.
        Called when the dispatch is recorded, and again after a restart that found the record unsettled."""
        proof = self._inert_interruption(m, s, manifest) if manifest is not None else \
            {"holds": False, "predicates": {"founder_mandate": False}}
        if proof["holds"]:
            # The founder signed a standing mandate for exactly this class, and the retained facts prove the
            # interrupted run could not have left a consequence: settle it with the proof, retry once.
            self.journal.record("mission.action", {
                "mission_id": m.mission_id, "action_id": aid, "attempt": attempt,
                "status": "RECONCILED_NOT_EXECUTED", "capability": manifest.capability_id,
                "reconciles": {"proposal_id": (record or {}).get("proposal_id"), "grant_id": (record or {}).get("grant_id")},
                "route": "standing_reconciliation", "dispatch_route": manifest.route, "receipt": None,
                "at": iso(now), "mandate": m.command_digest, "proof": proof, "cost_usd": 0.0,
                "reasons": ["standing reconciliation: a consequence-inert interruption, settled under the "
                            "founder-signed mission mandate"]},
                key=[m.mission_id, aid, "standing", attempt])
            return {"state": "RETRYING", "action": aid, "why": "standing reconciliation of an inert interruption"}
        settled = self._retry_reconciliation(m, s, manifest, aid, attempt, record, now)
        if settled is not None:
            return settled
        unmet = [k for k, ok in proof["predicates"].items() if not ok]
        # One reconciliation per dispatch (#178 H1): the request names this attempt's proposal and grant, so the
        # answer settles exactly this dispatch and a later uncertain dispatch opens its own request.
        record = record or {}
        dispatch = {"attempt": attempt, "proposal_id": record.get("proposal_id"), "grant_id": record.get("grant_id")}
        reserved = record.get("reserved_usd")
        capability = manifest.capability_id if manifest is not None else record.get("capability")
        # What the founder learns before answering, from #178's one wording (a metered run's cap is booked either way).
        recommendation, booked_by_answer = reconciliation_terms(capability, float(reserved or 0.0),
                                                                self._interrupted_output(record))
        rid = self._request(m, kind="RECONCILIATION", scope_digest=scope_digest, action_id=aid,
                            why="an action may or may not have executed before an interruption"
                            + ("; GREG could not settle it under your standing mandate: " + ", ".join(unmet)
                               if proof["predicates"]["founder_mandate"] else ""),
                            recommendation=recommendation,
                            alternatives=["reconcile_executed", "reconcile_not_executed"],
                            requested={"action_id": aid, **dispatch}, now=now, instance=dispatch,
                            evidence={"dispatch": dispatch, "reasons": list(record.get("reasons", []))[:3],
                                      **({"reserved_usd": reserved, "booked_usd_by_answer": booked_by_answer}
                                         if reserved is not None else {}),
                                      "budget": {"spent_usd": m.spent_usd, "budget_usd": m.cone.budget_usd}})
        self._block(m, {"type": "reconciliation", "request_id": rid, "action_id": aid, **dispatch,
                        "scope_digest": scope_digest, "capability": manifest.capability_id if manifest else None,
                        "why": "uncertain completion; no blind retry",
                        "reconsider": "founder reconciliation decision"})
        return {"state": "BLOCKED", "blocker": m.blocker}

    def _retry_reconciliation(self, m: MissionState, s: dict, manifest, aid: str, attempt: int,
                              record: dict | None, now: datetime) -> dict | None:
        """The founder-signed bounded retry (greg/retry.py, Decision 1 of 2026-12-15): when GREG's own retained
        evidence establishes that the interrupted attempt collected and committed nothing, the attempt is reconciled
        as not executed with that proof, its signed cap stays booked, and the next tick dispatches the retry under a
        fresh grant. Anything the evidence does not establish is left to the founder's reconciliation (None)."""
        if manifest is None or retry.config(s) is None:
            return None
        record = record or {}
        reserved = float(record.get("reserved_usd", signed_cost(m.spec, aid)) or 0.0)
        # The figure every "not executed" books (reconciled_booking): the cap, or the run's own report when it is higher.
        # Counted against the signed ceiling too, so a run that overspent leaves no room and the founder is asked.
        booked = reconciled_booking(manifest.capability_id, "reconcile_not_executed", reserved,
                                    self._interrupted_output(record))["cost_usd"]
        spent = sum(float(e.payload.get("cost_usd", 0.0) or 0.0) for e in self.journal.replay("mission.action")
                    if e.payload.get("mission_id") == m.mission_id and e.payload.get("action_id") == aid
                    and e.payload.get("status") in ("DONE", "RECONCILED_NOT_EXECUTED"))
        proof = retry.proof(strategy=s, capability_id=manifest.capability_id,
                            consequence_class=manifest.consequence_class,
                            mission_workspace=self.workspace_root / m.mission_id.replace(":", "_"), attempt=attempt,
                            grant_id=record.get("grant_id"), spent_on_strategy_usd=spent + max(booked, reserved), now=now)
        if not proof["holds"]:
            return None
        self.journal.record("mission.action", {
            "mission_id": m.mission_id, "action_id": aid, "attempt": attempt,
            "status": "RECONCILED_NOT_EXECUTED", "capability": manifest.capability_id,
            "reconciles": {"proposal_id": record.get("proposal_id"), "grant_id": record.get("grant_id")},
            "route": "retry_reconciliation", "dispatch_route": manifest.route, "receipt": None,
            "at": iso(now), "mandate": m.command_digest, "proof": proof, "cost_usd": booked,
            "spend_basis": "the interrupted attempt's signed cap, booked: a metered provider may have spent while "
                           "it ran" if booked else "unmetered: nothing booked",
            "reasons": ["bounded retry: GREG's retained evidence establishes the interrupted attempt collected and "
                        "committed nothing; reconciled under the founder-signed retry allowance"]},
            key=[m.mission_id, aid, "retry", attempt])
        return {"state": "RETRYING", "action": aid, "why": "bounded retry after an evidence-established non-execution"}

    def _resume_unsettled(self, m: MissionState, now: datetime, *, displace: bool = False) -> dict | None:
        """A dispatch recorded UNCERTAIN whose settlement never became durable: the body died after that record
        and before its reconciliation question (or the block on it) was retained. Settle it now, exactly as the
        dispatch would have, instead of letting the next tick dispatch the next attempt with no answer.

        ``displace``: another blocker (a goal's open APPROVAL during preparation, the horizon's SCOPE_RENEWAL on an
        ended mission) stands where the reconciliation block would have been. It is lifted first, as the dispatch
        itself would have replaced it, so the question comes before anything else is dispatched or undone; the
        lifted decision stays open and is asked again by the path that raised it."""
        if (m.blocker or {}).get("type") == "reconciliation" or (m.blocker is not None and not displace):
            return None
        unsettled = self._unsettled(m)
        if unsettled is None:
            return None
        if m.blocker is not None:
            self._unblock(m, "an interrupted dispatch is reconciled before anything else is dispatched or undone")
            self.book.rebuild()
            m = self.book.missions[m.mission_id]
        return self._settle_uncertain(m, *unsettled, now, record=m.uncertain.get(unsettled[2]))

    def _unsettled(self, m: MissionState):
        """The first non-retry-safe action whose latest record is UNCERTAIN: (strategy, manifest, action id,
        attempt, scope digest), or None."""
        for aid, record in sorted(m.uncertain.items()):
            strategy = next((x for x in m.spec["strategies"] if x["action_id"] == aid), None)
            manifest = self.registry.manifests.get(record.get("capability"))
            if manifest is None and strategy is not None:
                manifest = self._manifest_for(strategy)
            if strategy is None or (manifest is not None and manifest.retry_safe):
                continue
            return strategy, manifest, aid, record["attempt"], record.get("scope_digest")
        return None

    def _inputs(self, m: MissionState, s: dict) -> tuple[tuple[dict, list, list], tuple | None]:
        """A strategy's typed inputs, resolvable and consumable now: signed ``bind`` edges, then inline
        ``$from_action`` references, both read from this mission's retained Gate receipts, and every
        producer's output accepted by its independent appraiser where it has one (``_handoff_hold``).
        Returns (bound params, bindings, sources) and the inline resolution (or None). Raises Unbound or
        BindingError while an input cannot be used: the one hold rule ``_pursue`` selects under and
        ``_askable`` asks ahead under."""
        from greg.computer import program_refusals
        from greg.pipeline import BindingError, resolve
        refused = program_refusals(s)        # a mission retained from before the program gate: held, never run
        if refused:
            raise BindingError("; ".join(refused))
        bound = self._bind(m, s) if s.get("bind") else (s.get("params", {}), [], [])
        resolve(bound[0], self.journal, m.mission_id)
        inline = resolve(s.get("params", {}), self.journal, m.mission_id) \
            if inline_refs(s.get("params", {})) else None
        links = [(b["from_action"], b["from_receipt"]) for b in bound[1] if "from_action" in b]
        links += [(p["action_id"], p["receipt"]) for p in (inline[1] if inline else [])]
        holds = [h for h in (self._handoff_hold(m, producer, receipt) for producer, receipt in links) if h]
        if holds:
            raise Unbound("; ".join(holds))
        corrected = self._correction_hold(m, s["action_id"], [*bound[2], *(r for _, r in links)])
        if corrected is not None:       # an output corrected after delivery is never consumed silently
            raise CorrectionHold(corrected)
        return bound, inline

    def _correction_hold(self, m: MissionState, step: str, receipts, role: str = "action") -> dict | None:
        """The open evidence correction that holds this step consuming any of these receipts (greg/corrections.py),
        or None: a later reading requalifying it, or a standing approve of this step's own ask, lifts it."""
        from greg.corrections import consumption_hold
        return consumption_hold(self.journal, receipts, mission_id=m.mission_id, step=step, role=role,
                                approved=m.approved_scopes)

    def _ask_corrected_input(self, m: MissionState, step: str, hold: dict, now: datetime, role: str = "action") -> str:
        """The founder's question about one held step: may it use this one corrected input. Asked when a step is
        held, so no step waits on an answer nobody was asked for."""
        return self._request(
            m, kind="CORRECTED_INPUT", scope_digest=hold["scope_digest"], action_id=None,
            why=f"{step} would use an output corrected after delivery ({hold['class']}): {hold['why']}"[:600],
            recommendation="reject, or leave it, unless you know the output is right despite the correction",
            alternatives=["wait: a later reading that requalifies it, or a new input, releases the step by itself",
                          "sign a mission that reads another source"],
            requested={"command": None, "spend": "none", "step": step, "input": hold["receipt"]},
            evidence={"step": step, "role": role, "cause_id": hold["cause_id"], "class": hold["class"], "input": hold["receipt"],
                      **({"content": hold["content"]} if hold.get("content") else {})},
            consequence=f"{step} stays held and the mission keeps observing; nothing is undone",
            quoted=(hold["why"],), now=now)

    def _close_corrected_input(self, m: MissionState, step: str, now: datetime, role: str = "action") -> None:
        """Withdraw this step's open CORRECTED_INPUT asks once nothing holds it: they ask about nothing any more."""
        for rid, r in list(self.book.requests.items()):
            if r.get("kind") == "CORRECTED_INPUT" and r.get("mission_id") == m.mission_id \
                    and [(r.get("evidence") or {}).get(k) for k in ("role", "step")] == [role, step] \
                    and rid not in self.book.answers and rid not in self.book.withdrawn:
                self.journal.record("decision.withdrawn", {
                    "request_id": rid, "mission_id": m.mission_id, "at": iso(now),
                    "why": "the step is no longer held: its input was requalified or produced again, or it is not "
                           "needed"}, key=[rid, "withdrawn"])

    def _held(self, m: MissionState, s: dict) -> bool:
        from greg.pipeline import BindingError
        try:
            self._inputs(m, s)
        except (Unbound, BindingError):
            return True
        return False

    def _bind(self, m: MissionState, s: dict) -> tuple[dict, list, list]:
        """Resolve a strategy's typed input edges from retained Gate receipts of this mission.

        The source is the latest DONE action of the named strategy; its output is read from
        the canonical ledger, never from a cache or the adapter's memory. Only param values
        change: capability, target, cost and consequence class stay exactly as signed."""
        latest = {}   # action_id -> receipt of its latest DONE; None when the founder reconciled it unreceipted
        for event in self.journal.replay("mission.action"):
            data = event.payload
            if data.get("mission_id") == m.mission_id and data.get("status") == "DONE":
                latest[data["action_id"]] = data.get("receipt")
        params = json.loads(json.dumps(s.get("params", {})))
        bindings, sources = [], []
        for edge in s["bind"]:
            if protected_param(edge["param"]):   # a mission retained from before registration refused this
                raise Unbound(f"bind onto {edge['param']} is refused: {protected_param(edge['param'])!r} is protected "
                              "and stays a founder-signed literal")
            if "check_id" in edge["from"]:
                source = edge["from"]["check_id"]
                passing = [e.payload["receipt"] for e in self.journal.replay("mission.observed")
                           if e.payload.get("mission_id") == m.mission_id and e.payload.get("check_id") == source
                           and e.payload.get("passed") and e.payload.get("receipt")]
                receipt = passing[-1] if passing else None
                if receipt is None:
                    raise Unbound(f"check {source} has no passing observation yet")
            else:
                source = edge["from"]["action_id"]
                if source not in latest:
                    raise Unbound(f"{source} has no completed action yet")
                receipt = latest[source]
                if receipt is None:     # never an older receipt: that output is not the latest execution's
                    raise Unbound(f"{source}'s latest execution was reconciled without a retained receipt; "
                                  "its output is unknown")
            record = self.office.ledger.find(receipt)
            if record is None or record.record_type != "receipt":
                raise Unbound(f"{source} receipt {receipt[:19]} is not on the ledger")
            result = record.payload.get("result", {})
            whole = artifact_output(result, self.artifact_root, source=source) if edge.get("by") == "artifact" else None
            value = bound_value(edge, result.get("output"), whole,
                                recorded_cut=result.get("output_artifact") is not None)
            _set_path(params, edge["param"], value)
            bindings.append({"param": edge["param"], ("from_check" if "check_id" in edge["from"] else "from_action"): source,
                             "from_receipt": receipt,
                             "field": edge["from"]["field"], "value_sha256": sha256_json({"v": value}),
                             **({"from_artifact": result["output_artifact"]["address"]} if whole is not None else {})})
            sources.append(receipt)
        return params, bindings, sources

    def _handoff_hold(self, m: MissionState, producer: str, receipt: str) -> str | None:
        """Why a typed handoff may not consume ``producer``'s output (its retained ``receipt``) yet, or None.

        An output whose producer has an independent appraiser (APPRAISED_PRODUCERS) is consumed only after this
        mission observed that appraisal, later than the receipt, accept it: never before, never if it rejected.
        A producer without an appraiser hands over its receipted output (integrity evidence) as before."""
        strategy = next((x for x in m.spec["strategies"] if x["action_id"] == producer), None)
        rule = APPRAISED_PRODUCERS.get(strategy.get("capability")) if strategy else None
        if rule is None:
            return None
        appraiser, key, field, accepted = rule
        ledger = self.journal.ledger
        record = ledger.find(receipt)
        output = (record.payload.get("result") or {}).get("output") if record is not None else None
        instances = appraised_instances(strategy.get("capability"), output=output if isinstance(output, dict) else {})
        if record is not None and strategy.get("capability") == "worker.team":
            # Every member order the founder signed, not only those the receipt lists: a member that errored has no
            # entry in the receipt's ``members``, and its absence must hold the team's output, never skip it.
            instances = sorted(set(instances) | set(appraised_instances("worker.team", params=strategy.get("params", {}))))
        if record is None or not instances:
            return f"{producer}'s output has no independent appraisal ({appraiser}) in this mission"
        for instance in instances:               # a team: every member order, each judged alone
            hold = self._appraisal_hold(m, producer, record, appraiser, key, instance, accepted)
            if hold:
                return hold
        return None

    def _appraisal_hold(self, m, producer, record, appraiser, key, instance, accepted) -> str | None:
        ledger = self.journal.ledger
        checks = {c["check_id"] for c in m.spec["success_checks"] if c["sensor"].get("capability") == appraiser
                  and (c["sensor"].get("params") or {}).get(key) == instance}
        if not checks:
            return f"{producer}'s output has no independent appraisal ({appraiser} of {key} {instance!r}) in this mission"
        latest = None
        for event in self.journal.replay("mission.observed"):
            data = event.payload
            if data.get("mission_id") != m.mission_id or data.get("check_id") not in checks or not data.get("receipt"):
                continue
            seen = ledger.find(data["receipt"])
            if seen is not None and seen.seq > record.seq:
                latest = seen
        if latest is None:
            return f"awaiting the independent appraisal ({appraiser}) of {producer}'s output"
        verdict = ((latest.payload.get("result") or {}).get("output") or {}).get("verdict")
        if verdict != accepted:
            return (f"the independent appraisal of {producer}'s output is {verdict}, not {accepted}; "
                    "a rejected output is never consumed")
        return None

    def _self_repair(self, m: MissionState, now: datetime):
        """A formed capability that faults twice in a row on the same check is re-formed, not escalated."""
        self._admit()             # the sensors before it may have run for minutes
        for check_id, (manifest, detail, params) in sorted(self.capability_faults.items()):
            # Only faults of *this* implementation count: a replacement starts with a clean record.
            since = max((e.payload["at"] for e in self.journal.replay("deficit.resolved")
                         if e.payload["capability_id"] == manifest.capability_id), default="")
            streak = 0
            for obs in reversed([e.payload for e in self.journal.replay("mission.observed")
                                 if e.payload["mission_id"] == m.mission_id and e.payload["check_id"] == check_id]):
                if obs["at"] < since or not is_capability_fault(manifest, obs["detail"], obs.get("failure_class")):
                    break
                streak += 1
            if streak < 2:
                self.awaiting_repair.add(check_id)
                continue
            repaired, deferred = self._form(m, manifest.function, now, lambda: self.genesis.repair(
                mission=m, capability_id=manifest.capability_id, failure=detail, params=params, now=now),
                purpose=f"self-repair of {manifest.capability_id}")
            if deferred:
                return {"state": "BLOCKED", "blocker": m.blocker}
            if repaired is not None:   # the next tick re-measures with the re-formed capability
                return {"state": "REPAIRED", "replaced": manifest.capability_id, "by": repaired.capability_id}
            self._escalate_capability(m, manifest.function, None, f"self-repair of {manifest.capability_id}", now)
            return {"state": "BLOCKED", "blocker": m.blocker}
        return None

    def _observations_retained(self, mission_id: str, check_id: str) -> int:
        """How many observations of this check the journal retains, counting only events new since the
        last call (the count a replay of every mission.observed event gives)."""
        since = getattr(self.journal, "since", None)
        if since is None:            # a journal that can only replay: count all of them
            events, self._observed_cursor, restarted = self.journal.replay("mission.observed"), None, True
        else:
            events, self._observed_cursor, restarted = since(getattr(self, "_observed_cursor", None),
                                                             "mission.observed")
        if restarted:
            self._observed_counts = {}
        for e in events:
            key = (e.payload.get("mission_id"), e.payload.get("check_id"))
            self._observed_counts[key] = self._observed_counts.get(key, 0) + 1
        return self._observed_counts.get((mission_id, check_id), 0)

    def _observe(self, m: MissionState, now: datetime):
        failing, evidence = set(), []
        self.observed_failing = failing            # every check this pass did not measure passing
        sensor_errors = self.sensor_errors = set()
        inconclusive = self.inconclusive = set()   # the sensor read the world; the evidence could not decide
        # pursued like any failing check, never certified as one: an abstaining receipt, an input not resolvable yet
        unread = self.unread = set()
        self.capability_faults = {}
        self.mind_faults = set()        # checks whose fault the Mind's answer named (the sensor call itself was DONE)
        self.awaiting_repair = set()    # faulted checks at their first strike: self-repair acts on the second
        self.disagreements = {}
        for check in m.current_checks():
            self._admit()
            sensor = check["sensor"]
            failure_class = None          # typed where a capability failure was raised, when one was
            declined = None               # why the Mind gave no answer, where its receipt says the host did not stop it
            manifest, adapter, missing = self._resolve(sensor)
            if manifest is None:
                self._deficit(m, sensor, now, purpose=f"sensor for {check['check_id']}")
                return None, None
            if manifest.consequence_class != "read_only":
                self._block(m, self._unreadable(manifest))
                return None, None
            # A new observation must not reuse a prior sensor receipt merely
            # because the wall clock repeated its timestamp (clock freeze/NTP).
            # The journal survives process death; count only this check's
            # retained observations so each completed read gets a new attempt.
            attempt = self._observations_retained(m.mission_id, check["check_id"])
            from greg.pipeline import resolve, PendingInput, BindingError
            try:
                bound_params, input_bindings = resolve(sensor.get("params", {}), self.journal, m.mission_id)
                corrected = self._correction_hold(m, check["check_id"], [b.get("receipt") for b in input_bindings],
                                                  role="check")
                if corrected is not None:   # the sensor would read an output corrected after delivery: unread
                    from greg.corrections import hold_text
                    self._ask_corrected_input(m, check["check_id"], corrected, now, role="check")
                    raise BindingError(hold_text(corrected))
                if input_bindings:
                    self._close_corrected_input(m, check["check_id"], now, role="check")
            except (PendingInput, BindingError) as exc:
                failing.add(check["check_id"])
                unread.add(check["check_id"])
                self.journal.record("mission.input_wait", {"mission_id": m.mission_id,
                    "check_id": check["check_id"], "why": str(exc)}, key=[m.mission_id, check["check_id"], str(exc)])
                continue
            outcome = self.office.act(
                mission_id=m.mission_id, cone=m.cone, command_digest=m.command_digest, manifest=manifest,
                adapter=adapter, ctx=self._context(m, manifest), params=bound_params,
                target=sensor["target"], cost_usd=0.0, expected_outcome="observation captured",
                evidence_refs=[], attempt=f"{attempt}@{iso(now)}", spent_usd=m.committed_usd,
                approved_scopes=m.approved_scopes)
            if outcome.status != "DONE":
                if outcome.status in ("OUTSIDE_SCOPE", "NEEDS_DECISION"):
                    rid = self._request(m, kind="SENSOR_SCOPE", scope_digest=outcome.scope_digest, action_id=None,
                                        why=f"sensor for {check['check_id']} is outside the mission scope",
                                        recommendation="approve this exact read-only observation or narrow the check",
                                        alternatives=["reject and revise the success check"],
                                        requested={"capability": manifest.capability_id, "target": sensor["target"]},
                                        now=now)
                    self._block(m, {"type": "decision", "request_id": rid, "why": "; ".join(outcome.reasons)})
                    return None, None
                passed, detail = False, "sensor " + outcome.status + ": " + "; ".join(outcome.reasons)[:200]
                sensor_errors.add(check["check_id"])
                failure_class = outcome.failure_class
                if self.genesis is not None and is_capability_fault(manifest, detail, failure_class):
                    self.capability_faults[check["check_id"]] = (manifest, detail, sensor.get("params", {}))
                elif failure_class in ("transient", "budget_exceeded"):
                    # The host (or a resource ceiling) stopped the sensor call: the world was not measured. As on
                    # the Mind's path below, the check waits for a re-observation and no strategy is pursued for
                    # it; before, a completed write was dispatched again beside an unrelated real failure.
                    detail = f"sensor inconclusive ({failure_class}): {detail}"
                    inconclusive.add(check["check_id"])
            else:
                passed, detail = evaluate_receipt(check["predicate"], {"output": outcome.output,
                                                  "output_artifact": outcome.output_artifact}, self.artifact_root)
                if detail.startswith(INSUFFICIENT_EVIDENCE):
                    # The retained output cannot decide the check: the world was not measured. The sensor
                    # retry path re-observes and then asks the founder; no strategy is blamed.
                    detail = f"sensor inconclusive (incomplete evidence): {detail}"
                    sensor_errors.add(check["check_id"])
                    inconclusive.add(check["check_id"])
                if passed and unanswered(outcome.output) \
                        and reads_answer(outcome.output, check["predicate"].get("field", "")):
                    # The receipt carries no answer (the Mind declined, or the host stopped it), and the predicate
                    # reads the answer: what it found is the answer's absence, not a reading of the world. It is
                    # unmeasured, as a missing answer is under a predicate it fails (``why`` below): it never
                    # passes and never fails. Before, ``absent result.counterexample`` passed on a deficit and on
                    # a signed budget below the smallest step, and the mission closed ACHIEVED on a question
                    # nobody answered (review of 1c4a758c, N1). A predicate about the receipt's own state still
                    # reads it (``reads_answer``).
                    passed = False
                fault = outcome.output.get("capability_fault") if isinstance(outcome.output, dict) else None
                stopped = False      # this reading is already recorded as one a fault or the host kept from reading
                if not passed and isinstance(fault, dict) and self.genesis is not None \
                        and fault.get("capability_id") in self.registry.manifests:
                    # A construction the Mind invoked faulted: attribute it to that capability, so the
                    # same two-strike self-repair re-forms it (cognition itself did not fail).
                    formed = self.registry.manifests[fault["capability_id"]]
                    detail = f"{detail}; {str(fault.get('detail'))[:300]}"
                    failure_class = fault.get("failure_class")
                    if is_capability_fault(formed, detail, failure_class):
                        self.capability_faults[check["check_id"]] = (formed, detail, sensor.get("params", {}))
                        # The construction that reads this check faulted, so the world was not measured. It is
                        # recorded as a failed sensor call is: marked unmeasured and typed. Before, it was recorded
                        # as a measured failure. Its strategy was then blamed for it, the retry path never counted
                        # it (so nothing ever asked the founder), and a long predicate cut the fault's marker out
                        # of the kept detail, which hid the fault from self-repair.
                        detail = f"sensor inconclusive (capability fault): {detail}"
                        failure_class = failure_class or "executor_error"
                        sensor_errors.add(check["check_id"])
                        self.mind_faults.add(check["check_id"])
                        stopped = True
                    elif failure_class in ("transient", "budget_exceeded"):
                        # The host (or a resource ceiling) stopped the construction: the world was not
                        # measured. The SENSOR_RETRY path applies; no strategy is blamed for it.
                        detail = f"sensor inconclusive ({failure_class}): {detail}"
                        sensor_errors.add(check["check_id"])
                        inconclusive.add(check["check_id"])
                        stopped = True
                halted = None if stopped else host_stop(outcome.output)
                if halted:
                    # The receipt carries no answer because the host (or a resource ceiling) ended the compiled
                    # decision: a worker timed out, exited abnormally or could not be launched, or the compute
                    # budget ran out (the receipt's typed ``host_stop``, greg.cognition.compiler). The world was
                    # not measured, and a later read may succeed, so the reading takes the path of a construction
                    # the host stopped: SENSOR_RETRY with a back-off, and the founder asked once after three
                    # unmeasured rounds. Before, it was recorded as a measured failure, and a question with no
                    # strategy asked the founder for one the first time the host stalled.
                    # It counts as unmeasured whatever the predicate made of it. A predicate an empty receipt
                    # satisfies (``absent``, an equality with None) used to pass on such a reading, and the
                    # mission closed ACHIEVED on a question nobody had answered.
                    passed, failure_class = False, halted
                    detail = f"sensor inconclusive ({failure_class}): {detail}"
                    sensor_errors.add(check["check_id"])
                    inconclusive.add(check["check_id"])
                views = disagreement(outcome.output)
                if views and not passed:
                    self.disagreements[check["check_id"]] = {**views, "observation": outcome.receipt_hash}
                why = None if passed or stopped or halted else unanswered(outcome.output)
                if why:
                    # The receipt abstained: the world was not measured. The mission keeps its
                    # retry cadence (learned routing settles the lead engine's resource failure
                    # from these retries); _record_routing_outcomes never blames the strategy.
                    detail = f"sensor inconclusive ({why}): {detail}"
                    unread.add(check["check_id"])
                    if "host_stop" in outcome.output:
                        # A compile receipt says whether the host stopped it, and this one says it did not: the
                        # Mind declined (a deficit, a prohibition, a question for a person, missing inputs). That
                        # is no failed measurement, so it ends the run of unmeasured rounds the SENSOR_FAILURE
                        # question counts, as it did when it was recorded as a measured failure. A cortex receipt
                        # cannot say, and its abstentions count as before.
                        declined = why
            data = {"mission_id": m.mission_id, "check_id": check["check_id"], "passed": passed,
                    "detail": detail[:300], "receipt": outcome.receipt_hash, "rung": m.rung, "at": iso(now),
                    "capability": manifest.capability_id}     # the sensor as resolved (a spec may name a function)
            if failure_class is not None:
                data["failure_class"] = failure_class
            if declined is not None:
                data["declined"] = declined
            self.journal.record("mission.observed", data, key=[m.mission_id, check["check_id"], outcome.proposal_id])
            if outcome.receipt_hash:
                evidence.append(outcome.receipt_hash)
            if not passed:
                failing.add(check["check_id"])
        for r in list(self.book.requests.values()):      # a held step whose checks pass by another way asks nothing
            if r.get("kind") == "CORRECTED_INPUT" and r.get("mission_id") == m.mission_id \
                    and r["evidence"]["role"] == "action":
                step = r["evidence"]["step"]
                if not failing & set(next(s for s in m.spec["strategies"] if s["action_id"] == step)["advances"]):
                    self._close_corrected_input(m, step, now)
        return failing, evidence

    def _record_routing_outcomes(self, m: MissionState):
        """Close the routing loop: an executed strategy that did not change the world
        lowers its capability's reliability for every future mission.

        One outcome per receipted execution, corrected only by a material change. ``m.failed`` holds the latest
        observation's wording, which moves while the blame stands (another step moves the same check part way):
        re-recording it under the execution's fact identity raised EventError out of the tick and stopped a Body
        (draft #435, G.G5). A new wording of the same blame is not recorded; a material change (``routing.material``:
        the blame moves to another check, or the verdict, capability or receipt differs) is appended as a revision
        that names the record it ``supersedes``, so a changed outcome or a later correction is never dropped."""
        current = {(h.payload.get("mission_id"), h.payload.get("action_id"), h.payload.get("receipt")): h
                   for h in routing.current_outcomes(self.journal) if h.payload.get("receipt")}
        for aid, reason in m.failed.items():
            if not blames_strategy(reason):
                continue
            done = [e.payload for e in self.journal.replay("mission.action")
                    if e.payload["mission_id"] == m.mission_id and e.payload["action_id"] == aid
                    and e.payload["status"] == "DONE" and e.payload.get("capability")]
            # A founder reconciliation has no receipt: it is not a receipted execution to blame.
            if done and done[-1].get("receipt"):
                last = done[-1]
                # A dispatch the founder reconciled as executed has no receipt: it is identified by its attempt.
                which = last.get("receipt") or ["reconciled attempt", last["attempt"]]
                outcome = {"mission_id": m.mission_id, "action_id": aid, "capability": last["capability"],
                           "verdict": "ineffective", "receipt": last.get("receipt"), "reason": reason[:300]}
                prior = current.get((m.mission_id, aid, last.get("receipt")))
                if prior is None:
                    self.journal.record("routing.outcome", outcome, key=[m.mission_id, aid, which])
                elif routing.material(prior.payload) != routing.material(outcome):
                    self.journal.record(
                        "routing.outcome", {**outcome, "supersedes": prior.event_id},
                        key=[m.mission_id, aid, which, "revision", prior.event_id], causal_parent=prior.event_id)

    def _correction_lifted(self, m: MissionState) -> tuple[bool, str]:
        """Whether any step a correction blocker holds may go on (the mission then looks again and blocks on the
        rest): a rejected step never keeps another one waiting."""
        states = [self._step_released(m, held) for held in m.blocker["steps"]]
        return next((x for x in states if x[0]), states[0])

    def _step_released(self, m: MissionState, b: dict) -> tuple[bool, str]:
        """Whether one held step may go on: its input is no longer held (requalified, approved by the founder for
        this step, or produced again), or the checks it advances no longer fail."""
        s = next(x for x in m.spec["strategies"] if x["action_id"] == b["action_id"])
        failing = {cid for cid in b["advances"] if not (m.observations.get(cid) or {}).get("passed")}
        if not failing:
            return True, f"world re-observed: the checks {b['action_id']} advances pass; nothing consumes the " \
                         "corrected output"
        from greg.pipeline import BindingError
        try:
            if self.office is None:         # a read-only projection (greg/blockers.py): the recorded input decides
                held = self._correction_hold(m, s["action_id"], [b.get("receipt")])
                if held is not None:
                    raise CorrectionHold(held)
            else:
                self._inputs(m, s)
        except CorrectionHold as exc:
            return False, str(exc)
        except (Unbound, BindingError):
            return True, "the corrected output is no longer this step's input"
        rid = b["request_id"]
        if rid not in self.book.withdrawn and (self.book.answers.get(rid) or {}).get("answer") == "approve":
            return True, f"the founder approved this step using the corrected output ({rid})"
        return True, f"evidence correction {b.get('cause_id')} no longer holds this step's input (requalified by a " \
                     "later reading, or the input was produced again)"

    def _other_route(self, m: MissionState, now: datetime, failing: set) -> str | None:
        """A signed strategy that is not held and could be selected now, by ``_pursue``'s rules. ``failing`` is what the
        reading just made found; what it could not decide or measure is not pursued (as in ``_pass``)."""
        pursued = failing - self.inconclusive - set(self.capability_faults) - set(self.sensor_errors)
        unproven = failing | set(self.sensor_errors) | set(self.observed_failing)
        for s in m.spec["strategies"]:
            aid, outage = s["action_id"], m.transient.get(s["action_id"])
            if aid not in m.failed and aid not in m.excluded and set(s["advances"]) & pursued \
                    and not set(s.get("requires", [])) & unproven and not self._held(m, s) \
                    and retry.may_dispatch(s, m.attempts.get(aid, 0), now)[0] \
                    and not (outage is not None and instant(outage["retry_at"]) > now):
                return aid
        return None

    def _while_corrected(self, m: MissionState, now: datetime) -> dict:
        """A step held by an evidence correction: never run on the corrected output. The mission keeps observing at
        cadence (a later reading may produce its input again) and resumes once the hold lifts."""
        resolved, why = self._blocker_resolved(m)
        if not resolved:
            if m.next_observe_at and now < datetime.fromisoformat(m.next_observe_at.replace("Z", "+00:00")):
                return {"state": "WAITING", "blocker": m.blocker, "why": why}
            failing, _ = self._observe(m, now)
            if failing is None:
                return {"state": "BLOCKED", "blocker": m.blocker}
            self.book.rebuild()
            m = self.book.missions[m.mission_id]
            resolved, why = self._blocker_resolved(m)
            other = None if resolved else self._other_route(m, now, failing)
            if other is not None:            # a held step never keeps another signed way from running
                resolved, why = True, f"{other} can run and does not use the corrected output"
            if not resolved:
                self._schedule(m, now, m.spec["closure"].get("cadence_seconds", 3600))
                return {"state": "WAITING", "blocker": m.blocker, "why": why}
        for held in m.blocker["steps"]:
            if self._step_released(m, held)[0]:
                self._close_corrected_input(m, held["action_id"], now)
        self._unblock(m, why)
        self.book.rebuild()
        return {"state": "RESUMED", "why": why}

    def _watch_while_blocked(self, m: MissionState, now: datetime) -> dict:
        """No strategy is not blindness: keep re-observing at cadence. If the world heals
        without GREG acting, the escalation is withdrawn as moot (a body event, never a
        founder answer) and the mission resumes; otherwise it keeps waiting, silently."""
        if m.next_observe_at and now < datetime.fromisoformat(m.next_observe_at.replace("Z", "+00:00")) \
                and not self._deliverable_arrived(m):
            return {"state": "WAITING", "blocker": m.blocker, "until": m.next_observe_at}
        failing, evidence = self._observe(m, now)
        if failing is None:
            return {"state": "BLOCKED", "blocker": m.blocker}
        if m.blocker.get("sensing"):
            # A sensing block waits only while its checks stay unread. Once they read again the question is moot,
            # whatever the reading says: the mission resumes and decides on the measured world (a failing check is
            # then pursued or asked about as itself, not as a broken sensor).
            unread = set(m.blocker["failing_checks"]) & set(self.sensor_errors)
            if unread:
                self._schedule(m, now, m.spec["closure"].get("cadence_seconds", 3600))
                return {"state": "WAITING", "blocker": m.blocker, "still_unread": sorted(unread)}
            rid = m.blocker["request_id"]
            why = "world re-observed: the checks the sensor could not read are read again; GREG took no other action"
            self.journal.record("decision.withdrawn", {"request_id": rid, "mission_id": m.mission_id, "why": why,
                                                       "evidence": evidence, "at": iso(now)}, key=[rid, "withdrawn"])
            self._unblock(m, why)
            self.book.rebuild()
            return {"state": "RESUMED", "why": why}
        if failing and self.capability_faults and m.blocker["type"] != "human_work":
            # A formed capability faulting is repairable machinery, not a reason to wait on the founder:
            # the same two-strike self-repair runs; the next observation then withdraws a moot blocker.
            repaired = self._self_repair(self.book.missions[m.mission_id], now)
            if repaired is not None and repaired["state"] == "REPAIRED":
                return repaired
        human = m.blocker["type"] == "human_work"   # it waits only on the checks the person's work advances
        waiting_on = failing & set(m.blocker["failing_checks"]) if human else failing
        # A NO_STRATEGY ask raised only because every remaining strategy waited on a precondition that observation
        # said failed is moot once observation says such a precondition passes: that strategy may run now. Without
        # this, a mission whose work waits on the world (a request arriving) stayed blocked for good, since its other
        # checks, which only that strategy advances, still fail.
        unheld = [] if human or not failing else self._unheld(m, failing)
        if unheld:
            waiting_on = set()
        if waiting_on and human:
            declined = self._declined(m, now)
            if declined is not None:
                return self._honor_refusal(m, now, *declined)
        if waiting_on:
            self._schedule(m, now, m.spec["closure"].get("cadence_seconds", 3600))
            return {"state": "WAITING", "blocker": m.blocker, "still_failing": sorted(failing)}
        rid = m.blocker["request_id"]
        why = ("the deliverable is observed: the checks this work advances now pass, and GREG took no action for it"
               if human else
               (f"world re-observed: the precondition that held {', '.join(unheld)} now passes, so it may run; GREG "
                "took no action for that precondition") if unheld else
               "world re-observed: every failing check now passes without any GREG action")
        if not m.blocker.get("shared_ask"):      # an ask this mission only shares stays open for its other uses
            self.journal.record("decision.withdrawn", {"request_id": rid, "mission_id": m.mission_id, "why": why,
                                                       "evidence": evidence, "at": iso(now)}, key=[rid, "withdrawn"])
        self._unblock(m, why)
        self.book.rebuild()
        if failing:                                  # other checks remain: pursue them from the next step
            resumed = self.book.missions[m.mission_id]
            if resumed.next_observe_at and now < datetime.fromisoformat(resumed.next_observe_at.replace("Z", "+00:00")):
                self._schedule(resumed, now, 0)      # observed early: the next step must not wait out the old slot
            return {"state": "RESUMED", "still_failing": sorted(failing)}
        return self._setpoint_reached(self.book.missions[m.mission_id], now, evidence)

    def _unheld(self, m: MissionState, failing: set) -> list:
        """Strategies the blocker's NO_STRATEGY ask recorded as held by a failing precondition, whose every such
        precondition (a check of this mission) observation now says passes, and that are neither failed nor
        excluded. Read from the ask's own retained evidence; an input-held strategy is not reconsidered here."""
        rid = m.blocker.get("request_id")
        ask = next((e.payload for e in self.journal.replay("decision.requested")
                    if e.payload.get("request_id") == rid and e.payload.get("kind") == "NO_STRATEGY"), None)
        held = ((ask or {}).get("evidence") or {}).get("held_by_precondition") or {}
        checks = {c["check_id"] for c in m.spec["success_checks"]}
        return sorted(a for a, needs in held.items()
                      if isinstance(needs, list) and needs and set(needs) <= checks and not set(needs) & failing
                      and a not in m.failed and a not in m.excluded)

    def _deliverable_arrived(self, m: MissionState) -> bool:
        """A person's work landed since GREG last looked: observe now, not at the next cadence slot.

        Only for a human_work blocker, only the file paths the founder-signed mission's own read-only
        sensors name in their ``path`` param (the checks this work advances, and its declined_if), and only their metadata:
        no content is read, no grant is issued and nothing is recorded until the governed
        observation runs. ctime counts as well as mtime, because a downloaded or copied file keeps
        an old mtime but gets a new ctime when it lands. Without this, an hourly cadence left each
        of a business case's four human steps unnoticed for up to an hour.
        """
        if m.blocker.get("type") != "human_work" or not m.next_observe_at:
            return False
        last = datetime.fromisoformat(m.next_observe_at.replace("Z", "+00:00")) - timedelta(
            seconds=m.spec["closure"].get("cadence_seconds", 3600))
        waiting = set(m.blocker.get("failing_checks", []))
        sensors = [c["sensor"] for c in m.spec["success_checks"] if c["check_id"] in waiting]
        strategy = next((s for s in m.spec["strategies"] if s["action_id"] == m.blocker.get("action_id")), None)
        if strategy and strategy.get("declined_if"):
            sensors.append(strategy["declined_if"]["sensor"])
        for sensor in sensors:
            # Any read-only sensor whose signed params name a file: fs.read, and business.reconcile over
            # the exported statement (the payment step was still noticed only at the hourly slot).
            path = (sensor.get("params") or {}).get("path")
            manifest = self.registry.manifests.get(sensor.get("capability"))
            if manifest is None or manifest.consequence_class != "read_only" or not isinstance(path, str):
                continue
            try:
                st = os.stat(path)
            except OSError:
                continue
            if max(st.st_mtime, st.st_ctime) > last.timestamp():
                return True
        return False

    def _declined(self, m: MissionState, now: datetime):
        """(detail, receipt) when the person this step waits on is observed to have declined, else None."""
        strategy = next((s for s in m.spec["strategies"] if s["action_id"] == m.blocker.get("action_id")), None)
        watch = (strategy or {}).get("declined_if")
        if not watch:
            return None
        manifest, adapter, _ = self._resolve(watch["sensor"])
        if manifest is None or manifest.consequence_class != "read_only":
            return None                              # an unreadable refusal is never assumed
        attempt = sum(1 for e in self.journal.replay("human.refusal_observed")
                      if e.payload["mission_id"] == m.mission_id)
        self._admit()
        outcome = self.office.act(
            mission_id=m.mission_id, cone=m.cone, command_digest=m.command_digest, manifest=manifest,
            adapter=adapter, ctx=self._context(m, manifest), params=watch["sensor"].get("params", {}),
            target=watch["sensor"]["target"], cost_usd=0.0, expected_outcome="observation captured",
            evidence_refs=[], attempt=f"declined:{attempt}@{iso(now)}", spent_usd=m.committed_usd,
            approved_scopes=m.approved_scopes)
        if outcome.status != "DONE":
            return None
        passed, detail = evaluate_receipt(watch["predicate"], {"output": outcome.output,
                                          "output_artifact": outcome.output_artifact}, self.artifact_root)
        # Evidence that cannot decide whether the person declined is recorded as inconclusive. A refusal is never
        # assumed: GREG keeps waiting, and the row says the observation did not decide it.
        inconclusive = detail.startswith(INSUFFICIENT_EVIDENCE)
        self.journal.record("human.refusal_observed", {"mission_id": m.mission_id, "action_id": strategy["action_id"],
                                                       "declined": passed, "inconclusive": inconclusive,
                                                       "detail": detail[:300],
                                                       "receipt": outcome.receipt_hash, "at": iso(now)},
                            key=[m.mission_id, strategy["action_id"], outcome.proposal_id])
        return (detail, outcome.receipt_hash) if passed else None

    def _honor_refusal(self, m: MissionState, now: datetime, detail: str, receipt: str | None) -> dict:
        """A person may say no. GREG records it as legitimate, stops asking for that step for good,
        and leaves the next move to Alfonso; it never re-asks, argues or routes around the person."""
        aid, rid, function = m.blocker["action_id"], m.blocker["request_id"], m.blocker["function"]
        why = "the person declined; the refusal is legitimate, and GREG asks nothing more of them in this mission"
        honored = {"mission_id": m.mission_id, "action_id": aid, "function": function, "request_id": rid,
                   "evidence": [receipt] if receipt else [], "detail": detail[:300], "at": iso(now)}
        # A body that died after recording this refusal observes it again on restart: finish that one refusal
        # (its facts are idempotent), never record a second, different one under the same identity.
        honored = next((e.payload for e in self.journal.replay("human.refusal_honored")
                        if e.payload["mission_id"] == m.mission_id and e.payload["action_id"] == aid), honored)
        self.journal.record("human.refusal_honored", honored, key=[m.mission_id, aid, "refusal"])
        self.journal.record("decision.withdrawn", {"request_id": rid, "mission_id": m.mission_id, "why": why,
                                                   "evidence": honored["evidence"], "at": iso(now)},
                            key=[rid, "withdrawn"])
        self._exclude_refused(m, honored)
        self._unblock(m, why)
        self.book.rebuild()
        return {"state": "REFUSAL_HONORED", "action": aid}

    def _setpoint_reached(self, m: MissionState, now: datetime, evidence: list) -> dict:
        closure = m.spec["closure"]
        if closure["kind"] == "bounded":
            self.journal.record("mission.achieved", {
                "mission_id": m.mission_id, "evidence": evidence, "actions_done": m.actions_done,
                "closure_rule": "every success check re-observed passing through the Gate",
                "founder_authenticated_mission": True, "at": iso(now)}, key=[m.mission_id, "achieved"])
            return {"state": "ACHIEVED", "evidence": evidence}
        ladder = closure.get("ladder") or []
        if m.rung + 1 < len(ladder):
            self.journal.record("mission.setpoint", {"mission_id": m.mission_id, "reached_rung": m.rung,
                                                     "next_rung": m.rung + 1, "evidence": evidence, "at": iso(now)},
                                key=[m.mission_id, "rung", m.rung])
            return {"state": "ADVANCED", "rung": m.rung + 1}
        # Homeostasis: the infinite mission holds its highest setpoint and keeps
        # re-verifying it; a later failing check is pursued again. A hold reached
        # after new action is a closure too: it is recorded once and appraised by
        # the separate process, like a bounded mission's achievement.
        held = {e.payload["actions_done"] for e in self.journal.replay("mission.held")
                if e.payload["mission_id"] == m.mission_id}
        if m.actions_done and m.actions_done not in held:
            self.journal.record("mission.held", {
                "mission_id": m.mission_id, "evidence": evidence, "actions_done": m.actions_done,
                "closure_rule": "every success check re-observed passing after new action",
                "at": iso(now)}, key=[m.mission_id, "held", m.actions_done])
        self._schedule(m, now, closure.get("cadence_seconds", 3600))
        return {"state": "HOLDING", "evidence": evidence}

    def _resolve(self, spec: dict):
        cid = spec.get("capability")
        if cid is None and self.genesis is not None:
            found = self.genesis.find_attached(spec["function"])
            cid = found.capability_id if found else None
        if cid is None:
            return None, None, spec.get("function")
        ok, _ = self.registry.usable(cid)
        if not ok and cid in self.registry.manifests and self.registry.state[cid] == "ATTACHED":
            return self.registry.manifests[cid], self.registry.adapters[cid], None  # unavailable is reported by act
        if not ok:
            return None, None, cid
        return self.registry.manifests[cid], self.registry.adapters[cid], None

    def _resume_interrupted_deficit(self, m: MissionState, now: datetime) -> dict | None:
        """The body stopped while Capability Genesis searched for a function an action's receipt named missing.

        The action's DONE record is written before that search runs (``_act``), so a restart finds the action
        spent, nothing formed and no blocker: the strategy is then excluded as ineffective and the founder is asked
        NO_STRATEGY about a mission GREG had not finished working on. The search re-runs instead, from the
        retained receipt, under the same mission. It is handled once anything after that action answers it: the
        mission blocked, the deficit resolved, or a capability for the function attached."""
        if m.blocker is not None or self.genesis is None:
            return None
        # Only a stopped process leaves the search unfinished (a live body runs it inline after the action), so
        # each mission is looked at once per process, on its first unblocked step, not on every tick.
        checked = self.__dict__.setdefault("_formation_resume_checked", set())
        if m.mission_id in checked:
            return None
        checked.add(m.mission_id)
        events = self.journal.replay()
        last = next((i for i in range(len(events) - 1, -1, -1)
                     if events[i].type == "greg.mission.action" and events[i].payload.get("mission_id") == m.mission_id),
                    None)
        if last is None:
            return None
        action = events[last].payload
        if action.get("status") != "DONE" or not action.get("receipt"):
            return None
        record = self.journal.ledger.find(action["receipt"])
        output = (record.payload.get("result") or {}).get("output") if record is not None else None
        cognition = post_action_deficit(output)
        if cognition is None:
            return None
        function = cognition["function"]
        # Only this function's deficit counts: the search may resolve an engine's deficit on the way (a
        # construction's engine) and still stop before the function itself is formed.
        opened = {e.payload.get("deficit_id"): e.payload.get("function") for e in events
                  if e.type == "greg.deficit.opened"}
        for e in events[last + 1:]:
            p = e.payload
            if p.get("mission_id") != m.mission_id:
                continue
            if e.type == "greg.mission.blocked" or (e.type == "greg.deficit.resolved" and
                                                    opened.get(p.get("deficit_id")) == function):
                return None
        if self.genesis.find_attached(function) is not None:
            return None
        purpose = deficit_purpose(cognition)
        self.journal.record("mission.resumed_formation", {
            "mission_id": m.mission_id, "action_id": action.get("action_id"), "receipt": action["receipt"],
            "function": function, "at": iso(now),
            "why": "the body stopped while Capability Genesis searched for the function this action's receipt "
                   "named missing; the search re-runs from that receipt"},
            key=[m.mission_id, action["receipt"], "resumed_formation", iso(now)])
        if self._deficit(m, {"function": function}, now, cognition=cognition, purpose=purpose) is None:
            return {"state": "BLOCKED", "blocker": m.blocker}
        self._schedule(m, now, 0)
        return {"state": "ACTED", "action": action.get("action_id"), "status": "DONE",
                "resumed": f"Capability Genesis for {function} after a restart"}

    def _deficit(self, m: MissionState, spec: dict, now: datetime, *, purpose: str, cognition: dict | None = None):
        function = spec.get("function") or self.registry.manifests.get(spec.get("capability"), None)
        function = function.function if hasattr(function, "function") else (function or spec.get("capability"))
        resource = asks.human_work(function)
        if resource is not None:                  # never searched, built or attached: a person does this work
            return self._escalate_human(m, spec, function, resource, purpose, now)
        if self.genesis is not None:
            self._admit()         # a formation may search, qualify or commission a paid build
            # a cognition residual carries the compiler's own deficit (geometry, inputs, fitting methods) to Genesis
            extra = {"deficit": cognition} if cognition is not None else {}
            capability, deferred = self._form(m, function, now, lambda: self.genesis.resolve(
                mission=m, function=function, purpose=purpose, now=now, **extra), purpose=purpose, deficit=cognition)
            if deferred:
                return None
            if capability is not None:
                return capability
        return self._escalate_capability(m, function, spec.get("capability"), purpose, now)

    OUTAGE_DEFERRALS = 5          # consecutive host outages forming one function before the founder is also told
    OUTAGE_RETRY_CAP = 3600       # seconds: the longest back-off between searches during an outage

    def _form(self, m: MissionState, function: str, now: datetime, formation, *, purpose: str, attempt: int = 0,
              deficit: dict | None = None):
        """Run a Genesis formation. A host outage while qualifying (a runner timeout, isolation unavailable)
        is no evidence about any candidate: nothing was qualified, failed or built. The mission waits on an
        outage blocker that re-runs this formation after a growing back-off (``_after_outage``); it does not
        re-observe meanwhile, so no strategy is judged on a capability that could not be formed. From the
        fifth consecutive outage the founder is also asked, and the search keeps re-running.
        Returns (result, deferred)."""
        try:
            return formation(), False
        except CapabilityError as exc:
            if exc.failure_class != "transient":
                raise
            attempt += 1
            blocker = {"type": "outage", "function": function, "purpose": purpose[:200], "attempt": attempt,
                       "why": str(exc)[:200],
                       "retry_at": iso(now + timedelta(seconds=min(60 * 2 ** (attempt - 1), self.OUTAGE_RETRY_CAP))),
                       "reconsider": "the search re-runs after the back-off; nothing was qualified, failed or built"}
            if deficit is not None:
                # the retry searches for the need the compile reported (its fitting rows and what it tried), not
                # for the body as it stands when the back-off ends
                blocker["deficit"] = deficit
            if attempt >= self.OUTAGE_DEFERRALS:
                blocker["request_id"] = self._capability_request(
                    m, function, f"{purpose}: the host failed {attempt} times in a row while forming {function} "
                                 f"({str(exc)[:120]}); GREG keeps re-searching", now,
                    scope={"function": function, "outage": True})
            self._block(m, blocker)
            return None, True

    def _interrupted_output(self, dispatch: dict):
        """The collected output of an interrupted run that left a receipt (its provider's report), else None."""
        receipt = self.office.ledger.find(dispatch["receipt"]) if dispatch.get("receipt") else None
        return (receipt.payload.get("result") or {}).get("output") \
            if receipt is not None and receipt.record_type == "receipt" else None

    def _reask_reconciliation(self, m: MissionState, aid: str, uncertain: dict, capability: str | None,
                              now: datetime, why: str, *, terms: str | None = None) -> dict:
        """The retained answer cannot settle the dispatch ``uncertain`` (its UNCERTAIN record): lift the block and ask
        about that dispatch again, with what each answer books. ``terms`` salts the request, so a second question
        about the same dispatch is not the one already answered."""
        self._unblock(m, why)
        self.book.rebuild()
        m = self.book.missions[m.mission_id]
        dispatch = {"attempt": uncertain["attempt"], "proposal_id": uncertain.get("proposal_id"),
                    "grant_id": uncertain.get("grant_id")}
        reserved = m.reserved.get((aid, uncertain["attempt"]), signed_cost(m.spec, aid))
        recommendation, booked_by_answer = reconciliation_terms(capability, reserved,
                                                                self._interrupted_output(uncertain))
        again = self._request(m, kind="RECONCILIATION", scope_digest=uncertain.get("scope_digest") or "",
                              action_id=aid, why="an action may or may not have executed before an interruption",
                              recommendation=recommendation,
                              alternatives=["reconcile_executed", "reconcile_not_executed"],
                              requested={"action_id": aid, **dispatch}, now=now,
                              instance=dispatch if terms is None else {**dispatch, "terms": terms},
                              evidence={"dispatch": dispatch, "reasons": list(uncertain.get("reasons", []))[:3],
                                        "reserved_usd": reserved, "booked_usd_by_answer": booked_by_answer})
        self._block(m, {"type": "reconciliation", "request_id": again, "action_id": aid, **dispatch,
                        "scope_digest": uncertain.get("scope_digest"), "capability": capability,
                        "why": "uncertain completion; no blind retry",
                        "reconsider": "founder reconciliation decision"})
        return {"state": "BLOCKED", "blocker": m.blocker}

    def _record_reconciliation(self, m: MissionState, now: datetime) -> dict | None:
        """Record the founder's answer about one UNCERTAIN dispatch (the blocker's request), for a live mission
        or one that ended while the question was open. Returns a state when the founder must be asked again.

        One answer settles exactly the one dispatch its request names. A blocker retained from before requests
        named their dispatch settles the latest attempt, unless its answer predates that attempt's dispatch:
        then it was given about an earlier dispatch, and the founder is asked about this one."""
        rid = m.blocker["request_id"]
        answer = self.book.answers[rid]["answer"]
        aid = m.blocker["action_id"]
        seq = {r.payload.get("event_id"): r.seq for r in self.journal.ledger.by_type("event")}
        uncertain = [e for e in self.journal.replay("mission.action")
                     if e.payload.get("mission_id") == m.mission_id and e.payload.get("action_id") == aid
                     and e.payload.get("status") == "UNCERTAIN"]
        if "proposal_id" not in m.blocker and uncertain:
            answered = [seq[e.event_id] for e in self.journal.replay("decision.answered")
                        if e.payload.get("request_id") == rid]
            latest = uncertain[-1].payload
            if answered and answered[0] < seq[uncertain[-1].event_id]:
                return self._reask_reconciliation(m, aid, latest, latest.get("capability"), now,
                                                  "the retained reconciliation answered an earlier dispatch; asking "
                                                  "about this one")
        attempt = m.blocker.get("attempt", m.attempts.get(aid, 1) - 1)
        # The record reconciles the UNCERTAIN dispatch of this attempt: it names the capability that dispatch
        # actually used (a strategy may name only a function), never the strategy's spec.
        dispatch = next((e.payload for e in reversed(uncertain) if e.payload.get("attempt") == attempt), {})
        key = [m.mission_id, aid, "reconciled", rid]
        if self.journal.retained("mission.action", key) is not None:
            return None      # recorded before a crash that came before the unblock: never re-stamped (#184)
        strategy = next((x for x in m.spec["strategies"] if x["action_id"] == aid), {})
        executed = answer == "reconcile_executed"
        worst = m.reserved.get((aid, attempt), signed_cost(m.spec, aid))
        capability = m.blocker.get("capability") or dispatch.get("capability") or strategy.get("capability")
        # A metered capability (a paid worker) spends while its provider runs, whether or not its result was
        # collected: "not executed" settles the effect, not the money, so its unmeasured spend is booked at the
        # signed cap instead of being released as zero (acceptance H.G4).
        booked = executed or capability in METERED_SPEND
        disclosed = (((self.book.requests.get(rid) or {}).get("evidence") or {})
                     .get("booked_usd_by_answer") or {}).get(answer)
        booking = reconciled_booking(capability, answer, worst, self._interrupted_output(dispatch))
        if booked and disclosed != booking["cost_usd"] and (not executed or disclosed is not None):
            # The founder is never booked a figure other than the one they answered. An ask that stated a figure the
            # settlement would not book (the cap, where the run reported more) is asked again with the real one. And:
            # Asked before the disclosure (code from before H.G4): the founder answered "not executed" without being
            # told it keeps a metered cap booked, so that answer books nothing on its own. Ask once more about this
            # dispatch, with the terms; the cap stays reserved as unknown spend meanwhile. ("Executed" booked the cap
            # under the old rule too, so its answer was given on the terms it settles at.)
            return self._reask_reconciliation(m, aid, {**dispatch, "attempt": attempt}, capability, now,
                                              "the answered reconciliation did not state what it books; asking "
                                              "again with the terms", terms="booked_usd_by_answer" if booking["cost_usd"] == worst
                                              else f"booked_usd_by_answer:{booking['cost_usd']}")
        # A receipted interrupt (a cancellable worker stopped itself, its report collected) carries the provider's
        # report: stated as given, though an interrupted run's report does not bound what it spent; one over the
        # cap is booked as reported, never the cap in its place (reconciled_booking).
        receipt = self.office.ledger.find(dispatch["receipt"]) if dispatch.get("receipt") else None
        reported, over = booking["provider_reported_usd"], booking["overspend_usd"]
        measured = None if reported is None else (f"its receipted run reported ${reported:.2f} before it was "
                                                  "interrupted, which does not bound what an interrupted run spent")
        settled = {"mission_id": m.mission_id, "action_id": aid, "attempt": attempt,
                   "status": "DONE" if executed else "RECONCILED_NOT_EXECUTED",
                   "capability": capability, "route": "founder_reconciliation",
                   "dispatch_route": dispatch.get("route"), "receipt": None, "at": iso(now),
                   "reasons": ["founder reconciliation: " + answer], "cost_usd": booking["cost_usd"]}
        if "proposal_id" in m.blocker:
            settled.update(reconciles={k: m.blocker.get(k) for k in ("request_id", "proposal_id", "grant_id")},
                           scope_digest=m.blocker.get("scope_digest"))
        if over is not None:   # it reported spending more than signed: that spend is booked, with the overspend
            settled.update(cost_cap_usd=worst, provider_reported_usd=reported, overspend_usd=over,
                           spend_basis="provider_reported: over the signed cap; founder reconciliation: " + answer
                                       + f"; {measured}, so at least the reported spend is booked")
        elif executed:     # it executed, but its spend was never measured: book the signed cap
            settled.update(cost_cap_usd=worst, provider_reported_usd=reported,
                           spend_basis="signed_cap: founder reconciled the dispatch as executed; "
                                       + (measured or "its spend was never measured"))
        elif booked:
            settled.update(cost_cap_usd=worst, provider_reported_usd=reported, spend_basis="signed_cap: " + (
                measured or ("its receipted run was interrupted with no provider report" if receipt is not None
                             else "the dispatch was claimed and never receipted")
                + ", so whether its metered provider ran (the body may have stopped before it started) and what it "
                  "spent are unknown") + "; not executed settles its effect, not that possible spend")
        self.journal.record("mission.action", settled, key=[m.mission_id, aid, "reconciled", rid])
        return None

    def _after_outage(self, m: MissionState, now: datetime) -> dict:
        """The back-off after a host outage elapsed: re-run the formation the outage interrupted."""
        b = m.blocker
        if b.get("retry_at") and now < datetime.fromisoformat(b["retry_at"].replace("Z", "+00:00")):
            return {"state": "WAITING", "blocker": b, "why": "host outage: the search re-runs after the back-off"}
        function = b["function"]
        purpose = b.get("purpose") or f"re-search of {function} after a host outage"
        self._unblock(m, "the back-off after a host outage elapsed; the search re-runs")
        self.book.rebuild()
        m = self.book.missions[m.mission_id]
        if self.genesis is None:
            self._escalate_capability(m, function, None, purpose, now)
            return {"state": "BLOCKED", "blocker": m.blocker}
        deficit = b.get("deficit")
        extra = {"deficit": deficit} if deficit is not None else {}
        formed, deferred = self._form(m, function, now, lambda: self.genesis.resolve(
            mission=m, function=function, purpose=purpose, now=now, **extra), purpose=purpose,
            attempt=b.get("attempt", 0), deficit=deficit)
        if deferred:
            return {"state": "BLOCKED", "blocker": m.blocker}
        rid = b.get("request_id")
        if rid and rid not in self.book.answers and rid not in self.book.withdrawn:
            # The founder was told the host kept failing; the search ran on a working host now, so that ask
            # is moot: the capability is formed, or a real escalation with current evidence replaces it.
            self.journal.record("decision.withdrawn", {
                "request_id": rid, "mission_id": m.mission_id, "at": iso(now),
                "why": f"the host recovered and the search for {function} ran: " + (
                    f"formed {formed.capability_id}" if formed is not None else "nothing qualified; asked anew"),
                "evidence": {"capability_id": getattr(formed, "capability_id", None)}}, key=[rid, "withdrawn"])
            self.book.rebuild()
            m = self.book.missions[m.mission_id]
        if formed is None:
            waiting = [c.capability_id for c in self.registry.by_function(function)
                       if self.registry.state[c.capability_id] == "VERIFIED"]
            self._escalate_capability(m, function, waiting[-1] if waiting else None, purpose, now,
                                      awaiting=bool(waiting))
            return {"state": "BLOCKED", "blocker": m.blocker}
        return {"state": "FORMED", "function": function, "capability": formed.capability_id}

    def _capability_request(self, m: MissionState, function: str, purpose: str, now: datetime,
                            *, scope: dict | None = None) -> str:
        return self._request(m, kind="CAPABILITY_ATTACH", scope_digest=sha256_json(scope or {"function": function}),
                             action_id=None, why=f"missing capability for {purpose}",
                             recommendation="attach a verified capability for this function, or revise the mission",
                             requested={"function": function,
                                        "spend": "none requested; any account, license or purchase is yours to make"},
                             now=now, resource=self._capability_ask(m, function, purpose))

    def _deficit_purpose(self, m: MissionState, function: str) -> str:
        opened = [e.payload for e in self.journal.replay("deficit.opened")
                  if e.payload["mission_id"] == m.mission_id and e.payload["function"] == function]
        return opened[-1]["purpose"] if opened else f"a capability for {function}"

    def _attach_candidates(self, m: MissionState, function: str) -> list[str]:
        """Withheld capabilities Genesis found for a cognition deficit (they carry other function names)."""
        return self.genesis.attach_candidates(m.mission_id, function) if self.genesis is not None else []

    def _closed(self, request_id: str) -> bool:
        return request_id in self.book.answers or request_id in self.book.withdrawn

    def _rejected_for(self, m: MissionState, function: str) -> dict[str, str]:
        """What the founder already answered for this mission's need, by candidate: every verified candidate named by
        an attach ask this mission waited on (its own, or a body-level one it shared) that the founder rejected,
        mapped to that ask. An answer decides exactly what its ask named, never more: none of these is asked about
        again for this need (section 60), and a candidate no answered ask named is still undecided."""
        waited = dict.fromkeys(e.payload["blocker"].get("request_id") for e in self.journal.replay("mission.blocked")
                               if e.payload["mission_id"] == m.mission_id
                               and e.payload["blocker"].get("type") == "capability"
                               and e.payload["blocker"].get("function") == function)
        return {cid: rid for rid in waited if (self.book.answers.get(rid) or {}).get("answer") == "reject"
                for cid in sorted(_named_verified(self.book.requests.get(rid) or {}))}

    def _undecided(self, m: MissionState, function: str) -> list[str]:
        """The candidates of this mission's need that no founder act has decided: still withheld (an attach resolves
        the need; a founder detach is a decision against that candidate) and named by no ask this mission waited on
        that the founder rejected. Only these are ever asked about again for this need."""
        rejected = self._rejected_for(m, function)
        return [c for c in self._attach_candidates(m, function) if c not in rejected]

    def _stands(self, ask: dict, undecided: list[str]) -> bool:
        """Whether a body-level attach ask still stands for a need whose undecided candidates are ``undecided``: it
        names one of them, and the founder can still answer it (open) or has said yes to it (approved; the signed
        attach then resolves every mission waiting on it, since approving only records the answer). A rejected or
        withdrawn ask does not stand, nor does an open or approved ask whose named candidates have all been decided
        since (a founder detach decides a candidate without any answer to the ask)."""
        rid = ask["request_id"]
        answer = (self.book.answers.get(rid) or {}).get("answer")       # None while the ask is open
        return rid not in self.book.withdrawn and answer in (None, "approve") \
            and bool(_named_verified(ask) & set(undecided))

    def _shared_ask_lapsed(self, m: MissionState) -> bool:
        """Whether a mission waiting on a shared body-level ask must be asked about the rest of its need: the ask no
        longer stands for it (``_stands``, the same rule that decides whether a mission arriving now would share it)
        and a candidate remains undecided. The founder's answer to a shared ask is this mission's answer for exactly
        what the ask named, as for its own ask; it decides nothing the ask did not name (the compiler's ask names its
        best fit alone, while the blocker keeps every candidate). So the mission waits while the ask is open or
        approved and names an undecided candidate. Once it does not (rejected, withdrawn unanswered, or every
        candidate it named decided, answered or not), the mission is asked once more, only about the undecided
        candidates. Being open is not standing: an open ask about a detached candidate is moot for this need."""
        b = m.blocker
        if b["type"] != "capability" or not b.get("shared_ask"):
            return False
        undecided = self._undecided(m, b["function"])
        return bool(undecided) and not self._stands(self.book.requests[b["request_id"]], undecided)

    def _shared_attach_ask(self, undecided: list[str]) -> str | None:
        """A body-level attach ask already recorded (the Competency Compiler records one per method, for its best
        fit) that stands for one of the undecided candidates (``_stands``). The mission waits on it, keeping every
        candidate in its blocker, instead of asking the founder about the same attach a second time. A rejected or
        withdrawn ask is never shared: this mission's need would then wait on a closed request that no open ask
        names, and a reject given before this mission existed did not answer its need. Once shared, the founder's
        answer to it is this mission's answer for what it named (``_shared_ask_lapsed``). Another mission's ask is
        never shared either, since that mission may withdraw it."""
        if not undecided:
            return None
        for event in self.journal.replay("decision.requested"):
            ask = event.payload
            if ask.get("kind") == "CAPABILITY_ATTACH" and ask.get("mission_id") is None \
                    and self._stands(ask, undecided):
                return ask["request_id"]
        return None

    def _escalate_capability(self, m: MissionState, function: str, capability_id, purpose: str, now: datetime,
                             *, awaiting: bool = False, keep=()):
        """Ask once about this need's undecided candidates. The blocker records every candidate the mission waited
        on (``keep``: those of a lapsed blocker, no longer offered); what resolves it is ``_blocker_resolved``.
        ``awaiting``: a named, newly formed capability waits for its attach; that is a new ask, not the old one."""
        candidates = self._attach_candidates(m, function)
        shared = self._shared_attach_ask(self._undecided(m, function))
        scope = {"function": function, **({"awaiting": capability_id} if awaiting else {})}
        rid = shared or self._capability_request(m, function, purpose, now, scope=scope)
        candidates = list(dict.fromkeys([*candidates, *keep]))
        self._block(m, {"type": "capability", "function": function, "capability_id": capability_id,
                        "request_id": rid, "why": f"no attached capability for {function}",
                        "reconsider": "a verified capability for this function is attached",
                        **({"attach_candidates": candidates} if candidates else {}),
                        **({"shared_ask": True} if shared else {})})
        return None

    def _escalate_human(self, m: MissionState, spec: dict, function: str, resource: str, purpose: str,
                        now: datetime):
        """Section 60, "I need a licensed professional for this decision": work only a person
        may do. GREG contacts, hires and pays no one; it asks once, with what the work is for,
        what each route costs and what it cannot know, then keeps observing the mission's own
        checks and closes the ask when the deliverable exists."""
        who = "a licensed professional" if resource == "professional" else "a person"
        watched = sorted(set(spec.get("advances", [])))
        checks = [{"check_id": c["check_id"], "description": c["description"],
                   "observed_by": c["sensor"].get("capability") or c["sensor"].get("function"),
                   "params": c["sensor"].get("params", {})} for c in m.spec["success_checks"] if c["check_id"] in watched]
        rid = self._request(
            m, kind="HUMAN_WORK", scope_digest=sha256_json({"function": function, "purpose": purpose}),
            action_id=spec.get("action_id"),
            why=f"{purpose} needs {function}, which only {who} may do; GREG will not substitute software for it",
            recommendation=(f"arrange {function} yourself or through {who} you choose, and put the deliverable where "
                            "the mission's check reads it; GREG closes this ask when it observes it"),
            requested={"function": function, "spend": "none requested; any engagement or payment is yours to make",
                       "contact": "none; GREG contacts no one"},
            now=now, resource={
                "resource": resource,
                "evidence": {"function": function, "required_by": purpose, "rationale": spec.get("rationale", ""),
                             "deliverable_observed_by": checks,
                             "not_attempted": "no software search, build or attachment: this function is reserved "
                                              "for a person (greg/asks.py HUMAN_WORK)"},
                "expected_effect": ("the mission's check observes the deliverable, the ask is withdrawn, and the "
                                    "mission continues without GREG acting for this step") if checks else
                                   "the mission continues once you revise how this step is observed",
                "uncertainty": ("how long the work takes, what it costs and whether its result is right are unknown "
                                "to GREG; no price was looked up and no one was contacted; GREG checks only that the "
                                "deliverable exists where the mission says, not its professional quality"),
                "options": [
                    {"option": f"do {function} yourself and place the deliverable", "cost": "your time",
                     "expected_effect": "observed at the next check; the ask is withdrawn and the mission continues"},
                    {"option": f"engage {who} you choose and place their deliverable",
                     "cost": "their fee, unknown to GREG; you contract and pay them directly",
                     "expected_effect": "observed at the next check; the ask is withdrawn and the mission continues"},
                    {"option": "revise the mission so this step is not needed", "cost": "none",
                     "expected_effect": "a new signed MISSION replaces this one; nothing runs for this step"},
                    self._abandon_option(m)]})
        self._route_handoff(m, spec, function, rid, checks, purpose, now)
        self._block(m, {"type": "human_work", "request_id": rid, "function": function, "resource": resource,
                        "action_id": spec.get("action_id"),
                        "why": f"{function} is work only {who} may do",
                        **({"failing_checks": watched} if watched else {}),
                        "reconsider": "the deliverable is observed by the mission's own checks, or you revise or "
                                      "abandon the mission"})
        return None

    def _route_handoff(self, m: MissionState, spec: dict, function: str, rid: str, checks: list, purpose: str,
                       now: datetime) -> dict | None:
        """Route one person's step through the roster, once per ask (``route_step``). The handoff names the person,
        the step's context and the earlier person steps it depends on, with who did them and where their work is
        observed. No roster: nothing is routed and the founder's ask stands alone, as before. No one holding the
        role: the gap is recorded, and the ask still stands."""
        for kind in ("work.handoff_routed", "work.handoff_unrouted"):
            retained = self.journal.retained(kind, rid)
            if retained is not None:
                return retained.payload
        current = self.roster()
        if current is None:
            return None
        action_id = spec.get("action_id")
        requires, advances = set(spec.get("requires") or []), set(spec.get("advances") or [])
        unblocks = sorted(s["action_id"] for s in m.spec["strategies"] if s["action_id"] != action_id
                          and (advances & set(s.get("requires") or [])))
        upstream = sorted({s["action_id"] for s in m.spec["strategies"] if s["action_id"] != action_id
                           and (requires & set(s.get("advances") or []))} | handoff_producers(spec))
        routed = {}
        for e in self.journal.replay("work.handoff_routed"):
            if e.payload["mission_id"] == m.mission_id:
                routed[e.payload["action_id"]] = e.payload
        context = {"purpose": purpose, "function": function, "rationale": spec.get("rationale", ""),
                   "mission_effect": m.spec.get("intended_effect", ""), "deliverable_observed_by": checks}
        load = {}
        for h in work_queue(self.journal, now):
            if h["state"] in OPEN_HANDOFF:
                load[h["person"]["person_id"]] = load.get(h["person"]["person_id"], 0) + 1
        person, considered = route_step(current["roster"], function, now, load)
        if person is None:
            record = {"request_id": rid, "mission_id": m.mission_id, "action_id": action_id, "function": function,
                      "roster_digest": current["roster_digest"], "context": context,
                      "why": f"no one on the roster holds a role covering {function}; the founder's ask stands",
                      "at": iso(now)}
            self.journal.record("work.handoff_unrouted", record, key=rid)
            return record
        depends_on = []
        for aid in upstream:
            if aid in routed:
                prior = routed[aid]
                depends_on.append({"action_id": aid, "request_id": prior["request_id"],
                                   "person_id": prior["person"]["person_id"], "name": prior["person"]["name"],
                                   "cross_person": prior["person"]["person_id"] != person["person_id"],
                                   "deliverable_observed_by": prior["context"]["deliverable_observed_by"]})
        [chosen] = [c for c in considered if c["person_id"] == person["person_id"]]
        record = {"request_id": rid, "mission_id": m.mission_id, "action_id": action_id, "function": function,
                  "roster_digest": current["roster_digest"],
                  "person": {k: person[k] for k in ("person_id", "name", "hours")},
                  "role": next(r for r in person["roles"] if fnmatch.fnmatchcase(function, r)),
                  "available_from": chosen["available_from"], "considered": considered,
                  "handoff_from": sorted({d["person_id"] for d in depends_on}) or ["founder"],
                  "context": context, "depends_on": depends_on, "unblocks": unblocks,
                  "contact": "none; GREG contacts no one: the founder passes this handoff on", "at": iso(now)}
        self.journal.record("work.handoff_routed", record, key=rid)
        return record

    def _executed(self, m: MissionState) -> list[tuple[dict, str]]:
        """(latest DONE record, consequence class) of each executed strategy that is not read-only, in execution
        order. A capability this body no longer knows has an unknown class, never a presumed harmless one."""
        latest = {}
        for e in self.journal.replay("mission.action"):
            if e.payload.get("mission_id") == m.mission_id and e.payload.get("status") == "DONE":
                latest.pop(e.payload["action_id"], None)
                latest[e.payload["action_id"]] = e.payload
        classes = {a: getattr(self.registry.manifests.get(d.get("capability")), "consequence_class", "unknown")
                   for a, d in latest.items()}
        return [(d, classes[a]) for a, d in latest.items() if classes[a] != "read_only"]

    def _abandon_option(self, m: MissionState) -> dict:
        """Abandoning costs no money, but an executed effect does not end with the mission (Defect 7)."""
        executed = len(self._executed(m))
        if not executed:
            return {"option": "abandon", "cost": "none",
                    "expected_effect": "the mission ends; nothing further runs for it"}
        return {"option": "abandon",
                "cost": f"none in money; {executed} executed effect(s) do not end with the mission",
                "expected_effect": "the mission ends; each executed effect is compensated through the Gate where a "
                                   "compensating action was signed, otherwise put to you as a COMPENSATION decision "
                                   "(external effects) or recorded as an open compensation obligation (workspace "
                                   "writes)"}

    def _compensate(self, m: MissionState, now: datetime) -> dict:
        """An abandoned or superseded mission leaves no executed effect unaccounted for (Defect 7).

        Each executed, non-read-only strategy gets one compensation_required fact. A compensation signed with the
        strategy runs once, through this office and the Gate like any action, bound to the original receipt.
        With none signed, an external, financial, irreversible or unknown effect becomes one COMPENSATION
        decision and nothing runs; a workspace write stays recorded as an open obligation. Never blind-retried,
        never repeated after a restart (the fact keys and the Gate's retained receipt make it idempotent)."""
        mid = m.mission_id
        required = {e.payload["action_id"] for e in self.journal.replay("mission.compensation_required")
                    if e.payload["mission_id"] == mid}
        closed = {e.payload["action_id"]: e.payload for e in self.journal.replay("mission.compensated")
                  if e.payload["mission_id"] == mid}
        strategies = {s["action_id"]: s for s in m.spec["strategies"]}
        rows, dispatched = [], False
        for action, klass in reversed(self._executed(m)):           # undo in reverse order of execution
            aid = action["action_id"]
            if aid in closed:
                if closed[aid].get("status") not in COMPENSATION_SETTLED:
                    # The signed compensation ran and did not complete. Its question is asked right after its
                    # record, so a body stopped between the two kept the record and lost the question: it is asked
                    # here, with the reasons the record kept. One ask per effect (its request id), so this records
                    # nothing once the founder has the question, and nothing is dispatched for the effect again.
                    self._compensation_ask(m, action, klass, now,
                                           failure=closed[aid].get("reasons") or [closed[aid].get("status")])
                continue
            decided = self._compensation_answer(m, action)
            if decided is not None and not decided.get("answer"):
                # The founder was asked about this effect and promised that nothing runs for it until the
                # answer: a capability re-attached meanwhile does not license the compensation.
                rows.append({"action_id": aid, "state": "AWAITING_FOUNDER", "request_id": decided["request_id"]})
                continue
            if decided is not None:            # the founder answered for this effect: that answer stands
                self.journal.record("mission.compensated", {
                    "mission_id": mid, "action_id": aid, "status": "FOUNDER_DECIDED", "receipt": None,
                    "answer": decided["answer"], "request_id": decided["request_id"],
                    "original_receipt": action.get("receipt"), "at": iso(now),
                    "reasons": [("founder: " + str(decided.get("reason") or ""))[:300]]}, key=[mid, aid, "compensated"])
                rows.append({"action_id": aid, "state": "FOUNDER_DECIDED"})
                continue
            declared = strategies.get(aid, {}).get("compensate")
            if aid not in required:
                reason = "compensation declared" if declared else "no compensation declared" + (
                    "" if klass == "internal_write" else "; founder decision required")
                self.journal.record("mission.compensation_required", {
                    "mission_id": mid, "action_id": aid, "capability": action.get("capability"),
                    "consequence_class": klass, "original_receipt": action.get("receipt"), "compensate": declared,
                    "lifecycle": m.status, "reason": reason, "at": iso(now)}, key=[mid, aid, "compensate"])
            if declared is None:
                if klass != "internal_write":
                    self._compensation_ask(m, action, klass, now)
                rows.append({"action_id": aid, "state": "COMPENSATION_REQUIRED"})
            elif dispatched or (self._stop_check is not None and self._stop_check()):
                # One dispatch per mission step, like any action, so a STOP that arrives during one
                # admits no further compensation in this tick; the rest run on later ticks.
                rows.append({"action_id": aid, "state": "NEXT_TICK"})
            else:
                state = self._run_compensation(m, action, klass, declared, now)
                dispatched = state not in ("WAITING", "DECLINED", "ESCALATED")
                rows.append({"action_id": aid, "state": state})
        return {"compensation": rows} if rows else {}

    def _compensation_answer(self, m: MissionState, action: dict) -> dict | None:
        """The COMPENSATION ask raised for this executed effect: with the founder's answer when there is one,
        else ``{"request_id": rid}`` (asked, not yet answered). None when the founder was never asked."""
        scope = sha256_json({"compensate": action["action_id"], "receipt": action.get("receipt")})
        for rid, request in self.book.requests.items():
            if request.get("mission_id") == m.mission_id and request.get("kind") == "COMPENSATION" \
                    and request.get("scope_digest") == scope and rid not in self.book.withdrawn:
                return {"request_id": rid, **self.book.answers.get(rid, {})}
        return None

    def _run_compensation(self, m: MissionState, action: dict, klass: str, declared: dict, now: datetime) -> str:
        mid, aid, original = m.mission_id, action["action_id"], action.get("receipt")
        manifest, adapter, missing = self._resolve(declared)
        params, target = declared.get("params", {}), declared["target"]
        # The registered manifest names the compensation's exact scope also when its capability is detached or
        # unavailable now, so what the Gate kept for it is found whatever the capability's state is.
        known = manifest or self.registry.manifests.get(declared.get("capability"))
        scope = None if known is None else self.office.scope_digest(
            mission_id=mid, capability_id=known.capability_id, params=params, target=target,
            consequence_class=known.consequence_class, cost_usd=0.0)
        record = {"mission_id": mid, "action_id": aid, "capability": getattr(known, "capability_id", None),
                  "target": target, "original_receipt": original, "scope_digest": scope}
        settled = None if scope is None else self._dispatched_compensation(scope, aid, original)
        if settled is not None:
            # The Gate already dispatched this compensation and the body stopped before recording it. The Gate's
            # record decides first, as for a strategy (_recover_dispatch), and whatever happened to the capability
            # since. Deciding by the capability's state first said of a compensation that had completed that it
            # "did not complete" (detached) or recorded it UNAVAILABLE with no receipt (attached, not runnable
            # here), and hid a refusal's receipt and an unknown outcome the same way.
            return self._record_compensation(m, action, klass, record, settled, now)
        if manifest is None:
            self._compensation_ask(m, action, klass, now, failure=[f"compensating capability {missing} is not usable"])
            return "ESCALATED"
        if manifest.capability_id in METERED_SPEND:      # signed before validate_mission refused it
            self._compensation_ask(m, action, klass, now, failure=[
                f"{manifest.capability_id} spends money by itself; GREG runs no unpaid compensation through it"])
            return "ESCALATED"
        if any(r["kind"] == "APPROVAL" and r["scope_digest"] == scope for r in self.book.open_requests()):
            return "WAITING"                    # the founder decides this exact scope; no re-evaluation meanwhile
        if scope in m.rejected_scopes:
            self.journal.record("mission.compensated", {**record, "status": "DECLINED", "receipt": None, "at": iso(now),
                                                        "reasons": ["founder rejected this compensating action"]},
                                key=[mid, aid, "compensated"])
            return "DECLINED"
        held = m.compensation_hold
        if held is not None and scope not in m.approved_scopes:
            # Founder policy 2026-11-11: the device key whose command ended this mission was revoked before the Gate
            # dispatched this compensation (the lookup above found nothing for it). A revoked device's command
            # starts no new execution, so the compensation needs a decision of its own for this exact scope. An
            # approval that stands for the scope (the founder's, or a still delegated device's) is that decision;
            # one the revoked key gave left the mission at the revocation.
            self._request(m, kind="APPROVAL", scope_digest=scope, action_id=aid,
                          why=f"compensation of {aid}: the mission was ended ({m.status}) by a command of the device "
                              f"key {held['device_key_id']}, which was revoked at {held['at']} before this "
                              "compensation was dispatched; a revoked device's command starts no new execution",
                          recommendation=f"approve the compensating action signed with {aid} "
                                         f"({manifest.capability_id} on {target}) if you want the effect undone",
                          alternatives=["reject: the executed effect stands; nothing is run for it"],
                          requested={"capability": manifest.capability_id, "target": target,
                                     "consequence_class": manifest.consequence_class, "cost_usd": 0.0}, now=now,
                          evidence={"original_receipt": original, "lifecycle": m.status, "ended_by": dict(held)},
                          consequence="the executed effect stands; nothing is run for it", params=params,
                          quoted=(held["signer"],), compensation=True)
            return "WAITING"
        if m.status == "SUPERSEDED" and scope not in m.approved_scopes:
            # A successor mission may rely on this effect: undoing it is the founder's call, for this exact scope.
            self._request(m, kind="APPROVAL", scope_digest=scope, action_id=aid,
                          why=f"compensation of {aid}: the mission was superseded, and its successor may rely on "
                              f"the effect this compensation would undo",
                          recommendation=f"approve the compensating action signed with {aid} "
                                         f"({manifest.capability_id} on {target}) only if the successor does not "
                                         "need the effect",
                          alternatives=["reject: the executed effect stands; nothing is run for it"],
                          requested={"capability": manifest.capability_id, "target": target,
                                     "consequence_class": manifest.consequence_class, "cost_usd": 0.0}, now=now,
                          evidence={"original_receipt": original, "lifecycle": m.status},
                          consequence="the executed effect stands; nothing is run for it", params=params,
                          compensation=True)
            return "WAITING"
        outcome = self.office.act(
            mission_id=mid, cone=m.cone, command_digest=m.command_digest, manifest=manifest, adapter=adapter,
            ctx=self._context(m, manifest), params=params, target=target, cost_usd=0.0,
            expected_outcome=f"compensation of {aid}", evidence_refs=[original] if original else [],
            # Unpaid by construction (cost 0; self-spending capabilities refused), so an overrun of the cone
            # by earlier spend is no reason to refuse undoing an effect: the budget clause sees what it adds.
            attempt=compensation_attempt(aid, original), spent_usd=min(m.committed_usd, m.cone.budget_usd),
            approved_scopes=m.approved_scopes)
        if outcome.status in ("OUTSIDE_SCOPE", "NEEDS_DECISION"):
            self._request(m, kind="APPROVAL", scope_digest=outcome.scope_digest, action_id=aid,
                          why=f"compensation of {aid}: " + "; ".join(outcome.reasons)[:400],
                          recommendation=f"approve the compensating action signed with {aid} "
                                         f"({manifest.capability_id} on {target})",
                          alternatives=["reject: the executed effect stands; nothing is run for it"],
                          requested={"capability": manifest.capability_id, "target": target,
                                     "consequence_class": manifest.consequence_class, "cost_usd": 0.0}, now=now,
                          evidence={"original_receipt": original, "lifecycle": m.status},
                          consequence="the executed effect stands; nothing is run for it", params=params,
                          compensation=True)
            return "WAITING"
        return self._record_compensation(m, action, klass, record, outcome, now)

    def _dispatched_compensation(self, scope: str, aid: str, original) -> ActionOutcome | None:
        """What the Gate itself holds for this compensation's one proposal; None when it never dispatched it.

        A compensation writes no intent of its own before it is dispatched (a strategy writes mission.dispatching).
        Its proposal is derived from its exact scope and the receipt it compensates, so the Gate's dispatch claim
        and receipt are found again by that identity. A receipt is read by the office's one reader (positive: done;
        negative: the capability's refusal with its own reason; anything else: unknown), and a claim with no
        receipt is an unknown outcome, as in _recover_dispatch. Nothing is dispatched here, and nothing is
        authorized by it: a compensation the Gate holds nothing for goes on to the capability, cone and approval
        checks as before. A capability registered again under another consequence class has another scope, so a
        dispatch made under the earlier one is not found by this lookup."""
        proposal_id = self.office.proposal_id(scope, compensation_attempt(aid, original))
        claim, receipt = self.office.prior(proposal_id)
        if claim is None:
            return None
        base = dict(proposal_id=proposal_id, scope_digest=scope)
        if receipt is not None:          # a compensation is unpaid by construction, so no cost is booked for it
            return self.office.outcome_of(
                receipt, cost_usd=0.0,
                reused="retained receipt of a compensation the body did not record before it stopped", **base)
        return ActionOutcome("UNCERTAIN", ["dispatch claimed without receipt; the body stopped inside it, so its "
                                           "outcome is unknown"], grant_id=claim.payload.get("grant_id"), **base)

    def _record_compensation(self, m: MissionState, action: dict, klass: str, record: dict, outcome, now) -> str:
        """Record one Gate outcome of a compensation, once (its fact key), and ask about one that did not complete."""
        self.journal.record("mission.compensated", {**record, "status": outcome.status, "receipt": outcome.receipt_hash,
                                                    "reasons": [str(r)[:300] for r in outcome.reasons], "at": iso(now)},
                            key=[record["mission_id"], record["action_id"], "compensated"])
        if outcome.status != "DONE":            # refused, unavailable or uncertain: never blind-retried
            self._compensation_ask(m, action, klass, now, failure=outcome.reasons)
        return outcome.status

    def _compensation_ask(self, m: MissionState, action: dict, klass: str, now: datetime, *, failure=None) -> str:
        """One founder decision for an executed effect GREG does not undo: none was signed, or the signed
        compensation did not complete. The answer is only recorded; nothing is executed for it."""
        aid, original = action["action_id"], action.get("receipt")
        strategy = next((s for s in m.spec["strategies"] if s["action_id"] == aid), {})
        evidence = {"original_receipt": original, "capability": action.get("capability"),
                    "target": strategy.get("target"), "consequence_class": klass, "lifecycle": m.status,
                    "executed_at": action.get("at"),
                    **({"compensation_failed": [str(r)[:300] for r in failure]} if failure else {})}
        return self._request(
            m, kind="COMPENSATION", scope_digest=sha256_json({"compensate": aid, "receipt": original}), action_id=aid,
            why=f"{aid} executed a {klass} effect through {action.get('capability')} before the mission ended "
                f"({m.status}); " + ("its signed compensation did not complete" if failure
                                     else "the mission signed no compensating action for it"),
            recommendation="inspect the retained receipt, then undo or accept the effect yourself",
            alternatives=["approve: record that you have handled this effect", "reject: record that the effect stands"],
            requested={"action_id": aid, "consequence_class": klass, "spend": "none",
                       "execution": "none: GREG runs no compensation that was not signed with the strategy"},
            now=now, evidence=evidence, consequence="the effect stays recorded as compensation required; nothing runs")

    def _capability_ask(self, m: MissionState, function: str, purpose: str) -> dict:
        """Section 60 for a missing capability: what was searched, what each route costs."""
        opened = [e.payload for e in self.journal.replay("deficit.opened")
                  if e.payload["mission_id"] == m.mission_id and e.payload["function"] == function]
        deficit_id = opened[-1]["deficit_id"] if opened else None
        routes = [{"route": e.payload["route"], "result": e.payload["result"]}
                  for e in self.journal.replay("genesis.route") if deficit_id and e.payload["deficit_id"] == deficit_id]
        rejected = self._rejected_for(m, function)     # already answered for this need: listed, never offered again
        listed = [c for c in self.registry.by_function(function) if c.capability_id not in rejected]
        listed += [self.registry.manifests[cid] for cid in self._attach_candidates(m, function)
                   if cid in self.registry.manifests and cid not in rejected
                   and all(c.capability_id != cid for c in listed)]
        evidence = {"function": function, "required_by": purpose, "deficit_id": deficit_id,
                    "searched": routes or [{"route": "genesis", "result": "not available on this body"
                                            if self.genesis is None else "no route recorded"}],
                    "registered": [{"capability_id": c.capability_id, "state": self.registry.state[c.capability_id],
                                    **({"mechanism": _mechanism_summary(c.provenance)}
                                       if c.provider.startswith("installed:python:") else {})}
                                   for c in listed],
                    **({"already_answered": [{"capability_id": cid, "request_id": rid, "answer": "reject"}
                                             for cid, rid in rejected.items()]} if rejected else {})}
        engine = self.genesis.construction_engine(function) if self.genesis is not None else None
        if engine:   # a constructible function first needs its engine; both are attachable from this ask
            evidence["registered"] += [{"capability_id": c.capability_id, "state": self.registry.state[c.capability_id],
                                        "role": f"engine ({engine}) {function} is constructed over"}
                                       for c in self.registry.by_function(engine) if c.capability_id not in rejected]
        return {"resource": "capability", "evidence": evidence,
                "expected_effect": f"the blocked step ({purpose}) proceeds once a verified capability for "
                                   f"{function} is attached",
                "uncertainty": "whether a service, tool or build passes the frozen verification is unknown until "
                               "it is tried; no provider price was looked up",
                "options": [
                    {"option": "provide an API key/connector for a service that performs this function (held by "
                               "the secret broker, never written to the ledger)",
                     "cost": "the provider's price, if any; the credential is exposed to that provider",
                     "expected_effect": "a capability using it can be verified and attached; the mission resumes"},
                    {"option": "install software that performs this function; genesis verifies it before attaching",
                     "cost": "your installation time; the software's license",
                     "expected_effect": "attached only if it passes the frozen verification; the mission resumes"},
                    {"option": "add a capability contract (examples and held-out cases) so a bounded adapter can be "
                               "built and verified",
                     "cost": "none in money; model time if you selected a model route",
                     "expected_effect": "a built capability attaches only after it passes the held-out cases"},
                    {"option": "revise the strategy", "cost": "none",
                     "expected_effect": "the mission continues on strategies that do not need this function"},
                    self._abandon_option(m)]}

    def _access_ask(self, m: MissionState, aid: str, manifest, gap: dict, now: datetime) -> str | None:
        """Section 60, "I need access to this account to answer reliably": the action worked,
        but a service refused reads a credential would allow. Informational, never a blocker;
        one ask per credential per mission. Asking grants nothing: only Alfonso stores a
        credential, on the body, with `greg secret set`."""
        handle = gap.get("credential")
        if handle not in manifest.credentials:
            return None                     # a capability may only ask for a handle it declares
        refused = gap["evidence"].get("refused", {})
        return self._request(
            m, kind="ACCOUNT_ACCESS", scope_digest=sha256_json({"credential": handle}), action_id=aid,
            why=f"{gap['service']} refused {len(refused) or 'some'} read(s) this mission needed; "
                "the result was delivered with those gaps listed",
            recommendation=f"if you want complete answers, create a read-only token for these repositories and "
                           f"store it on this body with: greg secret set {handle}",
            requested={"credential": f"{handle}: read-only; held by the secret broker on this body, never in the "
                                     "ledger, revocable by you at any time",
                       "spend": "none requested"},
            now=now,
            resource={"resource": "account_access", "evidence": gap["evidence"],
                      "expected_effect": "later runs read what was refused, so the gaps listed in the result close",
                      "uncertainty": "GitHub does not say which refusals were rate limits and which were missing "
                                     "access; some may clear on their own, and a token only helps for repositories "
                                     "it is granted",
                      "options": [
                          {"option": f"store a read-only token with: greg secret set {handle}",
                           "cost": "none in money; the token can read what you grant it until you revoke it",
                           "expected_effect": "authenticated reads; the refused repositories are read on the next run"},
                          {"option": "narrow the mission to fewer repositories", "cost": "none",
                           "expected_effect": "fewer calls; the remaining repositories are more likely to be read"},
                          {"option": "do nothing: keep results with their gaps listed", "cost": "none",
                           "expected_effect": "results stay partial; every gap stays visible in each result"}]})

    def _cognition_ask(self, m: MissionState, aid: str, receipt: dict, now: datetime) -> str | None:
        """Goal gravity for the Mind: a persistent goal pulls the intelligence it needs. A cognition
        receipt that abstained because the eligible families are built but not attached becomes one
        ask naming them with their native-benchmark admission (greg/cognition/genome_library.py).
        A family REJECTED or SUPERSEDED on its own geometry is listed, never recommended. Informational,
        never a blocker; asking grants nothing: only Alfonso attaches, with ``greg attach``."""
        from greg.cognition.genome_library import inventory
        waiting = sorted({r["method"] for r in receipt.get("alternative_methods_considered") or []
                          if not r.get("eligible") and str(r.get("reason", "")).startswith("state ")})
        if not waiting:
            return None
        library = {e.genome_id: e for e in inventory()}
        families = [{"capability": cid, "admission": library[cid].admission if cid in library else "NOT_INVENTORIED",
                     "layer": library[cid].layer if cid in library else None,
                     "detail": library[cid].detail[:200] if cid in library else "",
                     "evidence_refs": list(library[cid].evidence_refs) if cid in library else []} for cid in waiting]
        # never recommend a composition stage on its own: the compiler rejects it as a standalone decision, so
        # the hook's admissible set follows the compiler's rule (review of #179, M2)
        order = ("DEFAULT_FOR_GEOMETRY", "NICHE_CAPABILITY", "EXPERIMENTAL", "NOT_INVENTORIED")
        admissible = sorted((f for f in families if f["admission"] in order), key=lambda f: order.index(f["admission"]))
        best = admissible[0] if admissible else None
        chain = receipt.get("chain_recipe")
        # More than one method, or a chain whose stages only work together: one grant over all of them, signed
        # once, instead of one attach (and one more interruption) per method (greg/method_grant.py).
        together = ("greg grant --id " + f"{m.mission_id.removeprefix('m:')}-{aid}"[:64] + " "
                    + " ".join(f"--capability {c}" for c in waiting)
                    + f" --days 7 --purpose 'read-only methods for {aid} of {m.mission_id}' --print-only"
                    " (review it, then sign it without --print-only)") if chain or len(waiting) > 1 else None
        return self._request(
            m, kind="CAPABILITY_ATTACH", scope_digest=sha256_json({"cognition": waiting}), action_id=aid,
            why=(f"{aid} composes {chain}; its stages need {len(waiting)} built, verified methods that are not "
                 f"attached, so the chain abstained at {receipt.get('abstained_stage')}") if chain else
                f"{aid} needed {receipt.get('epistemic_class')} cognition; the eligible families are built and "
                "verified but not attached, so the receipt abstained",
            recommendation=(f"attach the {len(waiting)} methods together, once, in one bounded read-only grant: "
                            f"{together}") if together else
                           (f"attach {best['capability']} (native-benchmark admission: {best['admission']}) with: "
                            f"greg attach {best['capability']}") if best else
                           "do not attach: every eligible family lost to a simpler method on its own benchmark; "
                           "revise the mission's operation",
            requested={"capabilities": waiting, "spend": "none requested"}, now=now,
            resource={"resource": "capability",
                      "evidence": {"families": families, "receipt": receipt.get("missing_information", [])[:3]},
                      "expected_effect": "the next attempt is answered by the attached family and re-verified by the "
                                         "independent checker; the mission's own success checks still decide",
                      "uncertainty": "admission was measured on synthetic native benchmarks, not on this mission's data",
                      "options": ([{"option": together, "cost": "none in money; read-only methods only, for 7 "
                                                                 "days, revocable with greg grant-revoke",
                                    "expected_effect": "every listed method becomes routable at once; the mission "
                                                       "selects and combines them without asking again"}]
                                  if together else []) +
                                 [{"option": f"greg attach {f['capability']}", "cost": "none in money",
                                   "expected_effect": f"{f['capability']} becomes routable ({f['admission']})"}
                                  for f in admissible[:3]] +
                                 [{"option": "do nothing: the mission tries its other strategies", "cost": "none",
                                   "expected_effect": "this step keeps abstaining"}]})

    def _spend_ask(self, m: MissionState, s: dict, outcome, routing_decision: dict) -> dict:
        """Section 60 for money: an approval that spends is a resource ask with its own evidence."""
        cost = float(s["cost_usd"])
        others = [x["action_id"] for x in m.spec["strategies"] if x["action_id"] != s["action_id"]][:5]
        return {"resource": "spend",
                "evidence": {"policy": [str(r)[:300] for r in outcome.reasons], "routing": routing_decision,
                             "budget": {"spent_usd": m.spent_usd, "budget_usd": m.cone.budget_usd,
                                        **({"reserved_usd": m.reserved_usd} if m.reserved else {})}},
                "expected_effect": f"advances {sorted(s['advances'])} if the action succeeds",
                "uncertainty": f"estimated reliability {routing_decision['reliability']:.2f} from this body's "
                               "record of the capability; the outcome is re-observed, never assumed",
                "options": [
                    {"option": f"approve {s['action_id']}", "cost": f"${cost:.2f} from this mission's budget",
                     "expected_effect": f"runs once; advances {sorted(s['advances'])} if it succeeds"},
                    {"option": "reject: the mission will try alternatives or ask again", "cost": "none",
                     "expected_effect": "no money is spent; the mission tries " + (", ".join(others) or
                                                                                 "no other strategy") + " or asks again"}]}

    def _pursue(self, m: MissionState, now: datetime, failing: set, evidence: list, *,
                prepare_for: str | None = None) -> dict:
        """Choose and run the highest-leverage strategy for the failing checks.

        ``prepare_for`` (the strategy whose APPROVAL the founder has not answered yet) restricts the turn
        to static strategies whose exact scope lies inside the cone: nothing is asked, nothing blocks,
        and the awaited strategy itself never runs here."""
        from greg.pipeline import resolve, BindingError
        if self._unsettled(m) is not None:     # never dispatch past an unsettled interruption, whatever the path
            resumed = self._resume_unsettled(m, now, displace=True)
            return resumed if resumed is not None else {"state": "BLOCKED", "blocker": m.blocker}
        candidates = []
        records = routing.track_record(self.journal)
        value = float(m.spec.get("value_per_check_usd", 1.0))
        held = {}                            # strategies waiting on a precondition observation says fails
        bound = {}                           # action_id -> (params, binding provenance, source receipts)
        inline = {}                          # action_id -> (params, provenance) of inline $from_action inputs
        corrected = {}                       # action_id -> the evidence correction holding its input
        # A precondition is honoured only when this pass measured it passing. A check it could not measure, or saw
        # failing, holds the strategies that require it, whether or not the caller pursues that check here
        # (preparation leaves out the checks the awaited move advances; review of #209, E2).
        unmeasured = set(getattr(self, "sensor_errors", ())) - failing
        unproven = failing | unmeasured | set(getattr(self, "observed_failing", ()))
        cooling = {}                         # action_id -> retry_at, for strategies a dependency outage refused
        for index, s in enumerate(m.spec["strategies"]):
            gain = len(set(s["advances"]) & failing)
            if not gain or s["action_id"] in m.failed or s["action_id"] in m.excluded:
                continue
            if not retry.may_dispatch(s, m.attempts.get(s["action_id"], 0), now)[0]:
                continue           # a signed retry allowance spent or past its deadline: the founder decides
            outage = m.transient.get(s["action_id"])
            if outage is not None and instant(outage["retry_at"]) > now:
                cooling[s["action_id"]] = outage["retry_at"]
                continue
            if prepare_for is not None and (s["action_id"] == prepare_for or not self._inside_cone(m, s, now)):
                continue
            if set(s.get("requires", [])) & unproven:
                held[s["action_id"]] = sorted(set(s["requires"]) & unproven)
                continue
            try:      # inputs that cannot resolve (or be consumed) yet hold the strategy: an alternative runs,
                bound[s["action_id"]], inline_out = self._inputs(m, s)   # or the founder is asked
            except (Unbound, BindingError) as why:
                held[s["action_id"]] = [f"input: {why}"]
                if isinstance(why, CorrectionHold):
                    corrected[s["action_id"]] = why.hold
                continue
            if inline_out is not None:
                inline[s["action_id"]] = inline_out
            manifest = self._manifest_for(s)
            neg_expected, route, _, estimate = rank_key(
                s, index, failing, manifest, records.get(manifest.capability_id) if manifest else None, value)
            candidates.append((neg_expected, route, index, s, estimate))
        if not candidates and prepare_for is not None:
            return {"state": "NOTHING_TO_PREPARE"}
        if not candidates and cooling:
            # Every remaining route waits out a dependency outage (section 11, behaviour 7): GREG looks again when
            # the earliest back-off ends. The founder is not asked for a strategy; none of them failed.
            first = min(cooling.values(), key=instant)
            self._schedule(m, now, max(1, math.ceil((instant(first) - now).total_seconds())))
            return {"state": "DEPENDENCY_RETRY", "actions": sorted(cooling), "retry_at": first}
        waits_on = {c for cs in held.values() for c in cs}
        if not candidates and held and waits_on <= set(getattr(self, "awaiting_repair", ())):
            # Every remaining route waits only on a check whose formed sensor capability faulted for the first time
            # in a row. Self-repair replaces that capability on its second strike, so the mission looks again
            # instead of asking the founder for a strategy; before, it asked and withdrew the question two passes
            # later. A fault self-repair does not act on (a second strike it left alone) is not in the set, and
            # the question below is asked as before.
            self._schedule(m, now, 30)
            return {"state": "SENSOR_RETRY", "checks": sorted(waits_on)}
        if not candidates and corrected:
            # A step would consume an output corrected after delivery: the mission blocks on that correction, named,
            # instead of running the step on it or asking for a new strategy. Every held step is asked about, so a
            # reject of one leaves the others answerable. Completed actions keep their receipts.
            advances = {s["action_id"]: sorted(set(s["advances"]) & failing) for s in m.spec["strategies"]}
            steps = [{"action_id": aid, "cause_id": hold["cause_id"], "class": hold["class"],
                      "receipt": hold["receipt"], "request_id": self._ask_corrected_input(m, aid, hold, now),
                      "advances": advances[aid]} for aid, hold in sorted(corrected.items())]
            steps.sort(key=lambda x: x["request_id"] in self.book.answers)       # an open question is named first
            aid = steps[0]["action_id"]
            self._block(m, {"type": "correction", **steps[0], "steps": steps,
                            "why": f"{aid}: " + str(CorrectionHold(corrected[aid])),
                            "reconsider": CONSTRAINT_LIFTED_BY["CORRECTED_INPUT"]})
            return {"state": "BLOCKED", "blocker": m.blocker}
        if not candidates:
            key = sha256_json({"failing": sorted(failing), "failed": sorted(m.failed), "excluded": sorted(m.excluded)})
            split = {c: v for c, v in sorted(getattr(self, "disagreements", {}).items()) if c in failing}
            declined = sorted(a for a, r in m.excluded.items() if r.startswith("declined by the person"))
            why = ((f"the person declined {', '.join(declined)}; that refusal stands, and GREG asks nothing more of "
                    "them") if declined else
                   ("the remaining strategies wait on checks that observation says fail: "
                    + ", ".join(sorted({c for cs in held.values() for c in cs})))
                   if held else "every strategy for the failing checks is exhausted, refused or excluded")
            if split:
                why = (f"qualified intelligences disagree on {', '.join(split)}; GREG keeps every view and does not "
                       f"vote, so it cannot close on either; " + why)
            tradeoffs = {a: r for a, r in sorted(m.failed.items()) if r.startswith("regressed ")}
            routes = [s["action_id"] for s in m.spec["strategies"] if set(s["advances"]) & failing]
            blamed = "; ".join(f"{a} {r.split(',')[0]}" for a, r in tradeoffs.items())
            if tradeoffs and not split and routes and all(a in tradeoffs for a in routes):
                why = ("every remaining route improves one check only by breaking another that already passed ("
                       + blamed + "); GREG will not trade one for the other on its own")
            elif tradeoffs and not split:
                why += "; routes that broke a check which already passed are not repeated (" + blamed + ")"
            if unmeasured:
                why += ("; GREG could not measure " + ", ".join(sorted(unmeasured)) + ", so it neither pursues "
                        "nor relies on " + ("it" if len(unmeasured) == 1 else "them"))
            rid = self._request(m, kind="NO_STRATEGY", scope_digest=key, action_id=None, why=why,
                                recommendation=("review both views and decide, or add an independent verifier that "
                                                "can settle the question" if split else
                                                "decide which check matters more, or add a strategy that satisfies "
                                                "both" if tradeoffs and routes and all(a in tradeoffs for a in routes) else
                                                "ask someone else in a new signed mission, do the work yourself, "
                                                "or abandon" if declined else
                                                "add or revise strategies, widen scope, or abandon the mission"),
                                alternatives=["sign a new mission naming someone else",
                                              "do the work yourself and place the deliverable where the check reads it",
                                              "abandon the mission"] if declined else
                                ["add or revise strategies for the failing checks", "widen the scope",
                                 "abandon the mission"],
                                requested={"failing_checks": sorted(failing)}, now=now,
                                evidence={"failing_checks": sorted(failing), "failed": dict(sorted(m.failed.items())),
                                          "excluded": dict(sorted(m.excluded.items())),
                                          **({"held_by_precondition": held} if held else {}),
                                          **({"unmeasured_checks": sorted(unmeasured)} if unmeasured else {}),
                                          **({"tradeoffs": tradeoffs} if tradeoffs else {}),
                                          **({"disagreement": split} if split else {})})
            if m.actions_done and not held:
                # Every admissible strategy ran and these signed checks still fail: a failure closure. The
                # separate process appraises it as it does an achievement, so settlement hears failures too.
                # Qualified intelligences that disagree are not a measured failure: GREG keeps every view and does
                # not vote, so it closes on neither (the ask above carries the disagreement to the founder).
                # Only a failure GREG measured is certified: a refused read, an abstaining receipt or an input not
                # resolvable yet is pursued like a failure, but is no reading of one (review of #209, E1 and E4).
                # A check the evidence could not decide is not pursued, so it is not in ``failing``; the closure
                # still names it as unmeasured, as the ask does (review of #209 by a separate session, F1).
                unread = failing & (set(getattr(self, "sensor_errors", ())) | set(getattr(self, "unread", ())))
                # One failure closure per completed-action count, as a hold is recorded once. The mission reaches
                # this point again at a later time when a blocker in between was lifted (its sensor detached, then
                # attached again); recording the closure a second time under the same identity with a new time was
                # refused by the journal, and that refusal crashed every later tick.
                closed = self.journal.retained("mission.unmet", [m.mission_id, "unmet", m.actions_done]) is not None
                if not split and failing - unread and not closed:
                    self.journal.record("mission.unmet", {
                        "mission_id": m.mission_id, "failing_checks": sorted(failing - unread),
                        **({"unmeasured_checks": sorted(unread | unmeasured)} if unread | unmeasured else {}),
                        "actions_done": m.actions_done,
                        "closure_rule": "every admissible strategy ran; these signed checks re-observed failing",
                        "at": iso(now)}, key=[m.mission_id, "unmet", m.actions_done])
            self._block(m, {"type": "decision", "request_id": rid, "why": "no admissible strategy",
                            "failing_checks": sorted(failing), "reconsider": "founder revises mission"})
            return {"state": "BLOCKED", "blocker": m.blocker}
        # A retained cross-mission demotion (greg/improvement.py) reorders admitted strategies; it removes none.
        demotions = improvement.strategy_demotions(self.journal)
        demoted = {c[3]["action_id"] for c in candidates if improvement.demotion_rank(m.spec, c[3], demotions)}
        candidates.sort(key=lambda c: (c[3]["action_id"] in demoted, *c[:3]))
        s = candidates[0][3]
        routing_decision = {"chosen": s["action_id"], "expected_value": round(-candidates[0][0], 4),
                            "reliability": round(candidates[0][4], 4),
                            "alternatives": [{"action_id": c[3]["action_id"], "expected_value": round(-c[0], 4),
                                              "reliability": round(c[4], 4)} for c in candidates[1:6]]}
        if demoted:
            routing_decision["demoted"] = sorted(demoted)
        manifest, adapter, _ = self._resolve(s)
        if manifest is None and prepare_for is not None:
            return {"state": "NOTHING_TO_PREPARE"}
        if manifest is None:
            if self._deficit(m, s, now, purpose=f"strategy {s['action_id']}") is None:
                return {"state": "BLOCKED", "blocker": m.blocker}
            # Forming it may have spent (a build is booked on this cone): the act is admitted on what is left.
            self.book.rebuild()
            m = self.book.missions[m.mission_id]
            manifest, adapter, _ = self._resolve(s)
            if manifest is None:
                return {"state": "BLOCKED", "blocker": m.blocker}
        aid = s["action_id"]
        attempt = m.attempts.get(aid, 0)
        params, bindings, sources = bound.get(aid, (s.get("params", {}), [], []))
        # Two typed-handoff syntaxes, one resolver order: signed ``bind`` edges (above) first, then
        # inline ``$from_action`` references (#156/#159 pipeline). Both read only retained Gate
        # receipts of this mission; neither can touch capability, target, cost or scope.
        try:
            bound_params, input_bindings = inline[aid] if aid in inline and not bindings else \
                resolve(params, self.journal, m.mission_id)
        except BindingError as exc:          # held during selection; reaching here is a recorded refusal
            self.journal.record("mission.action", {
                "mission_id": m.mission_id, "action_id": aid, "attempt": attempt, "status": "REFUSED",
                "reasons": ["pipeline input unavailable: " + str(exc)[:280]], "receipt": None,
                "cost_usd": 0.0, "at": iso(now)},       # no capability: its input failed, not the capability
                key=[m.mission_id, aid, attempt, "input"])
            return {"state": "REPLANNING", "action": aid, "why": "pipeline input unavailable"}
        # A worker's own provider budget never exceeds the cost Alfonso signed for the strategy: whatever the
        # params say, the dispatch carries at most the signed ceiling, so no spend can escape the budget.
        budget_capped = None
        requested = bound_params.get("max_budget_usd") if isinstance(bound_params, dict) else None
        if isinstance(requested, (int, float)) and not isinstance(requested, bool) \
                and requested > float(s.get("cost_usd", 0.0)) + 1e-9:
            budget_capped = {"signed_cost_usd": float(s.get("cost_usd", 0.0)), "requested_usd": float(requested)}
            bound_params = {**bound_params, "max_budget_usd": float(s.get("cost_usd", 0.0))}
        # Write-ahead: the exact proposal is on the ledger before the Gate is asked, so a body that dies inside
        # the dispatch finds it again on restart and settles it from the Gate's own record (_recover_dispatch).
        # The same digest the Gate computes for this act: a paid scope binds the spend state it was dispatched at
        # (#157 via #184), so the intent's proposal is exactly the Gate's and a pre-approval covers exactly it.
        scope = AuthorityOffice.scope_digest(mission_id=m.mission_id, capability_id=manifest.capability_id,
                                             params=bound_params, target=s["target"],
                                             consequence_class=manifest.consequence_class,
                                             cost_usd=float(s.get("cost_usd", 0.0)),
                                             spent_usd=m.committed_usd, budget_usd=m.cone.budget_usd)
        self._admit()            # last, before the write-ahead: an intent on the ledger is always one to be settled
        self.journal.record("mission.dispatching", {
            "mission_id": m.mission_id, "action_id": aid, "attempt": attempt, "capability": manifest.capability_id,
            "scope_digest": scope, "proposal_id": AuthorityOffice.proposal_id(scope, attempt)},
            key=[m.mission_id, aid, attempt, scope])
        # A founder-signed SOP pre-approval covers exactly this step's final scope: the one dispatched,
        # after any budget cap, so a pre-approval never covers a scope it did not name.
        signed = frozenset({scope}) if pre_approved(m.spec, s, manifest) else frozenset()
        background = self.background if manifest.capability_id in BACKGROUND_CAPABILITIES else None
        ctx = self._context(m, manifest)
        if background is not None:
            # Read from inside the adapter while the turn goes on: a lock-free predicate (the turn's stop check
            # can read the inbox, which writes the ledger).
            ctx = dataclasses.replace(ctx, stop_check=background.stop_for(m.mission_id))

        def act(wrap):
            return self.office.act(
                mission_id=m.mission_id, cone=m.cone, command_digest=m.command_digest, manifest=manifest,
                adapter=adapter, around=wrap, ctx=ctx, params=bound_params, target=s["target"],
                cost_usd=float(s.get("cost_usd", 0.0)),
                expected_outcome=s.get("expected_outcome", "strategy executed"),
                evidence_refs=evidence + [r for r in sources if r not in evidence], attempt=attempt,
                spent_usd=m.committed_usd, approved_scopes=m.approved_scopes,
                evidence_confidence=float(s.get("evidence_confidence", 1.0)), signed_scopes=signed)

        def finish(outcome, off_turn: bool):
            mission, when = m, now
            if off_turn:   # recorded after other turns ran: the mission as the ledger holds it now, at this time
                self.book.rebuild()
                mission, when = self.book.missions[m.mission_id], background.clock()
            if off_turn and outcome.status == "DONE" and background.interrupted.get(m.mission_id):
                # The founder withdrew this dispatch's authority while it ran (mission.dispatch_interrupted) and the
                # adapter finished before it saw the stop: it is reconciled like any interrupted worker, never
                # recorded as an ordinary success after its interruption (#273 re-review A).
                outcome.status = "UNCERTAIN"
                outcome.reasons = ["interrupted by the founder while it ran; it finished before it saw the stop, "
                                   "so its outcome and spend require reconciliation"]
            if (manifest.capability_id in WORKER_PRODUCERS and outcome.status == "DONE"
                    and isinstance(outcome.output, dict) and outcome.output.get("status") == "UNCERTAIN"):
                # Extracted from #157 (#184): the Gate completed collection, but the cancellable worker stopped
                # after possible partial effects and spend. Keep its receipt and route it through the same
                # no-blind-retry reconciliation as any uncertain act, with the signed cap reserved.
                outcome.status = "UNCERTAIN"
                outcome.reasons = ["worker execution interrupted; partial outcome and spend require reconciliation"]
            return self._record_outcome(mission, s, manifest, outcome, attempt=attempt,
                                        routing_decision=routing_decision, input_bindings=input_bindings,
                                        bindings=bindings, budget_capped=budget_capped, prepare_for=prepare_for,
                                        now=when, bound_params=bound_params)

        if background is None:
            return finish(act(lambda a: a), False)
        result = background.dispatch(m.mission_id, aid, attempt, act, finish, capability=manifest.capability_id)
        if result is None:   # the adapter runs off the turn; the mission is WORKING until its outcome is recorded
            return {"state": "WORKING", "action": aid, "attempt": attempt}
        return result

    def _recover_dispatch(self, m: MissionState, now: datetime) -> dict | None:
        """Settle a dispatch this body began but never recorded, before anything else is decided.

        A body killed inside ``office.act`` leaves its write-ahead intent (mission.dispatching) and possibly the
        Gate's dispatch claim, but no mission.action: the world may already show the effect, and observing first
        would close the mission over an unrecorded, unreconciled dispatch. The Gate's own record decides: a
        receipt is reused (DONE, its spend booked), a claim without a receipt is UNCERTAIN (its cap reserved,
        one reconciliation of exactly that dispatch, never a blind retry), and no claim means nothing happened.
        A free read_only claim without a receipt is left to observation: it cannot have changed the world or the
        budget, so recovering it first would only turn an answerable mission into a needless reconciliation."""
        recorded = {(e.payload["action_id"], e.payload["attempt"]) for e in self.journal.replay("mission.action")
                    if e.payload.get("mission_id") == m.mission_id}
        for intent in [e.payload for e in self.journal.replay("mission.dispatching")
                       if e.payload.get("mission_id") == m.mission_id]:
            if (intent["action_id"], intent["attempt"]) in recorded:
                continue
            claim, receipt = self.office.prior(intent["proposal_id"])
            s = next((x for x in m.spec["strategies"] if x["action_id"] == intent["action_id"]), None)
            manifest = self.registry.manifests.get(intent["capability"])
            if claim is None and receipt is None or s is None or manifest is None:
                continue                     # the Gate never dispatched it: nothing happened, nothing to settle
            if receipt is None and manifest.consequence_class == "read_only" and float(s.get("cost_usd", 0.0)) <= 0:
                # A free read-only dispatch cannot have changed the world or the budget: its unknown outcome gives
                # observation nothing to close over, so observation decides first, as it did before this recovery.
                continue
            base = dict(proposal_id=intent["proposal_id"], scope_digest=intent["scope_digest"])
            if receipt is not None:      # read as the office reads every receipt: its result decides, not its existence
                outcome = self.office.outcome_of(
                    receipt, cost_usd=float(s.get("cost_usd", 0.0)),
                    reused="retained receipt of a dispatch the body did not record before it stopped", **base)
            else:
                outcome = ActionOutcome("UNCERTAIN", ["dispatch claimed without receipt; the body stopped inside "
                                                      "it, so its outcome is unknown"],
                                        grant_id=claim.payload.get("grant_id"), **base)
            return {**self._record_outcome(m, s, manifest, outcome, attempt=intent["attempt"],
                                           routing_decision={"chosen": s["action_id"], "recovered": True},
                                           input_bindings=[], bindings=[], budget_capped=None, prepare_for=None,
                                           now=now), "recovered": intent["proposal_id"]}
        return None

    def _record_outcome(self, m: MissionState, s: dict, manifest, outcome, *, attempt, routing_decision: dict,
                        input_bindings: list, bindings: list, budget_capped, prepare_for, now: datetime,
                        bound_params: dict | None = None) -> dict:
        """Record one Gate outcome of strategy ``s`` and decide what the mission does next. ``bound_params`` is the
        scope the dispatch bound (its mcp.act reach and an ask's move digest are read from it)."""
        bound_params = bound_params if bound_params is not None else dict(s.get("params") or {})
        aid = s["action_id"]
        if (manifest.capability_id in WORKER_PRODUCERS and outcome.status == "DONE"
                and isinstance(outcome.output, dict) and outcome.output.get("status") == "UNCERTAIN"):
            # Extracted from #157 (#184): the Gate completed collection, but the cancellable worker stopped after
            # possible partial effects and spend. Keep its receipt and route it through the same no-blind-retry
            # reconciliation as any uncertain act, with the signed cap reserved. Read here, where every outcome is
            # recorded: in the dispatch alone, a body stopped between that receipt and this record recovered the
            # receipt as an ordinary DONE, booked the signed cap as spent and asked for no reconciliation. (The
            # dispatch keeps its own, now redundant, copy of this rule so this change leaves the dispatch site
            # as it was: PR #273 restructures that site, and the two then merge without a conflict there.)
            outcome.status = "UNCERTAIN"
            outcome.reasons = ["worker execution interrupted; partial outcome and spend require reconciliation"]
        record = {"mission_id": m.mission_id, "action_id": aid, "attempt": attempt, "status": outcome.status,
                  "reasons": [str(r)[:300] for r in outcome.reasons], "receipt": outcome.receipt_hash,
                  "capability": manifest.capability_id, "route": manifest.route,
                  "cost_usd": outcome.cost_usd if outcome.status == "DONE" else 0.0,
                  "scope_digest": outcome.scope_digest, "routing": routing_decision, "at": iso(now),
                  "input_bindings": input_bindings}
        if outcome.status == "DONE" and float(s.get("cost_usd", 0.0)) > 0:
            record.update(metered_spend(manifest.capability_id, outcome.output, outcome.cost_usd))
        if outcome.status == "UNCERTAIN":
            # Completion unknown: nothing is booked as spent, and the dispatch's worst case (its signed cap) is
            # reserved against the budget until a reconciliation settles this one dispatch.
            record.update(reserved_usd=float(s.get("cost_usd", 0.0)), proposal_id=outcome.proposal_id,
                          grant_id=outcome.grant_id,
                          spend_basis="reserved: completion unknown; the signed cap counts against the budget "
                                      "until this dispatch is reconciled")
            if manifest.retry_safe:
                streak = m.uncertain_streak.get(aid, 0) + 1
                record["retry"] = {"consecutive_unknown": streak, "limit": RETRY_LIMIT,
                                   "retry_in_seconds": retry_delay(streak) if streak < RETRY_LIMIT else None}
        if outcome.status in ("REFUSED", "UNAVAILABLE") and outcome.failure_class is not None:
            record["failure_class"] = outcome.failure_class
            if outcome.failure_class == "transient":
                streak = m.transient.get(aid, {}).get("streak", 0) + 1     # this record is the latest of the streak
                record["retry"] = {"consecutive_transient": streak, "retry_in_seconds": transient_delay(streak),
                                   "why": "a dependency outage, not evidence against the strategy: it is tried "
                                          "again after the back-off, an alternative runs meanwhile"}
        if bindings:
            record["bindings"] = bindings
        if budget_capped:
            record["budget_capped"] = budget_capped
        if outcome.status in ("OUTSIDE_SCOPE", "NEEDS_DECISION") and prepare_for is not None:
            return {"state": "NOTHING_TO_PREPARE"}    # preparation never asks; nothing was dispatched
        if outcome.status in ("OUTSIDE_SCOPE", "NEEDS_DECISION") and manifest.capability_id == "mcp.act":
            from greg.mcp_tools import reach_problem
            problem = reach_problem(bound_params)
            if problem is not None:          # refused before anyone is asked: the signed scope cannot run as written
                record["status"] = "REFUSED"
                record["reasons"].append(f"the signed mcp.act scope cannot run: {problem}")
                self.journal.record("mission.action", record, key=[m.mission_id, aid, attempt, "malformed"])
                return {"state": "REPLANNING", "action": aid}
        if outcome.status in ("OUTSIDE_SCOPE", "NEEDS_DECISION"):
            if outcome.scope_digest in m.rejected_scopes:
                record["status"] = "REFUSED"
                record["reasons"].append("founder already rejected this exact scope")
                self.journal.record("mission.action", record, key=[m.mission_id, aid, attempt, "rejected"])
                return {"state": "REPLANNING", "action": aid}
            move = self.office.scope_digest(mission_id=m.mission_id, capability_id=manifest.capability_id,
                                            params=bound_params, target=s["target"],
                                            consequence_class=manifest.consequence_class,
                                            cost_usd=float(s.get("cost_usd", 0.0)))
            rid = self._request(m, kind="APPROVAL", scope_digest=outcome.scope_digest, move_digest=move,
                                action_id=aid, why="; ".join(outcome.reasons)[:400],
                                recommendation=f"approve {aid} ({manifest.capability_id} on {s['target']}) "
                                               f"at ${s.get('cost_usd', 0.0)}: {s.get('rationale', '')}"[:400],
                                alternatives=[x["action_id"] for x in m.spec["strategies"] if x["action_id"] != aid][:5]
                                + ["reject: the mission will try alternatives or ask again"],
                                requested={"capability": manifest.capability_id, "target": s["target"],
                                           "consequence_class": manifest.consequence_class,
                                           "cost_usd": s.get("cost_usd", 0.0),
                                           # what the bound scope (the one the digest covers) lets it touch
                                           **exact_reach(manifest.capability_id, bound_params),
                                           **({"spend": f"${float(s['cost_usd']):.2f} for this one action"}
                                              if float(s.get("cost_usd", 0.0)) > 0 else {})},
                                now=now, resource=self._spend_ask(m, s, outcome, routing_decision)
                                if float(s.get("cost_usd", 0.0)) > 0 else None, params=bound_params)
            self._block(m, {"type": "decision", "request_id": rid, "action_id": aid, "why": record["reasons"][:3],
                            "reconsider": "founder approves or rejects this exact scope"})
            return {"state": "WAITING", "blocker": m.blocker}
        self.journal.record("mission.action", record, key=[m.mission_id, aid, attempt])
        if outcome.status == "UNCERTAIN":
            if manifest.retry_safe:
                streak = m.uncertain_streak.get(aid, 0) + 1          # this record is the latest of the streak
                if streak >= RETRY_LIMIT:
                    return {"state": "REPLANNING", "action": aid, "status": outcome.status,
                            "why": f"completion unknown on {streak} consecutive dispatches; retry limit reached"}
                delay = retry_delay(streak)
                if delay:
                    self._schedule(m, now, delay)
                return {"state": "RETRYING", "action": aid, "why": "read-only idempotent capability",
                        "attempt": attempt, "retry_in_seconds": delay}
            return self._settle_uncertain(m, s, manifest, aid, attempt, outcome.scope_digest, now, record=record)
        if outcome.status == "DONE" and isinstance(outcome.output, dict) and outcome.output.get("access_gap"):
            self._access_ask(m, aid, manifest, outcome.output["access_gap"], now)
        # A plain cognition receipt that abstained because built families are unattached (PR #155 lineage):
        # one informational attach ask. Compiler deficits naming a missing function go to Genesis below.
        if outcome.status == "DONE" and isinstance(outcome.output, dict) \
                and outcome.output.get("abstention_state") == "CAPABILITY_DEFICIT":
            self._cognition_ask(m, aid, outcome.output, now)
        # A composed chain that abstained at a stage for want of an attached method (2026-11-22): it used to raise
        # no attach ask at all, so the mission ran out of strategies and asked NO_STRATEGY, which no founder answer
        # could resolve. Now one ask names every withheld method the chain's stages need.
        elif outcome.status == "DONE" and isinstance(outcome.output, dict) \
                and outcome.output.get("state") == "STAGE_ABSTAINED" and any(
                    st.get("abstention_state") == "CAPABILITY_DEFICIT" for st in outcome.output.get("stages") or []):
            need = chain_deficit(outcome.output, self.registry)
            rid = self._cognition_ask(m, aid, need, now)
            waiting = [r["method"] for r in need["alternative_methods_considered"]]
            if rid and waiting:
                # The mission waits on those methods, not on its strategy: the strategy did not fail, its methods were
                # withheld. Blaming it would leave the mission on NO_STRATEGY, which a later attach or grant could
                # not lift. It resumes once every named method can run, however they were attached.
                self._block(m, {"type": "capability", "request_id": rid, "action_id": aid,
                                "capability_id": waiting[0], "capabilities": waiting,
                                "why": f"{aid} waits on {len(waiting)} withheld methods its {need['chain_recipe']} "
                                       "chain needs",
                                "reconsider": "every listed method is attached (one greg grant, or greg attach each)"})
                return {"state": "BLOCKED", "blocker": m.blocker}
        cognition = post_action_deficit(outcome.output) if outcome.status == "DONE" else None
        if cognition is not None:
            # Directive 2026-10-07 section 24: no current intelligence fits the residual geometry, so the one
            # Capability Genesis loop searches for it under this mission's authority, else asks the founder once.
            # The deficit is the missing function, not the (attached) solver that reported it: only a capability
            # attached for that function or one of the candidates Genesis named for it clears the blocker.
            # A body stopped inside this search resumes it on restart (``_resume_interrupted_deficit``).
            if self._deficit(m, {"function": cognition["function"]}, now, cognition=cognition,
                             purpose=deficit_purpose(cognition)) is None:
                return {"state": "BLOCKED", "blocker": m.blocker}
        # DONE: re-observe next tick to verify the effect in the world; REFUSED/
        # UNAVAILABLE: the failure is retained and an alternative is tried next.
        return {"state": "ACTED" if outcome.status == "DONE" else "REPLANNING", "action": aid,
                "status": outcome.status}
