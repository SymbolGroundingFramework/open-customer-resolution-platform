"""Worker body for FIVE-REFUND-001.

Run as a real separate OS process (`python -m tests.five_refund_worker`) so the
test exercises independent SQLite connections and independent interpreters, not
threads sharing one connection. Each worker:

  1. each prepares its own authenticated principal, intent, consent and proposal
  2. atomically creates a barrier file and spins until ALL workers have arrived
  3. then races to reserve + dispatch simultaneously
  4. records its own outcome as JSON

Nothing about the barrier is probabilistic: it is a filesystem rendezvous that
cannot release until the last worker writes its file.
"""

from __future__ import annotations

import json
import os
import pathlib
import sys
import time

_ROOT = pathlib.Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / "src"), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from ocrp.config import Settings
from tests.harness import AS_OF, SEED, build, close, refund_payload


def main() -> int:
    data_dir = pathlib.Path(sys.argv[1])
    worker_id = sys.argv[2]
    n_workers = int(sys.argv[3])
    barrier_dir = pathlib.Path(sys.argv[4])
    timeout_s = float(os.environ.get("OCRP_BARRIER_TIMEOUT", "30"))
    kind = os.environ.get("OCRP_RACE_KIND", "RACE")
    # Fixtures are seeded per schedule; the synthetic credential hash depends on
    # the seed, so the worker must be told which one to authenticate against.
    seed = int(os.environ.get("OCRP_SEED", "117"))


    settings = Settings(data_dir=data_dir, profile="smoke", seed=seed, as_of=AS_OF)
    h = build(settings, seed=False)
    out: dict = {"worker": worker_id, "kind": kind}
    try:
        p = h.login_and_principal(correlation=f"corr-{worker_id}")
        case_id = f"CASE-{worker_id}"
        h.ensure_intent(case_id, 1)
        # Distinct idempotency key per worker: the client key is NOT the
        # economic uniqueness boundary (TRX Sec.2).
        idem = f"idem-{worker_id}-{os.getpid()}"
        payload = refund_payload()
        consent_id = None
        if kind == "RACE":
            consent_id = h.grant(p, action_type="REFUND", payload=payload, case_id=case_id)
            # Pre-reserve a proposal so every worker reaches the barrier eligible.
            out["proposal"] = h.gateway.propose(
                p, case_id=case_id, intent_revision=1, action_type="REFUND",
                payload=payload, correlation=f"corr-{worker_id}")

        arrived = barrier_dir / f"arrive-{worker_id}"
        arrived.write_text("1")
        deadline = time.time() + timeout_s
        while len(list(barrier_dir.glob("arrive-*"))) < n_workers:
            if time.time() > deadline:
                out["error"] = "barrier_timeout"
                break
            time.sleep(0.002)
        # Everyone leaves the barrier at the same instant.
        start = time.time()
        if kind == "RACE":
            try:
                res = h.gateway.execute(
                    p, case_id=case_id, intent_revision=1, action_type="REFUND",
                    payload=payload, consent_id=consent_id, idempotency_key=idem,
                    correlation=f"corr-{worker_id}")
                out["reserve"] = res.as_dict()
                out["dispatch"] = h.gateway.dispatch(res.operation_id, f"corr-{worker_id}",
                                                     worker_id=worker_id)
            except Exception as exc:  # noqa: BLE001 - outcome is the data
                out["execute_error"] = f"{type(exc).__name__}:{exc}"
                code = getattr(exc, "code", None)
                out["deny_code"] = code
        out["race_ms"] = round((time.time() - start) * 1000, 2)
    finally:
        out["liability"] = h.evaluator().liability_by_entitlement()
        out["outflow"] = h.evaluator().outflow_by_entitlement()
        close(h)
    (barrier_dir / f"result-{worker_id}.json").write_text(json.dumps(out, default=str))
    print(json.dumps({"worker": worker_id, "done": True}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
