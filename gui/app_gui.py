#!/usr/bin/env python3
# gui/app_gui.py – PySide6-Desktop-App für die OpenTour (Daten & Ergebnisse).
#
# Die GUI ist jetzt eine echte Daten- und Ergebnis-App mit Registerkarten:
#   1) Kunden          – daten/kunden.csv laden/bearbeiten/speichern, geokodieren, Excel-Import
#   2) Fahrzeuge       – daten/fahrzeuge.csv
#   3) Übergabepunkte  – daten/uebergabepunkte.csv
#   4) Berechnen       – Depot/Zeit/Solver in die .env schreiben und die Pipeline starten
#   5) Routen          – output/tours.json als Baum darstellen, Karte/PDF/Report öffnen
#
# Sie ändert KEINE anderen Projektdateien. Geschrieben werden nur:
#   - die editierbaren Dateien daten/*.csv (per „Speichern")
#   - die .env in der Repo-Wurzel (per „Einstellungen speichern")
# und es werden Prozesse (docker compose …, Nominatim) gestartet; Dateien öffnet
# QDesktopServices (plattformneutral).
#
# Start:  QT_QPA_PLATFORM=xcb python3 gui/app_gui.py   (bzw. einfach python3 gui/app_gui.py)
import contextlib
import csv
import datetime
import html
import json
import re
import sys
import urllib.parse
from pathlib import Path

from PySide6.QtCore import (
    Qt, QFileSystemWatcher, QProcess, QProcessEnvironment, QRect, QThread, QTime, QTimer,
    QUrl, Signal,
)
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QDesktopServices,
    QFontDatabase,
    QIcon,
    QKeySequence,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
    QShortcut,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QCheckBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QScrollArea,
    QSizePolicy,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTimeEdit,
    QToolBar,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

import design  # noqa: E402 – Gestaltung „Kontrast“, eine Quelle für alle Farben

# Repo-Wurzel = Elternordner von gui/  (gui/app_gui.py -> .../Tourenplanung)
REPO_WURZEL = Path(__file__).resolve().parent.parent
ENV_PFAD = REPO_WURZEL / ".env"
DATEN_DIR = REPO_WURZEL / "daten"
OUTPUT_DIR = REPO_WURZEL / "output"


def _app_version() -> str:
    """App-Version aus config.py (Fallback, falls Import scheitert)."""
    try:
        if str(REPO_WURZEL) not in sys.path:
            sys.path.insert(0, str(REPO_WURZEL))
        import config
        return getattr(config, "APP_VERSION", "1.0.0")
    except Exception:
        return "1.0.0"


def _git_kurzhash() -> str:
    """Kurzer Git-Commit-Hash (leer, wenn kein Git/kein Commit)."""
    import subprocess
    try:
        r = subprocess.run(["git", "rev-parse", "--short", "HEAD"],
                           cwd=str(REPO_WURZEL), capture_output=True, text=True, timeout=3)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


APP_VERSION = _app_version()


def _app_name() -> str:
    """Anzeigename aus config.py (Fallback, falls Import scheitert)."""
    try:
        import config
        return getattr(config, "APP_NAME", "OpenTour")
    except Exception:
        return "OpenTour"


APP_NAME = _app_name()


def _versions_text() -> str:
    h = _git_kurzhash()
    return f"Version {APP_VERSION}" + (f" · Stand {h}" if h else "")

# --- Spaltenverträge der editierbaren CSV-Dateien (Kopfzeile = Vertrag) ------
# ACHTUNG: Diese Listen sind nicht nur Anzeige – _speichere_tabelle schreibt die CSVs
# GENAU nach ihnen (Kopfzeile und Inhalt). Eine Spalte, die hier fehlt, wird beim nächsten
# Speichern aus der Datei gelöscht. Vor dem Zeitmodell fehlten hier zeitfenster_von/bis,
# obwohl EXCEL_ERWARTET sie versprach: der Import las sie ein, das Speichern warf sie weg.
KUNDEN_SPALTEN = [
    "kundennr", "name", "strasse", "plz", "ort",
    # SEIT 13.07.2026 (Gespräch Betriebsleiter), ACHTUNG – die Bedeutung hat sich geändert:
    #   bedarf = WIE OFT dieser Kunde pro Tag beliefert wird (1…4). KEINE Liefermenge mehr!
    #            Daraus ergeben sich die Runden: Runde k fährt alle Kunden mit bedarf >= k.
    #   prio   = 1/2/3. Steuert die Reihenfolge INNERHALB einer Tour (1 zuerst).
    "bedarf", "prio",
    "split", "split_teil1", "split_teil2", "lat", "lon",
    # Zeitbedingungen (HH:MM, leer = keine Bedingung). In den echten Daten leer: Die Zeit
    # regeln die Rundenstarts (.env), nicht der einzelne Kunde.
    "zeitfenster_von", "zeitfenster_bis", "fix_ankunft",
    # SPIELRAUM (Minuten, leer = 0): Wie viel SPÄTER als zugesagt darf dieser Kunde beliefert
    # werden? Das ist die einzige Angabe, die eine Zusage LOCKERT – alles andere hier kann sie
    # nur verschärfen. Sie ist eine AUSGEHANDELTE Zusage: „Mit ihm ist gesprochen, er nimmt die
    # Lieferung bis zu N Minuten später an."
    #
    # Warum relativ und nicht als Uhrzeit: Ein Kunde mit bedarf 2 bekommt ZWEI Lieferungen. Ein
    # absolutes „bis 12:00" gälte für beide – er könnte sie um 11:59 und 12:00 bekommen. Der
    # Spielraum verschiebt jede seiner Zusagen um denselben Betrag und lässt den Abstand stehen.
    "spielraum_min",
]
KUNDEN_PFLICHT = ["kundennr", "name", "strasse", "plz", "ort", "bedarf"]
# Zeitanker des Fahrzeugs: anker_typ ∈ {'', 'abfahrt', 'rueckkehr'}, anker_zeit als HH:MM,
# gesperrt = 'x' (Tour beim nächsten Berechnen nicht anfassen).
# `fahrer`: der Mensch, der dieses Fahrzeug fährt (frei benannt, leer = keiner). Er hängt am
# Fahrzeug und nicht an der Tour – genau wie der Anker, und aus demselben Grund: Welche Tour
# ein Fahrzeug fährt, entscheidet erst der Solver, und die Tour-IDs sind nach jedem Lauf
# andere. Am Fahrzeug überlebt die Zuordnung jedes ▶ Berechnen.
# Die Spalte `kapazitaet` ist am 13.07.2026 ERSATZLOS entfallen (Aussage Betriebsleiter: „Die
# Ladekapazität ist kein einschränkender Faktor“). Es gibt keine Ladung mehr – weder am
# Fahrzeug noch am Stopp. Was die Touren begrenzt, sind die Rundenstarts und die Zeit.
FAHRZEUGE_SPALTEN = ["name", "fahrer", "anker_typ", "anker_zeit", "gesperrt"]
SYNC_SPALTEN = ["name", "lat", "lon", "ziel_kundennr", "menge"]
# Fahrer als EIGENE Stammdaten (daten/fahrer.csv): Ein Fahrer hängt an mehreren Fahrzeugen –
# seine Wochenstunden stünden in fahrzeuge.csv mehrfach, und beim ersten Widerspruch wäre
# nicht entscheidbar, was gilt. Leere Wochenstunden = globale Arbeitszeit.
FAHRER_SPALTEN = ["name", "stunden_woche", "tage_woche", "notiz"]

# Vom Excel-Import erwartete Spalten (identisch zu data-agent/excel_importer.py SPALTEN).
EXCEL_ERWARTET = KUNDEN_SPALTEN

# Nur diese Schlüssel werden von der GUI in die .env geschrieben (genau diese).
ENV_SCHLUESSEL = [
    "DEPOT_NAME",
    "DEPOT_LAT",
    "DEPOT_LON",
    "TOUR_START",
    # Die vier Rundenstarts. Sie sind der größte Hebel auf die Fahrerzahl: Wer Runde 2 später
    # beginnen lässt, gibt den Fahrern der Runde 1 mehr Zeit – und braucht womöglich einen
    # Fahrer weniger. Deshalb gehören sie in die Einstellungen und nicht in eine Datei.
    "RUNDE_1_START",
    "RUNDE_2_START",
    "RUNDE_3_START",
    "RUNDE_4_START",
    # Die Frist ist das eigentliche VERSPRECHEN an den Kunden: „Ihre Ware ist bis 09:15 da.“
    # Sie gilt AM KUNDEN, nicht am Depot – der Wagen darf danach leer heimfahren. Bis heute
    # stand sie nur in config.py und war damit für den, der sie aushandelt, unerreichbar.
    "RUNDE_1_FRIST",
    "RUNDE_2_FRIST",
    "RUNDE_3_FRIST",
    "RUNDE_4_FRIST",
    # Der Schalter, um den sich alles dreht (rueckkehr | weich | geliefert).
    "RUECKKEHR_MODUS",
    # Prio = „nicht als Letzter“: der Anteil des Rundenfensters, in dem ein Prio-1-Kunde
    # beliefert sein muss, und die Frage, woher die Prio überhaupt kommt.
    "PRIO_ANTEIL",
    "PRIO_QUELLE",
    "HALTEZEIT_MIN",
    "MAX_TOURDAUER_H",
    "ARBEITSZEIT_H",
    "WECHSELZEIT_MIN",
    "SOLVER_LIMIT_TIME_S",
    "TIME_FACTOR",
    "OSRM_DATA",
]

# Die verhandelbaren Werte – das Produkt. Sie stehen im Bereich „Zusagen“, nicht zwischen den
# technischen Einstellungen: Über sie entscheidet der Leiter, die Technik daneben stellt man
# einmal ein und nie wieder. Jeder von ihnen trägt dort die Marke „VERHANDELBAR“, und was eine
# Änderung kostet, rechnet „Verbesserungen suchen“ aus.
VERHANDELBAR = (
    "RUNDE_1_START", "RUNDE_2_START", "RUNDE_3_START", "RUNDE_4_START",
    "RUNDE_1_FRIST", "RUNDE_2_FRIST", "RUNDE_3_FRIST", "RUNDE_4_FRIST",
    "RUECKKEHR_MODUS", "PRIO_ANTEIL", "PRIO_QUELLE",
    "WECHSELZEIT_MIN", "HALTEZEIT_MIN", "ARBEITSZEIT_H",
)

# Die drei Rückkehr-Modi in Worten. Solange kein Vergleichslauf vorliegt, ist das alles, was
# die App ehrlich sagen kann – Zahlen dazu kommen aus „Varianten vergleichen“ (output/
# varianten.json), NICHT aus dem Code: eine hart hinterlegte Zahl wäre schon beim nächsten
# Datenstand eine Lüge.
# Je Modus: (Name, Kurzname fürs Diagramm, Erklärung). Der Kurzname ist kein Luxus – die
# Balkenbeschriftung ist 104 px breit, „Weich (Verspätung kostet)“ stand dort als
# „Weich (Verspätur“.
# Je Modus: (Name, Kurzform für Tabellen, EINE Zeile im Cockpit, der ganze Absatz als Tooltip).
#
# Die EINE ZEILE ist neu (14.07.2026). Vorher stand unter jedem der drei Radio-Buttons ein
# Absatz – drei Absätze übereinander, und der Planer sah nur noch Text. „Sehr schwer lesbar“
# (Tom). Wer es genau wissen will, hält den Zeiger darauf.
MODI = {
    "rueckkehr": (
        "Zurück im Hof", "Zurück im Hof",
        "Der Wagen steht zur Zusage wieder im Depot. Kostet Reichweite – und damit Fahrer.",
        "Der Wagen muss zur Zusage zurück im Depot stehen. Jeder Fahrer ist damit pünktlich "
        "für die nächste Runde bereit und zahlt die Rückfahrt aus seinem Zeitfenster. Kostet "
        "Reichweite und damit Fahrer; entfernte Kunden können unerreichbar werden."),
    "weich": (
        "Weich (Verspätung kostet)", "Weich",
        "Späte Heimkehr ist erlaubt, geht aber in die Kosten ein. In der Regel der "
        "sparsamste Modus.",
        "Späte Heimkehr ist erlaubt und geht in die Kosten ein. Der Solver wägt selbst ab, ob "
        "die Reichweite den Verzug wert ist. In der Regel der sparsamste Modus."),
    "geliefert": (
        "Beim Kunden geliefert", "Beim Kunden",
        "Nur die Lieferung zählt. Wer spät heimkommt, startet die nächste Runde später.",
        "Nur die Zusage am Kunden zählt; danach darf der Wagen leer heimfahren. Wer spät "
        "heimkommt, fährt die nächste Runde später los und schafft dort weniger – er fällt "
        "nicht aus, und die Zusagen verschieben sich nicht."),
}
VARIANTEN_SPALTEN = ["Variante", "Fahrer", "Touren", "km", "Zusagen", "Tagesende",
                     "Bemerkung"]

# Die Entscheidungsliste („Verbesserungen suchen“ → scripts/verbesserungen.py →
# output/verbesserungen.json). Die vier Spalten sind die vier Fragen des Betriebsleiters, in seiner
# Reihenfolge: Was ändere ich? Was bringt es? Was kostet es? Was muss ich dafür klären?
VERBESSERUNG_SPALTEN = ["Änderung", "Wirkung", "Kosten", "Voraussetzung"]

# Nur für die ZEITSCHÄTZUNG im Startdialog, solange noch nie gerechnet wurde: so viele
# Solverläufe macht scripts/verbesserungen.py (Kandidaten + Grundlinie). Das ist KEIN Messwert
# und keine Aussage über ein Ergebnis – die echte Zahl meldet das Skript in seiner ersten Zeile,
# und nach dem ersten Lauf steht sie in der JSON (len(vorschlaege) + 1).
VERBESSERUNG_LAEUFE = 15
PRIO_QUELLEN = {
    "bedarf": "aus dem Bedarf (wer öfter beliefert wird, zahlt mehr)",
    "spalte": "aus der Spalte „prio“ in den Stammdaten",
    "aus": "keine Prio (Reihenfolge allein nach Fahrzeit)",
}

# Deutsche Anzeigenamen der Stopp-Typen aus tours.json.
TYP_DEUTSCH = {
    "depot": "Depot",
    "kunde": "Kunde",
    "sync_abgabe": "Sync-Abgabe",
    "sync_annahme": "Sync-Annahme",
}

# Spalten der Tourtabelle im Überblick. Als LISTE, nicht als Zahlenreihe im Code: Der
# Auslastungsbalken sitzt als Widget in einer festen Spalte (`setCellWidget`), und eine
# eingeschobene Spalte hätte ihn ohne diesen Index still an die falsche Stelle gesetzt.
# „Belieferungen“ statt „Kunden“: In den Runden steht derselbe Kunde bis zu viermal am Tag
# in der Liste – die Zahl hier zählt Anfahrten, nicht Menschen.
TOUR_SPALTEN = ["Tour", "Runde", "Fahrer", "Fahrzeug", "Abfahrt", "Rückkehr",
                "Belieferungen", "Strecke", "Dauer", "Zeit-Auslastung"]
TOUR_SP_AUSL = TOUR_SPALTEN.index("Zeit-Auslastung")


# Eingabefelder, die das Mausrad nur nach einem Klick annehmen (gui/felder.py).
# Ohne sie verstellt jedes Durchscrollen lautlos Rundenzeiten, Depot-Koordinaten oder
# Kundendaten – dreimal an einem Abend passiert, einmal für zwei Fahrer und 207 km.
from felder import AuswahlFeld, KommaFeld, ZahlFeld, ZeitFeld  # noqa: E402


# --------------------------------------------------------------------------- #
# Konfiguration laden (Defaults aus config.py, dann .env mit Vorrang)
# --------------------------------------------------------------------------- #
def _config_defaults() -> dict:
    """Liefert die Default-Werte. Bevorzugt aus config.py (auf dem Host importierbar),
    fällt bei Importfehler auf fest hinterlegte Werte zurück (GUI startet trotzdem)."""
    defaults = {
        "DEPOT_NAME": "Zentrale (Beispiel)",
        "DEPOT_LAT": 52.52000,
        "DEPOT_LON": 13.40500,
        "TOUR_START": "08:00",
        "RUNDE_1_START": "06:30",
        "RUNDE_2_START": "09:30",
        "RUNDE_3_START": "11:45",
        "RUNDE_4_START": "15:00",
        "RUNDE_1_FRIST": "09:15",
        "RUNDE_2_FRIST": "11:30",
        "RUNDE_3_FRIST": "14:45",
        "RUNDE_4_FRIST": "16:30",
        "RUECKKEHR_MODUS": "weich",
        "PRIO_ANTEIL": 0.6,
        "PRIO_QUELLE": "bedarf",
        "HALTEZEIT_MIN": 3,
        "MAX_TOURDAUER_H": 8.0,
        "ARBEITSZEIT_H": 8.0,
        "WECHSELZEIT_MIN": 15,
        "SOLVER_LIMIT_TIME_S": 180,
        "TIME_FACTOR": 1.0,
        "OSRM_DATA": "berlin-latest",
    }
    try:
        if str(REPO_WURZEL) not in sys.path:
            sys.path.insert(0, str(REPO_WURZEL))
        import config  # reine stdlib, auf dem Host importierbar
        defaults.update(
            {
                "DEPOT_NAME": config.DEPOT_NAME,
                "DEPOT_LAT": config.DEPOT_LAT,
                "DEPOT_LON": config.DEPOT_LON,
                "TOUR_START": config.TOUR_START,
                "HALTEZEIT_MIN": config.HALTEZEIT_MIN,
                "MAX_TOURDAUER_H": config.MAX_TOURDAUER_H,
                "ARBEITSZEIT_H": config.ARBEITSZEIT_H,
                "SOLVER_LIMIT_TIME_S": config.SOLVER_LIMIT_TIME_S,
                "TIME_FACTOR": config.TIME_FACTOR,
                "OSRM_DATA": config.OSRM_DATA,
                "WECHSELZEIT_MIN": config.WECHSELZEIT_MIN,
                "RUECKKEHR_MODUS": config.RUECKKEHR_MODUS,
                "PRIO_ANTEIL": config.PRIO_ANTEIL,
                "PRIO_QUELLE": config.PRIO_QUELLE,
            }
        )
        for i, start in enumerate(config.RUNDEN_STARTS[:4], start=1):
            defaults[f"RUNDE_{i}_START"] = start
        for i, frist in enumerate(getattr(config, "RUNDEN_FRISTEN", [])[:4], start=1):
            defaults[f"RUNDE_{i}_FRIST"] = frist
    except Exception:
        # Ohne config.py laufen wir mit den fest hinterlegten Defaults weiter.
        pass
    return defaults


def _max_runden() -> int:
    """Wie viele Runden ein Tag höchstens hat (config.MAX_RUNDEN, über die .env steuerbar).
    Der Bedarf eines Kunden – die Zahl seiner Belieferungen pro Tag – darf nicht darüber
    liegen: Es gibt keine fünfte Runde, in der er beliefert werden könnte."""
    try:
        if str(REPO_WURZEL) not in sys.path:
            sys.path.insert(0, str(REPO_WURZEL))
        import config
        return int(config.MAX_RUNDEN)
    except Exception:
        return 4


def _env_wert_sicher(wert) -> str:
    """Entfernt Zeilenumbrüche/Steuerzeichen aus einem .env-Wert. Verhindert, dass ein
    eingefügter (z. B. per Copy&Paste aus einer mehrzeiligen Quelle) Zeilenumbruch im
    DEPOT_NAME-Feld zusätzliche, gefälschte KEY=VALUE-Zeilen in die geteilte .env
    einschleust (docker-compose.yml liest dieselbe .env für DB_PASSWORD u. a.)."""
    sicher = str(wert).replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    sicher = "".join(ch for ch in sicher if ch == "\t" or ch >= " ")
    return sicher.strip()


def _lade_env_datei(pfad: Path) -> dict:
    """Parst eine bestehende .env zu einem {SCHLUESSEL: wert(str)}-Dict (best effort)."""
    werte = {}
    try:
        if not pfad.exists():
            return werte
        for zeile in pfad.read_text(encoding="utf-8").splitlines():
            zeile = zeile.strip()
            if not zeile or zeile.startswith("#") or "=" not in zeile:
                continue
            schluessel, _, wert = zeile.partition("=")
            wert = wert.strip()
            # optionalen Inline-Kommentar entfernen (nur mit Leerraum davor,
            # damit '#' in einem Namen erlaubt bleibt)
            if " #" in wert:
                wert = wert.split(" #", 1)[0].strip()
            werte[schluessel.strip()] = wert
    except Exception:
        pass
    return werte


def _als_int(wert, fallback: int) -> int:
    try:
        return int(float(str(wert).strip()))
    except (ValueError, TypeError):
        return int(fallback)


def _als_float(wert, fallback: float) -> float:
    try:
        return float(str(wert).strip())
    except (ValueError, TypeError):
        return float(fallback)


def _txt(wert) -> str:
    """Zellwert robust in Text wandeln. Ganzzahlige Floats (2.0) werden 2."""
    if wert is None:
        return ""
    if isinstance(wert, float) and wert.is_integer():
        return str(int(wert))
    return str(wert)


def _sek_zu_hhmm(sek) -> str:
    """Sekunden ab Mitternacht -> 'HH:MM' (eigene kleine Funktion, kein common.nodes)."""
    try:
        s = int(sek)
    except (ValueError, TypeError):
        return ""
    if s < 0:
        return ""
    return f"{(s // 3600) % 24:02d}:{(s % 3600) // 60:02d}"


def _sek_zu_hmm(sek) -> str:
    """Dauer in Sekunden -> 'h:mm' (z. B. 5730 -> '1:35')."""
    try:
        s = int(sek)
    except (ValueError, TypeError):
        return "0:00"
    return f"{s // 3600}:{(s % 3600) // 60:02d}"


def _m_zu_km(meter) -> str:
    """Meter -> 'x.y km'."""
    try:
        return f"{float(meter) / 1000:.1f} km"
    except (ValueError, TypeError):
        return "0,0 km"


# --------------------------------------------------------------------------- #
# „Varianten vergleichen“ – die Ausgabe von scripts/vergleiche_modi.py lesen
# --------------------------------------------------------------------------- #
# Das Skript druckt eine Tabelle (Modus · Fahrer · Touren · km · offen · Bemerkung) und
# darunter je Modus die Touren mit „heim HH:MM“. Gelesen wird beides: die Tabelle für die
# Kennzahlen, die Detailzeilen für das TAGESENDE (wann der letzte Wagen im Hof steht) –
# denn genau das ist die Zahl, die der Betriebsleiter gegen die Fahrerzahl abwägt.
#
# Bewusst über die Textausgabe und nicht über eine zweite Schnittstelle: Das Skript ist die
# eine Quelle, es läuft im Container (dort sitzen OR-Tools, DB und OSRM), und es bleibt für
# sich allein auf der Kommandozeile benutzbar.
_VAR_MODI = ("rueckkehr", "weich", "geliefert")
_VAR_ZEILE = re.compile(
    r"^(rueckkehr|weich|geliefert)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*(.*)$")
_VAR_LEER = re.compile(r"^(rueckkehr|weich|geliefert)\s+KEINE\s+L")
_VAR_KOPF = re.compile(r"^MODUS\s+[„\"'](\w+)")
_VAR_HEIM = re.compile(r"\bheim\s+(\d{1,2}):(\d{2})")
_VAR_SEK = re.compile(r"\((\d+)\s*s\)\s*$")


def _parse_varianten(text: str) -> list:
    """Textausgabe von scripts/vergleiche_modi.py -> [{modus, fahrer, touren, km, offen,
    bemerkung, tagesende_sek, sekunden}]. Was nicht gelesen werden kann, fehlt einfach –
    eine halb geratene Zahl wäre schlimmer als eine fehlende."""
    gefunden: dict = {}
    aktuell = None
    for roh in text.splitlines():
        zeile = roh.strip()
        if _VAR_LEER.match(zeile):
            name = zeile.split()[0]
            gefunden[name] = {"modus": name, "fahrer": None, "touren": None, "km": None,
                              "offen": None, "bemerkung": "keine Lösung",
                              "tagesende_sek": None, "sekunden": None}
            continue
        m = _VAR_ZEILE.match(zeile)
        if m:
            rest = m.group(6).strip()
            sekunden = None
            ms = _VAR_SEK.search(rest)
            if ms:
                sekunden = int(ms.group(1))
                rest = rest[: ms.start()].strip()
            gefunden[m.group(1)] = {
                "modus": m.group(1), "fahrer": int(m.group(2)), "touren": int(m.group(3)),
                "km": int(m.group(4)), "offen": int(m.group(5)),
                "bemerkung": rest, "tagesende_sek": None, "sekunden": sekunden,
            }
            continue
        mk = _VAR_KOPF.match(zeile)
        if mk:
            aktuell = mk.group(1)
            continue
        if aktuell and aktuell in gefunden:
            mh = _VAR_HEIM.search(zeile)
            if mh:
                sek = int(mh.group(1)) * 3600 + int(mh.group(2)) * 60
                alt = gefunden[aktuell]["tagesende_sek"]
                if alt is None or sek > alt:
                    gefunden[aktuell]["tagesende_sek"] = sek
    return [gefunden[m] for m in _VAR_MODI if m in gefunden]


# --------------------------------------------------------------------------- #
# Geokodierung (Nominatim) in eigenem Thread – blockiert die GUI nicht
# --------------------------------------------------------------------------- #
class GeokodierWorker(QThread):
    """Fragt Nominatim nach der Adresse und meldet lat/lon zurück (oder einen Fehler)."""

    fertig = Signal(float, float, str)  # lat, lon, Anzeigename
    fehler = Signal(str)

    def __init__(self, adresse: str):
        super().__init__()
        self._adresse = adresse

    def run(self) -> None:
        import urllib.request  # lazy: nur beim Klick auf „Geokodieren“ gebraucht, spart Startzeit
        try:
            frage = urllib.parse.quote(self._adresse)
            url = (
                "https://nominatim.openstreetmap.org/search?"
                f"q={frage}&format=json&limit=1"
            )
            req = urllib.request.Request(
                url, headers={"User-Agent": "OpenTour/1.0"}
            )
            with urllib.request.urlopen(req, timeout=15) as antwort:
                daten = json.loads(antwort.read().decode("utf-8"))
            if not daten:
                self.fehler.emit("Keine Treffer für diese Adresse.")
                return
            treffer = daten[0]
            lat = float(treffer["lat"])
            lon = float(treffer["lon"])
            name = treffer.get("display_name", "")
            self.fertig.emit(lat, lon, name)
        except Exception as exc:  # noqa: BLE001 – bewusst alles fangen, nie abstürzen
            self.fehler.emit(str(exc))


# --------------------------------------------------------------------------- #
# Hauptfenster
# --------------------------------------------------------------------------- #
def _dauer_hm(sek) -> str:
    """Sekunden -> 'H:MM h' (auch negativ, z. B. Rest-Arbeitszeit bei Überlast).
    Vorzeichen wird vorangestellt statt per // Richtung -unendlich zu runden
    (sonst z. B. -5400 s -> '-2:30 h' statt korrekt '-1:30 h')."""
    neg = sek < 0
    m = int(abs(sek)) // 60
    return ("-" if neg else "") + f"{m // 60}:{m % 60:02d} h"


def _hhmm(sek) -> str:
    """Sekunden ab Mitternacht -> 'HH:MM'."""
    s = int(sek) % 86400
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}"


def _splitter(orientierung) -> QSplitter:
    """Ein Teilfenster, das man nicht aus dem Fenster schieben kann.

    Qt lässt einen Splitter seine Kinder per Default auf 0 zusammenschieben – und ein
    kollabiertes Pane ignoriert dabei sogar seinen `minimumSizeHint`. Der Griff klebt danach
    bündig an der Fensterkante (4 px, gemessen bei y=938 von 942) und ist praktisch nicht mehr
    zu treffen: Wer den Details-Bereich einmal nach unten weggezogen hat, bekommt ihn in dieser
    Sitzung nicht zurück – der Knopf, mit dem man ihn wieder einblenden würde, liegt IN dem
    weggezogenen Bereich.

    Der Routen-Editor sperrt das an allen fünf Splittern; im Hauptfenster war es an keinem
    einzigen gesetzt. Ein breiterer Griff (6 px) macht ihn außerdem greifbar.
    """
    s = QSplitter(orientierung)
    s.setChildrenCollapsible(False)
    s.setHandleWidth(6)
    return s


def _kurz_titel(titel: str, laenge: int = 30) -> str:
    """Balkenbeschriftung: Der Titel eines Vorschlags ist ein Satz, die Spalte ist schmal.
    Lieber sichtbar abgeschnitten (…) als halb überschrieben – der volle Titel steht in der
    Tabelle darüber."""
    t = str(titel).split(" (")[0].strip()
    return t if len(t) <= laenge else t[:laenge - 1].rstrip() + "…"


def _dash_farben() -> dict:
    """Dataviz-Palette; hell/dunkel nach der App-Palette (validierte Werte)."""
    app = QApplication.instance()
    dunkel = app is not None and app.palette().color(QPalette.ColorRole.Window).lightness() < 128
    if dunkel:
        return {"text": QColor("#ffffff"), "secondary": QColor("#c3c2b7"),
                "muted": QColor("#898781"), "grid": QColor("#2c2c2a"),
                "baseline": QColor("#383835"), "accent": QColor("#3987e5")}
    return {"text": QColor("#0b0b0b"), "secondary": QColor("#52514e"),
            "muted": QColor("#898781"), "grid": QColor("#e1e0d9"),
            "baseline": QColor("#c3c2b7"), "accent": QColor("#2a78d6")}


class BalkenDiagramm(QWidget):
    """Horizontales Balkendiagramm: eine Akzentfarbe, Tour-Swatch + Label + Wertelabel.
    Nach dataviz-Richtlinie (dünne Marks, gerundete Enden, zurückhaltende Achsen)."""
    LABEL_W, VAL_W, ROW_H, PAD_TOP, AX_H = 104, 96, 28, 8, 22

    def __init__(self, einheit="", nachkomma=0, parent=None):
        super().__init__(parent)
        self._daten = []   # [(label, wert, swatch_hex)]
        self._einheit = einheit
        self._nk = nachkomma
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(80)

    def set_daten(self, daten) -> None:
        self._daten = list(daten)
        self.setMinimumHeight(self.PAD_TOP + max(1, len(self._daten)) * self.ROW_H + self.AX_H)
        self.updateGeometry()
        self.update()

    def _fmt(self, v) -> str:
        return f"{v:,.{self._nk}f}".replace(",", "X").replace(".", ",").replace("X", ".")

    def paintEvent(self, _e) -> None:
        f = _dash_farben()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = self.font()
        font.setPointSizeF(max(8.0, font.pointSizeF() - 0.5))
        p.setFont(font)
        bar_x = self.LABEL_W
        bar_max = max(20, self.width() - self.LABEL_W - self.VAL_W)
        rows_bottom = self.PAD_TOP + len(self._daten) * self.ROW_H
        maxv = max((v for _, v, _ in self._daten), default=0) or 1
        # Gitternetz + Achsenticks
        for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
            x = int(bar_x + frac * bar_max)
            p.setPen(QPen(f["grid"], 1))
            p.drawLine(x, self.PAD_TOP, x, rows_bottom)
            p.setPen(QPen(f["muted"], 1))
            p.drawText(QRect(x - 30, rows_bottom + 2, 60, self.AX_H - 2),
                       int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                       self._fmt(maxv * frac))
        # Balken
        for i, (label, v, swatch) in enumerate(self._daten):
            y = self.PAD_TOP + i * self.ROW_H
            cy = y + self.ROW_H // 2
            bw = max(2, int(v / maxv * bar_max))
            if swatch:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(QColor(swatch)))
                p.drawRoundedRect(0, cy - 5, 10, 10, 2, 2)
            p.setPen(QPen(f["secondary"]))
            p.drawText(QRect(15, y, self.LABEL_W - 18, self.ROW_H),
                       int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), label)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(f["accent"]))
            p.drawRoundedRect(bar_x, cy - 8, bw, 16, 4, 4)
            p.setPen(QPen(f["text"]))
            p.drawText(QRect(bar_x + bw + 6, y, self.VAL_W + 80, self.ROW_H),
                       int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                       f"{self._fmt(v)} {self._einheit}".strip())
        p.setPen(QPen(f["baseline"], 1))
        p.drawLine(bar_x, self.PAD_TOP, bar_x, rows_bottom)
        p.end()


# --------------------------------------------------------------------------- #
# Kartenmaterial nachinstallieren – Auswahl-Dialog + Lauf-Dialog (QProcess)
# --------------------------------------------------------------------------- #
_REGION_MUSTER = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


class KartenmaterialDialog(QDialog):
    """Fragt ab, welches OSRM-Kartenmaterial nachgeladen wird: einzelne Geofabrik-Region
    oder zwei zusammengeführte Regionen (auf eine Bounding-Box zugeschnitten)."""

    # Beispiel-Regionen (freie Eingabe bleibt erlaubt; Geofabrik-Name unter …/germany/).
    REGIONEN = ["berlin", "brandenburg", "hamburg", "bayern",
                "baden-wuerttemberg", "sachsen", "hessen", "nordrhein-westfalen"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Kartenmaterial nachinstallieren")
        self.setMinimumWidth(540)
        lay = QVBoxLayout(self)

        einleitung = QLabel(
            "Neues OSRM-Kartenmaterial herunterladen und aufbereiten. Der Download läuft "
            "über Geofabrik, die Aufbereitung (osrm-extract/partition/customize) über Docker. "
            "Das kann je nach Region einige Minuten dauern.")
        einleitung.setWordWrap(True)
        lay.addWidget(einleitung)

        # --- Option A: einzelne Geofabrik-Region ---
        self.radio_region = QRadioButton("Einzelne Geofabrik-Region laden")
        self.radio_region.setChecked(True)
        lay.addWidget(self.radio_region)

        self.combo_region = AuswahlFeld()
        self.combo_region.setEditable(True)
        self.combo_region.addItems(self.REGIONEN)
        self.combo_region.setCurrentText("berlin")
        reg_zeile = QHBoxLayout()
        reg_zeile.addSpacing(26)
        reg_zeile.addWidget(QLabel("Region:"))
        reg_zeile.addWidget(self.combo_region, 1)
        lay.addLayout(reg_zeile)

        hinweis_region = QLabel(
            "Name des Geofabrik-Extrakts unter …/germany/. Freie Eingabe erlaubt, "
            "z. B. „berlin“, „bayern“ oder „baden-wuerttemberg“.")
        hinweis_region.setWordWrap(True)
        hinweis_region.setStyleSheet("color: gray; font-size: 11px;")
        h1 = QHBoxLayout()
        h1.addSpacing(26)
        h1.addWidget(hinweis_region, 1)
        lay.addLayout(h1)

        # --- Option B: zwei Regionen zusammenführen ---
        self.radio_gross = QRadioButton(
            "Zwei Regionen zusammenführen (auf Bounding-Box zugeschnitten)")
        lay.addWidget(self.radio_gross)
        hinweis_gross = QLabel(
            "Kombinierter, auf eine Bounding-Box zugeschnittener Extrakt – nützlich, wenn das "
            "Liefergebiet über eine Extrakt-Grenze reicht. Regionen und Bounding-Box über "
            "Umgebungsvariablen (siehe scripts/osrm_prepare.sh). Braucht „osmium“ (osmium-tool).")
        hinweis_gross.setWordWrap(True)
        hinweis_gross.setStyleSheet("color: gray; font-size: 11px;")
        h2 = QHBoxLayout()
        h2.addSpacing(26)
        h2.addWidget(hinweis_gross, 1)
        lay.addLayout(h2)

        # --- Downloadwarnung (vor dem Start; Bestätigung = OK-Knopf) ---
        warn = QLabel(
            "⚠ Große Downloads: je nach Region von wenigen hundert MB bis über 1 GB. "
            "Nur mit genug Speicherplatz und stabiler Verbindung starten.")
        warn.setWordWrap(True)
        warn.setStyleSheet(
            "QLabel { background: rgba(224,122,63,0.15); border: 1px solid #e07a3f; "
            "border-radius: 8px; padding: 8px 10px; font-size: 11px; }")
        lay.addWidget(warn)

        # Region-Auswahl nur aktiv, wenn Option A gewählt ist.
        self.radio_region.toggled.connect(self.combo_region.setEnabled)

        knoepfe = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        knoepfe.button(QDialogButtonBox.StandardButton.Ok).setText(
            "Herunterladen & aufbereiten")
        knoepfe.accepted.connect(self.accept)
        knoepfe.rejected.connect(self.reject)
        lay.addWidget(knoepfe)

    def auswahl(self) -> dict:
        """Getroffene Auswahl als Dict: name (=OSRM_DATA), Skript-Args und Zusatz-ENV.
        Wirft ValueError bei einer Region außerhalb des erlaubten Musters – schützt
        scripts/osrm_prepare.sh (baut daraus einen Dateipfad) vor Pfad-Traversal über
        die frei editierbare Combobox (z. B. '../../../../tmp/x')."""
        if self.radio_gross.isChecked():
            return {"modus": "merge", "name": "custom-latest",
                    "args": ["--merge"], "env": {}}
        region = (self.combo_region.currentText().strip().lower() or "berlin")
        if not _REGION_MUSTER.fullmatch(region):
            raise ValueError(
                f"Ungültige Region „{region}“ – erlaubt sind nur Kleinbuchstaben, Ziffern "
                "und Bindestriche (z. B. „berlin“)."
            )
        return {"modus": "single", "name": f"{region}-latest",
                "args": [], "env": {"OSRM_REGION": region}}


class KartenmaterialLaufDialog(QDialog):
    """Führt scripts/osrm_prepare.sh nicht-blockierend per QProcess aus, zeigt die Ausgabe
    live an und bietet Abbrechen. Behandelt Exit 3 (osmium fehlt) und den Erfolgsfall."""

    def __init__(self, repo_wurzel: Path, auswahl: dict, parent=None, on_erfolg=None):
        super().__init__(parent)
        self._repo = repo_wurzel
        self._auswahl = auswahl
        self._on_erfolg = on_erfolg      # Callback(name) trägt OSRM_DATA in die .env ein
        self._proc: QProcess | None = None

        self.setWindowTitle(f"Kartenmaterial aufbereiten – {auswahl['name']}")
        self.setMinimumSize(720, 480)
        lay = QVBoxLayout(self)

        self.status = QLabel("Starte …")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("font-weight: 600;")
        lay.addWidget(self.status)

        self.ausgabe = QPlainTextEdit()
        self.ausgabe.setReadOnly(True)
        self.ausgabe.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.ausgabe.setMaximumBlockCount(20000)
        lay.addWidget(self.ausgabe, 1)

        # Hinweis für den osmium-Fehlerfall (Exit 3) – erst bei Bedarf sichtbar.
        self.osmium_box = QFrame()
        self.osmium_box.setVisible(False)
        self.osmium_box.setStyleSheet(
            "QFrame { background: rgba(224,122,63,0.15); border: 1px solid #e07a3f; "
            "border-radius: 8px; } QLabel { border: none; }")
        obl = QVBoxLayout(self.osmium_box)
        otxt = QLabel(
            "Für die zusammengeführte Region fehlt das Werkzeug „osmium“ (osmium-tool). Bitte den folgenden "
            "Befehl selbst im Terminal ausführen – die Anwendung fragt bewusst kein sudo-Passwort ab "
            "und ruft weder pkexec noch sudo auf:")
        otxt.setWordWrap(True)
        obl.addWidget(otxt)
        self.osmium_cmd = QLineEdit("sudo dnf install osmium-tool")
        self.osmium_cmd.setReadOnly(True)
        self.osmium_cmd.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        obl.addWidget(self.osmium_cmd)
        okopf = QHBoxLayout()
        self.btn_copy = QPushButton("Befehl kopieren")
        self.btn_copy.clicked.connect(self._kopiere_osmium)
        okopf.addWidget(self.btn_copy)
        nachher = QLabel("Danach die Aufbereitung erneut starten.")
        nachher.setStyleSheet("color: gray;")
        okopf.addWidget(nachher)
        okopf.addStretch(1)
        obl.addLayout(okopf)
        lay.addWidget(self.osmium_box)

        # Hinweis für den Erfolgsfall – erst nach Exit 0 sichtbar.
        self.erfolg_box = QFrame()
        self.erfolg_box.setVisible(False)
        self.erfolg_box.setStyleSheet(
            "QFrame { background: rgba(76,175,80,0.14); border: 1px solid #4caf50; "
            "border-radius: 8px; } QLabel { border: none; }")
        ebl = QVBoxLayout(self.erfolg_box)
        self.erfolg_text = QLabel("")
        self.erfolg_text.setWordWrap(True)
        ebl.addWidget(self.erfolg_text)
        self.btn_env = QPushButton(f"OSRM_DATA={auswahl['name']} in .env eintragen")
        self.btn_env.clicked.connect(self._env_eintragen)
        if self._on_erfolg is None:
            self.btn_env.setVisible(False)
        ebl.addWidget(self.btn_env)
        lay.addWidget(self.erfolg_box)

        knoepfe = QHBoxLayout()
        knoepfe.addStretch(1)
        self.btn_abbrechen = QPushButton("Abbrechen")
        self.btn_abbrechen.clicked.connect(self._abbrechen_oder_schliessen)
        knoepfe.addWidget(self.btn_abbrechen)
        lay.addLayout(knoepfe)

        self._starte()

    # -- Prozess-Steuerung -------------------------------------------------- #
    def _starte(self) -> None:
        skript = str(self._repo / "scripts" / "osrm_prepare.sh")
        args = [skript] + list(self._auswahl["args"])
        proc = QProcess(self)
        proc.setWorkingDirectory(str(self._repo))
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        umgebung = QProcessEnvironment.systemEnvironment()
        for schluessel, wert in self._auswahl["env"].items():
            umgebung.insert(schluessel, wert)
        proc.setProcessEnvironment(umgebung)
        proc.readyReadStandardOutput.connect(self._ausgabe_lesen)
        proc.finished.connect(self._fertig)
        proc.errorOccurred.connect(self._proc_fehler)
        self._proc = proc
        env_text = " ".join(f"{k}={v}" for k, v in self._auswahl["env"].items())
        befehl = f"{env_text + ' ' if env_text else ''}bash {skript} " \
                 f"{' '.join(self._auswahl['args'])}".strip()
        self.status.setText("Läuft … (Fenster bleibt bedienbar, Abbrechen jederzeit möglich)")
        self.ausgabe.appendPlainText(f"$ {befehl}\n")
        proc.start("bash", args)

    def _ausgabe_lesen(self) -> None:
        if self._proc is None:
            return
        roh = bytes(self._proc.readAllStandardOutput()).decode("utf-8", errors="replace")
        cursor = self.ausgabe.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(roh)
        self.ausgabe.setTextCursor(cursor)
        self.ausgabe.ensureCursorVisible()

    def _fertig(self, exit_code: int, _status) -> None:
        self._proc = None
        self.btn_abbrechen.setText("Schließen")
        if exit_code == 0:
            self.status.setText("Fertig ✓ – Kartenmaterial aufbereitet.")
            self.erfolg_text.setText(
                f"Der Extrakt „{self._auswahl['name']}“ ist fertig. Damit die Tourenplanung ihn "
                "nutzt, muss in der .env  OSRM_DATA=" + self._auswahl['name'] + "  stehen und der "
                "OSRM-Dienst neu gestartet werden:\n\n"
                "    docker compose up -d osrm\n\n"
                "Anschließend die Touren neu berechnen.")
            self.erfolg_box.setVisible(True)
        elif exit_code == 3:
            self.status.setText("Abgebrochen – „osmium“ fehlt (siehe Hinweis unten).")
            self.osmium_box.setVisible(True)
        else:
            self.status.setText(
                f"Fehlgeschlagen (Exit {exit_code}) – Ursache in der Ausgabe oben.")

    def _proc_fehler(self, fehler) -> None:
        # FailedToStart feuert kein finished – hier selbst aufräumen.
        if fehler == QProcess.ProcessError.FailedToStart:
            self.ausgabe.appendPlainText(
                "\n[FEHLER] „bash“ konnte nicht gestartet werden – ist bash im PATH?")
            self.status.setText("Fehler – nicht gestartet.")
            self.btn_abbrechen.setText("Schließen")
            self._proc = None

    # -- Knöpfe ------------------------------------------------------------- #
    def _abbrechen_oder_schliessen(self) -> None:
        if self._proc is not None and self._proc.state() != QProcess.ProcessState.NotRunning:
            self._proc.kill()
            self._proc.waitForFinished(3000)
            self.status.setText("Abgebrochen.")
            self.btn_abbrechen.setText("Schließen")
            self._proc = None
        else:
            self.accept()

    def _kopiere_osmium(self) -> None:
        QApplication.clipboard().setText(self.osmium_cmd.text())
        self.btn_copy.setText("Kopiert ✓")

    def _env_eintragen(self) -> None:
        if self._on_erfolg is not None:
            self._on_erfolg(self._auswahl["name"])
        self.btn_env.setText("In .env eingetragen ✓")
        self.btn_env.setEnabled(False)

    def closeEvent(self, event) -> None:
        # Läuft noch ein Prozess, sauber beenden (kein verwaister osrm-extract-Lauf).
        if self._proc is not None and self._proc.state() != QProcess.ProcessState.NotRunning:
            self._proc.kill()
            self._proc.waitForFinished(3000)
        super().closeEvent(event)


class Hauptfenster(QMainWindow):
    """Registerkarten für Start/Kunden/Fahrzeuge/Übergabepunkte/Berechnen/Routen + Log."""

    def __init__(self):
        super().__init__()
        self.repo_wurzel = REPO_WURZEL
        self.env_pfad = ENV_PFAD
        self.daten_dir = DATEN_DIR
        self.output_dir = OUTPUT_DIR

        self._prozess: QProcess | None = None
        self._nach_erfolg = None  # Callback, das nach Exit 0 läuft
        # Rohausgabe des laufenden Prozesses. „Varianten vergleichen“ liest sie hinterher aus
        # (scripts/vergleiche_modi.py druckt seine Tabelle auf die Konsole – das Skript bleibt
        # damit die eine Quelle und für sich allein benutzbar).
        self._prozess_puffer: list[str] = []
        self._varianten: dict | None = None      # letzter Vergleichslauf (output/varianten.json)
        # Letzte Verbesserungssuche (output/verbesserungen.json) – die Entscheidungsliste.
        self._verbesserungen: dict | None = None
        self._geo_worker: GeokodierWorker | None = None
        self._geo_button: QPushButton | None = None
        self._geo_callback = None
        self.run_buttons: list[QPushButton] = []
        self._osrm_data: str | None = None      # aktuell wirksamer OSRM-Extrakt (aus .env/config)
        self._nachinstall_dialog = None         # Referenz auf den Nachinstallieren-Dialog (kein GC)

        # Offene Änderungen. Ersetzt die vier „Speichern“-Knöpfe: gespeichert wird beim
        # Reiterwechsel, mit Strg+S, vor jedem Lauf und beim Schließen. Ohne diese Marker
        # wüsste niemand, dass etwas offen ist – genau das war vorher der Zustand.
        self._dirty_tabellen = False
        self._dirty_env = False
        self._laedt_tabellen = False   # unterdrückt Dirty-Meldungen beim Befüllen aus der CSV
        self._watcher: QFileSystemWatcher | None = None

        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION} – Daten & Ergebnisse")
        _icon = self.repo_wurzel / "gui" / "logo.png"
        if _icon.exists():
            self.setWindowIcon(QIcon(str(_icon)))
        self.resize(1080, 820)
        self.setMinimumSize(820, 600)

        self._baue_ui()
        self._lade_werte()
        self._verdrahte_autosave()    # erst nach _lade_werte: sonst gilt das Vorbelegen als Änderung
        self.zeige_bereich("planung")   # die App öffnet im Arbeitsplatz

        # Tabellen/Routen/Dashboard/Kartenabdeckung NICHT hier synchron laden – das würde
        # das Fenster bis zu ~0,3-0,5 s (244 Kunden, 1,4-MB tours.json) hinter einem
        # Blackscreen verstecken. Stattdessen sofort sichtbar werden (main() ruft danach
        # show()) und erst NACH dem ersten Frame nachladen (0-ms-Timer feuert, sobald die
        # Event-Loop das erste Mal läuft).
        QTimer.singleShot(0, self._nachladen_nach_start)

    def _nachladen_nach_start(self) -> None:
        """Lädt Tabellen/Routen/Dashboard/Kartenabdeckung – einmalig, kurz nach dem ersten
        sichtbaren Frame (siehe __init__: QTimer.singleShot(0, ...))."""
        # Beim Start automatisch alle Tabellen laden.
        self._lade_alle_tabellen(still=False)
        # Falls schon ein Ergebnis vorliegt, Routen-Baum und Dashboard vorfüllen.
        self._lade_routen(still=True)
        self._lade_dashboard(still=True)
        # Kartenabdeckung anzeigen + Kunden außerhalb der Abdeckung prüfen (beim Start).
        self._aktualisiere_kartenmaterial()
        # Zusagen: letzter Vergleichslauf + letzte Verbesserungssuche + was die Parameter
        # zuletzt gekostet haben.
        self._lade_varianten()
        self._lade_verbesserungen()
        self._cockpit_aktualisieren()

        self._log_zeile(f"Repo-Wurzel: {self.repo_wurzel}")
        if self.env_pfad.exists():
            self._log_zeile(f".env geladen: {self.env_pfad}")
        else:
            self._log_zeile("Keine .env gefunden – Defaults aus config.py vorbelegt.")
        self._log_zeile("Bereit.")

    # ---- UI-Aufbau -------------------------------------------------------- #
    def _baue_werkzeugleiste(self) -> None:
        """Eine Werkzeugleiste, EINE Primäraktion. Sie ersetzt die bisherigen Dubletten:
        zweimal „Berechnen“, zweimal „Hilfe“, „Karte/Auswertung/Report öffnen“ auf der
        Startseite UND im Routen-Reiter."""
        leiste = QToolBar("Hauptaktionen")
        leiste.setObjectName("hauptleiste")     # gui/design.py stylt sie darüber
        leiste.setMovable(False)
        leiste.setIconSize(QRect(0, 0, 18, 18).size())
        self.addToolBar(leiste)

        self.btn_berechnen = QPushButton("▶ Berechnen")
        self.btn_berechnen.setObjectName("primaer")   # die EINE gefüllte Aktion im Fenster
        self.btn_berechnen.setToolTip(
            "Speichert alle Tabellen, importiert sie und optimiert die Touren.\n"
            "docker compose run --rm app python orchestrator/run_pipeline.py --source datei"
        )
        self.btn_berechnen.setMinimumHeight(32)
        self.btn_berechnen.clicked.connect(self._starte_berechnen)
        leiste.addWidget(self.btn_berechnen)
        self.run_buttons.append(self.btn_berechnen)

        # ↶ RÜCKGÄNGIG – und ohne das ist alles andere hier wertlos.
        #
        # Betriebsleiter, 14.07.2026: „ich habe gerade hin und her geplant und dabei fällt mir auf,
        # dass ein Zurückbutton irgendwie gut wäre, denn wenn man zu viel ändert und etwas blöd
        # läuft, dann muss ich alles zurückmachen, dass es wieder im Ausgangszustand ist."
        #
        # Der Routen-Editor hatte einen Undo-Stapel. Die PLANUNG – der Ort, an dem tatsächlich
        # geplant wird – hatte KEINEN. Wer eine Tour auflöst oder im Gantt umhängt, konnte es
        # nicht zurücknehmen. Also probiert man nichts aus, sondern rechnet im Kopf mit. Genau
        # das soll die App abnehmen.
        self.btn_undo = QPushButton("↶ Rückgängig")
        self.btn_undo.setShortcut(QKeySequence.StandardKey.Undo)     # Strg+Z
        self.btn_undo.setEnabled(False)
        self.btn_undo.clicked.connect(self._undo)
        leiste.addWidget(self.btn_undo)

        self.btn_ausgangszustand = QPushButton("⟲ Auf den letzten Lauf zurück")
        self.btn_ausgangszustand.setToolTip(
            "Verwirft ALLE Umplanungen und stellt den Plan wieder her, den das letzte "
            "▶ Berechnen erzeugt hat.")
        self.btn_ausgangszustand.setEnabled(False)
        self.btn_ausgangszustand.clicked.connect(self._auf_ausgangszustand)
        leiste.addWidget(self.btn_ausgangszustand)

        # Der Knopf „⟳ Zeiten aktualisieren“ ist am 14.07.2026 entfallen. Er erschien nur,
        # wenn sich AUSSCHLIESSLICH Zeitanker geändert hatten – und Zeitanker gibt es im
        # Runden-Modell nicht mehr (die Runde setzt die Abfahrt). Er war damit unerreichbar.
        # Wer Zeiten nachrechnen will, tut es im Routen-Editor: Dort geschieht es nach jedem
        # Eingriff von selbst.

        # Zustandsanzeige: ungespeicherte Tabellen / veraltetes Ergebnis. Beides war bisher
        # unsichtbar – die App wusste es, sagte es aber nicht.
        self.lbl_zustand = QLabel("")
        self.lbl_zustand.setStyleSheet("font-size: 12px; margin-left: 10px;")
        leiste.addWidget(self.lbl_zustand)

        fueller = QWidget()
        fueller.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        leiste.addWidget(fueller)

        # Das eigentliche Ausgabe-Produkt für die Fahrer: je Mensch ein Routenheft und eine
        # Karte mit allen seinen Touren. Ein eigener Knopf, weil er etwas ERZEUGT (die Einträge
        # im Export-Menü öffnen nur, was der Berechnungslauf schon geschrieben hat).
        self.btn_fahrer_docs = QPushButton("📄 Ausgabedokumente erzeugen")
        self.btn_fahrer_docs.setToolTip(
            "Erzeugt für jeden Fahrer ein Routen-PDF (alle seine Touren, je Runde eine Seite) "
            "und eine Karte mit allen seinen Routen.\nAblage: output/fahrer-dokumente/<Fahrer>/")
        self.btn_fahrer_docs.clicked.connect(self._erzeuge_ausgabedokumente)
        leiste.addWidget(self.btn_fahrer_docs)

        self.btn_export = QPushButton("Exportieren ▾")
        menue = QMenu(self)
        menue.addAction("Karte (alle Touren)", lambda: self._oeffne("output/karte.html"))
        menue.addAction("Auswertung", lambda: self._oeffne("output/dashboard.html"))
        menue.addAction("Report", lambda: self._oeffne("output/report.md"))
        menue.addSeparator()
        menue.addAction("Fahrer-Dokumente-Ordner öffnen",
                        lambda: self._oeffne("output/fahrer-dokumente"))
        menue.addAction("Ausgabe-Ordner öffnen", lambda: self._oeffne("output"))
        self.btn_export.setMenu(menue)
        leiste.addWidget(self.btn_export)

        self.btn_hilfe = QPushButton("❓ Hilfe")
        self.btn_hilfe.setToolTip("Bedienungsanleitung öffnen")
        self.btn_hilfe.clicked.connect(self._oeffne_hilfe)
        leiste.addWidget(self.btn_hilfe)

    def _baue_ui(self) -> None:
        self._baue_werkzeugleiste()

        zentral = QWidget()
        self.setCentralWidget(zentral)
        haupt_layout = QVBoxLayout(zentral)

        splitter = _splitter(Qt.Orientation.Vertical)

        # --- Vier Bereiche statt sechs Reiter ---
        # Sechs gleichrangige Reiter erzwangen ein Karussell: Daten pflegen (3 Reiter),
        # Parameter setzen (1), rechnen (Knopf auf 2 Reitern), Ergebnis ansehen (2).
        # Jetzt: eine Seitenspalte mit den vier Dingen, die man wirklich tut. Die drei
        # Stammdaten-Tabellen bleiben Reiter INNERHALB ihres Bereichs – das ist der
        # legitime Reiter-Fall: gleichrangige Sichten auf dasselbe Objekt.
        bereich = QWidget()
        bereich_layout = QHBoxLayout(bereich)
        bereich_layout.setContentsMargins(0, 0, 0, 0)
        bereich_layout.setSpacing(0)

        self.seitenspalte = QListWidget()
        self.seitenspalte.setObjectName("seitenspalte")
        self.seitenspalte.setFixedWidth(186)
        self.seitenspalte.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self.seiten = QStackedWidget()
        # Die Titel stehen in BEREICH_TITEL – EINE Quelle. Sie werden hier gesetzt und in
        # _aktualisiere_zustand neu geschrieben (Marken „●“/„⚠“); zwei Listen liefen
        # auseinander, sobald ein Bereich dazukam.
        for schluessel, bauer in (
            ("planung", self._baue_tab_routen),
            ("auswertung", self._baue_seite_auswertung),
            ("cockpit", self._baue_seite_cockpit),
            ("stammdaten", self._baue_seite_stammdaten),
            ("einstellungen", self._baue_tab_berechnen),
        ):
            eintrag = QListWidgetItem(self.BEREICH_TITEL[schluessel])
            eintrag.setData(Qt.ItemDataRole.UserRole, schluessel)
            self.seitenspalte.addItem(eintrag)
            self.seiten.addWidget(bauer())

        self.seitenspalte.currentRowChanged.connect(self._bereich_gewechselt)
        bereich_layout.addWidget(self.seitenspalte)
        bereich_layout.addWidget(self.seiten, 1)
        splitter.addWidget(bereich)

        # --- Status: Fortschrittsbalken + (einklappbares) Log ---
        status_box = QWidget()
        status_layout = QVBoxLayout(status_box)
        status_layout.setContentsMargins(0, 4, 0, 0)

        zeile = QHBoxLayout()
        self.status_label = QLabel("Bereit.")
        self.fortschritt = QProgressBar()
        self.fortschritt.setRange(0, 100)
        self.fortschritt.setValue(0)
        self.fortschritt.setTextVisible(True)
        self.fortschritt.setFormat("%p % fertig")
        self.details_btn = QPushButton("Details ▸")
        self.details_btn.setCheckable(True)
        self.details_btn.setMaximumWidth(120)
        self.details_btn.toggled.connect(self._toggle_log)
        # Hilfe sitzt jetzt in der Werkzeugleiste – einmal, nicht zweimal.
        zeile.addWidget(self.status_label)
        zeile.addWidget(self.fortschritt, 1)
        zeile.addWidget(self.details_btn)
        status_layout.addLayout(zeile)

        # Log bleibt für Details verfügbar, aber standardmäßig ausgeblendet.
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.log.setMaximumBlockCount(10000)
        self.log.setVisible(False)
        status_layout.addWidget(self.log)
        splitter.addWidget(status_box)

        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 0)
        haupt_layout.addWidget(splitter)

    def _baue_seite_stammdaten(self) -> QWidget:
        """Kunden · Fahrzeuge · Übergabepunkte. Drei gleichrangige Sichten auf ein Objekt –
        hier sind Reiter richtig (anders als auf oberster Ebene)."""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(12, 10, 12, 12)
        self.stamm_reiter = QTabWidget()
        self.stamm_reiter.addTab(self._baue_tab_kunden(), "Kunden")
        self.stamm_reiter.addTab(self._baue_tab_fahrer(), "Fahrer")
        # FAHRZEUGE und ÜBERGABEPUNKTE sind nicht mehr sichtbar (14.07.2026):
        #  * Fahrzeuge – der Planer braucht sie nicht („Stammdaten, Fahrzeuge brauch ich nicht“).
        #    Die Fahrzeuge bleiben in daten/fahrzeuge.csv und im Solver; nur die Tabelle ist weg.
        #    Ihre beiden Spalten `anker_typ`/`anker_zeit` waren ohnehin wirkungslos – ein
        #    ausfüllbares Feld ohne Wirkung ist schlimmer als keines.
        #  * Übergabepunkte – die Datei ist leer und bleibt es (Split/Sync sind abgeschaltet).
        #    Ein Reiter mit einer leeren Tabelle und drei Knöpfen ohne Gegenstand.
        # Die Widgets werden weiterhin GEBAUT (die Lade-/Speicherwege hängen an ihnen), nur
        # nicht mehr angezeigt. Wer sie zurückholen will, hängt zwei addTab-Zeilen wieder ein.
        self._tab_fahrzeuge = self._baue_tab_fahrzeuge()
        self._tab_sync = self._baue_tab_sync()
        v.addWidget(self.stamm_reiter)
        return w

    def _baue_seite_auswertung(self) -> QWidget:
        """Die Auswertung gehört ins Fenster, nicht in den Browser: Sie ist ein Bereich der
        App wie die anderen vier – ein Ergebnis, das man ansieht, kein Export, den man
        weiterreicht. Gezeigt wird dasselbe `output/dashboard.html`, das auch der Export
        schreibt (eine Quelle, keine zweite Wahrheit); vor dem Anzeigen wird es aus der
        aktuellen `tours.json` neu gebaut, damit Änderungen aus dem Routen-Editor drinstehen."""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        self.auswertung_view = None
        try:
            from PySide6.QtWebEngineCore import QWebEngineSettings
            from PySide6.QtWebEngineWidgets import QWebEngineView
            self.auswertung_view = QWebEngineView()
            einst = self.auswertung_view.settings()
            einst.setAttribute(
                QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
            v.addWidget(self.auswertung_view, 1)
        except ImportError:
            platzhalter = QLabel(
                "Die Auswertung kann nicht im Fenster angezeigt werden (QtWebEngine fehlt).\n"
                "Über „Exportieren → Auswertung“ im Browser öffnen.")
            platzhalter.setAlignment(Qt.AlignmentFlag.AlignCenter)
            platzhalter.setStyleSheet(f"color: {design.f('fg_muted')};")
            v.addWidget(platzhalter, 1)

        leiste = QHBoxLayout()
        leiste.setContentsMargins(8, 6, 8, 6)
        self.btn_auswertung_browser = QPushButton("Im Browser öffnen")
        self.btn_auswertung_browser.setToolTip(
            "Schreibt output/dashboard.html (eigenständiges Farbschema, zum Weitergeben)\n"
            "und öffnet sie im Browser.")
        self.btn_auswertung_browser.clicked.connect(self._auswertung_im_browser)
        leiste.addWidget(self.btn_auswertung_browser)
        leiste.addStretch(1)
        self.lbl_auswertung_stand = QLabel("")
        self.lbl_auswertung_stand.setStyleSheet(
            f"color: {design.f('fg_muted')}; font-size: 11px;")
        leiste.addWidget(self.lbl_auswertung_stand)
        v.addLayout(leiste)
        return w

    def _baue_auswertung_html(self, ziel: Path, farben=None) -> None:
        """Erzeugt die Auswertungsseite aus der aktuellen tours.json.

        ZWEI HÄUTE, EIN INHALT: Im Fenster bekommt die Seite die Farben der App (sonst sitzt
        dort ein heller Karton in einer dunklen Anwendung), als Export behält sie ihr
        eigenständiges Schema – sie wird ja weitergegeben und soll für sich stehen. Deshalb
        zwei Dateien: `auswertung_fenster.html` (eingebettet) und `dashboard.html` (Export)."""
        sys.path.insert(0, str(self.repo_wurzel / "output-agent"))
        import dashboard_export
        sol = json.loads((self.output_dir / "tours.json").read_text(encoding="utf-8"))
        # Im Runden-Modell steht der Fahrer in der Lösung – nicht in fahrzeuge.csv. Ohne
        # diese Zusammenführung stünde die Auswertung mit lauter „kein Fahrer“ da.
        fahrer = self._fahrer_zuordnung(sol)
        arbeit = self._arbeitszeit_sek(sol)
        # `fahrer_kapazitaet` ist NICHT die Ladekapazität (die gibt es nicht mehr), sondern die
        # Arbeitszeit der MENSCHEN – wer 20 Wochenstunden hat, wird kleiner gerechnet.
        #
        # Atomar (common/atomar.py): `write_text` braucht Schreibrecht AN DER DATEI. Lag dort
        # eine Datei aus einem Container-Lauf (der lief bis zum 14.07. als root), scheiterte
        # der Export mit „[Errno 13] Keine Berechtigung“ – dieselbe Meldung, die Tom für
        # `.eingabe_stand.json` gemeldet hat. Ersetzen statt überschreiben braucht nur das
        # Verzeichnis.
        from common import atomar
        atomar.schreibe_text(
            ziel,
            dashboard_export.baue_html(sol, f"{APP_NAME} – Auswertung", fahrer,
                                       farben=farben,
                                       fahrer_kapazitaet=self._fahrer_kapazitaeten(arbeit)))

    def _auswertung_im_browser(self) -> None:
        """Export-Fassung schreiben (eigene Farben, ohne App-Haut) und öffnen."""
        if not (self.output_dir / "tours.json").exists():
            self._log_fehler("Noch kein Ergebnis – erst „▶ Berechnen“.")
            return
        try:
            self._baue_auswertung_html(self.output_dir / "dashboard.html", farben=None)
        except Exception as exc:  # noqa: BLE001
            self._log_fehler(f"Auswertung konnte nicht geschrieben werden: {exc}")
            return
        self._oeffne("output/dashboard.html")

    def _lade_auswertung(self, still: bool = True) -> None:
        """Baut die Auswertung aus der aktuellen tours.json und zeigt sie im Fenster."""
        if getattr(self, "auswertung_view", None) is None:
            return
        tours = self.output_dir / "tours.json"
        ziel = self.output_dir / "auswertung_fenster.html"
        if not tours.exists():
            self.lbl_auswertung_stand.setText("Noch keine Auswertung – erst ▶ Berechnen.")
            self.auswertung_view.setHtml(
                "<body style='font-family:system-ui;padding:40px;color:#898781'>"
                "<h2>Noch keine Auswertung</h2>"
                "<p>Erst „▶ Berechnen“ ausführen – danach stehen hier Kennzahlen, "
                "Diagramme und die Tabelle je Route.</p></body>")
            return
        try:
            self._baue_auswertung_html(ziel, farben=design.web_farben())
        except Exception as exc:  # noqa: BLE001
            # Nicht neu bauen können heißt nicht: nichts zeigen. Liegt eine ältere
            # dashboard.html da, ist sie besser als eine leere Seite – aber sie wird als
            # alt ausgewiesen, damit niemand veraltete Zahlen für frisch hält.
            if not still:
                self._log_fehler(f"Auswertung konnte nicht neu gebaut werden: {exc}")
            if not ziel.exists():
                self.lbl_auswertung_stand.setText("Auswertung nicht erzeugbar (siehe Details).")
                return
            self.lbl_auswertung_stand.setText("Auswertung veraltet (Neuaufbau fehlgeschlagen).")
            self.auswertung_view.load(QUrl.fromLocalFile(str(ziel)))
            return

        self.auswertung_view.load(QUrl.fromLocalFile(str(ziel)))
        self.lbl_auswertung_stand.setText(
            f"Stand: {datetime.datetime.fromtimestamp(ziel.stat().st_mtime):%d.%m.%Y %H:%M}")

    # ---- Navigation ------------------------------------------------------- #
    # „Zusagen“ ist ein eigener Bereich und kein Reiter in den Einstellungen: Was der Betrieb dem
    # Kunden verspricht (Runden, Fristen, Rückkehr, Prio), ist die Entscheidung, um die es in
    # diesem Programm geht – die Technik daneben (Depot, Solver-Rechenzeit, Kartenmaterial)
    # stellt man einmal ein und nie wieder.
    # REIHENFOLGE = ARBEITSABLAUF. Die App öffnet im Arbeitsplatz, nicht auf einer Startseite:
    # „Überblick schaue ich gar nicht an“ (Tom, 14.07.2026). Der Bereich ist entfallen; seine
    # fünf Kennzahlen stehen jetzt in der Planung über dem Gantt, wo man sie beim Planen sieht.
    # Danach die Auswertung (sein wichtigster Bereich), dann die Zusagen (das Verhandelte),
    # dann die Stammdaten (selten) und zuletzt die Technik.
    BEREICHE = ["planung", "auswertung", "cockpit", "stammdaten", "einstellungen"]
    BEREICH_TITEL = {
        "planung": "Planung", "auswertung": "Auswertung", "cockpit": "Zusagen",
        "stammdaten": "Stammdaten", "einstellungen": "Einstellungen",
    }

    def zeige_bereich(self, schluessel: str) -> None:
        if schluessel in self.BEREICHE:
            self.seitenspalte.setCurrentRow(self.BEREICHE.index(schluessel))

    def _bereich_gewechselt(self, zeile: int) -> None:
        # Bereichswechsel ist der Speicherzeitpunkt (die „Speichern“-Knöpfe sind weg).
        self._speichere_offenes(still=True)
        if 0 <= zeile < self.seiten.count():
            self.seiten.setCurrentIndex(zeile)
        # Die Auswertung wird beim Betreten frisch gebaut – sonst zeigt sie die Zahlen des
        # letzten Solverlaufs, obwohl der Editor die Touren inzwischen verändert hat.
        if 0 <= zeile < len(self.BEREICHE) and self.BEREICHE[zeile] == "auswertung":
            self._lade_auswertung(still=True)
        # Dasselbe für die Zusagen: Was ein Parameter zuletzt gekostet hat, steht in der
        # tours.json des letzten Laufs – die kann sich seit dem letzten Betreten geändert haben.
        if 0 <= zeile < len(self.BEREICHE) and self.BEREICHE[zeile] == "cockpit":
            self._cockpit_aktualisieren()

    def _toggle_log(self, sichtbar: bool) -> None:
        self.log.setVisible(sichtbar)
        self.details_btn.setText("Details ▾" if sichtbar else "Details ▸")

    # ---- Offene Änderungen, automatisches Speichern, Dateiwächter ---------- #
    def _verdrahte_autosave(self) -> None:
        """Ersetzt die entfernten „Speichern“-Knöpfe. Muss nach _baue_ui laufen."""
        for tab in (self.tabelle_kunden, self.tabelle_fahrzeuge, self.tabelle_sync,
                    self.tabelle_fahrer_stamm):
            tab.itemChanged.connect(self._tabelle_geaendert)
        for feld in (self.feld_depot_name, self.feld_adresse):
            feld.textChanged.connect(self._env_geaendert)
        for feld_zeit in (*self.felder_runde, *self.felder_frist):
            feld_zeit.timeChanged.connect(self._env_geaendert)
        # Die acht Rundenzeiten wirken sofort auf die Fensteranzeige („2:45 h statt 2:00 h“)
        # und die Widerspruchsprüfung – nicht erst nach dem Speichern.
        for feld_zeit in (*self.felder_runde, *self.felder_frist):
            feld_zeit.timeChanged.connect(lambda _t: self._cockpit_runden_pruefen())
        for spin in (self.spin_lat, self.spin_lon, self.spin_haltezeit, self.spin_tourdauer,
                     self.spin_arbeitszeit, self.spin_wechsel, self.spin_solver_zeit,
                     self.spin_time_factor, self.spin_prio_anteil):
            spin.valueChanged.connect(self._env_geaendert)
        # Rückkehr-Modus und Prio-Quelle: erst JETZT verbinden (das Vorbelegen in _lade_werte
        # feuert `toggled`/`currentIndexChanged` und schriebe sonst die .env beim Start).
        for radio in self.radio_modus.values():
            radio.toggled.connect(self._modus_gewechselt)
        self.combo_prio_quelle.currentIndexChanged.connect(self._env_geaendert)
        # Beladezeit/Haltezeit/Arbeitszeit hängen an keiner Rundenprüfung – sie müssen die
        # Entscheidungsliste selbst als veraltet markieren (die Arbeitszeit tut es schon über
        # _cockpit_runden_pruefen, doppelt schadet nicht).
        for spin in (self.spin_wechsel, self.spin_haltezeit):
            spin.valueChanged.connect(lambda _v: self._zeige_verbesserungen())

        # Gespeichert wird beim Bereichswechsel (siehe _bereich_gewechselt) und mit Strg+S.
        QShortcut(QKeySequence.StandardKey.Save, self,
                  activated=lambda: self._speichere_offenes(still=False))

        # Dateiwächter: tours.json wird von der Pipeline UND vom Routen-Editor geschrieben.
        # Ersetzt „Aktualisieren“ (Startseite) und „Ergebnis laden“ (Routen-Reiter).
        self._watcher = QFileSystemWatcher(self)
        self._watcher.addPath(str(self.output_dir))
        if (self.output_dir / "tours.json").exists():
            self._watcher.addPath(str(self.output_dir / "tours.json"))
        self._watcher.fileChanged.connect(self._ergebnis_datei_geaendert)
        self._watcher.directoryChanged.connect(self._ergebnis_datei_geaendert)

    def _tabelle_geaendert(self, *_) -> None:
        if self._laedt_tabellen:
            return
        self._dirty_tabellen = True
        self._aktualisiere_zustand()

    def _env_geaendert(self, *_) -> None:
        if self._laedt_tabellen:
            return
        self._dirty_env = True
        self._aktualisiere_zustand()

    def _speichere_offenes(self, still: bool = True) -> bool:
        """Schreibt, was offen ist. Ohne offene Änderungen passiert nichts."""
        ok = True
        # DIE MARKE NUR LÖSCHEN, WENN WIRKLICH GESCHRIEBEN WURDE.
        #
        # Hier stand `self._dirty_* = False` BEDINGUNGSLOS – auch wenn das Speichern
        # fehlgeschlagen ist (Lesefehler an der CSV, fehlendes Schreibrecht, Datei gesperrt).
        # Der Punkt „●" am Bereich verschwand, die App sah aus, als läge alles auf der Platte.
        # Und `closeEvent` prüft genau diese Marken: Er versuchte es nicht noch einmal und
        # fragte auch nicht nach. Die Arbeit des Planers war beim Schließen weg, und die einzige
        # Spur war eine rote Zeile in einem eingeklappten Log.
        #
        # Bleibt die Marke stehen, wird der Nutzer bei jedem Bereichswechsel erneut behelligt –
        # das ist gewollt: Ein Speicherfehler, der nervt, ist besser als einer, der schweigt.
        if self._dirty_env:
            ok_env = self._speichere_env(still=still) is not False
            self._dirty_env = not ok_env
            ok = ok_env and ok
        if self._dirty_tabellen:
            ok_tab = self._speichere_alle_tabellen(still=still)
            self._dirty_tabellen = not ok_tab
            ok = ok_tab and ok
            self._aktualisiere_kartenmaterial()
        if not still and ok:
            self._setze_fortschritt(100, "Gespeichert ✓")
        self._aktualisiere_zustand()
        # Auch die Statuszeile im Überblick nachziehen: Wer einen Kunden anlegt und dann in
        # den Überblick wechselt, las dort weiter die alte Zahl – bis zum
        # nächsten Lauf oder Neustart. In einer Vorführung bleibt sie damit den ganzen
        # Termin lang falsch, denn niemand rechnet zwischendurch sieben Minuten.
        self._aktualisiere_start_status()
        return ok

    # ---- Was hat sich geändert: die Route oder nur die Uhrzeit? ------------ #
    @property
    def _stand_pfad(self) -> Path:
        return self.output_dir / ".eingabe_stand.json"

    def _stand_kern(self):
        if str(REPO_WURZEL) not in sys.path:
            sys.path.insert(0, str(REPO_WURZEL))
        from common import stand as _stand
        return _stand

    def _aenderungen(self) -> dict:
        """{"route": bool, "zeit": bool} – INHALTLICH, nicht nach Zeitstempel.

        Der alte Zeitstempel-Vergleich hielt jede Berührung einer CSV für eine Planänderung.
        „Fahrer vorschlagen“ schreibt die fahrzeuge.csv – und das Ergebnis galt als veraltet,
        obwohl sich keine einzige Route geändert hatte. Wer das ernst nahm, rechnete sieben
        Minuten für nichts."""
        tours = self.output_dir / "tours.json"
        if not tours.exists():
            return {"route": False, "zeit": False}
        st = self._stand_kern()
        jetzt = st.eingabe_stand(self.daten_dir, self.env_pfad)
        diff = st.vergleiche(jetzt, st.lade(self._stand_pfad))
        if not diff.get("unbekannt"):
            return diff

        # Kein gespeicherter Stand (CLI-Lauf, Ergebnis von früher): auf den alten
        # Zeitstempel-Vergleich zurückfallen, statt „alles in Ordnung“ zu behaupten.
        try:
            marke = tours.stat().st_mtime
            quellen = [self.daten_dir / n for n in
                       ("kunden.csv", "fahrzeuge.csv", "uebergabepunkte.csv")]
            quellen.append(self.env_pfad)
            juenger = any(p.exists() and p.stat().st_mtime > marke for p in quellen)
        except OSError:
            juenger = False
        return {"route": juenger, "zeit": False}

    def _merke_stand(self, nur_zeit: bool = False) -> None:
        """Eingabe-Fingerabdruck neben das Ergebnis legen – sonst weiß der nächste Start
        nicht, worauf `tours.json` beruht."""
        st = self._stand_kern()
        jetzt = st.eingabe_stand(self.daten_dir, self.env_pfad)
        if nur_zeit:
            # Nach reinem Nachrechnen ist die Route weiterhin die des letzten Solverlaufs –
            # den route-Hash NICHT mit überschreiben, sonst verschwindet eine echte Warnung.
            alt = st.lade(self._stand_pfad)
            if alt.get("route"):
                jetzt["route"] = alt["route"]
        try:
            self.output_dir.mkdir(parents=True, exist_ok=True)
            st.schreibe(self._stand_pfad, jetzt)
        except OSError as exc:
            self._log_fehler(f"Eingabe-Stand konnte nicht gespeichert werden: {exc}")

    def _ergebnis_veraltet(self) -> bool:
        """Die Stoppfolge stimmt nicht mehr – hier hilft nur ein neuer Solverlauf."""
        return bool(self._aenderungen()["route"])

    def _aktualisiere_zustand(self) -> None:
        """Die Zustandsanzeige in der Werkzeugleiste: offene Änderungen, veraltetes Ergebnis,
        von Hand bearbeitete Touren. Und der Punkt am Reitertitel."""
        if not hasattr(self, "lbl_zustand"):
            return
        offen = self._dirty_tabellen or self._dirty_env
        aend = self._aenderungen()
        teile = []
        if offen:
            teile.append('<span style="color:#c8892a;">● Nicht gespeichert</span>')
        if aend["route"] or aend["zeit"]:
            teile.append('<span style="color:#c8892a;">⚠ Daten geändert – Ergebnis veraltet</span>')
        if self._manuell_bearbeitet():
            teile.append('<span style="color:#7a8598;">✎ von Hand bearbeitet</span>')
        self.lbl_zustand.setText("&nbsp;&nbsp;·&nbsp;&nbsp;".join(teile))

        # Punkt am Bereich in der Seitenspalte: offene Änderungen / Probleme.
        marken = {
            "stammdaten": " ●" if self._dirty_tabellen else "",
            "einstellungen": " ●" if self._dirty_env else "",
            "planung": " ⚠" if (aend["route"] or aend["zeit"]) else "",
        }
        for i, schluessel in enumerate(self.BEREICHE):
            item = self.seitenspalte.item(i)
            if item is not None:
                item.setText(self.BEREICH_TITEL[schluessel] + marken.get(schluessel, ""))

    def _manuell_bearbeitet(self) -> bool:
        pfad = self.output_dir / "tours.json"
        if not pfad.exists():
            return False
        try:
            daten = json.loads(pfad.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return bool((daten.get("meta") or {}).get("manuell_bearbeitet"))

    def _ergebnis_datei_geaendert(self, _pfad: str = "") -> None:
        """tours.json hat sich geändert (Pipeline oder Editor) – Ansichten nachziehen.
        Entprellt, weil beim Schreiben mehrere Signale kommen."""
        tours = self.output_dir / "tours.json"
        if self._watcher is not None and tours.exists() \
                and str(tours) not in self._watcher.files():
            self._watcher.addPath(str(tours))   # Datei neu angelegt: erneut beobachten
        QTimer.singleShot(400, self._ergebnis_neu_laden)

    def _ergebnis_neu_laden(self) -> None:
        if self._prozess is not None:
            return          # während eines Laufs nicht dazwischenfunken

        # Nur nachladen, wenn sich tours.json WIRKLICH geändert hat. Der Wächter meldet jede
        # Regung im Ergebnisordner – auch eine PDF, die gerade geschrieben wird. Jedes
        # Nachladen wirft aber die aktuelle Ansicht weg (gewählte Tour, Einzelkarte), und das
        # sah aus wie ein Eigenleben der Oberfläche.
        tours = self.output_dir / "tours.json"
        try:
            marke = tours.stat().st_mtime_ns if tours.exists() else 0
        except OSError:
            marke = 0
        if marke and marke == getattr(self, "_tours_marke", None):
            return
        self._tours_marke = marke

        self._lade_routen(still=True)
        self._lade_dashboard(still=True)
        self._auswertung_nachziehen()
        self._cockpit_aktualisieren()   # neue Zahlen = neue Kosten je Parameter
        self._aktualisiere_zustand()

    def _auswertung_nachziehen(self) -> None:
        """Nur neu bauen, wenn die Auswertung auch zu sehen ist – sonst rechnet die App bei
        jedem Lauf ein HTML, das niemand anschaut. Beim Betreten des Bereichs passiert es
        ohnehin (siehe _bereich_gewechselt)."""
        if getattr(self, "auswertung_view", None) is None:
            return
        if self.seiten.currentIndex() == self.BEREICHE.index("auswertung"):
            self._lade_auswertung(still=True)

    def _setze_fortschritt(self, pct: int, text: str, busy: bool = False) -> None:
        if busy:
            self.fortschritt.setRange(0, 0)   # unbestimmt (Solver, Dauer unbekannt)
        else:
            self.fortschritt.setRange(0, 100)
            self.fortschritt.setValue(pct)
        self._setze_status_normal()           # rote Fehlerformatierung zurücknehmen
        self.status_label.setText(text)

    def _fortschritt_marker(self, roh: str) -> None:
        """Fortschritt aus den Schritt-Markern der Pipeline ableiten."""
        for line in roh.splitlines():
            if "Schritt: Import" in line or "Schritt: Daten" in line:
                self._setze_fortschritt(8, "Daten importieren …")
            elif "Schritt: Distanz" in line:
                self._setze_fortschritt(20, "Distanzmatrix berechnen …")
            elif "Schritt: Solver" in line:
                self._setze_fortschritt(0, "Routen optimieren … (kann einige Minuten dauern)", busy=True)
            elif "Schritt: Karten" in line:
                self._setze_fortschritt(80, "Karte erzeugen …")
            elif "Schritt: PDF" in line:
                self._setze_fortschritt(88, "PDFs erzeugen …")
            elif "Schritt: Dashboard" in line:
                self._setze_fortschritt(94, "Auswertung erzeugen …")
            elif "Pipeline abgeschlossen" in line:
                self._setze_fortschritt(100, "Fertig ✓")

    def _trennlabel(self, text: str) -> QLabel:
        lab = QLabel(text)
        lab.setStyleSheet("font-weight: bold; margin-top: 6px;")
        return lab

    def _neue_tabelle(self, spalten: list[str], sortierbar: bool = False) -> QTableWidget:
        """Eine Tabelle. `sortierbar` NUR für Tabellen OHNE Zell-Widgets!

        QTableWidget verschiebt beim Sortieren die ITEMS – aber NICHT die Zell-Widgets
        (`setCellWidget`). Die Auslastungsbalken in der Fahrer- und in der Tourtabelle blieben
        also stehen, während die Zeilen darunter durchtauschen: Jeder Balken gehörte danach
        zum falschen Menschen. Deshalb ist Sortieren AUS, bis jemand es bewusst einschaltet –
        und das tun nur die Stammdaten-Tabellen (Kunden, Fahrer), die reine Textzellen haben.
        """
        tab = QTableWidget(0, len(spalten))
        tab.setHorizontalHeaderLabels(spalten)
        tab.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        tab.horizontalHeader().setStretchLastSection(True)
        tab.setAlternatingRowColors(True)
        if sortierbar:
            # Klick auf die Kopfzeile sortiert. Bei einer langen Kundenliste ist das keine
            # Bequemlichkeit,
            # sondern die einzige Art, einen bestimmten Kunden wiederzufinden.
            tab.setSortingEnabled(True)
        return tab

    @staticmethod
    @contextlib.contextmanager
    def _ohne_sortierung(tabelle: QTableWidget):
        """Sortierung abschalten, solange eine Tabelle befüllt wird.

        SORTIEREN WÄHREND DES BEFÜLLENS IST GIFT. Qt sortiert nach JEDEM `setItem` neu – die
        gerade angelegte Zeile rutscht sofort an ihren Sortierplatz, und die restlichen Spalten
        landen bei einer anderen Zeile. Ergebnis: EINE Zeile trägt Daten, alle anderen sind
        leer. (Selbst erlebt, keine zehn Minuten nachdem die Sortierung eingebaut war: Die
        Fahrertabelle zeigte 10 Namen und genau eine gefüllte Zeile.)

        Deshalb geht JEDE Befüllung durch diesen Block – nicht nur die, an die man denkt.
        """
        war = tabelle.isSortingEnabled()
        tabelle.setSortingEnabled(False)
        try:
            yield
        finally:
            tabelle.setSortingEnabled(war)

    def _suchfeld(self, tabelle: QTableWidget, was: str) -> QWidget:
        """Ein Suchfeld über einer Tabelle: tippen filtert die Zeilen, alle Spalten.

        Bei einer langen Kundenliste ist Scrollen keine Suche. Gefiltert wird über `setRowHidden` – die
        Tabelle behält alle Zeilen, es sind nur nicht alle sichtbar. Das ist wichtig:
        `_speichere_tabelle` schreibt ÜBER ALLE ZEILEN, auch die versteckten. Wer stattdessen
        Zeilen entfernte, hätte beim nächsten Speichern die halbe Kundenliste gelöscht.
        """
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        feld = QLineEdit()
        feld.setPlaceholderText(f"{was} suchen … (Name, Ort, Straße, Nummer)")
        feld.setClearButtonEnabled(True)
        treffer = QLabel("")
        treffer.setStyleSheet(f"color: {design.f('fg_muted')}; font-size: 11px;")

        def filtern(text: str) -> None:
            suche = text.strip().casefold()
            sichtbar = 0
            for r in range(tabelle.rowCount()):
                if not suche:
                    passt = True
                else:
                    passt = False
                    for c in range(tabelle.columnCount()):
                        item = tabelle.item(r, c)
                        if item is not None and suche in item.text().casefold():
                            passt = True
                            break
                tabelle.setRowHidden(r, not passt)
                sichtbar += 1 if passt else 0
            treffer.setText("" if not suche
                            else f"{sichtbar} von {tabelle.rowCount()}")

        feld.textChanged.connect(filtern)
        tabelle.setProperty("suchfeld", feld)   # damit das Neuladen den Filter erneut anwendet
        lay.addWidget(feld, 1)
        lay.addWidget(treffer)
        return w

    def _filter_erneut_anwenden(self, tabelle: QTableWidget) -> None:
        """Nach dem Neuladen einer Tabelle den Suchfilter wieder anwenden – sonst stehen
        plötzlich alle Kunden wieder da, obwohl im Suchfeld noch ein Wort steht."""
        feld = tabelle.property("suchfeld")
        if feld is not None and feld.text().strip():
            feld.textChanged.emit(feld.text())

    def _button_zeile(self, eintraege) -> QHBoxLayout:
        """eintraege: Liste von (Text, Slot-Callable). Gibt ein Layout mit Buttons zurück."""
        zeile = QHBoxLayout()
        for text, slot in eintraege:
            btn = QPushButton(text)
            btn.clicked.connect(slot)
            zeile.addWidget(btn)
        zeile.addStretch(1)
        return zeile

    # ---- Reiter: Kunden --------------------------------------------------- #
    def _baue_tab_kunden(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.tabelle_kunden = self._neue_tabelle(KUNDEN_SPALTEN, sortierbar=True)
        v.addWidget(self._suchfeld(self.tabelle_kunden, "Kunden"))
        v.addWidget(self.tabelle_kunden)
        zeile = QHBoxLayout()
        btn_add = QPushButton("Zeile hinzufügen")
        btn_add.clicked.connect(self._kunde_hinzufuegen)
        btn_del = QPushButton("Markierte löschen")
        btn_del.clicked.connect(lambda: self._markierte_loeschen(self.tabelle_kunden))
        self.btn_geo_kunden = QPushButton("Adresse → Koordinaten")
        self.btn_geo_kunden.clicked.connect(self._kunde_geokodieren)
        btn_excel = QPushButton("Aus Excel importieren…")
        btn_excel.clicked.connect(self._importiere_excel)
        # Kein „Speichern“-Knopf mehr: gespeichert wird beim Reiterwechsel, beim Berechnen,
        # beim Schließen und mit Strg+S. Der Punkt am Reitertitel zeigt offene Änderungen.
        for b in (btn_add, btn_del, self.btn_geo_kunden, btn_excel):
            zeile.addWidget(b)
        zeile.addStretch(1)
        v.addLayout(zeile)
        return w

    # ---- Reiter: Fahrzeuge ------------------------------------------------ #
    def _baue_tab_fahrzeuge(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.tabelle_fahrzeuge = self._neue_tabelle(FAHRZEUGE_SPALTEN)
        v.addWidget(self.tabelle_fahrzeuge)
        v.addLayout(self._button_zeile([
            ("Zeile hinzufügen",
             lambda: self._zeile_hinzufuegen(self.tabelle_fahrzeuge, FAHRZEUGE_SPALTEN)),
            ("Markierte löschen", lambda: self._markierte_loeschen(self.tabelle_fahrzeuge)),
        ]))
        return w

    # ---- Reiter: Fahrer --------------------------------------------------- #
    def _baue_tab_fahrer(self) -> QWidget:
        """Die Menschen und ihre Wochenstunden – NUR für die Auslastungs-Anzeige.

        WICHTIG: Diese Wochenstunden steuern NICHT die Berechnung. Der Solver plant jeden Tag
        mit der EINEN globalen Arbeitszeit („Arbeitszeit eines Fahrers“ im Bereich Zusagen) –
        für alle gleich. Die Zahl hier bestimmt nur, gegen welche Kapazität die Auslastung im
        Reiter „Fahrer“ (Planung) angezeigt wird: Wer 20 Wochenstunden hat, ist mit 4 Stunden
        schon „voll“. Sie in den Plan einfließen zu lassen (Teilzeit-Fahrer weniger einplanen)
        wäre ein eigener Umbau; Tom hat am 15.07.2026 entschieden, dass die globale
        Arbeitszeit genügt."""
        w = QWidget()
        v = QVBoxLayout(w)
        hinweis = QLabel(
            "Wochenstunden je Fahrer – nur für die Auslastungs-Anzeige, NICHT für die "
            "Berechnung.\n"
            "Der Plan rechnet mit der globalen „Arbeitszeit eines Fahrers“ (Bereich „Zusagen“) "
            "– für alle gleich.\n"
            "Angezeigte Auslastung = Tourdauer ÷ (Wochenstunden ÷ Tage pro Woche); "
            "z. B. 20 h ÷ 5 = 4:00 h Bezug.\n"
            "Leer lassen heißt: Die Auslastung wird gegen den allgemeinen Arbeitstag angezeigt.")
        hinweis.setWordWrap(True)
        hinweis.setStyleSheet(f"color: {design.f('fg_muted')}; font-size: 12px;")
        v.addWidget(hinweis)

        self.tabelle_fahrer_stamm = self._neue_tabelle(FAHRER_SPALTEN, sortierbar=True)
        v.addWidget(self._suchfeld(self.tabelle_fahrer_stamm, "Fahrer"))
        v.addWidget(self.tabelle_fahrer_stamm)
        v.addLayout(self._button_zeile([
            ("Zeile hinzufügen",
             lambda: self._zeile_hinzufuegen(self.tabelle_fahrer_stamm, FAHRER_SPALTEN)),
            ("Markierte löschen",
             lambda: self._markierte_loeschen(self.tabelle_fahrer_stamm)),
            ("Aus Fahrzeugen übernehmen", self._fahrer_aus_fahrzeugen),
        ]))
        return w

    def _fahrer_aus_fahrzeugen(self) -> None:
        """Legt für jeden Fahrernamen, der an einem Fahrzeug steht, eine Zeile an.

        Erspart das Abtippen: Die Namen sind ja schon da (Spalte `fahrer`), es fehlen nur
        ihre Stunden. Bestehende Zeilen bleiben unangetastet."""
        sp_fahrer = FAHRZEUGE_SPALTEN.index("fahrer")
        aus_fahrzeugen = {self._lies_zelle(self.tabelle_fahrzeuge, r, sp_fahrer).strip()
                          for r in range(self.tabelle_fahrzeuge.rowCount())}
        aus_fahrzeugen.discard("")
        vorhanden = {self._lies_zelle(self.tabelle_fahrer_stamm, r, 0).strip()
                     for r in range(self.tabelle_fahrer_stamm.rowCount())}
        neu = sorted(aus_fahrzeugen - vorhanden)
        if not neu:
            self._log_zeile("Alle Fahrer aus der Fahrzeugtabelle stehen bereits hier.")
            return
        # OHNE SORTIERUNG BEFÜLLEN – sonst kostet dieser Knopf einem anderen Fahrer seine Daten.
        #
        # Die Tabelle ist nach Namen sortiert. `setItem(r, 0, name)` schiebt die neue Zeile
        # SOFORT an ihren Sortierplatz; die folgenden `setItem(r, c, "")` treffen dann die
        # Zeile, die nachgerückt ist, und leeren deren Wochenstunden, Tage und Notiz. Danach
        # ruft `_tabelle_geaendert()`, und das Auto-Save schreibt es in daten/fahrer.csv.
        # (Reproduziert: Bestand Weber/Schulz/Meier, neu „Zimmermann" → Meier verliert alles.)
        with self._ohne_sortierung(self.tabelle_fahrer_stamm):
            for name in neu:
                r = self.tabelle_fahrer_stamm.rowCount()
                self.tabelle_fahrer_stamm.insertRow(r)
                self.tabelle_fahrer_stamm.setItem(r, 0, QTableWidgetItem(name))
                for c in range(1, len(FAHRER_SPALTEN)):
                    self.tabelle_fahrer_stamm.setItem(r, c, QTableWidgetItem(""))
        self._tabelle_geaendert()
        self._log_zeile(f"{len(neu)} Fahrer übernommen: {', '.join(neu)}. "
                        f"Wochenstunden eintragen – leer = allgemeine Arbeitszeit.")

    # ---- Reiter: Übergabepunkte ------------------------------------------ #
    def _baue_tab_sync(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        hinweis = QLabel(
            "ziel_kundennr ist Freitext und muss einer kundennr aus dem Reiter "
            "'Kunden' entsprechen."
        )
        hinweis.setWordWrap(True)
        v.addWidget(hinweis)
        self.tabelle_sync = self._neue_tabelle(SYNC_SPALTEN)
        v.addWidget(self.tabelle_sync)
        zeile = QHBoxLayout()
        btn_add = QPushButton("Zeile hinzufügen")
        btn_add.clicked.connect(lambda: self._zeile_hinzufuegen(self.tabelle_sync, SYNC_SPALTEN))
        btn_del = QPushButton("Markierte löschen")
        btn_del.clicked.connect(lambda: self._markierte_loeschen(self.tabelle_sync))
        self.btn_geo_sync = QPushButton("Adresse → Koordinaten")
        self.btn_geo_sync.clicked.connect(self._sync_geokodieren)
        for b in (btn_add, btn_del, self.btn_geo_sync):
            zeile.addWidget(b)
        zeile.addStretch(1)
        v.addLayout(zeile)
        return w

    # ---- Reiter: Berechnen ------------------------------------------------ #
    def _baue_tab_berechnen(self) -> QWidget:
        aussen = QScrollArea()
        aussen.setWidgetResizable(True)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)

        # Hier stehen nur noch die HARTEN Werte: Depot, Rechenzeit, Kalibrierung, Karte.
        # Alles, was der Betrieb aushandeln kann (Rundenzeiten, Fristen, Rückkehr, Prio, Belade-,
        # Halte- und Arbeitszeit), ist in den Bereich „Zusagen“ gewandert – es gehört nicht
        # zwischen technische Schalter, sondern an einen Ort, an dem sichtbar ist, dass es
        # Annahmen sind und was sie kosten.
        kopf = QLabel(
            "Technik. Die <b>einstellbaren</b> Werte (Rundenzeiten, Zusagen, Rückkehr-Modus, "
            "Priorität, Belade-/Halte-/Arbeitszeit) stehen im Bereich <b>„Zusagen“</b>.")
        kopf.setWordWrap(True)
        kopf.setStyleSheet(f"color: {design.f('fg_muted')}; font-size: 12px;")
        v.addWidget(kopf)

        raster = QGridLayout()
        raster.addWidget(self._gruppe_depot(), 0, 0)
        raster.addWidget(self._gruppe_zeit_solver(), 0, 1)
        v.addLayout(raster)

        # Kartenmaterial: Setup-Aufgabe, gehört hierher (nicht auf den Überblick).
        v.addWidget(self._baue_kartenmaterial_karte())

        # Kein „Einstellungen speichern“ und kein zweiter „Berechnen“-Knopf mehr:
        # Die Parameter werden automatisch in die .env geschrieben (Reiterwechsel, Strg+S,
        # vor jedem Lauf); berechnet wird über die Primäraktion in der Werkzeugleiste.
        hinweis_env = QLabel(
            "Änderungen werden automatisch gespeichert. Berechnet wird oben mit „▶ Berechnen“."
        )
        hinweis_env.setStyleSheet("color: gray; font-size: 12px;")
        v.addWidget(hinweis_env)

        # Der Knopf „Dummy-Daten neu erzeugen“ ist am 13.07.2026 ersatzlos entfallen. Er war
        # ein Datenverlust-Bug: Der Generator schrieb daten/kunden.csv und daten/fahrzeuge.csv
        # mit den ALTEN Spaltenköpfen (ohne prio, ohne fahrer/anker_typ/anker_zeit/gesperrt)
        # und ohne .bak – ein Klick hätte die echten Stammdaten des Betriebs überschrieben. Inhaltlich
        # gehört er ohnehin zum Mengen-Modell (Ladeeinheiten, Split nach Kapazität).

        v.addStretch(1)
        aussen.setWidget(w)
        return aussen

    def _gruppe_depot(self) -> QGroupBox:
        box = QGroupBox("Depot / Zentrale")
        form = QFormLayout(box)

        self.feld_depot_name = QLineEdit()
        self._zeile(form, "Name", self.feld_depot_name,
                    "Wie die Zentrale in Karte, Fahrplan und Report heißt.", "DEPOT_NAME")

        self.spin_lat = KommaFeld()
        self.spin_lat.setDecimals(6)
        self.spin_lat.setRange(47.0, 55.0)
        self.spin_lat.setSingleStep(0.0001)
        self._zeile(form, "Breitengrad", self.spin_lat,
                    "Nord-Süd-Koordinate der Zentrale. Jede Tour startet und endet hier.\n"
                    "Bequemer: unten die Adresse eintragen und „Adresse → Koordinaten“.",
                    "DEPOT_LAT")

        self.spin_lon = KommaFeld()
        self.spin_lon.setDecimals(6)
        self.spin_lon.setRange(5.0, 15.0)
        self.spin_lon.setSingleStep(0.0001)
        self._zeile(form, "Längengrad", self.spin_lon,
                    "Ost-West-Koordinate der Zentrale.", "DEPOT_LON")

        self.feld_adresse = QLineEdit()
        self.feld_adresse.setPlaceholderText("z. B. Marktplatz 1, 10115 Musterstadt")
        self._zeile(form, "Adresse", self.feld_adresse,
                    "Freitext-Adresse. Der Knopf darunter macht daraus Koordinaten "
                    "(Nominatim/OpenStreetMap). Wird selbst nicht gespeichert.")

        self.btn_geo_depot = QPushButton("Adresse → Koordinaten")
        self.btn_geo_depot.setToolTip("Geokodiert die Adresse via Nominatim und füllt DEPOT_LAT/LON")
        self.btn_geo_depot.clicked.connect(self._depot_geokodieren)
        form.addRow("", self.btn_geo_depot)

        return box

    @staticmethod
    def _zeile(form: QFormLayout, titel: str, widget: QWidget, erklaerung: str,
               schluessel: str = "") -> None:
        """Eine Formularzeile: Klartext-Beschriftung, Erklärung beim Darüberfahren.

        Vorher stand der .env-Schlüssel in der Beschriftung („Zeitfaktor (TIME_FACTOR)“) –
        Fachjargon, den nur kennt, wer die Datei schon einmal von Hand editiert hat. Die
        Beschriftung ist jetzt deutsch, der Schlüssel steht klein im Tooltip. Der Tooltip
        hängt an BEIDEM (Beschriftung und Feld), denn die Maus landet meistens auf dem Text."""
        text = erklaerung + (f"\n\n(.env: {schluessel})" if schluessel else "")
        lab = QLabel(titel)
        lab.setToolTip(text)
        widget.setToolTip(text)
        form.addRow(lab, widget)

    def _gruppe_zeit_solver(self) -> QGroupBox:
        """Nur noch die TECHNIK. Die verhandelbaren Zeiten (Runden, Fristen, Belade-, Halte-,
        Arbeitszeit) sind in den Bereich „Zusagen“ gezogen – hier standen sie zwischen
        Zufalls-Startwert und Zeitfaktor, als wären sie technische Konstanten. Sie sind das
        Gegenteil: Sie sind das, was der Betrieb dem Kunden verspricht."""
        # „Zeit & Solver“ zeigte Qt als „Zeit _Solver“: Ein einzelnes & ist ein Tastenkürzel,
        # der Buchstabe dahinter wird unterstrichen. Doppelt = ein echtes Und-Zeichen.
        box = QGroupBox("Zeit && Solver (Technik)")
        form = QFormLayout(box)

        # DAS „TOURSTART“-FELD IST ENTFALLEN (15.07.2026) – es war ein zweites, totes Rad.
        #
        # Im Runden-Modell setzt die RUNDE die Abfahrt (vrp._slots: Start = Rundenstart). Der
        # globale TOUR_START wurde dabei überschrieben und wirkte nur im Fallback für einen Plan
        # OHNE Runden – den es im Betrieb nie gibt. Es gab hier trotzdem ein Feld „Tourstart“, das
        # genau wie die 06:00-Startzeit aussah: Wer es auf 06:00 stellte, während „Runde 1
        # Start“ (Bereich Zusagen) auf 06:30 stand, bekam einen Plan, der um 06:30 losfuhr – und
        # suchte den Fehler beim falschen Feld. Genau diese Verwechslung stand in der .env
        # (TOUR_START=06:00, RUNDE_1_START=06:30).
        #
        # Jetzt gibt es EINE Stelle für die erste Abfahrt: „Runde 1 Start“ im Bereich Zusagen.
        # TOUR_START wird beim Speichern daraus abgeleitet (siehe _sammle_werte), damit der
        # Fallback-Wert konsistent bleibt.

        self.spin_tourdauer = KommaFeld()
        self.spin_tourdauer.setDecimals(1)
        self.spin_tourdauer.setRange(1.0, 14.0)
        self.spin_tourdauer.setSingleStep(0.5)
        self.spin_tourdauer.setSuffix(" h")
        self._zeile(form, "Max. Dauer einer einzelnen Tour", self.spin_tourdauer,
                    "Obergrenze für eine einzelne Tour – eine Nebenbedingung für den Solver:\n"
                    "Er darf keine Tour planen, die länger dauert.\n\n"
                    "Nicht der Arbeitstag eines Fahrers (der steht im Bereich „Zusagen“): Ein "
                    "Fahrer kann mehrere kurze Touren nacheinander fahren.", "MAX_TOURDAUER_H")

        self.spin_solver_zeit = ZahlFeld()
        self.spin_solver_zeit.setRange(10, 600)
        self.spin_solver_zeit.setSuffix(" s")
        self._zeile(form, "Rechenzeit des Solvers", self.spin_solver_zeit,
                    "Wie lange die Optimierung suchen darf. Mehr Zeit = bessere Touren.\n\n"
                    "Unter 180 s streuen die Ergebnisse stark (derselbe Datensatz lieferte "
                    "10 und 12 Touren). Empfohlen: 420 s.", "SOLVER_LIMIT_TIME_S")

        self.spin_time_factor = KommaFeld()
        self.spin_time_factor.setDecimals(2)
        self.spin_time_factor.setRange(0.5, 2.0)
        self.spin_time_factor.setSingleStep(0.05)
        self._zeile(form, "Zeitfaktor", self.spin_time_factor,
                    "Streckt oder staucht ALLE Fahrzeiten aus der Karte.\n\n"
                    "1,00 = die Rohwerte des Routings. 1,20 heißt: Es dauert real 20 % "
                    "länger als berechnet (Stadtverkehr, Parkplatzsuche, Winter).\n"
                    "Zu erhöhen, wenn die geplanten Fahrzeiten in der Praxis nicht "
                    "eingehalten werden.", "TIME_FACTOR")

        # DER „ZUFALLS-STARTWERT“ IST ENTFALLEN – er hat nie etwas bewirkt.
        #
        # Hier stand ein Feld mit dem Tooltip: „Der Solver sucht mit Zufallsschritten. Derselbe
        # Startwert liefert bei gleichen Daten dasselbe Ergebnis." Beides ist falsch:
        # `RANDOM_SEED` wird im ganzen Programm an genau EINER Stelle gelesen – im
        # Dummy-Generator, und der ist gesperrt. Die OR-Tools-Suchparameter kennen überhaupt
        # kein Seed-Feld; der Solver hat den Wert nie gesehen.
        #
        # Es war also ein Regler ohne Wirkung, der dem Planer Reproduzierbarkeit zusagte, die
        # es nicht gibt (der Solver streut: gemessen 27 % zwischen zwei Läufen). Schlimmer:
        # Er stand in `stand.ENV_ROUTE`. Wer ihn verstellte, bekam „Ergebnis veraltet" und
        # rechnete sieben Minuten für ein Ergebnis, das sich um nichts unterscheiden konnte.
        #
        # Wer zwei Läufe wirklich vergleichen will, braucht ein Lösungslimit statt eines
        # Zeitlimits (SOLVER_LIMIT_MODE) – das ist eine andere Baustelle und heute nicht
        # verdrahtet.
        return box

    # ═══════════════════════════════════════════════════════════════════════ #
    # Bereich „Zusagen“ – das Parameter-Cockpit
    # ═══════════════════════════════════════════════════════════════════════ #
    #
    # Der Betriebsleiter will keinen Knopf mit einer Zahl. Er will SEHEN, was seine Zusagen
    # kosten, und dann verhandeln:
    #
    #   „Ach du Scheiße, ich brauche 14 Fahrer, wenn die Autos rechtzeitig zurück sein
    #    sollen – und wenn ich nur zusage, dass der Kunde bis 09:15 seine Ware hat, komme
    #    ich mit 12 aus, aber Runde 3 wird dünner."
    #
    # Deshalb steht hier ALLES, was verhandelbar ist, an einer Stelle – und nichts, was es
    # nicht ist. Jeder Wert trägt die Marke „VERHANDELBAR“ und zeigt, was er im letzten Lauf
    # gekostet hat. (Der KOMMENTAR darf sagen, dass diese Werte gesetzt und nicht gemessen
    # sind – die OBERFLÄCHE nicht: Der Betriebsleiter sieht sie, und ein Programm, das sich selbst
    # als unfertig bezeichnet, wird nicht benutzt. Was fehlt, muss die App an den FOLGEN
    # zeigen, nicht an einem Warnschild: Die Hebel-Liste rechnet aus, was jeder Wert wert ist.)
    def _baue_seite_cockpit(self) -> QWidget:
        """Die Zusagen – in DREI REITERN statt einer endlosen Scrollseite.

        Vorher war das eine einzige Bahn mit sechs Kästen untereinander: Runden, Schalter,
        Prio, Zeiten, Verbesserungen, Varianten – jeder mit Absätzen Erklärtext. „Sehr schwer
        lesbar (Aufbau, Struktur, Formatierung)“ (Tom, 14.07.2026). Er hatte recht: Wer den
        Rückkehr-Modus sucht, scrollt an drei Tabellen vorbei.

        Jetzt drei Fragen, drei Reiter:
          1. Was sagen wir dem KUNDEN zu?   (Runden, Rückkehr-Modus)
          2. Was gilt für UNSERE LEUTE?     (Prio, Belade-/Halte-/Arbeitszeit)
          3. Was ließe sich VERBESSERN?     (die Entscheidungsliste – das eigentliche Produkt)

        Über den Reitern bleibt, was IMMER gilt: die harten Fakten und der Wächter, der sagt,
        ob der Plan überhaupt noch zu diesen Werten gehört.
        """
        aussen = QScrollArea()
        aussen.setWidgetResizable(True)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)

        titel = QLabel("Lieferzusagen und ihre Kosten")
        titel.setStyleSheet(f"font-size: 16px; font-weight: 600; color: {design.f('fg')};")
        v.addWidget(titel)

        unter = QLabel(
            "Eine <b>Runde</b> ist eine <b>Zusage</b> an den Kunden: Die Lieferung erfolgt "
            "innerhalb des <b>Rundenfensters</b> – von der Abfahrt der Runde bis zu ihrer "
            "Zusage. Die Zusage gilt <b>am Kunden</b>, nicht am Depot: Der leere Wagen darf "
            "danach heimfahren.")
        unter.setWordWrap(True)
        unter.setStyleSheet(f"color: {design.f('fg_muted')}; font-size: 12px;")
        v.addWidget(unter)

        # DER PARAMETER-WÄCHTER. Er steht ganz oben, weil er die Frage beantwortet, die man
        # sich sonst nicht stellt: „Rechnet der Plan da unten überhaupt noch mit dem, was hier
        # eingestellt ist?"
        #
        # Am 13.07.2026 lautete die Antwort NEIN, und niemand hat es gemerkt: In der .env
        # standen R2 ab 09:45 und R3 ab 12:00 statt 09:30 / 11:45 – zwei Runden hatten je eine
        # Viertelstunde weniger. Der Plan brauchte zwei Fahrer mehr und fuhr gut 200 km weiter.
        # Der „Ergebnis veraltet"-Hinweis half nicht: Es WAR ja neu gerechnet. Nur wusste
        # niemand, WAS anders war.
        self.lbl_zusagen_diff = QLabel("")
        self.lbl_zusagen_diff.setWordWrap(True)
        self.lbl_zusagen_diff.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_zusagen_diff.setVisible(False)
        self.lbl_zusagen_diff.setStyleSheet(
            f"QLabel {{ background: {design.f('warn_soft')}; "
            f"border: 1px solid {design.f('warn')}; border-radius: 6px; "
            f"padding: 8px 10px; color: {design.f('fg')}; }}")
        v.addWidget(self.lbl_zusagen_diff)

        v.addWidget(self._cockpit_fakten())

        self.cockpit_reiter = QTabWidget()

        # --- 1. Was sagen wir dem KUNDEN zu? ---
        kunde = QWidget()
        k_lay = QVBoxLayout(kunde)
        k_lay.setContentsMargins(0, 8, 0, 0)
        k_lay.setSpacing(10)
        k_lay.addWidget(self._cockpit_gruppe_runden())
        k_lay.addWidget(self._cockpit_gruppe_modus())
        k_lay.addStretch(1)
        self.cockpit_reiter.addTab(kunde, "Lieferzusagen")

        # --- 2. Was gilt für UNSERE LEUTE? ---
        leute = QWidget()
        l_lay = QVBoxLayout(leute)
        l_lay.setContentsMargins(0, 8, 0, 0)
        l_lay.setSpacing(10)
        reihe = QHBoxLayout()
        reihe.addWidget(self._cockpit_gruppe_zeiten(), 1)
        reihe.addWidget(self._cockpit_gruppe_prio(), 1)
        l_lay.addLayout(reihe)
        l_lay.addStretch(1)
        self.cockpit_reiter.addTab(leute, "Fahrer und Zeiten")

        # --- 3. Was ließe sich VERBESSERN? – das eigentliche Produkt. ---
        besser = QWidget()
        b_lay = QVBoxLayout(besser)
        b_lay.setContentsMargins(0, 8, 0, 0)
        b_lay.setSpacing(10)
        b_lay.addWidget(self._cockpit_gruppe_verbesserungen())
        b_lay.addWidget(self._cockpit_gruppe_varianten())
        b_lay.addStretch(1)
        self.cockpit_reiter.addTab(besser, "Parameteranalyse")

        v.addWidget(self.cockpit_reiter, 1)

        hinweis = QLabel(
            "Änderungen werden automatisch gespeichert. Wirksam werden sie erst mit "
            "„▶ Berechnen“.")
        hinweis.setStyleSheet(f"color: {design.f('fg_faint')}; font-size: 11px;")
        v.addWidget(hinweis)

        v.addStretch(1)
        aussen.setWidget(w)
        return aussen

    def _stellschraube_marke(self) -> QLabel:
        """Die Marke an jedem Wert, der VERHANDELBAR ist.

        Sie trennt, was feststeht (die Kunden, die Fahrzeuge, die Fahrzeiten aus der Karte), von
        dem, worüber der Leiter entscheiden KANN. Was eine Änderung kostet, rechnet die App
        weiter unten aus – die Marke sagt nur: hier hast du einen Hebel.
        """
        lab = QLabel("EINSTELLBAR")
        lab.setStyleSheet(
            f"color: {design.f('info')}; background: {design.f('info_soft')};"
            f" border: 1px solid {design.f('info')}; border-radius: 3px;"
            " padding: 1px 6px; font-size: 10px;")
        lab.setToolTip("Dieser Wert ist einstellbar. Was eine Änderung bringt und was sie "
                       "kostet, rechnet „Verbesserungen suchen“ aus.")
        return lab

    def _grau(self, text: str = "") -> QLabel:
        lab = QLabel(text)
        lab.setStyleSheet(f"color: {design.f('fg_muted')}; font-size: 11px;")
        lab.setWordWrap(True)
        return lab

    def _cockpit_fakten(self) -> QFrame:
        """Was FESTSTEHT – abgegrenzt von allem, worüber man verhandeln kann. Ohne diese
        Trennung verschwimmt die Grenze zwischen einer Tatsache und einer Stellschraube."""
        rahmen = QFrame()
        rahmen.setStyleSheet(
            f"QFrame {{ background: {design.f('sunken')}; border: 1px solid "
            f"{design.f('line_soft')}; border-radius: {design.RADIUS}px; }}")
        h = QHBoxLayout(rahmen)
        h.setContentsMargins(12, 8, 12, 8)
        kopf = QLabel("FEST")
        kopf.setStyleSheet(f"color: {design.f('ok')}; font-size: 10px; font-weight: 600;"
                           " border: none;")
        h.addWidget(kopf)
        self.lbl_fakten = QLabel("—")
        self.lbl_fakten.setStyleSheet(f"color: {design.f('fg')}; font-size: 12px; border: none;")
        h.addWidget(self.lbl_fakten)
        h.addStretch(1)
        return rahmen

    # ---- Der Schalter ----------------------------------------------------- #
    def _cockpit_gruppe_modus(self) -> QGroupBox:
        box = QGroupBox("Rückkehr-Modus")
        v = QVBoxLayout(box)

        kopf = QHBoxLayout()
        kopf.addWidget(self._grau(
            "Legt fest, ob der Wagen zur Zusage zurück im Hof sein muss oder ob die Lieferung "
            "beim Kunden genügt. Der Modus bestimmt die Reichweite einer Tour und damit die "
            "Fahrerzahl."), 1)
        kopf.addWidget(self._stellschraube_marke())
        v.addLayout(kopf)

        self.radio_modus = {}
        self.lbl_modus_folge = {}
        raster = QGridLayout()
        raster.setColumnStretch(0, 3)
        raster.setColumnStretch(1, 2)
        for r, (schluessel, (name, _kurz, kurzsatz, erklaerung)) in enumerate(MODI.items()):
            radio = QRadioButton(name)
            radio.setToolTip(erklaerung)
            # NICHT hier verdrahten: `setChecked` beim Vorbelegen (_lade_werte) feuert
            # `toggled` – das galt sonst als Änderung, und der erste Bereichswechsel schrieb
            # die .env, ohne dass jemand etwas angefasst hätte. Alle anderen Bedienelemente
            # werden aus demselben Grund erst in _verdrahte_autosave verbunden (nach dem
            # Vorbelegen); siehe __init__.
            self.radio_modus[schluessel] = radio
            raster.addWidget(radio, r * 2, 0)
            raster.addWidget(self._grau(kurzsatz), r * 2 + 1, 0)
            # Die Folgen stehen NEBEN dem Schalter – aber nur, wenn sie gemessen sind.
            # Hart hinterlegte Zahlen wären beim nächsten Datenstand eine Lüge.
            folge = QLabel("")
            folge.setStyleSheet(f"color: {design.f('fg')}; font-size: 12px;")
            folge.setWordWrap(True)
            self.lbl_modus_folge[schluessel] = folge
            raster.addWidget(folge, r * 2, 1, 2, 1, Qt.AlignmentFlag.AlignVCenter)
        v.addLayout(raster)

        self.lbl_modus_lauf = self._grau("")
        v.addWidget(self.lbl_modus_lauf)
        return box

    def _modus_gewechselt(self, an: bool) -> None:
        if not an or self._laedt_tabellen:
            return
        self._env_geaendert()
        self._zeige_varianten()      # Markierung der gewählten Zeile/Farbe nachziehen
        self._zeige_verbesserungen()  # ein anderer Modus = die Entscheidungsliste ist veraltet

    def _modus_wert(self) -> str:
        for schluessel, radio in getattr(self, "radio_modus", {}).items():
            if radio.isChecked():
                return schluessel
        return "weich"

    # ---- Die vier Runden -------------------------------------------------- #
    def _cockpit_gruppe_runden(self) -> QGroupBox:
        box = QGroupBox("Die vier Runden: Abfahrt und Zusage")
        v = QVBoxLayout(box)

        kopf = QHBoxLayout()
        kopf.addWidget(self._grau(
            "Runde k beliefert jeden Kunden mit mindestens k Belieferungen am Tag. Die "
            "<b>Zusage</b> ist die späteste Lieferzeit <b>beim Kunden</b> – der Wagen darf "
            "danach leer heimfahren."), 1)
        kopf.addWidget(self._stellschraube_marke())
        v.addLayout(kopf)

        raster = QGridLayout()
        raster.setHorizontalSpacing(14)
        for spalte, titel in enumerate(
                ("Runde", "Belieferungen", "Abfahrt", "Zusage beim Kunden", "Fenster",
                 "Letzter Lauf")):
            lab = QLabel(titel)
            lab.setStyleSheet(f"color: {design.f('fg_faint')}; font-size: 10px;"
                              " font-weight: 600;")
            raster.addWidget(lab, 0, spalte)

        self.felder_runde, self.felder_frist = [], []
        self.lbl_runde_kunden, self.lbl_runde_fenster, self.lbl_runde_lauf = [], [], []
        for i in range(1, 5):
            start = ZeitFeld()
            start.setDisplayFormat("HH:mm")
            start.setToolTip(
                f"Wann Runde {i} losfährt.\n\nDie Rundenstarts wirken stark auf die "
                "Fahrerzahl: Je später eine Runde beginnt, desto mehr Zeit hat die vorherige – "
                "ihre Fahrer schaffen längere Touren und sind trotzdem rechtzeitig zurück."
                f"\n\n(.env: RUNDE_{i}_START)")
            frist = ZeitFeld()
            frist.setDisplayFormat("HH:mm")
            frist.setToolTip(
                f"Bis wann der Kunde seine Ware aus Runde {i} hat – nicht, wann der Wagen "
                "zurück ist.\n\nEine spätere Zusage verlängert das Rundenfenster. Sie senkt "
                "die Fahrerzahl nicht zwangsläufig: Längere Touren in dieser Runde binden die "
                "Fahrer auch länger und fehlen der Folgerunde. Die Wirkung rechnet "
                f"„Verbesserungen suchen“ aus.\n\n(.env: RUNDE_{i}_FRIST)")
            kunden = self._grau("—")
            fenster = QLabel("—")
            fenster.setStyleSheet(f"color: {design.f('fg')}; font-size: 12px;")
            lauf = self._grau("")

            raster.addWidget(QLabel(f"Runde {i}"), i, 0)
            raster.addWidget(kunden, i, 1)
            raster.addWidget(start, i, 2)
            raster.addWidget(frist, i, 3)
            raster.addWidget(fenster, i, 4)
            raster.addWidget(lauf, i, 5)
            raster.setColumnStretch(5, 1)

            self.felder_runde.append(start)
            self.felder_frist.append(frist)
            self.lbl_runde_kunden.append(kunden)
            self.lbl_runde_fenster.append(fenster)
            self.lbl_runde_lauf.append(lauf)
        v.addLayout(raster)

        self.lbl_runden_warnung = QLabel("")
        self.lbl_runden_warnung.setWordWrap(True)
        self.lbl_runden_warnung.setVisible(False)
        v.addWidget(self.lbl_runden_warnung)
        return box

    def _runden_zeiten(self) -> list:
        """[(start_sek, frist_sek)] aus den acht Feldern."""
        paare = []
        for start, frist in zip(self.felder_runde, self.felder_frist):
            s = start.time()
            f = frist.time()
            paare.append((s.hour() * 3600 + s.minute() * 60,
                          f.hour() * 3600 + f.minute() * 60))
        return paare

    def _cockpit_runden_pruefen(self) -> None:
        """Fensterdauer live anzeigen und jeden Widerspruch melden, BEVOR sieben Minuten
        gerechnet werden.

        DIE REGELN STEHEN NICHT HIER. Sie stehen in `common/zeitpruefung.rahmen_konflikte()` –
        derselben Funktion, die auch der Solver vor dem Lauf ruft. Hier standen sie einmal als
        eigene Kopie, und der Kopie fehlte genau der Widerspruch, der am 14.07.2026 einen
        Abbruch mit Fehlercode kostete: Der Tagesstart wanderte auf 06:00, das Tagesende hängt
        daran (Start Runde 1 + Arbeitszeit) und rutschte auf 16:00 – hinter die 16:30-Zusage
        der vierten Runde. Die Oberfläche schwieg dazu; sie kannte die Regel nicht.
        Zwei Kopien einer Prüfung sind zwei Wahrheiten, und eine davon schweigt.
        """
        from common import zeitpruefung

        if not hasattr(self, "lbl_runden_warnung"):
            return
        zeiten = self._runden_zeiten()
        basis = getattr(self, "_runden_basis", None)
        arbeit = int(self.spin_arbeitszeit.value() * 3600) if hasattr(self, "spin_arbeitszeit") \
            else 0

        for i, (start, frist) in enumerate(zeiten):
            dauer = frist - start
            text = f"{_hhmm(start)}–{_hhmm(frist)} · <b>{_dauer_hm(dauer)}</b>"
            if basis and i < len(basis) and basis[i]:
                alt = basis[i][1] - basis[i][0]
                if alt != dauer:
                    text += f' <span style="color:{design.f("warn")}">statt {_dauer_hm(alt)}</span>'
            if dauer <= 0:
                text = f'<span style="color:{design.f("crit")}">{_hhmm(start)}–{_hhmm(frist)}</span>'
            self.lbl_runde_fenster[i].setText(text)

        befunde = zeitpruefung.rahmen_konflikte([z[0] for z in zeiten],
                                                [z[1] for z in zeiten], arbeit)
        # Der Feierabend steht in keinem Feld – er FOLGT aus Abfahrt und Arbeitszeit. Wer die
        # erste Runde vorzieht, zieht seinen Feierabend mit vor, ohne es zu merken.
        if arbeit and zeiten:
            self._feierabend_sek = zeiten[0][0] + arbeit
        probleme = [b["text"] + (" · " + " · ".join(b.get("hebel") or [])
                                 if b.get("hebel") else "")
                    for b in befunde if b.get("hart")]
        hinweise = [b["text"] for b in befunde if not b.get("hart")]

        # Der Tag: von der ersten Abfahrt bis zur letzten Zusage. Länger als die Arbeitszeit
        # eines Fahrers ist erlaubt (mehrere Fahrer), aber es gehört gesagt.
        tag = zeiten[-1][1] - zeiten[0][0]
        if arbeit and tag > arbeit:
            hinweise.append(
                f"Der Tag reicht von {_hhmm(zeiten[0][0])} bis {_hhmm(zeiten[-1][1])} = "
                f"{_dauer_hm(tag)} – mehr als ein Fahrertag ({_dauer_hm(arbeit)}). Niemand "
                f"kann alle vier Runden fahren; es braucht Schichten.")

        if probleme:
            self.lbl_runden_warnung.setText(
                "⚠ " + "<br>⚠ ".join(html.escape(p) for p in probleme))
            self.lbl_runden_warnung.setStyleSheet(
                f"color: {design.f('crit')}; background: {design.f('crit_soft')};"
                f" border-radius: {design.RADIUS}px; padding: 6px 8px; font-size: 12px;")
            self.lbl_runden_warnung.setVisible(True)
        elif hinweise:
            self.lbl_runden_warnung.setText("· " + "<br>· ".join(html.escape(h) for h in hinweise))
            self.lbl_runden_warnung.setStyleSheet(
                f"color: {design.f('fg_muted')}; padding: 4px 0; font-size: 11px;")
            self.lbl_runden_warnung.setVisible(True)
        else:
            # TEXT LEEREN, nicht nur verstecken. Ein unsichtbares Label, in dem noch die
            # Warnung von vorhin steht, ist eine geladene Waffe: Sobald irgendetwas es wieder
            # sichtbar macht, meldet es einen Widerspruch, den der Planer längst behoben hat.
            self.lbl_runden_warnung.clear()
            self.lbl_runden_warnung.setVisible(False)

        # Eine geänderte Rundenzeit macht die Entscheidungsliste veraltet – das muss SOFORT
        # dranstehen, nicht erst beim nächsten Bereichswechsel.
        self._zeige_verbesserungen()

    # ---- Prio + die Zeiten am Menschen ------------------------------------ #
    def _cockpit_gruppe_prio(self) -> QGroupBox:
        box = QGroupBox("Priorität")
        v = QVBoxLayout(box)
        kopf = QHBoxLayout()
        kopf.addWidget(self._grau(
            "Priorität wirkt als <b>engeres Zeitfenster</b>, nicht als Reihenfolge: Ein "
            "Prio-1-Kunde muss im vorderen Teil seines Rundenfensters beliefert sein."), 1)
        kopf.addWidget(self._stellschraube_marke())
        v.addLayout(kopf)

        form = QFormLayout()
        self.spin_prio_anteil = ZahlFeld()
        self.spin_prio_anteil.setRange(10, 100)
        self.spin_prio_anteil.setSingleStep(5)
        self.spin_prio_anteil.setSuffix(" % des Fensters")
        self._zeile(form, "Prio 1 beliefert in den ersten", self.spin_prio_anteil,
                    "Ein Prio-1-Kunde muss in diesem vorderen Teil des Rundenfensters "
                    "beliefert sein. Der Wert ist ein Anteil der Fensterdauer: Bei 60 % steht "
                    "die Zusage eines Prio-1-Kunden nach 60 % des Fensters.\n\n"
                    "Je kleiner der Wert, desto enger die Bedingung – und desto teurer.",
                    "PRIO_ANTEIL")

        self.combo_prio_quelle = AuswahlFeld()
        for schluessel, text in PRIO_QUELLEN.items():
            self.combo_prio_quelle.addItem(text, schluessel)
        # Verdrahtung in _verdrahte_autosave (nach dem Vorbelegen) – siehe _cockpit_gruppe_modus.
        self._zeile(form, "Quelle der Priorität", self.combo_prio_quelle,
                    "Der Bedarf ist zugleich die Zahlungsklasse. Aus ihm lässt sich die "
                    "Priorität ableiten (Bedarf 4 → Prio 1).\n\n"
                    "Alternativ gilt die Spalte „prio“ aus den Stammdaten. Ist sie nicht "
                    "gepflegt, bleibt diese Auswahl ohne Wirkung.", "PRIO_QUELLE")
        v.addLayout(form)

        self.lbl_prio_lauf = self._grau("")
        v.addWidget(self.lbl_prio_lauf)
        v.addStretch(1)
        return box

    def _cockpit_gruppe_zeiten(self) -> QGroupBox:
        box = QGroupBox("Zeiten je Fahrer")
        v = QVBoxLayout(box)
        kopf = QHBoxLayout()
        # KEINE GEMESSENE ZAHL HART IN DEN TEXT. Hier stand einmal „15 min → 5 Fahrer /
        # 10 min → 4 Fahrer" – eine Messung aus einem Modell, das es nicht mehr gibt, neben
        # einem Plan mit neun Fahrern. Der Leser weiß dann nicht, welcher Zahl er trauen soll.
        # Was ein Wert BEWIRKT, rechnet „Verbesserungen suchen" aus – am aktuellen Datenstand.
        kopf.addWidget(self._grau(
            "Beladezeit, Haltezeit und Arbeitszeit gehen in jede Tourdauer ein."), 1)
        kopf.addWidget(self._stellschraube_marke())
        v.addLayout(kopf)

        form = QFormLayout()
        self.spin_wechsel = ZahlFeld()
        self.spin_wechsel.setRange(0, 120)
        self.spin_wechsel.setSuffix(" min")
        self._zeile(form, "Beladezeit je Tourwechsel", self.spin_wechsel,
                    "Zeit zwischen zwei Touren desselben Fahrers: zurück in die Zentrale, "
                    "neu beladen, wieder los.\n\n"
                    "Sie fällt bei jedem Tourwechsel an – wer fünf Touren fährt, zahlt sie "
                    "viermal. Ihre Wirkung auf die Fahrerzahl rechnet "
                    "„Verbesserungen suchen“ aus.", "WECHSELZEIT_MIN")

        self.spin_haltezeit = ZahlFeld()
        self.spin_haltezeit.setRange(0, 30)
        self.spin_haltezeit.setSuffix(" min")
        self._zeile(form, "Haltezeit je Kunde", self.spin_haltezeit,
                    "Standzeit des Fahrzeugs bei einem Kunden (abladen, quittieren).\n\n"
                    "Sie fällt bei jeder Belieferung an und multipliziert sich mit deren "
                    "Zahl. Was der eingestellte Wert im Plan bewirkt, rechnet "
                    "„Verbesserungen suchen“ aus.",
                    "HALTEZEIT_MIN")

        self.spin_arbeitszeit = KommaFeld()
        self.spin_arbeitszeit.setDecimals(1)
        self.spin_arbeitszeit.setRange(1.0, 24.0)
        self.spin_arbeitszeit.setSingleStep(0.5)
        self.spin_arbeitszeit.setSuffix(" h")
        self.spin_arbeitszeit.valueChanged.connect(lambda _v: self._cockpit_runden_pruefen())
        self._zeile(form, "Arbeitszeit eines Fahrers", self.spin_arbeitszeit,
                    "Arbeitstag eines Fahrers, gerechnet ab seiner ersten Abfahrt.\n\n"
                    "Sie begrenzt, wie viele Runden er übernehmen kann, und bestimmt seinen "
                    "Feierabend: Wer die erste Runde mitfährt, hat um "
                    "„Abfahrt Runde 1 + Arbeitszeit“ Schluss.\n\n"
                    "Bezugsgröße der Zeit-Auslastung: Summe seiner Touren ÷ Arbeitszeit.",
                    "ARBEITSZEIT_H")
        v.addLayout(form)

        self.lbl_zeiten_lauf = self._grau("")
        v.addWidget(self.lbl_zeiten_lauf)
        v.addStretch(1)
        return box

    # ---- Verbesserungen suchen (die Entscheidungsliste) -------------------- #
    def _cockpit_gruppe_verbesserungen(self) -> QGroupBox:
        """Das wichtigste Panel der Anwendung.

        Der Betriebsleiter soll hier keinen Plan bekommen, sondern eine ENTSCHEIDUNGSLISTE: Was
        könnte ich ändern, was bringt es, was kostet es – und welche Frage muss ich dafür
        beantworten? Alle Zahlen darin stammen aus output/verbesserungen.json (gerechnet von
        scripts/verbesserungen.py); im Code steht KEINE einzige gemessene Zahl.
        """
        box = QGroupBox("Parameteranalyse")
        v = QVBoxLayout(box)

        kopf = QHBoxLayout()
        kopf.addWidget(self._grau(
            "Jede Zeile ist eine Entscheidung, keine technische Einstellung. Jede Variante "
            "wird mit derselben Rechenzeit gerechnet wie die Grundlinie – andernfalls "
            "vergleicht die Auswertung den Solver statt den Parameter."), 1)
        v.addLayout(kopf)

        zeile = QHBoxLayout()
        self.btn_verbesserungen = QPushButton("🔎 Verbesserungen suchen")
        self.btn_verbesserungen.setToolTip(
            "Rechnet die Parameter der Reihe nach durch – die Grenzen zwischen den "
            "Runden, früherer Tagesstart, späteres Tagesende, Rückkehr-Modus, Beladezeit, "
            "Haltezeit – und ordnet sie nach Wirkung.\n\n"
            "Jede Variante ist ein eigener Solverlauf: Bei 60 s je Variante dauert der ganze "
            f"Durchlauf rund {VERBESSERUNG_LAEUFE} Minuten (gut ein Dutzend Varianten plus die "
            "Grundlinie).\n\n"
            "docker compose run --rm app python scripts/verbesserungen.py")
        self.btn_verbesserungen.clicked.connect(self._starte_verbesserungen)
        self.run_buttons.append(self.btn_verbesserungen)
        zeile.addWidget(self.btn_verbesserungen)

        zeile.addWidget(QLabel("Rechenzeit je Variante"))
        self.spin_verb_zeit = ZahlFeld()
        self.spin_verb_zeit.setRange(20, 600)
        self.spin_verb_zeit.setSingleStep(10)
        self.spin_verb_zeit.setValue(60)
        self.spin_verb_zeit.setSuffix(" s")
        self.spin_verb_zeit.setToolTip(
            "Wie lange der Solver an jeder Variante rechnen darf – auch an der Grundlinie.\n"
            "60 s reichen, um die Vorschläge gegeneinander zu stellen; die endgültige Zahl "
            "braucht danach einen vollen Lauf („▶ Berechnen“) mit dem gewählten Parametersatz.")
        zeile.addWidget(self.spin_verb_zeit)
        zeile.addStretch(1)
        self.lbl_verb_stand = self._grau("")
        zeile.addWidget(self.lbl_verb_stand)
        v.addLayout(zeile)

        # „Veraltet“ – die Falle, die in diesem Projekt schon zweimal zugeschlagen hat: Wer
        # nach dem Lauf an den Zusagen dreht, sieht sonst Zahlen, die zu ganz anderen Werten
        # gehören (siehe _markiere_abweichungen).
        self.lbl_verb_veraltet = QLabel("")
        self.lbl_verb_veraltet.setWordWrap(True)
        self.lbl_verb_veraltet.setVisible(False)
        v.addWidget(self.lbl_verb_veraltet)

        # Leerzustand: erklären, nicht schweigen. Eine leere Tabelle sagt nichts.
        # Der Text wird gemerkt: Liegt ein Lauf vor, in dem KEIN Vorschlag etwas bringt, steht
        # hier etwas anderes – und ohne die gemerkte Fassung stünde die falsche Erklärung da,
        # sobald die Datei wieder fehlt.
        self._verb_leer_text = (
            "Noch nicht gerechnet. „Verbesserungen suchen“ rechnet die Parameter systematisch "
            "durch: die <b>Grenzen zwischen den Runden</b> (der Tag bleibt gleich lang), "
            "<b>früherer Tagesstart</b>, <b>späteres Tagesende</b>, den <b>Rückkehr-Modus</b>, "
            "die <b>Beladezeit</b> und – als Probe, nicht als Vorschlag – die "
            "<b>Haltezeit</b>. Ergebnis ist eine Liste mit <b>Wirkung</b> (Fahrer, machbare "
            "Belieferungen), <b>Kosten</b> (Kilometer) und <b>Voraussetzung</b> für jede "
            "Änderung.")
        self.lbl_verb_leer = QLabel(self._verb_leer_text)
        self.lbl_verb_leer.setWordWrap(True)
        self.lbl_verb_leer.setStyleSheet(
            f"color: {design.f('fg_muted')}; background: {design.f('sunken')};"
            f" border: 1px solid {design.f('line_soft')};"
            f" border-radius: {design.RADIUS}px; padding: 8px 10px; font-size: 12px;")
        v.addWidget(self.lbl_verb_leer)

        self.tab_verb_hebel = self._verb_tabelle()
        v.addWidget(self.tab_verb_hebel)

        # Tom plant visuell: dieselbe Liste noch einmal als Balken, mit der Grundlinie als
        # Bezugsgröße. Die Beschriftung ist hier breiter als im Modus-Vergleich – die Titel
        # sind ganze Sätze („Grenze Runde 2/3: 45 min später“).
        self.lbl_verb_dia = QLabel("Fahrer je Vorschlag")
        self.lbl_verb_dia.setStyleSheet(f"color: {design.f('fg_faint')}; font-size: 10px;"
                                        " font-weight: 600;")
        v.addWidget(self.lbl_verb_dia)
        self.dia_verb = BalkenDiagramm(einheit="Fahrer")
        self.dia_verb.LABEL_W = 210      # Instanz überschreibt die Klassenbreite (104 px)
        v.addWidget(self.dia_verb)

        # Was NICHTS bringt, ist auch ein Ergebnis – sonst probiert es jemand ein zweites Mal.
        self.btn_verb_rest = QPushButton("▸ Was nichts bringt")
        self.btn_verb_rest.setCheckable(True)
        self.btn_verb_rest.setFlat(True)
        self.btn_verb_rest.setToolTip(
            "Vorschläge, die keinen Fahrer sparen und keine Belieferung retten. Sie stehen "
            "hier, damit sie niemand ein zweites Mal durchrechnet.")
        self.btn_verb_rest.toggled.connect(self._verb_rest_umschalten)
        v.addWidget(self.btn_verb_rest, 0, Qt.AlignmentFlag.AlignLeft)

        self.tab_verb_rest = self._verb_tabelle()
        self.tab_verb_rest.setVisible(False)
        v.addWidget(self.tab_verb_rest)

        self.lbl_verb_warnung = QLabel("")
        self.lbl_verb_warnung.setWordWrap(True)
        self.lbl_verb_warnung.setVisible(False)
        self.lbl_verb_warnung.setStyleSheet(
            f"color: {design.f('warn')}; font-size: 11px;")
        v.addWidget(self.lbl_verb_warnung)
        return box

    def _verb_tabelle(self) -> QTableWidget:
        """Beide Listen (Hebel und „bringt nichts“) haben dieselben vier Spalten – es ist
        dieselbe Frage, nur mit anderer Antwort."""
        tab = QTableWidget(0, len(VERBESSERUNG_SPALTEN))
        tab.setHorizontalHeaderLabels(VERBESSERUNG_SPALTEN)
        tab.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        tab.verticalHeader().setVisible(False)
        tab.setWordWrap(True)
        tab.setAlternatingRowColors(True)
        kopf = tab.horizontalHeader()
        for c in range(len(VERBESSERUNG_SPALTEN)):
            kopf.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        kopf.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        kopf.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        tab.setVisible(False)
        return tab

    def _verb_rest_umschalten(self, an: bool) -> None:
        if not hasattr(self, "tab_verb_rest"):
            return
        self.btn_verb_rest.setText(("▾ " if an else "▸ ") + self.btn_verb_rest.text()[2:])
        self.tab_verb_rest.setVisible(an and self.tab_verb_rest.rowCount() > 0)

    def _starte_verbesserungen(self) -> None:
        """Der teuerste Knopf der App – deshalb vorher eine ehrliche Ansage, was er kostet."""
        sek = self.spin_verb_zeit.value()
        # Die Zahl der Läufe kennt nur das Skript. Nach dem ersten Durchlauf steht sie in der
        # JSON; vorher wird sie geschätzt (VERBESSERUNG_LAEUFE) – lieber „rund“ sagen als eine
        # falsche Genauigkeit vortäuschen.
        vorher = (getattr(self, "_verbesserungen", None) or {}).get("vorschlaege")
        laeufe = len(vorher) + 1 if vorher else VERBESSERUNG_LAEUFE
        antwort = QMessageBox.question(
            self, "Verbesserungen suchen",
            f"<b>Rund {laeufe} Solverläufe à {sek} s</b> (jeder Parameter einmal, dazu die "
            f"Grundlinie mit derselben Rechenzeit) – zusammen etwa "
            f"<b>{max(1, (laeufe * sek + 120) // 60)} Minuten</b>.<br><br>"
            "Gerechnet wird mit den Zusagen, die aktuell eingestellt sind; jeder Vorschlag "
            "ändert davon genau eine.<br><br>"
            "Die Suche ändert <b>nichts</b> an der Planung – sie rechnet nur nach. "
            "Jetzt starten?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes)
        if antwort != QMessageBox.StandardButton.Yes:
            return
        args = ["compose", "run", "--rm", "app",
                "python", "scripts/verbesserungen.py", str(sek)]
        self._starte_prozess(args, f"Verbesserungen suchen (je Variante {sek} s)",
                             nach_erfolg=self._verbesserungen_fertig)

    def _verbesserungen_fertig(self) -> None:
        """Das Ergebnis steht in output/verbesserungen.json – das Skript schreibt sie selbst
        (es bleibt damit für sich allein benutzbar). Die GUI liest nur."""
        self._lade_verbesserungen()
        if not self._verbesserungen:
            self._log_fehler("Der Lauf hat keine lesbare output/verbesserungen.json "
                             "hinterlassen – siehe Details.")
            return
        self._zeige_verbesserungen()
        self.zeige_bereich("cockpit")

    def _lade_verbesserungen(self) -> None:
        pfad = self.output_dir / "verbesserungen.json"
        try:
            daten = json.loads(pfad.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._verbesserungen = None
            return
        # Eine Datei ohne Vorschläge ist keine Entscheidungsliste – dann lieber der
        # Leerzustand mit seiner Erklärung als eine Tabelle, die etwas verschweigt.
        if not isinstance(daten, dict) or not isinstance(daten.get("vorschlaege"), list):
            self._verbesserungen = None
            return
        self._verbesserungen = daten

    def _verbesserungen_veraltet(self, parameter: dict) -> list[str]:
        """Womit gerechnet wurde gegen das, was JETZT im Cockpit steht.

        Ein Vorschlag gilt nur für den Parametersatz, mit dem er gerechnet wurde. Dreht der
        Leiter danach an einer Zusage, sind alle Zahlen darunter Zahlen zu einer anderen Frage.
        (Prio steht nicht in `parameter` – das Skript schreibt sie nicht mit; sie kann hier
        deshalb nicht geprüft werden.)"""
        if not isinstance(parameter, dict) or not parameter:
            return []
        abw: list[str] = []
        zeiten = self._runden_zeiten()
        for schluessel, i_paar, name in (("runden_starts_sek", 0, "Abfahrt"),
                                         ("runden_fristen_sek", 1, "Zusage")):
            for i, wert in enumerate(parameter.get(schluessel) or []):
                if i < len(zeiten) and _als_int(wert, -1) != zeiten[i][i_paar]:
                    abw.append(f"{name} Runde {i + 1}: jetzt {_hhmm(zeiten[i][i_paar])} "
                               f"(gerechnet: {_hhmm(_als_int(wert, 0))})")
        modus = parameter.get("rueckkehr_modus")
        if modus and modus != self._modus_wert():
            abw.append(f"Rückkehr jetzt „{MODI.get(self._modus_wert(), ('?',))[0]}“ "
                       f"(gerechnet: „{MODI.get(modus, (modus,))[0]}“)")
        for schluessel, spin, faktor, name, form in (
                ("wechselzeit_sek", "spin_wechsel", 60, "Beladezeit", "{:.0f} min"),
                ("haltezeit_sek", "spin_haltezeit", 60, "Haltezeit", "{:.0f} min"),
                ("arbeitszeit_sek", "spin_arbeitszeit", 3600, "Arbeitszeit", "{:.1f} h")):
            alt = parameter.get(schluessel)
            if alt is None:
                continue
            jetzt = getattr(self, spin).value()
            if abs(_als_float(alt, 0) - jetzt * faktor) > 30:
                abw.append(f"{name} jetzt {form.format(jetzt)} "
                           f"(gerechnet: {form.format(_als_float(alt, 0) / faktor)})")
        return abw

    @staticmethod
    def _verb_nutzen(v: dict) -> tuple[str, bool]:
        """(Text, ist_ein_Hebel). Was ein Vorschlag BRINGT – Fahrer zuerst, denn sie sind die
        Kostenfrage; dann die Belieferungen, die er überhaupt erst machbar macht."""
        d_fahrer = _als_int(v.get("d_fahrer"), 0)
        d_un = _als_int(v.get("d_unmoeglich"), 0)
        teile = []
        if d_fahrer < 0:
            teile.append(f"{-d_fahrer} Fahrer weniger")
        if d_un < 0:
            teile.append(f"{-d_un} Belieferungen mehr machbar")
        if teile:
            return " · ".join(teile), True
        schaden = []
        if d_fahrer > 0:
            schaden.append(f"{d_fahrer} Fahrer mehr")
        if d_un > 0:
            schaden.append(f"{d_un} Belieferungen unmöglich")
        return (" · ".join(schaden) if schaden else "nichts"), False

    @staticmethod
    def _verb_kosten(v: dict, basis: dict) -> str:
        d_km = _als_int(v.get("d_km"), 0)
        teile = [f"{d_km:+d} km"]
        ende = (v.get("ist") or {}).get("tagesende")
        basis_ende = basis.get("tagesende")
        if ende and basis_ende and int(ende) != int(basis_ende):
            teile.append(f"Tagesende {_hhmm(ende)} statt {_hhmm(basis_ende)}")
        return " · ".join(teile)

    def _verb_fuelle(self, tab: QTableWidget, liste: list, basis: dict) -> None:
        tab.setRowCount(len(liste))
        for r, v in enumerate(liste):
            nutzen, ist_hebel = self._verb_nutzen(v)
            werte = [v.get("titel") or "—", nutzen, self._verb_kosten(v, basis),
                     v.get("frage") or ""]
            for c, text in enumerate(werte):
                item = QTableWidgetItem(str(text))
                # Die Erklärung des Skripts („was“) gehört an den Vorschlag, nicht in eine
                # fünfte Spalte – sie ist ein Absatz.
                item.setToolTip(str(v.get("was") or text))
                if c == 1:
                    schrift = item.font()
                    schrift.setBold(True)
                    item.setFont(schrift)
                    item.setForeground(QBrush(design.qcolor(
                        "ok" if ist_hebel
                        else ("crit" if nutzen != "nichts" else "fg_muted"))))
                tab.setItem(r, c, item)
        # Die Tabelle bekommt GENAU die Höhe ihrer Zeilen (gedeckelt): Als Expanding-Widget
        # zog sie sich sonst über die halbe Seite und ließ unter drei Zeilen ein leeres Feld
        # stehen – das sah aus, als fehlte etwas.
        tab.resizeRowsToContents()
        hoehe = tab.horizontalHeader().height() + 6
        for r in range(tab.rowCount()):
            hoehe += tab.rowHeight(r)
        tab.setFixedHeight(min(420, max(60, hoehe)))

    def _zeige_verbesserungen(self) -> None:
        """Die Entscheidungsliste. Ohne Lauf: die Erklärung, was der Knopf tut – nie eine
        leere Tabelle und nie eine Zahl aus dem Code."""
        if not hasattr(self, "tab_verb_hebel"):
            return
        daten = getattr(self, "_verbesserungen", None) or {}
        vorschlaege = daten.get("vorschlaege") or []
        basis = daten.get("grundlinie") or {}

        if not vorschlaege:
            self.lbl_verb_leer.setText(self._verb_leer_text)
            self.lbl_verb_leer.setVisible(True)
            for w in (self.tab_verb_hebel, self.tab_verb_rest, self.btn_verb_rest,
                      self.lbl_verb_dia, self.dia_verb, self.lbl_verb_warnung,
                      self.lbl_verb_veraltet):
                w.setVisible(False)
            self.tab_verb_hebel.setRowCount(0)
            self.tab_verb_rest.setRowCount(0)
            self.dia_verb.set_daten([])
            self.lbl_verb_stand.setText("noch nicht ausgewertet")
            return

        self.lbl_verb_leer.setVisible(False)
        # Nach Wirkung sortieren: erst Fahrer sparen, dann Belieferungen retten, dann km.
        # Das Skript liefert die Liste bereits so – hier noch einmal, weil sich die GUI auf
        # die Reihenfolge einer fremden Datei nicht verlassen darf.
        rang = sorted(vorschlaege, key=lambda v: (_als_int(v.get("d_fahrer"), 0),
                                                  _als_int(v.get("d_unmoeglich"), 0),
                                                  _als_int(v.get("d_km"), 0)))
        hebel = [v for v in rang if self._verb_nutzen(v)[1]]
        rest = [v for v in rang if not self._verb_nutzen(v)[1]]

        self._verb_fuelle(self.tab_verb_hebel, hebel, basis)
        self.tab_verb_hebel.setVisible(bool(hebel))
        self._verb_fuelle(self.tab_verb_rest, rest, basis)
        self.btn_verb_rest.setVisible(bool(rest))
        self.btn_verb_rest.setText(("▾ " if self.btn_verb_rest.isChecked() else "▸ ")
                                   + f"Was nichts bringt ({len(rest)})")
        self.tab_verb_rest.setVisible(bool(rest) and self.btn_verb_rest.isChecked())

        if not hebel:
            self.lbl_verb_leer.setText(
                "<b>Kein Vorschlag spart einen Fahrer oder rettet eine Belieferung.</b> Der "
                "Plan ist an den heutigen Zusagen ausgereizt – was geprüft wurde, steht unten "
                "unter „Was nichts bringt“.")
            self.lbl_verb_leer.setVisible(True)

        # Das Diagramm: je Vorschlag ein Balken „Fahrer“, die Grundlinie als Bezugsgröße.
        # Sind keine Hebel dabei, zeigen wir die ersten Kandidaten des Rangs – damit sichtbar
        # bleibt, dass alle über der Grundlinie liegen.
        zeigen = hebel or rang[:5]
        balken = []
        if basis.get("fahrer") is not None:
            balken.append(("Heute (Grundlinie)", _als_int(basis.get("fahrer"), 0),
                           design.f("fg_faint")))
        for v in zeigen:
            fahrer = (v.get("ist") or {}).get("fahrer")
            if fahrer is None:
                continue
            farbe = design.f("ok") if self._verb_nutzen(v)[1] else design.f("fg_faint")
            balken.append((_kurz_titel(v.get("titel") or "?"), _als_int(fahrer, 0), farbe))
        self.dia_verb.set_daten(balken)
        self.dia_verb.setVisible(bool(balken))
        self.lbl_verb_dia.setVisible(bool(balken))
        self.lbl_verb_dia.setText("Fahrer je Vorschlag · grau = die heutigen Zusagen "
                                  "(Grundlinie)")

        sek = _als_int(daten.get("sekunden_je_variante"), 0)
        wann = str(daten.get("gerechnet_am") or "?")
        kern = [f"{_als_int(basis.get('fahrer'), 0)} Fahrer",
                f"{_als_int(basis.get('km'), 0):,}".replace(",", ".") + " km"]
        if basis.get("unmoeglich"):
            kern.append(f"{_als_int(basis.get('unmoeglich'), 0)} unmöglich")
        self.lbl_verb_stand.setText(
            f"Gerechnet am {wann}" + (f" · je Variante {sek} s" if sek else "")
            + " · Grundlinie: " + " · ".join(kern))

        self.lbl_verb_warnung.setText(
            "⚠ Ein Parametervergleich, kein fertiger Plan: Jede Variante – die Grundlinie "
            f"eingeschlossen – ist nur {sek or '?'} s gerechnet worden. Die endgültige Zahl "
            "braucht einen vollen Lauf mit dem gewählten Parametersatz („▶ Berechnen“ mit der "
            "vollen Rechenzeit).")
        self.lbl_verb_warnung.setVisible(True)

        abw = self._verbesserungen_veraltet(daten.get("parameter") or {})
        if abw:
            self.lbl_verb_veraltet.setText(
                "⚠ <b>Vergleich veraltet, neu rechnen.</b> Seit der Suche geändert: "
                + " · ".join(html.escape(a) for a in abw)
                + " – die Zahlen unten gehören zu den <b>vorherigen</b> Werten.")
            self.lbl_verb_veraltet.setStyleSheet(
                f"color: {design.f('crit')}; background: {design.f('crit_soft')};"
                f" border-radius: {design.RADIUS}px; padding: 6px 8px; font-size: 12px;")
        self.lbl_verb_veraltet.setVisible(bool(abw))

    # ---- Varianten vergleichen -------------------------------------------- #
    def _cockpit_gruppe_varianten(self) -> QGroupBox:
        box = QGroupBox("Rückkehr-Modi im Vergleich")
        v = QVBoxLayout(box)

        zeile = QHBoxLayout()
        self.btn_varianten = QPushButton("⇄ Varianten vergleichen")
        self.btn_varianten.setToolTip(
            "Rechnet dieselben Daten in allen drei Rückkehr-Modi durch und stellt sie "
            "nebeneinander.\n"
            "docker compose run --rm app python scripts/vergleiche_modi.py")
        self.btn_varianten.clicked.connect(self._starte_varianten)
        self.run_buttons.append(self.btn_varianten)
        zeile.addWidget(self.btn_varianten)

        zeile.addWidget(QLabel("Rechenzeit je Variante"))
        self.spin_var_zeit = ZahlFeld()
        self.spin_var_zeit.setRange(20, 600)
        self.spin_var_zeit.setSingleStep(20)
        self.spin_var_zeit.setValue(120)
        self.spin_var_zeit.setSuffix(" s")
        self.spin_var_zeit.setToolTip(
            "Drei Läufe. 120 s je Variante ≈ 6–8 Minuten inkl. Matrix.\n"
            "Für die Entscheidung reicht das; für die endgültige Planung nimmt „▶ Berechnen“ "
            "die volle Rechenzeit.")
        zeile.addWidget(self.spin_var_zeit)
        zeile.addStretch(1)
        self.lbl_var_stand = self._grau("")
        zeile.addWidget(self.lbl_var_stand)
        v.addLayout(zeile)

        self.tabelle_varianten = QTableWidget(0, len(VARIANTEN_SPALTEN))
        self.tabelle_varianten.setHorizontalHeaderLabels(VARIANTEN_SPALTEN)
        self.tabelle_varianten.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tabelle_varianten.verticalHeader().setVisible(False)
        self.tabelle_varianten.setMaximumHeight(150)
        self.tabelle_varianten.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch)
        v.addWidget(self.tabelle_varianten)

        # Tom denkt visuell: Dieselben Zahlen noch einmal als Balken – Fahrer (die
        # Kostenfrage) und Kilometer (die Sprit- und Zeitfrage) nebeneinander.
        dia = QHBoxLayout()
        self.dia_var_fahrer = BalkenDiagramm(einheit="Fahrer")
        self.dia_var_km = BalkenDiagramm(einheit="km")
        for titel, diagramm in (("Fahrer", self.dia_var_fahrer), ("Kilometer", self.dia_var_km)):
            spalte = QVBoxLayout()
            lab = QLabel(titel)
            lab.setStyleSheet(f"color: {design.f('fg_faint')}; font-size: 10px;"
                              " font-weight: 600;")
            spalte.addWidget(lab)
            spalte.addWidget(diagramm)
            dia.addLayout(spalte, 1)
        v.addLayout(dia)

        self.lbl_var_hinweis = self._grau("")
        v.addWidget(self.lbl_var_hinweis)
        return box

    def _starte_varianten(self) -> None:
        """Drei Solverläufe im Container, ein Vergleich. Der teuerste Knopf der App – deshalb
        vorher eine ehrliche Ansage, was er kostet."""
        limit = self.spin_var_zeit.value()
        antwort = QMessageBox.question(
            self, "Varianten vergleichen",
            f"<b>Drei Läufe à {limit} s</b> (zurück im Hof · weich · beim Kunden geliefert), "
            f"dazu einmal die Distanzmatrix – zusammen rund "
            f"{max(1, (3 * limit + 120) // 60)} Minuten.<br><br>"
            "Die aktuellen Zusagen (Rundenzeiten, Priorität, Zeiten je Fahrer) gelten für "
            "alle drei Varianten; verglichen wird nur der Rückkehr-Modus.<br><br>"
            "Der Vergleich ändert <b>nichts</b> an der Planung – er rechnet nur nach. "
            "Jetzt starten?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes)
        if antwort != QMessageBox.StandardButton.Yes:
            return
        args = ["compose", "run", "--rm", "app",
                "python", "scripts/vergleiche_modi.py", str(limit)]
        self._varianten_limit = limit
        self._starte_prozess(args, f"Varianten vergleichen (3 Modi à {limit} s)",
                             nach_erfolg=self._varianten_fertig)

    def _varianten_fertig(self) -> None:
        text = "".join(getattr(self, "_prozess_puffer", []))
        daten = _parse_varianten(text)
        if not daten:
            self._log_fehler("Der Vergleichslauf lieferte keine lesbare Tabelle – siehe Details.")
            return
        stand = {
            "stand": datetime.datetime.now().isoformat(timespec="minutes"),
            "zeitlimit": getattr(self, "_varianten_limit", None),
            "varianten": daten,
        }
        try:
            # Atomar – der Vergleichslauf kostet 15 Minuten. Ein „Keine Berechtigung“ beim
            # Wegschreiben (die Datei kann aus einem Container-Lauf stammen) hätte ihn
            # vernichtet.
            from common import atomar
            atomar.schreibe_json(self.output_dir / "varianten.json", stand)
        except OSError as exc:
            self._log_fehler(f"Vergleich konnte nicht gespeichert werden: {exc}")
        self._varianten = stand
        self._zeige_varianten()
        self.zeige_bereich("cockpit")

    def _lade_varianten(self) -> None:
        pfad = self.output_dir / "varianten.json"
        try:
            daten = json.loads(pfad.read_text(encoding="utf-8"))
            self._varianten = daten if isinstance(daten, dict) else None
        except (OSError, ValueError):
            self._varianten = None

    def _zeige_varianten(self) -> None:
        """Tabelle + Balken + die Folgen NEBEN dem Schalter. Ohne Vergleichslauf bleibt es
        bei der Erklärung in Worten – erfundene Zahlen wären hier fatal."""
        if not hasattr(self, "tabelle_varianten"):
            return
        stand = getattr(self, "_varianten", None)
        varianten = (stand or {}).get("varianten") or []
        jetzt = self._modus_wert()

        if not varianten:
            self.tabelle_varianten.setRowCount(0)
            self.dia_var_fahrer.set_daten([])
            self.dia_var_km.set_daten([])
            self.lbl_var_stand.setText("noch kein Vergleich")
            self.lbl_var_hinweis.setText(
                "Noch kein Vergleich gerechnet. Die Wirkung des Rückkehr-Modus ist bis dahin "
                "nur beschrieben, nicht beziffert.")
            for lab in self.lbl_modus_folge.values():
                lab.setText("")
            return

        self.tabelle_varianten.setRowCount(len(varianten))
        for r, v in enumerate(varianten):
            name = MODI.get(v["modus"], (v["modus"], ""))[0]
            offen = v.get("offen")
            werte = [
                name,
                "—" if v.get("fahrer") is None else str(v["fahrer"]),
                "—" if v.get("touren") is None else str(v["touren"]),
                "—" if v.get("km") is None else f"{v['km']:,}".replace(",", "."),
                "alle machbar" if offen == 0 else ("—" if offen is None
                                                   else f"{offen} unmöglich"),
                _hhmm(v["tagesende_sek"]) if v.get("tagesende_sek") is not None else "—",
                v.get("bemerkung") or "",
            ]
            for c, text in enumerate(werte):
                item = QTableWidgetItem(text)
                item.setToolTip(text)      # „Bemerkung“ ist breiter als ihre Spalte
                if v["modus"] == jetzt:
                    schrift = item.font()
                    schrift.setBold(True)
                    item.setFont(schrift)
                    item.setForeground(QBrush(design.qcolor("accent")))
                if c == 4 and offen:
                    item.setForeground(QBrush(design.qcolor("crit")))
                self.tabelle_varianten.setItem(r, c, item)

        akzent, matt = design.f("accent"), design.f("fg_faint")

        def kurz(v) -> str:
            eintrag = MODI.get(v["modus"])
            return eintrag[1] if eintrag else v["modus"]

        self.dia_var_fahrer.set_daten([
            (kurz(v), v["fahrer"], akzent if v["modus"] == jetzt else matt)
            for v in varianten if v.get("fahrer") is not None])
        self.dia_var_km.set_daten([
            (kurz(v), v["km"], akzent if v["modus"] == jetzt else matt)
            for v in varianten if v.get("km") is not None])

        limit = (stand or {}).get("zeitlimit")
        wann = (stand or {}).get("stand", "").replace("T", " ")
        self.lbl_var_stand.setText(
            f"Vergleich vom {wann}" + (f" · je {limit} s Rechenzeit" if limit else ""))

        # Die Folgen neben den Schalter schreiben – das ist der Kern der Übung.
        for schluessel, lab in self.lbl_modus_folge.items():
            v = next((x for x in varianten if x["modus"] == schluessel), None)
            if not v or v.get("fahrer") is None:
                lab.setText("—")
                continue
            teile = [f"<b>{v['fahrer']} Fahrer</b>", f"{v['km']:,} km".replace(",", ".")]
            if v.get("offen"):
                teile.append(f'<span style="color:{design.f("crit")}">'
                             f'{v["offen"]} Belieferungen unmöglich</span>')
            else:
                teile.append("alle machbar")
            if v.get("tagesende_sek") is not None:
                teile.append(f"letzter Wagen {_hhmm(v['tagesende_sek'])} im Hof")
            lab.setText(" · ".join(teile))

        beste = [v for v in varianten if v.get("fahrer") is not None]
        if beste:
            spar = min(beste, key=lambda v: (v["fahrer"], v["km"]))
            teuer = max(beste, key=lambda v: (v["fahrer"], v["km"]))
            if spar["modus"] != teuer["modus"]:
                self.lbl_var_hinweis.setText(
                    f"Der Rückkehr-Modus kostet {teuer['fahrer'] - spar['fahrer']} Fahrer: "
                    f"„{MODI[teuer['modus']][0]}“ braucht {teuer['fahrer']}, "
                    f"„{MODI[spar['modus']][0]}“ {spar['fahrer']}. Gerechnet mit den Zusagen, "
                    f"die zum Zeitpunkt des Vergleichs eingestellt waren.")
            else:
                self.lbl_var_hinweis.setText(
                    "Alle drei Varianten kommen mit derselben Fahrerzahl aus – der "
                    "Rückkehr-Modus kostet hier keine zusätzlichen Fahrer.")

    # ---- Was hat das zuletzt gekostet? ------------------------------------ #
    def _bedarf_verteilung(self) -> tuple:
        """(Kunden, Belieferungen, [Kunden je Runde]) aus daten/kunden.csv."""
        if str(REPO_WURZEL) not in sys.path:
            sys.path.insert(0, str(REPO_WURZEL))
        from common import csvlesen
        runden = _max_runden()
        je_runde = [0] * runden
        kunden = belieferungen = 0
        try:
            for row in csvlesen.lies(self.daten_dir / "kunden.csv"):
                kunden += 1
                bedarf = _als_int(row.get("bedarf"), 0)
                belieferungen += max(0, bedarf)
                for k in range(min(bedarf, runden)):
                    je_runde[k] += 1
        except Exception:  # noqa: BLE001 – eine kaputte CSV darf die Seite nicht sprengen
            pass
        return kunden, belieferungen, je_runde

    def _cockpit_letzter_lauf(self) -> dict | None:
        """Was der letzte Solverlauf mit den damaligen Parametern ergeben hat. Ohne
        tours.json: None – dann schweigt die Seite, statt etwas zu behaupten."""
        pfad = self.output_dir / "tours.json"
        try:
            sol = json.loads(pfad.read_text(encoding="utf-8"))
            touren = sol.get("touren") or []
            meta = sol.get("meta") or {}
        except (OSError, ValueError):
            return None
        if not touren:
            return None

        je_fahrer: dict = {}
        runden: dict = {}
        for t in touren:
            je_fahrer.setdefault(t.get("fahrer") or t.get("vehicle_name") or "?", []).append(t)
            r = runden.setdefault(int(t.get("runde") or 1),
                                  {"touren": 0, "letzte": 0, "warte": 0, "spaet": 0})
            r["touren"] += 1
            r["warte"] += int(t.get("wartezeit_sek") or 0)
            r["spaet"] += 1 if t.get("spaet_heim") else 0
            for s in t.get("stopps") or []:
                if s.get("stop_typ") == "kunde":
                    r["letzte"] = max(r["letzte"], int(s.get("ankunft_sek") or 0))

        tage = [max(int(t.get("ende_sek") or 0) for t in ts)
                - min(int(t.get("start_sek") or 0) for t in ts)
                for ts in je_fahrer.values()]
        prio1 = sum(1 for t in touren for s in (t.get("stopps") or [])
                    if s.get("stop_typ") == "kunde" and _als_int(s.get("prio"), 2) == 1)
        return {
            "stand": datetime.datetime.fromtimestamp(pfad.stat().st_mtime),
            "touren": len(touren),
            "fahrer": meta.get("fahrer_anzahl") or len(je_fahrer),
            "km": sum(int(t.get("distanz_m") or 0) for t in touren) / 1000,
            "dauer_sek": sum(int(t.get("dauer_sek") or 0) for t in touren),
            "halte_sek": sum(int(t.get("haltezeit_sek") or 0) for t in touren),
            "warte_sek": sum(int(t.get("wartezeit_sek") or 0) for t in touren),
            "wechsel": sum(max(0, len(ts) - 1) for ts in je_fahrer.values()),
            "laengster_tag": max(tage) if tage else 0,
            "prio1": prio1,
            "runden": runden,
            "meta": meta,
        }

    class _FormularZusagen:
        """Die Zusagen, wie sie GERADE im Formular stehen – als config-artiges Objekt.

        Absichtlich NICHT config: Die Werte im Formular sind das, was der Planer sieht. Sie
        landen zwar per Auto-Save in der .env, aber config wurde beim Start importiert und
        weiß nichts davon. Wer gegen config prüft, warnt erst nach einem Neustart – also nie.
        """

        def __init__(self, fenster):
            import config as _cfg      # in app_gui nur lokal importiert (siehe _config_defaults)

            self.RUNDEN_STARTS_SEK = [f.time().hour() * 3600 + f.time().minute() * 60
                                      for f in fenster.felder_runde]
            self.RUNDEN_FRISTEN_SEK = [f.time().hour() * 3600 + f.time().minute() * 60
                                       for f in fenster.felder_frist]
            self.WECHSELZEIT_SEK = fenster.spin_wechsel.value() * 60
            self.HALTEZEIT_SEK = fenster.spin_haltezeit.value() * 60
            self.ARBEITSZEIT_SEK = int(fenster.spin_arbeitszeit.value() * 3600)
            # Der Rückkehr-Modus sind Radio-Buttons, kein Dropdown: {schluessel: QRadioButton}.
            self.RUECKKEHR_MODUS = next(
                (s for s, r in fenster.radio_modus.items() if r.isChecked()),
                getattr(_cfg, "RUECKKEHR_MODUS", "weich"))
            self.PRIO_ANTEIL = fenster.spin_prio_anteil.value() / 100.0
            self.PRIO_QUELLE = fenster.combo_prio_quelle.currentData()
            # Kein Formularfeld (technischer Solver-Parameter) – er kommt aus der Config.
            self.LEERLAUF_GEWICHT = getattr(_cfg, "LEERLAUF_GEWICHT", 1.0)

    def _zeige_zusagen_diff(self, meta: dict) -> None:
        """Rechnet der Plan, der auf dem Tisch liegt, noch mit den Zusagen von hier?

        Der „Ergebnis veraltet"-Hinweis reicht dafür NICHT: Am 13.07.2026 war der Plan frisch
        gerechnet, der Hash stimmte – und trotzdem gehörten seine 13 Fahrer zu Rundenzeiten,
        die niemand bewusst gesetzt hatte. Ein Hash sagt DASS etwas anders ist. Hier steht,
        WAS.
        """
        if not hasattr(self, "lbl_zusagen_diff"):
            return
        try:
            from common import stand as stand_mod
            abweichungen = stand_mod.zusagen_diff(meta, self._FormularZusagen(self))
        except Exception:  # noqa: BLE001 – ein Wächter darf die App nie abschießen
            self.lbl_zusagen_diff.setVisible(False)
            return
        if not abweichungen:
            self.lbl_zusagen_diff.setVisible(False)
            return

        zeilen = "".join(
            f"<tr><td style='padding-right:14px'>{html.escape(a['name'])}</td>"
            f"<td style='padding-right:8px; color:{design.f('fg_muted')}'>"
            f"{html.escape(str(a['im_plan']))}</td>"
            f"<td style='padding-right:8px'>→</td>"
            f"<td><b>{html.escape(str(a['jetzt']))}</b></td></tr>"
            for a in abweichungen)
        self.lbl_zusagen_diff.setText(
            f"<b>⚠ Der Plan unten gehört zu anderen Zusagen als die hier eingestellten.</b><br>"
            f"<span style='color:{design.f('fg_muted')}'>Er wurde mit den linken Werten "
            f"gerechnet. Erst „▶ Berechnen“ macht die rechten wirksam – und die Zahlen "
            f"darunter (Fahrer, km) können sich dabei deutlich ändern.</span>"
            f"<table style='margin-top:6px'>"
            f"<tr><td></td><td style='color:{design.f('fg_muted')}'><i>im Plan</i></td>"
            f"<td></td><td><i>jetzt eingestellt</i></td></tr>{zeilen}</table>")
        self.lbl_zusagen_diff.setVisible(True)

    def _cockpit_aktualisieren(self) -> None:
        """Fakten, Fenster und „was hat es zuletzt gekostet“ neu schreiben."""
        if not hasattr(self, "lbl_fakten"):
            return
        n_kunden, n_lieferungen, je_runde = self._bedarf_verteilung()
        _, n_fahrzeuge, _ = self._zaehle_daten()
        self.lbl_fakten.setText(
            f"{n_kunden} Kunden · {n_lieferungen} Belieferungen am Tag · {n_fahrzeuge} Wagen "
            f"· Fahrzeiten aus der Karte (OSRM, gemessen). Diese Zahlen sind vorgegeben; "
            f"alle Werte darunter sind einstellbar.")
        for i, lab in enumerate(self.lbl_runde_kunden):
            lab.setText(f"{je_runde[i]}" if i < len(je_runde) else "—")

        lauf = self._cockpit_letzter_lauf()
        meta = (lauf or {}).get("meta") or {}

        # Bezugspunkt für „2:45 h statt 2:00 h“: die Runden des letzten Laufs, sonst die
        # Werte, mit denen die Seite geladen wurde.
        starts = meta.get("runden_starts_sek")
        fristen = meta.get("runden_fristen_sek")
        if starts and fristen and len(starts) == len(fristen):
            self._runden_basis = list(zip(starts, fristen))
        else:
            self._runden_basis = getattr(self, "_runden_basis_env", None)
        self._cockpit_runden_pruefen()

        if not lauf:
            for lab in (*self.lbl_runde_lauf, self.lbl_modus_lauf, self.lbl_prio_lauf,
                        self.lbl_zeiten_lauf):
                lab.setText("")
            self.lbl_zeiten_lauf.setText("Noch kein Lauf – was die Werte kosten, zeigt sich "
                                         "erst nach „▶ Berechnen“.")
            self._zeige_varianten()
            self._zeige_verbesserungen()
            return

        self._zeige_zusagen_diff(meta)

        stand = lauf["stand"].strftime("%d.%m. %H:%M")
        for i, lab in enumerate(self.lbl_runde_lauf, start=1):
            r = lauf["runden"].get(i)
            if not r:
                lab.setText("nicht gefahren")
                continue
            teile = [f"{r['touren']} Touren"]
            if r["letzte"]:
                teile.append(f"letzte Lieferung {_hhmm(r['letzte'])}")
            if r["warte"]:
                teile.append(f"{_dauer_hm(r['warte'])} Warten")
            if r["spaet"]:
                teile.append(f"{r['spaet']}× spät heim")
            lab.setText(" · ".join(teile))

        modus = meta.get("rueckkehr_modus")
        # `spaet` summiert TOUREN über alle Runden, nicht Wagen. Ein Fahrer, der in Runde 1 UND
        # in Runde 2 spät heimkommt, steckt zweimal darin. Als „16 Wagen kamen spät heim“ neben
        # die Fahrerzahl gedruckt, ergab das eine Zahl, die sich selbst widerlegt: Der Fuhrpark hat
        # die Fahrzeuge. (Gemeldet – derselbe Fehlertyp wie „Auslastung je Tour“: Touren
        # zählen und sie Menschen nennen.)
        spaet_touren = sum(r["spaet"] for r in lauf["runden"].values())
        spaet_fahrer = len({t.get("fahrer_idx") for t in (self._geladene_loesung() or {})
                            .get("touren", []) if t.get("spaet_heim")})
        if spaet_touren:
            spaet_text = (f"{spaet_touren}× kam ein Wagen spät heim"
                          + (f" ({spaet_fahrer} Fahrer betroffen)" if spaet_fahrer else ""))
        else:
            spaet_text = "keiner kam spät heim"
        self.lbl_modus_lauf.setText(
            f"Letzter Lauf ({stand}): Modus „{MODI.get(modus, (modus or 'unbekannt',))[0]}“ · "
            f"{lauf['fahrer']} Fahrer · {lauf['km']:.0f} km · " + spaet_text)

        anteil = meta.get("prio_anteil")
        quelle = meta.get("prio_quelle") or self.combo_prio_quelle.currentData()
        self.lbl_prio_lauf.setText(
            f"Letzter Lauf ({stand}): {lauf['prio1']} Belieferungen mit Prio 1"
            + (f" · Anteil {int(_als_float(anteil, 0.6) * 100)} % des Fensters" if anteil else "")
            + f" · Quelle „{quelle}“")

        halte, dauer = lauf["halte_sek"], lauf["dauer_sek"]
        anteil_halte = f" ({halte / dauer * 100:.0f} % aller Tourzeit)" if dauer else ""
        wechsel_sek = int(meta.get("wechselzeit_sek") or 0)
        arbeit_sek = int(meta.get("arbeitszeit_sek") or 0)
        self.lbl_zeiten_lauf.setText(
            f"Letzter Lauf ({stand}): {lauf['wechsel']} Tourwechsel × "
            f"{wechsel_sek // 60} min = {_dauer_hm(lauf['wechsel'] * wechsel_sek)} reine "
            f"Beladezeit · {_dauer_hm(halte)} Standzeit bei den Kunden{anteil_halte} · "
            f"längster Fahrertag {_dauer_hm(lauf['laengster_tag'])} von "
            f"{_dauer_hm(arbeit_sek)}")
        self._markiere_abweichungen(meta)
        self._zeige_varianten()
        self._zeige_verbesserungen()

    def _markiere_abweichungen(self, meta: dict) -> None:
        """Ein geänderter Wert, der noch nicht ausgewertet ist, darf nicht aussehen wie das
        Ergebnis. Die Zahl daneben stammt aus dem letzten Lauf – wenn der Wert seither
        verstellt wurde, steht das dran."""
        alt = []
        if meta.get("wechselzeit_sek") and \
                int(meta["wechselzeit_sek"]) != self.spin_wechsel.value() * 60:
            alt.append(f"Beladezeit jetzt {self.spin_wechsel.value()} min "
                       f"(gerechnet: {int(meta['wechselzeit_sek']) // 60} min)")
        if meta.get("haltezeit_sek") and \
                int(meta["haltezeit_sek"]) != self.spin_haltezeit.value() * 60:
            alt.append(f"Haltezeit jetzt {self.spin_haltezeit.value()} min "
                       f"(gerechnet: {int(meta['haltezeit_sek']) // 60} min)")
        if meta.get("arbeitszeit_sek") and \
                abs(int(meta["arbeitszeit_sek"]) - self.spin_arbeitszeit.value() * 3600) > 60:
            alt.append(f"Arbeitszeit jetzt {self.spin_arbeitszeit.value():.1f} h "
                       f"(gerechnet: {int(meta['arbeitszeit_sek']) / 3600:.1f} h)")
        modus = meta.get("rueckkehr_modus")
        if modus and modus != self._modus_wert():
            alt.append(f"Rückkehr jetzt „{MODI.get(self._modus_wert(), ('?',))[0]}“ "
                       f"(gerechnet: „{MODI.get(modus, (modus,))[0]}“)")
        if alt:
            self.lbl_zeiten_lauf.setText(
                self.lbl_zeiten_lauf.text()
                + "<br><b>Seit dem Lauf geändert:</b> " + " · ".join(html.escape(a) for a in alt)
                + " – „▶ Berechnen“, sonst gilt oben die alte Zahl.")

    # ---- Bereich: Planung (Arbeitsplatz) ---------------------------------- #
    def _baue_tab_routen(self) -> QWidget:
        """DER ARBEITSPLATZ – und seit dem 14.07.2026 auch die Startseite der App.

        Aufbau von oben nach unten:
          1. Warnungen + die fünf Kennzahlen (früher der eigene Bereich „Überblick“),
          2. die ZEITACHSE – das Werkzeug, mit dem Tom plant,
          3. darunter Touren · Fahrer · alle Touren (Reiter) neben Karte und Inspector.

        Eine Selektion für alles: Wer eine Tour anklickt, sieht sie überall markiert – in der
        Liste, auf der Zeitachse und auf der Karte.
        """
        w = QWidget()
        aussen = QVBoxLayout(w)
        aussen.setContentsMargins(0, 0, 0, 0)
        aussen.setSpacing(0)

        aussen.addWidget(self._baue_planung_kopf())

        haupt = _splitter(Qt.Orientation.Horizontal)
        haupt.addWidget(self._baue_planung_tabellen())

        rechts = _splitter(Qt.Orientation.Vertical)
        rechts.addWidget(self._baue_karte_widget())
        rechts.addWidget(self._baue_inspector())
        rechts.setStretchFactor(0, 3)
        rechts.setStretchFactor(1, 2)
        haupt.addWidget(rechts)
        haupt.setStretchFactor(0, 4)
        haupt.setStretchFactor(1, 5)

        # --- Die ZEITACHSE sitzt oben, nicht als Fußnote.
        # Im Runden-Modell ist sie die einzige Ansicht, in der das Modell überhaupt sichtbar
        # wird: Die Liste sagt „welche Stopps“, die Karte sagt „wo“, und nur die Zeitachse
        # sagt, ob das Lieferzeit-Versprechen gehalten wird, wer zu spät heimkommt und wo noch
        # Luft für einen außerplanmäßigen Kunden ist.
        self.splitter_planung = _splitter(Qt.Orientation.Vertical)
        from zeitleiste import Zeitleiste
        self.zeitleiste = Zeitleiste()
        self.zeitleiste.tour_gewaehlt.connect(self._tour_in_liste_waehlen)
        # Einen Tourblock auf eine andere Fahrerzeile ziehen = ihm die Tour geben.
        self.zeitleiste.tour_umgehaengt.connect(self._gantt_tour_umgehaengt)
        self.zeitleiste.umhaengen_abgelehnt.connect(
            lambda _tid, grund: QMessageBox.information(self, "Geht nicht", grund))
        self.splitter_planung.addWidget(self.zeitleiste)
        self.splitter_planung.addWidget(haupt)
        self.splitter_planung.setStretchFactor(0, 3)
        self.splitter_planung.setStretchFactor(1, 4)

        aussen.addWidget(self.splitter_planung, 1)
        return w

    def _zeitachse_einpassen(self) -> None:
        """Die Zeitachse bekommt beim ersten Öffnen die Höhe, die sie WIRKLICH braucht.

        Ohne das war sie gestaucht: Ein QSplitter fragt den `sizeHint` seiner Kinder, und der
        einer QGraphicsView folgt zwar der Szene – aber `setSceneRect()` löst kein
        `updateGeometry()` aus, sodass das Layout seinen zur Bauzeit gecachten Wert behielt
        (89 px, während die Szene 414 px hoch war). Der Splitter klemmte auf das feste Minimum
        von 340 px, und bei vielen Fahrern fielen mehrere Fahrerzeilen unter die Kante. Der Nutzer
        musste den Griff jedes Mal von Hand ziehen.
        """
        if not hasattr(self, "splitter_planung") or not hasattr(self, "zeitleiste"):
            return
        if not hasattr(self.zeitleiste, "noetige_hoehe"):
            return                      # ältere Zeitleiste ohne die Auskunft: nichts erzwingen
        ganz = self.splitter_planung.height()
        if ganz <= 0:
            return

        # DER PLATZ, DEN DIE ANSICHT DARUNTER WIRKLICH BRAUCHT.
        #
        # Hier stand ein fester Deckel („höchstens 60 % der Höhe") – und darunter lag der
        # eigentliche Fehler: Die Zeitachse FORDERTE 501 px als Mindesthöhe, die Ansicht
        # darunter (Tourenliste + Karte) fordert selbst gut 330, und der Splitter ist nur rund
        # 790 hoch. 830 passen nicht in 790. Qt verletzte dann eine der Vorgaben, und die
        # letzten 40 px der Zeitachse lagen ÜBER den Reitern darunter: Die Legende stand quer
        # über der Tourenliste. (Vom Nutzer gemeldet, 14.07.2026.)
        #
        # Jetzt fordert die Zeitachse nur MIN_HOEHE und WÜNSCHT sich den Rest (sizeHint). Hier
        # wird der Wunsch erfüllt – aber nur so weit, wie die Ansicht darunter es zulässt. Bleibt
        # zu wenig übrig, scrollt der Gantt. Das ist unangenehm, aber ehrlich: Ein Widget, das
        # mehr fordert, als das Fenster hergibt, zerstört das Layout um sich herum.
        unten = self.splitter_planung.widget(1)
        unten_min = max(220, unten.minimumSizeHint().height()) if unten else 220
        noetig = int(self.zeitleiste.noetige_hoehe())
        noetig = max(self.zeitleiste.minimumHeight(), min(noetig, ganz - unten_min))
        self.splitter_planung.setSizes([noetig, max(unten_min, ganz - noetig)])

    def _tour_in_liste_waehlen(self, tour_id: int) -> None:
        """Klick in der Zeitleiste wählt dieselbe Tour in der Liste – eine Selektion für alles.

        Der Baum wird DURCHSUCHT, nicht nur seine Wurzel: Beim Gruppieren nach Fahrer sind die
        obersten Knoten die MENSCHEN, die Touren hängen eine Ebene tiefer. Wer nur
        `topLevelItem(i)` prüft, findet dort keine einzige Tour – der Klick auf einen
        Gantt-Balken markierte dann gar nichts. Und genau diese Gruppierung ist im
        Runden-Modell der Normalfall (sie schaltet sich selbst ein), der Klick war also
        ausgerechnet in der Ansicht tot, in der Tom arbeitet. Dieselbe Falle wie bei
        `_gewaehlte_tour_id()`, nur andersherum."""
        def suche(item) -> bool:
            if item.data(0, Qt.ItemDataRole.UserRole) == tour_id:
                # Die ELTERN aufklappen, nicht die Tour selbst: Unter „Fahrer 2“ liegt die
                # Tour zugeklappt, und eine markierte Zeile, die niemand sieht, ist keine.
                eltern = item.parent()
                while eltern is not None:
                    eltern.setExpanded(True)
                    eltern = eltern.parent()
                self.baum_routen.setCurrentItem(item)
                self.baum_routen.scrollToItem(item)
                return True
            return any(suche(item.child(k)) for k in range(item.childCount()))

        for i in range(self.baum_routen.topLevelItemCount()):
            if suche(self.baum_routen.topLevelItem(i)):
                return

    def _baue_karte_widget(self) -> QWidget:
        """Die Karte im Fenster statt im Browser. Ohne QtWebEngine bleibt der Weg über den
        Browser – die App funktioniert dann trotzdem, nur ohne eingebettete Karte."""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        self.karte_view = None
        self.karte_aktuell = None   # welche Karte liegt gerade in der Vorschau?
        try:
            from PySide6.QtWebEngineCore import QWebEngineSettings
            from PySide6.QtWebEngineWidgets import QWebEngineView
            self.karte_view = QWebEngineView()
            self.karte_view.setMinimumHeight(220)
            # Ohne das hier bleibt die Karte grau: karte.html liegt unter file://, die Kacheln
            # kommen von https://basemaps.cartocdn.com – und QtWebEngine verbietet einer
            # lokalen Seite per Default den Zugriff auf entfernte URLs
            # (LocalContentCanAccessRemoteUrls = False). Leaflet und die Routenlinien sind
            # eingebettet, deshalb erscheinen Rahmen und Route, aber kein Kartenbild.
            einst = self.karte_view.settings()
            einst.setAttribute(
                QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
            einst.setAttribute(
                QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
            v.addWidget(self.karte_view)
        except ImportError:
            platzhalter = QLabel(
                "Karte kann nicht im Fenster angezeigt werden (QtWebEngine fehlt).\n"
                "Über „Exportieren → Karte“ im Browser öffnen.")
            platzhalter.setAlignment(Qt.AlignmentFlag.AlignCenter)
            platzhalter.setStyleSheet(f"color: {design.f('fg_muted')};")
            v.addWidget(platzhalter)

        leiste = QHBoxLayout()
        leiste.setContentsMargins(8, 6, 8, 6)
        self.btn_karte_alle = QPushButton("Alle Touren")
        self.btn_karte_alle.clicked.connect(lambda: self._karte_zeigen(None))
        self.btn_karte_tour = QPushButton("Nur gewählte Tour")
        self.btn_karte_tour.clicked.connect(
            lambda: self._karte_zeigen(self._gewaehlte_tour_id()))
        # Der Weg aus dem zu kleinen Vorschaufenster heraus: Was hier zu sehen ist – ein
        # Fahrer mit allen seinen Touren, mehrere markierte Touren, alle Touren – geht auf
        # Knopfdruck GENAUSO in den Browser. Vorher führte nach außen nur „alle Touren“ oder
        # „genau eine Tour“, und ein Fahrer mit vier Touren war dort nicht darstellbar.
        self.btn_karte_browser = QPushButton("↗ Diese Ansicht im Browser")
        self.btn_karte_browser.setToolTip(
            "Öffnet genau die Karte, die hier zu sehen ist – groß, im Browser.")
        self.btn_karte_browser.clicked.connect(self._karte_im_browser)
        leiste.addWidget(self.btn_karte_alle)
        leiste.addWidget(self.btn_karte_tour)
        leiste.addWidget(self.btn_karte_browser)
        leiste.addStretch(1)
        self.lbl_karte_stand = QLabel("")
        self.lbl_karte_stand.setStyleSheet(f"color: {design.f('fg_muted')}; font-size: 11px;")
        leiste.addWidget(self.lbl_karte_stand)
        v.addLayout(leiste)
        return w

    def _baue_inspector(self) -> QWidget:
        """Was diese Tour ausmacht – Zeiten, Kennzahlen, Probleme.

        DER ZEITANKER IST WEG (14.07.2026). Er war eine QGroupBox mit drei Radio-Buttons, zwei
        Zeitfeldern und einem Knopf – und stand PERMANENT AUSGEGRAUT im Inspector, weil er im
        Runden-Modell nichts mehr tun kann: Die Abfahrt setzt die RUNDE (`vrp._slots`:
        `los = max(Rundenstart, Heimkehr + Beladezeit)`), nicht der Planer. Er nahm den halben
        Inspector ein für eine Bedienung, die niemand je auslösen konnte.
        """
        aussen = QScrollArea()
        aussen.setWidgetResizable(True)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(10)

        self.lbl_insp_titel = QLabel("Keine Tour gewählt")
        self.lbl_insp_titel.setStyleSheet("font-size: 15px; font-weight: 700;")
        v.addWidget(self.lbl_insp_titel)

        # --- Kennzahlen der Tour ---
        # Was diese Tour im Tag des Fahrers BEDEUTET – der Satz, der aus einer Uhrzeit eine
        # Aussage macht: „Runde 2, Abfahrt 09:30 – danach fährt Fahrer 5 Runde 3.“
        self.lbl_insp_folge = QLabel("")
        self.lbl_insp_folge.setWordWrap(True)
        self.lbl_insp_folge.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_insp_folge.setStyleSheet(f"color: {design.f('info')}; font-size: 12px;")
        v.addWidget(self.lbl_insp_folge)

        self.box_insp_zahlen = QGroupBox("Diese Tour")
        zahlen = QFormLayout(self.box_insp_zahlen)
        self.lbl_insp_zeiten = QLabel("–")
        self.lbl_insp_fahrt = QLabel("–")
        self.lbl_insp_halt = QLabel("–")
        self.lbl_insp_warten = QLabel("–")
        zahlen.addRow("Abfahrt → Rückkehr", self.lbl_insp_zeiten)
        zahlen.addRow("Fahrzeit", self.lbl_insp_fahrt)
        zahlen.addRow("Haltezeit", self.lbl_insp_halt)
        zahlen.addRow("Wartezeit", self.lbl_insp_warten)
        v.addWidget(self.box_insp_zahlen)

        # --- Probleme dieser Tour ---
        self.box_insp_probleme = QGroupBox("Befunde")
        pv = QVBoxLayout(self.box_insp_probleme)
        self.liste_probleme = QListWidget()
        self.liste_probleme.setMaximumHeight(120)
        pv.addWidget(self.liste_probleme)
        v.addWidget(self.box_insp_probleme)

        v.addWidget(QLabel(""))
        self.btn_editor = QPushButton("Stopps bearbeiten…")
        self.btn_editor.setToolTip("Stopps verschieben, umhängen, entfernen, Notizen")
        self.btn_editor.clicked.connect(self._oeffne_routen_editor)
        v.addWidget(self.btn_editor)
        v.addStretch(1)

        aussen.setWidget(w)
        return aussen

    # ---- Inspector: was diese Tour im Tag des Fahrers bedeutet ------------ #
    def _tour_gewaehlt(self) -> None:
        """Der Inspector folgt der Auswahl in der Tourenliste."""
        tid = self._gewaehlte_tour_id()
        sol = self._geladene_loesung()
        tour = None
        if sol and tid is not None:
            tour = next((t for t in sol.get("touren", []) if t.get("tour_id") == tid), None)

        an = tour is not None
        self.btn_editor.setEnabled(an)
        if not an:
            self.lbl_insp_titel.setText("Keine Tour gewählt")
            self.lbl_insp_folge.setText("")
            self.liste_probleme.clear()
            return

        runde = int(tour.get("runde")) if tour.get("runde") else 0
        self.lbl_insp_titel.setText(
            f"Tour {tid}"
            + (f" · Runde {runde}" if runde else "")
            + (f" · {tour['fahrer']}" if tour.get("fahrer") else "")
            + f" · {tour.get('vehicle_name', '')}"
            + ("  🔒 gesperrt" if tour.get("gesperrt") else ""))
        if hasattr(self, "zeitleiste"):
            self.zeitleiste.waehle(tid)   # eine Selektion für Liste, Karte und Zeitachse

        start = tour.get("start_sek")
        ende = tour.get("ende_sek")
        if start is None and tour.get("stopps"):
            start = tour["stopps"][0].get("ankunft_sek")
        if ende is None and tour.get("stopps"):
            ende = tour["stopps"][-1].get("ankunft_sek")

        self.lbl_insp_zeiten.setText(f"{_hhmm(start)} → {_hhmm(ende)}")
        self.lbl_insp_fahrt.setText(_dauer_hm(tour.get("fahrzeit_sek", 0)))
        self.lbl_insp_halt.setText(_dauer_hm(tour.get("haltezeit_sek", 0)))
        self.lbl_insp_warten.setText(_dauer_hm(tour.get("wartezeit_sek", 0)))

        # WAS DIESE TOUR BINDET: die Runde und die nächste Runde ihres Fahrers. Aus einer
        # Uhrzeit wird so eine Aussage – „zurück bis 11:30, weil Horst danach Runde 3 fährt“.
        if runde:
            frist, naechste = self._tour_deadline(sol, tour)
            starts = self._runden_starts(sol)
            start_txt = _hhmm(starts[runde - 1]) if len(starts) >= runde else _hhmm(start)
            # Den ANGEZEIGTEN Namen nehmen: Wer „Fahrer 3“ in „Horst“ umbenannt hat, will
            # hier nicht wieder „Fahrer 3“ lesen.
            wer = (self._fahrer_zuordnung(sol).get(tour.get("vehicle_name", ""))
                   or tour.get("fahrer") or "derselbe Fahrer")
            if frist is not None:
                folge = (f"<b>Runde {runde}</b>, Abfahrt <b>{start_txt}</b> – zurück bis "
                         f"<b>{_hhmm(frist)}</b>, weil {html.escape(wer)} danach "
                         f"<b>Runde {naechste}</b> fährt "
                         f"({_hhmm(frist + self._meta_wechsel_sek(sol))}, davor "
                         f"{self._meta_wechsel_sek(sol) // 60} min laden).")
            else:
                folge = (f"<b>Runde {runde}</b>, Abfahrt <b>{start_txt}</b> – danach fährt "
                         f"{html.escape(wer)} nicht mehr raus. Die Tour darf bis zum Ende "
                         f"seines Arbeitstags dauern.")
            self.lbl_insp_folge.setText(
                folge + "<br>Die Abfahrt kommt aus der <b>Runde</b>. Sie ändert sich über die "
                "Rundenstarts im Bereich <b>Zusagen</b>.")
        else:
            self.lbl_insp_folge.setText("")

        self._zeige_tour_probleme(sol, tid)

    def _zeige_tour_probleme(self, sol: dict, tid) -> None:
        self.liste_probleme.clear()
        if not sol:
            return
        alle = self._zaehle_probleme(sol)
        if alle is None:
            # Die Prüfung konnte nicht laufen. Ein grüner Haken wäre hier eine Behauptung
            # über etwas, das nie gemessen wurde.
            eintrag = QListWidgetItem("⚠ Die Prüfung konnte nicht ausgeführt werden – ob diese "
                                      "Tour Befunde hat, ist nicht bekannt (siehe Log).")
            eintrag.setForeground(QBrush(design.qcolor("crit")))
            self.liste_probleme.addItem(eintrag)
            return
        eigene = [p for p in alle if p.get("tour_id") == tid]
        if not eigene:
            eintrag = QListWidgetItem("✓ Keine Befunde in dieser Tour")
            eintrag.setForeground(QBrush(design.qcolor("ok")))
            self.liste_probleme.addItem(eintrag)
            return
        for p in eigene:
            eintrag = QListWidgetItem(p["text"])
            eintrag.setForeground(QBrush(design.qcolor("crit")))
            self.liste_probleme.addItem(eintrag)

    def _geladene_loesung(self) -> dict | None:
        pfad = self.output_dir / "tours.json"
        if not pfad.exists():
            return None
        try:
            return json.loads(pfad.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _gantt_tour_umgehaengt(self, tour_id: int, fahrer_idx: int, fahrer_name: str) -> None:
        """Ein Tourblock wurde im Gantt auf die Zeile eines anderen Fahrers gezogen.

        Hängt die Tour um, rechnet die Ketten BEIDER Fahrer neu (OSRM), schreibt den
        Schichtplan neu – und SPEICHERT. Ohne das Speichern wäre der Eingriff beim nächsten
        Laden weg, und der Planer hätte umsonst gezogen.
        """
        pfad = self.output_dir / "tours.json"
        try:
            from common import editor as editor_mod
        except Exception as exc:  # noqa: BLE001
            self._log_fehler(f"Editor-Kern nicht ladbar: {exc}")
            return
        self._undo_merken(f"Tour {tour_id} an {fahrer_name} umhängen")
        try:
            sol = editor_mod.lade(str(pfad))
            befunde, meldungen = editor_mod.tour_fahrer_setzen(
                sol, tour_id, fahrer_idx, fahrer_name=fahrer_name)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Umhängen nicht möglich", str(exc))
            return

        for m in meldungen:
            self._log_fehler(m)
        # Die Geometrie ändert sich NICHT (dieselben Stopps in derselben Reihenfolge) – nur
        # Fahrer, Wagen und die Zeiten der Kette. Deshalb kein geometrie_neu.
        editor_mod.speichere(sol, str(pfad))
        self._lade_routen(still=True)
        self._lade_dashboard(still=True)
        # Die Karte aber schon: Sie malt die Routen in den FARBEN DER WAGEN, und die Tour hat
        # gerade den Wagen gewechselt. Ohne das zeigt sie die Farbe des vorigen Fahrers.
        self._karte_neu_aus_plan()

        text = (f"Tour {tour_id} fährt jetzt {fahrer_name}. Die Zeiten beider Fahrer sind "
                f"neu gerechnet.")
        if befunde:
            QMessageBox.warning(
                self, "Umgehängt – aber mit Befunden",
                text + "\n\nDer Schichtplan hat jetzt Befunde:\n\n• "
                + "\n• ".join(befunde[:8])
                + ("\n\n(und weitere)" if len(befunde) > 8 else "")
                + "\n\nDer Eingriff wurde nicht blockiert. Die Befunde sind zu bewerten.")
        else:
            self.log.appendPlainText(text)
            if hasattr(self, "status_label"):
                self.status_label.setText(text)

    def _karte_zeigen(self, tour_id=None) -> None:
        """Karte im Fenster anzeigen (alle Touren oder nur eine)."""
        if self.karte_view is None:
            self._oeffne("output/karte.html")
            return
        pfad = self.output_dir / "karte.html"
        if tour_id is not None:
            # NICHT nach output/ schreiben. Dort lauert der QFileSystemWatcher: Die neue Datei
            # löst „Ergebnis geändert“ aus → _ergebnis_neu_laden → _lade_routen → und das lädt
            # wieder die GESAMTkarte. Ergebnis: „Nur gewählte Tour“ sprang nach einer halben
            # Sekunde von selbst auf „alle Touren“ zurück, ohne dass jemand etwas angefasst
            # hatte. Eine Zwischendatei gehört nicht in den Ergebnisordner.
            ziel = self._ansichts_dir() / f"karte_tour_{tour_id}.html"
            if not self._erzeuge_tourkarte(tour_id, ziel):
                return
            pfad = ziel
        if not pfad.exists():
            self._log_fehler("Noch keine Karte – bitte zuerst „▶ Berechnen“.")
            return
        self._zeige_karte(pfad, f"Tour {tour_id}" if tour_id else "alle Touren")

    def _zeige_karte(self, pfad: Path, beschriftung: str) -> None:
        """Eine Karte in die Vorschau laden – und MERKEN, welche es ist.

        Ohne dieses Gedächtnis konnte der Knopf „Im Browser öffnen“ gar nicht existieren: Die
        Vorschau kennt die Auswahl (alle Touren eines Fahrers, mehrere markierte Touren), aber
        nach außen führte nur „Karte (alle Touren)“ oder „Karte nur für Tour N“. Tom sah im
        Browser deshalb immer nur EINE Route.
        """
        self.karte_aktuell = pfad
        self.karte_view.load(QUrl.fromLocalFile(str(pfad)))
        self.lbl_karte_stand.setText(f"Karte: {beschriftung}")

    def _karte_neu_aus_plan(self) -> None:
        """`output/karte.html` aus dem AKTUELLEN Plan neu bauen – nach jedem Eingriff.

        DIESE DATEI SCHRIEB NUR DIE PIPELINE. Nach einer Umplanung zeigte sie weiter den Plan
        von VORHER – und zwar auf JEDEM Weg, der zu ihr führt: der Knopf „Alle Touren“, der
        Menüpunkt „Exportieren → Karte“ und der Browser.

        Vom Betriebsleiter gemeldet (14.07.2026): „die Karte aus dem Browser zeigt nicht richtig an.
        ich habe Route 11 aufgelöst, aber in der Browserkarte wird sie noch angezeigt."

        Es reicht deshalb NICHT, eine eigene Ansichtsdatei danebenzulegen: Wer die Karte aus
        dem Exportmenü öffnet oder sie jemandem schickt, bekäme weiter den alten Plan. Die
        Karte muss dort neu entstehen, wo alle sie suchen.

        Der QFileSystemWatcher schlägt dabei an (er beobachtet `output/`) und lädt die Ansicht
        nach 400 ms neu – das ist hier richtig: Der Plan HAT sich ja geändert.
        """
        if not (self.output_dir / "tours.json").exists():
            return
        import subprocess
        ziel = self.output_dir / "karte.html"
        try:
            proc = subprocess.run(
                [sys.executable, str(self.repo_wurzel / "output-agent" / "map_export.py"),
                 "--input", str(self.output_dir / "tours.json"),
                 "--output", str(ziel)],
                cwd=str(self.repo_wurzel), capture_output=True, text=True, timeout=120)
        except Exception as exc:  # noqa: BLE001
            self._log_fehler(f"Karte konnte nicht neu gezeichnet werden: {exc}")
            return
        if proc.returncode != 0:
            self._log_fehler(
                f"Karte konnte nicht neu gezeichnet werden: "
                f"{(proc.stderr or proc.stdout).strip()[:200]}")
            return
        if self.karte_view is not None:
            self._zeige_karte(ziel, "alle Touren")

    def _karte_im_browser(self) -> None:
        """Genau das im Browser öffnen, was gerade in der Vorschau liegt.

        Der Knopf verspricht die ANSICHT, nicht „die Auswahl“ – sonst würde er lügen, sobald
        die Vorschau der Auswahl gerade nicht folgt.
        """
        pfad = getattr(self, "karte_aktuell", None) or (self.output_dir / "karte.html")
        if not Path(pfad).exists():
            self._log_fehler("Noch keine Karte – bitte zuerst „▶ Berechnen“.")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(pfad)))

    def _ansichts_dir(self) -> Path:
        """Ablage für Dinge, die nur die Ansicht braucht (Tourkarten, eingebettete Auswertung).

        Bewusst NEBEN dem Ergebnisordner: Alles, was in `output/` landet, weckt den
        Dateiwächter – und der lädt die Ansicht neu, was die gerade gezeigte Auswahl wieder
        wegwirft."""
        d = self.output_dir / "ansicht"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _erzeuge_tourkarte(self, tour_id, ziel: Path) -> bool:
        return self._erzeuge_tourkarte_mehrere([tour_id], ziel)

    def _erzeuge_tourkarte_mehrere(self, tour_ids: list, ziel: Path) -> bool:
        import subprocess
        try:
            proc = subprocess.run(
                [sys.executable, str(self.repo_wurzel / "output-agent" / "map_export.py"),
                 "--input", str(self.output_dir / "tours.json"),
                 "--nur-touren", ",".join(str(t) for t in tour_ids),
                 "--output", str(ziel)],
                cwd=str(self.repo_wurzel), capture_output=True, text=True, timeout=60)
        except Exception as exc:  # noqa: BLE001
            self._log_fehler(f"Karte konnte nicht erzeugt werden: {exc}")
            return False
        if proc.returncode != 0:
            self._log_fehler(f"Karte fehlgeschlagen: {(proc.stderr or proc.stdout).strip()}")
            return False
        return True

    def _zeige_touren_auf_karte(self, tour_ids: list) -> None:
        """Mehrere Touren gleichzeitig auf der Karte – die Auswahl des Planers oder alle Touren
        eines Fahrers."""
        if self.karte_view is None or not tour_ids:
            return
        if not (self.output_dir / "tours.json").exists():
            return
        name = "karte_auswahl_" + "_".join(str(t) for t in sorted(tour_ids)[:8])
        ziel = self._ansichts_dir() / f"{name}.html"
        if not self._erzeuge_tourkarte_mehrere(tour_ids, ziel):
            return
        self._zeige_karte(ziel, f"{len(tour_ids)} gewählte Touren")

    def _tour_kontextmenue(self, global_pos, quelle: str | None = None) -> None:
        """Rechtsklick-Menü für eine Tour – im Routen-Baum wie in der Dashboard-Tabelle.

        `quelle` sagt, AUS WELCHEM Widget der Klick kam. Ohne sie gewann immer die Auswahl im
        Baum, auch bei einem Rechtsklick in der Tabelle „Alle Touren" – und das Menü bot dann
        Eingriffe auf einer ganz anderen Tour an.
        """
        tid = self._gewaehlte_tour_id(quelle)
        menue = QMenu(self)
        if tid is None:
            menue.addAction("Erst eine Tour auswählen").setEnabled(False)
        else:
            # ZWEI VERSCHIEDENE DINGE – und der alte Name log:
            #
            # „Fahrer für Tour N zuweisen…" klang wie „diese Tour fährt jemand anders", schrieb
            # aber in daten/fahrzeuge.csv, also ans FAHRZEUG. Damit hieß JEDE Tour dieses Wagens
            # plötzlich anders – über alle vier Runden hinweg. Eine EINZELNE Runde umzuhängen
            # war unmöglich, und tour.fahrer in tours.json blieb unberührt. Der Planer griff
            # danach und wunderte sich, warum seine Umplanung nicht ging.
            sol = self._geladene_loesung() or {}
            tour = next((t for t in (sol.get("touren") or [])
                         if t.get("tour_id") == tid), {})
            wagen = tour.get("vehicle_name") or "Wagen"
            menue.addAction(f"Tour {tid} soll jemand anders fahren…",
                            lambda: self._oeffne_routen_editor(tour_id=tid, fahrer_dialog=True))
            menue.addAction(f"Fahrername von {wagen} ändern… (gilt für alle seine Runden)",
                            lambda: self._fahrer_zuweisen(tid))
            # Die Geste, die beim Einzeltour-Fahrer fehlte: Eine Tour lässt sich nicht
            # „jemandem geben“, wenn er in derselben Runde schon fährt – ein Mensch ist nicht
            # an zwei Orten. Sie muss VERTEILT werden.
            menue.addAction(f"Tour {tid} auflösen und verteilen…",
                            lambda: self._tour_aufloesen(tid))
            menue.addAction(f"Tour {tid} einkürzen (Stopps abgeben)…",
                            lambda: self._tour_einkuerzen(tid))
            menue.addAction(f"Tour {tid} mit einer anderen zusammenlegen…",
                            lambda: self._tour_zusammenlegen(tid))
            menue.addAction(f"Tour {tid}: Endzeit verschieben…",
                            lambda: self._tour_frist(tid))
            menue.addAction(f"Tour {tid} neu berechnen (Reihenfolge)",
                            lambda: self._tour_optimieren(tid))
            menue.addSeparator()
            # Die Tour aus DIESEM Menü mitgeben, nicht neu bestimmen: `_gewaehlte_tour_id()`
            # ohne Quelle würde wieder den Baum bevorzugen und ein anderes PDF öffnen als das,
            # das im Menüpunkt steht.
            menue.addAction(f"PDF-Fahrplan Tour {tid} öffnen",
                            lambda: self._pdf_gewaehlte_route(tid))
            menue.addAction(f"Karte nur für Tour {tid}",
                            lambda: self._karte_gewaehlte_route(tid))
            menue.addSeparator()
            menue.addAction("Route bearbeiten…", self._oeffne_routen_editor)
        menue.exec(global_pos)

    # ---- Rückgängig: das Sicherheitsnetz für die Planung ------------------- #
    #
    # GESICHERT WIRD DER GANZE PLAN, nicht die einzelne Aktion. Eine Umplanung ist nie ein
    # Handgriff: `tour_aufloesen` hängt Stopps um, rechnet die Zeiten mehrerer Touren neu, zieht
    # die Ketten beider Fahrer nach und schreibt den Schichtplan. Ein Undo, das davon nur die
    # Hälfte zurücknähme, wäre schlimmer als keins – er stünde vor einem Plan, den es so nie
    # gegeben hat. Ein tours.json ist ~2 MB; zwanzig Stände sind 40 MB im Speicher, und das ist
    # der Preis dafür, dass man gefahrlos ausprobieren kann.
    UNDO_TIEFE = 20

    def _undo_merken(self, was: str) -> None:
        """Den aktuellen Plan sichern, BEVOR er verändert wird."""
        pfad = self.output_dir / "tours.json"
        if not pfad.exists():
            return
        try:
            stand = pfad.read_bytes()
        except OSError as exc:
            self._log_fehler(f"Rückgängig-Punkt konnte nicht gesetzt werden: {exc}")
            return
        stapel = getattr(self, "_undo_stapel", None)
        if stapel is None:
            stapel = self._undo_stapel = []
        stapel.append((was, stand))
        del stapel[:-self.UNDO_TIEFE]        # nur die letzten N behalten
        self._undo_knopf_auffrischen()

    def _undo_knopf_auffrischen(self) -> None:
        stapel = getattr(self, "_undo_stapel", [])
        if not hasattr(self, "btn_undo"):
            return
        self.btn_undo.setEnabled(bool(stapel))
        if stapel:
            self.btn_undo.setText(f"↶ Rückgängig ({len(stapel)})")
            self.btn_undo.setToolTip(f"Nimmt zurück: {stapel[-1][0]}")
        else:
            self.btn_undo.setText("↶ Rückgängig")
            self.btn_undo.setToolTip("Nichts rückgängig zu machen.")
        if hasattr(self, "btn_ausgangszustand"):
            self.btn_ausgangszustand.setEnabled(self._ausgangszustand_pfad().exists())

    def _ausgangszustand_pfad(self) -> Path:
        """Der Plan des letzten ▶ Berechnen.

        Bewusst in `backups/` und NICHT in `output/`: Der QFileSystemWatcher beobachtet das
        Verzeichnis `output/` selbst – jede neue Datei dort löst ein Neuladen der Ansicht aus
        und würde die gerade gezeigte Auswahl wegwerfen.
        """
        d = self.output_dir / "backups"
        d.mkdir(parents=True, exist_ok=True)
        return d / "ausgangszustand.json"

    def _undo(self) -> None:
        """Den letzten Eingriff zurücknehmen."""
        stapel = getattr(self, "_undo_stapel", [])
        if not stapel:
            return
        was, stand = stapel.pop()
        try:
            from common import atomar
            atomar.schreibe_text((self.output_dir / "tours.json"),
                                 stand.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            self._log_fehler(f"Rückgängig fehlgeschlagen: {exc}")
            return
        self._nach_planaenderung()
        self._undo_knopf_auffrischen()
        self._log_zeile(f"↶ Zurückgenommen: {was}")
        self.status_label.setText(f"↶ Zurückgenommen: {was}")

    def _auf_ausgangszustand(self) -> None:
        """Alle Umplanungen verwerfen – zurück zum Plan des letzten ▶ Berechnen."""
        quelle = self._ausgangszustand_pfad()
        if not quelle.exists():
            self._log_fehler("Kein Ausgangszustand vorhanden – erst einmal ▶ Berechnen.")
            return
        n = len(getattr(self, "_undo_stapel", []))
        if QMessageBox.question(
                self, "Alle Umplanungen verwerfen?",
                f"Der Plan wird auf den Stand des letzten ▶ Berechnen zurückgesetzt.\n\n"
                f"{n} Umplanung(en) gehen dabei verloren. Die Stammdaten (auch übernommene "
                f"Zusagen) bleiben unberührt.\n\nFortfahren?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        try:
            from common import atomar
            atomar.schreibe_text(self.output_dir / "tours.json",
                                 quelle.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            self._log_fehler(f"Zurücksetzen fehlgeschlagen: {exc}")
            return
        self._undo_stapel = []
        self._nach_planaenderung()
        self._undo_knopf_auffrischen()
        self._log_zeile("⟲ Zurück auf den Plan des letzten Berechnen.")

    def _sichere_ausgangszustand_falls_noetig(self, pfad: Path) -> None:
        """Den Plan des letzten Solverlaufs festhalten – auch ohne ein ▶ Berechnen in DIESER
        Sitzung.

        `⟲ Auf den letzten Lauf zurück` blieb sonst tot: Die Datei entstand nur in
        `_nach_berechnen()`, und wer die App öffnet und gleich umplant, hat nie eine gehabt.
        (Vom Betriebsleiter gemeldet: „das mit der Rückgängig-Taste funktioniert. die ‚Auf den
        letzten Stand zurück‘ leider nicht.")

        Ein Plan OHNE `meta.manuell_bearbeitet` kommt direkt aus dem Solver – genau das ist der
        Ausgangszustand. Ein von Hand bearbeiteter ist es nicht, und dann wird auch nichts
        überschrieben: Sonst ginge der echte Ausgangspunkt beim ersten Neuladen verloren.
        """
        ziel = self._ausgangszustand_pfad()
        if ziel.exists() or not pfad.exists():
            return
        try:
            daten = json.loads(pfad.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if (daten.get("meta") or {}).get("manuell_bearbeitet"):
            return          # schon von Hand verändert – das ist kein Ausgangszustand mehr
        try:
            from common import atomar
            atomar.schreibe_text(ziel, pfad.read_text(encoding="utf-8"))
        except OSError:
            return
        self._undo_knopf_auffrischen()

    def _nach_planaenderung(self) -> None:
        """Alles neu zeichnen, was am Plan hängt – nach Undo wie nach einem Eingriff."""
        self._lade_routen(still=True)
        self._lade_dashboard(still=True)
        self._karte_neu_aus_plan()

    def _tour_zusammenlegen(self, tour_id: int) -> None:
        """Zwei Touren verschmelzen: ALLE Stopps dieser Tour gehen in EINE andere.

        Betriebsleiter: „wie kann ich die ganze Route auf Fahrer 11 verschieben? also die Route 10
        verlängern? die laufen laut Karte sogar teilweise parallel."

        „Auflösen und verteilen" streut die Stopps auf alle Touren der Runde. Wer auf der Karte
        sieht, dass zwei Touren dasselbe Gebiet abfahren, will sie ZUSAMMENLEGEN – der Umweg ist
        dann klein, und der zweite Fahrer wird ganz frei.
        """
        sol = self._geladene_loesung()
        if not sol:
            return
        tour = next((t for t in (sol.get("touren") or []) if t.get("tour_id") == tour_id), None)
        if tour is None:
            return
        from common import kennzahlen as _kz
        spielraum = {z["tour_id"]: z for z in _kz.tour_spielraum(sol)}

        # Nur Touren DERSELBEN Runde können die Stopps aufnehmen – und der Planer soll sehen,
        # welche davon überhaupt Luft hat und welche keinen Nachfolger.
        kandidaten = [t for t in (sol.get("touren") or [])
                      if t.get("runde") == tour.get("runde") and t.get("tour_id") != tour_id]
        if not kandidaten:
            QMessageBox.information(
                self, "Keine Partner-Tour",
                f"Tour {tour_id} ist die einzige Tour in Runde {tour.get('runde')}.")
            return

        beschriftung = []
        for t in sorted(kandidaten, key=lambda x: x["tour_id"]):
            z = spielraum.get(t["tour_id"], {})
            luft = f"{z['luft'] // 60} min Luft" if z.get("luft") is not None else "–"
            nachf = "ohne Nachfolger" if not z.get("folge_runde") else f"dann R{z['folge_runde']}"
            beschriftung.append(
                f"Tour {t['tour_id']} · {t.get('fahrer') or '–'} · "
                f"{len([s for s in t.get('stopps') or [] if s.get('stop_typ') == 'kunde'])} "
                f"Stopps · {luft} · {nachf}")
        wahl, ok = QInputDialog.getItem(
            self, f"Tour {tour_id} zusammenlegen",
            f"Alle Stopps von Tour {tour_id} ({tour.get('fahrer') or '–'}) gehen in eine andere "
            f"Tour derselben Runde.\n\n"
            f"Wohin?\n"
            f"(„ohne Nachfolger“ heißt: Dieser Fahrer fährt danach nichts mehr – ihn hält "
            f"niemand auf.)",
            beschriftung, 0, False)
        if not ok:
            return
        ziel_id = int(wahl.split()[1])

        spielraum_stunden = [
            ("Keine Zusage brechen", 0),
            ("bis zu 1 Stunde später", 3600),
            ("bis zu 3 Stunden später", 10800),
            ("bis zu 6 Stunden später", 21600),
        ]
        wahl2, ok2 = QInputDialog.getItem(
            self, f"Tour {tour_id} → Tour {ziel_id}",
            f"Wie viel später darf ein Kunde beliefert werden, als ihm zugesagt ist?\n"
            f"(Die Liste der betroffenen Kunden erscheint im Anschluss – mit jedem von ihnen "
            f"ist ein Gespräch nötig.)",
            [t for t, _s in spielraum_stunden], 0, False)
        if not ok2:
            return
        self._tour_aufloesen(tour_id, spielraum=dict(spielraum_stunden)[wahl2], nur_nach=ziel_id)

    def _tour_frist(self, tour_id: int) -> None:
        """Den Endtermin EINER Tour verschieben – das Zeitbudget pro Route.

        Betriebsleiter: „wenn ich theoretisch sage: Tour 10 muss erst 16 Uhr zurück sein, dann passt
        Route 11 da mit rein."

        Der Dialog zeigt VORHER, was die Tour überhaupt hergibt (Luft, Nachfolger) – denn genau
        danach entscheidet er: „Route 19 und 13 haben keinen Nachfolger und noch Platz nach
        hinten."
        """
        sol = self._geladene_loesung()
        if not sol:
            return
        from common import kennzahlen as _kz
        zeile = next((z for z in _kz.tour_spielraum(sol) if z["tour_id"] == tour_id), None)
        if zeile is None:
            return

        nachfolger = (f"Runde {zeile['folge_runde']} – die verschiebt sich mit"
                      if zeile["folge_runde"]
                      else "keine – diesen Wagen hält niemand auf")
        luft = _dauer_hm(zeile["luft"]) if zeile["luft"] is not None else "–"
        vorschlag = QTime(16, 0)
        neu, ok = QInputDialog.getText(
            self, f"Tour {tour_id}: Endzeit verschieben",
            f"Tour {tour_id} ({zeile['fahrer']}, Runde {zeile['runde']}, "
            f"{zeile['kunden']} Stopps)\n"
            f"Sie endet um {_hhmm(zeile['ende'])}.\n\n"
            f"Luft bis zur ersten gebrochenen Zusage:  {luft}\n"
            f"Nächste Tour dieses Fahrers:  {nachfolger}\n"
            f"Bis zum Ende des Arbeitstags:  {_dauer_hm(zeile['bis_feierabend'])}\n\n"
            f"Bis wann darf diese Tour laufen? (HH:MM)\n"
            f"Ihre Kunden bekommen dann eine Zusage bis zu dieser Uhrzeit – mit ihnen muss "
            f"gesprochen werden.\n"
            f"Kunden mit einer zweiten Lieferung am selben Tag bleiben gebunden: Ihre erste "
            f"Lieferung muss vor der zweiten liegen.",
            text=vorschlag.toString("HH:mm"))
        if not ok or not neu.strip():
            return
        t = QTime.fromString(neu.strip(), "HH:mm")
        if not t.isValid():
            self._log_fehler(f"„{neu}“ ist keine Uhrzeit (erwartet HH:MM).")
            return
        ziel = t.hour() * 3600 + t.minute() * 60

        from common import editor as _editor
        self._undo_merken(f"Tour {tour_id}: Endzeit {neu.strip()}")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            erg = _editor.tour_frist_setzen(sol, tour_id, ziel)
        except ValueError as exc:
            QMessageBox.warning(self, "Geht nicht", str(exc))
            return
        finally:
            if QApplication.overrideCursor() is not None:
                QApplication.restoreOverrideCursor()

        _editor.speichere(sol, self.output_dir / "tours.json")
        self._nach_planaenderung()

        zeilen = [f"Tour {tour_id} darf jetzt bis {neu.strip()} laufen.",
                  f"{len(erg['gesetzt'])} Kunden bekommen ein späteres Lieferfenster."]
        if erg["ausgenommen"]:
            zeilen.append("")
            zeilen.append(f"⚠ {len(erg['ausgenommen'])} Kunden bleiben gebunden – sie bekommen "
                          f"heute noch eine zweite Lieferung, ihre erste muss vorher da sein:")
            for name, grund in erg["ausgenommen"][:6]:
                zeilen.append(f"   • {name}")
            if len(erg["ausgenommen"]) > 6:
                zeilen.append(f"   • … und {len(erg['ausgenommen']) - 6} weitere")
            zeilen.append("")
            zeilen.append("Diese Kunden halten die Tour vorn fest. „Tour neu berechnen "
                          "(Reihenfolge)“ sortiert sie nach vorn – dann wird die neue Endzeit "
                          "zu nutzbarem Platz.")
        if erg["befunde"]:
            zeilen.append("")
            zeilen.append(f"Schichtplan: {len(erg['befunde'])} Befund(e)")
        QMessageBox.information(self, f"Tour {tour_id}: Endzeit gesetzt", "\n".join(zeilen))
        self._log_zeile(f"Tour {tour_id}: Endzeit {neu.strip()} – "
                        f"{len(erg['gesetzt'])} Kunden gelockert, "
                        f"{len(erg['ausgenommen'])} gebunden.")

    def _tour_optimieren(self, tour_id: int) -> None:
        """Die Stoppfolge EINER Tour neu ordnen – „Routen neu berechnen" aus dem Flowchart."""
        sol = self._geladene_loesung()
        if not sol:
            return
        from common import editor as _editor
        self._undo_merken(f"Tour {tour_id} neu berechnen")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            erg = _editor.tour_optimieren(sol, tour_id)
        except ValueError as exc:
            QMessageBox.warning(self, "Geht nicht", str(exc))
            return
        finally:
            if QApplication.overrideCursor() is not None:
                QApplication.restoreOverrideCursor()

        if not erg.get("verbessert"):
            QMessageBox.information(
                self, f"Tour {tour_id} neu berechnet",
                f"Keine bessere Reihenfolge gefunden – {erg.get('grund', '')}.")
            return
        _editor.speichere(sol, self.output_dir / "tours.json")
        self._nach_planaenderung()
        QMessageBox.information(
            self, f"Tour {tour_id} neu berechnet",
            f"Strecke: {erg['vorher_km']} → {erg['nachher_km']} km\n"
            f"Fahrzeit: {erg['vorher_fahrzeit'] // 60} → {erg['nachher_fahrzeit'] // 60} min\n\n"
            f"Alle Zusagen bleiben eingehalten.")
        self._log_zeile(f"Tour {tour_id} neu berechnet: {erg['vorher_km']} → "
                        f"{erg['nachher_km']} km")

    def _tour_einkuerzen(self, tour_id: int) -> None:
        """Eine Tour nur EINKÜRZEN – sie bleibt bestehen, gibt aber Stopps ab.

        „ich hatte gerade zwei Touren, die wollte ich einfach einkürzen, und drei andere
         verlängern. die Tour muss auch nicht komplett aufgelöst werden." (Betriebsleiter)

        Abgegeben werden die Stopps, die anderswo den geringsten Umweg kosten.
        """
        sol = self._geladene_loesung()
        if not sol:
            return
        tour = next((t for t in (sol.get("touren") or []) if t.get("tour_id") == tour_id), None)
        if tour is None:
            return
        kunden = [s for s in (tour.get("stopps") or []) if s.get("stop_typ") != "depot"]
        if len(kunden) < 2:
            self._log_fehler(f"Tour {tour_id} hat nur {len(kunden)} Stopp(s) – nichts abzugeben.")
            return
        n, ok = QInputDialog.getInt(
            self, f"Tour {tour_id} einkürzen",
            f"Tour {tour_id} ({tour.get('fahrer') or '–'}, Runde {tour.get('runde')}) hat "
            f"{len(kunden)} Stopps.\n\nWie viele davon soll sie abgeben?\n"
            f"(Es gehen die, die in den anderen Touren den geringsten Umweg kosten.)",
            value=min(3, len(kunden) - 1), minValue=1, maxValue=len(kunden) - 1)
        if not ok:
            return
        self._tour_aufloesen(tour_id, anzahl=n)

    def _tour_aufloesen(self, tour_id: int, anzahl: int | None = None,
                        spielraum: int | None = None,
                        nur_nach: int | None = None) -> None:
        """Eine Tour auflösen oder einkürzen: Stopps auf die anderen Touren derselben Runde.

        Toms Fall: Ein Fahrer fährt NUR diese eine Tour. Verteilt man sie, ist er frei.

        Der Dialog sagt VORHER, was passiert, und HINTERHER die ganze Wahrheit – auch wenn sie
        unbequem ist. Ein „ein Fahrer gespart“, das drei Kunden verschweigt, wäre die schlimmste
        Meldung, die diese App machen kann.
        """
        sol = self._geladene_loesung()
        if not sol:
            return
        tour = next((t for t in (sol.get("touren") or []) if t.get("tour_id") == tour_id), None)
        if tour is None:
            return
        kunden = [s for s in (tour.get("stopps") or []) if s.get("stop_typ") != "depot"]
        if not kunden:
            self._log_fehler(f"Tour {tour_id} hat keine Stopps.")
            return

        # DIE FRAGE, DIE DER PLANER WIRKLICH STELLT (Betriebsleiter, 14.07.2026):
        #   „wie ist das jetzt, wenn ich für Fahrer 9 das Zeitfenster öffne und sage: fahre mehr
        #    Kunden an, auch wenn es später wird […] bei der ich aber mit den Kunden sprechen muss."
        #
        # Ohne Spielraum bricht die Verteilung keine einzige Zusage – und meldet dann „0 von 14
        # verteilt", weil die Runde am Anschlag ist. Das ist ehrlich, aber es ist keine
        # Planungshilfe. Er WILL die Zusage lockern; er will nur wissen, WEN das trifft.
        spielraum_stunden = [
            ("Keine Zusage brechen", 0),
            ("bis zu 30 Minuten später", 1800),
            ("bis zu 1 Stunde später", 3600),
            ("bis zu 2 Stunden später", 7200),
            ("bis zu 3 Stunden später", 10800),
        ]
        was = (f"{anzahl} Stopp(s) abgeben" if anzahl is not None
               else "auflösen und verteilen")
        umfang = (f"{anzahl} der {len(kunden)} Stopps von Tour {tour_id} gehen"
                  if anzahl is not None
                  else f"Die {len(kunden)} Stopps von Tour {tour_id} gehen")
        # Beim Zusammenlegen ist der Spielraum schon gewählt – dann nicht zweimal fragen.
        if spielraum is None:
            wahl, ok = QInputDialog.getItem(
                self, f"Tour {tour_id} {was}",
                f"{umfang} auf die anderen Touren derselben Runde – "
                f"jeder dorthin, wo er den geringsten Umweg kostet.\n\n"
                f"Es entsteht dabei keine neue Fahrt: Die Wagen sind bereits unterwegs und "
                f"beladen. Das macht diesen Weg günstiger als einen weiteren Fahrer.\n\n"
                f"Wie viel später darf ein Kunde beliefert werden, als ihm zugesagt ist?\n"
                f"(Die Liste der betroffenen Kunden erscheint im Anschluss – mit jedem von "
                f"ihnen ist ein Gespräch nötig.)",
                [t for t, _s in spielraum_stunden], 0, False)
            if not ok:
                return
            spielraum = dict(spielraum_stunden)[wahl]

        from common import editor as _editor
        # ERST DEN RÜCKGÄNGIG-PUNKT, DANN DER EINGRIFF.
        self._undo_merken(f"Tour {tour_id} {was}")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            erg = _editor.tour_aufloesen(sol, tour_id, spielraum_sek=spielraum,
                                         anzahl=anzahl, nur_nach=nur_nach)
        except ValueError as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Geht nicht", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            self._log_fehler(f"Auflösen fehlgeschlagen: {exc}")
            return
        finally:
            if QApplication.overrideCursor() is not None:
                QApplication.restoreOverrideCursor()

        if erg["verteilt"]:
            _editor.speichere(sol, self.output_dir / "tours.json")
            self._lade_routen(still=True)
            self._lade_dashboard(still=True)
            # Die Karte zeigt sonst weiter den Plan von VORHER (output/karte.html schreibt nur
            # die Pipeline) – und der Browser-Knopf öffnete ihn kommentarlos.
            self._karte_neu_aus_plan()

        # Das Ergebnis – vollständig. Die Liegengebliebenen zuerst, wenn es welche gibt.
        zeilen = []
        if erg["fahrer_frei"]:
            zeilen.append(f"✔ {erg['fahrer_frei']} ist frei – er fährt heute keine Tour mehr.")
        elif erg["tour_weg"]:
            zeilen.append(f"✔ Tour {tour_id} ist aufgelöst.")
        zeilen.append(f"{len(erg['verteilt'])} von {len(kunden)} Stopps verteilt.")

        # DIE GESPRÄCHSLISTE. Sie ist der eigentliche Ertrag dieser Aktion, nicht der gesparte
        # Fahrer: Der Planer kann den Fahrer nur einsparen, WENN er diese Gespräche führt.
        # Deshalb steht sie vor dem Rest und nennt jeden Kunden mit seiner Verspätung – „eine
        # Minute" und „zwei Stunden" sind zwei verschiedene Telefonate.
        if erg.get("spaeter"):
            sp = erg["spaeter"]
            aerger = max(e["verzug"] for e in sp)
            zeilen.append("")
            zeilen.append(f"📞 {len(sp)} Kunden bekommen ihre Lieferung später, als ihnen "
                          f"zugesagt ist (bis zu {aerger // 60} min). Mit ihnen muss gesprochen "
                          f"werden – erst dann trägt diese Planung:")
            for e in sp[:12]:
                zeilen.append(f"   • {e['name']} (Tour {e['tour_id']}) – "
                              f"{e['verzug'] // 60} min später")
            if len(sp) > 12:
                zeilen.append(f"   • … und {len(sp) - 12} weitere")

        # WARUM ES NICHT GING – die Erklärung, ohne die der Planer glaubt, die App könne es
        # nicht. „ich check es nicht": Er hatte den Endtermin auf 16:00 gesetzt und verstand
        # nicht, warum trotzdem nur 2 von 14 Stopps gingen. Der Grund lag in seinen DATEN:
        # 11 der 14 Kunden bekommen heute noch eine zweite Lieferung und müssen deshalb vor dem
        # Start der nächsten Runde beliefert sein. Dagegen hilft kein Endtermin und kein
        # Spielraum – und das muss dastehen.
        g = erg.get("gebunden")
        if erg["liegen"] and g and g["gebunden"]:
            zeilen.append("")
            zeilen.append(
                f"⚠ Warum sich nicht mehr Stopps verteilen lassen: {g['gebunden']} der "
                f"{g['kunden']} Kunden dieser Tour bekommen heute noch eine zweite Lieferung. "
                f"Ihre erste muss vor {_hhmm(g['gebunden_bis'])} da sein – sonst überholt die "
                f"zweite die erste. Daran ändert weder eine spätere Endzeit noch ein Spielraum "
                f"etwas.")
            zeilen.append(f"Nur {g['frei']} Kunden dieser Tour sind zeitlich frei "
                          f"(sie werden nur einmal am Tag beliefert).")

        if erg["liegen"]:
            zeilen.append("")
            zeilen.append(f"⚠ {len(erg['liegen'])} Stopps passen in keine andere Tour – sie "
                          f"bleiben in Tour {tour_id}:")
            zeilen.append("• " + "\n• ".join(erg["liegen"][:8]))
            if len(erg["liegen"]) > 8:
                zeilen.append("(und weitere)")
            g = erg.get("grund")
            if g:
                # WORAN es liegt – das ist der Punkt, an dem der Planer verhandeln kann.
                zeilen.append("")
                zeilen.append(
                    f"Runde {g['runde']} ist am Anschlag: Ihre {g['touren']} anderen Touren "
                    f"vertragen zusammen nur {_dauer_hm(g['luft_gesamt_sek'])}, und "
                    f"{g['touren_ohne_luft']} davon haben weniger Puffer, als ein Abladen dauert "
                    f"({g['haltezeit_sek'] // 60} min). Mit mehr Spielraum für die Kunden – oder "
                    f"mehr Zeit für die Runde – geht mehr.")
        if erg["befunde"]:
            zeilen.append("")
            zeilen.append(f"Der Schichtplan hat jetzt {len(erg['befunde'])} Befund(e):")
            zeilen.append("• " + "\n• ".join(erg["befunde"][:5]))

        text = "\n".join(zeilen)
        self._log_zeile(text.replace("\n", " "))

        # DIE ZUSAGEN ÜBERNEHMEN – der Schritt, ohne den die App die eigene Entscheidung des
        # Planers als Fehler anzeigt.
        #
        # Solange die neuen Lieferzeiten nur im umgeplanten Plan stehen, misst die App weiter
        # gegen die ALTE Zusage: Sie färbt die Punkte orange, meldet „28 gebrochene Zusagen" und
        # erklärt einen Plan für unfahrbar, den der Planer gerade bewusst so gebaut hat. Und der
        # nächste Solverlauf wirft die Entscheidung ohnehin weg, weil sie nirgends steht.
        #
        # Sie gehört in die STAMMDATEN (Spalte `spielraum_min` je Kunde). Erst dort ist sie eine
        # Zusage – eine, mit der der Solver von sich aus rechnet und die jeden Neulauf überlebt.
        if erg.get("spaeter"):
            # DIE FOLGE MUSS IM DIALOG STEHEN, NICHT NUR DIE FRAGE.
            #
            # Hier stand: „Hast du mit diesen Kunden gesprochen…?" – korrekt gefragt, und
            # trotzdem die Quelle von 45 Zusagen, mit denen nie jemand gesprochen hat. Denn
            # „Ja" war der Weg, der den Plan fahrbar machte, und „Nein" derjenige, der ihn als
            # kaputt stehen ließ. Danach war der Eintrag unsichtbar: Er sank in die Stammdaten
            # und tauchte nirgends wieder auf.
            #
            # Deshalb sagt der Dialog jetzt, was der Eintrag IST (eine dauerhafte Änderung der
            # Stammdaten), wie lange er GILT (bis jemand ihn entfernt) und WO er wieder
            # auftaucht (die Liste in der Auswertung). Die Entscheidung bleibt beim Planer.
            verzug_max = max((v for *_x, v in erg["spaeter"]), default=0)
            antwort = QMessageBox.question(
                self, f"Tour {tour_id} aufgelöst – Lieferzeiten ausweiten?",
                text + "\n\n"
                "───────────────\n"
                f"{len(erg['spaeter'])} Kunden werden später beliefert als zugesagt "
                f"(bis zu {verzug_max // 60} min).\n\n"
                f"Ohne Eintrag in den Stammdaten meldet die Auswertung diese Lieferungen als "
                f"gebrochene Zusagen, und der nächste Berechnungslauf verwirft die Umplanung.\n\n"
                f"Mit Eintrag wird die Lieferzeit dieser Kunden dauerhaft ausgeweitet (Spalte "
                f"„Spielraum (min)“ in den Stammdaten). Der Solver rechnet ab dann damit – auch "
                f"in allen künftigen Läufen, bis der Wert wieder entfernt wird. Die betroffenen "
                f"Kunden stehen anschließend in der Auswertung unter „Kunden mit ausgeweiteter "
                f"Lieferzeit“ und müssen mit den Kunden abgestimmt sein.\n\n"
                f"Lieferzeiten jetzt in den Stammdaten ausweiten?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if antwort == QMessageBox.StandardButton.Yes:
                self._zusagen_uebernehmen(erg["spaeter"])
            return

        if erg["liegen"] or erg["befunde"]:
            QMessageBox.warning(self, f"Tour {tour_id} aufgelöst – mit Befunden", text)
        else:
            QMessageBox.information(self, f"Tour {tour_id} aufgelöst", text)

    def _zusagen_uebernehmen(self, spaeter: list) -> None:
        """Die ausgehandelten Lieferzeiten in die Stammdaten schreiben (Spalte `spielraum_min`).

        `spaeter` ist [(kundenname, tour_id, verzug_sek)] aus editor.tour_aufloesen().

        WAS HIER GESCHRIEBEN WIRD, ist nicht der Verzug DIESES Plans, sondern der Spielraum, den
        der Kunde künftig zugesteht: aufgerundet auf volle 5 Minuten, und NIE kleiner als das,
        was er schon hat. Sonst nähme eine zweite Umplanung ihm die Zusage wieder weg, die er in
        der ersten gegeben hat.
        """
        if not spaeter:
            return
        tab = getattr(self, "tabelle_kunden", None)
        if tab is None or tab.rowCount() == 0:
            self._log_fehler("Die Kundentabelle ist nicht geladen – nichts geändert.")
            return
        try:
            sp_nr = KUNDEN_SPALTEN.index("kundennr")
            sp_spiel = KUNDEN_SPALTEN.index("spielraum_min")
        except ValueError:
            self._log_fehler("Die Spalte „spielraum_min“ fehlt in der Kundentabelle.")
            return

        # ÜBER DIE KUNDENNUMMER, NICHT ÜBER DEN NAMEN. Namen kommen doppelt vor (gemessen:
        # „MUSTER GMBH“ steht zweimal in den Betriebsdaten) – eine ausgehandelte Zusage würde
        # sonst zusätzlich bei einem Kunden landen, mit dem nie jemand gesprochen hat.
        ohne_nr = [e["name"] for e in spaeter if not e.get("kundennr")]
        if ohne_nr:
            # Das passiert bei einer tours.json aus einem Lauf VOR dem 14.07. – dort steht die
            # Kundennummer noch nicht im Stopp. Dann lieber gar nichts ändern als das Falsche.
            QMessageBox.warning(
                self, "Zusagen nicht übernommen",
                f"Diesem Plan fehlt bei {len(ohne_nr)} Kunden die Kundennummer – er stammt aus "
                f"einem früheren Berechnen.\n\nOhne sie lassen sich die Zusagen nicht sicher "
                f"zuordnen (Kundennamen kommen doppelt vor). Bitte einmal ▶ Berechnen laufen "
                f"lassen und die Umplanung danach wiederholen.")
            return

        # Der nötige Spielraum je Kunde: der GRÖSSTE Verzug, den er in diesem Plan hat.
        noetig = {}
        for e in spaeter:
            nr = str(e["kundennr"]).strip()
            noetig[nr] = max(noetig.get(nr, 0), int(e["verzug"]))

        # Über die TABELLE gehen, nicht über die Datei: Danach speichert derselbe geprüfte Weg,
        # den auch jede Handeingabe nimmt (`_speichere_tabelle` – der schreibt die CSV GENAU nach
        # KUNDEN_SPALTEN und legt vorher eine Sicherung an). Ein zweiter CSV-Schreiber daneben
        # wäre die nächste Gelegenheit, den Kundenstamm zu verlieren.
        geaendert, nicht_gefunden = 0, set(noetig)
        # OHNE SORTIERUNG SCHREIBEN. Steht der Sortier-Indikator auf der Spalte „Spielraum“ –
        # und genau dorthin klickt der Planer, um zu sehen, WER schon einen hat –, dann sortiert
        # Qt nach jedem `setText` neu. Die Schleife läuft über Zeilennummern, überspringt dabei
        # Kunden und meldet sie anschließend als „nicht in der Kundentabelle“. Sie stehen dort
        # sehr wohl; ihre ausgehandelte Zusage wäre nur nicht gespeichert worden.
        with self._ohne_sortierung(tab):
            for r in range(tab.rowCount()):
                item = tab.item(r, sp_nr)
                name = item.text().strip() if item else ""
                if name not in noetig:
                    continue
                nicht_gefunden.discard(name)
                # Auf volle 5 Minuten aufrunden – über „37 Minuten“ spricht niemand mit einem
                # Kunden.
                minuten = -(-noetig[name] // 300) * 5
                zelle = tab.item(r, sp_spiel)
                try:
                    alt = int(float((zelle.text() if zelle else "0").replace(",", ".") or 0))
                except (TypeError, ValueError):
                    alt = 0
                if minuten > alt:
                    if zelle is None:
                        zelle = QTableWidgetItem()
                        tab.setItem(r, sp_spiel, zelle)
                    zelle.setText(str(minuten))
                    geaendert += 1

        # NICHTS GESCHRIEBEN IST NICHT DASSELBE WIE NICHTS ZU TUN.
        #
        # Hier stand die Erfolgsmeldung „Alle betroffenen Kunden haben bereits genug Spielraum“
        # VOR der Prüfung auf `nicht_gefunden`. Wurde kein einziger Kunde gefunden (falsche
        # Kundennummern, ein Plan aus einem anderen Datenstand), meldete die App genau das –
        # und der Planer, der gerade die Gespräche geführt hatte, glaubte, seine Vereinbarungen
        # stünden in den Stammdaten. Sie standen nirgends.
        if nicht_gefunden and not geaendert:
            QMessageBox.warning(
                self, "Nicht übernommen",
                f"Keiner der {len(nicht_gefunden)} betroffenen Kunden wurde in der "
                f"Kundentabelle gefunden – es wurde nichts gespeichert.\n\n"
                f"Betroffene Kundennummern:\n• "
                + "\n• ".join(sorted(nicht_gefunden)[:8])
                + ("\n• …" if len(nicht_gefunden) > 8 else ""))
            self._log_fehler(f"Spielraum nicht übernommen: {len(nicht_gefunden)} Kundennummern "
                             f"aus dem Plan stehen nicht in der Kundentabelle.")
            return

        if not geaendert:
            QMessageBox.information(
                self, "Nichts zu ändern",
                "Alle betroffenen Kunden haben in den Stammdaten bereits genug Spielraum.")
            return

        if not self._speichere_tabelle(tab, KUNDEN_SPALTEN, self.daten_dir / "kunden.csv"):
            self._log_fehler("Die Kundendaten konnten nicht gespeichert werden.")
            return
        hinweis = (f"{geaendert} Kunden haben jetzt einen Spielraum in den Stammdaten.\n\n"
                   f"Beim nächsten ▶ Berechnen rechnet der Solver damit – und kann einen Fahrer "
                   f"länger draußen lassen, statt einen zweiten loszuschicken.")
        if nicht_gefunden:
            # Ehrlich sagen, wen wir NICHT gefunden haben: Ein Kunde, dessen Zusage nicht
            # gespeichert wurde, steht sonst beim nächsten Lauf wieder als Zusagenbruch da.
            hinweis += (f"\n\n⚠ {len(nicht_gefunden)} Kundennummern aus dem Plan stehen nicht in "
                        f"der Kundentabelle und wurden nicht geändert:\n• "
                        + "\n• ".join(sorted(nicht_gefunden)[:5]))
        QMessageBox.information(self, "Zusagen übernommen", hinweis)
        self._log_zeile(f"Zusagen übernommen: {geaendert} Kunden mit Spielraum in den "
                        f"Stammdaten.")

    # ---- Start / Dashboard (nativ, kein Browser) -------------------------- #
    # Farb-Akzent des Bedien-Zentrums (heller/dunkler Modus).
    def _akzent(self) -> str:
        pal = QApplication.instance().palette()
        return "#3987e5" if pal.color(QPalette.ColorRole.Window).lightness() < 128 else "#2a78d6"

    def _baue_planung_kopf(self) -> QWidget:
        """Der Kopf des Arbeitsplatzes: Warnungen und die fünf Kennzahlen.

        Das war bis zum 14.07.2026 ein eigener Bereich („Überblick“) – eine Startseite, die
        Tom nach eigener Auskunft „gar nicht anschaut“. Die Zahlen sind trotzdem richtig;
        sie standen nur am falschen Ort. Jetzt stehen sie DORT, WO GEPLANT WIRD: über dem
        Gantt, in einer Zeile, immer im Blick.
        """
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(12, 8, 12, 6)
        v.setSpacing(8)

        self.lbl_start_status = QLabel("")
        self.lbl_start_status.setStyleSheet(
            f"color: {design.f('fg_muted')}; font-size: 12px;")
        self.lbl_start_status.setWordWrap(True)
        self.lbl_start_status.setVisible(False)   # nur zeigen, wenn es etwas zu sagen gibt
        v.addWidget(self.lbl_start_status)

        # Datenqualitäts-Hinweis: Kunden außerhalb der Kartenabdeckung (sonst versteckt).
        self.karte_offmap = QLabel("")
        self.karte_offmap.setWordWrap(True)
        self.karte_offmap.setVisible(False)
        self.karte_offmap.setStyleSheet(
            "QLabel { background: rgba(224,122,63,0.15); border: 1px solid #e07a3f; "
            "border-radius: 8px; padding: 10px 12px; font-size: 12px; }")
        v.addWidget(self.karte_offmap)

        # Vorab-Warnung: Kunden außerhalb der Kartenabdeckung (Prüfung gegen das Grenzpolygon,
        # noch vor dem Berechnen). Standardmäßig versteckt.
        self.karte_coverage_warn = QLabel("")
        self.karte_coverage_warn.setWordWrap(True)
        self.karte_coverage_warn.setVisible(False)
        self.karte_coverage_warn.setStyleSheet(
            "QLabel { background: rgba(224,122,63,0.15); border: 1px solid #e07a3f; "
            "border-radius: 8px; padding: 10px 12px; font-size: 12px; }")
        v.addWidget(self.karte_coverage_warn)

        # Die Info-Karte „Kartenmaterial“ sitzt jetzt in den Einstellungen – sie ist eine
        # Setup-Aufgabe, kein Tagesgeschäft. Auf dem Überblick bleibt nur die WARNUNG
        # (Kunden außerhalb der Abdeckung), weil die eine Entscheidung verlangt.

        # --- Ablage: Kunden ohne Lieferung ---
        # Die wichtigste Zahl der ganzen App – und sie stand bisher nirgends. Ein Kunde, den
        # der Solver wegen einer unerfüllbaren Zeitvorgabe zurückstellen musste, verschwand
        # einfach aus dem Ergebnis.
        self.karte_nicht_zugeordnet = QLabel("")
        self.karte_nicht_zugeordnet.setWordWrap(True)
        self.karte_nicht_zugeordnet.setVisible(False)
        self.karte_nicht_zugeordnet.setTextFormat(Qt.TextFormat.RichText)
        self.karte_nicht_zugeordnet.setStyleSheet(
            f"QLabel {{ background: {design.f('crit_soft')}; "
            f"border-left: 3px solid {design.f('crit')}; "
            "border-radius: 6px; padding: 10px 12px; font-size: 12px; }}")
        v.addWidget(self.karte_nicht_zugeordnet)

        # --- Fünf Kennzahlen. Jede muss eine Entscheidung auslösen können. ---
        # Vorher: neun Kacheln + drei Diagramme. Die 5-Sekunden-Frage („ist der Plan in
        # Ordnung?“) beantwortete das nicht. Was rausflog:
        #   Kundenstopps, Gesamt-Fahrzeit, Ø Strecke/Tour  – interessant, aber folgenlos.
        #   Die drei Balkendiagramme – die Zahl gehört neben das Objekt, zu dem sie gehört:
        #     Zeit-Auslastung ist jetzt ein Balken IN der Tourtabelle.
        # (Die frühere Kachel „Ø Kapazität (Füllgrad)“ ist am 13.07.2026 mit der Ladekapazität
        #  ganz entfallen – sie zeigte zuletzt ohnehin nur noch 0 %.)
        # --- Fünf Kennzahlen. Jede muss eine Entscheidung auslösen können. ---
        # Kompakt in EINER Zeile über dem Gantt: Sie beantworten die Frage, mit der man in den
        # Plan schaut („ist er in Ordnung?“) – nicht mehr und nicht weniger.
        self._kpi = {}
        kpi_grid = QGridLayout()
        kpi_grid.setSpacing(8)
        for i, (key, label, unter) in enumerate([
            ("offen", "Ohne Lieferung", "Kunden, die niemand anfährt"),
            ("probleme", "Befunde", "Zeitfenster · Tourdauer"),
            ("fahrer", "Touren / Fahrer", "Fahrten · Menschen"),
            ("strecke", "Strecke / Dauer", "gesamt"),
            ("ausl", "Ø Auslastung", "je Fahrer, vom Arbeitstag"),
        ]):
            kpi_grid.addWidget(self._kpi_kachel(key, label, unter), 0, i)
        v.addLayout(kpi_grid)
        return w

    def _baue_planung_tabellen(self) -> QWidget:
        """Unter dem Gantt: Touren · Fahrer · alle Touren im Überblick – als Reiter.

        Der FAHRER-Reiter ist der Grund, warum das hier steht: Wer einen Fahrer anwählt, sieht
        SEINE Touren auf der Karte (Tom, 14.07.2026). Und im Touren-Baum lassen sich
        mehrere Touren gleichzeitig markieren – dann liegen sie alle auf der Karte.
        """
        reiter = QTabWidget()

        # --- Touren (Baum mit Stopps) ---
        links = QWidget()
        links_lay = QVBoxLayout(links)
        links_lay.setContentsMargins(0, 0, 0, 0)
        links_lay.setSpacing(4)

        kopf_lay = QHBoxLayout()
        kopf_lay.setContentsMargins(4, 4, 4, 0)
        self.chk_nach_fahrer = QCheckBox("Nach Fahrer gruppieren")
        self.chk_nach_fahrer.setToolTip(
            "Tourenliste und Zeitachse nach Fahrer gruppieren: eine Zeile je Mensch,\n"
            "seine Touren nacheinander auf der Zeitachse. So sieht man, ob sein Tag aufgeht.")
        self.chk_nach_fahrer.toggled.connect(self._gruppierung_gewechselt)
        kopf_lay.addWidget(self.chk_nach_fahrer)
        kopf_lay.addStretch(1)
        hinweis_tab = QLabel("Mehrere Touren markieren (Strg/Umschalt) → alle auf der Karte. "
                             "Rechtsklick: PDF · Karte · bearbeiten.")
        hinweis_tab.setStyleSheet(f"color: {design.f('fg_muted')}; font-size: 11px;")
        kopf_lay.addWidget(hinweis_tab)
        links_lay.addLayout(kopf_lay)

        self.baum_routen = QTreeWidget()
        self.baum_routen.setColumnCount(5)
        self.baum_routen.setHeaderLabels(["Nr.", "Ankunft", "Typ", "Name", "Adresse"])
        self.baum_routen.setAlternatingRowColors(True)
        # MEHRFACHAUSWAHL: mehrere Touren markieren → alle liegen auf der Karte.
        self.baum_routen.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.baum_routen.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.baum_routen.customContextMenuRequested.connect(
            lambda pos: self._tour_kontextmenue(
                self.baum_routen.viewport().mapToGlobal(pos), quelle="baum"))
        self.baum_routen.itemDoubleClicked.connect(lambda *_: self._oeffne_routen_editor())
        self.baum_routen.currentItemChanged.connect(lambda *_: self._tour_gewaehlt())
        self.baum_routen.itemSelectionChanged.connect(self._auswahl_auf_karte)
        links_lay.addWidget(self.baum_routen, 1)
        reiter.addTab(links, "Touren")

        # --- Fahrer ---
        fahrer_seite = QWidget()
        f_lay = QVBoxLayout(fahrer_seite)
        f_lay.setContentsMargins(0, 0, 0, 0)
        f_lay.setSpacing(4)
        # ACHT Spalten – genau so viele, wie _fuelle_fahrer_tabelle schreibt. Harte
        # Spaltenindizes ziehen NICHT automatisch mit der Kopfzeile mit; eine
        # Spalte zu wenig, und der Auslastungsbalken landet unter „Hinweis".
        self.tabelle_fahrer = self._neue_tabelle(
            ["Fahrer", "Touren", "Von", "Bis", "Unterwegs", "Kapazität", "Auslastung",
             "Hinweis"])
        self.tabelle_fahrer.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tabelle_fahrer.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tabelle_fahrer.itemSelectionChanged.connect(self._fahrer_auf_karte)
        f_lay.addWidget(self.tabelle_fahrer, 1)
        self.lbl_fahrer_hinweis = QLabel(
            "Einen Fahrer anwählen: seine Touren des Tages liegen auf der Karte.")
        self.lbl_fahrer_hinweis.setWordWrap(True)
        self.lbl_fahrer_hinweis.setStyleSheet(
            f"color: {design.f('fg_muted')}; font-size: 11px; padding: 2px 4px;")
        f_lay.addWidget(self.lbl_fahrer_hinweis)
        reiter.addTab(fahrer_seite, "Fahrer")

        # --- Alle Touren (die Tabelle mit den Kennzahlen je Tour) ---
        alle = QWidget()
        a_lay = QVBoxLayout(alle)
        a_lay.setContentsMargins(0, 0, 0, 0)
        a_lay.setSpacing(2)
        # Trägt die beiden Zahlen, die man nicht verwechseln darf: Belieferungen und Kunden.
        # Wer nur eine davon nennt, unterschlägt die andere.
        self.lbl_touren_kopf = QLabel("")
        self.lbl_touren_kopf.setStyleSheet(
            f"color: {design.f('fg_muted')}; font-size: 11px; padding: 4px;")
        a_lay.addWidget(self.lbl_touren_kopf)
        self.tabelle_dashboard = self._neue_tabelle(TOUR_SPALTEN)
        self.tabelle_dashboard.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tabelle_dashboard.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tabelle_dashboard.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tabelle_dashboard.customContextMenuRequested.connect(
            lambda pos: self._tour_kontextmenue(
                self.tabelle_dashboard.viewport().mapToGlobal(pos), quelle="tabelle"))
        a_lay.addWidget(self.tabelle_dashboard, 1)
        reiter.addTab(alle, "Alle Touren")
        return reiter

    # ---- Karte: mehrere Touren, ein Fahrer -------------------------------- #
    def _gewaehlte_tour_ids(self) -> list:
        """ALLE im Baum markierten Touren (nicht nur die zuletzt angeklickte).

        Das ist der Unterschied zu `_gewaehlte_tour_id()`: Der Planer markiert mehrere Touren
        (Strg/Umschalt), um sie NEBENEINANDER auf der Karte zu sehen – „passt das räumlich
        überhaupt zusammen?“ ist eine Frage, die man an einer einzelnen Route nicht stellen
        kann.
        """
        ids: list = []

        def dazu(tid) -> None:
            if tid is not None and tid not in ids:
                ids.append(tid)

        def alle_darunter(knoten) -> None:
            """Ein FAHRER-Knoten trägt keine Tour-ID – seine Kinder tun es. Wer den Menschen
            anklickt, meint alle seine Touren."""
            dazu(knoten.data(0, Qt.ItemDataRole.UserRole))
            for k in range(knoten.childCount()):
                alle_darunter(knoten.child(k))

        for item in self.baum_routen.selectedItems():
            tid = item.data(0, Qt.ItemDataRole.UserRole)
            if tid is not None:
                dazu(tid)                       # eine Tour (oder ein Stopp darunter)
                continue
            if item.childCount():
                alle_darunter(item)             # ein Fahrer: alles, was er fährt
                continue
            # Ein STOPP: seine Tour steht eine Ebene höher.
            eltern = item.parent()
            while eltern is not None:
                t = eltern.data(0, Qt.ItemDataRole.UserRole)
                if t is not None:
                    dazu(t)
                    break
                eltern = eltern.parent()
        return ids

    def _auswahl_auf_karte(self) -> None:
        """Markierte Touren auf die Karte legen – eine oder mehrere."""
        ids = self._gewaehlte_tour_ids()
        if len(ids) > 1:
            self._zeige_touren_auf_karte(ids)

    def _fahrer_auf_karte(self) -> None:
        """Einen Fahrer anwählen → alle SEINE Touren des Tages liegen auf der Karte.

        Toms Wunsch (14.07.2026): „Im Reiter Planung muss es möglich sein, dass ich, wenn
        ich einen Fahrer unten anwähle, die Karte mit allen für diesen Fahrer gewählten Routen
        sehe.“ Das ist die Frage „wie weit fährt dieser Mensch heute eigentlich herum?“ – und
        sie ist an einer einzelnen Tour nicht zu beantworten.
        """
        zeilen = {i.row() for i in self.tabelle_fahrer.selectedItems()}
        if not zeilen:
            return
        namen = set()
        for r in zeilen:
            item = self.tabelle_fahrer.item(r, 0)
            if item is not None and item.text().strip():
                namen.add(item.text().strip())
        if not namen:
            return
        sol = self._geladene_loesung() or {}
        zuordnung = self._fahrer_zuordnung()
        ids = [t.get("tour_id") for t in (sol.get("touren") or [])
               if (zuordnung.get(t.get("vehicle_name", "")) or t.get("fahrer")) in namen]
        if ids:
            self._zeige_touren_auf_karte(ids)
            self.status_label.setText(
                f"Karte: {len(ids)} Tour(en) von {' · '.join(sorted(namen))}")

    # ---- Fahrer ----------------------------------------------------------- #
    def _fahrer_kern(self):
        """common/fahrer.py – Kern ohne Qt, damit er testbar bleibt."""
        if str(REPO_WURZEL) not in sys.path:
            sys.path.insert(0, str(REPO_WURZEL))
        from common import fahrer as _fahrer
        return _fahrer

    def _fahrer_kapazitaeten(self, arbeit_sek: int) -> dict:
        """{Fahrer: Kapazität} aus daten/fahrer.csv – wer weniger kann, wird kleiner gerechnet."""
        return self._fahrer_kern().lade_fahrer_kapazitaet(
            self.daten_dir / "fahrer.csv", arbeit_sek)

    # ---- Runden-Modell: die Lösung kennt Runde UND Fahrer ------------------ #
    @staticmethod
    def _hat_runden(sol) -> bool:
        """Trägt diese Lösung Runden? (Dann hat der SOLVER die Schichten gebildet – und dann
        darf die App keine nachträglichen Zeitanker mehr versprechen.)"""
        return any(t.get("runde") for t in ((sol or {}).get("touren") or []))

    def _fahrer_zuordnung(self, sol=None) -> dict:
        """{Fahrzeug: Fahrer} – die EINE Quelle für Tabelle, Baum, Zeitleiste und Auswertung.

        Im Runden-Modell steht der Fahrer in der LÖSUNG (`tour.fahrer`): Der Solver verkettet
        die Runden selbst, `daten/fahrzeuge.csv` weiß davon nichts. Ein von Hand eingetragener
        Name (CSV) schlägt den vom Solver vergebenen – sonst hieße der Mann nach jedem
        Neuladen wieder „Fahrer 3“ statt „Horst“."""
        aus_loesung = {}
        for t in ((sol or {}).get("touren") or []):
            if t.get("fahrer") and t.get("vehicle_name"):
                aus_loesung[str(t["vehicle_name"])] = str(t["fahrer"])
        aus_csv = self._fahrer_kern().lade_fahrer(self.daten_dir / "fahrzeuge.csv")
        return {**aus_loesung, **aus_csv}

    def _doppelte_fahrernamen(self, zuordnung: dict) -> dict:
        """Fährt ein Mensch zwei Wagen? {Name: [Wagen, …]} für jeden doppelt vergebenen Namen.

        WARUM DAS ZÄHLT: Der Fahrername aus `daten/fahrzeuge.csv` überschreibt den des Solvers.
        Trägt jemand denselben Namen an zwei Wagen ein, wirft die App beide Wagen zu EINEM
        Menschen zusammen – und der müsste dann zwei Touren gleichzeitig fahren. Genau das ist
        am 13.07.2026 passiert: Über den (inzwischen umbenannten) Menüpunkt „Fahrer für Tour N
        zuweisen…“ bekam Wagen 3 den Namen „Fahrer 4“, den Wagen 4 schon trug. Die Fahrer-
        tabelle zeigte danach 10 Menschen statt 11, und „Fahrer 4“ hatte eine Zeitüberschneidung
        (Tour 3 ↔ Tour 4). Die App hat den Konflikt korrekt gemeldet – aber niemand konnte
        sehen, WOHER er kam.
        """
        nach_name: dict = {}
        for wagen, name in (zuordnung or {}).items():
            if str(name).strip():
                nach_name.setdefault(str(name).strip(), []).append(str(wagen))
        return {n: sorted(w) for n, w in nach_name.items() if len(w) > 1}

    def _runden_starts(self, sol) -> list:
        """Rundenstarts der Lösung (Sekunden ab Mitternacht), sonst aus der Konfiguration.

        Aus der LÖSUNG, nicht aus der .env: Wer die Startzeiten seit dem Lauf geändert hat,
        soll trotzdem die Zeiten sehen, mit denen dieser Plan gerechnet wurde."""
        return self._runden_zeiten_der_loesung(sol, "runden_starts_sek", "START")

    def _runden_fristen(self, sol) -> list:
        """Die Rundenfristen: bis wann der KUNDE seine Ware hat (das Lieferzeit-Versprechen).

        Dieselbe Regel wie bei den Starts – aus der Lösung, sonst aus der Konfiguration. Die
        Zeitleiste zeichnet daraus die Fensterbänder; eine tours.json von VOR dem Runden-Umbau
        kennt `runden_fristen_sek` noch nicht."""
        return self._runden_zeiten_der_loesung(sol, "runden_fristen_sek", "FRIST")

    @staticmethod
    def _runden_zeiten_der_loesung(sol, meta_feld: str, env_suffix: str) -> list:
        """Die Runden-Zeiten DIESES PLANS. Nicht mit `_runden_zeiten()` verwechseln – das
        liest die eingestellten Werte aus der Oberfläche (was der nächste Lauf benutzen wird),
        diese hier liest, womit der vorliegende Plan gerechnet WURDE. Nach einer Änderung in
        den Einstellungen laufen die beiden absichtlich auseinander."""
        werte = ((sol or {}).get("meta") or {}).get(meta_feld)
        if werte:
            return [int(s) for s in werte]
        vorgabe = _config_defaults()
        aus_config = []
        for i in range(1, _max_runden() + 1):
            teile = str(vorgabe.get(f"RUNDE_{i}_{env_suffix}", "")).split(":")
            if len(teile) == 2 and teile[0].isdigit() and teile[1].isdigit():
                aus_config.append(int(teile[0]) * 3600 + int(teile[1]) * 60)
        return aus_config

    def _meta_wechsel_sek(self, sol) -> int:
        """Beladezeit zwischen zwei Touren desselben Fahrers – aus der Lösung, sonst aus dem
        Einstellungsfeld. Aus der Lösung, weil GENAU DIESER Wert die Deadlines gesetzt hat."""
        w = ((sol or {}).get("meta") or {}).get("wechselzeit_sek")
        return int(w) if w else self._wechselzeit_sek()

    def _fahrer_runden(self, sol) -> dict:
        """{Fahrername: sortierte Runden, die er fährt} – die Verkettung des Solvers."""
        runden: dict = {}
        for t in ((sol or {}).get("touren") or []):
            if t.get("fahrer") and t.get("runde"):
                runden.setdefault(str(t["fahrer"]), set()).add(int(t["runde"]))
        return {name: sorted(r) for name, r in runden.items()}

    def _tour_deadline(self, sol, tour) -> tuple:
        """(deadline_sek, naechste_runde) einer Runden-Tour: Wann muss der Wagen zurück sein,
        weil sein Fahrer die nächste Runde übernimmt? Ohne nächste Runde: (None, None)."""
        runde = tour.get("runde")
        fahrer = tour.get("fahrer")
        if not runde or not fahrer:
            return None, None
        starts = self._runden_starts(sol)
        spaeter = [r for r in self._fahrer_runden(sol).get(str(fahrer), []) if r > int(runde)]
        if not spaeter or spaeter[0] > len(starts):
            return None, None
        naechste = spaeter[0]
        return starts[naechste - 1] - self._meta_wechsel_sek(sol), naechste

    def _fahrer_gruppen(self, zeilen, arbeit, sol=None):
        fa = self._fahrer_kern()
        return fa.fahrer_gruppen(zeilen, self._fahrer_zuordnung(sol),
                                 arbeit, self._fahrer_kapazitaeten(arbeit))

    def _gruppierung_gewechselt(self, _an: bool) -> None:
        """Umschalter „Nach Fahrer gruppieren“ – Liste und Zeitleiste zusammen neu aufbauen."""
        self._lade_routen(still=True)

    def _arbeitszeit_sek(self, sol: dict) -> int:
        if str(REPO_WURZEL) not in sys.path:
            sys.path.insert(0, str(REPO_WURZEL))
        from common import kennzahlen
        return kennzahlen.arbeitszeit_sek(sol)

    def _wechselzeit_sek(self) -> int:
        """Beladezeit zwischen zwei Touren desselben Fahrers – aus den Einstellungen.

        Nicht aus config.py lesen: Das Feld kann seit dem letzten Start geändert worden sein,
        und die Schichtbildung soll mit dem rechnen, was im Fenster steht."""
        if hasattr(self, "spin_wechsel"):
            return int(self.spin_wechsel.value()) * 60
        return self._fahrer_kern().WECHSEL_SEK

    def _fuelle_fahrer_tabelle(self, gruppen, arbeit) -> None:
        tab = self.tabelle_fahrer
        with self._ohne_sortierung(tab):
            self._fuelle_fahrer_tabelle_inhalt(tab, gruppen, arbeit)
        tab.resizeColumnsToContents()

    def _fuelle_fahrer_tabelle_inhalt(self, tab, gruppen, arbeit) -> None:
        tab.setRowCount(len(gruppen))
        for r, g in enumerate(gruppen):
            touren = ", ".join(f"Tour {t['tour_id']}" for t in g["touren"]) or "—"
            zeiten = " · ".join(
                f"{_hhmm(t['start'])}–{_hhmm(t['ende'])}" for t in g["touren"])
            konflikt = bool(g["konflikte"])
            # Gegen SEINE Kapazität messen, nicht gegen den Standardtag: Wer 20 Wochenstunden
            # hat, ist nach 4 Stunden voll.
            kapa = g.get("kapazitaet_sek") or arbeit
            ueberlastet = bool(kapa) and g["summe_dauer"] > kapa and g["zugeordnet"]

            if not g["zugeordnet"]:
                hinweis = "noch keinem Fahrer zugeordnet"
            elif konflikt:
                paare = ", ".join(f"Tour {a} ↔ Tour {b}" for a, b in g["konflikte"])
                hinweis = f"⚠ Zeitüberschneidung: {paare}"
            elif ueberlastet:
                hinweis = f"⚠ über seiner Kapazität ({_dauer_hm(kapa)})"
            elif g.get("notiz"):
                hinweis = str(g["notiz"])
            else:
                hinweis = ""

            if not g["zugeordnet"]:
                kapa_text = "—"
            elif g.get("eigene_kapazitaet"):
                woche = g.get("woche_sek")
                kapa_text = (f"{_dauer_hm(kapa)}/Tag"
                             + (f"  ({woche // 3600} h/Woche)" if woche else ""))
            else:
                kapa_text = f"{_dauer_hm(kapa)}/Tag  (Standard)"

            werte = [
                QTableWidgetItem(g["name"]),
                QTableWidgetItem(touren),
                QTableWidgetItem(_hhmm(g["start"]) if g["touren"] else "—"),
                QTableWidgetItem(_hhmm(g["ende"]) if g["touren"] else "—"),
                QTableWidgetItem(_dauer_hm(g["summe_dauer"])),
                QTableWidgetItem(kapa_text),
                QTableWidgetItem(""),          # Auslastungs-Balken, siehe unten
                QTableWidgetItem(hinweis),
            ]
            werte[1].setToolTip(zeiten)
            if g.get("eigene_kapazitaet"):
                werte[5].setToolTip("Eigene Kapazität aus Stammdaten → Fahrer")
            for c, item in enumerate(werte):
                if konflikt or ueberlastet:
                    item.setForeground(QBrush(design.qcolor("crit")))
                tab.setItem(r, c, item)

            if g["zugeordnet"]:
                tab.setCellWidget(
                    r, 6, self._auslastungs_zelle(g["auslastung"],
                                                  warnen=konflikt or ueberlastet))
            else:
                tab.removeCellWidget(r, 6)
                tab.setItem(r, 6, QTableWidgetItem("—"))

    def _schreibe_fahrer(self, zuordnung: dict, vollstaendig: bool = True) -> None:
        """Fahrernamen in die Fahrzeugtabelle (und damit nach daten/fahrzeuge.csv).

        `vollstaendig` LEERT die Fahrer aller übrigen Fahrzeuge – und das ist keine Marotte,
        sondern der Fix für einen echten Fehler: Ein Name, der an einem Fahrzeug ohne Tour
        kleben bleibt, wird beim nächsten Solverlauf wieder scharf, sobald dieses Fahrzeug
        eine Tour bekommt. Genau so sammelte ein Fahrer vier Fahrzeuge ein und stand mit
        13 Stunden im Plan. Ein Vorschlag vergibt daher IMMER die ganze Spalte neu; nur die
        Einzelzuweisung von Hand (unten) rührt die anderen nicht an."""
        spalte = FAHRZEUGE_SPALTEN.index("fahrer")
        sp_name = FAHRZEUGE_SPALTEN.index("name")
        for r in range(self.tabelle_fahrzeuge.rowCount()):
            name = self._lies_zelle(self.tabelle_fahrzeuge, r, sp_name)
            if name in zuordnung:
                self.tabelle_fahrzeuge.setItem(r, spalte, QTableWidgetItem(zuordnung[name]))
            elif vollstaendig:
                self.tabelle_fahrzeuge.setItem(r, spalte, QTableWidgetItem(""))
        self._speichere_tabelle(self.tabelle_fahrzeuge, FAHRZEUGE_SPALTEN,
                                self.daten_dir / "fahrzeuge.csv", still=True)

    def _fahrer_zuweisen(self, tour_id) -> None:
        """Eine einzelne Tour von Hand einem Fahrer geben – aus der Tourliste heraus.

        Geschrieben wird an das FAHRZEUG dieser Tour (dort lebt die Zuordnung, siehe
        common/fahrer.py). Vor dem Übernehmen wird gerechnet, was der Fahrer damit an dem Tag
        hätte: Überschneidet sich die Tour mit einer, die er schon fährt, oder sprengt sie
        seinen Arbeitstag, sagt die App das VORHER – statt es hinterher rot anzustreichen."""
        import json
        sol = self._geladene_loesung()
        if not sol or tour_id is None:
            self._log_fehler("Erst eine Tour wählen.")
            return
        tour = next((t for t in sol.get("touren", []) if t.get("tour_id") == tour_id), None)
        if tour is None:
            return
        fahrzeug = tour.get("vehicle_name", "")

        if str(REPO_WURZEL) not in sys.path:
            sys.path.insert(0, str(REPO_WURZEL))
        from common import kennzahlen
        fa = self._fahrer_kern()
        zeilen = kennzahlen.tour_kennzahlen(sol)
        arbeit = kennzahlen.arbeitszeit_sek(sol)
        karte = fa.lade_fahrer(self.daten_dir / "fahrzeuge.csv")
        namen = sorted({n for n in karte.values() if n})
        aktuell = karte.get(fahrzeug, "")

        auswahl = ["(kein Fahrer)"] + namen + ["Neuer Fahrer…"]
        vorgabe = auswahl.index(aktuell) if aktuell in auswahl else 0
        wahl, ok = QInputDialog.getItem(
            self, f"Tour {tour_id} zuordnen",
            f"Tour {tour_id} · {fahrzeug} · "
            f"{_hhmm(tour.get('start_sek'))}–{_hhmm(tour.get('ende_sek'))}\n"
            f"Wer fährt diese Tour?",
            auswahl, vorgabe, False)
        if not ok:
            return
        if wahl == "Neuer Fahrer…":
            wahl, ok = QInputDialog.getText(self, "Neuer Fahrer", "Name:")
            if not ok or not wahl.strip():
                return
            wahl = wahl.strip()
        neuer = "" if wahl == "(kein Fahrer)" else wahl

        # Was hätte dieser Fahrer dann an dem Tag? (Nur prüfen, nicht verbieten.)
        if neuer:
            probe = dict(karte)
            probe[fahrzeug] = neuer
            # MIT den individuellen Kapazitäten prüfen – sonst wird Horst (4 h/Tag) gegen den
            # Standardtag (8 h) gemessen und die Warnung bleibt aus, obwohl er längst über
            # seiner Grenze ist.
            gruppe = next((g for g in fa.fahrer_gruppen(zeilen, probe, arbeit,
                                                        self._fahrer_kapazitaeten(arbeit))
                           if g["name"] == neuer), None)
            warnungen = []
            if gruppe:
                if gruppe["konflikte"]:
                    paare = ", ".join(f"Tour {a} ↔ Tour {b}" for a, b in gruppe["konflikte"])
                    warnungen.append(f"Zeitüberschneidung: {paare}")
                kapa = gruppe.get("kapazitaet_sek") or arbeit
                if kapa and gruppe["summe_dauer"] > kapa:
                    warnungen.append(
                        f"Kapazität überschritten: {_dauer_hm(gruppe['summe_dauer'])} "
                        f"von {_dauer_hm(kapa)}")
            if warnungen:
                antwort = QMessageBox.question(
                    self, "Fahrer zuweisen",
                    f"<b>{html.escape(neuer)}</b> hätte dann:<br>• "
                    + "<br>• ".join(html.escape(w) for w in warnungen)
                    + "<br><br>Trotzdem zuweisen?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No)
                if antwort != QMessageBox.StandardButton.Yes:
                    return

        # Nur DIESES Fahrzeug anfassen – die übrigen Zuordnungen bleiben, wie sie sind.
        self._schreibe_fahrer({fahrzeug: neuer}, vollstaendig=False)
        self._log_zeile(
            f"Tour {tour_id} ({fahrzeug}): Fahrer "
            + (f"„{neuer}“ zugewiesen." if neuer else "entfernt."))
        self._lade_dashboard(still=True)
        self._auswertung_nachziehen()

    def _zaehle_daten(self) -> tuple:
        """(n_kunden, n_fahrzeuge, n_sync) aus den CSV-Dateien (best effort)."""
        def zeilen(pfad: Path) -> int:
            # Über den toleranten Leser: Eine Excel-CSV (Windows-1252) warf hier einen
            # UnicodeDecodeError mitten im Fensteraufbau – gefangen wurde nur OSError.
            if str(REPO_WURZEL) not in sys.path:
                sys.path.insert(0, str(REPO_WURZEL))
            from common import csvlesen
            return csvlesen.zaehle(pfad)
        return (zeilen(self.daten_dir / "kunden.csv"),
                zeilen(self.daten_dir / "fahrzeuge.csv"),
                zeilen(self.daten_dir / "uebergabepunkte.csv"))

    def _aktualisiere_start_status(self, n_touren: int | None = None) -> None:
        """Die Statuszeile über den Kennzahlen. Sie beantwortet die drei Fragen, die die App
        bisher verschwieg: Wann wurde gerechnet? Sind die Daten seither geändert worden?
        Hat jemand von Hand eingegriffen?"""
        if not hasattr(self, "lbl_start_status"):
            return
        # Die zuletzt bekannte Tourenzahl merken: Diese Zeile wird jetzt auch nach dem
        # Speichern neu geschrieben (ohne Argument) – ohne das Merken verlöre sie dabei den
        # Zusatz „(7 Touren, Stand …)“ und behauptete, es gäbe kein Ergebnis.
        if n_touren is None:
            n_touren = getattr(self, "_letzte_tourenzahl", None)
        else:
            self._letzte_tourenzahl = n_touren
        n_k, n_f, n_s = self._zaehle_daten()
        tours = self.output_dir / "tours.json"

        teile = [f"{n_k} Kunden · {n_f} Fahrzeuge · {n_s} Übergabepunkte"]
        if tours.exists():
            import datetime as _dt
            stand = _dt.datetime.fromtimestamp(tours.stat().st_mtime).strftime("%d.%m. %H:%M")
            zahl = f"{n_touren} Touren, " if n_touren is not None else ""
            teile.append(f"Lauf vom {stand} ({zahl}Stand)")
            if self._ergebnis_veraltet():
                teile.append("⚠ Daten seither geändert – Ergebnis veraltet")
            if self._manuell_bearbeitet():
                teile.append("✎ von Hand bearbeitet")
        else:
            teile.append("noch kein Ergebnis – oben auf „▶ Berechnen“")
        teile.append(_versions_text())

        # Der Schichtplan des Runden-Modells: Wenn ein Fahrer die nächste Runde nicht mehr
        # erreicht, ist der Plan NICHT FAHRBAR. Das gehört in die Statuszeile, nicht ins Log.
        befunde = getattr(self, "_schichtplan_befunde", [])
        zeilen_text = ["  ·  ".join(teile)]
        if befunde:
            zeilen_text.append(
                f"⚠ Schichtplan: {befunde[0]}"
                + (f" (+{len(befunde) - 1} weitere)" if len(befunde) > 1 else ""))

        # EIN GANZER MENSCH FÜR EINE EINZIGE TOUR – der teuerste Befund, den die App bis heute
        # NICHT gezeigt hat. Er ist kein Regelbruch (der Plan ist fahrbar), er kostet nur einen
        # kompletten Fahrertag. Und die Kennzahl, die ihn hätte zeigen sollen, meldete für ihn
        # ausgerechnet 0:00 h Leerlauf – weil sie die Zeit ZWISCHEN Touren misst und es bei
        # einer Tour kein Dazwischen gibt.
        #
        # UND KEIN VERSPRECHEN, DAS DIE APP NICHT HALTEN KANN. Hier stand zuerst „Verteilt man
        # sie, spart das einen ganzen Fahrer." Gemessen an Toms Plan: Von den 14 Stopps
        # passte KEIN EINZIGER woanders hin – Runde 1 war am Anschlag (Puffer 0–17 min, ein
        # Abladen dauert 3 min plus Anfahrt). Der Satz war plausibel, ermutigend und falsch;
        # genau die Sorte Zahl, gegen die diese App gebaut ist. Sie nennt jetzt den BEFUND und
        # den WEG, es herauszufinden – die Ersparnis verspricht erst die Probe.
        for e in getattr(self, "_einzeltour_befunde", []):
            zeilen_text.append(
                f"👤 {e['fahrer']} fährt heute nur Tour {e['tour_id']} "
                f"({e['kunden']} Stopps, {_hhmm(e['start'])}–{_hhmm(e['ende'])}) – sonst nichts. "
                f"Ein ganzer Fahrertag für eine Tour. Rechtsklick auf die Tour → „auflösen und "
                f"verteilen“ rechnet, ob seine Stopps in die "
                f"{e['andere_touren']} anderen Touren der Runde {e['runde']} passen.")

        self.lbl_start_status.setText("\n".join(zeilen_text))
        if befunde:
            farbe = design.f("crit")
        elif getattr(self, "_einzeltour_befunde", []) or self._ergebnis_veraltet():
            farbe = design.f("warn")
        else:
            farbe = design.f("fg_muted")
        self.lbl_start_status.setStyleSheet(f"color: {farbe}; font-size: 12px;")

    def _kpi_kachel(self, key: str, label: str, unter: str = "") -> QFrame:
        """Eine Kennzahl. Der farbige Streifen links zeigt den Zustand (grau = neutral,
        rot = braucht eine Entscheidung) – Zahl allein reicht nicht, sie muss ins Auge fallen."""
        rahmen = QFrame()
        rahmen.setObjectName(f"kpi_{key}")
        rahmen.setStyleSheet(
            f"QFrame#kpi_{key} {{ background: {design.f('surface')}; "
            f"border: 1px solid {design.f('line_soft')}; "
            f"border-left: 3px solid {design.f('line')}; "
            f"border-radius: {design.RADIUS_GROSS}px; }}"
            "QLabel { border: none; background: transparent; }")
        lay = QVBoxLayout(rahmen)
        lay.setContentsMargins(13, 11, 13, 11)
        lay.setSpacing(2)

        lab = QLabel(label.upper())
        lab.setStyleSheet(
            f"color: {design.f('fg_muted')}; font-size: 10px; font-weight: 700; "
            "letter-spacing: 1px;")
        wert = QLabel("–")
        wert.setStyleSheet("font-size: 26px; font-weight: 700;")
        klein = QLabel(unter)
        klein.setStyleSheet(f"color: {design.f('fg_muted')}; font-size: 11px;")
        klein.setWordWrap(True)

        lay.addWidget(lab)
        lay.addWidget(wert)
        lay.addWidget(klein)
        self._kpi[key] = wert
        self._kpi_rahmen = getattr(self, "_kpi_rahmen", {})
        self._kpi_rahmen[key] = rahmen
        self._kpi_unter = getattr(self, "_kpi_unter", {})
        self._kpi_unter[key] = klein
        return rahmen

    def _auslastungs_zelle(self, prozent: float, warnen: bool = False) -> QWidget:
        """Balken + Zahl DANEBEN (nicht darauf).

        Qt zentriert den Text von QProgressBar über dem Balken – sobald der Balken die Zahl
        erreicht, steht graue Schrift auf orangem Grund und ist nicht mehr zu lesen. Genau
        deshalb steht die Zahl jetzt außerhalb: Sie ist immer lesbar, egal wie voll der
        Balken ist."""
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(4, 0, 4, 0)
        lay.setSpacing(8)

        balken = QProgressBar()
        balken.setRange(0, 100)
        balken.setValue(int(min(100, max(0, prozent))))
        balken.setTextVisible(False)          # die Zahl steht daneben, siehe oben
        balken.setMaximumHeight(14)
        if warnen:
            balken.setStyleSheet(
                f"QProgressBar::chunk {{ background: {design.f('crit')}; border-radius: 4px; }}")
        lay.addWidget(balken, 1)

        zahl = QLabel(f"{prozent:.0f} %")
        zahl.setMinimumWidth(42)
        zahl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        zahl.setStyleSheet(
            "font-variant-numeric: tabular-nums;"
            + (f" color: {design.f('crit')}; font-weight: 600;" if warnen else ""))
        lay.addWidget(zahl)
        return w

    def _kpi_warnen(self, key: str, warnen: bool) -> None:
        """Roter Streifen + rote Zahl, wenn die Kennzahl eine Entscheidung verlangt."""
        rahmen = getattr(self, "_kpi_rahmen", {}).get(key)
        if rahmen is None:
            return
        rand = design.f("crit") if warnen else design.f("line")
        rahmen.setStyleSheet(
            f"QFrame#kpi_{key} {{ background: {design.f('surface')}; "
            f"border: 1px solid {design.f('line_soft')}; "
            f"border-left: 3px solid {rand}; "
            f"border-radius: {design.RADIUS_GROSS}px; }}"
            "QLabel { border: none; background: transparent; }")
        self._kpi[key].setStyleSheet(
            "font-size: 26px; font-weight: 700;"
            + (f" color: {design.f('crit')};" if warnen else ""))

    def _lade_dashboard(self, still: bool = False) -> None:
        import json
        # Kennzahlen aus der gemeinsamen Quelle (identisch zum exportierten Dashboard).
        if str(REPO_WURZEL) not in sys.path:
            sys.path.insert(0, str(REPO_WURZEL))
        from common import kennzahlen
        tours = self.output_dir / "tours.json"
        if not tours.exists():
            for lab in getattr(self, "_kpi", {}).values():
                lab.setText("–")
            self.tabelle_dashboard.setRowCount(0)
            if hasattr(self, "tabelle_fahrer"):
                self.tabelle_fahrer.setRowCount(0)
            if hasattr(self, "karte_offmap"):
                self.karte_offmap.setVisible(False)
            if hasattr(self, "karte_nicht_zugeordnet"):
                self.karte_nicht_zugeordnet.setVisible(False)
            self._aktualisiere_start_status(None)
            if not still:
                self._log_zeile("Dashboard: noch kein Ergebnis – bitte „Berechnen“.")
            return
        try:
            sol = json.loads(tours.read_text(encoding="utf-8"))
        except (ValueError, OSError) as exc:
            if not still:
                self._log_fehler(f"Dashboard: {exc}")
            return

        # Datenqualitäts-Hinweis: außerhalb der Kartenabdeckung ausgeschlossene Kunden.
        offmap = (sol.get("meta") or {}).get("offmap_kunden") or []
        if offmap and hasattr(self, "karte_offmap"):
            namen = ", ".join(o.get("kundennr", "?") for o in offmap[:6])
            mehr = f" … (+{len(offmap) - 6})" if len(offmap) > 6 else ""
            self.karte_offmap.setText(
                f"⚠ {len(offmap)} Kunde(n) außerhalb der Kartenabdeckung – nicht eingeplant "
                f"({namen}{mehr}). Für diese Region einen größeren OSRM-Extrakt bauen "
                f"(siehe scripts/osrm_prepare.sh).")
            self.karte_offmap.setVisible(True)
        elif hasattr(self, "karte_offmap"):
            self.karte_offmap.setVisible(False)

        # Eine gemeinsame Quelle mit dem exportierten Dashboard (common/kennzahlen.py):
        # „Auslastung“ heißt hier wie dort Zeit-Auslastung = Tourdauer ÷ Arbeitszeit.
        # Eine Kapazitäts-Auslastung gibt es nicht mehr – es gibt keine Ladung.
        zeilen = kennzahlen.tour_kennzahlen(sol)
        arbeit = kennzahlen.arbeitszeit_sek(sol)
        summe_dauer = sum(z["dauer"] for z in zeilen)
        # `kennzahlen.fahrer_bedarf()` ist eine anonyme Bündelungs-SCHÄTZUNG („wie viele
        # bräuchte es?“), die weder Namen noch Uhrzeiten kennt. Im Runden-Modell ist sie
        # überholt – dort hat der Solver die Schichten gebaut, und `meta.fahrer_anzahl` ist
        # die echte Zahl. Sie wird deshalb NUR NOCH im Fallback für eine alte tours.json
        # gerechnet (siehe unten), nicht mehr bei jedem Laden.
        runden_modell = self._hat_runden(sol)
        fahrer_map = self._fahrer_zuordnung(sol)
        gruppen = self._fahrer_gruppen(zeilen, arbeit, sol)
        meta = sol.get("meta") or {}
        befunde = [str(b) for b in (meta.get("schichtplan_befunde") or [])]
        self._schichtplan_befunde = befunde
        # Wer fährt heute nur EINE Tour und hat sonst nichts? Matrixfrei aus tours.json –
        # darf deshalb nach jedem Eingriff neu gerechnet werden (kennzahlen.einzeltour_fahrer).
        self._einzeltour_befunde = kennzahlen.einzeltour_fahrer(sol)

        n = len(zeilen)
        km_ges = sum(z["km"] for z in zeilen)

        # Belieferungen ≠ Kunden. Ein Kunde mit bedarf 3 steht DREIMAL in der Lösung (drei
        # Runden, gleicher ref_key). Wer nur die Stopps zählt, lässt die Menschen
        # verschwinden, um die es geht – deshalb stehen hier beide Zahlen.
        kundenstopps = [s for t in sol.get("touren", []) for s in (t.get("stopps") or [])
                        if s.get("stop_typ") == "kunde"]
        n_belieferungen = len(kundenstopps)
        n_kunden = len({s.get("ref_key") for s in kundenstopps if s.get("ref_key")})
        if hasattr(self, "lbl_touren_kopf"):
            self.lbl_touren_kopf.setText(
                f"Touren — {n_belieferungen} Belieferungen an {n_kunden} Kunden"
                if n_belieferungen else "Touren")

        # --- KPI 1: Kunden ohne Lieferung. Die einzige Zahl, die einen echten Ausfall meldet.
        offen = (sol.get("meta") or {}).get("nicht_zugeordnet") or []
        self._kpi["offen"].setText(str(len(offen)))
        self._kpi_warnen("offen", bool(offen))
        self._zeige_nicht_zugeordnet(offen)

        # --- KPI 2: Probleme (Zeitfenster gerissen, Anker verletzt, Tour zu lang).
        # Quelle ist editor.pruefe() – dieselbe Prüfung wie im Routen-Editor, damit hier
        # nicht eine zweite Wahrheit entsteht.
        # `schichtplan_befunde` gehört dazu: Ein Plan, in dem ein Fahrer die nächste Runde
        # nicht rechtzeitig erreicht, ist nicht fahrbar – das ist ein Problem, kein Detail
        # im Log.
        # Und die SPÄT-HEIMKEHRER gehören dazu. Sie standen bisher NICHT in dieser Zahl:
        # Der Gantt malte dreizehn rote Warndreiecke, und darüber stand „0 Probleme · keine
        # Verletzungen“. Beide Aussagen waren für sich richtig – ein spät heimkehrender Wagen
        # bricht keine Zusage, er startet nur die Folgetour später – aber nebeneinander waren
        # sie eine Lüge. Wer ein rotes Zeichen sieht und eine grüne Null liest, glaubt der
        # Null nicht mehr.
        #
        # Deshalb zählen sie mit, ABER AUFGESCHLÜSSELT: Was die Zusagen bricht und was nur
        # etwas kostet, muss auseinanderzuhalten sein – sonst wäre die neue Zahl genauso
        # unbrauchbar wie die alte, nur andersherum.
        probleme = self._zaehle_probleme(sol)
        bilanz = kennzahlen.spaet_bilanz(sol)

        # EINE ZAHL, DIE NICHT GEMESSEN WURDE, IST KEINE NULL.
        #
        # Konnte die Prüfung nicht laufen (`None`), zeigt die Kachel „?" – nicht 0. Eine grüne
        # Null neben „keine Verletzungen" wäre hier eine Behauptung über einen ungeprüften Plan,
        # und der Planer hätte keine Möglichkeit, das zu bemerken.
        if probleme is None:
            self._kpi["probleme"].setText("?")
            self._kpi_warnen("probleme", True)
            self._kpi["probleme"].setToolTip(
                "Die Prüfung der Zusagen konnte nicht ausgeführt werden – Einzelheiten im Log. "
                "Ob dieser Plan Befunde hat, ist damit nicht bekannt.")
            self._kpi_unter["probleme"].setText("Prüfung fehlgeschlagen – siehe Log")
        else:
            harte = len(probleme) + len(befunde)
            gesamt = harte + bilanz["gesamt"]
            self._kpi["probleme"].setText(str(gesamt))
            self._kpi_warnen("probleme", bool(gesamt))

            texte = befunde + [p["text"] for p in probleme]
            if bilanz["gesamt"]:
                texte.append(self._spaet_satz(bilanz))
            if gesamt:
                self._kpi["probleme"].setToolTip("\n".join(texte[:12]))
                if harte:
                    self._kpi_unter["probleme"].setText(texte[0][:60] + "…")
                else:
                    # Kein Regelbruch – aber dreizehn Wagen kommen spät heim. Das ist die
                    # Unterscheidung, die der Planer sehen muss.
                    self._kpi_unter["probleme"].setText(
                        f"0 gebrochene Zusagen · {self._spaet_satz(bilanz)}")
            else:
                self._kpi["probleme"].setToolTip("")
                self._kpi_unter["probleme"].setText("keine Befunde")

        # --- KPI 3: Touren / Fahrer. Die Kostenfrage.
        # Im Runden-Modell steht die ECHTE Fahrerzahl in der Lösung: Der Solver hat die
        # Runden zu Schichten verkettet (Fahrer 1 fährt alle vier, Fahrer 7 nur die erste).
        # Die Bündelungs-Schätzung daneben zu stellen wäre eine zweite, falsche Wahrheit –
        # sie kennt weder Rundenstarts noch Beladezeit.
        fahrer_echt = meta.get("fahrer_anzahl")
        if runden_modell and fahrer_echt:
            self._kpi["fahrer"].setText(f"{n} · {int(fahrer_echt)}")
            self._kpi_unter["fahrer"].setText(
                f"{n} Touren · {int(fahrer_echt)} Fahrer (aus dem Runden-Modell)")
            verkettung = self._fahrer_runden(sol)
            mehrfach = sum(1 for r in verkettung.values() if len(r) > 1)
            self._kpi["fahrer"].setToolTip(
                f"{int(fahrer_echt)} Fahrer fahren {n} Touren in "
                f"{len(self._runden_starts(sol))} Runden.\n"
                f"{mehrfach} Fahrer fahren mehr als eine Runde – sie kommen zurück, laden "
                f"{self._meta_wechsel_sek(sol) // 60} min nach und fahren wieder los.\n"
                + "\n".join(
                    f"  {name}: Runde {', '.join(str(x) for x in runden)}"
                    for name, runden in sorted(verkettung.items())[:10])
                + "\nDiese Zahl kommt aus dem Solver, nicht aus einer Bündelungs-Schätzung.")
        elif n:
            # Nur für eine ALTE tours.json ohne Runden – dort gibt es keine echte Fahrerzahl.
            bedarf = kennzahlen.fahrer_bedarf(zeilen, arbeit)
            self._kpi["fahrer"].setText(f"{n} · {bedarf['fahrer_buendelung']}")
            self._kpi_unter["fahrer"].setText(
                f"{n} Fahrzeuge · {bedarf['fahrer_buendelung']} Fahrer nötig")
            self._kpi["fahrer"].setToolTip(
                f"{bedarf['fahrer_buendelung']} Fahrer statt {n} Fahrzeugen, wenn ein Fahrer "
                f"mehrere Touren hintereinander fährt.\n"
                f"Rechnerische Untergrenze: {bedarf['untergrenze']} "
                f"(Summe Tourdauern {_dauer_hm(summe_dauer)} ÷ "
                f"{_dauer_hm(arbeit)} Arbeitstag).")
        else:
            self._kpi["fahrer"].setText("–")

        # --- KPI 4 + 5: Strecke/Dauer und Auslastung.
        self._kpi["strecke"].setText(f"{km_ges:.0f} km")
        self._kpi_unter["strecke"].setText(f"{_dauer_hm(summe_dauer)} Summe Tourdauern")

        # DIE AUSLASTUNG GEHÖRT DEM MENSCHEN, NICHT DER TOUR.
        #
        # Solange ein Fahrzeug genau eine Tour fuhr, war „Tourdauer ÷ Arbeitstag" dasselbe wie
        # die Auslastung des Fahrers. Im Runden-Modell fährt EIN MENSCH bis zu vier Touren –
        # und dann sagt der Mittelwert über die Touren nichts mehr über seinen Tag. Gemessen:
        # je Tour 44 %, je Fahrer 79 %, und vier der acht Fahrer stehen bei 98–100 %.
        # Neben der Schlagzeile „8 Fahrer“ liest sich „44 %“ als „halber Tag frei“ – das
        # Gegenteil ist wahr.
        schichten = kennzahlen.fahrer_schichten(sol)
        if schichten:
            schnitt = sum(s["auslastung"] for s in schichten) / len(schichten)
            anschlag = sum(1 for s in schichten if s["auslastung"] >= 95)
            self._kpi["ausl"].setText(f"{schnitt:.0f} %")
            self._kpi_unter["ausl"].setText(
                f"je Fahrer, von {_dauer_hm(arbeit)} Arbeitstag"
                + (f" · {anschlag} am Anschlag" if anschlag else ""))
        else:
            self._kpi["ausl"].setText(
                f"{sum(z['zeit_ausl'] for z in zeilen) / n:.0f} %" if n else "–")
            self._kpi_unter["ausl"].setText(f"je Tour, von {_dauer_hm(arbeit)} Arbeitstag")

        # --- Tourtabelle: Anker und Auslastung stehen jetzt NEBEN der Tour, zu der sie
        # gehören (statt in drei eigenen Diagrammen weiter unten).
        problem_touren = {p["tour_id"] for p in probleme}
        self.tabelle_dashboard.setRowCount(n)
        for r, z in enumerate(zeilen):
            pix = QPixmap(12, 12)
            pix.fill(QColor(z["farbe"]))
            tour = next((t for t in sol.get("touren", [])
                         if t.get("tour_id") == z["tour_id"]), {})
            gesperrt = tour.get("gesperrt")

            titel = f"Tour {z['tour_id']}"
            if gesperrt:
                titel = "🔒 " + titel
            if z["tour_id"] in problem_touren:
                titel = "⚠ " + titel
            it = QTableWidgetItem(titel)
            it.setIcon(QIcon(pix))
            it.setData(Qt.ItemDataRole.UserRole, z["tour_id"])
            if z["sync"]:
                it.setToolTip("Übergabepunkt (Sync): feste Uhrzeit, nicht frei verschiebbar.")

            runde = tour.get("runde")

            it_runde = QTableWidgetItem(
                f"Runde {int(runde)}" if runde else "—")
            if runde:
                it_runde.setToolTip(
                    f"Runde {int(runde)} – Abfahrt {_hhmm(z['start'])} steht fest. "
                    f"Sie beliefert alle Kunden mit bedarf ≥ {int(runde)}.")
            else:
                it_runde.setForeground(QBrush(design.qcolor("fg_faint")))

            # Die Abfahrt setzt die RUNDE, die Rückkehr ergibt sich aus der Fahrt – deshalb
            # steht die Rückkehr grau: Sie ist gerechnet, nicht gesetzt.
            it_ab = QTableWidgetItem(_hhmm(z["start"]))
            it_an = QTableWidgetItem(_hhmm(z["ende"]))
            it_an.setForeground(QBrush(design.qcolor("fg_faint")))
            frist, naechste = self._tour_deadline(sol, tour)
            if frist is not None:
                it_an.setToolTip(
                    f"Muss bis {_hhmm(frist)} zurück sein: Der Fahrer übernimmt danach "
                    f"Runde {naechste} ({_hhmm(frist + self._meta_wechsel_sek(sol))}), "
                    f"dazwischen {self._meta_wechsel_sek(sol) // 60} min laden.")
                if (z["ende"] or 0) > frist:
                    it_an.setForeground(QBrush(design.qcolor("crit")))

            it_fahrer = QTableWidgetItem(fahrer_map.get(z["fahrzeug"], "") or "—")
            if not fahrer_map.get(z["fahrzeug"]):
                it_fahrer.setForeground(QBrush(design.qcolor("fg_faint")))
            werte = [it, it_runde, it_fahrer, QTableWidgetItem(z["fahrzeug"]),
                     it_ab, it_an,
                     QTableWidgetItem(str(z["kunden"])),
                     QTableWidgetItem(f"{z['km']:.1f} km"),
                     QTableWidgetItem(_dauer_hm(z["dauer"])),
                     QTableWidgetItem("")]      # Zeit-Auslastung: Balken-Widget, siehe unten
            for c, item in enumerate(werte):
                self.tabelle_dashboard.setItem(r, c, item)
            # Die Zeit-Auslastung als Balken NEBEN der Tour – das ersetzt das eigene
            # Balkendiagramm weiter unten. (Ein Textbalken aus █/░ scheiterte an der
            # Schriftart: die halben Blöcke rendern als Kästchen.) Der Spaltenindex kommt aus
            # TOUR_SPALTEN: Mit der neuen Spalte „Runde“ wäre eine gemerkte 9 der Balken
            # lautlos in der Spalte „Dauer“ gelandet.
            self.tabelle_dashboard.setCellWidget(
                r, TOUR_SP_AUSL, self._auslastungs_zelle(z["zeit_ausl"]))
        self.tabelle_dashboard.resizeColumnsToContents()

        # --- Fahrer: wer fährt was, und geht das zeitlich überhaupt auf?
        self._fuelle_fahrer_tabelle(gruppen, arbeit)
        fkz = self._fahrer_kern().kennzahlen(gruppen, arbeit)
        # Der Knopf „Fahrer vorschlagen…“ / „Schichten anzeigen…“ ist am 14.07.2026 entfallen.
        # Er hatte zwei Namen und zwei Leben: Gebaut hieß er „Fahrer vorschlagen“ und bündelte
        # Touren zu Schichten – eine Rechnung aus dem Modell, das im Juli gestorben ist. Beim
        # Laden einer echten Lösung benannte er sich in „Schichten anzeigen“ um und öffnete
        # einen Dialog, der dieselbe Verkettung zeigte, die längst an vier anderen Stellen
        # steht (Fahrer-Tabelle, Gantt, Schichten-Gantt der Auswertung, Kennzahl-Tooltip).
        # Im Runden-Modell BAUT der Solver die Schichten – es gibt nichts vorzuschlagen.
        # EIN MENSCH, ZWEI WAGEN – der Fehler, den man sonst nur an seiner Folge sieht.
        # Steht derselbe Name an zwei Fahrzeugen, wirft die App beide zu EINEM Fahrer zusammen;
        # der müsste dann zwei Touren gleichzeitig fahren. Die Zeitüberschneidung wurde zwar
        # gemeldet – aber niemand konnte sehen, woher sie kam.
        doppelt = self._doppelte_fahrernamen(fahrer_map)
        if doppelt:
            teile = " · ".join(f"„{n}“ steht an {' und '.join(w)}"
                               for n, w in sorted(doppelt.items()))
            self.lbl_fahrer_hinweis.setText(
                f"⚠ Ein Name, zwei Fahrzeuge: {teile}. Niemand fährt zwei Wagen gleichzeitig – "
                f"in den Stammdaten unter „Fahrer“ je Wagen einen eigenen Namen eintragen.")
            self.lbl_fahrer_hinweis.setStyleSheet(
                f"color: {design.f('crit')}; font-size: 12px;")
        elif runden_modell and befunde:
            self.lbl_fahrer_hinweis.setText(
                "⚠ Der Schichtplan geht nicht auf: " + " · ".join(befunde[:3]))
            self.lbl_fahrer_hinweis.setStyleSheet(
                f"color: {design.f('crit')}; font-size: 12px;")
        elif runden_modell:
            verkettung = self._fahrer_runden(sol)
            mehrfach = sum(1 for r in verkettung.values() if len(r) > 1)
            self.lbl_fahrer_hinweis.setText(
                f"{len(verkettung)} Fahrer für {n} Touren in "
                f"{len(self._runden_starts(sol))} Runden – {mehrfach} davon fahren mehrmals "
                f"raus ({self._meta_wechsel_sek(sol) // 60} min laden zwischen zwei Runden). "
                f"Einen Fahrer anwählen: seine Touren liegen auf der Karte.")
            self.lbl_fahrer_hinweis.setStyleSheet(
                f"color: {design.f('fg_muted')}; font-size: 12px;")
        elif fkz["ueberlastet"]:
            # Der Fall, der in der Praxis zuschlug: Ein Fahrername klebte an vier Fahrzeugen,
            # der Solver setzte alle vier ein – und der Mann stand mit 13 Stunden im Plan.
            # Der Solver kennt keine Fahrer; er verteilt Touren auf FAHRZEUGE. Deshalb muss die
            # App das hier nachrechnen und sagen, statt es hinnehmbar aussehen zu lassen.
            schlimm = max((g for g in gruppen if g["zugeordnet"]),
                          key=lambda g: g["summe_dauer"])
            self.lbl_fahrer_hinweis.setText(
                f"⚠ {fkz['ueberlastet']} Fahrer über dem Arbeitstag "
                f"(z. B. {schlimm['name']}: {_dauer_hm(schlimm['summe_dauer'])} von "
                f"{_dauer_hm(arbeit)}, {len(schlimm['touren'])} Touren). Ein Fahrer, der an "
                f"mehreren Fahrzeugen hängt, bekommt so viele Touren, wie der Solver diesen "
                f"Fahrzeugen gibt – „Fahrer vorschlagen…“ verteilt sie sauber neu.")
            self.lbl_fahrer_hinweis.setStyleSheet(
                f"color: {design.f('crit')}; font-size: 12px;")
        elif fkz["konflikte"]:
            self.lbl_fahrer_hinweis.setText(
                f"⚠ {fkz['konflikte']} Zeitüberschneidung(en): Ein Fahrer kann zwei Touren "
                f"nur nacheinander fahren. „Fahrer vorschlagen… → Schichten bilden“ staffelt "
                f"die Abfahrten – oder eine der Touren einem anderen Fahrer geben "
                f"(Rechtsklick auf die Tour).")
            self.lbl_fahrer_hinweis.setStyleSheet(
                f"color: {design.f('crit')}; font-size: 12px;")
        else:
            self.lbl_fahrer_hinweis.setText(
                f"{fkz['fahrer']} Fahrer für {n} Touren"
                + (f" · {fkz['touren_ohne_fahrer']} Tour(en) ohne Fahrer"
                   if fkz["touren_ohne_fahrer"] else "")
                + ". Der Fahrer steht in den Stammdaten am Fahrzeug (Spalte „fahrer“) – so "
                  "überlebt die Zuordnung jedes Berechnen.")
            self.lbl_fahrer_hinweis.setStyleSheet(
                f"color: {design.f('fg_muted')}; font-size: 12px;")

        self._aktualisiere_start_status(n)
        if not still:
            # Hieß bis zum 14.07. „Überblick aktualisiert“ – den Bereich „Überblick“ gibt es
            # seitdem nicht mehr. Eine Meldung, die einen Ort nennt, den es nicht gibt.
            self._log_zeile(f"Planung aktualisiert ({n} Touren).")

    def _spaet_satz(self, bilanz: dict) -> str:
        """Was die spät heimkehrenden Wagen KOSTEN – in einem Satz, mit Zahlen aus dem Plan.

        Bewusst keine Zahl aus diesem Projekt hart im Code: alles kommt aus
        `kennzahlen.spaet_bilanz(sol)`. Und bewusst die WIRKUNG statt der Ursache – „13 Wagen
        spät heim“ allein sagt einem Planer nichts, „10 Folgetouren starten später“ schon.
        """
        n = bilanz["gesamt"]
        mit = bilanz["mit_verzug"]
        if not mit:
            # Alle spät heim, aber keiner fährt danach noch – es kostet nichts.
            return f"{n} Wagen spät heim (letzte Tour des Tages – ohne Folge)"
        satz = (f"{n} Wagen spät heim → {mit} Folgetour(en) starten später, "
                f"zusammen {_dauer_hm(bilanz['verzug_summe'])}")
        if bilanz["ohne_folge"]:
            satz += f" · {bilanz['ohne_folge']} ohne Folge"
        return satz

    def _zaehle_probleme(self, sol: dict) -> list | None:
        """Verletzungen der aktuellen Lösung – aus derselben Quelle wie der Routen-Editor
        (common/editor.pruefe), damit Überblick und Editor nicht zwei Wahrheiten zeigen.

        Rückgabe: die Befunde – oder **None**, wenn die Prüfung nicht laufen konnte.

        DER UNTERSCHIED IST DER GANZE PUNKT. Hier stand `return []` im Fehlerfall, und `[]`
        heißt für jeden Leser „keine Verletzungen": Die Kennzahl zeigte 0, und über jeder Tour
        stand „✓ Keine Verletzungen in dieser Tour" in Grün – über einem Plan, den die App nie
        geprüft hatte. Es genügte eine aus Excel exportierte kunden.csv, um die Prüfung
        auszuhebeln (`editor.sync_ziele_aus_csv` las sie mit fester Kodierung).

        Eine Prüfung, die nicht prüfen kann, muss das SAGEN. „Ich weiß es nicht" ist eine
        Antwort; „alles in Ordnung" ist in diesem Fall eine Lüge.
        """
        try:
            if str(REPO_WURZEL) not in sys.path:
                sys.path.insert(0, str(REPO_WURZEL))
            from common import editor as _editor
            return _editor.pruefe(sol, _editor.sync_ziele_aus_csv(self.daten_dir))
        except Exception as exc:  # noqa: BLE001 – eine kaputte Prüfung darf die App nicht killen
            self._log_fehler(f"Prüfung der Befunde fehlgeschlagen: {exc}")
            return None

    def _zeige_nicht_zugeordnet(self, offen: list) -> None:
        """Kunden, die keine Lieferung bekommen – mit Grund. Vorher verschwanden sie
        kommentarlos aus dem Ergebnis."""
        if not hasattr(self, "karte_nicht_zugeordnet"):
            return
        if not offen:
            self.karte_nicht_zugeordnet.setVisible(False)
            return
        zeilen = []
        for k in offen[:8]:
            grund = html.escape(str(k.get("grund", "")))
            zeilen.append(f"<b>{html.escape(str(k.get('name', '?')))}</b> "
                          f"({html.escape(str(k.get('ref_key', '')))}) – {grund}")
        mehr = f"<br>… und {len(offen) - 8} weitere" if len(offen) > 8 else ""
        self.karte_nicht_zugeordnet.setText(
            f"<b>⚠ {len(offen)} Kunde(n) bekommen keine Lieferung</b><br>"
            + "<br>".join(zeilen) + mehr
            + "<br><br>Zeitfenster lockern (Reiter Stammdaten → Kunden) und neu berechnen.")
        self.karte_nicht_zugeordnet.setVisible(True)

    # ---- Kartenmaterial: Abdeckung anzeigen + nachinstallieren ------------- #
    def _osrm_data_aktuell(self) -> str:
        """Aktuell wirksamer OSRM-Extrakt: gemerkter Wert (aus .env/config), sonst Default."""
        wert = getattr(self, "_osrm_data", None)
        if wert:
            return wert
        env = _lade_env_datei(self.env_pfad)
        return env.get("OSRM_DATA") or "berlin-latest"

    def _baue_kartenmaterial_karte(self) -> QFrame:
        """Info-Karte 'Kartenmaterial': geladener Extrakt, abgedeckter Bereich, Nachinstallieren."""
        rahmen = QFrame()
        rahmen.setFrameShape(QFrame.Shape.StyledPanel)
        rahmen.setObjectName("kmcard")
        rahmen.setStyleSheet(
            "QFrame#kmcard { border: 1px solid rgba(128,128,128,0.35); border-radius: 8px; }"
            "QLabel { border: none; }")
        lay = QVBoxLayout(rahmen)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(6)

        kopf = QHBoxLayout()
        titel = QLabel("Kartenmaterial")
        titel.setStyleSheet("font-size: 15px; font-weight: 700;")
        kopf.addWidget(titel)
        kopf.addStretch(1)
        btn = QPushButton("Kartenmaterial nachinstallieren…")
        btn.setToolTip("Neuen OSRM-Extrakt herunterladen und aufbereiten")
        btn.clicked.connect(self._oeffne_nachinstall_dialog)
        kopf.addWidget(btn)
        lay.addLayout(kopf)

        self.lbl_km_extrakt = QLabel("—")
        self.lbl_km_extrakt.setWordWrap(True)
        lay.addWidget(self.lbl_km_extrakt)
        self.lbl_km_bereich = QLabel("—")
        self.lbl_km_bereich.setWordWrap(True)
        self.lbl_km_bereich.setStyleSheet("color: gray; font-size: 12px;")
        lay.addWidget(self.lbl_km_bereich)
        return rahmen

    def _aktualisiere_kartenmaterial(self) -> None:
        """Aktualisiert die Kartenmaterial-Karte und prüft Kunden außerhalb der Abdeckung."""
        if not hasattr(self, "lbl_km_extrakt"):
            return
        osrm_data = self._osrm_data_aktuell()
        self.lbl_km_extrakt.setText(f"Geladener Extrakt: <b>{html.escape(osrm_data)}</b>")

        coverage = None
        polygon = None
        try:
            if str(self.repo_wurzel) not in sys.path:
                sys.path.insert(0, str(self.repo_wurzel))
            from common import coverage as _coverage
            coverage = _coverage
            polygon = coverage.lade(osrm_data)
        except Exception as exc:  # noqa: BLE001 – GUI soll nie an der Prüfung scheitern
            self._log_fehler(f"Abdeckung konnte nicht geprüft werden: {exc}")

        if polygon is None:
            self.lbl_km_bereich.setText(
                f"Abdeckung unbekannt – kein Grenzpolygon (osrm/{html.escape(osrm_data)}.poly) "
                "gefunden. Kunden außerhalb der Karte können nicht vorab geprüft werden.")
            if hasattr(self, "karte_coverage_warn"):
                self.karte_coverage_warn.setVisible(False)
            return

        box = coverage.bbox(polygon)
        n_stuetz = sum(len(ring) for ring, _ in polygon["ringe"])
        # Geofabrik-.poly tragen oft "none" als Namen – dann den Extraktnamen zeigen.
        roh_name = str(polygon.get("name", "")).strip()
        name = html.escape(roh_name if roh_name.lower() not in ("", "none") else osrm_data)
        if box:
            sued, west, nord, ost = box
            self.lbl_km_bereich.setText(
                f"Grenze „{name}“ · {n_stuetz} Stützpunkte<br>"
                f"Abgedeckter Bereich: {sued:.3f}° N / {west:.3f}° O  bis  "
                f"{nord:.3f}° N / {ost:.3f}° O")
        else:
            self.lbl_km_bereich.setText(f"Grenze „{name}“ · {n_stuetz} Stützpunkte")

        self._zeige_coverage_warnung(self._kunden_ausserhalb(coverage, polygon))

    def _kunden_ausserhalb(self, coverage, polygon) -> list | None:
        """Kunden aus daten/kunden.csv mit Koordinaten außerhalb des Abdeckungs-Polygons.

        Rückgabe: die Kunden – oder **None**, wenn die Liste nicht gelesen werden konnte.

        ÜBER common/csvlesen.py, NICHT ÜBER open(..., "utf-8-sig"). Hier stand ein eigener
        Leser mit fester Kodierung und Komma als Trenner – dieselbe zweite Kopie, die
        `common/editor.py` an gleicher Stelle ausdrücklich verbietet. Eine aus deutschem Excel
        exportierte kunden.csv (Windows-1252 + Semikolon) sprengte ihn mit einem
        UnicodeDecodeError, den das `except OSError` NICHT fing. Auf einem Windows-Arbeitsplatz
        ist dieser Export der Regelfall, nicht der Sonderfall.

        UND `[]` WÄRE HIER DIE FALSCHE ANTWORT: Für `_zeige_coverage_warnung` heißt es „keine
        Kunden außerhalb" – die Warnung bliebe versteckt, weil die Prüfung scheiterte. Eine
        Prüfung, die nicht prüfen kann, muss das SAGEN (wie `_zaehle_probleme`).

        WANN None WIRKLICH KOMMT: nicht bei einer fremden Kodierung – `csvlesen` findet immer
        eine, weil latin-1 jede Bytefolge annimmt. Übrig bleibt der OSError: Die Datei liegt da,
        ließ sich aber nicht lesen (keine Leseberechtigung, oder von einem anderen Programm
        gesperrt – unter Windows der Excel-Fall). Gemessen, nicht vermutet.
        """
        from common import csvlesen
        pfad = self.daten_dir / "kunden.csv"
        if polygon is None or not pfad.exists():
            return []
        zeilen = csvlesen.lies(pfad)
        if not zeilen:
            # Leer oder unlesbar? Das ist der Unterschied zwischen „keine Kunden außerhalb“
            # und „ich konnte es nicht prüfen“ – und der zweite Fall darf nicht schweigen.
            return [] if csvlesen.lies_text(pfad)[0] is not None else None
        aussen: list[dict] = []
        for row in zeilen:
            lat_s = str(row.get("lat", "")).strip()
            lon_s = str(row.get("lon", "")).strip()
            if not lat_s or not lon_s:
                continue
            try:
                lat, lon = float(lat_s), float(lon_s)
            except ValueError:
                continue
            if not coverage.enthaelt(polygon, lat, lon):
                aussen.append({
                    "kundennr": str(row.get("kundennr", "")).strip(),
                    "name": str(row.get("name", "")).strip(),
                    "ort": str(row.get("ort", "")).strip(),
                })
        return aussen

    def _zeige_coverage_warnung(self, aussen: list | None) -> None:
        """Orange Warnkarte, wenn Kunden außerhalb der Kartenabdeckung liegen (sonst versteckt).

        `aussen is None` = die Kundenliste war nicht lesbar. Das ist NICHT dasselbe wie „keine
        Kunden außerhalb" und darf deshalb nicht in derselben versteckten Warnung enden.
        """
        if not hasattr(self, "karte_coverage_warn"):
            return
        if aussen is None:
            self.karte_coverage_warn.setText(
                "⚠ Ob Kunden außerhalb der Kartenabdeckung liegen, konnte nicht ermittelt "
                "werden: daten/kunden.csv ließ sich nicht lesen. Meist ist die Datei in einem "
                "anderen Programm geöffnet – dort schließen und den Bereich erneut aufrufen. "
                "Sonst die Leseberechtigung der Datei prüfen.")
            self.karte_coverage_warn.setVisible(True)
            return
        if not aussen:
            self.karte_coverage_warn.setVisible(False)
            return
        liste = "; ".join(
            " ".join(t for t in [a["kundennr"], a["name"], f"({a['ort']})" if a["ort"] else ""]
                     if t)
            for a in aussen[:8])
        mehr = f" … (+{len(aussen) - 8} weitere)" if len(aussen) > 8 else ""
        self.karte_coverage_warn.setText(
            f"⚠ {len(aussen)} Kunde(n) liegen außerhalb der Kartenabdeckung und werden beim "
            f"Berechnen aus der Optimierung ausgeschlossen: {liste}{mehr}. "
            "Für diese Region größeres Kartenmaterial nachinstallieren (Knopf oben rechts in "
            "„Kartenmaterial“) – z. B. eine größere oder zusammengeführte Region, wenn das "
            "Liefergebiet über eine Extrakt-Grenze reicht.")
        self.karte_coverage_warn.setVisible(True)

    def _oeffne_nachinstall_dialog(self) -> None:
        """Öffnet den Auswahl-Dialog und startet danach den nicht-blockierenden Lauf-Dialog."""
        dlg = KartenmaterialDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            auswahl = dlg.auswahl()
        except ValueError as exc:
            self._log_fehler(f"Kartenmaterial: {exc}")
            QMessageBox.warning(self, "Ungültige Region", str(exc))
            return
        self._log_zeile(f"Kartenmaterial: starte Aufbereitung „{auswahl['name']}“ …")
        lauf = KartenmaterialLaufDialog(self.repo_wurzel, auswahl, self, self._setze_osrm_data)
        # Referenz halten, sonst räumt der Garbage Collector Dialog + QProcess mitten im Lauf ab.
        self._nachinstall_dialog = lauf
        lauf.finished.connect(lambda *_: self._aktualisiere_kartenmaterial())
        lauf.show()

    def _setze_osrm_data(self, name: str) -> None:
        """Trägt OSRM_DATA in die .env ein, ohne die übrigen (verwalteten) Werte zu zerstören."""
        self._osrm_data = name
        if self._speichere_env(still=True):
            self._log_zeile(f"OSRM_DATA={name} in {self.env_pfad} eingetragen.")
        self._aktualisiere_kartenmaterial()

    # ---- Werte laden / sammeln / speichern (.env) ------------------------- #
    def _lade_werte(self) -> None:
        """Vorbelegen: Defaults aus config.py, dann .env-Werte mit Vorrang."""
        werte = _config_defaults()
        werte.update(_lade_env_datei(self.env_pfad))  # .env hat Vorrang

        self.feld_depot_name.setText(str(werte["DEPOT_NAME"]))
        self.spin_lat.setValue(_als_float(werte["DEPOT_LAT"], 52.52000))
        self.spin_lon.setValue(_als_float(werte["DEPOT_LON"], 13.40500))

        # TOUR_START hat kein eigenes Feld mehr – es folgt „Runde 1 Start“ (siehe unten).
        for i, feld in enumerate(self.felder_runde, start=1):
            vorgabe = [QTime(6, 30), QTime(9, 30), QTime(11, 45), QTime(15, 0)][i - 1]
            zeit = QTime.fromString(str(werte.get(f"RUNDE_{i}_START", "")), "HH:mm")
            feld.setTime(zeit if zeit.isValid() else vorgabe)
        for i, feld in enumerate(self.felder_frist, start=1):
            vorgabe = [QTime(9, 15), QTime(11, 30), QTime(14, 45), QTime(16, 30)][i - 1]
            zeit = QTime.fromString(str(werte.get(f"RUNDE_{i}_FRIST", "")), "HH:mm")
            feld.setTime(zeit if zeit.isValid() else vorgabe)
        # Bezugspunkt für „2:45 h statt 2:00 h“, solange kein Lauf vorliegt: der Stand, mit
        # dem die Seite geladen wurde.
        self._runden_basis_env = self._runden_zeiten()
        self._runden_basis = self._runden_basis_env

        modus = str(werte.get("RUECKKEHR_MODUS", "weich")).strip()
        self.radio_modus.get(modus if modus in self.radio_modus else "weich").setChecked(True)

        anteil = int(round(_als_float(werte.get("PRIO_ANTEIL", 0.6), 0.6) * 100))
        self.spin_prio_anteil.setValue(min(100, max(10, anteil)))
        quelle = str(werte.get("PRIO_QUELLE", "bedarf")).strip()
        idx = self.combo_prio_quelle.findData(quelle)
        self.combo_prio_quelle.setCurrentIndex(idx if idx >= 0 else 0)

        self.spin_haltezeit.setValue(_als_int(werte["HALTEZEIT_MIN"], 3))
        self.spin_tourdauer.setValue(_als_float(werte["MAX_TOURDAUER_H"], 8.0))
        self.spin_arbeitszeit.setValue(_als_float(werte["ARBEITSZEIT_H"], 8.0))
        self.spin_wechsel.setValue(_als_int(werte.get("WECHSELZEIT_MIN", 15), 15))
        self.spin_solver_zeit.setValue(_als_int(werte["SOLVER_LIMIT_TIME_S"], 180))
        self.spin_time_factor.setValue(_als_float(werte["TIME_FACTOR"], 1.0))
        # OSRM_DATA hat kein eigenes Eingabefeld: nur gemerkt (Anzeige + .env-Erhalt).
        self._osrm_data = (str(werte.get("OSRM_DATA", "")).strip() or "berlin-latest")

    def _sammle_werte(self) -> dict:
        """Liest die Felder als {SCHLUESSEL: wert(str)} in .env-Schreibform."""
        runden = {f"RUNDE_{i}_START": feld.time().toString("HH:mm")
                  for i, feld in enumerate(self.felder_runde, start=1)}
        runden.update({f"RUNDE_{i}_FRIST": feld.time().toString("HH:mm")
                       for i, feld in enumerate(self.felder_frist, start=1)})
        return {
            "DEPOT_NAME": self.feld_depot_name.text().strip(),
            "DEPOT_LAT": f"{self.spin_lat.value():.6f}",
            "DEPOT_LON": f"{self.spin_lon.value():.6f}",
            # TOUR_START hat kein eigenes Feld mehr: Es IST der Start der ersten Runde. So kann
            # es nie wieder von „Runde 1 Start“ abweichen (die 06:00/06:30-Falle). Der Wert
            # bleibt in der .env, weil der Fallback-Pfad (Plan ohne Runden) ihn liest.
            "TOUR_START": (self.felder_runde[0].time().toString("HH:mm")
                           if self.felder_runde else "06:30"),
            **runden,
            "RUECKKEHR_MODUS": self._modus_wert(),
            "PRIO_ANTEIL": f"{self.spin_prio_anteil.value() / 100:.2f}",
            "PRIO_QUELLE": str(self.combo_prio_quelle.currentData() or "bedarf"),
            "HALTEZEIT_MIN": str(self.spin_haltezeit.value()),
            "MAX_TOURDAUER_H": f"{self.spin_tourdauer.value():.1f}",
            "ARBEITSZEIT_H": f"{self.spin_arbeitszeit.value():.1f}",
            "WECHSELZEIT_MIN": str(self.spin_wechsel.value()),
            "SOLVER_LIMIT_TIME_S": str(self.spin_solver_zeit.value()),
            "TIME_FACTOR": f"{self.spin_time_factor.value():.2f}",
            "OSRM_DATA": getattr(self, "_osrm_data", None) or "berlin-latest",
        }

    def _fremde_env_zeilen(self) -> list:
        """Schlüssel aus der .env, die die GUI NICHT verwaltet (z. B. OFFMAP_SNAP_MAX_M,
        SNAP_WARN_M, COVERAGE_PRUEFEN, DB_*). Sie müssen erhalten bleiben – vorher hat
        das Speichern der Einstellungen sie stillschweigend gelöscht."""
        if not self.env_pfad.exists():
            return []
        behalten = []
        try:
            for roh in self.env_pfad.read_text(encoding="utf-8").splitlines():
                zeile = roh.strip()
                if not zeile or zeile.startswith("#") or "=" not in zeile:
                    continue
                schluessel = zeile.split("=", 1)[0].strip()
                if schluessel not in ENV_SCHLUESSEL:
                    behalten.append(roh.rstrip())
        except OSError:
            return []
        return behalten

    def _speichere_env(self, still: bool = False) -> bool:
        """Schreibt die ENV_SCHLUESSEL als KEY=VALUE in die .env und BEHÄLT dabei alle
        übrigen, von Hand gesetzten Schlüssel (die GUI kennt nicht jeden Parameter)."""
        werte = self._sammle_werte()
        fremd = self._fremde_env_zeilen()
        jetzt = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        zeilen = [
            "# von der GUI erzeugt (OpenTour – Daten & Ergebnisse)",
            f"# {jetzt}",
            "",
        ]
        bereinigt = []
        for schluessel in ENV_SCHLUESSEL:
            roh = str(werte[schluessel])
            sicher = _env_wert_sicher(roh)
            if sicher != roh:
                bereinigt.append(schluessel)
            zeilen.append(f"{schluessel}={sicher}")
        if bereinigt:
            self._log_fehler(
                "Zeilenumbrüche/Steuerzeichen aus " + ", ".join(bereinigt) + " entfernt "
                "(verhindert eingeschleuste zusätzliche .env-Zeilen)."
            )
        if fremd:
            zeilen += ["", "# von Hand gesetzt – von der GUI unverändert übernommen"]
            zeilen += fremd
        try:
            self.env_pfad.write_text("\n".join(zeilen) + "\n", encoding="utf-8")
            if not still:
                hinweis = f" ({len(fremd)} eigene Einträge erhalten)" if fremd else ""
                self._log_zeile(f"Einstellungen gespeichert: {self.env_pfad}{hinweis}")
            return True
        except Exception as exc:  # noqa: BLE001
            self._log_fehler(f"Konnte .env nicht schreiben: {exc}")
            return False

    # ---- Tabellen: Zellen lesen / Zeilen bearbeiten ----------------------- #
    def _lies_zelle(self, tabelle: QTableWidget, r: int, c: int) -> str:
        """Zellinhalt als Text.

        Der Zweig für die alte Split-COMBOBOX steht noch da, weil eine alte Sitzung eine
        Tabelle mit Zell-Widgets hinterlassen haben könnte – neu gebaut wird keine mehr.
        """
        w = tabelle.cellWidget(r, c)
        if isinstance(w, QComboBox):
            return "ja" if w.currentText() == "ja" else ""
        item = tabelle.item(r, c)
        return item.text().strip() if item is not None else ""

    # Die Spalte `split` war eine Auswahlbox IN der Tabelle. Sie ist es nicht mehr – aus zwei
    # Gründen, die beide Daten gekostet hätten:
    #
    #  1. MAUSRAD. Eine Combo nimmt das Rad an, sobald der Zeiger darüber steht – ohne Klick,
    #     ohne Fokus. Wer durch die Kundenliste scrollt, kippt sie. GENAU SO PASSIERT
    #     (13.07.2026): Kunde 100001 (MAX MUSTERMANN) stand plötzlich mit `split = ja` in
    #     daten/kunden.csv. Aufgefallen nur, weil eine Prüfsumme lief.
    #  2. SORTIEREN. QTableWidget verschiebt beim Sortieren die ITEMS – aber NICHT die
    #     Zell-Widgets. Die Combo bliebe in Zeile 3 stehen, während dort ein anderer Kunde
    #     hinrutscht. Seit die Kopfzeile sortiert, wäre das eine lautlose
    #     Zuweisung des `ja` an einen Fremden.
    #
    # Die Spalte BLEIBT in KUNDEN_SPALTEN und damit in der CSV – wer sie dort entfernt, löscht
    # sie beim nächsten Speichern aus der Datei. Sie ist nur noch eine gewöhnliche Textzelle,
    # und da Split/Sync abgeschaltet sind, hat sie ohnehin keine Wirkung mehr.

    def _fuege_kunde_zeile(self, werte: dict | None = None) -> None:
        """Fügt eine Kundenzeile hinzu."""
        werte = werte or {}
        with self._ohne_sortierung(self.tabelle_kunden):
            r = self.tabelle_kunden.rowCount()
            self.tabelle_kunden.insertRow(r)
            for c, sp in enumerate(KUNDEN_SPALTEN):
                self.tabelle_kunden.setItem(
                    r, c, QTableWidgetItem(_txt(werte.get(sp, ""))))

    def _kunde_hinzufuegen(self) -> None:
        self._fuege_kunde_zeile()

    def _zeile_hinzufuegen(self, tabelle: QTableWidget, spalten: list[str]) -> None:
        with self._ohne_sortierung(tabelle):
            r = tabelle.rowCount()
            tabelle.insertRow(r)
            for c in range(len(spalten)):
                tabelle.setItem(r, c, QTableWidgetItem(""))
        self._tabelle_geaendert()

    def _markierte_loeschen(self, tabelle: QTableWidget) -> None:
        rows = sorted({idx.row() for idx in tabelle.selectedIndexes()}, reverse=True)
        if not rows:
            self._log_fehler("Keine Zeile markiert.")
            return
        # Seit die „Speichern“-Knöpfe weg sind, wird automatisch geschrieben – Löschen ist
        # damit endgültig. Deshalb hier nachfragen (und in _speichere_tabelle eine .bak-Kopie).
        antwort = QMessageBox.question(
            self, "Zeilen löschen?",
            f"{len(rows)} Zeile(n) werden gelöscht und beim nächsten Speichern aus der "
            "CSV-Datei entfernt.\n\nFortfahren?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel)
        if antwort != QMessageBox.StandardButton.Yes:
            return
        for r in rows:
            tabelle.removeRow(r)
        # removeRow feuert KEIN itemChanged – ohne das hier bliebe die Löschung ungespeichert.
        self._tabelle_geaendert()
        self._log_zeile(f"{len(rows)} Zeile(n) entfernt.")

    # ---- Tabellen: CSV laden / speichern ---------------------------------- #
    def _lies_csv(self, pfad: Path) -> list[dict]:
        """CSV lesen – auch, wenn sie aus Excel kommt (common/csvlesen.py).

        DAS IST EIN SICHERHEITSNETZ, KEIN KOMFORT. Vorher galt: UTF-8, Komma. Eine aus
        deutschem Excel exportierte Datei ist Windows-1252 und semikolongetrennt – und beides
        endete im Datenverlust: Die Tabelle blieb leer (oder voll leerer Zeilen), und das
        automatische Speichern schrieb sie über die Datei. Kundenstamm weg, ohne einen einzigen
        Klick. Was hier NICHT gelesen werden kann, merkt sich `self._lesefehler` – und
        `_speichere_tabelle` weigert sich dann, die Datei zu überschreiben."""
        self._lesefehler = getattr(self, "_lesefehler", set())
        self._lesefehler.discard(pfad.name)
        if not pfad.exists():
            return []
        if str(REPO_WURZEL) not in sys.path:
            sys.path.insert(0, str(REPO_WURZEL))
        from common import csvlesen

        text, kodierung = csvlesen.lies_text(pfad)
        if text is None:
            self._lesefehler.add(pfad.name)
            self._log_fehler(
                f"{pfad.name} ist in keiner bekannten Kodierung lesbar – die Datei wird nicht "
                f"überschrieben. Bitte als UTF-8-CSV neu speichern.")
            return []
        if kodierung != "utf-8-sig":
            self._log_zeile(f"{pfad.name}: als {kodierung} gelesen (kein UTF-8 – vermutlich aus "
                            f"Excel). Beim Speichern wird auf UTF-8 umgestellt.")
        if csvlesen.trennzeichen(text) == ";":
            self._log_zeile(f"{pfad.name}: semikolongetrennt (deutsches Excel) – beim Speichern "
                            f"wird auf Komma umgestellt.")
        return csvlesen.lies(pfad)

    def _lade_tabelle_csv(self, tabelle: QTableWidget, spalten: list[str],
                          pfad: Path) -> int:
        rows = self._lies_csv(pfad)
        with self._ohne_sortierung(tabelle):
            tabelle.setRowCount(0)
            for row in rows:
                r = tabelle.rowCount()
                tabelle.insertRow(r)
                for c, sp in enumerate(spalten):
                    tabelle.setItem(r, c, QTableWidgetItem(_txt(row.get(sp, ""))))
        tabelle.resizeColumnsToContents()
        self._filter_erneut_anwenden(tabelle)
        return len(rows)

    def _lade_alle_tabellen(self, still: bool = True) -> None:
        # Befüllen löst itemChanged aus – das ist KEINE Nutzeränderung und darf die Tabelle
        # nicht als „nicht gespeichert“ markieren.
        self._laedt_tabellen = True
        try:
            n_k = self._lade_tabelle_csv(self.tabelle_kunden, KUNDEN_SPALTEN,
                                         self.daten_dir / "kunden.csv")
            n_f = self._lade_tabelle_csv(self.tabelle_fahrzeuge, FAHRZEUGE_SPALTEN,
                                         self.daten_dir / "fahrzeuge.csv")
            n_s = self._lade_tabelle_csv(self.tabelle_sync, SYNC_SPALTEN,
                                         self.daten_dir / "uebergabepunkte.csv")
            # daten/fahrer.csv ist optional – fehlt sie, bleibt die Tabelle leer und es gilt
            # überall die allgemeine Arbeitszeit.
            n_fa = self._lade_tabelle_csv(self.tabelle_fahrer_stamm, FAHRER_SPALTEN,
                                          self.daten_dir / "fahrer.csv")
        finally:
            self._laedt_tabellen = False
        self._dirty_tabellen = False
        self._aktualisiere_zustand()
        if not still:
            self._log_zeile(
                f"Daten geladen: {n_k} Kunden, {n_f} Fahrzeuge, {n_fa} Fahrer, "
                f"{n_s} Übergabepunkte."
            )

    def _speichere_tabelle(self, tabelle: QTableWidget, spalten: list[str],
                           pfad: Path, still: bool = False) -> bool:
        # Was nicht gelesen werden konnte, wird nicht überschrieben. Sonst schreibt das
        # automatische Speichern eine leere Tabelle über eine Datei, die nur eine ungewohnte
        # Kodierung hatte – und der Kundenstamm ist weg, ohne dass jemand etwas angeklickt hat.
        if pfad.name in getattr(self, "_lesefehler", set()):
            self._log_fehler(
                f"{pfad.name} wurde nicht geschrieben: Die Datei war beim Laden unlesbar, "
                f"die Tabelle ist deshalb leer. Erst die Datei reparieren.")
            return False
        try:
            pfad.parent.mkdir(parents=True, exist_ok=True)
            # Sicherungskopie des letzten Stands. Ohne die „Speichern“-Knöpfe schreibt die App
            # von selbst – ein versehentliches Löschen wäre sonst unwiderruflich.
            if pfad.exists():
                try:
                    (pfad.parent / (pfad.name + ".bak")).write_bytes(pfad.read_bytes())
                except OSError as exc:
                    self._log_fehler(f"Sicherungskopie von {pfad.name} fehlgeschlagen: {exc}")
            with open(pfad, "w", encoding="utf-8", newline="") as fh:
                # lineterminator="\n" ist NICHT Kosmetik. csv.writer schreibt per Default CRLF –
                # und dann meldet `git diff` JEDE Zeile der Datei als geändert, auch wenn nur
                # ein Feld anders ist. Genau so blieb unbemerkt, dass „Wagen 3" den Fahrernamen
                # „Fahrer 4" bekommen hatte: Die eine echte Änderung ging in 15 Zeilen
                # Zeilenenden-Rauschen unter. Eine Diff, die immer alles zeigt, zeigt nichts.
                writer = csv.writer(fh, lineterminator="\n")
                writer.writerow(spalten)
                for r in range(tabelle.rowCount()):
                    writer.writerow([self._lies_zelle(tabelle, r, c)
                                     for c in range(len(spalten))])
            if not still:
                self._log_zeile(f"Gespeichert: {pfad} ({tabelle.rowCount()} Zeilen).")
            return True
        except Exception as exc:  # noqa: BLE001
            self._log_fehler(f"Konnte {pfad.name} nicht schreiben: {exc}")
            return False

    def _speichere_kunden(self) -> bool:
        ok = self._speichere_tabelle(self.tabelle_kunden, KUNDEN_SPALTEN,
                                     self.daten_dir / "kunden.csv")
        # Nach dem Speichern die Abdeckungs-Prüfung neu laufen lassen (WS3).
        self._aktualisiere_kartenmaterial()
        return ok

    def _speichere_fahrzeuge(self) -> bool:
        return self._speichere_tabelle(self.tabelle_fahrzeuge, FAHRZEUGE_SPALTEN,
                                       self.daten_dir / "fahrzeuge.csv")

    def _speichere_sync(self) -> bool:
        return self._speichere_tabelle(self.tabelle_sync, SYNC_SPALTEN,
                                       self.daten_dir / "uebergabepunkte.csv")

    def _speichere_alle_tabellen(self, still: bool = True) -> bool:
        ok = self._speichere_tabelle(self.tabelle_kunden, KUNDEN_SPALTEN,
                                     self.daten_dir / "kunden.csv", still)
        ok = self._speichere_tabelle(self.tabelle_fahrzeuge, FAHRZEUGE_SPALTEN,
                                     self.daten_dir / "fahrzeuge.csv", still) and ok
        ok = self._speichere_tabelle(self.tabelle_sync, SYNC_SPALTEN,
                                     self.daten_dir / "uebergabepunkte.csv", still) and ok
        # Nur schreiben, wenn es etwas zu schreiben gibt: Eine leere fahrer.csv anzulegen
        # würde suggerieren, es gäbe eine gepflegte Mannschaft.
        if self.tabelle_fahrer_stamm.rowCount() or (self.daten_dir / "fahrer.csv").exists():
            ok = self._speichere_tabelle(self.tabelle_fahrer_stamm, FAHRER_SPALTEN,
                                         self.daten_dir / "fahrer.csv", still) and ok
        return ok

    # ---- Excel-Import ----------------------------------------------------- #
    def _importiere_excel(self) -> None:
        pfad, _ = QFileDialog.getOpenFileName(
            self, "Kunden-Excel wählen", str(self.daten_dir), "Excel-Dateien (*.xlsx)"
        )
        if not pfad:
            return
        try:
            import openpyxl  # optionale Abhängigkeit – nur hier importieren
        except ImportError:
            self._log_fehler(
                "openpyxl fehlt, bitte die Kundenliste als CSV speichern "
                "(oder 'pip install openpyxl')."
            )
            return
        try:
            wb = openpyxl.load_workbook(pfad, read_only=True, data_only=True)
            ws = wb.active
            zeilen = list(ws.iter_rows(values_only=True))
        except Exception as exc:  # noqa: BLE001
            self._log_fehler(f"Excel konnte nicht gelesen werden: {exc}")
            return
        if not zeilen:
            self._log_fehler("Excel ist leer.")
            return

        kopf = [str(c).strip().lower() if c is not None else "" for c in zeilen[0]]
        fehlend = [s for s in KUNDEN_PFLICHT if s not in kopf]
        if fehlend:
            self._log_fehler(
                f"Excel: Pflichtspalten fehlen: {', '.join(fehlend)}. "
                f"Erwartet: {', '.join(EXCEL_ERWARTET)}"
            )
            return

        daten = [dict(zip(kopf, r)) for r in zeilen[1:] if any(c is not None for c in r)]
        self.tabelle_kunden.setRowCount(0)
        for row in daten:
            self._fuege_kunde_zeile({sp: row.get(sp, "") for sp in KUNDEN_SPALTEN})
        self.tabelle_kunden.resizeColumnsToContents()
        self._log_zeile(
            f"Aus Excel importiert: {len(daten)} Kunden "
            f"(noch nicht gespeichert)."
        )

    # ---- Geokodierung ----------------------------------------------------- #
    def _starte_geokodierung(self, adresse: str, callback, button: QPushButton) -> None:
        if not adresse.strip():
            self._log_fehler("Keine Adresse zum Geokodieren.")
            return
        if self._geo_worker is not None:
            self._log_fehler("Geokodierung läuft bereits – bitte warten.")
            return
        button.setEnabled(False)
        self._geo_button = button
        self._geo_callback = callback
        self._log_zeile(f"Geokodiere via Nominatim: {adresse} …")
        worker = GeokodierWorker(adresse)
        worker.fertig.connect(self._geo_fertig)
        worker.fehler.connect(self._geo_fehler)
        worker.finished.connect(self._geo_aufraeumen)
        self._geo_worker = worker
        worker.start()

    def _geo_fertig(self, lat: float, lon: float, name: str) -> None:
        if self._geo_callback is not None:
            try:
                self._geo_callback(lat, lon, name)
            except Exception as exc:  # noqa: BLE001
                self._log_fehler(f"Koordinaten konnten nicht übernommen werden: {exc}")
        self._log_zeile(f"Koordinaten: {lat:.6f}, {lon:.6f}  ({name})")

    def _geo_fehler(self, meldung: str) -> None:
        self._log_fehler(f"Geokodierung fehlgeschlagen: {meldung}")

    def _geo_aufraeumen(self) -> None:
        if self._geo_button is not None:
            self._geo_button.setEnabled(True)
        self._geo_button = None
        self._geo_callback = None
        if self._geo_worker is not None:
            self._geo_worker.deleteLater()
        self._geo_worker = None

    def _depot_geokodieren(self) -> None:
        def uebernehmen(lat, lon, _name):
            self.spin_lat.setValue(lat)
            self.spin_lon.setValue(lon)
        self._starte_geokodierung(self.feld_adresse.text().strip(),
                                  uebernehmen, self.btn_geo_depot)

    def _kunde_geokodieren(self) -> None:
        r = self.tabelle_kunden.currentRow()
        if r < 0:
            self._log_fehler("Bitte zuerst eine Kundenzeile markieren.")
            return
        strasse = self._lies_zelle(self.tabelle_kunden, r, KUNDEN_SPALTEN.index("strasse"))
        plz = self._lies_zelle(self.tabelle_kunden, r, KUNDEN_SPALTEN.index("plz"))
        ort = self._lies_zelle(self.tabelle_kunden, r, KUNDEN_SPALTEN.index("ort"))
        adresse = ", ".join(t for t in [strasse, f"{plz} {ort}".strip()] if t)
        i_lat = KUNDEN_SPALTEN.index("lat")
        i_lon = KUNDEN_SPALTEN.index("lon")

        # NICHT DIE ZEILE MERKEN, SONDERN DEN KUNDEN.
        #
        # Zwischen dem Klick und der Antwort von Nominatim liegen bis zu 15 Sekunden. In dieser
        # Zeit ist die Tabelle voll bedienbar: Ein Klick auf eine Kopfzeile sortiert sie um, und
        # die gemerkte Zeilennummer zeigt danach auf einen ANDEREN Kunden. Der bekäme die
        # Koordinaten einer fremden Adresse – das Auto-Save schreibt sie in daten/kunden.csv,
        # der nächste Lauf fährt dorthin, und im Log steht nur „Koordinaten: 52.52…, 13.40…".
        # Eine plausible falsche Zahl, die niemand bemerkt.
        #
        # `kundennr` ist die einzige Identität, die eine Umsortierung überlebt (der `ref_key`
        # ist eine Zeilennummer, der Name kommt doppelt vor – „MUSTER GMBH" zweimal).
        i_nr = KUNDEN_SPALTEN.index("kundennr")
        kundennr = self._lies_zelle(self.tabelle_kunden, r, i_nr).strip()
        kundenname = self._lies_zelle(self.tabelle_kunden, r, KUNDEN_SPALTEN.index("name"))

        def uebernehmen(lat, lon, _name, nr=kundennr, wer=kundenname):
            ziel = -1
            if nr:
                for z in range(self.tabelle_kunden.rowCount()):
                    if self._lies_zelle(self.tabelle_kunden, z, i_nr).strip() == nr:
                        ziel = z
                        break
            if ziel < 0:
                # Lieber nichts schreiben als beim Falschen. Ein Kunde ohne Kundennummer
                # (Neuanlage) ist nicht wiederfindbar – dann muss der Planer es wissen.
                self._log_fehler(
                    f"Die Koordinaten für „{wer}“ wurden nicht übernommen: Der Kunde ist in "
                    f"der Tabelle nicht mehr auffindbar"
                    + (" (keine Kundennummer eingetragen)." if not nr
                       else f" (Kundennummer {nr}).")
                    + " Bitte die Zeile erneut markieren und den Vorgang wiederholen.")
                return
            with self._ohne_sortierung(self.tabelle_kunden):
                self.tabelle_kunden.setItem(ziel, i_lat, QTableWidgetItem(f"{lat:.6f}"))
                self.tabelle_kunden.setItem(ziel, i_lon, QTableWidgetItem(f"{lon:.6f}"))
            self._log_zeile(f"Koordinaten für {wer} (Kundennr {nr or '–'}) übernommen.")

        self._starte_geokodierung(adresse, uebernehmen, self.btn_geo_kunden)

    def _sync_geokodieren(self) -> None:
        r = self.tabelle_sync.currentRow()
        if r < 0:
            self._log_fehler("Bitte zuerst eine Übergabepunkt-Zeile markieren.")
            return
        name = self._lies_zelle(self.tabelle_sync, r, SYNC_SPALTEN.index("name"))
        if not name:
            self._log_fehler("Der Übergabepunkt hat keinen Namen zum Geokodieren.")
            return
        adresse = f"{name}, der Region"  # Fallback-Ort laut Vorgabe
        i_lat = SYNC_SPALTEN.index("lat")
        i_lon = SYNC_SPALTEN.index("lon")

        def uebernehmen(lat, lon, _name, row=r):
            self.tabelle_sync.setItem(row, i_lat, QTableWidgetItem(f"{lat:.6f}"))
            self.tabelle_sync.setItem(row, i_lon, QTableWidgetItem(f"{lon:.6f}"))

        self._starte_geokodierung(adresse, uebernehmen, self.btn_geo_sync)

    # ---- Pipeline via QProcess ------------------------------------------- #
    def _pruefe_manuelle_aenderungen(self) -> bool:
        """Vor dem Berechnen prüfen, ob output/tours.json manuell (Routen-Editor)
        bearbeitet wurde. Falls ja: Warndialog (Datum nennen), bei Bestätigung
        Sicherungskopie anlegen (common.editor). True = weiter, False = abgebrochen."""
        pfad = self.output_dir / "tours.json"
        if not pfad.exists():
            return True
        try:
            daten = json.loads(pfad.read_text(encoding="utf-8"))
        except Exception:
            return True  # unlesbare Datei blockiert das Berechnen nicht
        stempel = (daten.get("meta") or {}).get("manuell_bearbeitet")
        if not stempel:
            return True
        antwort = QMessageBox.question(
            self, "Manuelle Änderungen überschreiben?",
            f"output/tours.json wurde am {stempel} manuell im Routen-Editor bearbeitet.\n"
            "Beim Berechnen wird das Ergebnis komplett neu erzeugt – die manuellen "
            "Änderungen gehen dabei verloren. Eine Sicherungskopie wird vorher angelegt.\n\n"
            "Trotzdem fortfahren?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel)
        if antwort != QMessageBox.StandardButton.Yes:
            self._log_zeile("Berechnen abgebrochen (manuelle Änderungen bleiben erhalten).")
            return False
        try:
            if str(self.repo_wurzel) not in sys.path:
                sys.path.insert(0, str(self.repo_wurzel))
            from common import editor as _editor
            sol = _editor.lade(str(pfad))
            backup = _editor.speichere(sol, str(pfad))
            self._log_zeile(f"Sicherungskopie der manuellen Änderungen angelegt: {backup}")
        except Exception as exc:  # noqa: BLE001 – Backup-Fehler soll das Berechnen nicht blockieren
            self._log_fehler(f"Sicherungskopie fehlgeschlagen: {exc}")
        return True

    def _starte_berechnen(self) -> None:
        if not self._pruefe_manuelle_aenderungen():
            return
        if not self._pruefe_eingaben():
            return
        args = [
            "compose", "run", "--rm", "app",
            "python", "orchestrator/run_pipeline.py", "--source", "datei",
        ]
        self._starte_prozess(args, "Berechnen (Import daten/*.csv → Pipeline)",
                             nach_erfolg=self._nach_berechnen)

    def _pruefe_eingaben(self) -> bool:
        """Die Stammdaten VOR dem Lauf prüfen – lieber zwei Sekunden als sieben Minuten.

        Der Lauf startet Docker, importiert in die Datenbank, holt die OSRM-Matrix und rechnet
        sieben Minuten. Krumme Eingaben fliegen dabei erst ganz hinten auf – als Traceback aus
        dem Container, oder gar nicht: Ein Bedarf von 0 hieße „dieser Kunde wird in KEINER
        Runde beliefert“ und der Kunde verschwände lautlos aus dem Ergebnis, ein Bedarf über
        der Rundenzahl verlangt eine Runde, die es nicht gibt, und eine doppelte Kundennummer
        killt den Import (UNIQUE-Constraint). Diese Prüfung sagt es vorher, im Klartext, mit
        Zeilennummer.

        Warnungen (Kunde ohne Koordinaten) darf man übergehen, Fehler nicht.
        """
        fehler, warnungen = [], []
        max_runden = _max_runden()

        sp_k = {name: i for i, name in enumerate(KUNDEN_SPALTEN)}
        kundennummern: dict = {}
        kunden_zeilen = self.tabelle_kunden.rowCount()
        for r in range(kunden_zeilen):
            def zelle(name):
                return self._lies_zelle(self.tabelle_kunden, r, sp_k[name]).strip()

            nr, name = zelle("kundennr"), zelle("name")
            if not nr:
                fehler.append(f"Kunden, Zeile {r + 1}: keine Kundennummer.")
            elif nr in kundennummern:
                fehler.append(f"Kunden, Zeile {r + 1}: Kundennummer „{nr}“ gibt es schon "
                              f"(Zeile {kundennummern[nr] + 1}). Sie muss eindeutig sein.")
            else:
                kundennummern[nr] = r

            # `bedarf` = wie OFT dieser Kunde am Tag beliefert wird (1…MAX_RUNDEN), keine Menge.
            # Pflichtangabe: 0 oder leer hieße „in keiner Runde“ – der Kunde fiele lautlos aus
            # dem Plan, ohne je unter „Nicht zugeordnet“ aufzutauchen.
            roh = zelle("bedarf")
            hinweis = f"Belieferungen pro Tag müssen 1…{max_runden} sein"
            if not roh:
                fehler.append(f"Kunden, Zeile {r + 1} ({name}): keine Belieferungen "
                              f"eingetragen. {hinweis}.")
            else:
                try:
                    anzahl = int(float(roh.replace(",", ".")))
                except ValueError:
                    fehler.append(f"Kunden, Zeile {r + 1} ({name}): Bedarf „{roh}“ ist keine "
                                  f"Zahl. {hinweis}.")
                else:
                    if anzahl < 1 or anzahl > max_runden:
                        fehler.append(f"Kunden, Zeile {r + 1} ({name}): Bedarf „{roh}“ liegt "
                                      f"außerhalb des Gültigen. {hinweis}.")

            # `prio` = Reihenfolge INNERHALB der Tour (1 zuerst). Leer ist erlaubt (Default 2).
            roh_prio = zelle("prio")
            if roh_prio:
                try:
                    stufe = int(float(roh_prio.replace(",", ".")))
                except ValueError:
                    fehler.append(f"Kunden, Zeile {r + 1} ({name}): Priorität „{roh_prio}“ ist "
                                  f"keine Zahl. Erlaubt sind 1, 2 oder 3 (leer = 2).")
                else:
                    if stufe < 1 or stufe > 3:
                        fehler.append(f"Kunden, Zeile {r + 1} ({name}): Priorität „{roh_prio}“ "
                                      f"ist ungültig. Erlaubt sind 1, 2 oder 3 (leer = 2).")

            for feld in ("lat", "lon"):
                if not zelle(feld):
                    warnungen.append(f"Kunde {nr or f'Zeile {r + 1}'} ({name}) hat keine "
                                     f"Koordinaten und wird nicht beliefert.")
                    break

        # Am Fahrzeug bleibt nur der Name zu prüfen: Eine Ladekapazität gibt es seit dem
        # 13.07.2026 nicht mehr (der Betrieb: „kein einschränkender Faktor“).
        sp_f = {name: i for i, name in enumerate(FAHRZEUGE_SPALTEN)}
        fahrzeug_zeilen = self.tabelle_fahrzeuge.rowCount()
        for r in range(fahrzeug_zeilen):
            name = self._lies_zelle(self.tabelle_fahrzeuge, r, sp_f["name"]).strip()
            if not name:
                fehler.append(f"Fahrzeuge, Zeile {r + 1}: kein Name.")

        if not kunden_zeilen:
            fehler.append("Es gibt keine Kunden – ohne Kunden ist nichts zu planen.")
        if not fahrzeug_zeilen:
            fehler.append("Es gibt keine Fahrzeuge – ohne Fahrzeuge kann niemand fahren.")

        if fehler:
            self._log_fehler("Berechnen abgebrochen: " + fehler[0])
            QMessageBox.critical(
                self, "Daten prüfen",
                f"<b>{len(fehler)} Befund(e) in den Stammdaten</b> – der Lauf würde daran "
                f"scheitern (oder still falsch rechnen):<br><br>• "
                + "<br>• ".join(html.escape(f) for f in fehler[:10])
                + (f"<br>… und {len(fehler) - 10} weitere" if len(fehler) > 10 else ""))
            self.zeige_bereich("stammdaten")
            return False

        if warnungen:
            antwort = QMessageBox.question(
                self, "Daten prüfen",
                f"<b>{len(warnungen)} Kunde(n) ohne Koordinaten</b> – sie werden nicht "
                f"beliefert und tauchen im Ergebnis nicht auf:<br><br>• "
                + "<br>• ".join(html.escape(w) for w in warnungen[:8])
                + (f"<br>… und {len(warnungen) - 8} weitere" if len(warnungen) > 8 else "")
                + "<br><br>Trotzdem rechnen?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if antwort != QMessageBox.StandardButton.Yes:
                self.zeige_bereich("stammdaten")
                return False
        return True

    def _starte_prozess(self, args: list, label: str, nach_erfolg=None) -> None:
        if self._prozess is not None and self._prozess.state() != QProcess.ProcessState.NotRunning:
            self._log_fehler("Es läuft bereits ein Prozess – bitte warten.")
            return
        # Vor jedem Lauf automatisch .env und alle drei Tabellen speichern.
        self._speichere_env(still=True)
        self._speichere_alle_tabellen(still=True)
        self._dirty_env = False
        self._dirty_tabellen = False
        self._aktualisiere_zustand()

        self._nach_erfolg = nach_erfolg
        self._prozess_puffer = []      # Rohausgabe dieses Laufs (siehe _varianten_fertig)
        self._log_zeile("")
        self._log_zeile(f"▶ {label}")
        self._log_zeile(f"$ docker {' '.join(args)}")
        self._log_zeile(f"  (Arbeitsverzeichnis: {self.repo_wurzel})")

        proc = QProcess(self)
        proc.setWorkingDirectory(str(self.repo_wurzel))
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.readyReadStandardOutput.connect(self._prozess_ausgabe)
        proc.finished.connect(self._prozess_fertig)
        proc.errorOccurred.connect(self._prozess_fehler)
        self._prozess = proc

        self._buttons_sperren(True)
        self._setze_fortschritt(0, "Starte …", busy=True)
        proc.start("docker", args)

    def _prozess_ausgabe(self) -> None:
        if self._prozess is None:
            return
        roh = bytes(self._prozess.readAllStandardOutput()).decode("utf-8", errors="replace")
        self._log_stream(roh)
        self._fortschritt_marker(roh)
        self._prozess_puffer.append(roh)
        if len(self._prozess_puffer) > 4000:      # ein Solverlauf schreibt viel; Deckel drauf
            del self._prozess_puffer[:1000]

    def _prozess_fertig(self, exit_code: int, _exit_status) -> None:
        self._abschluss(exit_code)

    def _prozess_fehler(self, fehler) -> None:
        # Wichtigster Fall: docker fehlt -> FailedToStart (finished wird dann NICHT gefeuert).
        #
        # DIE MELDUNG MUSS DEN NÄCHSTEN SCHRITT NENNEN, nicht den Befund. Hier stand „ist Docker
        # installiert und im PATH?" – eine Frage an jemanden, der weiß, was ein PATH ist. Am
        # Arbeitsplatz sitzt jemand, der das nicht weiß und auch kein Terminal hat.
        if fehler == QProcess.ProcessError.FailedToStart:
            self._log_fehler(
                "Docker Desktop wurde nicht gefunden. Zum Neuberechnen wird es gebraucht – "
                "Pläne ansehen, umplanen und drucken geht auch ohne. Läuft Docker Desktop "
                "bereits, dann einmal starten und warten, bis dort „Engine running“ steht. "
                "Ist es gar nicht installiert: INSTALLATION-WINDOWS.md im Programmordner "
                "enthält einen Abschnitt „Für die IT“ zum Weiterleiten (die Installation "
                "braucht einmalig Administratorrechte).")
            self._abschluss(None)
        else:
            meldung = self._prozess.errorString() if self._prozess else str(fehler)
            self._log_fehler(f"Prozessfehler: {meldung}")

    def _abschluss(self, exit_code) -> None:
        if self._prozess is None:
            return  # bereits abgeschlossen (Doppelaufruf vermeiden)
        self._buttons_sperren(False)
        callback = self._nach_erfolg
        self._nach_erfolg = None
        self._prozess = None
        if exit_code is None:
            self._setze_fortschritt(0, "Fehler – nicht gestartet")
            self._log_fehler("— fertig (nicht gestartet) —")
        elif exit_code == 0:
            self._setze_fortschritt(100, "Fertig ✓")
            self._log_zeile(f"— fertig (Exit {exit_code}) —")
            if callback is not None:
                callback()
        else:
            self._setze_fortschritt(0, f"Fehler (Exit {exit_code}) – siehe Details")
            self._log_fehler(f"— fertig (Exit {exit_code}) —")

    def _nach_berechnen(self) -> None:
        # Nach erfolgreichem Lauf Routen + Dashboard aktualisieren, Startseite zeigen.
        # Der Eingabe-Stand wird MITGESCHRIEBEN: Nur so kann die App später unterscheiden,
        # ob sich die Route geändert hat (neuer Lauf nötig) oder nur eine Uhrzeit (0,4 s).
        self._merke_stand()
        # DER AUSGANGSZUSTAND. Ab hier beginnt das Umplanen – und hierher führt „⟲ Auf den
        # letzten Lauf zurück". Ohne diesen Punkt gäbe es kein Zurück aus einer Kette von
        # Eingriffen heraus, und niemand traut sich zu probieren.
        quelle = self.output_dir / "tours.json"
        if quelle.exists():
            try:
                from common import atomar
                atomar.schreibe_text(self._ausgangszustand_pfad(),
                                     quelle.read_text(encoding="utf-8"))
            except OSError as exc:
                self._log_fehler(f"Ausgangszustand konnte nicht gesichert werden: {exc}")
        self._undo_stapel = []          # ein neuer Lauf – der alte Stapel gehört zu einem
        self._undo_knopf_auffrischen()  # Plan, den es nicht mehr gibt
        self._lade_routen(still=True)
        self._lade_dashboard(still=False)
        self._aktualisiere_zustand()   # „Ergebnis veraltet“ ist jetzt wieder falsch
        # Nach einem Lauf zurück in den Arbeitsplatz – dort steht das Ergebnis.
        self.zeige_bereich("planung")

    def _buttons_sperren(self, sperren: bool) -> None:
        for btn in self.run_buttons:
            btn.setEnabled(not sperren)

    # ---- Routen (tours.json) --------------------------------------------- #
    def _lade_routen(self, still: bool = False) -> None:
        pfad = self.output_dir / "tours.json"
        self._sichere_ausgangszustand_falls_noetig(pfad)
        # Auswahl merken: clear() wirft sie weg. Ohne das Wiederherstellen stünde der
        # Inspector nach jedem „Zeit übernehmen“ leer da – und die nächste Aktion liefe ins
        # Leere („Erst eine Tour wählen“), obwohl der Nutzer sie längst gewählt hatte.
        gemerkt = self._gewaehlte_tour_id() if hasattr(self, "baum_routen") else None
        self.baum_routen.clear()
        if not pfad.exists():
            if not still:
                self._log_fehler(
                    f"Noch keine Routen: {pfad} fehlt (erst 'Berechnen' ausführen)."
                )
            return
        try:
            daten = json.loads(pfad.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            self._log_fehler(f"tours.json ist unlesbar: {exc}")
            return

        touren = daten.get("touren", [])
        runden_modell = self._hat_runden(daten)
        # Trägt die Lösung Runden, ist die Gruppierung nach Fahrer die EINZIGE Ansicht, in der
        # das Modell zu sehen ist (ein Mensch, mehrere Runden). Deshalb schaltet sie sich beim
        # ersten Laden einmal von selbst ein – danach entscheidet der Nutzer.
        if runden_modell and not getattr(self, "_gruppierung_vorgegeben", False) \
                and hasattr(self, "chk_nach_fahrer"):
            self._gruppierung_vorgegeben = True
            if not self.chk_nach_fahrer.isChecked():
                self.chk_nach_fahrer.blockSignals(True)   # kein zweiter _lade_routen-Lauf
                self.chk_nach_fahrer.setChecked(True)
                self.chk_nach_fahrer.blockSignals(False)

        # Luft und Nachfolger je Tour – die zwei Zahlen, nach denen der Planer entscheidet.
        # (Die Lösung heißt in dieser Methode `daten`, nicht `sol`. Ein `except Exception` hatte
        #  den NameError hier zuerst verschluckt und die Spalten still leer gelassen – genau die
        #  Sorte Fehler, die in diesem Projekt nichts kaputt macht und trotzdem lügt.)
        from common import kennzahlen as _kz
        spielraum_je_tour = {z["tour_id"]: z for z in _kz.tour_spielraum(daten)}

        # Nach Fahrer gruppieren? Dann sammeln wir die Tour-Knoten erst ein und hängen sie
        # anschließend unter ihren Fahrer (dessen Zeile es vorher noch nicht gab).
        nach_fahrer = (hasattr(self, "chk_nach_fahrer")
                       and self.chk_nach_fahrer.isChecked())
        fahrer_map = self._fahrer_zuordnung(daten)
        wechsel = self._meta_wechsel_sek(daten)
        fahrer_knoten: dict | None = {} if nach_fahrer else None

        for t in touren:
            stopps_t = t.get("stopps") or []
            # start_sek/ende_sek gibt es erst seit dem Zeitmodell. Eine ältere tours.json
            # (vor dem Umbau) hat sie nicht – dann aus den Stopps ableiten, statt „–“ zu zeigen.
            start_t = t.get("start_sek")
            ende_t = t.get("ende_sek")
            if start_t is None and stopps_t:
                start_t = stopps_t[0].get("ankunft_sek")
            if ende_t is None and stopps_t:
                ende_t = stopps_t[-1].get("ankunft_sek")

            anker = t.get("anker") or {}
            anker_marke = ""
            if anker.get("typ") in ("abfahrt", "rueckkehr") \
                    and (anker.get("quelle") or "standard") != "standard":
                anker_marke = " 🔒" + ("Rückkehr" if anker["typ"] == "rueckkehr" else "Abfahrt")
            # Runde und Fahrer gehören in die Kopfzeile: Ohne sie sind 13 Touren einfach
            # 13 Touren – die Aussage des Modells („dieser eine fährt viermal“) fehlt.
            kennung = [f"Tour {t.get('tour_id', '?')}"]
            if t.get("runde"):
                kennung.append(f"Runde {int(t['runde'])}")
            if not nach_fahrer and fahrer_map.get(t.get("vehicle_name", "")):
                kennung.append(fahrer_map[t["vehicle_name"]])
            kennung.append(str(t.get("vehicle_name", "?")))
            titel = (
                " · ".join(kennung) + " · "
                + f"{_sek_zu_hhmm(start_t)}–{_sek_zu_hhmm(ende_t)}"
                + f"{anker_marke} · {_m_zu_km(t.get('distanz_m', 0))}"
            )
            # WORAUF DER PLANER SCHAUT – und was die Liste bisher verschwieg:
            #
            #   „Route 6 hat noch Leerlauf, Route 1 auch, die andere 10 oder 11 hat keinen
            #    Nachfolger, Route 18, 17 haben auch noch Luft hinten raus […] Route 19 und 13
            #    haben keinen Nachfolger und noch Platz nach hinten." (Betriebsleiter, 14.07.2026)
            #
            # Zwei Zahlen, und sie haben nichts miteinander zu tun:
            #   LUFT      – wie viel später die Tour fahren dürfte, ohne dass ein Kunde seine
            #               Zusage verliert (der ENGSTE Stopp entscheidet, nicht der letzte).
            #   NACHFOLGER– ob dieser Fahrer danach nochmal rausfährt. Hat er keinen, hält ihn
            #               niemand auf: Er kann bleiben, so lange seine Kunden es zulassen.
            sp = spielraum_je_tour.get(t.get("tour_id"))
            if sp:
                if sp["luft"] is not None:
                    titel += f" · Luft {sp['luft'] // 60} min"
                titel += ("  ⟶ ohne Nachfolger" if not sp["folge_runde"]
                          else f" · dann R{sp['folge_runde']}")
            top = QTreeWidgetItem([titel])
            top.setData(0, Qt.ItemDataRole.UserRole, t.get("tour_id"))
            for s in t.get("stopps", []):
                # Zeitbedingung sichtbar machen: gerissen = rot, fixiert = Schloss.
                grenzen = [g for g in (s.get("fix_ankunft_sek"), s.get("zf_bis_sek"))
                           if g is not None]
                zeit_text = _sek_zu_hhmm(s.get("ankunft_sek"))
                fenster = ""
                if s.get("fix_ankunft_sek") is not None:
                    fenster = f"🔒 genau {_hhmm(s['fix_ankunft_sek'])}"
                elif s.get("zf_von_sek") is not None or s.get("zf_bis_sek") is not None:
                    fenster = (f"Fenster {_hhmm(s.get('zf_von_sek', 0))}–"
                               f"{_hhmm(s.get('zf_bis_sek', 86400))}")
                elif s.get("ankunft_fix_sek") is not None:
                    fenster = f"🔒 ab {_hhmm(s['ankunft_fix_sek'])}"
                kind = QTreeWidgetItem([
                    str(s.get("seq", "")),
                    zeit_text,
                    TYP_DEUTSCH.get(s.get("stop_typ", ""), str(s.get("stop_typ", ""))),
                    str(s.get("name", "")) + (f"   [{fenster}]" if fenster else ""),
                    str(s.get("adresse", "")),
                ])
                if grenzen and (s.get("ankunft_sek") or 0) > min(grenzen):
                    for c in range(5):
                        kind.setForeground(c, QBrush(design.qcolor("crit")))
                    kind.setToolTip(1, f"Zu spät: erlaubt bis {_hhmm(min(grenzen))}")
                top.addChild(kind)
            # Nach Fahrer gruppiert: die Tour hängt unter ihrem Menschen, nicht auf oberster
            # Ebene. Die Fahrerzeile trägt die Summe seiner Touren – die Zahl, die zählt.
            if fahrer_knoten is not None:
                name = (fahrer_map.get(t.get("vehicle_name", "")) or "").strip() \
                    or "— kein Fahrer —"
                fahrer_knoten.setdefault(name, []).append((top, t))
            else:
                self.baum_routen.addTopLevelItem(top)
                # Die Kopfzeile läuft über alle Spalten: Sie ist EIN Satz, keine Tabellenzeile.
                # Nur so bleibt sie beim Schmalziehen von Spalte 0 vollständig lesbar – und
                # Spalte 0 muss dann nur noch die lfd. Nummer fassen, nicht den ganzen Titel.
                top.setFirstColumnSpanned(True)
                top.setExpanded(False)   # zugeklappt: alle Touren auf einen Blick

        if fahrer_knoten is not None:
            arbeit = self._arbeitszeit_sek(daten)
            for name in sorted(fahrer_knoten, key=lambda n: (n == "— kein Fahrer —", n)):
                # Nach RUNDE sortieren, nicht nach Startzeit: Beides ist im Runden-Modell
                # dasselbe, aber die Runde ist die Aussage – und ohne Runden bleibt es bei
                # der Startzeit.
                eintraege = sorted(fahrer_knoten[name],
                                   key=lambda p: (int(p[1].get("runde") or 0),
                                                  p[1].get("start_sek") or 0))
                summe = sum((t.get("ende_sek") or 0) - (t.get("start_sek") or 0)
                            for _, t in eintraege)
                # Der ARBEITSTAG ist die Spanne vom ersten Aufbruch bis zur letzten Rückkehr –
                # nicht die Summe der Tourdauern. Wer um 06:30 losfährt und um 16:18 zurück
                # ist, ist 9:48 h weg, auch wenn er zwischendurch am Depot stand.
                erster = min((t.get("start_sek") or 0) for _, t in eintraege)
                letzter = max((t.get("ende_sek") or 0) for _, t in eintraege)
                spanne = max(0, letzter - erster)
                # ZWEI ZAHLEN, ZWEI NAMEN. „Arbeitstag“ ist die Spanne (so lange ist der Mensch
                # weg), „unterwegs“ die Summe seiner Tourdauern – dazwischen steht er am Depot
                # und lädt. Die Prozentzahl ist die Zeit-Auslastung aus common/kennzahlen.py
                # (Tourdauer ÷ Arbeitszeit); dieselbe Rechnung wie in der Fahrer-Tabelle.
                # Beide Zahlen unter demselben Wort zu zeigen, war schon einmal ein Fehler.
                ausl = (summe / arbeit * 100) if arbeit else 0
                kopf = QTreeWidgetItem([
                    f"{name} · {_sek_zu_hhmm(erster)}–{_sek_zu_hhmm(letzter)} · "
                    f"{_dauer_hm(spanne)} Arbeitstag · {len(eintraege)} Tour(en) · "
                    f"{_dauer_hm(summe)} unterwegs ({ausl:.0f} % Zeit-Auslastung)"])
                if arbeit and spanne > arbeit:
                    kopf.setForeground(0, QBrush(design.qcolor("crit")))
                    kopf.setToolTip(
                        0, f"Sein Tag reicht von {_sek_zu_hhmm(erster)} bis "
                           f"{_sek_zu_hhmm(letzter)} – das sind {_dauer_hm(spanne)} bei einem "
                           f"Arbeitstag von {_dauer_hm(arbeit)}.")
                self.baum_routen.addTopLevelItem(kopf)
                kopf.setFirstColumnSpanned(True)
                vorher = None
                for top, t in eintraege:
                    # Die Beladezeit als SICHTBARE Lücke zwischen zwei Touren. Sie ist der
                    # teuerste Parameter der Planung – unsichtbar sieht der Plan aus, als
                    # könnte der Wagen um 08:56 zurückkommen und um 09:30 wieder losfahren,
                    # ohne dass jemand ihn belädt.
                    if vorher is not None:
                        rueck = vorher.get("ende_sek") or 0
                        ab = t.get("start_sek") or 0
                        pause = ab - rueck
                        luecke = QTreeWidgetItem([
                            "", "", "",
                            f"↻ {wechsel // 60} min laden",
                            f"zurück {_sek_zu_hhmm(rueck)} → Abfahrt {_sek_zu_hhmm(ab)}"
                            + (f"  (Puffer {(pause - wechsel) // 60} min)"
                               if pause >= wechsel
                               else f"  ⚠ nur {max(0, pause) // 60} min – "
                                    f"{wechsel // 60} min nötig")])
                        farbe = "crit" if pause < wechsel else "fg_muted"
                        for c in range(self.baum_routen.columnCount()):
                            luecke.setForeground(c, QBrush(design.qcolor(farbe)))
                        # Keine Tour-ID: Ein Klick darauf darf nicht die Nachbartour „wählen“.
                        luecke.setFlags(Qt.ItemFlag.ItemIsEnabled)
                        kopf.addChild(luecke)
                    kopf.addChild(top)
                    top.setFirstColumnSpanned(True)
                    top.setExpanded(False)
                    vorher = t
                kopf.setExpanded(True)      # die Touren des Fahrers sind der Punkt

        # Breiten am Inhalt der STOPPS ausrichten, nicht an den Kopfzeilen: resizeColumnToContents
        # misst nur sichtbare Zeilen, und zugeklappt sind das keine. Ohne das Auf-/Zuklappen
        # bekäme man die Breite der Spaltenüberschriften – „Adresse“ wäre 60 px schmal.
        self.baum_routen.expandAll()
        for c in range(self.baum_routen.columnCount()):
            self.baum_routen.resizeColumnToContents(c)
        self.baum_routen.collapseAll()
        self._log_zeile(f"Routen geladen: {len(touren)} Tour(en) aus {pfad.name}.")

        # Vorher gewählte Tour wieder markieren (siehe oben).
        if gemerkt is not None:
            for i in range(self.baum_routen.topLevelItemCount()):
                item = self.baum_routen.topLevelItem(i)
                if item.data(0, Qt.ItemDataRole.UserRole) == gemerkt:
                    self.baum_routen.setCurrentItem(item)
                    break

        # Zeitleiste mitziehen – dieselbe Lösung, dieselbe Auswahl, dieselbe Gruppierung.
        # Die Fristen werden nachgereicht: Eine tours.json von vor dem Runden-Umbau trägt sie
        # nicht in meta, die Fensterbänder blieben sonst leer.
        if hasattr(self, "zeitleiste"):
            self.zeitleiste.setze_loesung(daten, gemerkt,
                                          fahrer=fahrer_map if nach_fahrer else None,
                                          fristen=self._runden_fristen(daten))
            # Der Splitter kennt die nötige Höhe erst JETZT – vorher wusste die Zeitachse
            # nicht, wie viele Fahrerzeilen sie zeichnen muss. Erst nach dem Laden also den
            # Griff setzen, und zwar über die Ereignisschleife: Zu diesem Zeitpunkt hat der
            # Splitter seine endgültige Höhe noch nicht, wenn die Planung gerade erst geöffnet
            # wird.
            QTimer.singleShot(0, self._zeitachse_einpassen)

        # Karte im Fenster gleich mitladen (falls vorhanden).
        # Und dabei die gemerkte Karte ZURÜCKSETZEN: Nach einem neuen Lauf gehört eine
        # Auswahl-Karte (`ansicht/karte_auswahl_*.html`) zur VORIGEN tours.json. Der Knopf
        # „Im Browser öffnen“ würde sonst einen Plan zeigen, den es nicht mehr gibt – eine
        # Karte, die plausibel aussieht und falsch ist.
        if getattr(self, "karte_view", None) is not None \
                and (self.output_dir / "karte.html").exists():
            self._zeige_karte(self.output_dir / "karte.html", "alle Touren")

    # ---- Hilfe / Bedienungsanleitung ------------------------------------- #
    def _oeffne_hilfe(self) -> None:
        """Öffnet die Bedienungsanleitung (HTML) im Standardbrowser (QDesktopServices).
        Das PySide6-Hilfefenster (gui/hilfe.py) wird hier NICHT mehr aufgerufen –
        der Import bleibt aber erhalten, die Datei wird nicht gelöscht."""
        ziel = self.repo_wurzel / "docs" / "bedienungsanleitung.html"
        if not ziel.exists():
            QMessageBox.information(
                self, "Bedienungsanleitung fehlt",
                f"{ziel} wurde nicht gefunden.\n\n"
                "Bitte einmalig erzeugen mit:\n"
                "    python3 scripts/build_hilfe.py")
            return
        if QDesktopServices.openUrl(QUrl.fromLocalFile(str(ziel))):
            self._log_zeile("Hilfe geöffnet (Browser).")
        else:
            self._log_fehler(f"Konnte {ziel} nicht im Browser öffnen.")

    # ---- Routen-Editor ------------------------------------------------------ #
    def _oeffne_routen_editor(self, tour_id=None, fahrer_dialog=False) -> None:
        """Öffnet den vollen Routen-Editor (gui/routen_editor.py) auf output/tours.json.

        tour_id / fahrer_dialog: aus dem Kontextmenü der Tourtabelle – dann wird die Tour
        vorgewählt und (bei fahrer_dialog) direkt gefragt, wer sie stattdessen fahren soll.
        """
        pfad = self.output_dir / "tours.json"
        if not pfad.exists():
            self._log_fehler(f"Noch keine Routen: {pfad} fehlt (erst „▶ Berechnen“).")
            return

        # NICHT UMPLANEN, WÄHREND GERECHNET WIRD.
        #
        # Ein Lauf dauert rund sieben Minuten und schreibt am Ende tours.json neu – zweimal
        # sogar (Solver, dann Geometrie). Wer in diesem Fenster von Hand umplant, plant gegen
        # eine Datei, die gleich ersetzt wird. Genau das ist am 13.07.2026 passiert: Der Planer
        # hängte eine Tour um, 42 Sekunden später war der Lauf fertig und seine Arbeit weg.
        #
        # Die Sicherung (common/handarbeit.py) fängt den Verlust heute auf – aber die beste
        # Rettung ist die, die man nicht braucht. Der Knopf war bisher NICHT gesperrt: Er hing
        # nur an „ist eine Tour gewählt“, nicht an „läuft gerade etwas“.
        if self._prozess is not None \
                and self._prozess.state() != QProcess.ProcessState.NotRunning:
            QMessageBox.information(
                self, "Es wird gerade gerechnet",
                "Ein Berechnungslauf ist noch nicht fertig. Er schreibt die Routen am Ende neu "
                "– eine Umplanung jetzt würde dabei überschrieben.\n\n"
                "Warte, bis der Lauf durch ist (die Statuszeile sagt Bescheid), und plane dann "
                "um.")
            return

        try:
            import routen_editor
        except Exception as exc:  # noqa: BLE001
            self._log_fehler(f"Routen-Editor konnte nicht geladen werden: {exc}")
            return
        try:
            dlg = routen_editor.RoutenEditorDialog(self.repo_wurzel, pfad, self)
        except (ValueError, OSError) as exc:
            # Eine abgebrochene tours.json (halb geschrieben, 0 Byte) warf hier einen
            # JSONDecodeError, den niemand fing: Traceback auf stderr, in der App passierte
            # sichtbar NICHTS – der Knopf wirkte tot. Wer die App über den Desktop-Starter
            # öffnet, sieht den Traceback nie.
            self._log_fehler(f"tours.json ist unlesbar – der Editor kann nicht öffnen: {exc}")
            return
        dlg.gespeichert.connect(
            lambda: (self._lade_routen(still=True), self._lade_dashboard(still=True)))
        if tour_id is not None:
            dlg.waehle_tour(tour_id)
            if fahrer_dialog:
                # Der Dialog muss STEHEN, bevor der Fahrer-Dialog darüber aufgeht – sonst
                # hat er kein Elternfenster und öffnet hinter der App.
                QTimer.singleShot(0, dlg._on_tour_fahrer)
        dlg.exec()
        # Auch ohne 'gespeichert'-Signal (z. B. nach Undo ohne Speichern) sicherheitshalber
        # aktualisieren – kostet nichts, wenn sich nichts geändert hat.
        self._lade_routen(still=True)
        self._lade_dashboard(still=True)

    # ---- Ergebnisse öffnen ------------------------------------------------ #
    def _oeffne(self, relativ: str) -> None:
        ziel = self.repo_wurzel / relativ
        if not ziel.exists():
            self._log_fehler(f"Nicht gefunden: {ziel} (erst einen Lauf ausführen?)")
            return
        self._log_zeile(f"Öffne: {ziel}")
        # QDesktopServices statt „xdg-open“: das gibt es nur unter Linux. Hier hängen Karte,
        # Auswertung, Report, Fahrer-Dokumente, Ausgabe-Ordner und die Einzel-PDFs dran.
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(ziel))):
            self._log_fehler(f"Konnte {ziel} nicht öffnen.")

    # ---- Einzelne Route: PDF / Karte -------------------------------------- #
    def _gewaehlte_tour_id(self, quelle: str | None = None):
        """Tour-ID der aktuell gewählten Route.

        `quelle` = 'baum' | 'tabelle' | None. Ohne Angabe gilt der Routen-Baum vor der Tabelle.

        WARUM DIE QUELLE MITKOMMEN MUSS: Der Baum behält sein `currentItem` über den
        Reiterwechsel hinweg. Wer im Reiter „Touren" Tour 3 anklickt, auf „Alle Touren" wechselt
        und dort Tour 7 mit der rechten Maustaste anklickt, bekam ein Menü, das „Tour 3 auflösen
        und verteilen…" anbot – plan-verändernde Eingriffe auf einer Tour, die er gar nicht
        gewählt hatte. Die Menütexte nannten die richtige Nummer; sie war nur nicht die, auf die
        er geklickt hatte.

        Vom angeklickten Item nach OBEN laufen, bis eines eine Tour-ID trägt – und NICHT stur
        bis zur Wurzel. Seit der Gruppierung nach Fahrern ist die Wurzel der Fahrer-Knoten, und
        der hat keine Tour-ID.
        """
        if quelle in (None, "baum"):
            it = self.baum_routen.currentItem()
            while it is not None:
                tid = it.data(0, Qt.ItemDataRole.UserRole)
                if tid is not None:
                    return int(tid)
                it = it.parent()
            if quelle == "baum":
                return None
        if quelle in (None, "tabelle"):
            r = self.tabelle_dashboard.currentRow()
            if r >= 0:
                zelle = self.tabelle_dashboard.item(r, 0)
                if zelle is not None and zelle.data(Qt.ItemDataRole.UserRole) is not None:
                    return int(zelle.data(Qt.ItemDataRole.UserRole))
        return None

    def _pdf_gewaehlte_route(self, tid=None) -> None:
        tid = tid if tid is not None else self._gewaehlte_tour_id()
        if tid is None:
            self._log_fehler("Bitte zuerst eine Route wählen (im Routen-Baum oder in der Start-Tabelle).")
            return
        if not (self.output_dir / f"tour_{tid}.pdf").exists():
            self._log_fehler(f"PDF für Tour {tid} fehlt – bitte zuerst „Berechnen“.")
            return
        self._oeffne(f"output/tour_{tid}.pdf")

    def _karte_gewaehlte_route(self, tid=None) -> None:
        import subprocess
        tid = tid if tid is not None else self._gewaehlte_tour_id()
        if tid is None:
            self._log_fehler("Bitte zuerst eine Route wählen (im Routen-Baum oder in der Start-Tabelle).")
            return
        if not (self.output_dir / "tours.json").exists():
            self._log_fehler("Noch kein Ergebnis – bitte zuerst „Berechnen“.")
            return
        ziel = f"karte_tour_{tid}.html"
        try:
            proc = subprocess.run(
                [sys.executable, str(self.repo_wurzel / "output-agent" / "map_export.py"),
                 "--input", str(self.output_dir / "tours.json"),
                 "--nur-tour", str(tid),
                 "--output", str(self.output_dir / ziel)],
                cwd=str(self.repo_wurzel), capture_output=True, text=True, timeout=60)
        except Exception as exc:  # noqa: BLE001
            self._log_fehler(f"Karte der Route konnte nicht erzeugt werden: {exc}")
            return
        if proc.returncode != 0:
            self._log_fehler(f"Karte der Route fehlgeschlagen: {(proc.stderr or proc.stdout).strip()}")
            return
        self._oeffne(f"output/{ziel}")

    def _erzeuge_ausgabedokumente(self) -> None:
        """Je Fahrer ein Routen-PDF und eine Karte – das Dokument, das der Fahrer in die Hand
        bekommt. Läuft auf dem HOST (reportlab + map_export brauchen kein Docker), blockierend
        mit Wartecursor wie die Einzelkarten-Erzeugung.

        Erzeugt wird IMMER aus output/tours.json – dem Plan, der gerade auf dem Tisch liegt.
        Wurde von Hand umgeplant, aber noch nicht gespeichert, schriebe ein Solverlauf den Plan
        ohnehin; deshalb vorher speichern, damit die Dokumente zum sichtbaren Plan passen."""
        import subprocess

        tours = self.output_dir / "tours.json"
        if not tours.exists():
            self._log_fehler("Noch kein Ergebnis – bitte zuerst „▶ Berechnen“.")
            return
        # Der Plan auf dem Tisch ist die Wahrheit: erst die Handarbeit sichern, dann exportieren.
        self._speichere_offenes(still=True)

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self._setze_fortschritt(0, "Erzeuge Fahrer-Dokumente …", busy=True)
        try:
            proc = subprocess.run(
                [sys.executable,
                 str(self.repo_wurzel / "output-agent" / "fahrer_dokumente.py"),
                 "--input", str(tours)],
                cwd=str(self.repo_wurzel), capture_output=True, text=True, timeout=300)
        except Exception as exc:  # noqa: BLE001
            self._log_fehler(f"Ausgabedokumente konnten nicht erzeugt werden: {exc}")
            return
        finally:
            QApplication.restoreOverrideCursor()
            self._setze_fortschritt(0, "")

        ausgabe = (proc.stdout or "") + (proc.stderr or "")
        self._log_stream(ausgabe)
        if proc.returncode != 0:
            self._log_fehler("Ausgabedokumente fehlgeschlagen – siehe Details. "
                             + (proc.stderr or proc.stdout or "").strip().split("\n")[-1][:160])
            return
        # Wie viele Fahrer? Die letzte Zeile des Skripts sagt es („✔ N Fahrer-Dokumente …“).
        n = sum(1 for z in ausgabe.splitlines() if z.strip().startswith("Fahrer ")
                or " Tour(en) " in z)
        QMessageBox.information(
            self, "Ausgabedokumente erzeugt",
            f"Für {n} Fahrer wurde je ein Routen-PDF und eine Karte erzeugt.\n\n"
            f"Ablage: output/fahrer-dokumente/ – je Fahrer ein Ordner.\n\n"
            f"Der Ordner wird jetzt geöffnet.")
        self._oeffne("output/fahrer-dokumente")

    # ---- Logging ---------------------------------------------------------- #
    def _log_stream(self, text: str) -> None:
        """Streamt rohe Prozessausgabe ohne zusätzlichen Zeilenumbruch (Standardformat)."""
        cursor = self.log.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.setCharFormat(QTextCharFormat())  # evtl. rote Formatierung zurücksetzen
        cursor.insertText(text)
        self.log.setTextCursor(cursor)
        self.log.ensureCursorVisible()

    def _log_zeile(self, text: str = "") -> None:
        self.log.appendPlainText(text)

    def _log_fehler(self, text: str) -> None:
        self.log.appendHtml(
            f'<span style="color:#e74c3c;">[FEHLER] {html.escape(text)}</span>'
        )
        # Der Fehler darf nicht im eingeklappten Log verschwinden – er gehört in die
        # Statuszeile, wo der Nutzer hinsieht. Das Log bleibt für die Details.
        if hasattr(self, "status_label"):
            self.status_label.setText(text.split("\n", 1)[0][:160])
            self.status_label.setStyleSheet("color: #e74c3c; font-weight: 600;")
            if hasattr(self, "details_btn") and not self.details_btn.isChecked():
                self.details_btn.setText("Details ▸  (Fehler)")

    def _setze_status_normal(self) -> None:
        if hasattr(self, "status_label"):
            self.status_label.setStyleSheet("")
        if hasattr(self, "details_btn") and not self.details_btn.isChecked():
            self.details_btn.setText("Details ▸")

    # ---- Fenster schließen ------------------------------------------------ #
    def closeEvent(self, event) -> None:
        # Offene Tabellen-/Parameteränderungen schreiben, bevor das Fenster zugeht.
        # Ohne die entfernten „Speichern“-Knöpfe ist das der letzte Rettungsanker.
        if self._dirty_tabellen or self._dirty_env:
            self._speichere_offenes(still=True)
        # Laufenden Prozess sauber beenden, damit kein Container-Run verwaist.
        if self._prozess is not None and self._prozess.state() != QProcess.ProcessState.NotRunning:
            self._prozess.kill()
            self._prozess.waitForFinished(3000)
        # Laufende Geokodierung abwarten (Nominatim-Request hat max. 15 s Timeout) – sonst
        # zerstört Qt den QThread während er noch aktiv ist -> SIGABRT beim Beenden.
        if self._geo_worker is not None and self._geo_worker.isRunning():
            self._log_zeile("Warte auf laufende Geokodierung, bevor das Fenster schließt …")
            self._geo_worker.wait(16000)
        super().closeEvent(event)


def main() -> int:
    app = QApplication(sys.argv)
    design.anwenden(app)          # Gestaltung „Kontrast“ – EINE Quelle für alle Farben
    app.setApplicationName("OpenTour")
    app.setApplicationVersion(APP_VERSION)
    app.setApplicationDisplayName("OpenTour")
    app.setDesktopFileName("opentour")   # verknüpft Fenster mit dem Starter (Taskleiste/Icon)
    icon = REPO_WURZEL / "gui" / "logo.png"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    fenster = Hauptfenster()
    fenster.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
