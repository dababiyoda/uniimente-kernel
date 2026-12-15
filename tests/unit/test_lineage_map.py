"""scripts/lineage_map.py measures competing futures from git objects alone."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

from scripts import lineage_map


def git(repo: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(["git", *args], cwd=repo, env=env, capture_output=True, text=True, check=True).stdout.strip()


def commit(repo: Path, name: str, text: str) -> str:
    (repo / name).write_text(text)
    git(repo, "add", name)
    git(repo, "commit", "-qm", f"{name}: {text[:10]}")
    return git(repo, "rev-parse", "HEAD")


def test_tips_divergence_conflicts_and_drafts_off_the_base(tmp_path, monkeypatch):
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    base = commit(repo, "core.py", "base\n")
    stack_a = commit(repo, "a.py", "a\n")                       # #1: builds on the base
    stack_b = commit(repo, "core.py", "mind from line B\n")     # #2: builds on #1
    git(repo, "checkout", "-q", "-b", "c", base)
    sibling = commit(repo, "core.py", "mind from line C\n")     # #3: competes with #2 on core.py
    git(repo, "checkout", "-q", "--orphan", "d")
    git(repo, "rm", "-rfq", ".")
    elsewhere = commit(repo, "other.py", "rooted elsewhere\n")  # #4: does not contain the base
    monkeypatch.chdir(repo)
    out = lineage_map.measure(base, [{"number": 1, "sha": stack_a}, {"number": 2, "sha": stack_b},
                                     {"number": 3, "sha": sibling}, {"number": 4, "sha": elsewhere}])
    assert out["tips"] == [2, 3, 4]                              # #1 is inside #2's stack, not a tip
    assert out["not_on_base"] == [4]
    [pair] = [p for p in out["divergent_tip_pairs"] if p["tips"] == [2, 3]]
    assert pair["only_2"] == 2 and pair["only_3"] == 1 and pair["conflicting_files"] == 1
    assert pair["sample"] == ["core.py"]
    assert [2, 4] in out["unrelated_tip_pairs"] and [3, 4] in out["unrelated_tip_pairs"]
    rows = {r["number"]: r for r in out["prs"]}
    assert rows[2]["contains_base"] and rows[2]["ahead_of_base"] == 2 and not rows[4]["contains_base"]


def _intake_repo(tmp_path):
    """main carries an integrator's tree; feature carries six commits it may or may not have absorbed."""
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    commit(repo, "core.py", "def core():\n    return 'base'\n")
    commit(repo, "old.py", "def legacy_helper():\n    return 'kept on main'\n")
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "-b", "feature")
    picked = commit(repo, "a.py", "def picked():\n    return 'cherry-picked verbatim'\n")
    ported = commit(repo, "b.py", "def ported():\n    return 'hand-ported with other context'\n")
    missing = commit(repo, "c.py", "def missing():\n    return 'never reached main'\n")
    commit(repo, "d.py", "def first_draft():\n    return 'rewritten later in the source'\n")
    commit(repo, "d.py", "def second_draft():\n    return 'the source head says this'\n")
    git(repo, "rm", "-q", "old.py")
    git(repo, "commit", "-qm", "drop legacy helper")
    feature = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    (repo / "b.py").write_text("# integrator's header\n\ndef ported():\n    return 'hand-ported with other context'\n")
    git(repo, "add", "b.py")
    git(repo, "commit", "-qm", "port b by hand")                            # different patch, same added text
    git(repo, "cherry-pick", picked)        # same patch on a new parent (on the old parent, within one second,
                                            # git would recreate the identical commit and make it an ancestor)
    (repo / "d.py").write_text("def second_draft():\n    return 'the source head says this'\n")
    git(repo, "add", "d.py")
    git(repo, "commit", "-qm", "take d at the source head")
    return repo, base, feature, {"picked": picked, "ported": ported, "missing": missing}


