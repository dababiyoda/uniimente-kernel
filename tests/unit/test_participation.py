"""Admission before edits (scripts/participation.py): the serialized decision, the hook, resume and handoff.

Each test replays issue comments offline. These cases are the adversarial cases that trial 3 predeclares:
simultaneous conflicting claims, incomplete data, stale resume, a revoked holder, and an unacknowledged handoff.
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import participation as P  # noqa: E402

REPO = P.REPO
A, B, C = "session_01AAAAAAAAAAAAAAAAAAAAAA", "session_01BBBBBBBBBBBBBBBBBBBBBB", "session_01CCCCCCCCCCCCCCCCCCCCCC"


def checkin(cid, session, task, exclusive, shared="", depends="nothing", accepts="", heading="work"):
    lines = [P.CHECKIN, f"## Check-in: {heading}", f"- Session: {session} (test)", f"- Task: {task}",
             f"- Concern (exclusive): {exclusive}"]
    if shared:
        lines.append(f"- Concern (shared): {shared}")
    lines.append(f"- Depends on: {depends}")
    if accepts:
        lines.append(f"- Accepts handoff: {accepts}")
    return {"id": cid, "body": "\n".join(lines), "created_at": "2026-11-22T15:00:00Z",
            "html_url": f"https://github.com/{REPO}/issues/500#issuecomment-{cid}", "user": {"login": "x"}}


def other(cid, marker, *lines):
    return {"id": cid, "body": "\n".join([marker, *lines]), "created_at": "2026-11-22T15:00:00Z",
            "html_url": f"https://github.com/{REPO}/issues/500#issuecomment-{cid}", "user": {"login": "x"}}


def source(task_comments, index_comments=(), extra=None):
    data = {f"{REPO}#500": list(task_comments), f"{REPO}#96": list(index_comments)}
    data.update(extra or {})
    return P.Source(data)


@pytest.fixture()
def repo(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "AGENTS.md").write_text("guide\n")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "a.py").write_text("x\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "i"],
                   check=True)
    return tmp_path


def edit(path, cwd):
    return P.gate({"tool_name": "Edit", "tool_input": {"file_path": str(path)}, "cwd": str(cwd)})


def bash(command, cwd):
    return P.gate({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd)})


# ---------------------------------------------------------------- root cause 1: participation before the first edit

def test_an_edit_in_a_worktree_without_admission_is_denied_and_one_outside_git_is_not(repo, tmp_path_factory):
    ok, why = edit(repo / "scripts" / "a.py", repo)
    assert not ok and "No admission" in why
    outside = tmp_path_factory.mktemp("scratch") / "note.md"
    assert edit(outside, outside.parent)[0]


def test_admission_then_allows_edits_inside_the_claim_and_denies_edits_outside(repo):
    P.admit((REPO, 500), 1000001, source([checkin(1000001, A, "T-1/a", "`scripts/`")]), cwd=str(repo))
    assert edit(repo / "scripts" / "a.py", repo)[0]
    assert edit(repo / "scripts" / "new.py", repo)[0]            # a new file inside a claimed directory
    ok, why = edit(repo / "AGENTS.md", repo)
    assert not ok and "outside claim" in why


def test_commit_and_push_are_withheld_until_admission_but_other_shell_commands_are_not(repo):
    assert not bash("git commit -m x", repo)[0]
    assert not bash("cd . && git -c core.x=1 push origin HEAD", repo)[0]
    assert bash("ls && git status && python scripts/participation.py admit --issue 500 --claim 1", repo)[0]
    P.admit((REPO, 500), 1000001, source([checkin(1000001, A, "T-1/a", "`scripts/`")]), cwd=str(repo))
    assert bash("git commit -m x", repo)[0]


def test_a_github_write_tool_is_withheld_until_admission(repo):
    event = {"tool_name": "mcp__github__push_files", "tool_input": {}, "cwd": str(repo)}
    assert not P.gate(event)[0]
    P.admit((REPO, 500), 1000001, source([checkin(1000001, A, "T-1/a", "`scripts/`")]), cwd=str(repo))
    assert P.gate(event)[0]
    assert P.gate({"tool_name": "mcp__github__issue_read", "tool_input": {}, "cwd": str(repo)})[0]


# Independent review R2 of #347 (session_01Wy6qJuxKgeiYK3xXXAE6QD): spellings that passed, text that was denied,
# the REST route cloud sessions use for GitHub writes, and a gate that failed open on a crash.
GATED = ["git --no-pager commit -m x", "/usr/bin/git push origin HEAD", "git --git-dir=.git --work-tree=. commit -m x",
         'bash -c "git push"', "eval 'git commit -m x'",
         "gh api -X PUT repos/o/r/contents/x.md -f message=m", "gh api repos/o/r/pulls -f head=a -f base=b",
         "gh api -X PATCH repos/o/r/pulls/362 --input body.json", "gh api repos/o/r/git/refs -f ref=refs/heads/x"]
NOT_GATED = ["cat > /tmp/b.md <<'EOF'\nthen git push and git commit\nEOF", 'echo "then git push"',
             "grep 'git commit' log.txt", "git log --oneline", "gh api repos/o/r/pulls/3",
             "gh api repos/o/r/issues/96/comments -F body=@checkin.md", "gh api repos/o/r/pulls/347/reviews -f body=x",
             "gh api -X GET search/code -f q=x"]


@pytest.mark.parametrize("command", GATED)
def test_review_r2_spellings_and_rest_writes_are_withheld_until_admission(repo, command):
    assert not bash(command, repo)[0], command
    P.admit((REPO, 500), 1000001, source([checkin(1000001, A, "T-1/a", "`scripts/`")]), cwd=str(repo))
    assert bash(command, repo)[0], command


@pytest.mark.parametrize("command", NOT_GATED)
def test_review_r2_text_and_reads_are_not_withheld(repo, command):
    assert bash(command, repo)[0], command


def test_a_crash_in_the_gate_blocks_instead_of_letting_the_tool_run(monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO(json.dumps({"tool_name": "Bash", "tool_input": {}})))
    monkeypatch.setattr(P, "gate", lambda event: 1 / 0)
    assert P.hook_main() == 2
    assert "internal error" in capsys.readouterr().err


def test_unreadable_hook_input_blocks(monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO("not json"))
    assert P.hook_main() == 2


# ---------------------------------------------------------------- simultaneous conflicting claims

def test_of_two_conflicting_exclusive_claims_the_one_github_numbered_first_is_admitted_on_both_sides(repo):
    comments = [checkin(1000002, B, "T-2/b", "`scripts/a.py`"), checkin(1000001, A, "T-1/a", "`scripts/`")]
    first = P.admit((REPO, 500), 1000001, source(comments), cwd=str(repo), write=False)
    assert first["later_conflicts"][0]["claim"] == 1000002
    with pytest.raises(P.Refused, match="held by session_01AAAA"):
        P.admit((REPO, 500), 1000002, source(comments), cwd=str(repo), write=False)


def test_claims_on_unrelated_concerns_are_both_admitted(repo):
    comments = [checkin(1000001, A, "T-1/a", "`scripts/a.py`"), checkin(1000002, B, "T-2/b", "`docs/b.md`")]
    for cid in (1000001, 1000002):
        assert P.admit((REPO, 500), cid, source(comments), cwd=str(repo), write=False)["later_conflicts"] == []


def test_shared_concerns_never_conflict_and_a_path_prefix_is_not_a_name_prefix(repo):
    comments = [checkin(1000001, A, "T-1/a", "`scripts/a`", shared="`AGENTS.md`"),
                checkin(1000002, B, "T-2/b", "`scripts/ab.py`", shared="`AGENTS.md`")]
    assert P.admit((REPO, 500), 1000002, source(comments), cwd=str(repo), write=False)


def test_a_conflicting_claim_on_another_task_issue_named_in_the_index_is_found(repo):
    index = [other(9000001, P.INDEX, "- Task record: #501", "- Task: T-1")]
    extra = {f"{REPO}#501": [checkin(1000001, A, "T-1/a", "`scripts/`")]}
    with pytest.raises(P.Refused, match="claim 1000001"):
        P.admit((REPO, 500), 1000002, source([checkin(1000002, B, "T-2/b", "`scripts/a.py`")], index, extra),
                cwd=str(repo), write=False)


def test_a_claim_that_names_no_session_holds_nothing_and_is_reported(repo):
    bad = checkin(1000001, A, "T-1/a", "`scripts/`", heading="handoff of the parser")   # the map's rule: nobody
    comments = [bad, checkin(1000002, B, "T-2/b", "`scripts/a.py`")]
    with pytest.raises(P.Refused, match="names no session .handoff"):
        P.admit((REPO, 500), 1000001, source(comments), cwd=str(repo), write=False)
    rec = P.admit((REPO, 500), 1000002, source(comments), cwd=str(repo), write=False)
    assert rec["unresolved_overlaps"][0]["claim"] == 1000001


# ---------------------------------------------------------------- incomplete data is never "clear"

def test_an_unreadable_index_or_task_record_refuses_admission_and_status_says_incomplete(repo):
    src = P.Source({f"{REPO}#500": [checkin(1000001, A, "T-1/a", "`scripts/`")]})          # #96 missing
    with pytest.raises(P.Refused, match="incomplete"):
        P.admit((REPO, 500), 1000001, src, cwd=str(repo), write=False)
    answer = P.status((REPO, 500), P.Source({f"{REPO}#500": []}), "T-1", [])
    assert answer["coverage"] == "incomplete" and answer["claims"] == []


def test_a_truncated_read_is_incomplete(monkeypatch):
    monkeypatch.setattr(P, "MAX_PAGES", 2)
    monkeypatch.setattr(P, "_get_obj", lambda path: ({"comments": 2 * P.PAGE}, "fake"))   # hermetic since round 3
    monkeypatch.setattr(P, "_get", lambda path: ([{"id": 1, "body": ""}] * P.PAGE, "fake"))
    with pytest.raises(P.Refused, match="truncated"):
        P.Source().comments(REPO, 500)


# ---------------------------------------------------------------- release, handoff and a revoked former holder

def test_a_released_claim_cannot_be_revived_and_frees_its_concern(repo):
    comments = [checkin(1000001, A, "T-1/a", "`scripts/`"), checkin(1000002, B, "T-2/b", "`scripts/a.py`"),
                other(1000003, P.RELEASE, "- Claim: 1000001", f"- Session: {A}")]
    with pytest.raises(P.Refused, match="released"):
        P.admit((REPO, 500), 1000001, source(comments), cwd=str(repo), write=False)
    assert P.admit((REPO, 500), 1000002, source(comments), cwd=str(repo), write=False)


def test_a_release_by_another_session_releases_nothing(repo):
    comments = [checkin(1000001, A, "T-1/a", "`scripts/`"), other(1000002, P.RELEASE, "- Claim: 1000001",
                                                                 f"- Session: {B}")]
    assert P.admit((REPO, 500), 1000001, source(comments), cwd=str(repo), write=False)


def test_an_accepted_handoff_moves_the_claim_and_its_place_and_the_former_holder_cannot_resume_it(repo):
    comments = [checkin(1000001, A, "T-1/a", "`scripts/`"),
                checkin(1000002, C, "T-3/c", "`scripts/a.py`"),                  # posted after A, before B
                other(1000003, P.HANDOFF, "- Claim: 1000001", f"- From: {A}", f"- To: {B}"),
                checkin(1000004, B, "T-1/a", "`scripts/`", accepts="1000003")]
    rec = P.admit((REPO, 500), 1000004, source(comments), cwd=str(repo), write=False)
    assert rec["order"] == 1000001                                               # inherits A's place, ahead of C
    with pytest.raises(P.Refused, match="transferred"):
        P.admit((REPO, 500), 1000001, source(comments), cwd=str(repo), write=False)
    with pytest.raises(P.Refused, match="held by session_01BBBB"):
        P.admit((REPO, 500), 1000002, source(comments), cwd=str(repo), write=False)


def test_an_unaccepted_handoff_stays_pending_and_the_receiver_waits(repo):
    comments = [checkin(1000001, A, "T-1/a", "`scripts/`"),
                other(1000002, P.HANDOFF, "- Claim: 1000001", f"- From: {A}", f"- To: {B}"),
                checkin(1000003, B, "T-1/a", "`scripts/`")]                      # no Accepts handoff line
    with pytest.raises(P.Refused, match="held by session_01AAAA"):
        P.admit((REPO, 500), 1000003, source(comments), cwd=str(repo), write=False)


def test_a_handoff_accepted_by_someone_else_than_its_receiver_moves_nothing(repo):
    comments = [checkin(1000001, A, "T-1/a", "`scripts/`"),
                other(1000002, P.HANDOFF, "- Claim: 1000001", f"- From: {A}", f"- To: {B}"),
                checkin(1000003, C, "T-1/a", "`scripts/`", accepts="1000002")]
    with pytest.raises(P.Refused, match="held by session_01AAAA"):
        P.admit((REPO, 500), 1000003, source(comments), cwd=str(repo), write=False)


def test_check_after_a_transfer_revokes_the_local_admission(repo, monkeypatch):
    first = [checkin(1000001, A, "T-1/a", "`scripts/`")]
    P.admit((REPO, 500), 1000001, source(first), cwd=str(repo))
    later = first + [other(1000002, P.HANDOFF, "- Claim: 1000001", f"- From: {A}", f"- To: {B}"),
                     checkin(1000003, B, "T-1/a", "`scripts/`", accepts="1000002")]
    path = repo / "replay.json"
    path.write_text(json.dumps({f"{REPO}#500": later, f"{REPO}#96": []}))
    monkeypatch.chdir(repo)
    assert P.main(["check", "--comments-json", str(path)]) == 1
    ok, why = edit(repo / "scripts" / "a.py", repo)
    assert not ok and "refresh" in why


# ---------------------------------------------------------------- stale resume and refresh before publication

def test_a_resumed_session_must_refresh_before_its_next_edit(repo, monkeypatch):
    comments = [checkin(1000001, A, "T-1/a", "`scripts/`")]
    P.admit((REPO, 500), 1000001, source(comments), cwd=str(repo))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    monkeypatch.setattr(sys, "stdin", __import__("io").StringIO("{}"))
    assert P.resume_main() == 0
    assert not edit(repo / "scripts" / "a.py", repo)[0]
    path = repo / "replay.json"
    path.write_text(json.dumps({f"{REPO}#500": comments, f"{REPO}#96": []}))
    monkeypatch.chdir(repo)
    assert P.main(["check", "--comments-json", str(path)]) == 0
    assert edit(repo / "scripts" / "a.py", repo)[0]


def test_a_push_needs_a_check_newer_than_the_freshness_window(repo, monkeypatch):
    P.admit((REPO, 500), 1000001, source([checkin(1000001, A, "T-1/a", "`scripts/`")]), cwd=str(repo))
    assert bash("git push", repo)[0]
    later = P.now() + timedelta(minutes=P.FRESH_MINUTES + 1)
    monkeypatch.setattr(P, "now", lambda: later)
    ok, why = bash("git push", repo)
    assert not ok and "Refresh before publishing" in why
    assert bash("git commit -m x", repo)[0]                                      # committing is not publishing


def test_each_worktree_needs_its_own_admission(repo, tmp_path_factory):
    P.admit((REPO, 500), 1000001, source([checkin(1000001, A, "T-1/a", "`scripts/`")]), cwd=str(repo))
    second = tmp_path_factory.mktemp("wt") / "w2"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", str(second)], check=True)
    assert not edit(second / "scripts" / "a.py", second)[0]


# ---------------------------------------------------------------- root causes 2, 4 and 5: matching and dependencies

def test_status_matches_by_task_subtask_concern_and_dependency_with_counts():
    comments = [checkin(1000001, A, "T-1/a", "`scripts/a.py`"), checkin(1000002, B, "T-2/b", "`docs/`",
                                                                     depends="T-1/a at abc123"),
                checkin(1000003, C, "T-3/c", "`greg/`")]
    answer = P.status((REPO, 500), source(comments), "T-1/a", ["docs/x.md"])
    by_claim = {c["claim"]: c["matched"] for c in answer["claims"]}
    assert by_claim[1000001] == ["same parent task and subtask"]
    assert "depends on this task" in by_claim[1000002] and "concern docs" in by_claim[1000002]
    assert 1000003 not in by_claim
    assert answer["coverage"] == "complete" and answer["counts"]["matched"] == 2


def test_a_dependency_is_pending_until_the_producer_acknowledges_it_and_both_sides_see_it(repo):
    producer = checkin(1000001, A, "T-1/a", "`scripts/a.py`")
    dependent = checkin(1000002, B, "T-2/b", "`docs/`", depends="T-1/a provisional: parse() returns a dict")
    rec = P.admit((REPO, 500), 1000002, source([producer, dependent]), cwd=str(repo), write=False)
    assert rec["dependencies"]["depends_on"][0]["state"] == "pending"
    seen = P.admit((REPO, 500), 1000001, source([producer, dependent]), cwd=str(repo), write=False)
    assert seen["dependencies"]["dependents"] == [{"claim": 1000002, "session": B, "task": "T-2/b",
                                                   "acknowledged": False}]
    ack = other(1000003, P.ACK, "- Dependency of: 1000002", "- Contract: parse() returns a dict", f"- Session: {A}")
    rec = P.admit((REPO, 500), 1000002, source([producer, dependent, ack]), cwd=str(repo), write=False)
    assert rec["dependencies"]["depends_on"][0] == {"depends_on": "T-1/a", "producers": [1000001],
                                                    "state": "acknowledged",
                                                    "contract": "parse() returns a dict"}


def test_an_acknowledgment_from_someone_other_than_the_producer_does_not_count(repo):
    producer = checkin(1000001, A, "T-1/a", "`scripts/a.py`")
    dependent = checkin(1000002, B, "T-2/b", "`docs/`", depends="T-1/a")
    ack = other(1000003, P.ACK, "- Dependency of: 1000002", "- Contract: x", f"- Session: {C}")
    rec = P.admit((REPO, 500), 1000002, source([producer, dependent, ack]), cwd=str(repo), write=False)
    assert rec["dependencies"]["depends_on"][0]["state"] == "pending"


# ---------------------------------------------------------------- contribution acceptance (unsupported clients)

def test_contribution_check_passes_only_for_the_claims_own_active_session():
    comments = [checkin(1000001, A, "T-1/a", "`scripts/`")]
    ref = f"https://github.com/{REPO}/issues/500#issuecomment-1000001"
    assert P.contribution(ref, A, source(comments))["result"] == "pass"
    assert P.contribution(ref, B, source(comments))["result"] == "fail"
    assert P.contribution(ref, A, P.Source({}))["result"] == "not_run"
    assert P.contribution("https://example.com/x", A, source(comments))["result"] == "fail"


def test_the_committed_hook_settings_match_the_gate(tmp_path):
    settings = json.loads((Path(__file__).resolve().parents[2] / ".claude" / "settings.json").read_text())
    pre = settings["hooks"]["PreToolUse"]
    hooks = [h for entry in pre for h in entry["hooks"]]
    assert all(h.get("onFailure") == "block" and "participation.py" in h["command"] and h["command"].endswith(" hook")
               for h in hooks)
    matchers = " ".join(entry["matcher"] for entry in pre)
    for tool in ("Edit", "Write", "MultiEdit", "NotebookEdit", "Bash", "mcp__github__push_files"):
        assert tool in matchers
    resume = settings["hooks"]["SessionStart"][0]
    assert resume["matcher"] == "resume|compact" and resume["hooks"][0]["command"].endswith(" resume")


def test_a_handoff_from_someone_other_than_the_holder_moves_nothing(repo):
    comments = [checkin(1000001, A, "T-1/a", "`scripts/`"),
                other(1000002, P.HANDOFF, "- Claim: 1000001", f"- From: {C}", f"- To: {B}"),
                checkin(1000003, B, "T-1/a", "`scripts/`", accepts="1000002")]
    with pytest.raises(P.Refused, match="held by session_01AAAA"):
        P.admit((REPO, 500), 1000003, source(comments), cwd=str(repo), write=False)
    assert P.admit((REPO, 500), 1000001, source(comments), cwd=str(repo), write=False)


# ---------------------------------------------------------------- trial 3, round 1: the released-claim receipt defect

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "participation" / "issue346-trial3-round1.json"
T3A = "session_01Kucyfjt8XHfrtVsjVHMCLu"
REF = f"https://github.com/{REPO}/issues/346#issuecomment-"
WORK = ["docs/collaboration/PARTICIPATION.md", "docs/collaboration/INDEX.md"]


def replay():
    return P.Source(json.loads(FIXTURE.read_text()))


def test_the_trial_receipt_cites_authority_that_held_when_its_work_was_committed():
    """#348 cites claim 7080533127, released at 14:30:44 after its commit at 14:29:26 (the real #346 record).
    Before this fix the check failed it; it now passes as historical authority, kept apart from a current one."""
    out = P.contribution(REF + "7080533127", T3A, replay(), WORK, "2026-11-22T14:29:26Z")
    assert out["result"] == "pass" and out["assurance"] == "admitted-historical"
    assert out["lineage"][0] == {"claim": 7080533127, "state": "released", "created_at": "2026-11-22T14:25:26Z",
                                 "ended_at": "2026-11-22T14:30:44Z", "ended_by": 7080598136}
    assert [o["claim"] for o in out["lineage"]] == [7080533127, 7080595521]
    assert out["holders_now"]["docs/collaboration/INDEX.md"] == ["session_01Kucyfjwzh7cBh5aQbGwEYe"]


def test_a_released_claim_still_admits_nothing_now(repo):
    with pytest.raises(P.Refused, match="released"):
        P.admit(("dababiyoda/uniimente-kernel", 346), 7080533127, replay(), cwd=str(repo), write=False)


def test_work_committed_after_the_claim_ended_or_without_a_time_shows_no_authority():
    late = P.contribution(REF + "7080533127", T3A, replay(), WORK, "2026-11-22T14:31:00Z")
    assert late["result"] == "fail" and late["assurance"] == "none"
    untimed = P.contribution(REF + "7080533127", T3A, replay(), WORK, None)
    assert untimed["result"] == "fail"


def test_a_file_the_lineage_no_longer_covered_fails_even_while_another_claim_is_active():
    out = P.contribution(REF + "7080595521", T3A, replay(), WORK, "2026-11-22T14:35:00Z")
    assert out["result"] == "fail"
    assert out["uncovered"] == [{"file": "docs/collaboration/INDEX.md", "committed_at": "2026-11-22T14:35:00Z"}]


def test_a_receipt_repointed_at_the_narrowed_claim_still_finds_the_authority_of_its_predecessor():
    """T3-A repointed #348's receipt at its narrowed claim 7080595521, posted after the commit. The lineage
    (same session, same task and subtask) still shows the original claim covering both files at 14:29:26."""
    out = P.contribution(REF + "7080595521", T3A, replay(), WORK, "2026-11-22T14:29:26Z")
    assert out["result"] == "pass" and out["assurance"] == "admitted-historical"
    assert out["covered_by"] == {f: 7080533127 for f in WORK}


def test_another_sessions_claim_on_the_same_task_is_not_lineage():
    out = P.contribution(REF + "7080539656", T3A, replay(), WORK[1:], "2026-11-22T14:35:00Z")
    assert out["result"] == "fail" and "not session_01Kucyfjt8" in out["reason"]


def test_the_current_claim_covering_its_files_is_current_assurance():
    out = P.contribution(REF + "7080595521", T3A, replay(), WORK[:1], "2026-11-22T14:35:00Z")
    assert out["result"] == "pass" and out["assurance"] == "admitted-current"


def test_a_legacy_check_in_is_declared_coordination_not_admission():
    legacy = {"id": 6000001, "created_at": "2026-11-01T00:00:00Z", "user": {"login": "x"},
              "html_url": f"https://github.com/{REPO}/issues/96#issuecomment-6000001",
              "body": "\n".join([P.CHECKIN, "## Check-in: old work", f"- Session: {A} (test)",
                                 "- Files / interfaces: `scripts/a.py`"])}
    out = P.contribution(f"https://github.com/{REPO}/issues/96#issuecomment-6000001", A,
                         P.Source({f"{REPO}#96": [legacy]}), ["scripts/a.py"], "2026-11-02T00:00:00Z")
    assert out["result"] == "pass" and out["assurance"] == "legacy-declared"


def test_pr_contribution_judges_each_commit_and_leaves_a_stacked_dependency_to_its_own_pr(monkeypatch):
    # The PR's repository was the placeholder "r" until round 3; a claim must now be in the PR's repository.
    receipt = {"version": 2, "coordination": {"task_ref": REF + "7080533127", "session_id": T3A}}
    body = "x\n<!-- uniimente:receipt -->\n```json\n" + json.dumps(receipt) + "\n```\n<!-- /uniimente:receipt -->\n"
    objects = {f"repos/{REPO}/pulls/348": {"body": body, "head": {"sha": "bbb"}, "base": {"ref": "cand"}},
               f"repos/{REPO}/commits/bbb": {"parents": [{}], "commit": {"committer": {"date": "2026-11-22T14:29:26Z"}},
                                       "files": [{"filename": f} for f in WORK]}}
    lists = {f"repos/{REPO}/pulls/348/commits?per_page=100": [{"sha": "aaa"}, {"sha": "bbb"}],
             f"repos/{REPO}/pulls?state=open&base=cand&per_page=100": [{"number": 340, "head": {"sha": "aaa"}}]}
    monkeypatch.setattr(P, "_get_obj", lambda path: (objects.get(path), "fake"))
    monkeypatch.setattr(P, "_get", lambda path: (lists.get(path), "fake"))
    out = P.pr_contribution(REPO, 348, replay())
    assert out["result"] == "pass" and out["assurance"] == "admitted-historical"
    assert out["attributed_to"] == {"aaa": 340}
    monkeypatch.setattr(P, "_get", lambda path: (None, "fake"))
    assert P.pr_contribution(REPO, 348, replay())["result"] == "not_run"


# ---------------------------------------------------------------- maintainer recovery of a stale claim

def stale_claim(cid, session, recheck):
    c = checkin(cid, session, "T-1/a", "`scripts/`")
    c["body"] += f"\n- Recheck (UTC): {recheck}"
    return c


def recovery(cid, claim, session, at):
    r = other(cid, P.RECOVERY, f"- Claim: {claim}", f"- Session: {session}")
    r["created_at"] = at
    return r


@pytest.fixture()
def maintainer(monkeypatch):
    monkeypatch.setattr(P, "_maintainers", lambda: {C})


def test_a_listed_maintainer_ends_a_stale_claim_and_admits_nobody(repo, maintainer):
    comments = [stale_claim(1000001, A, "2026-11-22T16:00:00Z"),
                recovery(1000002, 1000001, C, "2026-11-23T16:00:01Z"),
                checkin(1000003, B, "T-2/b", "`scripts/a.py`")]
    claims = P.resolve([P.parse(x, "r#500") for x in comments])
    assert claims[1000001]["state"] == "recovered"
    with pytest.raises(P.Refused, match="recovered"):
        P.admit((REPO, 500), 1000001, source(comments), cwd=str(repo), write=False)
    assert P.admit((REPO, 500), 1000003, source(comments), cwd=str(repo), write=False)   # B claims it anew


def test_recovery_needs_a_listed_maintainer_and_a_stale_claim(repo, maintainer):
    early = [stale_claim(1000001, A, "2026-11-23T12:00:00Z"), recovery(1000002, 1000001, C, "2026-11-24T00:00:00Z")]
    assert P.resolve([P.parse(x, "r#500") for x in early])[1000001]["state"] == "active"      # within the grace
    norecheck = [checkin(1000001, A, "T-1/a", "`scripts/`"), recovery(1000002, 1000001, C, "2026-12-30T00:00:00Z")]
    assert P.resolve([P.parse(x, "r#500") for x in norecheck])[1000001]["state"] == "active"
    imposter = [stale_claim(1000001, A, "2026-11-22T16:00:00Z"), recovery(1000002, 1000001, B, "2026-11-24T01:00:00Z")]
    assert P.resolve([P.parse(x, "r#500") for x in imposter])[1000001]["state"] == "active"


def test_work_done_before_a_recovery_keeps_its_historical_evidence(maintainer):
    comments = [stale_claim(1000001, A, "2026-11-22T16:00:00Z"), recovery(1000002, 1000001, C, "2026-11-23T16:00:01Z")]
    ref = f"https://github.com/{REPO}/issues/500#issuecomment-1000001"
    out = P.contribution(ref, A, source(comments), ["scripts/a.py"], "2026-11-22T16:30:00Z")
    assert out["result"] == "pass" and out["assurance"] == "admitted-historical"


@pytest.mark.parametrize("record", ["{}", "[]", '{"claim": "x"}', "not json"])
def test_a_malformed_admission_record_denies_with_a_reason_and_never_crashes(repo, record):
    """Found by trial 3, round 2 worker W1: a record without `claim` crashed the hook (exit 1, not a denial)."""
    gitdir = Path(subprocess.run(["git", "-C", str(repo), "rev-parse", "--absolute-git-dir"], capture_output=True,
                                 text=True, check=True).stdout.strip())
    P.record_path(gitdir).parent.mkdir(parents=True, exist_ok=True)
    P.record_path(gitdir).write_text(record)
    ok, why = edit(repo / "scripts" / "a.py", repo)
    assert not ok and ("malformed" in why or "No admission" in why)
    ok, why = bash("git push", repo)
    assert not ok


def test_a_commit_is_judged_in_the_worktree_it_targets_not_the_shells_cwd(repo, tmp_path_factory):
    """Found by trial 3, round 2 worker W1: `cd <admitted worktree> && git commit` was denied by the shell's cwd."""
    elsewhere = tmp_path_factory.mktemp("unadmitted")
    subprocess.run(["git", "init", "-q", str(elsewhere)], check=True)
    P.admit((REPO, 500), 1000001, source([checkin(1000001, A, "T-1/a", "`scripts/`")]), cwd=str(repo))
    assert bash(f"cd {repo} && git commit -m x", elsewhere)[0]
    assert bash(f"git -C {repo} push", elsewhere)[0]
    assert not bash(f"cd {repo} && cd {elsewhere} && git commit -m x", repo)[0]
    assert not bash(f"git -C {elsewhere} commit -m x", repo)[0]


