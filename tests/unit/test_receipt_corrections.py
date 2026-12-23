"""Append-only receipt corrections (scripts/receipt_corrections.py, root cause 7 of #346)."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("receipt_corrections_under_test", ROOT / "scripts/receipt_corrections.py")
rc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rc)
A, B, C = "a" * 40, "b" * 40, "c" * 40
GUIDE = f"https://github.com/dababiyoda/uniimente-kernel/blob/{C}/docs/collaboration/START_HERE.md"
ME = "worker-session-01"


def receipt():
    return {"version": 2, "head_sha": B, "coordination": {"session_id": ME}, "scope": "one file",
            "read_set": [{"path": "AGENTS.md", "revision": B}, {"path": GUIDE, "revision": C}],
            "validation": [{"command": "pytest", "result": "pass", "evidence": "with X unset the file passes"}],
            "limitations": ["a", "b"]}


def body(r=None):
    return f"text\n{rc.contract.START}\n```json\n{json.dumps(r or receipt(), indent=1)}\n```\n{rc.contract.END}\n"


def comment(*items, cid=1, at="2026-12-23T15:00:00Z", edited=None, **over):
    data = {"version": 1, "receipt": rc.digest(receipt()), "session_id": ME, "reason": "I had not run it",
            "corrections": list(items)} | over
    return {"id": cid, "created_at": at, "updated_at": edited or at,
            "body": f"Correction.\n{rc.START}\n```json\n{json.dumps(data)}\n```\n{rc.END}\n"}


def basis(path=GUIDE, was="read", now="linked"):
    return {"op": "basis", "path": path, "was": was, "now": now}


def refused(*comments):
    out = rc.fold(receipt(), list(comments))
    assert not out["applied"] and out["claims"] == receipt() and len(out["inspected"]) == 2, out
    [row] = out["not_applied"]
    return row["why"]


def test_with_no_correction_every_read_stands_as_claimed():
    out = rc.fold(receipt(), [{"id": 9, "created_at": "x", "updated_at": "x", "body": "hello"}])
    assert [r["basis"] for r in out["inspected"]] == ["read", "read"] and not out["not_inspected"]
    assert not out["applied"] and not out["not_applied"]


@pytest.mark.parametrize("now", ["summarized", "inferred", "linked", "present"])
def test_a_source_not_actually_read_is_told_apart_and_stays_listed(now):
    out = rc.fold(receipt(), [comment(basis(now=now))])
    assert [r["path"] for r in out["inspected"]] == ["AGENTS.md"]
    assert out["not_inspected"] == [{"path": GUIDE, "revision": C, "basis": now, "changed_to": None}]


def test_a_correction_never_upgrades_a_source_to_read():
    first, back = comment(basis()), comment(basis(was="linked", now="read"), cid=2, at="2026-12-23T16:00:00Z")
    out = rc.fold(receipt(), [first, back])
    assert out["not_inspected"][0]["basis"] == "linked" and "cannot turn" in out["not_applied"][0]["why"]


def test_a_false_result_is_replaced_and_the_original_claim_is_kept_in_the_record():
    was = receipt()["validation"][0]["evidence"]
    out = rc.fold(receipt(), [comment({"op": "correct", "pointer": "/validation/0/evidence", "was": was,
                                       "now": "it still fails"})])
    assert out["claims"]["validation"][0]["evidence"] == "it still fails"
    assert out["applied"][0]["corrections"][0]["was"] == was


def test_a_withdrawn_claim_keeps_its_place_so_later_pointers_still_mean_the_same():
    out = rc.fold(receipt(), [comment({"op": "withdraw", "pointer": "/limitations/0", "was": "a"}),
                              comment({"op": "correct", "pointer": "/limitations/1", "was": "b", "now": "B"}, cid=2,
                                      at="2026-12-23T16:00:00Z")])
    assert out["claims"]["limitations"] == [{"withdrawn": True}, "B"] and len(out["applied"]) == 2


def test_a_changed_source_and_a_wrong_revision_are_different_things():
    out = rc.fold(receipt(), [comment({"op": "changed", "path": GUIDE, "was": C, "now": A})])
    assert out["inspected"][1] == {"path": GUIDE, "revision": C, "basis": "read", "changed_to": A}
    out = rc.fold(receipt(), [comment({"op": "correct", "pointer": "/read_set/1/revision", "was": C, "now": A})])
    assert out["inspected"][1] == {"path": GUIDE, "revision": A, "basis": "read", "changed_to": None}


def test_corrections_apply_in_time_order_each_on_the_last():
    one, two = comment(basis()), comment(basis(was="linked", now="inferred"), cid=2, at="2026-12-23T16:00:00Z")
    assert rc.fold(receipt(), [two, one])["not_inspected"][0]["basis"] == "inferred"


def test_one_bad_item_applies_none_of_its_correction():
    assert "nothing at" in refused(comment(basis(), {"op": "withdraw", "pointer": "/limitations/7", "was": "z"}))


@pytest.mark.parametrize("bad, why", [
    (comment(basis(), edited="2026-12-23T15:00:09Z"), "edited after posting"),
    (comment(basis(), session_id="someone-else"), "a dispute"),
    (comment(basis(was="linked", now="inferred")), "basis is 'read'"),
    (comment(basis(now="skimmed")), "basis must be one of"),
    (comment(basis(path="README.md")), "not in the read_set"),
    (comment({"op": "correct", "pointer": "/scope", "was": "two files", "now": "x"}), "does not repeat"),
    (comment({"op": "correct", "pointer": "/head_sha", "was": B, "now": A}), "identity"),
    (comment({"op": "correct", "pointer": "/scope", "was": "one file", "now": "one file"}), "nothing changes"),
    (comment({"op": "correct", "pointer": "/read_set/1/path", "was": GUIDE, "now": "x"}), "path stays visible"),
    (comment({"op": "withdraw", "pointer": "/read_set/1/revision", "was": C}), "with basis"),
    (comment({"op": "correct", "pointer": "/read_set/1/revision", "was": C, "now": "main"}), "full SHA"),
    (comment({"op": "changed", "path": GUIDE, "was": A, "now": B}), "last known revision"),
    (comment({"op": "correct", "pointer": "/limitations/-1", "was": "b", "now": "x"}), "nothing at"),
    (comment({"op": "erase", "pointer": "/scope", "was": "one file"}), "op must be"),
    (comment({**basis(), "extra": 1}), "fields are"),
    (comment(), "at least one correction"),
    (comment(basis(), reason=" "), "reason required"),
    (comment(basis(), version=True), "unsupported"),
    (comment(basis()) | {"body": f"{rc.START}\nnot json\n{rc.END}"}, "fenced JSON"),
    (comment(basis()) | {"body": rc.START}, "exactly one"),
    (comment(basis()) | {"body": f"{rc.START}\n```json\n[]\n```\n{rc.END}"}, "must be a JSON object"),
    (comment(basis(), note="x"), "unexpected fields"),
    (comment(basis(), receipt="latest"), "must be the digest"),
    (comment({"op": "correct", "pointer": "scope", "was": "one file", "now": "x"}), "JSON pointer such as"),
    (comment({"op": "correct", "pointer": "/scoop", "was": "one file", "now": "x"}), "nothing at"),
    (comment({"op": "correct", "pointer": "/scope/0", "was": "o", "now": "x"}), "nothing at"),
    (comment({"op": "changed", "path": GUIDE, "was": C, "now": "main"}), "another full SHA"),
    (comment({"op": "withdraw", "pointer": "/scope", "was": "one file"},
             {"op": "correct", "pointer": "/scope", "was": {"withdrawn": True}, "now": "x"}), "already withdrawn"),
])
def test_a_correction_that_does_not_hold_changes_nothing_and_is_reported(bad, why):
    assert why in refused(bad)


def test_a_correction_of_an_edited_receipt_is_kept_apart_with_the_claim_it_names():
    was = receipt()["validation"][0]["evidence"]
    note = comment({"op": "correct", "pointer": "/validation/0/evidence", "was": was, "now": "it still fails"})
    edited = receipt()
    edited["validation"][0]["evidence"] = "it still fails"       # the PR body was rewritten in place
    out = rc.fold(edited, [note])
    assert not out["applied"] and not out["not_applied"]
    assert out["for_other_versions"][0]["corrections"][0]["was"] == was


def test_the_digest_follows_content_not_layout():
    r = receipt()
    assert rc.digest(rc.receipt_of(body(r))) == rc.digest(dict(reversed(list(r.items()))))
    r["scope"] = "other"
    assert rc.digest(r) != rc.digest(receipt())


def test_a_partial_read_of_the_comments_is_refused_and_a_full_one_pages():
    many = [comment(basis(), cid=i) for i in range(101)]

    def api(count):
        def get(path):
            if "/pulls/" in path:
                return {"body": body(), "comments": count}
            page = int(path.rsplit("page=", 1)[1])
            return many[(page - 1) * 100:page * 100]
        return get
    assert len(rc.fetch("o/r", 1, api(101))[1]) == 101
    with pytest.raises(rc.CorrectionError, match="incomplete: read 101 of 102"):
        rc.fetch("o/r", 1, api(102))


def test_an_unreadable_source_or_receipt_is_refused_not_guessed(monkeypatch):
    monkeypatch.setattr(rc.subprocess, "run", lambda *a, **k: rc.subprocess.CompletedProcess(a, 1, "{}", "404"))
    with pytest.raises(rc.CorrectionError, match="could not read repos/o/r/pulls/1"):
        rc.fetch("o/r", 1)
    for reads in (None, [{"revision": B}]):
        with pytest.raises(rc.CorrectionError, match="no readable read_set"):
            rc.fold(receipt() | {"read_set": reads}, [])


def test_the_command_line_checks_a_correction_before_it_is_posted(tmp_path, capsys):
    b, c = tmp_path / "b.md", tmp_path / "c.md"
    b.write_text(body())
    c.write_text(comment(basis())["body"])
    assert rc.main(["check", "--body", str(b), "--correction", str(c)]) == 0
    assert "NOT attested" in capsys.readouterr().out
    for text, why in ((comment(basis(), receipt="sha256:" + "0" * 64)["body"], "names another receipt"),
                      ("no correction here", "exactly one"), (comment(basis(now="read"))["body"], "nothing changes")):
        c.write_text(text)
        assert rc.main(["check", "--body", str(b), "--correction", str(c)]) == 1
        assert why in capsys.readouterr().err
    assert rc.main(["digest", "--body", str(b)]) == 0 and rc.digest(receipt()) in capsys.readouterr().out


def test_the_documented_example_is_a_valid_correction():
    page = (ROOT / "docs/collaboration/RECEIPT-CORRECTIONS.md").read_text()
    data = rc.shape(rc.one_block(page, rc.START, rc.END, "correction"))
    assert {i["op"] for i in data["corrections"]} == set(rc.OPS)
    assert all(f"`{name}`" in page for name in (*rc.OPS, *rc.BASES))
