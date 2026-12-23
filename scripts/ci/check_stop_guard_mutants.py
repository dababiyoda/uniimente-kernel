"""Each stop-guard safeguard (greg/stopguard.py) must fail a real-process test when removed (scratch copies only)."""
import os

from mutation_harness import run

G, B, R, V = "greg/stopguard.py", "greg/body.py", "greg/remote.py", "greg/recovery.py"
MUTANTS = [
    (G, "a STOP is latched before the lease can be renewed", 'latched=True, stop={', 'latched=False, stop={'),
    (G, "whatever outlives the grace period is killed",
     'elif member == self.holder and now - first >= self.grace or', 'elif False or'),
    (G, "CONFIRMED needs every process gone", 'elif not alive and not stop.get("confirmed_at"):',
     'elif not stop.get("confirmed_at"):'),
    (G, "descendants are followed, not only the Body",
     'self.members = alive | {(pid, table[pid][1]) for pid in _descendants(table, roots)}', 'self.members = alive'),
    (G, "what a killed Body left behind is found",
     '        alive |= {(pid, table[pid][1]) for pid in _abandoned(table, self.home / "workspace")}\n', ''),
    (G, "a dead Body's workers end without a STOP", '            self._end_orphans(table)', '            pass'),
    (G, "a lease is bound to one body home", 'lease["home"] == self.home', 'True'),
    (G, "a lease expires", '<= machine_now() < lease["expires"])', '<= machine_now())'),
    (G, "a lease names one process", 'and lease["pid"] == self.pid and lease["start"] == self.start', ''),
    (G, "a lifted STOP is spent", 'if f["digest"] not in lifted_digests or f["digest"] is None]', ']'),
    (G, "an altered latch reads as stopped", 'return state or {"epoch": 0, "latched": True,',
     'return state or {"epoch": 0, "latched": False,'),
    (G, "a STOP must verify", 'principal = authenticate(self.home, envelope)', 'principal = "anyone"'),
    (R, "a STOP goes to the guard past the Body's inbox",
     'guarded = stopguard.deliver(home, envelope) ', 'guarded = True '),
    (R, "a full command inbox does not refuse a STOP",
     'if isinstance(envelope, dict) and envelope.get("kind") == "BODY_STOP":', 'if False:'),
    (B, "without a lease no turn acts", '        if not self._leased():\n            from greg', '        if False:\n            from greg'),
    (B, "the end of a lease ends running work", 'or self.layout.stop_file.exists() or not self._leased()',
     'or self.layout.stop_file.exists()'),
    (G, "only a restored body gets a second guard", 'and not config["stop_guard"].get("restored"):', 'and False:'),
    (V, "a restored body can be given this machine's guard",
     '        config["stop_guard"]["restored"] = seed_address\n', ''),
    (B, "a detached descendant stays the Body's", '            stopguard.adopt_orphans()\n', ''),
]

if __name__ == "__main__":
    os.environ.setdefault("GREG_STOP_TEST_LIMIT", "15")
    raise SystemExit(run(MUTANTS, "tests/integration/test_greg_stop_guard.py", "stop-guard"))