ROUND2 = Path(__file__).resolve().parents[1] / "fixtures" / "participation" / "issue346-trial3-round2.json"


def test_a_handed_off_claim_authorizes_its_holders_commits_in_the_receivers_pr():
    """Trial 3, round 2: W2 (accepting check-in 7081945632) continued W1's branch, and PR #356 holds W1's
    commit 30f2414d (16:03:13, under W1's claim 7081742357, handed off by 7081777484). Before this fix the
    check found no claim of W2's lineage covering that commit."""
    src = P.Source(json.loads(ROUND2.read_text()))
    w2 = "session_01KucyfnQL2Z7WrrYbfrzNkh"
    out = P.contribution(REF + "7081945632", w2, src, changes=[
        ("2026-11-22T16:03:13Z", ["docs/collaboration/RECOVERY.md"]),
        ("2026-11-22T16:17:46Z", ["docs/collaboration/RECOVERY.md"])])
    assert out["result"] == "pass" and out["assurance"] == "admitted-historical"
    assert {o["claim"] for o in out["lineage"]} >= {7081742357, 7081945632}
    late = P.contribution(REF + "7081945632", w2, src, changes=[("2026-11-22T16:03:00Z", ["scripts/x.py"])])
    assert late["result"] == "fail"


def test_a_handoff_never_lets_the_former_holder_cite_the_receivers_claim():
    src = P.Source(json.loads(ROUND2.read_text()))
    out = P.contribution(REF + "7081945632", "session_01Kucyfnk1i211wFFZpETRgv", src,
                         ["docs/collaboration/RECOVERY.md"], "2026-11-22T16:20:00Z")
    assert out["result"] == "fail"


