#!/usr/bin/env python3
# solver-agent/distance_matrix.py – Distanz-Agent (WP3).
# Baut die vollständige Fahrzeit-/Distanzmatrix über alle physischen Punkte
# (Depot + Kunden + Sync-Punkte) via OSRM-Table-API und persistiert sie in
# travel_matrix. KEIN Luftlinien-Fallback ohne explizite Warnung.
#
# Kartenabdeckung (WP8): OSRM snappt jeden Punkt auf die nächste routbare Straße.
# Punkte außerhalb der Karte (z. B. in einer Nachbarregion außerhalb des Regions-Extrakts)
# landen dabei viele Kilometer entfernt an der Kartengrenze → falsche Fahrzeiten und
# Routen "ins Leere". Solche Punkte (Snap-Distanz > OFFMAP_SNAP_MAX_M) werden hier
# erkannt: Off-Map-Kunden werden mit Warnung als in_coverage=FALSE markiert und aus
# der Optimierung ausgeschlossen (statt still verfälscht) – wie der Fehlerfall
# "nicht geocodierbar": dokumentieren, weiterlaufen, nichts still weglassen.
import sys

import config
from common import coverage
from common import db as dbmod
from common import nodes as nk
from common import osrm


def sammle_punkte(conn):
    """Physische Punkte in fester Reihenfolge: Depot, Kunden (nach id), Sync (nach id).
    Kunden werden hier noch unabhängig von in_coverage geladen (die Abdeckung wird erst
    aus den OSRM-Snap-Distanzen bestimmt)."""
    punkte = [(nk.DEPOT_KEY, config.DEPOT_LAT, config.DEPOT_LON)]
    with conn.cursor() as cur:
        cur.execute("SELECT id, lat, lon FROM customers WHERE geocode_ok ORDER BY id")
        for cid, lat, lon in cur.fetchall():
            punkte.append((nk.customer_key(cid), lat, lon))
        cur.execute("SELECT id, lat, lon FROM sync_points ORDER BY id")
        for sid, lat, lon in cur.fetchall():
            punkte.append((nk.sync_key(sid), lat, lon))
    return punkte


def klassifiziere_abdeckung(punkte, snaps, schwelle, warn_schwelle=None):
    """Teilt die Punkte anhand der OSRM-Snap-Distanz in "in Karte" / "off-map".

    warn_schwelle (optional): Punkte mit warn_schwelle < snap <= schwelle werden NICHT
    ausgeschlossen, aber in ``snap_warn`` gemeldet. Grund: ein kleiner Snap beweist keine
    Kartenabdeckung – an der Landesgrenze bleiben Straßenstummel übrig, auf die Punkte
    nah snappen, obwohl das Ortsnetz fehlt (siehe config.SNAP_WARN_M).

    Rückgabe-Dict: depot_snap, offmap_customer_ids, offmap_details, offmap_sync, snap_warn."""
    ergebnis = {"depot_snap": None, "offmap_customer_ids": [],
                "offmap_details": [], "offmap_sync": [], "snap_warn": []}
    for i, (key, lat, lon) in enumerate(punkte):
        snap = snaps[i] if i < len(snaps) else None
        typ, num = nk.parse_key(key)
        if typ == "depot":
            ergebnis["depot_snap"] = snap
            continue
        if snap is None:
            continue
        if snap <= schwelle:
            if warn_schwelle is not None and snap > warn_schwelle:
                ergebnis["snap_warn"].append((key, round(snap)))
            continue
        ergebnis["offmap_details"].append((key, lat, lon, round(snap)))
        if typ == "kunde":
            ergebnis["offmap_customer_ids"].append(num)
        elif typ == "sync":
            ergebnis["offmap_sync"].append((key, round(snap)))
    return ergebnis


def klassifiziere_polygon(punkte, polygon):
    """Teilt die Punkte anhand des Abdeckungs-Polygons in „in Karte“ / „außerhalb“.

    Das ist das EHRLICHE Abdeckungs-Kriterium (siehe common/coverage.py): ein Punkt
    außerhalb des Grenzpolygons liegt außerhalb des Kartenmaterials – unabhängig von
    seiner Snap-Distanz. Kunden knapp außerhalb der Extrakt-Grenze snappen nur ~300 m auf abgeschnittene
    Straßenstummel und wirken dadurch unauffällig, sind aber trotzdem nicht routbar.

    ``polygon=None`` (keine .poly-Datei oder Prüfung aus) ⇒ leeres Ergebnis, alles gilt
    als abgedeckt (dann greift nur das Snap-Sicherheitsnetz).

    Rückgabe-Dict: depot_ausserhalb (bool), offmap_customer_ids (ids), offmap_details
    ([(key, lat, lon)]), offmap_sync ([keys])."""
    ergebnis = {"depot_ausserhalb": False, "offmap_customer_ids": [],
                "offmap_details": [], "offmap_sync": []}
    if not polygon:
        return ergebnis
    for key, lat, lon in punkte:
        if coverage.enthaelt(polygon, lat, lon):
            continue
        typ, num = nk.parse_key(key)
        if typ == "depot":
            ergebnis["depot_ausserhalb"] = True
        elif typ == "kunde":
            ergebnis["offmap_customer_ids"].append(num)
            ergebnis["offmap_details"].append((key, lat, lon))
        elif typ == "sync":
            ergebnis["offmap_sync"].append(key)
    return ergebnis


