"""Tests for running different providers in parallel."""

from __future__ import annotations

import aiohttp
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from conftest import make_entry

from custom_components.parking_payment_monitor.const import (
    DOMAIN,
    PROVIDER_ID,
    SCAN_INTERVAL_MIN,
    VEHICLES,
    VEHICLE_NAME,
    VEHICLE_PLATE,
)
from custom_components.parking_payment_monitor.providers.fair_parken import (
    FairParkenProvider,
)
from custom_components.parking_payment_monitor.providers.mock import MockProvider
from pytest_homeassistant_custom_component.common import MockConfigEntry

FAIR_ENTRY_PLATE = "HH-XY999"
FAIR_BINARY = "binary_sensor.parking_payment_monitor_fair_parken_kombi_offen"
MOCK_BINARY = "binary_sensor.parking_payment_monitor_mock_parken_cabrio_offen"
AGG_COUNT = "sensor.parking_payment_monitor_gesamt_anzahl"


def fair_parken_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={PROVIDER_ID: "fair_parken"},
        options={
            VEHICLES: [{VEHICLE_NAME: "Kombi", VEHICLE_PLATE: FAIR_ENTRY_PLATE}],
            SCAN_INTERVAL_MIN: 15,
        },
    )


async def test_two_providers_in_parallel(hass) -> None:
    """FAIR PARKEN and mock run side by side, errors stay isolated."""
    MockProvider.reset()
    fair = fair_parken_entry()
    fair.add_to_hass(hass)
    mock = make_entry(plate="B-KL567", name="Cabrio")
    mock.add_to_hass(hass)

    mocker = AiohttpClientMocker()
    mocker.post(
        "https://pay.fairparken.com/api/AnprResults/AnprResultSearch",
        json=[],
    )
    session = mocker.create_session(hass.loop)

    class PatchedFairParken(FairParkenProvider):
        def __init__(self, config):
            super().__init__(config)
            self._session = session

        async def async_unload(self) -> None:
            """Session is owned by the test mocker."""

    import custom_components.parking_payment_monitor as integration

    real_create = integration.ProviderRegistry.create_provider

    async def create(provider_id, config):
        if provider_id == "fair_parken":
            return PatchedFairParken(config)
        return await real_create(provider_id, config)

    integration.ProviderRegistry.create_provider = staticmethod(create)
    try:
        assert await hass.config_entries.async_setup(fair.entry_id)
        await hass.async_block_till_done()
    finally:
        integration.ProviderRegistry.create_provider = real_create

    # Both providers report "no open parking" initially.
    assert hass.states.get(FAIR_BINARY).state == "off"
    assert hass.states.get(MOCK_BINARY).state == "off"

    # The mock gets an open session; FAIR PARKEN's endpoint dies.
    MockProvider.set_sessions(
        "B-KL567", [MockProvider.make_session("B-KL567", amount_due=4.0)]
    )
    mocker.clear_requests()
    mocker.post(
        "https://pay.fairparken.com/api/AnprResults/AnprResultSearch",
        exc=aiohttp.ClientError("connection refused"),
    )

    fair_coord = hass.data[DOMAIN][fair.entry_id]["coordinator"]
    mock_coord = hass.data[DOMAIN][mock.entry_id]["coordinator"]
    await mock_coord.async_refresh()
    await fair_coord.async_refresh()
    await hass.async_block_till_done()

    # Error isolation: fair_parken is unavailable, mock still works.
    assert hass.states.get(FAIR_BINARY).state == "unavailable"
    assert hass.states.get(MOCK_BINARY).state == "on"
    # The aggregate counts only successfully queried vehicles.
    assert hass.states.get(AGG_COUNT).state == "1"

    # Per-provider intervals.
    assert fair_coord.update_interval.total_seconds() == 15 * 60
    assert mock_coord.update_interval.total_seconds() == 30 * 60

    await session.close()
