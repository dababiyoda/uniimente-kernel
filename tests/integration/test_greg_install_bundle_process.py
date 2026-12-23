"""S26-A (directive 2026-10-28, section 26: "DOWNLOAD GREG -> INSTALL -> AUTHENTICATE AS FOUNDER -> ENROLL BODY"):
one path from a downloaded, verified bundle to a running GREG, without a clone.

`install.sh --make-bundle` writes a reproducible archive of every tracked file with a per-file manifest inside
(BUNDLE.json, BUNDLE-SHA256SUMS) and the archive's sha256. `install.sh --bundle FILE --sha256 HEX`, run from a
lone copy of install.sh, refuses the archive unless its digest is the published one, refuses members outside the
bundle's one folder and anything that is not a plain file or folder, extracts it to a release folder named by the
digest, refuses it unless every file matches the manifest and nothing is unlisted, and only then runs the installer
inside the verified release. The first test then starts the Body as its own OS process (`python -m greg run`)
from that release and watches it accept the founder's signed designation.

What stands in for Alfonso's Chromebook: this Linux container (--allow-other-linux), no systemd unit
(--no-service; the test starts `greg run` itself), and a per-test founder key without a passphrase. The digest
proves the bytes are the published ones; nothing here proves who published them.
"""
from __future__ import annotations

import gzip
import io
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tarfile
import time

import pytest

from greg.body import observe
from greg.cli import bundle_verify

ROOT = Path(__file__).resolve().parents[2]
INSTALL = ROOT / "greg/chromebook/install.sh"


def env_for(tmp_path: Path) -> dict:
    home = tmp_path / "userhome"
    home.mkdir(exist_ok=True)
    env = {**os.environ, "HOME": str(home)}
    env.pop("GREG_FOUNDER_PASSPHRASE", None)
    env.pop("PYTHONPATH", None)
    return env


def sh(args, env, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", *map(str, args)], capture_output=True, text=True, env=env, timeout=600, **kw)


def digest_of(bundle_dir: Path) -> tuple[Path, str]:
    (sums,) = bundle_dir.glob("*.sha256")
    hexd, name = sums.read_text().split()
    return bundle_dir / name, hexd


def tiny_repo(tmp_path: Path) -> Path:
    """A small git checkout holding a copy of install.sh, for fast bundle-format tests."""
    repo = tmp_path / "tiny"
    (repo / "greg/chromebook").mkdir(parents=True)
    shutil.copy(INSTALL, repo / "greg/chromebook/install.sh")
    (repo / "README.md").write_text("tiny\n")
    (repo / "tool.sh").write_text("#!/bin/sh\necho hi\n")
    (repo / "tool.sh").chmod(0o755)
    git = lambda *a: subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                    check=True, capture_output=True)
    git("init", "-q", "-b", "main"); git("add", "-A"); git("commit", "-q", "-m", "tiny")
    return repo


def events(home: Path, prefix: str) -> list[dict]:
    with observe(home, actor="spiffe://uniimente.internal/greg/install-bundle-test") as journal:
        return [e.payload for e in journal.replay(prefix)]


