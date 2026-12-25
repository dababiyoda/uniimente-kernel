"""#33a Fuel-Metered Core WebAssembly Cognitive Capsules (``wasm_metabolism``).

Reuses ``foundry/systems/wasm.py`` security invariants without modifying it:
  * ``config.consume_fuel = True``
  * ``config.parallel_compilation = False`` (fork safety)
  * SHA-256 verification against manifest ``wasm_sha256``
  * strict declared-import & ``HOST_ALLOWED_IMPORTS`` enforcement
  * empty ``WasiConfig()`` whenever ``wasi_snapshot_preview1`` is declared

Uses ``importlib.metadata.version("wasmtime")`` (never ``wasmtime.__version__``,
which raises ``AttributeError`` in wasmtime 49.0.0). Emits WIT-shaped JSON
manifests (``interface: "greg:cognition@0.1.0"``), exact fuel accounting
(``fuel_used = before - after``), and metabolic early-HALT reward discounting:
    ``metabolic_score = p_succ - penalty_c * (fuel_used / fuel_budget)``

Cleanly abstains with ``DEPENDENCY_UNAVAILABLE`` if ``wasmtime`` is absent and
reports ``OUT_OF_FUEL`` traps cleanly with ``authority_created == False``.
"""
from __future__ import annotations

import base64
import hashlib
import math
from typing import Any

from .genomes.contract import Executable, IntelligenceGenome, answer

WIT_INTERFACE = "greg:cognition@0.1.0"
DEFAULT_FUEL_BUDGET = 50_000
FAMILY = "wasm_metabolism"
OPERATION = "wasm_fuel_capsule"
INTELLIGENCE_ID = "meta.wasm_metabolism.capsule"

LINEAGE = (
    "PART_B_33A_WASM_METABOLISM",
    "foundry/systems/wasm.py (consume_fuel=True, parallel_compilation=False, empty WASI, SHA-256 manifest)",
    "WIT-shaped greg:cognition@0.1.0 core Wasm capsule with exact metabolic fuel discounting",
)

CAPSULE_WATS = {
    "add_loop": """(module
  (func (export "add_loop") (param $n i32) (result i32)
    (local $i i32)
    (local $acc i32)
    (block $exit
      (loop $l
        (br_if $exit (i32.ge_s (local.get $i) (local.get $n)))
        (local.set $acc (i32.add (local.get $acc) (local.get $i)))
        (local.set $i (i32.add (local.get $i) (i32.const 1)))
        (br $l)))
    (local.get $acc)))""",
    "fib_iter": """(module
  (func (export "fib_iter") (param $n i32) (result i32)
    (local $i i32)
    (local $a i32)
    (local $b i32)
    (local $t i32)
    (local.set $a (i32.const 0))
    (local.set $b (i32.const 1))
    (block $exit
      (loop $l
        (br_if $exit (i32.ge_s (local.get $i) (local.get $n)))
        (local.set $t (i32.add (local.get $a) (local.get $b)))
        (local.set $a (local.get $b))
        (local.set $b (local.get $t))
        (local.set $i (i32.add (local.get $i) (i32.const 1)))
        (br $l)))
    (local.get $a)))""",
    "collatz_steps": """(module
  (func (export "collatz_steps") (param $n i32) (result i32)
    (local $steps i32)
    (block $exit
      (loop $l
        (br_if $exit (i32.le_s (local.get $n) (i32.const 1)))
        (if (i32.eqz (i32.rem_s (local.get $n) (i32.const 2)))
          (then (local.set $n (i32.div_s (local.get $n) (i32.const 2))))
          (else (local.set $n (i32.add (i32.mul (local.get $n) (i32.const 3)) (i32.const 1)))))
        (local.set $steps (i32.add (local.get $steps) (i32.const 1)))
        (br $l)))
    (local.get $steps)))""",
}


def _import_wasmtime() -> tuple[Any | None, str | None]:
    try:
        import importlib.metadata as md
        import wasmtime
    except Exception:
        return None, None
    try:
        ver = str(md.version("wasmtime"))
    except Exception:
        ver = "unknown"
    return wasmtime, ver


