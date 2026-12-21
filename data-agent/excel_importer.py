#!/usr/bin/env python3
"""excel_importer.py – WP1 Daten-Agent: Import editierbarer Daten in die DB.

Liest die vom Nutzer/der GUI gepflegten Dateien aus ``daten/``:
    daten/kunden.csv           (Pflichtspalten s. SPALTEN + optional prio/split/lat/lon)
    daten/fahrzeuge.csv        (name, fahrer, anker_typ, anker_zeit, gesperrt)
    daten/uebergabepunkte.csv  (name, lat, lon, ziel_kundennr, menge)
und schreibt sie in die Datenbank (apply_schema + Inserts, geom aus lat/lon).
Alternativ kann die Kundenliste aus einer echten Excel-Datei kommen (--excel,
openpyxl) – gleiches Spaltenschema (1:1-Umschaltung).

DAS MODELL (Runden, seit 13.07.2026):
  * ``bedarf`` = wie OFT ein Kunde pro Tag beliefert wird (1…MAX_RUNDEN) – KEINE Menge.
    Runde k fährt alle Kunden mit bedarf >= k.
  * ``prio`` (1/2/3) steuert die Reihenfolge innerhalb einer Tour (Default 2 = normal).
  * Die Fahrzeuge haben KEINE Ladekapazität mehr: Die Ladung begrenzt laut Betrieb nichts.

Fehlende Koordinaten -> geocode_ok=FALSE + Warnung (Datensatz wird übersprungen,
Lauf läuft weiter – der vorgesehene Fehlerfall). Geocoding macht die GUI (Adresse->Koord.).
Nicht-numerische Werte in Zahlenfeldern (bedarf/prio/menge/split_teil*/lat/lon,
z. B. Tippfehler 'zehn' statt '10') lassen den Import ebenfalls NICHT abstürzen:
Default wird verwendet, eine Warnung landet in der warnungen-Liste, der Lauf läuft weiter.

Aufruf (im App-Container):
    python data-agent/excel_importer.py               # importiert daten/*.csv
    python data-agent/excel_importer.py --excel kunden.xlsx
"""
from __future__ import annotations

import argparse
import csv
import os
import sys

_REPO_WURZEL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_WURZEL not in sys.path:
    sys.path.insert(0, _REPO_WURZEL)

import config  # noqa: E402
from common import db as dbmod  # noqa: E402
from common import nodes as nk  # noqa: E402

DATEN_DIR = os.path.join(_REPO_WURZEL, "daten")

# --- Spaltenvertrag der Kunden-Importdatei (Doku + Prüfung) ---------------
SPALTEN = {
    "kundennr": {"pflicht": True, "ziel": "customers.kundennr", "beschreibung": "Eindeutige Kundennummer (Text)."},
    "name": {"pflicht": True, "ziel": "customers.name", "beschreibung": "Kunden-/Firmenname."},
    "strasse": {"pflicht": True, "ziel": "customers.strasse", "beschreibung": "Straße inkl. Hausnummer."},
    "plz": {"pflicht": True, "ziel": "customers.plz", "beschreibung": "Postleitzahl (Text)."},
    "ort": {"pflicht": True, "ziel": "customers.ort", "beschreibung": "Ort/Gemeinde."},
    "bedarf": {"pflicht": True, "ziel": "customers.bedarf", "beschreibung": "Anzahl Belieferungen pro Tag (1…4). KEINE Menge."},
    "prio": {"pflicht": False, "ziel": "customers.prio", "beschreibung": "Reihenfolge in der Tour: 1 zuerst … 3 zuletzt (Default 2)."},
    "split": {"pflicht": False, "ziel": "customers.split_erforderlich", "beschreibung": "'ja' = muss von 2 Fahrzeugen beliefert werden."},
    "split_teil1": {"pflicht": False, "ziel": "customers.split_teil1", "beschreibung": "Split-Teil 1 (ohne Mengen-Bedeutung, s. Runden-Modell)."},
    "split_teil2": {"pflicht": False, "ziel": "customers.split_teil2", "beschreibung": "Split-Teil 2 (ohne Mengen-Bedeutung, s. Runden-Modell)."},
    "lat": {"pflicht": False, "ziel": "customers.lat", "beschreibung": "Breitengrad (leer -> geocode_ok=FALSE)."},
    "lon": {"pflicht": False, "ziel": "customers.lon", "beschreibung": "Längengrad."},
    "zeitfenster_von": {"pflicht": False, "ziel": "customers.zeitfenster_von", "beschreibung": "Frühestens anliefern, HH:MM (leer = keine Bedingung)."},
    "zeitfenster_bis": {"pflicht": False, "ziel": "customers.zeitfenster_bis", "beschreibung": "Spätestens anliefern, HH:MM."},
    "fix_ankunft": {"pflicht": False, "ziel": "customers.fix_ankunft", "beschreibung": "Exakte Ankunftszeit, HH:MM (enger als das Fenster)."},
}
PFLICHT_SPALTEN = [n for n, i in SPALTEN.items() if i["pflicht"]]
OPTIONAL_SPALTEN = [n for n, i in SPALTEN.items() if not i["pflicht"]]


