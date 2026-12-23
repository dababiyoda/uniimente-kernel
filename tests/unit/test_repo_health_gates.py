"""Gate liveness and the environment doctor (scripts/repo_review.py, scripts/dev_env_check.py).

Gate liveness: every mutation anchor the static reader can read still occurs in its
target file, every mutation gate lists a mutant, and a workflow step runs it without
being asked, except the gates on the KEPT list. That list is compared with the tree, not with what it was, so its
contents are pinned here: it can lose an entry, and gains one only by an edit to the
pin. A stale anchor otherwise surfaces only when the gate itself runs in CI, which
is still how it surfaces for a gate whose anchors are not written as literals.

Environment doctor: names the machine-side causes of test failure before tests run
(register P-8 and P-14).
"""
import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


review = _load("repo_review")
doctor = _load("dev_env_check")


# ------------------------------------------------------------------ gate liveness

def test_no_mutation_anchor_is_stale():
    gates = review.gate_liveness(ROOT)
    assert sum(r["anchors_checked"] for r in gates.values()) > 1500  # the check is not vacuous
    stale = {g: r["stale"] for g, r in gates.items() if r["stale"]}
    assert not stale, stale


def test_unwired_gates_match_the_shrink_only_list():
    gates = review.gate_liveness(ROOT)
    unwired = {g for g, r in gates.items() if not r["wired"]}
    assert review.ratchet(unwired, review.KEPT_UNWIRED_GATES) == {"new": [], "gone": []}


# The mutation gates no workflow runs. Running check_seed_mutants.py in CI is the founder's or CI owner's decision
# (register S-3); tolerating another unwired gate is a decision of the same kind, made by editing this set.
PINNED_UNWIRED = {"check_seed_mutants.py"}


def test_the_kept_unwired_list_cannot_grow_past_its_pin():
    """test_unwired_gates_match_the_shrink_only_list passes when a new gate no workflow names is added to
    KEPT_UNWIRED_GATES in the same change: ratchet() has no base to compare with. This pin is what refuses that."""
    assert set(review.KEPT_UNWIRED_GATES) <= PINNED_UNWIRED


def test_the_directive_map_calls_unwired_only_a_gate_that_still_is():
    """Directive ask S69.A6 stays open partly because a gate runs in no workflow, and names it in its blocker's
    reason. A reason is free text no check reads, so wiring that gate would leave the sentence standing: every gate
    file the reason names must still be on the kept list. A met ask has no blocker and names none."""
    doc = json.loads((ROOT / "acceptance" / "directive-sections.json").read_text(encoding="utf-8"))
    [ask] = [a for s in doc["sections"] for a in s["asks"] if a["id"] == "S69.A6"]
    named = set(re.findall(r"check_\w*mutants?\w*\.py", (ask.get("blocker") or {}).get("reason", "")))
    assert named <= set(review.KEPT_UNWIRED_GATES), sorted(named - set(review.KEPT_UNWIRED_GATES))


def test_no_gate_can_judge_a_mutant_on_the_bytecode_of_the_one_before_it():
    """Python reuses cached bytecode when a source keeps its size and whole-second mtime, so two same-sized edits of
    one file inside a second ran the first edit twice (check_worker_appraisal_mutants.py, seen in CI). A gate runs
    without bytecode, through the shared harness, or in a fresh copy per mutant."""
    fresh_copy = {"check_seed_mutants.py"}
    gates = sorted((ROOT / "scripts" / "ci").glob("check_*mutants.py"))
    assert len(gates) > 20
    open_ = [g.name for g in gates if g.name not in fresh_copy
             and not re.search(r"PYTHONDONTWRITEBYTECODE|from mutation_harness import", g.read_text(encoding="utf-8"))]
    assert open_ == []
    assert "PYTHONDONTWRITEBYTECODE" in (ROOT / "scripts" / "ci" / "mutation_harness.py").read_text(encoding="utf-8")


def _mini(tmp_path, target_text, gate_text, workflow_text=""):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text(target_text)
    (tmp_path / "scripts" / "ci").mkdir(parents=True)
    (tmp_path / "scripts" / "ci" / "check_demo_mutants.py").write_text(gate_text)
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text(workflow_text)
    return tmp_path


