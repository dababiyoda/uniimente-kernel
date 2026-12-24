"""Regenerative Treasury: policy-ordered capital metabolism.

Every surplus dollar flows through the declarative waterfall. Expansion
cannot skip obligations or reserves. Double-entry accounting remains
balanced, and regenerative debt blocks promotion, budget expansion, and
replication until evidence of repair exists.
"""
from __future__ import annotations

import math
import os
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import (
    Decimal,
    DivisionByZero,
    FloatOperation,
    Inexact,
    InvalidOperation,
    Overflow,
    Rounded,
    Subnormal,
    localcontext,
)

import yaml

# (2**53 - 1) / 100 — upper bound checked alongside exact str(float(val)) round-trip.
MAX_EXACT_FLOAT_CENTS_USD = Decimal("90071992547409.91")


@contextmanager
def _decimal_ctx():
    with localcontext() as ctx:
        ctx.prec = 64
        ctx.clear_flags()
        ctx.traps[Inexact] = False
        ctx.traps[Rounded] = False
        ctx.traps[Subnormal] = False
        ctx.traps[FloatOperation] = False
        ctx.traps[InvalidOperation] = True
        ctx.traps[DivisionByZero] = True
        ctx.traps[Overflow] = True
        yield ctx


def _is_exact_float_cents(value: Decimal) -> bool:
    """Return True iff ``value`` fits within exact float64 cent round-trip bounds."""
    if not value.is_finite() or abs(value) > MAX_EXACT_FLOAT_CENTS_USD:
        return False
    try:
        as_float = float(value)
    except OverflowError:
        return False
    return math.isfinite(as_float) and Decimal(str(as_float)) == value

POLICY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "allocation-policy.yaml")

REGENERATIVE_ACCOUNTS = (
    "alfonso_sovereignty",
    "institutional_resilience",
    "productive_capital",
    "participant_capability",
    "wider_system_health",
)

DEBT_KINDS = ("attention_drain", "relationship_damage", "externalized_risk",
              "depleted_capacity")

BLOCKED_WHILE_INDEBTED = ("autonomy_promotion", "budget_expansion", "replication")


class TreasuryError(ValueError):
    """Refused capital movement. The waterfall does not bend."""


def load_waterfall(policy_path: str = POLICY_FILE) -> list[str]:
    with open(policy_path) as f:
        policy = yaml.safe_load(f)
    waterfall = policy["priority_waterfall"]
    return [waterfall[k] for k in sorted(waterfall)]


@dataclass
class Posting:
    posting_id: str
    debit: str
    credit: str
    amount_usd: float
    memo: str


@dataclass
class RegenerativeDebt:
    debt_id: str
    kind: str
    description: str
    severity: float
    repaid: bool = False
    repayment_evidence: str | None = None


