# Vehicles as Devices (v2.0.0) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restructure the integration into one hub config entry with vehicles as config subentries, each vehicle a device, every enabled provider queried for every vehicle, with fail-safe totals.

**Architecture:** One config entry holds the enabled provider ids, provider settings, interval and aggregate flag in `options`. Vehicles are `vehicle` subentries (name, plate). One coordinator per entry queries all vehicle × provider pairs in parallel and returns results keyed by `(subentry_id, provider_id)`. A pure `totals` module computes per-vehicle and hub totals with the fail-safe rule.

**Tech Stack:** Python 3.13, Home Assistant custom integration (config subentries API), pytest + `pytest-homeassistant-custom-component==0.13.316`.

**Spec:** `docs/superpowers/specs/2026-12-10-vehicle-subentries-design.md`

## Global Constraints

- Version `2.0.0` in `manifest.json`; config entry `VERSION = 2`; no migration from v1 (migration returns `False` with a log message to remove and re-add).
- `single_config_entry: true` in `manifest.json`.
- Commits only with the repo-local git identity (already set, do not change it). Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- A query error must never look like "no open sessions".
- Entity suffixes stay German: `offen`, `anzahl`, `betrag`, hub: `gesamt_offen`, `gesamt_anzahl`, `gesamt_betrag`.
- Unique IDs are built from subentry id + provider id + suffix, never from the plate.
- `mock` provider is never offered in the UI.
- Run tests with `.venv/bin/python -m pytest` from the repo root.

## Review Focus

1. **Entry with zero vehicles** (fresh setup before the first "Fahrzeug hinzufügen"): setup must succeed, no `UpdateFailed`, only hub entities exist. Test in Task 3 (`test_no_vehicles_is_not_a_failure`).
2. **Plate changed via reconfigure:** entity unique IDs stay the same; session tracking is keyed by subentry, so no spurious "paid" event for the old plate's open session. Test in Task 6 (`test_reconfigure_plate_keeps_unique_ids`).
3. **Provider disabled in options:** its entities and pair results disappear after reload (orphan cleanup). Test in Task 5 (`test_disabled_provider_entities_removed`).
4. **Open session with unknown amount** (provider gives no `amount_due`): the "betrag" total is unknown (`None`) rather than a too-low number. Test in Task 2 (`test_total_amount_unknown_when_open_amount_missing`).
5. **Duplicate plate in another spelling** (`"ko-ab 123"` vs `"KOAB123"`): rejected in the vehicle subentry flow. Test in Task 4 (`test_duplicate_plate_other_spelling_rejected`).

---

## File Structure

- `const.py` – modify: new keys, remove v1-only keys.
- `models.py` – modify: `VehicleConfig` gains `subentry_id`; new `plate_key()`.
- `providers/base.py`, `providers/registry.py`, `providers/mock/__init__.py` – modify: drop `vehicle_fields`; mock gains per-plate error injection.
- `totals.py` – **create**: pure fail-safe total logic.
- `coordinator.py` – rewrite: multi-provider, pair-keyed results.
- `config_flow.py` – rewrite: hub flow, options flow, vehicle subentry flow.
- `__init__.py` – rewrite: setup with runtime data, orphan cleanup, migration guard.
- `entity.py` – **create**: shared device info / base entity.
- `binary_sensor.py`, `sensor.py` – rewrite: per pair, per vehicle total, hub aggregates.
- `strings.json`, `translations/en.json`, `translations/de.json`, `manifest.json`, `hacs.json`, `README.md`, `CHANGELOG.md`.
- Tests: `tests/conftest.py` rewrite; `tests/test_totals.py` new; `tests/test_coordinator.py`, `tests/test_config_flow.py`, `tests/test_options_flow.py`, `tests/test_entities.py`, `tests/test_parallel_providers.py`, `tests/test_provider_registry.py` adapted. `tests/test_fair_parken.py`, `tests/test_wemolo.py` unchanged.

---

### Task 1: Model, constants and provider interface cleanup

