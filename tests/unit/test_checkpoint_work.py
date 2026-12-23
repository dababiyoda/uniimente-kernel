"""scripts/checkpoint_work.py: unfinished work outlives a deleted worktree; secrets and authority do not travel with it."""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess

import pytest

from scripts import checkpoint_work as cp


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    root = tmp_path / "main"
    root.mkdir()
    g = lambda *a, cwd=root: subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                            check=True, capture_output=True, text=True).stdout
    g("init", "-q")
    (root / "a.txt").write_text("one\n")
    (root / "gone.txt").write_text("x\n")
    (root / ".gitignore").write_text("*.log\n")
    g("add", "-A"), g("commit", "-qm", "base")
    g("worktree", "add", "-q", "-b", "side", str(tmp_path / "side"))
    return root, tmp_path / "side", g


def test_work_in_a_deleted_worktree_comes_back_as_it_was(repo, tmp_path):
    """The 2026-12-23 loss: worktrees under /tmp were wiped, and nothing could say what had been uncommitted."""
    root, side, g = repo
    (side / "a.txt").write_text("one\ntwo\n")
    (side / "new file.txt").write_text("draft")
    (side / "gone.txt").unlink()
    (side / "staged.txt").write_text("staged"), g("add", "staged.txt", cwd=side)
    before = (g("status", "--porcelain", cwd=side), g("rev-parse", "side"))
    saved = {x["name"]: x for x in cp.save(root)}
    assert (g("status", "--porcelain", cwd=side), g("rev-parse", "side")) == before, "saving changes nothing"
    assert saved["main"]["commit"] is None and saved["side"]["files"] == 4
    shutil.rmtree(side)

    back = tmp_path / "back"
    cp.restore(root, "side", back)
    assert (back / "a.txt").read_text() == "one\ntwo\n" and (back / "new file.txt").read_text() == "draft"
    assert (back / "staged.txt").read_text() == "staged" and not (back / "gone.txt").exists()
    assert g("rev-parse", "HEAD", cwd=back) == g("rev-parse", "side"), "restored as uncommitted work, not as a commit"
    with pytest.raises(cp.CheckpointError, match="nothing is overwritten"):
        cp.restore(root, "side", back)


@pytest.mark.parametrize("path,content", [
    ("founder.pem", "anything"), (".env", "A=1"), ("notes.txt", "-----BEGIN " + "ENCRYPTED PRIVATE KEY-----\n"),
    ("notes.txt", "token ghp_" + "a" * 36), ("notes.txt", "sk-ant-" + "b" * 40), ("big.bin", "x" * (cp.LARGE + 1)),
], ids=["key file", "env file", "key text", "github token", "api key", "bulk"])
def test_secrets_and_bulk_are_left_out_and_named(repo, path, content):
    root, side, g = repo
    (side / "work.txt").write_text("keep me")
    (side / path).write_text(content)
    [saved] = [x for x in cp.save(root) if x["name"] == "side"]
    assert list(saved["left_out"]) == [path]
    assert g("ls-tree", "--name-only", saved["commit"]).split("\n")[:-1] == [".gitignore", "a.txt", "gone.txt", "work.txt"]


def test_a_secret_pasted_into_a_tracked_file_keeps_the_committed_version(repo):
    root, side, g = repo
    (side / "a.txt").write_text("ghp_" + "a" * 36), (side / "w.txt").write_text("w")
    [saved] = [x for x in cp.save(root) if x["name"] == "side"]
    assert g("show", f"{saved['commit']}:a.txt") == "one\n" and list(saved["left_out"]) == ["a.txt"]


def test_saving_twice_adds_nothing_and_an_earlier_checkpoint_stays_reachable(repo):
    root, side, g = repo
    (side / "w.txt").write_text("first")
    first = next(x for x in cp.save(root) if x["name"] == "side")["commit"]
    assert next(x for x in cp.save(root) if x["name"] == "side")["commit"] == first
    (side / "w.txt").write_text("second")
    cp.save(root)
    assert g("rev-parse", "refs/checkpoints/side@{1}").strip() == first


def test_nothing_is_sent_until_one_checkpoint_is_pushed(repo, tmp_path):
    root, side, g = repo
    remote = tmp_path / "remote.git"
    g("init", "-q", "--bare", str(remote)), g("remote", "add", "origin", str(remote))
    (side / "w.txt").write_text("w")
    cp.save(root)
    assert g("ls-remote", "origin") == ""
    assert cp.push(root, "side") == "checkpoint/side"
    assert g("ls-remote", "origin").split()[1] == "refs/heads/checkpoint/side"
