"""Fail-safe aggregation of per-(vehicle, provider) results."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Protocol


class PairResult(Protocol):
    """Shape of a coordinator result needed for totals."""

    provider_id: str
    vehicle_name: str
    open_count: int | None
    open_amount: float | None
    currency: str | None
    error: str | None


@dataclass(frozen=True)
class Total:
    """Aggregated total; None means unavailable (never "nothing open")."""

    is_open: bool | None
    count: int | None
    amount: float | None
    amount_available: bool
    currency: str | None
    failed: list[str]


def _is_ok(r: PairResult) -> bool:
    """Successful only without error and with a real integer count."""
    return (
        r.error is None
        and isinstance(r.open_count, int)
        and not isinstance(r.open_count, bool)
    )


def failed_results(results: Iterable[PairResult]) -> list[PairResult]:
    """Results that count as failed (same definition as in the totals)."""
    return [r for r in results if not _is_ok(r)]


def compute_total(
    results: Iterable[PairResult], label: Callable[[PairResult], str]
) -> Total:
    """Combine results without ever hiding unknown parts."""
    items = list(results)
    ok = [r for r in items if _is_ok(r)]
    failed = [label(r) for r in failed_results(items)]

    any_open = any(r.open_count > 0 for r in ok)
    if any_open:
        is_open: bool | None = True
    elif failed:
        is_open = None
    else:
        is_open = False

    # Currency: first positive amount, else first non-None among successes.
    currency = next(
        (r.currency for r in ok if r.open_amount is not None and r.open_amount > 0),
        None,
    )
    if currency is None:
        currency = next((r.currency for r in ok if r.currency is not None), None)

    if failed:
        return Total(is_open, None, None, False, currency, failed)

    count = sum(r.open_count for r in ok)
    if any(r.open_count > 0 and r.open_amount is None for r in ok):
        return Total(is_open, count, None, True, currency, failed)

    amount = round(sum(r.open_amount or 0 for r in ok), 2)
    return Total(is_open, count, amount, True, currency, failed)