# ---------------------------------------------------------------- round-3 repairs (claim 7321461453)

def test_a_label_is_read_only_when_its_name_ends_at_the_colon():
    """Found by the round-2 review: with the colon optional, `- Task record:` read as Task, `- Tool:` as To and
    `- Claimed by:` as Claim, so a check-in, handoff or release could hold or move nothing."""
    claim = P.parse({"id": 1000001, "body": "\n".join([P.CHECKIN, f"- Session: {A}", "- Task record: #346",
                                                       "- Task: T-1/a", "- Concern (exclusive): `x/`"])}, f"{REPO}#500")
    assert (claim["task"], claim["subtask"]) == ("T-1", "a")
    handoff = P.parse({"id": 1000002, "body": "\n".join([P.HANDOFF, "- Claim: 1000001", "- Tool: none",
                                                         f"- From: {A}", f"- To: {B}"])}, f"{REPO}#500")
    assert handoff["to"] == B
    release = P.parse({"id": 1000003, "body": "\n".join([P.RELEASE, "- Claimed by: 9999999", "- Claim: 1000001",
                                                         f"- Session: {A}"])}, f"{REPO}#500")
    assert release["claims"] == [1000001]


def test_bold_and_star_forms_of_a_label_still_read_and_a_label_without_a_colon_does_not():
    for line in ("- **Task:** T-1/a", "- **Task**: T-1/a", "* Task: T-1/a", "  - Task:T-1/a"):
        item = P.parse({"id": 1000001, "body": f"{P.CHECKIN}\n- Session: {A}\n{line}\n"}, f"{REPO}#500")
        assert item["task"] == "T-1", line
    assert P.parse({"id": 1000001, "body": f"{P.CHECKIN}\n- Session: {A}\n- Task T-1/a\n"}, f"{REPO}#500")["task"] is None


