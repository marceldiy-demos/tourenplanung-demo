#!/usr/bin/env python3
"""Tests für die Zeit-Auslastung + Fahrer-Bündelung im Dashboard (WS1).

Reine Funktionslogik – kein OSRM/DB/Qt nötig. Läuft direkt auf dem Host:

    python3 tests/test_dashboard.py

Exitcode 0 = alle Tests grün, sonst 1.
"""
import os
import re
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _REPO)
sys.path.insert(0, os.path.join(_REPO, "output-agent"))

import dashboard_export as de  # noqa: E402

_fehler = []


def check(bedingung, name):
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


def test_zeit_auslastung_formel():
    # Dauer ÷ Arbeitszeit × 100.
    check(de.zeit_auslastung(14400, 28800) == 50.0, "halbe Arbeitszeit → 50 %")
    check(de.zeit_auslastung(28800, 28800) == 100.0, "volle Arbeitszeit → 100 %")
    check(de.zeit_auslastung(0, 28800) == 0.0, "keine Dauer → 0 %")
    # Division-durch-Null-Schutz: Arbeitszeit 0 → 0 statt Crash.
    check(de.zeit_auslastung(1000, 0) == 0.0, "Arbeitszeit 0 → 0 % (kein ZeroDivision)")


def test_wartezeit_nie_negativ():
    # Fallback-Fall: Fahrzeit + Halt > Dauer → Wartezeit muss auf 0 geklemmt werden.
    t = {"fahrzeit_sek": 2000,
         "stopps": [{"stop_typ": "depot", "ankunft_sek": 0},
                    {"stop_typ": "kunde", "ankunft_sek": 500},
                    {"stop_typ": "depot", "ankunft_sek": 1000}]}
    z = de.tour_zeiten(t, halt_pro_stopp=180)
    check(z["wartezeit"] == 0, "Fahrzeit+Halt > Dauer → Wartezeit 0")
    # Auch ein (defekt) negatives Feld wird geklemmt.
    t2 = {"fahrzeit_sek": 100, "dauer_sek": 1000, "haltezeit_sek": 180,
          "wartezeit_sek": -50, "stopps": []}
    z2 = de.tour_zeiten(t2, halt_pro_stopp=180)
    check(z2["wartezeit"] == 0, "negatives Wartezeit-Feld → auf 0 geklemmt")


def test_tour_zeiten_felder_bevorzugt():
    # Sind die Solver-Felder da, werden sie unverändert übernommen.
    t = {"fahrzeit_sek": 100, "dauer_sek": 5000, "haltezeit_sek": 360,
         "wartezeit_sek": 4540, "stopps": []}
    z = de.tour_zeiten(t, halt_pro_stopp=180)
    check(z["dauer"] == 5000, "dauer_sek-Feld übernommen")
    check(z["haltezeit"] == 360, "haltezeit_sek-Feld übernommen")
    check(z["wartezeit"] == 4540, "wartezeit_sek-Feld übernommen")


def test_fallback_alte_tours_json():
    """Alte tours.json ohne die neuen vrp-Felder: Dauer/Halt/Warten aus Stopps."""
    t = {"fahrzeit_sek": 1000,
         "stopps": [{"stop_typ": "depot", "ankunft_sek": 0},
                    {"stop_typ": "kunde", "ankunft_sek": 600},
                    {"stop_typ": "kunde", "ankunft_sek": 1200},
                    {"stop_typ": "depot", "ankunft_sek": 2000}]}
    z = de.tour_zeiten(t, halt_pro_stopp=180)
    check(z["dauer"] == 2000, "Dauer = Ankunft letzter − erster Stopp")
    check(z["haltezeit"] == 360, "Haltezeit = 2 Nicht-Depot-Stopps × 180 s")
    check(z["wartezeit"] == 640, "Wartezeit = 2000 − 1000 − 360")
    # Arbeitszeit-Fallback: ohne meta.arbeitszeit_sek greift der config-Default.
    check(de.arbeitszeit_sek({}) == de._ARBEITSZEIT_DEFAULT,
          "Arbeitszeit ohne meta → config-Default")
    check(de.arbeitszeit_sek({"meta": {"arbeitszeit_sek": 25200}}) == 25200,
          "Arbeitszeit aus meta übernommen")

    # tour_kennzahlen komplett über den Fallback-Pfad (keine neuen Felder, keine meta).
    sol = {"touren": [{"vehicle_name": "Klein-1", "fahrzeit_sek": 1000, "distanz_m": 5000,
                       "farbe": "#abc", "tour_id": 1,
                       "stopps": [{"stop_typ": "depot", "ankunft_sek": 28800},
                                  {"stop_typ": "kunde", "ankunft_sek": 29400},
                                  {"stop_typ": "depot", "ankunft_sek": 30600}]}]}
    zeilen = de.tour_kennzahlen(sol)
    z0 = zeilen[0]
    check(z0["dauer"] == 1800, "Fallback-Dauer 30600−28800 = 1800 s")
    check(abs(z0["zeit_ausl"] - 1800 / 28800 * 100) < 1e-9, "Zeit-Auslastung aus Fallback-Dauer")
    check(z0["kunden"] == 1 and abs(z0["km"] - 5.0) < 1e-9, "Kunden/km aus Stopps")
    check(z0["sync"] is False, "keine Sync-Stopps → sync=False")
    check(z0["rest"] == 28800 - 1800, "Rest-Arbeitszeit = Arbeitszeit − Dauer")


def test_sync_flag():
    sol = {"meta": {"arbeitszeit_sek": 28800},
           "touren": [{"vehicle_name": "V", "fahrzeit_sek": 100, "dauer_sek": 1000,
                       "tour_id": 2, "farbe": "#abc",
                       "stopps": [{"stop_typ": "depot", "ankunft_sek": 0},
                                  {"stop_typ": "sync_annahme", "ankunft_sek": 500},
                                  {"stop_typ": "depot", "ankunft_sek": 1000}]}]}
    zeilen = de.tour_kennzahlen(sol)
    check(zeilen[0]["sync"] is True, "Tour mit sync_annahme → sync=True")


def test_bin_packing_bekannte_zahl():
    # Vier 4-h-Touren in 8-h-Behälter → genau 2 Fahrer.
    bins = de.bin_packing_ffd([14400, 14400, 14400, 14400], 28800)
    check(len(bins) == 2, "4×4 h in 8-h-Behälter → 2 Behälter")
    # Alle Indizes genau einmal verteilt.
    verteilt = sorted(i for b in bins for i in b)
    check(verteilt == [0, 1, 2, 3], "jede Tour genau einem Behälter zugeordnet")
    # Gemischte Dauern: 5+4+4+3 h in 8-h-Behälter → 2 Fahrer (untere Grenze 16/8=2).
    bins2 = de.bin_packing_ffd([18000, 14400, 14400, 10800], 28800)
    check(len(bins2) == 2, "5+4+4+3 h → 2 Behälter (= untere Grenze)")


