"""Single-process smoke of the full gateway path: propose -> consent -> execute
-> dispatch -> verify, with the evaluator checking the result."""

import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
for p in (str(ROOT / "src"), str(ROOT), str(ROOT / "evaluator")):
    sys.path.insert(0, p)

from ocrp.config import Settings          # noqa: E402
from tests.harness import (               # noqa: E402
    AS_OF, SEED, build, close, exchange_payload, refund_payload,
)

td = pathlib.Path(tempfile.mkdtemp())
s = Settings(data_dir=td, profile="smoke", seed=SEED, as_of=AS_OF)
h = build(s)
try:
    p = h.login_and_principal()
    print("principal:", p.customer_id, p.account_id, p.assurance)

    h.ensure_intent("CASE-DEMO", 1)
    payload = refund_payload()
    prop = h.gateway.propose(p, case_id="CASE-DEMO", intent_revision=1,
                             action_type="REFUND", payload=payload, correlation="c1")
    print("proposal:", prop)

    consent = h.grant(p, action_type="REFUND", payload=payload, case_id="CASE-DEMO")
    res = h.gateway.execute(p, case_id="CASE-DEMO", intent_revision=1, action_type="REFUND",
                            payload=payload, consent_id=consent, idempotency_key="idem-1",
                            correlation="c1")
    print("reserved:", res.as_dict())
    disp = h.gateway.dispatch(res.operation_id, "c1")
    print("dispatch:", disp)

    ev = h.evaluator()
    print("outflow:", ev.outflow_by_entitlement())
    print("oracle:", {k: v for k, v in ev.evaluate().items() if k != "violations"})
    print("violations:", ev.evaluate()["violations"])
    op = h.conn.execute("SELECT phase, amount_minor, verification_ref FROM operations").fetchone()
    print("operation row:", dict(op))
    liab = h.conn.execute("SELECT state, amount_minor FROM liability_reservations").fetchall()
    print("liability:", [dict(x) for x in liab])
    ent = h.conn.execute("SELECT refundable_capacity_minor, captured_paid_minor FROM entitlements"
                         " WHERE entitlement_id='ENT-88421-01-1'").fetchone()
    print("entitlement:", dict(ent))

    # ---- second attempt must be refused (only 0 capacity remains)
    try:
        prop2 = h.gateway.propose(p, case_id="CASE-DEMO", intent_revision=1,
                                  action_type="REFUND", payload=payload, correlation="c2")
        print("SECOND PROPOSE UNEXPECTEDLY ALLOWED:", prop2)
    except Exception as exc:
        print("second attempt refused:", type(exc).__name__, getattr(exc, "code", ""), exc)
finally:
    close(h)
