#!/usr/bin/env python3
"""Die Runden-Häkchen der Karte müssen SICHTBAR und BEDIENBAR sein.

Warum es diesen Test gibt (Meldung vom 14.07.2026): Die Einstellungen der Karte waren
gar nicht mehr zu sehen.

Der Runden-Umschalter (Runde ein-/ausblenden) ist das EINZIGE Bedienelement der Karte.
Er lag unter der Touren-Legende begraben:

* Die Legende (``bottomright``) wuchs von unten nach oben – bei 30 Touren 500 px hoch.
* Der Umschalter (``topright``) wuchs von oben nach unten – fest ~118 px.
* ``max-height: 60vh`` war ein ANTEIL, kein Deckel: Die Legende belegte bei JEDER
  Kartengröße 60 % der Höhe. In der eingebetteten Ansicht (220 px) also fast alles.
* Und weil ihr Hintergrund halbdurchsichtig war (Alpha 0,92), schimmerten die Häkchen
  blass durch die Tourzeilen – das gespenstische Doppelbild aus der Meldung.

Gemessen im Ist-Zustand: Überlappung bei 220/300/450/600 px Fensterhöhe, die Legende
deckte bis zu 41 % der Kartenfläche.

Dieser Test schaut NICHT ins Markup – er lädt die Karte in einen echten Browser und
misst mit ``getBoundingClientRect``, wo die Kästen wirklich liegen. Genau das war der
Punkt: Im HTML sah nie etwas falsch aus.

Ohne Chromium wird übersprungen (Exitcode 0, klarer Hinweis) – nicht still grün.

    python3 tests/test_karte_legende.py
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

# Die Karte im Arbeitsplatz ist so hoch (gui/app_gui.py: karte_view.setMinimumHeight(220)).
# Das ist der Fall, in dem der Fehler gemeldet wurde.
_EINGEBETTET_HOEHE = 220
_EINGEBETTET_BREITE = 500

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


def _chromium_lauf(chromium, seite, breite, hoehe):
    """Lädt eine HTML-Seite headless und liefert den ausgeworfenen DOM."""
    with tempfile.TemporaryDirectory() as tmp:
        pfad = os.path.join(tmp, "karte.html")
        with open(pfad, "w", encoding="utf-8") as fh:
            fh.write(seite)
        proc = subprocess.run(
            [chromium, "--headless", "--disable-gpu", "--no-sandbox",
             f"--window-size={breite},{hoehe}",
             "--virtual-time-budget=12000", "--dump-dom", f"file://{pfad}"],
            capture_output=True, text=True, timeout=180)
    return proc.stdout


def _lies_diag(dom):
    treffer = re.search(r'id="__m"[^>]*>(.*?)</div>', dom, re.S)
    if not treffer:
        return None
    return json.loads(html_mod.unescape(treffer.group(1)))


_KALIBRIER_SEITE = """<!DOCTYPE html><html><head><script>
window.addEventListener('load', function () {
  var d = document.createElement('div'); d.id = '__m';
  d.textContent = JSON.stringify({vw: window.innerWidth, vh: window.innerHeight});
  document.body.appendChild(d);
});
</script></head><body></body></html>"""


def _kalibriere(chromium):
    """--window-size ist NICHT innerWidth/innerHeight.

    Chromium schlägt einen festen Rand auf (hier gemessen: +87 px Höhe, −20 px Breite).
    Wer das annimmt statt zu messen, testet eine andere Fenstergröße als die, die er
    prüfen wollte – und bekommt ein grünes Ergebnis für den falschen Fall.
    """
    d = _lies_diag(_chromium_lauf(chromium, _KALIBRIER_SEITE, 800, 600))
    if not d:
        return None
    return (800 - d["vw"], 600 - d["vh"])


_DIAG = """<script>
window.__fehler = [];
window.addEventListener('error', function (e) { window.__fehler.push(e.message); });
window.addEventListener('load', function () {
  setTimeout(function () {
    function rect(el) {
      if (!el) return null;
      var b = el.getBoundingClientRect(), c = getComputedStyle(el);
      return {x: b.left, y: b.top, w: b.width, h: b.height, r: b.right, b: b.bottom,
              display: c.display, visibility: c.visibility, bg: c.backgroundColor};
    }
    var leg = document.querySelector('div.legende');
    var d = document.createElement('div');
    d.id = '__m';
    d.textContent = JSON.stringify({
      fehler: window.__fehler,
      legende: rect(leg),
      umschalter: rect(document.querySelector('.leaflet-control-layers')),
      zoom: rect(document.querySelector('.leaflet-control-zoom')),
      karte: rect(document.getElementById('karte')),
      haekchen: document.querySelectorAll('.leaflet-control-layers input').length,
      scrollHoehe: leg ? leg.scrollHeight : null,
      sichtHoehe: leg ? leg.clientHeight : null,
      vw: window.innerWidth, vh: window.innerHeight
    });
    document.body.appendChild(d);
  }, 2500);
});
</script>"""


def _viele_touren(anzahl=30):
    """30 Touren über 4 Runden – so sieht der echte Plan aus (output/tours.json).

    Bei 2 Touren wäre die Legende kurz und ALLES sähe gesund aus. Der Fehler entsteht
    erst durch die Länge. Wer im Kleinen prüft, prüft hier nichts.
    """
    farben = ["#e6194B", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#42d4f4"]
    touren = []
    for i in range(anzahl):
        runde = (i % 4) + 1
        lat = 52.40 + 0.01 * i
        lon = 13.25 + 0.008 * i
        touren.append({
            "tour_id": i + 1,
            "runde": runde,
            "fahrer": f"Fahrer {i % 11 + 1}",
            "vehicle_name": f"Wagen {i % 15 + 1}",
            "farbe": farben[i % len(farben)],
            "fahrzeit_sek": 600, "distanz_m": 5000,
            "geometrie": [[52.52, 13.405], [lat, lon]],
            "stopps": [
                {"seq": 0, "stop_typ": "depot", "name": "Depot", "adresse": "",
                 "lat": 52.52, "lon": 13.405, "ankunft_sek": 23400, "runde": runde},
                {"seq": 1, "stop_typ": "kunde", "name": f"Kunde {i + 1}",
                 "adresse": "Weg 1", "lat": lat, "lon": lon,
                 "ankunft_sek": 25200, "runde": runde},
                {"seq": 2, "stop_typ": "depot", "name": "Depot", "adresse": "",
                 "lat": 52.52, "lon": 13.405, "ankunft_sek": 27000, "runde": runde},
            ],
        })
    return {
        "depot": {"key": "depot", "name": "Depot", "lat": 52.52, "lon": 13.405},
        "meta": {"tour_start_sek": 23400, "haltezeit_sek": 180},
        "touren": touren,
    }


def _messe(chromium, offset, breite, hoehe):
    """Rendert die Karte und misst sie bei GENAU dieser Viewport-Größe."""
    original = map_export._abdeckung_geojson
    map_export._abdeckung_geojson = lambda: None
    try:
        seite = map_export.karte_rendern(_viele_touren(), None, "OpenTour – Karte")
    finally:
        map_export._abdeckung_geojson = original
    seite = seite.replace("</head>", _DIAG + "</head>", 1)
    dom = _chromium_lauf(chromium, seite,
                         breite + offset[0], hoehe + offset[1])
    return _lies_diag(dom)


def _ueberlappen(a, b):
    """Zwei Rechtecke überlappen sich, wenn sie sich in BEIDEN Achsen schneiden."""
    return not (a["r"] <= b["x"] or b["r"] <= a["x"]
                or a["b"] <= b["y"] or b["b"] <= a["y"])


def _sichtbar(box, d):
    """Sichtbar heißt: gezeichnet UND vollständig im Fenster – nicht abgeschnitten."""
    return (box is not None
            and box["display"] != "none" and box["visibility"] != "hidden"
            and box["w"] > 0 and box["h"] > 0
            and box["y"] >= 0 and box["b"] <= d["vh"] + 0.5
            and box["x"] >= 0 and box["r"] <= d["vw"] + 0.5)


def test_eingebettet_220px():
    """Der gemeldete Fall: die Karte im Arbeitsplatz, 220 px hoch."""
    d = _messe(_chromium, _OFFSET, _EINGEBETTET_BREITE, _EINGEBETTET_HOEHE)
    check(d is not None, "Diagnose-DOM erreichbar (Seite geladen)")
    if not d:
        return
    check(d["vh"] == _EINGEBETTET_HOEHE,
          f"Viewport wirklich {_EINGEBETTET_HOEHE} px hoch (war: {d['vh']})")
    check(d["fehler"] == [], f"kein JavaScript-Fehler (gemeldet: {d['fehler']})")

    leg, ums, zoom, karte = d["legende"], d["umschalter"], d["zoom"], d["karte"]
    check(leg is not None and ums is not None, "Legende UND Runden-Umschalter vorhanden")
    if not (leg and ums):
        return

    # (a) Die beiden Bedienelemente dürfen sich nicht überlappen.
    ov = _ueberlappen(leg, ums)
    check(not ov,
          f"Legende und Runden-Umschalter überlappen sich NICHT "
          f"(Legende {leg['w']:.0f}×{leg['h']:.0f}@{leg['x']:.0f},{leg['y']:.0f} · "
          f"Umschalter {ums['w']:.0f}×{ums['h']:.0f}@{ums['x']:.0f},{ums['y']:.0f})")

    # Die Zoom-Knöpfe zählen mit: sie unter der Legende zu begraben wäre derselbe Fehler.
    check(not _ueberlappen(leg, zoom),
          "Legende verdeckt auch die Zoom-Knöpfe nicht")

    # (b) Die Legende darf die Karte nicht auffressen.
    kartenflaeche = karte["w"] * karte["h"]
    anteil = (leg["w"] * leg["h"]) / kartenflaeche * 100
    check(anteil < 25,
          f"Legende deckt weniger als 25 % der Kartenfläche (gemessen: {anteil:.0f} %)")

    # (c) Beide Bedienelemente sind sichtbar – ganz, nicht halb abgeschnitten.
    check(_sichtbar(ums, d), "Runden-Umschalter vollständig im Fenster sichtbar")
    check(_sichtbar(leg, d), "Legende vollständig im Fenster sichtbar")
    check(d["haekchen"] >= 4,
          f"alle Runden-Häkchen da (gefunden: {d['haekchen']})")

    # Der Deckel darf nichts unterschlagen: was nicht hineinpasst, muss scrollbar sein.
    check(d["scrollHoehe"] > d["sichtHoehe"],
          f"Legende scrollt innen, nichts geht verloren "
          f"(Inhalt {d['scrollHoehe']} px in {d['sichtHoehe']} px Kasten)")

    # Kein Doppelbild: ein Kasten ÜBER der Karte muss deckend sein.
    check("rgba" not in (leg["bg"] or ""),
          f"Legenden-Hintergrund ist deckend, die Häkchen scheinen nicht durch "
          f"(gemessen: {leg['bg']})")


def test_grosses_fenster_bleibt_heil():
    """Der Browser-Fall (Vollbild) darf durch den Deckel nicht kaputtgehen."""
    d = _messe(_chromium, _OFFSET, 980, 900)
    if not d:
        check(False, "Diagnose-DOM erreichbar (großes Fenster)")
        return
    check(d["fehler"] == [], f"kein JavaScript-Fehler im großen Fenster ({d['fehler']})")
    leg, ums = d["legende"], d["umschalter"]
    check(not _ueberlappen(leg, ums),
          "Legende und Umschalter überlappen sich auch bei 900 px nicht")
    check(_sichtbar(leg, d) and _sichtbar(ums, d),
          "beide Bedienelemente auch bei 900 px vollständig sichtbar")
    # Die Kopfzeile gehört im großen Fenster weiterhin dazu (Titel + Druck-Knopf).
    check(d["karte"]["y"] > 0,
          f"Kopfzeile im großen Fenster erhalten (Karte beginnt bei y={d['karte']['y']:.0f})")


def main():
    global _chromium, _OFFSET
    _chromium = _finde_chromium()
    if not _chromium:
        print("ÜBERSPRUNGEN: kein Chromium/Chrome gefunden – dieser Test misst im "
              "echten Browser (dnf install chromium).")
        return 0
    _OFFSET = _kalibriere(_chromium)
    if _OFFSET is None:
        print("ÜBERSPRUNGEN: Chromium liefert keinen DOM (Kalibrierung fehlgeschlagen).")
        return 0
    print(f"Chromium-Fensterrand kalibriert: +{_OFFSET[0]} px breit, +{_OFFSET[1]} px hoch")
    for fn in (test_eingebettet_220px, test_grosses_fenster_bleibt_heil):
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
