#!/usr/bin/env python3
"""WP6 – Kartenexport (Leaflet, lokal).

Liest eine Touren-JSON im mini_tours.json-Format und rendert daraus eine
eigenständige HTML-Karte (output/karte.html) mit lokal eingebundenem Leaflet
(kein CDN) und OpenStreetMap-Kacheln.

Regeln:
- Es werden ausschließlich Werte aus der JSON übernommen; nichts wird neu
  berechnet. Die einzige Anreicherung ist die Zeit-Formatierung über
  common.nodes.hhmm (Sekunden ab Mitternacht -> "HH:MM").
- Keine Drittanbieter-Libs: nur json, argparse, pathlib, html, os, sys.
"""
import argparse
import html
import json
import sys
from pathlib import Path

# Repo-Wurzel auf den Importpfad legen, damit common.nodes gefunden wird,
# egal aus welchem Verzeichnis das Skript gestartet wird.
_REPO_WURZEL = Path(__file__).resolve().parent.parent
if str(_REPO_WURZEL) not in sys.path:
    sys.path.insert(0, str(_REPO_WURZEL))

import config  # noqa: E402  (Repo-Wurzel liegt bereits auf sys.path)
from common import atomar, coverage  # noqa: E402
from common.nodes import hhmm  # noqa: E402  (nach sys.path-Anpassung)

# Feste Pfade relativ zu diesem Skript.
_HIER = Path(__file__).resolve().parent
_TEMPLATE = _HIER / "web" / "template.html"
_VENDOR_DIR = _HIER / "web" / "vendor"

_DEFAULT_INPUT = _REPO_WURZEL / "fixtures" / "mini_tours.json"
_DEFAULT_OUTPUT = _REPO_WURZEL / "output" / "karte.html"


def _hhmm_sicher(sekunden):
    """hhmm() defensiv: bei fehlendem/kaputtem Wert None statt Absturz."""
    if sekunden is None:
        return None
    try:
        return hhmm(sekunden)
    except (TypeError, ValueError):
        return None


def daten_anreichern(rohdaten: dict) -> dict:
    """Erzeugt die für die Karte benötigte Datenstruktur.

    Übernimmt Werte 1:1 aus der Touren-JSON und ergänzt lediglich je Stopp
    ein Anzeige-Feld ``ankunft_hhmm`` sowie ein Gesamt-Flag
    ``geometrie_fallback`` (true, wenn IRGENDEINE Tour Fallback-Geometrie hat).
    """
    touren_roh = rohdaten.get("touren", []) or []
    touren = []
    fallback_gesamt = False

    for tour in touren_roh:
        if tour.get("geometrie_fallback"):
            fallback_gesamt = True
        stopps = []
        for stopp in tour.get("stopps", []) or []:
            angereichert = dict(stopp)  # flache Kopie, Original bleibt unberührt
            angereichert["ankunft_hhmm"] = _hhmm_sicher(stopp.get("ankunft_sek"))
            stopps.append(angereichert)
        tour_neu = dict(tour)
        tour_neu["stopps"] = stopps
        touren.append(tour_neu)

    return {
        "depot": rohdaten.get("depot"),
        "meta": rohdaten.get("meta", {}),
        "touren": touren,
        "geometrie_fallback": fallback_gesamt,
    }


