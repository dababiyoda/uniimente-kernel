"""One command runs three real organs on new signals and puts gradeable briefs on the desk (WO-0013).

Skipped without real organ checkouts, unless UNIIMENTE_REQUIRE_ORGANS=1 (tests/organ_requirement.py). The signals are
labelled synthetic, the founder key is each rehearsal body's own throwaway key, and nothing is published anywhere.
"""
from __future__ import annotations

from http.cookiejar import CookieJar
import hashlib
import html
import json
import os
from pathlib import Path
import shutil
import socket
import threading
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, build_opener

import pytest

from greg import brief_forms, cycle, grading
from greg.body import Body, Layout, observe, send_signed
from greg.console import Console, render_grading_desk, serve
from greg.founder import generate_founder_key, load_founder_key
from greg.metrics import REHEARSAL_MARK
from tests.greg_fixtures import make_body
from tests.organ_requirement import absent, require_organs

SIGNALS = Path(__file__).resolve().parents[1] / "fixtures" / "graded_cycle_signals"


@pytest.fixture(scope="module")
def organs():
    rs, wmi, dbk = require_organs("GREG_TEST_RAILSCOUT", "GREG_TEST_WMI", "GREG_TEST_DALEOBANKS")
    python = Path(os.environ.get("GREG_TEST_DALEOBANKS_PYTHON") or dbk / ".venv/bin/python")
    if not python.exists():
        absent(f"no DALEOBANKS interpreter at {python}")
    return {"railscout": rs, "wmi": wmi, "daleobanks": dbk}, python


def command(home, organs, signals, *extra):
    roots, python = organs
    return cycle.main(["run", "--home", str(home), "--railscout", str(roots["railscout"]), "--wmi", str(roots["wmi"]),
                       "--daleobanks", str(roots["daleobanks"]), "--daleobanks-python", str(python),
                       "--signals", str(signals), *extra])


@pytest.fixture(scope="module")
def ran(organs, tmp_path_factory):
    """One run of the command on the two synthetic signals. Tests that change the body copy it first."""
    import contextlib
    import io
    home, out = tmp_path_factory.mktemp("cycle") / "body", io.StringIO()
    with contextlib.redirect_stdout(out):
        assert command(home, organs, SIGNALS) == 0, out.getvalue()
    return home, out.getvalue()


@pytest.fixture
def copied(ran, tmp_path):
    shutil.copytree(ran[0], tmp_path / "body")
    shutil.copy(cycle._key_file(ran[0]), cycle._key_file(tmp_path / "body"))
    return tmp_path / "body"


def key_of(home):
    return load_founder_key(cycle._key_file(home), None)


def grade(home, key, item_id, verdict):
    with observe(home) as journal:
        event = journal.retained(grading.ITEM_EVENT, item_id)
    send_signed(home, key, "CRITIQUE", {"target_event_id": event.event_id, "verdict": verdict,
                                        "evidence_type": "founder_judgment", "text": "test grade"})


def learned(home):
    with observe(home) as journal:
        return [e.payload for e in journal.replay(cycle.LEARNED_EVENT)]


def test_the_command_finishes_both_signals_and_reports_no_outside_effect(ran):
    home, out = ran
    assert out.count("ACHIEVED and VERIFIED") == 2
    assert "Signals finished: 2, failed: 0. Briefs waiting for your grade: 4. External effects: 0" in out
    with observe(home) as journal:
        appraised = {e.payload["mission_id"]: e.payload["verdict"] for e in journal.replay("mission.appraised")}
        assert len(appraised) == 4 and set(appraised.values()) == {"VERIFIED"}
        assert len(grading.desk_snapshot(journal)["pending"]) == 4


