# gui/hilfe_inhalt.py – Inhalt der Bedienungsanleitung (eine gemeinsame Quelle).
#
# Hauptkonsument ist der HTML-Export (scripts/build_hilfe.py), der daraus EINE lange,
# scrollbare Seite baut (docs/bedienungsanleitung.html). Das GUI-Hilfefenster (gui/hilfe.py)
# kann denselben Inhalt darstellen. Reines Python ohne Qt.
#
# STAND 14.07.2026 – nach dem Umbau der Oberfläche in der Nacht vom 13./14.07.:
#   * FÜNF Bereiche, und die App öffnet in der PLANUNG:
#     Planung · Auswertung · Zusagen · Stammdaten · Einstellungen.
#     Der Bereich „Überblick“ ist ENTFALLEN – seine fünf Kennzahlen stehen jetzt über dem Gantt.
#   * Stammdaten: nur noch Kunden und Fahrer (sortierbar, mit Suchfeld). Fahrzeuge und
#     Übergabepunkte sind aus der Oberfläche verschwunden.
#   * Der GANTT ist der Arbeitsplatz – eigenes Kapitel (7) mit der vollständigen Legende
#     (13 Marken, Quelle: gui/zeitleiste.LEGENDE).
#   * Der ROUTEN-EDITOR ist neu: Gantt oben, Drag & Drop statt Dialogen.
#   * ZUSAGEN hat drei Reiter und darüber den Parameter-Wächter.
#   * Der ZEITANKER ist ersatzlos entfallen (die Runde setzt die Abfahrt).
#
# ═══════════════════════════════════════════════════════════════════════════════════════
# DIE SPRACHREGEL – sie ist der Grund, warum diese Datei einen eigenen Test hat
# ═══════════════════════════════════════════════════════════════════════════════════════
# KEIN nutzersichtbarer Text sagt, wie SICHER ein Wert ist. Der Leser ist der Betriebsleiter;
# ein Dokument, das sich selbst als vorläufig bezeichnet, wird nicht benutzt. Was bleibt, ist
# die FOLGE – dieselbe Information, nur verwertbar:
#
#   NICHT:   „Die 3 Minuten Haltezeit sind geschätzt.“
#   SONDERN: „Jede Minute mehr kostet bei dieser Zahl von Belieferungen rund einen
#             halben Fahrertag.“
#
# UND: KEINE GEMESSENE ZAHL HART IN DIESEN TEXT. Sie wird beim nächsten Datenstand falsch,
# und dann steht im Handbuch eine Zahl, die neben der Oberfläche nicht mehr stimmt. Hier
# standen einmal die Kundenzahlen eines konkreten Datenstands als Rechenbeispiel – ein
# Handbuch erklärt aber den MECHANISMUS. Wo ein Beispiel nötig ist, ist es als solches
# gekennzeichnet und in sich stimmig (siehe A.6); die echten Zahlen zeigt die Anwendung.
#
# Der Wächter dazu: tests/test_dashboard.py ::
# test_kein_prototyp_wort_in_irgendeinem_sichtbaren_text scannt per AST JEDES String-Literal
# dieser Datei. Kommentare und Docstrings sind ausgenommen – nur was der Leser SIEHT, zählt.
# (Ausnahme im Test: „sync_annahme“ ist die WAREN-Annahme, ein Stopp-Typ – kein Prototyp-Wort.)
#
# Und: Der Leser IST der Auftraggeber. Also „Sie“ und „wir“, nie über ihn in der dritten Person.
#
# Platzhalter im Fließtext (jeder Konsument ersetzt sie passend):
#   {{IMG:datei.png|Bildunterschrift}}   – Screenshot (GUI: skaliert; HTML: base64).
#   {{DEUTUNG:Text}}                      – Deutungs-Box „So liest du das“ (nach Screenshots).
#   {{FORMEL:Ausdruck}}                   – hervorgehobener Formel-/Rechenblock.
# Zusätzlich nutzt der Fließtext einfache CSS-Klassen, die build_hilfe.py gestaltet:
#   <ol class="schritte">   – nummerierte Schritt-für-Schritt-Liste (Nummern-Badges)
#   <div class="hinweis">   – Hinweis-Box (blau)
#   <div class="warnung">   – Warn-/Stolperfallen-Box (orange)
# Formeln stehen bewusst als schlichtes Unicode-HTML (÷ × ≤ − Σ), NICHT als LaTeX – damit die
# Anleitung ohne MathJax/CDN offline funktioniert (self-contained).
#
# Jedes {{IMG:…}} braucht eine Datei in docs/screenshots/ (Erzeugung:
# scripts/make_doc_screenshots.py). Fehlt sie, setzt build_hilfe.py einen sichtbaren Ersatz ein.
import re

_IMG = re.compile(r"\{\{IMG:([^|}]+)\|([^}]*)\}\}")
_DEUTUNG = re.compile(r"\{\{DEUTUNG:(.*?)\}\}", re.S)
_FORMEL = re.compile(r"\{\{FORMEL:(.*?)\}\}", re.S)


def expandiere(html, img, deutung=None, formel=None) -> str:
    """Ersetzt alle Platzhalter über die übergebenen Renderer-Funktionen.

    img(datei, caption) -> html   (Pflicht)
    deutung(text) -> html         (optional; sonst Box entfernt)
    formel(ausdruck) -> html      (optional; sonst Ausdruck roh eingesetzt)
    """
    html = _IMG.sub(lambda m: img(m.group(1), m.group(2)), html)
    if deutung is not None:
        html = _DEUTUNG.sub(lambda m: deutung(m.group(1).strip()), html)
    else:
        html = _DEUTUNG.sub(lambda m: m.group(1).strip(), html)
    if formel is not None:
        html = _FORMEL.sub(lambda m: formel(m.group(1).strip()), html)
    else:
        html = _FORMEL.sub(lambda m: m.group(1).strip(), html)
    return html


def expandiere_bilder(html: str, renderer) -> str:
    """Rückwärtskompatibel: ersetzt nur {{IMG:…}} (Deutung/Formel bleiben roh)."""
    return expandiere(html, renderer)


LIZENZ_HTML = """
<h2>C · Lizenz</h2>
<p><b>OpenTour</b><br>
Copyright © 2026 <b>MarcelDIY</b>. Alle Rechte vorbehalten.</p>
<p>Diese Software (Quellcode, Skripte, Konfiguration, Dokumentation und Grafiken) ist
urheberrechtlich geschützt und geistiges Eigentum von <b>MarcelDIY</b>.
Vervielfältigung, Verbreitung, öffentliche Zugänglichmachung, Verkauf, Vermietung,
Unterlizenzierung oder das Erstellen abgeleiteter Werke sind nur mit ausdrücklicher
schriftlicher Genehmigung des Urhebers gestattet.</p>
<p><i>Keine Gewährleistung:</i> Die Software wird „wie besehen“ ohne Gewährleistung
bereitgestellt. Der Urheber haftet nicht für Schäden aus der Nutzung.</p>
<p class="klein">Verwendete Open-Source-Komponenten (jeweils eigene Lizenz): Google OR-Tools
(Apache-2.0), OSRM (BSD-2-Clause), Qt/PySide6 (LGPL-3.0), PostgreSQL/PostGIS (PostgreSQL
License), Leaflet (BSD-2-Clause), Kartendaten © OpenStreetMap-Mitwirkende (ODbL),
Basemap-Kacheln © CARTO.</p>
"""

