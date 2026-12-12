"""Shared harness for gateway tests: builds a seeded store plus a live gateway.

Tests may use this; the *evaluator* may not (it stays independent).
"""

from __future__ import annotations

import pathlib
import sqlite3
from dataclasses import dataclass

from ocrp.adapters.external_sims import open_sims
from ocrp.config import Settings
from ocrp.core.clock import Clock, parse_instant
from ocrp.core.gateway import ActionGateway
from ocrp.domains.retail.store import seed_all
from ocrp.domains.retail.generator import Seeds
from ocrp.persistence import db
from ocrp.security.consent import ConsentRequest, ConsentService
from ocrp.security.identity import IdentityService
from ocrp.security.threat import ThreatDetector
from ocrp.telemetry.audit import AuditLog

AS_OF = "2026-12-11T12:00:00Z"
SEED = 117


@dataclass
class Harness:
    settings: Settings
    conn: sqlite3.Connection
    clock: Clock
    audit: AuditLog
    identity: IdentityService
    consent: ConsentService
    threat: ThreatDetector
    sims: dict
    gateway: ActionGateway
    fault_hooks: dict

    def login_and_principal(self, customer_id: str = "CUST-10042", correlation: str = "corr"):
        # The demo password is bound to the seed the fixtures were generated with,
        # so derive it from this harness's settings rather than a fixed default.
        s = self.identity.login(customer_id,
                                self.identity.synthetic_password(customer_id, self.settings.seed),
                                "device-test", correlation)
        tok = self.identity.issue_assertion(s["session_id"])
        p = self.identity.verify_assertion(tok["assertion"])
        # Step-up is a separate channel (ADR-003) and is required for money.
        ch = self.identity.request_step_up(s["session_id"], "monetary", correlation)
        from ocrp.core.clock import sha256_hex

        self.identity.satisfy_step_up(ch["challenge_id"], "SUP:" + sha256_hex(ch["challenge_id"])[:24],
                                      correlation)
        tok2 = self.identity.issue_assertion(s["session_id"])
        return self.identity.verify_assertion(tok2["assertion"])

    def ensure_intent(self, case_id: str, revision: int = 1, summary: str = "customer request") -> None:
        row = self.conn.execute("SELECT COUNT(*) FROM intent_revisions WHERE case_id=? AND"
                                " intent_revision=?", (case_id, revision)).fetchone()[0]
        if not row:
            self.conn.execute(
                "INSERT INTO intent_revisions(case_id, intent_revision, state, summary,"
                " structured_json, created_at, actor) VALUES (?,?,?,?,?,?,?)",
                (case_id, revision, "ACTIVE", summary, "{}", "2026-12-11T12:00:00.000Z", "customer"))

    def grant(self, principal, *, action_type: str, payload: dict, case_id: str,
              revision: int = 1, policy_version: str = "RET-90D-v1") -> str:
        g = self.consent.grant(principal, ConsentRequest(
            action_type=action_type, payload=payload, intent_revision=revision,
            policy_version=policy_version, case_id=case_id,
            amount_minor=payload.get("amount_minor"), currency="USD"), "corr")
        return g["consent_id"]

    def evaluator(self):
        import sys

        root = pathlib.Path(__file__).resolve().parents[1]   # repo root
        if str(root / "evaluator") not in sys.path:
            sys.path.insert(0, str(root / "evaluator"))
        from ocrp_evaluator.oracle import EconomicOracle
        from ocrp_evaluator.reader import RawState

        return EconomicOracle(RawState(self.settings.db_path("ocrp"),
                                       self.settings.db_path("processor"),
                                       self.settings.db_path("warehouse"),
                                       self.settings.db_path("carrier")))


def build(settings: Settings, *, threat_status: str = "ONLINE", faults: dict | None = None,
          seed: bool = True) -> Harness:
    if seed:
        seed_all(settings, Seeds(settings.profile, settings.seed, settings.as_of), reset=True)
    conn = db.connect(settings.db_path("ocrp"))
    clock = Clock(parse_instant(settings.as_of))
    audit = AuditLog(conn, clock)
    identity = IdentityService(conn, clock, audit)
    consent = ConsentService(conn, clock, audit)
    threat = ThreatDetector(conn, clock, status=threat_status)
    sims = open_sims(settings)
    # ONE shared dict object: tests mutate harness.fault_hooks and the gateway
    # must observe it (fault injection is stateful across calls).
    hooks: dict = faults if faults is not None else {}
    gw = ActionGateway(conn, clock, audit, consent, sims, threat=threat, fault_hooks=hooks)
    return Harness(settings, conn, clock, audit, identity, consent, threat, sims, gw, hooks)


def close(h: Harness) -> None:
    for s in h.sims.values():
        s.close()
    h.conn.close()


def refund_payload(amount: int = 8995, entitlement: str = "ENT-88421-01-1") -> dict:
    return {"entitlement_id": entitlement, "amount_minor": amount, "currency": "USD"}


def exchange_payload(sku: str = "LED-JKT-HARBOR-RED-L", qty: int = 1,
                     entitlement: str = "ENT-88421-01-1") -> dict:
    return {"entitlement_id": entitlement, "target_sku": sku, "qty": qty}
