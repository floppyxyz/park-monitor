"""Shared fixtures for the Parking Payment Monitor tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from homeassistant.config_entries import ConfigSubentryData
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.parking_payment_monitor.const import (
    AGGREGATE_SENSORS,
    DEFAULT_SCAN_INTERVAL_MIN,
    DOMAIN,
    PROVIDER_SETTINGS,
    PROVIDERS,
    SCAN_INTERVAL_MIN,
    SUBENTRY_TYPE_VEHICLE,
    VEHICLE_NAME,
    VEHICLE_PLATE,
)
from custom_components.parking_payment_monitor.models import plate_key
from custom_components.parking_payment_monitor.providers.mock import MockProvider


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Make the custom integration loadable in tests."""


@pytest.fixture(autouse=True)
def reset_mock_provider():
    """Start every test with a clean MockProvider state."""
    MockProvider.reset()
    yield


def make_entry(
    providers: list[str] | None = None,
    vehicles: list[tuple[str, str]] | None = None,
    options: dict | None = None,
) -> MockConfigEntry:
    """v2 hub entry with the given providers and vehicle subentries."""
    if providers is None:
        providers = ["mock"]
    if vehicles is None:
        vehicles = [("Kombi", "HH-AB123")]
    return MockConfigEntry(
        domain=DOMAIN,
        version=2,
        title="Parking Payment Monitor",
        data={},
        options={
            PROVIDERS: providers,
            PROVIDER_SETTINGS: {"mock": {"api_key": "test-key"}},
            SCAN_INTERVAL_MIN: DEFAULT_SCAN_INTERVAL_MIN,
            AGGREGATE_SENSORS: True,
            **(options or {}),
        },
        subentries_data=[
            ConfigSubentryData(
                data={VEHICLE_NAME: name, VEHICLE_PLATE: plate},
                subentry_type=SUBENTRY_TYPE_VEHICLE,
                title=name,
                unique_id=plate_key(plate),
            )
            for name, plate in vehicles
        ],
    )