GATE = 'MUTANTS = [("drop check", "pkg/mod.py", "if ok:", "if True:", "tests/x.py::t")]\n'
CALL = "python scripts/ci/check_demo_mutants.py"


def _workflow(run=CALL, on="[push]", job="", step=""):
    return (f"on: {on}\njobs:\n  gates:\n    runs-on: ubuntu-latest\n{job}    steps:\n      - name: gates\n{step}"
            "        run: |\n" + "".join(f"          {line}\n" for line in run.splitlines()))


RUNS = _workflow()


def test_live_anchor_passes(tmp_path):
    root = _mini(tmp_path, "if ok:\n    pass\n", GATE, RUNS)
    row = review.gate_liveness(root)["check_demo_mutants.py"]
    assert row == {"anchors_checked": 1, "stale": [], "multi_site": [], "mutants": 1, "wired": True,
                   "runs_what_it_wrote": True}


def test_moved_code_makes_the_anchor_stale(tmp_path):
    root = _mini(tmp_path, "if is_ok():\n    pass\n", GATE, RUNS)
    assert review.gate_liveness(root)["check_demo_mutants.py"]["stale"] == [
        {"target": "pkg/mod.py", "anchor": "if ok:", "sites": 0}]


def test_anchor_at_two_sites_is_advisory_not_stale(tmp_path):
    root = _mini(tmp_path, "if ok:\n    a()\nif ok:\n    b()\n", GATE, RUNS)
    row = review.gate_liveness(root)["check_demo_mutants.py"]
    assert row["stale"] == [] and row["multi_site"][0]["sites"] == 2


@pytest.mark.parametrize("rule", ["from mutation_harness import run\n", "def f(s, old):\n    return s.count(old) != 1\n",
                                  "def f(s, old):\n    assert s.count(old) == 1\n"])
def test_an_anchor_at_two_sites_is_stale_where_the_gate_wants_one(tmp_path, rule):
    """The gate fails on it, but only after a long run. On 321f3aac this check passed while the cortex gate was red:
    its anchor had come to match two places in greg/genesis.py."""
    root = _mini(tmp_path, "if ok:\n    a()\nif ok:\n    b()\n", rule + GATE, RUNS)
    row = review.gate_liveness(root)["check_demo_mutants.py"]
    assert [x["sites"] for x in row["stale"]] == [2] and row["multi_site"] == []


@pytest.mark.parametrize("op", ["copy_def", "copy_body", "append_body", "copy_class", "append_class", "seal"])
def test_the_name_an_operation_copies_is_not_an_anchor(tmp_path, op):
    """The canonical-owner guard gate copies definitions by name; 15 of its names read as anchors matching many places."""
    gate = f'MUTANTS = [("copied", [("{op}", "pkg/mod.py", "form", "pkg/other.py")], "t")]\n'
    root = _mini(tmp_path, "def form():\n    return form\n", gate, RUNS)
    assert review.gate_liveness(root)["check_demo_mutants.py"]["anchors_checked"] == 0

def test_a_gate_no_workflow_runs_is_unwired(tmp_path):
    root = _mini(tmp_path, "if ok:\n", GATE, "")
    assert review.gate_liveness(root)["check_demo_mutants.py"]["wired"] is False


@pytest.mark.parametrize("workflow", [
    _workflow("# " + CALL), _workflow("echo done  # " + CALL), _workflow("echo check_demo_mutants.py"),
    "# " + CALL + "\n" + _workflow("true"), _workflow(on="[workflow_dispatch]"), _workflow(on="workflow_dispatch"),
    _workflow(on="{workflow_dispatch: {}}"), _workflow(job="    if: false\n"),
    _workflow(step="        if: ${{ false }}\n"), _workflow("python scripts/ci/check_demo_mutants_v2.py"),
])
def test_a_gate_only_named_or_only_run_by_hand_is_unwired(tmp_path, workflow):
    """Until 2026-12-23 the file name anywhere in a workflow file, a comment included, read as wired."""
    root = _mini(tmp_path, "if ok:\n", GATE, workflow)
    assert review.gate_liveness(root)["check_demo_mutants.py"]["wired"] is False


