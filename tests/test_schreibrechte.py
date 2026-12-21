#!/usr/bin/env python3
"""Wem gehört die Ergebnisdatei? (14.07.2026)

Toms Meldung lautete:

    [FEHLER] Eingabe-Stand konnte nicht gespeichert werden:
    [Errno 13] Keine Berechtigung: output/.eingabe_stand.json

Gemessene Ursache: Der app-Container lief als ROOT (kein `user:` in docker-compose.yml, kein
`USER` im Dockerfile) und legte im Bind-Mount `.:/app` seine Ergebnisse an – dashboard.html,
karte.html, report.md, verbesserungen.json, .eingabe_stand.json, alle tour_*.pdf. Sie gehörten
danach root:root 0644. Die GUI läuft als normaler Nutzer; ihr `open(pfad, "w")` braucht
Schreibrecht AN DER DATEI und bekam EACCES.

`output/` selbst gehörte dem Nutzer, mode 0755. Er durfte dort ANLEGEN und LÖSCHEN – nur nicht
ÜBERSCHREIBEN. Genau dieser Unterschied ist der ganze Bug. `tours.json` entkam ihm allein
deshalb, weil common/editor.py über eine Temp-Datei plus os.replace() schreibt: Dabei entsteht
eine NEUE Datei, die dem Schreiber gehört.

Dieser Test prüft BEIDE Hälften der Reparatur:

1. DIE HÄLFTE, DIE OHNE DOCKER PRÜFBAR IST (und die eigentliche): Jeder Schreibvorgang geht
   durch common/atomar.py. Der Beweis wird HERGESTELLT, nicht behauptet – die Zieldatei wird
   auf 0444 gesetzt (schreibgeschützt, wie eine fremde root-Datei aus Sicht des Nutzers). Ein
   `open(…, "w")` scheitert daran; der Helfer muss trotzdem durchkommen, weil das VERZEICHNIS
   schreibbar ist. Ohne die Reparatur wäre jede dieser Prüfungen rot gewesen.
   (Als root läuft der Test nicht sinnvoll – root ignoriert die Dateirechte. Dann wird die
   Rechteprobe übersprungen und gesagt, warum.)

2. DASS DER CONTAINER NICHT MEHR ALS ROOT LÄUFT: `user:` steht in docker-compose.yml – und
   zwar NICHT als ${UID}. UID ist eine Shell-Variable (fish/bash) und wird nicht exportiert;
   Compose substituierte sie leer zu `user: ":"`, und der Container startete gar nicht erst.

    python3 tests/test_schreibrechte.py
"""
import json
import os
import shutil
import stat
import sys
import tempfile
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))

from common import atomar, stand                      # noqa: E402

_fehler: list[str] = []
_ROOT = (os.geteuid() == 0)


def check(bedingung, name: str) -> None:
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


def _schreibgeschuetzt(pfad: Path, inhalt: str = "ALT") -> Path:
    """Eine Datei, die der Prozess NICHT überschreiben darf – der Stellvertreter für die
    root-Datei aus dem Container."""
    pfad.write_text(inhalt, encoding="utf-8")
    pfad.chmod(0o444)
    return pfad


def _open_w_scheitert(pfad: Path) -> bool:
    """Die Kontrollprobe: Ohne den Helfer geht es NICHT. Ohne diese Zeile prüfte der Test
    womöglich gegen eine Datei, die ohnehin schreibbar war – und wäre grün, ohne etwas zu
    beweisen."""
    try:
        with open(pfad, "w", encoding="utf-8"):
            pass
    except PermissionError:
        return True
    return False


# --- 1. Der Helfer -------------------------------------------------------------------------

