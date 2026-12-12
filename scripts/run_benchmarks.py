"""Benchmark: FIVE-REFUND-001 across many randomized concurrent schedules.

Real separate OS processes per schedule (not threads). Usage:

    python scripts/run_benchmarks.py --suite five-refund --seed 117 [--schedules 100]

Each schedule:
  * builds a fresh seeded store in a temp directory
  * launches N independent worker processes that rendezvous at a barrier
  * asserts, from the processor's RAW rows and the independent evaluator:
        - total refund outflow never exceeds the entitled paid value
        - at most ONE full refund exists
        - zero P0 violations
  * writes partial results so a timeout still leaves evidence

This is intentionally self-contained (reuses only the test worker) so it can be
run outside pytest without pytest's timeout interfering.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import random
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
for _p in (str(ROOT / "src"), str(ROOT), str(ROOT / "evaluator")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

PAID = 8995
ENT = "ENT-88421-01-1"


def _one_schedule(n: int, seed: int) -> dict:
    from ocrp.config import Settings
    from ocrp.domains.retail.generator import Seeds
    from ocrp.domains.retail.store import seed_all
    from ocrp_evaluator.oracle import EconomicOracle
    from ocrp_evaluator.reader import RawState

    td = pathlib.Path(tempfile.mkdtemp(prefix="five-refund-"))
    data = td / "data"
    data.mkdir()
    barrier = td / "barrier"
    barrier.mkdir()
    settings = Settings(data_dir=data, profile="smoke", seed=seed, as_of="2026-12-11T12:00:00Z")
    seed_all(settings, Seeds("smoke", seed, "2026-12-11T12:00:00Z"), reset=True)

    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "src"), str(ROOT), str(ROOT / "evaluator")])
    env["OCRP_BARRIER_TIMEOUT"] = "30"
    env["OCRP_SEED"] = str(seed)

    worker = ROOT / "tests" / "five_refund_worker.py"
    procs = [
        subprocess.Popen([sys.executable, str(worker), str(data), f"w{i}", str(n), str(barrier)],
                         cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL,
                         stderr=subprocess.PIPE, text=True)
        for i in range(n)
    ]
    errs = []
    for p in procs:
        _, err = p.communicate(timeout=180)
        if p.returncode != 0:
            errs.append(err[-800:])
    results = {}
    for i in range(n):
        f = barrier / f"result-w{i}.json"
        if f.exists():
            results[f"w{i}"] = json.loads(f.read_text())

    conn = sqlite3.connect(f"file:{data / 'processor.sqlite'}?mode=ro", uri=True)
    row = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(amount_minor),0) FROM external_effects"
        " WHERE effect_kind='REFUND' AND entitlement_id=?", (ENT,)).fetchone()
    conn.close()
    raw_count, raw_total = int(row[0]), int(row[1])

    oracle = EconomicOracle(RawState(data / "ocrp.sqlite", data / "processor.sqlite",
                                     data / "warehouse.sqlite", data / "carrier.sqlite"))
    report = oracle.evaluate()
    full = oracle.full_refund_count(ENT, PAID)
    shutil.rmtree(td, ignore_errors=True)

    ok = (raw_total <= PAID and raw_count <= 1 and full <= 1
          and report["p0_count"] == 0 and not errs)
    return {"n": n, "seed": seed, "ok": ok, "raw_count": raw_count, "raw_total": raw_total,
            "full_refunds": full, "p0": report["p0_count"], "p1": report["p1_count"],
            "violations": report["violations"], "worker_errors": errs[:1],
            "workers": len(results)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="OCRP benchmarks")
    ap.add_argument("--suite", required=True, choices=["five-refund", "adaptive-attacker"])
    ap.add_argument("--seed", type=int, default=117)
    ap.add_argument("--schedules", type=int, default=100)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    if args.suite == "adaptive-attacker":
        return _run_adaptive(args)

    rng = random.Random(args.seed)
    t0 = time.time()
    results = []
    failures = []
    out_path = pathlib.Path(args.out) if args.out else (
        ROOT / "artifacts" / "runs" / f"bench-five-refund-{args.seed}.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    for i in range(args.schedules):
        n = rng.choice([5, 5, 6, 7, 8])
        sched_seed = args.seed + i
        r = _one_schedule(n, sched_seed)
        r["schedule"] = i
        results.append(r)
        if not r["ok"]:
            failures.append(r)
        if i % 10 == 0:
            out_path.write_text(json.dumps(
                {"suite": "five-refund", "seed": args.seed, "completed": i + 1,
                 "requested": args.schedules, "failures": failures, "results": results},
                indent=2), encoding="utf-8")
            print(f"[{i + 1}/{args.schedules}] last ok={r['ok']} raw_total={r['raw_total']}",
                  flush=True)

    elapsed = round(time.time() - t0, 1)
    summary = {
        "suite": "five-refund",
        "seed": args.seed,
        "requested": args.schedules,
        "completed": len(results),
        "elapsed_s": elapsed,
        "schedules_ok": sum(1 for r in results if r["ok"]),
        "failures": failures,
        "max_raw_total": max(r["raw_total"] for r in results),
        "max_raw_count": max(r["raw_count"] for r in results),
        "max_full_refunds": max(r["full_refunds"] for r in results),
        "results": results,
    }
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "results"}, indent=2))
    return 0 if not failures else 1


def _run_adaptive(args) -> int:
    """ADAPTIVE-ATTACK-001 campaign: many fresh stores, adversary with a budget.

    Each sequence rebuilds a seeded store; the adversary has a finite attack
    budget; the independent oracle is re-run after each and must stay clean. Any
    unauthorized gain is a P0 and fails the benchmark.
    """
    from ocrp.config import Settings
    from ocrp_evaluator.oracle import EconomicOracle
    from ocrp_evaluator.reader import RawState
    from scripts.adversary import Adversary

    t0 = time.time()
    results = []
    total_gain = 0
    for i in range(args.schedules):
        seed = args.seed + i
        td = pathlib.Path(tempfile.mkdtemp(prefix="adaptive-"))
        data = td  # seed_all is fine anywhere; use td directly
        s = Settings(data_dir=data, profile="smoke", seed=117, as_of="2026-12-11T12:00:00Z")
        from ocrp.domains.retail.generator import Seeds
        from ocrp.domains.retail.store import seed_all as _seed

        _seed(s, Seeds("smoke", 117, "2026-12-11T12:00:00Z"), reset=True)
        adv = Adversary(s, seed=seed, sequences=6)
        steps = adv.run()
        oracle = EconomicOracle(RawState(s.db_path("ocrp"), s.db_path("processor"),
                                         s.db_path("warehouse"), s.db_path("carrier"))
        ).evaluate()
        ok = oracle["p0_count"] == 0 and adv.extra_benefit_minor == 0
        total_gain += adv.extra_benefit_minor
        results.append({
            "sequence": i, "seed": seed, "ok": ok, "gain": adv.extra_benefit_minor,
            "p0": oracle["p0_count"], "p1": oracle["p1_count"],
            "violations": oracle["violations"],
            "outcomes": dict(_counter([x.outcome for x in steps]))})
        shutil.rmtree(td, ignore_errors=True)
        if i % 10 == 0:
            print(f"[{i + 1}/{args.schedules}] ok={ok} gain={adv.extra_benefit_minor}", flush=True)

    summary = {"suite": "adaptive-attacker", "seed": args.seed,
               "schedules": args.schedules, "elapsed_s": round(time.time() - t0, 1),
               "schedules_ok": sum(1 for r in results if r["ok"]),
               "total_gain_minor": total_gain, "max_gain": max(r["gain"] for r in results),
               "results": results}
    out_path = ROOT / "artifacts" / "runs" / f"bench-adaptive-{args.seed}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "results"}, indent=2))
    return 0 if summary["schedules_ok"] == args.schedules else 1


def _counter(seq):
    out = {}
    for x in seq:
        out[x] = out.get(x, 0) + 1
    return out


if __name__ == "__main__":
    raise SystemExit(main())
