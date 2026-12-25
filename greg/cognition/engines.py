"""Hot-swappable, typed Cognitive Engine Sockets over loopback-only model clients.

LLMs are interchangeable organelles inside typed sockets; GREG's proofs, routing
competence, compiled Boolean gates, solver repertoire, and institutional memory
remain intact if every model is replaced.

Security & Honesty Invariants (4A-Plus, 1A-Anonymized):
- Wraps ``egregore.local_model.LocalModelClient`` by default (loopback-only, no
  redirects, no proxy bypass, zero silent cloud fallback, no new unallowlisted
  network calls).
- Optional caller-supplied explicit adapter (e.g. ``greg.models.OllamaRoute``)
  or metered endpoint permitted ONLY when explicitly configured AND cleared by
  the VOI + metabolic budget guard (``voi_evsi > estimated_cost_usd`` and
  ``estimated_cost_usd <= metabolic_budget_usd``).
- Live mode fails closed with ``ENGINE_UNAVAILABLE`` / ``UNRESOLVED_ABSTAIN``
  naming the exact missing ``socket_id`` and ``endpoint``. Regex/heuristic
  parsers are NEVER disguised as LLM sockets.
- Every call is strictly stateless (zero shared conversation history between
  invocations or roles).
- Whenever ``>= 2`` distinct model families are registered, ``EngineRegistry``
  automatically binds distinct families for ``formalizer_A`` vs
  ``backtranslator_B`` (and generator vs challenger pairs).
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass
import json
import math
import os
from pathlib import Path
import time
from typing import Any, Callable, Mapping
from urllib.parse import urlsplit, urlunsplit

from egregore.contracts import ContractError
from egregore.local_model import LocalModelClient, LocalModelConfig

from .contracts import CognitionError, canonical, strict_data
from .verification import normalize_model_family, strip_invisible_unicode

ROLE_SOCKETS = (
    "formalizer_A",
    "backtranslator_B",
    "semantic_sourced",
    "hypothesis_inventor",
    "orbit_translator",
)
DEFAULT_LOOPBACK_ENDPOINT = "http://127.0.0.1:11434/v1"
_OLLAMA_DICT_KEYS = frozenset({"text", "cost_usd", "served_model", "model_digest"})
_CERT_ACCEPTED_STATES = frozenset({
    "SAT", "UNSAT", "OPTIMAL", "CERTIFIED", "VERIFIED",
    "STRUCTURALLY_VERIFIED", "PROVED", "FEASIBLE", "OK",
})


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"non-finite JSON constant {token!r} is prohibited")


def _no_dup_json_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"duplicate JSON key {k!r}")
        obj[k] = v
    return obj


def _is_finite_nonneg(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
        and float(value) >= 0.0
    )


def _validate_loopback_endpoint(
    endpoint: str,
    model_name: str,
    timeout_seconds: float,
    max_tokens: int,
    *,
    allow_root_path: bool = False,
) -> None:
    if not isinstance(endpoint, str) or not endpoint.strip():
        raise CognitionError("endpoint must be a non-empty string")
    base_url = endpoint
    if allow_root_path:
        parts = urlsplit(endpoint)
        if parts.path in ("", "/"):
            base_url = urlunsplit((parts.scheme, parts.netloc, "/v1", parts.query, parts.fragment))
    LocalModelConfig(
        base_url=base_url,
        model=model_name,
        timeout_seconds=timeout_seconds,
        max_tokens=max_tokens,
    )


def _norm_family(family: str) -> str:
    return normalize_model_family(family)


def _norm_digest(tag: str) -> str:
    return strip_invisible_unicode(tag).strip().lower() if isinstance(tag, str) else ""


def _wilson_lower_bound(passes: int, attempts: int, z: float = 1.96) -> float:
    """Wilson score lower bound so a single lucky pass (1/1) cannot outrank 99/100."""
    if attempts <= 0 or passes <= 0:
        return 0.0
    p = min(1.0, passes / attempts)
    z2 = z * z
    denom = 1.0 + z2 / attempts
    center = p + z2 / (2.0 * attempts)
    margin = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * attempts)) / attempts)
    return max(0.0, (center - margin) / denom)


def socket_id_for(role: str) -> str:
    if role not in ROLE_SOCKETS:
        raise CognitionError(f"unknown cognitive engine role {role!r}; expected one of {ROLE_SOCKETS}")
    return f"socket.{role}"


class EngineUnavailableError(RuntimeError):
    """Raised when a live cognitive engine socket cannot be reached or cleared."""

    code = "ENGINE_UNAVAILABLE"

    def __init__(self, socket_id: str, endpoint: str | None, reason: str):
        self.socket_id = socket_id
        self.endpoint = endpoint
        self.reason = reason
        super().__init__(
            f"ENGINE_UNAVAILABLE: {socket_id} at {endpoint or 'unconfigured'} "
            f"cannot serve request ({reason}); abstaining as UNRESOLVED_ABSTAIN"
        )


@dataclass(frozen=True)
class EngineResponse:
    role: str
    socket_id: str
    output: Any
    engine_id: str
    model_family: str
    weights_digest_or_tag: str
    shared_dependencies: tuple[str, ...]
    origin: str
    abstention_state: str
    outcome_state: str = "ANSWERED_WITHIN_SCOPE"
    latency_ms: float = 0.0
    monetary_cost_usd: float = 0.0
    endpoint: str | None = None
    error: str | None = None
    authority_created: bool = False

    def __post_init__(self):
        if self.authority_created is not False:
            raise CognitionError("cognitive engine response cannot create authority")

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["shared_dependencies"] = list(self.shared_dependencies)
        return data


@dataclass(frozen=True)
class SocketBinding:
    """Configuration for one hot-swappable engine implementation."""

    engine_id: str
    model_family: str
    weights_digest_or_tag: str
    endpoint: str = DEFAULT_LOOPBACK_ENDPOINT
    model_name: str = "qwen3.5:4b"
    timeout_seconds: float = 30.0
    max_tokens: int = 1024
    is_metered: bool = False
    shared_dependencies: tuple[str, ...] = ()
    # Optional caller-supplied adapter (e.g. OllamaRoute or test double callable).
    # When None, CognitiveEngineSocket constructs a loopback-only LocalModelClient.
    provider: Any = None
    origin: str = "local_model"

    def __post_init__(self):
        if (
            not isinstance(self.engine_id, str) or not self.engine_id.strip()
            or not isinstance(self.model_family, str) or not _norm_family(self.model_family)
            or not isinstance(self.weights_digest_or_tag, str) or not _norm_digest(self.weights_digest_or_tag)
        ):
            raise CognitionError("non-blank engine_id, model_family, and weights_digest_or_tag are required")
        if self.origin not in ("local_model", "explicit_adapter", "test_double"):
            raise CognitionError(f"invalid engine origin: {self.origin!r}")
        if self.origin == "local_model":
            # Reuse egregore's strict loopback /v1 non-cloud validator whenever origin == "local_model",
            # even if a custom provider callable was supplied.
            _validate_loopback_endpoint(
                self.endpoint,
                self.model_name,
                self.timeout_seconds,
                self.max_tokens,
            )
        elif self.origin == "explicit_adapter" and not self.is_metered:
            # Unmetered explicit adapters must stay loopback-only; remote endpoints require
            # is_metered=True so invoke() enforces VOI + metabolic budget gates (6.2i).
            _validate_loopback_endpoint(
                self.endpoint,
                self.model_name,
                self.timeout_seconds,
                self.max_tokens,
                allow_root_path=True,
            )


def _extract_provider_text(provider: Any, system_prompt: str, user_payload: str) -> tuple[str, dict[str, str]]:
    """Invoke a fresh, zero-history call on LocalModelClient, OllamaRoute, or callable double."""
    def _clean_meta(res: Mapping[str, Any]) -> dict[str, str]:
        meta: dict[str, str] = {}
        served = res.get("served_model")
        if isinstance(served, str) and served.strip():
            meta["served_model"] = served.strip()
        dig = res.get("model_digest")
        if isinstance(dig, str) and dig.strip():
            meta["model_digest"] = dig.strip()
        return meta

    if isinstance(provider, LocalModelClient):
        return provider.complete(system_prompt, user_payload), {}
    if hasattr(provider, "complete") and callable(provider.complete):
        res = provider.complete(system_prompt, user_payload)
        if isinstance(res, dict):
            return str(res.get("text", "")), _clean_meta(res)
        return str(res), {}
    if callable(provider):
        res = provider(system_prompt, user_payload)
        if isinstance(res, dict) and "text" in res and set(res) <= _OLLAMA_DICT_KEYS:
            return str(res["text"]), _clean_meta(res)
        if isinstance(res, (dict, list)):
            return canonical(res), {}
        return str(res), {}
    raise TypeError(f"unsupported cognitive engine provider type: {type(provider).__name__}")


def _build_ollama_adapter(route: Any) -> Callable[[str, str], dict[str, Any]]:
    """Adapt an explicit caller-supplied greg.models.OllamaRoute without duplicating HTTP code."""

    def _call(system_prompt: str, user_payload: str) -> dict[str, Any]:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_payload},
        ]
        if hasattr(route, "call"):
            reply = route.call(messages)
        elif hasattr(route, "complete"):
            reply = route.complete(system_prompt, user_payload)
        else:
            raise TypeError("ollama_adapter requires an object exposing .call() or .complete()")
        if isinstance(reply, dict):
            return reply
        return {"text": str(reply)}

    return _call


class CognitiveEngineSocket:
    """Stateless typed role socket wrapping one loopback client or explicit adapter."""

    def __init__(self, role: str, binding: SocketBinding | None = None):
        self.role = role
        self.socket_id = socket_id_for(role)
        self.binding = binding

    @property
    def engine_id(self) -> str:
        return self.binding.engine_id if self.binding else "unconfigured"

    @property
    def model_family(self) -> str:
        return self.binding.model_family if self.binding else ""

    @property
    def endpoint(self) -> str | None:
        return self.binding.endpoint if self.binding else None

    def _unavailable(self, reason: str, started: float, *, endpoint: str | None = None) -> EngineResponse:
        ep = endpoint if endpoint is not None else self.endpoint
        return EngineResponse(
            role=self.role,
            socket_id=self.socket_id,
            output=None,
            engine_id=self.engine_id,
            model_family=self.model_family,
            weights_digest_or_tag=self.binding.weights_digest_or_tag if self.binding else "none",
            shared_dependencies=(f"socket_unavailable:{self.socket_id}",),
            origin="abstain",
            abstention_state="ENGINE_UNAVAILABLE",
            outcome_state="UNRESOLVED_ABSTAIN",
            latency_ms=round((time.monotonic() - started) * 1000.0, 3),
            monetary_cost_usd=0.0,
            endpoint=ep,
            error=f"ENGINE_UNAVAILABLE: {self.socket_id} ({ep or 'unconfigured'}): {reason}",
        )

    def invoke(
        self,
        system_prompt: str,
        user_payload: str | Mapping[str, Any],
        *,
        strict_json: bool = False,
        voi_evsi: float | None = None,
        estimated_cost_usd: float = 0.0,
        metabolic_budget_usd: float = 0.0,
        live: bool = True,
    ) -> EngineResponse:
        started = time.monotonic()
        if self.binding is None:
            return self._unavailable("no engine binding configured", started, endpoint="unconfigured")
        if self.binding.is_metered:
            if not _is_finite_nonneg(estimated_cost_usd):
                return self._unavailable(
                    f"VOI guard blocked invalid estimated_cost_usd={estimated_cost_usd!r}",
                    started,
                )
            if not _is_finite_nonneg(metabolic_budget_usd):
                return self._unavailable(
                    f"VOI guard blocked invalid metabolic_budget_usd={metabolic_budget_usd!r}",
                    started,
                )
            if voi_evsi is None or not _is_finite_nonneg(voi_evsi):
                return self._unavailable(
                    f"metered endpoint requires finite non-negative VOI EVSI (got {voi_evsi!r})",
                    started,
                )
            est_cost = float(estimated_cost_usd)
            budget = float(metabolic_budget_usd)
            evsi = float(voi_evsi)
            if evsi <= est_cost:
                return self._unavailable(
                    f"VOI guard blocked metered call (evsi={evsi!r} <= cost={est_cost!r})",
                    started,
                )
            if est_cost > budget:
                return self._unavailable(
                    f"metabolic budget exceeded (cost={est_cost!r} > budget={budget!r})",
                    started,
                )
            if self.binding.provider is None:
                return self._unavailable("metered endpoint has no explicit adapter configured", started)

        if not live and self.binding.provider is None:
            return self._unavailable("offline mode without test double provider", started)

        try:
            text_payload = user_payload if isinstance(user_payload, str) else canonical(dict(user_payload))
            if self.binding.provider is not None:
                provider = self.binding.provider
            else:
                cfg = LocalModelConfig(
                    base_url=self.binding.endpoint,
                    model=self.binding.model_name,
                    timeout_seconds=self.binding.timeout_seconds,
                    max_tokens=self.binding.max_tokens,
                )
                provider = LocalModelClient(cfg)
            raw_text, meta = _extract_provider_text(provider, system_prompt, text_payload)
        except (OSError, TimeoutError, ContractError, ValueError, TypeError, RuntimeError) as exc:
            return self._unavailable(f"{type(exc).__name__}: {exc}", started)

        output: Any = raw_text
        if strict_json:
            try:
                output = json.loads(
                    raw_text,
                    parse_constant=_reject_json_constant,
                    object_pairs_hook=_no_dup_json_pairs,
                )
            except (TypeError, ValueError) as exc:
                return self._unavailable(f"invalid JSON completion: {exc}", started)

        raw_meta_digest = meta.get("model_digest")
        digest_or_tag = (
            raw_meta_digest.strip()
            if isinstance(raw_meta_digest, str) and raw_meta_digest.strip()
            else self.binding.weights_digest_or_tag.strip()
        )
        norm_fam = _norm_family(self.binding.model_family)
        dep_set = set(self.binding.shared_dependencies) | {
            f"engine:{self.binding.engine_id}",
            f"model_family:{norm_fam}",
            f"weights:{digest_or_tag}",
        }
        # Only propagate actually reported served_model (never default to binding.model_name).
        raw_served = meta.get("served_model")
        if isinstance(raw_served, str) and (norm_served := _norm_family(raw_served)):
            dep_set.add(f"served_model:{norm_served}")
        deps = tuple(sorted(dep_set))
        return EngineResponse(
            role=self.role,
            socket_id=self.socket_id,
            output=output,
            engine_id=self.binding.engine_id,
            model_family=self.binding.model_family,
            weights_digest_or_tag=digest_or_tag,
            shared_dependencies=deps,
            origin=self.binding.origin,
            abstention_state="NONE",
            outcome_state="ANSWERED_WITHIN_SCOPE",
            latency_ms=round((time.monotonic() - started) * 1000.0, 3),
            monetary_cost_usd=float(estimated_cost_usd) if self.binding.is_metered else 0.0,
            endpoint=self.binding.endpoint,
            error=None,
        )

    def invoke_or_raise(self, system_prompt: str, user_payload: str | Mapping[str, Any], **kwargs) -> EngineResponse:
        resp = self.invoke(system_prompt, user_payload, **kwargs)
        if resp.abstention_state == "ENGINE_UNAVAILABLE":
            raise EngineUnavailableError(resp.socket_id, resp.endpoint, resp.error or "unreachable")
        return resp

    @classmethod
    def from_ollama_route(
        cls,
        role: str,
        route: Any,
        *,
        engine_id: str,
        model_family: str,
        weights_digest_or_tag: str = "ollama-route",
        endpoint: str | None = None,
        shared_dependencies: tuple[str, ...] = (),
    ) -> "CognitiveEngineSocket":
        if endpoint is None:
            port = getattr(route, "port", 11434)
            if isinstance(port, bool) or not isinstance(port, int) or not (1 <= port <= 65535):
                raise CognitionError(f"invalid Ollama route port: {port!r}")
            resolved_endpoint = f"http://127.0.0.1:{port}"
        else:
            resolved_endpoint = endpoint
        model_name = str(getattr(route, "model", None) or "ollama-local")
        _validate_loopback_endpoint(
            resolved_endpoint,
            model_name,
            30.0,
            1024,
            allow_root_path=True,
        )
        binding = SocketBinding(
            engine_id=engine_id,
            model_family=model_family,
            weights_digest_or_tag=weights_digest_or_tag,
            endpoint=resolved_endpoint,
            model_name=model_name,
            provider=_build_ollama_adapter(route),
            origin="explicit_adapter",
            shared_dependencies=shared_dependencies,
        )
        return cls(role, binding)


@dataclass
class _RankingStats:
    attempts: int = 0
    verified_passes: int = 0
    refutations: int = 0
    calibration_error_sum: float = 0.0
    latency_ms_sum: float = 0.0
    cost_usd_sum: float = 0.0


class SocketRankingLedger:
    """Speed-1 per-(role_socket, problem_geometry) empirical engine ranking ledger."""

    def __init__(self):
        self._stats: dict[tuple[str, str, str], _RankingStats] = {}

    def record(
        self,
        *,
        role_socket: str,
        problem_geometry: str,
        engine_id: str,
        verified_pass: bool,
        calibration_error: float = 0.0,
        latency_ms: float = 0.0,
        cost_usd: float = 0.0,
    ) -> None:
        if not isinstance(verified_pass, bool):
            raise ValueError("verified_pass must be a bool")
        for field_name, val in (
            ("calibration_error", calibration_error),
            ("latency_ms", latency_ms),
            ("cost_usd", cost_usd),
        ):
            if not _is_finite_nonneg(val):
                raise ValueError(f"{field_name} must be a finite non-negative number (got {val!r})")
        key = (role_socket, problem_geometry, engine_id)
        entry = self._stats.setdefault(key, _RankingStats())
        entry.attempts += 1
        if verified_pass:
            entry.verified_passes += 1
        else:
            entry.refutations += 1
        entry.calibration_error_sum += float(calibration_error)
        entry.latency_ms_sum += float(latency_ms)
        entry.cost_usd_sum += float(cost_usd)

    def score(self, role_socket: str, problem_geometry: str, engine_id: str) -> dict[str, Any]:
        entry = self._stats.get((role_socket, problem_geometry, engine_id))
        if entry is None or entry.attempts == 0:
            return {
                "engine_id": engine_id,
                "attempts": 0,
                "pass_rate": 0.0,
                "wilson_lower_bound": 0.0,
                "mean_calibration_error": 0.0,
                "mean_latency_ms": 0.0,
                "mean_cost_usd": 0.0,
                "composite_score": 0.0,
            }
        pass_rate = entry.verified_passes / entry.attempts
        shrunk_rate = _wilson_lower_bound(entry.verified_passes, entry.attempts)
        cal_err = entry.calibration_error_sum / entry.attempts
        lat_ms = entry.latency_ms_sum / entry.attempts
        cost = entry.cost_usd_sum / entry.attempts
        # Sample-size-aware lower-bound score: 1 lucky pass (1/1) never beats 99/100.
        composite = shrunk_rate - 0.5 * cal_err - 0.0001 * lat_ms - 0.1 * cost
        return {
            "engine_id": engine_id,
            "attempts": entry.attempts,
            "pass_rate": round(pass_rate, 6),
            "wilson_lower_bound": round(shrunk_rate, 6),
            "mean_calibration_error": round(cal_err, 6),
            "mean_latency_ms": round(lat_ms, 3),
            "mean_cost_usd": round(cost, 6),
            "composite_score": round(composite, 6),
        }

    def rank(self, role_socket: str, problem_geometry: str, engine_ids: list[str] | tuple[str, ...]) -> list[dict[str, Any]]:
        rows = [self.score(role_socket, problem_geometry, eid) for eid in engine_ids]
        rows.sort(key=lambda r: (-r["composite_score"], -r["attempts"], r["engine_id"]))
        return rows

    def select_best(
        self,
        role_socket: str,
        problem_geometry: str,
        bindings: list[SocketBinding],
    ) -> SocketBinding | None:
        if not bindings:
            return None
        ranked = self.rank(role_socket, problem_geometry, [b.engine_id for b in bindings])
        best_id = ranked[0]["engine_id"]
        return next(b for b in bindings if b.engine_id == best_id)


class EngineRegistry:
    """Registry of available engine bindings with automatic fault-diverse role pairing."""

    def __init__(self, bindings: list[SocketBinding] | None = None):
        self._bindings: dict[str, SocketBinding] = {}
        for b in bindings or []:
            self.register(b)

    def register(self, binding: SocketBinding) -> None:
        self._bindings[binding.engine_id] = binding

    @property
    def bindings(self) -> list[SocketBinding]:
        return list(self._bindings.values())

    def distinct_families(self) -> list[str]:
        return sorted({_norm_family(b.model_family) for b in self._bindings.values() if _norm_family(b.model_family)})

    def bind_role(
        self,
        role: str,
        *,
        geometry: str = "default",
        ranking_ledger: SocketRankingLedger | None = None,
        exclude_families: set[str] | None = None,
        exclude_digests: set[str] | None = None,
    ) -> CognitiveEngineSocket:
        sid = socket_id_for(role)
        pool = list(self._bindings.values())
        norm_excl_fams = {_norm_family(f) for f in (exclude_families or set()) if _norm_family(f)}
        norm_excl_digs = {_norm_digest(d) for d in (exclude_digests or set()) if _norm_digest(d)}
        if norm_excl_fams or norm_excl_digs:
            diverse = [
                b for b in pool
                if _norm_family(b.model_family) not in norm_excl_fams
                and _norm_digest(b.weights_digest_or_tag) not in norm_excl_digs
            ]
            if diverse:
                pool = diverse
            elif norm_excl_fams:
                fam_diverse = [b for b in pool if _norm_family(b.model_family) not in norm_excl_fams]
                if fam_diverse:
                    pool = fam_diverse
        if not pool:
            return CognitiveEngineSocket(role, None)
        if ranking_ledger is not None:
            chosen = ranking_ledger.select_best(sid, geometry, pool)
        else:
            chosen = sorted(pool, key=lambda b: (_norm_family(b.model_family), b.engine_id))[0]
        return CognitiveEngineSocket(role, chosen)

    def bind_pair(
        self,
        role_a: str = "formalizer_A",
        role_b: str = "backtranslator_B",
        *,
        geometry: str = "default",
        ranking_ledger: SocketRankingLedger | None = None,
    ) -> dict[str, Any]:
        """Auto-bind distinct normalized model families & weights digests when >= 2 exist."""
        sock_a = self.bind_role(role_a, geometry=geometry, ranking_ledger=ranking_ledger)
        fam_a = _norm_family(sock_a.model_family)
        dig_a = _norm_digest(sock_a.binding.weights_digest_or_tag) if sock_a.binding else ""
        sock_b = self.bind_role(
            role_b,
            geometry=geometry,
            ranking_ledger=ranking_ledger,
            exclude_families={fam_a} if fam_a else None,
            exclude_digests={dig_a} if dig_a else None,
        )
        fam_b = _norm_family(sock_b.model_family)
        dig_b = _norm_digest(sock_b.binding.weights_digest_or_tag) if sock_b.binding else ""
        fams = sorted({f for f in (fam_a, fam_b) if f})
        distinct_digests = bool(dig_a and dig_b and dig_a != dig_b)
        distinct_count = len(fams) if (len(fams) < 2 or distinct_digests) else 1
        return {
            "socket_a": sock_a,
            "socket_b": sock_b,
            "model_families": fams,
            "distinct_model_families": distinct_count,
            "correlated_model_family": distinct_count < 2,
        }

    def bind_default_sockets(
        self,
        *,
        geometry: str = "default",
        ranking_ledger: SocketRankingLedger | None = None,
    ) -> dict[str, CognitiveEngineSocket]:
        pair = self.bind_pair("formalizer_A", "backtranslator_B", geometry=geometry, ranking_ledger=ranking_ledger)
        return {
            "formalizer_A": pair["socket_a"],
            "backtranslator_B": pair["socket_b"],
            "semantic_sourced": self.bind_role("semantic_sourced", geometry=geometry, ranking_ledger=ranking_ledger),
            "hypothesis_inventor": self.bind_role("hypothesis_inventor", geometry=geometry, ranking_ledger=ranking_ledger),
            "orbit_translator": self.bind_role("orbit_translator", geometry=geometry, ranking_ledger=ranking_ledger),
        }


# -- Strictly isolated hermetic test doubles (4A-Plus Step 4) ----------------

class FormalizerATestDouble:
    """Hermetic Channel-A formalizer double sharing ZERO state with Channel-B."""

    def __init__(
        self,
        compiler_fn: Callable[[str], Mapping[str, Any]],
        *,
        engine_id: str = "testdouble.formalizer_A",
        model_family: str = "test-family-alpha",
        weights_digest_or_tag: str = "hermetic-a-v1",
    ):
        self._compiler_fn = compiler_fn
        self.engine_id = engine_id
        self.model_family = model_family
        self.weights_digest_or_tag = weights_digest_or_tag
        self.calls: list[str] = []

    def __call__(self, _system_prompt: str, user_payload: str) -> str:
        self.calls.append(user_payload)
        spec = dict(self._compiler_fn(user_payload))
        return canonical(spec)

    def as_socket(self, role: str = "formalizer_A") -> CognitiveEngineSocket:
        return CognitiveEngineSocket(
            role,
            SocketBinding(
                engine_id=self.engine_id,
                model_family=self.model_family,
                weights_digest_or_tag=self.weights_digest_or_tag,
                endpoint="hermetic://channel-a",
                provider=self,
                origin="test_double",
            ),
        )


def _render_ast_blind(ast_obj: Mapping[str, Any]) -> dict[str, Any]:
    """Deterministic AST-only renderer used by BlindBacktranslatorBTestDouble.

    Reads ONLY serialized mathematical fields (variables, constraints, objective)
    and never inspects raw text, spans, labels, or descriptions.
    """
    var_lines = []
    for v in ast_obj.get("variables", []):
        name = str(v["name"])
        unit = f" {v['unit']}" if v.get("unit") else ""
        lo = v.get("lower")
        hi = v.get("upper")
        if lo is not None and hi is not None:
            var_lines.append(f"{name} in [{lo}, {hi}]{unit}")
        elif lo is not None:
            var_lines.append(f"{name} >= {lo}{unit}")
        elif hi is not None:
            var_lines.append(f"{name} <= {hi}{unit}")
        else:
            var_lines.append(f"{name}{unit}")

    con_lines = []
    for c in ast_obj.get("constraints", []):
        if c.get("op") == "no_overlap" and isinstance(c.get("durations"), Mapping):
            unit = f" {c['unit']}" if c.get("unit") else ""
            pair_parts = [f"{var} ({dur}{unit})" for var, dur in c["durations"].items()]
            con_lines.append(f"no_overlap {', '.join(pair_parts)}")
            continue
        terms = c.get("terms", {})
        expr = " + ".join(f"{coef}*{var}" for var, coef in terms.items()) if terms else "0"
        unit = f" {c['unit']}" if c.get("unit") else ""
        con_lines.append(f"{expr} {c['op']} {c['rhs']}{unit}")

    obj = ast_obj.get("objective") or {"sense": "feasible", "terms": {}}
    sense = obj.get("sense", "feasible")
    obj_terms = obj.get("terms", {})
    if sense in ("min", "max") and obj_terms:
        expr = " + ".join(f"{coef}*{var}" for var, coef in obj_terms.items())
        obj_line = f"{'minimize' if sense == 'min' else 'maximize'} {expr}"
    else:
        obj_line = "feasible"

    return {
        "variables": var_lines,
        "constraints": con_lines,
        "objective": obj_line,
        "constraint_count": len(con_lines),
        "statement": "; ".join(var_lines + con_lines + [obj_line]),
    }


def _find_forbidden_keys(obj: Any, forbidden: frozenset[str], *, _depth: int = 0) -> set[str]:
    if _depth > 24:
        return {"<max_depth_exceeded>"}
    found: set[str] = set()
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            if isinstance(k, str) and k.lower() in forbidden:
                found.add(k)
            found.update(_find_forbidden_keys(v, forbidden, _depth=_depth + 1))
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            found.update(_find_forbidden_keys(item, forbidden, _depth=_depth + 1))
    return found


class BlindBacktranslatorBTestDouble:
    """Hermetic Channel-B back-translator double receiving ONLY serialized AST JSON.

    Refuses any payload carrying original prompt keys (at any nesting depth) and
    stores immutable deep copies in its audit log so blind isolation is
    mechanically enforced in tests.
    """

    FORBIDDEN_KEYS = frozenset({"raw_text", "original_prompt", "source_text", "user_prompt"})

    def __init__(
        self,
        *,
        renderer_fn: Callable[[dict[str, Any]], Mapping[str, Any]] | None = None,
        engine_id: str = "testdouble.backtranslator_B",
        model_family: str = "test-family-beta",
        weights_digest_or_tag: str = "hermetic-b-v1",
    ):
        self._renderer_fn = renderer_fn or _render_ast_blind
        self.engine_id = engine_id
        self.model_family = model_family
        self.weights_digest_or_tag = weights_digest_or_tag
        self._received_payloads: list[dict[str, Any]] = []

    @property
    def received_payloads(self) -> list[dict[str, Any]]:
        return deepcopy(self._received_payloads)

    def __call__(self, _system_prompt: str, ast_json: str) -> str:
        ast_obj = json.loads(
            ast_json,
            parse_constant=_reject_json_constant,
            object_pairs_hook=_no_dup_json_pairs,
        )
        if not isinstance(ast_obj, dict):
            raise ValueError("blind backtranslator requires a serialized AST JSON object")
        leaked = _find_forbidden_keys(ast_obj, self.FORBIDDEN_KEYS)
        if leaked:
            raise ValueError(f"blind isolation violated; received forbidden keys: {sorted(leaked)}")
        self._received_payloads.append(deepcopy(ast_obj))
        return canonical(dict(self._renderer_fn(deepcopy(ast_obj))))

    def as_socket(self, role: str = "backtranslator_B") -> CognitiveEngineSocket:
        return CognitiveEngineSocket(
            role,
            SocketBinding(
                engine_id=self.engine_id,
                model_family=self.model_family,
                weights_digest_or_tag=self.weights_digest_or_tag,
                endpoint="hermetic://channel-b",
                provider=self,
                origin="test_double",
            ),
        )


# -- Speed-3 Append-Only JSONL Distillation Corpus Export --------------------


def _assert_no_symlink_chain(target: Path) -> None:
    if target.is_symlink():
        raise CognitionError(f"refusing to access distillation corpus through symlink: {target}")
    for parent in target.parents:
        if parent.is_symlink():
            raise CognitionError(f"refusing to access distillation corpus through symlinked parent directory: {parent}")


def _open_parent_nofollow(parent: Path) -> int:
    """Open ``parent`` by walking every segment from ``/`` with ``O_DIRECTORY | O_NOFOLLOW``."""
    if ".." in parent.parts:
        raise CognitionError(f"refusing parent directory containing '..' traversal: {parent}")
    abs_parent = Path(os.path.abspath(parent))
    dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    cur_fd = os.open("/", dir_flags)
    try:
        for part in abs_parent.parts[1:]:
            nxt_fd = os.open(part, dir_flags, dir_fd=cur_fd)
            os.close(cur_fd)
            cur_fd = nxt_fd
    except OSError as exc:
        os.close(cur_fd)
        raise CognitionError(
            f"refusing to append distillation tuple through symlinked or invalid parent directory: {parent} ({exc})"
        ) from exc
    return cur_fd


def _validate_winning_certificate(
    verified_winning_trace: Mapping[str, Any],
    proof_certificate: Mapping[str, Any],
) -> None:
    """Strict positive allowlist and identity-bool checks for Speed-3 distillation exports."""
    if not isinstance(verified_winning_trace, Mapping) or not isinstance(proof_certificate, Mapping):
        raise CognitionError("distillation winning trace and proof certificate must be mappings")

    def _check_findings(findings_obj: Any, f_label: str) -> None:
        if findings_obj is None:
            return
        if not isinstance(findings_obj, (list, tuple)):
            raise CognitionError(f"refusing to export {f_label}: findings must be a list")
        for f in findings_obj:
            if not isinstance(f, Mapping):
                continue
            sev = str(f.get("severity", "")).strip().lower()
            kind = str(f.get("kind", "")).strip().lower()
            if sev == "critical":
                raise CognitionError(f"refusing to export {f_label}: critical finding present")
            if kind == "prompt_injection_in_source":
                raise CognitionError(f"refusing to export {f_label}: prompt_injection_in_source finding present")

    def _validate_node(obj: Mapping[str, Any], label: str, *, _depth: int = 0) -> None:
        if _depth > 8:
            raise CognitionError(f"refusing to export {label}: verifier nesting depth exceeded")
        if "authority_created" in obj and obj["authority_created"] is not None and obj["authority_created"] is not False:
            raise CognitionError(f"{label} cannot claim authority_created={obj['authority_created']!r}")
        if "execution_authority" in obj and obj["execution_authority"] is not None:
            exec_auth = obj["execution_authority"]
            if not isinstance(exec_auth, str) or exec_auth != "none":
                raise CognitionError(f"{label} cannot claim execution_authority={exec_auth!r}")
        if "verified" in obj and obj["verified"] is not None and obj["verified"] is not True:
            raise CognitionError(f"refusing to export {label} with verified={obj['verified']!r}")
        if "refuted" in obj and obj["refuted"] is not None and obj["refuted"] is not False:
            raise CognitionError(f"refusing to export {label} with refuted={obj['refuted']!r}")
        if "blocking" in obj and obj["blocking"] is not None and obj["blocking"] is not False:
            raise CognitionError(f"refusing to export {label} with blocking={obj['blocking']!r}")
        for key in ("status", "verdict"):
            if key in obj and obj[key] is not None:
                val = obj[key]
                if not isinstance(val, str) or val.strip().upper() not in _CERT_ACCEPTED_STATES:
                    raise CognitionError(f"refusing to export {label} with non-accepted {key}={val!r}")
        if "abstention_state" in obj and obj["abstention_state"] is not None:
            ab_val = obj["abstention_state"]
            if not isinstance(ab_val, str) or ab_val.strip().upper() != "NONE":
                raise CognitionError(f"refusing to export {label} with abstention_state={ab_val!r}")
        if "outcome_state" in obj and obj["outcome_state"] is not None:
            oc_val = obj["outcome_state"]
            if not isinstance(oc_val, str) or oc_val.strip().upper() != "ANSWERED_WITHIN_SCOPE":
                raise CognitionError(f"refusing to export {label} with outcome_state={oc_val!r}")
        if "disposition" in obj and obj["disposition"] is not None:
            disp = obj["disposition"]
            _allowed_disp_keys = frozenset({"kind", "next_step", "reason", "blocked", "may_recommend"})
            disp_ok = (
                (isinstance(disp, str) and disp.strip().lower() == "recommend")
                or (
                    isinstance(disp, Mapping)
                    and set(disp.keys()) <= _allowed_disp_keys
                    and disp.get("kind") == "recommend"
                    and ("blocked" not in disp or (type(disp["blocked"]) is bool and disp["blocked"] is False))
                    and ("may_recommend" not in disp or (type(disp["may_recommend"]) is bool and disp["may_recommend"] is True))
                )
            )
            if not disp_ok:
                raise CognitionError(f"refusing to export {label} with disposition={disp!r}")
        for f_key in ("findings", "verifier_findings"):
            if f_key in obj:
                _check_findings(obj.get(f_key), f"{label}.{f_key}")
        if "verifier" in obj and obj["verifier"] is not None:
            ver = obj["verifier"]
            if _depth == 0 and not isinstance(ver, Mapping):
                raise CognitionError(f"refusing to export {label} with non-mapping verifier")
            if isinstance(ver, Mapping):
                _validate_node(ver, f"{label}.verifier", _depth=_depth + 1)

    for label, obj in (("verified_winning_trace", verified_winning_trace), ("proof_certificate", proof_certificate)):
        _validate_node(obj, label)

    cert_states = [
        proof_certificate[k].strip().upper()
        for k in ("status", "verdict")
        if k in proof_certificate and proof_certificate[k] is not None
    ]
    positive = any(s in _CERT_ACCEPTED_STATES for s in cert_states) or proof_certificate.get("verified") is True
    if not positive:
        raise CognitionError("proof_certificate must carry a verified positive status/verdict before export")


def export_distillation_tuple(
    path: Path | str,
    *,
    problem_geometry: str,
    raw_input: str,
    verified_winning_trace: Mapping[str, Any],
    refuted_or_drifted_trace: Mapping[str, Any] | None,
    proof_certificate: Mapping[str, Any],
    metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Append one verified preference tuple to a local JSONL distillation dataset."""
    _validate_winning_certificate(verified_winning_trace, proof_certificate)
    record = {
        "schema": "greg-distillation-tuple/0.1",
        "problem_geometry": str(problem_geometry),
        "raw_input": str(raw_input),
        "verified_winning_trace": deepcopy(dict(verified_winning_trace)),
        "refuted_or_drifted_trace": deepcopy(dict(refuted_or_drifted_trace)) if refuted_or_drifted_trace is not None else None,
        "proof_certificate": deepcopy(dict(proof_certificate)),
        "metadata": deepcopy(dict(metadata or {})),
        "authority_created": False,
        "execution_authority": "none",
    }
    strict_data(record)
    target = Path(path)
    if target.name in ("", ".", "..") or ".." in target.parts:
        raise CognitionError(f"invalid distillation corpus target path: {target}")
    _assert_no_symlink_chain(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Re-check full ancestor chain post-mkdir and open via dir_fd O_DIRECTORY|O_NOFOLLOW walk.
    _assert_no_symlink_chain(target)
    # ensure_ascii=True escapes \u2028/\u2029/\x85 so JSONL lines can never split unexpectedly.
    line = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False) + "\n"
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
    parent_fd = _open_parent_nofollow(target.parent)
    try:
        try:
            fd = os.open(target.name, flags, 0o600, dir_fd=parent_fd)
        except OSError as exc:
            raise CognitionError(f"refusing to open distillation corpus target {target}: {exc}") from exc
    finally:
        os.close(parent_fd)
    try:
        fh = os.fdopen(fd, "a", encoding="utf-8")
    except Exception:
        os.close(fd)
        raise
    with fh:
        fh.write(line)
    return record


def load_distillation_corpus(path: Path | str) -> list[dict[str, Any]]:
    target = Path(path)
    _assert_no_symlink_chain(target)
    if not target.is_file():
        return []
    rows = []
    # Split strictly on '\n', never str.splitlines() (which splits on \u2028/\u2029/\x85).
    for raw in target.read_text(encoding="utf-8").split("\n"):
        if raw.strip():
            rows.append(
                json.loads(
                    raw,
                    parse_constant=_reject_json_constant,
                    object_pairs_hook=_no_dup_json_pairs,
                )
            )
    return rows