def setze_abdeckung(conn, offmap_customer_ids):
    """Setzt in_coverage: erst alles TRUE (idempotent bei --step matrix), dann Off-Map FALSE."""
    with conn.cursor() as cur:
        cur.execute("UPDATE customers SET in_coverage = TRUE")
        if offmap_customer_ids:
            cur.execute("UPDATE customers SET in_coverage = FALSE WHERE id = ANY(%s)",
                        (list(offmap_customer_ids),))
    conn.commit()


def finalisiere_matrix(punkte, durs, dists):
    """Rundet die (bereits auf die behaltenen Punkte zugeschnittene) Matrix und ersetzt
    fehlende Einträge durch Luftlinie – NUR mit expliziter Warnung (feste Regel)."""
    latlon = [(lat, lon) for _, lat, lon in punkte]
    n = len(punkte)
    warnungen = []
    for i in range(n):
        for j in range(n):
            if i == j:
                durs[i][j], dists[i][j] = 0, 0
                continue
            if durs[i][j] is None or dists[i][j] is None:
                lft = osrm.haversine_m(latlon[i], latlon[j])
                durs[i][j] = int(round(lft / (50 * 1000 / 3600)))   # 50 km/h Annahme
                dists[i][j] = int(round(lft))
                warnungen.append(f"OSRM lieferte keine Route {punkte[i][0]}→{punkte[j][0]} – "
                                 f"Luftlinien-Fallback verwendet (⚠ unpräzise).")
            else:
                durs[i][j] = int(round(durs[i][j]))
                dists[i][j] = int(round(dists[i][j]))
    return durs, dists, warnungen


def _submatrix(matrix, kept):
    return [[matrix[i][j] for j in kept] for i in kept]


def persistiere(conn, punkte, durs, dists):
    keys = [k for k, _, _ in punkte]
    with conn.cursor() as cur:
        cur.execute("TRUNCATE travel_matrix")
        rows = []
        for i, ki in enumerate(keys):
            for j, kj in enumerate(keys):
                rows.append((ki, kj, durs[i][j], dists[i][j]))
        cur.executemany(
            "INSERT INTO travel_matrix (von_key, nach_key, fahrzeit_sek, distanz_m) "
            "VALUES (%s, %s, %s, %s)", rows)
    conn.commit()
    return len(keys)


