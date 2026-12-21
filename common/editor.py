# common/editor.py – Kern des Routen-Editors: output/tours.json manuell umbauen.
#
# Reines Python-Modul OHNE Qt – die GUI (nächste Welle) ruft diese Funktionen auf.
# Arbeitsgrundlage ist die geladene Lösung (dict, Struktur wie output/tours.json);
# tours.json bleibt die EINE Wahrheit, alle Exporter lesen sie weiter.
#
# Grundsätze (Projektregeln):
#   - Nichts still verfälschen: ist OSRM nicht erreichbar, werden Zeiten NICHT
#     geschätzt, sondern die Tour als "zeiten_ungeprueft" markiert.
#   - Verletzungen (Tourdauer, Zeitfenster, Sync-Präzedenz, …) werden GEMELDET,
#     aber nie blockiert – der Planer entscheidet.
#   - Depots (erster/letzter Stopp) sind unantastbar.
#
# Läuft auf dem HOST: OSRM wird über http://localhost:<OSRM_PORT_HOST> (Default
# 5000) angesprochen, NICHT über config.OSRM_URL (Container-Name, auf dem Host
# nicht auflösbar).
import datetime
import json
import os
import shutil
import sys

import requests

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)

from common import kennzahlen  # noqa: E402
from common import nodes as nk  # noqa: E402

# Neue optionale Stopp-Felder des Editors (Schema-Erweiterung von tours.json):
#   ankunft_fix_sek : int  – fixierte Ankunft als UNTERGRENZE. Ist das Fahrzeug
#                            rechnerisch früher da, wartet es bis zur fixen Zeit;
#                            ist es später da, meldet pruefe() eine Verletzung.
#   notiz           : str  – freie Notiz des Planers je Stopp.
#
# Seit dem Runden-Umbau (13.07.2026) gibt es KEINE Ladungskette mehr: Die Ladekapazität
# ist laut Betrieb kein einschränkender Faktor, `ladung_nach` und das abgeleitete Stopp-Feld
# `bedarf` (Lademengen-Änderung) sind ersatzlos entfallen.


# --- OSRM-Zugriff vom Host ---------------------------------------------------

def _env_wert(name, default):
    """Wert aus Umgebung, sonst aus der .env in der Repo-Wurzel, sonst Default."""
    v = os.getenv(name)
    if v:
        return v
    env_pfad = os.path.join(_REPO, ".env")
    if os.path.exists(env_pfad):
        try:
            with open(env_pfad, encoding="utf-8") as fh:
                for zeile in fh:
                    zeile = zeile.strip()
                    if zeile.startswith(f"{name}="):
                        return zeile.split("=", 1)[1].strip() or default
        except OSError:
            pass
    return default


def osrm_url_host():
    """OSRM-Basis-URL vom Host aus (Compose veröffentlicht Port OSRM_PORT_HOST)."""
    return f"http://localhost:{_env_wert('OSRM_PORT_HOST', '5000')}"


def _koordinaten(punkte):
    """[(lat, lon), …] → OSRM-Koordinatenstring 'lon,lat;lon,lat;…'."""
    return ";".join(f"{lon},{lat}" for lat, lon in punkte)


def osrm_fahrzeiten(punkte, url=None, timeout=60):
    """Default-Implementierung von fahrzeit_fn: OSRM-Table-API auf dem Host.

    Rückgabe: (durations[][] in s, distances[][] in m). Wirft bei jedem Fehler
    (nicht erreichbar, Fehlercode) eine Exception – der Aufrufer (zeiten_neu)
    markiert die Tour dann ehrlich als ungeprüft statt zu schätzen."""
    basis = url or osrm_url_host()
    r = requests.get(f"{basis}/table/v1/driving/{_koordinaten(punkte)}",
                     params={"annotations": "duration,distance"}, timeout=timeout)
    r.raise_for_status()
    d = r.json()
    if d.get("code") != "Ok":
        raise RuntimeError(f"OSRM table: {d.get('code')} {d.get('message', '')}")
    return d.get("durations"), d.get("distances")


# --- Laden / Speichern -------------------------------------------------------

def lade(pfad):
    """tours.json laden – und sich merken, WIE die Datei beim Laden aussah.

    Der Fingerabdruck (`_geladen_von`) beantwortet später die Frage, die sonst niemand stellt:
    Ist die Datei inzwischen von JEMAND ANDEREM überschrieben worden?

    WARUM DAS ZÄHLT: Der Editor hält die Lösung im Speicher. Läuft parallel ein Solverlauf
    fertig (sieben Minuten sind lang), liegt danach eine ANDERE tours.json auf der Platte.
    Wer dann im Editor speichert, schreibt seinen alten Stand darüber – der neue ist nur noch
    im Backup zu finden, und niemand hat ihm gesagt, dass er gerade etwas überschrieben hat.

    Das Feld beginnt mit einem Unterstrich und wird von `speichere()` VOR dem Schreiben wieder
    entfernt: Es ist Buchhaltung des Editors, nicht Teil des Datenvertrags von tours.json.
    """
    with open(pfad, encoding="utf-8") as fh:
        sol = json.load(fh)
    if isinstance(sol, dict):
        sol["_geladen_von"] = _fingerabdruck(pfad)
    return sol


def _fingerabdruck(pfad):
    """(Änderungszeit, Größe) – reicht, um ein Überschreiben zu erkennen, und kostet nichts.
    Ein Hash über 2 MB JSON bei jedem Speichern wäre Verschwendung."""
    try:
        st = os.stat(pfad)
        return {"mtime": st.st_mtime, "groesse": st.st_size}
    except OSError:
        return None


def fremd_geaendert(sol, pfad) -> bool:
    """Hat jemand anders die Datei geschrieben, seit sie geladen wurde?

    False heißt: unverändert – oder wir wissen es nicht (dann wird NICHTS behauptet; eine
    erfundene Warnung ist schlimmer als keine).
    """
    alt = (sol or {}).get("_geladen_von")
    if not alt:
        return False
    jetzt = _fingerabdruck(pfad)
    if not jetzt:
        return False
    return (jetzt["mtime"], jetzt["groesse"]) != (alt["mtime"], alt["groesse"])


def speichere(sol, pfad, backup_dir=None):
    """Lösung nach tours.json schreiben. Ablauf (Reihenfolge = Sicherheitsnetz):

      1. Serialisieren im Speicher – schlägt das fehl, ist NICHTS angefasst.
      2. Backup der aktuellen Datei nach <backup_dir>/tours_<JJJJMMTT-HHMMSS>.json.
      3. Atomar schreiben (Temp-Datei + os.replace) – bei einem Fehler mittendrin
         bleibt das Original unversehrt.

    meta.manuell_bearbeitet wird auf den ISO-Zeitstempel gesetzt (die GUI warnt
    damit vor dem Überschreiben durch ▶ Berechnen) – aber ERST, wenn die Datei
    wirklich auf der Platte liegt. Sonst trüge eine nie gespeicherte Lösung im
    Speicher den Zeitstempel, obwohl das Schreiben fehlgeschlagen ist.
    Rückgabe: Pfad des Backups (None, wenn es noch keine Datei zu sichern gab)."""
    pfad = os.path.abspath(pfad)
    if backup_dir is None:
        backup_dir = os.path.join(os.path.dirname(pfad), "backups")

    # Schritt 1: auf einer Kopie stempeln und serialisieren. Schlägt das fehl,
    # ist weder die Datei noch das übergebene sol-Objekt angefasst.
    stempel_iso = datetime.datetime.now().isoformat(timespec="seconds")
    zu_schreiben = dict(sol)
    # Die Buchhaltung des Editors gehört NICHT in tours.json: `_geladen_von` merkt sich, wie
    # die Datei beim Laden aussah (siehe lade/fremd_geaendert). Landete es in der Datei, stünde
    # in jedem Exporter ein Feld, das niemand kennt – und beim nächsten Laden ein Fingerabdruck,
    # der auf sich selbst zeigt.
    zu_schreiben.pop("_geladen_von", None)
    zu_schreiben["meta"] = dict(sol.get("meta") or {})
    zu_schreiben["meta"]["manuell_bearbeitet"] = stempel_iso
    # Kein indent (wie run_pipeline.py/vrp_solver.py): rein maschinell gelesene Datei,
    # Pretty-Printing kostete +150 % Dateigröße ohne Nutzen.
    text = json.dumps(zu_schreiben, ensure_ascii=False)

    backup_pfad = None
    if os.path.exists(pfad):                               # Schritt 2: Backup
        os.makedirs(backup_dir, exist_ok=True)
        stempel = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_pfad = os.path.join(backup_dir, f"tours_{stempel}.json")
        lauf = 1
        while os.path.exists(backup_pfad):                 # zwei Speichern/Sekunde
            backup_pfad = os.path.join(backup_dir, f"tours_{stempel}-{lauf}.json")
            lauf += 1
        shutil.copy2(pfad, backup_pfad)

    tmp = pfad + ".tmp"                                    # Schritt 3: atomar
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, pfad)
    # Schritt 4: erst jetzt ist der Stempel wahr – auch im übergebenen Objekt.
    sol.setdefault("meta", {})["manuell_bearbeitet"] = stempel_iso
    # Der Fingerabdruck zeigt jetzt auf die Datei, die WIR gerade geschrieben haben. Ohne das
    # meldete der zweite Speichervorgang „jemand anders hat die Datei geändert“ – und der
    # Jemand wäre man selbst gewesen. Eine Warnung, die bei jedem zweiten Klick kommt, wird
    # weggeklickt; damit ist auch die echte wertlos.
    sol["_geladen_von"] = _fingerabdruck(pfad)
    return backup_pfad


# --- interne Helfer ----------------------------------------------------------

def _tour(sol, tour_id):
    for t in sol.get("touren", []) or []:
        if t.get("tour_id") == tour_id:
            return t
    raise ValueError(f"Tour {tour_id} nicht gefunden")


def _nach_umbau(tour):
    """Nach jeder Strukturänderung: seq neu nummerieren und die Zeiten als
    ungeprüft markieren (bis zeiten_neu läuft)."""
    for i, s in enumerate(tour.get("stopps", []) or []):
        s["seq"] = i
    tour["zeiten_ungeprueft"] = True


def _beweglicher_index(tour, idx, aktion):
    """Index prüfen: nur Stopps ZWISCHEN den Depots sind beweglich/änderbar."""
    stopps = tour.get("stopps", []) or []
    if not isinstance(idx, int) or idx < 0 or idx >= len(stopps):
        raise ValueError(f"Tour {tour.get('tour_id')}: Stopp-Index {idx} ungültig "
                         f"(0…{len(stopps) - 1})")
    if idx == 0 or idx == len(stopps) - 1 or stopps[idx].get("stop_typ") == "depot":
        raise ValueError(f"Tour {tour.get('tour_id')}: Depot-Stopp (Index {idx}) "
                         f"kann nicht {aktion} werden")
    return stopps


# --- Umbau-Operationen -------------------------------------------------------

def stopp_verschieben(sol, tour_id, von_idx, nach_idx):
    """Stopp innerhalb einer Tour an eine neue Position schieben.
    von_idx/nach_idx sind Listen-Indizes; Depots (erster/letzter) sind tabu."""
    tour = _tour(sol, tour_id)
    stopps = _beweglicher_index(tour, von_idx, "verschoben")
    _beweglicher_index(tour, nach_idx, "verdrängt")   # Ziel muss zwischen den Depots liegen
    s = stopps.pop(von_idx)
    stopps.insert(nach_idx, s)
    _nach_umbau(tour)
    return s


def stopp_entfernen(sol, tour_id, stopp_idx):
    """Stopp aus einer Tour entfernen und zurückgeben (für „in andere Tour einfügen")."""
    tour = _tour(sol, tour_id)
    stopps = _beweglicher_index(tour, stopp_idx, "entfernt")
    s = stopps.pop(stopp_idx)
    _nach_umbau(tour)
    return s


