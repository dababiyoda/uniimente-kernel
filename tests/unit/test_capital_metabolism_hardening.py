"""Regression tests for the defects proven against WO-0010 (capital metabolism, regenerative waterfall v2)."""
from __future__ import annotations

import random
import uuid
from decimal import Decimal

import pytest

from capital.metabolism import (
    MetabolismError,
    OrganMetrics,
    allocate_regenerative,
    archive_and_harvest,
    evaluate_organ,
)
from capital.treasury import (
    Posting,
    RegenerativeTreasury,
    TreasuryError,
    load_waterfall,
)
from provenance.ledger import EvidenceLedger


class _Sink:
    """The smallest ledger the treasury accepts: append only, nothing readable back."""

    def __init__(self):
        self.events = []

    def append(self, record_type, payload):
        self.events.append(payload)


# ---------------------------------------------------------------------------
# The 11-tier allocate() accepts what it accepted before WO-0010
# ---------------------------------------------------------------------------

class _BaseTreasury:
    """allocate() and post() copied word for word from commit 8b465cb94be346c311d663c0dc7ebf5461a9ea81,
    the base of the WO-0010 pull request. A frozen oracle: do not update it to match new behaviour."""

    def __init__(self, ledger):
        self.ledger = ledger
        self.waterfall = load_waterfall()
        self._postings = []
        self._balances = {}

    def allocate(self, surplus_usd: float,
                 requirements: dict[str, float]) -> dict[str, float]:
        if surplus_usd < 0:
            raise TreasuryError("a negative surplus is a deficit; the waterfall allocates surplus only")
        unknown = [t for t in requirements if t not in self.waterfall]
        if unknown:
            raise TreasuryError(f"unknown waterfall tiers: {unknown}; the order is law, defined in allocation-policy.yaml")
        remaining = float(surplus_usd)
        allocation: dict[str, float] = {}
        for tier in self.waterfall:
            need = float(requirements.get(tier, 0.0))
            if need < 0:
                raise TreasuryError(f"tier {tier} requirement may not be negative")
            if need == 0:
                continue
            funded = min(need, remaining)
            if funded > 0:
                allocation[tier] = funded
                self.post(debit=tier, credit="surplus", amount_usd=funded,
                          memo=f"waterfall allocation to {tier}")
                remaining -= funded
            if funded < need:
                below = [t for t in self.waterfall[self.waterfall.index(tier) + 1:]
                         if requirements.get(t, 0.0) > 0]
                if below:
                    self.ledger.append("event", {
                        "type": "treasury.waterfall_stopped",
                        "stopped_at": tier, "unfunded_below": below,
                        "shortfall_usd": need - funded})
                break
        self.ledger.append("event", {"type": "treasury.allocated",
                                     "surplus_usd": surplus_usd,
                                     "allocation": allocation,
                                     "unallocated_usd": remaining})
        return allocation

    def post(self, *, debit: str, credit: str, amount_usd: float,
             memo: str) -> Posting:
        if amount_usd <= 0:
            raise TreasuryError("postings move positive amounts; sign games are how consumption hides behind output")
        if debit == credit:
            raise TreasuryError("a posting must move value between two accounts")
        p = Posting(posting_id=str(uuid.uuid4()), debit=debit, credit=credit,
                    amount_usd=float(amount_usd), memo=memo)
        self._postings.append(p)
        self._balances[debit] = self._balances.get(debit, 0.0) + p.amount_usd
        self._balances[credit] = self._balances.get(credit, 0.0) - p.amount_usd
        self.ledger.append("event", {"type": "treasury.posted", "debit": debit,
                                     "credit": credit, "amount_usd": p.amount_usd,
                                     "memo": memo})
        return p


def _run(cls, surplus, requirements):
    sink = _Sink()
    treasury = cls(sink)
    allocation = treasury.allocate(surplus, requirements)
    return allocation, sink.events


_CENTS = lambda rng: round(rng.uniform(1, 1e5), 2)  # noqa: E731
_SHAPES = {
    "cents": _CENTS,
    "revenue times rate": lambda rng: _CENTS(rng) * 0.7,
    "sum of cents": lambda rng: sum(round(rng.uniform(1, 500), 2) for _ in range(20)),
    "a third": lambda rng: _CENTS(rng) / 3,
}


