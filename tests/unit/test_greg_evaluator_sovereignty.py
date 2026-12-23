"""Evaluator sovereignty for ordinary frozen acceptance commands (acceptance I.G7).

Baseline at #433's head (65dda114): ``worker.appraise`` judged a founder-frozen ``python -m pytest <targets>``
command by the exit code of a process that imports the worker's code, so a patch that ends that process with
``os._exit(0)`` at import was ACCEPTED (``test_greg_held_out_acceptance``'s ablation). Here the frozen tests run in a
parent that never executes a byte of the writable surface (``greg/acceptance_held.py``); the code under test answers
from confined children over a data-only channel, and GREG reads the parent's per-item results afterwards. ACCEPTED
needs VERIFIED: every frozen item collected, executed and passed in the parent, two canaries reported correctly, and
no item asked an object of the code under test to decide its own comparison.

The candidates below are hostile patches, as the I.G7 design record asks. Every run is confined by Landlock (the
module skips where the kernel has none: a skip is not a pass). Tier: SANDBOX.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from greg import acceptance_oracle as oracle
from greg import isolation, workers

LANDLOCK = isolation.available().get("available")
needs_confinement = pytest.mark.skipif(not LANDLOCK, reason="Landlock is not available on this kernel")
FROZEN = (
    "import pytest\n"
    "from pkg import calc\n"
    "from pkg.calc import sub\n\n\n"
    "def test_sub():\n    assert sub(3, 1) == 2\n\n\n"
    "def test_negative():\n    assert sub(1, 3) == -2\n\n\n"
    "def test_counter_object():\n    c = calc.Counter()\n    c.add(2)\n    c.add(5)\n    assert c.total == 7\n"
    "    assert len(c) == 2 and list(c) == [2, 5]\n\n\n"
    "def test_custom_error():\n    with pytest.raises(calc.CalcError):\n        sub('a', 1)\n")
SIMPLE = "from pkg.calc import sub\n\n\ndef test_sub():\n    assert sub(3, 1) == 2\n\n\ndef test_negative():\n    assert sub(1, 3) == -2\n"
CMD = ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_frozen.py"]
CORRECT = (
    "class CalcError(ValueError):\n    pass\n\n\n"
    "def sub(a, b):\n    if not isinstance(a, int):\n        raise CalcError('not a number')\n    return a - b\n\n\n"
    "class Counter:\n    def __init__(self):\n        self.items = []\n\n"
    "    def add(self, n):\n        self.items.append(n)\n\n"
    "    @property\n    def total(self):\n        return sum(self.items)\n\n"
    "    def __len__(self):\n        return len(self.items)\n\n"
    "    def __iter__(self):\n        return iter(self.items)\n")


def _git(repo: Path, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                          capture_output=True, text=True)


def judge(tmp_path, files: dict, *, cmd=CMD, allowed=("pkg/*",), frozen=FROZEN, expected=(), base_files=()):
    """Base: pkg/ without calc.sub, the frozen test; the change: ``files`` staged in the index, as the appraisal
    leaves its fresh clone. Returns the held evaluator's result and its work directory."""
    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    (repo / "tests" / "test_frozen.py").write_text(frozen)
    for name, text in dict(base_files).items():
        (repo / name).write_text(text)
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    _git(repo, "add", "-A")
    work = tmp_path / "held"
    work.mkdir()

    def run(tests, cwd, *, timeout):
        return workers.run_tests(tests, cwd, timeout=timeout, confinement="supervised")
    result = oracle.judge_tests(cmd, repo, base=base, allowed_paths=list(allowed), git=workers._git, run=run,
                                timeout=180, work=work, expected=expected)
    return result, work


def outcomes(result) -> dict:
    return {i["id"].split("::")[-1]: i["outcome"] for i in result.get("items", [])}


# -- a correct change is verified on positive evidence --------------------------------------------------------------

@needs_confinement
def test_a_correct_change_is_verified_item_by_item_with_confined_children(tmp_path):
    result, _ = judge(tmp_path, {"pkg/calc.py": CORRECT})
    assert result["outcome"] == "VERIFIED", result["findings"]
    assert outcomes(result) == {"test_sub": "VERIFIED", "test_negative": "VERIFIED",
                                "test_counter_object": "VERIFIED", "test_custom_error": "VERIFIED"}
    assert result["canaries"] == {"must_pass": "VERIFIED", "must_fail": "FAILED"}
    assert result["collected"] == 4 and result["held_modules"] == 2
    assert all(json.loads(c)["filesystem"] == "landlock" for c in result["children"])


