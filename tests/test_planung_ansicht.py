#!/usr/bin/env python3
"""Der Arbeitsplatz „Planung“: Tourenliste und eingebettete Karte (13.07.2026).

Zwei Fehler, die beim Draufschauen sofort auffielen:

1. DIE TOUR-KOPFZEILE LAG IN SPALTE 0. „Tour 3 · Sprinter · 08:00–15:12 · 71,4 km“ stand
   in derselben Spalte wie die lfd. Nummer eines Stopps. Wer die Nummernspalte schmal zog
   (sie braucht drei Zeichen, nicht dreißig), schnitt damit den Tour-Titel ab. Jetzt läuft
   die Kopfzeile über alle Spalten (``setFirstColumnSpanned``) und ist von der Spaltenbreite
   entkoppelt.

2. DIE KARTE IM FENSTER BLIEB LEER – Rahmen und Route sichtbar, kein Kartenbild.
   ``karte.html`` liegt unter ``file://``, die Kacheln kommen von ``basemaps.cartocdn.com``.
   QtWebEngine verbietet einer lokalen Seite per Default den Zugriff auf entfernte URLs
   (``LocalContentCanAccessRemoteUrls`` = False). Leaflet und die Routenlinien sind in die
   Datei eingebettet – deshalb erschien alles AUSSER der Karte. Gemessen: 20 Kachel-Bilder
   im DOM, 0 geladen; mit dem Attribut 20 von 20.

Läuft offscreen auf einer eigenen ``tours.json`` – ``output/`` wird nicht angefasst.
Der Kachel-Teil braucht Netz und wird sonst übersprungen.

    python3 tests/test_planung_ansicht.py
"""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO / "gui"))

from PySide6.QtCore import QUrl                        # noqa: E402
from PySide6.QtWidgets import QApplication             # noqa: E402

import app_gui                                          # noqa: E402

_fehler: list[str] = []


def check(bedingung, name: str) -> None:
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


def warte(app, bedingung, sekunden: float) -> bool:
    """Ereignisse abarbeiten, bis die Bedingung zutrifft (oder die Zeit abläuft).

    Bewusst KEIN app.exec()/quit(): Zwei Event-Loop-Zyklen hintereinander bringen die
    beiden QWebEngineViews zum Absturz (Speicherauszug am Testende, obwohl die App selbst
    einwandfrei läuft). Diese Schleife ist der Loop, nur eben ohne Start/Stopp."""
    ende = time.monotonic() + sekunden
    while time.monotonic() < ende:
        app.processEvents()
        if bedingung():
            return True
        time.sleep(0.02)
    return False


def js_lesen(app, view, js: str, sekunden: float = 15.0) -> dict:
    """Führt JS in der Seite aus und gibt das Ergebnis als dict zurück (JSON-String, weil
    ein rohes JS-Objekt über runJavaScript nicht zuverlässig als dict ankommt)."""
    kasten: list = []
    view.page().runJavaScript(js, kasten.append)
    warte(app, lambda: bool(kasten), sekunden)
    return json.loads(kasten[0]) if kasten and kasten[0] else {}


def _beispiel_touren() -> dict:
    """Zwei Touren mit langen Adressen – genau die, die Spalte 0 aufblähen würden."""
    def stopp(seq, name, adresse, ankunft):
        return {
            "seq": seq, "name": name, "adresse": adresse, "ankunft_sek": ankunft,
            "stop_typ": "customer", "lat": 52.52, "lon": 13.405,
        }

    return {
        "meta": {"nicht_zugeordnet": []},
        "touren": [
            {
                "tour_id": 1, "vehicle_name": "Sprinter 1", "distanz_m": 71400,
                "start_sek": 8 * 3600, "ende_sek": 15 * 3600 + 720,
                "anker": {"typ": "abfahrt", "zeit_sek": 8 * 3600, "quelle": "fahrzeug"},
                "stopps": [
                    stopp(1, "Bäckerei Sonnenschein", "Musterstraße 118, der Region",
                          8 * 3600 + 900),
                    stopp(2, "Hofladen Beispielort", "Musterstraße 6a, der Region",
                          9 * 3600 + 1800),
                ],
            },
            {
                "tour_id": 2, "vehicle_name": "Transporter 2", "distanz_m": 54200,
                "start_sek": 7 * 3600, "ende_sek": 13 * 3600,
                "anker": {"typ": "", "zeit_sek": None, "quelle": "standard"},
                "stopps": [
                    stopp(1, "Marktstand Beispielort", "Hauptstraße 42, der Region",
                          7 * 3600 + 2400),
                ],
            },
        ],
    }


def pruefe_tourenliste(fenster, output: Path) -> None:
    print("\n--- Tourenliste: Kopfzeile über alle Spalten ---")
    (output / "tours.json").write_text(json.dumps(_beispiel_touren()), encoding="utf-8")
    fenster._lade_routen(still=True)

    baum = fenster.baum_routen
    check(baum.topLevelItemCount() == 2,
          f"beide Touren geladen (sind {baum.topLevelItemCount()})")

    tour = baum.topLevelItem(0)
    check(tour.isFirstColumnSpanned(),
          "die Tour-Kopfzeile läuft über alle Spalten (setFirstColumnSpanned)")
    check(all(baum.topLevelItem(i).isFirstColumnSpanned()
              for i in range(baum.topLevelItemCount())),
          "das gilt für JEDE Tour, nicht nur die erste")
    check(not tour.child(0).isFirstColumnSpanned(),
          "Stopps bleiben normale Tabellenzeilen (nur die Kopfzeile spannt)")

    check(tour.text(0).startswith("Tour 1 ·") and "Sprinter 1" in tour.text(0),
          f"Titel steht vollständig in Spalte 0 ({tour.text(0)!r})")
    check(baum.headerItem().text(0) == "Nr.",
          f"Spalte 0 heißt jetzt „Nr.“, nicht mehr „Seq / Tour“ "
          f"(ist {baum.headerItem().text(0)!r})")
    check(tour.child(0).text(0) == "1" and tour.child(1).text(0) == "2",
          "in Spalte 0 steht bei den Stopps nur die lfd. Nummer")

    # Der eigentliche Beweis: Spalte 0 schmal ziehen darf den Titel NICHT beschneiden.
    # Bei einem gespannten Item ist die gezeichnete Breite die des ganzen Viewports.
    baum.setColumnWidth(0, 40)
    check(baum.columnWidth(0) == 40, "Spalte 0 lässt sich auf 40 px zusammenschieben")
    check(tour.text(0).startswith("Tour 1 ·") and tour.isFirstColumnSpanned(),
          "und die Kopfzeile bleibt trotzdem vollständig stehen")

    # Die Breiten müssen sich am Inhalt der Stopps ausrichten, nicht an den Überschriften:
    # zugeklappt misst resizeColumnToContents sonst nur die Kopfzeilen-Texte.
    fenster._lade_routen(still=True)
    breite_adresse = fenster.baum_routen.columnWidth(4)
    check(breite_adresse > 120,
          f"Spalte „Adresse“ ist am längsten Stopp bemessen ({breite_adresse} px)")
    check(not fenster.baum_routen.topLevelItem(0).isExpanded(),
          "die Touren stehen danach wieder zugeklappt da")


