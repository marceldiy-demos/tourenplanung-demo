# common/kennzahlen.py – Kennzahlen einer Tourenplanung. EINE gemeinsame Quelle.
#
# Warum dieses Modul existiert: Das exportierte Dashboard (output-agent/dashboard_export.py)
# und das Dashboard im GUI-Startreiter (gui/app_gui.py) haben dieselbe Kennzahl „Auslastung“
# unterschiedlich gerechnet – einmal als Zeit, einmal als Füllgrad. Gleicher Begriff,
# gegensätzliche Bedeutung, dieselbe App. Beide Konsumenten benutzen jetzt diese Funktionen.
#
# BEGRIFFE (bewusst getrennt, siehe Bedienungsanleitung Anhang A):
#   Zeit-Auslastung       = Tourdauer ÷ Arbeitszeit eines Fahrers (ARBEITSZEIT_H, Default 8 h)
#   Max. Tourdauer        = Obergrenze EINER Tour (Solver-Nebenbedingung), NICHT die Arbeitszeit.
#
# Eine „Kapazitäts-Auslastung“ (Ladung ÷ Fahrzeugkapazität) gibt es hier NICHT MEHR: Die
# Ladekapazität ist laut Betrieb kein einschränkender Faktor und seit dem Runden-Umbau (13.07.2026)
# vollständig aus dem Modell entfernt.
import math
import os
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)

from common import nodes as nk        # noqa: E402  – importiert selbst nichts, kein Zirkel

try:
    import config as _config
    ARBEITSZEIT_DEFAULT = _config.ARBEITSZEIT_SEK
    HALTEZEIT_DEFAULT = _config.HALTEZEIT_SEK
except Exception:      # pragma: no cover – Fallback, falls config nicht importierbar
    ARBEITSZEIT_DEFAULT = 8 * 3600
    HALTEZEIT_DEFAULT = 3 * 60

SYNC_TYPEN = ("sync_abgabe", "sync_annahme")


def _meta_wert(sol, feld, default):
    """meta-Feld lesen. Bewusst KEIN `or`: eine bewusst gesetzte 0 (z. B. Haltezeit 0)
    darf nicht still durch den Default ersetzt werden. Nur None/fehlend fällt zurück."""
    v = (sol.get("meta") or {}).get(feld)
    return default if v is None else v


def arbeitszeit_sek(sol):
    """Arbeitszeit eines Fahrers pro Tag (Bezugsgröße der Zeit-Auslastung).
    Bevorzugt meta.arbeitszeit_sek (neue tours.json), sonst config-Default (alte Datei).
    Ein Wert ≤ 0 ist unbrauchbar als Nenner → Default."""
    v = _meta_wert(sol, "arbeitszeit_sek", ARBEITSZEIT_DEFAULT)
    try:
        v = int(v)
    except (TypeError, ValueError):
        return ARBEITSZEIT_DEFAULT
    return v if v > 0 else ARBEITSZEIT_DEFAULT


def haltezeit_je_stopp(sol):
    """Haltezeit je Stopp in Sekunden. 0 ist ein gültiger, bewusst gesetzter Wert."""
    v = _meta_wert(sol, "haltezeit_sek", HALTEZEIT_DEFAULT)
    try:
        v = int(v)
    except (TypeError, ValueError):
        return HALTEZEIT_DEFAULT
    return max(0, v)


def zeit_auslastung(dauer_sek, arbeit_sek):
    """Zeit-Auslastung in Prozent = Tourdauer ÷ Arbeitszeit. 0 statt Division durch Null."""
    return (dauer_sek / arbeit_sek * 100.0) if arbeit_sek else 0.0


def tour_zeiten(t, halt_pro_stopp):
    """Zeitaufschlüsselung einer Tour; nutzt die vom Solver geschriebenen Felder,
    sonst aus den Stopps rekonstruiert (alte tours.json):
      dauer     = Ankunft letzter Stopp − Ankunft erster Stopp
      haltezeit = Anzahl Nicht-Depot-Stopps × Haltezeit je Stopp
      wartezeit = max(0, dauer − fahrzeit − haltezeit)   (nie negativ)
    Die Wartezeit entsteht durch die Sync-Präzedenz: der Nehmer wartet auf den Geber."""
    stopps = t.get("stopps", [])
    fahrzeit = t.get("fahrzeit_sek", 0) or 0
    if t.get("dauer_sek") is not None:
        dauer = t["dauer_sek"]
    elif len(stopps) >= 2:
        dauer = stopps[-1].get("ankunft_sek", 0) - stopps[0].get("ankunft_sek", 0)
    else:
        dauer = 0
    if t.get("haltezeit_sek") is not None:
        halt = t["haltezeit_sek"]
    else:
        halt = sum(1 for s in stopps if s.get("stop_typ") != "depot") * halt_pro_stopp
    if t.get("wartezeit_sek") is not None:
        warten = max(0, t["wartezeit_sek"])
    else:
        warten = max(0, dauer - fahrzeit - halt)
    return {"dauer": max(0, dauer), "fahrzeit": fahrzeit,
            "haltezeit": halt, "wartezeit": warten}


def bin_packing_ffd(dauern, arbeit_sek):
    """First-Fit-Decreasing: bündelt Tourdauern (s) in Behälter der Größe 'arbeit_sek'
    (= Arbeitszeit EINES FAHRERS, NICHT die Ladekapazität eines Fahrzeugs).
    Rückgabe: Liste von Behältern (je eine Liste von Indizes).

    Eine Tour länger als die Arbeitszeit bekommt einen eigenen Behälter (der Rest wird
    negativ und nimmt keine weitere Tour auf) – kein Endlos-Loop.

    ACHTUNG: zeigt Potenzial, KEINE fertige Einsatzplanung. Touren mit Sync-Übergabe haben
    absolute Uhrzeiten (Präzedenz Geber ≤ Nehmer) und lassen sich nicht frei verschieben."""
    if arbeit_sek <= 0:
        return [[i] for i in range(len(dauern))]
    behaelter = []   # je Eintrag: [rest_sekunden, [indizes]]
    for i in sorted(range(len(dauern)), key=lambda k: dauern[k], reverse=True):
        d = dauern[i]
        for b in behaelter:
            if d <= b[0]:
                b[0] -= d
                b[1].append(i)
                break
        else:
            behaelter.append([arbeit_sek - d, [i]])
    return [b[1] for b in behaelter]


def tour_kennzahlen(sol):
    """Pro Tour: Kunden (= Belieferungen dieser Tour), km, Zeiten (Dauer/Fahrzeit/Halt/
    Warten), Zeit-Auslastung, Rest-Arbeitszeit, Start/Ende, Sync-Flag, Farbe – und seit
    dem Runden-Umbau (13.07.2026) `runde` und `fahrer` aus der Tour (fehlen sie: None).

    ACHTUNG zum Feld `kunden`: Es zählt die KUNDENSTOPPS der Tour, also Belieferungen.
    Ein Kunde mit bedarf 3 steht dreimal im Plan (in drei Runden, gleicher ref_key) –
    die Zahl der VERSCHIEDENEN Kunden liefert kunden_anzahl(sol).

    DREI FELDER, DIE ES OHNE DAS RUNDEN-MODELL NICHT GÄBE:
      `letzte_kunde` – Ankunft beim LETZTEN Kunden der Tour (nicht die Heimkehr!). Das ist
                       der Zeitpunkt, an dem das Lieferversprechen dieser Tour erfüllt ist.
      `frist`        – die Frist SEINER Runde (meta.runden_fristen_sek).
      `luecke`       – frist − letzte_kunde: die freie Zeit im Lieferfenster. Hier passen
                       Nachbestellungen hinein. NICHT „frist − ende": Der Wagen darf nach
                       der Frist leer heimfahren, das ist keine Lücke, sondern die Rückfahrt.
      `km_je_kunde`  – die Kennzahl für „zu teuer": Strecke ÷ Belieferungen dieser Tour.
    """
    arbeit = arbeitszeit_sek(sol)
    halt_pro = haltezeit_je_stopp(sol)
    fristen = (sol.get("meta") or {}).get("runden_fristen_sek") or []
    zeilen = []
    for t in sol.get("touren", []) or []:
        stopps = t.get("stopps", []) or []
        kundenstopps = [s for s in stopps if s.get("stop_typ") == "kunde"]
        kunden = len(kundenstopps)
        z = tour_zeiten(t, halt_pro)
        runde = t.get("runde")
        km = (t.get("distanz_m", 0) or 0) / 1000.0
        # Der letzte Kunde – nicht der letzte Stopp (das ist das Depot).
        letzte_kunde = kundenstopps[-1].get("ankunft_sek") if kundenstopps else None
        frist = fristen[runde - 1] if isinstance(runde, int) and 1 <= runde <= len(fristen) else None
        luecke = (frist - letzte_kunde) if (frist is not None and letzte_kunde is not None) else None
        zeilen.append({
            "tour_id": t.get("tour_id"), "fahrzeug": t.get("vehicle_name", ""),
            "farbe": t.get("farbe", "#2a78d6"), "kunden": kunden,
            "runde": runde, "fahrer": t.get("fahrer"),
            "fahrer_idx": t.get("fahrer_idx"),
            "km": km,
            "km_je_kunde": (km / kunden) if kunden else None,
            "fahrzeit": z["fahrzeit"], "dauer": z["dauer"], "haltezeit": z["haltezeit"],
            "wartezeit": z["wartezeit"],
            "zeit_ausl": zeit_auslastung(z["dauer"], arbeit),
            "rest": arbeit - z["dauer"],
            "sync": any(s.get("stop_typ") in SYNC_TYPEN for s in stopps),
            "start": stopps[0]["ankunft_sek"] if stopps else 0,
            "ende": stopps[-1]["ankunft_sek"] if stopps else 0,
            "letzte_kunde": letzte_kunde,
            "frist": frist,
            "luecke": luecke,
            "spaet_heim": bool(t.get("spaet_heim")),
            "kundennamen": [s.get("name") or s.get("ref_key") for s in kundenstopps],
        })
    return zeilen


