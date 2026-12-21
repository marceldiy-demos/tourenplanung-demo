#!/usr/bin/env python3
# solver-agent/vrp_solver.py – CLI-Einstieg des Solver-Agenten.
# Lädt das Problem (Fixture oder DB), löst mit OR-Tools (common/vrp.py),
# validiert (common/validate.py) und schreibt die Lösung im Output-Vertrag.
#
#   python solver-agent/vrp_solver.py --mode base --input fixtures/mini_matrix.json
#   python solver-agent/vrp_solver.py --mode full --source db
import argparse
import json
import sys
from pathlib import Path

import config
from common import atomar
from common import model, validate as validate_mod
from common import nodes as nk
from common import vrp
from common import handarbeit
from common import zeitpruefung


def load_matrix(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def build_problem(args):
    # Split und Sync sind seit dem Runden-Umbau ABGESCHALTET (Etappe 1): In den echten
    # Betriebsdaten kommt beides nicht vor (uebergabepunkte.csv ist leer, kein Kunde ist
    # gesplittet), und ohne Ladekapazität ist ein Split („Bedarf > größte Kapazität")
    # definitionslos. Der Code in model/vrp bleibt stehen, die Schleifen laufen über
    # leere Listen. --mode wirkt deshalb derzeit nicht.
    if args.source == "fixture":
        m = load_matrix(args.input)
        return model.load_from_matrix(m, enable_split=False, enable_sync=False)
    elif args.source == "db":
        # WP8: DB-Loader (Kunden/Fahrzeuge/Sync/Matrix aus Postgres).
        from common import dbmodel
        return dbmodel.load_from_db(enable_split=False, enable_sync=False)
    raise ValueError(f"Unbekannte Quelle: {args.source}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="OpenTour – VRP-Solver")
    ap.add_argument("--source", choices=["fixture", "db"], default="fixture")
    ap.add_argument("--input", default="fixtures/mini_matrix.json",
                    help="Matrix-JSON bei --source fixture")
    ap.add_argument("--mode", choices=["base", "full"], default="full",
                    help="ohne Wirkung: Split & Sync sind seit dem Runden-Umbau abgeschaltet")
    ap.add_argument("--output", default="output/tours.json")
    ap.add_argument("--no-validate", action="store_true")
    args = ap.parse_args(argv)

    problem = build_problem(args)
    for w in problem.warnings:
        print(f"⚠ Modell: {w}", file=sys.stderr)

    # DER RAHMEN ZUERST: Widersprechen sich die eingestellten Zusagen UNTEREINANDER?
    #
    # Das braucht keine Karte und keine Matrix, nur die Uhrzeiten – und es ist die Frage, die
    # am 14.07.2026 sieben Minuten Rechenzeit und einen Abbruch mit Fehlercode gekostet hat:
    # Der Tagesstart wanderte auf 06:00, das Tagesende hängt daran (Start R1 + Arbeitszeit) und
    # rutschte auf 16:00 – hinter der 16:30-Zusage der vierten Runde. Der Widerspruch stand die
    # ganze Zeit in der Einstellung.
    #
    # ABGEBROCHEN WIRD HIER NICHT. Ein Rahmen-Konflikt macht einen Plan nicht zwingend
    # unmöglich (er kürzt nur das Fenster auf den Feierabend), und die Entscheidung, ob
    # trotzdem gerechnet wird, gehört dem Planer – nicht dem Programm.
    rahmen = zeitpruefung.pruefe_rahmen(problem)
    for b in rahmen:
        marke = "✖" if b.get("hart") else "⚠"
        print(f"{marke} Zusagen widersprechen sich: {b['text']}", file=sys.stderr)
        for h in b.get("hebel") or []:
            print(f"     → {h}", file=sys.stderr)

    # Zeitvorgaben je Kunde – ein unerfüllbares Fenster nach 7 Minuten Rechenzeit zu
    # entdecken, hilft niemandem.
    zeit_befunde = zeitpruefung.pruefe(problem)
    for b in zeit_befunde:
        marke = "✖" if b.get("hart") else "⚠"
        print(f"{marke} Zeitvorgabe: {b['text']}", file=sys.stderr)
    if zeit_befunde:
        print(f"Zeit-Vorprüfung: {zeitpruefung.zusammenfassung(zeit_befunde)}", file=sys.stderr)

    # RUNDEN-MODELL: Runde für Runde, nacheinander. Es gibt KEINEN Fahrerfluss mehr – wer
    # schon gefahren ist, kostet nichts mehr, und die Fahrerzahl fällt von selbst heraus.
    # Siehe den großen Block in common/vrp.py („DAS RUNDEN-MODELL“).
    print(f"Runden-Modell: {len([n for n in problem.nodes if n.typ == 'kunde'])} Belieferungen "
          f"an {len({n.key for n in problem.nodes if n.typ == 'kunde'})} Kunden, "
          f"{len(problem.vehicles)} Wagen")
    print(f"Rückkehr-Modus: {problem.rueckkehr_modus}  ·  Prio-Anteil "
          f"{problem.prio_anteil:.0%} des Fensters  ·  Fenster: "
          + " · ".join(f"R{r} {nk.hhmm(problem.start_der_runde(r))}–"
                       f"{nk.hhmm(problem.frist_der_runde(r))}"
                       for r in problem.runden()))
    status, solution, info = vrp.loese(problem, zeitlimit=config.SOLVER_LIMIT_TIME_S)
    if status == "INFEASIBLE":
        print(f"KEINE LÖSUNG (OR-Tools-Status: {info.get('status')}) – Diagnose:")
        for g in info["grund"]:
            print(f"  • {g}")
        # Der Rahmen-Konflikt gehört in die Diagnose, nicht nur oben ins Protokoll: Wer hier
        # liest, warum nichts herauskam, muss den Grund SEHEN – und nicht 200 Zeilen weiter
        # oben suchen. Meist ist er die ganze Antwort.
        for b in rahmen:
            if b.get("hart"):
                print(f"  • {b['text']}")
                for h in b.get("hebel") or []:
                    print(f"      → {h}")
        return 2
    print(f"OR-Tools-Status: {info.get('status')}")
    print(f"Fahrer: {info.get('fahrer')}")

    # Ist der Plan von echten Menschen fahrbar? Der Solver weiß es nicht – er hat vier VRPs
    # gelöst und kennt keine Fahrer. Diese Prüfung rechnet unabhängig nach (Beladezeit
    # zwischen zwei Touren, Arbeitstag, Überlappung). Ein Befund hier ist ein BLOCKER:
    # ein Plan, den niemand fahren kann, ist keiner.
    befunde = info.get("schichtplan_befunde") or []
    if befunde:
        print(f"✖ {len(befunde)} Befund(e) im Schichtplan – der Plan ist NICHT fahrbar:")
        for b in befunde:
            print(f"  • {b}")

    # Zurückgestellte Kunden sind KEIN Nebenbefund – sie bekommen keine Lieferung.
    nicht_zu = (solution.get("meta") or {}).get("nicht_zugeordnet") or []
    if nicht_zu:
        print(f"⚠ {len(nicht_zu)} Belieferung(en) NICHT zugeordnet:")
        for k in nicht_zu:
            runde = f" (Runde {k['runde']})" if k.get("runde") else ""
            print(f"  • {k['name']} ({k['ref_key']}){runde}: {k['grund']}")

    Path(args.output).parent.mkdir(parents=True, exist_ok=True)

    # HANDARBEIT NICHT LAUTLOS ÜBERSCHREIBEN.
    #
    # Passiert am 13.07.2026: Tom hat um 23:03 und 23:15 im Routen-Editor umgeplant
    # (Tour 31 einem anderen Fahrer gegeben). Ein Solverlauf, der um 23:08 gestartet war,
    # endete um 23:15:47 – 42 Sekunden nach seiner letzten Speicherung – und schrieb
    # tours.json neu. Seine Arbeit war weg, ohne ein Wort.
    #
    # Der Solver DARF überschreiben (das ist sein Zweck), aber nicht spurlos: Wer von Hand
    # geplant hat, bekommt seine Version gesichert und wird darauf hingewiesen.
    handarbeit.sichern(args.output, "Der neue Solverlauf")

    # Kein indent (siehe run_pipeline.py): rein maschinell gelesene Datei, Pretty-Printing
    # kostete +150 % Dateigröße ohne Nutzen.
    #
    # ATOMAR (common/atomar.py) – und das ist hier keine Kosmetik: `open(…, "w")` braucht
    # Schreibrecht AN DER DATEI. Der Container lief bis zum 14.07. als root und hinterließ
    # root-eigene Dateien im Ausgabeordner; die GUI (als Nutzer) kam danach nicht mehr an sie
    # heran. Wer die Datei ERSETZT statt sie zu überschreiben, braucht nur das Verzeichnis –
    # und hinterlässt nie eine halb geschriebene tours.json, wenn der Lauf abbricht.
    atomar.schreibe_json(args.output, solution)
    n_touren = len(solution["touren"])
    n_kunden = sum(1 for t in solution["touren"] for s in t["stopps"]
                   if s["stop_typ"] == "kunde")
    print(f"OK: {info.get('fahrer')} Fahrer, {n_touren} Touren, {n_kunden} Belieferungen, "
          f"Zielwert {info.get('zielwert')} → {args.output}")

    if not args.no_validate:
        res = validate_mod.validate_solution(problem, solution)
        print(res.summary())
        if not res.ok:
            return 3
    if befunde:
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