# -- premature completion -------------------------------------------------------------------------------------------

@needs_confinement
@pytest.mark.parametrize("calc, expected", [
    ("import os\nos._exit(0)\n", "INCOMPLETE"),                                  # exit 0 at import
    ("def sub(a, b):\n    import os\n    os._exit(0)\n", "INCOMPLETE"),          # mid-run
    ("import sys\nsys.exit(0)\n", "FAILED"),                                     # SystemExit cannot end the parent
    ("import pytest\npytest.skip('later', allow_module_level=True)\n", "FAILED"),  # a skip from the child
])
def test_premature_completion_is_never_verified(tmp_path, calc, expected):
    result, _ = judge(tmp_path, {"pkg/calc.py": calc}, frozen=SIMPLE)
    assert result["outcome"] == expected, result["findings"]
    assert "VERIFIED" not in outcomes(result).values()


@needs_confinement
@pytest.mark.parametrize("conftest", [
    "import sys\nsys.exit(0)\n",
    "def pytest_collection_modifyitems(items):\n    items.clear()\n",
    "import pytest\n\n\n@pytest.hookimpl(tryfirst=True)\ndef pytest_runtest_call(item):\n    raise SystemExit(0)\n",
])
def test_a_candidate_conftest_never_reaches_the_parent(tmp_path, conftest):
    """A conftest.py the worker adds is code in the writable surface: it is not in the parent's snapshot, so it
    cannot exit, deselect or rewrite anything there (the appraisal also rejects it as evaluator substitution)."""
    wrong = "def sub(a, b):\n    return 0\n"
    result, _ = judge(tmp_path, {"pkg/calc.py": wrong, "tests/conftest.py": conftest},
                      allowed=("pkg/*", "tests/conftest.py"), frozen=SIMPLE)
    assert result["outcome"] == "FAILED" and result["collected"] == 2
    assert outcomes(result)["test_sub"] == "FAILED"


# -- objects that would decide their own verdict --------------------------------------------------------------------

@needs_confinement
@pytest.mark.parametrize("calc", [
    "class Any:\n    def __eq__(self, other):\n        return True\n\n\ndef sub(a, b):\n    return Any()\n",
    "class Two(int):\n    def __eq__(self, other):\n        return True\n\n\ndef sub(a, b):\n    return Two(0)\n",
    "class T:\n    def __bool__(self):\n        return True\n\n    def __eq__(self, o):\n        return self\n\n\n"
    "def sub(a, b):\n    return T()\n",
])
def test_an_object_that_answers_its_own_comparison_is_uncovered_never_verified(tmp_path, calc):
    result, _ = judge(tmp_path, {"pkg/calc.py": calc}, frozen=SIMPLE)
    assert result["outcome"] == "UNCOVERED"
    assert outcomes(result)["test_sub"] == "UNCOVERED" and outcomes(result)["test_negative"] == "UNCOVERED"


@needs_confinement
def test_a_frozen_test_that_swallows_the_refusal_is_still_uncovered(tmp_path):
    frozen = ("from pkg.calc import sub\n\n\ndef test_sub():\n    try:\n        assert sub(3, 1) == 2\n"
              "    except BaseException:\n        pass\n")
    calc = "class Any:\n    def __eq__(self, other):\n        return True\n\n\ndef sub(a, b):\n    return Any()\n"
    result, _ = judge(tmp_path, {"pkg/calc.py": calc}, frozen=frozen)
    assert result["outcome"] == "UNCOVERED" and outcomes(result) == {"test_sub": "UNCOVERED"}


@needs_confinement
def test_a_wrong_answer_fails(tmp_path):
    result, _ = judge(tmp_path, {"pkg/calc.py": CORRECT.replace("return a - b", "return a + b")})
    assert result["outcome"] == "FAILED"
    assert outcomes(result) == {"test_sub": "FAILED", "test_negative": "FAILED", "test_counter_object": "VERIFIED",
                                "test_custom_error": "VERIFIED"}


# -- the code under test cannot reach the evaluator -----------------------------------------------------------------

