"""Was hat sich geändert – die Route oder nur die Uhrzeit? (13.07.2026)

Bisher galt: Ist irgendeine Eingabedatei jünger als `tours.json`, ist das Ergebnis veraltet
(reiner Zeitstempel-Vergleich). Das war zu grob und in der Praxis irreführend – ein Klick auf
„Fahrer vorschlagen“ schreibt `fahrzeuge.csv` und das Ergebnis galt sofort als veraltet,
obwohl keine einzige Route betroffen war. Wer das ernst nahm, rechnete sieben Minuten für
nichts.

Deshalb wird hier der INHALT der Eingaben verglichen, getrennt nach Wirkung:

  route  – ändert die Stoppfolge: Kunden (inkl. Belieferungen/Tag, Prio und Zeitfenster – der
           Solver plant danach), Übergabepunkte, gesperrte Fahrzeuge, Depot, Halte-/Fahrzeit-
           Parameter, Rundenzeiten, Solver-Einstellungen. Nur DAS verlangt einen neuen
           Solverlauf (▶ Berechnen, ~7 min).
  zeit   – verschiebt nur Uhrzeiten: die Zeitanker der Fahrzeuge. Die Stoppfolge bleibt, also
           genügt Nachrechnen (`editor.zeiten_neu`, gemessen 0,4 s für 11 Touren / 272 Stopps).
  (nichts) – rein organisatorisch: die Spalte `fahrer`, der Depot-NAME. Sie ändern weder
           Route noch Uhrzeit.

Der Anker ist bewusst „zeit“ und nicht „route“, obwohl der Solver ihn kennt: Ein neuer Lauf
könnte die Touren anders auf die Fahrzeuge verteilen, aber die vorhandene Planung bleibt
gültig und fahrbar – sie wird nur nachgerechnet. Genau so arbeitet der Zeitanker-Inspector
schon lange („Zeit übernehmen“ rechnet ohne Solverlauf).
"""
from __future__ import annotations

import hashlib
import json

from . import atomar, csvlesen

# .env-Schlüssel, die in die Routenberechnung eingehen.
# ACHTUNG: Die Namen müssen EXAKT so heißen wie in config.py und in der .env. Hier standen
# erfundene Varianten (HALTEZEIT_SEK, SOLVER_TIME_LIMIT_S, SEED) – Schlüssel, die es nirgends
# gibt. Wirkung: Wer die Haltezeit oder das Solver-Limit änderte, bekam KEIN „Ergebnis
# veraltet“ und plante seelenruhig mit dem alten Ergebnis weiter. Ein Tippfehler, den man
# nicht sieht, weil das Programm dabei nicht abstürzt – es schweigt nur.
#
# RUNDE_1..4_START, MAX_RUNDEN, WECHSELZEIT_MIN und ARBEITSZEIT_H stehen seit dem
# Runden-Umbau (13.07.2026) hier drin: Ab Etappe 2 sind sie echte Solver-Parameter
# (Rundenstart hart, `End.SetMax(nächster Rundenstart − Beladezeit)` bzw.
# `End.SetMax(Rundenstart + Arbeitszeit)`). Sie sind der größte Hebel auf die Fahrerzahl –
# ein falsch-positives „veraltet“ ist harmlos, ein falsch-negatives wäre ein Plan, den
# niemand als veraltet erkennt.
#
# Ebenso die FRISTEN, der RÜCKKEHR-MODUS und die PRIO: Sie sind seit dem Runden-Umbau die
# eigentlichen Solver-Parameter – die Frist setzt das Zeitfenster am Kunden, der Modus
# entscheidet, ob der Wagen zur Frist im Hof stehen muss (gemessen: 14 statt 12 Fahrer), die
# Prio verengt das Fenster der Prio-1-Kunden. Wer sie im Cockpit verstellt und die Warnung
# „Ergebnis veraltet“ NICHT bekäme, verhandelte mit den Zahlen der alten Zusage – genau der
# Fehler, den das Cockpit verhindern soll.
ENV_ROUTE = (
    "DEPOT_LAT", "DEPOT_LON", "HALTEZEIT_MIN", "MAX_TOURDAUER_H", "TIME_FACTOR",
    "SOLVER_LIMIT_TIME_S", "SOLVER_LIMIT_MODE", "SOLVER_LIMIT_SOLUTIONS",
    # RANDOM_SEED ist hier RAUS: Er wirkt nicht auf den Solver (OR-Tools kennt kein
    # Seed-Feld), erzwang aber ein „Ergebnis veraltet" und damit einen Lauf über
    # sieben Minuten, der sich vom vorigen um nichts unterscheiden konnte.
    "TOUR_START", "OSRM_DATA",
    "RUNDE_1_START", "RUNDE_2_START", "RUNDE_3_START", "RUNDE_4_START",
    "RUNDE_1_FRIST", "RUNDE_2_FRIST", "RUNDE_3_FRIST", "RUNDE_4_FRIST",
    "RUECKKEHR_MODUS", "RUECKKEHR_STRAFE", "PRIO_ANTEIL", "PRIO_QUELLE",
    "MAX_RUNDEN", "WECHSELZEIT_MIN", "ARBEITSZEIT_H", "LEERLAUF_GEWICHT",
)

