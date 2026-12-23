"""Labels say what is true, only alignment labels are touched, and the board keeps what people wrote."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("alignment", ROOT / "scripts/github_alignment_engine.py")
engine = importlib.util.module_from_spec(spec)
sys.modules["alignment"] = engine
spec.loader.exec_module(engine)
LOCKED = engine.founder_paths((ROOT / ".github/CODEOWNERS").read_text(encoding="utf-8"))


def pr(number=1, base="main", draft=False, ci="passing", **more):
    return engine.PR("uniimente-kernel", number, f"PR {number}", base, draft, "0" * 40, ci=ci, **more)


def run(name, conclusion, id_=1, status="completed"):
    return {"name": name, "conclusion": conclusion, "status": status, "id": id_}


def test_codeowners_locks_the_six_paths_the_founder_named():
    assert LOCKED == ("constitution/", "authority/", "policy/consequence_gate.py", ".github/", "AGENTS.md", "CLAUDE.md")


@pytest.mark.parametrize("path, locked", [
    ("constitution/constitution.ucl", True), ("policy/consequence_gate.py", True), ("AGENTS.md", True),
    (".github/workflows/x.yml", True), ("policy/other.py", False), ("docs/AGENTS.md", False), ("AGENTS.md.bak", False),
    ("greg/authority/x.py", False)])
def test_locked_paths_match_from_the_root_only(path, locked):
    assert engine.touches_protected_paths([path], LOCKED) is locked


@pytest.mark.parametrize("given, bucket", [
    (pr(), "green-ready"),
    (pr(gated=True), "founder-gate"),
    (pr(ci="failing"), "ci-fix-needed"),
    (pr(ci="waiting"), "ci-fix-needed"),
    (pr(ci="none"), "ci-fix-needed"),
    (pr(conflicts=["a.py"]), "ci-fix-needed"),
    (pr(draft=True), "stack-blocked"),
    (pr(base="feature"), "stack-blocked"),
    (pr(contains=[2]), "stack-blocked"),
    (pr(draft=True, ci="failing"), "ci-fix-needed"),
    (pr(base="feature", base_conflicts=["a.py"]), "stack-blocked"),
])
def test_bucket(given, bucket):
    assert engine.classify(given) == bucket


def test_green_ready_never_stands_beside_founder_gate():
    for draft in (False, True):
        one = pr(gated=True, draft=draft)
        one.bucket = engine.classify(one)
        assert "alignment:founder-gate" in one.wanted() and "alignment:green-ready" not in one.wanted()


def test_only_the_newest_run_of_a_check_counts_and_cancelled_is_not_a_failure():
    assert engine.ci_state([run("a", "failure", 1), run("a", "success", 2)]) == ("passing", [])
    assert engine.ci_state([run("a", "success", 1), run("a", "failure", 2)]) == ("failing", ["a"])
    assert engine.ci_state([run("a", "success"), run("b", "cancelled")]) == ("waiting", [])
    assert engine.ci_state([run("a", "success"), run("b", None, status="queued")]) == ("waiting", [])
    assert engine.ci_state([]) == ("none", [])


@pytest.fixture
def clone(tmp_path):
    """main, a line ahead of it, and PRs: 1 in the line, 2 on the line, 3 stacked on 2, 4 in conflict with main,
    5 moving a file."""
    repo = tmp_path / "work"
    repo.mkdir()

    def git(*args):
        return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                              capture_output=True, text=True, check=True).stdout.strip()

    def commit(branch, start, name, text):
        git("checkout", "-q", "-B", branch, start)
        (repo / name).parent.mkdir(exist_ok=True)
        (repo / name).write_text(text)
        git("add", "-A")
        git("commit", "-q", "-m", branch)
        return git("rev-parse", "HEAD")

    git("init", "-q", "-b", "main")
    (repo / "a.txt").write_text("a\n")
    git("add", "-A")
    git("commit", "-q", "-m", "first")
    first = git("rev-parse", "HEAD")
    commit("pr4", first, "a.txt", "theirs\n")
    commit("pr1", first, "greg/body.py", "body\n")
    commit("line", "pr1", "greg/mind.py", "mind\n")
    commit("pr2", "line", "greg/new.py", "new\n")
    commit("pr3", "pr2", "authority/x.py", "x\n")
    git("checkout", "-q", "-B", "pr5", "line")
    git("mv", "greg/mind.py", "greg/moved.py")
    git("commit", "-q", "-m", "pr5")
    commit("main", first, "a.txt", "ours\n")
    git("checkout", "-q", "--detach")
    bare = tmp_path / "bare.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(repo), str(bare)], check=True)
    return bare, {n: git("rev-parse", f"pr{n}") for n in (1, 2, 3, 4, 5)}


def test_git_facts_come_from_real_merges_and_real_history(clone):
    bare, heads = clone
    prs = [engine.PR("r", n, "", "line", True, sha) for n, sha in heads.items()]
    for one in prs:
        engine.read_git(bare, one, "refs/heads/line", "main", "refs/heads/line", LOCKED)
    engine.contained(bare, prs, ["refs/heads/main", "refs/heads/line"])
    one, two, three, four, five = prs
    assert one.in_line and not two.in_line
    assert four.conflicts == ["a.txt"] and two.conflicts == [] and two.line_conflicts == []
    assert three.contains == [2] and two.contains == []
    assert five.files == ["greg/mind.py", "greg/moved.py"]      # a locked file moved away still counts as touched
    assert three.gated and three.files == ["authority/x.py", "greg/new.py"] and three.added == three.files


def test_a_merge_git_cannot_test_stops_the_run(clone):
    with pytest.raises(engine.EngineError):
        engine.conflicts(clone[0], "refs/heads/main", "f" * 40)


def test_no_shared_history_is_a_conflict_not_a_stop(clone):
    tree = engine.git(clone[0], "rev-parse", "refs/heads/main^{tree}").strip()
    lone = subprocess.run(["git", "-C", str(clone[0]), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                           "commit-tree", tree, "-m", "lone"], capture_output=True, text=True, check=True).stdout.strip()
    assert engine.conflicts(clone[0], "refs/heads/main", lone) == ["(no shared history)"]


class Hub:
    owner = "o"

    def __init__(self, body="", refuse=False):
        self.calls, self.body, self.refuse = [], body, refuse

    def pages(self, path, key=None):
        return []

    def call(self, method, path, payload=None):
        if method == "GET":
            return {"body": self.body}
        if self.refuse:
            raise engine.EngineError(f"{method} {path}: 403 b'no'")
        self.calls.append((method, path, payload))
        return {}


def test_a_write_says_it_is_json_and_waits_a_second(monkeypatch):
    sent, slept = [], []

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b""
    monkeypatch.setattr(engine.time, "sleep", slept.append)
    monkeypatch.setattr(engine.urllib.request, "urlopen", lambda request, timeout: sent.append(request) or Answer())
    engine.GitHub("o", "t").call("POST", "r/labels", {"name": "x"})
    assert sent[0].get_header("Content-type") == "application/json" and sent[0].data == b'{"name": "x"}'
    assert slept == [1]


def test_labels_change_only_where_wrong_and_other_labels_stay():
    right, wrong = pr(1), pr(2, draft=True)
    right.labels, wrong.labels = ["bug", "alignment:green-ready"], ["bug", "alignment:green-ready"]
    for one in (right, wrong):
        one.bucket = engine.classify(one)
    hub = Hub()
    assert engine.write_labels(hub, "r", [right, wrong]) == "1 changed"
    created = [c for c in hub.calls if c[1] == "r/labels"]
    assert {c[2]["name"] for c in created} == {"alignment:" + name for name in engine.LABELS}
    assert all(len(c[2]["description"]) <= 100 for c in created)
    assert [c for c in hub.calls if c not in created] == [
        ("POST", "r/issues/2/labels", {"labels": ["alignment:stack-blocked"]}),
        ("DELETE", "r/issues/2/labels/alignment%3Agreen-ready", None)]


def test_a_token_without_access_is_reported_not_hidden():
    one = pr()
    one.bucket = "green-ready"
    assert "not written" in engine.write_labels(Hub(refuse=True), "r", [one])


def test_a_rate_limit_stops_the_run_instead_of_reading_as_no_access():
    class Limited(Hub):
        def call(self, method, path, payload=None):
            raise engine.EngineError(f"{method} {path}: 403 b'You have exceeded a secondary rate limit'")
    with pytest.raises(engine.EngineError):
        engine.write_labels(Limited(), "r", [pr()])


def test_the_board_keeps_everything_outside_its_markers():
    hub = Hub(f"rules\n{engine.START}\nold\n{engine.END}\nfooter")
    engine.write_board(hub, "r", 7, "new")
    assert hub.calls == [("PATCH", "r/issues/7", {"body": f"rules\n{engine.START}\nnew\n{engine.END}\nfooter"})]


@pytest.mark.parametrize("body", ["no markers", f"{engine.END}{engine.START}", f"{engine.START}{engine.START}{engine.END}"])
def test_a_board_without_one_clear_section_is_left_alone(body):
    hub = Hub(body)
    with pytest.raises(engine.EngineError):
        engine.write_board(hub, "r", 7, "new")
    assert hub.calls == []


def test_a_board_too_long_for_github_is_left_alone():
    hub = Hub(f"{engine.START}{engine.END}")
    with pytest.raises(engine.EngineError):
        engine.write_board(hub, "r", 7, "x" * 65000)
    assert hub.calls == []


def test_report_counts_every_pr_once_and_names_shared_new_files():
    prs = [pr(1, added=["n.py", "alone.py"]), pr(2, added=["n.py"], contains=[3]), pr(3, added=["n.py"]), pr(4, ci="failing", failing=["t"])]
    for one in prs:
        one.bucket = engine.classify(one)
    text = engine.report("o", {"uniimente-kernel": (prs, [9], {})}, {})
    assert "| uniimente-kernel | 5 | 2 | 0 | 1 | 1 | 0 |" in text
    assert "Not read in uniimente-kernel (pushed during the audit): #9" in text
    assert engine.same_new_file(prs) == [("uniimente-kernel", [1, 2], ["n.py"])]


def test_the_chain_to_main_is_empty_when_a_link_is_missing():
    link = lambda n, head, base: {"number": n, "head": {"ref": head}, "base": {"ref": base}}
    assert engine.chain([link(1, "line", "b"), link(2, "b", "main")], "line", "main") == [1, 2]
    assert engine.chain([link(1, "line", "b")], "line", "main") == []
    assert engine.chain([link(1, "line", "b"), link(2, "b", "line")], "line", "main") == []


def test_the_workflow_never_runs_a_pull_requests_own_code_and_names_a_real_command():
    text = (ROOT / ".github/workflows/pr-triage-and-alignment.yml").read_text(encoding="utf-8")
    flow = yaml.safe_load(text)
    assert set(flow[True]) == {"schedule", "workflow_dispatch"}          # YAML reads the key `on` as True
    assert flow["permissions"] == {"contents": "read", "issues": "write", "pull-requests": "write"}
    assert flow["jobs"]["triage"]["if"] == "github.ref == 'refs/heads/main'"
    assert "scripts/github_alignment_engine.py --apply-labels --board-issue 554" in text


def test_the_founder_script_changes_nothing_without_apply(tmp_path):
    log = tmp_path / "log"
    fake = tmp_path / "gh"
    fake.write_text(f'#!/bin/sh\necho "$@" >> {log}\ncase "$*" in *POST*|*PUT*) cat >> {log};; *owner.id*) echo 7;; '
                    '*environments*) exit 1;; esac\n')
    fake.chmod(0o755)

    def go(*args):
        log.write_text("")
        done = subprocess.run(["bash", str(ROOT / "scripts/setup_github_pro_controls.sh"), *args], capture_output=True,
                              text=True, env={"PATH": f"{tmp_path}:/usr/bin:/bin"})
        assert done.returncode == 0, done.stderr
        return done.stdout, log.read_text()

    said, called = go()
    assert "Nothing was changed" in said and not any(word in called for word in ("-X", "pin", "graphql"))
    said, called = go("--apply")
    sent = [json.loads(line) for line in called.splitlines() if line.startswith("{")]
    rules = {s["name"]: [r["type"] for r in s["rules"]] for s in sent if "rules" in s}
    assert rules == {"Protect main": ["deletion", "non_fast_forward", "pull_request"],
                     "Protect the integration line": ["deletion", "non_fast_forward"]}
    assert len([s for s in sent if s.get("reviewers") == [{"type": "User", "id": 7}]]) == 4
    assert called.count("graphql") == 1 and "Before your first edit" in called and "issue pin 554" in called
    assert "DELETE" not in called and called.count("-X POST") == 4 and called.count("-X PUT") == 4