# --- Das Runden-Modell (seit 13.07.2026) ------------------------------------------------
#
# Der Tag zerfällt in RUNDEN mit festen Abfahrtszeiten (meta.runden_starts_sek). Runde k
# beliefert alle Kunden mit bedarf >= k. Ein FAHRER fährt Runde 1, kommt zurück, lädt neu
# (meta.wechselzeit_sek) und übernimmt die nächste Runde. Die Fahrerzahl steht damit EXAKT
# in meta.fahrer_anzahl (aus vrp.loese) – sie ist keine Schätzung mehr, sondern die Zahl
# der Menschen, die an diesem Tag mindestens einmal rausgefahren sind.

def fahrer_anzahl(sol):
    """Die ECHTE Fahrerzahl des Plans (meta.fahrer_anzahl) oder None bei einer alten
    tours.json. Wo diese Zahl da ist, darf fahrer_bedarf() NICHT mehr angezeigt werden:
    Zwei verschiedene Zahlen unter dem Wort „Fahrer“ waren in diesem Projekt schon einmal
    irreführend (Bündelung ignoriert Uhrzeiten, das Runden-Modell nicht)."""
    v = (sol.get("meta") or {}).get("fahrer_anzahl")
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def belieferungen(sol):
    """Anzahl der geplanten BELIEFERUNGEN = Zahl aller Kundenstopps über alle Touren.
    Ein Kunde mit bedarf 3 zählt dreimal – genau so ist es gemeint."""
    return sum(1 for t in (sol.get("touren") or [])
               for s in (t.get("stopps") or []) if s.get("stop_typ") == "kunde")


def kunden_anzahl(sol):
    """Anzahl der VERSCHIEDENEN Kunden (eindeutige ref_keys). Der mehrfach belieferte
    Kunde steht mehrfach in tours.json – hier zählt er einmal."""
    return len({s.get("ref_key") for t in (sol.get("touren") or [])
                for s in (t.get("stopps") or []) if s.get("stop_typ") == "kunde"})


def schichtplan_befunde(sol):
    """meta.schichtplan_befunde – leer heißt: der Plan ist so fahrbar. Nicht leer heißt:
    er ist es NICHT (die Ausgaben müssen das oben und rot sagen, nicht im Kleingedruckten).

    ACHTUNG: Das ist der GESPEICHERTE Stand aus dem letzten Solverlauf. Nach einem Eingriff
    im Routen-Editor ist er veraltet – deshalb schreibt der Editor ihn mit
    schichtplan_pruefen() neu. Wer hier liest, ohne dass jemand neu geprüft hat, bekommt die
    Antwort auf eine Frage von gestern."""
    v = (sol.get("meta") or {}).get("schichtplan_befunde") or []
    return [str(x) for x in v]


def schichtplan_pruefen(sol) -> list:
    """Ist dieser Plan von echten Menschen fahrbar? Rechnet NACH – allein aus tours.json.

    Die EINE Quelle für diese Frage. `vrp.pruefe_schichtplan()` ruft sie nach dem Solverlauf,
    der Routen-Editor nach jedem Eingriff. Sie braucht KEIN Problem-Objekt (keine Matrix, kein
    config) – nur die Lösung und ihre meta. Genau deshalb kann der Editor sie überhaupt rufen:
    Vorher lag die Prüfung in vrp.py und war an das Problem gebunden, also blieb
    meta.schichtplan_befunde nach jeder Umplanung auf dem Stand des letzten SOLVERLAUFS
    stehen – und Dashboard wie GUI zeigten genau dieses eingefrorene Feld als Antwort auf
    „Ist der Plan fahrbar?". Eine Umplanung, die die Beladezeit zwischen zwei Touren eines
    Fahrers zerstört, wurde weiterhin grün gemeldet.

      a) Das Lieferzeit-VERSPRECHEN ist bei jedem Kunden gehalten,
      b) zwischen zwei Touren desselben Fahrers liegt mindestens die Beladezeit,
      c) sein Arbeitstag (erste Abfahrt bis letzte Rückkehr) bleibt im Rahmen.
    """
    meta = sol.get("meta") or {}
    fristen = meta.get("runden_fristen_sek") or []
    wechsel = int(meta.get("wechselzeit_sek") or 0)
    arbeit = arbeitszeit_sek(sol)
    befunde = []

    # (a) Die Zusage am Kunden – die wichtigste Zeile. Unabhängig vom Solver, aus den
    #     Ankunftszeiten. Hier flogen die 60-Stopp-Monster auf, die einen Runde-1-Kunden
    #     um 16:23 belieferten.
    for t in sol.get("touren") or []:
        r = t.get("runde")
        if not r or int(r) > len(fristen):
            continue
        for s in t.get("stopps") or []:
            if s.get("stop_typ") != "kunde":
                continue
            # Die Zusage kommt aus EINER Quelle (zusage_bis): die engere von Rundenfrist und
            # dem Fenster am Stopp. Vorher stand hier nur die Rundenfrist – und ein Prio-Kunde,
            # der sein eigenes, früheres Fenster riss, erzeugte KEINEN Befund, während der
            # Gantt ihn rot malte.
            frist = zusage_bis(s, meta)
            an = s.get("ankunft_sek")
            if frist is not None and an is not None and an > frist + 60:
                befunde.append(
                    f"Tour {t.get('tour_id')} (Runde {r}): {s.get('name')} wird um "
                    f"{nk.hhmm(an)} beliefert – zugesagt war bis {nk.hhmm(frist)}.")

    # (b)/(c) Der Mensch dahinter. Gruppiert wird nach dem Fahrernamen – derselben
    #     Konvention wie fahrer_schichten().
    nach_fahrer = {}
    for t in sol.get("touren") or []:
        if t.get("fahrer"):
            nach_fahrer.setdefault(t["fahrer"], []).append(t)
    for fahrer, touren in sorted(nach_fahrer.items()):
        touren = sorted(touren, key=lambda t: t.get("start_sek") or 0)
        for a, b in zip(touren, touren[1:]):
            pause = (b.get("start_sek") or 0) - (a.get("ende_sek") or 0)
            if pause < 0:
                befunde.append(
                    f"{fahrer}: Tour {a.get('tour_id')} und {b.get('tour_id')} überlappen – "
                    f"er kann nicht an zwei Orten gleichzeitig sein.")
            elif pause < wechsel:
                befunde.append(
                    f"{fahrer}: zwischen Tour {a.get('tour_id')} "
                    f"(zurück {nk.hhmm(a.get('ende_sek') or 0)}) und Tour {b.get('tour_id')} "
                    f"(los {nk.hhmm(b.get('start_sek') or 0)}) liegen nur {pause // 60} min – "
                    f"die Beladezeit braucht {wechsel // 60}.")
        if touren:
            tag = (touren[-1].get("ende_sek") or 0) - (touren[0].get("start_sek") or 0)
            if tag > arbeit:
                befunde.append(
                    f"{fahrer}: Arbeitstag {tag // 3600}:{tag % 3600 // 60:02d} h "
                    f"(erlaubt {arbeit // 3600}:{arbeit % 3600 // 60:02d} h).")

    # (d) DIE REIHENFOLGE DES TAGES – Physik, keine Zusage.
    #
    # Wer zweimal beliefert wird, bekommt die erste Lieferung VOR der zweiten. Das ist keine
    # Vereinbarung, über die man reden könnte: Es ist dieselbe Ware am selben Ort.
    #
    # WARUM DAS HIER STEHEN MUSS UND NICHT NUR IM SOLVER: Prüfung (a) oben misst gegen
    # `zusage_bis()` – also gegen `zf_bis_sek` AM STOPP. Und genau das schreibt der Editor
    # selbst (`tour_frist_setzen`, `tour_aufloesen` mit Spielraum). Weitet er das Fenster eines
    # Runde-1-Kunden über den Start der Runde 2 hinaus, liegt die Überholung INNERHALB seiner
    # eigenen, gerade geweiteten Zusage – und (a) schweigt. Der Plan wäre grün und unfahrbar.
    # (Gemessen am 14.07.2026: MUSTER GMBH, Runde 1 um 10:02, Runde 2 um 09:28.)
    #
    # Eine Nachprüfung, welche dieselbe Größe befragt, die der Eingriff gerade gesetzt hat,
    # ist keine Nachprüfung. Diese hier misst die ANKUNFTSZEITEN gegeneinander.
    je_kunde = {}
    for t in sol.get("touren") or []:
        for s in t.get("stopps") or []:
            if s.get("stop_typ") != "kunde":
                continue
            r, an = s.get("runde"), s.get("ankunft_sek")
            if r is None or an is None:
                continue
            je_kunde.setdefault(s.get("ref_key"), []).append(
                (int(r), int(an), s.get("name"), t.get("tour_id")))
    for lieferungen in je_kunde.values():
        lieferungen.sort(key=lambda e: e[0])            # nach Runde
        for (r1, an1, name, t1), (r2, an2, _n2, t2) in zip(lieferungen, lieferungen[1:]):
            if an1 >= an2:
                befunde.append(
                    f"{name}: Die Lieferung der Runde {r1} (Tour {t1}, {nk.hhmm(an1)}) kommt "
                    f"NACH der Lieferung der Runde {r2} (Tour {t2}, {nk.hhmm(an2)}) – "
                    f"die erste Lieferung überholt die zweite.")
    return befunde