# Spalten der fahrzeuge.csv nach Wirkung. `fahrer` steht in KEINER Liste – das ist der Punkt.
FAHRZEUG_ROUTE = ("name", "gesperrt")
FAHRZEUG_ZEIT = ("name", "anker_typ", "anker_zeit")


def _csv_teil(pfad, spalten=None) -> str:
    """Normalisierter Textabzug einer CSV – nur die genannten Spalten, Zeilen sortiert.

    Sortiert, weil eine umsortierte Datei dieselben Daten enthält; getrimmt, weil ein
    Leerzeichen keine Planungsänderung ist."""
    rows = csvlesen.lies(pfad)
    if not rows:
        return ""
    felder = spalten or sorted(rows[0].keys())
    zeilen = []
    for row in rows:
        zeilen.append("|".join((row.get(f) or "").strip() for f in felder))
    return "\n".join(sorted(zeilen))


def _env_teil(pfad, schluessel) -> str:
    werte = {}
    try:
        for zeile in open(pfad, encoding="utf-8"):
            zeile = zeile.strip()
            if not zeile or zeile.startswith("#") or "=" not in zeile:
                continue
            k, v = zeile.split("=", 1)
            k = k.strip()
            if k in schluessel:
                werte[k] = v.strip()
    except OSError:
        return ""
    return "\n".join(f"{k}={werte[k]}" for k in sorted(werte))


def _hash(*teile: str) -> str:
    h = hashlib.sha1()
    for t in teile:
        h.update(t.encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


def eingabe_stand(daten_dir, env_pfad) -> dict:
    """Fingerabdruck der Eingaben, getrennt nach Wirkung: {"route": …, "zeit": …}."""
    daten_dir = str(daten_dir).rstrip("/")
    return {
        "route": _hash(
            _csv_teil(f"{daten_dir}/kunden.csv"),
            _csv_teil(f"{daten_dir}/uebergabepunkte.csv"),
            _csv_teil(f"{daten_dir}/fahrzeuge.csv", FAHRZEUG_ROUTE),
            _env_teil(env_pfad, ENV_ROUTE),
        ),
        "zeit": _hash(_csv_teil(f"{daten_dir}/fahrzeuge.csv", FAHRZEUG_ZEIT)),
    }


def lade(pfad) -> dict:
    try:
        with open(pfad, encoding="utf-8") as fh:
            daten = json.load(fh)
        return daten if isinstance(daten, dict) else {}
    except (OSError, ValueError):
        return {}


def schreibe(pfad, stand: dict) -> None:
    # Atomar (common/atomar.py): `open(pfad, "w")` braucht Schreibrecht AN DER DATEI. Lag dort
    # noch eine Datei aus einem Container-Lauf als root, scheiterte die GUI mit EACCES – und
    # ohne Fingerabdruck meldet sie über einem frischen Plan „Ergebnis veraltet“.
    atomar.schreibe_json(pfad, stand)


def vergleiche(jetzt: dict, gespeichert: dict) -> dict:
    """{"route": bool, "zeit": bool} – was ist seit dem letzten Lauf anders?

    Ohne gespeicherten Stand (CLI-Lauf, altes Ergebnis) wird NICHTS behauptet: Beides False,
    der Aufrufer fällt auf den Zeitstempel-Vergleich zurück. Eine erfundene Warnung wäre
    schlimmer als keine."""
    if not gespeichert or "route" not in gespeichert:
        return {"route": False, "zeit": False, "unbekannt": True}
    return {
        "route": jetzt.get("route") != gespeichert.get("route"),
        "zeit": jetzt.get("zeit") != gespeichert.get("zeit"),
        "unbekannt": False,
    }


# --- Der Parameter-Wächter -----------------------------------------------------------------
#
# Ein HASH sagt nur „veraltet". Das reicht nicht, und zwar aus einem Grund, der dieses Projekt
# am 13.07.2026 zwei Fahrer gekostet hat:
#
# In der .env standen R2 ab 09:45 und R3 ab 12:00 statt der dokumentierten 09:30 / 11:45.
# Beide Runden hatten damit eine Viertelstunde WENIGER (die Fristen blieben stehen). Runde 2
# ist der Engpass des ganzen Plans – die App hatte das selbst herausgefunden. Der nächste Lauf
# brauchte zwei Fahrer mehr und fuhr gut 200 km weiter.
#
# Der Fingerabdruck hätte hier NICHT gewarnt: Es wurde ja neu gerechnet, der Plan war frisch,
# der Hash stimmte. Nur wusste niemand, WAS sich geändert hatte und WAS es kostete. Genau das
# ist die Aufgabe dieser Software („sie soll Schwachstellen aufdecken") – und genau das hat
# sie nicht getan.
#
# Deshalb: ein DIFF, kein Hash. Er vergleicht, WOMIT gerechnet wurde (meta aus tours.json),
# gegen das, WAS JETZT eingestellt ist (config) – und benennt jede Abweichung beim Namen.

def _hhmm(sek) -> str:
    s = int(sek) % 86400
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}"


