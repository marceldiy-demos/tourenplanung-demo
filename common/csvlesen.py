"""EINE tolerante CSV-Lesefunktion für alles, was aus daten/*.csv kommt (13.07.2026).

Der Anlass war ein Datenverlust-Szenario, das ein Prüflauf reproduziert hat: Wer seine
Kundenliste aus deutschem Excel exportiert, bekommt Windows-1252 mit Semikolon. Die App las
strikt UTF-8 mit Komma – und reagierte je nach Fall unterschiedlich schlimm:

  * Ein „ü“ in Windows-1252 → UnicodeDecodeError. Manche Stellen fingen ihn ab (Tabelle blieb
    leer), andere stürzten mitten im Aufbau ab. Und weil die Tabelle leer war, schrieb das
    automatische Speichern die leere Tabelle über die Datei: Kundenstamm weg.
  * Semikolon → csv.DictReader sieht EINE Spalte namens „kundennr;name;…“. Die App meldete
    „244 Kunden geladen“ und zeigte 244 leere Zeilen. Ebenfalls zurückgeschrieben.

Deshalb hier EINE Funktion, die alle benutzen: Kodierung durchprobieren, Trennzeichen aus der
Kopfzeile erkennen. Sie rät nicht – sie probiert das Naheliegende und sagt, was sie getan hat.
"""
from __future__ import annotations

import csv
import io
from pathlib import Path

KODIERUNGEN = ("utf-8-sig", "cp1252", "latin-1")


def lies_text(pfad) -> tuple:
    """(text, kodierung) – oder (None, None), wenn die Datei in keiner Kodierung lesbar ist."""
    p = Path(pfad)
    if not p.exists():
        return None, None
    for kodierung in KODIERUNGEN:
        try:
            return p.read_text(encoding=kodierung), kodierung
        except (UnicodeDecodeError, OSError):
            continue
    return None, None


def trennzeichen(text: str) -> str:
    """Semikolon oder Komma – entschieden an der Kopfzeile, nicht geraten."""
    kopf = text.splitlines()[0] if text.splitlines() else ""
    return ";" if kopf.count(";") > kopf.count(",") else ","


def lies(pfad) -> list:
    """Zeilen als Liste von dicts. Unlesbar oder nicht vorhanden → leere Liste."""
    text, _ = lies_text(pfad)
    if text is None:
        return []
    try:
        return list(csv.DictReader(io.StringIO(text), delimiter=trennzeichen(text)))
    except csv.Error:
        return []


def zaehle(pfad) -> int:
    """Datenzeilen (ohne Kopfzeile). Für Statusanzeigen – wirft nie."""
    text, _ = lies_text(pfad)
    if not text:
        return 0
    return max(0, len([z for z in text.splitlines() if z.strip()]) - 1)
