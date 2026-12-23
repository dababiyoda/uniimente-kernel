"""Labels say what is true, only alignment labels are touched, and the board keeps what people wrote."""
import http.client
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
import urllib.parse

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("alignment", ROOT / "scripts/github_alignment_engine.py")
engine = importlib.util.module_from_spec(spec)
sys.modules["alignment"] = engine
spec.loader.exec_module(engine)
LOCKED = engine.founder_paths((ROOT / ".github/CODEOWNERS").read_text(encoding="utf-8"))
KERNEL = "uniimente-kernel"
LINE = engine.LINES[KERNEL]


@pytest.fixture(autouse=True)
def slept(monkeypatch):
    """No test waits. What it would have waited is here."""
    seconds = []
    monkeypatch.setattr(engine.time, "sleep", seconds.append)
    return seconds


def pr(number=1, base="main", draft=False, ci="passing", **more):
    return engine.PR("uniimente-kernel", number, f"PR {number}", base, draft, "0" * 40, ci=ci, **more)


def run(name, conclusion, id_=1, status="completed"):
    return {"name": name, "conclusion": conclusion, "status": status, "id": id_}


def test_codeowners_locks_the_six_paths_the_founder_named_and_the_three_that_enforce_them():
    """The founder named the first six on 2026-12-23. The last three were added in review: whoever changes this engine,
    the setup script or the SOP changes what the other six locks mean."""
    named = ("constitution/", "authority/", "policy/consequence_gate.py", ".github/", "AGENTS.md", "CLAUDE.md")
    added = ("scripts/github_alignment_engine.py", "scripts/setup_github_pro_controls.sh",
             "docs/collaboration/GITHUB_DEV_TEAM_SOP.md")
    assert LOCKED == named + added


@pytest.mark.parametrize("path, locked", [
    ("constitution/constitution.ucl", True), ("policy/consequence_gate.py", True), ("AGENTS.md", True),
    (".github/workflows/x.yml", True), ("policy/other.py", False), ("docs/AGENTS.md", False), ("AGENTS.md.bak", False),
    ("greg/authority/x.py", False), ("Constitution/c.ucl", True), ("agents.md", True),
    ("constitution", True), ("AUTHORITY", True), ("constitutional", False)])
def test_locked_paths_match_from_the_root_only(path, locked):
    assert engine.touches_protected_paths([path], LOCKED) is locked


def test_a_path_without_an_owner_is_not_locked():
    assert engine.founder_paths("# /note/ @x\n/law/ @x  # why\n\n/free/\n") == ("law/",)


@pytest.mark.parametrize("given, bucket", [
    (pr(), "green-ready"),
    (pr(gated=True), "founder-gate"),
    (pr(ci="failing"), "ci-fix-needed"),
    (pr(ci="waiting"), ""),                                             # nothing to repair yet, and nothing to merge
    (pr(ci="none"), ""),
    (pr(ci="waiting", gated=True), ""),
    (pr(conflicts=["a.py"]), "ci-fix-needed"),
    (pr(conflicts=["a.py"], ci="waiting"), "ci-fix-needed"),
    (pr(draft=True), "stack-blocked"),
    (pr(base="feature"), "stack-blocked"),
    (pr(contains=[2]), "stack-blocked"),
    (pr(draft=True, ci="failing"), "ci-fix-needed"),
    (pr(draft=True, ci="waiting"), "stack-blocked"),
    (pr(base="feature", base_conflicts=["a.py"]), "ci-fix-needed"),
    (pr(base="feature", conflicts=["a.py"]), "stack-blocked"),          # main lacks GREG's code: no reason by itself
    (pr(base=LINE), "green-ready"),
    (pr(base=LINE, conflicts=["a.py"]), "green-ready"),
    (pr(base=LINE, base_conflicts=["a.py"]), "ci-fix-needed"),
    (pr(base=LINE, gated=True), "founder-gate"),
])
def test_bucket(given, bucket):
    assert engine.classify(given, LINE) == bucket


def test_a_repository_without_a_line_takes_only_its_own_main_as_a_base():
    assert engine.classify(pr(base=LINE)) == "stack-blocked"


def test_green_ready_never_stands_beside_founder_gate():
    for more in ({}, {"draft": True}, {"ci": "waiting"}):
        one = pr(gated=True, **more)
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
    engine.contained(bare, prs, {pr.number for pr in prs}, ["refs/heads/main", "refs/heads/line"])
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
        ("DELETE", "r/issues/2/labels/alignment%3Agreen-ready", None),
        ("POST", "r/issues/2/labels", {"labels": ["alignment:stack-blocked"]})]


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
    text = engine.report("o", {"uniimente-kernel": (prs, [pr(9, unread="pushed meanwhile")], {})}, {})
    assert "| uniimente-kernel | 5 | 2 | 0 | 1 | 1 | 0 |" in text
    assert "Not read in uniimente-kernel, `pushed meanwhile`: #9" in text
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
    assert flow["permissions"] == {"contents": "read", "issues": "write", "pull-requests": "write", "actions": "read",
                                   "checks": "read"}
    job = flow["jobs"]["triage"]
    assert job["if"] == "github.ref == 'refs/heads/main'"
    assert job["timeout-minutes"] == 15 and flow["concurrency"]["cancel-in-progress"] is False     # never cut off half way
    assert "scripts/github_alignment_engine.py --apply-labels --board-issue 554" in text


def test_the_workflow_keeps_the_other_repositories_token_in_an_environment_and_apart_from_its_own():
    text = (ROOT / ".github/workflows/pr-triage-and-alignment.yml").read_text(encoding="utf-8")
    job = yaml.safe_load(text)["jobs"]["triage"]
    assert job["environment"]["name"] == "alignment-labels"
    assert job["steps"][-1]["env"] == {"GITHUB_TOKEN": "${{ github.token }}",
                                       "ORG_ALIGNMENT_TOKEN": "${{ secrets.ORG_ALIGNMENT_TOKEN }}"}
    assert "refreshes the queue" not in text


# A small GitHub: real git history behind it, every request kept, and trouble where a test asks for it.

def history(path, commits):
    """A bare repository from (branch, the branch it starts from or None, {file: text, or None to delete it}).
    Two branches to start from make a merge: the files of the first, and those named. Each commit is a second newer."""
    marks, out = {}, []
    for number, (branch, start, files) in enumerate(commits, 1):
        out += [f"commit refs/heads/{branch}", f"mark :{number}", f"committer t <t@example.invalid> {number} +0000", "data 0"]
        parents = [start] if isinstance(start, str) else start or []
        out += [f"{word} :{marks[parent]}" for word, parent in zip(("from", "merge"), parents)]
        for name, text in files.items():
            out += [f"D {name}"] if text is None else [f"M 100644 inline {name}", f"data {len(text.encode())}", text]
        out.append("")
        marks[branch] = number
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "fast-import", "--quiet", "--force"], input="\n".join(out).encode(), check=True)
    rows = subprocess.run(["git", "-C", str(path), "for-each-ref", "--format=%(refname:short) %(objectname)"],
                          capture_output=True, text=True, check=True).stdout.splitlines()
    return dict(row.split() for row in rows)


class Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def refusal(code, text="", **headers):
    return urllib.error.HTTPError("https://api.github.com", code, text, headers, io.BytesIO(text.encode()))


CI = {KERNEL: "canonical-ci.yml"}


