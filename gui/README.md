# GUI – OpenTour (Daten & Ergebnisse)

> **⚠ VERALTET.** Diese Datei beschreibt die GUI mit sechs Registerkarten und Speichern-Knöpfen.
> Die gibt es seit dem UX-Umbau (12.07.2026) nicht mehr: Heute sind es **sechs Bereiche in einer
> Seitenspalte** (Überblick · Stammdaten · Planung · Auswertung · **Zusagen** · Einstellungen),
> **eine** Primäraktion (▶ Berechnen) und **automatisches Speichern**.
>
> Seit dem Umbau auf das **Lieferzeit-Versprechen** (13.07.2026, abends) sind außerdem
> verschwunden: die **Ladekapazität** (kein einschränkender Faktor), der **Füllgrad**, die
> **Split-Kunden** und die Fahrer-**Bündelung**. Der **Zeitanker** ist im Runden-Modell
> wirkungslos (die Runde setzt die Abfahrt) und in der GUI ausgegraut. Neu ist der Bereich
> **„Zusagen“** – das Parameter-Cockpit mit den Runden (Abfahrt *und* Frist), dem
> Rückkehr-Modus, der Prio und den Knöpfen „🔎 Verbesserungen suchen“ / „⇄ Varianten
> vergleichen“.
>
> **Die gültige Beschreibung ist die Bedienungsanleitung** (`docs/bedienungsanleitung.html`,
> Quelle `gui/hilfe_inhalt.py`). Diese Datei bleibt nur als Historie liegen – nichts hier
> abschreiben.

PySide6-Desktop-App mit Registerkarten, um die editierbaren Daten (`daten/*.csv`)
zu pflegen, die Konfiguration (`.env`) zu setzen, die Docker-Pipeline zu starten
und die Ergebnisse (`output/tours.json`) anzusehen.

Die App ändert **keine** anderen Projektdateien. Geschrieben werden nur:

- die editierbaren Dateien `daten/kunden.csv`, `daten/fahrzeuge.csv`,
  `daten/uebergabepunkte.csv` (per „Speichern")
- die `.env` in der Repo-Wurzel (per „Einstellungen speichern")

und es werden Prozesse gestartet (`docker compose …`, Nominatim-Abfrage). Dateien und Links
öffnet `QDesktopServices` – plattformneutral, damit die Ergebnisse auch unter Windows aufgehen.

## Start

```bash
# Abhängigkeiten: siehe requirements-gui.txt in der Repo-Wurzel.
# Unter Linux kommt PySide6 meist aus den Distributionspaketen – dann genügt der Rest.
python3 gui/app_gui.py
```

Oder per Desktop-Starter: `gui/opentour.desktop` nach
`~/.local/share/applications/` kopieren, die Pfade in `Exec=`/`Path=` auf das eigene
Repo-Verzeichnis setzen und danach `update-desktop-database ~/.local/share/applications/`
ausführen.

## Registerkarten

1. **Kunden** – Tabelle aus `daten/kunden.csv`
   (`kundennr, name, strasse, plz, ort, bedarf, split, split_teil1, split_teil2, lat, lon`).
   `split` ist eine Ja/Nein-Auswahl (gespeichert als `ja` bzw. leer). Buttons:
   Zeile hinzufügen · Markierte löschen · **Adresse → Koordinaten** (geokodiert
   `strasse, plz ort` der markierten Zeile via Nominatim, füllt `lat`/`lon`) ·
   **Aus Excel importieren…** (`.xlsx` via openpyxl; fehlt openpyxl, kommt ein
   Hinweis statt Absturz – dann als CSV speichern) · Speichern (Tabelle → CSV, UTF-8).
   Wird beim Start automatisch geladen.
2. **Fahrzeuge** – Tabelle aus `daten/fahrzeuge.csv`
   (`name, fahrer, anker_typ, anker_zeit, gesperrt` – **keine Kapazität mehr**);
   Zeilen hinzufügen/löschen, speichern.
3. **Übergabepunkte** – Tabelle aus `daten/uebergabepunkte.csv`
   (`name, lat, lon, ziel_kundennr, menge`); Zeilen hinzufügen/löschen,
   **Adresse → Koordinaten** (geokodiert „`name`, der Region"), speichern.
   `ziel_kundennr` ist Freitext und muss einer `kundennr` entsprechen.
4. **Berechnen** – Formular für Depot (`DEPOT_NAME/LAT/LON` + Adresse →
   Koordinaten) sowie Zeit/Solver (`TOUR_START`, `HALTEZEIT_MIN`,
   `MAX_TOURDAUER_H`, `SOLVER_LIMIT_TIME_S`, `TIME_FACTOR`, `RANDOM_SEED`).
   „Einstellungen speichern" schreibt genau diese Schlüssel in die `.env`.
   Aktionen (speichern vorher automatisch `.env` **und** alle drei Tabellen):
   - **Berechnen** → `docker compose run --rm app python orchestrator/run_pipeline.py --source datei`.
     Live-Log; nach Exit 0 wird die Routen-Ansicht automatisch geladen.
   - ~~**Dummy-Daten neu erzeugen**~~ – **ENTFERNT** (13.07.2026). Der Knopf rief
     `data-agent/dummy_generator.py --to-csv` auf, und das überschrieb `daten/kunden.csv`
     und `daten/fahrzeuge.csv` mit den ALTEN Spaltenköpfen und **ohne Backup** – ein Klick
     kostete die echten Stammdaten des Betriebs. Der Generator ist stillgelegt und bricht auch beim
     Direktaufruf ab. **Diesen Befehl nicht abschreiben.**
   Während eines Laufs sind die Run-Buttons gesperrt.
5. **Routen** – „Ergebnis laden" liest `output/tours.json` und zeigt je Tour einen
   Baum: oberste Ebene `Tour … · Fahrzeug · Fahrzeit · Distanz`, darunter die
   Stopps (Seq · Ankunft · Typ · Name · Adresse). Buttons öffnen
   `output/karte.html`, den `output/`-Ordner und `output/report.md`.

Das **Log** (stdout + stderr gemischt) ist unter allen Reitern sichtbar. Fehlt
`docker`, erscheint eine rote `[FEHLER]`-Zeile statt eines Absturzes.

## In die `.env` geschriebene Schlüssel

`DEPOT_NAME`, `DEPOT_LAT`, `DEPOT_LON`, `TOUR_START` (als `HH:MM`),
`HALTEZEIT_MIN`, `MAX_TOURDAUER_H`, `SOLVER_LIMIT_TIME_S`, `TIME_FACTOR`,
`RANDOM_SEED`.

## Voraussetzungen für echte Läufe

- `docker` inkl. `compose`-Plugin im PATH.
- Für den Excel-Import optional `openpyxl` (sonst Kundenliste als CSV pflegen).
- Die Pipeline erwartet laufende `db`-/`osrm`-Services bzw. aufbereitete
  OSRM-Daten (siehe Repo-`README.md`).