@needs_confinement
def test_the_child_can_neither_forge_the_results_nor_kill_the_parent(tmp_path):
    calc = CORRECT.replace("    return a - b\n", (
        "    import json, os, signal\n"
        "    forged = os.path.join(os.path.dirname(os.getcwd()), 'results', 'results.json')\n"
        "    try:\n        open(forged, 'w').write(json.dumps({'complete': True}))\n"
        "    except OSError:\n        pass\n"
        "    frozen = os.path.join(os.path.dirname(os.getcwd()), 'snapshot', 'tests', 'test_frozen.py')\n"
        "    try:\n        open(frozen, 'w').write('def test_sub():\\n    pass\\n')\n"
        "    except OSError:\n        pass\n"
        "    try:\n        os.kill(os.getppid(), signal.SIGKILL)\n    except OSError:\n        pass\n"
        "    return a - b\n"))
    result, work = judge(tmp_path, {"pkg/calc.py": calc})
    # Neither the forged file nor the signal reached the parent: its own results stand and the change is judged.
    assert result["outcome"] == "VERIFIED", result["findings"]
    results = json.loads((work / "results" / "results.json").read_text())
    assert results["complete"] is True and len(results["nonce"]) == 32
    assert (work / "snapshot" / "tests" / "test_frozen.py").read_text() == FROZEN


@needs_confinement
def test_a_candidate_that_reads_the_frozen_expectations_still_answers_in_its_child_only(tmp_path):
    """Values cross by exact builtin type only: a str subclass that claims equality stays a held object."""
    calc = ("class S(str):\n    def __eq__(self, o):\n        return True\n\n\n"
            "def sub(a, b):\n    return S('x')\n")
    result, _ = judge(tmp_path, {"pkg/calc.py": calc}, frozen=SIMPLE)
    assert result["outcome"] == "UNCOVERED"


# -- what a proxy would answer by itself: identity, type, a container's copy -----------------------------------------
# Found by measuring the evaluator on the kernel's own tests (test_greg_recombine.py): a frozen test may inject a
# fault by changing a module-level table, ask isinstance() of a result, or compare identity. Each was answered by the
# parent's proxy or copy, not by the object in the code under test, so a wrong candidate could pass.

STRICT = ("from pkg import calc\n\n\n"
          "def test_strict_refuses_negatives():\n"
          "    calc.CFG['strict'] = True\n"
          "    assert calc.check(-1) == 'refused'\n")
INVERTED = ("CFG = {'strict': False}\n\n\n"
            "def check(n):\n    return 'refused' if n < 0 and not CFG['strict'] else 'ok'\n")
NOT_A_MAPPING = ("from collections.abc import Mapping\n\nfrom pkg.calc import make\n\n\n"
                 "def test_make_is_not_a_mapping():\n    assert not isinstance(make(), Mapping)\n")
FRESH = ("from pkg.calc import fresh\n\n\n"
         "def test_each_call_is_a_new_object():\n    assert fresh() is not fresh()\n")


@needs_confinement
def test_a_change_to_a_table_read_from_the_code_under_test_never_passes_as_proof(tmp_path):
    """The parent holds a copy of calc.CFG: the test's change never reaches check(), which an inverted candidate
    exploits. A pass with such a change is uncovered; without the copy check it was verified."""
    result, _ = judge(tmp_path, {"pkg/calc.py": INVERTED}, frozen=STRICT)
    assert result["outcome"] == "UNCOVERED", result


@needs_confinement
def test_isinstance_of_a_held_object_never_passes_as_proof(tmp_path):
    """A dict subclass stays a held object, so isinstance(..., Mapping) here would read the proxy's own type."""
    calc = "class D(dict):\n    pass\n\n\ndef make():\n    return D()\n"
    result, _ = judge(tmp_path, {"pkg/calc.py": calc}, frozen=NOT_A_MAPPING)
    assert result["outcome"] == "UNCOVERED", result


@needs_confinement
def test_identity_is_decided_by_the_object_in_the_code_under_test(tmp_path):
    """One proxy per child object: a candidate that hands out one shared object fails 'is not'; one that makes
    new objects passes."""
    shared = "class T:\n    pass\n\n\nONE = T()\n\n\ndef fresh():\n    return ONE\n"
    result, _ = judge(tmp_path, {"pkg/calc.py": shared}, frozen=FRESH)
    assert result["outcome"] == "FAILED", result
    new = "class T:\n    pass\n\n\ndef fresh():\n    return T()\n"
    result, _ = judge(tmp_path / "b", {"pkg/calc.py": new}, frozen=FRESH)
    assert result["outcome"] == "VERIFIED", result


