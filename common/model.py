# common/model.py – Einheitliches Problem-Modell für Solver, Validierung, Orchestrator.
#
# Physische Punkte (Depot/Kunden/Sync) liegen in einer NxN-Matrix (Keys depot|c:<id>|s:<id>).
# Der Solver arbeitet mit ROUTING-KNOTEN – und ein Knoten ist NICHT ein Kunde, sondern
# EINE BELIEFERUNG:
#
#   Kunde mit bedarf = 3  →  DREI Knoten an derselben physischen Stelle (Runde 1, 2, 3).
#   Aus N Kunden werden mehr als N Knoten.
#
# Das ist der Kern des Runden-Modells. Mit nur EINEM Knoten je Kunde „erledigt" der Solver
# ihn in Runde 1 und die späteren Runden bleiben leer (in scripts/probe_multitrip.py
# nachgewiesen). Die Stammdaten bleiben trotzdem bei einer Zeile je Kunde – expandiert wird
# hier im Modell.
#
# KEINE Ladekapazität: Laut der Betrieb ist sie kein einschränkender Faktor. 'bedarf' am Kunden ist
# keine Menge, sondern die Häufigkeit (1…4). Was die Runden zusammenhält, ist nicht die
# Ladung, sondern die ZEIT – siehe common/vrp.py::loese_runden().
from dataclasses import dataclass, field
from typing import Optional

import config
from common import nodes as nk


@dataclass
class Node:
    key: str            # physischer Matrix-Key (depot | c:<id> | s:<id>)
    typ: str            # 'depot' | 'kunde' | 'sync_abgabe' | 'sync_annahme'
    name: str
    adresse: str
    lat: float
    lon: float
    # DIE STABILE IDENTITÄT eines Kunden (leer bei Depot/Sync).
    #
    # `key` ist c:<Zeilennummer> – die Datenbank wird bei JEDEM Import neu aufgebaut, und wer
    # die Kundentabelle sortiert, verschiebt damit jede einzelne ID. Der NAME taugt auch nicht:
    # Er kommt doppelt vor (gemessen: „MUSTER GMBH" steht zweimal in den Betriebsdaten).
    # Nur die Kundennummer übersteht Läufe und Umsortierungen.
    #
    # Ohne sie kann eine ausgehandelte Zusage („dieser Kunde nimmt die Lieferung eine Stunde
    # später an") beim FALSCHEN Kunden landen – und niemand würde es merken.
    kundennr: str = ""
    role: str = ""      # '', 'split1', 'split2', 'abgabe', 'annahme'
    prio: int = 2       # 1…3, steuert die Reihenfolge in der Tour (2 = normal)
    runde: int = 0      # 1…4 bei Kundenknoten (die wievielte Belieferung des Tages);
                        # 0 bei Depot und Sync-Knoten (sie gehören zu keiner Runde)
    routing_index: int = -1   # Position in Problem.nodes (= OR-Tools-Knotenindex)
    # Zeitbedingungen am Kunden (alle Sek. ab Mitternacht, None = keine Bedingung).
    # Sie gelten UNABHÄNGIG vom Zeitanker der Tour (siehe Problem.vehicles).
    zf_von: Optional[int] = None        # frühestens anliefern
    zf_bis: Optional[int] = None        # spätestens anliefern
    fix_ankunft: Optional[int] = None   # exakt zu dieser Uhrzeit anliefern
    # WIE VIEL SPÄTER als zugesagt darf dieser Kunde beliefert werden? (Sekunden, 0 = gar nicht)
    #
    # Die Zusage einer Runde gilt für ALLE Kunden gleich („Ihre Lieferung ist bis 09:00 da").
    # Sie ist damit die härteste Grenze des Modells – und für viele Kunden strenger, als sie
    # sein müsste: Wer nur EINMAL am Tag beliefert wird, trägt trotzdem die
    # 09:00-Zusage der ersten Runde, obwohl sie den ganzen Tag keine zweite Lieferung bekommen.
    #
    # WARUM RELATIV UND NICHT ABSOLUT („bis 12:00"): Ein Kunde mit bedarf 2 bekommt ZWEI
    # Lieferungen. Ein absolutes „bis 12:00" gälte für beide – er könnte sie um 11:59 und 12:00
    # bekommen. Der Spielraum verschiebt dagegen JEDE seiner Zusagen um denselben Betrag nach
    # hinten und lässt den Abstand zwischen ihnen unangetastet.
    spielraum: int = 0
    # Wie oft dieser Kunde heute beliefert wird (seine Zahlungsklasse). Der Knoten für Runde 1
    # muss wissen, dass noch eine zweite Lieferung folgt – sonst kann seine Zusage hinter die
    # der zweiten rutschen. Siehe `Problem.zusage_fenster()`.
    bedarf: int = 1


