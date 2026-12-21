#!/usr/bin/env python3
"""Die ZUSAGE hat EINE Quelle – und der Rahmen muss zu ihr passen.

Zwei Fehler, die am 14.07.2026 abends je einen Lauf gekostet haben. Beide waren KEIN
Absturz, beide sind durch sechzehn grüne Testsuiten spaziert:

  EXIT 3 – „Das Lieferzeit-Versprechen ist gebrochen" für 30 Kunden, die ihre Ware
  pünktlich bekamen. `common/validate.py` prüfte gegen die RUNDENFRIST und kannte
  `spielraum_min` nicht – die ausgehandelte Zusage („mit dem Kunden ist gesprochen, er
  nimmt bis 95 min später an"). Die App meldete die Entscheidung des Planers als
  Vertragsbruch und brach die Pipeline ab: keine Karte, kein PDF, kein Dashboard.
  Genau dieser Fehler war in `kennzahlen.zusage_bis()` schon einmal repariert worden –
  `validate.py` war die zweite Kopie derselben Frage. Deshalb liegt die Formel jetzt in
  `model.Problem.zusage_fenster()`, und alle drei fragen dort.

  EXIT 2 – INFEASIBLE nach sieben Minuten Rechenzeit. Der Tagesstart wanderte von 06:30
  auf 06:00; das Tagesende hängt daran (`Problem.tagesende()` = Start R1 + Arbeitszeit)
  und rutschte auf 16:00 – hinter die 16:30-Zusage der vierten Runde. Der Widerspruch
  stand die ganze Zeit in den eingestellten Zeiten. Ihn dort abzulesen kostet Millisekunden;
  ihn den Solver finden zu lassen kostete sieben Minuten und einen Fehlercode.

    python3 tests/test_zusagen.py     # Exitcode 0 = grün
"""
import os
import pathlib
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _REPO)

from common import model, validate, zeitpruefung  # noqa: E402

_fehler = []

R1_START = 6 * 3600 + 1800        # 06:30
R1_FRIST = 9 * 3600 + 900         # 09:15
FAHRZEIT = 3 * 3600               # Depot → Kunde: 3 h (so trifft die Ankunft die Prüfzeit)
HALT = 180


def check(bedingung, name):
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


def _problem(spielraum_min=0):
    """Depot + EIN Kunde (bedarf 1 → Runde 1), Fahrzeit 3 h in beide Richtungen."""
    keys = ["depot", "c:1"]
    dur = [[0, FAHRZEIT], [FAHRZEIT, 0]]
    dist = [[0, 1000], [1000, 0]]
    m = {
        "meta": {},
        "depot": {"key": "depot", "name": "Depot", "adresse": "Depotstr. 1",
                  "lat": 52.52, "lon": 13.405},
        "vehicles": [{"id": 1, "name": "Fzg 1"}],
        "customers": [{"key": "c:1", "id": 1, "kundennr": "4711", "name": "TESTKUNDE",
                       "adresse": "A", "lat": 52.53, "lon": 13.40, "bedarf": 1, "prio": 2,
                       "spielraum_min": spielraum_min}],
        "sync_points": [],
        "szenarien": {"split": [], "sync": []},
        "nodes": keys,
        "durations_sek": dur,
        "distanzen_m": dist,
    }
    p = model.load_from_matrix(m, enable_split=False, enable_sync=False)
    # Zeiten explizit setzen – der Test darf nicht davon abhängen, was gerade in der .env steht.
    p.runden_starts = [R1_START, 9 * 3600 + 1800, 11 * 3600 + 2700, 15 * 3600]
    p.runden_fristen = [R1_FRIST, 11 * 3600 + 1800, 14 * 3600 + 2700, 16 * 3600 + 1800]
    p.arbeitszeit = 10 * 3600
    p.haltezeit = HALT
    p.time_factor = 1.0
    p.max_tourdauer = 12 * 3600
    return p