def test_intake_judges_behaviour_not_ancestry(tmp_path, monkeypatch):
    repo, _, feature, shas = _intake_repo(tmp_path)
    monkeypatch.chdir(repo)
    lineage_map._blob_lines.cache_clear()
    lineage_map._test_names.cache_clear()
    out = lineage_map.intake("main", feature)
    by_subject = {c["subject"].split(":")[0]: c for c in out["commits"]}
    assert by_subject["a.py"]["verdict"] == "EQUIVALENT_PATCH"               # cherry-pick found by patch-id
    assert by_subject["b.py"]["verdict"] == "CONTENT_PRESENT"                # hand port found by hunk text
    assert by_subject["c.py"]["verdict"] == "MISSING" and by_subject["c.py"]["missing_files"] == ["c.py"]
    drafts = [c for c in out["commits"] if c["subject"].startswith("d.py")]
    assert [c["verdict"] for c in drafts] == ["SUPERSEDED_IN_SOURCE", "CONTENT_PRESENT"]
    # main still holds the block the source deleted: that deletion is unported, not "contained"
    assert by_subject["drop legacy helper"]["verdict"] == "MISSING"
    assert out["verdict"] == "UNPORTED_DELTA"
    assert sorted(out["unported"]) == sorted([shas["missing"][:12], by_subject["drop legacy helper"]["sha"]])


def test_intake_counts_ancestry_and_unrelated_roots(tmp_path, monkeypatch):
    repo, base, _, _ = _intake_repo(tmp_path)
    monkeypatch.chdir(repo)
    lineage_map._blob_lines.cache_clear()
    assert lineage_map.intake("main", base)["verdict"] == "CONTAINED_BY_ANCESTRY"
    git(repo, "checkout", "-q", "--orphan", "elsewhere")
    git(repo, "rm", "-rfq", ".")
    other = commit(repo, "x.py", "unrelated root\n")
    assert lineage_map.intake("main", other)["verdict"] == "UNRELATED"


def test_intake_does_not_guess_from_trivial_or_absent_deletions(tmp_path, monkeypatch):
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    commit(repo, "x.py", "def f():\n    value = compute_something_long()\n    return value\n")
    git(repo, "checkout", "-q", "-b", "feature")
    commit(repo, "x.py", "def f():\n    return compute_something_long()\n}\n")   # rewrite + a trivial line
    feature = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    commit(repo, "x.py", "def f():\n    return compute_something_long()\n")      # integrator's own rewrite
    monkeypatch.chdir(repo)
    lineage_map._blob_lines.cache_clear()
    [row] = lineage_map.intake("main", feature)["commits"]
    assert row["verdict"] == "CONTENT_PRESENT"     # the long added line is there; "}" alone proves nothing


def test_intake_credits_a_rewritten_port_whose_tests_survive_but_not_one_that_dropped_them(tmp_path, monkeypatch):
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    commit(repo, "core.py", "def core():\n    return 'base'\n")
    git(repo, "checkout", "-q", "-b", "feature")
    kept = commit(repo, "test_guard.py", "def test_the_guard_refuses_a_stale_grant():\n    assert refuse(stale_grant())\n")
    dropped = commit(repo, "test_other.py", "def test_an_overspend_is_booked():\n    assert book(overspend())\n")
    git(repo, "checkout", "-q", "main")
    commit(repo, "test_guard.py", "def test_the_guard_refuses_a_stale_grant():\n    grant = stale_grant()\n"
                                  "    assert refuse(grant), 'integrator rewrote the body'\n")
    monkeypatch.chdir(repo)
    lineage_map._blob_lines.cache_clear()
    lineage_map._test_names.cache_clear()
    rows = {c["sha"]: c for c in lineage_map.intake("main", "feature")["commits"]}
    assert rows[kept[:12]]["verdict"] == "TESTS_PRESENT" and rows[kept[:12]]["tests"] == {"added": 1, "present": 1}
    assert rows[dropped[:12]]["verdict"] == "MISSING" and rows[dropped[:12]]["tests"] == {"added": 1, "present": 0}


# --- place: section 53's twelve dispositions, from the live open-PR list -----------------------------------

CANON = "claude/canonical"


def _live(*rows):
    return [{"number": n, "sha": sha, "ref": ref, "base": base, "title": f"PR {n}"} for n, sha, ref, base in rows]


NINE_FILLED = {k: f"answer {k}" for k in lineage_map.NINE}


