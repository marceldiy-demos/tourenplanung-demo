#!/usr/bin/env python3
"""Tests für den Routen-Editor-Dialog (gui/routen_editor.py) – offscreen (Qt ohne Display).

Ruft die "Kern"-Methoden des Dialogs (hoch/runter/entfernen/umhaengen/
einfuegen_aus_ablage/fix_setzen/fix_leeren/notiz_setzen/undo/speichern) DIREKT auf –
keine Maussimulation. Die Fahrzeit kommt aus einer Fake-Funktion (deterministisch,
kein OSRM/Netz nötig), per `dlg.fahrzeit_fn` injiziert (Editor-API erlaubt das).

Am Ende ein Offscreen-Gesamtprobe-Test: baut Hauptfenster + RoutenEditorDialog mit
einer (in ein Tempdir kopierten) echten output/tours.json und speichert einen
Screenshot nach docs/screenshots/gui_routen_editor.png – wird übersprungen, wenn
output/tours.json fehlt.

    python3 tests/test_routen_editor_gui.py

Exitcode 0 = alle Tests grün, sonst 1.
"""
import copy
import json
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _REPO)
sys.path.insert(0, os.path.join(_REPO, "gui"))

from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402

import routen_editor  # noqa: E402

_fehler = []
_APP = QApplication.instance() or QApplication(sys.argv)


def check(bedingung, name):
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


# --- Synthetische tours.json (analog tests/test_editor.py, schlanker) -----------

def _stopp(seq, typ, key, name, ankunft, abfahrt, i=0):
    # Ohne Ladekapazität trägt ein Stopp keine Ladung mehr – nur Ort und Uhrzeit.
    return {"seq": seq, "stop_typ": typ, "ref_key": key, "name": name,
            "adresse": f"Adresse {name}", "lat": 52.45 + i * 0.01, "lon": 13.30 + i * 0.01,
            "ankunft_sek": ankunft, "abfahrt_sek": abfahrt}


def _synthetische_sol():
    meta = {"tour_start_sek": 28800, "haltezeit_sek": 180, "time_factor": 1.0,
            "arbeitszeit_sek": 28800, "max_tourdauer_sek": 28800, "offmap_kunden": []}
    t1 = {"tour_id": 1, "vehicle_id": 1, "vehicle_name": "Test-1", "farbe": "#e6194B",
          "fahrzeit_sek": 1800, "distanz_m": 3000, "dauer_sek": 2340,
          "haltezeit_sek": 540, "wartezeit_sek": 0, "geometrie": [],
          "geometrie_fallback": False,
          "stopps": [
              _stopp(0, "depot", "depot", "Depot", 28800, 28800, 0),
              _stopp(1, "kunde", "c:1", "Kunde 1", 29400, 29580, 1),
              _stopp(2, "kunde", "c:2", "Kunde 2", 30180, 30360, 2),
              _stopp(3, "kunde", "c:3", "Kunde 3", 30960, 31140, 3),
              _stopp(4, "depot", "depot", "Depot", 31140, 31140, 0),
          ]}
    t2 = {"tour_id": 2, "vehicle_id": 2, "vehicle_name": "Test-2", "farbe": "#3cb44b",
          "fahrzeit_sek": 600, "distanz_m": 1000, "dauer_sek": 780,
          "haltezeit_sek": 180, "wartezeit_sek": 0, "geometrie": [],
          "geometrie_fallback": False,
          "stopps": [
              _stopp(0, "depot", "depot", "Depot", 28800, 28800, 0),
              _stopp(1, "kunde", "c:4", "Kunde 4", 29400, 29580, 4),
              _stopp(2, "depot", "depot", "Depot", 29580, 29580, 0),
          ]}
    return {"meta": meta, "touren": [t1, t2]}


def fake_fahrzeit(punkte):
    """600 s / 1000 m je Kante, 0 auf der Diagonale (deterministisch, kein Netz)."""
    n = len(punkte)
    dur = [[0 if i == j else 600 for j in range(n)] for i in range(n)]
    dist = [[0 if i == j else 1000 for j in range(n)] for i in range(n)]
    return dur, dist


def fake_kaputt(punkte):
    raise RuntimeError("OSRM nicht erreichbar (Fake)")


def _kunden_keys(sol):
    """Alle Kunden-ref_keys, die in irgendeiner Tour angefahren werden."""
    return {s["ref_key"] for t in sol.get("touren", [])
            for s in t.get("stopps", []) if s.get("stop_typ") == "kunde"}


