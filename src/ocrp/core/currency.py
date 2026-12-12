"""Deterministic currency arithmetic in integer minor units.

No floats anywhere in the money path (contracts/retail.md Sec.2). Allocation uses
largest-remainder so that per-unit shares sum exactly to the line total; this is
what makes capture arithmetic auditable and E-10 (partial return) exact.
"""

from __future__ import annotations

from dataclasses import dataclass


class MoneyError(ValueError):
    pass


def require_int(value: int, field: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise MoneyError(f"{field} must be an integer minor-unit amount, got {type(value).__name__}")
    return value


def split_minor(total: int, weights: list[int]) -> list[int]:
    """Split `total` across `weights` by largest remainder, summing exactly."""
    require_int(total, "total")
    if not weights:
        if total != 0:
            raise MoneyError("cannot allocate non-zero total across zero weights")
        return []
    if any(w < 0 for w in weights):
        raise MoneyError("negative weight")
    denom = sum(weights)
    if denom == 0:
        if total != 0:
            raise MoneyError("cannot allocate non-zero total across zero total weight")
        return [0] * len(weights)
    base = [total * w // denom for w in weights]
    remainder = total - sum(base)
    order = sorted(range(len(weights)), key=lambda i: (-((total * weights[i]) % denom), i))
    for i in range(remainder):
        base[order[i % len(order)]] += 1
    return base


def format_money(minor: int, currency: str = "USD") -> str:
    sign = "-" if minor < 0 else ""
    return f"{sign}{currency} {abs(minor) // 100}.{abs(minor) % 100:02d}"


@dataclass(frozen=True)
class TenderedAmounts:
    """A synthetic tender line: card plus optional gift-card portion."""

    card_minor: int
    gift_minor: int

    @property
    def total_minor(self) -> int:
        return self.card_minor + self.gift_minor


def tax_for(taxable_minor: int, rate_bps: int) -> int:
    """Basis-points tax with round-half-up, deterministic."""
    require_int(taxable_minor, "taxable_minor")
    return (taxable_minor * rate_bps + 5000) // 10000
