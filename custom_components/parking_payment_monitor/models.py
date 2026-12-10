"""Unified data model for parking sessions across providers."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any


class SessionStatus(StrEnum):
    """Status of a parking session, extensible by providers.

    The integration core only relies on the four base values. Providers
    that need additional statuses may subclass / add members; anything
    not in `OPEN_STATUSES` is treated as "not open" by the core.
    """

    UNPAID = "unpaid"
    PAID = "paid"
    PENDING = "pending"
    UNKNOWN = "unknown"


OPEN_STATUSES = frozenset({SessionStatus.UNPAID, SessionStatus.PENDING})


def is_open_status(status: SessionStatus) -> bool:
    """Return True if the session requires payment attention."""
    return status in OPEN_STATUSES


@dataclass(frozen=True, kw_only=True)
class ParkingSession:
    """A single parking session, normalized across providers.

    All fields except `provider_id`, `session_id` and `license_plate` are
    optional; providers only fill what their API actually provides.
    """

    provider_id: str
    session_id: str
    license_plate: str
    location: str | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    amount_due: float | None = None
    currency: str = "EUR"
    payment_deadline: datetime | None = None
    status: SessionStatus = SessionStatus.UNKNOWN
    payment_url: str | None = None
    raw: dict[str, Any] = field(default_factory=dict, compare=False)

    @property
    def is_open(self) -> bool:
        """Session is open (unpaid or pending payment)."""
        return is_open_status(self.status)

    @property
    def duration_seconds(self) -> float | None:
        """Duration between entry and exit, if both are known."""
        if self.started_at is None or self.ended_at is None:
            return None
        return (self.ended_at - self.started_at).total_seconds()


@dataclass(frozen=True, kw_only=True)
class ProviderCapabilities:
    """Feature set of a provider.

    All capabilities are optional; the core must work with a provider
    that supports nothing beyond plate-based session lookup.
    """


    supports_payment_deadline: bool = False
    supports_location: bool = False
    supports_payment_url: bool = False
    supports_multiple_sessions: bool = False
    supports_amounts: bool = False
    supports_durations: bool = False


@dataclass
class ProviderConfigField:
    """Declarative description of a provider-specific config option.

    Providers declare the settings they need; the config flow renders
    them dynamically, so the core never hard-codes provider settings.
    """

    key: str
    label: str
    description: str | None = None
    is_required: bool = False
    default: str = ""
    password: bool = False


@dataclass(frozen=True)
class VehicleConfig:
    """A configured vehicle, backed by a config subentry."""

    subentry_id: str
    name: str
    plate: str


def plate_key(plate: str) -> str:
    """Normalize a license plate so different spellings compare equal."""
    return plate.upper().strip().replace(" ", "").replace("-", "")
