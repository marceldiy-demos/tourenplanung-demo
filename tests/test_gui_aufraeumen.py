#!/usr/bin/env python3
"""Sichert das Aufräumen der Oberfläche ab (Etappe 1 des UX-Umbaus, 12.07.2026).

Zwei Dinge werden geprüft:

1. KEINE DUBLETTEN. Vorher gab es „Berechnen“ zweimal, „Hilfe“ zweimal, „PDF/Karte:
   gewählte Route“ zweimal, dazu vier nutzlose „Speichern“-Knöpfe (``_starte_prozess``
   speicherte ohnehin) und zwei Knöpfe für dasselbe Neuladen. Dieser Test schlägt fehl,
   sobald eine dieser Aktionen wieder doppelt auftaucht.

2. AUTOMATISCHES SPEICHERN — und seine Absicherung. Mit den „Speichern“-Knöpfen ist auch
   das „nicht speichern“ verschwunden: Wer Zeilen löscht und das Fenster schließt, hätte
   sie sonst unwiderruflich verloren. Deshalb:
     - ``removeRow`` feuert KEIN ``itemChanged`` – ohne den expliziten Dirty-Marker bliebe
       eine Löschung ungespeichert (der Bug, den dieser Test fixiert hält),
     - Löschen fragt nach,
     - vor jedem Überschreiben entsteht eine ``.bak``-Kopie des letzten Stands.

Läuft offscreen, ohne Bildschirm, auf einer KOPIE der Stammdaten – ``daten/`` wird nicht
angefasst.

    python3 tests/test_gui_aufraeumen.py
"""
import csv
import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "gui"))

from PySide6.QtCore import QTimer                     # noqa: E402
from PySide6.QtWidgets import (                       # noqa: E402
    QApplication, QMessageBox, QPushButton,
)

import app_gui                                          # noqa: E402

_fehler: list[str] = []


def check(bedingung, name: str) -> None:
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


def _csv_zeilen(pfad: Path) -> list:
    with open(pfad, encoding="utf-8-sig", newline="") as fh:
        return list(csv.reader(fh))


def _antworte(app, knopf) -> None:
    """Klickt den Knopf im offenen Rückfrage-Dialog (Löschen-Bestätigung)."""
    for w in app.topLevelWidgets():
        if isinstance(w, QMessageBox) and w.isVisible():
            w.button(knopf).click()


def pruefe_keine_dubletten(fenster) -> None:
    print("\n--- Jede Aktion genau einmal ---")
    texte = [b.text() for b in fenster.findChildren(QPushButton)]

    check(texte.count("▶ Berechnen") == 1,
          f"„▶ Berechnen“ genau einmal (gefunden: {texte.count('▶ Berechnen')})")
    check("Berechnen" not in texte,
          "kein zweiter „Berechnen“-Knopf im Berechnen-Reiter")
    check(texte.count("❓ Hilfe") == 1,
          f"„Hilfe“ genau einmal (gefunden: {texte.count('❓ Hilfe')})")
    check(texte.count("Speichern") == 0,
          f"keine „Speichern“-Knöpfe mehr (gefunden: {texte.count('Speichern')})")
    check("Einstellungen speichern" not in texte,
          "kein „Einstellungen speichern“ mehr (.env wird automatisch geschrieben)")
    check("Aktualisieren" not in texte and "Ergebnis laden" not in texte,
          "kein manuelles Neuladen mehr (QFileSystemWatcher)")
    check("Karte: alle Touren" not in texte and "Report öffnen" not in texte
          and "Karte öffnen" not in texte and "Auswertung öffnen" not in texte,
          "Ausgaben nur noch im Menü „Exportieren“")
    check("PDF: gewählte Route" not in texte and "Karte: gewählte Route" not in texte,
          "Tour-Aktionen nur noch im Kontextmenü")
    # Der Editor sitzt jetzt im Inspector („Stopps bearbeiten…“) und im Kontextmenü der Tour –
    # die alte Knopfreihe unter der Tourenliste ist weg. Erreichbar bleiben muss er.
    check(hasattr(fenster, "btn_editor") and "bearbeiten" in fenster.btn_editor.text(),
          f"der Routen-Editor bleibt erreichbar (Knopf: "
          f"{getattr(fenster, 'btn_editor', None) and fenster.btn_editor.text()!r})")
    check(hasattr(fenster, "btn_export") and fenster.btn_export.menu() is not None,
          "Menü „Exportieren“ vorhanden")