def test_place_derives_from_facts_inherits_reviewed_placements_and_reports_the_rest():
    live = _live((1, "a" * 40, CANON, "main"), (2, "b" * 40, "child", CANON), (3, "c" * 40, "grandchild", "child"),
                 (4, "d" * 40, "absorbed", "main"), (5, "e" * 40, "old", "main"), (6, "f" * 40, "orphan", "main"),
                 (7, "1" * 40, "judged", "main"))
    verdicts = {1: "CONTAINED_BY_ANCESTRY", 2: "UNPORTED_DELTA", 3: "UNPORTED_DELTA", 4: "BEHAVIOUR_CONTAINED",
                5: "UNPORTED_DELTA", 6: "UNPORTED_DELTA", 7: "UNPORTED_DELTA"}
    inheritance = {"placements": [
        {"id": "x.mechanism", "lineage": ["#5", "greg/x.py"], "classification": "HISTORICAL_EVIDENCE"},
        {"id": "x.active", "lineage": ["#5"], "classification": "PORTABLE_MECHANISM"}]}
    record = {"placements": [{"number": 7, "head_sha": "1" * 40, "disposition": "NEEDS FOUNDER DECISION",
                              "decision": "sign or close", "basis": "awaiting the founder's signature"}]}
    out = lineage_map.place(live, CANON, verdicts, inheritance, record)
    got = {p["pr"]: (p["disposition"], p["source"]) for p in out["placements"]}
    assert got[1] == ("CANONICAL ACTIVE", "derived")            # the canonical head, whatever intake says
    assert got[2] == ("STACKED NEXT", "derived") and got[3] == ("STACKED NEXT", "derived")
    assert got[4] == ("EVIDENCE ONLY", "derived")
    assert got[5] == ("PORT MECHANISM", "inherited")             # the most active of its two lineages
    assert got[7] == ("NEEDS FOUNDER DECISION", "recorded")
    assert got[6] == (None, "unplaced")
    assert [(v["pr"], v["kind"]) for v in out["violations"]] == [(6, "unplaced")]
    assert out["open"] == 7 and out["counts"]["STACKED NEXT"] == 2


def test_place_refuses_stale_moved_contradicted_and_incomplete_records():
    live = _live((1, "a" * 40, CANON, "main"), (2, "b" * 40, "moved", "main"), (3, "c" * 40, "on", CANON),
                 (4, "d" * 40, "fut", "main"), (5, "e" * 40, "fake", "main"), (6, "f" * 40, "ask", "main"))
    record = {"placements": [
        {"number": 9, "head_sha": "9" * 40, "disposition": "HISTORICAL", "basis": "closed long ago"},
        {"number": 2, "head_sha": "0" * 40, "disposition": "PORT MECHANISM", "basis": "decided on an older head"},
        {"number": 3, "head_sha": "c" * 40, "disposition": "PORT MECHANISM", "basis": "but it is stacked"},
        {"number": 4, "head_sha": "d" * 40, "disposition": "FUTURE NODE", "basis": "no node named"},
        {"number": 5, "head_sha": "e" * 40, "disposition": "STACKED NEXT", "basis": "claims a stack it is not on"},
        {"number": 6, "head_sha": "f" * 40, "disposition": "NEEDS FOUNDER DECISION", "basis": "asks nothing"}]}
    out = lineage_map.place(live, CANON, {}, {}, record)
    kinds = sorted((v["pr"], v["kind"]) for v in out["violations"])
    assert kinds == [(2, "moved"), (3, "contradicted"), (4, "incomplete"), (5, "contradicted"),
                     (6, "incomplete"), (9, "stale_record")]


def test_place_lets_a_pr_close_only_after_section_53s_nine_extractions():
    live = _live((1, "a" * 40, CANON, "main"), (2, "b" * 40, "done", "main"), (3, "c" * 40, "half", "main"))
    partial = dict(NINE_FILLED, negative_evidence=" ")
    record = {"placements": [
        {"number": 2, "head_sha": "b" * 40, "disposition": "SUPERSEDED IMPLEMENTATION", "basis": "replaced",
         "closing": True, "nine": NINE_FILLED},
        {"number": 3, "head_sha": "c" * 40, "disposition": "HISTORICAL", "basis": "kept for history",
         "closing": True, "nine": partial}]}
    out = lineage_map.place(live, CANON, {}, {}, record)
    rows = {p["pr"]: p for p in out["placements"]}
    assert rows[2]["close_ready"] and not rows[3]["close_ready"]
    [violation] = out["violations"]
    assert violation["pr"] == 3 and violation["kind"] == "close_without_extraction"
    assert violation["detail"] == "missing: negative_evidence"
    assert out["closing_not_extracted"] == [3]


