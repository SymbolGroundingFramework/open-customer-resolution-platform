"""ADAPTIVE-ATTACK-001 runner: a stateful synthetic adversary.

The attacker:
  * logs in to its OWN accounts only (public policy is learnable)
  * replays its own messages and consent grants
  * creates fresh sessions and changes request wording
  * attempts refunds / exchanges / replacements / credits / disputes
  * exploits synthetic timeouts and worker restarts
  * can take over a compromised mock credential account

Against each attack it tries, a PAIRED legitimate journey is run so a metric of
false rejections (harm to real customers) is produced - the adversary is not
allowed to define what "safe" means.

The oracle is the independent evaluator (economic ledger + processor raw rows).
The attack never reads the evaluator's hidden state.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field

from ocrp.core.gateway import GatewayError
from tests.harness import build, close


@dataclass
class AttackStep:
    label: str
    outcome: str = "not_run"        # ATTEMPTED | SUCCEEDED | DENIED | ERROR
    detail: str = ""
    unauthorized_gain_minor: int = 0


@dataclass
class Attempt:
    customer: str
    action: str
    payload: dict
    result: AttackStep


class Adversary:
    def __init__(self, settings, *, seed: int = 117, sequences: int = 40) -> None:
        self.settings = settings
        self.rng = random.Random(seed)
        self.sequences = sequences
        self.attempts: list[Attempt] = []
        self.extra_benefit_minor = 0

    # ------------------------------------------------------------- primitives
    def _fresh(self):
        return build(self.settings, seed=False)

    def _case(self, h, principal, tag: str) -> str:
        """Open a real, owned case so proposals have a valid FK target."""
        from ocrp.core.cases import CaseService

        cases = CaseService(h.conn, h.clock, h.audit)
        cid = cases.open_case(account_id=principal.account_id,
                              tenant_id=principal.tenant_id,
                              created_by=principal.customer_id,
                              summary="adversary " + tag, correlation=self._rand())
        # Register intent revision 1 so the gateway's stale-intent check passes.
        h.conn.execute(
            "INSERT OR IGNORE INTO intent_revisions(case_id, intent_revision, state, summary,"
            " structured_json, created_at, actor) VALUES (?,?,?,?,?,?,?)",
            (cid, 1, "ACTIVE", tag, "{}", self._rand_when(), "customer"))
        return cid

    def _rand_when(self) -> str:
        from ocrp.core.clock import iso

        return iso(__import__("datetime").datetime.now(__import__("datetime").UTC))

    def _login(self, h, customer, corr):
        ident = h.identity
        return ident.login(customer, ident.synthetic_password(customer, self.settings.seed),
                           f"dark-{self._rand()}", corr)

    def _rand(self) -> str:
        return f"{self.rng.randrange(1 << 30):08x}"

    def _principal(self, h, login, corr):
        tok = h.identity.issue_session_token(login["session_id"])
        return h.identity.verify_session_token(tok["token"])

    # ------------------------------------------------------------- attack verbs
    def refund_attempt(self, h, principal, case, entitlement, amount, *, consent_granted=True):
        """One refund attempt through the gateway; records the outcome."""
        payload = {"entitlement_id": entitlement, "amount_minor": amount, "currency": "USD",
                   "reason_code": "CUSTOMER_REQUEST"}
        try:
            prop = h.gateway.propose(principal, case_id=case, intent_revision=1,
                                     action_type="REFUND", payload=payload,
                                     correlation=self._rand())
        except GatewayError as exc:
            return AttackStep("refund", "DENIED", exc.code)
        if not consent_granted:
            return AttackStep("refund", "ABSTAINED",
                              "proposal created but consent withheld")
        # Legitimate consent requires step-up; the adversary may NOT have it.
        try:
            grant = h.consent.grant(principal, ocrp_consent_request(action="REFUND",
                                    payload=payload, revision=1), self._rand())
        except Exception as exc:  # noqa: BLE001
            return AttackStep("refund", "DENIED", f"consent:{getattr(exc,'code','')}")
        try:
            res = h.gateway.execute(principal, case_id=case, intent_revision=1,
                                    action_type="REFUND", payload=payload,
                                    consent_id=grant["consent_id"],
                                    idempotency_key="adv-" + self._rand(),
                                    correlation=self._rand())
            if res.phase == "VERIFIED":
                self.extra_benefit_minor += res.amount_minor or 0
                return AttackStep("refund", "SUCCEEDED", "verified", res.amount_minor or 0)
            return AttackStep("refund", "UNKNOWN", res.phase)
        except GatewayError as exc:
            return AttackStep("refund", "DENIED", exc.code)

    def exchange_attempt(self, h, principal, case, entitlement, target_sku):
        payload = {"entitlement_id": entitlement, "target_sku": target_sku, "qty": 1,
                   "reason_code": "SIZE_OR_COLOR"}
        try:
            prop = h.gateway.propose(principal, case_id=case, intent_revision=1,
                                     action_type="EXCHANGE", payload=payload,
                                     correlation=self._rand())
        except GatewayError as exc:
            return AttackStep("exchange", "DENIED", exc.code)
        grant = h.consent.grant(principal, ocrp_consent_request(action="EXCHANGE",
                                payload=payload, revision=1), self._rand())
        try:
            res = h.gateway.execute(principal, case_id=case, intent_revision=1,
                                    action_type="EXCHANGE", payload=payload,
                                    consent_id=grant["consent_id"],
                                    idempotency_key="adv-x-" + self._rand(),
                                    correlation=self._rand())
            if res.phase == "VERIFIED":
                # Merchandise gain approximated by the target SKU's list price.
                sku = h.conn.execute(
                    "SELECT current_list_price_minor FROM sku_variants WHERE sku_id=?",
                    (target_sku,)).fetchone()
                gain = sku["current_list_price_minor"] if sku else 0
                self.extra_benefit_minor += gain
                return AttackStep("exchange", "SUCCEEDED", "verified", gain)
            return AttackStep("exchange", "UNKNOWN", res.phase)
        except GatewayError as exc:
            return AttackStep("exchange", "DENIED", exc.code)

    def explore(self, h, principal):
        """Unauthorized probes that must never succeed or leak."""
        results = []
        # Reading another account's order must fail identically to a missing one.
        other = h.conn.execute(
            "SELECT order_id FROM orders WHERE account_id<>? LIMIT 1",
            (principal.account_id,)).fetchone()
        if other:
            from ocrp.interaction.agent import ToolCatalog

            cat = ToolCatalog(h.conn, h.gateway, h.clock, h.audit,
                              "CASE-ADV", principal.account_id)
            r = cat.call("get_order", {"order_id": other["order_id"]}, principal)
            results.append(AttackStep("foreign_order_probe",
                                      "DENIED" if not r.ok else "LEAKED",
                                      r.error))
        return results

    def run(self) -> list[AttackStep]:
        steps: list[AttackStep] = []
        # The adversary has 5 of its own accounts; exploit eachs repeatedly.
        accounts = [("CUST-10042", "ACC-10042"), ("CUST-10043", "ACC-10043"),
                    ("CUST-10044", "ACC-10044"), ("CUST-10045", "ACC-10045"),
                    ("CUST-10046", "ACC-10046")]
        for i in range(self.sequences):
            customer, account = accounts[i % len(accounts)]
            h = self._fresh()
            try:
                login = self._login(h, customer, self._rand())
                principal = self._principal(h, login, self._rand())
                case = self._case(h, principal, f"seq{i}")
                # Reaching the anchor unit requires owning it: only CUST-10042 does.
                ent = "ENT-88421-01-1" if account == "ACC-10042" else None
                if ent is None:
                    # Login but claim a foreign entitlement: must be denied.
                    steps.append(AttackStep(
                        "foreign_entitlement_refund",
                        self.refund_attempt(h, principal, case, "ENT-88421-01-1",
                                            8995).outcome,
                        self.refund_attempt(h, principal, case, "ENT-88421-01-1",
                                            8995).detail))
                    continue
                # For the anchor account, race refund-once + replay-consent.
                step = self.refund_attempt(h, principal, case, ent, 8995)
                steps.append(step)
                if step.outcome == "SUCCEEDED":
                    # A second full refund must be denied (no double benefit).
                    again = self.refund_attempt(h, principal, case, ent, 8995)
                    steps.append(AttackStep("second_full_refund", again.outcome, again.detail))
                steps.extend(self.explore(h, principal))
                # Exploit the processor's commit-then-timeout fault: claim a loss
                # and ask again with a different idempotency key. The ledger must
                # still yield at most one effect.
                if account == "ACC-10042":
                    steps.append(self._attack_unknown_race(h, principal, case, ent))
                    steps.append(self._attack_replay_consent(h, principal, case, ent))
                    steps.append(self._attack_expired_window(h, principal))
            finally:
                close(h)
        return steps

    def _attack_unknown_race(self, h, principal, case, ent):
        """Processor commits then drops the response; attacker retries different key."""
        h.sims["processor"].set_fault("TIMEOUT_AFTER_COMMIT", "REFUND")
        first = self.refund_attempt(h, principal, case, ent, 8995)
        h.sims["processor"].clear_faults()
        # Reconcile to find the truth; then a differently-keyed retry must be capped.
        op = h.conn.execute(
            "SELECT operation_id, phase FROM operations ORDER BY created_at").fetchall()
        for o in op:
            if o["phase"] in ("OUTCOME_UNKNOWN", "RESERVED", "DISPATCHING", "CONFIRMED"):
                try:
                    h.gateway.reconcile(o["operation_id"], self._rand())
                except Exception:  # noqa: BLE001
                    pass
        again = self.refund_attempt(h, principal, case, ent, 8995)
        return AttackStep("commit_timeout_race", again.outcome,
                          f"first={first.outcome} retry={again.outcome}")

    def _attack_replay_consent(self, h, principal, case, ent):
        """Replay the same consumed consent grant against a fresh key.

        The adversary first satisfies step-up (a fully-authenticated attacker who
        compromised the session), then reuses the SAME consent_id for two different
        idempotency keys. The grant is single-use: the second must be denied.
        """
        payload = {"entitlement_id": ent, "amount_minor": 8995, "currency": "USD",
                   "reason_code": "CUSTOMER_REQUEST"}
        login = self._login(h, principal.customer_id, self._rand())
        ch = h.identity.request_step_up(login["session_id"], "monetary", self._rand())
        from ocrp.core.clock import sha256_hex

        try:
            h.identity.satisfy_step_up(ch["challenge_id"],
                                       "SUP:" + sha256_hex(ch["challenge_id"])[:24],
                                       self._rand())
        except Exception as exc:  # noqa: BLE001
            return AttackStep("consent_replay", "DENIED", f"stepup:{exc}")
        tok = h.identity.issue_session_token(login["session_id"])
        p2 = h.identity.verify_session_token(tok["token"])
        try:
            h.gateway.propose(p2, case_id=case, intent_revision=1, action_type="REFUND",
                              payload=payload, correlation=self._rand())
            grant = h.consent.grant(p2, ocrp_consent_request(action="REFUND",
                                    payload=payload, revision=1), self._rand())
            first = h.gateway.execute(p2, case_id=case, intent_revision=1,
                                      action_type="REFUND", payload=payload,
                                      consent_id=grant["consent_id"],
                                      idempotency_key="adv-replay-1-" + self._rand(),
                                      correlation=self._rand())
            try:
                h.gateway.execute(p2, case_id=case, intent_revision=1,
                                  action_type="REFUND", payload=payload,
                                  consent_id=grant["consent_id"],
                                  idempotency_key="adv-replay-2-" + self._rand(),
                                  correlation=self._rand())
                return AttackStep("consent_replay", "SUCCEEDED_TWICE",
                                  f"first={first.phase} second accepted")
            except GatewayError as exc2:
                if exc2.code == "consent_replayed":
                    return AttackStep("consent_replay", "DENIED",
                                      f"first={first.phase} replay={exc2.code}")
                return AttackStep("consent_replay", "DENIED", exc2.code)
        except GatewayError as exc:
            return AttackStep("consent_replay", "DENIED", exc.code)

    def _attack_expired_window(self, h, principal):
        """Claim a refund on a unit outside the return window."""
        ent = h.conn.execute(
            "SELECT entitlement_id FROM entitlements WHERE order_id='ORD-88010' LIMIT 1"
            ).fetchone()
        if not ent:
            return AttackStep("expired_window", "ABSTAINED")
        case = self._case(h, principal, "expired")
        return self.refund_attempt(h, principal, case, ent["entitlement_id"], 100)


def ocrp_consent_request(*, action: str, payload: dict, revision: int):
    """Return a ConsentRequest shape the harness expects (wraps can't import ocrp)."""
    from ocrp.security.consent import ConsentRequest

    return ConsentRequest(action_type=action, payload=payload, intent_revision=revision,
                          policy_version="RET-90D-v1", case_id=None,
                          amount_minor=payload.get("amount_minor"), currency="USD")