class RegenerativeTreasury:
    """Execute the allocation waterfall and keep the books balanced."""

    def __init__(self, ledger, *, policy_path: str = POLICY_FILE):
        self.ledger = ledger
        self.policy_path = policy_path
        self.waterfall = load_waterfall(policy_path)
        self._postings: list[Posting] = []
        self._balances: dict[str, float] = {}
        self._decimal_balances: dict[str, Decimal] = {}
        self._debts: dict[str, RegenerativeDebt] = {}

    def allocate(self, surplus_usd: float,
                 requirements: dict[str, float]) -> dict[str, float]:
        if isinstance(surplus_usd, bool) or not isinstance(surplus_usd, (int, float, Decimal)):
            raise TreasuryError("surplus_usd must be a finite numeric value")
        try:
            remaining = float(surplus_usd)
        except OverflowError as exc:
            raise TreasuryError("surplus_usd must be finite") from exc
        if not math.isfinite(remaining):
            raise TreasuryError("surplus_usd must be finite")
        if remaining < 0:
            raise TreasuryError("a negative surplus is a deficit; the waterfall allocates surplus only")
        unknown = [t for t in requirements if t not in self.waterfall]
        if unknown:
            raise TreasuryError(f"unknown waterfall tiers: {unknown}; the order is law, defined in allocation-policy.yaml")
        for tier, raw_need in requirements.items():
            if isinstance(raw_need, bool) or not isinstance(raw_need, (int, float, Decimal)):
                raise TreasuryError(f"tier {tier} requirement must be a finite numeric value")
            try:
                need_f = float(raw_need)
            except OverflowError as exc:
                raise TreasuryError(f"tier {tier} requirement must be finite") from exc
            if not math.isfinite(need_f):
                raise TreasuryError(f"tier {tier} requirement must be finite")
            if need_f < 0:
                raise TreasuryError(f"tier {tier} requirement may not be negative")
        allocation: dict[str, float] = {}
        for tier in self.waterfall:
            need = float(requirements.get(tier, 0.0))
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

    def _post_with_decimal(self, *, debit: str, credit: str, amount_usd: float,
                           amount_dec: Decimal, memo: str) -> Posting:
        p = Posting(posting_id=str(uuid.uuid4()), debit=debit, credit=credit,
                    amount_usd=amount_usd, memo=memo)
        self.ledger.append("event", {"type": "treasury.posted", "debit": debit,
                                     "credit": credit, "amount_usd": p.amount_usd,
                                     "memo": memo})
        with _decimal_ctx():
            debit_dec = self._decimal_balances.get(debit, Decimal(0)) + amount_dec
            credit_dec = self._decimal_balances.get(credit, Decimal(0)) - amount_dec
            debit_f = float(debit_dec)
            credit_f = float(credit_dec)
        self._postings.append(p)
        self._decimal_balances[debit] = debit_dec
        self._decimal_balances[credit] = credit_dec
        self._balances[debit] = debit_f
        self._balances[credit] = credit_f
        return p

    def post(self, *, debit: str, credit: str, amount_usd: float,
             memo: str) -> Posting:
        if isinstance(amount_usd, bool) or not isinstance(amount_usd, (int, float, Decimal)):
            raise TreasuryError("amount_usd must be a finite numeric value")
        try:
            amount_f = float(amount_usd)
        except OverflowError as exc:
            raise TreasuryError("amount_usd must be finite") from exc
        if not math.isfinite(amount_f):
            raise TreasuryError("amount_usd must be finite")
        if amount_f <= 0:
            raise TreasuryError("postings move positive amounts; sign games are how consumption hides behind output")
        if debit == credit:
            raise TreasuryError("a posting must move value between two accounts")
        if not hasattr(self.ledger, "append"):
            raise TreasuryError("treasury ledger must support append()")
        with _decimal_ctx():
            amount_dec = amount_usd if type(amount_usd) is Decimal else Decimal(str(amount_f))
        if not amount_dec.is_finite():
            raise TreasuryError("amount_usd must be finite")
        return self._post_with_decimal(
            debit=debit,
            credit=credit,
            amount_usd=amount_f,
            amount_dec=amount_dec,
            memo=memo,
        )

    def balance(self, account: str) -> float:
        return self._balances.get(account, 0.0)

    def trial_balance(self) -> float:
        if self._decimal_balances.keys() == self._balances.keys() and all(
            math.isfinite(self._balances[k]) for k in self._balances
        ):
            with _decimal_ctx():
                total = sum(self._decimal_balances.values(), Decimal(0))
            return 0.0 if total == 0 else float(total)
        return round(sum(self._balances.values()), 10)

    def post_regenerative(self, account: str, *, amount_usd: float,
                          memo: str) -> Posting:
        if account not in REGENERATIVE_ACCOUNTS:
            raise TreasuryError(f"{account!r} is not a regenerative account; the five are {REGENERATIVE_ACCOUNTS}")
        return self.post(debit=account, credit="operations",
                         amount_usd=amount_usd, memo=memo)

    def record_debt(self, *, kind: str, description: str,
                    severity: float) -> RegenerativeDebt:
        if kind not in DEBT_KINDS:
            raise TreasuryError(f"unknown regenerative debt kind {kind!r}; named kinds: {DEBT_KINDS}")
        if not 0.0 < severity <= 1.0:
            raise TreasuryError("debt severity must be in (0, 1]")
        debt = RegenerativeDebt(debt_id=str(uuid.uuid4()), kind=kind,
                                description=description, severity=severity)
        self._debts[debt.debt_id] = debt
        self.ledger.append("event", {"type": "treasury.debt_recorded",
                                     "debt_id": debt.debt_id, "kind": kind,
                                     "severity": severity,
                                     "description": description,
                                     "blocks": list(BLOCKED_WHILE_INDEBTED)})
        return debt

    def open_debts(self) -> list[RegenerativeDebt]:
        return [d for d in self._debts.values() if not d.repaid]

    def blocks(self, action: str) -> tuple[bool, str]:
        if action not in BLOCKED_WHILE_INDEBTED:
            return False, f"{action!r} is not gated by regenerative debt"
        open_ = self.open_debts()
        if open_:
            kinds = sorted({d.kind for d in open_})
            return True, (f"{action} blocked: {len(open_)} unrepaid regenerative debt(s) ({', '.join(kinds)}); repair before expansion")
        return False, f"{action} unblocked: no open regenerative debt"

    def repay_debt(self, debt_id: str, *, evidence: str) -> RegenerativeDebt:
        if debt_id not in self._debts:
            raise TreasuryError(f"no debt {debt_id}")
        if not evidence:
            raise TreasuryError("repayment requires evidence of repair")
        debt = self._debts[debt_id]
        debt.repaid = True
        debt.repayment_evidence = evidence
        self.ledger.append("event", {"type": "treasury.debt_repaid",
                                     "debt_id": debt_id, "evidence": evidence})
        return debt

    def allocate_regenerative(
        self,
        surplus_usd,
        obligations=None,
        *,
        requirements=None,
        reserve_months=None,
        trust_floor_broken: bool = False,
        payment_proven: bool = False,
        shared_rd_weights=None,
        bypass_gate: bool = False,
        ignore_stop: bool = False,
        override_refusal: bool = False,
        founder_stop_active: bool = False,
        post_to_books: bool = True,
        evaluated_at: str | None = None,
    ):
        """Delegate surplus allocation to the 7-tier regenerative waterfall."""
        from dataclasses import replace

        from .metabolism import (
            MetabolismError,
            _enforce_sovereign_invariant,
        )
        from .metabolism import (
            allocate_regenerative as _allocate_regenerative,
        )
        from .metabolism import (
            load_metabolic_policy as _load_metabolic_policy,
        )

        # Sovereign flags are enforced first so refusal events are always logged
        # even when post_to_books=True on a Journal without append().
        _enforce_sovereign_invariant(
            "allocate_regenerative",
            ledger=self.ledger,
            organ_id="treasury",
            current_state=None,
            bypass_gate=bypass_gate,
            ignore_stop=ignore_stop,
            override_refusal=override_refusal,
            evaluated_at=evaluated_at,
        )

        if post_to_books and not hasattr(self.ledger, "append"):
            raise TreasuryError(
                "post_to_books=True requires a ledger supporting append(); "
                "pass an EvidenceLedger or set post_to_books=False for Journal"
            )

        pol = _load_metabolic_policy(self.policy_path)
        preview = _allocate_regenerative(
            surplus_usd,
            obligations,
            requirements=requirements,
            ledger=None,
            policy=pol,
            reserve_months=reserve_months,
            open_debts=len(self.open_debts()),
            trust_floor_broken=trust_floor_broken,
            payment_proven=payment_proven,
            shared_rd_weights=shared_rd_weights,
            bypass_gate=bypass_gate,
            ignore_stop=ignore_stop,
            override_refusal=override_refusal,
            founder_stop_active=founder_stop_active,
            evaluated_at=evaluated_at,
        )

        if post_to_books:
            with _decimal_ctx():
                projected = dict(self._decimal_balances)
                for tier, amount in preview.allocated.items():
                    if amount <= Decimal(0):
                        continue
                    if not _is_exact_float_cents(amount):
                        raise MetabolismError(
                            f"cannot post {amount} for tier {tier!r} to float64 books without "
                            f"precision loss (exceeds exact float cent round-trip bounds / "
                            f"MAX_EXACT_FLOAT_CENTS_USD={MAX_EXACT_FLOAT_CENTS_USD}); "
                            f"use post_to_books=False for ultra-large exact Decimal allocations"
                        )
                    projected_debit = projected.get(tier, Decimal(0)) + amount
                    projected_credit = projected.get("surplus", Decimal(0)) - amount
                    if not _is_exact_float_cents(projected_debit):
                        raise MetabolismError(
                            f"posting {amount} to {tier!r} would push cumulative balance "
                            f"{projected_debit} outside exact float64 cent precision; "
                            f"use post_to_books=False"
                        )
                    if not _is_exact_float_cents(projected_credit):
                        raise MetabolismError(
                            f"posting {amount} to 'surplus' would push cumulative balance "
                            f"{projected_credit} outside exact float64 cent precision; "
                            f"use post_to_books=False"
                        )
                    projected[tier] = projected_debit
                    projected["surplus"] = projected_credit

        result = _allocate_regenerative(
            surplus_usd,
            obligations,
            requirements=requirements,
            ledger=self.ledger,
            policy=pol,
            reserve_months=reserve_months,
            open_debts=len(self.open_debts()),
            trust_floor_broken=trust_floor_broken,
            payment_proven=payment_proven,
            shared_rd_weights=shared_rd_weights,
            bypass_gate=bypass_gate,
            ignore_stop=ignore_stop,
            override_refusal=override_refusal,
            founder_stop_active=founder_stop_active,
            evaluated_at=evaluated_at,
        )
        postings: list[Posting] = []
        if post_to_books:
            for tier, amount in result.allocated.items():
                if amount > Decimal(0):
                    postings.append(
                        self._post_with_decimal(
                            debit=tier,
                            credit="surplus",
                            amount_usd=float(amount),
                            amount_dec=amount,
                            memo=f"regenerative waterfall v2 allocation to {tier}",
                        )
                    )
        return replace(result, postings=tuple(postings))

    def evaluate_organ(self, metrics, *, evaluated_at: str | None = None):
        """Evaluate an organ's metabolic state against this treasury's policy and ledger."""
        from .metabolism import evaluate_organ as _evaluate_organ

        return _evaluate_organ(
            metrics,
            ledger=self.ledger,
            policy_path=self.policy_path,
            evaluated_at=evaluated_at,
        )

    def archive_and_harvest_organ(self, organ_id: str, **kwargs):
        """Seal the ledger head and emit a zero-deletion APOPTOSIS harvest manifest."""
        from .metabolism import archive_and_harvest as _archive_and_harvest

        return _archive_and_harvest(organ_id, ledger=self.ledger, **kwargs)