# --------------------------------------------------------------------------- #
# Der Gantt-Arbeitsplatz (13.07.2026)
#
# Geprüft wird GEZEICHNET, nicht GEMEINT: Die Szene wird nach ihren Items durchsucht und die
# Geometrie gemessen. „Der Code ruft addRect auf“ ist kein Beweis – ein Balken, der bei
# x(start) beginnt und bei x(start) endet, ist unsichtbar, und ein Fensterband hinter allem
# ist wertlos, wenn es die falsche Breite hat.
#
# Der Fall im Fixture ist der Kernfall des Runden-Modells:
#   Fahrer 1: Runde 1 kurz (letzte Lieferung 08:20, heim 08:50 – 55 min Luft im Fenster),
#             danach 15 min beladen, 25 min Leerlauf, Runde 2 pünktlich um 09:30.
#   Fahrer 2: Runde 1 lang, letzte Lieferung 09:05, heim 09:40 → SPÄT (der reguläre Start der
#             Runde 2 wäre 09:30, beladen muss er auch noch). Er fällt nicht aus: Er lädt
#             15 min und fährt SOFORT los – um 09:55, also 25 min nach dem Rundenstart. Kein
#             Leerlauf, aber ein sichtbar verspäteter Start. Genau das ist der Satz „wer spät
#             heimkommt, fährt die nächste Runde später los und schafft dort weniger“.
# --------------------------------------------------------------------------- #
R1_START, R1_FRIST = 6 * 3600 + 1800, 9 * 3600 + 900      # 06:30 – 09:15
R2_START, R2_FRIST = 9 * 3600 + 1800, 11 * 3600 + 1800    # 09:30 – 11:30