@dataclass
class SyncDef:
    menge: int          # nur noch Datenfeld aus der CSV – es wird nirgends mehr gerechnet
    abgabe: Node
    annahme: Node
    ziel: Node          # Zielkunde-Knoten (bekommt die übergebene Ware)


@dataclass
class Problem:
    depot: dict
    # [{'id','name','anker_typ','anker_zeit_sek','gesperrt'}]
    # anker_typ: '' (globaler TOUR_START) | 'abfahrt' | 'rueckkehr'
    #   'abfahrt'   → Depot-Abfahrt steht fest, alles Weitere wird vorwärts gerechnet.
    #   'rueckkehr' → Depot-Rückkehr steht fest (spätestens), der Solver fährt so spät
    #                 wie möglich los. Siehe vrp.solve().
    # Der Anker hängt am FAHRZEUG, nicht an der Tour: welche Tour ein Fahrzeug fährt,
    # entscheidet erst der Solver.
    vehicles: list
    nodes: list                         # list[Node], Index 0 = Depot
    keys: list                          # physische Matrix-Key-Reihenfolge
    key_index: dict                     # key -> Zeilen-/Spaltenindex in dur/dist
    dur: list                           # NxN Rohfahrzeiten (s), OHNE TIME_FACTOR
    dist: list                          # NxN Distanzen (m)
    split_pairs: list = field(default_factory=list)   # [(Node, Node)]
    sync_defs: list = field(default_factory=list)      # [SyncDef]
    haltezeit: int = 180
    max_tourdauer: int = 28800
    time_factor: float = 1.0
    tour_start: int = 28800
    fzg_fixkosten: int = 900
    warnings: list = field(default_factory=list)
    # --- Runden-Modell ---
    # Die Abfahrtszeiten der Runden (Sek. ab Mitternacht) und die Beladezeit zwischen zwei
    # Touren desselben Fahrers. Sie stehen im Problem und nicht nur in config, damit ein
    # Fixture sie setzen kann – sonst wären die Rundenzeiten in Tests nicht variierbar,
    # und genau ihr Verschieben ist laut Umbauplan der größte Hebel auf die Fahrerzahl.
    runden_starts: list = field(default_factory=lambda: list(config.RUNDEN_STARTS_SEK))
    # Bis wann muss der KUNDE seine Ware haben (nicht: wann der LKW zurück ist).
    runden_fristen: list = field(default_factory=lambda: list(config.RUNDEN_FRISTEN_SEK))
    wechselzeit: int = 900          # Beladezeit: zurück in die Zentrale, neu laden, wieder los
    arbeitszeit: int = 28800        # Arbeitstag EINES FAHRERS (nicht: Länge einer Tour)
    rueckkehr_modus: str = "weich"  # geliefert | rueckkehr | weich (siehe config.py)
    rueckkehr_strafe: int = 3       # Kosten je Sekunde Verspätung (nur bei "weich")
    prio_anteil: float = 0.6        # Prio 1 in den ersten 60 % des Fensters
    # Was eine Sekunde Warten zwischen zwei Touren kostet. Ohne das ist der Solver bei der
    # Fahrerwahl indifferent (alle schon eingeteilten Fahrer kosten 0) – siehe config.py.
    leerlauf_gewicht: float = 1.0

    # --- Matrix-Zugriff über physische Keys ---
    def travel_raw(self, key_a: str, key_b: str) -> int:
        return self.dur[self.key_index[key_a]][self.key_index[key_b]]

    def distance(self, key_a: str, key_b: str) -> int:
        return self.dist[self.key_index[key_a]][self.key_index[key_b]]

    def runden(self) -> list:
        """Die Runden, für die es überhaupt Belieferungen gibt (aufsteigend, 1-basiert)."""
        return sorted({n.runde for n in self.nodes if n.typ == "kunde" and n.runde})

    def knoten_der_runde(self, r: int) -> list:
        return [n for n in self.nodes if n.typ == "kunde" and n.runde == r]

    def start_der_runde(self, r: int) -> int:
        """Abfahrtszeit der Runde r (1-basiert). Fehlt sie, gilt der globale Tourstart."""
        i = r - 1
        if 0 <= i < len(self.runden_starts):
            return int(self.runden_starts[i])
        return self.tour_start

    def frist_der_runde(self, r: int) -> int:
        """Bis wann der KUNDE seine Ware haben muss – das Lieferzeit-Versprechen.

        NICHT: wann der LKW zurück im Depot ist. Das ist der Unterschied, der über die
        Reichweite entscheidet (und damit über die Fahrerzahl).
        """
        i = r - 1
        if 0 <= i < len(self.runden_fristen):
            return int(self.runden_fristen[i])
        # Kein Versprechen hinterlegt: Der Arbeitstag ist die einzige Grenze.
        return self.start_der_runde(1) + self.arbeitszeit

    def feierabend(self, erster_start: int) -> int:
        """Wann DIESER Fahrer Schluss machen muss – gerechnet ab SEINER ersten Abfahrt.

        Der Arbeitstag gehört dem Menschen, nicht dem Kalender: Wer um 06:00 losfährt, hat nach
        `arbeitszeit` Stunden Feierabend; wer erst um 15:00 einsteigt, entsprechend später.

        Vorher galt für JEDEN Fahrer `Start Runde 1 + Arbeitszeit`. Das war lautlos falsch:
        Es deckelte auch den Fahrer, der heute noch gar nicht gefahren ist, auf den Feierabend
        des Frühaufstehers. Wer den Tagesstart von 06:30 auf 06:00 zog, zog damit den Feierabend
        aller auf 16:00 – und die 16:30-Zusage der vierten Runde wurde für ALLE unerfüllbar,
        auch für einen ausgeruhten Fahrer, der um 15:00 hätte einsteigen können. Der Solver fand
        keine Lösung (INFEASIBLE, Exit 2), und niemand konnte sehen, warum.

        Mit dieser Rechnung ist die Runde 4 nicht mehr unmöglich – sie KOSTET einen Fahrer, der
        später anfängt. Das ist eine Entscheidung, die der Planer treffen kann. Vorher war es
        ein Fehlercode.
        """
        return int(erster_start) + int(self.arbeitszeit)

    def tagesende(self) -> int:
        """Feierabend eines Fahrers, der die erste Runde mitfährt (Start R1 + Arbeitszeit).

        Das ist der REGELFALL (im Betrieb fahren fast alle ab Runde 1) und die Bezugsgröße für die
        Zeitachse und die Vorprüfung. Es ist NICHT die harte Grenze des Modells – die rechnet
        `feierabend()` für jeden Fahrer einzeln, ab seiner eigenen ersten Abfahrt.
        """
        return self.feierabend(self.start_der_runde(1))

    def prio_frist(self, r: int, prio: int) -> int:
        """Bis wann ein Kunde dieser Prio in Runde r beliefert sein muss.

        der Betrieb will NICHT „Premium zuerst" (das zwänge Extraschleifen zu weit entfernten
        Premium-Kunden und kippte dafür andere aus dem Fenster). der Betrieb will: „Premium nicht als
        LETZTER." Ausgedrückt als engeres Zeitfenster – der Solver kennt Zeitfenster, und es
        kostet ihn fast nichts.
        """
        start, frist = self.start_der_runde(r), self.frist_der_runde(r)
        if prio > 1 or frist <= start:
            return frist
        return start + int((frist - start) * self.prio_anteil)

    def zusage_fenster(self, node) -> tuple:
        """Das Lieferzeit-Versprechen für DIESE Belieferung: (frühestens, spätestens).

        DIE EINE QUELLE. Der Solver setzt danach seine Zeitfenster (vrp._fenster delegiert
        hierher), die Zeit-Vorprüfung misst dagegen, und die Validierung prüft dagegen. Drei
        Kopien derselben Formel wären drei Wahrheiten – und die Rundenfrist hat schon einmal
        die ausgehandelte Zusage des Planers überstimmt und sie als Fehler gemeldet.

        Enthält die Prio („Premium nicht als LETZTER" = früheres Fensterende, NICHT „zuerst")
        und den SPIELRAUM – die einzige Stelle, an der sich eine Zusage nach HINTEN öffnet.
        `spielraum_min` (daten/kunden.csv) ist eine AUSGEHANDELTE Zusage: „Mit diesem Kunden
        ist gesprochen, er nimmt die Lieferung bis zu N Minuten später an." Alles andere im
        Modell kann ein Fenster nur enger machen.
        """
        r = node.runde
        von = self.start_der_runde(r)
        bis = self.prio_frist(r, node.prio)
        bis += max(0, int(getattr(node, "spielraum", 0) or 0))

        # DIE REIHENFOLGE DES TAGES – keine Zusage, sondern Physik.
        #
        # Wer zweimal beliefert wird, bekommt die erste Lieferung VOR der zweiten. Der Spielraum
        # ist die einzige Angabe, die ein Fenster nach HINTEN öffnet – und genau damit kann er
        # die erste Lieferung hinter die zweite schieben: Ein Kunde mit `bedarf` 2 und 95 min
        # Spielraum hätte in Runde 1 bis 10:50 Zeit, obwohl seine zweite Lieferung ab 09:30
        # unterwegs ist. Gemessen (14.07.2026): MUSTER GMBH, Runde 1 um 10:02, Runde 2 um 09:28.
        # Kein Befund, kein Absturz, ein Plan, den kein Fahrer fahren kann.
        #
        # Die Grenze ist der START der Folgerunde: früher kann die zweite Lieferung nicht
        # kommen, später darf die erste nicht liegen. Über diese Grenze kommt KEIN Spielraum.
        #
        # `kennzahlen.harte_grenzen()` kennt diese Regel – aber sie wird nur vom ROUTEN-EDITOR
        # gerufen. Der Solver hat sie nie gesehen: Er durfte eine Überholung bauen, und die
        # gesamte Prüfkette meldete „✔ fahrbar", null Befunde. Hier ist die Regel dort, wo der
        # Plan ENTSTEHT – und sie ist eine Bedingung am EIGENEN Knoten, also für OR-Tools
        # sichtbar (die Kernregel: alles, was zwei Fahrzeuge verknüpft, ist es nicht).
        bedarf = int(getattr(node, "bedarf", 1) or 1)
        if r and bedarf > r:
            bis = min(bis, self.start_der_runde(r + 1))

        # Ein Zeitfenster am Kunden schlägt das Rundenfenster (echte Kundenzusage aus der CSV).
        if node.zf_von is not None:
            von = max(von, int(node.zf_von))
        if node.zf_bis is not None:
            bis = min(bis, int(node.zf_bis))
        return von, bis


