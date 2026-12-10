"""Data update coordinator for the Parking Payment Monitor.

One coordinator per hub config entry: every enabled provider is queried
for every vehicle (vehicles are config subentries). The coordinator is
fully provider-agnostic: it talks only to the ParkingProvider interface
and the unified ParkingSession model.
"""

from __future__ import annotations

import asyncio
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
    SUBENTRY_TYPE_VEHICLE,
    VEHICLE_NAME,
    VEHICLE_PLATE,
)
from .models import ParkingSession, VehicleConfig
from .providers.base import ParkingProvider

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

_LOGGER = logging.getLogger(__name__)

PairKey = tuple[str, str]  # (subentry_id, provider_id)


@dataclass(frozen=True)
class CoordinatorResult:
    """Result of the last query cycle for one (vehicle, provider) pair.

    `open_count` and `open_amount` are None when the query FAILED for
    this vehicle - a failed query must never look like "no open
    parking". Entities become unavailable in that case.
    """

    subentry_id: str
    provider_id: str
    plate: str
    vehicle_name: str
    open_sessions: list[ParkingSession] = field(default_factory=list)
    open_count: int | None = None
    open_amount: float | None = None
    currency: str | None = None
    last_success: datetime | None = None
    error: str | None = None
    attributes: dict[str, Any] = field(default_factory=dict)


