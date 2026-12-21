#!/usr/bin/env python3
"""dashboard_export.py – WP-Ausgabe: Dashboard (Kennzahlen + Diagramme + Details).

Liest die Touren-JSON (mini_tours-Format) und – für die Fahrer-Auslastung – die
Fahrer-Zuordnung aus daten/fahrzeuge.csv. Erzeugt ein eigenständiges
output/dashboard.html (kein CDN, keine externen Libs; Inline-SVG-Balken).

Design nach dataviz-Richtlinie: Magnitude = Balken in EINER Akzentfarbe (blau,
validiert), direkte Wertelabels, zurückhaltende Achsen, Stat-Kacheln für die
Kennzahlen, Detailtabelle als Tabellenansicht; hell/dunkel über prefers-color-scheme.
Werte werden NUR übernommen, nicht neu berechnet (Regel für jeden Output-Agent).
"""
import argparse
import csv
import html
import json
import os
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
_DEF_INPUT = _REPO / "output" / "tours.json"
_DEF_FAHRZEUGE = _REPO / "daten" / "fahrzeuge.csv"
_DEF_OUTPUT = _REPO / "output" / "dashboard.html"

# Die Kennzahlen-Logik liegt in common/kennzahlen.py – dieselbe Quelle nutzt das
# GUI-Dashboard (gui/app_gui.py). Vorher rechneten beide „Auslastung“ unterschiedlich:
# hier Zeit, dort Füllgrad. Nur EINE Definition, sonst widerspricht sich die App.
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))
from common.kennzahlen import (  # noqa: E402
    TEUER_MAX_KUNDEN, annahmen, arbeitszeit_sek, belieferungen, bin_packing_ffd,
    fahrer_anzahl, fahrer_bedarf, fahrer_schichten, gelockerte_zusagen, haltezeit_je_stopp,
    hm_dauer,
    kunden_anzahl, luecken, nicht_machbar, runden_kennzahlen, schichtplan_befunde,
    stille_ausfaelle,
    einzeltour_fahrer,
    spaet_bilanz, teure_kunden, teure_touren, tour_kennzahlen, tour_zeiten,
    zeit_auslastung,
)
from common.kennzahlen import ARBEITSZEIT_DEFAULT as _ARBEITSZEIT_DEFAULT  # noqa: E402,F401
from common.kennzahlen import HALTEZEIT_DEFAULT as _HALTEZEIT_DEFAULT  # noqa: E402,F401
# Fahrer-Zuordnung (Tour → Fahrzeug → Fahrer) – ebenfalls EINE Quelle, dieselbe nutzt die GUI.
from common.fahrer import (  # noqa: E402
    fahrer_gruppen, lade_fahrer, lade_fahrer_kapazitaet,
)
from common.fahrer import kennzahlen as fahrer_kennzahlen  # noqa: E402


def hhmm(sek):
    s = int(sek) % 86400
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}"


# `hm_dauer` (Dauer als „H:MM h“) kommt aus common/kennzahlen.py – dieselbe Quelle wie für
# den Report. Eine zweite Kopie derselben Formel wäre eine zweite Wahrheit: Genau so entstand
# `_dauer_hm(-5400)` = „-2:30 h“ statt „-1:30 h“ (Audit-Fund 10.07.2026).


# --- SVG-Balkendiagramm (horizontal, eine Akzentfarbe, direkte Labels) -----
#
# Warum die Diagramme so schmal sind: Ein SVG mit viewBox skaliert MIT der Karte – und
# damit skaliert die Schrift mit. Vier Karten in einem 1200-px-Raster ergaben drei Spalten
# à 354 px, die viewBox war 644 px breit: Faktor 0,55 → aus font-size 11 wurden gemessene
# 6 px, während die Tabelle darunter mit 13 px stand. Unlesbar, ohne dass es im Quelltext
# steht. Deshalb: viewBox schmal genug (540 px), damit sie in eine Karte 1:1 hineinpasst
# (CSS: zwei Spalten, .card svg mit min-width) – dann sind 13 px auch wirklich 13 px.
SCHRIFT, SCHRIFT_ACHSE = 13, 12


def svg_barchart(zeilen, wert_fn, label_fn, einheit, nachkomma=0):
    LABEL_W, BAR_MAX, VAL_W = 116, 320, 104
    ROW_H, PAD_TOP, AX_H = 32, 10, 28
    breite = LABEL_W + BAR_MAX + VAL_W
    hoehe = PAD_TOP + len(zeilen) * ROW_H + AX_H
    maxv = max((wert_fn(z) for z in zeilen), default=0) or 1

    def fmt(v):
        return f"{v:,.{nachkomma}f}".replace(",", ".")

    teile = [f'<svg viewBox="0 0 {breite} {hoehe}" width="100%" '
             f'style="max-width:{breite}px" role="img" font-family="inherit">']
    # Gitternetz + Achsenticks (zurückhaltend)
    for f in (0, 0.25, 0.5, 0.75, 1.0):
        x = LABEL_W + f * BAR_MAX
        teile.append(f'<line x1="{x:.1f}" y1="{PAD_TOP}" x2="{x:.1f}" '
                     f'y2="{PAD_TOP + len(zeilen) * ROW_H}" stroke="var(--grid)" stroke-width="1"/>')
        teile.append(f'<text x="{x:.1f}" y="{hoehe - 8}" fill="var(--muted)" '
                     f'font-size="{SCHRIFT_ACHSE}" '
                     f'text-anchor="middle" style="font-variant-numeric:tabular-nums">{fmt(maxv * f)}</text>')
    # Balken
    for i, z in enumerate(zeilen):
        y = PAD_TOP + i * ROW_H
        v = wert_fn(z)
        bw = max(2.0, v / maxv * BAR_MAX)
        cy = y + ROW_H / 2
        # Farb-Swatch (Map-Farbe) + Tour-Label
        teile.append(f'<rect x="0" y="{cy - 6:.1f}" width="11" height="11" rx="2" '
                     f'fill="{html.escape(z["farbe"])}"/>')
        teile.append(f'<text x="18" y="{cy + 4.5:.1f}" fill="var(--text-secondary)" '
                     f'font-size="{SCHRIFT}">{html.escape(label_fn(z))}</text>')
        # Balken (gerundetes Datenende an der Basislinie)
        teile.append(f'<rect x="{LABEL_W}" y="{cy - 8:.1f}" width="{bw:.1f}" height="16" '
                     f'rx="4" fill="var(--series-1)"><title>{html.escape(label_fn(z))}: '
                     f'{fmt(v)} {html.escape(einheit)}</title></rect>')
        teile.append(f'<text x="{LABEL_W + bw + 6:.1f}" y="{cy + 4.5:.1f}" '
                     f'fill="var(--text-primary)" font-size="{SCHRIFT}" '
                     f'style="font-variant-numeric:tabular-nums">{fmt(v)} {html.escape(einheit)}</text>')
    # Basislinie
    teile.append(f'<line x1="{LABEL_W}" y1="{PAD_TOP}" x2="{LABEL_W}" '
                 f'y2="{PAD_TOP + len(zeilen) * ROW_H}" stroke="var(--baseline)" stroke-width="1"/>')
    teile.append("</svg>")
    return "\n".join(teile)


# --- Gestapelte Balken: Zeitaufteilung je Tour (eine Blau-Familie, Legende) -----

def svg_stacked(zeilen, arbeit_sek):
    """Je Tour ein gestapelter Balken Fahrzeit | Haltezeit | Wartezeit in drei Tönen
    EINER Farbfamilie. Skaliert auf die Arbeitszeit, sodass die Balkenlänge zugleich
    die Tagesfüllung zeigt; eine gestrichelte Linie markiert die volle Arbeitszeit.
    Ist eine Tour länger als die Arbeitszeit, wächst die Skala mit (statt Balken/Label
    aus der SVG laufen zu lassen) – die Marke wandert dann entsprechend nach links."""
    LABEL_W, BAR_MAX, VAL_W = 116, 320, 104
    ROW_H, PAD_TOP, AX_H = 32, 10, 28
    breite = LABEL_W + BAR_MAX + VAL_W
    hoehe = PAD_TOP + len(zeilen) * ROW_H + AX_H
    # Bezugsmaximum: mindestens die Arbeitszeit, aber NIE kleiner als die längste
    # Tourdauer – MAX_TOURDAUER_H und ARBEITSZEIT_H sind unabhängig einstellbar
    # (config.py), eine Tour kann also über 100 % Zeit-Auslastung gehen. Skaliert
    # svg_stacked() starr auf arbeit_sek, laufen Balken UND Dauer-Label bei solchen
    # Touren aus der SVG-viewBox und werden kommentarlos unsichtbar (Audit-Fund).
    maxv = max(arbeit_sek or 0, max((z["dauer"] for z in zeilen), default=0)) or 1
    segmente = [("fahrzeit", "Fahrzeit", "var(--series-1)"),
                ("haltezeit", "Haltezeit", "var(--series-2)"),
                ("wartezeit", "Wartezeit", "var(--series-3)")]

    teile = [f'<svg viewBox="0 0 {breite} {hoehe}" width="100%" '
             f'style="max-width:{breite}px" role="img" font-family="inherit">']
    # Gitternetz + Zeitachse in Stunden
    for f in (0, 0.25, 0.5, 0.75, 1.0):
        x = LABEL_W + f * BAR_MAX
        teile.append(f'<line x1="{x:.1f}" y1="{PAD_TOP}" x2="{x:.1f}" '
                     f'y2="{PAD_TOP + len(zeilen) * ROW_H}" stroke="var(--grid)" stroke-width="1"/>')
        teile.append(f'<text x="{x:.1f}" y="{hoehe - 8}" fill="var(--muted)" '
                     f'font-size="{SCHRIFT_ACHSE}" '
                     f'text-anchor="middle" style="font-variant-numeric:tabular-nums">'
                     f'{maxv * f / 3600:.0f} h</text>')
    for i, z in enumerate(zeilen):
        y = PAD_TOP + i * ROW_H
        cy = y + ROW_H / 2
        teile.append(f'<rect x="0" y="{cy - 6:.1f}" width="11" height="11" rx="2" '
                     f'fill="{html.escape(z["farbe"])}"/>')
        teile.append(f'<text x="18" y="{cy + 4.5:.1f}" fill="var(--text-secondary)" '
                     f'font-size="{SCHRIFT}">Tour {z["tour_id"]}</text>')
        x0 = LABEL_W
        for key, name, farbe in segmente:
            w = z[key] / maxv * BAR_MAX
            if w > 0.3:
                teile.append(f'<rect x="{x0:.1f}" y="{cy - 8:.1f}" width="{w:.1f}" height="16" '
                             f'fill="{farbe}"><title>Tour {z["tour_id"]} · {name}: '
                             f'{hm_dauer(z[key])}</title></rect>')
                x0 += w
        # Gesamtdauer als Wertelabel
        teile.append(f'<text x="{x0 + 6:.1f}" y="{cy + 4.5:.1f}" fill="var(--text-primary)" '
                     f'font-size="{SCHRIFT}" style="font-variant-numeric:tabular-nums">'
                     f'{hm_dauer(z["dauer"])}</text>')
    # Basislinie + Arbeitszeit-Marke (voller Balken = ein Arbeitstag)
    teile.append(f'<line x1="{LABEL_W}" y1="{PAD_TOP}" x2="{LABEL_W}" '
                 f'y2="{PAD_TOP + len(zeilen) * ROW_H}" stroke="var(--baseline)" stroke-width="1"/>')
    # Arbeitszeit-Marke: nur dann am rechten Rand, wenn maxv == arbeit_sek ist.
    # Musste maxv wegen einer überlangen Tour vergrößert werden, wandert die Marke
    # entsprechend nach links – sie zeigt weiterhin ehrlich, wo der Arbeitstag endet.
    ax = LABEL_W + (arbeit_sek / maxv * BAR_MAX if arbeit_sek else BAR_MAX)
    teile.append(f'<line x1="{ax:.1f}" y1="{PAD_TOP}" x2="{ax:.1f}" '
                 f'y2="{PAD_TOP + len(zeilen) * ROW_H}" stroke="var(--baseline)" '
                 f'stroke-width="1" stroke-dasharray="3 3"/>')
    teile.append("</svg>")
    legende = ('<div class="legende">'
               + "".join(f'<span><i style="background:{farbe}"></i>{html.escape(name)}</span>'
                         for _, name, farbe in segmente)
               + '</div>')
    return "\n".join(teile) + legende


