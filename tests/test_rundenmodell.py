#!/usr/bin/env python3
"""Etappe 1 des Runden-Umbaus (13.07.2026), Solver-Seite: die Ladung ist raus.

Das Gegenstück zu tests/test_kapazitaet_raus.py (Host): Dort wird gegrept und die GUI
geprüft, hier wird WIRKLICH GERECHNET. Genau die drei Stellen, die beim Umbau erst NACH
dem Solverlauf geknallt hätten – und die deshalb kein Host-Test finden konnte:

  (1) ``routing.GetDimensionOrDie("Load")`` in _extract(): Die Dimension gibt es nicht mehr;
      GetDimensionOrDie WIRFT, sobald sie fehlt. Der Absturz käme nach der Rechenzeit, beim
      Extrahieren – und tours.json wäre schon geschrieben.
  (2) ``roh.append((node, ankunft, load_at))`` war ein TRIPEL, die Entpackung ebenfalls. Wer
      nur load_dim entfernt, bekommt einen ValueError – oder, schlimmer, jemand füllt load_at
      mit 0 auf und die Ladung steht überall auf 0.
  (3) common/validate.py: Der Block ``cap = caps.get(...); if cap is None: … continue`` musste
      ENTFERNT werden, nicht nur ``caps`` geleert. Sonst träfe JEDE Tour das ``continue`` und
      Prüfung 3 (Ankunftszeiten, Monotonie, Haltezeit, Zeitanker, Zeitfenster, MAX_TOURDAUER)
      wäre STILL übersprungen. Die Ausgabe sähe aus, als liefe alles.

Dazu der Vertrag, auf den sich alle anderen Dateien verlassen: Fahrzeuge OHNE 'kapazitaet',
Stopps OHNE 'ladung_nach', meta.nicht_zugeordnet OHNE 'bedarf', Node OHNE 'demand' (aber MIT
'prio').

Diese Datei prüft NUR den Kapazitäts-Umbau (Etappe 1) und ruft dafür bewusst weiterhin
`vrp.solve()` auf – den nackten Ein-Tour-je-Fahrzeug-Solver. Das Runden-Modell darüber
(Expansion, `loese_runden`, Fahrerfluss) hat seine eigene Suite: `tests/test_runden_solver.py`.
Die Trennung ist Absicht: Bricht hier etwas, liegt es an der Kapazität; bricht es dort, an den
Runden.

Braucht OR-Tools ⇒ läuft im Container:

    docker compose run --rm app python tests/test_rundenmodell.py

Exitcode 0 = alle Tests grün, sonst 1.
"""
import os
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _REPO)

import config  # noqa: E402

# Wie in test_zeitmodell.py: Der Produktiv-Default von 420 s je Lauf ist für eine Handvoll
# Knoten absurd – der Solver findet das Optimum sofort und wartet dann sieben Minuten ab.
config.SOLVER_LIMIT_MODE = "solutions"
config.SOLVER_LIMIT_SOLUTIONS = 50

from common import model, validate, vrp  # noqa: E402

_fehler = []


def check(bedingung, name):
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


def _matrix(n_kunden=8):
    """Depot + n Kunden auf einer Linie. Die Fahrzeuge haben KEINE 'kapazitaet' – genau so
    liefert common/dbmodel.py sie seit dem Umbau. Unter dem alten Code wäre schon
    _fahrzeug() mit einem KeyError gestorben."""
    keys = ["depot"] + [f"c:{i}" for i in range(1, n_kunden + 1)]
    pos = {k: i for i, k in enumerate(keys)}
    dur = [[abs(pos[a] - pos[b]) * 300 for b in keys] for a in keys]
    dist = [[abs(pos[a] - pos[b]) * 2000 for b in keys] for a in keys]

    # 'bedarf' = Belieferungen pro Tag (1…4), KEINE Menge. Die Summe (20) läge weit über
    # jeder alten Fahrzeugkapazität – dass EIN Fahrzeug trotzdem alle fährt, ist der Beweis,
    # dass die Ladung nichts mehr begrenzt.
    runden = [1, 2, 3, 4, 1, 2, 3, 4]
    prios = [1, 2, 3, 2, 1, 3, 2, 2]
    return {
        "meta": {"tour_start_sek": 28800, "haltezeit_sek": 300,
                 "max_tourdauer_sek": 12 * 3600},
        "depot": {"key": "depot", "name": "Depot", "adresse": "Depotstr. 1",
                  "lat": 52.5, "lon": 13.4},
        "vehicles": [{"id": 1, "name": "Wagen 1"}],
        "customers": [
            {"key": f"c:{i}", "id": i, "name": f"Kunde {i}", "adresse": f"Str. {i}",
             "lat": 52.5 + i * 0.05, "lon": 13.4,
             "bedarf": runden[(i - 1) % len(runden)],
             "prio": prios[(i - 1) % len(prios)]}
            for i in range(1, n_kunden + 1)
        ],
        "sync_points": [],
        "szenarien": {},
        "nodes": keys,
        "durations_sek": dur,
        "distanzen_m": dist,
    }