def _zeitfelder(c: dict, key: str, warnings: list) -> dict:
    """Liest zeitfenster_von/bis und fix_ankunft eines Kunden (Sek. ab Mitternacht oder
    'HH:MM'). Unlesbare oder widersprüchliche Angaben werden verworfen und gemeldet –
    ein Tippfehler in einer Zelle darf keinen 7-Minuten-Lauf ins Leere laufen lassen."""
    von = nk.hhmm_sek(c.get("zeitfenster_von"))
    bis = nk.hhmm_sek(c.get("zeitfenster_bis"))
    fix = nk.hhmm_sek(c.get("fix_ankunft"))

    for feld, roh, wert in (("zeitfenster_von", c.get("zeitfenster_von"), von),
                            ("zeitfenster_bis", c.get("zeitfenster_bis"), bis),
                            ("fix_ankunft", c.get("fix_ankunft"), fix)):
        if wert is None and str(roh or "").strip():
            warnings.append(f"Kunde {key}: {feld}={roh!r} ist keine Uhrzeit (HH:MM) – ignoriert")

    if von is not None and bis is not None and von > bis:
        warnings.append(
            f"Kunde {key}: Zeitfenster {nk.hhmm(von)}–{nk.hhmm(bis)} endet vor seinem Beginn "
            f"– Fenster ignoriert")
        von = bis = None

    if fix is not None:
        # Eine feste Uhrzeit ist das engere Constraint. Ein Fenster daneben, das sie nicht
        # enthält, ist ein Widerspruch – dann gilt die feste Uhrzeit, das Fenster fliegt raus.
        if (von is not None and fix < von) or (bis is not None and fix > bis):
            warnings.append(
                f"Kunde {key}: feste Ankunft {nk.hhmm(fix)} liegt außerhalb des Zeitfensters "
                f"{nk.hhmm(von) if von is not None else '–'}–"
                f"{nk.hhmm(bis) if bis is not None else '–'} – Fenster ignoriert, feste Zeit gilt")
            von = bis = None

    return {"zf_von": von, "zf_bis": bis, "fix_ankunft": fix,
            "spielraum": _spielraum(c, key, warnings)}