def _allowed_import(module_name: str, name: str) -> bool:
    from foundry.systems.wasm import HOST_ALLOWED_IMPORTS

    return (module_name, name) in HOST_ALLOWED_IMPORTS or (module_name, "*") in HOST_ALLOWED_IMPORTS


def build_capsule(
    kind: str = "add_loop",
    *,
    fuel_budget: int = DEFAULT_FUEL_BUDGET,
    penalty_c: float = 0.1,
    p_succ: float = 1.0,
) -> dict[str, Any]:
    """Compile a built-in WAT cognitive capsule and emit its WIT-shaped JSON manifest."""
    if kind not in CAPSULE_WATS:
        raise ValueError(f"unknown capsule kind: {kind!r}")
    wt, ver = _import_wasmtime()
    if wt is None:
        raise RuntimeError("DEPENDENCY_UNAVAILABLE: wasmtime")
    wat = CAPSULE_WATS[kind]
    wasm_bytes = bytes(wt.wat2wasm(wat))
    digest = hashlib.sha256(wasm_bytes).hexdigest()
    manifest = {
        "interface": WIT_INTERFACE,
        "exports": {kind: {"params": ["i32"], "result": "i32"}},
        "imports": [],
        "wasm_sha256": digest,
        "fuel_budget": int(fuel_budget),
        "penalty_c": float(penalty_c),
        "p_succ": float(p_succ),
    }
    return {
        "kind": kind,
        "wat": wat,
        "wasm_bytes": wasm_bytes,
        "wasm_b64": base64.b64encode(wasm_bytes).decode("ascii"),
        "manifest": manifest,
        "wasmtime_version": ver,
    }


def _decode_wasm(data: dict[str, Any]) -> tuple[bytes | None, str | None]:
    if "wasm_b64" in data and isinstance(data["wasm_b64"], str):
        try:
            return base64.b64decode(data["wasm_b64"], validate=True), None
        except Exception:
            return None, "invalid base64 in wasm_b64"
    if "wasm_hex" in data and isinstance(data["wasm_hex"], str):
        try:
            return bytes.fromhex(data["wasm_hex"]), None
        except Exception:
            return None, "invalid hex in wasm_hex"
    return None, "missing wasm_b64 or wasm_hex"


def _validate_manifest(manifest: Any, export_name: Any, args: Any) -> str | None:
    if not isinstance(manifest, dict):
        return "manifest must be a dict"
    if manifest.get("interface") != WIT_INTERFACE:
        return f"manifest interface must be {WIT_INTERFACE!r}"
    if not isinstance(manifest.get("wasm_sha256"), str) or len(manifest["wasm_sha256"]) != 64:
        return "manifest wasm_sha256 must be a 64-char sha256 hex string"
    exports = manifest.get("exports")
    if not isinstance(exports, dict) or export_name not in exports:
        return f"export_name {export_name!r} not declared in manifest exports"
    imports = manifest.get("imports")
    if not isinstance(imports, list):
        return "manifest imports must be a list"
    for imp in imports:
        if not isinstance(imp, dict) or not isinstance(imp.get("module"), str) or not isinstance(imp.get("name"), str):
            return "manifest import entries must be {module, name}"
    fb = manifest.get("fuel_budget")
    if type(fb) is not int or fb <= 0:
        return "fuel_budget must be a positive int"
    pc = manifest.get("penalty_c")
    if type(pc) not in (int, float) or not math.isfinite(float(pc)) or float(pc) < 0.0:
        return "penalty_c must be a non-negative finite float"
    ps = manifest.get("p_succ")
    if type(ps) not in (int, float) or not math.isfinite(float(ps)) or not (0.0 <= float(ps) <= 1.0):
        return "p_succ must be a finite float in [0.0, 1.0]"
    if not isinstance(args, list) or not all(type(a) is int for a in args):
        return "args must be a list of ints"
    exp_params = exports[export_name].get("params", [])
    if len(args) != len(exp_params):
        return f"args length {len(args)} does not match declared params {len(exp_params)}"
    return None


