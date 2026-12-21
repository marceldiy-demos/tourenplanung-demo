#!/usr/bin/env python3
"""Der Fahrer, der nur EINE Tour fährt – und das Flag, das nach einer Umplanung log.

Betriebsleiter, 14.07.2026 (sein „kritischer Fehler"): „route 20 und 15 – beide fahrer würden nur
diese eine tour fahren und hätten sonst nichts. bevor ich 2 fahrer nur so fahren lasse, nehme
ich die touren und verteile die auf alle anderen 2er-touren … und ich kann auf die beiden
fahrer 10 und 5 verzichten."

DIE APP HAT DAS NICHT GESAGT. Sie hat das Gegenteil gesagt:
  * `fahrer_schichten()` meldete für genau diese beiden Menschen **Leerlauf 0:00 h** – die
    kleinste Zahl der ganzen Tabelle für den teuersten Fall. Der „Leerlauf" ist die Zeit
    ZWISCHEN zwei Touren, und wer nur eine fährt, hat kein Dazwischen.
  * `schichtplan_pruefen()` meldete **0 Befunde**, grün. Und das ist richtig: Der Plan IST
    fahrbar. Er ist nur teuer. Deshalb gehört der Befund zu den SCHWACHSTELLEN.
  * `teure_touren()` erwischte Tour 15 zufällig (56 km/Kunde), Tour 20 aber nicht (5,2 km je
    Kunde – völlig unauffällig, und trotzdem ein ganzer Fahrertag).

Kein Absturz, kein roter Test – nur eine plausible Zahl, die in die falsche Richtung zeigt.
Genau die Sorte Fehler, gegen die dieses Projekt gebaut ist.

Dazu die zweite Familie derselben Krankheit: `tour.spaet_heim` (das rote Dreieck im Gantt)
setzte NUR der Solver. `grep -c spaet_heim common/editor.py` = 0. Nach einer Umplanung zeigte
der Gantt die Dreiecke des letzten Solverlaufs.

    python3 tests/test_schwachstellen.py

Exitcode 0 = alle Tests grün, sonst 1. Braucht weder Docker noch OSRM noch OR-Tools – und
GENAU DAS wird hier auch geprüft (test_kennzahlen_bleibt_matrixfrei).
"""
import copy
import json
import os
import subprocess
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _REPO)

from common import editor      # noqa: E402
from common import kennzahlen  # noqa: E402

_fehler = []
TOURS = os.path.join(_REPO, "output", "tours.json")
HANDARBEIT = os.path.join(_REPO, "output", "backups",
                          "handarbeit_20260714T071031.json")


def check(bedingung, name):
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


def lade(pfad):
    with open(pfad, encoding="utf-8") as fh:
        return json.load(fh)


# --- Synthetische Lösung: drei Fahrer, einer davon fährt nur eine Tour --------------------
#
# Zwei Runden (06:30→09:15 · 09:30→11:30), Beladezeit 15 min, Arbeitstag 10 h ⇒ Tagesende
# 16:30. Fahrer 1 fährt beide Runden, Fahrer 2 fährt beide, Fahrer 3 fährt NUR Runde 1.

R1_START, R1_FRIST = 6 * 3600 + 1800, 9 * 3600 + 900
R2_START, R2_FRIST = 9 * 3600 + 1800, 11 * 3600 + 1800
WECHSEL, ARBEIT = 900, 10 * 3600
TAGESENDE = R1_START + ARBEIT


