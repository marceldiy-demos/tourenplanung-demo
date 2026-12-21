#!/usr/bin/env python3
"""Erzeugt die Screenshots für die Bedienungsanleitung nach docs/screenshots/.

Zwei Quellen:
  1. GUI-Reiter: offscreen gerendert (QT_QPA_PLATFORM=offscreen) und per
     Hauptfenster().grab() als PNG gespeichert – kein echter Bildschirm nötig.
  2. Browser-Ansichten (Karte, Dashboard, Anleitung): chromium-browser --headless
     --screenshot auf die HTML-Dateien in output/ bzw. docs/.

Defensiv: Jede Ansicht läuft in try/except mit Meldung pro Bild – eine fehlende
Ansicht (z. B. der Routen-Editor, solange er noch nicht gebaut ist) wird sauber
übersprungen statt das ganze Skript zu reißen. build_hilfe.py setzt für fehlende
Bilder einen sichtbaren Platzhalter ein.

WICHTIG: Geschrieben wird ausschließlich nach docs/screenshots/. Andere Bildordner, aus
denen build_hilfe.py ergänzend liest, bleiben unangetastet.

WICHTIG (13.07.2026): Die GUI SPEICHERT AUTOMATISCH – beim Bereichswechsel, mit Strg+S
und beim Schließen (`_speichere_offenes`). Genau das tut dieses Skript aber die ganze
Zeit: Es klickt sich der Reihe nach durch alle Bereiche. Ein Screenshot-Lauf darf
NIEMALS `daten/*.csv` anfassen – ein Rundungsfehler beim Zurückschreiben einer Zelle
(oder ein CSV-Lesefehler, siehe common/csvlesen.py) würde sonst lautlos die echten
Stammdaten überschreiben, nur weil jemand die Anleitung neu gebaut hat. Deshalb wird
`_speichere_offenes` hier hart stillgelegt (`_kein_autosave`), und am Ende werden die
md5-Summen von daten/ mit denen vom Anfang verglichen: Ein Schutz, den niemand prüft, ist
keiner. Das Skript ist reiner Leser – bis auf docs/screenshots/ und die Ansichts-HTML in
output/ansicht/.

STAND 14.07.2026 – die Oberfläche wurde umgebaut, und dieses Skript folgt ihr:
  * FÜNF Bereiche (`Hauptfenster.BEREICHE`): planung · auswertung · cockpit · stammdaten ·
    einstellungen. Der Bereich „Überblick“ ist ENTFALLEN – seine Kennzahlen stehen jetzt über
    dem Gantt in der Planung.
  * Stammdaten hat nur noch ZWEI Reiter: 0 = Kunden, 1 = Fahrer.
  * Zusagen (`cockpit`) hat DREI Reiter: Kunde · unsere Leute · Verbesserungen.
  * Die Planung hat drei Reiter (Touren · Fahrer · Alle Touren) – sie hängen an einem
    QTabWidget, das die GUI nicht auf `self` legt; es wird deshalb über `findChildren`
    gesucht.
Jeder Dateiname hier muss einem {{IMG:…}} in gui/hilfe_inhalt.py entsprechen – und umgekehrt.

    QT_QPA_PLATFORM=offscreen python3 scripts/make_doc_screenshots.py
"""
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO = Path(__file__).resolve().parent.parent
ZIEL = REPO / "docs" / "screenshots"
DATEN = REPO / "daten"

sys.path.insert(0, str(REPO / "gui"))
sys.path.insert(0, str(REPO))

_ok, _uebersprungen = [], []
# Pfad der Einzeltour-Karte, die die GUI im Lauf erzeugt (output/ansicht/karte_tour_<id>.html).
# Sie liegt bewusst NICHT in output/ – dort weckt jede neue Datei den Dateiwächter der GUI.
_TOURKARTE = None


def _meld_ok(name: str, info: str = "") -> None:
    _ok.append(name)
    print(f"  ✓ {name}" + (f"  ({info})" if info else ""))


def _meld_skip(name: str, grund: str) -> None:
    _uebersprungen.append(name)
    print(f"  – {name} übersprungen: {grund}")


def _daten_fingerabdruck() -> dict:
    """{Dateiname: md5} aller Stammdaten – vorher/nachher verglichen (siehe Modul-Docstring)."""
    werte = {}
    if DATEN.exists():
        for p in sorted(DATEN.iterdir()):
            if p.is_file():
                werte[p.name] = hashlib.md5(p.read_bytes()).hexdigest()
    return werte


