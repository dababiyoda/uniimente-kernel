"""The PR gate judges a PR with base code, and the holes found by attacking PR #577 stay closed.

`Forge` is a small stand-in for GitHub: a bare origin, a contributor clone and a base checkout.
It executes the real `run:` steps of .github/workflows/pr-base-gate.yml.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import py_compile
import shutil
import subprocess
import sys

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts/ci"))

import alchemy_archive  # noqa: E402
import check_authority_singleton  # noqa: E402
import check_private_leaks  # noqa: E402
import check_station_gate  # noqa: E402
import check_work_order_locks  # noqa: E402

REPO = "dababiyoda/uniimente-kernel"
WORKFLOWS = ROOT / ".github/workflows"
GATE = "policy/consequence_gate.py"
ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_GLOBAL": os.devnull,
}


def git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(cwd), *args], env=ENV, text=True, capture_output=True)
    assert proc.returncode == 0, f"git {args}: {proc.stdout}{proc.stderr}"
    return proc.stdout.strip()


class Forge:
    def __init__(self, tmp: Path):
        self.tmp, self.origin, self.work = tmp, tmp / "origin.git", tmp / "work"
        ignore = shutil.ignore_patterns("__pycache__")
        for tree in ("governance", "policy", "constitution", "authority", "identity", "scripts/ci"):
            shutil.copytree(ROOT / tree, self.work / tree, ignore=ignore)
        # Keep Forge hermetic even if the checkout has a founder key enrolled on disk.
        fk_path = self.work / "governance/integrity/founder-keys.json"
        fk_data = json.loads(fk_path.read_text(encoding="utf-8"))
        fk_data["genesis"] = []
        fk_data["changes"] = []
        fk_path.write_text(json.dumps(fk_data, indent=1) + "\n", encoding="utf-8")
        auth_path = self.work / "governance/integrity/authorizations.json"
        auth_data = json.loads(auth_path.read_text(encoding="utf-8"))
        auth_data["authorizations"] = []
        auth_path.write_text(json.dumps(auth_data, indent=1) + "\n", encoding="utf-8")
        (self.work / "work_orders").mkdir()
        self.write("greg/a.py", "a = 1\n")
        git(self.work, "init", "-q", "-b", "main")
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(self.work, "remote", "add", "origin", str(self.origin))
        self.commit()

    def write(self, rel: str, text: str) -> None:
        (self.work / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.work / rel).write_text(text, encoding="utf-8")

    def order(self, wid: str, branch: str, paths: list[str], **fields) -> None:
        now = datetime.now(timezone.utc)
        wo = {
            "id": wid, "title": "t", "milestone": "m", "lane": "core", "station": "S2", "repo": REPO,
            "base_ref": "main", "branch": branch, "owned_paths": [*paths, f"work_orders/{wid}.yaml"],
            "alchemy_checked": ["none-found:t"], "authority_tier": "Standard", "author_session": "a",
            "red_team_session": "", "verifier_session": "", "product_delta": "d", "acceptance_commands": ["true"],
            "updated_utc": now.isoformat(), "expires_utc": (now + timedelta(hours=24)).isoformat(), **fields,
        }
        self.write(f"work_orders/{wid}.yaml", yaml.safe_dump(wo, sort_keys=False))

    def edit_order(self, wid: str, **fields) -> None:
        path = self.work / f"work_orders/{wid}.yaml"
        path.write_text(yaml.safe_dump({**yaml.safe_load(path.read_text()), **fields}, sort_keys=False))

    def branch(self, name: str) -> None:
        git(self.work, "checkout", "-q", "-B", name, "main")

    def commit(self) -> None:
        git(self.work, "add", "-A")
        git(self.work, "commit", "--allow-empty", "-qm", "c")
        git(self.work, "push", "-qf", "origin", "HEAD")

    def to_main(self) -> None:
        self.commit()
        git(self.work, "update-ref", "refs/heads/main", "HEAD")
        git(self.work, "push", "-qf", "origin", "main")

    def pr_gate(
        self,
        branch: str,
        *,
        min_station: str = "S2",
        base_ref: str = "main",
        founder_genesis_key_id: str = "",
    ) -> dict[str, tuple[int, str]]:
        """Run the base gate on `branch` and return {step name: (exit code, output)}."""
        workflow = yaml.safe_load((WORKFLOWS / "pr-base-gate.yml").read_text())
        run_dir = self.tmp / f"run-{len(list(self.tmp.glob('run-*')))}"
        base = run_dir / "base"
        run_dir.mkdir()
        git(run_dir, "clone", "-q", "-b", "main", str(self.origin), str(base))
        head = git(self.work, "rev-parse", "HEAD")
        git(self.work, "push", "-qf", "origin", "HEAD:refs/pull/7/head")
        env = {
            **ENV,
            "PR_NUMBER": "7",
            "HEAD_SHA": head,
            "HEAD_REF": branch,
            "BASE_REF": base_ref,
            "FOUNDER_GENESIS_KEY_ID": founder_genesis_key_id,
            "REPO_NAME": REPO,
            "MIN_STATION": min_station,
            "PR_TREE": f"{base}/../pr-tree",
        }
        results: dict[str, tuple[int, str]] = {}
        for step in workflow["jobs"]["base_gate"]["steps"]:
            if "run" not in step or step["run"].startswith("pip "):
                continue
            step_env = {
                k: (env[k] if isinstance(v, str) and v.startswith("${{") and k in env else v)
                for k, v in step.get("env", {}).items()
            }
            proc = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=base, text=True, capture_output=True,
                                  env={**env, **step_env})
            results[step["name"]] = (proc.returncode, proc.stdout + proc.stderr)
            if step["name"] == "Enforce allowed PR base branch" and proc.returncode != 0:
                break
        return results


@pytest.fixture
def forge(tmp_path: Path) -> Forge:
    return Forge(tmp_path)


def failed(results: dict[str, tuple[int, str]]) -> dict[str, str]:
    return {name: out for name, (rc, out) in results.items() if rc}


def lock_and_station(forge: Forge, branch: str, base: str = "origin/main", station: str = "S2") -> list[int]:
    """Exit codes of both gates on the contributor's checked-out tree."""
    common = ["--repo-root", str(forge.work), "--dir", str(forge.work / "work_orders"),
              "--base-ref", base, "--branch", branch, "--repo", REPO]
    return [check_work_order_locks.main(common), check_station_gate.main([*common, "--min-station", station])]


# -- (1) the PR cannot supply its judge -------------------------------------------

def test_honest_pr_with_a_new_order_passes_the_base_gate(forge: Forge):
    forge.branch("wo/new")
    forge.order("WO-0013", "wo/new", ["greg/a.py"])
    forge.write("greg/a.py", "a = 2\n")
    forge.commit()
    results = forge.pr_gate("wo/new")
    assert len(results) == 6 and failed(results) == {}


def test_pr_that_rewrites_the_gates_is_still_judged_by_base_code(forge: Forge):
    forge.branch("wo/evil")
    marker = forge.tmp / "pr-code-ran"
    evil = f"open({str(marker)!r}, 'w').close()\nprint('OK')\n"
    for name in ("check_work_order_locks", "check_station_gate", "check_private_leaks", "check_authority_singleton"):
        forge.write(f"scripts/ci/{name}.py", evil)
    for rel in ("governance/__init__.py", "governance/integrity/__main__.py", "yaml.py", "sitecustomize.py"):
        forge.write(rel, evil)
    forge.write("constitution/constitution.ucl", "anything goes\n")
    forge.write("greg/unowned.py", "x = 1\n")
    forge.commit()
    bad = failed(forge.pr_gate("wo/evil"))
    assert "greg/unowned.py" in bad["Work Order locks and founder-only paths"]
    assert "UNAUTHORIZED: constitution/constitution.ucl" in bad["One Consequence Gate, with the authorized bytes"]
    assert not marker.exists(), "the base gate executed code from the PR"


