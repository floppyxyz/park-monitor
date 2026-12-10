"""Mock provider.

Reference implementation proving the architecture is provider-agnostic:
it demonstrates custom config fields (API key), a fully configurable session response. It performs no network I/O
and is used by the test suite and as a template for new providers.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from ...models import (
    ParkingSession,
    ProviderCapabilities,
    ProviderConfigField,
    SessionStatus,
)
from ..base import ParkingProvider


class MockProvider(ParkingProvider):
    """In-memory provider for tests and as integration template."""

    # Class-level store so tests can inject results before the
    # registry creates the instance.
    sessions: dict[str, list[ParkingSession]] = {}
    errors: dict[str, Exception] = {}

    @property
    def provider_id(self) -> str:
        return "mock"

    @property
    def display_name(self) -> str:
        return "Mock Parken"

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_payment_deadline=True,
            supports_location=True,
            supports_payment_url=True,
            supports_multiple_sessions=True,
            supports_amounts=True,
            supports_durations=True,
        )

    def config_fields(self) -> list[ProviderConfigField]:
        return [
            ProviderConfigField(
                key="api_key",
                label="API key",
                description="Example of a provider-specific setting.",
                default="test-key",
            )
        ]

    async def validate_configuration(self) -> bool:
        return self.config.get("api_key", "") != "invalid"

    async def get_open_sessions(self, license_plate: str) -> list[ParkingSession]:
        plate = license_plate.upper()
        if (err := MockProvider.errors.get(plate)) is not None:
            raise err
        return MockProvider.sessions.get(plate, [])

    @classmethod
    def set_sessions(cls, plate: str, sessions: list[ParkingSession]) -> None:
        cls.sessions[plate.upper()] = sessions

    @classmethod
    def set_error(cls, plate: str, err: Exception | None) -> None:
        """Make get_open_sessions raise `err` for a plate (None clears)."""
        if err is None:
            cls.errors.pop(plate.upper(), None)
        else:
            cls.errors[plate.upper()] = err

    @classmethod
    def reset(cls) -> None:
        cls.sessions = {}
        cls.errors = {}

    @classmethod
    def make_session(
        cls,
        plate: str,
        session_id: str = "mock-1",
        *,
        amount_due: float | None = 12.5,
        hours_until_deadline: float | None = 10,
        location: str = "Mock Parkhaus",
        started_hours_ago: float = 3,
        status: SessionStatus = SessionStatus.UNPAID,
    ) -> ParkingSession:
        """Convenience factory for tests."""
        now = datetime.now(tz=UTC)
        return ParkingSession(
            provider_id="mock",
            session_id=session_id,
            license_plate=plate,
            location=location,
            started_at=now - timedelta(hours=started_hours_ago),
            ended_at=now - timedelta(hours=started_hours_ago - 1),
            amount_due=amount_due,
            currency="EUR",
            payment_deadline=(
                now + timedelta(hours=hours_until_deadline)
                if hours_until_deadline is not None
                else None
            ),
            status=status,
            payment_url=f"https://mock.example/pay/{session_id}",
        )


async def async_create_provider(config: dict[str, Any]) -> MockProvider:
    """Factory used by the ProviderRegistry."""
    return MockProvider(config)
