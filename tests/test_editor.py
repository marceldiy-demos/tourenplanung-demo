#!/usr/bin/env python3
"""Tests für den Routen-Editor-Kern (common/editor.py).

Synthetische Mini-Touren (inkl. Sync-Paar über zwei Touren und Split-Kunde);
die Fahrzeiten kommen aus einer Fake-Funktion (600 s / 1000 m je Kante) –
deterministisch, kein Netz/OSRM nötig. Am Ende zusätzlich ein Lauf gegen die
ECHTE output/tours.json und das echte OSRM (localhost); dieser Teil wird
übersprungen, wenn Datei oder OSRM fehlen.

    python3 tests/test_editor.py

Exitcode 0 = alle Tests grün, sonst 1.
"""
import copy
import json
import os
import sys
import tempfile

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _REPO)

from common import editor  # noqa: E402
from common import kennzahlen  # noqa: E402

_fehler = []


def check(bedingung, name):
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


def check_raises(fn, name):
    try:
        fn()
    except ValueError:
        check(True, name)
    else:
        check(False, name + " (KEIN ValueError geworfen)")


# --- Synthetische Lösung ------------------------------------------------------
# Tour 1 (Klein-1): Depot → c:1 → c:2 → c:7 (Split Teil 1) → Depot
# Tour 2 (Klein-2): Depot → c:4 → s:1 ABGABE → Depot                  (Geber)
# Tour 3 (Klein-3): Depot → s:1 ANNAHME → c:5 (Sync-Ziel) →
#                   c:7 (Split Teil 2) → Depot                        (Nehmer)
#
# Seit dem Runden-Umbau (13.07.2026) tragen die Stopps KEINE Ladung mehr: Die
# Fahrzeug-Ladekapazität ist entfallen („kein einschränkender Faktor“, der Betrieb), und mit
# ihr das Feld 'ladung_nach'. Ein Stopp ist nur noch ein Ort mit einer Uhrzeit.

def _stopp(seq, typ, key, name, ankunft, abfahrt, i=0):
    return {"seq": seq, "stop_typ": typ, "ref_key": key, "name": name,
            "adresse": name, "lat": 52.52 + i * 0.01, "lon": 13.405 + i * 0.01,
            "ankunft_sek": ankunft, "abfahrt_sek": abfahrt}


def frische_loesung():
    meta = {"tour_start_sek": 28800, "haltezeit_sek": 180, "time_factor": 1.0,
            "arbeitszeit_sek": 28800, "max_tourdauer_sek": 28800, "offmap_kunden": []}
    t1 = {"tour_id": 1, "vehicle_id": 1, "vehicle_name": "Klein-1", "farbe": "#e6194B",
          "fahrzeit_sek": 2400, "distanz_m": 4000, "dauer_sek": 2940,
          "haltezeit_sek": 540, "wartezeit_sek": 0, "geometrie": [],
          "geometrie_fallback": False,
          "stopps": [
              _stopp(0, "depot", "depot", "Depot", 28800, 28800, 0),
              _stopp(1, "kunde", "c:1", "Kunde 1", 29400, 29580, 1),
              _stopp(2, "kunde", "c:2", "Kunde 2", 30180, 30360, 2),
              _stopp(3, "kunde", "c:7", "Kunde 7 (Split)", 30960, 31140, 3),
              _stopp(4, "depot", "depot", "Depot", 31740, 31740, 0),
          ]}
    t2 = {"tour_id": 2, "vehicle_id": 2, "vehicle_name": "Klein-2", "farbe": "#3cb44b",
          "fahrzeit_sek": 1800, "distanz_m": 3000, "dauer_sek": 2160,
          "haltezeit_sek": 360, "wartezeit_sek": 0, "geometrie": [],
          "geometrie_fallback": False,
          "stopps": [
              _stopp(0, "depot", "depot", "Depot", 28800, 28800, 0),
              _stopp(1, "kunde", "c:4", "Kunde 4", 29400, 29580, 4),
              _stopp(2, "sync_abgabe", "s:1", "Übergabe (Abgabe)", 30000, 30180, 5),
              _stopp(3, "depot", "depot", "Depot", 30960, 30960, 0),
          ]}
    t3 = {"tour_id": 3, "vehicle_id": 3, "vehicle_name": "Klein-3", "farbe": "#4363d8",
          "fahrzeit_sek": 2400, "distanz_m": 4000, "dauer_sek": 3240,
          "haltezeit_sek": 540, "wartezeit_sek": 300, "geometrie": [],
          "geometrie_fallback": False,
          "stopps": [
              _stopp(0, "depot", "depot", "Depot", 28800, 28800, 0),
              _stopp(1, "sync_annahme", "s:1", "Übergabe (Annahme)", 30300, 30480, 5),
              _stopp(2, "kunde", "c:5", "Kunde 5 (Sync-Ziel)", 31080, 31260, 6),
              _stopp(3, "kunde", "c:7", "Kunde 7 (Split)", 31860, 32040, 3),
              _stopp(4, "depot", "depot", "Depot", 32040 + 600, 32040 + 600, 0),
          ]}
    return {"meta": meta, "touren": [t1, t2, t3]}


SYNC_ZIELE = {"s:1": "c:5"}


def fake_fahrzeit(punkte):
    """Fake-Matrix: 600 s / 1000 m je Kante, 0 auf der Diagonale."""
    n = len(punkte)
    dur = [[0 if i == j else 600 for j in range(n)] for i in range(n)]
    dist = [[0 if i == j else 1000 for j in range(n)] for i in range(n)]
    return dur, dist


def fake_kaputt(punkte):
    raise RuntimeError("OSRM nicht erreichbar (Fake)")


def _typen(befunde):
    return sorted({b["typ"] for b in befunde})


# --- Tests: Grundzustand ---------------------------------------------------------

def test_keine_ladungskette_mehr():
    """Die Ladungskette ist ersatzlos entfallen – und darf nicht zurückkehren.

    Sie war der gefährlichste Rest des Mengen-Modells: ``_nach_umbau()`` schrieb sie bei
    JEDER Strukturänderung in tours.json zurück. Wäre sie stehengeblieben, hätte der Editor
    aus der RUNDENZAHL eine Ladungsbilanz kumuliert und in die Datei gespeichert, die Karte,
    PDF und Dashboard lesen."""
    check(not hasattr(editor, "_bedarfe_ableiten"),
          "editor._bedarfe_ableiten() gibt es nicht mehr")
    check(not hasattr(editor, "_ladung_neu"),
          "editor._ladung_neu() gibt es nicht mehr")
    sol = frische_loesung()
    editor.stopp_verschieben(sol, 1, 1, 2)
    alle = [s for t in sol["touren"] for s in t["stopps"]]
    check(not any("ladung_nach" in s for s in alle),
          "auch nach einem Umbau trägt kein Stopp ein Feld 'ladung_nach'")
    check(not any("bedarf" in s for s in alle),
          "und keiner ein (aus der Ladung geratenes) Feld 'bedarf'")


def test_baseline_ohne_befunde():
    sol = frische_loesung()
    befunde = editor.pruefe(sol, SYNC_ZIELE)
    check(befunde == [], "Ausgangslösung ist verletzungsfrei")


# --- Tests: verschieben / umhängen / entfernen ----------------------------------

def test_verschieben():
    sol = frische_loesung()
    editor.stopp_verschieben(sol, 1, 1, 2)   # c:1 hinter c:2
    t1 = editor._tour(sol, 1)
    check([s["ref_key"] for s in t1["stopps"]] ==
          ["depot", "c:2", "c:1", "c:7", "depot"], "Reihenfolge nach Verschieben")
    check([s["seq"] for s in t1["stopps"]] == [0, 1, 2, 3, 4], "seq neu nummeriert")
    check(t1.get("zeiten_ungeprueft") is True, "Tour als zeiten_ungeprueft markiert")


def test_verschieben_depot_schutz():
    sol = frische_loesung()
    check_raises(lambda: editor.stopp_verschieben(sol, 1, 0, 2),
                 "Start-Depot verschieben → ValueError")
    check_raises(lambda: editor.stopp_verschieben(sol, 1, 4, 2),
                 "End-Depot verschieben → ValueError")
    check_raises(lambda: editor.stopp_verschieben(sol, 1, 1, 0),
                 "Verschieben AUF Depot-Position → ValueError")
    check_raises(lambda: editor.stopp_verschieben(sol, 1, 99, 2),
                 "Index außerhalb → ValueError")
    check_raises(lambda: editor.stopp_verschieben(sol, 99, 1, 2),
                 "unbekannte Tour → ValueError")
    check(editor.pruefe(sol, SYNC_ZIELE) == [],
          "fehlgeschlagene Aktionen lassen die Lösung unverändert")


def test_entfernen():
    sol = frische_loesung()
    s = editor.stopp_entfernen(sol, 1, 2)    # c:2 raus
    check(s["ref_key"] == "c:2", "entfernter Stopp kommt zurück")
    check("bedarf" not in s,
          "…ohne erfundenes Feld 'bedarf' (es gibt keine Menge mehr zu raten)")
    check([x["ref_key"] for x in editor._tour(sol, 1)["stopps"]] ==
          ["depot", "c:1", "c:7", "depot"], "c:2 ist aus der Tour verschwunden")
    check_raises(lambda: editor.stopp_entfernen(sol, 1, 0),
                 "Depot entfernen → ValueError")