def _loesung(ankunft_sek, zf_bis_sek):
    """Eine Tour, die den Kunden zu `ankunft_sek` beliefert – Zeiten in sich stimmig."""
    los = ankunft_sek - FAHRZEIT
    ab_kunde = ankunft_sek + HALT
    return {
        "touren": [{
            "tour_id": 1, "runde": 1, "vehicle_id": 1, "fahrer": "Fahrer 1", "fahrer_idx": 0,
            "farbe": "#000", "start_sek": los, "ende_sek": ab_kunde + FAHRZEIT,
            "fahrzeit_sek": 2 * FAHRZEIT, "distanz_m": 2000, "geometrie": [],
            "stopps": [
                {"seq": 0, "stop_typ": "depot", "ref_key": "depot", "name": "Depot",
                 "adresse": "", "lat": 52.52, "lon": 13.405,
                 "ankunft_sek": los, "abfahrt_sek": los, "runde": 1},
                {"seq": 1, "stop_typ": "kunde", "ref_key": "c:1", "kundennr": "4711",
                 "name": "TESTKUNDE", "adresse": "A", "lat": 52.53, "lon": 13.40,
                 "ankunft_sek": ankunft_sek, "abfahrt_sek": ab_kunde, "runde": 1, "prio": 2,
                 "zf_von_sek": R1_START, "zf_bis_sek": zf_bis_sek},
                {"seq": 2, "stop_typ": "depot", "ref_key": "depot", "name": "Depot",
                 "adresse": "", "lat": 52.52, "lon": 13.405,
                 "ankunft_sek": ab_kunde + FAHRZEIT, "abfahrt_sek": ab_kunde + FAHRZEIT,
                 "runde": 1},
            ],
        }],
        "meta": {"runden_starts_sek": [R1_START], "runden_fristen_sek": [R1_FRIST]},
    }


def _versprechen_gebrochen(res):
    return [v for v in res.violations if "Lieferzeit-Versprechen" in v["msg"]]


# ── EXIT 3: der Spielraum ist eine ZUSAGE, kein Vertragsbruch ────────────────────────────

def test_spielraum_ist_keine_gebrochene_zusage():
    """Kunde mit 30 min Spielraum, beliefert um 09:30 (15 min nach der Rundenfrist 09:15).

    Das ist EXAKT der Fall, der die Pipeline mit Exit 3 gestoppt hat: Der Kunde bekommt seine
    Ware innerhalb der mit IHM vereinbarten Zeit (bis 09:45). Es gibt nichts zu melden."""
    p = _problem(spielraum_min=30)
    res = validate.validate_solution(p, _loesung(ankunft_sek=9 * 3600 + 1800,      # 09:30
                                                 zf_bis_sek=R1_FRIST + 1800))      # 09:45
    check(not _versprechen_gebrochen(res),
          "30 min Spielraum, Lieferung 09:30: KEIN Zusagenbruch gemeldet")
    check(res.ok, "die Lösung gilt als gültig (Pipeline läuft weiter, Exit 0)")


def test_ohne_spielraum_bleibt_die_frist_hart():
    """Kein Freibrief: Ohne vereinbarten Spielraum ist 09:30 sehr wohl ein Zusagenbruch.

    Sonst hätte die Reparatur die Prüfung nur abgeschaltet – und die 60-Stopp-Touren, die
    einen Runde-1-Kunden um 16:23 belieferten, kämen lautlos zurück."""
    p = _problem(spielraum_min=0)
    res = validate.validate_solution(p, _loesung(ankunft_sek=9 * 3600 + 1800,      # 09:30
                                                 zf_bis_sek=R1_FRIST))
    check(len(_versprechen_gebrochen(res)) == 1,
          "ohne Spielraum: Lieferung 09:30 wird als Zusagenbruch gemeldet")
    check(not res.ok, "die Lösung gilt als ungültig")


