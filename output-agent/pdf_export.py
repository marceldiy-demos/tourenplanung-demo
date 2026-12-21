#!/usr/bin/env python3
"""WP7 – PDF-Export der Touren (reportlab).

Liest eine Touren-JSON im mini_tours.json-Format und erzeugt daraus EIN PDF je
Tour (tour_<tour_id>.pdf) im Ausgabeverzeichnis. Jedes PDF enthält einen Kopf
(Tour-Nr, Fahrzeug, Depot, Datum-Platzhalter), eine Stopp-Tabelle in
Anfahrtsreihenfolge (seq) sowie eine Fußzeile mit Gesamtfahrzeit und Distanz.

Regeln:
- Es werden AUSSCHLIESSLICH Werte aus der JSON übernommen; nichts wird neu
  berechnet. Die einzige Anreicherung ist die Zeit-Formatierung über
  common.nodes.hhmm (Sekunden ab Mitternacht -> "HH:MM").
- Drittanbieter: nur reportlab (im Docker-Image vorhanden) + Python-Stdlib.
"""
import argparse
import json
import sys
from pathlib import Path
from xml.sax.saxutils import escape as _xml_escape

# Repo-Wurzel auf den Importpfad legen, damit common.nodes gefunden wird,
# egal aus welchem Verzeichnis das Skript gestartet wird.
_REPO_WURZEL = Path(__file__).resolve().parent.parent
if str(_REPO_WURZEL) not in sys.path:
    sys.path.insert(0, str(_REPO_WURZEL))

from common import atomar  # noqa: E402  (nach sys.path-Anpassung)
from common.nodes import hhmm  # noqa: E402  (nach sys.path-Anpassung)

# reportlab ist nur im Container installiert. Der Import wird defensiv gekapselt,
# damit ein reiner Syntax-/Importcheck auf dem Host (ohne reportlab) durchläuft.
# Im echten Codepfad (PDF-Erzeugung) wird das Fehlen sauber gemeldet.
try:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )
    _REPORTLAB_OK = True
    _REPORTLAB_FEHLER = None
except ImportError as _exc:  # pragma: no cover - nur ohne installiertes reportlab
    _REPORTLAB_OK = False
    _REPORTLAB_FEHLER = _exc

_DEFAULT_INPUT = _REPO_WURZEL / "fixtures" / "mini_tours.json"
_DEFAULT_OUTDIR = _REPO_WURZEL / "output"

# Deutsche Klartext-Bezeichnungen für die Stopp-Typen aus der JSON.
_TYP_TEXT = {
    "depot": "Depot",
    "kunde": "Kunde",
    "sync_abgabe": "Übergabe-Ausgang",
    "sync_annahme": "Übergabe-Eingang",
}


def _absatz_text(wert) -> str:
    """Freitext aus der JSON für reportlab-Paragraph() escapen.

    Paragraph() parst eine eigene Mini-XML-Sprache: ungeescapte Kundendaten
    (z. B. '<' oder '&' in Name/Adresse aus dem CSV/Excel-Import) würden als
    Markup interpretiert (stille Formatierung, sogar Bild-Einbettung via <img>)
    oder Paragraph() mit 'paraparser: syntax error' zum Absturz bringen.
    Konsistent zu map_export/dashboard_export (dort html.escape).
    """
    return _xml_escape(str(wert))


def _hhmm_sicher(sekunden):
    """hhmm() defensiv: bei fehlendem/kaputtem Wert '–' statt Absturz."""
    if sekunden is None:
        return "–"
    try:
        return hhmm(sekunden)
    except (TypeError, ValueError):
        return "–"


def _typ_text(stop_typ) -> str:
    """Stopp-Typ-Key -> deutscher Anzeigetext (unbekannt: Key unverändert)."""
    if stop_typ is None:
        return "–"
    return _TYP_TEXT.get(stop_typ, str(stop_typ))


def _fahrzeit_text(fahrzeit_sek) -> str:
    """Gesamtfahrzeit menschenlesbar: 'H:MM h' und Minuten, defensiv.

    Beispiel: 1730 -> '0:28 h (28 min)'. Bei fehlendem Wert '–'.
    """
    if fahrzeit_sek is None:
        return "–"
    try:
        sek = int(fahrzeit_sek)
    except (TypeError, ValueError):
        return "–"
    sek = max(sek, 0)
    stunden = sek // 3600
    minuten = (sek % 3600) // 60
    gesamt_min = sek // 60
    return f"{stunden}:{minuten:02d} h ({gesamt_min} min)"


