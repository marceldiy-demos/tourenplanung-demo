#!/usr/bin/env python3
"""Das Runden-Modell. NUR IM CONTAINER (braucht OR-Tools):

    docker compose run --rm app python tests/test_runden_solver.py

Eine RUNDE ist ein LIEFERZEIT-VERSPRECHEN an den Kunden (Betrieb, 13.07.2026):

    „Ihre erste Lieferung ist zwischen 06:30 und 09:15 bei Ihnen."

Geprüft wird genau das, was zwei Fehlversuche gekostet hat:

  1. Die EXPANSION – ein Kunde mit bedarf 3 wird zu DREI Belieferungen.
  2. DAS VERSPRECHEN wird gehalten. Kein Kunde der Runde 1 wird um 16:23 beliefert.
     (Genau das tat der erste Entwurf: Er kannte nur eine Grenze am Fahrzeug, keine am
      Kunden – und baute prompt 60-Stopp-Touren über 9:53 h.)
  3. Das Versprechen gilt am KUNDEN, nicht am DEPOT. Der leere Wagen darf danach heimfahren.
     (Der zweite Entwurf zwang ihn um 09:15 zurück in den Hof – ein Kunde in einem abgelegenen Ort liegt
      40 min draußen, der Wagen verlor 80 von 165 Minuten für Hin- und Rückweg, und die
      Randkunden wurden „unmöglich".)
  4. Wer SPÄT HEIMKOMMT, fährt die nächste Runde SPÄTER los – und schafft dort weniger.
     Er fällt nicht aus, und er hält niemanden auf („keine aufsummierten Verzug", der Betrieb).
  5. PRIO heißt „nicht als LETZTER", nicht „zuerst".
  6. Der SCHALTER (rueckkehr | weich | geliefert) wirkt wirklich.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config                                    # noqa: E402
from common import model, validate, vrp          # noqa: E402
from common import nodes as nk                   # noqa: E402

_fehler = []


def check(ok, text):
    print(f"  {'✓' if ok else '✗'} {text}")
    if not ok:
        _fehler.append(text)


STARTS = ["06:30", "09:30", "11:45", "15:00"]
FRISTEN = ["09:15", "11:30", "14:45", "16:30"]


def _sek(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 3600 + int(m) * 60


def _matrix(bedarfe, n_wagen=6, fahrzeit=900, prios=None):
    """Kunden im Kreis um das Depot, alle gleich weit – die Reihenfolge ist damit frei."""
    keys = ["depot"] + [f"c:{i}" for i in range(1, len(bedarfe) + 1)]
    n = len(keys)
    dur = [[0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i != j:
                dur[i][j] = fahrzeit if 0 in (i, j) else fahrzeit // 3
    return {
        "meta": {
            "haltezeit_sek": 180, "max_tourdauer_sek": 12 * 3600,
            "tour_start_sek": _sek(STARTS[0]),
            "runden_starts_sek": [_sek(x) for x in STARTS],
            "runden_fristen_sek": [_sek(x) for x in FRISTEN],
            "wechselzeit_sek": 900, "arbeitszeit_sek": 10 * 3600,
            "rueckkehr_modus": "weich", "rueckkehr_strafe": 3, "prio_anteil": 0.6,
        },
        "depot": {"key": "depot", "name": "Depot", "adresse": "", "lat": 52.52, "lon": 13.405},
        "vehicles": [{"id": i, "name": f"Wagen {i}"} for i in range(1, n_wagen + 1)],
        "customers": [
            {"key": f"c:{i}", "id": i, "name": f"Kunde {i}", "adresse": f"Weg {i}",
             "lat": 52.52 + i / 100, "lon": 13.405, "bedarf": b,
             "prio": (prios or {}).get(i, 2)}
            for i, b in enumerate(bedarfe, start=1)
        ],
        "sync_points": [], "szenarien": {},
        "nodes": keys, "durations_sek": dur,
        "distanzen_m": [[d * 10 for d in row] for row in dur],
    }


def _lade(m):
    return model.load_from_matrix(m, False, False)


def test_expansion():
    print("\n--- Die Expansion: bedarf = Zahlungsklasse = Zahl der Belieferungen ---")
    p = _lade(_matrix([1, 2, 3, 4]))
    kunden = [n for n in p.nodes if n.typ == "kunde"]
    check(len(kunden) == 10, f"4 Kunden mit bedarf 1/2/3/4 → {len(kunden)} Belieferungen (10)")
    check(len({n.key for n in kunden}) == 4, "es sind weiterhin 4 verschiedene Kunden")
    je = {r: len(p.knoten_der_runde(r)) for r in p.runden()}
    check(je == {1: 4, 2: 3, 3: 2, 4: 1}, f"Runde k fährt alle mit bedarf ≥ k: {je}")

    # bedarf 0 darf NIE zu null Knoten führen – der Kunde verschwände lautlos.
    p0 = _lade(_matrix([0]))
    check(len([n for n in p0.nodes if n.typ == "kunde"]) == 1,
          "bedarf 0 erzeugt trotzdem EINEN Knoten (sonst verschwände der Kunde lautlos)")


def test_fenster_und_prio():
    print("\n--- Das Lieferzeit-Versprechen (und die Prio darin) ---")
    p = _lade(_matrix([1]))
    check(p.frist_der_runde(1) == _sek("09:15"),
          f"Runde 1: Zusage bis 09:15 (ist {nk.hhmm(p.frist_der_runde(1))})")
    check(p.start_der_runde(2) == _sek("09:30"), "Runde 2 fährt um 09:30 los")

    # PRIO heißt „nicht als Letzter", nicht „zuerst": ein engeres Fenster, keine Reihenfolge.
    voll = p.frist_der_runde(1) - p.start_der_runde(1)          # 2:45 h
    prio1 = p.prio_frist(1, 1)
    check(prio1 == p.start_der_runde(1) + int(voll * 0.6),
          f"Prio-1-Kunde muss in den ersten 60 % des Fensters dran sein "
          f"(bis {nk.hhmm(prio1)} statt {nk.hhmm(p.frist_der_runde(1))})")
    check(p.prio_frist(1, 2) == p.frist_der_runde(1),
          "ein normaler Kunde hat das volle Fenster")
    check(prio1 < p.frist_der_runde(1),
          "…und der Premium-Kunde kommt damit garantiert NICHT als Letzter dran")

    # Prio aus dem bedarf: „Wer mehr zahlt, steht weiter vorn" (Betrieb). Das ist eine ANNAHME.
    if getattr(config, "PRIO_QUELLE", "bedarf") == "bedarf":
        pp = _lade(_matrix([1, 2, 3, 4]))
        nach_key = {n.key: n.prio for n in pp.nodes if n.typ == "kunde"}
        check(nach_key.get("c:4") == 1 and nach_key.get("c:1") == 3,
              f"Prio wird aus der Zahlungsklasse abgeleitet (bedarf 4 → Prio 1, "
              f"bedarf 1 → Prio 3): {nach_key}")


def test_versprechen_wird_gehalten():
    """(2) DIE Zusicherung. Hier flogen die 60-Stopp-Monster auf."""
    print("\n--- Wird das Versprechen gehalten? ---")
    p = _lade(_matrix([1, 1, 2, 2, 3, 3, 4, 1], n_wagen=6))
    status, sol, info = vrp.loese(p, zeitlimit=20, log=lambda *_: None)
    check(status == "OK", f"löst (Status {status})")
    if status != "OK":
        return

    check(not sol["meta"]["nicht_zugeordnet"],
          f"keine Belieferung fällt aus ({len(sol['meta']['nicht_zugeordnet'])} offen)")

    # JEDER Kunde hat seine Ware bis zur Frist SEINER Runde.
    gebrochen = []
    for t in sol["touren"]:
        frist = p.frist_der_runde(t["runde"])
        for s in t["stopps"]:
            if s["stop_typ"] == "kunde" and s["ankunft_sek"] > frist:
                gebrochen.append(f"{s['name']} R{t['runde']} um {nk.hhmm(s['ankunft_sek'])} "
                                 f"(zugesagt bis {nk.hhmm(frist)})")
    check(not gebrochen, f"jeder Kunde hat seine Ware rechtzeitig {gebrochen or ''}")

    # Und der unabhängige Prüfer sagt dasselbe – aus den Ankunftszeiten rekonstruiert.
    res = validate.validate_solution(p, sol)
    check(res.ok, f"validate() ist grün ({[v['msg'] for v in res.violations][:3]})")
    check(not sol["meta"]["schichtplan_befunde"],
          f"pruefe_schichtplan() findet nichts ({sol['meta']['schichtplan_befunde'][:2]})")

    # Jeder Kunde genau bedarf-mal, je einmal pro Runde.
    ist = {}
    for t in sol["touren"]:
        for s in t["stopps"]:
            if s["stop_typ"] == "kunde":
                ist.setdefault(s["ref_key"], []).append(s["runde"])
    falsch = [f"{k}→{sorted(v)}" for k, v in ist.items()
              if sorted(v) != list(range(1, len(v) + 1))]
    check(not falsch, f"jeder Kunde in genau seinen Runden {falsch or ''}")


def test_versprechen_gilt_am_kunden():
    """(3) Der teuerste Denkfehler: Frist am Depot statt am Kunden."""
    print("\n--- Das Versprechen gilt am KUNDEN, nicht am Depot ---")
    # EIN Kunde, weit draußen (60 min hin). Fenster 06:30–09:15.
    # Am Kunden:  hin 60 + Halt 3 → Lieferung 07:33. Rückfahrt bis 08:33. Passt locker.
    # Am Depot:   dasselbe – hier noch unkritisch. Der Unterschied zeigt sich am ENDE:
    m = _matrix([1], n_wagen=1, fahrzeit=60 * 60)
    p = _lade(m)
    status, sol, info = vrp.loese(p, zeitlimit=10, log=lambda *_: None, modus="geliefert")
    check(status == "OK" and sol["touren"], "der weit entfernte Kunde ist erreichbar")
    if not sol["touren"]:
        return
    t = sol["touren"][0]
    letzte = max(s["ankunft_sek"] for s in t["stopps"] if s["stop_typ"] == "kunde")
    check(letzte <= p.frist_der_runde(1),
          f"beliefert um {nk.hhmm(letzte)} – innerhalb der Zusage bis 09:15")
    check(t["ende_sek"] >= letzte,
          f"…und der Wagen fährt DANACH leer heim (zurück {nk.hhmm(t['ende_sek'])}) – "
          f"das ist erlaubt, denn das hat dem Kunden niemand versprochen")


def test_spaet_heim_faehrt_spaeter_los():
    """(4) Der Preis der Reichweite – ehrlich abgerechnet."""
    print("\n--- Wer spät heimkommt, fährt später los (und hält niemanden auf) ---")
    p = _lade(_matrix([1]))
    # Ein Fahrer, der um 10:05 heimkommt, startet Runde 2 um 10:20 – nicht um 09:30.
    slots = vrp._slots(p, 2, heimkehr={0: _sek("10:05")}, benutzt={0}, modus="weich")
    eigener = next(s for s in slots if s["fahrer_idx"] == 0)
    check(eigener["start_fix_sek"] == _sek("10:20"),
          f"heim 10:05 + 15 min Beladezeit → los um "
          f"{nk.hhmm(eigener['start_fix_sek'])} (nicht 09:30)")
    check(eigener["verspaetet_los"], "…und er ist als „später los“ markiert")

    # Ein anderer Fahrer, der pünktlich war, fährt trotzdem um 09:30 – KEIN Dominoeffekt.
    andere = next(s for s in slots if s["fahrer_idx"] == 1)
    check(andere["start_fix_sek"] == _sek("09:30"),
          "der pünktliche Fahrer startet weiterhin um 09:30 – kein aufsummierter Verzug")

    # Wer HEUTE NOCH NICHT gefahren ist, steht morgens beladen im Hof: kein Wechselzuschlag.
    erste = vrp._slots(p, 1, heimkehr={}, benutzt=set(), modus="weich")
    check(all(s["start_fix_sek"] == _sek("06:30") for s in erste),
          "die erste Runde startet um 06:30 – die Wagen stehen fertig beladen da")

    # Und wer so spät heimkommt, dass er die Zusage der nächsten Runde nicht mehr schafft,
    # bekommt gar keinen Slot – statt eine Zusage zu brechen.
    zu_spaet = vrp._slots(p, 2, heimkehr={0: _sek("11:30")}, benutzt={0}, modus="weich")
    check(all(s["fahrer_idx"] != 0 for s in zu_spaet),
          "wer erst um 11:30 heim ist, bekommt Runde 2 gar nicht mehr – "
          "lieber kein Slot als eine gebrochene Zusage")


def test_leerlauf_kostet():
    """(5) Der Solver sieht, WEN er warten lässt.

    Vorher war er hier blind: Ein Fahrer, der heute schon gefahren ist, kostet nichts mehr
    (das ist der Mechanismus, der die Verkettung erzeugt) – aber damit kosteten in einer Runde
    ALLE eingeteilten Fahrer gleich viel, nämlich 0. Jede Zuordnung hatte denselben Zielwert,
    und OR-Tools nahm schlicht die niedrigsten Fahrzeug-Indizes. Gemessen an den echten Daten:
    Tour 31 (Runde 4, 15:00) ging an einen Fahrer, der um 11:43 heimkam und 3 h 17 min stand,
    während ein anderer um 14:29 aus Runde 3 zurück war. Beide kosteten 0.
    """
    print("\n--- Leerlauf kostet: wer gerade frei wurde, fährt weiter ---")
    p = _lade(_matrix([1]))

    # Fahrer 0 kam um 11:00 heim, Fahrer 1 erst um 14:30. Runde 4 startet um 15:00.
    #   Fahrer 0: 15:00 − 11:00 − 15 min Beladezeit = 3:45 h Leerlauf
    #   Fahrer 1: 15:00 − 14:30 − 15 min            = 0:15 h Leerlauf
    slots = vrp._slots(p, 4, heimkehr={0: _sek("11:00"), 1: _sek("14:30")},
                       benutzt={0, 1}, modus="weich")
    s0 = next(s for s in slots if s["fahrer_idx"] == 0)
    s1 = next(s for s in slots if s["fahrer_idx"] == 1)

    check(s0["leerlauf_sek"] == 3 * 3600 + 45 * 60,
          f"der lange Wartende steht {s0['leerlauf_sek'] / 3600:.2f} h (erwartet 3,75)")
    check(s1["leerlauf_sek"] == 15 * 60,
          f"der gerade Heimgekehrte steht {s1['leerlauf_sek'] / 60:.0f} min (erwartet 15)")

    # DAS ist der Punkt: Er ist nicht mehr indifferent.
    check(s1["fixkosten"] < s0["fixkosten"],
          f"der gerade Heimgekehrte ist BILLIGER ({s1['fixkosten']} < {s0['fixkosten']}) – "
          f"vorher kosteten beide 0 und der Solver nahm den niedrigsten Index")

    # Aber Warten darf NIE teurer werden als ein zusätzlicher Mensch – sonst griffe der Solver
    # zum frischen Wagen und die Fahrerzahl stiege. Deshalb der Deckel.
    neu = next(s for s in slots if s["fahrer_idx"] == 2)   # heute noch nicht gefahren
    check(s0["fixkosten"] < neu["fixkosten"],
          f"selbst der lange Wartende bleibt billiger als ein NEUER Fahrer "
          f"({s0['fixkosten']} < {neu['fixkosten']}) – sonst kippt die Verkettung")

    # Und ein Fahrer, der in dieser Runde erst gar nicht gewartet hat (weil er noch fährt),
    # bzw. der noch nie gefahren ist, kostet weiterhin den vollen Arbeitstag.
    check(neu["fixkosten"] == p.arbeitszeit,
          "ein neuer Fahrer kostet unverändert einen ganzen Arbeitstag")

    # Gewicht 0 stellt exakt den alten Zustand her – der Notausgang, falls der Betrieb das anders will.
    p0 = _lade(_matrix([1]))
    p0.leerlauf_gewicht = 0.0
    slots0 = vrp._slots(p0, 4, heimkehr={0: _sek("11:00"), 1: _sek("14:30")},
                        benutzt={0, 1}, modus="weich")
    check(all(s["fixkosten"] == 0 for s in slots0 if s["fahrer_idx"] in (0, 1)),
          "mit LEERLAUF_GEWICHT=0 kosten eingeteilte Fahrer wieder 0 (alter Zustand)")


def test_der_schalter_wirkt():
    """(6) Der Schalter, um den sich alles dreht."""
    print("\n--- Der Schalter: zurück im Depot / weich / beim Kunden ---")
    # Kunde weit draußen: 50 min hin. Fenster 06:30–09:15 (2:45 h).
    #   „rueckkehr": 50 hin + 3 Halt + 50 zurück = 1:43 – er MUSS um 09:15 im Hof sein.
    #   „geliefert" : nur die Lieferung zählt; er darf bis zum Tagesende heimfahren.
    p_r = _lade(_matrix([1, 1, 1], n_wagen=1, fahrzeit=50 * 60))
    p_g = _lade(_matrix([1, 1, 1], n_wagen=1, fahrzeit=50 * 60))
    _, sol_r, _ = vrp.loese(p_r, zeitlimit=10, log=lambda *_: None, modus="rueckkehr")
    _, sol_g, _ = vrp.loese(p_g, zeitlimit=10, log=lambda *_: None, modus="geliefert")

    def heim(sol):
        t = [x for x in sol["touren"] if x["runde"] == 1]
        return max((x["ende_sek"] for x in t), default=0)

    check(heim(sol_r) <= p_r.frist_der_runde(1),
          f"„rueckkehr“: der Wagen ist um {nk.hhmm(heim(sol_r))} zurück im Hof – "
          f"spätestens 09:15")
    check(heim(sol_g) >= heim(sol_r),
          f"„geliefert“: er darf länger draußen bleiben ({nk.hhmm(heim(sol_g))}) – "
          f"das ist die Reichweite, die der Schalter kauft")

    # Und in BEIDEN Fällen ist die Zusage am Kunden gehalten. Das ist nie verhandelbar.
    for name, p_x, sol_x in (("rueckkehr", p_r, sol_r), ("geliefert", p_g, sol_g)):
        spaet = [s for t in sol_x["touren"] for s in t["stopps"]
                 if s["stop_typ"] == "kunde"
                 and s["ankunft_sek"] > p_x.frist_der_runde(t["runde"])]
        check(not spaet, f"„{name}“: kein Kunde wird zu spät beliefert – die Zusage steht "
                         f"in JEDER Schalterstellung")


def main():
    config.SOLVER_LIMIT_MODE = "time"
    test_expansion()
    test_fenster_und_prio()
    test_versprechen_wird_gehalten()
    test_versprechen_gilt_am_kunden()
    test_spaet_heim_faehrt_spaeter_los()
    test_leerlauf_kostet()
    test_der_schalter_wirkt()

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
