# common/osrm.py – dünner OSRM-HTTP-Client (Table + Route).
import math

import requests

import config


def _coords(points) -> str:
    """points: Liste (lat, lon) → OSRM-Koordinatenstring 'lon,lat;lon,lat;…'."""
    return ";".join(f"{lon},{lat}" for lat, lon in points)


def haversine_m(a, b) -> float:
    (la1, lo1), (la2, lo2) = a, b
    R = 6371000.0
    p1, p2 = math.radians(la1), math.radians(la2)
    dp, dl = math.radians(la2 - la1), math.radians(lo2 - lo1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def table(points, timeout=180):
    """Vollständige Fahrzeit-/Distanzmatrix über die OSRM-Table-API.

    Rückgabe: (durations[][] in s, distances[][] in m, snap_m[])
      - Einträge None in durations/distances = unerreichbar.
      - snap_m[i] = Abstand von Punkt i zur nächsten routbaren Straße (m), so wie OSRM
        ihn gesnappt hat. Große Werte ⇒ Punkt liegt außerhalb der Kartenabdeckung
        (die Matrix für diesen Punkt bezieht sich dann auf eine weit entfernte Straße)."""
    url = f"{config.OSRM_URL}/table/v1/driving/{_coords(points)}"
    r = requests.get(url, params={"annotations": "duration,distance"}, timeout=timeout)
    r.raise_for_status()
    d = r.json()
    if d.get("code") != "Ok":
        raise RuntimeError(f"OSRM table: {d.get('code')} {d.get('message', '')}")
    snap_m = [(s or {}).get("distance") for s in (d.get("sources") or [])]
    return d.get("durations"), d.get("distances"), snap_m


def groesster_sprung_m(geometrie) -> float:
    """Größter Abstand (m) zwischen zwei aufeinanderfolgenden Geometrie-Stützpunkten.
    Dient als Void-Leg-Detektor: OSRM-Geometrie ist normalerweise dicht (wenige Meter
    je Segment); ein großer Sprung bedeutet einen Teleport zur Kartengrenze."""
    if not geometrie or len(geometrie) < 2:
        return 0.0
    return max(haversine_m(geometrie[i], geometrie[i + 1])
               for i in range(len(geometrie) - 1))


def route_geometry(points, timeout=60):
    """Straßen-Geometrie einer Tour durch die Stopps (als [[lat,lon], …]).
    Rückgabe: (geometrie|None, ok). ok=False → Aufrufer nutzt Luftlinie + Warnung.

    continue_straight=false: OSRM verbietet im Auto-Profil per Default das Wenden AN
    einem Wegpunkt ("continue_straight"). Der Wagen fährt dann am erreichten Stopp
    vorbei und dreht erst über den nächsten Block – auf der Karte sichtbar als Schleife.
    Die Fahrzeit-/Distanzmatrix (Table-API) kennt diese Sperre nicht, die gezeichnete
    Route war dadurch systematisch länger als die berechnete (~2 %). Mit false zeichnen
    wir denselben kürzesten Weg, auf dem der Solver rechnet."""
    try:
        url = f"{config.OSRM_URL}/route/v1/driving/{_coords(points)}"
        r = requests.get(url, params={"overview": "full", "geometries": "geojson",
                                      "continue_straight": "false"},
                         timeout=timeout)
        r.raise_for_status()
        d = r.json()
        if d.get("code") != "Ok" or not d.get("routes"):
            return None, False
        coords = d["routes"][0]["geometry"]["coordinates"]   # [lon, lat]
        return [[lat, lon] for lon, lat in coords], True
    except Exception:
        return None, False


def healthy(timeout=5) -> bool:
    try:
        r = requests.get(f"{config.OSRM_URL}/route/v1/driving/"
                         f"{config.DEPOT_LON},{config.DEPOT_LAT};"
                         f"{config.DEPOT_LON},{config.DEPOT_LAT}",
                         params={"overview": "false"}, timeout=timeout)
        return r.json().get("code") == "Ok"
    except Exception:
        return False
