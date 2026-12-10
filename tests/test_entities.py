"""Tests for the platform entities: per pair, per vehicle total, hub."""

from __future__ import annotations

import aiohttp
from homeassistant.const import EntityCategory
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.parking_payment_monitor.const import (
    AGGREGATE_SENSORS,
    DOMAIN,
)
from custom_components.parking_payment_monitor.providers.mock import MockProvider

from conftest import FAIR_PARKEN_SEARCH_URL, make_entry

PAIR_OPEN = "binary_sensor.kombi_mock_parken_offen"
PAIR_COUNT = "sensor.kombi_mock_parken_anzahl"
PAIR_AMOUNT = "sensor.kombi_mock_parken_betrag"
FAIR_OPEN = "binary_sensor.kombi_fair_parken_offen"
TOTAL_OPEN = "binary_sensor.kombi_offen"
TOTAL_COUNT = "sensor.kombi_anzahl"
TOTAL_AMOUNT = "sensor.kombi_betrag"
HUB_OPEN = "binary_sensor.parking_payment_monitor_gesamt_offen"
HUB_COUNT = "sensor.parking_payment_monitor_gesamt_anzahl"
HUB_AMOUNT = "sensor.parking_payment_monitor_gesamt_betrag"
TOTAL_ERROR = "sensor.kombi_fehler"
HUB_ERROR = "sensor.parking_payment_monitor_gesamt_fehler"


def sub_id(entry, title: str) -> str:
    return next(s.subentry_id for s in entry.subentries.values() if s.title == title)


