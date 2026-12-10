"""Tests for the coordinator: events, error isolation, aggregation."""

from __future__ import annotations

import pytest

from homeassistant.exceptions import ConfigEntryAuthFailed
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
)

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
    vehicles_from_entry,
)
from custom_components.parking_payment_monitor.models import SessionStatus
from custom_components.parking_payment_monitor.providers.mock import MockProvider


@pytest.fixture
def coordinator(hass):
    MockProvider.reset()
    return ParkingCoordinator(
        hass,
        {"mock": MockProvider({"api_key": "k"})},
        [VehicleConfig("sub1", "Kombi", "HH-AB123")],
        30,
    )


K = ("sub1", "mock")


async def _refresh(coord):
    await coord._async_update_data()


async def test_no_open_sessions(coordinator) -> None:
    result = await coordinator._async_update_data()
    assert result[K].open_count == 0
    assert result[K].open_amount is None
    assert result[K].error is None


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

    coordinator.providers = {"mock": Failing({"api_key": "k"})}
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

    coordinator.providers = {"mock": Partial({"api_key": "k"})}
    coordinator.vehicles = [
        VehicleConfig("sub1", "Kombi", "HH-AB123"),
        VehicleConfig("sub2", "Cabrio", "OK-1"),
    ]
    result = await coordinator._async_update_data()
    assert result[K].error == "boom"
    assert result[K].open_count is None
    assert result[("sub2", "mock")].open_count == 1
    assert result[("sub2", "mock")].error is None


async def test_partial_failure_isolation(hass) -> None:
    """One failing vehicle doesn't fail the others' results."""
    MockProvider.reset()

    class Partial(MockProvider):
        async def get_open_sessions(self, license_plate: str):
            if license_plate == "BROKEN":
                raise RuntimeError("nope")
            return [MockProvider.make_session(license_plate)]

    coord = ParkingCoordinator(
        hass,
        {"mock": Partial({})},
        [
            VehicleConfig("sub1", "Kombi", "HH-AB123"),
            VehicleConfig("sub2", "Kaputt", "BROKEN"),
        ],
        30,
    )
    result = await coord._async_update_data()
    assert result[K].open_count == 1
    assert result[K].error is None
    assert result[("sub2", "mock")].open_count is None
    assert result[("sub2", "mock")].error == "nope"


