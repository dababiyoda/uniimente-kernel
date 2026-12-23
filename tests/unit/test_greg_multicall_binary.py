"""A tool installed as a link to a multi-call binary (busybox, uutils, a wrapper) is run under its own name.

Such a binary decides what to do from the name it was called by, so running the link's target runs the wrong tool:
31 PDF tests failed that way where ``pdftotext`` is a link. The path GREG pins therefore keeps the tool's name.
What the path is trusted for must still follow the link to the real file: the content hash, the package that owns
it, and the Landlock grants.
"""
from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

import pytest

from greg import capabilities, genesis as genesis_mod, isolation, licensing
from greg.capabilities import CapabilityError, CapabilityManifest, InvocationContext, installed_binary

TOOL = genesis_mod.Candidate("reader", ("{binary}", "{file}"), "words")


@pytest.fixture
def box(tmp_path):
    """bin/reader -> alternatives/reader -> lib/box, as Debian's /etc/alternatives lays it out."""
    for name in ("bin", "alternatives", "lib"):
        (tmp_path / name).mkdir()
    target = tmp_path / "lib" / "box"
    target.write_text('#!/bin/sh\necho "called as $(basename "$0")"\n')
    target.chmod(0o755)
    (tmp_path / "alternatives" / "reader").symlink_to(target)
    (tmp_path / "bin" / "reader").symlink_to(tmp_path / "alternatives" / "reader")
    return tmp_path


def locate(monkeypatch, directory, name="reader"):
    """``installed_binary`` with ``directory`` standing in for the standard system path."""
    real = shutil.which
    with monkeypatch.context() as patch:
        patch.setattr(capabilities.shutil, "which", lambda n, **_: real(n, path=str(directory)))
        return installed_binary(name)


def pinned(binary, workspace, root):
    """An adapter and context bound to ``binary`` by content, as registration binds them."""
    manifest = CapabilityManifest.__new__(CapabilityManifest)
    object.__setattr__(manifest, "provenance", {"binary_sha256": hashlib.sha256(Path(binary).read_bytes()).hexdigest()})
    ctx = InvocationContext(workspace=workspace, read_roots=(root,), secrets=None, manifest=manifest)
    return genesis_mod.catalog_adapter("x", TOOL, binary, {"description": "x", "output_field": "words"}), ctx


def test_a_linked_tool_keeps_the_name_it_is_called_by(box, monkeypatch):
    found = locate(monkeypatch, box / "bin")
    assert found == str(box / "bin" / "reader")
    code, out, _ = genesis_mod._run_bounded([found], box, "reader")
    assert (code, out) == (0, b"called as reader\n")


def test_a_linked_directory_is_still_resolved(box, monkeypatch):
    (box / "sbin").symlink_to(box / "bin")                       # /bin -> /usr/bin on a merged-/usr host
    assert locate(monkeypatch, box / "sbin") == str(box / "bin" / "reader")
    assert locate(monkeypatch, box / "sbin", "absent") is None


@pytest.mark.parametrize("change", ["link retargeted", "target edited"])
def test_a_change_behind_the_link_is_refused_before_it_runs(box, monkeypatch, change):
    binary = locate(monkeypatch, box / "bin")
    (box / "in.txt").write_text("x")
    adapter, ctx = pinned(binary, box / "ws", box)
    ran = []
    monkeypatch.setattr(genesis_mod, "_run_bounded", lambda argv, *_: ran.append(argv) or (0, b"3\n", ""))
    adapter({"path": str(box / "in.txt")}, ctx)
    assert ran == [[binary, str(box / "in.txt")]]
    if change == "link retargeted":
        other = box / "lib" / "other"
        other.write_text("#!/bin/sh\necho other\n")
        other.chmod(0o755)
        link = box / "alternatives" / "reader"
        link.unlink()
        link.symlink_to(other)
    else:
        with open(box / "lib" / "box", "a") as target:
            target.write("# edited\n")
    with pytest.raises(CapabilityError, match="changed since verification"):
        adapter({"path": str(box / "in.txt")}, ctx)
    assert len(ran) == 1


@pytest.mark.skipif(shutil.which("dpkg-query") is None or licensing.system_binary("/usr/bin/sha256sum") is None,
                    reason="needs a dpkg body whose sha256sum belongs to a package")
def test_package_and_license_are_those_of_the_file_behind_the_link(box, monkeypatch):
    link = box / "alternatives" / "reader"
    link.unlink()
    link.symlink_to("/usr/bin/sha256sum")
    found = locate(monkeypatch, box / "bin")
    assert found != os.path.realpath(found)
    direct = licensing.system_binary("/usr/bin/sha256sum")
    assert direct["package"] and licensing.system_binary(found) == direct
    assert genesis_mod._binary_license(found) == genesis_mod._binary_license("/usr/bin/sha256sum")


def test_landlock_grants_reach_the_file_behind_the_link(box, monkeypatch, tmp_path_factory):
    found = locate(monkeypatch, box / "bin")
    grants = isolation.worker_grants(tmp_path_factory.mktemp("work"), binaries=[found])
    needed = isolation.READ_FILE | isolation.EXECUTE
    assert grants[(box / "lib").resolve()] & needed == needed
    assert grants[(box / "bin").resolve()] & needed == needed


@pytest.mark.skipif(not isolation.available().get("available"), reason="needs Landlock")
def test_a_confined_process_runs_the_linked_tool_under_its_name(box, monkeypatch):
    """Granting only the link's path grants the real file (``confine_paths`` resolves it), and it still runs by name."""
    found = locate(monkeypatch, box / "bin")
    read, write = os.pipe()
    pid = os.fork()
    if pid == 0:
        try:
            isolation.confine_paths(read_exec=[found, "/usr", "/bin", "/lib", "/lib64"], write=["/dev/null"])
            os.dup2(write, 1)
            os.execv(found, [found])
        finally:
            os._exit(97)
    os.close(write)
    with os.fdopen(read, "rb") as stream:
        out = stream.read()
    assert (os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), out) == (0, b"called as reader\n")