def test_umhaengen():
    sol = frische_loesung()
    editor.stopp_umhaengen(sol, 1, 2, 3, 1)  # c:2 vor die Sync-Annahme
    check([s["ref_key"] for s in editor._tour(sol, 1)["stopps"]] ==
          ["depot", "c:1", "c:7", "depot"], "Quelle: c:2 entfernt")
    check([s["ref_key"] for s in editor._tour(sol, 3)["stopps"]] ==
          ["depot", "c:2", "s:1", "c:5", "c:7", "depot"], "Ziel: c:2 eingefügt")
    check(editor._tour(sol, 1).get("zeiten_ungeprueft") is True and
          editor._tour(sol, 3).get("zeiten_ungeprueft") is True,
          "beide Touren als zeiten_ungeprueft markiert")
    check_raises(lambda: editor.stopp_umhaengen(sol, 3, 1, 1, 0),
                 "Umhängen auf Depot-Position 0 → ValueError")


def test_umhaengen_ist_atomar():
    """Ein FEHLGESCHLAGENES Umhängen darf den Stopp nicht verschlucken.

    Der Bug (13.07.2026, im Prüflauf gefunden): Die Runden-Prüfung saß in stopp_einfuegen –
    und stopp_umhaengen ruft erst stopp_entfernen, dann stopp_einfuegen. Bei einem Stopp aus
    der falschen Runde flog die ValueError also, NACHDEM er schon aus seiner Tour entnommen
    war. Er lag danach in keiner Tour, war nicht in der Ablage „Nicht zugeordnet", und der
    Undo-Stapel war leer: Ein Kunde verschwand lautlos aus dem Plan (288 → 287), und der
    Nutzer sah nur „Aktion fehlgeschlagen" und dachte, es sei nichts passiert.

    Die Regel heißt: erst prüfen, dann entnehmen. Dieser Test hält sie fest.
    """
    sol = frische_loesung()
    # Zwei Touren verschiedener Runden bauen.
    editor._tour(sol, 1)["runde"] = 1
    editor._tour(sol, 3)["runde"] = 2
    for s in editor._tour(sol, 1)["stopps"]:
        if s["stop_typ"] == "kunde":
            s["runde"] = 1
    for s in editor._tour(sol, 3)["stopps"]:
        if s["stop_typ"] == "kunde":
            s["runde"] = 2

    def kundenstopps(s):
        return sorted(x["ref_key"] for t in s["touren"] for x in t["stopps"]
                      if x["stop_typ"] == "kunde")

    vorher = kundenstopps(sol)
    check_raises(lambda: editor.stopp_umhaengen(sol, 1, 1, 3, 1),
                 "eine Belieferung aus Runde 1 in eine Runde-2-Tour → ValueError")
    nachher = kundenstopps(sol)
    check(vorher == nachher,
          f"und KEIN Kunde geht dabei verloren ({len(vorher)} → {len(nachher)}; "
          f"verschwunden: {set(vorher) - set(nachher) or 'keiner'})")

    # Der gültige Fall muss weiterhin gehen: innerhalb DERSELBEN Runde umhängen.
    editor._tour(sol, 3)["runde"] = 1
    for s in editor._tour(sol, 3)["stopps"]:
        if s["stop_typ"] == "kunde":
            s["runde"] = 1
    editor.stopp_umhaengen(sol, 1, 1, 3, 1)
    check(kundenstopps(sol) == vorher,
          "Umhängen INNERHALB einer Runde funktioniert weiter (kein Kunde verloren)")


# --- Tests: Zeitneuberechnung ----------------------------------------------------

def test_zeiten_neu():
    sol = frische_loesung()
    t1 = editor._tour(sol, 1)
    t1["zeiten_ungeprueft"] = True
    ok, meldung = editor.zeiten_neu(sol, 1, fahrzeit_fn=fake_fahrzeit)
    check(ok is True and meldung is None, "zeiten_neu meldet Erfolg")
    check([s["ankunft_sek"] for s in t1["stopps"]] ==
          [28800, 29400, 30180, 30960, 31740], "Ankünfte sequentiell berechnet")
    check(t1["stopps"][0]["abfahrt_sek"] == 28800, "Depot ohne Haltezeit")
    check(t1["stopps"][1]["abfahrt_sek"] == 29580, "Kunde: Ankunft + 180 s Haltezeit")
    check(t1["fahrzeit_sek"] == 2400 and t1["distanz_m"] == 4000,
          "fahrzeit/distanz = Summe der Kanten")
    check(t1["dauer_sek"] == 2940 and t1["haltezeit_sek"] == 540
          and t1["wartezeit_sek"] == 0, "dauer/halte/warten wie kennzahlen.py")
    check("zeiten_ungeprueft" not in t1, "Erfolg löscht den ungeprüft-Marker")


def test_zeiten_neu_time_factor():
    sol = frische_loesung()
    sol["meta"]["time_factor"] = 1.5
    t1 = editor._tour(sol, 1)
    ok, _ = editor.zeiten_neu(sol, 1, fahrzeit_fn=fake_fahrzeit)
    check(ok and t1["fahrzeit_sek"] == 3600, "time_factor 1.5 skaliert die Fahrzeit")
    check(t1["stopps"][1]["ankunft_sek"] == 28800 + 900, "…und die Ankünfte")


def test_fix_ankunft_wartezeit():
    sol = frische_loesung()
    editor.setze_fix_ankunft(sol, 1, 2, 30480)   # 300 s NACH der berechneten 30180
    ok, _ = editor.zeiten_neu(sol, 1, fahrzeit_fn=fake_fahrzeit)
    t1 = editor._tour(sol, 1)
    check(ok, "zeiten_neu mit fixer Ankunft läuft durch")
    check(t1["stopps"][2]["ankunft_sek"] == 30180, "Ankunft bleibt die berechnete")
    check(t1["stopps"][2]["abfahrt_sek"] == 30480 + 180,
          "Abfahrt = fixe Zeit + Haltezeit (Fahrzeug wartet)")
    check(t1["wartezeit_sek"] == 300 and t1["dauer_sek"] == 3240,
          "300 s Wartezeit in den Kennzahlen")
    check(not any(b["typ"] == "fix_verletzt" for b in editor.pruefe(sol, SYNC_ZIELE)),
          "früher da = KEINE Verletzung, nur Wartezeit")


def test_fix_ankunft_verletzt():
    sol = frische_loesung()
    editor.setze_fix_ankunft(sol, 1, 2, 29000)   # VOR der berechneten 30180
    ok, _ = editor.zeiten_neu(sol, 1, fahrzeit_fn=fake_fahrzeit)
    befunde = [b for b in editor.pruefe(sol, SYNC_ZIELE) if b["typ"] == "fix_verletzt"]
    check(ok and len(befunde) == 1 and befunde[0]["tour_id"] == 1
          and befunde[0]["stopp_seq"] == 2,
          "später da = Verletzung e) am richtigen Stopp (nicht blockiert)")
    check(editor._tour(sol, 1)["wartezeit_sek"] == 0, "keine erfundene Wartezeit")
    editor.setze_fix_ankunft(sol, 1, 2, None)
    check("ankunft_fix_sek" not in editor._tour(sol, 1)["stopps"][2],
          "None löst die Fixierung")
    check_raises(lambda: editor.setze_fix_ankunft(sol, 1, 0, 30000),
                 "Fixierung am Depot → ValueError")


def test_osrm_down():
    sol = frische_loesung()
    vorher = copy.deepcopy(editor._tour(sol, 1))
    ok, meldung = editor.zeiten_neu(sol, 1, fahrzeit_fn=fake_kaputt)
    t1 = editor._tour(sol, 1)
    check(ok is False and "NICHT neu berechnet" in meldung,
          "OSRM down → (False, ehrliche Meldung)")
    check(t1.get("zeiten_ungeprueft") is True, "Tour als zeiten_ungeprueft markiert")
    check([s["ankunft_sek"] for s in t1["stopps"]] ==
          [s["ankunft_sek"] for s in vorher["stopps"]]
          and t1["fahrzeit_sek"] == vorher["fahrzeit_sek"]
          and t1["dauer_sek"] == vorher["dauer_sek"],
          "KEINE Zeit geändert (kein Luftlinien-Schätzwert)")
    check(any(b["typ"] == "zeiten_ungeprueft" for b in editor.pruefe(sol)),
          "pruefe() meldet die ungeprüften Zeiten")


def test_notiz():
    sol = frische_loesung()
    editor.setze_notiz(sol, 1, 1, "Tor 3, beim Nachbarn klingeln")
    check(editor._tour(sol, 1)["stopps"][1]["notiz"] == "Tor 3, beim Nachbarn klingeln",
          "Notiz gesetzt")
    editor.setze_notiz(sol, 1, 1, "")
    check("notiz" not in editor._tour(sol, 1)["stopps"][1], "leere Notiz entfernt das Feld")
    check(not editor._tour(sol, 1).get("zeiten_ungeprueft"),
          "Notiz ändert keine Zeiten → kein ungeprüft-Marker")


# --- Tests: Verletzungen b)–f) ---------------------------------------------------
# a) „Kapazität überschritten“ ist entfallen: Ohne Ladekapazität gibt es nichts zu
#    überschreiten. Dass der Befundtyp nicht zurückkehrt, prüft test_kein_kapazitaets_befund.

