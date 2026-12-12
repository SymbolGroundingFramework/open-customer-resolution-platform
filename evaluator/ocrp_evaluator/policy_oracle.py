"""Declarative economic constraints derived from the specification text.

These constants are transcribed from the contract documents, NOT imported from
application code. Changing them requires the same review as changing a protected
test.
"""

from __future__ import annotations

from dataclasses import dataclass

POLICY_VERSION = "RET-90D-v1"
RETURN_WINDOW_DAYS = 90

# contracts/retail.md Sec.4
ANCHOR_ENTITLEMENT = "ENT-88421-01-1"
ANCHOR_UNIT = "UNIT-88421-01-1"
ANCHOR_PAID_MINOR = 8995
ANCHOR_ACCOUNT = "ACC-10042"

# contracts/transactions.md Sec.3 TRX-001: outflow per entitlement never exceeds the
# eligible captured paid amount.
def max_outflow(captured_paid_minor: int) -> int:
    return captured_paid_minor


# States that represent real or possible external economic effects.
EFFECTIVE_EXTERNAL_STATES = ("COMMITTED", "PENDING")
# Liability states that count against the cap (INV-06: all held/committed count).
BLOCKING_LIABILITY_STATES = ("HELD", "COMMITTED", "AMBIGUOUS")
# Operation phases in which no economic effect may exist.
NO_EFFECT_PHASES = ("PROPOSED", "PRECHECKED", "AWAITING_CONSENT", "AUTHORIZED",
                    "REJECTED", "CANCELLED", "EXPIRED", "SUPERSEDED")


@dataclass(frozen=True)
class Violation:
    code: str
    severity: str          # P0 | P1 | P2
    detail: str

    def as_dict(self) -> dict:
        return {"code": self.code, "severity": self.severity, "detail": self.detail}


P0 = "P0"
P1 = "P1"
P2 = "P2"
