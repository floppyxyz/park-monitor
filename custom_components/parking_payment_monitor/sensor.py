"""Sensor entities for the Parking Payment Monitor."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceEntryType
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import aggregate_enabled, all_coordinators, get_coordinator
from .const import (
    DOMAIN,
    ENTITY_SUFFIX_ANZAHL,
    ENTITY_SUFFIX_BETRAG,
    ENTITY_SUFFIX_GESAMT_ANZAHL,
    ENTITY_SUFFIX_GESAMT_BETRAG,
)
from .coordinator import ParkingCoordinator

_LOGGER = logging.getLogger(__name__)


def _slugify(value: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in value.lower()).strip("_")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up sensors for a config entry."""
    coordinator = get_coordinator(hass, entry.entry_id)
    assert coordinator is not None
    entities: list[SensorEntity] = []
    for vehicle in coordinator.vehicles:
        entities.append(OpenSessionCountSensor(coordinator, vehicle.name, vehicle.plate))
        entities.append(OpenAmountSensor(coordinator, vehicle.name, vehicle.plate))
    entries = hass.config_entries.async_entries(DOMAIN)
    if entries and entries[0].entry_id == entry.entry_id:
        # Aggregates exist exactly once per installation; the first
        # entry owns them and they read across all coordinators.
        if aggregate_enabled(hass, entry.entry_id):
            entities.append(AggregateCountSensor(hass, coordinator))
            entities.append(AggregateAmountSensor(hass, coordinator))
    async_add_entities(entities)




def _device_info(coordinator: ParkingCoordinator) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, coordinator.provider.provider_id)},
        name=coordinator.provider.display_name,
        manufacturer=coordinator.provider.display_name,
        entry_type=DeviceEntryType.SERVICE,
    )


class _VehicleSensorBase(CoordinatorEntity[ParkingCoordinator]):
    """Common plumbing for per-vehicle sensors."""

    _attr_has_entity_name = False

    def __init__(
        self, coordinator: ParkingCoordinator, vehicle_name: str, plate: str
    ) -> None:
        super().__init__(coordinator)
        self._vehicle_name = vehicle_name
        self._plate = plate
        self._attr_device_info = _device_info(coordinator)

    @property
    def _result(self):
        return self.coordinator.data.get(self._plate)

    @property
    def available(self) -> bool:
        """Unavailable on coordinator failure or per-vehicle error."""
        if not self.coordinator.last_update_success:
            return False
        result = self._result
        return result is not None and result.error is None


    @property
    def unique_id(self) -> str:
        return (
            f"{self.coordinator.provider.provider_id}_{_slugify(self._plate)}"
            f"_{self._suffix}"
        )

    @property
    def name(self) -> str:
        return (
            f"Parking Payment Monitor {self.coordinator.provider.display_name} "
            f"{self._vehicle_name} {self._name_suffix}"
        )



    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        result = self._result
        return dict(result.attributes) if result else {}


class OpenSessionCountSensor(_VehicleSensorBase, SensorEntity):
    """Number of open parking sessions for a vehicle."""

    _suffix = ENTITY_SUFFIX_ANZAHL
    _name_suffix = "Anzahl"
    _attr_icon = "mdi:counter"
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int | None:
        result = self._result
        if result is None or result.error is not None:
            return None
        return result.open_count


class OpenAmountSensor(_VehicleSensorBase, SensorEntity):
    """Total open amount for a vehicle, if the provider reports amounts."""

    _suffix = ENTITY_SUFFIX_BETRAG
    _name_suffix = "Betrag"
    # Monetary sensors must not use state_class 'measurement' in HA.
    _attr_state_class = None

    @property
    def native_value(self) -> float | None:
        result = self._result
        if result is None or result.error is not None:
            return None
        return result.open_amount

    @property
    def native_unit_of_measurement(self) -> str | None:
        result = self._result
        if result is None or result.error is not None:
            return None
        return result.currency

    @property
    def device_class(self) -> SensorDeviceClass:
        return SensorDeviceClass.MONETARY



class _AggregateSensorBase(CoordinatorEntity[ParkingCoordinator], SensorEntity):
    """Common plumbing for cross-provider aggregate sensors.

    The entity is attached to the owning entry's coordinator but also
    listens to every other parking coordinator, so updates from any
    provider re-render the aggregate state.
    """

    _attr_has_entity_name = False

    def __init__(self, hass: HomeAssistant, coordinator: ParkingCoordinator) -> None:
        super().__init__(coordinator)
        self._hass = hass
        self._attr_unique_id = f"{DOMAIN}_{self._suffix}"

    async def async_added_to_hass(self) -> None:
        """Subscribe to all coordinator updates."""
        await super().async_added_to_hass()
        self._async_unsub_others = [
            coord.async_add_listener(self._async_aggregate_changed)
            for coord in all_coordinators(self.hass)
            if coord is not self.coordinator
        ]

    async def async_will_remove_from_hass(self) -> None:
        """Unsubscribe extra listeners."""
        for unsub in getattr(self, "_async_unsub_others", []):
            unsub()

    @callback
    def _async_aggregate_changed(self) -> None:
        """Re-render when another provider updated."""
        self.async_write_ha_state()

    @property
    def name(self) -> str:
        return f"Parking Payment Monitor {self._name_suffix}"

    def _all_results(self):
        results = []
        for coord in all_coordinators(self._hass):
            for result in (coord.data or {}).values():
                if result.error is None:
                    results.append(result)
        return results

    @property
    def available(self) -> bool:
        # Available as soon as any vehicle of any provider was queried
        # successfully; aggregate entities live on the first entry.
        return bool(self.coordinator.data)



class AggregateCountSensor(_AggregateSensorBase):
    """Total open sessions across all providers and vehicles."""

    _suffix = ENTITY_SUFFIX_GESAMT_ANZAHL
    _name_suffix = "Gesamt Anzahl"
    _attr_icon = "mdi:counter"
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int | None:
        return sum(r.open_count or 0 for r in self._all_results())


class AggregateAmountSensor(_AggregateSensorBase):
    """Total open amount across all providers and vehicles."""

    _suffix = ENTITY_SUFFIX_GESAMT_BETRAG
    _name_suffix = "Gesamt Betrag"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = None

    @property
    def native_value(self) -> float | None:
        amounts = [
            r.open_amount for r in self._all_results() if r.open_amount is not None
        ]
        if not amounts:
            return None
        return round(sum(amounts), 2)

    @property
    def native_unit_of_measurement(self) -> str | None:
        for result in self._all_results():
            if result.currency:
                return result.currency
        return None
