#!/usr/bin/env python3
"""Tests für das Zeitmodell (Etappe 2+3 des UX-Umbaus, 12.07.2026).

Geprüft wird genau das Versprechen des Zeitmodells: eine Zeit setzen, den Rest rechnen lassen.

  (a) Anker 'abfahrt'   – Depot-Abfahrt steht fest, alles wird vorwärts gerechnet.
  (b) Anker 'rueckkehr' – Depot-Rückkehr steht fest, die Abfahrt wird rückwärts gerechnet.
                          Das Fahrzeug muss SO SPÄT WIE MÖGLICH losfahren – sonst steht es
                          morgens sinnlos herum. (Der Finalizer, nicht SetSpanCostCoefficient:
                          der würde jede Fahrsekunde auf diesem Fahrzeug doppelt bepreisen und
                          die Tour leerräumen.)
  (c) feste Ankunft je Kunde
  (d) Zeitfenster je Kunde – und, wenn es unerfüllbar ist: Kunde begründet zurückgestellt
      statt INFEASIBLE für den ganzen Lauf.

Dazu die beiden Fallen, die den Umbau sonst still zerstören:
  - Split-Kunde: BEIDE Teilknoten tragen das Zeitfenster, und sie entfallen nur GEMEINSAM.
  - Sync-Zielkunde: bekommt KEINE Disjunktion (das zerrisse das Pickup&Delivery-Paar) –
    ein Widerspruch dort bleibt hart und muss von diagnose() benannt werden.

Braucht OR-Tools ⇒ läuft im Container:

    docker compose run --rm app python tests/test_zeitmodell.py
"""
import os
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _REPO)

import config  # noqa: E402

# Der Produktiv-Default sind 420 s Rechenzeit JE LAUF (mit gutem Grund, siehe config.py).
# Für vier Knoten ist das absurd – der Solver findet das Optimum in Millisekunden und wartet
# dann sieben Minuten ab. Hier deshalb nach Lösungsanzahl statt nach Zeit begrenzen.
config.SOLVER_LIMIT_MODE = "solutions"
config.SOLVER_LIMIT_SOLUTIONS = 50

from common import model, nodes as nk, vrp, zeitpruefung  # noqa: E402

_fehler = []


def check(bedingung, name):
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


def _matrix():
    """Depot + 3 Kunden auf einer Linie. Fahrzeiten so gewählt, dass man im Kopf rechnen kann:
    depot→c1 = 10 min, c1→c2 = 10 min, c2→c3 = 10 min, alles symmetrisch, c1→c3 = 20 min."""
    keys = ["depot", "c:1", "c:2", "c:3"]
    pos = {"depot": 0, "c:1": 1, "c:2": 2, "c:3": 3}
    n = len(keys)
    dur = [[abs(pos[a] - pos[b]) * 600 for b in keys] for a in keys]     # 10 min je Schritt
    dist = [[abs(pos[a] - pos[b]) * 5000 for b in keys] for a in keys]   # 5 km je Schritt
    return {
        "meta": {"tour_start_sek": 28800,      # 08:00
                 "haltezeit_sek": 600,          # 10 min
                 "max_tourdauer_sek": 12 * 3600},
        "depot": {"key": "depot", "name": "Depot", "lat": 52.5, "lon": 13.4},
        "vehicles": [{"id": 1, "name": "Fz-1"}],          # keine Ladekapazität mehr
        # 'bedarf' = Belieferungen pro Tag (1…4), KEINE Menge – und damit die Zahl der Knoten,
        # die ein Kunde im Modell bekommt.
        #
        # Hier steht überall 1, und zwar mit Absicht: Diese Suite prüft das ZEITANKER-Modell
        # (Abfahrt/Rückkehr je Fahrzeug, Zeitfenster je Kunde) und ruft dafür `vrp.solve()`
        # direkt auf, ohne die Runden-Klammer. Ein Kunde mit bedarf 2 brächte einen zweiten
        # Knoten mit – „alle 3 Kunden fahren mit" wären dann plötzlich 4 Stopps, und der Test
        # wäre rot, ohne dass am Zeitmodell irgendetwas falsch wäre. Die Runden prüft
        # tests/test_runden_solver.py.
        "customers": [
            {"key": "c:1", "id": 1, "name": "Kunde 1", "lat": 52.6, "lon": 13.4, "bedarf": 1},
            {"key": "c:2", "id": 2, "name": "Kunde 2", "lat": 52.7, "lon": 13.4, "bedarf": 1},
            {"key": "c:3", "id": 3, "name": "Kunde 3", "lat": 52.8, "lon": 13.4, "bedarf": 1},
        ],
        "sync_points": [],
        "szenarien": {},
        "nodes": keys,
        "durations_sek": dur,
        "distanzen_m": dist,
    }


