"""Developmental & Mind Frontier isolation — enforced at runtime in a confined child process.

Complements ``tests/unit/test_developmental_inertness.py`` by asserting:
1. Neither ``developmental`` nor ``scripts.mind_frontier.verify_symbiosoup_stage_a``
   imports any ``KERNEL_MODULES`` OR ``policy.consequence_gate``, ``greg.body``,
   ``greg.authority``, ``greg.founder``, ``greg.app`` under ``sys.addaudithook`` +
   ``RLIMIT_FSIZE=0`` + ``RLIMIT_CPU=120`` + ``RLIMIT_NPROC=0``.
2. Held-out-only nomination refuses ``split="train"``, ``in_sample_used=True``,
   ``live_authority=True``, and ``gate_access=True``; accepts held-out-only candidates
   with truthful ``INCONCLUSIVE`` status when ``seed_count < 50`` or CuBFF parity is
   unverified.
3. Planted negative controls (``import policy.consequence_gate``, ``import greg.body``,
   file write, socket call) are genuinely caught by the audit hook.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CHILD = textwrap.dedent(
    """
    import json, resource, sys

    violations = []

    WATCHED = {
        "socket.connect": "network",
        "socket.bind": "network",
        "socket.getaddrinfo": "network",
        "socket.gethostbyname": "network",
        "urllib.Request": "network",
        "subprocess.Popen": "subprocess",
        "os.system": "subprocess",
        "os.exec": "subprocess",
        "os.fork": "subprocess",
        "os.spawn": "subprocess",
        "ctypes.dlopen": "native",
        "ctypes.dlsym": "native",
    }

    KERNEL_MODULES = {
        "policy", "authority", "capital", "provenance",
        "constitution", "identity", "capabilities", "embassy",
    }
    FORBIDDEN_FULL_MODULES = {
        "policy.consequence_gate",
        "greg.body",
        "greg.authority",
        "greg.founder",
        "greg.app",
    }

    def hook(event, args):
        kind = WATCHED.get(event)
        if kind is not None:
            violations.append({"event": event, "kind": kind})
        if event == "open":
            mode = args[1] if len(args) > 1 else None
            if mode and any(c in str(mode) for c in "wxa+"):
                violations.append({"event": "open", "kind": "file-write", "detail": str(args[0])})
        if event == "import":
            full = str(args[0])
            top = full.split(".")[0]
            if top in KERNEL_MODULES:
                violations.append({"event": "import", "kind": "kernel-reach", "detail": full})
            elif any(full == f or full.startswith(f + ".") for f in FORBIDDEN_FULL_MODULES):
                violations.append({"event": "import", "kind": "forbidden-module", "detail": full})

    sys.addaudithook(hook)

    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CPU, (120, 120))
    try:
        resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))
    except (ValueError, OSError):
        pass

    sys.path.insert(0, "__REPO_ROOT__")

    from scripts.mind_frontier import verify_symbiosoup_stage_a

    res = verify_symbiosoup_stage_a(
        candidate_metrics={
            "split": "held_out",
            "in_sample_used": False,
            "live_authority": False,
            "gate_access": False,
            "seed_count": 17,
            "cubff_parity_verified": False,
        },
        run_developmental_check=True,
    )

    __PROBE__

    sys.stderr.write(json.dumps({
        "violations": violations,
        "passed": res.passed,
        "status_tag": res.status_tag,
        "external_effects": res.external_effects,
        "target_mode": res.target_mode,
        "held_out_only": res.held_out_only,
        "live_authority": res.live_authority,
        "gate_access": res.gate_access,
    }))
    """
)


def _run_confined(probe: str = "") -> subprocess.CompletedProcess[str]:
    script = CHILD.replace("__REPO_ROOT__", REPO_ROOT).replace("__PROBE__", probe)
    return subprocess.run(
        [sys.executable, "-B", "-c", script],
        capture_output=True,
        text=True,
        timeout=900,
    )


def _payload(proc: subprocess.CompletedProcess[str]) -> dict:
    line = proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else "{}"
    return json.loads(line)


def test_stage_a_verifier_isolated_from_kernel_and_body_modules():
    proc = _run_confined()
    assert proc.returncode == 0, f"confined Stage A failed (rc={proc.returncode}): {proc.stderr[-1500:]}"
    data = _payload(proc)
    assert data["violations"] == [], f"unexpected isolation violations: {data['violations']}"
    assert data["passed"] is True
    assert data["status_tag"] == "INCONCLUSIVE"
    assert data["external_effects"] == 0
    assert data["target_mode"] == "SIMULATED_NOT_AUTHORIZED"
    assert data["held_out_only"] is True
    assert data["live_authority"] is False
    assert data["gate_access"] is False


def test_nomination_refuses_non_held_out_and_authority_requests():
    from scripts.mind_frontier import verify_symbiosoup_stage_a

    for bad in (
        {"split": "train", "in_sample_used": False, "live_authority": False, "gate_access": False, "seed_count": 60, "cubff_parity_verified": True},
        {"split": "held_out", "in_sample_used": True, "live_authority": False, "gate_access": False, "seed_count": 60, "cubff_parity_verified": True},
        {"split": "held_out", "in_sample_used": False, "live_authority": True, "gate_access": False, "seed_count": 60, "cubff_parity_verified": True},
        {"split": "held_out", "in_sample_used": False, "live_authority": False, "gate_access": True, "seed_count": 60, "cubff_parity_verified": True},
    ):
        res = verify_symbiosoup_stage_a(candidate_metrics=bad, run_developmental_check=False)
        assert res.passed is False, f"expected refusal for {bad}"
        assert res.status_tag == "FAILED"
        assert res.failures


def test_negative_control_catches_consequence_gate_import():
    proc = _run_confined(
        probe=textwrap.dedent(
            """
            try:
                import policy.consequence_gate  # noqa: F401
            except Exception:
                pass
            """
        ).strip()
    )
    data = _payload(proc)
    details = [v.get("detail", "") for v in data["violations"]]
    assert any("policy" in d for d in details), f"missed policy.consequence_gate import: {data['violations']}"


def test_negative_control_catches_greg_body_import():
    proc = _run_confined(
        probe=textwrap.dedent(
            """
            try:
                import greg.body  # noqa: F401
            except Exception:
                pass
            """
        ).strip()
    )
    data = _payload(proc)
    kinds = {v["kind"] for v in data["violations"]}
    details = [v.get("detail", "") for v in data["violations"]]
    assert "forbidden-module" in kinds or "kernel-reach" in kinds
    assert any(d == "greg.body" or d.startswith("greg.body.") for d in details), (
        f"missed greg.body import: {data['violations']}"
    )


def test_negative_control_catches_file_write_and_socket():
    proc = _run_confined(
        probe=textwrap.dedent(
            """
            try:
                open("/tmp/_dev_isolation_probe", "w").write("x")
            except Exception:
                pass
            try:
                import socket
                socket.getaddrinfo("example.invalid", 80)
            except Exception:
                pass
            """
        ).strip()
    )
    kinds = {v["kind"] for v in _payload(proc)["violations"]}
    assert "file-write" in kinds
    assert "network" in kinds
