"""Shared entity helpers: unique ids, devices and base classes.

Entity layout per hub entry:
- per (vehicle, enabled provider) pair: ``offen``, ``anzahl``, ``betrag``
- per vehicle: fail-safe totals ``offen``, ``anzahl``, ``betrag``
- hub (optional): ``gesamt_offen``, ``gesamt_anzahl``, ``gesamt_betrag``
- diagnostic ``fehler`` sensor per vehicle and (optional) on the hub; always
  available and listing the failed providers (HA drops the attributes of
  unavailable entities, so the totals cannot carry the reason)

Unique ids are built from subentry and provider ids, never from the
plate, so renaming a vehicle or correcting its plate keeps the entities.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    AGGREGATE_SENSORS,
    DOMAIN,
    ENTITY_SUFFIX_ANZAHL,
    ENTITY_SUFFIX_BETRAG,
    ENTITY_SUFFIX_FEHLER,
    ENTITY_SUFFIX_OFFEN,
    PROVIDERS,
)
from .coordinator import CoordinatorResult, ParkingCoordinator, vehicles_from_entry
from .models import VehicleConfig
from .totals import Total, compute_total, failed_results

if TYPE_CHECKING:
    from . import RuntimeData

HUB_NAME = "Parking Payment Monitor"
SUFFIXES: tuple[str, ...] = (
    ENTITY_SUFFIX_OFFEN,
    ENTITY_SUFFIX_ANZAHL,
    ENTITY_SUFFIX_BETRAG,
)
HUB_PREFIX = "gesamt_"
_NO_RESULT = "no result"


def unique_id(subentry_id: str | None, provider_id: str | None, suffix: str) -> str:
    """Join the non-None parts with underscores."""
    return "_".join(p for p in (subentry_id, provider_id, suffix) if p is not None)


def aggregate_enabled(entry: ConfigEntry) -> bool:
    """Whether hub aggregate entities are enabled."""
    return bool(entry.options.get(AGGREGATE_SENSORS, True))


def expected_unique_ids(entry: ConfigEntry) -> set[str]:
    """All unique ids the current configuration should provide."""
    providers = enabled_provider_ids(entry)
    expected: set[str] = set()
    for vehicle in vehicles_from_entry(entry):
        expected.add(unique_id(vehicle.subentry_id, None, ENTITY_SUFFIX_FEHLER))
        for suffix in SUFFIXES:
            expected.add(unique_id(vehicle.subentry_id, None, suffix))
            for provider_id in providers:
                expected.add(unique_id(vehicle.subentry_id, provider_id, suffix))
    if aggregate_enabled(entry):
        expected.update(
            unique_id(None, None, HUB_PREFIX + s)
            for s in (*SUFFIXES, ENTITY_SUFFIX_FEHLER)
        )
    return expected


def vehicle_device_info(vehicle: VehicleConfig) -> DeviceInfo:
    """Device of one vehicle (subentry)."""
    return DeviceInfo(
        identifiers={(DOMAIN, vehicle.subentry_id)},
        name=vehicle.name,
        model=vehicle.plate,
        entry_type=DeviceEntryType.SERVICE,
    )


def hub_device_info(entry: ConfigEntry) -> DeviceInfo:
    """Device of the hub entry (aggregate entities)."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=HUB_NAME,
        entry_type=DeviceEntryType.SERVICE,
    )


def _missing(vehicle: VehicleConfig, provider_id: str) -> CoordinatorResult:
    """Placeholder for a pair without result: counts as failed."""
    return CoordinatorResult(
        subentry_id=vehicle.subentry_id,
        provider_id=provider_id,
        plate=vehicle.plate,
        vehicle_name=vehicle.name,
        error=_NO_RESULT,
    )


def enabled_provider_ids(entry: ConfigEntry) -> list[str]:
    """Provider ids enabled in the options, including ones that could not
    be created (those were never queried and count as failed)."""
    return list(entry.options.get(PROVIDERS, []))


def _pair_results(
    coordinator: ParkingCoordinator,
    vehicle: VehicleConfig,
    provider_ids: Sequence[str],
) -> list[CoordinatorResult]:
    """One result per enabled provider; a missing pair counts as failed."""
    data = coordinator.data or {}
    return [
        data.get((vehicle.subentry_id, pid)) or _missing(vehicle, pid)
        for pid in provider_ids
    ]


def _display_name(coordinator: ParkingCoordinator, provider_id: str) -> str:
    provider = coordinator.providers.get(provider_id)
    return provider.display_name if provider is not None else provider_id


# A vehicle that no provider can query is unknown, never "nothing open".
def _not_queried() -> Total:
    return Total(
        is_open=None, count=None, amount=None, amount_available=False,
        currency=None, failed=[],
    )


def vehicle_total(
    coordinator: ParkingCoordinator,
    vehicle: VehicleConfig,
    provider_ids: Sequence[str],
) -> Total:
    """Fail-safe total over all enabled providers of one vehicle."""
    if not provider_ids:
        return _not_queried()
    return compute_total(
        _pair_results(coordinator, vehicle, provider_ids),
        label=lambda r: _display_name(coordinator, r.provider_id),
    )


