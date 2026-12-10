"""Tests for the hub config flow and the vehicle subentry flow."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from homeassistant.data_entry_flow import FlowResultType

from custom_components.parking_payment_monitor.const import (
    AGGREGATE_SENSORS,
    DOMAIN,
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


async def test_user_flow_creates_entry_with_selected_providers(hass) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"providers": ["fair_parken", "wemolo"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Parking Payment Monitor"
    assert result["data"] == {}
    assert result["options"][PROVIDERS] == ["fair_parken", "wemolo"]
    assert result["options"][SCAN_INTERVAL_MIN] == 30
    assert result["options"][AGGREGATE_SENSORS] is True


async def test_user_flow_requires_a_provider(hass) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"providers": []}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "no_providers_selected"}


async def test_mock_not_offered(hass) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    (marker,) = [k for k in result["data_schema"].schema if k == "providers"]
    options = result["data_schema"].schema[marker].options
    assert "mock" not in options
    assert "fair_parken" in options


async def test_second_entry_aborts(hass) -> None:
    make_entry().add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


async def test_provider_settings_step_validates_and_stores(hass) -> None:
    """Settings step: invalid config -> error; valid -> stored per provider."""
    from custom_components.parking_payment_monitor.providers.registry import (
        ProviderRegistry,
    )

    ProviderRegistry.register(
        "mock", "custom_components.parking_payment_monitor.providers.mock"
    )
    with patch(
        "custom_components.parking_payment_monitor.providers.registry."
        "ProviderRegistry.selectable_providers",
        return_value=["mock"],
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "user"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"providers": ["mock"]}
        )
        assert result["step_id"] == "provider_settings"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"api_key": "invalid"}
        )
        assert result["errors"] == {"base": "invalid_configuration"}
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"api_key": "good"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"][PROVIDER_SETTINGS] == {"mock": {"api_key": "good"}}


async def test_add_vehicle_subentry(hass) -> None:
    entry = make_entry(vehicles=[])
    entry.add_to_hass(hass)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "vehicle"), context={"source": "user"}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Kombi", "plate": " hh-ab123 "}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    sub = next(iter(entry.subentries.values()))
    assert sub.data == {"name": "Kombi", "plate": "HH-AB123"}
    assert sub.unique_id == "HHAB123"
    assert sub.title == "Kombi"


async def test_duplicate_plate_other_spelling_rejected(hass) -> None:
    entry = make_entry(vehicles=[("Kombi", "KO-AB 123")])
    entry.add_to_hass(hass)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "vehicle"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Zweit", "plate": "ko-ab123"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"plate": "duplicate_plate"}
    assert len(entry.subentries) == 1


async def test_invalid_plate_rejected(hass) -> None:
    entry = make_entry(vehicles=[])
    entry.add_to_hass(hass)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "vehicle"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Kombi", "plate": " - - "}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"plate": "invalid_plate"}
    assert len(entry.subentries) == 0


async def test_vehicle_name_defaults_to_plate(hass) -> None:
    entry = make_entry(vehicles=[])
    entry.add_to_hass(hass)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "vehicle"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"plate": "hh-ab123"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    sub = next(iter(entry.subentries.values()))
    assert sub.title == "HH-AB123"


async def test_reconfigure_vehicle(hass) -> None:
    entry = make_entry(vehicles=[("Kombi", "HH-AB123"), ("Zweit", "HH-CD456")])
    entry.add_to_hass(hass)
    sub = next(s for s in entry.subentries.values() if s.title == "Kombi")
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "vehicle"),
        context={"source": "reconfigure", "subentry_id": sub.subentry_id},
    )
    assert result["type"] is FlowResultType.FORM
    # own plate (other spelling) is not a duplicate; other vehicle's plate is
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Kombi", "plate": "hh-cd 456"}
    )
    assert result["errors"] == {"plate": "duplicate_plate"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"name": "Neu", "plate": "hh ab123"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    updated = entry.subentries[sub.subentry_id]
    assert updated.title == "Neu"
    assert updated.data == {"name": "Neu", "plate": "HH AB123"}
    assert updated.unique_id == "HHAB123"