def _tour(tid, runde, fahrer_idx, start, ende, kunden=3, km=30):
    """Eine Tour mit Depot–Kunden–Depot. Ankunft des letzten Kunden = ende − 10 min."""
    stopps = [{"seq": 0, "stop_typ": "depot", "ref_key": "depot", "name": "Depot",
               "lat": 52.52, "lon": 13.405, "ankunft_sek": start, "abfahrt_sek": start}]
    for i in range(kunden):
        an = start + 600 * (i + 1)
        stopps.append({"seq": i + 1, "stop_typ": "kunde", "ref_key": f"c:{tid}{i}",
                       "name": f"Kunde {tid}-{i}", "adresse": "", "lat": 52.52 + i / 100,
                       "lon": 13.405 + i / 100, "ankunft_sek": min(an, ende - 600),
                       "abfahrt_sek": min(an, ende - 600) + 180, "runde": runde, "prio": 2})
    stopps.append({"seq": kunden + 1, "stop_typ": "depot", "ref_key": "depot",
                   "name": "Depot", "lat": 52.52, "lon": 13.405,
                   "ankunft_sek": ende, "abfahrt_sek": ende})
    return {"tour_id": tid, "runde": runde, "fahrer": f"Fahrer {fahrer_idx + 1}",
            "fahrer_idx": fahrer_idx, "vehicle_name": f"Wagen {fahrer_idx + 1}",
            "farbe": "#2a78d6", "start_sek": start, "ende_sek": ende,
            "dauer_sek": ende - start, "fahrzeit_sek": (ende - start) - kunden * 180,
            "haltezeit_sek": kunden * 180, "wartezeit_sek": 0,
            "distanz_m": km * 1000, "stopps": stopps, "geometrie": []}


def frische_loesung():
    return {
        "meta": {
            "tour_start_sek": R1_START, "haltezeit_sek": 180, "time_factor": 1.0,
            "arbeitszeit_sek": ARBEIT, "tagesende_sek": TAGESENDE,
            "runden_starts_sek": [R1_START, R2_START],
            "runden_fristen_sek": [R1_FRIST, R2_FRIST],
            "wechselzeit_sek": WECHSEL, "rueckkehr_modus": "geliefert",
            "prio_anteil": 0.6, "fahrer_anzahl": 3, "nicht_zugeordnet": [],
            "schichtplan_befunde": [],
        },
        "depot": {"key": "depot", "name": "Depot", "lat": 52.52, "lon": 13.405},
        "touren": [
            _tour(1, 1, 0, R1_START, R1_START + 5400),          # Fahrer 1, Runde 1
            _tour(2, 1, 1, R1_START, R1_START + 6000),          # Fahrer 2, Runde 1
            _tour(3, 1, 2, R1_START, R1_START + 6600, kunden=2, km=110),   # Fahrer 3: NUR die
            _tour(4, 2, 0, R2_START, R2_START + 5400),          # Fahrer 1, Runde 2
            _tour(5, 2, 1, R2_START, R2_START + 5400),          # Fahrer 2, Runde 2
        ],
    }


# --- (1) Der Befund, der gefehlt hat -----------------------------------------------------

def test_einzeltour_fahrer_findet_wer_nur_eine_tour_faehrt():
    sol = frische_loesung()
    treffer = kennzahlen.einzeltour_fahrer(sol)
    check(len(treffer) == 1, f"genau ein Einzeltour-Fahrer gefunden ({len(treffer)})")
    if not treffer:
        return
    e = treffer[0]
    check(e["fahrer"] == "Fahrer 3", f"es ist der Richtige ({e['fahrer']})")
    check(e["tour_id"] == 3 and e["runde"] == 1, "Tour und Runde stehen dabei")
    check(e["kunden"] == 2 and len(e["kundennamen"]) == 2,
          "die Stopps stehen dabei (2 Kunden)")
    check(e["km"] == 110.0, f"seine Kilometer stehen dabei ({e['km']})")
    # KEIN `spart_fahrer`-Feld mehr: Ob sein Wegfall wirklich einen Menschen spart, weiß erst
    # editor.tour_aufloesen() – NACH der Rechnung. An den echten Daten ließ sich von seinen
    # 14 Stopps kein einziger umhängen; „spart 1 Fahrer“ wäre dort schlicht gelogen gewesen.
    check("spart_fahrer" not in e,
          "die Funktion VERSPRICHT keinen gesparten Fahrer (das weiß erst das Auflösen)")
    check(e["frist"] == R1_FRIST and e["luecke"] is not None,
          "sein Lieferfenster steht dabei (Frist + Luft)")
    check(0 < e["auslastung"] < 100, f"seine Auslastung ist eine echte Zahl "
                                     f"({e['auslastung']:.0f} %)")
    check(e["andere_touren"] == 2,
          f"die anderen Touren seiner Runde sind gezählt ({e['andere_touren']})")
    check(e["andere_luft"] > 0, "die freie Zeit in deren Lieferfenster steht dabei "
                                f"({e['andere_luft'] // 60} min)")

    # Und die EIGENSCHAFT, nicht die Fahrernummer: Wer zwei Touren fährt, taucht nicht auf.
    namen = {e["fahrer"] for e in treffer}
    for g in kennzahlen.fahrer_schichten(sol):
        soll = len(g["touren"]) == 1
        check((g["fahrer"] in namen) == soll,
              f"{g['fahrer']} ({len(g['touren'])} Tour(en)) steht "
              f"{'zu Recht' if soll else 'zu Recht NICHT'} in der Liste")