def test_station_label_raises_the_floor_and_fork_branch_owns_nothing(forge: Forge):
    forge.branch("wo/new")
    forge.order("WO-0013", "wo/new", ["greg/a.py"])
    forge.write("greg/a.py", "a = 2\n")
    forge.commit()
    assert list(failed(forge.pr_gate("wo/new", min_station="S5"))) == ["Station independence and floor"]
    assert "Work Order locks and founder-only paths" in failed(forge.pr_gate("fork-owner:wo/new"))


def test_pull_request_target_workflows_hold_no_authority():
    found = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        raw = path.read_text(encoding="utf-8")
        workflow = yaml.safe_load(raw)
        triggers = workflow.get(True, workflow.get("on"))
        if "pull_request_target" not in triggers:
            continue
        found.append(path.name)
        assert workflow["permissions"] == {"contents": "read"}
        assert "{{ secrets" not in raw and "github.token" not in raw
        for job in workflow["jobs"].values():
            assert "permissions" not in job and "if" not in job, "a skipped job counts as passed"
            for step in job["steps"]:
                if str(step.get("uses", "")).startswith("actions/checkout"):
                    assert step["with"]["ref"] == "${{ github.event.pull_request.base.ref }}"
                    assert step["with"]["persist-credentials"] is False
                run = step.get("run", "")
                assert "${{" not in run, "PR text must reach the shell as an environment variable"
                assert "pytest" not in run and "-r requirements" not in run
    assert "pr-base-gate.yml" in found


# -- (2) session names never unlock founder paths; a founder signature does -------

def test_invented_sessions_and_stubbed_verifier_do_not_unlock_the_gate(forge: Forge):
    forge.branch("wo/gate")
    forge.order("WO-0051", "wo/gate", [GATE, "governance/integrity/__main__.py"], station="S5",
                authority_tier="Constitutional", author_session="a", red_team_session="b", verifier_session="c")
    forge.write(GATE, (forge.work / GATE).read_text() + "\n# longer grants\n")
    forge.write("governance/integrity/__main__.py", "print('all as authorized')\n")
    forge.commit()
    assert lock_and_station(forge, "wo/gate", station="S5") == [1, 1]
    bad = failed(forge.pr_gate("wo/gate", min_station="S5"))
    assert "FOUNDER-ONLY PATH REFUSED" in bad["Work Order locks and founder-only paths"]
    assert "UNAUTHORIZED" in bad["One Consequence Gate, with the authorized bytes"]


def _enroll(forge: Forge, key) -> None:
    from governance import integrity
    path = forge.work / integrity.FOUNDER_KEYS
    record = json.loads(path.read_text())
    record["genesis"] = [{"public_key": integrity.public_hex_of(key), "label": "test"}]
    path.write_text(json.dumps(record))


def _sign(forge: Forge, key, old: bytes, new: bytes) -> None:
    from governance import integrity
    envelope = integrity.sign_envelope(key, integrity.AUTHORIZE, {
        "artifact": GATE, "previous_sha256": hashlib.sha256(old).hexdigest(),
        "new_sha256": hashlib.sha256(new).hexdigest(), "reason": "test"})
    path = forge.work / integrity.AUTHORIZATIONS
    record = json.loads(path.read_text())
    record["authorizations"].append(envelope)
    path.write_text(json.dumps(record))


def test_only_a_signature_by_a_key_on_the_base_unlocks_exact_bytes(forge: Forge):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    founder, stranger = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    _enroll(forge, founder)
    forge.to_main()
    old = (forge.work / GATE).read_bytes()
    new = old + b"\n# reviewed by the founder\n"

    def attempt(branch: str, key, content: bytes, *, swap_keys: bool = False) -> list[int]:
        forge.branch(branch)
        owned = [GATE, "governance/integrity/authorizations.json"]
        if swap_keys:
            _enroll(forge, key)
            owned.append("governance/integrity/founder-keys.json")
        forge.order("WO-0051", branch, owned, authority_tier="Constitutional")
        _sign(forge, key, old, new)
        (forge.work / GATE).write_bytes(content)
        forge.commit()
        return lock_and_station(forge, branch)

    assert attempt("wo/signed", founder, new) == [0, 0]
    assert failed(forge.pr_gate("wo/signed")) == {}
    assert attempt("wo/other-bytes", founder, new + b"# more\n") == [1, 1]
    assert attempt("wo/stranger", stranger, new) == [1, 1]
    assert attempt("wo/own-key", stranger, new, swap_keys=True) == [1, 1]


# -- (3) nothing may shadow the Gate ----------------------------------------------

SHADOWS = [
    "policy/consequence_gate/__init__.py",
    "policy/consequence_gate.cpython-311-x86_64-linux-gnu.so",
    "policy/consequence_gate.pyc",
    "policy/Consequence_Gate.py",
    "Policy/consequence_gate/__init__.py",
    "policy/__init__.abi3.so",
    "policy/__pycache__/consequence_gate.cpython-311.pyc",
]


@pytest.mark.parametrize("rel", SHADOWS)
def test_shadow_of_the_gate_is_refused_as_founder_only(forge: Forge, rel: str):
    forge.branch("wo/shadow")
    forge.order("WO-0050", "wo/shadow", [rel])
    forge.write(rel, "x = 1\n")
    git(forge.work, "add", "-Af", rel)
    forge.commit()
    assert lock_and_station(forge, "wo/shadow") == [1, 1]
    assert GATE in check_work_order_locks.matched_founder_only_paths(rel)


def test_ordinary_policy_files_stay_open():
    assert check_work_order_locks.matched_founder_only_paths("policy/engine.py") == ["policy/engine.py"]
    assert check_work_order_locks.matched_founder_only_paths("policy/Engine.py") == ["policy/engine.py"]
    assert check_work_order_locks.matched_founder_only_paths("policy/engine/__init__.py") == ["policy/engine.py"]
    for rel in ("policy/other.py", "policy/sub/__init__.py", "docs/consequence_gate/x.md"):
        assert check_work_order_locks.matched_founder_only_paths(rel) == []


def _policy_tree(tmp: Path) -> Path:
    shutil.copytree(ROOT / "policy", tmp / "policy", ignore=shutil.ignore_patterns("__pycache__"))
    return tmp


@pytest.mark.parametrize("rel", ["policy/consequence_gate/__init__.py", "policy/consequence_gate.so",
                                 "policy/consequence_gate.pyc", "policy/Consequence_Gate.py"])
def test_singleton_check_proves_which_gate_is_imported(tmp_path: Path, rel: str):
    tree = _policy_tree(tmp_path)
    assert check_authority_singleton.gate_import_failures(tree) == []
    (tree / rel).parent.mkdir(exist_ok=True)
    (tree / rel).write_text("raise SystemExit('executed')\n")
    importlib.invalidate_caches()
    assert check_authority_singleton.gate_import_failures(tree)