def test_auch_der_spielraum_hat_ein_ende():
    """Spielraum 30 min, aber beliefert um 10:00 – das ist auch nach der VEREINBARTEN Zeit."""
    p = _problem(spielraum_min=30)
    res = validate.validate_solution(p, _loesung(ankunft_sek=10 * 3600,            # 10:00
                                                 zf_bis_sek=R1_FRIST + 1800))      # 09:45
    treffer = _versprechen_gebrochen(res)
    check(len(treffer) == 1, "Lieferung 10:00 bei 09:45 Zusage: Zusagenbruch gemeldet")
    check(any("Spielraum" in v["msg"] for v in treffer),
          "die Meldung nennt den vereinbarten Spielraum (sonst sucht der Planer den Fehler "
          "bei der Rundenfrist)")


def test_zusage_fenster_ist_die_eine_quelle():
    """Das Fenster kommt aus dem Modell – Solver, Vorprüfung und Validierung fragen dort."""
    p = _problem(spielraum_min=30)
    kunde = next(n for n in p.nodes if n.typ == "kunde")
    von, bis = p.zusage_fenster(kunde)
    check(von == R1_START, "Fenster beginnt mit dem Rundenstart")
    check(bis == R1_FRIST + 1800, "Fenster endet bei Rundenfrist + Spielraum (09:45)")
    ohne = _problem(spielraum_min=0)
    k2 = next(n for n in ohne.nodes if n.typ == "kunde")
    check(ohne.zusage_fenster(k2)[1] == R1_FRIST, "ohne Spielraum endet es bei der Rundenfrist")


# ── EXIT 2: der Rahmen muss zu den Zusagen passen ────────────────────────────────────────

def _hhmm(t):
    return int(t[:2]) * 3600 + int(t[3:]) * 60


def test_frist_nach_feierabend_wird_vor_dem_lauf_erkannt():
    """Start 06:00 + 10 h Arbeitszeit = Feierabend 16:00, Runde 4 zugesagt bis 16:30.

    Das ist der Widerspruch, der sieben Minuten Rechenzeit und einen Abbruch mit Exit 2
    gekostet hat. Er steht in den Uhrzeiten – ohne Karte, ohne Matrix, ohne Solver."""
    b = zeitpruefung.rahmen_konflikte(
        [_hhmm(s) for s in ("06:00", "09:30", "12:30", "15:00")],
        [_hhmm(f) for f in ("09:15", "12:15", "14:45", "16:30")],
        10 * 3600)
    hart = [x for x in b if x["hart"] and x["typ"] == "frist_nach_feierabend"]
    check(len(hart) == 1, "der Konflikt Runde 4 ↔ Feierabend wird erkannt")
    if hart:
        t = hart[0]["text"]
        check("16:30" in t and "16:00" in t,
              "die Meldung nennt beide Zeiten (Zusage 16:30, Feierabend 16:00)")
        check(len(hart[0].get("hebel") or []) >= 3,
              "sie nennt die Hebel, mit denen sich der Widerspruch auflösen lässt")


def test_der_referenzstand_ist_widerspruchsfrei():
    """Kein Fehlalarm: Der funktionierende Referenzstand (06:30 / 10 h) darf nichts melden."""
    b = zeitpruefung.rahmen_konflikte(
        [_hhmm(s) for s in ("06:30", "09:15", "12:00", "15:00")],
        [_hhmm(f) for f in ("09:00", "11:45", "14:45", "16:30")],
        10 * 3600)
    check([x for x in b if x["hart"]] == [],
          "der Referenzstand erzeugt keinen harten Befund")


def test_leeres_fenster_und_verdrehte_runden():
    """Zusage vor der Abfahrt, und Runde 3 fährt vor Runde 2."""
    b = zeitpruefung.rahmen_konflikte(
        [_hhmm(s) for s in ("06:30", "12:00", "09:15")],
        [_hhmm(f) for f in ("09:00", "11:45", "14:45")],
        10 * 3600)
    typen = {x["typ"] for x in b if x["hart"]}
    check("fenster_leer" in typen, "Runde 2 (Abfahrt 12:00, Zusage 11:45) wird gemeldet")
    check("reihenfolge" in typen, "Runde 3 vor Runde 2 wird gemeldet")


