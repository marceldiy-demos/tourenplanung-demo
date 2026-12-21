#!/usr/bin/env python3
"""Ausgabedokumente je Fahrer (output-agent/fahrer_dokumente.py).

Der Knopf „Ausgabedokumente erzeugen" macht für jeden Fahrer ein Routen-PDF und eine Karte.
Geprüft wird, was der Fahrer am Ende in der Hand hält:

  * Die Touren werden nach FAHRER gruppiert (nicht nach Fahrzeug) und je Runde geordnet.
  * Jeder Fahrer bekommt genau einen Ordner mit PDF UND Karte.
  * Ein Fahrername, der als Pfad taugen muss, wird entschärft (keine Schrägstriche).
  * Alte Ordner aus einem früheren Lauf werden weggeräumt – sonst bekäme ein Fahrer, der
    heute gar nicht fährt, ein Heft aus einem alten Plan.

    python3 tests/test_fahrer_dokumente.py
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "output-agent"))

import fahrer_dokumente as fd  # noqa: E402

_fehler = []


def check(bedingung, name):
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


def _tour(tid, fahrer, wagen, runde, start):
    """Eine Tour mit dem Minimum, das PDF und Karte brauchen (inkl. Geometrie)."""
    return {
        "tour_id": tid, "fahrer": fahrer, "vehicle_name": wagen, "vehicle_id": wagen,
        "runde": runde, "farbe": "#3cb44b", "start_sek": start, "ende_sek": start + 3600,
        "fahrzeit_sek": 1800, "distanz_m": 20000,
        "geometrie": [[52.52, 13.405], [52.53, 13.40]],
        "stopps": [
            {"seq": 0, "stop_typ": "depot", "ref_key": "depot", "name": "Depot",
             "adresse": "Depotstr. 1", "lat": 52.52, "lon": 13.405,
             "ankunft_sek": start, "abfahrt_sek": start, "runde": runde},
            {"seq": 1, "stop_typ": "kunde", "ref_key": f"c:{tid}", "kundennr": str(tid),
             "name": f"Kunde {tid}", "adresse": f"Straße {tid}, der Region",
             "lat": 52.53, "lon": 13.40, "ankunft_sek": start + 600,
             "abfahrt_sek": start + 780, "runde": runde},
            {"seq": 2, "stop_typ": "depot", "ref_key": "depot", "name": "Depot",
             "adresse": "Depotstr. 1", "lat": 52.52, "lon": 13.405,
             "ankunft_sek": start + 3600, "abfahrt_sek": start + 3600, "runde": runde},
        ],
    }


def _rohdaten():
    return {
        "depot": {"key": "depot", "name": "Zentrale", "adresse": "Depotstr. 1",
                  "lat": 52.52, "lon": 13.405},
        "meta": {"runden_starts_sek": [23400, 34200, 45000, 54000],
                 "runden_fristen_sek": [33300, 44100, 53100, 59400], "wechselzeit_sek": 900},
        "touren": [
            # Fahrer 1 fährt Runde 3 UND Runde 1 (absichtlich verdreht eingetragen)
            _tour(5, "Fahrer 1", "Wagen 1", 3, 45000),
            _tour(1, "Fahrer 1", "Wagen 1", 1, 23400),
            # Fahrer 2 fährt nur Runde 1
            _tour(2, "Horst/Meier", "Wagen 2", 1, 23400),
        ],
    }


def test_gruppierung_nach_fahrer_und_runde():
    gruppen = fd._nach_fahrer(_rohdaten()["touren"])
    check(set(gruppen) == {"Fahrer 1", "HorstMeier"},
          f"zwei Fahrer, der Schrägstrich ist entschärft (ist {set(gruppen)})")
    runden = [t["runde"] for t in gruppen["Fahrer 1"]]
    check(runden == [1, 3],
          f"die Touren eines Fahrers sind nach Runde geordnet, nicht nach Eingabe (ist {runden})")


def test_sicherer_name():
    check(fd._sicherer_name("Fahrer 9") == "Fahrer 9", "normaler Name bleibt")
    check("/" not in fd._sicherer_name("a/b") and "\\" not in fd._sicherer_name("a\\b"),
          "Schrägstriche fliegen raus (sonst zerlegen sie den Pfad)")
    check(fd._sicherer_name("") == "ohne Fahrer" and fd._sicherer_name(None) == "ohne Fahrer",
          "leer/None wird zu „ohne Fahrer“, damit nie ein Dokument namenlos landet")
    check(fd._sicherer_name("Müller") == "Müller", "Umlaute bleiben")


def test_erzeugt_pdf_und_karte_je_fahrer():
    if not fd.pdf_export._REPORTLAB_OK:
        print("  ⚠ reportlab fehlt – PDF-Teil übersprungen")
        return
    with tempfile.TemporaryDirectory() as tmp:
        outdir = Path(tmp) / "fahrer-dokumente"
        erg = fd.erzeuge_fahrer_dokumente(_rohdaten(), outdir)
        check(len(erg["fahrer"]) == 2, f"zwei Fahrer-Dokumente (sind {len(erg['fahrer'])})")
        for f in erg["fahrer"]:
            pdf, karte = Path(f["pdf"]), Path(f["karte"])
            check(pdf.exists() and pdf.stat().st_size > 500,
                  f"{f['name']}: Routen-PDF existiert und ist nicht leer")
            check(karte.exists() and karte.stat().st_size > 500,
                  f"{f['name']}: Karte existiert und ist nicht leer")
        f1 = next(f for f in erg["fahrer"] if f["name"] == "Fahrer 1")
        check(f1["touren"] == 2 and f1["runden"] == [1, 3],
              f"Fahrer 1 trägt seine zwei Touren (R1, R3) (ist {f1['touren']}, {f1['runden']})")


def test_alte_ordner_werden_weggeraeumt():
    if not fd.pdf_export._REPORTLAB_OK:
        print("  ⚠ reportlab fehlt – übersprungen")
        return
    with tempfile.TemporaryDirectory() as tmp:
        outdir = Path(tmp) / "fahrer-dokumente"
        # Ein Ordner aus einem „früheren Lauf“ mit einem Fahrer, den es heute nicht gibt.
        (outdir / "Fahrer 99").mkdir(parents=True)
        (outdir / "Fahrer 99" / "alt.pdf").write_text("veraltet")
        fd.erzeuge_fahrer_dokumente(_rohdaten(), outdir)
        check(not (outdir / "Fahrer 99").exists(),
              "der Ordner eines Fahrers aus einem früheren Lauf ist weg (kein Heft aus altem Plan)")
        check((outdir / "Fahrer 1").exists(), "die aktuellen Fahrer stehen da")


if __name__ == "__main__":
    print("Ausgabedokumente je Fahrer")
    print("\n--- Gruppierung ---")
    test_gruppierung_nach_fahrer_und_runde()
    test_sicherer_name()
    print("\n--- Erzeugung ---")
    test_erzeugt_pdf_und_karte_je_fahrer()
    test_alte_ordner_werden_weggeraeumt()
    print()
    if _fehler:
        print(f"✗ {len(_fehler)} Test(s) rot:")
        for f in _fehler:
            print(f"   - {f}")
        sys.exit(1)
    print("ALLES GRÜN")