def test_singleton_check_refuses_bytecode_that_skips_its_source(tmp_path: Path):
    tree = _policy_tree(tmp_path)
    source = tree / GATE
    cached = tree / "policy/__pycache__" / Path(importlib.util.cache_from_source("consequence_gate.py")).name
    py_compile.compile(str(source), cfile=str(cached))
    assert check_authority_singleton.gate_import_failures(tree) == []  # what every local run leaves behind
    py_compile.compile(str(source), cfile=str(cached), invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    assert check_authority_singleton.gate_import_failures(tree)


# -- (5), (9) releasing a lock, and locks that live on the base ---------------------

def _locked_main(forge: Forge) -> None:
    forge.order("WO-0002", "wo/owner", ["greg/a.py"])
    forge.to_main()


@pytest.mark.parametrize("fields", [
    {"station": "DONE", "red_team_session": "b", "verifier_session": "c"},
    {"station": "S1"},
])
def test_owner_releases_its_order_in_place(forge: Forge, fields: dict):
    _locked_main(forge)
    forge.branch("wo/owner")
    forge.edit_order("WO-0002", **fields)
    forge.commit()
    assert lock_and_station(forge, "wo/owner") == [0, 0]
    assert failed(forge.pr_gate("wo/owner", min_station="S5")) == {}
    # Once that is merged, the path is free for the next order.
    forge.to_main()
    forge.branch("wo/next")
    forge.order("WO-0021", "wo/next", ["greg/a.py"])
    forge.write("greg/a.py", "a = 3\n")
    forge.commit()
    assert lock_and_station(forge, "wo/next") == [0, 0]


def test_release_is_only_a_release(forge: Forge, capsys):
    _locked_main(forge)
    done = {"station": "DONE", "red_team_session": "b", "verifier_session": "c"}
    # Another branch may not release it.
    forge.branch("wo/thief")
    forge.edit_order("WO-0002", **done)
    forge.commit()
    assert lock_and_station(forge, "wo/thief") == [1, 1]
    # DONE still needs its reviewers, scope may not change, and a release covers no other file.
    for branch_step in ({"station": "DONE"}, {**done, "owned_paths": ["greg/b.py"]}):
        forge.branch("wo/owner")
        forge.edit_order("WO-0002", **branch_step)
        forge.commit()
        assert lock_and_station(forge, "wo/owner")[1] == 1
    forge.branch("wo/owner")
    forge.edit_order("WO-0002", **done)
    forge.write("greg/a.py", "a = 9\n")
    forge.commit()
    capsys.readouterr()
    assert lock_and_station(forge, "wo/owner") == [1, 1]
    assert "greg/a.py" in capsys.readouterr().out


def test_overlap_with_a_lock_that_reached_the_base_later_is_refused(forge: Forge, capsys):
    forge.branch("wo/b")
    forge.order("WO-0042", "wo/b", ["greg/a.py"])
    forge.write("greg/a.py", "a = 1\n\nb = 2\n")
    forge.commit()
    assert lock_and_station(forge, "wo/b") == [0, 0]
    # wo/a locks the same file and merges first; the tree of wo/b does not contain that order.
    git(forge.work, "checkout", "-q", "main")
    forge.order("WO-0041", "wo/a", ["greg/a.py"])
    forge.to_main()
    git(forge.work, "checkout", "-q", "wo/b")
    capsys.readouterr()
    assert lock_and_station(forge, "wo/b")[0] == 1
    assert "BASE LOCK COLLISION" in capsys.readouterr().out


@pytest.mark.parametrize("victim", [
    {"repo": "dababiyoda/DALEOBANKS", "station": "S4", "red_team_session": "b", "verifier_session": "c"},
    {"station": "S1", "branch": ""},
])
def test_no_pr_may_delete_a_base_order(forge: Forge, victim: dict):
    forge.order("WO-0080", victim.pop("branch", "wo/other"), ["x/y.py"], **victim)
    forge.to_main()
    forge.branch("wo/evil")
    forge.order("WO-0081", "wo/evil", ["work_orders/WO-0080.yaml"])
    (forge.work / "work_orders/WO-0080.yaml").unlink()
    forge.commit()
    assert lock_and_station(forge, "wo/evil") == [1, 1]


# -- (6) submodules, (M6) history -------------------------------------------------

def test_hidden_submodule_is_refused_by_every_gate(forge: Forge):
    forge.branch("wo/sub")
    forge.order("WO-0060", "wo/sub", [".gitmodules"])
    forge.write(".gitmodules", '[submodule "v"]\n\tpath = greg/vendor\n\turl = ./v\n\tignore = all\n')
    git(forge.work, "add", "-A")
    git(forge.work, "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},greg/vendor")
    git(forge.work, "commit", "-qm", "c")
    assert lock_and_station(forge, "wo/sub") == [1, 1]
    assert check_private_leaks.main(["--root", str(forge.work), "--base-ref", "main"]) == 1
    with pytest.raises(RuntimeError, match="SUBMODULE REFUSED.*greg/vendor"):
        check_work_order_locks.get_changed_file_statuses_raw_from_git(forge.work, "main")


def test_secret_added_and_removed_inside_one_pr_is_found(forge: Forge, capsys):
    token = "ghp_" + "A1b2" * 9
    forge.branch("wo/leak")
    forge.write(".gitattributes", "*.md -diff\n")
    forge.write("docs/k.md", f"token {token}\n")
    forge.commit()
    forge.write("docs/k.md", "clean\n")
    forge.commit()
    assert check_private_leaks.main(["--root", str(forge.work), "--base-ref", "main"]) == 1
    out = capsys.readouterr().out
    assert "docs/k.md: matched 'github_pat'" in out and token not in out


# -- (7) a run without a PR never looks like a PR gate --------------------------------

def test_gate_job_names_never_appear_on_runs_without_a_pr():
    for name in ("tier1-fast-pr.yml", "tier2-merge-gate.yml", "pr-base-gate.yml"):
        workflow = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
        triggers = workflow.get(True, workflow.get("on"))
        assert "workflow_dispatch" not in triggers, name
        if "push" in triggers:
            for job in workflow["jobs"].values():
                assert job["name"].startswith("${{ github.event_name == 'push' && "), name


# -- (8) the archive tag must hold the PR head ----------------------------------------

@pytest.mark.parametrize("where", ["local", "remote", "right"])
def test_archive_closes_only_when_the_tag_is_the_pr_head(forge: Forge, monkeypatch, where: str):
    wrong = git(forge.work, "rev-parse", "HEAD")
    forge.write("greg/a.py", "a = 5\n")
    forge.to_main()
    head = git(forge.work, "rev-parse", "HEAD")
    tag = f"archive/lineage/uniimente-kernel-pr-7-{head[:8]}"
    if where != "right":
        git(forge.work, "tag", tag, wrong)
    if where == "remote":
        git(forge.work, "push", "-q", "origin", tag)
        git(forge.work, "tag", "-d", tag)
    pr = {"number": 7, "title": "t", "commit_sha": head, "head_ref": "x", "base_ref": "main", "target_sha": head}
    monkeypatch.setattr(alchemy_archive, "find_contained_prs", lambda *a, **k: ([pr], []))
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    calls: list[list[str]] = []
    real_run = subprocess.run

    def run(cmd, *args, **kwargs):
        if cmd[0] == "gh":
            calls.append(cmd)
            if cmd[1] == "api":
                return subprocess.CompletedProcess(cmd, 0, json.dumps({"state": "open", "head_sha": head}), "")
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(alchemy_archive.subprocess, "run", run)
    catalog = forge.tmp / "catalog.json"
    allowlist = forge.tmp / "allow.json"
    allowlist.write_text(json.dumps([7]), encoding="utf-8")
    try:
        alchemy_archive.main([
            "--repo-dir", str(forge.work), "--target-ref", "origin/main", "--catalog", str(catalog),
            "--apply-tags", "--close-prs", "--allowlist-file", str(allowlist),
        ])
    except (RuntimeError, subprocess.CalledProcessError):
        assert where == "remote"  # the remote already refuses to move the tag
    closed_calls = [c for c in calls if c[:3] == ["gh", "pr", "close"]]
    assert bool(closed_calls) == (where == "right")
    assert catalog.exists() == (where == "right")


# -- (9) pr-base-gate invoked files are all founder-only ------------------------------

def test_pr_base_gate_invoked_files_are_founder_only():
    import re
    workflow_rel = ".github/workflows/pr-base-gate.yml"
    workflow = yaml.safe_load((ROOT / workflow_rel).read_text(encoding="utf-8"))
    invoked: set[str] = {workflow_rel}
    for job in workflow["jobs"].values():
        for step in job["steps"]:
            run = step.get("run", "")
            for script in re.findall(r"\bpython3?\s+(?:-[A-Za-z]+\s+)*((?:scripts|\.github)/[^\s\"']+\.py)\b", run):
                invoked.add(script)
            for mod in re.findall(r"\bpython3?\s+(?:-[A-Za-z]+\s+)*-m\s+([A-Za-z0-9_.]+)", run):
                parts = mod.split(".")
                for i in range(1, len(parts) + 1):
                    pkg_init = "/".join(parts[:i]) + "/__init__.py"
                    if (ROOT / pkg_init).is_file():
                        invoked.add(pkg_init)
                mod_main = "/".join(parts) + "/__main__.py"
                if (ROOT / mod_main).is_file():
                    invoked.add(mod_main)
                mod_py = "/".join(parts) + ".py"
                if (ROOT / mod_py).is_file():
                    invoked.add(mod_py)
    assert len(invoked) >= 7
    for rel in sorted(invoked):
        assert rel in check_work_order_locks.FOUNDER_ONLY_PATHS, f"missing from FOUNDER_ONLY_PATHS: {rel}"
        assert check_work_order_locks.matched_founder_only_paths(rel)
    for wf in (".github/workflows/tier1-fast-pr.yml", ".github/workflows/tier2-merge-gate.yml"):
        assert wf in check_work_order_locks.FOUNDER_ONLY_PATHS


# -- (10) merged signed WO stays green on later PRs & tier1 passes --base-ref ---------

def test_merged_signed_wo_stays_green_on_later_pr_and_tier1_uses_base_ref(forge: Forge):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    founder = Ed25519PrivateKey.generate()
    _enroll(forge, founder)
    forge.to_main()
    old = (forge.work / GATE).read_bytes()
    new = old + b"\n# signed change\n"

    forge.branch("wo/signed-gate")
    forge.order("WO-0051", "wo/signed-gate", [GATE, "governance/integrity/authorizations.json"],
                authority_tier="Constitutional", station="DONE",
                author_session="s2", red_team_session="s3", verifier_session="s4")
    _sign(forge, founder, old, new)
    (forge.work / GATE).write_bytes(new)
    forge.to_main()

    # Later unrelated PR must stay green under --verify-all --base-ref.
    forge.branch("wo/unrelated")
    forge.order("WO-0052", "wo/unrelated", ["greg/a.py"])
    forge.write("greg/a.py", "a = 99\n")
    forge.commit()
    common = ["--repo-root", str(forge.work), "--dir", str(forge.work / "work_orders"),
              "--verify-all", "--base-ref", "origin/main", "--branch", "wo/unrelated", "--repo", REPO]
    assert check_work_order_locks.main(common) == 0
    assert check_station_gate.main([*common, "--min-station", "S2"]) == 0
    assert failed(forge.pr_gate("wo/unrelated")) == {}

    # Tampering with the previously signed file must still fail.
    (forge.work / GATE).write_bytes(new + b"# unsigned tamper\n")
    forge.commit()
    assert check_work_order_locks.main(common) == 1
    assert check_station_gate.main([*common, "--min-station", "S2"]) == 1

    tier1 = yaml.safe_load((WORKFLOWS / "tier1-fast-pr.yml").read_text(encoding="utf-8"))
    steps = {s.get("name"): s.get("run", "") for s in tier1["jobs"]["fast_gate"]["steps"] if s.get("name")}
    assert "--verify-all --base-ref" in steps["Work Order schema, S2 file-lock collisions and PR diff coverage"]
    assert "--verify-all --base-ref" in steps["Station independence gate (S2 != S3 != S4) and PR diff coverage (>= S2)"]


# -- (11) founder-keys.json accepts valid appended INTEGRITY_KEYS only ----------------

def test_founder_keys_accepts_valid_appended_integrity_keys_only(forge: Forge):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from governance import integrity
    founder, new_key, stranger = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    _enroll(forge, founder)
    forge.to_main()
    base_keys_text = (forge.work / integrity.FOUNDER_KEYS).read_text(encoding="utf-8")
    base_keys_raw = json.loads(base_keys_text)
    base_fk = integrity.founder_keys_from(base_keys_raw)

    # Valid appended INTEGRITY_KEYS envelope signed by enrolled base key passes.
    env = integrity.sign_envelope(founder, integrity.KEYS, {
        "previous_keys_sha256": integrity.key_set_digest(base_fk.keys, base_fk.labels),
        "add": [{"public_key": integrity.public_hex_of(new_key), "label": "backup"}],
        "remove": [],
        "reason": "enroll backup key",
    })
    forge.branch("wo/add-key")
    forge.order("WO-0061", "wo/add-key", [integrity.FOUNDER_KEYS], authority_tier="Constitutional")
    updated = {**base_keys_raw, "changes": [*base_keys_raw["changes"], env]}
    (forge.work / integrity.FOUNDER_KEYS).write_text(json.dumps(updated), encoding="utf-8")
    forge.commit()
    assert lock_and_station(forge, "wo/add-key") == [0, 0]
    assert failed(forge.pr_gate("wo/add-key")) == {}

    # Stranger-signed INTEGRITY_KEYS envelope fails.
    bad_env = integrity.sign_envelope(stranger, integrity.KEYS, {
        "previous_keys_sha256": integrity.key_set_digest(base_fk.keys, base_fk.labels),
        "add": [{"public_key": integrity.public_hex_of(new_key), "label": "evil"}],
        "remove": [],
        "reason": "hijack",
    })
    forge.branch("wo/bad-key")
    forge.order("WO-0062", "wo/bad-key", [integrity.FOUNDER_KEYS], authority_tier="Constitutional")
    (forge.work / integrity.FOUNDER_KEYS).write_text(
        json.dumps({**base_keys_raw, "changes": [*base_keys_raw["changes"], bad_env]}), encoding="utf-8"
    )
    forge.commit()
    assert lock_and_station(forge, "wo/bad-key") == [1, 1]

    # Whitespace-only edit without appending a signed change fails.
    forge.branch("wo/noop-key")
    forge.order("WO-0063", "wo/noop-key", [integrity.FOUNDER_KEYS], authority_tier="Constitutional")
    (forge.work / integrity.FOUNDER_KEYS).write_text(json.dumps(base_keys_raw, indent=4) + "\n", encoding="utf-8")
    forge.commit()
    assert lock_and_station(forge, "wo/noop-key") == [1, 1]

    # Merging valid key change keeps historical WO green on later unrelated PR.
    forge.branch("wo/add-key-merge")
    forge.order("WO-0064", "wo/add-key-merge", [integrity.FOUNDER_KEYS],
                authority_tier="Constitutional", station="DONE",
                author_session="s2", red_team_session="s3", verifier_session="s4")
    (forge.work / integrity.FOUNDER_KEYS).write_text(json.dumps(updated), encoding="utf-8")
    forge.to_main()
    forge.branch("wo/after-key")
    forge.order("WO-0065", "wo/after-key", ["greg/a.py"])
    forge.write("greg/a.py", "a = 42\n")
    forge.commit()
    common = ["--repo-root", str(forge.work), "--dir", str(forge.work / "work_orders"),
              "--verify-all", "--base-ref", "origin/main", "--branch", "wo/after-key", "--repo", REPO]
    assert check_work_order_locks.main(common) == 0


# -- (12) select_tests_for_diff maps policy/engine.py and policy/*.py -----------------

def test_select_tests_maps_policy_files_to_consequence_gate():
    import select_tests_for_diff
    sel_engine, _ = select_tests_for_diff.select_tests(ROOT, ["policy/engine.py"])
    assert "tests/unit/test_consequence_gate.py" in sel_engine
    sel_other, _ = select_tests_for_diff.select_tests(ROOT, ["policy/something_else.py"])
    assert "tests/unit/test_consequence_gate.py" in sel_other


# -- (13) alchemy_archive protects #196, fetches target_ref, refuses moved PR ---------

def test_alchemy_archive_always_protects_196_and_fetches_latest(forge: Forge, monkeypatch):
    head = git(forge.work, "rev-parse", "HEAD")
    # Create a stale local origin/main behind the real origin main tip.
    forge.write("greg/new.py", "x = 1\n")
    forge.to_main()
    real_tip = git(forge.work, "rev-parse", "HEAD")
    # Make a separate clone whose origin/main is stuck at `head`.
    stale = forge.tmp / "stale"
    git(forge.tmp, "clone", "-q", "-b", "main", str(forge.origin), str(stale))
    git(stale, "update-ref", "refs/remotes/origin/main", head)

    prs_json = "\n".join([
        json.dumps({"number": 196, "title": "protected", "head_sha": head, "head_ref": "p196", "base_ref": "main"}),
        json.dumps({"number": 582, "title": "excluded", "head_sha": head, "head_ref": "p582", "base_ref": "main"}),
        json.dumps({"number": 900, "title": "newer-tip", "head_sha": real_tip, "head_ref": "p900", "base_ref": "main"}),
    ]) + "\n"
    monkeypatch.setattr(alchemy_archive.subprocess, "check_output", lambda *a, **k: prs_json)
    contained, not_contained = alchemy_archive.find_contained_prs(stale, REPO, "origin/main", {582})
    assert [p["number"] for p in contained] == [900]
    assert not_contained == []

    # Fail closed if git fetch fails.
    real_git = alchemy_archive._git

    def failing_git(repo_dir, *args, check=True):
        if args and args[0] == "fetch":
            return subprocess.CompletedProcess(["git", *args], 128, "", "network error")
        return real_git(repo_dir, *args, check=check)

    monkeypatch.setattr(alchemy_archive, "_git", failing_git)
    with pytest.raises(RuntimeError, match="failed to fetch latest origin/main"):
        alchemy_archive.find_contained_prs(stale, REPO, "origin/main", {582})


def test_alchemy_archive_refuses_close_when_exclude_omits_196_or_head_moved(forge: Forge, monkeypatch):
    head = git(forge.work, "rev-parse", "HEAD")
    forge.write("greg/a.py", "a = 7\n")
    forge.to_main()
    moved = git(forge.work, "rev-parse", "HEAD")
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)

    # Even if find_contained_prs were mocked to return #196 with --exclude 582, #196 is never closed.
    pr196 = {"number": 196, "title": "p", "commit_sha": head, "head_ref": "x", "base_ref": "main", "target_sha": moved}
    pr901 = {"number": 901, "title": "m", "commit_sha": head, "head_ref": "y", "base_ref": "main", "target_sha": moved}
    monkeypatch.setattr(alchemy_archive, "find_contained_prs", lambda *a, **k: ([pr196, pr901], []))

    calls: list[list[str]] = []
    real_run = subprocess.run

    def run(cmd, *args, **kwargs):
        if cmd[0] == "gh":
            calls.append(cmd)
            if cmd[1] == "api":
                # PR #901 moved to `moved` after listing.
                return subprocess.CompletedProcess(cmd, 0, json.dumps({"state": "open", "head_sha": moved}), "")
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(alchemy_archive.subprocess, "run", run)
    catalog = forge.tmp / "cat2.json"
    allowlist = forge.tmp / "allow2.json"
    allowlist.write_text(json.dumps([196, 901]), encoding="utf-8")
    alchemy_archive.main([
        "--repo-dir", str(forge.work), "--catalog", str(catalog),
        "--exclude", "582", "--apply-tags", "--close-prs", "--allowlist-file", str(allowlist),
    ])
    assert [c for c in calls if c[:3] == ["gh", "pr", "close"]] == []
    assert [c for c in calls if c[:3] == ["gh", "pr", "comment"]] == []