def pruefe_spalten(vorhandene):
    vorhanden = {str(s).strip().lower() for s in vorhandene}
    return [s for s in PFLICHT_SPALTEN if s not in vorhanden]


def beschreibe_schema():
    zeilen = ["Import-Zielschema (Spalte -> Zielfeld : Beschreibung)"]
    for name, info in SPALTEN.items():
        mark = "PFLICHT " if info["pflicht"] else "optional"
        zeilen.append(f"  [{mark}] {name:16s} -> {info['ziel']:28s} : {info['beschreibung']}")
    return "\n".join(zeilen)


# --- Hilfsfunktionen -------------------------------------------------------

def _int(wert, default=None, *, feld=None, bezug=None, warnungen=None):
    """Wert robust in int wandeln.

    Ein nicht-numerischer Wert (Tippfehler wie 'zehn' statt '10') lässt den
    Import NICHT abstürzen: ``default`` wird zurückgegeben und – falls
    ``warnungen`` übergeben wurde – eine Warnung mit Spalte/Bezug/Rohwert
    angehängt (gleiches Muster wie bei fehlenden Koordinaten).
    """
    s = str(wert).strip() if wert is not None else ""
    if s in ("", "None"):
        return default
    try:
        return int(float(s))
    except ValueError:
        if warnungen is not None:
            ort = f" bei {bezug}" if bezug else ""
            warnungen.append(f"Ungültiger Zahlenwert '{wert}' in Spalte '{feld or '?'}'{ort} "
                             f"– verwende Default {default!r}.")
        return default


def _float(wert, *, feld=None, bezug=None, warnungen=None):
    """Wert robust in float wandeln (Fehlerverhalten wie _int, Default ist None)."""
    s = str(wert).strip() if wert is not None else ""
    if s in ("", "None"):
        return None
    try:
        return float(s)
    except ValueError:
        if warnungen is not None:
            ort = f" bei {bezug}" if bezug else ""
            warnungen.append(f"Ungültiger Zahlenwert '{wert}' in Spalte '{feld or '?'}'{ort} "
                             f"– wird wie fehlend behandelt.")
        return None


def _ja(wert):
    return str(wert).strip().lower() in ("ja", "true", "1", "x", "yes")


