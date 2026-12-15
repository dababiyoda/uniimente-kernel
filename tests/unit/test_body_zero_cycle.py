"""Body Zero: a body whose host keeps nothing between runs (scripts/body_zero/cycle.py).

Every cycle starts from an empty runtime home, as a GitHub-hosted runner does. The properties
under test are the Gate Three ones: identity and mission state outlive the host; a cycle killed
mid-run loses at most its own work and the next cycle continues the same verified chain; a STOP
committed by the founder stops the body; the body's private keys never reach the state.
No network: the mission reads a local repository only.
"""
import base64
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "body_zero"))
import cycle  # noqa: E402



def greg(home, *args, check=True):
    done = subprocess.run([sys.executable, "-m", "greg", "--home", str(home), *args], cwd=ROOT,
                          capture_output=True, text=True, timeout=300)
    if check and done.returncode:
        raise AssertionError(done.stderr[-2000:])
    return done.stdout


@pytest.fixture
def world(tmp_path):
    roots = tmp_path / "roots"
    repo = roots / "kernel"
    repo.mkdir(parents=True)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(git + ["init", "-q", "-b", "main"], check=True)
    (repo / "README.md").write_text("kernel\n")
    subprocess.run(git + ["add", "."], check=True)
    subprocess.run(git + ["commit", "-qm", "first"], check=True)
    founder = tmp_path / "founder.pem"
    pubkey = greg(tmp_path / "unused", "founder", "keygen", "--key", str(founder), "--no-passphrase").split()[-1]
    # Bootstrapped at one path (the founder's machine), run at another (the runner), as in production.
    state, desk, home = tmp_path / "state", tmp_path / "bootstrap-home", tmp_path / "runner-home"
    out = cycle.bootstrap(state, desk, pubkey, [str(roots)], deliver_root=str(home / "deliveries"))
    env = {env: base64.b64encode((desk / name).read_bytes()).decode() for name, env in cycle.KEY_ENV.items()}
    shutil.rmtree(desk)
    return {"state": state, "home": home, "env": env, "founder": founder, "repo": repo,
            "body_id": out["body_id"], "tmp": tmp_path}


def sign_mission(world):
    """The founder signs on his own machine from a copy of the public body.json; the file is committed
    into the state's inbox. The founder key never touches the body or the state."""
    signer = world["tmp"] / "founder-desk"
    (signer / "inbox").mkdir(parents=True, exist_ok=True)
    shutil.copy(world["state"] / "home" / "body.json", signer / "body.json")
    path = Path(greg(signer, "mission", "new", "engineering-brief", "--key", str(world["founder"]),
                     "--no-passphrase", "--daily", "--preauthorize-delivery",
                     "--local", f"kernel={world['repo']}").strip().splitlines()[-1])
    shutil.copy(path, world["state"] / "home" / "inbox" / path.name)


def fresh_host(world):
    if world["home"].exists():
        shutil.rmtree(world["home"])


def run(world, **kw):
    fresh_host(world)
    return cycle.run_cycle(world["state"], world["home"], max_ticks=kw.get("max_ticks", 2),
                           tick_seconds=kw.get("tick_seconds", 1), environ=world["env"])


def test_state_never_holds_a_private_key_and_bootstrap_splits_the_body(world):
    assert cycle.private_files(world["state"]) == []
    assert (world["state"] / "home" / "body.json").exists()
    assert json.loads((world["state"] / "home" / "body.json").read_text())["body_id"] == world["body_id"]


def test_mission_outlives_the_host_and_the_chain_continues(world):
    sign_mission(world)
    first = run(world)
    assert first["outcome"] == "ran" and first["status"]["chain_verified"] is True
    assert first["deliveries"], "the signed brief mission delivered nothing"
    assert any(m["mission_id"] == "m:engineering-brief-daily" for m in first["status"]["missions"])
    assert cycle.private_files(world["state"]) == []

    second = run(world)   # a different, empty host
    assert second["ledger_before"] == first["ledger_after"]
    assert second["ledger_growth"] > 0 and second["status"]["chain_verified"] is True
    assert any(m["mission_id"] == "m:engineering-brief-daily" for m in second["status"]["missions"])
    rows = [json.loads(l) for l in (world["state"] / "cycles.jsonl").read_text().splitlines()]
    assert [r["outcome"] for r in rows] == ["ran", "ran"]
    assert all(r["cpu_seconds"] >= 0 and r["wall_seconds"] > 0 for r in rows)


def test_a_cycle_killed_mid_run_loses_only_itself(world):
    sign_mission(world)
    first = run(world)
    fresh_host(world)
    proc = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "body_zero" / "cycle.py"), "run",
                             "--state", str(world["state"]), "--home", str(world["home"]),
                             "--max-ticks", "1000", "--tick-seconds", "1"],
                            cwd=ROOT, env={**os.environ, **world["env"]}, start_new_session=True)
    ledger = world["home"] / "ledger.jsonl"
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        if ledger.exists() and len(ledger.read_text().splitlines()) > first["ledger_after"]["records"]:
            break
        time.sleep(0.2)
    else:
        os.killpg(proc.pid, signal.SIGKILL)
        pytest.fail("the killed cycle never started working")
    os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()
    assert cycle.private_files(world["state"]) == []
    after_kill = run(world)
    assert after_kill["ledger_before"] == first["ledger_after"], "a killed cycle must not half-write the state"
    assert after_kill["outcome"] == "ran" and after_kill["status"]["chain_verified"] is True