def test_ueberlappende_runden_sind_eine_warnung_keine_sperre():
    """Reicht die Zusage der Runde 1 über den Start der Runde 2, kann die erste Lieferung
    die zweite überholen (MUSTER GMBH: R1 um 10:02, R2 um 09:28). Das ist eine Warnung –
    ob es passiert, hängt daran, ob ein Kunde überhaupt zweimal beliefert wird."""
    b = zeitpruefung.rahmen_konflikte(
        [_hhmm(s) for s in ("06:30", "09:15")],
        [_hhmm(f) for f in ("10:00", "11:45")],
        10 * 3600)
    ueber = [x for x in b if x["typ"] == "runden_ueberlappen"]
    check(len(ueber) == 1, "die Überlappung R1-Zusage ↔ R2-Start wird gemeldet")
    check(ueber and not ueber[0]["hart"], "sie ist eine Warnung, keine Sperre")


# ── DIE SPALTENLISTEN DÜRFEN NICHT AUSEINANDERLAUFEN ────────────────────────────────────

def test_import_und_gui_kennen_dieselben_kundenspalten():
    """`spielraum_min` fehlte in scripts/import_excel.py – ein Import aus der Excel-Datei des
    Betriebs hätte jede ausgehandelte Zusage aus daten/kunden.csv geworfen. Lautlos, ohne Backup.

    Die GUI schreibt die CSV GENAU nach ihrer Liste (`_speichere_tabelle`). Wer eine Spalte in
    der einen Liste ergänzt und die andere vergisst, verliert sie beim nächsten Import bzw.
    beim nächsten Speichern – und merkt es erst, wenn die Zusagen weg sind."""
    import ast

    def spalten_aus(pfad, name):
        baum = ast.parse((pathlib.Path(_REPO) / pfad).read_text(encoding="utf-8"))
        for knoten in ast.walk(baum):
            if (isinstance(knoten, ast.Assign)
                    and any(getattr(z, "id", "") == name for z in knoten.targets)
                    and isinstance(knoten.value, ast.List)):
                return [e.value for e in knoten.value.elts if isinstance(e, ast.Constant)]
        return None

    gui = spalten_aus("gui/app_gui.py", "KUNDEN_SPALTEN")
    imp = spalten_aus("scripts/import_excel.py", "KUNDEN_SPALTEN")
    check(gui is not None and imp is not None, "beide Spaltenlisten gefunden")
    check(gui == imp,
          f"gui/app_gui.py und scripts/import_excel.py führen dieselben Kundenspalten "
          f"(GUI: {len(gui or [])}, Import: {len(imp or [])})")
    check("spielraum_min" in (imp or []),
          "der Import kennt spielraum_min – sonst löscht er beim nächsten Excel-Import "
          "jede ausgehandelte Zusage")


# ── DER FEIERABEND GEHÖRT DEM FAHRER, NICHT DEM KALENDER ────────────────────────────────

def test_feierabend_rechnet_ab_der_eigenen_abfahrt():
    """Wer um 15:00 einsteigt, hat nicht um 16:00 Feierabend, nur weil ein anderer um 06:00
    angefangen hat.

    Vorher galt für JEDEN `Start Runde 1 + Arbeitszeit`. Damit wurde die Zusage der letzten
    Runde für ALLE unerfüllbar, sobald jemand den Tagesstart vorzog – auch für einen Fahrer,
    der noch gar nicht gefahren war. Der Solver meldete INFEASIBLE (Exit 2)."""
    p = _problem()
    p.runden_starts = [6 * 3600, 9 * 3600 + 1800, 12 * 3600 + 1800, 15 * 3600]
    p.arbeitszeit = 10 * 3600
    check(p.tagesende() == 16 * 3600,
          "wer die erste Runde mitfährt (06:00), hat um 16:00 Feierabend")
    check(p.feierabend(15 * 3600) == 25 * 3600,
          "wer erst um 15:00 einsteigt, hat seinen vollen Arbeitstag vor sich")
    check(p.feierabend(p.start_der_runde(1)) == p.tagesende(),
          "tagesende() ist genau der Feierabend eines Fahrers aus Runde 1 – eine Quelle")