def _loese(m):
    p = model.load_from_matrix(m, enable_split=False, enable_sync=False)
    return p, vrp.solve(p)


# --- Struktur: der Vertrag zwischen den Dateien ------------------------------------

def test_modell_ohne_ladung():
    print("\n--- Das Modell kennt keine Ladung mehr ---")
    m = _matrix()
    try:
        p = model.load_from_matrix(m, enable_split=False, enable_sync=False)
    except KeyError as exc:
        check(False, f"load_from_matrix wirft KeyError bei Fahrzeug ohne 'kapazitaet': {exc}")
        return
    check(True, "load_from_matrix() nimmt ein Fahrzeug OHNE 'kapazitaet' an (kein KeyError)")

    check(all("kapazitaet" not in v for v in p.vehicles),
          "Problem.vehicles tragen keine 'kapazitaet'")
    check(not hasattr(p, "max_kapazitaet"),
          "Problem.max_kapazitaet() gibt es nicht mehr")

    kunden = [n for n in p.nodes if n.typ == "kunde"]
    check(not any(hasattr(n, "demand") for n in kunden),
          "Node hat kein Feld 'demand' mehr")
    check(all(hasattr(n, "prio") for n in kunden), "Node hat stattdessen 'prio'")
    # Die Prio kommt seit dem Lieferzeit-Modell aus der ZAHLUNGSKLASSE (config.PRIO_QUELLE),
    # nicht mehr aus der Spalte: Wer mehr zahlt, steht weiter vorn – und die
    # Zahlungsklasse IST der bedarf. Der alte Test prüfte die Spalte und wurde dadurch rot,
    # obwohl das Verhalten richtig ist. Geprüft wird in tests/test_runden_solver.py.
    prios = {n.key: n.prio for n in kunden}
    check(all(1 <= p <= 3 for p in prios.values()),
          f"jede Belieferung trägt eine Prio 1…3 (sind {sorted(set(prios.values()))})")

    # Die Expansion (Etappe 2): bedarf=4 ⇒ VIER Knoten, je einer pro Runde. Hier nur der
    # Vollständigkeit halber – ausführlich geprüft wird sie in tests/test_runden_solver.py.
    c4 = [n for n in kunden if n.key == "c:4"]
    check(len(c4) == 4,
          f"Kunde mit bedarf=4 erzeugt VIER Knoten (sind {len(c4)}) – einen je Runde")
    check(sorted(n.runde for n in c4) == [1, 2, 3, 4],
          f"…und zwar in den Runden {sorted(n.runde for n in c4)}")


def test_diagnose_ohne_kapazitaetsbilanz():
    print("\n--- diagnose() verspricht keine Kapazitätsprüfung mehr ---")
    p = model.load_from_matrix(_matrix(), enable_split=False, enable_sync=False)
    zeilen = " ".join(str(z) for z in vrp.diagnose(p))
    check("apazität" not in zeilen and "apazitaet" not in zeilen,
          f"keine Kapazitätsbilanz in diagnose() (ist: {zeilen[:160]})")


# --- Der Lauf: hier wäre der alte Code gestorben -----------------------------------

def test_solve_ohne_load_dimension():
    print("\n--- Der Solver rechnet – ohne Load-Dimension ---")
    m = _matrix()

    # Die Zusicherung, um die Gruppe B ausdrücklich gebeten hat: 'Load' darf nicht mehr in
    # routing.GetAllDimensionNames() stehen. Das routing-Objekt lebt nur INNERHALB von
    # solve(), deshalb wird die Fabrik kurz belauscht. Die ROUTING_*-Konstanten werden dabei
    # mitkopiert – _status_name() liest sie über dir(pywrapcp.RoutingModel).
    echt = vrp.pywrapcp.RoutingModel
    gesehen = []

    def spion(manager):
        rm = echt(manager)
        gesehen.append(rm)
        return rm

    for name in dir(echt):
        if name.startswith("ROUTING_"):
            setattr(spion, name, getattr(echt, name))

    vrp.pywrapcp.RoutingModel = spion
    try:
        p, (status, sol, info) = _loese(m)
    finally:
        vrp.pywrapcp.RoutingModel = echt

    check(status == "OK", f"solve() liefert eine Lösung (Status {status})")
    if status != "OK":
        return

    if gesehen:
        dims = list(gesehen[0].GetAllDimensionNames())
        check("Load" not in dims, f"die Dimension 'Load' existiert nicht mehr (sind {dims})")
        check("Time" in dims, "die Dimension 'Time' lebt weiter (sie trägt das Zeitmodell)")
    else:
        check(False, "das routing-Objekt konnte nicht belauscht werden (Spion griff nicht)")

    # Ein einziges Fahrzeug fährt ALLE Kunden. Unter dem alten Modell (Summe bedarf = 20,
    # Kapazität = 0 mangels Spalte) war genau das INFEASIBLE.
    touren = sol["touren"]
    gefahren = [s["ref_key"] for t in touren for s in t["stopps"] if s["stop_typ"] == "kunde"]
    check(sol["meta"]["nicht_zugeordnet"] == [],
          f"kein Kunde fällt weg (sind {len(sol['meta']['nicht_zugeordnet'])})")
    check(set(gefahren) == {f"c:{i}" for i in range(1, 9)},
          f"alle 8 Kunden werden beliefert, mit EINEM Wagen ({len(gefahren)} Stopps) – "
          f"die Ladung begrenzt nichts mehr")
    # Dieser Test ruft vrp.solve() DIREKT auf, also ohne die Runden-Klammer: Der nackte Solver
    # sieht die expandierten Knoten (20 Belieferungen) und fährt jeden einmal an. Dass er sie
    # dabei in die RICHTIGEN Runden legt, ist nicht seine Aufgabe – das macht loese_runden()
    # (geprüft in tests/test_runden_solver.py). Hier zählt nur: keine Ladung, kein Ausfall.
    check(len(gefahren) == 20,
          f"alle 20 Belieferungen werden gefahren (sind {len(gefahren)})")

    # (2) Das Tripel→Paar in _extract: Wäre die Entpackung schiefgegangen, stünde hier eine
    # kaputte oder fehlende Zeit. Und ein 0-Platzhalter für die Ladung darf nicht auftauchen.
    stopps = [s for t in touren for s in t["stopps"]]
    check(all(isinstance(s.get("ankunft_sek"), int) for s in stopps),
          "jeder Stopp hat eine ganzzahlige Ankunftszeit (die Entpackung stimmt)")
    check(all("ladung_nach" not in s for s in stopps),
          "KEIN Stopp trägt 'ladung_nach' – auch nicht als 0-Platzhalter")
    check(all("bedarf" not in e for e in sol["meta"]["nicht_zugeordnet"]),
          "meta.nicht_zugeordnet trägt kein 'bedarf' mehr")


