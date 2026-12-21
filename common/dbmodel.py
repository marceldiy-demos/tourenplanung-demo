# common/dbmodel.py – lädt das Problem aus der Datenbank.
# Baut ein Dict IM SELBEN FORMAT wie mini_matrix.json und reicht es an
# model.load_from_matrix weiter → identische Solver-Semantik für Fixture und DB.
import config
from common import db as dbmod
from common import model
from common import nodes as nk


def _adresse(strasse, plz, ort) -> str:
    teile = [t for t in [strasse, f"{plz or ''} {ort or ''}".strip()] if t]
    return ", ".join(teile)


def build_matrix_dict(conn) -> dict:
    with conn.cursor() as cur:
        # Nur geocodierte UND innerhalb der Kartenabdeckung liegende Kunden fließen in die
        # Optimierung. Off-Map-Kunden (in_coverage=FALSE, vom Distanz-Agenten markiert) würden
        # sonst auf eine weit entfernte Straße gesnappt und die Route "ins Leere" ziehen.
        cur.execute("""SELECT id, kundennr, name, strasse, plz, ort, lat, lon, bedarf, prio,
                              split_erforderlich, split_teil1, split_teil2,
                              zeitfenster_von, zeitfenster_bis, fix_ankunft,
                              spielraum_min
                       FROM customers WHERE geocode_ok AND in_coverage ORDER BY id""")
        crows = cur.fetchall()
        cur.execute("""SELECT id, name, anker_typ, anker_zeit_sek, gesperrt
                       FROM vehicles ORDER BY id""")
        vrows = cur.fetchall()
        cur.execute("SELECT id, name, lat, lon, ziel_kunde_id, menge FROM sync_points ORDER BY id")
        srows = cur.fetchall()
        cur.execute("SELECT von_key, nach_key, fahrzeit_sek, distanz_m FROM travel_matrix")
        mrows = cur.fetchall()

    customers, split_szen = [], []
    for (cid, kundennr, name, strasse, plz, ort, lat, lon, bedarf, prio,
         split_erf, t1, t2, zf_von, zf_bis, fix_an, spielraum) in crows:
        key = nk.customer_key(cid)
        customers.append({"key": key, "id": cid,
                          # DIE STABILE IDENTITÄT. `key` (c:<id>) ist eine ZEILENNUMMER – die DB
                          # wird bei jedem Import neu aufgebaut, und wer die Kundentabelle
                          # sortiert, verschiebt jede einzelne. Der NAME taugt auch nicht: Er
                          # kommt doppelt vor. Nur die Kundennummer identifiziert einen Kunden
                          # über Läufe und Umsortierungen hinweg.
                          "kundennr": kundennr, "name": name,
                          "adresse": _adresse(strasse, plz, ort),
                          "lat": lat, "lon": lon,
                          # bedarf = Belieferungen pro Tag (1…4), KEINE Menge
                          "bedarf": bedarf, "prio": prio,
                          # Zeitbedingungen (Sek. ab Mitternacht, None = keine)
                          "zeitfenster_von": zf_von, "zeitfenster_bis": zf_bis,
                          "fix_ankunft": fix_an,
                          # In der DB in MINUTEN (so steht es auch in der Kundentabelle der
                          # Oberfläche); model._spielraum() rechnet daraus Sekunden.
                          "spielraum_min": spielraum})
        if split_erf:
            split_szen.append({"kunde_key": key, "teil1": t1, "teil2": t2})

    sync_points, sync_szen = [], []
    for (sid, name, lat, lon, ziel_id, menge) in srows:
        skey = nk.sync_key(sid)
        ziel_key = nk.customer_key(ziel_id)
        sync_points.append({"key": skey, "id": sid, "name": name, "lat": lat, "lon": lon,
                            "menge": menge, "ziel_kunde_key": ziel_key})
        sync_szen.append({"sync_key": skey, "menge": menge, "ziel_kunde_key": ziel_key})

    # Knotenreihenfolge (Depot, Kunden, Sync) + NxN-Matrix aus travel_matrix
    keys = [nk.DEPOT_KEY] + [c["key"] for c in customers] + [s["key"] for s in sync_points]
    idx = {k: i for i, k in enumerate(keys)}
    n = len(keys)
    # Mit None vorbelegen (nicht 0!): fehlende travel_matrix-Einträge wären sonst eine
    # stille 0-Kosten-"Teleport"-Kante und würden zu falschen "optimalen" Touren führen
    # (z. B. wenn '--step solve' nach Kundenänderung ohne Matrix-Neubau läuft).
    dur = [[None] * n for _ in range(n)]
    dist = [[None] * n for _ in range(n)]
    for i in range(n):
        dur[i][i] = 0
        dist[i][i] = 0
    for von, nach, fz, dm in mrows:
        if von in idx and nach in idx:
            dur[idx[von]][idx[nach]] = fz
            dist[idx[von]][idx[nach]] = dm
    fehlend = [(keys[i], keys[j]) for i in range(n) for j in range(n)
               if dur[i][j] is None or dist[i][j] is None]
    if fehlend:
        beispiele = ", ".join(f"{a}→{b}" for a, b in fehlend[:8])
        raise RuntimeError(
            f"Distanzmatrix unvollständig: {len(fehlend)} fehlende Einträge "
            f"(z. B. {beispiele}). Den Distanz-Agenten (Schritt 'matrix') neu ausführen, "
            f"damit travel_matrix zu den aktuellen Kunden passt.")

    depot = {"key": nk.DEPOT_KEY, "name": config.DEPOT_NAME,
             "adresse": config.DEPOT_NAME, "lat": config.DEPOT_LAT, "lon": config.DEPOT_LON}
    return {
        "meta": {"tour_start_sek": config.tour_start_sek(),
                 "haltezeit_sek": config.HALTEZEIT_SEK,
                 "max_tourdauer_sek": config.MAX_TOURDAUER_SEK},
        "depot": depot,
        "vehicles": [{"id": vid, "name": name,
                      "anker_typ": anker_typ or "", "anker_zeit_sek": anker_zeit,
                      "gesperrt": bool(gesperrt)}
                     for vid, name, anker_typ, anker_zeit, gesperrt in vrows],
        "customers": customers,
        "sync_points": sync_points,
        "szenarien": {"split": split_szen, "sync": sync_szen},
        "nodes": keys,
        "durations_sek": dur,
        "distanzen_m": dist,
    }


def load_from_db(enable_split: bool, enable_sync: bool):
    conn = dbmod.connect()
    try:
        m = build_matrix_dict(conn)
    finally:
        conn.close()
    return model.load_from_matrix(m, enable_split=enable_split, enable_sync=enable_sync)