def _pruefe_passt_in_tour(tour, stopp, tour_id):
    """Darf dieser Stopp in diese Tour? Wirft ValueError, ändert NICHTS.

    RUNDEN-MODELL: Ein Stopp gehört in die Runde, für die er gedacht ist – die Belieferung um
    09:30 kann nicht in die 06:30-Tour geschoben werden, sie IST die zweite des Tages. Und
    derselbe Kunde kann in einer Runde nicht zweimal beliefert werden.

    WARUM DAS EINE EIGENE FUNKTION IST (teuer gelernt, 13.07.2026): Diese Prüfung stand
    zuerst IN stopp_einfuegen – und stopp_umhaengen ruft erst stopp_entfernen und DANN
    stopp_einfuegen. Die Prüfung schlug also zu, wenn der Stopp bereits aus seiner Tour
    entnommen war: Er lag in keiner Tour mehr, war nicht in der Ablage „Nicht zugeordnet",
    und der Undo-Stapel war leer. Ein Kunde verschwand lautlos aus dem Plan, und der Nutzer
    sah nur „Aktion fehlgeschlagen" und dachte, es sei nichts passiert. Reproduziert: 288 →
    287 Kundenstopps, und die 287 landeten so auf der Platte.

    Deshalb: ERST PRÜFEN, DANN ENTNEHMEN. Immer.
    """
    tour_runde = tour.get("runde")
    stopp_runde = stopp.get("runde")
    if not (tour_runde and stopp_runde):
        return
    if int(tour_runde) != int(stopp_runde):
        raise ValueError(
            f"{stopp.get('name') or stopp.get('ref_key')} ist die {stopp_runde}. Belieferung "
            f"des Tages und gehört in Runde {stopp_runde}. Tour {tour_id} fährt Runde "
            f"{tour_runde}.")
    doppelt = [s for s in (tour.get("stopps") or [])
               if s.get("ref_key") == stopp.get("ref_key")
               and s.get("stop_typ") == "kunde"
               and s is not stopp]
    if doppelt:
        raise ValueError(
            f"{stopp.get('name') or stopp.get('ref_key')} steht in Tour {tour_id} "
            f"(Runde {tour_runde}) bereits – derselbe Kunde kann in einer Runde nicht "
            f"zweimal beliefert werden.")


def stopp_einfuegen(sol, tour_id, stopp, ziel_idx):
    """Stopp (z. B. aus stopp_entfernen) in eine Tour einfügen.
    ziel_idx = 1 … len(stopps)−1 (Position VOR dem Stopp an ziel_idx;
    len−1 heißt: als letzter Stopp vor dem End-Depot)."""
    tour = _tour(sol, tour_id)
    stopps = tour.get("stopps", []) or []
    if not isinstance(ziel_idx, int) or ziel_idx < 1 or ziel_idx > len(stopps) - 1:
        raise ValueError(f"Tour {tour_id}: Einfüge-Index {ziel_idx} ungültig "
                         f"(1…{len(stopps) - 1})")
    _pruefe_passt_in_tour(tour, stopp, tour_id)

    stopps.insert(ziel_idx, stopp)
    _nach_umbau(tour)
    return stopp


def stopp_umhaengen(sol, von_tour_id, stopp_idx, nach_tour_id, ziel_idx):
    """Stopp von einer Tour in eine andere umhängen.

    ALLES PRÜFEN, BEVOR IRGENDETWAS ENTNOMMEN WIRD – sonst ist die Aktion nicht atomar und
    der Stopp fällt bei einem Fehlschlag zwischen die Touren (siehe _pruefe_passt_in_tour).
    """
    if von_tour_id == nach_tour_id:
        return stopp_verschieben(sol, von_tour_id, stopp_idx, ziel_idx)
    ziel_tour = _tour(sol, nach_tour_id)           # erst prüfen, dann entnehmen
    ziel_len = len(ziel_tour.get("stopps", []) or [])
    if not isinstance(ziel_idx, int) or ziel_idx < 1 or ziel_idx > ziel_len - 1:
        raise ValueError(f"Tour {nach_tour_id}: Einfüge-Index {ziel_idx} ungültig "
                         f"(1…{ziel_len - 1})")
    quelle = _tour(sol, von_tour_id)
    kandidat = (quelle.get("stopps") or [])[stopp_idx] \
        if 0 <= stopp_idx < len(quelle.get("stopps") or []) else None
    if kandidat is not None:
        _pruefe_passt_in_tour(ziel_tour, kandidat, nach_tour_id)

    s = stopp_entfernen(sol, von_tour_id, stopp_idx)
    return stopp_einfuegen(sol, nach_tour_id, s, ziel_idx)


# --- Umplanen: eine ganze Tour einem anderen Fahrer geben --------------------
#
# DIE OPERATION, DIE GEFEHLT HAT. Toms Umplanung („Fahrer 7 macht die Runde 4 von Fahrer 2,
# Fahrer 2 die Runde 3 von Fahrer 4 – und schon ist einer frei") war mit der App nicht
# ausdrückbar: KEINE Funktion änderte je `tour.fahrer` / `tour.fahrer_idx`. Der Menüpunkt
# „Fahrer für Tour N zuweisen…" versprach es wörtlich, schrieb aber in daten/fahrzeuge.csv –
# ans FAHRZEUG, über ALLE Runden hinweg. Eine einzelne Runde umzuhängen war unmöglich.
#
# Und die Zuordnung allein genügt nicht: Wer eine Tour bekommt, muss sie auch FAHREN können.
# Deshalb zieht fahrer_kette_neu() die Abfahrtszeiten seiner Touren nach – nach derselben
# Regel wie der Solver (vrp._slots): los = max(Rundenstart, Heimkehr + Beladezeit).

def _touren_des_fahrers(sol, fahrer_idx):
    """Alle Touren eines Fahrers, nach Runde sortiert."""
    touren = [t for t in (sol.get("touren") or [])
              if t.get("fahrer_idx") == fahrer_idx]
    return sorted(touren, key=lambda t: (t.get("runde") or 0, t.get("start_sek") or 0))


def fahrer_kette_neu(sol, fahrer_idx, fahrzeit_fn=None):
    """Die Touren EINES Fahrers der Reihe nach durchrechnen: Wer spät heimkommt, fährt später
    los. Genau die Regel aus vrp._slots() – nur eben nachträglich, für den Planer.

    Ohne das ist eine Umplanung eine Zahl ohne Deckung: Nimmt Fahrer 7 in Runde 1 Stopps ab,
    kommt er früher heim und könnte Runde 2 früher beginnen – das rechnete niemand nach. Und
    umgekehrt: Wer eine längere Tour übernimmt, kommt später heim und startet die nächste
    Runde später. Der Editor rechnete bisher nur die BERÜHRTEN Touren neu, nie die Folgetouren
    desselben Menschen.

    Rückgabe: (ok, meldungen). ok=False heißt: mindestens eine Tour konnte nicht gerechnet
    werden (OSRM weg) – ihre Zeiten sind als `zeiten_ungeprueft` markiert, nicht geschätzt.
    """
    meta = sol.get("meta") or {}
    starts = meta.get("runden_starts_sek") or []
    wechsel = int(meta.get("wechselzeit_sek") or 0)
    touren = _touren_des_fahrers(sol, fahrer_idx)
    ok, meldungen = True, []
    heimkehr = None

    for t in touren:
        r = t.get("runde")
        # Seine Abfahrt: frühestens zum Rundenstart, frühestens Beladezeit nach der Heimkehr.
        if r and 1 <= int(r) <= len(starts):
            rundenstart = int(starts[int(r) - 1])
            los = rundenstart if heimkehr is None else max(rundenstart, heimkehr + wechsel)
        elif heimkehr is not None:
            los = heimkehr + wechsel
        else:
            los = t.get("start_sek")

        if los is not None and t.get("start_sek") != los:
            t["start_sek"] = int(los)
            # Der Standard-Anker des Solvers zeigt auf den Rundenstart; anker_von() nimmt
            # deshalb start_sek. Ein vom Planer gesetzter Anker bleibt unangetastet.
            t["zeiten_ungeprueft"] = True

        gut, meldung = zeiten_neu(sol, t.get("tour_id"), fahrzeit_fn=fahrzeit_fn)
        if not gut:
            ok = False
            meldungen.append(meldung)
            # Ohne verlässliche Zeiten ist die Kette ab hier Spekulation – nicht weiterrechnen.
            heimkehr = t.get("ende_sek")
            continue
        heimkehr = t.get("ende_sek")
    return ok, meldungen


def _pruefe_fahrer_kann_tour(sol, tour, fahrer_idx):
    """Kann dieser Mensch die Tour überhaupt übernehmen? Wirft ValueError, ändert NICHTS.

    ERST PRÜFEN, DANN UMHÄNGEN (die Regel dieses Moduls, teuer gelernt). Geprüft wird nur das
    physisch UNMÖGLICHE – eine Überschneidung. Alles andere (zu knappe Beladezeit, zu langer
    Arbeitstag) wird GEMELDET, nicht blockiert: Der Planer entscheidet, ob er es in Kauf nimmt.
    """
    if tour.get("fahrer_idx") == fahrer_idx:
        return
    von, bis = tour.get("start_sek"), tour.get("ende_sek")
    if von is None or bis is None:
        return
    for andere in _touren_des_fahrers(sol, fahrer_idx):
        a_von, a_bis = andere.get("start_sek"), andere.get("ende_sek")
        if a_von is None or a_bis is None:
            continue
        if von < a_bis and a_von < bis:      # echte Überschneidung
            raise ValueError(
                f"{andere.get('fahrer')} fährt zu dieser Zeit schon Tour "
                f"{andere.get('tour_id')} ({nk.hhmm(a_von)}–{nk.hhmm(a_bis)}). "
                f"Tour {tour.get('tour_id')} läuft von {nk.hhmm(von)} bis {nk.hhmm(bis)} – "
                f"er kann nicht an zwei Orten gleichzeitig sein.")


def tour_fahrer_setzen(sol, tour_id, fahrer_idx, fahrer_name=None, fahrzeit_fn=None):
    """Eine ganze Tour einem anderen Fahrer geben.

    Rechnet danach die Ketten BEIDER Betroffenen neu (der abgebende Fahrer kommt früher heim,
    der übernehmende später) und schreibt meta.schichtplan_befunde + meta.fahrer_anzahl neu.
    Ohne das meldete die App den Plan weiter als fahrbar und zeigte die Fahrerzahl von gestern.

    Rückgabe: (befunde, meldungen) – befunde = was am neuen Schichtplan nicht stimmt
    (gemeldet, nicht blockiert); meldungen = Zeiten, die nicht gerechnet werden konnten.
    """
    tour = _tour(sol, tour_id)
    alt_idx = tour.get("fahrer_idx")
    fahrer_idx = int(fahrer_idx)

    _pruefe_fahrer_kann_tour(sol, tour, fahrer_idx)      # erst prüfen …

    # Im Runden-Modell IST fahrer_idx der Fahrzeug-Index (vrp._slots: ein Slot je Wagen,
    # Fahrer N fährt Wagen N). Wer die Tour übernimmt, fährt sie also mit SEINEM Wagen –
    # Wagenname und Farbe müssen mit, sonst zeigt die Karte den falschen Wagen und der Gantt
    # die falsche Farbe.
    geschwister = [t for t in (sol.get("touren") or [])
                   if t.get("fahrer_idx") == fahrer_idx and t is not tour]
    if fahrer_name is None:
        fahrer_name = next((t.get("fahrer") for t in geschwister if t.get("fahrer")),
                           f"Fahrer {fahrer_idx + 1}")
    tour["fahrer_idx"] = fahrer_idx                      # … dann umhängen
    tour["fahrer"] = str(fahrer_name)
    for feld in ("vehicle_name", "farbe"):
        wert = next((t.get(feld) for t in geschwister if t.get(feld)), None)
        if wert is not None:
            tour[feld] = wert

    meldungen = []
    for idx in {alt_idx, fahrer_idx}:                    # beide Ketten, alter Fahrer zuerst
        if idx is None:
            continue
        _, m = fahrer_kette_neu(sol, idx, fahrzeit_fn=fahrzeit_fn)
        meldungen += m

    return schichtplan_neu(sol), meldungen