class GitHubDouble:
    def __init__(self, folder):
        self.folder, self.repos, self.got, self.before = folder, {}, [], []
        self.board = f"rules\n{engine.START}\nold\n{engine.END}\nfooter"
        self.lag = set()            # runs that GitHub's list does not show yet

    def add(self, repo, commits):
        heads = history(self.folder / repo, commits)
        self.repos[repo] = {"heads": heads, "prs": {}, "checks": {}, "runs": [], "labels": set()}
        return heads

    def pr(self, repo, number, branch, base="main", draft=False, title=None, labels=(), ci="success", sha=None, fork=False):
        its = self.repos[repo]
        sha = sha or its["heads"][branch]
        name = f"{'someone' if fork else 'o'}/{repo}"
        its["prs"][number] = {"number": number, "title": title or f"PR {number}", "state": "open", "draft": draft,
                              "labels": [{"name": n} for n in labels],
                              "head": {"ref": branch, "sha": sha, "repo": {"full_name": name}},
                              "base": {"ref": base, "sha": its["heads"].get(base, "e" * 40), "repo": {"full_name": f"o/{repo}"}}}
        if sha in its["heads"].values():
            subprocess.run(["git", "-C", str(self.folder / repo), "update-ref", f"refs/pull/{number}/head", sha], check=True)
        if ci:
            self.run(repo, sha, CI.get(repo, "ci.yml"), ci, owner="someone" if fork else "o")

    def run(self, repo, sha, file, conclusion="success", jobs=("tests",), event="pull_request", owner="o"):
        """One workflow run and its checks. A run that has not begun has none."""
        its = self.repos[repo]
        number = 1000 + len(its["runs"]) + len(self.repos) * 10000
        status = "completed" if conclusion else "queued"
        its["runs"].append({"id": number, "path": f".github/workflows/{file}", "event": event, "head_sha": sha,
                            "head_repository": {"full_name": f"{owner}/{repo}"},
                            "status": status, "conclusion": conclusion})
        for job in jobs:
            have = its["checks"].setdefault(sha, [])
            have.append({"id": number * 100 + len(have), "name": job, "status": status, "conclusion": conclusion,
                         "details_url": f"https://github.com/o/{repo}/actions/runs/{number}/job/1"})
        return number

    def open(self, request, timeout):
        url = urllib.parse.urlsplit(request.full_url)
        path, query = url.path.removeprefix("/repos/o/"), dict(urllib.parse.parse_qsl(url.query))
        body = json.loads(request.data) if request.data else None
        self.got.append((request.get_method(), path, body, request.get_header("Authorization")))
        for step in list(self.before):
            answer = step(request.get_method(), path, query)
            if isinstance(answer, Exception):
                raise answer
            if answer is not None:
                return answer
        return Answer(json.dumps(self.answer(request.get_method(), path, query, body)).encode())

    def answer(self, method, path, query, body):
        repo, _, rest = path.partition("/")
        its = self.repos.get(repo)
        page = lambda rows: rows[(int(query["page"]) - 1) * int(query["per_page"]):][:int(query["per_page"])]
        if path == f"{KERNEL}/issues/554":
            if method == "PATCH":
                self.board = body["body"]
            return {"body": self.board}
        if its is None:
            raise refusal(404, "Not Found")
        if method == "GET" and not rest:
            return {"default_branch": "main"}
        if method == "GET" and rest == "pulls":
            return page([p for _, p in sorted(its["prs"].items(), reverse=True) if p["state"] == "open"])
        if method == "GET" and (found := re.fullmatch(r"pulls/(\d+)", rest)):
            if int(found[1]) not in its["prs"]:
                raise refusal(404, "Not Found")
            return its["prs"][int(found[1])]
        if method == "GET" and (found := re.fullmatch(r"commits/(\w+)/check-runs", rest)):
            return {"check_runs": page(its["checks"].get(found[1], []))}
        if method == "GET" and rest == "actions/runs":
            return {"workflow_runs": page([r for r in its["runs"] if r["head_sha"] == query["head_sha"] and r["id"] not in self.lag])}
        if method == "GET" and (found := re.fullmatch(r"actions/runs/(\d+)", rest)):
            return next(r for r in its["runs"] if r["id"] == int(found[1]))
        if rest == "labels":
            if method == "POST":
                its["labels"].add(body["name"])
            return page([{"name": n} for n in sorted(its["labels"])]) if method == "GET" else {}
        found = re.fullmatch(r"issues/(\d+)/labels(?:/(.+))?", rest)
        labels = its["prs"][int(found[1])]["labels"]
        if method == "POST":
            labels += [{"name": n} for n in body["labels"] if {"name": n} not in labels]
        elif {"name": urllib.parse.unquote(found[2])} in labels:
            labels.remove({"name": urllib.parse.unquote(found[2])})
        else:
            raise refusal(404, "Label does not exist")
        return []

    def labels(self, repo):
        return {n: sorted(row["name"].removeprefix("alignment:") for row in p["labels"]) for n, p in self.repos[repo]["prs"].items()}

    def wrote(self):
        return [row for row in self.got if row[0] != "GET"]


@pytest.fixture
def github(tmp_path, monkeypatch):
    site = GitHubDouble(tmp_path)
    real = engine.fetch
    monkeypatch.setattr(engine, "fetch", lambda url, clone: real(str(tmp_path / url.split("/")[-1]), clone))
    monkeypatch.setattr(engine.urllib.request, "urlopen", site.open)
    monkeypatch.setenv("GITHUB_TOKEN", "home")
    monkeypatch.delenv("ORG_ALIGNMENT_TOKEN", raising=False)
    return site


def go(*flags, repos=KERNEL):
    return engine.main(["--owner", "o", "--repos", repos, *flags])


WRITE = ("--apply-labels", "--board-issue", "554")
BASE = [("main", None, {"a.txt": "a\n", "authority/old.py": "old\n" * 9})]


def test_the_whole_run_over_two_pages_and_two_repositories(github, tmp_path, capsys):
    site = github
    site.add(KERNEL, [
        *BASE, *[(f"p{n}", "main", {f"plain/{n}.py": f"{n}\\n"}) for n in range(1, 121)],
        ("clash", "main", {"a.txt": "theirs\n"}), ("lock", "main", {"authority/é.py": "x\n"}),
        ("lone", None, {"b.txt": "b\n"}), (LINE, "main", {"greg/mind.py": "mind\n"}), ("onto", LINE, {"greg/new.py": "new\n"}),
        ("over", "onto", {"greg/more.py": "more\n"}), ("main", "main", {"a.txt": "ours\n", "greg/new.py": "another\n"})])
    for n in range(1, 121):
        site.pr(KERNEL, n, f"p{n}", labels=["bug"] if n == 5 else [])
    site.pr(KERNEL, 201, "clash", labels=["alignment:green-ready", "alignment:mine"])
    site.pr(KERNEL, 202, "lock")
    site.pr(KERNEL, 203, "lone", labels=["alignment:green-ready", "alignment:founder-gate"])
    site.pr(KERNEL, 204, LINE, draft=True)
    site.pr(KERNEL, 205, "onto", base=LINE)                # also conflicts with main, which is no reason here
    site.pr(KERNEL, 206, "over", base="onto")
    site.pr(KERNEL, 207, "p7", ci=None, title="same head as 7")
    site.add("DALEOBANKS", [*BASE, ("x", "main", {"x.py": "1\n"}), ("y", "main", {"y.py": "1\n"})])
    site.pr("DALEOBANKS", 1, "x", title="Fix </td> @someone | [a](http://x) `code` " + engine.END)
    site.pr("DALEOBANKS", 2, "y", ci="failure")

    assert go(repos=f"{KERNEL},DALEOBANKS") == 0
    assert site.wrote() == []                                               # nothing is written without the flags
    said = capsys.readouterr().out
    assert "| uniimente-kernel | 127 | 122 | 1 | 1 | 2 | 1 | 0 | 0 | 0 |" in said
    assert "| DALEOBANKS | 2 | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |" in said

    out = tmp_path / "report.md"
    assert go(*WRITE, "--report-md", str(out), repos=f"{KERNEL},DALEOBANKS") == 0
    labels = site.labels(KERNEL)
    assert {n: labels[n] for n in labels if labels[n] != ["green-ready"]} == {
        5: ["bug", "green-ready"], 201: ["ci-fix-needed", "mine"], 202: ["founder-gate"], 203: ["founder-gate"],
        204: ["stack-blocked"], 206: ["stack-blocked"]}
    assert labels[205] == ["green-ready"] and len(labels) == 127
    assert site.labels("DALEOBANKS") == {1: ["green-ready"], 2: ["ci-fix-needed"]}
    board = site.board
    assert board.startswith(f"rules\n{engine.START}\n") and board.endswith(f"\n{engine.END}\nfooter")
    assert board.count(engine.START) == board.count(engine.END) == 1 and len(board) < 65000
    assert out.read_text(encoding="utf-8").strip() in board
    assert "Not read in uniimente-kernel, `it shares no history with its base`: #203" in board
    sha = site.repos[KERNEL]["heads"]["onto"]
    assert f"[#205](https://github.com/o/uniimente-kernel/pull/205) at `{sha[:7]}` `PR 205`" in board
    assert "[#201](https://github.com/o/uniimente-kernel/pull/201): conflicts with `main` in 1 file" in board

    site.got.clear()
    assert go(*WRITE, repos=f"{KERNEL},DALEOBANKS") == 0
    assert [row[:2] for row in site.wrote()] == [("PATCH", f"{KERNEL}/issues/554")]     # a second run has nothing to correct
    assert "Labels in uniimente-kernel: 0 changed." in site.board


@pytest.mark.parametrize("name", ["authority/é.py", 'authority/"q".py', "authority/tab\tname.py", "authority/back\\slash.py"])
def test_a_locked_file_with_an_unusual_name_is_still_locked(tmp_path, name):
    folder = tmp_path / "r"
    heads = history(folder, [*BASE, ("adds", "main", {name: "x\n"}),
                             ("moves", "adds", {name: None, "elsewhere.py": "x\n"})])
    for branch, base in (("adds", "main"), ("moves", "adds")):
        one = engine.PR(KERNEL, 1, "", base, False, heads[branch])
        engine.read_git(folder, one, "", "main", None, LOCKED)
        assert one.gated and name in one.files, branch


LAW = "constitution/c.ucl"


def listed(github):
    """The board's list for the integrator, and what it says was left out of it (None: it says nothing)."""
    part = re.search(r"### uniimente-kernel: green, no locked path.*?(?=\n### )", github.board, re.S)[0]
    out = re.search(r"Left out[^:]*: (.*)", part)
    return re.findall(r"^- \[#(\d+)\]", part, re.M), out and out[1]