@pytest.mark.parametrize("workflow", [
    _workflow(on="{pull_request: {}, workflow_dispatch: {}}"), _workflow(on="push"),
    _workflow("set -e\npython -B " + CALL.split(" ", 1)[1] + " --all"), _workflow(step="        if: always()\n")])
def test_a_gate_a_step_runs_is_wired(tmp_path, workflow):
    root = _mini(tmp_path, "if ok:\n", GATE, workflow)
    assert review.gate_liveness(root)["check_demo_mutants.py"]["wired"] is True


def test_every_gate_lists_a_mutant():
    """A gate whose list is empty exits 0 and proves nothing."""
    empty = sorted(g for g, r in review.gate_liveness(ROOT).items() if not r["mutants"])
    assert not empty, empty


def test_every_gate_runs_the_mutant_it_wrote():
    stale = sorted(g for g, r in review.gate_liveness(ROOT).items() if not r["runs_what_it_wrote"])
    assert not stale, f"{stale}: set PYTHONDONTWRITEBYTECODE or use mutation_harness; see _runs_what_it_wrote"


WRITES = 'shutil.copytree(a, b, ignore=shutil.ignore_patterns(".git", "__pycache__"))\npath.write_text(mutant)\n'


@pytest.mark.parametrize("gate, safe", [
    (WRITES, False), ("# PYTHONDONTWRITEBYTECODE\n" + WRITES, False),
    ('os.environ["PYTHONDONTWRITEBYTECODE"] = "1"\n' + WRITES, True), (WRITES + 'run([python, "-B", "-m", "pytest"])\n', True),
    (WRITES + 'for c in repo.rglob("__pycache__"):\n    shutil.rmtree(c)\n', True),
    ("from mutation_harness import run\n" + WRITES, True), ("print(1)\n", True), ("def (\n", False)])
def test_a_gate_that_can_run_the_mutant_before_is_found(tmp_path, gate, safe):
    root = _mini(tmp_path, "x = 1\n", gate, RUNS)
    assert review.gate_liveness(root)["check_demo_mutants.py"]["runs_what_it_wrote"] is safe


@pytest.mark.parametrize("gate, listed", [
    ("MUTANTS = []\n", 0), ("print('0/0 caught')\n", 0), ("MUTANTS = {'a': 1, 'b': 2}\n", 2),
    ("MUTANTS = [('a',)]\nMUTANTS += [('b',), ('c',)]\n", 3), ("run([('a',), ('b',)], 't', 'p')\n", 2)])
def test_the_mutants_a_gate_lists_are_counted(tmp_path, gate, listed):
    assert review.gate_liveness(_mini(tmp_path, "x = 1\n", gate, RUNS))["check_demo_mutants.py"]["mutants"] == listed


@pytest.mark.parametrize("gate", [
    'from mutation_harness import run\nM = "pkg/mod.py"\nMUTANTS = [(M, "the check is dropped", "if ok:", "if 1:")]\n',
    'M, OLD = "pkg/mod.py", "if ok:"\nMUTANTS = [(M, "the check is dropped", OLD + "\\n", "if 1:")]\n',
    'M = "pkg/mod.py"\nMUTANTS = [("the check is dropped", M, f"if ok:", "if 1:", "tests/x.py::t")]\n',
    'M = "pkg/mod.py"\nMUTANTS = [(M, "if ok:", "if 1:", "the check is dropped"), (M, "pass", "x", "y")]\n'])
def test_an_anchor_is_read_in_every_layout_the_gates_use(tmp_path, gate):
    """The shared runner's order, a gate's own loop in the same order, name first, name last; constants included."""
    live = review.gate_liveness(_mini(tmp_path, "if ok:\n    pass\n", gate, RUNS))["check_demo_mutants.py"]
    assert live["anchors_checked"] >= 1 and live["stale"] == []
    (tmp_path / "pkg" / "mod.py").write_text("if is_ok():\n    pass\n")
    moved = review.gate_liveness(tmp_path)["check_demo_mutants.py"]["stale"]
    assert {x["anchor"].strip() for x in moved} == {"if ok:"}