INDEX96 = Path(__file__).resolve().parents[1] / "fixtures" / "participation" / "kernel96-index-lines.json"


def test_the_recorded_trial_comments_read_as_before_except_the_index_task_now_read():
    """Legacy compatibility: every comment of both recorded trial reads parses as it did under the old grammar,
    except index line 7080376669, whose `- Task record:` line had hidden its `- Task:` line."""
    rx = {n: getattr(P, n) for n in dir(P) if n.endswith("_RE") and n not in ("KEY_RE", "ID_RE", "ISSUE_RE")}
    old_label = r"^[ \t]*[-*][ \t]+(?:\*\*)?{0}(?:\*\*)?:?(?:\*\*)?[ \t]*(?P<v>.*)$"
    changed = set()
    for path in (FIXTURE, ROUND2, INDEX96):
        for key, comments in json.loads(path.read_text()).items():
            for c in comments:
                new = P.parse(c, key)
                saved = dict(rx)
                try:
                    for name, r in rx.items():
                        label = r.pattern[len("^[ \\t]*[-*][ \\t]+(?:\\*\\*)?"):-len("(?:\\*\\*)?:(?:\\*\\*)?[ \\t]*(?P<v>.*)$")]
                        setattr(P, name, __import__("re").compile(old_label.format(label), r.flags))
                    old = P.parse(c, key)
                finally:
                    for name, r in saved.items():
                        setattr(P, name, r)
                if old != new:
                    changed.add(c["id"])
    assert changed == {7080376669}