def _make_engine(wt: Any) -> Any:
    config = wt.Config()
    config.consume_fuel = True
    # Fork-safety invariant matching foundry/systems/wasm.py:113.
    config.parallel_compilation = False
    return wt.Engine(config)


def execute_capsule(
    wasm_bytes: bytes,
    manifest: dict[str, Any],
    export_name: str,
    args: list[int],
) -> dict[str, Any]:
    """Execute a core ``.wasm`` capsule under exact Wasmtime fuel metering."""
    wt, ver = _import_wasmtime()
    if wt is None:
        return {
            "status": "ABSTAIN",
            "reason": "DEPENDENCY_UNAVAILABLE",
            "missing": ["wasmtime"],
            "authority_created": False,
        }

    m_err = _validate_manifest(manifest, export_name, args)
    if m_err is not None:
        return {"status": "ABSTAIN", "reason": m_err, "missing": [m_err], "authority_created": False}

    actual_sha = hashlib.sha256(wasm_bytes).hexdigest()
    if actual_sha != manifest["wasm_sha256"]:
        return {
            "status": "ABSTAIN",
            "reason": "WASM_SHA256_MISMATCH",
            "missing": ["wasm bytes do not match manifest wasm_sha256"],
            "authority_created": False,
        }

    fuel_budget = int(manifest["fuel_budget"])
    penalty_c = float(manifest["penalty_c"])
    p_succ = float(manifest["p_succ"])

    try:
        engine = _make_engine(wt)
        wt.Module.validate(engine, wasm_bytes)
        module = wt.Module(engine, wasm_bytes)
    except Exception as exc:
        return {
            "status": "ABSTAIN",
            "reason": f"INVALID_WASM: {str(exc).splitlines()[0]}",
            "missing": ["valid WebAssembly module"],
            "authority_created": False,
        }

    declared = {(i["module"], i["name"]) for i in manifest["imports"]}
    for imp in module.imports:
        key = (imp.module, imp.name)
        if key not in declared:
            return {
                "status": "ABSTAIN",
                "reason": f"UNDECLARED_IMPORT: {imp.module}.{imp.name}",
                "missing": [f"declared import for {imp.module}.{imp.name}"],
                "authority_created": False,
            }
        if not _allowed_import(*key):
            return {
                "status": "ABSTAIN",
                "reason": f"DISALLOWED_IMPORT: {imp.module}.{imp.name}",
                "missing": [f"host allowlist permission for {imp.module}.{imp.name}"],
                "authority_created": False,
            }

    store = wt.Store(engine)
    store.set_fuel(fuel_budget)
    linker = wt.Linker(engine)
    if any(m == "wasi_snapshot_preview1" for m, _ in declared):
        store.set_wasi(wt.WasiConfig())  # empty: no preopens, env, args, or stdio
        linker.define_wasi()
    def _trap_result(exc: Exception, fuel_before_val: int) -> dict[str, Any]:
        msg = str(exc).splitlines()[0]
        is_oof = int(store.get_fuel()) == 0 or "fuel" in msg.lower()
        trap_tag = "OUT_OF_FUEL" if is_oof else "WASM_TRAP"
        fuel_used_val = fuel_budget if is_oof else (fuel_before_val - int(store.get_fuel()))
        return {
            "status": "UNKNOWN",
            "trapped": True,
            "trap_reason": trap_tag,
            "result": None,
            "fuel_used": int(fuel_used_val),
            "fuel_budget": int(fuel_budget),
            "metabolic_score": float(0.0 - penalty_c * (fuel_used_val / fuel_budget)),
            "p_succ": float(p_succ),
            "penalty_c": float(penalty_c),
            "wasm_sha256": actual_sha,
            "interface": WIT_INTERFACE,
            "parallel_compilation_disabled": True,
            "authority_created": False,
            "wasmtime_version": str(ver),
            "message": msg,
        }

    inst_fuel_before = int(store.get_fuel())
    try:
        instance = linker.instantiate(store, module)
    except wt.Trap as exc:
        return _trap_result(exc, inst_fuel_before)
    except (wt.WasmtimeError, TypeError) as exc:
        return {
            "status": "ABSTAIN",
            "reason": f"INVALID_WASM_INSTANTIATION: {str(exc).splitlines()[0]}",
            "missing": ["instantiable WebAssembly module"],
            "authority_created": False,
        }

    try:
        exports = instance.exports(store)
        if export_name not in exports:
            return {
                "status": "ABSTAIN",
                "reason": f"MISSING_EXPORT: {export_name}",
                "missing": [f"export {export_name!r} in WebAssembly module"],
                "authority_created": False,
            }
        fn = exports[export_name]
    except (KeyError, TypeError, wt.WasmtimeError) as exc:
        return {
            "status": "ABSTAIN",
            "reason": f"EXPORT_LOOKUP_FAILED: {str(exc).splitlines()[0]}",
            "missing": [f"export {export_name!r} in WebAssembly module"],
            "authority_created": False,
        }

    if not isinstance(fn, wt.Func):
        return {
            "status": "ABSTAIN",
            "reason": f"EXPORT_NOT_FUNCTION: {export_name}",
            "missing": [f"callable function export {export_name!r}"],
            "authority_created": False,
        }

    fuel_before = int(store.get_fuel())

    try:
        raw_val = fn(store, *args)
    except wt.Trap as exc:
        return _trap_result(exc, fuel_before)
    except (KeyError, TypeError, wt.WasmtimeError) as exc:
        return {
            "status": "ABSTAIN",
            "reason": f"EXPORT_CALL_FAILED: {str(exc).splitlines()[0]}",
            "missing": [f"matching signature for export {export_name!r}"],
            "authority_created": False,
        }

    if type(raw_val) is not int:
        return {
            "status": "ABSTAIN",
            "reason": f"INVALID_RETURN_TYPE: expected int, got {type(raw_val).__name__}",
            "missing": ["exact int return value from WebAssembly export"],
            "authority_created": False,
        }

    fuel_after = int(store.get_fuel())
    fuel_used = fuel_before - fuel_after
    metabolic_score = p_succ - penalty_c * (fuel_used / fuel_budget)
    return {
        "status": "ANSWER",
        "trapped": False,
        "trap_reason": "NONE",
        "result": raw_val,
        "fuel_used": int(fuel_used),
        "fuel_budget": int(fuel_budget),
        "metabolic_score": float(metabolic_score),
        "p_succ": float(p_succ),
        "penalty_c": float(penalty_c),
        "wasm_sha256": actual_sha,
        "interface": WIT_INTERFACE,
        "parallel_compilation_disabled": True,
        "authority_created": False,
        "wasmtime_version": str(ver),
    }