def test_the_line_list_leaves_out_a_merge_that_brings_a_locked_change_from_the_branch_below(github):
    """Pull request 1 changes one plain file. It stands on a branch that changes the constitution."""
    github.add(KERNEL, [("main", None, {"a.txt": "a\n", LAW: "one\n"}), (LINE, "main", {"greg.py": "1\n"}),
                        ("law", LINE, {LAW: "two\n"}), ("onto-law", "law", {"b.py": "1\n"}),
                        ("plain", LINE, {"c.py": "1\n"}), ("onto-plain", "plain", {"d.py": "1\n"}),
                        ("moves", LINE, {LAW: None, "elsewhere.ucl": "one\n"}), ("onto-moves", "moves", {"e.py": "1\n"}),
                        ("odd", LINE, {'authority/é"q.py': "1\n"}), ("onto-odd", "odd", {"f.py": "1\n"})])
    github.pr(KERNEL, 1, "onto-law", base="law")
    github.pr(KERNEL, 2, "onto-plain", base="plain")
    github.pr(KERNEL, 3, "onto-moves", base="moves")
    github.pr(KERNEL, 4, "law", base=LINE)
    github.pr(KERNEL, 5, "onto-odd", base="odd")
    assert go(*WRITE) == 0
    assert listed(github) == (["2"], "#5, #4, #3, #1")
    assert "no locked path, merges cleanly into the line (1)" in github.board
    # The label speaks of the merge into the pull request's own base, and that one changes no locked path.
    assert github.labels(KERNEL) == {4: ["founder-gate"], **{n: ["stack-blocked"] for n in (1, 2, 3, 5)}}


def test_a_merge_that_git_refuses_without_naming_a_file_is_a_conflict(github):
    """main split a folder in two, and the pull request adds a file to the old one. git cannot say where it belongs."""
    text = {n: "".join(f"{n}{row}\n" for row in range(30)) for n in range(4)}
    github.add(KERNEL, [("start", None, {f"d/f{n}": text[n] for n in text}), ("x", "start", {"d/new": "1\n"}),
                        ("main", "start", {**{f"d/f{n}": None for n in text}, **{f"{'e' if n < 2 else 'f'}/f{n}": text[n] for n in text}})])
    github.pr(KERNEL, 1, "x")
    assert go(*WRITE) == 0
    assert github.labels(KERNEL)[1] == ["ci-fix-needed"] and "conflicts with `main`" in github.board and "`main` in" not in github.board


def test_a_conflict_counts_with_the_branch_that_the_merge_goes_into_and_no_other(github):
    """The line changed a.txt and main changed b.txt. The label asks about the pull request's own base, the list about
    the line."""
    github.add(KERNEL, [("old", None, {"a.txt": "a\n", "b.txt": "b\n"}), (LINE, "old", {"a.txt": "line\n"}), ("main", "old", {"b.txt": "main\n"}),
                        ("a", "old", {"a.txt": "mine\n"}), ("b", LINE, {"b.txt": "mine\n"})])
    github.pr(KERNEL, 1, "a", base=LINE)
    github.pr(KERNEL, 2, "b", base=LINE)
    github.pr(KERNEL, 3, "a", base="main")
    assert go(*WRITE) == 0
    assert github.labels(KERNEL) == {1: ["ci-fix-needed"], 2: ["green-ready"], 3: ["green-ready"]}
    assert listed(github) == (["2"], None)
    assert "pull/1): conflicts with its own base in 1 file\n" in github.board


def test_a_pull_request_that_has_not_passed_is_neither_on_the_line_list_nor_said_to_be_left_out(github):
    small_kernel(github, (LINE, "main", {"greg.py": "1\n"}), ("z", "main", {"z.py": "1\n"}), ("law", "main", {LAW: "1\n"}))
    github.run(KERNEL, github.repos[KERNEL]["heads"]["y"], "canonical-ci.yml", "failure")
    github.pr(KERNEL, 3, "z", ci=None)
    github.pr(KERNEL, 4, "law", ci="failure")
    assert go(*WRITE) == 0
    assert listed(github) == (["1"], None)


def test_nothing_is_said_to_be_left_out_when_nothing_was(github):
    small_kernel(github, (LINE, "main", {"greg.py": "1\n"}))
    assert go(*WRITE) == 0
    assert listed(github) == (["2", "1"], None)


@pytest.mark.parametrize("base", ["main", LINE])
@pytest.mark.parametrize("newest", ["law", "part"])
def test_a_merge_that_would_put_an_old_locked_text_back_waits_for_the_founder(github, newest, base):
    """Base and branch each merged an older commit of the other, and the branch kept the old text. Git then has two
    merge bases. It shows a pull request against one of them, the newest, and only one of the two shows the old text
    as a change. The merge itself has no conflict and brings the old text back, whichever is newest."""
    old, two = ("old", None, {"a.txt": "a\n", LAW: "old\n"}), [("law", "old", {LAW: "new\n"}), ("part", "old", {"x.py": "1\n"})]
    github.add(KERNEL, [old, *(two if newest == "part" else two[::-1]), (base, ("law", "part"), {"x.py": "1\n"}),
                        ("x", ("part", "law"), {"y.py": "1\n"}), *([("main", "old", {})] if base != "main" else [])])
    github.pr(KERNEL, 1, "x", base=base, labels=["alignment:green-ready"])
    folder, heads = github.folder / KERNEL, github.repos[KERNEL]["heads"]
    bases = engine.git(folder, "merge-base", "--all", heads[base], heads["x"]).split()
    assert sorted(bases) == sorted([heads["law"], heads["part"]])
    seen = engine.git(folder, "diff", "--name-only", f"{heads[base]}...{heads['x']}").split()
    assert (LAW in seen) == (newest == "law")                              # what the pull request itself shows
    assert engine.conflicts(folder, heads[base], heads["x"]) == []
    assert go(*WRITE) == 0
    assert github.labels(KERNEL) == {1: ["founder-gate"]}
    if base == LINE:
        assert listed(github) == ([], "#1")


def test_a_locked_change_that_the_base_has_already_still_waits_for_the_founder(github):
    """The merge would change nothing locked, but the pull request says it does: the founder reads it."""
    github.add(KERNEL, [("main", None, {LAW: "one\n"}), ("x", "main", {LAW: "two\n", "x.py": "1\n"}), ("main", "main", {LAW: "two\n"}),
                        (LINE, "main", {"greg.py": "1\n"})])
    github.pr(KERNEL, 1, "x")
    assert go(*WRITE) == 0
    assert github.labels(KERNEL) == {1: ["founder-gate"]} and listed(github) == ([], "#1")


def test_a_locked_path_shows_beside_a_conflict_elsewhere(github):
    """Two merge bases again, and a conflict in a plain file: the merge would still put the old locked text back."""
    github.add(KERNEL, [("old", None, {"a.txt": "a\n", LAW: "old\n"}), ("law", "old", {LAW: "new\n"}), ("part", "old", {"x.py": "1\n"}),
                        ("main", ("law", "part"), {"x.py": "1\n", "a.txt": "ours\n"}), ("x", ("part", "law"), {"a.txt": "theirs\n"})])
    github.pr(KERNEL, 1, "x")
    assert go(*WRITE) == 0
    assert github.labels(KERNEL) == {1: ["ci-fix-needed", "founder-gate"]}


def test_a_conflict_in_a_file_with_an_unusual_name_is_named_as_it_is(tmp_path):
    folder = tmp_path / "r"
    heads = history(folder, [("main", None, {"é a.txt": "a\n"}), ("x", "main", {"é a.txt": "b\n"}), ("main", "main", {"é a.txt": "c\n"})])
    assert engine.conflicts(folder, "refs/heads/main", heads["x"]) == ["é a.txt"]


# What the checks and the runs of a commit add up to. Each row: the runs, newest last.
RUNS = [
    ("canonical passed", KERNEL, [("canonical-ci.yml", "success")], "passing"),
    ("canonical still waits for a runner, so it has no check yet", KERNEL,
     [("tests.yml", "success"), ("canonical-ci.yml", None, ())], "waiting"),
    ("canonical was cancelled before it began", KERNEL, [("tests.yml", "success"), ("canonical-ci.yml", "cancelled", ())], "waiting"),
    ("canonical never ran", KERNEL, [("tests.yml", "success")], "none"),
    ("only a record check ran", KERNEL, [("collaboration-receipt.yml", "success")], "none"),
    ("all three record checks ran", "DALEOBANKS", [
        (f"{name}.yml", "success") for name in ("collaboration-receipt", "directive-completion", "pr-close-extraction")], "none"),
    ("nothing ran", "DALEOBANKS", [], "none"),
    ("every job was skipped", "DALEOBANKS", [("ci.yml", "skipped")], "none"),
    ("tests passed", "DALEOBANKS", [("ci.yml", "success"), ("collaboration-receipt.yml", "success")], "passing"),
    ("a second test workflow waits", "DALEOBANKS", [("ci.yml", "success"), ("aperture-shadow.yml", None, ())], "waiting"),
    ("a check failed", "DALEOBANKS", [("ci.yml", "failure")], "failing"),
    ("it failed, then passed when run again", "DALEOBANKS", [("ci.yml", "failure"), ("ci.yml", "success")], "passing"),
    ("it passed, then a new run began", "DALEOBANKS", [("ci.yml", "success"), ("ci.yml", None, ())], "waiting"),
    ("a job of the same name passed in another workflow", "DALEOBANKS", [("ci.yml", "failure"), ("tests.yml", "success")], "failing"),
    ("a job of the same name waits in another workflow", "DALEOBANKS", [("ci.yml", "failure"), ("tests.yml", None)], "failing"),
    ("a workflow broke before its first job", "DALEOBANKS", [("ci.yml", "startup_failure", ()), ("tests.yml", "success")], "failing"),
    ("a workflow waits for approval", "DALEOBANKS", [("ci.yml", "action_required", ()), ("tests.yml", "success")], "waiting"),
    ("the queued run is a scheduled one, which does not test the pull request", "DALEOBANKS",
     [("ci.yml", "success"), ("nightly.yml", None, (), "schedule")], "passing"),
    ("only a scheduled run passed", "DALEOBANKS", [("nightly.yml", "success", ("tests",), "schedule")], "none"),
]


