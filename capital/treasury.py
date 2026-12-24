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
from collections.abc import Mapping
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
_MIN_DYNAMIC_PREC = 128
_MAX_DYNAMIC_PREC = 10000


def _exact_sum_prec(values) -> int:
    """Compute Decimal precision sufficient to add/subtract ``values`` without rounding."""
    max_adj: int | None = None
    min_exp: int | None = None
    count = 0
    for val in values:
        count += 1
        if not val.is_finite() or val.is_zero():
            continue
        adj = val.adjusted()
        exp = val.as_tuple().exponent
        if type(exp) is int:
            if max_adj is None or adj > max_adj:
                max_adj = adj
            if min_exp is None or exp < min_exp:
                min_exp = exp
    if max_adj is None or min_exp is None:
        return _MIN_DYNAMIC_PREC
    span = max_adj - min_exp + 1 + len(str(count)) + 8
    return max(_MIN_DYNAMIC_PREC, min(span, _MAX_DYNAMIC_PREC))


@contextmanager
def _decimal_ctx(prec: int = 64):
    with localcontext() as ctx:
        ctx.prec = prec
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
    try:
        if not value.is_finite() or abs(value) > MAX_EXACT_FLOAT_CENTS_USD:
            return False
        as_float = float(value)
        with _decimal_ctx():
            return math.isfinite(as_float) and Decimal(str(as_float)) == value
    except (InvalidOperation, OverflowError, ValueError, TypeError):
        return False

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
        # One entry per identified surplus: what it was allocated to, and the tiers already posted.
        self._surpluses: dict[str, tuple[dict, dict[str, Posting]]] = {}

    @staticmethod
    def _validate_legacy_amount(
        value,
        *,
        field_name: str,
        allow_zero: bool,
    ) -> tuple[float, Decimal]:
        vtype = type(value)
        if vtype not in (int, float, Decimal):
            raise TreasuryError(f"{field_name} must be a finite numeric value")
        neg_msg = (
            f"{field_name} may not be negative"
            if allow_zero
            else "postings move positive amounts; sign games are how consumption hides behind output"
        )
        if vtype is Decimal:
            try:
                if not value.is_finite():
                    raise TreasuryError(f"{field_name} must be finite")
                with _decimal_ctx():
                    is_neg = value < Decimal(0)
                    is_zero = value.is_zero()
                if is_neg or (not allow_zero and is_zero):
                    raise TreasuryError(neg_msg)
                if is_zero:
                    return 0.0, Decimal(0)
                if not _is_exact_float_cents(value):
                    raise TreasuryError(
                        f"{field_name} value {value} exceeds exact float64 cent round-trip bounds "
                        f"(MAX_EXACT_FLOAT_CENTS_USD={MAX_EXACT_FLOAT_CENTS_USD})"
                    )
                amount_f = float(value)
            except TreasuryError:
                raise
            except (InvalidOperation, OverflowError, ValueError, TypeError) as exc:
                raise TreasuryError(f"{field_name} must be a finite numeric value") from exc
            return amount_f, value

        if vtype is int:
            try:
                amount_f = float(value)
            except OverflowError as exc:
                raise TreasuryError(f"{field_name} must be finite") from exc
            if not math.isfinite(amount_f):
                raise TreasuryError(f"{field_name} must be finite")
            if value < 0 or (not allow_zero and value == 0):
                raise TreasuryError(neg_msg)
            if value == 0:
                return 0.0, Decimal(0)
            amount_dec = Decimal(value)
            with _decimal_ctx():
                if Decimal(str(amount_f)) != amount_dec:
                    raise TreasuryError(
                        f"{field_name} integer {value} cannot be represented exactly in float64 "
                        f"without precision loss"
                    )
            return amount_f, amount_dec

        # Exact float
        if not math.isfinite(value):
            raise TreasuryError(f"{field_name} must be finite")
        if value < 0.0 or (not allow_zero and value == 0.0):
            raise TreasuryError(neg_msg)
        if value == 0.0:
            return 0.0, Decimal(0)
        amount_dec = Decimal(str(value))
        if not amount_dec.is_finite():
            raise TreasuryError(f"{field_name} must be finite")
        return value, amount_dec

    @staticmethod
    def _legacy_number(value, *, field_name: str) -> float:
        """The float the 11-tier waterfall has always worked with, or a refusal.

        Callers pass ordinary float arithmetic (rate * units, sums of cents), booleans and numeric
        strings, and always could. Refused are only a value that is not a finite number and one
        whose float is off by a cent or more, because that would book money that is not there.
        """
        try:
            as_float = float(value)
        except OverflowError as exc:
            raise TreasuryError(f"{field_name} must be finite") from exc
        except (TypeError, ValueError, InvalidOperation) as exc:
            raise TreasuryError(f"{field_name} must be a finite numeric value") from exc
        if not math.isfinite(as_float):
            raise TreasuryError(f"{field_name} must be finite")
        if isinstance(value, (int, Decimal, str)):
            exact = Decimal(int(value) if isinstance(value, int) else value)
            as_dec = Decimal(str(as_float))
            with _decimal_ctx(_exact_sum_prec((exact, as_dec))):
                if abs(as_dec - exact) >= Decimal("0.01"):
                    raise TreasuryError(
                        f"{field_name} {value} cannot be represented in float64 without precision loss"
                    )
        return as_float

    def allocate(self, surplus_usd: float,
                 requirements: dict[str, float]) -> dict[str, float]:
        if not callable(getattr(self.ledger, "append", None)):
            raise TreasuryError("treasury ledger must support append()")
        if isinstance(surplus_usd, str):
            raise TreasuryError("surplus_usd must be a finite numeric value")
        surplus_f = self._legacy_number(surplus_usd, field_name="surplus_usd")
        if surplus_f < 0:
            raise TreasuryError("a negative surplus is a deficit; the waterfall allocates surplus only")
        if not isinstance(requirements, Mapping):
            raise TreasuryError("requirements must be a mapping")
        req_snap = dict(requirements.items())
        unknown = [t for t in req_snap if t not in self.waterfall]
        if unknown:
            raise TreasuryError(f"unknown waterfall tiers: {unknown}; the order is law, defined in allocation-policy.yaml")
        needs = {tier: self._legacy_number(raw, field_name=f"tier {tier} requirement")
                 for tier, raw in req_snap.items()}

        # Plan the whole waterfall first, so a refusal part-way leaves books and ledger untouched.
        planned: list[tuple[str, float]] = []
        remaining = surplus_f
        stopped_at: str | None = None
        below: list[str] = []
        shortfall = 0.0
        for idx, tier in enumerate(self.waterfall):
            need = needs.get(tier, 0.0)
            if need < 0:
                raise TreasuryError(f"tier {tier} requirement may not be negative")
            if need == 0:
                continue
            funded = min(need, remaining)
            if funded > 0:
                if tier == "surplus":
                    raise TreasuryError("a posting must move value between two accounts")
                left = remaining - funded
                parts = tuple(Decimal(str(v)) for v in (remaining, funded, left))
                with _decimal_ctx(_exact_sum_prec(parts)):
                    # At 1e100 a float subtraction can lose whole dollars and fund them twice.
                    if abs(parts[0] - parts[1] - parts[2]) >= Decimal("0.01"):
                        raise TreasuryError(
                            f"waterfall allocation {funded} for tier {tier!r} cannot be subtracted "
                            f"from {remaining} in float64 without precision loss"
                        )
                planned.append((tier, funded))
                remaining = left
            if funded < need:
                below = [t for t in self.waterfall[idx + 1:] if needs.get(t, 0.0) > 0]
                if below:
                    stopped_at = tier
                    shortfall = need - funded
                break

        allocation: dict[str, float] = {}
        for tier, funded in planned:
            allocation[tier] = funded
            self._post_with_decimal(
                debit=tier,
                credit="surplus",
                amount_usd=funded,
                amount_dec=Decimal(str(funded)),
                memo=f"waterfall allocation to {tier}",
            )
        if stopped_at is not None:
            self.ledger.append("event", {
                "type": "treasury.waterfall_stopped",
                "stopped_at": stopped_at,
                "unfunded_below": below,
                "shortfall_usd": shortfall,
            })
        self.ledger.append("event", {
            "type": "treasury.allocated",
            "surplus_usd": surplus_f,
            "allocation": allocation,
            "unallocated_usd": remaining,
        })
        return allocation

    def _post_with_decimal(self, *, debit: str, credit: str, amount_usd: float,
                           amount_dec: Decimal, memo: str,
                           surplus_key: str | None = None,
                           on_ledger: bool = False) -> Posting:
        p = Posting(posting_id=str(uuid.uuid4()), debit=debit, credit=credit,
                    amount_usd=amount_usd, memo=memo)
        if not on_ledger:
            event = {"type": "treasury.posted", "debit": debit,
                     "credit": credit, "amount_usd": p.amount_usd,
                     "memo": memo}
            if surplus_key is not None:
                event["surplus_key"] = surplus_key
            self.ledger.append("event", event)
        old_debit = self._decimal_balances.get(debit, Decimal(0))
        old_credit = self._decimal_balances.get(credit, Decimal(0))
        with _decimal_ctx(_exact_sum_prec((old_debit, old_credit, amount_dec))):
            debit_dec = old_debit + amount_dec
            credit_dec = old_credit - amount_dec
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
        amount_f, amount_dec = self._validate_legacy_amount(
            amount_usd,
            field_name="amount_usd",
            allow_zero=False,
        )
        if debit == credit:
            raise TreasuryError("a posting must move value between two accounts")
        if not callable(getattr(self.ledger, "append", None)):
            raise TreasuryError("treasury ledger must support append()")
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
        if self._decimal_balances.keys() == self._balances.keys():
            vals = tuple(self._decimal_balances.values())
            with _decimal_ctx(_exact_sum_prec(vals)):
                dec_total = sum(vals, Decimal(0))
            if dec_total == Decimal(0):
                return 0.0
            if dec_total.is_finite():
                try:
                    return round(float(dec_total), 10)
                except OverflowError:
                    return float("inf") if dec_total > 0 else float("-inf")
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

    def _recorded_allocation(self, key: str, field: str, value: str) -> dict | None:
        """What this surplus was allocated to the first time, from memory or else from the ledger."""
        from .metabolism import _StoreAdapter

        if key in self._surpluses:
            return self._surpluses[key][0]
        rows = [r for r in _StoreAdapter(self.ledger).events(**{field: value})
                if r["type"] == "metabolism.waterfall_allocated"
                and (field == "surplus_id" or "surplus_id" not in r)]
        if not rows:
            return None
        return {k: rows[0][k] for k in ("surplus_usd", "allocated", "unallocated_usd")}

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
        surplus_id: str | None = None,
    ):
        """Delegate surplus allocation to the 7-tier regenerative waterfall.

        One surplus is spent once. ``surplus_id`` names it, or ``evaluated_at`` when no id is given.
        Calling again with the same name finishes an interrupted run and books nothing twice; the
        same name with a different amount or allocation is refused. A call with neither is a new surplus.
        """
        from dataclasses import replace

        from .metabolism import (
            MetabolismError,
            _emit_allocation_events,
            _enforce_sovereign_invariant,
            _require_non_blank_str,
            _snapshot_mapping,
            _StoreAdapter,
        )
        from .metabolism import (
            allocate_regenerative as _allocate_regenerative,
        )
        from .metabolism import (
            load_metabolic_policy as _load_metabolic_policy,
        )

        # 1. Sovereign flags are enforced first so refusal events are always logged
        # even when post_to_books=True on a Journal or with invalid arguments.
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

        # 2. Enforce exact bool post_to_books and callable append() before mutating or emitting.
        if type(post_to_books) is not bool:
            raise TreasuryError(f"post_to_books must be a bool, got {type(post_to_books).__name__}")
        if post_to_books and not callable(getattr(self.ledger, "append", None)):
            raise TreasuryError(
                "post_to_books=True requires a ledger supporting append(); "
                "pass an EvidenceLedger or set post_to_books=False for Journal"
            )

        # 3. Snapshot caller mappings ONCE into plain dicts to eliminate TOCTOU.
        if obligations is not None and requirements is not None:
            raise MetabolismError("pass either obligations or requirements, not both")
        snap_obligations = (
            _snapshot_mapping(obligations, field_name="obligations/requirements")
            if obligations is not None
            else None
        )
        snap_requirements = (
            _snapshot_mapping(requirements, field_name="obligations/requirements")
            if requirements is not None
            else None
        )
        snap_weights = (
            _snapshot_mapping(shared_rd_weights, field_name="shared_rd_weights")
            if shared_rd_weights is not None
            else None
        )
        eval_ts = (
            _require_non_blank_str(evaluated_at, field_name="evaluated_at")
            if evaluated_at is not None
            else None
        )
        surplus_name = (
            _require_non_blank_str(surplus_id, field_name="surplus_id")
            if surplus_id is not None
            else None
        )

        # 4. Compute allocation EXACTLY ONCE on snapshotted plain dicts with ledger=None.
        pol = _load_metabolic_policy(self.policy_path)
        result = _allocate_regenerative(
            surplus_usd,
            snap_obligations,
            requirements=snap_requirements,
            ledger=None,
            policy=pol,
            reserve_months=reserve_months,
            open_debts=len(self.open_debts()),
            trust_floor_broken=trust_floor_broken,
            payment_proven=payment_proven,
            shared_rd_weights=snap_weights,
            bypass_gate=bypass_gate,
            ignore_stop=ignore_stop,
            override_refusal=override_refusal,
            founder_stop_active=founder_stop_active,
            evaluated_at=eval_ts,
        )

        # A stopped call allocates nothing, so it must not use up the surplus's name.
        key: str | None = None
        done: dict[str, Posting] = {}
        on_ledger: set[str] = set()
        first_time = True
        if not founder_stop_active and (surplus_name or eval_ts):
            field, value = ("surplus_id", surplus_name) if surplus_name else ("evaluated_at", eval_ts)
            key = f"{field}:{value}"
            content = {k: result.to_dict()[k] for k in ("surplus_usd", "allocated", "unallocated_usd")}
            recorded = self._recorded_allocation(key, field, value)
            if recorded is not None and recorded != content:
                raise TreasuryError(
                    f"surplus {key} is already allocated as {recorded}, not {content}; "
                    "a different surplus needs its own surplus_id"
                )
            first_time = recorded is None
            done = self._surpluses.get(key, ({}, {}))[1]
            on_ledger = {
                r["debit"] for r in _StoreAdapter(self.ledger).events(surplus_key=key)
                if r["type"] == "treasury.posted"
            }

        # 5. Validate exact float64 cent bounds and cumulative projected balances BEFORE
        # emitting any ledger event or mutating books.
        planned_postings: list[tuple[str, float, Decimal]] = []
        if post_to_books:
            with _decimal_ctx():
                projected = dict(self._decimal_balances)
                for tier, amount in result.allocated.items():
                    if amount <= Decimal(0) or tier in done:
                        continue
                    if tier == "surplus":
                        raise MetabolismError("tier name 'surplus' collides with credit account")
                    if not _is_exact_float_cents(amount):
                        raise MetabolismError(
                            f"cannot post {amount} for tier {tier!r} to float64 books without "
                            f"precision loss (exceeds exact float cent round-trip bounds / "
                            f"MAX_EXACT_FLOAT_CENTS_USD={MAX_EXACT_FLOAT_CENTS_USD}); "
                            f"use post_to_books=False for ultra-large exact Decimal allocations"
                        )
                    old_debit = projected.get(tier, Decimal(0))
                    old_credit = projected.get("surplus", Decimal(0))
                    with _decimal_ctx(_exact_sum_prec((old_debit, old_credit, amount))):
                        projected_debit = old_debit + amount
                        projected_credit = old_credit - amount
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
                    planned_postings.append((tier, float(amount), amount))

        # 6. Emit events for that SINGLE result and post to books.
        if first_time:
            _emit_allocation_events(
                self.ledger,
                result,
                policy_version=pol.version,
                founder_stop_active=founder_stop_active,
                evaluated_at=eval_ts,
                surplus_id=surplus_name,
            )
        if key is not None:
            self._surpluses[key] = (content, done)
        for tier, amount_f, amount_dec in planned_postings:
            done[tier] = self._post_with_decimal(
                debit=tier,
                credit="surplus",
                amount_usd=amount_f,
                amount_dec=amount_dec,
                memo=f"regenerative waterfall v2 allocation to {tier}",
                surplus_key=key,
                on_ledger=tier in on_ledger,
            )
        return replace(result, postings=tuple(done[t] for t in result.allocated if t in done))

    def evaluate_organ(self, metrics, *, evaluated_at: str | None = None):
        """Evaluate an organ's metabolic state against this treasury's policy and ledger.

        The organ reports its money. Its state and counters come from this ledger and its debts from
        these books, so an organ cannot declare itself healthy: what it claims can only be worse than
        what is recorded, never better.
        """
        from dataclasses import fields, replace

        from .metabolism import (
            MetabolicState,
            MetabolismError,
            OrganMetrics,
            _parse_state,
            _recorded_cycle,
            _safe_str,
            _sha256_json,
            _StoreAdapter,
        )
        from .metabolism import evaluate_organ as _evaluate_organ

        def _evaluate(m):
            return _evaluate_organ(
                m, ledger=self.ledger, policy_path=self.policy_path, evaluated_at=evaluated_at,
            )

        if (not isinstance(metrics, OrganMetrics) or type(metrics.organ_id) is not str
                or metrics.bypass_gate or metrics.ignore_stop or metrics.override_refusal):
            return _evaluate(metrics)  # refused there, and the refusal recorded

        organ_id = metrics.organ_id.strip()
        cycle = evaluated_at.strip() if type(evaluated_at) is str else None
        adapter = _StoreAdapter(self.ledger)
        derived = ("current_state", "consecutive_healthy_cycles", "consecutive_deficit_cycles",
                   "consecutive_redesign_failures", "open_debts", "founder_stop_active")
        inputs = _sha256_json({f.name: _safe_str(getattr(metrics, f.name))
                               for f in fields(metrics) if f.name not in derived})
        if cycle is not None and any(
            e["type"] == "metabolism.evaluated" and e["inputs_sha256"] != inputs
            for e in adapter.events(organ_id=organ_id, evaluated_at=cycle)
        ):
            raise MetabolismError(
                f"cycle {cycle!r} of {organ_id!r} was already evaluated with other figures; "
                "a new cycle needs its own evaluated_at"
            )

        claimed = _parse_state(metrics.current_state) if metrics.current_state is not None else None
        state, counters = _recorded_cycle(adapter, organ_id, before_evaluated_at=cycle)
        updates: dict = {}
        if state is not None:
            updates.update({k: v for k, v in counters.items() if k in derived})
            failures = metrics.consecutive_redesign_failures
            if type(failures) is int:
                updates["consecutive_redesign_failures"] = max(
                    failures, counters.get("consecutive_redesign_failures", 0))
        else:
            # Never seen here: a claim to be thriving or recovering has no record behind it.
            state = MetabolicState.CONSERVING if claimed in (None, MetabolicState.THRIVING) else claimed
            if type(metrics.consecutive_healthy_cycles) is int:
                updates["consecutive_healthy_cycles"] = min(0, metrics.consecutive_healthy_cycles)
        updates["current_state"] = state
        if type(metrics.open_debts) is int:
            updates["open_debts"] = max(metrics.open_debts, len(self.open_debts()))

        decision = _evaluate(replace(metrics, **updates))
        if metrics.founder_stop_active or decision.previous_state == MetabolicState.APOPTOSIS:
            return decision  # a stopped or ended organ did not live through a cycle
        event = {
            "organ_id": organ_id,
            "previous_state": decision.previous_state.value,
            "state": decision.state.value,
            "reason": decision.reason,
            "next_counters": decision.next_counters,
            "inputs_sha256": inputs,
        }
        if cycle is not None:
            event["evaluated_at"] = cycle
        adapter.emit("metabolism.evaluated", event, idempotent=cycle is not None)
        return decision

    def archive_and_harvest_organ(self, organ_id: str, **kwargs):
        """Propose ending an organ (see ``metabolism.archive_and_harvest``).

        A regenerative debt names no organ, so every open one is listed as an obligation: an organ
        may not be closed over a debt it could be answerable for.
        """
        from .metabolism import archive_and_harvest as _archive_and_harvest

        stated = kwargs.get("open_obligations", ())
        if self.open_debts() and isinstance(stated, (list, tuple)):  # other types are refused below
            kwargs["open_obligations"] = [*stated, *(
                {"treasury_debt_id": d.debt_id, "kind": d.kind, "description": d.description,
                 "severity": str(d.severity), "attribution": "treasury-wide, no organ recorded"}
                for d in self.open_debts()
            )]
        return _archive_and_harvest(organ_id, ledger=self.ledger, **kwargs)
