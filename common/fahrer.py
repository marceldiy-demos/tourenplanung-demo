"""Fahrer: Zuordnung, Auslastung, Überschneidungen (13.07.2026).

Der Fahrer hängt am FAHRZEUG (`daten/fahrzeuge.csv`, Spalte `fahrer`) – nicht an der Tour.
Der Grund ist derselbe wie beim Zeitanker: Welche Tour ein Fahrzeug fährt, entscheidet erst
der Solver, und die Tour-IDs sind nach jedem Lauf andere. Eine Zuordnung an der Tour wäre
nach dem nächsten ▶ Berechnen wertlos; am Fahrzeug überlebt sie jeden Lauf.

Damit ist die Kette: Tour → Fahrzeug → Fahrer. Ein Fahrer kann mehrere Fahrzeuge haben und
fährt dann mehrere Touren nacheinander – das ist der Normalfall (11 Touren, 5 Fahrer).

DER HAKEN, DEN MAN SEHEN MUSS: Zwei Touren desselben Fahrers können sich zeitlich
überschneiden. Solange alle Touren den Standardanker haben, starten sie ALLE um 08:00 –
niemand kann zwei davon fahren. Deshalb rechnet dieses Modul Überschneidungen aus und
benennt sie; verboten wird nichts (bewusst: die Lösung ist ein Zeitanker auf der zweiten
Tour, und die setzt der Mensch). Die alte `fahrer_bedarf()`-Bündelung in `kennzahlen.py`
ignoriert das – sie sagt „wie viele Fahrer BRÄUCHTE es“, nicht „wer fährt was“.

Qt-frei und ohne Dateizugriff außer `lade_fahrer` – damit testbar.
"""
from __future__ import annotations

import math

from . import csvlesen

NICHT_ZUGEORDNET = "— kein Fahrer —"


def lade_fahrer(pfad) -> dict:
    """{Fahrzeugname: Fahrername} aus daten/fahrzeuge.csv. Fehlende Spalte → leeres Dict."""
    zuordnung = {}
    for row in csvlesen.lies(pfad):
        name = (row.get("name") or "").strip()
        fahrer = (row.get("fahrer") or "").strip()
        if name and fahrer:
            zuordnung[name] = fahrer
    return zuordnung


# --- Kapazität je Fahrer (daten/fahrer.csv) ---------------------------------
#
# Warum eine EIGENE Datei und nicht eine Spalte an fahrzeuge.csv: Ein Fahrer hängt an
# mehreren Fahrzeugen (das ist ja der Sinn der Schichten). Seine Wochenstunden stünden dann
# mehrfach in der Datei – und beim ersten Widerspruch („Horst: 20 h“ / „Horst: 40 h“) wäre
# nicht entscheidbar, was gilt. Der Fahrer ist ein eigenes Objekt, also bekommt er eine
# eigene Zeile.
FAHRER_SPALTEN = ["name", "stunden_woche", "tage_woche", "notiz"]
TAGE_WOCHE_DEFAULT = 5


def lade_fahrer_kapazitaet(pfad, arbeit_default_sek: int) -> dict:
    """{Fahrername: {"tag_sek", "woche_sek", "tage", "notiz", "eigen"}} aus daten/fahrer.csv.

    Die Planung rechnet EINEN TAG – die Wochenstunden sind, was der Mensch weiß („Horst kann
    diese Woche nur 20 Stunden“). Umgerechnet wird ehrlich und stumpf:

        Tageskapazität = Wochenstunden ÷ Arbeitstage pro Woche

    Fehlt die Datei oder der Eintrag, gilt die globale Arbeitszeit (`eigen=False`) – niemand
    muss Fahrer pflegen, um die App zu benutzen.
    """
    kap = {}
    for row in csvlesen.lies(pfad):
        name = (row.get("name") or "").strip()
        if not name:
            continue
        tage = _zahl(row.get("tage_woche")) or TAGE_WOCHE_DEFAULT
        tage = max(1, min(7, int(tage)))
        woche = _zahl(row.get("stunden_woche"))
        if woche and woche > 0:
            tag_sek = int(woche * 3600 / tage)
            kap[name] = {"tag_sek": tag_sek, "woche_sek": int(woche * 3600),
                         "tage": tage, "notiz": (row.get("notiz") or "").strip(),
                         "eigen": True}
        else:
            kap[name] = {"tag_sek": arbeit_default_sek,
                         "woche_sek": arbeit_default_sek * tage, "tage": tage,
                         "notiz": (row.get("notiz") or "").strip(), "eigen": False}
    return kap


