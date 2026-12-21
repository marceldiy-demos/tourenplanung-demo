#!/usr/bin/env python3
# data-agent/fetch_addresses.py – holt ECHTE Adressen aus OpenStreetMap (Overpass)
# für das Zielgebiet und legt sie als Pool ab (data-agent/adressen_region.json).
# Der Dummy-Generator zieht daraus reproduzierbar seine Kundenadressen → Adresse UND
# Position sind real und stimmen überein. Einmalig laufen lassen; Pool wird versioniert.
#
#   python3 data-agent/fetch_addresses.py            # nutzt Cache, wenn vorhanden
#   python3 data-agent/fetch_addresses.py --force    # neu von Overpass laden
import argparse
import json
import urllib.parse
import urllib.request
from pathlib import Path

# Bounding-Box des Zielgebiets (Beispiel: Berlin). Für die eigene Region anpassen.
BBOX = (52.35, 13.10, 52.65, 13.75)   # süd, west, nord, ost
POOL = Path(__file__).resolve().parent / "adressen_region.json"
OVERPASS = "https://overpass-api.de/api/interpreter"


def _ort(tags: dict) -> str:
    for k in ("addr:city", "addr:town", "addr:village", "addr:suburb", "addr:place"):
        if tags.get(k):
            return tags[k]
    return ""


def fetch() -> list:
    s, w, n, e = BBOX
    query = (
        "[out:json][timeout:180];"
        f'node["addr:housenumber"]["addr:street"]({s},{w},{n},{e});'
        "out body 25000;"
    )
    req = urllib.request.Request(
        OVERPASS, data=b"data=" + urllib.parse.quote(query).encode(),
        headers={"User-Agent": "OpenTour-Prototyp/1.0 (privat, Testdaten)"})
    with urllib.request.urlopen(req, timeout=200) as resp:
        data = json.load(resp)

    pool, gesehen = [], set()
    for el in data.get("elements", []):
        t = el.get("tags", {})
        ort = _ort(t)
        if not ort or "lat" not in el or "lon" not in el:
            continue
        strasse = f"{t['addr:street']} {t['addr:housenumber']}"
        schluessel = (strasse, ort)
        if schluessel in gesehen:
            continue
        gesehen.add(schluessel)
        pool.append({
            "strasse": strasse,
            "plz": t.get("addr:postcode", ""),
            "ort": ort,
            "lat": round(el["lat"], 6),
            "lon": round(el["lon"], 6),
        })
    return pool


def _snap_distanz(osrm_url, lat, lon, timeout=10):
    """OSRM-Nearest: Abstand des Punktes zur nächsten routbaren Straße (m) oder None."""
    url = f"{osrm_url}/nearest/v1/driving/{lon},{lat}?number=1"
    d = json.load(urllib.request.urlopen(url, timeout=timeout))
    wp = d.get("waypoints") or []
    return wp[0].get("distance") if wp else None


def filter_osrm(pool, osrm_url, snap_max=350, workers=8):
    """Behält nur Adressen, die OSRM routen kann (Snap-Distanz ≤ snap_max).
    Entfernt Punkte außerhalb der Kartenabdeckung (z. B. in einer Nachbarregion
    außerhalb des geladenen Extrakts)."""
    from concurrent.futures import ThreadPoolExecutor

    def test(a):
        try:
            dist = _snap_distanz(osrm_url, a["lat"], a["lon"])
            return a if (dist is not None and dist <= snap_max) else None
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=workers) as ex:
        ergebnis = list(ex.map(test, pool))
    return [a for a in ergebnis if a]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Echte Adressen aus OSM (Overpass) laden")
    ap.add_argument("--force", action="store_true", help="Cache ignorieren, neu von Overpass laden")
    ap.add_argument("--filter-only", action="store_true",
                    help="Vorhandenen Pool nur per OSRM säubern (kein Overpass-Download)")
    ap.add_argument("--osrm", default="http://localhost:5000",
                    help="OSRM-URL für den Snap-Filter (Host: localhost:5000)")
    ap.add_argument("--snap-max", type=int, default=350,
                    help="max. erlaubte Snap-Distanz in m (größer = außerhalb der Karte)")
    ap.add_argument("--no-filter", action="store_true", help="OSRM-Snap-Filter überspringen")
    args = ap.parse_args(argv)

    if args.filter_only or (POOL.exists() and not args.force):
        if not POOL.exists():
            print(f"FEHLER: {POOL} nicht vorhanden – erst ohne --filter-only laden.")
            return 2
        pool = json.loads(POOL.read_text(encoding="utf-8"))
        if not args.filter_only:
            print(f"Pool vorhanden: {len(pool)} Adressen ({POOL.name}). "
                  f"--force lädt neu, --filter-only säubert per OSRM.")
            return 0
    else:
        print("Lade echte Adressen von Overpass (das Zielgebiet) …")
        pool = fetch()

    if not args.no_filter:
        print(f"OSRM-Snap-Filter (≤ {args.snap_max} m) über {args.osrm} für {len(pool)} Adressen …")
        vorher = len(pool)
        pool = filter_osrm(pool, args.osrm, snap_max=args.snap_max)
        print(f"  {vorher - len(pool)} Adressen außerhalb der Kartenabdeckung entfernt "
              f"→ {len(pool)} routbare Adressen.")

    POOL.write_text(json.dumps(pool, ensure_ascii=False), encoding="utf-8")
    from collections import Counter
    orte = Counter(a["ort"] for a in pool)
    print(f"OK: {len(pool)} Adressen in {len(orte)} Orten → {POOL.name}")
    print("Top-Orte:", ", ".join(f"{o}({n})" for o, n in orte.most_common(12)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
