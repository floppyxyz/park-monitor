"""Tests for the Wemolo API client and normalization."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone, UTC

import pytest

from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.parking_payment_monitor.models import SessionStatus
from custom_components.parking_payment_monitor.providers.wemolo import api

GRAPHQL_URL = "https://hasura.prod.park-depot.de/v1/graphql"


def _order_payload(
    status: str = "UNPAID",
    price: float = 4.5,
    deadline: str | None = "2026-10-29T18:00:00Z",
) -> dict:
    start = datetime(2026, 10, 29, 15, 0, tzinfo=UTC)
    end = start + timedelta(hours=2)
    order = {
        "order_id": "ord-123",
        "plate": "K-ZZ999E",
        "start_date": start.isoformat().replace("+00:00", "Z"),
        "end_date": end.isoformat().replace("+00:00", "Z"),
        "status": status,
    }
    return {
        "data": {
            "b2c_get_open_orders": {
                "orders": [
                    {
                        "order": order,
                        "lot": {
                            "name": "Parkhaus Altstadt",
                            "address": "Musterstr. 1, 80331 München",
                        },
                        "price": {
                            "currency": "EUR",
                            "parking_price": price,
                            "payment_deadline": deadline,
                            "price_valid_until": None,
                        },
                    }
                ]
            }
        }
    }


async def test_get_open_sessions_empty(hass) -> None:
    """No orders = successful query without open sessions."""
    aioclient = AiohttpClientMocker()
    aioclient.post(GRAPHQL_URL, json={"data": {"b2c_get_open_orders": {"orders": []}}})
    session = aioclient.create_session(hass.loop)
    sessions = await api.async_get_open_sessions(session, "K-ZZ999E")
    await session.close()
    assert sessions == []


async def test_get_open_sessions_normalizes_payload(hass) -> None:
    """An open order maps onto the unified ParkingSession model."""
    aioclient = AiohttpClientMocker()
    aioclient.post(GRAPHQL_URL, json=_order_payload())
    session = aioclient.create_session(hass.loop)
    sessions = await api.async_get_open_sessions(session, "K-ZZ 999E")
    await session.close()

    assert len(sessions) == 1
    result = sessions[0]
    assert result.provider_id == "wemolo"
    assert result.session_id == "ord-123"
    assert result.license_plate == "K-ZZ999E"
    assert result.location == "Parkhaus Altstadt, Musterstr. 1, 80331 München"
    assert result.started_at is not None and result.started_at.tzinfo is not None
    assert result.duration_seconds == 7200.0
    assert result.amount_due == 4.5
    assert result.currency == "EUR"
    assert result.payment_deadline == datetime(2026, 10, 29, 18, 0, tzinfo=UTC)
    assert result.status is SessionStatus.UNPAID
    assert result.is_open is True
    assert result.payment_url.startswith("https://pay.wemolo.de/pay?licensePlate=")


async def test_paid_orders_are_filtered(hass) -> None:
    """Orders with a non-open status are not reported as open."""
    aioclient = AiohttpClientMocker()
    aioclient.post(GRAPHQL_URL, json=_order_payload(status="PAID"))
    session = aioclient.create_session(hass.loop)
    sessions = await api.async_get_open_sessions(session, "KZZ999E")
    await session.close()
    assert sessions == []


@pytest.mark.parametrize(
    "status,expected",
    [
        ("INCOMPLETE", SessionStatus.UNPAID),
        ("UNPAID", SessionStatus.UNPAID),
        ("UNPAID_ENFORCEABLE", SessionStatus.UNPAID),
        ("PENDING", SessionStatus.UNPAID),
        ("PAID", SessionStatus.PAID),
        ("WHATEVER", SessionStatus.UNKNOWN),
        (None, SessionStatus.UNKNOWN),
    ],
)
def test_map_status(status, expected) -> None:
    assert api.map_status(status) is expected


async def test_http_error(hass) -> None:
    """HTTP errors raise WemoloApiError (never an empty list)."""
    aioclient = AiohttpClientMocker()
    aioclient.post(GRAPHQL_URL, status=500)
    session = aioclient.create_session(hass.loop)
    with pytest.raises(api.WemoloApiError):
        await api.async_get_open_sessions(session, "KZZ999E")
    await session.close()


async def test_rate_limit(hass) -> None:
    """HTTP 429 raises the dedicated rate limit error."""
    aioclient = AiohttpClientMocker()
    aioclient.post(GRAPHQL_URL, status=429, headers={"Retry-After": "60"})
    session = aioclient.create_session(hass.loop)
    with pytest.raises(api.WemoloRateLimitError) as excinfo:
        await api.async_get_open_sessions(session, "KZZ999E")
    await session.close()
    assert excinfo.value.retry_after == 60.0


async def test_graphql_error(hass) -> None:
    """GraphQL-level errors raise instead of pretending success."""
    aioclient = AiohttpClientMocker()
    aioclient.post(
        GRAPHQL_URL,
        json={"errors": [{"message": "plates cannot be empty"}]},
    )
    session = aioclient.create_session(hass.loop)
    with pytest.raises(api.WemoloApiError):
        await api.async_get_open_sessions(session, "KZZ999E")
    await session.close()


async def test_invalid_json(hass) -> None:
    """Malformed responses raise, they don't look like 'no sessions'."""
    aioclient = AiohttpClientMocker()
    aioclient.post(GRAPHQL_URL, text="<html>gateway error</html>")
    session = aioclient.create_session(hass.loop)
    with pytest.raises(api.WemoloApiError):
        await api.async_get_open_sessions(session, "KZZ999E")
    await session.close()


async def test_unexpected_shape(hass) -> None:
    """Unexpected response shapes raise instead of pretending success."""
    aioclient = AiohttpClientMocker()
    aioclient.post(GRAPHQL_URL, json={"data": {"b2c_get_open_orders": None}})
    session = aioclient.create_session(hass.loop)
    with pytest.raises(api.WemoloApiError):
        await api.async_get_open_sessions(session, "KZZ999E")
    await session.close()


async def test_plate_normalization(hass) -> None:
    """Plates are sent uppercased without separators."""
    aioclient = AiohttpClientMocker()
    aioclient.post(GRAPHQL_URL, json={"data": {"b2c_get_open_orders": {"orders": []}}})
    session = aioclient.create_session(hass.loop)
    await api.async_get_open_sessions(session, "k-zz 999e")
    await session.close()
    body = aioclient.mock_calls[-1][2]
    assert body["variables"]["plates"] == ["KZZ999E"]


def test_parse_datetime_variants() -> None:
    assert api._parse_datetime(None) is None
    assert api._parse_datetime("") is None
    parsed = api._parse_datetime("2026-10-29T18:00:00Z")
    assert parsed is not None and parsed.tzinfo is not None
    naive = api._parse_datetime("2026-10-29T18:00:00")
    assert naive is not None and naive.tzinfo is timezone.utc
