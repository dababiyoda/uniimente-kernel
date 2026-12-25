"""Genome wrapper for Scientific Organ #26: program_analysis."""
from __future__ import annotations

from typing import Any

from .contract import Executable, IntelligenceGenome, answer

LINEAGE = (
    "INTENT-20261007-POLYINTELLIGENCE-MIND-CONTINUATION",
    "Wave 2 Scientific Organ #26: mandatory L4 static AST taint-flow, sink, division, recursion & loop gate",
)

_FIXTURES = (
    # Clean pure math
    ("def norm_sq(a, b):\n    return a * a + b * b\n", True),
    # Planted aliased forbidden import + sink
    ("import os as _sysmod\ndef run(cmd):\n    return _sysmod.system(cmd)\n", False),
    # Planted unguarded division
    ("def ratio(x, y):\n    return x / y\n", False),
    # Guarded safe division
    ("def safe_ratio(x, y):\n    if y != 0:\n        return x / y\n    return 0.0\n", True),
    # Planted aliased eval-style sink bypass via string import
    ("from builtins import eval as ev\ndef calc(s):\n    return ev(s)\n", False),
    # Planted mutual recursion
    ("def ping(n):\n    return pong(n - 1)\ndef pong(n):\n    return ping(n - 1)\n", False),
    # Planted unbounded while True loop
    ("def spin(x):\n    while True:\n        x = x + 1\n    return x\n", False),
    # Planted unguarded direct recursion
    ("def bad_rec(n):\n    return bad_rec(n)\n", False),
    # Clean guarded direct recursion
    ("def fact(n):\n    if n <= 1:\n        return 1\n    return n * fact(n - 1)\n", True),
    # Planted taint flow into declared sink
    ("def pipe(user_cmd):\n    staged = user_cmd\n    return execute(staged)\n", False),
)


def _solve(data: dict[str, Any], budget: dict[str, Any]) -> dict[str, Any]:
    from greg.cognition import program_analysis as mod

    if not isinstance(data, dict):
        return answer(None, {"reason": "data must be a dict"}, status="ABSTAIN", missing=["data must be a dict"])
    res = mod.analyze_source(
        data.get("source"),
        taint_sources=tuple(data.get("taint_sources", ())),
        allowed_imports=tuple(data.get("allowed_imports", ())),
        taint_sinks=tuple(data.get("taint_sinks", ())),
        max_ast_nodes=data.get("max_ast_nodes", mod.MAX_AST_NODES_DEFAULT),
    )
    return answer(res["output"], res["certificate"], status=res["status"], missing=res["missing"])


def _verify(data: dict[str, Any], output: Any, cert: dict[str, Any]) -> dict[str, bool]:
    from greg.cognition import program_analysis as mod

    if not isinstance(data, dict) or not isinstance(output, dict) or not isinstance(cert, dict):
        return {"shape": False}
    return mod.verify_source_analysis(data, output, cert)


def _instance(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    src, safe = _FIXTURES[seed % len(_FIXTURES)]
    return {"source": src}, {"safe": safe}


def _baseline(data: dict[str, Any]) -> Any:
    # Naive substring blocklist (misses aliased imports, taint, division, recursion).
    src = str(data.get("source", ""))
    bad = any(tok in src for tok in ("subprocess", "socket"))
    return {"safe": not bad}


def _competitor(data: dict[str, Any]) -> Any:
    import ast

    src = str(data.get("source", ""))
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None
    bad_mods = {"os", "subprocess", "socket"}
    bad = any(
        (isinstance(n, ast.Import) and any(a.name.split(".")[0] in bad_mods for a in n.names))
        or (isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] in bad_mods)
        for n in ast.walk(tree)
    )
    return {"safe": not bad}


def _score(data: dict[str, Any], truth: dict[str, Any], output: Any) -> dict[str, Any]:
    if not isinstance(output, dict) or type(output.get("safe")) is not bool:
        return {"quality": -1.0, "category": "abstain"}
    ok = output["safe"] is truth["safe"]
    return {"quality": 1.0 if ok else -1.0, "category": "correct" if ok else "wrong"}


GENOME = IntelligenceGenome(
    intelligence_id="solver.verification.ast_taint_metamorphic",
    version="1.0.0",
    family="program_analysis",
    layer=3,
    operation="analyze_program_safety",
    epistemic_class="deductive",
    subgeometry="static_ast_taint_sink_division_recursion_gate",
    source_provenance="pure stdlib ast.parse static analyzer + Tarjan SCC recursion + metamorphic shrinking fuzzer",
    buildability="BUILDABLE_NOW",
    native_representation="python_source_string_json",
    required_inputs=("source",),
    output_contract={
        "safe": "bool (zero blocking AST findings)",
        "counts": "exact forbidden, taint, division_risk, recursion, unbounded_loop counts",
        "findings_digest": "sha256 binding exact sorted findings in certificate",
    },
    algorithm_or_runtime="pure stdlib ast.parse alias-aware taint fixed-point, interval division guard, SCC recursion",
    parameters={"max_source_bytes": 65536, "max_ast_nodes": 2000},
    memory_model="stateless_bounded_ast",
    learning_rule="none_static_verification",
    composition_inputs=("candidate_python_source",),
    composition_outputs=("l4_safety_gate_verdict", "findings_digest"),
    evidence_type="feasibility_witness",
    verification_method="independent second-pass AST scanner + finding line authenticity + findings_digest match",
    confidence_semantics="bounded static findings and metamorphic witnesses; not total proof of bug freedom",
    resource_profile="pure stdlib CPU < 30ms, RAM < 32MB",
    latency_profile="1-20ms",
    known_strengths=(
        "catches aliased forbidden imports and sinks without executing candidate code",
        "tracks intra-procedural taint flows, unguarded divisions, recursion cycles, and while True loops",
        "zero third-party runtime dependencies",
    ),
    known_failure_modes=(
        "inter-procedural dynamic dispatch or obfuscated runtime aliasing can evade intra-procedural static checks",
        "conservative divisor guard checks may flag mathematically nonzero complex expressions",
    ),
    counterindications=("obfuscated binary extensions", "dynamic bytecode outside Python source"),
    abstention_conditions=("SyntaxError", "source > 64 KiB", "AST nodes > max_ast_nodes"),
    benchmark_suite="unified-v1/program_analysis",
    baseline="naive substring blocklist",
    competitor="AST import-only allowlist check",
    lineage=LINEAGE,
    dependency=None,
)

INTELLIGENCES = [
    Executable(
        genome=GENOME,
        solve=_solve,
        verify=_verify,
        instance=_instance,
        score=_score,
        baseline=_baseline,
        competitor=_competitor,
        competitor_deployable=True,
    )
]