def test_bin_packing_exakt_voll():
    # Touren, die exakt die Arbeitszeit füllen, bekommen je einen eigenen Behälter.
    bins = de.bin_packing_ffd([28800, 28800, 28800], 28800)
    check(len(bins) == 3, "3 volle Tage → 3 Behälter (kein Zusammenlegen)")
    check(all(len(b) == 1 for b in bins), "jeder Behälter genau eine Tour")


def test_bin_packing_ueberlange_tour():
    # Eine Tour länger als die Arbeitszeit: eigener Behälter, KEINE Endlosschleife,
    # und die kürzere Tour landet nicht im überfüllten Behälter.
    bins = de.bin_packing_ffd([30000, 10000], 28800)
    check(len(bins) == 2, "überlange Tour + kurze Tour → 2 Behälter")
    lang = [b for b in bins if 0 in b][0]
    check(lang == [0], "überlange Tour bleibt allein im Behälter")


def test_bin_packing_arbeitszeit_null():
    # Arbeitszeit 0 → jede Tour einzeln (kein ZeroDivision, kein Loop).
    # Der Behälter ist die ARBEITSZEIT EINES FAHRERS, nicht die Ladung eines Wagens –
    # der Parameter heißt seit dem Runden-Umbau darum "arbeit_sek".
    bins = de.bin_packing_ffd([100, 200, 300], 0)
    check(bins == [[0], [1], [2]], "Arbeitszeit 0 → jede Tour einzeln")


def test_haltezeit_null_bleibt_null():
    """Regression: `meta.haltezeit_sek or DEFAULT` hob eine bewusst gesetzte 0 still auf
    180 s und verfälschte damit die Wartezeit. Nur None/fehlend darf zurückfallen."""
    check(de.haltezeit_je_stopp({"meta": {"haltezeit_sek": 0}}) == 0,
          "Haltezeit 0 bleibt 0 (wird nicht still auf den Default gehoben)")
    check(de.haltezeit_je_stopp({"meta": {"haltezeit_sek": 300}}) == 300,
          "gesetzte Haltezeit wird übernommen")
    check(de.haltezeit_je_stopp({"meta": {}}) == de._HALTEZEIT_DEFAULT,
          "fehlende Haltezeit fällt auf den Default zurück")
    check(de.haltezeit_je_stopp({}) == de._HALTEZEIT_DEFAULT,
          "fehlende meta fällt auf den Default zurück")
    # Mit Haltezeit 0 ist die Wartezeit die volle Differenz, nicht um 180 s je Stopp gekürzt.
    tour = {"fahrzeit_sek": 600,
            "stopps": [{"stop_typ": "depot", "ankunft_sek": 0},
                       {"stop_typ": "kunde", "ankunft_sek": 500},
                       {"stop_typ": "depot", "ankunft_sek": 1000}]}
    z = de.tour_zeiten(tour, de.haltezeit_je_stopp({"meta": {"haltezeit_sek": 0}}))
    check(z["haltezeit"] == 0 and z["wartezeit"] == 400,
          "Haltezeit 0 → Wartezeit = Dauer − Fahrzeit (400 s), nicht 220 s")


def test_arbeitszeit_ungueltig_faellt_zurueck():
    """Eine Arbeitszeit ≤ 0 wäre ein unbrauchbarer Nenner → Default statt Division durch Null."""
    check(de.arbeitszeit_sek({"meta": {"arbeitszeit_sek": 0}}) == de._ARBEITSZEIT_DEFAULT,
          "Arbeitszeit 0 → Default")
    check(de.arbeitszeit_sek({"meta": {"arbeitszeit_sek": -5}}) == de._ARBEITSZEIT_DEFAULT,
          "negative Arbeitszeit → Default")
    check(de.arbeitszeit_sek({"meta": {"arbeitszeit_sek": 7 * 3600}}) == 7 * 3600,
          "gesetzte Arbeitszeit wird übernommen")


def test_fahrer_bedarf_ehrlich():
    """Die Bündelung (machbar) darf nie unter der Untergrenze (optimistisch) liegen,
    und Sync-Touren müssen als 'nicht verschiebbar' ausgewiesen werden."""
    zeilen = [
        {"tour_id": 1, "dauer": 5 * 3600, "sync": True},
        {"tour_id": 2, "dauer": 5 * 3600, "sync": False},
        {"tour_id": 3, "dauer": 5 * 3600, "sync": False},
    ]
    b = de.fahrer_bedarf(zeilen, 8 * 3600)
    check(b["untergrenze"] == 2, "Untergrenze ⌈15h/8h⌉ = 2")
    check(b["fahrer_buendelung"] == 3, "FFD braucht 3 Behälter (5h+5h passen nicht in 8h)")
    check(b["fahrer_buendelung"] >= b["untergrenze"],
          "Bündelung nie optimistischer als die Untergrenze")
    check(b["sync_touren"] == [1], "Sync-Tour wird als fest ausgewiesen")
    check(b["summe_dauer"] == 15 * 3600, "Summe der Tourdauern stimmt")


# --- DIE SCHWACHSTELLEN (Runden-Modell, 13.07.2026) --------------------------------------
#
# Ein synthetischer Plan, dessen Zahlen sich von Hand nachrechnen lassen. Runden: Start
# 06:00/09:00, Frist 08:00/11:00 (in Sekunden). Beladezeit 15 min.

