"""Tests for fail-safe totals."""

from dataclasses import dataclass

from custom_components.parking_payment_monitor.totals import compute_total


@dataclass(frozen=True)
class R:
    provider_id: str
    open_count: int | None = None
    open_amount: float | None = None
    error: str | None = None
    currency: str | None = "EUR"
    vehicle_name: str = "Kombi"


def ok(pid, count, amount=None):
    return R(pid, open_count=count, open_amount=amount)


def lbl(r):
    return r.provider_id


def test_open_wins_over_error():
    t = compute_total([ok("fair_parken", 1, 3.5), R("wemolo", error="x")], lbl)
    assert t.is_open is True and t.count is None and t.amount_available is False
    assert t.failed == ["wemolo"]


def test_no_open_with_error_is_unavailable():
    t = compute_total([ok("fair_parken", 0), R("wemolo", error="x")], lbl)
    assert t.is_open is None and t.count is None and t.amount is None


def test_all_ok_none_open():
    t = compute_total([ok("fair_parken", 0), ok("wemolo", 0)], lbl)
    assert (t.is_open, t.count, t.amount, t.failed) == (False, 0, 0.0, [])


def test_all_ok_sums():
    t = compute_total([ok("a", 1, 3.5), ok("b", 2, 4.25)], lbl)
    assert (t.is_open, t.count, t.amount, t.currency) == (True, 3, 7.75, "EUR")


def test_total_amount_unknown_when_open_amount_missing():
    t = compute_total([ok("a", 1, None), ok("b", 0)], lbl)
    assert t.is_open is True and t.count == 1
    assert t.amount is None and t.amount_available is True


def test_empty_is_closed():
    t = compute_total([], lbl)
    assert (t.is_open, t.count, t.amount) == (False, 0, 0.0)
    assert t.amount_available is True and t.currency is None and t.failed == []


def test_success_with_unknown_count_is_failed():
    t = compute_total([R("a", open_count=None, error=None)], lbl)
    assert t.is_open is None and t.count is None
    assert t.amount_available is False and t.failed == ["a"]


def test_open_with_unknown_amount_and_error_amount_unavailable():
    t = compute_total([ok("a", 1, None), R("b", error="x")], lbl)
    assert t.is_open is True and t.amount_available is False and t.amount is None
