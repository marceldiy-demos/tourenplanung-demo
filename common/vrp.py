# common/vrp.py – OR-Tools-Kern der Tourenoptimierung.
#
# ► WAS HIER GERECHNET WIRD, steht im großen Block „DAS RUNDEN-MODELL" weiter unten.
#   Kurz: Eine RUNDE ist ein LIEFERZEIT-VERSPRECHEN an den Kunden („Ihre erste Lieferung ist
#   zwischen 06:30 und 09:15 bei Ihnen"), und dieses Versprechen gilt AM KUNDEN, NICHT AM
#   DEPOT. Einstieg: loese(); den vollen Kontext trägt der Block „DAS RUNDEN-MODELL".
#
# Aufbau (solve() ist die INNERE Schleife – EIN VRP, eine Runde):
#  - Zeitdimension: Transit = OSRM-Fahrzeit × TIME_FACTOR + Haltezeit am Ausgangsstopp
#    → CumulVar(Knoten) = Ankunftszeit. Slack (Warten) erlaubt. Span je Tour ≤ MAX_TOURDAUER.
#  - Ziel: Gesamtfahrzeit + Fixkosten je eingesetztem FAHRZEUG. Die Fixkosten sind NICHT für
#    alle gleich: Ein Fahrer, der heute schon gefahren ist, kostet NICHTS mehr (er ist
#    bezahlt); ein neuer kostet einen Arbeitstag. Ohne diesen Unterschied greift der Solver
#    zum frischen Fahrer und die Fahrerzahl explodiert.
#  - Das VERSPRECHEN steht als Zeitfenster am KNOTEN (`_fenster`), nicht als Grenze am
#    Fahrzeug. Wer das verwechselt, baut eines der beiden toten Modelle nach – siehe unten.
#  - Kunden MIT Zeitbedingung bekommen eine Disjunktion mit sehr hoher Strafe: lieber einen
#    Kunden BEGRÜNDET zurückstellen (meta.nicht_zugeordnet), als den ganzen Lauf an einem
#    unerfüllbaren Fenster scheitern zu lassen. Keine Lösung ⇒ diagnose().
#
# NICHT MEHR AKTIV, Code liegt still (die Schleifen laufen über leere Listen):
#  - LADEKAPAZITÄT: laut Betrieb kein einschränkender Faktor. Keine Load-Dimension, keine Mengen.
#    `bedarf` (1…4) ist die ZAHLUNGSKLASSE, keine Menge.
#  - SPLIT und SYNC: In den echten Daten gibt es beides nicht (uebergabepunkte.csv ist leer).
#    Ohne Ladekapazität ist ein Split („Menge > Kapazität") ohnehin definitionslos.
#  - ZEITANKER je Fahrzeug ('abfahrt'/'rueckkehr'): Im Runden-Modell setzt die RUNDE die
#    Abfahrt – `_slots()` schreibt jedem Slot `anker_typ=""`. Der Anker greift nur noch bei
#    Plänen OHNE Runden (`solve()` direkt aufgerufen).
from ortools.constraint_solver import pywrapcp, routing_enums_pb2

import config
from common import kennzahlen
from common import model as model_mod
from common import nodes as nk

# Gut unterscheidbare Tourfarben (erweitert sich zyklisch).
FARBEN = [
    "#e6194B", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#42d4f4",
    "#f032e6", "#bfef45", "#fabed4", "#469990", "#9A6324", "#800000",
    "#808000", "#000075", "#a9a9a9", "#e6beff", "#aaffc3", "#ffd8b1",
]


def _status_name(code):
    for name in dir(pywrapcp.RoutingModel):
        if name.startswith("ROUTING_") and getattr(pywrapcp.RoutingModel, name, None) == code:
            return name
    return str(code)


