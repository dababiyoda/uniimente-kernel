"""Mission G settlement on the Body: a verified #37 match charged on the #38 rail inside GREG's own Gate.

``market.settle`` is a financial capability. A light cone cannot admit the financial class, so the founder's signed
DECISION on this exact scope (match and amount) is the only way it runs, and the Consequence Gate that GREG's
authority office drives claims the dispatch and writes the receipt. The rail honours that dispatch by reading it back
from the Body's own ledger (``foundry.systems.kernel_stack.ClaimedDispatch``): no second Gate, no second ledger, no
grant minted here. Before charging, the market store is re-read only in a state this mission's receipted
``foundry.apply`` calls admit, and the match must be verified by a party other than its supplier at exactly the
approved price; a refuted match is never charged.

Synthetic only. The rail is the official Stripe SDK pointed at a loopback Stripe-shaped emulator with a test-mode
key; any other base address is refused here, so no real processor, card or account can be reached. Stripe's real
test mode with the founder's key, and live money, are acceptance gap G.G7 (credential and founder authority).

``market.settlement`` (read_only) re-reads what settlement left: every charge with its money label, the trial
balance of the rail's books, and the processor's own word on each intent. The separate appraiser re-runs it, so an
edited book line refutes the mission.
"""
from __future__ import annotations

from pathlib import Path
import urllib.parse

from greg.capabilities import CapabilityError, InvocationContext

TEST_KEY = "sk_test_emulator"     # the emulator's test-mode key; a real key never reaches this capability


def _base(params: dict) -> str:
    base = str(params.get("base", ""))
    parts = urllib.parse.urlsplit(base)
    if parts.scheme != "http" or parts.hostname != "127.0.0.1" or not parts.port or parts.path not in ("", "/") \
            or parts.query or parts.username:
        raise CapabilityError("settlement reaches only the loopback test-mode emulator (http://127.0.0.1:<port>); a "
                              "real processor is founder authority (acceptance gap G.G7)")
    return f"http://127.0.0.1:{parts.port}"


def _rail(ctx: InvocationContext, base: str):
    from foundry.systems import payments
    return payments.Rail(Path(ctx.workspace) / "settlement" / "rail", api_key=TEST_KEY, base=base, gate=None)


def _receipted_store(ctx: InvocationContext) -> Path:
    """The #37 store's path, only while the Foundry stores are in a state this mission's receipted foundry.apply facts
    admit (the rule foundry.query applies, without its subprocess: reading needs no worker)."""
    from greg.foundry_bridge import _canonical_states
    from greg.foundry_state import fingerprint
    stores = Path(ctx.workspace) / "foundry"
    if ctx.journal is None or not ctx.mission_id:
        raise CapabilityError("the market is read only against the mission's canonical ledger")
    now = fingerprint(stores)
    if now not in _canonical_states(ctx):
        raise CapabilityError(f"market store {now} is not a state this mission's receipted foundry.apply calls admit",
                              failure_class="verifier_insufficient")
    return stores / "system-37"


def _receipted_market(ctx: InvocationContext) -> dict:
    from foundry.systems import marketplace
    return marketplace._load(_receipted_store(ctx))


def view(params: dict, ctx: InvocationContext) -> dict:
    """``market.view``: the #37 market keyed by id (marketplace.view), from a receipted state only."""
    from foundry.systems import marketplace
    if params.get("system") != 37:
        raise CapabilityError("market.view reads the #37 marketplace: params {'system': 37}")
    return marketplace.view(_receipted_store(ctx))


