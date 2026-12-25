"""Decision-aware bounded cognition (directive section 12); mandatory verification is never traded away.

Three controls share one rule: a required step is never priced away, and an optional step runs only when the
budget can hold it.

* ``optional_step`` prices one optional step when its decision value and its total cost are stated in the same
  unit, for a caller that holds such a decision model.
* ``ThinkingBudget`` is one invocation's non-replenishing wall-clock/call plan inside the existing GREG
  invocation (``cortex.reason``, ``bridge.reason_cortex``, ``seed_path``). No optional step executes there:
  advisory proposals are priced with ``optional_step`` as recommendations only. Decision value is a provisional
  range in one explicit common unit, not entropy, model confidence, authority, or a reward. The existing
  ResourceGovernor counts local model attempts; the Kernel remains responsible for grants and reservations.
* ``Controller`` is the thinking budget of one compiled decision. Every inner run on the compile path (the
  answer, the premises check, each sensitivity re-run) draws on one total budget, the requester's declared
  ``latency_budget``. Each inner run reserves its own mandatory verification, because the cortex gives the
  solver 45% of a run's limit and the verifier the rest.
  - Required steps are never value-gated. When the budget cannot hold even a minimal step, the step is
    refused with BUDGET_EXHAUSTED and the caller returns a narrower result.
  - An optional step runs only when the tail of the measured step costs (the slowest step so far, not the
    mean) fits in what remains. The requester's budget is the stated value of the decision, so nothing beyond
    it is spent on any optional step.
  - Every decision, run or stop, is kept with its reason, its remaining budget and the measured cost range.
* ``DecisionRule`` is the decision an answer feeds, when the requester declares one (``compile.decision``): a
  numeric output, a threshold and the side on which the decision is to act. It prices an optional sensitivity
  re-run by what it can still do to that decision. A re-run whose result cannot change the decision has zero
  decision value and is not started, however cheap: once one re-run has flipped the decision the finding "fragile"
  is settled, and when the answer carries no decision there is nothing a re-run could inform. Where no rule is
  declared, re-runs stay gated by the budget alone and the receipt says the decision value is undeclared.
* Peak memory is measured as a high-water mark (this process, and the largest solver or verifier process it has
  waited for) at the end of the decision. The platform does not split it per run, so per-run peak stays unmeasured.
"""
from __future__ import annotations

from contextlib import contextmanager
import contextvars
from datetime import datetime, timezone
import signal
import sys
import time

from egregore.resources import ResourceGovernor
from .contracts import MEMORY_CEILING_EXIT, CognitionError, integer, number

POLICY_VERSION = "seed-thinking-budget/0.1"
REQUIRED_COST_SCOPE = frozenset(("compute", "latency", "attention", "maintenance", "retry", "verification"))
KINDS = frozenset(("calculation", "model", "simulation", "lookup", "founder_attention"))


def _range(interval, *, high=1e12):
    if not isinstance(interval, (list, tuple)) or len(interval) != 2:
        raise CognitionError("ordered finite ranges required")
    for value in interval:
        number(value, low=0, high=high)
    if interval[0] > interval[1]:
        raise CognitionError("ordered finite ranges required")
    return interval

# Below this an inner run cannot solve (45% of its limit) and still verify; the cortex floors the solver at 10 ms.
MIN_STEP_SECONDS = 0.1

# Typed notes of worker processes that were stopped, or never started, while one compiled decision ran.
# ``cortex.reason`` and ``bridge.reason_cortex`` turn a worker that timed out, exited abnormally or could not be
# launched into an abstaining receipt, and for the last two the cause survives only as text in
# ``missing_information``. The place that launches the worker knows the cause as a fact, so it notes it here; the
# Competency Compiler collects the notes into its receipt's ``host_stop`` (compiler.run), which the mission engine
# reads instead of any message.
_HOST_STOPS: contextvars.ContextVar = contextvars.ContextVar("greg_cognition_host_stops", default=None)
HOST_STOP_CAUSES = ("timeout", "worker_exit", "launch_refused")
# The worker's CPU ceiling is the one thing that kills it by these signals on its own (RLIMIT_CPU: SIGXCPU, then
# SIGKILL at the hard limit); ``greg.mechanisms.run`` types a package runner's exit the same way.
CEILING_SIGNALS = (-signal.SIGXCPU, -signal.SIGKILL)
# ... and the memory ceiling (RLIMIT_AS) by this status: the worker turns the MemoryError into it (worker.run).
CEILING_EXITS = (*CEILING_SIGNALS, MEMORY_CEILING_EXIT)


