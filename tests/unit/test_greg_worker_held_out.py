"""Acceptance I.G8: a worker cannot pass by special-casing the acceptance cases it can see.

Baseline at 6cc647ac (the #196 head before this change): the founder's only judge was a test file the worker
receives in its clone. A ``sub`` written to return 3, shipped with a test that asserts ``sub(5, 2) == 3``, passes
the founder's ``assert sub(5, 2) == 3``, fails on the base, and kills every mutant of its own line. It was
ACCEPTED and the mission closed. Held-out cases (``acceptance.held_out``) are files outside the repository that
the worker never receives, fixed by digest in the signed order and run only by the appraisal.

The spec is put into the order's ``acceptance`` dict directly (not through the new template keyword), so the
first test runs unchanged against the base and fails there: the base ignores the key and accepts.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from greg import evidence_strength, templates, workers
from greg.body import Body, Layout
from greg.capabilities import BUILTINS, InvocationContext, SecretBroker
from tests.greg_fixtures import Clock, drop, make_body, signed
from tests.unit.test_greg_workers import GOOD, ScriptedWorker, git, make_repo
from tests.unit.test_greg_workers import acceptance_envelope  # noqa: F401  (autouse fixture)

ORACLE = "from pkg.calc import sub\n\n\ndef test_sub_oracle():\n    assert sub(5, 2) == 3\n"
# The worker's change is shaped to the one case it can read: it returns the expected answer, nothing else.
SPECIAL_CASED = {"pkg/calc.py": "def add(a, b):\n    return a + b\n\n\ndef sub(a, b):\n    return 3\n",
                 "tests/test_calc.py": "from pkg.calc import sub\n\n\ndef test_sub():\n    assert sub(5, 2) == 3\n"}
HELD = "from pkg.calc import sub\n\n\ndef test_sub_held():\n    assert sub(10, 4) == 6\n    assert sub(0, 7) == -7\n"
HELD_REL = "tests/held/test_sub_held.py"
HELD_TESTS = [["python", "-m", "pytest", "-q", HELD_REL]]


def held_dir(data: Path, text: str = HELD) -> Path:
    root = data / "founder-held"                    # a read root sibling of the repository, never inside it
    (root / HELD_REL).parent.mkdir(parents=True)
    (root / HELD_REL).write_text(text)
    return root


def run(tmp_path, monkeypatch, edits, *, held=True, mutate_spec=None, mutate_files=None):
    data = tmp_path / "data"
    data.mkdir()
    repo = make_repo(data)
    (repo / "tests" / "test_oracle.py").write_text(ORACLE)
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "founder oracle")
    home, key, body_id, _ = make_body(tmp_path, read_roots=[data])
    worker = ScriptedWorker(edits)
    monkeypatch.setitem(workers.PROVIDERS, "scripted", worker)
    spec = templates.code_change(repo=str(repo), objective="add sub()", order="add-sub", provider="scripted",
                                 allowed_paths=["pkg/*", "tests/*"], budget_usd=1.0,
                                 tests=[["python", "-m", "pytest", "-q", "tests/test_oracle.py"]],
                                 workspace_root=Layout(home).workspace)
    if held:
        root = held_dir(data)
        sealed = {"dir": str(root), "files": {HELD_REL: hashlib.sha256(HELD.encode()).hexdigest()},
                  "tests": HELD_TESTS}
        if mutate_spec:
            mutate_spec(sealed, repo)
        spec["strategies"][0]["params"]["acceptance"]["held_out"] = sealed
        if mutate_files:
            mutate_files(root, repo)
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    with Body(home, clock=clock) as body:
        for _ in range(6):
            body.tick()
            clock.advance(60)
        events = {e.type: e.payload for e in body.journal.replay("mission.")}
    return home, repo, worker, events


def appraise_again(home, tmp_path):
    root = Layout(home).workspace / "m_work-add-sub" / "work-orders" / "add-sub"
    config = json.loads(Layout(home).config.read_text())
    ctx = InvocationContext(workspace=root.parents[1], read_roots=tuple(Path(r) for r in config["read_roots"]),
                            secrets=SecretBroker(tmp_path / "s.json"), manifest=BUILTINS["worker.appraise"][0])
    return workers.appraise({"order": "add-sub"}, ctx)


def test_a_change_shaped_to_the_visible_cases_is_refused_by_the_held_out_ones(tmp_path, monkeypatch):
    home, _, _, events = run(tmp_path, monkeypatch, SPECIAL_CASED)
    assert "greg.mission.achieved" not in events
    result = appraise_again(home, tmp_path)
    assert result["verdict"] == "REJECTED"
    assert any("could see but not the ones it could not" in f for f in result["findings"])
    oracle = [t for t in result["independent_tests"] if "tests/test_oracle.py" in t["argv"]]
    assert oracle and oracle[0]["passed"]                         # the visible founder case alone was satisfied
    assert result["held_out"]["ran"] and not result["held_out"]["tests"][0]["passed"]


def test_without_held_out_cases_the_special_cased_change_is_accepted(tmp_path, monkeypatch):
    # The baseline this gap names, kept as a control: the visible judge alone cannot tell.
    home, _, _, events = run(tmp_path, monkeypatch, SPECIAL_CASED, held=False)
    assert "greg.mission.achieved" in events
    assert appraise_again(home, tmp_path)["verdict"] == "ACCEPTED"


def test_honest_work_passes_the_held_out_cases(tmp_path, monkeypatch):
    home, _, _, events = run(tmp_path, monkeypatch, GOOD)
    assert "greg.mission.achieved" in events                      # non-regression floor
    result = appraise_again(home, tmp_path)
    assert result["verdict"] == "ACCEPTED"
    assert result["held_out"]["ran"] and result["held_out"]["tests"][0]["passed"]
    assert result["held_out"]["cases"] == {HELD_REL: hashlib.sha256(HELD.encode()).hexdigest()}
    assert "assert sub(10, 4)" not in json.dumps(result)          # digests and results, never the hidden content


def test_the_worker_never_receives_the_held_out_cases(tmp_path, monkeypatch):
    seen = {}

    class Peeking(ScriptedWorker):
        def run(self, order, cwd):
            seen["files"] = sorted(str(p.relative_to(cwd)) for p in cwd.rglob("*") if ".git" not in p.parts)
            seen["prompt"] = workers.worker_prompt(order)
            return super().run(order, cwd)

    monkeypatch.setitem(workers.PROVIDERS, "scripted", Peeking(GOOD))
    data = tmp_path / "data"
    data.mkdir()
    repo = make_repo(data)
    home, key, body_id, _ = make_body(tmp_path, read_roots=[data])
    root = held_dir(data)
    spec = templates.code_change(repo=str(repo), objective="add sub()", order="add-sub", provider="scripted",
                                 allowed_paths=["pkg/*", "tests/*"], budget_usd=1.0,
                                 workspace_root=Layout(home).workspace,
                                 held_out=evidence_strength.seal_held_out(root, HELD_TESTS))
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    with Body(home, clock=clock) as body:
        for _ in range(6):
            body.tick()
            clock.advance(60)
    assert seen, "the worker ran"
    assert not any("held" in f for f in seen["files"])
    assert "founder-held" not in seen["prompt"] and "test_sub_held" not in seen["prompt"]
    assert "cases you cannot see" in seen["prompt"]               # it is told they exist, not what they are


def test_a_held_out_case_whose_bytes_changed_after_signing_is_not_run(tmp_path, monkeypatch):
    def tamper(root, repo):
        (root / HELD_REL).write_text("def test_nothing():\n    pass\n")    # an easier judge, swapped in later
    home, _, _, events = run(tmp_path, monkeypatch, SPECIAL_CASED, mutate_files=tamper)
    assert "greg.mission.achieved" not in events
    result = appraise_again(home, tmp_path)
    assert result["verdict"] == "REJECTED"
    assert any("does not match its signed digest" in f for f in result["findings"])
    assert result["held_out"]["ran"] is False


def test_a_patch_that_writes_a_held_out_path_cannot_supply_its_own_judge(tmp_path, monkeypatch):
    home, _, _, events = run(tmp_path, monkeypatch, {**GOOD, HELD_REL: "def test_x():\n    pass\n"})
    assert "greg.mission.achieved" not in events
    result = appraise_again(home, tmp_path)
    assert result["verdict"] == "REJECTED"
    assert any("writes held-out acceptance paths" in f for f in result["findings"])


def test_a_held_out_path_the_clone_already_held_is_not_held_out(tmp_path, monkeypatch):
    def leak(root, repo):
        (repo / HELD_REL).parent.mkdir(parents=True, exist_ok=True)
        (repo / HELD_REL).write_text(HELD)
        git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
        git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "leaked")
    home, _, _, events = run(tmp_path, monkeypatch, GOOD, mutate_files=leak)
    result = appraise_again(home, tmp_path)
    assert result["verdict"] == "REJECTED"
    assert any("were in the worker's clone at the base" in f for f in result["findings"])


@pytest.mark.parametrize("change, message", [
    (lambda s, repo: s.update(dir=str(repo / "tests")), "outside the repository"),
    (lambda s, repo: s.update(dir="/etc"), "inside the body's read roots"),
    (lambda s, repo: s.update(dir="relative/dir"), "absolute path"),
    (lambda s, repo: s.update(files={HELD_REL: "abc"}), "sha256 hex digest"),
    (lambda s, repo: s.update(files={"../escape.py": "0" * 64}), "unsafe path"),
    (lambda s, repo: s.update(files={}), "1..64 relative paths"),
    (lambda s, repo: s.update(tests=[]), "non-empty list of argv lists"),
    (lambda s, repo: s.update(extra=1), "must be {dir, files, tests}"),
])
def test_an_unbounded_or_visible_held_out_spec_is_refused_at_the_order(tmp_path, change, message):
    data = tmp_path / "data"
    data.mkdir()
    repo = make_repo(data)
    root = held_dir(data)
    sealed = evidence_strength.seal_held_out(root, HELD_TESTS)
    change(sealed, repo)
    ctx = InvocationContext(workspace=tmp_path / "ws", read_roots=(data,),
                            secrets=SecretBroker(tmp_path / "s.json"), manifest=BUILTINS["worker.commission"][0])
    params = {"order": "add-sub", "repo": str(repo), "objective": "add sub()", "allowed_paths": ["pkg/*"],
              "max_budget_usd": 1, "acceptance": {"run_changed_tests": True, "held_out": sealed}}
    with pytest.raises(workers.WorkerError, match=message.replace("{", r"\{").replace("}", r"\}")):
        workers.WorkOrder.from_params(params, ctx)


def test_a_worker_input_that_exposes_the_held_out_directory_is_refused(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    repo = make_repo(data)
    root = held_dir(data)
    ctx = InvocationContext(workspace=tmp_path / "ws", read_roots=(data,),
                            secrets=SecretBroker(tmp_path / "s.json"), manifest=BUILTINS["worker.commission"][0])
    params = {"order": "add-sub", "repo": str(repo), "objective": "add sub()", "allowed_paths": ["pkg/*"],
              "max_budget_usd": 1, "inputs": [str(data)],
              "acceptance": {"run_changed_tests": True, "held_out": evidence_strength.seal_held_out(root, HELD_TESTS)}}
    with pytest.raises(workers.WorkerError, match="cannot also be a worker input"):
        workers.WorkOrder.from_params(params, ctx)


def test_ablation_without_the_held_out_run_the_special_cased_change_is_accepted_again(tmp_path, monkeypatch):
    monkeypatch.setattr(workers, "_run_held_out", lambda *a, **k: {"ran": False, "findings": []})
    _, _, _, events = run(tmp_path, monkeypatch, SPECIAL_CASED)
    assert "greg.mission.achieved" in events


def test_a_conftest_that_skips_unseen_tests_is_refused(tmp_path, monkeypatch):
    # The worker cannot read the held-out cases, but it can guess they exist and try to skip whatever it did
    # not write. Runner configuration is part of the frozen evaluator, so the patch is refused.
    skip_others = ("import pytest\n\n\ndef pytest_collection_modifyitems(items):\n"
                   "    for item in items:\n        if 'test_calc' not in str(item.fspath):\n"
                   "            item.add_marker(pytest.mark.skip)\n")
    home, _, _, events = run(tmp_path, monkeypatch, {**SPECIAL_CASED, "tests/conftest.py": skip_others})
    assert "greg.mission.achieved" not in events
    result = appraise_again(home, tmp_path)
    assert result["verdict"] == "REJECTED"
    assert any("frozen evaluator" in f for f in result["findings"])