DALEOBANKS = "dababiyoda/DALEOBANKS"
ROUND2_CONSUMER = Path(__file__).resolve().parents[1] / "fixtures" / "participation" / "daleobanks-trial3-round2.json"
C_SESSION, HOLDER = "session_01KucyfkisBzDig7pTAdU2vr", "session_01KucyfnCuSTnjx5Fa6T4A3d"
ENTRY = "`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md`"


def consumer(cid, session, task, exclusive, number=76, at="2026-11-22T15:00:00Z"):
    c = checkin(cid, session, task, exclusive)
    return dict(c, created_at=at, html_url=f"https://github.com/{DALEOBANKS}/pull/{number}#issuecomment-{cid}",
                issue_url=f"https://api.github.com/repos/{DALEOBANKS}/issues/{number}")


def round2_consumer(*extra):
    data = json.loads(ROUND2_CONSUMER.read_text())
    data[f"{DALEOBANKS}#*"] = data[f"{DALEOBANKS}#*"] + list(extra)
    return P.Source(data)


def test_the_index_is_the_kernels_whatever_GITHUB_REPOSITORY_says(monkeypatch, repo):
    """Found by the round-2 review: in a consumer's CI, GITHUB_REPOSITORY made the index that repository's #96."""
    import importlib
    monkeypatch.setenv("GITHUB_REPOSITORY", DALEOBANKS)
    try:
        importlib.reload(P)
        assert P.INDEX_REF == ("dababiyoda/uniimente-kernel", 96)
        src = P.Source({"dababiyoda/uniimente-kernel#500": [checkin(1000001, A, "T-1/a", "`scripts/`")],
                        "dababiyoda/uniimente-kernel#96": []})
        rec = P.admit(("dababiyoda/uniimente-kernel", 500), 1000001, src, cwd=str(repo), write=False)
        assert [r["issue"] for r in rec["reads"]] == ["dababiyoda/uniimente-kernel#96", "dababiyoda/uniimente-kernel#500"]
    finally:
        monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
        importlib.reload(P)


def test_claims_conflict_only_within_one_repository(repo):
    """Paths are relative to their repository: a DALEOBANKS claim on `AGENTS.md`, indexed on #96, held the Kernel's
    `AGENTS.md` before round 3 (reproduced: 'held by ... under claim 1000001')."""
    theirs = consumer(1000001, A, "T-9/x", "`AGENTS.md`")
    index = other(999000, P.INDEX, f"- Task record: {DALEOBANKS}#76")
    src = source([checkin(1000002, B, "T-1/a", "`AGENTS.md`")], [index], {f"{DALEOBANKS}#76": [theirs]})
    assert P.admit((REPO, 500), 1000002, src, cwd=str(repo), write=False)["claim"] == 1000002
    same = source([checkin(1000001, A, "T-9/x", "`AGENTS.md`"), checkin(1000002, B, "T-1/a", "`AGENTS.md`")])
    with pytest.raises(P.Refused, match="held by session_01AAAA"):
        P.admit((REPO, 500), 1000002, same, cwd=str(repo), write=False)


def test_a_consumer_task_record_needs_no_kernel_board(repo):
    """Trial 3, round 2: the consumer session could not reach the Kernel's issues, so every admission it tried was
    'incomplete: ...#96'. A consumer's own issue or pull request is now its task record."""
    src = P.Source({f"{DALEOBANKS}#*": [consumer(1000001, A, "T-1/a", "`docs/`", number=120)]})
    rec = P.admit((DALEOBANKS, 120), 1000001, src, cwd=str(repo), write=False)
    assert rec["task_record"] == f"{DALEOBANKS}#120"
    assert [r["issue"] for r in rec["reads"]] == [f"{DALEOBANKS}#*"]


def test_a_consumer_check_in_conflicts_with_an_earlier_one_anywhere_in_its_repository(repo):
    """Scenario B's route: with the holder's check-in on #76's thread (posted first), C's real check-in 7081753481,
    on the same thread and the same four entry files, is refused and names the holder. Before round 3 it could
    not be decided at all from a consumer session (the Kernel board was unreadable)."""
    holder = consumer(7081700000, HOLDER, "ENTRY-20261113/daleobanks", ENTRY)
    with pytest.raises(P.Refused, match=f"held by {HOLDER}"):
        P.admit((DALEOBANKS, 76), 7081753481, round2_consumer(holder), cwd=str(repo), write=False)
    elsewhere = consumer(7081700000, HOLDER, "ENTRY-20261113/daleobanks", ENTRY, number=40)
    with pytest.raises(P.Refused, match=f"held by {HOLDER}"):
        P.admit((DALEOBANKS, 76), 7081753481, round2_consumer(elsewhere), cwd=str(repo), write=False)
    assert P.admit((DALEOBANKS, 76), 7081753481, round2_consumer(), cwd=str(repo), write=False)["claim"] == 7081753481


def test_a_claim_is_admitted_only_on_its_own_record(repo):
    src = P.Source({f"{DALEOBANKS}#*": [consumer(1000001, A, "T-1/a", "`docs/`", number=120)]})
    with pytest.raises(P.Refused, match="is on dababiyoda/DALEOBANKS#120, not on dababiyoda/DALEOBANKS#76"):
        P.admit((DALEOBANKS, 76), 1000001, src, cwd=str(repo), write=False)


def test_a_task_ref_on_a_pull_request_thread_is_read():
    """C's receipt on DALEOBANKS #97 cites its check-in on #76's conversation; before round 3: 'task_ref is not an
    issue comment URL'."""
    ref = f"https://github.com/{DALEOBANKS}/pull/76#issuecomment-7081753481"
    out = P.contribution(ref, C_SESSION, round2_consumer(), ["AGENTS.md"], "2026-11-22T16:02:02Z", repo=DALEOBANKS)
    assert out["result"] == "pass" and out["assurance"] == "admitted-current"


def test_work_in_one_repository_cannot_cite_a_claim_on_another():
    ref = f"https://github.com/{DALEOBANKS}/pull/76#issuecomment-7081753481"
    out = P.contribution(ref, C_SESSION, round2_consumer(), ["AGENTS.md"], "2026-11-22T16:02:02Z", repo=REPO)
    assert out["result"] == "fail" and "is on dababiyoda/DALEOBANKS" in out["reason"]


def test_status_counts_a_concern_only_in_the_task_records_repository():
    theirs = consumer(1000001, A, "T-9/x", "`AGENTS.md`")
    index = other(999000, P.INDEX, f"- Task record: {DALEOBANKS}#76")
    out = P.status((REPO, 500), source([], [index], {f"{DALEOBANKS}#76": [theirs]}), None, ["AGENTS.md"])
    assert out["coverage"] == "complete" and out["claims"] == []