def _neuer_dialog(tmp_dir, pfad=None):
    """Legt eine frische synthetische tours.json an und öffnet den Editor darauf.
    Die Sync-Ziele werden geleert, damit die Ausgangslösung verletzungsfrei ist.

    pfad: eine bereits vorhandene Datei erneut öffnen (statt neu anzulegen)."""
    if pfad is None:
        pfad = os.path.join(tmp_dir, "tours.json")
        with open(pfad, "w", encoding="utf-8") as fh:
            json.dump(_synthetische_sol(), fh)
    dlg = routen_editor.RoutenEditorDialog(_REPO, pfad)
    dlg.fahrzeit_fn = fake_fahrzeit
    dlg._sync_ziele = {}
    dlg._aktualisiere_alles()
    return dlg


def _runden_sol():
    """Runden-Modell: Fahrer 1 fährt R1+R2, Fahrer 2 nur R1. Wagen N = Fahrer N."""
    meta = {"tour_start_sek": 28800, "haltezeit_sek": 180, "time_factor": 1.0,
            "arbeitszeit_sek": 36000, "max_tourdauer_sek": 28800,
            "runden_starts_sek": [28800, 39600], "runden_fristen_sek": [36000, 46800],
            "wechselzeit_sek": 900, "fahrer_anzahl": 2, "schichtplan_befunde": [],
            "offmap_kunden": []}

    def tour(tid, runde, fidx, kunden, start):
        stopps = [_stopp(0, "depot", "depot", "Depot", start, start, 0)]
        for i, k in enumerate(kunden, start=1):
            s = _stopp(i, "kunde", f"c:{k}", f"Kunde {k}", start, start, i)
            s["runde"] = runde
            stopps.append(s)
        stopps.append(_stopp(len(kunden) + 1, "depot", "depot", "Depot", start, start, 0))
        return {"tour_id": tid, "runde": runde, "vehicle_id": fidx + 1,
                "vehicle_name": f"Wagen {fidx + 1}", "fahrer": f"Fahrer {fidx + 1}",
                "fahrer_idx": fidx, "farbe": ["#e6194B", "#3cb44b"][fidx],
                "fahrzeit_sek": 0, "distanz_m": 0, "dauer_sek": 0, "haltezeit_sek": 0,
                "wartezeit_sek": 0, "geometrie": [], "geometrie_fallback": False,
                "start_sek": start, "ende_sek": start,
                "anker": {"typ": "abfahrt", "zeit_sek": start, "quelle": "standard"},
                "stopps": stopps}

    return {"meta": meta, "touren": [tour(1, 1, 0, [1, 2], 28800),
                                     tour(2, 1, 1, [3, 4], 28800),
                                     tour(3, 2, 0, [1], 39600)]}


def _runden_dialog(tmp_dir):
    pfad = os.path.join(tmp_dir, "tours.json")
    with open(pfad, "w", encoding="utf-8") as fh:
        json.dump(_runden_sol(), fh)
    dlg = routen_editor.RoutenEditorDialog(_REPO, pfad)
    dlg.fahrzeit_fn = fake_fahrzeit
    dlg._sync_ziele = {}
    # Echte Zeiten rechnen (die Fixture-Touren haben start == ende) – sonst hat keine Tour
    # eine Dauer, und eine Überschneidung könnte gar nicht entstehen.
    for idx in (0, 1):
        dlg.editor.fahrer_kette_neu(dlg.sol, idx, fahrzeit_fn=fake_fahrzeit)
    dlg.editor.schichtplan_neu(dlg.sol)
    dlg._aktualisiere_alles()
    return dlg


# --- Tests: die GESTEN des neuen Editors (Drag & Drop statt Dialog-Kaskade) ------
#
# Der Editor ist um den Gantt herum neu gebaut: Stopps werden zwischen den Touren GEZOGEN
# (auch mehrere auf einmal), in die Ablage gezogen und aus ihr zurückgeholt. Getestet wird
# hier nicht die Maus, sondern das, was am Ende der Ziehbewegung ankommt – die Empfänger-
# Methoden (_drop_stopps / umhaengen_mehrere / entfernen_mehrere / …). Genau dort sitzt die
# Logik, die einen Kunden verlieren könnte.

def _keys(dlg, tid):
    return [s["ref_key"] for s in dlg._tour(tid)["stopps"]]


def test_mehrere_stopps_in_einer_geste_umhaengen():
    """„Teile seiner Runde abgeben" heißt nie „ein Stopp". Die Gruppe muss im Ziel in ihrer
    ursprünglichen Reihenfolge ankommen – und EIN Undo muss die ganze Geste zurücknehmen."""
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _runden_dialog(tmp)
        # Tour 1 (R1): depot, c:1, c:2, depot   ·   Tour 2 (R1): depot, c:3, c:4, depot
        dlg.umhaengen_mehrere(1, [1, 2], 2, 1)
        check(_keys(dlg, 1) == ["depot", "depot"], "Quelle ist leer")
        check(_keys(dlg, 2) == ["depot", "c:1", "c:2", "c:3", "c:4", "depot"],
              f"Ziel: Gruppe in Originalreihenfolge ({_keys(dlg, 2)})")
        check(len(dlg._undo) == 1, "die ganze Geste ist EIN Undo-Schritt")
        dlg.undo()
        check(_keys(dlg, 1) == ["depot", "c:1", "c:2", "depot"]
              and _keys(dlg, 2) == ["depot", "c:3", "c:4", "depot"],
              "ein Undo stellt beide Touren wieder her")
        dlg._dirty = False
        dlg.close()


