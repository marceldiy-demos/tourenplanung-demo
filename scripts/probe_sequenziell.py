#!/usr/bin/env python3
"""Probe: Was, wenn die Runden SEQUENZIELL sind?

Neue Aussage vom Betrieb (13.07.2026, abends, telefonisch): **Alle Kunden einer Runde müssen
beliefert sein, bevor die nächste Runde beginnt.** Runde 2 startet also nicht um 09:30, weil
das eine schöne Uhrzeit ist, sondern dann, wenn der letzte Wagen aus Runde 1 zurück und neu
beladen ist.

Das ändert alles:
  * Die Runden ÜBERLAPPEN NICHT → jeder Fahrer kann jede Runde fahren. Kein Fahrerfluss,
    keine Weiterfahrer/Abschließer, keine Deadline-Arithmetik.
  * Die Rundenstarts sind keine EINGABE mehr, sondern ein ERGEBNIS.
  * Was zählt, ist die MAKESPAN einer Runde: wann ist der LETZTE Wagen zurück? Denn der
    bestimmt, wann die nächste Runde losfahren darf. Alle Touren einer Runde sollten deshalb
    GLEICH LANG sein – ein Wagen, der 9 h fährt, während drei andere um 09:00 zurück sind,
    hält den ganzen Betrieb auf.

Diese Probe misst genau das: Wie lange dauert jede Runde, wenn man sie mit k Wagen fährt und
die Makespan minimiert? Und wie lang wird der Tag dadurch?

    docker compose run --rm app python scripts/probe_sequenziell.py [wagen...]
    z. B.  ... probe_sequenziell.py 8 10 12 15
"""
import sys
import time

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

sys.path.insert(0, "/app")
import config                                    # noqa: E402
from common import db, dbmodel, model            # noqa: E402

WAGEN_LISTE = [int(x) for x in sys.argv[1:]] or [8, 10, 12, 15]
ZEITLIMIT = 40          # je Runde und Variante


def hm(s):
    s = int(s)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}"


def dauer(s):
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02d} h"


conn = db.connect()
m = dbmodel.build_matrix_dict(conn)
conn.close()
p = model.load_from_matrix(m, False, False)
HALT, TF = p.haltezeit, p.time_factor
WECHSEL = p.wechselzeit
TAGSTART = p.start_der_runde(1)          # 06:30 – der einzige Wert, der Eingabe bleibt


def loese_runde(knoten, n_wagen, start_sek, limit=ZEITLIMIT):
    """Eine Runde mit n_wagen fahren, MAKESPAN minimieren (nicht die Kilometer).

    Der Hebel ist SetGlobalSpanCostCoefficient: Er bestraft die Spanne über ALLE Fahrzeuge –
    also genau die Zeit vom ersten Losfahren bis zum letzten Zurückkommen. Damit baut der
    Solver von selbst GLEICH LANGE Touren, statt zwei Zwerge und zwei Monster.
    """
    depot = p.nodes[0]
    nodes = [depot] + list(knoten)
    n = len(nodes)
    mgr = pywrapcp.RoutingIndexManager(n, n_wagen, 0)
    r = pywrapcp.RoutingModel(mgr)

    def fahrt(i, j):
        a, b = nodes[mgr.IndexToNode(i)], nodes[mgr.IndexToNode(j)]
        return round(p.travel_raw(a.key, b.key) * TF)

    def zeit(i, j):
        a = nodes[mgr.IndexToNode(i)]
        return fahrt(i, j) + (0 if a.typ == "depot" else HALT)

    kosten = r.RegisterTransitCallback(fahrt)
    r.SetArcCostEvaluatorOfAllVehicles(kosten)
    zeit_idx = r.RegisterTransitCallback(zeit)
    r.AddDimension(zeit_idx, 0, 30 * 3600, False, "Zeit")
    dim = r.GetDimensionOrDie("Zeit")
    for v in range(n_wagen):
        dim.CumulVar(r.Start(v)).SetValue(start_sek)

    # DAS IST DER GANZE TRICK: Die Spanne über alle Fahrzeuge bestrafen → der letzte Wagen
    # kommt so früh wie möglich zurück, und die Touren werden von selbst gleich lang.
    dim.SetGlobalSpanCostCoefficient(1000)

    ps = pywrapcp.DefaultRoutingSearchParameters()
    ps.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
    ps.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    ps.time_limit.FromSeconds(limit)
    sol = r.SolveWithParameters(ps)
    if not sol:
        return None

    touren = []
    for v in range(n_wagen):
        idx = r.Start(v)
        if r.IsEnd(sol.Value(r.NextVar(idx))):
            continue
        stopps, km = 0, 0.0
        while not r.IsEnd(idx):
            nx = sol.Value(r.NextVar(idx))
            a = nodes[mgr.IndexToNode(idx)]
            b = nodes[mgr.IndexToNode(nx)]
            km += (p.distance(a.key, b.key) or 0) / 1000
            if a.typ != "depot":
                stopps += 1
            idx = nx
        touren.append({"ende": sol.Min(dim.CumulVar(idx)), "stopps": stopps, "km": km})
    if not touren:
        return None
    return {
        "touren": touren,
        "makespan": max(t["ende"] for t in touren),
        "frueheste": min(t["ende"] for t in touren),
        "km": sum(t["km"] for t in touren),
        "wagen": len(touren),
    }


runden = p.runden()
print(f"{sum(1 for n in p.nodes if n.typ == 'kunde')} Belieferungen · "
      f"Beladezeit {WECHSEL // 60} min · Tagesstart {hm(TAGSTART)}")
print(f"Kunden je Runde: " + " · ".join(
    f"R{r}={len(p.knoten_der_runde(r))}" for r in runden))
print()

for n_wagen in WAGEN_LISTE:
    print("=" * 78)
    print(f"MIT {n_wagen} WAGEN  (= {n_wagen} Fahrer, denn jeder fährt jede Runde)")
    print("=" * 78)
    t0 = time.time()
    uhr = TAGSTART
    tag_km = 0.0
    ok = True
    for r in runden:
        erg = loese_runde(p.knoten_der_runde(r), n_wagen, uhr)
        if erg is None:
            print(f"  Runde {r}: KEINE LÖSUNG")
            ok = False
            break
        spread = erg["makespan"] - erg["frueheste"]
        print(f"  Runde {r}: {hm(uhr)} → {hm(erg['makespan'])}  "
              f"({dauer(erg['makespan'] - uhr):>7})  "
              f"{erg['wagen']:2} Wagen · {len(p.knoten_der_runde(r)):3} Stopps · "
              f"{erg['km']:6.0f} km   "
              f"[schnellster Wagen zurück {hm(erg['frueheste'])}, "
              f"Streuung {dauer(spread)}]")
        tag_km += erg["km"]
        uhr = erg["makespan"] + WECHSEL          # neu beladen, dann nächste Runde
    if not ok:
        continue
    tag = uhr - WECHSEL - TAGSTART
    print(f"  {'':9}{'─' * 62}")
    print(f"  TAG: {hm(TAGSTART)} → {hm(uhr - WECHSEL)}  =  {dauer(tag)}   ·   {tag_km:.0f} km"
          f"   ({time.time() - t0:.0f} s gerechnet)")
    grenze = p.arbeitszeit
    if tag > grenze:
        print(f"  ⚠ ÜBER der Arbeitszeit von {dauer(grenze)} – so ist der Tag NICHT fahrbar.")
    else:
        print(f"  ✓ passt in die Arbeitszeit von {dauer(grenze)} "
              f"(noch {dauer(grenze - tag)} übrig).")
    print()