# ── DIE ERSTE LIEFERUNG DARF DIE ZWEITE NICHT ÜBERHOLEN ─────────────────────────────────

def test_spielraum_kann_die_eigene_zweite_lieferung_nicht_ueberholen():
    """Ein Kunde mit `bedarf` 2 und 95 min Spielraum hätte in Runde 1 bis 10:50 Zeit – seine
    ZWEITE Lieferung ist ab 09:30 unterwegs.

    Der Spielraum ist die einzige Angabe, die ein Fenster nach HINTEN öffnet. Ohne Deckel
    schiebt er die erste Lieferung hinter die zweite (gemessen: MUSTER GMBH, R1 um 10:02, R2 um
    09:28). Kein Befund, kein Absturz, ein Plan, den kein Fahrer fahren kann.

    `kennzahlen.harte_grenzen()` kannte die Regel – aber nur der Routen-Editor hat sie gefragt.
    Der SOLVER durfte die Überholung bauen, und die ganze Prüfkette meldete null Befunde."""
    p = _problem(spielraum_min=95)
    p.runden_starts = [R1_START, 9 * 3600 + 1800, 12 * 3600 + 1800, 15 * 3600]   # R2 ab 09:30
    p.runden_fristen = [R1_FRIST, 12 * 3600 + 900, 14 * 3600 + 2700, 16 * 3600 + 1800]

    kunde = next(n for n in p.nodes if n.typ == "kunde")
    kunde.bedarf = 2                       # er bekommt heute noch eine ZWEITE Lieferung
    kunde.runde = 1
    _von, bis = p.zusage_fenster(kunde)
    check(bis == 9 * 3600 + 1800,
          f"Runde 1 endet am START der Runde 2 (09:30), nicht bei 09:15+95min=10:50 "
          f"(ist {bis // 3600:02d}:{(bis % 3600) // 60:02d})")

    # Ein Kunde OHNE zweite Lieferung darf seinen Spielraum voll ausschöpfen – ihn hält
    # niemand auf. (Das betrifft einen erheblichen Teil der Kunden.)
    einmal = next(n for n in _problem(spielraum_min=95).nodes if n.typ == "kunde")
    einmal.bedarf = 1
    p2 = _problem(spielraum_min=95)
    p2.runden_starts = [R1_START, 9 * 3600 + 1800, 12 * 3600 + 1800, 15 * 3600]
    p2.runden_fristen = [R1_FRIST, 12 * 3600 + 900, 14 * 3600 + 2700, 16 * 3600 + 1800]
    k2 = next(n for n in p2.nodes if n.typ == "kunde")
    k2.bedarf = 1
    check(p2.zusage_fenster(k2)[1] == R1_FRIST + 95 * 60,
          "wer nur EINMAL beliefert wird, behält seinen vollen Spielraum (bis 10:50)")


# ── DIE NACHPRÜFUNG MUSS DIE ÜBERHOLUNG SEHEN – auch wenn der Eingriff sie erlaubt hat ──

