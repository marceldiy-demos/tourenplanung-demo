#!/usr/bin/env python3
"""Fahrer-Zuordnung: Gruppierung, Auslastung, Überschneidungen, Vorschlag (13.07.2026).

Der Kern der Sache – und der Grund, warum es diesen Test gibt: Die alte Bündelung
(``kennzahlen.fahrer_bedarf``) rechnet nur Dauern in Behälter und behauptet „5 Fahrer
reichen“. Sie prüft NICHT, ob ein Fahrer seine zwei Touren überhaupt fahren kann. Solange
alle Touren um 08:00 starten, kann er das nicht – die Zahl ist trotzdem plausibel.

Geprüft wird deshalb vor allem:
  * überlappende Touren desselben Fahrers werden als Konflikt benannt,
  * der Vorschlag erzeugt KEINE überlappenden Schichten (das ist sein Mehrwert gegenüber
    dem reinen First-Fit-Decreasing),
  * keine Tour fällt beim Vorschlag unter den Tisch,
  * Touren ohne Fahrer verschwinden nicht, sondern landen sichtbar in einer Sammelgruppe.

    python3 tests/test_fahrer.py
"""
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))

from common import fahrer as fa   # noqa: E402

_fehler: list[str] = []
H = 3600


def check(bedingung, name: str) -> None:
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


def tour(tid, fahrzeug, start_h, dauer_h):
    """Eine Zeile, wie kennzahlen.tour_kennzahlen sie liefert (nur die nötigen Felder)."""
    return {"tour_id": tid, "fahrzeug": fahrzeug, "farbe": "#2a78d6",
            "start": int(start_h * H), "ende": int((start_h + dauer_h) * H),
            "dauer": int(dauer_h * H)}


def pruefe_gruppen() -> None:
    print("\n--- Gruppierung, Summen, Auslastung ---")
    zeilen = [
        tour(1, "Klein-1", 8, 3),     # Anna vormittags
        tour(2, "Mittel-3", 13, 2),   # Anna nachmittags – passt hinter Tour 1
        tour(3, "Klein-2", 8, 4),     # Bernd
        tour(4, "Klein-9", 9, 2),     # niemand
    ]
    map_ = {"Klein-1": "Anna", "Mittel-3": "Anna", "Klein-2": "Bernd"}
    g = fa.fahrer_gruppen(zeilen, map_, 8 * H)

    check(len(g) == 3, f"drei Gruppen: Anna, Bernd, ohne Fahrer (sind {len(g)})")
    anna = g[0]
    check(anna["name"] == "Anna", f"zugeordnete Fahrer alphabetisch zuerst (ist {g[0]['name']})")
    check([t["tour_id"] for t in anna["touren"]] == [1, 2],
          "Annas Touren stehen chronologisch")
    check(anna["summe_dauer"] == 5 * H, f"Summe 5:00 h (ist {anna['summe_dauer'] / H:.1f})")

    # „AUSLASTUNG" IST SEIN ARBEITSTAG, NICHT DIE SUMME SEINER TOUREN.
    #
    # Anna fährt 08:00–11:00 und 13:00–15:00: fünf Stunden auf Tour, aber SIEBEN Stunden
    # gebunden (08:00 bis 15:00). Die zwei Stunden dazwischen steht sie am Depot – bezahlt.
    # Hier stand früher 5 h ÷ 8 h = 62,5 %; die Kennzahlen-Kachel daneben rechnete längst
    # 7 h ÷ 8 h = 87,5 %. Zwei Zahlen für denselben Menschen unter demselben Wort – genau die
    # Falle, die in diesem Projekt schon einmal zugeschlagen hat (Zeit vs. Füllgrad).
    #
    # Die andere Größe ist nicht verloren, sie heißt jetzt nur anders: `unterwegs_anteil`.
    check(anna["arbeitstag"] == 7 * H,
          f"Arbeitstag 08:00–15:00 = 7:00 h (ist {anna['arbeitstag'] / H:.1f})")
    check(abs(anna["auslastung"] - 87.5) < 0.1,
          f"Auslastung = Arbeitstag 7 h ÷ 8 h = 87,5 % (ist {anna['auslastung']:.1f} %)")
    check(abs(anna["unterwegs_anteil"] - 5 / 7 * 100) < 0.1,
          f"…davon 5 von 7 h wirklich unterwegs = {anna['unterwegs_anteil']:.0f} % "
          f"(der Rest: Beladen und Warten)")
    check(anna["start"] == 8 * H and anna["ende"] == 15 * H,
          "Zeitraum spannt von der ersten bis zur letzten Tour (08:00–15:00)")
    check(not anna["konflikte"], "Anna hat keinen Konflikt (13:00 liegt nach 11:00)")

    ohne = g[-1]
    check(not ohne["zugeordnet"] and [t["tour_id"] for t in ohne["touren"]] == [4],
          "die Tour ohne Fahrer landet sichtbar in der Sammelgruppe (statt zu verschwinden)")

    kz = fa.kennzahlen(g, 8 * H)
    check(kz["fahrer"] == 2 and kz["touren_ohne_fahrer"] == 1,
          f"Kennzahlen: 2 Fahrer, 1 Tour offen (sind {kz['fahrer']}, {kz['touren_ohne_fahrer']})")


