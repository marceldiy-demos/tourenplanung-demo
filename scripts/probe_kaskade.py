#!/usr/bin/env python3
"""Vorabprobe 3: Die Kaskade – und damit die saubere Minimierung der FAHRERzahl.

Vorgeschichte (zwei Proben, zwei Lehren):
  1. `probe_multitrip.py`: Die Verkettung (Ende Runde 1 + Beladezeit <= Start Runde 2) trägt.
     ABER: Fixkosten nur auf den Runde-1-Slots machen einen Fahrer GRATIS, der erst in Runde 2
     anfängt – der Solver holte lieber einen zweiten Mann, statt Runde 1 kurz zu halten.
  2. `probe_fahrerzahl.py`: Eine harte Obergrenze („höchstens K Fahrer“) über
     Sum(Max(ActiveVehicleVar)) <= K führt dazu, dass der Solver KEINE Startlösung mehr findet
     (K=2 unlösbar, obwohl die K=3-Lösung selbst nur 2 Fahrer benutzt). Sackgasse.

DIE LÖSUNG steckt in der Aussage des Betriebsleiters: „Tour 2 kann erst starten, wenn genügend
Fahrer von Tour 1 zurück sind.“ Also fährt jeder Runde-2-Fahrer vorher Runde 1. Als Kaskade:

    Fahrer f fährt Runde k  ⟹  Fahrer f fährt auch Runde k-1
    ActiveVehicleVar(f, k) <= ActiveVehicleVar(f, k-1)

Damit ist der Runde-1-Slot die Eintrittskarte: Wer irgendetwas fährt, fährt Runde 1. Die
Fixkosten dort sind also EXAKT die Fahrerkosten – einmal je Mensch, egal wie viele Runden er
danach noch dreht. Die Zielfunktion des RoutingModel minimiert damit direkt die Fahrerzahl,
ohne eine einzige Zusatzvariable.

Der Härtetest: Die Fahrzeiten sind so gewählt, dass EINE Sammeltour durch Runde 1 erst gegen
11:40 zurück wäre – viel zu spät für Runde 2 (09:30). Ein Fahrer allein kann es also nicht.
Erwartung: Der Solver TEILT Runde 1 in kurze Touren, damit jemand rechtzeitig zurück ist.
Genau das ist die Optimierungsaufgabe, die der Betrieb lösen will.

    docker compose run --rm app python scripts/probe_kaskade.py
"""
from ortools.constraint_solver import pywrapcp, routing_enums_pb2

KUNDEN = {1: 2, 2: 2, 3: 2, 4: 1, 5: 1, 6: 1, 7: 1, 8: 1}     # kunde -> bedarf
ORT = {k: k for k in KUNDEN}
FAHRZEIT = 1080                      # 18 min je Abschnitt (bewusst lang)
HALT, WECHSEL = 180, 900
R_START = [6 * 3600 + 1800, 9 * 3600 + 1800]                   # 06:30 / 09:30
RUNDEN = 2
FAHRER = 4                           # Obergrenze der verfügbaren Leute
FAHRER_FIXKOSTEN = 1_000_000         # ein Fahrer ist teuer – Fahrzeit ist Kleingeld dagegen

KNOTEN = [(0, 0)] + [(k, r) for k, b in sorted(KUNDEN.items()) for r in range(b)]
N = len(KNOTEN)
SLOTS = [(f, r) for r in range(RUNDEN) for f in range(FAHRER)]
V = len(SLOTS)


def hm(s):
    return f"{int(s) // 3600:02d}:{int(s) % 3600 // 60:02d}"


manager = pywrapcp.RoutingIndexManager(N, V, [0] * V, [0] * V)
routing = pywrapcp.RoutingModel(manager)


def transit(i_idx, j_idx):
    i, j = manager.IndexToNode(i_idx), manager.IndexToNode(j_idx)
    a, b = ORT.get(KNOTEN[i][0], 0), ORT.get(KNOTEN[j][0], 0)
    return abs(a - b) * FAHRZEIT + (HALT if i != 0 else 0)


t = routing.RegisterTransitCallback(transit)
routing.SetArcCostEvaluatorOfAllVehicles(t)
routing.AddDimension(t, 8 * 3600, 22 * 3600, False, "Zeit")
zeit = routing.GetDimensionOrDie("Zeit")
solver = routing.solver()

# 1) Rundenstart ist hart.
for v, (f, r) in enumerate(SLOTS):
    zeit.CumulVar(routing.Start(v)).SetValue(R_START[r])

# 2) Jede Belieferung gehört in ihre Runde.
for n in range(1, N):
    _, r = KNOTEN[n]
    idx = manager.NodeToIndex(n)
    for v, (f, rr) in enumerate(SLOTS):
        if rr != r:
            routing.VehicleVar(idx).RemoveValue(v)