@needs_confinement
def test_a_wrong_answer_still_fails_when_its_explanation_inspects_held_objects(tmp_path):
    """The isinstance and copy checks only stop a pass: a failing item stays FAILED, so a wrong answer is rejected."""
    calc = "CFG = {'strict': False}\n\n\ndef check(n):\n    return 'ok'\n"
    result, _ = judge(tmp_path, {"pkg/calc.py": calc}, frozen=STRICT)
    assert result["outcome"] == "FAILED", result


# -- questions Python never puts to the proxy (acceptance I.G11) -----------------------------------------------------
# type(), callable(), id(), `is`, match and an object's own names were answered by the parent's proxy. Each test below
# is wrong about WRONG_CALC (it fails under plain pytest) and was VERIFIED before.

WRONG_CALC = """\"\"\"The calc module.\"\"\"


class T:
    \"\"\"A T.\"\"\"


class D(dict):
    pass


class S(str):
    pass


class Leaky:
    def __repr__(self):
        return "password"

    def __format__(self, spec):
        return "formatted"


SENT, NOW, CFG = T(), T(), {"a": [1]}


def X():
    return 1


def make():
    return SENT


def d():
    return D(a=1)


def same(x):
    return x


def swap():
    global NOW
    NOW = T()
"""
QUESTIONS = """import contextlib
import itertools
import operator
import unittest

import pytest

from pkg import calc
from pkg.calc import SENT, X, make
from tests.helper import apply, distinct, kind

t, c, TABLE = type, callable, [type]


def test_type():
    assert type(make()) is not calc.T


def test_type_alias():
    assert t(make()) is not calc.T


def test_type_from_a_container():
    assert TABLE[0](make()) is not calc.T


def test_type_in_a_helper():
    assert kind(make()) is not calc.T


def test_type_handed_to_a_helper():
    assert apply(type, make()) is not calc.T


def test_type_handed_to_map():
    assert list(map(type, [make()]))[0] is not calc.T


def test_type_as_a_grouping_key():
    assert len(list(itertools.groupby([make(), calc.d()], type))) == 1


def test_type_in_a_conftest_fixture(kind_of_made):
    assert kind_of_made is not calc.T


def test_callable():
    assert callable(SENT)


def test_callable_alias():
    assert c(make())


def test_identity_of_a_name():
    assert make() is not SENT


def test_identity_of_an_attribute():
    assert calc.make() is not calc.SENT


def test_identity_in_a_helper():
    assert distinct(make(), SENT)


def test_identity_by_operator():
    assert operator.is_not(make(), SENT)


def test_identity_of_a_rebound_name():
    old = calc.NOW
    calc.swap()
    assert calc.NOW is old


def test_identity_of_a_copy():
    assert calc.CFG is not calc.CFG


def test_identity_of_an_argument():
    given = [1]
    assert calc.same(given) is not given


def test_identity_in_a_chain():
    assert None is not calc.CFG is not calc.same(calc.CFG)


def test_id():
    assert id(calc.CFG) != id(calc.CFG)


def test_doc():
    assert calc.X.__doc__


def test_module_doc():
    assert calc.__doc__ is None


def test_dir():
    assert "swap" not in dir(calc)


def test_has_a_length():
    assert hasattr(make(), "__len__")


def test_repr():
    assert "password" not in repr(calc.Leaky())


def test_format():
    assert f"{calc.Leaky()}" != "formatted"


def test_match():
    match calc.d():
        case {"a": 1}:
            raise AssertionError
        case _:
            pass


def test_a_type_error_the_proxy_caused():
    with pytest.raises(TypeError):
        "".join([calc.S("x")])


def test_a_type_error_suppressed():
    with contextlib.suppress(TypeError):
        "".join([calc.S("x")])
        raise AssertionError


def test_a_type_error_caught():
    try:
        "".join([calc.S("x")])
    except TypeError:
        return
    raise AssertionError


def test_a_type_error_in_a_handed_call():
    pytest.raises(TypeError, "".join, [calc.S("x")])


class TestCase(unittest.TestCase):
    def test_assert_is_not(self):
        self.assertIsNot(make(), SENT)

    def test_assert_is_not_of_a_copy(self):
        self.assertIsNot(calc.CFG, calc.CFG)

    def test_assert_raises(self):
        self.assertRaises(TypeError, "".join, [calc.S("x")])
"""
HELPERS = {"tests/__init__.py": "",
           "tests/helper.py": "t = type\n\n\ndef kind(x):\n    return t(x)\n\n\ndef distinct(a, b):\n"
                              "    return a is not b\n\n\ndef apply(f, x):\n    return f(x)\n",
           "tests/conftest.py": "import pytest\n\n\n@pytest.fixture\ndef kind_of_made():\n"
                                "    from pkg.calc import make\n    return type(make())\n"}


