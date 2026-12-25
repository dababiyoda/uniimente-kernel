"""Bounded competency scopes: the engineering form of a "cognitive light cone".

Michael Levin's TAME framework describes agents at every scale as feedback
systems pursuing goals, each bounded by a *cognitive light cone*: the spatial and
temporal extent of the states it can measure and try to change. Larger agents are
built from competent smaller agents whose goals they set rather than
micromanage. See Levin 2022, "Technological Approach to Mind Everywhere",
Frontiers in Systems Neuroscience, doi:10.3389/fnsys.2022.768201.

GREG uses the *effect*, not the biology (INTENT-0030). A ``LightCone`` is the
exact region of the world one competency may try to change:

* space      -> which capabilities, targets and data it may touch;
* magnitude  -> the highest consequence class and spend it may reach;
* time       -> the horizon until its mandate expires.

The institution is a hierarchy of such scopes: founder mandate -> mission ->
strategy -> worker lease -> single action. The invariant that makes the whole
safe is containment: a child scope is always inside its parent. Capability can
be copied downward; authority can never be enlarged downward or upward.
A light cone is a *bound*, never a grant: acting still requires the Kernel
Consequence Gate and a grant issued inside the cone.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from fnmatch import fnmatchcase
import math

from capabilities.genome import CONSEQUENCE_CLASSES


class ScopeError(ValueError):
    """A scope is malformed or a child tried to escape its parent."""


def _rank(consequence_class: str) -> int:
    if consequence_class not in CONSEQUENCE_CLASSES:
        raise ScopeError(f"unknown consequence class {consequence_class!r}")
    return CONSEQUENCE_CLASSES.index(consequence_class)


def _instant(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ScopeError("horizon requires timezone")
    return parsed


@dataclass(frozen=True)
class LightCone:
    capabilities: frozenset[str]
    targets: tuple[str, ...]              # fnmatch patterns, e.g. "workspace:mission-7/*"
    max_consequence_class: str
    budget_usd: float
    horizon: str                          # RFC3339 expiry of this mandate
    data_classes: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self):
        _rank(self.max_consequence_class)
        if (isinstance(self.budget_usd, bool) or not isinstance(self.budget_usd, (int, float))
                or not math.isfinite(self.budget_usd) or self.budget_usd < 0):
            raise ScopeError("budget must be finite and nonnegative")     # a NaN budget would admit any spend
        if not self.targets:
            raise ScopeError("a scope must name at least one target pattern")
        if any(not isinstance(t, str) or not t or t.strip("*?") == "" for t in self.targets):
            raise ScopeError("unbounded target pattern is not a scope")
        if any(not c or c.strip("*?.") == "" for c in self.capabilities):
            raise ScopeError("unbounded capability pattern is not a scope")
        _instant(self.horizon)
        if self.max_consequence_class in ("financial", "irreversible"):
            raise ScopeError(f"{self.max_consequence_class} effects are never delegated to a scope; "
                             "each such action needs its own founder decision")

    @classmethod
    def from_dict(cls, value: dict) -> "LightCone":
        allowed = {"capabilities", "targets", "max_consequence_class", "budget_usd", "horizon", "data_classes"}
        if set(value) - allowed or not {"capabilities", "targets", "max_consequence_class",
                                        "budget_usd", "horizon"} <= set(value):
            raise ScopeError("unknown or missing scope field")
        if isinstance(value["budget_usd"], bool):
            raise ScopeError("budget must be finite and nonnegative")
        try:
            budget = float(value["budget_usd"])
        except OverflowError:   # a JSON integer beyond float range: refused like inf, not raised past every caller
            raise ScopeError("budget must be finite and nonnegative") from None
        return cls(capabilities=frozenset(value["capabilities"]), targets=tuple(value["targets"]),
                   max_consequence_class=value["max_consequence_class"],
                   budget_usd=budget, horizon=value["horizon"],
                   data_classes=frozenset(value.get("data_classes", ())))

    def to_dict(self) -> dict:
        return {"capabilities": sorted(self.capabilities), "targets": list(self.targets),
                "max_consequence_class": self.max_consequence_class, "budget_usd": self.budget_usd,
                "horizon": self.horizon, "data_classes": sorted(self.data_classes)}

    def _capability_inside(self, capability: str) -> bool:
        # Patterns let a founder pre-authorize a function ("acquired.hash.sha256.*")
        # without knowing which installed tool Capability Genesis will find.
        return any(fnmatchcase(capability, pattern) for pattern in self.capabilities)

    def _target_inside(self, target: str) -> bool:
        return any(fnmatchcase(target, pattern) for pattern in self.targets)

    def admits(self, *, capability: str, target: str, consequence_class: str,
               cost_usd: float, spent_usd: float = 0.0, at: datetime | None = None) -> list[str]:
        """Return the reasons one action falls OUTSIDE this scope (empty = inside)."""
        at = at or datetime.now(timezone.utc)
        reasons = []
        if not self._capability_inside(capability):
            reasons.append(f"capability {capability!r} outside scope")
        if not self._target_inside(target):
            reasons.append(f"target {target!r} outside scope")
        if _rank(consequence_class) > _rank(self.max_consequence_class):
            reasons.append(f"{consequence_class} exceeds scope ceiling {self.max_consequence_class}")
        valid_money = all(isinstance(v, (int, float)) and not isinstance(v, bool)
                          and math.isfinite(v) and v >= 0 for v in (cost_usd, spent_usd))
        # A free read-only observation spends and changes nothing, so a cone already spent (a provider that
        # billed past its bound, a founder-approved overrun) never blinds the mission to its own checks
        # (#178; extracted from #157). Every write or further spend still needs a fresh authorized budget.
        free_observation = consequence_class == "read_only" and cost_usd == 0
        if not valid_money or (spent_usd + cost_usd > self.budget_usd + 1e-9 and not free_observation):
            reasons.append(f"cost {cost_usd} with {spent_usd} spent exceeds budget {self.budget_usd}")
        if at >= _instant(self.horizon):
            reasons.append("scope horizon has expired")
        return reasons

    def contains(self, child: "LightCone") -> list[str]:
        """Return the reasons ``child`` is NOT inside this scope (empty = contained)."""
        reasons = []
        extra = {c for c in child.capabilities if not self._capability_inside(c)}
        if extra:
            reasons.append(f"child adds capabilities {sorted(extra)}")
        for pattern in child.targets:
            # A child pattern is contained only if it names a sub-space of a
            # parent pattern. Literal targets are checked directly; wildcard
            # children must share a parent pattern's literal prefix.
            literal = pattern.split("*", 1)[0].split("?", 1)[0].split("[", 1)[0]
            if "*" in pattern or "?" in pattern or "[" in pattern:
                inside = any(p.endswith("*") and literal.startswith(p[:-1]) for p in self.targets)
            else:
                inside = self._target_inside(pattern)
            if not inside:
                reasons.append(f"child target {pattern!r} escapes parent targets")
        if _rank(child.max_consequence_class) > _rank(self.max_consequence_class):
            reasons.append("child consequence ceiling exceeds parent")
        if child.budget_usd > self.budget_usd + 1e-9:
            reasons.append("child budget exceeds parent")
        if _instant(child.horizon) > _instant(self.horizon):
            reasons.append("child horizon outlives parent")
        if child.data_classes - self.data_classes:
            reasons.append("child reaches additional data classes")
        return reasons

    def narrow(self, **changes) -> "LightCone":
        """Derive a child scope; refuses any change that would widen it."""
        values = self.to_dict()
        values.update(changes)
        child = LightCone.from_dict(values)
        problems = self.contains(child)
        if problems:
            raise ScopeError("; ".join(problems))
        return child

    def deform(
        self,
        *,
        objective_weights: dict[str, float] | None = None,
        intake_schema: dict | None = None,
        **scope_changes,
    ) -> tuple["LightCone", dict]:
        """Top-down option-space deformation inside a strictly shrinking ``LightCone`` envelope.

        Deforms sub-cell objective weights, budget ceilings, or System 2 intake schema
        while enforcing monotonic containment via ``narrow()`` and ``authority_created=False``.
        """
        child = self.narrow(**scope_changes) if scope_changes else self
        weights: dict[str, float] = {}
        for key, value in sorted((objective_weights or {}).items()):
            if not isinstance(key, str) or not key.strip():
                raise ScopeError("objective weight key must be a non-empty string")
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ScopeError(f"objective weight for {key!r} must be finite and nonnegative")
            weights[key] = float(value)
        deformation = {
            "objective_weights": weights,
            "intake_schema": dict(intake_schema) if intake_schema is not None else None,
            "cone": child.to_dict(),
            "monotonic_containment": not self.contains(child),
            "authority_created": False,
        }
        return child, deformation


@dataclass(frozen=True)
class LightConeRadius:
    """Empirical cognitive light-cone radius for one Organ.

    ``radius = verified_planning_horizon * dependency_depth * zero_intervention_reliability``.
    Measurement only: never grants or widens authority (``authority_created=False``).
    """

    organ_id: str
    verified_planning_horizon: float
    dependency_depth: float
    zero_intervention_reliability: float
    evidence_count: int = 0
    radius: float = 0.0
    authority_created: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.organ_id, str) or not self.organ_id.strip():
            raise ScopeError("organ_id must be a non-empty string")
        for label in ("verified_planning_horizon", "dependency_depth"):
            val = getattr(self, label)
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val < 0:
                raise ScopeError(f"{label} must be finite and nonnegative")
        rel = self.zero_intervention_reliability
        if isinstance(rel, bool) or not isinstance(rel, (int, float)) or not math.isfinite(rel) or not 0.0 <= rel <= 1.0:
            raise ScopeError("zero_intervention_reliability must be finite in [0, 1]")
        if isinstance(self.evidence_count, bool) or not isinstance(self.evidence_count, int) or self.evidence_count < 0:
            raise ScopeError("evidence_count must be a nonnegative integer")
        if self.authority_created is not False:
            raise ScopeError("LightConeRadius never creates authority")
        computed = float(self.verified_planning_horizon) * float(self.dependency_depth) * float(rel)
        object.__setattr__(self, "verified_planning_horizon", float(self.verified_planning_horizon))
        object.__setattr__(self, "dependency_depth", float(self.dependency_depth))
        object.__setattr__(self, "zero_intervention_reliability", float(rel))
        object.__setattr__(self, "radius", computed)

    def to_dict(self) -> dict:
        return {
            "organ_id": self.organ_id,
            "verified_planning_horizon": self.verified_planning_horizon,
            "dependency_depth": self.dependency_depth,
            "zero_intervention_reliability": self.zero_intervention_reliability,
            "evidence_count": self.evidence_count,
            "radius": self.radius,
            "authority_created": False,
        }


def compute_light_cone_radius(
    organ_id: str,
    *,
    verified_planning_horizon: float,
    dependency_depth: float,
    zero_intervention_reliability: float,
    evidence_count: int = 0,
) -> LightConeRadius:
    """Compute empirical ``LightConeRadius = horizon * depth * zero_intervention_reliability``."""
    return LightConeRadius(
        organ_id=organ_id,
        verified_planning_horizon=verified_planning_horizon,
        dependency_depth=dependency_depth,
        zero_intervention_reliability=zero_intervention_reliability,
        evidence_count=evidence_count,
    )


def radius_from_receipts(organ_id: str, receipts: list[dict] | tuple[dict, ...]) -> LightConeRadius:
    """Compute empirical ``LightConeRadius`` strictly from verified mission/cognitive receipts."""
    if not receipts:
        return compute_light_cone_radius(
            organ_id,
            verified_planning_horizon=0.0,
            dependency_depth=0.0,
            zero_intervention_reliability=0.0,
            evidence_count=0,
        )
    horizons: list[float] = []
    depths: list[float] = []
    clean_count = 0
    for rec in receipts:
        if not isinstance(rec, dict):
            continue
        verified = bool(rec.get("verified", rec.get("abstention_state") == "NONE"))
        intervened = bool(rec.get("human_intervention", False))
        if verified and not intervened:
            clean_count += 1
        h = rec.get("planning_horizon", 0.0)
        d = rec.get("dependency_depth", 0.0)
        if verified and not isinstance(h, bool) and isinstance(h, (int, float)) and math.isfinite(h) and h >= 0:
            horizons.append(float(h))
        if verified and not isinstance(d, bool) and isinstance(d, (int, float)) and math.isfinite(d) and d >= 0:
            depths.append(float(d))
    total = len(receipts)
    return compute_light_cone_radius(
        organ_id,
        verified_planning_horizon=max(horizons, default=0.0),
        dependency_depth=max(depths, default=0.0),
        zero_intervention_reliability=clean_count / total if total else 0.0,
        evidence_count=total,
    )

