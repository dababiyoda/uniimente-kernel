"""Capability Genesis's package route, attached by the founder through the console, on a supervised body.

Acceptance gap C.G10: BODY_VERIFIED reached only the installed-binary route with auto_attach. Here the
body runs as its own OS process under supervisord (the systemd user unit's stand-in, as in
test_greg_chromebook_rehearsal.py), the founder asks in plain words through `greg console` for a shortest
route, Genesis finds an installed open-source package (networkx), pins it on a Mechanism Card, qualifies
it against GREG's own oracle and asks for an attach. The body is killed with SIGKILL while it waits, the
supervisor restarts it, and the founder signs CAPABILITY_ATTACH through the console's /attach form. The
ledger, read from outside the process, must then show the route, the card, the founder's attach and the
certified answer, and no answer before the attach.

The founder key is a per-test key without a passphrase, not Alfonso's: this is BODY_VERIFIED, never
FOUNDER_ACCEPTED, and VEPMC is not moved by it.
"""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys

import pytest

from greg import service
from tests.integration.test_greg_body_supervised import events, greg, heartbeat, history, supervisor_endpoint, wait_for
from tests.integration.test_greg_product_path import console, free_port, http
from tests.supervisor_requirement import require_supervisord

pytest.importorskip("networkx")

ROOT = Path(__file__).resolve().parents[2]
ROUTE = "Warehouse to Hub: 4 miles. Hub to Store: 3. Warehouse to Store: 9. Shortest route from Warehouse to Store."
CID = "acquired.graph.shortest_path.networkx"


@pytest.fixture(autouse=True)
def supervisor_on_path():
    require_supervisord("supervisord stands in for the systemd user unit")


def package_route_record(home):
    """What the ledger, read from outside the body, says about the shortest-route genesis and its answer.

    Each item keeps its ledger sequence number, so order is read from the chain itself, not from clocks."""
    ledger, _journal = history(home)
    try:
        out = {"routes": [], "verified": [], "states": [], "receipts": [], "appraisals": []}
        for rec in ledger.records:
            p = rec.payload
            if rec.record_type == "receipt":
                output = (p.get("result") or {}).get("output")
                if isinstance(output, dict) and output.get("certified"):
                    out["receipts"].append((rec.seq, output))
                continue
            if rec.record_type != "event" or not isinstance(p, dict):
                continue
            kind, body = p.get("type"), p.get("payload") or {}
            if kind == "greg.genesis.route":
                out["routes"].append((rec.seq, body))
            elif kind == "greg.genesis.verified" and body.get("capability_id") == CID:
                out["verified"].append((rec.seq, body))
            elif kind == "greg.capability.state" and body.get("capability_id") == CID:
                out["states"].append((rec.seq, body))
            elif kind == "greg.mission.appraised":
                out["appraisals"].append((rec.seq, body))
        return out
    finally:
        ledger.close()


def assert_package_route_closed_by_founder_attach(record):
    """The C.G10 assertions, applied to a ledger record (kept apart so a mutant record can be checked too)."""
    routes = [b for _, b in record["routes"]]
    kinds = [(b["route"], b["result"]) for b in routes]
    # Membership and relative order only: a route added between verified_detached and installed_package
    # (draft #451's composition route) keeps every one of these true.
    assert any(k == "existing_project" for k, _ in kinds), kinds
    assert ("installed_package", "acquired") in kinds, kinds
    first_project = next(i for i, (k, _) in enumerate(kinds) if k == "existing_project")
    acquired = kinds.index(("installed_package", "acquired"))
    assert first_project < acquired, kinds
    assert routes[acquired]["capability_id"] == CID
    assert not any(k == "builder" for k, _ in kinds), kinds          # nothing was hand-built
    passed = [b for _, b in record["verified"] if b["passed"] is True]
    assert passed, record["verified"]
    card = passed[-1]["mechanism"]
    assert card["license"] == "BSD-3-Clause", card
    assert re.fullmatch(r"[0-9a-f]{64}", card["package_digest"]), card
    attached = [(seq, s) for seq, s in record["states"] if s["state"] == "ATTACHED"]
    assert attached, record["states"]
    assert all(s.get("by") == "founder command" for _, s in attached), attached
    attach_seq = attached[0][0]
    assert record["receipts"], "no certified answer was recorded"
    assert all(seq > attach_seq for seq, _ in record["receipts"]), "an answer was recorded before the attach"
    answer = record["receipts"][-1][1]
    assert answer["distance"] == 7 and answer["path"] == ["Warehouse", "Hub", "Store"], answer
    assert answer["engine"].startswith("networkx ") and answer["authority_created"] is False


