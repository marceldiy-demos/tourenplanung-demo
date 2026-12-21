#!/usr/bin/env python3
"""Rendert die Leaflet-Karte in einem echten Browser und prüft, dass sie NICHT stumm stirbt.

Warum es diesen Test gibt (Regression 09.07.2026):
Mit dem neuen Abdeckungs-Layer blieb die Karte komplett leer. Ursache: ``L.map()`` bekam
keine Anfangsansicht, deshalb stellte Leaflet alle ``addLayer()`` in eine Warteschlange.
Der Abdeckungs-Layer ist eine LayerGroup (GeoJSON) und stand dort VOR dem SVG-Renderer,
den erst die erste Polyline anlegt. Beim Abarbeiten fügte die Gruppe ihr Polygon ein,
während ``renderer._bounds`` noch ``undefined`` war → TypeError in ``Polyline._clipPoints``,
mitten in ``fitBounds``. Danach wurde nichts mehr gezeichnet.

Ein solcher Fehler ist für Python-Tests unsichtbar: die HTML-Datei ist syntaktisch perfekt,
nur das JavaScript stirbt beim Laden. Deshalb rendert dieser Test wirklich.

Ohne Chromium wird der Test übersprungen (Exitcode 0, klarer Hinweis).

    python3 tests/test_karte_render.py
"""
import html as html_mod
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _REPO)
sys.path.insert(0, os.path.join(_REPO, "output-agent"))

import map_export  # noqa: E402

_fehler = []


def check(bedingung, name):
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


def _finde_chromium():
    for name in ("chromium-browser", "chromium", "google-chrome", "chrome"):
        pfad = shutil.which(name)
        if pfad:
            return pfad
    return None


# Ein winziges Testpolygon rund um der Region – erzwingt den Abdeckungs-Layer,
# unabhängig davon, ob osrm/<extrakt>.poly lokal vorliegt.
_TEST_POLYGON = {
    "type": "Feature",
    "properties": {"name": "test-abdeckung"},
    "geometry": {"type": "Polygon", "coordinates": [[
        [13.2, 52.3], [13.6, 52.3], [13.6, 52.7], [13.2, 52.7], [13.2, 52.3]]]},
}

_DIAG = """<script>
window.__fehler = [];
window.addEventListener('error', function (e) { window.__fehler.push(e.message); });
window.addEventListener('load', function () {
  setTimeout(function () {
    var d = document.createElement('div');
    d.id = '__diag';
    d.textContent = JSON.stringify({
      fehler: window.__fehler,
      marker: document.querySelectorAll('.leaflet-marker-icon').length,
      kunde: document.querySelectorAll('.mk-kunde').length,
      depot: document.querySelectorAll('.mk-depot').length,
      pfade: document.querySelectorAll('#karte path').length,
      legende: document.querySelectorAll('div.legende').length
    });
    document.body.appendChild(d);
  }, 2000);
});
</script>"""


def _rendere_und_messe(rohdaten, mit_abdeckung):
    """Baut die Karte, lädt sie in Chromium und liest die Diagnose aus dem DOM."""
    original = map_export._abdeckung_geojson
    map_export._abdeckung_geojson = (lambda: _TEST_POLYGON) if mit_abdeckung else (lambda: None)
    try:
        seite = map_export.karte_rendern(rohdaten, None, "Test")
    finally:
        map_export._abdeckung_geojson = original

    seite = seite.replace("</head>", _DIAG + "</head>", 1)
    chromium = _finde_chromium()
    with tempfile.TemporaryDirectory() as tmp:
        pfad = os.path.join(tmp, "karte.html")
        with open(pfad, "w", encoding="utf-8") as fh:
            fh.write(seite)
        proc = subprocess.run(
            [chromium, "--headless", "--disable-gpu", "--no-sandbox",
             "--virtual-time-budget=12000", "--dump-dom", f"file://{pfad}"],
            capture_output=True, text=True, timeout=120)
    treffer = re.search(r'id="__diag"[^>]*>(.*?)</div>', proc.stdout, re.S)
    if not treffer:
        return None
    return json.loads(html_mod.unescape(treffer.group(1)))


