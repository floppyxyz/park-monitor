"""Tests for fail-safe totals."""

from dataclasses import dataclass

from custom_components.parking_payment_monitor.totals import compute_total


@dataclass(frozen=True)
class R:
    provider_id: str
    count: int | None = None
    amount: float | None = None
    error: str | None = None
    currency: str | None = "EUR"
    vehicle_name: str = "Kombi"

    @property
    def open_count(self):
        return None if self.error else (self.count or 0)

    @property
    def open_amount(self):
        return None if self.error else self.amount


def lbl(r):
    return r.provider_id


def test_open_wins_over_error():
    t = compute_total([R("fair_parken", count=1, amount=3.5), R("wemolo", error="x")], lbl)
    assert t.is_open is True and t.count is None and t.amount_available is False
    assert t.failed == ["wemolo"]


def test_no_open_with_error_is_unavailable():
    t = compute_total([R("fair_parken", count=0), R("wemolo", error="x")], lbl)
    assert t.is_open is None and t.count is None and t.amount is None


def test_all_ok_none_open():
    t = compute_total([R("fair_parken", count=0), R("wemolo", count=0)], lbl)
    assert (t.is_open, t.count, t.amount, t.failed) == (False, 0, 0.0, [])


def test_all_ok_sums():
    t = compute_total([R("a", count=1, amount=3.5), R("b", count=2, amount=4.25)], lbl)
    assert (t.is_open, t.count, t.amount, t.currency) == (True, 3, 7.75, "EUR")


def test_total_amount_unknown_when_open_amount_missing():
    t = compute_total([R("a", count=1, amount=None), R("b", count=0)], lbl)
    assert t.is_open is True and t.count == 1
    assert t.amount is None and t.amount_available is True


def test_empty_is_closed():
    t = compute_total([], lbl)
    assert (t.is_open, t.count, t.amount) == (False, 0, 0.0)
    assert t.amount_available is True and t.currency is None and t.failed == []
