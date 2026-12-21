#!/usr/bin/env python3
"""Etappe 1 des Runden-Umbaus (13.07.2026): Die FAHRZEUG-LADEKAPAZITÄT ist raus.

Fachliche Vorgabe: Die Ladekapazität ist kein einschränkender Faktor. Die Runden
entstehen durch feste Lieferzeiten, nicht durch volle Wagen. Damit fällt die Ladung aus
dem ganzen Programm – und `bedarf` am Kunden bedeutet ab jetzt: WIE OFT er pro Tag
beliefert wird (1…MAX_RUNDEN), KEINE Menge.

Vier Prüfungen, alle auf dem HOST (kein Docker, kein Solver):

  (a) ``_pruefe_eingaben()`` läuft auf der ECHTEN daten/fahrzeuge.csv ohne einen einzigen
      Fehler durch. Das war der akute Bug: Die Prüfung verlangte je Fahrzeug eine Kapazität,
      die Datei hatte keine mehr – je Fahrzeug eine Meldung „keine Kapazität“, und
      ▶ Berechnen war tot.
  (b) `kapazitaet` steht nicht mehr in FAHRZEUGE_SPALTEN – und die Spalten, die BLEIBEN
      (fahrer, anker_typ, anker_zeit, gesperrt), überleben ein Speichern. FAHRZEUGE_SPALTEN
      IST das CSV-Schema: Was dort fehlt, ist nach dem nächsten Auto-Speichern lautlos aus
      der Datei gelöscht. Genau so hat das Projekt schon einmal alle Zeitanker verloren.
  (c) Ein GREP über den ganzen Code als Versicherung gegen das Wiedereinschleichen. Das Wort
      „Kapazität“ hat hier DREI Bedeutungen – nur EINE davon musste weg:
          1. Fahrzeug-LADUNG          → muss weg (diese Prüfung)
          2. bin_packing_ffd(…)       → Behältergröße = ARBEITSZEIT eines Fahrers → bleibt
          3. common/fahrer.py         → WOCHENSTUNDEN eines MENSCHEN → bleibt unangetastet
      Ein globales Suchen-und-Ersetzen auf „kapazit“ zerstört 2 und 3 – ohne Absturz, ohne
      Warnung, nur mit falschen Zahlen im Kundenreport. Die Positivliste unten hält die
      Grenze fest.
  (d) bedarf 0 / 5 / -1 / 'zehn' → jeweils ein benannter Fehler MIT ZEILENNUMMER, vor dem
      Lauf. Ein bedarf von 0 hieße „fährt in keiner Runde“: Der Kunde verschwände lautlos
      aus dem Plan, ohne je unter „Nicht zugeordnet“ aufzutauchen.

    python3 tests/test_kapazitaet_raus.py

Exitcode 0 = alle Tests grün, sonst 1.
"""
import csv
import io
import os
import re
import shutil
import sys
import tempfile
import tokenize
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "gui"))

from PySide6.QtWidgets import QApplication, QTableWidgetItem  # noqa: E402

import app_gui  # noqa: E402

_fehler: list[str] = []


def check(bedingung, name: str) -> None:
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


# --- (c) Der Grep: Positivliste + Code-ohne-Prosa ----------------------------------

# Diese Muster dürfen im CODE nicht mehr vorkommen. `\bkapazitaet\b` ist mit Absicht so
# eng: Es trifft den nackten Bezeichner/Spaltennamen (v["kapazitaet"], kapazitaet INTEGER),
# aber NICHT `fahrer_kapazitaet`, `kapazitaet_sek`, `eigene_kapazitaet` oder das Anzeigewort
# „Kapazität“ (Umlaut) – das sind die Arbeitszeiten der MENSCHEN und bleiben.
VERBOTEN = [
    r"\bkapazitaet\b",                  # Fahrzeug-Ladekapazität als Spalte/Dict-Key/Parameter
    r"\bmax_kapazitaet\b",              # Problem.max_kapazitaet()
    r"\bkap_ausl\b",                    # Kapazitäts-Auslastung (Füllgrad)
    r"\bmax_ladung\b",
    r"\bladung_nach\b",                 # Ladungskette je Stopp in tours.json
    r"\blade_kapazitaeten\b",           # NICHT lade_fahrer_kapazitaet – das ist die Arbeitszeit!
    r"AddDimensionWithVehicleCapacity",  # die Load-Dimension in OR-Tools
]

