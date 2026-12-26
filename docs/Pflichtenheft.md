# Pflichtenheft: HA Energy Manager

**Version:** 0.1 (Entwurf)  
**Stand:** 24.12.2026  
**Zielplattform:** Home Assistant, benutzerdefinierte Integration (`ha_energy_manager`)  
**Projektziel:** Eine einzige zusätzliche HA-Integration koordiniert Benutzerwünsche, Geräte und die Optimierungspläne von Akkudoktor EOS. Das bestehende Dynamic Load Management bleibt eigenständig.

## 1. Ziel und Abgrenzung

Der HA Energy Manager (HAEM) ist die zentrale Orchestrierungsschicht zwischen Home Assistant und Akkudoktor EOS. Er verwaltet Energieverbraucher, Erzeuger, Speicher, Elektrofahrzeuge, Ladepunkte und Benutzerziele. Er übersetzt diese in von EOS unterstützte Eingaben, liest Pläne zurück und führt zulässige Aktionen über bestehende HA-Integrationen aus.

**Nicht Bestandteil:** Eigener Optimierungsalgorithmus als Ersatz für EOS; generische Neuimplementierung von Modbus-/Herstellerprotokollen; zweite dynamische Hausanschluss-Stromregelung; Umgehung geräteeigener Schutzfunktionen.

### 1.1 Verbindliche Architekturentscheidungen

- Genau **eine neue** HA-Integration: HA Energy Manager, intern modular aufgebaut.
- **HA Dynamic Load Management (DLM)** bleibt eigenständige Sicherheits- und Verteilinstanz für Wallboxen.
- **EOS** ist die primäre, aber über einen Adapter gekapselte Planungsinstanz.
- Bestehende HA-Integrationen übernehmen die gerätespezifische Kommunikation.
- Externe Schreibzuständigkeiten organisiert der Betreiber. HAEM fragt sie nicht ab und prüft keine fremden Automationen.
- Ein nicht verfügbarer EOS-Server darf die lokale Schutzlogik nicht beeinträchtigen.

## 2. Referenzsystem und Quellen

Folgende Repositories und Dokumentationen **müssen bei der Implementierung berücksichtigt und gegen die tatsächlich eingesetzten Versionen geprüft werden**:

