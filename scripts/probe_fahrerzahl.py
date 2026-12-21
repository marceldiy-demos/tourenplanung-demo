#!/usr/bin/env python3
"""Vorabprobe 2: Wie minimiert man die Zahl der FAHRER (nicht der Fahrzeug-Slots)?

Die erste Probe (`probe_multitrip.py`) hat gezeigt: Die Verkettung trägt. Sie hat aber auch
einen Denkfehler aufgedeckt – Fixkosten nur auf den Runde-1-Slots zu legen, macht einen Fahrer
GRATIS, der erst in Runde 2 anfängt. Der Solver holte dann lieber einen zweiten Mann, statt
Runde 1 in kurze Touren zu teilen. Genau das Gegenteil des Ziels.

Ein Fahrer kostet, sobald er IRGENDEINE Runde fährt. In OR-Tools lässt sich das nicht direkt
als Kostenterm ausdrücken (die Zielfunktion des RoutingModel ist Bogenkosten + Fixkosten je
Fahrzeug). Deshalb hier der bewährte Weg:

    fahrer_aktiv[f] = Max über seine Slots (fährt er in irgendeiner Runde?)
    Nebenbedingung:  Summe(fahrer_aktiv) <= K
    → K von der Untergrenze aus hochzählen, bis es lösbar ist.

Das minimiert die Fahrerzahl EXAKT (nicht heuristisch) und lässt die Zielfunktion frei für die
Fahrzeit. Zusätzlich prüfen wir: Teilt der Solver Runde 1 jetzt WIRKLICH in kurze Touren, damit
jemand rechtzeitig für Runde 2 zurück ist?

    docker compose run --rm app python scripts/probe_fahrerzahl.py
"""
from ortools.constraint_solver import pywrapcp, routing_enums_pb2

KUNDEN = {1: 2, 2: 2, 3: 2, 4: 1, 5: 1, 6: 1, 7: 1, 8: 1}   # kunde -> bedarf
ORT = {k: k for k in KUNDEN}
FAHRZEIT_PRO_ABSCHNITT = 1080        # 18 min – bewusst so lang, dass eine Sammeltour zu spät zurückkäme
HALT, WECHSEL = 180, 900
R_START = [6 * 3600 + 1800, 9 * 3600 + 1800]                 # 06:30 / 09:30
FAHRER_MAX = 4

KNOTEN = [(0, 0)] + [(k, r) for k, b in sorted(KUNDEN.items()) for r in range(b)]
N = len(KNOTEN)
SLOTS = [(f, r) for r in (0, 1) for f in range(FAHRER_MAX)]
V = len(SLOTS)


def hm(s):
    return f"{int(s) // 3600:02d}:{int(s) % 3600 // 60:02d}"


def loese(max_fahrer: int, sekunden: int = 10):
    manager = pywrapcp.RoutingIndexManager(N, V, [0] * V, [0] * V)
    routing = pywrapcp.RoutingModel(manager)

    def transit(i_idx, j_idx):
        i, j = manager.IndexToNode(i_idx), manager.IndexToNode(j_idx)
        a, b = ORT.get(KNOTEN[i][0], 0), ORT.get(KNOTEN[j][0], 0)
        return abs(a - b) * FAHRZEIT_PRO_ABSCHNITT + (HALT if i != 0 else 0)

    t = routing.RegisterTransitCallback(transit)
    routing.SetArcCostEvaluatorOfAllVehicles(t)
    routing.AddDimension(t, 8 * 3600, 22 * 3600, False, "Zeit")
    zeit = routing.GetDimensionOrDie("Zeit")
    solver = routing.solver()

    # 1) Rundenstart ist hart.
    for v, (f, r) in enumerate(SLOTS):
        zeit.CumulVar(routing.Start(v)).SetValue(R_START[r])

    # 2) Jede Belieferung in ihre Runde.
    for n in range(1, N):
        _, r = KNOTEN[n]
        idx = manager.NodeToIndex(n)
        for v, (f, rr) in enumerate(SLOTS):
            if rr != r:
                routing.VehicleVar(idx).RemoveValue(v)

    # 3) Verkettung: Wer Runde 2 fährt, muss aus Runde 1 zurück sein.
    for f in range(FAHRER_MAX):
        v1, v2 = SLOTS.index((f, 0)), SLOTS.index((f, 1))
        aktiv2 = routing.ActiveVehicleVar(v2)
        solver.Add(aktiv2 * (zeit.CumulVar(routing.End(v1)) + WECHSEL)
                   <= aktiv2 * zeit.CumulVar(routing.Start(v2)))

    # 4) DIE FAHRERZAHL: Ein Fahrer zählt, sobald er IRGENDEINE Runde fährt.
    #    Genau hier lag der Denkfehler der ersten Probe.
    fahrer_aktiv = []
    for f in range(FAHRER_MAX):
        slots = [routing.ActiveVehicleVar(SLOTS.index((f, r))) for r in (0, 1)]
        fahrer_aktiv.append(solver.Max(slots).Var())
    solver.Add(solver.Sum(fahrer_aktiv) <= max_fahrer)

    # 5) Symmetrie brechen: Fahrer 0 vor Fahrer 1 einsetzen (sonst sucht der Solver
    #    gleichwertige Permutationen ab).
    for f in range(FAHRER_MAX - 1):
        solver.Add(fahrer_aktiv[f] >= fahrer_aktiv[f + 1])

    p = pywrapcp.DefaultRoutingSearchParameters()
    p.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
    p.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    p.time_limit.FromSeconds(sekunden)
    sol = routing.SolveWithParameters(p)
    return routing, manager, zeit, sol


print(f"{len(KUNDEN)} Kunden ({sum(KUNDEN.values())} Belieferungen) · Runde 1: alle · "
      f"Runde 2: {sum(1 for b in KUNDEN.values() if b >= 2)} Kunden")
print(f"Fahrzeit so gewählt, dass EINE Sammeltour durch Runde 1 erst gegen 11:40 zurück wäre –")
print(f"zu spät für den Start von Runde 2 um 09:30. Der Solver MUSS also aufteilen.")
print()

for k in range(1, FAHRER_MAX + 1):
    routing, manager, zeit, sol = loese(k)
    if not sol:
        print(f"K = {k} Fahrer: KEINE LÖSUNG")
        continue
    print(f"K = {k} Fahrer: LÖSUNG (Zielwert {sol.ObjectiveValue()})")
    for v, (f, r) in enumerate(SLOTS):
        idx = routing.Start(v)
        if routing.IsEnd(sol.Value(routing.NextVar(idx))):
            continue
        stopps = []
        start = sol.Min(zeit.CumulVar(idx))
        while not routing.IsEnd(idx):
            n = manager.IndexToNode(idx)
            if n != 0:
                stopps.append(f"K{KNOTEN[n][0]}")
            idx = sol.Value(routing.NextVar(idx))
        ende = sol.Min(zeit.CumulVar(idx))
        print(f"    Fahrer {f} · Runde {r + 1}: {hm(start)}–{hm(ende)}  {' '.join(stopps)}")
    print()
    break     # die erste lösbare Fahrerzahl ist die kleinste