def test_the_package_route_is_attached_by_the_founder_through_the_console_on_a_supervised_body(tmp_path):
    home, data, key = tmp_path / "body", tmp_path / "data", tmp_path / "founder.pem"
    data.mkdir()
    greg(home, "init", "--read-root", str(data))
    public = greg(home, "founder", "keygen", "--key", str(key), "--no-passphrase").stdout.strip()
    greg(home, "founder", "enroll", "--pubkey", public)

    conf = tmp_path / "supervisord.conf"
    (home / "logs").mkdir(exist_ok=True)
    server, ctl = supervisor_endpoint(tmp_path)
    conf.write_text(
        f"[supervisord]\nnodaemon=true\nlogfile={tmp_path / 'supervisord.log'}\npidfile={tmp_path / 'sd.pid'}\n"
        + server
        + "[rpcinterface:supervisor]\nsupervisor.rpcinterface_factory = supervisor.rpcinterface:make_main_rpcinterface\n"
        + ctl + service.supervisord_program(home, sys.executable, tick_seconds=0.3))
    supervisor = subprocess.Popen(["supervisord", "-c", str(conf)], cwd=ROOT,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    port, ui = free_port(), None

    def close(proc):
        proc.terminate()
        proc.wait(10)

    def csrf():
        return re.search(r"name=csrf value='([^']+)'", http(port, "/")[1]).group(1)

    try:
        first = wait_for(lambda: heartbeat(home)["state"] == "RUNNING" and heartbeat(home), what="body start")

        # The founder asks in plain words, reviews and signs; no auto_attach is in what is signed.
        ui = console(home, key, port)
        token = csrf()
        url, review = http(port, "/ask", {"csrf": token, "text": ROUTE})
        assert "graph.shortest_path" in review
        http(port, "/sign", {"csrf": token, "proposal": url.rsplit("/", 1)[1]})
        close(ui); ui = None
        mission = wait_for(lambda: [m for m in events(home, "mission.registered")], what="mission registered")[0]
        assert "auto_attach" not in json.dumps(mission)

        ask = wait_for(lambda: [r for r in events(home, "decision.requested") if r["kind"] == "CAPABILITY_ATTACH"],
                       what="the CAPABILITY_ATTACH ask", timeout=120)[0]
        assert CID in json.dumps(ask["evidence"])
        assert not package_route_record(home)["receipts"]               # nothing answered while it waits

        # kill -9 while the body waits for the founder; the supervisor restarts it.
        pid = heartbeat(home)["pid"]
        assert pid == first["pid"]
        os.kill(pid, signal.SIGKILL)
        wait_for(lambda: heartbeat(home)["pid"] != pid and heartbeat(home)["state"] == "RUNNING", what="restart")
        wait_for(lambda: events(home, "body.recovered"), what="recovery record")
        assert not package_route_record(home)["receipts"]

        # The founder attaches it through the console's /attach form.
        ui = console(home, key, port)
        page = http(port, "/")[1]
        assert f"Attach {CID}" in page and "BSD-3-Clause" in page
        http(port, "/attach", {"csrf": csrf(), "request_id": ask["request_id"], "capability_id": CID})
        appraisal = wait_for(lambda: [a for a in events(home, "mission.appraised")
                                      if a["mission_id"] == mission["mission_id"]],
                             what="independent appraisal", timeout=120)[0]
        assert appraisal["verdict"] == "VERIFIED", appraisal["findings"]
        close(ui); ui = None

        assert_package_route_closed_by_founder_attach(package_route_record(home))

        greg(home, "stop", "--local")
        wait_for(lambda: heartbeat(home)["state"] == "STOPPED", what="local stop")
    finally:
        if ui is not None:
            close(ui)
        supervisor.send_signal(signal.SIGTERM)
        try:
            supervisor.wait(timeout=20)
        except subprocess.TimeoutExpired:
            supervisor.kill()


def _honest_record():
    card = {"license": "BSD-3-Clause", "package_digest": "a" * 64}
    answer = {"certified": True, "distance": 7, "path": ["Warehouse", "Hub", "Store"], "engine": "networkx 3",
              "authority_created": False}
    return {"routes": [(1, {"route": "verified_detached", "result": "none", "capability_id": None}),
                       (2, {"route": "existing_project", "result": "x: not a fit", "capability_id": "x"}),
                       (3, {"route": "installed_package", "result": "acquired", "capability_id": CID})],
            "verified": [(4, {"capability_id": CID, "passed": True, "mechanism": card})],
            "states": [(5, {"capability_id": CID, "state": "VERIFIED"}),
                       (9, {"capability_id": CID, "state": "ATTACHED", "by": "founder command"})],
            "receipts": [(12, answer)], "appraisals": []}


@pytest.mark.parametrize("mutate", [
    pytest.param(lambda r: r["receipts"].insert(0, (7, r["receipts"][0][1])), id="receipt-before-attach"),
    pytest.param(lambda r: r["states"][1][1].update(by="mission light cone"), id="attach-not-by-founder"),
    pytest.param(lambda r: r["verified"][0][1]["mechanism"].update(license="GPL-3.0"), id="wrong-license"),
    pytest.param(lambda r: r["verified"][0][1]["mechanism"].pop("package_digest"), id="no-package-digest"),
    pytest.param(lambda r: r["receipts"][0][1].update(distance=9), id="wrong-distance"),
    pytest.param(lambda r: r["routes"].insert(0, r["routes"].pop(2)), id="package-before-project-search"),
    pytest.param(lambda r: r["verified"][0][1].update(passed=False), id="qualification-failed"),
])
def test_the_ledger_check_refuses_each_mutant_of_an_honest_package_route(mutate):
    """The assertions above are not vacuous: an honest record passes, and each named defect fails them."""
    assert_package_route_closed_by_founder_attach(_honest_record())
    record = _honest_record()
    mutate(record)
    with pytest.raises((AssertionError, KeyError)):
        assert_package_route_closed_by_founder_attach(record)
