# common/coverage.py – Abdeckung des heruntergeladenen OSRM-Kartenmaterials.
#
# Warum das nötig ist (gemessen 09.07.2026):
# Der OSRM-Extrakt (z. B. "die Zielregion") ist auf eine Verwaltungsgrenze zugeschnitten.
# Direkt jenseits der Grenze lässt der Zuschnitt aber ABGESCHNITTENE STRASSENSTUMMEL
# zurück (Wege, die die Grenze kreuzen). Ein Kunde dort snappt deshalb nur 150–340 m weit
# und wirkt unauffällig – obwohl das Ortsnetz komplett fehlt. Beispiel Randort A:
# 1,16 km Luftlinie zwischen zwei Nachbarn, aber 17,35 km Route (Faktor 14,9).
#
# Deshalb ist die Snap-Distanz KEIN taugliches Abdeckungs-Kriterium. Das ehrliche Kriterium
# ist das Grenzpolygon des Extrakts selbst (Geofabrik liefert es als `<region>.poly`).
# Validierung gegen die reale Kundenliste: 6/6 kaputte grenznahe Kunden erkannt, 0 Fehlalarme
# unter den abgedeckten Kunden (die Snap-Heuristik schaffte das nicht: der Aussiedlerhof
# in einem Randort snappt 291 m, ist aber vollständig abgedeckt).
#
# Format `.poly` (Osmosis-Polygon): Zeile 1 = Name, dann je Ring ein Kopf (mit "!" = Loch),
# Koordinatenzeilen "lon lat", "END" je Ring, "END" am Dateiende.
from __future__ import annotations

import os

_HIER = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(_HIER)


def poly_pfad(osrm_data: str) -> str:
    """Pfad des Abdeckungs-Polygons zum geladenen Extrakt (osrm/<name>.poly)."""
    return os.path.join(_REPO, "osrm", f"{osrm_data}.poly")


def parse_poly(text: str) -> dict | None:
    """Osmosis-.poly → {"name": str, "ringe": [(punkte, ist_loch), …]} (punkte = [(lon,lat)]).

    Rückgabe None, wenn kein einziger Ring gefunden wurde (leere/kaputte Datei)."""
    zeilen = text.splitlines()
    if not zeilen:
        return None
    name = zeilen[0].strip()
    ringe: list[tuple[list[tuple[float, float]], bool]] = []
    i = 1
    while i < len(zeilen):
        kopf = zeilen[i].strip()
        i += 1
        if not kopf or kopf == "END":
            continue
        loch = kopf.startswith("!")
        punkte: list[tuple[float, float]] = []
        while i < len(zeilen) and zeilen[i].strip() != "END":
            teile = zeilen[i].split()
            if len(teile) >= 2:
                try:
                    punkte.append((float(teile[0]), float(teile[1])))   # lon, lat
                except ValueError:
                    pass
            i += 1
        i += 1   # das "END" des Rings überspringen
        if len(punkte) >= 3:
            ringe.append((punkte, loch))
    if not ringe:
        return None
    return {"name": name, "ringe": ringe}


def lade(osrm_data: str) -> dict | None:
    """Lädt das Polygon zum Extrakt. None, wenn keine .poly-Datei vorliegt."""
    pfad = poly_pfad(osrm_data)
    if not os.path.exists(pfad):
        return None
    with open(pfad, encoding="utf-8") as fh:
        return parse_poly(fh.read())


def _im_ring(lon: float, lat: float, ring) -> bool:
    """Ray-Casting (ungerade Zahl Kreuzungen = innerhalb)."""
    drin = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if ((yi > lat) != (yj > lat)) and \
                (lon < (xj - xi) * (lat - yi) / (yj - yi) + xi):
            drin = not drin
        j = i
    return drin


def enthaelt(polygon: dict | None, lat: float, lon: float) -> bool:
    """Liegt (lat, lon) in der Abdeckung? Ohne Polygon gilt alles als abgedeckt
    (dann greifen nur die Snap-Schwellen – Verhalten wie vor der Polygon-Prüfung)."""
    if not polygon:
        return True
    drin = False
    for ring, loch in polygon["ringe"]:
        if _im_ring(lon, lat, ring):
            if loch:
                return False        # Loch sticht: definitiv außerhalb
            drin = True
    return drin


def bbox(polygon: dict | None):
    """(sued, west, nord, ost) über alle Ringe – für Kartenausschnitt/Anzeige."""
    if not polygon:
        return None
    lons = [p[0] for ring, _ in polygon["ringe"] for p in ring]
    lats = [p[1] for ring, _ in polygon["ringe"] for p in ring]
    return (min(lats), min(lons), max(lats), max(lons))


def als_geojson(polygon: dict | None) -> dict | None:
    """GeoJSON-Polygon (Außenringe zuerst, dann Löcher) für die Leaflet-Karte."""
    if not polygon:
        return None
    aussen = [ring for ring, loch in polygon["ringe"] if not loch]
    loecher = [ring for ring, loch in polygon["ringe"] if loch]
    if not aussen:
        return None

    def schliessen(ring):
        return list(ring) + [ring[0]] if ring[0] != ring[-1] else list(ring)

    # Mehrere Außenringe → MultiPolygon; Löcher hängen wir an den ersten Außenring.
    if len(aussen) == 1:
        koord = [schliessen(aussen[0])] + [schliessen(l) for l in loecher]
        geom = {"type": "Polygon", "coordinates": [[[x, y] for x, y in ring] for ring in koord]}
    else:
        polys = [[[[x, y] for x, y in schliessen(a)]] for a in aussen]
        if loecher:
            polys[0].extend([[[x, y] for x, y in schliessen(l)] for l in loecher])
        geom = {"type": "MultiPolygon", "coordinates": polys}
    return {"type": "Feature", "properties": {"name": polygon["name"]}, "geometry": geom}


def bbox_als_poly(name: str, west: float, sued: float, ost: float, nord: float) -> str:
    """Schreibt eine Bounding-Box im .poly-Format (für selbst gebaute Extrakte)."""
    return (f"{name}\n1\n"
            f"   {west:.6E}   {sued:.6E}\n"
            f"   {ost:.6E}   {sued:.6E}\n"
            f"   {ost:.6E}   {nord:.6E}\n"
            f"   {west:.6E}   {nord:.6E}\n"
            f"   {west:.6E}   {sued:.6E}\n"
            "END\nEND\n")