def settle(params: dict, ctx: InvocationContext) -> dict:
    from foundry.systems import marketplace, payments
    from foundry.systems.kernel_stack import ClaimedDispatch
    case_id, amount = str(params.get("case_id", "")), params.get("amount_cents")
    if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
        raise CapabilityError("amount_cents is the positive integer the founder approved")
    base = _base(params)
    state = _receipted_market(ctx)
    m = state["matches"].get(case_id)
    if m is None or m["status"] != "verified" or (m.get("verification") or {}).get("verdict") != "VERIFIED":
        raise CapabilityError(f"{case_id} is not a verified match; settlement refused "
                              f"(status {m['status'] if m else 'unknown'})")
    if m["price_cents"] != amount:
        raise CapabilityError(f"{case_id} is priced {m['price_cents']} cents, not the approved {amount}")
    if (m.get("verification") or {}).get("verifier") == m["supplier"]:
        raise CapabilityError("the supplier verified its own delivery")
    dispatch = ClaimedDispatch(ctx.journal.ledger if hasattr(ctx.journal, "ledger") else None, grant_id=ctx.grant_id,
                               action_class="greg." + ctx.manifest.capability_id, target=ctx.target,
                               payload={"capability": ctx.manifest.capability_id, "params": params,
                                        "manifest_digest": ctx.manifest.digest()})
    rail = _rail(ctx, base)
    try:
        charge = rail.charge(case_id=case_id, customer=m["buyer"], amount_cents=amount,
                             delivery_receipt=m["delivery_receipt"], dispatch=dispatch)
    except payments.PaymentError as exc:
        raise CapabilityError(f"rail refused the charge: {exc}") from None
    if charge["status"] != "settled":
        return {"case_id": case_id, "status": charge["status"], "synthetic": True, "livemode": False,
                "money": "synthetic", "detail": charge.get("decline_code")}
    split = marketplace.book_split(rail, m, charge, take_bps=state["rules"]["take_bps"])
    return {"case_id": case_id, **split, "livemode": charge["livemode"], "supplier": m["supplier"],
            "buyer": m["buyer"], "delivery_receipt": m["delivery_receipt"]}


def status(params: dict, ctx: InvocationContext) -> dict:
    """What settlement left: charges, books and the processor's word on each intent."""
    import json
    from foundry.systems import accounting
    root = Path(ctx.workspace) / "settlement" / "rail"
    state_file = root / "rail.json"
    if not state_file.exists():
        return {"charges": {}, "charged": 0, "books": None, "reconciled": False, "synthetic": True,
                "detail": "nothing settled yet"}
    charges = json.loads(state_file.read_text())["charges"]
    books = accounting.trial_balance(root / "books")
    processor = {}
    try:
        stripe = _rail(ctx, _base(params)).stripe
        for case_id, c in sorted(charges.items()):
            if c.get("status") == "settled":
                got = stripe.payment_intents.retrieve(c["intent"])
                intent = got.to_dict() if hasattr(got, "to_dict") else dict(got)   # the SDK object is not a dict
                processor[case_id] = {"amount_received": intent["amount_received"], "status": intent["status"],
                                      "livemode": bool(intent.get("livemode"))}
    except Exception as exc:        # an unreachable processor is an incomplete reading, never a confirmation
        return {"charges": {k: {f: v.get(f) for f in ("status", "amount_cents", "money", "livemode")}
                            for k, v in charges.items()}, "books": books, "complete": False,
                "detail": f"processor not read: {type(exc).__name__}",
                "decided": ["charges", "books"]}
    settled = {k: c for k, c in charges.items() if c.get("status") == "settled"}
    agree = all(processor.get(k, {}).get("amount_received") == c["amount_cents"] for k, c in settled.items())
    cash = books["balances"].get("cash:processor", 0) + books["balances"].get("reserve:disputes", 0)
    fees = books["balances"].get("fees:processor", 0)
    gross = sum(c["amount_cents"] for c in settled.values())
    return {"charges": {k: {f: v.get(f) for f in ("status", "amount_cents", "money", "livemode", "grant_id")}
                        for k, v in sorted(charges.items())},
            "charged": len(settled), "books": books, "processor": processor,
            "synthetic": all(c.get("money") != "observed" for c in charges.values()),
            "reconciled": bool(books["equation_holds"] and agree and cash + fees == gross)}
