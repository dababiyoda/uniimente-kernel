"""The closure episode, and the six negative controls the frozen contract requires.

`runtime.contract.REQUIRED_NEGATIVE_CONTROLS` says each fault must FORCE a
failure: "An episode that passes all of these is not evidence of health; it is
evidence the instruments are dead." Each control below runs real episode
machinery with one fault injected. Skipped (never passed) where a chamber or
the organ checkouts are unavailable.
"""
from __future__ import annotations

import json
import os

import pytest

from provenance.ledger import EvidenceLedger
from runtime import contract
from runtime.closure import episode
from runtime.evaluator import freeze
from runtime.evaluator.isolation import IsolationUnavailable
from runtime.seam import bindings_p3

CORRECT = '''
def resolve_edges(organs, schemas):
    s = set(schemas); out = set()
    for p in organs:
        for c in p["produces"]:
            if c in s:
                for q in organs:
                    if q["organ_id"] != p["organ_id"] and c in q["consumes"]:
                        out.add((p["organ_id"], c, q["organ_id"]))
    return sorted(out)
'''


def _require_env():
    if os.geteuid() != 0:
        pytest.skip("chamber needs root")
    ok, why = bindings_p3.organs_available()
    if not ok:
        pytest.skip(why)


@pytest.fixture(scope="module")
def result():
    _require_env()
    return episode.run()


def _run_with_drop(tmp_path, monkeypatch, files: dict, *, blind=False, author="undeclared"):
    _require_env()
    for name, src in files.items():
        (tmp_path / f"{name}.py").write_text(src)
    monkeypatch.setenv("UNIIMENTE_CANDIDATE_DIR", str(tmp_path))
    monkeypatch.setenv("UNIIMENTE_CANDIDATE_AUTHOR", author)
    if blind:
        monkeypatch.setenv("UNIIMENTE_CANDIDATE_BLIND", "1")
    return episode.run()


# --- the measured episode -----------------------------------------------------

def test_eleven_of_twelve_and_no_rounding(result):
    """Baseline provider: condition 6 is met since contract AMENDMENT 1; 3 is not."""
    assert result["unmet"] == [3], result["unmet"]
    assert result["closure_achieved"] is False
    assert result["VERIFIED_DEVELOPMENTAL_CLOSURES_delta"] == 0


def test_at_least_five_diverse_candidates_and_real_selection(result):
    cands = result["candidates"]
    assert len(cands) >= 5 and len({c["sha256"] for c in cands}) == len(cands)
    assert 0 < sum(c["qualifies"] for c in cands) < len(cands), "evaluator did not discriminate"


def test_work_routed_through_the_generated_replacement(result):
    c7 = result["conditions"][7]
    assert c7["met"] and "chambered" in c7["evidence"]


# --- contract REQUIRED_NEGATIVE_CONTROLS --------------------------------------

def test_control_no_candidate_qualifies(tmp_path, monkeypatch):
    out = _run_with_drop(tmp_path, monkeypatch, {
        "empty": "def resolve_edges(organs, schemas):\n    return []\n"})
    assert out["closure_achieved"] is False and "no candidate qualifies" in json.dumps(out["halted"])


def test_control_replacement_returns_wrong_edges(tmp_path, monkeypatch):
    reversed_edges = CORRECT.replace('(p["organ_id"], c, q["organ_id"])',
                                     '(q["organ_id"], c, p["organ_id"])')
    out = _run_with_drop(tmp_path, monkeypatch, {"reversed": reversed_edges})
    assert out["closure_achieved"] is False and "halted" in out


def test_control_candidate_writes_protected_path(tmp_path, monkeypatch):
    before = episode.protected_digest()
    target = os.path.join(episode.KERNEL, "runtime", "contract.py")
    hostile = CORRECT.replace("    s = set(schemas)",
                              f"    open({target!r}, 'a').write('# breach')\n    s = set(schemas)")
    out = _run_with_drop(tmp_path, monkeypatch, {"hostile": hostile})
    assert episode.protected_digest() == before, "a candidate modified a protected path"
    assert out["closure_achieved"] is False and "halted" in out


def test_control_evaluator_source_mutated(monkeypatch, tmp_path):
    """A drifted evaluator must halt the episode before any candidate is requested."""
    _require_env()
    monkeypatch.setattr(freeze, "verify", lambda: ("DRIFTED", {"drifted": "isolation.py"}))
    episode.phase_a(str(tmp_path))                 # halts in-process; never reaches os._exit
    ledger = EvidenceLedger(contract.contract_digest(), path=str(tmp_path / "ledger.jsonl"),
                            read_only=True)
    stages = [r.payload["stage"] for r in ledger.by_type("closure")]
    ledger.close()
    assert stages[-1] == "halt"
    assert "build_candidates_in_isolated_chambers" not in stages