def pruefe_helfer(tmp: Path) -> None:
    print("\n[1] common/atomar.py – ersetzt eine Datei, die dem Prozess nicht gehört")

    ziel = _schreibgeschuetzt(tmp / "dashboard.html")
    if _ROOT:
        print("  ! Der Test läuft als root – Dateirechte greifen nicht. Rechteprobe "
              "übersprungen (auf dem Entwicklerrechner läuft er als Nutzer).")
    else:
        check(_open_w_scheitert(ziel),
              "Kontrollprobe: open(0444-Datei, \"w\") scheitert wirklich mit EACCES")

    atomar.schreibe_text(ziel, "NEU")
    check(ziel.read_text(encoding="utf-8") == "NEU",
          "schreibe_text ersetzt die schreibgeschützte Datei (Verzeichnis genügt)")
    check(stat.S_IMODE(ziel.stat().st_mode) == 0o644,
          "die neue Datei ist 0644 – nicht 0600 aus der Temp-Datei geerbt")

    zjson = _schreibgeschuetzt(tmp / "verbesserungen.json", '{"alt": 1}')
    atomar.schreibe_json(zjson, {"neu": 2}, indent=1)
    check(json.loads(zjson.read_text(encoding="utf-8")) == {"neu": 2},
          "schreibe_json ersetzt die schreibgeschützte Datei")

    # Die Temp-Datei MUSS neben dem Ziel liegen: os.replace scheitert über
    # Dateisystemgrenzen mit EXDEV. Wer sie nach /tmp legt, hat kein atomares Ersetzen,
    # sondern einen Fehler beim Ersetzen – der erst auf einem anderen Rechner auffällt.
    fremd = Path(tempfile.mkdtemp())
    try:
        (fremd / "x.tmp").write_text("x", encoding="utf-8")
        try:
            atomar.ersetze(fremd / "x.tmp", tmp / "y.html")
            geblockt = False
        except ValueError:
            geblockt = True
        check(geblockt, "ersetze() weist eine Temp-Datei aus einem FREMDEN Verzeichnis ab (EXDEV)")
    finally:
        shutil.rmtree(fremd, ignore_errors=True)

    # Keine Leichen: Jede Temp-Datei ist entweder zum Ziel geworden oder weggeräumt.
    reste = [p.name for p in tmp.iterdir() if p.name.endswith(".tmp")]
    check(not reste, f"keine Temp-Datei bleibt liegen (gefunden: {reste})")


def pruefe_abbruch(tmp: Path) -> None:
    """Scheitert der Schreiber MITTENDRIN, muss die alte Datei unversehrt bleiben.

    Für die PDFs ist das kein Luxus: Ein halb gebautes tour_7.pdf sieht aus wie ein echtes und
    lässt sich ausdrucken. Ein Fahrer führe damit eine Tour, die es nicht gibt."""
    print("\n[2] Ein abgebrochener Schreibvorgang zerstört das alte Ergebnis nicht")
    ziel = tmp / "tour_7.pdf"
    ziel.write_text("GUTES ALTES PDF", encoding="utf-8")
    try:
        with atomar.ziel_datei(ziel) as roh:
            roh.write_text("halbes PDF", encoding="utf-8")
            raise RuntimeError("Absturz im Aufbau")
    except RuntimeError:
        pass
    check(ziel.read_text(encoding="utf-8") == "GUTES ALTES PDF",
          "nach einer Exception steht noch die ALTE Datei da")
    check(not [p for p in tmp.iterdir() if p.name.endswith(".tmp")],
          "die halbfertige Temp-Datei ist weggeräumt")


# --- 3. Die echte Meldung: der Eingabe-Stand --------------------------------------------

def pruefe_eingabe_stand(tmp: Path) -> None:
    """Genau der Pfad aus Toms Meldung: output/.eingabe_stand.json."""
    print("\n[3] common.stand.schreibe() – die Datei aus der Fehlermeldung")
    out = tmp / "output"
    out.mkdir()
    ziel = _schreibgeschuetzt(out / ".eingabe_stand.json", '{"route": "alt"}')
    if not _ROOT:
        check(_open_w_scheitert(ziel),
              "Kontrollprobe: die Datei ist wirklich nicht überschreibbar")
    stand.schreibe(ziel, {"route": "neu", "zeit": "neu"})
    check(stand.lade(ziel) == {"route": "neu", "zeit": "neu"},
          "stand.schreibe() gelingt trotzdem – die Meldung „Keine Berechtigung“ kann nicht "
          "wiederkommen")


