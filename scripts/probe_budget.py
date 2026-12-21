#!/usr/bin/env python3
"""Vorabprobe 4: Die Verkettung als ZEITBUDGET – das Modell, das auch im Vollausbau trägt.

Warum nicht die naheliegende Lösung? Vier Proben, vier Lehren:

  1. probe_multitrip  – Die Cross-Fahrzeug-Bedingung „Ende(Fahrer f, Runde 1) + Beladezeit <=
                        Start(f, Runde 2)“ lässt sich in OR-Tools formulieren und HÄLT auch.
  2. probe_fahrerzahl – Eine harte Obergrenze für die Fahrerzahl blockiert die Startheuristik
                        (K=2 unlösbar, obwohl die K=3-Lösung selbst nur 2 Fahrer benutzt).
  3. probe_kaskade    – Mit der Kaskade („wer Runde k fährt, fuhr auch Runde k-1“) und
                        Fixkosten auf Runde 1 minimiert der Solver die FAHRERZAHL sauber. Bei
                        8 Kunden teilt er Runde 1 sogar von selbst in eine kurze und eine lange
                        Tour – genau das gewünschte Verhalten.
  4. probe_skalierung – ABER: Bei der echten Datenmenge (mehrere hundert Knoten, 60 Slots) findet er GAR
                        KEINE Lösung. Grund: Die Cross-Fahrzeug-Bedingung ist für die
                        Startheuristik (PARALLEL_CHEAPEST_INSERTION) unsichtbar. Sie baut
                        Routen, die sie verletzt – und am Ende bleibt nichts übrig. Ohne die
                        Bedingung löst dasselbe Modell in Sekunden (aber unfahrbar).
                        DAS GILT AUCH FÜR DIE KASKADE SELBST (nachgemessen 13.07.2026):
                        Sie ist ebenfalls eine Cross-Fahrzeug-Bedingung, auch wenn sie nur
                        Ja/Nein koppelt und keine Zeiten. Mit ihr: keine Lösung nach 2 s.
                        Sie ist unten deshalb ABGESCHALTET (KASKADE=1 stellt sie nach).

DIE LÖSUNG: Die Verkettung wird zu einer EIGENSCHAFT DES EINZELNEN FAHRZEUGS. Jeder Fahrer
bekommt eine „Tiefe“ – wie viele Runden er an dem Tag fährt:

    Fahrer mit Tiefe 3 (Runden 1–3):
        Slot Runde 1: muss bis 09:30 − 15 min = 09:15 zurück sein   → End.SetMax(09:15)
        Slot Runde 2: muss bis 11:45 − 15 min = 11:30 zurück sein   → End.SetMax(11:30)
        Slot Runde 3: frei (er fährt danach nichts mehr)

Das ist eine harte Obergrenze auf dem Cumul-Var des EIGENEN Fahrzeugs – die kennt die
Heuristik, sie baut von vornherein nur passende Touren. Keine Bedingung zwischen Fahrzeugen.
Und es erzeugt genau die beschriebene Struktur: kurze Runde-1-Touren für die, die
noch einmal rausfahren, lange für die, die es nicht tun.

Die Frage ist nur noch: WIE VIELE Fahrer welcher Tiefe? Das probiert dieses Skript aus.

    docker compose run --rm app python scripts/probe_budget.py [sekunden] [tiefen]
    z. B.  ... probe_budget.py 120 "4,4,4,3"     → 4 Fahrer Tiefe 1, 4 Tiefe 2, 4 Tiefe 3, 3 Tiefe 4
"""
import csv
import os
import sys
import time

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

sys.path.insert(0, "/app")
import config                                    # noqa: E402
from common import osrm                          # noqa: E402

ZEITLIMIT = int(sys.argv[1]) if len(sys.argv) > 1 else 120
# Wie viele Fahrer fahren 1, 2, 3, 4 Runden? (Summe = Zahl der Fahrer)
TIEFEN = [int(x) for x in (sys.argv[2] if len(sys.argv) > 2 else "5,4,4,2").split(",")]

HALT, WECHSEL = config.HALTEZEIT_SEK, config.WECHSELZEIT_SEK
STARTS = config.RUNDEN_STARTS_SEK
TAGESENDE = 20 * 3600
ARBEITSZEIT = int(config.ARBEITSZEIT_H * 3600)   # Obergrenze je Tour


def hm(s):
    return f"{int(s) // 3600:02d}:{int(s) % 3600 // 60:02d}"


kunden = []
with open("/app/daten/kunden.csv", encoding="utf-8-sig") as fh:
    for row in csv.DictReader(fh):
        if row.get("lat") and row.get("lon"):
            kunden.append({
                "nr": row["kundennr"], "lat": float(row["lat"]), "lon": float(row["lon"]),
                "bedarf": max(1, min(4, int(float(row.get("bedarf") or 1)))),
            })

