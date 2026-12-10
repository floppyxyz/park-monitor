"""Tests for provider settings options flow and entry reload."""

from __future__ import annotations

from conftest import make_entry

from custom_components.parking_payment_monitor.const import (
    DOMAIN,
    PROVIDER_SETTINGS,
)


async def test_options_flow_edit_provider_settings(hass) -> None:
    """The dynamic provider-settings step validates new values."""
    entry = make_entry()
    entry.add_to_hass(hass)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "provider_settings"}
    )
    assert result["type"] == "form"
    assert result["step_id"] == "provider_settings"

    # invalid key -> form again with error
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"api_key": "invalid"}
    )
    assert result["type"] == "form"
    assert result["errors"] == {"base": "invalid_configuration"}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"api_key": "new-key"}
    )
    assert result["type"] == "create_entry"
    assert entry.options[PROVIDER_SETTINGS] == {"api_key": "new-key"}


async def test_options_change_reloads_entry(hass) -> None:
    """Changing vehicles via options reloads the integration with the
    new vehicle list."""
    from custom_components.parking_payment_monitor.const import VEHICLES

    entry = make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    coordinator_before = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    assert len(coordinator_before.vehicles) == 1

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "vehicles"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"vehicles_text": "Kombi: HH-1\nCabrio: B-2"}
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()

    coordinator_after = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    plates = {v.plate for v in coordinator_after.vehicles}
    assert plates == {"HH-1", "B-2"}
