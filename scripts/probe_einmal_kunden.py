#!/usr/bin/env python3
"""Probe: Was kostet die 09:00-Zusage an Kunden, die nur EINMAL am Tag beliefert werden?

DIE FRAGE DER BETRIEBSLEITUNG:

    „es gibt einige Kunden die zwar nur einmal beliefert werden das aber aufgrund der mengen
     erst nach start der 2. runde ist – dann ist das ja eine entscheidungsvorlage. dann müsste
     das programm die touren neu berechnen und schauen was sich routentechnisch optimieren
     lässt wenn ich dann z.B. sage fahrer 2 fährt die route 1 bis 12:00 weil er keine route 2
     hat."

WARUM DAS DIE RICHTIGE FRAGE IST – und warum sie NICHT am Fahrer hängt:

  Eine Runde ist ein LIEFERZEIT-VERSPRECHEN AM KUNDEN. „Fahrer 2 darf bis 12:00 fahren" allein
  bringt deshalb GAR NICHTS: Seine Kunden haben eine Zusage bis 09:00, und die bricht er dann.
  Es bringt nur etwas, wenn es Kunden gibt, deren Zusage später liegen DARF.

  Und genau die gibt es: **Alle Kunden mit bedarf = 1 werden nur EINMAL am Tag beliefert.**
  Sie stehen alle in Runde 1 und tragen damit heute die Zusage „bis 09:00" – obwohl sie den
  ganzen Tag keine zweite Lieferung bekommen. Für sie ist die frühe Frist womöglich gar keine
  Zusage, sondern nur eine Nebenwirkung davon, dass sie in Runde 1 stecken.

  Erst wenn ihre Zusage später liegt, kann ein Fahrer OHNE Folgerunde länger unterwegs sein –
  dann ergibt sich Toms „Fahrer 2 fährt bis 12:00" von selbst, ohne eine einzige gebrochene
  Zusage. Der Fahrer ist die FOLGE, der Kunde ist die URSACHE.

WAS DIE PROBE MISST: dieselbe Rechnung, nur mit späterer Frist für die Einmal-Kunden.
Alles andere bleibt, wie es in der .env steht.

    docker compose run --rm app python scripts/probe_einmal_kunden.py [frist_hhmm] [sekunden]

Beispiel:  ... probe_einmal_kunden.py 12:00 420
"""
import sys
import time

sys.path.insert(0, "/app")
import config                                     # noqa: E402
from common import dbmodel, vrp                    # noqa: E402
from common import kennzahlen                     # noqa: E402
from common import nodes as nk                    # noqa: E402

FRIST = sys.argv[1] if len(sys.argv) > 1 else "12:00"
ZEITLIMIT = int(sys.argv[2]) if len(sys.argv) > 2 else config.SOLVER_LIMIT_TIME_S


def _frist_sek(text):
    h, m = text.split(":")
    return int(h) * 3600 + int(m) * 60


def _kennzahlen(sol, titel):
    touren = sol["touren"]
    km = sum(t.get("distanz_m", 0) for t in touren) / 1000.0
    fahrer = sol["meta"].get("fahrer_anzahl")
    bel = sum(1 for t in touren for s in t["stopps"] if s["stop_typ"] == "kunde")
    einzel = kennzahlen.einzeltour_fahrer(sol)
    spaet = sum(1 for t in touren if t.get("spaet_heim"))
    befunde = sol["meta"].get("schichtplan_befunde") or []
    offen = sol["meta"].get("nicht_zugeordnet") or []
    print(f"\n{titel}")
    print(f"  Fahrer:           {fahrer}")
    print(f"  Touren:           {len(touren)}")
    print(f"  Strecke:          {km:.0f} km")
    print(f"  Belieferungen:    {bel}")
    print(f"  nicht zugeordnet: {len(offen)}")
    print(f"  Schichtplan:      {len(befunde)} Befund(e)")
    print(f"  spät heim:        {spaet}")
    print(f"  nur EINE Tour:    {len(einzel)} Fahrer "
          f"({', '.join(e['fahrer'] for e in einzel) if einzel else '–'})")
    return {"fahrer": fahrer, "km": km, "touren": len(touren), "bel": bel,
            "einzel": len(einzel), "spaet": spaet, "befunde": len(befunde)}


def _einmal_keys(problem):
    """Wer wird nur EINMAL am Tag beliefert?

    Der Knoten kennt seinen `bedarf` nicht – der ist in der Expansion aufgegangen (ein Kunde
    mit bedarf 3 wird zu DREI Knoten mit demselben ref_key). Genau daran erkennt man ihn: Wer
    nur einen einzigen Knoten hat, wird nur einmal beliefert.
    """
    aus = {}
    for n in problem.nodes:
        if n.typ == "kunde":
            aus[n.key] = aus.get(n.key, 0) + 1
    return {k for k, n in aus.items() if n == 1}


def _problem():
    """Dasselbe Problem wie der echte Solver – nicht ein nachgebautes.
    (solver-agent/vrp_solver.py:39 macht genau diesen Aufruf.)"""
    return dbmodel.load_from_db(enable_split=False, enable_sync=False)


