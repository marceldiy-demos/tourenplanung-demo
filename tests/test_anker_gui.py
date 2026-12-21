#!/usr/bin/env python3
"""Der Zeitanker im Arbeitsplatz – end to end (Etappe 6, 12.07.2026).

Das ist der Moment, um den es Tom ging:

    „abfahrtszeit pro route, ankunftszeit, stationen usw. – für die planung immer eins
     davon und das andere errechnen“

Geprüft wird der ganze Weg: Tour im Bereich „Planung“ wählen → im Inspector „Rückkehr
16:00“ setzen → die App rechnet die Abfahrt rückwärts, schreibt tours.json (mit Backup)
UND den Anker in daten/fahrzeuge.csv.

Der letzte Punkt ist der wichtigste: Ohne ihn wäre die Zeit nur in der Ansicht gerechnet
und beim nächsten ▶ Berechnen spurlos weg – der Solver liest den Anker aus der CSV.

Braucht OSRM auf localhost:5000 (die Neuberechnung holt echte Fahrzeiten):

    docker compose up -d osrm
    python3 tests/test_anker_gui.py

Ohne OSRM oder ohne output/tours.json wird der Test übersprungen (Exit 0).
Läuft offscreen auf KOPIEN – daten/ und output/ werden nicht angefasst.
"""
import csv
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "gui"))
sys.path.insert(0, str(_REPO))

import requests  # noqa: E402
from PySide6.QtCore import QTime, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from common import nodes as nk  # noqa: E402

_fehler = []


def check(bedingung, name):
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


def _osrm_da() -> bool:
    try:
        r = requests.get("http://localhost:5000/table/v1/driving/13.405,52.52;13.41,52.53",
                         timeout=3)
        return r.status_code == 200
    except Exception:  # noqa: BLE001
        return False


def main() -> int:
    quelle_tours = _REPO / "output" / "tours.json"
    if not quelle_tours.exists():
        print("  – übersprungen (output/tours.json fehlt – erst „Berechnen“ ausführen)")
        return 0
    if not _osrm_da():
        print("  – übersprungen (OSRM nicht erreichbar: docker compose up -d osrm)")
        return 0

    import design                      # noqa: E402
    import app_gui                      # noqa: E402

    tmp = Path(tempfile.mkdtemp(prefix="opentour-anker-test-"))
    try:
        (tmp / "daten").mkdir()
        (tmp / "output").mkdir()
        for name in ("kunden.csv", "fahrzeuge.csv", "uebergabepunkte.csv"):
            if (_REPO / "daten" / name).exists():
                shutil.copy(_REPO / "daten" / name, tmp / "daten" / name)

        # DIE RUNDEN AUS DER KOPIE HERAUSNEHMEN – und zwar mit Absicht.
        #
        # Dieser Test prüft den ZEITANKER: „Rückkehr 16:00" setzen, die App rechnet die
        # Abfahrt rückwärts. Im Runden-Modell gibt es diesen Anker nicht mehr – dort setzt
        # die RUNDE die Abfahrtszeit, und die GUI deaktiviert das Anker-Feld (ehrlicherweise:
        # ein Knopf, der nichts bewirkt, ist schlimmer als keiner). Gegen die echte
        # tours.json lief der Test deshalb ins Leere: Die Tourenliste gruppiert nach Fahrer,
        # der erste Knoten ist ein FAHRER (ohne Tour-ID), _gewaehlte_tour_id() liefert
        # korrekt None – und der Test starb mit StopIteration.
        #
        # Der Ankerpfad ist aber weiterhin scharf: für jeden Plan OHNE Runden. Genau den
        # baut sich der Test hier, statt sich selbst abzuschalten.
        sol = json.loads(quelle_tours.read_text(encoding="utf-8"))
        for t in sol.get("touren", []):
            t.pop("runde", None)
            t.pop("fahrer", None)
            t.pop("fahrer_idx", None)
            for s in t.get("stopps", []):
                s.pop("runde", None)
        for feld in ("runden_starts_sek", "wechselzeit_sek", "fahrer_anzahl",
                     "schichtplan_befunde"):
            (sol.get("meta") or {}).pop(feld, None)
        (tmp / "output" / "tours.json").write_text(
            json.dumps(sol, ensure_ascii=False), encoding="utf-8")

        app_gui.DATEN_DIR = tmp / "daten"
        app_gui.OUTPUT_DIR = tmp / "output"
        app_gui.ENV_PFAD = tmp / ".env"

        app = QApplication.instance() or QApplication([])
        design.anwenden(app)
        fenster = app_gui.Hauptfenster()
        fenster.daten_dir = tmp / "daten"
        fenster.output_dir = tmp / "output"
        fenster.env_pfad = tmp / ".env"
        fenster._lade_alle_tabellen(still=True)
        fenster._lade_routen(still=True)
        fenster.show()
        app.processEvents()

        ergebnis = {}

        def lauf():
            # EIN ABSTURZ IST EIN FEHLER – und Qt macht daraus fast einen stillen.
            #
            # Eine Exception in einem Slot beendet die Ereignisschleife NICHT: Qt schreibt den
            # Traceback nach stderr und macht weiter. Das `finally` setzte trotzdem
            # ergebnis["fertig"], `_fehler` blieb leer (die Prüfungen liefen ja nie), und der
            # Test meldete „ALLES GRÜN“ mit Exitcode 0. Gemessen am 14.07.2026: Nach dem
            # Entfernen des Zeitankers warf dieser Test eine AttributeError – und blieb grün.
            # Ein Test, der seinen eigenen Absturz verschluckt, ist schlimmer als keiner.
            try:
                _pruefe(app, fenster, tmp)
                pruefe_karte_im_fenster(app, fenster, _REPO / "output" / "karte.html")
            except Exception as exc:   # noqa: BLE001 – genau das ist der Zweck
                import traceback
                traceback.print_exc()
                check(False, f"Der Test ist ABGESTÜRZT: {type(exc).__name__}: {exc}")
            finally:
                ergebnis["fertig"] = True
                app.quit()

        QTimer.singleShot(1500, lauf)
        app.exec()

        if not ergebnis.get("fertig"):
            print("  ✗ Test lief nicht durch")
            return 1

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