def _json_fuer_script(obj) -> str:
    """JSON so serialisieren, dass es sicher in ein <script>-Tag passt."""
    roh = json.dumps(obj, ensure_ascii=False)
    # "</script>" bzw. jedes "</" neutralisieren, damit das Tag nicht bricht,
    # sowie die JS-ungueltigen Zeilentrenner U+2028/U+2029 escapen.
    return (
        roh.replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _abdeckung_geojson():
    """Abdeckungs-Polygon des geladenen OSRM-Extrakts als GeoJSON-Feature (oder None).

    Fehlt die .poly-Datei (oder tritt ein Fehler auf), rendert die Karte ohne
    Abdeckungs-Layer – kein Absturz, nur eben ohne die Grenze."""
    try:
        geo = coverage.als_geojson(coverage.lade(config.OSRM_DATA))
    except Exception:  # noqa: BLE001  – Karte muss auch ohne Abdeckung rendern
        return None
    if not geo:
        return None
    # Geofabrik-Polygone tragen oft den Namen "none" – dann den Extraktnamen anzeigen,
    # damit die Legende/der Umschalter das Kartenmaterial klar benennt.
    name = str((geo.get("properties") or {}).get("name") or "").strip()
    if name.lower() in ("", "none"):
        geo.setdefault("properties", {})["name"] = config.OSRM_DATA
    return geo


def karte_rendern(rohdaten: dict, output_datei: Path, titel: str) -> str:
    """Füllt das Template und gibt den fertigen HTML-String zurück."""
    if not _TEMPLATE.exists():
        raise FileNotFoundError(f"Template nicht gefunden: {_TEMPLATE}")
    vorlage = _TEMPLATE.read_text(encoding="utf-8")

    daten = daten_anreichern(rohdaten)
    # Leaflet direkt einbetten (self-contained, browserunabhängig, portabel).
    leaflet_css = (_VENDOR_DIR / "leaflet.css").read_text(encoding="utf-8")
    leaflet_js = (_VENDOR_DIR / "leaflet.js").read_text(encoding="utf-8")

    html_out = vorlage.replace("__TITLE__", html.escape(titel))
    html_out = html_out.replace("__LEAFLET_CSS__", leaflet_css)
    html_out = html_out.replace("__LEAFLET_JS__", leaflet_js)
    # Abdeckungsgrenze des Kartenmaterials (null, wenn keine .poly-Datei vorliegt).
    html_out = html_out.replace("__COVERAGE__", _json_fuer_script(_abdeckung_geojson()))
    # __DATA__ zuletzt ersetzen; der JSON-String enthält keine anderen Platzhalter.
    html_out = html_out.replace("__DATA__", _json_fuer_script(daten))
    return html_out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Rendert eine Leaflet-Karte (HTML) aus einer Touren-JSON."
    )
    parser.add_argument(
        "--input", type=Path, default=_DEFAULT_INPUT,
        help=f"Touren-JSON im mini_tours-Format (Default: {_DEFAULT_INPUT})",
    )
    parser.add_argument(
        "--output", type=Path, default=_DEFAULT_OUTPUT,
        help=f"Ziel-HTML (Default: {_DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--titel", default=f"{config.APP_NAME} – Karte",
        help="Titel/Überschrift der Karte.",
    )
    parser.add_argument(
        "--nur-tour", type=int, default=None,
        help="Nur diese Tour-ID darstellen (sonst alle Touren).",
    )
    parser.add_argument(
        "--nur-touren", default=None,
        help="Mehrere Tour-IDs, kommagetrennt (z. B. 3,7,12). Damit sieht der Planer die "
             "Touren EINES Fahrers oder eine selbst gewählte Auswahl nebeneinander – die "
             "Frage „passt das räumlich zusammen?“ lässt sich an einer einzelnen Route nicht "
             "beantworten.",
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

    gewaehlt = None
    if args.nur_touren:
        try:
            gewaehlt = [int(x) for x in args.nur_touren.split(",") if x.strip()]
        except ValueError:
            print(f"Fehler: --nur-touren erwartet Zahlen, bekam {args.nur_touren!r}",
                  file=sys.stderr)
            return 2
    elif args.nur_tour is not None:
        gewaehlt = [args.nur_tour]

    if gewaehlt:
        touren = [t for t in rohdaten.get("touren", []) if t.get("tour_id") in gewaehlt]
        if not touren:
            print(f"Fehler: keine der Touren {gewaehlt} gefunden.", file=sys.stderr)
            return 2
        rohdaten["touren"] = touren
        if len(gewaehlt) == 1:
            args.titel = f"{args.titel} – Tour {gewaehlt[0]}"
        else:
            args.titel = f"{args.titel} – {len(touren)} Touren"

    html_out = karte_rendern(rohdaten, args.output, args.titel)

    # Atomar (common/atomar.py): Ein Container-Lauf als root hinterließ eine karte.html, die
    # der GUI-Nutzer danach nicht mehr überschreiben durfte (EACCES). Über Temp-Datei +
    # os.replace ist der Eigentümer der ALTEN Datei egal – es zählt das Verzeichnis.
    atomar.schreibe_text(args.output, html_out)

    anzahl = len(rohdaten.get("touren", []) or [])
    print(f"Karte geschrieben: {args.output}  ({anzahl} Tour(en))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