def test_runden_fehlgriff_wird_sichtbar_abgelehnt():
    """Ein Stopp aus Runde 1 in eine Runde-3-Tour: Der Kunde bekäme seine 09:30-Lieferung um
    06:30 – und die 09:30 gar nicht. In der Liste sieht das völlig unauffällig aus. Es MUSS
    abgelehnt werden, BEVOR etwas angefasst wird, und die Absage muss im Fenster stehen."""
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _runden_dialog(tmp)
        dlg.show()          # isVisible() braucht ein sichtbares Top-Level-Fenster
        _APP.processEvents()
        vorher = copy.deepcopy(dlg.sol)
        dlg._drop_stopps(1, [1], 3, 1)      # Tour 3 fährt Runde 2
        check(dlg.sol == vorher, "NICHTS wurde angefasst (erst prüfen, dann entnehmen)")
        check(dlg.banner_hinweis.isVisible(), "die Absage steht sichtbar im Fenster")
        check("Runde" in dlg.banner_hinweis.text(),
              f"…und nennt den Grund ({dlg.banner_hinweis.text()[:60]!r})")
        check(dlg._undo == [], "eine abgelehnte Geste hinterlässt keinen leeren Undo-Schritt")
        dlg._dirty = False
        dlg.close()


def test_mehrere_stopps_in_die_ablage_und_zurueck():
    """Entfernen = in die Ablage ziehen, Einplanen = zurückziehen. Auch mehrere auf einmal –
    und kein Kunde darf dabei zwischen den beiden Zuständen verschwinden."""
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _runden_dialog(tmp)
        dlg._on_in_ablage_gezogen(1, [1, 2])      # das kommt am Ende der Ziehbewegung an
        check(len(dlg._nicht_zugeordnet) == 2, "beide Stopps liegen in der Ablage")
        check(dlg.liste_ablage.count() == 2, "…und stehen sichtbar in der Liste")
        check(_keys(dlg, 1) == ["depot", "depot"], "…und nicht mehr in der Tour")

        dlg.einfuegen_aus_ablage_mehrere([0, 1], 2, 1)
        check(_keys(dlg, 2) == ["depot", "c:1", "c:2", "c:3", "c:4", "depot"],
              f"beide zurück in Tour 2, in der richtigen Reihenfolge ({_keys(dlg, 2)})")
        check(len(dlg._nicht_zugeordnet) == 0, "Ablage danach leer")
        dlg._dirty = False
        dlg.close()


def test_leere_tour_entfernen():
    """Räumt der Planer eine Tour leer, bliebe sonst ein Geist aus zwei Depot-Stopps stehen –
    im Gantt, in der Tourenliste und im Schichtplan. Eine Tour MIT Stopps darf dagegen nie
    verschwinden (das wäre ein stiller Kundenverlust)."""
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _runden_dialog(tmp)
        dlg.waehle_tour(2)
        check(not dlg.btn_tour_entfernen.isEnabled(),
              "an einer Tour MIT Kunden ist der Knopf gesperrt")

        dlg.umhaengen_mehrere(1, [1, 2], 2, 1)     # Tour 1 leerräumen
        dlg.waehle_tour(1)
        check(dlg.btn_tour_entfernen.isEnabled(), "an der leeren Tour wird er aktiv")
        dlg.tour_entfernen(1)
        check([t["tour_id"] for t in dlg.sol["touren"]] == [2, 3], "Tour 1 ist aus dem Plan")
        check(1 not in dlg._changed_touren,
              "…und wird beim Export nicht mehr nach ihrer Geometrie gefragt")

        try:
            dlg.editor.tour_entfernen(dlg.sol, 2)
            check(False, "eine Tour MIT Stopps muss einen ValueError werfen")
        except ValueError as exc:
            check("kann nicht entfernt werden" in str(exc),
                  f"eine Tour mit Stopps wird im Klartext abgelehnt ({str(exc)[:40]!r})")
        dlg._dirty = False
        dlg.close()


