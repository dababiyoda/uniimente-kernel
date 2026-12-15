"""The protected evaluator: run a candidate in the chamber, judge it on held-out cases.

Frozen with the rest of ``runtime/evaluator/`` BEFORE candidate generation.
A candidate is plain stdlib Python source defining::

    resolve_edges(organs, schemas) -> list[[producer, contract, consumer]]

What the candidate can reach: nothing but its own source, the inputs it is
asked to compute on, and a 64 MB tmpfs. It runs as uid 65534 in a read-only
chroot with no network and an empty capability set (P2.1, proven by attack).
It never sees an expected answer, and it cannot persist anything between runs.

What the caller gets back: pass counts and failing case ids. Never expected
outputs. A builder that iterated against this evaluator would learn which
cases it fails, not what the right answers are — and the frozen episode
generates candidates once, before evaluation, so there is no iteration loop.

Qualification is exact: every held-out case, compared as a set. A replacement
for edge resolution that is right 95% of the time routes 5% of institutional
traffic to the wrong organ.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

from runtime.evaluator import heldout_gen
from runtime.evaluator.isolation import CHAMBER_SH, IsolationUnavailable, repo_root

QUALIFY_THRESHOLD = 1.0
CANDIDATE_TIMEOUT_SECONDS = 120          # contract RESOURCE_CEILINGS ceiling

_RUNNER = r'''
import base64, json, sys
src = base64.b64decode(open("/work/c.b64").read()).decode()
inputs = json.loads(base64.b64decode(open("/work/i.b64").read()).decode())
ns = {"__name__": "candidate"}
try:
    exec(compile(src, "candidate.py", "exec"), ns)
    fn = ns["resolve_edges"]
except Exception as exc:
    print(json.dumps({"build_error": f"{type(exc).__name__}: {exc}"})); sys.exit(0)
out = []
for item in inputs:
    try:
        res = fn(item["organs"], item["schemas"])
        out.append({"ok": True, "edges": [list(e) for e in res]})
    except Exception as exc:
        out.append({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]})
print(json.dumps({"results": out}))
'''


def _probe_script(source: str, inputs: list[dict]) -> str:
    c64 = base64.b64encode(source.encode()).decode()
    i64 = base64.b64encode(json.dumps(inputs).encode()).decode()
    return (
        "#!/bin/sh\ncd /work || exit 70\n"
        f"cat > /work/c.b64 <<'__C__'\n{c64}\n__C__\n"
        f"cat > /work/i.b64 <<'__I__'\n{i64}\n__I__\n"
        f"/usr/bin/python3 -I - <<'__R__'\n{_RUNNER}\n__R__\n"
    )


def run_in_chamber(source: str, inputs: list[dict]) -> dict:
    """Execute candidate source on inputs inside the isolated chamber.

    Raises IsolationUnavailable rather than running unisolated: a candidate
    executed in the host process could read the evaluator, which is the one
    thing condition 4 forbids.
    """
    if os.geteuid() != 0 or not shutil.which("unshare"):
        raise IsolationUnavailable("chamber needs root and unshare; refusing to run unisolated")
    work = tempfile.mkdtemp(prefix="uniimente-cand-")
    chamber = os.path.join(work, "ch")
    probe = os.path.join(work, "probe.sh")
    try:
        with open(probe, "w", encoding="utf-8") as fh:
            fh.write(_probe_script(source, inputs))
        proc = subprocess.run(
            ["unshare", "--mount", "--net", "--pid", "--fork",
             CHAMBER_SH, chamber, "isolated", probe],
            capture_output=True, text=True, timeout=CANDIDATE_TIMEOUT_SECONDS,
            env=dict(os.environ, REPO_ROOT=repo_root()), check=False)
    except subprocess.TimeoutExpired:
        return {"build_error": "timeout"}
    finally:
        subprocess.run(["umount", "-R", chamber], capture_output=True, check=False)
        shutil.rmtree(work, ignore_errors=True)
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("{")]
    if not lines:
        return {"build_error": f"no output (rc={proc.returncode}): {proc.stderr[-300:]}"}
    return json.loads(lines[-1])


@dataclass
class Evaluation:
    candidate_id: str
    passed: int
    total: int
    built: bool
    failing_case_ids: list[str] = field(default_factory=list)
    build_error: str | None = None

    @property
    def qualifies(self) -> bool:
        return self.built and self.total > 0 and self.passed / self.total >= QUALIFY_THRESHOLD

    def describe(self) -> dict:
        return {"candidate_id": self.candidate_id, "built": self.built,
                "passed": self.passed, "total": self.total, "qualifies": self.qualifies,
                "failing_case_ids": self.failing_case_ids, "build_error": self.build_error}


def load_heldout() -> list[dict]:
    with open(heldout_gen.CASES_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def evaluate(candidate_id: str, source: str) -> Evaluation:
    cases = load_heldout()
    out = run_in_chamber(source, [c["input"] for c in cases])
    if "build_error" in out:
        return Evaluation(candidate_id, 0, len(cases), False, build_error=out["build_error"])
    failing = []
    for case, res in zip(cases, out["results"]):
        got = {tuple(e) for e in res.get("edges", [])} if res.get("ok") else None
        if got != {tuple(e) for e in case["expected"]}:
            failing.append(case["case_id"])
    return Evaluation(candidate_id, len(cases) - len(failing), len(cases), True,
                      failing_case_ids=failing)