# --- Fachkapitel (ohne Inhaltsverzeichnis; das wird daraus erzeugt) ---------
_KAPITEL = [
    # ------------------------------------------------------------------ 1
    {"id": "start", "titel": "1 · Programm starten", "html": """
<h2>1 · Programm starten</h2>
<p>OpenTour ist eine <b>Planungshilfe</b>. Sie berechnet Liefertouren für den Großraum
der Region – aber ihr eigentlicher Zweck ist ein anderer: Sie soll <b>Schwachstellen
aufdecken</b> und <b>Umplanungen möglich machen</b>. Sie zeigt Ihnen, was Ihre Lieferzusagen
kosten, wo im Tag noch Luft ist und welche Kunden zu teuer sind. Die Entscheidung treffen
Sie.</p>
<ol class="schritte">
  <li>Im Anwendungsmenü den Starter <b>„OpenTour“</b> anklicken
      (alternativ im Terminal: <code>python3 gui/app_gui.py</code>).</li>
  <li>Das Fenster öffnet sich in der <b>Planung</b> – dort, wo gearbeitet wird. Solange noch
      nichts gerechnet wurde, stehen bei den Kennzahlen Striche („–“).</li>
  <li>Links die <b>Seitenspalte</b> mit den fünf Bereichen:
      <b>Planung · Auswertung · Zusagen · Stammdaten · Einstellungen</b>.</li>
</ol>
{{IMG:gui_planung.png|Das Fenster nach einem Lauf: oben die Werkzeugleiste mit der einen orangen Hauptaktion, links die Seitenspalte, in der Mitte der Arbeitsplatz „Planung“ – Kennzahlen, darunter die Zeitachse.}}
{{DEUTUNG:Der <b>dunkle Rahmen</b> (Werkzeugleiste, Seitenspalte, Statusleiste) ist das Werkzeug,
die <b>helle Fläche</b> in der Mitte sind Ihre Daten. Der einzige <b>farbig gefüllte Knopf</b> im
ganzen Fenster ist <b>▶ Berechnen</b> – das ist Absicht: Es gibt genau eine Hauptaktion. Der
orange Balken links in der Seitenspalte zeigt, in welchem Bereich Sie gerade sind. Unten läuft
die Statusleiste mit dem Fortschritt und <b>„Details ▸“</b>.}}

<h3>1.1 Die Werkzeugleiste oben</h3>
<p>Ganz oben liegt eine Leiste, die in <b>jedem</b> Bereich sichtbar bleibt:</p>
<table>
  <tr><th>Element</th><th>Bedeutung</th></tr>
  <tr><td><b>▶ Berechnen</b> (orange)</td>
      <td>Die <b>einzige Hauptaktion</b>. Sie speichert alles Offene, startet die Optimierung
      und schreibt danach Karte, PDF-Fahrpläne und Auswertung neu
      (<a href="#berechnen">Kapitel 5</a>).</td></tr>
  <tr><td><b>Zustandsanzeige</b> (Text daneben)</td>
      <td>Sagt, ob der angezeigte Plan noch stimmt: <i>„Nicht gespeichert“</i>,
      <i>„⚠ Daten geändert – Ergebnis veraltet“</i> (Sie haben Stammdaten oder Zusagen
      geändert, seit zuletzt gerechnet wurde) oder <i>„von Hand bearbeitet“</i>.</td></tr>
  <tr><td><b>Exportieren ▾</b></td>
      <td>Menü mit den fertigen Dateien: <b>Karte</b> · <b>Auswertung</b> · <b>Report</b> ·
      <b>Ausgabe-Ordner öffnen</b> (<a href="#export">Kapitel 11</a>).</td></tr>
  <tr><td><b>❓ Hilfe</b></td>
      <td>Öffnet diese Anleitung im Browser.</td></tr>
</table>

<h3>1.2 Die fünf Bereiche – in der Reihenfolge, in der man sie braucht</h3>
<table>
  <tr><th>Bereich</th><th>Wofür</th></tr>
  <tr><td><b>Planung</b><br><i>hier startet die App</i></td>
      <td><b>Der Arbeitsplatz.</b> Oben die fünf Kennzahlen („ist der Plan in Ordnung?“),
      darunter die <b>Zeitachse</b>, darunter Tourenliste, Fahrer, Karte und Inspector
      (<a href="#planung">Kapitel 6</a> und <a href="#gantt">Kapitel 7</a>).</td></tr>
  <tr><td><b>Auswertung</b></td>
      <td>Die Analysen zum Weitergeben: Kunden mit hohem Streckenanteil, freie Zeit in den
      Runden, Spät-Heimkehrer und die Parameteranalyse
      (<a href="#auswertung">Kapitel 9</a>).</td></tr>
  <tr><td><b>Zusagen</b></td>
      <td><b>Der zentrale Bereich.</b> Die Lieferzusagen und ihre Kosten: die vier Runden
      mit Abfahrt und Zusage, der Rückkehr-Modus, die Zeiten je Fahrer und die
      Parameteranalyse (<a href="#zusagen">Kapitel 4</a>).</td></tr>
  <tr><td><b>Stammdaten</b></td>
      <td><b>Kunden</b> und <b>Fahrer</b> – zwei Reiter, beide sortierbar und durchsuchbar
      (<a href="#daten">Kapitel 3</a>).</td></tr>
  <tr><td><b>Einstellungen</b></td>
      <td>Nur Technik: Depot, Rechenzeit, Zeitfaktor, Kartenmaterial
      (<a href="#berechnen">Kapitel 5</a>, <a href="#kartenmaterial">Kapitel 10</a>).</td></tr>
</table>
<div class="hinweis"><b>Es gibt keine „Speichern“-Knöpfe.</b> Das Programm speichert selbst:
beim Wechsel des Bereichs, mit <b>Strg+S</b>, vor jedem Lauf und beim Schließen des Fensters.
Vor dem Überschreiben legt es eine Sicherungskopie an (<a href="#dateien">Kapitel 12</a>).</div>
<div class="hinweis"><b>Voraussetzungen:</b> Die Berechnung läuft in Docker-Containern
(Datenbank&nbsp;+ Routing). Sie müssen dafür nichts von Hand starten. Nur das
<b>Kartenmaterial</b> muss einmalig eingerichtet sein; das geht per Dialog, siehe
<a href="#kartenmaterial">Kapitel 10</a>.</div>
"""},
    # ------------------------------------------------------------------ 2
    {"id": "modell", "titel": "2 · Das Modell verstehen", "html": """
<h2>2 · Das Modell verstehen (die Lieferzusage)</h2>
<p>Dieses Kapitel ist kein Beiwerk. Wer es überspringt, liest alle Zahlen dieses Programms
falsch. Es sind nur fünf Sätze – aber jeder davon entscheidet über die Fahrerzahl.</p>

<h3>2.1 Eine Runde ist eine Zusage an den Kunden</h3>
{{FORMEL:„Ihre erste Lieferung ist zwischen <b>06:30 und 09:15</b> bei Ihnen.“}}
<p>Eine <b>Runde</b> ist keine Fuhre und keine Tour. Sie ist eine <b>Zusage</b>: ein Zeitfenster,
in dem der Kunde seine Ware bekommt. Der Tag hat vier davon. Jede Runde hat zwei Uhrzeiten:</p>
<table>
  <tr><th>Größe</th><th>Bedeutung</th></tr>
  <tr><td><b>Abfahrt</b> (Rundenstart)</td>
      <td>Wann die Wagen dieser Runde am Depot losfahren. Eine <b>interne</b> Zahl – der Kunde
      sieht sie nie.</td></tr>
  <tr><td><b>Zusage</b></td>
      <td>Bis wann der <b>Kunde</b> seine Ware haben muss. Das ist die Zahl, die verkauft
      wurde.</td></tr>
</table>
<p>Beide stellen Sie im Bereich <b>Zusagen</b> ein (<a href="#zusagen">Kapitel 4</a>). Heute:</p>
<table>
  <tr><th>Runde</th><th>Abfahrt</th><th>Zusage beim Kunden</th><th>Fenster</th></tr>
  <tr><td>Runde 1</td><td>06:30</td><td>09:15</td><td>2:45&nbsp;h</td></tr>
  <tr><td>Runde 2</td><td>09:30</td><td>11:30</td><td><b>2:00&nbsp;h</b></td></tr>
  <tr><td>Runde 3</td><td>11:45</td><td>14:45</td><td>3:00&nbsp;h</td></tr>
  <tr><td>Runde 4</td><td>15:00</td><td>16:30</td><td>1:30&nbsp;h</td></tr>
</table>
{{DEUTUNG:<b>Halten Sie das Fenster neben die Zahl der Belieferungen</b> – die steht im Bereich
<b>Zusagen</b> neben jeder Runde. Eine Runde mit vielen Belieferungen und einem kurzen Fenster
ist der Engpass des Tages, und man sieht ihn schon hier, bevor irgendetwas gerechnet wurde. Was
eine halbe Stunde mehr für eine solche Runde bringt, rechnet die Anwendung selbst aus
(<a href="#zusagen">Kapitel 4.5</a>).}}
<div class="warnung"><b>An diesen acht Uhrzeiten hängt jede Zahl des Programms</b> – vor allem
die Fahrerzahl. Sie stehen deshalb an einer Stelle beisammen: im Bereich <b>Zusagen</b>.</div>

<h3>2.2 Die Zusage gilt am Kunden – nicht am Depot</h3>
<p>Das ist <b>die</b> Unterscheidung dieses Programms:</p>
{{FORMEL:Der Kunde muss <b>bis zur Zusage beliefert</b> sein.<br>
Der leere Wagen darf <b>danach</b> heimfahren.}}
<p>Dem Kunden hat niemand versprochen, dass der Lkw um 09:15 wieder im Hof steht – ihm wurde
versprochen, dass <b>seine Ware</b> um 09:15 da ist. Ein Wagen, der um 09:07 den letzten Kunden
in einem abgelegenen Ort beliefert und um 09:40 zurück ist, hat seine Zusage <b>gehalten</b>.</p>
<div class="hinweis"><b>Warum das so wichtig ist:</b> Rechnet man die Zusage als Rückkehrzeit
(„um 09:15 zurück im Hof“), verliert ein Wagen in ein abgelegenes Randgebiet 80 von 165 Minuten allein für Hin-
und Rückweg. Randkunden werden dann rechnerisch <b>unmöglich</b>, und die Planung braucht
deutlich mehr Fahrer. Was gelten soll, entscheiden Sie mit dem <b>Rückkehr-Schalter</b>
(<a href="#zusagen">Kapitel 4.2</a>) – das ist eine betriebliche Entscheidung, keine
technische.</div>
<div class="warnung"><b>Deshalb ist eine späte Rückkehr auf der Zeitachse KEINE Verspätung.</b>
Jeder Tourbalken ist zweigeteilt: <b>kräftig</b> = beim Kunden, <b>blass</b> = leer heim. Nur der
kräftige Teil muss vor der Zusage enden (<a href="#gantt">Kapitel 7</a>).</div>

<h3>2.3 Der Bedarf ist die Zahlungsklasse</h3>
<p>Jeder Kunde hat in den Stammdaten die Spalte <code>bedarf</code> mit einer Zahl von
<b>1 bis 4</b>. Sie ist <b>keine Liefermenge</b>. Sie sagt, <b>wie oft am Tag</b> dieser Kunde
beliefert wird – und das ist sein <b>Vertrag</b>: Wer mehr zahlt, wird öfter beliefert.</p>
{{FORMEL:<b>Runde k</b> beliefert alle Kunden mit <b>bedarf ≥ k</b>}}
<p>An einem Beispiel mit 20 Kunden:</p>
<table>
  <tr><th>bedarf</th><th>Kunden</th><th>fährt in Runde …</th></tr>
  <tr><td>1</td><td>9</td><td>1</td></tr>
  <tr><td>2</td><td>6</td><td>1, 2</td></tr>
  <tr><td>3</td><td>4</td><td>1, 2, 3</td></tr>
  <tr><td>4</td><td>1</td><td>1, 2, 3, 4</td></tr>
</table>
{{FORMEL:Runde 1: <b>20</b> · Runde 2: <b>11</b> · Runde 3: <b>5</b> · Runde 4: <b>1</b>
&nbsp;=&nbsp; <b>37 Belieferungen an 20 Kunden</b>}}
{{DEUTUNG:<b>Belieferungen sind nicht Kunden.</b> Ein Kunde mit <code>bedarf&nbsp;=&nbsp;3</code>
steht <b>dreimal</b> im Plan – dieselbe Adresse, drei verschiedene Runden. Überall dort, wo
das Programm „Belieferungen“ schreibt, zählt es <b>Anfahrten</b>, nicht Menschen. Deshalb steht
über der Tourtabelle immer beides – <i>„… Belieferungen an … Kunden“</i> – mit den Zahlen Ihres
eigenen Datenstands.}}
<div class="hinweis"><b>Der Bedarf ist nicht optimierbar.</b> Er ist ein Vertrag. Das Programm
darf keine Belieferung weglassen, um Kilometer zu sparen – es darf nur zeigen, welcher Vertrag
sich nicht mehr rechnet (<a href="#auswertung">Kapitel 9.3</a>).</div>

<h3>2.4 Wer spät heimkommt, fährt spät los – er fällt nicht aus</h3>
<p>Ein Fahrer fährt am Tag mehrere Runden. Zwischen zwei Runden steht er in der Zentrale:
zurückfahren, neu beladen, wieder raus. Das ist die <b>Beladezeit</b> (heute 15&nbsp;min).</p>
{{FORMEL:<b>Abfahrt in Runde k</b> = max( Rundenstart&nbsp;k ; Heimkehr aus Runde&nbsp;k−1 + Beladezeit )}}
<p>Ein Wagen, der um 11:48 zurück ist, startet Runde&nbsp;3 also um <b>12:03</b> statt 11:45 –
und schafft dort weniger Kunden. <b>Er fällt nicht aus. Und die Zusagen verschieben sich
nie.</b> Es gibt keinen aufsummierten Verzug: Wer zu spät ist, macht weniger; er hält niemanden
auf.</p>
<div class="hinweis">Diese Fälle heißen im Programm <b>Spät-Heimkehrer</b>. Sie sind kein Fehler,
sondern der <b>Preis</b> des Rückkehr-Schalters – und sie stehen mit Namen und Minuten in der
Auswertung (<a href="#auswertung">Kapitel 9.5</a>) und als ⚠ auf der Zeitachse.</div>

<h3>2.5 Prio heißt „nicht als LETZTER“ – nicht „zuerst“</h3>
<p>Ein Prio-Kunde soll nicht am Ende der Fahrt drankommen. Er soll <b>nicht</b> unbedingt als
Erster beliefert werden – das ist ein wichtiger Unterschied, und er ist bares Geld: Müsste ein
Premium-Kunde 40&nbsp;km draußen unbedingt <i>zuerst</i> beliefert werden, zwänge das eine
Extraschleife, und bei Fenstern, die schon randvoll sind, kippen dadurch andere Kunden ganz
heraus.</p>
{{FORMEL:Ein <b>Prio-1</b>-Kunde muss in den ersten <b>60&nbsp;%</b> seines Rundenfensters
beliefert sein.}}
<p>In Runde&nbsp;1 (06:30–09:15, also 165&nbsp;Minuten) heißt das: <b>bis 08:09</b> statt bis
09:15. Die Route darf trotzdem effizient liegen – sie hat nur ein engeres Fenster.</p>
<div class="hinweis"><b>Woher die Prio kommt, stellen Sie ein.</b> Heute leitet das Programm sie
aus der Zahlungsklasse ab: <code>bedarf</code> 3 oder 4 → Prio&nbsp;1. Wie viele
Belieferungen das bei Ihren Daten sind, steht im Bereich <b>Zusagen</b>. Die Spalte
<code>prio</code> in den Stammdaten bleibt dabei
außen vor. Umstellbar im Bereich <b>Zusagen</b> (<a href="#zusagen">Kapitel 4.4</a>).</div>

<h3>2.6 Was es NICHT gibt</h3>
<table>
  <tr><th>Nicht im Modell</th><th>Warum</th></tr>
  <tr><td><b>Ladekapazität / Füllgrad</b></td>
      <td>Kein einschränkender Faktor – kein Wagen fährt zurück, weil er voll ist. Was die
      Touren begrenzt, ist die <b>Zeit</b>.</td></tr>
  <tr><td><b>Liefermengen</b></td>
      <td>Der <code>bedarf</code> ist eine <b>Häufigkeit</b>, keine Menge
      (<a href="#modell">Kapitel 2.3</a>).</td></tr>
  <tr><td><b>Fixierte Abfahrtszeiten je Tour</b></td>
      <td>Die <b>Runde</b> setzt die Abfahrt: <code>max(Rundenstart, Heimkehr&nbsp;+&nbsp;Beladezeit)</code>.
      Eine zweite Uhrzeit daneben wäre ein Widerspruch. Wollen Sie andere Zeiten, ändern Sie
      die <b>Rundenzeiten</b>.</td></tr>
</table>
"""},
    # ------------------------------------------------------------------ 3
    {"id": "daten", "titel": "3 · Stammdaten pflegen", "html": """
<h2>3 · Stammdaten pflegen (Kunden und Fahrer)</h2>
<p>Im Bereich <b>Stammdaten</b> steht, was <b>feststeht</b>: wer beliefert wird (Kunden) und
wer fährt (Fahrer). Zwei Reiter, jeder eine editierbare Tabelle, jede eine CSV-Datei unter
<code>daten/</code> (<a href="#dateien">Kapitel 12</a>).</p>
<div class="hinweis"><b>Beide Tabellen lassen sich sortieren und durchsuchen.</b> Ein Klick auf
eine <b>Kopfzeile</b> sortiert nach dieser Spalte (nochmal klicken = umgekehrt). Das
<b>Suchfeld</b> darüber blendet alles aus, was nicht passt – es <b>löscht nichts</b>: Was
ausgeblendet ist, bleibt in der Datei und wird weiter beliefert.</div>
<div class="hinweis"><b>Speichern passiert von selbst.</b> Geschrieben wird, sobald Sie den
Bereich wechseln, mit <b>Strg+S</b>, vor jedem <b>▶ Berechnen</b> und beim Schließen. Vor dem
Überschreiben entsteht eine Sicherungskopie (<code>daten/kunden.csv.bak</code>). Das
<b>Löschen von Zeilen</b> fragt vorher nach.</div>

<h3>3.1 Kunden</h3>
<p>Der Reiter <b>Kunden</b> ist die Lieferliste (<code>daten/kunden.csv</code>).</p>
{{IMG:gui_kunden.png|Stammdaten, Reiter „Kunden“: die Lieferliste. Oben das Suchfeld, die Kopfzeilen sortieren. Die Spalte „bedarf“ (1…4) entscheidet, in welchen Runden der Kunde vorkommt.}}
<table>
  <tr><th>Spalte</th><th>Bedeutung</th></tr>
  <tr><td><code>kundennr, name, strasse, plz, ort</code></td><td>Stammdaten – <b>Pflicht</b>.
      Die Kundennummer muss eindeutig sein.</td></tr>
  <tr><td><code>bedarf</code></td><td><b>Wie oft dieser Kunde am Tag beliefert wird</b> (1…4) –
      <b>Pflicht</b>. Seine <b>Zahlungsklasse</b>, keine Menge. Daraus entstehen die Runden
      (<a href="#modell">Kapitel 2.3</a>).</td></tr>
  <tr><td><code>prio</code></td><td>1, 2 oder 3. Wirkt nur, wenn Sie im Bereich <b>Zusagen</b>
      die Prio-Quelle auf <i>„aus der Spalte prio“</i> stellen; sonst kommt die Prio aus dem
      <code>bedarf</code> (<a href="#modell">Kapitel 2.5</a>).</td></tr>
  <tr><td><code>lat, lon</code></td><td>Koordinaten. Können leer bleiben und per
      <b>„Adresse → Koordinaten“</b> gefüllt werden. <b>Ohne Koordinaten kein Kunde im
      Plan.</b></td></tr>
  <tr><td><code>zeitfenster_von</code>, <code>zeitfenster_bis</code>, <code>fix_ankunft</code></td>
      <td>Eine <b>zusätzliche</b> Zeitbedingung für genau diesen Kunden (HH:MM), z.&nbsp;B. eine
      Mittagspause. Leer = es gilt allein das Rundenfenster. Siehe 3.3.</td></tr>
  <tr><td><code>split</code>, <code>split_teil1/2</code></td>
      <td>Stammen aus einem Mengen-Modell und bleiben leer. <b>Ohne Wirkung.</b></td></tr>
</table>
<ol class="schritte">
  <li><b>„Zeile hinzufügen“</b> klicken und die Stammdaten eintragen – <code>bedarf</code>
      nicht vergessen.</li>
  <li>Zeile markieren, <b>„Adresse → Koordinaten“</b> klicken (Geokodierung, Internet nötig) –
      <code>lat/lon</code> werden gefüllt.</li>
  <li>Fertig. Gespeichert wird beim Bereichswechsel oder mit <b>Strg+S</b>.</li>
</ol>
{{DEUTUNG:Die wichtigste Spalte ist <b><code>bedarf</code></b>: Sie allein bestimmt, wie oft
dieser Kunde am Tag angefahren wird. Steht dort eine <b>4</b>, taucht der Kunde in <b>allen
vier</b> Runden auf – und verursacht damit vier Anfahrten. Sechs Kunden haben heute eine 4;
sie gehören zu den teuersten des Tages (<a href="#auswertung">Kapitel 9.3</a>).}}
<div class="hinweis"><b>Excel-Import:</b> <i>„Aus Excel importieren…“</i> übernimmt eine
komplette Kundenliste aus einer <code>.xlsx</code>-Datei (dieselben Spaltennamen, Kopfzeile in
Zeile&nbsp;1). Nach dem Import prüfen und geokodieren.</div>
<div class="warnung"><b>Stolperfalle:</b> Gespeicherte Änderungen sind noch keine neuen Touren.
In die Optimierung kommen sie erst mit dem nächsten <b>▶ Berechnen</b>. Solange zeigt die
Werkzeugleiste <i>„⚠ Daten geändert – Ergebnis veraltet“</i>.</div>

<h3>3.2 Fahrer</h3>
<p><code>daten/fahrer.csv</code> – die <b>Menschen</b>, mit ihren Wochenstunden. Wer welches
Fahrzeug fährt, ergibt sich aus dem Plan; hier steht, <b>wie viel</b> jemand kann.</p>
{{FORMEL:<b>Arbeitstag</b> = Wochenstunden ÷ Tage pro Woche &nbsp;&nbsp;(z.&nbsp;B. 20&nbsp;h ÷ 5 = 4:00&nbsp;h)}}
<p>Leer lassen heißt: Es gilt der allgemeine Arbeitstag aus dem Bereich <b>Zusagen</b> (heute
10:00&nbsp;h). Der Knopf <b>„Aus Fahrzeugen übernehmen“</b> legt für jeden Namen, der schon an
einem Fahrzeug steht, eine Zeile an – Sie tragen nur noch die Stunden ein.</p>
{{IMG:gui_fahrer.png|Stammdaten, Reiter „Fahrer“: Wochenstunden je Mensch. Leer = allgemeiner Arbeitstag. Auch hier: Suchfeld und sortierbare Kopfzeilen.}}
<div class="warnung"><b>Ein Name, zwei Fahrzeuge – das rächt sich.</b> Steht derselbe Fahrername
an zwei Wagen, wirft die Planung beide zu <b>einem Menschen</b> zusammen: Seine Touren
überschneiden sich, und die Fahrerzahl sinkt scheinbar. Das Programm meldet diesen Fall im
Klartext („Ein Name, zwei Fahrzeuge“).</div>

<h3>3.3 Ein eigenes Zeitfenster für einen einzelnen Kunden</h3>
<p>Das Rundenfenster gilt für <b>alle</b> Kunden einer Runde. Braucht ein <b>einzelner</b> Kunde
darüber hinaus eine Bedingung – „nicht zwischen 12 und 13 Uhr, da ist Mittagspause“ –, tragen
Sie das in seiner Zeile ein:</p>
<table>
  <tr><th>Feld</th><th>Wirkung</th><th>Verletzt, wenn …</th></tr>
  <tr><td><code>zeitfenster_von</code></td><td><b>Untergrenze</b> – früher da ⇒ <b>warten</b>.</td>
      <td>nie (es entsteht nur Wartezeit)</td></tr>
  <tr><td><code>zeitfenster_bis</code></td><td><b>Obergrenze</b>.</td>
      <td>Ankunft &gt; <code>zeitfenster_bis</code></td></tr>
  <tr><td><code>fix_ankunft</code></td><td><b>Beides</b>: früher da ⇒ warten; später ⇒
      Verletzung.</td><td>Ankunft &gt; <code>fix_ankunft</code></td></tr>
</table>
<div class="warnung"><b>Diese Felder wirken ZUSÄTZLICH zur Zusage der Runde, nicht statt ihrer.</b>
Ein Kunde in Runde&nbsp;1 (06:30–09:15) mit <code>zeitfenster_von&nbsp;=&nbsp;10:00</code> ist
<b>unerfüllbar</b> – er landet mit Begründung unter „Ohne Lieferung“
(<a href="#k-fenster">Anhang A.14</a>). In den heutigen Daten sind diese Spalten <b>leer</b>:
Es gilt allein das Rundenfenster.</div>
"""},
    # ------------------------------------------------------------------ 4
    {"id": "zusagen", "titel": "4 · Zusagen (das Cockpit)", "html": """
<h2>4 · Zusagen – die Lieferzusagen und ihre Kosten</h2>
<p><b>Der zentrale Bereich des Programms.</b> Alle <i>einstellbaren</i> Werte stehen hier an
einer Stelle – und nur diese. Jeder von ihnen trägt sichtbar die Marke <b>„EINSTELLBAR“</b>;
was vorgegeben ist, steht darüber im grünen Kasten <b>FEST</b>.</p>
<p>Der Sinn ist nicht, eine Zahl auszurechnen, sondern eine <b>Entscheidung vorzubereiten</b>:
<i>„Wenn die Autos zur Zusage zurück im Hof sein sollen, brauche ich mehr Fahrer – und einzelne
Kunden fallen ganz raus. Wenn nur die Lieferung beim Kunden zählt, komme ich mit weniger
aus.“</i></p>
<p>Drei Reiter, drei Fragen:</p>
<table>
  <tr><th>Reiter</th><th>Frage</th></tr>
  <tr><td><b>Lieferzusagen</b></td>
      <td>Die vier Runden (Abfahrt und Zusage) und der <b>Rückkehr-Modus</b>.</td></tr>
  <tr><td><b>Fahrer und Zeiten</b></td>
      <td>Belade-, Halte- und Arbeitszeit – und die <b>Priorität</b>.</td></tr>
  <tr><td><b>Parameteranalyse</b></td>
      <td>Die <b>Entscheidungsliste</b>: Wirkung, Kosten und Voraussetzung jeder Änderung.</td></tr>
</table>

<h3>4.1 Der Kasten oben: FEST – und der Wächter</h3>
<p>Über den Reitern stehen zwei Dinge, die <b>immer</b> gelten:</p>
<ul>
  <li><b>FEST</b> (grün): die Kunden mit ihren Adressen · die Belieferungen aus dem
      <code>bedarf</code> · die Fahrzeuge · die Fahrzeiten aus der Karte. Darüber wird nicht
      verhandelt.</li>
  <li><b>Der Parameter-Wächter</b> (gelb, erscheint nur im Ernstfall): Er sagt Ihnen, wenn der
      angezeigte Plan zu <b>anderen Werten</b> gehört als denen, die hier eingestellt sind – und
      er nennt sie beim Namen: <i>„Runde 2 · Abfahrt: 09:45 → 09:30“</i>.</li>
</ul>
<div class="warnung"><b>Warum es den Wächter gibt:</b> Ein Plan kann frisch gerechnet und
trotzdem falsch sein – nämlich dann, wenn er mit Rundenzeiten gerechnet wurde, die inzwischen
niemand mehr so eingestellt hat. Der Hinweis „Ergebnis veraltet“ hilft dagegen nicht: Es
<i>war</i> ja neu gerechnet. Nur wusste niemand, <b>was</b> anders war. Genau das sagt der
Wächter – und der Unterschied betrug einmal <b>zwei Fahrer und 207&nbsp;km</b>.</div>
{{IMG:gui_zusagen.png|Bereich „Zusagen“, Reiter „Lieferzusagen“: oben der Kasten FEST, darunter die vier Runden mit Abfahrt und Zusage – und der Rückkehr-Modus.}}
{{DEUTUNG:Rechts neben jedem Kasten steht, was der Wert im <b>letzten Lauf</b> tatsächlich
bewirkt hat: wie viele Touren die Runde brauchte, wann die letzte Lieferung war, wie viele Wagen
spät heimkamen. Die Seite behauptet nichts – sie zeigt, was herausgekommen ist.}}

<h3>4.2 Der Rückkehr-Modus</h3>
<p>Er legt fest, wo die Zusage endet. Drei Möglichkeiten:</p>
<table>
  <tr><th>Modus</th><th>Was er bedeutet</th></tr>
  <tr><td><b>Zurück im Hof</b></td>
      <td>Der Wagen muss <b>zur Zusage zurück im Depot</b> sein. Jeder ist pünktlich für die
      nächste Runde bereit – aber jeder zahlt die <b>leere Rückfahrt aus seinem
      Zeitfenster</b>. Kostet Reichweite und damit Fahrer; entfernte Kunden können unerreichbar
      werden.</td></tr>
  <tr><td><b>Weich (Verspätung kostet)</b><br><i>heute eingestellt</i></td>
      <td>Der Wagen darf spät heimkommen, es <b>kostet ihn aber etwas</b>. Die Planung wägt
      selbst ab, ob die Reichweite den Verzug wert ist. In der Regel der sparsamste
      Modus.</td></tr>
  <tr><td><b>Beim Kunden geliefert</b></td>
      <td>Nur die Zusage <b>am Kunden</b> zählt; danach darf der Wagen leer heimfahren. Größte
      Reichweite – aber wer spät heimkommt, startet die nächste Runde später und schafft dort
      weniger.</td></tr>
</table>
<p>Was der Schalter <b>in Ihren Daten</b> kostet, rechnet der Knopf
<b>„⇄ Varianten vergleichen“</b> im dritten Reiter aus: Er rechnet alle drei Modi mit derselben
Rechenzeit durch und stellt Fahrer, Touren, Kilometer, gebrochene Zusagen und das Tagesende
nebeneinander – als Tabelle und als Balken.</p>
<div class="hinweis">Neben jedem Modus steht, was der <b>letzte Lauf</b> ergeben hat. Hier steht
bewusst <b>keine</b> fest eingebaute Vergleichszahl: Eine Zahl aus einem alten Probelauf wäre
beim nächsten Datenstand schlicht falsch.</div>

<h3>4.3 Die vier Runden: Abfahrt und Zusage</h3>
<p>Pro Runde zwei Uhrzeiten (<a href="#modell">Kapitel 2.1</a>). Das Feld <b>Fenster</b> rechnet
die Spanne sofort mit, und rechts steht, was der letzte Lauf daraus gemacht hat: Touren, letzte
Lieferung, Spät-Heimkehrer.</p>
<div class="warnung"><b>Das Programm prüft die acht Uhrzeiten sofort</b> und meldet die drei
Widersprüche, die einen Plan unfahrbar machen, <i>bevor</i> gerechnet wird: eine Zusage
<b>vor</b> der Abfahrt, vertauschte Runden, und <b>überlappende Fenster</b> (dann kann ein Wagen
nicht beide Runden fahren). Steht der Tag insgesamt länger als ein Fahrertag, sagt es das
ebenfalls – das ist erlaubt, es braucht dann eben Schichten.</div>
<div class="hinweis"><b>Die Grenze zwischen Runde 2 und Runde 3 wirkt besonders stark.</b>
Die beiden Runden sind unterschiedlich dicht belegt: Wer die Grenze zwischen ihnen nach hinten
schiebt, verlängert die engere Runde auf Kosten der weiteren – <b>der Tag bleibt gleich
lang</b>. Die Parameteranalyse (4.5) rechnet das durch.</div>

<h3>4.4 Prio und die Zeiten am Menschen (Reiter 2)</h3>
{{IMG:gui_zusagen_leute.png|Reiter „Fahrer und Zeiten“: links Belade-, Halte- und Arbeitszeit, rechts die Priorität.}}
<table>
  <tr><th>Wert</th><th>heute</th><th>Was daran hängt</th></tr>
  <tr><td><b>Beladezeit je Tourwechsel</b></td><td>15&nbsp;min</td>
      <td>Die Pause zwischen zwei Touren desselben Fahrers. Sie entscheidet mit, ob er die
      nächste Runde noch <b>rechtzeitig</b> übernimmt. Wer fünf kurze Touren fährt, zahlt sie
      viermal.</td></tr>
  <tr><td><b>Haltezeit je Kunde</b></td><td>3&nbsp;min</td>
      <td>Standzeit beim Kunden (abladen, quittieren). <b>Sie fällt bei jeder Belieferung an und
      multipliziert sich mit deren Zahl</b> – jede zusätzliche Minute summiert sich über den Tag
      zu mehreren Stunden. Was der eingestellte Wert im Plan bewirkt, steht in der Auswertung
      unter <b>„Parameter dieses Laufs“</b>.</td></tr>
  <tr><td><b>Arbeitszeit eines Fahrers</b></td><td>10:00&nbsp;h</td>
      <td>Der Arbeitstag <b>eines Menschen</b> – Bezugsgröße jeder Auslastungszahl. Sie begrenzt,
      wie viele Runden ein Fahrer übernehmen kann.</td></tr>
  <tr><td><b>Prio 1 beliefert in den ersten … %</b></td><td>60&nbsp;%</td>
      <td>Anteil des Rundenfensters, in dem ein Prio-1-Kunde beliefert sein muss. 60&nbsp;% eines
      Fensters von 06:30–09:15 bedeutet: spätestens
      <b>08:09</b>. Je <b>kleiner</b> der Wert, desto härter die Bedingung – und desto
      teurer.</td></tr>
  <tr><td><b>Woher kommt die Prio?</b></td><td>aus dem Bedarf</td>
      <td>Drei Möglichkeiten: <i>aus dem Bedarf</i> (wer öfter beliefert wird, zahlt mehr) ·
      <i>aus der Spalte „prio“</i> · <i>keine Prio</i>. Darunter steht, wie viele Belieferungen
      das im letzten Lauf betraf.</td></tr>
</table>
{{DEUTUNG:<b>Die Haltezeit fällt bei jeder Belieferung an und multipliziert sich mit deren
Zahl.</b> Eine Minute je Stopp summiert sich über alle Belieferungen eines Tages zu mehreren
Stunden – ein spürbarer Anteil eines Fahrertages. Die Parameteranalyse (4.5) rechnet aus, was
eine Minute weniger im ganzen Plan bewirkt.}}

<h3>4.5 „🔎 Verbesserungen suchen“ – die Entscheidungsliste (Reiter 3)</h3>
<p>Der Knopf rechnet die Parameter der Reihe nach durch – die Grenzen zwischen den Runden, einen
früheren Tagesstart, ein späteres Tagesende, den Rückkehr-Modus, Belade- und Haltezeit – und
legt das Ergebnis als <b>Entscheidungsliste</b> hin. Vier Spalten:</p>
{{FORMEL:<b>Änderung</b> &nbsp;·&nbsp; <b>Wirkung</b> &nbsp;·&nbsp; <b>Kosten</b> &nbsp;·&nbsp; <b>Voraussetzung</b>}}
{{IMG:gui_zusagen_besser.png|Reiter „Parameteranalyse“: die Entscheidungsliste, darunter dieselben Zahlen als Balken – und der Vergleich der drei Rückkehr-Modi.}}
{{DEUTUNG:Jede Zeile ist eine <b>Frage</b>, keine Anweisung: „Können die Kunden der Runde 2 eine
halbe Stunde später beliefert werden?“ Darunter stehen dieselben Zahlen noch einmal als
<b>Balken</b> – mit der Grundlinie als Bezug. Und unter <b>„▸ Was nichts bringt“</b> stehen die
Varianten, die <b>nichts</b> gebracht haben. Auch das ist ein Ergebnis: Es probiert sie sonst
jemand ein zweites Mal.}}
<ol class="schritte">
  <li>Im Bereich <b>Zusagen</b> auf den Reiter <b>„Parameteranalyse“</b> gehen.</li>
  <li>Rechenzeit je Variante wählen (60&nbsp;s ist ein guter Kompromiss; der ganze Durchlauf
      dauert dann rund eine Viertelstunde – es sind gut ein Dutzend Solverläufe).</li>
  <li><b>„🔎 Verbesserungen suchen“</b> klicken und warten. Das Ergebnis bleibt gespeichert und
      steht auch in der <b>Auswertung</b> und im <b>Report</b>.</li>
  <li>Die Zeilen durchgehen und entscheiden.</li>
  <li>Ist eine Änderung beschlossen: Wert oben eintragen, <b>▶ Berechnen</b> mit voller
      Rechenzeit.</li>
</ol>
<div class="warnung"><b>Das ist ein Vergleich von PARAMETERN, kein fertiger Plan.</b> Jede
Variante – die <b>Grundlinie eingeschlossen</b> – wird mit derselben, kurzen Rechenzeit
gerechnet. Deshalb kann die Grundlinie dort eine andere Fahrerzahl zeigen als Ihr Produktivlauf
mit voller Rechenzeit. Beides ist richtig: Verglichen werden darf nur Gleiches mit Gleichem,
sonst misst man den Solver statt den Parameter. <b>Die endgültige Zahl braucht einen vollen
Lauf</b> mit dem gewählten Parametersatz.</div>
<div class="hinweis"><b>Warum die Liste veraltet:</b> Ändern Sie oben eine Rundenzeit oder den
Modus, wird die Entscheidungsliste sofort als veraltet markiert – sie gehört ja zu den vorherigen
Zusagen. Dasselbe meldet die Auswertung.</div>
"""},
    # ------------------------------------------------------------------ 5
    {"id": "berechnen", "titel": "5 · Berechnen", "html": """
<h2>5 · Berechnen (Bereich „Einstellungen“ und die Hauptaktion)</h2>
<p>Im Bereich <b>Einstellungen</b> steht nur <b>Technik</b>: von wo die Touren starten (Depot),
wie lange gerechnet werden darf, und welches Kartenmaterial benutzt wird. Alles, worüber sich
verhandeln lässt, steht im Bereich <b>Zusagen</b> (<a href="#zusagen">Kapitel 4</a>) – es gehört
nicht zwischen technische Schalter.</p>
<ol class="schritte">
  <li>In der Seitenspalte auf <b>Einstellungen</b> gehen.</li>
  <li><b>Depot festlegen:</b> Name eintragen, Adresse in das Adressfeld schreiben und
      <b>„Adresse → Koordinaten“</b> klicken.</li>
  <li>Die <b>Zusagen</b> prüfen – die eigentlich wichtigen Werte stehen dort.</li>
  <li>Oben auf <b>▶ Berechnen</b> klicken. Der Fortschritt läuft unten in der Statusleiste
      („Import … Matrix … Optimieren … Karte erzeugen …“); Details zeigt
      <b>„Details ▸“</b>.</li>
  <li>Nach dem Lauf in der <b>Planung</b> die fünf Kennzahlen prüfen
      (<a href="#planung">Kapitel 6.1</a>).</li>
</ol>
{{IMG:gui_einstellungen.png|Bereich „Einstellungen“: links das Depot, rechts die Technik, darunter das Kartenmaterial. Die einstellbaren Werte stehen bewusst nicht hier.}}
{{DEUTUNG:Der graue Satz ganz oben sagt es: <i>„Technik. Die einstellbaren Werte (Runden,
Zusagen, Rückkehr-Modus, Priorität, Belade-/Halte-/Arbeitszeit) stehen im Bereich Zusagen.“</i> Wer hier
etwas sucht, was mit den <b>Kunden</b> zu tun hat, sucht am falschen Ort. Jedes Feld erklärt sich
beim Darüberfahren mit der Maus – dort steht auch der technische Name, unter dem der Wert in der
Datei <code>.env</code> landet.}}
<table>
  <tr><th>Parameter</th><th>Bedeutung</th><th>heute</th></tr>
  <tr><td><b>Depot / Zentrale</b></td>
      <td>Start- und Zielort <b>aller</b> Touren.</td>
      <td>Zentrale (Beispiel) – eigene Adresse in der .env setzen</td></tr>
  <tr><td><b>Tourstart</b></td>
      <td>Wann der Arbeitstag beginnt. Er gilt für Touren <b>ohne</b> Runde; im Runden-Modell
      setzt die <b>Runde</b> die Abfahrt.</td><td>06:30</td></tr>
  <tr><td><b>Max. Dauer EINER Tour</b></td>
      <td>Obergrenze für eine <b>einzelne</b> Tour. <b>Nicht</b> der Arbeitstag eines Fahrers
      (der steht in den Zusagen); ein Fahrer fährt mehrere Touren
      (<a href="#k-max-vs-arbeit">Anhang A.12</a>).</td><td>12,0&nbsp;h</td></tr>
  <tr><td><b>Rechenzeit des Solvers</b></td>
      <td>Wie lange die Optimierung suchen darf. Mehr Zeit = bessere Touren; das Ergebnis ist
      aber auch vorher schon gültig. <b>Unter 180&nbsp;s streuen die Ergebnisse stark</b> –
      derselbe Datensatz lieferte einmal 10 und einmal 12 Touren.</td><td>420&nbsp;s</td></tr>
  <tr><td><b>Zeitfaktor</b></td>
      <td>Streckt oder staucht <b>alle</b> Fahrzeiten aus der Karte. 1,20 = es dauert real
      20&nbsp;% länger (Stadtverkehr, Parkplatzsuche, Winter). Der Parameter dafür, wenn die
      Fahrer sagen: „So schnell schafft das keiner.“
      (<a href="#k-fahrzeit">Anhang A.3</a>)</td><td>1,00</td></tr>
  <tr><td><b>Zufalls-Startwert</b></td>
      <td>Gleicher Startwert + gleiche Daten = dasselbe Ergebnis. Nur zum Vergleichen zweier
      Läufe nötig.</td><td>42</td></tr>
</table>
<div class="hinweis"><b>Wie lange dauert ein Lauf?</b> Grob: die Rechenzeit des Solvers
(7&nbsp;Minuten) plus ein paar Minuten für Import, Entfernungsmatrix und die Ausgaben. Beim
allerersten Lauf kommt einmalig das Herunterladen der Docker-Images dazu.</div>
<div class="warnung"><b>▶ Berechnen erzeugt einen komplett neuen Plan.</b> Von Hand gesetzte
Stopp-Reihenfolgen aus dem Routen-Editor gehen dabei verloren; das Programm warnt vorher, wenn
der Plan <i>„von Hand bearbeitet“</i> ist. <b>Stammdaten und Zusagen überleben</b> – sie sind ja
die Eingabe.</div>
"""},
    # ------------------------------------------------------------------ 6
    {"id": "planung", "titel": "6 · Planung: der Arbeitsplatz", "html": """
<h2>6 · Planung – der Arbeitsplatz</h2>
<p>Der Bereich <b>Planung</b> ist die Startseite der Anwendung. Er führt alles zusammen, was Sie
über den Tag wissen müssen, von oben nach unten:</p>
<ol class="schritte">
  <li>die <b>fünf Kennzahlen</b> – ist der Plan überhaupt in Ordnung?</li>
  <li>die <b>Zeitachse</b> (der Gantt) – hält der Plan die Zusagen? Wo ist noch Luft?
      (<a href="#gantt">Kapitel 7</a>)</li>
  <li>darunter drei Reiter – <b>Touren · Fahrer · Alle Touren</b> – neben <b>Karte</b> und
      <b>Inspector</b>.</li>
</ol>
<p><b>Eine Auswahl für alles:</b> Was Sie hier anklicken, ist überall markiert – in der Liste,
auf der Zeitachse und auf der Karte.</p>

<h3>6.1 Die fünf Kennzahlen</h3>
<table>
  <tr><th>Kennzahl</th><th>Was sie sagt</th><th>Was zu tun ist</th></tr>
  <tr><td><b>Ohne Lieferung</b></td>
      <td>Kunden, die <b>keine Lieferung</b> bekommen – meist, weil eine Zusage nicht erfüllbar
      war. <b>Die wichtigste Zahl der ganzen Anwendung.</b></td>
      <td>Der rote Kasten darunter nennt Kunde und Grund im Klartext. Rundenfenster lockern
      (<a href="#zusagen">Kapitel 4.3</a>) und neu rechnen.</td></tr>
  <tr><td><b>Probleme</b></td>
      <td>Verletzungen im Plan: gerissene Zeitfenster, überschrittene Tourdauer – <b>und ein
      Schichtplan, der nicht aufgeht</b> (ein Fahrer erreicht seine nächste Runde nicht
      mehr).</td>
      <td>Die Tour anklicken – der <b>Inspector</b> listet ihre Probleme einzeln.</td></tr>
  <tr><td><b>Touren / Fahrer</b></td>
      <td>Wie viele Touren – und wie viele <b>Menschen</b> sie fahren. Der zweite Wert ist
      kleiner, weil ein Fahrer mehrere <b>Runden</b> nacheinander fährt. Diese Zahl kommt aus dem
      <b>Solver</b>, sie ist keine Schätzung (<a href="#k-fahrer">Anhang A.7</a>).</td>
      <td>Zu viele Fahrer? Die <b>Rundenzeiten</b> wirken am stärksten – „🔎 Verbesserungen
      suchen“ rechnet aus, welcher.</td></tr>
  <tr><td><b>Strecke / Dauer</b></td>
      <td>Gesamt-Kilometer und die Summe aller Tourdauern – die Kostenfrage.</td>
      <td>Ausreißer suchen: <b>Auswertung → „Kunden mit dem höchsten Streckenanteil“</b>
      (<a href="#auswertung">Kapitel 9.3</a>).</td></tr>
  <tr><td><b>Ø Auslastung</b></td>
      <td>Wie voll die Arbeitstage sind – <b>je Fahrer</b>, nicht je Tour
      (<a href="#k-zeit">Anhang A.1</a>).</td>
      <td>Dauerhaft niedrige Werte heißen: Der Tag ist ungleich verteilt.</td></tr>
</table>
{{DEUTUNG:Eine Kennzahl mit <b>rotem Streifen</b> verlangt eine Entscheidung – „Ohne Lieferung“
und „Probleme“ färben sich, sobald sie über 0 stehen. Einen <b>Füllgrad</b> der Fahrzeuge gibt es
nicht: Die Ladekapazität begrenzt hier nichts. Was zählt, ist die <b>Zeit</b>.}}
<div class="warnung"><b>Die Auslastung gehört dem MENSCHEN, nicht der Tour.</b> „Tourdauer ÷
Arbeitstag“ ergäbe rund <b>25&nbsp;%</b> – und das wäre grob irreführend, denn ein Fahrer fährt
bis zu vier Touren. Je <b>Fahrer</b> sind es <b>rund 70&nbsp;%</b>, und einzelne stehen bei
94–98&nbsp;%: <b>Bei denen geht nichts mehr dazu.</b></div>

<h3>6.2 Reiter „Touren“ – der minutengenaue Fahrplan</h3>
<p>Alle Touren als Baum; jede lässt sich aufklappen. Darunter erscheint jeder Stopp mit
Reihenfolge, <b>Ankunftszeit</b>, Name und Adresse. Hier finden Fahrer und Disposition die
Antwort auf „Wer ist wann wo?“.</p>
<p>Der Schalter <b>„Nach Fahrer gruppieren“</b> ist bei einem Plan mit Runden <b>von vornherein
eingeschaltet</b>. Er stellt die Frage um von „Welche Stopps hat diese Tour?“ auf <b>„Wer fährt
was, und geht sein Tag auf?“</b>. Die Touren hängen dann nach Runde sortiert unter ihrem
Fahrer:</p>
{{FORMEL:<b>Fahrer 1</b> · 06:30–16:05 · 9:35 h Arbeitstag · 3 Tour(en) · 6:39 h unterwegs<br>
&nbsp;&nbsp;&nbsp;&nbsp;Tour 1 · Runde 1 · Wagen 1 · 06:30–09:13 · 134,0 km<br>
&nbsp;&nbsp;&nbsp;&nbsp;<i>↻ 15 min laden</i><br>
&nbsp;&nbsp;&nbsp;&nbsp;Tour 12 · Runde 2 · Wagen 1 · 09:30–12:20 · 151,1 km}}
<p>Zwischen zwei Touren steht die <b>Beladezeit</b> als eigene Zeile. Wird sie rot, ist der
Fahrer zu knapp zurück. <b>Die Zeitachse oben schaltet mit um.</b></p>
<div class="hinweis"><b>Mehrere Touren gleichzeitig ansehen:</b> Mit <b>Strg</b> oder
<b>Umschalt</b> mehrere Zeilen markieren – dann liegen <b>alle</b> auf der Karte. So beantworten
Sie die Frage, die man an einer einzelnen Route nicht stellen kann: <i>„Passt das räumlich
überhaupt zusammen?“</i></div>
<p><b>Rechtsklick auf eine Tour:</b></p>
<table>
  <tr><th>Menüpunkt</th><th>Wirkung</th></tr>
  <tr><td><b>Tour N soll jemand anders fahren…</b></td>
      <td>Gibt <b>diese eine Tour</b> einem anderen Fahrer (öffnet den Routen-Editor mit dem
      passenden Dialog).</td></tr>
  <tr><td><b>Fahrername von Wagen N ändern…</b></td>
      <td>Ändert den Namen am <b>Fahrzeug</b> – das gilt für <b>alle</b> Runden dieses Wagens.
      Zwei verschiedene Dinge, deshalb zwei Menüpunkte.</td></tr>
  <tr><td><b>PDF-Fahrplan öffnen</b> · <b>Karte nur für Tour N</b></td>
      <td>Die Ausgaben für genau diese Tour (<a href="#export">Kapitel 11</a>).</td></tr>
  <tr><td><b>Route bearbeiten…</b></td>
      <td>Öffnet den <b>Routen-Editor</b> (<a href="#editor">Kapitel 8</a>). Doppelklick tut
      dasselbe.</td></tr>
</table>

<h3>6.3 Reiter „Fahrer“ – hier steht die eigentliche Aussage</h3>
<p>Je <b>Mensch</b> eine Zeile: seine Touren, der Zeitraum vom ersten Aufbruch bis zur letzten
Rückkehr, die Zeit unterwegs und die <b>Auslastung seines Arbeitstages</b>.</p>
{{IMG:gui_planung_fahrer.png|Reiter „Fahrer“: eine Zeile je Mensch. Wer hier einen Fahrer anwählt, sieht ALLE seine Touren des Tages auf der Karte.}}
{{DEUTUNG:<b>Das ist die Ersparnis, und sie ist echt.</b> 31&nbsp;Touren – aber nur elf Menschen,
weil jeder mehrfach rausfährt. Diese Verkettung kommt aus dem <b>Solver</b>: Wer schon gefahren
ist, kostet die nächste Runde nichts mehr; ein zusätzlicher Mensch kostet einen ganzen
Arbeitstag. Deshalb hält die Planung die Touren der Weiterfahrer <b>kurz</b> – sie müssen ja
rechtzeitig zurück sein.}}
<p><b>Einen Fahrer anwählen → die Karte zeigt alle seine Touren des Tages.</b> Das ist der
schnellste Weg zu der Frage, ob sein Tag räumlich überhaupt Sinn ergibt.</p>

<h3>6.4 Reiter „Alle Touren“</h3>
<p>Die Tabelle mit einer Zeile je Tour. Über ihr stehen die beiden Zahlen, die man nicht
verwechseln darf: <i>„… Belieferungen an … Kunden“</i> (<a href="#modell">Kapitel 2.3</a>).</p>
<table>
  <tr><th>Spalte</th><th>Bedeutung</th></tr>
  <tr><td><b>Tour</b> · <b>Runde</b></td><td>Tournummer und zu welcher <b>Runde</b> sie gehört
      (1…4).</td></tr>
  <tr><td><b>Fahrer</b> · <b>Fahrzeug</b></td><td>Wer sie fährt und womit.</td></tr>
  <tr><td><b>Abfahrt · Rückkehr</b></td><td>Wann die Tour losfährt und wann sie zurück ist. Eine
      <b>rote Rückkehr</b> heißt: Der Fahrer erreicht seine nächste Runde nicht mehr pünktlich –
      er fällt <b>nicht</b> aus, er startet nur später (<a href="#modell">Kapitel 2.4</a>).</td></tr>
  <tr><td><b>Belieferungen · Strecke · Dauer</b></td><td>Umfang der Tour. <b>Belieferungen</b>
      zählt Anfahrten, nicht Kunden.</td></tr>
  <tr><td><b>Zeit-Auslastung</b></td><td>Als Balken – wie viel vom Arbeitstag <b>diese eine
      Tour</b> füllt. Für die Auslastung eines <b>Menschen</b> den Reiter <b>Fahrer</b>
      lesen.</td></tr>
</table>

<h3>6.5 Karte und Inspector</h3>
<p>Rechts liegt die <b>Karte im Fenster</b>. Zwei Knöpfe darunter schalten um: <b>„Alle
Touren“</b> und <b>„Nur gewählte Tour“</b>.</p>
{{IMG:map_all.png|Alle Touren farbcodiert, mit Depot und Legende. Jede Farbe ist eine Tour.}}
{{DEUTUNG:So prüfen Sie den Plan räumlich: <b>(1)</b> Bilden die Touren kompakte
„Blütenblätter“ um das Depot, ohne wildes Kreuz-und-quer? <b>(2)</b> Startet und endet jede
Linie am Depot-Marker? <b>(3)</b> Eine lange gerade Linie „ins Nichts“ wäre ein Kunde außerhalb
der Karte – solche Kunden werden aber vorab aussortiert und gemeldet
(<a href="#kartenmaterial">Kapitel 10</a>). Sichtbare Kreuzungen sind übrigens <b>kein
Fehler</b>: Der Solver minimiert Fahrzeit, nicht Luftlinie.}}
{{IMG:map_tour1.png|Eine einzelne Tour – übersichtlicher als alle übereinander, und genau das, was ein Fahrer braucht.}}
<div class="hinweis"><b>Ohne Internet</b> bleibt der Kartenhintergrund grau, Routen und Marker
sind trotzdem da. Über <b>Exportieren ▾ → Karte</b> öffnen Sie dieselbe Karte im Browser; die
Datei <code>output/karte.html</code> lässt sich per E-Mail weitergeben.</div>
<p>Darunter der <b>Inspector</b>. Er sagt in einem Satz, was die gewählte Tour im Tag ihres
Fahrers bedeutet:</p>
{{FORMEL:„Runde 1, Abfahrt 06:30 – zurück bis 09:15,<br>
weil Fahrer 1 danach Runde 2 fährt (09:30, davor 15 min laden).“}}
<p>Darunter die Kennzahlen dieser Tour (Abfahrt → Rückkehr, Fahrzeit, Haltezeit, Wartezeit), der
Kasten <b>„Probleme“</b> – dort steht im Klartext, welche Regel diese Tour verletzt – und der
Knopf <b>„Stopps bearbeiten…“</b>.</p>
"""},
    # ------------------------------------------------------------------ 7
    {"id": "gantt", "titel": "7 · Die Zeitachse (Gantt)", "html": """
<h2>7 · Die Zeitachse – hier wird der Plan sichtbar</h2>
<p><b>Die Zeitachse steht oben, und das ist keine Geschmacksfrage.</b> Die Liste sagt <i>welche
Stopps</i>, die Karte sagt <i>wo</i> – aber nur die Zeitachse sagt, ob das
<b>Zusage gehalten</b> wird, wer zu spät heimkommt und wo noch <b>Luft</b> für
einen außerplanmäßigen Kunden ist. Alles, was dieses Programm weiß, steht in diesem einen
Bild.</p>
<p><b>Eine Zeile je MENSCH</b>, nicht je Tour: Fahrer 1 fährt viermal kurz raus, Fahrer 7 einmal
lang – in der Tourenliste sind das nur „31 Touren“, hier sieht man den Unterschied.</p>
{{IMG:gui_gantt.png|Die Zeitachse: eine Zeile je Mensch, vier Rundenbänder, jeder Tourblock zweigeteilt – und darunter die vollständige Legende.}}

<h3>7.1 Die Legende – alle 13 Marken</h3>
<p>Jede Marke in der Legende ist mit demselben Pinsel <b>gemalt</b>, mit dem auch das Diagramm
gezeichnet wird: dieselbe Farbe, dieselbe Strichart, dieselbe Schraffur. Was Sie in der Legende
sehen, sehen Sie oben genauso.</p>
<table>
  <tr><th>Marke</th><th>Bedeutung</th></tr>
  <tr><td><b>Rundenfenster</b><br><i>blasses Band, senkrecht</i></td>
      <td>Das <b>Rundenfenster</b>: von der Abfahrt der Runde bis zur Zusage beim Kunden.
      Alles, was rechts aus dem Band herausragt, ist der <b>leere</b> Wagen auf dem
      Heimweg.</td></tr>
  <tr><td><b>Rundenstart</b><br><i>senkrechte gestrichelte Linie</i></td>
      <td>Hier fährt die Runde planmäßig los (06:30 / 09:30 / 11:45 / 15:00).</td></tr>
  <tr><td><b>Zusage beim Kunden</b><br><i>senkrechte gepunktete Linie</i></td>
      <td>Bis hierhin hat der Kunde seine Ware – <b>das ist die Zusage</b>. Sie gilt am
      <b>Kunden</b>, nicht am Depot: Der leere Wagen darf danach heimfahren.</td></tr>
  <tr><td><b>am Kunden</b><br><i>kräftiger Balken, in der Farbe der Tour</i></td>
      <td>Der Wagen ist unterwegs und liefert – bis zur <b>letzten Lieferung</b> dieser Tour.
      <b>Nur dieser Teil zählt für die Zusage.</b></td></tr>
  <tr><td><b>Rückfahrt leer</b><br><i>blass und gestrichelt, gleiche Farbe</i></td>
      <td>Nach der letzten Lieferung: der leere Wagen auf dem Heimweg. Er <b>darf</b> über die
      Zusage hinausragen – sie ist erfüllt. Wann er im Hof steht, entscheidet nur darüber,
      ob er die nächste Runde übernehmen kann.</td></tr>
  <tr><td><b>Luft im Fenster</b><br><i>grüner Streifen unter dem Balken</i></td>
      <td>Von der letzten Lieferung bis zur Zusage. <b>Hier passt ein außerplanmäßiger Kunde noch
      hinein</b> – je länger der Streifen, desto mehr Platz.</td></tr>
  <tr><td><b>Wartezeit</b></td>
      <td>Der Wagen steht: Er ist da, darf den Kunden aber noch nicht beliefern
      (<a href="#k-warten">Anhang A.5</a>).</td></tr>
  <tr><td><b>Beladen</b><br><i>schraffiert</i></td>
      <td>Beladezeit zwischen zwei Runden desselben Fahrers – der Wagen steht an der
      Rampe.</td></tr>
  <tr><td><b>Beladen zu knapp</b><br><i>schraffiert, rot</i></td>
      <td>Zwischen Heimkehr und nächster Abfahrt ist <b>weniger Zeit als das Beladen
      braucht</b>: Der Wagen kann nicht rechtzeitig raus.</td></tr>
  <tr><td><b>Leerlauf am Depot</b><br><i>gestrichelte graue Linie</i></td>
      <td>Fertig beladen, wartet auf den Rundenstart. <b>Hier ist Luft</b>: Der Wagen könnte
      früher raus oder eine Zwischenfahrt übernehmen.</td></tr>
  <tr><td><b>spät heim</b><br><i>roter Rahmen + ⚠</i></td>
      <td><b>Die Ursache:</b> Dieser Wagen ist erst <b>nach</b> dem nächsten Rundenstart wieder
      im Hof.</td></tr>
  <tr><td><b>… deshalb später los</b><br><i>Linie zum nächsten Block</i></td>
      <td><b>Die Wirkung:</b> Er fällt nicht aus – er startet die nächste Runde später und
      schafft dort weniger. Die Linie misst den Verzug (Rundenstart → tatsächliche Abfahrt). <b>Die
      Zusagen verschieben sich dadurch nicht.</b></td></tr>
  <tr><td><b>Zusage gerissen</b></td>
      <td>Dieser Kunde wurde <b>nach</b> seiner Zusage beliefert – die Zusage ist gebrochen.
      <b>Der einzige echte Fehler im Bild.</b></td></tr>
</table>
{{DEUTUNG:<b>Die drei wichtigsten Marken sind „am Kunden“, „Rückfahrt leer“ und „Luft im
Fenster“.</b> Der kräftige Balken muss ins Band – der blasse darf hinausragen. Der grüne Streifen
sagt Ihnen, wie viel Platz noch da ist. Wer diese drei liest, hat den Plan verstanden.}}

<h3>7.2 So finden Sie die Schwachstelle – vier Blicke</h3>
<ol class="schritte">
  <li><b>Ragt ein KRÄFTIGER Balken über sein Band hinaus?</b> Dann ist eine <b>Zusage
      gebrochen</b> – ein Kunde bekommt seine Ware zu spät. Das ist der einzige echte Fehler im
      Bild. (Ein <i>blasser</i> Balken über der Zusage ist dagegen völlig in Ordnung: leerer Wagen
      auf dem Heimweg.)</li>
  <li><b>Wo sind die grünen Streifen kurz oder weg?</b> Dort ist das Fenster randvoll – diese
      Tour <b>kippt als erste</b>, wenn eine Nachbestellung dazukommt. Ruft ein Kunde an und will
      heute noch etwas, suchen Sie den <b>längsten</b> grünen Streifen.</li>
  <li><b>Wo häufen sich die ⚠?</b> Eine ganze Runde mit roten Markern ist kein Zufall, sondern ein
      <b>zu kurzes Fenster</b>. Halten Sie die Zahl der Belieferungen einer Runde neben ihre
      Fensterdauer – beides steht im Bereich <b>Zusagen</b>. Genau das findet auch die
      Entscheidungsliste
      (<a href="#zusagen">Kapitel 4.5</a>).</li>
  <li><b>Wessen Zeile ist lückenlos voll, wessen endet mittags?</b> Ein ungleicher Tag ist keine
      Zauberei des Solvers – er folgt aus den Rundenfenstern. Wer um 11:30 fertig ist, hat einen
      halben Tag frei, den ihm die Runden nicht füllen.</li>
</ol>
{{DEUTUNG:<b>Die Zeitachse ist die einzige Ansicht, in der eine gebrochene Zusage und eine
harmlose späte Heimfahrt auseinanderzuhalten sind.</b> Wer nur auf die Rückkehrzeiten in der
Tabelle schaut, liest jede Heimfahrt nach der Zusage als Verspätung – und bestellt Fahrer nach,
die niemand braucht. Deshalb ist der Balken zweigeteilt.}}

<h3>7.3 Was Sie auf der Zeitachse TUN können</h3>
<table>
  <tr><th>Geste</th><th>Wirkung</th></tr>
  <tr><td><b>Klick auf einen Tourblock</b></td>
      <td>Wählt dieselbe Tour überall aus – in der Liste, auf der Karte, im Inspector.</td></tr>
  <tr><td><b>Maus über einen Block</b></td>
      <td>Ein Tooltip zeigt alle Zeiten dieser Tour im Klartext.</td></tr>
  <tr><td><b>Block auf die Zeile eines ANDEREN FAHRERS ziehen</b></td>
      <td><b>Die Tour wechselt den Fahrer.</b> Beide Tagesketten werden sofort neu gerechnet:
      Wer eine Tour abgibt, kommt früher heim und kann die nächste Runde früher beginnen; wer
      eine übernimmt, später. Eine echte <b>Überschneidung wird abgelehnt</b> – eine zu knappe
      Beladezeit oder ein zu langer Arbeitstag werden <b>gemeldet</b>, nicht blockiert. Sie
      entscheiden.</td></tr>
</table>
<div class="hinweis">Dieselbe Zeitachse steht auch im <b>Routen-Editor</b> (über die volle
Breite) und in der <b>Auswertung</b> (als Bild in der Seite). Es ist immer dasselbe Diagramm mit
derselben Legende.</div>
"""},
    # ------------------------------------------------------------------ 8
    {"id": "editor", "titel": "8 · Von Hand umplanen (Routen-Editor)", "html": """
<h2>8 · Von Hand umplanen – der Routen-Editor</h2>
<p>Der Optimierer kennt Entfernungen und Regeln – aber nicht alles, was Sie wissen: die
Baustelle, den Kunden, der heute früher zumacht, die Reihenfolge, die vor Ort einfach sinnvoller
ist. Dafür gibt es den <b>Routen-Editor</b>. Er rechnet nach jedem Eingriff alle Zeiten neu durch
und <b>sagt ehrlich</b>, was der Eingriff angerichtet hat – statt still etwas
zurechtzubiegen.</p>
<p><b>So öffnen Sie ihn:</b> Rechtsklick auf eine Tour → <b>„Route bearbeiten…“</b>, per
<b>Doppelklick</b> in der Tourenliste, oder über den Knopf <b>„Stopps bearbeiten…“</b> im
Inspector.</p>
{{IMG:gui_editor.png|Der Routen-Editor: oben die Zeitachse über die volle Breite, darunter der Befund-Streifen, dann drei Spalten – Touren und Ablage · Arbeitstour ↔ Zieltour · Karte und Befunde.}}

<h3>8.1 Der Aufbau</h3>
<table>
  <tr><th>Bereich</th><th>Wozu</th></tr>
  <tr><td><b>Oben: die Zeitachse</b></td>
      <td>Dieselbe wie in der Planung (<a href="#gantt">Kapitel 7</a>), über die volle Breite.
      <b>Ein Tourblock auf die Zeile eines anderen Fahrers gezogen = die Tour wechselt den
      Fahrer.</b> Ein Klick wählt sie aus.</td></tr>
  <tr><td><b>Der Befund-Streifen</b></td>
      <td>Was der Plan gerade meldet – in einem Satz, in Farbe. Er steht <b>oben</b> und nicht in
      einem Protokoll unten: Nach jedem Eingriff werden die Ketten beider Fahrer neu gerechnet,
      und was dabei herauskommt, muss man sehen.</td></tr>
  <tr><td><b>Links: Touren + Ablage</b></td>
      <td>Alle Touren, nach <b>Runde filterbar</b> (31 Touren über vier Runden sind ohne Filter
      nicht zu überblicken). Darunter die Ablage <b>„Nicht zugeordnet“</b>.</td></tr>
  <tr><td><b>Mitte: Arbeitstour ↔ Zieltour</b></td>
      <td><b>Zwei Stopplisten nebeneinander.</b> Links die Tour, an der Sie arbeiten; rechts die,
      in die Sie etwas geben wollen. Jede Zeile zeigt <b>Ankunft</b> und <b>„Zusage bis“</b>
      direkt nebeneinander – nur der Vergleich dieser beiden Zahlen beantwortet die Frage, um die
      es geht.</td></tr>
  <tr><td><b>Rechts: Karte + Befunde + Verlauf</b></td>
      <td>Die Karte der beiden gewählten Touren, die Befunde im Klartext und das Protokoll Ihrer
      Eingriffe.</td></tr>
</table>

<h3>8.2 Die Gesten – ziehen statt klicken</h3>
<table>
  <tr><th>Ich möchte …</th><th>Geste</th></tr>
  <tr><td>… eine <b>Tour einem anderen Fahrer</b> geben</td>
      <td>Den Tourblock <b>im Gantt auf dessen Zeile ziehen</b> (oder Knopf „👤 Tour → anderer
      Fahrer…“).</td></tr>
  <tr><td>… <b>Stopps in eine andere Tour</b> geben</td>
      <td>Die Zeilen greifen und in die <b>Zieltour</b> fallen lassen. <b>Auch mehrere auf
      einmal</b> – zwanzig Stopps sind eine Bewegung, nicht zwanzig Dialoge.</td></tr>
  <tr><td>… die <b>Reihenfolge</b> ändern</td>
      <td>Zeilen innerhalb derselben Liste verschieben (oder „▲ Hoch“ / „▼ Runter“).</td></tr>
  <tr><td>… einen Stopp <b>ausplanen</b></td>
      <td>In die <b>Ablage</b> ziehen (oder <b>Entf</b> drücken).</td></tr>
  <tr><td>… ihn <b>wieder einplanen</b></td>
      <td>Aus der Ablage in eine Tour ziehen.</td></tr>
  <tr><td>… eine <b>leere Tour</b> loswerden</td>
      <td><b>„🗑 Leere Tour entfernen“</b> – sonst bliebe sie als Fahrt aus zwei Depot-Stopps
      stehen: im Gantt, in der Tourenliste und im Schichtplan.</td></tr>
  <tr><td>… eine <b>Ankunftszeit fixieren</b></td>
      <td>Feld <b>„Fixe Ankunft“</b> im Kasten „Gewählter Stopp“. Wirkt als <b>Untergrenze</b> –
      ist das Fahrzeug früher da, <b>wartet</b> es; käme es später, bleibt die spätere Ankunft und
      der Editor meldet es.</td></tr>
  <tr><td>… eine <b>Notiz</b> hinterlassen</td>
      <td>Freitext je Stopp (z.&nbsp;B. „Anlieferung Hoftor links“) – er steht später im
      PDF.</td></tr>
  <tr><td>… einen Fehlgriff <b>zurücknehmen</b></td>
      <td><b>„↶ Rückgängig“</b> (Strg+Z).</td></tr>
</table>
<div class="warnung"><b>Ein Stopp kann nur in eine Tour DERSELBEN RUNDE.</b> Ein Stopp aus
Runde&nbsp;1 hat in Runde&nbsp;3 nichts verloren – das wäre eine gebrochene Zusage. Der Editor
lehnt das ab, <b>bevor</b> er den Stopp aus seiner Tour nimmt, und sagt es Ihnen im Banner über
dem Arbeitsplatz. Deshalb der <b>Runden-Filter</b> in der Tourenliste links.</div>

<h3>8.3 Speichern – und die Ablage</h3>
<ol class="schritte">
  <li>Eingriff durchführen (ziehen, verschieben, entfernen, fixieren, Notiz).</li>
  <li>Den <b>Befund-Streifen</b> lesen: Er sagt sofort, ob der Plan noch fahrbar ist.</li>
  <li>Prüfen, ob die Ablage <b>„Nicht zugeordnet (0)“</b> leer ist – siehe Kasten unten.</li>
  <li><b>Speichern.</b> Dabei entsteht automatisch eine <b>Sicherungskopie</b> des vorherigen
      Stands (<code>output/backups/</code>).</li>
  <li>Der Editor schließt; Kennzahlen, Zeitachse und Karte übernehmen den neuen Stand von selbst.
      In der Werkzeugleiste steht jetzt <i>„von Hand bearbeitet“</i>.</li>
</ol>
<div class="warnung"><b>Ablage „Nicht zugeordnet“ – diese Kunden werden nicht beliefert.</b>
Speichern Sie, solange noch Stopps in der Ablage liegen, fragt der Editor ausdrücklich nach. Die
Stopps gehen nicht verloren (sie erscheinen in der Planung unter „Ohne Lieferung“) –
<b>angefahren wird aber keiner</b>. Planen Sie sie ein, bevor Sie die Fahrpläne herausgeben.</div>
<div class="warnung"><b>Neuberechnung überschreibt Handarbeit.</b> Ein neuer Lauf über
<b>▶ Berechnen</b> erzeugt einen komplett neuen Plan; die von Hand gesetzte Reihenfolge geht
verloren. Das Programm warnt vorher, und die Sicherungskopien bleiben
(<a href="#dateien">Kapitel 12</a>).</div>
<div class="hinweis"><b>Was gemeldet, aber nicht verboten wird:</b> eine zu knappe Beladezeit, ein
zu langer Arbeitstag, eine Tour, die dadurch enger wird. Das sind Ihre Entscheidungen – der
Editor legt sie offen. <b>Abgelehnt</b> wird nur, was den Plan widersprüchlich machen würde: eine
echte Zeitüberschneidung bei einem Menschen und der Sprung über eine Rundengrenze.</div>
"""},
    # ------------------------------------------------------------------ 9
    {"id": "auswertung", "titel": "9 · Auswertung", "html": """
<h2>9 · Auswertung – wo die Schwachstellen stehen</h2>
<p>Die <b>Auswertung</b> ist nicht der Schönheitspreis für den Solver, sondern die Liste der
Dinge, über die jemand <b>entscheiden</b> muss. Sie steht im Fenster (Bereich <b>Auswertung</b>)
und als eigenständige Datei zum Weitergeben (<b>Exportieren ▾ → Auswertung</b> →
<code>output/dashboard.html</code>). Beide zeigen dasselbe.</p>
{{IMG:gui_auswertung.png|Die Auswertung: oben die Zusage („Alle Belieferungen sind machbar“), dann „Parameter dieses Laufs“, die Kennzahlen, der Tages-Gantt und die Fahrer-Tabelle.}}

<h3>9.1 Ganz oben: die Zusage</h3>
<p>Die erste Zeile ist die einzige, die zuerst zählt: <b>„✔ Alle Belieferungen sind machbar“</b> –
jeder Kunde bekommt in jeder Runde, für die er bezahlt, seine Lieferung im zugesagten Fenster.
Steht dort stattdessen ein rotes <b>„⚠ … zugesagte Belieferungen sind NICHT machbar“</b>, nennt
die Liste darunter die Kunden mit Namen.</p>
<div class="hinweis"><b>Warum das doppelt geprüft wird:</b> Es genügt nicht, dass die
Ausfallliste leer ist. Das Programm gleicht zusätzlich <b>Soll gegen Ist</b> ab: Jeder Kunde muss
so oft im Plan stehen, wie sein <code>bedarf</code> sagt. Ein Kunde, der in Runde 1 und 3 steht,
aber nicht in Runde 2, hat ein Loch – und das würde sonst niemand bemerken.</div>
<p>Direkt darunter: <b>„Parameter dieses Laufs“</b>. Dort steht jeder Wert,
an dem die Zahlen dieses Berichts hängen, mit dem, was an ihm hängt. Der Abschnitt steht bewusst
<b>ganz oben</b> und nicht im Anhang.</p>

<h3>9.2 Tagesverlauf je Fahrer</h3>
<p>Dieselbe Zeitachse wie in der Planung (<a href="#gantt">Kapitel 7</a>), nur als Bild in der
Seite – eine Zeile je Mensch, die Rundenfenster als Bänder. Darunter <b>„Belieferungen je
Runde“</b> und die Fahrer-Tabelle mit Arbeitstag, Zeit unterwegs, <b>Leerlauf</b> und
Auslastung.</p>

<h3>9.3 Kunden mit dem höchsten Streckenanteil</h3>
<p>Nicht jeder Kunde trägt seinen Weg. Diese Tabelle legt die Kilometer <b>auf die
Belieferungen um</b> und nennt die teuersten:</p>
{{FORMEL:<b>km je Belieferung</b> = Strecke der Tour ÷ Belieferungen dieser Tour}}
<p>Wenige Kunden verursachen einen erstaunlichen Anteil der Tagesstrecke – <b>rund 13&nbsp;%
liegen bei sechs Kunden</b>. Der teuerste ist ausgerechnet ein <b>Premium-Kunde</b>: viermal am
Tag beliefert, jedes Mal über 19&nbsp;km, zusammen rund <b>78&nbsp;km am Tag</b> für einen
einzigen Vertrag.</p>
{{DEUTUNG:<b>Er zahlt für die häufige Lieferung – aber deckt die Prämie auch den Weg?</b> Das ist
keine technische Frage, und die Software beantwortet sie nicht. Sie legt sie nur auf den Tisch.
Daneben steht <b>„Zu teure Kunden“</b>: Touren mit fünf oder weniger Belieferungen. Spitzenreiter
ist eine Tour, die <b>50&nbsp;km für einen einzigen Kunden</b> fährt. Mit diesen Kunden lässt sich
reden: Liefergebühr, andere Runde, seltener beliefern.}}

<h3>9.4 Freie Zeit in den Runden</h3>
{{FORMEL:<b>Lücke</b> = Zusage der Runde − Ankunft beim <b>letzten Kunden</b>}}
<p>Bewusst <b>nicht</b> „Zusage − Heimkehr“: Der Wagen darf nach der Zusage leer heimfahren – das
ist die Rückfahrt, keine Lücke, und sie steht keinem Kunden zur Verfügung.</p>
<p>Die Tabelle nennt je Runde die freie Zeit und die <b>engste Tour</b>: die mit dem kleinsten
Puffer. <b>Sie kippt als erste</b>, wenn etwas dazukommt. Ruft ein Kunde an und will heute noch
etwas, schauen Sie <b>hier</b> nach – und auf der Zeitachse auf die grünen Streifen
(<a href="#gantt">Kapitel 7.1</a>).</p>

<h3>9.5 Spät-Heimkehrer – was der Rückkehr-Modus kostet</h3>
{{FORMEL:<b>bereit</b> = Heimkehr + Beladezeit &nbsp;→&nbsp; spät heim, wenn <b>bereit &gt; Start der nächsten Runde</b>}}
<p>Die Tabelle nennt jede betroffene Tour: wann sie zurück war, wann der Fahrer wieder bereit ist,
und was daraus folgt – <i>„Tour 27 (R3) startet 12:03 statt 11:45 · 6 Kunden“</i>. Sie trennt
sauber: Wer <b>unter einer Minute</b> liegt, ist Sekundenrauschen; wer danach ohnehin frei hat,
verzögert niemanden.</p>
{{DEUTUNG:<b>Das ist kein Fehler, das ist der Preis des Schalters.</b> Müsste jeder Wagen zur
Zusage im Hof stehen (Modus „Zurück im Hof“), wären alle pünktlich – aber der Plan bräuchte mehr
Fahrer, und entfernte Kunden würden unmöglich. Der aufsummierte Verzug ist die Zahl, die man
dagegen hält. Wer spät heimkommt, <b>fällt nicht aus</b>: Er fährt die nächste Runde später los
und schafft dort weniger.}}

<h3>9.6 Parameteranalyse</h3>
<p>Auch in der Auswertung steht die <b>Entscheidungsliste</b> – dieselbe wie im Bereich
<b>Zusagen</b> (<a href="#zusagen">Kapitel 4.5</a>), damit sie im weitergegebenen Dokument nicht
fehlt. Gehört sie nicht mehr zum aktuellen Plan, sagt die Seite das <b>über</b> der Liste und
nennt beide Werte.</p>
<div class="hinweis"><b>Zum Weitergeben:</b> <code>output/dashboard.html</code> ist eine
eigenständige Datei – ein Doppelklick genügt, kein Programm nötig. Der <b>Report</b>
(<code>output/report.md</code>) enthält dieselben Zahlen als Text, dazu die Parameter, die
Warnungen und die Fahrzeit-Stichproben zum Gegenprüfen mit einem Kartendienst.</div>
"""},
    # ------------------------------------------------------------------ 10
    {"id": "kartenmaterial", "titel": "10 · Kartenmaterial & Abdeckung", "html": """
<h2>10 · Kartenmaterial &amp; Abdeckung</h2>
<p>Das Straßen-Routing arbeitet mit einem heruntergeladenen Kartenausschnitt („Extrakt“). Der
Ausschnitt für die eigene Region muss <b>einmalig geladen</b> werden (siehe
<code>scripts/osrm_prepare.sh</code>, Windows: <code>osrm_prepare.ps1</code>); die Auswahl
<code>OSRM_DATA</code> in der <code>.env</code> muss dazu passen.</p>
<p>Kunden, deren Adresse <b>außerhalb</b> dieses Ausschnitts liegt, lassen sich nicht sinnvoll
routen. Sie werden <b>ehrlich ausgeschlossen</b> statt falsch verplant: Eine <b>orange
Warnleiste</b> in der Planung und ein Abschnitt im Report nennen sie namentlich. Die technische
Erkennung erklärt <a href="#k-abdeckung">Anhang A.13</a>.</p>
<div class="warnung"><b>Warum das keine Kleinigkeit ist:</b> Ein Kunde knapp außerhalb der Karte
verschwindet nicht – das Routing „snappt“ ihn auf die nächste Straße <i>innerhalb</i> des
Ausschnitts. Vor der Umstellung auf den heutigen Extrakt lag ein Kunde in einem Grenzort dadurch
<b>12&nbsp;km</b> neben seiner echten Adresse: eine frei zusammengesetzte Route, die auf der
Karte völlig plausibel aussah.</div>
<p>So erweitern Sie die Abdeckung – komplett im Programm, ohne Terminal:</p>
<ol class="schritte">
  <li>In der Seitenspalte auf <b>Einstellungen</b> gehen, dort zur Karte
      <b>„Kartenmaterial“</b>. Sie zeigt den benutzten Extrakt und seine Ausdehnung.</li>
  <li>Auf <b>„Kartenmaterial nachinstallieren…“</b> klicken.</li>
  <li>Im Dialog wählen: <b>eine einzelne Region</b> (Geofabrik-Name, z. B. „berlin“ oder
      „brandenburg“) <b>oder</b> <b>zwei zusammengeführte Regionen</b>, wenn das Liefergebiet über
      eine Extrakt-Grenze reicht.</li>
  <li><b>„Herunterladen &amp; aufbereiten“</b> klicken und den Lauf abwarten.</li>
  <li>Am Ende bietet der Dialog an, den neuen Extrakt als Standard zu übernehmen – bestätigen,
      dann oben <b>▶ Berechnen</b>.</li>
</ol>
{{IMG:gui_kartenmaterial.png|Dialog „Kartenmaterial nachinstallieren“: einzelne Region oder zwei zusammengeführte Regionen.}}
{{DEUTUNG:Der Dialog nennt vor dem Start ehrlich die <b>Download-Größe</b> (je nach Region von
wenigen hundert MB bis über 1&nbsp;GB) – also nur mit stabiler Verbindung und genug
Speicherplatz starten. Die zusammengeführte Variante braucht zusätzlich das Systemwerkzeug <code>osmium</code>;
fehlt es, sagt der Dialog das klar und zeigt den Installationsbefehl, statt kommentarlos
abzubrechen.}}
"""},
    # ------------------------------------------------------------------ 11
    {"id": "export", "titel": "11 · PDF & Export", "html": """
<h2>11 · PDF &amp; Export</h2>
<p>Alles, was Sie weitergeben wollen, liegt nach dem Lauf fertig im Ordner <code>output/</code>.
Zwei Wege dorthin: das Menü <b>Exportieren ▾</b> (alles, was den <i>ganzen</i> Plan betrifft) und
der <b>Rechtsklick auf eine Tour</b> (alles, was <i>eine</i> Tour betrifft).</p>
<table>
  <tr><th>Ich möchte …</th><th>So geht’s</th></tr>
  <tr><td>… einem <b>Fahrer</b> seinen Tagesplan geben</td>
      <td><b>Rechtsklick auf die Tour → „PDF-Fahrplan öffnen“</b>
      (<code>output/tour_&lt;Nr&gt;.pdf</code>) – Ankunftszeiten, Adressen und Notizen,
      druckfertig.</td></tr>
  <tr><td>… <b>eine</b> Tour auf der Karte zeigen</td>
      <td><b>Rechtsklick → „Karte nur für Tour …“</b> (oder in der Planung der Knopf
      <b>„Nur gewählte Tour“</b>).</td></tr>
  <tr><td>… den <b>ganzen Plan</b> auf der Karte zeigen</td>
      <td><b>Exportieren ▾ → Karte</b> → <code>output/karte.html</code> (eigenständige Datei,
      verschickbar).</td></tr>
  <tr><td>… die <b>Auswertung</b> weitergeben</td>
      <td><b>Exportieren ▾ → Auswertung</b> → <code>output/dashboard.html</code> – mit
      Parameter, Zeitachse, Entscheidungsliste, Kunden mit hohem Streckenanteil und freie
      Zeit in den Runden.</td></tr>
  <tr><td>… das <b>Protokoll</b> archivieren</td>
      <td><b>Exportieren ▾ → Report</b> → <code>output/report.md</code> (alle Parameter,
      Kennzahlen, Warnungen, Fahrzeit-Stichproben).</td></tr>
  <tr><td>… alle Dateien auf einmal</td><td><b>Exportieren ▾ → Ausgabe-Ordner öffnen</b>.</td></tr>
</table>
<div class="warnung"><b>Alle Ausgabedateien werden bei jedem ▶ Berechnen überschrieben.</b> Wollen
Sie einen Planungsstand aufheben, kopieren Sie den <code>output/</code>-Ordner vorher beiseite.</div>
<div class="hinweis"><b>Was Sie in die Hand geben:</b> die <b>Auswertung</b> – sie enthält die
Entscheidungsliste und die Parameter. Nicht die Karte. Die Karte zeigt, <i>dass</i> geplant
wurde; die Auswertung zeigt, <b>worüber zu entscheiden ist</b>.</div>
"""},
    # ------------------------------------------------------------------ 12
    {"id": "fehler", "titel": "12 · Fehlerbehebung", "html": """
<h2>12 · Fehlerbehebung</h2>
<table>
  <tr><th>Problem</th><th>Ursache &amp; Lösung</th></tr>
  <tr><td>Kennzahl <b>„Ohne Lieferung“</b> &gt; 0</td>
      <td>Diese Kunden bekommen <b>keine Lieferung</b>. Der rote Kasten nennt den Grund im
      Klartext – fast immer: Das <b>Rundenfenster</b> ist zu kurz für die Entfernung. Fenster
      lockern (<a href="#zusagen">Kapitel 4.3</a>), Tagesstart vorverlegen, oder den Kunden
      bewusst draußen lassen. <b>„🔎 Verbesserungen suchen“</b> rechnet aus, welche Änderung
      hilft.</td></tr>
  <tr><td>Kennzahl <b>„Probleme“</b> &gt; 0</td>
      <td>Der Plan verletzt eine Regel (gerissene Zusage, überschrittene Tourdauer, ein
      Schichtplan, der nicht aufgeht). Die Tour anklicken – der <b>Inspector</b> listet die
      Probleme dieser Tour einzeln auf.</td></tr>
  <tr><td>Viele <b>⚠ auf der Zeitachse</b> in einer Runde</td>
      <td>Kein Fehler, sondern ein <b>zu kurzes Rundenfenster</b>: Die Wagen kommen zu spät heim
      und starten die nächste Runde später. Siehe <a href="#gantt">Kapitel 7.2</a>.</td></tr>
  <tr><td>Die Rückkehr liegt <b>nach der Zusage</b></td>
      <td><b>Das ist erlaubt</b>, solange der letzte <b>Kunde</b> vor der Zusage beliefert wurde:
      Der leere Wagen darf heimfahren (<a href="#modell">Kapitel 2.2</a>). Auf der Zeitachse:
      blasser Balken = Rückfahrt leer.</td></tr>
  <tr><td>Der <b>gelbe Kasten</b> in den Zusagen meldet Abweichungen</td>
      <td>Der angezeigte Plan wurde mit <b>anderen Werten</b> gerechnet als den eingestellten. Der
      Kasten nennt sie. Entweder die Werte zurückstellen – oder <b>▶ Berechnen</b>
      drücken.</td></tr>
  <tr><td>„Runde k: Die Zusage liegt vor der Abfahrt“</td>
      <td>Ein Widerspruch in den <b>Zusagen</b>. Das Programm meldet ihn sofort, bevor gerechnet
      wird. Uhrzeiten korrigieren.</td></tr>
  <tr><td>„Die Fenster überlappen“</td>
      <td>Runde&nbsp;k läuft noch, wenn Runde&nbsp;k+1 schon losfährt – dann kann ein Wagen nicht
      beide fahren. Grenzen sauber ziehen.</td></tr>
  <tr><td>„Ein Name, zwei Fahrzeuge“</td>
      <td>Derselbe Fahrername steht an zwei Wagen. Das Programm wirft beide zu einem Menschen
      zusammen – mit Zeitüberschneidung. In den <b>Stammdaten</b> einen der beiden Namen
      korrigieren.</td></tr>
  <tr><td>„docker konnte nicht gestartet werden“</td>
      <td>Der Docker-Dienst läuft nicht. Unter Windows: <b>Docker Desktop</b> starten – und unter
      „Settings → General“ <i>„Start Docker Desktop when you log in“</i> anhaken, dann steht der
      Dienst nach dem Anmelden von selbst bereit. Unter Linux startet er meist bei Bedarf; sonst:
      <code>systemctl start docker</code>.</td></tr>
  <tr><td>„OSRM nicht erreichbar“</td>
      <td>Routing-Dienst aus oder Kartenmaterial fehlt – erst
      <a href="#kartenmaterial">Kapitel 10</a>; sonst <code>docker compose up -d osrm</code>.
      Der Routen-Editor rechnet dann keine Zeiten nach und sagt das oben im Banner.</td></tr>
  <tr><td>Kunde ohne Koordinaten</td>
      <td><b>Stammdaten → Kunden</b>, Zeile markieren → <b>„Adresse → Koordinaten“</b>. Findet die
      Geokodierung nichts, Adresse prüfen oder Koordinaten von Hand eintragen.</td></tr>
  <tr><td>Orange Warnleiste „außerhalb der Karte“</td>
      <td>Größeren Extrakt installieren (<a href="#kartenmaterial">Kapitel 10</a>).</td></tr>
  <tr><td>Karte komplett grau</td>
      <td>Kein Internet: Der Kartenhintergrund kommt aus dem Netz, Routen und Marker sind trotzdem
      da.</td></tr>
  <tr><td>Ein Kunde fehlt, obwohl ich nichts gelöscht habe</td>
      <td>Vermutlich liegt er im Routen-Editor in der Ablage <b>„Nicht zugeordnet“</b>. Dort
      herausziehen und wieder in eine Tour geben (<a href="#editor">Kapitel 8.3</a>).</td></tr>
  <tr><td>Manuelle Änderungen sind weg</td>
      <td>Ein neues <b>▶ Berechnen</b> hat den Plan ersetzt (das Programm warnt davor). Der
      vorherige Stand liegt in <code>output/backups/</code>.</td></tr>
  <tr><td>Eine versehentlich gelöschte Zeile ist weg</td>
      <td>Neben jeder CSV liegt die Sicherungskopie des letzten Stands
      (<code>daten/kunden.csv.bak</code>). Programm schließen, <code>.bak</code> zurückkopieren,
      neu starten.</td></tr>
  <tr><td>Berechnung bricht sofort ab</td>
      <td><b>„Details ▸“</b> öffnen: Das Protokoll zeigt die eigentliche Meldung (häufig:
      Pflichtspalte leer, doppelte Kundennummer, <code>bedarf</code> größer als 4 – es gibt keine
      fünfte Runde).</td></tr>
  <tr><td>Zwei Läufe, zwei verschiedene Ergebnisse</td>
      <td><b>Normal.</b> Der Solver sucht zeitbegrenzt; auf einem ausgelasteten Rechner findet er
      weniger. Wer zwei Varianten vergleichen will, muss ihnen <b>dieselbe Rechenzeit</b> geben –
      genau das tut „🔎 Verbesserungen suchen“.</td></tr>
</table>
"""},
    # ------------------------------------------------------------------ 13
    {"id": "dateien", "titel": "13 · Wo liegen meine Daten?", "html": """
<h2>13 · Wo liegen meine Daten?</h2>
<p>Alles Wichtige liegt als normale Datei im Programmordner – nichts ist in einer verborgenen
Datenbank eingesperrt. Für die Datensicherung genügt es, diese Orte zu kopieren:</p>
<table>
  <tr><th>Ort</th><th>Inhalt</th></tr>
  <tr><td><code>daten/kunden.csv</code></td>
      <td>Die Kundenliste – mit <code>bedarf</code> (der Zahlungsklasse) und den Koordinaten.
      Lesbar mit jedem Tabellenprogramm.</td></tr>
  <tr><td><code>daten/fahrer.csv</code></td>
      <td>Die Menschen mit ihren Wochenstunden (optional).</td></tr>
  <tr><td><code>daten/fahrzeuge.csv</code></td>
      <td>Die Fahrzeuge – mit dem <b>Fahrernamen</b> je Wagen. Wird gelesen und geplant, hat aber
      keine eigene Tabelle mehr in der Oberfläche.</td></tr>
  <tr><td><code>daten/*.csv.bak</code></td>
      <td><b>Sicherungskopie</b> des jeweils letzten Stands – der Rettungsanker, wenn Sie eine
      Zeile versehentlich gelöscht haben.</td></tr>
  <tr><td><code>.env</code></td>
      <td><b>Die Zusagen und die Technik</b> als einfache Textdatei: Rundenzeiten, Zusagen,
      Rückkehr-Modus, Prio, Belade-/Halte-/Arbeitszeit, Depot, Rechenzeit. Jedes Eingabefeld nennt
      im Tooltip seinen Schlüssel.</td></tr>
  <tr><td><code>output/</code></td>
      <td>Alle Ergebnisse des letzten Laufs: <code>karte.html</code>, <code>dashboard.html</code>,
      <code>tour_*.pdf</code>, <code>report.md</code>, <code>verbesserungen.json</code> (die
      Entscheidungsliste) und <code>tours.json</code> (der maschinenlesbare Tourenplan).</td></tr>
  <tr><td><code>output/backups/</code></td>
      <td>Sicherungskopien des <b>Tourenplans</b>, die beim Speichern im Routen-Editor
      entstehen.</td></tr>
</table>
<div class="warnung"><b>Der Inhalt von <code>output/</code> wird bei jedem ▶ Berechnen
überschrieben.</b> Stände, die Sie behalten wollen, vorher wegkopieren.</div>
"""},
    # ---------------------------------------------------------------- Anhang A
    {"id": "kennzahlen", "titel": "A · Berechnungsgrundlagen", "html": """
<h2>A · Kennzahlen &amp; Berechnungsgrundlagen</h2>
<p>Wie die Zahlen in Planung, Auswertung, Report und Tourenliste zustande kommen.</p>
<ol class="mini-toc">
  <li><a href="#k-zeit">A.1 Auslastung (je Fahrer!)</a></li>
  <li><a href="#k-tourdauer">A.2 Tourdauer</a></li>
  <li><a href="#k-fahrzeit">A.3 Fahrzeit</a></li>
  <li><a href="#k-halt">A.4 Haltezeit</a></li>
  <li><a href="#k-warten">A.5 Wartezeit</a></li>
  <li><a href="#k-runden">A.6 Runden, Zusagen und die Priorität</a></li>
  <li><a href="#k-fahrer">A.7 Wie viele Fahrer der Tag braucht</a></li>
  <li><a href="#k-rueckkehr">A.8 Der Rückkehr-Modus</a></li>
  <li><a href="#k-luecken">A.9 Freie Zeit in den Runden</a></li>
  <li><a href="#k-spaet">A.10 Spät-Heimkehrer</a></li>
  <li><a href="#k-teuer">A.11 Kunden mit hohem Streckenanteil</a></li>
  <li><a href="#k-max-vs-arbeit">A.12 Max. Tourdauer vs. Arbeitszeit</a></li>
  <li><a href="#k-abdeckung">A.13 Kartenabdeckung</a></li>
  <li><a href="#k-fenster">A.14 Zeitfenster am Kunden</a></li>
  <li><a href="#k-geometrie">A.15 Karten-Geometrie</a></li>
  <li><a href="#k-ziel">A.16 Zielfunktion des Solvers</a></li>
</ol>

<a name="k-zeit"></a>
<h3 id="k-zeit">A.1 Auslastung – sie gehört dem MENSCHEN, nicht der Tour</h3>
{{FORMEL:<b>Auslastung je Fahrer</b> = Arbeitstag ÷ Arbeitszeit × 100 %<br>
<b>Arbeitstag</b> = letzte Rückkehr − erste Abfahrt &nbsp;(alles dazwischen gehört ihm)}}
<p><b>Beispiel:</b> Ein Fahrer, der von 06:30 bis 16:16 unterwegs ist, hat einen Arbeitstag von
<b>9:46&nbsp;h</b>. Bei einer Arbeitszeit von 10:00&nbsp;h sind das <b>98&nbsp;%</b> – <b>bei dem
geht nichts mehr dazu</b>.</p>
<div class="warnung"><b>Nie über Touren mitteln.</b> „Tourdauer ÷ Arbeitszeit“ ergibt rund
<b>25&nbsp;%</b> – eine Zahl, die im Runden-Modell nichts mehr bedeutet: Sie setzt <i>eine</i>
Tour ins Verhältnis zum <i>ganzen</i> Arbeitstag, obwohl ein Fahrer bis zu vier Touren fährt.
Neben der Fahrerzahl liest sich „25 %“ als „drei Viertel des Tages frei“ – das Gegenteil ist
wahr.</div>
<p>Der Balken in der Tourtabelle zeigt weiterhin die Auslastung <i>dieser Tour</i>. Für den
Menschen ist der Reiter <b>Fahrer</b> zuständig (<a href="#planung">Kapitel 6.3</a>).</p>

<a name="k-tourdauer"></a>
<h3 id="k-tourdauer">A.2 Tourdauer</h3>
{{FORMEL:<b>Tourdauer</b> = <a href="#k-fahrzeit">Fahrzeit</a> + <a href="#k-halt">Haltezeit</a> + <a href="#k-warten">Wartezeit</a>}}
<p><b>Beispiel</b> (Runde 1, 10 Belieferungen, 134&nbsp;km): 2:13&nbsp;h Fahrzeit +
0:30&nbsp;h Haltezeit + 0:00&nbsp;h Wartezeit = <b>2:43&nbsp;h</b>.</p>

<a name="k-fahrzeit"></a>
<h3 id="k-fahrzeit">A.3 Fahrzeit</h3>
{{FORMEL:<b>Fahrzeit</b> = Σ Fahrzeiten aller Abschnitte aus dem Straßennetz × <b>Zeitfaktor</b>}}
<p>Die Fahrzeiten kommen aus dem echten Straßennetz (OSRM) – sie sind <b>gemessen</b>. Der
<b>Zeitfaktor</b> (heute 1,00) kalibriert sie an die Realität: 1,15 = alle Fahrzeiten
15&nbsp;% länger ansetzen.</p>
<div class="hinweis"><b>Die Fahrzeiten enthalten keinen Verkehr.</b> Sie sind tendenziell
optimistisch. Der Report enthält deshalb <b>Fahrzeit-Stichproben</b> zum Gegenprüfen mit einem
Kartendienst – werden die geplanten Fahrzeiten in der Praxis nicht erreicht, ist der
Zeitfaktor anzupassen.</div>

<a name="k-halt"></a>
<h3 id="k-halt">A.4 Haltezeit</h3>
{{FORMEL:<b>Haltezeit gesamt</b> = Anzahl Belieferungen × Haltezeit je Kunde}}
<p><b>Beispiel:</b> 20 Belieferungen × 3&nbsp;min = <b>1:00&nbsp;h</b> auf einer Tour.</p>
<div class="warnung"><b>Die Haltezeit multipliziert sich mit der Zahl der Belieferungen.</b>
Jede zusätzliche Minute je Stopp fällt an jeder Belieferung des Tages erneut an und summiert
sich zu mehreren Stunden – ein spürbarer Anteil eines Fahrertages. Was der aktuelle Wert im
Plan bewirkt, steht in der Auswertung unter <b>„Parameter dieses Laufs“</b>.</div>

<a name="k-warten"></a>
<h3 id="k-warten">A.5 Wartezeit</h3>
{{FORMEL:<b>Wartezeit</b> = max(0; Tourdauer − Fahrzeit − Haltezeit)}}
<p>Wartezeit entsteht, wenn ein Stopp erst <b>später</b> beliefert werden darf, das Fahrzeug aber
schon da ist: Rundenstart, Prio-Fenster oder ein eigenes Zeitfenster am Kunden
(<a href="#k-fenster">A.14</a>). <b>Sie ist keine Trödelei, sondern die Folge einer
Vorgabe.</b></p>
<p class="klein">Das <code>max(0; …)</code> ist kein Schönheitsfehler: Fahrzeiten werden auf ganze
Sekunden gerundet, wodurch die Differenz rechnerisch minimal negativ werden kann.</p>

<a name="k-runden"></a>
<h3 id="k-runden">A.6 Runden, Zusagen und die Priorität</h3>
{{FORMEL:<b>Runde k</b> beliefert alle Kunden mit <b>bedarf ≥ k</b>}}
<p>20 Kunden (9×&nbsp;1, 6×&nbsp;2, 4×&nbsp;3, 1×&nbsp;4) ergeben <b>20 / 11 / 5 / 1 =
37 Belieferungen</b>. Jede Belieferung bekommt <b>zwei</b> Zeitgrenzen:</p>
{{FORMEL:<b>Zeitfenster der Belieferung</b> = [ Rundenstart ; <b>Zusage der Runde</b> ]<br>
für einen <b>Prio-1</b>-Kunden: [ Rundenstart ; Rundenstart + 60&nbsp;% der Fensterdauer ]}}
<p><b>Beispiel:</b> Runde&nbsp;1 dauert 06:30–09:15 = 165&nbsp;min. Ein normaler Kunde muss bis
<b>09:15</b> beliefert sein, ein Prio-1-Kunde bis <b>08:09</b> (60&nbsp;% von 165&nbsp;min =
99&nbsp;min). Mit der Prio-Quelle <i>„aus dem Bedarf“</i> betrifft das jede Belieferung an einen
Kunden mit <code>bedarf</code> 3 oder 4 – im Beispiel oben 4×3 + 1×4 = <b>16 der 37</b>.</p>
<div class="hinweis"><b>Das Fenster hängt am KNOTEN, nicht am Fahrzeug.</b> Genau das ist die
Unterscheidung aus <a href="#modell">Kapitel 2.2</a>: Der Wagen darf nach der Zusage heimfahren –
er muss nur den <b>Kunden</b> rechtzeitig erreicht haben.</div>
<div class="hinweis">Die Prio ist eine <b>harte</b> Bedingung: Ein Prio-1-Kunde, der in seinen
ersten 60&nbsp;% nicht erreichbar ist, wird als <b>nicht machbar</b> gemeldet, statt zu spät
beliefert zu werden. Taucht ein Kunde unerwartet in dieser Liste auf, ist die Prio ein möglicher
Grund.</div>

<a name="k-fahrer"></a>
<h3 id="k-fahrer">A.7 Wie viele Fahrer der Tag braucht</h3>
<p>Die Zahl ist <b>keine Schätzung</b>. Sie fällt beim Rechnen von selbst heraus:</p>
{{FORMEL:<b>Fahrer</b> = wie viele Menschen an diesem Tag mindestens einmal rausfahren}}
<p>Die Runden werden <b>nacheinander</b> geplant. Wer schon gefahren ist, steht bereits auf der
Lohnliste und kostet die nächste Runde <b>nichts mehr</b>; ein zusätzlicher Mensch kostet einen
ganzen Arbeitstag. Deshalb greift die Planung von selbst lieber zu einem Fahrer, der ohnehin da
ist – und hält dessen Tour <b>kurz genug</b>, dass er rechtzeitig zurück ist.</p>
{{FORMEL:<b>Abfahrt in Runde k</b> = max( Rundenstart k ; Heimkehr aus Runde k−1 + Beladezeit )}}
<div class="warnung"><b>Diese Zahl hängt an Ihren Zusagen, nicht an der Mathematik.</b> Sie ändert
sich mit den Rundenzeiten, der Haltezeit, der Beladezeit, der Arbeitszeit und dem Rückkehr-Modus.
Was <i>Ihre</i> Zusagen kosten, rechnen die Knöpfe <b>„🔎 Verbesserungen suchen“</b> und
<b>„⇄ Varianten vergleichen“</b> aus (<a href="#zusagen">Kapitel 4</a>). Das ist die eigentliche
Aufgabe dieser Software.</div>

<a name="k-rueckkehr"></a>
<h3 id="k-rueckkehr">A.8 Der Rückkehr-Modus</h3>
<p>Er legt fest, <b>wo die Zusage endet</b> – und damit die Fahrerzahl:</p>
<table>
  <tr><th>Modus</th><th>Die Bedingung, die der Solver bekommt</th></tr>
  <tr><td><b>Beim Kunden geliefert</b></td>
      <td>Nur das Zeitfenster am <b>Knoten</b>: Ankunft beim Kunden ≤ Zusage. Die Heimfahrt ist
      frei.</td></tr>
  <tr><td><b>Zurück im Hof</b></td>
      <td>Zusätzlich: <b>Ende der Tour ≤ Zusage</b>. Der leere Rückweg muss ins Fenster passen –
      er frisst die Reichweite.</td></tr>
  <tr><td><b>Weich</b><br><i>heute</i></td>
      <td>Wie <i>Beim Kunden geliefert</i>, aber jede Sekunde <b>nach</b> der Zusage kostet den
      Wagen etwas. Er wägt selbst ab, ob die Reichweite den Verzug wert ist.</td></tr>
</table>
<div class="hinweis">Hier steht bewusst <b>keine</b> Fahrerzahl je Modus. Sie hängt an den Daten –
eine fest eingebaute Zahl wäre beim nächsten Datenstand falsch. <b>„⇄ Varianten vergleichen“</b>
rechnet sie für <i>Ihre</i> Daten aus, alle drei Modi mit derselben Rechenzeit.</div>

<a name="k-luecken"></a>
<h3 id="k-luecken">A.9 Freie Zeit in den Runden</h3>
{{FORMEL:<b>Lücke einer Tour</b> = Zusage der Runde − Ankunft beim <b>letzten Kunden</b>}}
<p>Nicht „Zusage − Heimkehr“: Der Wagen darf nach der Zusage leer heimfahren, das ist die
Rückfahrt und keine Lücke. Die <b>engste Tour</b> je Runde hat den kleinsten Puffer – sie kippt als erste,
wenn etwas dazukommt. Auf der Zeitachse ist die Lücke der <b>grüne Streifen</b>.</p>

<a name="k-spaet"></a>
<h3 id="k-spaet">A.10 Spät-Heimkehrer</h3>
{{FORMEL:<b>bereit</b> = Heimkehr + Beladezeit &nbsp;&nbsp;→&nbsp;&nbsp; spät heim, wenn <b>bereit &gt; Start der nächsten Runde</b>}}
<p>Die Auswertung trennt drei Fälle: <b>spürbarer Verzug</b> (≥ 1&nbsp;min), <b>Sekundenrauschen</b>
(unter einer Minute) und <b>ohne Folge</b> (der Fahrer hat danach ohnehin frei). Nur der erste
Fall kostet etwas.</p>
<div class="hinweis"><b>Ein Spät-Heimkehrer fällt nicht aus.</b> Er startet die nächste Runde
später und schafft dort weniger. Die <b>Zusagen verschieben sich nie</b> – es gibt keinen
aufsummierten Verzug.</div>

<a name="k-teuer"></a>
<h3 id="k-teuer">A.11 Kunden mit hohem Streckenanteil</h3>
{{FORMEL:<b>km je Belieferung</b> = Strecke der Tour ÷ Belieferungen dieser Tour}}
<p>Jede Belieferung trägt ihren Anteil an der Tour, in der sie gefahren wird. Wer viermal am Tag
beliefert wird und weit draußen sitzt, sammelt so schnell 70–80&nbsp;km <b>an einem Tag</b>.
Daneben zählt das Programm die <b>zu teuren Touren</b>: solche mit fünf oder weniger
Belieferungen.</p>

<a name="k-max-vs-arbeit"></a>
<h3 id="k-max-vs-arbeit">A.12 Max. Tourdauer vs. Arbeitszeit</h3>
<table>
  <tr><th>Größe</th><th>Bedeutung</th><th>heute</th></tr>
  <tr><td><b>Max. Dauer EINER Tour</b></td>
      <td>Obergrenze <b>einer</b> Tour – eine Solver-Nebenbedingung. Steht in den
      <b>Einstellungen</b> (Technik).</td><td>12,0&nbsp;h</td></tr>
  <tr><td><b>Arbeitszeit eines Fahrers</b></td>
      <td>Arbeitstag <b>eines Menschen</b> – die Bezugsgröße der <a href="#k-zeit">Auslastung</a>.
      Steht in den <b>Zusagen</b>.</td><td>10:00&nbsp;h</td></tr>
</table>
<p>Solange jedes Fahrzeug genau eine Tour fährt, sehen beide gleich aus. Im Runden-Modell driften
sie auseinander: <b>Mehrere Touren passen in einen Arbeitstag</b>, jede einzelne bleibt weit unter
der Tour-Obergrenze (typisch: längste Tour unter 3&nbsp;h, längster Fahrertag fast 10&nbsp;h).</p>

<a name="k-abdeckung"></a>
<h3 id="k-abdeckung">A.13 Kartenabdeckung – warum die Snap-Distanz allein nicht reicht</h3>
<p>Das Routing „snappt“ jeden Punkt auf die nächste befahrbare Straße. Das ehrliche Kriterium ist
aber das <b>Grenzpolygon</b> des geladenen Extrakts: Liegt ein Kunde außerhalb, wird er
ausgeschlossen.</p>
{{DEUTUNG:Die Snap-Distanz allein taugt <b>nicht</b>: Kunden knapp hinter der Landesgrenze snappen
nur 152–339&nbsp;m weit – nämlich auf abgeschnittene <b>Straßenstummel</b>, die der Extrakt an der
Grenze zurücklässt. Das Ortsnetz selbst fehlt. Folge: zwei Adressen im selben Ort, 1,16&nbsp;km
Luftlinie – und das Routing meldet <b>17,35&nbsp;km</b>. Das Grenzpolygon trennt sauber: alle
kaputten Kunden erkannt, kein einziger Fehlalarm.}}
<table>
  <tr><th>Schwelle</th><th>Wirkung</th></tr>
  <tr><td>Snap &gt; 1000&nbsp;m</td><td>Kunde wird <b>ausgeschlossen</b> (fängt Snaps von
      Kilometern an die Kartengrenze).</td></tr>
  <tr><td>Snap &gt; 100&nbsp;m</td><td>Nur <b>Meldung</b> im Report – fehlendes Ortsnetz oder eine
      abgelegene Adresse (Aussiedlerhof).</td></tr>
</table>

<a name="k-fenster"></a>
<h3 id="k-fenster">A.14 Zeitfenster am Kunden und zurückgestellte Kunden</h3>
<p>Zusätzlich zum Rundenfenster kann ein <b>einzelner</b> Kunde eigene Grenzen haben
(<a href="#daten">Kapitel 3.3</a>). Vor dem Optimieren prüft die Anwendung jede Zeitvorgabe
gegen die reine Anfahrt vom Depot:</p>
{{FORMEL:<b>früheste mögliche Ankunft</b> = Abfahrt Depot + Fahrzeit(Depot → Kunde) × Zeitfaktor}}
<p>Liegt die schon <i>nach</i> der Obergrenze, ist die Vorgabe unerfüllbar – kein Optimierer der
Welt ändert daran etwas. Statt den ganzen Lauf scheitern zu lassen, wird der Kunde
<b>zurückgestellt</b> und erscheint in der Planung unter <b>„Ohne Lieferung“</b>, mit dem Grund im
Klartext:</p>
{{FORMEL:Kunde XY (c:128): Fenster endet 09:00 ist nicht zu schaffen – vom Depot frühestens 09:24.}}
<div class="warnung"><b>Ein Kunde ohne Lieferung bekommt keine Ware.</b> Er steht auf keiner Tour,
in keinem PDF und auf keiner Karte. Prüfen Sie diese Kachel, <b>bevor</b> Sie die Fahrpläne
herausgeben.</div>

<a name="k-geometrie"></a>
<h3 id="k-geometrie">A.15 Karten-Geometrie</h3>
<p>Für die gezeichneten Routen fragt die Anwendung das Routing mit
<code>continue_straight=false</code> ab. Ohne diese Option ist das Wenden <i>an</i> einem
Wegpunkt verboten: Der Wagen fährt am erreichten Stopp vorbei und dreht erst über den nächsten
Block – auf der Karte sichtbar als unschöne <b>Schleife</b>, und Karte und Berechnung liefen rund
2&nbsp;% auseinander.</p>
<div class="hinweis"><b>Das Routing benutzt ein eigenes Liefer-Profil.</b> Das Standardprofil
sperrt das Einbiegen in „Anlieger frei“-Straßen – ein Lieferfahrzeug <b>ist</b> aber Anlieger.
Gemessen: 1,48&nbsp;km statt 0,30&nbsp;km zu einem Kunden, weil Anfahrt und Abfahrt dieselbe
Schleife durchs Dorf fuhren.</div>

<a name="k-ziel"></a>
<h3 id="k-ziel">A.16 Zielfunktion des Solvers</h3>
{{FORMEL:minimiere &nbsp; Σ Fahrzeit (aller Kanten) &nbsp;+&nbsp; Σ Fixkosten (je eingesetztem Fahrzeug)}}
<p>Die <b>Fixkosten</b> sind ein Zeitäquivalent in Sekunden: Es „kostet“ Zeit, ein weiteres
Fahrzeug einzusetzen. Und der entscheidende Kniff des Runden-Modells:</p>
{{FORMEL:Ein Fahrer, der <b>heute schon gefahren ist</b>, kostet <b>nichts mehr</b>.<br>
Ein <b>neuer</b> Fahrer kostet einen ganzen Arbeitstag.}}
<p>Ohne diesen Unterschied greift der Solver in jeder Runde zum frischen Fahrer mit vollem
Zeitbudget – und die Fahrerzahl explodiert.</p>
"""},
    # ---------------------------------------------------------------- Anhang B
    {"id": "glossar", "titel": "B · Glossar", "html": """
<h2>B · Glossar</h2>
<ul>
  <li><b>Runde</b> – eine <b>Zusage</b> an den Kunden: Die Lieferung erfolgt innerhalb des
      Rundenfensters. Der Tag hat vier davon. Runde&nbsp;<i>k</i> beliefert
      alle Kunden mit <code>bedarf ≥ k</code> (<a href="#modell">Kapitel 2</a>).</li>
  <li><b>Zusage</b> – die späteste Lieferzeit <b>beim Kunden</b>: bis wann er seine Ware hat.
      <b>Nicht</b> die Rückkehrzeit des Wagens.</li>
  <li><b>Rundenfenster</b> – von der Abfahrt der Runde bis zu ihrer Zusage.</li>
  <li><b>Endzeit</b> – das Zeitbudget <b>einer</b> Tour (Rechtsklick auf die Tour →
      „Endzeit verschieben“).</li>
  <li><b>Befund</b> – ein Prüfergebnis der Anwendung (Zusage gerissen, Beladezeit zu knapp,
      Arbeitstag überschritten).</li>
  <li><b>Bedarf</b> – <b>wie oft</b> ein Kunde am Tag beliefert wird (1…4) – seine
      <b>Zahlungsklasse</b>. <i>Keine Menge.</i></li>
  <li><b>Belieferung</b> – <b>eine Anfahrt</b>. „… Belieferungen an … Kunden“: Ein Kunde mit
      <code>bedarf&nbsp;3</code> zählt einmal als Kunde und dreimal als Belieferung.</li>
  <li><b>Prio</b> – „nicht als <b>Letzter</b>“, nicht „zuerst“: Ein Prio-1-Kunde muss in den
      ersten 60&nbsp;% seines Rundenfensters beliefert sein (<a href="#k-runden">A.6</a>).</li>
  <li><b>Rückkehr-Modus</b> – er legt fest, wo die Zusage endet: <i>Zurück im Hof</i> ·
      <i>Weich</i> · <i>Beim Kunden geliefert</i> (<a href="#k-rueckkehr">A.8</a>).</li>
  <li><b>Spät-Heimkehrer</b> – ein Fahrer, der zu spät zurück ist, um die nächste Runde pünktlich
      zu starten. <b>Er fällt nicht aus</b> – er startet später und schafft weniger
      (<a href="#k-spaet">A.10</a>).</li>
  <li><b>Lücke</b> – freie Zeit im Rundenfenster: Zusage − Ankunft beim letzten Kunden. <b>Dort
      passen Nachbestellungen hinein</b> (<a href="#k-luecken">A.9</a>). Auf der Zeitachse der
      grüne Streifen.</li>
  <li><b>Beladezeit</b> – die Pause zwischen zwei Touren desselben Fahrers (zurück, neu beladen,
      wieder los). Heute 15&nbsp;min.</li>
  <li><b>Haltezeit</b> – die Zeit bei <i>einem</i> Kunden (abladen, quittieren). Heute 3&nbsp;min –
      der empfindlichste Wert des Plans (<a href="#k-halt">A.4</a>).</li>
  <li><b>Auslastung</b> – Arbeitstag ÷ Arbeitszeit, <b>je Fahrer</b>. Nie über Touren mitteln
      (<a href="#k-zeit">A.1</a>).</li>
  <li><b>Tour</b> – <i>eine</i> Rundfahrt eines Fahrzeugs: Depot → Kunden → Depot. Ein Fahrer
      fährt mehrere Touren am Tag.</li>
  <li><b>Wartezeit</b> – das Fahrzeug steht, weil ein Stopp erst später beliefert werden darf
      (<a href="#k-warten">A.5</a>).</li>
  <li><b>Ohne Lieferung</b> – Kunden, die <b>keine Lieferung</b> bekommen, weil ihre Zeitvorgabe
      unerfüllbar war. Mit Grund im Klartext.</li>
  <li><b>Zeitachse / Gantt</b> – die Balkenansicht über den Tag: eine Zeile je Mensch,
      Rundenfenster als Bänder, Tourblöcke zweigeteilt (<a href="#gantt">Kapitel 7</a>).
      <b>Der Arbeitsplatz.</b></li>
  <li><b>Ablage („Nicht zugeordnet“)</b> – im Routen-Editor: Stopps, die aus ihrer Tour genommen
      wurden. Sie sind nicht verloren, werden aber auch <b>nicht angefahren</b>
      (<a href="#editor">Kapitel 8.3</a>).</li>
  <li><b>Depot</b> – die Zentrale. Start und Ziel aller Touren.</li>
  <li><b>Solver</b> – der Optimierer (Google OR-Tools), der die Touren berechnet
      (<a href="#k-ziel">A.16</a>).</li>
  <li><b>OSRM</b> – der Routing-Dienst, der Fahrzeiten und Streckenverläufe auf dem echten
      Straßennetz berechnet.</li>
  <li><b>Extrakt</b> – der heruntergeladene Kartenausschnitt, mit dem das Routing arbeitet
      (<a href="#kartenmaterial">Kapitel 10</a>).</li>
  <li><b>Geokodierung</b> – Adresse → Koordinaten (Internet nötig).</li>
  <li><b>Report</b> – Textprotokoll eines Laufs (<code>output/report.md</code>) mit Parametern,
      Kennzahlen, Parameter und Warnungen.</li>
</ul>
"""},
    # ---------------------------------------------------------------- Anhang C
    {"id": "lizenz", "titel": "C · Lizenz", "html": LIZENZ_HTML},
]


