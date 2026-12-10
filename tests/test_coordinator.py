"""Tests for the coordinator: events, error isolation, aggregation."""

from __future__ import annotations

import pytest

from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.parking_payment_monitor.const import (
    EVENT_OPEN_SESSION_DETECTED,
    EVENT_PAYMENT_DEADLINE_APPROACHING,
    EVENT_SESSION_PAID,
    EVENT_UPDATE_ERROR,
)
from custom_components.parking_payment_monitor.coordinator import (
    ParkingCoordinator,
    VehicleConfig,
    scan_interval_from_options,
    vehicles_from_options,
)
from custom_components.parking_payment_monitor.models import SessionStatus
from custom_components.parking_payment_monitor.providers.mock import MockProvider


@pytest.fixture
def coordinator(hass):
    MockProvider.reset()
    provider = MockProvider({"api_key": "k"})
    return ParkingCoordinator(
        hass, provider, [VehicleConfig("Kombi", "HH-AB123")], 30
    )


async def _refresh(coord):
    await coord._async_update_data()


async def test_no_open_sessions(coordinator) -> None:
    result = await coordinator._async_update_data()
    assert result["HH-AB123"].open_count == 0
    assert result["HH-AB123"].open_amount is None
    assert result["HH-AB123"].error is None


async def test_open_session_events(coordinator, hass) -> None:
    events = async_capture_events(hass, EVENT_OPEN_SESSION_DETECTED)
    session = MockProvider.make_session("HH-AB123", amount_due=12.5)
    MockProvider.set_sessions("HH-AB123", [session])

    await _refresh(coordinator)
    assert len(events) == 1
    assert events[0].data["session_id"] == "mock-1"
    assert events[0].data["amount_due"] == 12.5

    # Second poll: no duplicate notification.
    await _refresh(coordinator)
    assert len(events) == 1


async def test_paid_event(coordinator, hass) -> None:
    paid_events = async_capture_events(hass, EVENT_SESSION_PAID)
    open_events = async_capture_events(hass, EVENT_OPEN_SESSION_DETECTED)
    MockProvider.set_sessions("HH-AB123", [MockProvider.make_session("HH-AB123")])
    await _refresh(coordinator)
    assert len(open_events) == 1

    # Session disappears -> paid event, no new-open event.
    MockProvider.set_sessions("HH-AB123", [])
    await _refresh(coordinator)
    assert len(paid_events) == 1
    assert paid_events[0].data["session_id"] == "mock-1"
    # And re-detection only after it reappears.
    MockProvider.set_sessions("HH-AB123", [MockProvider.make_session("HH-AB123")])
    await _refresh(coordinator)
    assert len(open_events) == 2
    assert len(paid_events) == 1


async def test_error_never_looks_like_no_open_sessions(coordinator, hass) -> None:
    """A provider failure must not surface as 'no open parking'."""
    from homeassistant.helpers.update_coordinator import UpdateFailed

    error_events = async_capture_events(hass, EVENT_UPDATE_ERROR)

    class Failing(MockProvider):
        async def get_open_sessions(self, license_plate: str):
            raise RuntimeError("boom")

    coordinator.provider = Failing({"api_key": "k"})
    # Single vehicle failing -> whole cycle failed (UpdateFailed),
    # with an error event fired for diagnostics.
    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()
    assert len(error_events) == 1
    assert error_events[0].data["error"] == "boom"

    # With a healthy vehicle added, the failing plate stays isolated
    # (open_count=None) while the other still reports correctly.
    class Partial(Failing):
        async def get_open_sessions(self, license_plate: str):
            if license_plate == "OK-1":
                return [MockProvider.make_session("OK-1")]
            raise RuntimeError("boom")

    coordinator.provider = Partial({"api_key": "k"})
    coordinator.vehicles = [
        VehicleConfig("Kombi", "HH-AB123"),
        VehicleConfig("Cabrio", "OK-1"),
    ]
    result = await coordinator._async_update_data()
    assert result["HH-AB123"].error == "boom"
    assert result["HH-AB123"].open_count is None
    assert result["OK-1"].open_count == 1
    assert result["OK-1"].error is None