def _loese(m, mode_full=False):
    p = model.load_from_matrix(m, enable_split=mode_full, enable_sync=mode_full)
    return p, vrp.solve(p)


def _tour_zeiten(sol):
    t = sol["touren"][0]
    return t["stopps"][0]["ankunft_sek"], t["stopps"][-1]["ankunft_sek"]


def test_anker_abfahrt():
    print("\n--- (a) Anker 'abfahrt': vorwärts rechnen ---")
    m = _matrix()
    m["vehicles"][0].update({"anker_typ": "abfahrt", "anker_zeit": "09:30"})
    p, (status, sol, info) = _loese(m)
    check(status == "OK", "Lösung gefunden")
    start, ende = _tour_zeiten(sol)
    check(start == nk.hhmm_sek("09:30"),
          f"Abfahrt exakt 09:30 (ist {nk.hhmm(start)})")
    # Fahrt: depot→c1→c2→c3 = 3×10 min, zurück c3→depot = 30 min ⇒ 60 min.
    # Halt: 3 Kunden × 10 min = 30 min. Tourdauer also 1:30 h.
    check(ende == start + 90 * 60, f"Rückkehr 1:30 h später (ist {nk.hhmm(ende)})")
    t = sol["touren"][0]
    check(t["anker"]["typ"] == "abfahrt" and t["anker"]["zeit_sek"] == nk.hhmm_sek("09:30"),
          "Anker steht in tours.json")
    check(t["start_sek"] == start and t["ende_sek"] == ende,
          "start_sek/ende_sek gefüllt (der Editor rechnet daran weiter)")


def test_anker_rueckkehr():
    print("\n--- (b) Anker 'rueckkehr': rückwärts rechnen, so spät wie möglich losfahren ---")
    m = _matrix()
    m["vehicles"][0].update({"anker_typ": "rueckkehr", "anker_zeit": "16:00"})
    p, (status, sol, info) = _loese(m)
    check(status == "OK", "Lösung gefunden")
    start, ende = _tour_zeiten(sol)
    check(ende <= nk.hhmm_sek("16:00"),
          f"Rückkehr spätestens 16:00 (ist {nk.hhmm(ende)})")
    # Die Tour dauert 1:30 h ⇒ Abfahrt muss 14:30 sein. Ohne den Finalizer würde der Solver
    # um 08:00 losfahren und 6,5 h am Depot herumstehen – gleich teuer, aber unsinnig.
    check(start == nk.hhmm_sek("14:30"),
          f"Abfahrt so spät wie möglich: 14:30 (ist {nk.hhmm(start)})")
    check(ende == nk.hhmm_sek("16:00"), f"Rückkehr trifft 16:00 (ist {nk.hhmm(ende)})")
    # Und die Tour ist NICHT leergeräumt (das wäre der SetSpanCostCoefficient-Fehler):
    kunden = [s for s in sol["touren"][0]["stopps"] if s["stop_typ"] == "kunde"]
    check(len(kunden) == 3, f"alle 3 Kunden fahren mit (ist {len(kunden)})")


def test_fix_ankunft():
    print("\n--- (c) feste Ankunft je Kunde ---")
    m = _matrix()
    m["customers"][1]["fix_ankunft"] = "10:00"     # Kunde 2 exakt um 10:00
    p, (status, sol, info) = _loese(m)
    check(status == "OK", "Lösung gefunden")
    stopps = {s["ref_key"]: s for s in sol["touren"][0]["stopps"]}
    check(stopps["c:2"]["ankunft_sek"] == nk.hhmm_sek("10:00"),
          f"Kunde 2 exakt um 10:00 (ist {nk.hhmm(stopps['c:2']['ankunft_sek'])})")
    check(stopps["c:2"].get("fix_ankunft_sek") == nk.hhmm_sek("10:00"),
          "feste Ankunft steht am Stopp in tours.json (Editor/PDF können sie anzeigen)")


def test_zeitfenster():
    print("\n--- (d) Zeitfenster je Kunde ---")
    m = _matrix()
    m["customers"][2]["zeitfenster_von"] = "11:00"   # Kunde 3 erst ab 11:00
    m["customers"][2]["zeitfenster_bis"] = "12:00"
    p, (status, sol, info) = _loese(m)
    check(status == "OK", "Lösung gefunden")
    stopps = {s["ref_key"]: s for s in sol["touren"][0]["stopps"]}
    an = stopps["c:3"]["ankunft_sek"]
    check(nk.hhmm_sek("11:00") <= an <= nk.hhmm_sek("12:00"),
          f"Kunde 3 im Fenster 11:00–12:00 beliefert (ist {nk.hhmm(an)})")
    check(stopps["c:3"].get("zf_von_sek") == nk.hhmm_sek("11:00")
          and stopps["c:3"].get("zf_bis_sek") == nk.hhmm_sek("12:00"),
          "Zeitfenster steht am Stopp in tours.json")