**Files:**
- Modify: `custom_components/parking_payment_monitor/const.py`, `models.py`, `providers/base.py`, `providers/registry.py`, `providers/mock/__init__.py`
- Test: `tests/test_provider_registry.py`, new `tests/test_models.py`

**Interfaces:**
- Produces:
  - `const.py`: `PROVIDERS = "providers"` (options, `list[str]`), `PROVIDER_SETTINGS = "provider_settings"` (options, `dict[str, dict[str, str]]` keyed by provider id), `SCAN_INTERVAL_MIN`, `AGGREGATE_SENSORS` (unchanged), `SUBENTRY_TYPE_VEHICLE = "vehicle"`, `VEHICLE_NAME = "name"`, `VEHICLE_PLATE = "plate"`, `HIDDEN_PROVIDERS = frozenset({"mock"})`. Remove `MODE_ALL_PROVIDERS`, `PROVIDER_ID`, `VEHICLES`.
  - `models.py`: `VehicleConfig(subentry_id: str, name: str, plate: str)` (dataclass, frozen); `plate_key(plate: str) -> str` – uppercase, strip, remove spaces and `-`.
  - `ProviderRegistry.describe(provider_id) -> tuple[str, list[ProviderConfigField], ProviderCapabilities]` (3-tuple, no vehicle fields).
  - `ProviderRegistry.selectable_providers() -> list[str]` – `available_providers()` minus `HIDDEN_PROVIDERS`.
  - `MockProvider.set_error(plate: str, err: Exception | None) -> None`; `get_open_sessions` raises the stored error for that plate; `reset()` clears errors too.

- [ ] **Step 1: Write failing tests**

```python
# tests/test_models.py
from custom_components.parking_payment_monitor.models import plate_key

def test_plate_key_normalizes_spelling():
    assert plate_key(" ko-ab 123 ") == "KOAB123"
    assert plate_key("KOAB123") == "KOAB123"
```

In `tests/test_provider_registry.py`: replace vehicle-field assertions with
`display, fields, caps = await ProviderRegistry.describe("mock")` and add:

```python
def test_selectable_providers_hide_mock():
    assert "mock" not in ProviderRegistry.selectable_providers()
    assert {"fair_parken", "wemolo"} <= set(ProviderRegistry.selectable_providers())

async def test_mock_error_injection():
    MockProvider.reset()
    MockProvider.set_error("HH-AB123", RuntimeError("down"))
    with pytest.raises(RuntimeError):
        await MockProvider({}).get_open_sessions("hh-ab123")
    MockProvider.reset()
    assert await MockProvider({}).get_open_sessions("HH-AB123") == []
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_models.py tests/test_provider_registry.py -v` – Expected: FAIL (ImportError `plate_key`, `selectable_providers` missing).
- [ ] **Step 3: Implement** the Produces items above; delete `vehicle_fields()` from base and mock; update mock docstring.
- [ ] **Step 4: Run** the same command – Expected: PASS. (Other test files will fail until later tasks; that is expected.)
- [ ] **Step 5: Commit** `refactor: drop per-vehicle provider fields, add plate_key and provider constants`

---

### Task 2: Fail-safe totals

**Files:**
- Create: `custom_components/parking_payment_monitor/totals.py`
- Test: `tests/test_totals.py`

**Interfaces:**
- Consumes: `CoordinatorResult` shape from Task 3 – only the fields `provider_id: str`, `vehicle_name: str`, `open_count: int | None`, `open_amount: float | None`, `currency: str | None`, `error: str | None`. To avoid an import cycle, `totals.py` defines a `Protocol` `PairResult` with these attributes.
- Produces:

```python
@dataclass(frozen=True)
class Total:
    is_open: bool | None      # None = unavailable
    count: int | None         # None = unavailable
    amount: float | None      # None = unavailable or unknown
    amount_available: bool    # False when any part failed
    currency: str | None
    failed: list[str]         # labels of failed parts

def compute_total(results: Iterable[PairResult], label: Callable[[PairResult], str]) -> Total
```

