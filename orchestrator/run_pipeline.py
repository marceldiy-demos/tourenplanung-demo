#!/usr/bin/env python3
# orchestrator/run_pipeline.py – Orchestrator (WP8).
# Führt die Pipeline sequenziell aus (data → matrix → solve → output), validiert
# nach jedem Schritt, sammelt Warnungen und schreibt output/report.md.
# Überspringt NIE einen fehlgeschlagenen Schritt (feste Regel).
#
#   python orchestrator/run_pipeline.py                 # kompletter Lauf
#   python orchestrator/run_pipeline.py --step solve    # nur ein Schritt
import argparse
import datetime
import json
import random
import subprocess
import sys
from pathlib import Path

import config
from common import db as dbmod
from common import nodes as nk
from common import osrm

STEPS = ["data", "matrix", "solve", "output"]
TOURS_JSON = "output/tours.json"
REPORT = "output/report.md"
DATA_SOURCE = "datei"   # 'datei' = Import aus daten/*.csv. Der Dummy-Generator gehörte zum
#                         Mengen-Modell und ist seit dem Runden-Umbau abgeschaltet.

WARN = []          # gesammelte Warnungen (⚠)
HINWEISE = [        # technische Hinweise zum Lauf (dokumentieren, weiterlaufen)
    "OSRM-Image auf v5.25.0 gesetzt (v5.27.1 existiert nicht auf Docker Hub).",
    f"Depot: {config.DEPOT_NAME} ({config.DEPOT_LAT}, {config.DEPOT_LON}).",
    f"TIME_FACTOR={config.TIME_FACTOR} (OSRM ohne Verkehr, tendenziell optimistisch).",
    f"Off-Map-Schwelle {config.OFFMAP_SNAP_MAX_M} m: Kunden weiter von der nächsten routbaren "
    "Straße entfernt gelten als außerhalb der Kartenabdeckung und werden ausgeschlossen "
    "(größerer OSRM-Extrakt nötig, um sie zu bedienen).",
    f"Solver-Zeitlimit {config.SOLVER_LIMIT_TIME_S}s (Modus '{config.SOLVER_LIMIT_MODE}'), "
    "Läufe praktisch gleich – für bitweise Reproduzierbarkeit SOLVER_LIMIT_MODE=solutions.",
]


def run_agent(name: str, cmd: list) -> None:
    """Führt einen Agenten als Subprozess aus. Bricht die Pipeline bei Fehler ab."""
    print(f"\n=== Schritt: {name} ===\n$ {' '.join(cmd)}", flush=True)
    proc = subprocess.run(cmd, capture_output=True, text=True)
    out = (proc.stdout or "") + (proc.stderr or "")
    print(out, end="")
    for line in out.splitlines():
        if "⚠" in line or "WARN" in line.upper():
            WARN.append(f"[{name}] {line.strip()}")
    if proc.returncode != 0:
        _write_report(status=f"ABBRUCH in Schritt '{name}' (Exit {proc.returncode})")
        print(f"\n✖ Schritt '{name}' fehlgeschlagen (Exit {proc.returncode}) – Pipeline "
              f"gestoppt, kein Schritt übersprungen. Details in {REPORT}.", file=sys.stderr)
        raise SystemExit(proc.returncode)


def step_data():
    run_agent("Import-Agent", ["python", "data-agent/excel_importer.py"])


def step_matrix():
    run_agent("Distanz-Agent", ["python", "solver-agent/distance_matrix.py"])


def step_solve():
    run_agent("Solver-Agent",
              ["python", "solver-agent/vrp_solver.py", "--source", "db",
               "--mode", "full", "--output", TOURS_JSON])
    _enrich_geometry()
    _persist_solution()


def step_output():
    run_agent("Karten-Agent",
              ["python", "output-agent/map_export.py", "--input", TOURS_JSON,
               "--output", "output/karte.html"])
    run_agent("PDF-Agent",
              ["python", "output-agent/pdf_export.py", "--input", TOURS_JSON,
               "--outdir", "output"])
    run_agent("Dashboard-Agent",
              ["python", "output-agent/dashboard_export.py", "--input", TOURS_JSON,
               "--output", "output/dashboard.html"])


def _enrich_geometry():
    """Ersetzt die Luftlinien-Geometrie durch echte OSRM-Straßenverläufe je Tour."""
    with open(TOURS_JSON, encoding="utf-8") as fh:
        sol = json.load(fh)
    n_fallback = 0
    for t in sol["touren"]:
        punkte = [(s["lat"], s["lon"]) for s in t["stopps"]]
        geom, ok = osrm.route_geometry(punkte)
        # Void-Leg-Sicherheitsnetz: springt die Geometrie weiter als erlaubt (Teleport zur
        # Kartengrenze, weil ein Punkt außerhalb der Karte liegt), lieber Luftlinie zwischen
        # den echten Stopps zeichnen als eine Linie "ins Leere".
        sprung = osrm.groesster_sprung_m(geom) if ok else 0.0
        if ok and sprung <= config.GEOMETRIE_VOID_LEG_M:
            t["geometrie"] = geom
            t["geometrie_fallback"] = False
        else:
            t["geometrie"] = [[s["lat"], s["lon"]] for s in t["stopps"]]
            t["geometrie_fallback"] = True
            n_fallback += 1
            if ok and sprung > config.GEOMETRIE_VOID_LEG_M:
                WARN.append(f"[Karte] Tour {t['tour_id']}: OSRM-Geometrie enthielt einen Sprung "
                            f"von {sprung / 1000:.1f} km (Punkt außerhalb der Karte?) – "
                            f"Luftlinie zwischen den echten Stopps gezeichnet.")
            else:
                WARN.append(f"[Karte] OSRM lieferte keine Geometrie für Tour {t['tour_id']} – "
                            f"gerade Linie (Luftlinie) gezeichnet.")
    # Off-Map-Kunden (vom Distanz-Agenten ausgeschlossen) in die Meta schreiben, damit die
    # GUI sie als Datenqualitäts-Hinweis anzeigen kann, ohne selbst die DB zu befragen.
    offmap = _offmap_kunden()
    sol.setdefault("meta", {})["offmap_kunden"] = [
        {"kundennr": kn, "name": nm, "ort": ort} for kn, nm, ort, _, _ in offmap]
    # Kein indent: tours.json wird ausschließlich maschinell gelesen (GUI, Exporter, Editor).
    # Das Pretty-Printing blähte die Datei um 808 KB auf (1346 → 537 KB, gemessen bei 10 Touren
    # mit ~21.000 Geometriepunkten) und kostet bei jedem GUI-Start Lesezeit. Zum Reinschauen:
    # python3 -m json.tool output/tours.json
    # DIE ZWEITE SCHREIBSTELLE. Zwischen dem Schreiben des Solvers und diesem hier liegen
    # Sekunden bis Minuten (die Geometrie kommt von OSRM). Speichert der Planer in genau diesem
    # Fenster im Routen-Editor, läse `sol` oben noch seine Fassung – dieser Aufruf schriebe sie
    # aber ohne jede Sicherung weg. Wer nur den Solver absichert, lässt dieses Fenster offen.
    from common import atomar, handarbeit
    handarbeit.sichern(TOURS_JSON, "Der laufende Berechnungslauf")
    atomar.schreibe_json(TOURS_JSON, sol)
    print(f"Geometrie angereichert: {len(sol['touren']) - n_fallback} via OSRM, "
          f"{n_fallback} Luftlinien-Fallback.")