def _min(sek) -> str:
    return f"{int(sek) // 60} min"


# (meta-Feld, config-Attribut, Anzeigename, Formatierer)
_ZUSAGEN = [
    ("wechselzeit_sek", "WECHSELZEIT_SEK", "Beladezeit", _min),
    ("haltezeit_sek", "HALTEZEIT_SEK", "Haltezeit je Kunde", _min),
    ("arbeitszeit_sek", "ARBEITSZEIT_SEK", "Arbeitstag", lambda s: f"{int(s) / 3600:.1f} h"),
    ("rueckkehr_modus", "RUECKKEHR_MODUS", "Rückkehr-Modus", str),
    ("prio_anteil", "PRIO_ANTEIL", "Prio-Anteil", lambda v: f"{float(v) * 100:.0f} %"),
    ("prio_quelle", "PRIO_QUELLE", "Prio-Quelle", str),
    ("leerlauf_gewicht", "LEERLAUF_GEWICHT", "Leerlauf-Gewicht", lambda v: f"{float(v):.2f}"),
]


def zusagen_diff(meta: dict, cfg=None) -> list:
    """Was ist an den ZUSAGEN anders als in dem Plan, der gerade auf dem Tisch liegt?

    Rückgabe: [{"name", "im_plan", "jetzt"}] – leer heißt: der Plan wurde mit genau diesen
    Einstellungen gerechnet. Nicht leer heißt: Die Zahlen im Plan gehören zu ANDEREN Zusagen
    als die, die gerade im Cockpit stehen.
    """
    if cfg is None:
        import config as cfg           # noqa: PLC0415 – lokal, damit stand.py testbar bleibt
    meta = meta or {}
    if not meta:
        return []
    abweichungen = []

    # Die Runden zuerst: Sie sind der größte Hebel auf die Fahrerzahl.
    for feld, attr, wort in (("runden_starts_sek", "RUNDEN_STARTS_SEK", "Abfahrt"),
                             ("runden_fristen_sek", "RUNDEN_FRISTEN_SEK", "Zusage")):
        im_plan = [int(x) for x in (meta.get(feld) or [])]
        jetzt = [int(x) for x in (getattr(cfg, attr, None) or [])]
        if not im_plan or not jetzt:
            continue
        for i in range(min(len(im_plan), len(jetzt))):
            if im_plan[i] != jetzt[i]:
                abweichungen.append({
                    "name": f"Runde {i + 1} · {wort}",
                    "im_plan": _hhmm(im_plan[i]),
                    "jetzt": _hhmm(jetzt[i]),
                })

    for feld, attr, name, fmt in _ZUSAGEN:
        if feld not in meta:
            continue                    # eine ältere tours.json kennt das Feld nicht
        jetzt = getattr(cfg, attr, None)
        if jetzt is None:
            continue
        try:
            gleich = abs(float(meta[feld]) - float(jetzt)) < 1e-9
        except (TypeError, ValueError):
            gleich = str(meta[feld]) == str(jetzt)
        if not gleich:
            abweichungen.append({"name": name,
                                 "im_plan": fmt(meta[feld]),
                                 "jetzt": fmt(jetzt)})
    return abweichungen


def verbesserungen_veraltet(daten: dict, cfg=None) -> list:
    """Gehört diese Verbesserungsliste noch zu den Zusagen, die gerade gelten?

    output/verbesserungen.json speichert die Parameter mit, unter denen sie gerechnet wurde –
    aber NIEMAND hat sie je verglichen. Und das normale ▶ Berechnen schreibt die Datei nicht
    neu (das tut nur „🔎 Verbesserungen suchen", 14 Solverläufe). Wer also den Rückkehr-Modus
    umstellte und neu rechnete, bekam einen Plan mit 14 Fahrern – und daneben eine
    Entscheidungsliste, die unbeirrt „Grundlinie: 12 Fahrer · 3.282 km" behauptete. Mit
    heutigem Datum. Genau die Sorte Zahl, die plausibel aussieht und falsch ist.
    """
    return zusagen_diff((daten or {}).get("parameter") or {}, cfg)