# --- Umplanen: eine ganze Tour auflösen und verteilen ------------------------
#
# DIE ZWEITE OPERATION, DIE GEFEHLT HAT. Der Betriebsleiter, wörtlich (14.07.2026):
#
#   „beide Fahrer würden nur diese eine Tour fahren und hätten sonst nichts. […] bevor ich
#    2 Fahrer nur so fahren lasse, nehme ich die Touren und verteile die auf alle anderen
#    2er-Touren und plane so um, dass Fahrer 11, 4 und 8 halt länger unterwegs sind […] und
#    ich auf die beiden Fahrer 10 und 5 verzichten kann."
#
# Von Hand ging das bis heute nur Stopp für Stopp: jeder mit eigener Ziel- UND Positionswahl,
# und nach elf Gesten stand ein Plan da, in dem neun Zusagen gebrochen waren – gemessen. Die
# Idee war richtig, die Bedienung führte ihn in einen kaputten Plan.
#
# WARUM `tour_fahrer_setzen` DAS NICHT KONNTE: Beide Touren liegen in DERSELBEN Runde. Ein
# Fahrer kann nicht an zwei Orten gleichzeitig sein – die Prüfung blockiert (zu Recht). Eine
# Tour auflösen heißt nicht, sie jemandem zu geben, sondern sie ZU VERTEILEN.

def _fahrzeit_matrix(punkte, fahrzeit_fn=None):
    """EIN Aufruf für alle Punkte statt einer je Kandidat.

    Beim Auflösen einer Tour mit 11 Stopps auf 10 Zieltouren mit je ~15 Positionen wären es
    sonst über tausend OSRM-Anfragen. Die Punkte ändern sich beim Umhängen nicht – nur ihre
    Reihenfolge. Eine Matrix genügt.
    """
    fn = fahrzeit_fn or osrm_fahrzeiten
    return fn(punkte)


class _Unmoeglich(Exception):
    """Diese Stoppfolge liefert einen Kunden aus, NACHDEM er seine nächste Lieferung schon
    hatte. Das ist kein teurer Plan, das ist keiner – deshalb ein Abbruch und kein Kostenwert."""

    def __init__(self, stopps):
        self.stopps = stopps
        super().__init__(f"{len(stopps)} Belieferung(en) würden ihre eigene Folgelieferung "
                         f"überholen")


def _kosten_und_zeiten(stopps, start_sek, halt, tf, dur, dist, pos, meta=None, hart=None):
    """Eine Stoppfolge durchrechnen, ohne die Lösung anzufassen.

    Rückgabe: (fahrzeit_sek, distanz_m, ankuenfte, verletzt) – `verletzt` sind Paare
    (stopp, verzug_sek): Kunden, die diese Folge SPÄTER beliefert, als ihnen zugesagt ist.

    Die Zusage kommt aus `kennzahlen.zusage_bis()` – DERSELBEN Quelle, aus der hinterher auch
    `schichtplan_pruefen()` ihre Befunde zieht. Stünde hier eine eigene Definition (etwa nur
    `zf_bis_sek`), könnte diese Funktion eine Einfügung durchwinken, die der Schichtplan danach
    als gebrochene Zusage meldet – geprüft würde das eine, gemeldet das andere.

    Der VERZUG wird mitgegeben, nicht nur ein Ja/Nein: Wer die Zusage bewusst lockern will
    (siehe `tour_aufloesen(spielraum_sek=…)`), muss wissen, um WIE VIEL – „eine Minute zu spät"
    und „zwei Stunden zu spät" sind zwei verschiedene Gespräche mit dem Kunden.
    """
    fahr = 0.0
    strecke = 0.0
    ankunft = float(start_sek)
    ankuenfte, verletzt, unmoeglich = [], [], []
    for i, s in enumerate(stopps):
        ankuenfte.append(ankunft)
        bis = kennzahlen.zusage_bis(s, meta or {}) if s.get("stop_typ") == "kunde" else None
        if bis is not None and ankunft > float(bis) + 60:
            verletzt.append((s, int(ankunft - float(bis))))
        # DIE HARTE GRENZE – über die kann kein Spielraum hinweg. Wer heute noch eine WEITERE
        # Lieferung bekommt, muss diese hier VORHER haben, sonst überholt die zweite die erste.
        # Gemessen: MUSTER GMBH bekam Runde 1 um 10:02 und Runde 2 um 09:28.
        if hart and s.get("stop_typ") == "kunde":
            grenze = hart.get((s.get("ref_key"), s.get("runde")))
            if grenze is not None and ankunft > float(grenze):
                unmoeglich.append(s)
        start_service = max([ankunft] + [float(g) for g in _untergrenzen(s)])
        abfahrt = start_service + (0 if s.get("stop_typ") == "depot" else halt)
        if i < len(stopps) - 1:
            a, b = pos[id(s)], pos[id(stopps[i + 1])]
            d = dur[a][b] if dur else None
            m = dist[a][b] if dist else None
            if d is None or m is None:
                raise RuntimeError(f"Kante {i}→{i + 1} nicht bekannt")
            fahr += float(d) * tf
            strecke += float(m)
            ankunft = abfahrt + float(d) * tf
    if unmoeglich:
        # KEIN Rückgabewert, sondern ein Abbruch: Das ist keine teure Lösung, das ist gar keine.
        raise _Unmoeglich(unmoeglich)
    return fahr, strecke, ankuenfte, verletzt