def test_gantt_kennt_die_fahrer():
    """Ohne die Fahrer-Zuordnung gruppiert die Zeitleiste nicht nach Menschen – und dann lässt
    sich auch kein Tourblock auf die Zeile eines anderen Fahrers ziehen. Der Gantt ist der
    Arbeitsplatz; das ist die Voraussetzung dafür."""
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _runden_dialog(tmp)
        check(dlg._fahrer_zuordnung() == {"Wagen 1": "Fahrer 1", "Wagen 2": "Fahrer 2"},
              f"jeder Wagen kennt seinen Fahrer ({dlg._fahrer_zuordnung()})")
        check(dlg.zeitleiste._fahrer, "die Zeitleiste gruppiert nach Fahrern")
        check(len(dlg.zeitleiste._zeilen()) == 2, "eine Zeile je Mensch (nicht je Tour)")

        # Das Signal des Gantt (Block auf eine andere Fahrerzeile gezogen) kommt hier an:
        dlg._gantt_tour_umgehaengt(3, 1, "Fahrer 2")
        check(dlg._tour(3)["fahrer"] == "Fahrer 2", "die Tour wechselt den Fahrer")
        check(dlg._tour(3)["vehicle_name"] == "Wagen 2", "…und fährt mit dessen Wagen")
        dlg._dirty = False
        dlg.close()


# --- Tests: Umplanen (die Operation, die gefehlt hat) ---------------------------

def test_tourliste_zeigt_runde_und_fahrer():
    """Ohne beides war das Umhängen blind: Bei 34 Touren über 4 Runden stand im Dialog nur
    „Tour 17 · Wagen 5". Der Planer musste raten und bekam „Aktion fehlgeschlagen"."""
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _runden_dialog(tmp)
        texte = [dlg.touren_liste.item(i).text() for i in range(dlg.touren_liste.count())]
        check(all("Runde" in t for t in texte),
              f"jede Tour nennt ihre Runde ({texte[0].splitlines()[0]!r})")
        check(all("Fahrer" in t for t in texte), "…und ihren Fahrer")

        opts = [label for _tid, label, _n in dlg._touren_optionen()]
        check(all("Runde" in o and "Fahrer" in o for o in opts),
              f"auch der Ziel-Auswahldialog ({opts[0]!r})")
        dlg._dirty = False
        dlg.close()


def test_gui_tour_an_anderen_fahrer():
    """Die Kernoperation durch die echte Qt-Schicht."""
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _runden_dialog(tmp)
        # Tour 3 (Runde 2) von Fahrer 1 an Fahrer 2 – der hat um 11:00 frei.
        dlg.tour_fahrer_setzen(3, 1, "Fahrer 2")
        t3 = dlg._tour(3)
        check(t3["fahrer_idx"] == 1 and t3["fahrer"] == "Fahrer 2",
              f"Tour 3 fährt jetzt {t3['fahrer']}")
        check(t3["vehicle_name"] == "Wagen 2", "…mit seinem Wagen")
        check(dlg.sol["meta"]["fahrer_anzahl"] == 2,
              "die Fahrerzahl wird nach dem Eingriff NEU gerechnet (nicht eingefroren)")
        check(dlg._dirty, "der Editor weiß, dass er ungespeicherte Änderungen hat")
        dlg._dirty = False
        dlg.close()


def test_gui_kandidaten_zeigen_was_der_fahrer_schon_faehrt():
    """Der Dialog muss ZEIGEN, was die Entscheidung kostet – nicht nur Namen listen."""
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _runden_dialog(tmp)
        kandidaten = dlg._fahrer_kandidaten(dlg._tour(3))
        labels = {name: label for _i, name, label, _m in kandidaten}
        check("fährt sie heute" in labels.get("Fahrer 1", ""),
              f"der bisherige Fahrer ist als solcher erkennbar ({labels.get('Fahrer 1')!r})")
        check("Runde 1" in labels.get("Fahrer 2", ""),
              f"beim Kandidaten steht, was er heute schon fährt ({labels.get('Fahrer 2')!r})")

        # Tour 2 (Runde 1) an Fahrer 1 geben? Der fährt zur selben Zeit Tour 1 – unmöglich.
        kand2 = dlg._fahrer_kandidaten(dlg._tour(2))
        f1 = next(k for k in kand2 if k[1] == "Fahrer 1")
        check(not f1[3], "eine echte Überschneidung wird als UNMÖGLICH markiert")
        check("schon Tour 1" in f1[2], f"…und benannt ({f1[2]!r})")
        dlg._dirty = False
        dlg.close()


# --- Tests: Aufbau / Auswahl -----------------------------------------------------

def test_dialog_baut_und_zeigt_touren():
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _neuer_dialog(tmp)
        check(dlg.touren_liste.count() == 2, "beide Touren in der Liste")
        check(dlg.waehle_tour(1), "Tour 1 auswählbar")
        check(dlg.stopp_tabelle.rowCount() == 5, "5 Stopps (inkl. beider Depots) angezeigt")
        check(dlg._verletzungen == [], "Ausgangslösung verletzungsfrei (Kapa/Sync geleert)")
        dlg._dirty = False
        dlg.close()