async def setup(hass, entry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def refresh(hass, entry) -> None:
    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()


def fair_parken_fails(mocker) -> None:
    mocker.clear_requests()
    mocker.post(FAIR_PARKEN_SEARCH_URL, exc=aiohttp.ClientError("connection refused"))


async def test_vehicle_device_and_entity_ids(hass) -> None:
    entry = make_entry()
    await setup(hass, entry)
    assert hass.states.get(PAIR_OPEN).state == "off"
    assert hass.states.get(PAIR_COUNT).state == "0"
    # mock reports no amount without open sessions
    assert hass.states.get(PAIR_AMOUNT).state == "unknown"
    assert hass.states.get(TOTAL_OPEN).state == "off"
    assert hass.states.get(TOTAL_COUNT).state == "0"
    assert hass.states.get(TOTAL_AMOUNT).state == "0"
    assert hass.states.get(HUB_OPEN).state == "off"
    assert hass.states.get(HUB_COUNT).state == "0"

    sid = sub_id(entry, "Kombi")
    dev_reg = dr.async_get(hass)
    dev = dev_reg.async_get_device({(DOMAIN, sid)})
    assert dev.name == "Kombi" and dev.model == "HH-AB123"
    assert sid in dev.config_entries_subentries[entry.entry_id]
    hub = dev_reg.async_get_device({(DOMAIN, entry.entry_id)})
    assert hub.name == "Parking Payment Monitor"

    ent_reg = er.async_get(hass)
    assert ent_reg.async_get(PAIR_OPEN).unique_id == f"{sid}_mock_offen"
    assert ent_reg.async_get(TOTAL_COUNT).unique_id == f"{sid}_anzahl"
    assert ent_reg.async_get(HUB_AMOUNT).unique_id == "gesamt_betrag"
    assert ent_reg.async_get(PAIR_OPEN).device_id == dev.id
    assert ent_reg.async_get(HUB_OPEN).device_id == hub.id


async def test_pair_entities_track_open_session(hass) -> None:
    entry = make_entry()
    await setup(hass, entry)
    MockProvider.set_sessions(
        "HH-AB123", [MockProvider.make_session("HH-AB123", amount_due=12.5)]
    )
    await refresh(hass, entry)

    binary = hass.states.get(PAIR_OPEN)
    assert binary.state == "on"
    attrs = binary.attributes
    assert attrs["license_plate"] == "HH-AB123"
    assert attrs["session_id"] == "mock-1"
    assert attrs["payment_url"] == "https://mock.example/pay/mock-1"
    assert attrs["location"] == "Mock Parkhaus"
    assert attrs["amount_due"] == 12.5
    assert "started_at" in attrs
    assert "payment_deadline" in attrs
    assert "last_success" in attrs

    assert hass.states.get(PAIR_COUNT).state == "1"
    amount = hass.states.get(PAIR_AMOUNT)
    assert amount.state == "12.5"
    assert amount.attributes["unit_of_measurement"] == "EUR"

    total = hass.states.get(TOTAL_OPEN)
    assert total.state == "on"
    assert total.attributes["failed_providers"] == []
    assert total.attributes["license_plate"] == "HH-AB123"
    assert hass.states.get(TOTAL_COUNT).state == "1"
    total_amount = hass.states.get(TOTAL_AMOUNT)
    assert total_amount.state == "12.5"
    assert total_amount.attributes["unit_of_measurement"] == "EUR"


async def test_entities_unavailable_when_all_pairs_fail(hass) -> None:
    """Coordinator failure -> unavailable, never 'no open parking'."""
    entry = make_entry()
    await setup(hass, entry)
    MockProvider.set_error("HH-AB123", RuntimeError("api down"))
    await refresh(hass, entry)

    for entity_id in (
        PAIR_OPEN, PAIR_COUNT, PAIR_AMOUNT,
        TOTAL_OPEN, TOTAL_COUNT, TOTAL_AMOUNT,
        HUB_OPEN, HUB_COUNT, HUB_AMOUNT,
    ):
        assert hass.states.get(entity_id).state == "unavailable", entity_id


async def test_pair_unavailable_on_pair_error(hass) -> None:
    """One failing vehicle makes only its own pair entities unavailable."""
    entry = make_entry(vehicles=[("Kombi", "HH-AB123"), ("Cabrio", "B-KL567")])
    await setup(hass, entry)
    MockProvider.set_error("HH-AB123", RuntimeError("api down"))
    await refresh(hass, entry)

    assert hass.states.get(PAIR_OPEN).state == "unavailable"
    assert hass.states.get(PAIR_COUNT).state == "unavailable"
    assert hass.states.get(PAIR_AMOUNT).state == "unavailable"
    assert hass.states.get("binary_sensor.cabrio_mock_parken_offen").state == "off"
    assert hass.states.get("binary_sensor.cabrio_offen").state == "off"
    # Hub: nothing open but one pair failed -> unknown -> unavailable
    hub = hass.states.get(HUB_OPEN)
    assert hub.state == "unavailable"
    assert hass.states.get(HUB_COUNT).state == "unavailable"


async def test_vehicle_total_open_wins_over_error(hass, fair_parken_http) -> None:
    entry = make_entry(providers=["mock", "fair_parken"])
    await setup(hass, entry)
    MockProvider.set_sessions(
        "HH-AB123", [MockProvider.make_session("HH-AB123", amount_due=4.0)]
    )
    fair_parken_fails(fair_parken_http)
    await refresh(hass, entry)

    total = hass.states.get(TOTAL_OPEN)
    assert total.state == "on"
    assert total.attributes["failed_providers"] == ["FAIR PARKEN"]
    assert hass.states.get(TOTAL_COUNT).state == "unavailable"
    assert hass.states.get(TOTAL_AMOUNT).state == "unavailable"
    assert hass.states.get(FAIR_OPEN).state == "unavailable"
    assert hass.states.get(PAIR_OPEN).state == "on"
    hub = hass.states.get(HUB_OPEN)
    assert hub.state == "on"
    assert hub.attributes["failed"] == ["Kombi / FAIR PARKEN"]


async def test_vehicle_total_unavailable_when_nothing_open_and_error(
    hass, fair_parken_http
) -> None:
    entry = make_entry(providers=["mock", "fair_parken"])
    await setup(hass, entry)
    fair_parken_fails(fair_parken_http)
    await refresh(hass, entry)

    assert hass.states.get(PAIR_OPEN).state == "off"
    assert hass.states.get(TOTAL_OPEN).state == "unavailable"
    assert hass.states.get(TOTAL_COUNT).state == "unavailable"
    assert hass.states.get(TOTAL_AMOUNT).state == "unavailable"


async def test_vehicle_total_amount_unknown_when_open_amount_unknown(hass) -> None:
    entry = make_entry()
    await setup(hass, entry)
    MockProvider.set_sessions(
        "HH-AB123", [MockProvider.make_session("HH-AB123", amount_due=None)]
    )
    await refresh(hass, entry)

    assert hass.states.get(TOTAL_OPEN).state == "on"
    assert hass.states.get(TOTAL_COUNT).state == "1"
    assert hass.states.get(TOTAL_AMOUNT).state == "unknown"


async def test_reconfigure_plate_keeps_unique_ids(hass) -> None:
    entry = make_entry()
    await setup(hass, entry)
    ent_reg = er.async_get(hass)
    before = ent_reg.async_get(PAIR_OPEN).unique_id
    sid = sub_id(entry, "Kombi")

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "vehicle"),
        context={"source": "reconfigure", "subentry_id": sid},
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Kombi", "plate": "HH-ZZ1"}
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()

    assert ent_reg.async_get(PAIR_OPEN).unique_id == before
    assert hass.states.get(PAIR_OPEN).attributes["license_plate"] == "HH-ZZ1"
    dev = dr.async_get(hass).async_get_device({(DOMAIN, sid)})
    assert dev.model == "HH-ZZ1"