def tour_aufloesen(sol, tour_id, fahrzeit_fn=None, spielraum_sek=0, anzahl=None,
                   geometrie=True, nur_nach=None):
    """Eine Tour auflösen ODER EINKÜRZEN: Stopps auf die anderen Touren DERSELBEN RUNDE verteilen.

    `anzahl = None` (Standard): die GANZE Tour – sie verschwindet, ihr Fahrer wird frei.
    `anzahl = N`: nur N Stopps abgeben – die Tour bleibt, sie wird kürzer.

        „ich hatte gerade zwei Touren, die wollte ich einfach einkürzen, und drei andere
         verlängern. die Tour muss auch nicht komplett aufgelöst werden." (Betriebsleiter, 14.07.2026)

    Abgegeben werden dann die N Stopps, die anderswo den GERINGSTEN Umweg kosten – nicht die,
    die zufällig vorne in der Tour stehen.

    `nur_nach = <tour_id>`: die Stopps gehen NUR in DIESE eine Tour – zwei Touren zusammenlegen,
    statt auf alle zu streuen.

        „wie kann ich die ganze Route auf Fahrer 11 verschieben? also die Route 10 verlängern?
         die laufen laut Karte sogar teilweise parallel." (Betriebsleiter, 14.07.2026)

    Genau dafür: Wer auf der Karte sieht, dass zwei Touren dasselbe Gebiet abfahren, will sie
    verschmelzen – nicht die eine auf zehn andere verteilen. Der Umweg ist dann klein, und der
    zweite Fahrer wird ganz frei.


    Jeder Stopp geht dorthin, wo er den geringsten Umweg kostet – aber NUR, wenn dabei keine
    Zusage bricht: weder in der Zieltour noch in den FOLGETOUREN ihres Fahrers (wer einen Stopp
    dazubekommt, kommt später heim und startet die nächste Runde später). Was nirgends ohne
    Bruch hineinpasst, BLEIBT LIEGEN und wird gemeldet.

    DAS IST DIE WICHTIGSTE ZEILE DIESER FUNKTION. Ein „Erfolg", der drei Kunden still in die
    Ablage schiebt, wäre ein Plan mit einem Fahrer weniger und drei unbelieferten Kunden –
    und die App würde „ein Fahrer gespart" melden. Genau die grüne Zusage ohne Deckung, die
    `kennzahlen.stille_ausfaelle()` schon einmal aufdecken musste. Deshalb ist die Zahl der
    Liegengebliebenen ein RÜCKGABEWERT, kein Nebeneffekt.

    ERST PRÜFEN, DANN ENTNEHMEN – wie überall in diesem Modul: Die Verteilung wird komplett
    durchgerechnet, bevor der erste Stopp seine Tour verlässt.

    DER SPIELRAUM – und warum es ihn geben MUSS (Betriebsleiter, 14.07.2026):

        „wie ist das jetzt, wenn ich für Fahrer 9 das Zeitfenster öffne und sage: fahre mehr
         Kunden an, auch wenn es später wird. […] dann habe ich eine neue Tour, die keine
         Beladezeit braucht, bei der ich aber mit den Kunden sprechen muss."

    Ohne Spielraum (`spielraum_sek = 0`) bricht die Funktion KEINE Zusage – und meldet an
    Toms Plan „0 von 14 verteilt", weil Runde 1 am Anschlag ist. Das ist ehrlich, aber es
    ist keine Planungshilfe: Er WILL die Zusage lockern, er will nur wissen, WEN das trifft.

    `spielraum_sek > 0` erlaubt genau das: Ein Kunde darf bis zu so viel später beliefert
    werden, als ihm zugesagt ist. Wer dadurch später kommt, steht danach in `spaeter` – das
    ist die Liste der Kunden, mit denen gesprochen werden muss. Sie ist der eigentliche
    Rückgabewert dieser Betriebsart.

    Und der Punkt, den der Betriebsleiter selbst gemacht hat: Die Stopps gehen in eine BESTEHENDE
    Tour. Es entsteht keine neue Fahrt, also fällt auch keine zweite Beladezeit an – der Wagen
    ist schon voll und schon unterwegs. Genau das macht diesen Weg billiger als einen weiteren
    Fahrer.

    Rückgabe: dict mit
      verteilt    – [(stopp_name, ziel_tour_id)] – was wohin ging
      liegen      – [stopp_name] – was nirgends hineinpasste (auch mit Spielraum nicht)
      spaeter     – [(name, tour_id, verzug_sek)] – WER später beliefert wird, als zugesagt.
                    DIE GESPRÄCHSLISTE. Bei spielraum_sek = 0 immer leer.
      tour_weg    – True, wenn die Tour danach leer war und entfernt wurde
      fahrer_frei – Name des Fahrers, wenn er dadurch GAR KEINE Tour mehr hat
      befunde     – der neue Schichtplan (gemeldet, nicht blockiert)
      meldungen   – Zeiten, die nicht gerechnet werden konnten
      grund       – warum nichts (mehr) ging, falls etwas liegen blieb
    """
    tour = _tour(sol, tour_id)
    runde = tour.get("runde")
    meta = sol.get("meta") or {}
    halt = kennzahlen.haltezeit_je_stopp(sol)
    tf = _zahl(meta.get("time_factor"), 1.0)
    spielraum = max(0, int(spielraum_sek or 0))
    # Über DIESE Grenze kommt kein Spielraum: Wer heute noch eine weitere Lieferung bekommt,
    # muss diese hier vorher haben. Sonst überholt die zweite die erste.
    hart = kennzahlen.harte_grenzen(sol)

    umzuhaengen = [s for s in (tour.get("stopps") or []) if s.get("stop_typ") != "depot"]
    if not umzuhaengen:
        raise ValueError(f"Tour {tour_id} hat keine Stopps – nichts aufzulösen.")

    ziele = [t for t in (sol.get("touren") or [])
             if t.get("tour_id") != tour_id and t.get("runde") == runde]
    if nur_nach is not None:
        # ZWEI TOUREN ZUSAMMENLEGEN statt streuen. Der Planer sieht auf der Karte, dass zwei
        # Touren dasselbe Gebiet abfahren („die laufen laut Karte sogar teilweise parallel“) –
        # dann gehören ihre Stopps in EINE Tour, nicht auf zehn verteilt. Der Umweg ist
        # minimal, und ein ganzer Fahrer wird frei.
        ziele = [t for t in ziele if t.get("tour_id") == int(nur_nach)]
        if not ziele:
            raise ValueError(
                f"Tour {nur_nach} kann die Stopps von Tour {tour_id} nicht aufnehmen: Sie "
                f"fährt eine andere Runde. Ein Stopp gehört in die Runde, für die er zugesagt "
                f"ist.")
    if not ziele:
        raise ValueError(
            f"Tour {tour_id} ist die einzige Tour in Runde {runde} – ihre Stopps können "
            f"nirgends hin. (Ein Stopp gehört in die Runde, für die er zugesagt ist.)")

    # DIE KASKADE – und ohne sie lügt diese Funktion.
    #
    # Gemessen beim ersten Bauversuch: Fünf Stopps wurden verteilt, die Zieltouren hielten
    # jede ihrer Zusagen – und der Plan hatte hinterher ZWEI GEBROCHENE ZUSAGEN in Runde 2.
    # Denn wer einen Stopp dazubekommt, kommt SPÄTER HEIM; wer später heimkommt, startet seine
    # nächste Runde später (max(Rundenstart, Heimkehr + Beladezeit) – die Regel des Modells);
    # und dort reißt dann jemand anderes seine Frist.
    #
    # Eine Prüfung, die nur die Zieltour ansieht, ist deshalb wertlos. Mitgeprüft werden alle
    # FOLGETOUREN des jeweiligen Zielfahrers – die stehen mit in der Matrix.
    wechsel = _zahl(meta.get("wechselzeit_sek"), 0)
    starts = list(meta.get("runden_starts_sek") or [])
    folge_touren = {}                       # fahrer_idx -> [Touren in späteren Runden]
    for t in ziele:
        fi = t.get("fahrer_idx")
        if fi in folge_touren:
            continue
        folge_touren[fi] = [x for x in _touren_des_fahrers(sol, fi)
                            if (x.get("runde") or 0) > (runde or 0)]

    # Eine Matrix über ALLE beteiligten Punkte: Quelltour + Zieltouren + deren Folgetouren.
    alle_stopps = list(umzuhaengen)
    for t in ziele:
        alle_stopps += list(t.get("stopps") or [])
    for liste in folge_touren.values():
        for t in liste:
            alle_stopps += list(t.get("stopps") or [])
    punkte, pos = [], {}
    for s in alle_stopps:
        if id(s) in pos:
            continue
        pos[id(s)] = len(punkte)
        punkte.append((s["lat"], s["lon"]))
    try:
        dur, dist = _fahrzeit_matrix(punkte, fahrzeit_fn)
    except Exception as e:      # ehrlich bleiben: nichts anfassen, wenn wir nicht rechnen können
        # Der Text landet 1:1 in einem Dialog vor dem Betriebsleiter – also keine Prototyp-Sprache
        # (der AST-Wächter scannt nur die GUI-Module, nicht dieses hier; er hätte es nicht
        # gesehen). Und er sagt, WAS ZU TUN IST, statt nur zu klagen.
        raise ValueError(f"Tour {tour_id} kann nicht aufgelöst werden: Die Fahrzeiten sind "
                         f"gerade nicht abrufbar ({e}). Ohne sie ließe sich keine Verteilung "
                         f"berechnen, die die Zusagen einhält.")

    def kette_haelt(t, folge):
        """Kommt der Fahrer dieser Tour mit der neuen Stoppfolge durch SEINEN RESTLICHEN TAG?

        Rechnet die Folgetouren mit derselben Regel wie der Solver und wie fahrer_kette_neu():
        los = max(Rundenstart, Heimkehr + Beladezeit).

        Ein Verzug bis `spielraum` ist ERLAUBT – aber er wird ZURÜCKGEGEBEN, nicht verschwiegen.
        Ohne Spielraum (0) ist jede gerissene Zusage ein Ausschlussgrund, wie bisher.

        Rückgabe: (geht, fahrzeit_der_zieltour, verzuege) – `verzuege` sind (stopp, sekunden)
        über ALLE betroffenen Touren dieses Fahrers, auch die Folgetouren.
        """
        try:
            f, _m, ank, verletzt = _kosten_und_zeiten(
                folge, t.get("start_sek") or 0, halt, tf, dur, dist, pos, meta, hart)
        except (RuntimeError, _Unmoeglich):
            return False, None, []
        verzuege = list(verletzt)
        heim = ank[-1] if ank else (t.get("ende_sek") or 0)
        for nach in folge_touren.get(t.get("fahrer_idx")) or []:
            r = nach.get("runde")
            r_start = starts[r - 1] if isinstance(r, int) and 1 <= r <= len(starts) else 0
            los = max(float(r_start), heim + wechsel)
            try:
                _f2, _m2, ank2, verletzt2 = _kosten_und_zeiten(
                    list(nach.get("stopps") or []), los, halt, tf, dur, dist, pos, meta, hart)
            except (RuntimeError, _Unmoeglich):
                return False, None, []
            verzuege += verletzt2
            heim = ank2[-1] if ank2 else los
        # Der Spielraum ist eine OBERGRENZE JE KUNDE, keine Summe: „zwei Stunden zu spät" ist
        # nicht dasselbe wie „vier Kunden je eine halbe Stunde".
        if any(v > spielraum for _s, v in verzuege):
            return False, None, []
        return True, f, verzuege

    # --- PLANEN (noch nichts verändern) ---
    # Der Arbeitsstand je Zieltour: die Stoppfolge, wie sie NACH den bisher geplanten
    # Einfügungen aussähe. So sieht jeder weitere Stopp den Umweg der vorherigen.
    stand = {t["tour_id"]: list(t.get("stopps") or []) for t in ziele}
    basis = {}
    for t in ziele:
        try:
            f, _m, _a, _v = _kosten_und_zeiten(stand[t["tour_id"]], t.get("start_sek") or 0,
                                               halt, tf, dur, dist, pos, meta, hart)
        except _Unmoeglich:
            # Die Zieltour verletzt die Reihenfolge SCHON JETZT (aus einem früheren Eingriff).
            # Dann ist sie als Ziel unbrauchbar – sonst würde jede Probe daran scheitern.
            f, _m, _a, _v = _kosten_und_zeiten(stand[t["tour_id"]], t.get("start_sek") or 0,
                                               halt, tf, dur, dist, pos, meta)
        basis[t["tour_id"]] = f

    def beste_stelle(s):
        """Wohin würde DIESER Stopp am billigsten passen? (None = nirgends)"""
        beste = None
        for t in ziele:
            tid = t["tour_id"]
            folge = stand[tid]
            try:
                _pruefe_passt_in_tour(t, s, tid)   # Runde, Doppelbelieferung
            except ValueError:
                continue
            for idx in range(1, len(folge)):       # nie vor das Start-Depot, nie hinter das End-Depot
                probe = folge[:idx] + [s] + folge[idx:]
                geht, f, verzuege = kette_haelt(t, probe)   # Zieltour UND ihre Folgetouren
                if not geht:
                    continue
                mehr = f - basis[tid]
                # Erst der Umweg, DANN der Verzug: Bei zwei gleich langen Wegen gewinnt der,
                # der weniger Kunden warten lässt. Der Verzug ist die teurere Währung – für
                # Kilometer muss niemand telefonieren.
                schluessel = (round(mehr), sum(v for _x, v in verzuege), mehr)
                if beste is None or schluessel < beste[0]:
                    beste = (schluessel, tid, idx, f)
        return beste

    # IMMER DER BILLIGSTE ZUERST – und nicht die Stopps in der Reihenfolge, in der sie zufällig
    # in der Tour stehen. Erst dadurch kann der Planer die Tour auch nur EINKÜRZEN:
    #
    #   „ich hatte gerade zwei Touren, die wollte ich einfach einkürzen, und drei andere
    #    verlängern. die Tour muss auch nicht komplett aufgelöst werden." (Betriebsleiter)
    #
    # Bei `anzahl = 3` gibt sie die DREI Stopps ab, die woanders am wenigsten Umweg kosten –
    # bei einer Reihenfolge nach Tour-Index wären es die drei, die zufällig vorne stehen.
    # (Für `anzahl = None` – die ganze Tour – ändert sich am Ergebnis nichts außer, dass es
    # etwas besser wird: Jeder Stopp sucht sich seinen Platz, wenn die günstigsten schon liegen.)
    offen = list(umzuhaengen)
    ziel_anzahl = len(offen) if anzahl is None else max(0, min(int(anzahl), len(offen)))
    plan, liegen = [], []
    while offen and len(plan) < ziel_anzahl:
        kandidaten = [(beste_stelle(s), s) for s in offen]
        moeglich = [(b, s) for b, s in kandidaten if b is not None]
        if not moeglich:
            break                                   # keiner passt mehr irgendwohin
        (schluessel, tid, idx, neu_f), s = min(moeglich, key=lambda e: e[0][0])
        stand[tid] = stand[tid][:idx] + [s] + stand[tid][idx:]
        basis[tid] = neu_f
        plan.append((s, tid, idx))
        offen.remove(s)

    # Was übrig ist, bleibt in der Tour – entweder weil nichts mehr passte oder weil der
    # Planer nur einkürzen wollte. Als „liegengeblieben“ gilt nur das ERSTE: Wer bewusst nur
    # drei Stopps abgibt, hat die anderen elf nicht „nicht untergebracht“.
    if len(plan) < ziel_anzahl:
        liegen = list(offen)

    # --- AUSFÜHREN ---
    #
    # DIE GEBAUTE FOLGE MUSS DIE GEPRÜFTE SEIN. Hier stand zuerst:
    #
    #     ziel_idx = next(i for i, x in enumerate(stand[ziel_id]) if x is s)
    #
    # – die Position aus der FERTIGEN Planung (nach ALLEN Einfügungen), eingefügt aber in eine
    # Tour, die erst die BISHER AUSGEFÜHRTEN enthält. Sobald ein später geplanter Stopp VOR
    # einem früher geplanten liegt, war der Index des früheren zu groß, und er landete an einer
    # Stelle, die kette_haelt() NIE durchgerechnet hatte. Die Funktion prüfte Plan A und baute
    # Plan B – und meldete dabei „ein Fahrer gespart“. Gemessen an den echten Daten: 14 von 14
    # verteilt, „liegen: []“, und DREI GEBROCHENE ZUSAGEN (bis zu 32 min). Kein Absturz, kein
    # Kundenverlust, alle Tests grün. Genau die Fehlerklasse, gegen die diese App gebaut ist.
    #
    # Richtig ist die Position RELATIV ZUM BEREITS AUSGEFÜHRTEN STAND. Die aktuelle Tour ist
    # immer eine Teilfolge der geplanten (gleiche relative Ordnung) – also zählt man schlicht,
    # wie viele ihrer Stopps in der Planung VOR dem einzufügenden stehen.
    verteilt = []
    for s, ziel_id, _idx in plan:
        stopps = tour.get("stopps") or []
        von_idx = next((i for i, x in enumerate(stopps) if x is s), None)
        if von_idx is None:
            continue
        ziel_tour = _tour(sol, ziel_id)
        rang = {id(x): i for i, x in enumerate(stand[ziel_id])}
        mein_rang = rang[id(s)]
        ziel_idx = sum(1 for x in (ziel_tour.get("stopps") or [])
                       if rang.get(id(x), -1) < mein_rang)
        stopp_umhaengen(sol, tour_id, von_idx, ziel_id, ziel_idx)
        verteilt.append((s.get("name") or s.get("ref_key"), ziel_id))

    # Zeiten aller berührten Touren neu – und dann die Ketten der betroffenen Fahrer.
    # `_beruehrt` sind alle Touren, deren STOPPFOLGE sich geändert hat: die Zieltouren und die
    # Quelltour selbst. Nur für die muss die Karte neu gezeichnet werden.
    _beruehrt = {z for _n, z in verteilt} | {tour_id}
    meldungen = []
    for tid in {z for _n, z in verteilt}:
        gut, m = zeiten_neu(sol, tid, fahrzeit_fn=fahrzeit_fn)
        if not gut and m:
            meldungen.append(m)

    # UND DIE LINIE AUF DER KARTE. Ohne das behält eine Tour, die gerade drei neue Stopps
    # bekommen hat, ihre ALTE Straßengeometrie: Die Punkte stehen richtig auf der Karte, die
    # Route dazwischen führt woanders lang – oder fehlt.
    #
    # Vom Betriebsleiter gemeldet (14.07.2026): „wenn ich Routen aufteile, kann es passieren, dass
    # auf den neuen Routen einige Kunden in der Routenplanung nicht mehr drin sind. auf der
    # Karte werden zwar die Punkte angezeigt, aber die Route wird nicht angezeigt."
    #
    # `geometrie_neu` gab es längst – der Routen-Editor rief sie nach jedem Eingriff. Diese
    # Funktion hier tat es nicht. Sie ist ehrlich, wenn OSRM nicht antwortet: Luftlinie plus
    # `geometrie_fallback`, statt eine Straße zu behaupten, die niemand geprüft hat.
    if geometrie:
        for tid in _beruehrt:
            if not any(t.get("tour_id") == tid for t in (sol.get("touren") or [])):
                continue          # die Quelltour kann inzwischen aufgelöst sein
            gut, m = geometrie_neu(sol, tid)
            if not gut and m:
                meldungen.append(m)

    tour_weg = False
    fahrer_frei = None
    rest = [s for s in (tour.get("stopps") or []) if s.get("stop_typ") != "depot"]
    fahrer_idx = tour.get("fahrer_idx")
    fahrer_name = tour.get("fahrer")
    if not rest:
        tour_entfernen(sol, tour_id)
        tour_weg = True
        if not _touren_des_fahrers(sol, fahrer_idx):
            fahrer_frei = fahrer_name
    else:
        gut, m = zeiten_neu(sol, tour_id, fahrzeit_fn=fahrzeit_fn)
        if not gut and m:
            meldungen.append(m)

    for idx in {t.get("fahrer_idx") for t in (sol.get("touren") or [])}:
        if idx is None:
            continue
        _, m = fahrer_kette_neu(sol, idx, fahrzeit_fn=fahrzeit_fn)
        meldungen += m

    # DIE GESPRÄCHSLISTE – und zwar aus dem FERTIGEN Plan, nicht aus der Planung. Was die
    # Planung erwartet hat, ist eine Absicht; was der Kunde erlebt, steht in den Ankunftszeiten,
    # die jetzt in der Datei stehen. Nur die zweite Zahl kann man einem Kunden am Telefon sagen.
    spaeter = []
    for t in (sol.get("touren") or []):
        for s in (t.get("stopps") or []):
            if s.get("stop_typ") != "kunde":
                continue
            bis = kennzahlen.zusage_bis(s, meta)
            an = s.get("ankunft_sek")
            if bis is not None and an is not None and an > bis + 60:
                spaeter.append({
                    "name": s.get("name") or s.get("ref_key"),
                    # Die STABILE Identität – über sie wird die Zusage später dem richtigen
                    # Kunden zugeschrieben. Der Name kommt doppelt vor („MUSTER GMBH"),
                    # und `ref_key` ist eine Zeilennummer, die jedes Sortieren verschiebt.
                    # Fehlt sie (tours.json aus einem Lauf vor dem 14.07.), bleibt sie leer –
                    # und der Aufrufer muss das MERKEN, statt auf den Namen zu raten.
                    "kundennr": str(s.get("kundennr") or ""),
                    "tour_id": t.get("tour_id"),
                    "verzug": int(an - bis),
                })
    spaeter.sort(key=lambda e: -e["verzug"])

    return {
        "verteilt": verteilt,
        "liegen": [s.get("name") or s.get("ref_key") for s in liegen],
        "spaeter": spaeter,
        "tour_weg": tour_weg,
        "fahrer_frei": fahrer_frei,
        "befunde": schichtplan_neu(sol),
        "meldungen": meldungen,
        "grund": _warum_kein_platz(sol, runde, tour_id) if liegen else None,
        # WARUM ging es nicht? Die Bindung an eine zweite Lieferung ist der häufigste Grund –
        # und der einzige, gegen den weder Endtermin noch Spielraum etwas ausrichten.
        "gebunden": _warum_gebunden(sol, tour_id) if liegen else None,
    }