| Kennung | Quelle | Verwendungszweck |
|---|---|---|
| Q1 | [Akkudoktor EOS](https://github.com/Akkudoktor-EOS/EOS) | Optimierungsmodell, unterstützte Geräte, Planungslogik |
| Q2 | [EOS OpenAPI-Spezifikation](https://github.com/Akkudoktor-EOS/EOS/blob/main/openapi.json) | Verbindliche Prüfung von Endpunkten, Request-/Response-Schemata und Versionsänderungen |
| Q3 | [EOS Entwicklerdokumentation](https://akkudoktor-eos.readthedocs.io/) | Integrationshinweise und Architektur |
| Q4 | [HA Dynamic Load Management](https://github.com/Pasi81/HA-Dynamic-Load-Management) | Bestehende phasengenaue und kaskadierbare Wallbox-Leistungsbegrenzung; Schnittstelle vor Umsetzung im Quellcode prüfen |
| Q5 | [callifo/fronius_modbus](https://github.com/callifo/fronius_modbus) | Vom Betreiber genannte HA-Anbindung für Fronius GEN24 und BYD; exakte Repository-Verfügbarkeit, Branch und Entitäten prüfen |
| Q6 | [fronius_modbus_callifo, weiterentwickelter Fork](https://github.com/smartenergycontrol-be/fronius_modbus_callifo) | Ergänzende Referenz zu Modbus- und authentifizierten Web-API-Funktionen; **nicht automatisch identisch mit Q5** |
| Q7 | [evcc](https://github.com/evcc-io/evcc) | Funktionale Referenz für Fahrzeug-/Ladepunktzuordnung, Lademodi und Bedienkonzept, keine zwingende Codeabhängigkeit |
| Q8 | [Home Assistant Developer Documentation](https://developers.home-assistant.io/) | Config Flow, Entity- und Device-Registry, Services/Actions, Diagnostics, Repairs, Tests |

**Quellenstatus:** Q1, Q4 und Q7 wurden anhand ihrer GitHub-Projektseiten geprüft. Q5 und Q6 sind getrennte Referenzen. Der Fronius-Connector setzt weder eine bestimmte Variante noch konkrete Entitätsnamen voraus.

## 3. Zielarchitektur

```text
Benutzer / HA-Dashboard / Automationen
                 |
                 v
        HA Energy Manager
  +-------------------------------+
  | Konfiguration und Gerätemodell|
  | Wünsche / Ziele / Prioritäten |
  | EOS-Adapter und Planvalidierung|
  | Plan-Executor / Zustandsautomat|
  | Fahrzeug-Ladepunkt-Zuordnung  |
  | Geräteadapter / Diagnose      |
  +-------------------------------+
       |                 |
       v                 v
  Akkudoktor EOS     HA-Geräteentitäten
  (Optimierung)      |-- Fronius GEN24 / BYD
                     |-- Wärmepumpe / Heizstab
                     |-- weitere flexible Lasten
                     +-- Ladeanforderungen
                                |
                                v
                       HA Dynamic Load Management
                                |
                                v
                         Wallbox-Steuerung
```

**Datenfluss:** HAEM sammelt Zustände und Nutzerziele, übermittelt unterstützte Planungsparameter an EOS, validiert den erhaltenen Plan, leitet daraus Geräteanforderungen ab und prüft die tatsächliche Ausführung. DLM bleibt die Instanz für zulässige Wallboxströme. Es darf keinen parallelen Schreibpfad vom HAEM direkt zum Wallbox-Stromlimit geben, solange DLM diesen Stellwert besitzt.

## 4. Funktionale Anforderungen

Prioritäten: **MUSS** für die jeweilige Ausbaustufe verbindlich, **SOLL** bevorzugt, **KANN** optional.

### 4.1 Grundsystem und Einrichtung

- **FR-001 MUSS:** Installation als HACS-kompatible Custom Integration mit `manifest.json`, Config Flow, Options Flow und eindeutigen IDs.
- **FR-002 MUSS:** EOS-URL, Authentifizierung (falls API benötigt), Zeitüberschreitungen und Verbindungsprüfung über UI konfigurierbar.
- **FR-003 MUSS:** Konfiguration und Gerätezuordnungen bleiben nach HA-Neustart erhalten; Migrationen sind versioniert.
- **FR-004 MUSS:** Geräte können unabhängig von ihrer Herstellerintegration über auswählbare HA-Entitäten und Aktionen eingebunden werden.
- **FR-005 MUSS:** Vor Aktivierung werden Lesbarkeit, Schreibbarkeit, Einheit und Aktualität der zugeordneten Entitäten geprüft.
- **FR-006 SOLL:** Unterstützte Fähigkeiten pro Gerät automatisch erkennen, manuell korrigierbar.
- **FR-007 MUSS:** Mehrere Geräte derselben Klasse und zukünftige neue Gerätetypen ohne zweite HA-Integration unterstützen.

### 4.2 EOS-Anbindung

- **FR-010 MUSS:** EOS-API über isolierten Adapter anbinden; Endpunkte und Payloads ausschließlich nach Q2 der Zielversion implementieren.
- **FR-011 MUSS:** Benutzerziele, Gerätegrenzen und verfügbare Messwerte auf unterstützte EOS-Parameter abbilden; nicht unterstützte Parameter sichtbar kennzeichnen, nicht stillschweigend ignorieren.
- **FR-012 MUSS:** Planabruf, Schema-/Einheitenprüfung, Zeitstempel, Gültigkeitsfenster, Versions-/Plan-ID und Plausibilitätsprüfung implementieren.
- **FR-013 MUSS:** Veraltete, unvollständige oder widersprüchliche Pläne zurückweisen und einen definierten Fallback aktivieren.
- **FR-014 MUSS:** Letzten gültigen Plan, dessen Quelle, Empfangszeit und Ausführungsstatus anzeigen.
- **FR-015 SOLL:** Neuoptimierung bei relevanten Änderungen (SoC, Abfahrtszeit, Gerät nicht verfügbar, Prognoseänderung) mit Entprellung/Rate-Limit anstoßen, soweit EOS das unterstützt.
- **FR-016 MUSS:** Unterschiede zwischen gewünschtem, geplantem, angefordertem und tatsächlich gemessenem Zustand protokollieren.
- **FR-017 MUSS:** Bei EOS-API-Änderungen keine unkontrollierten Geräteaktionen ausführen.

### 4.3 Geräte- und Fähigkeitsmodell

- **FR-020 MUSS:** Einheitliches Modell mit `device_id`, `type`, `capabilities`, `state_entities`, `control_actions`, `limits`, `availability` und `priority`.
- **FR-021 MUSS:** Fähigkeiten getrennt modellieren: nur messen, schalten, Sollwert vorgeben, Lade-/Entladeleistung begrenzen, SoC lesen, Temperatur lesen, Phasen/Leistung lesen.
- **FR-022 MUSS:** Geräte ohne geeignete Stellgröße nur überwachen, niemals fiktiv regeln.
- **FR-023 MUSS:** Pro Stellgröße zulässigen Wertebereich, Einheit, Schrittweite und sichere Rückfallaktion definieren.
- **FR-024 SOLL:** Erweiterbare Geräteadapter-Basis für Speicher, Fahrzeuge, Ladepunkte, Wärmepumpen, Heizstäbe und sonstige schaltbare Verbraucher.

### 4.4 Fahrzeuge und Wallboxen

- **FR-030 MUSS:** Beliebig viele Fahrzeuge mit Name, optionalem SoC-Sensor, Kapazität, Ziel-SoC, Mindest-SoC und Abfahrtszeit verwalten.
- **FR-031 MUSS:** Fahrzeuge manuell einem der Ladepunkte zuweisen und Zuweisung wieder lösen; gleichzeitige Doppelzuweisung verhindern.
- **FR-032 SOLL:** Automatische Fahrzeugerkennung über vorhandene HA-Signale, RFID oder andere belegbare Identifikatoren; bei Mehrdeutigkeit manuelle Auswahl.
- **FR-033 MUSS:** Lademodi `Aus`, `Sofort`, `PV`, `Plan/EOS` anbieten; Modi mit nicht verfügbaren Mess- oder Steuerfähigkeiten sperren.
- **FR-034 MUSS:** Ladeanforderung als Sollwert an DLM übergeben; DLM-Freigabe und tatsächliche Ladeleistung getrennt zurücklesen.
- **FR-035 MUSS:** 1-/3-Phasenbetrieb und Phasenwechsel nur verwenden, wenn Gerät und DLM die Fähigkeit nachweislich unterstützen.
- **FR-036 MUSS:** Prioritäten und Mindestladungen dürfen Anschluss-/Phasengrenzen nicht übersteuern.
- **FR-037 SOLL:** Ladehistorie und Energie je Fahrzeug und Ladepunkt erfassen, bei fehlender Fahrzeugidentifikation als unzugeordnet markieren.

### 4.5 Hausakku: Fronius GEN24 und BYD

- **FR-040 MUSS:** Über die vorhandene Fronius-HA-Integration Messwerte wie Speicher-SoC, Speicherleistung und Verfügbarkeit nach tatsächlichem Entitätsbestand anbinden.
- **FR-041 MUSS:** Optionale Anschlüsse für Betriebsart, Lade-/Entladelimit, Reserve und Netzleistung anbieten. Entitäten können später zugeordnet werden.
- **FR-042 MUSS:** Wertebereiche, Vorzeichenkonventionen, Schreibreihenfolge, Rückfallzeiten und Bestätigung durch Rücklesen gerätespezifisch prüfen.
- **FR-043 MUSS:** Die Koordination mit externen Steuerquellen bleibt beim Betreiber. Keine Bestätigung bei der Einrichtung; doppelte Ausgangszuordnungen innerhalb eines HAEM-Eintrags ablehnen.
- **FR-044 MUSS:** Mindestreserve, SoC-Grenzen und geräteeigene Schutzfunktionen auch bei aggressiver EOS-Optimierung respektieren.
- **FR-045 MUSS:** Nach Befehlen Zustandsänderung bestätigen; bei fehlender Übernahme Fehler melden und nicht unendlich wiederholen.
- **FR-046 SOLL:** Zwischen zulässigem Netzladen, PV-Laden, Entladebegrenzung und Automatik unterscheiden, soweit tatsächlich steuerbar.

### 4.6 Wärmepumpe, Warmwasser, Heizstab, sonstige Lasten

- **FR-050 MUSS:** Temperatur, Zieltemperatur, Leistungsaufnahme, Freigabe, minimale/maximale Laufzeit und Zeitfenster als optionale Fähigkeiten unterstützen.
- **FR-051 MUSS:** Komfort- und Sicherheitsgrenzen lokal priorisieren; geräteeigene Temperatur- und Hygieneschutzprogramme nicht ersetzen.
- **FR-052 MUSS:** Bei einfachen Ein/Aus-Geräten nur zulässige Schaltfenster umsetzen, keine nicht vorhandene Leistungsmodulation vortäuschen.
- **FR-053 SOLL:** Mindestlaufzeiten, Sperrzeiten, Schalthäufigkeit und Hysterese zur Schonung von Relais/Kompressoren berücksichtigen.
- **FR-054 SOLL:** Neue Verbraucher über Konfiguration und generische Adapter ergänzen können.
- **FR-055 MUSS:** EOS-Unterstützung je Gerätetyp prüfen; ohne native Unterstützung kein entsprechendes Optimierungsergebnis behaupten. Manuelle Regeln sind klar von EOS-Plänen zu unterscheiden.

### 4.7 Plan-Ausführung

- **FR-060 MUSS:** Zustandsautomat mit `disabled`, `idle`, `planned`, `executing`, `degraded`, `error`.
- **FR-061 MUSS:** Jeder Planbefehl wird vor Ausführung auf Aktualität, Geräteverfügbarkeit, Benutzerfreigabe und Grenzwerte geprüft.
- **FR-062 MUSS:** Aktionen idempotent ausführen und wiederholte identische Befehle begrenzen.
- **FR-063 MUSS:** Bei manueller Übersteuerung Vorrang und definierte Gültigkeitsdauer der Übersteuerung beachten.
- **FR-064 MUSS:** Planabweichungen und nicht ausführbare Schritte sichtbar melden; keine stillschweigende Erfolgsannahme.
- **FR-065 SOLL:** Trockenlaufmodus mit simulierten Ausführungsentscheidungen ohne Gerätebefehle.

## 5. Schnittstellenverträge

### 5.1 EOS-Vertrag

Ein interner Adapter liefert normalisierte Objekte: `OptimizationRequest`, `OptimizationPlan`, `PlanStep`, `PlanStatus`. Zeitangaben werden mit Zeitzone gespeichert; Leistungen in W, Energie in Wh, Strom in A, Temperatur in °C, SoC in %. **Diese Namen sind interne Designvorschläge und keine Behauptung über EOS-API-Felder.** Ein Mapping-Dokument dokumentiert pro Feld den tatsächlichen EOS-Endpunkt, Typ, Einheit, Pflichtstatus und Version.

### 5.2 DLM-Vertrag

Vor Implementierung ist Q4 auf vorhandene Dienste, Entitäten und Schreibpfade zu prüfen. Falls keine passende öffentliche Schnittstelle existiert, wird sie **gezielt im DLM ergänzt**, statt dessen Schutzalgorithmus in HAEM zu duplizieren.

Vorgeschlagene logische Felder:

| Richtung | Feld | Bedeutung |
|---|---|---|
| HAEM → DLM | `charge_point_id` | Stabiler Ladepunkt-Identifier |
| HAEM → DLM | `requested_current_a` | Gewünschter Strom, nicht die Sicherheitsfreigabe |
| HAEM → DLM | `enabled`, `priority` | Ladeanforderung und Priorität |
| DLM → HAEM | `granted_current_a` | Tatsächlich freigegebener Strom |
| DLM → HAEM | `limit_reason`, `availability` | Begrenzungsgrund und Zustand |

**Vertrag:** DLM validiert Anforderungen selbst und darf sie jederzeit reduzieren oder ablehnen. Bei Kommunikationsausfall muss DLM seine eigene sichere Rückfallstrategie ausführen.

### 5.3 Fronius-Vertrag

Ein HA-Entity-/Action-Adapter arbeitet ausschließlich über bestätigte HA-Entitäten und -Aktionen der installierten `fronius_modbus`-Version. Keine hart codierten Registeradressen oder angenommenen Entity-IDs. Vor produktivem Schreiben sind Geräteversion, Entitätsinventar, unterstützte Aktionen, Wertebereiche und Schreibbestätigung zu dokumentieren. Direkte Modbus-Schreibzugriffe durch HAEM sind **nicht** Teil der ersten Ausbaustufe.

## 6. Nichtfunktionale Anforderungen

- **NFR-001 Sicherheit:** Fail-safe bei fehlenden Messwerten, ungültigen Plänen und Verbindungsabbruch; keine Umgehung von Schutzorganen.
- **NFR-002 Robustheit:** Asynchrone HA-konforme I/O, Timeouts, begrenzte Retries, Backoff und kein Blockieren des Event-Loops.
- **NFR-003 Nachvollziehbarkeit:** Strukturierte Logs mit Plan-ID, Gerät, Soll-/Istwert, Grund einer Ablehnung; sensible Daten maskieren.
- **NFR-004 Datenschutz:** Lokale Verarbeitung bevorzugen; keine unnötige Übermittlung von Fahrzeug- oder Nutzerdaten.
- **NFR-005 Wartbarkeit:** Adapter, Domänenmodell und Plan-Executor getrennt testen; keine herstellerspezifische Logik im Kern.
- **NFR-006 Bedienbarkeit:** Konfiguration über UI, Diagnoseansicht, verständliche Fehlertexte und Reparaturhinweise.
- **NFR-007 Kompatibilität:** Unterstützte HA-/EOS-/DLM-/Fronius-Versionen in einer Kompatibilitätsmatrix dokumentieren.
- **NFR-008 Betrieb:** Nach Neustart keine alten Planaktionen unbesehen nachholen; zunächst Zustände neu einlesen.

## 7. Prioritäten und Konfliktregeln

1. Physikalische Schutzsysteme und geräteeigene Sicherheitsgrenzen.
2. DLM-Hausanschluss-/Phasenlimits bei Wallboxen.
3. Lokale Sicherheits- und Komfortgrenzen (z. B. Speicherreserve, Mindesttemperatur).
4. Explizite, zeitlich begrenzte manuelle Übersteuerung.
5. Benutzerziele und Zeitvorgaben.
6. EOS-Optimierungsplan.

Bei Konflikten wird die niedrigere Priorität begrenzt oder abgelehnt und der Grund angezeigt. Eine Planung ist niemals eine direkte Schreibberechtigung.

## 8. Fehler- und Fallback-Matrix

| Fehler | Gefordertes Verhalten |
|---|---|
| EOS nicht erreichbar | Letzten Plan nur innerhalb seiner geprüften Gültigkeit verwenden; danach sichere gerätespezifische Betriebsart; Status `degraded` |
| EOS-Plan ungültig | Keine neuen Aktionen daraus; Fehler protokollieren |
| DLM nicht erreichbar | Keine direkten Wallbox-Stromlimits aus HAEM schreiben; DLM-/Wallbox-Fallback greifen lassen |
| Fronius-Daten veraltet | Speichersteuerung aussetzen; keine blinde Ladung/Entladung erzwingen |
| HA-Neustart | Geräte und tatsächliche Zustände neu lesen, Pläne erneut validieren |
| Gerät lehnt Befehl ab | Begrenzte Wiederholung, Rücklesen, Fehlermeldung; keine Endlosschleife |
| Fahrzeugzuordnung unklar | Manuelle Zuordnung verlangen; keine falsche SoC-Zuordnung |
| Manuelle Bedienung während Plan | Konfigurierte Override-Regeln beachten, Sperre sichtbar machen |

## 9. Benutzeroberfläche und Entitäten

- **System:** EOS-Verbindung, Planstatus, letzte Optimierung, nächste Aktion, Degradierungsgrund.
- **Geräte:** Status, Fähigkeiten, Zuordnung, Grenzwerte, manueller Override.
- **Fahrzeuge:** Fahrzeugauswahl pro Ladepunkt, Ziel-SoC, Abfahrtszeit, Lademodus, angeforderter und freigegebener Strom.
- **Speicher:** SoC, aktuelle Leistung, Reserve, Betriebsart, tatsächliche Steuerfähigkeit.
- **Wärme:** Ist-/Solltemperatur, Zeitfenster, Schaltstatus und Schutzsperren.
- **Diagnose:** Plan-ID, letzte Befehle, Rückmeldungen, Konflikte, Datenalter.

HA-Entitäten erhalten stabile `unique_id`-Werte. Namen sind anpassbar; Automationen dürfen nicht von dynamisch generierten Anzeigenamen abhängen.

## 10. Entwicklungsphasen und Abnahme

**Aktueller Umsetzungsstand:** Grundintegration, Planabruf/-validierung,
Konfigurationsoberfläche, integrierter Gerätemanager mit stabilen lokalen IDs
und ein standardmäßig deaktivierter,
standardmäßig im Dry-Run laufender Executor sind vorhanden. Der Executor
unterstützt derzeit nur explizit zugeordnete DDBC-, OMBC- und FRBC-Anweisungen.
Fahrzeug-IDs, optionale Verfügbarkeitssignale, Abfahrtszeiten, manuelle
Ladepunktzuordnung und das 24-Stunden-`vehicle_available`-Feld sind teilweise
umgesetzt. Der Gerätemanager synchronisiert verifizierte Batterie- und
Fahrzeugbereiche über die EOS-v0.4.2-Konfigurations-API, erhält nicht verwaltete
Konfiguration, protokolliert Sync-Fehler pro Gerät und archiviert statt
EOS-Einträge zu löschen. Fahrzeugziele (Ladeziel, eigener Ladestandssensor)
und die optionale, änderbare und löschbare Abfahrtszeit werden über die
EOS-Konfigurations-API zusammengeführt und zurückgelesen. Der
[Fronius-/BYD-Connector](fronius_battery.md) und deaktivierte DLM-Wallboxen
können ohne Entitäten angelegt und später bearbeitet werden.
Die Abnahme der Phasen 0 bis 5 ist nicht abgeschlossen: Vollständiges
EOS-Request-Mapping, kontinuierliche DLM-Rückmeldungen/Begrenzungsgründe,
Reparaturen und Tests an realer
Hardware fehlen oder sind mangels verifizierter Installation nicht belegbar.
Die Implementierung darf deshalb nicht als vollständige Umsetzung des
Pflichtenhefts oder als produktionsfreigegeben gelten.

### Phase 0: Bestandsaufnahme und API-Verträge

**Lieferobjekte:** Konfigurierbare Fronius-Anschlüsse; DLM-Schnittstellenanalyse; EOS-API-Mapping anhand Q2; Gerätefähigkeitsmatrix.

**Abnahme:** Die Einrichtung ist ohne Geräteinventar möglich. Aktive Stellwerte benötigen eine Zuordnung und Rückmeldung.

### Phase 1: Grundintegration und EOS-Lesepfad

**Lieferobjekte:** Config Flow, Verbindungstest, Geräteverwaltung, EOS-Planabruf, Planvalidierung, Diagnosesensoren, Dry Run.

**Abnahme:** Ungültige und veraltete Pläne führen zu keinerlei Geräteaktion; gültige Pläne sind nachvollziehbar dargestellt.

### Phase 2: Fahrzeugverwaltung und DLM-Kopplung

**Lieferobjekte:** Mehrere Fahrzeuge, drei initiale Ladepunkte (1× Fronius, 2× go-e), manuelle Zuordnung, Lademodi, DLM-Anforderungsadapter.

**Abnahme:** Gleichzeitige Ladeanforderungen werden nur über DLM freigegeben; ein DLM-Ausfall erzeugt keinen zweiten Schreibpfad; Phasenlimits bleiben wirksam.

### Phase 3: GEN24-/BYD-Speicher

**Lieferobjekte:** Messwertadapter, optionaler validierter Steueradapter, Reserve- und Grenzwertregeln, Schreibbestätigung.

**Abnahme:** Speicherbefehle erfolgen nur bei nachgewiesener Gerätefähigkeit; Ausfälle und verweigerte Befehle werden erkannt.

### Phase 4: Wärme und flexible Verbraucher

**Lieferobjekte:** Wärmepumpen-/Heizstab-Adapter, Temperatur- und Laufzeitgrenzen, EOS-Zuordnung soweit API-seitig möglich.

**Abnahme:** Mindesttemperatur, Sperrzeiten und Geräteschutz werden nicht durch einen Plan verletzt.

### Phase 5: Erweiterung und Stabilisierung

**Lieferobjekte:** Automatische Fahrzeugidentifikation (falls belastbare Quelle vorhanden), Historie, Auswertungen, Regressionstests, Migrationsdokumentation.

**Abnahme:** Neue Gerätetypen benötigen keine neue HA-Integration und verändern die DLM-Sicherheitslogik nicht.

## 11. Verbindliche Testfälle

| ID | Test | Erwartetes Ergebnis |
|---|---|---|
| T-01 | EOS liefert unbekanntes Feld/Schema | Plan sicher abgelehnt oder explizit kompatibel verarbeitet |
| T-02 | EOS fällt während einer Ladung aus | Definierter Fallback, DLM weiterhin verantwortlich |
| T-03 | Drei Wallboxen fordern gleichzeitig Strom an | DLM begrenzt phasengenau, HAEM schreibt keine konkurrierenden Limits |
| T-04 | Fahrzeug wird zwischen Wallboxen gewechselt | Alte Zuordnung entfernt, neue eindeutig, kein doppeltes Fahrzeug |
| T-05 | SoC-Sensor ist `unavailable` | Kein erfundener SoC; betroffene Optimierung eingeschränkt |
| T-06 | Speichersteuerwert wird nicht übernommen | Rücklesefehler und Diagnose, keine Erfolgsmeldung |
| T-07 | Speicherreserve kollidiert mit EOS-Entladeplan | Reserve gewinnt, Abweichung protokolliert |
| T-08 | Wärmepumpe benötigt Mindestlaufzeit | Plan wird begrenzt, kein schädliches Takten |
| T-09 | HA startet mitten in einem Plan neu | Kein Nachholen veralteter Befehle; erneute Validierung |
| T-10 | Fronius-Connector ohne Entitäten | Speichern und späteres Zuordnen ohne Abfrage externer Schreibzuständigkeiten möglich |
| T-11 | DST-/Zeitzonenwechsel | Zeitfenster eindeutig und korrekt interpretiert |
| T-12 | Nur lesender Geräteadapter | Keine Schreibaktionen angeboten |

## 12. Offene technische Prüfpunkte (keine impliziten Zusagen)

1. **Q5:** Exakter Stand von `callifo/fronius_modbus`, dessen Verfügbarkeit und tatsächlich installierte Entitäten/Services.
2. **Q4:** Bestehende DLM-Schnittstelle für externe Ladeanforderungen, Prioritäten und Rückmeldungen.
3. **Q2:** Aktuelle EOS-Endpunkte, Planauflösung, unterstützte Gerätetypen, Authentifizierung, Trigger und Schreib-/Lesewege.
4. **GEN24/BYD:** Firmware, Freigabe der Speichersteuerung, mögliche Konflikte mit Fronius-Zeitplänen und anderen Schreibern.
5. **Wärme:** Vorhandene HA-Entitäten, Sicherheits- und Kompressorschutzvorgaben.
6. **Fahrzeuge:** Verfügbare Identifikationsquellen und SoC-Daten; keine generelle automatische Erkennung voraussetzen.
7. **Fallback:** Sichere gerätespezifische Zustände vor Produktivbetrieb festlegen und praktisch testen.

## 13. Definition of Done

Eine Phase gilt erst als abgeschlossen, wenn (a) ihre Muss-Anforderungen implementiert, (b) automatisierte Tests und Fehlerfälle erfolgreich, (c) die realen Schnittstellen gegen die installierten Versionen geprüft, (d) sicherheitsrelevante Abläufe dokumentiert und (e) ein manueller Rückfall ohne EOS möglich sind.

---

**Leitprinzip:** *EOS plant. HA Energy Manager koordiniert und führt aus. Dynamic Load Management begrenzt Wallboxen sicher. Bestehende Home-Assistant-Integrationen sprechen mit den Geräten.*
