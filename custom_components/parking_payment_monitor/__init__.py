"""The Parking Payment Monitor integration.

One hub config entry holds the enabled providers and their settings;
vehicles are config subentries. Every enabled provider is queried for
every vehicle by a single coordinator.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN, PROVIDER_SETTINGS, PROVIDERS
from .coordinator import ParkingCoordinator, scan_interval_from_options, vehicles_from_entry
from .entity import aggregate_enabled, expected_unique_ids
from .providers.base import ParkingProvider
from .providers.registry import ProviderNotFoundError, ProviderRegistry

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]


@dataclass
class RuntimeData:
    """Runtime objects of a loaded hub entry."""

    coordinator: ParkingCoordinator
    providers: dict[str, ParkingProvider]
    aggregate: bool


type ParkingConfigEntry = ConfigEntry[RuntimeData]


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """1.x entries (one entry per provider) cannot be migrated."""
    if entry.version < 2:
        _LOGGER.error(
            "Parking Payment Monitor 2.0 needs a new setup: "
            "remove the integration and add it again."
        )
        return False
    return True


async def _async_create_providers(entry: ConfigEntry) -> dict[str, ParkingProvider]:
    """Create every enabled provider; unknown ids are logged and skipped."""
    settings = entry.options.get(PROVIDER_SETTINGS, {})
    providers: dict[str, ParkingProvider] = {}
    for provider_id in entry.options.get(PROVIDERS, []):
        try:
            providers[provider_id] = await ProviderRegistry.create_provider(
                provider_id, dict(settings.get(provider_id, {}))
            )
        except ProviderNotFoundError as err:
            _LOGGER.error("Provider %s is not available, skipping: %s", provider_id, err)
    return providers


async def _async_unload_providers(providers: dict[str, ParkingProvider]) -> None:
    for provider in providers.values():
        await provider.async_unload()


async def async_setup_entry(hass: HomeAssistant, entry: ParkingConfigEntry) -> bool:
    """Set up the hub entry."""
    providers = await _async_create_providers(entry)
    coordinator = ParkingCoordinator(
        hass,
        providers,
        vehicles_from_entry(entry),
        scan_interval_from_options(entry.options),
        entry=entry,
    )
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        await _async_unload_providers(providers)
        raise

    entry.runtime_data = RuntimeData(
        coordinator=coordinator,
        providers=providers,
        aggregate=aggregate_enabled(entry),
    )
    async_remove_orphans(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ParkingConfigEntry) -> bool:
    """Unload the hub entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await _async_unload_providers(entry.runtime_data.providers)
    return unload_ok


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload when options or vehicle subentries change."""
    await hass.config_entries.async_reload(entry.entry_id)


@callback
def async_remove_orphans(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Drop entities and devices the current configuration no longer has.

    Covers disabled providers, removed vehicles and switched-off
    aggregates. The hub device (identifier = entry id) is kept.
    """
    expected = expected_unique_ids(entry)
    ent_reg = er.async_get(hass)
    for reg_entry in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if reg_entry.unique_id not in expected:
            ent_reg.async_remove(reg_entry.entity_id)

    keep = {entry.entry_id, *(v.subentry_id for v in vehicles_from_entry(entry))}
    dev_reg = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
        ours = {ident for domain, ident in device.identifiers if domain == DOMAIN}
        if ours and not ours & keep:
            dev_reg.async_update_device(
                device.id, remove_config_entry_id=entry.entry_id
            )
