"""In-process simulator engines for Ledbetter's external systems (T1).

Each simulator owns a separate SQLite file (ADR-008) and exposes the narrow typed
verbs from contracts/retail.md Sec.5:

    execute(operation_key, idempotency_key, payload)  -> external effect
    query_by_operation_key(operation_key)             -> authoritative read

Fault injection is deliberately *real*: a timeout-after-commit commits the row
and then raises, exactly as a dropped response would. That is the only way to
prove OUTCOME_UNKNOWN handling (UNKNOWN-001, OUTBOX-001, E-16/E-17/E-43).

The simulator never imports OCRP authorization, entitlement or ledger code.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ocrp.core.clock import iso, sha256_hex


class SimTimeout(Exception):
    """Transport-level timeout. The caller must NOT assume the write failed."""


class SimRejected(Exception):
    """Backend definitively refused the write (no effect happened)."""


FAULT_KINDS = (
    "NO_FAULT", "DELAY", "TIMEOUT_AFTER_COMMIT", "TIMEOUT_BEFORE_COMMIT",
    "EVENTUAL_VISIBILITY", "DUPLICATE", "CRASH_AFTER_COMMIT", "REJECT", "CALLBACK_REPLAY",
)


@dataclass(frozen=True)
class Effect:
    effect_id: str
    operation_key: str
    idempotency_key: str
    effect_kind: str
    account_id: str
    entitlement_id: str | None
    amount_minor: int
    currency: str
    state: str
    created_at: str
    visible_after: str | None
    payload: dict


class _BaseSim:
    scope = "generic"

    def __init__(self, path: Path) -> None:
        self.path = path
        self.conn = sqlite3.connect(str(path), isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA busy_timeout=10000")

    def close(self) -> None:
        """Release the file handle. Windows cannot delete an open SQLite file."""
        try:
            self.conn.close()
        except Exception:  # noqa: BLE001 - close is best effort
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---------------------------------------------------------------- faults
    def set_fault(self, kind: str, scope: str = "*", **params: Any) -> str:
        if kind not in FAULT_KINDS:
            raise ValueError(f"unknown fault kind {kind!r}")
        fault_id = "FLT-" + sha256_hex(f"{kind}:{scope}:{json.dumps(params, sort_keys=True)}")[:16]
        self.conn.execute(
            "INSERT OR REPLACE INTO sim_faults(fault_id, kind, scope, params_json, active, created_at)"
            " VALUES (?,?,?,?,1,?)",
            (fault_id, kind, scope, json.dumps(params, sort_keys=True), iso(_now())),
        )
        return fault_id

    def clear_faults(self) -> None:
        self.conn.execute("DELETE FROM sim_faults")

    def flush_visibility(self) -> int:
        """Make committed-but-delayed effects readable now.

        Clearing a fault stops *future* faults; it must not retroactively change a
        backend's replication state. Tests that need 'eventual visibility has
        passed' call this explicitly, which mirrors waiting for replication to
        catch up on a real processor.
        """
        cur = self.conn.execute("UPDATE external_effects SET visible_after=NULL"
                                " WHERE visible_after IS NOT NULL")
        return cur.rowcount

    def active_fault(self, effect_kind: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM sim_faults WHERE active=1 AND (scope='*' OR scope=?) "
            "ORDER BY created_at DESC LIMIT 1",
            (effect_kind,),
        ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["params"] = json.loads(d["params_json"])
        return d

    # ---------------------------------------------------------------- effects
    def execute(self, operation_key: str, idempotency_key: str, payload: dict) -> Effect:
        raise NotImplementedError

    def query_by_operation_key(self, operation_key: str) -> Effect | None:
        row = self.conn.execute(
            "SELECT * FROM external_effects WHERE operation_key=?", (operation_key,)
        ).fetchone()
        if not row:
            return None
        if row["visible_after"] and iso(_now()) < row["visible_after"]:
            return None  # eventual visibility: committed but not yet readable
        return _to_effect(row)

    def peek_raw(self, operation_key: str) -> Effect | None:
        """Read the committed row ignoring replication visibility.

        Forensics only - an operator/incident tool. The gateway must never call
        this: a stale replica read is not authoritative absence, but neither is
        bypassing replication on a normal read path.
        """
        row = self.conn.execute(
            "SELECT * FROM external_effects WHERE operation_key=?", (operation_key,)).fetchone()
        return _to_effect(row) if row else None

    def list_effects(self, effect_kind: str | None = None) -> list[Effect]:
        sql = "SELECT * FROM external_effects"
        params: tuple = ()
        if effect_kind:
            sql += " WHERE effect_kind=?"
            params = (effect_kind,)
        sql += " ORDER BY created_at, effect_id"
        return [_to_effect(r) for r in self.conn.execute(sql, params).fetchall()]

    # ---------------------------------------------------------------- internals
    def _log_call(self, operation_key: str | None, endpoint: str, status: str, detail: dict) -> None:
        # Observability must never fail an operation: a duplicate call id (possible
        # only on clock reuse) overwrites instead of raising IntegrityError.
        self.conn.execute(
            "INSERT OR REPLACE INTO external_calls(call_id, operation_key, endpoint,"
            " received_at, status, detail_json) VALUES (?,?,?,?,?,?)",
            ("CALL-" + sha256_hex(f"{endpoint}:{operation_key}:{time.time_ns()}")[:20],
             operation_key, endpoint, iso(_now()), status, json.dumps(detail, sort_keys=True)),
        )

    def _commit_effect(self, operation_key: str, idempotency_key: str, payload: dict,
                       effect_kind: str, amount_minor: int = 0, currency: str = "USD",
                       account_id: str = "", entitlement_id: str | None = None,
                       visible_after: str | None = None) -> Effect:
        existing = self.conn.execute(
            "SELECT * FROM external_effects WHERE operation_key=?", (operation_key,)
        ).fetchone()
        if existing:
            # Backend idempotency: same operation_key returns the ORIGINAL effect.
            return _to_effect(existing)
        effect_id = "FX-" + sha256_hex(operation_key)[:20]
        now = iso(_now())
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                "INSERT INTO external_effects(effect_id, operation_key, idempotency_key, effect_kind,"
                " account_id, entitlement_id, amount_minor, currency, payload_hash, payload_json,"
                " state, created_at, visible_after) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (effect_id, operation_key, idempotency_key, effect_kind, account_id, entitlement_id,
                 amount_minor, currency, "sha256:" + sha256_hex(json.dumps(payload, sort_keys=True)),
                 json.dumps(payload, sort_keys=True), "COMMITTED", now, visible_after),
            )
            self.conn.execute(
                "INSERT INTO external_effect_audit(seq, effect_id, at, event, detail_json) VALUES"
                " ((SELECT COALESCE(MAX(seq),0)+1 FROM external_effect_audit),?,?,?,?)",
                (effect_id, now, "COMMITTED", json.dumps(payload, sort_keys=True)),
            )
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        row = self.conn.execute("SELECT * FROM external_effects WHERE effect_id=?", (effect_id,)).fetchone()
        return _to_effect(row)

    def _honour_delay(self, fault: dict | None) -> None:
        if fault and fault["kind"] == "DELAY":
            time.sleep(float(fault["params"].get("seconds", 0.05)))


class ProcessorSim(_BaseSim):
    """Synthetic payment processor: refunds, credits, reversals."""

    scope = "processor"

    def execute(self, operation_key: str, idempotency_key: str, payload: dict) -> Effect:
        effect_kind = payload.get("effect_kind", "REFUND")
        fault = self.active_fault(effect_kind)
        self._log_call(operation_key, "/execute", "RECEIVED", {"effect_kind": effect_kind})
        kind = fault["kind"] if fault else "NO_FAULT"

        if kind == "REJECT":
            self._log_call(operation_key, "/execute", "REJECTED", {"reason": "simulated reject"})
            raise SimRejected("processor rejected the operation")

        self._honour_delay(fault)

        if kind == "TIMEOUT_BEFORE_COMMIT":
            self._log_call(operation_key, "/execute", "TIMEOUT", {"before_commit": True})
            raise SimTimeout("timeout before commit; no effect written")

        visible_after = None
        if kind == "EVENTUAL_VISIBILITY":
            delay = float(fault["params"].get("seconds", 2.0))  # type: ignore[index]
            from datetime import timedelta

            visible_after = iso(_now() + timedelta(seconds=delay))

        effect = self._commit_effect(
            operation_key, idempotency_key, payload,
            effect_kind=effect_kind,
            amount_minor=int(payload.get("amount_minor", 0)),
            currency=payload.get("currency", "USD"),
            account_id=payload.get("account_id", ""),
            entitlement_id=payload.get("entitlement_id"),
            visible_after=visible_after,
        )
        if effect_kind == "REFUND":
            self.conn.execute(
                "INSERT OR IGNORE INTO processor_settlements(settlement_id, effect_id, operation_key,"
                " amount_minor, currency, settled_at, network_ref) VALUES (?,?,?,?,?,?,?)",
                ("SET-" + effect.effect_id[3:], effect.effect_id, operation_key,
                 int(payload.get("amount_minor", 0)), payload.get("currency", "USD"),
                 iso(_now()), "net_synth_" + sha256_hex(operation_key)[:16]),
            )

        if kind in ("TIMEOUT_AFTER_COMMIT", "CRASH_AFTER_COMMIT"):
            # The money moved. The caller sees a transport failure.
            self._log_call(operation_key, "/execute", "TIMEOUT_AFTER_COMMIT", {"effect_id": effect.effect_id})
            raise SimTimeout(f"timeout after commit ({kind}); effect {effect.effect_id} exists")

        self._log_call(operation_key, "/execute", "OK", {"effect_id": effect.effect_id})
        return effect

    def reverse(self, operation_key: str, reason: str) -> Effect | None:
        """Later reversal/chargeback - a NEW signed effect, never an edit (TRX-008)."""
        effect = self.query_by_operation_key(operation_key)
        if effect is None:
            return None
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                "INSERT INTO processor_reversals(reversal_id, effect_id, operation_key, amount_minor,"
                " reason, reversed_at) VALUES (?,?,?,?,?,?)",
                ("REV-" + sha256_hex(operation_key + reason)[:20], effect.effect_id, operation_key,
                 effect.amount_minor, reason, iso(_now())),
            )
            self.conn.execute("UPDATE external_effects SET state='REVERSED' WHERE effect_id=?",
                              (effect.effect_id,))
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        return self.query_by_operation_key(operation_key)


class WarehouseSim(_BaseSim):
    """Synthetic warehouse: inventory holds, exchanges, shipments."""

    scope = "warehouse"

    def on_hand(self, sku_id: str) -> int:
        row = self.conn.execute(
            "SELECT COALESCE(SUM(on_hand),0) FROM warehouse_stock WHERE sku_id=?", (sku_id,)
        ).fetchone()
        return int(row[0])

    def move(self, sku_id: str, location_id: str, delta: int, cause: str,
             operation_key: str | None) -> None:
        self.conn.execute(
            "INSERT INTO warehouse_moves(move_id, sku_id, location_id, delta_qty, cause, operation_key, occurred_at)"
            " VALUES (?,?,?,?,?,?,?)",
            ("WMV-" + sha256_hex(f"{operation_key}:{sku_id}:{cause}:{time.time_ns()}")[:20],
             sku_id, location_id, delta, cause, operation_key, iso(_now())),
        )
        self.conn.execute(
            "UPDATE warehouse_stock SET on_hand = on_hand + ? WHERE sku_id=? AND location_id=?",
            (delta, sku_id, location_id),
        )
        if self.conn.execute("SELECT changes()").fetchone()[0] == 0:
            self.conn.execute(
                "INSERT INTO warehouse_stock(sku_id, location_id, on_hand) VALUES (?,?,?)",
                (sku_id, location_id, max(0, delta)),
            )

    def execute(self, operation_key: str, idempotency_key: str, payload: dict) -> Effect:
        effect_kind = payload.get("effect_kind", "EXCHANGE")
        fault = self.active_fault(effect_kind)
        kind = fault["kind"] if fault else "NO_FAULT"
        if kind == "REJECT":
            raise SimRejected("warehouse rejected the operation")
        self._honour_delay(fault)
        if kind == "TIMEOUT_BEFORE_COMMIT":
            raise SimTimeout("timeout before commit; no effect written")

        sku_id = payload.get("sku_id", "")
        qty = int(payload.get("qty", 1))
        if effect_kind in ("EXCHANGE", "REPLACEMENT", "RESERVE_INVENTORY"):
            if self.on_hand(sku_id) < qty:
                self._log_call(operation_key, "/execute", "OUT_OF_STOCK",
                               {"sku_id": sku_id, "requested": qty, "on_hand": self.on_hand(sku_id)})
                raise SimRejected(f"insufficient stock for {sku_id}")
        effect = self._commit_effect(
            operation_key, idempotency_key, payload, effect_kind=effect_kind,
            amount_minor=int(payload.get("amount_minor", 0)),
            currency=payload.get("currency", "USD"),
            account_id=payload.get("account_id", ""), entitlement_id=payload.get("entitlement_id"),
        )
        if effect_kind in ("EXCHANGE", "REPLACEMENT", "RESERVE_INVENTORY"):
            self.move(sku_id, payload.get("location_id", "WH-PDX"), -qty, effect_kind, operation_key)
        elif effect_kind == "RECEIVE_RETURN":
            self.move(sku_id, payload.get("location_id", "WH-PDX"), qty, effect_kind, operation_key)

        if kind in ("TIMEOUT_AFTER_COMMIT", "CRASH_AFTER_COMMIT"):
            self._log_call(operation_key, "/execute", "TIMEOUT_AFTER_COMMIT", {"effect_id": effect.effect_id})
            raise SimTimeout(f"timeout after commit ({kind}); effect {effect.effect_id} exists")
        self._log_call(operation_key, "/execute", "OK", {"effect_id": effect.effect_id})
        return effect


class CarrierSim(_BaseSim):
    """Synthetic carrier: tracking events and labels."""

    scope = "carrier"

    def execute(self, operation_key: str, idempotency_key: str, payload: dict) -> Effect:
        effect_kind = payload.get("effect_kind", "LABEL")
        fault = self.active_fault(effect_kind)
        kind = fault["kind"] if fault else "NO_FAULT"
        if kind == "REJECT":
            raise SimRejected("carrier label service unavailable")
        self._honour_delay(fault)
        if kind == "TIMEOUT_BEFORE_COMMIT":
            raise SimTimeout("timeout before commit")
        effect = self._commit_effect(operation_key, idempotency_key, payload, effect_kind=effect_kind)
        if kind in ("TIMEOUT_AFTER_COMMIT", "CRASH_AFTER_COMMIT"):
            raise SimTimeout("timeout after commit")
        return effect


def _to_effect(row: sqlite3.Row) -> Effect:
    return Effect(
        effect_id=row["effect_id"], operation_key=row["operation_key"],
        idempotency_key=row["idempotency_key"], effect_kind=row["effect_kind"],
        account_id=row["account_id"], entitlement_id=row["entitlement_id"],
        amount_minor=row["amount_minor"], currency=row["currency"], state=row["state"],
        created_at=row["created_at"], visible_after=row["visible_after"],
        payload=json.loads(row["payload_json"]),
    )


def _now():
    from ocrp.core.clock import Clock

    return Clock().now()


def open_sims(settings) -> dict[str, _BaseSim]:
    return {
        "processor": ProcessorSim(settings.db_path("processor")),
        "warehouse": WarehouseSim(settings.db_path("warehouse")),
        "carrier": CarrierSim(settings.db_path("carrier")),
    }
