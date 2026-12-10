"""Config, options and vehicle subentry flows.

One hub entry (single instance) holds the globally enabled providers,
their settings and the polling interval. Vehicles are config subentries
of type ``vehicle``.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv

from .const import (
    AGGREGATE_SENSORS,
    DEFAULT_SCAN_INTERVAL_MIN,
    DOMAIN,
    MAX_SCAN_INTERVAL_MIN,
    MIN_SCAN_INTERVAL_MIN,
    PROVIDER_SETTINGS,
    PROVIDERS,
    SCAN_INTERVAL_MIN,
    SUBENTRY_TYPE_VEHICLE,
    VEHICLE_NAME,
    VEHICLE_PLATE,
)
from .coordinator import scan_interval_from_options
from .models import plate_key
from .providers.registry import ProviderNotFoundError, ProviderRegistry

HUB_TITLE = "Parking Payment Monitor"


async def _provider_choices() -> dict[str, str]:
    """Selectable provider ids -> display names."""
    choices: dict[str, str] = {}
    for pid in ProviderRegistry.selectable_providers():
        try:
            display, _fields, _caps = await ProviderRegistry.describe(pid)
        except ProviderNotFoundError:
            continue
        choices[pid] = display
    return choices


async def _providers_schema(default: list[str]) -> vol.Schema:
    choices = await _provider_choices()
    return vol.Schema(
        {
            vol.Required(
                PROVIDERS, default=[p for p in default if p in choices]
            ): cv.multi_select(choices)
        }
    )


async def _fields_of(pid: str) -> tuple[str, list]:
    """Return (display_name, config_fields) or raise ProviderNotFoundError."""
    display, fields, _caps = await ProviderRegistry.describe(pid)
    return display, fields


async def _validate_settings(pid: str, settings: dict[str, Any]) -> str | None:
    """Return an error key or None if the settings are valid."""
    try:
        provider = await ProviderRegistry.create_provider(pid, settings)
    except ProviderNotFoundError:
        return "unknown_provider"
    if not await provider.validate_configuration():
        return "invalid_configuration"
    return None


def _settings_schema(fields: list, stored: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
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


async def _pids_with_fields(pids: list[str]) -> list[str]:
    result = []
    for pid in pids:
        try:
            _display, fields = await _fields_of(pid)
        except ProviderNotFoundError:
            continue
        if fields:
            result.append(pid)
    return result


class ParkingPaymentMonitorConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up the hub: choose providers and their settings."""

    VERSION = 2

    def __init__(self) -> None:
        """Initialize the flow."""
        self._providers: list[str] = []
        self._pending: list[str] = []
        self._settings: dict[str, dict[str, Any]] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the enabled providers."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        errors: dict[str, str] = {}
        if user_input is not None:
            selected = list(user_input.get(PROVIDERS, []))
            if not selected:
                errors["base"] = "no_providers_selected"
            else:
                self._providers = selected
                self._pending = await _pids_with_fields(selected)
                return await self._next_or_create()
        return self.async_show_form(
            step_id="user",
            data_schema=await _providers_schema([]),
            errors=errors,
        )

    async def _next_or_create(self) -> ConfigFlowResult:
        if self._pending:
            return await self.async_step_provider_settings()
        return self.async_create_entry(
            title=HUB_TITLE,
            data={},
            options={
                PROVIDERS: self._providers,
                PROVIDER_SETTINGS: self._settings,
                SCAN_INTERVAL_MIN: DEFAULT_SCAN_INTERVAL_MIN,
                AGGREGATE_SENSORS: True,
            },
        )

    async def async_step_provider_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Collect settings for the next provider that declares fields."""
        pid = self._pending[0]
        display, fields = await _fields_of(pid)
        errors: dict[str, str] = {}
        if user_input is not None:
            error = await _validate_settings(pid, dict(user_input))
            if error:
                errors["base"] = error
            else:
                self._settings[pid] = dict(user_input)
                self._pending.pop(0)
                return await self._next_or_create()
        return self.async_show_form(
            step_id="provider_settings",
            data_schema=_settings_schema(fields, user_input or {}),
            errors=errors,
            description_placeholders={"provider": display},
        )

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Vehicles are subentries of the hub."""
        return {SUBENTRY_TYPE_VEHICLE: VehicleSubentryFlow}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> ParkingOptionsFlow:
        """Create the options flow."""
        return ParkingOptionsFlow()