@pytest.mark.parametrize("shape", sorted(_SHAPES))
def test_legacy_allocate_matches_the_base_commit_on_ordinary_float_arithmetic(shape):
    rng = random.Random(580)
    tiers = load_waterfall()
    for _ in range(400):
        surplus = _SHAPES[shape](rng)
        requirements = {t: round(rng.uniform(0, surplus), 2) for t in rng.sample(tiers, 5)}
        assert _run(RegenerativeTreasury, surplus, requirements) == _run(_BaseTreasury, surplus, requirements)


def test_legacy_allocate_matches_the_base_commit_on_unusual_accepted_inputs():
    t = load_waterfall()

    class _Rate(float):
        pass

    for surplus, requirements in [
        (True, {t[0]: 1.0}),
        (100.0, {t[0]: "60"}),
        (_Rate(100.0), {t[0]: _Rate(60.5)}),
        (0, {t[0]: 5.0, t[1]: 1.0}),
        (0.1 + 0.2, {t[0]: 0.1, t[1]: 0.2}),
        (100, {t[0]: 100.0, t[1]: 0.0}),
        # A negative requirement below the tier where the money ran out was never reached.
        (10.0, {t[0]: 50.0, t[1]: -1.0, t[2]: 3.0}),
    ]:
        assert _run(RegenerativeTreasury, surplus, requirements) == _run(_BaseTreasury, surplus, requirements)


@pytest.mark.parametrize("surplus, requirement", [
    (float("nan"), 1.0), (float("inf"), 1.0), (100.0, float("nan")), (100.0, "sixty"),
    (10**18 + 1, 1.0), (1e100, 1.0),
])
def test_legacy_allocate_refuses_only_what_would_book_money_that_is_not_there(surplus, requirement):
    """The deliberate exceptions to the base behaviour: non-finite input, text that is not a number, and
    amounts so large that float arithmetic misstates them by a cent or more."""
    sink = _Sink()
    treasury = RegenerativeTreasury(sink)
    tiers = treasury.waterfall
    with pytest.raises(TreasuryError):
        treasury.allocate(surplus, {tiers[0]: requirement, tiers[1]: 1e100})
    assert sink.events == [] and treasury._balances == {}


# ---------------------------------------------------------------------------
# External spend ceiling
# ---------------------------------------------------------------------------

def _metrics(**overrides) -> OrganMetrics:
    base = dict(organ_id="CELL", settled_revenue_usd="1000", burn_usd="100", budget_cap_usd="500",
                runway_months="12", current_state="THRIVING", payment_proven=True)
    base.update(overrides)
    return OrganMetrics(**base)


def test_external_spend_ceiling_is_what_the_cap_leaves_after_burn():
    d = evaluate_organ(_metrics(burn_usd="400", external_spend_requested_usd="500"))
    assert d.external_spend_denied is True
    assert d.external_spend_ceiling_usd == Decimal("100")
    d = evaluate_organ(_metrics(burn_usd="400", external_spend_requested_usd="60"))
    assert (d.external_spend_ceiling_usd, d.external_spend_denied) == (Decimal("60"), False)
    # Burn at the cap leaves nothing, and never a negative ceiling.
    d = evaluate_organ(_metrics(burn_usd="500", external_spend_requested_usd="1"))
    assert (d.external_spend_ceiling_usd, d.external_spend_denied) == (Decimal("0"), True)


def test_idle_organ_that_never_proved_a_payment_has_no_external_spend_ceiling():
    d = evaluate_organ(_metrics(settled_revenue_usd="0", burn_usd="0", payment_proven=False,
                                external_spend_requested_usd="500"))
    assert d.reason == "idle_zero_burn"
    assert d.external_spend_denied is True
    assert d.external_spend_ceiling_usd == Decimal("0")


def test_nothing_in_a_metabolic_decision_is_named_as_an_approval():
    """The evaluator proposes limits. Only the Consequence Gate authorises, so no field may read as if it had."""
    names = [k for k in evaluate_organ(_metrics()).to_dict() if "approv" in k or "authori" in k or "grant" in k]
    assert names == []


# ---------------------------------------------------------------------------
# Hysteresis
# ---------------------------------------------------------------------------

def _cycle(decision, **overrides):
    return evaluate_organ(_metrics(current_state=decision.state, **decision.next_counters, **overrides))


def test_breaking_even_every_third_cycle_does_not_postpone_hibernation_forever():
    d = evaluate_organ(_metrics(settled_revenue_usd="0", burn_usd="400"))
    for i in range(1, 12):
        rest = i % 3 == 2
        d = _cycle(d, settled_revenue_usd="1" if rest else "0", burn_usd="1" if rest else "400")
        if d.state.value == "HIBERNATING":
            break
    assert d.state.value == "HIBERNATING"


