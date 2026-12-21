#!/usr/bin/env python3
"""Importiert die echte Tourenplanung des Betriebs (Excel) nach daten/kunden.csv + fahrzeuge.csv.

    python3 scripts/import_excel.py --excel /pfad/Tourenplanung.xlsx

DAS MODELL (nach dem Gespräch mit dem Betriebsleiter, 13.07.2026 – es ersetzt das vom Vormittag):

  * EIN KUNDE = EINE ZEILE. Die Spalte `bedarf` bedeutet: **wie oft dieser Kunde pro Tag
    beliefert wird** (1…4). Sie ist KEINE Liefermenge mehr. Mehrere Excel-Zeilen werden
    also zu EINEM Kunden – die Zahl der Zeilen je Kundennummer IST der Bedarf.
  * RUNDEN statt Zeitfenster: Runde 1 fährt ALLE Kunden, Runde 2 nur die mit bedarf ≥ 2,
    Runde 3 die mit ≥ 3, Runde 4 die mit ≥ 4. Die Abfahrtszeiten stehen in der `.env`
    (RUNDE_1_START …), nicht am Kunden.
  * PRIO (1/2/3) steuert die Reihenfolge INNERHALB einer Tour: erst alle Prio-1-Kunden, dann
    Prio 2, dann Prio 3. Die Excel enthält keine Prios – die Spalte wird mit dem Default
    (`--prio`, Standard 2 = normal) angelegt und vom Betrieb nachgetragen.
  * LADEKAPAZITÄT SPIELT KEINE ROLLE (Aussage des Betriebs) – die Fahrzeuge bekommen keine Kapazität
    mehr zugewiesen, die Dimension fällt aus dem Solver.

WICHTIG – DER IST-PLAN WIRD NICHT ÜBERNOMMEN: In der Excel steht, welcher Wagen den Kunden in
welcher Runde anfährt. Ein großer Teil der Kunden passt dabei NICHT zur neuen Regel (etwa ein
Kunde, der einmal täglich beliefert wird – aber heute in Runde 3, nicht in Runde 1). Das ist
der historisch gewachsene Plan, den die Optimierung ersetzen soll. Übernommen werden nur:
Kunde, Adresse und die ZAHL der Belieferungen.

Was die Datei nicht enthält:
  * Koordinaten – per Nominatim aus der Adresse, mit Cache (`daten/geocache.json`).
  * Übergabepunkte – gibt es nicht; die Datei wird geleert (Kopfzeile bleibt).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DATEN = REPO / "daten"
CACHE = DATEN / "geocache.json"

# `bedarf` = ANZAHL BELIEFERUNGEN pro Tag (1…4), NICHT die Menge. `prio` = 1/2/3 (1 zuerst).
#
# ⚠ DIESE LISTE MUSS ZU `KUNDEN_SPALTEN` IN gui/app_gui.py PASSEN.
#
# Sie tat es nicht: `spielraum_min` fehlte hier. Ein Import aus der Excel-Datei des Betriebs – der dokumentierte
# Weg, die Stammdaten zu erneuern – hätte die Spalte und damit JEDE ausgehandelte Zusage
# lautlos aus daten/kunden.csv geworfen. Ohne Backup, ohne Meldung. Der nächste Solverlauf hätte
# mit den harten Rundenfristen gerechnet und genau die Kunden als „Zusage gebrochen" gemeldet,
# mit denen gerade gesprochen worden war.
KUNDEN_SPALTEN = [
    "kundennr", "name", "strasse", "plz", "ort", "bedarf", "prio",
    "split", "split_teil1", "split_teil2", "lat", "lon",
    "zeitfenster_von", "zeitfenster_bis", "fix_ankunft",
    "spielraum_min",
]
# Keine Spalte `kapazitaet` mehr: Die Ladung begrenzt laut Betrieb nichts (Etappe 1 des Umbaus).
FAHRZEUGE_SPALTEN = ["name", "fahrer", "anker_typ", "anker_zeit", "gesperrt"]
SYNC_SPALTEN = ["name", "lat", "lon", "ziel_kundennr", "menge"]


def lies_excel(pfad: Path) -> list:
    import openpyxl
    wb = openpyxl.load_workbook(pfad, data_only=True)
    ws = wb[wb.sheetnames[0]]
    kopf = [str(c or "").strip().lower() for c in next(ws.iter_rows(values_only=True))]
    idx = {name: kopf.index(name) for name in
           ("wagen", "tour", "folge", "kunde", "name", "straße", "plz", "ort") if name in kopf}
    fehlend = {"wagen", "tour", "kunde", "name", "straße", "plz", "ort"} - set(idx)
    if fehlend:
        sys.exit(f"FEHLER: Spalten fehlen in der Excel: {sorted(fehlend)} (gefunden: {kopf})")

    zeilen = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row[idx["kunde"]]:
            continue
        zeilen.append({
            "wagen": row[idx["wagen"]],
            "tag": row[idx["tour"]],
            "folge": row[idx.get("folge", 0)] if "folge" in idx else None,
            "kundennr": str(row[idx["kunde"]]).strip(),
            "name": str(row[idx["name"]] or "").strip(),
            "strasse": str(row[idx["straße"]] or "").strip(),
            "plz": str(row[idx["plz"]] or "").strip(),
            "ort": str(row[idx["ort"]] or "").strip(),
        })
    return zeilen


def geokodiere(kunden: list, pause: float = 1.1) -> dict:
    """Adresse → (lat, lon) per Nominatim, mit Cache. Fehlschläge bleiben leer (kein Raten)."""
    cache = {}
    if CACHE.exists():
        try:
            cache = json.loads(CACHE.read_text(encoding="utf-8"))
        except ValueError:
            cache = {}

    offen = [k for k in kunden if _schluessel(k) not in cache]
    print(f"Geokodierung: {len(kunden) - len(offen)} aus dem Cache, {len(offen)} neu "
          f"(~{len(offen) * pause / 60:.1f} min – Nominatim erlaubt 1 Anfrage/Sekunde)")

    for i, k in enumerate(offen, 1):
        s = _schluessel(k)
        cache[s] = _nominatim(k) or {}
        if i % 20 == 0 or i == len(offen):
            print(f"  {i}/{len(offen)} … {k['ort']}")
            CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
        time.sleep(pause)

    CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    return cache


def _schluessel(k: dict) -> str:
    return f"{k['strasse']}|{k['plz']}|{k['ort']}".upper()


def _nominatim(k: dict):
    """Erst die volle Adresse, dann (falls erfolglos) nur Ort+PLZ – besser der Ortsmittelpunkt
    als gar kein Punkt. Der Unterschied wird in der Ausgabe vermerkt."""
    versuche = [
        {"street": k["strasse"], "postalcode": k["plz"], "city": k["ort"], "country": "de"},
        {"postalcode": k["plz"], "city": k["ort"], "country": "de"},
    ]
    for nr, params in enumerate(versuche):
        params = {**params, "format": "json", "limit": "1"}
        url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"User-Agent": "OpenTour/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=20) as antwort:
                treffer = json.load(antwort)
        except Exception:  # noqa: BLE001 – eine kaputte Antwort darf den Import nicht killen
            time.sleep(2)
            continue
        if treffer:
            return {"lat": float(treffer[0]["lat"]), "lon": float(treffer[0]["lon"]),
                    "genau": nr == 0}
        time.sleep(1.1)
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--excel", type=Path, required=True)
    ap.add_argument("--prio", type=int, default=2, choices=(1, 2, 3),
                    help="Prio-Stufe für alle Kunden, solange die Stammdaten keine liefern (Default 2).")
    ap.add_argument("--kein-geo", action="store_true", help="Geokodierung überspringen")
    args = ap.parse_args()

    zeilen = lies_excel(args.excel)

    # DER BEDARF IST DIE ZAHL DER ZEILEN je Kundennummer: Wer viermal in der Excel steht, wird
    # viermal am Tag beliefert. Alles andere aus der Excel (welcher Wagen, welche Runde, welche
    # Folge) ist der ALTE Plan – genau der, den die Optimierung ersetzen soll.
    bedarf = Counter(z["kundennr"] for z in zeilen)
    kunden: dict = {}
    for z in zeilen:
        kunden.setdefault(z["kundennr"], z)

    print(f"Excel gelesen: {len(zeilen)} Belieferungen · {len(kunden)} Kunden · "
          f"{len({z['wagen'] for z in zeilen})} Wagen")
    print("Bedarf (Belieferungen pro Tag): "
          + " · ".join(f"{n}×: {sum(1 for b in bedarf.values() if b == n)} Kunden"
                       for n in sorted(set(bedarf.values()))))
    print("Daraus die Runden: "
          + " · ".join(f"Runde {k}: {sum(1 for b in bedarf.values() if b >= k)} Kunden"
                       for k in range(1, max(bedarf.values()) + 1)))

    liste = list(kunden.values())
    geo = {} if args.kein_geo else geokodiere(liste)

    # DIE AUSGEHANDELTEN SPIELRÄUME ÜBERLEBEN DEN IMPORT.
    #
    # `spielraum_min` steht in KEINER Excel vom Betrieb – die Angabe entsteht in der App, wenn mit
    # einem Kunden eine spätere Lieferzeit vereinbart wurde. Ein Import darf sie deshalb nicht
    # „nicht finden und leer lassen", sondern muss sie aus der bestehenden kunden.csv
    # FORTSCHREIBEN. Zugeordnet über die `kundennr` – die einzige Identität, die einen Import
    # überlebt (der `ref_key` ist eine Zeilennummer, und Namen kommen doppelt vor).
    alt_spielraum = {}
    alt_pfad = DATEN / "kunden.csv"
    if alt_pfad.exists():
        try:
            # Das Skript wird als `python3 scripts/import_excel.py` gestartet – dann liegt
            # `scripts/` im Pfad, nicht die Repo-Wurzel.
            if str(REPO) not in sys.path:
                sys.path.insert(0, str(REPO))
            from common import csvlesen
            for zeile in csvlesen.lies(alt_pfad):
                nr = str(zeile.get("kundennr") or "").strip()
                wert = str(zeile.get("spielraum_min") or "").strip()
                if nr and wert and wert != "0":
                    alt_spielraum[nr] = wert
        except Exception as exc:                                  # noqa: BLE001
            # NICHT weiterlaufen, als wäre nichts: Ein stiller Verlust der Zusagen ist genau
            # das, was diese Fortschreibung verhindern soll.
            print(f"✖ Die bestehende kunden.csv konnte nicht gelesen werden ({exc}). "
                  f"Der Import würde alle vereinbarten Spielräume verlieren – abgebrochen.",
                  file=sys.stderr)
            return 2
    if alt_spielraum:
        print(f"{len(alt_spielraum)} vereinbarte Spielräume aus der bestehenden kunden.csv "
              f"übernommen.")

    ohne, ungenau = [], []
    DATEN.mkdir(parents=True, exist_ok=True)
    with open(DATEN / "kunden.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(KUNDEN_SPALTEN)
        for z in sorted(liste, key=lambda z: z["kundennr"]):
            treffer = geo.get(_schluessel(z)) or {}
            if not treffer:
                ohne.append(z)
            elif not treffer.get("genau"):
                ungenau.append(z)
            w.writerow([
                z["kundennr"], z["name"], z["strasse"], z["plz"], z["ort"],
                bedarf[z["kundennr"]],        # = Anzahl Belieferungen pro Tag
                args.prio,
                "", "", "",                   # split, split_teil1/2 (in den echten Daten leer)
                treffer.get("lat", ""), treffer.get("lon", ""),
                "", "", "",                   # Zeitfenster/fix_ankunft: die Runden regeln die Zeit
                alt_spielraum.get(str(z["kundennr"]).strip(), ""),
            ])

    wagen = sorted({z["wagen"] for z in zeilen}, key=lambda x: (isinstance(x, str), x))
    with open(DATEN / "fahrzeuge.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(FAHRZEUGE_SPALTEN)
        for nr in wagen:
            # Keine Kapazität mehr: Die Ladung begrenzt laut Betrieb nichts.
            # Spalten: name, fahrer, anker_typ, anker_zeit, gesperrt
            w.writerow([f"Wagen {nr}", "", "", "", ""])

    with open(DATEN / "uebergabepunkte.csv", "w", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerow(SYNC_SPALTEN)

    print()
    print(f"geschrieben: daten/kunden.csv ({len(liste)} Kunden, bedarf = Belieferungen/Tag, "
          f"prio = {args.prio}) · daten/fahrzeuge.csv ({len(wagen)} Wagen, ohne Kapazität) · "
          f"daten/uebergabepunkte.csv (leer)")
    print("Die Abfahrtszeiten der Runden stehen in der .env (RUNDE_1_START …), nicht am Kunden.")
    if ungenau:
        print(f"WARNUNG: {len(ungenau)} Adresse(n) nur auf ORTSEBENE verortet "
              f"(Straße abgekürzt): "
              + ", ".join(f"{k['kundennr']} {k['strasse']}" for k in ungenau[:5]))
    if ohne:
        print(f"WARNUNG: {len(ohne)} Adresse(n) OHNE Koordinaten – nicht planbar: "
              + ", ".join(f"{k['kundennr']} {k['ort']}" for k in ohne[:5]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
