"""Read-only prerequisite probe for a Chromebook Linux first body.

This checks the Linux environment that is actually running. It cannot determine
whether the ChromeOS host owns that environment, whether the VM survives sleep,
or whether the person at the keyboard is Alfonso. It creates no body or key.
"""
from __future__ import annotations

import hashlib
import importlib.util
import ipaddress
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

# Present inside ChromeOS's Linux (Crostini) container; informational, never an identity claim.
CROSTINI_MARKERS = ("/dev/.cros_milestone", "/opt/google/cros-containers")


def is_crostini(markers=CROSTINI_MARKERS) -> bool:
    return any(Path(marker).exists() for marker in markers)


def device_class(markers=CROSTINI_MARKERS) -> str:
    """The observed kind of device, recorded beside ``platform``. Informational and forgeable (a marker
    path or a patched interpreter changes it): never an identity, ownership or VEPMC condition."""
    system = platform.system()
    if system == "Darwin":
        return "macos"
    if system == "Linux":
        return "chromeos_linux" if is_crostini(markers) else "linux_other"
    return "other"


# Where a Linux host keeps its install-unique id (systemd, then D-Bus). Read only to compare one boot with the
# designation; only a salted digest is ever recorded, never the id itself.
MACHINE_ID_PATHS = ("/etc/machine-id", "/var/lib/dbus/machine-id")
EMBODIMENT_FIELDS = ("platform", "machine", "device_class", "host_digest")


def _salted(raw: str) -> str:
    return "sha256:" + hashlib.sha256(("greg-embodiment:" + raw).encode()).hexdigest()


