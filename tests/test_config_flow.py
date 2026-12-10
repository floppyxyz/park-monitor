"""Tests for the config flow and options flow."""

from __future__ import annotations

import pytest

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.parking_payment_monitor.const import (
    DEFAULT_SCAN_INTERVAL_MIN,
    DOMAIN,
    PROVIDER_ID,
    PROVIDER_SETTINGS,
    SCAN_INTERVAL_MIN,
    VEHICLES,
    VEHICLE_NAME,
    VEHICLE_PLATE,
)

from conftest import make_entry


async def test_user_flow_single_provider(hass) -> None:
    """fair_parken: mode -> vehicles -> entry, no settings step."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    assert result["type"] == "form"
    assert result["step_id"] == "user"
    # mode dropdown lists the all-providers option plus each provider
    schema_keys = str(result["data_schema"].schema)
    assert "mode" in schema_keys

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"mode": "fair_parken"}
    )
    assert result["type"] == "form"
    assert result["step_id"] == "vehicles"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"vehicles_text": "Kombi: HH-AB123"}
    )
    assert result["type"] == "create_entry"
    assert result["title"] == "FAIR PARKEN"
    entry = result["result"]
    assert entry.data == {PROVIDER_ID: "fair_parken"}
    assert entry.options[VEHICLES] == [
        {VEHICLE_NAME: "Kombi", VEHICLE_PLATE: "HH-AB123"}
    ]
    assert entry.options[SCAN_INTERVAL_MIN] == DEFAULT_SCAN_INTERVAL_MIN


async def test_user_flow_with_provider_settings(hass) -> None:
    """mock: the dynamic provider-settings step is shown and validated."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"mode": "mock"}
    )
    assert result["type"] == "form"
    assert result["step_id"] == "provider_settings"

    # invalid key -> same form again
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"api_key": "invalid"}
    )
    assert result["type"] == "form"
    assert result["step_id"] == "provider_settings"
    assert result["errors"] == {"base": "invalid_configuration"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"api_key": "good"}
    )
    assert result["step_id"] == "vehicles"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"vehicles_text": "Cabrio: B-KL567"}
    )
    assert result["type"] == "create_entry"
    entry = result["result"]
    assert entry.data == {PROVIDER_ID: "mock"}
    assert entry.options[PROVIDER_SETTINGS] == {"api_key": "good"}


async def test_user_flow_all_providers(hass) -> None:
    """All-providers mode: one entry per registered provider (except mock)."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"mode": "all_providers"}
    )
    assert result["type"] == "form"
    assert result["step_id"] == "vehicles"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"vehicles_text": "Kombi: K-ZZ999E"}
    )
    # The flow aborts; entries were created programmatically.
    assert result["type"] == "abort"
    assert result["reason"] == "entries_created"

    entries = hass.config_entries.async_entries(DOMAIN)
    provider_ids = {e.data[PROVIDER_ID] for e in entries}
    assert provider_ids == {"fair_parken", "wemolo"}
    for entry in entries:
        assert entry.options[VEHICLES] == [
            {VEHICLE_NAME: "Kombi", VEHICLE_PLATE: "K-ZZ999E"}
        ]
        assert entry.options[SCAN_INTERVAL_MIN] == DEFAULT_SCAN_INTERVAL_MIN


async def test_vehicles_required(hass) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"mode": "fair_parken"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"vehicles_text": ""}
    )
    assert result["type"] == "form"
    assert result["errors"] == {"vehicles_text": "no_vehicles"}


async def test_options_flow_menu_and_interval(hass) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == "menu"
    assert "vehicles" in result["menu_options"]
    assert "interval" in result["menu_options"]

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "interval"}
    )
    assert result["step_id"] == "interval"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"scan_interval": 15}
    )
    assert result["type"] == "create_entry"
    assert entry.options[SCAN_INTERVAL_MIN] == 15
    # other options preserved
    assert entry.options[VEHICLES][0][VEHICLE_PLATE] == "HH-AB123"


async def test_options_flow_edit_vehicles(hass) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "vehicles"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"vehicles_text": "Kombi: HH-1\nCabrio: B-2"}
    )
    assert result["type"] == "create_entry"
    plates = [v[VEHICLE_PLATE] for v in entry.options[VEHICLES]]
    assert plates == ["HH-1", "B-2"]
    names = [v[VEHICLE_NAME] for v in entry.options[VEHICLES]]
    assert names == ["Kombi", "Cabrio"]
