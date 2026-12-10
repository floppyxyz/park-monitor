"""FAIR PARKEN provider package."""

from __future__ import annotations

from homeassistant.helpers.typing import ConfigType

from .provider import FairParkenProvider


async def async_create_provider(config: ConfigType) -> FairParkenProvider:
    """Factory used by the ProviderRegistry."""
    return FairParkenProvider(config)