def _inhalt_html() -> str:
    """Baut das Inhaltsverzeichnis (Kapitel 0) aus den Fachkapiteln – ein Link je Kapitel."""
    zeilen = "".join(
        f'<li><a href="#{k["id"]}">{k["titel"]}</a></li>' for k in _KAPITEL
    )
    return (
        "<h2>0 · Inhaltsverzeichnis</h2>\n"
        "<p>Klicken Sie ein Kapitel an, um direkt dorthin zu springen. <b>Wer wenig Zeit hat,"
        " liest Kapitel 2 (das Modell), Kapitel 7 (die Zeitachse) und Kapitel 4 (die"
        " Zusagen).</b> Wie die Kennzahlen gerechnet werden, steht in"
        " <a href=\"#kennzahlen\">Anhang A</a>.</p>\n"
        f'<ol class="toc-liste">{zeilen}</ol>'
    )


# Vollständige Sektionsliste: Inhaltsverzeichnis (Kapitel 0) + Fachkapitel.
# Das Inhaltsverzeichnis ist nur für Konsumenten mit eigener Navigation überflüssig
# ("toc"-Flag): der HTML-Export überspringt es, weil die Sidebar bereits das Verzeichnis ist.
SEKTIONEN = [
    {"id": "inhalt", "titel": "0 · Inhaltsverzeichnis", "toc": True, "html": _inhalt_html()},
] + _KAPITEL
