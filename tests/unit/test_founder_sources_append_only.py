"""Founder words are append-only (directive section 11, ask S11.A2; gap-map unit S11-B).

Before this test, only GREG's own coding workers were kept off ``docs/intent``; no check failed when a commit
edited or deleted founder words. These tests fail on such a commit.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

import scripts.pin_founder_sources as pin

ROOT = Path(__file__).resolve().parents[2]


def test_the_committed_tree_keeps_every_founder_source_as_pinned():
    assert pin.breaches(ROOT) == []


def test_every_file_under_the_sources_directory_is_pinned():
    pinned = pin.parse((ROOT / pin.PIN).read_text(encoding="utf-8"))
    assert set(pin.tree_files(ROOT)) == set(pinned)
    assert len(pinned) >= 50


def _copy(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    shutil.copytree(ROOT / pin.SOURCES, root / pin.SOURCES)
    shutil.copy2(ROOT / pin.PIN, root / pin.PIN)
    return root


def _one_source(root: Path) -> Path:
    return sorted(p for p in (root / pin.SOURCES).rglob("*") if p.is_file())[0]


def test_an_edited_source_is_named(tmp_path):
    root = _copy(tmp_path)
    src = _one_source(root)
    src.write_bytes(b"\n" + src.read_bytes())
    found = pin.breaches(root, history=False)
    assert len(found) == 1 and "was edited" in found[0]
    assert src.relative_to(root).as_posix() in found[0]


def test_a_deleted_source_is_named(tmp_path):
    root = _copy(tmp_path)
    src = _one_source(root)
    src.unlink()
    found = pin.breaches(root, history=False)
    assert len(found) == 1 and "pinned but gone" in found[0]


def test_a_renamed_source_is_named_twice(tmp_path):
    root = _copy(tmp_path)
    src = _one_source(root)
    src.rename(src.with_name("renamed-" + src.name))
    found = pin.breaches(root, history=False)
    assert any("pinned but gone" in f for f in found)
    assert any("no pin line" in f for f in found)


def test_an_unpinned_new_source_is_named_and_pinning_it_adds_only_its_line(tmp_path):
    root = _copy(tmp_path)
    new = root / pin.SOURCES / "NEW-2026-12-15-source.md"
    new.write_text("founder words\n", encoding="utf-8")
    assert any("no pin line" in f for f in pin.breaches(root, history=False))
    before = pin.parse((root / pin.PIN).read_text(encoding="utf-8"))
    assert pin.add_new(root) == [new.relative_to(root).as_posix()]
    after = pin.parse((root / pin.PIN).read_text(encoding="utf-8"))
    assert {k: v for k, v in after.items() if k in before} == before
    assert pin.breaches(root, history=False) == []


def test_the_pin_script_never_rewrites_a_digest(tmp_path):
    root = _copy(tmp_path)
    src = _one_source(root)
    src.write_bytes(b"rewritten")
    text = (root / pin.PIN).read_text(encoding="utf-8")
    pin.add_new(root)                                   # adds nothing for an edited, already pinned file
    assert (root / pin.PIN).read_text(encoding="utf-8") == text


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_lines_added_at_the_end_are_pinned_again_and_the_older_words_stay_held(tmp_path):
    root = _copy(tmp_path)
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "pin")
    src = _one_source(root)
    rel = src.relative_to(root).as_posix()
    original = src.read_bytes()
    assert original.endswith(b"\n")
    src.write_bytes(original + b"\n## Repeated 2026-11-22\n")
    assert [f for f in pin.breaches(root) if "lines added after" in f and rel in f]
    assert pin.add_new(root) == [rel]
    assert pin.breaches(root) == []
    _git(root, "commit", "-qam", "repeat")
    # An edit of the older words, repinned by hand, is still caught, and so is taking the added lines back out.
    for data in (original[1:] + b"\n## Repeated 2026-11-22\n", original):
        src.write_bytes(data)
        pins = pin.parse((root / pin.PIN).read_text(encoding="utf-8"))
        pins[rel] = pin.digest(data)
        (root / pin.PIN).write_text(pin.render(pins), encoding="utf-8")
        assert any("digest of " + rel + " changed" in f for f in pin.breaches(root))


def test_a_malformed_or_doubled_pin_line_is_refused():
    with pytest.raises(ValueError):
        pin.parse("not-a-digest  docs/intent/sources/x.md\n")
    line = "0" * 64 + "  docs/intent/sources/x.md\n"
    with pytest.raises(ValueError):
        pin.parse(line + line)


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                    *args], cwd=root, check=True, capture_output=True)


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_a_pin_line_removed_or_changed_in_a_later_commit_is_named(tmp_path):
    root = _copy(tmp_path)
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "pin")
    assert pin.breaches(root) == []
    # Edit a source AND rewrite its pin line to match: the tree check alone passes; history catches it.
    src = _one_source(root)
    src.write_bytes(b"tampered\n" + src.read_bytes())
    pins = pin.parse((root / pin.PIN).read_text(encoding="utf-8"))
    rel = src.relative_to(root).as_posix()
    pins[rel] = pin.digest(src.read_bytes())
    (root / pin.PIN).write_text(pin.render(pins), encoding="utf-8")
    assert pin.breaches(root, history=False) == []
    found = pin.breaches(root)
    assert any("digest of " + rel + " changed" in f for f in found)
    # Remove the line and the file, and commit it: the earlier committed version still names the loss.
    del pins[rel]
    src.unlink()
    (root / pin.PIN).write_text(pin.render(pins), encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "drop")
    found = pin.breaches(root)
    assert any("line for " + rel in f and "was removed" in f for f in found)