RUNDEN = max(k["bedarf"] for k in kunden)

# Fahrer: je Eintrag seine Tiefe (Zahl der Runden, die er fährt).
FAHRER_TIEFE = []
for tiefe, anzahl in enumerate(TIEFEN, start=1):
    FAHRER_TIEFE += [tiefe] * anzahl
FAHRER = len(FAHRER_TIEFE)

# Slots: nur die Runden, die der Fahrer laut seiner Tiefe fährt. Die Kaskade ist damit
# eingebaut – ein Fahrer der Tiefe 2 hat schlicht keinen Slot für Runde 3.
SLOTS = [(f, r) for f in range(FAHRER) for r in range(FAHRER_TIEFE[f])]
V = len(SLOTS)

print(f"{len(kunden)} Kunden · {sum(k['bedarf'] for k in kunden)} Belieferungen · "
      f"{RUNDEN} Runden")
print("Fahrer nach Tiefe: "
      + " · ".join(f"{n}× fährt {t} Runde(n)" for t, n in enumerate(TIEFEN, 1) if n))
print(f"→ {FAHRER} Fahrer, {V} Fahrzeug-Slots · Arbeitszeit je Tour: {ARBEITSZEIT // 3600} h")
for r in range(RUNDEN):
    kann = sum(1 for f in range(FAHRER) if FAHRER_TIEFE[f] > r)
    print(f"  Runde {r + 1} ({hm(STARTS[r])}): "
          f"{sum(1 for k in kunden if k['bedarf'] > r):3} Kunden · {kann} Fahrer verfügbar")

# Knoten: Depot + je Belieferung einer.
KNOTEN = [None] + [(k, r) for k in kunden for r in range(k["bedarf"])]
N = len(KNOTEN)
orte = [(config.DEPOT_LAT, config.DEPOT_LON)] + [(k["lat"], k["lon"]) for k in kunden]
ort_von = [0] + [1 + kunden.index(KNOTEN[i][0]) for i in range(1, N)]

dauer, dist, _ = osrm.table(orte)
TF = config.TIME_FACTOR

manager = pywrapcp.RoutingIndexManager(N, V, [0] * V, [0] * V)
routing = pywrapcp.RoutingModel(manager)


def transit(i_idx, j_idx):
    i, j = manager.IndexToNode(i_idx), manager.IndexToNode(j_idx)
    d = dauer[ort_von[i]][ort_von[j]]
    return (int(d * TF) if d is not None else 10 * 3600) + (HALT if i != 0 else 0)


t_cb = routing.RegisterTransitCallback(transit)
routing.SetArcCostEvaluatorOfAllVehicles(t_cb)
routing.AddDimension(t_cb, 6 * 3600, TAGESENDE, False, "Zeit")
zeit = routing.GetDimensionOrDie("Zeit")

for v, (f, r) in enumerate(SLOTS):
    # Rundenstart ist hart.
    zeit.CumulVar(routing.Start(v)).SetValue(STARTS[r])

    # DAS ZEITBUDGET: Wer danach noch eine Runde fährt, muss rechtzeitig zurück sein.
    # Eine Obergrenze auf dem EIGENEN End-Cumul – kein Bezug auf ein anderes Fahrzeug.
    if r + 1 < FAHRER_TIEFE[f]:
        spaetestens = STARTS[r + 1] - WECHSEL
        zeit.CumulVar(routing.End(v)).SetMax(spaetestens)

    # Der Arbeitstag begrenzt JEDE Tour: Ohne das fuhr einer 13 Stunden am Stück (93 Stopps).
    zeit.CumulVar(routing.End(v)).SetMax(min(
        int(zeit.CumulVar(routing.End(v)).Max()), STARTS[r] + ARBEITSZEIT))

    # Fixkosten: einmal je Fahrer, beim Slot der ersten Runde.
    routing.SetFixedCostOfVehicle(1_000_000 if r == 0 else 0, v)