def test_depot_schutz_in_der_gui():
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _neuer_dialog(tmp)
        dlg.waehle_tour(1)
        dlg.waehle_stopp(0)  # Start-Depot
        check(not dlg.btn_hoch.isEnabled(), "Hoch deaktiviert am Depot")
        check(not dlg.btn_runter.isEnabled(), "Runter deaktiviert am Depot")
        check(not dlg.btn_verschieben.isEnabled(), "Verschieben deaktiviert am Depot")
        check(not dlg.btn_entfernen.isEnabled(), "Entfernen deaktiviert am Depot")
        check(not dlg.zeit_fix.isEnabled(), "Fixe Ankunft deaktiviert am Depot")
        dlg.waehle_stopp(1)  # normaler Kunden-Stopp
        check(dlg.btn_hoch.isEnabled() is False, "Hoch am ERSTEN beweglichen Stopp weiter deaktiviert")
        dlg.waehle_stopp(2)
        check(dlg.btn_hoch.isEnabled(), "Hoch an einem mittleren Stopp aktiviert")
        check(dlg.btn_entfernen.isEnabled(), "Entfernen an einem Kunden-Stopp aktiviert")
        dlg._dirty = False
        dlg.close()


# --- Tests: Reihenfolge ändern ---------------------------------------------------

def test_stopp_hoch_runter():
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _neuer_dialog(tmp)
        dlg.runter(1, 1)  # Kunde 1 hinter Kunde 2
        reihenfolge = [s["ref_key"] for s in dlg._tour(1)["stopps"]]
        check(reihenfolge == ["depot", "c:2", "c:1", "c:3", "depot"], "runter() vertauscht die Reihenfolge")
        check(dlg.stopp_tabelle.item(1, 2).text() == "Kunde 2", "Tabelle zeigt neue Reihenfolge")
        check(dlg._dirty is True, "Dialog als geändert markiert")
        dlg.hoch(1, 2)  # zurück
        reihenfolge2 = [s["ref_key"] for s in dlg._tour(1)["stopps"]]
        check(reihenfolge2 == ["depot", "c:1", "c:2", "c:3", "depot"], "hoch() macht es wieder rückgängig")
        dlg._dirty = False
        dlg.close()


def test_hoch_am_ersten_beweglichen_stopp_ist_no_op():
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _neuer_dialog(tmp)
        vorher = copy.deepcopy(dlg.sol)
        ergebnis = dlg.hoch(1, 1)
        check(ergebnis is None and dlg.sol == vorher, "hoch() am ersten Stopp ändert nichts")
        dlg._dirty = False
        dlg.close()


# --- Tests: Entfernen / Ablage / Umhängen ----------------------------------------

def test_entfernen_landet_in_ablage_und_kann_wieder_eingefuegt_werden():
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _neuer_dialog(tmp)
        entfernt = dlg.entfernen(1, 2)  # Kunde 2
        check(entfernt is not None and entfernt["ref_key"] == "c:2", "entfernen() liefert den Stopp")
        check(len(dlg._nicht_zugeordnet) == 1, "Stopp in der Ablage")
        check(dlg.liste_ablage.count() == 1, "Ablage-Liste zeigt den Stopp")
        check(len(dlg._tour(1)["stopps"]) == 4, "Tour 1 hat einen Stopp weniger")
        check(dlg._tour(1).get("zeiten_ungeprueft") in (None, False),
              "Zeiten nach entfernen() mit funktionierender Fake-Fahrzeit neu berechnet")

        ok = dlg.einfuegen_aus_ablage(0, 2, 1)  # vor Kunde 4 in Tour 2 einfügen
        check(ok is not None, "einfuegen_aus_ablage() erfolgreich")
        check(len(dlg._nicht_zugeordnet) == 0, "Ablage danach leer")
        check([s["ref_key"] for s in dlg._tour(2)["stopps"]] ==
              ["depot", "c:2", "c:4", "depot"], "Kunde 2 jetzt in Tour 2")
        dlg._dirty = False
        dlg.close()


def test_umhaengen_zwischen_touren():
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _neuer_dialog(tmp)
        ergebnis = dlg.umhaengen(1, 3, 2, 1)  # Kunde 3 aus Tour 1 vor Kunde 4 in Tour 2
        check(ergebnis is not None, "umhaengen() erfolgreich")
        check([s["ref_key"] for s in dlg._tour(1)["stopps"]] ==
              ["depot", "c:1", "c:2", "depot"], "Quelle: Kunde 3 entfernt")
        check([s["ref_key"] for s in dlg._tour(2)["stopps"]] ==
              ["depot", "c:3", "c:4", "depot"], "Ziel: Kunde 3 eingefügt")
        dlg._dirty = False
        dlg.close()


# --- Tests: fixe Ankunft / Notiz --------------------------------------------------

