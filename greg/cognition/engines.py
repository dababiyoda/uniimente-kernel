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

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
import time
from typing import Any, Callable, Mapping

from egregore.contracts import ContractError
from egregore.local_model import LocalModelClient, LocalModelConfig

from .contracts import CognitionError, canonical, strict_data

ROLE_SOCKETS = (
    "formalizer_A",
    "backtranslator_B",
    "semantic_sourced",
    "hypothesis_inventor",
    "orbit_translator",
)
DEFAULT_LOOPBACK_ENDPOINT = "http://127.0.0.1:11434/v1"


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
        if not self.engine_id or not self.model_family or not self.weights_digest_or_tag:
            raise CognitionError("engine_id, model_family, and weights_digest_or_tag are required")
        if self.origin not in ("local_model", "explicit_adapter", "test_double"):
            raise CognitionError(f"invalid engine origin: {self.origin!r}")
        if self.origin == "local_model" and not self.is_metered and self.provider is None:
            # Reuse egregore's strict loopback /v1 non-cloud validator up front.
            LocalModelConfig(
                base_url=self.endpoint,
                model=self.model_name,
                timeout_seconds=self.timeout_seconds,
                max_tokens=self.max_tokens,
            )


def _extract_provider_text(provider: Any, system_prompt: str, user_payload: str) -> tuple[str, dict[str, str]]:
    """Invoke a fresh, zero-history call on LocalModelClient, OllamaRoute, or callable double."""
    if isinstance(provider, LocalModelClient):
        return provider.complete(system_prompt, user_payload), {}
    if hasattr(provider, "complete") and callable(provider.complete):
        res = provider.complete(system_prompt, user_payload)
        if isinstance(res, dict):
            meta = {}
            if res.get("served_model"):
                meta["served_model"] = str(res["served_model"])
            if res.get("model_digest"):
                meta["model_digest"] = str(res["model_digest"])
            return str(res.get("text", "")), meta
        return str(res), {}
    if callable(provider):
        res = provider(system_prompt, user_payload)
        if isinstance(res, dict) and "text" in res and len(res) <= 4 and "variables" not in res:
            meta = {}
            if res.get("served_model"):
                meta["served_model"] = str(res["served_model"])
            if res.get("model_digest"):
                meta["model_digest"] = str(res["model_digest"])
            return str(res["text"]), meta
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
            if estimated_cost_usd <= 0.0 and voi_evsi is None:
                return self._unavailable(
                    "metered endpoint requires explicit VOI EVSI and metabolic budget approval",
                    started,
                )
            if voi_evsi is None or voi_evsi <= estimated_cost_usd:
                return self._unavailable(
                    f"VOI guard blocked metered call (evsi={voi_evsi!r}, cost={estimated_cost_usd})",
                    started,
                )
            if estimated_cost_usd > metabolic_budget_usd:
                return self._unavailable(
                    f"metabolic budget exceeded (cost={estimated_cost_usd} > budget={metabolic_budget_usd})",
                    started,
                )
            if self.binding.provider is None:
                return self._unavailable("metered endpoint has no explicit adapter configured", started)

        text_payload = user_payload if isinstance(user_payload, str) else canonical(dict(user_payload))

        if not live and self.binding.provider is None:
            return self._unavailable("offline mode without test double provider", started)

        try:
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
                output = json.loads(raw_text)
            except (TypeError, ValueError) as exc:
                return self._unavailable(f"invalid JSON completion: {exc}", started)

        digest_or_tag = meta.get("model_digest") or self.binding.weights_digest_or_tag
        deps = tuple(sorted(set(self.binding.shared_dependencies) | {
            f"engine:{self.binding.engine_id}",
            f"model_family:{self.binding.model_family}",
            f"weights:{digest_or_tag}",
        }))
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
        endpoint: str = "http://127.0.0.1:11434",
        shared_dependencies: tuple[str, ...] = (),
    ) -> "CognitiveEngineSocket":
        binding = SocketBinding(
            engine_id=engine_id,
            model_family=model_family,
            weights_digest_or_tag=weights_digest_or_tag,
            endpoint=endpoint,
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
        key = (role_socket, problem_geometry, engine_id)
        entry = self._stats.setdefault(key, _RankingStats())
        entry.attempts += 1
        if verified_pass:
            entry.verified_passes += 1
        else:
            entry.refutations += 1
        entry.calibration_error_sum += max(0.0, float(calibration_error))
        entry.latency_ms_sum += max(0.0, float(latency_ms))
        entry.cost_usd_sum += max(0.0, float(cost_usd))

    def score(self, role_socket: str, problem_geometry: str, engine_id: str) -> dict[str, Any]:
        entry = self._stats.get((role_socket, problem_geometry, engine_id))
        if entry is None or entry.attempts == 0:
            return {
                "engine_id": engine_id,
                "attempts": 0,
                "pass_rate": 0.0,
                "mean_calibration_error": 0.0,
                "mean_latency_ms": 0.0,
                "mean_cost_usd": 0.0,
                "composite_score": 0.0,
            }
        pass_rate = entry.verified_passes / entry.attempts
        cal_err = entry.calibration_error_sum / entry.attempts
        lat_ms = entry.latency_ms_sum / entry.attempts
        cost = entry.cost_usd_sum / entry.attempts
        # Higher is better: verified accuracy minus calibration error, latency & cost penalties.
        composite = pass_rate - 0.5 * cal_err - 0.0001 * lat_ms - 0.1 * cost
        return {
            "engine_id": engine_id,
            "attempts": entry.attempts,
            "pass_rate": round(pass_rate, 6),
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
        return sorted({b.model_family for b in self._bindings.values()})

    def bind_role(
        self,
        role: str,
        *,
        geometry: str = "default",
        ranking_ledger: SocketRankingLedger | None = None,
        exclude_families: set[str] | None = None,
    ) -> CognitiveEngineSocket:
        sid = socket_id_for(role)
        pool = list(self._bindings.values())
        if exclude_families:
            diverse = [b for b in pool if b.model_family not in exclude_families]
            if diverse:
                pool = diverse
        if not pool:
            return CognitiveEngineSocket(role, None)
        if ranking_ledger is not None:
            chosen = ranking_ledger.select_best(sid, geometry, pool)
        else:
            chosen = sorted(pool, key=lambda b: (b.model_family, b.engine_id))[0]
        return CognitiveEngineSocket(role, chosen)

    def bind_pair(
        self,
        role_a: str = "formalizer_A",
        role_b: str = "backtranslator_B",
        *,
        geometry: str = "default",
        ranking_ledger: SocketRankingLedger | None = None,
    ) -> dict[str, Any]:
        """Auto-bind distinct model families for role_a vs role_b whenever >= 2 families exist."""
        sock_a = self.bind_role(role_a, geometry=geometry, ranking_ledger=ranking_ledger)
        exclude = {sock_a.model_family} if sock_a.model_family else None
        sock_b = self.bind_role(
            role_b,
            geometry=geometry,
            ranking_ledger=ranking_ledger,
            exclude_families=exclude,
        )
        fams = sorted({f for f in (sock_a.model_family, sock_b.model_family) if f})
        return {
            "socket_a": sock_a,
            "socket_b": sock_b,
            "model_families": fams,
            "distinct_model_families": len(fams),
            "correlated_model_family": len(fams) < 2,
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


class BlindBacktranslatorBTestDouble:
    """Hermetic Channel-B back-translator double receiving ONLY serialized AST JSON.

    Refuses any payload carrying original prompt keys so blind isolation is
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
        self.received_payloads: list[dict[str, Any]] = []

    def __call__(self, _system_prompt: str, ast_json: str) -> str:
        ast_obj = json.loads(ast_json)
        if not isinstance(ast_obj, dict):
            raise ValueError("blind backtranslator requires a serialized AST JSON object")
        leaked = self.FORBIDDEN_KEYS & set(ast_obj)
        if leaked:
            raise ValueError(f"blind isolation violated; received forbidden keys: {sorted(leaked)}")
        self.received_payloads.append(ast_obj)
        return canonical(dict(self._renderer_fn(ast_obj)))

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
    record = {
        "schema": "greg-distillation-tuple/0.1",
        "problem_geometry": str(problem_geometry),
        "raw_input": str(raw_input),
        "verified_winning_trace": dict(verified_winning_trace),
        "refuted_or_drifted_trace": dict(refuted_or_drifted_trace) if refuted_or_drifted_trace is not None else None,
        "proof_certificate": dict(proof_certificate),
        "metadata": dict(metadata or {}),
        "authority_created": False,
        "execution_authority": "none",
    }
    strict_data(record)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    line = canonical(record) + "\n"
    with target.open("a", encoding="utf-8") as fh:
        fh.write(line)
    return record


def load_distillation_corpus(path: Path | str) -> list[dict[str, Any]]:
    target = Path(path)
    if not target.is_file():
        return []
    rows = []
    for raw in target.read_text(encoding="utf-8").splitlines():
        if raw.strip():
            rows.append(json.loads(raw))
    return rows
