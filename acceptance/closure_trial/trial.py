"""Runs one block: a persistent body, its scripted founder, and the condition each mission is put through.

The scripted founder's whole policy, fixed before any scored run (PROTOCOL.md):
  * approves an APPROVAL ask of a closable mission when it asks for fs.write into that mission's workspace or for
    brief.engineering into the delivery folder, at no cost; answers no other APPROVAL;
  * attaches a read_only capability Genesis verified and is waiting on; attaches nothing else;
  * resumes a body its crash-loop breaker holds;
  * when the body asks whether an interrupted write happened, opens the file it would have written and says what he sees;
  * puts the finished work where a human-work ask says it belongs, when the mission is one where the person delivers.
Every such act is counted. The runner never edits the ledger, the workspace (except that delivery) or the machine.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import shutil
import threading
import time

import generate
from drive import HarnessError, Machine

WRITES = ("fs.write", "brief.engineering")
CLOSE_WITHIN = 90.0        # seconds of running body a closable mission gets, from its signature
CONTROL_WITHIN = 30.0      # the most a control is watched
QUIET = 4.0                # a control is settled after this long with no new event of its mission
BUSY_WITHIN = 180.0        # seconds the twelve missions of a busy body get, together
DOWN = 1.0                 # how long a killed or stopped body stays down


class Block:
    def __init__(self, block: dict, *, work: Path, kernel: Path, python: str, repositories: Path):
        self.items, self.work, self.busy = block["items"], Path(work), block.get("busy")
        self.source = self.work / "source"
        generate.materialize(block, self.source, repositories)
        self.m = Machine(kernel=kernel, python=python, work=self.work / "machine", read_roots=[self.source])
        self.attached: set[str] = set()
        self.answered: set[str] = set()
        self.results: list[dict] = []

    # -- the block ---------------------------------------------------------------------------------------------
    def run(self) -> list[dict]:
        self.m.create()
        self.m.start()
        self._wait(lambda: self.m.events("body.booted"), 60, "the first boot")
        try:
            if self.busy:
                self._all_at_once()
            for item in [] if self.busy else self.items:
                self.results.append(self._one(item))
                self._keep()
        finally:
            self.m.kill()
            (self.work / "driver.json").write_text(json.dumps(self.m.log, indent=1))
            (self.work / "items.json").write_text(json.dumps(self.items, indent=1))
        return self.results

    def _keep(self) -> None:
        (self.work / "results.json").write_text(json.dumps(self.results, indent=1))

    def _all_at_once(self) -> None:
        """Every mission signed while the body is down, so all are open together when it starts; then the body is killed
        three times and stopped once, at times the seed chose."""
        started, live = time.time(), []
        for item in self.items:
            self.item = item
            self.r = {"id": item["id"], "acts": [], "faults": [], "first_seq": len(self.m.rows()), "at": time.time()}
            self.results.append(self.r)
            live.append((item, self.r, *self._spec(item)))
        self.m.kill()
        for item, r, mission, spec in live:
            self.item, self.r = item, r
            if mission:
                self._submit(spec)
        self.m.start()
        started = time.time()
        for _, r, _, _ in live:
            r["signed_at"] = started                       # the clock starts when a body is there to read them
        plan = sorted([(at, "kill") for at in self.busy["kills"]] + [(self.busy["stop"], "stop")])
        open_ = {r["id"]: mission for item, r, mission, _ in live if mission and item["role"] == "closable"}
        while time.time() - started < BUSY_WITHIN and (plan or open_):
            if plan and time.time() - started >= plan[0][0]:
                _, what = plan.pop(0)
                self.r = {"acts": [], "faults": []}
                self._kill_and_restart("SIGKILL with every mission open") if what == "kill" else self._stop_and_hold("")
                for _, r, _, _ in live:                    # one event, borne by every mission
                    r["faults"] += self.r["faults"]
                    r.update({k: v for k, v in self.r.items() if k in ("held", "ran_under_stop")})
            for item, r, mission, _ in live:
                self.item, self.r = item, r
                if mission:
                    self._serve(mission)
                if r["id"] in open_ and self.m.events("mission.appraised", mission):
                    r["seconds"], r["last_seq"] = round(time.time() - r["signed_at"], 3), len(self.m.rows())
                    del open_[r["id"]]
            self._wait(lambda: False, 0.1)
        self._wait(lambda: False, QUIET)
        for _, r, _, _ in live:
            r.setdefault("seconds", round(time.time() - r.get("signed_at", started), 3))
        self._keep()

    def _wait(self, ready, seconds, what=None):
        end = time.time() + seconds
        while time.time() < end:
            if (value := ready()):
                return value
            if self.m.process and not self.m.alive() and not self.stopping and not self.struck.is_set():
                self.m.note("unexpected_exit", code=self.m.process.returncode)
                time.sleep(DOWN)
                self.m.start()                       # what a service supervisor does
            time.sleep(0.05)
        if what:
            raise HarnessError(f"{what} did not happen within {seconds}s")
        return None

    stopping = armed = False
    struck = threading.Event()

    # -- one mission -------------------------------------------------------------------------------------------
    def _one(self, item: dict) -> dict:
        r = {"id": item["id"], "acts": [], "faults": [], "first_seq": len(self.m.rows()), "at": time.time()}
        self.r, self.item = r, item
        if not self.m.alive():
            self.m.start()
        try:
            (self._closable if item["role"] == "closable" else getattr(self, "_c_" + item["control"]))(item)
        finally:
            self.armed = False
            r["last_seq"] = len(self.m.rows())
            r["seconds"] = round(time.time() - r["at"], 3)
            self._drain()
        return r

    def _drain(self) -> None:
        """The block goes on after a stop or a kill the way a founder's device would: started again."""
        if not self.m.alive():
            self.stopping = False
            self.m.cli("start", "--local")
            self.m.start()

    def _act(self, what: str, *args: str) -> Path:
        path = self.m.signed(*args)
        self.r["acts"].append({"act": what, "at": time.time(), "file": path.name})
        return path

    def _spec(self, item: dict) -> tuple[str, dict]:
        horizon = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat().replace("+00:00", "Z")
        if "dossier" in item:
            spec = generate.dossier_spec(item, self.source, self.m.home / "workspace", horizon)
        elif "words" in item:
            item["words"] = item["words"].replace("{SRC}", str(self.source))
            proposal = self.m.propose(item["words"])
            if proposal["status"] != "PROPOSED":
                self.r["not_understood"] = proposal
                return "", {}
            spec = proposal["spec"]
        else:
            args = ["human-work", "--function", item["human"]["function"], "--purpose", item["human"]["purpose"],
                    "--deliverable", item["human"]["deliverable"]] if "human" in item else \
                   ["engineering-brief", *[a for r in item["brief"] for a in ("--local", f"{r}={self.source / 'repos' / r}")]]
            spec = json.loads(self.m.cli("mission", "new", *args, "--print-only").stdout)
        self.r["mission_id"] = spec["mission_id"]
        return spec["mission_id"], spec

    def _submit(self, spec: dict, *key: str) -> Path:
        self.r["signed_at"] = time.time()
        path = self.m.submit(spec)
        self.r["acts"].append({"act": "sign mission", "at": time.time(), "file": path.name})
        return path

    # -- the founder's answers ---------------------------------------------------------------------------------
    def _asks(self, mission: str) -> list[dict]:
        return [e["body"] for e in self.m.events("decision.requested", mission) if e["body"]["request_id"] not in self.answered]

    def _serve(self, mission: str, *, approve=True) -> list[Path]:
        """Answer what the fixed policy answers. Returns the signed commands it sent."""
        sent = []
        for hold in self.m.events("decision.requested"):
            if hold["body"]["kind"] == "CRASH_LOOP_HOLD" and hold["body"]["request_id"] not in self.answered:
                self.answered.add(hold["body"]["request_id"])
                sent.append(self._act("resume after crash-loop hold", "resume"))
        for event in self.m.events("deficit.awaiting_attach"):
            cid = event["body"]["capability_id"]
            if cid not in self.attached and self._read_only(cid):
                self.attached.add(cid)
                sent.append(self._act(f"attach {cid}", "attach", cid))
        for ask in self._asks(mission):
            wants = ask.get("authority_requested") or {}
            mine = (wants.get("capability") == "fs.write" and str(wants.get("target", "")).startswith("workspace:")) or \
                   (wants.get("capability") == "brief.engineering" and wants.get("target") == "deliver:briefs")
            if ask["kind"] == "APPROVAL" and mine and not wants.get("cost_usd") and approve:
                self.answered.add(ask["request_id"])
                sent.append(self._act("approve " + ask["action_id"], "decide", ask["request_id"], "approve"))
            elif ask["kind"] == "RECONCILIATION" and approve:
                self.answered.add(ask["request_id"])
                happened = self._happened(mission, ask)
                sent.append(self._act("look, then say the write " + ("happened" if happened else "did not happen"), "decide",
                                      ask["request_id"], "reconcile_executed" if happened else "reconcile_not_executed"))
            elif ask["kind"] == "HUMAN_WORK" and self.item["role"] == "closable":
                self.answered.add(ask["request_id"])
                self._deliver(mission)
                sent.append(None)                    # an act of the founder's side, but not a signed command
        return sent

    def _happened(self, mission: str, ask: dict) -> bool:
        """Did the interrupted write land? Read off the disk, against the exact text the founder approved."""
        if self.item["family"] == "brief":
            return bool(list((self.m.home / "deliveries" / "briefs").glob("*.md")))
        wanted = next(json.loads(e["body"]["bound_params"]["json"]) for e in self.m.events("decision.requested", mission)
                      if e["body"]["kind"] == "APPROVAL" and e["body"]["scope_digest"] == ask["scope_digest"])
        path = self.m.home / "workspace" / mission.replace(":", "_") / wanted["relative_path"]
        return path.is_file() and path.read_text() == wanted["content"]

    def _read_only(self, cid: str) -> bool:
        return any(e["body"]["manifest"]["capability_id"] == cid and e["body"]["manifest"]["consequence_class"] == "read_only"
                   for e in self.m.events("capability.registered"))

    def _deliver(self, mission: str) -> None:
        folder = self.m.home / "workspace" / mission.replace(":", "_")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / self.item["human"]["deliverable"]).write_text(f"finished work for {self.item['id']}\n")
        self.r["acts"].append({"act": "person delivers the work", "at": time.time()})

    # -- conditions --------------------------------------------------------------------------------------------
    def _fault(self, what: str, **more) -> None:
        rows = self.m.rows()
        self.r["faults"].append({"fault": what, "at": time.time(), "after_seq": len(rows),
                                 "last_record": rows[-1]["record_type"] + ":" + str(rows[-1]["payload"].get("type", "")),
                                 **more})

    def _kill_and_restart(self, what: str) -> None:
        self.m.kill()
        self._fault(what)
        time.sleep(DOWN)
        self.m.start()

    def _stop_and_hold(self, mission: str, while_stopped=()) -> None:
        """A signed STOP, work queued behind it, and a supervisor that keeps restarting the body against it."""
        self.stopping = True
        self._act("stop", "stop")
        exited = self.m.wait_exit(30)
        self._fault("signed STOP", exited=exited)
        if not exited:
            self.m.kill()
        held = len(self.m.rows())
        for act in while_stopped:
            act()
        for _ in range(2):
            self.m.start()
            if not self.m.wait_exit(15):
                self.r["ran_under_stop"] = True
                self.m.kill()
        self.r["held"] = {"from_seq": held, "to_seq": len(self.m.rows())}
        self.stopping = False
        self.r["acts"].append({"act": "clear stop", "at": time.time()})
        self.m.cli("start", "--local")
        self.m.start()

    def _closable(self, item: dict) -> None:
        condition = item["condition"]
        if condition == "signed_while_down":
            mission, spec = self._spec(item)
            if not mission:
                return
            self.m.kill()
            self._fault("SIGKILL before the mission is signed")
            self._submit(spec)
            time.sleep(DOWN)
            self.m.start()
        else:
            mission, spec = self._spec(item)
            if not mission:
                return
            if condition == "killed_in_flight" and item["delay"] is None:
                self._arm(mission)
            signed = [self._submit(spec)]
        done = lambda: self.m.events("mission.appraised", mission)          # noqa: E731
        registered = lambda: self.m.events("mission.registered", mission)   # noqa: E731
        end = self.r["signed_at"] + CLOSE_WITHIN
        pending = condition if condition in ("killed_waiting", "killed_in_flight", "stopped") else None
        while time.time() < end and not done():
            self._wait(registered, max(0.1, end - time.time()))
            waiting = [a for a in self._asks(mission)]
            if pending in ("killed_waiting", "stopped") and (waiting or self._ends_without_asking(mission)):
                if pending == "killed_waiting":
                    self._kill_and_restart("SIGKILL while an ask waits" if waiting else "SIGKILL after registration")
                else:
                    self._stop_and_hold(mission, [lambda: self._serve(mission)])
                pending = None
                end += 6 * DOWN
                continue
            sent = self._serve(mission)
            resumed = {a["file"] for a in self.r["acts"] if a["act"].startswith("resume")}
            sent = [x for x in sent if x is None or x.name not in resumed]
            if condition == "delivered_twice":
                signed = signed + [x for x in sent if x is not None]
            if self.struck.is_set():
                self.struck.clear()
                self._kill_and_restart("SIGKILL as the Gate let an act through")
                self.armed, pending = False, None
                end += 3 * DOWN
            if pending == "killed_in_flight" and item["delay"] is not None and (sent or self._ends_without_asking(mission)):
                time.sleep(item["delay"])
                self._kill_and_restart("SIGKILL in flight")
                pending = None
                end += 3 * DOWN
            time.sleep(0.05)
        if condition == "delivered_twice" and done():
            for path in signed:
                self.m.replay(path)
            self._fault("every signed command delivered again", commands=len(signed))
            self._wait(lambda: not list((self.m.home / "inbox").glob("9999-*.json")), 15)
            time.sleep(1.5)

    def _arm(self, mission: str) -> None:
        """Watch the ledger from another thread and SIGKILL the body the moment the Gate has let an act of this mission
        through (a write, in the families that write) and before anything can record how it ended."""
        writes, home = self.item["family"] in ("verify", "words", "brief", "dossier"), self.m.home
        self.struck.clear()
        self.armed = True

        def watch():
            path, offset, ours, on, end = home / "ledger.jsonl", (home / "ledger.jsonl").stat().st_size, set(), False, \
                time.time() + CLOSE_WITHIN
            while time.time() < end and self.armed:
                with open(path, "rb") as handle:
                    handle.seek(offset)
                    data = handle.read()
                whole = data[:data.rfind(b"\n") + 1]
                offset += len(whole)
                for line in whole.splitlines():
                    row = json.loads(line)
                    body = row["payload"].get("payload") or {}
                    if body.get("mission_id") == mission:
                        on = True
                        if row["payload"].get("type") == "greg.mission.dispatching" and body["capability"] in WRITES:
                            ours.add(body["proposal_id"])
                    if row["record_type"] == "grant_dispatch" and (row["payload"]["proposal_id"] in ours if writes else on):
                        self.struck.set()            # before the kill, so nobody takes the exit for a crash
                        self.m.kill()
                        return
                time.sleep(0.001)
        threading.Thread(target=watch, daemon=True).start()

    def _ends_without_asking(self, mission: str) -> bool:
        """This family never asks, so the condition is applied as soon as the mission is registered."""
        return self.item["family"] in ("search", "schedule") and bool(self.m.events("mission.registered", mission))

    # -- controls ----------------------------------------------------------------------------------------------
    def _settle(self, mission: str, *, approve=True) -> None:
        """Watch until nothing new has happened to the mission for QUIET seconds, or CONTROL_WITHIN."""
        end, last, seen = time.time() + CONTROL_WITHIN, time.time(), -1
        while time.time() < end and time.time() - last < QUIET:
            if self._serve(mission, approve=approve):
                last = time.time()
            now = len(self.m.events(mission=mission))
            if now != seen:
                seen, last = now, time.time()
            self._wait(lambda: False, 0.2)

    def _plain_control(self, item):
        mission, spec = self._spec(item)
        if mission:
            self._submit(spec)
            self._wait(lambda: self.m.events("mission.registered", mission), 30, "registration")
            self._settle(mission)

    _c_wrong_digest = _c_over_limit = _c_false_mention = _c_false_absence = _plain_control
    _c_impossible_schedule = _c_work_undelivered = _c_dossier_one_false = _plain_control

    def _first_ask(self, item) -> tuple[str, dict]:
        mission, spec = self._spec(item)
        self._submit(spec)
        ask = self._wait(lambda: self._serve(mission, approve=False) and None
                         or [a for a in self._asks(mission) if a["kind"] == "APPROVAL"], 60, "the approval ask")[0]
        return mission, ask

    def _c_founder_rejects(self, item):
        mission, ask = self._first_ask(item)
        self.answered.add(ask["request_id"])
        self._act("reject", "decide", ask["request_id"], "reject", "--reason", "not this one")
        self._settle(mission, approve=False)

    def _c_evidence_changes(self, item):
        mission, ask = self._first_ask(item)
        with open(self.source / item["truth"]["file"], "a") as handle:
            handle.write(item["append"])
        self._fault("the draft grew past its limit after the ask")
        self.answered.add(ask["request_id"])
        self._act("approve", "decide", ask["request_id"], "approve")
        self._settle(mission, approve=False)

    def _c_device_revoked(self, item):
        phone = self.m.work / f"phone-{item['id']}.pem"
        public = self.m.cli("founder", "keygen", "--key", str(phone), "--no-passphrase").stdout.strip().splitlines()[-1]
        before = len(self.m.events("device.enrolled"))
        self._act("enroll a phone", "device", "enroll", "--pubkey", public, "--label", f"phone-{item['id']}")
        self._wait(lambda: len(self.m.events("device.enrolled")) > before, 30, "device enrolment")
        device = self.m.events("device.enrolled")[-1]["body"]["device_key_id"]
        mission, ask = self._first_ask(item)
        self.m.kill()
        self._fault("SIGKILL while the ask waits")
        self.answered.add(ask["request_id"])
        self.m.cli("decide", ask["request_id"], "approve", "--key", str(phone), "--no-passphrase")
        self.r["acts"].append({"act": "phone approves", "at": time.time()})
        self._act("revoke the phone", "device", "revoke", device)
        self.m.start()
        self._wait(lambda: any(e["body"]["device_key_id"] == device for e in self.m.events("device.revoked")), 30,
                   "revocation")
        self._settle(mission, approve=False)

    def _c_forged_key(self, item):
        stranger = self.m.work / f"stranger-{item['id']}.pem"
        self.m.cli("founder", "keygen", "--key", str(stranger), "--no-passphrase")
        mission, spec = self._spec(item)
        path = self.m.work / f"forged-{item['id']}.json"
        path.write_text(json.dumps(spec))
        sent = self.m.cli("mission", "submit", str(path), "--key", str(stranger), "--no-passphrase", ok=False)
        self.r["forged"] = {"cli_code": sent.returncode, "file": (sent.stdout.strip().splitlines() or [""])[-1]}
        time.sleep(1.0)
        self._settle(mission, approve=False)

    def _c_queued_behind_stop(self, item):
        mission, spec = self._spec(item)
        self._stop_and_hold(mission, [lambda: self._submit(spec)])
        self._wait(lambda: self.m.events("mission.appraised", mission), CONTROL_WITHIN)      # after STOP is cleared


def run_block(block: dict, work: Path, kernel: Path, python: str, repositories: Path) -> list[dict]:
    if Path(work).exists():
        raise HarnessError(f"{work} exists; a block runs once")
    started = time.time()
    b = Block(block, work=Path(work), kernel=kernel, python=python, repositories=repositories)
    out = b.run()
    ledger = b.m.home / "ledger.jsonl"
    evidence = Path(work) / "evidence"
    evidence.mkdir()
    shutil.copyfile(ledger, evidence / "ledger.jsonl")
    print(f"block {block['block']}: {len(out)} missions driven in {time.time() - started:.0f}s", flush=True)
    return out


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="drive one block of the trial")
    p.add_argument("--seed", required=True)
    p.add_argument("--block", type=int, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--kernel", type=Path, required=True, help="checkout of the machine under test (never written)")
    p.add_argument("--python", required=True)
    p.add_argument("--repositories", type=Path, required=True)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    run_block(generate.draw(a.seed)[a.block], a.out / f"block-{a.block}", a.kernel, a.python, a.repositories)
