"""Abstract parking provider interface.

Every parking operator is implemented as a self-contained module under
``providers/`` that derives from :class:`ParkingProvider`. The core
integration (coordinator, sensors, config flow) only talks to this
interface; it never references concrete providers by name.
"""
from abc import ABC, abstractmethod

import aiohttp

from homeassistant.helpers.typing import ConfigType


from ..models import ParkingSession, ProviderCapabilities, ProviderConfigField


class ParkingProvider(ABC):
    """Base class all parking providers must implement."""

    def __init__(self, config: ConfigType) -> None:
        """Create a provider instance from its provider-specific config."""
        self.config = config
        self._session: aiohttp.ClientSession | None = None


    @property
    @abstractmethod
    def provider_id(self) -> str:
        """Stable unique identifier, e.g. ``fair_parken``."""

    @property
    @abstractmethod
    def display_name(self) -> str:
        """Human readable provider name, e.g. ``FAIR PARKEN``."""

    @property
    def capabilities(self) -> ProviderCapabilities:
        """Optional features this provider supports."""
        return ProviderCapabilities()

    def config_fields(self) -> list[ProviderConfigField]:
        """Additional configuration fields this provider requires.

        Rendered dynamically by the config/options flow. Providers that
        need API keys, credentials, etc. override this method.
        """
        return []

    def vehicle_fields(self) -> list[ProviderConfigField]:
        """Additional per-vehicle configuration fields, if any."""
        return []

    async def validate_configuration(self) -> bool:
        """Validate that the stored configuration works.

        Called once after configuration. A provider that cannot verify
        itself cheaply may return True unconditionally.
        """
        return True

    @abstractmethod
    async def get_open_sessions(
        self, license_plate: str
    ) -> list[ParkingSession]:
        """Return all currently open (unpaid) sessions for a plate.

        Providers must not raise for "no sessions found"; they return an
        empty list instead. They raise only on real failures (network,
        auth, API errors) so the coordinator can distinguish error from
        "no open parking".
        """

    async def async_unload(self) -> None:
        """Release resources when the provider instance is discarded."""
