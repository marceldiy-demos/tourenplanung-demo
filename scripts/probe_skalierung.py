#!/usr/bin/env python3
"""Skalierungstest: Trägt das Runden-/Kaskaden-Modell die ECHTE Datenmenge?

Die drei Vorproben (probe_multitrip / probe_fahrerzahl / probe_kaskade) haben das Modell an
8 Kunden bewiesen. Jetzt die Frage, die über den Umbau entscheidet: **Rechnet es auch in der
echten Größe – und in vertretbarer Zeit?**

    N Kunden (bedarf 1…4)  →  M Belieferungs-Knoten + Depot
    15 Fahrer × 4 Runden     →  60 Fahrzeug-Slots
    echte Fahrzeiten aus OSRM (Table-API), echte Rundenstarts aus der .env

Das Modell (aus probe_kaskade, unverändert):
  1. Knoten je (Kunde, Runde) – ein Kunde mit bedarf 3 wird dreimal angefahren.
  2. Rundenstart HART: 06:30 / 09:30 / 11:45 / 15:00.
  3. Verkettung: Ende(Fahrer f, Runde k) + Beladezeit <= Start(f, k+1).
  4. Kaskade: Wer Runde k fährt, fuhr auch Runde k-1 → der 06:30-Slot ist die Eintrittskarte.
  5. Fixkosten nur auf Runde 1 = genau einmal je Fahrer → die Zielfunktion minimiert die
     FAHRERZAHL, nicht die Zahl der Touren.

    docker compose run --rm app python scripts/probe_skalierung.py [sekunden]
"""
import csv
import sys
import time
from pathlib import Path

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

sys.path.insert(0, "/app")
import config                                    # noqa: E402
from common import osrm                          # noqa: E402

ZEITLIMIT = int(sys.argv[1]) if len(sys.argv) > 1 else 300
HALT = config.HALTEZEIT_SEK
WECHSEL = config.WECHSELZEIT_SEK
STARTS = config.RUNDEN_STARTS_SEK
TAGESENDE = 21 * 3600
FAHRER = 15


def hm(s):
    return f"{int(s) // 3600:02d}:{int(s) % 3600 // 60:02d}"


# --- Kunden lesen: eine Zeile je Kunde, bedarf = Zahl der Belieferungen -------------------
kunden = []
with open("/app/daten/kunden.csv", encoding="utf-8-sig") as fh:
    for row in csv.DictReader(fh):
        if not row.get("lat") or not row.get("lon"):
            continue
        kunden.append({
            "nr": row["kundennr"],
            "name": row["name"],
            "lat": float(row["lat"]), "lon": float(row["lon"]),
            "bedarf": max(1, min(4, int(float(row.get("bedarf") or 1)))),
            "prio": int(float(row.get("prio") or 2)),
        })

RUNDEN = max(k["bedarf"] for k in kunden)
print(f"{len(kunden)} Kunden · Belieferungen gesamt: {sum(k['bedarf'] for k in kunden)}")
for r in range(RUNDEN):
    print(f"  Runde {r + 1} ({hm(STARTS[r])}): "
          f"{sum(1 for k in kunden if k['bedarf'] > r)} Kunden")

# --- Knoten: Depot + je Belieferung einer ------------------------------------------------
# Index 0 = Depot. Danach je Kunde so viele Knoten, wie er Belieferungen hat.
punkte = [(config.DEPOT_LAT, config.DEPOT_LON)]
KNOTEN = [None]                                   # KNOTEN[i] = (kunde, runde) oder None (Depot)
for k in kunden:
    for r in range(k["bedarf"]):
        punkte.append((k["lat"], k["lon"]))
        KNOTEN.append((k, r))
N = len(KNOTEN)
print(f"Knoten im Modell: {N} (Depot + {N - 1} Belieferungen)")

# --- Fahrzeiten: OSRM-Matrix über die 156 ORTE (nicht über die 289 Knoten!) ---------------
# Mehrere Knoten desselben Kunden liegen am selben Ort – die Matrix wird über die ORTE geholt
# und beim Nachschlagen aufgelöst. Sonst wäre die Anfrage 289×289 statt 156×156.
orte = [(config.DEPOT_LAT, config.DEPOT_LON)] + [(k["lat"], k["lon"]) for k in kunden]
ort_von_knoten = [0] + [1 + kunden.index(KNOTEN[i][0]) for i in range(1, N)]

t0 = time.time()
dauer, dist, snap = osrm.table(orte)
print(f"OSRM-Matrix {len(orte)}×{len(orte)} in {time.time() - t0:.1f} s "
      f"(max. Snap {max(s or 0 for s in snap):.0f} m)")

TF = config.TIME_FACTOR


def fahrzeit(i, j):
    a, b = ort_von_knoten[i], ort_von_knoten[j]
    d = dauer[a][b]
    if d is None:
        return 10 * 3600                          # unerreichbar → praktisch verboten
    return int(d * TF)


# --- Modell -------------------------------------------------------------------------------
SLOTS = [(f, r) for r in range(RUNDEN) for f in range(FAHRER)]
V = len(SLOTS)
print(f"Fahrzeug-Slots: {V} = {FAHRER} Fahrer × {RUNDEN} Runden")
print()

manager = pywrapcp.RoutingIndexManager(N, V, [0] * V, [0] * V)
routing = pywrapcp.RoutingModel(manager)


