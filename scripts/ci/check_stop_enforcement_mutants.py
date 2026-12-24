"""Each safeguard of STOP enforcement (greg/stopping.py and its hooks; acceptance gap K.G3) must fail a behavioral
test when removed."""
from pathlib import Path

from mutation_harness import run

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/unit/test_greg_stopping.py"
STOPPING, BODY, MISSIONS = "greg/stopping.py", "greg/body.py", "greg/missions.py"
MUTANTS = [
    (STOPPING, "the watch does not wait for the turn to read the inbox",
     "                        < TURN_SECONDS:\n                    continue", "                        < TURN_SECONDS:\n                    pass"),
    (STOPPING, "a STOP the turn cannot read is not heard",
     "                if self.body._authenticate_stop(path):", "                if False:"),
    (BODY, "any BODY_STOP file is heard without its signature",
     "            except (FounderAuthError, ValueError, KeyError, TypeError):\n                return False\n        return True",
     "            except (FounderAuthError, ValueError, KeyError, TypeError):\n                return True\n        return True"),
    (BODY, "a spent nonce is heard again", "seen_nonce=lambda nonce: nonce in spent,", "seen_nonce=lambda nonce: False,"),
    (BODY, "another signed command is heard as a STOP",
     '        if not isinstance(envelope, dict) or envelope.get("kind") != "BODY_STOP":\n            return False\n        now',
     "        if not isinstance(envelope, dict):\n            return False\n        now"),
    (BODY, "a STOP signed before a restore is heard",
     '                self._after_restore(env, "BODY_STOP", verifier.principal(env, now=now), journal=journal)',
     "                verifier.principal(env, now=now)"),
    (BODY, "a STOP heard off the turn is never accepted on the record",
     "                if self.stop_watch.authenticated:", "                if False:"),
    (BODY, "what a STOP left running is not ended before the body says it stopped",
     "            enforced = self.stop_watch.finish() if self._stop_flag() else None",
     "            enforced = self.stop_watch.record() if self._stop_flag() else None"),
    (BODY, "the measurement is not recorded", '**({"stop": enforced} if enforced else {})', "**({})"),
    (BODY, "an appraisal the STOP cut off spends an attempt",
     "        if self.stop_watch is not None and self._stop_flag():\n            return ", "        if False:\n            return "),
    (STOPPING, "no signal is sent", "            signal.pidfd_send_signal(fd, signum)", "            pass"),
    (STOPPING, "a process that ignores SIGTERM is never killed",
     '                process["how"], signum = "killed", signal.SIGKILL', "                continue"),
    (STOPPING, "a process is ended without the time to stop by itself",
     '                if now - process["since"] < patience:', "                if False:"),
    (STOPPING, "a process still in the table is confirmed",
     '            gone = all(p["ended"] is not None for p in processes)', "            gone = True"),
    (STOPPING, "a process whose first thread ended counts as gone",
     'if fields[0] not in ("Z", "X") or int(fields[17]) > 1:', 'if fields[0] not in ("Z", "X"):'),
    (STOPPING, "an unobservable platform is confirmed", "        if not self.observed:", "        if False:"),
    (STOPPING, "an embedding program's own processes are ended",
     "own = None if self.owns_process else self._own_threads()", "own = None"),
    (STOPPING, "a cut-off dispatch reports an ordinary failure",
     '                    if not mine.get("ended_by_stop"):\n                        raise', "                    raise"),
    (STOPPING, "a cut-off dispatch reports success",
     '                if not mine.get("ended_by_stop") or (', "                if True or ("),
    (STOPPING, "a worker's own UNCERTAIN report loses its receipt",
     ' or (isinstance(output, dict) and output.get("status") == "UNCERTAIN"):', ":"),
    (STOPPING, "a cut-off free observation asks for a reconciliation",
     "            if repeatable:                    #", "            if False:                    #"),
    (MISSIONS, "a dispatch is not guarded", "around=lambda a: wrap(guard(a))", "around=wrap"),
    (STOPPING, "an accepted STOP with no measured end is not shown",
     '        if event.type == "greg.body.stop_persisted":', "        if False:"),
    (STOPPING, "a forced exit leaves children running", "                        self._sweep(POLL)\n                    self._observe()",
     "                        time.sleep(POLL)\n                    self._observe()"),
    (STOPPING, "a running thread may start its child again after the end was confirmed",
     "            refused = _launch_refused()", "            refused = False"),
    (STOPPING, "a forced exit claims the body is gone while it is still there",
     "        if (process_table() or {}).get(pid, (0, 0, None))[2] != started:", "        if True:"),
    (STOPPING, "the turn is given longer than the limit", "FORCED_EXIT_SECONDS = 45.0", "FORCED_EXIT_SECONDS = 75.0"),
]


def main() -> int:
    return run(MUTANTS, TESTS, "greg-stop-enforcement-mutants-", root=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