@pytest.mark.parametrize("why, repo, runs, expected", RUNS, ids=[row[0] for row in RUNS])
def test_passing_means_the_tests_of_this_commit_ran_and_passed(github, tmp_path, why, repo, runs, expected):
    github.add(repo, [*BASE, ("x", "main", {"x.py": "1\n"})])
    github.pr(repo, 1, "x", ci=None)
    for file, conclusion, *more in runs:
        github.run(repo, github.repos[repo]["heads"]["x"], file, conclusion, *more)
    clone = engine.fetch(repo, tmp_path / "clone.git")
    (one,), unread, _ = engine.audit(engine.GitHub("o", "t"), repo, clone, LOCKED)
    assert (one.ci, unread) == (expected, [])
    assert one.bucket == {"passing": "green-ready", "failing": "ci-fix-needed"}.get(expected, "")


def test_a_run_that_the_list_does_not_show_yet_is_asked_for_by_its_number(github):
    github.add(KERNEL, [*BASE, ("x", "main", {"x.py": "1\n"})])
    github.pr(KERNEL, 1, "x", ci=None)
    github.lag.add(github.run(KERNEL, github.repos[KERNEL]["heads"]["x"], "canonical-ci.yml"))
    assert engine.read_ci(engine.GitHub("o", "t"), KERNEL, github.repos[KERNEL]["heads"]["x"]) == ("passing", [])


def test_a_run_of_a_fork_on_the_same_commit_says_nothing_about_ours(github):
    small_kernel(github)
    sha = github.repos[KERNEL]["heads"]["x"]
    github.run(KERNEL, sha, "canonical-ci.yml", "action_required", jobs=(), owner="someone")
    assert engine.read_ci(engine.GitHub("o", "t"), KERNEL, sha) == ("passing", [])
    github.repos[KERNEL]["runs"][-1]["head_repository"] = None              # a fork that was deleted
    assert engine.read_ci(engine.GitHub("o", "t"), KERNEL, sha) == ("passing", [])


@pytest.mark.parametrize("theirs", ["failure", "cancelled", None], ids=["failed", "cancelled", "still queued"])
def test_a_forks_older_result_does_not_outlive_our_newer_one(github, theirs):
    """The fork ran first, then the same commit was put on a branch of ours and passed."""
    github.add(KERNEL, [*BASE, ("x", "main", {"x.py": "1\n"})])
    sha = github.repos[KERNEL]["heads"]["x"]
    github.run(KERNEL, sha, "canonical-ci.yml", theirs, owner="someone")
    github.run(KERNEL, sha, "canonical-ci.yml")
    assert engine.read_ci(engine.GitHub("o", "t"), KERNEL, sha) == ("passing", [])


def test_a_pull_request_from_a_fork_is_judged_by_its_own_runs(github):
    small_kernel(github, ("good", "main", {"z.py": "1\n"}), ("bad", "main", {"z.py": "2\n"}))
    github.pr(KERNEL, 3, "good", fork=True)
    github.pr(KERNEL, 4, "bad", fork=True, ci="failure")
    heads, hub = github.repos[KERNEL]["heads"], engine.GitHub("o", "t")
    assert engine.read_ci(hub, KERNEL, heads["good"]) == ("passing", [])
    assert engine.read_ci(hub, KERNEL, heads["bad"]) == ("failing", ["tests"])


def test_a_job_that_failed_in_a_run_still_going_is_not_hidden_by_its_namesake(github):
    github.add("DALEOBANKS", [*BASE, ("x", "main", {"x.py": "1\n"})])
    sha = github.repos["DALEOBANKS"]["heads"]["x"]
    github.run("DALEOBANKS", sha, "ci.yml", "failure")
    github.repos["DALEOBANKS"]["runs"][0].update(status="in_progress", conclusion=None)
    github.run("DALEOBANKS", sha, "tests.yml", "success")
    assert engine.read_ci(engine.GitHub("o", "t"), "DALEOBANKS", sha) == ("failing", ["tests"])


def test_a_check_from_outside_actions_does_not_count_as_a_test(github):
    github.add("DALEOBANKS", [*BASE, ("x", "main", {"x.py": "1\n"})])
    sha = github.repos["DALEOBANKS"]["heads"]["x"]
    github.repos["DALEOBANKS"]["checks"][sha] = [run("Dependabot", "success")]
    assert engine.read_ci(engine.GitHub("o", "t"), "DALEOBANKS", sha) == ("none", [])


def test_the_runs_are_read_only_where_the_checks_alone_would_say_yes(github):
    github.add("DALEOBANKS", [*BASE, *[(name, "main", {name: "1\n"}) for name in "xyz"]])
    for number, (branch, ci) in enumerate(zip("xyz", ("failure", None, "success")), 1):
        github.pr("DALEOBANKS", number, branch, ci=None)
        github.run("DALEOBANKS", github.repos["DALEOBANKS"]["heads"][branch], "ci.yml", ci)
        engine.read_ci(engine.GitHub("o", "t"), "DALEOBANKS", github.repos["DALEOBANKS"]["heads"][branch])
    assert [row[1] for row in github.got].count("DALEOBANKS/actions/runs") == 1


def small_kernel(github, *more, **first):
    github.add(KERNEL, [*BASE, ("x", "main", {"x.py": "1\n"}), ("y", "main", {"y.py": "1\n"}), *more])
    github.pr(KERNEL, 1, "x", **first)
    github.pr(KERNEL, 2, "y")


def test_one_pull_request_in_trouble_is_named_and_the_rest_goes_on(github):
    small_kernel(github, ("lone", None, {"b.txt": "b\n"}))
    github.pr(KERNEL, 3, "lone", labels=["alignment:green-ready", "alignment:stack-blocked"])
    github.pr(KERNEL, 4, "x", base="gone")                                 # neither the base branch nor its commit is there
    github.pr(KERNEL, 5, "x", sha="d" * 40, labels=["alignment:green-ready"])       # pushed after the clone was made
    bad = github.repos[KERNEL]["heads"]["y"]
    github.before.append(lambda method, path, query: refusal(500, "no") if bad in path else None)
    assert go(*WRITE) == 0
    assert github.labels(KERNEL) == {1: ["green-ready"], 2: [], 3: ["stack-blocked"], 4: [], 5: []}
    for said in ("`it shares no history with its base`: #3", "`its base branch and base commit are both gone`: #4",
                 "`opened or pushed during the audit`: #5", "page=1: 500 b'no'`: #2"):
        assert said in github.board, said
    assert "| uniimente-kernel | 5 | 1 |" in github.board


def test_a_base_branch_that_is_gone_is_compared_by_its_last_commit(github, tmp_path):
    small_kernel(github, ("base", "main", {"b.py": "1\n"}), ("z", "base", {"z.py": "1\n"}))
    github.pr(KERNEL, 3, "z", base="base")
    clone = engine.fetch(KERNEL, tmp_path / "clone.git")
    subprocess.run(["git", "-C", str(clone), "update-ref", "-d", "refs/heads/base"], check=True)
    prs, unread, _ = engine.audit(engine.GitHub("o", "t"), KERNEL, clone, LOCKED)
    assert unread == [] and prs[0].files == ["z.py"]


def test_one_repository_in_trouble_is_named_and_the_others_are_done(github, capsys):
    small_kernel(github)
    github.add("DALEOBANKS", BASE)
    github.before.append(lambda method, path, query: refusal(502, "bad <b>gateway</b>") if path.startswith("DALEOBANKS") else None)
    assert go(*WRITE, repos=f"DALEOBANKS,{KERNEL},NOWHERE") == 1
    assert github.labels(KERNEL) == {1: ["green-ready"], 2: ["green-ready"]}
    assert "**DALEOBANKS was not read**" in github.board and "**NOWHERE was not read**" in github.board
    assert "| uniimente-kernel | 2 | 2 |" in github.board and "<b>" not in github.board
    assert "Trouble: DALEOBANKS was not read" in capsys.readouterr().err


def test_a_repository_where_no_pull_request_can_be_read_is_not_read(github):
    small_kernel(github)
    github.before.append(lambda method, path, query: refusal(403, "Resource not accessible") if "check-runs" in path else None)
    before = github.board
    assert go(*WRITE) == 1
    assert github.board == before and github.wrote() == []                  # nothing was read, so the board stays as it was


def test_a_rate_limit_while_reading_is_not_blamed_on_one_pull_request(github):
    small_kernel(github)
    github.add("DALEOBANKS", [*BASE, ("x", "main", {"x.py": "1\n"}), ("y", "main", {"other.py": "1\n"})])
    github.pr("DALEOBANKS", 1, "x")
    github.pr("DALEOBANKS", 2, "y")
    bad = github.repos["DALEOBANKS"]["heads"]["y"]
    github.before.append(lambda method, path, query: refusal(403, "API rate limit exceeded") if bad in path else None)
    assert go(*WRITE, repos=f"{KERNEL},DALEOBANKS") == 1
    assert "**DALEOBANKS was not read**" in github.board and github.labels("DALEOBANKS") == {1: [], 2: []}