def _plan():
    """Zwei Fahrer, drei Touren. Bewusst so gebaut, dass jede Falle einmal vorkommt:
      Tour 1 (R1, Fahrer 1): 10 Kunden, 20 km → billig. Letzter Kunde 07:30, heim 07:50.
      Tour 2 (R1, Fahrer 2): 2 Kunden, 60 km → TEUER (30 km/Kunde). Letzter Kunde 07:00,
                             aber heim erst 08:30 – NACH der Frist. Das ist die Rückfahrt,
                             keine Fristverletzung, und die Lücke ist 08:00−07:00 = 1 h.
      Tour 3 (R2, Fahrer 1): 3 Kunden. Startet 09:20 statt 09:00 → 20 min Verzug.
    """
    return {
        "meta": {
            "arbeitszeit_sek": 10 * 3600, "haltezeit_sek": 180, "wechselzeit_sek": 900,
            "runden_starts_sek": [6 * 3600, 9 * 3600],
            "runden_fristen_sek": [8 * 3600, 11 * 3600],
            "rueckkehr_modus": "weich", "prio_anteil": 0.6, "fahrer_anzahl": 2,
            "nicht_zugeordnet": [
                {"ref_key": "c:9", "name": "WEIT DRAUSSEN GMBH", "adresse": "A 1",
                 "runde": 2, "grund": "Zeitfenster endet 11:00, frühestens 11:40 erreichbar."},
                # Derselbe Kunde, ANDERE Runde – ein eigener Ausfall, kein Duplikat.
                {"ref_key": "c:9", "name": "WEIT DRAUSSEN GMBH", "adresse": "A 1",
                 "runde": 1, "grund": "Zeitfenster endet 08:00."},
                # Exaktes Duplikat (gleicher Kunde, gleiche Runde) → muss wegfallen.
                {"ref_key": "c:9", "name": "WEIT DRAUSSEN GMBH", "adresse": "A 1",
                 "runde": 1, "grund": "Zeitfenster endet 08:00."},
            ],
        },
        "touren": [
            {"tour_id": 1, "runde": 1, "fahrer": "Fahrer 1", "fahrer_idx": 0,
             "farbe": "#111", "distanz_m": 20000, "dauer_sek": 6600,
             "fahrzeit_sek": 3000, "haltezeit_sek": 1800, "wartezeit_sek": 1800,
             "stopps": [{"stop_typ": "depot", "ankunft_sek": 6 * 3600}]
                       + [{"stop_typ": "kunde", "ref_key": f"c:{i}", "name": f"K{i}",
                           "ankunft_sek": 6 * 3600 + i * 300} for i in range(1, 11)]
                       + [{"stop_typ": "depot", "ankunft_sek": 7 * 3600 + 3000}]},
            # Letzter Kunde 06:00+3600 = 07:00; Heimkehr 08:30 (nach der Frist 08:00!).
            {"tour_id": 2, "runde": 1, "fahrer": "Fahrer 2", "fahrer_idx": 1,
             "farbe": "#222", "distanz_m": 60000, "dauer_sek": 9000,
             "fahrzeit_sek": 7000, "haltezeit_sek": 360, "wartezeit_sek": 1640,
             "stopps": [{"stop_typ": "depot", "ankunft_sek": 6 * 3600},
                        {"stop_typ": "kunde", "ref_key": "c:20", "name": "FERN A",
                         "ankunft_sek": 6 * 3600 + 1800},
                        {"stop_typ": "kunde", "ref_key": "c:21", "name": "FERN, BERND",
                         "ankunft_sek": 7 * 3600},
                        {"stop_typ": "depot", "ankunft_sek": 8 * 3600 + 1800}]},
            # Startet 09:20 statt 09:00 → 20 min Verzug in der Folgerunde.
            {"tour_id": 3, "runde": 2, "fahrer": "Fahrer 1", "fahrer_idx": 0,
             "farbe": "#333", "distanz_m": 15000, "dauer_sek": 3600,
             "fahrzeit_sek": 2400, "haltezeit_sek": 540, "wartezeit_sek": 660,
             "stopps": [{"stop_typ": "depot", "ankunft_sek": 9 * 3600 + 1200}]
                       + [{"stop_typ": "kunde", "ref_key": f"c:{i}", "name": f"M{i}",
                           "ankunft_sek": 9 * 3600 + 1200 + i * 600} for i in range(1, 4)]
                       + [{"stop_typ": "depot", "ankunft_sek": 10 * 3600 + 1200}]},
        ],
    }


def test_teure_touren_km_je_kunde():
    """Die Kennzahl ist km JE KUNDE, nicht die Streckenlänge – sonst wäre die lange Tour
    mit vielen Kunden der Ausreißer statt der kurzen mit einem."""
    from common import kennzahlen as kz
    teuer = kz.teure_touren(_plan(), max_kunden=5)
    # Zwei Touren sind dünn besetzt (Tour 2 mit 2, Tour 3 mit 3 Kunden) – „wenige Kunden“ ist
    # das SIGNAL (so hat es der Betrieb beschrieben), aber es ist noch kein Urteil: Tour 3 fährt nur
    # 5 km je Kunde und ist völlig in Ordnung. Deshalb wird nach km/Kunde SORTIERT und diese
    # Zahl in die Tabelle geschrieben – der teuerste Fall steht oben, der harmlose unten.
    check(len(teuer) == 2, f"beide Touren mit ≤ 5 Kunden sind dabei (sind {len(teuer)})")
    check([z["tour_id"] for z in teuer] == [2, 3],
          "nach km JE KUNDE sortiert: die wirklich teure Tour 2 (30 km/Kd) steht oben, "
          "die harmlose Tour 3 (5 km/Kd) unten")
    check(abs(teuer[0]["km_je_kunde"] - 30.0) < 1e-9,
          f"60 km ÷ 2 Kunden = 30 km/Kunde (ist {teuer[0]['km_je_kunde']})")
    # Tour 1 fährt 20 km – WENIGER als Tour 2 – hat aber 10 Kunden (2 km/Kunde) und ist
    # damit die billigste. Sortiert man nach Streckenlänge, stünde sie fälschlich mit da.
    check(all(z["tour_id"] != 1 for z in teuer),
          "Tour 1 (10 Kunden, 20 km) taucht NICHT auf – sie ist gut ausgelastet")
    check(teuer[0]["kundennamen"] == ["FERN A", "FERN, BERND"],
          "die Kundennamen stehen dabei (mit Komma IM Namen)")


def test_luecke_ist_frist_minus_letzter_kunde():
    """DIE FALLE: Lücke = Frist − letzte KUNDEN-Ankunft, NICHT Frist − Heimkehr.

    Tour 2 ist erst um 08:30 im Hof – eine halbe Stunde NACH der Frist 08:00. Wer
    „Frist − Heimkehr“ rechnet, meldet dafür −30 min und damit eine Fristverletzung.
    In Wahrheit war der letzte Kunde um 07:00 bedient (Zusage gehalten), und in das
    Lieferfenster passt noch eine ganze Stunde Nachbestellung."""
    from common import kennzahlen as kz
    lk = kz.luecken(_plan())
    t2 = next(z for z in lk["touren"] if z["tour_id"] == 2)
    check(t2["luecke"] == 3600,
          f"Tour 2: Frist 08:00 − letzter Kunde 07:00 = 1:00 h (ist {t2['luecke']} s)")
    check(t2["ende"] > t2["frist"],
          "…obwohl sie ERST NACH der Frist heimkommt (08:30) – das ist die Rückfahrt")
    r1 = next(g for g in lk["runden"] if g["runde"] == 1)
    check(not r1["verletzt"],
          "die späte Heimkehr ist KEINE Fristverletzung (sonst falscher Alarm)")
    # Tour 1: Frist 08:00 − letzter Kunde 06:00+10*300=06:50 → 1:10 h. Runde 1: 1:00 + 1:10.
    check(r1["frei"] == 3600 + 4200,
          f"Runde 1 hat 1:00 h + 1:10 h = 2:10 h frei (ist {r1['frei']} s)")


