<p align="center">
  <img src="gui/logo.png" alt="OpenTour" width="120">
</p>

<h1 align="center">OpenTour – Tourenplanung (Demo)</h1>

<p align="center">
  <b>Liefertouren planen, die man versteht – und von Hand umplanen kann.</b>
</p>

> **Demo-Projekt mit Fantasiedaten.** Alle Kunden, Adressen und Fahrzeuge in `daten/` sind
> erfunden (Beispielregion Berlin). Kein Bezug zu einem realen Betrieb.

## Was ist das?

Eine Desktop-App für Liefer- und Servicebetriebe mit mehreren Fahrzeugen und mehreren
Runden am Tag. Sie rechnet Touren mit echten Straßen-Fahrzeiten (OSRM) und einem
Routing-Solver (Google OR-Tools) – und zeigt das Ergebnis dort, wo geplant wird:
im Gantt-Diagramm und auf der Karte.

## Für wen?

Für Disponentinnen und Disponenten, die keine Blackbox wollen: Die App zeigt, welche Tour zu
voll ist, was eine Viertelstunde früher kostet und welcher Fahrer frei würde, wenn man eine
Tour umhängt. Umplanen geht per Drag & Drop, jeder Eingriff wird sofort nachgerechnet.

## Was sie kann

- **Echte Fahrzeiten** über ein eigenes OSRM-Lieferprofil
- **Gantt-Planung** mit Runden, Puffern und markierten Spät-Heimkehrern
- **Umplanen von Hand** mit Rückgängig (20 Stufen)
- **Ausgabedokumente je Fahrer**: Routen-PDF und Karte
- **Entscheidungsliste**: was einzelne Stellschrauben an Fahrern und Kilometern kosten
- **Desktop-GUI** (PySide6) **und CLI** – dieselbe Pipeline dahinter

---

## Das Modell in einem Satz

> Eine **Runde** ist ein **Lieferzeit-Versprechen an den Kunden** – „Ihre erste Lieferung
> ist bis 09:15 bei Ihnen." Wer öfter beliefert wird (`bedarf` 1…4), bekommt mehr Runden.

```mermaid
flowchart LR
    subgraph Tag["Ein Arbeitstag = mehrere Runden"]
      R1["Runde 1<br/>ab 06:30 · Zusage 09:15"]
      R2["Runde 2<br/>ab 09:30 · Zusage 11:30"]
      R3["Runde 3<br/>ab 11:45 · Zusage 14:45"]
      R4["Runde 4<br/>ab 15:00 · Zusage 16:30"]
    end
    R1 --> R2 --> R3 --> R4
    K["Kunde mit bedarf = k"] -. "wird in Runde 1..k beliefert" .-> Tag
```

Das Versprechen gilt **am Kunden**, nicht am Depot – der leere Wagen darf danach heimfahren.
Die Rundenzeiten sind der größte Hebel der Planung und bewusst **konfigurierbar** (`.env`).

---

## ⚠️ Zuerst: Kartenmaterial laden