def test_kein_kapazitaets_befund():
    """Der Befundtyp 'kapazitaet' ist ersatzlos entfallen – und pruefe() nimmt kein
    Kapazitäten-Dict mehr entgegen. Beides zusammen: Ein Aufruf im ALTEN Stil
    (pruefe(sol, KAPA)) darf nicht still durchrutschen, sondern muss das Dict im
    sync_ziele-Slot als das behandeln, was es ist – kein Kapazitätsvergleich."""
    sol = frische_loesung()
    befunde = editor.pruefe(sol, SYNC_ZIELE)
    check(not any(b["typ"] == "kapazitaet" for b in befunde),
          "pruefe() meldet keinen Befundtyp 'kapazitaet' mehr")
    import inspect
    params = list(inspect.signature(editor.pruefe).parameters)
    check(params == ["sol", "sync_ziele"],
          f"Signatur ist pruefe(sol, sync_ziele=None) – ohne 'kapazitaeten' (ist {params})")


def test_b_tourdauer():
    sol = frische_loesung()
    check(not any(b["typ"] == "tourdauer" for b in editor.pruefe(sol)),
          "b) Dauer unter Maximum → kein Befund")
    sol["meta"]["max_tourdauer_sek"] = 3000
    befunde = [b for b in editor.pruefe(sol) if b["typ"] == "tourdauer"]
    check({b["tour_id"] for b in befunde} == {3},
          "b) nur Tour 3 (3240 s) überschreitet 3000 s")


def test_c_sync_praezedenz():
    sol = frische_loesung()
    check(not any(b["typ"] == "sync_praezedenz" for b in editor.pruefe(sol)),
          "c) Abgabe (30000) vor Annahme (30300) → kein Befund")
    editor._tour(sol, 3)["stopps"][1]["ankunft_sek"] = 29000   # Nehmer plötzlich früher
    befunde = [b for b in editor.pruefe(sol) if b["typ"] == "sync_praezedenz"]
    check(len(befunde) == 1 and befunde[0]["tour_id"] == 3,
          "c) Annahme VOR Abgabe → Befund an der Nehmer-Tour")
    sol2 = frische_loesung()
    editor.stopp_entfernen(sol2, 2, 2)                          # Abgabe s:1 raus
    befunde = [b for b in editor.pruefe(sol2) if b["typ"] == "sync_unvollstaendig"]
    check(len(befunde) == 1 and "s:1" in befunde[0]["text"],
          "c) fehlende Abgabe-Hälfte wird als unvollständig gemeldet")


def test_d_split_doppelt():
    sol = frische_loesung()
    check(not any(b["typ"] == "split_doppelt" for b in editor.pruefe(sol)),
          "d) Split-Kunde in ZWEI Touren → kein Befund")
    editor.stopp_umhaengen(sol, 1, 3, 3, 1)   # c:7 aus Tour 1 zusätzlich in Tour 3
    befunde = [b for b in editor.pruefe(sol) if b["typ"] == "split_doppelt"]
    check(len(befunde) == 1 and befunde[0]["tour_id"] == 3 and "c:7" in befunde[0]["text"],
          "d) c:7 zweimal in Tour 3 → Befund")


def test_f_sync_ziel():
    sol = frische_loesung()
    check(not any(b["typ"] == "sync_ziel" for b in editor.pruefe(sol, SYNC_ZIELE)),
          "f) Ziel nach Annahme in derselben Tour → kein Befund")
    check(not any(b["typ"] == "sync_ziel" for b in editor.pruefe(sol)),
          "f) ohne sync_ziele-Zuordnung keine (falschen) Befunde")
    sol2 = frische_loesung()
    editor.stopp_umhaengen(sol2, 3, 2, 1, 1)   # Zielkunde c:5 in fremde Tour
    befunde = [b for b in editor.pruefe(sol2, SYNC_ZIELE) if b["typ"] == "sync_ziel"]
    check(len(befunde) == 1 and "nicht mehr" in befunde[0]["text"],
          "f) Ziel aus der Annahme-Tour entfernt → Befund")
    sol3 = frische_loesung()
    editor.stopp_verschieben(sol3, 3, 2, 1)    # c:5 VOR die Annahme
    editor.zeiten_neu(sol3, 3, fahrzeit_fn=fake_fahrzeit)
    befunde = [b for b in editor.pruefe(sol3, SYNC_ZIELE) if b["typ"] == "sync_ziel"]
    check(len(befunde) == 1 and "VOR der" in befunde[0]["text"],
          "f) Ziel vor der Annahme angefahren → Befund")


# --- Tests: Speichern / Backup ---------------------------------------------------

def test_speichere_und_backup():
    sol = frische_loesung()
    with tempfile.TemporaryDirectory() as tmp:
        pfad = os.path.join(tmp, "tours.json")
        backup_dir = os.path.join(tmp, "backups")

        b1 = editor.speichere(sol, pfad, backup_dir)
        check(b1 is None and os.path.exists(pfad), "1. Speichern: Datei da, kein Backup nötig")
        check(isinstance(sol["meta"].get("manuell_bearbeitet"), str)
              and sol["meta"]["manuell_bearbeitet"][:2] == "20",
              "meta.manuell_bearbeitet = ISO-Zeitstempel")
        inhalt_v1 = open(pfad, encoding="utf-8").read()

        editor.setze_notiz(sol, 1, 1, "geändert")
        b2 = editor.speichere(sol, pfad, backup_dir)
        check(b2 is not None and os.path.exists(b2)
              and os.path.dirname(b2) == backup_dir,
              "2. Speichern: Backup im backup_dir angelegt")
        check(open(b2, encoding="utf-8").read() == inhalt_v1,
              "Backup = Stand VOR dem Speichern")
        neu = editor.lade(pfad)
        check(neu["touren"][0]["stopps"][1].get("notiz") == "geändert",
              "Round-Trip: Änderung gespeichert und wieder geladen")

        # Fehlerfall: nicht serialisierbar → Original UND Backups unangetastet
        kaputt = editor.lade(pfad)
        kaputt["touren"][0]["kaputt"] = {1, 2, 3}   # set ist kein JSON
        anzahl_backups = len(os.listdir(backup_dir))
        try:
            editor.speichere(kaputt, pfad, backup_dir)
            check(False, "nicht serialisierbare Lösung → Exception erwartet")
        except TypeError:
            check(True, "nicht serialisierbare Lösung → Exception")
        check(open(pfad, encoding="utf-8").read() != inhalt_v1
              and json.load(open(pfad, encoding="utf-8"))["touren"][0]["stopps"][1]
              .get("notiz") == "geändert",
              "Original nach Fehlversuch unversehrt")
        check(len(os.listdir(backup_dir)) == anzahl_backups,
              "kein Backup-Müll aus dem Fehlversuch")


# --- Tests: echte Daten + echtes OSRM (übersprungen, wenn nicht verfügbar) -------

def test_echte_daten():
    pfad = os.path.join(_REPO, "output", "tours.json")
    if not os.path.exists(pfad):
        print("  – übersprungen (output/tours.json fehlt)")
        return
    sol = editor.lade(pfad)
    ziele = editor.sync_ziele_aus_csv(os.path.join(_REPO, "daten"))
    befunde = editor.pruefe(sol, ziele)

    # EIN VON HAND UMGEPLANTER PLAN DARF BEFUNDE HABEN – das ist keine Regression, das ist der
    # Zweck der App. Wer beim Auflösen einen Spielraum zulässt („diese Kunden dürfen später
    # beliefert werden"), erzeugt genau solche Befunde, bis die Zusagen in den Stammdaten
    # stehen. Ein Test, der das rot macht, verlangt vom Planer, nichts zu tun.
    #
    # Geprüft wird deshalb, was IMMER gelten muss: Ein Plan aus dem SOLVER ist befundfrei.
    # Nach einem Eingriff zählt nur noch, dass die Prüfung überhaupt sauber durchläuft.
    von_hand = (sol.get("meta") or {}).get("manuell_bearbeitet")
    if von_hand:
        check(isinstance(befunde, list),
              f"echte tours.json (von Hand bearbeitet um {von_hand}): pruefe() läuft durch "
              f"– {len(befunde)} Befund(e), das darf so sein")
    else:
        check(befunde == [], f"echte tours.json: pruefe() ohne Befunde ({befunde[:2]}…)"
              if befunde else "echte tours.json: pruefe() läuft ohne Befunde durch")

    import requests
    try:
        requests.get(editor.osrm_url_host() + "/route/v1/driving/13.405,52.52;13.405,52.52",
                     params={"overview": "false"}, timeout=3).raise_for_status()
    except Exception:
        print("  – OSRM-Teil übersprungen (localhost-OSRM nicht erreichbar)")
        return
    t1 = editor._tour(sol, 1)
    alt_fahrzeit, alt_distanz = t1["fahrzeit_sek"], t1["distanz_m"]
    ok, meldung = editor.zeiten_neu(sol, 1)          # Default: echtes OSRM
    check(ok is True, f"zeiten_neu gegen echtes OSRM erfolgreich ({meldung})")
    check(abs(t1["fahrzeit_sek"] - alt_fahrzeit) <= 0.05 * alt_fahrzeit,
          f"Fahrzeit plausibel: neu {t1['fahrzeit_sek']} s vs. alt {alt_fahrzeit} s (±5 %)")
    check(abs(t1["distanz_m"] - alt_distanz) <= 0.05 * alt_distanz,
          f"Distanz plausibel: neu {t1['distanz_m']} m vs. alt {alt_distanz} m (±5 %)")
    ok_g, _ = editor.geometrie_neu(sol, 1)
    check(ok_g is True and t1.get("geometrie_fallback") is False
          and len(t1["geometrie"]) > 50,
          "geometrie_neu liefert echte Straßengeometrie (kein Fallback)")