@pytest.mark.parametrize("trouble, waits", [
    (lambda: refusal(502, "bad gateway"), [5, 5]), (lambda: refusal(429, "slow", **{"Retry-After": "7"}), [7, 7]),
    (lambda: refusal(403, "secondary rate limit", **{"Retry-After": "60"}), [60, 60]), (lambda: urllib.error.URLError("reset"), [5, 5]),
    (lambda: http.client.RemoteDisconnected("gone"), [5, 5]), (lambda: TimeoutError("slow"), [5, 5])])
def test_a_reading_that_fails_for_the_moment_is_tried_three_times(github, slept, trouble, waits):
    small_kernel(github)
    left = [1, 2]
    github.before.append(lambda method, path, query: trouble() if left and left.pop() else None)
    assert engine.GitHub("o", "t").call("GET", KERNEL) == {"default_branch": "main"} and slept == waits
    left += [1, 2, 3]
    with pytest.raises(engine.EngineError):
        engine.GitHub("o", "t").call("GET", KERNEL)
    assert len(github.got) == 6


class CutOff(Answer):
    def read(self, *size):
        raise http.client.IncompleteRead(b"{")


@pytest.mark.parametrize("answer", [CutOff, lambda: Answer(b'{"default_'), lambda: Answer(b"\xff\xfe{")])
def test_an_answer_cut_off_half_way_is_asked_for_again(github, answer):
    small_kernel(github)
    left = [1]
    github.before.append(lambda method, path, query: answer() if left and left.pop() else None)
    assert engine.GitHub("o", "t").call("GET", KERNEL) == {"default_branch": "main"}


def test_a_refusal_cut_off_half_way_is_still_a_refusal(github):
    def cut(method, path, query):
        broken = refusal(404)
        broken.read = CutOff().read
        return broken
    github.before.append(cut)
    with pytest.raises(engine.EngineError, match=": 404 "):
        engine.GitHub("o", "t").call("GET", KERNEL)


@pytest.mark.parametrize("trouble", [lambda: refusal(404, "no"), lambda: refusal(403, "no"), lambda: refusal(422, "no"),
                                     lambda: refusal(429, "slow", **{"Retry-After": "61"})])
def test_a_plain_refusal_and_a_long_wait_are_not_tried_again(github, slept, trouble):
    github.before.append(lambda method, path, query: trouble())
    with pytest.raises(engine.EngineError):
        engine.GitHub("o", "t").call("GET", KERNEL)
    assert len(github.got) == 1 and slept == []


@pytest.mark.parametrize("method, path, times", [
    ("POST", f"{KERNEL}/issues/1/labels", 3), ("DELETE", f"{KERNEL}/issues/1/labels/x", 3),
    ("POST", f"{KERNEL}/labels", 1), ("PATCH", f"{KERNEL}/issues/554", 1)])
def test_only_a_write_that_is_harmless_twice_is_tried_again(github, method, path, times):
    github.before.append(lambda method, path, query: refusal(502))
    with pytest.raises(engine.EngineError):
        engine.GitHub("o", "t").call(method, path, {})
    assert len(github.got) == times


def test_a_label_somebody_took_off_already_does_not_stop_the_run(github):
    small_kernel(github, labels=["alignment:stack-blocked", "alignment:custom"])
    gone = []

    def first(method, path, query):
        if method == "DELETE" and not gone:
            gone.append(path)
            github.repos[KERNEL]["prs"][1]["labels"].remove({"name": "alignment:stack-blocked"})
    github.before.append(first)
    assert go(*WRITE) == 0
    assert gone and github.labels(KERNEL) == {1: ["custom", "green-ready"], 2: ["green-ready"]}     # not ours: it stays


@pytest.mark.parametrize("allowed, code, note, exit_code", [
    (0, 403, "not written: this token may not label here", 0), (0, 404, "not written: this token may not label here", 0),
    (3, 403, "not finished, `POST", 1), (0, 422, "not finished, `POST", 1), (0, 500, "not finished, `POST", 1)])
def test_a_refused_label_reads_as_no_access_only_when_it_is_the_first(github, allowed, code, note, exit_code):
    small_kernel(github)
    left = [1] * allowed
    github.before.append(lambda method, path, query: None if method != "POST" or (left and left.pop()) else refusal(code, "no"))
    assert go(*WRITE) == exit_code
    assert f"Labels in uniimente-kernel: {note}" in github.board


def test_each_token_goes_only_where_it_belongs(github, monkeypatch):
    monkeypatch.setenv("ORG_ALIGNMENT_TOKEN", "away")
    small_kernel(github)
    github.add("RAILSCOUT", [*BASE, ("x", "main", {"x.py": "1\n"})])
    github.pr("RAILSCOUT", 1, "x")
    assert go(*WRITE, repos=f"{KERNEL},RAILSCOUT") == 0
    used = {(path.split("/")[0], key) for method, path, _, key in github.got if method != "GET"}
    assert used == {(KERNEL, "Bearer home"), ("RAILSCOUT", "Bearer away")}
    assert not [row for row in github.got if row[1].startswith(KERNEL) and row[3] != "Bearer home"]
    monkeypatch.delenv("ORG_ALIGNMENT_TOKEN")
    github.got.clear()
    assert go(*WRITE, repos=f"{KERNEL},RAILSCOUT") == 0
    assert {row[3] for row in github.got} == {"Bearer home"}


EVIL = "</td><img src=x> @someone | [a](http://x.invalid) `code` #1\n" + engine.START + engine.END


def test_what_others_wrote_cannot_act_on_the_board(github):
    small_kernel(github, title=EVIL)
    github.add("DALEOBANKS", [*BASE, *[(b, "main", {"n@me|<b>`.py": f"{b}\n"}) for b in "xy"], ("z", "main", {"z.py": "1\n"})])
    for number, branch in enumerate("xyz", 1):
        github.pr("DALEOBANKS", number, branch, ci=None)
        github.run("DALEOBANKS", github.repos["DALEOBANKS"]["heads"][branch], "ci.yml", "failure" if branch == "z" else "success", (EVIL,))
    for _ in range(2):          # a second run still finds its one section
        assert go(*WRITE, repos=f"{KERNEL},DALEOBANKS") == 0
    text = github.board[github.board.index(engine.START) + len(engine.START):github.board.index(engine.END)]
    outside = re.sub(r"`[^`\n]*`", "", text)
    assert text.count("@someone") == 2 and "n@me" in text       # it is shown, inside code
    assert not [bad for bad in ("@", "<", ">", "x.invalid") if bad in outside]
    assert text.count("`") % 2 == 0 and engine.START not in text


@pytest.mark.parametrize("text, shown", [("a`b", "`a'b`"), ("", "`(empty)`"), ("``", "`''`"), (" \u202e\x00 ", "`(empty)`"), ("x" * 91, "`" + "x" * 89 + "…`")])
def test_quoted_is_always_one_piece_of_code(text, shown):
    assert engine.quoted(text) == shown


def test_generated_text_that_holds_a_marker_is_never_written(github):
    with pytest.raises(engine.EngineError):
        engine.write_board(engine.GitHub("o", "t"), KERNEL, 554, f"a {engine.END} b")
    assert github.wrote() == []


def edits(github, times):
    """Somebody changes the board just after it was read, this many times."""
    readings = []

    def step(method, path, query):
        if method == "GET" and path == f"{KERNEL}/issues/554":
            readings.append(1)
            if len(readings) % 2 == 0 and len(readings) <= 2 * times:
                github.board = github.board.replace("rules", "rules and mine")
    github.before.append(step)


def test_an_edit_made_meanwhile_is_kept(github, slept):
    small_kernel(github)
    edits(github, 2)
    assert go("--board-issue", "554") == 0
    assert github.board.startswith("rules and mine and mine\n") and "### Counts" in github.board
    assert slept == [1, 1, 1]


def test_a_board_that_changes_each_time_is_left_alone_and_said(github, capsys):
    small_kernel(github)
    edits(github, 3)
    assert go("--board-issue", "554") == 1
    assert "### Counts" not in github.board and github.wrote() == [] and "someone edited it" in capsys.readouterr().err


def test_nothing_waits_between_the_last_reading_and_the_writing(github, monkeypatch):
    seen = []
    monkeypatch.setattr(engine.time, "sleep", lambda seconds: seen.append("wait"))
    github.before.append(lambda method, path, query: seen.append(method))
    engine.write_board(engine.GitHub("o", "t"), KERNEL, 554, "new")
    assert seen == ["wait", "GET", "GET", "PATCH"]


@pytest.mark.parametrize("arrived, patches", [(True, 1), (False, 2)])
def test_a_board_write_without_an_answer_is_looked_at_before_it_is_repeated(github, arrived, patches):
    left = [1]

    def step(method, path, query):
        if method == "PATCH" and left and left.pop():
            github.board = github.got[-1][2]["body"] if arrived else github.board
            return refusal(502)
    github.before.append(step)
    engine.write_board(engine.GitHub("o", "t"), KERNEL, 554, "new")
    assert len(github.wrote()) == patches and "\nnew\n" in github.board


