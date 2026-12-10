# Design: vehicles as devices, providers underneath (v2.0.0)

## Intent

Today every parking provider is its own config entry with its own vehicle
list. A license plate has to be entered (and later changed) once per
provider. The user wants each vehicle to be the central object: enter the
plate once, and every provider is checked for it automatically.

## Goals

- One config entry ("hub") for the whole integration.
- Vehicles are added as config subentries ("Fahrzeug hinzufügen" button
  on the integration card). Name and plate are entered exactly once.
- Each vehicle is its own device in Home Assistant.
- Every enabled provider is queried for every vehicle. Providers are
  enabled/disabled once, globally, not per vehicle.
- Per vehicle: entities per provider plus a per-vehicle total.

## Non-goals

- Choosing providers per vehicle.
- Migrating existing v1 config entries. The integration was released the
  same day; the user re-creates the setup once.
- New providers or changes to the FAIR PARKEN / Wemolo API clients.

## Anti-goals

- Any flow where the same plate has to be typed more than once.
- A query error that looks like "no open sessions" (existing rule, keep).
- One failing provider or vehicle hiding results of the others (existing
  error isolation, keep per vehicle × provider pair).

## Approaches considered

- **A: one entry, vehicles as config subentries (chosen).** Modern HA
  pattern for "one hub, several things underneath". Providers maintained
  in one place. Needs a newer minimum HA version.
- **B: one config entry per vehicle.** Works on older HA versions, but the
  provider selection has to be maintained per vehicle; adding a provider
  means editing every vehicle.
- Keeping one entry per provider with a shared vehicle list was dropped:
  it keeps the current confusion of devices-per-provider.

The user picked A.

## Design

### Config entry (hub)

- Only one entry allowed (`single_config_entry: true` in the manifest).
- Setup flow: select the enabled providers (multi-select of registered
  providers). The `mock` provider is not offered in the UI; tests create
  entries with it directly. If a selected provider has config fields, ask
  for them in a follow-up step (one step per such provider).
- Options flow (menu): enabled providers, provider settings, polling
  interval (global, default 30 min, 5–1440), aggregate sensors on/off.
- Storage: `entry.options` holds `providers: [ids]`,
  `provider_settings: {provider_id: {...}}`, `scan_interval`,
  `aggregate_sensors`.
- Config entry `VERSION = 2`. A v1 entry fails migration with a log
  message telling the user to remove and re-add the integration.
- The old "all providers" mode and the manual `ConfigEntry(...)`
  construction in the config flow are removed.

### Vehicle subentries

- Subentry type `vehicle`, fields: name (optional, defaults to plate) and
  plate (required).
- Plate is normalized (uppercase, trimmed) for storage and duplicate
  check; a duplicate plate within the entry is rejected with an error.
- Reconfigure flow on the subentry to change name and plate.
- Adding, changing or removing a vehicle reloads the entry.

### Devices and entities

- One device per vehicle: identifiers `(DOMAIN, subentry_id)`, name =
  vehicle name, model = plate. Entities are registered with
  `config_subentry_id` so HA groups them under the vehicle.
- Per vehicle and enabled provider: binary sensor "offen", sensor
  "anzahl", sensor "betrag" (existing attributes kept, e.g.
  `license_plate`, payment URL, deadline).
- Per vehicle total across providers: "offen", "anzahl", "betrag".
- Hub device "Parking Payment Monitor" (no subentry) keeps the optional
  aggregate sensors across all vehicles (`gesamt_*`).
- Entities use `has_entity_name`; resulting IDs look like
  `binary_sensor.kombi_fair_parken_offen` and `sensor.kombi_betrag`.
- Unique IDs are based on subentry id + provider id + suffix, not on the
  plate, so changing a plate keeps entity history.

### Coordinator

- One coordinator per entry. One provider instance per enabled provider.
- Each update queries all vehicle × provider pairs in parallel. Results
  keyed by `(subentry_id, provider_id)`; errors stay per pair and make
  only the affected entities unavailable.
- Events keep their names; payloads carry vehicle name, plate,
  provider id (existing fields stay).

### Release

- Version 2.0.0 in `manifest.json`, CHANGELOG entry marked as breaking
  (re-setup required), README and de/en translations updated.
- Minimum HA version in `hacs.json` raised to the first release that
  supports config subentries with UI for adding them (builder verifies
  the exact version).
- All existing test areas are adapted: config flow, subentry flow,
  options flow, coordinator, entities, parallel providers.

## Totals when a provider fails (user decision)

The integration must be fail-safe: a missed open session leads to fines.
So a total must never claim "nothing open" while a part of it is unknown.

Applies to the per-vehicle totals and to the hub `gesamt_*` sensors:

- **"offen" (binary):** on as soon as any successful provider reports an
  open session, regardless of errors elsewhere. If none reports one and
  at least one provider failed: unavailable. Off only if all providers
  answered and none reported an open session.
- **"anzahl" and "betrag":** unavailable as soon as any provider failed,
  because the sum would be too low. Otherwise the sum.
- Attributes list which providers (and for the hub, which vehicles)
  failed, so the reason is visible.

## Decisions made during review (author's calls, user may correct)

- **Auth errors are per pair.** `ConfigEntryAuthFailed` from one provider
  no longer aborts the whole entry; it is treated like any other error for
  that vehicle × provider pair. No reauth flow (no real provider needs
  credentials today).
- **Per-vehicle provider fields are dropped.** `vehicle_fields()` is
  removed from the provider interface and registry; the mock provider's
  `zone` field goes away. No real provider uses it.
- **Orphan cleanup.** On setup, entities and devices that no longer match
  an enabled provider or an existing vehicle are removed from the
  registries. History of removed vehicles/providers is not kept.
- **Plate handling.** The plate is stored uppercased and trimmed, as
  entered. The duplicate check compares plates with spaces and hyphens
  removed ("KO-AB 123" equals "KOAB123"). Providers keep doing their own
  normalization before querying.

## Left to the builder

- Exact minimum HA version (see Release).
- Internal module layout and helper names.
- Exact friendly-name wording of entities, as long as German suffixes
  "offen", "anzahl", "betrag" stay.