class ParkingCoordinator(DataUpdateCoordinator[dict[PairKey, CoordinatorResult]]):
    """Coordinates provider queries and event tracking."""

    def __init__(
        self,
        hass: HomeAssistant,
        providers: dict[str, ParkingProvider],
        vehicles: list[VehicleConfig],
        scan_interval_min: int | None = None,
        entry: ConfigEntry | None = None,
    ) -> None:
        """Initialize the coordinator."""
        self.providers = providers
        self.vehicles = vehicles
        # session tracking state; reset on HA restart (documented):
        # after a restart, "new open session" events are re-fired once
        # for still-open sessions, "paid" events are only emitted for
        # sessions that were seen open in the same runtime.
        # Keys: "<subentry_id>:<provider_id>:<session_id>".
        self._seen_sessions: dict[str, datetime] = {}
        self._deadline_warned: set[str] = set()
        interval = scan_interval_min or DEFAULT_SCAN_INTERVAL_MIN
        super().__init__(
            hass,
            _LOGGER,
            name="parking_payment_monitor",
            update_interval=timedelta(minutes=interval),
            config_entry=entry,
        )

    @callback
    def fire_event(self, event_type: str, payload: dict[str, Any]) -> None:
        """Fire an integration event on the HA event bus."""
        self.hass.bus.async_fire(event_type, payload)

    def results_for_vehicle(self, subentry_id: str) -> list[CoordinatorResult]:
        """Results of one vehicle in provider order; missing pairs skipped."""
        if not self.data:
            return []
        return [
            self.data[(subentry_id, provider_id)]
            for provider_id in self.providers
            if (subentry_id, provider_id) in self.data
        ]

    def all_results(self) -> list[CoordinatorResult]:
        """All current results."""
        if not self.data:
            return []
        return list(self.data.values())

    async def _async_update_data(self) -> dict[PairKey, CoordinatorResult]:
        """Query every provider for every vehicle.

        Failures (including auth failures) are captured per pair
        (open_count=None -> entities unavailable) without failing the
        whole cycle; only if there is at least one pair and EVERY pair
        fails, UpdateFailed is raised. Errors never masquerade as
        "no open parking".
        """
        pairs = [
            (vehicle, provider_id, provider)
            for vehicle in self.vehicles
            for provider_id, provider in self.providers.items()
        ]
        if not pairs:
            return {}
        now = dt_now()
        outcomes = await asyncio.gather(
            *(self._query_pair(v, pid, p, now) for v, pid, p in pairs)
        )
        results: dict[PairKey, CoordinatorResult] = {}
        for (vehicle, provider_id, _), result in zip(pairs, outcomes):
            results[(vehicle.subentry_id, provider_id)] = result
        if all(r.error is not None for r in results.values()):
            raise UpdateFailed(
                f"Provider query failed for all {len(results)} vehicle/provider pair(s)"
            )
        return results

    async def _query_pair(
        self,
        vehicle: VehicleConfig,
        provider_id: str,
        provider: ParkingProvider,
        now: datetime,
    ) -> CoordinatorResult:
        """Query one pair; never raises."""
        try:
            sessions = await provider.get_open_sessions(vehicle.plate)
        except Exception as err:  # noqa: BLE001 - provider isolation
            _LOGGER.warning(
                "Provider %s failed for plate %s: %s",
                provider_id,
                vehicle.plate,
                err,
            )
            self._emit_update_error(vehicle, provider_id, err)
            return self._error_result(vehicle, provider_id, err)
        return self._process_success(vehicle, provider_id, sessions, now)

    def _previous(self, vehicle: VehicleConfig, provider_id: str) -> CoordinatorResult | None:
        if self.data is None:
            return None
        return self.data.get((vehicle.subentry_id, provider_id))

    def _error_result(
        self, vehicle: VehicleConfig, provider_id: str, err: Exception
    ) -> CoordinatorResult:
        previous = self._previous(vehicle, provider_id)
        return CoordinatorResult(
            subentry_id=vehicle.subentry_id,
            provider_id=provider_id,
            plate=vehicle.plate,
            vehicle_name=vehicle.name,
            open_sessions=previous.open_sessions if previous else [],
            open_count=None,
            open_amount=None,
            currency=previous.currency if previous else None,
            last_success=previous.last_success if previous else None,
            error=str(err),
            attributes={
                "provider": provider_id,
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

    def _emit_update_error(
        self, vehicle: VehicleConfig, provider_id: str, err: Exception
    ) -> None:
        self.fire_event(
            EVENT_UPDATE_ERROR,
            {
                "provider": provider_id,
                "vehicle": vehicle.name,
                "license_plate": vehicle.plate,
                "error": str(err),
            },
        )

    def _process_success(
        self,
        vehicle: VehicleConfig,
        provider_id: str,
        sessions: list[ParkingSession],
        now: datetime,
    ) -> CoordinatorResult:
        """Build a successful result and fire state-transition events."""
        open_sessions = [s for s in sessions if s.is_open]
        open_ids = {s.session_id for s in open_sessions}
        prefix = f"{vehicle.subentry_id}:{provider_id}:"
        base_payload = {
            "provider": provider_id,
            "vehicle": vehicle.name,
            "license_plate": vehicle.plate,
        }

        # --- New open session detected --------------------------------
        for session in open_sessions:
            k = prefix + session.session_id
            if k not in self._seen_sessions:
                self._seen_sessions[k] = now
                self.fire_event(
                    EVENT_OPEN_SESSION_DETECTED,
                    {**base_payload, **_public_fields(session)},
                )
            # --- Deadline approaching ---------------------------------
            deadline = session.payment_deadline
            if deadline is not None and k not in self._deadline_warned:
                if deadline - now <= timedelta(hours=DEADLINE_WARNING_HOURS):
                    self._deadline_warned.add(k)
                    self.fire_event(
                        EVENT_PAYMENT_DEADLINE_APPROACHING,
                        {**base_payload, **_public_fields(session)},
                    )

        # --- Session no longer open (paid / closed) -------------------
        current_keys = {prefix + sid for sid in open_ids}
        gone = {k for k in self._seen_sessions if k.startswith(prefix)} - current_keys
        for k in gone:
            session_id = k[len(prefix):]
            first_seen = self._seen_sessions.pop(k, None)
            self._deadline_warned.discard(k)
            if first_seen is None:
                continue
            age = now - first_seen
            if age <= timedelta(seconds=SESSION_PERSISTENCE_TIMEOUT_S):
                self.fire_event(
                    EVENT_SESSION_PAID,
                    {**base_payload, "session_id": session_id},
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
            **base_payload,
            "last_success": now.isoformat(),
        }
        if open_sessions:
            attrs.update(_public_fields(open_sessions[0]))
            attrs["all_open_sessions"] = [_public_fields(s) for s in open_sessions]

        return CoordinatorResult(
            subentry_id=vehicle.subentry_id,
            provider_id=provider_id,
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


def vehicles_from_entry(entry: ConfigEntry) -> list[VehicleConfig]:
    """Build the vehicle list from the entry's vehicle subentries."""
    result: list[VehicleConfig] = []
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_TYPE_VEHICLE:
            continue
        name = str(subentry.data.get(VEHICLE_NAME, "")).strip()
        plate = str(subentry.data.get(VEHICLE_PLATE, "")).strip()
        if plate:
            result.append(
                VehicleConfig(
                    subentry_id=subentry.subentry_id,
                    name=name or plate,
                    plate=plate,
                )
            )
    return result


def scan_interval_from_options(options: dict[str, Any]) -> int:
    """Read the scan interval (minutes) from entry options."""
    try:
        value = int(options.get(SCAN_INTERVAL_MIN, 0))
    except (TypeError, ValueError):
        value = 0
    return value if value > 0 else DEFAULT_SCAN_INTERVAL_MIN