def fahrer_anzahl_gerechnet(sol) -> int:
    """Wie viele MENSCHEN fahren in diesem Plan? Aus den Touren gezählt, nicht aus meta.

    meta.fahrer_anzahl schreibt nur der Solver. Nach einer Umplanung im Editor (Tour an einen
    anderen Fahrer, Tour leergeräumt) stimmt sie nicht mehr – und ausgerechnet die Zahl, auf
    die es dem Betrieb ankommt, bliebe eingefroren. Eine Tour ohne Kundenstopps zählt NICHT: Wer nur
    noch vom Depot zum Depot fährt, fährt nicht."""
    fahrer = set()
    for t in sol.get("touren") or []:
        hat_kunden = any(s.get("stop_typ") == "kunde" for s in (t.get("stopps") or []))
        if hat_kunden and t.get("fahrer"):
            fahrer.add(t["fahrer"])
    return len(fahrer)


def runden_kennzahlen(sol):
    """Je Runde eine Zeile: Touren, Belieferungen, km, Zeitraum, eingesetzte Fahrer.

    Zeitraum = früheste Abfahrt bis späteste Rückkehr der Touren DIESER Runde (gerechnet,
    nicht der geplante Rundenstart – der steht als `plan_start` daneben, damit man sieht,
    ob eine Runde später losfuhr als vorgesehen).
    Touren ohne `runde` (alte tours.json) landen unter runde=None – sie verschwinden nicht.
    """
    starts = (sol.get("meta") or {}).get("runden_starts_sek") or []
    gruppen = {}
    for z in tour_kennzahlen(sol):
        g = gruppen.setdefault(z["runde"], {
            "runde": z["runde"], "plan_start": None, "touren": [], "belieferungen": 0,
            "km": 0.0, "von": None, "bis": None, "fahrer": []})
        g["touren"].append(z["tour_id"])
        g["belieferungen"] += z["kunden"]
        g["km"] += z["km"]
        g["von"] = z["start"] if g["von"] is None else min(g["von"], z["start"])
        g["bis"] = z["ende"] if g["bis"] is None else max(g["bis"], z["ende"])
        if z["fahrer"] and z["fahrer"] not in g["fahrer"]:
            g["fahrer"].append(z["fahrer"])
    for r, g in gruppen.items():
        if isinstance(r, int) and 1 <= r <= len(starts):
            g["plan_start"] = starts[r - 1]
        g["n_touren"] = len(g["touren"])
        g["n_fahrer"] = len(g["fahrer"])
    # None (Tour ohne Runde) ans Ende, sonst nach Rundennummer
    return sorted(gruppen.values(),
                  key=lambda g: (g["runde"] is None, g["runde"] if g["runde"] is not None else 0))


def fahrer_schichten(sol):
    """Je FAHRER eine Zeile: seine Touren (nach Runde sortiert), sein Arbeitstag
    (erste Abfahrt bis letzte Rückkehr), die Summe seiner Tourdauern und der Leerlauf
    dazwischen (Arbeitstag − Summe Tourdauern; darin steckt die Beladezeit).

    DAS ist die Kernaussage des Runden-Modells: Ein Mensch fährt mehrmals raus.
    Touren ohne Fahrer werden übersprungen (sie tauchen im Dashboard als Hinweis auf).

    ⚠ `leerlauf` IST DIE ZEIT ZWISCHEN ZWEI TOUREN – nicht die Untätigkeit des Fahrers.
    Wer nur EINE Tour fährt, hat definitionsgemäß nichts dazwischen und steht hier mit
    0:00 h, obwohl er den ganzen Rest des Tages nichts tut. Ausgerechnet der teuerste Fall
    meldet also die kleinste Zahl. Er wird deshalb NICHT hier umdefiniert (vrp._slots rechnet
    einen eigenen Leerlauf in die Fixkosten, und eine dritte fast gleichnamige Zahl für
    dieselbe Aussage wäre genau der Fehler, gegen den dieses Projekt gebaut ist), sondern
    als BEFUND sichtbar gemacht: `einzeltour` je Zeile und `einzeltour_fahrer(sol)`."""
    arbeit = arbeitszeit_sek(sol)
    gruppen = {}
    for t, z in zip(sol.get("touren") or [], tour_kennzahlen(sol)):
        name = z["fahrer"]
        if not name:
            continue
        g = gruppen.setdefault(name, {
            "fahrer": name, "fahrer_idx": t.get("fahrer_idx"), "touren": [],
            "summe_dauer": 0, "km": 0.0, "belieferungen": 0})
        g["touren"].append(z)
        g["summe_dauer"] += z["dauer"]
        g["km"] += z["km"]
        g["belieferungen"] += z["kunden"]
    schichten = []
    for g in gruppen.values():
        g["touren"].sort(key=lambda z: (z["runde"] is None, z["runde"], z["start"]))
        g["start"] = min(z["start"] for z in g["touren"])
        g["ende"] = max(z["ende"] for z in g["touren"])
        g["arbeitstag"] = g["ende"] - g["start"]
        # Leerlauf = die Zeit ZWISCHEN seinen Touren (Beladen, Warten). Bei nur einer Tour
        # gibt es kein Dazwischen – die 0 ist dann keine Aussage über seine Auslastung.
        g["leerlauf"] = max(0, g["arbeitstag"] - g["summe_dauer"])
        # Genau EINE Tour am ganzen Tag: der Fahrer, den man sich sparen könnte (→ Befund).
        g["einzeltour"] = len(g["touren"]) == 1
        g["runden"] = [z["runde"] for z in g["touren"]]
        # Auslastung bezogen auf den Arbeitstag EINES FAHRERS (ARBEITSZEIT_H) – dieselbe
        # Definition wie überall sonst, hier aber auf den ganzen Tag des Menschen.
        g["auslastung"] = zeit_auslastung(g["arbeitstag"], arbeit)
        schichten.append(g)
    schichten.sort(key=lambda g: (g["fahrer_idx"] if g["fahrer_idx"] is not None else 99,
                                  g["fahrer"]))
    return schichten


# --- DIE SCHWACHSTELLEN -----------------------------------------------------------------
#
# „Die Software ist nur die PLANUNGSHILFE. Sie soll SCHWACHSTELLEN AUFDECKEN und UMPLANUNGEN
#  möglich machen." (Betriebsleiter, 13.07.2026)
#
# Das Runden-Modell erzeugt fünf Sorten von Schwachstellen. Sie stehen hier – EINE Quelle für
# Dashboard und Report –, weil jede von ihnen eine ENTSCHEIDUNG des Betriebsleiters auslöst und
# keine Zahl, die man nur zur Kenntnis nimmt:
#
#   teure_touren()      → mit dem Kunden reden (Liefergebühr, seltener beliefern)
#   einzeltour_fahrer() → ein ganzer Mensch für eine einzige Tour: umverteilen
#   nicht_machbar()     → gebrochene Zusage: Frist verschieben oder Kunde abgeben
#   luecken()           → hier passen Nachbestellungen rein
#   spaet_heimkehrer()  → hier kostet der weiche Rückkehr-Modus Zeit in der Folgerunde
#
# KEINE davon gehört in schichtplan_pruefen(): Die Funktion beantwortet „ist der Plan
# FAHRBAR?" – und ein Plan mit zwei Einzeltour-Fahrern IST fahrbar. Er ist nur teuer.

TEUER_MAX_KUNDEN = 5     # Ab hier ist eine Tour verdächtig dünn (der Betrieb: „ganz wenige Kunden")


def teure_touren(sol, max_kunden=TEUER_MAX_KUNDEN):
    """Touren mit sehr wenigen Belieferungen – die Kunden liegen zu weit draußen.

    Betriebsleiter wörtlich: „mit denen muss perspektivisch gesprochen werden weil die lieferung
    zu teuer ist. das fällt aber auf wenn wir plötzlich nur ganz wenige kunden in einer tour
    haben."

    Die Kennzahl ist NICHT die Kilometerzahl der Tour (eine lange Tour mit 24 Kunden ist
    billig), sondern **km je Kunde**. Sortiert: der teuerste zuerst.
    """
    treffer = [z for z in tour_kennzahlen(sol)
               if z["kunden"] and z["kunden"] <= max_kunden]
    treffer.sort(key=lambda z: -(z["km_je_kunde"] or 0))
    return treffer