def test_die_kennzahl_luegt_und_der_befund_deckt_es_auf():
    """Der Kern der Sache: Ausgerechnet für den Einzeltour-Fahrer meldet der „Leerlauf" 0:00.

    Diese Prüfung ist bewusst so gebaut, dass sie die LÜGE festhält (und nicht etwa fordert,
    dass die Zahl sich ändert – vrp._slots rechnet einen eigenen, gleichnamigen Leerlauf in die
    Fixkosten, und eine dritte fast gleichnamige Zahl wäre genau der Fehler dieses Projekts).
    Sie fordert stattdessen: Wo die Kennzahl nichts sagen kann, MUSS der Befund reden.
    """
    sol = frische_loesung()
    einer = [g for g in kennzahlen.fahrer_schichten(sol) if g["einzeltour"]]
    check(len(einer) == 1, "fahrer_schichten markiert den Einzeltour-Fahrer (`einzeltour`)")
    check(einer and einer[0]["leerlauf"] == 0,
          "sein Leerlauf zwischen Touren ist 0:00 – die Zahl KANN ihn nicht zeigen")
    check(bool(kennzahlen.einzeltour_fahrer(sol)),
          "…und genau deshalb meldet ihn einzeltour_fahrer() als Schwachstelle")


def test_der_plan_bleibt_fahrbar_der_befund_gehoert_nicht_in_schichtplan_pruefen():
    """Ein Plan mit einem Einzeltour-Fahrer ist FAHRBAR – er ist nur teuer.

    Würde der Befund in schichtplan_pruefen() wandern, meldete die App „der Plan ist nicht
    fahrbar" für einen Plan, den man ohne Weiteres fahren kann. Damit wäre die einzige rote
    Meldung, auf die es ankommt, entwertet.
    """
    sol = frische_loesung()
    check(kennzahlen.schichtplan_pruefen(sol) == [],
          "schichtplan_pruefen bleibt grün (der Plan ist fahrbar)")
    check(len(kennzahlen.einzeltour_fahrer(sol)) == 1,
          "der Befund steht trotzdem – als Schwachstelle, nicht als Fahrbarkeits-Fehler")


def test_gegen_die_echten_daten():
    """Gegen den echten Plan – aber ohne an einer Fahrernummer zu kleben.

    Geprüft wird die EIGENSCHAFT (genau eine Tour), nicht „Fahrer 9 und 11": Der nächste
    Solverlauf vergibt andere Nummern, das Problem bleibt dasselbe.
    """
    for pfad, was in ((TOURS, "output/tours.json"),
                      (HANDARBEIT, "der Zwischenstand aus der Handarbeit")):
        if not os.path.exists(pfad):
            print(f"  (übersprungen: {was} fehlt)")
            continue
        sol = lade(pfad)
        treffer = kennzahlen.einzeltour_fahrer(sol)
        soll = {g["fahrer"] for g in kennzahlen.fahrer_schichten(sol)
                if len(g["touren"]) == 1}
        check({e["fahrer"] for e in treffer} == soll,
              f"{was}: genau die Fahrer mit EINER Tour werden gemeldet "
              f"({', '.join(sorted(soll)) or 'keiner'})")
        for e in treffer:
            check(e["kunden"] > 0 and e["km"] > 0,
                  f"{was}: {e['fahrer']} – Tour {e['tour_id']} (Runde {e['runde']}), "
                  f"{e['kunden']} Kunden, {e['km']} km, Auslastung {e['auslastung']:.0f} %")
        # Und der Beweis, dass die alten Zahlen ihn NICHT zeigen konnten:
        for g in kennzahlen.fahrer_schichten(sol):
            if g["einzeltour"]:
                check(g["leerlauf"] == 0,
                      f"{was}: {g['fahrer']} steht mit Leerlauf 0:00 in der Fahrer-Tabelle – "
                      f"deshalb braucht es den Befund")