def _norm_kunde(row: dict, warnungen: list | None = None) -> dict:
    """Eine Kundenzeile (dict mit Spaltennamen) auf DB-Felder normalisieren.

    ``bedarf`` = Anzahl Belieferungen pro Tag (1…MAX_RUNDEN), KEINE Menge.
    JEDER Ersatz durch den Default wird gemeldet: ``_int`` schweigt bei einem LEEREN
    Feld (nur Text löst dort eine Warnung aus) – genau deshalb sind die Fahrzeuge mit
    Kapazität 0 nie aufgefallen. Das darf sich beim Bedarf nicht wiederholen.
    """
    kundennr = str(row.get("kundennr", "")).strip()
    bezug = f"Kunde '{kundennr}'"

    roh_bedarf = row.get("bedarf")
    bedarf = _int(roh_bedarf, 1, feld="bedarf", bezug=bezug, warnungen=warnungen)
    if str(roh_bedarf if roh_bedarf is not None else "").strip() in ("", "None"):
        if warnungen is not None:
            warnungen.append(f"{bezug}: Spalte 'bedarf' ist leer – setze 1 "
                             f"(= eine Belieferung pro Tag).")
    elif bedarf < 1:
        if warnungen is not None:
            warnungen.append(f"{bezug}: bedarf={bedarf} ist kleiner als 1 – setze 1. "
                             f"'bedarf' zählt die Belieferungen pro Tag; 0 hieße: fährt in "
                             f"keiner Runde.")
        bedarf = 1
    elif bedarf > config.MAX_RUNDEN:
        if warnungen is not None:
            warnungen.append(f"{bezug}: bedarf={bedarf} übersteigt MAX_RUNDEN "
                             f"({config.MAX_RUNDEN}) – Wert bleibt stehen, es gibt aber nur "
                             f"{config.MAX_RUNDEN} Runden.")

    roh_prio = row.get("prio")
    prio = _int(roh_prio, 2, feld="prio", bezug=bezug, warnungen=warnungen)
    if not 1 <= prio <= 3:
        if warnungen is not None:
            warnungen.append(f"{bezug}: prio={roh_prio!r} liegt nicht in 1…3 – "
                             f"setze 2 (normal).")
        prio = 2

    split = _ja(row.get("split"))
    t1 = _int(row.get("split_teil1"), feld="split_teil1", bezug=bezug, warnungen=warnungen)
    t2 = _int(row.get("split_teil2"), feld="split_teil2", bezug=bezug, warnungen=warnungen)
    lat = _float(row.get("lat"), feld="lat", bezug=bezug, warnungen=warnungen)
    lon = _float(row.get("lon"), feld="lon", bezug=bezug, warnungen=warnungen)

    # Zeitbedingungen ('HH:MM' → Sek. ab Mitternacht). Bis zum Zeitmodell wurden diese
    # Spalten zwar im Import-Schema versprochen, aber nie geschrieben.
    zf_von = nk.hhmm_sek(row.get("zeitfenster_von"))
    zf_bis = nk.hhmm_sek(row.get("zeitfenster_bis"))
    fix_an = nk.hhmm_sek(row.get("fix_ankunft"))
    for feld, roh, wert in (("zeitfenster_von", row.get("zeitfenster_von"), zf_von),
                            ("zeitfenster_bis", row.get("zeitfenster_bis"), zf_bis),
                            ("fix_ankunft", row.get("fix_ankunft"), fix_an)):
        if wert is None and str(roh or "").strip() and warnungen is not None:
            warnungen.append(f"{bezug}: {feld}={roh!r} ist keine Uhrzeit (HH:MM) – ignoriert.")

    return {
        "kundennr": kundennr,
        "name": str(row.get("name", "")).strip(),
        "strasse": str(row.get("strasse", "")).strip(),
        "plz": str(row.get("plz", "")).strip(),
        "ort": str(row.get("ort", "")).strip(),
        "bedarf": bedarf,
        "prio": prio,
        "split_erforderlich": split,
        "split_teil1": t1 if split else None,
        "split_teil2": t2 if split else None,
        "lat": lat, "lon": lon,
        "geocode_ok": lat is not None and lon is not None,
        "zeitfenster_von": zf_von,
        "zeitfenster_bis": zf_bis,
        "fix_ankunft": fix_an,
        # Minuten, leer/ungültig = 0. Die EINZIGE Angabe, die eine Zusage LOCKERT.
        "spielraum_min": _spielraum_min(row.get("spielraum_min")),
    }


def _spielraum_min(roh) -> int:
    """`spielraum_min`: Wie viel SPÄTER als zugesagt darf dieser Kunde beliefert werden?
    Leer, unlesbar oder negativ = 0 (die Zusage der Runde gilt hart)."""
    if roh is None or str(roh).strip() == "":
        return 0
    try:
        m = int(float(str(roh).replace(",", ".").strip()))
    except (TypeError, ValueError):
        return 0
    return max(0, m)


