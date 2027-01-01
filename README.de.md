# Arcadia LumenIZE

Deutsch | [English](README.md)

Benutzerdefinierte Home-Assistant-Integration für Arcadia / LumenIZE BLE LED Bars.

Diese Integration unterstützt Arcadia / LumenIZE LED Bars lokal über Bluetooth und stellt sie in Home Assistant als `light`-Entität bereit.

## Funktionen

- Verbindung zu Arcadia / LumenIZE BLE LED Bars über Home Assistant Bluetooth
- Stellt das Gerät als `light`-Entität bereit
- Unterstützt die Steuerung der Helligkeit
- Schalter `Auto`, damit die Lampe ihrem eigenen Zeitplan folgt
- Auswahl `Zeitplan` für die sieben Modi der LumenIZE-App
- Lesen, Bearbeiten, Kopieren und Leeren der fünf benutzerdefinierten Zeitpläne
- Synchronisiert die Uhr der Lampe mit Home Assistant
- Schalter `Passwortsperre` und Festlegen des Lampenpassworts, wie beim Schloss in der App
- Automatische Erkennung über Bluetooth, wenn das Gerät verbindbar ist
- Manuelle Einrichtung über die Bluetooth-MAC-Adresse des Geräts

## Voraussetzungen

- Home Assistant 2025.7.0 oder neuer
- Aktivierte Bluetooth-Unterstützung
- Installierte und laufende `bluetooth`-Integration

## Installation

### Installation über HACS

1. Stelle sicher, dass HACS in deiner Home-Assistant-Instanz installiert ist.
2. Füge dieses Repository als benutzerdefiniertes Repository zu HACS hinzu, falls es dort noch nicht verfügbar ist.
3. Installiere die Integration `Arcadia LumenIZE` in HACS unter `Integrationen`.
4. Starte Home Assistant nach der Installation neu.
5. Füge die Integration unter Einstellungen > Geräte & Dienste > Integrationen hinzu.