def test_a_board_write_that_is_refused_is_not_repeated(github):
    github.before.append(lambda method, path, query: refusal(403, "no") if method == "PATCH" else None)
    with pytest.raises(engine.EngineError):
        engine.write_board(engine.GitHub("o", "t"), KERNEL, 554, "new")
    assert len(github.wrote()) == 1


@pytest.mark.parametrize("kind", ["failing", "green", "gated", "inside", "carrying", "same file"])
def test_the_board_fits_with_400_pull_requests_of_the_longest_kind(kind):
    more = {"failing": {"ci": "failing", "failing": ["é" * 200] * 3, "in_line": True, "conflicts": ["a"]}, "green": {"line_conflicts": []},
            "gated": {"gated": True}, "inside": {"in_line": True}, "carrying": {"contains": list(range(1000, 1200))},
            "same file": {"added": ["n" * 200]}}[kind]
    found = {}
    for repo in engine.REPOS:
        prs = [engine.PR(repo, n, "t" * 250, "main", False, "a" * 40, **{"ci": "passing", **more}) for n in range(1000, 1400)]
        for one in prs:
            one.bucket = engine.classify(one)
        found[repo] = (prs, [], {"chain": [], "conflicts": [], "ahead": 1} if repo == KERNEL else {})
    text = engine.report("dababiyoda", found, {})
    assert len(text) < 50000 and re.search(r"and \d+ more", text)
    assert "| **All** | **1600** |" in text                                 # the counts are never cut


def test_the_board_names_what_was_cut():
    prs = [pr(n, ci="failing", failing=["t"]) for n in range(1, 131)] + [pr(n, in_line=True) for n in range(131, 241)]
    for one in prs:
        one.bucket = engine.classify(one)
    text = engine.report("o", {KERNEL: (prs, [], {"chain": [], "conflicts": [], "ahead": 1})}, {})
    assert "### To repair (130)" in text and "- and 30 more" in text
    assert "already inside the line (110)" in text and " and 10 more" in text


def test_the_report_says_what_did_not_run_and_who_closes_what():
    prs = [pr(1, ci="none"), pr(2, ci="waiting"), pr(3, in_line=True), pr(4, base="feature", base_conflicts=["a", "b"])]
    for one in prs:
        one.bucket = engine.classify(one)
    text = engine.report("o", {KERNEL: (prs, [], {"chain": [], "conflicts": [], "ahead": 1})}, {})
    head, row = re.search(r"(\| Repository .*)\n\|-.*\n(\| uniimente-kernel .*)", text).groups()
    count = dict(zip(head.split(" | "), row.split(" | ")))
    assert count["No state label yet"] == "2" and count["Checks not finished"] == "1" and row.endswith(" 1 |")
    assert "No tests ran |" in head
    assert "They need no merge. The founder closes them after the line has landed." in text
    assert "conflicts with its own base in 2 files" in text and "or it conflicts with its own base" in text


def test_the_number_of_another_repository_is_never_a_link_to_the_kernels():
    one = engine.PR("DALEOBANKS", 7, "", "main", False, "a" * 40, contains=[5, 6])
    text = engine.report("o", {"DALEOBANKS": ([one], [], {})}, {})
    assert "carries `#5, #6`" in text


def test_a_list_that_moves_while_it_is_read_gives_each_pull_request_once(github):
    """One opens between page 1 and page 2, so the last of page 1 comes again. Then one closes, so number 51 slips by."""
    github.add("RAILSCOUT", [*BASE, ("x", "main", {"x.py": "1\n"})])
    for number in range(1, 151):
        github.pr("RAILSCOUT", number, "x", ci=None)
    prs, pages = github.repos["RAILSCOUT"]["prs"], []

    def step(method, path, query):
        if path == "RAILSCOUT/pulls":
            pages.append(query["page"])
            if len(pages) == 2:
                github.pr("RAILSCOUT", 151, "x", ci=None)
            if len(pages) == 4:
                prs[150]["state"] = "closed"
    github.before.append(step)
    found = [p["number"] for p in engine.open_prs(engine.GitHub("o", "t"), "RAILSCOUT")]
    assert found == list(range(151, 0, -1)) and pages == ["1", "2", "1", "2"]


def test_a_pull_request_closed_between_the_two_readings_is_left_out(github):
    small_kernel(github)
    pages = []

    def step(method, path, query):
        if path == f"{KERNEL}/pulls":
            pages.append(1)
            if len(pages) == 2:
                github.repos[KERNEL]["prs"][1]["state"] = "closed"
    github.before.append(step)
    assert [p["number"] for p in engine.open_prs(engine.GitHub("o", "t"), KERNEL)] == [2]


def test_the_board_says_how_far_main_is_behind_the_line(github):
    """Two commits that main lacks, one that the line lacks, and one file that both changed."""
    small_kernel(github, (LINE, "main", {"greg.py": "1\n"}), (LINE, LINE, {"a.txt": "line\n"}), ("main", "main", {"a.txt": "main\n"}))
    assert go("--board-issue", "554") == 0
    assert "is **2 commits** ahead of `main`, with 1 conflicting file" in github.board


def test_a_forks_branch_with_the_lines_name_does_not_carry_the_line(github):
    small_kernel(github, (LINE, "main", {"greg.py": "1\n"}))
    github.pr(KERNEL, 3, LINE, base="x", fork=True, sha=github.repos[KERNEL]["heads"]["y"])
    github.pr(KERNEL, 4, LINE, draft=True)
    github.repos[KERNEL]["prs"][2]["head"]["repo"] = None                   # a fork that was deleted
    assert go("--board-issue", "554") == 0
    assert "Path to `main`: #4." in github.board


def test_a_fork_cannot_mark_our_pull_request_as_stacked(github):
    small_kernel(github, ("mid", "main", {"a.py": "1\n"}), ("top", "mid", {"b.py": "1\n"}))
    github.pr(KERNEL, 3, "top")
    github.pr(KERNEL, 4, "stranger", fork=True, sha=github.repos[KERNEL]["heads"]["mid"])
    assert go(*WRITE) == 0 and github.labels(KERNEL)[3] == ["green-ready"]
    github.pr(KERNEL, 5, "mid")                                            # one of ours on the same commit does count
    assert go(*WRITE) == 0 and github.labels(KERNEL)[3] == ["stack-blocked"]


def test_finished_work_that_the_order_still_names_is_said(github):
    small_kernel(github, (LINE, "x", {"greg.py": "1\n"}))
    github.pr(KERNEL, 3, "y")
    github.repos[KERNEL]["prs"][3]["state"] = "closed"
    github.pr(KERNEL, 4, LINE, draft=True)                                 # it is the line: it still has to be merged
    github.add("WealthMachineIntelligence", [*BASE, ("x", "main", {"x.py": "1\n"})])
    for number in (1, 2, 3):
        github.pr("WealthMachineIntelligence", number, "x")
    github.repos["WealthMachineIntelligence"]["prs"][3]["state"] = "closed"
    github.board = ("## Rules\n#3\n## The order\n1. #1 first, then #2 and #3, last #4, see #96\n2. WealthMachine #2, then #3; DALEOBANKS #3\n"
                    "3. kernel #3\n### Labels\n#3\n") + github.board
    assert go("--board-issue", "554", repos=f"{KERNEL},WealthMachineIntelligence") == 0
    assert (f"{engine.START}\nNamed in the order but finished (closed, or already inside the line): "
            "#1, #3; WealthMachineIntelligence `#3`.\n\n_Generated") in github.board
    assert "already inside the line (1)" in github.board and "Path to `main`: #4." in github.board


# The founder's setup script, against a small `gh` that keeps settings in a file and answers as the real one does.

