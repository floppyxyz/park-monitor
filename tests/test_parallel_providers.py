"""Tests for querying different providers in parallel for one vehicle."""

from __future__ import annotations

import aiohttp

from custom_components.parking_payment_monitor.providers.mock import MockProvider

from conftest import FAIR_PARKEN_SEARCH_URL, make_entry

FAIR_OPEN = "binary_sensor.kombi_fair_parken_offen"
FAIR_COUNT = "sensor.kombi_fair_parken_anzahl"
MOCK_OPEN = "binary_sensor.kombi_mock_parken_offen"
MOCK_COUNT = "sensor.kombi_mock_parken_anzahl"


async def test_two_providers_in_parallel(hass, fair_parken_http) -> None:
    """FAIR PARKEN and mock run side by side, errors stay isolated."""
    entry = make_entry(providers=["fair_parken", "mock"])
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # Both providers report "no open parking" initially.
    assert hass.states.get(FAIR_OPEN).state == "off"
    assert hass.states.get(MOCK_OPEN).state == "off"
    assert hass.states.get(FAIR_COUNT).state == "0"
    assert hass.states.get(MOCK_COUNT).state == "0"

    # The mock gets an open session; FAIR PARKEN's endpoint dies.
    MockProvider.set_sessions(
        "HH-AB123", [MockProvider.make_session("HH-AB123", amount_due=4.0)]
    )
    fair_parken_http.clear_requests()
    fair_parken_http.post(
        FAIR_PARKEN_SEARCH_URL, exc=aiohttp.ClientError("connection refused")
    )
    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()

    # Error isolation: fair_parken is unavailable, mock still works.
    assert hass.states.get(FAIR_OPEN).state == "unavailable"
    assert hass.states.get(FAIR_COUNT).state == "unavailable"
    assert hass.states.get(MOCK_OPEN).state == "on"
    assert hass.states.get(MOCK_COUNT).state == "1"

    # FAIR PARKEN recovers, the mock session is paid.
    MockProvider.set_sessions("HH-AB123", [])
    fair_parken_http.clear_requests()
    fair_parken_http.post(FAIR_PARKEN_SEARCH_URL, json=[])
    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()

    assert hass.states.get(FAIR_OPEN).state == "off"
    assert hass.states.get(MOCK_OPEN).state == "off"
