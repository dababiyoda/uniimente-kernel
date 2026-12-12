"""Body Zero: run one GREG body on a host that keeps nothing between runs.

The body's identity and mission state live in a state directory (in production, the
``greg-body-zero`` branch of this repository). Its two private keys live only in the
host's secret store (in production, encrypted GitHub Actions secrets) and are written into
the runtime home for the length of one cycle. Nothing private is ever copied back into the
state directory: a cycle that finds a private file there refuses to run.

One cycle:

1. refuse if the state holds a private file;
2. restore the runtime home from the state, write the private keys from the environment;
3. if the founder left ``STOP`` in the state, record that and run nothing;
4. ``greg run`` for a bounded number of ticks (the body itself verifies every founder
   signature, processes the inbox, works its signed missions and refuses everything else);
5. verify the ledger chain, record the cycle (ticks, exit code, CPU seconds, ledger growth,
   mission states, deliveries) in ``cycles.jsonl``;
6. copy the home back into the state, private files excluded.

The founder's whole interface is the state directory: commit a signed command file into
``home/inbox`` (signed on his own machine with ``greg --home <copy of home/body.json's folder>
mission new ... --key <founder key>``), read briefs under ``home/deliveries``, commit ``home/STOP``
to stop. This driver signs nothing, holds no founder key and grants nothing.

    python scripts/body_zero/cycle.py bootstrap --state DIR --home PATH --founder-pubkey HEX --read-root DIR...
    python scripts/body_zero/cycle.py run --state DIR --home PATH [--max-ticks N] [--tick-seconds S]
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import resource
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
# Private to the body: never in the state directory, never in git.
PRIVATE = ("device_ed25519.pem", "witness.key", "secrets.json")
TRANSIENT = ("ledger.jsonl.lock",)
KEY_ENV = {"device_ed25519.pem": "GREG_BODY_DEVICE_KEY_B64", "witness.key": "GREG_BODY_WITNESS_KEY_B64"}
TOKEN_ENV = "GREG_GITHUB_TOKEN"
SCHEMA = "greg-body-zero-cycle/1"


class CycleError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _greg(home: Path, *args: str, stdin: str | None = None, timeout: float | None = None):
    return subprocess.run([sys.executable, "-m", "greg", "--home", str(home), *args], cwd=ROOT,
                          input=stdin, capture_output=True, text=True, timeout=timeout)


def private_files(tree: Path) -> list[str]:
    """Every private file anywhere under ``tree``, by relative path."""
    if not tree.exists():
        return []
    return sorted(str(p.relative_to(tree)) for p in tree.rglob("*")
                  if p.is_file() and (p.name in PRIVATE or p.suffix in (".pem", ".key")))


def _copy_public(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(*PRIVATE, *TRANSIENT, "*.pem", "*.key"))


def _ledger_stats(home: Path) -> dict:
    ledger = home / "ledger.jsonl"
    if not ledger.exists():
        return {"records": 0, "head": None}
    lines = ledger.read_text().splitlines()
    head = json.loads(lines[-1]).get("hash") if lines else None
    return {"records": len(lines), "head": head}


def _status(home: Path) -> dict:
    done = _greg(home, "status", timeout=300)
    if done.returncode != 0:
        return {"error": (done.stderr or done.stdout).strip()[-500:]}
    status = json.loads(done.stdout)
    security = status.get("security", {})
    return {"chain_verified": security.get("chain_verified"), "chain": security.get("chain"),
            "missions": [{"mission_id": m.get("mission_id"), "achieved": m.get("achieved"),
                          "blocker": ((m.get("active_constraint") or {}).get("blocker") or {}).get("kind")}
                         for m in status.get("missions", [])]}


def bootstrap(state: Path, home: Path, founder_pubkey: str, read_roots: list[str],
              deliver_root: str | None = None) -> dict:
    """Create the body once, on the founder's machine or in a one-off job, and split it.

    ``read_roots`` and ``deliver_root`` are the paths on the host that will run the body (for GitHub
    Actions, under /home/runner), stated here so the founder sees exactly what the body may read;
    a cycle never rewrites them. Returns where each private key went; the caller stores them in the
    host's secret store."""
    if (state / "home" / "body.json").exists():
        raise CycleError(f"{state}/home already holds a body; bootstrap creates one body exactly once")
    if home.exists() and any(home.iterdir()):
        raise CycleError(f"{home} is not empty")
    args = ["init"] + [a for r in read_roots for a in ("--read-root", r)]
    if deliver_root:
        args += ["--deliver-root", deliver_root]
    for step in (args, ["founder", "enroll", "--pubkey", founder_pubkey]):
        done = _greg(home, *step, timeout=300)
        if done.returncode != 0:
            raise CycleError(f"greg {' '.join(step[:2])} failed: {done.stderr.strip()[-500:]}")
    state.mkdir(parents=True, exist_ok=True)
    _copy_public(home, state / "home")
    leaked = private_files(state)
    if leaked:
        raise CycleError(f"private files reached the state: {leaked}")
    body = json.loads((home / "body.json").read_text())
    return {"body_id": body["body_id"], "state": str(state / "home"),
            "secrets": {env: str(home / name) for name, env in KEY_ENV.items()},
            "store_with": [f"base64 -w0 {home / name} | gh secret set {env}" for name, env in KEY_ENV.items()]}