def _distanz_text(distanz_m) -> str:
    """Distanz in Metern -> 'xx.x km', defensiv."""
    if distanz_m is None:
        return "–"
    try:
        km = int(distanz_m) / 1000.0
    except (TypeError, ValueError):
        return "–"
    return f"{km:.1f} km".replace(".", ",")


def _stil():
    """Absatz-Stile für umbrechende Tabellenzellen (Name/Adresse)."""
    basis = getSampleStyleSheet()
    zelle = ParagraphStyle(
        "Zelle",
        parent=basis["Normal"],
        fontName="Helvetica",
        fontSize=8,
        leading=10,
    )
    kopf = ParagraphStyle(
        "Kopf",
        parent=basis["Normal"],
        fontName="Helvetica-Bold",
        fontSize=13,
        leading=16,
    )
    meta = ParagraphStyle(
        "Meta",
        parent=basis["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=12,
    )
    fuss = ParagraphStyle(
        "Fuss",
        parent=basis["Normal"],
        fontName="Helvetica-Bold",
        fontSize=9,
        leading=12,
    )
    return {"zelle": zelle, "kopf": kopf, "meta": meta, "fuss": fuss}


def _tabellen_daten(tour: dict, stile: dict):
    """Erzeugt die Zeilenliste (inkl. Kopfzeile) für die Stopp-Tabelle."""
    kopf = ["Nr", "Typ", "Name", "Adresse", "Ankunft"]
    zeilen = [kopf]

    # Stopps nach seq sortieren (defensiv, falls Reihenfolge nicht garantiert).
    stopps = list(tour.get("stopps", []) or [])
    stopps.sort(key=lambda s: (s.get("seq") is None, s.get("seq")))

    zelle = stile["zelle"]
    for stopp in stopps:
        seq = stopp.get("seq")
        nr = "–" if seq is None else str(seq)
        # Escapen VOR Paragraph(): Namen/Adressen sind Freitext aus dem Import.
        name = _absatz_text(stopp.get("name") or "–")
        adresse = _absatz_text(stopp.get("adresse") or "–")
        zeilen.append([
            nr,
            _typ_text(stopp.get("stop_typ")),
            Paragraph(name, zelle),
            Paragraph(adresse, zelle),
            _hhmm_sicher(stopp.get("ankunft_sek")),
        ])
    return zeilen


def _tabelle_bauen(tour: dict, stile: dict) -> "Table":
    """Baut die formatierte Stopp-Tabelle (passt auf A4-Hochformat)."""
    daten = _tabellen_daten(tour, stile)
    # Spaltenbreiten in mm; Summe passt in den A4-Satzspiegel (~170 mm nutzbar).
    # Die 15 mm der entfallenen Ladungsspalte gehen an die Adresse (Summe bleibt 173 mm).
    breiten = [12 * mm, 30 * mm, 45 * mm, 70 * mm, 16 * mm]

    tabelle = Table(daten, colWidths=breiten, repeatRows=1)
    tabelle.setStyle(TableStyle([
        # Kopfzeile
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2c3e50")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 8),
        # Datenzellen
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 1), (-1, -1), 8),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        # Zahlenspalten (Nr, Ankunft) zentriert
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ALIGN", (4, 0), (4, -1), "CENTER"),
        # Rahmen / Zebra
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#bdc3c7")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f4f6")]),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    return tabelle


def _runden_anzahl(meta: dict) -> int:
    """Wie viele Runden hat der Tag? Aus meta.runden_starts_sek, sonst 0 (altes Modell)."""
    starts = (meta or {}).get("runden_starts_sek") or []
    try:
        return len(starts)
    except TypeError:
        return 0


def _naechste_runde_text(tour: dict, naechste: dict, meta: dict) -> str:
    """Die wichtigste Zeile für den Fahrer: Fährt er danach nochmal raus?

    Im Runden-Modell übernimmt derselbe Mensch die nächste Runde – zwischen Rückkehr und
    Abfahrt liegt nur die Beladezeit (meta.wechselzeit_sek). Steht das nicht auf dem Zettel,
    weiß er nicht, dass er nicht trödeln darf. Ohne Folgetour: leerer Text (nichts erfinden).
    """
    if not naechste:
        return ""
    ab = naechste.get("start_sek")
    zurueck = tour.get("ende_sek")
    wechsel = (meta or {}).get("wechselzeit_sek") or 0
    teile = [f"Danach: <b>Runde {_absatz_text(naechste.get('runde', '?'))}</b>, "
             f"Abfahrt <b>{_hhmm_sicher(ab)}</b>"]
    if zurueck is not None and ab is not None:
        puffer = int(ab) - int(zurueck)
        teile.append(f"zwischen Rückkehr und Abfahrt bleiben {puffer // 60} min "
                     f"(Beladezeit {int(wechsel) // 60} min)")
    return " – ".join(teile) + "."


def _tour_story(tour: dict, depot: dict, meta: dict, stile: dict, naechste: dict = None):
    """Baut die Flowable-Liste ('story') für eine einzelne Tour.

    `naechste` ist die nächste Tour DESSELBEN FAHRERS an diesem Tag (oder None) – sie
    gehört in den Kopf, siehe _naechste_runde_text()."""
    # Alle Freitextfelder aus der JSON escapen (siehe _absatz_text).
    tour_id = _absatz_text(tour.get("tour_id", "?"))
    vehicle_name = _absatz_text(
        tour.get("vehicle_name") or f"Fahrzeug {tour.get('vehicle_id', '?')}"
    )
    depot_name = _absatz_text((depot or {}).get("name") or "Depot")
    runde = tour.get("runde")
    fahrer = tour.get("fahrer")
    n_runden = _runden_anzahl(meta)

    # Überschrift: Im Runden-Modell ist die RUNDE die Einheit, nicht die Tournummer.
    if runde is not None:
        von = f" von {n_runden}" if n_runden else ""
        titel = f"Runde {_absatz_text(runde)}{von} – {vehicle_name}"
        if fahrer:
            titel += f" – {_absatz_text(fahrer)}"
    else:
        titel = f"Tour {tour_id} – {vehicle_name}"

    story = []
    story.append(Paragraph(titel, stile["kopf"]))
    story.append(Spacer(1, 3 * mm))

    # Kopf-Metadaten. Datum ist ein Platzhalter (die JSON enthält kein Datum).
    if runde is not None:
        kopfzeile = (f"<b>Runde {_absatz_text(runde)}{f' von {n_runden}' if n_runden else ''}</b>"
                     f" · {('<b>' + _absatz_text(fahrer) + '</b> · ') if fahrer else ''}"
                     f"Abfahrt <b>{_hhmm_sicher(tour.get('start_sek'))}</b> · "
                     f"zurück bis <b>{_hhmm_sicher(tour.get('ende_sek'))}</b>")
        story.append(Paragraph(kopfzeile, stile["meta"]))
        folge = _naechste_runde_text(tour, naechste, meta)
        if folge:
            story.append(Paragraph(folge, stile["fuss"]))
    story.append(Paragraph(f"<b>Tour-Nr.:</b> {tour_id}", stile["meta"]))
    story.append(Paragraph(f"<b>Fahrzeug:</b> {vehicle_name}", stile["meta"]))
    story.append(Paragraph(f"<b>Depot:</b> {depot_name}", stile["meta"]))
    story.append(Paragraph("<b>Datum:</b> ______________", stile["meta"]))
    story.append(Spacer(1, 5 * mm))

    story.append(_tabelle_bauen(tour, stile))
    story.append(Spacer(1, 5 * mm))

    # Fußzeile: Kennzahlen ausschließlich aus der JSON.
    fahrzeit = _fahrzeit_text(tour.get("fahrzeit_sek"))
    distanz = _distanz_text(tour.get("distanz_m"))
    story.append(Paragraph(
        f"Gesamtfahrzeit: {fahrzeit}    |    Distanz: {distanz}",
        stile["fuss"],
    ))
    return story


def folgetouren(touren: list) -> dict:
    """tour_id → nächste Tour DESSELBEN Fahrers (oder nichts).

    Der Fahrer steht an der Tour (`fahrer`), die Reihenfolge macht die Runde. Wer keinen
    Fahrer hat (alte tours.json), bekommt keine Folgetour – dann steht im PDF auch nichts."""
    nach_fahrer = {}
    for t in touren or []:
        if t.get("fahrer"):
            nach_fahrer.setdefault(t["fahrer"], []).append(t)
    folge = {}
    for touren_des_fahrers in nach_fahrer.values():
        touren_des_fahrers.sort(key=lambda t: (t.get("runde") is None, t.get("runde") or 0,
                                               t.get("start_sek") or 0))
        for i, t in enumerate(touren_des_fahrers[:-1]):
            folge[t.get("tour_id")] = touren_des_fahrers[i + 1]
    return folge


def pdf_schreiben(tour: dict, depot: dict, meta: dict, ziel: Path,
                  naechste: dict = None) -> None:
    """Erzeugt EIN PDF für eine Tour. Benötigt reportlab.

    `naechste`: die nächste Tour desselben Fahrers (siehe folgetouren()) – sie steht im Kopf."""
    if not _REPORTLAB_OK:
        raise RuntimeError(
            "reportlab ist nicht installiert – PDF-Export nur im Container "
            f"möglich (Originalfehler: {_REPORTLAB_FEHLER})."
        )
    stile = _stil()
    # Atomar (common/atomar.py): reportlab öffnet den Zielpfad SELBST zum Schreiben. Lag dort
    # ein tour_N.pdf aus einem Container-Lauf (root), scheiterte das mit EACCES. Also unter
    # einem Temp-Namen NEBEN dem Ziel bauen und erst am Ende hinüberrücken – dann ist der
    # Eigentümer der alten Datei egal, und ein abgebrochener Bau hinterlässt kein halbes PDF,
    # das sich trotzdem ausdrucken ließe.
    with atomar.ziel_datei(ziel) as tmp:
        doc = SimpleDocTemplate(
            str(tmp),
            pagesize=A4,
            leftMargin=20 * mm,
            rightMargin=20 * mm,
            topMargin=18 * mm,
            bottomMargin=18 * mm,
            title=f"Tour {tour.get('tour_id', '?')}",
        )
        doc.build(_tour_story(tour, depot, meta, stile, naechste))


def pdf_fahrer_schreiben(touren: list, depot: dict, meta: dict, ziel: Path) -> None:
    """Erzeugt EIN PDF mit ALLEN Touren eines Fahrers – je Runde eine Seite.

    Der Fahrer bekommt sein ganzes Tagespensum in einem Heft: Runde 1 auf Seite 1, Runde 2 auf
    Seite 2 usw. Zwischen den Touren steht der Kopf jeder Runde (Abfahrt, Rückkehr, „danach
    Runde k"), damit auf jeder Seite steht, worum es geht.

    `touren` sind die Touren DESSELBEN Fahrers, in der Reihenfolge des Tages (nach Runde)."""
    if not _REPORTLAB_OK:
        raise RuntimeError(
            "reportlab ist nicht installiert – PDF-Export nur im Container "
            f"möglich (Originalfehler: {_REPORTLAB_FEHLER})."
        )
    stile = _stil()
    # Die nächste Tour DESSELBEN Fahrers steht im Kopf jeder Runde – dieselbe Quelle wie beim
    # Einzel-PDF, damit „danach Runde 2 um …" überall gleich gerechnet wird.
    folge = folgetouren(touren)
    geordnet = sorted(touren, key=lambda t: (t.get("runde") is None, t.get("runde") or 0,
                                             t.get("start_sek") or 0))
    fahrer = _absatz_text((geordnet[0].get("fahrer") if geordnet else None) or "Fahrer")
    with atomar.ziel_datei(ziel) as tmp:
        doc = SimpleDocTemplate(
            str(tmp), pagesize=A4,
            leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm, bottomMargin=18 * mm,
            title=f"{fahrer} – Routen",
        )
        story = []
        for i, tour in enumerate(geordnet):
            if i > 0:
                story.append(PageBreak())
            story.extend(_tour_story(tour, depot, meta, stile,
                                     folge.get(tour.get("tour_id"))))
        doc.build(story)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Erzeugt je Tour ein PDF aus einer Touren-JSON (mini_tours-Format)."
    )
    parser.add_argument(
        "--input", type=Path, default=_DEFAULT_INPUT,
        help=f"Touren-JSON im mini_tours-Format (Default: {_DEFAULT_INPUT})",
    )
    parser.add_argument(
        "--outdir", type=Path, default=_DEFAULT_OUTDIR,
        help=f"Ausgabeverzeichnis für die PDFs (Default: {_DEFAULT_OUTDIR})",
    )
    args = parser.parse_args(argv)

    if not args.input.exists():
        print(f"Fehler: Eingabedatei nicht gefunden: {args.input}", file=sys.stderr)
        return 2
    try:
        rohdaten = json.loads(args.input.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        print(f"Fehler beim Lesen der JSON: {exc}", file=sys.stderr)
        return 2

    if not _REPORTLAB_OK:
        print(
            "Fehler: reportlab ist nicht installiert – PDF-Export nur im "
            f"Container möglich ({_REPORTLAB_FEHLER}).",
            file=sys.stderr,
        )
        return 3

    depot = rohdaten.get("depot", {}) or {}
    meta = rohdaten.get("meta", {}) or {}
    touren = rohdaten.get("touren", []) or []
    if not touren:
        print("Warnung: keine Touren in der Eingabe – nichts zu tun.", file=sys.stderr)
        return 0

    args.outdir.mkdir(parents=True, exist_ok=True)

    # WAISEN AUS DEM VORIGEN LAUF WEGRÄUMEN.
    #
    # Im alten Modell fuhr jedes Fahrzeug genau eine Tour – die Tourenzahl war praktisch
    # konstant, und tour_N.pdf wurde jedes Mal überschrieben. Im Runden-Modell schwankt sie
    # (13 Touren im einen Lauf, 12 im nächsten), und dann bleibt tour_13.pdf liegen: gleiches
    # Layout, gleicher Ordner, gleiche Namenskonvention – nicht von einem echten zu
    # unterscheiden. Wer „die PDFs aus output/" ausdruckt und verteilt, schickt einen Fahrer
    # auf eine Tour, die es in diesem Plan nicht gibt, mit Stopps aus einer alten Lösung.
    behalten = {f"tour_{t.get('tour_id') if t.get('tour_id') is not None else f'o{i}'}.pdf"
                for i, t in enumerate(touren, start=1)}
    for alt in args.outdir.glob("tour_*.pdf"):
        if alt.name not in behalten:
            alt.unlink()
            print(f"Veraltetes PDF entfernt: {alt.name} (stammt aus einem früheren Lauf "
                  f"mit anderer Tourenzahl)")

    # Wer fährt danach nochmal? Das muss im Kopf jedes PDFs stehen (Runden-Modell).
    folge = folgetouren(touren)

    anzahl = 0
    fehlgeschlagen = []
    for idx, tour in enumerate(touren, start=1):
        tour_id = tour.get("tour_id")
        # Dateiname defensiv: bei fehlender ID nach Position durchnummerieren.
        name_id = tour_id if tour_id is not None else f"o{idx}"
        ziel = args.outdir / f"tour_{name_id}.pdf"
        naechste = folge.get(tour_id)
        try:
            # Das fünfte Argument wird nur übergeben, wenn es wirklich eine Folgetour gibt.
            # Grund: pdf_schreiben() ist eine öffentliche Schnittstelle (GUI, Tests rufen sie
            # mit vier Argumenten auf) – ein zusätzliches Pflichtargument bei JEDEM Aufruf
            # würde diese Aufrufer brechen, obwohl sie mit Runden nichts zu tun haben.
            if naechste:
                pdf_schreiben(tour, depot, meta, ziel, naechste)
            else:
                pdf_schreiben(tour, depot, meta, ziel)
        except Exception as exc:  # noqa: BLE001 – ein defekter Datensatz darf
            # nicht den PDF-Export ALLER folgenden Touren abbrechen. Ehrlich
            # warnen (Orchestrator sammelt '⚠'-Zeilen in den Report) statt
            # still abzubrechen; die übrigen Touren werden weiter erzeugt.
            print(f"⚠ WARNUNG: PDF für Tour {name_id} übersprungen: {exc}",
                  file=sys.stderr)
            fehlgeschlagen.append(str(name_id))
            continue
        print(f"PDF geschrieben: {ziel}")
        anzahl += 1

    if fehlgeschlagen:
        print(f"⚠ WARNUNG: {len(fehlgeschlagen)} Tour(en) ohne PDF: "
              f"{', '.join(fehlgeschlagen)}", file=sys.stderr)
    print(f"Fertig: {anzahl} PDF(s) in {args.outdir}")
    # Teilerfolg -> 0 (Warnungen wurden ausgegeben, Pipeline läuft weiter);
    # scheitern ALLE Touren, ist etwas grundlegend kaputt -> Exitcode 4.
    if fehlgeschlagen and anzahl == 0:
        return 4
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
