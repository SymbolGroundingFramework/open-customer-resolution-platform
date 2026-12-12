"""Inventory-hold expiry sweeping (TRX-006, RESERVE-001 / E-18).

Inventory holds (merchandise) DO expire. Financial liabilities never do - they
live in `liability_reservations`, which has no expiry column at all.
"""

from __future__ import annotations

import sqlite3

from ocrp.core.clock import Clock, iso


def sweep_expired_holds(conn: sqlite3.Connection, clock: Clock) -> int:
    """Release ACTIVE holds past `expires_at`, exactly once, inside one transaction."""
    now = iso(clock.now())
    conn.execute("BEGIN IMMEDIATE")
    try:
        rows = conn.execute(
            "SELECT hold_id FROM inventory_holds WHERE state='ACTIVE' AND expires_at <= ?",
            (now,)).fetchall()
        n = 0
        for r in rows:
            cur = conn.execute(
                "UPDATE inventory_holds SET state='EXPIRED', settled_at=? WHERE hold_id=?"
                " AND state='ACTIVE'", (now, r["hold_id"]))
            n += cur.rowcount
        conn.execute("COMMIT")
        return n
    except BaseException:
        conn.execute("ROLLBACK")
        raise
