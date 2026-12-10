"""Tests for the provider registry."""

from __future__ import annotations

import pytest

from custom_components.parking_payment_monitor.providers.mock import MockProvider
from custom_components.parking_payment_monitor.providers.registry import (
    ProviderNotFoundError,
    ProviderRegistry,
)




@pytest.mark.asyncio
async def test_builtin_providers_registered() -> None:
    providers = ProviderRegistry.available_providers()
    assert "fair_parken" in providers
    assert "wemolo" in providers
    assert "mock" in providers


@pytest.mark.asyncio
async def test_create_wemolo_provider() -> None:
    provider = await ProviderRegistry.create_provider("wemolo", {})
    assert provider.provider_id == "wemolo"
    assert provider.display_name == "Wemolo"
    caps = provider.capabilities
    assert caps.supports_amounts is True
    assert caps.supports_payment_deadline is True
    assert caps.supports_multiple_sessions is True


@pytest.mark.asyncio
async def test_create_fair_parken_provider() -> None:
    provider = await ProviderRegistry.create_provider("fair_parken", {})
    assert provider.provider_id == "fair_parken"
    assert provider.display_name == "FAIR PARKEN"
    assert await provider.validate_configuration() is True


@pytest.mark.asyncio
async def test_unknown_provider_raises() -> None:
    with pytest.raises(ProviderNotFoundError):
        await ProviderRegistry.create_provider("does_not_exist", {})


@pytest.mark.asyncio
async def test_describe_returns_config_fields() -> None:
    display, fields, caps = await ProviderRegistry.describe("mock")
    assert display == "Mock Parken"
    assert [f.key for f in fields] == ["api_key"]
    assert caps.supports_payment_deadline is True


@pytest.mark.asyncio
async def test_new_provider_registration() -> None:
    """A new provider integrates with a single registration line."""

    class DemoProvider:
        pass

    ProviderRegistry.register("demo", "tests.demo_provider_module")

    import types

    module = types.ModuleType("tests.demo_provider_module")

    class Demo:
        provider_id = "demo"
        display_name = "Demo"

        def __init__(self, config) -> None:
            pass

    async def factory(config):
        return Demo(config)

    module.async_create_provider = factory
    import sys

    sys.modules["tests.demo_provider_module"] = module
    try:
        provider = await ProviderRegistry.create_provider("demo", {})
        assert provider.provider_id == "demo"
    finally:
        del sys.modules["tests.demo_provider_module"]


def test_selectable_providers_hide_mock() -> None:
    assert "mock" not in ProviderRegistry.selectable_providers()
    assert {"fair_parken", "wemolo"} <= set(ProviderRegistry.selectable_providers())


async def test_mock_error_injection() -> None:
    MockProvider.reset()
    MockProvider.set_error("HH-AB123", RuntimeError("down"))
    with pytest.raises(RuntimeError):
        await MockProvider({}).get_open_sessions("hh-ab123")
    MockProvider.reset()
    assert await MockProvider({}).get_open_sessions("HH-AB123") == []