def test_unerfuellbar_wird_zurueckgestellt():
    print("\n--- (d2) unerfüllbares Fenster: Kunde zurückgestellt, KEIN INFEASIBLE ---")
    m = _matrix()
    # Kunde 3 liegt 30 min vom Depot entfernt, Start 08:00 ⇒ frühestens 08:30 dort.
    # Fenster 08:00–08:10 ist nicht zu schaffen.
    m["customers"][2]["zeitfenster_von"] = "08:00"
    m["customers"][2]["zeitfenster_bis"] = "08:10"
    p, (status, sol, info) = _loese(m)
    check(status == "OK", "Lauf scheitert NICHT (früher: INFEASIBLE für alle 3 Kunden)")

    nicht_zu = sol["meta"]["nicht_zugeordnet"]
    check(len(nicht_zu) == 1 and nicht_zu[0]["ref_key"] == "c:3",
          f"genau Kunde 3 zurückgestellt (ist {[k['ref_key'] for k in nicht_zu]})")
    check("frühestens" in nicht_zu[0]["grund"],
          f"mit Grund im Klartext: {nicht_zu[0]['grund']!r}")
    gefahren = {s["ref_key"] for s in sol["touren"][0]["stopps"]}
    check("c:1" in gefahren and "c:2" in gefahren,
          "die anderen beiden Kunden werden normal beliefert")

    # Und die Vorprüfung sagt es VOR dem Lauf.
    befunde = zeitpruefung.pruefe(p)
    check(len(befunde) == 1 and befunde[0]["ref_key"] == "c:3",
          "Vorprüfung findet denselben Kunden – ohne 7 Minuten zu rechnen")
    check(befunde[0]["hart"] is False,
          "und weiß, dass er zurückgestellt werden kann (kein harter Abbruch)")


def test_kunde_ohne_zeitbedingung_faellt_nie_weg():
    print("\n--- Sicherung: ohne Zeitbedingung wird kein Kunde weggelassen ---")
    m = _matrix()
    p, (status, sol, info) = _loese(m)
    check(status == "OK", "Lösung gefunden")
    check(sol["meta"]["nicht_zugeordnet"] == [],
          "keine Disjunktion ohne Zeitbedingung ⇒ niemand fällt weg")
    check(len({s["ref_key"] for s in sol["touren"][0]["stopps"] if s["stop_typ"] == "kunde"}) == 3,
          "alle 3 Kunden beliefert")


def test_split_faellt_nur_gemeinsam():
    print("\n--- Falle 1: Split-Kunde – Fenster auf BEIDEN Teilen, entfällt nur GEMEINSAM ---")
    m = _matrix()
    m["vehicles"] = [{"id": 1, "name": "Fz-1"}, {"id": 2, "name": "Fz-2"}]
    m["customers"][2]["zeitfenster_von"] = "08:00"
    m["customers"][2]["zeitfenster_bis"] = "08:10"     # unerfüllbar (s. o.)
    # Ein Split ist seit dem Runden-Umbau MENGENLOS: zwei identische Knoten, die von zwei
    # verschiedenen Fahrzeugen angefahren werden müssen. Teil-Mengen gibt es nicht mehr
    # (ein Split war definiert als „Bedarf > größte Fahrzeugkapazität“ – ohne Kapazität ist
    # der Begriff definitionslos).
    m["szenarien"] = {"split": [{"kunde_key": "c:3", "teil1": None, "teil2": None}]}
    p, (status, sol, info) = _loese(m, mode_full=True)

    # Beide Teilknoten müssen das Fenster tragen – sonst dürfte die halbe Lieferung es reißen.
    teile = [n for n in p.nodes if n.key == "c:3"]
    check(len(teile) == 2, "Split erzeugt zwei Knoten")
    check(all(n.zf_bis == nk.hhmm_sek("08:10") for n in teile),
          "BEIDE Teilknoten tragen das Zeitfenster")

    check(status == "OK", "Lauf scheitert nicht")
    gefahren = [s for t in sol["touren"] for s in t["stopps"] if s["ref_key"] == "c:3"]
    check(len(gefahren) == 0, f"Split-Kunde komplett zurückgestellt (nicht halb) – "
                              f"gefahrene Teile: {len(gefahren)}")
    nicht_zu = [k["ref_key"] for k in sol["meta"]["nicht_zugeordnet"]]
    check(nicht_zu.count("c:3") == 1, "genau einmal in nicht_zugeordnet gemeldet")