Rules (from the spec, verbatim intent):
- `is_open`: `True` if any result with `error is None` has `open_count > 0`; else `None` if any result has an error; else `False`. No results at all → `False`.
- `count`: `None` if any error; else sum of `open_count`.
- `amount`: `None` with `amount_available=False` if any error; else, if any successful result has `open_count > 0` and `open_amount is None` → `None` with `amount_available=True` (unknown); else rounded sum (2 decimals) of `open_amount or 0`, currency of the first result with an amount.
- `failed`: `label(r)` for each result with an error, in input order.

- [ ] **Step 1: Write failing tests** in `tests/test_totals.py` using a small local dataclass that satisfies `PairResult`:

```python
def test_open_wins_over_error():
    t = compute_total([R("fair_parken", count=1, amount=3.5), R("wemolo", error="x")], lbl)
    assert t.is_open is True and t.count is None and t.amount_available is False
    assert t.failed == ["wemolo"]

def test_no_open_with_error_is_unavailable():
    t = compute_total([R("fair_parken", count=0), R("wemolo", error="x")], lbl)
    assert t.is_open is None and t.count is None and t.amount is None

def test_all_ok_none_open():
    t = compute_total([R("fair_parken", count=0), R("wemolo", count=0)], lbl)
    assert (t.is_open, t.count, t.amount, t.failed) == (False, 0, 0.0, [])

def test_all_ok_sums():
    t = compute_total([R("a", count=1, amount=3.5), R("b", count=2, amount=4.25)], lbl)
    assert (t.is_open, t.count, t.amount, t.currency) == (True, 3, 7.75, "EUR")

def test_total_amount_unknown_when_open_amount_missing():
    t = compute_total([R("a", count=1, amount=None), R("b", count=0)], lbl)
    assert t.is_open is True and t.count == 1
    assert t.amount is None and t.amount_available is True

def test_empty_is_closed():
    t = compute_total([], lbl)
    assert (t.is_open, t.count, t.amount) == (False, 0, 0.0)
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_totals.py -v` – Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `totals.py` per the rules above.
- [ ] **Step 4: Run** same – Expected: PASS.
- [ ] **Step 5: Commit** `feat: add fail-safe total computation`

---

### Task 3: Multi-provider coordinator

**Files:**
- Modify: `custom_components/parking_payment_monitor/coordinator.py`
- Test: `tests/test_coordinator.py` (rewrite fixtures, keep existing behaviours: events, deadline, paid, error isolation)

**Interfaces:**
- Consumes: `VehicleConfig`, `plate_key` (Task 1).
- Produces:

```python
PairKey = tuple[str, str]  # (subentry_id, provider_id)

@dataclass(frozen=True)
class CoordinatorResult:  # existing fields plus:
    subentry_id: str
    provider_id: str
    # plate, vehicle_name, open_sessions, open_count, open_amount,
    # currency, last_success, error, attributes – unchanged meaning

class ParkingCoordinator(DataUpdateCoordinator[dict[PairKey, CoordinatorResult]]):
    def __init__(self, hass, providers: dict[str, ParkingProvider],
                 vehicles: list[VehicleConfig], scan_interval_min: int | None = None,
                 entry: ConfigEntry | None = None) -> None
    providers: dict[str, ParkingProvider]
    vehicles: list[VehicleConfig]
    def results_for_vehicle(self, subentry_id: str) -> list[CoordinatorResult]
    def all_results(self) -> list[CoordinatorResult]

def vehicles_from_entry(entry: ConfigEntry) -> list[VehicleConfig]  # from subentries of type "vehicle"
def scan_interval_from_options(options) -> int  # unchanged
```

Behaviour:
- `_async_update_data` runs all pairs with `asyncio.gather`; each pair catches every exception (including `ConfigEntryAuthFailed`) into an error result and fires `EVENT_UPDATE_ERROR`.
- Zero pairs (no vehicles or no providers) → return `{}`, no `UpdateFailed`.
- `UpdateFailed` only when there is at least one pair and all pairs failed.
- Session tracking keys become `f"{subentry_id}:{provider_id}:{session_id}"`, so renaming a plate does not fire "paid".
- Event payloads keep `provider`, `vehicle`, `license_plate` and session fields.
- Coordinator name `parking_payment_monitor`.