def note_host_stop(cause: str, *, process: str, returncode: int | None = None,
                   failure_class: str | None = None) -> None:
    """Record why a worker process gave no result, with its failure class in the capability vocabulary
    (``greg.capabilities.CapabilityError``), decided here from the fact and never from a message:

    * ``timeout``: it did not finish inside its limit: ``transient``;
    * ``worker_exit``: it exited with a non-zero status: ``budget_exceeded`` when its CPU ceiling killed it
      (SIGXCPU or SIGKILL) or its memory ceiling stopped it (``MEMORY_CEILING_EXIT``), ``executor_error`` for any
      other exit (the worker died on its own);
    * ``launch_refused``: the launcher refused to start it and typed the refusal ``transient`` or
      ``budget_exceeded`` (isolation unavailable on this host, for one). A refusal it typed otherwise, or not at
      all, is a refusal of the request and is not noted.

    A worker that ran and reported its own error exits 0 and is never noted. Outside a compiled decision nobody
    collects, and the note is dropped."""
    if cause not in HOST_STOP_CAUSES:
        raise CognitionError(f"unknown host stop cause {cause!r}")
    if cause == "timeout":
        failure_class = "transient"
    elif cause == "worker_exit":
        failure_class = "budget_exceeded" if returncode in CEILING_EXITS else "executor_error"
    elif failure_class not in ("transient", "budget_exceeded"):
        return
    log = _HOST_STOPS.get()
    if log is not None:
        log.append({"failure_class": failure_class, "cause": cause, "process": process,
                    **({} if returncode is None else {"returncode": returncode})})


@contextmanager
def host_stops():
    """Collect the host stops noted while the block runs (one compiled decision); the outer collector, if any,
    is restored afterwards and does not see them."""
    log: list = []
    token = _HOST_STOPS.set(log)
    try:
        yield log
    finally:
        _HOST_STOPS.reset(token)


def optional_step(*, decision_improvement_range, total_cost_range, remaining_seconds,
                  required_verification_seconds, extra_seconds):
    for interval in (decision_improvement_range, total_cost_range):
        _range(interval)
    for value in (remaining_seconds, required_verification_seconds, extra_seconds):
        number(value, low=0)
    if remaining_seconds < required_verification_seconds:
        return {"continue": False, "reason": "BUDGET_EXHAUSTED: required verification cannot be supported", "outcome": "ABSTAIN"}
    if remaining_seconds < required_verification_seconds + extra_seconds:
        return {"continue": False, "reason": "reserve mandatory verification", "outcome": "CONDITIONAL_RESULT"}
    if decision_improvement_range[0] <= total_cost_range[1]:
        return {"continue": False, "reason": "decision improvement does not robustly justify total cost", "outcome": "STOP"}
    return {"continue": True, "reason": "lower decision value exceeds upper total cost within budget", "outcome": "SMALL_EXPERIMENT"}