def run_cycle(state: Path, home: Path, *, max_ticks: int, tick_seconds: float, environ=os.environ) -> dict:
    started, t0 = _now(), time.monotonic()
    cpu0 = resource.getrusage(resource.RUSAGE_CHILDREN)
    record = {"schema": SCHEMA, "started_at": started}
    leaked = private_files(state)
    if leaked:
        raise CycleError(f"refusing to run: private files in the state directory: {leaked}")
    if not (state / "home" / "body.json").exists():
        raise CycleError(f"no body in {state}/home; run bootstrap first")
    missing = [env for env in KEY_ENV.values() if not environ.get(env)]
    if missing:
        raise CycleError(f"missing private keys in the environment: {missing}")
    _copy_public(state / "home", home)
    for name, env in KEY_ENV.items():
        path = home / name
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(base64.b64decode(environ[env], validate=True))
    before = _ledger_stats(home)
    record["ledger_before"] = before
    if (home / "STOP").exists():
        record.update(outcome="stopped", detail="STOP file present in the state; the body ran nothing")
    else:
        if environ.get(TOKEN_ENV):
            _greg(home, "secret", "set", "github_token", stdin=environ[TOKEN_ENV], timeout=60)
        done = _greg(home, "run", "--max-ticks", str(max_ticks), "--tick-seconds", str(tick_seconds),
                     timeout=max(600.0, max_ticks * (tick_seconds + 300)))
        record.update(outcome="ran" if done.returncode == 0 else "failed", exit_code=done.returncode,
                      max_ticks=max_ticks, stderr_tail=done.stderr.strip()[-2000:] if done.returncode else "")
    after = _ledger_stats(home)
    deliveries = home / "deliveries"
    cpu1 = resource.getrusage(resource.RUSAGE_CHILDREN)
    record.update(ledger_after=after, ledger_growth=after["records"] - before["records"],
                  status=_status(home),
                  deliveries=sorted(str(p.relative_to(deliveries)) for p in deliveries.rglob("*") if p.is_file())
                  if deliveries.exists() else [],
                  cpu_seconds=round((cpu1.ru_utime + cpu1.ru_stime) - (cpu0.ru_utime + cpu0.ru_stime), 3),
                  wall_seconds=round(time.monotonic() - t0, 3), ended_at=_now())
    _copy_public(home, state / "home")
    leaked = private_files(state)
    if leaked:   # unreachable by construction; checked because a leak here would be published
        raise CycleError(f"private files reached the state: {leaked}")
    with open(state / "cycles.jsonl", "a") as fh:
        fh.write(json.dumps(record, sort_keys=True) + "\n")
    return record


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bootstrap")
    b.add_argument("--state", required=True, type=Path)
    b.add_argument("--home", required=True, type=Path)
    b.add_argument("--founder-pubkey", required=True)
    b.add_argument("--read-root", action="append", default=[])
    b.add_argument("--deliver-root", help="the delivery folder on the running host (default: <home>/deliveries)")
    r = sub.add_parser("run")
    r.add_argument("--state", required=True, type=Path)
    r.add_argument("--home", required=True, type=Path)
    r.add_argument("--max-ticks", type=int, default=6)
    r.add_argument("--tick-seconds", type=float, default=5.0)
    args = parser.parse_args(argv)
    try:
        if args.cmd == "bootstrap":
            out = bootstrap(args.state, args.home, args.founder_pubkey, args.read_root, args.deliver_root)
        else:
            out = run_cycle(args.state, args.home, max_ticks=args.max_ticks, tick_seconds=args.tick_seconds)
    except CycleError as exc:
        print(f"body-zero: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=1, sort_keys=True))
    return 1 if out.get("outcome") == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