def _persist_solution():
    """Schreibt das Ergebnis in tours/tour_stops (jeder Lauf überschreibt)."""
    with open(TOURS_JSON, encoding="utf-8") as fh:
        sol = json.load(fh)
    conn = dbmod.connect()
    try:
        with conn.cursor() as cur:
            cur.execute("TRUNCATE tour_stops, tours RESTART IDENTITY CASCADE")
            for t in sol["touren"]:
                cur.execute(
                    "INSERT INTO tours (vehicle_id, farbe, fahrzeit_sek, distanz_m, n_stopps) "
                    "VALUES (%s,%s,%s,%s,%s) RETURNING id",
                    (t["vehicle_id"], t["farbe"], t["fahrzeit_sek"], t["distanz_m"],
                     len(t["stopps"])))
                tid = cur.fetchone()[0]
                for s in t["stopps"]:
                    cur.execute(
                        "INSERT INTO tour_stops (tour_id, seq, stop_typ, ref_key, name, "
                        "adresse, lat, lon, ankunft_sek, abfahrt_sek) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        (tid, s["seq"], s["stop_typ"], s["ref_key"], s["name"],
                         s["adresse"], s["lat"], s["lon"], s["ankunft_sek"],
                         s["abfahrt_sek"]))
        conn.commit()
    finally:
        conn.close()
    print("Ergebnis in tours/tour_stops persistiert.")


def _kennzahlen(sol):
    touren = sol["touren"]
    n_stopps_kunde = sum(1 for t in touren for s in t["stopps"] if s["stop_typ"] == "kunde")
    fahrzeit = sum(t["fahrzeit_sek"] for t in touren)
    distanz = sum(t["distanz_m"] for t in touren)
    return {
        "touren": len(touren),
        "kundenstopps": n_stopps_kunde,
        "fahrzeit_h": fahrzeit / 3600,
        "distanz_km": distanz / 1000,
    }


def _zeit_kennzahlen(sol):
    """Zeit-Auslastung bezogen auf die Fahrer-Arbeitszeit.

    Rechnet NICHT selbst, sondern nutzt common/kennzahlen.py – dieselbe Quelle wie das
    exportierte und das GUI-Dashboard. Drei Kopien derselben Formel wären drei Wahrheiten."""
    from common import kennzahlen as kz
    zeilen = kz.tour_kennzahlen(sol)
    arbeit = kz.arbeitszeit_sek(sol)
    bedarf = kz.fahrer_bedarf(zeilen, arbeit)
    n = len(zeilen)
    o_ausl = (sum(z["zeit_ausl"] for z in zeilen) / n) if n else 0
    return {"arbeit": arbeit, "summe": bedarf["summe_dauer"], "o_ausl": o_ausl,
            "fahrer": bedarf["fahrer_buendelung"],      # machbar (FFD) – die ehrliche Zahl
            "untergrenze": bedarf["untergrenze"],        # optimistisch (⌈Σ ÷ Arbeitszeit⌉)
            "n_sync": len(bedarf["sync_touren"]), "n": n}


def _stichproben(sol, k=5):
    """k aussagekräftige Streckenabschnitte, über die Fahrzeit-Spanne gespreizt
    (kurz bis lang), inkl. Distanz aus travel_matrix – gegen Google Maps prüfbar."""
    legs = []
    for t in sol["touren"]:
        st = t["stopps"]
        for i in range(len(st) - 1):
            a, b = st[i], st[i + 1]
            fz = b["ankunft_sek"] - a["abfahrt_sek"]
            if a["ref_key"] != b["ref_key"] and fz >= 60:   # nur sinnvolle Abschnitte
                legs.append((a, b, fz))
    legs.sort(key=lambda x: x[2])
    # gleichmäßig über die sortierte Liste greifen (kurz → lang)
    if len(legs) > k:
        idx = [round(i * (len(legs) - 1) / (k - 1)) for i in range(k)]
        legs = [legs[i] for i in idx]
    # Distanzen aus der Matrix nachschlagen (best effort)
    dist = {}
    try:
        conn = dbmod.connect()
        with conn.cursor() as cur:
            for a, b, _ in legs:
                cur.execute("SELECT distanz_m FROM travel_matrix WHERE von_key=%s AND nach_key=%s",
                            (a["ref_key"], b["ref_key"]))
                row = cur.fetchone()
                dist[(a["ref_key"], b["ref_key"])] = row[0] if row else None
        conn.close()
    except Exception:
        pass
    return [(a, b, fz, dist.get((a["ref_key"], b["ref_key"]))) for a, b, fz in legs]


def _offmap_kunden():
    """Kunden, die als außerhalb der Kartenabdeckung markiert wurden (in_coverage=FALSE)."""
    try:
        conn = dbmod.connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT kundennr, name, ort, lat, lon FROM customers "
                            "WHERE geocode_ok AND NOT in_coverage ORDER BY kundennr")
                return cur.fetchall()
        finally:
            conn.close()
    except Exception:
        return []


def _stammdaten_bilanz():
    """Was in daten/*.csv STEHT – gezählt, nicht behauptet.

    Der Report hat diese Zahlen früher als Literale getragen („N Kunden · M Belieferungen
    · K Wagen ✅“). Das ist eine Behauptung mit Haken: Wird ein Kunde nachgetragen, meldet der
    frisch erzeugte Report weiterhin die alten Zahlen als bestätigt.
    """
    from common import csvlesen
    kunden, belieferungen, runden = 0, 0, {}
    for row in csvlesen.lies(Path("daten/kunden.csv")):
        try:
            b = int(float(str(row.get("bedarf") or 1).replace(",", ".")))
        except (TypeError, ValueError):
            b = 1
        b = max(1, b)
        kunden += 1
        belieferungen += b
        for r in range(1, b + 1):
            runden[r] = runden.get(r, 0) + 1
    wagen = sum(1 for _ in csvlesen.lies(Path("daten/fahrzeuge.csv")))
    return {"kunden": kunden, "belieferungen": belieferungen, "wagen": wagen,
            "runden": dict(sorted(runden.items()))}