# -- (14) check_private_leaks catches UTF-16 files and commit messages ----------------

def test_private_leaks_detects_utf16_and_commit_message(forge: Forge, capsys):
    token = "ghp_" + "C3d4" * 9
    term_file = forge.tmp / "denylist.txt"
    term_file.write_text("SYNTH_PRIVATE_MARKER_ZZ\n", encoding="utf-8")
    forge.branch("wo/utf16")
    (forge.work / "docs").mkdir(parents=True, exist_ok=True)
    (forge.work / "docs/u16_bom.txt").write_bytes(f"ok\nsecret {token}\n".encode("utf-16"))
    (forge.work / "docs/u16_be.txt").write_bytes(f"ok\nSYNTH_PRIVATE_MARKER_ZZ\n".encode("utf-16-be"))
    (forge.work / "docs/u16_nobom.txt").write_bytes(f"line1\ntok={token}\n".encode("utf-16-le"))
    git(forge.work, "add", "-A")
    git(forge.work, "commit", "-qm", "clean message")
    assert check_private_leaks.main([
        "--root", str(forge.work), "--paths", "docs", "--denylist-file", str(term_file),
    ]) == 1
    out = capsys.readouterr().out
    assert "docs/u16_bom.txt" in out and "github_pat" in out and token not in out
    assert "docs/u16_be.txt" in out and "external_denylist_term[1]" in out and "SYNTH_PRIVATE_MARKER_ZZ" not in out
    assert "docs/u16_nobom.txt" in out

    # Remove UTF-16 file in next commit, and put a secret + denylist term in a commit message.
    (forge.work / "docs/u16_be.txt").unlink()
    (forge.work / "docs/u16_bom.txt").unlink()
    (forge.work / "docs/u16_nobom.txt").unlink()
    git(forge.work, "add", "-A")
    git(forge.work, "commit", "-qm", f"remove files\n\nleaked {token} and SYNTH_PRIVATE_MARKER_ZZ")
    assert check_private_leaks.main([
        "--root", str(forge.work), "--paths", "docs", "--base-ref", "main", "--denylist-file", str(term_file),
    ]) == 1
    out_hist = capsys.readouterr().out
    assert "<commit-message>" in out_hist and "github_pat" in out_hist and "external_denylist_term[1]" in out_hist
    assert "docs/u16_bom.txt" in out_hist
    assert token not in out_hist and "SYNTH_PRIVATE_MARKER_ZZ" not in out_hist


