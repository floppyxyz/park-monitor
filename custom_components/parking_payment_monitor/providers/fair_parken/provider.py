"""FAIR PARKEN provider implementation."""

from __future__ import annotations

import logging

import aiohttp

from ...models import ParkingSession, ProviderCapabilities
from ..base import ParkingProvider
from . import api

_LOGGER = logging.getLogger(__name__)


class FairParkenProvider(ParkingProvider):
    """Provider for FAIR PARKEN (fair parken GmbH, pay.fairparken.com)."""

    @property
    def provider_id(self) -> str:
        return "fair_parken"

    @property
    def display_name(self) -> str:
        return "FAIR PARKEN"

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_payment_url=True,
            supports_multiple_sessions=False,
            supports_location=True,
            supports_durations=True,
            supports_amounts=True,
            supports_payment_deadline=True,
        )


    async def validate_configuration(self) -> bool:
        """FAIR PARKEN needs no configuration; nothing to validate."""
        return True

    async def get_open_sessions(self, license_plate: str) -> list[ParkingSession]:
        if self._session is None:
            self._session = aiohttp.ClientSession()
        try:
            return await api.async_search_open_sessions(self._session, license_plate)
        except api.FairParkenApiError:
            raise
        except Exception as err:  # pragma: no cover - defensive
            raise api.FairParkenApiError(
                f"Unexpected FAIR PARKEN error: {err}"
            ) from err

    async def async_unload(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None