def solve(problem, zeitlimit=None):
    """Löst das Problem. Rückgabe: (status, solution|None, info).
    status ∈ {'OK', 'INFEASIBLE'}. Bei INFEASIBLE liefert diagnose() die Ursachen.

    `zeitlimit` (Sekunden) übersteuert config.SOLVER_LIMIT_TIME_S. Das Runden-Modell löst
    EIN VRP JE RUNDE statt einem grossen – mit dem vollen Produktivlimit je Einzellauf
    liefe ein Tag vier Mal so lange. loese() verteilt das Budget nach Problemgroesse.
    """
    nodes = problem.nodes
    n = len(nodes)
    num_v = len(problem.vehicles)
    tf = problem.time_factor
    halt = problem.haltezeit

    manager = pywrapcp.RoutingIndexManager(n, num_v, 0)   # Depot = Knoten 0
    routing = pywrapcp.RoutingModel(manager)

    def travel(a_node, b_node):
        return round(problem.travel_raw(nodes[a_node].key, nodes[b_node].key) * tf)

    # --- DIE MATRIZEN EINMAL BAUEN, STATT SIE MILLIONENFACH AUSZURECHNEN ---
    #
    # Hier standen zwei Python-Callbacks (`RegisterTransitCallback`). OR-Tools sprang für JEDE
    # einzelne Bogenbewertung nach Python zurück – und jeder dieser Sprünge machte
    # `IndexToNode`, zwei dict-Lookups, zwei Listenindizes, eine Multiplikation und ein
    # `round()`. Bei Guided Local Search sind das viele Millionen Aufrufe pro Runde.
    #
    # `RegisterTransitMatrix` übergibt die fertige Matrix an die C++-Seite: gebaut wird sie
    # genau einmal (156 × 156 = 24.336 Einträge, unter 0,1 s), danach rechnet der Solver ohne
    # einen einzigen Rücksprung nach Python.
    #
    # GEMESSEN (echte Betriebsdaten, Container, beide Varianten im selben Lauf, Abbruch bei
    # derselben Suchtiefe): die größte Runde von 11,92 s auf 1,82 s bei IDENTISCHEM
    # Zielwert (401.080) und identischer Tourenzahl. Dieselbe Lösung, ein Sechstel der Zeit.
    #
    # Das ist der einzige große Hebel: Über 98 % eines Laufs sind der Solver. Alles andere –
    # Import, OSRM-Matrix, Geometrie, Karte, PDF, Dashboard – liegt zusammen unter 5 Sekunden.
    # (Das Zeitlimit bleibt, was es ist: GUIDED_LOCAL_SEARCH läuft, bis die Uhr abläuft. Die
    # gewonnene Zeit fließt also nicht in einen kürzeren Lauf, sondern in eine BESSERE Lösung.)
    fahr = [[0] * n for _ in range(n)]
    zeit = [[0] * n for _ in range(n)]
    for a in range(n):
        service_a = 0 if nodes[a].typ == "depot" else halt
        zeile_f, zeile_z = fahr[a], zeit[a]
        for b in range(n):
            t = travel(a, b)
            zeile_f[b] = t
            zeile_z[b] = t + service_a

    # --- Kosten = Fahrzeit ---
    cost_idx = routing.RegisterTransitMatrix(fahr)
    routing.SetArcCostEvaluatorOfAllVehicles(cost_idx)
    # Fixkosten je Fahrzeug. Normalerweise für alle gleich – im Runden-Modell aber NICHT:
    # Ein Fahrer, der ohnehin schon für eine spätere Runde eingeteilt ist, kostet in dieser
    # Runde NICHTS mehr (er ist bezahlt und steht da). Ein zusätzlicher Fahrer kostet einen
    # ganzen Arbeitstag. Ohne diesen Unterschied greift der Solver zum bequemeren neuen
    # Fahrer mit vollem Zeitbudget, statt den vorhandenen kurz rausfahren zu lassen – und
    # genau die Verkettung, um die es dem Betrieb geht, entsteht nie. (Gemessen: 10 Fahrer, von denen
    # fast jeder nur EINE Runde fährt.)
    if any(v.get("fixkosten") is not None for v in problem.vehicles):
        for v in range(num_v):
            routing.SetFixedCostOfVehicle(
                int(problem.vehicles[v].get("fixkosten", problem.fzg_fixkosten)), v)
    else:
        routing.SetFixedCostOfAllVehicles(problem.fzg_fixkosten)

    # --- Zeitdimension (Fahrzeit + Haltezeit am Ausgangsknoten) ---
    # `zeit[a][b]` = Fahrzeit a→b + Haltezeit AM AUSGANGSKNOTEN a (das Depot hat keine).
    # Dieselbe Formel wie im früheren `time_cb`, nur einmal gerechnet statt millionenfach.
    time_idx = routing.RegisterTransitMatrix(zeit)
    # Horizont: muss den spätesten Anker plus eine volle Tourdauer fassen. Früher reichte
    # tour_start + max_tourdauer, weil alle Touren um 08:00 begannen. Mit einer verankerten
    # Rückkehr um 16:00 wäre der Cumul-Deckel sonst zu niedrig → INFEASIBLE ohne Grund.
    spaetester_anker = max(
        [problem.tour_start]
        + [v["anker_zeit_sek"] for v in problem.vehicles if v.get("anker_zeit_sek")]
        + [v["start_fix_sek"] for v in problem.vehicles if v.get("start_fix_sek")]
        + [v["deadline_sek"] for v in problem.vehicles if v.get("deadline_sek")]
        + [n.zf_bis for n in nodes if n.zf_bis is not None]
        + [n.fix_ankunft for n in nodes if n.fix_ankunft is not None]
    )
    horizon = min(spaetester_anker + problem.max_tourdauer, 2 * 86400)
    routing.AddDimension(time_idx, problem.max_tourdauer, horizon, False, "Time")
    time_dim = routing.GetDimensionOrDie("Time")

    # --- Zeitanker je Fahrzeug (pro Tour genau EINER) ---
    for v in range(num_v):
        fz = problem.vehicles[v]
        typ = fz.get("anker_typ") or ""
        zeit = fz.get("anker_zeit_sek")
        start_fix = fz.get("start_fix_sek")      # Runden-Modell: Abfahrt der Runde
        frist = fz.get("deadline_sek")           # Runden-Modell: wann er zurück sein MUSS
        start_var = time_dim.CumulVar(routing.Start(v))
        end_var = time_dim.CumulVar(routing.End(v))

        if start_fix is not None:
            # RUNDEN-MODELL. Die Runde fährt zu ihrer festen Zeit los – der Zeitanker des
            # Fahrzeugs gilt hier nicht, die Runde IST der Anker.
            start_var.SetRange(int(start_fix), int(start_fix))
        elif typ == "rueckkehr" and zeit is not None:
            # Rückwärts: die Rückkehr steht fest (SPÄTESTENS – "genau um" würde ein schnelles
            # Fahrzeug zum Trödeln zwingen), die Abfahrt ist frei.
            end_var.SetRange(0, int(zeit))
            # Und sie muss so SPÄT wie möglich liegen, sonst steht das Fahrzeug morgens
            # sinnlos herum: Die Bogenkosten sind die Fahrzeit, Warten kostet nichts – ohne
            # diesen Finalizer wäre eine Abfahrt um 06:00 mit 3 h Warten gleich teuer.
            # (SetSpanCostCoefficient wäre hier falsch: es verdoppelt die Kosten JEDER
            # Fahrsekunde auf genau diesem Fahrzeug → der Solver räumt die Tour leer.)
            routing.AddVariableMaximizedByFinalizer(start_var)
        elif typ == "abfahrt" and zeit is not None:
            start_var.SetRange(int(zeit), int(zeit))
        else:
            start_var.SetRange(problem.tour_start, problem.tour_start)

        if frist is not None:
            # DAS ZEITBUDGET – der Kern des Runden-Modells, und der Grund, warum es überhaupt
            # löst. „Wenn du danach noch einmal rausfährst, musst du um 09:15 zurück sein."
            #
            # Es ist eine Obergrenze auf dem End-Cumul des EIGENEN Fahrzeugs. Das ist keine
            # Kosmetik, sondern der ganze Unterschied: Die naheliegende Formulierung
            # `Ende(Fahrer f, Runde 1) + Beladezeit <= Start(f, Runde 2)` verknüpft ZWEI
            # FAHRZEUGE – und eine solche Bedingung ist für PARALLEL_CHEAPEST_INSERTION
            # unsichtbar. Die Heuristik baut die Routen fahrzeugweise, verletzt die Bedingung,
            # der Propagator verwirft alles, und übrig bleibt NICHTS (bei einigen hundert Knoten
            # reproduzierbar: 0 Fahrer, alle Kunden fallengelassen – scripts/probe_skalierung.py).
            # Dieselbe Falle stellt die „Kaskade" (ActiveVehicleVar(f,k) <= ActiveVehicleVar(f,k-1)):
            # gemessen am 13.07.2026 → keine Lösung nach 2 s.
            #
            # Eine Grenze am eigenen Fahrzeug KENNT die Heuristik dagegen. Sie baut von
            # vornherein nur passende Touren – und erzeugt damit genau die Struktur, die der Betrieb
            # beschrieben hat: kurze Runde-1-Touren für die, die noch einmal rausfahren,
            # lange für die, die es nicht tun.
            end_var.SetMax(int(frist))

        # DER SCHALTER, UM DEN SICH ALLES DREHT (Modus „weich").
        #
        # Spät heimkommen ist erlaubt – aber es kostet. Denn wer um 10:05 statt 09:15 im Hof
        # steht, fährt die nächste Runde erst um 10:20 los und schafft dort weniger Kunden.
        # Diese Folgekosten sieht der Solver in SEINER Runde nicht (er kennt die nächste gar
        # nicht) – also bekommt er sie als Strafe je Sekunde Verspätung hingeschrieben. Dann
        # wägt er selbst ab: Ist der Kunde in einem abgelegenen Ort die halbe Stunde Verzug wert?
        #
        # Bewusst WEICH und nicht hart: Hart („um 09:15 zurück im Hof") kostete gemessen drei
        # Fahrer mehr, weil jeder Wagen die Rückfahrt vom Zeitfenster abziehen muss.
        soll = fz.get("heim_soll_sek")
        strafe = int(fz.get("heim_strafe") or 0)
        if soll is not None and strafe > 0:
            time_dim.SetCumulVarSoftUpperBound(routing.End(v), int(soll), strafe)

        time_dim.SetSpanUpperBoundForVehicle(problem.max_tourdauer, v)

    solver = routing.solver()

    def ridx(node):
        return manager.NodeToIndex(node.routing_index)

    # --- Prio: „nicht als Letzter" ------------------------------------------------------
    #
    # Hier stand eine Prio-DIMENSION, die „erst alle Prio 1, dann 2, dann 3" hart erzwang.
    # Sie ist ersatzlos gefallen, und zwar aus einem fachlichen Grund (Betrieb, 13.07.2026):
    # Gewollt ist NICHT „Premium zuerst", sondern „Premium nicht als LETZTER". Der Unterschied
    # ist bares Geld – „zuerst" zwänge eine Extraschleife zu einem 40 km entfernten
    # Premium-Kunden und kippte dafür andere aus ihrem Zeitfenster.
    #
    # Ausgedrückt wird das jetzt als ZEITFENSTER (model.Problem.prio_frist): Ein Prio-1-Kunde
    # muss in den ersten 60 % des Rundenfensters beliefert sein. Der Solver kennt Zeitfenster
    # ohnehin – es kostet ihn nichts extra, und es sagt genau das, was gemeint ist.

    # Welche Kunden tragen überhaupt eine Zeitbedingung? Nur sie bekommen später eine
    # Disjunktion – und nur für sie muss der Split-Constraint den teureren Weg gehen.
    def _hat_zeitbedingung(node) -> bool:
        return (node.zf_von is not None or node.zf_bis is not None
                or node.fix_ankunft is not None)

    sync_ziel_keys = {sd.ziel.key for sd in problem.sync_defs}

    def _kann_entfallen(node) -> bool:
        # Sync-Zielkunden bekommen nie eine Disjunktion (siehe unten) – sie bleiben zwingend.
        return _hat_zeitbedingung(node) and node.key not in sync_ziel_keys

    # --- Split: verschiedene Fahrzeuge ---
    # Vorsicht mit der Kombination Split × Disjunktion: Ein zurückgestellter Knoten bekommt
    # VehicleVar = -1. Die harte Forderung „verschiedene Fahrzeuge“ wäre dann -1 ≠ -1, also
    # verletzt – und der GANZE Lauf würde INFEASIBLE, sobald ein Split-Kunde wegen eines
    # unerfüllbaren Zeitfensters zurückgestellt werden müsste.
    #
    # ABER: Der Umweg über ActiveVar/IsDifferentVar führt eine zusätzliche Boolesche Variable
    # je Split-Paar ein und lenkt die Suche anders. Wo kein Kunde entfallen KANN (kein
    # Zeitfenster ⇒ keine Disjunktion), bleibt es deshalb bei der schlanken alten Forderung –
    # das ist der Normalfall und darf nicht teurer werden als vorher.
    for a, b in problem.split_pairs:
        ia, ib = ridx(a), ridx(b)
        if _kann_entfallen(a) or _kann_entfallen(b):
            solver.Add(routing.ActiveVar(ia) == routing.ActiveVar(ib))   # beide oder keiner
            solver.Add(solver.IsDifferentVar(routing.VehicleVar(ia), routing.VehicleVar(ib))
                       >= routing.ActiveVar(ia))                          # nur wenn gefahren
        else:
            solver.Add(routing.VehicleVar(ia) != routing.VehicleVar(ib))

    # --- Zeitfenster / feste Ankunft am Kunden ---
    # Gelten unabhängig vom Zeitanker der Tour. CumulVar("Time") IST die Ankunftszeit.
    mit_zeitbedingung = []          # Knoten, die eine Zeitbedingung tragen
    for node in nodes:
        if node.typ != "kunde":
            continue
        if node.fix_ankunft is not None:
            time_dim.CumulVar(ridx(node)).SetRange(int(node.fix_ankunft), int(node.fix_ankunft))
            mit_zeitbedingung.append(node)
        elif node.zf_von is not None or node.zf_bis is not None:
            von = int(node.zf_von) if node.zf_von is not None else 0
            bis = int(node.zf_bis) if node.zf_bis is not None else horizon
            time_dim.CumulVar(ridx(node)).SetRange(von, bis)
            mit_zeitbedingung.append(node)

    # --- Disjunktionen: ein unerfüllbares Fenster darf nicht den ganzen Lauf sprengen ---
    # Ohne sie ist EIN zu enges Zeitfenster gleich INFEASIBLE für ALLE Kunden. Mit ihnen
    # darf der Solver einen Kunden fallen lassen – gegen eine Strafe, die jede Route
    # überwiegt, also nur wenn es wirklich nicht geht. Der Kunde landet begründet in
    # meta.nicht_zugeordnet.
    #
    # Drei Fälle, und sie sind NICHT austauschbar:
    #  - einfacher Kunde  → eigene Disjunktion.
    #  - Split-Kunde      → EINE Disjunktion über BEIDE Teilknoten (max_cardinality=2):
    #                       entweder beide Hälften fahren oder keine. Zwei getrennte
    #                       Disjunktionen würden eine halbe Lieferung erlauben.
    #  - Sync-Zielkunde   → KEINE Disjunktion. Er hängt in einem Pickup&Delivery-Paar;
    #                       ihn fallenzulassen zerreißt die Übergabe. Ein Widerspruch hier
    #                       bleibt hart (INFEASIBLE) – dafür ist diagnose() zuständig.
    strafe = int(getattr(config, "NICHT_ZUGEORDNET_STRAFE", 10_000_000))
    split_partner = {}
    for a, b in problem.split_pairs:
        split_partner[id(a)] = b
        split_partner[id(b)] = a

    erledigt = set()
    for node in mit_zeitbedingung:
        if id(node) in erledigt or node.key in sync_ziel_keys:
            continue
        partner = split_partner.get(id(node))
        if partner is not None:
            routing.AddDisjunction([ridx(node), ridx(partner)], strafe, 2)
            erledigt.add(id(node))
            erledigt.add(id(partner))
        else:
            routing.AddDisjunction([ridx(node)], strafe)
            erledigt.add(id(node))

    # --- Sync: verschiedene Fahrzeuge + Zeitpräzedenz + P&D zum Zielkunden ---
    for sd in problem.sync_defs:
        i_ab, i_an, i_ziel = ridx(sd.abgabe), ridx(sd.annahme), ridx(sd.ziel)
        solver.Add(routing.VehicleVar(i_ab) != routing.VehicleVar(i_an))
        # Geber ist zuerst am Punkt, Nehmer darf warten:
        solver.Add(time_dim.CumulVar(i_ab) <= time_dim.CumulVar(i_an))
        # Übernommene Ware geht nachweisbar an den Zielkunden (gleiches Fahrzeug, danach):
        routing.AddPickupAndDelivery(i_an, i_ziel)
        solver.Add(routing.VehicleVar(i_an) == routing.VehicleVar(i_ziel))
        solver.Add(time_dim.CumulVar(i_an) <= time_dim.CumulVar(i_ziel))

    # --- Suche ---
    p = pywrapcp.DefaultRoutingSearchParameters()
    # Insertion baut bei Pickup&Delivery-Kopplung zuverlässiger eine erste zulässige
    # Lösung als PATH_CHEAPEST_ARC.
    p.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
    p.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    if zeitlimit is not None:
        p.time_limit.FromSeconds(int(zeitlimit))
    elif config.SOLVER_LIMIT_MODE == "solutions" and config.SOLVER_LIMIT_SOLUTIONS > 0:
        p.solution_limit = config.SOLVER_LIMIT_SOLUTIONS
    else:
        p.time_limit.FromSeconds(config.SOLVER_LIMIT_TIME_S)
    p.log_search = False

    assignment = routing.SolveWithParameters(p)
    status = _status_name(routing.status())
    if assignment is None:
        return ("INFEASIBLE", None, {"status": status, "grund": diagnose(problem)})

    solution = _extract(problem, manager, routing, time_dim, assignment)
    info = {"zielwert": assignment.ObjectiveValue(), "status": status}
    nicht_zu = solution["meta"].get("nicht_zugeordnet") or []
    if nicht_zu:
        info["nicht_zugeordnet"] = len(nicht_zu)
    return ("OK", solution, info)