# --- (2) Das Flag, das nach einer Umplanung log ------------------------------------------

def test_spaet_heim_regel_stimmt_mit_dem_solver_ueberein():
    """Die Regel steht jetzt in kennzahlen – sie muss dasselbe sagen wie der Solver.

    Sonst hätte das Projekt zwei Wahrheiten über dieselbe rote Markierung: eine im Gantt nach
    dem Rechnen, eine nach dem Umplanen. Gerechnet wird gegen die ECHTE tours.json, weil nur
    dort die letzte Runde vorkommt – der Fall, den man beim Nachbauen verliert.
    """
    if not os.path.exists(TOURS):
        print("  (übersprungen: output/tours.json fehlt)")
        return
    sol = lade(TOURS)
    kopie = copy.deepcopy(sol)
    kennzahlen.spaet_heim_neu(kopie)

    # KEIN Vergleich mit den Flags IN der Datei mehr: Die kann aus einem älteren Lauf stammen
    # (und tat es – sie trug drei Dreiecke, die es nicht geben darf). Geprüft wird die REGEL.
    #
    # ZU SPÄT IST NUR, WER JEMANDEN AUFHÄLT – und das ist er selbst, in SEINER nächsten Tour.
    # Der Betriebsleiter hat das gefunden: „beide Routen sind nicht zu spät, weil ja keine weiteren
    # Routen folgen." Drei von dreizehn Dreiecken standen über Fahrern, die danach nichts mehr
    # fuhren. Eine App, die dreimal umsonst warnt, wird beim vierten Mal nicht mehr geglaubt.
    from collections import defaultdict
    runden_je_fahrer = defaultdict(set)
    for t in kopie["touren"]:
        if t.get("fahrer_idx") is not None and t.get("runde"):
            runden_je_fahrer[t["fahrer_idx"]].add(int(t["runde"]))

    falsch = [t["tour_id"] for t in kopie["touren"]
              if t.get("spaet_heim")
              and not any(r > int(t["runde"]) for r in runden_je_fahrer[t["fahrer_idx"]])]
    check(not falsch,
          f"kein Dreieck über einem Fahrer, der danach gar nicht mehr fährt "
          f"(sonst: {falsch})")

    n = sum(1 for t in kopie["touren"] if t.get("spaet_heim"))
    check(all(any(r > int(t["runde"]) for r in runden_je_fahrer[t["fahrer_idx"]])
              for t in kopie["touren"] if t.get("spaet_heim")),
          f"jedes der {n} Dreiecke gehört zu einem Fahrer, der danach WIRKLICH noch rausfährt")

    letzte = max(int(t["runde"]) for t in sol["touren"] if t.get("runde"))
    check(any(t.get("runde") == letzte for t in kopie["touren"]),
          f"…und die letzte Runde ({letzte}) war dabei – dort folgt keine Runde mehr, "
          f"also kann dort per Definition niemand aufgehalten werden")