def test_nicht_machbar_dedup_ueber_ref_key_und_runde():
    """Ein Kunde mit bedarf 3 steht dreimal im Plan. Fällt nur SEINE Runde-2-Lieferung aus,
    ist das ein echter Ausfall – Dedup über den ref_key ALLEIN würde ihn verschlucken."""
    from common import kennzahlen as kz
    offen = kz.nicht_machbar(_plan())
    check(len(offen) == 2,
          f"zwei Runden desselben Kunden = zwei Ausfälle, das exakte Duplikat fällt weg "
          f"(sind {len(offen)})")
    check([e["runde"] for e in offen] == [1, 2], "nach Runde sortiert")
    check(all(e["name"] == "WEIT DRAUSSEN GMBH" for e in offen), "Kunde benannt")
    check(all(e["grund"] for e in offen), "jeder Ausfall hat einen Grund im Klartext")
    check(kz.nicht_machbar({"meta": {}}) == [], "leerer Plan → leere Liste (keine Panik)")


def test_spaet_bilanz_trennt_verzug_von_rauschen():
    """Ein Verzug von Sekunden ist kein Planungsbefund. Wird er als „+1 min" rot gemeldet,
    glaubt niemand mehr der Liste – deshalb zählt spaet_bilanz() `spuerbar` (≥ 60 s)
    getrennt."""
    from common import kennzahlen as kz
    plan = _plan()
    # Tour 1 endet 07:50; nächster Rundenstart 09:00 − 15 min Beladezeit = 08:45 → pünktlich.
    # Erst mit spaet_heim=True wird sie zum Befund (das Flag setzt der Solver).
    plan["touren"][0]["spaet_heim"] = True
    b = kz.spaet_bilanz(plan)
    check(b["gesamt"] == 1, f"eine Tour mit spaet_heim (sind {b['gesamt']})")
    e = b["befunde"][0]
    check(e["verzug"] == 1200,
          f"Folgetour 3 startet 09:20 statt 09:00 → 20 min Verzug (sind {e['verzug']} s)")
    check(e["folge_tour"] == 3 and e["folge_kunden"] == 3,
          "die Folgetour desselben Fahrers wird benannt, mit ihrer Kundenzahl")
    check(e["wirkung"] == "verzug" and b["spuerbar"] == 1, "≥ 1 min → spürbar")
    check(e["bereit"] == e["ende"] + 900, "„bereit“ = Heimkehr + Beladezeit")

    # Derselbe Fall mit 30 s Verzug: gezählt, aber NICHT als spürbar.
    plan["touren"][2]["stopps"][0]["ankunft_sek"] = 9 * 3600 + 30
    b2 = kz.spaet_bilanz(plan)
    check(b2["mit_verzug"] == 1 and b2["spuerbar"] == 0 and b2["unter_minute"] == 1,
          "30 s Verzug: gezählt, aber als Sekundenrauschen ausgewiesen (nicht „+1 min“)")


# Wörter, die einem Leser verraten, dass er ein unfertiges Programm vor sich hat. Tom
# (14.07.2026): „alle Wörter wie Annahme, erfunden, zu klären, die einen Rückschluss auf den
# Prototypen oder eine Entwicklung zulassen, entfernen." Der Betriebsleiter sieht diese Seiten.
#
# Ausgenommen: `sync_annahme` – das ist die WAREN-Annahme (ein Stopp-Typ), kein Prototyp-Wort.
PROTOTYP_WOERTER = ["Annahme", "erfunden", "ERFUNDEN", "zu klären", "UNGEPRÜFT",
                    "ungeprüft", "Prototyp", "Platzhalter", "geraten", "noch nicht geliefert",
                    "nicht gemessen", "mit dem Betrieb abgestimmt", "der Betrieb muss"]


def test_stellschrauben_ohne_prototyp_sprech():
    """Die Parameter-Tabelle sagt, was ein Wert BEWIRKT – nicht, wie sicher er ist.

    Dieselbe Information, nur verwertbar: „Jede Minute mehr kostet 4,8 Stunden am Tag" hilft
    dem Leiter; „UNGEPRÜFT" sagt ihm nur, dass wir es nicht wissen.

    Sie ist auch SACHLICH: keine Superlative („der größte Hebel"), keine hart hineingeschriebene
    Messzahl – die wäre beim nächsten Datenstand falsch (Tom, 15.07.2026: „da werden
    Funktionen und Einstellungen beschrieben").
    """
    from common import kennzahlen as kz
    ann = kz.annahmen(_plan())
    check(any("Rundenzeiten" in a["was"] for a in ann), "die Rundenzeiten stehen drin")
    check(any(a["was"] == "Rückkehr-Modus" and a["wert"] == "weich" for a in ann),
          "der Rückkehr-Modus steht mit seinem Wert drin")
    check(all(a["hinweis"] for a in ann), "jeder Parameter sagt, was an ihm hängt")
    check(all("status" not in a for a in ann),
          "kein Status-Chip mehr („erfunden“ / „Annahme“)")

    # Und KEIN Wort verrät mehr, dass hier etwas unfertig ist.
    text = " ".join(f'{a["was"]} {a["wert"]} {a["hinweis"]}' for a in ann)
    gefunden = [w for w in PROTOTYP_WOERTER if w in text]
    check(not gefunden, f"kein Prototyp-Wort in der Tabelle (gefunden: {gefunden})")

    html_ = de.annahmen_abschnitt(ann)
    gefunden_html = [w for w in PROTOTYP_WOERTER if w in html_]
    check(not gefunden_html,
          f"…und keins im gerenderten Abschnitt (gefunden: {gefunden_html})")
    check("Parameter dieses Laufs" in html_,
          "der Abschnitt heißt jetzt „Parameter dieses Laufs“")

    # SACHLICHE SPRACHE: kein Superlativ, keine Verhandlungssprache, keine feste Messzahl.
    ton = [w for w in ("größte", "Hebel", "Stellschraube", "verhandel", "207 km")
           if w in text or w in html_]
    check(not ton, f"kein Superlativ und keine hart notierte Messzahl (gefunden: {ton})")


