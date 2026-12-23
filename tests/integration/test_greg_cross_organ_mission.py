"""One founder-signed mission over two real organs, on the canonical path (acceptance mission E).

The real-organ tests skip unless GREG_TEST_RAILSCOUT and GREG_TEST_WMI name a RailScout checkout with
``railscout/appraise.py`` and a WealthMachineIntelligence checkout. RAILSCOUT main (017d9f3) has no
``railscout/`` package; the appraiser is on RAILSCOUT PR #9 (232f7242). .github/workflows/railscout-consumer.yml
checks out all three organs at pinned commits and runs this file with any skip failing; elsewhere they skip.

- ``test_signed_venture_mission_over_real_organs`` (E.G1): an in-process Body with a deterministic clock and a
  per-test founder key runs ``templates.venture_assessment`` on the real organs: it waits for the founder, runs
  both organs only after the signed approval, closes, and its separate appraiser verifies and then refutes a
  tampered memo.
- ``test_supervised_venture_mission_is_reconciled_after_a_kill_inside_its_dispatch`` (E.G2): the same mission on
  a real Body process under supervisord, driven only by founder-signed CLI commands and observed from this
  process through a read-only ledger. The Body is SIGKILLed inside the Gate's dispatch of venture.assess, after
  both organs returned and before the memo or the receipt exist; the restarted Body asks one reconciliation
  question instead of dispatching again, and closes after the answer.
- ``test_repo_guardian_over_real_checkouts`` (E.G6 c): the repo-guardian mission over the real Kernel,
  DALEOBANKS and WealthMachine checkouts holds on ``organs-consistent``.
- Both mission tests (E.G6 a) assert that the Body ledger is the only ledger holding grants and receipts, that no
  ledger anchored to another constitution appears anywhere the organs ran, that the organ checkouts are left
  unchanged, and that every organ output carries no execution authority and requires human approval.
  ``test_plane_audit_catches_each_violation`` (not gated) shows the audit fails on each violation.

Every founder key here is a per-test Ed25519 key, not Alfonso's.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time

import pytest

from greg import service
from greg.body import Body, Layout
from greg.templates import repo_guardian, venture_assessment
from tests.greg_fixtures import Clock, drop, make_body, signed
from tests.integration.test_greg_body_supervised import (SUPERVISORD, greg, heartbeat, history,
                                                         supervisor_endpoint, wait_for)

ROOT = Path(__file__).resolve().parents[2]
REAL = pytest.mark.skipif(not (os.environ.get("GREG_TEST_RAILSCOUT") and os.environ.get("GREG_TEST_WMI")),
                          reason="set GREG_TEST_RAILSCOUT (a RailScout checkout with railscout/appraise.py, e.g. "
                                 "PR #9) and GREG_TEST_WMI to real organ checkouts")
GATE_RECORDS = ("grant_dispatch", "receipt", "outcome")
# Keys by which an organ output could claim authority. Any of them truthy is a violation; `requires_human_approval`
# must be present and True on the engine's assessment.
AUTHORITY_KEYS = ("execution_authority", "authorize", "authorized", "authority_granted", "grant", "approved")
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".mypy_cache", ".pytest_cache"}


def _organs():
    return Path(os.environ["GREG_TEST_RAILSCOUT"]).resolve(), Path(os.environ["GREG_TEST_WMI"]).resolve()


def _git_state(path: Path) -> str:
    """What a checkout holds besides its commit: tracked changes and untracked files (ignored ones included)."""
    return subprocess.run(["git", "-C", str(path), "status", "--porcelain", "--ignored", "--untracked-files=all"],
                          capture_output=True, text=True, check=True).stdout


def _ledgers(root: Path):
    """Every file under ``root`` that is an EvidenceLedger (its lines are records with a record_type): its path,
    the constitution its genesis anchors, and the record types it holds."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            path = Path(dirpath) / name
            try:
                if not path.is_file() or path.stat().st_size > 64 * 1024 * 1024:
                    continue
                with path.open("rb") as handle:
                    first = handle.readline(1 << 20)
                record = json.loads(first)
            except (OSError, ValueError):
                continue
            if not isinstance(record, dict) or "record_type" not in record:
                continue
            types, anchor = set(), None
            for line in path.read_bytes().splitlines():
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                types.add(rec.get("record_type"))
                if rec.get("record_type") == "genesis":
                    anchor = (rec.get("payload") or {}).get("constitution_hash")
            yield path, anchor, types