def test_sync_zielkunde_bleibt_hart():
    print("\n--- Falle 2: Sync-Zielkunde – keine Disjunktion, Diagnose muss es sagen ---")
    m = _matrix()
    m["vehicles"] = [{"id": 1, "name": "Fz-1"}, {"id": 2, "name": "Fz-2"}]
    m["sync_points"] = [{"key": "s:1", "id": 1, "name": "Übergabe", "lat": 52.65, "lon": 13.4,
                         "menge": 10, "ziel_kunde_key": "c:3"}]
    m["nodes"] = ["depot", "c:1", "c:2", "c:3", "s:1"]
    n = len(m["nodes"])
    pos = {"depot": 0, "c:1": 1, "c:2": 2, "c:3": 3, "s:1": 1}
    m["durations_sek"] = [[abs(pos[a] - pos[b]) * 600 for b in m["nodes"]] for a in m["nodes"]]
    m["distanzen_m"] = [[abs(pos[a] - pos[b]) * 5000 for b in m["nodes"]] for a in m["nodes"]]
    m["szenarien"] = {"sync": [{"sync_key": "s:1", "menge": 10, "ziel_kunde_key": "c:3"}]}
    # Zielkunde c:3 bekommt ein unerfüllbares Fenster.
    m["customers"][2]["zeitfenster_von"] = "08:00"
    m["customers"][2]["zeitfenster_bis"] = "08:10"

    p = model.load_from_matrix(m, enable_split=True, enable_sync=True)
    befunde = zeitpruefung.pruefe(p)
    ziel = [b for b in befunde if b["ref_key"] == "c:3"]
    check(len(ziel) == 1, "Vorprüfung findet den Zielkunden")
    check(ziel[0]["hart"] is True,
          "und markiert ihn als HART – er kann nicht zurückgestellt werden (P&D-Paar)")

    status, sol, info = vrp.solve(p)
    if status == "INFEASIBLE":
        gruende = " ".join(info["grund"])
        check("c:3" in gruende,
              "diagnose() nennt den schuldigen Kunden im Klartext statt nur 'INFEASIBLE'")
        check("Übergabe" in gruende or "zurückgestellt" in gruende or "zerriss" in gruende,
              "und erklärt, warum er nicht zurückgestellt werden kann")
    else:
        # Falls OR-Tools doch eine Lösung findet: dann darf c:3 NICHT fehlen.
        gefahren = {s["ref_key"] for t in sol["touren"] for s in t["stopps"]}
        check("c:3" in gefahren,
              "Sync-Zielkunde wurde NICHT stillschweigend weggelassen")


def test_widerspruch_wird_verworfen():
    print("\n--- Robustheit: unsinnige Eingaben verwerfen, nicht abstürzen ---")
    m = _matrix()
    m["customers"][0]["zeitfenster_von"] = "14:00"
    m["customers"][0]["zeitfenster_bis"] = "09:00"      # Fenster endet vor seinem Beginn
    m["customers"][1]["zeitfenster_von"] = "quatsch"
    m["vehicles"][0].update({"anker_typ": "irgendwas", "anker_zeit": "08:00"})
    p = model.load_from_matrix(m, enable_split=False, enable_sync=False)

    c1 = next(n for n in p.nodes if n.key == "c:1")
    check(c1.zf_von is None and c1.zf_bis is None, "verdrehtes Fenster verworfen")
    check(any("endet vor seinem Beginn" in w for w in p.warnings), "…mit Warnung")
    c2 = next(n for n in p.nodes if n.key == "c:2")
    check(c2.zf_von is None, "unlesbare Uhrzeit verworfen")
    check(any("keine Uhrzeit" in w for w in p.warnings), "…mit Warnung")
    check(p.vehicles[0]["anker_typ"] == "", "unbekannter Anker-Typ verworfen")
    check(any("unbekannt" in w for w in p.warnings), "…mit Warnung")

    status, sol, info = vrp.solve(p)
    check(status == "OK", "und der Lauf läuft trotzdem (mit Standardzeiten)")


def main():
    test_anker_abfahrt()
    test_anker_rueckkehr()
    test_fix_ankunft()
    test_zeitfenster()
    test_unerfuellbar_wird_zurueckgestellt()
    test_kunde_ohne_zeitbedingung_faellt_nie_weg()
    test_split_faellt_nur_gemeinsam()
    test_sync_zielkunde_bleibt_hart()
    test_widerspruch_wird_verworfen()

    print()
    if _fehler:
        print(f"FEHLGESCHLAGEN ({len(_fehler)}):")
        for f in _fehler:
            print("  - " + f)
        return 1
    print("ALLES GRÜN")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