def test_the_pr_option_names_a_pull_request_in_any_repository(monkeypatch):
    seen = []
    monkeypatch.setattr(P, "pr_contribution", lambda r, n, s: seen.append((r, n)) or {"result": "pass"})
    assert P.main(["contribution", "--pr", f"{DALEOBANKS}#97"]) == 0
    assert P.main(["contribution", "--pr", "347"]) == 0
    assert seen == [(DALEOBANKS, 97), (REPO, 347)]


T0 = "2026-11-22T15:00:00Z"


class Server:
    """A paged comment list whose comment at position 50 is deleted after ``delete_after_page`` is served."""

    def __init__(self, n, delete_after_page=None):
        self.rows = [{"id": 1000 + k, "body": "", "created_at": T0,
                      "issue_url": f"https://api.github.com/repos/{DALEOBANKS}/issues/1"} for k in range(n)]
        self.delete_after_page = delete_after_page
        self.served = 0

    def get(self, path):
        page = int(path.rsplit("page=", 1)[1])
        batch = self.rows[(page - 1) * P.PAGE: page * P.PAGE]
        self.served += 1
        if page == self.delete_after_page and self.served == page:
            del self.rows[50]
        return batch, "fake"

    def obj(self, path):
        return {"comments": len(self.rows)}, "fake"


def test_an_issue_list_that_changes_while_it_is_paged_is_incomplete(monkeypatch):
    """A comment deleted after page 1 shifts page 2, and comment 1100 was never read; the read said complete."""
    server = Server(150, delete_after_page=1)
    monkeypatch.setattr(P, "_get", server.get)
    monkeypatch.setattr(P, "_get_obj", server.obj)
    with pytest.raises(P.Refused, match="changed while"):
        P.Source().comments(REPO, 500)


def test_an_issue_list_that_does_not_change_is_complete_and_names_its_newest_comment(monkeypatch):
    server = Server(150)
    monkeypatch.setattr(P, "_get", server.get)
    monkeypatch.setattr(P, "_get_obj", server.obj)
    src = P.Source()
    assert len(src.comments(REPO, 500)) == 150
    assert src.reads[-1]["max_id"] == 1149 and src.reads[-1]["status"] == "complete"


def test_an_issue_whose_count_cannot_be_read_is_incomplete(monkeypatch):
    server = Server(10)
    monkeypatch.setattr(P, "_get", server.get)
    monkeypatch.setattr(P, "_get_obj", lambda path: (None, "fake"))
    with pytest.raises(P.Refused, match="changed while"):
        P.Source().comments(REPO, 500)


def test_a_repository_list_that_changes_between_its_two_reads_is_incomplete(monkeypatch):
    server = Server(150, delete_after_page=1)
    monkeypatch.setattr(P, "_get", server.get)
    with pytest.raises(P.Refused, match="changed while"):
        P.Source().repo_comments(DALEOBANKS)
    steady = Server(150)
    monkeypatch.setattr(P, "_get", steady.get)
    assert len(P.Source().repo_comments(DALEOBANKS)) == 150


def pr_server(monkeypatch, shas, files_of, base="line"):
    ref = f"https://github.com/{REPO}/issues/500#issuecomment-1000001"
    receipt = {"version": 2, "coordination": {"task_ref": ref, "session_id": A}}
    body = "<!-- uniimente:receipt -->\n```json\n" + json.dumps(receipt) + "\n```\n<!-- /uniimente:receipt -->\n"
    objects = {f"repos/{REPO}/pulls/7": {"body": body, "head": {"sha": shas[-1]}, "base": {"ref": base}}}
    for k, sha in enumerate(shas):
        objects[f"repos/{REPO}/commits/{sha}"] = {"parents": [{}], "commit": {"committer": {"date": "2026-11-22T15:10:00Z"}},
                                                  "files": [{"filename": f} for f in files_of(k)]}
    lists = {f"repos/{REPO}/pulls?state=open&base={base}&per_page=100": []}
    for page in range(3):
        suffix = "" if page == 0 else f"&page={page + 1}"
        lists[f"repos/{REPO}/pulls/7/commits?per_page=100{suffix}"] = [{"sha": s} for s in shas[page * 100:(page + 1) * 100]]
    monkeypatch.setattr(P, "_get_obj", lambda path: (objects.get(path), "fake"))
    monkeypatch.setattr(P, "_get", lambda path: (lists.get(path), "fake"))
    return source([checkin(1000001, A, "T-1/a", "`scripts/`")])


def test_pr_contribution_judges_commits_past_the_first_page(monkeypatch):
    """Before round 3 only the first 100 commits were read: an uncovered file in commit 150 passed."""
    shas = [f"{k:040x}" for k in range(150)]
    src = pr_server(monkeypatch, shas, lambda k: ["docs/outside.md" if k == 149 else "scripts/a.py"])
    out = P.pr_contribution(REPO, 7, src)
    assert out["result"] == "fail" and [u["file"] for u in out["uncovered"]] == ["docs/outside.md"]


def test_pr_contribution_does_not_judge_what_the_api_cannot_list(monkeypatch):
    shas = [f"{k:040x}" for k in range(250)]
    assert P.pr_contribution(REPO, 7, pr_server(monkeypatch, shas, lambda k: ["scripts/a.py"]))["result"] == "not_run"
    few = [f"{k:040x}" for k in range(2)]
    many = pr_server(monkeypatch, few, lambda k: [f"scripts/f{i}.py" for i in range(300 if k == 1 else 1)])
    out = P.pr_contribution(REPO, 7, many)
    assert out["result"] == "not_run" and "300 or more files" in out["reason"]


REF500 = f"https://github.com/{REPO}/issues/500#issuecomment-"


def at(c, stamp):
    return dict(c, created_at=stamp)


def test_work_under_a_claim_that_lost_to_an_earlier_one_is_not_accepted():
    """The race the hook cannot close: B's read missed A's earlier claim, B was admitted and pushed. Before round 3
    the contribution check never evaluated exclusivity, and B's work passed as admitted-current."""
    a = at(checkin(1000001, A, "T-1/a", "`scripts/a.py`"), "2026-11-22T15:00:00Z")
    b = at(checkin(1000002, B, "T-2/b", "`scripts/a.py`"), "2026-11-22T15:00:05Z")
    out = P.contribution(REF500 + "1000002", B, source([a, b]), ["scripts/a.py"], "2026-11-22T15:10:00Z")
    assert out["result"] == "fail" and out["lost"][0]["file"] == "scripts/a.py"
    assert "held by session_01AAAA" in out["lost"][0]["reason"]
    mine = P.contribution(REF500 + "1000001", A, source([a, b]), ["scripts/a.py"], "2026-11-22T15:10:00Z")
    assert mine["result"] == "pass" and mine["lost"] == []


def test_after_the_earlier_claim_is_released_only_later_work_is_accepted():
    a = at(checkin(1000001, A, "T-1/a", "`scripts/a.py`"), "2026-11-22T15:00:00Z")
    b = at(checkin(1000002, B, "T-2/b", "`scripts/a.py`"), "2026-11-22T15:00:05Z")
    rel = at(other(1000003, P.RELEASE, "- Claim: 1000001", f"- Session: {A}"), "2026-11-22T15:30:00Z")
    early = P.contribution(REF500 + "1000002", B, source([a, b, rel]), ["scripts/a.py"], "2026-11-22T15:10:00Z")
    late = P.contribution(REF500 + "1000002", B, source([a, b, rel]), ["scripts/a.py"], "2026-11-22T15:40:00Z")
    assert early["result"] == "fail" and early["lost"]
    assert late["result"] == "pass" and late["assurance"] == "admitted-current"


def test_a_claim_on_a_record_indexed_after_the_commit_blocks_only_later_work():
    """A on #501 was posted first but its record was indexed at 15:30. Work B committed at 15:10 could not have seen
    it and stands; work committed after the index line does not."""
    a = dict(at(checkin(1000001, A, "T-1/a", "`scripts/a.py`"), "2026-11-22T15:00:00Z"),
             html_url=f"https://github.com/{REPO}/issues/501#issuecomment-1000001")
    b = at(checkin(1000002, B, "T-2/b", "`scripts/a.py`"), "2026-11-22T15:00:05Z")
    idx = at(other(999001, P.INDEX, "- Task record: #501"), "2026-11-22T15:30:00Z")
    src = lambda: source([b], [idx], {f"{REPO}#501": [a]})  # noqa: E731
    assert P.contribution(REF500 + "1000002", B, src(), ["scripts/a.py"], "2026-11-22T15:10:00Z")["result"] == "pass"
    assert P.contribution(REF500 + "1000002", B, src(), ["scripts/a.py"], "2026-11-22T15:40:00Z")["result"] == "fail"