def validate_request(request):
    """Validate advisory extra-cognition proposals; no resource or authority override."""
    if request is None:
        return []
    if not isinstance(request, dict) or set(request) != {"optional_steps"}:
        raise CognitionError("thinking_budget accepts only optional_steps; ceilings come from the enclosing invocation")
    steps = request["optional_steps"]
    if not isinstance(steps, list) or len(steps) > 4:
        raise CognitionError("at most four optional cognition proposals")
    allowed = {"id", "kind", "decision_improvement_range", "total_cost_range", "value_unit", "valuation_basis",
               "cost_scope", "extra_seconds", "compute_operations", "money_usd", "attention_seconds", "required_capability"}
    identities = set()
    for step in steps:
        if not isinstance(step, dict) or set(step) - allowed or not {"id", "kind", "extra_seconds", "compute_operations", "money_usd", "attention_seconds", "required_capability"} <= set(step):
            raise CognitionError("invalid optional cognition proposal fields")
        for name in ("id", "required_capability"):
            if not isinstance(step[name], str) or not 1 <= len(step[name]) <= 128:
                raise CognitionError("optional proposal requires bounded identity and capability")
        if step["id"] in identities:
            raise CognitionError("duplicate optional proposal identity")
        identities.add(step["id"])
        if not isinstance(step["kind"], str) or step["kind"] not in KINDS:
            raise CognitionError("unsupported optional cognition kind")
        for name in ("extra_seconds", "attention_seconds"):
            number(step[name], low=0, high=30)
        number(step["money_usd"], low=0)
        integer(step["compute_operations"], low=0, high=100000)
        for name in ("decision_improvement_range", "total_cost_range"):
            if step.get(name) is not None:
                _range(step[name], high=1)
        if step.get("value_unit") not in (None, "normalized_decision_loss"):
            raise CognitionError("decision improvement and total cost require the same normalized decision-loss unit")
        if step.get("valuation_basis") is not None and (not isinstance(step["valuation_basis"], str) or not 1 <= len(step["valuation_basis"]) <= 512):
            raise CognitionError("bounded valuation basis required")
        if step.get("cost_scope") is not None and (not isinstance(step["cost_scope"], list) or
                len(step["cost_scope"]) > 6 or any(name not in REQUIRED_COST_SCOPE for name in step["cost_scope"])):
            raise CognitionError("unknown optional cost scope")
    return steps