def _extract(problem, manager, routing, time_dim, assignment):
    nodes = problem.nodes
    tf = problem.time_factor
    touren = []
    tour_id = 0
    for v in range(len(problem.vehicles)):
        start = routing.Start(v)
        # Leerfahrten (nur Depot→Depot) überspringen – nicht jedes Fzg muss fahren (A7).
        if routing.IsEnd(assignment.Value(routing.NextVar(start))):
            continue
        tour_id += 1
        # Durchlauf 1: Knoten + Ankunft in Reihenfolge sammeln.
        # (SlackVar wird NICHT gelesen – nicht im Assignment → würde segfaulten.)
        roh = []
        index = start
        while True:
            node = nodes[manager.IndexToNode(index)]
            ankunft = assignment.Value(time_dim.CumulVar(index))
            roh.append((node, ankunft))
            if routing.IsEnd(index):
                break
            index = assignment.Value(routing.NextVar(index))
        # Durchlauf 2: Abfahrt aus der Ankunft des Folgestopps rekonstruieren
        # (abfahrt = ankunft_next − Fahrzeit = ankunft + Warten + Haltezeit).
        stopps = []
        fahrzeit = distanz = 0
        for i, (node, ankunft) in enumerate(roh):
            if i + 1 < len(roh):
                nxt = roh[i + 1][0]
                fz = round(problem.travel_raw(node.key, nxt.key) * tf)
                abfahrt = roh[i + 1][1] - fz
            else:
                abfahrt = ankunft   # Depot-Rückkehr: keine Weiterfahrt
            if i > 0:
                prev = roh[i - 1][0]
                fahrzeit += round(problem.travel_raw(prev.key, node.key) * tf)
                distanz += problem.distance(prev.key, node.key)
            eintrag = {
                "seq": i, "stop_typ": node.typ, "ref_key": node.key,
                # Die STABILE Identität. `ref_key` ist c:<Zeilennummer> und verschiebt sich,
                # sobald jemand die Kundentabelle sortiert oder neu importiert; der Name kommt
                # doppelt vor. Ohne die Kundennummer kann eine ausgehandelte Zusage beim
                # falschen Kunden landen. (Additiv – alte tours.json bleiben lesbar.)
                "kundennr": getattr(node, "kundennr", "") or "",
                "name": node.name, "adresse": node.adresse,
                "lat": node.lat, "lon": node.lon,
                "ankunft_sek": ankunft, "abfahrt_sek": abfahrt,
            }
            # Welche Belieferung des Tages das ist. Ohne dieses Feld ist ein Stopp nicht mehr
            # identifizierbar: Ein Kunde mit bedarf 3 steht dreimal in tours.json, mit
            # DEMSELBEN ref_key. Wer ihn ohne Runde sucht, findet drei Treffer und weiß nicht,
            # welchen er vor sich hat.
            if node.runde:
                eintrag["runde"] = int(node.runde)
                eintrag["prio"] = int(node.prio)
            # Zeitbedingungen mitschreiben: Editor, Karte und PDF müssen sie anzeigen und
            # prüfen können, ohne die DB zu befragen.
            if node.zf_von is not None:
                eintrag["zf_von_sek"] = int(node.zf_von)
            if node.zf_bis is not None:
                eintrag["zf_bis_sek"] = int(node.zf_bis)
            if node.fix_ankunft is not None:
                eintrag["fix_ankunft_sek"] = int(node.fix_ankunft)
            # DER GELOCKERTE TEIL DER ZUSAGE – sichtbar im Plan, nicht nur in der Stammdatei.
            #
            # `zf_bis_sek` oben ist das FERTIGE Fenster: Rundenfrist, Prio und Spielraum sind
            # darin schon verrechnet und nicht mehr auseinanderzuhalten. Wer wissen will, bei
            # welchen Kunden die Zusage GELOCKERT wurde, kann es dem Plan dann nicht mehr
            # ansehen – die Angabe lebt nur noch in daten/kunden.csv und ist damit unsichtbar.
            #
            # Genau so sind am 14.07.2026 45 Kunden zu einer „ausgehandelten Zusage" gekommen,
            # mit der nie jemand gesprochen hatte: Sie entstand per Klick beim Umplanen, sank in
            # die Stammdaten und tauchte nie wieder auf. Der Plan hielt danach 45 Zusagen ein,
            # die er sich selbst gegeben hatte. (Additiv – alte tours.json bleiben lesbar.)
            spielraum = max(0, int(getattr(node, "spielraum", 0) or 0))
            if spielraum:
                eintrag["spielraum_sek"] = spielraum
            stopps.append(eintrag)
        # --- Zeit-Kennzahlen der Tour (Basis für die Zeit-Auslastung im Dashboard) ---
        # dauer_sek: gesamte Tourdauer = Ankunft am letzten Stopp (Depot-Rückkehr) minus
        # Ankunft am ersten Stopp (Depot-Start).
        dauer_sek = roh[-1][1] - roh[0][1] if roh else 0
        # haltezeit_sek: time_cb addiert die Haltezeit beim VERLASSEN jedes Nicht-Depot-
        # Knotens (der letzte Knoten ist immer das Depot) → Summe = Anzahl Nicht-Depot-Stopps
        # × Haltezeit je Stopp.
        n_halt = sum(1 for s in stopps if s["stop_typ"] != "depot")
        haltezeit_sek = n_halt * problem.haltezeit
        # wartezeit_sek: Slack aus der Zeitdimension (entsteht durch die Sync-Präzedenz –
        # der Nehmer wartet am Übergabepunkt auf den Geber). Nie negativ.
        wartezeit_sek = max(0, dauer_sek - fahrzeit - haltezeit_sek)
        fz = problem.vehicles[v]
        touren.append({
            "tour_id": tour_id,
            "vehicle_id": fz["id"],
            "vehicle_name": fz["name"],
            # Runden-Modell: In welcher Runde diese Tour fährt und welcher Fahrer sie fährt.
            # Beides steht am FAHRZEUG-Slot, den loese_runden() gebaut hat; im alten
            # Ein-Tour-je-Fahrzeug-Modell sind die Felder schlicht nicht da.
            **({"runde": int(fz["runde"])} if fz.get("runde") else {}),
            **({"fahrer": fz["fahrer"]} if fz.get("fahrer") else {}),
            **({"fahrer_idx": int(fz["fahrer_idx"])} if fz.get("fahrer_idx") is not None else {}),
            "farbe": FARBEN[(tour_id - 1) % len(FARBEN)],
            "fahrzeit_sek": fahrzeit, "distanz_m": distanz,
            "dauer_sek": dauer_sek, "haltezeit_sek": haltezeit_sek,
            "wartezeit_sek": wartezeit_sek,
            # Anker und Eckzeiten der Tour. start/ende sind IMMER gefüllt (auch ohne Anker) –
            # der Editor rechnet daran weiter. „quelle“ sagt, wer die Zeit gesetzt hat.
            "start_sek": roh[0][1] if roh else problem.tour_start,
            "ende_sek": roh[-1][1] if roh else problem.tour_start,
            "anker": {
                "typ": fz.get("anker_typ") or "abfahrt",
                "zeit_sek": (fz.get("anker_zeit_sek")
                             if fz.get("anker_typ") else problem.tour_start),
                "quelle": "fahrzeug" if fz.get("anker_typ") else "standard",
            },
            "gesperrt": bool(fz.get("gesperrt", False)),
            "stopps": stopps,
            "geometrie": [[s["lat"], s["lon"]] for s in stopps],
            "geometrie_fallback": True,   # gerade Linien; WP3/WP8 ersetzt durch OSRM-Geometrie
        })

    # --- Kunden, die der Solver zurückstellen musste (Disjunktion gezogen) ---
    # Ohne diese Liste verschwänden sie lautlos aus dem Ergebnis – genau der Fehler, den der
    # Routen-Editor schon einmal hatte. Sie stehen in meta.nicht_zugeordnet, mit Grund.
    nicht_zugeordnet = []
    gesehen = set()
    for node in problem.nodes:
        if node.typ != "kunde":
            continue
        index = manager.NodeToIndex(node.routing_index)
        if routing.IsStart(index) or routing.IsEnd(index):
            continue
        if assignment.Value(routing.NextVar(index)) != index:
            continue                      # wird gefahren
        # Dedup über (Kunde, RUNDE) – nicht über den Kunden allein.
        #
        # Ein Kunde mit bedarf 3 hat drei Knoten. Fällt seine Runde-2-Belieferung aus, die
        # anderen aber nicht, dann ist das ein echter, meldepflichtiger Ausfall: Der Wagen
        # kommt morgens und mittags, aber nicht um halb zehn. Dedup über den Kunden allein
        # würde entweder alle drei Runden verschlucken (weil eine schon gemeldet ist) oder
        # den Kunden ganz melden, obwohl er zweimal beliefert wird. Beides ist falsch.
        marke = (node.key, node.runde)
        if marke in gesehen:
            continue                      # Split-Kunde: zwei Knoten, ein Ausfall
        gesehen.add(marke)
        eintrag = {
            # stop_typ ist bewusst dabei: So kann der Routen-Editor einen zurückgestellten
            # Kunden direkt in eine Tour einfügen (editor.stopp_einfuegen).
            "stop_typ": "kunde",
            "ref_key": node.key,
            "kundennr": getattr(node, "kundennr", "") or "",
            "name": node.name,
            "adresse": node.adresse,
            "lat": node.lat, "lon": node.lon,
            "grund": _grund_nicht_zugeordnet(problem, node),
        }
        if node.runde:
            eintrag["runde"] = int(node.runde)
        nicht_zugeordnet.append(eintrag)

    return {
        "meta": {
            "tour_start_sek": problem.tour_start,
            "haltezeit_sek": problem.haltezeit,      # Haltezeit je Stopp (nicht Summe)
            "time_factor": problem.time_factor,
            # Bezugsgrößen der Zeit-Auslastung: Arbeitszeit EINES Fahrers pro Tag und die
            # Solver-Obergrenze EINER Tour (siehe config.py).
            "arbeitszeit_sek": config.ARBEITSZEIT_SEK,
            "max_tourdauer_sek": config.MAX_TOURDAUER_SEK,
            "nicht_zugeordnet": nicht_zugeordnet,
        },
        "depot": {"key": problem.depot["key"], "name": problem.depot["name"],
                  "lat": problem.depot["lat"], "lon": problem.depot["lon"]},
        "touren": touren,
    }