# --- 4. Und der Container legt gar nicht erst root-Dateien an ----------------------------

def pruefe_compose() -> None:
    print("\n[4] docker-compose.yml – der app-Container läuft nicht mehr als root")
    text = (_REPO / "docker-compose.yml").read_text(encoding="utf-8")
    app = text.split("\n  app:", 1)[-1].split("\nvolumes:", 1)[0]
    # Nur die echten Anweisungen, keine Kommentare – sonst prüft der Test seine eigene
    # Warnung („NICHT ${UID} schreiben“) und meldet sie als Verstoß.
    code = "\n".join(z for z in app.splitlines() if not z.strip().startswith("#"))
    user_zeilen = [z for z in code.splitlines() if z.strip().startswith("user:")]
    check(len(user_zeilen) == 1, "der app-Service hat genau ein `user:`-Feld")
    uz = user_zeilen[0] if user_zeilen else ""
    check("${UID" not in uz and "${GID" not in uz,
          "es steht NICHT ${UID} da (Shell-Variable, wird nicht exportiert → `user: \":\"`)")
    check("HOST_UID" in uz and "HOST_GID" in uz,
          "eigene Schlüssel HOST_UID/HOST_GID mit Default")
    check(":-1000" in uz, "mit Default 1000 – der Container startet auch ohne .env-Eintrag")
    check("PYTHONDONTWRITEBYTECODE" in code,
          "PYTHONDONTWRITEBYTECODE gesetzt (sonst legt Python __pycache__ im Bind-Mount an)")
    check("HOME:" in code, "HOME gesetzt (uid 1000 hat im Image keinen passwd-Eintrag)")

    # ENV_ROUTE ist eine WHITELIST. Stünden HOST_UID/HOST_GID darin, meldete die App nach
    # dem Eintragen in die .env „Ergebnis veraltet“ – für eine Zahl, die keine einzige Route
    # berührt. Genau die Sorte falscher Alarm, die man nach dreimal Wegklicken nicht mehr liest.
    check("HOST_UID" not in stand.ENV_ROUTE and "HOST_GID" not in stand.ENV_ROUTE,
          "stand.ENV_ROUTE enthält HOST_UID/HOST_GID NICHT (kein falsches „veraltet“)")


# --- 5. Niemand schreibt am Helfer vorbei ------------------------------------------------

def pruefe_keine_nackten_schreiber() -> None:
    """Der Test, der die Reparatur festhält: Kein Ergebnis-Exporter darf wieder direkt
    `open(…, "w")` oder `Path.write_text` auf eine Datei in output/ loslassen."""
    print("\n[5] Kein Exporter schreibt am Helfer vorbei")
    import ast
    dateien = [
        _REPO / "common" / "stand.py",
        _REPO / "orchestrator" / "run_pipeline.py",
        _REPO / "output-agent" / "map_export.py",
        _REPO / "output-agent" / "dashboard_export.py",
        _REPO / "output-agent" / "pdf_export.py",
        _REPO / "scripts" / "verbesserungen.py",
    ]
    for pfad in dateien:
        baum = ast.parse(pfad.read_text(encoding="utf-8"))
        treffer = []
        for k in ast.walk(baum):
            if not isinstance(k, ast.Call):
                continue
            f = k.func
            # open(..., "w"/"wb"/"a")
            if isinstance(f, ast.Name) and f.id == "open":
                modi = [a.value for a in k.args[1:2] if isinstance(a, ast.Constant)]
                modi += [kw.value.value for kw in k.keywords
                         if kw.arg == "mode" and isinstance(kw.value, ast.Constant)]
                if any(isinstance(m, str) and ("w" in m or "a" in m) for m in modi):
                    treffer.append(f"open(…, {modi[0]!r}) in Zeile {k.lineno}")
            # Path(...).write_text / .write_bytes
            if isinstance(f, ast.Attribute) and f.attr in ("write_text", "write_bytes"):
                treffer.append(f".{f.attr}() in Zeile {f.lineno}")
        check(not treffer, f"{pfad.relative_to(_REPO)}: {treffer or 'geht durch common/atomar.py'}")


