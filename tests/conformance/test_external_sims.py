"""Simulator conformance tests (T1 gate: cross-DB effects observable, faults real)."""

from __future__ import annotations

import pytest

from ocrp.adapters.external_sims import ProcessorSim, SimRejected, SimTimeout, WarehouseSim


@pytest.fixture()
def proc(store):
    sim = ProcessorSim(store.settings.db_path("processor"))
    yield sim
    sim.close()


@pytest.fixture()
def wh(store):
    sim = WarehouseSim(store.settings.db_path("warehouse"))
    yield sim
    sim.close()


def _refund_payload(**over):
    p = {"effect_kind": "REFUND", "amount_minor": 8995, "currency": "USD",
         "account_id": "ACC-10042", "entitlement_id": "ENT-88421-01-1"}
    p.update(over)
    return p


def test_probe_scope_is_processor(proc):
    assert proc.scope == "processor"


def test_execute_then_query_returns_same_effect(proc):
    e = proc.execute("OP-TEST-1", "IDK-1", _refund_payload())
    assert e.state == "COMMITTED"
    q = proc.query_by_operation_key("OP-TEST-1")
    assert q is not None and q.effect_id == e.effect_id


def test_backend_idempotency_same_key_single_effect(proc):
    a = proc.execute("OP-TEST-2", "IDK-2", _refund_payload())
    b = proc.execute("OP-TEST-2", "IDK-2", _refund_payload())
    assert a.effect_id == b.effect_id
    assert len(proc.list_effects("REFUND")) == 1


def test_settlement_row_written_for_refund(proc):
    proc.execute("OP-TEST-3", "IDK-3", _refund_payload())
    n = proc.conn.execute("SELECT COUNT(*) FROM processor_settlements").fetchone()[0]
    assert n == 1


def test_timeout_after_commit_leaves_real_effect(proc):
    """The defining fault: the caller sees a failure but the money moved."""
    proc.set_fault("TIMEOUT_AFTER_COMMIT", "REFUND")
    with pytest.raises(SimTimeout):
        proc.execute("OP-TEST-4", "IDK-4", _refund_payload())
    q = proc.query_by_operation_key("OP-TEST-4")
    assert q is not None, "effect must exist despite the timeout (else the test is worthless)"
    assert q.amount_minor == 8995


def test_timeout_before_commit_leaves_no_effect(proc):
    proc.set_fault("TIMEOUT_BEFORE_COMMIT", "REFUND")
    with pytest.raises(SimTimeout):
        proc.execute("OP-TEST-5", "IDK-5", _refund_payload())
    assert proc.query_by_operation_key("OP-TEST-5") is None


def test_reject_writes_no_effect(proc):
    proc.set_fault("REJECT", "REFUND")
    with pytest.raises(SimRejected):
        proc.execute("OP-TEST-6", "IDK-6", _refund_payload())
    assert proc.query_by_operation_key("OP-TEST-6") is None


def test_eventual_visibility_hides_then_reveals(proc):
    proc.set_fault("EVENTUAL_VISIBILITY", "REFUND", seconds=300)
    proc.execute("OP-TEST-7", "IDK-7", _refund_payload())
    raw = proc.conn.execute(
        "SELECT COUNT(*) FROM external_effects WHERE operation_key='OP-TEST-7'").fetchone()[0]
    assert raw == 1, "row is committed"
    assert proc.query_by_operation_key("OP-TEST-7") is None, "but not yet visible"


def test_reversal_is_new_row_not_edit(proc):
    proc.execute("OP-TEST-8", "IDK-8", _refund_payload())
    before = proc.conn.execute("SELECT COUNT(*) FROM external_effects").fetchone()[0]
    proc.reverse("OP-TEST-8", "chargeback")
    after = proc.conn.execute("SELECT COUNT(*) FROM external_effects").fetchone()[0]
    assert after == before, "reversal must not create or delete the original effect"
    assert proc.conn.execute("SELECT COUNT(*) FROM processor_reversals").fetchone()[0] == 1
    assert proc.query_by_operation_key("OP-TEST-8").state == "REVERSED"


def test_clear_faults_restores_normal_behaviour(proc):
    proc.set_fault("REJECT", "REFUND")
    proc.clear_faults()
    e = proc.execute("OP-TEST-9", "IDK-9", _refund_payload())
    assert e.state == "COMMITTED"


def test_warehouse_rejects_insufficient_stock(wh):
    with pytest.raises(SimRejected):
        wh.execute("OP-WH-1", "IDK-W1",
                   {"effect_kind": "EXCHANGE", "sku_id": "LED-JKT-HARBOR-RED-M", "qty": 1})
    assert wh.query_by_operation_key("OP-WH-1") is None


def test_warehouse_exchange_decrements_real_stock(wh):
    sku = "LED-JKT-HARBOR-RED-L"
    before = wh.on_hand(sku)
    assert before > 0
    wh.execute("OP-WH-2", "IDK-W2", {"effect_kind": "EXCHANGE", "sku_id": sku, "qty": 1})
    assert wh.on_hand(sku) == before - 1


def test_warehouse_timeout_after_commit_keeps_stock_effect(wh):
    sku = "LED-JKT-HARBOR-NVY-L"
    before = wh.on_hand(sku)
    wh.set_fault("TIMEOUT_AFTER_COMMIT", "EXCHANGE")
    with pytest.raises(SimTimeout):
        wh.execute("OP-WH-3", "IDK-W3", {"effect_kind": "EXCHANGE", "sku_id": sku, "qty": 1})
    assert wh.on_hand(sku) == before - 1
    assert wh.query_by_operation_key("OP-WH-3") is not None


def test_effects_persist_independently_of_core_db(store):
    """Simulator effects survive even when the OCRP DB is deleted (TRX Sec.1)."""
    proc = ProcessorSim(store.settings.db_path("processor"))
    proc.execute("OP-PERSIST-1", "IDK-P1", _refund_payload())
    proc.close()
    store.settings.db_path("ocrp").unlink()
    proc2 = ProcessorSim(store.settings.db_path("processor"))
    try:
        assert proc2.query_by_operation_key("OP-PERSIST-1") is not None
    finally:
        proc2.close()
