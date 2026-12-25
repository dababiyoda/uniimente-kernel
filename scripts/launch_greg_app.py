#!/usr/bin/env python3
"""Safe launcher for the turnkey GREG App (`python -m greg.app`, LIVE=false)."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request

REPO_ROOT = Path(__file__).resolve().parents[1]
_LIVE_TRUE = frozenset({"1", "true", "yes", "on"})
_EXPECTED_SERVICE = "uniimente-greg-app"


def _check_health(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as resp:
            if resp.status != 200:
                return False
            raw = resp.read(16384)
        data = json.loads(raw.decode("utf-8"))
        return (
            isinstance(data, dict)
            and data.get("ok") is True
            and data.get("live") is False
            and data.get("service") == _EXPECTED_SERVICE
        )
    except (OSError, UnicodeDecodeError, ValueError, urllib.error.URLError):
        return False


def main(argv: list[str] | None = None) -> int:
    for var in ("GREG_LIVE", "LIVE"):
        val = str(os.environ.get(var) or "").strip().lower()
        if val in _LIVE_TRUE:
            print(f"ERROR: refusing {var}={val}; GREG Turnkey App runs dry-run only (LIVE=false).", file=sys.stderr)
            return 2

    parser = argparse.ArgumentParser(description="Launch UNIIMENTE / GREG Turnkey App (LIVE=false)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--body-dir",
        type=Path,
        default=Path(os.environ.get("GREG_HOME") or (Path.home() / ".uniimente" / "greg")).expanduser(),
    )
    parser.add_argument("--key", type=Path, default=None, help="Optional founder Ed25519 key (read-only when omitted)")
    parser.add_argument("--allow-host", action="append", default=[], help="Additional allowed Host header")
    args = parser.parse_args(argv)

    if _check_health(args.port):
        print(f"GREG Turnkey App already healthy at http://127.0.0.1:{args.port}/api/health")
        return 0

    venv_py = Path(os.environ.get("GREG_VENV") or (Path.home() / ".uniimente" / "venv")).expanduser() / "bin" / "python"
    py = str(venv_py) if venv_py.is_file() and os.access(venv_py, os.X_OK) else sys.executable

    cmd = [
        py,
        "-m",
        "greg.app",
        "--host",
        args.host,
        "--port",
        str(args.port),
        "--body-dir",
        str(args.body_dir),
    ]
    if args.key is not None:
        cmd.extend(["--key", str(args.key)])
    for h in args.allow_host:
        cmd.extend(["--allow-host", h])

    env = dict(os.environ)
    env["GREG_LIVE"] = "false"
    env["LIVE"] = "false"
    env["PYTHONPATH"] = str(REPO_ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    os.execve(py, cmd, env)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