- [ ] **Step 1: Write failing tests** (rewrite `tests/test_coordinator.py` fixtures to `ParkingCoordinator(hass, {"mock": MockProvider({})}, [VehicleConfig("sub1", "Kombi", "HH-AB123")], 30)`). Results are read with key `("sub1", "mock")`. New tests:

```python
async def test_no_vehicles_is_not_a_failure(hass):
    coord = ParkingCoordinator(hass, {"mock": MockProvider({})}, [], 30)
    assert await coord._async_update_data() == {}

async def test_auth_error_is_isolated_per_pair(hass):
    MockProvider.reset()
    MockProvider.set_error("HH-AB123", ConfigEntryAuthFailed("bad"))
    coord = ParkingCoordinator(hass, {"mock": MockProvider({})},
        [VehicleConfig("s1", "Kombi", "HH-AB123"), VehicleConfig("s2", "Cabrio", "B-KL567")], 30)
    result = await coord._async_update_data()
    assert result[("s1", "mock")].error is not None
    assert result[("s2", "mock")].open_count == 0

async def test_all_pairs_failing_raises(hass): ...  # both plates set_error -> UpdateFailed

async def test_plate_change_no_paid_event(hass):
    # open session seen for ("s1","mock") with plate HH-AB123; new coordinator state
    # carries over _seen_sessions; vehicle s1 now plate HH-ZZ1 with same open session id
    # -> no EVENT_SESSION_PAID fired
```

Adapt all existing tests in the file to the pair key.

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_coordinator.py -v` – Expected: FAIL.
- [ ] **Step 3: Implement** coordinator per Produces/Behaviour.
- [ ] **Step 4: Run** same – Expected: PASS.
- [ ] **Step 5: Commit** `feat: query all vehicle and provider pairs in one coordinator`

---

### Task 4: Config flow, options flow, vehicle subentry flow

**Files:**
- Rewrite: `custom_components/parking_payment_monitor/config_flow.py`
- Modify: `strings.json`, `translations/en.json`, `translations/de.json`, `manifest.json` (`single_config_entry: true`)
- Test: `tests/test_config_flow.py`, `tests/test_options_flow.py` (rewrite)

**Interfaces:**
- Consumes: constants, `plate_key`, `ProviderRegistry.selectable_providers/describe/create_provider` (Task 1).
- Produces:
  - `ParkingPaymentMonitorConfigFlow(ConfigFlow, domain=DOMAIN)`, `VERSION = 2`.
    - `async_step_user`: form with `providers` multi-select (`cv.multi_select` over `selectable_providers()` → display names), at least one required (error `no_providers_selected`). Then `async_step_provider_settings` once per selected provider that has `config_fields()` (validate via `validate_configuration()`, error `invalid_configuration`). Then `async_create_entry(title="Parking Payment Monitor", data={}, options={PROVIDERS, PROVIDER_SETTINGS, SCAN_INTERVAL_MIN: 30, AGGREGATE_SENSORS: True})`.
    - `async_get_supported_subentry_types(cls, entry) -> {"vehicle": VehicleSubentryFlow}`.
  - `VehicleSubentryFlow(ConfigSubentryFlow)`: `async_step_user` and `async_step_reconfigure`, fields `name` (optional) and `plate` (required). Store `data={name, plate.strip().upper()}`, `title=name or plate`, `unique_id=plate_key(plate)`. Duplicate check: any other vehicle subentry of the entry with the same `plate_key` → error `duplicate_plate` on field `plate`. Reconfigure uses `async_update_and_abort`.
  - `ParkingOptionsFlow(OptionsFlow)`: menu `providers`, `provider_settings`, `interval`, `aggregate`, `done`. `providers` step = same multi-select; `provider_settings` steps through enabled providers with fields; `interval` as today (5–1440); `aggregate` = boolean.
  - Translation keys: config step `user` (`providers`), `provider_settings` (placeholder `{provider}`); subentry `vehicle` with steps `user`, `reconfigure`, error `duplicate_plate`, `initiate_flow.user = "Fahrzeug hinzufügen"` (de) / `"Add vehicle"` (en); options menu as above; abort `single_instance_allowed` handled by HA.

- [ ] **Step 1: Write failing tests**

```python
async def test_user_flow_creates_entry_with_selected_providers(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"providers": ["fair_parken", "wemolo"]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"][PROVIDERS] == ["fair_parken", "wemolo"]

async def test_user_flow_requires_a_provider(hass): ...  # [] -> errors {"base": "no_providers_selected"}
async def test_mock_not_offered(hass): ...  # "mock" not in schema options of step user
async def test_second_entry_aborts(hass): ...  # existing entry -> abort "single_instance_allowed"

async def test_add_vehicle_subentry(hass):
    entry = make_entry(vehicles=[]); entry.add_to_hass(hass)
    result = await hass.config_entries.subentries.async_init((entry.entry_id, "vehicle"), context={"source": "user"})
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"name": "Kombi", "plate": " hh-ab123 "})
    sub = next(iter(entry.subentries.values()))
    assert sub.data == {"name": "Kombi", "plate": "HH-AB123"} and sub.unique_id == "HHAB123"