def _spielraum(c: dict, key: str, warnings: list) -> int:
    """`spielraum_min` aus der Kundentabelle: WIE VIEL SPÄTER als zugesagt darf er beliefert
    werden? Leer oder 0 = gar nicht (die Zusage der Runde gilt hart).

    Das ist die Spalte, in die eine ausgehandelte Zusage zurückfließt: Wer beim Umplanen
    entscheidet „diese 28 Kunden dürfen eine Stunde später beliefert werden", und mit ihnen
    gesprochen hat, trägt es hier ein. Erst dann rechnet der Solver von sich aus damit – und
    erst dann meldet die App den Plan nicht mehr als gebrochene Zusage. Ohne diese Spalte
    bliebe die Entscheidung eine Nebenwirkung eines von Hand umgestellten Plans, die jeder
    Neulauf wieder wegwirft.
    """
    roh = c.get("spielraum_min")
    if roh is None or str(roh).strip() == "":
        return 0
    try:
        m = int(float(str(roh).replace(",", ".").strip()))
    except (TypeError, ValueError):
        warnings.append(f"Kunde {key}: spielraum_min={roh!r} ist keine Zahl – 0 angenommen")
        return 0
    if m < 0:
        warnings.append(f"Kunde {key}: spielraum_min={m} ist negativ – 0 angenommen")
        return 0
    return m * 60


