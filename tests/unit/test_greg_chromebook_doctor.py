"""The hardware probe makes no enrollment claim and reports service absence honestly."""
from types import SimpleNamespace

import pytest

from greg import doctor


def test_chromebook_doctor_ready_only_when_linux_user_service_is_available(monkeypatch):
    monkeypatch.setattr(doctor.platform, "system", lambda: "Linux")
    monkeypatch.setattr(doctor.shutil, "which", lambda binary: "/usr/bin/" + binary)
    calls = []
    def service(cmd, **kw):
        calls.append(cmd)
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(doctor.subprocess, "run", service)
    ready = doctor.chromebook()
    service_probe = ["systemctl", "--user", "show-environment"]
    # the only other commands are the isolation probes: /usr/bin/true in a bubblewrap namespace, and a throwaway
    # child that installs the Kernel seccomp filter and exits (the #26 confined-egress probe)
    import sys
    from greg.capabilities import KERNEL_ROOT

    def seccomp_probe(c):
        return (c[:3] == [sys.executable, "-I", "-c"] and "install_filter()" in c[3]
                and c[4] == str(KERNEL_ROOT / "tools") and len(c) == 5)
    assert ready["ready_for_linux_service"] and calls[0] == service_probe
    assert all(c == service_probe or (c[0].endswith("bwrap") and c[-1] == "/usr/bin/true") or seccomp_probe(c)
               for c in calls)
    assert any(seccomp_probe(c) for c in calls) and ready["confined_egress"]["available"] is True
    assert "VM restart at login" in ready["not_verified"] and "founder identity" in ready["not_verified"]
    assert "ChromeOS host identity and ownership" in ready["not_verified"]
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=1))
    blocked = doctor.chromebook()
    assert not blocked["ready_for_linux_service"] and blocked["missing"] == ["user_service_available"]


def test_chromebook_doctor_does_not_probe_service_outside_linux(monkeypatch):
    monkeypatch.setattr(doctor.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(doctor.shutil, "which", lambda binary: "/usr/bin/" + binary)
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **kw: 1 / 0)
    assert not doctor.chromebook()["ready_for_linux_service"]


def test_engines_are_reported_with_version_and_license_but_never_made_prerequisites(monkeypatch):
    monkeypatch.setattr(doctor.platform, "system", lambda: "Linux")
    monkeypatch.setattr(doctor.shutil, "which", lambda binary: "/usr/bin/" + binary)
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0))
    from greg import mechanisms
    monkeypatch.setattr(mechanisms, "installed", lambda name: None)
    report = doctor.chromebook()
    assert report["ready_for_linux_service"] and report["missing"] == []          # N1 is not blocked by engines
    assert report["engines"]["present"] == 0 and report["engines"]["total"] == 5
    assert set(report["engines"]["missing"]) == {"z3-solver", "ortools", "scipy", "networkx", "sympy"}
    assert "never installs" in report["engines"]["note"]
    installed = SimpleNamespace(version="9.9", metadata={"License-Expression": "MIT"})
    monkeypatch.setattr(mechanisms, "installed", lambda name: installed)
    row = doctor.chromebook()["engines"]["engines"][0]
    assert row == {"distribution": "z3-solver", "installed": True, "version": "9.9", "license": "MIT",
                   "serves": doctor.ENGINE_USES["z3-solver"]}


def test_worker_isolation_is_reported_never_a_prerequisite(monkeypatch):
    from greg import worker_isolation as isolation
    monkeypatch.setattr(doctor.platform, "system", lambda: "Linux")
    monkeypatch.setattr(doctor.shutil, "which", lambda binary: "/usr/bin/" + binary)
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0))

    def unavailable(**_):
        raise isolation.WorkerIsolationError("worker OS filesystem isolation unavailable: bubblewrap is unavailable")
    monkeypatch.setattr(isolation, "_backend", unavailable)
    report = doctor.chromebook()
    assert report["ready_for_linux_service"]                               # the body does not need workers
    assert report["worker_isolation"]["workers_can_run_confined"] is False
    assert "bubblewrap" in report["worker_isolation"]["fix"]
    monkeypatch.setattr(isolation, "_backend", lambda **_: ("bubblewrap", None, "/usr/bin/bwrap", []))
    assert doctor.chromebook()["worker_isolation"] == {"workers_can_run_confined": True, "mechanism": "bubblewrap"}