# Wo ein Treffer erlaubt ist – jeder Eintrag mit Begründung.
ERLAUBTE_DATEIEN = {
    # Bedeutung 3: Wochenstunden eines MENSCHEN. Die Schicht-Dicts tragen dort einen Key
    # "kapazitaet" (= Tagesarbeitszeit des Fahrers). Wer hier aufräumt, zerstört die
    # Überlast-Erkennung („ein Fahrer stand mit 13 Stunden im Plan“) – still.
    "common/fahrer.py",
    # (dummy_generator.py ist ins Archiv gewandert – aus dem aktiven Quellbaum heraus, damit
    #  ihn niemand mehr versehentlich importiert. Das Archiv wird gar nicht gescannt, also
    #  braucht es hier keine Ausnahme mehr. Siehe test_dummy_generator_ist_archiviert().)
}

VERZEICHNISSE = ["common", "gui", "data-agent", "output-agent", "orchestrator"]


def _code_ohne_prosa(pfad: Path) -> dict:
    """{Zeilennummer: Code} – ohne Kommentare und ohne dreifach gequotete Strings.

    Sonst schlüge der Test bei jedem Kommentar an, der das Entfernen ERKLÄRT („Die
    Ladekapazität ist entfallen“) – und die Doku dürfte den Begriff nicht mehr nennen.
    Einfach gequotete Strings BLEIBEN drin: Genau dort stehen Spaltennamen und Dict-Keys
    (``v["kapazitaet"]``), also das, was wirklich gefährlich ist.
    """
    if pfad.suffix == ".sql":
        zeilen = {}
        for i, roh in enumerate(pfad.read_text(encoding="utf-8").splitlines(), 1):
            code = roh.split("--", 1)[0]
            if code.strip():
                zeilen[i] = code
        return zeilen

    quelle = pfad.read_text(encoding="utf-8")
    je_zeile: dict = {}
    try:
        for tok in tokenize.generate_tokens(io.StringIO(quelle).readline):
            if tok.type == tokenize.COMMENT:
                continue
            if tok.type == tokenize.STRING and (
                    tok.string.lstrip("rbufRBUF").startswith(('"""', "'''"))):
                continue                      # Docstring / HTML-Block = Prosa
            if tok.type in (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT,
                            tokenize.DEDENT, tokenize.ENDMARKER, tokenize.ENCODING):
                continue
            je_zeile.setdefault(tok.start[0], []).append(tok.string)
    except (tokenize.TokenError, IndentationError) as exc:   # pragma: no cover
        raise AssertionError(f"{pfad} lässt sich nicht tokenisieren: {exc}") from exc
    return {ln: " ".join(teile) for ln, teile in je_zeile.items()}


def test_grep_kapazitaet_ist_wirklich_raus():
    print("test_grep_kapazitaet_ist_wirklich_raus")
    dateien = [p for d in VERZEICHNISSE for p in sorted((_REPO / d).rglob("*.py"))
               if "__pycache__" not in p.parts]
    dateien.append(_REPO / "db" / "schema.sql")

    treffer, geprueft, uebersprungen = [], 0, 0
    for pfad in dateien:
        rel = pfad.relative_to(_REPO).as_posix()
        if rel in ERLAUBTE_DATEIEN:
            uebersprungen += 1
            continue
        geprueft += 1
        for nr, code in _code_ohne_prosa(pfad).items():
            for muster in VERBOTEN:
                if re.search(muster, code, re.IGNORECASE):
                    treffer.append(f"{rel}:{nr}  [{muster}]  {code.strip()[:70]}")

    check(geprueft > 20, f"der Grep sieht überhaupt Dateien ({geprueft} geprüft, "
                         f"{uebersprungen} laut Positivliste übersprungen)")
    check(not treffer,
          "kein Rest der Fahrzeug-Ladekapazität im Code"
          + ("" if not treffer else ":\n      " + "\n      ".join(treffer[:12])))

    # Gegenprobe: Der Grep ist nicht zahnlos – auf einer erfundenen Zeile schlägt er an.
    fake = {1: 'caps = [ v [ "kapazitaet" ] for v in vehicles ]'}
    check(any(re.search(m, fake[1], re.IGNORECASE) for m in VERBOTEN),
          "Gegenprobe: eine wiedereingeschleppte Kapazitätszeile WÜRDE auffallen")

    # Und die drei Bedeutungen, die BLEIBEN müssen, sind noch da (sonst hat jemand ein
    # globales Suchen-und-Ersetzen auf „kapazit“ laufen lassen).
    from common import fahrer, kennzahlen
    import inspect
    check(hasattr(fahrer, "lade_fahrer_kapazitaet"),
          "common/fahrer.py: lade_fahrer_kapazitaet() lebt (Wochenstunden eines MENSCHEN)")
    check(hasattr(kennzahlen, "bin_packing_ffd"),
          "kennzahlen.bin_packing_ffd() lebt (Behälter = Arbeitszeit eines Fahrers)")
    params = list(inspect.signature(kennzahlen.bin_packing_ffd).parameters)
    check(params == ["dauern", "arbeit_sek"],
          f"…und heißt jetzt ehrlich 'arbeit_sek' statt 'kapazitaet' (ist {params})")
    check(not hasattr(kennzahlen, "lade_kapazitaeten"),
          "kennzahlen.lade_kapazitaeten() ist weg (das war die FAHRZEUG-Ladung)")


