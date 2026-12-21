#!/usr/bin/env python3
"""Vorabprobe: Trägt OR-Tools die Fahrer-Verkettung? (8 Kunden, Sekunden statt 7 Minuten)

Der geplante Umbau steht und fällt mit drei Behauptungen. Sie werden hier EINZELN geprüft,
bevor jemand Stunden in den echten Solver steckt:

  A) Ein Fahrzeug kann eine FESTE Startzeit bekommen (Rundenstart 06:30 / 09:30 / …).
  B) Zwischen zwei Fahrzeugen lässt sich eine Bedingung setzen:
         Ende(Fahrer f, Runde k) + Beladezeit  ≤  Start(Fahrer f, Runde k+1)
     Das ist die eigentliche Kernfrage – OR-Tools-Fahrzeuge sind normalerweise unabhängig.
  C) Die Fixkosten eines FAHRERS dürfen nur EINMAL zählen, auch wenn er zwei Runden fährt.

Modell: 1 Depot, 8 Kunden. Kunden 1–8 in Runde 1, Kunden 1–3 auch in Runde 2 (bedarf ≥ 2).
Zwei Fahrer, also vier Fahrzeug-Slots: (F1,R1) (F2,R1) (F1,R2) (F2,R2).

    docker compose run --rm app python scripts/probe_multitrip.py
"""
from ortools.constraint_solver import pywrapcp, routing_enums_pb2

# --- Kunden (Stammdaten-Sicht): 8 Kunden auf einer gedachten Linie, mit BEDARF ------------
# bedarf = wie oft der Kunde pro Tag beliefert wird. Kunde 1–3 zweimal, der Rest einmal.
KUNDEN = {1: 2, 2: 2, 3: 2, 4: 1, 5: 1, 6: 1, 7: 1, 8: 1}
ORT = {k: k for k in KUNDEN}      # Position auf der Linie (Depot = 0)

# --- Knoten (Solver-Sicht): JEDE Belieferung ein eigener Knoten ---------------------------
# DAS ist der Kern: Ein Kunde mit bedarf 2 muss ZWEIMAL angefahren werden – einmal in Runde 1,
# einmal in Runde 2. Mit nur einem Knoten je Kunde „erledigt“ ihn der Solver in Runde 1, und
# Runde 2 bleibt leer (genau das passierte im ersten Versuch dieser Probe).
# Die Stammdaten bleiben trotzdem bei einer Zeile je Kunde – expandiert wird im Modell.
KNOTEN = [(0, 0)]                                  # (kunde, runde); 0 = Depot
for k, b in sorted(KUNDEN.items()):
    for r in range(b):                             # Runde 0..b-1 → Kunde mit bedarf 2: R1+R2
        KNOTEN.append((k, r))
N = len(KNOTEN)

HALT = 180                       # 3 min je Kunde
WECHSEL = 900                    # 15 min Beladezeit zwischen zwei Runden
R1_START, R2_START = 6 * 3600 + 1800, 9 * 3600 + 1800     # 06:30 / 09:30

FAHRER = 2
SLOTS = [(f, r) for r in (0, 1) for f in range(FAHRER)]   # (Fahrer, Runde)
V = len(SLOTS)

print(f"Kunden: {len(KUNDEN)} (Bedarf {dict(sorted(KUNDEN.items()))})")
print(f"Knoten im Modell: {N - 1} Belieferungen + Depot")
print(f"Fahrzeug-Slots: {V} = {FAHRER} Fahrer × 2 Runden")
print()

manager = pywrapcp.RoutingIndexManager(N, V, [0] * V, [0] * V)
routing = pywrapcp.RoutingModel(manager)


def transit(from_index, to_index):
    i, j = manager.IndexToNode(from_index), manager.IndexToNode(to_index)
    a = ORT.get(KNOTEN[i][0], 0)
    b = ORT.get(KNOTEN[j][0], 0)
    return abs(a - b) * 360 + (HALT if i != 0 else 0)


t_idx = routing.RegisterTransitCallback(transit)
routing.SetArcCostEvaluatorOfAllVehicles(t_idx)

# Zeitdimension: Horizont bis 20:00, Wartezeit erlaubt (slack), Start NICHT bei 0 fixieren.
routing.AddDimension(t_idx, 6 * 3600, 20 * 3600, False, "Zeit")
zeit = routing.GetDimensionOrDie("Zeit")
solver = routing.solver()

print("=== A) Feste Startzeit je Runde ===")
for v, (f, r) in enumerate(SLOTS):
    start = R1_START if r == 0 else R2_START
    zeit.CumulVar(routing.Start(v)).SetValue(start)
    print(f"  Slot {v} (Fahrer {f}, Runde {r + 1}): Start fixiert auf "
          f"{start // 3600:02d}:{start % 3600 // 60:02d}")