def test_fix_ankunft_setzen_und_leeren():
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _neuer_dialog(tmp)
        dlg.fix_setzen(1, 2, 29000)  # VOR der berechneten Ankunft -> Verletzung
        check(dlg._tour(1)["stopps"][2]["ankunft_fix_sek"] == 29000, "fix_setzen() gesetzt")
        typen = {b["typ"] for b in dlg._verletzungen}
        check("fix_verletzt" in typen, "pruefe() meldet die Verletzung nach fix_setzen()")
        dlg.fix_leeren(1, 2)
        check("ankunft_fix_sek" not in dlg._tour(1)["stopps"][2], "fix_leeren() entfernt das Feld")
        typen2 = {b["typ"] for b in dlg._verletzungen}
        check("fix_verletzt" not in typen2, "Verletzung nach fix_leeren() weg")
        dlg._dirty = False
        dlg.close()


def test_notiz_setzen():
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _neuer_dialog(tmp)
        dlg.notiz_setzen(1, 1, "Bitte hinten klingeln")
        check(dlg._tour(1)["stopps"][1]["notiz"] == "Bitte hinten klingeln", "Notiz gesetzt")
        dlg.waehle_tour(1)
        dlg.waehle_stopp(1)
        check(dlg.feld_notiz.text() == "Bitte hinten klingeln", "Notizfeld zeigt die Notiz an")
        dlg._dirty = False
        dlg.close()


# --- Tests: OSRM down -------------------------------------------------------------

def test_osrm_down_banner_und_marker():
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _neuer_dialog(tmp)
        dlg.show()  # isVisible() bräuchte sonst ein sichtbares Top-Level-Fenster
        _APP.processEvents()
        dlg.fahrzeit_fn = fake_kaputt
        dlg.runter(1, 1)
        check(dlg._tour(1).get("zeiten_ungeprueft") is True,
              "Tour nach OSRM-Fehler als zeiten_ungeprueft markiert")
        check(dlg.banner_osrm.isVisible(), "gelber Hinweis-Balken sichtbar")
        typen = {b["typ"] for b in dlg._verletzungen}
        check("zeiten_ungeprueft" in typen, "pruefe() meldet die ungeprüften Zeiten")
        # Trotz OSRM-Ausfall bleibt Bearbeiten möglich (kein Blockieren):
        check(len(dlg._tour(1)["stopps"]) == 5, "Struktur wurde trotzdem geändert")
        dlg._dirty = False
        dlg.close()


# --- Tests: Speichern / Backup -----------------------------------------------------

def test_speichern_mit_offener_ablage_verliert_keinen_kunden():
    """Regression (vom Completeness-Critic live reproduziert): Ein entfernter Stopp lag nur
    im flüchtigen _nicht_zugeordnet. Speichern schrieb tours.json OHNE ihn – der Kunde war
    ersatzlos aus der Planung verschwunden, ohne jede Warnung.

    Jetzt: die Ablage wandert nach meta.nicht_zugeordnet, offene_ablage_text() liefert die
    Warnung für den Dialog, und beim nächsten Öffnen steht der Kunde wieder in der Ablage."""
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _neuer_dialog(tmp)
        vorher = _kunden_keys(dlg.sol)

        opfer = dlg.sol["touren"][0]["stopps"][1]["ref_key"]
        dlg.entfernen(1, 1)
        check(len(dlg._nicht_zugeordnet) == 1, "entfernter Stopp liegt in der Ablage")

        # Der Dialog MUSS vor dem Speichern warnen.
        warnung = dlg.offene_ablage_text()
        check(bool(warnung), "offene Ablage → Warntext vorhanden")
        check("keiner Tour" in warnung, "Warntext sagt, dass niemand beliefert wird")

        dlg.speichern()          # bewusst ohne Wieder-Einfügen
        datei = json.loads(open(dlg.pfad, encoding="utf-8").read())
        in_touren = _kunden_keys(datei)
        in_ablage = {s["ref_key"] for s in (datei.get("meta") or {}).get("nicht_zugeordnet", [])}

        check(opfer not in in_touren, "Opfer ist aus den Touren raus (gewollt)")
        check(opfer in in_ablage, "Opfer steht in meta.nicht_zugeordnet – NICHT verloren")
        check(vorher - in_touren - in_ablage == set(),
              "kein einziger Kunde geht still verloren")

        # Editor neu öffnen: die Ablage muss wieder da sein.
        dlg2 = _neuer_dialog(tmp, pfad=dlg.pfad)
        check([s["ref_key"] for s in dlg2._nicht_zugeordnet] == [opfer],
              "Ablage wird beim Öffnen aus meta.nicht_zugeordnet gefüllt")

        # Wieder einfügen → Ablage leer, meta-Feld verschwindet, Plan vollständig.
        dlg2.einfuegen_aus_ablage(0, 1, 1)
        dlg2.speichern()
        datei2 = json.loads(open(dlg2.pfad, encoding="utf-8").read())
        check(_kunden_keys(datei2) == vorher, "nach Wieder-Einfügen ist der Plan vollständig")
        check("nicht_zugeordnet" not in (datei2.get("meta") or {}),
              "leere Ablage → meta-Feld wird entfernt")
        check(dlg2.offene_ablage_text() == "", "leere Ablage → keine Warnung")
        dlg._dirty = dlg2._dirty = False
        dlg.close()
        dlg2.close()


