# Parking Payment Monitor

Eine Home-Assistant-Custom-Integration, die regelmäßig prüft, ob für
konfigurierte Kfz-Kennzeichen offene, noch nicht bezahlte Parkvorgänge
bei verschiedenen Parkplatzbetreibern existieren.

Die Architektur ist vollständig anbieterunabhängig: Jeder Parkplatz-
betreiber ist ein eigenes Provider-Modul. Neue Anbieter können ohne
Änderungen an Coordinator, Sensoren oder Config Flow hinzugefügt werden.

**Unterstützte Anbieter**

| Anbieter | Abfrage | Beträge | Zahlungsfrist | Bezahl-Link |
|---|---|---|---|---|
| FAIR PARKEN | Kennzeichen | ja (`price`) | ja (`paidUntil`) | ja |
| Wemolo | Kennzeichen | ja (`parking_price`) | ja (`payment_deadline`) | ja |
| Mock (Test/Referenz) | Kennzeichen | ja | ja | ja |

\* Der Betrag kann `0` sein, wenn z. B. ein Gutschein hinterlegt ist
(`hasVoucher`) oder ein Tagesschwellwert erreicht wurde. Der
Bezahl-Link führt direkt in die offizielle Bezahloberfläche.

## Installation (HACS)

1. HACS in Home Assistant installieren (falls nicht vorhanden).
2. In HACS: **⋯ → Custom Repositories**, Repository `floppyxyz/park-monitor`
   als Typ **Integration** hinzufügen.
3. **Parking Payment Monitor** installieren.
4. Home Assistant neu starten.

Alternativ manuell: den Ordner `custom_components/parking_payment_monitor`
aus diesem Repository in das `custom_components/`-Verzeichnis der
Home-Assistant-Installation kopieren und neu starten.

## Konfiguration über die Oberfläche

Voraussetzung: Home Assistant 2025.4 oder neuer (Config Subentries).

1. **Einstellungen → Geräte & Dienste → Integration hinzufügen** →
   **Parking Payment Monitor**.
2. Anbieter auswählen (Mehrfachauswahl, z. B. FAIR PARKEN und Wemolo).
   Die Anbieter werden einmalig für die gesamte Integration gewählt;
   es gibt nur einen Eintrag „Parking Payment Monitor". Das
   Abfrageintervall beträgt zunächst **30 Minuten**.
3. In der Integrationskarte **Fahrzeug hinzufügen** wählen und pro
   Fahrzeug ausfüllen:
   - **Name** (optional, z. B. `Kombi`; ohne Name wird das Kennzeichen
     verwendet)
   - **Kennzeichen** (Pflicht, z. B. `HH-AB123`)

   Jedes Fahrzeug ist ein eigenes Gerät (Config Subentry) und wird bei
   allen gewählten Anbietern abgefragt. Ein Fahrzeug kann über
   **Fahrzeug bearbeiten** geändert werden. Dasselbe Kennzeichen kann nur
   einmal angelegt werden – in jeder Schreibweise
   (`HH-AB123`, `hh ab 123`, `HHAB123`).

**Nachträglich ändern:** In der Integrationskarte **Konfigurieren**
wählen. Das Menü bietet:

- **Anbieter wählen** – ausgewählte Anbieter ändern.
- **Anbieter-Einstellungen ändern** – nur wenn ein Anbieter eigene
  Felder deklariert (z. B. API-Schlüssel).
- **Abfrageintervall ändern** – in Minuten (5–1440, Standard 30).
- **Summen-Sensoren** – die Gesamt-Entitäten über alle Fahrzeuge ein-
  oder ausschalten (standardmäßig eingeschaltet).
- **Fertig** – Menü beenden.

Änderungen laden die Integration automatisch neu.

**Upgrade von 1.x:** Die Version 2.0 ist nicht abwärtskompatibel. Alte
Einträge starten nicht mehr (Hinweis im Log). Integration entfernen und
neu hinzufügen.

## Entitäten

Beispiel für das Fahrzeug „Kombi" (jedes Fahrzeug ist ein Gerät).

Pro Anbieter und Fahrzeug (hier FAIR PARKEN; analog `wemolo`):

| Entität | Bedeutung |
|---|---|
| `binary_sensor.kombi_fair_parken_offen` | `on` = mind. ein offener Vorgang, `off` = Abfrage erfolgreich ohne offene Vorgänge, `unavailable` = Abfrage fehlgeschlagen |
| `sensor.kombi_fair_parken_anzahl` | Anzahl offener Vorgänge |
| `sensor.kombi_fair_parken_betrag` | Offener Gesamtbetrag (falls der Anbieter Beträge liefert) |

