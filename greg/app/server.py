"""Zero-build-step thin HTTP control plane for the turnkey GREG App (WO-0012).

Architecture & security invariants:
- Thin front over the real GREG Body home (default ``~/.uniimente/greg`` /
  ``GREG_HOME``): NEVER calls ``Body(...)`` directly or holds the ledger writer
  lock. Reads state solely via ``greg.body.observe()`` and ``greg.body.status()``.
- Strictly ``LIVE=false`` (dry-run) by construction; refuses ``LIVE=true``.
- ``Turn On`` supervises a real ``python -m greg --home <body_dir> run`` child
  process and reports ``running: true`` only after the Body's heartbeat confirms
  ``RUNNING`` with the supervised child's PID.
- ``Master STOP`` runs on a lock-free priority path (never blocked behind
  ``self.lock``), writes ``body_dir/STOP`` atomically (plus signed ``BODY_STOP``
  when ``--key`` is loaded), signals the supervised process group, and returns
  ``confirmed: true`` only once both the child exits and the Body heartbeat is
  no longer running. Stopped posture persists across restarts and returns HTTP
  ``409 Conflict`` from dry-run, sleep-cycle, and morphogenesis endpoints.
- All founder grading (``CRITIQUE``) and graduation (``AUTONOMY_GRADUATE``)
  submissions go exclusively through ``greg.body.send_signed()`` (mirroring
  ``greg/console.py``); unsigned ``actor="founder"`` writes are forbidden.
- Mirrors ``greg/console.py`` HTTP hardening: strict ``Host`` allowlist,
  single-use bootstrap token -> ``HttpOnly; SameSite=Strict`` cookie scoped to a
  random owner path, ``Origin`` / ``Sec-Fetch-Site`` checks, and per-process CSRF
  injected ONLY into authenticated HTML (never returned from ``/api/status``).
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import platform
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
from typing import Any
from urllib.parse import parse_qs, urlsplit

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from capital.metabolism import allocate_regenerative, evaluate_organ
from greg import funnel_morphogenesis, grading, lab, sleep_compute
from greg.body import Body, Layout, consumed_nonces, device_delegations, founder_keys, init_body, observe, send_signed, status as body_status
from greg.founder import key_id as founder_key_id, public_bytes as founder_public_bytes
from greg.stopping import LIMIT_SECONDS, process_table
from greg.tools import registry as tool_registry
from greg.tools.research_in import ResearchInAdapter
from provenance.ledger import sha256_json

_UI_PATH = Path(__file__).resolve().parent / "ui" / "index.html"
_MANIFEST_PATH = Path(__file__).resolve().parent / "ui" / "manifest.json"
_MAX_BODY_BYTES = 256 * 1024
_CSRF_PLACEHOLDER = "__GREG_CSRF_TOKEN__"
_OWNER_COOKIE = "greg_app_owner"
_MIN_QUALITY_FLOOR = grading.MIN_QUALITY_FLOOR
_LIVE_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_SYNTHETIC_SOURCE = "DRY_RUN_SYNTHETIC_SEED"
_DEFAULT_BODY_DIR = Path.home() / ".uniimente" / "greg"
_ALLOWED_ORIGIN_SCHEMES = frozenset({"http", "https"})
_APP_SERVICE_ID = "uniimente-greg-app"


def _reject_non_finite(token: str) -> Any:
    raise ValueError(f"non-finite JSON constant not allowed: {token}")


from greg.lab import _body_state


def _canonical_json_bytes(obj: dict[str, Any]) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _pid_alive(pid: Any) -> bool:
    if type(pid) is not int or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


_PY_FLAG_WITH_ARG = frozenset({"-W", "-X"})
_PY_END_OPTS = frozenset({"-c", "-"})


def _read_proc_environ(proc_dir: Path) -> dict[str, str] | None:
    try:
        raw_env = (proc_dir / "environ").read_bytes()
    except OSError:
        return None
    env: dict[str, str] = {}
    for entry in raw_env.split(b"\x00"):
        if not entry or b"=" not in entry:
            continue
        k, v = entry.split(b"=", 1)
        env[k.decode("utf-8", errors="replace")] = v.decode("utf-8", errors="replace")
    return env


def _resolve_proc_path(raw: str, proc_dir: Path, proc_env: dict[str, str] | None) -> Path | None:
    if raw == "~" or raw.startswith("~/"):
        proc_home = proc_env.get("HOME") if proc_env is not None else None
        if proc_home:
            expanded = Path(proc_home) if raw == "~" else Path(proc_home) / raw[2:]
        else:
            expanded = Path(raw).expanduser()
    elif raw.startswith("~"):
        expanded = Path(raw).expanduser()
    else:
        expanded = Path(raw)
    if not expanded.is_absolute():
        try:
            cwd = Path(os.readlink(proc_dir / "cwd"))
        except OSError:
            return None
        expanded = cwd / expanded
    try:
        return expanded.resolve()
    except OSError:
        return None


def _parse_greg_run_argv(argv: list[str]) -> tuple[bool, str | None]:
    """Return ``(is_greg_run, home_arg_or_None)`` for a process argv list."""
    if not argv:
        return False, None
    start_idx: int | None = None
    exe_name = Path(argv[0]).name
    if exe_name == "greg":
        start_idx = 1
    elif exe_name.startswith(("python", "pypy")):
        i = 1
        while i < len(argv):
            tok = argv[i]
            if tok == "-m":
                if i + 1 < len(argv) and argv[i + 1] == "greg":
                    start_idx = i + 2
                break
            if tok.startswith("-m") and len(tok) > 2:
                if tok[2:] == "greg":
                    start_idx = i + 1
                break
            if tok in _PY_END_OPTS:
                break
            if tok in _PY_FLAG_WITH_ARG:
                i += 2
                continue
            if tok.startswith("-"):
                i += 1
                continue
            if Path(tok).name == "greg":
                start_idx = i + 1
            break
    if start_idx is None:
        return False, None
    home_arg: str | None = None
    subcmd: str | None = None
    j = start_idx
    while j < len(argv):
        tok = argv[j]
        if tok == "--home" and j + 1 < len(argv):
            home_arg = argv[j + 1]
            j += 2
            continue
        if tok.startswith("--home="):
            home_arg = tok.split("=", 1)[1]
            j += 1
            continue
        if tok == "--":
            if j + 1 < len(argv):
                subcmd = argv[j + 1]
            break
        if tok.startswith("-"):
            j += 1
            continue
        subcmd = tok
        break
    return subcmd == "run", home_arg


def _greg_run_pid_alive(pid: Any, body_dir: Path, *, heartbeat_pid: Any = None) -> bool:
    """Return True iff ``pid`` is a live ``greg ... run`` process belonging to ``body_dir``."""
    if type(pid) is not int or pid <= 0:
        return False
    if sys.platform.startswith("linux"):
        proc_dir = Path(f"/proc/{pid}")
        try:
            stat_text = (proc_dir / "stat").read_text(encoding="utf-8", errors="replace")
            _, tail = stat_text.rsplit(")", 1)
            fields = tail.split()
            if fields[0] in ("Z", "X") and (len(fields) <= 17 or int(fields[17]) <= 1):
                return False
            raw_cmd = (proc_dir / "cmdline").read_bytes()
        except (OSError, ValueError, IndexError):
            return False
        argv = [part.decode("utf-8", errors="replace") for part in raw_cmd.split(b"\x00") if part]
        is_greg_run, home_arg = _parse_greg_run_argv(argv)
        if not is_greg_run:
            return False
        target_resolved = body_dir.expanduser().resolve()
        proc_env = _read_proc_environ(proc_dir)
        allow_hb_fallback = heartbeat_pid is not None and pid == heartbeat_pid
        if home_arg is not None:
            resolved = _resolve_proc_path(home_arg, proc_dir, proc_env)
            if resolved is None:
                return allow_hb_fallback
            return resolved == target_resolved
        if proc_env is None:
            return allow_hb_fallback
        if "GREG_HOME" in proc_env:
            candidate = proc_env["GREG_HOME"]
        else:
            proc_home = proc_env.get("HOME") or str(Path.home())
            candidate = str(Path(proc_home) / ".uniimente" / "greg")
        resolved = _resolve_proc_path(candidate, proc_dir, proc_env)
        if resolved is None:
            return allow_hb_fallback
        return resolved == target_resolved
    return _pid_alive(pid)


def _collect_descendants(root_pid: Any) -> dict[tuple[int, str], str]:
    """Snapshot live descendant processes ``(pid, start_time) -> comm`` under ``root_pid``."""
    if type(root_pid) is not int or root_pid <= 0:
        return {}
    try:
        table = process_table() or {}
    except OSError:
        return {}
    children_of: dict[int, list[int]] = {}
    for pid, (ppid, _sid, _started, _comm) in table.items():
        children_of.setdefault(ppid, []).append(pid)
    found: dict[tuple[int, str], str] = {}
    stack = list(children_of.get(root_pid, ()))
    visited: set[int] = {root_pid}
    while stack:
        cur = stack.pop()
        if cur in visited or cur not in table:
            continue
        visited.add(cur)
        _ppid, _sid, started, comm = table[cur]
        found[(cur, str(started))] = str(comm)
        stack.extend(children_of.get(cur, ()))
    return found


def _alive_snapshots(snaps: dict[tuple[int, str], str]) -> list[str]:
    """Return ``child:<comm>(pid=<pid>)`` for any snapshotted ``(pid, start_time)`` still running."""
    if not snaps:
        return []
    try:
        table = process_table()
    except OSError:
        return [f"child:{comm}(pid={pid},proc_unreadable)" for (pid, _st), comm in sorted(snaps.items())]
    if table is None:
        return [f"child:{comm}(pid={pid})" for (pid, _st), comm in sorted(snaps.items()) if _pid_alive(pid)]
    alive: list[str] = []
    for (pid, started), comm in sorted(snaps.items()):
        entry = table.get(pid)
        if entry is not None and str(entry[2]) == started:
            alive.append(f"child:{comm}(pid={pid})")
    return alive


def _snapshot_stop_file(stop_file: Path) -> tuple[int, int, int, int, int, str] | None:
    """Capture ``(st_dev, st_ino, st_size, st_mtime_ns, st_ctime_ns, sha256_hex)`` of a regular STOP file."""
    try:
        st = os.lstat(stop_file)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise GregAppError(
            HTTPStatus.CONFLICT,
            f"cannot inspect STOP file safely: {type(exc).__name__}: {exc}",
            payload={"stopped": True, "resumed": False},
        ) from exc
    if not os.path.samestat(st, os.lstat(stop_file)):
        raise GregAppError(HTTPStatus.CONFLICT, "STOP file changed while inspecting", payload={"stopped": True, "resumed": False})
    import stat as _stat
    if _stat.S_ISLNK(st.st_mode) or not _stat.S_ISREG(st.st_mode):
        raise GregAppError(HTTPStatus.CONFLICT, "STOP path is not a regular file", payload={"stopped": True, "resumed": False})
    fd = os.open(stop_file, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        fst = os.fstat(fd)
        chunks: list[bytes] = []
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            chunks.append(chunk)
    finally:
        os.close(fd)
    digest = hashlib.sha256(b"".join(chunks)).hexdigest()
    return (fst.st_dev, fst.st_ino, fst.st_size, fst.st_mtime_ns, fst.st_ctime_ns, digest)


def _unlink_stop_if_unchanged(stop_file: Path, expected: tuple[int, int, int, int, int, str] | None) -> None:
    """Unlink ``STOP`` ONLY if it still matches ``expected`` (never delete a STOP written during resume)."""
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    dir_fd = os.open(stop_file.parent, flags)
    try:
        try:
            cur_st = os.lstat(stop_file.name, dir_fd=dir_fd)
        except FileNotFoundError:
            if expected is None:
                return
            raise GregAppError(
                HTTPStatus.CONFLICT,
                "STOP file disappeared unexpectedly while resuming; inspect body state",
                payload={"stopped": True, "resumed": False},
            )
        if expected is None:
            raise GregAppError(
                HTTPStatus.CONFLICT,
                "new STOP file appeared while resuming; refusing to clear it",
                payload={"stopped": True, "resumed": False},
            )
        import stat as _stat
        if _stat.S_ISLNK(cur_st.st_mode) or not _stat.S_ISREG(cur_st.st_mode):
            raise GregAppError(
                HTTPStatus.CONFLICT,
                "STOP path replaced with non-regular file while resuming; refusing to clear it",
                payload={"stopped": True, "resumed": False},
            )
        fd = os.open(stop_file.name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0), dir_fd=dir_fd)
        try:
            fst = os.fstat(fd)
            chunks: list[bytes] = []
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                chunks.append(chunk)
        finally:
            os.close(fd)
        cur_sig = (fst.st_dev, fst.st_ino, fst.st_size, fst.st_mtime_ns, fst.st_ctime_ns, hashlib.sha256(b"".join(chunks)).hexdigest())
        if cur_sig != expected:
            raise GregAppError(
                HTTPStatus.CONFLICT,
                "new STOP file appeared while resuming; refusing to clear it",
                payload={"stopped": True, "resumed": False},
            )
        os.unlink(stop_file.name, dir_fd=dir_fd)
    finally:
        os.close(dir_fd)


def _validate_quality_floor_strict(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("quality_floor must be a number in [0.50, 1.00]")
    q = float(value)
    if q != q or q in (float("inf"), float("-inf")):
        raise ValueError("quality_floor must be finite")
    if not _MIN_QUALITY_FLOOR <= q <= 1.0:
        raise ValueError(f"quality_floor must be in [{_MIN_QUALITY_FLOOR:.2f}, 1.00]")
    return q


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    raw = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    tmp.write_bytes(raw)
    os.replace(tmp, path)


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _probe_confinement() -> dict[str, Any]:
    """Read-only host hardware & confinement probe for Onboarding Step 2."""
    bwrap = shutil.which("bwrap")
    docker = shutil.which("docker")
    try:
        import wasmtime  # type: ignore[import-not-found]
        wasmtime_ver = getattr(wasmtime, "__version__", "installed")
    except Exception:
        wasmtime_ver = None
    landlock: dict[str, Any] = {"available": False, "abi": None}
    try:
        from greg import isolation
        info = isolation.available()
        if isinstance(info, dict):
            landlock = {"available": bool(info.get("available")), "abi": info.get("abi"), "errno": info.get("errno")}
    except Exception:
        landlock = {"available": False, "abi": None}
    gpu_hint = "nvidia-smi" if shutil.which("nvidia-smi") else ("metal/apple-silicon" if sys.platform == "darwin" else "none_detected")
    power_hint = "verify_ac_adapter_plugged_in_and_sleep_disabled"
    return {
        "live": False,
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "cpu_count": os.cpu_count() or 1,
        "gpu": gpu_hint,
        "bwrap": {"available": bool(bwrap), "path": bwrap},
        "landlock": landlock,
        "wasmtime": {"available": bool(wasmtime_ver), "version": wasmtime_ver},
        "docker": {"available": bool(docker), "path": docker},
        "power_always_on_check": power_hint,
        "node": shutil.which("node"),
    }


def _load_real_treasury_summary(body_dir: Path) -> dict[str, Any] | None:
    """Read real treasury/metabolic facts from the Body ledger and flag whether revenue is payment-proven."""
    layout = Layout(body_dir)
    if not layout.ledger.exists():
        return None
    try:
        with observe(body_dir, actor="spiffe://uniimente.internal/greg/app-metabolism") as journal:
            ledger_events = journal.replay("treasury.") + journal.replay("metabolism.")
            if not ledger_events:
                return None
            proven_events = [
                ev
                for ev in ledger_events
                if isinstance(ev.payload, dict)
                and ev.payload.get("payment_proven") is True
                and ev.payload.get("is_sample") is not True
                and ev.payload.get("data_source") != _SYNTHETIC_SOURCE
            ]
            latest = proven_events[-1] if proven_events else ledger_events[-1]
            return {
                "event_count": len(ledger_events),
                "proven_event_count": len(proven_events),
                "has_proven_revenue": bool(proven_events),
                "latest_event": latest.type,
                "latest_at": latest.occurred_at,
                "latest_payload": dict(latest.payload),
            }
    except Exception:
        return None


def _default_body_dir() -> Path:
    env_home = os.environ.get("GREG_HOME") or os.environ.get("GREG_STATE_DIR")
    return Path(env_home).expanduser() if env_home else _DEFAULT_BODY_DIR


class GregAppError(RuntimeError):
    """Structured HTTP error carrying an explicit status code."""

    def __init__(self, status: int, message: str, *, payload: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.status = int(status)
        self.payload = dict(payload or {})


class GregAppState:
    """Thread-safe thin controller over a real GREG Body directory (``LIVE=false``)."""

    def __init__(
        self,
        state_dir: Path | None = None,
        *,
        body_dir: Path | None = None,
        app_state_dir: Path | None = None,
        quality_floor: float = 0.85,
        key: Any = None,
        allow_hosts: tuple[str, ...] | list[str] = (),
        tick_seconds: float = 2.0,
        start_timeout_s: float = 15.0,
        stop_grace_s: float = float(LIMIT_SECONDS),
        stop_verify_timeout_s: float = 15.0,
    ) -> None:
        env_live = str(os.environ.get("GREG_LIVE") or os.environ.get("LIVE") or "").strip().lower()
        if env_live in _LIVE_TRUE_VALUES:
            raise ValueError("GREG Turnkey App refuses LIVE=true; keep GREG_LIVE=false")
        q = _validate_quality_floor_strict(quality_floor)
        chosen_body = body_dir if body_dir is not None else (state_dir if state_dir is not None else _default_body_dir())
        self.body_dir = Path(chosen_body).expanduser().resolve()
        self.body_dir.mkdir(parents=True, exist_ok=True)
        self.state_dir = self.body_dir  # backwards-compatible attribute name
        self.app_state_dir = (
            Path(app_state_dir).expanduser().resolve()
            if app_state_dir is not None
            else (self.body_dir / "app_state")
        )
        self.app_state_dir.mkdir(parents=True, exist_ok=True)
        self.layout = Layout(self.body_dir)
        self.live = False
        self.key = key
        self.allow_hosts = tuple(h.strip().lower() for h in allow_hosts if isinstance(h, str) and h.strip())
        self.tick_seconds = max(0.2, float(tick_seconds))
        self.start_timeout_s = max(1.0, float(start_timeout_s))
        self.stop_grace_s = max(0.5, float(stop_grace_s))
        self.stop_verify_timeout_s = max(1.0, float(stop_verify_timeout_s))

        # Per-process interface authentication secrets (mirroring greg/console.py).
        self.csrf_token = secrets.token_urlsafe(32)
        self._bootstrap = secrets.token_urlsafe(32)
        self._session = secrets.token_urlsafe(32)
        self.owner_path = "/owner/" + secrets.token_urlsafe(24) + "/"

        # Separate locks: ``self.lock`` guards long-running dry-run/sleep/proposal work;
        # ``_stop_lock`` and ``_proc_lock`` guarantee Master STOP NEVER blocks behind self.lock.
        self.lock = threading.RLock()
        self._stop_lock = threading.Lock()
        self._proc_lock = threading.Lock()
        self._auth_lock = threading.Lock()
        self._stopped_event = threading.Event()

        self._proc: subprocess.Popen[bytes] | None = None
        self._run_log_handle: Any = None
        self.quality_floor = q
        self.last_stop: dict[str, Any] | None = None
        self.last_dry_run: dict[str, Any] | None = None
        self.last_sleep_cycle: dict[str, Any] | None = None
        self._stop_state_path = self.app_state_dir / "stop_state.json"
        self._config_path = self.app_state_dir / "app_config.json"
        self._staging_path = self.app_state_dir / "staging_desk.json"
        self._load_persisted_state()

    def _now(self) -> datetime:
        return datetime.now(timezone.utc)

    def _verify_signed_config(self, cfg: dict[str, Any]) -> bool:
        """Verify Ed25519 signature over a persisted ``app_config.json`` quality floor record."""
        req = ("quality_floor", "updated_at", "body_id", "founder_public_key_hex", "founder_key_id", "canonical_sha256", "signature_ed25519_hex")
        if not all(k in cfg for k in req):
            return False
        unsigned = {k: v for k, v in cfg.items() if k not in ("canonical_sha256", "signature_ed25519_hex")}
        if cfg.get("canonical_sha256") != sha256_json(unsigned):
            return False
        try:
            pub_hex = str(cfg["founder_public_key_hex"]).lower()
            if cfg.get("founder_key_id") != founder_key_id(pub_hex):
                return False
            pub = Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex))
            pub.verify(bytes.fromhex(str(cfg["signature_ed25519_hex"])), _canonical_json_bytes(unsigned))
        except (ValueError, InvalidSignature):
            return False
        if self.layout.config.is_file() and not self.layout.config.is_symlink() and self.layout.ledger.is_file() and not self.layout.ledger.is_symlink():
            try:
                body_cfg = self.layout.read_config()
                if cfg.get("body_id") != body_cfg.get("body_id"):
                    return False
                with observe(self.body_dir, actor="spiffe://uniimente.internal/greg/app-config-reader") as journal:
                    enrolled = founder_keys(journal)
                if enrolled and pub_hex not in [v.lower() for v in enrolled.values()]:
                    return False
            except Exception:
                return False
        return True

    def _load_persisted_state(self) -> None:
        if self._config_path.is_file():
            try:
                cfg = json.loads(self._config_path.read_text(encoding="utf-8"))
                if isinstance(cfg, dict) and "quality_floor" in cfg and self._verify_signed_config(cfg):
                    self.quality_floor = _validate_quality_floor_strict(cfg["quality_floor"])
            except (OSError, ValueError, json.JSONDecodeError):
                pass
        if self.layout.stop_file.exists():
            self._stopped_event.set()
            try:
                raw_stop = json.loads(self.layout.stop_file.read_text(encoding="utf-8"))
                if isinstance(raw_stop, dict):
                    self.last_stop = raw_stop
            except (OSError, ValueError, json.JSONDecodeError):
                self.last_stop = {"stop_file_present": True, "path": str(self.layout.stop_file)}
        elif self._stop_state_path.is_file():
            try:
                rec = json.loads(self._stop_state_path.read_text(encoding="utf-8"))
                if isinstance(rec, dict) and rec.get("stopped") is True:
                    self._stopped_event.set()
                    self.last_stop = rec
            except (OSError, ValueError, json.JSONDecodeError):
                self._stopped_event.set()

    def _load_staging(self) -> dict[str, Any]:
        if not self._staging_path.is_file():
            return {"sleep_briefs": [], "proposals": [], "rejected_fingerprints": []}
        try:
            data = json.loads(self._staging_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {
                    "sleep_briefs": list(data.get("sleep_briefs") or []),
                    "proposals": list(data.get("proposals") or []),
                    "rejected_fingerprints": list(data.get("rejected_fingerprints") or []),
                }
        except (OSError, ValueError, json.JSONDecodeError):
            pass
        return {"sleep_briefs": [], "proposals": [], "rejected_fingerprints": []}

    def _save_staging(self, staging: dict[str, Any]) -> None:
        _atomic_write_json(self._staging_path, staging)

    def _save_signed_config(self, key: Any, floor: float) -> dict[str, Any]:
        pub_hex = founder_public_bytes(key.public_key()).hex().lower()
        kid = founder_key_id(pub_hex)
        body_id = None
        if self.layout.config.is_file() and not self.layout.config.is_symlink():
            try:
                body_id = self.layout.read_config().get("body_id")
            except Exception:
                body_id = None
        unsigned: dict[str, Any] = {
            "schema": "uniimente.greg_app.quality_floor.v1",
            "quality_floor": floor,
            "updated_at": self._now().isoformat().replace("+00:00", "Z"),
            "body_id": body_id,
            "founder_public_key_hex": pub_hex,
            "founder_key_id": kid,
        }
        canon_sha = sha256_json(unsigned)
        sig_hex = key.sign(_canonical_json_bytes(unsigned)).hex()
        signed_record = {
            **unsigned,
            "canonical_sha256": canon_sha,
            "signature_ed25519_hex": sig_hex,
        }
        _atomic_write_json(self._config_path, signed_record)
        return signed_record

    def owner_url(self, port: int) -> str:
        """Private single-use bootstrap link for the local owner who launched the app."""
        return f"http://127.0.0.1:{port}{self.owner_path}?access={self._bootstrap}"

    def bootstrap(self, token: str) -> bool:
        with self._auth_lock:
            if self._bootstrap is None or not isinstance(token, str):
                return False
            if not secrets.compare_digest(token.encode("utf-8"), self._bootstrap.encode("utf-8")):
                return False
            self._bootstrap = None
            return True

    def is_stopped(self) -> bool:
        return self._stopped_event.is_set() or self.layout.stop_file.exists()

    def _require_not_stopped(self) -> None:
        if self.is_stopped():
            self._stopped_event.set()
            raise GregAppError(
                HTTPStatus.CONFLICT,
                "system is stopped (persistent STOP active); authorize resume before running work",
                payload={"stopped": True, "stop_file": str(self.layout.stop_file)},
            )

    def _require_key(self) -> Any:
        if self.key is None:
            raise GregAppError(
                HTTPStatus.FORBIDDEN,
                "read-only mode: restart with --key <founder-ed25519.pem> to authorize signed actions",
            )
        return self.key

    def _key_status(self) -> dict[str, Any]:
        """Inspect loaded key against the Body's enrolled founder key registry (never trusts unenrolled keys)."""
        if self.key is None:
            return {
                "key_loaded": False,
                "key_enrolled": False,
                "key_id": None,
                "enrolled_founder_count": 0,
                "signing_enabled": False,
                "signing_status": "READ_ONLY",
                "error": "read-only mode: restart with --key <founder-ed25519.pem> to authorize signed actions",
            }
        try:
            pub_hex = founder_public_bytes(self.key.public_key()).hex().lower()
            kid = founder_key_id(pub_hex)
        except Exception as exc:
            return {
                "key_loaded": True,
                "key_enrolled": False,
                "key_id": None,
                "enrolled_founder_count": 0,
                "signing_enabled": False,
                "signing_status": "UNENROLLED_KEY",
                "error": f"invalid founder --key: {type(exc).__name__}: {exc}",
            }
        if self.layout.config.is_symlink() or self.layout.ledger.is_symlink():
            return {
                "key_loaded": True,
                "key_enrolled": False,
                "key_id": kid,
                "enrolled_founder_count": 0,
                "signing_enabled": False,
                "signing_status": "UNENROLLED_KEY",
                "error": "Body config or ledger is a symlink; refusing to trust key enrollment",
            }
        if not self.layout.config.is_file() or not self.layout.ledger.is_file():
            return {
                "key_loaded": True,
                "key_enrolled": False,
                "key_id": kid,
                "enrolled_founder_count": 0,
                "signing_enabled": False,
                "signing_status": "UNENROLLED_KEY",
                "error": "Body ledger is not initialized yet; run first-time setup or Turn On to enroll founder key",
            }
        try:
            with observe(self.body_dir, actor="spiffe://uniimente.internal/greg/app-key-check") as journal:
                enrolled = founder_keys(journal)
        except Exception as exc:
            return {
                "key_loaded": True,
                "key_enrolled": False,
                "key_id": kid,
                "enrolled_founder_count": 0,
                "signing_enabled": False,
                "signing_status": "UNENROLLED_KEY",
                "error": f"failed to inspect enrolled founder keys: {type(exc).__name__}: {exc}",
            }
        enrolled_lower = {k: v.lower() for k, v in enrolled.items()}
        is_enrolled = pub_hex in enrolled_lower.values()
        err = None
        if not enrolled_lower:
            err = "no founder key is enrolled for this Body; enroll a founder key before signing"
        elif not is_enrolled:
            err = "configured --key is not enrolled as an active founder key for this Body"
        return {
            "key_loaded": True,
            "key_enrolled": is_enrolled,
            "key_id": kid,
            "enrolled_founder_count": len(enrolled_lower),
            "signing_enabled": is_enrolled,
            "signing_status": "SIGNED" if is_enrolled else "UNENROLLED_KEY",
            "error": err,
        }

    def _require_enrolled_founder_key(self) -> Any:
        key = self._require_key()
        ks = self._key_status()
        if not ks["key_enrolled"]:
            raise GregAppError(HTTPStatus.FORBIDDEN, ks["error"] or "configured --key is not enrolled")
        return key

    def _ensure_body_initialized(self) -> None:
        if not self.layout.config.exists():
            init_body(self.body_dir, read_roots=[str(self.body_dir)], dry_run_lock=True)

    def _enroll_loaded_key_if_empty(self) -> dict[str, Any]:
        """Enroll ``self.key`` as the sole initial founder ONLY when no founder key is enrolled yet."""
        key = self._require_key()
        if self.layout.config.is_symlink() or self.layout.ledger.is_symlink():
            raise GregAppError(HTTPStatus.FORBIDDEN, "Body config or ledger is a symlink; refusing setup")
        sup_alive, sup_pid = self._is_supervised_alive()
        hb = self._read_heartbeat_file()
        hb_pid = hb.get("pid") if isinstance(hb, dict) else None
        hb_alive = _greg_run_pid_alive(hb_pid, self.body_dir, heartbeat_pid=hb_pid)
        if sup_alive or hb_alive:
            raise GregAppError(
                HTTPStatus.CONFLICT,
                f"greg run is currently running (pid={sup_pid or hb_pid}); stop it before setup",
            )
        self._ensure_body_initialized()
        pub_hex = founder_public_bytes(key.public_key()).hex().lower()
        with Body(self.body_dir, clock=self._now) as body:
            existing = body.enrolled_keys()
            if existing:
                if pub_hex in [v.lower() for v in existing.values()]:
                    return {"initialized": True, "enrolled": True, "already_enrolled": True, "founder_key_id": founder_key_id(pub_hex)}
                raise GregAppError(
                    HTTPStatus.CONFLICT,
                    "Body already has an enrolled founder key; refusing to overwrite (use ROTATE_FOUNDER_KEY)",
                )
            rec = body.enroll_founder(pub_hex)
            return {"initialized": True, "enrolled": True, "already_enrolled": False, "founder_key_id": rec["key_id"]}

    def setup_init(self, *, confirm_first_founder: bool = False) -> dict[str, Any]:
        """Explicit first-time setup for an empty Body folder (enrolls loaded key ONLY when 0 founders exist)."""
        if confirm_first_founder is not True:
            raise ValueError("confirm_first_founder must be true")
        with self.lock:
            res = self._enroll_loaded_key_if_empty()
            return {**res, "stopped": self.is_stopped(), "live": False}

    def seed_desk(self) -> dict[str, Any]:
        """Populate the Body Grading Desk with two honest dry-run items when greg run is idle/stopped."""
        key = self._require_enrolled_founder_key()
        del key
        with self.lock:
            sup_alive, sup_pid = self._is_supervised_alive()
            hb = self._read_heartbeat_file()
            hb_pid = hb.get("pid") if isinstance(hb, dict) else None
            hb_alive = _greg_run_pid_alive(hb_pid, self.body_dir, heartbeat_pid=hb_pid)
            if sup_alive or hb_alive:
                raise GregAppError(
                    HTTPStatus.CONFLICT,
                    f"greg run holds the ledger lock (pid={sup_pid or hb_pid}); press Master STOP before seeding dry-run desk items",
                )
            now_dt = self._now()
            seed_specs = (
                {
                    "organ": "DALEOBANKS",
                    "tuple_": {"capability": "brief.engineering", "action_class": "internal_write", "target_pattern": "deliver:*", "budget_band": "$0"},
                    "summary": "[Dry-Run Desk Seed] Review bilingual research digest draft (zero external effects).",
                    "artifact_sha256": sha256_json({"seed": "daleobanks-digest-v1", "dry_run": True}),
                    "producer_actor": "organ:daleobanks",
                },
                {
                    "organ": "WealthMachineIntelligence",
                    "tuple_": {"capability": "brief.engineering", "action_class": "internal_write", "target_pattern": "deliver:*", "budget_band": "$0"},
                    "summary": "[Dry-Run Desk Seed] Review 6-critic underwriting memo (needs_more_evidence cap).",
                    "artifact_sha256": sha256_json({"seed": "wmi-memo-v1", "dry_run": True}),
                    "producer_actor": "organ:wmi",
                },
            )
            queued: list[str] = []
            with Body(self.body_dir, clock=self._now) as body:
                for spec in seed_specs:
                    it = grading.submit_item(
                        body.journal,
                        organ=spec["organ"],
                        tuple_=spec["tuple_"],
                        summary=spec["summary"],
                        artifact_sha256=spec["artifact_sha256"],
                        producer_actor=spec["producer_actor"],
                        held_out=False,
                        dry_run=True,
                        now=now_dt,
                    )
                    queued.append(it["item_id"])
            return {"seeded": len(queued), "item_ids": queued, "held_out": False, "live": False}

    def _read_body_status(self) -> dict[str, Any]:
        if not self.layout.config.exists():
            return {"body_id": None, "state": "NEVER_STARTED", "heartbeat": None}
        try:
            return body_status(self.body_dir)
        except Exception as exc:
            return {"body_id": None, "state": "UNAVAILABLE", "error": f"{type(exc).__name__}: {exc}", "heartbeat": None}

    def _read_heartbeat_file(self) -> dict[str, Any] | None:
        """Read ``heartbeat.json`` directly in O(1) without opening or scanning the ledger."""
        hb_path = self.layout.heartbeat
        if not hb_path.is_file() or hb_path.is_symlink():
            return None
        try:
            data = json.loads(hb_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    def _read_heartbeat(self, st: dict[str, Any]) -> dict[str, Any] | None:
        bg = st.get("background")
        if isinstance(bg, dict):
            return bg
        hb = st.get("heartbeat")
        if isinstance(hb, dict):
            return hb
        return None

    def _is_supervised_alive(self) -> tuple[bool, int | None]:
        with self._proc_lock:
            if self._proc is None:
                return False, None
            rc = self._proc.poll()
            if rc is not None:
                return False, None
            return True, self._proc.pid

    def _close_run_log(self) -> None:
        with self._proc_lock:
            if self._run_log_handle is not None:
                try:
                    self._run_log_handle.close()
                except OSError:
                    pass
                self._run_log_handle = None

    def _signal_supervised_group(self, proc: subprocess.Popen[bytes], sig: int) -> None:
        try:
            pgid = os.getpgid(proc.pid)
            if pgid != os.getpgrp():
                os.killpg(pgid, sig)
                return
        except (ProcessLookupError, PermissionError, OSError):
            pass
        try:
            proc.send_signal(sig)
        except (ProcessLookupError, PermissionError, OSError):
            pass

    def _stop_supervised_proc(self, *, wait_seconds: float | None = None) -> dict[str, Any]:
        """Signal ONLY ``proc.pid`` with SIGTERM so ``greg run``'s StopWatch cleans up children itself.

        Never prematurely SIGKILLs before ``stop_grace_s``. If forced to SIGKILL after the deadline,
        sets ``forced_kill=True`` and lists any surviving descendant ``child:<name>(pid=<pid>)``.
        """
        with self._proc_lock:
            proc = self._proc
        if proc is None:
            return {"had_proc": False, "rc": None, "exited": True, "forced_kill": False, "surviving_children": []}

        grace = self.stop_grace_s if wait_seconds is None else max(0.2, float(wait_seconds))
        seen_desc = _collect_descendants(proc.pid)
        forced_kill = False
        if proc.poll() is None:
            try:
                os.kill(proc.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError, OSError):
                pass
            deadline = time.monotonic() + grace
            while time.monotonic() < deadline and proc.poll() is None:
                seen_desc.update(_collect_descendants(proc.pid))
                time.sleep(0.05)
            if proc.poll() is None:
                seen_desc.update(_collect_descendants(proc.pid))
                forced_kill = True
                self._signal_supervised_group(proc, signal.SIGKILL)
                kill_deadline = time.monotonic() + 2.0
                while time.monotonic() < kill_deadline and proc.poll() is None:
                    time.sleep(0.05)
        rc = proc.poll()
        exited = rc is not None
        surviving = _alive_snapshots(seen_desc)
        if exited:
            with self._proc_lock:
                if self._proc is proc:
                    self._proc = None
            self._close_run_log()
        return {
            "had_proc": True,
            "rc": rc,
            "exited": exited,
            "forced_kill": forced_kill,
            "surviving_children": surviving,
        }

    def close(self) -> None:
        """Stop any supervised child process cleanly, letting greg run's StopWatch reap its children."""
        with self._proc_lock:
            proc = self._proc
        if proc is not None:
            res = self._stop_supervised_proc()
            if res["forced_kill"] or res["surviving_children"] or not res["exited"]:
                print(
                    f"WARNING: GREG App shutdown did not cleanly confirm supervised greg run exit: {res}",
                    file=sys.stderr,
                    flush=True,
                )

    def _body_desk_and_stages(self) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        if not self.layout.ledger.exists():
            return (
                {
                    "summary": {"pending": 0, "graded": 0, "drift_alerts": 0},
                    "pending": [],
                    "graded": [],
                    "drift_alerts": [],
                    "graduations": [],
                    "quality_floor": self.quality_floor,
                },
                [],
            )
        try:
            with observe(self.body_dir, actor="spiffe://uniimente.internal/greg/app-status-reader") as journal:
                desk = grading.desk_snapshot(journal)
                return desk, list(desk.get("graduations") or [])
        except Exception:
            return (
                {
                    "summary": {"pending": 0, "graded": 0, "drift_alerts": 0},
                    "pending": [],
                    "graded": [],
                    "drift_alerts": [],
                    "graduations": [],
                    "quality_floor": self.quality_floor,
                },
                [],
            )

    def status_snapshot(self) -> dict[str, Any]:
        """Read-only status projection (NEVER includes ``csrf_token``)."""
        st = self._read_body_status()
        bstate = _body_state(st)
        hb = self._read_heartbeat(st)
        hb_pid = hb.get("pid") if isinstance(hb, dict) else None
        hb_alive = _greg_run_pid_alive(hb_pid, self.body_dir, heartbeat_pid=hb_pid)
        sup_alive, sup_pid = self._is_supervised_alive()
        stopped = self.is_stopped()
        running = (not stopped) and (bstate == "RUNNING") and hb_alive
        desk, stages = self._body_desk_and_stages()
        staging = self._load_staging()
        staging_pending = len([b for b in staging["sleep_briefs"] if b.get("status") == "pending"]) + len(
            staging["proposals"]
        )
        ks = self._key_status()
        sec = st.get("security") if isinstance(st.get("security"), dict) else {}
        body_dry_run_lock = bool(st.get("dry_run_lock") or sec.get("dry_run_lock"))
        return {
            "app": "UNIIMENTE / GREG Turnkey App",
            "service": _APP_SERVICE_ID,
            "version": "1.0.0-wo0012",
            "live": False,
            "mode": "DRY_RUN",
            "body_dry_run_lock": body_dry_run_lock,
            "running": running,
            "stopped": stopped,
            "body_state": bstate,
            "pid": hb_pid if running else None,
            "heartbeat_pid": hb_pid,
            "heartbeat_pid_alive": hb_alive,
            "heartbeat_at": hb.get("at") if isinstance(hb, dict) else None,
            "supervised_pid": sup_pid,
            "supervised_alive": sup_alive,
            "signing_enabled": ks["signing_enabled"],
            "signing_status": ks["signing_status"],
            "key_loaded": ks["key_loaded"],
            "key_enrolled": ks["key_enrolled"],
            "founder_key_id": ks["key_id"],
            "enrolled_founder_count": ks["enrolled_founder_count"],
            "signing_error": ks["error"],
            "quality_floor": self.quality_floor,
            "body_id": st.get("body_id"),
            "body_dir": str(self.body_dir),
            "state_dir": str(self.body_dir),
            "stop_file_present": self.layout.stop_file.exists(),
            "enterprise_organs": list(sleep_compute.ENTERPRISE_ORGANS),
            "grading_summary": desk["summary"],
            "staging_pending_count": staging_pending,
            "organ_stage_count": len(stages),
            "last_stop": self.last_stop or st.get("last_stop"),
            "last_dry_run_ok": self.last_dry_run.get("ok") if self.last_dry_run else None,
            "last_sleep_cycle_id": self.last_sleep_cycle.get("cycle_id") if self.last_sleep_cycle else None,
            "proposal_count": len(staging["proposals"]),
            "chain_verified": sec.get("chain_verified"),
        }

    def set_quality_floor(self, quality_floor: Any) -> dict[str, Any]:
        key = self._require_enrolled_founder_key()
        q = _validate_quality_floor_strict(quality_floor)
        with self.lock:
            signed_rec = self._save_signed_config(key, q)
            self.quality_floor = q
        return {
            "quality_floor": self.quality_floor,
            "min_quality_floor": _MIN_QUALITY_FLOOR,
            "signed": True,
            "founder_key_id": signed_rec["founder_key_id"],
            "canonical_sha256": signed_rec["canonical_sha256"],
            "signature_ed25519_hex": signed_rec["signature_ed25519_hex"],
            "note": "Ed25519-signed local app quality floor record (does not modify Kernel constitution)",
            "live": False,
        }

    def _validate_inbox_archive_paths(self) -> Path:
        """Reject symlinked or non-directory inbox and superseded-by-resume archive leaf paths."""
        if self.layout.inbox.is_symlink():
            raise GregAppError(
                HTTPStatus.CONFLICT,
                "Refusing to archive BODY_STOP from symlinked inbox directory",
                payload={"stopped": True, "resumed": False},
            )
        if self.layout.inbox.exists() and not self.layout.inbox.is_dir():
            raise GregAppError(
                HTTPStatus.CONFLICT,
                "Refusing to archive BODY_STOP: inbox exists and is not a directory",
                payload={"stopped": True, "resumed": False},
            )
        superseded_dir = self.layout.inbox / "superseded-by-resume"
        if superseded_dir.is_symlink():
            raise GregAppError(
                HTTPStatus.CONFLICT,
                "Refusing to archive BODY_STOP into symlinked superseded-by-resume directory",
                payload={"stopped": True, "resumed": False},
            )
        if superseded_dir.exists() and not superseded_dir.is_dir():
            raise GregAppError(
                HTTPStatus.CONFLICT,
                "Refusing to archive BODY_STOP: inbox/superseded-by-resume exists and is not a directory",
                payload={"stopped": True, "resumed": False},
            )
        return superseded_dir

    def _supersede_older_body_stops(
        self,
        *,
        resume_path: Path,
        resume_env: dict[str, Any],
        body_id: str,
        enrolled: dict[str, str],
        devices: dict[str, dict[str, Any]],
        spent: set[str],
    ) -> list[str]:
        """Archive verified unconsumed ``BODY_STOP`` envelopes older than ``resume_env`` without deleting them."""
        from greg.founder import FounderAuthError, FounderVerifier, instant

        superseded_dir = self._validate_inbox_archive_paths()
        if not self.layout.inbox.is_dir():
            return []
        resume_issued = instant(resume_env["issued_at"])
        resume_digest = sha256_json(resume_env)
        resume_key_id = resume_env.get("founder_key_id")
        now_dt = self._now()
        now_iso = now_dt.isoformat().replace("+00:00", "Z")
        verifier = FounderVerifier(
            body_id=body_id,
            enrolled=enrolled,
            seen_nonce=lambda nonce: nonce in spent,
            devices=devices,
        )
        resume_resolved = resume_path.resolve()
        moved: list[str] = []
        for path in sorted(self.layout.inbox.glob("*.json")):
            if path.is_symlink() or not path.is_file():
                continue
            if path.resolve() == resume_resolved:
                continue
            try:
                raw = path.read_bytes()
                env = json.loads(raw.decode("utf-8"))
            except (OSError, UnicodeDecodeError, ValueError, RecursionError):
                continue
            if not isinstance(env, dict) or env.get("kind") != "BODY_STOP":
                continue
            issued_raw = env.get("issued_at")
            if not isinstance(issued_raw, str):
                continue
            try:
                stop_issued = instant(issued_raw)
            except (ValueError, TypeError):
                continue
            # Never touch newer BODY_STOP commands (they must still halt greg run).
            if stop_issued > resume_issued:
                continue
            # Only archive genuine verifiable BODY_STOP envelopes; forged/expired ones remain for greg run to reject.
            try:
                verified_env = verifier.verify(env, now=now_dt)
            except (FounderAuthError, ValueError, KeyError, TypeError):
                continue
            superseded_dir.mkdir(parents=True, exist_ok=True)
            target = superseded_dir / path.name
            if target.exists() or target.is_symlink():
                target = superseded_dir / f"{path.stem}.{secrets.token_hex(4)}{path.suffix}"
            shutil.move(str(path), str(target))
            audit_path = target.with_name(f"{target.name}.audit.json")
            _atomic_write_json(
                audit_path,
                {
                    "action": "SUPERSEDED_BY_AUTHORIZED_FOUNDER_RESUME",
                    "original_file": path.name,
                    "archived_as": f"inbox/superseded-by-resume/{target.name}",
                    "original_sha256": f"sha256:{hashlib.sha256(raw).hexdigest()}",
                    "stop_envelope_digest": sha256_json(verified_env),
                    "stop_kind": "BODY_STOP",
                    "stop_issued_at": issued_raw,
                    "stop_nonce": verified_env.get("nonce"),
                    "stop_key_id": verified_env.get("founder_key_id"),
                    "superseded_by_resume_file": resume_path.name,
                    "superseded_by_resume_digest": resume_digest,
                    "superseded_by_resume_issued_at": resume_env["issued_at"],
                    "superseded_by_founder_key_id": resume_key_id,
                    "superseded_at": now_iso,
                },
            )
            moved.append(f"inbox/superseded-by-resume/{target.name}")
        return moved

    def _authorize_and_prepare_resume(self) -> list[str]:
        """Authorize founder resume, queue signed ``BODY_RESUME``, archive older ``BODY_STOP``s, and clear STOP."""
        key = self._require_key()
        from greg.founder import public_bytes

        try:
            key_pub_hex = public_bytes(key.public_key()).hex()
        except Exception as exc:
            raise GregAppError(
                HTTPStatus.FORBIDDEN,
                f"invalid founder --key: {type(exc).__name__}: {exc}",
                payload={"stopped": True, "resumed": False},
            ) from exc

        with self._stop_lock:
            if not self.is_stopped():
                return []
            # Snapshot exact pre-existing STOP file identity BEFORE auth/archive so a concurrent STOP is never unlinked.
            stop_snapshot = _snapshot_stop_file(self.layout.stop_file)
            if self.layout.config.is_symlink():
                raise GregAppError(
                    HTTPStatus.FORBIDDEN,
                    "Body config is a symlink; refusing to verify founder enrollment for resume",
                    payload={"stopped": True, "resumed": False},
                )
            if self.layout.ledger.is_symlink():
                raise GregAppError(
                    HTTPStatus.FORBIDDEN,
                    "Body ledger is a symlink; refusing to verify founder enrollment for resume",
                    payload={"stopped": True, "resumed": False},
                )
            if not self.layout.config.exists() and not self.layout.ledger.exists():
                raise GregAppError(
                    HTTPStatus.FORBIDDEN,
                    "Body is not initialized; cannot verify founder enrollment for resume (initialize a Body and enroll a founder key, or clear locally with `greg run --clear-stop`)",
                    payload={"stopped": True, "resumed": False},
                )
            if not self.layout.config.is_file():
                raise GregAppError(
                    HTTPStatus.FORBIDDEN,
                    "Body config is missing or invalid; cannot verify founder enrollment for resume",
                    payload={"stopped": True, "resumed": False},
                )
            if not self.layout.ledger.is_file():
                raise GregAppError(
                    HTTPStatus.FORBIDDEN,
                    "Body ledger is missing or invalid; cannot verify founder enrollment for resume (enroll a founder key or clear locally with `greg run --clear-stop`)",
                    payload={"stopped": True, "resumed": False},
                )
            try:
                config = self.layout.read_config()
                body_id = str(config["body_id"])
                with observe(self.body_dir, actor="spiffe://uniimente.internal/greg/app-resume") as journal:
                    enrolled = founder_keys(journal)
                    devices = device_delegations(journal)
                    spent = consumed_nonces(journal)
            except Exception as exc:
                raise GregAppError(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    f"failed to inspect enrolled founder keys before resume: {type(exc).__name__}: {exc}",
                    payload={"stopped": True, "resumed": False},
                ) from exc
            if not enrolled:
                raise GregAppError(
                    HTTPStatus.FORBIDDEN,
                    "no founder key is enrolled for this Body; enroll a founder key before resuming (or clear locally with `greg run --clear-stop`)",
                    payload={"stopped": True, "resumed": False},
                )
            if key_pub_hex not in enrolled.values():
                raise GregAppError(
                    HTTPStatus.FORBIDDEN,
                    "configured --key is not enrolled as an active founder key for this Body",
                    payload={"stopped": True, "resumed": False},
                )
            # Pre-validate inbox and archive leaf paths BEFORE writing any signed BODY_RESUME envelope.
            self._validate_inbox_archive_paths()
            try:
                resume_path = send_signed(self.body_dir, key, "BODY_RESUME", {})
            except Exception as exc:
                raise GregAppError(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    f"failed to submit signed BODY_RESUME: {type(exc).__name__}: {exc}",
                    payload={"stopped": True, "resumed": False},
                ) from exc
            try:
                resume_env = json.loads(resume_path.read_text(encoding="utf-8"))
                superseded = self._supersede_older_body_stops(
                    resume_path=resume_path,
                    resume_env=resume_env,
                    body_id=body_id,
                    enrolled=enrolled,
                    devices=devices,
                    spent=spent,
                )
            except GregAppError:
                raise
            except Exception as exc:
                raise GregAppError(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    f"failed to archive superseded BODY_STOP envelope before resume: {type(exc).__name__}: {exc}",
                    payload={"stopped": True, "resumed": False},
                ) from exc
            # Only clear STOP state if authorization, BODY_RESUME, and archive succeed AND STOP file is unchanged.
            _unlink_stop_if_unchanged(self.layout.stop_file, stop_snapshot)
            self._stop_state_path.unlink(missing_ok=True)
            self._stopped_event.clear()
            self.last_stop = None
            return superseded

    def turn_on(self, *, quality_floor: Any = None, resume: bool = False) -> dict[str, Any]:
        if type(resume) is not bool:
            raise ValueError("resume must be a boolean")
        key_for_floor = None
        if quality_floor is not None:
            key_for_floor = self._require_enrolled_founder_key()
            q = _validate_quality_floor_strict(quality_floor)
        else:
            q = self.quality_floor

        superseded_stops: list[str] = []
        if self.is_stopped():
            if not resume:
                raise GregAppError(
                    HTTPStatus.CONFLICT,
                    "STOP file or stopped posture is active; pass resume=true with founder --key to restart",
                    payload={"stopped": True, "stop_file": str(self.layout.stop_file)},
                )
            superseded_stops = self._authorize_and_prepare_resume()

        with self.lock:
            if self.is_stopped():
                raise GregAppError(
                    HTTPStatus.CONFLICT,
                    "STOP arrived before greg run started; refusing to launch",
                    payload={"stopped": True, "running": False},
                )
            if not self.layout.ledger.exists() and self.key is not None and not self.layout.config.is_symlink() and not self.layout.ledger.is_symlink():
                self._enroll_loaded_key_if_empty()
            else:
                self._ensure_body_initialized()
            if quality_floor is not None:
                self._save_signed_config(key_for_floor, q)
                self.quality_floor = q

            # Check if an external or already-supervised `greg run` is already live.
            st = self._read_body_status()
            hb = self._read_heartbeat(st)
            if _body_state(st) == "RUNNING" and _greg_run_pid_alive(hb.get("pid") if hb else None, self.body_dir):
                snap = self.status_snapshot()
                snap["pid"] = hb.get("pid")
                if superseded_stops:
                    snap["superseded_body_stops"] = superseded_stops
                return snap

            # Spawn real `python -m greg --home <body_dir> run`.
            log_path = self.app_state_dir / "greg_run.log"
            log_handle = open(log_path, "ab")  # noqa: SIM115 — closed in _close_run_log
            env = dict(os.environ)
            env["GREG_LIVE"] = "false"
            env["LIVE"] = "false"
            try:
                proc = subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "greg",
                        "--home",
                        str(self.body_dir),
                        "run",
                        "--tick-seconds",
                        f"{self.tick_seconds:g}",
                    ],
                    cwd=str(Path(__file__).resolve().parents[2]),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=log_handle,
                    stderr=log_handle,
                    start_new_session=True,
                    close_fds=True,
                )
            except Exception as exc:
                log_handle.close()
                raise GregAppError(
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    f"failed to launch greg run: {type(exc).__name__}: {exc}",
                    payload={"running": False, "confirmed": False},
                ) from exc

            with self._proc_lock:
                self._proc = proc
                self._run_log_handle = log_handle

            deadline = time.monotonic() + self.start_timeout_s
            last_state = "UNKNOWN"
            last_hb_pid = None
            while time.monotonic() < deadline:
                if self.is_stopped():
                    stop_res = self._stop_supervised_proc()
                    not_conf = list(stop_res["surviving_children"])
                    if stop_res["forced_kill"]:
                        not_conf.append("forced_kill_before_body_stop_completed")
                    if not stop_res["exited"]:
                        not_conf.append("supervised_greg_run_still_alive")
                    raise GregAppError(
                        HTTPStatus.CONFLICT,
                        "STOP arrived while starting greg run",
                        payload={
                            "running": False,
                            "stopped": True,
                            "confirmed": stop_res["exited"] and not stop_res["forced_kill"] and not stop_res["surviving_children"],
                            "not_confirmed": not_conf,
                        },
                    )
                if proc.poll() is not None:
                    rc = proc.returncode
                    self._close_run_log()
                    with self._proc_lock:
                        if self._proc is proc:
                            self._proc = None
                    raise GregAppError(
                        HTTPStatus.SERVICE_UNAVAILABLE,
                        f"greg run exited prematurely with code {rc}",
                        payload={"running": False, "confirmed": False, "exit_code": rc},
                    )
                st = self._read_body_status()
                last_state = _body_state(st)
                hb = self._read_heartbeat(st)
                last_hb_pid = hb.get("pid") if isinstance(hb, dict) else None
                if last_state == "RUNNING" and last_hb_pid == proc.pid:
                    snap = self.status_snapshot()
                    snap["pid"] = last_hb_pid
                    snap["confirmed"] = True
                    if superseded_stops:
                        snap["superseded_body_stops"] = superseded_stops
                    return snap
                time.sleep(0.1)

            # Timed out before heartbeat confirmed RUNNING with matching PID; stop cleanly via StopWatch.
            stop_res = self._stop_supervised_proc()
            not_conf = list(stop_res["surviving_children"])
            if stop_res["forced_kill"]:
                not_conf.append("forced_kill_before_body_stop_completed")
            if not stop_res["exited"]:
                not_conf.append("supervised_greg_run_still_alive")
            raise GregAppError(
                HTTPStatus.SERVICE_UNAVAILABLE,
                f"greg run did not report RUNNING heartbeat for pid {proc.pid} within {self.start_timeout_s:g}s (last state={last_state}, hb_pid={last_hb_pid})",
                payload={
                    "running": False,
                    "confirmed": False,
                    "body_state": last_state,
                    "heartbeat_pid": last_hb_pid,
                    "not_confirmed": not_conf,
                },
            )

    def master_stop(self) -> tuple[int, dict[str, Any]]:
        """Lock-free priority STOP. Never acquires ``self.lock``.

        Writes ``STOP`` FIRST before any ledger/status read, signals any supervised
        process immediately, monitors ``heartbeat.json`` + ``/proc`` in O(1), and
        reads full Body status only after exit (or deadline) to confirm the Body's
        own STOP enforcement record. Returns ``confirmed=True`` ONLY if the Body
        exited cleanly, confirmed stopped, and no snapshotted descendant children
        remain alive.
        """
        started = time.monotonic()
        self._stopped_event.set()
        with self._stop_lock:
            now_iso = self._now().isoformat().replace("+00:00", "Z")
            stop_payload = {
                "reason": "Turnkey App Master STOP",
                "at": now_iso,
                "via": "greg.app",
                "clear_with": "authorize resume with founder --key (or: greg run --clear-stop)",
            }
            _atomic_write_text(self.layout.stop_file, json.dumps(stop_payload, indent=2, sort_keys=True) + "\n")

            hb_before = self._read_heartbeat_file()
            hb_pid_before = hb_before.get("pid") if isinstance(hb_before, dict) else None
            hb_state_before = str(hb_before.get("state") or "UNKNOWN") if isinstance(hb_before, dict) else "NEVER_STARTED"
            sup_was_alive, sup_pid_before = self._is_supervised_alive()
            ext_hb_alive_before = _greg_run_pid_alive(hb_pid_before, self.body_dir, heartbeat_pid=hb_pid_before)
            ext_was_running = ext_hb_alive_before and (hb_pid_before != sup_pid_before)
            was_running = sup_was_alive or ext_hb_alive_before
            seen_desc: dict[tuple[int, str], str] = {}
            if sup_pid_before is not None:
                seen_desc.update(_collect_descendants(sup_pid_before))
            if ext_was_running and hb_pid_before is not None:
                seen_desc.update(_collect_descendants(hb_pid_before))

            stop_res = self._stop_supervised_proc()
            supervised_rc = stop_res["rc"]
            supervised_exited = bool(stop_res["exited"])
            forced_kill = bool(stop_res["forced_kill"])

            verify_budget = max(self.stop_verify_timeout_s, self.stop_grace_s if was_running and not sup_was_alive else 0.0)
            deadline = time.monotonic() + verify_budget
            hb_pid = hb_pid_before
            hb_alive = ext_hb_alive_before
            hb_state = hb_state_before
            while True:
                if ext_was_running and hb_pid_before is not None:
                    seen_desc.update(_collect_descendants(hb_pid_before))
                hb = self._read_heartbeat_file()
                if hb is not None:
                    hb_state = str(hb.get("state") or "UNKNOWN")
                    hb_pid = hb.get("pid")
                else:
                    hb_state = "NEVER_STARTED" if not self.layout.config.exists() else "UNKNOWN"
                    hb_pid = None
                hb_alive = _greg_run_pid_alive(hb_pid, self.body_dir, heartbeat_pid=hb_pid)
                if not was_running:
                    if not hb_alive:
                        break
                elif forced_kill:
                    break
                elif hb_state == "STOPPED" and not hb_alive:
                    break
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.1)

            signed_stop_sent = False
            if self.key is not None and self.layout.config.is_file() and self.layout.ledger.is_file():
                try:
                    if self._key_status()["key_enrolled"]:
                        send_signed(self.body_dir, self.key, "BODY_STOP", {})
                        signed_stop_sent = True
                except Exception:
                    signed_stop_sent = False

            st = self._read_body_status()
            bstate = _body_state(st)
            hb_st = self._read_heartbeat(st)
            if isinstance(hb_st, dict):
                hb_pid = hb_st.get("pid")
                hb_alive = _greg_run_pid_alive(hb_pid, self.body_dir, heartbeat_pid=hb_pid)
            if ext_was_running and _greg_run_pid_alive(hb_pid_before, self.body_dir, heartbeat_pid=hb_pid_before):
                hb_alive = True
                if hb_pid is None:
                    hb_pid = hb_pid_before
            raw_ls = st.get("last_stop")
            body_last_stop = raw_ls if isinstance(raw_ls, dict) else None
            if not was_running:
                body_confirmed = (bstate != "RUNNING") and (not hb_alive)
            elif forced_kill or hb_alive:
                body_confirmed = False
            elif (
                bstate == "STOPPED"
                and body_last_stop is not None
                and body_last_stop.get("confirmed") is not None
            ):
                body_confirmed = bool(body_last_stop.get("confirmed") is True)
            else:
                body_confirmed = False

            surviving_children = sorted(set(stop_res["surviving_children"]) | set(_alive_snapshots(seen_desc)))
            elapsed = round(time.monotonic() - started, 4)
            not_confirmed: list[str] = []
            if forced_kill:
                not_confirmed.append("forced_kill_before_body_stop_completed")
            if not supervised_exited:
                not_confirmed.append("supervised_greg_run_still_alive")
            for child_desc in surviving_children:
                not_confirmed.append(child_desc)
            if was_running and not body_confirmed:
                if body_last_stop is not None and isinstance(body_last_stop.get("not_confirmed"), list) and body_last_stop["not_confirmed"]:
                    for item in body_last_stop["not_confirmed"]:
                        s_item = str(item)
                        if s_item not in not_confirmed:
                            not_confirmed.append(s_item)
                elif not forced_kill:
                    not_confirmed.append(f"body_stop_not_confirmed_state_{bstate}_pid_{hb_pid}")
                if hb_alive:
                    alive_tag = f"body_heartbeat_still_{bstate}_pid_{hb_pid}"
                    if alive_tag not in not_confirmed:
                        not_confirmed.append(alive_tag)
            elif not was_running and not body_confirmed:
                not_confirmed.append(f"body_heartbeat_still_{bstate}_pid_{hb_pid}")
            confirmed = supervised_exited and (not forced_kill) and body_confirmed and (not surviving_children)

            record = {
                "stopped": True,
                "confirmed": confirmed,
                "live": False,
                "at": now_iso,
                "body_state": bstate,
                "heartbeat_pid": hb_pid,
                "heartbeat_pid_alive": hb_alive,
                "supervised_exit_code": supervised_rc,
                "forced_kill": forced_kill,
                "surviving_children": surviving_children,
                "signed_stop_sent": signed_stop_sent,
                "stop_file": str(self.layout.stop_file),
                "seconds": elapsed,
                "not_confirmed": not_confirmed,
                "enforcement": {
                    "confirmed": confirmed,
                    "seconds": elapsed,
                    "not_confirmed": not_confirmed,
                },
            }
            self.last_stop = record
            _atomic_write_json(self._stop_state_path, record)
            if not confirmed:
                return HTTPStatus.SERVICE_UNAVAILABLE, {
                    **record,
                    "error": "STOP not confirmed; " + (", ".join(not_confirmed) or "Body did not confirm stopped"),
                }
            return HTTPStatus.OK, record

    def run_dry_run(self) -> dict[str, Any]:
        self._require_not_stopped()
        with self.lock:
            self._require_not_stopped()
            receipt = lab.run_whole_organism_dry_run(
                self.app_state_dir / "last_dry_run",
                quality_floor=self.quality_floor,
                now=self._now(),
            )
            self.last_dry_run = receipt
            return receipt

    def run_sleep(self, *, query: str = "autonomy metabolism bridge stop") -> dict[str, Any]:
        self._require_not_stopped()
        with self.lock:
            self._require_not_stopped()
            if self.layout.ledger.exists():
                with observe(self.body_dir, actor="spiffe://uniimente.internal/greg/app-sleep") as journal:
                    res = sleep_compute.run_sleep_cycle(
                        journal=journal,
                        query=query,
                        queue_briefs=False,
                        max_briefs=3,
                        now=self._now(),
                        live=False,
                        record_event=False,
                    )
            else:
                res = sleep_compute.run_sleep_cycle(
                    journal=None,
                    query=query,
                    queue_briefs=False,
                    max_briefs=3,
                    now=self._now(),
                    live=False,
                    record_event=False,
                )
            data = res.to_dict()
            # Deduplicate and cap app-side dry-run staging briefs at MAX_PENDING_SLEEP_BRIEFS (never signable).
            staging = self._load_staging()
            seen_hashes = {b.get("content_hash") for b in staging["sleep_briefs"]}
            pending_count = sum(1 for b in staging["sleep_briefs"] if b.get("status") == "pending")
            added = []
            for entry in data.get("candidate_briefs", []):
                ch = entry.get("content_hash")
                if ch in seen_hashes or pending_count >= sleep_compute.MAX_PENDING_SLEEP_BRIEFS:
                    continue
                staged = {
                    **entry,
                    "status": "pending",
                    "held_out": False,
                    "source": "app_dry_run_staging",
                    "signable": False,
                    "cycle_id": data["cycle_id"],
                }
                staging["sleep_briefs"].append(staged)
                seen_hashes.add(ch)
                pending_count += 1
                added.append(staged)
            self._save_staging(staging)
            data["staged_briefs_added"] = len(added)
            data["staged_briefs_pending"] = pending_count
            self.last_sleep_cycle = data
            return data

    def grading_queue(self, *, organ: str | None = None) -> dict[str, Any]:
        if self.layout.ledger.exists():
            with observe(self.body_dir, actor="spiffe://uniimente.internal/greg/app-grading-reader") as journal:
                desk = grading.desk_snapshot(journal, organ=organ)
        else:
            desk = {
                "summary": {"pending": 0, "graded": 0, "drift_alerts": 0},
                "pending": [],
                "graded": [],
                "drift_alerts": [],
                "graduations": [],
                "quality_floor": self.quality_floor,
            }
        staging = self._load_staging()
        ks = self._key_status()
        desk["signing_enabled"] = ks["signing_enabled"]
        desk["signing_status"] = ks["signing_status"]
        desk["key_loaded"] = ks["key_loaded"]
        desk["key_enrolled"] = ks["key_enrolled"]
        desk["signing_error"] = ks["error"]
        desk["staging_items"] = [
            b for b in staging["sleep_briefs"] if organ is None or b.get("organ") == organ
        ] + [
            {
                "item_id": p["cell_id"],
                "organ": p["organ_id"],
                "summary": f"[Staging Proposal {p['status']}] {p['signal']['title']}",
                "status": p["status"],
                "source": "app_dry_run_staging",
                "signable": False,
                "held_out": False,
            }
            for p in staging["proposals"]
            if organ is None or p.get("organ_id") == organ
        ]
        return desk

    def submit_verdict(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Submit a founder-signed ``CRITIQUE`` envelope via ``send_signed()`` (mirrors console.py)."""
        key = self._require_enrolled_founder_key()
        if not self.layout.config.exists() or not self.layout.ledger.exists():
            raise GregAppError(HTTPStatus.CONFLICT, "Body ledger is not initialized yet; run Turn On first")
        item_id = str(payload.get("item_id") or "").strip()
        if not item_id:
            raise ValueError("item_id is required")
        verdict = str(payload.get("verdict") or "").strip()
        if verdict not in ("approve", "approve_with_edits", "reject"):
            raise ValueError("verdict must be approve, approve_with_edits, or reject")
        reason = str(payload.get("reason") or "").strip()
        edits = str(payload.get("edits") or "").strip()
        if verdict == "reject" and not reason:
            raise ValueError("reject requires a non-empty reason")

        with observe(self.body_dir, actor="spiffe://uniimente.internal/greg/app-grading-reader") as journal:
            item_ev = next((e for e in journal.replay(grading.ITEM_EVENT) if e.payload.get("item_id") == item_id), None)
            if item_ev is None:
                raise ValueError(f"unknown Body grading item {item_id!r} (only Body ledger items can be signed)")
            if verdict != "reject" and grading._has_verified_founder_grade(journal, item_id):
                raise ValueError(f"item {item_id!r} has already been graded")
            if verdict == "approve":
                crit_verdict = "accept"
                text = reason[:4000] or "approved in GREG Turnkey App"
            elif verdict == "reject":
                crit_verdict = "reject"
                text = reason[:4000]
            else:
                crit_verdict = "note"
                suffix = json.dumps({"reason": reason[:1000], "edits": edits[:2000]}, ensure_ascii=False)
                if len(suffix) > grading.MAX_EDIT_TEXT_LEN:
                    raise ValueError(f"approve_with_edits payload exceeds {grading.MAX_EDIT_TEXT_LEN} characters")
                text = grading.APPROVE_WITH_EDITS_PREFIX + suffix
            grading.validate_signed_critique(
                journal,
                target_event_id=item_ev.event_id,
                verdict=crit_verdict,
                evidence_type="founder_judgment",
                text=text,
                principal="founder",
            )
        target = send_signed(
            self.body_dir,
            key,
            "CRITIQUE",
            {
                "target_event_id": item_ev.event_id,
                "verdict": crit_verdict,
                "evidence_type": "founder_judgment",
                "text": text,
            },
        )
        return {
            "submitted": True,
            "signed": True,
            "kind": "CRITIQUE",
            "item_id": item_id,
            "verdict": verdict,
            "envelope_file": target.name,
            "live": False,
        }

    def submit_graduation(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Submit a founder-signed ``AUTONOMY_GRADUATE`` envelope via ``send_signed()``."""
        key = self._require_enrolled_founder_key()
        if not self.layout.config.exists() or not self.layout.ledger.exists():
            raise GregAppError(HTTPStatus.CONFLICT, "Body ledger is not initialized yet")
        if "quality_floor" not in payload:
            raise ValueError("quality_floor is required for AUTONOMY_GRADUATE")
        _validate_quality_floor_strict(payload["quality_floor"])
        from greg import autonomy as _grad_mod
        with observe(self.body_dir, actor="spiffe://uniimente.internal/greg/app-grad-reader") as journal:
            _grad_mod.validate_graduation(payload, journal=journal)
        target = send_signed(self.body_dir, key, "AUTONOMY_GRADUATE", payload)
        return {
            "submitted": True,
            "signed": True,
            "kind": "AUTONOMY_GRADUATE",
            "envelope_file": target.name,
            "live": False,
        }

    def metabolism_snapshot(self) -> dict[str, Any]:
        now_iso = self._now().isoformat().replace("+00:00", "Z")
        real_ledger = _load_real_treasury_summary(self.body_dir)
        has_proven = bool(real_ledger and real_ledger.get("has_proven_revenue") is True)
        if has_proven:
            data_source = "BODY_LEDGER"
            is_sample = False
        else:
            data_source = _SYNTHETIC_SOURCE
            is_sample = True
        decisions = [
            sleep_compute._decision_to_dict(evaluate_organ(m, evaluated_at=now_iso), is_sample=True)
            for m in sleep_compute.DEFAULT_DRY_RUN_METRICS
        ]
        alloc = allocate_regenerative(
            "1000.00",
            requirements={"hard_survival_bills": "100.00"},
            payment_proven=False,
            evaluated_at=now_iso,
        )
        return {
            "live": False,
            "data_source": data_source,
            "is_sample": is_sample,
            "payment_proven": has_proven,
            "warning": "SYNTHETIC DRY-RUN SEED — NOT SETTLED REVENUE" if (is_sample or not has_proven) else None,
            "ledger_treasury": real_ledger,
            "organs": decisions,
            "waterfall": {
                "data_source": _SYNTHETIC_SOURCE,
                "is_sample": True,
                "payment_proven": False,
                "surplus_usd": str(alloc.surplus_usd),
                "allocated": {k: str(v) for k, v in alloc.allocated.items()},
                "held_tiers": dict(alloc.held_tiers),
                "unfunded_below": list(alloc.unfunded_below),
            },
        }

    def tools_snapshot(self) -> dict[str, Any]:
        manifests = tool_registry.validate_all_manifests()
        health = tool_registry.healthcheck_all()
        adapters = [
            {
                "tool_id": tid,
                "ok": bool(health.get(tid, {}).get("ok")),
                "status": health.get(tid, {}).get("status"),
                "mode": manifests[tid].get("consequence_class", "dry_run"),
                "dry_run_default": manifests[tid].get("dry_run_default", True),
                "license_boundary": manifests[tid].get("license_boundary"),
                "license": manifests[tid].get("license_boundary"),
                "detail": health.get(tid, {}),
            }
            for tid in sorted(manifests)
        ]
        ri = ResearchInAdapter()
        ri_manifest = ri.manifest()
        ri_health = ri.healthcheck()
        adapters.append(
            {
                "tool_id": "research_in",
                "ok": bool(ri_health.get("ok")),
                "status": ri_health.get("status"),
                "mode": ri_manifest.get("consequence_class", "read_only"),
                "dry_run_default": ri_manifest.get("dry_run_default", True),
                "license_boundary": ri_manifest.get("license_boundary"),
                "license": ri_manifest.get("license_boundary"),
                "detail": ri_health,
            }
        )
        return {"live": False, "adapters": adapters}

    def confinement_probe(self) -> dict[str, Any]:
        return _probe_confinement()

    def propose_cell(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._require_not_stopped()
        with self.lock:
            self._require_not_stopped()
            signal_obj = funnel_morphogenesis.build_signal_from_dict(payload)
            rejected_fps: set[str] = set(self._load_staging().get("rejected_fingerprints") or [])
            if self.layout.ledger.exists():
                with observe(self.body_dir, actor="spiffe://uniimente.internal/greg/app-morph") as journal:
                    rejected_fps |= funnel_morphogenesis.rejected_proposal_fingerprints(journal)
            fp = funnel_morphogenesis.proposal_fingerprint(signal_obj)
            revision_evidence = str(payload.get("revision_evidence") or "").strip()
            if fp in rejected_fps:
                prior_records: list[dict[str, Any]] = []
                if self.layout.ledger.exists():
                    with observe(self.body_dir, actor="spiffe://uniimente.internal/greg/app-morph") as journal:
                        prior_records = funnel_morphogenesis._prior_rejected_records(journal, fp)
                revision_evidence = funnel_morphogenesis.validate_revision_evidence(
                    revision_evidence,
                    signal_obj,
                    prior_records=prior_records,
                )
            prop = funnel_morphogenesis.propose_venture_cell(
                signal_obj,
                journal=None,
                now=self._now(),
                held_out=False,
                live=False,
                rejected_fingerprints=rejected_fps,
                revision_evidence=revision_evidence,
            )
            prop["source"] = "app_dry_run_staging"
            prop["signable"] = False
            staging = self._load_staging()
            staging["proposals"].append(prop)
            self._save_staging(staging)
            return prop


def _build_handler(state: GregAppState) -> type[BaseHTTPRequestHandler]:
    class GregAppHandler(BaseHTTPRequestHandler):
        server_version = "GREG-Turnkey-App/1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _allowed_hosts(self) -> set[str]:
            port = self.server.server_address[1]
            return {
                f"127.0.0.1:{port}",
                f"localhost:{port}",
                f"[::1]:{port}",
                *state.allow_hosts,
            }

        def _host_ok(self) -> bool:
            raw = (self.headers.get("Host") or "").strip().lower()
            if not raw:
                return False
            allowed = self._allowed_hosts()
            if raw in allowed:
                return True
            host_only = raw.rsplit(":", 1)[0] if not raw.startswith("[") else raw.split("]", 1)[0] + "]"
            return host_only in state.allow_hosts

        def _owner_authenticated(self) -> bool:
            cookie_hdr = self.headers.get("Cookie", "")
            if not cookie_hdr:
                return False
            try:
                cookies = SimpleCookie(cookie_hdr)
            except CookieError:
                return False
            morsel = cookies.get(_OWNER_COOKIE)
            if morsel is None:
                return False
            return secrets.compare_digest(morsel.value.encode("utf-8"), state._session.encode("utf-8"))

        def _write_raw(self, code: int, body: bytes, content_type: str, *, extra_headers: dict[str, str] | None = None) -> None:
            try:
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "same-origin")
                if extra_headers:
                    for k, v in extra_headers.items():
                        self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, OSError):
                return

        def _send_json(self, code: int, payload: dict[str, Any], *, extra_headers: dict[str, str] | None = None) -> None:
            raw = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
            self._write_raw(code, raw, "application/json; charset=utf-8", extra_headers=extra_headers)

        def _send_html(self) -> None:
            html_text = _UI_PATH.read_text(encoding="utf-8").replace(_CSRF_PLACEHOLDER, state.csrf_token)
            raw = html_text.encode("utf-8")
            self._write_raw(
                HTTPStatus.OK,
                raw,
                "text/html; charset=utf-8",
                extra_headers={
                    "Content-Security-Policy": (
                        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                        "style-src 'self' 'unsafe-inline'; connect-src 'self'; "
                        "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
                    )
                },
            )

        def _check_origin_and_csrf(self) -> str | None:
            origin = self.headers.get("Origin")
            sec_fetch = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
            if origin is not None:
                origin_s = origin.strip()
                if origin_s == "null":
                    return "opaque Origin: null refused"
                else:
                    parsed = urlsplit(origin_s)
                    if parsed.scheme not in _ALLOWED_ORIGIN_SCHEMES or not parsed.netloc:
                        return "invalid Origin header"
                    if parsed.netloc.lower() not in self._allowed_hosts():
                        host_only = parsed.hostname.lower() if parsed.hostname else ""
                        if host_only not in state.allow_hosts:
                            return "cross-origin POST refused"
            elif sec_fetch and sec_fetch not in ("same-origin", "none"):
                return "cross-site Sec-Fetch-Site refused"

            token = self.headers.get("X-GREG-CSRF", "")
            if not token or not secrets.compare_digest(token.encode("utf-8"), state.csrf_token.encode("utf-8")):
                return "missing or invalid X-GREG-CSRF token"
            return None

        def _read_json(self) -> dict[str, Any]:
            length_raw = self.headers.get("Content-Length")
            if length_raw is None:
                return {}
            try:
                length = int(length_raw.strip())
            except ValueError as exc:
                raise GregAppError(HTTPStatus.BAD_REQUEST, "invalid Content-Length") from exc
            if length < 0:
                raise GregAppError(HTTPStatus.BAD_REQUEST, "negative Content-Length")
            if length > _MAX_BODY_BYTES:
                raise GregAppError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "request body exceeds maximum size")
            if length == 0:
                return {}
            data = self.rfile.read(length)
            if len(data) != length:
                raise GregAppError(HTTPStatus.BAD_REQUEST, "incomplete request body")
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise GregAppError(HTTPStatus.BAD_REQUEST, "invalid UTF-8 in request body") from exc
            try:
                parsed = json.loads(text, parse_constant=_reject_non_finite)
            except (json.JSONDecodeError, ValueError) as exc:
                raise GregAppError(HTTPStatus.BAD_REQUEST, f"invalid JSON: {exc}") from exc
            if not isinstance(parsed, dict):
                raise GregAppError(HTTPStatus.BAD_REQUEST, "JSON body must be an object")
            return parsed

        def _route_owner_prefix(self, path: str) -> tuple[bool, str]:
            if path.startswith(state.owner_path):
                return True, "/" + path[len(state.owner_path):]
            return False, path

        def _reject_method(self) -> None:
            self._send_json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "method not allowed"})

        def do_PUT(self) -> None:  # noqa: N802
            self._reject_method()

        def do_DELETE(self) -> None:  # noqa: N802
            self._reject_method()

        def do_PATCH(self) -> None:  # noqa: N802
            self._reject_method()

        def do_GET(self) -> None:  # noqa: N802
            try:
                if not self._host_ok():
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "forbidden Host header"})
                    return
                parsed = urlsplit(self.path)
                raw_path = parsed.path
                # Unauthenticated minimal healthcheck for Docker HEALTHCHECK (zero secrets/CSRF/state).
                if raw_path == "/api/health":
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "live": False,
                            "service": _APP_SERVICE_ID,
                            "app": "UNIIMENTE / GREG Turnkey App",
                        },
                    )
                    return
                if raw_path == "/manifest.json" or raw_path == state.owner_path + "manifest.json":
                    if _MANIFEST_PATH.is_file():
                        self._write_raw(HTTPStatus.OK, _MANIFEST_PATH.read_bytes(), "application/manifest+json; charset=utf-8")
                    else:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "manifest not found"})
                    return

                is_owner, path = self._route_owner_prefix(raw_path)
                supplied = parse_qs(parsed.query).get("access", [])
                if (is_owner and path == "/" or raw_path == "/") and len(supplied) == 1:
                    if state.bootstrap(supplied[0]):
                        self._write_raw(
                            HTTPStatus.SEE_OTHER,
                            b"",
                            "text/plain; charset=utf-8",
                            extra_headers={
                                "Location": state.owner_path,
                                "Set-Cookie": f"{_OWNER_COOKIE}={state._session}; Path={state.owner_path}; HttpOnly; SameSite=Strict",
                            },
                        )
                        return
                    if self._owner_authenticated():
                        self._write_raw(
                            HTTPStatus.SEE_OTHER,
                            b"",
                            "text/plain; charset=utf-8",
                            extra_headers={"Location": state.owner_path},
                        )
                        return
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "invalid or already-used bootstrap token"})
                    return

                if not is_owner or not self._owner_authenticated():
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "owner authentication required; open printed bootstrap URL"})
                    return

                if path in ("/", "/index.html"):
                    self._send_html()
                elif path == "/api/status":
                    self._send_json(HTTPStatus.OK, state.status_snapshot())
                elif path == "/api/grading/queue":
                    organ_q = parse_qs(parsed.query).get("organ", [None])[0]
                    self._send_json(HTTPStatus.OK, state.grading_queue(organ=organ_q))
                elif path == "/api/metabolism":
                    self._send_json(HTTPStatus.OK, state.metabolism_snapshot())
                elif path == "/api/tools":
                    self._send_json(HTTPStatus.OK, state.tools_snapshot())
                elif path == "/api/confinement-probe":
                    self._send_json(HTTPStatus.OK, state.confinement_probe())
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"unknown route: {path}"})
            except GregAppError as exc:
                self._send_json(exc.status, {"error": str(exc), **exc.payload})
            except Exception:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "internal server error"})

        def do_POST(self) -> None:  # noqa: N802
            try:
                if not self._host_ok():
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "forbidden Host header"})
                    return
                parsed = urlsplit(self.path)
                is_owner, path = self._route_owner_prefix(parsed.path)
                if not is_owner or not self._owner_authenticated():
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "owner authentication required"})
                    return
                err = self._check_origin_and_csrf()
                if err:
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": err})
                    return
                body = self._read_json()
                if path == "/api/turn-on":
                    qf = body.get("quality_floor")
                    raw_resume = body.get("resume", False)
                    if type(raw_resume) is not bool:
                        raise ValueError("resume must be a boolean")
                    self._send_json(HTTPStatus.OK, state.turn_on(quality_floor=qf, resume=raw_resume))
                elif path == "/api/stop":
                    code, rec = state.master_stop()
                    self._send_json(code, rec)
                elif path == "/api/quality-floor":
                    self._send_json(HTTPStatus.OK, state.set_quality_floor(body.get("quality_floor")))
                elif path == "/api/dry-run":
                    self._send_json(HTTPStatus.OK, state.run_dry_run())
                elif path == "/api/sleep-cycle":
                    query = str(body.get("query") or "autonomy metabolism bridge stop")
                    self._send_json(HTTPStatus.OK, state.run_sleep(query=query))
                elif path == "/api/grading/verdict":
                    self._send_json(HTTPStatus.OK, state.submit_verdict(body))
                elif path == "/api/grading/graduate":
                    self._send_json(HTTPStatus.OK, state.submit_graduation(body))
                elif path == "/api/morphogenesis/propose":
                    self._send_json(HTTPStatus.OK, state.propose_cell(body))
                elif path == "/api/setup/init":
                    confirm = body.get("confirm_first_founder", False)
                    if type(confirm) is not bool:
                        raise ValueError("confirm_first_founder must be a boolean")
                    self._send_json(HTTPStatus.OK, state.setup_init(confirm_first_founder=confirm))
                elif path == "/api/setup/seed-desk":
                    self._send_json(HTTPStatus.OK, state.seed_desk())
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"unknown route: {path}"})
            except GregAppError as exc:
                self._send_json(exc.status, {"error": str(exc), **exc.payload})
            except PermissionError as exc:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
            except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "internal server error"})

    return GregAppHandler


def create_app_server(
    state_dir: Path | None = None,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    quality_floor: float = 0.85,
    body_dir: Path | None = None,
    app_state_dir: Path | None = None,
    key: Any = None,
    allow_hosts: tuple[str, ...] | list[str] = (),
    tick_seconds: float = 2.0,
    start_timeout_s: float = 15.0,
    stop_grace_s: float = float(LIMIT_SECONDS),
    stop_verify_timeout_s: float = 15.0,
) -> tuple[ThreadingHTTPServer, GregAppState]:
    """Create a hardened ``ThreadingHTTPServer`` fronting a real GREG Body (``LIVE=false``)."""
    state = GregAppState(
        state_dir,
        body_dir=body_dir,
        app_state_dir=app_state_dir,
        quality_floor=quality_floor,
        key=key,
        allow_hosts=allow_hosts,
        tick_seconds=tick_seconds,
        start_timeout_s=start_timeout_s,
        stop_grace_s=stop_grace_s,
        stop_verify_timeout_s=stop_verify_timeout_s,
    )
    server = ThreadingHTTPServer((host, port), _build_handler(state))
    return server, state