def _grund_nicht_zugeordnet(problem, node) -> str:
    """Warum konnte dieser Kunde nicht beliefert werden? Klartext statt „INFEASIBLE“."""
    tf = problem.time_factor
    hin = round(problem.travel_raw("depot", node.key) * tf)
    frueheste_ankunft = problem.tour_start + hin
    if node.fix_ankunft is not None and node.fix_ankunft < frueheste_ankunft:
        return (f"Feste Ankunft {nk.hhmm(node.fix_ankunft)} nicht erreichbar – vom Depot "
                f"frühestens {nk.hhmm(frueheste_ankunft)}.")
    if node.zf_bis is not None and node.zf_bis < frueheste_ankunft:
        return (f"Zeitfenster endet {nk.hhmm(node.zf_bis)}, vom Depot frühestens "
                f"{nk.hhmm(frueheste_ankunft)} erreichbar.")
    if node.zf_von is not None or node.zf_bis is not None:
        von = nk.hhmm(node.zf_von) if node.zf_von is not None else "–"
        bis = nk.hhmm(node.zf_bis) if node.zf_bis is not None else "–"
        return (f"Zeitfenster {von}–{bis} war zusammen mit den übrigen Stopps nicht "
                f"einzuhalten (Tourdauer oder andere Fenster).")
    return "Konnte keiner Tour zugeordnet werden."