print()
print("=== B) Verkettung: Ende(F,R1) + 15 min <= Start(F,R2) ===")
# Ein Fahrer, der in Runde 2 fährt, MUSS aus Runde 1 zurück sein.
for f in range(FAHRER):
    v1 = SLOTS.index((f, 0))
    v2 = SLOTS.index((f, 1))
    ende_r1 = zeit.CumulVar(routing.End(v1))
    start_r2 = zeit.CumulVar(routing.Start(v2))
    # „Wenn Fahrer f in Runde 2 fährt, muss er rechtzeitig zurück sein.“
    # Fährt er sie nicht, ist die Route leer – dann darf die Bedingung nicht beißen.
    faehrt_r2 = routing.ActiveVehicleVar(v2)
    solver.Add(faehrt_r2 * (ende_r1 + WECHSEL) <= faehrt_r2 * start_r2)
    print(f"  Fahrer {f}: Ende(Runde 1) + {WECHSEL // 60} min <= Start(Runde 2)  [gesetzt]")

print()
print("=== C) Fixkosten nur EINMAL je Fahrer ===")
# Der Slot der ersten Runde trägt die Fahrerkosten; die zweite Runde ist dann gratis.
for v, (f, r) in enumerate(SLOTS):
    routing.SetFixedCostOfVehicle(100000 if r == 0 else 0, v)
print("  Runde-1-Slots kosten 100000, Runde-2-Slots 0 → ein Fahrer wird nur einmal bezahlt")

print()
print("=== Jede Belieferung gehört in IHRE Runde ===")
# Knoten (Kunde k, Runde r) darf nur von einem Slot gefahren werden, der in Runde r fährt.
for n in range(1, N):
    k, r = KNOTEN[n]
    erlaubte_slots = [v for v, (f, rr) in enumerate(SLOTS) if rr == r]
    idx = manager.NodeToIndex(n)
    for v in range(V):
        if v not in erlaubte_slots:
            routing.VehicleVar(idx).RemoveValue(v)
for r in (0, 1):
    kn = [KNOTEN[n][0] for n in range(1, N) if KNOTEN[n][1] == r]
    print(f"  Runde {r + 1}: Kunden {kn}")

params = pywrapcp.DefaultRoutingSearchParameters()
params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
params.time_limit.FromSeconds(10)

print()
print("=== Lösen (10 s) ===")
sol = routing.SolveWithParameters(params)
if not sol:
    print("KEINE LÖSUNG – die Constraints sind so nicht haltbar.")
    raise SystemExit(1)


def hm(s):
    return f"{int(s) // 3600:02d}:{int(s) % 3600 // 60:02d}"


for v, (f, r) in enumerate(SLOTS):
    idx = routing.Start(v)
    if routing.IsEnd(sol.Value(routing.NextVar(idx))):
        print(f"  Fahrer {f}, Runde {r + 1}: fährt nicht")
        continue
    stopps, start = [], sol.Min(zeit.CumulVar(idx))
    while not routing.IsEnd(idx):
        n = manager.IndexToNode(idx)
        if n != 0:
            stopps.append(f"K{KNOTEN[n][0]}@{hm(sol.Min(zeit.CumulVar(idx)))}")
        idx = sol.Value(routing.NextVar(idx))
    ende = sol.Min(zeit.CumulVar(idx))
    print(f"  Fahrer {f}, Runde {r + 1}: {hm(start)} → {hm(ende)}  {' '.join(stopps)}")

print()
print("=== PRÜFUNG DER VERKETTUNG ===")
ok = True
for f in range(FAHRER):
    v1, v2 = SLOTS.index((f, 0)), SLOTS.index((f, 1))
    ende1 = sol.Min(zeit.CumulVar(routing.End(v1)))
    faehrt2 = not routing.IsEnd(sol.Value(routing.NextVar(routing.Start(v2))))
    if faehrt2:
        start2 = sol.Min(zeit.CumulVar(routing.Start(v2)))
        halt = ende1 + WECHSEL <= start2
        ok = ok and halt
        print(f"  Fahrer {f}: zurück {hm(ende1)} + 15 min = {hm(ende1 + WECHSEL)} "
              f"<= Start Runde 2 {hm(start2)} → {'OK' if halt else 'VERLETZT!'}")
    else:
        print(f"  Fahrer {f}: fährt Runde 2 nicht (zurück {hm(ende1)})")

print()
print("ERGEBNIS:", "Die Verkettung TRÄGT." if ok else "Die Verkettung wird VERLETZT.")
