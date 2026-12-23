"""scripts/checkpoint_work.py: unfinished work outlives a deleted worktree; secrets and authority do not travel with it."""
from __future__ import annotations

import os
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


def only(root, tree):
    return next(x for x in cp.save(root) if x["worktree"] == str(tree))


def test_work_in_a_deleted_worktree_comes_back_as_it_was(repo, tmp_path):
    """The 2026-12-23 loss: worktrees under /tmp were wiped, and nothing could say what had been uncommitted."""
    root, side, g = repo
    (side / "a.txt").write_text("one\ntwo\n")
    (side / "new file.txt").write_text("draft")
    (side / "gone.txt").unlink()
    (side / "staged.txt").write_text("staged"), g("add", "staged.txt", cwd=side)
    before = (g("status", "--porcelain", cwd=side), g("rev-parse", "side"))
    saved = {Path(x["worktree"]).name: x for x in cp.save(root)}
    assert (g("status", "--porcelain", cwd=side), g("rev-parse", "side")) == before, "saving changes nothing"
    assert saved["main"]["commit"] is None and saved["side"]["files"] == 4
    shutil.rmtree(side)
    name = saved["side"]["name"]

    back = tmp_path / "back"
    cp.restore(root, name, back)
    assert (back / "a.txt").read_text() == "one\ntwo\n" and (back / "new file.txt").read_text() == "draft"
    assert (back / "staged.txt").read_text() == "staged" and not (back / "gone.txt").exists()
    assert g("rev-parse", "HEAD", cwd=back) == g("rev-parse", "side"), "restored as uncommitted work, not as a commit"
    with pytest.raises(cp.CheckpointError, match="nothing is overwritten"):
        cp.restore(root, name, back)


@pytest.mark.parametrize("path,content", [
    ("founder.pem", "anything"), (".env", "A=1"), ("notes.txt", "-----BEGIN " + "ENCRYPTED PRIVATE KEY-----\n"),
    ("notes.txt", "token ghp_" + "a" * 36), ("notes.txt", "sk-ant-" + "b" * 40), ("prod.env", "A=1"), (".git-credentials", "x"), ("token.txt", "x"),
    ("notes.txt", "sk_" + "live_" + "c" * 24), ("notes.txt", "https://me:" + "longpassword@host/x"),
    ("big.bin", "x" * (cp.LARGE + 1)),
], ids=["key file", "env file", "key text", "github token", "api key", "named env",
        "git credentials", "token file", "payment key", "password in a link", "bulk"])
def test_secrets_and_bulk_are_left_out_and_named(repo, path, content):
    root, side, g = repo
    (side / "work.txt").write_text("keep me")
    (side / path).write_text(content)
    saved = only(root, side)
    assert list(saved["left_out"]) == [path]
    assert g("ls-tree", "--name-only", saved["commit"]).split("\n")[:-1] == [".gitignore", "a.txt", "gone.txt", "work.txt"]


def test_a_secret_pasted_into_a_tracked_file_keeps_the_committed_version(repo):
    root, side, g = repo
    (side / "a.txt").write_text("ghp_" + "a" * 36), (side / "w.txt").write_text("w")
    saved = only(root, side)
    assert g("show", f"{saved['commit']}:a.txt") == "one\n" and list(saved["left_out"]) == ["a.txt"]


def test_saving_twice_adds_nothing_and_an_earlier_checkpoint_stays_reachable(repo):
    root, side, g = repo
    (side / "w.txt").write_text("first")
    first = only(root, side)["commit"]
    assert only(root, side)["commit"] == first
    (side / "w.txt").write_text("second")
    cp.save(root)
    assert g("rev-parse", f"{cp.REFS}{cp.name_of(side)}@{{1}}").strip() == first


def test_nothing_is_sent_unread_and_never_a_commit_that_was_not_public(repo, tmp_path):
    root, side, g = repo
    remote = tmp_path / "remote.git"
    g("init", "-q", "--bare", str(remote)), g("remote", "add", "origin", str(remote))
    (side / "w.txt").write_text("w")
    name = only(root, side)["name"]
    with pytest.raises(cp.CheckpointError, match="published unread"):       # the base itself is not on the remote yet
        cp.push(root, name, confirmed=True)
    g("push", "-q", "origin", "side"), g("fetch", "-q", "origin")
    with pytest.raises(cp.CheckpointError, match="w.txt"):
        cp.push(root, name, confirmed=False)
    assert "checkpoint" not in g("ls-remote", "origin")
    assert cp.push(root, name, confirmed=True) == f"checkpoint/{name}"
    assert f"refs/heads/checkpoint/{name}" in g("ls-remote", "origin")


def test_one_odd_worktree_does_not_cost_the_others_their_checkpoint(repo, tmp_path):
    root, side, g = repo
    odd = tmp_path / "a first.lock"
    g("worktree", "add", "-q", "--detach", str(odd))
    g("symbolic-ref", "HEAD", "refs/heads/never-born", cwd=odd)
    (side / "w.txt").write_text("w")
    by = {Path(x["worktree"]).name: x for x in cp.save(root)}
    assert "error" in by["a first.lock"] and by["side"]["commit"]
    assert cp.main(["--repo", str(root), "save"]) == 1


def test_awkward_files_are_kept_or_named(repo):
    root, side, g = repo
    g("mv", "a.txt", "b.txt", cwd=side)
    (side / "brief.txt").write_text("x"), g("add", "brief.txt", cwd=side), (side / "brief.txt").unlink()
    (side / "kept.log").write_text("forced"), g("add", "-f", "kept.log", cwd=side)
    (side / "nested").mkdir(), g("init", "-q", cwd=side / "nested"), (side / "nested" / "inner.txt").write_text("i")
    Path(os.fsdecode(bytes(side) + b"/caf\xe9.txt")).write_text("latin")
    saved = only(root, side)
    assert saved["left_out"] == {"nested/": "a nested repository"}
    kept = cp.git(root, "ls-tree", "-z", "--name-only", saved["commit"]).split("\0")[:-1]
    assert sorted(kept) == sorted([".gitignore", "b.txt", os.fsdecode(b"caf\xe9.txt"), "gone.txt", "kept.log"])


def test_two_worktrees_of_the_same_name_keep_separate_checkpoints(repo, tmp_path):
    root, side, g = repo
    twin = tmp_path / "elsewhere" / "side"
    g("worktree", "add", "-q", "--detach", str(twin))
    (side / "w.txt").write_text("one"), (twin / "w.txt").write_text("two")
    one, two = only(root, side), only(root, twin)
    shutil.rmtree(side)
    cp.save(root)
    assert g("show", f"{cp.REFS}{one['name']}:w.txt") == "one" and g("show", f"{cp.REFS}{two['name']}:w.txt") == "two"
