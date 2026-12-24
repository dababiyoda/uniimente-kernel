"""CLI entry point for the turnkey GREG App (`python -m greg.app`)."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

from greg.app.server import create_app_server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="UNIIMENTE / GREG Turnkey App (DRY-RUN, LIVE=false)")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    parser.add_argument(
        "--state-dir",
        type=Path,
        default=Path.home() / ".uniimente-greg-app",
        help="Persistent state directory for Body journal and receipts",
    )
    parser.add_argument("--quality-floor", type=float, default=0.85, help="Initial Founder Quality Floor [0..1]")
    args = parser.parse_args(argv)

    server, state = create_app_server(
        args.state_dir,
        host=args.host,
        port=args.port,
        quality_floor=args.quality_floor,
    )
    actual_host, actual_port = server.server_address[:2]
    print(f"UNIIMENTE / GREG Turnkey App running at http://{actual_host}:{actual_port}/")
    print(f"Mode: DRY-RUN (LIVE=false) | State: {state.state_dir}")
    print("Press Ctrl+C to shut down cleanly.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down GREG App cleanly...")
    finally:
        server.server_close()
        state.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
