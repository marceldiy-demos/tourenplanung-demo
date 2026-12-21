# common/handarbeit.py – Von Hand geplantes darf nie lautlos überschrieben werden.
#
# WAS PASSIERT IST (13.07.2026, 23:15): Der Planer hatte im Routen-Editor umgeplant und
# gespeichert. Ein Solverlauf, der sieben Minuten zuvor gestartet war, endete 42 Sekunden
# später – und schrieb output/tours.json neu. Seine Arbeit war weg, ohne ein Wort.
#
# Der Solver DARF überschreiben, das ist sein Zweck. Aber nicht spurlos.
#
# Und es gibt ZWEI Schreiber, nicht einen: `solver-agent/vrp_solver.py` schreibt die Lösung,
# und `orchestrator/run_pipeline.py::_enrich_geometry()` liest sie danach wieder ein, hängt
# die Kartengeometrie an und schreibt sie ERNEUT. Wer nur den ersten absichert, lässt ein
# zweites Fenster offen – genau darum liegt die Prüfung hier und nicht in einem der beiden.
#
# `meta.manuell_bearbeitet` setzt AUSSCHLIESSLICH common/editor.speichere(). Ein Solverlauf
# schreibt es nie. Das Feld ist damit der verlässliche Nachweis, dass hier ein MENSCH geplant
# hat – nicht ein Zeitstempel, den man auch anders erklären könnte.
#
# Bewusst OHNE Abhängigkeiten (kein config, kein requests): Es wird aus dem Container und vom
# Host gerufen, in beiden Fällen kurz vor einem Schreibvorgang, und darf dabei nie selbst
# scheitern.
import json
import os
import shutil
import sys


def sichern(pfad, wer: str = "Der neue Lauf") -> str | None:
    """Trägt die Datei Spuren manueller Planung? Dann sichern und laut sagen, dass sie gleich
    überschrieben wird.

    Rückgabe: Pfad der Sicherung – oder None, wenn es nichts zu sichern gab.

    Kann die Sicherung NICHT geschrieben werden, bricht der Aufrufer ab (SystemExit). Lieber
    kein neuer Plan als ein verlorener alter: Der neue lässt sich in sieben Minuten wieder
    rechnen, die Handarbeit nicht.
    """
    if not os.path.exists(pfad):
        return None
    try:
        with open(pfad, encoding="utf-8") as fh:
            alt = json.load(fh)
        stempel = (alt.get("meta") or {}).get("manuell_bearbeitet")
    except (OSError, ValueError):
        return None                  # unlesbar: nichts zu retten, nichts zu behaupten
    if not stempel:
        return None

    ordner = os.path.join(os.path.dirname(os.path.abspath(pfad)), "backups")
    os.makedirs(ordner, exist_ok=True)
    kern = str(stempel).replace(":", "").replace("-", "")
    ziel = os.path.join(ordner, f"handarbeit_{kern}.json")
    lauf = 1
    while os.path.exists(ziel):
        ziel = os.path.join(ordner, f"handarbeit_{kern}-{lauf}.json")
        lauf += 1
    try:
        shutil.copy2(pfad, ziel)
    except OSError as exc:
        print(f"✖ Die von Hand geplante Fassung konnte NICHT gesichert werden ({exc}) – "
              f"abgebrochen, statt sie zu verlieren.", file=sys.stderr)
        raise SystemExit(4) from exc

    name = os.path.basename(pfad)
    print(f"⚠ {name} enthielt eine VON HAND geplante Fassung (bearbeitet {stempel}).",
          file=sys.stderr)
    print(f"  Gesichert: {ziel}", file=sys.stderr)
    print(f"  {wer} überschreibt sie jetzt. Wer die Handarbeit behalten will, spielt die "
          f"Sicherung zurück.", file=sys.stderr)
    return ziel