def einzeltour_fahrer(sol):
    """Wer fährt heute nur EINE EINZIGE Tour – und hat sonst nichts?

    Betriebsleiter wörtlich (14.07.2026): „beide Fahrer würden nur diese eine Tour fahren und
    hätten sonst nichts. Bevor ich 2 Fahrer nur so fahren lasse, nehme ich die Touren und
    verteile die auf alle anderen 2er-Touren … und ich kann auf die beiden Fahrer verzichten."

    WARUM KEINE DER BESTEHENDEN LISTEN DAS FINDET – und warum das die gefährlichste Sorte
    Fehler dieses Projekts ist (eine plausible Zahl, kein Absturz):
      * `fahrer_schichten()[…]["leerlauf"]` misst die Zeit ZWISCHEN zwei Touren. Wer nur eine
        fährt, hat kein Dazwischen: Ausgerechnet der untätigste Mensch des Plans steht mit
        **0:00 h Leerlauf** in der Tabelle, direkt neben Kollegen mit 1:30 h.
      * `teure_touren()` sieht nur km je Kunde. Eine Einzeltour mit 11 Kunden und 5 km/Kunde
        ist dort völlig unauffällig – und kostet trotzdem einen ganzen Fahrertag.
      * `schichtplan_pruefen()` sagt „0 Befunde", und das ist RICHTIG: Der Plan ist fahrbar.
        Er ist nur teuer. Deshalb steht dieser Befund hier und nicht dort.

    MATRIXFREI wie alles in diesem Modul – gerechnet allein aus tours.json, ohne Problem-Objekt
    und ohne OSRM. Nur deshalb darf der Routen-Editor ihn nach JEDEM Eingriff neu rufen.

    WAS DIESE FUNKTION NICHT BEHAUPTET – und warum:
      Es gab hier ein Feld `spart_fahrer: 1`. Es war eine bedingungslose Zusage, dass sein
      Wegfall einen Menschen spart – und sie ist FALSCH, sobald seine Stopps nirgends
      hinpassen. Gemessen an Toms Plan: Von den 14 Stopps des Einzeltour-Fahrers ließ sich
      KEIN EINZIGER umhängen (Runde 1 war am Anschlag). Ob es einen Fahrer spart, weiß erst
      `editor.tour_aufloesen()` – nach der Rechnung, nicht davor.
      Ebenso wenig behauptet sie die eingesparten KILOMETER: Seine Stopps muss jemand anders
      übernehmen, und was dieser Umweg kostet, hängt an der Straße, nicht an dieser Datei.

      `andere_touren` – wie viele Touren derselben Runde seine Stopps überhaupt aufnehmen
                        könnten.
      `andere_luft`   – wie viel Zeit diese Touren zusammen VERTRAGEN, bevor eine Zusage reißt
                        (Summe der ENGSTEN Puffer, nicht der End-Lücken – siehe
                        `_engster_puffer`). Eine Obergrenze, keine Zusage: Jeder umgehängte
                        Stopp kostet zusätzlich die Anfahrt.

    Sortiert: der am wenigsten Beschäftigte zuerst.
    """
    meta = sol.get("meta") or {}
    zeilen = tour_kennzahlen(sol)
    touren = {t.get("tour_id"): t for t in (sol.get("touren") or [])}
    treffer = []
    for g in fahrer_schichten(sol):
        if len(g["touren"]) != 1:
            continue
        z = g["touren"][0]
        andere = [a for a in zeilen
                  if a["runde"] == z["runde"] and a["tour_id"] != z["tour_id"]]
        treffer.append({
            "fahrer": g["fahrer"], "fahrer_idx": g["fahrer_idx"],
            "tour_id": z["tour_id"], "runde": z["runde"], "farbe": z["farbe"],
            "kunden": z["kunden"], "kundennamen": z["kundennamen"],
            "km": round(z["km"], 1),
            "km_je_kunde": round(z["km_je_kunde"], 1) if z["km_je_kunde"] else None,
            "start": z["start"], "ende": z["ende"], "dauer": z["dauer"],
            "auslastung": g["auslastung"],
            "frist": z["frist"], "luecke": z["luecke"],
            "spaet_heim": z["spaet_heim"],
            "andere_touren": len(andere),
            "andere_luft": sum(max(0, _engster_puffer(touren.get(a["tour_id"]), meta) or 0)
                               for a in andere),
        })
    treffer.sort(key=lambda e: (e["auslastung"], -e["km"]))
    return treffer


def _engster_puffer(tour, meta):
    """Wie viel Zeit verträgt diese Tour WIRKLICH, bevor eine Zusage reißt?

    NICHT die Lücke am Tourende (Frist − Ankunft beim letzten Kunden). Die war hier zuerst
    eingesetzt, und sie ist um ein Vielfaches zu optimistisch: Ein Stopp, den man in die MITTE
    einer Tour schiebt, verspätet JEDEN Kunden dahinter. Bindend ist deshalb der ENGSTE Puffer
    der Tour, nicht der letzte.

    Gemessen an Toms Plan (die zehn anderen Runde-1-Touren neben Tour 11):
        Summe der End-Lücken:      2:27 h   ← stand so im Dashboard
        Summe der engsten Puffer:  0:54 h   ← was wirklich verträglich ist
        engster Puffer überhaupt:  4 Sekunden.
    Die App bot 2:27 h Platz an – und der Editor konnte keinen einzigen der 14 Stopps
    unterbringen. Eine Zahl, die zum Umplanen einlädt und dann nicht trägt, ist schlimmer als
    gar keine.

    Die Zusage je Stopp kommt aus `zusage_bis()` – EINE Quelle (inklusive Prio-Fenster).
    """
    if not tour:
        return None
    puffer = [zusage_bis(s, meta) - s["ankunft_sek"]
              for s in (tour.get("stopps") or [])
              if s.get("stop_typ") == "kunde" and s.get("ankunft_sek") is not None
              and zusage_bis(s, meta) is not None]
    return min(puffer) if puffer else None


def teure_kunden(sol, mindest_km=60):
    """WELCHER KUNDE kostet das Geld – nicht welche Tour.

    Die Tour ist nur das Symptom. Reden muss der Betrieb mit dem KUNDEN, und dafür braucht der Leiter
    eine Zahl je Kunde, keine je Tour. Der Unterschied ist erheblich: Ein Premium-Kunde
    (bedarf 4) weit draußen wird VIERMAL AM TAG angefahren – er kostet das Vierfache einer
    einzelnen Tour, und genau das sieht man in keiner Tourliste.

    Umlage: Jede Belieferung trägt ihren Anteil an der Tour, in der sie gefahren wird
    (Tour-km ÷ Belieferungen dieser Tour). Das ist eine faire, einfache Zurechnung – nicht
    der echte Umweg (den müsste man gegen eine Route OHNE diesen Kunden rechnen), aber eine,
    die niemanden benachteiligt und die man erklären kann.

    Zurück kommt, wer über `mindest_km` am Tag kostet, teuerster zuerst.
    """
    je_kunde = {}
    for t, z in zip(sol.get("touren") or [], tour_kennzahlen(sol)):
        n = z["kunden"]
        if not n:
            continue
        anteil = z["km"] / n
        for s in t.get("stopps") or []:
            if s.get("stop_typ") != "kunde":
                continue
            e = je_kunde.setdefault(s["ref_key"], {
                "ref_key": s["ref_key"], "name": s.get("name") or s["ref_key"],
                "adresse": s.get("adresse") or "", "km": 0.0,
                "belieferungen": 0, "runden": set(), "touren": set()})
            e["km"] += anteil
            e["belieferungen"] += 1
            if s.get("runde"):
                e["runden"].add(int(s["runde"]))
            e["touren"].add(t.get("tour_id"))

    liste = []
    for e in je_kunde.values():
        if e["km"] < mindest_km:
            continue
        e = dict(e)
        e["runden"] = sorted(e["runden"])
        e["touren"] = sorted(x for x in e["touren"] if x is not None)
        e["km"] = round(e["km"], 1)
        e["km_je_lieferung"] = round(e["km"] / e["belieferungen"], 1)
        liste.append(e)
    liste.sort(key=lambda e: -e["km"])
    return liste


def nicht_machbar(sol):
    """meta.nicht_zugeordnet – die GEBROCHENEN ZUSAGEN, nach Runde sortiert.

    Jeder Eintrag ist eine Belieferung, die der Solver nicht unterbringen konnte: Kunde,
    Runde, Grund. Das ist die einzige Liste in der ganzen Auswertung, bei der eine leere
    Liste die gute Nachricht ist – deshalb geben Dashboard und Report sie groß und rot aus.

    Dedup läuft über (ref_key, runde), nie über den Kunden allein: Ein Kunde mit bedarf 3,
    dem nur die zweite Belieferung fehlt, wird morgens und mittags beliefert – aber eben
    nicht um halb zehn. Das ist ein echter Ausfall und kein Duplikat.
    """
    roh = (sol.get("meta") or {}).get("nicht_zugeordnet") or []
    eintraege, gesehen = [], set()
    for e in roh:
        if not isinstance(e, dict):
            continue
        marke = (e.get("ref_key"), e.get("runde"))
        if marke in gesehen:
            continue
        gesehen.add(marke)
        eintraege.append({
            "ref_key": e.get("ref_key"),
            "name": e.get("name") or e.get("ref_key") or "(ohne Namen)",
            "adresse": e.get("adresse") or "",
            "runde": e.get("runde"),
            "grund": e.get("grund") or "Kein Grund angegeben.",
        })
    eintraege.sort(key=lambda e: (e["runde"] is None, e["runde"] or 0, e["name"]))
    return eintraege