def _warum_gebunden(sol, tour_id):
    """WIE VIELE STOPPS DIESER TOUR LASSEN SICH ÜBERHAUPT VERSCHIEBEN?

    Das ist die Zahl, die dem Planer fehlte. Er sah „2 von 14 verteilt" und verstand nicht,
    warum sein Endtermin nichts brachte:

        „ich habe jetzt den Endtermin für Route 10 auf 16:00 gesetzt und wollte Route 11
         verteilen […] ich check es nicht." (Betriebsleiter, 14.07.2026)

    Der Grund lag in den Daten, nicht in der Software: 11 der 14 Kunden von Tour 11 bekommen
    heute noch eine ZWEITE Lieferung. Ihre erste muss vor dem Start der nächsten Runde da sein,
    sonst überholt die zweite die erste. Über diese Grenze kommt kein Endtermin und kein
    Spielraum – und nur 3 Kunden der Tour waren überhaupt frei.

    Wer das nicht sagt, lässt den Planer glauben, die App könne es nicht.
    """
    hart = kennzahlen.harte_grenzen(sol)
    tour = _tour(sol, tour_id)
    kunden = [s for s in (tour.get("stopps") or []) if s.get("stop_typ") == "kunde"]
    gebunden = [s for s in kunden if (s.get("ref_key"), s.get("runde")) in hart]
    grenzen = [hart[(s["ref_key"], s["runde"])] for s in gebunden]
    return {
        "kunden": len(kunden),
        "gebunden": len(gebunden),
        "frei": len(kunden) - len(gebunden),
        "gebunden_bis": min(grenzen) if grenzen else None,
    }


def _warum_kein_platz(sol, runde, tour_id):
    """WARUM ging es nicht? „0 von 14 passen" ist keine Planungshilfe.

    Der Planer will nicht hören, dass es nicht geht – er will wissen, WORAN es liegt, weil
    genau das der Punkt ist, an dem er verhandeln kann. Gemessen an Toms Plan vom
    14.07.2026: Runde 1 lief von 06:30 bis 09:00 – 2,5 Stunden für 155 Belieferungen auf elf
    Touren, jede bis auf 0–17 Minuten voll, der engste Stopp-Puffer 0 Minuten. Ein weiterer
    Stopp kostet aber schon die Haltezeit plus Anfahrt. Die beiden Fahrer, die nur eine Tour
    fuhren, waren kein Solver-Fehler – sie waren die Folge dieser Frist.

    Diese Zahlen sind der Hebel: Die Runde ist zu eng, nicht die Tour zu sperrig.
    """
    fristen = (sol.get("meta") or {}).get("runden_fristen_sek") or []
    frist = fristen[runde - 1] if isinstance(runde, int) and 1 <= runde <= len(fristen) else None
    if frist is None:
        return None
    puffer = []
    for t in (sol.get("touren") or []):
        if t.get("runde") != runde or t.get("tour_id") == tour_id:
            continue
        kunden = [s for s in (t.get("stopps") or []) if s.get("stop_typ") == "kunde"]
        if not kunden:
            continue
        # Der ENGSTE Stopp entscheidet, nicht die Luft bis zur Frist: Wird ein Stopp vorne
        # eingeschoben, verspätet er alle dahinter.
        puffer.append(min((s.get("zf_bis_sek") or frist) - (s.get("ankunft_sek") or 0)
                          for s in kunden))
    if not puffer:
        return None
    halt = kennzahlen.haltezeit_je_stopp(sol)
    return {
        "runde": runde,
        "touren": len(puffer),
        "engster_puffer_sek": min(puffer),
        "luft_gesamt_sek": sum(p for p in puffer if p > 0),
        "haltezeit_sek": halt,
        "touren_ohne_luft": sum(1 for p in puffer if p < halt),
    }


def tour_optimieren(sol, tour_id, fahrzeit_fn=None, geometrie=True):
    """DIE STOPPS EINER TOUR NEU ORDNEN – „Routen neu berechnen" aus dem Flowchart des Planers.

    Ohne diesen Schritt bringt ein verschobener Endtermin fast nichts. Gemessen an den echten
    Daten: Tour 10 durfte bis 16:00 laufen – und trotzdem passte nur EIN zusätzlicher Stopp
    hinein. Denn sieben ihrer dreizehn Kunden bekommen in Runde 2 eine zweite Lieferung, ihre
    erste muss also vor 09:15 da sein – und sie hingen MITTEN in der Tour und hielten alles
    dahinter fest. Erst wenn die Tour ihre Reihenfolge ändern darf (die gebundenen Kunden nach
    vorn, die freien nach hinten), wird die neue Frist zu echtem Platz.

    KEIN OR-TOOLS: Das läuft nur im Container, die Planung läuft auf dem Rechner des Planers.
    Für EINE Tour mit zwanzig Stopps braucht es das auch nicht – ein Or-opt (einzelne Stopps
    versetzen) und ein 2-opt (Kanten tauschen) finden die Verbesserung in Millisekunden.

    JEDE Zwischenlösung wird gegen die Zusagen geprüft (`_kosten_und_zeiten`), nicht nur die
    letzte: Eine kürzere Tour, die dabei eine Lieferzeit reißt, ist keine Verbesserung.
    Verschlechtern kann sich nichts – die Ausgangsfolge ist immer die Rückfallebene.

    Rückgabe: dict mit vorher/nachher (Fahrzeit, km) und `verbessert` (bool).
    """
    tour = _tour(sol, tour_id)
    meta = sol.get("meta") or {}
    halt = kennzahlen.haltezeit_je_stopp(sol)
    tf = _zahl(meta.get("time_factor"), 1.0)
    stopps = list(tour.get("stopps") or [])
    if len(stopps) < 4:            # Depot + 1 Kunde + Depot: nichts zu ordnen
        return {"verbessert": False, "grund": "zu wenige Stopps"}

    punkte, pos = [], {}
    for s in stopps:
        pos[id(s)] = len(punkte)
        punkte.append((s["lat"], s["lon"]))
    try:
        dur, dist = _fahrzeit_matrix(punkte, fahrzeit_fn)
    except Exception as e:
        raise ValueError(f"Tour {tour_id} kann nicht neu berechnet werden: Die Fahrzeiten sind "
                         f"gerade nicht abrufbar ({e}).")

    start = tour.get("start_sek") or 0
    hart = kennzahlen.harte_grenzen(sol)      # Reihenfolge des Tages – nicht verhandelbar

    def bewerte(folge):
        """(fahrzeit, distanz) – oder None, wenn diese Folge eine Zusage reißt."""
        try:
            f, m, _a, verletzt = _kosten_und_zeiten(folge, start, halt, tf, dur, dist, pos,
                                                    meta, hart)
        except (RuntimeError, _Unmoeglich):
            return None
        return None if verletzt else (f, m)

    beste = bewerte(stopps)
    if beste is None:
        # Die Tour reißt SCHON JETZT eine Zusage (der Planer hat es bewusst so gebaut). Dann ist
        # der Maßstab nicht „keine Verletzung", sondern „nicht schlechter als vorher".
        f0, m0, _a, v0 = _kosten_und_zeiten(stopps, start, halt, tf, dur, dist, pos, meta)
        beste = (f0, m0)
        erlaubte_verletzung = len(v0)
    else:
        erlaubte_verletzung = 0

    def zulaessig(folge):
        try:
            f, m, _a, verletzt = _kosten_und_zeiten(folge, start, halt, tf, dur, dist, pos,
                                                    meta, hart)
        except (RuntimeError, _Unmoeglich):
            return None       # überholt seine eigene Folgelieferung – niemals, egal wie kurz
        if len(verletzt) > erlaubte_verletzung:
            return None
        return (f, m)

    vorher = beste
    folge = list(stopps)
    innen = range(1, len(folge) - 1)      # Depots bleiben, wo sie sind

    for _runde in range(8):               # konvergiert lange vorher; Deckel gegen Endlosschleifen
        verbessert = False

        # Or-opt: einen Stopp an eine andere Stelle setzen.
        for i in list(innen):
            if i >= len(folge) - 1:
                break
            s = folge[i]
            ohne = folge[:i] + folge[i + 1:]
            for j in range(1, len(ohne)):
                if j == i:
                    continue
                probe = ohne[:j] + [s] + ohne[j:]
                wert = zulaessig(probe)
                if wert and wert[0] < beste[0] - 1:
                    folge, beste, verbessert = probe, wert, True
                    break
            if verbessert:
                break
        if verbessert:
            continue

        # 2-opt: ein Segment umdrehen (klassischer Kantentausch).
        for i in range(1, len(folge) - 2):
            for j in range(i + 1, len(folge) - 1):
                probe = folge[:i] + folge[i:j + 1][::-1] + folge[j + 1:]
                wert = zulaessig(probe)
                if wert and wert[0] < beste[0] - 1:
                    folge, beste, verbessert = probe, wert, True
                    break
            if verbessert:
                break
        if not verbessert:
            break

    if beste[0] >= vorher[0] - 1:
        return {"verbessert": False, "vorher_fahrzeit": int(vorher[0]),
                "nachher_fahrzeit": int(vorher[0]), "vorher_km": round(vorher[1] / 1000, 1),
                "nachher_km": round(vorher[1] / 1000, 1),
                "grund": "die bestehende Reihenfolge ist schon die beste"}

    tour["stopps"] = folge
    for i, s in enumerate(folge):
        s["seq"] = i
    gut, m = zeiten_neu(sol, tour_id, fahrzeit_fn=fahrzeit_fn)
    meldungen = [m] if (not gut and m) else []
    if geometrie:
        g_ok, g_m = geometrie_neu(sol, tour_id)
        if not g_ok and g_m:
            meldungen.append(g_m)
    if tour.get("fahrer_idx") is not None:
        _, mm = fahrer_kette_neu(sol, tour["fahrer_idx"], fahrzeit_fn=fahrzeit_fn)
        meldungen += mm

    return {
        "verbessert": True,
        "vorher_fahrzeit": int(vorher[0]), "nachher_fahrzeit": int(beste[0]),
        "vorher_km": round(vorher[1] / 1000, 1), "nachher_km": round(beste[1] / 1000, 1),
        "befunde": schichtplan_neu(sol),
        "meldungen": meldungen,
    }