def test_dummy_generator_ist_archiviert():
    """Der Generator ist HEUTE ein Datenverlust-Bug: schreibe_csv überschreibt daten/*.csv mit
    den ALTEN Spaltenköpfen und OHNE Backup – ein Klick, und die echten Stammdaten sind weg.
    Deshalb liegt er im Archiv und NICHT mehr im aktiven Quellbaum, wo ihn ein Import oder ein
    versehentlicher Aufruf erreichen könnte."""
    print("test_dummy_generator_ist_archiviert")
    aktiv = _REPO / "data-agent" / "dummy_generator.py"
    check(not aktiv.exists(),
          "dummy_generator.py liegt NICHT mehr in data-agent/ (aus dem aktiven Baum raus)")

    # DAS ARCHIV MUSS ES NICHT ÜBERALL GEBEN. Es trägt nur Historie; ein Auslieferungsstand
    # kann ohne es gebaut sein. Fehlt es GANZ, ist das kein Befund – dann gibt es nichts zu
    # prüfen, und das sagt der Test, statt rot zu werden. Existiert es aber und der Generator
    # fehlt DARIN, ist das sehr wohl einer: dann ist er gelöscht statt archiviert.
    archiv_dir = _REPO / "archiv"
    archiviert = archiv_dir / "dummy-daten-2026-07-13" / "dummy_generator.py"
    if not archiv_dir.exists():
        print("  – archiv/ ist in diesem Stand nicht enthalten; die Historie wird nicht geprüft")
    else:
        check(archiviert.exists(), "er liegt im Archiv (gelöscht wäre er nicht – er ist Historie)")
        if archiviert.exists():
            check("STILLGELEGT" in archiviert.read_text(encoding="utf-8")[:800],
                  "auch die archivierte Fassung trägt die Sperre im Docstring")

    # Niemand im aktiven Baum importiert oder ruft ihn mehr auf.
    rufer = []
    for d in VERZEICHNISSE:
        for p in (_REPO / d).rglob("*.py"):
            if "__pycache__" in p.parts:
                continue
            for nr, code in _code_ohne_prosa(p).items():
                if re.search(r"\bdummy_generator\b", code):
                    rufer.append(f"{p.relative_to(_REPO)}:{nr}")
    check(not rufer, f"kein Modul ruft dummy_generator mehr auf (gefunden: {rufer})")
    check(not hasattr(app_gui, "_starte_dummy") and not hasattr(app_gui.Hauptfenster, "btn_dummy"),
          "der GUI-Knopf „Dummy-Daten neu erzeugen“ ist entfernt")


# --- GUI-Prüfungen (a), (b), (d) ---------------------------------------------------

class _DialogStub:
    """Fängt die Dialoge von _pruefe_eingaben ab: Sonst blockiert eine echte QMessageBox.

    ``critical`` = die Fehlerliste (das, was wir messen wollen), ``question`` = die Rückfrage
    bei Warnungen (Kunde ohne Koordinaten) – die beantworten wir mit „Ja, trotzdem“."""

    def __init__(self):
        self.kritisch: list[str] = []
        self.fragen: list[str] = []

    def install(self):
        echt = app_gui.QMessageBox
        stub = self

        class _QM:
            StandardButton = echt.StandardButton

            @staticmethod
            def critical(parent, titel, text, *a, **kw):
                stub.kritisch.append(text)
                return echt.StandardButton.Ok

            @staticmethod
            def question(parent, titel, text, *a, **kw):
                stub.fragen.append(text)
                return echt.StandardButton.Yes

            @staticmethod
            def warning(parent, titel, text, *a, **kw):
                return echt.StandardButton.Ok

            @staticmethod
            def information(parent, titel, text, *a, **kw):
                return echt.StandardButton.Ok

        self._echt = echt
        app_gui.QMessageBox = _QM
        return self

    def restore(self):
        app_gui.QMessageBox = self._echt


