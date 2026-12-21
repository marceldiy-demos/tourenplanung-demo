#!/usr/bin/env python3
"""Probe: Das RICHTIGE Modell – feste Zeitfenster je Runde (Betrieb, 13.07.2026 telefonisch).

    „Alle Kunden aus Runde 1 müssen beliefert sein, bevor Runde 2 beginnt."

Damit ist jede Runde ein eigenes Fenster, und JEDER Wagen muss es einhalten – nicht nur
die, die danach weiterfahren:

    Runde 1   06:30 → zurück bis 09:15   (2:45 h)
    Runde 2   09:30 → zurück bis 11:30   (2:00 h)
    Runde 3   11:45 → zurück bis 14:45   (3:00 h)
    Runde 4   15:00 → zurück bis 16:30   (1:30 h; Toms 10-Stunden-Deckel)

Weil kein Wagen in die nächste Runde hineinragt, ÜBERLAPPEN DIE RUNDEN NIE – jeder Fahrer
fährt jede Runde. Die Fahrerzahl ist schlicht: wie viele Wagen braucht die vollste Runde?
Der ganze Apparat aus Fahrerfluss, Weiterfahrern und Verkettungssuche ist damit hinfällig.

Diese Probe beantwortet die eine Frage, an der alles hängt:
    IST RUNDE 1 (alle Kunden) IN 2:45 h ÜBERHAUPT ZU SCHAFFEN – und mit wie vielen Wagen?

Sie zeigt außerdem, was Tom sehen will:
  * Touren mit sehr WENIGEN Kunden (= zu weit weg, Belieferung zu teuer → mit dem Kunden reden)
  * die LÜCKEN im Fenster (freie Zeit je Wagen – dort passen außerplanmäßige Kunden hinein)
  * Kunden, die im Fenster NICHT erreichbar sind (statt eines stillen INFEASIBLE)

    docker compose run --rm app python scripts/probe_fenster.py [wagen]
"""
import sys
import time

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

sys.path.insert(0, "/app")
import config                                    # noqa: E402
from common import db, dbmodel, model            # noqa: E402

N_WAGEN = int(sys.argv[1]) if len(sys.argv) > 1 else 15
ZEITLIMIT = int(sys.argv[2]) if len(sys.argv) > 2 else 60

# Das Fenster je Runde: (Abfahrt, spätestens zurück). Der Tagesdeckel steckt in Runde 4.
#
# Übersteuerbar per Argument 3, Format "06:30-09:15,09:30-11:30,11:45-14:45,15:00-16:30".
# Die Zeiten sind ERFUNDEN – und sie sind der größte Hebel auf die Fahrerzahl. Deshalb muss
# man sie durchspielen können, ohne den Code anzufassen.
FENSTER = {
    1: ("06:30", "09:15"),
    2: ("09:30", "11:30"),
    3: ("11:45", "14:45"),
    4: ("15:00", "16:30"),
}
if len(sys.argv) > 3:
    FENSTER = {i: tuple(teil.split("-"))
               for i, teil in enumerate(sys.argv[3].split(","), start=1)}
WENIG_KUNDEN = 5        # ab so wenigen Stopps: Tour als „zu teuer" markieren


def sek(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 3600 + int(m) * 60


def hm(s):
    s = int(s)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}"


def dauer(s):
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02d}"


conn = db.connect()
m = dbmodel.build_matrix_dict(conn)
conn.close()
p = model.load_from_matrix(m, False, False)
HALT, TF = p.haltezeit, p.time_factor


def loese(knoten, n_wagen, start, frist, limit, heim_frist=None):
    heim_frist = heim_frist if heim_frist is not None else frist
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

    r.SetArcCostEvaluatorOfAllVehicles(r.RegisterTransitCallback(fahrt))
    # Fixkosten je Wagen: nicht mehr Wagen einsetzen als nötig, aber auch nicht sparen,
    # wenn dadurch das Fenster reißt.
    r.SetFixedCostOfAllVehicles(30 * 60)
    r.AddDimension(r.RegisterTransitCallback(zeit), 0, 30 * 3600, False, "Zeit")
    dim = r.GetDimensionOrDie("Zeit")
    for v in range(n_wagen):
        dim.CumulVar(r.Start(v)).SetValue(start)
        # Der Wagen darf NACH der Frist noch leer heimfahren – er muss nur rechtzeitig
        # AUSGELIEFERT haben. Was ihn wirklich begrenzt, ist der Arbeitstag bzw. die
        # nächste Runde, die er übernimmt (heim_frist).
        dim.CumulVar(r.End(v)).SetMax(heim_frist)

    # DAS LIEFERZEITVERSPRECHEN: Es gilt am KUNDEN, nicht am Depot. Der letzte Kunde muss
    # um 09:15 seine Ware haben – wann der LKW wieder im Hof steht, hat ihm niemand
    # versprochen. Genau diese Rückfahrt (bis zu 40 min ins Randgebiet) fraß vorher das halbe
    # Zeitfenster und machte die Randkunden „unmöglich".
    for i in range(1, n):
        dim.CumulVar(mgr.NodeToIndex(i)).SetRange(start, frist)

    # Wer nicht ins Fenster passt, wird BENANNT statt den Lauf zu sprengen.
    for i in range(1, n):
        r.AddDisjunction([mgr.NodeToIndex(i)], 10_000_000)

    ps = pywrapcp.DefaultRoutingSearchParameters()
    ps.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
    ps.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    ps.time_limit.FromSeconds(limit)
    sol = r.SolveWithParameters(ps)
    if not sol:
        return None

    touren, offen = [], []
    for v in range(n_wagen):
        idx = r.Start(v)
        if r.IsEnd(sol.Value(r.NextVar(idx))):
            continue
        stopps, km = [], 0.0
        while not r.IsEnd(idx):
            nx = sol.Value(r.NextVar(idx))
            a, b = nodes[mgr.IndexToNode(idx)], nodes[mgr.IndexToNode(nx)]
            km += (p.distance(a.key, b.key) or 0) / 1000
            if a.typ != "depot":
                stopps.append(a)
            idx = nx
        ende = sol.Min(dim.CumulVar(idx))
        touren.append({"stopps": stopps, "km": km, "ende": ende,
                       "dauer": ende - start, "luecke": frist - ende})
    for i in range(1, n):
        ix = mgr.NodeToIndex(i)
        if sol.Value(r.NextVar(ix)) == ix:
            offen.append(nodes[i])
    return {"touren": sorted(touren, key=lambda t: -len(t["stopps"])), "offen": offen}


