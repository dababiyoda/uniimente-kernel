"""S24.A4: a body move is detected and re-designation is asked, never assumed from stale hardware.

The designation names the embodiment it was signed on (doctor.embodiment). A boot on another embodiment records
body.moved and one founder ask; only a founder-signed BODY_DESIGNATE naming that move re-designates the body. A
DECISION cannot settle it, a device key cannot sign it, and the body re-designates, pauses or revokes nothing itself.
Every key here is a per-test key, none of it Alfonso's.
"""
from datetime import timedelta

import pytest

from greg import asks, doctor
from greg.body import MOVE_ASK, Body, open_moves, status
from greg.founder import FounderAuthError
from greg.missions import MissionError
from tests.greg_fixtures import make_body, signed

CHROMEBOOK = {"platform": "Linux", "machine": "x86_64", "device_class": "chromeos_linux",
              "host_digest": "sha256:" + "a" * 64}
NEW_LAPTOP = {"platform": "Linux", "machine": "x86_64", "device_class": "linux_other",
              "host_digest": "sha256:" + "b" * 64}
THIRD_MACHINE = {"platform": "Linux", "machine": "aarch64", "device_class": "linux_other",
                 "host_digest": "sha256:" + "c" * 64}


@pytest.fixture
def host(monkeypatch):
    """The embodiment the running process observes, as the test sets it."""
    state = {"now": dict(CHROMEBOOK)}
    monkeypatch.setattr(doctor, "embodiment", lambda paths=None: dict(state["now"]))
    return state


def designated_body(tmp_path, host):
    home, key, body_id, _ = make_body(tmp_path)
    with Body(home) as body:
        body.boot()
        result = body.apply(signed(key, body_id, "BODY_DESIGNATE", {"purpose": "first_founder_body"}))
    assert result["result"]["embodiment"] == CHROMEBOOK
    return home, key, body_id


def boot(home):
    with Body(home) as body:
        record = body.boot()
        return record, open_moves(body.journal), [e.payload for e in body.journal.replay("decision.requested")]


def test_a_boot_on_other_hardware_is_detected_and_asks_never_re_designates(tmp_path, host):
    home, key, body_id = designated_body(tmp_path, host)
    record, moves, requested = boot(home)
    assert "moved" not in record and moves == [] and requested == []     # same hardware: nothing noticed

    host["now"] = dict(NEW_LAPTOP)
    record, [move], requested = boot(home)
    assert record["moved"] == move["move_id"]
    assert move["differs"] == ["device_class", "host_digest"]
    assert move["designated"] == CHROMEBOOK and move["observed"] == NEW_LAPTOP
    [ask] = [r for r in requested if r["kind"] == MOVE_ASK]
    assert ask["request_id"] == move["request_id"] and ask["mission_id"] is None
    assert "wording_withheld" not in ask and move["move_id"] in ask["recommendation"]
    with Body(home) as body:
        [designation] = [e.payload for e in body.journal.replay("body.designated")]
    assert designation["embodiment"] == CHROMEBOOK                          # never silently carried over

    record, [again], requested = boot(home)                                  # one move, one ask, however many boots
    assert again == move and len([r for r in requested if r["kind"] == MOVE_ASK]) == 1

    shown = status(home)
    assert shown["embodiment"]["designated"] == CHROMEBOOK
    assert [m["move_id"] for m in shown["embodiment"]["moves_awaiting_redesignation"]] == [move["move_id"]]
    assert [r["request_id"] for r in shown["decisions_required"] if r["kind"] == MOVE_ASK] == [move["request_id"]]


def test_only_a_founder_signed_designation_naming_the_move_re_designates(tmp_path, host):
    home, key, body_id = designated_body(tmp_path, host)
    host["now"] = dict(NEW_LAPTOP)
    _, [move], _ = boot(home)
    with Body(home) as body:
        with pytest.raises(MissionError, match="not settled by a decision"):       # approve re-designates nothing
            body.apply(signed(key, body_id, "DECISION", {"request_id": move["request_id"], "answer": "approve"}))
        with pytest.raises(MissionError, match="already designated"):              # a plain designation is refused
            body.apply(signed(key, body_id, "BODY_DESIGNATE", {"purpose": "first_founder_body"}))
        with pytest.raises(MissionError, match="no open body move"):
            body.apply(signed(key, body_id, "BODY_DESIGNATE",
                              {"purpose": "first_founder_body", "after_move": "move-0000000000000000"}))
        with pytest.raises(MissionError, match="exactly the first founder body purpose"):
            body.apply(signed(key, body_id, "BODY_DESIGNATE", {"purpose": "first_founder_body", "after_move": 7}))
        envelope = signed(key, body_id, "BODY_DESIGNATE",
                          {"purpose": "first_founder_body", "after_move": move["move_id"]})
        result = body.apply(envelope)["result"]
        assert result["embodiment"] == NEW_LAPTOP and result["after_move"] == move["move_id"]
        assert body.apply(envelope)["status"] == "ALREADY_APPLIED"
        designations = [e.payload for e in body.journal.replay("body.designated")]
        assert [d["embodiment"] for d in designations] == [CHROMEBOOK, NEW_LAPTOP]
        assert designations[1]["redesignates"] == designations[0]["command_digest"]
        assert open_moves(body.journal) == []
    record, moves, _ = boot(home)
    assert "moved" not in record and moves == []                         # the new hardware is now the designation
    assert all(r["kind"] != MOVE_ASK for r in status(home)["decisions_required"])


