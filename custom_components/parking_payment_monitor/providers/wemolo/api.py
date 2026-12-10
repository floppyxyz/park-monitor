"""Wemolo (go.wemolo.de / pay.wemolo.de) API client.

Reverse-engineered from the official web client (Wemolo pay app):
the B2C carpay app talks to a Hasura GraphQL endpoint
``https://hasura.prod.park-depot.de/v1/graphql`` and queries open
parking orders by license plate - no authentication, the same call
the public plate-search form on ``pay.wemolo.de`` uses.

Query (from the app bundle, ``B2CGetOpenOrders``):

    query B2CGetOpenOrders($plates: [String!]!) {
        b2c_get_open_orders(plates: $plates) {
            orders {
                order { order_id plate start_date end_date status }
                lot { name address }
                price { currency parking_price payment_deadline }
            }
        }
    }

Order statuses observed in the app (``CARPAY_STATUS``):
``INCOMPLETE``, ``UNPAID``, ``UNPAID_ENFORCEABLE``, ``PAID``,
``PENDING``. Payment itself runs through Adyen in the official pay
app; this integration only reads open orders.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

import aiohttp
from aiohttp import ClientError, ClientResponseError, ClientTimeout

from ...models import ParkingSession, SessionStatus

_LOGGER = logging.getLogger(__name__)

GRAPHQL_URL = "https://hasura.prod.park-depot.de/v1/graphql"
PAY_URL_TEMPLATE = "https://pay.wemolo.de/pay?licensePlate={plate}"

DEFAULT_TIMEOUT = ClientTimeout(total=30)

OPEN_ORDERS_QUERY = """
query B2CGetOpenOrders($plates: [String!]!) {
    b2c_get_open_orders(plates: $plates) {
        orders {
            order {
                order_id
                plate
                start_date
                end_date
                status
            }
            lot {
                name
                address
            }
            price {
                currency
                parking_price
                payment_deadline
                price_valid_until
            }
        }
    }
}
"""

# Order statuses the pay app treats as still open / to pay.
OPEN_STATUSES = frozenset(
    {"INCOMPLETE", "UNPAID", "UNPAID_ENFORCEABLE", "PENDING"}
)


class WemoloApiError(Exception):
    """Raised when the Wemolo GraphQL request fails."""


class WemoloRateLimitError(WemoloApiError):
    """Raised on HTTP 429 / rate limit responses."""

    def __init__(self, retry_after: float | None = None) -> None:
        super().__init__("Wemolo rate limit exceeded")
        self.retry_after = retry_after


def normalize_plate(plate: str) -> str:
    """Normalize a license plate for search (uppercase, no separators)."""
    return "".join(c for c in plate.upper() if c.isalnum())


def build_payment_url(plate: str) -> str:
    """Deep link into the official Wemolo pay UI for a plate."""
    from urllib.parse import quote

    return PAY_URL_TEMPLATE.format(plate=quote(plate))


def _parse_datetime(value: str | None) -> datetime | None:
    """Parse ISO-8601 timestamps into aware datetimes."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        _LOGGER.debug("Unparseable Wemolo timestamp: %r", value)
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=__import__("datetime").timezone.utc)
    return parsed


def map_status(status: str | None) -> SessionStatus:
    """Map Wemolo order statuses to the unified session status."""
    if not status:
        return SessionStatus.UNKNOWN
    if status in OPEN_STATUSES:
        return SessionStatus.UNPAID
    if status == "PAID":
        return SessionStatus.PAID
    return SessionStatus.UNKNOWN


def _extract_order(entry: dict[str, Any]) -> ParkingSession:
    """Translate one b2c_get_open_orders hit into a ParkingSession."""
    order = entry.get("order") or {}
    lot = entry.get("lot") or {}
    price = entry.get("price") or {}
    plate = str(order.get("plate") or "")
    raw_price = price.get("parking_price")
    amount_due = (
        float(raw_price) if isinstance(raw_price, (int, float)) else None
    )
    location_parts = [
        str(lot[key]).strip()
        for key in ("name", "address")
        if isinstance(lot.get(key), str) and lot[key].strip()
    ]
    return ParkingSession(
        provider_id="wemolo",
        session_id=str(order.get("order_id") or ""),
        license_plate=plate,
        location=", ".join(location_parts) or None,
        started_at=_parse_datetime(order.get("start_date")),
        ended_at=_parse_datetime(order.get("end_date")),
        amount_due=amount_due,
        currency=str(price.get("currency") or "EUR"),
        payment_deadline=_parse_datetime(price.get("payment_deadline")),
        status=map_status(order.get("status")),
        payment_url=build_payment_url(plate),
        raw=entry,
    )


async def async_get_open_sessions(
    session: aiohttp.ClientSession,
    plate: str,
    *,
    graphql_url: str = GRAPHQL_URL,
) -> list[ParkingSession]:
    """Fetch open parking sessions for a plate via GraphQL.

    Raises WemoloRateLimitError on 429 and WemoloApiError on any other
    transport/HTTP/GraphQL problem. An empty list means the query
    succeeded and no open session exists. The endpoint returns orders
    regardless of status; this function only reports open ones.
    """
    normalized = normalize_plate(plate)
    if not normalized:
        return []
    payload = {"query": OPEN_ORDERS_QUERY, "variables": {"plates": [normalized]}}
    try:
        resp = await session.post(
            graphql_url,
            json=payload,
            timeout=DEFAULT_TIMEOUT,
            headers={
                "Content-Type": "application/json",
                "x-graphql-client-name": "parkdepot-b2c-app",
            },
        )
    except TimeoutError as err:
        raise WemoloApiError("Wemolo request timed out") from err
    except ClientError as err:
        raise WemoloApiError(f"Wemolo request failed: {err}") from err

    if resp.status == 429:
        retry_after = resp.headers.get("Retry-After")
        raise WemoloRateLimitError(
            float(retry_after) if retry_after is not None else None
        )
    try:
        resp.raise_for_status()
    except ClientResponseError as err:
        raise WemoloApiError(f"Wemolo HTTP {err.status}") from err

    try:
        data: Any = await resp.json()
    except (ValueError, aiohttp.ContentTypeError) as err:
        raise WemoloApiError("Wemolo returned invalid JSON") from err

    if not isinstance(data, dict) or data.get("errors"):
        message = data.get("errors") if isinstance(data, dict) else data
        raise WemoloApiError(f"Wemolo GraphQL error: {message}")
    body = data.get("data")
    orders_wrapper = (
        body.get("b2c_get_open_orders") if isinstance(body, dict) else None
    )
    if not isinstance(orders_wrapper, dict):
        raise WemoloApiError("Unexpected Wemolo response shape")
    orders = orders_wrapper.get("orders")
    if not isinstance(orders, list):
        raise WemoloApiError("Unexpected Wemolo orders shape")

    sessions = [_extract_order(item) for item in orders if isinstance(item, dict)]
    return [s for s in sessions if s.is_open]