def test_undo_setzt_changed_touren_zurueck():
    """Nach vollständigem Undo darf keine Tour mehr als 'geändert' markiert sein –
    sonst wird sie beim nächsten Speichern unnötig neu geroutet und doppelt geschrieben."""
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _neuer_dialog(tmp)
        dlg.runter(1, 1)
        check(dlg._changed_touren == {1}, "nach der Änderung ist Tour 1 als geändert markiert")
        dlg.undo()
        check(dlg._changed_touren == set(), "nach dem Undo ist die Markierung zurückgesetzt")
        check(dlg._dirty is False, "und nichts mehr ungespeichert")
        dlg.close()


def test_speichern_erzeugt_backup_und_signal():
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _neuer_dialog(tmp)
        gespeichert_signale = []
        dlg.gespeichert.connect(lambda: gespeichert_signale.append(True))

        # noch nichts geändert -> kein Backup beim ersten Speichern nötig, aber
        # unser Kern-speichern() legt es trotzdem ohne Nachfrage an, wenn dirty.
        dlg.runter(1, 1)
        check(dlg._dirty is True, "nach einer Änderung: dirty")
        backup = dlg.speichern()
        check(backup is not None and os.path.exists(backup), "Backup-Datei angelegt")
        check(dlg._dirty is False, "nach dem Speichern: nicht mehr dirty")
        check(dlg._undo == [], "Undo-Stapel nach dem Speichern geleert")
        check(len(gespeichert_signale) == 1, "gespeichert-Signal einmal ausgelöst")

        neu = json.loads(open(dlg.pfad, encoding="utf-8").read())
        check(isinstance(neu["meta"].get("manuell_bearbeitet"), str),
              "meta.manuell_bearbeitet in der Datei gesetzt")
        dlg._dirty = False
        dlg.close()


# --- Tests: Undo x Ablage "Nicht zugeordnet" (Prüfer-Gegentest) -------------------
#
# undo() setzt nur dlg.sol auf den vorherigen Snapshot zurück, rührt aber
# dlg._nicht_zugeordnet NICHT an. entfernen()/einfuegen_aus_ablage() pflegen die
# Ablage dagegen als eigenen, vom Undo-Stapel UNABHÄNGIGEN Zustand. Das erzeugt
# genau die zwei Fälle, die die Projektregel "kein Kunde fällt still raus" /
# "nichts still verfälschen" verbietet:
#   a) entfernen -> wieder einfügen -> undo: der Kunde ist danach WEDER in einer
#      Tour NOCH in der Ablage – er ist komplett aus der Planung verschwunden.
#   b) entfernen -> undo (ohne wieder einzufügen): der Kunde steht wieder in
#      seiner Tour, UND weiterhin (als Karteileiche) in der Ablage. Fügt man die
#      Ablage-Leiche in irgendeine Tour ein, wird derselbe Kunde ZWEIMAL beliefert
#      – und pruefe() meldet dafür NICHTS, weil split_doppelt nur Duplikate
#      INNERHALB derselben Tour erkennt (siehe common/editor.py pruefe(), Fall d).

def test_undo_nach_entfernen_verliert_kunden():
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _neuer_dialog(tmp)
        dlg.entfernen(1, 2)                 # Kunde 2 -> Ablage
        dlg.einfuegen_aus_ablage(0, 2, 1)   # Kunde 2 -> Tour 2
        dlg.undo()                          # macht NUR das Einfügen rückgängig
        refs = [s["ref_key"] for t in dlg.sol["touren"] for s in t["stopps"]]
        ablage_refs = [s["ref_key"] for s in dlg._nicht_zugeordnet]
        check("c:2" in refs or "c:2" in ablage_refs,
              "Kunde c:2 nach entfernen()+einfuegen_aus_ablage()+undo() weder "
              "verloren noch verdoppelt (aktuell: BUG – Ablage wird von undo() "
              "nicht mitgeführt, Kunde verschwindet komplett)")
        dlg._dirty = False
        dlg.close()


