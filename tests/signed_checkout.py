"""A copy of this checkout in which a throwaway test key authorized every changed protected file (see conftest.py)."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

from governance import integrity

SOURCE = Path(integrity.KERNEL_ROOT)
_built: Path | None = None


def build(tmp_path_factory) -> Path:
    global _built
    report = integrity.verify(str(SOURCE), read_history=False)
    if report.intact:
        return SOURCE
    if _built is None:
        _built = _copy(tmp_path_factory.mktemp("signed-checkout"), report)
    return _built


def _copy(root: Path, report) -> Path:
    from greg.founder import generate_founder_key, load_founder_key
    for finding in report.findings:             # a missing, added or unsound file is not ours to paper over
        assert finding.verdict is integrity.Verdict.UNAUTHORIZED_CHANGE, finding
    listed = subprocess.run(["git", "-C", str(SOURCE), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                            check=True, capture_output=True, text=True).stdout.split("\0")
    for relative in filter(None, listed):
        source = SOURCE / relative
        if source.exists() or source.is_symlink():
            (root / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, root / relative, follow_symlinks=False)
    pem = root.parent / (root.name + "-test-key.pem")
    generate_founder_key(pem, None)
    key = load_founder_key(pem, None)
    keys = json.loads((root / integrity.FOUNDER_KEYS).read_text())
    keys["genesis"] = [{"public_key": integrity.public_hex_of(key), "label": "test"}]
    (root / integrity.FOUNDER_KEYS).write_text(json.dumps(keys))
    record = json.loads((root / integrity.AUTHORIZATIONS).read_text())
    for finding in report.findings:
        body = integrity.authorization_body(str(root), finding.artifact, finding.observed_sha256, "test checkout")
        record["authorizations"].append(integrity.sign_envelope(key, integrity.AUTHORIZE, body))
        (root / integrity.AUTHORIZATIONS).write_text(json.dumps(record))
    git = ["git", "-C", str(root), "-c", "user.name=test", "-c", "user.email=test@localhost", "-c", "commit.gpgsign=false"]
    for args in (["init", "-q", "-b", "main"], ["add", "-A", "-f"], ["commit", "-q", "-m", "signed test checkout"]):
        subprocess.run([*git, *args], check=True, capture_output=True)
    assert integrity.verify(str(root), read_history=False).intact
    return root