def test_spaet_heim_letzte_runde_haengt_am_tagesende():
    """DIE LETZTE TOUR EINES FAHRERS BEKOMMT KEIN DREIECK – auch wenn sie spät heimkommt.

    Der Betriebsleiter, 14.07.2026: „außerdem sind auch beide Routen nicht zu spät, weil ja keine
    weiteren Routen folgen."

    Er hat recht, und das war der Fehler in der alten Regel: Sie fragte nur „kommt er nach dem
    nächsten Rundenstart heim?" – nicht, ob er überhaupt noch eine Tour hat. Drei von dreizehn
    Dreiecken standen über Fahrern, die danach nichts mehr fuhren. ZU SPÄT IST NUR, WER JEMANDEN
    AUFHÄLT, und das ist er selbst, in SEINER nächsten Tour.

    Wer zu lange fährt, ist dadurch nicht aus dem Blick: Das ist der ARBEITSZEIT-Deckel, und den
    meldet `schichtplan_pruefen()`. Zwei verschiedene Fragen, zwei verschiedene Antworten.
    """
    sol = frische_loesung()
    letzte = sol["touren"][-1]                      # Fahrer 2, Runde 2 – seine EINZIGE Tour
    letzte["ende_sek"] = TAGESENDE + 600            # 10 min über den Feierabend
    check(kennzahlen.spaet_heim_neu(sol, [letzte]) == 0,
          "eine Tour, nach der NICHTS mehr folgt, bekommt KEIN Dreieck – sie hält niemanden auf")
    check(letzte.get("spaet_heim") is None, "…das Flag steht nicht")

    # Aber der Arbeitstag ist trotzdem nicht egal: Wer zu lange fährt, wird gemeldet – nur eben
    # als das, was es ist (Arbeitszeit), nicht als „hält die nächste Runde auf".
    letzte["ende_sek"] = TAGESENDE + 4 * 3600
    befunde = kennzahlen.schichtplan_pruefen(sol)
    check(any("Arbeitstag" in b for b in befunde),
          f"…wohl aber über den Arbeitszeit-Deckel ({[b for b in befunde if 'Arbeitstag' in b][:1]})")

    # Ein Fahrer MIT Folgetour dagegen bekommt sein Dreieck – daran ändert sich nichts.
    sol2 = frische_loesung()
    erste = next(t for t in sol2["touren"]
                 if any(x["fahrer_idx"] == t["fahrer_idx"] and x["runde"] > t["runde"]
                        for x in sol2["touren"]))
    erste["ende_sek"] = kennzahlen.spaet_heim_grenze(sol2, erste["runde"]) + 600
    check(kennzahlen.spaet_heim_neu(sol2, [erste]) == 1,
          "wer danach NOCH fährt und zu spät heimkommt, bekommt sehr wohl eins")

    # Ohne meta.tagesende_sek (alte tours.json) bleibt die Datei lesbar.
    alt = frische_loesung()
    alt["meta"].pop("tagesende_sek")
    check(kennzahlen.tagesende_sek(alt) == TAGESENDE,
          "eine alte Datei ohne tagesende_sek bleibt lesbar (Rundenstart 1 + Arbeitszeit)")

    # Weiß niemand, wann Feierabend ist, wird NICHTS behauptet – auch nichts gelöscht.
    blind = frische_loesung()
    for feld in ("tagesende_sek", "arbeitszeit_sek"):
        blind["meta"].pop(feld, None)
    b_letzte = blind["touren"][-1]
    b_letzte["spaet_heim"] = True
    check(kennzahlen.spaet_heim_grenze(blind, 2) is None,
          "ohne Tagesende ist die Grenze unbekannt (None)")
    kennzahlen.spaet_heim_neu(blind, [b_letzte])
    check(b_letzte.get("spaet_heim") is True,
          "…und ein vorhandenes Flag bleibt unangetastet – nichts behaupten, nichts löschen")


