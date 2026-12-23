"""Build ``ci_jobs_<label>.json.gz`` from this repository's own Canonical CI job records (P6 v7 natural family F9).

Source: the GitHub Actions REST API of ``dababiyoda/uniimente-kernel``, workflow ``Canonical CI``
(``.github/workflows/canonical-ci.yml``, workflow id 320578873). For every completed run created in ``[start, end)``
the builder reads the run (its id, creation time, head commit, triggering event and attempt number) and the jobs of
that exact attempt (``runs/{id}/attempts/{attempt}/jobs``): each job's name, conclusion, start and completion time.
Nothing else is kept: no log, no step, no runner identity, no author.

Terms: first-party operational metadata of the founder's own repository, read through GitHub's documented API under
the session's existing read access. No third party's data and no personal data beyond what the repository already
publishes (commit hashes). It is used for evaluation of GREG's own planning; nothing is sent anywhere.

Reproducibility: a completed attempt does not change, so the same window gives the same records; a later re-run makes
a new attempt, which a rebuild of the same window does not read (the attempt number read at first build is kept in
the extract and ``--verify`` re-reads exactly that attempt). Runs are listed one UTC day at a time (the API stops
listing at 1,000 results per query). The output is written deterministically (sorted keys, compact separators, gzip
mtime 0 and no file name), so the same records give the same bytes.

Usage:

    python -I cortex/evaluation/data/build_ci_jobs.py <start> <end> <output.json.gz>
    python -I cortex/evaluation/data/build_ci_jobs.py --verify <extract.json.gz>

``start`` and ``end`` are UTC instants ``YYYY-MM-DDTHH:MM:SSZ``. The builder needs the ``gh`` CLI with read access.
"""
from __future__ import annotations

import concurrent.futures as cf
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys

REPOSITORY = "dababiyoda/uniimente-kernel"
WORKFLOW_ID = 320578873
WORKFLOW_PATH = ".github/workflows/canonical-ci.yml"
SCHEMA = "ci-jobs/1"
JOB_FIELDS = ("name", "conclusion", "started_at", "completed_at")


def _instant(text: str) -> datetime:
    if not (isinstance(text, str) and len(text) == 20 and text.endswith("Z")):
        raise ValueError(f"an instant is YYYY-MM-DDTHH:MM:SSZ, not {text!r}")
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _iso(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def gh(path: str, tries: int = 4) -> dict:
    """One API read, retried with back-off on a failure (a reset connection through the proxy is common)."""
    import time
    error = ""
    for attempt in range(tries):
        out = subprocess.run(["gh", "api", path], capture_output=True, text=True, timeout=120)
        if out.returncode == 0:
            return json.loads(out.stdout)
        error = out.stderr.strip()[:300]
        if "404" in error or "Not Found" in error:
            break
        time.sleep(2 ** attempt)
    raise RuntimeError(f"gh api {path}: {error}")


def list_runs(start: datetime, end: datetime) -> list[dict]:
    """Every Canonical CI run created in [start, end), listed one UTC day at a time. A window holding a run that has
    not finished is refused: its set of completed runs would still grow, and a rebuild would differ."""
    runs, day = {}, start
    while day < end:
        upper = min(day + timedelta(days=1), end)
        page = 1
        while True:
            window = f"{_iso(day)}..{_iso(upper - timedelta(seconds=1))}"
            data = gh(f"repos/{REPOSITORY}/actions/workflows/{WORKFLOW_ID}/runs"
                      f"?per_page=100&page={page}&created={window}")
            for r in data["workflow_runs"]:
                created = _instant(r["created_at"])
                if start <= created < end and r.get("path", WORKFLOW_PATH).startswith(WORKFLOW_PATH):
                    runs[r["id"]] = r
            if len(data["workflow_runs"]) < 100:
                break
            page += 1
            if page > 10:
                raise RuntimeError(f"more than 1,000 runs on {window}: narrow the window")
        day = upper
    unsettled = sorted(k for k, r in runs.items() if r["status"] != "completed")
    if unsettled:
        raise RuntimeError(f"{len(unsettled)} run(s) created in the window have not finished (first: "
                           f"{unsettled[0]}); build a window that has settled")
    return [runs[k] for k in sorted(runs)]


def jobs_of(run_id: int, attempt: int) -> list[dict]:
    data = gh(f"repos/{REPOSITORY}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100")
    if data.get("total_count", 0) > 100:
        raise RuntimeError(f"run {run_id} has more than 100 jobs")
    return sorted(({k: j.get(k) for k in JOB_FIELDS} for j in data["jobs"]), key=lambda j: j["name"])


def record(run: dict, attempt: int | None = None) -> dict:
    attempt = attempt or run["run_attempt"]
    return {"run_id": run["id"], "attempt": attempt, "created_at": run["created_at"], "head_sha": run["head_sha"],
            "event": run["event"], "jobs": jobs_of(run["id"], attempt)}


def encode(doc: dict) -> bytes:
    raw = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0, compresslevel=9) as f:
        f.write(raw)
    return buf.getvalue()


def build(start: str, end: str) -> dict:
    lo, hi = _instant(start), _instant(end)
    if not lo < hi:
        raise ValueError("start must come before end")
    runs = list_runs(lo, hi)
    with cf.ThreadPoolExecutor(8) as pool:
        records = list(pool.map(record, runs))
    records.sort(key=lambda r: (r["created_at"], r["run_id"]))
    return {"schema": SCHEMA, "repository": REPOSITORY, "workflow_id": WORKFLOW_ID, "workflow": WORKFLOW_PATH,
            "window": {"start": start, "end": end}, "runs": records,
            "terms": "first-party CI metadata of the repository itself, read through the GitHub REST API; "
                     "evaluation use"}


def load(path: str | Path) -> dict:
    return json.loads(gzip.decompress(Path(path).read_bytes()))


def verify(path: str | Path) -> list[str]:
    """Re-read every run's recorded attempt and report any record that differs (empty list: reproduced)."""
    doc = load(path)
    problems = []
    for r in doc["runs"]:
        again = jobs_of(r["run_id"], r["attempt"])
        if again != r["jobs"]:
            problems.append(f"run {r['run_id']} attempt {r['attempt']}: jobs differ")
    return problems


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "--verify":
        problems = verify(argv[1])
        print("\n".join(problems) or "reproduced")
        return 1 if problems else 0
    if len(argv) != 3:
        print(__doc__)
        return 2
    doc = build(argv[0], argv[1])
    data = encode(doc)
    Path(argv[2]).write_bytes(data)
    print(f"{len(doc['runs'])} runs; sha256 {hashlib.sha256(data).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