def diagnose(problem) -> list:
    """Diagnose bei fehlender Lösung – lockert NIE Constraints, benennt nur Ursachen."""
    gruende = []
    # (Eine Kapazitätsbilanz gibt es nicht mehr – die Ladekapazität ist kein Constraint.)
    # Unerreichbare Knoten (fehlende/negative Matrixeinträge)
    for i, ki in enumerate(problem.keys):
        for j, kj in enumerate(problem.keys):
            if i != j and problem.dur[i][j] is None:
                gruende.append(f"Matrix: kein Fahrzeit-Eintrag {ki}→{kj} (unerreichbar).")
    # Split/Sync brauchen ≥2 Fahrzeuge
    if (problem.split_pairs or problem.sync_defs) and len(problem.vehicles) < 2:
        gruende.append("Split/Sync erfordert mindestens 2 Fahrzeuge.")
    # Tourdauer-Engpass: Depot→Kunde→Depot über MAX_TOURDAUER
    for n in problem.nodes:
        if n.typ == "kunde":
            hin = round(problem.travel_raw("depot", n.key) * problem.time_factor)
            rueck = round(problem.travel_raw(n.key, "depot") * problem.time_factor)
            if hin + problem.haltezeit + rueck > problem.max_tourdauer:
                gruende.append(f"Kunde {n.key}: schon Depot-Hin-und-Rück "
                               f"({hin + problem.haltezeit + rueck}s) > MAX_TOURDAUER.")
    gruende += _diagnose_zeit(problem)
    if not gruende:
        gruende.append("Keine offensichtliche Ursache gefunden – evtl. Zusammenspiel der "
                       "Constraints (Zeitkopplung an Sync-Punkten, Zeitanker, Zeitfenster).")
    return gruende


