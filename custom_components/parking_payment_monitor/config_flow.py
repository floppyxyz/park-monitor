"""Config and options flow for the Parking Payment Monitor.

Supports two setup modes:

- ``all_providers``: enter vehicles once; every registered provider is
  set up as its own config entry and each checks all vehicles.
- single provider: set up one specific provider (as before).

Provider-specific settings are rendered dynamically from each
provider's declared config fields; providers without fields are set
up without interruption.
"""

from __future__ import annotations

import logging
from types import MappingProxyType
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_USER,
    ConfigEntry,
    ConfigFlow,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult

from .const import (
    DEFAULT_SCAN_INTERVAL_MIN,
    DOMAIN,
    MAX_SCAN_INTERVAL_MIN,
    MIN_SCAN_INTERVAL_MIN,
    MODE_ALL_PROVIDERS,
    PROVIDER_ID,
    PROVIDER_SETTINGS,
    SCAN_INTERVAL_MIN,
    VEHICLE_NAME,
    VEHICLE_PLATE,
    VEHICLES,
)
from .coordinator import scan_interval_from_options
from .providers.registry import ProviderNotFoundError, ProviderRegistry

_LOGGER = logging.getLogger(__name__)


def _parse_vehicle_list(raw: str) -> list[dict[str, str]]:
    """Parse vehicles from a multi-line ``Name: PLATE`` text block."""
    vehicles: list[dict[str, str]] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        if ":" in line:
            name, plate = line.split(":", 1)
            name, plate = name.strip(), plate.strip()
        else:
            name = plate = line
        if plate:
            vehicles.append({VEHICLE_NAME: name or plate, VEHICLE_PLATE: plate})
    return vehicles


def _vehicle_list_text(vehicles: list[dict[str, str]]) -> str:
    """Render stored vehicles back into the edit form format."""
    lines = []
    for vehicle in vehicles:
        name = vehicle.get(VEHICLE_NAME, "")
        plate = vehicle.get(VEHICLE_PLATE, "")
        lines.append(f"{name}: {plate}" if name != plate else plate)
    return "\n".join(lines)


class ParkingPaymentMonitorConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the initial setup."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._provider_id: str | None = None
        self._provider_display: str | None = None
        self._provider_fields: list = []
        self._provider_settings: dict[str, Any] = {}
        # providers actually created in all-providers mode (for tests)
        self._created: list[str] = []

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Choose the setup mode."""
        provider_ids = ProviderRegistry.available_providers()
        if not provider_ids:
            return self.async_abort(reason="no_providers")
        if user_input is not None:
            if user_input["mode"] == MODE_ALL_PROVIDERS:
                self._provider_id = None
                return await self.async_step_vehicles()
            provider_id = user_input["mode"]
            try:
                display, fields, _caps, _vfields = await ProviderRegistry.describe(
                    provider_id
                )
            except ProviderNotFoundError:
                return self.async_show_form(
                    step_id="user",
                    data_schema=self._mode_schema(provider_ids),
                    errors={"base": "unknown_provider"},
                )
            self._provider_id = provider_id
            self._provider_display = display
            self._provider_fields = fields
            if fields:
                return await self.async_step_provider_settings()
            return await self.async_step_vehicles()
        return self.async_show_form(
            step_id="user",
            data_schema=self._mode_schema(provider_ids),
        )

    @staticmethod
    def _mode_schema(provider_ids: list[str]) -> vol.Schema:
        """Mode dropdown: all providers or one specific provider."""
        choices: dict[str, str] = {MODE_ALL_PROVIDERS: "all_providers"}
        for pid in provider_ids:
            choices[pid] = pid
        return vol.Schema({vol.Required("mode"): vol.In(choices)})

    async def async_step_provider_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Collect provider-specific settings (e.g. API key)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._provider_settings = dict(user_input)
            try:
                provider = await ProviderRegistry.create_provider(
                    self._provider_id, self._provider_settings
                )
            except ProviderNotFoundError:
                errors["base"] = "unknown_provider"
            else:
                if not await provider.validate_configuration():
                    errors["base"] = "invalid_configuration"
                else:
                    return await self.async_step_vehicles()
        schema = vol.Schema(
            {
                vol.Required(
                    field.key,
                    description={"suggested_value": field.default},
                ): str
                for field in self._provider_fields
            }
        )
        return self.async_show_form(
            step_id="provider_settings", data_schema=schema, errors=errors
        )

    async def async_step_vehicles(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Enter vehicles (name + license plate)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            vehicles = _parse_vehicle_list(user_input.get("vehicles_text", ""))
            if not vehicles:
                errors["vehicles_text"] = "no_vehicles"
            elif self._provider_id is not None:
                return self.async_create_entry(
                    title=self._provider_display or self._provider_id,
                    data={PROVIDER_ID: self._provider_id},
                    options={
                        PROVIDER_SETTINGS: self._provider_settings,
                        VEHICLES: vehicles,
                        SCAN_INTERVAL_MIN: DEFAULT_SCAN_INTERVAL_MIN,
                    },
                )
            else:
                # all-providers mode: one entry per provider
                self._created = await self._async_create_provider_entries(vehicles)
                return self.async_abort(reason="entries_created")
        return self.async_show_form(
            step_id="vehicles",
            data_schema=vol.Schema({vol.Required("vehicles_text"): str}),
            errors=errors,
            description_placeholders={
                "provider": self._provider_display or "",
            },
        )

    async def _async_create_provider_entries(
        self, vehicles: list[dict[str, str]]
    ) -> list[str]:
        """Create one config entry per registered provider.

        Providers with config fields get their defaults; the user can
        adjust them later via the options flow. The reference/test
        provider ``mock`` is skipped. Returns the created provider ids.
        """
        created: list[str] = []
        skipped: list[str] = []
        for provider_id in ProviderRegistry.available_providers():
            if provider_id == "mock":
                continue
            try:
                display, fields, _caps, _vfields = await ProviderRegistry.describe(
                    provider_id
                )
            except ProviderNotFoundError:
                skipped.append(provider_id)
                continue
            settings = {field.key: field.default for field in fields}
            new_entry = ConfigEntry(
                version=self.VERSION,
                minor_version=0,
                domain=DOMAIN,
                source=SOURCE_USER,
                title=display,
                data={PROVIDER_ID: provider_id},
                options={
                    PROVIDER_SETTINGS: settings,
                    VEHICLES: vehicles,
                    SCAN_INTERVAL_MIN: DEFAULT_SCAN_INTERVAL_MIN,
                },
                discovery_keys=MappingProxyType({}),
                subentries_data=None,
                unique_id=f"{DOMAIN}_{provider_id}",
            )
            await self.hass.config_entries.async_add(new_entry)
            created.append(provider_id)
        if skipped:
            _LOGGER.warning(
                "Skipped unavailable providers during all-provider setup: %s",
                ", ".join(skipped),
            )
        return created

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> ParkingPaymentMonitorOptionsFlow:
        """Create the options flow for an entry."""
        return ParkingPaymentMonitorOptionsFlow(config_entry)


class ParkingPaymentMonitorOptionsFlow(OptionsFlow):
    """Manage vehicles, interval and provider settings of an entry."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        """Initialize the options flow."""
        self._config_entry_ref = config_entry

    @property
    def _provider_id(self) -> str:
        return self._config_entry_ref.data[PROVIDER_ID]

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Menu: what to edit."""
        return self.async_show_menu(
            step_id="init",
            menu_options=["vehicles", "interval", "provider_settings", "done"],
        )

    async def async_step_vehicles(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Edit the vehicle list of this provider entry."""
        errors: dict[str, str] = {}
        if user_input is not None:
            vehicles = _parse_vehicle_list(user_input.get("vehicles_text", ""))
            if not vehicles:
                errors["vehicles_text"] = "no_vehicles"
            else:
                return self._update_options({VEHICLES: vehicles})
        current = self._config_entry_ref.options.get(VEHICLES, [])
        return self.async_show_form(
            step_id="vehicles",
            data_schema=vol.Schema({vol.Required("vehicles_text"): str}),
            errors=errors,
            description_placeholders={
                "current": _vehicle_list_text(current),
            },
        )

    async def async_step_interval(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Edit the scan interval."""
        if user_input is not None:
            return self._update_options(
                {SCAN_INTERVAL_MIN: int(user_input[SCAN_INTERVAL_MIN])}
            )
        current = scan_interval_from_options(self._config_entry_ref.options)
        return self.async_show_form(
            step_id="interval",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        SCAN_INTERVAL_MIN,
                        default=current,
                    ): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=MIN_SCAN_INTERVAL_MIN, max=MAX_SCAN_INTERVAL_MIN),
                    )
                }
            ),
        )

    async def async_step_provider_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Edit provider-specific settings."""
        errors: dict[str, str] = {}
        try:
            _display, fields, _caps, _vfields = await ProviderRegistry.describe(
                self._provider_id
            )
        except ProviderNotFoundError:
            return self.async_abort(reason="unknown_provider")
        if not fields:
            return await self.async_step_init()
        if user_input is not None:
            try:
                provider = await ProviderRegistry.create_provider(
                    self._provider_id, dict(user_input)
                )
            except ProviderNotFoundError:
                errors["base"] = "unknown_provider"
            else:
                if not await provider.validate_configuration():
                    errors["base"] = "invalid_configuration"
                else:
                    return self._update_options(
                        {PROVIDER_SETTINGS: dict(user_input)}
                    )
        stored = self._config_entry_ref.options.get(PROVIDER_SETTINGS, {})
        schema = vol.Schema(
            {
                vol.Required(
                    field.key,
                    description={
                        "suggested_value": stored.get(field.key, field.default)
                    },
                ): str
                for field in fields
            }
        )
        return self.async_show_form(
            step_id="provider_settings", data_schema=schema, errors=errors
        )

    async def async_step_done(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Finish editing without further changes."""
        return self.async_create_entry(
            title="", data=dict(self._config_entry_ref.options)
        )

    def _update_options(self, updates: dict[str, Any]) -> FlowResult:
        """Merge updates into entry options and finish the flow."""
        return self.async_create_entry(
            title="",
            data={**self._config_entry_ref.options, **updates},
        )