def test_validate_prueft_wirklich_noch():
    """(3) Der gemeinste Fallstrick des ganzen Umbaus: Prüfung 3 darf NICHT still
    übersprungen werden. Wer statt des Blocks nur ``caps`` geleert hätte, bekäme für jede
    Tour ``cap is None`` → ``continue`` – und validate meldete brav 'alles in Ordnung'."""
    print("\n--- validate(): die Zeitprüfung läuft noch (sie war fast still weg) ---")
    p, (status, sol, info) = _loese(_matrix())
    if status != "OK":
        check(False, "kein Lauf zum Prüfen")
        return

    r = validate.validate_solution(p, sol)
    check(r.ok, f"die frische Lösung ist gültig (Befunde: {r.violations})")

    # Jetzt eine Tour absichtlich kaputtmachen: Ankunft rückwärts (nicht monoton).
    import copy
    kaputt = copy.deepcopy(sol)
    stopps = kaputt["touren"][0]["stopps"]
    stopps[-1]["ankunft_sek"] = stopps[0]["ankunft_sek"] - 3600
    r2 = validate.validate_solution(p, kaputt)
    check(any(v["check"] == 3 for v in r2.violations),
          "eine rückwärts laufende Ankunftszeit wird GEMELDET – Prüfung 3 ist nicht "
          "still übersprungen")

    # Und die Tourdauer-Grenze (Prüfung 2) lebt ebenfalls noch.
    #
    # ACHTUNG, hier lag der Test zuerst falsch: Er hatte `tour["dauer_sek"]` hochgesetzt –
    # ein Feld, das validate GAR NICHT LIEST. Das ist kein Versehen der Prüfung, sondern ihr
    # Zweck: Sie rekonstruiert die Dauer aus den Ankunftszeiten der Stopps, statt dem zu
    # glauben, was der Solver hingeschrieben hat (sonst fände sie nie einen Solver-Bug).
    # Also muss der Test die STOPPS verbiegen, nicht die Kennzahl. Der letzte Stopp wandert
    # weit nach hinten; dass damit auch Prüfung 3 anschlägt (Ankunft ≠ Abfahrt + Fahrzeit),
    # ist unvermeidlich – deshalb wird gezielt auf einen Befund von **Prüfung 2** geprüft
    # und nicht bloß auf `not ok`, was auch der falsche Befund erfüllt hätte.
    zu_lang = copy.deepcopy(sol)
    stopps = zu_lang["touren"][0]["stopps"]
    ueberzug = stopps[0]["ankunft_sek"] + p.max_tourdauer + 3600
    stopps[-1]["ankunft_sek"] = ueberzug
    stopps[-1]["abfahrt_sek"] = ueberzug
    r3 = validate.validate_solution(p, zu_lang)
    check(any(v["check"] == 2 for v in r3.violations),
          f"eine Tour über MAX_TOURDAUER wird von Prüfung 2 gemeldet "
          f"(Befunde: {[v['check'] for v in r3.violations]})")


def main():
    test_modell_ohne_ladung()
    test_diagnose_ohne_kapazitaetsbilanz()
    test_solve_ohne_load_dimension()
    test_validate_prueft_wirklich_noch()

    print()
    if _fehler:
        print(f"FEHLGESCHLAGEN: {len(_fehler)} Prüfung(en):")
        for f in _fehler:
            print("  - " + f)
        return 1
    print("ALLE TESTS GRÜN ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