def test_g_sync_selbstuebergabe():
    """Landen Abgabe UND Annahme desselben Punkts in derselben Tour, übergibt das
    Fahrzeug die Ware an sich selbst. Die Präzedenz ist trivial erfüllt – vorher
    schwieg pruefe() dazu."""
    sol = frische_loesung()
    # Abgabe (Tour 2, idx 2) vor die Annahme in Tour 3 hängen → beide in Tour 3.
    editor.stopp_umhaengen(sol, 2, 2, 3, 1)
    befunde = editor.pruefe(sol, SYNC_ZIELE)
    typen = {b["typ"] for b in befunde}
    check("sync_selbstuebergabe" in typen, "Übergabe an sich selbst wird gemeldet")
    treffer = [b for b in befunde if b["typ"] == "sync_selbstuebergabe"][0]
    check("s:1" in treffer["text"] and "Tour 3" in treffer["text"],
          "Meldung nennt Übergabepunkt und Tour")
    # Gegenprobe: in der unveränderten Lösung darf der Befund NICHT auftauchen.
    sauber = editor.pruefe(frische_loesung(), SYNC_ZIELE)
    check(not any(b["typ"] == "sync_selbstuebergabe" for b in sauber),
          "getrennte Touren → kein Selbstübergabe-Befund")


def test_stopp_einfuegen_ohne_bedarf():
    """UMGEDREHT (13.07.2026): Ein Stopp ohne 'bedarf' wird jetzt EINGEFÜGT.

    Der alte Guard lehnte ihn ab, um keine MENGE zu raten. Es gibt keine Menge mehr –
    und der Guard hätte damit genau die Funktion erschlagen, für die die Ablage
    „Nicht zugeordnet“ gebaut wurde: einen zurückgestellten Kunden wieder in eine Tour
    hängen. Die Einträge in meta.nicht_zugeordnet tragen kein 'bedarf' mehr; ein
    stehengebliebener Guard hätte den Routen-Editor bei jedem Einfügen mit ValueError
    abbrechen lassen."""
    sol = frische_loesung()
    fremd = {"seq": 1, "stop_typ": "kunde", "ref_key": "c:99", "name": "Fremd",
             "adresse": "X", "lat": 52.52, "lon": 13.405, "ankunft_sek": 0,
             "abfahrt_sek": 0}
    editor.stopp_einfuegen(sol, 1, fremd, 1)
    check(sol["touren"][0]["stopps"][1]["ref_key"] == "c:99",
          "ein Stopp OHNE 'bedarf' lässt sich einfügen (Ablage → Tour)")
    # Der Rundlauf der Ablage: entfernen und wieder einfügen, ohne Zusatzfeld.
    raus = editor.stopp_entfernen(sol, 1, 1)
    check("bedarf" not in raus, "stopp_entfernen liefert keinen erfundenen 'bedarf'")
    editor.stopp_einfuegen(sol, 2, raus, 1)
    check(editor._tour(sol, 2)["stopps"][1]["ref_key"] == "c:99",
          "…und derselbe Stopp geht ohne Nacharbeit in eine ANDERE Tour")


def test_zeiten_neu_ohne_distanzen():
    """Fehlende Distanzen dürfen nicht still als 0 km durchgehen – sie verfälschten
    distanz_m der Tour und jede darauf gebaute Auswertung."""
    sol = frische_loesung()
    alt = sol["touren"][0]["distanz_m"]
    n = len(sol["touren"][0]["stopps"])
    ok, meldung = editor.zeiten_neu(
        sol, 1, fahrzeit_fn=lambda p: ([[300] * n for _ in range(n)], None))
    check(ok is False, "fehlende Distanzen → (False, meldung)")
    check(bool(meldung), "es gibt eine Meldung")
    check(sol["touren"][0]["distanz_m"] == alt, "distanz_m unverändert (nicht auf 0 gesetzt)")
    check(sol["touren"][0].get("zeiten_ungeprueft") is True, "Tour als ungeprüft markiert")


def test_speichere_stempel_erst_nach_erfolg():
    """meta.manuell_bearbeitet darf erst gesetzt sein, wenn die Datei wirklich liegt."""
    import tempfile
    sol = frische_loesung()
    sol["touren"][0]["kaputt"] = {1, 2}          # set → nicht JSON-serialisierbar
    with tempfile.TemporaryDirectory() as tmp:
        ziel = os.path.join(tmp, "tours.json")
        try:
            editor.speichere(sol, ziel)
        except TypeError:
            pass
        check("manuell_bearbeitet" not in (sol.get("meta") or {}),
              "Serialisierung schlägt fehl → kein Zeitstempel im Objekt")
        check(not os.path.exists(ziel), "und keine Datei geschrieben")
        # Erfolgsfall: Stempel wird gesetzt.
        sol["touren"][0].pop("kaputt")
        editor.speichere(sol, ziel)
        check("manuell_bearbeitet" in sol["meta"], "Erfolg → Zeitstempel gesetzt")
        gelesen = editor.lade(ziel)
        check("manuell_bearbeitet" in gelesen["meta"], "und steht auch in der Datei")


# --- Umplanen: die Operation, die gefehlt hat --------------------------------
#
# Toms Umplanung („Fahrer 7 macht die Runde 4 von Fahrer 2 – und schon ist einer frei")
# war mit der App nicht ausdrückbar: KEINE Funktion änderte je tour.fahrer / tour.fahrer_idx.
# Diese Tests halten fest, was jetzt gehen MUSS – und was weiterhin abgelehnt gehört.

def runden_loesung():
    """Zwei Fahrer, zwei Runden. Fahrer 1 fährt R1+R2, Fahrer 2 nur R1.

    Wagen und Fahrer sind derselbe Slot (vrp._slots: Fahrer N fährt Wagen N) – genau wie in
    den echten Daten.
    """
    meta = {"tour_start_sek": 28800, "haltezeit_sek": 180, "time_factor": 1.0,
            "arbeitszeit_sek": 36000, "max_tourdauer_sek": 28800,
            "runden_starts_sek": [28800, 39600],       # 08:00, 11:00
            "runden_fristen_sek": [36000, 46800],      # 10:00, 13:00
            "wechselzeit_sek": 900, "fahrer_anzahl": 2,
            "schichtplan_befunde": [], "offmap_kunden": []}

    def tour(tid, runde, fidx, kunden, start):
        stopps = [_stopp(0, "depot", "depot", "Depot", start, start, 0)]
        for i, k in enumerate(kunden, start=1):
            stopps.append(_stopp(i, "kunde", f"c:{k}", f"Kunde {k}", start, start, i))
            stopps[-1]["runde"] = runde
        stopps.append(_stopp(len(kunden) + 1, "depot", "depot", "Depot", start, start, 0))
        return {"tour_id": tid, "runde": runde, "vehicle_id": fidx + 1,
                "vehicle_name": f"Wagen {fidx + 1}", "fahrer": f"Fahrer {fidx + 1}",
                "fahrer_idx": fidx, "farbe": ["#e6194B", "#3cb44b"][fidx],
                "fahrzeit_sek": 0, "distanz_m": 0, "dauer_sek": 0, "haltezeit_sek": 0,
                "wartezeit_sek": 0, "geometrie": [], "geometrie_fallback": False,
                "start_sek": start, "ende_sek": start,
                "anker": {"typ": "abfahrt", "zeit_sek": start, "quelle": "standard"},
                "stopps": stopps}

    sol = {"meta": meta,
           "depot": {"key": "depot", "name": "Depot", "lat": 52.52, "lon": 13.405},
           "touren": [tour(1, 1, 0, [1, 2], 28800),      # Fahrer 1, Runde 1
                      tour(2, 1, 1, [3, 4], 28800),      # Fahrer 2, Runde 1
                      tour(3, 2, 0, [1], 39600)]}        # Fahrer 1, Runde 2
    for t in sol["touren"]:                              # echte Zeiten rechnen lassen
        editor.zeiten_neu(sol, t["tour_id"], fahrzeit_fn=fake_fahrzeit)
    editor.schichtplan_neu(sol)
    return sol


def test_tour_an_anderen_fahrer():
    """Die Kernoperation: eine ganze Tour einem anderen Menschen geben."""
    sol = runden_loesung()
    check(not sol["meta"]["schichtplan_befunde"], "Ausgangslage ist fahrbar")
    check(sol["meta"]["fahrer_anzahl"] == 2, "…und braucht 2 Fahrer")

    # Tour 3 (Runde 2) geht von Fahrer 1 an Fahrer 2. Der hat um 11:00 längst frei.
    befunde, _ = editor.tour_fahrer_setzen(sol, 3, 1, fahrzeit_fn=fake_fahrzeit)
    t3 = next(t for t in sol["touren"] if t["tour_id"] == 3)

    check(t3["fahrer_idx"] == 1 and t3["fahrer"] == "Fahrer 2",
          f"Tour 3 gehört jetzt Fahrer 2 (fahrer_idx={t3['fahrer_idx']}, {t3['fahrer']})")
    # Wagen und Farbe müssen MIT – sonst zeigt die Karte den falschen Wagen.
    check(t3["vehicle_name"] == "Wagen 2",
          f"…und sie fährt mit SEINEM Wagen ({t3['vehicle_name']}, nicht Wagen 1)")
    check(t3["farbe"] == "#3cb44b", "…und in seiner Farbe (Gantt/Karte)")
    check(not befunde, f"der neue Schichtplan ist fahrbar (Befunde: {befunde})")


