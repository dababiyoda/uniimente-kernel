"""The CI gate scripts, run by the suite (#16): each passes here and each fails
on a planted fault. A gate nobody has seen fail is not known to work."""
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _run(root, script):
    return subprocess.run([sys.executable, os.path.join(root, "scripts", "ci", script)],
                          capture_output=True, text=True, timeout=120)


@pytest.mark.parametrize("script", sorted(
    n for n in os.listdir(os.path.join(ROOT, "scripts", "ci")) if n.endswith(".py")))
def test_every_gate_passes_on_this_tree_and_is_wired_into_ci(script):
    result = _run(ROOT, script)
    assert result.returncode == 0, result.stdout + result.stderr
    with open(os.path.join(ROOT, ".github", "workflows", "canonical-ci.yml")) as fh:
        assert f"scripts/ci/{script}" in fh.read()


def _break_schema(root):
    os.makedirs(root / "contracts")
    (root / "contracts" / "x.schema.json").write_text('{"$ref": "#/$defs/none"}')


def _second_gate(root):
    for name in ("constitution/constitution.ucl", "policy/consequence_gate.py",
                 "other/consequence_gate.py", "a/authority-matrix.yaml",
                 "a/legal-principals.yaml", "a/organ-registry.yaml", "a/agent-registry.yaml"):
        os.makedirs((root / name).parent, exist_ok=True)
        (root / name).write_text("")


def _unsealed(root):
    os.makedirs(root / "developmental")
    (root / "developmental" / "__main__.py").write_text(
        'import json; print(json.dumps({"external_effects": 1}))')


@pytest.mark.parametrize("script,plant,says", [
    ("check_schema_refs.py", _break_schema, "unresolvable"),
    ("check_authority_singleton.py", _second_gate, "a second path to external effect"),
    ("check_sealed_developmental.py", _unsealed, "external_effects")])
def test_the_gate_catches_a_planted_fault(tmp_path, script, plant, says):
    os.makedirs(tmp_path / "scripts" / "ci")
    shutil.copy(os.path.join(ROOT, "scripts", "ci", script), tmp_path / "scripts" / "ci")
    plant(tmp_path)
    result = _run(str(tmp_path), script)
    assert result.returncode == 1 and says in result.stdout, result.stdout + result.stderr