def _darwin_platform_uuid() -> str | None:
    """macOS keeps no machine-id file; its per-machine IOPlatformUUID is read through ioreg (read only, bounded)."""
    try:
        out = subprocess.run(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"], capture_output=True, text=True,
                             timeout=5, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in out.splitlines():
        if '"IOPlatformUUID"' in line and "=" in line:
            value = line.split("=", 1)[1].strip().strip('"').strip()
            return value or None
    return None


def _host_digest(paths=MACHINE_ID_PATHS) -> str | None:
    for path in paths:
        try:
            raw = Path(path).read_text().strip()
        except (OSError, UnicodeDecodeError):
            continue
        if raw:
            return _salted(raw)
    if platform.system() == "Darwin":
        raw = _darwin_platform_uuid()
        return _salted(raw) if raw else None
    return None


def embodiment(paths=MACHINE_ID_PATHS) -> dict:
    """What this process observes it is running on, read now and never cached: the operating system, the CPU
    architecture, the device class and a digest of the host's install id (Linux machine-id; macOS IOPlatformUUID;
    None where neither is readable). Compared with the designation at each boot (greg.body ``Body._notice_move``) so a body home that
    now runs on other hardware is noticed instead of assumed. Informational and forgeable, like ``device_class``:
    a copied machine-id or a patched interpreter changes it. Never an identity, ownership or VEPMC condition, and a
    difference grants and revokes nothing: it only asks the founder."""
    machine = platform.machine().lower()
    return {"platform": platform.system(), "machine": {"arm64": "aarch64", "amd64": "x86_64"}.get(machine, machine),
            "device_class": device_class(), "host_digest": _host_digest(paths)}


def embodiment_changes(designated: dict, observed: dict) -> list[str]:
    """The fields on which two embodiments differ. A field either side does not know (None or absent, as in a
    designation recorded before the field existed) is not a difference: unknown is never read as moved or as same."""
    return [f for f in EMBODIMENT_FIELDS
            if (designated or {}).get(f) is not None and (observed or {}).get(f) is not None
            and designated[f] != observed[f]]


# Engines are not prerequisites for N1: a missing one makes its functions abstain and GREG asks.
ENGINE_USES = {
    "z3-solver": ["cognition.solve: cortex formal engine and schedules", "#140 formal operations"],
    "ortools": ["cognition.solve: cortex CP-SAT engine and schedules", "lp.optimize (GLOP)", "flow.min_cost"],
    "scipy": ["graph.shortest_path", "graph.max_flow", "graph.spanning_tree", "lp.optimize (HiGHS)",
              "#140 game and evolutionary"],
    "networkx": ["graph.shortest_path", "graph.max_flow", "graph.spanning_tree", "flow.min_cost",
                 "#140 graph operations"],
    "sympy": ["#140 exact arithmetic and polynomials"],
}


# Where the pinned engine's only Linux wheel for a CPU needs a newer glibc than Debian 12's 2.36 (ChromeOS Linux's
# base), read from the files PyPI lists for the pinned release (requirements-cortex.txt z3-solver==5.1.0.0:
# manylinux_2_27_x86_64 and manylinux_2_38_aarch64; checked 2026-10-28). The installer never compiles an engine, so
# such a machine has no wheel to install. Explains a missing engine; never a reason to install another version.
WHEEL_GLIBC_FLOOR = {("z3-solver", "aarch64"): (2, 38)}


def _glibc() -> tuple[int, ...] | None:
    lib, version = platform.libc_ver()
    try:
        return tuple(int(part) for part in version.split(".")[:2]) if lib == "glibc" and version else None
    except ValueError:
        return None


def engines() -> dict:
    """Which open-source reasoning engines this interpreter carries, read from installed metadata only."""
    from greg import mechanisms
    machine, glibc = platform.machine().lower(), _glibc()
    machine = {"arm64": "aarch64"}.get(machine, machine)
    rows = []
    for name, uses in ENGINE_USES.items():
        dist = mechanisms.installed(name)
        row = {"distribution": name, "installed": dist is not None, "version": dist.version if dist else None,
               "license": mechanisms.license_of(dist) if dist else None, "serves": uses}
        floor = WHEEL_GLIBC_FLOOR.get((name, machine))
        if dist is None and floor and glibc is not None and glibc < floor:
            row["why_missing"] = (f"no binary wheel for this machine: the pinned {name}'s Linux {machine} wheel needs "
                                  f"glibc {'.'.join(map(str, floor))}, this system has {'.'.join(map(str, glibc))}; "
                                  f"its functions abstain and GREG asks before one is needed")
        rows.append(row)
    missing = [r["distribution"] for r in rows if not r["installed"]]
    return {"present": len(rows) - len(missing), "total": len(rows), "missing": missing, "engines": rows,
            "platform": {"machine": machine, "glibc": ".".join(map(str, glibc)) if glibc else None},
            "note": "not prerequisites: a missing engine makes its functions abstain and GREG asks; GREG never "
                    "installs one (the founder-run installer does, unless --no-engines)"}


# Optional substrates are separate from the 5 ENGINE_USES engines and never affect Body 1 readiness.
OPTIONAL_SUBSTRATE_USES = {
    "wasmtime": {
        "serves": ["cognition.wasm_metabolism: fuel-metered core .wasm capsules (WIT F1 scaffold)"],
        "missing_abstention": "DEPENDENCY_UNAVAILABLE",
    },
    "brotli": {
        "serves": ["developmental.symbiosoup_stage_b: high-order entropy H_HO compression"],
        "missing_abstention": "lz77_huffman_fallback",
    },
}

COGNITIVE_ENGINE_ROLE_SOCKETS = (
    "formalizer_A",
    "backtranslator_B",
    "semantic_sourced",
    "hypothesis_inventor",
    "orbit_translator",
)


def optional_substrates() -> dict:
    """Installed metadata report for optional runtime substrates (never accesses ``wasmtime.__version__``)."""
    from greg import mechanisms
    rows = []
    for name, spec in OPTIONAL_SUBSTRATE_USES.items():
        dist = mechanisms.installed(name)
        rows.append({
            "distribution": name,
            "installed": dist is not None,
            "version": dist.version if dist else None,
            "license": mechanisms.license_of(dist) if dist else None,
            "serves": list(spec["serves"]),
            "missing_abstention": spec["missing_abstention"],
        })
    missing = [r["distribution"] for r in rows if not r["installed"]]
    return {
        "present": len(rows) - len(missing),
        "total": len(rows),
        "missing": missing,
        "substrates": rows,
        "note": "not prerequisites: missing optional substrates trigger explicit abstention or deterministic "
                "fallback without blocking Body 1; GREG never installs wheels",
    }


def _is_loopback_endpoint(raw_url: str) -> bool:
    """Return True iff ``raw_url`` is an http(s) URL pointing strictly to loopback (no network probe)."""
    try:
        parsed = urlsplit(raw_url)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    host = parsed.hostname.lower().rstrip(".")
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _sanitize_endpoint(raw_url: str) -> str:
    """Strip any userinfo/query/fragment before echoing a configured endpoint in doctor output."""
    try:
        parsed = urlsplit(raw_url)
        host = parsed.hostname or ""
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        netloc = f"{host}:{parsed.port}" if parsed.port else host
        return f"{parsed.scheme}://{netloc}{parsed.path}"
    except ValueError:
        return "<invalid-url>"


def cognitive_engine_sockets() -> dict:
    """Stdlib-only loopback engine socket configuration check (zero network probes, zero cloud fallback)."""
    raw_endpoint = (os.environ.get("LLM_BASE_URL") or "").strip()
    model_name = (os.environ.get("LLM_MODEL") or "").strip() or None
    if not raw_endpoint:
        status = "ENGINE_UNAVAILABLE"
        configured = False
        loopback_ok = None
        endpoint_display = None
        reason = "no loopback endpoint configured (LLM_BASE_URL unset)"
    elif _is_loopback_endpoint(raw_endpoint):
        status = "CONFIGURED_UNPROBED"
        configured = True
        loopback_ok = True
        endpoint_display = _sanitize_endpoint(raw_endpoint)
        reason = "loopback endpoint configured; not probed by read-only doctor"
    else:
        status = "ENGINE_UNAVAILABLE"
        configured = False
        loopback_ok = False
        endpoint_display = _sanitize_endpoint(raw_endpoint)
        reason = "non-loopback endpoint rejected by loopback-only policy; zero silent cloud fallback"
    return {
        "status": status,
        "configured": configured,
        "endpoint": endpoint_display,
        "loopback_endpoint": loopback_ok,
        "model_env": model_name,
        "policy": "loopback_only_zero_silent_cloud_fallback",
        "zero_silent_cloud_fallback": True,
        "network_probed": False,
        "roles": list(COGNITIVE_ENGINE_ROLE_SOCKETS),
        "sockets": [
            {"socket_id": f"socket.{role}", "role": role, "status": status}
            for role in COGNITIVE_ENGINE_ROLE_SOCKETS
        ],
        "reason": reason,
        "note": "not prerequisites: zero network probes performed; unconfigured or non-loopback sockets fail "
                "closed as ENGINE_UNAVAILABLE (UNRESOLVED_ABSTAIN) with zero silent cloud fallback",
    }


def worker_isolation() -> dict:
    """Whether this host can confine coding workers and their acceptance tests (bubblewrap namespaces).

    Not a prerequisite for the body: without it, ``worker.commission`` refuses to dispatch rather than run a
    worker or its tests with GREG's own reach. Probing runs ``/usr/bin/true`` in a namespace; nothing else."""
    from greg import worker_isolation as isolation
    fix = "sudo apt install -y bubblewrap (worker.commission refuses to dispatch until this probe passes)"
    if platform.system() != "Linux":
        return {"workers_can_run_confined": False, "why": "the worker envelope is Linux-only on this path", "fix": fix}
    try:
        mechanism = isolation._backend(require_bubblewrap=True)[0]
        return {"workers_can_run_confined": True, "mechanism": mechanism}
    except Exception as exc:          # a probe failure is reported, never raised: the doctor is read-only
        return {"workers_can_run_confined": False, "why": f"{type(exc).__name__}: {str(exc)[:280]}", "fix": fix}


def confined_egress() -> dict:
    """Whether this host can run GREG's network capabilities confined behind the #26 egress relay: the Kernel seccomp
    filter (components with no socket of their own) and bubblewrap network namespaces (programs behind the door).

    Not a prerequisite for the body, but the installer turns it on whenever this probe passes. Probing installs the
    filter in a throwaway child and runs ``/usr/bin/true`` in a namespace; nothing else."""
    from greg import worker_isolation as isolation
    from greg.capabilities import KERNEL_ROOT
    fix = "sudo apt install -y bubblewrap libseccomp2"
    if platform.system() != "Linux":
        return {"available": False, "why": "confined egress is Linux-only on this path", "fix": fix}
    problems = []
    try:
        probe = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); "
                                "from offline_test import install_filter; install_filter()",
                                str(KERNEL_ROOT / "tools")], capture_output=True, text=True, timeout=20)
        if probe.returncode:
            problems.append("kernel filter: " + ((getattr(probe, "stderr", "") or "").strip().splitlines()
                                                 or ["refused"])[-1][:200])
    except (OSError, subprocess.TimeoutExpired) as exc:
        problems.append(f"kernel filter: {type(exc).__name__}")
    try:
        isolation._backend(require_bubblewrap=True)
    except Exception as exc:          # a probe failure is reported, never raised: the doctor is read-only
        problems.append(f"network namespaces: {type(exc).__name__}: {str(exc)[:200]}")
    return ({"available": True, "mechanism": "seccomp filter + bubblewrap network namespaces behind the relay"}
            if not problems else {"available": False, "why": "; ".join(problems), "fix": fix})


