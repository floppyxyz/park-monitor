"""Tests for the options flow."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant.data_entry_flow import FlowResultType

from custom_components.parking_payment_monitor.const import (
    AGGREGATE_SENSORS,
    PROVIDER_SETTINGS,
    PROVIDERS,
    SCAN_INTERVAL_MIN,
)

from conftest import make_entry

SETUP = "custom_components.parking_payment_monitor.async_setup_entry"


@pytest.fixture(autouse=True)
def _patch_setup():
    with patch(SETUP, return_value=True):
        yield


async def _start(hass, entry, step):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    return await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": step}
    )


async def test_menu_options(hass) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["menu_options"] == [
        "providers",
        "provider_settings",
        "interval",
        "aggregate",
        "done",
    ]


async def test_options_providers(hass) -> None:
    entry = make_entry(providers=["mock"])
    entry.add_to_hass(hass)
    result = await _start(hass, entry, "providers")
    assert result["step_id"] == "providers"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"providers": ["wemolo"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[PROVIDERS] == ["wemolo"]
    assert entry.options[SCAN_INTERVAL_MIN] == 30


async def test_options_providers_requires_one(hass) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    result = await _start(hass, entry, "providers")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"providers": []}
    )
    assert result["errors"] == {"base": "no_providers_selected"}


async def test_options_interval(hass) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    result = await _start(hass, entry, "interval")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {SCAN_INTERVAL_MIN: 45}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[SCAN_INTERVAL_MIN] == 45
    assert entry.options[PROVIDERS] == ["mock"]


async def test_options_aggregate(hass) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    result = await _start(hass, entry, "aggregate")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {AGGREGATE_SENSORS: False}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[AGGREGATE_SENSORS] is False


async def test_options_provider_settings(hass) -> None:
    entry = make_entry(providers=["mock"])
    entry.add_to_hass(hass)
    result = await _start(hass, entry, "provider_settings")
    assert result["step_id"] == "provider_settings"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"api_key": "invalid"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_configuration"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"api_key": "new-key"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[PROVIDER_SETTINGS]["mock"] == {"api_key": "new-key"}


async def test_options_provider_settings_without_fields_returns_to_menu(
    hass,
) -> None:
    entry = make_entry(providers=["fair_parken"])
    entry.add_to_hass(hass)
    result = await _start(hass, entry, "provider_settings")
    assert result["type"] is FlowResultType.MENU


async def test_options_done(hass) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    before = dict(entry.options)
    result = await _start(hass, entry, "done")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert dict(entry.options) == before