def test_one_isolated_deficit_is_still_forgiven():
    d = evaluate_organ(_metrics(settled_revenue_usd="0", burn_usd="400"))
    assert d.next_counters["consecutive_deficit_cycles"] == 1
    d = _cycle(d)
    assert d.next_counters["consecutive_deficit_cycles"] == 0


def test_an_organ_that_completes_recovery_is_not_ended_by_old_redesign_failures():
    d = evaluate_organ(_metrics(current_state="HIBERNATING", consecutive_healthy_cycles=1,
                                consecutive_redesign_failures=2))
    assert (d.state.value, d.next_counters["consecutive_redesign_failures"]) == ("CONSERVING", 0)
    # Still in deficit with the redesign window used up: this one does end.
    d = evaluate_organ(_metrics(current_state="HIBERNATING", settled_revenue_usd="0",
                                consecutive_redesign_failures=2))
    assert d.state.value == "APOPTOSIS"


# ---------------------------------------------------------------------------
# Reserves nobody measured
# ---------------------------------------------------------------------------

def test_unknown_reserves_hold_every_tier_behind_the_reserve_floor():
    held = allocate_regenerative("500", {"founder_distributions": "500.00"}, payment_proven=True)
    assert held.allocated == {}
    assert held.held_tiers == {"founder_distributions": "reserve_months_unknown"}
    # Survival and legal obligations never wait for a reserve figure.
    paid = allocate_regenerative("500", {"hard_survival_bills": "100.00",
                                         "legal_tax_and_participant_obligations": "50.00",
                                         "resilience_reserves": "50.00"})
    assert sum(paid.allocated.values()) == Decimal("200.00")
    funded = allocate_regenerative("500", {"founder_distributions": "500.00"}, payment_proven=True,
                                   reserve_months="6")
    assert funded.allocated == {"founder_distributions": Decimal("500.00")}


# ---------------------------------------------------------------------------
# One surplus is spent once
# ---------------------------------------------------------------------------

_REQS = {"hard_survival_bills": "100.00", "founder_distributions": "400.00"}
_PAID = dict(payment_proven=True, reserve_months="6")


def _ledger(path=None) -> EvidenceLedger:
    return EvidenceLedger("sha256:" + "0" * 64, path)


def _types(ledger) -> list[str]:
    return [r.payload.get("type") or r.record_type for r in ledger.records]


@pytest.mark.parametrize("name", [{"evaluated_at": "2026-12-24T17:00:00Z"}, {"surplus_id": "settlement-7"}])
def test_the_same_surplus_replayed_is_booked_once(name):
    ledger = _ledger()
    t = RegenerativeTreasury(ledger)
    first = t.allocate_regenerative("500.00", _REQS, **_PAID, **name)
    again = t.allocate_regenerative("500.00", _REQS, **_PAID, **name)
    assert t.balance("founder_distributions") == 400.0 and t.balance("surplus") == -500.0
    assert _types(ledger).count("metabolism.waterfall_allocated") == 1
    assert _types(ledger).count("treasury.posted") == 2
    assert again.postings == first.postings


def test_a_retry_with_a_later_clock_is_still_the_same_named_surplus():
    ledger = _ledger()
    t = RegenerativeTreasury(ledger)
    for at in ("T1", "T2"):
        t.allocate_regenerative("500.00", _REQS, **_PAID, surplus_id="s1", evaluated_at=at)
    assert t.balance("surplus") == -500.0
    assert _types(ledger).count("metabolism.waterfall_allocated") == 1


class _FailsOnce:
    """Append-only store that fails on the n-th treasury posting, once."""

    def __init__(self, inner, n):
        self.inner, self.left = inner, n

    def append(self, record_type, payload):
        if payload.get("type") == "treasury.posted":
            self.left -= 1
            if self.left == 0:
                raise OSError("disk full")
        return self.inner.append(record_type, payload)


def test_a_retry_after_a_failed_posting_books_only_what_is_missing():
    ledger = _ledger()
    t = RegenerativeTreasury(_FailsOnce(ledger, 2))
    with pytest.raises(OSError):
        t.allocate_regenerative("500.00", _REQS, **_PAID, evaluated_at="T1")
    assert t.balance("surplus") == -100.0
    t.allocate_regenerative("500.00", _REQS, **_PAID, evaluated_at="T1")
    assert t._balances == {"hard_survival_bills": 100.0, "founder_distributions": 400.0, "surplus": -500.0}
    assert _types(ledger).count("treasury.posted") == 2