OpenTour routet über einen **heruntergeladenen OSRM-Kartenausschnitt** deiner Region. Ohne
diesen Schritt kann nichts berechnet werden. Der Extrakt kommt von
[Geofabrik](https://download.geofabrik.de/); als Beispiel-Default ist **Berlin** gesetzt.

```bash
# Beispiel-Region Berlin laden und aufbereiten (einmalig, braucht Docker):
./scripts/osrm_prepare.sh                     # Default: berlin
OSRM_REGION=bayern ./scripts/osrm_prepare.sh  # eigene Region wählen
```

Danach die geladene Region in der `.env` eintragen: `OSRM_DATA=berlin-latest`.
Die passenden Beispiel-Kundendaten liegen bereits in `daten/` (Raum Berlin).

---

## Schnellstart (Linux/macOS)

```bash
# 1. Kartenmaterial für die eigene Region aufbereiten (siehe oben)
./scripts/osrm_prepare.sh

# 2. Kompletter Lauf: Daten → Matrix → Solver → Karte + PDFs + Dashboard
docker compose run --rm app python orchestrator/run_pipeline.py

# Ergebnisse liegen danach in output/ (tours.json, karte.html, dashboard.html, tour_*.pdf).
```

`db` und `osrm` startet Compose als Abhängigkeiten selbst mit und wartet, bis beide gesund
sind — ein vorheriges `up -d` ist nicht nötig.

### Desktop-GUI

```bash
pip install -r requirements-gui.txt   # PySide6 · requests · reportlab · openpyxl
python3 gui/app_gui.py                # oder den Starter gui/opentour.desktop einrichten
```

Die GUI öffnet direkt in der **Planung** und bündelt Kunden-/Fahrer-Stammdaten, Berechnung,
Gantt, Karte, Umplanung, Auswertung und die Parameter-Stellschrauben. Sie ruft `docker` selbst
auf — OR-Tools und PostgreSQL werden auf dem Host **nicht** gebraucht.

> Unter Linux kommt PySide6 meist aus den Distributionspaketen (`dnf`/`apt`); dann genügt
> `requests reportlab openpyxl`. **`requirements.txt` ist die Liste des Containers** (Solver,
> Import, Matrix) und enthält kein PySide6 — sie ist für die GUI die falsche Datei.

---

## Installation unter Windows

> ### 👉 Für Anwender: **[`INSTALLATION-WINDOWS.md`](INSTALLATION-WINDOWS.md)**
> Vier Schritte, kein Befehl zum Abtippen, eine Fehlertabelle — und ein fertiger Abschnitt
> „Für die IT" zum Weiterleiten.

Der Rest dieses Abschnitts ist die technische Fassung.

**Ein Doppelklick auf `scripts\start-gui.bat` genügt.** Sie ist der Installer: findet Python
(über den `py`-Launcher, also auch ohne PATH-Häkchen), lädt fehlende Bausteine mit
`pip install --user` ins Benutzerprofil nach und prüft danach nach. Docker wird geprüft, aber
nicht erzwungen — fehlt es, startet die Oberfläche trotzdem.

### Was gebraucht wird

| Baustein | Wofür | Administratorrechte |
|---|---|---|
| **Docker Desktop** | Routing (OSRM) und Solver laufen im Container, nur auf `localhost` | **Ja — einmalig zur Installation.** Danach nie wieder |
| **Python 3.11+** | Die Oberfläche | Nein — „Install for me only" reicht |
| **`requirements-gui.txt`** | PySide6 · requests · reportlab · openpyxl | Nein — `--user` |
| **Kartenmaterial** | Das Straßennetz der Region | Nein — Dateien kopieren |

> **Zu den Adminrechten:** Docker Desktop richtet WSL2 ein; dafür muss die Virtualisierung im
> BIOS/UEFI aktiv sein. Auf verwalteten Firmengeräten ist beides oft gesperrt — dann führt kein
> Weg an der IT vorbei. **Ein Weg an Docker vorbei existiert nicht:** OSRM ist der einzige Teil,
> der zwingend einen Container braucht, und offizielle Windows-Binaries gibt es dafür nicht (die
> letzten stammen von 2018 und passen zu keiner aktuellen Version).
>
> **Ohne Docker bleibt die App benutzbar**, nur eingeschränkt: Pläne ansehen, umplanen und
> drucken geht; **neu berechnen** nicht. Nach einer Umplanung zeichnet die Karte dann Luftlinien
> statt Straßen — und sagt das auch (`geometrie_fallback`).

### Kartenmaterial — zwei Wege

* **Vorbereitet ausliefern** (für Arbeitsplätze der empfohlene Weg): die fertigen
  `<region>-latest.osrm*` samt `.poly` in den Ordner `osrm\` entpacken. **Kein Download, kein
  Vorverarbeiten, kein hoher Speicherbedarf auf dem Zielrechner.** Das Liefer-Profil wird dabei
  *nicht* gebraucht — `lieferung.lua` wirkt nur beim Vorberechnen (`osrm-extract`), nicht im
  Betrieb (`osrm-routed`).
* **Selbst aufbereiten** (Docker muss laufen; je nach Region einige GB RAM und eine halbe
  Stunde):
  ```powershell
  .\scripts\osrm_prepare.ps1                 # Default: berlin
  .\scripts\osrm_prepare.ps1 -Region bayern  # eigene Region
  ```
  Windows blockiert aus dem Internet geladene PowerShell-Skripte. Wenn sich das Skript nicht
  starten lässt: `Unblock-File .\scripts\osrm_prepare.ps1`
  > ⚠ `osrm_prepare.ps1` kann **kein `--merge`**. Reicht das Liefergebiet über eine
  > Extrakt-Grenze (etwa in ein Nachbar-Bundesland), muss der zusammengeführte Extrakt unter
  > Linux mit `scripts/osrm_prepare.sh --merge` gebaut und dann ausgeliefert werden. Der Knopf
  > „Kartenmaterial laden" in der Oberfläche ruft ebenfalls das `.sh`-Skript und ist unter
  > Windows ohne Funktion.

Die Region danach in der Oberfläche unter **Einstellungen → Kartenmaterial** auswählen
(schreibt `OSRM_DATA` in die `.env`).

### Ohne Oberfläche

```powershell
.\scripts\run-pipeline.ps1
```

---

## Konfiguration

Alle Werte sind Defaults in `config.py` und über eine `.env` überschreibbar
(Vorlage: `env.example` → nach `.env` kopieren). Die wichtigsten:

| Schlüssel | Default | Bedeutung |
|---|---|---|
| `APP_NAME` | `OpenTour` | Anzeigename (Fenstertitel, Dashboard, Report) |
| `OSRM_DATA` | `berlin-latest` | Name des geladenen Kartenausschnitts |
| `DEPOT_LAT` / `DEPOT_LON` / `DEPOT_NAME` | Berlin-Mitte | Start-/Zielort aller Touren |
| `RUNDE_k_START` / `RUNDE_k_FRIST` | 06:30… / 09:15… | Abfahrt und zugesagte Lieferzeit je Runde |
| `ARBEITSZEIT_H` | `10` | Arbeitszeit je Fahrer (Bezug für die Auslastung) |
| `HALTEZEIT_MIN` | `3` | Zeit je Stopp – der empfindlichste Parameter |
| `RUECKKEHR_MODUS` | `weich` | Frist am Kunden (`geliefert`) oder zurück im Depot (`rueckkehr`) |
| `SOLVER_LIMIT_TIME_S` | `420` | Rechenzeit des Solvers je Lauf |

Der Kunde trägt in `daten/kunden.csv` seine Zahlungsklasse (`bedarf` 1…4), Priorität und
optional einen **Spielraum** (Minuten, um die er später beliefert werden darf – die einzige
Angabe, die eine Zusage lockert).

---

## Architektur

```mermaid
flowchart TD
    CSV["daten/*.csv<br/>Kunden · Fahrzeuge"] --> IMP["Import → PostGIS"]
    IMP --> MAT["Distanz-/Zeitmatrix (OSRM)"]
    MAT --> VRP["Solver (OR-Tools)<br/>common/vrp.py"]
    VRP --> TJ["output/tours.json"]
    TJ --> MAP["Karte (Leaflet)"]
    TJ --> PDF["Routen-PDFs"]
    TJ --> DASH["Dashboard"]
    TJ --> GUI["Desktop-GUI<br/>Planung · Umplanen"]
    GUI -. "Umplanung schreibt zurück" .-> TJ
```

- **Kern** (`common/`): Modell, Solver, Kennzahlen, Editor, Zeit-/Abdeckungsprüfung.
- **GUI** (`gui/`): Schale + Bereiche, Gantt (`zeitleiste.py`), Routen-Editor.
- **Agenten** (`data-agent/`, `solver-agent/`, `output-agent/`): Import, Matrix/Solver,
  Karte/PDF/Dashboard.
- **Orchestrator** (`orchestrator/run_pipeline.py`): der Ende-zu-Ende-Lauf.
- Stack: **PostgreSQL/PostGIS · OSRM · Google OR-Tools · Leaflet · reportlab**,
  containerisiert mit **Docker Compose**.

## Tests

```bash
./scripts/tests_alle.sh                # Host-Suiten (kein Docker nötig)
./scripts/tests_alle.sh --mit-docker   # zusätzlich Solver-/DB-/OSRM-Suiten im Container
```

## Daten & Datenschutz

Im Repo liegen ausschließlich **anonyme Beispieldaten** (`daten/*.csv`, Raum Berlin). Echte
Kunden-/Betriebsdaten gehören nicht ins Repo – reale `daten/*.csv`, Geocoding-Caches und
erzeugte Ausgaben sind per `.gitignore` ausgeschlossen. Eigene Stammdaten lassen sich in der
GUI pflegen oder aus Excel importieren.

## Lizenz

MIT-Lizenz (siehe [`LICENSE`](LICENSE)). Verwendete
Open-Source-Komponenten stehen unter ihren jeweiligen Lizenzen. Kartendaten
© OpenStreetMap-Mitwirkende (ODbL), Basemap-Kacheln © CARTO.

Die MIT-Bedingungen gelten nur für die eigenen Werkanteile. Drittkomponenten:

- Google OR-Tools – Apache License 2.0
- OSRM (osrm-backend) – BSD 2-Clause
- Qt / PySide6 – LGPL v3
- PostgreSQL / PostGIS – PostgreSQL License
- Leaflet – BSD 2-Clause
