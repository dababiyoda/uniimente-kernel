"""A second authority plane is found by what its code and files do, not by their names (directive ask S67.A1).

Before 2026-12-23 the check counted six file names: a second Gate in ``greg/fast_path.py``, or a copy of the authority
matrix under another name, passed it.
"""
import json
from pathlib import Path
import shutil
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "ci"))
import check_authority_singleton as check  # noqa: E402

LISTED = json.loads((ROOT / check.ACTS).read_text(encoding="utf-8"))["acts"]


def acts_of(tmp_path, source, module="greg/fast_path.py"):
    path = tmp_path / module
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)
    return {(function, act): n for (m, function, act), n in check.authority_acts(tmp_path).items() if m == module}


def test_this_repository_has_one_plane_and_no_unlisted_act():
    assert check.act_problems(ROOT, LISTED) == [] and check.content_problems(ROOT) == []
    assert check.main() == 0
    owner = {a["act"]: a["module"] for a in LISTED if a["role"] == "canonical"}
    assert owner["builds:ConsequenceGate"] == "greg/authority.py" and owner["records:witness"] == "policy/consequence_gate.py"


GATE = "from policy.consequence_gate import ConsequenceGate"


@pytest.mark.parametrize("source, expected", [
    (GATE + "\ndef f():\n    return ConsequenceGate()\n", ("f", "builds:ConsequenceGate")),
    (GATE + " as G\nclass A:\n    def f(self):\n        return G()\n", ("A.f", "builds:ConsequenceGate")),
    (GATE + "\nQuick = ConsequenceGate\n", ("<module>", "builds:ConsequenceGate")),
    (GATE + "\nclass Quick(ConsequenceGate):\n    pass\n", ("<module>", "builds:ConsequenceGate")),
    (GATE + "\nmake = ConsequenceGate.__call__\n", ("<module>", "builds:ConsequenceGate")),
    ("import policy.consequence_gate as g\ndef f():\n    return g.GrantIssuer()\n", ("f", "builds:GrantIssuer")),
    ("def f(m):\n    return getattr(m, 'WitnessSigner')()\n", ("f", "names:WitnessSigner")),
    ("class ConsequenceGate:\n    pass\n", ("ConsequenceGate", "defines:ConsequenceGate")),
    ("def f(ledger):\n    ledger.append('witness', {})\n", ("f", "records:witness")),
    ("def f(ledger):\n    ledger.append('receipt', payload={})\n", ("f", "records:receipt")),
    ("def f(ledger):\n    ledger.append(payload={}, record_type='grant_dispatch')\n", ("f", "records:grant_dispatch")),
    ("KIND = 'witness'\ndef f(ledger):\n    ledger.append(KIND, {})\n", ("f", "records:witness")),
    ("class A:\n    KIND = 'outcome'\n    def f(self):\n        self.ledger.append(self.KIND, {})\n", ("A.f", "records:outcome")),
    ("def f(ledger, kind):\n    ledger.append(kind, {})\n", ("f", "records:unread")),
    ("class A:\n    def authorize_payment(self):\n        return True\n", ("A.authorize_payment", "defines:grant")),
    ("async def _issue_permit():\n    return True\n", ("_issue_permit", "defines:grant")),
])
def test_each_way_of_becoming_a_second_plane_is_an_act(tmp_path, source, expected):
    found = acts_of(tmp_path, source)
    assert expected in found, found
    assert any(expected[1] in p and "0 listed" in p for p in check.act_problems(tmp_path, []))


def test_asking_the_canonical_plane_is_not_an_act(tmp_path):
    assert acts_of(tmp_path, GATE + "\nfrom greg.authority import AuthorityOffice\nimport numpy as np\n"
                   "def f(gate: ConsequenceGate, rows: list, office: AuthorityOffice = None) -> ConsequenceGate:\n"
                   "    x: ConsequenceGate = gate\n"
                   "    assert isinstance(gate, ConsequenceGate)\n"
                   "    rows.append('witness')\n"
                   "    np.append(rows, [1])\n"
                   "    gate.ledger.append('event', {'type': 'note'})\n"
                   "    return AuthorityOffice.scope_digest(x)\n") == {}
    for folder in ("tests", "docs"):
        assert acts_of(tmp_path, GATE + "\nConsequenceGate()\n", f"{folder}/example.py") == {}


def entry(**changes):
    return {"module": "greg/fast_path.py", "function": "f", "act": "builds:ConsequenceGate", "count": 1,
            "role": "canonical_part", "why": "a reason", **changes}


def test_a_register_that_does_not_hold_is_refused(tmp_path):
    acts_of(tmp_path, GATE + "\ndef f():\n    return ConsequenceGate()\n")
    assert check.act_problems(tmp_path, [entry()]) == []
    for bad, said in ((entry(count=2), "1 in the code, 2 listed"), (entry(why=" "), "needs a role"),
                      (entry(role="fine"), "needs a role"), (entry(role="exercise"), "on GREG's own path"),
                      (entry(role="separate_history"), "on GREG's own path")):
        assert any(said in p for p in check.act_problems(tmp_path, [bad])), said
    assert any("listed twice" in p for p in check.act_problems(tmp_path, [entry(), entry()]))
    assert any("0 in the code, 1 listed" in p for p in check.act_problems(tmp_path, [entry(), entry(function="gone")]))


def test_a_second_canonical_owner_is_refused_even_when_listed():
    second = [dict(a) for a in LISTED]
    [sandbox] = [a for a in second if a["module"] == "egregore/local_mission.py"]
    sandbox["role"] = "canonical"
    assert check.act_problems(ROOT, second) == ["builds:ConsequenceGate: more than one canonical owner: "
                                                "['egregore/local_mission.py', 'greg/authority.py']"]


def test_law_and_registries_are_known_by_content_under_any_name(tmp_path):
    for name in ("constitution/constitution.ucl", "authority/authority-matrix.yaml", "authority/legal-principals.yaml",
                 "identity/organ-registry.yaml", "identity/agent-registry.yaml"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)
    assert check.content_problems(tmp_path) == []
    (tmp_path / "greg").mkdir()
    shutil.copy(ROOT / "constitution/constitution.ucl", tmp_path / "greg/house-rules.ucl")
    shutil.copy(ROOT / "authority/authority-matrix.yaml", tmp_path / "greg/limits.yml")
    shutil.copy(ROOT / "identity/agent-registry.yaml", tmp_path / "greg/helpers.yaml")
    said = check.content_problems(tmp_path)
    assert len(said) == 3, said
    for path, what in (("greg/house-rules.ucl", "law outside"), ("greg/limits.yml", "Authority matrix"),
                       ("greg/helpers.yaml", "Agent registry")):
        assert any(p.startswith(path) and what in p for p in said), said


def test_the_command_ci_runs_fails_on_an_unlisted_act(monkeypatch, capsys):
    real = check.authority_acts
    planted = ("greg/fast_path.py", "f", "builds:ConsequenceGate")
    monkeypatch.setattr(check, "authority_acts", lambda root: real(root) + check.Counter({planted: 1}))
    assert check.main() == 1
    assert "FAIL greg/fast_path.py f builds:ConsequenceGate" in capsys.readouterr().out
