"""Constants for the Parking Payment Monitor integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "parking_payment_monitor"

# Setup mode: one entry per provider, all vehicles on each provider.
MODE_ALL_PROVIDERS: Final = "all_providers"
# --- Config entry data / options keys -------------------------------------
PROVIDER_ID: Final = "provider_id"  # stored in entry.data
SCAN_INTERVAL_MIN: Final = "scan_interval"  # minutes, stored in entry.options
VEHICLES: Final = "vehicles"  # stored in entry.options
PROVIDERS: Final = "providers"  # stored in entry.options, list[str]
SUBENTRY_TYPE_VEHICLE: Final = "vehicle"
VEHICLE_NAME: Final = "name"
VEHICLE_PLATE: Final = "plate"
PROVIDER_SETTINGS: Final = "provider_settings"  # stored in entry.options
# Providers that exist for tests/templates and are not offered to users.
HIDDEN_PROVIDERS: Final = frozenset({"mock"})
DEFAULT_SCAN_INTERVAL_MIN: Final = 30
MIN_SCAN_INTERVAL_MIN: Final = 5
MAX_SCAN_INTERVAL_MIN: Final = 1440

AGGREGATE_SENSORS: Final = "aggregate_sensors"  # stored in entry.options

# --- Events ---------------------------------------------------------------
EVENT_OPEN_SESSION_DETECTED: Final = "parking_payment_monitor_open_session"
EVENT_SESSION_PAID: Final = "parking_payment_monitor_session_paid"
EVENT_PAYMENT_DEADLINE_APPROACHING: Final = (
    "parking_payment_monitor_payment_deadline"
)
EVENT_UPDATE_ERROR: Final = "parking_payment_monitor_update_error"

# --- Thresholds -----------------------------------------------------------
DEADLINE_WARNING_HOURS: Final = 12
SESSION_PERSISTENCE_TIMEOUT_S: Final = 86400

# --- Entities -------------------------------------------------------------
# Suffixes for entity unique ids and slugs for friendly names.
ENTITY_SUFFIX_OFFEN: Final = "offen"
ENTITY_SUFFIX_ANZAHL: Final = "anzahl"
ENTITY_SUFFIX_BETRAG: Final = "betrag"
ENTITY_SUFFIX_GESAMT_OFFEN: Final = "gesamt_offen"
ENTITY_SUFFIX_GESAMT_ANZAHL: Final = "gesamt_anzahl"
ENTITY_SUFFIX_GESAMT_BETRAG: Final = "gesamt_betrag"
