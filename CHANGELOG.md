# Changelog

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