async def test_hub_aggregates_and_toggle(hass) -> None:
    entry = make_entry(vehicles=[("Kombi", "HH-AB123"), ("Cabrio", "B-KL567")])
    await setup(hass, entry)
    MockProvider.set_sessions(
        "HH-AB123", [MockProvider.make_session("HH-AB123", "a1", amount_due=5.0)]
    )
    MockProvider.set_sessions(
        "B-KL567", [MockProvider.make_session("B-KL567", "b1", amount_due=7.5)]
    )
    await refresh(hass, entry)

    assert hass.states.get(HUB_OPEN).state == "on"
    assert hass.states.get(HUB_OPEN).attributes["failed"] == []
    assert hass.states.get(HUB_COUNT).state == "2"
    amount = hass.states.get(HUB_AMOUNT)
    assert amount.state == "12.5"
    assert amount.attributes["unit_of_measurement"] == "EUR"

    hass.config_entries.async_update_entry(
        entry, options={**entry.options, AGGREGATE_SENSORS: False}
    )
    await hass.async_block_till_done()

    ent_reg = er.async_get(hass)
    for entity_id in (HUB_OPEN, HUB_COUNT, HUB_AMOUNT):
        assert hass.states.get(entity_id) is None
        assert ent_reg.async_get(entity_id) is None
    assert hass.states.get(TOTAL_OPEN).state == "on"