def pruefe_konflikte() -> None:
    print("\n--- Überschneidungen: der Fall, den die Bündelung übersieht ---")
    arbeit = 8 * H
    # Genau die Situation aus der Praxis: Alle Touren starten um 08:00 (Standardanker).
    zeilen = [tour(1, "Klein-1", 8, 3), tour(2, "Klein-2", 8, 4)]
    g = fa.fahrer_gruppen(zeilen, {"Klein-1": "Anna", "Klein-2": "Anna"}, arbeit)
    check(g[0]["konflikte"] == [(1, 2)],
          f"zwei Touren um 08:00 auf einem Fahrer = Konflikt (ist {g[0]['konflikte']})")
    check(fa.kennzahlen(g, arbeit)["konflikte"] == 1, "der Konflikt wird gezählt")
    check(g[0]["summe_dauer"] == 7 * H,
          "die Summe wird trotzdem gebildet – gewarnt wird, nicht verhindert")

    # Nahtlos anschließend ist KEIN Konflikt: 11:00 zurück, 11:00 wieder los.
    zeilen = [tour(1, "Klein-1", 8, 3), tour(2, "Klein-2", 11, 2)]
    g = fa.fahrer_gruppen(zeilen, {"Klein-1": "Anna", "Klein-2": "Anna"}, arbeit)
    check(not g[0]["konflikte"], "nahtloser Anschluss (11:00 → 11:00) ist kein Konflikt")

    # Überlastung ist etwas anderes als ein Konflikt – beide müssen getrennt sichtbar sein.
    zeilen = [tour(1, "Klein-1", 6, 5), tour(2, "Klein-2", 12, 5)]
    g = fa.fahrer_gruppen(zeilen, {"Klein-1": "Anna", "Klein-2": "Anna"}, arbeit)
    kz = fa.kennzahlen(g, arbeit)
    check(not g[0]["konflikte"] and kz["ueberlastet"] == 1,
          f"10 h an einem Tag: kein Zeitkonflikt, aber überlastet (Auslastung "
          f"{g[0]['auslastung']:.0f} %)")
    check(g[0]["auslastung"] > 100, "Auslastung wird NICHT bei 100 % gedeckelt")


def pruefe_vorschlag() -> None:
    print("\n--- Vorschlag: bündelt, ohne Unmögliches vorzuschlagen ---")
    arbeit = 8 * H
    # Vier Touren, davon drei gleichzeitig um 08:00 – ein Fahrer kann höchstens eine davon
    # nehmen, plus die Nachmittagstour.
    zeilen = [tour(1, "A", 8, 3), tour(2, "B", 8, 4), tour(3, "C", 8, 2), tour(4, "D", 13, 2)]
    z = fa.vorschlag(zeilen, arbeit)

    check(set(z) == {"A", "B", "C", "D"}, f"jede Tour bekommt einen Fahrer (sind {sorted(z)})")
    check(len(set(z.values())) == 3,
          f"drei Fahrer nötig (drei parallele Touren um 08:00) – vorgeschlagen: "
          f"{len(set(z.values()))}")

    # Der eigentliche Test: KEIN vorgeschlagener Fahrer hat überlappende Touren.
    g = fa.fahrer_gruppen(zeilen, z, arbeit)
    check(all(not gr["konflikte"] for gr in g),
          "der Vorschlag erzeugt keine überlappenden Schichten")
    check(any(len(gr["touren"]) == 2 for gr in g),
          "gebündelt wird trotzdem: ein Fahrer nimmt die Nachmittagstour dazu")

    # Vorhandene Namen werden weiterbenutzt, nicht durch „Fahrer 1“ ersetzt.
    z2 = fa.vorschlag(zeilen, arbeit, vorhandene=["Anna", "Bernd"])
    check("Anna" in z2.values() and "Bernd" in z2.values(),
          f"bestehende Namen bleiben erhalten (sind {sorted(set(z2.values()))})")
    check(any(n.startswith("Fahrer ") for n in z2.values()),
          "für den dritten Fahrer wird ein neuer Name erzeugt")

    # Eine Tour, die länger ist als der Arbeitstag, fällt nicht heraus.
    lang = [tour(1, "A", 6, 10)]
    check(fa.vorschlag(lang, arbeit) == {"A": "Fahrer 1"},
          "eine übermäßig lange Tour bekommt trotzdem einen Fahrer")