def wait_for(predicate, *, timeout=120, what="condition"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            value = predicate()
        except (FileNotFoundError, json.JSONDecodeError, ValueError, KeyError):
            value = None
        if value:
            return value
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for {what}")


def test_a_downloaded_bundle_is_verified_installed_and_runs_a_real_body(tmp_path):
    env = env_for(tmp_path)
    made = sh([INSTALL, "--make-bundle", tmp_path / "published", "--allow-dirty"], env)
    assert made.returncode == 0, made.stderr[-2000:]
    bundle, published = digest_of(tmp_path / "published")
    head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    assert f"Commit: {head}" in made.stdout

    # The founder has two downloads and no clone: the bundle and the lone installer script.
    download = tmp_path / "Downloads"
    download.mkdir()
    shutil.copy(bundle, download / bundle.name)
    shutil.copy(INSTALL, download / "install.sh")
    home, key, bin_dir, releases = tmp_path / "body", tmp_path / "founder.pem", tmp_path / "bin", tmp_path / "releases"
    install_args = [download / "install.sh", "--bundle", download / bundle.name, "--sha256", published,
                    "--releases", releases, "--allow-other-linux", "--no-service", "--skip-deps", "--no-passphrase",
                    "--python", sys.executable, "--home", home, "--key", key, "--bin-dir", bin_dir,
                    "--read-root", tmp_path / "src", "--deliver-root", tmp_path / "GREG"]
    installed = sh(install_args, env, cwd=download)
    assert installed.returncode == 0, installed.stdout[-3000:] + installed.stderr[-3000:]
    assert "sha256 matches the published digest." in installed.stdout
    release = releases / published
    assert f"release at {release}" in installed.stdout
    assert f"Installing verified bundle {published} of code {head}" in installed.stdout
    assert "greg bundle verify: the release matches its manifest." in installed.stdout
    assert not (release / ".git").exists()
    wrapper = (bin_dir / "greg").read_text()
    assert f'PYTHONPATH="{release}' in wrapper

    def greg(*args, check=True):
        # Run from inside a kernel checkout on purpose: its greg/ must not shadow the release's (python -P).
        out = subprocess.run([str(bin_dir / "greg"), *args], capture_output=True, text=True, env=env, timeout=120,
                             cwd=ROOT)
        assert not check or out.returncode == 0, out.stderr[-2000:]
        return out

    report = json.loads(greg("bundle", "verify").stdout)
    assert report["packaged"] and report["verified"] and report["commit"] == head, report
    assert report["files"] == len((release / "BUNDLE-SHA256SUMS").read_text().splitlines())
    status = json.loads(greg("status").stdout)
    assert status["security"]["founder_keys_enrolled"]

    # GREG runs: the Body as its own OS process, from the verified release and nothing else.
    run_env = {**env, "PYTHONPATH": str(release)}
    where = subprocess.run([sys.executable, "-c", "import greg; print(greg.__file__)"], cwd=release, env=run_env,
                           capture_output=True, text=True, check=True).stdout.strip()
    assert Path(where).resolve() == (release / "greg/__init__.py").resolve()
    log = tmp_path / "body.log"
    body = subprocess.Popen([sys.executable, "-m", "greg", "--home", str(home), "run", "--tick-seconds", "0.1"],
                            cwd=release, env=run_env, stdout=log.open("a"), stderr=subprocess.STDOUT)
    try:
        designated = wait_for(lambda: events(home, "body.designated"), what="the body accepting its designation")
        assert designated[0]["purpose"] == "first_founder_body"
        beat = wait_for(lambda: json.loads((home / "heartbeat.json").read_text()), what="a heartbeat")
        assert beat["pid"] == body.pid
        assert json.loads(greg("status").stdout)["designation"][0]["purpose"] == "first_founder_body"
    finally:
        body.send_signal(signal.SIGTERM)
        try:
            body.wait(timeout=30)
        except subprocess.TimeoutExpired:
            body.kill()
            body.wait(timeout=10)
    assert body.returncode is not None, log.read_text()[-2000:]

    # Running again with the same bundle keeps the release (bytecode written while it ran is not part of it).
    again = sh(install_args, env, cwd=download)
    assert again.returncode == 0, again.stdout[-3000:] + again.stderr[-3000:]
    assert "is already here and still verifies" in again.stdout

    # A release changed after install is caught by `greg bundle verify` and by the installer, which leaves it as is.
    target = release / "greg/doctor.py"
    target.write_text(target.read_text() + "\n# changed after install\n")
    drift = greg("bundle", "verify", check=False)
    assert drift.returncode == 3
    assert json.loads(drift.stdout)["changed"] == ["greg/doctor.py"]
    refused = sh(install_args, env, cwd=download)
    assert refused.returncode == 18
    assert "no longer matches its bundle" in refused.stderr
    assert target.read_text().endswith("# changed after install\n")


def test_make_bundle_is_reproducible_names_its_commit_and_refuses_a_dirty_tree(tmp_path):
    env, repo = env_for(tmp_path), tiny_repo(tmp_path)
    script = repo / "greg/chromebook/install.sh"
    first, second = (sh([script, "--make-bundle", tmp_path / d], env) for d in ("one", "two"))
    assert first.returncode == 0 and second.returncode == 0, first.stderr + second.stderr
    (b1, d1), (b2, d2) = digest_of(tmp_path / "one"), digest_of(tmp_path / "two")
    assert d1 == d2 and b1.read_bytes() == b2.read_bytes()
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    with tarfile.open(b1) as archive:
        names = archive.getnames()
        meta = json.load(archive.extractfile("uniimente-kernel/BUNDLE.json"))
        sums = archive.extractfile("uniimente-kernel/BUNDLE-SHA256SUMS").read().decode()
        assert archive.getmember("uniimente-kernel/tool.sh").mode & 0o111
    assert meta == {"format": "greg-bundle/1", "commit": head, "branch": "main", "dirty": False}
    assert b1.name == f"greg-bundle-{head[:12]}.tar.gz"
    assert sorted(line.split("  ", 1)[1] for line in sums.splitlines()) == [
        "BUNDLE.json", "README.md", "greg/chromebook/install.sh", "tool.sh"]
    assert all(n == "uniimente-kernel" or n.startswith("uniimente-kernel/") for n in names)

    (repo / "README.md").write_text("changed\n")
    dirty = sh([script, "--make-bundle", tmp_path / "three"], env)
    assert dirty.returncode == 19 and "Tracked files differ" in dirty.stderr
    assert not (tmp_path / "three").exists()
    marked = sh([script, "--make-bundle", tmp_path / "four", "--allow-dirty"], env)
    assert marked.returncode == 0 and "DIRTY" in marked.stdout
    b4, _ = digest_of(tmp_path / "four")
    assert b4.name.endswith("-dirty.tar.gz")
    with tarfile.open(b4) as archive:
        assert json.load(archive.extractfile("uniimente-kernel/BUNDLE.json"))["dirty"] is True


def _tiny_bundle(tmp_path: Path, env: dict) -> tuple[Path, str]:
    repo = tiny_repo(tmp_path)
    made = sh([repo / "greg/chromebook/install.sh", "--make-bundle", tmp_path / "published"], env)
    assert made.returncode == 0, made.stderr
    return digest_of(tmp_path / "published")


def _install(tmp_path: Path, env: dict, bundle, digest) -> subprocess.CompletedProcess:
    lone = tmp_path / "Downloads/install.sh"
    lone.parent.mkdir(exist_ok=True)
    shutil.copy(INSTALL, lone)
    return sh([lone, "--bundle", bundle, "--sha256", digest, "--releases", tmp_path / "releases",
               "--allow-other-linux", "--no-service", "--skip-deps", "--no-passphrase", "--python", sys.executable,
               "--home", tmp_path / "body", "--key", tmp_path / "k.pem", "--bin-dir", tmp_path / "bin"], env)


def _nothing_installed(tmp_path: Path) -> None:
    releases = tmp_path / "releases"
    assert not releases.exists() or not any(releases.iterdir())
    assert not (tmp_path / "bin").exists() and not (tmp_path / "body").exists()


def test_a_bundle_whose_bytes_are_not_the_published_ones_is_refused_before_extraction(tmp_path):
    env = env_for(tmp_path)
    bundle, published = _tiny_bundle(tmp_path, env)
    forged = tmp_path / "forged.tar.gz"
    data = bytearray(bundle.read_bytes())
    data[len(data) // 2] ^= 0x01
    forged.write_bytes(bytes(data))
    refused = _install(tmp_path, env, forged, published)
    assert refused.returncode == 18, refused.stdout + refused.stderr
    assert f"not the published {published}" in refused.stderr
    _nothing_installed(tmp_path)


def _repack(members: list[tuple[tarfile.TarInfo, bytes | None]], out: Path) -> str:
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.GNU_FORMAT) as archive:
        for info, content in members:
            archive.addfile(info, io.BytesIO(content) if content is not None else None)
    out.write_bytes(gzip.compress(raw.getvalue(), mtime=0))
    import hashlib
    return hashlib.sha256(out.read_bytes()).hexdigest()


def _members(bundle: Path) -> list[tuple[tarfile.TarInfo, bytes | None]]:
    with tarfile.open(bundle) as archive:
        return [(m, archive.extractfile(m).read() if m.isfile() else None) for m in archive.getmembers()]


@pytest.mark.parametrize("attack", ["parent_path", "outside_folder", "symlink", "unlisted_file", "unlisted_bytecode",
                                    "edited_file"])
def test_a_bundle_matching_its_digest_but_unsafe_or_inconsistent_inside_is_refused(tmp_path, attack):
    """The digest only says these are the published bytes; the installer still refuses a hostile or broken one."""
    env = env_for(tmp_path)
    bundle, _ = _tiny_bundle(tmp_path, env)
    members = _members(bundle)
    if attack == "parent_path":
        info = tarfile.TarInfo("uniimente-kernel/../escaped.txt"); info.size = 3
        members.append((info, b"bad"))
    elif attack == "outside_folder":
        info = tarfile.TarInfo("elsewhere/x.txt"); info.size = 3
        members.append((info, b"bad"))
    elif attack == "symlink":
        info = tarfile.TarInfo("uniimente-kernel/link"); info.type = tarfile.SYMTYPE; info.linkname = "/etc/passwd"
        members.append((info, None))
    elif attack == "unlisted_file":
        info = tarfile.TarInfo("uniimente-kernel/greg/sitecustomize.py"); info.size = 9
        members.append((info, b"import os"))
    elif attack == "unlisted_bytecode":
        # A fresh bundle never holds bytecode (it carries tracked files only), so a planted .pyc, which Python
        # would load in place of its source, is refused at install even though a running release may write some.
        info = tarfile.TarInfo("uniimente-kernel/greg/__pycache__/cli.cpython-311.pyc"); info.size = 9
        members.append((info, b"planted!!"))
    else:
        members = [(m, (b"echo changed\n" if m.name.endswith("/tool.sh") else c)) for m, c in members]
        for m, c in members:
            if c is not None:
                m.size = len(c)
    hostile = tmp_path / "hostile.tar.gz"
    refused = _install(tmp_path, env, hostile, _repack(members, hostile))
    assert refused.returncode == 18, refused.stdout + refused.stderr
    expected = {"parent_path": "'..' in its path", "outside_folder": "outside uniimente-kernel/",
                "symlink": "not a plain file or folder", "unlisted_file": "do not match its own manifest",
                "unlisted_bytecode": "do not match its own manifest",
                "edited_file": "do not match its own manifest"}[attack]
    assert expected in refused.stderr
    assert not (tmp_path / "escaped.txt").exists() and not (tmp_path / "releases/escaped.txt").exists()
    _nothing_installed(tmp_path)


def test_a_bundle_needs_a_published_digest_and_only_downloads_over_https(tmp_path):
    env = env_for(tmp_path)
    bundle, published = _tiny_bundle(tmp_path, env)
    lone = tmp_path / "install.sh"
    shutil.copy(INSTALL, lone)
    cases = [(["--bundle", bundle], "needs --sha256"),
             (["--bundle", bundle, "--sha256", "abc"], "64 hexadecimal"),
             (["--bundle", "http://example.invalid/b.tar.gz", "--sha256", published], "Only https://"),
             (["--bundle", tmp_path / "absent.tar.gz", "--sha256", published], "No bundle file"),
             (["--bundle", bundle, "--make-bundle", tmp_path / "x"], "separate steps")]
    for extra, words in cases:
        out = sh([lone, *extra, "--releases", tmp_path / "releases"], env)
        assert out.returncode == 64, (extra, out.stdout, out.stderr)
        assert words in out.stderr
    _nothing_installed(tmp_path)


def test_greg_bundle_verify_reads_only_and_tells_a_checkout_from_a_changed_release(tmp_path):
    checkout = subprocess.run([sys.executable, "-m", "greg", "bundle", "verify"], cwd=ROOT,
                              env={**os.environ, "PYTHONPATH": str(ROOT)}, capture_output=True, text=True)
    assert checkout.returncode == 0
    assert json.loads(checkout.stdout)["packaged"] is False

    env = env_for(tmp_path)
    bundle, _ = _tiny_bundle(tmp_path, env)
    with tarfile.open(bundle) as archive:
        archive.extractall(tmp_path / "x", **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
    release = tmp_path / "x/uniimente-kernel"
    clean = bundle_verify(release)
    assert clean["verified"] and clean["files"] == 4 and clean["dirty"] is False
    (release / "__pycache__").mkdir()
    (release / "__pycache__/m.pyc").write_bytes(b"x")
    assert bundle_verify(release)["verified"]          # run-time bytecode is not part of a bundle
    (release / "README.md").write_text("edited\n")
    (release / "tool.sh").unlink()
    (release / "extra.py").write_text("x = 1\n")
    report = bundle_verify(release)
    assert not report["verified"]
    assert (report["changed"], report["missing"], report["unlisted"]) == (["README.md"], ["tool.sh"], ["extra.py"])
