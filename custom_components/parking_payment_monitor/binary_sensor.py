"""Binary sensor entities for the Parking Payment Monitor."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import get_coordinator
from .coordinator import ParkingCoordinator
from .sensor import _slugify

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up binary sensors for a config entry."""
    coordinator = get_coordinator(hass, entry.entry_id)
    assert coordinator is not None
    async_add_entities(
        OpenParkingBinarySensor(coordinator, vehicle.name, vehicle.plate)
        for vehicle in coordinator.vehicles
    )


class OpenParkingBinarySensor(
    CoordinatorEntity[ParkingCoordinator], BinarySensorEntity
):
    """Indicates whether the vehicle has at least one open parking session."""

    _attr_has_entity_name = False
    _attr_device_class = BinarySensorDeviceClass.OCCUPANCY

    def __init__(
        self, coordinator: ParkingCoordinator, vehicle_name: str, plate: str
    ) -> None:
        super().__init__(coordinator)
        self._vehicle_name = vehicle_name
        self._plate = plate
        self._attr_unique_id = (
            f"{coordinator.provider.provider_id}_{_slugify(plate)}_offen"
        )
        self._attr_name = (
            f"Parking Payment Monitor {coordinator.provider.display_name} "
            f"{vehicle_name} Offen"
        )
        self._attr_device_info = {
            "identifiers": {("parking_payment_monitor", coordinator.provider.provider_id)},
            "name": coordinator.provider.display_name,
        }

    @property
    def _result(self):
        return self.coordinator.data.get(self._plate)

    @property
    def is_on(self) -> bool | None:
        """on = open session, off = successful query without open
        sessions, None = query not possible."""
        result = self._result
        if result is None or result.error is not None:
            return None
        return bool(result.open_count)

    @property
    def available(self) -> bool:
        """Unavailable on coordinator failure or per-vehicle error."""
        if not self.coordinator.last_update_success:
            return False
        result = self._result
        return result is not None and result.error is None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        result = self._result
        return dict(result.attributes) if result else {}
