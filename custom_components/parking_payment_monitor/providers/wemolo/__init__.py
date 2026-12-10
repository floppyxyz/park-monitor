"""Wemolo provider package."""

from __future__ import annotations

from typing import Any

from ...models import (
    ParkingSession,
    ProviderCapabilities,
)
from ..base import ParkingProvider
from . import api


class WemoloProvider(ParkingProvider):
    """Provider for Wemolo (wemolo GmbH, pay.wemolo.de)."""

    @property
    def provider_id(self) -> str:
        return "wemolo"

    @property
    def display_name(self) -> str:
        return "Wemolo"

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_payment_url=True,
            supports_multiple_sessions=True,
            supports_location=True,
            supports_durations=True,
            supports_amounts=True,
            supports_payment_deadline=True,
        )

    async def validate_configuration(self) -> bool:
        """Wemolo needs no configuration; nothing to validate."""
        return True

    async def get_open_sessions(self, license_plate: str) -> list[ParkingSession]:
        if self._session is None:
            self._session = __import__("aiohttp").ClientSession()
        try:
            return await api.async_get_open_sessions(self._session, license_plate)
        except api.WemoloApiError:
            raise
        except Exception as err:  # pragma: no cover - defensive
            raise api.WemoloApiError(f"Unexpected Wemolo error: {err}") from err

    async def async_unload(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None


async def async_create_provider(config: dict[str, Any]) -> WemoloProvider:
    """Factory used by the ProviderRegistry."""
    return WemoloProvider(config)