# --------------------------------------------------------------------------- GUI
def _kein_autosave(win) -> None:
    """Legt das automatische Speichern still. SIEHE MODUL-DOCSTRING – ohne das kann ein
    Screenshot-Lauf die echten Stammdaten überschreiben."""
    win._speichere_offenes = lambda *a, **k: True
    win._speichere_alle_tabellen = lambda *a, **k: True
    win._speichere_env = lambda *a, **k: True
    win._dirty_tabellen = False
    win._dirty_env = False


def gui_screenshots() -> None:
    """Rendert die GUI offscreen und speichert je Bereich ein PNG."""
    from PySide6.QtCore import QEventLoop, QPoint, Qt, QTimer
    from PySide6.QtWidgets import QApplication  # Import erst hier: Skript bleibt ohne Qt lauffähig
    import design
    import app_gui

    app = QApplication.instance() or QApplication(sys.argv)
    design.anwenden(app)      # sonst zeigen die Screenshots nicht das echte Aussehen
    app.setApplicationName("OpenTour")
    win = app_gui.Hauptfenster()
    _kein_autosave(win)       # MUSS vor dem ersten Bereichswechsel stehen
    win.resize(1600, 1000)
    win.show()
    QApplication.processEvents()
    QApplication.processEvents()

    def warte(ms: int) -> None:
        """Ereignisschleife für ms Millisekunden – die Karte und die Auswertung sind
        QWebEngineViews und laden asynchron; ein `processEvents()` sieht davon nichts."""
        schleife = QEventLoop()
        QTimer.singleShot(ms, schleife.quit)
        schleife.exec()

    def grab_fenster(pfad: Path, ruhe: int = 0) -> None:
        QApplication.processEvents()
        QApplication.processEvents()
        if ruhe:
            warte(ruhe)
        pix = win.grab()
        pix.save(str(pfad))
        _meld_ok(pfad.name, f"{pix.width()}x{pix.height()}")

    def grab_bereich_voll(schluessel: str, name: str, hoehe_max: int = 2600) -> None:
        """Ein Bereich in voller Höhe (er sitzt in einer QScrollArea, das Fenster schneidet
        ihn sonst ab). Betrifft die Zusagen – ihre Reiter sind länger als 1000 px."""
        try:
            win.zeige_bereich(schluessel)
            QApplication.processEvents()
            seite = win.seiten.widget(win.BEREICHE.index(schluessel))
            inner = seite.widget()               # QScrollArea → Innen-Widget
            inner.resize(1560, max(900, min(hoehe_max, inner.sizeHint().height())))
            QApplication.processEvents()
            QApplication.processEvents()
            pix = inner.grab()
            pix.save(str(ZIEL / name))
            _meld_ok(name, f"{pix.width()}x{pix.height()}")
        except Exception as exc:
            _meld_skip(name, str(exc))

    # QWebEngineView lässt sich OFFSCREEN NICHT abfotografieren: Die Seite rendert in einem
    # eigenen Compositor-Prozess, `QWidget.grab()` liefert eine WEISSE Fläche. Ein weißer
    # Block mitten im Bild sieht in der Anleitung aus wie eine kaputte Karte – er ist aber
    # nur ein Artefakt des Doku-Laufs (die alten Bilder vom 12./13.07. hatten ihn auch).
    # Karte und Auswertung bekommen deshalb ihre eigenen, ECHTEN Bilder aus Chromium
    # (map_all.png, gui_auswertung.png); hier wird die Kartenfläche zugeklappt, damit der
    # Inspector den rechten Streifen füllt.
    if getattr(win, "karte_view", None) is not None:
        win.karte_view.parentWidget().hide()

    # Der Bereich „Auswertung“ wird BETRETEN (das schreibt output/auswertung_fenster.html,
    # aus der Chromium unten das echte Bild rendert) – aber nicht fotografiert.
    try:
        win.zeige_bereich("auswertung")
        QApplication.processEvents()
        warte(1500)
    except Exception as exc:
        _meld_skip("auswertung_fenster.html", str(exc))

    # --- Der ARBEITSPLATZ: Planung mit GEWÄHLTER Tour ---------------------------------
    # Nur mit einer Auswahl sind Inspector, Gantt und Liste gefüllt. Ein Bild des leeren
    # Arbeitsplatzes zeigt nichts von dem, was das Kapitel erklärt.
    try:
        win.zeige_bereich("planung")
        QApplication.processEvents()
        oben = win.baum_routen.topLevelItem(0)
        if oben is None:
            _meld_skip("gui_planung.png", "keine Touren geladen – erst „Berechnen“")
            _meld_skip("gui_gantt.png", "keine Touren geladen – erst „Berechnen“")
        else:
            # Beim Gruppieren nach Fahrer (im Runden-Modell der Normalfall) ist die oberste
            # Ebene der MENSCH; die Tour hängt eine Ebene tiefer.
            tour_item = oben if oben.childCount() == 0 else oben.child(0)
            win.baum_routen.setCurrentItem(tour_item)
            QApplication.processEvents()
            warte(1500)
            grab_fenster(ZIEL / "gui_planung.png")

            # Einzeltour-Karte erzeugen (output/ansicht/karte_tour_<id>.html) – Chromium
            # fotografiert sie unten. Ohne diesen Aufruf existiert die Datei nie, und
            # map_tour1.png blieb Lauf für Lauf auf dem Stand alter Daten.
            global _TOURKARTE
            try:
                tid = tour_item.data(0, Qt.ItemDataRole.UserRole)
                if tid is not None:
                    win._karte_zeigen(tid)
                    QApplication.processEvents()
                    warte(500)
                    kandidat = win._ansichts_dir() / f"karte_tour_{tid}.html"
                    if kandidat.exists():
                        _TOURKARTE = kandidat
            except Exception as exc:
                _meld_skip("karte_tour_1.html", str(exc))

            # Der Gantt allein, groß – er ist der Arbeitsplatz und hat ein eigenes Kapitel.
            # Er MUSS auf seine volle Höhe gezogen werden (`noetige_hoehe()` schließt die
            # LEGENDE mit ein – sie ist ein eigenes Widget unter dem Diagramm): Im Fenster
            # passen nicht alle Fahrerzeilen in den Streifen, und ein Gantt, der drei Menschen
            # unterschlägt, taugt nicht als Bild für „so finden Sie die Schwachstelle“.
            gantt = getattr(win, "zeitleiste", None)
            if gantt is None:
                _meld_skip("gui_gantt.png", "keine Zeitleiste im Fenster")
            else:
                if hasattr(gantt, "noetige_hoehe"):
                    hoehe = int(gantt.noetige_hoehe())
                else:                                   # ältere Zeitleiste ohne die Auskunft
                    hoehe = int(gantt.szene.sceneRect().height()) + 60 if gantt.szene else 340
                gantt.resize(1500, max(340, hoehe))
                QApplication.processEvents()
                warte(300)
                pix = gantt.grab()
                pix.save(str(ZIEL / "gui_gantt.png"))
                _meld_ok("gui_gantt.png", f"{pix.width()}x{pix.height()}")
    except Exception as exc:
        _meld_skip("gui_planung.png", str(exc))

    # Der Reiter „Fahrer“ IN der Planung (eine Zeile je Mensch). Das QTabWidget legt die GUI
    # nicht auf `self` – es wird über die Seite gesucht. Eine markierte Zeile zeigt, was das
    # Kapitel verspricht: Ein Fahrer angewählt = alle seine Touren auf der Karte.
    try:
        from PySide6.QtWidgets import QTabWidget
        seite = win.seiten.widget(win.BEREICHE.index("planung"))
        reiter = seite.findChildren(QTabWidget)
        if not reiter:
            _meld_skip("gui_planung_fahrer.png", "kein Reiter-Widget in der Planung gefunden")
        else:
            reiter[0].setCurrentIndex(1)                # 0 Touren · 1 Fahrer · 2 Alle Touren
            if win.tabelle_fahrer.rowCount():
                win.tabelle_fahrer.selectRow(0)
            QApplication.processEvents()
            warte(800)
            grab_fenster(ZIEL / "gui_planung_fahrer.png")
            reiter[0].setCurrentIndex(0)               # zurück auf „Touren“
    except Exception as exc:
        _meld_skip("gui_planung_fahrer.png", str(exc))

    # --- Stammdaten: nur noch ZWEI Reiter (Kunden, Fahrer) -----------------------------
    for idx, name in ((0, "gui_kunden.png"), (1, "gui_fahrer.png")):
        try:
            win.zeige_bereich("stammdaten")
            win.stamm_reiter.setCurrentIndex(idx)
            grab_fenster(ZIEL / name)
        except Exception as exc:
            _meld_skip(name, str(exc))

    # --- Einstellungen ----------------------------------------------------------------
    try:
        win.zeige_bereich("einstellungen")
        grab_fenster(ZIEL / "gui_einstellungen.png")
    except Exception as exc:
        _meld_skip("gui_einstellungen.png", str(exc))

    # --- Zusagen: DREI Reiter, jeder in voller Höhe (QScrollArea) ----------------------
    def grab_cockpit(idx: int, name: str) -> None:
        """Einen Reiter der Zusagen in voller Höhe.

        Die Höhe kommt vom AKTIVEN REITER, nicht vom Innen-Widget: Ein QTabWidget meldet als
        `sizeHint` das Maximum ÜBER ALLE Seiten. Nach dieser Zahl bemessen, bekämen die beiden
        kurzen Reiter die Höhe des langen – und darunter 600 px leere Fläche.
        """
        try:
            win.zeige_bereich("cockpit")
            reiter = win.cockpit_reiter
            reiter.setCurrentIndex(idx)
            QApplication.processEvents()
            seite = win.seiten.widget(win.BEREICHE.index("cockpit"))
            inner = seite.widget()                 # QScrollArea → Innen-Widget
            kopf = reiter.mapTo(inner, QPoint(0, 0)).y()      # Titel, FEST-Kasten, Wächter
            hoehe = (kopf + reiter.tabBar().sizeHint().height()
                     + reiter.currentWidget().sizeHint().height() + 80)   # + Fußzeile
            QApplication.processEvents()
            QApplication.processEvents()
            pix = inner.grab()
            # ZUSCHNEIDEN statt Verkleinern: `inner` sitzt in einer QScrollArea mit
            # `setWidgetResizable(True)` – die setzt jedes `resize()` sofort wieder auf den
            # eigenen sizeHint zurück. Deshalb wird das ganze Innen-Widget abfotografiert und
            # danach auf die Höhe des aktiven Reiters geschnitten.
            if 0 < hoehe < pix.height():
                pix = pix.copy(0, 0, pix.width(), int(hoehe))
            pix.save(str(ZIEL / name))
            _meld_ok(name, f"{pix.width()}x{pix.height()}")
        except Exception as exc:
            _meld_skip(name, str(exc))

    for idx, name in ((0, "gui_zusagen.png"), (1, "gui_zusagen_leute.png"),
                      (2, "gui_zusagen_besser.png")):
        grab_cockpit(idx, name)

    # --- Routen-Editor ----------------------------------------------------------------
    # Kein eigener Bereich, sondern ein Dialog („Route bearbeiten…“ / Doppelklick). Wir
    # instanziieren ihn direkt (offscreen, ohne exec()) und fotografieren ihn. Die echte
    # output/tours.json wird nur GELESEN, über eine Kopie im Tempdir – der Editor darf sie
    # hier nie anfassen.
    #
    # Das Bild heißt `gui_editor.png` und NICHT `gui_routen_editor.png`: Unter dem zweiten
    # Namen legt tests/test_routen_editor_gui.py sein eigenes Bild ab (1440×900, ohne
    # design.anwenden, mit abgeschnittenem Gantt). Zwei Erzeuger für EINEN Dateinamen heißt:
    # Das Bild in der Anleitung wechselt sein Aussehen, je nachdem, ob zuletzt die Tests oder
    # dieses Skript gelaufen sind.
    try:
        tours = REPO / "output" / "tours.json"
        if not tours.exists():
            _meld_skip("gui_editor.png", "output/tours.json fehlt – erst berechnen")
        else:
            import shutil
            import tempfile
            sys.path.insert(0, str(REPO / "gui"))
            from routen_editor import RoutenEditorDialog
            with tempfile.TemporaryDirectory() as tmp:
                kopie = Path(tmp) / "tours.json"
                shutil.copy(tours, kopie)
                dlg = RoutenEditorDialog(str(REPO), str(kopie))
                dlg.resize(1600, 1000)      # der Editor ist dreispaltig – schmal wird er unlesbar
                dlg.show()
                QApplication.processEvents()
                QApplication.processEvents()
                if dlg.touren_liste.count():
                    dlg.waehle_tour(dlg.sol["touren"][0]["tour_id"])
                    dlg.waehle_stopp(2)
                    QApplication.processEvents()
                warte(600)
                pix = dlg.grab()
                pix.save(str(ZIEL / "gui_editor.png"))
                _meld_ok("gui_editor.png", f"{pix.width()}x{pix.height()}")
                dlg._dirty = False
                dlg.close()
    except Exception as exc:
        _meld_skip("gui_editor.png", str(exc))

    # Dialog „Kartenmaterial nachinstallieren“ (Kapitel 9).
    try:
        dlg = app_gui.KartenmaterialDialog(win)
        dlg.resize(dlg.sizeHint())
        dlg.show()
        QApplication.processEvents()
        QApplication.processEvents()
        pix = dlg.grab()
        pix.save(str(ZIEL / "gui_kartenmaterial.png"))
        dlg.close()
        _meld_ok("gui_kartenmaterial.png", f"{pix.width()}x{pix.height()}")
    except Exception as exc:
        _meld_skip("gui_kartenmaterial.png", str(exc))

    win.close()