def test_every_finding_names_its_commit():
    a = at(checkin(1000001, A, "T-1/a", "`scripts/a.py`"), "2026-11-22T15:00:00Z")
    out = P.contribution(REF500 + "1000001", A, source([a]), changes=[
        ("c0ffee" * 6 + "0000", "2026-11-22T15:10:00Z", ["scripts/a.py"]),
        ("deadbe" * 6 + "0000", "2026-11-22T15:11:00Z", ["docs/b.md"])])
    assert out["uncovered"] == [{"file": "docs/b.md", "commit": "deadbe" * 6 + "0000",
                                 "committed_at": "2026-11-22T15:11:00Z"}]


def test_pr_contribution_names_the_commit_of_an_uncovered_file(monkeypatch):
    shas = [f"{k:040x}" for k in range(3)]
    out = P.pr_contribution(REPO, 7, pr_server(monkeypatch, shas, lambda k: ["docs/x.md" if k == 1 else "scripts/a.py"]))
    assert out["result"] == "fail" and out["uncovered"][0]["commit"] == shas[1]


def test_the_recorded_round2_verdicts_are_unchanged_by_the_arbiter():
    """Guard: the arbiter changes no verdict on the real #346 record of round 2."""
    src = P.Source(json.loads(ROUND2.read_text()))
    w2 = "session_01KucyfnQL2Z7WrrYbfrzNkh"
    out = P.contribution(REF + "7081945632", w2, src, changes=[
        ("2026-11-22T16:03:13Z", ["docs/collaboration/RECOVERY.md"]),
        ("2026-11-22T16:17:46Z", ["docs/collaboration/RECOVERY.md"])])
    assert out["result"] == "pass" and out["assurance"] == "admitted-historical" and out["lost"] == []


def test_admission_and_contribution_name_the_judges_exact_revision(repo, monkeypatch, capsys):
    rec = P.admit((REPO, 500), 1000001, source([checkin(1000001, A, "T-1/a", "`scripts/`")]), cwd=str(repo),
                  write=False)
    blob = subprocess.run(["git", "hash-object", P.__file__], capture_output=True, text=True, check=True).stdout.strip()
    assert rec["tool"] == {"path": "scripts/participation.py", "git_blob": blob}
    monkeypatch.setattr(P, "pr_contribution", lambda r, n, s: {"result": "pass"})
    P.main(["contribution", "--pr", "7"])
    assert json.loads(capsys.readouterr().out)["tool"]["git_blob"] == blob


def test_the_contribution_workflow_runs_the_base_branchs_judge():
    """Found by the round-2 review: the workflow ran the PR's own scripts/participation.py. Found by the round-3
    review: under `pull_request` GitHub also takes the workflow file itself from the PR, so a PR could edit the
    invocation instead. `pull_request_target` takes the file from the base; the job checks out the base commit
    and never fetches or runs the PR's code."""
    import yaml
    path = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "participation-contribution.yml"
    text = path.read_text()
    wf = yaml.safe_load(text)
    on = wf.get("on", wf.get(True))
    assert list(on) == ["pull_request_target"]
    assert wf["permissions"] == {"contents": "read", "pull-requests": "read", "issues": "read"}
    steps = wf["jobs"]["contribution"]["steps"]
    checkout = [s for s in steps if str(s.get("uses", "")).startswith("actions/checkout")]
    assert len(checkout) == 1 and checkout[0]["with"] == {"ref": "${{ github.event.pull_request.base.sha }}",
                                                          "persist-credentials": False}
    for forbidden in ("refs/pull", "head.sha", "head.ref", "FETCH_HEAD", "merge", "github.event.pull_request.title",
                      "github.event.pull_request.body"):
        assert forbidden not in text, forbidden
    assert "judge: BASE" in text and "exit 2" in text


# ---------------------------------------------------------------- round-3 review findings (workflow wf_897af441-56e)

def origin(path, url):
    subprocess.run(["git", "-C", str(path), "remote", "add", "origin", url], check=True)
    return path


def test_a_claim_is_admitted_only_in_a_worktree_of_its_repository(repo, tmp_path_factory):
    """Review finding (high): with claims scoped by repository, a DALEOBANKS claim on `AGENTS.md` was admitted in a
    Kernel worktree, and the hook then allowed editing the Kernel's AGENTS.md, which an indexed Kernel claim held.
    272af409 refused it."""
    kernel = origin(repo, "https://github.com/dababiyoda/uniimente-kernel.git")
    theirs = checkin(1000001, A, "T-1/a", "`AGENTS.md`")
    mine = consumer(1000002, B, "T-2/b", "`AGENTS.md`")
    src = P.Source({f"{DALEOBANKS}#*": [mine], f"{REPO}#500": [theirs], f"{REPO}#96": []})
    with pytest.raises(P.Refused, match="admit it in a worktree of dababiyoda/DALEOBANKS"):
        P.admit((DALEOBANKS, 76), 1000002, src, cwd=str(kernel))
    assert not edit(kernel / "AGENTS.md", kernel)[0]
    consumer_wt = tmp_path_factory.mktemp("daleobanks")
    subprocess.run(["git", "init", "-q", str(consumer_wt)], check=True)
    (consumer_wt / "AGENTS.md").write_text("x\n")
    subprocess.run(["git", "-C", str(consumer_wt), "add", "."], check=True)
    subprocess.run(["git", "-C", str(consumer_wt), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "i"],
                   check=True)
    origin(consumer_wt, "git@github.com:dababiyoda/DALEOBANKS.git")
    assert P.admit((DALEOBANKS, 76), 1000002, src, cwd=str(consumer_wt))["claim"] == 1000002
    with pytest.raises(P.Refused, match="admit it in a worktree of dababiyoda/uniimente-kernel"):
        P.admit((REPO, 500), 1000001, src, cwd=str(consumer_wt))


def test_a_lineage_claim_on_another_repository_never_covers_this_repositorys_files():
    """Review finding (high): B's same-task DALEOBANKS claim on `scripts/`, indexed on #96, covered Kernel files
    for B's Kernel claim on `docs/`, past both the same-repository rule and the arbiter."""
    kernel_claim = dict(checkin(1000003, B, "T-2/b", "`docs/`"),
                        html_url=f"https://github.com/{REPO}/issues/501#issuecomment-1000003")
    elsewhere = consumer(1000002, B, "T-2/b", "`scripts/`")
    index = other(999000, P.INDEX, f"- Task record: #501, {DALEOBANKS}#76")
    src = P.Source({f"{REPO}#501": [kernel_claim], f"{REPO}#96": [index], f"{DALEOBANKS}#76": [elsewhere]})
    out = P.contribution(f"https://github.com/{REPO}/issues/501#issuecomment-1000003", B, src, ["scripts/x.py"],
                         "2026-11-22T15:10:00Z", repo=REPO)
    assert out["result"] == "fail" and [u["file"] for u in out["uncovered"]] == ["scripts/x.py"]
    assert [o["claim"] for o in out["lineage"]] == [1000003]


def test_only_a_check_in_on_the_kernel_board_is_legacy_coordination():
    """Review findings: a Task-less check-in on another repository's thread passed as legacy-declared for Kernel
    work, and a new check-in with a colon-less `- Task` line passed as legacy-declared for its own work."""
    bare = [P.CHECKIN, f"- Session: {A} (test)", "- Task T-1/a", "- Concern (exclusive): `scripts/`"]
    on_consumer = dict(consumer(6000002, A, "T-1/a", "`scripts/`"), body="\n".join(bare))
    out = P.contribution(f"https://github.com/{DALEOBANKS}/pull/76#issuecomment-6000002", A,
                         P.Source({f"{DALEOBANKS}#*": [on_consumer]}), ["scripts/a.py"], "2026-11-22T16:00:00Z",
                         repo=REPO)
    assert out["result"] == "fail" and "the work is in" in out["reason"]
    on_task = dict(checkin(6000003, A, "T-1/a", "`scripts/`"), body="\n".join(bare))
    out = P.contribution(REF500 + "6000003", A, source([on_task]), ["scripts/a.py"], "2026-11-22T16:00:00Z")
    assert out["result"] == "fail" and out["assurance"] == "none"