[![Öffne deine Home-Assistant-Instanz und dieses Repository im Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=amykincaid&repository=ha-arcadia-lumenize&category=integration)

### Manuelle Installation

1. Kopiere den Ordner `custom_components/arcadia_lumenize` in das Verzeichnis `config/custom_components/` deiner Home-Assistant-Installation.
2. Starte Home Assistant neu.
3. Öffne Home Assistant und gehe zu Einstellungen > Geräte & Dienste > Integrationen.
4. Klicke auf `Integration hinzufügen` und suche nach `Arcadia LumenIZE`.
5. Folge der Einrichtung, um deine BLE LED Bar hinzuzufügen.

## Konfiguration

### Automatische Bluetooth-Erkennung

Wenn Home Assistant deine Arcadia / LumenIZE BLE LED Bar erkennt, kannst du sie direkt über den Erkennungsdialog hinzufügen. Erkannt werden verbindbare Geräte, deren Bluetooth-Name mit `Arcadia` beginnt und die die Hersteller-ID `20808` senden. Die Erkennung hängt nicht von angekündigten Service-UUIDs oder einem Präfix der Herstellerdaten ab.

### Manuelle Einrichtung

Wenn das Gerät nicht automatisch erkannt wird, gib bei der Einrichtung seine Bluetooth-MAC-Adresse manuell ein.

### Lampentyp

Wähle bei der Einrichtung oder später unter Konfigurieren > Einstellungen zwischen LumenIZE LED Bar und LumenIZE Pro T5 UVB. Bei erkannten Lampen wird der Typ anhand des Bluetooth-Namens vorausgewählt (`Arcadia1` für die LED Bar, `Arcadia2` für die Pro T5) und kann geändert werden. Der Typ bestimmt auch, wie Prozentwerte in Zeitplänen umgerechnet werden. Prüfe deshalb vor dem Bearbeiten eines Zeitplans, ob er zu deiner Lampe passt.

### Passwort der Lampe

Das vierstellige Lampenpasswort kann bei der Einrichtung und später unter Einstellungen > Geräte & Dienste > Arcadia LumenIZE > Konfigurieren > Passwort angegeben werden. Das Augensymbol zeigt es an. Nicht alle Lampen unterstützen eigene Passwörter. Lasse den Standardwert `1234` unverändert, sofern du für die Lampe nicht in der LumenIZE-App ein eigenes Passwort vergeben hast. Das aktuelle Passwort muss mit dem der Lampe übereinstimmen; eine Änderung dieser Einstellung ändert nicht das Passwort auf der Lampe. Wie du dieses änderst, steht unter [Passwortsperre](#passwortsperre). Lehnt eine geschützte Lampe das Passwort ab, zeigt der Sensor `BLE Status` den Wert `password_rejected` und es werden keine Befehle gesendet.

### Verbindungsmodus

Wähle bei der Einrichtung und später in den Integrationsoptionen für jedes Gerät die BLE-Verbindungsstrategie. Dort kannst du auch die regelmäßige Statusabfrage und ihr Intervall einstellen. Die Statusabfrage ist hilfreich, wenn die Lampe auch durch eine andere Steuerung oder die offizielle App verändert werden kann.

#### Dauerhafte Verbindung

`Dauerhaft verbunden` hält eine langfristige BLE-Verbindung und stellt sie bei Bedarf automatisch wieder her.

Vorteile:

- Befehle können gesendet werden, ohne auf eine neue BLE-Verbindung zu warten.
- Die Integration kann eine dauerhaft verfügbare Verbindung halten und das Gerät direkter überwachen.

Nachteile:

- Die Verbindung bleibt aktiv und kann mehr Bluetooth-Ressourcen beanspruchen.
- Eine schwache oder instabile Bluetooth-Verbindung kann wiederholte Verbindungsabbrüche und Neuverbindungsversuche verursachen.
- Wenn sich der Bluetooth-Controller der Lampe aufhängt, ist die Lampe möglicherweise erst nach einem Zurücksetzen wieder über Bluetooth auffindbar.

#### Temporäre Verbindung

`Temporär verbinden (bei Befehl)` verbindet sich beim Senden eines Befehls und trennt die Verbindung nach einer kurzen Leerlaufzeit wieder.

Vorteile:

- Bluetooth wird nur belegt, während die Lampe gesteuert wird.
- Eine möglicherweise instabile dauerhafte Verbindung wird vermieden.
- Der Modus kann eine hilfreiche Alternative sein, wenn die dauerhafte Verbindung wiederholt abbricht.

Nachteile:

- Befehle können etwas länger dauern, da zunächst eine Verbindung aufgebaut werden muss.
- Die Lampe ist nicht dauerhaft verbunden. Zustandsaktualisierungen hängen daher von der Statusabfrage und dem eingestellten Abfrageintervall ab.

### Stabilität und Wiederherstellung der Bluetooth-Verbindung

Der Bluetooth-Controller der Lampe scheint eine sehr gute und stabile Bluetooth-Verbindung zu benötigen. Bei unzureichender Signalqualität oder Störungen kann die Verbindung abbrechen und die Lampe möglicherweise nicht mehr über Bluetooth auffindbar sein. Trenne die Lampe in diesem Fall kurz vom Strom und schließe sie wieder an, um den Bluetooth-Controller zurückzusetzen.

Wenn dies bei `Dauerhaft verbunden` wiederholt auftritt, stelle das Gerät in den Integrationsoptionen auf `Temporär verbinden (bei Befehl)` um. Prüfe auch die Platzierung und Reichweite des Bluetooth-Adapters sowie mögliche Störquellen.

### Link auf der Geräteseite

Der Link zum Besuchen des Geräts auf seiner Geräteseite öffnet die Integrationsseite von Arcadia LumenIZE. Wähle dort **Konfigurieren**, um Einstellungen zu ändern, Zeitpläne zu verwalten oder das Lampenpasswort festzulegen.

## Auto und Zeitpläne

> Die Befehle für Auto, Uhr und Zeitpläne stammen von [bini74/lumenize](https://github.com/bini74/lumenize). Das Ein- und Ausschalten von Auto, der Wechsel zwischen benutzerdefinierten Zeitplänen sowie das Lesen und Schreiben eines benutzerdefinierten Zeitplans wurden an einer Pro T5 und einer Jungle Dawn LED Bar bestätigt. Light Cycle 1 und 2 sowie die Wiederherstellung nach fehlgeschlagenen Schreibvorgängen wurden **nur mit einer simulierten Lampe getestet**. Prüfe die Lampe nach der Verwendung dieser Funktionen, insbesondere über einem Tier.

Die Lampe speichert ihre Zeitpläne selbst und folgt ihnen auch ohne Home Assistant. Sie erlaubt nur eine Bluetooth-Verbindung; schließe deshalb zuerst die LumenIZE-App.

### Auto-Schalter und Zeitplanauswahl

- Bei eingeschaltetem **Auto** folgt die Lampe dem gewählten Zeitplan. Beim Ausschalten von Auto behält sie die Helligkeit des laufenden benutzerdefinierten Zeitplans bei. Ist diese Helligkeit nicht bekannt, etwa bei einem Light Cycle, wird die Lampe ausgeschaltet. Der Schalter zeigt den von der Lampe gemeldeten Zustand und ist bis zur ersten Statusmeldung unbekannt.
- Mit **Zeitplan** wählst du zwischen `Light Cycle 1`, `Light Cycle 2` und `Custom Schedule 1` bis `Custom Schedule 5`, die in der App Custom Mode 1 bis 5 heißen. Bei eingeschaltetem Auto wechselt die Lampe sofort den Zeitplan. Bei ausgeschaltetem Auto wird die Auswahl nur vorgemerkt, bis du Auto einschaltest.
- Die Bedienung über die Licht-Entität schaltet Auto aus, wie in der App. Beim erneuten Einschalten von Auto wird wieder der gewählte Zeitplan verwendet.
- Wird Auto ausgeschaltet, während der Zeitplan bei 0 % steht, bleibt die Lampe aus.

Bei eingeschaltetem Auto meldet die Lampe nicht ihre tatsächliche Helligkeit, sondern nur die zuletzt manuell eingestellte. Die Lampe blendet schrittweise von einem Zeitplanschritt zum nächsten. Die Licht-Entität zeigt deshalb eine aus dem Zeitplan und der Uhr von Home Assistant berechnete Helligkeit an, die etwa alle 30 Sekunden aktualisiert wird. Sie geht von einem gleichmäßigen Übergang aus und kann daher leicht von der tatsächlichen Helligkeit abweichen. Nach dem letzten Schritt des Tages zeigt sie dessen Helligkeit bis zum ersten Schritt des nächsten Tages; ein Übergang über Mitternacht wurde an einer Lampe nicht überprüft. Bei Light Cycle 1 und 2 ist das Licht `unknown`, weil diese Zeitpläne nicht gelesen werden können. Der laufende Zeitplan wird etwa alle 15 Minuten erneut gelesen, sodass Änderungen aus der App verzögert erscheinen.

Bei eingeschaltetem Auto wird der Status im dauerhaften Modus etwa alle 30 Sekunden aktualisiert. Der temporäre Modus verwendet seine eigene Einstellung für die Statusabfrage; ohne Abfrage werden Änderungen außerhalb von Home Assistant nicht bemerkt.

### Einen Zeitplan bearbeiten

Gehe zu Einstellungen > Geräte & Dienste > Arcadia LumenIZE > Konfigurieren > Zeitpläne. Zuerst werden alle benutzerdefinierten Zeitpläne von der Lampe gelesen, was einen Moment dauert. Die Liste zeigt an, wie viele Schritte jeder Zeitplan enthält oder ob er leer ist. Wähle einen Zeitplan und dann **Bearbeiten**, um seine Schritte zu sehen. Wähle einen Schritt, um ihn mit einer Uhrzeitauswahl und einem 0–100-%-Schieberegler zu ändern, oder füge Schritte in beliebiger Reihenfolge hinzu und lösche sie. **Prüfen** zeigt anschließend den aktuellen Zeitplan und die neuen Schritte nach Uhrzeit sortiert. **Auf die Lampe schreiben** speichert sie, **Schritte ändern** führt zurück zum Formular und **Abbrechen** zurück zur Zeitplanliste. Auf der Lampe ändert sich nichts, bevor du **Auf die Lampe schreiben** auswählst.

Jeder Schritt besteht aus einer Uhrzeit und einer Helligkeit. Ein Zeitplan hat 1 bis 48 Schritte mit unterschiedlichen Uhrzeiten und wiederholt sich täglich. Die Lampe hat keine separaten Zeitpläne für einzelne Wochentage. Light Cycle 1 und 2 sind fest eingebaut und können weder gelesen noch bearbeitet werden.

Das Speichern ersetzt den Zeitplan auf der Lampe. Die Integration liest ihn anschließend zur Kontrolle zurück und stellt Auto, Helligkeit und Modus wieder her, weil die Lampe beim Schreiben zu dem bearbeiteten Zeitplan wechselt. War die Lampe in einem eingebauten Zyklus unter manueller Steuerung, bleibt sie bei gleicher Helligkeit in `Custom Schedule 1`.
Beim Wiederherstellen wird auch bei eingeschaltetem Auto die gespeicherte manuelle Helligkeit geprüft. Bestätigt die Lampe den wiederhergestellten Zustand nicht, wird ein Fehler angezeigt; prüfe dann die Lampe. Kann der aktuelle Zustand nicht ermittelt werden, zeigen Auto und das Licht bis zur nächsten Statusaktualisierung „unbekannt“ an.

### Zeitpläne kopieren und leeren

Wenn du unter Konfigurieren > Zeitpläne einen benutzerdefinierten Zeitplan auswählst, stehen außerdem folgende Optionen zur Verfügung:

- **Kopieren** merkt sich den Zeitplan und führt zur Liste zurück. Es wird nichts an die Lampe gesendet. Jede Lampe hat ihre eigene Kopie, die bis zum Neustart von Home Assistant erhalten bleibt.
- **Kopierten Zeitplan einfügen** zeigt die aktuellen und die neuen Schritte und ersetzt den Zeitplan nach deiner Bestätigung.
- **Leeren** entfernt nach deiner Bestätigung alle Schritte. Home Assistant behält keine Sicherungskopie. Der laufende oder in der `Zeitplan`-Auswahl gewählte Zeitplan kann nicht geleert werden; wähle dort zuerst einen anderen.

**Abbrechen** führt zur Liste zurück, ohne etwas zu ändern. Nach dem Einfügen und Leeren öffnet sich die Zeitplanliste mit dem Ergebnis erneut. Kopieren und Leeren werden für einen leeren Zeitplan nicht angeboten. Einfügen und Leeren wurden an einer Pro T5 und einer Jungle Dawn LED Bar bestätigt.

### Aktionen

`arcadia_lumenize.get_schedule` gibt die Schritte eines benutzerdefinierten Zeitplans als `points` zurück. `arcadia_lumenize.set_schedule` ersetzt sie und gibt die vorherigen Schritte als Sicherung zurück. Nur Administratoren können `set_schedule` direkt verwenden; Automatisierungen können es immer verwenden:

```yaml
action: arcadia_lumenize.set_schedule
data:
  config_entry_id: YOUR_ENTRY_ID
  mode: Custom Schedule 1
  points:
    - time: "08:00"
      percent: 50
    - time: "20:00"
      percent: 0
response_variable: result
```

Lasse die Anführungszeichen um die Uhrzeiten stehen. Wenn du im visuellen Editor die Lampe auswählst, wird die Eintrags-ID automatisch ausgefüllt. `mode` akzeptiert auch die Namen aus der App, etwa `Custom Mode 1`. `result.previous_points` kann als `points` zurückgesendet werden, um die Änderung rückgängig zu machen. Ein Schritt, dessen Helligkeitswert keinem Prozentwert in der App entspricht, wird mit einem rohen `level` statt `percent` zurückgegeben, damit eine Sicherung exakt bleibt.

### Prozentwerte in Zeitplänen und bei der Lichtsteuerung

Prozentwerte in Zeitplänen verwenden die Skala für den gewählten Lampentyp in der LumenIZE-App 1.1.4. Bei der LED Bar werden Prozentwerte wie bei der Licht-Entität unverändert gesendet. Bei der Pro T5 bedeutet 0 % ausgeschaltet und 1–100 % werden als 45–100 gesendet. Die Licht-Entität sendet ihre Prozentwerte bei beiden Modellen weiterhin unverändert:

| Angezeigt | LED-Bar-Zeitplan sendet | Pro-T5-Zeitplan sendet | Licht-Entität sendet |
| --- | --- | --- | --- |
| 1 % | 1 | 45 | 1 |
| 8 % | 8 | 49 | 8 |
| 50 % | 50 | 72 | 50 |
| 100 % | 100 | 100 | 100 |

Erreicht Auto bei einer Pro T5 einen auf 50 % eingestellten Punkt, zeigt die Licht-Entität deshalb ungefähr 72 % an. Ihre manuelle Skala bleibt unverändert, damit bestehende Automatisierungen die UVB-Leistung nicht verändern. Einige benachbarte Prozentwerte der Pro T5 ergeben denselben Helligkeitswert, sodass ein zurückgelesener Zeitplan um 1 % abweichen kann. Der konfigurierte Typ ändert die Interpretation vorhandener Schritte, schreibt einen gespeicherten Zeitplan aber nicht um.

### Uhr der Lampe

Die Uhr der Lampe wird nach jeder Anmeldung, auf Anfrage der Lampe und bei bestehender Verbindung stündlich auf die lokale Uhrzeit von Home Assistant gestellt.

## Passwortsperre

> Der Befehl für die Sperre stammt von [bini74/lumenize](https://github.com/bini74/lumenize). Der Befehl zum Festlegen eines Passworts stammt aus der LumenIZE-Android-App 1.1.4. Sperren, Entsperren und Festlegen eines Passworts wurden an einer Pro T5 und einer Jungle Dawn LED Bar bestätigt.

- Der Schalter **Passwortsperre** entspricht einem kurzen Tippen auf das Schloss in der App. Eingeschaltet bedeutet, dass die Lampe ihr Passwort verlangt. Das Passwort selbst ändert sich nicht.
- **Neues Passwort** unter **Konfigurieren > Passwort** entspricht dem Gedrückthalten des Schlosses: Es legt ein neues vierstelliges Passwort auf der Lampe fest. Ist die Sperre aus, wird sie zuerst eingeschaltet und bleibt eingeschaltet, da die Lampe ihr Passwort nur im gesperrten Zustand ändert. Home Assistant speichert das Passwort, sobald die Lampe es akzeptiert hat.

Die Sperre betrifft nur andere Telefone und Apps. Home Assistant meldet sich mit dem gespeicherten Passwort an, sodass alle, die die Lampe dort verwenden können, sie weiterhin steuern können. Der Schalter zeigt den Zustand, den die Lampe bei der letzten Anmeldung gemeldet hat. Bei Lampen, die nicht auf eine Anmeldung antworten, ist er unbekannt. Eine Änderung in der App wird nach der nächsten Verbindung angezeigt.

Nach jedem Befehl trennt Home Assistant die Verbindung und meldet sich erneut an, um das Ergebnis zu prüfen. Das dauert einige Sekunden oder länger. Die Lampe wird nur gesperrt, wenn sie das gespeicherte Passwort bestätigt, weil Home Assistant sonst ausgesperrt werden könnte. Kann ein neues Passwort nicht bestätigt werden, kann auf der Lampe sowohl das alte als auch das neue gespeichert sein; Home Assistant behält das alte. Kann sich Home Assistant nicht mehr anmelden, gib das neue Passwort unter **Konfigurieren > Passwort** als aktuelles Passwort ein.

## Unterstützte Geräte

- Arcadia LumenIZE Jungle Dawn LED Bar
- Arcadia LumenIZE Pro T5

## Hinweise

- Die Integration ist eine benutzerdefinierte Komponente und kein Bestandteil des offiziellen Home-Assistant-Cores.
- Das Gerät muss sich in Bluetooth-Reichweite befinden und für Home Assistant verbindbar sein.

## Entwicklung

Die Integration ist als benutzerdefinierte Home-Assistant-Komponente in `custom_components/arcadia_lumenize` implementiert.

### Komponentenstruktur

- `manifest.json` definiert Integrationsmetadaten, Bluetooth-Erkennungskriterien, Abhängigkeit und Version.
- `__init__.py` erstellt und entlädt Konfigurationseinträge, wendet Verbindungs- und Abfrageoptionen an und leitet die Einrichtung an die Plattformen weiter.
- `config_flow.py` implementiert die Bluetooth-Erkennung, die manuelle Einrichtung und den Optionsdialog der Integration.
- `const.py` enthält gemeinsame Konstanten und die Normalisierung von Verbindungs- und Statusabfrageoptionen.
- `protocol.py` kodiert Befehle und verarbeitet die vom Gerät verwendeten BLE-Statuspakete.
- `transport.py` verwaltet BLE-Verbindungen, Benachrichtigungen, Wiederholungs- und Neuverbindungsversuche, temporäre Leerlauftrennungen und den Verbindungszustand.
- `errors.py` enthält die übersetzten Fehler.
- `device.py` enthält das Gerätemodell, das Verhalten der Befehle, Zustand, Diagnose und Statusabfrage.
- `light.py` stellt die steuerbare Home-Assistant-`light`-Entität bereit.
- `switch.py` stellt die Schalter `Auto` und `Passwortsperre` bereit.
- `select.py` stellt die Zeitplanauswahl bereit.
- `services.py` und `services.yaml` stellen die Zeitplanaktionen bereit.
- `sensor.py` stellt Diagnosesensoren wie Status, Zeitstempel, RSSI und den letzten Fehler bereit.
- `binary_sensor.py` stellt den Diagnosezustand von Verbindung und Bluetooth-Sichtbarkeit bereit.
- `strings.json` und `translations/` enthalten die Übersetzungen für Konfigurationsdialog und Entitäten.
- `brand/` enthält die grafischen Ressourcen der Integration.

### Tests

Das Verzeichnis `tests/` enthält gezielte Tests für Einrichtung und Entladen, Geräteverhalten, BLE-Protokoll und -Transport, die Licht-Plattform und Übersetzungen. Führe die gesamte Testsuite im Repository-Hauptverzeichnis aus:

```text
python -m pytest -q
```

Führe bei Änderungen an einem bestimmten Bereich zuerst dessen Testmodul aus, zum Beispiel:

```text
python -m pytest tests/test_transport.py -q
```

Die Tests stellen leichtgewichtige Home-Assistant- und Bluetooth-Testdoubles bereit, sodass für die Unit-Tests keine vollständige Home-Assistant-Installation benötigt wird. `tests/fake_lamp.py` simuliert eine Lampe für Auto, Modi, Uhr und Zeitpläne.

`ha_tests/test_real.py` führt die Integration mit derselben simulierten Lampe in einem echten Home Assistant aus. Verwende dafür eine separate Linux-Umgebung, da das Test-Plugin mit den Testdoubles kollidiert:

1. Kopiere den Inhalt von `ha_tests`, `tests/fake_lamp.py` und `custom_components` in einen leeren Ordner und lege eine leere Datei `custom_components/__init__.py` an.
2. Installiere `pytest-homeassistant-custom-component`, `aiousbwatcher` und die unter `requirements` aufgeführten Abhängigkeiten aus den Manifesten der Home-Assistant-Integrationen `bluetooth` und `usb`.
3. Führe `python -m pytest -q` in diesem Ordner aus.

## Lizenz

Verwende dieses Repository gemäß der vom Projekteigentümer angegebenen Lizenz.