# ┌─────────────────────────────────────────────────────────────────────────────────────────┐
# │ DIE KASKADE – UND WARUM SIE HIER AUSGESCHALTET IST (nachgemessen 13.07.2026)             │
# └─────────────────────────────────────────────────────────────────────────────────────────┘
#
# Die Kaskade sagt: „Wer Runde k fährt, fuhr auch Runde k-1." Sie war als Lösung des
# Geist-Fahrer-Problems gedacht (ein Fahrer der Tiefe 2 lässt seinen Runde-1-Slot leer, fängt
# erst um 09:30 an – und ist gratis, weil die Fixkosten am Runde-1-Slot hängen).
#
# Der Kommentar, der hier stand, behauptete: „Nur boolesche Variablen, keine Zeitbezüge
# zwischen Fahrzeugen: Das verkraftet die Startheuristik." DAS IST FALSCH, und es ist gemessen:
#
#     docker compose run --rm app python scripts/probe_budget.py 90 "5,4,4,2"
#     → KEINE LÖSUNG nach 2 s.
#
# ActiveVehicleVar(f, k) <= ActiveVehicleVar(f, k-1) verknüpft ZWEI FAHRZEUGE. Ob die
# Bedingung Zeiten koppelt oder nur Ja/Nein, ist der Startheuristik egal – sie ist ihr in
# BEIDEN Fällen unsichtbar. PARALLEL_CHEAPEST_INSERTION baut die Routen fahrzeugweise,
# verletzt die Bedingung, der Propagator verwirft alles. Bei 8 Kunden (probe_kaskade) fand die
# lokale Suche noch einen Weg drumherum; bei einigen hundert Knoten nicht mehr.
#
# Das Geist-Fahrer-Problem wird stattdessen dort gelöst, wo es hingehört: NICHT im Solver,
# sondern in der äußeren Schleife (common/vrp.py::fluss_suchen). Sie zählt die Fahrerzahl
# selbst auf – und ein Fahrer, der schon eingeteilt ist, bekommt dort Fixkosten 0, ein neuer
# einen ganzen Arbeitstag. Damit greift der Solver von selbst zum vorhandenen Fahrer.
#
# Zum Nachstellen: KASKADE=1 davorsetzen.
solver = routing.solver()
if os.environ.get("KASKADE"):
    for f in range(FAHRER):
        for r in range(1, FAHRER_TIEFE[f]):
            solver.Add(routing.ActiveVehicleVar(SLOTS.index((f, r)))
                       <= routing.ActiveVehicleVar(SLOTS.index((f, r - 1))))
    print("⚠ Kaskade AN – erwartet: keine Lösung (das ist der Befund, nicht ein Fehler).")

# Jede Belieferung gehört in ihre Runde.
for n in range(1, N):
    r = KNOTEN[n][1]
    idx = manager.NodeToIndex(n)
    for v, (f, rr) in enumerate(SLOTS):
        if rr != r:
            routing.VehicleVar(idx).RemoveValue(v)

p = pywrapcp.DefaultRoutingSearchParameters()
p.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
p.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
p.time_limit.FromSeconds(ZEITLIMIT)

print(f"\nLöse ({ZEITLIMIT} s) …")
t0 = time.time()
sol = routing.SolveWithParameters(p)
rechenzeit = time.time() - t0

if not sol:
    print(f"KEINE LÖSUNG nach {rechenzeit:.0f} s – die Tiefen-Verteilung passt nicht.")
    raise SystemExit(1)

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
        d = dist[ort_von[n]][ort_von[manager.IndexToNode(nxt)]]
        km += (d or 0) / 1000
        if n:
            stopps.append(KNOTEN[n][0]["nr"])
        idx = nxt
    touren.setdefault(f, []).append({"runde": r, "start": start,
                                     "ende": sol.Min(zeit.CumulVar(idx)),
                                     "stopps": stopps, "km": km})

stopps_ges = sum(len(x["stopps"]) for t in touren.values() for x in t)
print(f"\nLÖSUNG nach {rechenzeit:.0f} s")
print(f"FAHRER: {len(touren)} · Touren: {sum(len(t) for t in touren.values())} · "
      f"Stopps: {stopps_ges} von {N - 1} · "
      f"km: {sum(x['km'] for t in touren.values() for x in t):.0f}")
print()
for f in sorted(touren):
    for x in sorted(touren[f], key=lambda x: x["runde"]):
        d = x["ende"] - x["start"]
        print(f"  Fahrer {f:2} (Tiefe {FAHRER_TIEFE[f]}) · Runde {x['runde'] + 1}: "
              f"{hm(x['start'])}–{hm(x['ende'])} ({d // 3600}:{d % 3600 // 60:02d} h) "
              f"{len(x['stopps']):3} Stopps {x['km']:6.1f} km")

print("\n=== PRÜFUNG ===")
fehler = []
for f, ts in touren.items():
    for a, b in zip(sorted(ts, key=lambda x: x["runde"]), sorted(ts, key=lambda x: x["runde"])[1:]):
        if a["ende"] + WECHSEL > b["start"]:
            fehler.append(f"Fahrer {f}: nur {(b['start'] - a['ende']) // 60} min zwischen "
                          f"Runde {a['runde'] + 1} und {b['runde'] + 1}")
if stopps_ges != N - 1:
    fehler.append(f"{N - 1 - stopps_ges} Belieferung(en) fehlen")
for x in fehler:
    print("  ✗", x)
print("  alles sauber – Modell trägt im Vollausbau" if not fehler else f"  {len(fehler)} Problem(e)")