def test_re_designation_refuses_hardware_the_body_no_longer_runs_on(tmp_path, host):
    home, key, body_id = designated_body(tmp_path, host)
    host["now"] = dict(NEW_LAPTOP)
    _, [move], _ = boot(home)
    host["now"] = dict(THIRD_MACHINE)                                     # moved again, not yet rebooted
    with Body(home) as body:
        with pytest.raises(MissionError, match="no longer runs on the embodiment that move observed"):
            body.apply(signed(key, body_id, "BODY_DESIGNATE",
                              {"purpose": "first_founder_body", "after_move": move["move_id"]}))
    _, [newer], _ = boot(home)                                            # the boot withdraws the stale move
    assert newer["move_id"] != move["move_id"] and newer["observed"] == THIRD_MACHINE
    assert newer["differs"] == ["machine", "device_class", "host_digest"]
    asked = [r["request_id"] for r in status(home)["decisions_required"] if r["kind"] == MOVE_ASK]
    assert asked == [newer["request_id"]]


def test_coming_back_withdraws_the_ask_and_a_second_move_asks_again(tmp_path, host):
    home, key, body_id = designated_body(tmp_path, host)
    host["now"] = dict(NEW_LAPTOP)
    _, [first], _ = boot(home)
    host["now"] = dict(CHROMEBOOK)
    record, moves, _ = boot(home)
    assert "moved" not in record and moves == []
    with Body(home) as body:
        withdrawn = {e.payload["request_id"]: e.payload["why"] for e in body.journal.replay("decision.withdrawn")}
    assert "designated embodiment again" in withdrawn[first["request_id"]]
    host["now"] = dict(NEW_LAPTOP)
    _, [second], _ = boot(home)                                            # the same move again is asked again
    assert second["move_id"] != first["move_id"] and second["observed"] == first["observed"]


def test_a_device_key_cannot_re_designate(tmp_path, host):
    from greg.founder import generate_founder_key, load_founder_key
    home, key, body_id = designated_body(tmp_path, host)
    host["now"] = dict(NEW_LAPTOP)
    _, [move], _ = boot(home)
    device_public = generate_founder_key(tmp_path / "phone.pem", None)
    device = load_founder_key(tmp_path / "phone.pem", None)
    with Body(home) as body:
        body.apply(signed(key, body_id, "DEVICE_ENROLL", {
            "public_key": device_public, "label": "test phone", "kinds": ["DECISION", "BODY_PAUSE"],
            "expires_at": (body.clock() + timedelta(days=30)).isoformat().replace("+00:00", "Z")}))
        with pytest.raises(FounderAuthError):
            body.apply(signed(device, body_id, "BODY_DESIGNATE",
                              {"purpose": "first_founder_body", "after_move": move["move_id"]}))
        with pytest.raises(MissionError, match="not settled by a decision"):
            body.apply(signed(device, body_id, "DECISION", {"request_id": move["request_id"], "answer": "approve"}))
        assert len(body.journal.replay("body.designated")) == 1 and len(open_moves(body.journal)) == 1


def test_a_designation_recorded_before_the_field_compares_only_what_it_named(tmp_path, host):
    """Append-only history: a designation without ``embodiment`` names its platform and device class only; what it
    does not name is unknown, never read as moved."""
    home, key, body_id, _ = make_body(tmp_path)
    with Body(home) as body:
        body.journal.record("body.designated", {"body_id": body_id, "platform": "Linux",
                                                "device_class": "chromeos_linux", "purpose": "first_founder_body",
                                                "command_digest": "sha256:old", "at": "2026-10-01T00:00:00Z"},
                            key=[body_id, "first"])
    record, moves, _ = boot(home)
    assert "moved" not in record and moves == []                          # machine and host id unknown: no move
    host["now"] = dict(NEW_LAPTOP)
    _, [move], _ = boot(home)
    assert move["differs"] == ["device_class"] and move["designated"] == {"platform": "Linux",
                                                                         "device_class": "chromeos_linux"}