def pruefe_schichten() -> None:
    print("\n--- Schichten bilden: Touren staffeln statt je Tour ein eigener Fahrer ---")
    arbeit = 8 * H
    # Der reale Fall: Alle Touren starten um 08:00 (Standardanker). Ohne Verschieben braucht
    # jede Tour einen eigenen Fahrer – DAS ist der Grund für dieses Verfahren.
    zeilen = [tour(1, "A", 8, 3), tour(2, "B", 8, 2), tour(3, "C", 8, 2)]
    check(len(set(fa.vorschlag(zeilen, arbeit).values())) == 3,
          "ohne Staffeln: drei Touren um 08:00 = drei Fahrer")

    s = fa.schichten_bilden(zeilen, arbeit, wechsel_sek=15 * 60)
    check(len(s) == 1, f"mit Staffeln: eine Schicht reicht (sind {len(s)})")
    t = s[0]["touren"]
    check([x["tour_id"] for x in t] == [1, 2, 3], "Touren stehen chronologisch in der Schicht")
    check(t[0]["neuer_start"] is None, "die erste Tour bleibt, wo sie ist (08:00)")
    check(t[1]["neuer_start"] == int(11.25 * H),
          f"die zweite fährt nach 15 min Wechselzeit los (11:15, ist "
          f"{t[1]['neuer_start'] / H:.2f} h)")
    check(t[2]["start"] == int(13.5 * H),
          f"die dritte danach (13:30, ist {t[2]['start'] / H:.2f} h)")
    check(s[0]["summe"] == 7 * H, "Summe 7:00 h – passt in den 8-h-Tag")

    # Und die gestaffelte Schicht ist konfliktfrei, wenn man sie zurückliest.
    zeilen_neu = [dict(z, start=x["start"], ende=x["ende"])
                  for z, x in zip(sorted(zeilen, key=lambda z: z["tour_id"]),
                                  sorted(t, key=lambda x: x["tour_id"]))]
    g = fa.fahrer_gruppen(zeilen_neu, {"A": "Anna", "B": "Anna", "C": "Anna"}, arbeit)
    check(not g[0]["konflikte"], "die gestaffelte Schicht ist überschneidungsfrei")

    print("\n--- Sync-Touren sind unverschiebbar (feste Übergabe-Uhrzeit) ---")
    sync = tour(2, "B", 8, 2)
    sync["sync"] = True
    zeilen = [tour(1, "A", 8, 3), sync]
    s = fa.schichten_bilden(zeilen, arbeit)
    fixe = [x for sch in s for x in sch["touren"] if x["sync"]]
    check(len(fixe) == 1 and fixe[0]["neuer_start"] is None and fixe[0]["start"] == 8 * H,
          "die Sync-Tour behält ihre Uhrzeit (08:00) – sonst reißt die Übergabe")
    # Beide starten um 08:00, aber NUR die Sync-Tour ist unverschiebbar: Die andere wandert
    # dahinter, statt einen zweiten Fahrer zu kosten. Das ist der ganze Sinn der Sache.
    check(len(s) == 1, f"die flexible Tour weicht aus – ein Fahrer reicht (sind {len(s)})")
    flexibel = [x for sch in s for x in sch["touren"] if not x["sync"]][0]
    check(flexibel["start"] == 10 * H + 15 * 60,
          f"sie fährt um 10:15 los, nach der Sync-Tour + Wechselzeit (ist "
          f"{flexibel['start'] / H:.2f} h)")

    # Eine flexible Tour darf sich hinter eine fixe legen – aber nicht auf sie drauf.
    sync = tour(1, "A", 8, 2)
    sync["sync"] = True
    zeilen = [sync, tour(2, "B", 8, 3)]
    s = fa.schichten_bilden(zeilen, arbeit, wechsel_sek=0)
    if len(s) == 1:
        flex = next(x for x in s[0]["touren"] if not x["sync"])
        check(flex["start"] >= 10 * H,
              f"die flexible Tour startet nach der Sync-Tour (ist {flex['start'] / H:.1f} h)")
    else:
        check(False, f"flexible Tour hätte hinter die Sync-Tour gepasst (sind {len(s)} Schichten)")

    print("\n--- KEINE Tour darf verloren gehen (der Bug vom 13.07.) ---")
    # `_plane` brach mit `break` ab, wenn eine Tour über das Tagesende gelaufen wäre, und
    # übersprang damit das `for … else: return None`: Die Tour wurde weder eingeplant noch
    # gemeldet – sie verschwand aus der Schicht und stand hinterher unter „kein Fahrer“.
    # Aufgefallen an echten Daten: es kam eine Tour weniger heraus, als hineingegangen war.
    for n, arbeit_h in ((11, 8), (7, 6), (5, 4), (13, 9)):
        zeilen = [tour(i + 1, f"F{i}", 8, 0.5 + (i % 5) * 0.9) for i in range(n)]
        s = fa.schichten_bilden(zeilen, int(arbeit_h * H))
        drin = sorted(t["tour_id"] for sch in s for t in sch["touren"])
        check(drin == sorted(z["tour_id"] for z in zeilen),
              f"{n} Touren rein → {len(drin)} raus (Arbeitstag {arbeit_h} h)")
        check(all(len(sch["touren"]) == len({t["tour_id"] for t in sch["touren"]})
                  for sch in s), "keine Tour doppelt in einer Schicht")
        # Über den Arbeitstag hinaus darf nur eine Tour laufen, die ALLEIN schon länger ist
        # als der Tag – sie muss ja trotzdem gefahren werden (sichtbar als Auslastung > 100 %).
        ueber = [t for sch in s for t in sch["touren"]
                 if t["ende"] > 8 * H + arbeit_h * H
                 and not (len(sch["touren"]) == 1 and t["dauer"] > arbeit_h * H)]
        check(not ueber,
              f"keine Tour wird über den Arbeitstag hinaus GESCHOBEN "
              f"(Ausnahme: sie ist von sich aus zu lang){' – ' + str(ueber) if ueber else ''}")

    print("\n--- Die Beladezeit gilt AUCH zwischen zwei festen Touren ---")
    # Gefunden beim Nachrechnen einer 4-Fahrer-Lösung: T4 kam um 11:59 zurück, die fixe
    # Sync-Tour T9 fuhr um 12:03 los – drei Minuten, in denen ein LKW beladen sein sollte.
    # Zwischen fixen Touren wurde nur auf ÜBERLAPPUNG geprüft, nicht auf die Wechselzeit.
    a, b = tour(1, "A", 8, 3), tour(2, "B", 11.05, 2)     # 08:00–11:00 und 11:03–13:03
    a["sync"] = b["sync"] = True
    s = fa.schichten_bilden([a, b], 8 * H, wechsel_sek=15 * 60)
    check(len(s) == 2,
          f"zwei feste Touren mit 3 min Abstand brauchen zwei Fahrer (sind {len(s)})")
    # Mit genug Abstand darf derselbe Fahrer beide fahren.
    b2 = tour(2, "B", 11.3, 2)                            # 11:18 – 18 min nach 11:00
    b2["sync"] = True
    s = fa.schichten_bilden([a, b2], 8 * H, wechsel_sek=15 * 60)
    check(len(s) == 1, f"mit 18 min Abstand reicht ein Fahrer (sind {len(s)})")

    print("\n--- Der Arbeitstag ist die Grenze ---")
    zeilen = [tour(1, "A", 8, 5), tour(2, "B", 8, 5)]
    s = fa.schichten_bilden(zeilen, arbeit)
    check(len(s) == 2,
          f"2 × 5 h passen nicht in 8 h – zwei Fahrer (sind {len(s)})")
    namen = fa.schichten_namen(s, vorhandene=["Anna"])
    check(namen[0] == "Anna" and namen[1].startswith("Fahrer "),
          f"Namen: vorhandene zuerst, dann neue (sind {namen})")