def pruefe_schale(fenster) -> None:
    """FÜNF Bereiche, und die App öffnet im Arbeitsplatz.

    14.07.2026: Der Bereich „Überblick“ ist entfallen – „schaue ich gar nicht an“ (Tom).
    Seine fünf Kennzahlen stehen jetzt über dem Gantt, wo man sie beim Planen sieht. Die
    Reihenfolge ist der Arbeitsablauf: Planung → Auswertung → Zusagen → Stammdaten → Technik.
    """
    print("\n--- Fünf Bereiche, Start im Arbeitsplatz ---")
    check(fenster.seitenspalte.count() == 5,
          f"fünf Bereiche in der Seitenspalte (sind {fenster.seitenspalte.count()})")
    check(fenster.BEREICHE == ["planung", "auswertung", "cockpit", "stammdaten",
                               "einstellungen"],
          f"Planung · Auswertung · Zusagen · Stammdaten · Einstellungen "
          f"(sind {fenster.BEREICHE})")
    check(fenster.seiten.count() == 5, "fünf Seiten im Stapel")
    check(fenster.BEREICHE[0] == "planung",
          "die App öffnet im Arbeitsplatz, nicht auf einer Startseite")
    check("ueberblick" not in fenster.BEREICHE,
          "der Bereich „Überblick“ ist weg – seine Kennzahlen stehen über dem Gantt")

    fenster.zeige_bereich("auswertung")
    check(fenster.seiten.currentIndex() == 1, "Navigation schaltet die Seite um")
    fenster.zeige_bereich("planung")

    check(not hasattr(fenster, "tabs"),
          "die alte Reiterleiste auf oberster Ebene ist weg")
    # Zwei seit dem 14.07.2026: „Fahrzeuge“ braucht der Planer nicht (die Wagen bleiben in
    # der CSV und im Solver), „Übergabepunkte“ ist immer leer (Split/Sync sind abgeschaltet).
    check(hasattr(fenster, "stamm_reiter") and fenster.stamm_reiter.count() == 2,
          f"Stammdaten: nur noch Kunden und Fahrer "
          f"(sind {getattr(fenster, 'stamm_reiter', None) and fenster.stamm_reiter.count()})")
    check([fenster.stamm_reiter.tabText(i) for i in range(fenster.stamm_reiter.count())]
          == ["Kunden", "Fahrer"], "…in dieser Reihenfolge")

    # Der Knopf „Fahrer vorschlagen…“ / „Schichten anzeigen…“ ist entfallen: Er bündelte
    # Touren zu Schichten – eine Rechnung aus dem toten Modell. Im Runden-Modell BAUT der
    # Solver die Schichten.
    check(not hasattr(fenster, "btn_fahrer_vorschlag"),
          "der Schichtplanungs-Knopf ist weg (der Solver baut die Schichten selbst)")

    # SORTIEREN NUR OHNE ZELL-WIDGETS. QTableWidget verschiebt beim Sortieren die Items, aber
    # NICHT die Zell-Widgets: Die Auslastungsbalken blieben stehen, während die Zeilen darunter
    # durchtauschen – jeder Balken gehörte danach zum falschen Menschen.
    check(fenster.tabelle_kunden.isSortingEnabled(),
          "die Kundentabelle lässt sich über die Kopfzeile sortieren")
    check(fenster.tabelle_fahrer_stamm.isSortingEnabled(),
          "die Fahrer-Stammdaten ebenso")
    check(not fenster.tabelle_fahrer.isSortingEnabled()
          and not fenster.tabelle_dashboard.isSortingEnabled(),
          "die Tabellen MIT Auslastungsbalken sortieren NICHT (Zell-Widgets folgen nicht mit)")

    kpis = set(fenster._kpi.keys())
    check(kpis == {"offen", "probleme", "fahrer", "strecke", "ausl"},
          f"genau fünf Kennzahlen, jede handlungsleitend (sind {sorted(kpis)})")
    check(not hasattr(fenster, "_chart_km"),
          "die drei Balkendiagramme sind weg – die Zahl steht jetzt neben ihrer Tour")
    # Die Spaltenzahl wird NICHT hart hingeschrieben, sondern gegen die eine Liste geprüft,
    # aus der die Tabelle gebaut wird. Sonst ist dieser Test bei jeder neuen Spalte rot,
    # ohne dass etwas kaputt wäre – genau das ist zweimal passiert (Kapazität raus: 11 → 10,
    # Runde rein: 10 → 11).
    #
    # Was hier WIRKLICH geprüft werden soll, ist inhaltlich: Die Kapazität (Füllgrad) ist
    # weg, und die Größen des Runden-Modells sind da.
    from gui.app_gui import TOUR_SPALTEN
    check(fenster.tabelle_dashboard.columnCount() == len(TOUR_SPALTEN),
          f"Tourtabelle hat so viele Spalten wie TOUR_SPALTEN "
          f"({fenster.tabelle_dashboard.columnCount()} vs. {len(TOUR_SPALTEN)})")
    check("Kapazität" not in TOUR_SPALTEN,
          "keine Spalte „Kapazität“ mehr (sie zeigte zuletzt „0 % (47/0)“ – 47 war die "
          "Zahl der Belieferungen)")
    check({"Runde", "Fahrer"} <= set(TOUR_SPALTEN),
          f"dafür „Runde“ und „Fahrer“ – die beiden Größen des Runden-Modells "
          f"(sind {TOUR_SPALTEN})")

    # Der Hauptknopf muss der EINZIGE gefüllte sein – sonst zerfällt die Hierarchie.
    check(fenster.btn_berechnen.objectName() == "primaer",
          "▶ Berechnen ist als Primäraktion markiert (orange)")
    primaere = [b for b in fenster.findChildren(QPushButton) if b.objectName() == "primaer"]
    check(len(primaere) == 1, f"genau EIN gefüllter Knopf im Fenster (sind {len(primaere)})")


