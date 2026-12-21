#!/usr/bin/env python3
"""Ausgabedokumente je FAHRER – ein Routenheft und eine Karte pro Mensch.

Der Knopf „Ausgabedokumente erzeugen" ruft das hier. Für jeden Fahrer entsteht in
`output/fahrer-dokumente/<Fahrer>/`:

  * `<Fahrer> - Routen.pdf`  – alle seine Touren des Tages, je Runde eine Seite (pdf_export)
  * `<Fahrer> - Karte.html`  – alle seine Touren auf EINER Karte (map_export)

Der Fahrer bekommt damit sein ganzes Tagespensum in der Hand, ohne dass jemand die einzelnen
tour_*.pdf zusammensuchen und dem richtigen Menschen zuordnen muss. Die Zuordnung Tour→Fahrer
steht an der Tour (`tour["fahrer"]`) – dieselbe Quelle wie Gantt, Dashboard und Einzel-PDF.

    python3 output-agent/fahrer_dokumente.py --input output/tours.json
"""
import argparse
import json
import re
import shutil
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

import map_export  # noqa: E402 – liegt im selben Ordner (output-agent)
import pdf_export   # noqa: E402
from common import atomar  # noqa: E402

_DEFAULT_INPUT = _REPO / "output" / "tours.json"
_DEFAULT_OUTDIR = _REPO / "output" / "fahrer-dokumente"


def _sicherer_name(name: str) -> str:
    """Ein Fahrername, der als Ordner- und Dateiname taugt.

    Schrägstriche, Doppelpunkte und Steuerzeichen fliegen raus (sie zerlegen sonst den Pfad
    oder sind unter Windows/macOS verboten); Buchstaben – auch Umlaute –, Ziffern, Leerzeichen
    und Bindestrich bleiben. Leer/None wird zu „ohne Fahrer", damit nie ein Dokument
    namenlos im Nichts landet."""
    name = (name or "").strip()
    if not name:
        return "ohne Fahrer"
    sauber = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", name).strip()
    return sauber or "ohne Fahrer"


def _nach_fahrer(touren: list) -> dict:
    """{Fahrername → [Touren des Tages, nach Runde geordnet]}.

    Touren ohne Fahrer werden unter „ohne Fahrer" gesammelt statt verschwiegen – ein Kunde,
    der in keinem Fahrerheft steht, bekommt sonst lautlos keine Lieferung."""
    gruppen: dict = {}
    for t in touren:
        gruppen.setdefault(_sicherer_name(t.get("fahrer")), []).append(t)
    for touren_des_fahrers in gruppen.values():
        touren_des_fahrers.sort(key=lambda t: (t.get("runde") is None, t.get("runde") or 0,
                                               t.get("start_sek") or 0))
    return gruppen


def erzeuge_fahrer_dokumente(rohdaten: dict, outdir: Path) -> dict:
    """Erzeugt je Fahrer ein Routen-PDF und eine Karte. Gibt eine Zusammenfassung zurück.

    Rückgabe: {"fahrer": [{name, pdf, karte, touren, runden}], "outdir": str, "warnungen": []}.
    """
    touren = rohdaten.get("touren") or []
    depot = rohdaten.get("depot") or {}
    meta = rohdaten.get("meta") or {}
    warnungen = []

    if not pdf_export._REPORTLAB_OK:
        raise RuntimeError(
            "reportlab ist nicht installiert – die Routen-PDFs können nicht erzeugt werden "
            f"({pdf_export._REPORTLAB_FEHLER}).")

    outdir = Path(outdir)
    # ALTE FAHRER-DOKUMENTE WEGRÄUMEN – sonst bleibt der Ordner eines Fahrers stehen, der
    # heute gar nicht fährt (im Runden-Modell schwankt die Fahrerzahl von Lauf zu Lauf). Wer
    # „die Ordner aus output/" verteilt, gäbe jemandem ein Heft aus einem alten Plan. Nur
    # DIESEN Ordner anfassen, nichts darüber.
    if outdir.exists():
        shutil.rmtree(outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    ergebnis = []
    for fahrer, touren_des_fahrers in sorted(_nach_fahrer(touren).items()):
        ordner = outdir / fahrer
        ordner.mkdir(parents=True, exist_ok=True)
        pdf_ziel = ordner / f"{fahrer} - Routen.pdf"
        karte_ziel = ordner / f"{fahrer} - Karte.html"

        pdf_export.pdf_fahrer_schreiben(touren_des_fahrers, depot, meta, pdf_ziel)

        # Die Karte bekommt NUR die Touren dieses Fahrers – map_export filtert nicht selbst,
        # also reichen wir eine Kopie der Rohdaten mit reduzierter Tourenliste hinein. Die
        # Geometrie steht schon an jeder Tour (der Berechnungslauf hat sie angereichert).
        nur_fahrer = dict(rohdaten)
        nur_fahrer["touren"] = touren_des_fahrers
        html = map_export.karte_rendern(nur_fahrer, karte_ziel, f"{fahrer} – Routen")
        atomar.schreibe_text(karte_ziel, html)

        runden = sorted({t.get("runde") for t in touren_des_fahrers if t.get("runde")})
        ergebnis.append({
            "name": fahrer, "pdf": str(pdf_ziel), "karte": str(karte_ziel),
            "touren": len(touren_des_fahrers), "runden": runden,
        })

    return {"fahrer": ergebnis, "outdir": str(outdir), "warnungen": warnungen}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Ausgabedokumente je Fahrer (Routen-PDF + Karte).")
    ap.add_argument("--input", type=Path, default=_DEFAULT_INPUT,
                    help=f"Touren-JSON (Default: {_DEFAULT_INPUT})")
    ap.add_argument("--outdir", type=Path, default=_DEFAULT_OUTDIR,
                    help=f"Zielordner (Default: {_DEFAULT_OUTDIR})")
    args = ap.parse_args(argv)

    if not args.input.exists():
        print(f"Fehler: Eingabedatei nicht gefunden: {args.input}", file=sys.stderr)
        return 2
    try:
        rohdaten = json.loads(args.input.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        print(f"Fehler beim Lesen der JSON: {exc}", file=sys.stderr)
        return 2
    if not (rohdaten.get("touren") or []):
        print("Warnung: keine Touren in der Eingabe – nichts zu tun.", file=sys.stderr)
        return 0

    try:
        erg = erzeuge_fahrer_dokumente(rohdaten, args.outdir)
    except RuntimeError as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 3

    for f in erg["fahrer"]:
        runden = ", ".join(f"R{r}" for r in f["runden"]) or "–"
        print(f"  {f['name']}: {f['touren']} Tour(en) ({runden}) → {f['pdf']}")
    print(f"\n✔ {len(erg['fahrer'])} Fahrer-Dokumente in {erg['outdir']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