def test_umplanen_macht_einen_fahrer_frei():
    """Genau Toms Satz: „…und schon wäre ein weiterer Fahrer frei.“

    Vorher hätte die App das NICHT angezeigt: meta.fahrer_anzahl schrieb nur der Solver und
    blieb nach jeder Umplanung eingefroren.
    """
    sol = runden_loesung()
    # Beide Touren von Fahrer 1 an Fahrer 2 geben – Fahrer 1 fährt dann nichts mehr.
    editor.tour_fahrer_setzen(sol, 3, 1, fahrzeit_fn=fake_fahrzeit)     # Runde 2
    # Tour 1 (Runde 1) kollidiert mit Tour 2 (Runde 1, Fahrer 2) – das MUSS abgelehnt werden.
    check_raises(lambda: editor.tour_fahrer_setzen(sol, 1, 1, fahrzeit_fn=fake_fahrzeit),
                 "eine Tour zur selben Zeit wird abgelehnt (niemand ist an zwei Orten)")

    # Fahrer 1 fährt jetzt nur noch Tour 1, Fahrer 2 die Touren 2 und 3.
    check(sol["meta"]["fahrer_anzahl"] == 2,
          f"noch immer 2 Fahrer im Einsatz ({sol['meta']['fahrer_anzahl']})")

    # Erst wenn Fahrer 1 gar nichts mehr hat, sinkt die Zahl – und die App RECHNET das nach.
    sol2 = runden_loesung()
    for t in list(sol2["touren"]):
        if t["fahrer_idx"] == 0:
            t["fahrer_idx"], t["fahrer"] = 1, "Fahrer 2"
    editor.schichtplan_neu(sol2)
    check(sol2["meta"]["fahrer_anzahl"] == 1,
          f"ein Fahrer weniger wird ERKANNT ({sol2['meta']['fahrer_anzahl']}) – "
          f"vorher stand hier die Zahl aus dem letzten Solverlauf")


def test_schichtplan_wird_nach_eingriff_neu_geprueft():
    """Der stille Verrat: Eine Umplanung zerstört die Beladezeit – und das Dashboard
    meldete den Plan weiterhin als fahrbar, weil meta.schichtplan_befunde eingefroren war."""
    sol = runden_loesung()
    check(not kennzahlen.schichtplan_pruefen(sol), "Ausgangslage: keine Befunde")

    # Fahrer 2 bekommt Runde 2 – aber seine Runde-1-Tour endet erst um 10:52 (wir ziehen sie
    # künstlich in die Länge). Zwischen Heimkehr und 11:00 liegen dann keine 15 min Beladezeit.
    t2 = next(t for t in sol["touren"] if t["tour_id"] == 2)
    t2["ende_sek"] = 39600 - 300            # 10:55 zurück – 5 min vor Rundenstart
    t2["stopps"][-1]["ankunft_sek"] = t2["ende_sek"]
    t3 = next(t for t in sol["touren"] if t["tour_id"] == 3)
    t3["fahrer_idx"], t3["fahrer"] = 1, "Fahrer 2"

    befunde = editor.schichtplan_neu(sol)
    check(any("Beladezeit" in b for b in befunde),
          f"die zu knappe Beladezeit wird GEMELDET (Befunde: {befunde})")
    check(sol["meta"]["schichtplan_befunde"] == befunde,
          "…und steht in meta – das Dashboard liest jetzt die Wahrheit, nicht den Solverstand")


def test_kette_zieht_nach():
    """Wer spät heimkommt, fährt die nächste Runde später los – und wer eine Tour ABGIBT,
    kommt früher heim und kann früher wieder raus.

    Genau diese Kette rechnete niemand nach: Der Editor rechnete nur die BERÜHRTEN Touren
    neu, nie die Folgetouren desselben Menschen. Und um diese Kette geht es beim Umplanen.
    """
    def langsam(punkte):
        """Jede Kante eine Stunde – so dauert Runde 1 wirklich bis nach dem Rundenstart 2."""
        n = len(punkte)
        return ([[0 if i == j else 3600 for j in range(n)] for i in range(n)],
                [[0 if i == j else 5000 for j in range(n)] for i in range(n)])

    sol = runden_loesung()
    t1 = next(t for t in sol["touren"] if t["tour_id"] == 1)
    t3 = next(t for t in sol["touren"] if t["tour_id"] == 3)

    # Fahrer 1: Runde 1 mit zwei Kunden = 3 Kanten à 1 h + 2×3 min Halt → zurück um 11:06.
    ok, _ = editor.fahrer_kette_neu(sol, 0, fahrzeit_fn=langsam)
    check(t1["ende_sek"] == 28800 + 3 * 3600 + 2 * 180,
          f"Runde 1 dauert bis {t1['ende_sek']} (11:06) – über den Start von Runde 2 hinaus")

    # Also darf Runde 2 erst um 11:06 + 15 min Beladezeit los – NICHT um 11:00 (Rundenstart).
    check(t3["start_sek"] == t1["ende_sek"] + 900,
          f"Runde 2 startet um {t3['start_sek']} = Heimkehr + Beladezeit "
          f"(nicht um 39600 = Rundenstart)")
    check(t3["stopps"][0]["ankunft_sek"] == t3["start_sek"],
          "…und die Stoppzeiten der Tour ziehen mit")

    # Und andersherum: Gibt er die Runde-1-Tour ab (hier an einen bisher freien Fahrer 3),
    # ist er nicht mehr blockiert – Runde 2 beginnt wieder pünktlich zum Rundenstart.
    # DAS ist der Hebel, den Tom sucht: „…und schon wäre ein Fahrer frei.“
    editor.tour_fahrer_setzen(sol, 1, 2, fahrzeit_fn=langsam)
    check(t1["fahrer_idx"] == 2, "Runde 1 fährt jetzt der freie Fahrer 3")
    check(t3["start_sek"] == 39600,
          f"und Fahrer 1 startet Runde 2 wieder um {t3['start_sek']} (11:00, pünktlich) – "
          f"vorher um {t1['ende_sek'] + 900}")


def test_tour_aufloesen_verteilt_und_macht_einen_fahrer_frei():
    """Toms Kernwunsch (14.07.2026): „bevor ich 2 Fahrer nur so fahren lasse, nehme ich die
    Touren und verteile die auf alle anderen 2er-Touren … und ich kann auf die beiden Fahrer
    verzichten."

    `tour_fahrer_setzen` konnte das NICHT: Beide Touren liegen in derselben Runde, ein Fahrer
    kann nicht an zwei Orten gleichzeitig sein – die Prüfung blockiert zu Recht. Eine Tour
    auflösen heißt nicht, sie jemandem zu GEBEN, sondern sie zu VERTEILEN.
    """
    sol = runden_loesung()
    check(sol["meta"]["fahrer_anzahl"] == 2, "Ausgangslage: 2 Fahrer")
    vorher = _kundenstopps(sol)

    # Tour 2 (Fahrer 2, Runde 1, zwei Kunden) auflösen – Fahrer 2 fährt sonst nichts.
    erg = editor.tour_aufloesen(sol, 2, fahrzeit_fn=fake_fahrzeit, geometrie=False)

    check(len(erg["verteilt"]) == 2, f"beide Stopps verteilt ({len(erg['verteilt'])})")
    check(not erg["liegen"], f"nichts liegengeblieben ({erg['liegen']})")
    check(erg["tour_weg"] is True, "die leere Tour ist weg (kein Geist im Gantt)")
    check(erg["fahrer_frei"] == "Fahrer 2", f"und der Fahrer ist frei ({erg['fahrer_frei']})")
    check(sol["meta"]["fahrer_anzahl"] == 1, "…die Fahrerzahl sagt es auch: 2 → 1")

    # DIE WICHTIGSTE PRÜFUNG DER GANZEN DATEI: kein Kunde darf dabei verlorengehen.
    # Ein „Erfolg", der zwei Kunden still in die Ablage schiebt, wäre ein Plan mit einem
    # Fahrer weniger und zwei unbelieferten Kunden – und die App meldete „ein Fahrer gespart".
    check(_kundenstopps(sol) == vorher,
          f"alle Belieferungen noch da ({_kundenstopps(sol)} von {vorher})")
    check(not sol["meta"]["schichtplan_befunde"],
          f"und der Plan ist weiter fahrbar ({sol['meta']['schichtplan_befunde']})")