def _bedarf(c: dict, key: str, warnings: list) -> int:
    """Wie oft der Kunde pro Tag beliefert wird (1…MAX_RUNDEN). KEINE Menge.

    Diese Zahl entscheidet, wie viele Knoten der Kunde bekommt – ein Fehler hier ist teuer:
    Bei 0 entstünde GAR KEIN Knoten. Der Kunde verschwände lautlos aus der Planung und stünde
    nicht einmal unter „nicht zugeordnet" (er war nie einer). Genau der Fehlertyp, der in
    diesem Projekt schon einmal zugeschlagen hat („Kunde ohne Koordinaten verschwindet
    lautlos"). Deshalb: niemals still, immer mindestens 1, immer mit Warnung.
    """
    roh = c.get("bedarf")
    try:
        b = int(float(str(roh).replace(",", ".")))
    except (TypeError, ValueError):
        warnings.append(f"Kunde {key}: bedarf={roh!r} ist keine Zahl – 1 Belieferung angenommen")
        return 1
    if b < 1:
        warnings.append(f"Kunde {key}: bedarf={b} – ein Kunde wird mindestens einmal beliefert, "
                        f"1 angenommen")
        return 1
    grenze = int(getattr(config, "MAX_RUNDEN", 4))
    if b > grenze:
        warnings.append(f"Kunde {key}: bedarf={b} über MAX_RUNDEN={grenze} – auf {grenze} "
                        f"begrenzt (es gibt nicht mehr Runden als Rundenstarts)")
        return grenze
    return b