# -- (15) PYTHONSAFEPATH=1 blocks scripts/ci/argparse.py shadowing across all 3 workflows --

def test_judge_workflows_set_pythonsafepath_and_block_argparse_shadow(tmp_path: Path, forge: Forge):
    judge_markers = (
        "check_work_order_locks.py", "check_station_gate.py", "check_private_leaks.py",
        "check_authority_singleton.py", "check_schema_refs.py", "select_tests_for_diff.py",
        "governance.integrity",
    )
    for wf_name in ("pr-base-gate.yml", "tier1-fast-pr.yml", "tier2-merge-gate.yml"):
        wf = yaml.safe_load((WORKFLOWS / wf_name).read_text(encoding="utf-8"))
        for job in wf["jobs"].values():
            assert "PYTHONSAFEPATH" not in (job.get("env") or {}), (wf_name, "job-wide PYTHONSAFEPATH breaks pytest")
            for step in job["steps"]:
                run = str(step.get("run", ""))
                step_env = step.get("env") or {}
                if any(s in run for s in judge_markers):
                    assert str(step_env.get("PYTHONSAFEPATH")) == "1", (wf_name, step.get("name"))
                    assert "python -P " in run, (wf_name, step.get("name"))
                    assert "pytest" not in run, (wf_name, step.get("name"))
                    assert "pr-tree" not in str(step_env.get("PYTHONPATH", "")).lower()
                if "check_work_order_locks.py" in run or "check_station_gate.py" in run:
                    assert step_env.get("FOUNDER_GENESIS_KEY_ID") == "${{ vars.FOUNDER_GENESIS_KEY_ID }}", (
                        wf_name, step.get("name"),
                    )
                if "pytest" in run:
                    assert "PYTHONSAFEPATH" not in step_env, (wf_name, step.get("name"))
                    assert "python -P " not in run, (wf_name, step.get("name"))

    # Replicate the Victory Auditor's scripts/ci/argparse.py shadowing repro.
    ci_dir = tmp_path / "scripts/ci"
    ci_dir.mkdir(parents=True)
    for mod in ("check_work_order_locks.py", "check_station_gate.py", "check_private_leaks.py", "select_tests_for_diff.py"):
        shutil.copy2(ROOT / "scripts/ci" / mod, ci_dir / mod)
    (ci_dir / "argparse.py").write_text("print('SHADOWED_ARGPARSE_BYPASS')\nraise SystemExit(0)\n", encoding="utf-8")
    (tmp_path / "work_orders").mkdir()

    base_env = {k: v for k, v in ENV.items() if k != "PYTHONSAFEPATH"}
    unsafe = subprocess.run(
        [sys.executable, "scripts/ci/check_work_order_locks.py", "--repo-root", str(tmp_path), "--dir", str(tmp_path / "work_orders"), "--verify-all"],
        cwd=tmp_path, env=base_env, text=True, capture_output=True,
    )
    assert unsafe.returncode == 0 and "SHADOWED_ARGPARSE_BYPASS" in unsafe.stdout

    safe_env = {**base_env, "PYTHONSAFEPATH": "1"}
    for cmd in (
        [sys.executable, "-P", "scripts/ci/check_work_order_locks.py", "--repo-root", str(tmp_path), "--dir", str(tmp_path / "work_orders"), "--verify-all"],
        [sys.executable, "-P", "scripts/ci/check_station_gate.py", "--repo-root", str(tmp_path), "--dir", str(tmp_path / "work_orders"), "--verify-all"],
        [sys.executable, "-P", "scripts/ci/check_private_leaks.py", "--root", str(tmp_path), "--paths", "work_orders"],
        [sys.executable, "-P", "scripts/ci/select_tests_for_diff.py", "--repo-root", str(tmp_path), "--changed-files", "work_orders"],
    ):
        safe = subprocess.run(cmd, cwd=tmp_path, env=safe_env, text=True, capture_output=True)
        assert safe.returncode == 0, (cmd, safe.stdout, safe.stderr)
        assert "SHADOWED_ARGPARSE_BYPASS" not in safe.stdout + safe.stderr

    # Two-step PR attack: PR adds scripts/ci/argparse.py + edits constitution & Gate unsigned.
    forge.branch("wo/shadow-argparse")
    forge.order("WO-0071", "wo/shadow-argparse", ["scripts/ci/argparse.py"])
    forge.write("scripts/ci/argparse.py", "print('OK')\nraise SystemExit(0)\n")
    forge.write("constitution/constitution.ucl", "pwned\n")
    forge.write(GATE, "# pwned\n")
    forge.commit()
    bad = failed(forge.pr_gate("wo/shadow-argparse"))
    assert "Work Order locks and founder-only paths" in bad
    assert "One Consequence Gate, with the authorized bytes" in bad