def _instant(value):
    if not isinstance(value, str):
        raise CognitionError("deadline requires an offset-aware timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise CognitionError("invalid cognition deadline") from exc
    if parsed.tzinfo is None:
        raise CognitionError("deadline requires an offset-aware timestamp")
    return parsed


class ThinkingBudget:
    """One invocation's non-replenishing wall-clock/call plan, never a scheduler.

    Ordinary numeric work retains its 45% share and semantic work its existing
    half-budget timeout. Half the total is reserved for required verification;
    classification consumes slack and can narrow, never increase, execution.
    Optional ranges are evaluated as recommendations only because no extra
    execution edge/contract or grant is supplied by an advisory proposal.
    """
    def __init__(self, geometry, *, family, started, request=None, caller_window=None, shared_deadline=None,
                 shared_compute_limit=None):
        self.started = started
        self.steps = validate_request(request)
        self.family = family
        self.total_seconds = geometry.latency_limit
        self.compute_limit = geometry.compute_limit
        if shared_compute_limit is not None:
            self.compute_limit = min(self.compute_limit, integer(shared_compute_limit, low=0, high=100000))
        self.money_limit = geometry.financial_limit
        self.attention_limit = number(geometry.attention_ceiling_seconds, low=0, high=86400)
        self.window = caller_window
        self.authority_created = False
        self.deadlines = []
        now = datetime.now(timezone.utc)
        if geometry.deadline is not None:
            self.deadlines.append(("requested_deadline", (_instant(geometry.deadline) - now).total_seconds()))
        if caller_window is not None:
            self.total_seconds = min(self.total_seconds, number(caller_window.latency_ceiling_seconds, low=0, high=30))
            self.compute_limit = min(self.compute_limit, integer(caller_window.compute_ceiling_operations, low=0, high=100000))
            self.money_limit = min(self.money_limit, number(caller_window.remaining_money_usd, low=0))
            for name in ("horizon", "grant_expires_at"):
                self.deadlines.append((name, (_instant(getattr(caller_window, name)) - now).total_seconds()))
        self.deadline = started + self.total_seconds
        for _, remaining in self.deadlines:
            self.deadline = min(self.deadline, time.monotonic() + remaining)
        if shared_deadline is not None:
            number(shared_deadline, low=0)
            self.deadline = min(self.deadline, shared_deadline)
        # The cortex route verifies inside its own worker process (adversarial verifier + schema +
        # content address); only the body's receipt check follows, so it reserves a tenth, not half.
        self.verification_reserve = max(.01, self.total_seconds * (.1 if family == "cortex" else .5))
        self.resources = ResourceGovernor(max_model_calls=1 if family == "semantic" else 0,
                                          max_estimated_cost_usd=self.money_limit)
        self.invoked = False
        self.verification_invoked = False
        self.stop_reason = "smallest sufficient computation; optional cognition has no demonstrated marginal value"

    def remaining(self):
        return max(0.0, self.deadline - time.monotonic())

    def execution_seconds(self):
        requested = self.total_seconds * (.5 if self.family == "semantic" else .85 if self.family == "cortex" else .45)
        seconds = min(requested, self.remaining() - self.verification_reserve)
        if seconds < .01 or self.compute_limit < 1:
            self.stop_reason = "BUDGET_EXHAUSTED: cannot reserve required verification and bounded execution"
            raise CognitionError(self.stop_reason)
        return seconds

    def before_execution(self):
        seconds = self.execution_seconds()
        if self.invoked:
            raise CognitionError("BUDGET_EXHAUSTED: single seed computation already attempted")
        self.invoked = True
        return seconds

    def before_model_call(self):
        if self.family != "semantic" or not self.invoked:
            raise CognitionError("model use is outside the declared seed plan")
        self.resources.consume_call(component="cognition.semantic", estimated_cost_usd=0)

    def before_verification(self):
        remaining = self.remaining()
        if remaining < .01:
            self.stop_reason = "BUDGET_EXHAUSTED: required verification cannot be supported"
            raise CognitionError(self.stop_reason)
        self.verification_invoked = True
        return min(30, remaining)

    def optional_recommendations(self, registry=None):
        recommendations = []
        # An additional experiment would itself need mandatory verification.
        # Completion of this seed's check is never a rebate for optional work.
        protected = self.verification_reserve
        for step in self.steps:
            result = {"id": step["id"], "kind": step["kind"], "execute": False, "authority_created": False,
                      "outcome": "STOP", "reason": "missing decision-value/cost estimates or valuation basis",
                      "eligibility": {"catalog_available": None, "task_eligibility": "not_established",
                                      "grant_authorization": "not_established_by_advisory_proposal",
                                      "supported_execution_edge": False},
                      "estimates": {k: step.get(k) for k in ("decision_improvement_range", "total_cost_range", "value_unit", "valuation_basis", "cost_scope")},
                      "resource_request": {k: step[k] for k in ("extra_seconds", "compute_operations", "money_usd", "attention_seconds", "required_capability")}}
            complete = (step.get("decision_improvement_range") is not None and step.get("total_cost_range") is not None and
                        step.get("value_unit") == "normalized_decision_loss" and bool(step.get("valuation_basis")) and
                        set(step.get("cost_scope") or ()) == REQUIRED_COST_SCOPE)
            if any(self.stop_reason.startswith(code + ":") for code in
                   ("POLICY_REFUSAL", "AUTHORITY_REQUIRED", "HUMAN_JUDGMENT_REQUIRED")):
                result["reason"] = "terminal refusal or legitimate human authority path; optional cognition cannot reroute it"
            elif complete:
                decision = optional_step(decision_improvement_range=step["decision_improvement_range"], total_cost_range=step["total_cost_range"],
                                         remaining_seconds=self.remaining(), required_verification_seconds=protected, extra_seconds=step["extra_seconds"])
                result.update({k: decision[k] for k in ("outcome", "reason")})
                if decision["continue"]:
                    if step["money_usd"] > self.money_limit or step["attention_seconds"] > self.attention_limit or step["compute_operations"] > self.compute_limit:
                        result.update(outcome="STOP", reason="optional resource request exceeds an enclosing ceiling")
                    else:
                        available, why = registry.usable(step["required_capability"]) if registry is not None else (False, "no registry projection")
                        result["eligibility"].update(catalog_available=available, availability_reason=why)
                        if not available:
                            result.update(outcome="STOP", reason="CAPABILITY_UNAVAILABLE: optional catalog entry is unavailable; task eligibility is separate")
                        else:
                            result["reason"] += "; recommendation only: catalog availability establishes neither task eligibility nor a grant; a typed bounded experiment and existing authority path are required"
            recommendations.append(result)
        return recommendations

    def snapshot(self, registry=None):
        optional = self.optional_recommendations(registry)
        return {"policy_version": POLICY_VERSION, "total_seconds_ceiling": self.total_seconds,
                "remaining_seconds": self.remaining(), "numeric_execution_fraction": .45,
                "required_verification_reserve_seconds": self.verification_reserve,
                "mandatory_verification_invoked": self.verification_invoked, "seed_attempted": self.invoked,
                "compute_operations_ceiling": self.compute_limit, "money_ceiling_usd": self.money_limit,
                "attention_ceiling_seconds": self.attention_limit,
                "model_calls_attempted": self.resources.used_model_calls,
                "enclosing_limit_source": "canonical_grant_projection" if self.window is not None else "inert_standalone_evaluation; no live grant",
                "authority_refs": {name: getattr(self.window, name) for name in
                                   ("grant_id", "grant_digest", "authority_ref", "mission_id", "scope_digest", "proposal_id", "witness_id", "dispatch_effect_digest")
                                   if getattr(self.window, name) is not None} if self.window else {},
                "optional_steps": optional, "optional_execution_supported": False,
                "optional_compute_remaining": "unmeasured; proposals do not reserve or invoke extra computation",
                "stop_reason": self.stop_reason, "authority_created": False}


def window_limit(caller_window=None, shared_deadline=None):
    """Seconds the caller's canonical grant window still allows one whole decision, with each bound named;
    ``None`` when the caller passed no window (a standalone evaluation).

    The bounds are the ones ``ThinkingBudget`` enforces on a single run: the window's latency ceiling, its
    horizon and grant expiry, and the dispatch's shared deadline (a ``time.monotonic()`` instant)."""
    if caller_window is None and shared_deadline is None:
        return None
    now, bounds = datetime.now(timezone.utc), {}
    if caller_window is not None:
        bounds["latency_ceiling"] = float(number(caller_window.latency_ceiling_seconds, low=0, high=30))
        for bound in ("horizon", "grant_expires_at"):
            bounds[bound] = (_instant(getattr(caller_window, bound)) - now).total_seconds()
    if shared_deadline is not None:
        bounds["shared_deadline"] = float(number(shared_deadline, low=0)) - time.monotonic()
    return {"seconds": max(0.0, min(bounds.values())), "bounds": {k: round(v, 4) for k, v in bounds.items()}}


class DecisionRule:
    """``{"output": <numeric key of the answer>, "act_if": "at_least" | "at_most", "threshold": <number>}``."""

    KEYS = {"output", "act_if", "threshold"}

    def __init__(self, output: str, act_if: str, threshold: float):
        self.output, self.act_if, self.threshold = output, act_if, threshold

    @classmethod
    def parse(cls, raw):
        if raw is None:
            return None
        if not isinstance(raw, dict) or set(raw) != cls.KEYS:
            raise CognitionError("compile.decision takes exactly output, act_if and threshold")
        output, act_if = raw["output"], raw["act_if"]
        if not isinstance(output, str) or not 1 <= len(output) <= 64:
            raise CognitionError("compile.decision.output names one top-level numeric output")
        if act_if not in ("at_least", "at_most"):
            raise CognitionError("compile.decision.act_if is at_least or at_most")
        if isinstance(raw["threshold"], bool):
            raise CognitionError("compile.decision.threshold is a finite number")
        return cls(output, act_if, float(number(raw["threshold"])))

    def describe(self) -> dict:
        return {"output": self.output, "act_if": self.act_if, "threshold": self.threshold}

    def decide(self, output):
        """ACT or HOLD for one answer, or ``None`` when the answer carries no numeric value for the decision."""
        value = output.get(self.output) if isinstance(output, dict) else None
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value in (
                float("inf"), float("-inf")):
            return None
        act = value >= self.threshold if self.act_if == "at_least" else value <= self.threshold
        return "ACT" if act else "HOLD"

    def no_value(self, baseline, flips) -> str | None:
        """Why the next optional re-run cannot change the decision, or ``None`` when it still can."""
        if baseline is None:
            return (f"VOI: the answer carries no numeric {self.output!r}, so no re-run can inform the declared "
                    "decision")
        if flips:
            return (f"VOI: the decision already flips when {flips[0]} changes by 10%; a further re-run cannot change "
                    "that finding")
        return None


def peak_memory():
    """High-water resident memory in KiB, or ``None`` where the platform offers no resource accounting."""
    try:
        import resource
    except ImportError:
        return None
    scale = 1024 if sys.platform == "darwin" else 1            # macOS reports bytes, Linux KiB
    own, kids = (resource.getrusage(who).ru_maxrss // scale for who in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN))
    return {"self_kib": int(own), "largest_child_kib": int(kids),
            "kind": "high-water mark at the end of the decision, not per run: this process, and the largest solver "
                    "or verifier process it has waited for since it started"}


class Controller:
    """One bounded thinking budget for one decision, with a ledger of every spend and every stop.

    Inside a canonical dispatch the caller's grant window bounds the whole decision, and ``inner`` carries it
    to every inner run (the window itself, one shared deadline for the decision, the shared compute limit),
    so each run's ``ThinkingBudget`` enforces the same ceilings and its receipt names the live grant."""

    RULE = ("one total budget per decision; required steps are never value-gated and stop only below the minimum "
            "step; an optional step runs only when the slowest measured step fits in the remaining budget")

    def __init__(self, total_seconds, *, declared=True, step_ceiling_seconds=30.0, clock=time.monotonic,
                 caller_window=None, shared_deadline=None, shared_compute_limit=None):
        self.total = self.requested = float(number(total_seconds, low=0))
        self.ceiling = float(number(step_ceiling_seconds, low=MIN_STEP_SECONDS))
        self.declared, self.clock = declared, clock
        # The budget covers the steps (answer, premises, sensitivity), so its clock starts at the first allotment.
        # Planning time before it would otherwise reach the first step's latency limit, which travels inside the
        # inner request and so inside the settled claim's input digest: one answer re-observed after a restart
        # would hash differently and settle twice.
        self.started = None
        self.ledger, self.costs, self.cpu = [], [], []
        self.decision_rule = None        # set by the compiler from compile.decision (DecisionRule)
        self._open = None
        # A grant window is an absolute deadline, and planning spends it as surely as the steps do, so in window
        # mode the clock starts here, read before the window's bounds so remaining() never exceeds what the grant
        # still allows. Started at the first allotment, a construction or a formed engine (which run on allot
        # alone, with no inner ThinkingBudget) could run after the grant expired, and every limit overstated it.
        opened = clock() if caller_window is not None or shared_deadline is not None else None
        self.window = window_limit(caller_window, shared_deadline)
        self.inner = {}
        if self.window is not None:
            self.started = opened
            self.total = min(self.total, self.window["seconds"])
            self.inner = {"caller_window": caller_window, "shared_deadline": time.monotonic() + self.total,
                          "shared_compute_limit": shared_compute_limit}

    @property
    def bounded(self) -> bool:
        """True when the total is a stated limit (a declared budget or the caller's window), not the default."""
        return self.declared or self.window is not None

    @property
    def never_enough(self) -> bool:
        """True when the requester's own declared budget is below the minimum step. No step can ever run on it,
        whatever the host does and however often the request is repeated."""
        return self.declared and self.requested < MIN_STEP_SECONDS

    def remaining(self, now=None) -> float:
        if self.started is None:
            return self.total
        return max(0.0, self.total - ((self.clock() if now is None else now) - self.started))

    def cost_range(self):
        """[fastest, slowest] measured step, in seconds; ``None`` before any step has been measured."""
        return [round(min(self.costs), 4), round(max(self.costs), 4)] if self.costs else None

    def allot(self, step: str, *, required: bool, no_value: str | None = None):
        """The latency limit this step may use, or ``None`` with the stop reason recorded.

        ``no_value`` is the reason an optional step cannot change the decision it serves (``DecisionRule``); such a
        step is not started whatever the budget. A required step ignores it: it is never value-gated."""
        if self._open is not None:
            raise CognitionError(f"step {self._open['step']} was allotted and never closed")
        now = self.clock()                      # read once: the first step's limit is then exactly the total
        if self.started is None:
            self.started = now
        remaining, cost = self.remaining(now), self.cost_range()
        entry = {"step": step, "required": required, "remaining_s": round(remaining, 4), "cost_range_s": cost}
        if remaining < MIN_STEP_SECONDS:
            reason = (f"BUDGET_EXHAUSTED: {remaining:.3g}s left, below the {MIN_STEP_SECONDS}s minimum step that can "
                      "still solve and verify")
        elif not required and no_value:
            reason = no_value
        elif not required and cost is not None and cost[1] > remaining:
            reason = (f"STOP: the slowest measured step ({cost[1]:.3g}s) exceeds the remaining budget "
                      f"({remaining:.3g}s); an optional step is not started without room to finish")
        else:
            limit = min(self.ceiling, remaining)
            self._open = {**entry, "decision": "RUN", "limit_s": round(limit, 4), "_at": now}
            return limit
        self.ledger.append({**entry, "decision": "STOP", "reason": reason})
        return None

    def done(self, step: str, *, cpu_seconds=None):
        """Close the allotted step: its measured wall time becomes cost evidence for the next decision."""
        if self._open is None or self._open["step"] != step:
            raise CognitionError(f"step {step} was not allotted")
        entry = self._open
        self._open = None
        spent = max(0.0, self.clock() - entry.pop("_at"))
        self.costs.append(spent)
        entry["spent_s"] = round(spent, 4)
        if isinstance(cpu_seconds, (int, float)) and not isinstance(cpu_seconds, bool):
            self.cpu.append(float(cpu_seconds))
            entry["cpu_s"] = round(float(cpu_seconds), 4)
        self.ledger.append(entry)

    def stops(self) -> list:
        return [e for e in self.ledger if e["decision"] == "STOP"]

    def summary(self) -> dict:
        costs = sorted(self.costs)
        return {"rule": self.RULE, "total_s": round(self.total, 4),
                "total_source": ("the caller's grant window" if self.window is not None
                                 and self.window["seconds"] < self.requested else
                                 "declared latency_budget" if self.declared else "default (no latency_budget declared)"),
                **({"window": self.window} if self.window is not None else {}),
                "spent_s": round(self.clock() - self.started, 4) if self.started is not None else 0.0,
                "remaining_s": round(self.remaining(), 4),
                "steps": list(self.ledger),
                "measured_step_s": {"count": len(costs), "p50": round(costs[len(costs) // 2], 4) if costs else None,
                                    "max": round(costs[-1], 4) if costs else None,
                                    "note": "wall time per inner run, solver and verifier included"},
                "cpu_s": round(sum(self.cpu), 4) if self.cpu else None,
                "stopped": [{"step": e["step"], "reason": e["reason"]} for e in self.stops()],
                "peak_memory": peak_memory(),
                "unmeasured": ["peak memory per run", "energy"]}


# -- Wave 2 VOI Metabolism (additive; required verification is never VOI-gated away) --

from dataclasses import dataclass as _dataclass  # noqa: E402
import math as _math  # noqa: E402

DEFAULT_VOI_WEIGHTS = {
    "cpu_seconds": 0.01,
    "latency_ms": 0.0001,
    "monetary_cost_usd": 1.0,
}


@_dataclass(frozen=True)
class CognitiveCost:
    """Normalized resource cost of an optional cognitive step (CPU, wall latency, spend)."""

    cpu_seconds: float = 0.0
    latency_ms: float = 0.0
    monetary_cost_usd: float = 0.0

    def __post_init__(self):
        for field_name in ("cpu_seconds", "latency_ms", "monetary_cost_usd"):
            val = getattr(self, field_name)
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not _math.isfinite(val) or val < 0.0:
                raise CognitionError(f"{field_name} must be a finite non-negative number (got {val!r})")

    def total(self, weights: dict | None = None) -> float:
        w = dict(DEFAULT_VOI_WEIGHTS)
        if weights is not None:
            if not isinstance(weights, dict):
                raise CognitionError("VOI weights must be a mapping")
            for k, v in weights.items():
                if k not in DEFAULT_VOI_WEIGHTS:
                    raise CognitionError(f"unknown VOI weight key {k!r}")
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not _math.isfinite(v) or v < 0.0:
                    raise CognitionError(f"VOI weight {k!r} must be finite and non-negative")
                w[k] = float(v)
        return (
            w["cpu_seconds"] * float(self.cpu_seconds)
            + w["latency_ms"] * float(self.latency_ms)
            + w["monetary_cost_usd"] * float(self.monetary_cost_usd)
        )


def evaluate_voi(
    evsi: float,
    cost: CognitiveCost | dict | None,
    *,
    weights: dict | None = None,
    remaining_seconds: float | None = None,
    verification_reserve_seconds: float = 0.25,
    required: bool = False,
) -> dict:
    """Evaluate EVSI > cognitive_cost while protecting mandatory verification reserve.

    A required step (especially mandatory verification) is NEVER VOI-gated away.
    """
    if isinstance(evsi, bool) or not isinstance(evsi, (int, float)) or not _math.isfinite(evsi) or evsi < 0.0:
        raise CognitionError(f"evsi must be a finite non-negative number (got {evsi!r})")
    if (isinstance(verification_reserve_seconds, bool)
            or not isinstance(verification_reserve_seconds, (int, float))
            or not _math.isfinite(verification_reserve_seconds)
            or verification_reserve_seconds < 0.0):
        raise CognitionError("verification_reserve_seconds must be a finite non-negative number")
    if remaining_seconds is not None and (
            isinstance(remaining_seconds, bool)
            or not isinstance(remaining_seconds, (int, float))
            or not _math.isfinite(remaining_seconds)):
        raise CognitionError("remaining_seconds must be a finite number or None")
    if cost is None:
        cc = CognitiveCost()
    elif isinstance(cost, CognitiveCost):
        cc = cost
    elif isinstance(cost, dict):
        cc = CognitiveCost(
            cpu_seconds=cost.get("cpu_seconds", 0.0),
            latency_ms=cost.get("latency_ms", 0.0),
            monetary_cost_usd=cost.get("monetary_cost_usd", 0.0),
        )
    else:
        raise CognitionError("cost must be a CognitiveCost, dict, or None")

    evsi_f = float(evsi)
    total_cost = cc.total(weights)
    net_voi = evsi_f - total_cost
    reserve = float(verification_reserve_seconds)
    reserve_warning = remaining_seconds is not None and float(remaining_seconds) < reserve

    if required:
        return {
            "run": True,
            "required": True,
            "net_voi": round(net_voi, 8),
            "evsi": round(evsi_f, 8),
            "total_cost": round(total_cost, 8),
            "reserve_warning": reserve_warning,
            "reason": "required step (including mandatory verification) is never VOI-gated away",
            "authority_created": False,
        }

    est_seconds = float(cc.latency_ms) / 1000.0
    if remaining_seconds is not None and (float(remaining_seconds) - est_seconds) < reserve:
        return {
            "run": False,
            "required": False,
            "net_voi": round(net_voi, 8),
            "evsi": round(evsi_f, 8),
            "total_cost": round(total_cost, 8),
            "reserve_warning": True,
            "reason": (f"STOP: optional step ({est_seconds:.4f}s) would invade "
                       f"verification_reserve_seconds ({reserve:.4f}s) with {float(remaining_seconds):.4f}s left"),
            "authority_created": False,
        }

    if evsi_f <= total_cost:
        return {
            "run": False,
            "required": False,
            "net_voi": round(net_voi, 8),
            "evsi": round(evsi_f, 8),
            "total_cost": round(total_cost, 8),
            "reserve_warning": reserve_warning,
            "reason": f"STOP: EVSI ({evsi_f:.6g}) does not exceed cognitive_cost ({total_cost:.6g})",
            "authority_created": False,
        }

    return {
        "run": True,
        "required": False,
        "net_voi": round(net_voi, 8),
        "evsi": round(evsi_f, 8),
        "total_cost": round(total_cost, 8),
        "reserve_warning": reserve_warning,
        "reason": f"RUN: EVSI ({evsi_f:.6g}) exceeds cognitive_cost ({total_cost:.6g}) and preserves verification reserve",
        "authority_created": False,
    }

