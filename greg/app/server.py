"""Zero-build-step HTTP server & JSON REST API for the turnkey GREG App (WO-0012).

Security invariants:
- Strictly ``LIVE=false`` (dry-run) by construction; refuses any live flag.
- Localhost binding default (``127.0.0.1``).
- Per-process CSRF token + same-origin check on every mutating ``POST /api/*``.
- Never modifies ``constitution/*``, ``policy/consequence_gate.py``, or real spend.
- Exposes real data from ``greg.body``, ``greg.grading``, ``greg.autonomy``,
  ``capital.metabolism``, ``greg.tools.registry``, ``greg.sleep_compute``,
  ``greg.funnel_morphogenesis``, and ``greg.lab``.
"""
from __future__ import annotations

from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import threading
from typing import Any
from urllib.parse import urlparse

from capital.metabolism import allocate_regenerative, evaluate_organ
from greg import autonomy, funnel_morphogenesis, grading, lab, sleep_compute
from greg.body import Body, init_body
from greg.tools import registry as tool_registry

_UI_PATH = Path(__file__).resolve().parent / "ui" / "index.html"
_MAX_BODY_BYTES = 256 * 1024


class GregAppState:
    """Thread-safe controller owning the local GREG Body and dry-run session state."""

    def __init__(self, state_dir: Path, *, quality_floor: float = 0.85) -> None:
        if not 0.0 <= float(quality_floor) <= 1.0:
            raise ValueError("quality_floor must be in [0.0, 1.0]")
        self.state_dir = Path(state_dir).expanduser().resolve()
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.live = False
        self.quality_floor = float(quality_floor)
        self.csrf_token = secrets.token_urlsafe(24)
        self.lock = threading.RLock()
        self.running = False
        self.stopped = False
        self.last_stop: dict[str, Any] | None = None
        self.last_dry_run: dict[str, Any] | None = None
        self.last_sleep_cycle: dict[str, Any] | None = None
        self.proposals: list[dict[str, Any]] = []
        self._body: Body | None = None
        self._ensure_body()

    def _now(self) -> datetime:
        return datetime.now(timezone.utc)

    def _ensure_body(self) -> Body:
        with self.lock:
            if self._body is None:
                body_dir = self.state_dir / "body"
                from greg.body import Layout
                if not Layout(body_dir).config.exists():
                    init_body(body_dir, read_roots=[str(body_dir)])
                self._body = Body(body_dir, clock=self._now)
                self._body.__enter__()
            return self._body

    def close(self) -> None:
        with self.lock:
            if self._body is not None:
                try:
                    self._body.__exit__(None, None, None)
                finally:
                    self._body = None
            self.running = False

    def status_snapshot(self) -> dict[str, Any]:
        with self.lock:
            body = self._ensure_body()
            desk = grading.desk_snapshot(body.journal)
            stages = autonomy.organ_stages(body.journal)
            return {
                "app": "UNIIMENTE / GREG Turnkey App",
                "version": "1.0.0-wo0012",
                "live": False,
                "mode": "DRY_RUN",
                "running": self.running,
                "stopped": self.stopped,
                "quality_floor": self.quality_floor,
                "body_id": body.config.get("body_id"),
                "state_dir": str(self.state_dir),
                "csrf_token": self.csrf_token,
                "enterprise_organs": list(sleep_compute.ENTERPRISE_ORGANS),
                "grading_summary": desk["summary"],
                "organ_stage_count": len(stages),
                "last_stop": self.last_stop,
                "last_dry_run_ok": self.last_dry_run.get("ok") if self.last_dry_run else None,
                "last_sleep_cycle_id": self.last_sleep_cycle.get("cycle_id") if self.last_sleep_cycle else None,
                "proposal_count": len(self.proposals),
            }

    def turn_on(self, *, quality_floor: float | None = None) -> dict[str, Any]:
        with self.lock:
            if quality_floor is not None:
                q = float(quality_floor)
                if not 0.0 <= q <= 1.0:
                    raise ValueError("quality_floor must be in [0.0, 1.0]")
                self.quality_floor = q
            self._ensure_body()
            self.running = True
            self.stopped = False
            self.last_stop = None
            return self.status_snapshot()

    def master_stop(self) -> dict[str, Any]:
        with self.lock:
            body = self._ensure_body()
            watch = body.stop_watch
            if watch is not None:
                watch.notice()
                watch.loop_ended()
                self.last_stop = watch.finish()
            else:
                from greg.stopping import StopWatch
                temp_watch = body.stop_watch = StopWatch(body)
                try:
                    temp_watch.notice()
                    temp_watch.loop_ended()
                    self.last_stop = temp_watch.finish()
                finally:
                    temp_watch.close()
                    body.stop_watch = None
            self.running = False
            self.stopped = True
            # Re-open a fresh Body for subsequent dry-run inspection while keeping stopped=True.
            try:
                body.__exit__(None, None, None)
            finally:
                self._body = None
            self._ensure_body()
            return {"stopped": True, "live": False, "enforcement": self.last_stop}

    def run_dry_run(self) -> dict[str, Any]:
        with self.lock:
            receipt = lab.run_whole_organism_dry_run(
                self.state_dir / "last_dry_run",
                quality_floor=self.quality_floor,
                now=self._now(),
            )
            self.last_dry_run = receipt
            return receipt

    def run_sleep(self, *, query: str = "autonomy metabolism bridge stop") -> dict[str, Any]:
        with self.lock:
            body = self._ensure_body()
            res = sleep_compute.run_sleep_cycle(
                journal=body.journal,
                query=query,
                queue_briefs=True,
                max_briefs=3,
                now=self._now(),
                live=False,
            )
            self.last_sleep_cycle = res.to_dict()
            return self.last_sleep_cycle

    def grading_queue(self, *, organ: str | None = None) -> dict[str, Any]:
        with self.lock:
            body = self._ensure_body()
            return grading.desk_snapshot(body.journal, organ=organ)

    def submit_verdict(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            body = self._ensure_body()
            item_id = str(payload.get("item_id") or "").strip()
            verdict = str(payload.get("verdict") or "").strip()
            reason = str(payload.get("reason") or "")
            edits = payload.get("edits")
            if not item_id:
                raise ValueError("item_id is required")
            record = grading.record_grade(
                body.journal,
                item_id,
                verdict,
                reason=reason,
                edits=edits,
                actor="founder",
                now=self._now(),
                quality_floor=self.quality_floor,
            )
            return {"grade": record, "desk": grading.desk_snapshot(body.journal)}

    def metabolism_snapshot(self) -> dict[str, Any]:
        now_iso = self._now().isoformat().replace("+00:00", "Z")
        decisions = [
            sleep_compute._decision_to_dict(evaluate_organ(m, evaluated_at=now_iso))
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
            "payment_proven": False,
            "organs": decisions,
            "waterfall": {
                "surplus_usd": str(alloc.surplus_usd),
                "allocated": {k: str(v) for k, v in alloc.allocated.items()},
                "held_tiers": dict(alloc.held_tiers),
                "unfunded_below": list(alloc.unfunded_below),
            },
        }

    def tools_snapshot(self) -> dict[str, Any]:
        manifests = tool_registry.validate_all_manifests()
        health = tool_registry.healthcheck_all()
        return {
            "live": False,
            "adapters": [
                {
                    "tool_id": tid,
                    "ok": bool(health.get(tid, {}).get("ok")),
                    "mode": manifests[tid].get("mode", "dry_run"),
                    "license": manifests[tid].get("license"),
                    "detail": health.get(tid, {}),
                }
                for tid in sorted(manifests)
            ],
        }

    def propose_cell(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            body = self._ensure_body()
            signal = funnel_morphogenesis.build_signal_from_dict(payload)
            prop = funnel_morphogenesis.propose_venture_cell(
                signal,
                journal=body.journal,
                now=self._now(),
                held_out=bool(payload.get("held_out", False)),
                live=False,
            )
            self.proposals.append(prop)
            return prop


def _build_handler(state: GregAppState) -> type[BaseHTTPRequestHandler]:
    class GregAppHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(raw)

        def _send_html(self) -> None:
            html = _UI_PATH.read_text(encoding="utf-8").encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'",
            )
            self.end_headers()
            self.wfile.write(html)

        def _check_csrf_and_origin(self) -> str | None:
            origin = self.headers.get("Origin")
            host = self.headers.get("Host")
            if origin and host:
                parsed = urlparse(origin)
                if parsed.netloc and parsed.netloc != host:
                    return "cross-origin POST refused"
            token = self.headers.get("X-GREG-CSRF", "")
            if not token or not secrets.compare_digest(token, state.csrf_token):
                return "missing or invalid X-GREG-CSRF token"
            return None

        def _read_json(self) -> dict[str, Any]:
            length_raw = self.headers.get("Content-Length", "0")
            try:
                length = int(length_raw)
            except ValueError as exc:
                raise ValueError("invalid Content-Length") from exc
            if length < 0 or length > _MAX_BODY_BYTES:
                raise ValueError("request body out of bounds")
            if length == 0:
                return {}
            data = self.rfile.read(length)
            parsed = json.loads(data.decode("utf-8"))
            if not isinstance(parsed, dict):
                raise ValueError("JSON body must be an object")
            return parsed

        def do_GET(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                self._send_html()
            elif path == "/api/status":
                self._send_json(HTTPStatus.OK, state.status_snapshot())
            elif path == "/api/grading/queue":
                self._send_json(HTTPStatus.OK, state.grading_queue())
            elif path == "/api/metabolism":
                self._send_json(HTTPStatus.OK, state.metabolism_snapshot())
            elif path == "/api/tools":
                self._send_json(HTTPStatus.OK, state.tools_snapshot())
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"unknown route: {path}"})

        def do_POST(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            err = self._check_csrf_and_origin()
            if err:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": err})
                return
            try:
                body = self._read_json()
                if path == "/api/turn-on":
                    qf = body.get("quality_floor")
                    self._send_json(HTTPStatus.OK, state.turn_on(quality_floor=qf))
                elif path == "/api/stop":
                    self._send_json(HTTPStatus.OK, state.master_stop())
                elif path == "/api/dry-run":
                    self._send_json(HTTPStatus.OK, state.run_dry_run())
                elif path == "/api/sleep-cycle":
                    query = str(body.get("query") or "autonomy metabolism bridge stop")
                    self._send_json(HTTPStatus.OK, state.run_sleep(query=query))
                elif path == "/api/grading/verdict":
                    self._send_json(HTTPStatus.OK, state.submit_verdict(body))
                elif path == "/api/morphogenesis/propose":
                    self._send_json(HTTPStatus.OK, state.propose_cell(body))
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"unknown route: {path}"})
            except (ValueError, KeyError, json.JSONDecodeError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    return GregAppHandler


def create_app_server(
    state_dir: Path,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    quality_floor: float = 0.85,
) -> tuple[ThreadingHTTPServer, GregAppState]:
    """Create a configured ``ThreadingHTTPServer`` wired to real GREG state (``LIVE=false``)."""
    state = GregAppState(state_dir, quality_floor=quality_floor)
    server = ThreadingHTTPServer((host, port), _build_handler(state))
    return server, state