Pro Fahrzeug über alle Anbieter (Summe):

| Entität | Bedeutung |
|---|---|
| `binary_sensor.kombi_offen` | Mind. ein offener Vorgang bei irgendeinem Anbieter |
| `sensor.kombi_anzahl` | Gesamtzahl offener Vorgänge |
| `sensor.kombi_betrag` | Gesamter offener Betrag |

Attribut der Fahrzeug-Summen: `license_plate`.

Warum eine Summe `unavailable` ist, zeigt der Diagnose-Sensor
`sensor.kombi_fehler`: Er ist immer verfügbar, sein Zustand ist die
Anzahl fehlgeschlagener Anbieter, die Attribute `failed_providers` und
`errors` nennen Anbieter und Fehlertext. (Home Assistant blendet
Attribute nicht verfügbarer Entitäten aus, daher stehen sie nicht an
den Summen.) Fällt die gesamte Abfrage aus, zählen alle aktivierten
Anbieter als fehlgeschlagen.

Optional (Option **Summen-Sensoren**, standardmäßig an) über alle
Fahrzeuge:

| Entität | Bedeutung |
|---|---|
| `binary_sensor.parking_payment_monitor_gesamt_offen` | Mind. ein offener Vorgang |
| `sensor.parking_payment_monitor_gesamt_anzahl` | Gesamtzahl offener Vorgänge |
| `sensor.parking_payment_monitor_gesamt_betrag` | Gesamter offener Betrag |
| `sensor.parking_payment_monitor_gesamt_fehler` | Diagnose: Anzahl fehlgeschlagener Fahrzeug/Anbieter-Paare, Attribut `failed` („Fahrzeug / Anbieter“) |

**Ausfallsichere Summen:** „offen" ist `on`, sobald irgendein Anbieter
einen offenen Vorgang meldet. Meldet keiner einen und ist mindestens
ein Anbieter fehlgeschlagen (oder ein aktivierter Anbieter noch
unbekannt), ist die Summe `unavailable` – nie `off`; `off` gibt es nur,
wenn alle Anbieter geantwortet haben. „Anzahl" und „Betrag" sind
`unavailable`, sobald ein Anbieter fehlgeschlagen ist; „Betrag" ist
`unknown`, wenn ein offener Vorgang keinen Betrag hat.
Authentifizierungsfehler betreffen nur die jeweilige Kombination aus
Fahrzeug und Anbieter.

Attribute der Anbieter-Entitäten (soweit verfügbar): `provider`,
`license_plate`, `location`, `started_at` (Einfahrt), `ended_at`
(Ausfahrt), `duration_seconds`, `amount_due`, `payment_deadline`,
`payment_url`, `status`, `last_success` (letzte erfolgreiche Abfrage)
und `all_open_sessions`.

## Automatisierungen (Events)

Die Integration feuert folgende Events auf dem Home-Assistant-Event-Bus:

| Event | Wann |
|---|---|
| `parking_payment_monitor_open_session` | Neuer offener Parkvorgang erkannt |
| `parking_payment_monitor_session_paid` | Bekannter offener Vorgang ist nicht mehr offen (bezahlt/gestundet) |
| `parking_payment_monitor_payment_deadline` | Zahlungsfrist läuft in unter 12 Stunden ab |
| `parking_payment_monitor_update_error` | Abfrage fehlgeschlagen |

Jedes Event enthält `provider`, `vehicle`, `license_plate` und
(außer beim Fehler-Event) die Sitzungsfelder. Doppelte Benachrichtigungen
bei wiederholten Abfragen werden unterdrückt: Pro Sitzung gibt es genau
ein `open_session`-Event und höchstens ein `payment_deadline`-Event.
Ein Neustart oder ein Neuladen der Integration (Fahrzeug hinzufügen,
ändern oder entfernen, Optionen ändern) setzt die Sitzungsverfolgung
zurück: `open_session` (und ggf. `payment_deadline`) werden dann für noch
offene Vorgänge einmal erneut ausgelöst.

**Beispiel: Benachrichtigung bei neuem offenen Parkvorgang**