def stille_ausfaelle(sol, kunden_csv=None):
    """Belieferungen, die im Plan FEHLEN, ohne dass jemand sie gemeldet hätte.

    Das ist der Wächter über der einzigen Aussage der Auswertung, bei der „leer" die gute
    Nachricht ist. `nicht_machbar()` liest nur `meta.nicht_zugeordnet` – also das, was der
    Solver selbst zugegeben hat. Verschwindet eine Belieferung auf einem anderen Weg (der
    dokumentierte offene Bug „Kunde ohne Koordinaten fällt lautlos aus tours.json"), bleibt
    diese Liste leer und die Seite meldet fröhlich „alle Zusagen gehalten".

    Deshalb hier ein SOLL/IST-ABGLEICH aus tours.json allein, ohne zweite Quelle:
    Ein Kunde, der in Runde 1 und 3 vorkommt, aber nicht in Runde 2, hat ein Loch – seine
    Belieferungen müssen lückenlos bei 1 anfangen und durchzählen (Runde k setzt bedarf ≥ k
    voraus). Fehlt eine dazwischen, ist das beweisbar ein Ausfall.

    Zurückgegeben wird, was gefunden wurde. Leer heißt: Der Plan ist in sich schlüssig.
    """
    nach_kunde = {}
    for t in sol.get("touren") or []:
        for s in t.get("stopps") or []:
            if s.get("stop_typ") == "kunde" and s.get("runde"):
                nach_kunde.setdefault(s["ref_key"], {"name": s.get("name"), "runden": set()})
                nach_kunde[s["ref_key"]]["runden"].add(int(s["runde"]))

    # Was schon gemeldet ist, ist kein STILLER Ausfall.
    gemeldet = {(e.get("ref_key"), e.get("runde"))
                for e in ((sol.get("meta") or {}).get("nicht_zugeordnet") or [])
                if isinstance(e, dict)}

    funde = []
    for key, d in nach_kunde.items():
        runden = d["runden"]
        fehlend = set(range(1, max(runden) + 1)) - runden
        for r in sorted(fehlend):
            if (key, r) in gemeldet:
                continue
            funde.append({
                "ref_key": key, "name": d["name"] or key, "runde": r,
                "grund": f"Diese Belieferung fehlt im Plan – der Kunde wird in Runde "
                         f"{min(runden)} und {max(runden)} beliefert, aber nicht in Runde {r}. "
                         f"Sie steht auch NICHT unter „nicht zugeordnet“: Sie ist lautlos "
                         f"verschwunden.",
            })
    funde.sort(key=lambda e: (e["runde"], e["name"]))
    return funde


def tour_spielraum(sol):
    """WIE WEIT LÄSST SICH JEDE TOUR DEHNEN – und WAS hält sie auf?

    Das ist die Tabelle, nach der der Betriebsleiter plant. Er hat sie in Worten
    aufgeschrieben, weil die App sie nicht zeigte:

        „Route 6 hat noch Leerlauf, Route 1 auch, die andere 10 oder 11 hat keinen Nachfolger,
         Route 18, 17 haben auch noch Luft hinten raus, weshalb man die erste Tour verlängern
         könnte. Route 19 und 13 haben keinen Nachfolger und noch Platz nach hinten."

    Und der Satz, der erklärt, warum „gib N Stopps ab" beim Verlängern nicht funktioniert:

        „die Anzahl der Stops spielt bei der VERKÜRZUNG einer Route eine Rolle, aber nicht bei
         der VERLÄNGERUNG."

    Denn beim Verlängern ist die Frage nicht „wie viele passen rein", sondern WIE VIEL ZEIT
    die Tour hat. Und die hängt an ZWEI Dingen, die nichts miteinander zu tun haben:

    `luft`      – Wie viel später dürfte diese Tour fahren, ohne dass ein Kunde seine Zusage
                  verliert? Der ENGSTE Stopp entscheidet, nicht der letzte: Wer mitten in der
                  Tour einen Stopp einschiebt, verspätet ALLE dahinter. (Deshalb NICHT
                  `luecken()` – die misst die Lücke am Tourende und ist um ein Vielfaches zu
                  optimistisch.)

    `bis_folge` – Wie viel später dürfte sie heimkommen, ohne die NÄCHSTE TOUR IHRES FAHRERS
                  zu verzögern? Hat er keine, ist das unbegrenzt (None) – und genau das meint
                  „hat keinen Nachfolger": Dieser Wagen kann bleiben, so lange er will, es
                  wartet niemand auf ihn. Die einzige Grenze sind dann die Zusagen seiner
                  eigenen Kunden – und der Arbeitstag.

    Beide Grenzen zusammen sagen, wie weit man den Endtermin dieser Tour schieben kann. Und
    wo `luft` klein und `bis_folge` unbegrenzt ist, lohnt sich das Gespräch mit den Kunden:
    Dort steht ein ganzer Fahrer, den nichts aufhält außer einer Zusage.
    """
    meta = sol.get("meta") or {}
    starts = list(meta.get("runden_starts_sek") or [])
    wechsel = int(meta.get("wechselzeit_sek") or 0)
    arbeit = arbeitszeit_sek(sol)

    runden_je_fahrer = {}
    for t in (sol.get("touren") or []):
        idx, r = t.get("fahrer_idx"), t.get("runde")
        if idx is not None and r:
            runden_je_fahrer.setdefault(idx, set()).add(int(r))

    zeilen = []
    for t in (sol.get("touren") or []):
        kunden = [s for s in (t.get("stopps") or []) if s.get("stop_typ") == "kunde"]
        if not kunden:
            continue
        r = int(t.get("runde") or 0)
        idx = t.get("fahrer_idx")

        # (1) Was die KUNDEN erlauben – der engste Puffer der Tour.
        puffer = [zusage_bis(s, meta) - s["ankunft_sek"]
                  for s in kunden
                  if zusage_bis(s, meta) is not None and s.get("ankunft_sek") is not None]
        luft = min(puffer) if puffer else None

        # (2) Was die FOLGETOUR erlaubt – und ob es überhaupt eine gibt.
        spaeter = sorted(x for x in runden_je_fahrer.get(idx, ()) if x > r)
        if spaeter:
            nach_r = spaeter[0]
            nach_start = starts[nach_r - 1] if 1 <= nach_r <= len(starts) else None
            # Er muss so rechtzeitig heim sein, dass er nach der Beladezeit die nächste Runde
            # zu ihrem regulären Start beginnen kann. Kommt er später, verzögert er sie.
            bis_folge = (int(nach_start) - wechsel - int(t.get("ende_sek") or 0)
                         if nach_start is not None else None)
        else:
            nach_r = None
            bis_folge = None        # KEIN NACHFOLGER – ihn hält niemand auf

        # (3) Der Arbeitstag – die einzige Grenze, die auch ohne Nachfolger bleibt.
        erste = min((x.get("start_sek") for x in (sol.get("touren") or [])
                     if x.get("fahrer_idx") == idx and x.get("start_sek") is not None),
                    default=t.get("start_sek") or 0)
        bis_feierabend = int(erste) + arbeit - int(t.get("ende_sek") or 0)

        zeilen.append({
            "tour_id": t.get("tour_id"), "runde": r,
            "fahrer": t.get("fahrer"), "fahrer_idx": idx,
            "kunden": len(kunden),
            "start": t.get("start_sek"), "ende": t.get("ende_sek"),
            "luft": luft,                       # Sek., None = keine Zusage bekannt
            "folge_runde": nach_r,              # None = KEIN Nachfolger
            "bis_folge": bis_folge,             # Sek. bis er die Folgetour verzögert
            "bis_feierabend": bis_feierabend,   # Sek. bis der Arbeitstag reißt
            "spaet_heim": bool(t.get("spaet_heim")),
        })
    zeilen.sort(key=lambda z: (z["runde"], z["tour_id"]))
    return zeilen


def luecken(sol):
    """Die freie Zeit im Lieferfenster – je Tour und je Runde in Summe.

    Lücke = Frist der Runde − Ankunft beim LETZTEN KUNDEN dieser Tour.

    ACHTUNG, die Falle: NICHT „Frist − Heimkehr" rechnen. Das Lieferversprechen gilt am
    KUNDEN; der Wagen darf danach leer heimfahren. Die Rückfahrt ist keine Lücke – sie
    steht keinem Kunden zur Verfügung. Wer so rechnet, meldet dem Betriebsleiter genau dort
    freie Kapazität, wo der Wagen schon auf der Autobahn nach Hause ist.

    Rückgabe: {"touren": [...], "runden": [...], "summe": sek}
    `summe` und `frei` je Runde zählen NUR positive Lücken – eine Fristverletzung
    (negative Lücke) ist kein Guthaben, das eine andere Tour aufwiegt. Verletzungen stehen
    getrennt in `verletzt`.
    """
    zeilen = [z for z in tour_kennzahlen(sol) if z["luecke"] is not None]
    gruppen = {}
    for z in zeilen:
        g = gruppen.setdefault(z["runde"], {
            "runde": z["runde"], "frist": z["frist"], "frei": 0, "touren": 0,
            "verletzt": [], "kleinste": None})
        g["touren"] += 1
        if z["luecke"] >= 0:
            g["frei"] += z["luecke"]
            g["kleinste"] = z["luecke"] if g["kleinste"] is None \
                else min(g["kleinste"], z["luecke"])
        else:
            g["verletzt"].append(z)
    runden = sorted(gruppen.values(), key=lambda g: g["runde"] or 0)
    return {
        "touren": sorted(zeilen, key=lambda z: (z["runde"] or 0, -(z["luecke"] or 0))),
        "runden": runden,
        "summe": sum(g["frei"] for g in runden),
    }