def svg_fahrer(gruppen, arbeit_sek):
    """Je Fahrer ein Balken, gestapelt aus SEINEN Touren – jede in ihrer Tourfarbe.

    Beantwortet die Frage, die die Tour-Diagramme nicht beantworten: Wie voll ist der TAG
    eines Menschen? Ein Fahrer, der zwei Touren fährt, hat einen Balken aus zwei Segmenten;
    die gestrichelte Linie ist sein Arbeitstag. Läuft ein Balken darüber hinaus, ist der Tag
    überbucht – dann wächst die Skala mit, statt das Segment aus der viewBox zu schieben.
    """
    LABEL_W, BAR_MAX, VAL_W = 116, 320, 104
    ROW_H, PAD_TOP, AX_H = 32, 10, 28
    breite = LABEL_W + BAR_MAX + VAL_W
    hoehe = PAD_TOP + max(1, len(gruppen)) * ROW_H + AX_H
    maxv = max(arbeit_sek or 0, max((g["summe_dauer"] for g in gruppen), default=0)) or 1

    teile = [f'<svg viewBox="0 0 {breite} {hoehe}" width="100%" '
             f'style="max-width:{breite}px" role="img" font-family="inherit">']
    for f in (0, 0.25, 0.5, 0.75, 1.0):
        x = LABEL_W + f * BAR_MAX
        teile.append(f'<line x1="{x:.1f}" y1="{PAD_TOP}" x2="{x:.1f}" '
                     f'y2="{PAD_TOP + len(gruppen) * ROW_H}" stroke="var(--grid)" stroke-width="1"/>')
        teile.append(f'<text x="{x:.1f}" y="{hoehe - 8}" fill="var(--muted)" '
                     f'font-size="{SCHRIFT_ACHSE}" text-anchor="middle" '
                     f'style="font-variant-numeric:tabular-nums">{maxv * f / 3600:.0f} h</text>')

    for i, g in enumerate(gruppen):
        cy = PAD_TOP + i * ROW_H + ROW_H / 2
        teile.append(f'<text x="0" y="{cy + 4.5:.1f}" fill="var(--text-secondary)" '
                     f'font-size="{SCHRIFT}">{html.escape(g["name"][:16])}</text>')
        x0 = LABEL_W
        for t in g["touren"]:
            w = t["dauer"] / maxv * BAR_MAX
            if w > 0.3:
                teile.append(
                    f'<rect x="{x0:.1f}" y="{cy - 8:.1f}" width="{w:.1f}" height="16" '
                    f'fill="{html.escape(t["farbe"])}" stroke="var(--surface-1)" '
                    f'stroke-width="1"><title>Tour {t["tour_id"]} ({html.escape(t["fahrzeug"])}): '
                    f'{hm_dauer(t["dauer"])}, {hhmm(t["start"])}–{hhmm(t["ende"])}</title></rect>')
                x0 += w
        marke = " ⚠" if g["konflikte"] else ""
        teile.append(f'<text x="{x0 + 6:.1f}" y="{cy + 4.5:.1f}" fill="var(--text-primary)" '
                     f'font-size="{SCHRIFT}" style="font-variant-numeric:tabular-nums">'
                     f'{hm_dauer(g["summe_dauer"])}{marke}</text>')

    teile.append(f'<line x1="{LABEL_W}" y1="{PAD_TOP}" x2="{LABEL_W}" '
                 f'y2="{PAD_TOP + len(gruppen) * ROW_H}" stroke="var(--baseline)" stroke-width="1"/>')
    ax = LABEL_W + (arbeit_sek / maxv * BAR_MAX if arbeit_sek else BAR_MAX)
    teile.append(f'<line x1="{ax:.1f}" y1="{PAD_TOP}" x2="{ax:.1f}" '
                 f'y2="{PAD_TOP + len(gruppen) * ROW_H}" stroke="var(--baseline)" '
                 f'stroke-width="1" stroke-dasharray="3 3"/>')
    teile.append("</svg>")
    return "\n".join(teile)


# --- Das Runden-Modell: die Schichten als Gantt über den Tag ----------------------------