def test_embodiment_reads_the_running_host_and_records_only_a_digest_of_its_id(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor.platform, "system", lambda: "Linux")
    monkeypatch.setattr(doctor.platform, "machine", lambda: "ARM64")
    monkeypatch.setattr(doctor, "is_crostini", lambda markers=None: False)
    machine_id = tmp_path / "machine-id"
    machine_id.write_text("0123456789abcdef0123456789abcdef\n")
    seen = doctor.embodiment(paths=(str(tmp_path / "absent"), str(machine_id)))
    assert seen["platform"] == "Linux" and seen["machine"] == "aarch64" and seen["device_class"] == "linux_other"
    assert seen["host_digest"].startswith("sha256:") and "0123456789abcdef" not in seen["host_digest"]
    machine_id.write_text("fedcba9876543210fedcba9876543210\n")
    moved = doctor.embodiment(paths=(str(machine_id),))
    assert doctor.embodiment_changes(seen, moved) == ["host_digest"]
    assert doctor.embodiment(paths=(str(tmp_path / "absent"),))["host_digest"] is None
    assert doctor.embodiment_changes(seen, {**moved, "host_digest": None}) == []   # unknown is not a move


def test_move_ask_meets_the_ask_contract_and_is_not_answerable_by_decision():
    from greg.body import move_ask
    move = {"move_id": "move-1", "request_id": "req-move-1", "differs": ["host_digest"], "designated": CHROMEBOOK,
            "observed": NEW_LAPTOP, "designation_digest": "sha256:d", "boot_id": "boot-1", "at": "2026-12-15T00:00:00Z"}
    ask = move_ask(move)
    asks.validate(ask)
    assert asks.screen(ask, ()) == []
    assert ask["authority_requested"]["spend"] == "none"


def test_a_power_loss_between_re_designation_and_withdrawal_leaves_no_ask_open(tmp_path, host, monkeypatch):
    """Review finding: the re-designation was recorded but its ask's withdrawal was not. open_moves already drops
    the move, so the next boot never reached it and the founder kept an ask nothing could settle."""
    home, key, body_id = designated_body(tmp_path, host)
    host["now"] = dict(NEW_LAPTOP)
    _, [move], _ = boot(home)
    envelope = signed(key, body_id, "BODY_DESIGNATE", {"purpose": "first_founder_body", "after_move": move["move_id"]})
    with Body(home) as body:
        record = body.journal.record

        def power_loss(kind, data, **kw):
            if kind == "decision.withdrawn":
                raise RuntimeError("power lost before the withdrawal was durable")
            return record(kind, data, **kw)

        monkeypatch.setattr(body.journal, "record", power_loss)
        with pytest.raises(RuntimeError, match="power lost"):
            body.apply(envelope)
        assert len(body.journal.replay("body.designated")) == 2 and body.journal.replay("decision.withdrawn") == []
    record_, moves, _ = boot(home)                                          # the next boot settles it
    assert "moved" not in record_ and moves == []
    assert all(r["kind"] != MOVE_ASK for r in status(home)["decisions_required"])
    with Body(home) as body:
        [withdrawal] = [e.payload for e in body.journal.replay("decision.withdrawn")]
        assert withdrawal["request_id"] == move["request_id"] and withdrawal["evidence"]["move_id"] == move["move_id"]
        assert body.apply(envelope)["status"] == "APPLIED"            # the interrupted acceptance finishes once
        assert body.apply(envelope)["status"] == "ALREADY_APPLIED"
        assert len(body.journal.replay("decision.withdrawn")) == 1


def test_a_mac_records_a_digest_of_its_platform_uuid_so_a_mac_to_mac_move_is_noticed(tmp_path, monkeypatch):
    """Review finding: macOS has no machine-id file, so every Mac recorded host_digest None and a move from one Mac
    to another on the same CPU was not noticed. The IOPlatformUUID is read through ioreg; only its digest is kept."""
    import subprocess
    uuid = {"now": "11111111-2222-3333-4444-555555555555"}
    calls = []

    def ioreg(argv, **kw):
        calls.append(argv)
        out = f'+-o J314sAP  <class IOPlatformExpertDevice>\n    "IOPlatformUUID" = "{uuid["now"]}"\n'
        return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")

    monkeypatch.setattr(doctor.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(doctor.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(doctor.subprocess, "run", ioreg)
    absent = (str(tmp_path / "absent"),)
    first = doctor.embodiment(paths=absent)
    assert first["device_class"] == "macos" and first["machine"] == "aarch64"
    assert first["host_digest"].startswith("sha256:") and uuid["now"] not in first["host_digest"]
    assert calls and calls[0][0] == "ioreg"
    uuid["now"] = "66666666-7777-8888-9999-000000000000"
    assert doctor.embodiment_changes(first, doctor.embodiment(paths=absent)) == ["host_digest"]

    def unavailable(argv, **kw):
        raise OSError("no ioreg")

    monkeypatch.setattr(doctor.subprocess, "run", unavailable)
    assert doctor.embodiment(paths=absent)["host_digest"] is None            # unknown, never assumed the same