def _plan_mit_zwei_lieferungen(an_r1, an_r2, zf_bis_r1):
    """Ein Kunde mit bedarf 2: Runde 1 um `an_r1`, Runde 2 um `an_r2`."""
    def stopp(seq, an, runde, zf_bis):
        return {"seq": seq, "stop_typ": "kunde", "ref_key": "c:1", "kundennr": "4711",
                "name": "MUSTER GMBH", "adresse": "A", "lat": 52.52, "lon": 13.405,
                "ankunft_sek": an, "abfahrt_sek": an + HALT, "runde": runde, "prio": 2,
                "zf_von_sek": 0, "zf_bis_sek": zf_bis}

    def tour(tid, runde, an, zf_bis):
        return {"tour_id": tid, "runde": runde, "vehicle_id": 1, "fahrer": "Fahrer 1",
                "fahrer_idx": 0, "farbe": "#000", "start_sek": an - 600,
                "ende_sek": an + HALT + 600, "fahrzeit_sek": 1200, "distanz_m": 1000,
                "geometrie": [], "stopps": [stopp(0, an, runde, zf_bis)]}

    return {
        "touren": [tour(1, 1, an_r1, zf_bis_r1), tour(2, 2, an_r2, 12 * 3600)],
        "meta": {
            "runden_starts_sek": [6 * 3600, 9 * 3600 + 1800],
            "runden_fristen_sek": [R1_FRIST, 12 * 3600],
            "wechselzeit_sek": 900, "arbeitszeit_sek": 10 * 3600,
        },
    }


def test_schichtplan_sieht_die_ueberholung():
    """Die erste Lieferung um 10:02, die zweite um 09:28 – und `zf_bis_sek` der ersten ist
    auf 10:50 geweitet, weil der Planer beim Auflösen einen Spielraum zugelassen hat.

    Prüfung (a) misst gegen `zusage_bis()`, also gegen genau dieses geweitete Fenster: Die
    Überholung liegt INNERHALB ihrer eigenen Zusage und erzeugte dort keinen Befund. Der Plan
    war grün und unfahrbar. Eine Nachprüfung, welche dieselbe Größe befragt, die der Eingriff
    gerade gesetzt hat, ist keine Nachprüfung."""
    from common import kennzahlen as kz
    kaputt = _plan_mit_zwei_lieferungen(an_r1=10 * 3600 + 120,     # 10:02
                                        an_r2=9 * 3600 + 1680,     # 09:28
                                        zf_bis_r1=10 * 3600 + 3000)  # 10:50 – geweitet
    befunde = kz.schichtplan_pruefen(kaputt)
    ueberhol = [b for b in befunde if "überholt" in b]
    check(len(ueberhol) == 1,
          f"die Überholung wird gemeldet, obwohl sie im geweiteten Fenster liegt "
          f"({len(befunde)} Befunde gesamt)")
    if ueberhol:
        check("10:02" in ueberhol[0] and "09:28" in ueberhol[0],
              "die Meldung nennt beide Uhrzeiten")

    gesund = _plan_mit_zwei_lieferungen(an_r1=8 * 3600, an_r2=11 * 3600,
                                        zf_bis_r1=R1_FRIST)
    check(not [b for b in kz.schichtplan_pruefen(gesund) if "überholt" in b],
          "ein Plan in der richtigen Reihenfolge erzeugt keinen Befund (kein Fehlalarm)")


def test_harte_grenzen_verweigert_statt_zu_raten():
    """Fehlen die Rundenstarts, lieferte `harte_grenzen()` ein LEERES Dict – und leer heißt
    „kein Kunde ist gebunden". Der Editor hätte jeden Stopp beliebig weit verschoben."""
    from common import kennzahlen as kz
    plan = _plan_mit_zwei_lieferungen(8 * 3600, 11 * 3600, R1_FRIST)
    check(len(kz.harte_grenzen(plan)) == 1,
          "mit vollständiger meta: der Runde-1-Stopp ist gebunden")

    ohne = _plan_mit_zwei_lieferungen(8 * 3600, 11 * 3600, R1_FRIST)
    ohne["meta"]["runden_starts_sek"] = []
    try:
        kz.harte_grenzen(ohne)
        check(False, "ohne Rundenstarts muss harte_grenzen() die Arbeit VERWEIGERN")
    except ValueError as exc:
        check("Rundenstarts" in str(exc),
              "sie verweigert mit einer Begründung, statt „kein Kunde gebunden“ zu behaupten")

    alt = {"touren": [{"tour_id": 1, "stopps": [
        {"seq": 0, "stop_typ": "kunde", "ref_key": "c:1", "name": "X",
         "ankunft_sek": 30000, "abfahrt_sek": 30180}]}], "meta": {}}
    check(kz.harte_grenzen(alt) == {},
          "ein Plan OHNE Runden (alte tours.json) liefert weiterhin {} – ohne Exception")


