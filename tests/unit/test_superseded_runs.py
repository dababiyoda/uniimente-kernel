"""CI spends its runners on commits someone is waiting for.

GitHub Actions cannot run here, so the first half reads the workflows. A PR's runs share one group (github.ref is
refs/pull/<n>/merge) and every other event gets a group of its own (its run id), so a push to main and a dispatch on
main, which share github.ref, never cancel each other. The collaboration receipt also runs on a body edit of the same
head and for workflow_call users, and the close check runs once per close: neither has a group.

The second half drives scripts/ci/obsolete_runs.py against a stand-in for GitHub. Jobs 1 and 9 of
canonical-ci.yml share the tests, and neither can vouch for itself: job 9 runs this file, with the check on job 1, and
job 1 runs tests/integration/test_every_test_runs_and_counts.py, with the checks on job 9."""
import copy
import json
from pathlib import Path
import sys
from urllib.parse import unquote

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"
sys.path.insert(0, str(ROOT / "scripts/ci"))
import obsolete_runs as obsolete  # noqa: E402

NO_GROUP = ["collaboration-receipt", "pr-close-extraction"]


def _load(name):
    data = yaml.safe_load((WORKFLOWS / f"{name}.yml").read_text(encoding="utf-8"))
    return {**data, "on": data.get("on", data.get(True))}            # YAML 1.1 reads the bare key ``on`` as true


CANCELLED = sorted(p.stem for p in WORKFLOWS.glob("*.yml") if "pull_request" in _load(p.stem)["on"]
                   and p.stem not in NO_GROUP)


@pytest.mark.parametrize("name", CANCELLED)
def test_only_an_older_head_of_the_same_pull_request_is_cancelled(name):
    """A new workflow that a pull request starts needs this group too, and a line in obsolete_runs.PER_PR."""
    data = _load(name)
    # The line's runs of the four short workflows all finish; of the long one, the run in progress does.
    line = "" if name == "canonical-ci" else f"github.head_ref != '{obsolete.LINE}' && "
    assert data.get("concurrency", {}).get("group") == \
        name + "-${{ github.event_name == 'pull_request' && " + line + "github.ref || github.run_id }}"
    assert not [job for job, spec in data["jobs"].items() if "concurrency" in spec]
    assert "types" not in (data["on"]["pull_request"] or {}), "opened, synchronize, reopened: no body edits"
    # github.head_ref is empty for a push or a dispatch, and such a run is alone in its group.
    kept = "${{ github.head_ref != '" + obsolete.LINE + "' }}" if name == "canonical-ci" else True
    assert data["concurrency"]["cancel-in-progress"] == kept


@pytest.mark.parametrize("name", NO_GROUP)
def test_the_receipt_and_the_close_check_are_never_cancelled_by_another_run(name):
    data = _load(name)
    assert "concurrency" not in data and not [j for j in data["jobs"].values() if "concurrency" in j]


def test_the_listing_covers_every_workflow_that_runs_on_a_push_to_a_pull_request():
    assert set(obsolete.PER_PR) == {f".github/workflows/{n}.yml" for n in [*CANCELLED, "collaboration-receipt"]}
    assert len(CANCELLED) >= 4


def test_job_1_runs_every_test_outside_this_folder_and_its_failure_counts():
    data = _load("canonical-ci")
    job = data["jobs"]["tests"]
    [step] = [s for s in job["steps"] if s.get("run") == "python -m pytest -q --ignore=tests/unit"]
    assert set(step) == {"name", "run"}, "no condition, no continue-on-error, no environment of its own"
    assert not {"if", "needs", "continue-on-error"} & set(job)
    assert not [scope for scope in (data, job) if {"PYTEST_ADDOPTS", "PYTEST_PLUGINS"} & set(scope.get("env") or {})]
    assert not [s for s in job["steps"] if "PYTEST_" in s.get("run", "")], "nor through $GITHUB_ENV"


OURS = "o/r"


def run(number, branch="b1", sha="new", **extra):
    return {"id": number, "name": "Canonical CI", "path": ".github/workflows/canonical-ci.yml", "event": "pull_request",
            "status": "queued", "head_branch": branch, "head_sha": sha, "head_repository": {"full_name": OURS}, **extra}


def pr(branch="b1", sha="new", repo=OURS):
    return {"head": {"ref": branch, "sha": sha, "repo": repo and {"full_name": repo}}}


@pytest.mark.parametrize("why, item, prs", [
    ("replaced", run(1, sha="old"), [pr()]),
    ("replaced", run(1, sha="old", status="in_progress"), [pr()]),
    ("closed", run(1), []),
    ("closed", run(1), [pr("other")]),
    ("closed", run(1), [pr(repo="fork/r")]),                         # the same branch name in a fork is another branch
    ("closed", run(1), [pr(repo=None)]),
    (None, run(1), [pr()]),
    (None, run(1, sha="old"), [pr(), pr(sha="old")]),                # one branch, two PRs, one still at the old head
    (None, run(1, sha="old", event="push"), [pr()]),
    (None, run(1, sha="old", event="workflow_dispatch"), [pr()]),
    (None, run(1, sha="old", status="completed"), [pr()]),
    (None, run(1, sha="old", path=".github/workflows/pr-close-extraction.yml"), []),      # it runs after a close
    (None, run(1, sha="old", branch=obsolete.LINE), []),
    (None, run(1, sha="old", head_repository=None), []),             # the fork is gone: unclear, so left running
])
def test_a_run_is_obsolete_only_when_no_open_pr_is_at_its_commit(why, item, prs):
    assert obsolete.why_obsolete(item, prs) == why


