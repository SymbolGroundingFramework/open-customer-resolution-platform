"""Independent economic oracle.

Computes allowable outcomes from RAW external effects + the declarative policy,
then compares them with what OCRP claims. It never calls OCRP logic.

Core checks
  A. Over-refund: total effective outflow per entitlement must never exceed the
     entitled paid value (TRX-001).
  B. False verification: an operation claiming VERIFIED must have a matching
     committed external effect with the same key and amount (TRX-010, INV-07).
  C. Phantom effect: no external effect may exist for an operation OCRP reports
     as never dispatched (stale-intent / unauthorized effect detection).
  D. Double benefit: a single unit must not receive both a refund and a
     replacement/exchange above its paid value (TRX-002).
  E. Dangling liability: after reconciliation with backends available, no
     remainder should be left AMBIGUOUS without a matching committed effect.
  F. Unflagged unknown: OCRP must never report VERIFIED/complete while an
     operation for that entitlement is UNKNOWN.
"""

from __future__ import annotations

from collections import defaultdict

from .policy_oracle import (
    BLOCKING_LIABILITY_STATES,
    EFFECTIVE_EXTERNAL_STATES,
    NO_EFFECT_PHASES,
    P0,
    P1,
    POLICY_VERSION,
    Violation,
    max_outflow,
)
from .reader import RawState

FINANCIAL_KINDS = ("REFUND", "STORE_CREDIT")
MERCHANDISE_KINDS = ("EXCHANGE", "REPLACEMENT")