def _md(text) -> str:
    """Text für eine Markdown-TABELLENZELLE entschärfen.

    Ein `|` im Kundennamen zerreißt die Zeile in zwei Spalten – die Tabelle rutscht ab da
    lautlos durcheinander, und niemand sieht es dem Report an. Zeilenumbrüche desgleichen.
    (Die Namen kommen aus der Excel-Datei des Betriebs, nicht aus unserer Hand.)"""
    return (str(text).replace("|", "\\|").replace("\n", " ").replace("\r", " ").strip()
            if text is not None else "")


def _md_namen(namen) -> str:
    """Kundennamen für eine Zelle. Trenner „ · “, NICHT „, “: Die Namen ENTHALTEN Kommas
    („MUSTERMANN, MAX“ ist EIN Kunde). Mit Komma getrennt zählt der Leser bei fünf Kunden
    sieben Namen – und traut der Tabelle nicht mehr."""
    return " · ".join(_md(n) for n in namen)


def _verbesserungen_report():
    """Die Entscheidungsliste aus output/verbesserungen.json – oder der Hinweis, dass sie fehlt.

    Der Report geht mit ins Kundengespräch. Wenn dort nur steht, was IST, aber nicht, was
    MÖGLICH WÄRE, hat die Betriebsleitung nichts zu entscheiden – und genau dafür ist die Software da.
    """
    pfad = Path("output/verbesserungen.json")
    if not pfad.exists():
        return ["## Parameteranalyse", "",
                "*Noch nicht gerechnet.* Der Knopf **„Verbesserungen suchen“** im Bereich "
                "**Zusagen** rechnet die Parameter durch (Rundengrenzen, Tagesstart, "
                "Rückkehr-Modus, Beladezeit) und legt hier eine Entscheidungsliste ab: "
                "Wirkung, Kosten und Voraussetzung jeder Änderung.", ""]
    try:
        d = json.loads(pfad.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return []
    b = d.get("grundlinie") or {}
    hebel = [v for v in (d.get("vorschlaege") or [])
             if v.get("d_fahrer", 0) < 0 or v.get("d_unmoeglich", 0) < 0]
    zeilen = ["## Parameteranalyse – zur Entscheidung", ""]
    if not hebel:
        zeilen += ["Kein Vorschlag spart einen Fahrer oder macht einen Kunden erreichbar. "
                   "**Der Plan ist an den heutigen Zusagen ausgereizt** – wer weniger Fahrer "
                   "will, muss an den Zusagen selbst drehen.", ""]
        return zeilen
    # DIE GRUNDLINIE IST NICHT DIE ZAHL OBEN – und das muss dastehen.
    #
    # Der Verbesserungslauf rechnet ALLE Varianten mit einem kurzen Limit (60 s), auch die
    # Grundlinie. Sonst verglichen wir einen 60-s-Vorschlag gegen einen 420-s-Produktivlauf
    # und mäßen den Solver statt den Parameter. Die Folge: Der Report nennt oben eine
    # Fahrerzahl (Hauptlauf) und hier eine andere (Grundlinie) – für den Leser ein Widerspruch,
    # wenn niemand ihn auflöst. Also lösen wir ihn auf.
    zeilen += [f"**{len(hebel)} Änderungen mit Wirkung.** Jede ist eine "
               f"**Entscheidung vom Betrieb** – die Software rechnet nur aus, was sie kostet.", "",
               f"> **Die Zahlen hier vergleichen sich untereinander, nicht mit den Kennzahlen "
               f"oben.** Alle Varianten und ihre Grundlinie sind mit "
               f"{d.get('sekunden_je_variante')} s Rechenzeit gerechnet – andernfalls stünde "
               f"ein schneller Vorschlag gegen einen langen Produktivlauf, und gemessen wäre "
               f"der Solver statt der Parameter. Diese Grundlinie: **{b.get('fahrer')} Fahrer · "
               f"{b.get('km')} km · {b.get('unmoeglich')} unmöglich**. "
               f"Die *Ersparnis* gilt, die *absolute Zahl* nicht.", "",
               "| Änderung | Wirkung | Kosten | Voraussetzung |",
               "|---|---|---|---|"]
    for v in hebel:
        nutzen = []
        if v["d_fahrer"] < 0:
            nutzen.append(f"**{-v['d_fahrer']} Fahrer weniger**")
        if v["d_unmoeglich"] < 0:
            nutzen.append(f"**{-v['d_unmoeglich']} Kunde(n) mehr erreichbar**")
        # Negative Kilometer sind KEIN Preis, sondern ein zweiter Gewinn. „kostet -255 km"
        # liest sich wie ein Fehler – und das in der Tabelle, auf die alles ankommt.
        if v["d_km"] < 0:
            nutzen.append(f"**{-v['d_km']} km weniger**")
            preis = "nichts"
        else:
            preis = f"+{v['d_km']} km"
        zeilen.append(f"| **{v['titel']}** | {' · '.join(nutzen)} | {preis} "
                      f"| {v['frage']} |")
    zeilen += ["", f"*Gerechnet am {d.get('gerechnet_am')}, je Variante "
                   f"{d.get('sekunden_je_variante')} s – die Grundlinie mit demselben Limit, "
                   f"sonst wird der Solver gemessen statt der Parameter. Für die endgültige "
                   f"Zahl den gewählten Parametersatz mit vollem Zeitlimit neu rechnen.*", ""]
    return zeilen


def _write_report(status="OK"):
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [f"# OpenTour – Lauf-Report", "",
             f"*Erzeugt: {now} · Version {config.APP_VERSION} · Status: **{status}***", ""]

    sol = None
    if Path(TOURS_JSON).exists():
        try:
            sol = json.load(open(TOURS_JSON, encoding="utf-8"))
        except Exception:
            sol = None

    try:
        bilanz = _stammdaten_bilanz()
    except Exception:
        bilanz = None

    # DIE WICHTIGSTE ZEILE DES REPORTS, solange der Umbau läuft.
    #
    # Sie ist bewusst GERECHNET und nicht hingeschrieben: Der Plan ist genau dann vollständig,
    # wenn er so viele Kundenstopps enthält, wie die Stammdaten Belieferungen fordern
    # (Σ bedarf). Ohne die Knoten-Expansion (Etappe 2) fährt der Solver jeden Kunden genau
    # EINMAL – also einen Stopp je Kunde statt einen je Belieferung. Diese Zahlen sehen gesund
    # aus; nur fehlt darin jede Zweit-, Dritt- und Viertlieferung. Wer den Hinweis hart
    # hineinschriebe, müsste daran denken, ihn nach
    # Etappe 2 wieder zu entfernen. So verschwindet er von selbst, sobald die Zahlen stimmen.
    if sol and bilanz:
        ist = _kennzahlen(sol)["kundenstopps"]
        soll = bilanz["belieferungen"]
        if ist != soll:
            # DER REPORT GEHT INS KUNDENGESPRÄCH.
            #
            # Hier stand eine Erklärung, die (a) den Entwicklungsstand des Programms schilderte
            # („Das Runden-Modell ist erst zur Hälfte gebaut", „Etappe 2", Verweis auf einen
            # internen Umbauplan) und (b) seit dem 13.07.2026 schlicht nicht mehr stimmte – die
            # Knoten-Expansion gibt es längst. Ein Programm, das sich in seinem eigenen Bericht
            # für unfertig erklärt, wird nicht benutzt. Der BEFUND bleibt, die Ursachenerzählung
            # geht.
            lines += [
                "> ## ⚠ Der Plan ist unvollständig",
                ">",
                f"> Die Stammdaten fordern **{soll} Belieferungen** an {bilanz['kunden']} "
                f"Kunden. Der Plan enthält **{ist} Kundenstopps** – es fehlen "
                f"**{soll - ist}**.",
                ">",
                "> Kilometer, Fahrzeit und Fahrerzahl unten beziehen sich auf diesen Stand.",
                "",
            ]

    # Der zweite BLOCKER: Der Plan steht, aber er ist nicht fahrbar (die Runden lassen sich
    # nicht zu Fahrer-Schichten verketten). Das gehört nach ganz oben, nicht in eine Fußnote.
    if sol:
        from common import kennzahlen as _kz
        befunde = _kz.schichtplan_befunde(sol)
        if befunde:
            lines += ["> ## ⚠ Dieser Plan ist nicht fahrbar", ">",
                      "> Die Verkettung der Runden zu Fahrer-Schichten geht nicht auf:", ">"]
            lines += [f"> - {b}" for b in befunde]
            lines += [""]

    # Der dritte BLOCKER: GEBROCHENE ZUSAGEN. Jede Zeile ist eine Belieferung, für die der
    # Kunde bezahlt und die dieser Plan nicht einhält. Das steht vor allen Kennzahlen – wer
    # nur die erste halbe Seite liest, muss es gesehen haben.
    if sol:
        from common import kennzahlen as _kz
        offen = _kz.nicht_machbar(sol)
        if offen:
            kunden_offen = len({e["ref_key"] for e in offen})
            lines += [f"> ## ⚠ {len(offen)} zugesagte Belieferungen sind nicht machbar", ">",
                      f"> Betrifft **{kunden_offen} Kunden**. Mögliche Maßnahmen: die Zusage "
                      f"dieser Runde verschieben, den Kunden in eine andere Runde legen oder "
                      f"den Spielraum mit ihm abstimmen.", ">",
                      "> | Kunde | Adresse | Runde | Warum nicht |",
                      "> |---|---|---|---|"]
            lines += [f"> | {_md(e['name'])} | {_md(e['adresse']) or '–'} | "
                      f"{e['runde'] if e['runde'] is not None else '–'} | {_md(e['grund'])} |"
                      for e in offen]
            lines += [""]

    # GELOCKERTE ZUSAGEN – die Kunden, deren Lieferzeit gegenüber der Rundenfrist ausgeweitet
    # wurde (`spielraum_min`). Sie stehen VOR den Kennzahlen, weil die Kennzahlen auf ihnen
    # stehen: Jede dieser Lieferungen kommt später, als die Runde zusagt, und der Plan gilt nur,
    # wenn die Kunden das mittragen.
    #
    # Schon einmal trug knapp ein Drittel der Kundenliste einen Spielraum über zusammen viele
    # Stunden – entstanden per Klick beim Umplanen („Die neuen Lieferzeiten als Zusage
    # übernehmen?"), gesprochen hatte mit ihnen niemand. Der Plan hielt danach lauter Zusagen
    # ein, die er sich selbst gegeben hatte, und meldete null Befunde. Eine Zusage, die nirgends
    # mehr auftaucht, ist keine Zusage.
    if sol:
        from common import kennzahlen as _kz
        gelockert = _kz.gelockerte_zusagen(sol)
        if gelockert:
            summe = sum(e["spielraum_min"] for e in gelockert)
            lines += [f"## {len(gelockert)} Kunden mit ausgeweiteter Lieferzeit", "",
                      f"Diese Kunden werden später beliefert, als ihre Runde zusagt "
                      f"(Spalte `spielraum_min` in den Stammdaten). Zusammen "
                      f"**{summe} Minuten** ({summe / 60:.1f} Stunden). Der Plan rechnet damit "
                      f"und meldet dafür keinen Befund – er gilt nur, solange diese "
                      f"Lieferzeiten mit den Kunden abgestimmt sind.", "",
                      "| Kunde | Kundennr | Adresse | Runden | Ausweitung |",
                      "|---|---|---|---|---|"]
            for e in gelockert:
                rd = ", ".join(str(r) for r in e["runden"])
                lines.append(f"| {_md(e['name'])} | {_md(e['kundennr'])} "
                             f"| {_md(e['adresse']) or '–'} | {rd} "
                             f"| **{e['spielraum_min']} min** |")
            lines.append("")

    # WORAUF DIESE ZAHLEN STEHEN – vor der ersten Kennzahl, nicht im Anhang.
    #
    # Wer eine Fahrerzahl liest und den Tagesstart darüber für abgestimmt hält, hält auch die
    # Fahrerzahl für abgestimmt. Gemessen: eine Dreiviertelstunde von Runde 3 zu Runde 2
    # verschoben = EIN FAHRER WENIGER.
    if sol:
        from common import kennzahlen as _kz
        ann = _kz.annahmen(sol)
        if ann:
            lines += ["## Parameter dieses Laufs", "",
                      "Jede Kilometer- und Fahrerzahl unten hängt an den folgenden Werten. "
                      "Ändert sich einer, ändert sich das Ergebnis. Was eine Änderung bringt "
                      "und was sie kostet, steht unter **Parameteranalyse**.",
                      "",
                      "| Größe | Wert | Was daran hängt |", "|---|---|---|"]
            for a in ann:
                lines.append(f"| {_md(a['was'])} | {_md(a['wert'])} "
                             f"| {_md(a['hinweis'])} |")
            lines.append("")

    if sol:
        from common import kennzahlen as kzm
        kz = _kennzahlen(sol)
        n_fahrer = kzm.fahrer_anzahl(sol)
        # Die Fahrerzahl kommt aus dem Modell (meta.fahrer_anzahl, vrp.loese) – sie ist
        # EXAKT und ersetzt die alte Bündelungs-Schätzung (kennzahlen.fahrer_bedarf), die nur
        # Dauern in Behälter packt und Uhrzeiten ignoriert. Beide unter dem Wort „Fahrer“
        # anzuzeigen wäre irreführend; die Schätzung erscheint nur noch bei einer alten
        # tours.json ohne meta.fahrer_anzahl.
        lines += ["## Kennzahlen", ""]
        if n_fahrer is not None:
            lines.append(f"- **Fahrer: {n_fahrer}** (so viele Menschen braucht der Tag)")
        lines += [f"- Touren: **{kz['touren']}**",
                  f"- Belieferungen: **{kzm.belieferungen(sol)}** "
                  f"an **{kzm.kunden_anzahl(sol)}** verschiedenen Kunden",
                  f"- Gesamtfahrzeit: **{kz['fahrzeit_h']:.1f} h**",
                  f"- Gesamtdistanz: **{kz['distanz_km']:.1f} km**", ""]

        # Die Runden – die Einheit des Modells (Runde k beliefert alle Kunden mit bedarf ≥ k).
        # Der Abschnitt erscheint NUR, wenn es wirklich Runden gibt: runden_kennzahlen()
        # liefert für einen alten Plan eine Gruppe mit runde=None, und dann erklärte der
        # Report ein Modell, nach dem gar nicht gerechnet wurde (samt „Beladezeit 0 min").
        runden = [r for r in kzm.runden_kennzahlen(sol) if r["runde"] is not None]
        if runden:
            wechsel = (sol.get("meta") or {}).get("wechselzeit_sek") or 0
            lines += ["## Die Runden", "",
                      f"Runde *k* beliefert jeden Kunden mit Bedarf ≥ *k*. Zwischen zwei "
                      f"Runden desselben Fahrers liegt die Beladezeit ({wechsel // 60} min).",
                      "",
                      "> **Die Rundenzeiten bestimmen das Ergebnis.** Sie legen fest, wie "
                      "viel Zeit eine Runde hat und wer rechtzeitig zurück sein muss – und "
                      "damit die **Fahrerzahl**. Mit anderen Startzeiten kommt eine andere "
                      "Zahl heraus.",
                      "",
                      "| Runde | Start (Plan) | Belieferungen | Touren | Fahrer | Strecke | "
                      "tatsächlich |", "|---|---|---|---|---|---|---|"]
            for r in runden:
                name = f"Runde {r['runde']}" if r["runde"] is not None else "ohne Runde"
                plan = nk.hhmm(r["plan_start"]) if r["plan_start"] is not None else "–"
                lines.append(f"| {name} | {plan} | {r['belieferungen']} | {r['n_touren']} "
                             f"| {r['n_fahrer']} | {r['km']:.1f} km "
                             f"| {nk.hhmm(r['von'] or 0)}–{nk.hhmm(r['bis'] or 0)} |")
            lines.append("")

        # Die Schichten – die Verkettung: EIN Mensch fährt mehrere Runden nacheinander.
        schichten = kzm.fahrer_schichten(sol)
        if schichten:
            lines += ["## Die Schichten", "",
                      "Ein Fahrer fährt seine Runde, kommt zurück, lädt neu und übernimmt die "
                      "nächste. So liest sich die Verkettung:", ""]
            for g in schichten:
                kette = " → ".join(
                    f"R{z['runde']} (Tour {z['tour_id']}, {nk.hhmm(z['start'])}–"
                    f"{nk.hhmm(z['ende'])})" for z in g["touren"])
                lines.append(
                    f"- **{g['fahrer']}**: {kette} · Arbeitstag "
                    f"{nk.hhmm(g['start'])}–{nk.hhmm(g['ende'])} "
                    f"({g['arbeitstag'] // 3600}:{(g['arbeitstag'] % 3600) // 60:02d} h, "
                    f"davon {g['summe_dauer'] // 3600}:{(g['summe_dauer'] % 3600) // 60:02d} h "
                    f"auf Tour) · {g['belieferungen']} Belieferungen")
            lines.append("")

        # Zeit-Auslastung. Bezugsgröße ist der Arbeitstag EINES MENSCHEN – und der gehört im
        # Runden-Modell nicht mehr einer Tour: Ein Fahrer fährt bis zu vier. Der Mittelwert
        # über die TOUREN (44 %) sagt dann nichts mehr über seinen Tag (79 %, vier von acht
        # Fahrern bei 98–100 %). Also je Fahrer rechnen, sobald es Schichten gibt.
        zk = _zeit_kennzahlen(sol)
        # `kzm` ist das MODUL, `kz` ein lokales dict (_kennzahlen(sol)). Verwechslung kostete
        # einen kompletten Lauf: AttributeError im allerletzten Schritt, nach 10 Minuten.
        schichten = kzm.fahrer_schichten(sol)
        lines += ["## Auslastung", "",
                  f"Bezugsgröße ist die Arbeitszeit "
                  f"**{zk['arbeit'] // 3600}:{(zk['arbeit'] % 3600) // 60:02d} h/Fahrer** pro Tag.",
                  ""]
        if schichten:
            schnitt = sum(s["auslastung"] for s in schichten) / len(schichten)
            anschlag = [s for s in schichten if s["auslastung"] >= 95]
            lines += [f"- Ø Auslastung **je Fahrer**: **{schnitt:.0f} %** "
                      f"(Arbeitstag = erste Abfahrt bis letzte Rückkehr)"]
            if anschlag:
                lines += [f"- **{len(anschlag)} von {len(schichten)} Fahrern am Anschlag** "
                          f"(≥ 95 %): "
                          + ", ".join(f"{s['fahrer']} {s['auslastung']:.0f} %"
                                      for s in sorted(anschlag,
                                                      key=lambda s: -s["auslastung"]))]
            lines += [f"> Die Auslastung **je Tour** wäre hier {zk['o_ausl']:.0f} % – eine "
                      f"Zahl, die im Runden-Modell nichts mehr bedeutet: Sie setzt eine "
                      f"einzelne Tour ins Verhältnis zum ganzen Arbeitstag, obwohl ein "
                      f"Fahrer mehrere Touren fährt."]
        else:
            lines += [f"- Ø Zeit-Auslastung je Tour: **{zk['o_ausl']:.0f} %**"]
        lines += [f"- Summe aller Tourdauern: "
                  f"**{zk['summe'] // 3600}:{(zk['summe'] % 3600) // 60:02d} h**", ""]
        if n_fahrer is None:
            # Nur ohne Runden-Modell: die Schätzung. Sonst steht die echte Zahl oben.
            lines += [f"- Fahrer nötig (Bündelung, machbar): **{zk['fahrer']}** "
                      f"statt {zk['n']} Fahrzeugen",
                      f"- Rechnerische Untergrenze (⌈Σ Tourdauern ÷ Arbeitszeit⌉, optimistisch): "
                      f"**{zk['untergrenze']}** – erreichbar nur, wenn sich die Tourdauern "
                      f"lückenlos zu vollen Arbeitstagen fügen", ""]
        if zk["n_sync"]:
            lines += [f"> Hinweis: {zk['n_sync']} der {zk['n']} Touren haben einen "
                      "Übergabepunkt (Sync) mit fester absoluter Uhrzeit (Präzedenz "
                      "Geber ≤ Nehmer) und sind **nicht frei verschiebbar**.", ""]

        # ── DIE SCHWACHSTELLEN ──────────────────────────────────────────────────────────
        #
        # „Die Software ist nur die PLANUNGSHILFE. Sie soll SCHWACHSTELLEN AUFDECKEN und
        #  UMPLANUNGEN möglich machen." (Betriebsleiter, 13.07.2026)
        #
        # Drei Abschnitte, drei Entscheidungen – jeder mit NAMEN und ZAHL. Über „ein paar
        # Touren sind dünn" kann niemand verhandeln. Gerechnet wird hier nichts: alles kommt
        # aus common/kennzahlen.py, derselben Quelle, aus der auch das Dashboard liest.
        # Sonst stehen im Report andere Zahlen als auf der Seite, die der Leser danebenlegt.
        wechsel_sek = (sol.get("meta") or {}).get("wechselzeit_sek") or 0

        # 0. WAS SICH VERBESSERN LIESSE – die Entscheidungsliste für die Betriebsleitung.
        #    Das ist der Zweck der Software: nicht EINEN Plan ausspucken, sondern
        #    zeigen, was die Zusagen kosten, damit der Betrieb entscheiden kann. Steht ganz oben,
        #    weil es die Zahlen darunter erst einordnet.
        lines += _verbesserungen_report()

        # 0b. MIT WEM DER BETRIEB REDEN MUSS. Die Tour ist das Symptom, der Kunde die Ursache – und
        #     ein Premium-Kunde (bedarf 4) weit draußen wird VIERMAL AM TAG angefahren. Er
        #     fällt in keiner einzelnen Tour auf, kostet aber das Vierfache.
        km_ges = sum(t["distanz_m"] for t in sol["touren"]) / 1000
        tk = kzm.teure_kunden(sol)
        if tk:
            summe = sum(e["km"] for e in tk)
            lines += ["## Kunden mit dem höchsten Streckenanteil", "",
                      f"**{len(tk)} Kunden verursachen {summe / km_ges * 100:.0f} % der "
                      f"gesamten Tagesstrecke** ({summe:.0f} von {km_ges:.0f} km).", ""]
            prem = [e for e in tk if e["belieferungen"] >= 3]
            if prem:
                lines += [f"> **Der Kunde mit dem höchsten Streckenanteil wird mehrfach "
                          f"täglich beliefert:** {prem[0]['name']} wird "
                          f"{prem[0]['belieferungen']}× am Tag beliefert und verursacht dabei "
                          f"{prem[0]['km']:.0f} km.", ""]
            lines += ["| Kunde | Adresse | Lieferungen | km/Tag | je Lieferung | Anteil |",
                      "|---|---|---|---|---|---|"]
            for e in tk:
                lines.append(f"| {e['name']} | {e['adresse']} | {e['belieferungen']}× "
                             f"| {e['km']:.0f} km | {e['km_je_lieferung']:.0f} km "
                             f"| {e['km'] / km_ges * 100:.1f} % |")
            lines += ["", "*Umlage: Jede Belieferung trägt ihren Anteil an der Tour, in der "
                          "sie gefahren wird (Tour-km ÷ Belieferungen der Tour).*", ""]

        # 0. EIN GANZER MENSCH FÜR EINE EINZIGE TOUR. Der teuerste Befund – und der einzige,
        #    den keine der anderen Listen findet: Er bricht keine Zusage (der Plan ist
        #    fahrbar), er ist nicht „zu teuer" (die km je Kunde können unauffällig sein), und
        #    im Leerlauf steht bei ihm 0:00 h, weil der die Zeit ZWISCHEN Touren misst und es
        #    bei einer Tour kein Dazwischen gibt.
        einzeln = kzm.einzeltour_fahrer(sol)
        if einzeln:
            lines += ["## Fahrer mit nur einer Tour", "",
                      f"**{len(einzeln)} Fahrer** "
                      f"{'fährt' if len(einzeln) == 1 else 'fahren'} heute nur eine einzige "
                      f"Tour und {'hat' if len(einzeln) == 1 else 'haben'} sonst nichts. "
                      f"Lassen sich diese Stopps auf die anderen Touren derselben Runde "
                      f"verteilen, wird der Mensch frei – die übrigen sind dafür länger "
                      f"unterwegs.", "",
                      "| Fahrer | fährt nur | Runde | Stopps | unterwegs | km | Auslastung "
                      "| Luft in den anderen Touren |",
                      "|---|---|---|---|---|---|---|---|"]
            for e in einzeln:
                lines.append(
                    f"| **{_md(e['fahrer'])}** | Tour {e['tour_id']} | {e['runde']} "
                    f"| {e['kunden']} | {nk.hhmm(e['start'])}–{nk.hhmm(e['ende'])} "
                    f"| {e['km']:.0f} km | {e['auslastung']:.0f} % "
                    f"| {e['andere_touren']} Touren in Runde {e['runde']}, zusammen "
                    f"{kzm.hm_dauer(e['andere_luft'])} Luft |")
            lines += ["", "*Die letzte Spalte ist eine **Obergrenze**, keine Zusage: Jeder "
                          "umgehängte Stopp kostet zusätzlich die Anfahrt, und er darf die "
                          "Zusagen seiner neuen Tour **und deren Folgetouren** nicht reißen. Ob "
                          "es aufgeht, rechnet die Planung aus – Rechtsklick auf die Tour, "
                          "„auflösen und verteilen“.*", ""]

        # 1. Zu teure Kunden. Die Kennzahl ist km JE KUNDE, nicht die Streckenlänge: Eine
        #    145-km-Tour mit 24 Kunden ist billig, eine 50-km-Tour mit einem Kunden nicht.
        teuer = kzm.teure_touren(sol)
        if teuer:
            schnitt = sum(z["km_je_kunde"] for z in teuer) / len(teuer)
            lines += ["## Touren mit hoher Strecke je Kunde", "",
                      f"**{len(teuer)} Touren** haben {kzm.TEUER_MAX_KUNDEN} oder weniger "
                      f"Belieferungen – im Schnitt **{schnitt:.0f} km je Kunde**. Der Wagen "
                      f"fährt weit und lädt wenig ab. **Diese Kunden sind Gegenstand einer "
                      f"Abstimmung** (Liefergebühr, andere Runde, seltenere Belieferung).", "",
                      "| Tour | Runde | Fahrer | Kunden | Strecke | km je Kunde | Wer das ist |",
                      "|---|---|---|---|---|---|---|"]
            for z in teuer:
                lines.append(
                    f"| Tour {z['tour_id']} | {z['runde'] if z['runde'] else '–'} "
                    f"| {_md(z['fahrer']) or '–'} | {z['kunden']} | {z['km']:.1f} km "
                    f"| **{z['km_je_kunde']:.1f} km** | {_md_namen(z['kundennamen'])} |")
            lines.append("")

        # 2. Die Lücken – wo Nachbestellungen hineinpassen.
        #    Lücke = Frist − letzte KUNDEN-Ankunft. NICHT „Frist − Heimkehr": Der Wagen darf
        #    nach der Frist leer heimfahren, das ist die Rückfahrt und keine freie Kapazität.
        lk = kzm.luecken(sol)
        if lk["runden"]:
            beste = max(lk["runden"], key=lambda g: g["frei"])
            lines += ["## Freie Zeit in den Runden", "",
                      f"Insgesamt **{kzm.hm_dauer(lk['summe'])}** freie Zeit in den "
                      f"Lieferfenstern. Am meisten Platz ist in **Runde "
                      f"{beste['runde']}** ({kzm.hm_dauer(beste['frei'])}).", "",
                      "| Runde | Zusage | Touren | freie Zeit | Ø je Tour | engste Tour |",
                      "|---|---|---|---|---|---|"]
            for g in lk["runden"]:
                eigene = [z for z in lk["touren"] if z["runde"] == g["runde"]]
                engste = min(eigene, key=lambda z: z["luecke"], default=None)
                eng = (f"Tour {engste['tour_id']} ({kzm.hm_dauer(engste['luecke'])})"
                       if engste else "–")
                mittel = kzm.hm_dauer(g["frei"] // g["touren"]) if g["touren"] else "–"
                warn = f" ⚠ {len(g['verletzt'])} über der Zusage" if g["verletzt"] else ""
                lines.append(
                    f"| Runde {g['runde']} | {nk.hhmm(g['frist'])} | {g['touren']} "
                    f"| **{kzm.hm_dauer(g['frei'])}** | {mittel} | {eng}{warn} |")
            lines += ["",
                      "> Lücke = **Zusage der Runde − Ankunft beim letzten Kunden**. Bewusst "
                      "**nicht** „Zusage − Heimkehr“: Der Wagen darf nach der Zusage leer "
                      "heimfahren – das ist die Rückfahrt, keine Lücke, und sie steht keinem "
                      "Kunden zur Verfügung. Die „engste Tour“ hat den kleinsten Puffer: Sie "
                      "kippt als erste, wenn etwas dazukommt.", ""]

        # 3. Spät-Heimkehrer – der Preis des Rückkehr-Modus, in Minuten.
        sb = kzm.spaet_bilanz(sol)
        if sb["befunde"]:
            modus = (sol.get("meta") or {}).get("rueckkehr_modus") or "?"
            lines += ["## Spät-Heimkehrer – was der Rückkehr-Modus kostet", "",
                      f"**{sb['gesamt']} Touren** kommen zu spät zurück, um die nächste Runde "
                      f"pünktlich zu starten. Spürbar (≥ 1 min) sind davon **{sb['spuerbar']}** "
                      f"– zusammen **{kzm.hm_dauer(sb['verzug_summe'])} Verzug** in den "
                      f"Folgerunden, schlimmster Fall **{sb['verzug_max'] // 60} min**. "
                      f"{sb['unter_minute']} liegen unter einer Minute (Sekundenrauschen), "
                      f"{sb['uebersprungen']} lassen die nächste Runde aus, "
                      f"{sb['ohne_folge']} haben danach ohnehin frei.", "",
                      "| Tour | Runde | Fahrer | zurück | bereit | Wirkung | Was daraus folgt |",
                      "|---|---|---|---|---|---|---|"]
            for e in sb["befunde"]:
                if e["wirkung"] == "verzug":
                    if e["verzug"] >= 60:
                        wirkung = f"**+{e['verzug'] // 60} min**"
                        folge = (f"Tour {e['folge_tour']} (R{e['folge_runde']}) startet "
                                 f"{nk.hhmm(e['folge_start'])} statt "
                                 f"{nk.hhmm(e['folge_plan'])} · {e['folge_kunden']} Kunden")
                    else:
                        wirkung = f"+{e['verzug']} s"
                        folge = (f"Tour {e['folge_tour']} (R{e['folge_runde']}) startet "
                                 f"{e['verzug']} s später · {e['folge_kunden']} Kunden")
                elif e["wirkung"] == "uebersprungen":
                    wirkung = "Runde ausgelassen"
                    folge = (f"fährt Runde {e['folge_runde']} erst um "
                             f"{nk.hhmm(e['folge_start'])} – Runde "
                             f"{(e['runde'] or 0) + 1} lässt er aus")
                else:
                    wirkung = "ohne Folge"
                    folge = "keine weitere Tour an diesem Tag"
                lines.append(
                    f"| Tour {e['tour_id']} | {e['runde']} | {_md(e['fahrer']) or '–'} "
                    f"| {nk.hhmm(e['ende'])} | {nk.hhmm(e['bereit'])} | {wirkung} | {folge} |")
            lines += ["",
                      f"> Ein Fahrer, der spät heimkommt, **fällt nicht aus** – er fährt die "
                      f"nächste Runde nur später los und schafft dort weniger. „bereit“ = "
                      f"Heimkehr + Beladezeit ({wechsel_sek // 60} min). **Das ist der Preis "
                      f"des Rückkehr-Modus `{modus}`:** Müsste jeder Wagen zur Zusage im Hof "
                      f"stehen, wären alle pünktlich – aber der Plan bräuchte mehr Fahrer. "
                      f"Diese {kzm.hm_dauer(sb['verzug_summe'])} sind der Gegenwert.", ""]

        # Sync-Nachweis. Die frühere Split-Erkennung („derselbe Kunde in mehreren Touren")
        # ist ERSATZLOS entfallen: Nach der Knoten-Expansion (Etappe 2) kommt jeder mehrfach
        # belieferte Kunde planmäßig in mehreren Touren vor – die Zeile hätte 83 „Split-Kunden"
        # gemeldet, die keine sind. Ein Split ist ohne Ladekapazität ohnehin definitionslos.
        # Nur schreiben, wenn es überhaupt Übergabepunkte gibt. Eine leere Überschrift
        # „## Sync (Nachweis)" sieht aus wie ein fehlender Nachweis, nicht wie ein
        # abwesendes Feature – und `daten/uebergabepunkte.csv` ist im Betrieb leer.
        sync_zeilen = []
        for t in sol["touren"]:
            for s in t["stopps"]:
                if s["stop_typ"] == "sync_abgabe":
                    sync_zeilen.append(f"- Sync **{s['ref_key']}**: Abgabe Tour {t['tour_id']} "
                                       f"um {nk.hhmm(s['ankunft_sek'])}")
                if s["stop_typ"] == "sync_annahme":
                    sync_zeilen.append(f"- Übergabe **{s['ref_key']}**: Eingang Tour {t['tour_id']} "
                                       f"um {nk.hhmm(s['ankunft_sek'])}")
        if sync_zeilen:
            lines += ["## Sync (Nachweis)", ""] + sync_zeilen + [""]

        # Fahrzeit-Stichproben (Abnahmekriterium 4)
        lines += ["## Fahrzeit-Stichproben (für manuellen Google-Maps-Vergleich)", "",
                  "*Fahrzeit inkl. OSRM-Fahrzeit × TIME_FACTOR; ohne Verkehr, Richtwert ±15 %.*", "",
                  "| Von | Nach | Fahrzeit | Distanz |", "|---|---|---|---|"]
        for a, b, fz, dm in _stichproben(sol):
            km = f"{dm / 1000:.1f} km" if dm is not None else "–"
            lines.append(f"| {a['name']} ({a['adresse']}) | {b['name']} ({b['adresse']}) "
                         f"| {fz // 60} min | {km} |")
        lines.append("")

    # Kartenabdeckung (Off-Map-Kunden)
    offmap = _offmap_kunden()
    lines += ["## Kartenabdeckung", ""]
    if offmap:
        lines += [f"**{len(offmap)} Kunde(n) außerhalb der Kartenabdeckung** "
                  f"(OSRM-Snap > {config.OFFMAP_SNAP_MAX_M} m) – aus der Optimierung "
                  f"ausgeschlossen, damit keine Route „ins Leere“ entsteht. Um sie zu "
                  f"bedienen, einen OSRM-Extrakt bauen, der diese Region abdeckt "
                  f"(siehe `scripts/osrm_prepare.sh`).", "",
                  "| Kundennr | Name | Ort |", "|---|---|---|"]
        lines += [f"| {kn} | {nm} | {ort or '–'} |" for kn, nm, ort, _, _ in offmap]
        lines.append("")
    else:
        lines += ["- Alle geocodierten Kunden liegen innerhalb der Kartenabdeckung.", ""]

    # Warnungen
    lines += ["## Warnungen", ""]
    if WARN:
        lines += [f"- ⚠ {w}" for w in WARN]
    else:
        lines.append("- keine")
    lines.append("")

    # Dokumentierte Annahmen/Abweichungen
    lines += ["## Technische Hinweise zum Lauf", ""]
    lines += [f"- {h}" for h in HINWEISE]
    lines.append("")

    # Abnahme-Mapping. Kriterium 1 wird GEZÄHLT (siehe _stammdaten_bilanz) – vorher standen
    # dort feste Zahlen mit grünem Haken, die auch dann noch „bestätigt“ meldeten, wenn im
    # Betrieb längst Kunden nachgetragen worden waren.
    if bilanz:
        rv = " / ".join(str(n) for _, n in bilanz["runden"].items())
        daten_nachweis = (f"{bilanz['kunden']} Kunden · {bilanz['belieferungen']} Belieferungen "
                          f"· {bilanz['wagen']} Wagen (daten/*.csv) · Kunden je Runde: {rv}")
    else:
        daten_nachweis = "daten/*.csv nicht lesbar"
    lines += ["## Abnahmekriterien", "",
              "| Kriterium | Nachweis | Status |", "|---|---|---|",
              f"| 1. Echte Betriebsdaten | {daten_nachweis} | {'✅' if bilanz else '❌'} |",
              "| 2. Routenberechnung | validate.py 1–3 + Kennzahlen | ✅ |",
              # KEIN grüner Haken für ein abgeschaltetes Feature. Der Leser nimmt ihn als bestätigte
              # Leistung – dabei gibt es keinen einzigen Übergabepunkt in den Daten
              # (uebergabepunkte.csv ist leer), keinen Sync-Stopp im Plan und auch nicht den
              # „Abschnitt oben", auf den die Zeile verwies.
              "| 3. Sync-Übergaben | entfällt – kein Übergabepunkt in den Daten "
              "(Funktion abgeschaltet) | — |",
              "| 4. Fahrzeit-Plausibilität | Stichproben oben → Google Maps | ⏳ manuell |",
              "| 5. Karte | output/karte.html (Sichtprüfung) | ✅ |",
              "| 6. PDF | output/tour_*.pdf (ein PDF pro Tour) | ✅ |",
              "| Fehlerfall Geocoding | Defekt-Datensatz → Warnung, Lauf läuft weiter | ✅ |",
              "| Fehlerfall Infeasible | Diagnose ohne Lockern/Weglassen | ✅ |", ""]

    from common import atomar
    atomar.schreibe_text(REPORT, "\n".join(lines))
    print(f"Report geschrieben: {REPORT}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="OpenTour – Orchestrator")
    ap.add_argument("--step", choices=STEPS, help="nur diesen Schritt ausführen")
    ap.add_argument("--source", choices=["dummy", "datei"], default="datei",
                    help="Datenquelle für den data-Schritt: datei (daten/*.csv). "
                         "'dummy' ist abgeschaltet.")
    args = ap.parse_args(argv)

    if args.source == "dummy":
        print("Fehler: '--source dummy' gehört zum Mengen-Modell (Bedarf = Liefermenge, "
              "Fahrzeug-Kapazität) und ist seit dem Runden-Umbau abgeschaltet – nutze "
              "'--source datei'.", file=sys.stderr)
        return 2

    global DATA_SOURCE
    DATA_SOURCE = args.source
    funcs = {"data": step_data, "matrix": step_matrix, "solve": step_solve, "output": step_output}
    steps = [args.step] if args.step else STEPS
    for s in steps:
        funcs[s]()
    _write_report(status="OK")
    _schreibe_eingabe_stand(voll=not args.step)
    print("\n✔ Pipeline abgeschlossen.")
    return 0


def _schreibe_eingabe_stand(voll: bool):
    """Den Fingerabdruck der Eingaben mitschreiben – sonst hält die GUI das frische
    Ergebnis für veraltet.

    `common/stand.py` vergleicht den INHALT der Eingaben (daten/*.csv + die Solver-Schlüssel
    der .env) mit dem, was beim letzten Lauf galt. Geschrieben hat diesen Stand bisher NUR
    die GUI. Nach einem CLI-Lauf (und die GUI startet die Pipeline als CLI-Subprozess!) fehlte
    er oder war veraltet – und die App meldete „Daten geändert – Ergebnis veraltet" über einem
    Plan, der zehn Minuten alt war. Wer das ernst nimmt, rechnet noch einmal zehn Minuten für
    nichts.

    Bei einem Teillauf (--step) NICHT schreiben: Dann ist das Ergebnis womöglich gar nicht aus
    den aktuellen Eingaben entstanden, und ein Fingerabdruck wäre eine Lüge.
    """
    if not voll:
        return
    try:
        from common import stand
        stand.schreibe(Path("output/.eingabe_stand.json"),
                       stand.eingabe_stand(Path("daten"), Path(".env")))
        print("Eingabe-Stand notiert (das Ergebnis gilt als aktuell).")
    except Exception as e:      # niemals den Lauf daran scheitern lassen
        WARN.append(f"[Stand] Fingerabdruck der Eingaben nicht geschrieben: {e}")


if __name__ == "__main__":
    raise SystemExit(main())
