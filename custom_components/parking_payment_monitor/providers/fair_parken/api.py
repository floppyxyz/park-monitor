"""FAIR PARKEN (pay.fairparken.com) API client.

Reverse-engineered from the official web client (FreeFlowWebClient):
the SPA calls ``POST /api/AnprResults/AnprResultSearch`` with a JSON
body ``{"plate": ..., "voucherCode": ""}``. The endpoint is public, no
authentication, no session/token handling. An empty result means the
plate has no open (unpaid) parking process.

Endpoints observed in the SPA bundles (main-S4O4K6SR.js / chunk-*.js):
- POST api/AnprResults/AnprResultSearch  -> open sessions for a plate
- GET  api/AnprResults/GetTariffs/{quotaId}
- POST api/Orders/{areaGkz}             -> price calculation (checkout)
- POST api/Payment/...                  -> Adyen checkout (payment)

Only AnprResultSearch is used for monitoring; payment stays in the
official web UI. The payment URL deep-links into the SPA's start route
``plate/:plate`` which pre-fills the search form.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import aiohttp
from aiohttp import ClientError, ClientResponseError, ClientTimeout

from ...models import ParkingSession, SessionStatus

_LOGGER = logging.getLogger(__name__)

BASE_URL = "https://pay.fairparken.com"
SEARCH_ENDPOINT = "/api/AnprResults/AnprResultSearch"
PLATE_URL_TEMPLATE = BASE_URL + "/#/plate/{plate}"

DEFAULT_TIMEOUT = ClientTimeout(total=30)


class FairParkenApiError(Exception):
    """Raised when the FAIR PARKEN API request fails."""


class FairParkenRateLimitError(FairParkenApiError):
    """Raised on HTTP 429 / rate limit responses."""

    def __init__(self, retry_after: float | None = None) -> None:
        super().__init__("FAIR PARKEN rate limit exceeded")
        self.retry_after = retry_after


def _parse_utc(value: str | int | float | None) -> datetime | None:
    """Parse FAIR PARKEN UTC timestamps into aware datetimes."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, str):
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        else:
            parsed = datetime.fromtimestamp(float(value), tz=UTC)
    except (TypeError, ValueError):
        _LOGGER.debug("Unparseable timestamp value: %r", value)
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def normalize_plate(plate: str) -> str:
    """Normalize a license plate for search (uppercase, no separators)."""
    return "".join(c for c in plate.upper() if c.isalnum())


def build_payment_url(plate: str) -> str:
    """Deep link into the official payment UI for a plate."""
    return PLATE_URL_TEMPLATE.format(plate=quote(plate))


def _extract(result: dict[str, Any], plate: str) -> ParkingSession:
    """Translate one AnprResultSearch hit into a ParkingSession.

    anprResult fields observed live (2026-10-29): orderType, price,
    originalPrice, voucherValue, hasVoucher, paidUntil, tariffId,
    areaGkz, receiptData, quotaID, quotaAddress, quotaAddition,
    plate, realUTC_IN, realUTC_OUT, duration, voucherCode,
    voucherValid, isResult, subParkings, readingId, resultId.

    `price` is the currently open amount, `paidUntil` the paid-until
    timestamp, `quotaAddress` the human-readable parking location.
    """
    anpr = result.get("anprResult") or {}
    quota_id = anpr.get("quotaID")
    session_id = (
        str(quota_id) if quota_id not in (None, "") else str(result.get("id", plate))
    )
    raw_plate = str(anpr.get("plate") or plate)
    price = anpr.get("price")
    amount_due = float(price) if isinstance(price, (int, float)) else None
    if isinstance(anpr.get("quotaAddress"), str) and anpr["quotaAddress"].strip():
        location: str | None = anpr["quotaAddress"].strip()
        if isinstance(anpr.get("quotaAddition"), str) and anpr[
            "quotaAddition"
        ].strip():
            location += f" ({anpr['quotaAddition'].strip()})"
    else:
        location = (
            str(anpr["areaGkz"]) if anpr.get("areaGkz") is not None else None
        )
    return ParkingSession(
        provider_id="fair_parken",
        session_id=session_id,
        license_plate=raw_plate,
        location=location,
        started_at=_parse_utc(anpr.get("realUTC_IN")),
        ended_at=_parse_utc(anpr.get("realUTC_OUT")),
        amount_due=amount_due,
        currency="EUR",
        payment_deadline=_parse_utc(anpr.get("paidUntil")),
        status=SessionStatus.UNPAID,
        payment_url=build_payment_url(raw_plate),
        raw=result,
    )


async def async_search_open_sessions(
    session: aiohttp.ClientSession,
    plate: str,
    *,
    base_url: str = BASE_URL,
) -> list[ParkingSession]:
    """Search open parking sessions for a plate.

    Raises FairParkenRateLimitError on 429 and FairParkenApiError on
    any other transport/HTTP problem. An empty list means the query
    succeeded and no open session exists.
    """
    normalized = normalize_plate(plate)
    if not normalized:
        return []
    payload = {"plate": normalized, "voucherCode": ""}
    try:
        resp = await session.post(
            base_url + SEARCH_ENDPOINT,
            json=payload,
            timeout=DEFAULT_TIMEOUT,
            headers={"Accept": "application/json"},
        )
    except TimeoutError as err:
        raise FairParkenApiError("FAIR PARKEN request timed out") from err
    except ClientError as err:
        raise FairParkenApiError(f"FAIR PARKEN request failed: {err}") from err

    if resp.status == 429:
        retry_after = resp.headers.get("Retry-After")
        raise FairParkenRateLimitError(
            float(retry_after) if retry_after is not None else None
        )
    try:
        resp.raise_for_status()
    except ClientResponseError as err:
        raise FairParkenApiError(
            f"FAIR PARKEN HTTP {err.status} for plate search"
        ) from err

    try:
        data: Any = await resp.json()
    except (ValueError, aiohttp.ContentTypeError) as err:
        raise FairParkenApiError("FAIR PARKEN returned invalid JSON") from err

    if not isinstance(data, list):
        raise FairParkenApiError(
            f"Unexpected FAIR PARKEN response shape: {type(data).__name__}"
        )

    return [_extract(item, normalized) for item in data if isinstance(item, dict)]