def _diagnose_zeit(problem) -> list:
    """Ursachen, die erst mit Zeitankern und Zeitfenstern auftreten können.

    Wichtig ist vor allem der Sync-Fall: Ein Sync-Zielkunde bekommt KEINE Disjunktion (das
    würde das Pickup&Delivery-Paar zerreißen). Ein Widerspruch zwischen zwei Ankern beidseits
    einer Übergabe führt deshalb weiterhin zu einem harten INFEASIBLE – und ohne diese
    Diagnose stünde der Disponent vor „keine Lösung gefunden“ ohne jede Ursache.
    """
    gruende = []
    tf = problem.time_factor
    halt = problem.haltezeit

    def anker_start(v):
        """Frühestmögliche Depot-Abfahrt dieses Fahrzeugs."""
        if v.get("anker_typ") == "abfahrt" and v.get("anker_zeit_sek") is not None:
            return int(v["anker_zeit_sek"])
        if v.get("anker_typ") == "rueckkehr" and v.get("anker_zeit_sek") is not None:
            return 0            # frei – der Solver wählt sie
        return problem.tour_start

    frueheste_abfahrt = min((anker_start(v) for v in problem.vehicles),
                            default=problem.tour_start)

    # Zeitbedingung, die von keinem Fahrzeug erreichbar ist. Für Kunden mit Disjunktion wäre
    # das nur „nicht zugeordnet“ – für einen SYNC-ZIELKUNDEN ist es der harte Abbruch.
    sync_ziel_keys = {sd.ziel.key for sd in problem.sync_defs}
    gemeldet = set()
    for n in problem.nodes:
        if n.typ != "kunde" or n.key in gemeldet:
            continue
        if n.zf_bis is None and n.fix_ankunft is None:
            continue
        hin = round(problem.travel_raw("depot", n.key) * tf)
        frueheste_ankunft = frueheste_abfahrt + hin
        grenze = n.fix_ankunft if n.fix_ankunft is not None else n.zf_bis
        if grenze < frueheste_ankunft:
            gemeldet.add(n.key)
            zusatz = (" – und er ist Zielkunde einer Übergabe, kann also NICHT zurückgestellt "
                      "werden (das zerrisse die Übergabe). Deshalb keine Lösung."
                      if n.key in sync_ziel_keys else "")
            gruende.append(
                f"Kunde {n.key} ({n.name}): Zeitvorgabe {nk.hhmm(grenze)} ist nicht zu "
                f"schaffen – vom Depot frühestens {nk.hhmm(frueheste_ankunft)}.{zusatz}")

    # Anker beidseits einer Übergabe: Der Geber muss VOR dem Nehmer am Punkt sein. Hat der
    # Nehmer eine fixe Abfahrt und der Geber eine späte, kann das unmöglich werden.
    for sd in problem.sync_defs:
        for v_geber in problem.vehicles:
            if v_geber.get("anker_typ") != "abfahrt" or v_geber.get("anker_zeit_sek") is None:
                continue
            geber_fruehestens = (int(v_geber["anker_zeit_sek"])
                                 + round(problem.travel_raw("depot", sd.abgabe.key) * tf))
            for v_nehmer in problem.vehicles:
                if v_nehmer is v_geber:
                    continue
                if v_nehmer.get("anker_typ") != "rueckkehr" \
                        or v_nehmer.get("anker_zeit_sek") is None:
                    continue
                # Der Nehmer muss nach der Übergabe noch zum Zielkunden und zurück ins Depot.
                rest = (round(problem.travel_raw(sd.annahme.key, sd.ziel.key) * tf) + halt
                        + round(problem.travel_raw(sd.ziel.key, "depot") * tf))
                spaeteste_uebernahme = int(v_nehmer["anker_zeit_sek"]) - rest
                if geber_fruehestens > spaeteste_uebernahme:
                    gruende.append(
                        f"Übergabe {sd.abgabe.key}: Fahrzeug {v_geber['name']} (Abfahrt "
                        f"{nk.hhmm(int(v_geber['anker_zeit_sek']))}) ist frühestens "
                        f"{nk.hhmm(geber_fruehestens)} am Übergabepunkt, aber Fahrzeug "
                        f"{v_nehmer['name']} (Rückkehr {nk.hhmm(int(v_nehmer['anker_zeit_sek']))}) "
                        f"müsste spätestens {nk.hhmm(spaeteste_uebernahme)} übernehmen. "
                        f"Die beiden Anker widersprechen sich.")
    return gruende




# ══════════════════════════════════════════════════════════════════════════════════════════
# DAS RUNDEN-MODELL
# ══════════════════════════════════════════════════════════════════════════════════════════
#
# Eine Runde ist ein LIEFERZEIT-VERSPRECHEN an den Kunden (Betrieb, 13.07.2026):
#
#     „Ihre erste Lieferung ist zwischen 06:30 und 09:15 bei Ihnen."
#
# Der `bedarf` (1…4) ist die ZAHLUNGSKLASSE: Wer mehr zahlt, wird öfter beliefert. Runde k
# beliefert alle Kunden mit bedarf >= k. Das ist ein Vertrag, kein
# Optimierungsspielraum.
#
# ── DER FEHLER, DER ZWEI ANLÄUFE GEKOSTET HAT ─────────────────────────────────────────────
#
# Das Versprechen gilt am KUNDEN, nicht am DEPOT. Beide Fehlversuche kamen daher, das zu
# verwechseln:
#
#   1. GAR KEIN Versprechen (nur eine Grenze am Fahrzeug): Dann darf der Solver einen
#      Runde-1-Kunden um 16:23 beliefern. Er baute prompt 60-Stopp-Touren über 9:53 h –
#      auf dem Papier billig, in Wahrheit ein Bruch jeder Zusage.
#   2. Das Versprechen ALS DEPOT-FRIST („um 09:15 zurück im Hof"): Ein Kunde in einem abgelegenen Ort liegt
#      40 min draußen – der Wagen verliert dann 80 min von 165 allein für Hin- und Rückweg.
#      Randkunden werden „unmöglich", und die Fahrerzahl steigt von 10 auf 13.
#
# Richtig ist: Der letzte Kunde muss um 09:15 seine Ware haben. Was der leere LKW danach
# tut, hat ihm niemand versprochen. → Zeitfenster am KNOTEN, nicht am Fahrzeug.
#
# ── WER SPÄT HEIMKOMMT, FÄHRT SPÄT LOS (und schafft weniger) ───────────────────────────────
#
# Das ist der Preis der Reichweite, und er wird ehrlich abgerechnet: Ein Wagen, der um 10:05
# zurück ist, startet Runde 2 nicht um 09:30, sondern um 10:20 (Beladezeit). In der Reststunde
# schafft er weniger Kunden. Er FÄLLT NICHT AUS – er kommt nur später los.
#
# Und die Fristen verschieben sich dadurch NIE („keine aufsummierten Verzug", der Betrieb). Wer zu spät
# ist, macht weniger; er hält niemanden auf.
#
# ── WARUM DAS OHNE JEDE CROSS-FAHRZEUG-BEDINGUNG GEHT ──────────────────────────────────────
#
# Weil die Runden NACHEINANDER gelöst werden. Wenn Runde 2 dran ist, steht die Heimkehr aus
# Runde 1 längst fest – sie ist eine ZAHL, keine Variable. Der Start jedes Wagens ist damit
# eine Konstante, und die Regel bleibt gewahrt:
#
#     Jede Bedingung, die zwei Fahrzeuge verknüpft, ist für die Startheuristik von OR-Tools
#     unsichtbar (gemessen: 0 Fahrer, alles fallengelassen – auch bei der Kaskade).
#
# Damit fällt der ganze Apparat aus Fahrerfluss, Weiterfahrern und Rückwärtssuche weg, den
# das überlappende Modell brauchte. Er war die Antwort auf die falsche Frage.


def _fenster(problem, node):
    """Das Lieferzeit-Versprechen für DIESE Belieferung: (frühestens, spätestens).

    Die Formel steht in `model.Problem.zusage_fenster()` – EINE Quelle für Solver,
    Zeit-Vorprüfung und Validierung. Sie hier zu wiederholen hieße, drei Wahrheiten zu
    pflegen; genau daran ist die Prüfung schon einmal auseinandergelaufen (sie meldete die
    ausgehandelten Spielräume des Planers als gebrochene Zusagen).
    """
    return problem.zusage_fenster(node)


def _teilproblem(problem, runde: int, fahrzeuge: list):
    """Ein eigenständiges Problem für GENAU EINE Runde (Depot + ihre Belieferungen).

    Die Distanzmatrix wird NICHT kopiert: Sie ist physisch (Keys), nicht knotenbezogen.
    Nur die routing_index-Nummerierung ist lokal.
    """
    from copy import copy

    knoten = [copy(n) for n in [problem.nodes[0]] + problem.knoten_der_runde(runde)]
    for i, n in enumerate(knoten):
        n.routing_index = i
        if n.typ == "kunde":
            n.zf_von, n.zf_bis = _fenster(problem, n)
            n.fix_ankunft = None          # das Rundenfenster ist die Zusage

    return model_mod.Problem(
        depot=problem.depot, vehicles=fahrzeuge, nodes=knoten,
        keys=problem.keys, key_index=problem.key_index,
        dur=problem.dur, dist=problem.dist,
        split_pairs=[], sync_defs=[],
        haltezeit=problem.haltezeit, max_tourdauer=problem.max_tourdauer,
        time_factor=problem.time_factor,
        tour_start=problem.start_der_runde(runde),
        fzg_fixkosten=problem.fzg_fixkosten,
        runden_starts=problem.runden_starts, runden_fristen=problem.runden_fristen,
        wechselzeit=problem.wechselzeit, arbeitszeit=problem.arbeitszeit,
        rueckkehr_modus=problem.rueckkehr_modus,
        rueckkehr_strafe=problem.rueckkehr_strafe,
        prio_anteil=problem.prio_anteil,
        leerlauf_gewicht=problem.leerlauf_gewicht,
    )


