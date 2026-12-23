"""Drives one real GREG body the way a founder does: sign through the CLI, close it, answer asks, kill, restart, STOP.

The machine under test is a checkout this package never writes to. Everything here goes through ``python -m greg``
in a separate process, the signed inbox, the ledger file and the workspace. Nothing in this module decides whether a
mission closed: judge.py does, from the evidence this module leaves on disk.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time

# A CA bundle or proxy named in the environment is refused by the machine's own worker isolation. Both are properties
# of the box the trial runs on, not of the machine under test, and no trial mission may use the network.
SCRUB = ("SSL_CERT_FILE", "NIX_SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "PIP_CERT", "AWS_CA_BUNDLE",
         "GRPC_DEFAULT_SSL_ROOTS_FILE_PATH", "HTTPLIB2_CA_CERTS", "NODE_EXTRA_CA_CERTS", "GIT_SSL_CAINFO",
         "HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy", "GH_TOKEN",
         "GITHUB_TOKEN", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GREG_HOME")

WORDS = """
import json, sys
from pathlib import Path
from greg.planner import PlannerContext, propose
request = json.load(sys.stdin)
context = PlannerContext(read_roots=tuple(request["read_roots"]), capabilities=[], workspace=Path(request["workspace"]),
                         repositories={})
print(json.dumps(propose(request["words"], context, transport=None), default=str))
"""
MARK = "import sys; from greg.rehearsal import mark_body; mark_body(sys.argv[1])"


class HarnessError(RuntimeError):
    """The trial's own machinery failed. A run that raises this is void: published, and rerun under a new id."""


class Machine:
    def __init__(self, *, kernel: Path, python: str, work: Path, read_roots: list[Path], tick: float = 0.3):
        self.kernel, self.python, self.work = Path(kernel), python, Path(work)
        self.home, self.key, self.tick = self.work / "body", self.work / "throwaway-key.pem", tick
        self.read_roots = [Path(r) for r in read_roots]
        self.process: subprocess.Popen | None = None
        self.log: list[dict] = []
        self.boots = 0
        self._offset, self._rows = 0, []

    # -- processes ---------------------------------------------------------------------------------------------
    def environment(self) -> dict:
        env = {k: v for k, v in os.environ.items() if k not in SCRUB}
        env.update(PYTHONPATH=str(self.kernel), PYTHONDONTWRITEBYTECODE="1", GREG_FOUNDER_PASSPHRASE="",
                   GIT_CONFIG_GLOBAL="/dev/null", GIT_TERMINAL_PROMPT="0")
        return env

    def note(self, what: str, **more) -> None:
        self.log.append({"at": time.time(), "what": what, **more})

    def python_call(self, code: str, *args: str, stdin: str | None = None) -> str:
        done = subprocess.run([self.python, "-c", code, *args], cwd=self.kernel, env=self.environment(), text=True,
                              input=stdin, capture_output=True, timeout=120)
        if done.returncode:
            raise HarnessError(f"client code failed: {done.stderr[-800:]}")
        return done.stdout

    def cli(self, *args: str, ok: bool = True) -> subprocess.CompletedProcess:
        started = time.time()
        done = subprocess.run([self.python, "-m", "greg", "--home", str(self.home), *args], cwd=self.kernel,
                              env=self.environment(), text=True, capture_output=True, timeout=180)
        self.note("cli", args=list(args)[:3], code=done.returncode, seconds=round(time.time() - started, 3))
        if ok and done.returncode:
            raise HarnessError(f"greg {' '.join(args[:3])} exited {done.returncode}: {(done.stderr or done.stdout)[-800:]}")
        return done

    def signed(self, *args: str) -> Path:
        """One signed founder command. The CLI process that signed it is gone when this returns."""
        out = self.cli(*args, "--key", str(self.key), "--no-passphrase").stdout.strip().splitlines()
        return Path(out[-1])

    def create(self) -> None:
        self.work.mkdir(parents=True)
        roots = [part for r in self.read_roots for part in ("--read-root", str(r))]
        self.cli("init", *roots)
        self.python_call(MARK, str(self.home))
        public = self.cli("founder", "keygen", "--key", str(self.key), "--no-passphrase").stdout.strip().splitlines()[-1]
        self.cli("founder", "enroll", "--pubkey", public)

    def start(self) -> None:
        if self.process and self.process.poll() is None:
            raise HarnessError("a body is already running")
        self.boots += 1
        with open(self.work / f"run-{self.boots:03d}.log", "wb") as out:
            self.process = subprocess.Popen(
                [self.python, "-m", "greg", "--home", str(self.home), "run", "--tick-seconds", str(self.tick)],
                cwd=self.kernel, env=self.environment(), stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        self.note("start", pid=self.process.pid)

    def alive(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def kill(self) -> None:
        """SIGKILL the body and every process it started: no handler runs, nothing is flushed."""
        if not self.alive():
            return
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        self.process.wait(timeout=30)
        self.note("sigkill", pid=self.process.pid)

    def wait_exit(self, seconds: float) -> bool:
        try:
            self.process.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            return False
        self.note("exited", code=self.process.returncode)
        return True

    # -- evidence ----------------------------------------------------------------------------------------------
    def rows(self) -> list[dict]:
        """Every complete ledger line so far. Reads the file only; the body is the one writer."""
        path = self.home / "ledger.jsonl"
        if path.exists():
            with open(path, "rb") as handle:
                handle.seek(self._offset)
                data = handle.read()
            whole = data[:data.rfind(b"\n") + 1]
            self._offset += len(whole)
            self._rows += [json.loads(line) for line in whole.splitlines()]
        return self._rows

    def events(self, kind: str | None = None, mission: str | None = None) -> list[dict]:
        out = []
        for row in self.rows():
            if row["record_type"] != "event":
                continue
            event = row["payload"]
            body = event.get("payload")
            if not isinstance(body, dict) or (kind and event["type"] != "greg." + kind):
                continue
            if mission and body.get("mission_id") != mission:
                continue
            out.append({"seq": row["seq"], "at": row["ts_utc"], "type": event["type"], "body": body})
        return out

    # -- founder acts ------------------------------------------------------------------------------------------
    def propose(self, words: str) -> dict:
        request = {"words": words, "read_roots": [str(r) for r in self.read_roots],
                   "workspace": str(self.home / "workspace")}
        return json.loads(self.python_call(WORDS, stdin=json.dumps(request)))

    def submit(self, spec: dict) -> Path:
        path = self.work / "signed-missions" / f"{len(self.log):05d}.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(spec, indent=1))
        return self.signed("mission", "submit", str(path))

    def replay(self, command: Path) -> None:
        """Deliver a signed command a second time, byte for byte, under another file name (a duplicated delivery)."""
        found = command if command.exists() else command.parent / "processed" / command.name
        copy = self.home / "inbox" / f"9999-{found.name}"
        shutil.copyfile(found, copy.with_suffix(".tmp"))
        copy.with_suffix(".tmp").replace(copy)
        self.note("duplicate", file=found.name)