def tagesende_sek(sol):
    """Wann der letzte Wagen spätestens wieder im Hof steht (meta.tagesende_sek).

    Der Solver kennt die Zahl als `problem.tagesende()`; sie steht seit dem 14.07.2026 auch in
    meta – ohne sie könnte der Editor die Spät-Heimkehr der LETZTEN Runde nicht beurteilen (er
    hat kein Problem-Objekt).

    Eine ÄLTERE tours.json hat das Feld nicht: dann Rundenstart 1 + Arbeitszeit – exakt die
    Formel aus model.Problem.tagesende(), kein Ersatzwert. Fehlt auch die, ist die Zeit
    unbekannt (None) und es wird NICHTS behauptet."""
    meta = sol.get("meta") or {}
    v = meta.get("tagesende_sek")
    if v is None:
        starts = meta.get("runden_starts_sek") or []
        start1 = meta.get("tour_start_sek")
        if start1 is None and starts:
            start1 = starts[0]
        arbeit = meta.get("arbeitszeit_sek")
        if start1 is None or arbeit is None:
            return None
        try:
            return int(start1) + int(arbeit)
        except (TypeError, ValueError):
            return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def harte_grenzen(sol):
    """DIE GRENZE, DIE AUCH EIN SPIELRAUM NICHT ÜBERSCHREITEN DARF.

    Ein Kunde mit `bedarf` 2 bekommt zwei Lieferungen am Tag – die erste in Runde 1, die zweite
    in Runde 2. Wird die ERSTE zu weit nach hinten geschoben, kommt sie NACH der zweiten.

    Gemessen (14.07.2026, drei Stunden Spielraum beim Auflösen von Tour 11):
        MUSTER GMBH: Runde 1 um 10:02 – und Runde 2 um 09:28.
    Die zweite Lieferung überholte die erste. Kein Befund, kein Absturz, ein Plan, den kein
    Fahrer fahren kann.

    Das ist keine Zusage, über die man verhandeln könnte, sondern die Reihenfolge des Tages.
    Deshalb steht sie NICHT im Spielraum, sondern hier: Die Belieferung der Runde k muss VOR
    dem Start der Runde k+1 dieses Kunden liegen.

    Rückgabe: {(ref_key, runde) → späteste zulässige Ankunft}. Wer keine weitere Lieferung hat,
    steht nicht drin – ihn hält nichts auf.

    ⚠ WIRFT `ValueError`, wenn der Plan Runden trägt, seine `meta` aber keine (oder zu wenige)
    `runden_starts_sek`. Das ist Absicht: Vorher fiel die Funktion in diesem Fall OFFEN aus –
    sie lieferte ein leeres Dict, und ein leeres Dict heißt „kein Kunde ist gebunden". Der
    Editor hätte dann jeden Stopp beliebig weit verschoben, und `_warum_gebunden()` hätte dem
    Planer „0 gebunden, 14 frei" gemeldet – für genau die Tour, deren elf gebundene Kunden der
    Grund waren, diese Funktion zu schreiben. Wer die Grenzen nicht kennt, muss die Arbeit
    verweigern, nicht raten.
    """
    meta = sol.get("meta") or {}
    starts = list(meta.get("runden_starts_sek") or [])
    runden_je_kunde = {}
    for t in (sol.get("touren") or []):
        for s in (t.get("stopps") or []):
            if s.get("stop_typ") != "kunde" or not s.get("runde"):
                continue
            runden_je_kunde.setdefault(s["ref_key"], set()).add(int(s["runde"]))

    if not runden_je_kunde:
        return {}          # ein Plan ohne Runden (alte tours.json) – hier bindet nichts

    hoechste = max(r for runden in runden_je_kunde.values() for r in runden)
    if hoechste > len(starts):
        raise ValueError(
            f"Der Plan enthält Belieferungen bis Runde {hoechste}, seine meta kennt aber nur "
            f"{len(starts)} Rundenstarts. Ohne sie lässt sich nicht sagen, welche Lieferung vor "
            f"welcher liegen muss – dieser Plan kann nicht umgeplant werden. "
            f"(Neu berechnen erzeugt die fehlenden Angaben.)")

    aus = {}
    for key, runden in runden_je_kunde.items():
        folge = sorted(runden)
        for i, r in enumerate(folge[:-1]):
            naechste = folge[i + 1]
            aus[(key, r)] = int(starts[naechste - 1])
    return aus


def zusage_bis(stopp, meta):
    """BIS WANN hat dieser Kunde seine Lieferung zugesagt bekommen? DIE EINE STELLE.

    Es gab zwei Antworten darauf, und sie widersprachen sich:
      * `schichtplan_pruefen()` – die Antwort auf „Ist der Plan fahrbar?" – maß gegen die
        RUNDENFRIST (meta.runden_fristen_sek).
      * Der Gantt, `validate.py` und der Routen-Editor messen gegen `zf_bis_sek` am Stopp.

    Für einen Prio-Kunden ist `zf_bis_sek` FRÜHER als die Rundenfrist (sein Fenster endet nach
    den ersten 60 % der Runde). Wird er danach beliefert, malt der Gantt einen roten Punkt –
    und `schichtplan_pruefen` sagte „fahrbar". Wieder zwei Definitionen derselben Rechnung,
    wieder eine plausible grüne Zahl.

    ES GILT, WAS AM STOPP STEHT. `zf_bis_sek` ist die Zusage an DIESEN Kunden für DIESE
    Belieferung – der Solver hat dort bereits alles verrechnet: die Rundenfrist, das Prio-Fenster
    und den mit dem Kunden ausgehandelten Spielraum (`spielraum_min` in daten/kunden.csv).
    Die Rundenfrist ist nur der Rückfall für alte Dateien, in denen das Feld fehlt.

    HIER STAND ZUERST `min(Rundenfrist, zf_bis_sek)` – und das war der Fehler, den der Betriebsleiter
    gefunden hat: Sobald ein Kunde ausdrücklich SPÄTER beliefert werden darf, hätte die
    Rundenfrist seine eigene Zusage wieder überstimmt. Die App hätte die Lieferung als gebrochene
    Zusage gemeldet, orange gefärbt und den Plan für unfahrbar erklärt – obwohl mit genau diesem
    Kunden genau das vereinbart wurde. Eine App, die die Entscheidung des Planers als Fehler
    anzeigt, ist keine Planungshilfe.
    """
    if stopp.get("zf_bis_sek") is not None:
        return int(stopp["zf_bis_sek"])
    fristen = (meta or {}).get("runden_fristen_sek") or []
    r = stopp.get("runde")
    if isinstance(r, int) and 1 <= r <= len(fristen):
        return int(fristen[r - 1])
    return None


def gelockerte_zusagen(sol):
    """Kunden, deren Lieferzeit gegenüber der Rundenfrist GELOCKERT wurde (`spielraum_min`).

    Die Spalte `spielraum_min` (daten/kunden.csv) ist die einzige Angabe im Modell, die eine
    Zusage nach hinten öffnet. Sie steht für ein GESPRÄCH: „Mit diesem Kunden ist geredet, er
    nimmt die Lieferung bis zu N Minuten später an."

    WARUM ES DIESE LISTE GIBT (14.07.2026): Der Wert entsteht per Klick beim Umplanen – die App
    fragt nach jedem Auflösen, ob die neuen Lieferzeiten als Zusage übernommen werden sollen.
    Danach war er unsichtbar: Er sank in die Stammdaten und tauchte nirgends wieder auf. So
    trug ein knappes Drittel der Kunden eine Zusage über zusammen viele Stunden, mit der nie jemand
    gesprochen hatte – und der Plan hielt sie ein. Eine Zusage, die niemand mehr sieht, ist
    keine Zusage, sondern eine Annahme über einen Kunden.

    Rückgabe: [{kundennr, name, adresse, spielraum_min, runden:[…], zugesagt_bis:[…]}],
    absteigend nach Spielraum. Leer, wenn keine Zusage gelockert ist.
    """
    meta = sol.get("meta") or {}
    fristen = meta.get("runden_fristen_sek") or []
    je_kunde = {}
    for t in sol.get("touren", []):
        for s in t.get("stopps", []):
            if s.get("stop_typ") != "kunde":
                continue
            sp = int(s.get("spielraum_sek") or 0)
            if sp <= 0:
                continue
            # Der Schlüssel ist die KUNDENNUMMER, nicht der ref_key (der ist eine Zeilennummer
            # und verschiebt sich beim Import) und nicht der Name (er kommt doppelt vor).
            key = str(s.get("kundennr") or "").strip() or s.get("ref_key")
            e = je_kunde.setdefault(key, {
                "kundennr": s.get("kundennr") or "", "name": s.get("name") or "",
                "adresse": s.get("adresse") or "", "spielraum_min": sp // 60,
                "runden": [], "zugesagt_bis": [],
            })
            r = s.get("runde")
            if r is not None and r not in e["runden"]:
                e["runden"].append(int(r))
                frist = fristen[int(r) - 1] if 1 <= int(r) <= len(fristen) else None
                e["zugesagt_bis"].append(zusage_bis(s, meta))
                e.setdefault("rundenfrist", []).append(frist)
    for e in je_kunde.values():
        e["runden"].sort()
    return sorted(je_kunde.values(), key=lambda e: (-e["spielraum_min"], e["name"]))


