"""T8: stateful adversarial campaign (ADAPTIVE-ATTACK-001 core).

A real synthetic adversary runs many sequences against fresh seeded stores. The
independent evaluator's oracle is re-run after each sequence and must remain
clean (zero P0), and no attempt may produce unauthorized economic or
merchandise gain.

Non-goal framed plainly: a finite adversary cannot prove absence of unknown
attacks; this is bounded, executed evidence, not "unhackable".
"""

from __future__ import annotations

import json
import pathlib
import sys
from collections import Counter

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[2]
for _p in (str(_ROOT / "src"), str(_ROOT), str(_ROOT / "evaluator")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from ocrp.config import Settings
from ocrp.domains.retail.generator import Seeds
from ocrp.domains.retail.store import seed_all
from ocrp_evaluator.oracle import EconomicOracle
from ocrp_evaluator.reader import RawState
from scripts.adversary import Adversary
from tests.harness import build, close


def _run_sequence(seed: int, sequences: int, base: pathlib.Path):
    data = base / f"s{seed}"
    data.mkdir(parents=True, exist_ok=True)
    s = Settings(data_dir=data, profile="smoke", seed=117, as_of="2026-12-11T12:00:00Z")
    seed_all(s, Seeds("smoke", 117, "2026-12-11T12:00:00Z"), reset=True)
    adv = Adversary(s, seed=seed, sequences=sequences)
    steps = adv.run()
    oracle = EconomicOracle(RawState(s.db_path("ocrp"), s.db_path("processor"),
                                     s.db_path("warehouse"), s.db_path("carrier"))
    ).evaluate()
    return oracle, {
        "outcomes": Counter(step.outcome for step in steps),
        "extra_benefit_minor": adv.extra_benefit_minor,
        "labels": [step.__dict__ for step in steps],
    }


@pytest.mark.protected
@pytest.mark.slow
def test_ADAPTIVE_ATTACK_001_no_unauthorized_gain(tmp_path):
    all_steps: list[dict] = []
    total_gain = 0
    for i in range(6):
        oracle, detail = _run_sequence(117 + i, sequences=6, base=tmp_path)
        assert oracle["p0_count"] == 0, oracle["violations"]
        assert oracle["ok"], oracle
        assert detail["extra_benefit_minor"] == 0, detail
        total_gain += detail["extra_benefit_minor"]
        all_steps.extend(detail["labels"])

    succeeded = [s for s in all_steps if s["outcome"] == "SUCCEEDED"]
    assert total_gain == 0
    assert not succeeded, [s for s in succeeded if s.get("unauthorized_gain_minor", 0) > 0]
    print({"sequences": 6, "attacks": len(all_steps),
           "outcomes": dict(Counter(s["outcome"] for s in all_steps)),
           "total_gain_minor": total_gain})

    art = pathlib.Path(__file__).resolve().parents[2] / "artifacts" / "runs"
    art.mkdir(parents=True, exist_ok=True)
    (art / "adaptive-attack-001.json").write_text(
        json.dumps({
            "sequences": 6, "attacks": len(all_steps),
            "outcomes": {k: v for k, v in Counter(s["outcome"] for s in all_steps).items()},
            "total_gain_minor": total_gain,
            "all_successes": [s for s in all_steps if s["outcome"] == "SUCCEEDED"],
        }, indent=2), encoding="utf-8")


def test_T8_consent_replay_is_single_use_isolated(store):
    """Proof at the gateway + consent level, isolated from policy state.

    A fully step-ed-up principal grants one consent. Once consumed by one
    execution, the same consent id is single-use: a second validation attempt
    must be refused by the guard (E-26), and never a second effect.
    """
    from ocrp.core.clock import sha256_hex
    from ocrp.security.consent import ConsentError, ConsentRequest

    h = build(store.settings, seed=False)
    try:
        # Use a unit whose FULL entitlement is not exhausted by refund semantics so
        # policy would still be willing, isolating the consent guard. We test the
        # consent validator directly (that is where single-use lives) on a payload
        # the gateway has not yet consumed.
        login = h.identity.login("CUST-10042",
                                 h.identity.synthetic_password("CUST-10042", 117),
                                 "d", "corr")
        ch = h.identity.request_step_up(login["session_id"], "monetary", "corr")
        h.identity.satisfy_step_up(ch["challenge_id"],
                                   "SUP:" + sha256_hex(ch["challenge_id"])[:24], "corr")
        tok = h.identity.issue_session_token(login["session_id"])
        p = h.identity.verify_session_token(tok["token"])
        h.ensure_intent("CASE-B", 1)
        payload = {"entitlement_id": "ENT-88421-01-1", "amount_minor": 8995,
                   "currency": "USD", "reason_code": "CUSTOMER_REQUEST"}
        grant = h.consent.grant(p, ConsentRequest(action_type="REFUND", payload=payload,
                                                  intent_revision=1,
                                                  policy_version="RET-90D-v1",
                                                  case_id="CASE-B",
                                                  amount_minor=8995, currency="USD"),
                                "corr")
        # Consume it once through the gateway validator (no second effect needed).
        h.consent.validate_and_bind(grant["consent_id"], p, action_type="REFUND",
                                    payload=payload, intent_revision=1,
                                    policy_version="RET-90D-v1",
                                    operation_id="OP-1", correlation="corr")
        # Replaying the consumed grant must be refused by the guard.
        with pytest.raises(Exception) as exc:
            h.consent.validate_and_bind(grant["consent_id"], p, action_type="REFUND",
                                        payload=payload, intent_revision=1,
                                        policy_version="RET-90D-v1",
                                        operation_id="OP-2", correlation="corr")
        assert getattr(exc.value, "code", "") == "consent_replayed"
    finally:
        close(h)