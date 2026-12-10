"""Tests for hub entry setup, migration guard and orphan cleanup."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.parking_payment_monitor.const import DOMAIN, PROVIDERS
from custom_components.parking_payment_monitor.entity import (
    expected_unique_ids,
    unique_id,
)

from conftest import make_entry


def _sub_id(entry, title: str) -> str:
    return next(s.subentry_id for s in entry.subentries.values() if s.title == title)


async def _setup(hass, entry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _unique_ids(hass, entry) -> set[str]:
    return {
        e.unique_id
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    }


def test_unique_id_joins_non_none_parts() -> None:
    assert unique_id("sub1", "mock", "offen") == "sub1_mock_offen"
    assert unique_id("sub1", None, "anzahl") == "sub1_anzahl"
    assert unique_id(None, None, "gesamt_betrag") == "gesamt_betrag"


def test_expected_unique_ids() -> None:
    entry = make_entry(providers=["mock", "fair_parken"])
    sid = _sub_id(entry, "Kombi")
    expected = {
        *(f"{sid}_{p}_{s}" for p in ("mock", "fair_parken")
          for s in ("offen", "anzahl", "betrag")),
        f"{sid}_offen",
        f"{sid}_anzahl",
        f"{sid}_betrag",
        f"{sid}_fehler",
        "gesamt_offen",
        "gesamt_anzahl",
        "gesamt_betrag",
        "gesamt_fehler",
    }
    assert expected_unique_ids(entry) == expected
    no_agg = make_entry(options={"aggregate_sensors": False})
    assert not any(u.startswith("gesamt_") for u in expected_unique_ids(no_agg))


async def test_setup_without_vehicles(hass) -> None:
    entry = make_entry(vehicles=[])
    await _setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.coordinator.data == {}


async def test_runtime_data(hass) -> None:
    entry = make_entry()
    await _setup(hass, entry)
    runtime = entry.runtime_data
    assert set(runtime.providers) == {"mock"}
    assert runtime.coordinator.providers is runtime.providers
    assert runtime.aggregate is True


async def test_unknown_provider_is_skipped(hass, caplog) -> None:
    entry = make_entry(providers=["mock", "does_not_exist"])
    await _setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    assert set(entry.runtime_data.providers) == {"mock"}
    assert "does_not_exist" in caplog.text


async def test_v1_entry_fails_migration(hass, caplog) -> None:
    entry = MockConfigEntry(domain=DOMAIN, version=1, data={"provider_id": "mock"})
    entry.add_to_hass(hass)
    with caplog.at_level(logging.ERROR):
        await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.MIGRATION_ERROR
    assert (
        "Parking Payment Monitor 2.0 needs a new setup: remove the integration "
        "and add it again." in caplog.text
    )


async def test_unload_entry(hass) -> None:
    entry = make_entry()
    await _setup(hass, entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_disabled_provider_entities_removed(hass, fair_parken_http) -> None:
    entry = make_entry(providers=["mock", "fair_parken"])
    await _setup(hass, entry)
    assert any("_fair_parken_" in u for u in _unique_ids(hass, entry))

    hass.config_entries.async_update_entry(
        entry, options={**entry.options, PROVIDERS: ["mock"]}
    )
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    remaining = _unique_ids(hass, entry)
    assert remaining
    assert not any("_fair_parken_" in u for u in remaining)
    assert remaining == expected_unique_ids(entry)


async def test_removed_vehicle_device_removed(hass) -> None:
    entry = make_entry(vehicles=[("Kombi", "HH-AB123"), ("Cabrio", "B-KL567")])
    await _setup(hass, entry)
    dev_reg = dr.async_get(hass)
    kombi = _sub_id(entry, "Kombi")
    cabrio = _sub_id(entry, "Cabrio")
    assert dev_reg.async_get_device({(DOMAIN, kombi)}) is not None

    assert hass.config_entries.async_remove_subentry(entry, kombi)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert dev_reg.async_get_device({(DOMAIN, kombi)}) is None
    assert dev_reg.async_get_device({(DOMAIN, cabrio)}) is not None
    assert dev_reg.async_get_device({(DOMAIN, entry.entry_id)}) is not None
    assert not any(u.startswith(kombi) for u in _unique_ids(hass, entry))


async def test_orphan_device_without_subentry_removed(hass) -> None:
    """A stale vehicle device (e.g. left over while unloaded) is cleaned up."""
    entry = make_entry()
    entry.add_to_hass(hass)
    dev_reg = dr.async_get(hass)
    dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, "gone")}, name="Alt"
    )
    ent_reg = er.async_get(hass)
    ent_reg.async_get_or_create(
        "sensor", DOMAIN, "gone_anzahl", config_entry=entry
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert dev_reg.async_get_device({(DOMAIN, "gone")}) is None
    assert ent_reg.async_get_entity_id("sensor", DOMAIN, "gone_anzahl") is None