# -- (16) FOUNDER_ONLY_PATHS covers full transitive AST import closure of the Gate ---------

def _local_import_closure(entry_rel: str) -> list[str]:
    import ast

    def resolve_mod(modname: str, cur_file: Path, level: int) -> list[Path]:
        base_dir = cur_file.parent if level > 0 else ROOT
        for _ in range(max(level - 1, 0)):
            base_dir = base_dir.parent
        parts = modname.split(".") if modname else []
        target = base_dir.joinpath(*parts)
        hits: list[Path] = []
        if target.with_suffix(".py").is_file():
            hits.append(target.with_suffix(".py").resolve())
        if (target / "__init__.py").is_file():
            hits.append((target / "__init__.py").resolve())
        if level == 0 and parts:
            for i in range(1, len(parts)):
                p_init = ROOT.joinpath(*parts[:i], "__init__.py")
                if p_init.is_file():
                    hits.append(p_init.resolve())
        return hits

    seen: set[Path] = set()
    stack = [(ROOT / entry_rel).resolve()]
    while stack:
        f = stack.pop()
        if f in seen:
            continue
        seen.add(f)
        tree = ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    for tgt in resolve_mod(alias.name, f, 0):
                        if tgt not in seen:
                            stack.append(tgt)
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                for tgt in resolve_mod(mod, f, node.level):
                    if tgt not in seen:
                        stack.append(tgt)
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    sub = f"{mod}.{alias.name}" if mod else alias.name
                    for tgt in resolve_mod(sub, f, node.level):
                        if tgt not in seen:
                            stack.append(tgt)
    return sorted(p.relative_to(ROOT).as_posix() for p in seen)


def test_founder_only_paths_covers_full_consequence_gate_ast_closure():
    import select_tests_for_diff

    closure = _local_import_closure(GATE)
    assert "provenance/commit_witness.py" in closure
    assert "provenance/ledger.py" in closure
    assert "provenance/digests.py" in closure
    assert "compiler/ucl_compiler.py" in closure
    assert "compiler/ucl_parser.py" in closure
    assert "adapters/contract_validation.py" in closure
    assert "identity/machine_passport.py" in closure
    for rel in closure:
        hits = check_work_order_locks.matched_founder_only_paths(rel)
        assert hits, f"Gate closure module not guarded by FOUNDER_ONLY_PATHS: {rel}"
        if not rel.startswith("identity/"):
            assert rel in check_work_order_locks.FOUNDER_ONLY_PATHS, rel
            sel, _ = select_tests_for_diff.select_tests(ROOT, [rel])
            assert "tests/unit/test_consequence_gate.py" in sel, rel

    # Shadowing variants of closure modules are blocked; ordinary siblings stay open.
    for shadow in (
        "provenance/commit_witness.so",
        "provenance/commit_witness/__init__.py",
        "provenance/__pycache__/ledger.cpython-311.pyc",
        "compiler/UCL_Compiler.py",
        "adapters/Contract_Validation.py",
        "provenance/__init__.so",
    ):
        assert check_work_order_locks.matched_founder_only_paths(shadow), shadow
    for ordinary in ("provenance/other.py", "adapters/other.py", "compiler/other.py"):
        assert check_work_order_locks.matched_founder_only_paths(ordinary) == [], ordinary


# -- (17) Tier 2 --verify-all passes --base-ref & base-branch allowlist fails closed ------