def solve_wasm_capsule(data: dict[str, Any], budget: dict[str, Any] | None = None) -> dict[str, Any]:
    """Genome solver wrapper executing a fuel-metered core ``.wasm`` capsule."""
    if not isinstance(data, dict):
        return answer(None, {"reason": "data must be a dict", "authority_created": False}, status="ABSTAIN", missing=["data must be a dict"])
    wasm_bytes, dec_err = _decode_wasm(data)
    if dec_err is not None or wasm_bytes is None:
        return answer(None, {"reason": dec_err, "authority_created": False}, status="ABSTAIN", missing=[dec_err or "wasm bytes"])
    res = execute_capsule(wasm_bytes, data.get("manifest"), data.get("export_name"), data.get("args"))
    if res["status"] == "ABSTAIN":
        return answer(
            None,
            {"reason": res["reason"], "authority_created": False},
            status="ABSTAIN",
            missing=res["missing"],
        )
    if res["status"] == "UNKNOWN":
        return answer(
            None,
            {
                "reason": res["trap_reason"],
                "trapped": True,
                "fuel_used": res["fuel_used"],
                "fuel_budget": res["fuel_budget"],
                "metabolic_score": res["metabolic_score"],
                "parallel_compilation_disabled": True,
                "authority_created": False,
                "wasmtime_version": res["wasmtime_version"],
            },
            status="UNKNOWN",
            missing=[res["trap_reason"]],
        )
    out = {
        "result": res["result"],
        "fuel_used": res["fuel_used"],
        "fuel_budget": res["fuel_budget"],
        "metabolic_score": res["metabolic_score"],
        "p_succ": res["p_succ"],
        "penalty_c": res["penalty_c"],
        "wasm_sha256": res["wasm_sha256"],
        "interface": res["interface"],
        "trapped": res["trapped"],
        "parallel_compilation_disabled": res["parallel_compilation_disabled"],
        "authority_created": res["authority_created"],
        "wasmtime_version": res["wasmtime_version"],
    }
    cert = {
        "method": "wasmtime_core_fuel_metered_capsule",
        "export_name": data["export_name"],
        "authority_created": False,
        "parallel_compilation_disabled": True,
        "wasmtime_version": res["wasmtime_version"],
    }
    return answer(out, cert)


