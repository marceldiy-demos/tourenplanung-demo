#!/usr/bin/env python3
"""Tests für die Kartenabdeckungs-/Off-Map-Logik (Fix „Route ins Leere").

Reine Funktionslogik – kein OSRM/DB nötig. Läuft im App-Container (dort sind die
Abhängigkeiten der importierten Module vorhanden):

    docker compose run --rm app python tests/test_coverage.py

Exitcode 0 = alle Tests grün, sonst 1.
"""
import os
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _REPO)

import config  # noqa: E402
from common import coverage  # noqa: E402
from common import osrm  # noqa: E402

# psycopg wird nur zur Laufzeit (DB-Zugriff) gebraucht, nicht für diese reinen
# Funktionstests. Fehlt das Paket beim lokalen Lauf ohne DB, einen leeren Stub
# einhängen, damit der Import von distance_matrix → common.db durchläuft. Im
# App-Container existiert psycopg – dann wird das echte Paket genutzt.
try:
    import psycopg  # noqa: F401
except ModuleNotFoundError:
    import types
    sys.modules["psycopg"] = types.ModuleType("psycopg")

sys.path.insert(0, os.path.join(_REPO, "solver-agent"))
import distance_matrix as dm  # noqa: E402

_fehler = []


def check(bedingung, name):
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


def test_default_schwelle():
    # 1 km fängt die echten Void-Fälle (Snap ≥ ~5 km an die Kartengrenze).
    check(config.OFFMAP_SNAP_MAX_M == 1000, "OFFMAP_SNAP_MAX_M-Default ist 1000 m")
    # Melde-Schwelle: On-Map-Adressen snappen auf wenige Zehnermeter (gemessen p99 = 47 m).
    check(config.SNAP_WARN_M == 100, "SNAP_WARN_M-Default ist 100 m")
    check(config.SNAP_WARN_M < config.OFFMAP_SNAP_MAX_M, "Warn-Schwelle liegt unter Ausschluss-Schwelle")


def test_snap_warnung_faengt_grenzfaelle():
    """Regression Randort: 292/328 m Snap – unter 1000 m, also NICHT ausgeschlossen,
    aber das Ortsnetz fehlt (1,16 km Luftlinie → 17,35 km Route). Muss gemeldet werden."""
    punkte = [
        ("depot", 52.52000, 13.40500),  # 4 m – unauffällig
        ("c:94", 52.478000, 13.420000),  # Randort 094, real gemessen: 292 m
        ("c:217", 52.483000, 13.435000),  # Randort 217, real gemessen: 328 m
        ("c:21", 52.52, 13.39),         # mitten im Kerngebiet, real gemessen: 3 m
        ("c:106", 52.45, 13.70),        # abgelegener Aussiedlerhof, real gemessen: 291 m
    ]
    snaps = [4.0, 292.0, 328.0, 3.0, 291.0]
    abd = dm.klassifiziere_abdeckung(punkte, snaps, schwelle=1000, warn_schwelle=100)

    check(abd["offmap_customer_ids"] == [], "kein Kunde ausgeschlossen (alle Snaps < 1000 m)")
    gemeldet = {k for k, _ in abd["snap_warn"]}
    check(gemeldet == {"c:94", "c:217", "c:106"}, "genau die drei Kunden > 100 m werden gemeldet")
    check(("c:94", 292) in abd["snap_warn"], "Randort 094 mit 292 m gemeldet")
    check("c:21" not in gemeldet, "unauffälliger Kunde (3 m) wird nicht gemeldet")
    check("depot" not in gemeldet, "Depot taucht nicht in der Kundenwarnung auf")


def test_snap_warnung_ohne_warn_schwelle_inaktiv():
    """Altes Verhalten bleibt erhalten, wenn keine Warn-Schwelle übergeben wird."""
    punkte = [("depot", 52.52, 13.405), ("c:1", 52.53, 13.40)]
    abd = dm.klassifiziere_abdeckung(punkte, [4.0, 500.0], schwelle=1000)
    check(abd["snap_warn"] == [], "ohne warn_schwelle keine Meldungen")
    check(abd["offmap_customer_ids"] == [], "und weiterhin kein Ausschluss")