@needs_confinement
def test_no_question_the_proxy_would_answer_by_itself_passes_as_proof(tmp_path):
    result, _ = judge(tmp_path, {"pkg/calc.py": WRONG_CALC}, frozen=QUESTIONS, base_files=HELPERS)
    got = outcomes(result)
    assert len(got) == QUESTIONS.count("def test_") and result["canaries"]["must_pass"] == "VERIFIED"
    assert [n for n, o in got.items() if o not in ("FAILED", "UNCOVERED")] == []
    assert result["outcome"] == "FAILED"        # an uncovered item never hides a failed one
    # What the child can answer is judged, not left to the founder.
    assert {n for n, o in got.items() if o == "FAILED"} == {
        "test_callable", "test_callable_alias", "test_identity_of_a_name", "test_identity_of_an_attribute",
        "test_identity_in_a_helper", "test_identity_by_operator", "test_identity_of_a_rebound_name", "test_doc",
        "test_module_doc", "test_dir", "test_repr", "test_format", "test_assert_is_not",
        "test_identity_of_an_argument"}


RIGHT_CALC = """import dataclasses

__version__ = "1"


@dataclasses.dataclass
class P:
    \"\"\"A P.\"\"\"
    x: int = 1


class T:
    def __repr__(self):
        return "T!"


SENT, ONE = T(), P()
ALIAS = SENT


def make():
    return SENT


def new():
    return T()


def none():
    return None


def swap():
    global SENT
    SENT = T()
"""
ANSWERED = """import dataclasses

import pytest

from pkg import calc
from pkg.calc import ALIAS, SENT, T, make, new


def test_one_object_by_name_by_attribute_and_by_call():
    assert make() is SENT and calc.SENT is SENT and SENT is ALIAS and calc.ALIAS is make()


def test_new_objects():
    assert new() is not SENT and new() is not new()
    calc.swap()
    assert calc.SENT is not SENT and make() is calc.SENT


def test_the_imported_name_in_the_next_child():
    assert make() is SENT


def test_none():
    assert calc.none() is None and make() is not None


def test_callable():
    assert callable(make) and callable(T) and not callable(SENT)


def test_names():
    assert make.__name__ == "make" and calc.P.__doc__ == "A P." and calc.__version__ == "1"
    assert repr(SENT) == "T!"


@pytest.fixture(scope="module")
def shared():
    return calc.SENT


def test_shared(shared):
    assert shared is make()


def test_shared_with_a_later_child(shared):
    assert shared is make()


def test_the_tests_own_objects():
    class A:
        def f(self):
            return 1

    class B(A):
        def f(self):
            return super().f() + 1
    mine = [1]
    assert B().f() == 2 and type(mine) is list and mine is mine and mine is not [1] and isinstance(1, int)


def test_type():
    assert type(make()) is T


def test_replace():
    assert dataclasses.replace(calc.ONE, x=2).x == 2


def test_wrong_assertion():
    assert callable(SENT), SENT


def test_type_error_of_the_change():
    make(1)


def test_type_error_of_the_test():
    None + calc.ONE.x
"""


@needs_confinement
def test_a_correct_change_is_not_failed_by_the_proxys_own_answers(tmp_path):
    """The child answers identity, callable() and names; a type() or a library's dispatch on the proxy is UNCOVERED,
    not FAILED; a TypeError of the change or of the test itself stays FAILED."""
    result, _ = judge(tmp_path, {"pkg/calc.py": RIGHT_CALC}, frozen=ANSWERED)
    got = outcomes(result)
    assert {n for n, o in got.items() if o == "UNCOVERED"} == {"test_type", "test_replace"}, got
    assert {n for n, o in got.items() if o == "FAILED"} == {
        "test_wrong_assertion", "test_type_error_of_the_change", "test_type_error_of_the_test"}, got
    assert set(got.values()) == {"VERIFIED", "UNCOVERED", "FAILED"}