def test_a_retry_after_a_restart_does_not_write_a_posting_the_ledger_already_has():
    ledger = _ledger()
    crashed = RegenerativeTreasury(_FailsOnce(ledger, 2))
    with pytest.raises(OSError):
        crashed.allocate_regenerative("500.00", _REQS, **_PAID, surplus_id="s1")
    restarted = RegenerativeTreasury(ledger)
    restarted.allocate_regenerative("500.00", _REQS, **_PAID, surplus_id="s1")
    assert restarted._balances == {"hard_survival_bills": 100.0, "founder_distributions": 400.0, "surplus": -500.0}
    assert _types(ledger).count("treasury.posted") == 2
    assert _types(ledger).count("metabolism.waterfall_allocated") == 1


def test_a_surplus_name_cannot_be_reused_for_other_money():
    ledger = _ledger()
    t = RegenerativeTreasury(ledger)
    t.allocate_regenerative("500.00", _REQS, **_PAID, surplus_id="s1")
    before = len(ledger.records)
    for treasury in (t, RegenerativeTreasury(ledger)):
        with pytest.raises(TreasuryError, match="already allocated"):
            treasury.allocate_regenerative("900.00", _REQS, **_PAID, surplus_id="s1")
    assert len(ledger.records) == before and t.balance("surplus") == -500.0


def test_a_founder_stop_does_not_use_up_the_surplus():
    t = RegenerativeTreasury(_ledger())
    stopped = t.allocate_regenerative("500.00", _REQS, **_PAID, surplus_id="s1", founder_stop_active=True)
    assert stopped.allocated == {} and t._postings == []
    t.allocate_regenerative("500.00", _REQS, **_PAID, surplus_id="s1")
    assert t.balance("surplus") == -500.0


def test_unnamed_calls_stay_separate_surpluses():
    t = RegenerativeTreasury(_ledger())
    for _ in range(2):
        t.allocate_regenerative("500.00", _REQS, **_PAID)
    assert t.balance("surplus") == -1000.0


def test_an_identical_event_with_a_cycle_time_is_recorded_once_on_a_plain_ledger():
    ledger = _ledger()
    for _ in range(2):
        evaluate_organ(_metrics(settled_revenue_usd="0"), ledger=ledger, evaluated_at="T1")
    assert _types(ledger).count("metabolism.state_changed") == 1


# ---------------------------------------------------------------------------
# An organ does not declare its own state
# ---------------------------------------------------------------------------

_POOR = dict(settled_revenue_usd="0")


def test_an_organ_that_does_not_state_its_condition_is_not_assumed_to_thrive():
    d = evaluate_organ(OrganMetrics("CELL", "1000", "100", "500", "12", payment_proven=True))
    assert d.state.value == "CONSERVING"
    assert not d.allow_expansion and not d.allow_spawn_child_cell


@pytest.mark.parametrize("claim", ["THRIVING", None])
def test_the_ledger_overrules_a_hibernating_organ_that_claims_to_be_well(claim):
    t = RegenerativeTreasury(_ledger())
    for _ in range(3):
        d = t.evaluate_organ(_metrics(**_POOR))
    assert d.state.value == "HIBERNATING"          # the counters came from the ledger; the caller passed none
    d = t.evaluate_organ(_metrics(current_state=claim, consecutive_healthy_cycles=9,
                                  external_spend_requested_usd="500"))
    assert d.state.value == "HIBERNATING"
    assert d.next_counters["consecutive_healthy_cycles"] == 1
    assert d.external_spend_denied and not d.allow_expansion


def test_a_new_organ_earns_thriving_through_recorded_cycles():
    t = RegenerativeTreasury(_ledger())
    first = t.evaluate_organ(_metrics(consecutive_healthy_cycles=9))
    second = t.evaluate_organ(_metrics())
    assert (first.state.value, first.allow_expansion) == ("CONSERVING", False)
    assert (second.state.value, second.allow_expansion) == ("THRIVING", True)


def test_an_ended_organ_stays_ended_in_every_entry_point():
    ledger = _ledger()
    evaluate_organ(_metrics(current_state="HIBERNATING", consecutive_redesign_failures=2, **_POOR), ledger=ledger)
    for d in (evaluate_organ(_metrics(), ledger=ledger), RegenerativeTreasury(ledger).evaluate_organ(_metrics())):
        assert d.state.value == "APOPTOSIS" and d.spend_cap_usd == 0 and not d.allow_expansion