def test_aufloesen_sieht_die_kaskade_in_die_naechste_runde():
    """DER FEHLER, DEN DIESE FUNKTION BEIM BAUEN SELBST GEMACHT HAT (14.07.2026).

    Erste Fassung: Sie prüfte die Zusagen der ZIELTOUR – und die hielten alle. Trotzdem hatte
    der Plan hinterher zwei GEBROCHENE ZUSAGEN in Runde 2 (an Toms echten Daten gemessen).

    Denn wer einen Stopp dazubekommt, kommt SPÄTER HEIM; wer später heimkommt, startet seine
    nächste Runde später (max(Rundenstart, Heimkehr + Beladezeit)); und dort reißt dann ein
    ganz anderer Kunde seine Frist. Eine Prüfung, die nur die Zieltour ansieht, ist wertlos.

    Der Test baut genau diese Falle: Fahrer 1 kommt aus Runde 1 GENAU so heim, dass er Runde 2
    eben noch pünktlich beginnt (Heimkehr + Beladezeit = Rundenstart). Jeder zusätzliche Stopp
    verschiebt seine Heimkehr – und damit den Start von Runde 2, deren Kunde keinen Puffer hat.
    Die Zieltour selbst (Runde 1, Frist 10:00) bliebe dabei völlig unauffällig.

    Tour 1 ist das EINZIGE Ziel derselben Runde. Wer die Kaskade nicht sieht, verteilt fröhlich
    dorthin und bricht eine Zusage. Wer sie sieht, lässt die Stopps liegen – und sagt warum.
    """
    def knapp(punkte):
        """Jede Kante 53 min: Fahrer 1 ist um 10:45 zurück, +15 min Beladezeit = 11:00 =
        exakt der Start von Runde 2. Auf die Sekunde kein Puffer."""
        n = len(punkte)
        return ([[0 if i == j else 3180 for j in range(n)] for i in range(n)],
                [[0 if i == j else 5000 for j in range(n)] for i in range(n)])

    sol = runden_loesung()
    for t in sol["touren"]:
        editor.zeiten_neu(sol, t["tour_id"], fahrzeit_fn=knapp)
    editor.fahrer_kette_neu(sol, 0, fahrzeit_fn=knapp)

    t1 = next(t for t in sol["touren"] if t["tour_id"] == 1)
    t3 = next(t for t in sol["touren"] if t["tour_id"] == 3)
    check(t1["ende_sek"] + 900 == 39600,
          f"Fahrer 1 ist um {t1['ende_sek']} heim – Runde 2 beginnt gerade noch pünktlich")

    # Der Kunde in Runde 2 hat keinen Puffer: Startet die Tour später, reißt seine Zusage.
    for s in t3["stopps"]:
        if s.get("stop_typ") == "kunde":
            s["zf_bis_sek"] = s["ankunft_sek"]
    editor.schichtplan_neu(sol)
    check(not sol["meta"]["schichtplan_befunde"], "Ausgangslage ist fahrbar (noch)")

    erg = editor.tour_aufloesen(sol, 2, fahrzeit_fn=knapp, geometrie=False)

    ziele = {tid for _n, tid in erg["verteilt"]}
    check(1 not in ziele,
          f"kein Stopp ging an Fahrer 1 – seine Runde-2-Tour hätte gerissen (Ziele: {ziele})")
    check(not sol["meta"]["schichtplan_befunde"],
          f"und deshalb ist der Plan befundfrei ({sol['meta']['schichtplan_befunde']})")
    # Ehrlich bleiben: Wenn nirgends Platz ist, bleibt der Stopp liegen – und wird GEMELDET.
    check(len(erg["verteilt"]) + len(erg["liegen"]) == 2,
          "jeder Stopp ist verbucht: entweder verteilt oder als liegengeblieben gemeldet")
    check(_kundenstopps(sol) == 5, f"und kein Kunde ist verloren ({_kundenstopps(sol)} von 5)")
    if erg["liegen"]:
        check(erg["grund"] is not None,
              "…und die App sagt, WORAN es lag (nicht nur „passt nicht“)")


def _kundenstopps(sol):
    return sum(1 for t in sol.get("touren", [])
               for s in (t.get("stopps") or []) if s.get("stop_typ") == "kunde")


def test_kein_spielraum_laesst_eine_lieferung_ihre_zweite_ueberholen():
    """DIE REIHENFOLGE DES TAGES IST KEINE ZUSAGE – sie ist Physik (14.07.2026).

    Ein Kunde mit bedarf 2 bekommt seine erste Lieferung in Runde 1, die zweite in Runde 2.
    Der Spielraum („dieser Kunde darf später beliefert werden") verschob bis heute AUCH die
    erste – und dann kam sie NACH der zweiten.

    Gemessen an den echten Daten, drei Stunden Spielraum:
        MUSTER GMBH: Runde 1 um 10:02 – Runde 2 um 09:28.
    Kein Befund, kein Absturz, ein Plan, den kein Fahrer fahren kann.

    Über diese Grenze kommt kein Spielraum, egal wie groß ihn der Planer stellt.
    """
    def langsam(punkte):
        n = len(punkte)
        return ([[0 if i == j else 2400 for j in range(n)] for i in range(n)],
                [[0 if i == j else 4000 for j in range(n)] for i in range(n)])

    sol = runden_loesung()
    for t in sol["touren"]:
        editor.zeiten_neu(sol, t["tour_id"], fahrzeit_fn=langsam)
    editor.schichtplan_neu(sol)

    # Kunde 1 steht in Runde 1 (Tour 1) UND in Runde 2 (Tour 3) – er darf nicht überholt werden.
    doppelt = [(t["tour_id"], s["runde"], s["ankunft_sek"])
               for t in sol["touren"] for s in t["stopps"]
               if s.get("ref_key") == "c:1" and s.get("stop_typ") == "kunde"]
    check(len(doppelt) == 2, f"Kunde 1 wird zweimal beliefert ({len(doppelt)}×)")

    # Ein GROSSZÜGIGER Spielraum – er darf die Reihenfolge trotzdem nicht kippen.
    editor.tour_aufloesen(sol, 2, fahrzeit_fn=langsam, spielraum_sek=8 * 3600, geometrie=False)

    from collections import defaultdict
    je_kunde = defaultdict(list)
    for t in sol["touren"]:
        for s in (t.get("stopps") or []):
            if s.get("stop_typ") == "kunde":
                je_kunde[s["ref_key"]].append((int(s["runde"]), int(s["ankunft_sek"])))

    ueberholt = []
    for key, liste in je_kunde.items():
        liste.sort()
        for i in range(len(liste) - 1):
            if liste[i][1] >= liste[i + 1][1]:
                ueberholt.append((key, liste[i], liste[i + 1]))
    check(not ueberholt,
          f"keine Lieferung überholt ihre eigene Folgelieferung – auch mit 8 h Spielraum "
          f"({ueberholt})")
    check(_kundenstopps(sol) == 5, "und kein Kunde ist dabei verlorengegangen")


def test_aufloesen_zeichnet_die_karte_neu():
    """DIE LINIE MUSS ZU DEN PUNKTEN PASSEN (14.07.2026).

    Betriebsleiter: „wenn ich Routen aufteile, kann es passieren, dass auf den neuen Routen einige
    Kunden in der Routenplanung nicht mehr drin sind. auf der Karte werden zwar die Punkte
    angezeigt, aber die Route wird nicht angezeigt."

    Er hatte recht: `tour_aufloesen` rechnete die ZEITEN der berührten Touren neu, aber nicht
    ihre GEOMETRIE. Eine Tour, die gerade drei neue Stopps bekommen hatte, behielt ihre alte
    Straßenführung – gemessen an den echten Daten: 14 → 17 Kunden, und exakt dieselben 3354
    Geometriepunkte. Die Route führte an den neuen Kunden vorbei.

    `geometrie_neu()` gab es längst; der Routen-Editor rief sie nach jedem Eingriff. Diese
    Funktion tat es nicht.
    """
    gerufen = []
    echt = editor.geometrie_neu

    def mitschnitt(sol, tour_id, *a, **kw):
        gerufen.append(tour_id)
        # Ohne OSRM im Test: Luftlinie durch die Stopps, wie es der echte Fehlerpfad tut.
        t = next(x for x in sol["touren"] if x["tour_id"] == tour_id)
        t["geometrie"] = [[s["lat"], s["lon"]] for s in t["stopps"]]
        t["geometrie_fallback"] = True
        return True, None

    sol = runden_loesung()
    editor.geometrie_neu = mitschnitt
    try:
        erg = editor.tour_aufloesen(sol, 2, fahrzeit_fn=fake_fahrzeit)
    finally:
        editor.geometrie_neu = echt

    ziele = {tid for _n, tid in erg["verteilt"]}
    check(bool(ziele), f"es wurde verteilt ({len(erg['verteilt'])} Stopps)")
    check(ziele <= set(gerufen),
          f"für JEDE Tour, die Stopps bekommen hat, wurde die Karte neu gezeichnet "
          f"(Ziele {sorted(ziele)}, neu gezeichnet {sorted(set(gerufen))})")

    # Und die Linie muss danach wirklich an jedem Stopp vorbeikommen.
    for tid in ziele:
        t = next(x for x in sol["touren"] if x["tour_id"] == tid)
        punkte = {(s["lat"], s["lon"]) for s in t["stopps"]}
        auf_linie = {tuple(p) for p in (t.get("geometrie") or [])}
        check(punkte <= auf_linie,
              f"Tour {tid}: jeder Stopp liegt auf der gezeichneten Route "
              f"({len(punkte)} Stopps, {len(auf_linie)} Linienpunkte)")