class VehicleSubentryFlow(ConfigSubentryFlow):
    """Add or reconfigure a vehicle."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add a vehicle."""
        return await self._async_vehicle_step("user", user_input, None)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Edit an existing vehicle."""
        return await self._async_vehicle_step(
            "reconfigure", user_input, self._get_reconfigure_subentry()
        )

    async def _async_vehicle_step(
        self, step_id: str, user_input: dict[str, Any] | None, subentry
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            name = (user_input.get(VEHICLE_NAME) or "").strip()
            plate = user_input[VEHICLE_PLATE].strip().upper()
            key = plate_key(plate)
            own_id = subentry.subentry_id if subentry else None
            if not key:
                errors[VEHICLE_PLATE] = "invalid_plate"
            elif any(
                other.subentry_type == SUBENTRY_TYPE_VEHICLE
                and other.subentry_id != own_id
                and plate_key(other.data.get(VEHICLE_PLATE, "")) == key
                for other in self._get_entry().subentries.values()
            ):
                errors[VEHICLE_PLATE] = "duplicate_plate"
            else:
                data = {VEHICLE_NAME: name, VEHICLE_PLATE: plate}
                title = name or plate
                if subentry is None:
                    return self.async_create_entry(
                        title=title, data=data, unique_id=key
                    )
                return self.async_update_and_abort(
                    self._get_entry(),
                    subentry,
                    title=title,
                    data=data,
                    unique_id=key,
                )
        current = (
            user_input
            if user_input is not None
            else (dict(subentry.data) if subentry else {})
        )
        schema = vol.Schema(
            {
                vol.Optional(
                    VEHICLE_NAME,
                    description={"suggested_value": current.get(VEHICLE_NAME, "")},
                ): str,
                vol.Required(
                    VEHICLE_PLATE,
                    description={"suggested_value": current.get(VEHICLE_PLATE, "")},
                ): str,
            }
        )
        return self.async_show_form(
            step_id=step_id, data_schema=schema, errors=errors
        )


class ParkingOptionsFlow(OptionsFlow):
    """Edit providers, provider settings, interval and aggregate sensors."""

    def __init__(self) -> None:
        """Initialize the flow."""
        self._pending: list[str] | None = None
        self._staged: dict[str, dict[str, Any]] | None = None

    @property
    def _options(self) -> dict[str, Any]:
        return dict(self.config_entry.options)

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Menu: what to edit."""
        return self.async_show_menu(
            step_id="init",
            menu_options=[
                "providers",
                "provider_settings",
                "interval",
                "aggregate",
                "done",
            ],
        )

    async def async_step_providers(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the enabled providers."""
        errors: dict[str, str] = {}
        if user_input is not None:
            selected = list(user_input.get(PROVIDERS, []))
            if not selected:
                errors["base"] = "no_providers_selected"
            else:
                return self._update({PROVIDERS: selected})
        return self.async_show_form(
            step_id="providers",
            data_schema=await _providers_schema(
                list(self._options.get(PROVIDERS, []))
            ),
            errors=errors,
        )

    async def async_step_provider_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step through enabled providers that declare settings."""
        if self._pending is None:
            self._pending = await _pids_with_fields(
                list(self._options.get(PROVIDERS, []))
            )
        if not self._pending:
            self._pending = self._staged = None
            return await self.async_step_init()
        pid = self._pending[0]
        display, fields = await _fields_of(pid)
        if self._staged is None:
            self._staged = dict(self._options.get(PROVIDER_SETTINGS, {}))
        stored_all = self._staged
        errors: dict[str, str] = {}
        if user_input is not None:
            error = await _validate_settings(pid, dict(user_input))
            if error:
                errors["base"] = error
            else:
                stored_all[pid] = dict(user_input)
                self._pending.pop(0)
                if self._pending:
                    return await self.async_step_provider_settings()
                self._pending = None
                self._staged = None
                return self._update({PROVIDER_SETTINGS: stored_all})
        stored = stored_all.get(pid, {})
        return self.async_show_form(
            step_id="provider_settings",
            data_schema=_settings_schema(fields, user_input or stored),
            errors=errors,
            description_placeholders={"provider": display},
        )

    async def async_step_interval(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit the scan interval."""
        if user_input is not None:
            return self._update(
                {SCAN_INTERVAL_MIN: int(user_input[SCAN_INTERVAL_MIN])}
            )
        return self.async_show_form(
            step_id="interval",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        SCAN_INTERVAL_MIN,
                        default=scan_interval_from_options(self._options),
                    ): vol.All(
                        vol.Coerce(int),
                        vol.Range(
                            min=MIN_SCAN_INTERVAL_MIN, max=MAX_SCAN_INTERVAL_MIN
                        ),
                    )
                }
            ),
        )

    async def async_step_aggregate(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Toggle aggregate sensors."""
        if user_input is not None:
            return self._update({AGGREGATE_SENSORS: bool(user_input[AGGREGATE_SENSORS])})
        return self.async_show_form(
            step_id="aggregate",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        AGGREGATE_SENSORS,
                        default=self._options.get(AGGREGATE_SENSORS, True),
                    ): bool
                }
            ),
        )

    async def async_step_done(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Finish without changes."""
        return self.async_create_entry(title="", data=self._options)

    def _update(self, updates: dict[str, Any]) -> ConfigFlowResult:
        return self.async_create_entry(title="", data={**self._options, **updates})