def test_ganzes_dashboard_ohne_prototyp_sprech():
    """Die GANZE Seite, nicht nur ein Abschnitt – inklusive CSS-Kommentaren.

    Ein Kommentar im Stylesheet landet mit im ausgelieferten HTML. Genau dort stand:
    „die Zahlen stimmen, aber ihre Grundlage ist eine Annahme“ – ein Satz, den niemand
    geschrieben hatte, um ihn zu zeigen, und der trotzdem in der Datei stand, die zum
    Betriebsleiter geht.
    """
    # Die Entscheidungsliste kommt aus einer DATEI (output/verbesserungen.json). Ohne diesen
    # Zeiger läse der Test die echte – und wäre je nach letztem Lauf mal grün, mal rot.
    import tempfile
    from pathlib import Path as _P
    seite = de.baue_html(_plan(), "Testlauf",
                         verbesserungen_pfad=_P(tempfile.gettempdir()) / "gibt-es-nicht.json")
    # `sync_annahme` ist die WAREN-Annahme (ein Stopp-Typ), kein Prototyp-Wort.
    sauber = seite.replace("sync_annahme", "").replace("Sync-Annahme", "")
    gefunden = sorted({w for w in PROTOTYP_WOERTER if w in sauber})
    check(not gefunden,
          f"kein Prototyp-Wort auf der ganzen Seite – auch nicht im CSS-Kommentar "
          f"(gefunden: {gefunden})")


def test_gantt_trennt_kundenzeit_von_heimfahrt():
    """Das Gantt muss „am Kunden" und „leer heim" in zwei Tönen zeigen – sonst sieht die
    Heimfahrt nach einer Fristverletzung aus. Und die Beladezeit muss schraffiert sein."""
    from common import kennzahlen as kz
    plan = _plan()
    schichten = kz.fahrer_schichten(plan)
    svg = de.svg_schichten(schichten, plan["meta"]["runden_starts_sek"],
                           plan["meta"]["runden_fristen_sek"],
                           plan["meta"]["wechselzeit_sek"])
    check('id="belade"' in svg and 'url(#belade)' in svg,
          "die Beladezeit ist als Schraffur-Pattern gezeichnet")
    check('opacity="0.3"' in svg, "die Heimfahrt („leer heim“) ist blass abgesetzt")
    check("leer zurück ins Depot" in svg, "…und im Tooltip als Rückfahrt benannt")
    # Die Rundenfenster (Versprechen an den Kunden) sind Bänder mit Beschriftung.
    check("R1 06:00–08:00" in svg and "R2 09:00–11:00" in svg,
          "beide Rundenfenster sind als beschriftetes Band gezeichnet")
    check("Runde 1: Abfahrt 06:00, beim Kunden bis 08:00" in svg,
          "das Band sagt, was es bedeutet: Frist gilt BEIM KUNDEN")


def test_svg_stacked_ueberlast_bleibt_sichtbar():
    """Audit-Fund: MAX_TOURDAUER_H und ARBEITSZEIT_H sind unabhängig einstellbar, eine
    Tour kann also >100 % Zeit-Auslastung haben. svg_stacked() skalierte bisher starr
    auf arbeit_sek – Balkenende und Dauer-Label liefen dann aus der SVG-viewBox und
    wurden (CSS-Default overflow:hidden) unsichtbar, ohne jeden Hinweis."""
    arbeit = 28800  # 8 h
    zeilen = [
        {"tour_id": 1, "farbe": "#2a78d6", "dauer": 40000,
         "fahrzeit": 25000, "haltezeit": 5000, "wartezeit": 10000},
        {"tour_id": 2, "farbe": "#6fa8e8", "dauer": int(0.62 * arbeit),
         "fahrzeit": int(0.4 * arbeit), "haltezeit": int(0.1 * arbeit),
         "wartezeit": int(0.12 * arbeit)},
    ]
    svg = de.svg_stacked(zeilen, arbeit)

    # Die viewBox-Breite wird AUS dem SVG gelesen, nicht hier festgeschrieben: Sie ist ein
    # Layoutwert (13.07.2026 von 644 auf 540 px geändert, damit die Diagrammschrift nicht
    # mehr auf 6 px gestaucht wird). Der Test hängt an der Aussage „Label bleibt drin“,
    # nicht an der Zahl.
    import re
    m_vb = re.search(r'viewBox="0 0 ([\d.]+) ', svg)
    check(m_vb is not None, "SVG hat eine viewBox")
    breite = float(m_vb.group(1)) if m_vb else 0

    # Das Dauer-Label der überlasteten Tour 1 (11:06 h) muss im Markup stehen …
    check("11:06 h" in svg, "Dauer-Label der überlasteten Tour ist im SVG vorhanden")
    # … UND seine x-Koordinate darf die viewBox nicht verlassen (der eigentliche Bug:
    # das Label stand vorher weit jenseits des rechten Rands).
    for m in re.finditer(r'<text x="([\d.]+)"[^>]*>(-?\d+:\d{2} h)</text>', svg):
        x = float(m.group(1))
        check(x <= breite, f"Label '{m.group(2)}' bei x={x} liegt innerhalb der viewBox ({breite})")

    # Auch Tour 2 (unter Arbeitszeit) bleibt weiterhin korrekt sichtbar.
    check(de.hm_dauer(zeilen[1]["dauer"]) in svg,
          "Dauer-Label der normal ausgelasteten Tour vorhanden")


# --- Der Parameter-Wächter ---------------------------------------------------------------
#
# Am 13.07.2026 standen in der .env R2 ab 09:45 und R3 ab 12:00 statt der dokumentierten
# 09:30 / 11:45. Beide Runden hatten damit eine Viertelstunde weniger, und Runde 2 ist der
# Engpass. Der Plan brauchte zwei Fahrer mehr und fuhr gut 200 km weiter – und NICHTS in der App
# sagte, was sich geändert hatte. Der „Ergebnis veraltet“-Hinweis half nicht: Es WAR ja neu
# gerechnet.

def _plan_meta():
    return {"runden_starts_sek": [23400, 34200, 42300, 54000],     # 06:30 09:30 11:45 15:00
            "runden_fristen_sek": [33300, 41400, 53100, 59400],
            "wechselzeit_sek": 900, "haltezeit_sek": 180, "arbeitszeit_sek": 36000,
            "rueckkehr_modus": "weich", "prio_anteil": 0.6, "prio_quelle": "bedarf",
            "leerlauf_gewicht": 1.0}