async def test_partial_failure_isolation(hass) -> None:
    """One failing vehicle doesn't fail the others' results."""
    MockProvider.reset()

    class Partial(MockProvider):
        async def get_open_sessions(self, license_plate: str):
            if license_plate == "BROKEN":
                raise RuntimeError("nope")
            return [MockProvider.make_session(license_plate)]

    provider = Partial({})
    coord = ParkingCoordinator(
        hass,
        provider,
        [VehicleConfig("Kombi", "HH-AB123"), VehicleConfig("Kaputt", "BROKEN")],
        30,
    )
    result = await coord._async_update_data()
    assert result["HH-AB123"].open_count == 1
    assert result["HH-AB123"].error is None
    assert result["BROKEN"].open_count is None
    assert result["BROKEN"].error == "nope"


async def test_all_failed_raises_update_failed(hass) -> None:
    from homeassistant.helpers.update_coordinator import UpdateFailed

    class Failing(MockProvider):
        async def get_open_sessions(self, license_plate: str):
            raise RuntimeError("down")

    coord = ParkingCoordinator(
        hass, Failing({}), [VehicleConfig("Kombi", "HH-AB123")], 30
    )
    with pytest.raises(UpdateFailed):
        await coord._async_update_data()


async def test_multiple_vehicles_and_amounts(hass) -> None:
    MockProvider.reset()
    MockProvider.set_sessions(
        "AA-1", [MockProvider.make_session("AA-1", "s1", amount_due=10.0)]
    )
    MockProvider.set_sessions(
        "BB-2",
        [
            MockProvider.make_session("BB-2", "s2", amount_due=2.5),
            MockProvider.make_session("BB-2", "s3", amount_due=3.5),
        ],
    )
    provider = MockProvider({})
    coord = ParkingCoordinator(
        hass,
        provider,
        [VehicleConfig("Kombi", "AA-1"), VehicleConfig("Cabrio", "BB-2")],
        30,
    )
    result = await coord._async_update_data()
    assert result["AA-1"].open_count == 1
    assert result["AA-1"].open_amount == 10.0
    assert result["BB-2"].open_count == 2
    assert result["BB-2"].open_amount == 6.0
    assert result["BB-2"].currency == "EUR"


async def test_deadline_approaching_event(coordinator, hass) -> None:
    events = async_capture_events(hass, EVENT_PAYMENT_DEADLINE_APPROACHING)
    MockProvider.set_sessions(
        "HH-AB123",
        [MockProvider.make_session("HH-AB123", hours_until_deadline=3)],
    )
    await _refresh(coordinator)
    assert len(events) == 1
    # Warned once per session, not per poll.
    await _refresh(coordinator)
    assert len(events) == 1


async def test_deadline_far_no_event(coordinator, hass) -> None:
    events = async_capture_events(hass, EVENT_PAYMENT_DEADLINE_APPROACHING)
    MockProvider.set_sessions(
        "HH-AB123",
        [MockProvider.make_session("HH-AB123", hours_until_deadline=48)],
    )
    await _refresh(coordinator)
    assert events == []


async def test_paid_status_not_open(coordinator) -> None:
    MockProvider.set_sessions(
        "HH-AB123",
        [MockProvider.make_session("HH-AB123", status=SessionStatus.PAID)],
    )
    result = await coordinator._async_update_data()
    assert result["HH-AB123"].open_count == 0


async def test_coordinator_interval_mapping(hass) -> None:
    """The configured interval maps to the coordinator update interval."""
    from datetime import timedelta

    coord = ParkingCoordinator(hass, MockProvider({}), [], 45)
    assert coord.update_interval == timedelta(minutes=45)
    # options flow changes trigger a full entry reload, so a new
    # coordinator is created with the new interval.
    coord2 = ParkingCoordinator(hass, MockProvider({}), [])
    assert coord2.update_interval == timedelta(minutes=30)


def test_vehicles_from_options() -> None:
    vehicles = vehicles_from_options(
        {"vehicles": [{"name": "Kombi", "plate": "HH-1"}, {"plate": "B-2"}]}
    )
    assert [(v.name, v.plate) for v in vehicles] == [("Kombi", "HH-1"), ("B-2", "B-2")]


def test_scan_interval_defaults() -> None:
    assert scan_interval_from_options({}) == 30
    assert scan_interval_from_options({"scan_interval": 15}) == 15
    assert scan_interval_from_options({"scan_interval": "bad"}) == 30