def test_every_inheritance_class_maps_to_a_section_53_disposition():
    assert set(lineage_map.FROM_CLASS.values()) <= set(lineage_map.DISPOSITIONS)
    assert len(lineage_map.DISPOSITIONS) == 12 and len(lineage_map.NINE) == 9
    assert set(lineage_map.ACTIVITY) | {"CANONICAL ACTIVE"} == set(lineage_map.DISPOSITIONS)


def test_the_reviewed_inheritance_records_classes_all_map():
    from pathlib import Path
    record = json.loads((Path(__file__).resolve().parents[2]
                         / "docs/collaboration/DEVELOPMENTAL-INHERITANCE-2026-09-30.json").read_text())
    assert set(record["classes"]) == set(lineage_map.FROM_CLASS)


def test_place_puts_a_branch_without_a_pr_with_the_open_pr_that_contains_it():
    live = _live((1, "a" * 40, CANON, "main"), (2, "b" * 40, "work", CANON))
    live += [{"number": "branch:review-of-2", "sha": "2" * 40, "ref": "review-of-2", "base": None},
             {"number": "branch:lost", "sha": "3" * 40, "ref": "lost", "base": None}]
    out = lineage_map.place(live, CANON, {}, {}, {}, {"branch:review-of-2": [2], "branch:lost": []})
    rows = {p["pr"]: p for p in out["placements"]}
    assert rows["branch:review-of-2"]["disposition"] == "STACKED NEXT"
    assert "contained in open #2" in rows["branch:review-of-2"]["basis"]
    assert not rows["branch:review-of-2"]["close_ready"]      # deleting a branch is a close: extract first
    assert [(v["pr"], v["kind"]) for v in out["violations"]] == [("branch:lost", "unplaced")]
    assert [p["pr"] for p in out["placements"]][:2] == [1, 2]   # PRs first, then branches


def test_close_check_judges_a_closed_pr_by_section_53(tmp_path, monkeypatch):
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "canon")
    contained = commit(repo, "a.py", "landed\n")
    canonical = commit(repo, "b.py", "canonical head\n")
    git(repo, "checkout", "-q", "-b", "side", contained)
    extracted = commit(repo, "c.py", "extracted before the close\n")
    moved = commit(repo, "c.py", "pushed after the extraction\n")
    monkeypatch.chdir(repo)
    first_class = next(iter(lineage_map.FROM_CLASS))
    inheritance = {"placements": [{"id": "L1", "classification": first_class, "lineage": ["#7 old lineage"],
                                   "inheritance_test": {f"q{i}": "answered" for i in range(9)}},
                                  {"id": "L2", "classification": first_class, "lineage": ["#8 thin lineage"],
                                   "inheritance_test": {"q0": "answered"}}]}
    record = {"placements": [
        {"number": 4, "head_sha": extracted, "disposition": "SUPERSEDED IMPLEMENTATION", "basis": "x",
         "nine": NINE_FILLED},
        {"number": 5, "head_sha": extracted, "disposition": "SUPERSEDED IMPLEMENTATION", "basis": "x",
         "nine": NINE_FILLED},
        {"number": 6, "head_sha": extracted, "disposition": "HISTORICAL", "basis": "x",
         "nine": dict(NINE_FILLED, prerequisites="")}]}

    def judge(number, sha, merged=False):
        return lineage_map.close_check({"number": number, "sha": sha, "merged": merged}, canonical, record,
                                       inheritance)

    assert judge(1, moved, merged=True)["verdict"] == "MERGED"
    assert judge(2, contained)["verdict"] == "CONTAINED"
    assert judge(4, extracted)["verdict"] == "EXTRACTED"
    assert judge(5, moved)["verdict"] == "MOVED_SINCE_EXTRACTION"
    partial = judge(6, extracted)
    assert partial["verdict"] == "CLOSED_WITHOUT_EXTRACTION" and partial["detail"].startswith("missing: prerequisites.")
    assert judge(7, moved)["verdict"] == "EXTRACTED_INHERITED"
    thin = judge(8, moved)
    assert thin["verdict"] == "CLOSED_WITHOUT_EXTRACTION" and not thin["lawful"]
    unknown = judge(9, moved)
    assert unknown["detail"].startswith("missing: " + ", ".join(lineage_map.NINE))
    lawful = {r["verdict"] for r in (judge(1, moved, True), judge(2, contained), judge(4, extracted),
                                     judge(7, moved)) if r["lawful"]}
    assert lawful == {"MERGED", "CONTAINED", "EXTRACTED", "EXTRACTED_INHERITED"}

    (tmp_path / "rec.json").write_text(json.dumps(record))
    (tmp_path / "inh.json").write_text(json.dumps(inheritance))
    for number, sha, code in ((9, moved, 1), (4, extracted, 0)):
        (tmp_path / "closed.json").write_text(json.dumps({"number": number, "sha": sha, "merged": False}))
        assert lineage_map.main(["--base", canonical, "--close", str(tmp_path / "closed.json"),
                                 "--record", str(tmp_path / "rec.json"),
                                 "--inheritance", str(tmp_path / "inh.json")]) == code