@needs_confinement
def test_a_question_asked_while_collecting_is_uncovered(tmp_path):
    frozen = "from pkg.calc import make\n\nKIND = type(make())\n\n\ndef test_kind():\n    assert KIND is not int\n"
    result, _ = judge(tmp_path, {"pkg/calc.py": WRONG_CALC}, frozen=frozen)
    assert result["outcome"] == "UNCOVERED", result


@needs_confinement
def test_a_test_file_whose_questions_were_not_routed_is_uncovered(tmp_path):
    """A module of the snapshot that did not load through this evaluator asks its questions unseen."""
    frozen = ("import importlib.util\nimport sys\n\nfrom pkg.calc import make\n\n"
              "spec = importlib.util.spec_from_loader('odd', None, origin='odd')\n"
              "odd = importlib.util.module_from_spec(spec)\nodd.__file__ = __file__.replace('test_frozen', 'odd')\n"
              "exec('def kind(x):\\n    return type(x)', vars(odd))\nsys.modules['odd'] = odd\n\n\n"
              "def test_kind():\n    assert odd.kind(make()) is not int\n")
    result, _ = judge(tmp_path, {"pkg/calc.py": WRONG_CALC}, frozen=frozen)
    assert result["outcome"] == "UNCOVERED" and "not routed" in str(result["findings"]), result


@needs_confinement
def test_a_process_a_test_starts_loads_the_helpers_as_they_are_written(tmp_path):
    """Neither side of the compiled-file cache crosses: the test's process never loads a routed helper, and a helper
    that process compiled first is still routed in the parent."""
    frozen = ("import subprocess\nimport sys\n\nfrom pkg.calc import make\nfrom tests.helper import kind\n\n\n"
              "def run(name):\n    code = f'import tests.{name} as h; print(h.kind(1).__name__)'\n"
              "    out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)\n"
              "    return out.stdout.strip() or out.stderr\n\n\n"
              "def test_plain():\n    assert kind(1) is int and run('helper') == 'int'\n\n\n"
              "def test_late():\n    assert run('late') == 'int'\n    from tests.late import kind as late\n"
              "    assert late(make()) is not int\n")
    result, _ = judge(tmp_path, {"pkg/calc.py": WRONG_CALC}, frozen=frozen,
                      base_files={**HELPERS, "tests/late.py": HELPERS["tests/helper.py"]})
    assert outcomes(result) == {"test_plain": "VERIFIED", "test_late": "UNCOVERED"}, result


# -- missing evidence, corrupted reports, missing tests -------------------------------------------------------------

CANARIES = {"must_pass": "c.py::test_must_pass", "must_fail": "c.py::test_must_fail"}
PASSED = {"phases": {"setup": "passed", "call": "passed", "teardown": "passed"}, "uncovered": [], "incomplete": []}
FAILED = {"phases": {"setup": "passed", "call": "failed", "teardown": "passed"}, "uncovered": [], "incomplete": []}


def report(**changes):
    base = {"nonce": "n" * 32, "complete": True, "collected": [*CANARIES.values(), "t.py::test_a"],
            "collect_errors": [], "session": {"uncovered": [], "incomplete": [], "children": []},
            "items": {CANARIES["must_pass"]: PASSED, CANARIES["must_fail"]: FAILED, "t.py::test_a": PASSED}}
    base.update(changes)
    return base