```yaml
alias: "Offener Parkvorgang erkannt"
triggers:
  - trigger: event
    event_type: parking_payment_monitor_open_session
actions:
  - action: notify.mobile_app
    data:
      title: "{{ trigger.event.data.vehicle }} hat einen offenen Parkvorgang"
      message: >
        {{ trigger.event.data.provider }} – Kennzeichen {{ trigger.event.data.license_plate }}.
        Bezahlen: {{ trigger.event.data.payment_url or 'kein Link verfügbar' }}
```

**Beispiel: Bezahlte Vorgänge protokollieren**

```yaml
alias: "Parkvorgang bezahlt"
triggers:
  - trigger: event
    event_type: parking_payment_monitor_session_paid
actions:
  - action: logbook.log
    data:
      name: "Parking Payment Monitor"
      message: >
        {{ trigger.event.data.vehicle }}: Vorgang {{ trigger.event.data.session_id }}
        bei {{ trigger.event.data.provider }} ist nicht mehr offen.
```

**Beispiel: Zustandsbasierte Erinnerung**

```yaml
alias: "Parken noch offen nach 24h"
triggers:
  - trigger: time
    at: "18:00:00"
conditions:
  - condition: state
    entity_id: binary_sensor.kombi_offen
    state: "on"
actions:
  - action: notify.mobile_app
    data:
      message: "Achtung: Es gibt noch einen offenen Parkvorgang (Kombi)."
```

Fällt ein Anbieter aus, wird `binary_sensor.kombi_offen` `unavailable`
statt `off` – die Bedingung oben löst dann bewusst nicht fälschlich
„alles in Ordnung" aus.

Manuelles Aktualisieren einzelner Entitäten funktioniert über den
Standard-Service `homeassistant.update_entity`.

## Provider-Schnittstelle

Zentrale Abstraktion in
`custom_components/parking_payment_monitor/providers/base.py`:

```python
class ParkingProvider(ABC):
    def __init__(self, config: ConfigType) -> None: ...
    @property
    @abstractmethod
    def provider_id(self) -> str: ...        # z. B. "fair_parken"
    @property
    @abstractmethod
    def display_name(self) -> str: ...        # z. B. "FAIR PARKEN"
    @property
    def capabilities(self) -> ProviderCapabilities: ...
    def config_fields(self) -> list[ProviderConfigField]: ...
    def vehicle_fields(self) -> list[ProviderConfigField]: ...
    async def validate_configuration(self) -> bool: ...
    @abstractmethod
    async def get_open_sessions(self, license_plate: str) -> list[ParkingSession]: ...
    async def async_unload(self) -> None: ...
```

Kontraktpunkte:

- `get_open_sessions` gibt bei Erfolg die offenen Vorgänge als
  normalisierte `ParkingSession`-Modelle zurück; „kein Vorgang" ist eine
  leere Liste, echte Fehler werden als Exception geworfen. Der
  Coordinator unterscheidet beides – Fehler erscheinen nie als
  „keine offenen Vorgänge".
- Optionale Felder der `ParkingSession` (`location`, `amount_due`,
  `payment_deadline`, `payment_url`, …) bleiben `None`, wenn der
  Anbieter sie nicht liefert.
- `config_fields()` deklariert anbieterpezifische Einstellungen
  (API-Schlüssel, Zugangsdaten, …); der Config Flow rendert sie
  automatisch – der Kern bleibt anbieterfrei.
- `ProviderCapabilities` (`supports_payment_deadline`,
  `supports_location`, `supports_payment_url`,
  `supports_multiple_sessions`, `supports_amounts`,
  `supports_durations`) beschreibt den Funktionsumfang.
- Statuswerte: `unpaid`, `paid`, `pending`, `unknown` – offen sind
  `unpaid` und `pending`; weitere Status können ergänzt werden.

### Neuen Anbieter hinzufügen (Schritt für Schritt)

1. Ordner anlegen:
   `custom_components/parking_payment_monitor/providers/<anbieter>/`
   mit `__init__.py` (Factory `async_create_provider(config)`),
   `provider.py` (Kasse, von `ParkingProvider`) und optional `api.py`
   (HTTP-Client).
2. In `provider.py` die API-Antworten in `ParkingSession`-Objekte
   übersetzen.
3. In `providers/registry.py` eine Zeile registrieren:

   ```python
   ProviderRegistry.register(
       "<anbieter>",
       "custom_components.parking_payment_monitor.providers.<anbieter>",
   )
   ```

4. Fertig. Der Anbieter erscheint automatisch im Config Flow, eigene
   Konfigurationsfelder werden dynamisch abgefragt, Entitäten und
   Events funktionieren ohne weitere Anpassung.