# ----------------------------------------------------------------------- Browser
def _finde_chromium():
    for name in ("chromium-browser", "chromium", "google-chrome", "chrome"):
        pfad = shutil.which(name)
        if pfad:
            return pfad
    return None


def browser_screenshots() -> None:
    """Karte und Auswertung headless im Browser rendern und knipsen.

    Genau die drei Bilder, die die Anleitung braucht – nicht mehr. Ein Bild, das kein
    {{IMG:…}} in gui/hilfe_inhalt.py referenziert, veraltet nur und verwirrt beim nächsten
    Lauf (die Anleitung von sich selbst zu fotografieren war so ein Fall).
    """
    chromium = _finde_chromium()
    # (Quelle, Zieldatei, Fenstergröße). Die Auswertung bekommt ein HOHES Fenster: Chromium
    # fotografiert nur den sichtbaren Ausschnitt, und die Entscheidungsliste („Was sich
    # verbessern ließe“) steht weit unten – im 900-px-Bild ist sie nicht drauf.
    tourkarte = _TOURKARTE or (REPO / "output" / "ansicht" / "karte_tour_1.html")
    ziele = [
        (REPO / "output" / "karte.html", "map_all.png", "1440,900"),
        (tourkarte, "map_tour1.png", "1440,900"),
        # Die Auswertung IM FENSTER: dieselbe Seite, die die GUI im Bereich „Auswertung“
        # anzeigt (sie schreibt sie beim Betreten). Über Chromium, weil ein QWebEngineView
        # offscreen nur weiß abfotografiert wird – siehe gui_screenshots().
        (REPO / "output" / "auswertung_fenster.html", "gui_auswertung.png", "1440,2400"),
    ]
    if chromium is None:
        for _, name, _g in ziele:
            _meld_skip(name, "kein Chromium gefunden (dnf install chromium)")
        return
    for quelle, name, groesse in ziele:
        try:
            if not quelle.exists():
                _meld_skip(name, f"{quelle.relative_to(REPO)} fehlt (erst „Berechnen“/build)")
                continue
            out = ZIEL / name
            proc = subprocess.run(
                [chromium, "--headless", "--disable-gpu", "--no-sandbox",
                 "--hide-scrollbars", f"--window-size={groesse}",
                 "--virtual-time-budget=12000",
                 f"--screenshot={out}", f"file://{quelle}"],
                capture_output=True, text=True, timeout=120)
            if proc.returncode == 0 and out.exists() and out.stat().st_size > 0:
                _meld_ok(name, f"{out.stat().st_size // 1024} KB")
            else:
                _meld_skip(name, (proc.stderr or proc.stdout).strip()[-200:]
                           or f"Chromium-Exitcode {proc.returncode}")
        except Exception as exc:
            _meld_skip(name, str(exc))