def _prio(c: dict, key: str, warnings: list) -> int:
    """Prio 1…3 des Kunden. Sie sagt: „Dieser Kunde darf nicht als Letzter drankommen."

    WOHER SIE KOMMT, ist eine ANNAHME und muss vom Betrieb bestätigt werden (config.PRIO_QUELLE):

      'bedarf'  (Default) – der Betrieb sagt: „Wer mehr zahlt, steht weiter vorn." Die Zahlungsklasse
                IST der bedarf. Also: bedarf 4 oder 3 → Prio 1, bedarf 2 → Prio 2, sonst 3.
                Die Spalte `prio` in kunden.csv steht heute überall auf 2 und wäre wirkungslos –
                ohne diese Ableitung sähe man von der ganzen Funktion nichts.
      'spalte'  – die Spalte `prio` gilt, so wie sie dasteht.
      'aus'     – alle gleich, die Prio hat keine Wirkung.
    """
    quelle = getattr(config, "PRIO_QUELLE", "bedarf")
    if quelle == "aus":
        return 2
    if quelle == "bedarf":
        b = _bedarf(c, key, [])          # Warnungen hat _bedarf schon einmal gemeldet
        return 1 if b >= 3 else (2 if b == 2 else 3)

    roh = c.get("prio")
    if roh is None or str(roh).strip() == "":
        return 2
    try:
        p = int(roh)
    except (TypeError, ValueError):
        warnings.append(f"Kunde {key}: prio={roh!r} ist keine Zahl – 2 angenommen")
        return 2
    if not 1 <= p <= 3:
        warnings.append(f"Kunde {key}: prio={p} liegt außerhalb 1…3 – 2 angenommen")
        return 2
    return p


def _fahrzeug(v: dict, warnings: list) -> dict:
    """Fahrzeug-Dict inkl. Zeitanker. Ein unbrauchbarer Anker wird verworfen (Tour läuft dann
    mit dem globalen TOUR_START) – niemals still, immer mit Warnung."""
    typ = str(v.get("anker_typ") or "").strip().lower()
    zeit = nk.hhmm_sek(v.get("anker_zeit") if v.get("anker_zeit") is not None
                       else v.get("anker_zeit_sek"))
    if typ and typ not in ("abfahrt", "rueckkehr"):
        warnings.append(f"Fahrzeug {v.get('name')}: Anker-Typ {typ!r} unbekannt – ignoriert")
        typ = ""
    if typ and zeit is None:
        warnings.append(
            f"Fahrzeug {v.get('name')}: Anker '{typ}' ohne gültige Uhrzeit – ignoriert")
        typ = ""
    if not typ:
        zeit = None
    return {
        "id": v["id"], "name": v["name"],
        "anker_typ": typ, "anker_zeit_sek": zeit,
        "gesperrt": bool(v.get("gesperrt", False)),
    }