async def test_duplicate_plate_other_spelling_rejected(hass):
    entry = make_entry(vehicles=[("Kombi", "KO-AB 123")]); entry.add_to_hass(hass)
    # add "ko-ab123" -> errors {"plate": "duplicate_plate"}

async def test_vehicle_name_defaults_to_plate(hass): ...  # name "" -> title "HH-AB123"
```

`tests/test_options_flow.py`: test each menu branch updates options (`providers`, `interval` = 45, `aggregate` = False, `provider_settings` with invalid key for mock → `invalid_configuration`).

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_config_flow.py tests/test_options_flow.py -v` – Expected: FAIL.
- [ ] **Step 3: Implement** flows and translations (en + de; `strings.json` equals `en.json`). Remove `_parse_vehicle_list`, all-providers mode and manual `ConfigEntry(...)` creation.
- [ ] **Step 4: Run** same – Expected: PASS.
- [ ] **Step 5: Commit** `feat: hub config flow with vehicle subentries`

---

### Task 5: Entry setup, migration guard, orphan cleanup

**Files:**
- Rewrite: `custom_components/parking_payment_monitor/__init__.py`
- Rewrite: `tests/conftest.py`
- Test: `tests/test_setup.py` (new)

**Interfaces:**
- Consumes: Tasks 1, 3, 4.
- Produces:
  - `@dataclass class RuntimeData: coordinator: ParkingCoordinator; providers: dict[str, ParkingProvider]; aggregate: bool` stored in `entry.runtime_data` (type alias `ParkingConfigEntry = ConfigEntry[RuntimeData]`). Remove `hass.data` usage and `get_coordinator`/`all_coordinators`/`aggregate_enabled`.
  - `async_setup_entry`: create every provider in `options[PROVIDERS]` with `options[PROVIDER_SETTINGS].get(pid, {})`; unknown provider ids are logged and skipped. Build coordinator with `vehicles_from_entry(entry)`, first refresh, remove orphans, forward platforms, update listener → reload.
  - `async_remove_orphans(hass, entry) -> None`: remove registry entities of this entry whose unique id is not in the expected set, and devices whose identifier `(DOMAIN, subentry_id)` no longer matches a vehicle subentry (hub device identifier `(DOMAIN, entry.entry_id)` is kept). Expected unique ids come from `entity.expected_unique_ids(entry)`.
  - `entity.py` (created here, extended in Task 6): `unique_id(subentry_id: str | None, provider_id: str | None, suffix: str) -> str` = `"_".join` of the non-None parts; `expected_unique_ids(entry) -> set[str]` = for each vehicle: `unique_id(sid, pid, s)` for every enabled provider and `s` in (`offen`, `anzahl`, `betrag`), plus `unique_id(sid, None, s)` for the totals; plus `unique_id(None, None, "gesamt_" + s)` when aggregate is on.
  - `async_migrate_entry(hass, entry) -> bool`: `entry.version < 2` → log error "Parking Payment Monitor 2.0 needs a new setup: remove the integration and add it again." and return `False`.
  - `conftest.make_entry(providers: list[str] = ["mock"], vehicles: list[tuple[str, str]] = [("Kombi", "HH-AB123")], options: dict | None = None) -> MockConfigEntry` with `version=2`, `subentries_data=[ConfigSubentryData(data={name, plate}, subentry_type="vehicle", title=name, unique_id=plate_key(plate))]`, provider settings `{"mock": {"api_key": "test-key"}}`. Autouse fixture calls `MockProvider.reset()`.

