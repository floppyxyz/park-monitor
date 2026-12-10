"""Shared fixtures for the Parking Payment Monitor tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Make the custom integration loadable in tests."""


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
from custom_components.parking_payment_monitor.coordinator import (
    ParkingCoordinator,
    VehicleConfig,
)
from custom_components.parking_payment_monitor.providers.mock import MockProvider



def make_entry(
    provider_id: str = "mock", plate: str = "HH-AB123", name: str = "Kombi"
) -> MockConfigEntry:
    """Config entry for the mock provider with one vehicle."""
    return MockConfigEntry(
        domain=DOMAIN,
        data={PROVIDER_ID: provider_id},
        options={
            PROVIDER_SETTINGS: {"api_key": "test-key"},
            VEHICLES: [{VEHICLE_NAME: name, VEHICLE_PLATE: plate}],
            SCAN_INTERVAL_MIN: DEFAULT_SCAN_INTERVAL_MIN,
        },
    )

@pytest.fixture
def mock_coordinator(hass):
    """Coordinator wired to the MockProvider with one vehicle."""
    MockProvider.reset()
    provider = MockProvider({"api_key": "test-key"})
    coordinator = ParkingCoordinator(
        hass,
        provider,
        [VehicleConfig(name="Kombi", plate="HH-AB123")],
        scan_interval_min=30,
    )
    return coordinator