def ordinary_words(folder):
    """The orchard signal with words DALEOBANKS's rules for public posts refuse: fraud, pilot, solution, something."""
    shutil.copytree(SIGNALS / "synthetic-orchard", folder)
    source, manifest = folder / "manager.txt", folder / "manifest.json"
    source.write_text("The manager said something is always late, but no payment was refused because of one.\n")
    signal = json.loads(manifest.read_text())
    signal["question"] = "Would a pilot solution find invoice fraud in orchard co-operatives?"
    signal["sources"][1]["sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
    signal["claims"][1]["excerpt"] = "something is always late, but no payment was refused because of one"
    manifest.write_text(json.dumps(signal))


def test_railscouts_own_example_and_ordinary_words_reach_the_desk_with_the_style_findings_shown(organs, tmp_path, capsys):
    signals, home = tmp_path / "signals", tmp_path / "body"
    shutil.copytree(organs[0]["railscout"] / "examples" / "project-source-packet", signals / "shipped")
    ordinary_words(signals / "words")
    assert command(home, organs, signals) == 0
    out = capsys.readouterr().out
    assert "Signals finished: 2, failed: 0. Briefs waiting for your grade: 4. External effects: 0" in out
    assert "shown only: DALEOBANKS Critic blocking: missing_too_many_elements" in out
    assert "shown only: DALEOBANKS EthicsGuard:" in out and "fraud" in out and "no_specifics" in out
    assert "BLOCKED" not in out
    page = html.unescape(render_grading_desk(Console(home)).decode())
    shown = [line.split("shown only: ")[1] for line in out.splitlines() if "shown only: " in line]
    assert shown and all(finding in page for finding in shown)      # the desk shows what the command printed


def test_an_unsupported_figure_still_blocks_a_brief_and_the_reason_is_printed(organs, tmp_path, monkeypatch, capsys):
    signals, home, render = tmp_path / "signals", tmp_path / "body", brief_forms.render
    shutil.copytree(SIGNALS / "synthetic-orchard", signals / "one")
    monkeypatch.setattr(brief_forms, "render", lambda *a, **k: render(*a, **k) + " It is worth 987654 a year.")
    for _ in range(2):                                          # and again on a second run
        assert command(home, organs, signals) == 1
        out = capsys.readouterr().out
        assert "BLOCKED by: figures not found in the source: ['987654']" in out and "To retry" in out
    with observe(home) as journal:
        assert not journal.replay(grading.ITEM_EVENT)


def test_stop_already_in_force_starts_no_interpreter(copied, organs, monkeypatch, capsys):
    Layout(copied).stop_file.touch()
    monkeypatch.setattr(cycle.subprocess, "run", lambda *a, **k: pytest.fail("a process was started"))
    monkeypatch.setattr(cycle, "_git_head", lambda root: "commit")
    assert command(copied, organs, SIGNALS) == 3
    assert capsys.readouterr().out.startswith("Stopped: STOP is in force")


def test_a_form_that_changed_nothing_is_said(copied, organs, capsys):
    assert command(copied, organs, SIGNALS, "--form", "objection_first") == 0
    assert "--form objection_first changed nothing" in capsys.readouterr().out
    with observe(copied) as journal:
        assert cycle.current_form(journal) == brief_forms.DEFAULT_FORM


def test_a_path_through_a_link_is_the_same_folder(copied, organs, tmp_path):
    (tmp_path / "linked").symlink_to(SIGNALS)
    assert cycle.run(copied, *organs, tmp_path / "linked", say=lambda line: None) == 0


def test_a_brief_altered_after_the_check_does_not_reach_the_desk(organs, tmp_path):
    home, altered = tmp_path / "body", []

    def say(line):
        if "briefs checked" in line:
            for path in Layout(home).workspace.rglob("brief-a.txt"):
                path.write_text(path.read_text() + " One more claim.")
                altered.append(path)
    with pytest.raises(cycle.CycleRefused, match="not the brief that was signed"):
        cycle.run(home, *organs, SIGNALS, say=say)
    assert altered
    with observe(home) as journal:
        assert not [e for e in journal.replay(grading.ITEM_EVENT) if "One more claim" in e.payload["summary"]]


def test_a_guess_recorded_after_the_grade_does_not_count_for_the_critic(tmp_path):
    home = tmp_path / "body"
    cycle._create(home, [SIGNALS])
    _history(home, 0)
    with Body(home) as body:
        body.boot()
        body.tick()
        assert body.journal.replay(grading.GRADED_EVENT)
        body.journal.record(grading.CRITIC_EVENT, {"item_id": "history-0-current", "critic_actor": cycle.CRITIC,
                                                   "critic_verdict": "reject", "critic_score": 0.9}, key="late")
        assert cycle.critic_pairs(body.journal, synthetic=True) == []


def test_briefs_differ_by_signal_and_each_hash_is_the_retained_file(ran):
    home, _ = ran
    with observe(home) as journal:
        items = [e.payload for e in journal.replay(grading.ITEM_EVENT)]
        cards = {e.payload["item_id"]: e.payload for e in journal.replay(cycle.BRIEF_EVENT)}
        for item in items:
            action = journal.replay("mission.action")
            action = next(e for e in action if e.event_id == item["target_event_id"])
            file = Path(journal.ledger.find(action.payload["receipt"]).payload["result"]["output"]["path"])
            assert "sha256:" + hashlib.sha256(file.read_bytes()).hexdigest() == item["artifact_sha256"]
            assert file.read_text() == item["summary"] and item["summary"].startswith("[SYNTHETIC TEST SIGNAL]")
            assert journal.ledger.find(cards[item["item_id"]]["assessment_receipt"]).record_type == "receipt"
            # the item does not name its form, and the critic's guess is not shown beside it
            assert item["critic_verdict"] is None and not any(f in json.dumps(item) for f in brief_forms.FORMS)
            assert item["tuple"] == {"capability": "fs.write", "action_class": "internal_write",
                                     "target_pattern": "workspace:*", "budget_band": "$0"}
    assert len({i["summary"] for i in items}) == 4
    facts = {i["mission_id"]: set() for i in items}
    for i in items:
        facts[i["mission_id"]].add(brief_forms.facts_of(i["summary"]))
    assert all(len(f) == 1 and None not in f for f in facts.values()) and len(set(map(str, facts.values()))) == 2


def test_no_publish_action_request_or_grant_exists(ran):
    home, _ = ran
    with observe(home) as journal:
        assert {e.payload["capability"] for e in journal.replay("mission.action")} == {"venture.assess", "fs.write"}
        assert not journal.replay("decision.")
        for spec in cycle._registered(journal).values():
            assert "publish" not in json.dumps([spec["strategies"], spec["success_checks"], spec["light_cone"]])
            assert spec["light_cone"]["budget_usd"] == 0
            assert spec["light_cone"]["max_consequence_class"] == "internal_write"
    assert "daleobanks.publish" not in Layout(home).ledger.read_text()


def test_a_repeated_signal_does_no_new_work(copied, organs, capsys):
    with observe(copied) as journal:
        before = len(journal.replay("mission.action")), len(journal.replay(grading.ITEM_EVENT))
    assert command(copied, organs, SIGNALS) == 0
    assert capsys.readouterr().out.count("already on the desk") == 2
    with observe(copied) as journal:
        assert before == (len(journal.replay("mission.action")), len(journal.replay(grading.ITEM_EVENT)))


@pytest.mark.parametrize("name, value", [("LIVE", "true"), ("X_API_KEY", "not-a-real-key")])
def test_live_or_a_credential_refuses_before_any_organ_starts(organs, tmp_path, monkeypatch, capsys, name, value):
    monkeypatch.setenv(name, value)
    monkeypatch.setattr(cycle.subprocess, "run", lambda *a, **k: pytest.fail("an organ was started"))
    assert command(tmp_path / "body", organs, SIGNALS) == 2
    said = capsys.readouterr().out
    assert said.startswith(f"Refused: {name} is set") and "not-a-real-key" not in said
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("how", ["file", "signed"])
@pytest.mark.parametrize("after", ["assessed by", "briefs checked"])
def test_stop_prevents_the_next_organ_call_and_any_later_desk_item(organs, tmp_path, how, after):
    home, (roots, python) = tmp_path / "body", organs

    def say(line):
        if after in line:
            Layout(home).stop_file.touch() if how == "file" else send_signed(home, key_of(home), "BODY_STOP", {})
    with pytest.raises(cycle.CycleStopped):
        cycle.run(home, roots, python, SIGNALS, say=say)
    with observe(home) as journal:
        done = [e.payload["capability"] for e in journal.replay("mission.action")]
        assert done == (["venture.assess"] if after == "assessed by" else ["venture.assess", "fs.write", "fs.write"])
        assert not journal.replay(grading.ITEM_EVENT) and not journal.replay(cycle.BRIEF_EVENT)
    assert command(home, organs, SIGNALS) == 3                  # it stays stopped


def test_a_grade_posted_at_the_desk_changes_what_was_learned_and_a_wrong_key_changes_nothing(copied):
    with observe(copied) as journal:
        items = [e.payload["item_id"] for e in journal.replay(grading.ITEM_EVENT)]
    stranger = load_founder_key(_new_key(copied.parent), None)
    grade(copied, stranger, items[0], "reject")
    unsigned = {"kind": "CRITIQUE", "body": {"target_event_id": "x", "verdict": "reject"}}
    (Layout(copied).inbox / "unsigned.json").write_text(json.dumps(unsigned))
    cycle.learn(copied, say=lambda line: None)
    assert learned(copied) == []

    console = Console(copied, key=key_of(copied))
    server = serve(console, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        browser, port = build_opener(HTTPCookieProcessor(CookieJar())), server.server_address[1]
        browser.open(console.owner_url(port)).read()
        desk = f"http://127.0.0.1:{port}{console.owner_path}grading"
        page = browser.open(desk).read().decode()
        assert "SYNTHETIC TEST SIGNAL" in page and not any(f in page for f in brief_forms.FORMS)
        form = {"item_id": items[0], "verdict": "approve", "reason": "clear"}
        with pytest.raises(HTTPError):
            browser.open(desk + "/grade", urlencode({**form, "csrf": "wrong"}).encode())
        browser.open(desk + "/grade", urlencode({**form, "csrf": console.csrf}).encode()).read()
    finally:
        server.shutdown()
        server.server_close()
    said = []
    cycle.learn(copied, say=said.append)
    state, = learned(copied)
    assert state["signals"] == "synthetic" and state["has_effect"] is False
    assert state["state"]["graded_signals"] == 1 and state["state"]["critic"]["graded"] == 1
    assert "Too early" in said[0] and "SYNTHETIC" in said[0]
    with observe(copied) as journal:
        at = journal.positions("")
        graded, = journal.replay(grading.GRADED_EVENT)
        guess = next(e for e in journal.replay(grading.CRITIC_EVENT) if e.payload["item_id"] == items[0])
        assert at[guess.event_id] < at[graded.event_id]
    cycle.learn(copied, say=said.append)
    assert len(learned(copied)) == 1                            # nothing new, nothing recorded


def test_a_port_in_use_is_a_plain_refusal_and_not_a_traceback(copied, organs, capsys):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        assert command(copied, organs, SIGNALS, "--console", str(port)) == 2
    assert f"Refused: the desk cannot open on port {port}" in capsys.readouterr().out


def _new_key(folder):
    generate_founder_key(folder / "stranger.pem", None)
    return folder / "stranger.pem"


def _history(home, wins):
    """Desk history as the cycle writes it, for signals not run here, each graded by a signed command."""
    plan = [("fit", f) for f in ("next_action_first", "objection_first") * 2] + [("later", "next_action_first")] * wins
    tuple_ = {"capability": "fs.write", "action_class": "internal_write", "target_pattern": "workspace:*",
              "budget_band": "$0"}
    grades = []
    with Body(home) as body:
        for n, (phase, other) in enumerate(plan):
            for role, form in (("current", "verdict_first"), ("challenger", other)):
                item = f"history-{n}-{role}"
                body.journal.record(cycle.BRIEF_EVENT, {"item_id": item, "mission_id": f"m:brief-history-{n}",
                                                        "form": form, "role": role, "phase": phase, "synthetic": True,
                                                        "assessment_receipt": "none", "brief_receipt": "none"}, key=item)
                grading.submit_item(body.journal, organ=cycle.ORGAN, tuple_=tuple_, artifact_sha256="sha256:0",
                                    summary=f"history {n} {role}\n\nVERDICT: no. WHY: x.\nNOT EVIDENCED: y.",
                                    producer_actor=cycle.PRODUCER, now=body.clock(), item_id=item)
                better = role == "challenger" and other == "next_action_first"
                grades.append((item, "accept" if better else "reject"))
    for item, verdict in grades:
        grade(home, key_of(home), item, verdict)


def test_a_proposal_changes_nothing_until_a_signed_mission_names_the_form(organs, tmp_path, capsys):
    signals = tmp_path / "signals"
    names = ["synthetic-harbour", "synthetic-orchard"]
    signals.mkdir()
    for name in names[:1]:
        shutil.copytree(SIGNALS / name, signals / name)
    home, (roots, python) = tmp_path / "body", organs
    cycle._create(home, [*roots.values(), python.parent.parent, signals])
    _history(home, 5)
    state = cycle.learn(home)["synthetic"]
    assert state["proposal"]["form"] == "next_action_first" and state["proposal"]["counts"]["wins"] == 5
    assert "PROPOSAL ONLY" in capsys.readouterr().out

    def last_brief():
        with observe(home) as journal:
            return cycle.current_form(journal), [cycle._role(s) for s in list(cycle._registered(journal).values())[-1]["strategies"]]
    assert command(home, organs, signals) == 0
    assert last_brief() == ("verdict_first", [("verdict_first", "current", "single")])

    shutil.copytree(SIGNALS / names[1], signals / names[1])
    assert command(home, organs, signals, "--form", "next_action_first") == 0
    form, roles = last_brief()
    assert form == "next_action_first"                          # and the replaced form is now the one it is tested against
    assert sorted(roles) == [("next_action_first", "current", "later"), ("verdict_first", "challenger", "later")]


def test_on_a_real_body_it_only_prints_the_mission_to_sign(organs, tmp_path, capsys):
    home, *_ = make_body(tmp_path, read_roots=[*organs[0].values(), SIGNALS])
    before = {p: p.read_bytes() for p in home.rglob("*") if p.is_file()}
    assert command(home, organs, SIGNALS, "--form", "objection_first") == 0
    out = capsys.readouterr().out
    assert "is not a rehearsal body" in out and '"mission_id": "m:venture-' in out
    assert {p: p.read_bytes() for p in home.rglob("*") if p.is_file()} == before


def test_on_a_real_body_an_assessed_signal_prints_the_brief_with_its_form_and_no_standing_write(organs, tmp_path):
    home, (roots, python) = tmp_path / "body", organs
    with pytest.raises(cycle.CycleStopped):
        cycle.run(home, roots, python, SIGNALS, say=lambda line: "assessed by" in line and Layout(home).stop_file.touch())
    config = json.loads((home / "body.json").read_text())
    config.pop(REHEARSAL_MARK)                                  # the same history on a body that is not a rehearsal
    (home / "body.json").write_text(json.dumps(config))
    said = []
    assert cycle.run(home, roots, python, SIGNALS, form="objection_first", say=said.append) == 0
    spec = next(json.loads(x) for x in said if '"m:brief-' in x)
    write, = spec["strategies"]
    assert write["rationale"] == "brief form objection_first, role current, phase single"
    assert "fs.write" not in spec["light_cone"]["capabilities"]     # so each write still asks the founder
    with observe(home) as journal:
        assert not any(m.startswith("m:brief-") for m in cycle._registered(journal))


def _killed(tmp_path, organs, where, *, after=False):
    """Run the command in a child that dies, with no clean-up at all, just before (or after) that call."""
    owner, name, calls = where
    if os.fork() == 0:
        real, seen = getattr(owner, name), []

        def dies(*args, **kwargs):
            seen.append(1)
            result = real(*args, **kwargs) if after or len(seen) < calls else None
            if len(seen) >= calls:
                os._exit(9)
            return result
        setattr(owner, name, dies)
        command(tmp_path / "body", organs, SIGNALS / "synthetic-orchard")
        os._exit(0)
    assert os.waitstatus_to_exitcode(os.wait()[1]) == 9


@pytest.mark.parametrize("name", ["mark_body", "_move_key_out"])
def test_a_crash_during_setup_leaves_a_folder_the_next_run_can_use(organs, tmp_path, name):
    from greg import rehearsal
    _killed(tmp_path, organs, (rehearsal if name == "mark_body" else cycle, name, 1))
    home = tmp_path / "body"
    assert home.exists() is (name == "_move_key_out") and not cycle._key_file(home).exists()
    assert command(home, organs, SIGNALS / "synthetic-orchard") == 0
    assert cycle._key_file(home).stat().st_mode & 0o077 == 0 and not (home / cycle.SETUP_KEY).exists()
    assert json.loads((home / "body.json").read_text())["deliver_root"] == str(home / "deliveries")


def test_work_a_crash_cut_off_is_done_again_as_a_new_mission_that_names_it(organs, tmp_path, capsys):
    from greg import ventures
    _killed(tmp_path, organs, (ventures, "_organ", 1))
    home = tmp_path / "body"
    assert command(home, organs, SIGNALS / "synthetic-orchard") == 0
    with observe(home) as journal:
        specs = [e.payload["spec"] for e in journal.replay("mission.registered")]
        first, again = [s for s in specs if s["mission_id"].startswith("m:venture-")]
        assert again["mission_id"] == first["mission_id"] + "-try2"
        assert f"(Again: {first['mission_id']} was cut off" in again["founder_expression"]
        assert cycle._done(journal, first["mission_id"], "assess-venture") is None       # never rewritten as done
        assert len(grading.desk_snapshot(journal)["pending"]) == 2
    capsys.readouterr()
    assert command(home, organs, SIGNALS / "synthetic-orchard") == 0
    assert "already on the desk" in capsys.readouterr().out


def test_work_that_is_cut_off_every_time_is_given_up_and_said(monkeypatch):
    tried = []
    monkeypatch.setattr(cycle, "_run_try", lambda home, key, body, spec: (tried.append(spec), ("ACTIVE", "was cut off"))[1])
    monkeypatch.setattr(cycle, "_go_on", lambda body: None)
    verdict, last = cycle._run_mission(None, None, None, {"mission_id": "m:x", "founder_expression": "Do it.",
                                                          "strategies": [], "light_cone": {"horizon": "old"}})
    assert [t["mission_id"] for t in tried] == ["m:x", "m:x-try2", "m:x-try3"] and "not finished in 3 tries" in verdict
    assert last["founder_expression"] == "Do it. (Again: m:x-try2 was cut off.)"
    assert last["light_cone"]["horizon"] > "2026"


def test_a_memo_left_without_a_receipt_is_set_aside_and_never_counted_as_the_next_tries_work(organs, tmp_path, capsys):
    from greg import ventures
    _killed(tmp_path, organs, (ventures, "_deliver", 1), after=True)
    home = tmp_path / "body"
    folder = home / "deliveries" / "ventures"
    left = next(folder.glob("venture-*.md")).read_bytes()
    assert command(home, organs, SIGNALS / "synthetic-orchard") == 0
    aside, = folder.glob("*.unfinished-try-*")
    assert aside.read_bytes() == left and len(list(folder.glob("venture-*.md"))) == 1
    with observe(home) as journal:
        again, = [m for m in cycle._registered(journal) if m.startswith("m:venture-") and m.endswith("-try2")]
        assert cycle._done(journal, again, "assess-venture") is not None
        assert len(grading.desk_snapshot(journal)["pending"]) == 2


def test_an_old_brief_finished_late_does_not_undo_a_newer_choice_of_form(organs, tmp_path):
    _killed(tmp_path, organs, (cycle, "check_findings", 1))          # both missions signed; nothing on the desk yet
    home = tmp_path / "body"
    with Body(home) as body:
        known = cycle._registered(body.journal)
        old = next(s for m, s in known.items() if m.startswith("m:brief-"))
        for mission_id, form in (("m:brief-newer", "objection_first"), (old["mission_id"] + "-try2", None)):
            spec = json.loads(json.dumps({**old, "mission_id": mission_id}))
            if form:
                for strategy in spec["strategies"]:
                    strategy["rationale"] = f"brief form {form}, role current, phase later"
            body.journal.record("mission.registered", {"mission_id": mission_id, "spec": spec}, key=mission_id)
        assert cycle.current_form(body.journal) == "objection_first"


def test_a_mission_whose_time_ran_out_is_signed_again_with_new_time(organs, tmp_path, monkeypatch):
    import time
    from greg.missions import MissionEngine
    from datetime import datetime, timedelta, timezone
    from greg import templates
    real = templates._horizon
    soon = lambda days: (datetime.now(timezone.utc) + timedelta(seconds=4)).isoformat().replace("+00:00", "Z")
    monkeypatch.setattr(templates, "_horizon", soon)
    _killed(tmp_path, organs, (MissionEngine, "tick", 2))            # signed, not started
    monkeypatch.setattr(templates, "_horizon", real)
    time.sleep(4)
    home = tmp_path / "body"
    assert command(home, organs, SIGNALS / "synthetic-orchard") == 0
    with observe(home) as journal:
        again, = [s for m, s in cycle._registered(journal).items() if m.endswith("-try2")]
        assert again["founder_expression"].endswith("ran out of time.)")


def test_learning_goes_on_with_no_unfinished_mission(organs, tmp_path, monkeypatch):
    from greg import ventures
    _killed(tmp_path, organs, (Body, "tick", 2))
    home = tmp_path / "body"
    monkeypatch.setattr(ventures, "_organ", lambda *a, **k: pytest.fail("learning started an organ"))
    cycle.learn(home, say=lambda line: None)
    with observe(home) as journal:
        assert not journal.replay("mission.action")


def test_a_grade_not_proven_to_be_the_founders_teaches_nothing(copied):
    with Body(copied) as body:
        for item in grading.desk_snapshot(body.journal)["pending"]:
            grading.record_grade(body.journal, item["item_id"], "approve", reason="", actor="someone-else", now=body.clock())
        assert all(not row["grades"] for row in cycle.rows(body.journal, synthetic=True))
        assert cycle.critic_pairs(body.journal, synthetic=True) == []


def test_a_signal_with_cost_figures_finishes_and_a_later_crash_touches_only_its_own_memo(organs, tmp_path):
    """Its mission also holds calculations that its own checks answer, so they never get a receipt."""
    from tests.unit.test_greg_ventures import ECONOMICS
    signals, home = tmp_path / "signals", tmp_path / "body"
    shutil.copytree(SIGNALS / "synthetic-orchard", signals)
    (signals / "economics.json").write_text(json.dumps(ECONOMICS))
    assert command(home, organs, signals) == 0
    with observe(home) as journal:
        assert not [m for m in cycle._registered(journal) if cycle.TRY.search(m)]
        assert len(grading.desk_snapshot(journal)["pending"]) == 2
        spec = next(s for m, s in cycle._registered(journal).items() if m.startswith("m:venture-"))
        briefs = [e.payload for e in journal.replay(cycle.BRIEF_EVENT)]
        signed = cycle._registered(journal)[briefs[0]["mission_id"]]["intended_effect"]
        assert all(b["assessment_receipt"] in signed for b in briefs)
    other = json.loads(json.dumps(spec))
    for strategy in other["strategies"]:
        strategy["params"]["economics_sha256"] = "sha256:" + "0" * 64
    folder = home / "deliveries" / "ventures"
    with Body(home) as body:
        cycle._set_memo_aside(body, other)
        assert len(list(folder.glob("venture-*.md"))) == 1
        cycle._set_memo_aside(body, spec)
        assert not list(folder.glob("venture-*.md")) and len(list(folder.glob("*.unfinished-try-*"))) == 1