def _norm_fahrzeug(row: dict, warnungen: list | None = None) -> dict:
    """Eine Fahrzeugzeile auf DB-Felder normalisieren – inklusive Zeitanker.
    Der Anker hängt am Fahrzeug, weil die Tour-Zuordnung erst im Solver entsteht.
    Eine Ladekapazität gibt es nicht mehr (die Ladung begrenzt laut Betrieb nichts)."""
    name = str(row.get("name", "")).strip()
    bezug = f"Fahrzeug '{name}'"

    typ = str(row.get("anker_typ") or "").strip().lower()
    zeit = nk.hhmm_sek(row.get("anker_zeit"))
    if typ and typ not in ("abfahrt", "rueckkehr"):
        if warnungen is not None:
            warnungen.append(f"{bezug}: anker_typ={typ!r} unbekannt (abfahrt|rueckkehr) – ignoriert.")
        typ = ""
    if typ and zeit is None:
        if warnungen is not None:
            warnungen.append(f"{bezug}: Anker '{typ}' ohne gültige Uhrzeit "
                             f"(anker_zeit={row.get('anker_zeit')!r}) – ignoriert.")
        typ = ""
    if not typ:
        zeit = None

    return {
        "name": name,
        "anker_typ": typ or None,
        "anker_zeit_sek": zeit,
        "gesperrt": _ja(row.get("gesperrt")),
    }