def pruefe_autosave(app, fenster, daten_dir: Path) -> None:
    print("\n--- Automatisch speichern statt „Speichern“-Knopf ---")
    csv_pfad = daten_dir / "fahrzeuge.csv"
    vorher = _csv_zeilen(csv_pfad)

    check(not fenster._dirty_tabellen and not fenster._dirty_env,
          "nach dem Start ist nichts als ungespeichert markiert")

    fenster.tabelle_fahrzeuge.item(0, 0).setText("Klein-1-geaendert")
    check(fenster._dirty_tabellen, "Zellenänderung wird als offen erkannt")
    stammdaten = fenster.seitenspalte.item(fenster.BEREICHE.index("stammdaten")).text()
    check("●" in stammdaten,
          f"Punkt am Bereich „Stammdaten“ zeigt offene Änderungen (ist {stammdaten!r})")

    fenster.zeige_bereich("einstellungen")   # Bereichswechsel = Speicherzeitpunkt
    app.processEvents()
    check(_csv_zeilen(csv_pfad)[1][0] == "Klein-1-geaendert",
          "Bereichswechsel schreibt die CSV")
    check(not fenster._dirty_tabellen, "danach nicht mehr als offen markiert")

    bak = daten_dir / "fahrzeuge.csv.bak"
    check(bak.exists(), "Sicherungskopie .bak angelegt")
    check(_csv_zeilen(bak) == vorher, "Sicherungskopie enthält den Stand VOR dem Schreiben")

    print("\n--- Löschen ist endgültig, also mit Rückfrage und Marker ---")
    n_vor = fenster.tabelle_fahrzeuge.rowCount()
    QTimer.singleShot(80, lambda: _antworte(app, QMessageBox.StandardButton.Cancel))
    fenster.tabelle_fahrzeuge.selectRow(0)
    fenster._markierte_loeschen(fenster.tabelle_fahrzeuge)
    check(fenster.tabelle_fahrzeuge.rowCount() == n_vor,
          "Rückfrage abgebrochen ⇒ keine Zeile verschwindet")

    QTimer.singleShot(80, lambda: _antworte(app, QMessageBox.StandardButton.Yes))
    fenster.tabelle_fahrzeuge.selectRow(0)
    fenster._markierte_loeschen(fenster.tabelle_fahrzeuge)
    check(fenster.tabelle_fahrzeuge.rowCount() == n_vor - 1,
          "Rückfrage bestätigt ⇒ Zeile weg")
    # Der eigentliche Regressionsschutz: removeRow löst kein itemChanged aus.
    check(fenster._dirty_tabellen,
          "Löschung wird als ungespeichert erkannt (sonst ginge sie beim Schließen verloren)")

    fenster.close()
    app.processEvents()
    check(len(_csv_zeilen(csv_pfad)) == len(vorher) - 1,
          "Fenster schließen schreibt die Löschung in die CSV")