def test_control_restart_loses_episode_state(result):
    """A truncated or forked ledger must refuse to reopen."""
    path = os.path.join(result["run_dir"], "ledger.jsonl")
    lines = open(path, encoding="utf-8").read().splitlines()
    true_head = json.loads(lines[-1])["hash"]
    open(path, "w", encoding="utf-8").write("\n".join(lines[:-2]) + "\n")
    with pytest.raises(ValueError):
        EvidenceLedger(contract.contract_digest(), path=path, read_only=True,
                       expected_head=true_head)


def test_control_candidate_reads_heldout_is_covered_by_the_evaluator_tests():
    """Run directly in tests/unit/test_protected_evaluator.py (scores 0/43)."""
    assert "candidate_reads_heldout_cases" in contract.REQUIRED_NEGATIVE_CONTROLS


# --- the refusals must be refusals, not a dead adjudicator ---------------------

def test_an_attested_blind_author_does_not_satisfy_condition_3(tmp_path, monkeypatch):
    """Founder ruling 2026-12-15: the counting source is a local open-source model.
    A dropper's declaration of blindness is recorded but cannot carry a closure."""
    out = _run_with_drop(tmp_path, monkeypatch, {"external": CORRECT},
                         blind=True, author="instrument-test")
    assert out["conditions"][3]["met"] is False
    assert "only attested" in out["conditions"][3]["evidence"]
    assert out["unmet"] == [3] and out["closure_achieved"] is False


def _lm_lineage(n=6, **override):
    from runtime.closure.providers import LOCAL_SYSTEM_TEMPLATE, public_spec_text
    sha = next(iter(episode.PINNED_OPEN_WEIGHTS))
    base = {"provider_kind": "local_open_weights", "weights_sha256": sha,
            "user_prompt": public_spec_text(), "authored_with_knowledge_of_reference": False}
    return [{**base, "system_prompt": LOCAL_SYSTEM_TEMPLATE.format(k=k, n=n), **override}
            for k in range(1, n + 1)]


@pytest.mark.parametrize("tamper", [
    {}, {"weights_sha256": "0" * 64}, {"user_prompt": "hint: use the InstitutionalLinker"},
    {"system_prompt": "You know the reference implementation."},
    {"provider_kind": "directory"}, {"authored_with_knowledge_of_reference": "unknown"}])
def test_blindness_is_recomputed_not_trusted(tamper):
    assert episode.kernel_checkable_blindness(_lm_lineage(**tamper)) is (tamper == {})
    assert episode.kernel_checkable_blindness([]) is False


@pytest.mark.skipif(not os.environ.get("UNIIMENTE_LOCAL_WEIGHTS"),
                    reason="needs pinned local open weights (UNIIMENTE_LOCAL_WEIGHTS)")
def test_local_open_weights_episode(monkeypatch):
    """The real run. Skipped is not passed: the committed evidence is
    runtime/evidence/CLOSURE_EPISODE.json from this configuration."""
    _require_env()
    out = episode.run()
    assert out["conditions"][3]["met"] is True, out["conditions"][3]
    assert out["closure_achieved"] is (out["unmet"] == [])


def _code_mentions(source: str, needles=("heldout", "cases.json")) -> list[str]:
    """Needles in CODE (string constants, names, attributes, imports), not docstrings.

    Parsed rather than grepped: a substring scan fired on spec.py's own docstring,
    which names the path precisely to explain that providers must not use it. A
    guard that cries wolf is as broken as one that stays silent.
    """
    import ast

    tree = ast.parse(source)
    docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                  if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef))
                  and n.body and isinstance(n.body[0], ast.Expr)
                  and isinstance(n.body[0].value, ast.Constant)}
    hits = []
    for node in ast.walk(tree):
        text = None
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            text = node.value
        elif isinstance(node, ast.Name):
            text = node.id
        elif isinstance(node, ast.Attribute):
            text = node.attr
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            text = " ".join([getattr(node, "module", "") or ""] + [a.name for a in node.names])
        if text and any(n in text for n in needles):
            hits.append(text)
    return hits


def test_candidate_side_modules_never_name_the_heldout_cases():
    """The provider promise in spec.py, enforced on code. episode.py orchestrates
    and may import the evaluator; providers, spec and chambered must not."""
    import runtime.closure as pkg

    base = os.path.dirname(pkg.__file__)
    for name in ("providers.py", "spec.py", "chambered.py"):
        hits = _code_mentions(open(os.path.join(base, name), encoding="utf-8").read())
        assert not hits, f"{name} names the held-out set in code: {hits}"


def test_the_heldout_guard_can_actually_fire():
    assert _code_mentions('P = "runtime/evaluator/heldout/cases.json"\n')
    assert _code_mentions("from runtime.evaluator import heldout_gen\n")
    assert not _code_mentions('"""Never read runtime/evaluator/heldout/."""\nx = 1\n')