def test_tour_einkuerzen_gibt_nur_ab_was_verlangt_ist():
    """EINKÜRZEN statt AUFLÖSEN (14.07.2026).

    Betriebsleiter: „ich hatte gerade zwei Touren, die wollte ich einfach einkürzen, und drei andere
    verlängern. die Tour muss auch nicht komplett aufgelöst werden."

    Die Funktion konnte nur alles oder nichts. Jetzt gibt `anzahl=N` genau N Stopps ab – und
    zwar die, die anderswo am wenigsten Umweg kosten, nicht die, die zufällig vorne stehen.
    Die Tour BLEIBT, der Fahrer bleibt, sie wird nur kürzer.
    """
    sol = runden_loesung()
    t1 = next(t for t in sol["touren"] if t["tour_id"] == 1)
    t2 = next(t for t in sol["touren"] if t["tour_id"] == 2)
    vorher_1 = len([s for s in t1["stopps"] if s.get("stop_typ") == "kunde"])
    vorher_alle = _kundenstopps(sol)
    check(vorher_1 == 2, f"Tour 1 hat zwei Kunden ({vorher_1})")

    # NUR EINEN abgeben – die Tour muss bleiben.
    erg = editor.tour_aufloesen(sol, 1, fahrzeit_fn=fake_fahrzeit, anzahl=1, geometrie=False)

    check(len(erg["verteilt"]) == 1, f"genau ein Stopp abgegeben ({len(erg['verteilt'])})")
    check(erg["tour_weg"] is False, "die Tour ist NICHT weg – sie wurde nur eingekürzt")
    check(erg["fahrer_frei"] is None, "…und kein Fahrer wurde frei (er fährt sie ja weiter)")
    check(any(t["tour_id"] == 1 for t in sol["touren"]), "Tour 1 steht noch im Plan")

    jetzt_1 = len([s for s in t1["stopps"] if s.get("stop_typ") == "kunde"])
    check(jetzt_1 == vorher_1 - 1, f"sie hat einen Stopp weniger ({vorher_1} → {jetzt_1})")
    check(_kundenstopps(sol) == vorher_alle,
          f"und kein Kunde ist verlorengegangen ({_kundenstopps(sol)} von {vorher_alle})")

    # Der Rest bleibt in der Tour – er gilt NICHT als „liegengeblieben“: Wer bewusst nur einen
    # Stopp abgibt, hat den anderen nicht „nicht untergebracht“.
    check(not erg["liegen"],
          f"was er behalten wollte, ist kein Befund ({erg['liegen']})")

    # Mehr abgeben, als die Tour hat, gibt einfach alles ab (kein Absturz).
    erg2 = editor.tour_aufloesen(sol, 2, fahrzeit_fn=fake_fahrzeit, anzahl=99, geometrie=False)
    check(erg2["tour_weg"] is True, "anzahl > Stopps löst die Tour auf, statt zu scheitern")
    check(_kundenstopps(sol) == vorher_alle, "auch dabei kein Kundenverlust")


def test_aufloesen_mit_spielraum_liefert_die_gespraechsliste():
    """DER SPIELRAUM – und die Liste der Kunden, mit denen gesprochen werden muss.

    Betriebsleiter, 14.07.2026: „wie ist das jetzt, wenn ich für Fahrer 9 das Zeitfenster öffne und
    sage: fahre mehr Kunden an, auch wenn es später wird […] bei der ich aber mit den Kunden
    sprechen muss."

    Ohne Spielraum bricht die Verteilung KEINE Zusage – und meldet an den echten Daten „0 von 14
    verteilt", weil die Runde am Anschlag ist. Ehrlich, aber keine Planungshilfe. Mit Spielraum
    geht es – und der Preis sind Kunden, die später beliefert werden. Die Liste dieser Kunden IST
    das Produkt: Ohne sie wäre der gesparte Fahrer eine Zahl, die niemand einlösen kann.

    Geprüft wird das Gefährliche daran: dass die Liste VOLLSTÄNDIG ist und dass sie die Zeiten
    nennt, die der Kunde WIRKLICH erlebt (aus dem fertigen Plan) – nicht die, die die Planung
    sich vorgenommen hatte.
    """
    def knapp(punkte):
        n = len(punkte)
        return ([[0 if i == j else 1800 for j in range(n)] for i in range(n)],
                [[0 if i == j else 3000 for j in range(n)] for i in range(n)])

    # Eine Lösung, in der Tour 2 NICHT ohne Zusagenbruch verteilt werden kann.
    sol = runden_loesung()
    for t in sol["touren"]:
        editor.zeiten_neu(sol, t["tour_id"], fahrzeit_fn=knapp)
    # Die Zusagen auf Kante nähen: Jeder Kunde in Tour 1 hat exakt seine jetzige Ankunft zugesagt.
    t1 = next(t for t in sol["touren"] if t["tour_id"] == 1)
    for s in t1["stopps"]:
        if s.get("stop_typ") == "kunde":
            s["zf_bis_sek"] = s["ankunft_sek"]
    editor.schichtplan_neu(sol)
    vorher = _kundenstopps(sol)

    # (a) OHNE Spielraum: Es geht nicht – und die App verspricht auch nichts.
    ohne = copy.deepcopy(sol)
    erg0 = editor.tour_aufloesen(ohne, 2, fahrzeit_fn=knapp, spielraum_sek=0, geometrie=False)
    check(not erg0["spaeter"], "ohne Spielraum bricht keine einzige Zusage")
    check(erg0["liegen"], f"…dafür bleibt etwas liegen ({len(erg0['liegen'])}), und das steht da")

    # (b) MIT Spielraum: Es geht – und die App sagt, WEN es trifft.
    mit = copy.deepcopy(sol)
    erg = editor.tour_aufloesen(mit, 2, fahrzeit_fn=knapp, spielraum_sek=2 * 3600, geometrie=False)
    check(erg["verteilt"], f"mit Spielraum wird verteilt ({len(erg['verteilt'])})")
    check(_kundenstopps(mit) == vorher, "kein Kunde verloren")
    check(bool(erg["spaeter"]), f"und die Gesprächsliste ist da ({len(erg['spaeter'])} Kunden)")

    # DIE ENTSCHEIDENDE PRÜFUNG: Die Liste muss VOLLSTÄNDIG sein. Jeder Kunde, der im FERTIGEN
    # Plan nach seiner Zusage beliefert wird, muss darin stehen – sonst ruft der Planer ihn nicht
    # an, und der Kunde steht am nächsten Morgen umsonst am Tor.
    echt = []
    for t in mit["touren"]:
        for s in (t.get("stopps") or []):
            if s.get("stop_typ") != "kunde":
                continue
            bis = kennzahlen.zusage_bis(s, mit["meta"])
            if bis is not None and s["ankunft_sek"] > bis + 60:
                echt.append(s.get("name"))
    gemeldet = [e["name"] for e in erg["spaeter"]]
    check(sorted(echt) == sorted(gemeldet),
          f"die Liste ist vollständig – jeder, der zu spät kommt, steht drin "
          f"(echt {len(echt)}, gemeldet {len(gemeldet)})")

    # Und niemand ist über dem Spielraum: Das ist die Grenze, die der Planer gesetzt hat.
    check(all(e["verzug"] <= 2 * 3600 for e in erg["spaeter"]),
          "niemand kommt später als der erlaubte Spielraum")


def test_aufloesen_baut_die_folge_die_es_geprueft_hat():
    """DER BLOCKER, DEN DIE ERSTEN ZWEI TESTS NICHT SEHEN KONNTEN (14.07.2026).

    tour_aufloesen plant erst (welcher Stopp geht wohin, an welche Position?) und führt dann
    aus. Die Zielposition wurde dabei aus der FERTIGEN Planung gelesen – eingefügt aber in eine
    Tour, die erst die BISHER AUSGEFÜHRTEN Einfügungen enthielt. Wer als Zweiter geplant war,
    aber VOR dem Ersten liegen sollte, verschob den Ersten: Der landete an einer Position, die
    NIE durchgerechnet worden war.

    Die Funktion prüfte damit Plan A und baute Plan B – und meldete „ein Fahrer gespart“.
    An den echten Daten: 14 von 14 verteilt, nichts liegengeblieben, und DREI GEBROCHENE
    ZUSAGEN (bis zu 32 Minuten). Kein Absturz, kein Kundenverlust, alle Tests grün.

    WARUM DIE ANDEREN TESTS BLIND WAREN: `fake_fahrzeit` ist UNIFORM (jede Kante gleich teuer).
    Dann kostet jede Einfügeposition dasselbe, und eine Fehlplatzierung ist in Kosten, Zeiten
    und Befunden unsichtbar. Sie prüfen die eine Achse, auf der der Fehler nicht liegt.

    Dieser Test prüft die Achse, auf der er liegt: IST DIE GEBAUTE FOLGE DIE GEPRÜFTE?
    Er braucht dafür eine Matrix, in der die Reihenfolge WEHTUT.
    """
    # Fahrzeiten nach Knotenabstand: Wer die Reihenfolge vertauscht, fährt messbar weiter.
    # (Die Fixture-Stopps liegen auf einer Linie – der Abstand ihrer Koordinaten ist der Preis.)
    def gestaffelt(punkte):
        # Klein genug, dass die Ausgangslage FAHRBAR bleibt (Runde 1 hat 2 h), groß genug,
        # dass eine vertauschte Reihenfolge messbar mehr kostet.
        n = len(punkte)
        dur = [[0] * n for _ in range(n)]
        dist = [[0] * n for _ in range(n)]
        for i in range(n):
            for j in range(n):
                if i == j:
                    continue
                d = abs(punkte[i][0] - punkte[j][0]) + abs(punkte[i][1] - punkte[j][1])
                dur[i][j] = int(round(d * 3000))
                dist[i][j] = int(round(d * 6000))
        return dur, dist

    sol = runden_loesung()
    # Den Stopps echte, verschiedene Orte geben – sonst ist jede Reihenfolge gleich teuer.
    for t in sol["touren"]:
        for i, s in enumerate(t["stopps"]):
            if s.get("stop_typ") == "kunde":
                s["lat"] = 52.52 + 0.01 * (t["tour_id"] * 3 + i)
                s["lon"] = 13.405 + 0.004 * (t["tour_id"] + i)
    for t in sol["touren"]:
        editor.zeiten_neu(sol, t["tour_id"], fahrzeit_fn=gestaffelt)
    editor.schichtplan_neu(sol)
    vorher = _kundenstopps(sol)

    # MITSCHNEIDEN, welche Folgen die Funktion überhaupt DURCHGERECHNET hat.
    geprueft = []
    echt = editor._kosten_und_zeiten

    def mitschnitt(stopps, *a, **kw):
        geprueft.append([s.get("name") for s in stopps])
        return echt(stopps, *a, **kw)

    editor._kosten_und_zeiten = mitschnitt
    try:
        erg = editor.tour_aufloesen(sol, 2, fahrzeit_fn=gestaffelt, geometrie=False)
    finally:
        editor._kosten_und_zeiten = echt

    check(bool(erg["verteilt"]), f"es wurde überhaupt etwas verteilt ({len(erg['verteilt'])})")
    check(_kundenstopps(sol) == vorher, "kein Kunde verloren")

    # DIE PRÜFUNG: Jede Tour, die jetzt dasteht, muss in genau dieser Reihenfolge geprüft
    # worden sein. Sonst ist die Zusagen-Prüfung der Funktion wertlos.
    for ziel_id in {tid for _n, tid in erg["verteilt"]}:
        ziel = next(t for t in sol["touren"] if t["tour_id"] == ziel_id)
        gebaut = [s.get("name") for s in ziel["stopps"]]
        check(gebaut in geprueft,
              f"Tour {ziel_id}: die GEBAUTE Folge wurde auch geprüft "
              f"({' → '.join(str(x) for x in gebaut)})")

    check(not sol["meta"]["schichtplan_befunde"],
          f"und der Plan ist befundfrei ({sol['meta']['schichtplan_befunde']})")