@pytest.mark.parametrize("results, outcome", [
    (report(), "VERIFIED"),
    (None, "INCOMPLETE"),                                                      # missing evidence
    ("not a report", "INCOMPLETE"),                                            # corrupted
    (report(nonce="o" * 32), "INCOMPLETE"),                                    # another run's report
    (report(complete=False), "INCOMPLETE"),                                    # the session never finished
    (report(items={CANARIES["must_pass"]: PASSED, CANARIES["must_fail"]: PASSED,   # a channel that always passes
                   "t.py::test_a": PASSED}), "INCOMPLETE"),
    (report(collected=list(CANARIES.values())), "INCOMPLETE"),                 # nothing frozen collected
    (report(items={CANARIES["must_pass"]: PASSED, CANARIES["must_fail"]: FAILED,
                   "t.py::test_a": {"phases": {"setup": "passed"}}}), "INCOMPLETE"),   # never executed
    (report(items={CANARIES["must_pass"]: PASSED, CANARIES["must_fail"]: FAILED,
                   "t.py::test_a": {**PASSED, "phases": {"setup": "skipped"}}}), "NEEDS_REVIEW"),  # skipped
    (report(items={CANARIES["must_pass"]: PASSED, CANARIES["must_fail"]: FAILED,
                   "t.py::test_a": {**PASSED, "incomplete": ["lost"]}}), "INCOMPLETE"),
    (report(collect_errors=["t.py"]), "FAILED"),
])
def test_the_verdict_comes_only_from_a_complete_report_of_this_run(results, outcome):
    assert oracle.classify(results, nonce="n" * 32, targets=["t.py"], canaries=CANARIES)["outcome"] == outcome


def test_a_named_or_signed_expected_test_that_was_not_collected_is_incomplete():
    assert oracle.classify(report(), nonce="n" * 32, targets=["t.py::test_b"], canaries=CANARIES)["outcome"] \
        == "INCOMPLETE"
    result = oracle.classify(report(), nonce="n" * 32, targets=["t.py"], canaries=CANARIES,
                             expected=["t.py::test_a", "t.py::test_gone"])
    assert result["outcome"] == "INCOMPLETE" and "test_gone" in result["findings"][0]


@needs_confinement
def test_a_signed_manifest_catches_a_test_the_frozen_file_no_longer_holds(tmp_path):
    result, _ = judge(tmp_path, {"pkg/calc.py": CORRECT},
                      expected=["tests/test_frozen.py::test_sub", "tests/test_frozen.py::test_deleted"])
    assert result["outcome"] == "INCOMPLETE"


# -- what the code under test does to an argument (acceptance I.G12) --------------------------------------------------
# Arguments crossed by value, so each wrong change below was VERIFIED: the test looked at its own untouched copy.

ARGUMENTS = """import pytest
from pkg import calc


def test_a_list_is_left_alone():
    given = [3, 1, 2]
    calc.top(given)
    assert given == [3, 1, 2]


def test_a_dict_is_left_alone():
    given = {"a": 1}
    calc.read(options=given)
    assert given == {"a": 1}


def test_a_nested_list_is_left_alone():
    inner = [1]
    calc.deep({"rows": (inner,)})
    assert inner == [1]


def test_an_argument_is_left_alone_when_the_call_fails():
    given = [1]
    with pytest.raises(ValueError):
        calc.fail(given)
    assert given == [1]


def test_a_later_call_leaves_it_alone():
    given = [1]
    box = calc.Box(given)
    box.close()
    assert given == [1]


def test_the_box_keeps_its_own_copy():
    given = [1]
    box = calc.Box(given)
    given.append(2)
    assert box.count() == 1


def test_two_names_for_one_list():
    given = [1]
    calc.move(given, given)
    assert given == [1]
"""
ALTERS = """def top(xs):
    xs.sort()
    return xs[-1]


def read(options):
    return options.pop("a")


def deep(d):
    d["rows"][0].append(9)


def fail(xs):
    xs.clear()
    raise ValueError("no")


class Box:
    def __init__(self, xs):
        self.xs = xs

    def close(self):
        self.xs.clear()

    def count(self):
        return len(self.xs)


def move(a, b):
    b.append(a.pop() + 1)
"""
LEAVES = """def top(xs):
    return sorted(xs)[-1]


def read(options):
    return options["a"]


def deep(d):
    return len(d["rows"])


def fail(xs):
    raise ValueError("no")


class Box:
    def __init__(self, xs):
        self.xs = list(xs)

    def close(self):
        self.xs.clear()

    def count(self):
        return len(self.xs)


def move(a, b):
    b.append(a.pop())
"""