def test_a_committed_stop_stops_the_body(world):
    sign_mission(world)
    run(world)
    (world["state"] / "home" / "STOP").write_text("founder stop\n")
    stopped = run(world)
    assert stopped["outcome"] == "stopped" and stopped["ledger_growth"] == 0


def test_refuses_a_state_holding_a_private_key_and_a_host_without_keys(world):
    (world["state"] / "home" / "witness.key").write_bytes(b"x" * 32)
    with pytest.raises(cycle.CycleError, match="private files"):
        run(world)
    (world["state"] / "home" / "witness.key").unlink()
    fresh_host(world)
    with pytest.raises(cycle.CycleError, match="missing private keys"):
        cycle.run_cycle(world["state"], world["home"], max_ticks=1, tick_seconds=1, environ={})


def test_bootstrap_creates_one_body_only(world):
    with pytest.raises(cycle.CycleError, match="exactly once"):
        cycle.bootstrap(world["state"], world["tmp"] / "other-home", "00" * 32, [])


# --- Persisting a cycle without losing what the founder committed while it ran -------------------
# The workflow reads the state branch at one revision and writes it back after the cycle. A STOP or a
# signed command committed in between used to be deleted by that write (the persist job replaced the
# whole tree with the cycle's output). cycle.persist binds the write to the revision the cycle read.

GIT = ["-c", "user.name=t", "-c", "user.email=t@t"]


def state_branch(world):
    """The state directory as the greg-body-zero branch: a git repository the founder commits to."""
    repo = world["state"]
    subprocess.run(["git", "-C", str(repo), *GIT, "init", "-q", "-b", "greg-body-zero"], check=True)
    commit(repo, "bootstrap")
    return repo


def commit(repo, message):
    subprocess.run(["git", "-C", str(repo), *GIT, "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), *GIT, "commit", "-qm", message, "--allow-empty"], check=True)
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True,
                          text=True, check=True).stdout.strip()


def checkout_for_cycle(world, repo):
    """What the cycle job sees: a copy of the branch at one revision, and that revision."""
    base = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True,
                          text=True, check=True).stdout.strip()
    view = world["tmp"] / "runner-state"
    if view.exists():
        shutil.rmtree(view)
    shutil.copytree(repo, view, ignore=shutil.ignore_patterns(".git"))
    return view, base


def run_on(world, state):
    fresh_host(world)
    return cycle.run_cycle(state, world["home"], max_ticks=2, tick_seconds=1, environ=world["env"])


def test_a_stop_committed_mid_cycle_survives_the_write_and_stops_the_next_cycle(world):
    sign_mission(world)
    repo = state_branch(world)
    view, base = checkout_for_cycle(world, repo)
    ran = run_on(world, view)
    assert ran["outcome"] == "ran"
    (repo / "home" / "STOP").write_text("founder stop, committed while the cycle ran\n")
    commit(repo, "STOP")

    out = cycle.persist(repo, view, base)
    assert out["kept_from_founder"] == ["home/STOP"]
    assert (repo / "home" / "STOP").read_text().startswith("founder stop")
    assert (repo / "cycles.jsonl").read_text().count("\n") == 1, "the cycle's own record was lost"
    commit(repo, "cycle")

    view, _ = checkout_for_cycle(world, repo)
    assert run_on(world, view)["outcome"] == "stopped"


def test_a_command_committed_mid_cycle_is_kept_and_a_removed_stop_stays_removed(world):
    repo = state_branch(world)
    (repo / "home" / "STOP").write_text("stop\n")
    commit(repo, "STOP")
    view, base = checkout_for_cycle(world, repo)
    assert run_on(world, view)["outcome"] == "stopped"
    # While that cycle ran, the founder resumed the body and sent it a mission.
    (repo / "home" / "STOP").unlink()
    sign_mission(world)   # writes into the repo's home/inbox
    commit(repo, "resume and command")
    out = cycle.persist(repo, view, base)
    assert "home/STOP" in out["kept_from_founder"]
    assert any(p.startswith("home/inbox/") for p in out["kept_from_founder"])
    assert not (repo / "home" / "STOP").exists(), "the stale cycle revived a STOP the founder removed"
    commit(repo, "cycle")
    view, _ = checkout_for_cycle(world, repo)
    resumed = run_on(world, view)
    assert resumed["outcome"] == "ran" and resumed["deliveries"], "the mid-cycle command was lost"


def test_a_stale_cycle_is_refused_when_the_bodys_own_state_moved(world):
    repo = state_branch(world)
    view, base = checkout_for_cycle(world, repo)
    run_on(world, view)
    # Another writer (a second runner, a restored backup) advanced the body's ledger meanwhile.
    with open(repo / "home" / "ledger.jsonl", "a") as fh:
        fh.write("{}\n")
    head = commit(repo, "another writer")
    with pytest.raises(cycle.CycleError, match="stale write"):
        cycle.persist(repo, view, base)
    assert subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], capture_output=True,
                          text=True).stdout == "", "a refused write changed the checkout"
    assert subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True,
                          text=True).stdout.strip() == head


def test_persist_refuses_an_unknown_base_and_a_private_file(world):
    repo = state_branch(world)
    view, base = checkout_for_cycle(world, repo)
    with pytest.raises(cycle.CycleError, match="base revision"):
        cycle.persist(repo, view, "0" * 40)
    (view / "home" / "witness.key").write_bytes(b"x" * 32)
    with pytest.raises(cycle.CycleError, match="private files"):
        cycle.persist(repo, view, base)
