"""Tests for the FAIR PARKEN API client and normalization."""

from __future__ import annotations

from datetime import datetime, timedelta, UTC

import pytest

from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.parking_payment_monitor.models import SessionStatus
from custom_components.parking_payment_monitor.providers.fair_parken import api

SEARCH_URL = "https://pay.fairparken.com/api/AnprResults/AnprResultSearch"


async def test_search_empty_result(hass) -> None:
    """Empty list = successful query without open sessions."""
    aioclient = AiohttpClientMocker()
    aioclient.post(SEARCH_URL, json=[])
    session = aioclient.create_session(hass.loop)
    sessions = await api.async_search_open_sessions(session, "HH-AB-123")
    assert sessions == []
    await session.close()

async def test_search_normalizes_payload(hass) -> None:
    """A hit is translated into the unified ParkingSession model."""
    aioclient = AiohttpClientMocker()
    entry = datetime(2026, 10, 29, 16, 41, tzinfo=UTC)
    exit_ = entry + timedelta(hours=2)
    aioclient.post(
        SEARCH_URL,
        json=[
            {
                "anprResult": {
                    "orderType": "AnprResult",
                    "price": 3.5,
                    "originalPrice": 3.5,
                    "voucherValue": 0,
                    "hasVoucher": False,
                    "paidUntil": None,
                    "tariffId": 12,
                    "areaGkz": 1000,
                    "receiptData": None,
                    "quotaID": 4711,
                    "quotaAddress": "Musterweg 5 12345 Musterstadt",
                    "quotaAddition": "P1",
                    "plate": "HH-AB123",
                    "realUTC_IN": entry.isoformat(),
                    "realUTC_OUT": exit_.isoformat(),
                    "duration": None,
                    "voucherCode": "",
                    "voucherValid": False,
                    "isResult": True,
                    "subParkings": [],
                    "readingId": "00000000-0000-0000-0000-000000000001",
                    "resultId": "00000000-0000-0000-0000-000000000002",
                },
                "articles": [],
            }
        ],
    )
    session = aioclient.create_session(hass.loop)
    sessions = await api.async_search_open_sessions(session, "HH-AB 123")
    await session.close()

    assert len(sessions) == 1
    result = sessions[0]
    assert result.provider_id == "fair_parken"
    assert result.session_id == "4711"
    assert result.license_plate == "HH-AB123"
    assert result.location == "Musterweg 5 12345 Musterstadt (P1)"
    assert result.started_at == entry
    assert result.ended_at == exit_
    assert result.duration_seconds == 7200.0
    assert result.amount_due == 3.5
    assert result.currency == "EUR"
    assert result.payment_deadline is None
    assert result.status is SessionStatus.UNPAID
    assert result.is_open is True
    assert result.payment_url == "https://pay.fairparken.com/#/plate/HH-AB123"


async def test_search_normalizes_paid_until(hass) -> None:
    """paidUntil becomes the payment deadline when present."""
    aioclient = AiohttpClientMocker()
    entry = datetime(2026, 10, 29, 16, 41, tzinfo=UTC)
    exit_ = entry + timedelta(minutes=16)
    paid_until = exit_ + timedelta(hours=48)
    aioclient.post(
        SEARCH_URL,
        json=[
            {
                "anprResult": {
                    "price": 0,
                    "paidUntil": paid_until.isoformat().replace("+00:00", "Z"),
                    "quotaID": 4711,
                    "quotaAddress": "Musterweg 5 12345 Musterstadt",
                    "plate": "K-ZZ999E",
                    "realUTC_IN": entry.isoformat(),
                    "realUTC_OUT": exit_.isoformat(),
                },
                "articles": [],
            }
        ],
    )
    session = aioclient.create_session(hass.loop)
    sessions = await api.async_search_open_sessions(session, "K-ZZ999E")
    await session.close()
    assert len(sessions) == 1
    result = sessions[0]
    assert result.payment_deadline == paid_until
    assert result.amount_due == 0.0


async def test_search_plate_normalization(hass) -> None:
    """Plates are sent uppercased without separators."""
    aioclient = AiohttpClientMocker()
    aioclient.post(SEARCH_URL, json=[])
    session = aioclient.create_session(hass.loop)
    await api.async_search_open_sessions(session, "h-ab 12x")
    await session.close()
    assert aioclient.mock_calls[-1][2] == {"plate": "HAB12X", "voucherCode": ""}


async def test_search_http_error(hass) -> None:
    """HTTP errors raise FairParkenApiError (never an empty list)."""
    aioclient = AiohttpClientMocker()
    aioclient.post(SEARCH_URL, status=500)
    session = aioclient.create_session(hass.loop)
    with pytest.raises(api.FairParkenApiError):
        await api.async_search_open_sessions(session, "HHAB123")
    await session.close()


async def test_search_rate_limit(hass) -> None:
    """HTTP 429 raises the dedicated rate limit error."""
    aioclient = AiohttpClientMocker()
    aioclient.post(SEARCH_URL, status=429, headers={"Retry-After": "120"})
    session = aioclient.create_session(hass.loop)
    with pytest.raises(api.FairParkenRateLimitError) as excinfo:
        await api.async_search_open_sessions(session, "HHAB123")
    await session.close()
    assert excinfo.value.retry_after == 120.0


async def test_search_invalid_json(hass) -> None:
    """Malformed responses raise, they don't look like 'no sessions'."""
    aioclient = AiohttpClientMocker()
    aioclient.post(SEARCH_URL, text="<html>gateway error</html>")
    session = aioclient.create_session(hass.loop)
    with pytest.raises(api.FairParkenApiError):
        await api.async_search_open_sessions(session, "HHAB123")
    await session.close()


async def test_search_unexpected_shape(hass) -> None:
    """Non-list responses raise instead of pretending success."""
    aioclient = AiohttpClientMocker()
    aioclient.post(SEARCH_URL, json={"error": "nope"})
    session = aioclient.create_session(hass.loop)
    with pytest.raises(api.FairParkenApiError):
        await api.async_search_open_sessions(session, "HHAB123")
    await session.close()


def test_parse_utc_variants() -> None:
    assert api._parse_utc(None) is None
    assert api._parse_utc("") is None
    assert api._parse_utc("no-date") is None
    assert api._parse_utc(1769504400.0) == datetime.fromtimestamp(
        1769504400.0, tz=UTC
    )
    naive = api._parse_utc("2026-10-29T10:00:00")
    assert naive is not None and naive.tzinfo is UTC


def test_normalize_plate() -> None:
    assert api.normalize_plate(" hh-ab 123 ") == "HHAB123"
    assert api.normalize_plate("") == ""
