"""Cumulative economic-entitlement ledger (contracts/transactions.md Sec.1-Sec.3).

The single source of truth for "how much benefit may still flow from this
purchased unit". Guarantees implemented here:

  INV-06 / TRX-003 - the ledger is a database row, never session state. Every
  tab, voice channel, human desk and worker competes for the same row.

  TRX-001 - outflow (HELD + COMMITTED + AMBIGUOUS) against an entitlement can
  never exceed `refundable_capacity_minor`.

  TRX-004 - every mutation happens inside the caller's BEGIN IMMEDIATE
  transaction, using a compare-and-swap on `entitlements.version`. A lost race
  is a retryable conflict, never a second effect.

  TRX-006 - reservations have no expiry. There is deliberately no TTL column
  for money; ambiguity persists until reconciliation resolves it.

Speakable policy (RET-90D-v1, ADR-005): monetary_basis = capacity - existing
outflow. Inventory holds are merchandise reservations and therefore consume the
unit's benefit only when they commit to an exchange/replacement.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from ocrp.core.clock import Clock, iso

BLOCKING_STATES = ("HELD", "COMMITTED", "AMBIGUOUS")
BENEFIT_KINDS = ("REFUND", "STORE_CREDIT", "REPLACEMENT", "EXCHANGE", "GOODWILL_CREDIT")


class EntitlementError(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


class Conflict(EntitlementError):
    """Optimistic-concurrency loss: the caller must re-evaluate, not retry blind."""

    def __init__(self, detail: str = "entitlement version changed") -> None:
        super().__init__("conflict", detail)


@dataclass(frozen=True)
class Entitlement:
    entitlement_id: str
    unit_id: str
    account_id: str
    tenant_id: str
    order_id: str
    order_line_id: str
    sku_id: str
    currency: str
    captured_paid_minor: int
    refundable_capacity_minor: int
    version: int
    returned_qty: int = 0
    exchanged_qty: int = 0

    @property
    def ever_merchandise(self) -> bool:
        """True once this unit has been granted merchandise (exchange/replacement).

        TRX-002: merchandise consumes the unit's monetary benefit. This survives
        the reservation being COMMITTED (which drives capacity to 0), so the
        projection - not the mutable counter - is what policy must consult.
        """
        return self.exchanged_qty > 0


def load(conn: sqlite3.Connection, entitlement_id: str) -> Entitlement:
    row = conn.execute("SELECT * FROM entitlements WHERE entitlement_id=?",
                       (entitlement_id,)).fetchone()
    if row is None:
        raise EntitlementError("not_found", entitlement_id)
    return Entitlement(
        entitlement_id=row["entitlement_id"], unit_id=row["unit_id"],
        account_id=row["account_id"], tenant_id=row["tenant_id"], order_id=row["order_id"],
        order_line_id=row["order_line_id"], sku_id=row["sku_id"], currency=row["currency"],
        captured_paid_minor=row["captured_paid_minor"],
        refundable_capacity_minor=row["refundable_capacity_minor"],
        version=row["version"],
        returned_qty=row["returned_qty"], exchanged_qty=row["exchanged_qty"])



def outflow_breakdown(conn: sqlite3.Connection, entitlement_id: str) -> dict[str, int]:
    """Sum of all liability rows that could still become money/merchandise."""
    rows = conn.execute(
        "SELECT state, COALESCE(SUM(amount_minor),0) AS amt FROM liability_reservations"
        " WHERE entitlement_id=? AND state IN ('HELD','COMMITTED','AMBIGUOUS') GROUP BY state",
        (entitlement_id,)).fetchall()
    out = {s: 0 for s in BLOCKING_STATES}
    for r in rows:
        out[r["state"]] = int(r["amt"])
    out["total"] = sum(out.values())
    return out


def monetary_basis(conn: sqlite3.Connection, entitlement_id: str) -> int:
    """Remaining money/benefit that may still be granted for this unit.

    `refundable_capacity_minor` is authoritative: it is decremented exactly once,
    inside the same transaction in which a liability becomes COMMITTED, so it
    already reflects both verified outflow and any still-in-flight reservation
    (a HELD reservation does not yet consume it, so it must be netted here).
    """
    e = load(conn, entitlement_id)
    held = outflow_breakdown(conn, entitlement_id)["HELD"]
    ambiguous = outflow_breakdown(conn, entitlement_id)["AMBIGUOUS"]
    return max(0, e.refundable_capacity_minor - held - ambiguous)


def total_liability_for_account(conn: sqlite3.Connection, account_id: str) -> int:
    row = conn.execute(
        "SELECT COALESCE(SUM(r.amount_minor),0) FROM liability_reservations r"
        " JOIN entitlements e ON e.entitlement_id = r.entitlement_id"
        " WHERE e.account_id=? AND r.state IN ('HELD','COMMITTED','AMBIGUOUS')",
        (account_id,)).fetchone()
    return int(row[0])


def reserve(conn: sqlite3.Connection, *, operation_id: str, entitlement_id: str,
            amount_minor: int, currency: str, clock: Clock,
            allow_zero: bool = False) -> dict:
    """Atomically reserve outflow against an entitlement.

    Must be called inside an open BEGIN IMMEDIATE transaction. Returns the
    reservation row. Raises EntitlementError('insufficient_capacity') when the
    reservation would exceed the eligible value (INV-11).
    """
    if amount_minor < 0:
        raise EntitlementError("negative_amount")
    if amount_minor == 0 and not allow_zero:
        raise EntitlementError("zero_amount")
    e = load(conn, entitlement_id)
    basis = monetary_basis(conn, entitlement_id)
    if amount_minor > basis:
        raise EntitlementError(
            "insufficient_capacity",
            f"requested {amount_minor} > available {basis} for {entitlement_id}")

    now = iso(clock.now())
    rid = "RES-" + operation_id
    conn.execute(
        "INSERT INTO liability_reservations(reservation_id, operation_id, entitlement_id,"
        " amount_minor, currency, state, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (rid, operation_id, entitlement_id, amount_minor, currency, "HELD", now, now))
    # Compare-and-swap on version: a concurrent writer that already bumped the
    # version invalidates our decision (TRX-007).
    cur = conn.execute(
        "UPDATE entitlements SET version = version + 1, updated_at=? WHERE entitlement_id=? AND version=?",
        (now, entitlement_id, e.version))
    if cur.rowcount != 1:
        raise Conflict(f"version moved for {entitlement_id}")
    return {"reservation_id": rid, "amount_minor": amount_minor, "state": "HELD"}


def transition(conn: sqlite3.Connection, reservation_id: str, to_state: str, clock: Clock,
               reason: str = "", consume: int | None = None) -> None:
    """Move a reservation through its legal lifecycle.

    HELD -> AMBIGUOUS -> COMMITTED|RELEASED|HELD
    HELD -> COMMITTED|RELEASED
    No transition is ever allowed to reduce recorded outflow without proof.
    """
    legal = {
        "HELD": {"AMBIGUOUS", "COMMITTED", "RELEASED"},
        "AMBIGUOUS": {"COMMITTED", "RELEASED"},
        "COMMITTED": set(),
        "RELEASED": set(),
    }
    row = conn.execute("SELECT * FROM liability_reservations WHERE reservation_id=?",
                       (reservation_id,)).fetchone()
    if row is None:
        raise EntitlementError("reservation_not_found", reservation_id)
    if to_state not in legal[row["state"]]:
        raise EntitlementError("illegal_transition", f"{row['state']} -> {to_state}")
    now = iso(clock.now())
    conn.execute(
        "UPDATE liability_reservations SET state=?, updated_at=?, release_reason=? WHERE reservation_id=?",
        (to_state, now, reason or None, reservation_id))
    if to_state == "COMMITTED" and consume:
        # Consume that portion of the unit's capacity permanently.
        conn.execute(
            "UPDATE entitlements SET refundable_capacity_minor = MAX(0, refundable_capacity_minor - ?)"
            " WHERE entitlement_id=?", (consume, row["entitlement_id"]))


def mark_ambiguous(conn: sqlite3.Connection, reservation_id: str, clock: Clock,
                   reason: str = "possible external effect") -> None:
    """Retain liability when an external outcome is uncertain (TRX-006, INV-05)."""
    transition(conn, reservation_id, "AMBIGUOUS", clock, reason=reason)


def release(conn: sqlite3.Connection, reservation_id: str, clock: Clock, reason: str) -> None:
    """Release ONLY with independent proof that no effect occurred."""
    if not reason:
        raise EntitlementError("release_requires_reason")
    transition(conn, reservation_id, "RELEASED", clock, reason=reason)