def main():
    if not osrm.healthy():
        print(f"FEHLER: OSRM unter {config.OSRM_URL} nicht erreichbar. "
              f"Zuerst './scripts/osrm_prepare.sh' und 'docker compose up -d osrm'.",
              file=sys.stderr)
        return 2
    conn = dbmod.connect()
    try:
        punkte = sammle_punkte(conn)
        print(f"Baue Matrix über {len(punkte)} Punkte (Depot + Kunden + Sync) ...")
        latlon = [(lat, lon) for _, lat, lon in punkte]
        durs, dists, snaps = osrm.table(latlon)

        # --- Kartenabdeckung bestimmen ---
        # Zwei Netze: (1) das EHRLICHE Grenzpolygon des Extrakts (osrm/<OSRM_DATA>.poly),
        # (2) das Snap-Sicherheitsnetz aus den OSRM-Snap-Distanzen. Ein Kunde, den beide
        # auslösen, fällt nur EINMAL (Vereinigung der Kunden-IDs) und wird nur einmal gemeldet.
        schwelle = config.OFFMAP_SNAP_MAX_M
        warn_schwelle = config.SNAP_WARN_M
        abd = klassifiziere_abdeckung(punkte, snaps, schwelle, warn_schwelle)
        warnungen = []

        polygon = coverage.lade(config.OSRM_DATA) if config.COVERAGE_PRUEFEN else None
        poly = klassifiziere_polygon(punkte, polygon)
        poly_name = polygon["name"] if polygon else config.OSRM_DATA
        if config.COVERAGE_PRUEFEN and polygon is None:
            warnungen.append(f"Abdeckungs-Polygon osrm/{config.OSRM_DATA}.poly fehlt – "
                             f"Abdeckung unbekannt, nur Snap-Prüfung aktiv. Für das ehrliche "
                             f"Kriterium das Grenzpolygon bereitstellen "
                             f"(scripts/osrm_prepare.sh lädt es beim Extrakt-Bau mit).")

        # Depot außerhalb der Karte ⇒ es lässt sich gar nichts sinnvoll routen: harter Abbruch.
        if poly["depot_ausserhalb"]:
            print(f"FEHLER: Depot liegt außerhalb des Abdeckungs-Polygons „{poly_name}“ "
                  f"(Extrakt {config.OSRM_DATA}) – nichts sinnvoll routbar. Depot-Koordinaten "
                  f"oder OSRM-Region prüfen (scripts/osrm_prepare.sh).", file=sys.stderr)
            return 2
        if abd["depot_snap"] is not None and abd["depot_snap"] > schwelle:
            print(f"FEHLER: Depot liegt {round(abd['depot_snap'])} m von der nächsten routbaren "
                  f"Straße entfernt (> {schwelle} m) – außerhalb der Kartenabdeckung. "
                  f"Depot-Koordinaten oder OSRM-Region prüfen.", file=sys.stderr)
            return 2

        # Off-Map-Kunden aus beiden Netzen markieren (Vereinigung) + Warnungen.
        poly_offmap_ids = set(poly["offmap_customer_ids"])
        alle_offmap_ids = sorted(poly_offmap_ids | set(abd["offmap_customer_ids"]))
        setze_abdeckung(conn, alle_offmap_ids)

        # Kunden außerhalb des Polygons melden (ehrliches Kriterium).
        for key, lat, lon in poly["offmap_details"]:
            warnungen.append(f"Punkt {key} liegt außerhalb des Abdeckungs-Polygons „{poly_name}“ "
                             f"(Extrakt {config.OSRM_DATA}) – dort fehlt das Kartenmaterial, "
                             f"aus der Optimierung ausgeschlossen.")
        # Snap-Sicherheitsnetz melden – Kunden nur, wenn nicht schon per Polygon erfasst.
        for key, lat, lon, snap in abd["offmap_details"]:
            typ, num = nk.parse_key(key)
            if typ == "kunde" and num in poly_offmap_ids:
                continue
            warnungen.append(f"Punkt {key} liegt {snap} m von der nächsten Straße entfernt "
                             f"(> {schwelle} m) – außerhalb der Kartenabdeckung.")
        if alle_offmap_ids:
            warnungen.append(f"{len(alle_offmap_ids)} Kunde(n) außerhalb der "
                             f"Kartenabdeckung → aus der Optimierung ausgeschlossen "
                             f"(in_coverage=FALSE). Für diese Region einen größeren "
                             f"OSRM-Extrakt bauen (siehe scripts/osrm_prepare.sh).")
        # Übergabepunkte außerhalb: Polygon zuerst, Snap nur wenn nicht schon per Polygon.
        poly_offmap_sync = set(poly["offmap_sync"])
        for key in sorted(poly_offmap_sync):
            warnungen.append(f"Übergabepunkt {key} liegt außerhalb des Abdeckungs-Polygons "
                             f"„{poly_name}“ – seine Route/Fahrzeit ist unzuverlässig. "
                             f"Bitte Koordinaten prüfen.")
        for key, snap in abd["offmap_sync"]:
            if key in poly_offmap_sync:
                continue
            warnungen.append(f"Übergabepunkt {key} liegt {snap} m außerhalb der Karte – "
                             f"seine Route/Fahrzeit ist unzuverlässig. Bitte Koordinaten prüfen.")

        # Grenzfälle: klein genug zum Weiterrechnen, zu groß zum Stillschweigen.
        # Die Route endet dann `snap` Meter neben dem Stopp; bei fehlendem Ortsnetz
        # (Landesgrenze) sind zusätzlich die Fahrzeiten zu den Nachbarn stark verfälscht.
        for key, snap in abd["snap_warn"]:
            warnungen.append(f"Punkt {key} liegt {snap} m von der nächsten routbaren Straße "
                             f"entfernt (> {warn_schwelle} m) – wird angefahren, aber die Route "
                             f"endet {snap} m neben dem Ziel. Fehlt hier das Ortsnetz im "
                             f"OSRM-Extrakt (Landesgrenze), sind auch die Fahrzeiten falsch.")

        # --- Off-Map-Kunden aus der Matrix streichen und über den Rest finalisieren ---
        # (Vereinigung aus Polygon- und Snap-Netz; Sync-Punkte bleiben immer in der Matrix.)
        offmap_keys = {nk.customer_key(cid) for cid in alle_offmap_ids}
        kept = [i for i, p in enumerate(punkte) if p[0] not in offmap_keys]
        punkte_k = [punkte[i] for i in kept]
        durs_k = _submatrix(durs, kept)
        dists_k = _submatrix(dists, kept)
        durs_k, dists_k, fb_warn = finalisiere_matrix(punkte_k, durs_k, dists_k)
        warnungen.extend(fb_warn)

        n = persistiere(conn, punkte_k, durs_k, dists_k)
    finally:
        conn.close()
    for w in warnungen:
        print(f"⚠ {w}", file=sys.stderr)
    if len(punkte_k) > 1:
        beispiel = durs_k[0][1]
        print(f"OK: {n}×{n} Matrix persistiert ({n * n} Einträge; "
              f"{len(offmap_keys)} Off-Map-Kunde(n) ausgeschlossen). "
              f"Stichprobe {punkte_k[0][0]}→{punkte_k[1][0]}: {beispiel // 60} min. "
              f"{len(fb_warn)} Luftlinien-Fallback(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