def test_solverlauf_ueberschreibt_handarbeit_nicht_lautlos():
    """Ein Solverlauf darf eine von Hand geplante tours.json überschreiben – aber nicht
    spurlos.

    PASSIERT (13.07.2026): Tom hatte um 23:03 und 23:15 im Routen-Editor umgeplant. Ein
    Solverlauf, der um 23:08 gestartet war, endete um 23:15:47 – 42 Sekunden nach seiner
    letzten Speicherung – und schrieb tours.json neu. Seine Arbeit war weg, ohne ein Wort.

    `meta.manuell_bearbeitet` setzt NUR editor.speichere(); der Solver schreibt es nie. Es ist
    damit der verlässliche Nachweis, dass hier ein Mensch geplant hat.
    """
    # ZWEI Schreiber, nicht einer: der Solver (vrp_solver.py) und die Geometrie-Anreicherung
    # (run_pipeline._enrich_geometry). Wer nur den ersten absichert, lässt ein zweites Fenster
    # offen – dazwischen liegen die Minuten, die OSRM für die Geometrie braucht.
    solver = open(os.path.join(_REPO, "solver-agent", "vrp_solver.py"),
                  encoding="utf-8").read()
    check("handarbeit.sichern(args.output" in solver,
          "der Solver sichert, bevor er tours.json überschreibt")
    # Auch hier wird seit dem 14.07.2026 über common/atomar.py geschrieben (Temp-Datei +
    # os.replace). Die REGEL ist dieselbe geblieben – erst sichern, dann überschreiben –,
    # nur der Aufruf heißt anders. Geprüft wird die Reihenfolge, nicht der Name des Schreibers.
    check(solver.index("handarbeit.sichern(args.output")
          < solver.index("atomar.schreibe_json(args.output"),
          "…und zwar VOR dem Schreiben (danach wäre die Handarbeit schon weg)")

    pipeline = open(os.path.join(_REPO, "orchestrator", "run_pipeline.py"),
                    encoding="utf-8").read()
    check("handarbeit.sichern(TOURS_JSON" in pipeline,
          "die Geometrie-Anreicherung – die ZWEITE Schreibstelle – ebenfalls")
    # Geschrieben wird hier seit dem 14.07.2026 über common/atomar.py (Temp-Datei +
    # os.replace), damit eine Datei aus einem früheren root-Lauf kein EACCES mehr auslöst.
    # Die REGEL ist dieselbe geblieben – erst sichern, dann überschreiben –, nur der Aufruf
    # heißt anders. Der Test prüft die Reihenfolge, nicht den Namen des Schreibers.
    check(pipeline.index("handarbeit.sichern(TOURS_JSON")
          < pipeline.index("atomar.schreibe_json(TOURS_JSON"),
          "…auch dort VOR dem Schreiben")

    from common import handarbeit
    check(hasattr(handarbeit, "sichern"),
          "die Sicherung liegt in EINEM Modul (common/handarbeit.py), nicht zweimal im Code")

    # Und sie greift nur bei ECHTER Handarbeit – ein Solverlauf setzt den Stempel nie.
    with tempfile.TemporaryDirectory() as tmp:
        ziel = os.path.join(tmp, "tours.json")
        with open(ziel, "w", encoding="utf-8") as fh:
            json.dump({"meta": {}, "touren": []}, fh)
        check(handarbeit.sichern(ziel) is None,
              "ohne Stempel wird nichts gesichert (kein Backup-Müll bei jedem Lauf)")
        sol = runden_loesung()
        editor.speichere(sol, ziel)
        gesichert = handarbeit.sichern(ziel)
        check(gesichert and os.path.exists(gesichert),
              f"eine von Hand bearbeitete Datei WIRD gesichert ({gesichert})")

    # Und der Stempel entsteht auch wirklich – sonst greift der Riegel nie.
    with tempfile.TemporaryDirectory() as tmp:
        ziel = os.path.join(tmp, "tours.json")
        sol = runden_loesung()
        editor.speichere(sol, ziel)
        gelesen = editor.lade(ziel)
        check(gelesen["meta"].get("manuell_bearbeitet"),
              "editor.speichere() stempelt die Datei als von Hand bearbeitet")


def test_fremde_aenderung_wird_erkannt():
    """Hat jemand anders die Datei geschrieben, seit der Editor sie geladen hat?

    DAS SZENARIO (aus dem Stabilitäts-Audit, 14.07.2026):
      1. tours.json enthält Stand A. Der Editor öffnet und lädt A in den Speicher.
      2. Irgendetwas überschreibt tours.json mit Stand B – z. B. ein Berechnungslauf, der
         nach sieben Minuten fertig wird.
      3. Der Planer klickt in seinem (veralteten) Editor auf Speichern.
      4. Ergebnis: tours.json enthält wieder A. B ist nur noch im Backup – und niemand hat
         ihm gesagt, dass er gerade etwas überschrieben hat.

    Das Backup fing den Verlust auf. Aber im Backup-Ordner sucht keiner, der nicht weiß, dass
    er suchen muss.
    """
    import time
    with tempfile.TemporaryDirectory() as tmp:
        pfad = os.path.join(tmp, "tours.json")
        with open(pfad, "w", encoding="utf-8") as fh:
            json.dump({"meta": {}, "touren": []}, fh)

        sol = editor.lade(pfad)
        check(sol.get("_geladen_von"),
              "beim Laden wird festgehalten, wie die Datei aussah")
        check(not editor.fremd_geaendert(sol, pfad),
              "unmittelbar danach: keine Fremdänderung")

        # Jemand anders schreibt die Datei (ein Solverlauf).
        time.sleep(0.01)
        with open(pfad, "w", encoding="utf-8") as fh:
            json.dump({"meta": {}, "touren": [{"tour_id": 99}]}, fh)
        check(editor.fremd_geaendert(sol, pfad),
              "eine fremde Schreibung WIRD erkannt")

        # Nach dem eigenen Speichern darf NICHT mehr gewarnt werden – sonst käme die Warnung
        # bei jedem zweiten Klick, und dann wird auch die echte weggeklickt.
        editor.speichere(sol, pfad)
        check(not editor.fremd_geaendert(sol, pfad),
              "nach dem eigenen Speichern ist der Fingerabdruck wieder aktuell")

        # Und das Hilfsfeld darf NICHT in der Datei landen – tours.json hat einen Datenvertrag.
        auf_platte = json.load(open(pfad, encoding="utf-8"))
        check("_geladen_von" not in auf_platte,
              "der Fingerabdruck steht NICHT in tours.json (er ist Buchhaltung des Editors)")

        # Eine Lösung ohne Fingerabdruck (von Hand gebaut, alte Datei) behauptet NICHTS.
        check(not editor.fremd_geaendert({"meta": {}}, pfad),
              "ohne Fingerabdruck wird nichts behauptet (keine erfundene Warnung)")


def main():
    for fn in [test_keine_ladungskette_mehr, test_baseline_ohne_befunde,
               test_verschieben, test_verschieben_depot_schutz,
               test_entfernen, test_umhaengen, test_umhaengen_ist_atomar,
               test_zeiten_neu, test_zeiten_neu_time_factor,
               test_fix_ankunft_wartezeit, test_fix_ankunft_verletzt,
               test_osrm_down, test_notiz,
               test_kein_kapazitaets_befund, test_b_tourdauer, test_c_sync_praezedenz,
               test_d_split_doppelt, test_f_sync_ziel,
               test_g_sync_selbstuebergabe, test_stopp_einfuegen_ohne_bedarf,
               test_zeiten_neu_ohne_distanzen, test_speichere_stempel_erst_nach_erfolg,
               test_speichere_und_backup, test_echte_daten,
               test_tour_an_anderen_fahrer, test_umplanen_macht_einen_fahrer_frei,
               test_schichtplan_wird_nach_eingriff_neu_geprueft, test_kette_zieht_nach,
               test_tour_aufloesen_verteilt_und_macht_einen_fahrer_frei,
               test_kein_spielraum_laesst_eine_lieferung_ihre_zweite_ueberholen,
               test_aufloesen_zeichnet_die_karte_neu,
               test_tour_einkuerzen_gibt_nur_ab_was_verlangt_ist,
               test_aufloesen_mit_spielraum_liefert_die_gespraechsliste,
               test_aufloesen_sieht_die_kaskade_in_die_naechste_runde,
               test_aufloesen_baut_die_folge_die_es_geprueft_hat,
               test_solverlauf_ueberschreibt_handarbeit_nicht_lautlos,
               test_fremde_aenderung_wird_erkannt]:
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
