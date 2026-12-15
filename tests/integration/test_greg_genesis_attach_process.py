"""Capability Genesis by the package route, attached by an explicit founder command, in a supervised body.

Acceptance C.G10. The supervised rehearsal (test_greg_chromebook_rehearsal.py) reaches BODY_VERIFIED only for the
installed-binary route, and only on missions that attach by themselves. Here a route question asked in plain words
in the founder console becomes a mission without ``auto_attach``. The real ``greg run`` body, under supervisord,
finds no built-in shortest path, searches the existing project, qualifies the installed NetworkX package on GREG's
frozen oracle, and stops at a CAPABILITY_ATTACH ask. It is killed with SIGKILL while it waits; supervisord restarts
it; the founder attaches the package through the console's Attach form (a signed CAPABILITY_ATTACH). Only then
is the question answered, on GREG's own certificate, and a separate-process appraisal verifies the closure. The
ledger is then read for the route, the qualification, the Mechanism Card, who attached, and the order of attach
and answer.

The founder key is a per-test key without a passphrase: BODY_VERIFIED at most, never founder-accepted.
"""
import json
import os
import re
import signal
import subprocess

import pytest

from greg import service
from tests.integration.test_greg_body_supervised import (ROOT, events, greg, heartbeat, history, supervisor_endpoint,
                                                         wait_for)
from tests.integration.test_greg_product_path import console, free_port, http
from tests.supervisor_requirement import require_supervisord

ROUTE = "Warehouse to Hub: 4 miles. Hub to Store: 3. Warehouse to Store: 9. Shortest route from Warehouse to Store."
PACKAGE = "acquired.graph.shortest_path.networkx"


@pytest.fixture(autouse=True)
def supervisor_on_path():
    """Skip without supervisord, or fail under GREG_REQUIRE_SUPERVISOR=1 (tests/supervisor_requirement.py)."""
    require_supervisord("supervisord stands in for the systemd user unit")


def ordered(home):
    """Every greg.* event on the body's ledger as (ledger seq, type, payload), in ledger order, and the
    certified answers (receipts) with their seq."""
    ledger, _ = history(home)
    try:
        evs = [(r.seq, r.payload.get("type", ""), r.payload.get("payload") or {}) for r in ledger.by_type("event")]
        answers = [(r.seq, r.payload["result"]["output"]) for r in ledger.by_type("receipt")
                   if isinstance(r.payload.get("result", {}).get("output"), dict)
                   and r.payload["result"]["output"].get("certified")]
    finally:
        ledger.close()
    return evs, answers