def test_retrying_a_cycle_does_not_count_it_twice_and_cannot_change_its_figures():
    ledger = _ledger()
    t = RegenerativeTreasury(ledger)
    first = t.evaluate_organ(_metrics(**_POOR), evaluated_at="T1")
    assert t.evaluate_organ(_metrics(**_POOR), evaluated_at="T1").next_counters == first.next_counters
    assert _types(ledger).count("metabolism.evaluated") == 1
    with pytest.raises(MetabolismError, match="already evaluated"):
        t.evaluate_organ(_metrics(), evaluated_at="T1")


def test_a_stopped_organ_keeps_its_recorded_state_and_counters():
    t = RegenerativeTreasury(_ledger())
    before = t.evaluate_organ(_metrics(**_POOR))
    stopped = t.evaluate_organ(_metrics(founder_stop_active=True))
    assert (stopped.state, stopped.next_counters) == (before.state, before.next_counters)
    assert stopped.spend_cap_usd == 0
    assert t.evaluate_organ(_metrics(**_POOR)).next_counters["consecutive_deficit_cycles"] == 2


def test_the_treasury_counts_its_own_open_debts_against_the_organ():
    t = RegenerativeTreasury(_ledger())
    for _ in range(2):
        d = t.evaluate_organ(_metrics())
    assert d.allow_expansion is True
    debt = t.record_debt(kind="externalized_risk", description="owed to participants", severity=0.9)
    d = t.evaluate_organ(_metrics())
    assert (d.state.value, d.allow_expansion, d.allow_spawn_child_cell) == ("CONSERVING", False, False)
    t.repay_debt(debt.debt_id, evidence="paid back")
    for _ in range(2):
        d = t.evaluate_organ(_metrics())
    assert d.allow_expansion is True


# ---------------------------------------------------------------------------
# No component ends an organ
# ---------------------------------------------------------------------------

def _assert_only_proposed(ledger, manifest):
    assert manifest.final_state == "APOPTOSIS_PROPOSED"
    assert manifest.ledger_seal_hash is None and manifest.zero_deletion_attested is False
    assert "seal" not in _types(ledger) and "metabolism.apoptosis_sealed" not in _types(ledger)
    assert "metabolism.archive_proposed" in _types(ledger)


def test_archiving_a_living_organ_changes_nothing_about_it():
    ledger = _ledger()
    t = RegenerativeTreasury(ledger)
    for _ in range(2):
        t.evaluate_organ(_metrics())
    m = t.archive_and_harvest_organ("CELL", reason="a component decided")
    _assert_only_proposed(ledger, m)
    assert m.pending == ("ledger_does_not_show_apoptosis", "founder_approval_missing")
    assert t.evaluate_organ(_metrics()).state.value == "THRIVING"


def test_an_organ_the_ledger_shows_as_ended_still_waits_for_the_founder():
    ledger = _ledger()
    evaluate_organ(_metrics(current_state="HIBERNATING", consecutive_redesign_failures=2, **_POOR), ledger=ledger)
    first = archive_and_harvest("CELL", ledger=ledger, reason="done")
    _assert_only_proposed(ledger, first)
    assert first.pending == ("founder_approval_missing",)
    # The same proposal is one record and one request; other content is another request.
    assert archive_and_harvest("CELL", ledger=ledger, reason="done") == first
    assert _types(ledger).count("metabolism.archive_proposed") == 1
    other = archive_and_harvest("CELL", ledger=ledger, reason="done", open_obligations=["unpaid invoice"])
    assert other.approval_request_id != first.approval_request_id


def test_a_founder_stop_refuses_even_the_proposal():
    ledger = _ledger()
    with pytest.raises(MetabolismError, match="STOP"):
        archive_and_harvest("CELL", ledger=ledger, reason="done", founder_stop_active=True)
    assert _types(ledger) == ["genesis", "metabolism.stop_honored"]


def test_open_treasury_debts_are_listed_as_obligations_of_a_closing_organ():
    t = RegenerativeTreasury(_ledger())
    debt = t.record_debt(kind="externalized_risk", description="owed to participants", severity=0.9)
    m = t.archive_and_harvest_organ("CELL", reason="done", open_obligations=["invoice 1"])
    assert len(m.open_obligations) == 2 and m.open_obligations[0] == "invoice 1"
    assert m.open_obligations[1]["treasury_debt_id"] == debt.debt_id