def pruefe_csv() -> None:
    print("\n--- Laden aus fahrzeuge.csv ---")
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "fahrzeuge.csv"
        p.write_text("name,fahrer,anker_typ,anker_zeit,gesperrt\n"
                     "Klein-1,Anna Weber,abfahrt,08:00,\n"
                     "Klein-2, ,,,\n", encoding="utf-8")
        m = fa.lade_fahrer(p)
        check(m == {"Klein-1": "Anna Weber"},
              f"nur echte Namen; Leerzeichen zählen nicht als Fahrer (ist {m})")

        # Die alte CSV ohne die Spalte darf NICHT zum Absturz führen.
        alt = Path(tmp) / "alt.csv"
        alt.write_text("name\nKlein-1\n", encoding="utf-8")
        check(fa.lade_fahrer(alt) == {},
              "eine fahrzeuge.csv ohne Spalte „fahrer“ liefert einfach nichts")
        check(fa.lade_fahrer(Path(tmp) / "fehlt.csv") == {},
              "eine fehlende Datei liefert nichts, statt zu werfen")


def pruefe_kapazitaet() -> None:
    """Wochenstunden je Fahrer (daten/fahrer.csv) – „Horst kann diese Woche nur 20 Stunden“."""
    print("\n--- Kapazität je Fahrer: wer weniger kann, bekommt weniger ---")
    import tempfile
    arbeit = 8 * H

    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "fahrer.csv"
        p.write_text("name,stunden_woche,tage_woche,notiz\n"
                     "Anna,40,5,\n"
                     "Horst,20,5,halbe Stelle\n"
                     "Bernd,,,keine Angabe\n", encoding="utf-8")
        kap = fa.lade_fahrer_kapazitaet(p, arbeit)
        check(kap["Anna"]["tag_sek"] == 8 * H,
              f"40 h ÷ 5 Tage = 8:00 h/Tag (ist {kap['Anna']['tag_sek'] / H:.1f})")
        check(kap["Horst"]["tag_sek"] == 4 * H,
              f"20 h ÷ 5 Tage = 4:00 h/Tag (ist {kap['Horst']['tag_sek'] / H:.1f})")
        check(kap["Bernd"]["tag_sek"] == arbeit and not kap["Bernd"]["eigen"],
              "ohne Angabe gilt die allgemeine Arbeitszeit")
        check(fa.lade_fahrer_kapazitaet(Path(tmp) / "fehlt.csv", arbeit) == {},
              "eine fehlende fahrer.csv liefert nichts, statt zu werfen")

    # Auslastung wird gegen SEINE Kapazität gerechnet, nicht gegen den Standardtag.
    zeilen = [tour(1, "A", 8, 3), tour(2, "B", 8, 3)]
    kap = {"Horst": {"tag_sek": 4 * H, "eigen": True, "woche_sek": 20 * H},
           "Anna": {"tag_sek": 8 * H, "eigen": True, "woche_sek": 40 * H}}
    g = fa.fahrer_gruppen(zeilen, {"A": "Horst", "B": "Anna"}, arbeit, kap)
    horst = next(x for x in g if x["name"] == "Horst")
    anna = next(x for x in g if x["name"] == "Anna")
    check(abs(horst["auslastung"] - 75) < 0.1,
          f"Horst: 3 h von 4 h = 75 % (ist {horst['auslastung']:.0f} %)")
    check(abs(anna["auslastung"] - 37.5) < 0.1,
          f"Anna: dieselben 3 h von 8 h = 38 % (ist {anna['auslastung']:.0f} %)")
    check(fa.kennzahlen(g, arbeit)["ueberlastet"] == 0, "beide sind im Rahmen")

    # 5 h auf einen 4-h-Fahrer: überlastet, obwohl der Standardtag 8 h hat.
    g = fa.fahrer_gruppen([tour(1, "A", 8, 5)], {"A": "Horst"}, arbeit, kap)
    check(fa.kennzahlen(g, arbeit)["ueberlastet"] == 1,
          f"5 h bei 4 h Kapazität = überlastet ({g[0]['auslastung']:.0f} %), "
          f"auch wenn der Standardtag 8 h hätte")

    print("\n--- Feste Mannschaft: was nicht passt, bleibt SICHTBAR offen ---")
    zeilen = [tour(i + 1, f"F{i}", 8, 3) for i in range(4)]      # 4 × 3 h = 12 h Arbeit
    plan = fa.schichten_fuer_fahrer(zeilen, [("Anna", 8 * H), ("Horst", 4 * H)], arbeit)
    verteilt = [t["tour_id"] for s in plan["schichten"] for t in s["touren"]]
    check(len(verteilt) + len(plan["offen"]) == 4,
          "keine Tour geht verloren – verteilt + offen = alle")
    check(len(plan["offen"]) >= 1,
          f"12 h Arbeit passen nicht in 8 h + 4 h – {len(plan['offen'])} Tour(en) bleiben offen")
    for s in plan["schichten"]:
        check(s["summe"] <= s["kapazitaet"],
              f"{s['name']}: {s['summe'] / H:.1f} h ≤ Kapazität {s['kapazitaet'] / H:.1f} h")
    check(all(len(s["touren"]) <= 2 for s in plan["schichten"]),
          "der Halbtagsfahrer bekommt nicht heimlich einen vollen Tag")