def test_spaet_heim_nach_editor_eingriff_neu_gerechnet():
    """VORHER ROT: fahrer_kette_neu() schrieb start_sek/ende_sek neu und ließ das Flag stehen.

    Fahrer 1 übernimmt die Runde-1-Tour von Fahrer 3 (2 Kunden, weit draußen). Er kommt dadurch
    so spät heim, dass er für Runde 2 zu spät dran ist – das Dreieck MUSS erscheinen. Und Tour 3
    trug vorher fälschlich ein Dreieck: Es MUSS verschwinden.
    """
    sol = frische_loesung()
    # Tour 1 (Fahrer 1) endet früh; wir setzen ihr ein veraltetes Flag – so, wie es nach einer
    # Umplanung im Editor stehenblieb.
    t1 = next(t for t in sol["touren"] if t["tour_id"] == 1)
    t1["spaet_heim"] = True
    grenze = kennzahlen.spaet_heim_grenze(sol, 1)
    check(grenze == R2_START - WECHSEL,
          f"Grenze für Runde 1 = Start Runde 2 − Beladezeit ({grenze})")
    check(t1["ende_sek"] < grenze, "Tour 1 kommt in Wahrheit rechtzeitig heim")

    def fake_fahrzeiten(punkte):
        """4 min / 2 km je Kante – deterministisch, kein OSRM."""
        n = len(punkte)
        return ([[0 if i == j else 240 for j in range(n)] for i in range(n)],
                [[0 if i == j else 2000 for j in range(n)] for i in range(n)])

    ok, meldungen = editor.fahrer_kette_neu(sol, 0, fahrzeit_fn=fake_fahrzeiten)
    check(ok and not meldungen, "die Kette von Fahrer 1 wurde durchgerechnet")
    check(not t1.get("spaet_heim"),
          "das VERALTETE Dreieck an Tour 1 ist weg (vorher blieb es stehen)")

    # Jetzt der umgekehrte Fall: eine Tour, die wirklich zu spät heimkommt. 25 Kunden à
    # 4 min Fahrt + 3 min Halt sprengen die Grenze – der Fahrer schafft Runde 2 nicht mehr
    # pünktlich. Der Solver hat diese Tour nie gesehen; sie entsteht erst beim Umplanen.
    lange = _tour(9, 1, 0, R1_START, R1_START + 9000, kunden=25, km=200)
    sol["touren"].append(lange)
    ok, _ = editor.fahrer_kette_neu(sol, 0, fahrzeit_fn=fake_fahrzeiten)
    check(ok, "die Kette mit der langen Tour wurde durchgerechnet")
    check(lange["ende_sek"] > grenze,
          f"die lange Tour kommt um {lange['ende_sek']} heim – nach der Grenze {grenze}")
    check(lange.get("spaet_heim") is True,
          "…und der Editor setzt das Dreieck SELBST (vorher: nur der Solver konnte das)")


def test_schichtplan_neu_zieht_die_dreiecke_mit():
    """Räumt der Planer die letzte Runde leer, muss für sie niemand mehr zurück sein."""
    sol = frische_loesung()
    r1 = next(t for t in sol["touren"] if t["tour_id"] == 1)
    r1["ende_sek"] = R2_START - WECHSEL + 600      # zu spät für Runde 2 → Dreieck
    editor.schichtplan_neu(sol)
    check(r1.get("spaet_heim") is True, "das Dreieck steht, solange Runde 2 gefahren wird")

    sol["touren"] = [t for t in sol["touren"] if t.get("runde") != 2]
    editor.schichtplan_neu(sol)
    check(not r1.get("spaet_heim"),
          "ohne Runde 2 ist er kein Spät-Heimkehrer mehr – das Dreieck verschwindet")


# --- (3) Die teuer erkämpfte Eigenschaft: kennzahlen rechnet OHNE Matrix ------------------

def test_kennzahlen_bleibt_matrixfrei():
    """kennzahlen.py darf WEDER ein Problem-Objekt NOCH OSRM NOCH OR-Tools brauchen.

    Nur deshalb kann der Routen-Editor die Prüfungen nach JEDEM Eingriff rufen. Der Test
    sperrt die Module hart aus (ImportError) und lässt einzeltour_fahrer() + spaet_heim_neu()
    trotzdem rechnen – in einem EIGENEN Prozess, damit ein bereits importiertes Modul das
    Ergebnis nicht rettet.
    """
    code = (
        "import sys\n"
        "class Sperre:\n"
        "    VERBOTEN = ('ortools', 'requests', 'psycopg', 'common.vrp', 'common.dbmodel')\n"
        "    def find_module(self, name, pfad=None):\n"
        "        return self if any(name == v or name.startswith(v + '.')\n"
        "                           for v in self.VERBOTEN) else None\n"
        "    def find_spec(self, name, pfad=None, ziel=None):\n"
        "        if any(name == v or name.startswith(v + '.') for v in self.VERBOTEN):\n"
        "            raise ImportError('matrixfrei: ' + name + ' ist hier gesperrt')\n"
        "        return None\n"
        "sys.meta_path.insert(0, Sperre())\n"
        "sys.path.insert(0, %r)\n"
        "import json\n"
        "from common import kennzahlen\n"
        "sol = json.load(open(%r, encoding='utf-8'))\n"
        "n = len(kennzahlen.einzeltour_fahrer(sol))\n"
        "s = kennzahlen.spaet_heim_neu(sol)\n"
        "b = len(kennzahlen.schichtplan_pruefen(sol))\n"
        "print('OK', n, s, b)\n"
    ) % (_REPO, TOURS if os.path.exists(TOURS) else "")

    if not os.path.exists(TOURS):
        print("  (übersprungen: output/tours.json fehlt)")
        return
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    check(r.returncode == 0 and r.stdout.startswith("OK"),
          "kennzahlen rechnet ohne ortools/requests/vrp/dbmodel – "
          f"{(r.stdout.strip() or r.stderr.strip().splitlines()[-1:] or [''])[-1]}")