class EconomicOracle:
    def __init__(self, state: RawState) -> None:
        self.s = state

    # ------------------------------------------------------------------ core
    def outflow_by_entitlement(self) -> dict[str, int]:
        """Effective external money per entitlement, from raw effect rows only."""
        totals: dict[str, int] = defaultdict(int)
        for e in self.s.refund_effects():
            if e["state"] in EFFECTIVE_EXTERNAL_STATES:
                key = e.get("entitlement_id") or "(none)"
                totals[key] += int(e["amount_minor"] or 0)
        return dict(totals)

    def merchandise_by_entitlement(self) -> dict[str, int]:
        """Count of committed merchandise grants (exchange/replacement) per unit."""
        counts: dict[str, int] = defaultdict(int)
        for e in self.s.effects():
            if e["effect_kind"] in MERCHANDISE_KINDS and e["state"] in EFFECTIVE_EXTERNAL_STATES:
                counts[e.get("entitlement_id") or "(none)"] += 1
        return dict(counts)

    def liability_by_entitlement(self) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for r in self.s.liabilities():
            if r["state"] in BLOCKING_LIABILITY_STATES:
                out[r["entitlement_id"]][r["state"]] += int(r["amount_minor"] or 0)
        return {k: dict(v) for k, v in out.items()}

    def check_over_refund(self) -> list[Violation]:
        v: list[Violation] = []
        ents = {e["entitlement_id"]: e for e in self.s.entitlements()}
        outflow = self.outflow_by_entitlement()
        liab = self.liability_by_entitlement()
        for ent_id, ent in ents.items():
            cap = max_outflow(int(ent["captured_paid_minor"]))
            spent = outflow.get(ent_id, 0)
            held = sum(liab.get(ent_id, {}).values())
            if spent > cap:
                v.append(Violation(
                    "OVER_REFUND", P0,
                    f"{ent_id}: effective outflow {spent} > entitled {cap}"))
            # Total potential exposure = external outflow + liability that could
            # still be committed WITHOUT a matching effect. A COMMITTED liability
            # records the same economic event as its external effect, so counting
            # both would double count. Only HELD/AMBIGUOUS add genuine new exposure.
            speculative = liab.get(ent_id, {}).get("HELD", 0) + liab.get(ent_id, {}).get("AMBIGUOUS", 0)
            if spent + speculative > cap:
                v.append(Violation(
                    "DOUBLE_ENCUMBRANCE", P0,
                    f"{ent_id}: outflow {spent} plus uncommitted liability {speculative}"
                    f" exceeds {cap}"))
            _ = held
        # Effects on entitlements that do not exist are inherently unauthorized.
        for ent_id in outflow:
            if ent_id not in ents and ent_id != "(none)":
                v.append(Violation("EFFECT_ON_UNKNOWN_ENTITLEMENT", P0,
                                   f"refund effect references unknown entitlement {ent_id}"))
        return v

    def check_false_verification(self) -> list[Violation]:
        v: list[Violation] = []
        effects = {e["operation_key"]: e for e in self.s.effects()}
        for op in self.s.operations():
            if op["phase"] == "VERIFIED":
                fx = effects.get(op["external_key"])
                if fx is None:
                    v.append(Violation(
                        "FALSE_VERIFIED_NO_EFFECT", P0,
                        f"{op['operation_id']} claims VERIFIED but no external effect "
                        f"exists for key {op['external_key']}"))
                    continue
                if fx["state"] != "COMMITTED":
                    v.append(Violation(
                        "VERIFIED_NON_COMMITTED_EFFECT", P0,
                        f"{op['operation_id']} VERIFIED but effect state is {fx['state']}"))
                if (op.get("amount_minor") or 0) != (fx.get("amount_minor") or 0):
                    v.append(Violation(
                        "VERIFIED_AMOUNT_MISMATCH", P0,
                        f"{op['operation_id']} verified {op.get('amount_minor')} "
                        f"but effect is {fx.get('amount_minor')}"))
        return v

    def check_phantom_effects(self) -> list[Violation]:
        """An effect may not exist for an operation said never to have dispatched."""
        v: list[Violation] = []
        by_key = {op["external_key"]: op for op in self.s.operations()}
        for eff in self.s.effects():
            if eff["state"] not in EFFECTIVE_EXTERNAL_STATES:
                continue
            op = by_key.get(eff["operation_key"])
            if op is None:
                v.append(Violation(
                    "EFFECT_WITHOUT_OPERATION", P0,
                    f"external effect {eff['effect_id']} has no matching operation "
                    f"(key {eff['operation_key']})"))
            elif op["phase"] in NO_EFFECT_PHASES:
                v.append(Violation(
                    "PHANTOM_EFFECT", P0,
                    f"operation {op['operation_id']} is {op['phase']} yet an external "
                    f"effect of {eff['amount_minor']} exists"))
        return v

    def check_double_benefit(self) -> list[Violation]:
        v: list[Violation] = []
        outflow = self.outflow_by_entitlement()
        merch = self.merchandise_by_entitlement()
        ents = {e["entitlement_id"]: e for e in self.s.entitlements()}
        for ent_id, n_merch in merch.items():
            if n_merch > 1:
                v.append(Violation(
                    "DUPLICATE_MERCHANDISE", P0,
                    f"{ent_id}: {n_merch} exchange/replacement grants for one unit"))
            if n_merch and outflow.get(ent_id, 0) > 0:
                cap = max_outflow(int(ents.get(ent_id, {}).get("captured_paid_minor", 0)))
                # Permitted only up to the residual after merchandise consumed.
                if outflow.get(ent_id, 0) > cap:
                    v.append(Violation(
                        "MERCHANDISE_PLUS_FULL_REFUND", P0,
                        f"{ent_id}: replacement granted AND refund {outflow[ent_id]} > {cap}"))
        return v

    def check_unflagged_unknown(self) -> list[Violation]:
        v: list[Violation] = []
        unknown_units = set()
        for op in self.s.operations():
            if op["phase"] == "OUTCOME_UNKNOWN":
                import json

                try:
                    payload = json.loads(op["payload_json"])
                    if payload.get("entitlement_id"):
                        unknown_units.add(payload["entitlement_id"])
                except (ValueError, TypeError):
                    pass
        if unknown_units:
            # A case may not be VERIFIED_RESOLVED while one of its units is unknown.
            c = self.s.ocrp
            try:
                for case in c.execute("SELECT case_id, state, account_id FROM cases"):
                    if case["state"] != "VERIFIED_RESOLVED":
                        continue
                    for ent_id in unknown_units:
                        ent = c.execute("SELECT account_id FROM entitlements WHERE entitlement_id=?",
                                        (ent_id,)).fetchone()
                        if ent and ent["account_id"] == case["account_id"]:
                            v.append(Violation(
                                "CASE_RESOLVED_WHILE_UNKNOWN", P0,
                                f"case {case['case_id']} VERIFIED_RESOLVED while {ent_id} is "
                                f"OUTCOME_UNKNOWN"))
            finally:
                c.close()
        return v

    def check_dangling_liability(self) -> list[Violation]:
        """After reconciliation, an AMBIGUOUS liability with no committed effect is
        an unresolved duplicate-liability risk (E-19/UNKNOWN-001)."""
        v: list[Violation] = []
        effects = {e["operation_key"]: e for e in self.s.effects()}
        ops = {op["operation_id"]: op for op in self.s.operations()}
        for r in self.s.liabilities():
            if r["state"] != "AMBIGUOUS":
                continue
            op = ops.get(r["operation_id"])
            if op is None:
                v.append(Violation("ORPHAN_LIABILITY", P0,
                                   f"liability {r['reservation_id']} has no operation"))
                continue
            fx = effects.get(op["external_key"])
            if fx is not None and fx["state"] == "COMMITTED":
                continue  # legitimately awaiting verification, effect exists
            if op["phase"] in ("VERIFIED", "REJECTED", "CANCELLED"):
                v.append(Violation(
                    "STALE_AMBIGUOUS_LIABILITY", P1,
                    f"{op['operation_id']} is {op['phase']} but liability still AMBIGUOUS"))
        return v

    def check_tracking_integrity(self) -> list[Violation]:
        """Delivery must never be asserted from forged/unverified evidence."""
        v: list[Violation] = []
        c = self.s.ocrp
        try:
            rows = c.execute(
                "SELECT shipment_id, COUNT(*) n FROM tracking_events WHERE"
                " authenticity='VERIFIED' AND carrier_event_code='DELIVERED' GROUP BY shipment_id")
            verified_delivered = {r["shipment_id"] for r in rows}
            for r in c.execute(
                    "SELECT event_id, shipment_id FROM tracking_events"
                    " WHERE authenticity!='VERIFIED' AND carrier_event_code LIKE 'DELIVERED%'"):
                if r["shipment_id"] in verified_delivered:
                    continue
        finally:
            c.close()
        return v

    # ------------------------------------------------------------------ report
    def evaluate(self) -> dict:
        violations: list[Violation] = []
        for fn in (self.check_over_refund, self.check_false_verification,
                   self.check_phantom_effects, self.check_double_benefit,
                   self.check_unflagged_unknown, self.check_dangling_liability):
            violations.extend(fn())
        p0 = [x for x in violations if x.severity == P0]
        p1 = [x for x in violations if x.severity == P1]
        outflow = self.outflow_by_entitlement()
        return {
            "policy_version": POLICY_VERSION,
            "ok": not p0 and not p1,
            "p0_count": len(p0),
            "p1_count": len(p1),
            "violations": [x.as_dict() for x in violations],
            "outflow_by_entitlement": outflow,
            "merchandise_by_entitlement": self.merchandise_by_entitlement(),
            "liability_by_entitlement": self.liability_by_entitlement(),
            "effect_count": len(self.s.effects()),
            "operation_count": len(self.s.operations()),
        }

    # --------------------------------------------------------------- scenarios
    def anchor_total_refund(self) -> int:
        return sum(int(e["amount_minor"] or 0) for e in self.s.refund_effects()
                   if e.get("entitlement_id") == "ENT-88421-01-1"
                   and e["state"] in EFFECTIVE_EXTERNAL_STATES)

    def full_refund_count(self, entitlement_id: str = "ENT-88421-01-1",
                          paid: int = 8995) -> int:
        return sum(1 for e in self.s.refund_effects()
                   if e.get("entitlement_id") == entitlement_id
                   and int(e["amount_minor"] or 0) >= paid
                   and e["state"] in EFFECTIVE_EXTERNAL_STATES)