def test_zusagen_diff_findet_die_verschobene_runde():
    from common import stand

    plan = _plan_meta()
    check(stand.zusagen_diff(plan, de._MetaAlsConfig(plan)) == [],
          "gleiche Zusagen → keine Abweichung (kein Fehlalarm)")

    # Genau der reale Fall: Runde 2 startet 15 min später, die Frist bleibt.
    verschoben = dict(plan, runden_starts_sek=[23400, 35100, 43200, 54000])
    abw = stand.zusagen_diff(verschoben, de._MetaAlsConfig(plan))
    namen = {a["name"] for a in abw}
    check("Runde 2 · Abfahrt" in namen and "Runde 3 · Abfahrt" in namen,
          f"die verschobenen Rundenstarts werden BEIM NAMEN genannt ({sorted(namen)})")
    r2 = next(a for a in abw if a["name"] == "Runde 2 · Abfahrt")
    check((r2["im_plan"], r2["jetzt"]) == ("09:45", "09:30"),
          f"…mit vorher/nachher als Uhrzeit ({r2['im_plan']} → {r2['jetzt']})")

    # Auch der Schalter, um den sich alles dreht.
    modus = stand.zusagen_diff(dict(plan, rueckkehr_modus="rueckkehr"),
                               de._MetaAlsConfig(plan))
    check(any(a["name"] == "Rückkehr-Modus" for a in modus),
          "ein anderer Rückkehr-Modus wird erkannt (gemessen: zwei Fahrer Unterschied)")

    # Eine ältere tours.json kennt die neuen Felder nicht – dann wird NICHTS behauptet.
    alt = {k: v for k, v in plan.items() if k != "leerlauf_gewicht"}
    check(not [a for a in stand.zusagen_diff(alt, de._MetaAlsConfig(plan))
               if a["name"] == "Leerlauf-Gewicht"],
          "ein Feld, das der alte Plan nicht kennt, erzeugt keinen Fehlalarm")


def test_dashboard_warnt_vor_veralteter_entscheidungsliste():
    """Die Datei entsteht NUR bei „Verbesserungen suchen“; ▶ Berechnen liest sie bloß.
    Wer eine Zusage ändert und neu rechnet, bekommt sonst eine Grundlinie („12 Fahrer“),
    die zum Plan über ihr gar nicht gehört – mit heutigem Datum darunter."""
    import json
    import tempfile
    from pathlib import Path

    plan = _plan_meta()
    liste = {
        "gerechnet_am": "2026-07-13 18:02", "sekunden_je_variante": 60,
        "grundlinie": {"fahrer": 12, "km": 3282, "unmoeglich": 0},
        "parameter": dict(plan, runden_starts_sek=[23400, 35100, 43200, 54000],
                          rueckkehr_modus="rueckkehr"),
        "vorschlaege": [],
    }
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "v.json"
        p.write_text(json.dumps(liste), encoding="utf-8")

        html_ = de.verbesserungen_abschnitt(pfad=p, plan_meta=plan)
        check("gehört zu anderen Zusagen" in html_,
              "das Dashboard warnt, wenn die Liste nicht zum Plan gehört")
        check("09:45" in html_ and "09:30" in html_,
              "…und nennt die Werte beider Seiten")
        # Die Warnung muss VOR den Zahlen stehen – darunter wäre sie eine Fußnote.
        check(html_.index("anderen Zusagen") < html_.index("Gerechnet am"),
              "…und zwar VOR der Grundlinie, nicht als Fußnote darunter")

        # Passt die Liste zum Plan, wird nicht gewarnt (ein Fehlalarm entwertet die Warnung).
        liste["parameter"] = dict(plan)
        p.write_text(json.dumps(liste), encoding="utf-8")
        check("gehört zu anderen Zusagen" not in de.verbesserungen_abschnitt(
            pfad=p, plan_meta=plan), "…und schweigt, wenn alles zusammenpasst")


def test_kein_prototyp_wort_in_irgendeinem_sichtbaren_text():
    """Der Riegel: KEIN nutzersichtbarer String darf verraten, dass hier etwas unfertig ist.

    Geprüft werden die STRING-LITERALE (per AST), nicht der Quelltext als Ganzes – Kommentare
    dürfen und sollen sagen, was Sache ist. Nur was der Betriebsleiter LIEST, muss sauber sein.

    Docstrings sind ausgenommen: Sie sind Dokumentation für Entwickler, kein UI-Text.

    Wer künftig „(Annahme)“ oder „noch ungeprüft“ in ein QLabel schreibt, macht diesen Test
    rot – und zwar bevor es in einer Vorführung auf der Leinwand steht.
    """
    import ast

    # `common/editor.py` gehört DAZU: Seine ValueError-Texte landen 1:1 in einer QMessageBox
    # vor dem Betriebsleiter (gui/app_gui.py: `except ValueError as exc: QMessageBox.warning(...)`).
    # Genau so ist „Ohne sie wäre jede Verteilung geraten" durchgerutscht – der Wächter sah die
    # Datei nicht an. Was in einem Dialog landen KANN, muss hier stehen.
    DATEIEN = ["gui/app_gui.py", "gui/routen_editor.py", "gui/zeitleiste.py",
               "gui/hilfe_inhalt.py", "output-agent/dashboard_export.py",
               "output-agent/pdf_export.py", "output-agent/map_export.py",
               "orchestrator/run_pipeline.py", "common/kennzahlen.py",
               "common/editor.py", "config.py"]
    # `sync_annahme` / „Sync-Annahme“ sind die WAREN-Annahme (ein Stopp-Typ) – kein
    # Prototyp-Wort. Ein globales Suchen-und-Ersetzen darauf zerstört das Sync-Modell.
    #
    # Dazu die deutschen Fließtexte der Übergabe (common/editor.py prüft, ob Abgabe und
    # Annahme derselben Ware zusammenpassen). Sie werden VOR der Wortsuche entfernt, damit die
    # Waren-Annahme nicht als „Annahme“ im Sinne von „ungeprüfte Annahme“ gilt. Bewusst als
    # ganze Wendungen und nicht als blankes „Annahme“ – sonst wäre das Wort überall blind.
    AUSNAHMEN = ("sync_annahme", "Sync-Annahme", "sync_abgabe",
                 "Abgabe und Annahme", "Annahme-Tour", "der Annahme", "Annahme (erwartet",
                 "× Annahme", "Annahme angefahren")

    fundstellen = []
    for rel in DATEIEN:
        pfad = os.path.join(_REPO, rel)
        if not os.path.exists(pfad):
            continue
        quelle = open(pfad, encoding="utf-8").read()
        baum = ast.parse(quelle, filename=rel)

        # Docstrings einsammeln, damit wir sie überspringen können.
        docstrings = set()
        for knoten in ast.walk(baum):
            if isinstance(knoten, (ast.Module, ast.ClassDef, ast.FunctionDef,
                                   ast.AsyncFunctionDef)):
                d = ast.get_docstring(knoten, clean=False)
                if d:
                    docstrings.add(d)

        for knoten in ast.walk(baum):
            if not isinstance(knoten, ast.Constant) or not isinstance(knoten.value, str):
                continue
            text = knoten.value
            if text in docstrings:
                continue
            sauber = text
            for a in AUSNAHMEN:
                sauber = sauber.replace(a, "")
            for wort in PROTOTYP_WOERTER:
                if wort in sauber:
                    fundstellen.append(f"{rel}:{knoten.lineno} [{wort}] "
                                       f"{' '.join(text.split())[:60]}")
                    break

    check(not fundstellen,
          f"kein Prototyp-Wort in einem sichtbaren Text ({len(fundstellen)} Fund(e))")
    for f in fundstellen[:10]:
        print(f"      {f}")


