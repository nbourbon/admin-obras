from datetime import date

import pytest

from app.services.transfer_quote import Buyer, quote_transfer


def test_selective_discount_and_exact_totals():
    due = (date(2027, 3, 31),)
    buyers = [Buyer("new", 1000, False, fixed_capital=3637600)] + [
        Buyer(str(i), points, True, due)
        for i, points in enumerate([300, 300, 200, 200, 200])
    ]
    rows = quote_transfer(2200, 8002800, 7200000, buyers)
    assert rows == quote_transfer(2200, 8002800, 7200000, buyers[::-1])
    assert rows["new"].discount == 0
    assert rows["new"].installments == ((None, 3637600),)
    assert rows["0"].discount == 200700
    assert rows["2"].discount == 133800
    assert sum(r.capital for r in rows.values()) == 8002800
    assert sum(r.price for r in rows.values()) == 7200000


def test_installments_preserve_cents():
    dates = tuple(date(2027, m, 1) for m in (1, 2, 3))
    row = quote_transfer(100, 100, 100, [Buyer("a", 100, False, dates)])["a"]
    assert row.installments == tuple(zip(dates, [34, 33, 33]))


@pytest.mark.parametrize("buyers", [
    [Buyer("a", 100, False)],
    [Buyer("a", 99, True)],
    [Buyer("a", 50, True), Buyer("a", 50, True)],
    [Buyer("a", 100, True, ())],
    [Buyer("a", 100, True, (date(2027, 1, 1), None))],
    [Buyer("a", 1, True), Buyer("b", 99, False)],
])
def test_invalid_distribution(buyers):
    with pytest.raises(ValueError):
        quote_transfer(100, 100, 90, buyers)