- [ ] **Step 1: Write failing tests** in `tests/test_setup.py`:

```python
async def test_setup_without_vehicles(hass):
    entry = make_entry(vehicles=[]); entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.LOADED

async def test_v1_entry_fails_migration(hass):
    entry = MockConfigEntry(domain=DOMAIN, version=1, data={"provider_id": "mock"}); entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.MIGRATION_ERROR

async def test_disabled_provider_entities_removed(hass):
    # setup with providers ["mock", "fair_parken"] (aioclient mocked to []),
    # then update options providers=["mock"], reload
    # -> no entity registry entry with unique id containing "_fair_parken_" remains

async def test_removed_vehicle_device_removed(hass):
    # remove subentry via hass.config_entries.async_remove_subentry -> device of that subentry gone
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_setup.py -v` – Expected: FAIL.
- [ ] **Step 3: Implement** `__init__.py`, `conftest.py` and the helper part of `entity.py` (`unique_id`, `expected_unique_ids`, see Produces). Platforms may stay minimal until Task 6, but must register entities with the unique ids from `unique_id()`.
- [ ] **Step 4: Run** same – Expected: PASS.
- [ ] **Step 5: Commit** `feat: hub entry setup with migration guard and orphan cleanup`

---

### Task 6: Entities per pair, per vehicle total, hub aggregates

**Files:**
- Modify: `custom_components/parking_payment_monitor/entity.py` (from Task 5)
- Rewrite: `binary_sensor.py`, `sensor.py`
- Test: `tests/test_entities.py`, `tests/test_parallel_providers.py` (rewrite)

**Interfaces:**
- Consumes: `RuntimeData`, `unique_id`, `expected_unique_ids` (Task 5), `CoordinatorResult`, `results_for_vehicle`, `all_results` (Task 3), `compute_total` (Task 2).
- Produces:
  - `entity.py`: `vehicle_device_info(entry, vehicle: VehicleConfig) -> DeviceInfo` (identifiers `{(DOMAIN, vehicle.subentry_id)}`, name = vehicle name, model = plate, `entry_type=SERVICE`); `hub_device_info(entry) -> DeviceInfo` (identifiers `{(DOMAIN, entry.entry_id)}`, name "Parking Payment Monitor").
  - All entities `_attr_has_entity_name = True`, `translation_key` per kind.
  - Per pair (vehicle × enabled provider): binary sensor `offen`, sensors `anzahl`, `betrag`. Name `"<Provider display name> offen|Anzahl|Betrag"` → entity ids like `binary_sensor.kombi_fair_parken_offen`. Available only when the pair result exists and has no error (as today). Attributes = result attributes.
  - Per vehicle total: binary sensor `offen`, sensors `anzahl`, `betrag` (unique id `subentry_id_offen` etc.) using `compute_total(results_for_vehicle(sid), label=lambda r: provider display name)`. Unavailable when the respective `Total` field is `None` **because of failure** (`is_open is None`, `count is None`, `amount_available is False`); `betrag` with `amount_available=True, amount=None` is available with state unknown. Attribute `failed_providers`.
  - Hub (only if `aggregate`): `gesamt_offen` (binary), `gesamt_anzahl`, `gesamt_betrag` over `all_results()`, label `"<vehicle name> / <provider>"`, attribute `failed`.
  - `async_setup_entry` of each platform adds hub entities with `async_add_entities(hub_entities)` and each vehicle's entities with `async_add_entities(vehicle_entities, config_subentry_id=vehicle.subentry_id)`.