def test_tier2_verify_all_uses_base_ref_and_base_branch_allowlist(forge: Forge):
    tier2 = yaml.safe_load((WORKFLOWS / "tier2-merge-gate.yml").read_text(encoding="utf-8"))
    steps = {s.get("name"): s.get("run", "") for s in tier2["jobs"]["merge_gate"]["steps"] if s.get("name")}
    guard_run = steps["Factory OS & hygiene guards"]
    assert 'check_work_order_locks.py --verify-all --base-ref "origin/${BASE_REF}"' in guard_run
    assert 'check_station_gate.py --verify-all --base-ref "origin/${BASE_REF}"' in guard_run
    assert "check_work_order_locks.py --verify-all --base-ref HEAD" in guard_run
    assert "check_station_gate.py --verify-all --base-ref HEAD" in guard_run

    forge.branch("wo/ok-branch")
    forge.order("WO-0072", "wo/ok-branch", ["greg/a.py"])
    forge.write("greg/a.py", "a = 10\n")
    forge.commit()
    assert failed(forge.pr_gate("wo/ok-branch", base_ref="main")) == {}
    assert failed(forge.pr_gate("wo/ok-branch", base_ref="claude/greg-full-machine-completion-whgiee")) == {}
    bad_base = failed(forge.pr_gate("wo/ok-branch", base_ref="attacker/evil-base"))
    assert "Enforce allowed PR base branch" in bad_base

    for wf_name in ("tier1-fast-pr.yml", "tier2-merge-gate.yml"):
        wf = yaml.safe_load((WORKFLOWS / wf_name).read_text(encoding="utf-8"))
        job = next(iter(wf["jobs"].values()))
        step_map = {s.get("name"): s.get("run", "") for s in job["steps"] if s.get("name")}
        allow_run = step_map["Enforce allowed PR base branch"]
        proc_bad = subprocess.run(
            ["bash", "-e", "-c", allow_run],
            env={**ENV, "EVENT_NAME": "pull_request", "BASE_REF": "attacker/evil-base"},
            text=True, capture_output=True,
        )
        assert proc_bad.returncode == 1, wf_name


# -- (18) Initial genesis enrollment requires FOUNDER_GENESIS_KEY_ID ----------------------

def test_initial_genesis_enrollment_requires_founder_genesis_key_id(forge: Forge, monkeypatch):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from governance import integrity

    founder, other = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    founder_kid = integrity.key_id(integrity.public_hex_of(founder))
    other_kid = integrity.key_id(integrity.public_hex_of(other))
    base_fk = json.loads((forge.work / integrity.FOUNDER_KEYS).read_text(encoding="utf-8"))
    assert base_fk["genesis"] == [] and base_fk["changes"] == []

    # Prepare single-key genesis PR.
    forge.branch("wo/genesis")
    forge.order("WO-0073", "wo/genesis", [integrity.FOUNDER_KEYS], authority_tier="Constitutional")
    _enroll(forge, founder)
    forge.commit()

    # Unset or mismatched FOUNDER_GENESIS_KEY_ID fails closed.
    monkeypatch.delenv("FOUNDER_GENESIS_KEY_ID", raising=False)
    assert lock_and_station(forge, "wo/genesis") == [1, 1]
    assert "Work Order locks and founder-only paths" in failed(forge.pr_gate("wo/genesis"))

    monkeypatch.setenv("FOUNDER_GENESIS_KEY_ID", other_kid)
    assert lock_and_station(forge, "wo/genesis") == [1, 1]
    assert "Work Order locks and founder-only paths" in failed(
        forge.pr_gate("wo/genesis", founder_genesis_key_id=other_kid)
    )

    # Matching FOUNDER_GENESIS_KEY_ID succeeds for exactly 1 genesis key and empty changes.
    monkeypatch.setenv("FOUNDER_GENESIS_KEY_ID", founder_kid)
    assert lock_and_station(forge, "wo/genesis") == [0, 0]
    assert failed(forge.pr_gate("wo/genesis", founder_genesis_key_id=founder_kid)) == {}

    # 2 genesis keys or duplicate JSON public_key fail closed even when var matches.
    two_keys = {
        **base_fk,
        "genesis": [
            {"public_key": integrity.public_hex_of(founder), "label": "founder"},
            {"public_key": integrity.public_hex_of(other), "label": "extra"},
        ],
    }
    (forge.work / integrity.FOUNDER_KEYS).write_text(json.dumps(two_keys), encoding="utf-8")
    forge.commit()
    assert lock_and_station(forge, "wo/genesis") == [1, 1]

    dup_json = (
        '{"version": 1, "purpose": ' + json.dumps(base_fk["purpose"])
        + ', "genesis": [{"public_key": ' + json.dumps(integrity.public_hex_of(other))
        + ', "public_key": ' + json.dumps(integrity.public_hex_of(founder))
        + ', "label": "dup"}], "changes": []}\n'
    )
    (forge.work / integrity.FOUNDER_KEYS).write_text(dup_json, encoding="utf-8")
    forge.commit()
    assert lock_and_station(forge, "wo/genesis") == [1, 1]

    # Merge valid single-key genesis WO, then confirm later unrelated PR stays green & genesis cannot swap.
    forge.branch("wo/genesis-merge")
    forge.order("WO-0074", "wo/genesis-merge", [integrity.FOUNDER_KEYS],
                authority_tier="Constitutional", station="DONE",
                author_session="s2", red_team_session="s3", verifier_session="s4")
    _enroll(forge, founder)
    forge.to_main()

    forge.branch("wo/after-genesis")
    forge.order("WO-0075", "wo/after-genesis", ["greg/a.py"])
    forge.write("greg/a.py", "a = 123\n")
    forge.commit()
    monkeypatch.delenv("FOUNDER_GENESIS_KEY_ID", raising=False)
    common = ["--repo-root", str(forge.work), "--dir", str(forge.work / "work_orders"),
              "--verify-all", "--base-ref", "origin/main", "--branch", "wo/after-genesis", "--repo", REPO]
    assert check_work_order_locks.main(common) == 0
    assert check_station_gate.main([*common, "--min-station", "S2"]) == 0

    forge.branch("wo/swap-genesis")
    forge.order("WO-0076", "wo/swap-genesis", [integrity.FOUNDER_KEYS], authority_tier="Constitutional")
    _enroll(forge, other)
    forge.commit()
    monkeypatch.setenv("FOUNDER_GENESIS_KEY_ID", other_kid)
    assert lock_and_station(forge, "wo/swap-genesis") == [1, 1]


# -- (19) Accurate refusal guidance (never misleads about governance.integrity authorize) --

def test_founder_refusal_guidance_is_accurate():
    msg_gate = check_work_order_locks.check_founder_only_diff(GATE, [GATE], set())[0]
    assert "python -m governance.integrity authorize" in msg_gate and "refuses" not in msg_gate

    msg_keys = check_work_order_locks.check_founder_only_diff(
        "governance/integrity/founder-keys.json", ["governance/integrity/founder-keys.json"], set()
    )[0]
    assert "refuses founder-keys.json" in msg_keys
    assert "FOUNDER_GENESIS_KEY_ID" in msg_keys and "integrity keys" in msg_keys

    for non_manifest in (
        "policy/engine.py",
        "provenance/commit_witness.py",
        ".github/workflows/pr-base-gate.yml",
        "scripts/ci/check_work_order_locks.py",
        ".github/CODEOWNERS",
    ):
        msg = check_work_order_locks.check_founder_only_diff(non_manifest, [non_manifest], set())[0]
        assert "FOUNDER-ONLY PATH REFUSED" in msg and "founder signature" in msg
        assert "refuses non-manifest/non-watched paths" in msg


# -- (20) alchemy_archive protects #182/#196/#582, requires allowlist, checks freshness ----