def main() -> int:
    ZIEL.mkdir(parents=True, exist_ok=True)
    print(f"Screenshots nach {ZIEL}")

    # Die Stammdaten sind für dieses Skript TABU (siehe Modul-Docstring). Nicht nur
    # verhindert (`_kein_autosave`), sondern auch nachgewiesen: Ein Schutz, den niemand
    # prüft, ist keiner.
    vorher = _daten_fingerabdruck()

    print("GUI-Ansichten (offscreen):")
    try:
        gui_screenshots()
    except Exception as exc:
        print(f"  ✗ GUI-Screenshots insgesamt fehlgeschlagen: {exc}")

    print("Browser-Ansichten (chromium headless):")
    browser_screenshots()

    nachher = _daten_fingerabdruck()
    if vorher != nachher:
        geaendert = sorted(set(vorher) ^ set(nachher)) + \
            sorted(k for k in set(vorher) & set(nachher) if vorher[k] != nachher[k])
        print(f"  ✗ FEHLER: daten/ wurde verändert: {', '.join(geaendert)}")
        print("    Der Screenshot-Lauf darf die Stammdaten NICHT anfassen "
              "(Auto-Speichern der GUI). Bitte daten/*.csv.bak prüfen.")
        return 2
    print("  ✓ daten/ unverändert (md5 vorher = nachher)")

    print(f"Fertig: {len(_ok)} Bild(er) erzeugt, {len(_uebersprungen)} übersprungen.")
    if _uebersprungen:
        print("Übersprungen: " + ", ".join(_uebersprungen))
    # Ehrlich, aber nicht schrill: Übersprungene Bilder sind hier kein Fehler –
    # build_hilfe.py zeigt für sie einen sichtbaren Platzhalter.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