def test_confined_egress_is_reported_unavailable_with_its_fix_when_a_probe_fails(monkeypatch):
    monkeypatch.setattr(doctor.platform, "system", lambda: "Linux")
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=1, stderr="no libseccomp"))
    from greg import worker_isolation

    def no_namespaces(**kw):
        raise worker_isolation.WorkerIsolationError("bubblewrap not installed")
    monkeypatch.setattr(worker_isolation, "_backend", no_namespaces)
    report = doctor.confined_egress()
    assert report["available"] is False and "kernel filter" in report["why"] and "network namespaces" in report["why"]
    assert "bubblewrap" in report["fix"] and "libseccomp" in report["fix"]
    monkeypatch.setattr(doctor.platform, "system", lambda: "Darwin")
    assert doctor.confined_egress()["available"] is False


def test_runbook_step_0_doctor_runs_on_a_stdlib_only_python():
    """CHROMEBOOK_FIRST_MISSION.md step 0 runs ``python3 -m greg doctor --chromebook`` with the system python3, before
    install.sh has installed any dependency. -S drops site-packages, so only the standard library is importable."""
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path
    repo = Path(__file__).resolve().parents[2]
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    stdlib_only = [sys.executable, "-S", "-B", "-m", "greg"]
    control = subprocess.run(stdlib_only + ["status"], cwd=repo, env=env, capture_output=True, text=True, timeout=60)
    assert control.returncode != 0 and "ModuleNotFoundError" in control.stderr   # the deps really are unimportable
    for argv in (["doctor", "--chromebook"], ["--home", "/nonexistent-greg-home", "doctor", "--chromebook"]):
        run = subprocess.run(stdlib_only + argv, cwd=repo, env=env, capture_output=True, text=True, timeout=120)
        assert run.returncode in (0, 2), run.stderr
        assert "Traceback" not in run.stderr
        report = json.loads(run.stdout)
        assert report["ready_for_linux_service"] is (run.returncode == 0) and "missing" in report


@pytest.mark.parametrize("status, why", [
    ({"available": False, "abi": None, "errno": 38}, "does not offer Landlock"),
    ({"available": False, "abi": 2, "errno": None}, "older than 3"),
    ({"available": False, "abi": None, "reason": "not Linux"}, "not Linux")])
def test_a_machine_where_code_missions_cannot_close_is_told_before_installing(monkeypatch, status, why):
    """The appraiser accepts a worker's code only where Landlock confines the frozen tests' re-run; the founder has to
    know that before the first mission, not after it is stuck."""
    from greg import isolation
    monkeypatch.setattr(isolation, "available", lambda: status)
    report = doctor.chromebook()["acceptance_isolation"]
    assert report["code_missions_can_close"] is False and why in report["why"]
    assert "other missions are unaffected" in report["effect"]
    monkeypatch.setattr(isolation, "available", lambda: {"available": True, "abi": 6, "errno": None})
    assert doctor.chromebook()["acceptance_isolation"] == {"code_missions_can_close": True, "mechanism": "Landlock ABI 6"}