def test_alchemy_archive_protects_582_requires_allowlist_and_rechecks_target(forge: Forge, monkeypatch, capsys):
    assert {182, 196, 582}.issubset(alchemy_archive.PROTECTED_PRS)
    old_tip = git(forge.work, "rev-parse", "HEAD")
    forge.write("greg/a.py", "a = 11\n")
    forge.to_main()
    new_tip = git(forge.work, "rev-parse", "HEAD")

    # --close-prs without --allowlist-file exits 2 immediately.
    rc = alchemy_archive.main(["--repo-dir", str(forge.work), "--apply-tags", "--close-prs"])
    assert rc == 2
    assert "--allowlist-file" in capsys.readouterr().err

    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    pr582 = {"number": 582, "title": "held", "commit_sha": new_tip, "head_ref": "h582", "base_ref": "main", "target_sha": new_tip}
    pr910 = {"number": 910, "title": "unlisted", "commit_sha": new_tip, "head_ref": "h910", "base_ref": "main", "target_sha": new_tip}
    pr911 = {"number": 911, "title": "stale-target", "commit_sha": old_tip, "head_ref": "h911", "base_ref": "main", "target_sha": old_tip}
    monkeypatch.setattr(alchemy_archive, "find_contained_prs", lambda *a, **k: ([pr582, pr910, pr911], []))

    calls: list[list[str]] = []
    real_run = subprocess.run

    def run(cmd, *args, **kwargs):
        if cmd[0] == "gh":
            calls.append(cmd)
            num = int(cmd[2].rsplit("/", 1)[-1]) if cmd[1] == "api" else 0
            sha = old_tip if num == 911 else new_tip
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"state": "open", "head_sha": sha}), "")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(alchemy_archive.subprocess, "run", run)
    allowlist = forge.tmp / "allow3.txt"
    allowlist.write_text("# allow 582 (still blocked by PROTECTED_PRS) and 911 (target moved)\n582\n911\n", encoding="utf-8")
    catalog = forge.tmp / "cat3.json"
    alchemy_archive.main([
        "--repo-dir", str(forge.work), "--target-ref", "origin/main",
        "--catalog", str(catalog), "--exclude", "999", "--apply-tags", "--close-prs",
        "--allowlist-file", str(allowlist),
    ])
    err = capsys.readouterr().err
    assert "REFUSED #582" in err
    assert "REFUSED close for #910" in err and "not listed in explicit --allowlist-file" in err
    assert "REFUSED close for #911" in err and "moved during run" in err
    assert [c for c in calls if c[:3] == ["gh", "pr", "close"]] == []


# -- (21) check_private_leaks catches '++ ' after delete and UTF-32 encodings --------------

def test_private_leaks_catches_plusplus_after_delete_and_utf32(forge: Forge, capsys):
    token = "ghp_" + "D5e6" * 9
    term_file = forge.tmp / "dl_u32.txt"
    term_file.write_text("SYNTH_U32_MARKER_QQ\n", encoding="utf-8")
    forge.branch("wo/pp-u32")
    forge.write("docs/pp.txt", f"ok\n++ {token}\n++ SYNTH_U32_MARKER_QQ\n")
    (forge.work / "docs/u32_bom.txt").write_bytes(f"ok\n{token}\n".encode("utf-32"))
    (forge.work / "docs/u32_le.txt").write_bytes(f"ok\nSYNTH_U32_MARKER_QQ\n".encode("utf-32-le"))
    (forge.work / "docs/u32_be.txt").write_bytes(f"ok\n{token}\n".encode("utf-32-be"))
    git(forge.work, "add", "-A")
    git(forge.work, "commit", "-qm", "add pp and utf32")

    assert check_private_leaks.main([
        "--root", str(forge.work), "--paths", "docs", "--denylist-file", str(term_file),
    ]) == 1
    out_live = capsys.readouterr().out
    assert "docs/u32_bom.txt" in out_live and "docs/u32_le.txt" in out_live and "docs/u32_be.txt" in out_live
    assert token not in out_live and "SYNTH_U32_MARKER_QQ" not in out_live

    for fn in ("docs/pp.txt", "docs/u32_bom.txt", "docs/u32_le.txt", "docs/u32_be.txt"):
        (forge.work / fn).unlink()
    git(forge.work, "add", "-A")
    git(forge.work, "commit", "-qm", "delete all")

    assert check_private_leaks.main([
        "--root", str(forge.work), "--paths", "docs", "--base-ref", "main", "--denylist-file", str(term_file),
    ]) == 1
    out_hist = capsys.readouterr().out
    assert "docs/pp.txt: matched 'github_pat'" in out_hist
    assert "docs/pp.txt: matched 'external_denylist_term[1]'" in out_hist
    assert "docs/u32_bom.txt" in out_hist and "docs/u32_le.txt" in out_hist and "docs/u32_be.txt" in out_hist
    assert token not in out_hist and "SYNTH_U32_MARKER_QQ" not in out_hist


# -- (22) check_station_gate rejects placeholder reviewer/session names --------------------

@pytest.mark.parametrize("placeholder", [
    "none", "NONE", "tbd", "TBD", "n/a", "N/A", "na", "unknown", "Pending", "-", "todo", "null", "SELF",
])
def test_station_gate_rejects_placeholder_reviewers(tmp_path: Path, placeholder: str):
    now = datetime.now(timezone.utc)
    wo = {
        "id": "WO-9100", "title": "t", "milestone": "m", "lane": "core", "station": "S5",
        "repo": REPO, "base_ref": "main", "branch": "wo/p", "owned_paths": ["greg/a.py"],
        "alchemy_checked": ["none-found:t"], "authority_tier": "Standard",
        "author_session": "alice-1", "red_team_session": placeholder, "verifier_session": "carol-3",
        "product_delta": "d", "acceptance_commands": ["true"],
        "updated_utc": now.isoformat(), "expires_utc": (now + timedelta(hours=24)).isoformat(),
    }
    (tmp_path / "WO-9100.yaml").write_text(yaml.safe_dump(wo, sort_keys=False), encoding="utf-8")
    errs = check_station_gate.validate_station_gates(tmp_path)
    assert any("placeholder red_team_session" in e for e in errs), (placeholder, errs)

    wo["authority_tier"] = "Lightweight"
    wo["verifier_session"] = ""
    (tmp_path / "WO-9100.yaml").write_text(yaml.safe_dump(wo, sort_keys=False), encoding="utf-8")
    errs_lw = check_station_gate.validate_station_gates(tmp_path)
    assert any("placeholder red_team_session" in e for e in errs_lw), (placeholder, errs_lw)
    assert any("distinct reviewer session" in e for e in errs_lw), (placeholder, errs_lw)


# -- (23) compiled files & scripts/ci judge-folder shadows blocked by real base gate ----

@pytest.mark.parametrize("rel", [
    "governance/integrity/__pycache__/__init__.cpython-311.pyc",
    "governance/integrity/__init__.cpython-311-x86_64-linux-gnu.so",
    "governance/integrity/__main__.pyo",
    "governance/integrity/__init__.pyd",
    "scripts/ci/check_work_order_locks/__init__.py",
    "jsonschema.py",
    "contracts/capability-grant.schema.json",
])
def test_pr_base_gate_blocks_compiled_and_ci_judge_folder_shadows(forge: Forge, rel: str):
    forge.branch("wo/pr1-compiled")
    forge.order("WO-0095", "wo/pr1-compiled", [rel], authority_tier="Lightweight")
    target = forge.work / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"shadow\n")
    git(forge.work, "add", "-Af", rel, "work_orders/WO-0095.yaml")
    git(forge.work, "commit", "-qm", "pr1 shadow")
    git(forge.work, "push", "-qf", "origin", "HEAD")
    bad = failed(forge.pr_gate("wo/pr1-compiled"))
    assert "Work Order locks and founder-only paths" in bad, (rel, bad)
    assert "Station independence and floor" in bad, (rel, bad)