async def test_manual_refresh_service(hass) -> None:
    """The standard homeassistant.update_entity service refreshes."""
    assert await async_setup_component(hass, "homeassistant", {})
    entry = make_entry()
    await setup(hass, entry)
    MockProvider.set_sessions(
        "HH-AB123", [MockProvider.make_session("HH-AB123", amount_due=3.0)]
    )
    await hass.services.async_call(
        "homeassistant", "update_entity", {"entity_id": PAIR_OPEN}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get(PAIR_OPEN).state == "on"
    assert hass.states.get(TOTAL_OPEN).state == "on"


async def test_totals_unavailable_without_usable_provider(hass, caplog) -> None:
    """Nothing queried must never read as 'nothing open'."""
    entry = make_entry(providers=["does_not_exist"])
    await setup(hass, entry)

    for entity_id in (TOTAL_OPEN, TOTAL_COUNT, TOTAL_AMOUNT, HUB_OPEN, HUB_COUNT):
        assert hass.states.get(entity_id).state == "unavailable", entity_id


async def test_unknown_provider_counts_as_failed_in_totals(hass) -> None:
    """An enabled provider that cannot be created was never queried."""
    entry = make_entry(providers=["mock", "does_not_exist"])
    await setup(hass, entry)

    assert hass.states.get(PAIR_OPEN).state == "off"
    total = hass.states.get(TOTAL_OPEN)
    assert total.state == "unavailable"
    assert hass.states.get(TOTAL_COUNT).state == "unavailable"
    assert hass.states.get(TOTAL_AMOUNT).state == "unavailable"
    assert hass.states.get(HUB_OPEN).state == "unavailable"
    assert hass.states.get(HUB_COUNT).state == "unavailable"

    # Open wins; the failed part is named (attributes are only exposed
    # while the entity is available).
    MockProvider.set_sessions(
        "HH-AB123", [MockProvider.make_session("HH-AB123", amount_due=2.0)]
    )
    await refresh(hass, entry)
    total = hass.states.get(TOTAL_OPEN)
    assert total.state == "on"
    assert total.attributes["failed_providers"] == ["does_not_exist"]
    hub = hass.states.get(HUB_OPEN)
    assert hub.state == "on"
    assert hub.attributes["failed"] == ["Kombi / does_not_exist"]
    assert hass.states.get(TOTAL_COUNT).state == "unavailable"


async def test_error_sensors_all_ok(hass) -> None:
    entry = make_entry()
    await setup(hass, entry)
    vehicle = hass.states.get(TOTAL_ERROR)
    assert vehicle.state == "0"
    assert vehicle.attributes["failed_providers"] == []
    hub = hass.states.get(HUB_ERROR)
    assert hub.state == "0"
    assert hub.attributes["failed"] == []
    ent_reg = er.async_get(hass)
    sid = sub_id(entry, "Kombi")
    assert ent_reg.async_get(TOTAL_ERROR).unique_id == f"{sid}_fehler"
    assert ent_reg.async_get(HUB_ERROR).unique_id == "gesamt_fehler"
    assert ent_reg.async_get(TOTAL_ERROR).entity_category is EntityCategory.DIAGNOSTIC


async def test_error_sensor_explains_unavailable_total(hass, fair_parken_http) -> None:
    entry = make_entry(providers=["mock", "fair_parken"])
    await setup(hass, entry)
    fair_parken_fails(fair_parken_http)
    await refresh(hass, entry)

    assert hass.states.get(TOTAL_OPEN).state == "unavailable"
    vehicle = hass.states.get(TOTAL_ERROR)
    assert vehicle.state == "1"
    assert vehicle.attributes["failed_providers"] == ["FAIR PARKEN"]
    assert "connection refused" in vehicle.attributes["errors"]["FAIR PARKEN"]
    hub = hass.states.get(HUB_ERROR)
    assert hub.state == "1"
    assert hub.attributes["failed"] == ["Kombi / FAIR PARKEN"]


async def test_error_sensors_available_on_coordinator_failure(hass) -> None:
    entry = make_entry()
    await setup(hass, entry)
    MockProvider.set_error("HH-AB123", RuntimeError("api down"))
    await refresh(hass, entry)

    assert hass.states.get(TOTAL_COUNT).state == "unavailable"
    vehicle = hass.states.get(TOTAL_ERROR)
    assert vehicle.state == "1"
    assert vehicle.attributes["failed_providers"] == ["Mock Parken"]
    assert "all 1 vehicle/provider pair" in vehicle.attributes["errors"]["Mock Parken"]
    hub = hass.states.get(HUB_ERROR)
    assert hub.state == "1"
    assert hub.attributes["failed"] == ["Kombi / Mock Parken"]


async def test_entities_carry_subentry_id(hass) -> None:
    entry = make_entry()
    await setup(hass, entry)
    ent_reg = er.async_get(hass)
    sid = sub_id(entry, "Kombi")
    for entity_id in (
        PAIR_OPEN, PAIR_COUNT, PAIR_AMOUNT,
        TOTAL_OPEN, TOTAL_COUNT, TOTAL_AMOUNT, TOTAL_ERROR,
    ):
        assert ent_reg.async_get(entity_id).config_subentry_id == sid, entity_id
    for entity_id in (HUB_OPEN, HUB_COUNT, HUB_AMOUNT, HUB_ERROR):
        assert ent_reg.async_get(entity_id).config_subentry_id is None, entity_id