async def test_all_failed_raises_update_failed(hass) -> None:
    from homeassistant.helpers.update_coordinator import UpdateFailed

    class Failing(MockProvider):
        async def get_open_sessions(self, license_plate: str):
            raise RuntimeError("down")

    coord = ParkingCoordinator(
        hass, {"mock": Failing({})}, [VehicleConfig("sub1", "Kombi", "HH-AB123")], 30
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
    coord = ParkingCoordinator(
        hass,
        {"mock": MockProvider({})},
        [VehicleConfig("s1", "Kombi", "AA-1"), VehicleConfig("s2", "Cabrio", "BB-2")],
        30,
    )
    result = await coord._async_update_data()
    assert result[("s1", "mock")].open_count == 1
    assert result[("s1", "mock")].open_amount == 10.0
    assert result[("s2", "mock")].open_count == 2
    assert result[("s2", "mock")].open_amount == 6.0
    assert result[("s2", "mock")].currency == "EUR"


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
    assert result[K].open_count == 0


async def test_coordinator_interval_mapping(hass) -> None:
    """The configured interval maps to the coordinator update interval."""
    from datetime import timedelta

    coord = ParkingCoordinator(hass, {"mock": MockProvider({})}, [], 45)
    assert coord.update_interval == timedelta(minutes=45)
    # options flow changes trigger a full entry reload, so a new
    # coordinator is created with the new interval.
    coord2 = ParkingCoordinator(hass, {"mock": MockProvider({})}, [])
    assert coord2.update_interval == timedelta(minutes=30)


def test_vehicles_from_entry() -> None:
    from homeassistant.config_entries import ConfigSubentryData

    entry = MockConfigEntry(
        domain="parking_payment_monitor",
        subentries_data=[
            ConfigSubentryData(
                data={"name": " Kombi ", "plate": "HH-1"},
                subentry_type="vehicle",
                title="Kombi",
                unique_id=None,
                subentry_id="a",
            ),
            ConfigSubentryData(
                data={"name": "", "plate": "B-2"},
                subentry_type="vehicle",
                title="x",
                unique_id=None,
                subentry_id="b",
            ),
            ConfigSubentryData(
                data={"name": "NoPlate"},
                subentry_type="vehicle",
                title="y",
                unique_id=None,
                subentry_id="c",
            ),
            ConfigSubentryData(
                data={"name": "Other", "plate": "X-9"},
                subentry_type="other",
                title="z",
                unique_id=None,
                subentry_id="d",
            ),
        ],
    )
    vehicles = vehicles_from_entry(entry)
    assert [(v.subentry_id, v.name, v.plate) for v in vehicles] == [
        ("a", "Kombi", "HH-1"),
        ("b", "B-2", "B-2"),
    ]


async def test_no_vehicles_is_not_a_failure(hass) -> None:
    coord = ParkingCoordinator(hass, {"mock": MockProvider({})}, [], 30)
    assert await coord._async_update_data() == {}


async def test_no_providers_is_not_a_failure(hass) -> None:
    coord = ParkingCoordinator(
        hass, {}, [VehicleConfig("s1", "Kombi", "HH-AB123")], 30
    )
    assert await coord._async_update_data() == {}


async def test_auth_error_is_isolated_per_pair(hass) -> None:
    MockProvider.reset()
    MockProvider.set_error("HH-AB123", ConfigEntryAuthFailed("bad"))
    coord = ParkingCoordinator(
        hass,
        {"mock": MockProvider({})},
        [
            VehicleConfig("s1", "Kombi", "HH-AB123"),
            VehicleConfig("s2", "Cabrio", "B-KL567"),
        ],
        30,
    )
    result = await coord._async_update_data()
    assert result[("s1", "mock")].error is not None
    assert result[("s1", "mock")].open_count is None
    assert result[("s2", "mock")].open_count == 0


async def test_all_pairs_failing_raises(hass) -> None:
    from homeassistant.helpers.update_coordinator import UpdateFailed

    MockProvider.reset()
    MockProvider.set_error("HH-AB123", RuntimeError("x"))
    MockProvider.set_error("B-KL567", ConfigEntryAuthFailed("y"))
    coord = ParkingCoordinator(
        hass,
        {"mock": MockProvider({})},
        [
            VehicleConfig("s1", "Kombi", "HH-AB123"),
            VehicleConfig("s2", "Cabrio", "B-KL567"),
        ],
        30,
    )
    with pytest.raises(UpdateFailed):
        await coord._async_update_data()


async def test_multiple_providers_per_vehicle(hass) -> None:
    MockProvider.reset()
    MockProvider.set_sessions("HH-AB123", [MockProvider.make_session("HH-AB123")])
    coord = ParkingCoordinator(
        hass,
        {"mock": MockProvider({}), "mock2": MockProvider({})},
        [VehicleConfig("s1", "Kombi", "HH-AB123")],
        30,
    )
    result = await coord._async_update_data()
    assert set(result) == {("s1", "mock"), ("s1", "mock2")}
    for key, res in result.items():
        assert res.subentry_id == "s1"
        assert res.provider_id == key[1]
    coord.data = result
    assert [r.provider_id for r in coord.results_for_vehicle("s1")] == [
        "mock",
        "mock2",
    ]
    assert coord.results_for_vehicle("nope") == []
    assert len(coord.all_results()) == 2


async def test_malformed_session_fails_only_its_own_pair(hass) -> None:
    """A session whose processing raises must not fail the whole cycle."""
    from datetime import datetime, timedelta

    class BadProvider(MockProvider):
        async def get_open_sessions(self, plate):
            session = MockProvider.make_session(plate)
            # naive datetime: comparing with the aware "now" raises
            session.payment_deadline = datetime(2030, 1, 1) + timedelta(hours=1)
            return [session]

    MockProvider.reset()
    errors = async_capture_events(hass, EVENT_UPDATE_ERROR)
    coord = ParkingCoordinator(
        hass,
        {"mock": MockProvider({}), "bad": BadProvider({})},
        [VehicleConfig("s1", "Kombi", "HH-AB123")],
        30,
    )
    result = await coord._async_update_data()
    assert result[("s1", "mock")].error is None
    assert result[("s1", "bad")].error is not None
    assert result[("s1", "bad")].open_count is None
    await hass.async_block_till_done()
    assert [e.data["provider"] for e in errors] == ["bad"]


async def test_all_results_without_data(hass) -> None:
    coord = ParkingCoordinator(hass, {"mock": MockProvider({})}, [], 30)
    assert coord.all_results() == []


async def test_plate_change_no_paid_event(hass) -> None:
    MockProvider.reset()
    paid_events = async_capture_events(hass, EVENT_SESSION_PAID)
    coord = ParkingCoordinator(
        hass,
        {"mock": MockProvider({})},
        [VehicleConfig("s1", "Kombi", "HH-AB123")],
        30,
    )
    MockProvider.set_sessions("HH-AB123", [MockProvider.make_session("HH-AB123")])
    await coord._async_update_data()

    coord.vehicles = [VehicleConfig("s1", "Kombi", "HH-ZZ1")]
    MockProvider.set_sessions("HH-ZZ1", [MockProvider.make_session("HH-ZZ1")])
    await coord._async_update_data()
    assert paid_events == []


def test_scan_interval_defaults() -> None:
    assert scan_interval_from_options({}) == 30
    assert scan_interval_from_options({"scan_interval": 15}) == 15
    assert scan_interval_from_options({"scan_interval": "bad"}) == 30
