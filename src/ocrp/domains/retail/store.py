"""Write generated fixtures into the four OCRP databases.

Order matters: migrator -> truncate (if reset) -> core business tables ->
derived entitlement ledger -> external simulator databases -> manifest.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ocrp import SCHEMA_VERSION
from ocrp.core.clock import canonical_json, iso, sha256_hex
from ocrp.domains.retail.generator import PROFILES, Gen, Seeds, generate
from ocrp.persistence import db, migrator

GENERATOR_VERSION = "ledbetter-gen/1"

CORE_TABLES_ORDERED: list[str] = [
    "tenants", "accounts", "customers", "account_memberships", "delegations", "addresses",
    "credentials_mock", "catalog_styles", "sku_variants", "promotions", "price_history",
    "coupon_redemptions", "loyalty_ledger", "inventory_locations", "orders", "order_lines",
    "order_line_units", "payments", "captures", "gift_tenders", "shipments", "shipment_lines",
    "tracking_events", "delivery_disputes", "carrier_claims", "return_requests", "return_lines",
    "return_receipts", "return_inspections", "exchanges", "replacement_orders", "labels",
    "refunds", "credits", "disputes_chargebacks", "inventory_ledger", "inventory_holds",
]

DERIVED_TABLES = ["entitlements", "issues", "claims", "evidence", "obligations", "handoffs",
                  "cases", "case_merges"]


def _columns(conn, table: str) -> set[str]:
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _insert_rows(conn, table: str, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    cols = sorted(rows[0].keys())
    unknown = set(cols) - _columns(conn, table)
    if unknown:
        raise RuntimeError(f"{table}: unknown columns {sorted(unknown)}")
    placeholders = ",".join("?" for _ in cols)
    collist = ",".join(f'"{c}"' for c in cols)
    sql = f'INSERT INTO "{table}" ({collist}) VALUES ({placeholders})'
    conn.executemany(sql, [tuple(r[c] for c in cols) for r in rows])
    return len(rows)


def _derive_entitlements(conn, as_of_iso: str) -> int:
    """One entitlement per purchased unit; capacity starts at captured paid value.

    `updated_at` is pinned to the simulated clock, never the wall clock: a
    wall-clock stamp here would make the canonical export differ between two
    builds of the same seed (ADR-007 reproducibility).
    """
    rows = conn.execute(
        """
        SELECT u.unit_id, u.entitlement_id, u.unit_paid_minor, ol.order_id, ol.order_line_id,
               ol.sku_id, ol.currency, o.account_id, o.status AS order_status
          FROM order_line_units u
          JOIN order_lines ol ON ol.order_line_id = u.order_line_id
          JOIN orders o ON o.order_id = ol.order_id
         ORDER BY u.unit_id
        """
    ).fetchall()
    out = []
    for r in rows:
        out.append({
            "entitlement_id": r["entitlement_id"],
            "unit_id": r["unit_id"],
            "account_id": r["account_id"],
            "tenant_id": "TEN-LEDBETTER",
            "order_id": r["order_id"],
            "order_line_id": r["order_line_id"],
            "sku_id": r["sku_id"],
            "currency": r["currency"],
            "captured_paid_minor": r["unit_paid_minor"],
            "refundable_capacity_minor": r["unit_paid_minor"],
            "version": 1,
            "updated_at": as_of_iso,
        })
    return _insert_rows(conn, "entitlements", out)


def _seed_simulators(conn_core, sim_conns: dict[str, Any], seeds: Seeds) -> dict[str, int]:
    """Populate warehouse stock and carrier events from the core business truth."""
    counts: dict[str, int] = {}
    wh = sim_conns["warehouse"]
    stock: dict[tuple[str, str], int] = {}
    for r in conn_core.execute("SELECT sku_id, location_id, SUM(delta_qty) AS q FROM inventory_ledger GROUP BY 1,2"):
        stock[(r["sku_id"], r["location_id"])] = int(r["q"] or 0)
    wh.executemany(
        "INSERT INTO warehouse_stock(sku_id, location_id, on_hand) VALUES (?,?,?)",
        sorted((k[0], k[1], max(0, v)) for k, v in stock.items()),
    )
    counts["warehouse_stock"] = len(stock)
    wh.executemany(
        "INSERT INTO warehouse_moves(move_id, sku_id, location_id, delta_qty, cause, operation_key, occurred_at)"
        " VALUES (?,?,?,?,?,?,?)",
        [(r["entry_id"], r["sku_id"], r["location_id"], r["delta_qty"], r["cause"], r["operation_id"], r["occurred_at"])
         for r in conn_core.execute("SELECT * FROM inventory_ledger ORDER BY entry_id")],
    )
    ca = sim_conns["carrier"]
    events = conn_core.execute("SELECT * FROM tracking_events ORDER BY event_id").fetchall()
    ca.executemany(
        "INSERT INTO carrier_events(event_id, tracking_id, carrier_event_code, event_time, received_at, source, authenticity)"
        " VALUES (?,?,?,?,?,?,?)",
        [(e["event_id"], e["shipment_id"], e["carrier_event_code"], e["event_time"], e["observed_time"],
          e["source"], e["authenticity"]) for e in events],
    )
    counts["carrier_events"] = len(events)
    return counts


def _reset_db(conn, only_ocrp: bool) -> None:
    conn.execute("PRAGMA foreign_keys = OFF")
    tables = [r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
        "AND name NOT IN ('schema_migrations','trigger_guard')").fetchall()]
    for t in tables:
        if only_ocrp and t in ("sim_meta",):
            continue
        conn.execute(f'DELETE FROM "{t}"')
    conn.execute("PRAGMA foreign_keys = ON")


def seed_all(settings, seeds: Seeds, *, reset: bool) -> dict[str, Any]:
    paths = settings.all_db_paths
    migrator.migrate_all(settings.data_dir, paths)

    gen: Gen = generate(seeds)

    core = db.connect(paths["ocrp"])
    try:
        if reset:
            _reset_db(core, only_ocrp=False)
        with db.immediate(core):
            for table in CORE_TABLES_ORDERED:
                _insert_rows(core, table, gen.out.get(table, []))
            _derive_entitlements(core, seeds.as_of)
            for k, v in (
                ("profile", seeds.profile), ("seed", str(seeds.seed)), ("as_of", seeds.as_of),
                ("schema_version", SCHEMA_VERSION), ("generator_version", GENERATOR_VERSION),
                # generated_at is wall time, kept for operators. It is excluded from
                # the canonical export so it cannot break seed reproducibility.
                ("generated_at", iso(datetime.now(UTC))),
            ):
                core.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?,?)", (k, v))
    finally:
        core.close()

    counts = {t: len(gen.out.get(t, [])) for t in CORE_TABLES_ORDERED}
    counts["entitlements"] = counts.get("entitlements", 0)

    core = db.connect(paths["ocrp"])
    sim_conns = {n: db.connect(paths[n]) for n in ("warehouse", "carrier", "processor")}
    try:
        if reset:
            for c in sim_conns.values():
                with db.immediate(c):
                    _reset_db(c, only_ocrp=False)
        with db.immediate(sim_conns["warehouse"]), db.immediate(sim_conns["carrier"]):
            counts.update(_seed_simulators(core, sim_conns, seeds))
    finally:
        core.close()
        for c in sim_conns.values():
            c.close()

    manifest = build_manifest(settings, seeds, counts, gen)
    out_path = settings.artifacts_dir / "fixtures" / f"manifest-{seeds.profile}-{seeds.seed}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    return manifest


def build_manifest(settings, seeds: Seeds, counts: dict[str, int], gen: Gen) -> dict[str, Any]:
    from ocrp.domains.retail.verifier import canonical_hash

    return {
        "generator_version": GENERATOR_VERSION,
        "schema_version": SCHEMA_VERSION,
        "profile": seeds.profile,
        "profile_spec": PROFILES[seeds.profile],
        "seed": seeds.seed,
        "as_of": seeds.as_of,
        "counts": counts,
        "canonical_sha256": canonical_hash(settings),
        "anomalies": [
            {"node": a.node, "id": a.id, "kind": a.kind,
             "expected_classification": a.expected_classification, "detail": a.detail}
            for a in gen.anomalies
        ],
        "anchors": {
            "customer": "CUST-10042", "order": "ORD-88421", "order_line": "OL-88421-01",
            "unit": "UNIT-88421-01-1", "entitlement": "ENT-88421-01-1",
            "sku": "LED-JKT-HARBOR-NVY-M", "paid_minor": 8995,
            "exchange_targets": ["LED-JKT-HARBOR-NVY-L", "LED-JKT-HARBOR-RED-L"],
            "policy_version": "RET-90D-v1",
        },
    }
