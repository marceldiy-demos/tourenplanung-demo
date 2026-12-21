#!/usr/bin/env python3
"""Tests zu den Audit-Fixes (Sicherheits-/Robustheitsfunde).

Fund: pdf_export.py escapte Freitext (Name/Adresse/Fahrzeug/Depot) NICHT vor
Paragraph() – reportlab parst darin eine eigene Mini-XML-Sprache. Folgen:
Crash bei ungültigem Markup ('paraparser: syntax error'), stille Interpretation
gültiger Tags (<b>, <font>, <img>) und Abbruch des GESAMTEN PDF-Exports durch
einen einzigen defekten Datensatz (main()-Schleife ohne try/except).

Läuft überall, wo reportlab installiert ist (Host oder App-Container):

    python3 tests/test_audit.py

Exitcode 0 = alle Tests grün, sonst 1.
"""
import contextlib
import io
import json
import os
import sys
import tempfile

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _REPO)
sys.path.insert(0, os.path.join(_REPO, "output-agent"))

import pdf_export  # noqa: E402

_fehler = []

# Bewusst „böse" Testdaten: ungültiges reportlab-Markup (crashte früher),
# gültiges Markup (wurde früher still interpretiert) und Alltags-Freitext.
_BOESER_NAME = "<img src=x onerror=alert(1)>"
_FETT_NAME = "<b>Fett</b>"
_ALLTAG_NAME = "Mustermann <GmbH> & Söhne"


def check(bedingung, name):
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


def _tour(name, tour_id="T1"):
    """Minimale Tour im tours.json-Format mit frei wählbarem Kundennamen."""
    return {
        "tour_id": tour_id,
        "vehicle_id": 1,
        "vehicle_name": name,
        "fahrzeit_sek": 1730,
        "distanz_m": 12345,
        "stopps": [
            {"seq": 0, "stop_typ": "depot", "ref_key": "depot", "name": "Depot",
             "adresse": "Depotstr. 1", "ankunft_sek": 21600},
            {"seq": 1, "stop_typ": "kunde", "ref_key": "c:1", "name": name,
             "adresse": name, "ankunft_sek": 22000},
        ],
    }


def test_absatz_text_escaped():
    check(pdf_export._absatz_text("a<b>&c") == "a&lt;b&gt;&amp;c",
          "_absatz_text escaped < > &")
    check(pdf_export._absatz_text(_ALLTAG_NAME)
          == "Mustermann &lt;GmbH&gt; &amp; Söhne",
          "Alltags-Firmenname wird escaped, Umlaute bleiben erhalten")
    check(pdf_export._absatz_text(7) == "7", "Nicht-Strings werden zu str()")


def test_boeser_name_crasht_nicht():
    """Regression: '<img src=x onerror=...>' warf früher ValueError in Paragraph()."""
    stile = pdf_export._stil()
    try:
        zeilen = pdf_export._tabellen_daten(_tour(_BOESER_NAME), stile)
        check(len(zeilen) == 3, "Tabelle mit bösem Namen gebaut (Kopf + 2 Stopps)")
    except ValueError as exc:
        check(False, f"Paragraph() crasht weiterhin: {exc}")


def test_markup_wird_nicht_interpretiert():
    """'<b>Fett</b>' muss wörtlich im PDF stehen, nicht fett gerendert werden."""
    stile = pdf_export._stil()
    zeilen = pdf_export._tabellen_daten(_tour(_FETT_NAME), stile)
    para = zeilen[2][2]  # Name-Zelle des Kundenstopps
    # Paragraph parst beim Bau: frags enthalten den fertigen Text + Font.
    texte = "".join(f.text for f in para.frags)
    fonts = {f.fontName for f in para.frags}
    check("<b>Fett</b>" in texte, "Tag steht wörtlich im Absatz (nicht geschluckt)")
    check("Helvetica-Bold" not in fonts, "Tag wird NICHT als Fettdruck interpretiert")


def test_tour_story_escaped_kopf():
    """Auch vehicle_name/depot_name/tour_id gehen escaped in die Kopf-Absätze."""
    story = pdf_export._tour_story(
        _tour(_BOESER_NAME, tour_id="<T&1>"),
        {"name": _BOESER_NAME}, {}, pdf_export._stil())
    check(len(story) > 0, "Story mit bösem Fahrzeug-/Depot-Namen gebaut (kein Crash)")