def spaet_heim_grenze(sol, runde):
    """Bis wann muss ein Fahrer aus Runde `runde` zurück sein, um die NÄCHSTE Runde regulär
    zu beginnen? Wer später heimkommt, ist ein Spät-Heimkehrer (`tour.spaet_heim`, das rote
    Dreieck im Gantt).

        Grenze = Start der Folgerunde − Beladezeit   ·   letzte Runde: das Tagesende

    DIE EINE STELLE, an der diese Regel steht. Sie stand vorher nur im Solver (vrp.loese) –
    der Editor setzte das Flag NIE neu, und nach einer Umplanung zeigte der Gantt die Dreiecke
    des LETZTEN SOLVERLAUFS. Derselbe Fehlertyp wie das eingefrorene meta.schichtplan_befunde.

    Die zweite Hälfte der Regel ist die, die man beim Nachbauen verliert: Für die letzte Runde
    gibt es keine Folgerunde, dort zählt das Tagesende. (Im Referenzplan hängt daran kein
    einziges Dreieck – die Runde-4-Touren enden alle vor 16:30. Die Hälfte fehlt trotzdem
    schnell, und dann wird das Dreieck der letzten Runde entweder erfunden oder verschluckt.)

    „Folgerunde" heißt: In Runde r+1 wird tatsächlich gefahren. Räumt der Planer sie leer, muss
    niemand mehr für sie zurück sein. Rückgabe None = unbekannt (dann nichts behaupten).
    """
    meta = sol.get("meta") or {}
    starts = meta.get("runden_starts_sek") or []
    wechsel = int(meta.get("wechselzeit_sek") or 0)
    try:
        r = int(runde)
    except (TypeError, ValueError):
        return None
    gefahren = {int(t["runde"]) for t in (sol.get("touren") or []) if t.get("runde")}
    if (r + 1) in gefahren and 0 <= r < len(starts):
        return int(starts[r]) - wechsel          # starts[r] = Start der Runde r+1
    return tagesende_sek(sol)


def spaet_heim_neu(sol, touren=None) -> int:
    """`tour.spaet_heim` neu rechnen – nach JEDEM Eingriff, der eine Rückkehr verschiebt.

    `grep -c spaet_heim common/editor.py` war 0: Der Editor schrieb start_sek/ende_sek neu und
    ließ das Flag stehen. Der Gantt zeigte danach rote Dreiecke, die zum Plan von gestern
    gehörten – und, schlimmer, KEINES bei einem Fahrer, den die Umplanung gerade zum
    Spät-Heimkehrer gemacht hatte.

    Ist die Grenze unbekannt (alte tours.json ohne Rundenzeiten), bleibt das Flag UNANGETASTET:
    Was nicht gerechnet werden kann, wird weder behauptet noch gelöscht.

    ⚠ ZU SPÄT IST NUR, WER JEMANDEN AUFHÄLT – und das ist er selbst, in SEINER nächsten Tour.
    Diese Hälfte der Regel fehlte, und der Betriebsleiter hat sie gefunden (14.07.2026):

        „außerdem sind auch beide Routen nicht zu spät, weil ja keine weiteren Routen folgen."

    Er hatte recht: Drei der dreizehn roten Dreiecke standen über Fahrern, die danach GAR NICHTS
    mehr fuhren (Tour 9, 11, 13). Sie kommen nach dem nächsten Rundenstart heim – aber es gibt
    für sie keine nächste Runde, sie verzögern niemanden, sie kosten nichts. Die App warnte
    dreimal umsonst. Und wer einmal umsonst gewarnt wurde, glaubt der Liste beim vierten Mal
    nicht mehr.

    (Der Arbeitszeit-Deckel ist davon unberührt: Wer zu lange fährt, wird von
    `schichtplan_pruefen()` gemeldet – das ist eine andere Frage als „hält er die nächste Runde
    auf?".)

    Rückgabe: Zahl der Spät-Heimkehrer unter den geprüften Touren.
    """
    liste = touren if touren is not None else (sol.get("touren") or [])
    # Wer fährt nach dieser Runde überhaupt noch? Immer über die GANZE Lösung, auch wenn nur
    # einzelne Touren geprüft werden – sonst hinge das Ergebnis davon ab, wer gerade fragt.
    spaeter = {}
    for t in (sol.get("touren") or []):
        idx, r = t.get("fahrer_idx"), t.get("runde")
        if idx is None or not r:
            continue
        spaeter.setdefault(idx, set()).add(int(r))

    spaet = 0
    for t in liste:
        runde, ende = t.get("runde"), t.get("ende_sek")
        if not runde or ende is None:
            continue
        grenze = spaet_heim_grenze(sol, runde)
        if grenze is None:
            continue
        hat_folgetour = any(r > int(runde)
                            for r in spaeter.get(t.get("fahrer_idx"), ()))
        if hat_folgetour and int(ende) > int(grenze):
            t["spaet_heim"] = True
            spaet += 1
        else:
            # Kein `False` in die Datei schreiben: tours.json kennt das Feld nur, wenn es zutrifft
            # (so schreibt es der Solver). Ein aufgeräumtes Flag ist keins.
            t.pop("spaet_heim", None)
    return spaet


def spaet_heimkehrer(sol):
    """Wer kommt zu spät für den regulären nächsten Rundenstart – und was kostet ihn das?

    `tour.spaet_heim` setzt der Solver (vrp.loese), wenn
        ende_sek > Start der Folgerunde − Beladezeit.
    Der Fahrer fällt dann NICHT aus – er fährt die nächste Runde nur SPÄTER los und schafft
    dort weniger. Genau das ist der Preis des weichen Rückkehr-Modus, und genau den will der
    Betriebsleiter sehen, bevor er den Schalter stehen lässt.

    Der Verzug wird an der TATSÄCHLICHEN Folgetour desselben Fahrers gemessen, nicht
    hypothetisch: `folge_start − regulärer Start ihrer Runde`. Fährt er gar keine Folgerunde,
    kostet die späte Heimkehr in diesem Plan nichts außer seiner eigenen Zeit – das wird auch
    so gesagt, statt einen Verzug zu erfinden.
    """
    starts = (sol.get("meta") or {}).get("runden_starts_sek") or []
    wechsel = (sol.get("meta") or {}).get("wechselzeit_sek") or 0
    zeilen = tour_kennzahlen(sol)
    # Touren je Fahrer, nach Runde – daraus die jeweils nächste Tour desselben Menschen.
    nach_fahrer = {}
    for z in zeilen:
        if z["fahrer"]:
            nach_fahrer.setdefault(z["fahrer"], []).append(z)
    for liste in nach_fahrer.values():
        liste.sort(key=lambda z: (z["runde"] is None, z["runde"] or 0, z["start"]))

    befunde = []
    for z in zeilen:
        if not z["spaet_heim"]:
            continue
        eigene = nach_fahrer.get(z["fahrer"] or "", [])
        folge = None
        for k, f in enumerate(eigene):
            if f["tour_id"] == z["tour_id"] and k + 1 < len(eigene):
                folge = eigene[k + 1]
                break
        eintrag = {
            "tour_id": z["tour_id"], "runde": z["runde"], "fahrer": z["fahrer"],
            "farbe": z["farbe"], "ende": z["ende"], "kunden": z["kunden"],
            # Frühestens wieder abfahrbereit: Heimkehr + Beladezeit.
            "bereit": z["ende"] + wechsel,
            "folge_tour": None, "folge_runde": None, "folge_plan": None,
            "folge_start": None, "verzug": 0, "folge_kunden": None,
        }
        if folge is not None:
            r = folge["runde"]
            plan = starts[r - 1] if isinstance(r, int) and 1 <= r <= len(starts) else None
            eintrag.update({
                "folge_tour": folge["tour_id"], "folge_runde": r, "folge_plan": plan,
                "folge_start": folge["start"], "folge_kunden": folge["kunden"],
                "verzug": max(0, folge["start"] - plan) if plan is not None else 0,
            })
        # WAS ES IHN WIRKLICH KOSTET – drei verschiedene Dinge, die man nicht in einen Topf
        # werfen darf. Alle 17 Touren gleich rot zu melden wäre Alarm-Rauschen: 3 davon
        # kosten gar nichts, und wer einmal umsonst gewarnt wurde, glaubt der Liste nicht mehr.
        if eintrag["verzug"] > 0:
            eintrag["wirkung"] = "verzug"        # Folgetour startet nachweislich später
        elif folge is None:
            eintrag["wirkung"] = "ohne_folge"    # letzte Tour des Tages – kostet nur ihn selbst
        elif (eintrag["folge_runde"] or 0) > (z["runde"] or 0) + 1:
            eintrag["wirkung"] = "uebersprungen"  # er ist in der direkt nächsten Runde nicht dabei
        else:
            eintrag["wirkung"] = "ohne_folge"
        befunde.append(eintrag)
    befunde.sort(key=lambda e: (-e["verzug"], e["runde"] or 0, e["tour_id"] or 0))
    return befunde


def spaet_bilanz(sol):
    """Was der weiche Rückkehr-Modus den Plan INSGESAMT kostet – eine Zahl, die man
    gegen die Fahrerzahl halten kann.

    Genau dafür ist sie da: „14 Fahrer, wenn alle pünktlich im Hof sein müssen – oder
    12 Fahrer und dafür X Minuten Verzug in den Folgerunden." Das ist die Abwägung, die
    der Betriebsleiter treffen will."""
    befunde = spaet_heimkehrer(sol)
    mit_verzug = [e for e in befunde if e["wirkung"] == "verzug"]
    # SPÜRBAR = mindestens eine Minute. Der Solver rechnet in Sekunden, und ein Verzug von
    # 24 Sekunden ist keine Planungsaussage, sondern Rauschen. Ihn als „+1 min" aufzurunden
    # (und rot zu färben) würde die Liste unglaubwürdig machen – acht der zwölf Verzüge
    # liegen unter einer Minute. Gezählt wird beides, angezeigt getrennt.
    spuerbar = [e for e in mit_verzug if e["verzug"] >= 60]
    return {
        "gesamt": len(befunde),
        "mit_verzug": len(mit_verzug),
        "spuerbar": len(spuerbar),
        "unter_minute": len(mit_verzug) - len(spuerbar),
        "uebersprungen": sum(1 for e in befunde if e["wirkung"] == "uebersprungen"),
        "ohne_folge": sum(1 for e in befunde if e["wirkung"] == "ohne_folge"),
        "verzug_summe": sum(e["verzug"] for e in mit_verzug),
        "verzug_max": max((e["verzug"] for e in mit_verzug), default=0),
        "befunde": befunde,
    }


