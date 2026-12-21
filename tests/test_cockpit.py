#!/usr/bin/env python3
"""Das Parameter-Cockpit (Bereich „Zusagen“, 13.07.2026).

Der Betriebsleiter will keinen Knopf mit einer Zahl – er will durchspielen, was seine Zusagen
kosten. Dieser Test hält die Eigenschaften fest, ohne die das Cockpit ein hübsches Formular
wäre:

1. VOLLSTÄNDIGKEIT DER KETTE. Jeder verhandelbare Wert (VERHANDELBAR) muss
   a) in ENV_SCHLUESSEL stehen – sonst wird er beim Speichern NICHT in die .env geschrieben
      und der Container rechnet mit dem alten Wert weiter,
   b) von ``_sammle_werte`` geliefert werden – sonst wirft ``_speichere_env`` einen KeyError,
   c) in ``common.stand.ENV_ROUTE`` stehen – sonst bleibt das Ergebnis nach einer Änderung
      als „aktuell“ stehen, und der Leiter verhandelt mit den Zahlen der ALTEN Zusage.
   Genau (c) ist der Fehler, der in diesem Projekt schon einmal passiert ist (erfundene
   Schlüsselnamen in stand.py: Wer die Haltezeit änderte, bekam kein „veraltet“).

2. WIDERSPRÜCHE SOFORT. Eine Frist vor ihrer Abfahrt und überlappende Rundenfenster müssen
   BEIM TIPPEN auffallen, nicht nach sieben Minuten Solverlauf.

3. KEINE ERFUNDENEN ZAHLEN. Ohne Vergleichslauf sagt die Seite über die Folgen des Schalters
   nichts Zahlenmäßiges. Zahlen kommen ausschließlich aus dem Vergleichslauf
   (scripts/vergleiche_modi.py → output/varianten.json) bzw. aus tours.json.

4. DER PARSER. Die Textausgabe von scripts/vergleiche_modi.py wird gelesen wie sie ist –
   inklusive Tagesende aus den Detailzeilen.

5. DIE ENTSCHEIDUNGSLISTE („Verbesserungen suchen“, scripts/verbesserungen.py →
   output/verbesserungen.json). Sie ist die wichtigste Tabelle der Anwendung: Was könnte der Betrieb
   ändern, was bringt es, was kostet es, welche Frage muss dafür beantwortet werden? Geprüft
   wird, dass der Knopf das richtige Skript startet, dass die JSON gelesen und nach Wirkung
   GERANKT wird (die GUI verlässt sich nicht auf die Reihenfolge einer fremden Datei), dass
   „was nichts bringt“ nicht verschwiegen wird, dass der leere Zustand ERKLÄRT statt zu
   schweigen – und dass ein seither verstellter Parameter die Liste sichtbar als VERALTET
   markiert (sonst verhandelt der Leiter mit Zahlen zu einer anderen Frage).

Läuft offscreen auf einer KOPIE der Stammdaten; daten/ und .env werden nicht angefasst.

    python3 tests/test_cockpit.py
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "gui"))

from PySide6.QtCore import QTime                      # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox   # noqa: E402

import app_gui                                          # noqa: E402
from common import stand                               # noqa: E402

_fehler: list[str] = []


def check(bedingung, name: str) -> None:
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


# Eine Ausgabe von scripts/vergleiche_modi.py, Zeichen für Zeichen im Format des Skripts
# (Kopfzeile, Tabelle, Detailblöcke). Ändert das Skript sein Format, wird dieser Test rot –
# und nicht erst der Leiter, der vor einer leeren Tabelle sitzt.
BEISPIEL_AUSGABE = f"""
{'':12} {'Fahrer':>7} {'Touren':>7} {'km':>7} {'offen':>6}  Bemerkung
{'─' * 92}
{'rueckkehr':12} {14:>7} {20:>7} {3441:>7.0f} {2:>6}  ⚠ 2 Belieferungen nicht zugesagt-machbar   (131 s)
{'weich':12} {12:>7} {18:>7} {3237:>7.0f} {0:>6}  3 Wagen kommen spät heim   (128 s)
{'geliefert':12} {13:>7} {19:>7} {3177:>7.0f} {0:>6}  sauber   (125 s)

{'═' * 92}
MODUS „weich“
{'═' * 92}
  Runde 1 (bis 09:15 beim Kunden):
    Fahrer 3  los 06:30  letzte Lieferung 09:07  heim 09:41   47 Kunden    416 km   ← spät heim
    Fahrer 4  los 06:30  letzte Lieferung 16:44  heim 17:12   12 Kunden     88 km

MODUS „geliefert“
  Runde 4 (bis 16:30 beim Kunden):
    Fahrer 1  los 15:00  letzte Lieferung 16:22  heim 16:58    6 Kunden     70 km