def _slots(problem, runde, heimkehr, benutzt, modus=None, erster_start=None):
    """Die Fahrzeug-Slots einer Runde – einer je Fahrer, der sie überhaupt noch schafft.

    heimkehr[f]     : wann Fahrer f aus seiner letzten Runde zurück war (Sekunden).
    benutzt         : die Fahrer, die heute schon gefahren sind (und nichts mehr kosten).
    erster_start[f] : wann Fahrer f heute zum ERSTEN Mal losgefahren ist – daraus folgt sein
                      Feierabend. Fehlt er, fängt der Fahrer in dieser Runde an.
    """
    start_r = problem.start_der_runde(runde)
    frist_r = problem.frist_der_runde(runde)
    modus = modus or problem.rueckkehr_modus
    erster_start = erster_start or {}

    # Wann wäre er pünktlich zurück, um die NÄCHSTE Runde regulär zu beginnen?
    spaeter = [x for x in problem.runden() if x > runde]
    puenktlich_soll = (problem.start_der_runde(spaeter[0]) - problem.wechselzeit
                       if spaeter else None)

    slots = []
    for f, basis in enumerate(problem.vehicles):
        if basis.get("gesperrt"):
            continue
        # SEIN Start: frühestens zum Rundenstart, frühestens 15 min nach seiner Heimkehr.
        # Wer um 10:05 zurück ist, fährt um 10:20 los – nicht um 09:30.
        #
        # ABER: Wer heute noch GAR NICHT gefahren ist, steht morgens fertig beladen im Hof –
        # er fährt zum Rundenstart los, nicht 15 Minuten später. (Der erste Entwurf zog die
        # Beladezeit auch vom allerersten Start ab: JEDER Wagen fuhr eine Beladezeit zu spät los
        # und verloren eine Viertelstunde vom knappsten Fenster des Tages.)
        if f in heimkehr:
            los = max(start_r, heimkehr[f] + problem.wechselzeit)
        else:
            los = start_r
        if los >= frist_r:
            continue          # er käme nach der Zusage an – für diese Runde ist er raus

        # SEIN LEERLAUF: Wie lange steht er untätig im Hof, bis diese Runde ihn abholt?
        # (Heimkehr + Beladezeit ist Arbeit; alles danach bis `los` ist Warten.)
        # Das ist der Wert, der den Solver bei der Fahrerwahl überhaupt erst SEHEN lässt,
        # wen er nimmt – ohne ihn kosten alle schon eingeteilten Fahrer gleich viel (0).
        leerlauf = (max(0, los - heimkehr[f] - problem.wechselzeit)
                    if f in heimkehr else 0)

        # SEIN Feierabend – gerechnet ab SEINER ersten Abfahrt, nicht ab Runde 1.
        #
        # Wer heute noch nicht gefahren ist, fängt JETZT an (`los`): Er hat seinen vollen
        # Arbeitstag vor sich. Vorher bekam auch er den Feierabend des Frühaufstehers
        # aufgezwungen (Start Runde 1 + Arbeitszeit) – und damit wurde eine späte Runde für
        # ALLE unmöglich, sobald der Tagesstart vorgezogen wurde. Der Solver meldete INFEASIBLE
        # und konnte nicht sagen, warum. Jetzt kostet dieselbe Runde einen zusätzlichen Fahrer,
        # statt den Lauf zu sprengen: eine Entscheidung statt eines Fehlercodes.
        feierabend = problem.feierabend(erster_start.get(f, los))

        # Wann wäre er pünktlich zurück, um die NÄCHSTE Runde regulär zu beginnen? Gibt es keine
        # nächste Runde, begrenzt ihn nur sein eigener Feierabend.
        puenktlich = puenktlich_soll if puenktlich_soll is not None else feierabend

        # Bis wann muss er ZURÜCK IM DEPOT sein? Das ist der Schalter, um den sich alles dreht.
        if modus == "rueckkehr":
            heim = min(puenktlich, feierabend)              # hart: pünktlich im Hof
        else:
            heim = feierabend                               # nur sein Arbeitstag begrenzt ihn
        if heim <= los:
            continue        # sein Arbeitstag ist vorbei, bevor diese Runde beginnt

        slots.append({
            "id": basis.get("id", f), "name": basis.get("name", f"Wagen {f + 1}"),
            "anker_typ": "", "anker_zeit_sek": None, "gesperrt": False,
            "start_fix_sek": los,
            "deadline_sek": heim,
            # „weich": Spät heimkommen ist erlaubt, kostet aber – der Solver wägt selbst ab,
            # ob die Reichweite den Verzug wert ist.
            "heim_soll_sek": puenktlich if modus == "weich" else None,
            "heim_strafe": problem.rueckkehr_strafe if modus == "weich" else 0,
            # Ein Fahrer, der heute schon gefahren ist, ist bezahlt – ein neuer kostet einen
            # ganzen Arbeitstag. Ohne diesen Unterschied greift der Solver zum frischen Wagen
            # mit vollem Zeitbudget, und die Fahrerzahl explodiert.
            #
            # Der bezahlte Fahrer kostet aber nicht NICHTS, sondern SEINEN LEERLAUF. Sonst sind
            # in einer Runde alle schon eingeteilten Fahrer gleich teuer (nämlich 0), jede
            # Zuordnung hat denselben Zielwert, und der Solver nimmt die niedrigsten Indizes –
            # auch wenn der Gewählte seit drei Stunden im Hof steht und ein anderer gerade
            # heimgekommen ist. Der Deckel hält ihn UNTER dem Preis eines neuen Fahrers:
            # Warten bleibt immer billiger als ein zusätzlicher Mensch.
            "fixkosten": (min(int(leerlauf * problem.leerlauf_gewicht),
                              max(0, problem.arbeitszeit - 1))
                          if f in benutzt else problem.arbeitszeit),
            "leerlauf_sek": leerlauf,
            "runde": runde,
            "fahrer": basis.get("fahrer") or f"Fahrer {f + 1}",
            "fahrer_idx": f,
            "verspaetet_los": los > start_r,
        })
    return slots