def _fenster(app, tmp: Path):
    """Hauptfenster auf einer KOPIE von daten/ – die echten CSVs bleiben unangetastet
    (das Auto-Speichern schreibt beim Schließen!)."""
    shutil.copytree(_REPO / "daten", tmp / "daten")
    (tmp / "output").mkdir(exist_ok=True)
    app_gui.DATEN_DIR = tmp / "daten"
    app_gui.OUTPUT_DIR = tmp / "output"
    app_gui.ENV_PFAD = tmp / ".env"

    f = app_gui.Hauptfenster()
    f.daten_dir = tmp / "daten"
    f.output_dir = tmp / "output"
    f.env_pfad = tmp / ".env"
    f._lade_alle_tabellen(still=True)
    app.processEvents()
    return f


def test_a_pruefe_eingaben_auf_echten_daten(app, tmp: Path):
    """(a) DER AKUTE BUG: Die echte daten/fahrzeuge.csv hat keine Kapazitätsspalte mehr.
    _pruefe_eingaben() meldete daraufhin je Fahrzeug „keine Kapazität“ und brach
    ▶ Berechnen ab."""
    print("test_a_pruefe_eingaben_auf_echten_daten")
    f = _fenster(app, tmp)
    stub = _DialogStub().install()
    try:
        ok = f._pruefe_eingaben()
    finally:
        stub.restore()

    check(f.tabelle_fahrzeuge.rowCount() > 0 and f.tabelle_kunden.rowCount() > 0,
          f"die echten Stammdaten sind geladen ({f.tabelle_kunden.rowCount()} Kunden, "
          f"{f.tabelle_fahrzeuge.rowCount()} Fahrzeuge)")
    check(not stub.kritisch,
          "KEIN Fehlerdialog – die Prüfung läuft auf den echten Daten durch"
          + ("" if not stub.kritisch else f" (bekam: {stub.kritisch[0][:200]})"))
    check(not any("apazität" in t or "apazitaet" in t for t in stub.kritisch),
          "insbesondere keine einzige Meldung „keine Kapazität“ mehr")
    check(ok is True, "_pruefe_eingaben() gibt True zurück (▶ Berechnen darf starten)")
    f.close()
    app.processEvents()


def test_b_fahrzeuge_spalten_und_roundtrip(app, tmp: Path):
    """(b) FAHRZEUGE_SPALTEN IST das CSV-Schema (_speichere_tabelle schreibt Kopfzeile UND
    Inhalt genau danach). Steht dort eine Spalte zu viel, kommt die Ladung durch die
    Hintertür zurück; fehlt eine, ist sie nach dem nächsten Speichern lautlos gelöscht."""
    print("test_b_fahrzeuge_spalten_und_roundtrip")
    check("kapazitaet" not in app_gui.FAHRZEUGE_SPALTEN,
          f"'kapazitaet' steht nicht mehr in FAHRZEUGE_SPALTEN (ist {app_gui.FAHRZEUGE_SPALTEN})")
    check(app_gui.FAHRZEUGE_SPALTEN == ["name", "fahrer", "anker_typ", "anker_zeit", "gesperrt"],
          "FAHRZEUGE_SPALTEN = name, fahrer, anker_typ, anker_zeit, gesperrt")

    f = _fenster(app, tmp)
    pfad = tmp / "daten" / "fahrzeuge.csv"

    # Kopfzeile der ECHTEN Datei (die Gruppe A umgeschrieben hat) muss dazu passen.
    with open(pfad, encoding="utf-8-sig", newline="") as fh:
        kopf_vorher = next(csv.reader(fh))
    check(kopf_vorher == app_gui.FAHRZEUGE_SPALTEN,
          f"daten/fahrzeuge.csv hat genau diese Kopfzeile (ist {kopf_vorher})")

    # Alle Spalten, die BLEIBEN, füllen – und nachsehen, ob sie ein Speichern überleben.
    werte = {"fahrer": "Anna Weber", "anker_typ": "abfahrt",
             "anker_zeit": "08:00", "gesperrt": "ja"}
    for spalte, wert in werte.items():
        f.tabelle_fahrzeuge.setItem(0, app_gui.FAHRZEUGE_SPALTEN.index(spalte),
                                    QTableWidgetItem(wert))
    f._speichere_tabelle(f.tabelle_fahrzeuge, app_gui.FAHRZEUGE_SPALTEN, pfad, still=True)

    with open(pfad, encoding="utf-8-sig", newline="") as fh:
        zeilen = list(csv.DictReader(fh))
    check("kapazitaet" not in (zeilen[0].keys() if zeilen else {}),
          "die geschriebene CSV hat KEINE Spalte 'kapazitaet' mehr")
    for spalte, wert in werte.items():
        check(zeilen and zeilen[0].get(spalte) == wert,
              f"'{spalte}' überlebt das Speichern (ist {zeilen[0].get(spalte)!r})")
    f.close()
    app.processEvents()


