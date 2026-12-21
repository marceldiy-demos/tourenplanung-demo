#!/usr/bin/env python3
"""Tests für die Karten-Geometrie (Fix „Schleifen / am Ziel vorbeigefahren").

Kern: OSRM verbietet im Auto-Profil per Default das Wenden an einem Wegpunkt
(continue_straight). Die gezeichnete Route fuhr dadurch am Stopp vorbei und drehte
über den nächsten Block – sichtbar als Schleife, und systematisch länger als die
Matrix, auf der der Solver rechnet. route_geometry muss continue_straight=false
senden, damit Karte und Berechnung denselben kürzesten Weg zeigen.

Der Requests-Aufruf wird gemockt – kein OSRM/DB nötig:

    docker compose run --rm app python tests/test_geometrie.py
    python3 tests/test_geometrie.py

Exitcode 0 = alle Tests grün, sonst 1.
"""
import os
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _REPO)

from common import osrm  # noqa: E402

_fehler = []


def check(bedingung, name):
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


class _FakeResponse:
    """Minimale requests.Response-Attrappe."""

    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


def _mock_get(payload, gesehen):
    """Ersetzt requests.get und protokolliert die übergebenen Query-Parameter."""

    def fake_get(url, params=None, timeout=None):
        gesehen["url"] = url
        gesehen["params"] = params or {}
        return _FakeResponse(payload)

    return fake_get


_OK_PAYLOAD = {
    "code": "Ok",
    "routes": [{"geometry": {"coordinates": [[13.405, 52.52], [13.41, 52.53]]}}],
}


def test_continue_straight_false_wird_gesendet():
    """Die eigentliche Regression: ohne diesen Parameter entstehen die Schleifen."""
    gesehen = {}
    orig = osrm.requests.get
    osrm.requests.get = _mock_get(_OK_PAYLOAD, gesehen)
    try:
        geom, ok = osrm.route_geometry([(52.52, 13.405), (52.53, 13.41)])
    finally:
        osrm.requests.get = orig

    check(ok is True, "route_geometry meldet Erfolg")
    check(gesehen["params"].get("continue_straight") == "false",
          "continue_straight=false wird an OSRM gesendet (kein U-Turn-Verbot am Stopp)")
    check(gesehen["params"].get("overview") == "full", "overview=full bleibt gesetzt")
    check(gesehen["params"].get("geometries") == "geojson", "geometries=geojson bleibt gesetzt")


def test_geometrie_wird_als_lat_lon_zurueckgegeben():
    """OSRM liefert [lon,lat]; die Karte braucht [lat,lon] – Reihenfolge muss drehen."""
    gesehen = {}
    orig = osrm.requests.get
    osrm.requests.get = _mock_get(_OK_PAYLOAD, gesehen)
    try:
        geom, ok = osrm.route_geometry([(52.52, 13.405), (52.53, 13.41)])
    finally:
        osrm.requests.get = orig

    check(geom == [[52.52, 13.405], [52.53, 13.41]], "Koordinaten von [lon,lat] auf [lat,lon] gedreht")


def test_fehler_liefert_fallback_signal():
    """Bei OSRM-Fehler muss ok=False kommen, damit der Aufrufer Luftlinie zeichnet."""
    gesehen = {}
    orig = osrm.requests.get
    osrm.requests.get = _mock_get({"code": "NoRoute", "routes": []}, gesehen)
    try:
        geom, ok = osrm.route_geometry([(52.52, 13.405), (52.53, 13.41)])
    finally:
        osrm.requests.get = orig

    check(geom is None and ok is False, "OSRM-Fehler → (None, False) für Luftlinien-Fallback")


def main():
    for fn in [test_continue_straight_false_wird_gesendet,
               test_geometrie_wird_als_lat_lon_zurueckgegeben,
               test_fehler_liefert_fallback_signal]:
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