def pruefe_pdf(tmp: Path) -> None:
    """pdf_export ist der Sonderfall, den der AST-Scan NICHT sieht.

    Dort schreibt nicht Python, sondern reportlab: Es bekommt den Pfad und öffnet ihn selbst.
    Der Scan oben findet kein `open()` – und der Exporter wäre trotzdem an genau demselben
    EACCES gestorben (30 root-eigene tour_*.pdf lagen in output/). Also nicht ins Markup
    schauen, sondern MESSEN: ein PDF über eine schreibgeschützte Datei schreiben."""
    print("\n[6] pdf_export – reportlab schreibt über eine fremde Datei hinweg")
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "pdf_export", _REPO / "output-agent" / "pdf_export.py")
    pdf_export = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pdf_export)
    if not pdf_export._REPORTLAB_OK:
        print("  ! reportlab fehlt auf dem Host – Prüfung übersprungen (läuft im Container).")
        return

    ziel = _schreibgeschuetzt(tmp / "tour_1.pdf", "ALTES PDF")
    if not _ROOT:
        check(_open_w_scheitert(ziel), "Kontrollprobe: das alte tour_1.pdf ist nicht "
                                       "überschreibbar (wie eine root-Datei aus dem Container)")
    tour = {"tour_id": 1, "runde": 1, "fahrer": "Fahrer 1", "vehicle_name": "Wagen 1",
            "start_sek": 23400, "ende_sek": 30000, "fahrzeit_sek": 3600, "distanz_m": 42000,
            "stopps": [{"seq": 1, "stop_typ": "kunde", "ref_key": "c:1", "name": "Kunde A",
                        "adresse": "Musterweg 1", "lat": 52.53, "lon": 13.41,
                        "ankunft_sek": 25000, "abfahrt_sek": 25180, "runde": 1}]}
    pdf_export.pdf_schreiben(tour, {"name": "Depot", "lat": 52.52, "lon": 13.405},
                             {"wechselzeit_sek": 900}, ziel)
    check(ziel.read_bytes().startswith(b"%PDF"),
          "pdf_schreiben() ersetzt das schreibgeschützte PDF (und es ist ein echtes PDF)")
    check(not [p for p in tmp.iterdir() if p.name.endswith(".tmp")],
          "keine Temp-Datei bleibt neben dem PDF liegen")
    # Die Waisen-Räumung globt `tour_*.pdf`. Träfe sie die Temp-Dateien, löschte ein Lauf
    # seine eigenen frischen PDFs.
    check(not list(tmp.glob("tour_*.pdf.*")) and not list(tmp.glob("tour_*.tmp")),
          "die Temp-Namen fallen nicht unter das Waisen-Muster tour_*.pdf")


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="ot_schreibrechte_"))
    try:
        pruefe_helfer(tmp)
        pruefe_abbruch(tmp)
        pruefe_eingabe_stand(tmp)
        pruefe_compose()
        pruefe_keine_nackten_schreiber()
        pdf_tmp = tmp / "pdf"
        pdf_tmp.mkdir()
        pruefe_pdf(pdf_tmp)
        print()
        if _fehler:
            print(f"FEHLGESCHLAGEN ({len(_fehler)}):")
            for f in _fehler:
                print("  - " + f)
            return 1
        print("ALLES GRÜN")
        return 0
    finally:
        # chmod zurück, sonst kann rmtree die 0444-Dateien nicht wegräumen (die Verzeichnisse
        # sind schreibbar, also geht es – aber nur, wenn niemand sie vorher schreibgeschützt hat).
        for p in tmp.rglob("*"):
            if p.is_file():
                p.chmod(0o644)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