def test_undo_nach_entfernen_ohne_wiedereinfuegen_verdoppelt_kunden_nicht():
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _neuer_dialog(tmp)
        dlg.entfernen(1, 2)   # Kunde 2 -> Ablage
        dlg.undo()            # macht das Entfernen rückgängig, Kunde 2 wieder in Tour 1
        refs = [s["ref_key"] for t in dlg.sol["touren"] for s in t["stopps"]]
        check(refs.count("c:2") == 1 and len(dlg._nicht_zugeordnet) == 0,
              "Kunde c:2 nach entfernen()+undo() genau einmal vorhanden und NICHT "
              "zusätzlich als Karteileiche in der Ablage (aktuell: BUG – Ablage "
              "behält den entfernten Stopp trotz undo(); wird die Leiche später in "
              "eine Tour eingefügt, wird der Kunde doppelt beliefert, ohne dass "
              "pruefe() das meldet)")
        dlg._dirty = False
        dlg.close()


# --- Tests: Undo -------------------------------------------------------------------

def test_undo_stellt_her():
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _neuer_dialog(tmp)
        original = copy.deepcopy(dlg.sol)
        dlg.runter(1, 1)
        check(dlg.sol != original, "Zustand nach der Änderung anders als vorher")
        ok = dlg.undo()
        check(ok is True, "undo() meldet Erfolg")
        check(dlg.sol == original, "undo() stellt exakt den Vorzustand her")
        check(dlg._dirty is False, "nach vollständigem undo(): nicht mehr dirty")
        check(dlg.undo() is False, "weiteres undo() ohne Stapel meldet False")
        dlg._dirty = False
        dlg.close()


def test_undo_stapel_begrenzt_auf_20():
    with tempfile.TemporaryDirectory() as tmp:
        dlg = _neuer_dialog(tmp)
        for _ in range(25):
            dlg.runter(1, 1)
            dlg.hoch(1, 2)
        check(len(dlg._undo) <= 20, f"Undo-Stapel bei max. 20 Einträgen gedeckelt ({len(dlg._undo)})")
        dlg._dirty = False
        dlg.close()


# --- Offscreen-Gesamtprobe: Hauptfenster + echte tours.json + Screenshot -------

def test_screenshot_probe():
    echte_tours = os.path.join(_REPO, "output", "tours.json")
    if not os.path.exists(echte_tours):
        print("  – übersprungen (output/tours.json fehlt)")
        return
    with tempfile.TemporaryDirectory() as tmp:
        kopie = os.path.join(tmp, "tours.json")
        shutil.copy(echte_tours, kopie)  # NUR lesen – Original bleibt unangetastet

        import app_gui
        hauptfenster = app_gui.Hauptfenster()
        check(hauptfenster is not None, "Hauptfenster baut vollständig")
        # Bereich „Planung“ öffnen (seit dem Umbau: Seitenspalte statt Reiterleiste).
        hauptfenster.zeige_bereich("planung")

        dlg = routen_editor.RoutenEditorDialog(_REPO, kopie, hauptfenster)
        dlg.resize(1440, 900)
        dlg.show()
        _APP.processEvents()
        _APP.processEvents()

        ziel_dir = os.path.join(_REPO, "docs", "screenshots")
        os.makedirs(ziel_dir, exist_ok=True)
        ziel = os.path.join(ziel_dir, "gui_routen_editor.png")
        pix = dlg.grab()
        gespeichert = pix.save(ziel)
        check(gespeichert and os.path.exists(ziel) and os.path.getsize(ziel) > 0,
              f"Screenshot gespeichert: {ziel}")

        dlg._dirty = False  # sauber schließen, ohne Nachfrage (nur ein Lese-Test)
        dlg.close()
        hauptfenster.close()


def main():
    for fn in [test_dialog_baut_und_zeigt_touren, test_depot_schutz_in_der_gui,
               test_speichern_mit_offener_ablage_verliert_keinen_kunden,
               test_undo_setzt_changed_touren_zurueck,
               test_stopp_hoch_runter, test_hoch_am_ersten_beweglichen_stopp_ist_no_op,
               test_entfernen_landet_in_ablage_und_kann_wieder_eingefuegt_werden,
               test_umhaengen_zwischen_touren,
               test_fix_ankunft_setzen_und_leeren, test_notiz_setzen,
               test_osrm_down_banner_und_marker,
               test_speichern_erzeugt_backup_und_signal,
               test_undo_nach_entfernen_verliert_kunden,
               test_undo_nach_entfernen_ohne_wiedereinfuegen_verdoppelt_kunden_nicht,
               test_undo_stellt_her, test_undo_stapel_begrenzt_auf_20,
               test_tourliste_zeigt_runde_und_fahrer, test_gui_tour_an_anderen_fahrer,
               test_gui_kandidaten_zeigen_was_der_fahrer_schon_faehrt,
               test_mehrere_stopps_in_einer_geste_umhaengen,
               test_runden_fehlgriff_wird_sichtbar_abgelehnt,
               test_mehrere_stopps_in_die_ablage_und_zurueck,
               test_leere_tour_entfernen, test_gantt_kennt_die_fahrer,
               test_screenshot_probe]:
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
