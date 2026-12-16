"""Acceptance H.G7 residual: a hung appraiser cannot hold the Body's loop.

The appraiser is a separate process with a 120 s limit. A run that gives no verdict judged nothing and is retried.
Before this change the retry came on the very next tick, and every pending closure was appraised in the same tick,
so a hung appraiser held one tick for 120 s per pending closure and a founder STOP or pause waited behind it.

Now:
- a tick runs no further appraiser once one run in it gave no verdict after holding the loop APPRAISAL_HELD_SECONDS
  or more (a run that failed at once cost the loop nothing, so the tick's other closures are still judged);
- a retry waits APPRAISAL_RETRY_SECONDS * 2**(attempt-1) after the failed run's recorded time, so the wait
  survives a restart;
- the bound of APPRAISAL_ATTEMPTS runs and the final UNAVAILABLE are unchanged.

In-process Body with a test clock; the founder key is a per-test key, not Alfonso's.
"""
from __future__ import annotations

import greg.body as body_module
from greg.body import APPRAISAL_ATTEMPTS, Body, iso
from tests.greg_fixtures import Clock, make_body

# read with a default so the test fails on its assertions, not on an import, against a body without the back-off
APPRAISAL_RETRY_SECONDS = getattr(body_module, "APPRAISAL_RETRY_SECONDS", 300)
TIMEOUT = body_module.APPRAISAL_TIMEOUT_SECONDS


class Monotonic:
    """The Body's monotonic clock; a hung appraiser run advances it by the appraisal timeout."""
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def _hung_appraiser(monkeypatch, runs: list, mono: "Monotonic | None" = None, held: float = TIMEOUT):
    def hung(self, mission_id, *, closure_event=None):
        runs.append(mission_id)
        if mono is not None:
            mono.now += held                        # the run held the loop this long before it was killed
        return {"mission_id": mission_id, "head": self.ledger.head, "verdict": "UNAVAILABLE", "checks": {},
                "findings": ["the appraiser gave no verdict within 120 s and was killed"],
                "appraiser": "separate process"}
    monkeypatch.setattr(Body, "appraise", hung)


def _achieved(b: Body, *mission_ids: str):
    for mid in mission_ids:
        b.journal.record("mission.achieved", {"mission_id": mid}, key=[mid, "achieved"])


def _attempts(b: Body, mid: str) -> list[int]:
    return [e.payload["attempt"] for e in b.journal.replay("mission.appraisal_unavailable")
            if e.payload["mission_id"] == mid]


def test_one_hung_run_ends_the_ticks_appraisals(tmp_path, monkeypatch):
    home, clock, runs, mono = make_body(tmp_path)[0], Clock(), [], Monotonic()
    _hung_appraiser(monkeypatch, runs, mono)
    with Body(home, clock=clock, monotonic=mono) as b:
        _achieved(b, "m:a", "m:b", "m:c")
        b._close_out(clock())
        assert len(runs) == 1, f"a tick ran {len(runs)} appraisers after the first gave no verdict"
        b._close_out(clock())                       # the next tick: the failed closure waits, the others get one run
        assert len(runs) == 2


def test_a_retry_waits_its_back_off_and_the_bound_still_holds(tmp_path, monkeypatch):
    home, clock, runs, mono = make_body(tmp_path)[0], Clock(), [], Monotonic()
    _hung_appraiser(monkeypatch, runs, mono)
    with Body(home, clock=clock, monotonic=mono) as b:
        _achieved(b, "m:a")
        b._close_out(clock())
        assert _attempts(b, "m:a") == [1]
        for _ in range(3):                          # ticks inside the back-off run nothing
            clock.advance(APPRAISAL_RETRY_SECONDS - 1)
            b._close_out(clock())
            clock.advance(-(APPRAISAL_RETRY_SECONDS - 1))
        assert _attempts(b, "m:a") == [1] and len(runs) == 1
        clock.advance(APPRAISAL_RETRY_SECONDS)
        b._close_out(clock())
        assert _attempts(b, "m:a") == [1, 2]
        clock.advance(2 * APPRAISAL_RETRY_SECONDS - 1)   # the second wait is twice the first
        b._close_out(clock())
        assert _attempts(b, "m:a") == [1, 2]
        clock.advance(1)
        b._close_out(clock())
        assert _attempts(b, "m:a") == list(range(1, APPRAISAL_ATTEMPTS + 1))
        [final] = [e.payload for e in b.journal.replay("mission.appraised")]
        assert final["verdict"] == "UNAVAILABLE" and final["attempts"] == APPRAISAL_ATTEMPTS
        clock.advance(10 * APPRAISAL_RETRY_SECONDS)
        b._close_out(clock())
        assert len(runs) == APPRAISAL_ATTEMPTS, "no run after the bound"