def _runden_touren() -> dict:
    def stopp(seq, name, an, typ="kunde", runde=1):
        return {"seq": seq, "name": name, "adresse": f"Teststraße {seq}, der Region",
                "stop_typ": typ, "lat": 52.52, "lon": 13.405,
                "ankunft_sek": an, "abfahrt_sek": an + 180, "runde": runde,
                "zf_von_sek": R1_START if runde == 1 else R2_START,
                "zf_bis_sek": R1_FRIST if runde == 1 else R2_FRIST}

    def tour(tid, fahrer, wagen, runde, start, letzte, heim, spaet=False):
        s0 = R1_START if runde == 1 else R2_START
        t = {"tour_id": tid, "vehicle_name": wagen, "fahrer": fahrer, "runde": runde,
             "farbe": "#3cb44b", "distanz_m": 42000,
             "start_sek": start, "ende_sek": heim,
             "anker": {"typ": "abfahrt", "zeit_sek": s0, "quelle": "standard"},
             "stopps": [
                 {"seq": 0, "stop_typ": "depot", "name": "Depot", "adresse": "Depot",
                  "lat": 52.52, "lon": 13.405, "ankunft_sek": start, "abfahrt_sek": start},
                 stopp(1, f"Kunde A{tid}", (start + letzte) // 2, runde=runde),
                 stopp(2, f"Kunde B{tid}", letzte, runde=runde),
                 {"seq": 3, "stop_typ": "depot", "name": "Depot", "adresse": "Depot",
                  "lat": 52.52, "lon": 13.405, "ankunft_sek": heim, "abfahrt_sek": heim},
             ]}
        if spaet:
            t["spaet_heim"] = True
        return t

    return {
        "meta": {
            "nicht_zugeordnet": [],
            "runden_starts_sek": [R1_START, R2_START],
            "runden_fristen_sek": [R1_FRIST, R2_FRIST],
            "wechselzeit_sek": 900,
            "arbeitszeit_sek": 10 * 3600,
            "fahrer_anzahl": 2,
        },
        "touren": [
            # Fahrer 1 – alles im Lot
            tour(1, "Fahrer 1", "Testwagen A", 1, R1_START, 8 * 3600 + 1200, 8 * 3600 + 3000),
            tour(3, "Fahrer 1", "Testwagen A", 2, R2_START, 10 * 3600 + 3600,
                 11 * 3600 + 600),
            # Fahrer 2 – kommt 09:40 heim, lädt 15 min, fährt 09:55 los: 25 min zu spät
            tour(2, "Fahrer 2", "Testwagen B", 1, R1_START, 9 * 3600 + 300,
                 9 * 3600 + 2400, spaet=True),
            tour(4, "Fahrer 2", "Testwagen B", 2, 9 * 3600 + 3300, 11 * 3600 + 900,
                 11 * 3600 + 1500),
        ],
    }


def _items(szene, art):
    from PySide6.QtWidgets import QGraphicsLineItem, QGraphicsRectItem, QGraphicsSimpleTextItem
    typ = {"rect": QGraphicsRectItem, "line": QGraphicsLineItem,
           "text": QGraphicsSimpleTextItem}[art]
    return [i for i in szene.items() if type(i) is typ]


def pruefe_zeitleiste(app, fenster, output: Path) -> None:
    print("\n--- Gantt-Arbeitsplatz: eine Zeile je Fahrer, Fenster, Überhang, Luft ---")
    from PySide6.QtCore import Qt
    import zeitleiste as zl

    (output / "tours.json").write_text(json.dumps(_runden_touren()), encoding="utf-8")
    fenster._lade_routen(still=True)
    zeit = fenster.zeitleiste
    szene = zeit.szene

    check(fenster.chk_nach_fahrer.isChecked(),
          "eine Lösung mit Runden schaltet die Gruppierung nach Fahrer selbst ein")

    # 1. Eine Zeile je FAHRER – nicht je Tour. Vier Touren, zwei Menschen.
    zeilen = zeit._zeilen()
    check(len(zeilen) == 2, f"zwei Fahrerzeilen für vier Touren (sind {len(zeilen)})")
    check(all(len(t) == 2 for _, t in zeilen),
          "jeder Fahrer trägt seine beiden Runden in EINER Zeile")

    rects = _items(szene, "rect")
    lines = _items(szene, "line")

    # 2. Die Rundenfenster als Hintergrundbänder (Start → FRIST, nicht bis zum Tourende).
    baender = [r for r in rects if r.zValue() == -3]
    check(len(baender) == 2, f"zwei Fensterbänder (eins je Runde) gezeichnet (sind {len(baender)})")
    if len(baender) == 2:
        links = sorted(baender, key=lambda r: r.rect().left())
        # Gemessen, nicht behauptet: Verhältnis der Bandbreiten = Verhältnis der Fensterdauern.
        soll = (R2_FRIST - R2_START) / (R1_FRIST - R1_START)
        ist = links[1].rect().width() / max(1.0, links[0].rect().width())
        check(abs(ist - soll) < 0.02,
              f"Bandbreite folgt der Fensterdauer (Verhältnis {ist:.2f}, Soll {soll:.2f})")
        check(all(b.rect().height() > 0 for b in baender),
              "die Bänder laufen über alle Fahrerzeilen (Höhe > 0)")

    # 3. Der Kern: ZWEI Töne je Tour – „am Kunden“ und „Rückfahrt leer“.
    # Der Überhang über die Frist ist die zentrale Aussage des Modells; ein einteiliger
    # Balken würde sie verstecken.
    t1 = [r for r in rects if r.data(0) == 1]
    check(len(t1) == 2, f"Tour 1 besteht aus zwei Blöcken – am Kunden + Rückfahrt "
                        f"(sind {len(t1)})")
    if len(t1) == 2:
        kunde, heim = sorted(t1, key=lambda r: r.rect().left())
        check(abs(kunde.rect().right() - heim.rect().left()) < 1.0,
              "der Rückfahrt-Block beginnt exakt an der letzten Lieferung")
        check(heim.rect().width() > 2 and heim.brush().color().alpha() < 255,
              "die Rückfahrt ist sichtbar und blass (leerer Wagen)")
        check(heim.pen().style() == Qt.PenStyle.DashLine,
              "und gestrichelt umrandet – sie zählt nicht mehr auf die Zusage ein")

    # 4. Luft im Fenster: letzte Lieferung → Frist. Da passen außerplanmäßige Kunden rein.
    # Sie liegt in einer EIGENEN Spur unter dem Balken – nicht darüber, wo sie sich mit der
    # „Rückfahrt leer“ überlagerte (beide beginnen an der letzten Lieferung).
    luft = [r for r in rects if r.zValue() == 0.6]
    check(len(luft) == 4, f"für jede der vier Touren ist die Luft im Fenster gezeichnet "
                          f"(sind {len(luft)})")
    if len(luft) == 4:
        # Der Beweis für „eigene Spur“ ist, dass sich KEIN Tourblock mit einem Luft-Streifen
        # überschneidet – vorher lagen sie deckungsgleich übereinander.
        balken = [r for r in rects if r.data(0) is not None]
        ueberlappt = [(b, s) for b in balken for s in luft
                      if b.rect().intersects(s.rect())]
        check(not ueberlappt,
              f"kein Tourblock überlagert einen Luft-Streifen "
              f"({len(ueberlappt)} Überschneidungen)")
        # Gemessen: Tour 1 hat 55 min Luft (08:20 → 09:15), Tour 2 nur 10 min (09:05 → 09:15).
        # Das Verhältnis der Streifenlängen muss das wiedergeben – sonst kann Tom sie nicht
        # über die Fahrer hinweg vergleichen, und genau dafür sind sie da.
        breit = max(luft, key=lambda r: r.rect().width()).rect().width()
        schmal = min(luft, key=lambda r: r.rect().width()).rect().width()
        check(abs(breit / max(1.0, schmal) - 55 / 10) < 0.15,
              f"die Streifenlänge ist die Luft in Minuten (Verhältnis "
              f"{breit / max(1.0, schmal):.2f}, Soll {55 / 10:.2f})")

    # 4b. DER DURCHGEZOGENE „AM KUNDEN"-BALKEN ENDET BEI DER LETZTEN LIEFERUNG – NICHT SPÄTER.
    #
    # Am 15.07. lief er bis über 11 Uhr: Beim (inzwischen wieder entfernten) Deckeln des
    # Streifens wurde versehentlich die Variable `grenze` überschrieben, die den durchgezogenen
    # Lieferbalken von der Rückfahrt trennt. Tom: „der lieferbalken geht bis über 11 uhr …
    # ein grüner balken für leer obwohl der lieferbalken durchgezogen ist." Der volle Balken
    # (z=1.0, nicht gestrichelt) und der Streifen (z=0.6) dürfen sich nur an der Kante berühren,
    # nicht überlappen – der Balken endet bei der letzten Lieferung, dort beginnt der Streifen.
    voll = [r for r in rects
            if abs(r.zValue() - 1.0) < 0.01 and r.pen().style() != Qt.PenStyle.DashLine]

    def zeile_von(item):
        return int((item.rect().center().y() - zl.KOPF_H) // zl.ZEILE_H)

    # Nur Balken und Streifen DERSELBEN Fahrerzeile vergleichen – sonst matcht der Balken der
    # Nachbarzeile (der Streifen sitzt unter dem Balken, also nahe der nächsten Zeile).
    ueberdeckt = [(b, s) for b in voll for s in luft
                  if zeile_von(b) == zeile_von(s)
                  and b.rect().right() > s.rect().left() + 1.0
                  and b.rect().left() < s.rect().right()]
    check(not ueberdeckt,
          f"kein durchgezogener Lieferbalken überdeckt einen Restzeit-Streifen "
          f"({len(ueberdeckt)} Überdeckungen – der Balken läuft über die letzte Lieferung "
          f"hinaus)")

    # 5. Beladezeit als eigene, schraffierte Lücke – nicht als Freizeit.
    laden = [r for r in rects if r.brush().style() == Qt.BrushStyle.FDiagPattern]
    check(len(laden) == 2, f"je Fahrer eine Beladezeit zwischen seinen zwei Touren "
                           f"(sind {len(laden)})")

    # 6. Leerlauf: Fahrer 1 steht nach dem Beladen 25 min am Depot (08:50 + 15 min → 09:30).
    # Fahrer 2 hat KEINEN – er lädt und fährt sofort. Der Unterschied ist der Punkt: Beladen
    # ist Arbeit, Leerlauf ist Luft. Wer beides als eine graue Lücke zeichnet, verwechselt sie.
    leer = [ln for ln in lines
            if ln.pen().style() == Qt.PenStyle.DotLine and ln.zValue() == 0.5]
    check(len(leer) == 1, f"nur Fahrer 1 hat Leerlauf am Depot – er ist als eigene Lücke "
                          f"sichtbar (sind {len(leer)})")

    # 7. Spät heim + der spätere Start der Folgetour. Beides muss man SEHEN.
    warn = [t for t in _items(szene, "text") if t.text() == "⚠"]
    check(len(warn) == 1, f"genau die spät heimkommende Tour ist markiert (sind {len(warn)})")
    spaet_linien = [ln for ln in lines
                    if ln.pen().style() == Qt.PenStyle.DotLine and ln.zValue() == 0.7]
    check(len(spaet_linien) == 1,
          f"der verspätete Start der Folgetour ist gezeichnet (sind {len(spaet_linien)})")

    # 8. Klick auf einen Block wählt die Tour – Liste, Karte und Inspector ziehen mit.
    # Der Klick auf Tour 2 muss den Baum-Knoten von Tour 2 markieren, obwohl der eine Ebene
    # TIEFER unter „Fahrer 2“ hängt. Genau das ging vorher nicht: app_gui durchsuchte nur die
    # obersten Knoten, und das sind beim Gruppieren die Fahrer – der Klick war tot.
    gewaehlt = []
    zeit.tour_gewaehlt.connect(gewaehlt.append)
    block = next(r for r in rects if r.data(0) == 2)
    check(bool(block.flags() & block.GraphicsItemFlag.ItemIsSelectable),
          "die Tourblöcke sind anklickbar")
    block.setSelected(True)
    app.processEvents()      # das Signal läuft bewusst über die Ereignisschleife (s. u.)
    check(gewaehlt == [2], f"der Klick meldet genau diese Tour (kam {gewaehlt})")
    aktuell = fenster.baum_routen.currentItem()
    check(aktuell is not None
          and aktuell.data(0, Qt.ItemDataRole.UserRole) == 2,
          "die Tourenliste springt auf genau diese Tour – auch unter dem Fahrer-Knoten")
    check(aktuell is not None and aktuell.parent() is not None
          and aktuell.parent().isExpanded(),
          "und der Fahrer-Knoten darüber ist aufgeklappt (sonst sieht man die Auswahl nicht)")
    check(fenster._gewaehlte_tour_id() == 2,
          f"Karte und Inspector fragen dieselbe Tour ab "
          f"(ist {fenster._gewaehlte_tour_id()})")

    # 9. Der Tooltip beantwortet Toms Fragen – ohne dass er irgendwo klicken muss.
    tipp = zeit._tooltip(_runden_touren()["touren"][0])
    for wort in ("Fahrer 1", "Runde 1", "los ", "letzte Lieferung", "heim ",
                 "Belieferungen", "km", "Luft im Fenster"):
        check(wort in tipp, f"Tooltip nennt „{wort.strip()}“")

    # 10. Ohne Fristen (alte tours.json) wird kein Fenster ERFUNDEN.
    ohne = _runden_touren()
    ohne["meta"].pop("runden_fristen_sek")
    zeit.setze_loesung(ohne, None, fahrer={"Testwagen A": "Fahrer 1"}, fristen=None)
    check(not [r for r in _items(zeit.szene, "rect") if r.zValue() == -3],
          "ohne Fristen zeichnet die Leiste kein Band (lieber nichts als ein erfundenes)")

    # 11. Die Leiste WÄCHST mit der Fahrerzahl – sie ist kein fester Streifen.
    #
    # Geprüft wird der WUNSCH (sizeHint), nicht die Forderung (minimumHeight). Die Zeitachse
    # fordert absichtlich wenig – ein Widget, das mehr fordert, als das Fenster hergibt,
    # schiebt sich über seine Nachbarn (siehe pruefe_zeitachse_ueberlappt_nicht).
    #
    # Eine feste Schwelle („≥ 240 px“) wäre hier wertlos: Bei zwei Fahrern sind 181 px die
    # EHRLICHE Höhe. Was zählt, ist, dass jede weitere Fahrerzeile den Wunsch wachsen lässt.
    klein = zeit.sizeHint().height()
    viele = _runden_touren()
    viele["touren"] = viele["touren"] + [
        dict(t, tour_id=t["tour_id"] + 100, fahrer=f"Fahrer {9 + i}",
             vehicle_name=f"Extra {i}")
        for i, t in enumerate(viele["touren"])]
    zeit.setze_loesung(viele, None,
                       fahrer={t["vehicle_name"]: t["fahrer"] for t in viele["touren"]},
                       fristen=[R1_FRIST, R2_FRIST])
    gross = zeit.sizeHint().height()
    check(gross > klein,
          f"mehr Fahrer ⇒ die Zeitleiste wünscht sich mehr Höhe ({klein} → {gross} px)")
    check(zeit.minimumHeight() == zl.MIN_HOEHE,
          f"…fordert aber nur ihre Untergrenze ({zeit.minimumHeight()} px)")
    check(zl.ZEILE_H >= 30, f"eine Fahrerzeile ist hoch genug für zwei Töne (ZEILE_H={zl.ZEILE_H})")

    # Aufräumen: Die folgenden Prüfungen lesen dieselbe tours.json. Ohne das Zurückschreiben
    # sähe pruefe_auswertung() die vier Runden-Touren von hier und meldete einen Fehler, der
    # keiner ist – ein Test, der einen anderen Test umbringt, ist schlimmer als kein Test.
    (output / "tours.json").write_text(json.dumps(_beispiel_touren()), encoding="utf-8")
    fenster._lade_routen(still=True)


def _zieh_touren() -> dict:
    """Drei Fahrer – damit ein Drop überhaupt ERLAUBT sein kann.

    Fahrer 1 fährt R1 + R2, Fahrer 2 nur R1 (in R2 also frei), Fahrer 3 nur R1.
    Anders als _runden_touren() trägt jede Tour ein `fahrer_idx` – das braucht das Ziehen,
    und die echte tours.json hat es auch.
    """
    def tour(tid, fidx, runde, start, heim):
        s0 = R1_START if runde == 1 else R2_START
        # Wagennamen, die es in daten/fahrzeuge.csv NICHT gibt: Sonst überschreibt die CSV die
        # Fahrernamen der Lösung (_fahrer_zuordnung: {**aus_loesung, **aus_csv}) und die
        # Gantt-Zeile heißt anders als die Tour.
        return {"tour_id": tid, "vehicle_name": f"Testwagen {chr(65 + fidx)}",
                "fahrer": f"Fahrer {fidx + 1}", "fahrer_idx": fidx, "runde": runde,
                "farbe": "#3cb44b", "distanz_m": 42000,
                "start_sek": start, "ende_sek": heim,
                "anker": {"typ": "abfahrt", "zeit_sek": s0, "quelle": "standard"},
                "stopps": [
                    {"seq": 0, "stop_typ": "depot", "name": "Depot", "adresse": "Depot",
                     "lat": 52.52, "lon": 13.405, "ankunft_sek": start, "abfahrt_sek": start},
                    {"seq": 1, "stop_typ": "kunde", "name": f"Kunde {tid}",
                     "adresse": "Teststraße 1", "lat": 52.52, "lon": 13.405,
                     "ankunft_sek": (start + heim) // 2, "abfahrt_sek": (start + heim) // 2,
                     "runde": runde,
                     "zf_von_sek": s0,
                     "zf_bis_sek": R1_FRIST if runde == 1 else R2_FRIST},
                    {"seq": 2, "stop_typ": "depot", "name": "Depot", "adresse": "Depot",
                     "lat": 52.52, "lon": 13.405, "ankunft_sek": heim, "abfahrt_sek": heim},
                ]}

    return {
        "meta": {"nicht_zugeordnet": [],
                 "runden_starts_sek": [R1_START, R2_START],
                 "runden_fristen_sek": [R1_FRIST, R2_FRIST],
                 "wechselzeit_sek": 900, "arbeitszeit_sek": 10 * 3600,
                 "fahrer_anzahl": 3, "schichtplan_befunde": []},
        "touren": [
            tour(1, 0, 1, R1_START, 8 * 3600 + 3000),          # Fahrer 1, R1
            tour(3, 0, 2, R2_START, 11 * 3600),                # Fahrer 1, R2
            tour(2, 1, 1, R1_START, 8 * 3600 + 1800),          # Fahrer 2, R1  (R2 frei!)
            tour(5, 2, 1, R1_START, 8 * 3600 + 1200),          # Fahrer 3, R1
        ],
    }


def pruefe_gantt_ziehen(app, fenster, output: Path) -> None:
    """Einen Tourblock auf die Zeile eines anderen Fahrers ziehen.

    Toms Geste: „Fahrer 7 könnte die Runde 4 von Fahrer 2 machen." Bis zum 13.07.2026 war
    der Gantt ein reines Anzeige-Widget – kein setAcceptDrops, kein ItemIsMovable, nirgends.
    Hier werden ECHTE Qt-Mausereignisse an den Viewport geschickt; ein Test, der nur die
    Signale von Hand feuert, prüft nur sich selbst.
    """
    print("\n--- Gantt: Tourblock auf eine andere Fahrerzeile ziehen ---")
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    (output / "tours.json").write_text(json.dumps(_zieh_touren()), encoding="utf-8")
    fenster._lade_routen(still=True)
    zeit = fenster.zeitleiste
    app.processEvents()

    check(fenster.chk_nach_fahrer.isChecked(), "nach Fahrer gruppiert (Voraussetzung)")
    check(len(zeit._zeilen_box) == 3, f"drei Fahrerzeilen ({len(zeit._zeilen_box)})")
    check(hasattr(fenster, "_gantt_tour_umgehaengt"),
          "das Hauptfenster hat einen Empfänger für den Drop")

    # Der Empfänger würde speichern und eventuell einen modalen Dialog zeigen – im Test
    # fangen wir das Signal selbst ab.
    zeit.tour_umgehaengt.disconnect()
    zeit.umhaengen_abgelehnt.disconnect()
    gefangen, abgelehnt = [], []
    zeit.tour_umgehaengt.connect(lambda *a: gefangen.append(a))
    zeit.umhaengen_abgelehnt.connect(lambda *a: abgelehnt.append(a))

    def zeile_y(fahrer_name):
        for oben, unten, label, _t in zeit._zeilen_box:
            if label.startswith(fahrer_name):
                return (oben + unten) / 2
        return None

    def block_mitte(tour_id):
        for item in zeit.szene.items():
            if item.data(0) == tour_id and hasattr(item, "rect"):
                r = item.rect()
                return QPointF(r.center().x(), r.center().y())
        return None

    def ziehe(tour_id, ziel_fahrer):
        von = block_mitte(tour_id)
        y = zeile_y(ziel_fahrer)
        assert von is not None and y is not None, f"Tour {tour_id} / {ziel_fahrer} nicht gefunden"
        nach = QPointF(von.x(), y)
        vp = zeit.ansicht.viewport()
        p_von = QPointF(zeit.ansicht.mapFromScene(von))
        p_nach = QPointF(zeit.ansicht.mapFromScene(nach))
        for typ, pos, knopf in ((QEvent.Type.MouseButtonPress, p_von, Qt.MouseButton.LeftButton),
                                (QEvent.Type.MouseMove, p_nach, Qt.MouseButton.NoButton),
                                (QEvent.Type.MouseButtonRelease, p_nach,
                                 Qt.MouseButton.LeftButton)):
            ev = QMouseEvent(typ, pos, vp.mapToGlobal(pos.toPoint()).toPointF()
                             if hasattr(vp.mapToGlobal(pos.toPoint()), "toPointF")
                             else QPointF(vp.mapToGlobal(pos.toPoint())),
                             knopf, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            app.sendEvent(vp, ev)
        app.processEvents()      # das Signal kommt per QTimer.singleShot(0)

    # 1. ERLAUBT: Tour 3 (Fahrer 1, Runde 2) auf Fahrer 2 – der ist in Runde 2 frei.
    ziehe(3, "Fahrer 2")
    check(len(gefangen) == 1,
          f"das Ziehen auf einen freien Fahrer meldet den Wechsel ({len(gefangen)} Signale)")
    if gefangen:
        tid, idx, name = gefangen[0]
        check((tid, idx, name) == (3, 1, "Fahrer 2"),
              f"…mit Tour, Fahrer-Index und Name (bekam {gefangen[0]})")
    check(not abgelehnt, "…und ohne Ablehnung")

    # 2. ABGELEHNT: Tour 1 (Fahrer 1, Runde 1) auf Fahrer 3 – der fährt zur selben Zeit.
    gefangen.clear()
    ziehe(1, "Fahrer 3")
    check(not gefangen, "eine Überschneidung wird NICHT umgehängt")
    check(len(abgelehnt) == 1 and "zwei Orten" in abgelehnt[0][1],
          f"…und dem Planer BEGRÜNDET (bekam {abgelehnt})")

    # 3. Ein reiner Klick (ohne Bewegung) hängt nichts um – er wählt nur aus.
    gefangen.clear()
    abgelehnt.clear()
    vp = zeit.ansicht.viewport()
    mitte = block_mitte(1)
    p = QPointF(zeit.ansicht.mapFromScene(mitte))
    for typ in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        app.sendEvent(vp, QMouseEvent(typ, p, QPointF(vp.mapToGlobal(p.toPoint())),
                                      Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                      Qt.KeyboardModifier.NoModifier))
    app.processEvents()
    check(not gefangen and not abgelehnt,
          "ein Klick ohne Ziehen hängt nichts um (sonst wäre jede Auswahl eine Umplanung)")

    # Aufräumen – die folgenden Prüfungen lesen dieselbe tours.json.
    (output / "tours.json").write_text(json.dumps(_beispiel_touren()), encoding="utf-8")
    fenster._lade_routen(still=True)


def pruefe_zeitachse_ueberlappt_nicht(app, fenster, output: Path) -> None:
    """Die Zeitachse darf NIE über die Ansicht darunter ragen.

    ECHTER VORFALL (14.07.2026, vom Nutzer gemeldet): Die LEGENDE stand quer über der
    Tourenliste. Ursache: Die Zeitachse FORDERTE ihre volle Höhe (bei 12 Fahrern 501 px) als
    `setMinimumHeight`. Die Ansicht darunter (Tourenliste + Karte) fordert selbst gut 330, und
    der Splitter ist nur rund 790 hoch. 830 passen nicht in 790 – Qt verletzt dann eine der
    Vorgaben, und die letzten 40 px der Zeitachse lagen über den Reitern.

    Ein Widget, das mehr FORDERT, als das Fenster hergibt, zerstört das Layout um sich herum.
    Die Zeitachse fordert deshalb nur MIN_HOEHE und WÜNSCHT sich den Rest (`sizeHint`); ist
    kein Platz, scrollt sie. Unangenehm, aber ehrlich.
    """
    print("\n--- Die Zeitachse ragt nicht über die Liste darunter ---")
    (output / "tours.json").write_text(json.dumps(_zieh_touren()), encoding="utf-8")
    fenster._lade_routen(still=True)
    for _ in range(8):
        app.processEvents()

    z = fenster.zeitleiste
    import zeitleiste as zl
    check(z.minimumHeight() == zl.MIN_HOEHE,
          f"die Zeitachse FORDERT nur ihre Mindesthöhe ({z.minimumHeight()} = MIN_HOEHE), "
          f"nicht die volle ({z.noetige_hoehe()})")
    check(z.sizeHint().height() == z.noetige_hoehe(),
          "…und WÜNSCHT sich die volle über den sizeHint")

    for hoehe in (1200, 1000, 800, 700):
        fenster.resize(1700, hoehe)
        for _ in range(8):
            app.processEvents()
        groessen = fenster.splitter_planung.sizes()
        ueber = z.height() - groessen[0]
        check(ueber <= 0,
              f"Fenster {hoehe} px: keine Überlappung (Zeitachse {z.height()} px in "
              f"{groessen[0]} px Splitterfeld → {ueber:+d})")

    fenster.resize(1700, 1000)
    for _ in range(4):
        app.processEvents()
    (output / "tours.json").write_text(json.dumps(_beispiel_touren()), encoding="utf-8")
    fenster._lade_routen(still=True)


def pruefe_karte(app, fenster) -> None:
    print("\n--- Karte im Fenster: Kacheln dürfen geladen werden ---")
    if fenster.karte_view is None:
        print("  ! QtWebEngine nicht vorhanden – Kartenteil übersprungen.")
        return

    from PySide6.QtWebEngineCore import QWebEngineSettings
    einst = fenster.karte_view.settings()
    check(einst.testAttribute(
        QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls),
        "LocalContentCanAccessRemoteUrls ist an (sonst bleibt die Karte grau)")

    # End-to-End: die echte karte.html laden und zählen, wie viele Kacheln WIRKLICH ankommen.
    # Ohne Netz oder ohne vorherigen Lauf sagt der Test nichts – dann überspringen.
    echte_karte = _REPO / "output" / "karte.html"
    if not echte_karte.exists():
        print("  ! output/karte.html fehlt (erst „Berechnen“) – Kachel-Test übersprungen.")
        return

    # Leaflet legt nur Kacheln an, wenn der Container eine Größe hat: Bereich aufschlagen
    # und dem Fenster eine echte Fläche geben, sonst misst der Test 0 von 0.
    fenster.resize(1400, 900)
    fenster.zeige_bereich("planung")
    app.processEvents()

    # Als JSON-String zurückgeben: ein rohes JS-Objekt kommt über runJavaScript nicht
    # zuverlässig als dict an (leer) – der String schon.
    js = """(() => {
        const t = Array.from(document.querySelectorAll('img.leaflet-tile'));
        return JSON.stringify(
            {gesamt: t.length, geladen: t.filter(i => i.naturalWidth > 0).length});
    })()"""

    fertig: list = []
    fenster.karte_view.loadFinished.connect(fertig.append)
    fenster.karte_view.load(QUrl.fromLocalFile(str(echte_karte)))
    warte(app, lambda: bool(fertig), 20)
    # Die Kacheln kommen erst NACH loadFinished übers Netz – warten, bis alle da sind.
    def alle_da():
        e = js_lesen(app, fenster.karte_view, js, 5)
        return bool(e.get("gesamt")) and e["geladen"] == e["gesamt"]

    warte(app, alle_da, 15)
    ergebnis = js_lesen(app, fenster.karte_view, js)

    gesamt, geladen = ergebnis.get("gesamt", 0), ergebnis.get("geladen", 0)
    if gesamt == 0:
        print("  ! keine Kacheln im DOM (kein Netz?) – Kachel-Test übersprungen.")
        return
    check(geladen == gesamt,
          f"alle Kacheln geladen ({geladen} von {gesamt})")


def pruefe_teilfenster_bleiben(app, fenster) -> None:
    """Ein Teilfenster, das man einmal weggeschoben hat, muss zurückkommen (14.07.2026).

    Toms Meldung: „wenn ich unten die Details einmal aus dem Fenster verschoben habe,
    lässt er sich nicht mehr anzeigen. das gilt mit allen teilfenstern.“

    Qt lässt einen Splitter seine Kinder per Default auf 0 schieben – ein kollabiertes Pane
    ignoriert dann sogar seinen `minimumSizeHint`, und der 4-px-Griff klebt bündig an der
    Fensterkante. Der Knopf, mit dem man den Details-Bereich wieder einblendet, liegt IN
    diesem Bereich: einmal weg, in dieser Sitzung nicht mehr erreichbar.

    Gemessen vor dem Fix: alle vier Splitter meldeten collapsible=True, und setSizes([1e6, 0])
    ergab sizes=[938, 0] bei minimumSizeHint=30.
    """
    from PySide6.QtWidgets import QSplitter
    print("\n--- Teilfenster: lassen sie sich aus dem Fenster schieben? ---")
    splitter = fenster.findChildren(QSplitter)
    check(bool(splitter), f"Splitter gefunden ({len(splitter)})")

    for s in splitter:
        s.setSizes([10 ** 6, 0])      # den Griff ganz an den Rand ziehen
    app.processEvents()

    kollabiert = [s for s in splitter if 0 in s.sizes()]
    check(not kollabiert,
          f"kein Teilfenster auf 0 geschoben ({len(kollabiert)} von {len(splitter)} weg)")
    check(all(not s.childrenCollapsible() for s in splitter),
          "childrenCollapsible ist überall aus")
    check(all(s.handleWidth() >= 6 for s in splitter),
          "der Griff ist breit genug zum Treffen (>= 6 px)")


def pruefe_spaet_heim_wird_gezaehlt(app, fenster, output: Path) -> None:
    """Rote Dreiecke im Gantt und „0 Probleme“ daneben – das darf es nicht geben (14.07.2026).

    Toms Meldung: „es werden keine Probleme angezeigt obwohl im Gantt rote dreiecke sind.“

    Die Dreiecke hängen an `tour.spaet_heim` (der Wagen kommt nach dem nächsten Rundenstart
    heim und startet die Folgetour später). Die Problemzahl speiste sich dagegen NUR aus
    `editor.pruefe()` + `meta.schichtplan_befunde` – und beide melden das zu Recht nicht, denn
    eine gebrochene Zusage ist es nicht. Beide Aussagen waren für sich richtig. Nebeneinander
    waren sie eine Lüge.

    Der Test prüft BEIDES: dass die Zahl sie mitzählt UND dass die Unterzeile Regelbruch von
    Preis trennt – sonst wäre die neue Zahl genauso unbrauchbar wie die alte.
    """
    print("\n--- Spät heim: rote Dreiecke müssen in der Problemzahl auftauchen ---")
    sol = json.loads((output / "tours.json").read_text())
    for t in sol["touren"]:
        t["spaet_heim"] = False
    sol["touren"][0]["spaet_heim"] = True
    (output / "tours.json").write_text(json.dumps(sol))
    fenster._lade_routen(still=True)
    fenster._lade_dashboard(still=True)   # die Kennzahlen über dem Gantt hängen hier dran
    app.processEvents()

    zahl = fenster._kpi["probleme"].text()
    unten = fenster._kpi_unter["probleme"].text()
    check(zahl.isdigit() and int(zahl) >= 1,
          f"ein spät heimkehrender Wagen zählt als Problem (Zahl: {zahl})")
    check("spät heim" in unten,
          f"die Unterzeile benennt ihn: „{unten[:70]}“")
    check("keine Verletzungen" not in unten,
          "und behauptet NICHT „keine Verletzungen“, während ein Dreieck im Gantt steht")
    check("gebrochene Zusagen" in unten,
          "Regelbruch und Preis sind auseinandergehalten (die Zahl lügt nicht selbst)")


def pruefe_karte_in_den_browser(app, fenster) -> None:
    """Was in der Vorschau liegt, muss auch groß aufgehen können (14.07.2026).

    Toms Meldung: „wo kann ich alle routen für einen Fahrer auf der Karte sehen? … das
    vorschaufenster ist zwar gut aber bei mir auf dem laptop zu klein. aber die Karte will ich
    nach wie vor seperat öffnen können.“

    Die Vorschau KONNTE das längst (Fahrer anwählen → alle seine Touren). Nach außen führte
    aber nur „Karte (alle Touren)“ oder „Karte nur für Tour N“ – die Auswahl-Karte, die auf der
    Platte lag, öffnete kein einziger Code-Pfad. Es fehlte das Gedächtnis, WELCHE Karte gerade
    zu sehen ist.
    """
    print("\n--- Karte: die gezeigte Ansicht muss in den Browser können ---")
    if fenster.karte_view is None:
        print("  ! QtWebEngine nicht vorhanden – übersprungen.")
        return
    check(hasattr(fenster, "btn_karte_browser"), "es gibt einen Knopf dafür")
    check(hasattr(fenster, "karte_aktuell"),
          "die App hat ein Gedächtnis dafür, welche Karte gerade zu sehen ist")

    # Der Kern: eine Auswahl anzeigen → die gemerkte Karte muss MITZIEHEN, sonst öffnet der
    # Knopf etwas anderes, als der Planer vor sich sieht.
    # (Hier steht sie noch auf None: Der Testordner hat keine karte.html – die entsteht erst
    #  im Docker-Lauf. Genau dafür fällt `_karte_im_browser` auf output/karte.html zurück.)
    vorher = fenster.karte_aktuell
    ids = [t["tour_id"] for t in (fenster._geladene_loesung() or {}).get("touren", [])[:2]]
    if len(ids) >= 2:
        fenster._zeige_touren_auf_karte(ids)
        app.processEvents()
        check(fenster.karte_aktuell != vorher and "auswahl" in str(fenster.karte_aktuell),
              f"nach einer Mehrfachauswahl zeigt sie auf die Auswahl-Karte "
              f"({Path(str(fenster.karte_aktuell)).name})")
        check(fenster.lbl_karte_stand.text().endswith("gewählte Touren"),
              "und die Beschriftung sagt dasselbe wie der Knopf tut")


def pruefe_auswertung(app, fenster, output: Path) -> None:
    """Die Auswertung gehört ins Fenster (13.07.2026) – vorher gab es sie NUR im Browser.

    Und sie muss lesbar sein: Die SVG-Diagramme skalieren mit ihrer Karte, also skaliert
    auch die Schrift. Bei drei Karten nebeneinander wurde aus font-size 11 eine gemessene
    Größe von 6 px, während die Tabelle darunter mit 13 px stand. Der Test misst die
    EFFEKTIVE Größe im Browser (nominal × Skalierung), nicht den Wert im Markup – nur die
    zählt für das Auge."""
    print("\n--- Auswertung im Fenster, Diagrammschrift so groß wie die Tabelle ---")
    check("auswertung" in fenster.BEREICHE,
          "die Seitenspalte hat einen Bereich „Auswertung“")
    if getattr(fenster, "auswertung_view", None) is None:
        print("  ! QtWebEngine nicht vorhanden – Rest übersprungen.")
        return

    # tours.json liegt aus pruefe_tourenliste() bereits im temporären output/.
    fenster.resize(1500, 950)
    fenster.zeige_bereich("auswertung")     # baut die Seite aus tours.json und lädt sie
    app.processEvents()
    # ZWEI HÄUTE, EIN INHALT: Im Fenster trägt die Auswertung die Farben der App
    # (auswertung_fenster.html), als Export ihr eigenständiges Schema (dashboard.html).
    # Sonst säße im Fenster ein heller Karton in einer dunklen App – oder der Export käme
    # in App-Farben beim Empfänger an.
    check((output / "auswertung_fenster.html").exists(),
          "beim Betreten wird die Auswertung aus der aktuellen tours.json neu gebaut")

    js = """(() => {
        const diag = [];
        document.querySelectorAll('.charts .card svg').forEach(svg => {
            const vb = svg.viewBox.baseVal.width;
            const w = svg.getBoundingClientRect().width;
            const t = svg.querySelector('text[font-size]');
            const fs = t ? parseFloat(getComputedStyle(t).fontSize) : 0;
            diag.push(Math.round(fs * w / vb * 10) / 10);
        });
        const td = document.querySelector('table td');
        return JSON.stringify({
            diagramme: diag,
            tabelle: td ? parseFloat(getComputedStyle(td).fontSize) : 0,
            touren: document.querySelectorAll('table tbody tr').length,
        });
    })()"""

    warte(app, lambda: bool(js_lesen(app, fenster.auswertung_view, js, 3).get("touren")), 20)
    ergebnis = js_lesen(app, fenster.auswertung_view, js)

    check(ergebnis.get("touren", 0) == 2,
          f"die Auswertung zeigt beide Touren aus der tours.json "
          f"(sind {ergebnis.get('touren', 0)})")
    diagramme = ergebnis.get("diagramme") or []
    tabelle = ergebnis.get("tabelle", 0)
    check(len(diagramme) == 4, f"alle vier Diagramme gerendert (sind {len(diagramme)})")
    check(bool(diagramme) and min(diagramme) >= tabelle - 1,
          f"Diagrammschrift ist so groß wie die Tabelle ({diagramme} px vs. {tabelle} px)")


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    tmp = Path(tempfile.mkdtemp(prefix="ot_planung_"))
    try:
        shutil.copytree(_REPO / "daten", tmp / "daten")
        (tmp / "output").mkdir()

        fenster = app_gui.Hauptfenster()
        fenster.daten_dir = tmp / "daten"
        fenster.output_dir = tmp / "output"
        fenster.env_pfad = tmp / ".env"
        fenster.show()
        app.processEvents()

        pruefe_tourenliste(fenster, tmp / "output")
        pruefe_zeitleiste(app, fenster, tmp / "output")
        pruefe_gantt_ziehen(app, fenster, tmp / "output")
        pruefe_zeitachse_ueberlappt_nicht(app, fenster, tmp / "output")
        pruefe_karte_in_den_browser(app, fenster)
        pruefe_karte(app, fenster)
        pruefe_auswertung(app, fenster, tmp / "output")
        # Die letzten beiden ändern den Zustand (tours.json bzw. die Splitter-Größen) –
        # deshalb ganz zum Schluss, damit sie den anderen Prüfungen nicht den Boden wegziehen.
        pruefe_spaet_heim_wird_gezaehlt(app, fenster, tmp / "output")
        pruefe_teilfenster_bleiben(app, fenster)

        # Sauber abbauen, BEVOR der Temp-Ordner fällt: Die beiden QWebEngineViews halten
        # Seiten aus tmp/output. Werden sie erst beim Interpreter-Exit abgeräumt – nachdem
        # rmtree die Dateien weggezogen hat –, endet der Testlauf mit einem Speicherauszug
        # (das Ergebnis stimmt, aber der Exit-Code lügt).
        for view in (fenster.karte_view, getattr(fenster, "auswertung_view", None)):
            if view is not None:
                view.setHtml("")
        app.processEvents()
        fenster.close()
        app.processEvents()

        print()
        if _fehler:
            print(f"FEHLGESCHLAGEN ({len(_fehler)}):")
            for f in _fehler:
                print("  - " + f)
            return 1
        print("ALLES GRÜN")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