def main():
    problem = _problem()

    keys = _einmal_keys(problem)
    einmal = [n for n in problem.nodes if n.typ == "kunde" and n.key in keys]
    print(f"Kunden, die nur EINMAL am Tag beliefert werden: "
          f"{len({n.key for n in einmal})} "
          f"({len(einmal)} Belieferungen – sie stehen alle in Runde 1)")
    print(f"Ihre Zusage heute:  bis {nk.hhmm(problem.frist_der_runde(1))}")
    print(f"Ihre Zusage in der Probe: bis {FRIST}")
    print(f"Solver-Zeitlimit: {ZEITLIMIT} s je Lauf – zwei Läufe, das dauert.\n")

    t0 = time.time()
    status, vorher, _info = vrp.loese(problem, zeitlimit=ZEITLIMIT)
    if status != "OK":
        print(f"\n  ABBRUCH: Der erste Lauf hat keine Lösung ({status}). "
              f"Ohne Vergleichsbasis ist jede Zahl wertlos.")
        return 1
    a = _kennzahlen(vorher, f"HEUTE – alle Runde-1-Kunden bis "
                            f"{nk.hhmm(problem.frist_der_runde(1))}")

    # Die Einmal-Kunden bekommen eine eigene, spätere Zusage. `_fenster()` liest `zf_bis`
    # bereits – heute allerdings nur, um das Fenster ENGER zu machen (min). Für die Probe
    # setzen wir die Frist direkt, damit sichtbar wird, was der Wert BEWIRKT.
    ziel = _frist_sek(FRIST)
    problem2 = _problem()
    keys2 = _einmal_keys(problem2)

    # Die Einmal-Kunden bekommen die spätere Zusage; alle anderen Runde-1-Kunden behalten ihre
    # harte Frist – als EIGENES zf_bis, damit das aufgeweitete Rundenfenster sie nicht mitzieht.
    n_geaendert, harte = 0, 0
    alte_frist = problem.frist_der_runde(1)
    for n in problem2.nodes:
        if n.typ != "kunde" or n.runde != 1:
            continue
        if n.key in keys2:
            n.zf_bis = ziel
            n.prio = 0          # ohne Prio-Fenster – sonst zieht die Prio-Frist sie zurück
            n_geaendert += 1
        else:
            n.zf_bis = alte_frist
            harte += 1

    # `_fenster()` rechnet `bis = min(prio_frist(runde), zf_bis)` – die Rundenfrist muss also
    # aufgehen, sonst zieht sie die späte Zusage wieder auf 09:00 zurück. Die harte Zusage der
    # übrigen Kunden steht jetzt an IHREM Knoten und bleibt davon unberührt.
    problem2.runden_fristen_sek = list(problem2.runden_fristen_sek)
    problem2.runden_fristen_sek[0] = max(problem2.runden_fristen_sek[0], ziel)

    print(f"\n… {n_geaendert} Belieferungen bekommen die Zusage bis {FRIST}, "
          f"{harte} behalten ihre harte Zusage bis {nk.hhmm(alte_frist)}. Zweiter Lauf …")
    status2, nachher, _info2 = vrp.loese(problem2, zeitlimit=ZEITLIMIT)
    if status2 != "OK":
        print(f"\n  Der zweite Lauf findet KEINE Lösung ({status2}) – mit der späteren\n"
              f"  Zusage geht es also NICHT auf. Das ist ein Ergebnis, kein Fehler.")
        return 1
    b = _kennzahlen(nachher, f"WENN die Einmal-Kunden bis {FRIST} Zeit haben")

    print("\n" + "=" * 72)
    print("DIE ENTSCHEIDUNGSVORLAGE")
    print("=" * 72)
    print(f"  Fahrer:        {a['fahrer']:>5}  →  {b['fahrer']:<5}  "
          f"({b['fahrer'] - a['fahrer']:+d})")
    print(f"  Strecke:       {a['km']:>5.0f}  →  {b['km']:<5.0f}  km "
          f"({b['km'] - a['km']:+.0f})")
    print(f"  Touren:        {a['touren']:>5}  →  {b['touren']:<5}")
    print(f"  nur eine Tour: {a['einzel']:>5}  →  {b['einzel']:<5}  Fahrer")
    print(f"  spät heim:     {a['spaet']:>5}  →  {b['spaet']:<5}")
    print(f"  Belieferungen: {a['bel']:>5}  →  {b['bel']:<5}   (muss gleich bleiben!)")
    if a["bel"] != b["bel"] or b["befunde"]:
        print("\n  ⚠ ACHTUNG: Belieferungen verloren oder Befunde – dieser Lauf ist NICHT "
              "vergleichbar.")
    print(f"\n  Zu klären: Dürfen die {len({n.key for n in einmal})} Kunden, die nur einmal "
          f"am Tag beliefert werden,\n  später als {nk.hhmm(problem.frist_der_runde(1))} "
          f"beliefert werden? Wenn ja, ist das der Preis, den die\n  frühe Zusage heute kostet.")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