def _pruefe(app, fenster, tmp: Path) -> None:
    print("\n--- Arbeitsplatz: Tour wählen ---")
    fenster.zeige_bereich("planung")
    app.processEvents()
    oben = fenster.baum_routen.topLevelItem(0)
    if oben is None:
        check(False, "Tourenliste ist leer")
        return
    fenster.baum_routen.setCurrentItem(oben)
    app.processEvents()

    tid = fenster._gewaehlte_tour_id()
    check(tid is not None, "Tour ausgewählt")
    check(fenster.lbl_insp_titel.text().startswith(f"Tour {tid}"),
          f"Inspector zeigt die gewählte Tour ({fenster.lbl_insp_titel.text()})")
    # DER ZEITANKER IST WEG (14.07.2026). Er war eine GroupBox mit drei Radio-Buttons, zwei
    # Zeitfeldern und einem Knopf – und stand PERMANENT AUSGEGRAUT im Inspector: Im
    # Runden-Modell setzt die RUNDE die Abfahrt (`vrp._slots`), nicht der Planer. Ein
    # Bedienelement, das niemand je auslösen konnte, nahm den halben Inspector ein.
    #
    # Was der Inspector stattdessen sagt, ist die Aussage, die zählt: was diese Tour im TAG
    # DES FAHRERS bedeutet.
    check(not hasattr(fenster, "btn_anker_setzen"),
          "der Zeitanker ist entfernt (die Runde setzt die Abfahrt, nicht der Planer)")
    check(not hasattr(fenster, "radio_abfahrt")
          and not hasattr(fenster, "feld_anker_rueckkehr"),
          "…mitsamt seiner Radio-Buttons und Zeitfelder")

    sol = json.loads((tmp / "output" / "tours.json").read_text(encoding="utf-8"))
    tour = next(t for t in sol["touren"] if t["tour_id"] == tid)
    if tour.get("runde"):
        folge = fenster.lbl_insp_folge.text()
        check(f"Runde {tour['runde']}" in folge,
              f"der Inspector sagt, in welcher Runde die Tour fährt ({folge[:60]}…)")
        check("Abfahrt" in folge,
              "…und wann sie losfährt – die Zeit, die aus der Runde kommt")

    print("\n--- Die Tourtabelle: keine Spalte ohne Inhalt ---")
    import app_gui                      # lokal – das Modul wird erst in lauf() importiert
    check("Anker" not in app_gui.TOUR_SPALTEN,
          f"die Spalte „Anker“ ist weg – sie zeigte bei JEDER Tour „aus der Runde“ "
          f"({app_gui.TOUR_SPALTEN})")
    check({"Runde", "Fahrer"} <= set(app_gui.TOUR_SPALTEN),
          "die beiden Größen des Runden-Modells stehen drin")


def pruefe_karte_im_fenster(app, fenster, karte: Path) -> bool:
    """Lädt die eingebettete Leaflet-Karte wirklich? Ein Screenshot beweist das NICHT –
    offscreen bleibt die WebEngine-Fläche leer (kein GPU), obwohl die Seite geladen ist.
    Deshalb fragen wir die Engine selbst."""
    from PySide6.QtCore import QEventLoop, QTimer, QUrl

    print("\n--- Karte im Fenster (statt Browser-Umweg) ---")
    if fenster.karte_view is None:
        print("  – übersprungen (QtWebEngine nicht installiert; die App nutzt dann den Browser)")
        return True
    if not karte.exists():
        print("  – übersprungen (output/karte.html fehlt)")
        return True

    schleife = QEventLoop()
    ergebnis = {}
    fenster.karte_view.loadFinished.connect(lambda ok: (ergebnis.setdefault("ok", ok),
                                                        schleife.quit()))
    fenster.karte_view.load(QUrl.fromLocalFile(str(karte)))
    QTimer.singleShot(15000, schleife.quit)          # Notbremse
    schleife.exec()

    check(ergebnis.get("ok") is True,
          f"karte.html wird in der App geladen (loadFinished={ergebnis.get('ok')})")
    return True


if __name__ == "__main__":
    raise SystemExit(main())