# ── GELOCKERTE ZUSAGEN SIND SICHTBAR ────────────────────────────────────────────────────

def test_gelockerte_zusagen_stehen_im_plan():
    """Ein Spielraum, den niemand mehr sieht, ist keine Zusage, sondern eine Annahme über
    einen Kunden.

    Am 14.07.2026 trug ein erheblicher Teil der Kunden einen Spielraum über zusammen viele
    Stunden – entstanden per Klick beim Umplanen. Der Plan hielt sie ein und meldete null
    Befunde. Die Zahl „0 gebrochene Zusagen" war richtig und trotzdem irreführend."""
    from common import kennzahlen as kz
    sol = _loesung(ankunft_sek=9 * 3600 + 1800, zf_bis_sek=R1_FRIST + 1800)
    sol["meta"]["runden_fristen_sek"] = [R1_FRIST]
    sol["touren"][0]["stopps"][1]["spielraum_sek"] = 1800      # 30 min, wie ihn vrp schreibt
    g = kz.gelockerte_zusagen(sol)
    check(len(g) == 1, "der Kunde mit Spielraum taucht in der Liste auf")
    if g:
        check(g[0]["spielraum_min"] == 30, "mit seinen 30 Minuten")
        check(g[0]["kundennr"] == "4711",
              "identifiziert über die KUNDENNUMMER (ref_key ist eine Zeilennummer, der Name "
              "kommt doppelt vor)")
        check(g[0]["runden"] == [1], "und der Runde, in der die Zusage gelockert ist")

    ohne = _loesung(ankunft_sek=9 * 3600, zf_bis_sek=R1_FRIST)
    check(kz.gelockerte_zusagen(ohne) == [],
          "ohne Spielraum ist die Liste leer (kein Fehlalarm)")


if __name__ == "__main__":
    print("Die Zusage hat EINE Quelle – und der Rahmen muss zu ihr passen")
    print("\n--- Die Spaltenlisten laufen nicht auseinander ---")
    test_import_und_gui_kennen_dieselben_kundenspalten()
    print("\n--- Der Feierabend gehört dem Fahrer ---")
    test_feierabend_rechnet_ab_der_eigenen_abfahrt()
    print("\n--- Die erste Lieferung darf die zweite nicht überholen ---")
    test_spielraum_kann_die_eigene_zweite_lieferung_nicht_ueberholen()
    print("\n--- Die Nachprüfung sieht die Überholung ---")
    test_schichtplan_sieht_die_ueberholung()
    test_harte_grenzen_verweigert_statt_zu_raten()
    print("\n--- Gelockerte Zusagen bleiben sichtbar ---")
    test_gelockerte_zusagen_stehen_im_plan()
    print("\n--- Der Spielraum ist eine Zusage (Exit 3) ---")
    test_spielraum_ist_keine_gebrochene_zusage()
    test_ohne_spielraum_bleibt_die_frist_hart()
    test_auch_der_spielraum_hat_ein_ende()
    test_zusage_fenster_ist_die_eine_quelle()
    print("\n--- Der Rahmen muss passen (Exit 2) ---")
    test_frist_nach_feierabend_wird_vor_dem_lauf_erkannt()
    test_der_referenzstand_ist_widerspruchsfrei()
    test_leeres_fenster_und_verdrehte_runden()
    test_ueberlappende_runden_sind_eine_warnung_keine_sperre()

    print()
    if _fehler:
        print(f"✗ {len(_fehler)} Test(s) rot:")
        for f in _fehler:
            print(f"   - {f}")
        sys.exit(1)
    print("ALLES GRÜN")