def _claims(value, where="output"):
    """Every authority-claiming key in an organ output, at any depth, whose value is truthy."""
    found = []
    if isinstance(value, dict):
        for k, v in value.items():
            if k in AUTHORITY_KEYS and v:
                found.append(f"{where}.{k}={v!r}")
            found += _claims(v, f"{where}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            found += _claims(v, f"{where}[{i}]")
    return found


def plane_audit(body_home: Path, scanned: list[Path], organ_outputs: list[dict]) -> list[str]:
    """E.G6 (a): what would show a second constitutional plane, or organ output inflating authority. [] if none."""
    body_home = Path(body_home).resolve()
    canonical = (body_home / "ledger.jsonl").resolve()
    anchor = json.loads((body_home / "body.json").read_text())["constitution_hash"]
    findings, seen = [], set()
    for root in [body_home, *scanned]:
        for path, constitution, types in _ledgers(Path(root)):
            path = path.resolve()
            if path in seen:
                continue
            seen.add(path)
            if path == canonical:
                if constitution != anchor:
                    findings.append(f"the Body ledger is anchored to {constitution}, not {anchor}")
                continue
            if constitution is not None and constitution != anchor:
                findings.append(f"{path}: a ledger anchored to another constitution ({constitution})")
            if types & set(GATE_RECORDS):
                findings.append(f"{path}: a second ledger holding {sorted(types & set(GATE_RECORDS))}")
    for out in organ_outputs:
        inputs = out.get("inputs") or {}
        canonical_view = inputs.get("canonical") or {}
        if canonical_view.get("assessment_execution_authority") is not False:
            findings.append("the adapted assessment does not carry execution_authority False")
        if canonical_view.get("assessment_requires_human_approval") is not True:
            findings.append("the adapted assessment does not carry requires_human_approval True")
        if (inputs.get("assessment") or {}).get("requires_human_approval") is not True:
            findings.append("WealthMachine's own assessment does not require human approval")
        appraisal = (inputs.get("railscout") or {}).get("appraisal") or {}
        if appraisal.get("consequence_class", "read_only") != "read_only":
            findings.append(f"RailScout's appraisal claims consequence class {appraisal['consequence_class']}")
        for organ in ("railscout", "packet", "assessment"):
            findings += _claims(inputs.get(organ), organ)
    return findings


def _gate_counts(ledger):
    return {t: len(ledger.by_type(t)) for t in GATE_RECORDS}


def _bound_to_mission(ledger, journal, mission_id):
    """Every Gate receipt on the ledger is one this mission's own records name (a sensor reading or an action)."""
    named = {e.payload["receipt"] for e in journal.replay("mission.observed") + journal.replay("mission.action")
             if e.payload.get("mission_id") == mission_id and e.payload.get("receipt")}
    return {r.hash for r in ledger.by_type("receipt")}, named


@REAL
def test_signed_venture_mission_over_real_organs(tmp_path):
    rs, wmi = _organs()
    before = {p: _git_state(p) for p in (rs, wmi)}
    signal_dir = rs / "examples" / "project-source-packet"
    home, key, body_id, _ = make_body(tmp_path, read_roots=[rs, wmi])
    spec = venture_assessment(railscout_root=str(rs), wmi_root=str(wmi), manifest=str(signal_dir / "manifest.json"),
                              source_root=str(signal_dir))
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    folder = Layout(home).home / "deliveries" / "ventures"
    with Body(home, clock=clock) as body:
        body.boot()
        clock.advance(30)
        assert body.tick()["missions"][0]["state"] == "WAITING", "delivery is outside the read-only cone"
        body.engine.book.rebuild()
        request = body.engine.book.open_requests()[0]
        assert request["authority_requested"]["capability"] == "venture.assess"
        assert not folder.exists(), "no organ ran before the founder's approval"
    drop(home, signed(key, body_id, "DECISION", {"request_id": request["request_id"], "answer": "approve"}))
    with Body(home, clock=clock) as body:
        states = []
        for _ in range(3):
            clock.advance(30)
            states.append(body.tick()["missions"][0]["state"])
        assert states[:2] == ["ACTED", "ACHIEVED"], states
        appraisal = body.journal.replay("mission.appraised")[-1].payload
        assert appraisal["verdict"] == "VERIFIED", appraisal["findings"]
        assert appraisal["checks"]["deliveries_bound_to_evidence"] is True
        memo = next(folder.glob("venture-*.md"))
        text = memo.read_text()
        assert "**Binding verdict: needs_more_evidence**" in text
        assert "caps the engine's 'go'" in text, "the engine's go is capped by RailScout's NEEDS_EVIDENCE"
        done = [e.payload for e in body.journal.replay("mission.action") if e.payload["status"] == "DONE"]
        assert [d["capability"] for d in done] == ["venture.assess"]
        receipt = next(r for r in body.ledger.by_type("receipt") if r.hash == done[0]["receipt"])
        output = receipt.payload["result"]["output"]
        assert output["inputs"]["canonical"]["assessment_execution_authority"] is False
        assert "budget_owner" in output["inputs"]["canonical"]["packet_unresolved"]
        assert output["railscout_status"] == "NEEDS_EVIDENCE" and output["engine_verdict"] == "go"

        ok, why = body.ledger.verify_chain()
        assert ok, why
        counts = _gate_counts(body.ledger)
        assert counts["grant_dispatch"] == counts["receipt"] == counts["outcome"] >= 2, counts
        receipts, named = _bound_to_mission(body.ledger, body.journal, spec["mission_id"])
        assert receipts == named, "every Gate receipt is one this mission recorded, and only those"
        grants = {r.payload["grant_id"] for r in body.ledger.by_type("grant_dispatch")}
        assert {r.payload["grant_id"] for r in body.ledger.by_type("receipt")} == grants
        assert {o.payload["action_ref"] for o in body.ledger.by_type("outcome")} == \
            {r.payload["action_id"] for r in body.ledger.by_type("receipt")}

        # E.G6 (a): one plane. The organs left no ledger, no receipt and no file behind, and claimed no authority.
        assert plane_audit(home, [tmp_path, rs, wmi], [output]) == []
        assert {p: _git_state(p) for p in (rs, wmi)} == before, "the organ checkouts are unchanged"

        memo.write_text(text.replace("**Binding verdict: needs_more_evidence**", "**Binding verdict: go**"))
        verdict = body.appraise(spec["mission_id"])
    assert verdict["verdict"] == "REFUTED" and any("differs from the render" in f for f in verdict["findings"])


def _events(home, prefix):
    ledger, journal = history(home)
    try:
        return [e.payload for e in journal.replay(prefix)]
    finally:
        ledger.close()


def _held_in_dispatch(home, capability):
    """The Gate claimed a dispatch of ``capability`` and holds no receipt for it yet: the organ is running."""
    ledger, _ = history(home)
    try:
        claims = {w.payload["grant_id"] for w in ledger.by_type("witness") if w.payload.get("capability") == capability}
        dispatched = {d.payload["grant_id"] for d in ledger.by_type("grant_dispatch")} & claims
        received = {r.payload["grant_id"] for r in ledger.by_type("receipt")}
        return dispatched - received
    finally:
        ledger.close()


@REAL
def test_supervised_venture_mission_is_reconciled_after_a_kill_inside_its_dispatch(tmp_path):
    if SUPERVISORD is None:
        pytest.skip("supervisord (requirements-dev) not installed; no substitute supervisor is used")
    rs, wmi = _organs()
    before = {p: _git_state(p) for p in (rs, wmi)}
    home, data, key = tmp_path / "body", tmp_path / "data", tmp_path / "founder.pem"
    signal_dir = data / "signal"
    shutil.copytree(rs / "examples" / "project-source-packet", signal_dir)
    # A hold point inside the Gate's dispatch of venture.assess, so the kill lands there on every run: the Body
    # reads each organ's git HEAD (greg.ventures._git_head) after both organs have returned and before the memo is
    # written or the Gate's receipt exists. The Body's PATH names a `git` that, on its first `rev-parse HEAD` of
    # the RailScout checkout, waits until this test releases it; every other call runs the real git at once.
    # No organ code, no GREG code and no organ checkout is changed.
    shim, real_git = tmp_path / "shim", shutil.which("git")
    shim.mkdir()
    reached, released = tmp_path / "hold-reached", tmp_path / "hold-released"
    (shim / "git").write_text(
        "#!/bin/sh\n"
        f'case "$*" in *"{rs}"*"rev-parse HEAD"*)\n'
        f'  if [ ! -e "{reached}" ]; then : > "{reached}"; i=0\n'
        f'    while [ ! -e "{released}" ] && [ $i -lt 1800 ]; do sleep 0.1; i=$((i+1)); done; fi;;\n'
        "esac\n"
        f'exec "{real_git}" "$@"\n')
    (shim / "git").chmod(0o755)
    greg(home, "init", "--read-root", str(rs), "--read-root", str(wmi), "--read-root", str(data))
    public = greg(home, "founder", "keygen", "--key", str(key), "--no-passphrase").stdout.strip()
    greg(home, "founder", "enroll", "--pubkey", public)

    conf = tmp_path / "supervisord.conf"
    (home / "logs").mkdir(exist_ok=True)
    server, ctl = supervisor_endpoint(tmp_path)
    conf.write_text(
        f"[supervisord]\nnodaemon=true\nlogfile={tmp_path / 'supervisord.log'}\npidfile={tmp_path / 'sd.pid'}\n"
        + server +
        "[rpcinterface:supervisor]\nsupervisor.rpcinterface_factory = supervisor.rpcinterface:make_main_rpcinterface\n"
        + ctl
        + service.supervisord_program(home, tick_seconds=0.3))
    supervisor = subprocess.Popen([SUPERVISORD, "-c", str(conf)], cwd=ROOT,
                                  env={**os.environ, "PATH": f"{shim}{os.pathsep}{os.environ.get('PATH', '')}"},
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    try:
        first = wait_for(lambda: heartbeat(home)["state"] == "RUNNING" and heartbeat(home), what="body start")
        greg(home, "mission", "new", "venture-assessment", "--railscout", str(rs), "--wmi", str(wmi),
             "--manifest", str(signal_dir / "manifest.json"), "--source-root", str(signal_dir),
             "--key", str(key), "--no-passphrase")
        request = wait_for(lambda: _events(home, "decision.requested"), what="approval request")[0]
        assert request["kind"] == "APPROVAL" and request["authority_requested"]["capability"] == "venture.assess"
        folder = home.resolve() / "deliveries" / "ventures"
        assert not folder.exists(), "no organ ran before the founder's approval"
        greg(home, "decide", request["request_id"], "approve", "--reason", "assess it",
             "--key", str(key), "--no-passphrase")

        wait_for(reached.exists, what="the Body inside the venture.assess dispatch")
        interrupted = _held_in_dispatch(home, "venture.assess")
        assert len(interrupted) == 1, "the Gate claimed the dispatch and holds no receipt for it"
        assert not folder.exists() or not list(folder.glob("*.md")), "the memo is not written yet"
        assert heartbeat(home)["pid"] == first["pid"]
        os.kill(first["pid"], signal.SIGKILL)
        released.touch()                                    # the orphaned hold exits; later calls pass through
        wait_for(lambda: heartbeat(home)["pid"] != first["pid"] and heartbeat(home)["state"] == "RUNNING",
                 what="supervisor restart")
        question = wait_for(lambda: [r for r in _events(home, "decision.requested") if r["kind"] == "RECONCILIATION"],
                            what="reconciliation question")
        assert len(question) == 1 and question[0]["authority_requested"]["action_id"] == "assess-venture"
        assert question[0]["authority_requested"]["grant_id"] in interrupted
        time.sleep(1.5)                                     # several ticks while it waits on the founder
        actions = [a for a in _events(home, "mission.action") if a["action_id"] == "assess-venture"]
        assert [a["status"] for a in actions] == ["UNCERTAIN"], "no blind redispatch while the outcome is unknown"
        assert not folder.exists() or not list(folder.glob("*.md"))
        assert len([r for r in _events(home, "decision.requested") if r["kind"] == "RECONCILIATION"]) == 1

        greg(home, "decide", question[0]["request_id"], "reconcile_not_executed", "--reason", "killed in the organ",
             "--key", str(key), "--no-passphrase")
        wait_for(lambda: _events(home, "mission.achieved"), timeout=90, what="mission closure")
        appraisal = wait_for(lambda: _events(home, "mission.appraised"), what="independent appraisal")[-1]
        assert appraisal["verdict"] == "VERIFIED", appraisal["findings"]
        assert appraisal["checks"]["deliveries_bound_to_evidence"] is True
        memos = list(folder.glob("venture-*.md"))
        assert len(memos) == 1 and "**Binding verdict: needs_more_evidence**" in memos[0].read_text()
        actions = [a for a in _events(home, "mission.action") if a["action_id"] == "assess-venture"]
        assert [(a["attempt"], a["status"]) for a in actions] == \
            [(0, "UNCERTAIN"), (0, "RECONCILED_NOT_EXECUTED"), (1, "DONE")], actions

        ledger, journal = history(home)
        try:
            ok, why = ledger.verify_chain()
            assert ok, why
            assess = {w.payload["grant_id"] for w in ledger.by_type("witness")
                      if w.payload.get("capability") == "venture.assess"}
            dispatched = [d for d in ledger.by_type("grant_dispatch") if d.payload["grant_id"] in assess]
            receipted = [r for r in ledger.by_type("receipt") if r.payload["grant_id"] in assess]
            assert len(dispatched) == 2 and len(receipted) == 1, "the interrupted claim, then one receipted run"
            assert receipted[0].payload["grant_id"] not in interrupted
            assert sum(1 for o in ledger.by_type("outcome")
                       if o.payload["action_ref"] == receipted[0].payload["action_id"]) == 1
            counts = _gate_counts(ledger)
            assert counts["receipt"] == counts["outcome"] == counts["grant_dispatch"] - 1, counts
            mission_id = actions[-1]["mission_id"]
            receipts, named = _bound_to_mission(ledger, journal, mission_id)
            assert receipts == named, "every Gate receipt is one this mission recorded, and only those"
            output = receipted[0].payload["result"]["output"]
            assert output["inputs"]["canonical"]["assessment_execution_authority"] is False
            assert "budget_owner" in output["inputs"]["canonical"]["packet_unresolved"]
            assert len(journal.replay("body.booted")) == 2 and journal.replay("body.recovered")
        finally:
            ledger.close()
        assert plane_audit(home, [tmp_path, rs, wmi], [output]) == []
        assert {p: _git_state(p) for p in (rs, wmi)} == before, "the organ checkouts are unchanged"

        greg(home, "stop", "--key", str(key), "--no-passphrase")
        wait_for(lambda: heartbeat(home)["state"] == "STOPPED", what="founder stop")
    finally:
        released.touch()
        supervisor.send_signal(signal.SIGTERM)
        try:
            supervisor.wait(timeout=20)
        except subprocess.TimeoutExpired:
            supervisor.kill()


EXPECTED_PIN = os.environ.get("GREG_TEST_EXPECTED_PIN", "4999acff1a69502c05af455fbccfca380cad18ee")
EXPECTED_VERSION = os.environ.get("GREG_TEST_EXPECTED_VERSION", "0.1.2")


@pytest.mark.skipif(not (os.environ.get("GREG_TEST_DALEOBANKS") and os.environ.get("GREG_TEST_WMI")),
                    reason="set GREG_TEST_DALEOBANKS and GREG_TEST_WMI to real organ checkouts with origin/main")
def test_repo_guardian_over_real_checkouts(tmp_path):
    """E.G6 (c): the signed repo-guardian mission reads the real Kernel, DALEOBANKS and WealthMachine checkouts'
    origin/main and finds them consistent on the Kernel boundary pin; it changes none of them."""
    repos = {"kernel": Path(os.environ.get("GREG_TEST_KERNEL", ROOT)).resolve(),
             "dale": Path(os.environ["GREG_TEST_DALEOBANKS"]).resolve(),
             "wmi": Path(os.environ["GREG_TEST_WMI"]).resolve()}
    for role, path in repos.items():
        found = subprocess.run(["git", "-C", str(path), "rev-parse", "--verify", "-q", "refs/remotes/origin/main"],
                               capture_output=True, text=True)
        if found.returncode:
            pytest.skip(f"{role} checkout {path} has no refs/remotes/origin/main (a shallow CI checkout)")
    heads = {r: subprocess.run(["git", "-C", str(p), "rev-parse", "HEAD", "refs/remotes/origin/main"],
                               capture_output=True, text=True, check=True).stdout for r, p in repos.items()}
    home, key, body_id, _ = make_body(tmp_path, read_roots=list(repos.values()))
    spec = repo_guardian(repositories={r: str(p) for r, p in repos.items()}, expected_pin=EXPECTED_PIN,
                         expected_version=EXPECTED_VERSION, cadence_seconds=60)
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        for _ in range(3):
            clock.advance(30)
            body.tick()
        observed = [e.payload for e in body.journal.replay("mission.observed")
                    if e.payload["mission_id"] == "m:repo-guardian"]
        body.engine.book.rebuild()
        requests = body.engine.book.open_requests()
        mission = body.engine.book.missions["m:repo-guardian"]
        receipts = {r.hash: r.payload for r in body.ledger.by_type("receipt")}
    assert observed and all(o["check_id"] == "organs-consistent" and o["passed"] for o in observed), observed
    assert mission.status == "ACTIVE" and not requests, "consistent: the guardian holds and asks nothing"
    rows = receipts[observed[-1]["receipt"]]["result"]["output"]["rows"]
    assert {r["role"] for r in rows} == {"kernel", "dale", "wmi"} and all(r["matches"] for r in rows), rows
    assert not body_actions(home), "the guardian never acts on a repository"
    assert {r: subprocess.run(["git", "-C", str(p), "rev-parse", "HEAD", "refs/remotes/origin/main"],
                              capture_output=True, text=True, check=True).stdout for r, p in repos.items()} == heads


def body_actions(home):
    with Body(home) as body:
        return [e.payload for e in body.journal.replay("mission.action")]


def test_plane_audit_catches_each_violation(tmp_path):
    """The E.G6 (a) audit is not vacuous: each violation it is for, planted one at a time, is reported. Runs
    without the organs (and so in CI)."""
    home, key, body_id, data = make_body(tmp_path)
    clean = {"inputs": {"canonical": {"assessment_execution_authority": False,
                                      "assessment_requires_human_approval": True},
                        "assessment": {"go_no_go": "go", "requires_human_approval": True},
                        "railscout": {"appraisal": {"status": "NEEDS_EVIDENCE", "consequence_class": "read_only"}},
                        "packet": {"audience": ""}}}
    assert plane_audit(home, [tmp_path], [clean]) == []

    def mutated(path, value):
        out = json.loads(json.dumps(clean))
        node = out["inputs"]
        for k in path[:-1]:
            node = node[k]
        node[path[-1]] = value
        return plane_audit(home, [tmp_path], [out])

    assert mutated(("assessment", "execution_authority"), True), "an organ claiming execution authority"
    assert mutated(("assessment", "requires_human_approval"), False)
    assert mutated(("canonical", "assessment_execution_authority"), True)
    assert mutated(("canonical", "assessment_requires_human_approval"), False)
    assert mutated(("railscout", "appraisal", "consequence_class"), "external_contact")
    assert mutated(("packet", "authorized"), True)
    assert mutated(("railscout", "appraisal", "claims"), [{"grant": "g-1"}]), "a claim at any depth"

    from provenance.ledger import EvidenceLedger
    anchor = json.loads((home / "body.json").read_text())["constitution_hash"]
    workspace = tmp_path / "organ-workspace"
    workspace.mkdir()
    foreign = EvidenceLedger("sha256:" + "0" * 64, str(workspace / "organ-ledger.jsonl"))
    foreign.close()
    assert any("another constitution" in f for f in plane_audit(home, [tmp_path], [clean]))
    (workspace / "organ-ledger.jsonl").unlink()
    second = EvidenceLedger(anchor, str(workspace / "shadow.jsonl"))
    second.append("receipt", {"grant_id": "g-1", "action_id": "a-1"})
    second.close()
    assert any("a second ledger holding ['receipt']" in f for f in plane_audit(home, [tmp_path], [clean]))
