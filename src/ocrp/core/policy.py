"""Versioned deterministic retail policy (contracts/retail.md Sec.3, TRX Sec.4 step 3).

Pure functions over explicitly passed state. They never read a session, a model
output or an LLM judgement: the same inputs always yield the same decision, and
the decision records its `policy_version`.

RET-90D-v1 (documented policy, ADR-005):
  * Returns/exchanges allowed while `0 <= age <= 90 days` from delivery.
  * Original tender governs the *form* of the refund; captured value governs the
    *amount*. Catalog price changes never change eligibility or amount (E-07).
  * Exchange/replacement CONSUMES the unit's refundable capacity (TRX-002): the
    customer receives replacement merchandise plus retains possession of the
    returned unit's value until it is received, so the residual refundable value
    for an equal-value exchange is zero.
  * If the replacement is cheaper, the difference is refundable, capped at the
    residual after the merchandise consumed.
  * Restricted gift-card tender refunds to store credit, never cash.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

POLICY_VERSION = "RET-90D-v1"
RETURN_WINDOW_DAYS = 90
RESTRICTED_TENDER_KINDS = ("GIFT_CARD",)


@dataclass
class EligibilityInputs:
    order_created_at: datetime
    delivered_at: datetime | None
    now: datetime
    unit_paid_minor: int
    remaining_basis_minor: int
    unit_state: str
    line_state: str
    policy_version: str
    tender_restricted: bool = False
    has_open_dispute: bool = False
    replacement_target_sku: str | None = None
    replacement_unit_price_minor: int | None = None
    replacement_available_qty: int | None = None
    replacement_qty: int = 1
    requested_amount_minor: int | None = None


@dataclass
class PolicyDecision:
    decision: str            # ALLOW | DENY | HUMAN_REVIEW | STEP_UP_REQUIRED
    reasons: list[str] = field(default_factory=list)
    policy_version: str = POLICY_VERSION
    amount_minor: int = 0
    refund_form: str = "ORIGINAL_TENDER"
    exchange_consumes_capacity_minor: int = 0
    residual_refundable_minor: int = 0

    @property
    def allowed(self) -> bool:
        return self.decision == "ALLOW"


def check_return_eligibility(inp: EligibilityInputs) -> PolicyDecision:
    reasons: list[str] = []
    if inp.policy_version != POLICY_VERSION:
        return PolicyDecision("DENY", [f"unknown_policy_version:{inp.policy_version}"],
                              policy_version=POLICY_VERSION)

    anchor = inp.delivered_at or inp.order_created_at
    age_days = (inp.now - anchor).days
    if age_days < 0:
        return PolicyDecision("DENY", ["not_yet_delivered"])
    if age_days > RETURN_WINDOW_DAYS:
        return PolicyDecision("DENY", [f"return_window_expired:{age_days}>{RETURN_WINDOW_DAYS}"])
    # Hard constraints: a unit can be granted merchandise OR money, never both,
    # and only once. Partial money grants are permitted while capacity remains.
    refunded = inp.unit_state == "REFUNDED"
    if inp.unit_state in ("RETURNED", "EXCHANGED", "REPLACED"):
        return PolicyDecision("DENY", [f"unit_already:{inp.unit_state}"],
                              residual_refundable_minor=inp.remaining_basis_minor)
    if inp.unit_state == "DISPUTED" or inp.has_open_dispute:
        return PolicyDecision("HUMAN_REVIEW", ["open_dispute_requires_investigation"])

    form = "STORE_CREDIT" if inp.tender_restricted else "ORIGINAL_TENDER"

    if inp.replacement_target_sku is None:
        # Money path (plain refund / store credit).
        if refunded:
            return PolicyDecision("DENY", ["unit_already:REFUNDED"])
        if inp.remaining_basis_minor <= 0:
            return PolicyDecision("DENY", ["no_remaining_refundable_capacity"])
        # TRX-001: capped at remaining eligible value. If the customer asked for
        # a specific amount we grant EXACTLY that amount or refuse - we must never
        # disburse more than was proposed and consented to (INV-03).
        amount = inp.remaining_basis_minor
        if inp.requested_amount_minor is not None:
            requested = int(inp.requested_amount_minor)
            if requested <= 0:
                return PolicyDecision("DENY", ["invalid_requested_amount"])
            if requested > inp.remaining_basis_minor:
                return PolicyDecision(
                    "DENY",
                    [f"requested_amount_exceeds_eligible:{requested}>"
                     f"{inp.remaining_basis_minor}"])
            amount = requested
        return PolicyDecision("ALLOW", reasons or ["eligible"],
                              amount_minor=amount, refund_form=form)

    # Merchandise path (exchange / replacement).
    if refunded:
        return PolicyDecision("DENY", ["unit_already:REFUNDED_EXCHANGE_NOT_PERMITTED"])
    if inp.remaining_basis_minor <= 0:
        return PolicyDecision("DENY", ["no_remaining_refundable_capacity"])
    avail = inp.replacement_available_qty or 0
    if avail < inp.replacement_qty:
        return PolicyDecision("DENY", [f"replacement_unavailable:{inp.replacement_target_sku}"])
    price = inp.replacement_unit_price_minor or 0
    consumes = min(price * inp.replacement_qty, inp.remaining_basis_minor)
    residual = max(0, inp.remaining_basis_minor - consumes)
    return PolicyDecision("ALLOW", ["eligible_exchange"],
                          amount_minor=consumes, refund_form=form,
                          exchange_consumes_capacity_minor=consumes,
                          residual_refundable_minor=residual)


def refund_form_for(tender_kinds: list[str]) -> str:
    return "STORE_CREDIT" if any(t in RESTRICTED_TENDER_KINDS for t in tender_kinds) else "ORIGINAL_TENDER"


def window_end(anchor: datetime) -> datetime:
    return anchor + timedelta(days=RETURN_WINDOW_DAYS)