FAKE_GH = f"#!{sys.executable} -IS" + r"""
import json, os, re, subprocess, sys
state_file, plan_file, log_file = (os.path.join(os.environ["GH_DOUBLE"], name) for name in ("state", "plan", "log"))
state, plan = json.load(open(state_file)), json.load(open(plan_file))
args = sys.argv[1:]

def option(*names):
    return [args[i + 1] for i, a in enumerate(args[:-1]) if a in names]

def leave(code, name, body='{"message":"no"}'):
    print(body)                                         # the real gh prints the refusal's body on stdout too
    print(f"gh: {name} (HTTP {code})", file=sys.stderr)
    sys.exit(1)

fields = dict(f.split("=", 1) for f in option("-f"))
pin = args[:2] == ["issue", "pin"]
method = (option("-X") or ["GET"])[0]
write = pin or method != "GET" or "mutation" in fields.get("query", "")
path = args[2] if pin else next(a for a in args[1:] if "/" in a or a in ("user", "graphql"))
sent = json.load(sys.stdin) if "--input" in args else fields
kind = "write" if write else "read"
number = sum(json.loads(row)["kind"] == kind for row in open(log_file)) + 1
with open(log_file, "a") as log:
    log.write(json.dumps({"kind": kind, "method": method, "path": path, "sent": sent, "args": args}) + "\n")
if plan.get(kind) == number and not plan.get("lands"):
    leave(502, "Bad Gateway")

bare = path.split("?")[0]
where = bare.split("/")
repo = where[2] if len(where) > 2 else ""
answer = None
if pin:
    if plan.get("pin") == "full":
        sys.exit("Maximum 3 pinned issues per repository")
    state["pinned"] = True
elif bare == "user":
    answer = {"login": state["user"], "id": 7}
elif bare == "graphql" and write:
    state["discussions"].append({"title": fields["title"], "body": fields["body"], "category": fields["category"]})
    answer = {"data": {"createDiscussion": {"discussion": {"url": "https://x.invalid/1"}}}}
elif bare == "graphql":
    answer = {"data": {"repository": {"issue": {"isPinned": state["pinned"]}}}}
elif len(where) == 3:
    answer = {"node_id": "R_1", "owner": {"id": 7}}
elif where[3] == "rules":
    branch = "/".join(where[5:])
    answer = [rule for r in state["rulesets"].get(repo, []) if r["enforcement"] == "active" for rule in r.get("rules", [])
              if {"~ALL", "refs/heads/" + branch, *(["~DEFAULT_BRANCH"] if branch == "main" else [])} & set(r["conditions"]["ref_name"]["include"])]
elif where[3] == "rulesets":
    have = state["rulesets"].setdefault(repo, [])
    if write:
        if any(r["name"] == sent["name"] for r in have):
            leave(422, "Name must be unique")
        have.append(sent)
    answer = have
elif where[3] == "discussions":
    answer = state["discussions"]
elif where[3] == "contents":
    assert path.endswith("/docs/collaboration/GITHUB_DEV_TEAM_SOP.md?ref=main")
    if state["sop"] is None:
        leave(404, "Not Found")
    answer = {"sha": state["sop"]}
else:
    have = state["environments"].setdefault(repo, {})
    name = where[4]
    if len(where) == 5 and write:
        policy = sent.get("deployment_branch_policy")
        rules = [{"type": "required_reviewers", "reviewers": sent["reviewers"]}] if sent.get("reviewers") else []
        have[name] = {"deployment_branch_policy": policy, "protection_rules": rules + ([{"type": "branch_policy"}] if policy else []),
                      "branches": have.get(name, {}).get("branches", [])}
    elif name not in have or (len(where) == 6 and not (have[name]["deployment_branch_policy"] or {}).get("custom_branch_policies")):
        leave(404, "Not Found")
    elif write:
        have[name]["branches"].append(sent["name"])
    answer = {"branch_policies": [{"name": b} for b in have[name]["branches"]]} if len(where) == 6 else have[name]
json.dump(state, open(state_file, "w"))
if plan.get(kind) == number:
    leave(502, "Bad Gateway")                           # it was done, but the answer never came
if isinstance(answer, list):                            # one page, unless every page is asked for
    size = int((re.search(r"per_page=(\d+)", path) or [0, 30])[1])
    if "--paginate" not in args:
        answer = answer[:size]
    elif plan.get("second page") == bare:
        subprocess.run(["jq", "-r", option("--jq")[0]], input=json.dumps(answer[:size]), text=True)
        leave(502, "Bad Gateway")
if answer is not None and not pin:
    sys.exit(subprocess.run(["jq", "-r", (option("--jq") or ["."])[0]], input=json.dumps(answer), text=True).returncode)
"""
SETUP = ROOT / "scripts/setup_github_pro_controls.sh"
SOP = ROOT / "docs/collaboration/GITHUB_DEV_TEAM_SOP.md"
REST = ("DALEOBANKS", "WealthMachineIntelligence", "RAILSCOUT")


class Founder:
    """The founder at a terminal: the script, the settings it changes, and what it said."""

    def __init__(self, folder):
        self.folder = folder
        (folder / "gh").write_text(FAKE_GH, encoding="utf-8")
        (folder / "gh").chmod(0o755)
        self.state = {"user": "dababiyoda", "rulesets": {KERNEL: [{"name": "UNIIMENTE — Main Branch SOP Gate", "enforcement": "active"}]},
                      "environments": {}, "discussions": [{"title": "Something else"}], "pinned": False,
                      "sop": subprocess.run(["git", "hash-object", str(SOP)], capture_output=True, text=True, check=True).stdout.strip()}

    def run(self, *args, script=SETUP, **plan):
        (self.folder / "state").write_text(json.dumps(self.state))
        (self.folder / "plan").write_text(json.dumps(plan))
        (self.folder / "log").write_text("")
        done = subprocess.run(["bash", str(script), *args], capture_output=True, text=True, encoding="utf-8", env={
            "PATH": f"{self.folder}:{os.environ['PATH']}", "GH_DOUBLE": str(self.folder), "TMPDIR": str(self.folder), "LANG": "C.UTF-8"})
        self.state = json.loads((self.folder / "state").read_text())
        self.log = [json.loads(row) for row in (self.folder / "log").read_text().splitlines()]
        self.writes = [row for row in self.log if row["kind"] == "write"]
        self.said, self.code = done.stdout + done.stderr, done.returncode
        return self


@pytest.fixture
def founder(tmp_path):
    return Founder(tmp_path)


def complete(state):
    """Everything the script promises, and nothing twice."""
    rules = {repo: [(r["name"], [rule["type"] for rule in r["rules"]]) for r in state["rulesets"][repo] if "rules" in r]
             for repo in state["rulesets"]}
    assert rules == {KERNEL: [("Protect the integration line", ["deletion", "non_fast_forward"])],
                     **{repo: [("Protect main", ["deletion", "non_fast_forward", "pull_request"])] for repo in REST}}
    gate = {"deployment_branch_policy": None, "branches": [],
            "protection_rules": [{"type": "required_reviewers", "reviewers": [{"type": "User", "id": 7}]}]}
    assert {repo: state["environments"][repo]["production-founder-gate"] for repo in (KERNEL, *REST)} == {
        repo: gate for repo in (KERNEL, *REST)}
    assert state["environments"][KERNEL]["alignment-labels"] == {
        "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True},
        "protection_rules": [{"type": "branch_policy"}], "branches": ["main"]}
    assert [d["title"] for d in state["discussions"]].count("Dev-Team SOP: read this before any work") == 1 and state["pinned"]
    return True


def test_the_founder_script_changes_nothing_without_apply(founder):
    before = json.dumps(founder.state)
    founder.run()
    assert founder.code == 0 and "Nothing was changed. Add --apply" in founder.said
    assert founder.writes == [] and founder.state["pinned"] is False
    assert {k: v for k, v in founder.state["rulesets"].items() if v} == json.loads(before)["rulesets"]
    for told in ("main changes only through a pull request. No force push, no deletion. This holds for everyone,", "you included. No approval",
                 "Settings > Rules > Rulesets", "Normal pushes and merges still work", "it protects nothing until a deploy job names it",
                 "Do not save it as a repository secret",
                 "Unpin issue"):
        assert told in founder.said, told
    assert founder.said.count("To undo:") == 6 and founder.said.count(": to do") == 12


def test_the_founder_script_does_it_all_once(founder):
    founder.run("--apply")
    assert founder.code == 0 and complete(founder.state), founder.said
    rules = [row["sent"] for row in founder.writes if row["path"].endswith("/rulesets")]
    assert {r["conditions"]["ref_name"]["include"][0] for r in rules} == {"~DEFAULT_BRANCH", "refs/heads/" + LINE}
    assert all(r["enforcement"] == "active" and r["target"] == "branch" for r in rules)
    assert [rule["parameters"]["required_approving_review_count"] for r in rules for rule in r["rules"] if "parameters" in rule] == [0] * 3
    assert [row["method"] for row in founder.writes].count("PUT") == 5 and "DELETE" not in str(founder.writes)
    assert [row["sent"] for row in founder.writes if row["path"].endswith("branch-policies")] == [{"name": "main", "type": "branch"}]
    post = founder.state["discussions"][-1]["body"]
    assert post.startswith("For every person and coding agent") and "Before your first edit" in post
    links = re.findall(r"\]\(([^)]*)\)", post)
    assert len(links) > 3 and all(at.startswith("https://github.com/") for at in links)     # a Discussion has no folder to be relative to
    assert "Everything is done." in founder.said

    founder.run("--apply")
    assert founder.code == 0 and founder.writes == [] and complete(founder.state)
    assert "Everything is in place. Nothing was changed." in founder.said


def test_the_founder_script_can_stop_between_any_two_changes(founder):
    """Every run gets one change further. In between, that change is refused, or done with the answer lost."""
    done = 0
    while True:
        founder.run("--apply", write=1)                                     # refused: nothing more is done
        refused = len(founder.writes)
        if founder.code == 0:
            break
        assert refused == 1 and "Run this again for the rest" in founder.said
        founder.run("--apply", write=1, lands=True)
        assert founder.code == 1 and len(founder.writes) == 1
        done += 1
    assert done == 11 and "could not be pinned" in founder.said             # pinning comes last and stops nothing
    founder.run("--apply")
    assert founder.code == 0 and len(founder.writes) == 1 and complete(founder.state)


def test_the_founder_script_stops_with_nothing_changed_when_a_reading_fails(founder):
    founder.state["environments"] = {KERNEL: {"alignment-labels": {
        "deployment_branch_policy": {"custom_branch_policies": True}, "protection_rules": [{"type": "branch_policy"}], "branches": []}}}
    readings = len([row for row in founder.run().log if row["kind"] == "read"])
    assert readings == 19
    for number in range(1, readings + 1):
        founder.run("--apply", read=number)
        assert founder.code == 1 and founder.writes == [] and "Nothing was changed." in founder.said, number