def _cfg_from_meta(meta: dict) -> dict:
    """Zeit-/Haltezeit-Parameter: Fixture-Meta hat Vorrang, sonst config.py."""
    return {
        "haltezeit": int(meta.get("haltezeit_sek", config.HALTEZEIT_SEK)),
        "max_tourdauer": int(meta.get("max_tourdauer_sek", config.MAX_TOURDAUER_SEK)),
        "tour_start": int(meta.get("tour_start_sek", config.tour_start_sek())),
        "time_factor": config.TIME_FACTOR,
        "fzg_fixkosten": config.FZG_FIXKOSTEN,
        "runden_starts": [int(x) for x in
                          meta.get("runden_starts_sek", config.RUNDEN_STARTS_SEK)],
        "runden_fristen": [int(x) for x in
                           meta.get("runden_fristen_sek", config.RUNDEN_FRISTEN_SEK)],
        "wechselzeit": int(meta.get("wechselzeit_sek", config.WECHSELZEIT_SEK)),
        "arbeitszeit": int(meta.get("arbeitszeit_sek", config.ARBEITSZEIT_SEK)),
        "rueckkehr_modus": str(meta.get("rueckkehr_modus", config.RUECKKEHR_MODUS)),
        "rueckkehr_strafe": int(meta.get("rueckkehr_strafe", config.RUECKKEHR_STRAFE)),
        "prio_anteil": float(meta.get("prio_anteil", config.PRIO_ANTEIL)),
        "leerlauf_gewicht": float(meta.get("leerlauf_gewicht", config.LEERLAUF_GEWICHT)),
    }