def test_a_package_is_acquired_and_attached_by_the_founder_in_a_supervised_body_after_a_kill(tmp_path):
    pytest.importorskip("networkx")
    home, key, data = tmp_path / "body", tmp_path / "founder.pem", tmp_path / "data"
    data.mkdir()
    greg(home, "init", "--read-root", str(data))
    greg(home, "founder", "enroll", "--pubkey",
         greg(home, "founder", "keygen", "--key", str(key), "--no-passphrase").stdout.strip())
    conf = tmp_path / "supervisord.conf"
    (home / "logs").mkdir(exist_ok=True)
    endpoint, ctl = supervisor_endpoint(tmp_path)
    conf.write_text(
        f"[supervisord]\nnodaemon=true\nlogfile={tmp_path / 'sd.log'}\npidfile={tmp_path / 'sd.pid'}\n" + endpoint
        + "[rpcinterface:supervisor]\nsupervisor.rpcinterface_factory = supervisor.rpcinterface:make_main_rpcinterface\n"
        + ctl + service.supervisord_program(home, tick_seconds=0.3))
    supervisor = subprocess.Popen(["supervisord", "-c", str(conf)], cwd=ROOT,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    port, ui = free_port(), None

    def close(proc):
        proc.terminate()
        proc.wait(10)

    try:
        wait_for(lambda: heartbeat(home)["state"] == "RUNNING", what="body start")
        # The founder asks in plain words; the console proposes a read-only mission that does NOT attach itself.
        ui = console(home, key, port)
        token = re.search(r"name=csrf value='([^']+)'", http(port, "/")[1]).group(1)
        url, review = http(port, "/ask", {"csrf": token, "text": ROUTE})
        assert "graph.shortest_path" in review and "NetworkX" in review
        http(port, "/sign", {"csrf": token, "proposal": url.rsplit("/", 1)[1]})
        close(ui); ui = None
        mission = wait_for(lambda: events(home, "mission.registered"), what="mission registered")[0]
        assert mission["spec"]["strategies"][0]["params"].get("auto_attach") in (None, False), mission["spec"]
        mid = mission["mission_id"]

        # Genesis qualifies the installed package and asks; nothing is answered before the founder attaches.
        ask = wait_for(lambda: [r for r in events(home, "decision.requested")
                                if r["mission_id"] == mid and r["kind"] == "CAPABILITY_ATTACH"],
                       what="capability attach ask", timeout=90)[0]
        assert PACKAGE in {c["capability_id"] for c in ask["evidence"]["registered"] if c["state"] == "VERIFIED"}
        assert not ordered(home)[1]

        # Killed while it waits; supervisord restarts it and the ask survives the restart.
        pid = heartbeat(home)["pid"]
        os.kill(pid, signal.SIGKILL)
        wait_for(lambda: heartbeat(home)["pid"] != pid and heartbeat(home)["state"] == "RUNNING", what="restart")
        wait_for(lambda: events(home, "body.recovered"), what="recovery record")
        assert not ordered(home)[1]
        assert [e for e in events(home, "capability.state") if e["capability_id"] == PACKAGE
                and e["state"] == "ATTACHED"] == []

        # The founder attaches through the console's Attach form: a signed CAPABILITY_ATTACH.
        ui = console(home, key, port)
        page = http(port, "/")[1]
        assert f"Attach {PACKAGE}" in page
        token = re.search(r"name=csrf value='([^']+)'", page).group(1)
        http(port, "/attach", {"csrf": token, "request_id": ask["request_id"], "capability_id": PACKAGE})
        close(ui); ui = None
        appraisal = wait_for(lambda: [a for a in events(home, "mission.appraised") if a["mission_id"] == mid],
                             what="independent appraisal", timeout=90)[0]
        assert appraisal["verdict"] == "VERIFIED", appraisal["findings"]

        # The ledger: route, qualification, Mechanism Card, who attached, and the order of attach and answer.
        evs, answers = ordered(home)
        routes = [(p["route"], p["result"]) for _, t, p in evs if t == "greg.genesis.route"]
        assert "existing_project" in {r for r, _ in routes}, routes
        assert ("installed_package", "acquired") in routes, routes
        [verified] = [p for _, t, p in evs if t == "greg.genesis.verified" and p["capability_id"] == PACKAGE]
        assert verified["passed"] is True
        card = verified["mechanism"]
        assert card["distribution"].lower() == "networkx" and card["license"] == "BSD-3-Clause"
        assert re.fullmatch(r"(sha256:)?[0-9a-f]{64}", card["package_digest"]), card["package_digest"]
        assert card["acquisition"].startswith("already installed on this body")
        recovered = min(s for s, t, _ in evs if t == "greg.body.recovered")
        attached = [(s, p) for s, t, p in evs if t == "greg.capability.state"
                    and p["capability_id"] == PACKAGE and p["state"] == "ATTACHED"]
        assert [p["by"] for _, p in attached] == ["founder command"], attached
        attach_seq = attached[0][0]
        assert attach_seq > recovered                       # attached after the kill, in the restarted body
        assert answers and all(s > attach_seq for s, _ in answers)   # no answer exists before the attach
        answer = answers[-1][1]
        assert answer["distance"] == 7 and answer["path"] == ["Warehouse", "Hub", "Store"]
        assert answer["engine"].startswith("networkx ") and answer["authority_created"] is False
        achieved = [s for s, t, p in evs if t == "greg.mission.achieved" and p.get("mission_id") == mid]
        assert len(achieved) == 1 and achieved[0] > attach_seq     # the original mission resumed and closed once
    finally:
        if ui is not None:
            close(ui)
        supervisor.send_signal(signal.SIGTERM)
        try:
            supervisor.wait(timeout=20)
        except subprocess.TimeoutExpired:
            supervisor.kill()