def tour_frist_setzen(sol, tour_id, neue_frist_sek, fahrzeit_fn=None):
    """DAS ZEITBUDGET EINER EINZELNEN TOUR – der Endtermin, den der Planer ihr gibt.

    Betriebsleiter, 14.07.2026:

        „daher hatte ich gefragt, ob man das Zeitbudget, also den zeitlichen Rahmen, den wir
         global haben, nochmal PRO ROUTE überschreiben kann. wenn ich theoretisch bei diesem
         Planungsbild sage: Tour 10 muss erst 16 Uhr zurück sein, dann passt Route 11 da mit
         rein."

    UND WARUM ES DIESE FUNKTION BRAUCHT – der Satz, der alles erklärt:

        „die Anzahl der Stops spielt bei der VERKÜRZUNG einer Route eine Rolle, aber nicht bei
         der VERLÄNGERUNG."

    Beim Einkürzen sagt man „gib drei Stopps ab". Beim Verlängern kann man das nicht – dort ist
    die Frage, WIE VIEL ZEIT die Tour hat. Und die Zeit einer Tour ist nicht ihre Rückkehr ins
    Depot, sondern die Zusage an ihre KUNDEN. Genau die wird hier verschoben.

    WAS PASSIERT: Jeder Kunde dieser Tour bekommt ein Fenster bis `neue_frist_sek`. Damit kann
    die Tour Stopps aufnehmen, die vorher nicht hineinpassten – und `tour_aufloesen` findet sie
    von selbst, weil die Tour jetzt Luft hat.

    ⚠ ZWEI GRENZEN, DIE NICHT VERHANDELBAR SIND – und die diese Funktion PRÜFT:

    1. WER NOCH EINE LIEFERUNG BEKOMMT, DARF NICHT ÜBERHOLT WERDEN. Ein Kunde mit bedarf 2
       bekommt seine zweite Lieferung in Runde 2. Schöbe man seine ERSTE auf 15:00, käme sie
       NACH der zweiten. Für solche Kunden endet das Fenster spätestens am Start ihrer nächsten
       Runde – sie werden hier ausgenommen und GEMELDET, nicht stillschweigend verbogen.

    2. DER FAHRER MUSS SEINE FOLGETOUR NOCH SCHAFFEN. Hat er eine, verschiebt sich sie mit
       (fahrer_kette_neu) – das wird gerechnet und gemeldet. Hat er KEINE, hält ihn niemand
       auf; dann ist die neue Frist wirklich frei. Genau das meint „Route 19 und 13 haben keinen
       Nachfolger und noch Platz nach hinten".

    Rückgabe: dict mit
      gesetzt      – [(name, kundennr, alte_zusage, neue_zusage)] – wen es betrifft
      ausgenommen  – [(name, grund)] – wer NICHT verschoben wurde (und warum)
      befunde      – der neue Schichtplan
      meldungen    – was nicht gerechnet werden konnte
    """
    tour = _tour(sol, tour_id)
    meta = sol.get("meta") or {}
    runde = int(tour.get("runde") or 0)
    starts = list(meta.get("runden_starts_sek") or [])
    ziel = int(neue_frist_sek)

    # Wer bekommt heute noch eine WEITERE Lieferung? Für den ist die neue Frist begrenzt.
    # (Die Runde eines Stopps steht im Stopp; ein Kunde mit bedarf 3 steht dreimal im Plan.)
    weitere = {}
    for t in (sol.get("touren") or []):
        for s in (t.get("stopps") or []):
            if s.get("stop_typ") != "kunde":
                continue
            key = s.get("ref_key")
            r = int(s.get("runde") or 0)
            if r > runde:
                weitere[key] = min(weitere.get(key, 10 ** 9), r)

    gesetzt, ausgenommen = [], []
    for s in (tour.get("stopps") or []):
        if s.get("stop_typ") != "kunde":
            continue
        alt = kennzahlen.zusage_bis(s, meta)
        naechste = weitere.get(s.get("ref_key"))
        grenze = ziel
        if naechste is not None:
            # Seine nächste Lieferung beginnt mit dem Start jener Runde – davor muss diese hier
            # erledigt sein, sonst überholt die zweite die erste.
            r_start = starts[naechste - 1] if 1 <= naechste <= len(starts) else None
            if r_start is not None and ziel > int(r_start):
                grenze = int(r_start)
                ausgenommen.append((
                    s.get("name") or s.get("ref_key"),
                    f"bekommt in Runde {naechste} eine weitere Lieferung – seine erste muss "
                    f"vorher da sein (spätestens {nk.hhmm(grenze)})"))
        if alt is not None and grenze <= alt:
            continue                       # keine Lockerung nötig
        s["zf_bis_sek"] = grenze
        gesetzt.append((s.get("name") or s.get("ref_key"),
                        str(s.get("kundennr") or ""), alt, grenze))

    # Die Kette des Fahrers neu – seine Folgetouren starten jetzt womöglich später.
    meldungen = []
    idx = tour.get("fahrer_idx")
    if idx is not None:
        _, m = fahrer_kette_neu(sol, idx, fahrzeit_fn=fahrzeit_fn)
        meldungen += m

    return {
        "gesetzt": gesetzt,
        "ausgenommen": ausgenommen,
        "befunde": schichtplan_neu(sol),
        "meldungen": meldungen,
    }


def tour_entfernen(sol, tour_id):
    """Eine LEERE Tour aus der Lösung nehmen (nur noch die beiden Depot-Stopps).

    Räumt der Planer eine Tour leer – weil er ihre Kunden auf andere Fahrer verteilt hat –,
    bleibt sonst ein Geist stehen: zwei Depot-Stopps, ein Balken im Gantt, eine Zeile in der
    Tourenliste und eine Fahrt im Schichtplan, die niemand fährt. Genau darum geht es beim
    Umplanen („und schon ist einer frei") – die frei gewordene Tour muss auch verschwinden
    dürfen.

    Eine Tour MIT Stopps wird NICHT entfernt (ValueError): Das wäre ein stiller Kundenverlust,
    und den verbietet dieses Modul (siehe _pruefe_passt_in_tour). Wer eine Tour auflösen will,
    hängt ihre Stopps erst um oder legt sie in die Ablage.

    Rückgabe: die entfernte Tour (für ein Rückgängig im Aufrufer).
    """
    tour = _tour(sol, tour_id)
    belegt = [s for s in (tour.get("stopps") or []) if s.get("stop_typ") != "depot"]
    if belegt:
        namen = ", ".join(str(s.get("name") or s.get("ref_key") or "?") for s in belegt[:3])
        raise ValueError(
            f"Tour {tour_id} fährt noch {len(belegt)} Stopp(s) an ({namen}"
            f"{' …' if len(belegt) > 3 else ''}). Eine Tour mit Stopps kann nicht entfernt "
            f"werden – erst ihre Stopps umhängen oder in die Ablage legen.")
    sol["touren"] = [t for t in (sol.get("touren") or []) if t.get("tour_id") != tour_id]
    schichtplan_neu(sol)
    return tour


def schichtplan_neu(sol) -> list:
    """meta.schichtplan_befunde und meta.fahrer_anzahl neu rechnen – nach JEDEM Eingriff.

    Beide Felder schrieb bisher nur der Solver. Nach einer Umplanung blieben sie stehen: Das
    Dashboard antwortete auf „Ist der Plan fahrbar?" mit dem Befund des letzten Solverlaufs,
    und „so viele Fahrer brauchst du" mit einer Zahl, die der Planer gerade verändert hatte.
    """
    meta = sol.setdefault("meta", {})
    # Dasselbe gilt für `tour.spaet_heim`: Entfernt der Planer die letzte Tour einer Runde,
    # muss für sie niemand mehr rechtzeitig zurück sein – die Grenze verschiebt sich für ALLE
    # Touren der Vorrunde, nicht nur für die angefasste. Deshalb hier über den ganzen Plan.
    kennzahlen.spaet_heim_neu(sol)
    befunde = kennzahlen.schichtplan_pruefen(sol)
    meta["schichtplan_befunde"] = befunde
    meta["fahrer_anzahl"] = kennzahlen.fahrer_anzahl_gerechnet(sol)
    return befunde


def setze_fix_ankunft(sol, tour_id, stopp_idx, sekunden):
    """Ankunftszeit eines Stopps fixieren (Untergrenze) bzw. mit None lösen.
    Früher da → Wartezeit bis zur fixen Zeit; später da → Verletzung (pruefe e)."""
    tour = _tour(sol, tour_id)
    stopps = _beweglicher_index(tour, stopp_idx, "fixiert")
    s = stopps[stopp_idx]
    if sekunden is None:
        s.pop("ankunft_fix_sek", None)
    else:
        sekunden = int(sekunden)
        if sekunden < 0:
            raise ValueError("ankunft_fix_sek muss ≥ 0 sein")
        s["ankunft_fix_sek"] = sekunden
    tour["zeiten_ungeprueft"] = True     # Abfahrten/Wartezeit können sich ändern
    return s