def acceptance_isolation() -> dict:
    """Whether this host can confine the re-run of a code mission's frozen tests (Landlock, a Linux kernel feature).

    Not a prerequisite for the body. Without it the appraiser never accepts a worker's code by itself: it returns
    NEEDS_FOUNDER_DECISION, and no founder answer accepts such work yet, so the mission does not close."""
    from greg import isolation
    status = isolation.available()
    if status["available"]:
        return {"code_missions_can_close": True, "mechanism": f"Landlock ABI {status['abi']}"}
    return {"code_missions_can_close": False,
            "why": status.get("reason") or (f"Landlock ABI {status['abi']} is older than 3" if status["abi"] is not None
                                            else "this Linux kernel does not offer Landlock"),
            "effect": "missions that change code cannot close here; other missions are unaffected"}


def chromebook() -> dict:
    checks = {
        "python_3_11": sys.version_info >= (3, 11),
        # Debian in Crostini ships python3 without python3-venv; `python3 -m venv` then fails.
        "python_venv_available": importlib.util.find_spec("ensurepip") is not None,
        "linux_runtime": platform.system() == "Linux",
        "git_available": shutil.which("git") is not None,
        "systemctl_available": shutil.which("systemctl") is not None,
    }
    checks["user_service_available"] = False
    if checks["linux_runtime"] and checks["systemctl_available"]:
        try:
            result = subprocess.run(["systemctl", "--user", "show-environment"],
                                    capture_output=True, timeout=5, check=False)
            checks["user_service_available"] = result.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            pass
    missing = [name for name, passed in checks.items() if not passed]
    return {"route": "Linux user-service prerequisites for the Chromebook candidate",
            "ready_for_linux_service": not missing,
            "checks": checks, "missing": missing,
            "crostini_detected": is_crostini(),
            "embodiment": embodiment(),
            "engines": engines(),
            "optional_substrates": optional_substrates(),
            "cognitive_engine_sockets": cognitive_engine_sockets(),
            "worker_isolation": worker_isolation(),
            "acceptance_isolation": acceptance_isolation(),
            "confined_egress": confined_egress(),
            **({"fix": {"python_venv_available": "sudo apt install python3-venv"}}
               if "python_venv_available" in missing else {}),
            "not_verified": ["ChromeOS host identity and ownership", "VM restart at login", "sleep continuity",
                             "founder identity", "real mission outcome"],
            "next": ("follow greg/CHROMEBOOK_FIRST_MISSION.md on the actual Chromebook" if not missing else
                     "resolve missing prerequisites on the Chromebook before creating a key or body")}