def loese(problem, zeitlimit=None, log=print, modus=None):
    """Der ganze Tag: Runde für Runde, nacheinander.

    Rückgabe: (status, solution, info). Es gibt KEINE Fahrersuche mehr und keinen Fluss –
    jeder Fahrer steht in jeder Runde zur Verfügung, und wer schon gefahren ist, kostet
    nichts mehr. Die Fahrerzahl fällt dadurch von selbst heraus.
    """
    runden = problem.runden()
    modus = modus or problem.rueckkehr_modus
    groessen = {r: len(problem.knoten_der_runde(r)) for r in runden}
    gesamt = sum(groessen.values()) or 1

    heimkehr = {}            # Fahrer -> wann er zuletzt im Hof stand
    benutzt = set()          # Fahrer, die heute schon gefahren sind
    erster_start = {}        # Fahrer -> wann er heute ZUERST losgefahren ist (sein Arbeitstag)
    alle_touren, nicht_zugeordnet = [], []
    zielwert, tour_id = 0, 0

    for r in runden:
        # Das Zeitbudget nach Problemgröße verteilen: Runde 4 mit sechs Belieferungen braucht
        # keine sieben Minuten, die größte Runde schon.
        limit = max(20, int(zeitlimit * groessen[r] / gesamt)) if zeitlimit else None
        slots = _slots(problem, r, heimkehr, benutzt, modus, erster_start)
        if not slots:
            for n in problem.knoten_der_runde(r):
                nicht_zugeordnet.append({
                    "stop_typ": "kunde", "ref_key": n.key,
                    "kundennr": getattr(n, "kundennr", "") or "", "name": n.name,
                    "adresse": n.adresse, "lat": n.lat, "lon": n.lon, "runde": r,
                    "grund": f"Kein Wagen ist rechtzeitig für Runde {r} zurück."})
            continue

        teil = _teilproblem(problem, r, slots)
        status, loesung, info = solve(teil, zeitlimit=limit)
        if status != "OK":
            return ("INFEASIBLE", None, {
                "status": info.get("status"), "runde": r,
                "grund": [f"Runde {r} ({nk.hhmm(problem.start_der_runde(r))}–"
                          f"{nk.hhmm(problem.frist_der_runde(r))}) ist nicht lösbar – "
                          f"{len(slots)} Wagen für {groessen[r]} Belieferungen."]
                         + list(info.get("grund") or [])})

        spaet = 0
        for t in loesung["touren"]:
            tour_id += 1
            t["tour_id"] = tour_id
            t["farbe"] = FARBEN[(tour_id - 1) % len(FARBEN)]
            f = t.get("fahrer_idx")
            if f is not None:
                heimkehr[f] = t["ende_sek"]
                # SEIN ARBEITSTAG BEGINNT MIT SEINER ERSTEN TOUR – und nur mit ihr. Ab hier
                # zählt sein Feierabend (`Problem.feierabend`), nicht der eines Fahrers, der
                # heute früher aufgestanden ist.
                if f not in erster_start:
                    erster_start[f] = int(t["start_sek"])
                benutzt.add(f)
                # NUR ZÄHLEN, NICHT FLAGGEN. Ob dieser Wagen wirklich „zu spät" ist, steht hier
                # noch gar nicht fest: Zu spät ist nur, wer JEMANDEN AUFHÄLT – und das ist er
                # selbst, in SEINER nächsten Tour. Ob er in Runde r+1 überhaupt fährt, entscheidet
                # sich erst, wenn die gelöst ist. Das Flag setzt deshalb am Ende
                # `kennzahlen.spaet_heim_neu()` über die FERTIGE Lösung – die EINE Quelle, die auch
                # der Editor benutzt. Vorher trugen drei Touren ein rotes Warndreieck, obwohl ihre
                # Fahrer danach gar nichts mehr fuhren (vom Betriebsleiter gefunden, 14.07.2026).
                if t["ende_sek"] > (problem.start_der_runde(r + 1) - problem.wechselzeit
                                    if (r + 1) in runden
                                    else problem.feierabend(erster_start[f])):
                    spaet += 1
            alle_touren.append(t)
        nicht_zugeordnet += loesung["meta"].get("nicht_zugeordnet") or []
        zielwert += int(info.get("zielwert") or 0)

        offen = len(loesung["meta"].get("nicht_zugeordnet") or [])
        log(f"  Runde {r} ({nk.hhmm(problem.start_der_runde(r))}–"
            f"{nk.hhmm(problem.frist_der_runde(r))}): {groessen[r]:3} Belieferungen → "
            f"{len(loesung['touren'])} Touren, {len(benutzt)} Fahrer im Einsatz"
            # „kommen spät heim" – noch NICHT „fahren später los": Wer danach gar nicht mehr
            # rausfährt, hält niemanden auf. Das steht erst fest, wenn alle Runden gelöst sind.
            + (f" · {spaet} kommen nach dem Start der Folgerunde zurück" if spaet else "")
            + (f" · ⚠ {offen} passen NICHT ins Zeitfenster" if offen else ""))

    loesung = {
        "meta": {
            "tour_start_sek": problem.start_der_runde(1),
            "haltezeit_sek": problem.haltezeit,
            "time_factor": problem.time_factor,
            "arbeitszeit_sek": problem.arbeitszeit,
            # Wann der letzte Wagen im Hof stehen muss. OHNE dieses Feld kann der Routen-Editor
            # das Flag `spaet_heim` der LETZTEN Runde nicht nachrechnen: Dort gibt es keine
            # Folgerunde, deren Start die Grenze setzt – es zählt das Tagesende, und das kennt
            # nur das Problem-Objekt, das der Editor nicht hat.
            "tagesende_sek": problem.tagesende(),
            "max_tourdauer_sek": problem.max_tourdauer,
            "runden_starts_sek": list(problem.runden_starts),
            "runden_fristen_sek": list(problem.runden_fristen),
            "wechselzeit_sek": problem.wechselzeit,
            "rueckkehr_modus": modus,
            "prio_anteil": problem.prio_anteil,
            # WOMIT gerechnet wurde – nicht, was gerade im Formular steht. Ohne dieses Feld
            # zeigte das Cockpit unter „Letzter Lauf“ die AKTUELLE Combo-Auswahl an: Wer die
            # Prio-Quelle umstellte und noch nicht neu rechnete, dem behauptete die App, der
            # vorliegende Plan sei damit gerechnet worden. Ausgerechnet bei der Annahme, die
            # der Betrieb bestätigen muss („Zahlungsklasse = Prio“).
            "prio_quelle": getattr(config, "PRIO_QUELLE", "bedarf"),
            "leerlauf_gewicht": problem.leerlauf_gewicht,
            "fahrer_anzahl": len(benutzt),
            "nicht_zugeordnet": nicht_zugeordnet,
        },
        "depot": {"key": problem.depot["key"], "name": problem.depot["name"],
                  "lat": problem.depot["lat"], "lon": problem.depot["lon"]},
        "touren": alle_touren,
    }
    # Jetzt – und erst jetzt – steht fest, wer nach seiner Runde noch einmal rausfährt. Das
    # Flag `spaet_heim` (das rote Dreieck im Gantt) kommt deshalb aus der EINEN Quelle, die die
    # fertige Lösung sieht, und nicht aus der Runden-Schleife oben, die es nicht wissen kann.
    kennzahlen.spaet_heim_neu(loesung)
    loesung["meta"]["schichtplan_befunde"] = pruefe_schichtplan(problem, loesung)
    info = {"zielwert": zielwert, "status": "OK", "fahrer": len(benutzt),
            "schichtplan_befunde": loesung["meta"]["schichtplan_befunde"]}
    if nicht_zugeordnet:
        info["nicht_zugeordnet"] = len(nicht_zugeordnet)
    return ("OK", loesung, info)


def pruefe_schichtplan(problem, loesung) -> list:
    """Ist dieser Plan von echten Menschen fahrbar? Rechnet unabhängig nach.

    Die Rechnung selbst steht in kennzahlen.schichtplan_pruefen() – sie braucht nur die
    Lösung und ihre meta, kein Problem-Objekt. Das ist Absicht: Nur so kann auch der
    ROUTEN-EDITOR sie nach jedem Eingriff rufen. Solange sie hier festsaß, blieb
    meta.schichtplan_befunde nach jeder Umplanung auf dem Stand des letzten Solverlaufs –
    und die App meldete einen Plan als fahrbar, dessen Beladezeiten der Planer gerade
    zerstört hatte.
    """
    return kennzahlen.schichtplan_pruefen(loesung)