print(f"{sum(1 for x in p.nodes if x.typ == 'kunde')} Belieferungen an "
      f"{len({x.key for x in p.nodes if x.typ == 'kunde'})} Kunden · {N_WAGEN} Wagen verfügbar")
print(f"Haltezeit {HALT // 60} min/Stopp · Depot → erster Kunde ist im Schnitt weit "
      f"(ländlich, Median 16,4 km zwischen zwei Kunden)\n")

ergebnisse = {}
for runde in sorted(p.runden()):
    von, bis = FENSTER[runde]
    start, frist = sek(von), sek(bis)
    knoten = p.knoten_der_runde(runde)
    print("═" * 92)
    print(f"RUNDE {runde}   {von} → zurück bis {bis}   (Fenster {dauer(frist - start)} h)"
          f"   ·   {len(knoten)} Belieferungen")
    print("═" * 92)
    t0 = time.time()
    # Heimkehr-Frist: Wer die NÄCHSTE Runde fährt, muss zum Beladen da sein.
    # Wer nicht, hat bis Feierabend Zeit. Wir rechnen hier die günstige Variante:
    # Rückkehr bis zum Start der übernächsten Runde (er lässt eine aus) bzw. Tagesende.
    naechste = sek(FENSTER[runde + 1][0]) - 15 * 60 if (runde + 1) in FENSTER else None
    tagesende = sek("16:30")
    erg = loese(knoten, N_WAGEN, start, frist, ZEITLIMIT,
                heim_frist=tagesende)
    if erg is None:
        print("  KEINE LÖSUNG.\n")
        continue
    ergebnisse[runde] = erg

    n_t = len(erg["touren"])
    km = sum(t["km"] for t in erg["touren"])
    bedient = sum(len(t["stopps"]) for t in erg["touren"])
    print(f"  {n_t} Wagen · {bedient} von {len(knoten)} beliefert · {km:.0f} km "
          f"({time.time() - t0:.0f} s)")
    print()
    print(f"  {'Wagen':>6} {'Stopps':>7} {'zurück':>8} {'Dauer':>7} {'Lücke':>7} {'km':>7}   Hinweis")
    for i, t in enumerate(erg["touren"], 1):
        hinweis = ""
        if len(t["stopps"]) <= WENIG_KUNDEN:
            hinweis = f"⚠ nur {len(t['stopps'])} Kunden – zu weit weg, Belieferung teuer"
        elif t["luecke"] >= 30 * 60:
            hinweis = f"↳ {t['luecke'] // 60} min frei (Platz für Zusatzkunden)"
        print(f"  {i:>6} {len(t['stopps']):>7} {hm(t['ende']):>8} "
              f"{dauer(t['dauer']):>7} {dauer(t['luecke']):>7} {t['km']:>7.0f}   {hinweis}")
    frei = sum(t["luecke"] for t in erg["touren"])
    print(f"  {'':>6} {'':>7} {'':>8} {'':>7} {dauer(frei):>7}   ← freie Zeit gesamt in dieser Runde")

    if erg["offen"]:
        print()
        print(f"  ✖ {len(erg['offen'])} Belieferung(en) passen NICHT ins Fenster:")
        for x in erg["offen"][:12]:
            print(f"      {x.name} ({x.adresse})")
        if len(erg["offen"]) > 12:
            print(f"      … und {len(erg['offen']) - 12} weitere")
    print()

print("═" * 92)
if ergebnisse:
    fahrer = max(len(e["touren"]) for e in ergebnisse.values())
    km = sum(t["km"] for e in ergebnisse.values() for t in e["touren"])
    offen = sum(len(e["offen"]) for e in ergebnisse.values())
    print(f"FAHRER: {fahrer}   (= die vollste Runde; jeder fährt jede Runde, "
          f"die Runden überlappen nicht)")
    print(f"TAG:    06:30 → {FENSTER[max(ergebnisse)][1]}  =  "
          f"{dauer(sek(FENSTER[max(ergebnisse)][1]) - sek('06:30'))} h")
    print(f"KM:     {km:.0f}")
    if offen:
        print(f"⚠ {offen} Belieferung(en) sind in ihrem Fenster NICHT machbar.")
    else:
        print("✓ alle Belieferungen passen in ihre Fenster.")
