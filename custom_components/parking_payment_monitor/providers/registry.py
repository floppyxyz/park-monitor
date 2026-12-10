"""Central provider registry.

New operators are integrated by dropping a provider module under
``providers/<operator>/`` that exposes ``async_create_provider`` and by
registering it in the table at the bottom of this file. No central
component needs to change.
"""

from __future__ import annotations

import logging
from importlib import import_module
from typing import TYPE_CHECKING

from homeassistant.helpers.typing import ConfigType

from ..const import HIDDEN_PROVIDERS
from .base import ParkingProvider

if TYPE_CHECKING:
    from ..models import ProviderCapabilities, ProviderConfigField

_LOGGER = logging.getLogger(__name__)

# provider_id -> dotted module path with async_create_provider factory
_REGISTRATIONS: dict[str, str] = {}


class ProviderNotFoundError(Exception):
    """Raised when an unknown provider id is requested."""


class ProviderRegistry:
    """Creates provider instances from config, by provider id."""

    @staticmethod
    def register(provider_id: str, module_path: str) -> None:
        """Register a provider implementation. Idempotent."""
        _REGISTRATIONS[provider_id] = module_path

    @staticmethod
    def available_providers() -> list[str]:
        """All registered provider ids."""
        return sorted(_REGISTRATIONS)

    @staticmethod
    def selectable_providers() -> list[str]:
        """Provider ids offered to users (excludes hidden ones)."""
        return [
            p for p in ProviderRegistry.available_providers()
            if p not in HIDDEN_PROVIDERS
        ]

    @staticmethod
    async def create_provider(provider_id: str, config: ConfigType) -> ParkingProvider:
        """Instantiate a registered provider with its config."""
        try:
            module_path = _REGISTRATIONS[provider_id]
        except KeyError as err:
            raise ProviderNotFoundError(
                f"No provider registered for id '{provider_id}'"
            ) from err
        module = import_module(module_path)
        provider = await module.async_create_provider(config)
        if provider.provider_id != provider_id:
            raise ProviderNotFoundError(
                f"Provider module {module_path} reports id "
                f"'{provider.provider_id}', expected '{provider_id}'"
            )
        return provider

    @staticmethod
    async def describe(
        provider_id: str,
    ) -> tuple[str, list[ProviderConfigField], ProviderCapabilities]:
        """Return (display_name, config_fields, capabilities).

        Used by the config flow before any instance exists. Raises
        ProviderNotFoundError for unknown ids.
        """
        # Creating with an empty config is cheap and side-effect free:
        # providers only touch the network in get_open_sessions().
        provider = await ProviderRegistry.create_provider(provider_id, {})
        return (
            provider.display_name,
            provider.config_fields(),
            provider.capabilities,
        )


# --- Built-in provider registrations --------------------------------------
# A new provider only adds one line here (or self-registers in tests).
ProviderRegistry.register(
    "fair_parken",
    "custom_components.parking_payment_monitor.providers.fair_parken",
)
ProviderRegistry.register(
    "mock",
    "custom_components.parking_payment_monitor.providers.mock",
)
ProviderRegistry.register(
    "wemolo",
    "custom_components.parking_payment_monitor.providers.wemolo",
)
