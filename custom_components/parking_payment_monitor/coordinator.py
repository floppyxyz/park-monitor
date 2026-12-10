"""Data update coordinator for the Parking Payment Monitor.

One coordinator per config entry (= one provider + its vehicles). The
coordinator is fully provider-agnostic: it talks only to the
ParkingProvider interface and the unified ParkingSession model.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)
from homeassistant.util.dt import now as dt_now

from .const import (
    DEADLINE_WARNING_HOURS,
    DEFAULT_SCAN_INTERVAL_MIN,
    EVENT_OPEN_SESSION_DETECTED,
    EVENT_PAYMENT_DEADLINE_APPROACHING,
    EVENT_SESSION_PAID,
    EVENT_UPDATE_ERROR,
    SCAN_INTERVAL_MIN,
    SESSION_PERSISTENCE_TIMEOUT_S,
    VEHICLES,
    VEHICLE_NAME,
    VEHICLE_PLATE,
)
from .models import ParkingSession, VehicleConfig
from .providers.base import ParkingProvider

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class CoordinatorResult:
    """Result of the last query cycle for one vehicle.

    `open_count` and `open_amount` are None when the query FAILED for
    this vehicle - a failed query must never look like "no open
    parking". Entities become unavailable in that case.
    """

    plate: str
    vehicle_name: str
    open_sessions: list[ParkingSession] = field(default_factory=list)
    open_count: int | None = None
    open_amount: float | None = None
    currency: str | None = None
    last_success: datetime | None = None
    error: str | None = None
    attributes: dict[str, Any] = field(default_factory=dict)


class ParkingCoordinator(DataUpdateCoordinator[dict[str, CoordinatorResult]]):
    """Coordinates provider queries and event tracking."""

    def __init__(
        self,
        hass: HomeAssistant,
        provider: ParkingProvider,
        vehicles: list[VehicleConfig],
        scan_interval_min: int | None = None,
        entry: ConfigEntry | None = None,
    ) -> None:
        """Initialize the coordinator."""
        self.provider = provider
        self.vehicles = vehicles
        # session tracking state; reset on HA restart (documented):
        # after a restart, "new open session" events are re-fired once
        # for still-open sessions, "paid" events are only emitted for
        # sessions that were seen open in the same runtime.
        self._seen_sessions: dict[str, datetime] = {}
        self._deadline_warned: set[str] = set()
        interval = scan_interval_min or DEFAULT_SCAN_INTERVAL_MIN
        super().__init__(
            hass,
            _LOGGER,
            name=f"parking_payment_monitor_{provider.provider_id}",
            update_interval=timedelta(minutes=interval),
            config_entry=entry,
        )


    @callback
    def fire_event(self, event_type: str, payload: dict[str, Any]) -> None:
        """Fire an integration event on the HA event bus."""
        self.hass.bus.async_fire(event_type, payload)

    async def _async_update_data(self) -> dict[str, CoordinatorResult]:
        """Query the provider for all vehicles.

        Per-vehicle failures are captured in that vehicle's result
        (open_count=None -> entities unavailable) without failing the
        whole cycle; only if EVERY vehicle fails, UpdateFailed is
        raised. Errors never masquerade as "no open parking".
        """
        now = dt_now()
        results: dict[str, CoordinatorResult] = {}
        any_success = False
        for vehicle in self.vehicles:
            try:
                sessions = await self.provider.get_open_sessions(vehicle.plate)
            except ConfigEntryAuthFailed:
                raise
            except Exception as err:  # noqa: BLE001 - provider isolation
                _LOGGER.warning(
                    "Provider %s failed for plate %s: %s",
                    self.provider.provider_id,
                    vehicle.plate,
                    err,
                )
                results[vehicle.plate] = self._error_result(vehicle, err, now)
                self._emit_update_error(vehicle, err)
                continue
            any_success = True
            results[vehicle.plate] = self._process_success(
                vehicle, sessions, now
            )
        if not any_success:
            raise UpdateFailed(
                f"Provider query failed for all {len(self.vehicles)} vehicle(s)"
            )
        return results

    def _previous(self, plate: str) -> CoordinatorResult | None:
        if self.data is None:
            return None
        return self.data.get(plate)

    def _error_result(
        self, vehicle: VehicleConfig, err: Exception, now: datetime
    ) -> CoordinatorResult:
        previous = self._previous(vehicle.plate)
        return CoordinatorResult(
            plate=vehicle.plate,
            vehicle_name=vehicle.name,
            open_sessions=previous.open_sessions if previous else [],
            open_count=None,
            open_amount=None,
            currency=previous.currency if previous else None,
            last_success=previous.last_success if previous else None,
            error=str(err),
            attributes={
                "provider": self.provider.provider_id,
                "vehicle": vehicle.name,
                "license_plate": vehicle.plate,
                "last_success": (
                    previous.last_success.isoformat()
                    if previous and previous.last_success
                    else None
                ),
                "error": str(err),
            },
        )

    def _emit_update_error(self, vehicle: VehicleConfig, err: Exception) -> None:
        self.fire_event(
            EVENT_UPDATE_ERROR,
            {
                "provider": self.provider.provider_id,
                "vehicle": vehicle.name,
                "license_plate": vehicle.plate,
                "error": str(err),
            },
        )

    def _process_success(
        self, vehicle: VehicleConfig, sessions: list[ParkingSession], now: datetime
    ) -> CoordinatorResult:
        """Build a successful result and fire state-transition events."""
        open_sessions = [s for s in sessions if s.is_open]
        open_ids = {s.session_id for s in open_sessions}

        def key(session_id: str) -> str:
            return f"{vehicle.plate}:{session_id}"

        # --- New open session detected --------------------------------
        for session in open_sessions:
            k = key(session.session_id)
            if k not in self._seen_sessions:
                self._seen_sessions[k] = now
                self.fire_event(
                    EVENT_OPEN_SESSION_DETECTED,
                    {
                        "provider": self.provider.provider_id,
                        "vehicle": vehicle.name,
                        "license_plate": vehicle.plate,
                        **_public_fields(session),
                    },
                )
            # --- Deadline approaching ---------------------------------
            deadline = session.payment_deadline
            if deadline is not None and k not in self._deadline_warned:
                if deadline - now <= timedelta(hours=DEADLINE_WARNING_HOURS):
                    self._deadline_warned.add(k)
                    self.fire_event(
                        EVENT_PAYMENT_DEADLINE_APPROACHING,
                        {
                            "provider": self.provider.provider_id,
                            "vehicle": vehicle.name,
                            "license_plate": vehicle.plate,
                            **_public_fields(session),
                        },
                    )

        # --- Session no longer open (paid / closed) -------------------
        seen_open_ids = {
            sid for sid in self._seen_sessions if sid.startswith(f"{vehicle.plate}:")
        }
        for k in seen_open_ids - {
            key(sid) for sid in open_ids
        }:
            session_id = k.split(":", 1)[1]
            first_seen = self._seen_sessions.pop(k, None)
            self._deadline_warned.discard(k)
            if first_seen is None:
                continue
            age = now - first_seen
            if age <= timedelta(seconds=SESSION_PERSISTENCE_TIMEOUT_S):
                self.fire_event(
                    EVENT_SESSION_PAID,
                    {
                        "provider": self.provider.provider_id,
                        "vehicle": vehicle.name,
                        "license_plate": vehicle.plate,
                        "session_id": session_id,
                    },
                )
            # Older than the persistence window: state was lost (e.g.
            # long downtime); don't claim "paid" without evidence.

        # --- Aggregate amounts -----------------------------------------
        known_amounts = [s.amount_due for s in open_sessions if s.amount_due is not None]
        if known_amounts:
            amount = round(sum(known_amounts), 2)
            currency = next(
                s.currency for s in open_sessions if s.amount_due is not None
            )
        else:
            amount = None
            currency = open_sessions[0].currency if open_sessions else None

        attrs: dict[str, Any] = {
            "provider": self.provider.provider_id,
            "vehicle": vehicle.name,
            "license_plate": vehicle.plate,
            "last_success": now.isoformat(),
        }
        if open_sessions:
            attrs.update(_public_fields(open_sessions[0]))
            attrs["all_open_sessions"] = [_public_fields(s) for s in open_sessions]

        return CoordinatorResult(
            plate=vehicle.plate,
            vehicle_name=vehicle.name,
            open_sessions=open_sessions,
            open_count=len(open_sessions),
            open_amount=amount,
            currency=currency,
            last_success=now,
            error=None,
            attributes=attrs,
        )


def _public_fields(session: ParkingSession) -> dict[str, Any]:
    """Session fields for events/attributes, without raw API payload."""
    return {
        "session_id": session.session_id,
        "location": session.location,
        "started_at": session.started_at.isoformat() if session.started_at else None,
        "ended_at": session.ended_at.isoformat() if session.ended_at else None,
        "duration_seconds": session.duration_seconds,
        "amount_due": session.amount_due,
        "currency": session.currency,
        "payment_deadline": (
            session.payment_deadline.isoformat()
            if session.payment_deadline
            else None
        ),
        "status": session.status.value,
        "payment_url": session.payment_url,
    }


def vehicles_from_options(options: dict[str, Any]) -> list[VehicleConfig]:
    """Parse the vehicle list from entry options."""
    result: list[VehicleConfig] = []
    for vehicle in options.get(VEHICLES, []):
        name = str(vehicle.get(VEHICLE_NAME, "")).strip()
        plate = str(vehicle.get(VEHICLE_PLATE, "")).strip()
        if plate:
            result.append(VehicleConfig(name=name or plate, plate=plate))
    return result


def scan_interval_from_options(options: dict[str, Any]) -> int:
    """Read the scan interval (minutes) from entry options."""
    try:
        value = int(options.get(SCAN_INTERVAL_MIN, 0))
    except (TypeError, ValueError):
        value = 0
    return value if value > 0 else DEFAULT_SCAN_INTERVAL_MIN
