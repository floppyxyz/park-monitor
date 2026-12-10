"""Sensors: open count and amount per pair, per vehicle and for the hub."""

from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ParkingConfigEntry
from .const import ENTITY_SUFFIX_ANZAHL, ENTITY_SUFFIX_BETRAG
from .entity import HubTotalEntity, PairEntity, VehicleTotalEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ParkingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up sensors for the hub entry."""
    runtime = entry.runtime_data
    if runtime.aggregate:
        async_add_entities(
            [
                HubCountSensor(runtime, entry, ENTITY_SUFFIX_ANZAHL),
                HubAmountSensor(runtime, entry, ENTITY_SUFFIX_BETRAG),
            ]
        )
    for vehicle in runtime.coordinator.vehicles:
        entities: list[SensorEntity] = []
        for pid in runtime.providers:
            entities.append(
                PairCountSensor(runtime, entry, vehicle, pid, ENTITY_SUFFIX_ANZAHL)
            )
            entities.append(
                PairAmountSensor(runtime, entry, vehicle, pid, ENTITY_SUFFIX_BETRAG)
            )
        entities.append(
            VehicleCountSensor(runtime, entry, vehicle, ENTITY_SUFFIX_ANZAHL)
        )
        entities.append(
            VehicleAmountSensor(runtime, entry, vehicle, ENTITY_SUFFIX_BETRAG)
        )
        async_add_entities(entities, config_subentry_id=vehicle.subentry_id)


# Mixins come first in the bases so their ``available`` overrides the
# one of CoordinatorEntity; the entity classes come last.


class _CountMixin:
    _attr_icon = "mdi:counter"
    _attr_state_class = SensorStateClass.MEASUREMENT


class _AmountMixin:
    _attr_device_class = SensorDeviceClass.MONETARY
    # Monetary sensors must not use state_class 'measurement' in HA.
    _attr_state_class = None


class PairCountSensor(_CountMixin, PairEntity, SensorEntity):
    """Open sessions at one provider for one vehicle."""

    @property
    def native_value(self) -> int | None:
        result = self._ok_result
        return None if result is None else result.open_count


class PairAmountSensor(_AmountMixin, PairEntity, SensorEntity):
    """Open amount at one provider for one vehicle, if reported."""

    @property
    def native_value(self) -> float | None:
        result = self._ok_result
        return None if result is None else result.open_amount

    @property
    def native_unit_of_measurement(self) -> str | None:
        result = self._ok_result
        return None if result is None else result.currency


class _TotalCount(_CountMixin):
    """Count total; unavailable when any part failed."""

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success and self._total.count is not None

    @property
    def native_value(self) -> int | None:
        return self._total.count


class _TotalAmount(_AmountMixin):
    """Amount total; unavailable when any part failed, unknown when an
    open session has no reported amount."""

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success and self._total.amount_available

    @property
    def native_value(self) -> float | None:
        return self._total.amount

    @property
    def native_unit_of_measurement(self) -> str | None:
        return self._total.currency


class VehicleCountSensor(_TotalCount, VehicleTotalEntity, SensorEntity):
    """Open sessions of one vehicle over all providers."""


class VehicleAmountSensor(_TotalAmount, VehicleTotalEntity, SensorEntity):
    """Open amount of one vehicle over all providers."""


class HubCountSensor(_TotalCount, HubTotalEntity, SensorEntity):
    """Open sessions over all vehicles and providers."""


class HubAmountSensor(_TotalAmount, HubTotalEntity, SensorEntity):
    """Open amount over all vehicles and providers."""