def setze_notiz(sol, tour_id, stopp_idx, text):
    """Freitext-Notiz eines Stopps setzen bzw. mit None/'' entfernen."""
    tour = _tour(sol, tour_id)
    stopps = tour.get("stopps", []) or []
    if not isinstance(stopp_idx, int) or stopp_idx < 0 or stopp_idx >= len(stopps):
        raise ValueError(f"Tour {tour_id}: Stopp-Index {stopp_idx} ungültig")
    s = stopps[stopp_idx]
    if text is None or str(text).strip() == "":
        s.pop("notiz", None)
    else:
        s["notiz"] = str(text)
    return s


# --- Zeiten / Kennzahlen / Geometrie ------------------------------------------

def _zahl(wert, default):
    """meta-Wert als float; None/Müll/≤0 fällt auf den Default zurück."""
    try:
        v = float(wert)
    except (TypeError, ValueError):
        return default
    return v if v > 0 else default


def kennzahlen_tour_neu(tour, meta):
    """dauer/haltezeit/wartezeit der Tour aus den Stopps neu setzen – mit den
    Definitionen aus common/kennzahlen.py (EINE Quelle, kein Zweitrechenweg):
    die Solver-Felder werden entfernt, damit kennzahlen.tour_zeiten aus der
    Stoppfolge rekonstruiert; fahrzeit_sek bleibt wie vom Aufrufer gesetzt."""
    halt_pro = kennzahlen.haltezeit_je_stopp({"meta": meta or {}})
    t2 = {k: v for k, v in tour.items()
          if k not in ("dauer_sek", "haltezeit_sek", "wartezeit_sek")}
    z = kennzahlen.tour_zeiten(t2, halt_pro)
    tour["dauer_sek"] = z["dauer"]
    tour["haltezeit_sek"] = z["haltezeit"]
    tour["wartezeit_sek"] = z["wartezeit"]
    return z


def zeiten_neu(sol, tour_id, fahrzeit_fn=None):
    """Ankunfts-/Abfahrtszeiten und Tour-Kennzahlen aus der aktuellen Stoppfolge
    neu berechnen. Fahrzeiten je Kante kommen aus fahrzeit_fn(punkte) →
    (durations, distances); Default ist die OSRM-Table-API auf localhost.

    Ablaufschema (Architektur-Vorgabe):
      ankunft[0]  = meta.tour_start_sek
      abfahrt[i]  = max(ankunft[i], ankunft_fix[i]) + (Haltezeit, wenn kein Depot)
      ankunft[i+1]= abfahrt[i] + fahrzeit(i,i+1) · time_factor

    OSRM nicht erreichbar / Kante unerreichbar → KEINE Zeitänderung, KEIN
    Luftlinien-Schätzwert; die Tour wird 'zeiten_ungeprueft' markiert und der
    Aufrufer bekommt (False, meldung). Erfolg: (True, None), Marker entfernt."""
    tour = _tour(sol, tour_id)
    meta = sol.get("meta") or {}
    stopps = tour.get("stopps", []) or []
    if len(stopps) < 2:
        return False, f"Tour {tour_id}: weniger als 2 Stopps – nichts zu berechnen"

    punkte = [(s["lat"], s["lon"]) for s in stopps]
    fn = fahrzeit_fn or osrm_fahrzeiten
    try:
        durations, distances = fn(punkte)
        kanten_s, kanten_m = [], []
        for i in range(len(punkte) - 1):
            d = durations[i][i + 1] if durations else None
            if d is None:
                raise RuntimeError(f"Kante {i}→{i + 1} laut OSRM unerreichbar")
            kanten_s.append(float(d))
            # Eine fehlende Distanz NICHT still als 0 km durchwinken – das verfälschte
            # distanz_m der Tour und damit jede Auswertung. Lieber abbrechen und markieren.
            m = distances[i][i + 1] if distances else None
            if m is None:
                raise RuntimeError(f"Kante {i}→{i + 1}: keine Distanz geliefert")
            kanten_m.append(float(m))
    except Exception as e:   # ehrlich bleiben: markieren statt schätzen
        tour["zeiten_ungeprueft"] = True
        return False, (f"Tour {tour_id}: Zeiten NICHT neu berechnet "
                       f"(Fahrzeiten nicht verfügbar: {e})")

    tf = _zahl(meta.get("time_factor"), 1.0)
    halt = kennzahlen.haltezeit_je_stopp(sol)

    typ, ankerzeit = anker_von(tour, meta)
    if typ == "rueckkehr":
        # Rückwärts: Die Rückkehr steht fest, die Abfahrt ergibt sich. Erst die reine Dauer
        # (Fahrt + Halt, OHNE Warten) vom Ende abziehen, dann normal vorwärts rechnen.
        # Warum nicht einfach rückwärts durchlaufen? Weil Untergrenzen (fixe Ankunft,
        # „frühestens ab“) die Kette nach hinten schieben können – dann wird die fixierte
        # Rückkehr trotzdem verfehlt. Das ist eine echte Verletzung und wird von pruefe()
        # gemeldet, statt sie durch Rückwärtsrechnen unsichtbar zu machen.
        rein = sum(k * tf for k in kanten_s) + halt * sum(
            1 for s in stopps[:-1] if s.get("stop_typ") != "depot")
        start = float(ankerzeit) - rein
    else:
        start = float(ankerzeit)

    _vorwaerts(stopps, start, kanten_s, tf, halt)

    tour["fahrzeit_sek"] = int(round(sum(k * tf for k in kanten_s)))
    tour["distanz_m"] = int(round(sum(kanten_m)))
    tour["start_sek"] = stopps[0].get("ankunft_sek")
    tour["ende_sek"] = stopps[-1].get("ankunft_sek")
    kennzahlen_tour_neu(tour, meta)       # dauer/halte/warten aus EINER Quelle
    # Die Heimkehr hat sich gerade verschoben – also auch die Antwort auf „kommt er zu spät
    # für die nächste Runde?". Das Flag setzte bisher NUR der Solver: Nach einer Umplanung
    # zeigte der Gantt die roten Dreiecke des letzten Solverlaufs. Die Regel steht in
    # kennzahlen.spaet_heim_grenze() – EINE Quelle, dieselbe wie im Solver.
    kennzahlen.spaet_heim_neu(sol, [tour])
    tour.pop("zeiten_ungeprueft", None)
    return True, None


def _vorwaerts(stopps, start, kanten_s, tf, halt):
    """Ankunft/Abfahrt vorwärts rechnen. Untergrenzen (fixe Ankunft, Zeitfenster-Beginn)
    erzeugen Wartezeit – sie sind Untergrenzen, keine Sollzeiten."""
    ankunft = float(start)
    for i, s in enumerate(stopps):
        s["ankunft_sek"] = int(round(ankunft))
        service_start = max([ankunft] + [float(g) for g in _untergrenzen(s)])
        abfahrt = service_start + (0 if s.get("stop_typ") == "depot" else halt)
        s["abfahrt_sek"] = int(round(abfahrt))
        if i < len(stopps) - 1:
            ankunft = abfahrt + kanten_s[i] * tf


def _untergrenzen(stopp) -> list:
    """Alle Zeiten, vor denen dieser Stopp nicht bedient werden darf.
    ankunft_fix_sek : im Editor von Hand gesetzt (Untergrenze).
    fix_ankunft_sek : aus den Kundendaten – „genau um“; nach unten wirkt sie wie eine
                      Untergrenze (früher da ⇒ warten), nach oben prüft pruefe().
    zf_von_sek      : Zeitfenster-Beginn aus den Kundendaten."""
    werte = []
    for feld in ("ankunft_fix_sek", "fix_ankunft_sek", "zf_von_sek"):
        wert = stopp.get(feld)
        if wert is not None:
            werte.append(wert)
    return werte


def _obergrenze(stopp):
    """Späteste erlaubte Ankunft (oder None). fix_ankunft_sek ist „genau um“ – später
    ist eine Verletzung; zf_bis_sek ist das Fensterende."""
    werte = [w for w in (stopp.get("fix_ankunft_sek"), stopp.get("zf_bis_sek"))
             if w is not None]
    return min(werte) if werte else None


def anker_von(tour, meta=None):
    """(typ, zeit_sek) der Tour. Ohne eigenen Anker gilt der globale Tourstart –
    das ist das Verhalten aller Touren vor dem Zeitmodell.

    IM RUNDEN-MODELL zählt die ABFAHRT DIESER TOUR, nicht der Rundenstart. Der Solver schreibt
    zwar `anker = {typ: abfahrt, zeit_sek: <Rundenstart>}` an jede Tour – aber ein Fahrer, der
    spät aus der Vorrunde heimkam, fährt SPÄTER los als die Runde
    (`_slots`: los = max(Rundenstart, Heimkehr + Beladezeit)). Gemessen: Tour 13 startet um
    09:36, ihr Anker sagt 09:30. Wer nach einem Eingriff mit dem Anker rechnet, setzt die Tour
    sechs Minuten zu früh an – sie überlappt dann rechnerisch mit der Vortour desselben
    Fahrers, und die Zusage sieht besser aus, als sie ist. `start_sek` ist die Wahrheit."""
    meta = meta or {}
    anker = tour.get("anker") or {}
    typ = str(anker.get("typ") or "").strip().lower()
    zeit = anker.get("zeit_sek")
    if typ in ("abfahrt", "rueckkehr") and zeit is not None:
        # Ein VOM PLANER gesetzter Anker (quelle != "standard") schlägt alles – er ist eine
        # Ansage. Der Standard-Anker des Solvers dagegen ist nur der Rundenstart, und den
        # korrigiert die tatsächliche Abfahrt.
        if str(anker.get("quelle") or "") == "standard" and tour.get("runde") \
                and tour.get("start_sek") is not None:
            return "abfahrt", int(tour["start_sek"])
        return typ, int(zeit)
    if tour.get("runde") and tour.get("start_sek") is not None:
        return "abfahrt", int(tour["start_sek"])
    start = meta.get("tour_start_sek")
    if start is None:                     # alte Datei ohne meta: Start beibehalten
        stopps = tour.get("stopps") or [{}]
        start = stopps[0].get("ankunft_sek", 0)
    return "abfahrt", int(start)


def geometrie_neu(sol, tour_id, osrm_url=None, timeout=60):
    """Straßengeometrie der Tour über die OSRM-Route-API (Host, localhost) neu
    holen. continue_straight=false wie in common/osrm.py: sonst zeichnet OSRM
    Wende-Schleifen an den Stopps, die der Solver gar nicht fährt.
    Fehlschlag → Luftlinie zwischen den Stopps + geometrie_fallback=True
    (gleiche Ehrlichkeits-Regel wie in der Pipeline). Rückgabe: (ok, meldung)."""
    tour = _tour(sol, tour_id)
    stopps = tour.get("stopps", []) or []
    punkte = [(s["lat"], s["lon"]) for s in stopps]
    basis = osrm_url or osrm_url_host()
    try:
        r = requests.get(f"{basis}/route/v1/driving/{_koordinaten(punkte)}",
                         params={"overview": "full", "geometries": "geojson",
                                 "continue_straight": "false"},
                         timeout=timeout)
        r.raise_for_status()
        d = r.json()
        if d.get("code") != "Ok" or not d.get("routes"):
            raise RuntimeError(f"OSRM route: {d.get('code')}")
        coords = d["routes"][0]["geometry"]["coordinates"]     # [lon, lat]
        tour["geometrie"] = [[lat, lon] for lon, lat in coords]
        tour["geometrie_fallback"] = False
        return True, None
    except Exception as e:
        tour["geometrie"] = [[lat, lon] for lat, lon in punkte]  # Luftlinie
        tour["geometrie_fallback"] = True
        return False, (f"Tour {tour_id}: Geometrie nicht von OSRM erhalten ({e}) "
                       f"– Luftlinie als Fallback gezeichnet")