def test_pdf_schreiben_mit_boesen_daten():
    """Ende-zu-Ende: PDF-Datei entsteht trotz Markup in Name/Adresse/Depot."""
    with tempfile.TemporaryDirectory() as tmp:
        ziel = os.path.join(tmp, "tour_T1.pdf")
        pdf_export.pdf_schreiben(_tour(_BOESER_NAME), {"name": _ALLTAG_NAME}, {},
                                 pdf_export.Path(ziel))
        check(os.path.exists(ziel) and os.path.getsize(ziel) > 500,
              "PDF mit bösen Daten geschrieben (nicht leer)")


def test_main_ueberspringt_defekte_tour():
    """Eine defekte Tour bricht nicht mehr den Export aller Folge-Touren ab."""
    with tempfile.TemporaryDirectory() as tmp:
        eingabe = os.path.join(tmp, "tours.json")
        with open(eingabe, "w", encoding="utf-8") as f:
            json.dump({"depot": {"name": "Depot"}, "meta": {},
                       "touren": [_tour("Kaputt", "A"), _tour("Gesund", "B")]}, f)

        # Fehler gezielt provozieren: pdf_schreiben wirft nur für Tour A.
        original = pdf_export.pdf_schreiben

        def kaputt_fuer_a(tour, depot, meta, ziel):
            if tour.get("tour_id") == "A":
                raise ValueError("simulierter Defekt in Tour A")
            original(tour, depot, meta, ziel)

        stderr = io.StringIO()
        try:
            pdf_export.pdf_schreiben = kaputt_fuer_a
            with contextlib.redirect_stderr(stderr):
                rc = pdf_export.main(["--input", eingabe, "--outdir", tmp])
        finally:
            pdf_export.pdf_schreiben = original

        meldung = stderr.getvalue()
        check(rc == 0, "Teilerfolg liefert Exitcode 0 (Pipeline läuft weiter)")
        check(not os.path.exists(os.path.join(tmp, "tour_A.pdf")),
              "defekte Tour A erzeugt kein PDF")
        check(os.path.exists(os.path.join(tmp, "tour_B.pdf")),
              "gesunde Folge-Tour B wird trotzdem erzeugt")
        check("⚠ WARNUNG" in meldung and "Tour A" in meldung,
              "Warnung zur übersprungenen Tour A wird ausgegeben")


def test_main_alle_touren_defekt():
    """Scheitern ALLE Touren, muss main() das ehrlich per Exitcode melden."""
    with tempfile.TemporaryDirectory() as tmp:
        eingabe = os.path.join(tmp, "tours.json")
        with open(eingabe, "w", encoding="utf-8") as f:
            json.dump({"depot": {}, "meta": {}, "touren": [_tour("X", "A")]}, f)

        original = pdf_export.pdf_schreiben

        def immer_kaputt(tour, depot, meta, ziel):
            raise ValueError("simulierter Totalausfall")

        stderr = io.StringIO()
        try:
            pdf_export.pdf_schreiben = immer_kaputt
            with contextlib.redirect_stderr(stderr):
                rc = pdf_export.main(["--input", eingabe, "--outdir", tmp])
        finally:
            pdf_export.pdf_schreiben = original

        check(rc != 0, "Totalausfall liefert Exitcode != 0")
        check("⚠ WARNUNG" in stderr.getvalue(), "Warnung auch bei Totalausfall")


def main():
    if not pdf_export._REPORTLAB_OK:
        # Ohne reportlab (z. B. Minimal-Host) ist nur der reine Escape-Test möglich.
        print("HINWEIS: reportlab fehlt – nur _absatz_text wird getestet.")
        tests = [test_absatz_text_escaped]
    else:
        tests = [test_absatz_text_escaped, test_boeser_name_crasht_nicht,
                 test_markup_wird_nicht_interpretiert, test_tour_story_escaped_kopf,
                 test_pdf_schreiben_mit_boesen_daten,
                 test_main_ueberspringt_defekte_tour, test_main_alle_touren_defekt]
    for fn in tests:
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