- [ ] **Step 1: Write failing tests** (`tests/test_entities.py`):

```python
async def test_vehicle_device_and_entity_ids(hass):
    entry = make_entry(); entry.add_to_hass(hass); await setup(hass, entry)
    assert hass.states.get("binary_sensor.kombi_mock_parken_offen").state == "off"
    assert hass.states.get("binary_sensor.kombi_offen").state == "off"
    dev = dr.async_get(hass).async_get_device({(DOMAIN, sub_id(entry, "Kombi"))})
    assert dev.name == "Kombi" and dev.model == "HH-AB123"

async def test_vehicle_total_open_wins_over_error(hass):
    # providers mock + fair_parken; fair_parken POST raises ClientError; mock has 1 open session
    # -> binary_sensor.kombi_offen "on", sensor.kombi_anzahl "unavailable"

async def test_vehicle_total_unavailable_when_nothing_open_and_error(hass):
    # mock 0 sessions, fair_parken error -> binary_sensor.kombi_offen "unavailable"

async def test_reconfigure_plate_keeps_unique_ids(hass):
    # reconfigure subentry plate HH-AB123 -> HH-ZZ1; after reload the registry entry
    # for binary_sensor.kombi_mock_parken_offen has the same unique_id as before

async def test_hub_aggregates_and_toggle(hass):
    # two vehicles with 5.0 and 7.5 open -> sensor.parking_payment_monitor_gesamt_betrag == "12.5";
    # options aggregate False -> hub entities absent
```

Port the remaining existing entity tests (attributes, unavailable on provider error, monetary unit) to the new IDs. `tests/test_parallel_providers.py`: one vehicle, providers `fair_parken` (aioclient-mocked) + `mock`, both pair entities update independently.

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_entities.py tests/test_parallel_providers.py -v` – Expected: FAIL.
- [ ] **Step 3: Implement** `entity.py`, `binary_sensor.py`, `sensor.py`; add entity translation keys to `strings.json` and both translations.
- [ ] **Step 4: Run** full suite `.venv/bin/python -m pytest` – Expected: all PASS.
- [ ] **Step 5: Commit** `feat: vehicle devices with per-provider and fail-safe total entities`

---

### Task 7: Docs, version, release metadata

**Files:**
- Modify: `manifest.json` (`version` `2.0.0`), `hacs.json` (`homeassistant` minimum), `README.md`, `CHANGELOG.md`

- [ ] **Step 1: Determine the minimum HA version.** Find the first Home Assistant release where integrations can offer config subentries with the "add" button in the UI (HA developer docs / release notes, search "config subentries"). Set `hacs.json` `"homeassistant"` to that `YYYY.M.0`. If it cannot be confirmed, use `"2025.3.0"` and say so in the final report.
- [ ] **Step 2: README:** replace setup/options sections: add integration → select providers; "Fahrzeug hinzufügen" per vehicle; options menu; entity table (per provider, per vehicle total, hub `gesamt_*`); fail-safe rule for totals in one paragraph; update automation example to `binary_sensor.kombi_offen`; note that totals become unavailable instead of "aus" when a provider fails. Remove the per-provider-entry text.
- [ ] **Step 3: CHANGELOG:** new `## 2.0.0 (2026-12-10)` section headed "**Breaking:** remove the integration and add it again after updating." listing: vehicles as devices via "Add vehicle"; one entry for all providers; fail-safe totals; auth errors isolated per vehicle and provider; removed per-provider entries and per-vehicle provider fields.
- [ ] **Step 4: Verify** `.venv/bin/python -m pytest` – all pass; `python -m json.tool` on `manifest.json`, `hacs.json`, `strings.json`, both translations – valid.
- [ ] **Step 5: Commit** `docs: describe vehicle-based setup for 2.0.0`
- [ ] **Step 6: Push and check CI** `git push`, then `gh run list --limit 2` until Validate (hassfest + HACS) and Tests are `success`. Release `v2.0.0` is **not** created in this plan; ask the user first.
