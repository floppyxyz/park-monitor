# Changelog

## 2.0.0 (2026-12-10)

**Breaking:** remove the integration and add it again after updating.
Requires Home Assistant 2025.4 or newer.

- Vehicles are devices, added via "Add vehicle" (config subentries;
  name optional, plate required, reconfigurable, duplicate plates in
  any spelling rejected).
- One entry for all providers; providers are chosen once.
- Fail-safe totals per vehicle and overall: never "off" when a
  provider failed.
- Diagnostic "Fehler" sensor per vehicle and overall that stays
  available and lists the failing providers.
- Auth errors and malformed provider data are isolated per vehicle and
  provider.
- Removed per-provider entries and per-vehicle provider fields.

## 1.0.0 (2026-10-29)

- Initial release.
- Modular provider architecture (`ParkingProvider` base class, provider
  registry, capabilities system).
- FAIR PARKEN as the first real provider (open parking sessions by
  license plate via `pay.fairparken.com`).
- Wemolo as second real provider (open parking sessions by license
  plate, including amount, payment deadline and payment link).
- Mock provider as reference implementation for new providers.
- Config flow with dynamic provider settings, options flow for
  vehicles, interval and provider settings.
- Per-vehicle binary sensor (open parking), count and amount sensors,
  cross-provider aggregate sensors.
- Events for new open sessions, paid sessions, approaching payment
  deadlines and query errors.