def test_the_back_off_is_read_from_the_ledger_so_a_restart_keeps_it(tmp_path, monkeypatch):
    home, clock, runs, mono = make_body(tmp_path)[0], Clock(), [], Monotonic()
    _hung_appraiser(monkeypatch, runs, mono)
    with Body(home, clock=clock, monotonic=mono) as b:
        _achieved(b, "m:a")
        b._close_out(clock())
    with Body(home, clock=clock) as b:              # a new process: no in-memory state survives
        b._close_out(clock())
        assert len(runs) == 1, "a restart retried inside the back-off"
        clock.advance(APPRAISAL_RETRY_SECONDS)
        b._close_out(clock())
        assert len(runs) == 2


def test_an_answering_appraiser_is_not_slowed(tmp_path, monkeypatch):
    home, clock = make_body(tmp_path)[0], Clock()
    runs = []

    def answers(self, mission_id, *, closure_event=None):
        runs.append(mission_id)
        return {"mission_id": mission_id, "head": self.ledger.head, "verdict": "VERIFIED", "checks": {},
                "findings": [], "appraiser": "separate process"}
    monkeypatch.setattr(Body, "appraise", answers)
    with Body(home, clock=clock) as b:
        _achieved(b, "m:a", "m:b", "m:c")
        b._close_out(clock())
        assert sorted(runs) == ["m:a", "m:b", "m:c"]
        assert {e.payload["verdict"] for e in b.journal.replay("mission.appraised")} == {"VERIFIED"}


def test_an_unparseable_recorded_time_retries_rather_than_waiting_forever(tmp_path, monkeypatch):
    home, clock, runs, mono = make_body(tmp_path)[0], Clock(), [], Monotonic()
    _hung_appraiser(monkeypatch, runs, mono)
    with Body(home, clock=clock, monotonic=mono) as b:
        _achieved(b, "m:a")
        b.journal.record("mission.closure_context", {"mission_id": "m:a"}, key=["m:a", "context"])
        b.journal.record("mission.appraisal_unavailable", {
            "mission_id": "m:a", "attempt": 1, "of": APPRAISAL_ATTEMPTS, "head": "sha256:h",
            "why": "an older body wrote no time", "boot_id": None, "at": "t"},
            key=["m:a", None, "appraisal_unavailable", 1])
        b._close_out(clock())
        assert _attempts(b, "m:a") == [1, 2]
    assert iso(clock())   # the helper the body records times with


def test_a_run_that_failed_at_once_does_not_stop_the_tick(tmp_path, monkeypatch):
    """A run that gave no verdict without holding the loop (the appraiser failed at once) cost the tick nothing: the
    tick's other closures are still judged, and each failed closure still waits its back-off."""
    home, clock, runs, mono = make_body(tmp_path)[0], Clock(), [], Monotonic()
    _hung_appraiser(monkeypatch, runs, mono, held=0.5)
    with Body(home, clock=clock, monotonic=mono) as b:
        _achieved(b, "m:a", "m:b", "m:c")
        b._close_out(clock())
        assert len(runs) == 3, "a run that failed at once stopped the tick's other appraisals"
        b._close_out(clock())
        assert len(runs) == 3, "a retry came inside its back-off"
