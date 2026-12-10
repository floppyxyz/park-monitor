"""Binary sensors: open parking per pair, per vehicle and for the hub."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ParkingConfigEntry
from .const import ENTITY_SUFFIX_OFFEN
from .entity import HubTotalEntity, PairEntity, VehicleTotalEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ParkingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up binary sensors for the hub entry."""
    runtime = entry.runtime_data
    if runtime.aggregate:
        async_add_entities([HubOpenBinarySensor(runtime, entry, ENTITY_SUFFIX_OFFEN)])
    for vehicle in runtime.coordinator.vehicles:
        entities: list[BinarySensorEntity] = [
            PairOpenBinarySensor(runtime, entry, vehicle, pid, ENTITY_SUFFIX_OFFEN)
            for pid in runtime.providers
        ]
        entities.append(
            VehicleOpenBinarySensor(runtime, entry, vehicle, ENTITY_SUFFIX_OFFEN)
        )
        async_add_entities(entities, config_subentry_id=vehicle.subentry_id)


class PairOpenBinarySensor(PairEntity, BinarySensorEntity):
    """Open session at one provider for one vehicle."""

    _attr_device_class = BinarySensorDeviceClass.OCCUPANCY

    @property
    def is_on(self) -> bool | None:
        """on = open session, off = queried without open sessions."""
        result = self._ok_result
        return None if result is None else bool(result.open_count)


class VehicleOpenBinarySensor(VehicleTotalEntity, BinarySensorEntity):
    """Open session at any provider; unavailable if that is unknown."""

    _attr_device_class = BinarySensorDeviceClass.OCCUPANCY

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success and self._total.is_open is not None

    @property
    def is_on(self) -> bool | None:
        return self._total.is_open


class HubOpenBinarySensor(HubTotalEntity, BinarySensorEntity):
    """Open session for any vehicle; unavailable if that is unknown."""

    _attr_device_class = BinarySensorDeviceClass.OCCUPANCY

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success and self._total.is_open is not None

    @property
    def is_on(self) -> bool | None:
        return self._total.is_open