def pruefe_gui_spalten() -> None:
    """Die teuer bezahlte Falle: `FAHRZEUGE_SPALTEN` bestimmt, was beim Speichern in die CSV
    geschrieben wird – Kopfzeile UND Inhalt. Fehlt „fahrer“ dort, ist die Zuordnung nach dem
    nächsten automatischen Speichern lautlos aus der Datei gelöscht. Genau so hat das Projekt
    schon einmal alle Zeitanker verloren."""
    print("\n--- Die Spalte überlebt das Speichern (sonst ist die Zuordnung weg) ---")
    import csv
    import os
    import shutil
    import tempfile

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, str(_REPO / "gui"))
    from PySide6.QtWidgets import QApplication
    import app_gui

    check("fahrer" in app_gui.FAHRZEUGE_SPALTEN,
          "„fahrer“ steht in FAHRZEUGE_SPALTEN (sonst löscht das Speichern die Spalte)")

    app = QApplication.instance() or QApplication([])
    tmp = Path(tempfile.mkdtemp(prefix="ot_fahrer_"))
    try:
        shutil.copytree(_REPO / "daten", tmp / "daten")
        (tmp / "output").mkdir()
        pfad = tmp / "daten" / "fahrzeuge.csv"

        fenster = app_gui.Hauptfenster()
        fenster.daten_dir = tmp / "daten"
        fenster.output_dir = tmp / "output"
        fenster.env_pfad = tmp / ".env"
        fenster._lade_alle_tabellen(still=True)
        app.processEvents()

        # Einen Fahrer eintragen, wie es der Nutzer in den Stammdaten täte …
        spalte = app_gui.FAHRZEUGE_SPALTEN.index("fahrer")
        from PySide6.QtWidgets import QTableWidgetItem
        fenster.tabelle_fahrzeuge.setItem(0, spalte, QTableWidgetItem("Anna Weber"))
        fenster._speichere_tabelle(fenster.tabelle_fahrzeuge, app_gui.FAHRZEUGE_SPALTEN,
                                   pfad, still=True)

        # … und nachlesen, ob er die Runde durch die CSV überlebt.
        with open(pfad, encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
        check("fahrer" in (rows[0].keys() if rows else {}),
              "die geschriebene CSV hat die Spalte „fahrer“")
        check(rows and rows[0].get("fahrer") == "Anna Weber",
              f"der Name steht in der Datei (ist {rows[0].get('fahrer')!r})")
        check(fa.lade_fahrer(pfad).get(rows[0]["name"]) == "Anna Weber",
              "und der Kern liest ihn von dort wieder ein")

        # Der Anker darf dabei nicht verloren gehen (beide Spalten leben nebeneinander).
        check("anker_typ" in rows[0] and "gesperrt" in rows[0],
              "Anker- und Sperr-Spalten stehen weiterhin in der Datei")
        fenster.close()
        app.processEvents()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    pruefe_gruppen()
    pruefe_konflikte()
    pruefe_vorschlag()
    pruefe_schichten()
    pruefe_csv()
    pruefe_kapazitaet()
    pruefe_gui_spalten()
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
