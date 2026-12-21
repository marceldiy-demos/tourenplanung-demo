#!/usr/bin/env python3
"""Zweiter Anlauf für die Adressen, die nur auf Ortsebene gefunden wurden.

Die Adressen des Betriebs sind auf Feldlänge abgekürzt und ohne Umlaute erfasst:

    MUSTERHAEUS. STR.95C     →  Musterhäuser Straße 95
    AEUSS.BEISPIELSTR.5-7    →  Äußere Beispielstraße 5
    MUSTERHEIMER S.97B       →  Musterheimer Straße 97

Die strukturierte Nominatim-Suche (street=…) scheitert daran und fällt auf den
Ortsmittelpunkt zurück – der Kunde landet dann irgendwo im Zentrum, und die Route dorthin ist
frei erfunden. Deshalb hier ein zweiter Versuch mit AUFBEREITETEM Text und der freien Suche
(`q=`), die Nominatim deutlich unschärfer auswerten darf.

Was NICHT passiert: Raten. Wer auch so nicht gefunden wird, behält seinen Ortsmittelpunkt –
und wird am Ende namentlich aufgelistet, damit jemand die Adresse von Hand nachträgt.

    python3 scripts/geo_nachbessern.py [--schreiben]
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
KUNDEN = REPO / "daten" / "kunden.csv"
CACHE = REPO / "daten" / "geocache.json"

# Nur die eindeutigen, häufigen Kürzel – keine Fantasie-Expansionen.
ERSETZUNGEN = [
    (r"\bSTR\.?\b", "Strasse"), (r"\bS\.\s*(?=\d)", "Strasse "),
    (r"\bSTRASSE\b", "Strasse"), (r"\bPL\.?\b", "Platz"), (r"\bWEG\b", "Weg"),
    (r"\bA\.\s*MAIN\b", "am Main"), (r"\bAEUSS\.?\b", "Äußere"),
    (r"\bB\.\b", "Bei"), (r"\bST\.\b", "Sankt"),
]
UMLAUTE = [("AE", "ä"), ("OE", "ö"), ("UE", "ü"), ("SS", "ß")]


def lesbar(text: str) -> str:
    """Aus der abgekürzten Schreibweise etwas machen, das ein Geocoder versteht."""
    s = " " + text.strip() + " "
    for muster, ersatz in ERSETZUNGEN:
        s = re.sub(muster, ersatz, s, flags=re.IGNORECASE)
    s = s.replace(".", " ")
    s = re.sub(r"\s+", " ", s).strip()
    # Umlaute nur im Wortinneren zurückholen (UE → ü im Wortinneren, aber nicht in „AEUSSERE“,
    # das oben schon ersetzt wurde). Kleinschreibung erst danach, sonst greift die Regel nicht.
    wort = []
    for teil in s.split(" "):
        t = teil.capitalize()
        for a, b in UMLAUTE:
            t = re.sub(a, b, t, flags=re.IGNORECASE) if len(t) > 3 else t
        wort.append(t)
    return " ".join(wort)


def hausnummer(strasse: str) -> str:
    """„95C“ → „95“, „5-7“ → „5“. Ein Bereich ist keine Adresse, die erste Nummer schon."""
    m = re.search(r"(\d+)", strasse)
    return m.group(1) if m else ""


def suche(strasse: str, plz: str, ort: str):
    text = f"{lesbar(strasse)}, {plz} {lesbar(ort)}, Deutschland"
    url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
        {"q": text, "format": "json", "limit": "1", "addressdetails": "1"})
    req = urllib.request.Request(url, headers={"User-Agent": "OpenTour/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as antwort:
            treffer = json.load(antwort)
    except Exception:  # noqa: BLE001
        return None, text
    if not treffer:
        return None, text
    t = treffer[0]
    adresse = t.get("address") or {}
    # Nur akzeptieren, wenn Nominatim wirklich eine STRASSE erkannt hat – sonst haben wir
    # bloß wieder den Ortsmittelpunkt und würden ihn als Treffer verbuchen.
    genau = bool(adresse.get("road") or adresse.get("house_number"))
    return {"lat": float(t["lat"]), "lon": float(t["lon"]), "genau": genau,
            "gefunden": t.get("display_name", "")[:70]}, text


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--schreiben", action="store_true",
                    help="Treffer in daten/kunden.csv und den Cache übernehmen")
    args = ap.parse_args()

    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    rows = list(csv.DictReader(open(KUNDEN, encoding="utf-8-sig")))

    # Adressen, die beim ersten Lauf NICHT genau getroffen wurden.
    offen = {}
    for r in rows:
        s = f"{r['strasse']}|{r['plz']}|{r['ort']}".upper()
        eintrag = cache.get(s) or {}
        if not eintrag.get("genau"):
            offen[s] = r
    print(f"{len(offen)} Adresse(n) ohne Straßentreffer – zweiter Anlauf:\n")

    besser, bleibt = {}, []
    for i, (s, r) in enumerate(offen.items(), 1):
        treffer, text = suche(r["strasse"], r["plz"], r["ort"])
        if treffer and treffer["genau"]:
            besser[s] = treffer
            print(f"  ✓ {r['strasse']:24} → {text:44} → {treffer['gefunden']}")
        else:
            bleibt.append(r)
            print(f"  · {r['strasse']:24} → {text:44} → weiterhin nur Ortsmitte")
        time.sleep(1.1)

    print()
    print(f"{len(besser)} verbessert · {len(bleibt)} bleiben auf Ortsmitte")
    if not args.schreiben:
        print("(Probelauf – mit --schreiben übernehmen)")
        return 0

    for s, t in besser.items():
        cache[s] = {"lat": t["lat"], "lon": t["lon"], "genau": True}
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")

    felder = list(rows[0].keys())
    treffer_je_zeile = 0
    for r in rows:
        s = f"{r['strasse']}|{r['plz']}|{r['ort']}".upper()
        if s in besser:
            r["lat"], r["lon"] = f"{besser[s]['lat']:.6f}", f"{besser[s]['lon']:.6f}"
            treffer_je_zeile += 1
    with open(KUNDEN, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=felder)
        w.writeheader()
        w.writerows(rows)
    print(f"daten/kunden.csv aktualisiert ({treffer_je_zeile} Stopps neu verortet)")
    if bleibt:
        print("\nBitte von Hand prüfen (stehen weiterhin auf der Ortsmitte):")
        for r in bleibt:
            print(f"  {r['kundennr']:12} {r['name'][:26]:28} {r['strasse']}, "
                  f"{r['plz']} {r['ort']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