def test_optional_substrates_reported_without_blocking_readiness(monkeypatch):
    monkeypatch.setattr(doctor.platform, "system", lambda: "Linux")
    monkeypatch.setattr(doctor.shutil, "which", lambda binary: "/usr/bin/" + binary)
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0))
    from greg import mechanisms
    monkeypatch.setattr(mechanisms, "installed", lambda name: None)
    report = doctor.chromebook()
    assert report["ready_for_linux_service"] and report["missing"] == []
    assert report["engines"]["total"] == 5
    subs = report["optional_substrates"]
    assert subs["present"] == 0 and subs["total"] == 2
    assert set(subs["missing"]) == {"wasmtime", "brotli"}
    by_name = {row["distribution"]: row for row in subs["substrates"]}
    assert by_name["wasmtime"]["missing_abstention"] == "DEPENDENCY_UNAVAILABLE"
    assert by_name["brotli"]["missing_abstention"] == "lz77_huffman_fallback"
    assert by_name["wasmtime"]["installed"] is False and by_name["wasmtime"]["version"] is None

    fake = {
        "wasmtime": SimpleNamespace(version="49.0.0", metadata={"License-Expression": "Apache-2.0 WITH LLVM-exception"}),
        "brotli": SimpleNamespace(version="1.2.1", metadata={"License-Expression": "MIT"}),
    }
    monkeypatch.setattr(mechanisms, "installed", lambda name: fake.get(name))
    subs_present = doctor.optional_substrates()
    assert subs_present["present"] == 2 and subs_present["missing"] == []
    present_by_name = {row["distribution"]: row for row in subs_present["substrates"]}
    assert present_by_name["wasmtime"]["version"] == "49.0.0"
    assert present_by_name["wasmtime"]["license"] == "Apache-2.0 WITH LLVM-exception"
    assert present_by_name["brotli"]["version"] == "1.2.1"
    assert present_by_name["brotli"]["license"] == "MIT"


def test_cognitive_engine_sockets_fail_closed_loopback_only_no_network(monkeypatch):
    import sys
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("no subprocess")))
    before_engines = "greg.cognition.engines" in sys.modules
    unconfigured = doctor.cognitive_engine_sockets()
    if not before_engines:
        assert "greg.cognition.engines" not in sys.modules
    assert unconfigured["status"] == "ENGINE_UNAVAILABLE"
    assert unconfigured["configured"] is False
    assert unconfigured["endpoint"] is None
    assert unconfigured["network_probed"] is False
    assert unconfigured["zero_silent_cloud_fallback"] is True
    assert unconfigured["roles"] == [
        "formalizer_A",
        "backtranslator_B",
        "semantic_sourced",
        "hypothesis_inventor",
        "orbit_translator",
    ]
    assert [s["socket_id"] for s in unconfigured["sockets"]] == [f"socket.{r}" for r in unconfigured["roles"]]
    assert all(s["status"] == "ENGINE_UNAVAILABLE" for s in unconfigured["sockets"])

    monkeypatch.setenv("LLM_BASE_URL", "https://api.example.com/v1?key=secret")
    remote = doctor.cognitive_engine_sockets()
    assert remote["status"] == "ENGINE_UNAVAILABLE"
    assert remote["configured"] is False
    assert remote["loopback_endpoint"] is False
    assert "secret" not in (remote["endpoint"] or "")

    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("LLM_MODEL", "qwen3.5:4b")
    loopback = doctor.cognitive_engine_sockets()
    assert loopback["status"] == "CONFIGURED_UNPROBED"
    assert loopback["configured"] is True
    assert loopback["loopback_endpoint"] is True
    assert loopback["model_env"] == "qwen3.5:4b"
    assert loopback["network_probed"] is False


def test_missing_optional_wheels_abstain_cleanly(monkeypatch):
    import sys
    from greg.cognition import patterns, wasm_metabolism
    monkeypatch.setitem(sys.modules, "wasmtime", None)
    monkeypatch.setitem(sys.modules, "networkx", None)

    wasm_res = wasm_metabolism.execute_capsule(b"", {}, "add_loop", [1])
    assert wasm_res["status"] == "ABSTAIN"
    assert wasm_res["reason"] == "DEPENDENCY_UNAVAILABLE"
    assert wasm_res["authority_created"] is False

    graph_res = patterns.detect_graph_motifs({"edges": [{"source": "a", "target": "b"}]})
    assert graph_res["status"] == "DEPENDENCY_UNAVAILABLE"
    assert graph_res["abstention_state"] == "DEPENDENCY_UNAVAILABLE"
    assert graph_res["authority_created"] is False