"""


def pruefe_parser() -> None:
    print("\n--- Die Ausgabe des Vergleichsskripts lesen ---")
    daten = app_gui._parse_varianten(BEISPIEL_AUSGABE)
    check(len(daten) == 3, f"drei Varianten gelesen (sind {len(daten)})")
    nach_modus = {v["modus"]: v for v in daten}
    check(nach_modus["rueckkehr"]["fahrer"] == 14 and nach_modus["weich"]["fahrer"] == 12,
          "Fahrerzahl je Variante")
    check(nach_modus["rueckkehr"]["offen"] == 2 and nach_modus["weich"]["offen"] == 0,
          "nicht machbare Zusagen")
    check(nach_modus["geliefert"]["km"] == 3177, "Kilometer")
    # Das Tagesende steht NUR in den Detailzeilen – es ist die Zahl, die der Leiter gegen
    # die Fahrerzahl abwägt („wann steht der letzte Wagen im Hof?“).
    check(nach_modus["weich"]["tagesende_sek"] == 17 * 3600 + 12 * 60,
          f"Tagesende aus den Detailzeilen (ist {nach_modus['weich']['tagesende_sek']})")
    check(nach_modus["rueckkehr"]["tagesende_sek"] is None,
          "ohne Detailblock kein geratenes Tagesende")
    check(app_gui._parse_varianten("Docker-Müll ohne Tabelle") == [],
          "unlesbare Ausgabe ⇒ leere Liste (keine erfundenen Zahlen)")


def pruefe_kette(fenster) -> None:
    print("\n--- Jeder verhandelbare Wert kommt an: .env, Solver, „veraltet“ ---")
    werte = fenster._sammle_werte()
    fehlt_env = [k for k in app_gui.VERHANDELBAR if k not in app_gui.ENV_SCHLUESSEL]
    check(not fehlt_env, f"alle in ENV_SCHLUESSEL (fehlen: {fehlt_env})")
    fehlt_sammle = [k for k in app_gui.ENV_SCHLUESSEL if k not in werte]
    check(not fehlt_sammle,
          f"_sammle_werte liefert jeden ENV_SCHLUESSEL (fehlen: {fehlt_sammle})")
    fehlt_route = [k for k in app_gui.VERHANDELBAR if k not in stand.ENV_ROUTE]
    check(not fehlt_route,
          f"jeder macht das Ergebnis veraltet – common.stand.ENV_ROUTE (fehlen: {fehlt_route})")

    check(werte["RUECKKEHR_MODUS"] in app_gui.MODI,
          f"Rückkehr-Modus als .env-Wert ({werte['RUECKKEHR_MODUS']})")
    check(werte["PRIO_ANTEIL"] == "0.60",
          f"Prio-Anteil als Bruch, nicht als Prozent ({werte['PRIO_ANTEIL']})")

    # Schreiben und wieder einlesen: Der Wert muss die .env überleben.
    fenster.radio_modus["rueckkehr"].setChecked(True)
    fenster.felder_frist[0].setTime(QTime(9, 45))
    fenster.spin_prio_anteil.setValue(75)
    check(fenster._speichere_env(still=True), ".env geschrieben")
    frisch = app_gui._lade_env_datei(fenster.env_pfad)
    check(frisch.get("RUECKKEHR_MODUS") == "rueckkehr"
          and frisch.get("RUNDE_1_FRIST") == "09:45"
          and frisch.get("PRIO_ANTEIL") == "0.75",
          f"Modus/Frist/Prio stehen in der .env ({frisch.get('RUECKKEHR_MODUS')}, "
          f"{frisch.get('RUNDE_1_FRIST')}, {frisch.get('PRIO_ANTEIL')})")

    fenster._lade_werte()
    check(fenster.radio_modus["rueckkehr"].isChecked()
          and fenster.felder_frist[0].time().toString("HH:mm") == "09:45"
          and fenster.spin_prio_anteil.value() == 75,
          "und werden beim Neuladen wieder angezeigt")


def pruefe_start_ist_sauber(app, env_pfad: Path) -> None:
    """Das Vorbelegen ist keine Änderung – und darf nichts schreiben.

    ``setChecked``/``setCurrentIndex`` in ``_lade_werte`` feuern ``toggled`` bzw.
    ``currentIndexChanged``. Wären Modus-Radio und Prio-Combo (wie zuerst gebaut) schon im
    Bauteil verdrahtet, hätte der erste Bereichswechsel die .env geschrieben, ohne dass
    jemand etwas angefasst hat – ein stiller Schreibzugriff auf eine Datei, die auch
    docker-compose liest. Deshalb werden sie erst in ``_verdrahte_autosave`` verbunden."""
    print("\n--- Der Start ist sauber (schreibt nichts) ---")
    inhalt = env_pfad.read_bytes() if env_pfad.exists() else None

    frisch = app_gui.Hauptfenster()
    frisch.daten_dir = app_gui.DATEN_DIR
    frisch.output_dir = app_gui.OUTPUT_DIR
    frisch.env_pfad = env_pfad
    app.processEvents()
    check(not frisch._dirty_env,
          "nach dem Start ist die .env nicht als „geändert“ markiert")
    frisch.zeige_bereich("cockpit")          # Bereichswechsel = Speicherzeitpunkt
    frisch.zeige_bereich("ueberblick")
    app.processEvents()
    jetzt = env_pfad.read_bytes() if env_pfad.exists() else None
    check(jetzt == inhalt, "Bereichswechsel ohne Zutun schreibt die .env NICHT")

    # Eine echte Änderung muss aber sofort ankommen (sonst speichert niemand mehr).
    frisch.radio_modus["geliefert"].setChecked(True)
    check(frisch._dirty_env, "ein Klick auf den Schalter gilt als Änderung")
    frisch._dirty_env = False
    frisch.combo_prio_quelle.setCurrentIndex(
        (frisch.combo_prio_quelle.currentIndex() + 1) % frisch.combo_prio_quelle.count())
    check(frisch._dirty_env, "eine andere Prio-Quelle gilt als Änderung")
    frisch._dirty_env = False
    frisch.close()


def pruefe_widersprueche(app, fenster) -> None:
    print("\n--- Widersprüche fallen beim Tippen auf, nicht nach 7 Minuten ---")
    # DIE ARBEITSZEIT GEHÖRT ZUM FALL, NICHT IN DIE .env.
    #
    # Der Feierabend steht in keinem Feld – er FOLGT aus „Abfahrt Runde 1 + Arbeitszeit"
    # (Problem.tagesende()). Dieser Test setzte die Arbeitszeit nie und übernahm still, was
    # gerade in der .env stand; mit 12 h war er grün, mit 8 h wäre er rot gewesen – ohne dass
    # sich eine Zeile Code geändert hätte. Genau in diese Lücke fiel am 14.07.2026 der Lauf:
    # Tagesstart auf 06:00 gezogen, Feierabend damit 16:00, Runde 4 aber bis 16:30 zugesagt.
    # Sieben Minuten Rechenzeit, dann ein Abbruch mit Fehlercode.
    fenster.spin_arbeitszeit.setValue(12.0)          # Feierabend 18:30 – deckt alle Runden
    for i, (start, frist) in enumerate(
            ((QTime(6, 30), QTime(9, 15)), (QTime(9, 30), QTime(11, 30)),
             (QTime(11, 45), QTime(14, 45)), (QTime(15, 0), QTime(16, 30)))):
        fenster.felder_runde[i].setTime(start)
        fenster.felder_frist[i].setTime(frist)
    app.processEvents()
    # Die Zeile darf einen HINWEIS tragen („der Tag ist länger als ein Fahrertag“) – aber
    # keinen Widerspruch (⚠). Beides in einem Label, unterschieden durch die Marke.
    check("⚠" not in fenster.lbl_runden_warnung.text(),
          f"saubere Zeiten ⇒ kein Widerspruch ({fenster.lbl_runden_warnung.text()[:60]})")
    check("2:45" in fenster.lbl_runde_fenster[0].text(),
          f"Fensterdauer steht da ({fenster.lbl_runde_fenster[0].text()})")

    fenster.felder_frist[1].setTime(QTime(12, 15))     # hinter den Start von Runde 3
    app.processEvents()
    check("statt" in fenster.lbl_runde_fenster[1].text(),
          f"„2:45 h statt 2:00 h“ ({fenster.lbl_runde_fenster[1].text()})")
    check(not fenster.lbl_runden_warnung.isHidden()
          and "überlappen" in fenster.lbl_runden_warnung.text(),
          "überlappende Fenster werden gemeldet")

    fenster.felder_frist[1].setTime(QTime(9, 0))       # Zusage vor der Abfahrt
    app.processEvents()
    check("kann kein Fahrer halten" in fenster.lbl_runden_warnung.text(),
          "Frist vor Abfahrt wird gemeldet")

    fenster.felder_runde[2].setTime(QTime(8, 0))       # Runde 3 vor Runde 2
    app.processEvents()
    check("vertauscht" in fenster.lbl_runden_warnung.text(),
          "vertauschte Runden werden gemeldet")

    fenster.felder_frist[1].setTime(QTime(11, 30))
    fenster.felder_runde[2].setTime(QTime(11, 45))
    app.processEvents()
    check("⚠" not in fenster.lbl_runden_warnung.text(),
          "zurückgestellt ⇒ Widerspruch verschwindet")

    # DER WIDERSPRUCH, DER AM 14.07.2026 SIEBEN MINUTEN UND EINEN ABBRUCH KOSTETE.
    #
    # Der Feierabend hängt am Start der ERSTEN Runde. Wer den Tag früher beginnt, beendet ihn
    # früher – und kann plötzlich die Zusage der letzten Runde nicht mehr halten. Kein Feld
    # zeigt das an; es folgt aus zwei Zahlen, die in verschiedenen Reitern stehen.
    fenster.spin_arbeitszeit.setValue(10.0)
    fenster.felder_runde[0].setTime(QTime(6, 0))     # Feierabend: 06:00 + 10 h = 16:00
    app.processEvents()
    text = fenster.lbl_runden_warnung.text()
    check("⚠" in text and "16:30" in text and "16:00" in text,
          f"Zusage 16:30 hinter dem Feierabend 16:00 wird gemeldet ({text[:70]})")
    check("Arbeitszeit erhöhen" in text or "später starten" in text,
          "die Meldung nennt die Hebel, mit denen es sich auflösen lässt")

    fenster.spin_arbeitszeit.setValue(12.0)          # Feierabend 18:00 – wieder sauber
    app.processEvents()
    check("⚠" not in fenster.lbl_runden_warnung.text(),
          "mehr Arbeitszeit ⇒ der Widerspruch verschwindet")


def pruefe_keine_erfundenen_zahlen(app, fenster) -> None:
    print("\n--- Ohne Vergleich keine Zahlen (die Erklärung bleibt in Worten) ---")
    fenster._varianten = None
    fenster._zeige_varianten()
    check(fenster.tabelle_varianten.rowCount() == 0, "keine Tabellenzeilen")
    check(all(not lab.text() for lab in fenster.lbl_modus_folge.values()),
          "keine Folgen neben dem Schalter")
    check(not fenster.dia_var_fahrer._daten and not fenster.dia_var_km._daten,
          "keine Balken")

    print("\n--- Mit Vergleich: Tabelle, Balken, Folgen neben dem Schalter ---")
    fenster._varianten = {"stand": "2026-07-13 22:10", "zeitlimit": 120,
                          "varianten": app_gui._parse_varianten(BEISPIEL_AUSGABE)}
    fenster.radio_modus["weich"].setChecked(True)
    app.processEvents()
    fenster._zeige_varianten()
    check(fenster.tabelle_varianten.rowCount() == 3, "drei Zeilen")
    sp = {name: i for i, name in enumerate(app_gui.VARIANTEN_SPALTEN)}
    check(fenster.tabelle_varianten.item(0, sp["Fahrer"]).text() == "14", "Fahrer in der Tabelle")
    check(fenster.tabelle_varianten.item(0, sp["Zusagen"]).text() == "2 unmöglich",
          "nicht machbare Zusagen in der Tabelle")
    check(fenster.tabelle_varianten.item(1, sp["Tagesende"]).text() == "17:12",
          "Tagesende in der Tabelle")
    check(len(fenster.dia_var_fahrer._daten) == 3 and len(fenster.dia_var_km._daten) == 3,
          "beide Diagramme gefüllt (Tom denkt visuell)")
    # Der Kurzname – „Weich (Verspätung kostet)“ stand im Balken als „Weich (Verspätur“.
    check(all(len(label) <= 14 for label, *_ in fenster.dia_var_fahrer._daten),
          f"Balkenbeschriftung passt in die Spalte "
          f"({[d[0] for d in fenster.dia_var_fahrer._daten]})")
    check("14 Fahrer" in fenster.lbl_modus_folge["rueckkehr"].text(),
          f"Folgen stehen neben dem Schalter ({fenster.lbl_modus_folge['rueckkehr'].text()})")
    check("2 Fahrer" in fenster.lbl_var_hinweis.text(),
          f"Was der Schalter kostet, steht im Klartext ({fenster.lbl_var_hinweis.text()[:60]})")


def pruefe_letzter_lauf(fenster, output_dir: Path) -> None:
    print("\n--- Was hat der Parameter zuletzt gekostet? ---")
    import json
    sol = {
        "meta": {"fahrer_anzahl": 12, "wechselzeit_sek": 900, "arbeitszeit_sek": 36000,
                 "haltezeit_sek": 180, "rueckkehr_modus": "weich", "prio_anteil": 0.6,
                 "runden_starts_sek": [23400, 34200, 42300, 54000],
                 "runden_fristen_sek": [33300, 41400, 53100, 59400]},
        "touren": [
            {"tour_id": 1, "runde": 1, "fahrer": "Fahrer 1", "start_sek": 23400,
             "ende_sek": 33000, "dauer_sek": 9600, "haltezeit_sek": 3600,
             "wartezeit_sek": 600, "distanz_m": 120000, "spaet_heim": False,
             "stopps": [{"stop_typ": "kunde", "ankunft_sek": 32400, "prio": 1},
                        {"stop_typ": "kunde", "ankunft_sek": 30000, "prio": 2}]},
            {"tour_id": 2, "runde": 2, "fahrer": "Fahrer 1", "start_sek": 34200,
             "ende_sek": 41000, "dauer_sek": 6800, "haltezeit_sek": 1800,
             "wartezeit_sek": 0, "distanz_m": 80000, "spaet_heim": True,
             "stopps": [{"stop_typ": "kunde", "ankunft_sek": 40800, "prio": 1}]},
        ],
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "tours.json").write_text(json.dumps(sol), encoding="utf-8")

    lauf = fenster._cockpit_letzter_lauf()
    check(lauf is not None and lauf["touren"] == 2, "tours.json gelesen")
    check(lauf["wechsel"] == 1,
          f"ein Fahrer mit zwei Touren = EIN Tourwechsel (ist {lauf['wechsel']})")
    check(lauf["laengster_tag"] == 41000 - 23400,
          "der Tag eines Fahrers geht über seine Touren, nicht je Tour")
    check(lauf["prio1"] == 2, f"Prio-1-Belieferungen gezählt (sind {lauf['prio1']})")

    fenster._cockpit_aktualisieren()
    check("Letzter Lauf" in fenster.lbl_zeiten_lauf.text()
          and "15 min" in fenster.lbl_zeiten_lauf.text(),
          f"Beladezeit mit ihren Kosten ({fenster.lbl_zeiten_lauf.text()[:80]})")
    check("spät heim" in fenster.lbl_modus_lauf.text(),
          f"der Modus mit seinen Folgen ({fenster.lbl_modus_lauf.text()[:80]})")
    check("letzte Lieferung 09:00" in fenster.lbl_runde_lauf[0].text(),
          f"je Runde die letzte Lieferung ({fenster.lbl_runde_lauf[0].text()})")

    # Ein Wert, der seit dem Lauf verstellt wurde, darf nicht wie ein Ergebnis aussehen.
    fenster.spin_wechsel.setValue(10)
    fenster._cockpit_aktualisieren()
    check("Seit dem Lauf geändert" in fenster.lbl_zeiten_lauf.text(),
          "verstellter Wert wird als ungerechnet ausgewiesen")


def _fixture_verbesserungen(fenster) -> dict:
    """Eine output/verbesserungen.json, wie scripts/verbesserungen.py sie schreibt.

    Zwei Dinge sind Absicht:
    * Der `parameter`-Block wird aus den AKTUELL eingestellten Werten des Cockpits gebaut –
      nur so ist die Prüfung „kein Fehlalarm ‚veraltet‘“ überhaupt aussagekräftig.
    * Die Vorschläge stehen ABSICHTLICH in falscher Reihenfolge in der Datei. Die GUI muss
      selbst ranken; verließe sie sich auf die Sortierung des Skripts, stünde der beste
      Vorschlag irgendwann in der Mitte, sobald jemand am Skript etwas ändert.
    """
    zeiten = fenster._runden_zeiten()

    def vorschlag(titel, d_fahrer, d_km, d_un, fahrer, tagesende=58560):
        return {
            "gruppe": "Zusagen an die Kunden (Tag bleibt gleich lang)",
            "titel": titel,
            "was": f"Erklärung zu „{titel}“.",
            "frage": f"Was ist zu „{titel}“ zu klären?",
            "ist": {"fahrer": fahrer, "touren": 31, "km": 3282 + d_km, "unmoeglich": 2 + d_un,
                    "gebrochen": 0, "tagesende": tagesende, "belieferungen": 288},
            "d_fahrer": d_fahrer, "d_km": d_km, "d_unmoeglich": d_un,
        }

    return {
        "gerechnet_am": "2026-07-13 22:10",
        "sekunden_je_variante": 60,
        "grundlinie": {"fahrer": 12, "touren": 31, "km": 3282, "unmoeglich": 2,
                       "gebrochen": 0, "tagesende": 58560, "belieferungen": 288},
        "parameter": {
            "runden_starts_sek": [s for s, _ in zeiten],
            "runden_fristen_sek": [f for _, f in zeiten],
            "rueckkehr_modus": fenster._modus_wert(),
            "wechselzeit_sek": fenster.spin_wechsel.value() * 60,
            "haltezeit_sek": fenster.spin_haltezeit.value() * 60,
            "arbeitszeit_sek": int(fenster.spin_arbeitszeit.value() * 3600),
        },
        "vorschlaege": [
            vorschlag("Haltezeit 4 min statt 3 (nur zur Probe!)", 2, 0, 1, 14),
            vorschlag("Grenze Runde 2/3: 45 min später", -1, 120, -2, 11, tagesende=59400),
            vorschlag("Beladezeit 10 min statt 15", 0, 0, 0, 12),
            vorschlag("Tagesstart 60 min früher (05:30)", -2, 210, 0, 10),
            vorschlag("Nur die Lieferung zählt – Heimfahrt frei", 0, -40, -1, 12),
        ],
    }


class _JaBox:
    """Ein QMessageBox-Ersatz, der jede Rückfrage mit „Ja“ beantwortet. Der Dialog vor der
    Suche ist Absicht (der Lauf dauert Minuten) – im Test darf er nur nicht blockieren."""
    StandardButton = QMessageBox.StandardButton

    @staticmethod
    def question(*_a, **_k):
        return QMessageBox.StandardButton.Yes


def pruefe_verbesserungen(app, fenster, output_dir: Path) -> None:
    fenster.zeige_bereich("cockpit")      # sonst ist die Seite nicht sichtbar (QStackedWidget)
    # …und seit dem 14.07.2026 liegt die Entscheidungsliste in einem eigenen REITER. Ein nicht
    # gewählter Reiter ist unsichtbar – wer das übersieht, prüft `isVisible()` gegen eine
    # Seite, die gar nicht angezeigt wird, und bekommt lauter falsche Fehler.
    fenster.cockpit_reiter.setCurrentIndex(
        [fenster.cockpit_reiter.tabText(i)
         for i in range(fenster.cockpit_reiter.count())].index("Parameteranalyse"))
    app.processEvents()

    print("\n--- Die Entscheidungsliste: leerer Zustand erklärt, statt zu schweigen ---")
    pfad = output_dir / "verbesserungen.json"
    if pfad.exists():
        pfad.unlink()
    fenster._lade_verbesserungen()
    check(fenster._verbesserungen is None, "ohne Datei keine Vorschläge")
    fenster._zeige_verbesserungen()
    check(fenster.lbl_verb_leer.isVisible() and "Verbesserungen suchen"
          in fenster.lbl_verb_leer.text(),
          "der leere Zustand erklärt, was der Knopf tut")
    check(fenster.tab_verb_hebel.rowCount() == 0 and not fenster.tab_verb_hebel.isVisible(),
          "keine leere Tabelle")
    check(not fenster.dia_verb._daten, "kein leeres Diagramm")
    check("noch nicht ausgewertet" in fenster.lbl_verb_stand.text(),
          f"der Stand sagt es auch ({fenster.lbl_verb_stand.text()})")

    print("\n--- Der Knopf startet das richtige Skript ---")
    gerufen = {}

    def falscher_start(args, label, nach_erfolg=None):
        gerufen["args"] = list(args)
        gerufen["label"] = label
        gerufen["nach_erfolg"] = nach_erfolg

    echte_box = app_gui.QMessageBox
    echter_start = fenster._starte_prozess
    app_gui.QMessageBox = _JaBox
    fenster._starte_prozess = falscher_start
    try:
        fenster.spin_verb_zeit.setValue(60)
        fenster.btn_verbesserungen.click()
        app.processEvents()
    finally:
        app_gui.QMessageBox = echte_box
        fenster._starte_prozess = echter_start

    args = gerufen.get("args") or []
    check("scripts/verbesserungen.py" in args,
          f"scripts/verbesserungen.py wird gestartet (nicht vergleiche_modi.py) ({args})")
    check(args[:5] == ["compose", "run", "--rm", "app", "python"],
          f"im Container, ohne Rückstände ({args[:5]})")
    check(args[-1] == "60", f"die eingestellte Rechenzeit wird durchgereicht ({args[-1:]})")
    check(gerufen.get("nach_erfolg") == fenster._verbesserungen_fertig,
          "nach dem Lauf wird das Ergebnis eingelesen")
    check(fenster.btn_verbesserungen in fenster.run_buttons,
          "der Knopf ist während eines Laufs gesperrt")

    print("\n--- Die JSON wird gelesen und nach Wirkung gerankt ---")
    daten = _fixture_verbesserungen(fenster)
    output_dir.mkdir(parents=True, exist_ok=True)
    pfad.write_text(json.dumps(daten, ensure_ascii=False), encoding="utf-8")
    fenster._lade_verbesserungen()
    check(fenster._verbesserungen is not None, "verbesserungen.json gelesen")
    fenster._verbesserungen_fertig()
    app.processEvents()

    sp = {name: i for i, name in enumerate(app_gui.VERBESSERUNG_SPALTEN)}
    # Hebel = spart einen Fahrer ODER rettet eine Belieferung. In der Fixture sind das drei;
    # die übrigen zwei (nichts / schlechter) gehören NICHT in die Haupttabelle.
    check(fenster.tab_verb_hebel.rowCount() == 3,
          f"drei Hebel in der Haupttabelle (sind {fenster.tab_verb_hebel.rowCount()})")
    check(fenster.tab_verb_hebel.item(0, sp["Änderung"]).text()
          == "Tagesstart 60 min früher (05:30)",
          "der stärkste Hebel steht oben – die GUI rankt selbst "
          f"({fenster.tab_verb_hebel.item(0, 0).text()})")
    check(fenster.tab_verb_hebel.item(0, sp["Wirkung"]).text() == "2 Fahrer weniger",
          f"„Wirkung“ in Fahrern ({fenster.tab_verb_hebel.item(0, sp['Wirkung']).text()})")
    zweite = fenster.tab_verb_hebel.item(1, sp["Wirkung"]).text()
    check("1 Fahrer weniger" in zweite and "2 Belieferungen mehr machbar" in zweite,
          f"gerettete Belieferungen zählen auch als Nutzen ({zweite})")
    check(fenster.tab_verb_hebel.item(1, sp["Kosten"]).text().startswith("+120 km"),
          f"„Kosten“ in Kilometern ({fenster.tab_verb_hebel.item(1, sp['Kosten']).text()})")
    check("Tagesende" in fenster.tab_verb_hebel.item(1, sp["Kosten"]).text(),
          "ein späteres Tagesende ist auch ein Preis")
    check(fenster.tab_verb_hebel.item(0, sp["Voraussetzung"]).text().startswith("Was ist"),
          "die Frage an der Betrieb steht in der Zeile")
    check(fenster.tab_verb_hebel.item(2, sp["Wirkung"]).text()
          == "1 Belieferungen mehr machbar",
          "ein Vorschlag ohne Fahrerersparnis, der einen Kunden rettet, hat auch eine Wirkung")
    grund = fenster.tab_verb_hebel.item(0, sp["Wirkung"]).foreground().color().name()
    check(grund == app_gui.design.qcolor("ok").name(),
          f"„Wirkung“ steht in Grün, aus design.py ({grund})")

    print("\n--- Was NICHTS bringt, wird nicht verschwiegen ---")
    check(fenster.tab_verb_rest.rowCount() == 2,
          f"zwei Vorschläge ohne Wirkung (sind {fenster.tab_verb_rest.rowCount()})")
    check("(2)" in fenster.btn_verb_rest.text() and fenster.btn_verb_rest.isVisible(),
          f"aufklappbar, mit Anzahl ({fenster.btn_verb_rest.text()})")
    check(not fenster.tab_verb_rest.isVisible(), "zugeklappt bis zum Klick")
    fenster.btn_verb_rest.setChecked(True)
    app.processEvents()
    check(fenster.tab_verb_rest.isVisible(), "aufgeklappt sichtbar")
    texte = [fenster.tab_verb_rest.item(r, sp["Wirkung"]).text()
             for r in range(fenster.tab_verb_rest.rowCount())]
    check("nichts" in texte, f"„nichts“ steht als Ergebnis da ({texte})")
    check(any("2 Fahrer mehr" in t for t in texte),
          f"eine Verschlechterung wird als solche benannt ({texte})")
    fenster.btn_verb_rest.setChecked(False)

    print("\n--- Das Diagramm (Tom plant visuell) ---")
    balken = fenster.dia_verb._daten
    check(len(balken) == 4, f"Grundlinie + drei Hebel als Balken (sind {len(balken)})")
    check(balken[0][0] == "Heute (Grundlinie)" and balken[0][1] == 12,
          f"die Grundlinie ist der Bezugspunkt ({balken[0][:2]})")
    check(balken[1][1] == 10, f"je Vorschlag die Fahrerzahl aus der JSON ({balken[1][:2]})")
    check(all(len(label) <= 30 for label, *_ in balken),
          f"Beschriftungen passen in die Spalte ({[b[0] for b in balken]})")

    print("\n--- Der Stand und der Warnhinweis ---")
    check("2026-07-13 22:10" in fenster.lbl_verb_stand.text()
          and "60 s" in fenster.lbl_verb_stand.text()
          and "12 Fahrer" in fenster.lbl_verb_stand.text(),
          f"Zeitpunkt, Rechenzeit und Grundlinie ({fenster.lbl_verb_stand.text()})")
    check(fenster.lbl_verb_warnung.isVisible()
          and "voll" in fenster.lbl_verb_warnung.text(),
          "der Warnhinweis: die endgültige Zahl braucht einen vollen Lauf")

    print("\n--- Veraltet: ein verstellter Parameter entwertet die Liste ---")
    check(fenster._verbesserungen_veraltet(daten["parameter"]) == [],
          "unveränderte Werte ⇒ kein Fehlalarm")
    check(fenster._verbesserungen_veraltet({}) == [],
          "ohne Parameterblock wird nichts behauptet")
    check(not fenster.lbl_verb_veraltet.isVisible(), "und keine Warnung zu sehen")

    fenster.spin_wechsel.setValue(fenster.spin_wechsel.value() + 5)
    app.processEvents()
    check(fenster.lbl_verb_veraltet.isVisible()
          and "veraltet" in fenster.lbl_verb_veraltet.text()
          and "Beladezeit" in fenster.lbl_verb_veraltet.text(),
          f"geänderte Beladezeit ⇒ „Vergleich veraltet“ "
          f"({fenster.lbl_verb_veraltet.text()[:70]})")

    alt = fenster.felder_frist[0].time()
    fenster.felder_frist[0].setTime(alt.addSecs(1800))
    app.processEvents()
    check("Zusage Runde 1" in fenster.lbl_verb_veraltet.text(),
          f"auch eine geänderte Zusage entwertet die Liste "
          f"({fenster.lbl_verb_veraltet.text()[:90]})")

    fenster.felder_frist[0].setTime(alt)
    fenster.spin_wechsel.setValue(fenster.spin_wechsel.value() - 5)
    app.processEvents()
    check(not fenster.lbl_verb_veraltet.isVisible(),
          "zurückgestellt ⇒ die Liste gilt wieder")

    print("\n--- Keine Zahl aus dem Code: eine andere JSON, andere Zahlen ---")
    daten2 = _fixture_verbesserungen(fenster)
    daten2["grundlinie"]["fahrer"] = 9
    daten2["vorschlaege"] = [v for v in daten2["vorschlaege"] if v["d_fahrer"] >= 0]
    pfad.write_text(json.dumps(daten2, ensure_ascii=False), encoding="utf-8")
    fenster._lade_verbesserungen()
    fenster._zeige_verbesserungen()
    check("9 Fahrer" in fenster.lbl_verb_stand.text(),
          f"die Grundlinie kommt aus der Datei ({fenster.lbl_verb_stand.text()[:60]})")
    check(fenster.tab_verb_hebel.rowCount() == 1,
          f"nur der Vorschlag, der noch Kunden rettet (sind "
          f"{fenster.tab_verb_hebel.rowCount()})")

    daten2["vorschlaege"] = [v for v in daten2["vorschlaege"] if v["d_unmoeglich"] >= 0]
    pfad.write_text(json.dumps(daten2, ensure_ascii=False), encoding="utf-8")
    fenster._lade_verbesserungen()
    fenster._zeige_verbesserungen()
    check(fenster.tab_verb_hebel.rowCount() == 0
          and "ausgereizt" in fenster.lbl_verb_leer.text(),
          "kein Hebel dabei ⇒ das wird gesagt, nicht verschwiegen")

    # Und zurück auf Anfang: Die Erklärung des Leerzustands muss dieselbe sein wie beim
    # ersten Mal. Sie steht im selben Label wie „ausgereizt“ – wer sie nicht zurücksetzt,
    # erklärt dem nächsten Nutzer den Knopf mit dem Ergebnis eines fremden Laufs.
    pfad.unlink()
    fenster._lade_verbesserungen()
    fenster._zeige_verbesserungen()
    check("Verbesserungen suchen" in fenster.lbl_verb_leer.text()
          and "ausgereizt" not in fenster.lbl_verb_leer.text(),
          "ohne Datei steht wieder die Erklärung da, nicht der alte Befund")


def pruefe_kein_mausrad(app, fenster) -> None:
    """Das Mausrad darf ein Zusagen-Feld NICHT verstellen, solange es keinen Fokus hat.

    TEUER GELERNT (13.07.2026): Der Bereich „Zusagen“ ist ein QScrollArea. Qt lässt ein
    QTimeEdit/QSpinBox das Rad verarbeiten, sobald der Zeiger darüber steht – ohne Klick, ohne
    Fokus. Wer durch die Seite scrollt und dabei über ein Zeitfeld fährt, verstellt es lautlos;
    das automatische Speichern schreibt den Wert in die .env, und der nächste Lauf rechnet
    damit. Gemessen: R2 ab 09:45 statt 09:30 → zwei Fahrer mehr, gut 200 km weiter.
    """
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    print("\n--- Das Mausrad darf keine Zusage verstellen ---")

    def rad(widget):
        app.sendEvent(widget, QWheelEvent(
            QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, 120),
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase, False))

    felder = [("Rundenabfahrt", fenster.felder_runde[1]),
              ("Rundenfrist", fenster.felder_frist[1]),
              ("Beladezeit", fenster.spin_wechsel),
              ("Haltezeit", fenster.spin_haltezeit),
              ("Arbeitszeit", fenster.spin_arbeitszeit),
              ("Prio-Anteil", fenster.spin_prio_anteil)]

    for name, w in felder:
        w.clearFocus()
        vorher = w.time().toString("HH:mm") if hasattr(w, "time") else w.value()
        rad(w)
        nachher = w.time().toString("HH:mm") if hasattr(w, "time") else w.value()
        check(vorher == nachher,
              f"{name}: Rad ohne Fokus verstellt nichts ({vorher} → {nachher})")

    # Aber bedienbar muss es bleiben – ein totes Feld wäre schlimmer als das Problem.
    feld = fenster.felder_runde[1]
    feld.setFocus()
    app.processEvents()
    vorher = feld.time().toString("HH:mm")
    rad(feld)
    check(feld.time().toString("HH:mm") != vorher,
          f"…nach einem Klick ins Feld wirkt das Rad aber ({vorher} → "
          f"{feld.time().toString('HH:mm')})")
    feld.setTime(feld.time().addSecs(-3600))     # zurückdrehen, folgende Prüfungen lesen mit
    feld.clearFocus()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="opentour-cockpit-test-"))
    try:
        (tmp / "daten").mkdir()
        for name in ("kunden.csv", "fahrzeuge.csv", "uebergabepunkte.csv"):
            quelle = _REPO / "daten" / name
            if quelle.exists():
                shutil.copy(quelle, tmp / "daten" / name)

        # Auf die Kopie umbiegen – daten/ und .env bleiben unangetastet.
        app_gui.DATEN_DIR = tmp / "daten"
        app_gui.OUTPUT_DIR = tmp / "output"
        app_gui.ENV_PFAD = tmp / ".env"

        app = QApplication.instance() or QApplication([])
        fenster = app_gui.Hauptfenster()
        fenster.daten_dir = tmp / "daten"
        fenster.output_dir = tmp / "output"
        fenster.env_pfad = tmp / ".env"
        fenster._lade_werte()
        fenster.show()
        app.processEvents()

        print("\n--- Aufbau ---")
        check(fenster.BEREICHE.index("cockpit") < fenster.BEREICHE.index("einstellungen"),
              "„Zusagen“ steht vor „Einstellungen“")
        check(len(fenster.felder_runde) == 4 and len(fenster.felder_frist) == 4,
              "vier Abfahrten und vier Fristen")
        check(set(fenster.radio_modus) == {"rueckkehr", "weich", "geliefert"},
              "drei Rückkehr-Modi zur Auswahl")
        # Kein Wort mehr, das auf einen Prototyp schließen lässt (Tom, 14.07.2026), und
        # seit dem 15.07.2026 auch keine Verhandlungssprache mehr: Die Marke benennt sachlich,
        # was der Wert IST – ein Parameter, der sich einstellen lässt.
        marken = [w for w in fenster.findChildren(type(fenster.lbl_fakten))
                  if w.text() == "EINSTELLBAR"]
        check(len(marken) >= 4,
              f"„EINSTELLBAR“ an jeder Gruppe einstellbarer Werte ({len(marken)}×)")
        check(not hasattr(app_gui, "ANNAHME"),
              "die alte Marke „ANNAHME – mit dem Betrieb abstimmen“ gibt es nicht mehr")
        alle_texte = " ".join(w.text() for w in fenster.findChildren(type(fenster.lbl_fakten)))
        verraeter = [x for x in ("ANNAHME", "erfunden", "UNGEPRÜFT", "Prototyp", "Platzhalter",
                                 "zu klären") if x in alle_texte]
        check(not verraeter,
              f"kein Prototyp-Wort in der Oberfläche (gefunden: {verraeter})")
        check(hasattr(fenster, "btn_verbesserungen") and hasattr(fenster, "tab_verb_hebel")
              and hasattr(fenster, "dia_verb"),
              "das Verbesserungs-Panel ist da (Knopf, Entscheidungstabelle, Diagramm)")
        check(app_gui.VERBESSERUNG_SPALTEN
              == ["Änderung", "Wirkung", "Kosten", "Voraussetzung"],
              "die vier Spalten benennen sachlich Änderung, Wirkung, Kosten, Voraussetzung")

        pruefe_parser()
        pruefe_start_ist_sauber(app, tmp / ".env")
        pruefe_kette(fenster)
        pruefe_widersprueche(app, fenster)
        pruefe_kein_mausrad(app, fenster)
        pruefe_keine_erfundenen_zahlen(app, fenster)
        pruefe_letzter_lauf(fenster, tmp / "output")
        pruefe_verbesserungen(app, fenster, tmp / "output")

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