def _lies_csv(pfad):
    if not os.path.exists(pfad):
        return []
    with open(pfad, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def lies_kunden_excel(pfad):
    """Kundenliste aus echter Excel-Datei (openpyxl). Erste Zeile = Kopf."""
    from openpyxl import load_workbook
    wb = load_workbook(pfad, read_only=True, data_only=True)
    ws = wb.active
    zeilen = list(ws.iter_rows(values_only=True))
    if not zeilen:
        return []
    kopf = [str(c).strip().lower() if c is not None else "" for c in zeilen[0]]
    return [dict(zip(kopf, r)) for r in zeilen[1:] if any(c is not None for c in r)]


# --- Import ----------------------------------------------------------------

def importiere(kunden_rows, fahrzeuge_rows, sync_rows):
    fehlend = pruefe_spalten(kunden_rows[0].keys()) if kunden_rows else PFLICHT_SPALTEN
    if fehlend:
        raise ValueError(f"Kundendaten: Pflichtspalten fehlen: {', '.join(fehlend)}\n"
                         f"{beschreibe_schema()}")

    warnungen = []
    kunden = [_norm_kunde(r, warnungen) for r in kunden_rows]
    conn = dbmod.connect()
    try:
        dbmod.apply_schema(conn)
        with conn.cursor() as cur:
            # Fahrzeuge (ohne Ladekapazität – die Ladung begrenzt laut Betrieb nichts)
            for r in fahrzeuge_rows:
                fz = _norm_fahrzeug(r, warnungen)
                cur.execute(
                    "INSERT INTO vehicles (name, anker_typ, anker_zeit_sek, gesperrt) "
                    "VALUES (%s,%s,%s,%s)",
                    (fz["name"], fz["anker_typ"], fz["anker_zeit_sek"], fz["gesperrt"]))
            # Kunden (geom aus lat/lon; ohne Koordinaten -> geocode_ok=FALSE)
            kundennr_zu_id = {}
            n_ok = 0
            for k in kunden:
                if k["geocode_ok"]:
                    cur.execute(
                        "INSERT INTO customers (kundennr,name,strasse,plz,ort,lat,lon,geom,"
                        "bedarf,prio,split_erforderlich,split_teil1,split_teil2,"
                        "zeitfenster_von,zeitfenster_bis,fix_ankunft,spielraum_min,geocode_ok) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,ST_SetSRID(ST_MakePoint(%s,%s),4326),"
                        "%s,%s,%s,%s,%s,%s,%s,%s,%s,TRUE) RETURNING id",
                        (k["kundennr"], k["name"], k["strasse"], k["plz"], k["ort"],
                         k["lat"], k["lon"], k["lon"], k["lat"],
                         k["bedarf"], k["prio"], k["split_erforderlich"],
                         k["split_teil1"], k["split_teil2"],
                         k["zeitfenster_von"], k["zeitfenster_bis"], k["fix_ankunft"],
                         k["spielraum_min"]))
                    kundennr_zu_id[k["kundennr"]] = cur.fetchone()[0]
                    n_ok += 1
                else:
                    cur.execute(
                        "INSERT INTO customers (kundennr,name,strasse,plz,ort,bedarf,prio,"
                        "split_erforderlich,zeitfenster_von,zeitfenster_bis,fix_ankunft,"
                        "spielraum_min,geocode_ok) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,FALSE) RETURNING id",
                        (k["kundennr"], k["name"], k["strasse"], k["plz"], k["ort"],
                         k["bedarf"], k["prio"], k["split_erforderlich"],
                         k["zeitfenster_von"], k["zeitfenster_bis"], k["fix_ankunft"],
                         k["spielraum_min"]))
                    kundennr_zu_id[k["kundennr"]] = cur.fetchone()[0]
                    warnungen.append(f"Kunde {k['kundennr']} ohne Koordinaten – übersprungen "
                                     f"(geocode_ok=FALSE). Adresse in der GUI geocodieren.")
            # Übergabepunkte
            n_sync = 0
            for r in sync_rows:
                ziel = str(r.get("ziel_kundennr", "")).strip()
                ziel_id = kundennr_zu_id.get(ziel)
                if ziel_id is None:
                    warnungen.append(f"Übergabepunkt '{r.get('name')}' verweist auf unbekannten "
                                     f"Zielkunden '{ziel}' – übersprungen.")
                    continue
                sync_name = str(r.get("name", "")).strip()
                sync_bezug = f"Übergabepunkt '{sync_name}'"
                lat = _float(r.get("lat"), feld="lat", bezug=sync_bezug, warnungen=warnungen)
                lon = _float(r.get("lon"), feld="lon", bezug=sync_bezug, warnungen=warnungen)
                menge = _int(r.get("menge"), 0, feld="menge", bezug=sync_bezug, warnungen=warnungen)
                cur.execute(
                    "INSERT INTO sync_points (name,lat,lon,geom,ziel_kunde_id,menge) "
                    "VALUES (%s,%s,%s,ST_SetSRID(ST_MakePoint(%s,%s),4326),%s,%s)",
                    (sync_name, lat, lon, lon, lat, ziel_id, menge))
                n_sync += 1
        conn.commit()
    finally:
        conn.close()

    # Bilanz: Kunden, Belieferungen und die Kundenzahl je Runde (Runde k = bedarf >= k).
    belieferungen = sum(k["bedarf"] for k in kunden)
    je_runde = " · ".join(
        f"Runde {r}: {sum(1 for k in kunden if k['bedarf'] >= r)}"
        for r in range(1, config.MAX_RUNDEN + 1))
    print("=" * 60)
    print("IMPORT-BILANZ")
    print("=" * 60)
    print(f"Kunden importiert       : {len(kunden)} ({n_ok} mit Koordinaten)")
    print(f"Belieferungen pro Tag   : {belieferungen}")
    print(f"Kunden je Runde         : {je_runde}")
    print(f"Fahrzeuge               : {len(fahrzeuge_rows)}")
    print(f"Übergabepunkte          : {n_sync}")
    for w in warnungen:
        print(f"⚠ {w}")
    print("=" * 60)
    return warnungen


def main(argv=None):
    ap = argparse.ArgumentParser(description="Importiert daten/*.csv (oder Excel) in die DB")
    ap.add_argument("--daten", default=DATEN_DIR, help="Verzeichnis mit den CSV-Dateien")
    ap.add_argument("--excel", help="Kundenliste stattdessen aus dieser .xlsx laden")
    ap.add_argument("--schema", action="store_true", help="nur das Zielschema ausgeben")
    args = ap.parse_args(argv)
    if args.schema:
        print(beschreibe_schema())
        return 0

    if args.excel:
        kunden_rows = lies_kunden_excel(args.excel)
    else:
        kunden_rows = _lies_csv(os.path.join(args.daten, "kunden.csv"))
    fahrzeuge_rows = _lies_csv(os.path.join(args.daten, "fahrzeuge.csv"))
    sync_rows = _lies_csv(os.path.join(args.daten, "uebergabepunkte.csv"))

    if not kunden_rows:
        print(f"FEHLER: keine Kundendaten gefunden (in {args.daten}/kunden.csv bzw. --excel).",
              file=sys.stderr)
        return 2
    if not fahrzeuge_rows:
        print(f"FEHLER: keine Fahrzeuge in {args.daten}/fahrzeuge.csv.", file=sys.stderr)
        return 2
    importiere(kunden_rows, fahrzeuge_rows, sync_rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