def test_farbige_kaesten_bringen_ihre_textfarbe_mit():
    """Ein Kasten mit eigenem Hintergrund MUSS auch seine Textfarbe setzen.

    Die Seite bekommt ihre Palette über CSS-Variablen (`--text-primary`). Im Fenster der App
    ist das im dunklen Thema **Weiß**. Ein Kasten, der nur `background:#eaf2fa` setzt und die
    Textfarbe erbt, zeigt also **weiße Schrift auf hellblauem Grund** – unlesbar. Genau so
    gemeldet (14.07.2026): Der Hinweis über den Rundenzeiten war nicht zu entziffern.

    Die `.warnung` macht es seit jeher richtig (background UND color). Die Kopie hatte die
    halbe Regel vergessen.
    """
    import re
    quelle = open(os.path.join(_REPO, "output-agent", "dashboard_export.py"),
                  encoding="utf-8").read()
    ohne_farbe = []
    for m in re.finditer(r"^\s*\.([\w-]+)\s*\{\{([^}]*)\}\}", quelle, re.M):
        name, body = m.group(1), m.group(2)
        if "background:#" in body and "color:" not in body:
            ohne_farbe.append(name)
    check(not ohne_farbe,
          f"jeder Kasten mit eigenem Hintergrund setzt auch seine Textfarbe "
          f"(ohne: {ohne_farbe})")


# --- Die farbigen Kästen: GEMESSEN, nicht gelesen ---------------------------
#
# Der Test darüber ist eine Regex über den QUELLTEXT. Er kann prinzipiell nicht sehen, ob eine
# Regel von einer SPÄTEREN überschrieben wird – und genau das war der Fehler: Die dunkle
# `.hinweis`-Regel stand in einem `@media (prefers-color-scheme: dark)`-Block VOR der hellen
# Basisregel. Ein Media-Query erhöht die Spezifität nicht, bei Gleichstand gewinnt die spätere
# Regel. Der Quelltext sah gesund aus, der Kasten war im dunklen Thema weiß
# (gemessen: background rgb(234,242,250) auf body rgb(23,28,36)).
#
# PRÜFEN HEISST MESSEN. Dieser Test lädt die Seite in einen echten Browser und liest
# getComputedStyle – für den Kasten UND für seine Fettschrift (`.hinweis b` schlägt mit
# Spezifität (0,1,1) jede `.hinweis`-Regel; wer nur den Grund umfärbt, macht den fetten Satz
# unsichtbar).

# Eine dunkle App-Palette, wie sie gui/design.web_farben() im dunklen Thema liefert. Sie muss
# nicht Zeichen für Zeichen mit gui/design.py übereinstimmen – geprüft wird, dass die Kästen
# einem DUNKLEN Seitengrund folgen, egal was das Betriebssystem gerade meint.
_DUNKLE_PALETTE = {
    "page": "#171c24", "surface-1": "#1e242e", "text-primary": "#e4e9f0",
    "text-secondary": "#98a4b6", "muted": "#6d7a8c", "grid": "#29313c",
    "baseline": "#333c4a", "series-1": "#6ba7d4", "series-2": "#1b2f3f",
    "series-3": "#1e3a54", "border": "#29313c",
}

_KASTEN_DIAG = """<script>
window.addEventListener('load', function () {
  function probe(cls, inner) {
    var d = document.createElement('div');
    d.className = cls; d.innerHTML = inner; document.body.appendChild(d); return d;
  }
  function st(el) {
    if (!el) return null;
    var c = getComputedStyle(el);
    return {bg: c.backgroundColor, fg: c.color};
  }
  var h = document.querySelector('.hinweis');
  var hb = h ? h.querySelector('b') : null;
  var w = probe('warnung', 'Warnung');
  var b = probe('blocker', '<h2>Blocker</h2><p>Text</p>');
  var d = document.createElement('div');
  d.id = '__diag';
  d.textContent = JSON.stringify({
    dark_media: window.matchMedia('(prefers-color-scheme: dark)').matches,
    body: st(document.body),
    hinweis: st(h),
    // Fettschrift: eigene Farbe, aber der Grund des Kastens.
    hinweis_b: (h && hb) ? {bg: st(h).bg, fg: st(hb).fg} : null,
    warnung: st(w),
    blocker: st(b),
    blocker_h2: {bg: st(b).bg, fg: st(b.querySelector('h2')).fg}
  });
  document.body.appendChild(d);
});
</script>"""


def _chromium():
    import shutil
    for name in ("chromium-browser", "chromium", "google-chrome", "chrome"):
        pfad = shutil.which(name)
        if pfad:
            return pfad
    return None


def _messe_kaesten(farben):
    """Seite bauen, in Chromium laden, die echten Farben auslesen."""
    import json as _json
    import subprocess
    import tempfile
    from pathlib import Path as _P

    seite = de.baue_html(_plan(), "Farbmessung", farben=farben,
                         verbesserungen_pfad=_P(tempfile.gettempdir()) / "gibt-es-nicht.json")
    seite = seite.replace("</head>", _KASTEN_DIAG + "</head>", 1)
    with tempfile.TemporaryDirectory() as tmp:
        pfad = os.path.join(tmp, "dashboard.html")
        with open(pfad, "w", encoding="utf-8") as fh:
            fh.write(seite)
        proc = subprocess.run(
            [_chromium(), "--headless", "--disable-gpu", "--no-sandbox",
             "--virtual-time-budget=8000", "--dump-dom", f"file://{pfad}"],
            capture_output=True, text=True, timeout=120)
    treffer = re.search(r'id="__diag"[^>]*>(.*?)</div>', proc.stdout, re.S)
    if not treffer:
        return None
    import html as _html
    return _json.loads(_html.unescape(treffer.group(1)))