def load_from_matrix(m: dict, enable_split: bool, enable_sync: bool) -> Problem:
    """Baut ein Problem aus dem mini_matrix.json-Format (Fixture-Vertrag).

    enable_split / enable_sync steuern die Ausbaustufen:
      - False/False  → Stufe 1 (Grundoptimierung, WP4)
      - True/True    → Stufe 2+3 (Split & Sync, WP5)
    """
    cfg = _cfg_from_meta(m.get("meta", {}))
    keys = list(m["nodes"])
    key_index = {k: i for i, k in enumerate(keys)}
    cust_by_key = {c["key"]: c for c in m["customers"]}
    sync_by_key = {s["key"]: s for s in m.get("sync_points", [])}
    szen = m.get("szenarien", {}) or {}
    split_szen = {s["kunde_key"]: s for s in szen.get("split", [])} if enable_split else {}
    sync_szen = list(szen.get("sync", [])) if enable_sync else []

    depot = m["depot"]
    nodes: list = [Node(key=depot["key"], typ="depot", name=depot["name"],
                        adresse=depot.get("adresse", ""), lat=depot["lat"], lon=depot["lon"])]
    split_pairs: list = []
    warnings: list = []

    # --- Kundenknoten (Split-Kunden → zwei Teilknoten) ---
    node_for_customer: dict = {}   # c:<key> -> (Node | (Node,Node) bei Split)
    for c in m["customers"]:
        key = c["key"]
        adr = c.get("adresse", "")
        # Zeitbedingungen des Kunden. Sie hängen am ORT – bei einem Split-Kunden müssen
        # deshalb BEIDE Teilknoten sie tragen. Nur einen zu binden hieße: die zweite
        # Anfahrt darf das Zeitfenster reißen.
        zeiten = _zeitfelder(c, key, warnings)
        prio = _prio(c, key, warnings)
        if key in split_szen:
            # Ohne Ladekapazität gibt es keine Teilmengen mehr: Ein Split-Kunde ist schlicht
            # ein Kunde, der von ZWEI Fahrzeugen angefahren werden muss → zwei identische
            # Knoten. (Die Mengenarithmetik teil1/teil2 wäre ab jetzt per Definition ein Bug.)
            n1 = Node(key, "kunde", c["name"], adr, c["lat"], c["lon"], role="split1",
                      prio=prio, runde=1, kundennr=str(c.get("kundennr") or ""), **zeiten)
            n2 = Node(key, "kunde", c["name"], adr, c["lat"], c["lon"], role="split2",
                      prio=prio, runde=1, kundennr=str(c.get("kundennr") or ""), **zeiten)
            nodes += [n1, n2]
            split_pairs.append((n1, n2))
            node_for_customer[key] = (n1, n2)
        else:
            # DIE EXPANSION. Ein Kunde mit bedarf = 3 wird zu DREI Knoten – je einer für
            # Runde 1, 2 und 3. Sie sitzen an derselben physischen Stelle (gleicher Key,
            # gleiche Matrixzeile) und tragen dieselben Zeitbedingungen; verschieden ist
            # nur, in welcher Runde sie gefahren werden.
            #
            # Runde k beliefert alle Kunden mit bedarf >= k – das ist keine Regel, die
            # irgendwo geprüft wird, sondern schlicht die Folge dieser Schleife.
            bedarf = _bedarf(c, key, warnings)
            for r in range(1, bedarf + 1):
                n = Node(key, "kunde", c["name"], adr, c["lat"], c["lon"], prio=prio,
                         runde=r, kundennr=str(c.get("kundennr") or ""),
                         # WIE OFT dieser Kunde heute beliefert wird. Der Knoten muss es
                         # wissen, sonst kann `zusage_fenster()` nicht verhindern, dass seine
                         # ERSTE Lieferung hinter seine ZWEITE rutscht (siehe dort).
                         bedarf=bedarf, **zeiten)
                nodes.append(n)
                # Der Sync-Zielkunde hängt an der ERSTEN Belieferung (die Übergabe kann sich
                # nur auf eine beziehen). Sync ist zurzeit ohnehin ungenutzt.
                node_for_customer.setdefault(key, n)

    # --- Sync-Knoten (Abgabe/Annahme) + Kopplung an Zielkunde ---
    sync_defs: list = []
    for sd in sync_szen:
        skey = sd["sync_key"]
        sp = sync_by_key[skey]
        menge = int(sd["menge"])
        ziel_key = sd["ziel_kunde_key"]
        ziel_node = node_for_customer.get(ziel_key)
        if ziel_node is None:
            # Zielkunde fehlt im Modell (z. B. Off-Map ausgeschlossen, siehe
            # dbmodel.build_matrix_dict). Ohne Zielkunde ist die Übergabe sinnlos –
            # Sync-Punkt sauber überspringen statt mit AttributeError abzustürzen.
            warnings.append(
                f"Sync {skey}: Zielkunde {ziel_key} nicht im Modell (Off-Map ausgeschlossen "
                f"oder nicht geocodiert) – Sync-Punkt wird übersprungen")
            continue
        if isinstance(ziel_node, tuple):
            warnings.append(f"Sync {skey}: Zielkunde {ziel_key} ist Split – nehme Teil 1 als Ziel")
            ziel_node = ziel_node[0]
        # Die Übergabe ist ab jetzt rein strukturell (zwei Fahrzeuge + Zeitpräzedenz +
        # Pickup&Delivery). Eine Menge wird nicht mehr mitgeführt oder abgeglichen.
        abgabe = Node(skey, "sync_abgabe", sp["name"], f'{sp["name"]} (Abgabe)',
                      sp["lat"], sp["lon"], role="abgabe")
        annahme = Node(skey, "sync_annahme", sp["name"], f'{sp["name"]} (Annahme)',
                       sp["lat"], sp["lon"], role="annahme")
        nodes += [abgabe, annahme]
        sync_defs.append(SyncDef(menge=menge, abgabe=abgabe, annahme=annahme, ziel=ziel_node))

    for i, n in enumerate(nodes):
        n.routing_index = i

    return Problem(
        depot=depot, vehicles=[_fahrzeug(v, warnings) for v in m["vehicles"]],
        nodes=nodes, keys=keys,
        key_index=key_index, dur=m["durations_sek"], dist=m["distanzen_m"],
        split_pairs=split_pairs, sync_defs=sync_defs, warnings=warnings, **cfg,
    )