# 3) Verkettung: Wer Runde k fährt, muss aus Runde k-1 zurück sein (inkl. Beladezeit).
for f in range(FAHRER):
    for r in range(1, RUNDEN):
        v_vor, v_jetzt = SLOTS.index((f, r - 1)), SLOTS.index((f, r))
        aktiv = routing.ActiveVehicleVar(v_jetzt)
        solver.Add(aktiv * (zeit.CumulVar(routing.End(v_vor)) + WECHSEL)
                   <= aktiv * zeit.CumulVar(routing.Start(v_jetzt)))

# 4) DIE KASKADE: Wer Runde k fährt, fährt auch Runde k-1. Damit ist der Runde-1-Slot die
#    Eintrittskarte – und seine Fixkosten sind die Fahrerkosten.
for f in range(FAHRER):
    for r in range(1, RUNDEN):
        solver.Add(routing.ActiveVehicleVar(SLOTS.index((f, r)))
                   <= routing.ActiveVehicleVar(SLOTS.index((f, r - 1))))

# 5) Fixkosten NUR auf Runde 1 = genau einmal je eingesetztem Fahrer.
for v, (f, r) in enumerate(SLOTS):
    routing.SetFixedCostOfVehicle(FAHRER_FIXKOSTEN if r == 0 else 0, v)

# 6) Symmetrie brechen (Fahrer sind austauschbar).
for f in range(FAHRER - 1):
    solver.Add(routing.ActiveVehicleVar(SLOTS.index((f, 0)))
               >= routing.ActiveVehicleVar(SLOTS.index((f + 1, 0))))

p = pywrapcp.DefaultRoutingSearchParameters()
p.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
p.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
p.time_limit.FromSeconds(30)

print(f"{len(KUNDEN)} Kunden ({sum(KUNDEN.values())} Belieferungen) · "
      f"Runde 1: alle · Runde 2: {sum(1 for b in KUNDEN.values() if b >= 2)}")
print(f"Eine Sammeltour durch Runde 1 wäre erst ~11:40 zurück – zu spät für Runde 2 (09:30).")
print(f"Erwartung: Der Solver teilt Runde 1 auf, damit jemand rechtzeitig zurück ist.")
print()

sol = routing.SolveWithParameters(p)
if not sol:
    print("KEINE LÖSUNG.")
    raise SystemExit(1)

fahrer_touren = {}
for v, (f, r) in enumerate(SLOTS):
    idx = routing.Start(v)
    if routing.IsEnd(sol.Value(routing.NextVar(idx))):
        continue
    stopps, start = [], sol.Min(zeit.CumulVar(idx))
    while not routing.IsEnd(idx):
        n = manager.IndexToNode(idx)
        if n != 0:
            stopps.append(f"K{KNOTEN[n][0]}")
        idx = sol.Value(routing.NextVar(idx))
    ende = sol.Min(zeit.CumulVar(idx))
    fahrer_touren.setdefault(f, []).append((r, start, ende, stopps))

print(f"LÖSUNG: {len(fahrer_touren)} Fahrer (Zielwert {sol.ObjectiveValue()})")
for f in sorted(fahrer_touren):
    for r, start, ende, stopps in sorted(fahrer_touren[f]):
        print(f"  Fahrer {f} · Runde {r + 1}: {hm(start)}–{hm(ende)}  ({len(stopps)} Stopps) "
              f"{' '.join(stopps)}")

print()
print("=== PRÜFUNG ===")
ok = True
for f, touren in fahrer_touren.items():
    touren = sorted(touren)
    for (r1, s1, e1, _), (r2, s2, e2, _) in zip(touren, touren[1:]):
        haelt = e1 + WECHSEL <= s2
        ok = ok and haelt
        print(f"  Fahrer {f}: Runde {r1 + 1} endet {hm(e1)}, +{WECHSEL // 60} min = "
              f"{hm(e1 + WECHSEL)} <= Runde {r2 + 1} startet {hm(s2)} → "
              f"{'OK' if haelt else 'VERLETZT'}")
r2_fahrer = {f for f, t in fahrer_touren.items() if any(r == 1 for r, *_ in t)}
r1_fahrer = {f for f, t in fahrer_touren.items() if any(r == 0 for r, *_ in t)}
print(f"  Runde-2-Fahrer {sorted(r2_fahrer)} ⊆ Runde-1-Fahrer {sorted(r1_fahrer)}: "
      f"{'OK (Kaskade hält)' if r2_fahrer <= r1_fahrer else 'VERLETZT'}")
print()
print("ERGEBNIS:", "Modell trägt." if ok and r2_fahrer <= r1_fahrer else "Modell verletzt Bedingungen.")