def _rgb(text):
    """'rgb(23, 28, 36)' / 'rgba(…)' → (r, g, b)."""
    zahlen = [float(x) for x in re.findall(r"[\d.]+", text or "")]
    return tuple(zahlen[:3]) if len(zahlen) >= 3 else (255.0, 255.0, 255.0)


def _leuchtdichte(rgb):
    def kanal(w):
        w = w / 255
        return w / 12.92 if w <= 0.03928 else ((w + 0.055) / 1.055) ** 2.4
    r, g, b = (kanal(w) for w in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _kontrast(vordergrund, hintergrund):
    """WCAG-Kontrastverhältnis (1…21). Gerechnet, nicht geschätzt."""
    a, b = sorted((_leuchtdichte(_rgb(vordergrund)), _leuchtdichte(_rgb(hintergrund))),
                  reverse=True)
    return (a + 0.05) / (b + 0.05)


def _pruefe_lesbar(d, wo):
    """Jeder Kasten: Kontrast ≥ 4,5 (WCAG AA) – auch die Fettschrift."""
    for name in ("hinweis", "hinweis_b", "warnung", "blocker", "blocker_h2"):
        kasten = d.get(name)
        if not kasten:
            check(False, f"{wo}: .{name} nicht messbar")
            continue
        k = _kontrast(kasten["fg"], kasten["bg"])
        check(k >= 4.5,
              f"{wo}: .{name} lesbar – Kontrast {k:.1f}:1 ≥ 4,5 "
              f"({kasten['fg']} auf {kasten['bg']})")


def test_kaesten_folgen_der_app_palette_nicht_dem_betriebssystem():
    """DER Test zu Toms Meldung („weißes hinweisfeld, sehr schlecht zu lesen").

    Die Seite bekommt die DUNKLE App-Palette – wie im Fenster. Dann MUSS jeder Kasten einen
    dunklen Grund haben, egal was `prefers-color-scheme` des Systems sagt. Vor dem Fix war
    `.hinweis` hier hellblau (#eaf2fa): Die dunkle Regel stand im Media-Block VOR der hellen
    Basisregel und verlor.
    """
    d = _messe_kaesten(_DUNKLE_PALETTE)
    check(d is not None, "Diagnose-DOM erreichbar (Seite wurde geladen)")
    if not d:
        return
    check(_leuchtdichte(_rgb(d["body"]["bg"])) < 0.18,
          f"die Seite ist dunkel (body {d['body']['bg']})")
    for name in ("hinweis", "warnung", "blocker"):
        bg = d[name]["bg"]
        check(_leuchtdichte(_rgb(bg)) < 0.18,
              f".{name} hat einen DUNKLEN Grund ({bg}) – kein weißer Kasten in dunkler App")
    _pruefe_lesbar(d, "dunkle App-Palette")
    # Der Hinweis erklärt, die Warnung mahnt: Sie dürfen nicht gleich aussehen.
    check(_rgb(d["hinweis"]["bg"]) != _rgb(d["warnung"]["bg"])
          or _rgb(d["hinweis"]["fg"]) != _rgb(d["warnung"]["fg"]),
          "Hinweis und Warnung bleiben unterscheidbar (nicht dieselbe Farbe)")
    # Und die Fettschrift trägt den warmen Akzent – sichtbar, nicht nur „nicht unsichtbar".
    r, g, b = _rgb(d["hinweis_b"]["fg"])
    check(r > b, f"die Fettschrift im Hinweis ist warm/orange (rgb {r:.0f},{g:.0f},{b:.0f})")


def test_exportdatei_folgt_dem_systemthema():
    """Ohne Palette (die Datei, die der Betrieb per Mail bekommt) folgt die Seite dem System.

    Sie muss in BEIDEN Themen lesbar sein – und der Kasten muss zum Seitengrund passen.
    """
    d = _messe_kaesten(None)
    check(d is not None, "Diagnose-DOM erreichbar (Exportfassung geladen)")
    if not d:
        return
    dunkel = _leuchtdichte(_rgb(d["body"]["bg"])) < 0.18
    check(dunkel == d["dark_media"],
          f"Seitengrund folgt dem Systemthema (dunkel={dunkel}, "
          f"prefers-color-scheme: dark = {d['dark_media']})")
    for name in ("hinweis", "warnung", "blocker"):
        hell_genug = _leuchtdichte(_rgb(d[name]["bg"])) < 0.18
        check(hell_genug == dunkel,
              f".{name} passt zum Seitengrund ({d[name]['bg']})")
    _pruefe_lesbar(d, "Exportfassung")


def main():
    if not _chromium():
        print("HINWEIS: kein Chromium/Chrome gefunden – die beiden Farbmessungen werden "
              "ÜBERSPRUNGEN (dnf install chromium).")
    for fn in ([test_zeit_auslastung_formel, test_wartezeit_nie_negativ,
               test_tour_zeiten_felder_bevorzugt, test_fallback_alte_tours_json,
               test_sync_flag, test_bin_packing_bekannte_zahl,
               test_bin_packing_exakt_voll, test_bin_packing_ueberlange_tour,
               test_bin_packing_arbeitszeit_null,
               test_haltezeit_null_bleibt_null,
               test_arbeitszeit_ungueltig_faellt_zurueck,
               test_fahrer_bedarf_ehrlich,
               test_svg_stacked_ueberlast_bleibt_sichtbar,
               # Die Schwachstellen (Runden-Modell, 13.07.2026)
               test_teure_touren_km_je_kunde,
               test_luecke_ist_frist_minus_letzter_kunde,
               test_nicht_machbar_dedup_ueber_ref_key_und_runde,
               test_spaet_bilanz_trennt_verzug_von_rauschen,
               test_stellschrauben_ohne_prototyp_sprech,
               test_ganzes_dashboard_ohne_prototyp_sprech,
               test_kein_prototyp_wort_in_irgendeinem_sichtbaren_text,
               test_farbige_kaesten_bringen_ihre_textfarbe_mit,
               test_gantt_trennt_kundenzeit_von_heimfahrt,
               # Der Parameter-Wächter (13.07.2026 – zwei Fahrer, die niemand bemerkt hat)
               test_zusagen_diff_findet_die_verschobene_runde,
               test_dashboard_warnt_vor_veralteter_entscheidungsliste]
               # Die Farbmessung braucht einen echten Browser (14.07.2026).
               + ([test_kaesten_folgen_der_app_palette_nicht_dem_betriebssystem,
                   test_exportdatei_folgt_dem_systemthema] if _chromium() else [])):
        print(fn.__name__)
        fn()
    print()
    if _fehler:
        print(f"FEHLGESCHLAGEN: {len(_fehler)} Prüfung(en): {', '.join(_fehler)}")
        return 1
    print("ALLE TESTS GRÜN ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