def test_a_list_of_test_paths_is_not_read_as_an_anchor(tmp_path):
    gate = 'TESTS = ["pkg/mod.py", "tests/unit/test_other.py"]\n'
    root = _mini(tmp_path, "x = 1\n", gate, RUNS)
    assert review.gate_liveness(root)["check_demo_mutants.py"]["anchors_checked"] == 0


@pytest.mark.parametrize("second", ["-k", "--maxfail", "greg/phone/core.js"])
def test_an_option_or_another_file_after_a_path_is_not_an_anchor(tmp_path, second):
    (tmp_path / "greg").mkdir()
    (tmp_path / "greg" / "a.py").write_text("x = 1\n")
    gate = tmp_path / "check_a_mutants.py"
    gate.write_text(f'COMMAND = ["python", "greg/a.py", {second!r}, "not slow"]\n')
    assert review._gate_anchors(gate, tmp_path) == []


def test_text_a_mutant_appends_or_creates_is_not_read_as_an_anchor(tmp_path):
    """("append", path, text) and ("create", path, text) add new text; it is not expected in the file. The
    canonical-owner guard gate (#253) uses both, and every one read as stale on the joined tree."""
    gate = ('MUTANTS = [("dup", [("append", "pkg/mod.py", "\\n\\ndef _probe():\\n    pass\\n")], "t"),\n'
            '           ("new", [("create", "pkg/mod.py", "def f():\\n    return 1\\n")], "t"),\n'
            '           ("swap", [("replace", "pkg/mod.py", "if ok:", "if True:")], "t")]\n')
    root = _mini(tmp_path, "if ok:\n    pass\n", gate, RUNS)
    row = review.gate_liveness(root)["check_demo_mutants.py"]
    assert row["stale"] == [] and row["anchors_checked"] == 1        # only the replace anchor is checked


# ---------------------------------------------------------------- environment doctor

def test_doctor_report_shape_and_read_only():
    report = doctor.build_report()
    assert report["schema"] == "uniimente.dev_env_check/1"
    assert set(report["requirements"]) == set(doctor.REQUIREMENT_FILES)
    for name in doctor.REQUIREMENT_FILES:
        assert (ROOT / name).is_file(), name   # every file it reads exists


def test_requirements_follow_includes(tmp_path):
    (tmp_path / "base.txt").write_text("alpha>=1\n# comment\n")
    (tmp_path / "top.txt").write_text("-r base.txt\nbeta==2  # pinned\n")
    assert doctor._requirements(tmp_path / "top.txt") == ["alpha>=1", "beta==2"]


def test_missing_and_wrong_version_packages_are_reported():
    assert doctor._check_requirement("uniimente-no-such-package==1.0")["ok"] is False
    assert doctor._check_requirement("pytest>=1")["ok"] is True
    assert doctor._check_requirement("pytest<1")["ok"] is False


MOUNTS = "proc /proc proc rw 0 0\n/dev/sda1 / ext4 rw 0 0\ntmpfs /tmp tmpfs rw 0 0\n"


def test_tmpfs_tempdir_is_detected_as_volatile():
    assert doctor._fs_type("/tmp/x", MOUNTS) == "tmpfs"
    assert doctor._fs_type("/home/runner/work", MOUNTS) == "ext4"
    assert "tmpfs" in doctor.VOLATILE_FS


def test_renamed_copies_of_one_body_are_reported_once(tmp_path):
    def body(var: str) -> str:
        return ("    total = 0\n" + "".join(f"    total += {var} * {i}\n" for i in range(10))
                + "    return total\n")
    (tmp_path / "a.py").write_text("def score(x):\n" + body("x"))
    (tmp_path / "b.py").write_text("def weigh(y):\n" + body("y"))
    (tmp_path / "c.py").write_text("def short(z):\n    return z\n")
    groups = review.duplicate_functions(tmp_path)
    assert [sorted(x["path"] for x in g) for g in groups] == [["a.py", "b.py"]]
