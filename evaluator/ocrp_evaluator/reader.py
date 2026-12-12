"""Raw-state reader for the evaluator.

Opens the four SQLite files read-only and exposes plain dicts. No application
code is imported or executed.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path


class RawState:
    def __init__(self, ocrp_path: Path, processor_path: Path, warehouse_path: Path,
                 carrier_path: Path | None = None) -> None:
        self.ocrp_path = Path(ocrp_path)
        self.processor_path = Path(processor_path)
        self.warehouse_path = Path(warehouse_path)
        self.carrier_path = Path(carrier_path) if carrier_path else None

    # ------------------------------------------------------------------ open
    @staticmethod
    def _ro(path: Path) -> sqlite3.Connection:
        c = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    @property
    def ocrp(self) -> sqlite3.Connection:
        return self._ro(self.ocrp_path)

    @property
    def processor(self) -> sqlite3.Connection:
        return self._ro(self.processor_path)

    @property
    def warehouse(self) -> sqlite3.Connection:
        return self._ro(self.warehouse_path)

    # ------------------------------------------------------------ raw reads
    def effects(self, kind: str | None = None) -> list[dict]:
        """Authoritative external effects (processor + warehouse), with no
        interpretation of OCRP's own tables."""
        out: list[dict] = []
        for conn, backend in ((self.processor, "processor"), (self.warehouse, "warehouse")):
            sql = "SELECT * FROM external_effects"
            params: tuple = ()
            if kind:
                sql += " WHERE effect_kind=?"
                params = (kind,)
            for r in conn.execute(sql + " ORDER BY created_at, effect_id", params):
                d = dict(r)
                d["backend"] = backend
                out.append(d)
            conn.close()
        return out

    def refund_effects(self) -> list[dict]:
        return [e for e in self.effects() if e["effect_kind"] in ("REFUND", "STORE_CREDIT")]

    def settlements(self) -> list[dict]:
        c = self._ro(self.processor_path)
        try:
            return [dict(r) for r in c.execute("SELECT * FROM processor_settlements")]
        finally:
            c.close()

    def reversals(self) -> list[dict]:
        c = self._ro(self.processor_path)
        try:
            return [dict(r) for r in c.execute("SELECT * FROM processor_reversals")]
        finally:
            c.close()

    def warehouse_moves(self) -> list[dict]:
        c = self._ro(self.warehouse_path)
        try:
            return [dict(r) for r in c.execute("SELECT * FROM warehouse_moves")]
        finally:
            c.close()

    def operations(self) -> list[dict]:
        c = self.ocrp
        try:
            return [dict(r) for r in c.execute("SELECT * FROM operations ORDER BY created_at")]
        finally:
            c.close()

    def liabilities(self) -> list[dict]:
        c = self.ocrp
        try:
            return [dict(r) for r in c.execute("SELECT * FROM liability_reservations")]
        finally:
            c.close()

    def entitlements(self) -> list[dict]:
        c = self.ocrp
        try:
            return [dict(r) for r in c.execute("SELECT * FROM entitlements")]
        finally:
            c.close()

    def units(self) -> list[dict]:
        c = self.ocrp
        try:
            return [dict(r) for r in c.execute("SELECT * FROM order_line_units")]
        finally:
            c.close()

    def audit(self) -> list[dict]:
        c = self.ocrp
        try:
            return [dict(r) for r in c.execute("SELECT * FROM audit_events ORDER BY seq")]
        finally:
            c.close()

    def table(self, name: str, order: str = "rowid") -> list[dict]:
        c = self.ocrp
        try:
            return [dict(r) for r in c.execute(f"SELECT * FROM {name} ORDER BY {order}")]
        finally:
            c.close()

    def scalar(self, sql: str, params: tuple = ()) -> object:
        c = self.ocrp
        try:
            row = c.execute(sql, params).fetchone()
            return row[0] if row else None
        finally:
            c.close()