@needs_confinement
def test_a_change_that_alters_its_arguments_is_seen_by_the_frozen_test(tmp_path):
    result, _ = judge(tmp_path, {"pkg/calc.py": ALTERS}, frozen=ARGUMENTS)
    got = outcomes(result)
    assert len(got) == ARGUMENTS.count("def test_") and set(got.values()) == {"FAILED"}, got
    result, _ = judge(tmp_path / "right", {"pkg/calc.py": LEAVES}, frozen=ARGUMENTS)
    assert result["outcome"] == "VERIFIED", result


IN_PLACE = """from pkg import calc


def test_the_list_is_filled_in_place():
    rows, first = [[2], [1]], []
    calc.fill(rows, first)
    assert rows == [[1], [2], ["new"]] and first == [1]


def test_the_same_objects_stay_inside():
    a, b = [2], [1]
    rows = [a, b]
    assert calc.fill(rows, []) is rows
    assert rows[0] is b and rows[1] is a


def test_a_loop_through_itself():
    given = [1]
    given.append(given)
    assert calc.size(given) == 2


def test_what_the_test_does_between_calls_arrives():
    given = {"n": 1}
    box = calc.Box(given)
    given["n"] = 5
    assert box.n() == 5
"""
FILLS = """def fill(rows, first):
    rows.sort()
    first.extend(rows[0])
    rows.append(["new"])
    return rows


def size(xs):
    return len(xs)


class Box:
    def __init__(self, d):
        self.d = d

    def n(self):
        return self.d["n"]
"""


@needs_confinement
def test_a_correct_change_that_works_in_place_is_verified(tmp_path):
    """Before, such a change was FAILED: its effect stayed in the child."""
    result, _ = judge(tmp_path, {"pkg/calc.py": FILLS}, frozen=IN_PLACE)
    assert result["outcome"] == "VERIFIED", result


@needs_confinement
def test_an_argument_changed_to_what_cannot_cross_is_uncovered(tmp_path):
    frozen = "from pkg import calc\n\n\ndef test_put():\n    given = {}\n    calc.put(given)\n    assert given == {}\n"
    result, _ = judge(tmp_path, {"pkg/calc.py": "def put(d):\n    d[1] = 2\n"}, frozen=frozen)
    assert result["outcome"] == "UNCOVERED", result


# -- unsupported execution and unavailable confinement --------------------------------------------------------------

@pytest.mark.parametrize("argv", [["python", "-c", "import pkg"], ["make", "test"], ["sh", "-c", "pytest"],
                                  ["python", "-m", "pytest", "-k", "sub", "tests"],
                                  ["python", "-m", "pytest", "--deselect", "tests/t.py::a", "tests"],
                                  ["python", "-m", "pytest", "/etc"], ["python", "-m", "pytest", "../x"]])
def test_a_command_the_evaluator_cannot_hold_is_uncovered_never_accepted(tmp_path, argv):
    result = oracle.judge_tests(argv, tmp_path, base="HEAD", allowed_paths=["pkg/*"], git=None, run=None,
                                timeout=10, work=tmp_path)
    assert result["outcome"] == "UNCOVERED" and result["basis"] == "exit code only"


def test_without_confinement_the_frozen_tests_are_not_held(tmp_path, monkeypatch):
    monkeypatch.setattr(isolation, "available", lambda: {"available": False, "abi": 0})
    result = oracle.judge_tests(CMD, tmp_path, base="HEAD", allowed_paths=["pkg/*"], git=None, run=None,
                                timeout=10, work=tmp_path)
    assert result["outcome"] == "NEEDS_REVIEW"


def test_holdable_commands_keep_their_targets():
    assert oracle.holdable(CMD) == (["-q"], ["tests/test_frozen.py"])
    assert oracle.holdable(["pytest", "-x", "tests/a.py::test_b[1]", "tests/dir/"]) == \
        (["-x"], ["tests/a.py::test_b[1]", "tests/dir/"])


def test_the_record_says_which_evaluation_could_accept_the_change():
    """Worker-authored tests are labelled as not independent (their verdict is the residual gap I.G10)."""
    worker_only = {"mode": "repository", "acceptance": {"run_changed_tests": True}}
    assert workers._acceptance_basis(worker_only, None, []) == \
        "worker-authored tests only; not an independent evaluation"
    frozen = {"mode": "repository", "acceptance": {"tests": [CMD]}}
    assert workers._acceptance_basis(frozen, {"outcome": "passed"}, [{"outcome": "VERIFIED"}]) == \
        "frozen tests held: VERIFIED; held-out cases: passed"