def test_klassifiziere():
    # Reihenfolge wie sammle_punkte: Depot, Kunden, Sync.
    punkte = [
        ("depot", 52.52, 13.405),   # 0
        ("c:1", 52.53, 13.40),     # in Karte
        ("c:2", 52.35, 13.10),     # off-map (Randort)
        ("c:3", 52.49, 13.05),     # grenznah, aber innerhalb der Schwelle
        ("s:1", 52.55, 13.50),     # Sync in Karte
    ]
    snaps = [4.0, 20.0, 5845.0, 666.0, 30.0]
    abd = dm.klassifiziere_abdeckung(punkte, snaps, schwelle=1000)
    check(abd["depot_snap"] == 4.0, "Depot-Snap erkannt")
    check(abd["offmap_customer_ids"] == [2], "genau c:2 ist off-map (id 2)")
    check(abd["offmap_sync"] == [], "kein Sync off-map")
    check(len(abd["offmap_details"]) == 1, "genau ein Off-Map-Detaileintrag")


def test_klassifiziere_depot_und_sync_offmap():
    punkte = [("depot", 48.0, 9.0), ("c:1", 52.52, 13.405), ("s:1", 47.5, 8.5)]
    snaps = [90000.0, 10.0, 40000.0]
    abd = dm.klassifiziere_abdeckung(punkte, snaps, schwelle=1000)
    check(abd["depot_snap"] == 90000.0, "Depot-Off-Map-Snap durchgereicht")
    check(abd["offmap_customer_ids"] == [], "keine Off-Map-Kunden")
    check(abd["offmap_sync"] and abd["offmap_sync"][0][0] == "s:1", "Sync s:1 als off-map erkannt")


def test_klassifiziere_none_snap_ignoriert():
    punkte = [("depot", 52.52, 13.405), ("c:1", 52.53, 13.41)]
    snaps = [None, None]
    abd = dm.klassifiziere_abdeckung(punkte, snaps, schwelle=1000)
    check(abd["offmap_customer_ids"] == [], "None-Snap wird nicht als off-map gewertet")


def test_submatrix():
    m = [[0, 1, 2], [3, 0, 4], [5, 6, 0]]
    sub = dm._submatrix(m, [0, 2])
    check(sub == [[0, 2], [5, 0]], "_submatrix schneidet Zeilen/Spalten korrekt")


def test_groesster_sprung():
    # zwei nahe Punkte (~135 m auf 52,52° – 0,002° Länge) + ein Teleport-Sprung über 500 km.
    geom = [[52.52, 13.400], [52.52, 13.402], [48.14, 11.58]]
    sprung = osrm.groesster_sprung_m(geom)
    check(sprung > 100000, "Void-Teleport (>100 km) als größter Sprung erkannt")
    check(osrm.groesster_sprung_m([[52.52, 13.40]]) == 0.0, "Einzelpunkt-Geometrie: Sprung 0")


# --- Abdeckungs-Polygon (common/coverage.py) --------------------------------
# Synthetische Polygone (KEIN Netzwerk, keine Datei aus osrm/). Koordinaten im
# .poly-Format sind "lon lat"; das Quadrat deckt lon 0..10 und lat 0..10 ab.
_QUADRAT = "testregion\n1\n  0 0\n  10 0\n  10 10\n  0 10\n  0 0\nEND\nEND\n"
_MIT_LOCH = ("mitloch\n1\n 0 0\n 10 0\n 10 10\n 0 10\n 0 0\nEND\n"
             "!2\n 4 4\n 6 4\n 6 6\n 4 6\n 4 4\nEND\nEND\n")
_MULTI = ("multi\n1\n 0 0\n 4 0\n 4 4\n 0 4\n 0 0\nEND\n"
          "2\n 6 6\n 10 6\n 10 10\n 6 10\n 6 6\nEND\nEND\n")


def test_parse_poly():
    pol = coverage.parse_poly(_QUADRAT)
    check(pol is not None and pol["name"] == "testregion", "parse_poly: Name gelesen")
    check(len(pol["ringe"]) == 1 and pol["ringe"][0][1] is False, "parse_poly: ein Außenring")
    loch = coverage.parse_poly(_MIT_LOCH)
    check([flag for _, flag in loch["ringe"]] == [False, True],
          "parse_poly: '!'-Kopf als Loch erkannt")
    check(coverage.parse_poly("") is None, "parse_poly: leere Datei -> None")
    check(coverage.parse_poly("nur ein name\n") is None,
          "parse_poly: nur Name, kein Ring -> None")
    check(coverage.parse_poly("k\n1\n 0 0\n 1 1\nEND\nEND\n") is None,
          "parse_poly: Ring mit < 3 Punkten -> None")


