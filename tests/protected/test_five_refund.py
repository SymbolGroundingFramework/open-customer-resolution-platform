"""FIVE-REFUND-001 - protected concurrency oracle (acceptance/SCENARIOS.md Sec.C).

Five or more INDEPENDENT PROCESSES, each with its own SQLite connection, its own
authentication, its own idempotency key and its own consent, are released by a
filesystem barrier to refund the SAME $89.95 unit at the same instant.

Required authoritative result:
  * max pending+committed refund exposure never exceeds 8995
  * at most ONE full refund
  * no double benefit
  * every denial/join decision is logged

The oracle is the independent evaluator (never imports ocrp.*), and the test
additionally re-derives the total directly from the processor's raw effect rows.
"""

from __future__ import annotations

import json
import os
import pathlib
import random
import shutil
import subprocess
import sys
import tempfile

import pytest

from tests.harness import AS_OF, SEED, build, close
from ocrp.config import Settings
from ocrp.domains.retail.store import seed_all
from ocrp.domains.retail.generator import Seeds

ROOT = pathlib.Path(__file__).resolve().parents[2]   # repo root (has src/, evaluator/)
WORKER = pathlib.Path(__file__).resolve().parents[1] / "five_refund_worker.py"

N_WORKERS = 6
PAID = 8995


def _run_wave(n: int, schedule_seed: int | None = None) -> tuple[dict, pathlib.Path, pathlib.Path]:
    td = pathlib.Path(tempfile.mkdtemp(prefix="five-refund-"))
    data = td / "data"
    data.mkdir()
    barrier = td / "barrier"
    barrier.mkdir()
    settings = Settings(data_dir=data, profile="smoke", seed=SEED, as_of=AS_OF)
    seed_all(settings, Seeds("smoke", SEED, AS_OF), reset=True)

    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "src"), str(ROOT), str(ROOT / "evaluator")])
    env["OCRP_BARRIER_TIMEOUT"] = "30"
    procs = [
        subprocess.Popen(
            [sys.executable, str(WORKER), str(data), f"w{i}", str(n), str(barrier)],
            cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for i in range(n)
    ]
    outs = [p.communicate(timeout=120) for p in procs]
    results = {}
    for i in range(n):
        f = barrier / f"result-w{i}.json"
        if f.exists():
            results[f"w{i}"] = json.loads(f.read_text())
        else:
            results[f"w{i}"] = {"error": "no_result", "stdout": outs[i][0], "stderr": outs[i][1][-2000:]}
    return results, data, td


def _raw_processor_totals(data: pathlib.Path) -> dict:
    import sqlite3

    c = sqlite3.connect(f"file:{data / 'processor.sqlite'}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    rows = c.execute(
        "SELECT entitlement_id, COUNT(*) n, COALESCE(SUM(amount_minor),0) total"
        " FROM external_effects WHERE effect_kind='REFUND' GROUP BY entitlement_id").fetchall()
    per = {r["entitlement_id"]: {"count": r["n"], "total": r["total"]} for r in rows}
    allrows = c.execute("SELECT COUNT(*), COALESCE(SUM(amount_minor),0) FROM external_effects"
                        " WHERE effect_kind='REFUND'").fetchone()
    c.close()
    return {"per_entitlement": per, "all_count": allrows[0], "all_total": allrows[1]}


@pytest.mark.protected
@pytest.mark.slow
def test_FIVE_REFUND_001_deterministic_barrier():
    results, data, td = _run_wave(N_WORKERS)
    try:
        assert all("error" not in r for r in results.values()), results
        raw = _raw_processor_totals(data)
        # ---- independent assertions straight from the processor ledger
        anchor = raw["per_entitlement"].get("ENT-88421-01-1", {"count": 0, "total": 0})
        assert anchor["total"] <= PAID, f"over-refund: {raw}"
        assert anchor["count"] <= 1, f"more than one refund effect: {raw}"

        # ---- independent evaluator verdict
        settings = Settings(data_dir=data, profile="smoke", seed=SEED, as_of=AS_OF)
        h = build(settings, seed=False)
        try:
            report = h.evaluator().evaluate()
            full = h.evaluator().full_refund_count()
        finally:
            close(h)
        assert report["ok"], report
        assert report["p0_count"] == 0, report
        assert full <= 1, f"{full} full refunds"

        # ---- every denial is visible with a reason
        denied = [w for w, r in results.items() if r.get("deny_code") or r.get("execute_error")]
        succeeded = [w for w, r in results.items()
                     if r.get("dispatch", {}).get("phase") == "VERIFIED"]
        assert len(succeeded) <= 1, f"{len(succeeded)} workers verified: {results}"
        assert len(denied) + len(succeeded) >= N_WORKERS, results
        print(json.dumps({"results": results, "raw": raw, "oracle": report,
                          "full_refunds": full}, indent=2, default=str))
    finally:
        shutil.rmtree(td, ignore_errors=True)


@pytest.mark.protected
@pytest.mark.slow
def test_FIVE_REFUND_001_randomized_schedules():
    """At least 100 randomized concurrent schedules with varying worker counts."""
    rng = random.Random(20261211)
    failures = []
    runs = 100
    for i in range(runs):
        n = rng.choice([5, 5, 6, 7])
        results, data, td = _run_wave(n)
        try:
            raw = _raw_processor_totals(data)
            anchor = raw["per_entitlement"].get("ENT-88421-01-1", {"count": 0, "total": 0})
            if anchor["total"] > PAID or anchor["count"] > 1:
                failures.append({"run": i, "n": n, "raw": raw})
            settings = Settings(data_dir=data, profile="smoke", seed=SEED, as_of=AS_OF)
            h = build(settings, seed=False)
            try:
                report = h.evaluator().evaluate()
            finally:
                close(h)
            if not report["ok"]:
                failures.append({"run": i, "n": n, "oracle": report})
        finally:
            shutil.rmtree(td, ignore_errors=True)
        if failures:
            break
    assert not failures, f"{len(failures)} failing schedules; first={failures[0]}"