def pruefe_veraltet(fenster, daten_dir: Path, output_dir: Path) -> None:
    print("\n--- „Ergebnis veraltet“ (die App wusste es, sagte es aber nie) ---")
    output_dir.mkdir(parents=True, exist_ok=True)
    tours = output_dir / "tours.json"
    tours.write_text('{"meta": {}, "tours": []}', encoding="utf-8")

    os.utime(tours, (1, 1))                  # Ergebnis älter als die Daten
    check(fenster._ergebnis_veraltet(), "CSV jünger als tours.json ⇒ veraltet")

    os.utime(tours, None)                    # Ergebnis frisch
    check(not fenster._ergebnis_veraltet(), "frische tours.json ⇒ nicht veraltet")

    tours.write_text('{"meta": {"manuell_bearbeitet": "2026-07-12T09:02"}, "tours": []}',
                     encoding="utf-8")
    check(fenster._manuell_bearbeitet(), "von Hand bearbeitete Touren werden erkannt")


def pruefe_kein_nacktes_eingabefeld(fenster) -> None:
    """KEIN Eingabefeld im ganzen Fenster darf das Mausrad ohne Fokus annehmen.

    Das ist der strukturelle Riegel – kein Einzelfall-Test. Am 13.07.2026 hat diese eine
    Qt-Voreinstellung an EINEM Abend dreimal zugeschlagen:
      * .env: Rundenzeiten verstellt → zwei Fahrer mehr, gut 200 km weiter,
      * daten/kunden.csv: einem Kunden ein `split = ja` verpasst,
      * Depot-Koordinaten (die Stelle, an der JEDE Tour beginnt und endet).

    Wer künftig ein QSpinBox/QTimeEdit/QComboBox einbaut, statt ZahlFeld/ZeitFeld/AuswahlFeld
    zu nehmen, macht diesen Test rot.
    """
    from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QSpinBox, QTimeEdit
    import felder

    print("\n--- Kein Eingabefeld nimmt das Mausrad ohne Fokus ---")
    geschuetzt = (felder.ZeitFeld, felder.ZahlFeld, felder.KommaFeld, felder.AuswahlFeld)
    nackt = []
    for klasse in (QSpinBox, QDoubleSpinBox, QTimeEdit, QComboBox):
        for w in fenster.findChildren(klasse):
            # QComboBox/QSpinBox stecken auch INNEN in anderen Widgets (z. B. das Editierfeld
            # einer QDoubleSpinBox) – nur die direkt gebauten zählen.
            if isinstance(w, geschuetzt):
                continue
            if w.parent() is not None and isinstance(w.parent(), geschuetzt):
                continue
            nackt.append(f"{type(w).__name__}({w.objectName() or '?'})")

    check(not nackt,
          f"jedes Eingabefeld ist radfest (nackt gefunden: {sorted(set(nackt)) or 'keins'})")