def transit(i_idx, j_idx):
    i, j = manager.IndexToNode(i_idx), manager.IndexToNode(j_idx)
    return fahrzeit(i, j) + (HALT if i != 0 else 0)


t_cb = routing.RegisterTransitCallback(transit)
routing.SetArcCostEvaluatorOfAllVehicles(t_cb)
routing.AddDimension(t_cb, 6 * 3600, TAGESENDE, False, "Zeit")
zeit = routing.GetDimensionOrDie("Zeit")
solver = routing.solver()

# 1) Rundenstart ist hart.
for v, (f, r) in enumerate(SLOTS):
    zeit.CumulVar(routing.Start(v)).SetValue(STARTS[r])

# 2) Jede Belieferung gehört in ihre Runde.
for n in range(1, N):
    r = KNOTEN[n][1]
    idx = manager.NodeToIndex(n)
    for v, (f, rr) in enumerate(SLOTS):
        if rr != r:
            routing.VehicleVar(idx).RemoveValue(v)

# 3) Verkettung + 4) Kaskade.
for f in range(FAHRER):
    for r in range(1, RUNDEN):
        v_vor, v_jetzt = SLOTS.index((f, r - 1)), SLOTS.index((f, r))
        aktiv = routing.ActiveVehicleVar(v_jetzt)
        solver.Add(aktiv * (zeit.CumulVar(routing.End(v_vor)) + WECHSEL)
                   <= aktiv * zeit.CumulVar(routing.Start(v_jetzt)))
        solver.Add(aktiv <= routing.ActiveVehicleVar(v_vor))

# 5) Fixkosten nur auf Runde 1 = einmal je Fahrer.
for v, (f, r) in enumerate(SLOTS):
    routing.SetFixedCostOfVehicle(1_000_000 if r == 0 else 0, v)

# 6) Symmetrie brechen.
for f in range(FAHRER - 1):
    solver.Add(routing.ActiveVehicleVar(SLOTS.index((f, 0)))
               >= routing.ActiveVehicleVar(SLOTS.index((f + 1, 0))))

p = pywrapcp.DefaultRoutingSearchParameters()
p.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
p.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
p.time_limit.FromSeconds(ZEITLIMIT)

print(f"Löse ({ZEITLIMIT} s Limit) …")
t0 = time.time()
sol = routing.SolveWithParameters(p)
rechenzeit = time.time() - t0

if not sol:
    print(f"KEINE LÖSUNG nach {rechenzeit:.0f} s.")
    raise SystemExit(1)

# --- Auswertung ---------------------------------------------------------------------------
touren = {}
for v, (f, r) in enumerate(SLOTS):
    idx = routing.Start(v)
    if routing.IsEnd(sol.Value(routing.NextVar(idx))):
        continue
    stopps, km = [], 0.0
    start = sol.Min(zeit.CumulVar(idx))
    while not routing.IsEnd(idx):
        n = manager.IndexToNode(idx)
        nxt = sol.Value(routing.NextVar(idx))
        m = manager.IndexToNode(nxt)
        a, b = ort_von_knoten[n], ort_von_knoten[m]
        if dist[a][b]:
            km += dist[a][b] / 1000
        if n != 0:
            stopps.append(KNOTEN[n][0]["nr"])
        idx = nxt
    touren.setdefault(f, []).append({
        "runde": r, "start": start, "ende": sol.Min(zeit.CumulVar(idx)),
        "stopps": stopps, "km": km,
    })

print()
print(f"LÖSUNG nach {rechenzeit:.0f} s · Zielwert {sol.ObjectiveValue()}")
print(f"FAHRER: {len(touren)} von {FAHRER}")
print(f"Touren: {sum(len(t) for t in touren.values())} · "
      f"Stopps: {sum(len(x['stopps']) for t in touren.values() for x in t)} "
      f"von {N - 1} · km: {sum(x['km'] for t in touren.values() for x in t):.0f}")
print()
for f in sorted(touren):
    for x in sorted(touren[f], key=lambda x: x["runde"]):
        dauer_s = x["ende"] - x["start"]
        print(f"  Fahrer {f:2} · Runde {x['runde'] + 1}: {hm(x['start'])}–{hm(x['ende'])} "
              f"({dauer_s // 3600}:{dauer_s % 3600 // 60:02d} h) "
              f"{len(x['stopps']):3} Stopps  {x['km']:6.1f} km")

print()
print("=== PRÜFUNG ===")
fehler = []
for f, ts in touren.items():
    ts = sorted(ts, key=lambda x: x["runde"])
    for a, b in zip(ts, ts[1:]):
        if a["ende"] + WECHSEL > b["start"]:
            fehler.append(f"Fahrer {f}: Runde {a['runde'] + 1} endet {hm(a['ende'])}, "
                          f"Runde {b['runde'] + 1} startet {hm(b['start'])} – "
                          f"weniger als {WECHSEL // 60} min Beladezeit")
    runden = [x["runde"] for x in ts]
    if runden != list(range(len(runden))):
        fehler.append(f"Fahrer {f}: Kaskade verletzt (fährt Runden {[r + 1 for r in runden]})")
alle = [s for t in touren.values() for x in t for s in x["stopps"]]
if len(alle) != N - 1:
    fehler.append(f"{N - 1 - len(alle)} Belieferung(en) fehlen!")
for f in fehler:
    print("  ✗", f)
print("  alles sauber" if not fehler else f"  {len(fehler)} Verletzung(en)")