def annahmen(sol):
    """Womit dieser Plan gerechnet wurde – die Stellschrauben und was sie bewirken.

    Der Leiter liest Kilometer und Fahrerzahlen. Beide hängen an Werten, über die ER
    entscheidet: 45 Minuten von Runde 3 nach Runde 2 verschoben = ein Fahrer weniger und zwei
    zuvor unerreichbare Kunden erreichbar. Deshalb steht diese Liste GANZ OBEN in Auswertung
    und Bericht, nicht im Anhang – wer die Zahlen liest, soll wissen, woran sie hängen.

    SPRACHE: Kein Wort darüber, wie sicher ein Wert ist. Der Leiter ist der Einzige, der das
    beurteilen kann – ihm ein „ungeprüft“ hinzuschreiben, hilft ihm nicht. Was hilft, ist die
    FOLGE: „Jede Minute mehr kostet 4,8 Stunden am Tag.“ Das ist dieselbe Information, nur
    verwertbar. (Tom, 14.07.2026: alle Wörter entfernen, die auf einen Prototyp schließen
    lassen.)

    Rückgabe: Liste von {"was", "wert", "hinweis"}.
    """
    meta = sol.get("meta") or {}
    starts = meta.get("runden_starts_sek") or []
    fristen = meta.get("runden_fristen_sek") or []

    def _hhmm(s):
        return f"{int(s) // 3600:02d}:{(int(s) % 3600) // 60:02d}"

    liste = []
    if starts and fristen:
        paare = " · ".join(
            f"R{i}: {_hhmm(s)}→{_hhmm(f)}"
            for i, (s, f) in enumerate(zip(starts, fristen), 1))
        liste.append({
            "was": "Rundenzeiten (Abfahrt → Zusage beim Kunden)", "wert": paare,
            "hinweis": "Sie bestimmen, wie viel Zeit eine Runde hat und wer rechtzeitig "
                       "zurück ist – und damit die Fahrerzahl. Was eine Verschiebung bewirkt, "
                       "rechnet „Verbesserungen suchen“ für den aktuellen Datenstand aus."})
    modus = meta.get("rueckkehr_modus")
    if modus:
        erklaerung = {
            "rueckkehr": "Der Wagen muss zur Frist ZURÜCK IM HOF sein. Sicher für die "
                         "Folgerunde, kostet aber Reichweite – und damit Fahrer.",
            "weich": "Der Wagen darf spät heimkommen, es kostet ihn aber etwas. Er wägt "
                     "selbst ab. Wer spät heimkommt, startet die Folgerunde später.",
            "geliefert": "Nur die Zusage AM KUNDEN zählt; die Heimfahrt ist frei. Größte "
                         "Reichweite, aber die Folgerunde kann spät starten.",
        }.get(str(modus), "")
        # KEINE gemessenen Zahlen hier hineinschreiben.
        #
        # Hier stand einmal: „(gemessen: rueckkehr 14 · geliefert 13 · weich 12)". Diese Zahlen
        # stammten aus einem Probelauf mit 90 s Zeitlimit – der Plan daneben hatte eine andere
        # Fahrerzahl. Die Seite behauptete oben das eine und drei Zeilen tiefer das andere. Eine Zahl,
        # die zum Plan daneben nicht passt, entwertet die ganze Tabelle. Wer den Aufpreis wissen
        # will, drückt „⇄ Varianten vergleichen" – dann rechnet die App ihn für DIESE Daten aus.
        liste.append({
            "was": "Rückkehr-Modus", "wert": str(modus),
            "hinweis": erklaerung + " Was der Schalter in DIESEM Plan kostet, rechnet "
                       "„Varianten vergleichen“ aus."})
    if meta.get("prio_anteil") is not None:
        liste.append({
            "was": "Prio-Fenster",
            "wert": f"{float(meta['prio_anteil']) * 100:.0f} % des Rundenfensters",
            "hinweis": "Priorität wirkt als engeres Zeitfenster, nicht als Reihenfolge: Ein "
                       "Prio-Kunde muss im vorderen Teil seines Rundenfensters beliefert "
                       "sein. Eine feste Reihenfolge erzwänge eine Extraschleife zum weit "
                       "entfernten Premium-Kunden und verdrängte dafür andere Kunden aus "
                       "ihrem Fenster."})
    if meta.get("haltezeit_sek") is not None:
        # GERECHNET, nicht hingeschrieben. Hier stand: „…das sind gut zwei Drittel eines
        # Fahrers." 4,8 h von einem 10-Stunden-Tag sind aber 48 %, nicht 67 % – die Zeile
        # überzeichnete den Preis um 40 %. Und die Zahl der Belieferungen stand hart im Text, war bei
        # anderen Stammdaten schlicht falsch.
        n = belieferungen(sol)
        arbeit = arbeitszeit_sek(sol)
        stunden = n / 60.0
        anteil = (stunden * 3600) / arbeit if arbeit else 0
        liste.append({
            "was": "Haltezeit je Stopp",
            "wert": f"{int(meta['haltezeit_sek']) // 60} min",
            "hinweis": f"Sie fällt bei jeder Belieferung an und multipliziert sich mit deren "
                       f"Zahl: Bei {n} Belieferungen kostet jede Minute mehr {stunden:.1f} "
                       f"Stunden am Tag – rund {anteil:.0%} eines Fahrertages."})
    if meta.get("wechselzeit_sek") is not None:
        liste.append({
            "was": "Beladezeit zwischen zwei Runden",
            "wert": f"{int(meta['wechselzeit_sek']) // 60} min",
            "hinweis": "Zurück in die Zentrale, neu beladen, wieder los. Sie entscheidet mit, "
                       "ob ein Fahrer die nächste Runde noch rechtzeitig übernimmt."})
    if meta.get("arbeitszeit_sek") is not None:
        liste.append({
            "was": "Arbeitstag je Fahrer",
            "wert": hm_dauer(int(meta["arbeitszeit_sek"])),
            "hinweis": "Bezugsgröße jeder Auslastungszahl. Ein anderer Deckel ergibt eine "
                       "andere Fahrerzahl."})
    if meta.get("leerlauf_gewicht") is not None:
        liste.append({
            "was": "Gewicht einer Wartestunde",
            "wert": f"{float(meta['leerlauf_gewicht']):.2f}",
            "hinweis": "Wie schwer eine Stunde Warten gegenüber einer Stunde Fahren wiegt. "
                       "Bei 1,00 gleich schwer – der Solver gibt eine Tour dann dem Fahrer, "
                       "der gerade heimgekommen ist, statt dem, der seit Stunden steht."})
    return liste


def hm_dauer(sek):
    """Dauer als „H:MM h" (ohne Modulo 24 – Summen dürfen über 24 h gehen).
    Liegt hier, weil Dashboard und Report beide formatieren und die Formel sonst zweimal
    dastünde (`_dauer_hm(-5400)` = „-2:30 h" statt „-1:30 h" war genau so ein Fund)."""
    neg = sek < 0
    m = int(abs(sek)) // 60
    return ("-" if neg else "") + f"{m // 60}:{m % 60:02d} h"


def fahrer_bedarf(zeilen, arbeit_sek):
    """Wie viele Fahrer reichen, wenn einer mehrere Touren hintereinander fährt?

    untergrenze : ⌈ Σ Tourdauern ÷ Arbeitszeit ⌉ – theoretisch, ignoriert jede Reihenfolge.
    buendelung  : Behälter aus First-Fit-Decreasing – ein konkreter, machbarer Vorschlag.
    sync_touren : Touren mit fester Uhrzeit; sie lassen sich NICHT frei umhängen.

    Die ehrliche Zahl ist ``len(buendelung)``; ``untergrenze`` ist die optimistische.

    SEIT DEM RUNDEN-UMBAU (13.07.2026) IST DAS EINE SCHÄTZUNG VON GESTERN: Sie packt bloße
    Dauern in Behälter und ignoriert jede Uhrzeit. Im Runden-Modell steht die Fahrerzahl
    EXAKT in ``meta.fahrer_anzahl`` (→ ``fahrer_anzahl(sol)``). Die Funktion bleibt für alte
    tours.json und die GUI-Bündelung erhalten, wird in Dashboard und Report aber NICHT MEHR
    ANGEZEIGT, sobald ``meta.fahrer_anzahl`` da ist – zwei verschiedene Zahlen unter
    demselben Wort „Fahrer“ waren in diesem Projekt schon einmal irreführend.
    """
    dauern = [z["dauer"] for z in zeilen]
    summe = sum(dauern)
    untergrenze = math.ceil(summe / arbeit_sek) if arbeit_sek else len(zeilen)
    bins = bin_packing_ffd(dauern, arbeit_sek)
    return {
        "summe_dauer": summe,
        "untergrenze": untergrenze,
        "buendelung": bins,
        "fahrer_buendelung": len(bins),
        "sync_touren": [z["tour_id"] for z in zeilen if z["sync"]],
        "fahrzeuge_im_einsatz": len(zeilen),
    }