def hub_total(coordinator: ParkingCoordinator, provider_ids: Sequence[str]) -> Total:
    """Fail-safe total over every vehicle and enabled provider."""
    if coordinator.vehicles and not provider_ids:
        return _not_queried()
    results = [
        r
        for vehicle in coordinator.vehicles
        for r in _pair_results(coordinator, vehicle, provider_ids)
    ]
    return compute_total(
        results,
        label=lambda r: f"{r.vehicle_name} / {_display_name(coordinator, r.provider_id)}",
    )


_UPDATE_FAILED = "update failed"


def _failures(
    coordinator: ParkingCoordinator,
    results: list[CoordinatorResult],
    label: Callable[[CoordinatorResult], str],
) -> dict[str, str]:
    """Failed pairs as ``{label: error text}``, same definition as totals.

    If the last coordinator update failed, every pair counts as failed.
    """
    if coordinator.last_update_success:
        return {label(r): r.error or "invalid result" for r in failed_results(results)}
    reason = str(coordinator.last_exception or _UPDATE_FAILED)
    return {label(r): r.error or reason for r in results}


def vehicle_failures(
    coordinator: ParkingCoordinator,
    vehicle: VehicleConfig,
    provider_ids: Sequence[str],
) -> dict[str, str]:
    """Failed enabled providers of one vehicle with their error text."""
    return _failures(
        coordinator,
        _pair_results(coordinator, vehicle, provider_ids),
        lambda r: _display_name(coordinator, r.provider_id),
    )


def hub_failures(
    coordinator: ParkingCoordinator, provider_ids: Sequence[str]
) -> dict[str, str]:
    """Failed (vehicle, provider) pairs with their error text."""
    results = [
        r
        for vehicle in coordinator.vehicles
        for r in _pair_results(coordinator, vehicle, provider_ids)
    ]
    return _failures(
        coordinator,
        results,
        lambda r: f"{r.vehicle_name} / {_display_name(coordinator, r.provider_id)}",
    )


class ParkingEntity(CoordinatorEntity[ParkingCoordinator]):
    """Base: named via translation keys, unavailable on coordinator failure."""

    _attr_has_entity_name = True

    def __init__(self, runtime: RuntimeData, uid: str, translation_key: str) -> None:
        super().__init__(runtime.coordinator)
        self._attr_unique_id = uid
        self._attr_translation_key = translation_key


class PairEntity(ParkingEntity):
    """Entity of one (vehicle, provider) pair."""

    def __init__(
        self,
        runtime: RuntimeData,
        entry: ConfigEntry,
        vehicle: VehicleConfig,
        provider_id: str,
        suffix: str,
    ) -> None:
        super().__init__(
            runtime,
            unique_id(vehicle.subentry_id, provider_id, suffix),
            f"provider_{suffix}",
        )
        self._key = (vehicle.subentry_id, provider_id)
        self._attr_translation_placeholders = {
            "provider": runtime.providers[provider_id].display_name
        }
        self._attr_device_info = vehicle_device_info(vehicle)

    @property
    def _result(self) -> CoordinatorResult | None:
        return (self.coordinator.data or {}).get(self._key)

    @property
    def _ok_result(self) -> CoordinatorResult | None:
        """The pair result if it is a successful one, else None."""
        result = self._result
        if result is None or result.error is not None:
            return None
        return result

    @property
    def available(self) -> bool:
        """Unavailable on coordinator failure or pair error / no result."""
        return self.coordinator.last_update_success and self._ok_result is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        result = self._result
        return dict(result.attributes) if result else {}


class VehicleTotalEntity(ParkingEntity):
    """Fail-safe total of one vehicle over all providers."""

    def __init__(
        self,
        runtime: RuntimeData,
        entry: ConfigEntry,
        vehicle: VehicleConfig,
        suffix: str,
    ) -> None:
        super().__init__(
            runtime, unique_id(vehicle.subentry_id, None, suffix), f"total_{suffix}"
        )
        self._vehicle = vehicle
        self._provider_ids = enabled_provider_ids(entry)
        self._attr_device_info = vehicle_device_info(vehicle)

    @property
    def _total(self) -> Total:
        return vehicle_total(self.coordinator, self._vehicle, self._provider_ids)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "failed_providers": self._total.failed,
            "license_plate": self._vehicle.plate,
        }


class HubTotalEntity(ParkingEntity):
    """Fail-safe total over all vehicles and providers."""

    def __init__(self, runtime: RuntimeData, entry: ConfigEntry, suffix: str) -> None:
        super().__init__(
            runtime, unique_id(None, None, HUB_PREFIX + suffix), f"hub_{suffix}"
        )
        self._attr_device_info = hub_device_info(entry)
        self._provider_ids = enabled_provider_ids(entry)

    @property
    def _total(self) -> Total:
        return hub_total(self.coordinator, self._provider_ids)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"failed": self._total.failed}
