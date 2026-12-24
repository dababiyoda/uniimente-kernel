"""Regression tests for the defects proven against WO-0010 (capital metabolism, regenerative waterfall v2)."""
from __future__ import annotations

import random
import uuid
from decimal import Decimal

import pytest

from capital.metabolism import (
    OrganMetrics,
    allocate_regenerative,
    evaluate_organ,
)
from capital.treasury import (
    Posting,
    RegenerativeTreasury,
    TreasuryError,
    load_waterfall,
)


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