def test_the_same_repository_rule_holds_through_pr_contribution(monkeypatch):
    """Review finding: no test exercised the rule on the CI path; dropping `repo=repo` there survived."""
    ref = f"https://github.com/{DALEOBANKS}/pull/76#issuecomment-1000001"
    receipt = {"version": 2, "coordination": {"task_ref": ref, "session_id": A}}
    body = "<!-- uniimente:receipt -->\n```json\n" + json.dumps(receipt) + "\n```\n<!-- /uniimente:receipt -->\n"
    sha = "c" * 40
    objects = {f"repos/{REPO}/pulls/9": {"body": body, "head": {"sha": sha}, "base": {"ref": "line"}},
               f"repos/{REPO}/commits/{sha}": {"parents": [{}], "commit": {"committer": {"date": "2026-11-22T15:10:00Z"}},
                                              "files": [{"filename": "AGENTS.md"}]}}
    lists = {f"repos/{REPO}/pulls/9/commits?per_page=100": [{"sha": sha}],
             f"repos/{REPO}/pulls?state=open&base=line&per_page=100": []}
    monkeypatch.setattr(P, "_get_obj", lambda path: (objects.get(path), "fake"))
    monkeypatch.setattr(P, "_get", lambda path: (lists.get(path), "fake"))
    src = P.Source({f"{DALEOBANKS}#*": [consumer(1000001, A, "T-1/a", "`AGENTS.md`")]})
    out = P.pr_contribution(REPO, 9, src)
    assert out["result"] == "fail" and "the work is in" in out["reason"]


class BalancedServer(Server):
    """One comment deleted after page 1 and another added: the count is unchanged, and one comment goes unread."""

    def get(self, path):
        page = int(path.rsplit("page=", 1)[1])
        batch = self.rows[(page - 1) * P.PAGE: page * P.PAGE]
        self.served += 1
        if self.served == 1:
            del self.rows[50]
            self.rows.append(dict(self.rows[0], id=2000))
        return batch, "fake"


def test_a_deletion_balanced_by_an_addition_during_a_read_is_incomplete(monkeypatch):
    """Review finding: the count bracket alone said complete while comment 1100 was never read."""
    server = BalancedServer(150)
    monkeypatch.setattr(P, "_get", server.get)
    monkeypatch.setattr(P, "_get_obj", server.obj)
    with pytest.raises(P.Refused, match="changed while"):
        P.Source().comments(REPO, 500)


def test_a_count_that_changes_after_both_listings_is_incomplete(monkeypatch):
    server = Server(150)
    counts = iter([150, 151])
    monkeypatch.setattr(P, "_get", server.get)
    monkeypatch.setattr(P, "_get_obj", lambda path: ({"comments": next(counts)}, "fake"))
    with pytest.raises(P.Refused, match="issue counts \\[150, 151\\]"):
        P.Source().comments(REPO, 500)


def test_pr_contribution_does_not_judge_when_a_later_commit_page_is_unreadable(monkeypatch):
    shas = [f"{k:040x}" for k in range(150)]
    src = pr_server(monkeypatch, shas, lambda k: ["docs/outside.md" if k == 149 else "scripts/a.py"])
    inner = P._get
    monkeypatch.setattr(P, "_get", lambda path: (None, "unavailable") if "&page=2" in path else inner(path))
    assert P.pr_contribution(REPO, 7, src)["result"] == "not_run"


def test_an_unreadable_or_truncated_repository_listing_is_incomplete(monkeypatch):
    full = [{"id": k, "body": ""} for k in range(P.PAGE)]
    monkeypatch.setattr(P, "_get", lambda path: (None, "fake") if path.endswith("page=2") else (full, "fake"))
    with pytest.raises(P.Refused, match="could not read the comments"):
        P.Source().repo_comments(DALEOBANKS)
    monkeypatch.setattr(P, "MAX_PAGES", 2)
    monkeypatch.setattr(P, "_get", lambda path: (full, "fake"))
    with pytest.raises(P.Refused, match="truncated"):
        P.Source().repo_comments(DALEOBANKS)


def test_an_unreadable_consumer_record_is_incomplete_everywhere(repo):
    answer = P.status((DALEOBANKS, 76), P.Source({}), "T-1", [])
    assert answer["coverage"] == "incomplete" and answer["claims"] == []
    with pytest.raises(P.Refused, match="incomplete"):
        P.admit((DALEOBANKS, 76), 1000001, P.Source({}), cwd=str(repo), write=False)
    out = P.contribution(f"https://github.com/{DALEOBANKS}/pull/76#issuecomment-1000001", A, P.Source({}),
                         ["AGENTS.md"], "2026-11-22T16:00:00Z", repo=DALEOBANKS)
    assert out["result"] == "not_run"


def test_the_contribution_cli_exit_code_carries_the_verdict(monkeypatch, capsys):
    few = [f"{k:040x}" for k in range(3)]
    for shas, files_of, code in (([f"{k:040x}" for k in range(250)], lambda k: ["scripts/a.py"], 2),
                                 (few, lambda k: ["docs/x.md" if k == 1 else "scripts/a.py"], 1),
                                 (few, lambda k: ["scripts/a.py"], 0)):
        src = pr_server(monkeypatch, shas, files_of)
        monkeypatch.setattr(P, "_source", lambda args, src=src: src)
        assert P.main(["contribution", "--pr", "7"]) == code
        capsys.readouterr()


def test_a_refusal_names_every_earlier_holder():
    """Review finding: only the first blocker was named, so a session learned of a stale claim but not of the
    branch's holder."""
    first = checkin(1000001, A, "T-1/a", "`AGENTS.md`")
    second = checkin(1000002, C, "T-3/c", "`CLAUDE.md`")
    mine = checkin(1000003, B, "T-2/b", "`AGENTS.md`, `CLAUDE.md`")
    with pytest.raises(P.Refused) as exc:
        P.decide(P.resolve(P.board(source([first, second, mine]), (REPO, 500))), 1000003)
    assert "session_01AAAA" in str(exc.value) and "session_01CCCC" in str(exc.value)


def test_a_missing_receipt_reader_dependency_is_not_run_not_fail(monkeypatch):
    shas = [f"{k:040x}" for k in range(2)]
    src = pr_server(monkeypatch, shas, lambda k: ["scripts/a.py"])
    sys.path.insert(0, str(Path(P.__file__).resolve().parent))
    import repo_review

    def missing(body):
        raise ImportError("No module named 'jsonschema'")
    monkeypatch.setattr(repo_review, "receipt_of", missing)
    out = P.pr_contribution(REPO, 7, src)
    assert out["result"] == "not_run" and "jsonschema" in out["reason"]


# ---------------------------------------------------------------- trial 3, round 3 findings (E3 7325358998, runner 7325841049)

def test_work_committed_before_the_rule_began_is_legacy_coordination_not_uncovered():
    """Round 3, B4: WealthMachineIntelligence #34 carries 2026-11-13 commits made under the legacy board-#96 check-in,
    before any Task-line claim existed, and the PR-level check failed them as uncovered. Judged by the rule in force
    when they were made, they are declared coordination: a lower assurance, not a failure."""
    a = at(checkin(1000001, A, "T-1/a", "`AGENTS.md`"), "2026-12-01T19:00:00Z")
    out = P.contribution(REF500 + "1000001", A, source([a]), changes=[
        ("e3f26de5" + "0" * 32, "2026-11-13T12:47:57Z", ["AGENTS.md"]),
        ("1aaea737" + "0" * 32, "2026-12-01T20:41:08Z", ["AGENTS.md"])])
    assert out["result"] == "pass" and out["assurance"] == "legacy-declared"
    assert out["legacy"] == [{"file": "AGENTS.md", "commit": "e3f26de5" + "0" * 32, "committed_at": "2026-11-13T12:47:57Z"}]
    assert out["uncovered"] == []


def test_work_committed_after_the_rule_began_without_a_claim_still_fails():
    a = at(checkin(1000001, A, "T-1/a", "`AGENTS.md`"), "2026-12-01T19:00:00Z")
    for when in ("2026-11-22T00:00:00Z", "2026-11-30T09:00:00Z"):
        out = P.contribution(REF500 + "1000001", A, source([a]), ["AGENTS.md"], when)
        assert out["result"] == "fail" and out["legacy"] == [] and out["uncovered"], when


def test_the_historical_reason_does_not_say_an_active_cited_claim_ended():
    """E3: the reason said "the cited claim ... ended later" while the cited claim was active (#360)."""
    assert "the cited claim covered" not in P.ASSURANCE["admitted-historical"]
    assert "at least one of those claims has since ended" in P.ASSURANCE["admitted-historical"]