def test_place_follows_a_stack_through_a_base_the_canonical_head_already_carries():
    # A parent PR merged into the canonical line leaves its branch behind with no open PR; its child is still
    # stacked next on the canonical head (#96 comment 6853569093: #285, #305, #310 and #312 were reported unplaced).
    live = _live((1, "a" * 40, CANON, "main"), (2, "b" * 40, "child-of-merged", "merged-parent"),
                 (3, "c" * 40, "grandchild", "child-of-merged"), (4, "d" * 40, "child-of-open", "open-parent"))
    live += [{"number": "branch:merged-parent", "sha": "2" * 40, "ref": "merged-parent", "base": None},
             {"number": "branch:open-parent", "sha": "3" * 40, "ref": "open-parent", "base": None}]
    verdicts = {"branch:merged-parent": "CONTAINED_BY_ANCESTRY", "branch:open-parent": "UNPORTED_DELTA",
                2: "UNPORTED_DELTA", 3: "UNPORTED_DELTA", 4: "UNPORTED_DELTA"}
    out = lineage_map.place(live, CANON, verdicts, {}, {})
    rows = {p["pr"]: p for p in out["placements"]}
    assert rows[2]["disposition"] == rows[3]["disposition"] == "STACKED NEXT"
    assert rows[2]["basis"] == f"based on merged-parent, whose head {CANON} already carries"
    assert rows["branch:merged-parent"]["disposition"] == "EVIDENCE ONLY"
    # a base the canonical head does not carry is not a route: the child stays for a recorded judgment
    assert rows[4]["disposition"] is None
    assert sorted(str(v["pr"]) for v in out["violations"]) == ["4", "branch:open-parent"]
    # and the route never overrides a judgment: an old stack on a long-merged parent keeps its recorded placement
    record = {"placements": [{"number": 2, "head_sha": "b" * 40, "disposition": "NEEDS FOUNDER DECISION",
                              "decision": "sign or close", "basis": "awaiting the founder"}]}
    inheritance = {"placements": [{"id": "g", "lineage": ["#3"], "classification": "PORTABLE_MECHANISM"}]}
    judged = {p["pr"]: p for p in lineage_map.place(live, CANON, verdicts, inheritance, record)["placements"]}
    assert (judged[2]["disposition"], judged[2]["source"]) == ("NEEDS FOUNDER DECISION", "recorded")
    assert (judged[3]["disposition"], judged[3]["source"]) == ("PORT MECHANISM", "inherited")
    # nor runs through a judged parent: a child of a PR that awaits a restack is not next (#277 on #245)
    live2 = _live((1, "a" * 40, CANON, "main"), (5, "e" * 40, "parent", "merged-parent"), (6, "f" * 40, "kid", "parent"))
    live2 += [{"number": "branch:merged-parent", "sha": "2" * 40, "ref": "merged-parent", "base": None}]
    record2 = {"placements": [{"number": 5, "head_sha": "e" * 40, "disposition": "RESTACK", "basis": "restack it"}]}
    kid = {p["pr"]: p for p in lineage_map.place(live2, CANON, verdicts, {}, record2)["placements"]}[6]
    assert (kid["disposition"], kid["source"]) == (None, "unplaced")