def test_the_founder_script_reads_lists_to_the_end(founder):
    founder.state["discussions"] = [{"title": f"Talk {n}"} for n in range(150)] + [{"title": "Dev-Team SOP: read this before any work"}]
    founder.state["rulesets"]["RAILSCOUT"] = [{"name": f"Rule {n}", "enforcement": "active"} for n in range(150)] + [
        in_force("By hand", "~DEFAULT_BRANCH", "deletion", "non_fast_forward", "pull_request")]
    founder.state["rulesets"]["DALEOBANKS"] = [{"name": f"Rule {n}", "enforcement": "active"} for n in range(150)] + [
        {"name": "Protect main", "enforcement": "disabled"}]
    assert founder.run("--apply").code == 0
    assert len(founder.state["discussions"]) == 151 and len(founder.state["rulesets"]["RAILSCOUT"]) == 151
    assert len(founder.state["rulesets"]["DALEOBANKS"]) == 151


def test_the_founder_script_does_not_take_half_a_list_for_the_whole(founder):
    founder.state["discussions"] = [{"title": f"Talk {n}"} for n in range(150)]
    founder.run("--apply", **{"second page": f"repos/dababiyoda/{KERNEL}/discussions"})
    assert founder.code == 1 and founder.writes == [] and "could not read" in founder.said


@pytest.mark.parametrize("args, code", [(("--aply",), 2), (("--apply", "now"), 2), (("-h",), 2)])
def test_the_founder_script_refuses_what_it_does_not_know(founder, args, code):
    assert founder.run(*args).code == code and founder.log == []


def test_the_founder_script_works_for_the_founder_only(founder):
    founder.state["user"] = "Artificial-Egregore-Uniimente"
    founder.run("--apply")
    assert founder.code == 1 and founder.writes == [] and "not dababiyoda" in founder.said and len(founder.log) == 1


def test_the_founder_script_needs_the_sop_beside_it(founder, tmp_path):
    lone = tmp_path / "lone.sh"
    lone.write_bytes(SETUP.read_bytes())
    founder.run("--apply", script=lone)
    assert founder.code == 1 and founder.log == [] and "full checkout" in founder.said


def test_a_board_that_cannot_be_pinned_is_not_a_failure(founder):
    founder.run("--apply", pin="full")
    assert founder.code == 0 and "Everything else is done." in founder.said and "Maximum 3 pinned" in founder.said
    founder.state["pinned"] = True
    assert complete(founder.state)


@pytest.mark.parametrize("left", ["ruleset", "gate", "labels"])
def test_one_thing_left_for_the_founder_is_enough_to_say_so_at_the_end(founder, left):
    mine = {"deployment_branch_policy": None, "protection_rules": [{"type": "wait_timer"}], "branches": []}
    if left == "ruleset":
        founder.state["rulesets"]["DALEOBANKS"] = [{"name": "Protect main", "enforcement": "disabled"}]
    else:
        founder.state["environments"] = {KERNEL: {{"gate": "production-founder-gate", "labels": "alignment-labels"}[left]: mine}}
    founder.run("--apply")
    assert founder.said.count("LOOK BY HAND: ") == 1 and "Everything is done, except what says LOOK BY HAND above." in founder.said


def test_settings_the_founder_already_made_are_left_as_they_are(founder):
    mine = {"deployment_branch_policy": None, "protection_rules": [{"type": "wait_timer"}], "branches": []}
    founder.state["environments"] = {KERNEL: {"production-founder-gate": mine, "alignment-labels": mine}}
    founder.state["rulesets"]["DALEOBANKS"] = [{"name": "Protect main", "enforcement": "disabled"}]
    founder.run("--apply")
    assert founder.code == 0 and founder.state["environments"][KERNEL] == {"production-founder-gate": mine, "alignment-labels": mine}
    assert founder.state["rulesets"]["DALEOBANKS"] == [{"name": "Protect main", "enforcement": "disabled"}]
    assert founder.said.count("LOOK BY HAND: ") == 3 and "Everything is done, except what says LOOK BY HAND above." in founder.said
    assert "Everything is in place, except what says LOOK BY HAND above. Nothing was changed." in founder.run().said
    for told in ("exists without them", "without a reviewer", "limit it in Settings"):
        assert told in founder.said, told


@pytest.mark.parametrize("policy, rules, branches, after", [
    (None, [], [], ["main"]),                                               # GitHub made it because the workflow names it
    ({"custom_branch_policies": True}, [{"type": "branch_policy"}], [], ["main"]),
    ({"custom_branch_policies": True}, [{"type": "branch_policy"}], ["dev"], ["dev", "main"]),
    ({"custom_branch_policies": True}, [{"type": "branch_policy"}], ["dev", "main"], ["dev", "main"])],
    ids=["made by GitHub", "listed, empty", "listed, another", "listed, both"])
def test_the_label_environment_always_ends_open_to_main(founder, policy, rules, branches, after):
    founder.state["environments"] = {KERNEL: {"alignment-labels": {"deployment_branch_policy": policy, "protection_rules": rules, "branches": branches}}}
    founder.run("--apply")
    its = founder.state["environments"][KERNEL]["alignment-labels"]
    assert founder.code == 0 and its["branches"] == after and its["deployment_branch_policy"]["custom_branch_policies"] is True
    warned = [row.rsplit(": ", 1)[1] for row in founder.said.splitlines() if "remove these branches" in row]
    assert warned == (["dev"] * 2 if "dev" in branches else [])                 # in its place, and again as the last line
    assert founder.run().said.splitlines()[-1].endswith(": dev") == ("dev" in branches)


def test_a_reviewer_on_the_label_environment_is_said_because_the_daily_job_would_wait(founder):
    founder.run("--apply")
    assert "asks for a reviewer" not in founder.said
    founder.state["environments"][KERNEL]["alignment-labels"]["protection_rules"].append({"type": "required_reviewers"})
    assert founder.run().code == 0 and "asks for a reviewer" in founder.said


@pytest.mark.parametrize("on_main", [None, "0" * 40], ids=["not on main yet", "another text on main"])
@pytest.mark.parametrize("args", [(), ("--apply",)], ids=["dry run", "apply"])
def test_only_the_sop_that_is_on_main_is_posted(founder, on_main, args):
    founder.state["sop"] = on_main
    founder.run(*args)
    assert founder.code == 1 and founder.writes == []
    assert ("merge it first" if on_main is None else "not the one on main") in founder.said
    assert founder.said.count("Stopped:") == 1


def test_without_a_working_git_nothing_is_compared_and_nothing_is_changed(founder):
    """Two readings that both fail are equal: both are empty."""
    (founder.folder / "git").write_text("#!/bin/sh\nexit 1\n")
    (founder.folder / "git").chmod(0o755)
    for sop in (None, "0" * 40):
        founder.state["sop"] = sop
        founder.run("--apply")
        assert founder.code == 1 and founder.writes == [] and "git does not work" in founder.said


def in_force(name, branch, *kinds):
    return {"name": name, "enforcement": "active", "conditions": {"ref_name": {"include": [branch], "exclude": []}},
            "rules": [{"type": kind} for kind in kinds]}


def test_rules_that_are_in_force_under_another_name_are_not_added_again(founder):
    """As GitHub was on 2026-12-23 at 20:50 UTC: the same rules, made by hand, with other names."""
    everywhere = in_force("Developmental inheritance - block branch deletion", "~ALL", "deletion")
    for repo in REST:
        founder.state["rulesets"][repo] = [everywhere, in_force("Protect main trunk", "~DEFAULT_BRANCH", "deletion", "non_fast_forward", "pull_request")]
    founder.state["rulesets"][KERNEL] += [everywhere, in_force("Protect integration lines from force-push", f"refs/heads/{LINE}", "deletion", "non_fast_forward")]
    before = json.dumps(founder.state["rulesets"])
    founder.run("--apply")
    assert founder.code == 0 and json.dumps(founder.state["rulesets"]) == before
    assert not [row for row in founder.writes if row["path"].endswith("/rulesets")]


def test_a_rule_that_is_missing_from_the_ones_in_force_is_named_and_added(founder):
    founder.state["rulesets"]["RAILSCOUT"] = [in_force("Protect main trunk", "~DEFAULT_BRANCH", "deletion")]
    founder.state["rulesets"][KERNEL].append(in_force("Half", f"refs/heads/{LINE}", "deletion"))
    founder.run("--apply")
    assert founder.code == 0 and "RAILSCOUT: missing on main: non_fast_forward pull_request\n" in founder.said
    assert f"{KERNEL}: missing on {LINE}: non_fast_forward\n" in founder.said
    assert [r["name"] for r in founder.state["rulesets"]["RAILSCOUT"]] == ["Protect main trunk", "Protect main"]
    assert founder.state["rulesets"][KERNEL][-1]["name"] == "Protect the integration line"


def test_a_branch_whose_name_only_holds_the_word_main_is_named_too(founder):
    founder.state["environments"] = {KERNEL: {"alignment-labels": {"deployment_branch_policy": {"custom_branch_policies": True},
                                     "protection_rules": [{"type": "branch_policy"}], "branches": ["claude/maintenance", "main"]}}}
    assert founder.run().said.splitlines()[-1].endswith(": claude/maintenance") or "by hand: claude/maintenance" in founder.said


def test_the_founder_script_can_be_started_directly():
    assert os.access(SETUP, os.X_OK)
