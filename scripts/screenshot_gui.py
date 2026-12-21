#!/usr/bin/env python3
"""Rendert die PySide6-GUI offscreen und speichert echte Screenshots je Reiter.
Nutzung: QT_QPA_PLATFORM=offscreen python3 scripts/screenshot_gui.py <zielordner>
Erzeugt reproduzierbare PNGs (kein echter Bildschirm nötig) für Doku und Präsentation."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "gui"))
sys.path.insert(0, str(REPO))

from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402

import app_gui  # noqa: E402


def grab(widget, pfad, breite=1600, hoehe=1000):
    widget.resize(breite, hoehe)
    QApplication.processEvents()
    QApplication.processEvents()
    pix = widget.grab()
    pix.save(str(pfad))
    print(f"  {pfad.name}: {pix.width()}x{pix.height()}")


def grab_inhalt(scrollarea, pfad, breite=1600, maxh=2200):
    """Grabt den vollständigen (scrollbaren) Inhalt eines QScrollArea-Reiters."""
    inner = scrollarea.widget()
    inner.resize(breite - 24, inner.sizeHint().height())
    QApplication.processEvents()
    QApplication.processEvents()
    h = min(maxh, max(900, inner.sizeHint().height()))
    inner.resize(breite - 24, h)
    QApplication.processEvents()
    pix = inner.grab()
    pix.save(str(pfad))
    print(f"  {pfad.name} (Vollinhalt): {pix.width()}x{pix.height()}")


def main():
    ziel = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "video" / "assets" / "screens"
    ziel.mkdir(parents=True, exist_ok=True)

    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("OpenTour")
    win = app_gui.Hauptfenster()
    win.resize(1600, 1000)
    win.show()
    QApplication.processEvents()
    QApplication.processEvents()

    # Details-Log ausgeblendet lassen (mehr Platz für Inhalt).
    tabs = {"start": 0, "kunden": 1, "fahrzeuge": 2, "sync": 3, "berechnen": 4, "routen": 5}
    for name, idx in tabs.items():
        win.tabs.setCurrentIndex(idx)
        QApplication.processEvents()
        QApplication.processEvents()
        grab(win, ziel / f"gui_{name}.png")

    # Vollständige Startseite (Cockpit) separat, hohe Version.
    win.tabs.setCurrentIndex(0)
    QApplication.processEvents()
    grab_inhalt(win.tabs.widget(0), ziel / "gui_start_full.png")

    print("Fertig:", ziel)


if __name__ == "__main__":
    raise SystemExit(main())