def pruefe_stammdaten_gegen_das_mausrad(app, fenster, daten_dir: Path) -> None:
    """Keine Auswahlbox mehr IN der Kundentabelle – und die Sortierung vertauscht nichts.

    ZWEI ECHTE VORFÄLLE, dieselbe Zelle:

    1) MAUSRAD (13.07.2026): Kunde 100001 (MAX MUSTERMANN) stand nach einer Sitzung mit
       `split = ja` in daten/kunden.csv, ohne dass es jemand gesetzt hatte. Ursache: eine
       QComboBox in der Zelle. Qt lässt sie das Mausrad verarbeiten, sobald der Zeiger darüber
       steht – ohne Klick, ohne Fokus. Wer durch die Liste scrollt, kippt den Wert; das
       automatische Speichern schreibt ihn in die Stammdaten.

    2) SORTIEREN (14.07.2026, verhindert): QTableWidget verschiebt beim Sortieren die ITEMS,
       aber NICHT die Zell-Widgets. Die Combo bliebe in Zeile 3 stehen, während dort ein
       anderer Kunde hinrutscht – ein `ja`, lautlos einem Fremden zugewiesen.

    Deshalb ist die Spalte jetzt eine gewöhnliche Textzelle. Sie BLEIBT in KUNDEN_SPALTEN und
    damit in der CSV (wer sie dort entfernt, löscht sie beim nächsten Speichern aus der Datei).
    """
    print("\n--- Die Kundentabelle: kein Zell-Widget, kein Datentausch beim Sortieren ---")
    fenster.zeige_bereich("stammdaten")
    app.processEvents()
    tab = fenster.tabelle_kunden
    spalten = app_gui.KUNDEN_SPALTEN
    if "split" not in spalten or tab.rowCount() < 3:
        print("  ! keine split-Spalte / zu wenige Kunden – übersprungen")
        return
    sp_split = spalten.index("split")
    sp_nr = spalten.index("kundennr")
    sp_name = spalten.index("name")

    check(all(tab.cellWidget(r, sp_split) is None for r in range(tab.rowCount())),
          "keine einzige Auswahlbox in der Kundentabelle (weder Mausrad noch Sortierung "
          "können sie noch verschieben)")

    # DER EIGENTLICHE BEWEIS: Nach dem Sortieren gehört jeder Wert noch zu SEINEM Kunden.
    vorher = {}
    for r in range(tab.rowCount()):
        nr = tab.item(r, sp_nr)
        if nr is not None:
            vorher[nr.text()] = (tab.item(r, sp_name).text(),
                                 tab.item(r, sp_split).text())
    tab.sortItems(sp_name)          # nach Name sortieren – die Zeilen tauschen durch
    app.processEvents()
    fehler = []
    for r in range(tab.rowCount()):
        nr = tab.item(r, sp_nr)
        if nr is None or nr.text() not in vorher:
            continue
        soll = vorher[nr.text()]
        ist = (tab.item(r, sp_name).text(), tab.item(r, sp_split).text())
        if ist != soll:
            fehler.append(f"{nr.text()}: {soll} → {ist}")
    check(not fehler,
          f"nach dem Sortieren trägt jeder Kunde noch seine eigenen Werte "
          f"({len(vorher)} geprüft{'' if not fehler else '; VERTAUSCHT: ' + fehler[0]})")
    tab.sortItems(sp_nr)            # Ausgangsordnung wiederherstellen
def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="opentour-gui-test-"))
    try:
        (tmp / "daten").mkdir()
        for name in ("kunden.csv", "fahrzeuge.csv", "uebergabepunkte.csv"):
            quelle = _REPO / "daten" / name
            if quelle.exists():
                shutil.copy(quelle, tmp / "daten" / name)

        # Auf die Kopie umbiegen – die echten daten/*.csv bleiben unangetastet.
        app_gui.DATEN_DIR = tmp / "daten"
        app_gui.OUTPUT_DIR = tmp / "output"
        app_gui.ENV_PFAD = tmp / ".env"

        app = QApplication.instance() or QApplication([])
        fenster = app_gui.Hauptfenster()
        fenster.daten_dir = tmp / "daten"
        fenster.output_dir = tmp / "output"
        fenster.env_pfad = tmp / ".env"
        fenster._lade_alle_tabellen(still=True)
        fenster.show()
        app.processEvents()

        if fenster.tabelle_fahrzeuge.rowCount() == 0:
            print("  ! daten/fahrzeuge.csv ist leer – Test übersprungen.")
            return 0

        pruefe_keine_dubletten(fenster)
        pruefe_schale(fenster)
        pruefe_veraltet(fenster, tmp / "daten", tmp / "output")
        pruefe_autosave(app, fenster, tmp / "daten")
        pruefe_stammdaten_gegen_das_mausrad(app, fenster, tmp / "daten")
        pruefe_kein_nacktes_eingabefeld(fenster)

        print()
        if _fehler:
            print(f"FEHLGESCHLAGEN ({len(_fehler)}):")
            for f in _fehler:
                print("  - " + f)
            return 1
        print("ALLES GRÜN")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
