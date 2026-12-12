"""Money arithmetic unit tests: integer minor units, exact allocation."""

from __future__ import annotations

import pytest

from ocrp.core import currency


def test_split_sums_exactly_for_many_totals():
    for total in range(0, 500):
        for n in (1, 2, 3, 4, 5, 7):
            parts = currency.split_minor(total, [1] * n)
            assert sum(parts) == total, (total, n, parts)
            assert all(isinstance(p, int) for p in parts)


def test_split_is_deterministic():
    a = currency.split_minor(8995, [1, 1, 1])
    b = currency.split_minor(8995, [1, 1, 1])
    assert a == b
    assert sum(a) == 8995


def test_split_respects_weights():
    parts = currency.split_minor(1000, [3, 1])
    assert sum(parts) == 1000
    assert parts[0] > parts[1]


def test_split_rejects_zero_weight_with_money():
    with pytest.raises(currency.MoneyError):
        currency.split_minor(10, [0, 0])


def test_float_money_is_rejected():
    with pytest.raises(currency.MoneyError):
        currency.require_int(89.95, "amount")  # type: ignore[arg-type]


def test_bool_is_not_money():
    with pytest.raises(currency.MoneyError):
        currency.require_int(True, "amount")  # type: ignore[arg-type]


def test_tax_round_half_up_is_stable():
    assert currency.tax_for(8329, 800) == 666
    assert currency.tax_for(0, 800) == 0
    # 10411 gross, 20% discount => 8329 net, 666 tax => 8995 captured (anchor)
    gross, pct = 10411, 20
    disc = gross * pct // 100
    net = gross - disc
    assert net + currency.tax_for(net, 800) == 8995


def test_format_money():
    assert currency.format_money(8995) == "USD 89.95"
    assert currency.format_money(5) == "USD 0.05"
    assert currency.format_money(-123) == "-USD 1.23"
