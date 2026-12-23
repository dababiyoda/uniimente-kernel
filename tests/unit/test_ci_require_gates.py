"""Every "required here" switch a test reads is switched on by a CI step that runs that test.

Failure class "false verification success" (founder directive 2026-12-15, section VII): a test or pipeline passes
without exercising its required behaviour. pytest exits 0 on a skip, so a test that skips when its facility is
missing (bubblewrap, Landlock, supervisord, Chromium, pdftotext, the real organs) reads as a pass. The repository's
answer is a switch per facility, ``GREG_REQUIRE_<X>=1`` or ``UNIIMENTE_REQUIRE_<X>=1``, under which the same condition
fails instead of skipping. A switch no CI step turns on protects nothing: GREG_REQUIRE_WORKER_ISOLATION was read by
four test files and set by no workflow, so the step "Worker confinement, acceptance and collector escape regressions"
would have passed with every real-isolation test skipped on a runner without usable bubblewrap.

Checked here, from the source: each switch a test file reads (directly, or through a helper module it imports) is set
to "1" in the ``env`` of at least one workflow step whose ``run`` names a test file that reads it.
"""
from __future__ import annotations

from pathlib import Path
import re

import yaml

ROOT = Path(__file__).resolve().parents[2]
GATE = re.compile(r"""["']((?:GREG|UNIIMENTE)_REQUIRE_[A-Z0-9_]+)["']""")


def _gates_by_file() -> dict[str, set[str]]:
    """test file (repository-relative) -> the require switches it reads, its imported tests.* helpers included."""
    sources = {p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8")
               for p in (ROOT / "tests").rglob("*.py") if "__pycache__" not in p.parts and p != Path(__file__).resolve()}
    direct = {f: set(GATE.findall(s)) for f, s in sources.items()}
    helpers = {f: g for f, g in direct.items() if g and not Path(f).name.startswith("test_")}
    out = {}
    for f, s in sources.items():
        if not Path(f).name.startswith("test_"):
            continue
        gates = set(direct[f])
        for h, g in helpers.items():
            module = h[:-3].replace("/", ".")
            if re.search(rf"\b(from|import)\s+{re.escape(module)}\b", s):
                gates |= g
        if gates:
            out[f] = gates
    return out


def _steps():
    for wf in sorted((ROOT / ".github/workflows").glob("*.yml")):
        for name, job in (yaml.safe_load(wf.read_text()) or {}).get("jobs", {}).items():
            for step in job.get("steps", []):
                yield wf.name, name, step


def test_every_require_switch_is_turned_on_where_ci_runs_a_test_that_reads_it():
    readers = _gates_by_file()
    gates = set().union(*readers.values())
    assert {"GREG_REQUIRE_WORKER_ISOLATION", "GREG_REQUIRE_SUPERVISOR", "UNIIMENTE_REQUIRE_ORGANS"} <= gates
    enforced = set()
    for _wf, _job, step in _steps():
        env, run = step.get("env") or {}, str(step.get("run", ""))
        for gate in gates:
            if str(env.get(gate)) == "1" and any(f in run for f, g in readers.items() if gate in g):
                enforced.add(gate)
    unenforced = {g: sorted(f for f, r in readers.items() if g in r) for g in gates - enforced}
    assert not unenforced, f"require switches no CI step turns on where their tests run: {unenforced}"


def test_the_worker_confinement_step_requires_real_isolation():
    found = [step for _wf, _job, step in _steps() if "tests/unit/test_greg_worker_isolation.py" in str(step.get("run", ""))]
    assert found and all((s.get("env") or {}).get("GREG_REQUIRE_WORKER_ISOLATION") == "1" for s in found)