def _zahl(wert):
    try:
        return float(str(wert).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None


def kapazitaet_von(name: str, kapazitaeten: dict, arbeit_default_sek: int) -> int:
    """Tageskapazität EINES Fahrers – seine eigene, sonst die globale Arbeitszeit."""
    eintrag = (kapazitaeten or {}).get(name)
    if eintrag and eintrag.get("tag_sek"):
        return int(eintrag["tag_sek"])
    return int(arbeit_default_sek)


def _ueberschneidet(a: dict, b: dict) -> bool:
    """Zwei Touren überlappen, wenn eine beginnt, bevor die andere endet.

    Gleichheit ist KEINE Überschneidung: Wer um 11:56 zurück ist, darf um 11:56 wieder los
    (die Pause zwischen zwei Touren zu modellieren wäre eine eigene Entscheidung – hier wird
    nicht heimlich eine erfunden)."""
    return a["start"] < b["ende"] and b["start"] < a["ende"]


def fahrer_gruppen(zeilen, fahrer_map: dict, arbeit_sek: int,
                   kapazitaeten: dict | None = None) -> list:
    """Touren nach Fahrer gruppieren – mit Summen, Auslastung und Überschneidungen.

    `zeilen` ist die Ausgabe von ``kennzahlen.tour_kennzahlen`` (tour_id, fahrzeug, dauer,
    start, ende, farbe …). Touren ohne Fahrer landen in einer eigenen Gruppe am Ende, damit
    sie nicht stillschweigend aus der Auswertung fallen.

    `kapazitaeten` (aus `lade_fahrer_kapazitaet`) gibt jedem Fahrer SEINEN Arbeitstag: Wer
    diese Woche nur 20 Stunden kann, ist bei 4 Stunden schon voll – gegen die globale
    8-Stunden-Arbeitszeit gerechnet sähe er halb leer aus. Ohne Eintrag gilt die globale.

    Rückgabe je Gruppe:
        name, touren (chronologisch), summe_dauer, auslastung (%), kapazitaet_sek,
        eigene_kapazitaet, start, ende, konflikte [(a,b)], zugeordnet
    """
    nach_fahrer: dict = {}
    for z in zeilen:
        fahrer = (fahrer_map.get(z.get("fahrzeug", "")) or "").strip() or NICHT_ZUGEORDNET
        nach_fahrer.setdefault(fahrer, []).append(z)

    gruppen = []
    for name, touren in nach_fahrer.items():
        touren = sorted(touren, key=lambda t: (t.get("start", 0), t.get("tour_id") or 0))
        summe = sum(t.get("dauer", 0) for t in touren)
        zugeordnet = name != NICHT_ZUGEORDNET
        kapa = kapazitaet_von(name, kapazitaeten or {}, arbeit_sek) if zugeordnet else arbeit_sek
        eintrag = (kapazitaeten or {}).get(name) or {}
        konflikte = []
        if zugeordnet:
            for i in range(len(touren)):
                for j in range(i + 1, len(touren)):
                    if _ueberschneidet(touren[i], touren[j]):
                        konflikte.append((touren[i]["tour_id"], touren[j]["tour_id"]))
        # ZWEI ZAHLEN, ZWEI NAMEN – nie wieder eine unter zwei Bedeutungen.
        #
        # „Auslastung" muss dasselbe heißen wie in der Kennzahlen-Kachel und im Dashboard:
        # SEIN ARBEITSTAG (erste Abfahrt bis letzte Rückkehr) ÷ Arbeitszeit. Der Mann ist von
        # 06:30 bis 16:23 gebunden – auch wenn er zwischendurch am Depot steht.
        #
        # Vorher stand hier die Summe seiner TOURDAUERN ÷ Arbeitszeit. Das ist eine andere,
        # ebenfalls interessante Größe („wie viel davon ist er wirklich unterwegs?") – aber
        # unter demselben Wort. Die Fahrer-Tabelle zeigte damit 52 %, wo die Kachel daneben
        # 99 % zeigte, für denselben Menschen. Genau die Falle, die im Projektgedächtnis steht.
        tag = (max((t.get("ende", 0) for t in touren), default=0)
               - min((t.get("start", 0) for t in touren), default=0))
        gruppen.append({
            "name": name,
            "touren": touren,
            "summe_dauer": summe,
            "arbeitstag": tag,
            # Ein Fahrer, der zwei Touren fährt, kann über 100 % kommen – genau das ist die
            # Aussage. Gedeckelt würde die Überlastung unsichtbar.
            "auslastung": (tag / kapa * 100.0) if kapa else 0.0,
            # Wie viel seines Tages er wirklich unterwegs ist (der Rest: Beladen, Warten).
            "unterwegs_anteil": (summe / tag * 100.0) if tag else 0.0,
            "kapazitaet_sek": kapa,
            "eigene_kapazitaet": bool(eintrag.get("eigen")),
            "woche_sek": eintrag.get("woche_sek"),
            "notiz": eintrag.get("notiz", ""),
            "start": min((t.get("start", 0) for t in touren), default=0),
            "ende": max((t.get("ende", 0) for t in touren), default=0),
            "konflikte": konflikte,
            "zugeordnet": zugeordnet,
        })

    # Zugeordnete Fahrer alphabetisch, die Sammelgruppe immer zuletzt.
    gruppen.sort(key=lambda g: (not g["zugeordnet"], g["name"]))
    return gruppen


def vorschlag(zeilen, arbeit_sek: int, vorhandene: list | None = None) -> dict:
    """Ordnet jeder gefahrenen Tour (= ihrem Fahrzeug) einen Fahrer zu.

    First-Fit-Decreasing wie ``kennzahlen.bin_packing_ffd`` – aber mit der Bedingung, die
    dort fehlt: Ein Fahrer bekommt eine zweite Tour NUR, wenn sie sich mit keiner seiner
    bisherigen zeitlich überschneidet. Ohne diese Prüfung entstehen Vorschläge, die niemand
    fahren kann (alle Touren starten um 08:00).

    Die Arbeitszeit ist eine weiche Grenze: Passt eine Tour nirgends mehr hinein, bekommt sie
    einen neuen Fahrer – der Vorschlag bleibt vollständig, statt Touren liegen zu lassen.

    `vorhandene` – bereits benutzte Fahrernamen (aus der CSV). Sie werden zuerst vergeben,
    damit ein Vorschlag die Namen nicht durch „Fahrer 1, Fahrer 2“ ersetzt.

    Rückgabe: {Fahrzeugname: Fahrername}
    """
    kandidaten = [n for n in dict.fromkeys(vorhandene or []) if n and n != NICHT_ZUGEORDNET]
    # Längste Tour zuerst: klassisches FFD – sie ist am schwersten unterzubringen.
    sortiert = sorted(zeilen, key=lambda z: z.get("dauer", 0), reverse=True)

    schichten: list = []      # je Fahrer: {"rest": s, "touren": [zeile, …]}
    for z in sortiert:
        for s in schichten:
            passt_zeitlich = not any(_ueberschneidet(z, t) for t in s["touren"])
            if passt_zeitlich and z.get("dauer", 0) <= s["rest"]:
                s["rest"] -= z.get("dauer", 0)
                s["touren"].append(z)
                break
        else:
            schichten.append({"rest": max(0, (arbeit_sek or 0) - z.get("dauer", 0)),
                              "touren": [z]})

    # Namen vergeben: erst die vorhandenen, dann „Fahrer N“ – und N so wählen, dass kein
    # bestehender Name doppelt entsteht.
    zuordnung = {}
    n = 0
    for i, s in enumerate(schichten):
        if i < len(kandidaten):
            name = kandidaten[i]
        else:
            n += 1
            while f"Fahrer {n}" in kandidaten:
                n += 1
            name = f"Fahrer {n}"
        for t in s["touren"]:
            if t.get("fahrzeug"):
                zuordnung[t["fahrzeug"]] = name
    return zuordnung


# Pause zwischen zwei Touren desselben Fahrers (Fahrzeugwechsel, Verschnaufen). Bewusst
# EINE benannte Zahl statt einer stillen 0: „nahtlos weiter“ wäre eine Behauptung über die
# Wirklichkeit, die niemand geprüft hat.
WECHSEL_SEK = 15 * 60


def schichten_bilden(zeilen, arbeit_sek: int, wechsel_sek: int = WECHSEL_SEK) -> list:
    """Echte Schichten: Touren hintereinander legen und die Abfahrt entsprechend verschieben.

    Das ist der Unterschied zu ``vorschlag()``: Der ordnet nur zu, was zeitlich ohnehin
    zusammenpasst – und solange alle Touren um 08:00 starten, passt gar nichts zusammen
    (je Tour ein Fahrer). Hier wird die zweite Tour eines Fahrers NACH HINTEN GESCHOBEN,
    bis sie hinter die erste passt. Genau dafür gibt es den Abfahrts-Anker.

    ZWEI ZIELE, IN DIESER REIHENFOLGE:
      1. so wenige Fahrer wie möglich  – die Kostenfrage,
      2. bei dieser Fahrerzahl möglichst GLEICHE Auslastung – die Gerechtigkeitsfrage.

    Erst First-Fit-Decreasing zu nehmen (längste Tour in die erste Schicht, die passt) erfüllt
    nur Ziel 1: Es füllt Schicht für Schicht bis zum Rand und lässt die letzte fast leer –
    gemessen 93 %, 91 %, 87 %, 87 % und dann 60 %. Deshalb wird hier zuerst die nötige
    Fahrerzahl bestimmt und dann jede Tour in die **bisher leerste** Schicht gelegt, die sie
    zeitlich noch aufnehmen kann (Least-Loaded). Gleiche Fahrerzahl, ausgeglichene Tage.

    Unverschiebbar sind Touren mit Sync-Übergabe: Ihre Uhrzeit hängt an der Partnertour
    (Präzedenz „Geber ≤ Nehmer“) – wer sie verschiebt, zerreißt die Übergabe. Sie behalten
    ihre Zeiten und werden nur um andere Touren herum eingeplant.

    Rückgabe: Liste von Schichten, je
        {"touren": [{"tour_id", "fahrzeug", "start", "ende", "dauer", "neuer_start"}], "summe"}
    ``neuer_start`` ist None, wenn die Tour bleibt, wo sie ist.
    """
    if not zeilen:
        return []

    tag_start = min((z.get("start", 0) for z in zeilen), default=0)
    tag_ende = tag_start + arbeit_sek if arbeit_sek else None

    # Untergrenze: So viele Fahrer braucht es mindestens, egal wie geschickt man verteilt.
    #
    # Der Deckel auf len(zeilen) ist KEINE Kosmetik: Steht die Arbeitszeit sehr niedrig
    # (kürzer als eine einzelne Tour), wird ⌈Σ Dauer ÷ Arbeitszeit⌉ größer als die Zahl der
    # Touren – 11 Touren, aber rechnerisch 15 Fahrer nötig. Dann lief `range(15, 12)` ins
    # Leere, die Funktion gab [] zurück, und der Aufrufer schrieb eine LEERE Fahrerzuordnung:
    # ein Klick auf „Schichten bilden“ löschte die ganze Mannschaft. Mehr Schichten als Touren
    # kann es ohnehin nie geben – eine Schicht ohne Tour ist kein Fahrer.
    summe = sum(z.get("dauer", 0) for z in zeilen)
    k_min = max(1, math.ceil(summe / arbeit_sek) if arbeit_sek else len(zeilen))
    k_min = min(k_min, len(zeilen))

    for k in range(k_min, len(zeilen) + 1):
        # ZWEI Startheuristiken, nicht eine. „Leerste Schicht zuerst“ verteilt schön
        # gleichmäßig, verstreut dabei aber die kurzen Touren auf alle Fahrer – und dann
        # kostet JEDE davon eine eigene Wechselzeit. „Erste passende Schicht“ (First-Fit)
        # sammelt die kurzen bei einem Fahrer, was Wechselzeiten spart und manchmal einen
        # ganzen Fahrer. Wer nur eine Heuristik probiert, verschenkt Lösungen, die es gibt.
        # Ausgeglichen wird hinterher ohnehin (siehe _ausgleichen).
        for heuristik in ("leerste", "erste"):
            mengen = _startverteilung(zeilen, k, tag_start, tag_ende, wechsel_sek, heuristik)
            if mengen is None:
                continue
            mengen = _ausgleichen(mengen, tag_start, tag_ende, wechsel_sek)
            return [{"touren": plan, "summe": sum(t["dauer"] for t in plan)}
                    for plan in sorted((_plane(m, tag_start, tag_ende, wechsel_sek)
                                        for m in mengen if m),
                                       key=lambda p: -sum(t["dauer"] for t in p))]
    return []


def _plane(menge, tag_start, tag_ende, wechsel_sek):
    """Legt die Touren EINER Schicht auf die Zeitachse. None, wenn sie nicht zusammenpassen.

    Sync-Touren bleiben, wo sie sind (ihre Uhrzeit hängt an der Partnertour). Jede flexible
    Tour bekommt den frühesten Start, an dem sie neben die bereits liegenden passt – auch in
    eine LÜCKE zwischen zwei fixen Touren, nicht nur hinten dran."""
    belegt = []      # [(start, ende)] – schon vergebene Zeiten dieser Schicht
    geplant = []

    for z in sorted((z for z in menge if z.get("sync")), key=lambda z: z.get("start", 0)):
        s, e = z.get("start", 0), z.get("ende", 0)
        # Auch zwischen zwei FESTEN Touren muss die Wechselzeit passen – wer um 11:59
        # zurückkommt, kann nicht um 12:03 wieder los, wenn das Beladen 15 min dauert.
        # Ohne diesen Abstand entstand ein Plan mit drei Minuten Pause, der auf dem Papier
        # aufging und in der Zentrale nicht.
        if any(e + wechsel_sek > b0 and b1 + wechsel_sek > s for b0, b1 in belegt):
            return None                 # zwei feste Übergaben zu dicht beieinander
        belegt.append((s, e))
        geplant.append({**_stopp(z), "neuer_start": None})

    for z in sorted((z for z in menge if not z.get("sync")),
                    key=lambda z: z.get("dauer", 0), reverse=True):
        dauer = z.get("dauer", 0)
        # Eine Tour, die ALLEIN schon länger dauert als der Arbeitstag, passt nirgendwo hinein –
        # gefahren werden muss sie trotzdem. Sie bekommt deshalb einen Fahrer für sich, und die
        # Überlast wird ausgewiesen (Auslastung > 100 %), statt die Tour zu verlieren. Ohne
        # diese Ausnahme lieferte die Verteilung bei EINER überlangen Tour gar nichts mehr.
        allein = not belegt and len(list(menge)) == 1
        # Mögliche Startzeiten: Tagesbeginn oder direkt nach einer belegten Tour (+ Wechsel).
        kandidaten = sorted({tag_start} | {e + wechsel_sek for _, e in belegt})
        platziert = False
        for start in kandidaten:
            ende = start + dauer
            if tag_ende and ende > tag_ende and not allein:
                # Die Kandidaten sind aufsteigend – alle späteren enden noch später.
                # ACHTUNG: Hier stand ein `break` mit einem `for … else: return None`
                # darunter. Das `break` übersprang das `else`, die Tour wurde weder
                # eingeplant NOCH als Fehlschlag gemeldet – sie verschwand lautlos aus der
                # Schicht und stand hinterher unter „kein Fahrer“. Deshalb ein ausdrückliches
                # Flag statt der for/else-Konstruktion.
                break
            # Abstand zu den Nachbarn: die Wechselzeit gilt auf BEIDEN Seiten.
            if any(ende + wechsel_sek > b0 and b1 + wechsel_sek > start for b0, b1 in belegt):
                continue
            belegt.append((start, ende))
            geplant.append({**_stopp(z), "start": start, "ende": ende,
                            "neuer_start": start if start != z.get("start") else None})
            platziert = True
            break
        if not platziert:
            return None                 # findet keinen Platz mehr an diesem Tag

    if len(geplant) != len(list(menge)):
        return None                     # Sicherheitsnetz: keine Tour darf unterwegs verloren gehen
    geplant.sort(key=lambda t: t["start"])
    return geplant


def _passt(menge, tag_start, tag_ende, wechsel_sek) -> bool:
    """Passen diese Touren in EINEN Arbeitstag – nacheinander, mit Wechselzeit dazwischen?

    Eine eigene Arbeitszeit-Prüfung braucht es nicht: `tag_ende` IST tag_start + Arbeitszeit,
    und die Touren einer Schicht liegen alle in diesem Fenster und überschneiden sich nicht.
    Wer hineinpasst, ist damit automatisch innerhalb der Arbeitszeit."""
    return _plane(menge, tag_start, tag_ende, wechsel_sek) is not None


def _startverteilung(zeilen, k, tag_start, tag_ende, wechsel_sek, heuristik="leerste"):
    """Erste, grobe Verteilung auf k Schichten (längste Tour zuerst).

    heuristik="leerste" – in die bisher leerste passende Schicht (gleichmäßig, aber die
                          kurzen Touren verteilen sich und kosten je eine Wechselzeit).
    heuristik="erste"   – in die erste passende Schicht (First-Fit: sammelt die kurzen
                          Touren bei einem Fahrer und spart dessen Wechselzeiten).
    """
    mengen = [[] for _ in range(k)]
    fixe = sorted((z for z in zeilen if z.get("sync")),
                  key=lambda z: z.get("dauer", 0), reverse=True)
    flex = sorted((z for z in zeilen if not z.get("sync")),
                  key=lambda z: z.get("dauer", 0), reverse=True)

    for z in fixe + flex:
        kandidaten = [m for m in mengen
                      if _passt(m + [z], tag_start, tag_ende, wechsel_sek)]
        if not kandidaten:
            return None
        if heuristik == "erste":
            kandidaten[0].append(z)
        else:
            min(kandidaten, key=lambda m: sum(x.get("dauer", 0) for x in m)).append(z)
    return mengen


def _guete(mengen) -> float:
    """Wie ungleich sind die Tage? Summe der quadratischen Abweichungen vom Mittel.

    Quadratisch, nicht max−min: Sonst zählt nur der Ausreißer, und ein Tausch, der zwei
    mittlere Schichten angleicht, sähe wertlos aus."""
    summen = [sum(z.get("dauer", 0) for z in m) for m in mengen if m]
    if not summen:
        return 0.0
    mittel = sum(summen) / len(summen)
    return sum((s - mittel) ** 2 for s in summen)


def _ausgleichen(mengen, tag_start, tag_ende, wechsel_sek, runden: int = 200):
    """Touren zwischen den Schichten verschieben und tauschen, bis die Tage gleich voll sind.

    Ohne diesen Schritt bleibt es bei „vorne voll, hinten leer“: Der Greedy füllt Schicht für
    Schicht und der letzte Fahrer bekommt die Reste (gemessen 84/82/81/76/**46** %). Die
    Fahrerzahl ändert sich hier NICHT – es wird nur umverteilt, was schon verteilt ist."""
    for _ in range(runden):
        beste = _guete(mengen)
        gewaehlt = None

        for i, voll in enumerate(mengen):
            for j, leer in enumerate(mengen):
                if i == j:
                    continue
                # a) eine Tour verschieben
                for z in voll:
                    if not _passt([x for x in leer] + [z], tag_start, tag_ende, wechsel_sek):
                        continue
                    probe = [list(m) for m in mengen]
                    probe[i].remove(z)
                    probe[j].append(z)
                    if not probe[i] or _passt(probe[i], tag_start, tag_ende, wechsel_sek):
                        g = _guete(probe)
                        if g < beste - 1e-9:
                            beste, gewaehlt = g, probe
                # b) zwei Touren tauschen (wenn Verschieben allein nicht passt)
                for z in voll:
                    for y in leer:
                        neu_i = [x for x in voll if x is not z] + [y]
                        neu_j = [x for x in leer if x is not y] + [z]
                        if not (_passt(neu_i, tag_start, tag_ende, wechsel_sek)
                                and _passt(neu_j, tag_start, tag_ende, wechsel_sek)):
                            continue
                        probe = [list(m) for m in mengen]
                        probe[i], probe[j] = neu_i, neu_j
                        g = _guete(probe)
                        if g < beste - 1e-9:
                            beste, gewaehlt = g, probe

        if gewaehlt is None:
            break                       # nichts verbessert sich mehr
        mengen = gewaehlt
    return mengen


def _stopp(z: dict) -> dict:
    return {"tour_id": z.get("tour_id"), "fahrzeug": z.get("fahrzeug", ""),
            "start": z.get("start", 0), "ende": z.get("ende", 0),
            "dauer": z.get("dauer", 0), "sync": bool(z.get("sync"))}


def schichten_fuer_fahrer(zeilen, fahrer: list, arbeit_sek: int,
                          wechsel_sek: int = WECHSEL_SEK) -> dict:
    """Verteilt die Touren auf EINE FESTE MANNSCHAFT mit individuellen Kapazitäten.

    Der Unterschied zu `schichten_bilden()`: Dort werden so viele Schichten gebildet, wie es
    braucht, und danach benannt – die Mannschaft wächst also nach Bedarf. Hier steht die
    Mannschaft fest (`fahrer` = [(Name, Tageskapazität in s)]), und jeder hat SEINEN
    Arbeitstag. Wer nur 20 Wochenstunden hat, ist nach 4 Stunden voll.

    Was nicht mehr hineinpasst, wird NICHT heimlich jemandem aufgedrückt und auch nicht
    stillschweigend fallen gelassen: Es steht in `offen` und muss vom Menschen entschieden
    werden (Aushilfe, Überstunden, andere Woche). Das ist der ehrliche Umgang mit einer
    Kapazitätsgrenze – ein Plan, den niemand fahren kann, ist kein Plan.

    Rückgabe: {"schichten": [{name, touren, summe, kapazitaet}], "offen": [Touren]}
    """
    if not fahrer:
        return {"schichten": [], "offen": list(zeilen)}

    tag_start = min((z.get("start", 0) for z in zeilen), default=0)
    # Wer mehr Kapazität hat, bekommt zuerst angeboten – sonst blockiert ein 4-Stunden-Fahrer
    # eine lange Tour, die nur er noch nehmen könnte, und sie fällt hinten heraus.
    schichten = [{"name": n, "kap": int(k), "touren": []}
                 for n, k in sorted(fahrer, key=lambda p: -p[1])]

    fixe = sorted((z for z in zeilen if z.get("sync")),
                  key=lambda z: z.get("dauer", 0), reverse=True)
    flex = sorted((z for z in zeilen if not z.get("sync")),
                  key=lambda z: z.get("dauer", 0), reverse=True)

    offen = []
    for z in fixe + flex:
        kandidaten = []
        for s in schichten:
            if _plane(s["touren"] + [z], tag_start, tag_start + s["kap"],
                      wechsel_sek) is not None:
                belegt = sum(x.get("dauer", 0) for x in s["touren"])
                # Relative Auslastung, nicht absolute Stunden: Ein Halbtagsfahrer mit 2 von
                # 4 Stunden ist genauso „halb voll“ wie ein Vollzeitfahrer mit 4 von 8.
                kandidaten.append(((belegt + z.get("dauer", 0)) / max(1, s["kap"]), s))
        if not kandidaten:
            offen.append(z)
            continue
        min(kandidaten, key=lambda p: p[0])[1]["touren"].append(z)

    ergebnis = []
    for s in schichten:
        plan = _plane(s["touren"], tag_start, tag_start + s["kap"], wechsel_sek) or []
        ergebnis.append({
            "name": s["name"],
            "touren": plan,
            "summe": sum(t["dauer"] for t in plan),
            "kapazitaet": s["kap"],
        })
    ergebnis.sort(key=lambda s: -s["summe"])
    return {"schichten": ergebnis, "offen": offen}


def schichten_namen(schichten: list, vorhandene: list | None = None) -> list:
    """Vergibt Fahrernamen an die Schichten (vorhandene zuerst) – gleiche Regel wie oben."""
    kandidaten = [n for n in dict.fromkeys(vorhandene or []) if n and n != NICHT_ZUGEORDNET]
    namen = []
    n = 0
    for i in range(len(schichten)):
        if i < len(kandidaten):
            namen.append(kandidaten[i])
        else:
            n += 1
            while f"Fahrer {n}" in kandidaten:
                n += 1
            namen.append(f"Fahrer {n}")
    return namen


def kennzahlen(gruppen: list, arbeit_sek: int) -> dict:
    """Kurzfassung für Kacheln: Zahl der Fahrer, Ø Auslastung, offene Touren, Konflikte."""
    echte = [g for g in gruppen if g["zugeordnet"]]
    offen = sum(len(g["touren"]) for g in gruppen if not g["zugeordnet"])
    konflikte = sum(len(g["konflikte"]) for g in echte)
    schnitt = (sum(g["auslastung"] for g in echte) / len(echte)) if echte else 0.0
    # Überlast gegen die KAPAZITÄT DES EINZELNEN messen, nicht gegen die globale Arbeitszeit:
    # Horst mit 20 Wochenstunden (= 4 h/Tag) ist bei 6 Stunden überlastet, auch wenn der
    # Standardtag 8 Stunden hat.
    ueberlastet = sum(1 for g in echte
                      if g.get("kapazitaet_sek", arbeit_sek)
                      and g["summe_dauer"] > g.get("kapazitaet_sek", arbeit_sek))
    return {
        "fahrer": len(echte),
        "touren_ohne_fahrer": offen,
        "konflikte": konflikte,
        "auslastung_schnitt": schnitt,
        "ueberlastet": ueberlastet,
        "untergrenze": math.ceil(
            sum(g["summe_dauer"] for g in gruppen) / arbeit_sek) if arbeit_sek else 0,
    }