def _mini_daten():
    """Zwei Touren mit Geometrie – genug, damit Polylines, Marker und Renderer entstehen."""
    return {
        "depot": {"key": "depot", "name": "Depot", "lat": 52.52, "lon": 13.405},
        "meta": {"tour_start_sek": 28800, "haltezeit_sek": 180},
        "touren": [
            {"tour_id": 1, "vehicle_name": "Klein-1", "farbe": "#e6194B",
             "fahrzeit_sek": 600, "distanz_m": 5000,
             "geometrie": [[52.52, 13.405], [52.53, 13.42], [52.54, 13.43]],
             "stopps": [
                 {"seq": 0, "stop_typ": "depot", "name": "Depot", "adresse": "",
                  "lat": 52.52, "lon": 13.405, "ankunft_sek": 28800},
                 {"seq": 1, "stop_typ": "kunde", "name": "Kunde A", "adresse": "Weg 1",
                  "lat": 52.53, "lon": 13.42, "ankunft_sek": 29400},
                 {"seq": 2, "stop_typ": "depot", "name": "Depot", "adresse": "",
                  "lat": 52.52, "lon": 13.405, "ankunft_sek": 30000}]},
            {"tour_id": 2, "vehicle_name": "Klein-2", "farbe": "#3cb44b",
             "fahrzeit_sek": 700, "distanz_m": 6000,
             "geometrie": [[52.52, 13.405], [52.51, 13.40], [52.50, 13.39]],
             "stopps": [
                 {"seq": 0, "stop_typ": "depot", "name": "Depot", "adresse": "",
                  "lat": 52.52, "lon": 13.405, "ankunft_sek": 28800},
                 {"seq": 1, "stop_typ": "kunde", "name": "Kunde B", "adresse": "Weg 2",
                  "lat": 52.51, "lon": 13.40, "ankunft_sek": 29500},
                 {"seq": 2, "stop_typ": "sync_abgabe", "name": "P+R", "adresse": "",
                  "lat": 52.50, "lon": 13.39, "ankunft_sek": 29900},
                 {"seq": 3, "stop_typ": "depot", "name": "Depot", "adresse": "",
                  "lat": 52.52, "lon": 13.405, "ankunft_sek": 30500}]},
        ],
    }


def test_karte_mit_abdeckung_rendert():
    """Der eigentliche Regressionsfall: Abdeckungs-Layer vorhanden."""
    d = _rendere_und_messe(_mini_daten(), mit_abdeckung=True)
    check(d is not None, "Diagnose-DOM erreichbar (Seite wurde geladen)")
    if not d:
        return
    check(d["fehler"] == [], f"kein JavaScript-Fehler (gemeldet: {d['fehler']})")
    check(d["kunde"] == 2, f"beide Kunden-Marker gezeichnet (waren: {d['kunde']})")
    check(d["depot"] == 4, f"alle Depot-Marker gezeichnet (waren: {d['depot']})")
    # 2 Routen-Polylines + 1 Abdeckungs-Polygon
    check(d["pfade"] >= 3, f"Routen UND Abdeckung gezeichnet (Pfade: {d['pfade']})")
    check(d["legende"] == 1, "Legende gezeichnet (Skript lief bis zum Ende durch)")


def test_karte_ohne_abdeckung_rendert():
    """Fehlt die .poly, muss die Karte unverändert funktionieren."""
    d = _rendere_und_messe(_mini_daten(), mit_abdeckung=False)
    if not d:
        check(False, "Diagnose-DOM erreichbar")
        return
    check(d["fehler"] == [], f"kein JavaScript-Fehler ohne Abdeckung (gemeldet: {d['fehler']})")
    check(d["kunde"] == 2, "Kunden-Marker auch ohne Abdeckung")
    check(d["legende"] == 1, "Legende auch ohne Abdeckung")


def main():
    if not _finde_chromium():
        print("ÜBERSPRUNGEN: kein Chromium/Chrome gefunden – Karten-Render-Test "
              "braucht einen Browser (dnf install chromium).")
        return 0
    for fn in [test_karte_mit_abdeckung_rendert, test_karte_ohne_abdeckung_rendert]:
        print(fn.__name__)
        fn()
    print()
    if _fehler:
        print(f"FEHLGESCHLAGEN: {len(_fehler)} Prüfung(en): {', '.join(_fehler)}")
        return 1
    print("ALLE TESTS GRÜN ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