class GitHub:
    """The runs and PRs as they are when each request is made; ``before(path)`` may change them first."""

    def __init__(self, monkeypatch, runs, prs, before=lambda hub, path: None):
        self.runs, self.prs, self.before, self.asked, self.cancelled, self.refuse = runs, prs, before, [], [], set()
        monkeypatch.setattr(obsolete, "api", self.api)

    def api(self, path, *flags):
        self.before(self, path)
        self.asked.append(path)
        if "/cancel" in path:
            number = int(path.split("/")[-2])
            if number in self.refuse:
                raise obsolete.Unread("HTTP 403")
            assert flags == ("-X", "POST")
            return self.cancelled.append(number)
        assert not flags
        if "/actions/runs?" in path:
            status, page = path.split("status=")[1].split("&")[0], int(path.rsplit("page=", 1)[1])
            rows = [r for r in self.runs if r["status"] == status]
            return {"workflow_runs": copy.deepcopy(rows[(page - 1) * 100:page * 100])}
        if "/pulls?" in path:
            branch = unquote(path.split("&head=")[1].split("&")[0].split(":", 1)[1]) if "&head=" in path else None
            return [p for p in self.prs if branch in (None, p["head"]["ref"])]
        return copy.deepcopy(next(r for r in self.runs if r["id"] == int(path.rsplit("/", 1)[1])))


def test_listing_cancels_nothing_and_reads_every_page(monkeypatch, capsys):
    hub = GitHub(monkeypatch, [run(n, sha="old") for n in range(1, 131)] + [run(200)], [pr()])
    assert obsolete.main(["--repo", OURS]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 131 and json.loads(lines[-1]) == {
        "obsolete": 130, "by_reason": {"replaced": 130}, "by_status": {"queued": 130}, "refused": 0}
    assert hub.cancelled == [] and "/pulls?" in hub.asked[-1], "the PRs are read after the runs"


def test_cancel_takes_only_the_obsolete_runs(monkeypatch, capsys):
    hub = GitHub(monkeypatch, [run(1, sha="old"), run(2), run(3, branch="gone"), run(4, "b9", event="push")], [pr()])
    assert obsolete.main(["--repo", OURS, "--cancel"]) == 0
    assert hub.cancelled == [1, 3] and capsys.readouterr().out.count(" cancelled\n") == 2


def test_a_branch_name_with_url_characters_still_finds_its_pull_request(monkeypatch, capsys):
    name = "fix/a&b#c+d"

    def before(hub, path):
        if path.endswith("/actions/runs/3"):
            hub.prs = [pr(name)]             # reopened after the list was read
    hub = GitHub(monkeypatch, [run(3, branch=name)], [], before)
    assert obsolete.main(["--repo", OURS, "--cancel"]) == 0
    assert hub.cancelled == [] and "left: it changed" in capsys.readouterr().out


@pytest.mark.parametrize("change", ["reopened", "finished"])
def test_a_run_that_changed_since_the_list_was_read_is_left_running(monkeypatch, capsys, change):
    def before(hub, path):
        if path.endswith("/actions/runs/3"):
            if change == "reopened":
                hub.prs = [pr("gone")]
            else:
                hub.runs[0]["status"] = "completed"
    hub = GitHub(monkeypatch, [run(3, branch="gone")], [], before)
    assert obsolete.main(["--repo", OURS, "--cancel"]) == 0
    assert hub.cancelled == [] and "left: it changed" in capsys.readouterr().out


def test_a_refused_cancel_is_reported_and_does_not_stop_the_rest(monkeypatch, capsys):
    hub = GitHub(monkeypatch, [run(1, sha="old"), run(2, sha="old")], [pr()])
    hub.refuse = {1}
    assert obsolete.main(["--repo", OURS, "--cancel"]) == 1
    out = capsys.readouterr().out
    assert hub.cancelled == [2] and "not cancelled: HTTP 403" in out and '"refused": 1' in out


def test_an_unreadable_github_is_an_error_not_an_empty_list(monkeypatch, capsys):
    def fail(*_, **__):
        raise obsolete.Unread("HTTP 502")
    monkeypatch.setattr(obsolete, "api", fail)
    assert obsolete.main([]) == 1
    printed = capsys.readouterr()
    assert printed.out == "" and "could not read GitHub: HTTP 502" in printed.err


def test_a_failed_command_is_raised_with_its_reason(monkeypatch):
    class Done:
        returncode, stdout, stderr = 1, "", "gh: Not Found (HTTP 404)"
    monkeypatch.setattr(obsolete.subprocess, "run", lambda *a, **k: Done)
    with pytest.raises(obsolete.Unread, match="HTTP 404"):
        obsolete.api("repos/o/r")