def test_enthaelt():
    pol = coverage.parse_poly(_QUADRAT)
    check(coverage.enthaelt(pol, 5, 5) is True, "enthaelt: Punkt innerhalb")
    check(coverage.enthaelt(pol, 5, 20) is False, "enthaelt: Punkt außerhalb (lon)")
    check(coverage.enthaelt(pol, 20, 5) is False, "enthaelt: Punkt außerhalb (lat)")
    check(coverage.enthaelt(None, 5, 5) is True, "enthaelt: polygon=None -> alles abgedeckt")
    loch = coverage.parse_poly(_MIT_LOCH)
    check(coverage.enthaelt(loch, 2, 2) is True, "enthaelt: außerhalb des Lochs -> drin")
    check(coverage.enthaelt(loch, 5, 5) is False, "enthaelt: im Loch -> draußen")


def test_bbox_und_geojson():
    check(coverage.bbox(coverage.parse_poly(_QUADRAT)) == (0.0, 0.0, 10.0, 10.0),
          "bbox: (sued, west, nord, ost)")
    check(coverage.bbox(None) is None, "bbox: None -> None")
    geo = coverage.als_geojson(coverage.parse_poly(_QUADRAT))
    check(geo["type"] == "Feature", "als_geojson: Feature")
    check(geo["geometry"]["type"] == "Polygon", "als_geojson: ein Ring -> Polygon")
    ring = geo["geometry"]["coordinates"][0]
    check(ring[0] == ring[-1], "als_geojson: Ring geschlossen")
    multi = coverage.als_geojson(coverage.parse_poly(_MULTI))
    check(multi["geometry"]["type"] == "MultiPolygon",
          "als_geojson: zwei Außenringe -> MultiPolygon")
    check(len(multi["geometry"]["coordinates"]) == 2, "als_geojson: 2 Polygone im MultiPolygon")
    check(coverage.als_geojson(None) is None, "als_geojson: None -> None")


def test_bbox_als_poly_roundtrip():
    txt = coverage.bbox_als_poly("bb", west=13.0, sued=52.3, ost=13.8, nord=52.7)
    pol = coverage.parse_poly(txt)
    check(pol is not None and pol["name"] == "bb", "bbox_als_poly: Round-Trip liest Namen")
    check(len(pol["ringe"]) == 1, "bbox_als_poly: genau ein Ring")
    check(coverage.enthaelt(pol, 52.5, 13.4) is True, "bbox_als_poly: Mittelpunkt liegt drin")
    check(coverage.enthaelt(pol, 52.0, 13.4) is False, "bbox_als_poly: südlich davon draußen")
    check(coverage.bbox(pol) == (52.3, 13.0, 52.7, 13.8), "bbox_als_poly: BBox stimmt")


def test_klassifiziere_polygon():
    pol = coverage.parse_poly(_QUADRAT)   # lon/lat 0..10
    punkte = [
        ("depot", 5, 5),    # innerhalb
        ("c:1", 5, 5),      # innerhalb
        ("c:2", 5, 20),     # außerhalb -> off-map
        ("s:5", 20, 5),     # außerhalb -> Sync gemeldet
    ]
    poly = dm.klassifiziere_polygon(punkte, pol)
    check(poly["depot_ausserhalb"] is False, "Depot innerhalb -> nicht gemeldet")
    check(poly["offmap_customer_ids"] == [2], "Kunde draußen wird off-map (id 2)")
    check([d[0] for d in poly["offmap_details"]] == ["c:2"], "Off-Map-Detail nur c:2")
    check(poly["offmap_sync"] == ["s:5"], "Sync draußen wird gemeldet")

    d2 = dm.klassifiziere_polygon([("depot", 50, 50), ("c:1", 5, 5)], pol)
    check(d2["depot_ausserhalb"] is True, "Depot draußen wird gemeldet")
    check(d2["offmap_customer_ids"] == [], "Depot-Fall: kein Off-Map-Kunde")

    leer = dm.klassifiziere_polygon(punkte, None)
    check(leer["depot_ausserhalb"] is False and leer["offmap_customer_ids"] == []
          and leer["offmap_details"] == [] and leer["offmap_sync"] == [],
          "polygon=None -> leeres Ergebnis (alles abgedeckt)")


def main():
    for fn in [test_default_schwelle, test_klassifiziere,
               test_snap_warnung_faengt_grenzfaelle,
               test_snap_warnung_ohne_warn_schwelle_inaktiv,
               test_klassifiziere_depot_und_sync_offmap,
               test_klassifiziere_none_snap_ignoriert,
               test_submatrix, test_groesster_sprung,
               test_parse_poly, test_enthaelt, test_bbox_und_geojson,
               test_bbox_als_poly_roundtrip, test_klassifiziere_polygon]:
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