# ---------------------------------------------------------------------------
# A cycle is decided once, and a claim never lifts a record
# ---------------------------------------------------------------------------

def _hibernate_after_a_debt(ledger):
    t = RegenerativeTreasury(ledger)
    for c in ("g1", "g2", "g3"):
        t.evaluate_organ(_metrics(), evaluated_at=c)
    debt = t.record_debt(kind="externalized_risk", description="owed", severity=0.5)
    g4 = t.evaluate_organ(_metrics(), evaluated_at="g4")
    for c in ("b1", "b2", "b3"):
        d = t.evaluate_organ(_metrics(**_POOR), evaluated_at=c)
    assert (g4.state.value, d.state.value) == ("CONSERVING", "HIBERNATING")
    return t, debt, g4


def test_a_late_retry_of_an_old_cycle_returns_its_recorded_outcome_and_writes_nothing():
    ledger = _ledger()
    t, debt, g4 = _hibernate_after_a_debt(ledger)
    t.repay_debt(debt.debt_id, evidence="paid back")
    before = len(ledger.records)
    for treasury in (t, RegenerativeTreasury(ledger)):
        assert treasury.evaluate_organ(_metrics(), evaluated_at="g4").to_dict() == g4.to_dict()
    assert len(ledger.records) == before
    d = t.evaluate_organ(_metrics(external_spend_requested_usd="400"), evaluated_at="n1")
    assert (d.previous_state.value, d.state.value, d.spend_cap_usd) == ("HIBERNATING", "HIBERNATING", 0)


def test_a_late_retry_after_a_new_debt_does_not_lift_the_organ():
    ledger = _ledger()
    t, _debt, _g4 = _hibernate_after_a_debt(ledger)
    t.evaluate_organ(_metrics(), evaluated_at="g3")
    assert t.evaluate_organ(_metrics(**_POOR), evaluated_at="b4").previous_state.value == "HIBERNATING"


def test_an_event_written_late_for_an_older_cycle_is_not_the_current_state():
    ledger = _ledger()
    t, _debt, _g4 = _hibernate_after_a_debt(ledger)
    ledger.append("event", {"type": "metabolism.state_changed", "organ_id": "CELL", "evaluated_at": "g4",
                            "previous_state": "CONSERVING", "state": "THRIVING", "next_counters": {}})
    assert t.evaluate_organ(_metrics(**_POOR), evaluated_at="b4").previous_state.value == "HIBERNATING"


def test_an_ended_organ_gets_no_old_decision_back():
    ledger = _ledger()
    t, _debt, _g4 = _hibernate_after_a_debt(ledger)
    end = t.evaluate_organ(_metrics(consecutive_redesign_failures=2, **_POOR), evaluated_at="end")
    assert end.state.value == "APOPTOSIS"
    d = t.evaluate_organ(_metrics(), evaluated_at="g3")
    assert (d.state.value, d.spend_cap_usd, d.allow_expansion) == ("APOPTOSIS", 0, False)


@pytest.mark.parametrize("claim", ["THRIVING", "CONSERVING", "HIBERNATING", None])
def test_no_claim_through_the_module_entry_lifts_a_recorded_state(claim):
    ledger = _ledger()
    t, debt, _g4 = _hibernate_after_a_debt(ledger)
    t.repay_debt(debt.debt_id, evidence="paid back")
    d = evaluate_organ(_metrics(current_state=claim, consecutive_healthy_cycles=1), ledger=ledger, evaluated_at="m1")
    assert (d.previous_state.value, d.state.value, d.spend_cap_usd) == ("HIBERNATING", "HIBERNATING", 0)
    # The healthy cycle itself counts once, so recovery is still earned one step at a time.
    assert t.evaluate_organ(_metrics(), evaluated_at="n1").state.value == "CONSERVING"


def test_the_module_entry_cannot_talk_down_recorded_deficits():
    ledger = _ledger()
    for _ in range(3):
        d = evaluate_organ(_metrics(current_state="CONSERVING", **_POOR), ledger=ledger)
    assert d.state.value == "HIBERNATING"


def test_a_first_claim_of_thriving_through_the_module_entry_is_not_recorded_as_health():
    ledger = _ledger()
    evaluate_organ(_metrics(), ledger=ledger)
    assert RegenerativeTreasury(ledger).evaluate_organ(_metrics()).state.value == "CONSERVING"