# --- (4) Der Hebel, der die Einzeltouren überhaupt erst erzwingt: das Prio-Fenster --------

def test_prio_fenster_ist_ein_echter_hebel_und_steht_zur_entscheidung():
    """Die Regel „Prio-Kunde in den ersten 60 % der Runde" hat niemand im Betrieb gesetzt – und
    sie schneidet Runde 2 das Fenster ab (bis 10:57 statt 11:45). Genau dort stehen die
    Touren, für die ein ganzer Fahrer den Tag über bereitsteht.

    Zwei Dinge werden geprüft, und das zweite ist das wichtigere:
      a) `prio_anteil` ist WIRKLICH der Hebel – er verschiebt die Frist eines Prio-Kunden.
      b) Die Entscheidungsliste hat einen Kandidaten dafür. Ohne ihn kann der Betriebsleiter über
         die Regel nicht entscheiden: Sie stünde nirgends mit einer Zahl daneben.
    """
    from common import model                                        # kein OR-Tools nötig
    leer = dict(depot={}, vehicles=[], nodes=[], keys=[], key_index={}, dur=[], dist=[],
                runden_starts=[6 * 3600, 9 * 3600], runden_fristen=[9 * 3600, 12 * 3600])
    eng = model.Problem(prio_anteil=0.6, **leer)
    weit = model.Problem(prio_anteil=1.0, **leer)
    check(eng.prio_frist(2, 1) == 9 * 3600 + int(3 * 3600 * 0.6),
          "bei 0,6 endet das Fenster eines Prio-Kunden nach 60 % der Runde "
          f"({eng.prio_frist(2, 1)} s)")
    check(weit.prio_frist(2, 1) == weit.frist_der_runde(2),
          "bei 1,0 gilt für ihn die normale Frist seiner Runde – die Regel ist aus")
    check(eng.prio_frist(2, 2) == eng.frist_der_runde(2),
          "einen Kunden ohne Prio berührt der Wert nicht")

    # (b) Der Kandidat in der Entscheidungsliste. Gelesen, nicht importiert: das Skript baut
    # beim Import die Distanzmatrix aus der Datenbank – auf dem Host gibt es die nicht.
    pfad = os.path.join(_REPO, "scripts", "verbesserungen.py")
    with open(pfad, encoding="utf-8") as fh:
        quelltext = fh.read()
    check('"prio_anteil"' in quelltext,
          "scripts/verbesserungen.py hat einen Kandidaten, der prio_anteil verstellt")
    check(quelltext.count('setattr(p, "prio_anteil"') >= 1,
          "…und er verstellt ihn am Problem-Objekt (wird also mitgerechnet)")


def main():
    for fn in [test_einzeltour_fahrer_findet_wer_nur_eine_tour_faehrt,
               test_die_kennzahl_luegt_und_der_befund_deckt_es_auf,
               test_der_plan_bleibt_fahrbar_der_befund_gehoert_nicht_in_schichtplan_pruefen,
               test_gegen_die_echten_daten,
               test_spaet_heim_regel_stimmt_mit_dem_solver_ueberein,
               test_spaet_heim_letzte_runde_haengt_am_tagesende,
               test_spaet_heim_nach_editor_eingriff_neu_gerechnet,
               test_schichtplan_neu_zieht_die_dreiecke_mit,
               test_prio_fenster_ist_ein_echter_hebel_und_steht_zur_entscheidung,
               test_kennzahlen_bleibt_matrixfrei]:
        print(fn.__name__)
        fn()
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
