"""The Parking Payment Monitor integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from .const import AGGREGATE_SENSORS, PROVIDER_ID, PROVIDER_SETTINGS
from .coordinator import ParkingCoordinator, scan_interval_from_options, vehicles_from_options
from .providers.registry import ProviderNotFoundError, ProviderRegistry

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a parking provider entry from a config flow."""
    hass.data.setdefault("parking_payment_monitor", {})
    provider_id = entry.data[PROVIDER_ID]
    try:
        provider = await ProviderRegistry.create_provider(
            provider_id, dict(entry.options.get(PROVIDER_SETTINGS, {}))
        )
    except ProviderNotFoundError as err:
        _LOGGER.error("Provider %s is not available: %s", provider_id, err)
        return False

    coordinator = ParkingCoordinator(
        hass,
        provider,
        vehicles_from_options(entry.options),
        scan_interval_from_options(entry.options),
        entry=entry,
    )
    await coordinator.async_config_entry_first_refresh()

    hass.data["parking_payment_monitor"][entry.entry_id] = {
        "coordinator": coordinator,
        "provider": provider,
        "aggregate": entry.options.get(AGGREGATE_SENSORS, True),
    }
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        runtime = hass.data["parking_payment_monitor"].pop(entry.entry_id, None)
        if runtime is not None:
            await runtime["provider"].async_unload()
    return unload_ok


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when its options change."""
    await hass.config_entries.async_reload(entry.entry_id)


def get_coordinator(hass: HomeAssistant, entry_id: str) -> ParkingCoordinator | None:
    """Return the coordinator for an entry id."""
    runtime = hass.data["parking_payment_monitor"].get(entry_id)
    return runtime["coordinator"] if runtime else None


def all_coordinators(hass: HomeAssistant) -> list[ParkingCoordinator]:
    """All coordinators across providers (for aggregate sensors)."""
    return [
        runtime["coordinator"]
        for runtime in hass.data.get("parking_payment_monitor", {}).values()
    ]


def aggregate_enabled(hass: HomeAssistant, entry_id: str) -> bool:
    """Whether aggregate sensors are enabled for an entry."""
    runtime = hass.data["parking_payment_monitor"].get(entry_id)
    return runtime["aggregate"] if runtime else False