def svg_schichten(schichten, runden_starts=(), runden_fristen=(), wechsel_sek=0):
    """DAS GANTT. Je FAHRER eine Zeile, seine Touren als Balken auf der TAGESACHSE (Uhrzeit).

    „Ich arbeite für die Planungen immer sehr stark VISUELL mit den GANTT-DIAGRAMMEN."
    (Betriebsleiter). Das ist die wichtigste Grafik des Dokuments – sie ist die einzige, die das
    Modell zeigt statt es zu behaupten. Vier Dinge stehen darin, die keine Tabelle zeigt:

    1. RUNDENFENSTER als Bänder im Hintergrund (Abfahrt → Frist beim Kunden). Sie sind das
       Lieferversprechen; alle Balken darin sind pünktlich.
    2. „AM KUNDEN" (volle Tourfarbe) vs. „LEER HEIM" (dieselbe Farbe, blass): Die Rückfahrt
       nach dem letzten Kunden ist KEINE Lieferzeit. Sie darf über die Frist hinausragen –
       das hat dem Kunden niemand versprochen. Wer die beiden Töne nicht trennt, sieht eine
       Fristverletzung, wo eine Heimfahrt ist.
    3. BELADEZEIT schraffiert: die Pause zwischen zwei Touren desselben Fahrers.
    4. Wo ein Balken RECHTS aus seinem Band herausläuft, kommt der Fahrer zu spät heim und
       startet die nächste Runde später (`spaet_heim`).

    Die x-Achse ist die UHRZEIT (die anderen Diagramme zeigen Dauern). Sie deckt 06:00–18:00
    ab und wächst mit, falls der Plan früher beginnt oder später endet – sonst liefe ein
    Balken lautlos aus der viewBox (derselbe Fehler wie seinerzeit bei svg_stacked).
    """
    # Breiter als die übrigen Diagramme (1000 statt 540): Es steht allein in einer Karte
    # über die volle Seitenbreite, nicht im zweispaltigen .charts-Raster. `.gantt svg` hat
    # min-width UND max-width = 1000px → Skalierungsfaktor exakt 1,0, die Schrift ist wirklich
    # 13 px. Bei schmalem Fenster scrollt die Karte, statt die Schrift zu stauchen.
    LABEL_W, BAR_MAX, VAL_W = 110, 780, 110
    ROW_H, PAD_TOP, AX_H = 30, 38, 28          # PAD_TOP: Platz für die Runden-Beschriftung
    breite = LABEL_W + BAR_MAX + VAL_W
    hoehe = PAD_TOP + max(1, len(schichten)) * ROW_H + AX_H

    t0, t1 = 6 * 3600, 18 * 3600
    for g in schichten:
        t0 = min(t0, g["start"])
        t1 = max(t1, g["ende"])
    for f in runden_fristen or ():
        t1 = max(t1, f)
    t0 = (t0 // 3600) * 3600
    t1 = -(-t1 // 3600) * 3600
    spanne = max(1, t1 - t0)

    def px(sek):
        return LABEL_W + (sek - t0) / spanne * BAR_MAX

    y_unten = PAD_TOP + max(1, len(schichten)) * ROW_H

    teile = [f'<svg viewBox="0 0 {breite} {hoehe}" width="100%" '
             f'style="max-width:{breite}px" role="img" font-family="inherit">',
             # Schraffur für die Beladezeit – eine Fläche, die keine Fahrt ist.
             '<defs><pattern id="belade" width="6" height="6" patternUnits="userSpaceOnUse" '
             'patternTransform="rotate(45)">'
             '<rect width="6" height="6" fill="var(--page)"/>'
             '<line x1="0" y1="0" x2="0" y2="6" stroke="var(--baseline)" stroke-width="2"/>'
             '</pattern></defs>']

    # 1. Die Rundenfenster – das Lieferversprechen, als Band hinter allem.
    for i, (rs, rf) in enumerate(zip(runden_starts or (), runden_fristen or ()), 1):
        x0, x1 = px(rs), px(rf)
        teile.append(
            f'<rect x="{x0:.1f}" y="{PAD_TOP - 20}" width="{max(1.0, x1 - x0):.1f}" '
            f'height="{y_unten - PAD_TOP + 20:.1f}" fill="var(--series-1)" opacity="0.07">'
            f'<title>Runde {i}: Abfahrt {hhmm(rs)}, beim Kunden bis {hhmm(rf)}</title></rect>')
        teile.append(f'<line x1="{x0:.1f}" y1="{PAD_TOP - 20}" x2="{x0:.1f}" y2="{y_unten}" '
                     f'stroke="var(--series-1)" stroke-width="1" stroke-dasharray="4 3" '
                     f'opacity="0.75"/>')
        # Die Frist: die Linie, die der Kunde sieht.
        teile.append(f'<line x1="{x1:.1f}" y1="{PAD_TOP - 20}" x2="{x1:.1f}" y2="{y_unten}" '
                     f'stroke="var(--series-1)" stroke-width="1" opacity="0.45"/>')
        if x1 - x0 >= 34:
            teile.append(f'<text x="{(x0 + x1) / 2:.1f}" y="{PAD_TOP - 8}" '
                         f'fill="var(--series-1)" font-size="{SCHRIFT_ACHSE}" '
                         f'text-anchor="middle">R{i} {hhmm(rs)}–{hhmm(rf)}</text>')

    # 2. Stundenraster (alle 2 h) + Uhrzeit-Achse
    stunde = t0
    while stunde <= t1:
        x = px(stunde)
        teile.append(f'<line x1="{x:.1f}" y1="{PAD_TOP}" x2="{x:.1f}" y2="{y_unten}" '
                     f'stroke="var(--grid)" stroke-width="1"/>')
        teile.append(f'<text x="{x:.1f}" y="{hoehe - 8}" fill="var(--muted)" '
                     f'font-size="{SCHRIFT_ACHSE}" text-anchor="middle" '
                     f'style="font-variant-numeric:tabular-nums">{hhmm(stunde)}</text>')
        stunde += 2 * 3600

    # 3. Je Fahrer eine Zeile
    for i, g in enumerate(schichten):
        cy = PAD_TOP + i * ROW_H + ROW_H / 2
        teile.append(f'<text x="0" y="{cy + 4.5:.1f}" fill="var(--text-secondary)" '
                     f'font-size="{SCHRIFT}">{html.escape(str(g["fahrer"])[:13])}</text>')
        # Nach Startzeit sortiert – nur so weiß man, welche Tour die LETZTE des Fahrers ist.
        touren_sortiert = sorted(g["touren"], key=lambda z: z["start"])
        for nr, z in enumerate(touren_sortiert):
            # Der letzte Kunde teilt die Tour: davor wird geliefert, danach fährt er leer heim.
            letzte = z.get("letzte_kunde")
            if letzte is None or letzte < z["start"] or letzte > z["ende"]:
                letzte = z["ende"]
            x0, xk, x1 = px(z["start"]), px(letzte), px(z["ende"])
            spaet = " · ⚠ zu spät heim" if z.get("spaet_heim") else ""
            tip = (f'Tour {z["tour_id"]} · Runde {z["runde"]} · '
                   f'ab {hhmm(z["start"])}, letzter Kunde {hhmm(letzte)}, '
                   f'zurück {hhmm(z["ende"])} · {z["kunden"]} Belieferungen · '
                   f'{z["km"]:.0f} km{spaet}')

            # DIE LUFT IM FENSTER – in EIGENER SPUR unter dem Balken.
            #
            # Sie stand vorher hinter dem blassen Heimfahrt-Balken und war damit unsichtbar:
            # gemessen 71 % der freien Zeit übermalt, bei 17 von 31 Touren vollständig. Und
            # ausgerechnet das ist die Frage, für die das Diagramm benutzt wird – „wo kann
            # ich noch einen außerplanmäßigen Kunden dazwischenschieben?". Ein Bild, das die
            # Antwort verdeckt, ist schlimmer als keins.
            frist = (runden_fristen[z["runde"] - 1]
                     if z.get("runde") and len(runden_fristen or ()) >= z["runde"] else None)
            if frist and frist > letzte:
                xf = px(frist)
                teile.append(
                    f'<rect x="{xk:.1f}" y="{cy + 10:.1f}" width="{max(1.5, xf - xk):.1f}" '
                    f'height="4" rx="2" fill="var(--ok)" opacity="0.75">'
                    f'<title>Tour {z["tour_id"]}: noch {hm_dauer(frist - letzte)} Luft im '
                    f'Fenster (letzter Kunde {hhmm(letzte)}, zugesagt bis {hhmm(frist)}) – '
                    f'hier passt ein außerplanmäßiger Kunde hinein.</title></rect>')

            # a) am Kunden – volle Farbe
            w_kunde = max(2.0, xk - x0)
            teile.append(
                f'<rect x="{x0:.1f}" y="{cy - 9:.1f}" width="{w_kunde:.1f}" height="18" '
                f'rx="3" fill="{html.escape(z["farbe"])}" stroke="var(--surface-1)" '
                f'stroke-width="1"><title>{html.escape(tip)}</title></rect>')
            # b) leer heim – dieselbe Farbe, blass. KEINE Lieferzeit.
            if x1 - xk > 0.8:
                teile.append(
                    f'<rect x="{xk:.1f}" y="{cy - 6:.1f}" width="{x1 - xk:.1f}" height="12" '
                    f'rx="2" fill="{html.escape(z["farbe"])}" opacity="0.3" '
                    f'stroke="{html.escape(z["farbe"])}" stroke-width="0.5" stroke-opacity="0.5">'
                    f'<title>Tour {z["tour_id"]}: leer zurück ins Depot, '
                    f'{hhmm(letzte)}–{hhmm(z["ende"])} ({hm_dauer(z["ende"] - letzte)})'
                    f'</title></rect>')
            # c) Beladezeit – NUR, wenn danach wirklich noch eine Tour kommt.
            #
            # Vorher stand hinter JEDER Tour ein Beladeblock, auch hinter der letzten des
            # Fahrers: 31 gemalte Beladezeiten bei 20 echten Übergängen. Der Mann geht nach
            # Hause; er lädt nicht für eine Runde, die er nicht fährt.
            if wechsel_sek and nr + 1 < len(touren_sortiert):
                xb = px(z["ende"] + wechsel_sek)
                if xb - x1 > 0.8:
                    teile.append(
                        f'<rect x="{x1:.1f}" y="{cy - 7:.1f}" width="{xb - x1:.1f}" '
                        f'height="14" fill="url(#belade)" stroke="var(--baseline)" '
                        f'stroke-width="0.5" stroke-opacity="0.5">'
                        f'<title>Beladezeit {hm_dauer(wechsel_sek)} – neu beladen für '
                        f'Tour {touren_sortiert[nr + 1]["tour_id"]} '
                        f'(Runde {touren_sortiert[nr + 1]["runde"]})</title></rect>')
            if w_kunde >= 22 and z["runde"]:
                teile.append(f'<text x="{x0 + w_kunde / 2:.1f}" y="{cy + 4:.1f}" fill="#fff" '
                             f'font-size="{SCHRIFT_ACHSE}" text-anchor="middle" '
                             f'style="pointer-events:none">R{z["runde"]}</text>')
        # Rechts: Arbeitstag (erste Abfahrt bis letzte Rückkehr) und wie oft er rausfährt.
        teile.append(f'<text x="{LABEL_W + BAR_MAX + 6:.1f}" y="{cy + 4.5:.1f}" '
                     f'fill="var(--text-primary)" font-size="{SCHRIFT}" '
                     f'style="font-variant-numeric:tabular-nums">'
                     f'{hm_dauer(g["arbeitstag"])} · {len(g["touren"])}×</text>')

    teile.append(f'<line x1="{LABEL_W}" y1="{PAD_TOP}" x2="{LABEL_W}" y2="{y_unten}" '
                 f'stroke="var(--baseline)" stroke-width="1"/>')
    teile.append("</svg>")
    legende = (
        '<div class="legende">'
        '<span><i style="background:var(--series-1);opacity:.14"></i>Rundenfenster '
        '(Abfahrt → Zusage beim Kunden)</span>'
        '<span><i style="background:var(--text-secondary)"></i>am Kunden (Lieferzeit)</span>'
        '<span><i style="background:var(--text-secondary);opacity:.3"></i>leer heim '
        '(darf über die Zusage hinaus)</span>'
        '<span><i class="hatch"></i>Beladezeit</span>'
        '</div>')
    return "\n".join(teile) + legende


def runden_abschnitt(runden, wechsel_sek):
    """Tabelle: was in jeder Runde passiert. Die Runde ist die Einheit des neuen Modells –
    nicht die Tour."""
    if not runden:
        return '<p class="lead">Keine Runden im Plan.</p>'
    trs = []
    for r in runden:
        name = f'Runde {r["runde"]}' if r["runde"] is not None else "ohne Runde"
        plan = hhmm(r["plan_start"]) if r["plan_start"] is not None else "–"
        trs.append(
            "<tr>"
            f'<td><b>{html.escape(name)}</b></td>'
            f'<td class="num">{plan}</td>'
            f'<td class="num">{r["belieferungen"]}</td>'
            f'<td class="num">{r["n_touren"]}</td>'
            f'<td class="num">{r["n_fahrer"]}</td>'
            f'<td class="num">{r["km"]:.1f} km</td>'
            f'<td class="num">{hhmm(r["von"] or 0)}–{hhmm(r["bis"] or 0)}</td>'
            "</tr>")
    tabelle = ('<table><thead><tr><th>Runde</th><th class="num">Start (Plan)</th>'
               '<th class="num">Belieferungen</th><th class="num">Touren</th>'
               '<th class="num">Fahrer</th><th class="num">Strecke</th>'
               '<th class="num">Tatsächlich</th></tr></thead><tbody>'
               + "".join(trs) + "</tbody></table>")
    # DIE VIER UHRZEITEN SIND ERFUNDEN – und daran hängt die ganze Rechnung.
    #
    # Sie setzen die Deadlines (Rückkehr ≤ nächster Rundenstart − Beladezeit), die Deadlines
    # entscheiden, welche Tour kurz sein muss, und daraus fällt die Fahrerzahl. Diese Seite
    # geht in den Betrieb. Wer den Tagesstart für abgestimmt hält, hält auch die Fahrerzahl
    # darüber für abgestimmt – und genau die ist die Zahl, über die verhandelt wird.
    return (f'<p class="lead">Runde <i>k</i> beliefert jeden Kunden mit Bedarf ≥ <i>k</i>. '
            f'Zwischen zwei Runden desselben Fahrers liegt die Beladezeit '
            f'({hm_dauer(wechsel_sek)}).</p>'
            f'<div class="hinweis"><b>Die Rundenzeiten bestimmen das Ergebnis.</b> '
            f'Sie legen fest, wie viel Zeit eine Runde hat und wer rechtzeitig zurück sein '
            f'muss – und damit die <b>Fahrerzahl</b>. Mit anderen Startzeiten kommt eine '
            f'andere Zahl heraus.</div>{tabelle}')


def schichten_abschnitt(schichten, runden_starts, offen_n=0, runden_fristen=(), wechsel_sek=0,
                        arbeit_sek=0):
    """Gantt + Tabelle je Fahrer – die Verkettung der Runden zu einem Arbeitstag.

    Die AUSLASTUNG steht hier und nirgends sonst: Sie gehört dem MENSCHEN, nicht der Tour.
    Ein Fahrer fährt bis zu vier Touren; „Tourdauer ÷ Arbeitstag" sagt über seinen Tag nichts
    (gemessen an derselben Datei: je Tour 44 %, je Fahrer 79 % – und vier Fahrer bei 98–100 %).
    """
    if not schichten:
        return ('<p class="lead">Keine Fahrer im Plan.</p>'
                '<p class="note">Der Plan stammt aus einem Lauf ohne Fahrer-Zuordnung '
                '(alte <code>tours.json</code>).</p>')
    trs = []
    for g in schichten:
        chips = "".join(
            f'<span class="tour-chip"><span class="sw" style="background:'
            f'{html.escape(z["farbe"])}"></span>R{z["runde"]} · Tour {z["tour_id"]} '
            f'{hhmm(z["start"])}–{hhmm(z["ende"])}</span>' for z in g["touren"])
        ausl = g["auslastung"]
        klasse = " teuer" if ausl >= 95 else ""
        trs.append(
            "<tr>"
            f'<td><b>{html.escape(str(g["fahrer"]))}</b></td>'
            f'<td><div class="bin-tours">{chips}</div></td>'
            f'<td class="num">{hhmm(g["start"])}–{hhmm(g["ende"])}</td>'
            f'<td class="num">{hm_dauer(g["arbeitstag"])}</td>'
            f'<td class="num">{hm_dauer(g["summe_dauer"])}</td>'
            f'<td class="num">{hm_dauer(g["leerlauf"])}</td>'
            f'<td class="num{klasse}">{ausl:.0f} %</td>'
            f'<td class="num">{g["belieferungen"]}</td>'
            "</tr>")
    tabelle = ('<table><thead><tr><th>Fahrer</th><th>Seine Runden</th>'
               '<th class="num">Von–Bis</th><th class="num">Arbeitstag</th>'
               '<th class="num">davon auf Tour</th><th class="num">Leerlauf</th>'
               '<th class="num">Auslastung</th>'
               '<th class="num">Belieferungen</th></tr></thead><tbody>'
               + "".join(trs) + "</tbody></table>")
    mehrfach = sum(1 for g in schichten if len(g["touren"]) > 1)
    schnitt = sum(g["auslastung"] for g in schichten) / len(schichten)
    anschlag = [g for g in schichten if g["auslastung"] >= 95]
    hinweis = ""
    if offen_n:
        hinweis = (f'<p class="note">{offen_n} Tour(en) haben keinen Fahrer – sie fehlen '
                   f'in dieser Darstellung.</p>')
    # Die Auslastung des MENSCHEN – nicht der Tour. Sie steht direkt neben der Fahrerzahl,
    # weil sie die Frage beantwortet, die als nächste kommt: „Und geht da noch was?"
    anschlag_txt = ""
    if anschlag:
        anschlag_txt = (
            f' <b class="teuer">{len(anschlag)} von {len(schichten)} sind am Anschlag '
            f'(≥ 95 %)</b>: '
            + ", ".join(f'{html.escape(str(g["fahrer"]))} {g["auslastung"]:.0f} %'
                        for g in sorted(anschlag, key=lambda g: -g["auslastung"]))
            + '. Bei denen geht nichts mehr dazu.')
    return (f'<p class="lead"><strong>{len(schichten)} Fahrer</strong> · '
            f'{mehrfach} davon fahren mehr als eine Runde · '
            f'Ø Auslastung <strong>{schnitt:.0f} %</strong> '
            f'(Arbeitstag ÷ {hm_dauer(arbeit_sek)}).{anschlag_txt}</p>'
            f'{svg_schichten(schichten, runden_starts, runden_fristen, wechsel_sek)}'
            f'{tabelle}{hinweis}'
            '<p class="note">Die Auslastung gehört dem <b>Menschen</b>, nicht der Tour: Ein '
            'Fahrer fährt bis zu vier Touren, „Tourdauer ÷ Arbeitstag" sagt über seinen Tag '
            'nichts. Arbeitstag = erste Abfahrt bis letzte Rückkehr; „Leerlauf" ist die Zeit '
            'dazwischen (Beladen, Warten auf das nächste Lieferfenster).</p>')


# --- DIE SCHWACHSTELLEN -----------------------------------------------------------------
#
# „Die Software ist nur die PLANUNGSHILFE. Sie soll SCHWACHSTELLEN AUFDECKEN und UMPLANUNGEN
#  möglich machen." (Betriebsleiter). Vier Abschnitte, vier Entscheidungen – jeder mit NAMEN und
# ZAHL, weil man über „ein paar Touren sind dünn" nicht verhandeln kann.
# Gerechnet wird nichts davon hier: alles kommt aus common/kennzahlen.py (EINE Quelle).

def annahmen_abschnitt(liste):
    """Ganz oben, vor jeder Zahl: die Stellschrauben, an denen sie hängen.

    Wer eine Fahrerzahl liest, soll wissen, WORAN sie hängt. Gemessen: eine Viertelstunde
    weniger für Runde 2 = zwei Fahrer mehr und gut 200 km. Das ist kein Detail, das ist der
    größte Hebel im ganzen Plan.

    SPRACHE: Diese Seite geht an die Betriebsleitung. Sie sagt, was ein Wert BEWIRKT – nicht,
    wie sicher er ist. Das kann nur sie beurteilen.
    """
    if not liste:
        return ""
    trs = "".join(
        "<tr>"
        f'<td><b>{html.escape(a["was"])}</b></td>'
        f'<td class="num">{html.escape(str(a["wert"]))}</td>'
        f'<td class="klein">{html.escape(a["hinweis"])}</td>'
        "</tr>" for a in liste)
    return (
        '<section class="card">'
        '<h2>Parameter dieses Laufs</h2>'
        '<p class="lead">Jede Kilometer- und Fahrerzahl in diesem Bericht hängt an den '
        'folgenden Werten. Ändert sich einer, ändert sich das Ergebnis. Was eine Änderung '
        'bringt und was sie kostet, steht weiter unten unter '
        '<b>„Parameteranalyse“</b>.</p>'
        '<table><thead><tr><th>Größe</th><th class="num">Wert</th>'
        f'<th>Was daran hängt</th></tr></thead><tbody>{trs}</tbody></table></section>')


def gelockerte_abschnitt(gelockert):
    """Kunden, deren Lieferzeit gegenüber der Rundenfrist ausgeweitet ist (`spielraum_min`).

    Diese Liste ist der Grund, warum daneben „keine gebrochene Zusage" stehen darf. Fehlt sie,
    ist der grüne Haken ungedeckt: Der Plan hält die Zusagen ein, WEIL sie vorher gelockert
    wurden – und niemand sieht mehr, bei wem.

    (Schon einmal trug knapp ein Drittel der Kundenliste so einen Spielraum, zusammen viele
    Stunden. Er entstand per Klick beim Umplanen; gesprochen hatte mit diesen Kunden niemand.)
    """
    if not gelockert:
        return ""
    summe = sum(e["spielraum_min"] for e in gelockert)
    trs = "".join(
        "<tr>"
        f'<td><b>{html.escape(str(e["name"]))}</b></td>'
        f'<td class="num">{html.escape(str(e["kundennr"]))}</td>'
        f'<td>{html.escape(str(e["adresse"]))}</td>'
        f'<td class="num">{", ".join(str(r) for r in e["runden"])}</td>'
        f'<td class="num"><b>{e["spielraum_min"]} min</b></td>'
        "</tr>" for e in gelockert)
    return (
        '<section class="card warn">'
        f'<h2>{len(gelockert)} Kunden mit ausgeweiteter Lieferzeit</h2>'
        f'<p class="lead">Diese Kunden werden später beliefert, als ihre Runde zusagt – '
        f'zusammen <b>{summe} Minuten</b> ({summe / 60:.1f} Stunden). Der Plan rechnet damit '
        f'und meldet dafür keinen Befund. Er gilt, solange diese Lieferzeiten mit den Kunden '
        f'abgestimmt sind.</p>'
        '<table><thead><tr><th>Kunde</th><th class="num">Kundennr</th><th>Adresse</th>'
        '<th class="num">Runden</th><th class="num">Ausweitung</th></tr></thead>'
        f'<tbody>{trs}</tbody></table></section>')


def nicht_machbar_abschnitt(eintraege, still=(), gelockert=()):
    """Die GEBROCHENEN ZUSAGEN. Groß und rot – oder gar nicht.

    Jede Zeile ist ein Kunde, dem eine Belieferung versprochen ist, die der Plan nicht
    einlöst. Das ist die einzige Liste hier, bei der „leer" die gute Nachricht ist.

    Und weil das so ist, darf sie nicht ungedeckt grün werden. Zwei Dinge können den grünen
    Haken aushöhlen:
      * `still` – Belieferungen, die im Plan FEHLEN, ohne dass der Solver sie gemeldet hätte
        (kennzahlen.stille_ausfaelle). Ohne diesen Abgleich stünde hier „alle Zusagen gehalten"
        über einem Plan, aus dem ein Kunde lautlos verschwunden ist.
      * `gelockert` – Kunden, deren Zusage vorher AUSGEWEITET wurde (`spielraum_min`). Der Plan
        hält sie dann ein, weil er sie sich selbst zurechtgelegt hat. Der grüne Kasten muss das
        sagen, sonst liest ihn jeder als „alles im Zeitfenster".
    """
    if still:
        trs = "".join(
            "<tr>"
            f'<td><b>{html.escape(str(e["name"]))}</b></td>'
            f'<td class="num">{e["runde"]}</td>'
            f'<td>{html.escape(str(e["grund"]))}</td>'
            "</tr>" for e in still)
        return (
            '<section class="blocker">'
            f'<h2>⚠ {len(still)} Belieferung(en) fehlen ohne Meldung im Plan</h2>'
            '<p>Diese Lieferungen stehen weder in einer Tour noch unter „nicht zugeordnet". '
            'Der Plan ist <b>in sich widersprüchlich</b> – ein Kunde wird in einer früheren '
            'und einer späteren Runde beliefert, aber nicht dazwischen. <b>Diesen Zahlen ist '
            'nicht zu trauen, bis das geklärt ist.</b></p>'
            '<table><thead><tr><th>Kunde</th><th class="num">Runde</th><th>Befund</th></tr>'
            f'</thead><tbody>{trs}</tbody></table></section>')
    if not eintraege:
        # DER GRÜNE HAKEN MUSS SAGEN, WORAUF ER STEHT. Sind Zusagen ausgeweitet, hält der Plan
        # sie ein, weil sie ausgeweitet wurden – das gehört in denselben Satz, nicht drei
        # Abschnitte weiter unten.
        zusatz = ""
        if gelockert:
            summe = sum(e["spielraum_min"] for e in gelockert)
            zusatz = (f' Bei <b>{len(gelockert)} Kunden</b> ist die Lieferzeit dafür '
                      f'ausgeweitet (zusammen {summe} Minuten) – siehe die Liste unten.')
        return ('<section class="card ok"><h2>✔ Alle Belieferungen sind machbar</h2>'
                '<p class="lead">Jeder Kunde bekommt in jeder Runde, für die er bezahlt, '
                'seine Lieferung innerhalb des zugesagten Fensters. Keine gebrochene Zusage – '
                'und keine Belieferung, die unbemerkt aus dem Plan gefallen wäre '
                f'(Soll/Ist geprüft).{zusatz}</p></section>')
    trs = "".join(
        "<tr>"
        f'<td><b>{html.escape(str(e["name"]))}</b></td>'
        f'<td>{html.escape(str(e["adresse"]))}</td>'
        f'<td class="num">{e["runde"] if e["runde"] is not None else "–"}</td>'
        f'<td>{html.escape(str(e["grund"]))}</td>'
        "</tr>" for e in eintraege)
    kunden = len({e["ref_key"] for e in eintraege})
    return (
        '<section class="blocker">'
        f'<h2>⚠ {len(eintraege)} zugesagte Belieferungen sind nicht machbar</h2>'
        f'<p>Betrifft <b>{kunden} Kunden</b>. Jede Zeile ist eine Lieferung, für die der '
        f'Kunde bezahlt und die dieser Plan <b>nicht einhält</b>. Mögliche Maßnahmen: die '
        f'Zusage dieser Runde verschieben, den Kunden in eine andere Runde legen oder den '
        f'Spielraum mit dem Kunden abstimmen.</p>'
        '<table><thead><tr><th>Kunde</th><th>Adresse</th><th class="num">Runde</th>'
        f'<th>Warum nicht</th></tr></thead><tbody>{trs}</tbody></table></section>')


def teure_abschnitt(touren, max_kunden):
    """Zu teure Kunden: Touren mit ganz wenigen Kunden, weil die zu weit draußen liegen.

    Die Kennzahl ist **km je Kunde**, nicht die Streckenlänge – eine 145-km-Tour mit
    24 Kunden ist billig, eine 50-km-Tour mit EINEM Kunden ist es nicht."""
    if not touren:
        return (f'<p class="lead">Keine Tour hat {max_kunden} oder weniger Belieferungen – '
                f'es gibt in diesem Plan keinen auffällig teuren Ausreißer.</p>')
    trs = []
    for z in touren:
        # Trenner „ · “, NICHT „, “: Die Kundennamen ENTHALTEN Kommas („MUSTERMANN, MAX“ ist
        # EIN Kunde, Nachname + Vorname). Mit Komma getrennt zählt der Leser bei einer Tour
        # mit 5 Kunden sieben Namen und traut der Tabelle nicht mehr.
        namen = " · ".join(str(n) for n in z["kundennamen"])
        trs.append(
            "<tr>"
            f'<td><span class="sw" style="background:{html.escape(z["farbe"])}"></span>'
            f'Tour {z["tour_id"]}</td>'
            f'<td class="num">{z["runde"] if z["runde"] is not None else "–"}</td>'
            f'<td>{html.escape(str(z["fahrer"] or "–"))}</td>'
            f'<td class="num">{z["kunden"]}</td>'
            f'<td class="num">{z["km"]:.1f} km</td>'
            f'<td class="num teuer">{z["km_je_kunde"]:.1f} km</td>'
            f'<td class="klein">{html.escape(namen)}</td>'
            "</tr>")
    schnitt = sum(z["km_je_kunde"] for z in touren) / len(touren)
    return (
        f'<p class="lead"><strong>{len(touren)} Touren</strong> haben {max_kunden} oder '
        f'weniger Belieferungen – im Schnitt <strong>{schnitt:.0f} km je Kunde</strong>. '
        f'Diese Kunden liegen weit außerhalb: Der Wagen fährt weit und lädt wenig ab. '
        f'<b>Sie sind Gegenstand einer Abstimmung</b> – Liefergebühr, andere Runde oder '
        f'seltenere Belieferung.</p>'
        '<table><thead><tr><th>Tour</th><th class="num">Runde</th><th>Fahrer</th>'
        '<th class="num">Kunden</th><th class="num">Strecke</th>'
        '<th class="num">km je Kunde</th><th>Wer das ist</th></tr></thead><tbody>'
        + "".join(trs) + "</tbody></table>"
        '<p class="note">„km je Kunde" ist die Kennzahl, nicht die Streckenlänge: Eine lange '
        'Tour mit 24 Kunden ist billig, eine kurze mit einem Kunden nicht.</p>')


def teure_kunden_abschnitt(kunden, km_gesamt):
    """WELCHER KUNDE teuer ist – nicht welche Tour.

    Die Tour ist das Symptom, der Kunde die Ursache. Und der Unterschied ist erheblich: Ein
    PREMIUM-Kunde (bedarf 4) weit draußen wird VIERMAL AM TAG angefahren. Er steht dann in
    vier verschiedenen Touren und fällt in keiner besonders auf – aber er kostet das
    Vierfache. Erst die Umlage je Kunde macht ihn sichtbar.
    """
    if not kunden:
        return ('<p class="lead">Kein Kunde kostet auffällig viel Strecke am Tag.</p>')
    trs = []
    for e in kunden:
        anteil = (e["km"] / km_gesamt * 100) if km_gesamt else 0
        premium = ' <span class="tag tag-premium">Premium</span>' if e["belieferungen"] >= 3 else ""
        trs.append(
            "<tr>"
            f'<td><b>{html.escape(str(e["name"]))}</b>{premium}</td>'
            f'<td class="klein">{html.escape(str(e["adresse"]))}</td>'
            f'<td class="num">{e["belieferungen"]}×</td>'
            f'<td class="num teuer">{e["km"]:.0f} km</td>'
            f'<td class="num">{e["km_je_lieferung"]:.0f} km</td>'
            f'<td class="num">{anteil:.1f} %</td>'
            "</tr>")
    summe = sum(e["km"] for e in kunden)
    anteil_ges = (summe / km_gesamt * 100) if km_gesamt else 0
    prem = [e for e in kunden if e["belieferungen"] >= 3]
    hinweis = ""
    if prem:
        hinweis = (
            f' <b>Der Kunde mit dem höchsten Streckenanteil wird mehrfach täglich '
            f'beliefert:</b> {html.escape(str(prem[0]["name"]))} wird '
            f'{prem[0]["belieferungen"]}× am Tag beliefert und verursacht dabei '
            f'{prem[0]["km"]:.0f} km.')
    return (
        f'<p class="lead"><strong>{len(kunden)} Kunden verursachen '
        f'{anteil_ges:.0f} % der gesamten Tagesstrecke</strong> ({summe:.0f} von '
        f'{km_gesamt:.0f} km).{hinweis}</p>'
        '<table><thead><tr><th>Kunde</th><th>Adresse</th>'
        '<th class="num">Lieferungen</th><th class="num">km am Tag</th>'
        '<th class="num">je Lieferung</th><th class="num">Anteil</th>'
        '</tr></thead><tbody>' + "".join(trs) + "</tbody></table>"
        '<p class="note">Umlage: Jede Belieferung trägt ihren Anteil an der Tour, in der sie '
        'gefahren wird (Tour-km ÷ Belieferungen der Tour). Das ist nicht der echte Umweg, aber '
        'eine faire Zurechnung, die man dem Kunden erklären kann.</p>')


class _MetaAlsConfig:
    """Eine tours.json-meta so anreichen, wie stand.zusagen_diff() eine config erwartet.

    Der Vergleich ist hier PLAN gegen LISTE (nicht Formular gegen Liste wie in der GUI): Das
    exportierte Dashboard hat kein Formular – es hat nur den Plan, den es zeigt. Und genau der
    ist der ehrliche Prüfstein: Passen die Vorschläge zu DIESEM Plan?
    """

    def __init__(self, meta: dict):
        m = meta or {}
        self.RUNDEN_STARTS_SEK = [int(x) for x in (m.get("runden_starts_sek") or [])]
        self.RUNDEN_FRISTEN_SEK = [int(x) for x in (m.get("runden_fristen_sek") or [])]
        for feld, attr in (("wechselzeit_sek", "WECHSELZEIT_SEK"),
                           ("haltezeit_sek", "HALTEZEIT_SEK"),
                           ("arbeitszeit_sek", "ARBEITSZEIT_SEK"),
                           ("rueckkehr_modus", "RUECKKEHR_MODUS"),
                           ("prio_anteil", "PRIO_ANTEIL"),
                           ("prio_quelle", "PRIO_QUELLE"),
                           ("leerlauf_gewicht", "LEERLAUF_GEWICHT")):
            # Fehlt das Feld im Plan (ältere tours.json), wird NICHTS behauptet: zusagen_diff
            # überspringt Attribute, die None sind. Eine erfundene Warnung wäre schlimmer als
            # keine.
            setattr(self, attr, m.get(feld))


def verbesserungen_abschnitt(pfad=None, plan_meta=None):
    """DIE ENTSCHEIDUNGSLISTE für die Betriebsleitung.

    Das ist der Zweck der ganzen Software: Nicht EINEN Plan ausspucken, sondern zeigen,
    WAS DIE ZUSAGEN KOSTEN – damit die Leitung entscheiden kann. Jede Zeile ist eine
    Entscheidung, die ihr gehört: was sie bringt, was sie kostet, und die Frage, die dafür
    beantwortet werden muss.

    Gerechnet wird das von scripts/verbesserungen.py (alle Varianten mit DEMSELBEN Zeitlimit
    wie die Grundlinie – sonst misst man den Solver und nicht den Parameter).

    plan_meta: die meta des Plans, NEBEN dem dieser Kasten steht. Sie ist der Prüfstein.

    WARUM DAS NÖTIG IST: Die Datei entsteht NUR beim Knopf „🔎 Verbesserungen suchen“
    (14 Solverläufe). Das normale ▶ Berechnen liest sie bloß und schreibt sie nie. Wer also
    an einer Zusage dreht und neu rechnet, bekommt einen anderen Plan – und daneben eine
    Entscheidungsliste zu den ALTEN Zusagen, mit einer Grundlinie (Fahrerzahl und Kilometer),
    die zu dem Plan über ihr gar nicht gehört. Mit heutigem Datum darunter. Die GUI warnt
    davor längst (app_gui._verbesserungen_veraltet); das exportierte Dashboard – das, was im
    Betrieb gelesen wird – tat es nicht.
    """
    import json as _json
    pfad = Path(pfad) if pfad else (_REPO / "output" / "verbesserungen.json")
    if not pfad.exists():
        return ('<section class="card"><h2>Parameteranalyse</h2>'
                '<p class="lead">Noch nicht gerechnet. Der Knopf <b>„Verbesserungen suchen“</b> '
                'im Bereich <b>Zusagen</b> rechnet die Parameter durch und legt hier eine '
                'Entscheidungsliste ab: Wirkung, Kosten und Voraussetzung jeder '
                'Änderung.</p></section>')
    try:
        d = _json.loads(pfad.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return ""

    # Gehört diese Liste überhaupt zu dem Plan, neben dem sie steht?
    veraltet = ""
    if plan_meta:
        from common import stand as _stand
        abw = _stand.zusagen_diff(d.get("parameter") or {}, _MetaAlsConfig(plan_meta))
        if abw:
            zeilen = "".join(
                f"<tr><td>{html.escape(a['name'])}</td>"
                f"<td class='num'>{html.escape(str(a['im_plan']))}</td>"
                f"<td class='num'>{html.escape(str(a['jetzt']))}</td></tr>" for a in abw)
            veraltet = (
                '<p class="warn"><b>⚠ Diese Liste gehört zu anderen Zusagen als der Plan '
                'oben.</b> Sie wurde nicht neu gerechnet, seit die Zusagen geändert wurden – '
                'die Grundlinie und alle Zahlen darunter beziehen sich auf die linke Spalte. '
                'Vor einer Entscheidung: <b>„🔎 Verbesserungen suchen“</b> erneut laufen '
                'lassen.</p>'
                '<table><thead><tr><th>Parameter</th><th class="num">in dieser Liste</th>'
                f'<th class="num">im Plan oben</th></tr></thead><tbody>{zeilen}</tbody></table>')

    basis = d.get("grundlinie") or {}
    vor = [v for v in (d.get("vorschlaege") or [])
           if v.get("d_fahrer", 0) < 0 or v.get("d_unmoeglich", 0) < 0]
    rest = [v for v in (d.get("vorschlaege") or []) if v not in vor]

    if not vor:
        kopf = ('<p class="lead">Kein Vorschlag spart einen Fahrer oder macht einen Kunden '
                'erreichbar. <b>Der Plan ist an den heutigen Zusagen ausgereizt</b> – wer '
                'weniger Fahrer will, muss an den Zusagen selbst drehen.</p>')
        trs_gut = ""
    else:
        kopf = (f'<p class="lead"><b>{len(vor)} Änderungen mit Wirkung.</b> Jede ist eine '
                f'<b>Entscheidung</b> – die Planung rechnet nur aus, was sie kostet. '
                f'Grundlinie: <b>{basis.get("fahrer")} Fahrer · '
                f'{basis.get("km")} km · {basis.get("unmoeglich")} unmöglich</b>.</p>')
        zeilen = []
        for v in vor:
            nutzen = []
            if v["d_fahrer"] < 0:
                nutzen.append(f'<b>{-v["d_fahrer"]} Fahrer weniger</b>')
            if v["d_unmoeglich"] < 0:
                nutzen.append(f'<b>{-v["d_unmoeglich"]} Kunde(n) mehr erreichbar</b>')
            # Negative Kilometer sind KEIN Preis, sondern ein zweiter Gewinn. „kostet −255 km“
            # liest sich wie ein Fehler und untergräbt die Tabelle, auf die alles ankommt.
            if v["d_km"] < 0:
                nutzen.append(f'<b>{-v["d_km"]} km weniger</b>')
                preis = '<span class="gut">nichts</span>'
            else:
                preis = f'{v["d_km"]:+d} km'
            zeilen.append(
                '<tr>'
                f'<td><b>{html.escape(str(v["titel"]))}</b>'
                f'<div class="klein">{html.escape(str(v["was"]))}</div></td>'
                f'<td class="gut">{" · ".join(nutzen)}</td>'
                f'<td class="num">{preis}</td>'
                f'<td class="klein"><b>{html.escape(str(v["frage"]))}</b></td>'
                '</tr>')
        trs_gut = ('<table><thead><tr><th style="width:32%">Änderung</th>'
                   '<th>Wirkung</th><th class="num">Kosten</th>'
                   '<th style="width:28%">Voraussetzung</th>'
                   '</tr></thead><tbody>'
                   + "".join(zeilen) + '</tbody></table>')

    # Auch das, was NICHTS bringt, ist eine Aussage – sonst probiert es jemand ein zweites Mal.
    trs_rest = ""
    if rest:
        zeilen = "".join(
            '<tr>'
            f'<td>{html.escape(str(v["titel"]))}</td>'
            f'<td class="num">{v["ist"]["fahrer"]}</td>'
            f'<td class="num">{v["d_km"]:+d} km</td>'
            f'<td class="num">{v["ist"]["unmoeglich"]}</td>'
            '</tr>' for v in rest)
        trs_rest = (
            '<details><summary>Was <b>nichts</b> bringt (auch das ist ein Ergebnis)</summary>'
            '<table><thead><tr><th>Geprüft</th><th class="num">Fahrer</th>'
            '<th class="num">km</th><th class="num">unmöglich</th></tr></thead>'
            f'<tbody>{zeilen}</tbody></table></details>')

    stand = html.escape(str(d.get("gerechnet_am", "")))
    sek = d.get("sekunden_je_variante")
    return (
        '<section class="card"><h2>Parameteranalyse</h2>'
        # Die Warnung steht VOR den Zahlen. Darunter läse man erst die falsche Grundlinie und
        # erführe danach, dass sie nicht gilt – das ist keine Warnung, das ist eine Fußnote.
        + veraltet + kopf + trs_gut + trs_rest
        + f'<p class="note">Gerechnet am {stand}, je Variante {sek} s – Grundlinie mit '
          f'demselben Limit, sonst misst man den Solver statt den Parameter. Für die '
          f'endgültige Zahl den gewählten Parametersatz mit vollem Zeitlimit neu rechnen.'
          f'</p></section>')


def einzeltour_abschnitt(eintraege):
    """EIN GANZER MENSCH FÜR EINE EINZIGE TOUR – der teuerste Befund dieser Seite.

    Der Betriebsleiter hat ihn selbst gefunden, indem er auf den Gantt sah – die App hat ihn nicht
    gezeigt: „beide Fahrer würden nur diese eine Tour fahren und hätten sonst nichts."

    Es ist kein Regelbruch. Der Plan ist fahrbar, die Zusagen halten, `schichtplan_pruefen`
    meldet zu Recht nichts. Er kostet nur einen ganzen Fahrertag – und ausgerechnet die
    Kennzahl, die das zeigen sollte, meldet für diesen Menschen **0:00 h Leerlauf**, weil sie
    die Zeit ZWISCHEN Touren misst und es bei einer Tour kein Dazwischen gibt.

    Was hier bewusst NICHT steht: wie viele Kilometer der Wegfall spart. Seine Stopps muss
    jemand anders übernehmen, und was dieser Umweg kostet, hängt an der Straße – nicht an
    dieser Datei. Eine Zahl, die hier gut aussähe und niemand nachrechnen kann, wäre genau
    die Sorte Zahl, gegen die dieses Projekt gebaut ist.
    """
    if not eintraege:
        return ('<p class="lead">Kein Fahrer fährt heute nur eine einzige Tour – '
                'jeder ist mehrfach unterwegs.</p>')
    trs = "".join(
        "<tr>"
        f'<td><b>{html.escape(str(e["fahrer"]))}</b></td>'
        f'<td class="num">Tour {e["tour_id"]}</td>'
        f'<td class="num">{e["runde"]}</td>'
        f'<td class="num">{e["kunden"]}</td>'
        f'<td class="num">{hhmm(e["start"])}–{hhmm(e["ende"])}</td>'
        f'<td class="num">{e["km"]:.0f} km</td>'
        f'<td class="num teuer">{e["auslastung"]:.0f} %</td>'
        f'<td>{e["andere_touren"]} Touren in Runde {e["runde"]}, '
        f'zusammen {hm_dauer(e["andere_luft"])} Luft</td>'
        "</tr>" for e in eintraege)
    n = len(eintraege)
    return (
        f'<p class="lead"><strong>{n} Fahrer</strong> {"fährt" if n == 1 else "fahren"} heute '
        f'<b>nur eine einzige Tour</b> und {"hat" if n == 1 else "haben"} sonst nichts – '
        f'{"ein ganzer Fahrertag" if n == 1 else f"{n} ganze Fahrertage"} für '
        f'{"eine Tour" if n == 1 else "je eine Tour"}. Lassen sich diese Stopps auf die anderen '
        f'Touren derselben Runde verteilen, wird der Mensch frei – die übrigen sind dafür länger '
        f'unterwegs.</p>'
        '<table><thead><tr><th>Fahrer</th><th class="num">fährt nur</th>'
        '<th class="num">Runde</th><th class="num">Stopps</th><th class="num">unterwegs</th>'
        '<th class="num">km</th><th class="num">Auslastung</th>'
        '<th>Luft in den anderen Touren</th></tr></thead>'
        f'<tbody>{trs}</tbody></table>'
        '<p class="note">Die letzte Spalte ist die Zeit, die in den Lieferfenstern der '
        '<b>anderen</b> Touren derselben Runde noch frei ist – eine <b>Obergrenze</b>, keine '
        'Zusage: Jeder umgehängte Stopp kostet zusätzlich die Anfahrt, und er darf die Zusagen '
        'seiner neuen Tour <b>und deren Folgetouren</b> nicht reißen. Ob es wirklich aufgeht, '
        'rechnet die Planung aus – Rechtsklick auf die Tour, <b>„auflösen und verteilen“</b>.</p>')


def luecken_abschnitt(daten):
    """Die LÜCKEN – wo im Tag noch Platz für Nachbestellungen ist.

    Lücke = Frist der Runde − Ankunft beim LETZTEN KUNDEN. NICHT „Frist − Heimkehr": Der
    Wagen darf nach der Frist leer heimfahren, diese Zeit steht keinem Kunden zur Verfügung.
    Wer so rechnet, meldet freie Kapazität, wo der Wagen schon auf der Autobahn ist."""
    runden, touren = daten["runden"], daten["touren"]
    if not runden:
        return '<p class="lead">Keine Runden im Plan – keine Lücken zu berechnen.</p>'
    trs = []
    for g in runden:
        eng = ([z for z in touren if z["runde"] == g["runde"]] or [None])
        engste = min((z for z in eng if z), key=lambda z: z["luecke"], default=None)
        eng_txt = (f'Tour {engste["tour_id"]} ({hm_dauer(engste["luecke"])})'
                   if engste else "–")
        verletzt = (f'<span class="sync-flag">⚠ {len(g["verletzt"])} über der Zusage</span>'
                    if g["verletzt"] else "–")
        trs.append(
            "<tr>"
            f'<td><b>Runde {g["runde"]}</b></td>'
            f'<td class="num">{hhmm(g["frist"])}</td>'
            f'<td class="num">{g["touren"]}</td>'
            f'<td class="num frei">{hm_dauer(g["frei"])}</td>'
            f'<td class="num">{hm_dauer(g["frei"] // g["touren"]) if g["touren"] else "–"}</td>'
            f'<td>{eng_txt}</td>'
            f'<td>{verletzt}</td>'
            "</tr>")
    beste = max(runden, key=lambda g: g["frei"])
    return (
        f'<p class="lead">Insgesamt <strong>{hm_dauer(daten["summe"])}</strong> freie Zeit '
        f'in den Lieferfenstern – <b>hier passen außerplanmäßige Bestellungen hinein</b>. '
        f'Am meisten Platz ist in <strong>Runde {beste["runde"]}</strong> '
        f'({hm_dauer(beste["frei"])}).</p>'
        '<table><thead><tr><th>Runde</th><th class="num">Zusage</th>'
        '<th class="num">Touren</th><th class="num">freie Zeit</th>'
        '<th class="num">Ø je Tour</th><th>engste Tour</th><th></th>'
        '</tr></thead><tbody>' + "".join(trs) + "</tbody></table>"
        '<p class="note">Lücke = <b>Zusage der Runde − Ankunft beim letzten Kunden</b>. '
        'Bewusst <b>nicht</b> „Zusage − Heimkehr": Der Wagen darf nach der Zusage leer '
        'heimfahren – diese Zeit ist die Rückfahrt, keine Lücke, und steht keinem Kunden '
        'zur Verfügung. Die „engste Tour" hat den kleinsten Puffer: Sie kippt als erste, '
        'wenn etwas dazukommt.</p>')


def spaet_abschnitt(bilanz, wechsel_sek):
    """Die SPÄT-HEIMKEHRER – der Preis des weichen Rückkehr-Modus, in Minuten.

    Drei verschiedene Wirkungen, die NICHT in einen Topf gehören: echter Verzug in der
    Folgerunde, übersprungene Runde, folgenlos (letzte Tour des Tages). Alle gleich rot zu
    melden wäre Alarm-Rauschen – und wer einmal umsonst gewarnt wurde, glaubt der Liste
    beim nächsten Mal nicht mehr."""
    befunde = bilanz["befunde"]
    if not befunde:
        return ('<p class="lead">✔ Kein Fahrer kommt zu spät für den nächsten Rundenstart. '
                'Alle sind rechtzeitig zurück, beladen und wieder auf der Straße.</p>')
    label = {"verzug": '<span class="tag tag-crit">Verzug</span>',
             "uebersprungen": '<span class="tag tag-premium">Runde ausgelassen</span>',
             "ohne_folge": '<span class="muted">ohne Folge</span>'}
    trs = []
    for e in befunde:
        if e["wirkung"] == "verzug":
            # Unter einer Minute ist Sekundenrauschen des Solvers, keine Planungsaussage:
            # „startet 09:30 statt 09:30" (bei 42 s Verzug) liest sich wie ein Fehler, und
            # „+1 min" wäre schlicht aufgerundet. Beides sagt man besser geradeheraus.
            if e["verzug"] >= 60:
                folge = (f'Tour {e["folge_tour"]} (R{e["folge_runde"]}) startet '
                         f'{hhmm(e["folge_start"])} statt {hhmm(e["folge_plan"])} · '
                         f'{e["folge_kunden"]} Kunden')
                kosten = f'<b class="teuer">+{e["verzug"] // 60} min</b>'
            else:
                folge = (f'Tour {e["folge_tour"]} (R{e["folge_runde"]}) startet '
                         f'{e["verzug"]} s später als geplant · {e["folge_kunden"]} Kunden')
                kosten = f'<span class="muted">+{e["verzug"]} s</span>'
        elif e["wirkung"] == "uebersprungen":
            folge = (f'fährt Runde {e["folge_runde"]} erst um {hhmm(e["folge_start"])} – '
                     f'Runde {(e["runde"] or 0) + 1} lässt er aus')
            kosten = "–"
        else:
            folge = "keine weitere Tour an diesem Tag"
            kosten = "–"
        trs.append(
            "<tr>"
            f'<td><span class="sw" style="background:{html.escape(e["farbe"])}"></span>'
            f'Tour {e["tour_id"]}</td>'
            f'<td class="num">{e["runde"]}</td>'
            f'<td>{html.escape(str(e["fahrer"] or "–"))}</td>'
            f'<td class="num">{hhmm(e["ende"])}</td>'
            f'<td class="num">{hhmm(e["bereit"])}</td>'
            f'<td>{label[e["wirkung"]]}</td>'
            f'<td class="klein">{html.escape(folge)}</td>'
            f'<td class="num">{kosten}</td>'
            "</tr>")
    kern = (
        f'<p class="lead"><strong>{bilanz["gesamt"]} Touren</strong> kommen zu spät zurück, '
        f'um die nächste Runde pünktlich zu starten. Spürbar (≥ 1 min) sind davon '
        f'<strong>{bilanz["spuerbar"]}</strong> – zusammen '
        f'<strong>{hm_dauer(bilanz["verzug_summe"])} Verzug</strong> in den Folgerunden, '
        f'schlimmster Fall <strong>{bilanz["verzug_max"] // 60} min</strong>. '
        f'{bilanz["unter_minute"]} liegen unter einer Minute (Sekundenrauschen), '
        f'{bilanz["uebersprungen"]} lassen die nächste Runde aus, {bilanz["ohne_folge"]} '
        f'haben danach ohnehin frei.</p>')
    return (
        kern +
        '<table><thead><tr><th>Tour</th><th class="num">Runde</th><th>Fahrer</th>'
        '<th class="num">zurück</th><th class="num">bereit</th><th>Wirkung</th>'
        '<th>Was daraus folgt</th><th class="num">Kosten</th></tr></thead><tbody>'
        + "".join(trs) + "</tbody></table>"
        f'<p class="note">Ein Fahrer, der spät heimkommt, <b>fällt nicht aus</b> – er fährt '
        f'die nächste Runde nur später los und schafft dort weniger. „bereit" = Heimkehr + '
        f'Beladezeit ({hm_dauer(wechsel_sek)}). <b>Das ist der Preis des Rückkehr-Modus:</b> '
        f'Müsste jeder Wagen zur Zusage im Hof stehen, wären alle pünktlich – aber der Plan '
        f'bräuchte mehr Fahrer. Diese {hm_dauer(bilanz["verzug_summe"])} sind die Zahl, die '
        f'man dagegen hält.</p>')


def warnbox(befunde):
    """meta.schichtplan_befunde – ist die Liste nicht leer, ist der Plan NICHT fahrbar.
    Dann steht das ganz oben und rot, nicht im Kleingedruckten. Leer: gar nichts."""
    if not befunde:
        return ""
    punkte = "".join(f"<li>{html.escape(str(b))}</li>" for b in befunde)
    return ('<section class="blocker"><h2>⚠ Dieser Plan ist nicht fahrbar</h2>'
            '<p>Die Verkettung der Runden zu Fahrer-Schichten geht nicht auf:</p>'
            f'<ul>{punkte}</ul></section>')


def fahrer_abschnitt(gruppen, arbeit_sek):
    """Diagramm + Tabelle je Fahrer. Ohne Zuordnung ein Hinweis statt einer leeren Karte."""
    echte = [g for g in gruppen if g["zugeordnet"]]
    if not echte:
        return ('<p class="lead">Noch keine Fahrer zugeordnet.</p>'
                '<p class="note">Im Programm unter <b>Überblick → Fahrer → „Fahrer '
                'vorschlagen…“</b>: Das bündelt die Touren zu Schichten (ein Fahrer fährt '
                'mehrere nacheinander) und trägt die Namen an den Fahrzeugen ein. Die '
                'Bündelung oben zeigt, wie viele Fahrer dafür nötig wären.</p>')

    offen = [g for g in gruppen if not g["zugeordnet"]]
    trs = []
    for g in echte:
        touren = ", ".join(f'<span class="tour-chip">Tour {t["tour_id"]} '
                           f'{hhmm(t["start"])}–{hhmm(t["ende"])}</span>' for t in g["touren"])
        warnung = ""
        if g["konflikte"]:
            paare = ", ".join(f"Tour {a} ↔ Tour {b}" for a, b in g["konflikte"])
            warnung = f'<span class="sync-flag">⚠ Zeitüberschneidung: {html.escape(paare)}</span>'
        elif g.get("kapazitaet_sek", arbeit_sek) \
                and g["summe_dauer"] > g.get("kapazitaet_sek", arbeit_sek):
            # Gegen SEINE Kapazität, nicht gegen den Standardtag (siehe baue_html).
            warnung = (f'<span class="sync-flag">⚠ über seiner Kapazität '
                       f'({hm_dauer(g.get("kapazitaet_sek", arbeit_sek))})</span>')
        kapa = g.get("kapazitaet_sek", arbeit_sek)
        kapa_text = hm_dauer(kapa) + ("" if g.get("eigene_kapazitaet") else " (Standard)")
        trs.append(
            "<tr>"
            f'<td>{html.escape(g["name"])}</td>'
            f'<td>{touren}</td>'
            f'<td class="num">{hhmm(g["start"])}–{hhmm(g["ende"])}</td>'
            f'<td class="num">{hm_dauer(g["summe_dauer"])}</td>'
            f'<td class="num">{kapa_text}</td>'
            f'<td class="num">{g["auslastung"]:.0f} %</td>'
            f"<td>{warnung}</td></tr>")

    tabelle = ('<table><thead><tr><th>Fahrer</th><th>Touren</th><th class="num">Von–Bis</th>'
               '<th class="num">Arbeitszeit</th><th class="num">Kapazität</th>'
               '<th class="num">Auslastung</th><th></th>'
               '</tr></thead><tbody>' + "".join(trs) + "</tbody></table>")
    hinweis = ""
    if offen:
        n = sum(len(g["touren"]) for g in offen)
        hinweis = (f'<p class="note">{n} Tour(en) haben noch keinen Fahrer – sie fehlen im '
                   f'Diagramm.</p>')
    return (f'<p class="lead">{len(echte)} Fahrer · '
            f'Ø Auslastung {sum(g["auslastung"] for g in echte) / len(echte):.0f} % '
            f'(gestrichelte Linie = Arbeitstag {hm_dauer(arbeit_sek)})</p>'
            f'{svg_fahrer(echte, arbeit_sek)}{tabelle}{hinweis}')


def kpi_kachel(wert, label):
    return (f'<div class="kpi"><div class="kpi-wert">{html.escape(str(wert))}</div>'
            f'<div class="kpi-label">{html.escape(label)}</div></div>')


def fahrer_buendelung(zeilen, arbeit_sek):
    """HTML-Abschnitt: Wie viele Fahrer reichen, wenn ein Fahrer mehrere Touren
    hintereinander fährt? Rechnerische Untergrenze + konkreter FFD-Vorschlag.
    Ehrlich: Sync-Touren haben feste Uhrzeiten und sind nicht frei verschiebbar."""
    bedarf = fahrer_bedarf(zeilen, arbeit_sek)
    summe = bedarf["summe_dauer"]
    untergrenze = bedarf["untergrenze"]
    bins = bedarf["buendelung"]
    sync_gesamt = len(bedarf["sync_touren"])

    karten = []
    for k, idxs in enumerate(bins, 1):
        chips = []
        bin_dauer = 0
        for j in idxs:
            z = zeilen[j]
            bin_dauer += z["dauer"]
            flag = ' <span class="sync-flag" title="Sync – feste Übergabe-Uhrzeit, nicht frei verschiebbar">🔒 Sync</span>' if z["sync"] else ""
            chips.append(f'<span class="tour-chip"><span class="sw" style="background:'
                         f'{html.escape(z["farbe"])}"></span>Tour {z["tour_id"]} '
                         f'({hm_dauer(z["dauer"])}){flag}</span>')
        rest = arbeit_sek - bin_dauer
        rest_txt = (f'{hm_dauer(rest)} frei' if rest >= 0
                    else f'{hm_dauer(-rest)} über der Arbeitszeit')
        # „Schicht“, NICHT „Fahrer“: Diese Behälter sind eine Rechnung ohne Namen und ohne
        # Uhrzeiten. Wer tatsächlich fährt, steht im Abschnitt darüber – und weicht ab, weil
        # die echte Zuordnung die Zeiten berücksichtigt. Zwei Listen, beide mit „Fahrer 3“
        # beschriftet und trotzdem verschieden, waren schlicht irreführend.
        karten.append(
            f'<div class="bin"><div class="bin-head">Schicht {k} '
            f'<span class="muted">· belegt {hm_dauer(bin_dauer)} · {rest_txt}</span></div>'
            f'<div class="bin-tours">{"".join(chips)}</div></div>')

    hinweis = (
        '<p class="note">Die Bündelung zeigt <strong>Potenzial</strong>, keine fertige '
        'Einsatzplanung: Sie ordnet nur Dauern in Arbeitstage – ohne Namen, ohne Uhrzeiten. '
        'Touren mit einem Übergabepunkt (🔒 Sync) haben feste absolute Uhrzeiten (Präzedenz '
        '„Geber ≤ Nehmer“) und lassen sich nicht verschieben. '
        + (f'{sync_gesamt} der {len(zeilen)} Touren sind betroffen. ' if sync_gesamt else "")
        + 'Wer wirklich welche Tour fährt – und ob das zeitlich aufgeht –, steht oben unter '
        '<b>„Zeit pro Fahrer“</b>.</p>')

    return (f'<p class="lead">Rechnerische Untergrenze: <strong>{untergrenze} Fahrer</strong> '
            f'(Summe aller Tourdauern {hm_dauer(summe)} ÷ {hm_dauer(arbeit_sek)} Arbeitszeit). '
            f'Konkreter Bündelungsvorschlag: <strong>{len(bins)} Fahrer</strong> statt '
            f'{len(zeilen)} Fahrzeugen.</p>'
            f'<div class="bins">{"".join(karten)}</div>{hinweis}')


# --- Die farbigen Kästen: Blocker · Warnung · Hinweis ------------------------
#
# Sie waren bis zum 14.07.2026 die einzigen Farben der Seite, die NICHT über die
# CSS-Variablen liefen. Zwei Fehler steckten darin, und beide waren unsichtbar:
#
# 1. EIN MEDIA-QUERY ERHÖHT DIE SPEZIFITÄT NICHT. Die dunkle `.hinweis`-Regel stand im
#    `@media (prefers-color-scheme: dark)`-Block, der Block aber VOR der hellen Basisregel.
#    Bei gleicher Spezifität gewinnt die SPÄTERE – die dunkle Regel war toter Code. Gemessen
#    im dunklen Thema: `.hinweis` background rgb(234,242,250) auf body rgb(23,28,36). Weißer
#    Kasten in schwarzer App, kaum zu lesen. (`.warnung` und `.blocker` standen richtig herum;
#    genau deshalb fiel es bei ihnen nie auf.)
# 2. `prefers-color-scheme` ist das Signal des BETRIEBSSYSTEMS. Im Fenster trägt die Seite
#    aber die Palette der APP (gui/design.py, aus Qt). Beide können auseinanderlaufen: dunkle
#    App auf hellem System = wieder der weiße Kasten.
#
# Deshalb sind die Kastenfarben jetzt Variablen wie alles andere. Die Datei im Browser folgt
# weiter dem System (Media-Query auf `:root`), das Fenster folgt der App-Palette. Kein
# `@media` fasst mehr eine Regel an – nur noch den Variablensatz.
#
# DIE FALLE BEIM UMFÄRBEN: `.hinweis b` (0,1,1) schlägt jede `.hinweis`-Regel (0,1,0). Wer nur
# den Grund dunkel macht, lässt die FETTSCHRIFT dunkelblau auf fast schwarz stehen – und
# ausgerechnet der fette Satz ist der, der auf den größten Hebel des Projekts zeigt. Die
# Fettschrift hat deshalb eine eigene Variable.
SEMANTIK_HELL = {
    "blocker-bg": "#fdecea", "blocker-fg": "#5f1512", "blocker-rand": "#d93025",
    "blocker-titel": "#b3261e", "blocker-linie": "rgba(0,0,0,0.12)",
    "warnung-bg": "#fff8e1", "warnung-fg": "#5c4300", "warnung-rand": "#f0b429",
    "hinweis-bg": "#eaf2fa", "hinweis-fg": "#153a52", "hinweis-fett": "#0d2c40",
    "hinweis-rand": "#7aa8cc", "hinweis-akzent": "#26638f",
    "teuer": "#c5221f", "gut": "#1e7e34", "frei": "#137333", "ok-titel": "#137333",
    "tag-crit-bg": "#d93025", "tag-crit-fg": "#ffffff",
    "tab-linie": "rgba(0,0,0,0.08)",
}
# Im dunklen Thema bleibt die Ampel erhalten – ROT heißt „nicht fahrbar“, GELB „zweiter Blick“.
# Der HINWEIS erklärt nur und darf deshalb nicht aussehen wie eine Warnung: gleicher warmer
# Fast-Schwarz-Grund, aber RUHIGER, fast neutraler Fließtext und ein neutraler Rand – die
# orange Farbe der App trägt allein die FETTSCHRIFT und der Balken links. So sieht man den
# Kasten sofort („orange auf schwarz“, wie gewünscht), verwechselt ihn aber nicht mit dem
# gelben „hier stimmt etwas nicht“.
SEMANTIK_DUNKEL = {
    "blocker-bg": "#2b1412", "blocker-fg": "#f5c6c2", "blocker-rand": "#e2554a",
    "blocker-titel": "#ff8a80", "blocker-linie": "rgba(255,255,255,0.14)",
    "warnung-bg": "#2c2410", "warnung-fg": "#f5dfa0", "warnung-rand": "#c99a2e",
    "hinweis-bg": "#1f1a12", "hinweis-fg": "#ded9d0", "hinweis-fett": "#e0913f",
    "hinweis-rand": "#46403a", "hinweis-akzent": "#e0913f",
    "teuer": "#ff8a80", "gut": "#7bd88f", "frei": "#81c995", "ok-titel": "#81c995",
    "tag-crit-bg": "#e2554a", "tag-crit-fg": "#1a0d0c",
    "tab-linie": "rgba(255,255,255,0.12)",
}

_LAYOUT_TOKENS = ("page", "surface-1", "text-primary", "text-secondary", "muted", "grid",
                  "baseline", "series-1", "series-2", "series-3", "border")


def _luminanz(farbe) -> float:
    """Relative Leuchtdichte (WCAG) einer #rrggbb-Farbe. Unlesbares → 1,0 (also „hell“)."""
    text = str(farbe).strip().lstrip("#")
    if len(text) == 3:
        text = "".join(z * 2 for z in text)
    if len(text) != 6:
        return 1.0
    try:
        kanaele = [int(text[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    except ValueError:
        return 1.0
    linear = [k / 12.92 if k <= 0.03928 else ((k + 0.055) / 1.055) ** 2.4 for k in kanaele]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def ist_dunkle_palette(farben) -> bool:
    """Ist die übergebene App-Palette die dunkle?

    `gui/design.web_farben()` liefert nur Farbwerte, kein Thema-Signal – und der Export darf
    Qt nicht importieren. Der Seitengrund (`--page`) IST das Signal: Ist er dunkel, ist das
    Thema dunkel. Damit hängen die Kästen am THEMA DER APP und nicht mehr am Betriebssystem."""
    return _luminanz((farben or {}).get("page", "#ffffff")) < 0.18


def _zeilen(werte: dict, einzug: str = "    ") -> str:
    return "".join(f"{einzug}--{k}:{html.escape(str(v))};\n" for k, v in werte.items())


def css_variablen(farben=None) -> str:
    """Der :root-Block der Seite – Layout- UND Kastenfarben.

    Ohne Übergabe bleibt es beim eigenständigen Schema (Datei im Browser, folgt hell/dunkel
    des Systems). Die GUI übergibt hier ihre eigenen Farben aus `gui/design.py` – sonst sitzt
    im Fenster ein Bereich, dessen Hintergrund mit dem Rest der App nichts zu tun hat. EINE
    Datei, zwei Kontexte: derselbe Inhalt, die passende Haut."""
    if not farben:
        hell = {"page": "#f9f9f7", "surface-1": "#fcfcfb", "text-primary": "#0b0b0b",
                "text-secondary": "#52514e", "muted": "#898781", "grid": "#e1e0d9",
                "baseline": "#c3c2b7", "series-1": "#2a78d6", "series-2": "#6fa8e8",
                "series-3": "#b8d4f5", "border": "rgba(11,11,11,0.10)"}
        dunkel = {"page": "#0d0d0d", "surface-1": "#1a1a19", "text-primary": "#ffffff",
                  "text-secondary": "#c3c2b7", "muted": "#898781", "grid": "#2c2c2a",
                  "baseline": "#383835", "series-1": "#3987e5", "series-2": "#2b5d8f",
                  "series-3": "#1e3a54", "border": "rgba(255,255,255,0.10)"}
        return ("\n  :root {\n" + _zeilen(hell) + _zeilen(SEMANTIK_HELL) + "  }\n"
                "  @media (prefers-color-scheme: dark) {\n    :root {\n"
                + _zeilen(dunkel, "      ") + _zeilen(SEMANTIK_DUNKEL, "      ")
                + "    }\n  }")

    # Die App-Palette: Layout-Farben wie gehabt, die Kastenfarben passend zum THEMA. Bringt
    # die App eines Tages eigene Kastenfarben mit, gewinnen sie – heute tut sie es nicht.
    semantik = dict(SEMANTIK_DUNKEL if ist_dunkle_palette(farben) else SEMANTIK_HELL)
    semantik.update({k: v for k, v in farben.items() if k in semantik})
    layout = {k: farben[k] for k in _LAYOUT_TOKENS if k in farben}
    return "  :root {\n" + _zeilen(layout) + _zeilen(semantik) + "  }"


def baue_html(sol, titel, fahrer_map=None, farben=None, fahrer_kapazitaet=None,
              verbesserungen_pfad=None):
    zeilen = tour_kennzahlen(sol)
    arbeit = arbeitszeit_sek(sol)
    # Fahrer: Tour → Fahrzeug → Fahrer (common/fahrer.py). `fahrer_map` kommt aus
    # daten/fahrzeuge.csv; ohne Zuordnung bleibt der Abschnitt ein Hinweis, keine leere Karte.
    # `fahrer_kapazitaet` (daten/fahrer.csv) MUSS mit durchgereicht werden: Sonst rechnet die
    # Auswertung Horsts 3:24 h gegen den 8-Stunden-Standardtag (43 %), während der Überblick
    # sie gegen seine 4 h rechnet (85 %) – dieselbe Zahl, zwei Wahrheiten, je nachdem wo man
    # hinschaut.
    gruppen = fahrer_gruppen(zeilen, fahrer_map or {}, arbeit, fahrer_kapazitaet or {})
    fahrer_kz = fahrer_kennzahlen(gruppen, arbeit)
    n_touren = len(zeilen)
    liefer_ges = sum(z["kunden"] for z in zeilen)      # BELIEFERUNGEN, nicht Kunden!
    kunden_ges = kunden_anzahl(sol)                    # verschiedene ref_keys
    km_ges = sum(z["km"] for z in zeilen)
    fahrzeit_ges = sum(z["fahrzeit"] for z in zeilen)
    dauer_ges = sum(z["dauer"] for z in zeilen)
    o_zeit_ausl = sum(z["zeit_ausl"] for z in zeilen) / n_touren if n_touren else 0
    bedarf = fahrer_bedarf(zeilen, arbeit)

    # Das Runden-Modell (13.07.2026): Steht die Fahrerzahl in der meta, ist sie EXAKT –
    # dann hat die Bündelungs-SCHÄTZUNG (fahrer_bedarf) hier nichts mehr verloren.
    n_fahrer = fahrer_anzahl(sol)
    runden = runden_kennzahlen(sol)
    schichten = fahrer_schichten(sol)
    runden_starts = (sol.get("meta") or {}).get("runden_starts_sek") or []
    wechsel = (sol.get("meta") or {}).get("wechselzeit_sek") or 0
    ohne_fahrer = sum(1 for z in zeilen if not z["fahrer"])
    runden_modell = bool(schichten) or n_fahrer is not None

    # DIE AUSLASTUNG GEHÖRT DEM MENSCHEN, NICHT DER TOUR.
    #
    # „Ø Zeit-Auslastung" war der Mittelwert über die TOUREN: Tourdauer ÷ Arbeitstag. Solange
    # ein Fahrzeug genau eine Tour fuhr, war das dasselbe. Im Runden-Modell fährt EIN MENSCH
    # bis zu vier Touren – und dann sagt die Tour-Auslastung nichts mehr über seinen Tag.
    #
    # Gemessen an derselben tours.json: je Tour 44 %, je Fahrer 79 % – und die Hälfte der
    # Fahrer steht bei 98–100 % ihres Arbeitstages. Neben der Schlagzeile mit der Fahrerzahl
    # liest sich „44 %" als „halber Tag frei, das geht mit weniger Leuten". Das Gegenteil
    # ist wahr. Genau die Falle, die im Projektgedächtnis steht („Auslastung gibt es zweimal –
    # nie vermischen"), diesmal Tour gegen Mensch.
    o_fahrer_ausl = (sum(s["auslastung"] for s in schichten) / len(schichten)) if schichten else 0
    am_anschlag = sum(1 for s in schichten if s["auslastung"] >= 95)

    kpis = "".join(
        ([kpi_kachel(n_fahrer, "Fahrer (so viele braucht der Tag)")] if n_fahrer is not None
         # Alte tours.json ohne Runden: die machbare Bündelung (FFD), nicht die
         # optimistische Untergrenze – sonst steht die geschönte Zahl ganz oben.
         else [kpi_kachel(bedarf["fahrer_buendelung"],
                          f"Fahrer nötig (Bündelung; Untergrenze {bedarf['untergrenze']})")])
        + [
            kpi_kachel(n_touren, "Touren"),
            kpi_kachel(liefer_ges, "Belieferungen"),
            kpi_kachel(kunden_ges, "Kunden (verschieden)"),
            kpi_kachel(f"{km_ges:,.0f}".replace(",", ".") + " km", "Gesamt-Fahrstrecke"),
            kpi_kachel(hm_dauer(fahrzeit_ges), "Gesamt-Fahrzeit"),
            kpi_kachel(hm_dauer(dauer_ges), "Summe aller Tourdauern"),
        ]
        + ([kpi_kachel(len(runden), "Runden")] if runden_modell and runden else [])
        # Runden-Modell: die Auslastung des MENSCHEN (sein Arbeitstag ÷ Arbeitszeit).
        + ([kpi_kachel(
            f"{o_fahrer_ausl:.0f} %",
            f"Ø Auslastung je Fahrer (auf {hm_dauer(arbeit)})"
            + (f" · {am_anschlag} am Anschlag" if am_anschlag else ""))]
           if schichten
           # Ohne Runden bleibt es bei der Tour-Auslastung – dort fährt ein Fahrzeug eine Tour.
           else [kpi_kachel(f"{o_zeit_ausl:.0f} %",
                            f"Ø Zeit-Auslastung (auf {hm_dauer(arbeit)})")])
        # Alte tours.json: die Fahrer kommen aus fahrzeuge.csv, nicht aus dem Plan.
        + ([kpi_kachel(f"{fahrer_kz['auslastung_schnitt']:.0f} %",
                       f"Ø Auslastung je Fahrer ({fahrer_kz['fahrer']} zugeordnet)")]
           if not runden_modell and fahrer_kz["fahrer"] else []))

    chart_km = svg_barchart(zeilen, lambda z: z["km"], lambda z: f"Tour {z['tour_id']}", "km", 1)
    chart_kunden = svg_barchart(zeilen, lambda z: z["kunden"], lambda z: f"Tour {z['tour_id']}", "", 0)
    chart_zeit = svg_barchart(zeilen, lambda z: z["zeit_ausl"], lambda z: f"Tour {z['tour_id']}", "%", 0)
    chart_split = svg_stacked(zeilen, arbeit)

    # „ZEIT-AUSLASTUNG PRO TOUR" GIBT ES IM RUNDEN-MODELL NICHT MEHR.
    #
    # Sie setzt EINE Tour ins Verhältnis zum GANZEN Arbeitstag – aber ein Fahrer fährt bis zu
    # vier Touren. Der eigene Report disqualifiziert die Zahl ausdrücklich („eine Zahl, die im
    # Runden-Modell nichts mehr bedeutet"), und das Dashboard zeigte sie trotzdem als
    # prominentes Diagramm: lauter Touren im einstelligen bis knapp zweistelligen Prozentbereich.
    # **Der Leser sieht darin massive Unterauslastung** – in Wahrheit ist die Hälfte der Fahrer
    # am Anschlag. Ein Diagramm, das das Gegenteil der Wahrheit nahelegt, ist schlimmer als keins.
    if schichten:
        chart_zeit_karte = (
            '<div class="card"><h2>Auslastung je Fahrer (Arbeitstag ÷ Arbeitszeit)</h2>'
            + svg_barchart(
                [{"farbe": s["touren"][0]["farbe"] if s["touren"] else "#888",
                  "wert": s["auslastung"], "name": s["fahrer"]} for s in schichten],
                lambda z: z["wert"], lambda z: str(z["name"]), "%", 0)
            + '<p class="note">Der Arbeitstag gehört dem Fahrer, nicht der Tour: Ein Fahrer '
              'fährt mehrere Touren nacheinander. Eine Auslastung „je Tour“ bezöge jede Tour '
              'einzeln auf den ganzen Arbeitstag und wiese den Tag dadurch als zu leer '
              'aus.</p></div>')
    else:
        chart_zeit_karte = ('<div class="card"><h2>Zeit-Auslastung je Tour '
                            f'(Dauer ÷ Arbeitszeit)</h2>{chart_zeit}</div>')
    blocker = warnbox(schichtplan_befunde(sol))

    # DIE SCHWACHSTELLEN – der eigentliche Zweck dieser Seite („Sie soll SCHWACHSTELLEN
    # AUFDECKEN"). Sie stehen VOR den Diagrammen: Wer die Seite überfliegt, soll die
    # Entscheidungen sehen, nicht die Balken.
    fristen = (sol.get("meta") or {}).get("runden_fristen_sek") or []
    offen = nicht_machbar(sol)
    still = stille_ausfaelle(sol)
    gelockert = gelockerte_zusagen(sol)
    teuer = teure_touren(sol)
    luecken_daten = luecken(sol)
    spaet = spaet_bilanz(sol)
    einzeln = einzeltour_fahrer(sol)
    kopf_stellschrauben = annahmen_abschnitt(annahmen(sol)) if runden_modell else ""
    kopf_offen = nicht_machbar_abschnitt(offen, still, gelockert) if runden_modell else ""
    kopf_gelockert = gelockerte_abschnitt(gelockert) if runden_modell else ""

    if runden_modell:
        km_ges_f = sum(z["km"] for z in zeilen)
        schwachstellen = (
            verbesserungen_abschnitt(pfad=verbesserungen_pfad,
                                     plan_meta=sol.get("meta") or {})
            # Zuerst der teuerste Befund: ein ganzer Mensch für eine einzige Tour. Er wiegt
            # schwerer als jeder teure Kilometer – und keine der anderen vier Listen findet ihn.
            + f'<section class="card"><h2>Fahrer mit nur einer Tour</h2>'
            f'{einzeltour_abschnitt(einzeln)}</section>'
            + f'<section class="card"><h2>Kunden mit dem höchsten Streckenanteil</h2>'
            f'{teure_kunden_abschnitt(teure_kunden(sol), km_ges_f)}</section>'
            f'<section class="card"><h2>Touren mit hoher Strecke je Kunde</h2>'
            f'{teure_abschnitt(teuer, TEUER_MAX_KUNDEN)}</section>'
            f'<section class="card"><h2>Freie Zeit in den Runden</h2>'
            f'{luecken_abschnitt(luecken_daten)}</section>'
            f'<section class="card"><h2>Spät-Heimkehrer – was der Rückkehr-Modus kostet</h2>'
            f'{spaet_abschnitt(spaet, wechsel)}</section>')
    else:
        schwachstellen = ""

    # Runden-Modell: „Die Runden“ + „Die Schichten“. Ohne Runden (alte tours.json) bleibt es
    # bei der Bündelung und der CSV-Fahrer-Zuordnung – zwei Abschnitte mit demselben Wort
    # „Fahrer“ und verschiedenem Inhalt zeigt diese Seite bewusst NICHT.
    if runden_modell:
        abschnitte = (
            f'<section class="card gantt"><h2>Tagesverlauf je Fahrer</h2>'
            f'{schichten_abschnitt(schichten, runden_starts, ohne_fahrer, fristen, wechsel, arbeit)}</section>'
            f'<section class="card"><h2>Belieferungen je Runde</h2>'
            f'{runden_abschnitt(runden, wechsel)}</section>')
    else:
        abschnitte = (
            f'<section class="card"><h2>Zeit-Auslastung je Fahrer</h2>'
            f'{fahrer_abschnitt(gruppen, arbeit)}</section>'
            f'<section class="card"><h2>Fahrer-Bündelung</h2>'
            f'{fahrer_buendelung(zeilen, arbeit)}</section>')

    # Detailtabelle. Die Spalte „Kunden“ heißt jetzt „Belieferungen“ – ein Kunde mit
    # bedarf 3 steht dreimal im Plan, „Kunden“ wäre schlicht falsch gewesen. Neu davor:
    # Runde und Fahrer (Etappe 5), die beiden Größen des neuen Modells.
    # (Titel, rechtsbündig?) – die Ausrichtung hing früher an der Spaltenposition
    # (CSS `th:nth-child(n+3)`); mit „Runde“ und „Fahrer“ an Position 2/3 hätte das die
    # Textspalten rechtsbündig überschrieben. Jetzt sagt es die Spalte selbst.
    #
    # OHNE „Rest-Arbeitszeit" und ohne „Zeit-Ausl." je Tour, sobald es Runden gibt. Beide
    # Zahlen setzen die Tourdauer ins Verhältnis zum ARBEITSTAG EINES MENSCHEN – und der
    # gehört im Runden-Modell nicht mehr einer Tour. Fahrer 3 fährt drei Touren; die Tabelle
    # wies ihm dreimal einen „Rest" von 5–9 Stunden aus, bei 10 h Arbeitszeit. Wer danach
    # eine Tour aufsattelt, plant einen Menschen mit über 20 Stunden ein. Die Auslastung des
    # Menschen steht jetzt dort, wo sie hingehört: im Abschnitt „Die Schichten".
    rund = bool(schichten)
    kopf = ([("Tour", 0), ("Runde", 0), ("Fahrer", 0), ("Fahrzeug", 0), ("Belieferungen", 1),
             ("Strecke", 1), ("Dauer", 1)]
            + ([] if rund else [("Zeit-Ausl.", 1), ("Rest-Arbeitszeit", 1)])
            + [("Fahrzeit", 1), ("Haltezeit", 1), ("Wartezeit", 1), ("Start–Ende", 1)])
    trs = []
    for z in zeilen:
        swatch = f'<span class="sw" style="background:{html.escape(z["farbe"])}"></span>'
        sync = ' <span class="sync-flag" title="Sync – feste Übergabe-Uhrzeit">🔒</span>' if z["sync"] else ""
        trs.append(
            "<tr>"
            f'<td>{swatch}Tour {z["tour_id"]}{sync}</td>'
            f'<td>{z["runde"] if z["runde"] is not None else "–"}</td>'
            f'<td>{html.escape(str(z["fahrer"] or "–"))}</td>'
            f'<td>{html.escape(z["fahrzeug"])}</td>'
            f'<td class="num">{z["kunden"]}</td>'
            f'<td class="num">{z["km"]:.1f} km</td>'
            f'<td class="num">{hm_dauer(z["dauer"])}</td>'
            + ("" if rund else
               f'<td class="num">{z["zeit_ausl"]:.0f} %</td>'
               f'<td class="num">{hm_dauer(z["rest"])}</td>')
            + f'<td class="num">{hm_dauer(z["fahrzeit"])}</td>'
            f'<td class="num">{hm_dauer(z["haltezeit"])}</td>'
            f'<td class="num">{hm_dauer(z["wartezeit"])}</td>'
            f'<td class="num">{hhmm(z["start"])}–{hhmm(z["ende"])}</td>'
            "</tr>")
    kopf_html = "".join(
        ('<th class="num">' if num else "<th>") + html.escape(h) + "</th>"
        for h, num in kopf)
    tabelle = ("<table><thead><tr>" + kopf_html
               + "</tr></thead><tbody>" + "".join(trs) + "</tbody></table>")

    return f"""<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(titel)}</title>
<style>
{css_variablen(farben)}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--page); color:var(--text-primary);
    font-family:system-ui,-apple-system,"Segoe UI",sans-serif; padding:20px; }}
  h1 {{ font-size:20px; margin:0 0 2px; }}
  .stamp {{ color:var(--muted); font-size:13px; margin-bottom:18px; }}
  .kpi-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr));
    gap:12px; margin-bottom:20px; }}
  .kpi {{ background:var(--surface-1); border:1px solid var(--border); border-radius:10px;
    padding:14px 16px; }}
  .kpi-wert {{ font-size:26px; font-weight:700; letter-spacing:-0.5px; }}
  .kpi-label {{ color:var(--text-secondary); font-size:13px; margin-top:2px; }}
  /* Höchstens zwei Diagramme nebeneinander: Bei drei Spalten wird die viewBox auf 55 %
     gestaucht und die Diagrammschrift landet bei 6 px, während die Tabelle 13 px hat. */
  .charts {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,520px),1fr));
    gap:16px; margin-bottom:20px; }}
  .card {{ background:var(--surface-1); border:1px solid var(--border); border-radius:10px;
    padding:14px 16px; overflow-x:auto; }}
  /* Wird das Fenster doch schmaler: lieber die Karte scrollen lassen, als das Diagramm
     (und mit ihm die Schrift) beliebig weit zusammenzuquetschen. */
  .card svg {{ min-width:460px; }}
  .card h2 {{ font-size:14px; margin:0 0 10px; font-weight:600; }}
  rect[fill="var(--series-1)"] {{ transition:opacity .12s; }}
  rect[fill="var(--series-1)"]:hover {{ opacity:.75; }}
  table {{ width:100%; border-collapse:collapse; font-size:13px; }}
  th,td {{ text-align:left; padding:7px 10px; border-bottom:1px solid var(--grid); }}
  th {{ color:var(--text-secondary); font-weight:600; }}
  /* Rechtsbündig sagt die SPALTE (class="num"), nicht ihre Position: Seit „Runde“ und
     „Fahrer“ in der Detailtabelle stehen, wäre `th:nth-child(n+3)` über Textspalten gelandet. */
  td.num, th.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
  .blocker {{ background:var(--blocker-bg); border:1px solid var(--blocker-rand);
    border-left:5px solid var(--blocker-rand);
    border-radius:10px; padding:12px 16px; margin-bottom:18px; color:var(--blocker-fg); }}
  .blocker h2 {{ font-size:16px; margin:0 0 6px; color:var(--blocker-titel); }}
  .blocker ul {{ margin:6px 0 0; padding-left:20px; font-size:13px; }}
  /* Bewusst GELB, nicht rot: Der rote Blocker heißt „dieser Plan ist nicht fahrbar“, die
     gelbe Warnung „hier lohnt ein zweiter Blick“. Zwei verschiedene Aussagen dürfen nicht
     dieselbe Farbe haben. (Dieser Kommentar landet im ausgelieferten HTML – hier steht kein
     Wort, das der Leser nicht sehen soll.) */
  .warnung {{ background:var(--warnung-bg); border:1px solid var(--warnung-rand);
    border-left:5px solid var(--warnung-rand);
    border-radius:10px; padding:10px 14px; margin:0 0 14px; color:var(--warnung-fg);
    font-size:13px; }}
  .muted {{ color:var(--muted); }}
  .sw {{ display:inline-block; width:11px; height:11px; border-radius:2px;
    margin-right:7px; vertical-align:-1px; }}
  .wrap {{ max-width:1200px; margin:0 auto; }}
  .legende {{ display:flex; flex-wrap:wrap; gap:14px; margin-top:8px; font-size:12px;
    color:var(--text-secondary); }}
  .legende i {{ display:inline-block; width:11px; height:11px; border-radius:2px;
    margin-right:6px; vertical-align:-1px; }}
  .lead {{ font-size:14px; margin:0 0 12px; }}
  /* Der Hinweis-Kasten ist eine INSEL: Er bringt Hintergrund UND Textfarbe mit – auch für
     die FETTSCHRIFT. `.hinweis b` (0,1,1) schlägt jede `.hinweis`-Regel (0,1,0); wer nur
     den Grund umfärbt, macht den fetten Satz unsichtbar. Beide Farben kommen aus dem
     Variablensatz (SEMANTIK_HELL/SEMANTIK_DUNKEL) und folgen damit dem Thema der APP,
     nicht dem des Betriebssystems. */
  .hinweis {{ background:var(--hinweis-bg); color:var(--hinweis-fg);
    border:1px solid var(--hinweis-rand); border-left:5px solid var(--hinweis-akzent);
    border-radius:8px; padding:12px 14px; margin:0 0 14px; font-size:13px; }}
  .hinweis b {{ color:var(--hinweis-fett); }}
  .note {{ font-size:12.5px; color:var(--text-secondary); background:var(--page);
    border:1px solid var(--border); border-radius:8px; padding:10px 12px; margin:12px 0 0; }}
  .bins {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(260px,1fr)); gap:10px; }}
  .bin {{ background:var(--page); border:1px solid var(--border); border-radius:8px;
    padding:10px 12px; }}
  .bin-head {{ font-size:13px; font-weight:600; margin-bottom:8px; }}
  .bin-tours {{ display:flex; flex-wrap:wrap; gap:6px; }}
  .tour-chip {{ font-size:12px; border:1px solid var(--border); border-radius:14px;
    padding:3px 9px; white-space:nowrap; }}
  .sync-flag {{ color:var(--series-1); font-size:11px; white-space:nowrap; }}
  /* DAS GANTT – die wichtigste Grafik. min-width = max-width = viewBox-Breite: Der
     Skalierungsfaktor ist damit exakt 1,0 und 13 px Schrift sind wirklich 13 px. Bei
     schmalem Fenster scrollt die Karte (overflow-x:auto), statt die Schrift zu stauchen –
     genau der Fehler, der die Diagrammschrift schon einmal auf gemessene 6 px gedrückt hat. */
  .gantt svg {{ min-width:1000px; max-width:1000px; }}
  .legende i.hatch {{ background:repeating-linear-gradient(45deg,
    var(--baseline) 0 2px, var(--page) 2px 4px); border:1px solid var(--border); }}
  /* Die Stellschrauben: eigener Block mit Tabelle, direkt unter den Kennzahlen. */
  .stellschrauben {{ padding:14px 16px; }}
  .stellschrauben h2 {{ font-size:15px; margin:0 0 6px; }}
  .stellschrauben p {{ margin:0 0 10px; }}
  .stellschrauben table {{ font-size:12.5px; }}
  .stellschrauben th, .stellschrauben td {{ border-bottom-color:var(--tab-linie); }}
  .tag {{ font-size:11px; font-weight:600; border-radius:10px; padding:2px 8px;
    white-space:nowrap; }}
  .tag-crit {{ background:var(--tag-crit-bg); color:var(--tag-crit-fg); }}
  .tag-premium {{ background:#f0b429; color:#3d2c00; }}
  .klein {{ font-size:12px; color:var(--text-secondary); }}
  /* Rot = kostet Geld/Zeit, Grün = freier Platz. Nur an ZAHLEN, nie an ganzen Zeilen. */
  .teuer {{ color:var(--teuer); font-weight:600; }}
  /* „bringt etwas“ – bewusst grün, gegen das Rot der Kosten. */
  .gut {{ color:var(--gut); font-weight:600; }}
  details {{ margin-top:14px; }}
  details summary {{ cursor:pointer; color:var(--text-secondary); font-size:13px; padding:6px 0; }}
  .frei {{ color:var(--frei); font-weight:600; }}
  .ok h2 {{ color:var(--ok-titel); }}
  .blocker table {{ font-size:12.5px; margin-top:8px; }}
  .blocker th, .blocker td {{ border-bottom-color:var(--blocker-linie); }}
</style></head>
<body><div class="wrap">
  <h1>{html.escape(titel)}</h1>
  <div class="stamp">{n_touren} Touren · {liefer_ges} Belieferungen an {kunden_ges} Kunden
    · aus output/tours.json</div>
  {blocker}
  {kopf_offen}
  {kopf_gelockert}
  {kopf_stellschrauben}
  <section class="kpi-grid">{kpis}</section>
  {abschnitte}
  {schwachstellen}
  <section class="charts">
    {chart_zeit_karte}
    <div class="card"><h2>Zeitaufteilung pro Tour (Fahrt · Halt · Warten)</h2>{chart_split}</div>
    <div class="card"><h2>Fahrstrecke pro Tour</h2>{chart_km}</div>
    <div class="card"><h2>Belieferungen pro Tour</h2>{chart_kunden}</div>
  </section>
  <section class="card"><h2>Details pro Route</h2>{tabelle}</section>
</div></body></html>
"""


def main(argv=None):
    ap = argparse.ArgumentParser(description="Erzeugt output/dashboard.html aus einer Touren-JSON.")
    ap.add_argument("--input", type=Path, default=_DEF_INPUT)
    ap.add_argument("--fahrzeuge", type=Path, default=_DEF_FAHRZEUGE)
    ap.add_argument("--output", type=Path, default=_DEF_OUTPUT)
    ap.add_argument("--titel", default="OpenTour – Dashboard")
    args = ap.parse_args(argv)

    if not args.input.exists():
        print(f"Fehler: {args.input} nicht gefunden (erst rechnen lassen).")
        return 2
    sol = json.loads(args.input.read_text(encoding="utf-8"))
    fahrer = lade_fahrer(args.fahrzeuge)   # Spalte `fahrer` – fehlt sie, bleibt es leer
    # Individuelle Arbeitszeiten der FAHRER (daten/fahrer.csv) – ohne sie rechnet der Export
    # eine andere Auslastung als die GUI. Das hat mit der Fahrzeug-Ladung nichts zu tun.
    fkap = lade_fahrer_kapazitaet(args.fahrzeuge.parent / "fahrer.csv", arbeitszeit_sek(sol))
    # Atomar (common/atomar.py): Ein Container-Lauf als root hinterließ eine dashboard.html,
    # die der GUI-Nutzer danach nicht mehr überschreiben durfte (EACCES). Über Temp-Datei +
    # os.replace ist der Eigentümer der ALTEN Datei egal – es zählt das Verzeichnis.
    from common import atomar  # noqa: PLC0415 – lokal, hält den Importblock oben unberührt
    atomar.schreibe_text(args.output, baue_html(sol, args.titel, fahrer, fahrer_kapazitaet=fkap))
    print(f"Dashboard geschrieben: {args.output}  ({len(sol.get('touren', []))} Touren)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