# --- Verletzungsprüfung -------------------------------------------------------

def pruefe(sol, sync_ziele=None):
    """Alle Verletzungen der aktuellen Lösung melden – NIE blockieren.

    sync_ziele   : {'s:<id>': 'c:<id>'} Zielkunde je Übergabepunkt; None → die
                   Ziel-Prüfung (f) entfällt (die Zuordnung steht nicht in
                   tours.json, sondern in den Stammdaten).

    Rückgabe: Liste [{tour_id, stopp_seq, typ, text}], typ ∈
      tourdauer | sync_praezedenz | sync_selbstuebergabe |
      sync_unvollstaendig | split_doppelt | fix_verletzt | zeitfenster | anker_verletzt |
      sync_ziel | zeiten_ungeprueft"""
    befunde = []

    def melde(tour_id, stopp_seq, typ, text):
        befunde.append({"tour_id": tour_id, "stopp_seq": stopp_seq,
                        "typ": typ, "text": text})

    meta = sol.get("meta") or {}
    touren = sol.get("touren", []) or []
    max_dauer = meta.get("max_tourdauer_sek")

    sync_stopps = {}   # 's:<id>' -> {'abgabe': [(tour_id, stopp)], 'annahme': […]}
    for t in touren:
        tid = t.get("tour_id")
        stopps = t.get("stopps", []) or []

        # b) Tourdauer gegen meta.max_tourdauer_sek
        if max_dauer is not None and (t.get("dauer_sek") or 0) > max_dauer:
            melde(tid, None, "tourdauer",
                  f"Tour {tid}: Dauer {t.get('dauer_sek')} s überschreitet "
                  f"Maximum {max_dauer} s")

        # d) Split-Kunde doppelt in DERSELBEN Tour (Split heißt: zwei VERSCHIEDENE
        #    Fahrzeuge – zweimal dieselbe Tour wäre sinnlos und verdeckt den Split)
        gesehen = {}
        for s in stopps:
            if s.get("stop_typ") == "kunde":
                gesehen.setdefault(s.get("ref_key"), []).append(s)
        for key, vorkommen in gesehen.items():
            if len(vorkommen) > 1:
                melde(tid, vorkommen[1].get("seq"), "split_doppelt",
                      f"Tour {tid}: Kunde {key} {len(vorkommen)}× in derselben Tour "
                      f"(Split braucht zwei verschiedene Touren)")

        # e) fixierte Ankunft nicht einhaltbar (berechnet später als fixiert)
        for s in stopps:
            fix = s.get("ankunft_fix_sek")
            if fix is not None and (s.get("ankunft_sek") or 0) > fix:
                melde(tid, s.get("seq"), "fix_verletzt",
                      f"Tour {tid}, Stopp {s.get('seq')} ({s.get('name', '?')}): "
                      f"Ankunft {s.get('ankunft_sek')} s nach fixierter Zeit {fix} s")

        # e2) Zeitfenster / feste Ankunft aus den Kundendaten gerissen.
        #     Der Editor VERBIETET nichts – er meldet. Der Disponent entscheidet.
        #
        # TOLERANZ 60 s – DIESELBE wie in kennzahlen.schichtplan_pruefen(). Ohne sie stand hier
        # `ankunft > grenze`, also null Toleranz: `zeiten_neu()` rechnet in Fließkomma und rundet
        # am Ende (int(round(...))), sodass jede Neuberechnung eine Ankunft um ±1 Sekunde
        # verschieben kann. Gemessen an der echten tours.json: zwei Stopps meldeten danach
        # „0 min zu spät“ – ein Befund über eine Verspätung von NULL MINUTEN, ausgelöst durch
        # Rundung. Wer solche Meldungen bekommt, glaubt der Liste beim nächsten Mal nicht mehr,
        # und dann ist die eine echte darin auch nichts mehr wert.
        for s in stopps:
            grenze = _obergrenze(s)
            if grenze is None:
                continue
            ankunft = s.get("ankunft_sek") or 0
            if ankunft > grenze + 60:
                ist_fix = s.get("fix_ankunft_sek") is not None \
                    and grenze == s.get("fix_ankunft_sek")
                was = "feste Ankunft" if ist_fix else "Zeitfenster"
                melde(tid, s.get("seq"), "zeitfenster",
                      f"Tour {tid}, Stopp {s.get('seq')} ({s.get('name', '?')}): "
                      f"Ankunft {nk.hhmm(ankunft)} – {was} endet {nk.hhmm(grenze)} "
                      f"({(ankunft - grenze) // 60} min zu spät)")

        # e3) Verankerte Rückkehr nicht haltbar. Kann passieren, wenn Wartezeiten (fixe
        #     Ankunft, Zeitfenster-Beginn) die Tour hinter die fixierte Rückkehr schieben.
        #     zeiten_neu() verbiegt das NICHT – hier wird es sichtbar.
        typ_anker, zeit_anker = anker_von(t, meta)
        if typ_anker == "rueckkehr" and stopps:
            ende = stopps[-1].get("ankunft_sek") or 0
            if ende > zeit_anker:
                melde(tid, stopps[-1].get("seq"), "anker_verletzt",
                      f"Tour {tid}: Rückkehr {nk.hhmm(ende)} – fixiert war "
                      f"{nk.hhmm(zeit_anker)} ({(ende - zeit_anker) // 60} min zu spät). "
                      f"Ursache sind meist Wartezeiten durch feste Stopp-Zeiten.")

        # Ehrlichkeits-Marker: Zeiten nach Umbau noch nicht neu berechnet
        if t.get("zeiten_ungeprueft"):
            melde(tid, None, "zeiten_ungeprueft",
                  f"Tour {tid}: Zeiten nach Änderung noch nicht neu berechnet "
                  f"(OSRM nicht erreichbar oder zeiten_neu noch nicht aufgerufen)")

        # Sync-Stopps für c) und f) einsammeln
        for s in stopps:
            if s.get("stop_typ") in ("sync_abgabe", "sync_annahme"):
                rolle = "abgabe" if s["stop_typ"] == "sync_abgabe" else "annahme"
                sync_stopps.setdefault(s.get("ref_key"), {"abgabe": [], "annahme": []}
                                       )[rolle].append((tid, s))

    # c) Sync-Präzedenz TOURÜBERGREIFEND: Abgabe-Ankunft ≤ Annahme-Ankunft
    for key, rollen in sorted(sync_stopps.items()):
        if len(rollen["abgabe"]) != 1 or len(rollen["annahme"]) != 1:
            melde(None, None, "sync_unvollstaendig",
                  f"Übergabepunkt {key}: {len(rollen['abgabe'])}× Abgabe / "
                  f"{len(rollen['annahme'])}× Annahme (erwartet: je genau 1×)")
            continue
        (t_ab, s_ab), (t_an, s_an) = rollen["abgabe"][0], rollen["annahme"][0]
        # g) Übergabe an sich selbst: landen Abgabe und Annahme in DERSELBEN Tour, ist die
        # Präzedenz trivial erfüllt (dasselbe Fahrzeug) – operativ übergibt der Fahrer die
        # Ware an sich selbst. Ohne diese Prüfung schweigt pruefe() dazu.
        if t_ab == t_an:
            melde(t_an, s_an.get("seq"), "sync_selbstuebergabe",
                  f"Übergabepunkt {key}: Abgabe und Annahme liegen beide in Tour {t_ab} – "
                  f"das Fahrzeug übergäbe die Ware an sich selbst. Einen der beiden Stopps "
                  f"in eine andere Tour umhängen.")
        elif (s_ab.get("ankunft_sek") or 0) > (s_an.get("ankunft_sek") or 0):
            melde(t_an, s_an.get("seq"), "sync_praezedenz",
                  f"Übergabepunkt {key}: Geber (Tour {t_ab}) kommt "
                  f"{s_ab.get('ankunft_sek')} s an, Nehmer (Tour {t_an}) schon "
                  f"{s_an.get('ankunft_sek')} s – Ware wäre noch nicht da")

        # f) Zielkunde muss NACH der Annahme in DERSELBEN Tour bedient werden
        if sync_ziele and key in sync_ziele:
            ziel_key = sync_ziele[key]
            ziel = next((s for s in _tour(sol, t_an).get("stopps", [])
                         if s.get("stop_typ") == "kunde"
                         and s.get("ref_key") == ziel_key), None)
            if ziel is None:
                melde(t_an, s_an.get("seq"), "sync_ziel",
                      f"Übergabepunkt {key}: Zielkunde {ziel_key} ist nicht mehr "
                      f"in der Annahme-Tour {t_an}")
            elif (ziel.get("ankunft_sek") or 0) < (s_an.get("ankunft_sek") or 0):
                melde(t_an, ziel.get("seq"), "sync_ziel",
                      f"Übergabepunkt {key}: Zielkunde {ziel_key} wird VOR der "
                      f"Annahme angefahren (Ware noch nicht an Bord)")

    return befunde


def sync_ziele_aus_csv(daten_dir=None):
    """Zuordnung 's:<id>' → 'c:<id>' aus daten/kunden.csv + daten/uebergabepunkte.csv.

    ACHTUNG, dokumentierte Annahme: Die IDs vergibt die Datenbank fortlaufend in
    CSV-Zeilenreihenfolge (Import leert die Tabellen vorher via Schema). Kunden-ID
    = Zeilennummer (1-basiert) in kunden.csv, Sync-ID = Zeilennummer in
    uebergabepunkte.csv (Zeilen mit unbekanntem Zielkunden überspringt der Import
    OHNE eine ID zu verbrauchen – solche Zeilen werden hier genauso übersprungen).
    Passt die Annahme nicht (manuell veränderte DB), liefert pruefe() mit dieser
    Zuordnung falsche f)-Befunde – im Zweifel sync_ziele selbst übergeben."""
    # ÜBER common/csvlesen.py, NICHT ÜBER open(..., "utf-8-sig").
    #
    # Hier stand ein eigener CSV-Leser: hartkodierte Kodierung, Komma als Trenner. Das ist eine
    # zweite Kopie desselben Lesers – und die schweigende von beiden. Eine aus deutschem Excel
    # exportierte kunden.csv (Windows-1252 + Semikolon) hat diesen Aufruf mit einem
    # UnicodeDecodeError gesprengt. Der Aufrufer in der Oberfläche
    # (`app_gui._zaehle_probleme`) fing die Ausnahme und lieferte `[]` – und `[]` heißt für jeden
    # Leser „keine Verletzungen". Die App malte „✓ Keine Verletzungen in dieser Tour" in Grün
    # über einen Plan, den sie nie geprüft hatte.
    #
    # Genau diese Datei hat das Projekt schon einmal den Kundenstamm gekostet. Es gibt EINEN
    # Leser dafür, und er verträgt beide Kodierungen und beide Trennzeichen.
    from pathlib import Path

    from common import csvlesen

    daten_dir = daten_dir or os.path.join(_REPO, "daten")
    kunden_pfad = Path(daten_dir) / "kunden.csv"
    sync_pfad = Path(daten_dir) / "uebergabepunkte.csv"
    if not (kunden_pfad.exists() and sync_pfad.exists()):
        return {}
    nr_zu_id = {}
    for i, zeile in enumerate(csvlesen.lies(kunden_pfad), start=1):
        nr_zu_id[str(zeile.get("kundennr", "") or "").strip()] = i
    ziele = {}
    sync_id = 0
    for zeile in csvlesen.lies(sync_pfad):
        kid = nr_zu_id.get(str(zeile.get("ziel_kundennr", "") or "").strip())
        if kid is None:
            continue          # Import überspringt die Zeile ebenfalls
        sync_id += 1
        ziele[f"s:{sync_id}"] = f"c:{kid}"
    return ziele