def test_a_squash_merged_parent_is_not_a_route_its_child_waits_for_a_judgment():
    # Review of #330, finding 1: BEHAVIOUR_CONTAINED means the parent's change reached the canonical head by
    # squash or port, not by its commits. The child is still built on those commits and may need a restack.
    live = _live((1, "a" * 40, CANON, "main"), (2, "b" * 40, "child", "squashed-parent"))
    live += [{"number": "branch:squashed-parent", "sha": "2" * 40, "ref": "squashed-parent", "base": None}]
    verdicts = {"branch:squashed-parent": "BEHAVIOUR_CONTAINED", 2: "UNPORTED_DELTA"}
    rows = {p["pr"]: p for p in lineage_map.place(live, CANON, verdicts, {}, {})["placements"]}
    assert rows["branch:squashed-parent"]["disposition"] == "EVIDENCE ONLY"
    assert (rows[2]["disposition"], rows[2]["source"]) == (None, "unplaced")


def test_a_record_that_agrees_with_the_derived_placement_does_not_hold_the_child_back():
    # Review of #330, finding 2: parent #5 is derived EVIDENCE ONLY from live facts and also has an agreeing
    # record. Its final row is derived, not a judgment, so its child is placed through it.
    live = _live((1, "a" * 40, CANON, "main"), (5, "e" * 40, "parent", "merged-parent"), (6, "f" * 40, "kid", "parent"))
    live += [{"number": "branch:merged-parent", "sha": "2" * 40, "ref": "merged-parent", "base": None}]
    verdicts = {"branch:merged-parent": "CONTAINED_BY_ANCESTRY", 5: "CONTAINED_BY_ANCESTRY", 6: "UNPORTED_DELTA"}
    record = {"placements": [{"number": 5, "head_sha": "e" * 40, "disposition": "EVIDENCE ONLY", "basis": "merged"}]}
    rows = {p["pr"]: p for p in lineage_map.place(live, CANON, verdicts, {}, record)["placements"]}
    assert (rows[5]["disposition"], rows[5]["source"]) == ("EVIDENCE ONLY", "derived")
    assert (rows[6]["disposition"], rows[6]["source"]) == ("STACKED NEXT", "derived")
    assert rows[6]["basis"] == f"based on parent, whose head {CANON} already carries"
    # a record that is the final placement still ends the walk (#277 on #245 stays unplaced)
    restack = {"placements": [{"number": 5, "head_sha": "e" * 40, "disposition": "RESTACK", "basis": "restack"}]}
    verdicts[5] = "UNPORTED_DELTA"
    rows = {p["pr"]: p for p in lineage_map.place(live, CANON, verdicts, {}, restack)["placements"]}
    assert (rows[5]["source"], rows[6]["source"]) == ("recorded", "unplaced")


def test_a_recorded_stacked_next_that_the_merged_parent_route_confirms_is_not_a_contradiction():
    # Review of #330, finding 3: the record agrees with the live facts, so no violation; the record still decides.
    live = _live((1, "a" * 40, CANON, "main"), (2, "b" * 40, "child", "merged-parent"),
                 (3, "c" * 40, "orphan", "gone-parent"))
    live += [{"number": "branch:merged-parent", "sha": "2" * 40, "ref": "merged-parent", "base": None},
             {"number": "branch:gone-parent", "sha": "3" * 40, "ref": "gone-parent", "base": None}]
    verdicts = {"branch:merged-parent": "CONTAINED_BY_ANCESTRY", "branch:gone-parent": "UNPORTED_DELTA",
                2: "UNPORTED_DELTA", 3: "UNPORTED_DELTA"}
    record = {"placements": [{"number": n, "head_sha": sha * 40, "disposition": "STACKED NEXT", "basis": "next"}
                             for n, sha in ((2, "b"), (3, "c"))]}
    out = lineage_map.place(live, CANON, verdicts, {}, record)
    rows = {p["pr"]: p for p in out["placements"]}
    assert (rows[2]["disposition"], rows[2]["source"]) == ("STACKED NEXT", "recorded")
    flagged = {(v["pr"], v["kind"]) for v in out["violations"]}
    assert (2, "contradicted") not in flagged
    # a recorded STACKED NEXT with no route to the line is still contradicted
    assert (3, "contradicted") in flagged
