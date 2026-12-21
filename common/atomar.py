"""Dateien so schreiben, dass der EIGENTÜMER egal ist (14.07.2026).

Der Fehler, den dieses Modul abstellt, sah so aus:

    [FEHLER] Eingabe-Stand konnte nicht gespeichert werden:
    [Errno 13] Keine Berechtigung: output/.eingabe_stand.json

Ursache war NICHT das Verzeichnis. `output/` gehört admin und ist schreibbar. Der
Docker-Container lief als root und legte dort seine Ergebnisse an – `dashboard.html`,
`karte.html`, `report.md`, `verbesserungen.json`, `.eingabe_stand.json`, alle `tour_*.pdf`
gehörten danach root:root 0644. Die GUI läuft als admin und machte `open(pfad, "w")`: Das
ÖFFNET die vorhandene Datei zum Überschreiben und braucht Schreibrecht AN DER DATEI. EACCES.

Nur `tours.json` entkam dem – und zwar aus Versehen: `common/editor.py` schreibt seit jeher
über eine Temp-Datei plus `os.replace()`. Dabei entsteht eine NEUE Datei, die dem Aufrufer
gehört; der alte Inhalt wird nur noch aus dem Verzeichnis ausgehängt, und dafür genügt
Schreibrecht am VERZEICHNIS. Genau dieser Unterschied ist der ganze Bug.

Zwei Maßnahmen, unabhängig voneinander wirksam:
  1. Der Container läuft als uid/gid des Hosts (docker-compose.yml, `user:`) – dann entstehen
     die Dateien gar nicht erst als root.
  2. JEDER Schreibvorgang geht durch dieses Modul – dann ist der Eigentümer der alten Datei
     egal, auch wenn sich Punkt 1 irgendwann verschiebt (anderer Rechner, anderes Compose,
     ein Skript, das jemand mit sudo startet).

Punkt 2 ist der Gürtel zu Punkt 1s Hosenträger. Der Fehler war lautlos genug, um ihn zweimal
zu verdienen: Er kam nicht beim Rechnen, sondern beim SPEICHERN – nachdem die App eine
plausible Zahl angezeigt hatte.

⚠ Die Temp-Datei MUSS neben dem Ziel liegen. `os.replace()` scheitert über
Dateisystemgrenzen hinweg mit EXDEV – eine Temp-Datei in /tmp wäre kein atomares Ersetzen,
sondern ein Fehler beim Ersetzen.
"""
from __future__ import annotations

import contextlib
import json
import os
import tempfile
from pathlib import Path

# Rechte der fertigen Datei. `tempfile.mkstemp` legt mit 0600 an (privat, für eine Temp-Datei
# richtig) – das würde sich beim Ersetzen auf die Ergebnisdatei vererben. output/*.html soll
# aber lesbar bleiben wie bisher.
_DATEI_RECHTE = 0o644


def _temp_neben(ziel: Path) -> Path:
    """Eine leere Temp-Datei IM SELBEN VERZEICHNIS wie das Ziel (siehe EXDEV oben).

    Eindeutiger Name, damit zwei gleichzeitige Läufe (GUI + Container) sich nicht
    gegenseitig die halbfertige Datei unter den Händen wegschreiben."""
    ziel.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=str(ziel.parent), prefix=f".{ziel.name}.", suffix=".tmp")
    os.close(fd)
    return Path(name)


def ersetze(tmp, ziel) -> None:
    """Die fertige Temp-Datei an die Stelle des Ziels rücken – atomar, ohne die alte zu öffnen."""
    tmp, ziel = Path(tmp), Path(ziel)
    if tmp.parent.resolve() != ziel.parent.resolve():
        raise ValueError(
            f"Temp-Datei liegt nicht neben dem Ziel ({tmp.parent} ≠ {ziel.parent}) – "
            f"os.replace() scheitert über Dateisystemgrenzen (EXDEV).")
    os.chmod(tmp, _DATEI_RECHTE)
    os.replace(tmp, ziel)


@contextlib.contextmanager
def ziel_datei(pfad):
    """Für Schreiber, die den Pfad SELBST öffnen (reportlab: `SimpleDocTemplate(str(pfad))`).

    Liefert einen Temp-Pfad neben dem Ziel; nach dem Block wird er an die Stelle des Ziels
    gerückt. Fliegt im Block eine Exception, bleibt die ALTE Datei unangetastet – ein halb
    geschriebenes PDF ist schlimmer als ein fehlendes, weil es sich ausdrucken lässt.
    """
    ziel = Path(pfad)
    tmp = _temp_neben(ziel)
    try:
        yield tmp
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    ersetze(tmp, ziel)


def schreibe_text(pfad, text: str, encoding: str = "utf-8") -> None:
    """Ersatz für `Path(pfad).write_text(...)` / `open(pfad, "w")`."""
    ziel = Path(pfad)
    tmp = _temp_neben(ziel)
    try:
        tmp.write_text(text, encoding=encoding)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    ersetze(tmp, ziel)


def schreibe_json(pfad, obj, *, ensure_ascii: bool = False, indent=None) -> None:
    """Ersatz für `json.dump(obj, open(pfad, "w"))`.

    Serialisiert VOR dem Anlegen der Temp-Datei: Ein nicht serialisierbares Objekt darf keine
    Leiche im Zielverzeichnis hinterlassen."""
    text = json.dumps(obj, ensure_ascii=ensure_ascii, indent=indent)
    schreibe_text(pfad, text)