def verify_wasm_capsule(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    """Independent verifier: re-hash, Module.validate, and fresh-Store re-execution."""
    expected_keys = {
        "result",
        "fuel_used",
        "fuel_budget",
        "metabolic_score",
        "p_succ",
        "penalty_c",
        "wasm_sha256",
        "interface",
        "trapped",
        "parallel_compilation_disabled",
        "authority_created",
        "wasmtime_version",
    }
    if not isinstance(output, dict) or set(output.keys()) != expected_keys:
        return {"output_well_formed": False}
    if not isinstance(data, dict):
        return {"input_valid": False}
    wasm_bytes, dec_err = _decode_wasm(data)
    if dec_err is not None or wasm_bytes is None:
        return {"wasm_decoded": False}
    wt, ver = _import_wasmtime()
    if wt is None:
        return {"wasmtime_available": False}
    manifest = data.get("manifest")
    export_name = data.get("export_name")
    args = data.get("args")
    if _validate_manifest(manifest, export_name, args) is not None:
        return {"manifest_valid": False}

    actual_sha = hashlib.sha256(wasm_bytes).hexdigest()
    if actual_sha != manifest["wasm_sha256"]:
        return {"sha256_match": False}

    try:
        eng = _make_engine(wt)
        wt.Module.validate(eng, wasm_bytes)
        mod = wt.Module(eng, wasm_bytes)
    except Exception:
        return {"module_valid": False}

    declared = {(i["module"], i["name"]) for i in manifest["imports"]}
    for imp in mod.imports:
        key = (imp.module, imp.name)
        if key not in declared or not _allowed_import(*key):
            return {"imports_allowed": False}

    store = wt.Store(eng)
    fb = int(manifest["fuel_budget"])
    store.set_fuel(fb)
    linker = wt.Linker(eng)
    if any(m == "wasi_snapshot_preview1" for m, _ in declared):
        store.set_wasi(wt.WasiConfig())
        linker.define_wasi()
    try:
        inst = linker.instantiate(store, mod)
    except wt.Trap:
        return {"executed_without_trap": False}
    except (wt.WasmtimeError, TypeError):
        return {"module_instantiated": False}
    try:
        exports = inst.exports(store)
        if export_name not in exports:
            return {"export_present": False}
        fn = exports[export_name]
    except (KeyError, TypeError, wt.WasmtimeError):
        return {"export_present": False}
    if not isinstance(fn, wt.Func):
        return {"export_callable": False}
    before = int(store.get_fuel())
    try:
        raw_val = fn(store, *args)
    except wt.Trap:
        return {"executed_without_trap": False}
    except (KeyError, TypeError, wt.WasmtimeError):
        return {"export_callable": False}
    if type(raw_val) is not int:
        return {"return_type_int": False}
    val = raw_val
    used = before - int(store.get_fuel())
    ps = float(manifest["p_succ"])
    pc = float(manifest["penalty_c"])
    exp_score = ps - pc * (used / fb)

    def _close(a: Any, b: float) -> bool:
        return type(a) in (int, float) and math.isfinite(float(a)) and abs(float(a) - b) <= 1e-9

    checks = {
        "result_exact": type(output["result"]) is int and output["result"] == val,
        "fuel_used_exact": type(output["fuel_used"]) is int and output["fuel_used"] == used,
        "fuel_budget_exact": type(output["fuel_budget"]) is int and output["fuel_budget"] == fb,
        "metabolic_score_exact": _close(output["metabolic_score"], exp_score),
        "p_succ_exact": _close(output["p_succ"], ps),
        "penalty_c_exact": _close(output["penalty_c"], pc),
        "wasm_sha256_exact": type(output["wasm_sha256"]) is str and output["wasm_sha256"] == actual_sha,
        "interface_exact": type(output["interface"]) is str and output["interface"] == WIT_INTERFACE,
        "trapped_false": type(output["trapped"]) is bool and output["trapped"] is False,
        "parallel_compilation_disabled": (
            type(output["parallel_compilation_disabled"]) is bool and output["parallel_compilation_disabled"] is True
        ),
        "authority_created_false": type(output["authority_created"]) is bool and output["authority_created"] is False,
        "wasmtime_version_exact": type(output["wasmtime_version"]) is str and output["wasmtime_version"] == str(ver),
    }
    if isinstance(cert, dict) and "authority_created" in cert:
        checks["no_authority_created"] = cert["authority_created"] is False
    return checks


def solve(data: dict[str, Any], budget: dict[str, Any]) -> dict[str, Any]:
    return solve_wasm_capsule(data, budget)


def verify(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    return verify_wasm_capsule(data, output, cert)


def _py_spec(kind: str, n: int) -> int:
    if kind == "add_loop":
        return sum(range(max(0, n)))
    if kind == "fib_iter":
        a, b = 0, 1
        for _ in range(max(0, n)):
            a, b = b, a + b
        return a
    steps = 0
    x = n
    while x > 1:
        x = x // 2 if x % 2 == 0 else 3 * x + 1
        steps += 1
    return steps


def instance(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    kinds = ("add_loop", "fib_iter", "collatz_steps")
    kind = kinds[int(seed) % len(kinds)]
    if kind == "add_loop":
        n = 5 + (int(seed) % 30)
    elif kind == "fib_iter":
        n = 4 + (int(seed) % 15)
    else:
        n = 3 + (int(seed) % 20)
    cap = build_capsule(kind, fuel_budget=5_000, penalty_c=0.2, p_succ=1.0)
    data = {
        "wasm_b64": cap["wasm_b64"],
        "manifest": cap["manifest"],
        "export_name": kind,
        "args": [n],
    }
    truth = {"kind": kind, "expected_result": _py_spec(kind, n)}
    return data, truth


def score(data: dict[str, Any], truth: dict[str, Any], output: Any) -> dict[str, Any]:
    if not isinstance(output, dict) or "result" not in output:
        return {"quality": -5.0, "category": "abstain"}
    if output.get("result") != truth["expected_result"]:
        return {"quality": -10.0, "category": "wrong"}
    return {"quality": float(output["metabolic_score"]), "category": "correct"}


def baseline(data: dict[str, Any]) -> dict[str, Any] | None:
    """Worst-case budget accounting (zero early-HALT fuel discount)."""
    res = solve_wasm_capsule(data, {})
    if res["status"] != "ANSWER":
        return None
    out = dict(res["output"])
    out["fuel_used"] = out["fuel_budget"]
    out["metabolic_score"] = out["p_succ"] - out["penalty_c"]
    return out


def competitor(data: dict[str, Any]) -> dict[str, Any] | None:
    """Direct Python reference evaluation charged a flat 50% fuel proxy (deployable)."""
    export_name = data.get("export_name")
    args = data.get("args") or [0]
    if export_name not in CAPSULE_WATS:
        return None
    val = _py_spec(export_name, int(args[0]))
    m = data["manifest"]
    fb = int(m["fuel_budget"])
    used = fb // 2
    ps, pc = float(m["p_succ"]), float(m["penalty_c"])
    return {
        "result": val,
        "fuel_used": used,
        "fuel_budget": fb,
        "metabolic_score": ps - pc * (used / fb),
        "p_succ": ps,
        "penalty_c": pc,
        "wasm_sha256": m["wasm_sha256"],
        "interface": WIT_INTERFACE,
        "trapped": False,
        "parallel_compilation_disabled": True,
        "authority_created": False,
        "wasmtime_version": "python_ref",
    }


def subregion(data: dict[str, Any]) -> str:
    return str(data.get("export_name", "unknown"))


EXECUTABLE = Executable(
    genome=IntelligenceGenome(
        intelligence_id=INTELLIGENCE_ID,
        version="1.0.0",
        family=FAMILY,
        layer=3,
        operation=OPERATION,
        epistemic_class="arithmetic",
        subgeometry="fuel-metered deterministic core WebAssembly capsule execution with metabolic early-HALT discount",
        source_provenance="Bytecode Alliance wasmtime core Wasm + foundry/systems/wasm.py invariants + WIT-shaped greg:cognition@0.1.0",
        buildability="BUILDABLE_NOW",
        native_representation="core .wasm bytes (base64/hex), WIT-shaped JSON manifest, integer args",
        required_inputs=("wasm_b64", "manifest", "export_name", "args"),
        output_contract={
            "result": "int",
            "fuel_used": "int",
            "fuel_budget": "int",
            "metabolic_score": "float",
            "p_succ": "float",
            "penalty_c": "float",
            "wasm_sha256": "str",
            "interface": "str",
            "trapped": "bool",
            "parallel_compilation_disabled": "bool",
            "authority_created": "bool",
            "wasmtime_version": "str",
        },
        algorithm_or_runtime="wasmtime Store(consume_fuel=True, parallel_compilation=False), empty WASI, fuel_used = before - after",
        parameters={"interface": WIT_INTERFACE, "default_fuel_budget": DEFAULT_FUEL_BUDGET},
        memory_model="isolated per-call Wasmtime Store",
        learning_rule="none (deterministic sandbox execution)",
        composition_inputs=("wasm_b64", "manifest", "export_name", "args"),
        composition_outputs=("result", "fuel_used", "metabolic_score", "wasm_sha256"),
        evidence_type="exact_calculation",
        verification_method="SHA-256 re-hash, Module.validate, import allowlist check, and fresh-Store re-execution",
        confidence_semantics="exact fuel-metered execution matching SHA-256-pinned core Wasm bytes",
        resource_profile="lazy wasmtime; bounded by fuel_budget; fork-safe single-threaded compilation",
        latency_profile="sub-millisecond per capsule call",
        known_strengths=("deterministic instruction fuel metering", "empty WASI capability sandbox", "clean OUT_OF_FUEL traps"),
        known_failure_modes=("core Wasm only (full Component Model WIT remains Backcast Gate F1)", "missing wasmtime abstains"),
        counterindications=("untrusted host imports", "non-deterministic external I/O"),
        abstention_conditions=("missing wasmtime", "SHA-256 mismatch", "invalid wasm", "disallowed import", "OutOfFuel trap"),
        benchmark_suite="add_loop, fib_iter, collatz_steps core Wasm capsules (dev seeds 0-9)",
        baseline="worst-case fuel accounting (no early-HALT discount)",
        competitor="Python reference evaluation with flat 50% fuel proxy",
        lineage=LINEAGE,
        dependency="wasmtime",
    ),
    solve=solve,
    verify=verify,
    instance=instance,
    score=score,
    baseline=baseline,
    competitor=competitor,
    subregion=subregion,
    competitor_deployable=True,
)

INTELLIGENCES = [EXECUTABLE]
