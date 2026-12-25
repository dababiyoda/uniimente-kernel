"""CLI entry point for the turnkey GREG App (`python -m greg.app`)."""
from __future__ import annotations

import argparse
import getpass
import os
from pathlib import Path
import signal
import sys
import threading

from greg.app.server import create_app_server
from greg.founder import load_founder_key


def _default_body_dir() -> Path:
    env_home = os.environ.get("GREG_HOME") or os.environ.get("GREG_STATE_DIR")
    return Path(env_home).expanduser() if env_home else (Path.home() / ".uniimente" / "greg")


def _load_optional_key(key_path: Path | None, passphrase_env: str | None, no_passphrase: bool):
    if key_path is None:
        return None
    if no_passphrase:
        passphrase: bytes | None = None
    elif passphrase_env:
        raw = os.environ.get(passphrase_env)
        if raw is None:
            raise ValueError(f"environment variable {passphrase_env!r} is not set")
        passphrase = raw.encode("utf-8")
    else:
        passphrase = getpass.getpass("Founder key passphrase (empty for unencrypted): ").encode("utf-8") or None
    return load_founder_key(key_path.expanduser(), passphrase)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="UNIIMENTE / GREG Turnkey App (DRY-RUN, LIVE=false)")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    parser.add_argument(
        "--body-dir",
        "--state-dir",
        dest="body_dir",
        type=Path,
        default=_default_body_dir(),
        help="Real GREG Body directory (default: $GREG_HOME or ~/.uniimente/greg)",
    )
    parser.add_argument("--app-state-dir", type=Path, default=None, help="App staging/log directory")
    parser.add_argument("--key", type=Path, default=None, help="Optional founder Ed25519 private key (read-only when omitted)")
    parser.add_argument("--key-passphrase-env", default=None, help="Env var holding founder key passphrase (never printed)")
    parser.add_argument("--no-passphrase", action="store_true", help="Load an unencrypted founder key (dev/test only)")
    parser.add_argument(
        "--allow-host",
        dest="allow_hosts",
        action="append",
        default=[],
        help="Additional allowed Host header (e.g., Tailscale DNS name); repeatable",
    )
    parser.add_argument("--quality-floor", type=float, default=0.85, help="Initial Founder Quality Floor [0.50..1.00]")
    parser.add_argument("--tick-seconds", type=float, default=2.0, help="Supervised greg run tick interval (seconds)")
    args = parser.parse_args(argv)

    env_allow = [h.strip() for h in os.environ.get("GREG_ALLOW_HOSTS", "").split(",") if h.strip()]
    allow_hosts = [*args.allow_hosts, *env_allow]
    founder_key = _load_optional_key(args.key, args.key_passphrase_env, args.no_passphrase)

    server, state = create_app_server(
        args.body_dir,
        app_state_dir=args.app_state_dir,
        host=args.host,
        port=args.port,
        quality_floor=args.quality_floor,
        key=founder_key,
        allow_hosts=allow_hosts,
        tick_seconds=args.tick_seconds,
    )
    actual_host, actual_port = server.server_address[:2]
    shutdown_started = threading.Event()

    def _trigger_shutdown(signum: int, _frame: object) -> None:
        if shutdown_started.is_set():
            return
        shutdown_started.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _trigger_shutdown)
    signal.signal(signal.SIGINT, _trigger_shutdown)

    mode = "SIGNED" if founder_key is not None else "READ-ONLY (pass --key to sign)"
    print(f"UNIIMENTE / GREG Turnkey App listening on http://{actual_host}:{actual_port}/", flush=True)
    print(f"Owner bootstrap URL (single-use): {state.owner_url(actual_port)}", flush=True)
    print(f"Mode: DRY-RUN (LIVE=false) | Auth: {mode} | Body: {state.body_dir}", flush=True)
    print(f"Healthcheck: http://127.0.0.1:{actual_port}/api/health", flush=True)
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        state.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