def test_d_bedarf_grenzfaelle(app, tmp: Path):
    """(d) bedarf ist Pflicht und muss 1…MAX_RUNDEN sein – mit Zeilennummer, VOR dem Lauf.
    Lieber zwei Sekunden als sieben Minuten (und im Fall bedarf=0: als ein Kunde, der
    lautlos aus dem Plan fällt, weil er in keiner Runde fährt)."""
    print("test_d_bedarf_grenzfaelle")
    f = _fenster(app, tmp)
    spalte = app_gui.KUNDEN_SPALTEN.index("bedarf")
    zeile = 0
    original = f._lies_zelle(f.tabelle_kunden, zeile, spalte)
    max_runden = app_gui._max_runden()

    for roh, was in [("0", "0 (fährt in KEINER Runde)"),
                     (str(max_runden + 1), f"{max_runden + 1} (mehr als es Runden gibt)"),
                     ("-1", "-1 (negativ)"),
                     ("zehn", "'zehn' (keine Zahl)"),
                     ("", "leer")]:
        f.tabelle_kunden.setItem(zeile, spalte, QTableWidgetItem(roh))
        stub = _DialogStub().install()
        try:
            ok = f._pruefe_eingaben()
        finally:
            stub.restore()

        text = stub.kritisch[0] if stub.kritisch else ""
        check(ok is False and bool(stub.kritisch),
              f"bedarf {was}: ▶ Berechnen wird abgebrochen")
        check(f"Zeile {zeile + 1}" in text,
              f"bedarf {was}: die Meldung nennt die ZEILENNUMMER ({zeile + 1})")
        check("Belieferungen" in text,
              f"bedarf {was}: die Meldung spricht von Belieferungen pro Tag, nicht von Menge")

    # Gültiger Wert → wieder sauber (die Prüfung ist nicht generell kaputt).
    f.tabelle_kunden.setItem(zeile, spalte, QTableWidgetItem(original or "1"))
    stub = _DialogStub().install()
    try:
        ok = f._pruefe_eingaben()
    finally:
        stub.restore()
    check(ok is True and not stub.kritisch,
          f"bedarf {original or '1'} (gültig) → kein Fehler")

    # prio: leer ist erlaubt (Default 2), 7 nicht.
    sp_prio = app_gui.KUNDEN_SPALTEN.index("prio")
    f.tabelle_kunden.setItem(zeile, sp_prio, QTableWidgetItem("7"))
    stub = _DialogStub().install()
    try:
        ok = f._pruefe_eingaben()
    finally:
        stub.restore()
    check(ok is False and any("riorität" in t for t in stub.kritisch),
          "prio 7 → benannter Fehler (erlaubt sind 1, 2, 3)")

    f.close()
    app.processEvents()


def main() -> int:
    test_grep_kapazitaet_ist_wirklich_raus()
    test_dummy_generator_ist_archiviert()

    app = QApplication.instance() or QApplication([])
    for fn in (test_a_pruefe_eingaben_auf_echten_daten,
               test_b_fahrzeuge_spalten_und_roundtrip,
               test_d_bedarf_grenzfaelle):
        tmp = Path(tempfile.mkdtemp(prefix="opentour-kap-raus-"))
        try:
            fn(app, tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    print()
    if _fehler:
        print(f"FEHLGESCHLAGEN: {len(_fehler)} Prüfung(en):")
        for f in _fehler:
            print("  - " + f)
        return 1
    print("ALLE TESTS GRÜN ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
