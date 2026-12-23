"""A built-in manifest that names the interpreter names it the same way in every process.

Four built-ins (``venture.assess``, ``organs.exchange``, ``daleobanks.verify``, ``daleobanks.publish``) record
the interpreter in ``binaries``, and the manifest digest is part of the payload the Gate witnesses. The
independent appraiser re-derives that digest in a separate process. Started through a path holding ``..``
(``../venv/bin/python``), the engine recorded ``.../x/../venv/bin/python`` while the appraiser's process saw the
normalized path, so the two digests differed and an approved organ delivery was REFUTED: "completed action lacks
its signed strategy's Gate receipt" (found on #313 round 9; reproduced on 691935aa).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NAMES = ("venture.assess", "organs.exchange", "daleobanks.verify", "daleobanks.publish")
PROBE = ("import json; from greg.capabilities import BUILTINS; "
         f"print(json.dumps({{n: BUILTINS[n][0].digest() for n in {NAMES!r}}}))")


def _digests(python: str) -> dict:
    out = subprocess.run([python, "-c", PROBE], cwd=ROOT, capture_output=True, text=True, timeout=120,
                         env={**os.environ, "PYTHONPATH": str(ROOT)}, check=True)
    return json.loads(out.stdout)


def test_the_interpreter_is_recorded_normalized_whatever_path_started_it():
    # Python normalizes an absolute start path itself, but joins a relative one to the working directory as
    # written, so sys.executable keeps the "..": the case the appraiser disagreed with.
    exe = Path(sys.executable)
    relative = os.path.relpath(exe.parent / ".." / exe.parent.name / exe.name, ROOT)   # e.g. ../venv/bin/../bin/python
    assert ".." in Path(relative).parts
    assert _digests(relative) == _digests(str(exe))


def test_each_interpreter_manifest_names_an_absolute_normalized_path():
    from greg.capabilities import BUILTINS
    for name in NAMES:
        (binary,) = BUILTINS[name][0].binaries
        assert os.path.isabs(binary) and binary == os.path.normpath(binary), name