Als Vorlage dient `providers/mock/` – eine vollständige Referenz-
implementierung mit Beispiel-Konfigurationsfeldern und Tests.
Die `tests/` zeigen, wie die Erweiterbarkeit geprüft wird.

## Bekannte Einschränkungen

- **FAIR PARKEN:** Der gemeldete `price` kann `0` sein (Gutschein,
  bezahlt bis `paidUntil`, Maximaltarif) – der Sensor zeigt dann
  `0.0 €`, der Vorgang bleibt aber bis zum Verschwinden aus der
  Suche als offen markiert. Der Bezahl-Link
  (`pay.fairparken.com/#/plate/<kennzeichen>`) öffnet die offizielle
  Bezahloberfläche mit vorbefülltem Kennzeichen.
- **Events über Neustarts:** „Bezahlt"-Events werden nur für
  Sitzungen erkannt, die im selben Home-Assistant-Lauf als offen
  gesehen wurden. Nach einem Neustart wird für noch offene Vorgänge
  das `open_session`-Event einmal erneut ausgelöst (entspricht
  „Neu erkannt").
- **Keine automatische Bezahlung** – ausdrücklich nicht vorgesehen.

## FAIR-PARKEN-API (Referenz)

Analyse der offiziellen Bezahloberfläche `https://pay.fairparken.com`
(Angular-SPA „FreeFlowWebClient"):

- `POST /api/AnprResults/AnprResultSearch` mit
  `{"plate": "HHAB123", "voucherCode": ""}` → JSON-Array der offenen
  Vorgänge. Keine Authentifizierung, keine Tokens, öffentliches
  Formular der Nachlösefunktion. Leeres Array = kein offener Vorgang.
- `anprResult` liefert (live beobachtet, 2026-10-29): `plate`,
  `quotaID`, `quotaAddress` (Standort), `quotaAddition`, `areaGkz`,
  `tariffId`, `realUTC_IN/OUT` (Einfahrt/Ausfahrt), `price` /
  `originalPrice` (offener Betrag), `paidUntil` (bezahlt bis /
  Zahlungsfrist), `hasVoucher`, `voucherValue`, `readingId`,
  `resultId`.
- Die eigentliche Zahlung läuft über `POST /api/Orders/{areaGkz}` und
  Adyen (`api/Payment/...`). Diese Endpunkte werden von der
  Integration bewusst **nicht** genutzt – die Zahlung bleibt im
  offiziellen Bezahl-UI des Anbieters.
- HTTP 429 wird als Rate-Limit-Fehler behandelt (`Retry-After`
  ausgewertet); pro Abfrageintervall wird nur eine Anfrage pro
  Kennzeichen gesendet.

### Wemolo-API (Referenz)

Analyse der offiziellen Bezahloberfläche `https://pay.wemolo.de`
(React-App, Backend „park-depot"):

- GraphQL-Endpoint: `POST https://hasura.prod.park-depot.de/v1/graphql`
  (aus dem App-Bundle, `VITE_HASURA_URL`), öffentlich, ohne
  Authentifizierung – dieselbe Abfrage, die das Kennzeichen-Formular
  auf `pay.wemolo.de` nutzt.
- Query `B2CGetOpenOrders($plates: [String!]!)` →
  `b2c_get_open_orders(plates:)` liefert je Order: `order`
  (`order_id`, `plate`, `start_date`, `end_date`, `status`), `lot`
  (`name`, `address`), `price` (`currency`, `parking_price`,
  `payment_deadline`, `price_valid_until`).
- Order-Status: `INCOMPLETE`, `UNPAID`, `UNPAID_ENFORCEABLE`,
  `PENDING`, `PAID`. Offen sind alle außer `PAID`; die Integration
  filtert nicht offene Orders heraus.
- Die Zahlung läuft über Adyen in der offiziellen App und wird von
  der Integration nicht genutzt.
- 429 → Rate-Limit-Fehler mit `Retry-After`.


## Tests

```bash
python -m venv .venv
.venv/bin/pip install homeassistant pytest-homeassistant-custom-component pytest pytest-asyncio
.venv/bin/python -m pytest tests/
```

Abgedeckt: Provider-Registry, FAIR-PARKEN-API inkl. Normalisierung und
Fehlerfällen, Coordinator (Events, Fehlerisolation, Aggregation),
mehrere Fahrzeuge und Anbieter, ausfallsichere Summen, Entitäten und
Statuswechsel, Config Flow, Fahrzeug-Subentries und Options Flow.
