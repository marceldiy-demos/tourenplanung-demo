# config.py – Zentrale Konfiguration der OpenTour.
# Alle Werte sind über Umgebungsvariablen (.env) überschreibbar, damit nichts
# verstreut hartkodiert ist. Nach WP0 eingefroren –
# Änderungen nur durch den Integrations-Agenten (WP8) mit Begründung im Report.
import os

# Version der Anwendung (zentral; von GUI, Report und Git-Tag genutzt).
APP_VERSION = "1.0.0"

# Anzeigename der Anwendung (Fenstertitel, Dashboard, Report, Karte, PDF).
# Frei über die .env setzbar (APP_NAME=…); Default ist der Projektname.
APP_NAME = os.getenv("APP_NAME", "OpenTour")


def _f(name: str, default) -> float:
    return float(os.getenv(name, default))


def _i(name: str, default) -> int:
    return int(os.getenv(name, default))


def _b(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "ja")


# --- Datenbank (Service-Name 'db' im Compose-Netz) ---
DB_HOST = os.getenv("DB_HOST", "db")
DB_PORT = _i("DB_PORT", 5432)
DB_NAME = os.getenv("DB_NAME", "tourenplanung")
DB_USER = os.getenv("DB_USER", "app")
DB_PASSWORD = os.getenv("DB_PASSWORD", "change_me")

# --- OSRM (Service-Name 'osrm' im Compose-Netz) ---
OSRM_HOST = os.getenv("OSRM_HOST", "osrm")
OSRM_PORT = _i("OSRM_PORT", 5000)
OSRM_URL = f"http://{OSRM_HOST}:{OSRM_PORT}"
# Name des geladenen OSRM-Extrakts (muss zu docker-compose.yml / .env passen).
# Daraus leitet sich das Abdeckungs-Polygon ab: osrm/<OSRM_DATA>.poly
OSRM_DATA = os.getenv("OSRM_DATA", "berlin-latest")

# --- Kartenabdeckung / Off-Map-Erkennung ---
# OSRM "snappt" jeden Punkt auf die nächste routbare Straße. Liegt ein Punkt außerhalb
# der Kartenabdeckung (z. B. ein Nachbargebiet jenseits des Regions-Extrakts), landet der
# Snap u. U. viele Kilometer entfernt an der Kartengrenze – Fahrzeit/Distanz werden falsch
# und die Route zeichnet eine lange Linie "ins Leere" weg vom echten Marker.
# Punkte mit Snap-Distanz > OFFMAP_SNAP_MAX_M gelten als außerhalb der Karte und werden
# mit ausdrücklicher Warnung aus der Optimierung ausgeschlossen (statt still verfälscht).
# Default 1000 m: fängt die echten "Route ins Leere"-Fälle (Snap ≥ ~5 km an die Kartengrenze).
OFFMAP_SNAP_MAX_M = _i("OFFMAP_SNAP_MAX_M", 1000)
# ACHTUNG, gemessen am 09.07.2026: Ein Snap deutlich UNTER dieser Schwelle ist KEIN Freibrief.
# Grenznahe Kunden in einem Nachbargebiet (Randort A/B/C) snappen nur 152–339 m
# weit – nämlich auf abgeschnittene Straßenstummel, die der Regions-Extrakt an der
# Gebietsgrenze zurücklässt. Das Ortsnetz selbst fehlt. Folge: Randort 094 → Randort 217 sind
# 1,16 km Luftlinie, OSRM routet 17,35 km (Faktor 14,9), und der Stopp liegt ~300 m neben der
# gezeichneten Route. Die Kunden wurden still eingeplant, statt aufzufallen.
# Deshalb zusätzlich eine Melde-Schwelle (kein Ausschluss): in einem vollständigen Extrakt
# snappen deutsche Adressen auf wenige Zehnermeter (gemessen: Median 12 m, p99 47 m). Alles
# über SNAP_WARN_M deutet auf fehlendes Ortsnetz ODER eine abgelegene Adresse (Aussiedlerhof)
# – beides gehört in den Report, weil die Route dann nicht bis zur Tür führt.
# Umwegfaktor-Heuristiken taugen hier NICHT: Kunden an einem Fluss ohne nahe Brücke (ein Vorort,
# Faktor 19,3) schlagen stärker aus als die echten Off-Map-Fälle.
SNAP_WARN_M = _i("SNAP_WARN_M", 100)
# Das ehrliche Abdeckungs-Kriterium: das Grenzpolygon des heruntergeladenen Extrakts
# (`osrm/<OSRM_DATA>.poly`, von Geofabrik bzw. beim Merge-Bau selbst geschrieben).
# Validiert am 09.07.2026 gegen die reale Kundenliste: trennt die 6 kaputten grenznahen Kunden
# sauber ab, ohne einen einzigen Fehlalarm unter den abgedeckten Kunden (die Snap-Heuristik
# schafft das nicht).
# Kunden außerhalb des Polygons werden mit Warnung ausgeschlossen. Fehlt die Datei, fällt die
# Prüfung still auf die Snap-Schwellen zurück (Verhalten wie vorher).
COVERAGE_PRUEFEN = _b("COVERAGE_PRUEFEN", "1")
# Sicherheitsnetz für die Karte: springt die OSRM-Straßengeometrie zwischen zwei
# aufeinanderfolgenden Stützpunkten weiter als dieser Wert, gilt sie als "Void-Leg"
# (Teleport zur Kartengrenze) → Rückfall auf Luftlinie zwischen den echten Stopps + Warnung.
GEOMETRIE_VOID_LEG_M = _i("GEOMETRIE_VOID_LEG_M", 2500)

# --- Depot / Zentrale ---
# Default-Koordinaten der Zentrale (Beispiel, hier: Berlin-Mitte). Für den echten Einsatz
# die eigene Zentrale eintragen – am einfachsten über die .env: DEPOT_LAT / DEPOT_LON /
# DEPOT_NAME. Die Beispieldaten in daten/ liegen zur Default-Region (siehe OSRM_DATA).
DEPOT_LAT = _f("DEPOT_LAT", 52.5200)
DEPOT_LON = _f("DEPOT_LON", 13.4050)
DEPOT_NAME = os.getenv("DEPOT_NAME", "Zentrale (Beispiel)")

# --- Zeit / Fahrplan ---
HALTEZEIT_MIN = _i("HALTEZEIT_MIN", 3)
HALTEZEIT_SEK = HALTEZEIT_MIN * 60
TOUR_START = os.getenv("TOUR_START", "08:00")            # "HH:MM"
# Obergrenze für EINE Tour (Solver-Nebenbedingung, begrenzt den Span je Fahrzeug).
MAX_TOURDAUER_H = _f("MAX_TOURDAUER_H", 8)
MAX_TOURDAUER_SEK = int(MAX_TOURDAUER_H * 3600)
# Arbeitszeit EINES FAHRERS pro Tag – die Bezugsgröße der Zeit-Auslastung im Dashboard.
# Bewusst getrennt von MAX_TOURDAUER_H: solange jedes Fahrzeug genau eine Tour fährt, sind
# beide Werte zufällig gleich. Sobald ein Fahrer mehrere Touren hintereinander fährt (die
# kurzen Split-Touren dauern oft < 40 min), driften sie auseinander. Die Kapazitäts-Auslastung
# (Ladung ÷ Kapazität) sagt über den Arbeitstag NICHTS – sie liegt bauartbedingt nahe 100 %.
ARBEITSZEIT_H = _f("ARBEITSZEIT_H", 8)
ARBEITSZEIT_SEK = int(ARBEITSZEIT_H * 3600)
# Beladezeit zwischen zwei Touren DESSELBEN Fahrers: zurück in die Zentrale, neu beladen,
# wieder los. Sie geht NICHT in den Solver ein (der plant je Fahrzeug eine Tour), sondern in
# die Schichtbildung – und sie ist dort der teuerste Parameter überhaupt: Mit den Daten vom
# 13.07.2026 (11 Touren, 29:28 h) kippt sie bei **10 Minuten** die nötige Fahrerzahl von
# 4 auf 5. Ein Fahrer mit fünf kurzen Touren zahlt sie viermal.
WECHSELZEIT_MIN = _i("WECHSELZEIT_MIN", 15)
WECHSELZEIT_SEK = WECHSELZEIT_MIN * 60

# ═══════════════════════════════════════════════════════════════════════════════════════════
# DIE RUNDEN – und was daran VERHANDELBAR ist
# ═══════════════════════════════════════════════════════════════════════════════════════════
#
# Der `bedarf` eines Kunden (1…4) ist seine ZAHLUNGSKLASSE: Wer mehr zahlt, wird öfter
# beliefert. Runde k beliefert alle Kunden mit `bedarf >= k`.
# Das ist ein Vertrag und NICHT optimierbar.
#
# Was eine Runde ist: ein LIEFERZEIT-VERSPRECHEN an den Kunden.
#
#     „Ihre erste Lieferung ist zwischen 06:30 und 09:15 bei Ihnen."
#
# Das Versprechen gilt am KUNDEN, nicht am Depot. Der Wagen darf danach noch leer heimfahren –
# das hat dem Kunden niemand versprochen. Diese Unterscheidung ist teuer erkauft (13.07.2026):
# Zwingt man jeden Wagen bis zur Frist zurück ins Depot, verliert er bei einem Kunden in
# einem abgelegenen Ort 40 Minuten Rückfahrt von seinen 165 – und die Randkunden werden „unmöglich".
#
# ── ALLES HIER IST VERHANDELBAR UND MUSS MIT DEM BETRIEB ABGESTIMMT WERDEN ──────────────
#
# Die Zeiten unten sind ERFUNDEN. Gemessen: 45 Minuten von Runde 3 zu Runde 2 verschoben
# kosten EINEN FAHRER WENIGER und machen zwei zuvor unerreichbare Kunden erreichbar.
# Das ist kein Detail, das ist der größte Hebel im ganzen Modell – und es ist genau die Sorte
# Entscheidung, die der Betriebsleiter treffen will, nicht wir. Die App muss sie ihm zeigen,
# nicht für ihn fällen.
RUNDEN_STARTS = [
    os.getenv("RUNDE_1_START", "06:30"),
    os.getenv("RUNDE_2_START", "09:30"),
    os.getenv("RUNDE_3_START", "11:45"),
    os.getenv("RUNDE_4_START", "15:00"),
]

# Bis wann muss der KUNDE seine Ware haben? (Nicht: wann der LKW zurück ist.)
RUNDEN_FRISTEN = [
    os.getenv("RUNDE_1_FRIST", "09:15"),
    os.getenv("RUNDE_2_FRIST", "11:30"),
    os.getenv("RUNDE_3_FRIST", "14:45"),
    os.getenv("RUNDE_4_FRIST", "16:30"),   # = Tagesstart + ARBEITSZEIT_H
]


def _hhmm_sek(text: str, default: int) -> int:
    try:
        h, m = str(text).strip().split(":")[:2]
        return int(h) * 3600 + int(m) * 60
    except (ValueError, IndexError):
        return default


RUNDEN_STARTS_SEK = [
    _hhmm_sek(RUNDEN_STARTS[0], 6 * 3600 + 1800),
    _hhmm_sek(RUNDEN_STARTS[1], 9 * 3600 + 1800),
    _hhmm_sek(RUNDEN_STARTS[2], 11 * 3600 + 2700),
    _hhmm_sek(RUNDEN_STARTS[3], 15 * 3600),
]
RUNDEN_FRISTEN_SEK = [
    _hhmm_sek(RUNDEN_FRISTEN[0], 9 * 3600 + 900),
    _hhmm_sek(RUNDEN_FRISTEN[1], 11 * 3600 + 1800),
    _hhmm_sek(RUNDEN_FRISTEN[2], 14 * 3600 + 2700),
    _hhmm_sek(RUNDEN_FRISTEN[3], 16 * 3600 + 1800),
]
MAX_RUNDEN = _i("MAX_RUNDEN", 4)

# ── Der Schalter, den der Betriebsleiter umlegen können muss ────────────────────────────────────
#
#   "geliefert"  Die Frist gilt am KUNDEN. Der Wagen darf danach leer heimfahren.
#                → weniger Fahrer, größere Reichweite.
#                → ABER: Wer spät heimkommt, startet die nächste Runde SPÄT und schafft
#                  dort weniger. (Er fällt nicht aus – er kommt nur später los.)
#   "rueckkehr"  Der Wagen muss zur Frist ZURÜCK IM DEPOT sein.
#                → jeder ist pünktlich für die nächste Runde bereit.
#                → ABER: kostet Reichweite, und damit Fahrer.
#   "weich"      Der Solver darf spät heimkommen, aber es kostet ihn etwas (RUECKKEHR_STRAFE
#                je Sekunde). Er wägt selbst ab, ob die Reichweite den Verzug wert ist.
#
# Das ist die Entscheidung, um die sich alles dreht – und sie gehört dem Betrieb, nicht uns.
RUECKKEHR_MODUS = os.getenv("RUECKKEHR_MODUS", "weich")     # geliefert | rueckkehr | weich
RUECKKEHR_STRAFE = _i("RUECKKEHR_STRAFE", 3)   # Kosten je Sekunde Verspätung (nur bei "weich")

# ── Prio: „nicht als Letzter" (Betrieb, 13.07.2026) ─────────────────────────────────────────────
#
# NICHT „Premium zuerst" – das würde die Routen zerreißen (ein Premium-Kunde 40 km draußen
# zwänge eine Extraschleife, und bei Fenstern, die zu 99 % voll sind, kippen dadurch andere
# Kunden heraus). der Betrieb will nur: Der Premium-Kunde soll nicht am ENDE der Fahrt drankommen.
#
# Umgesetzt als ZEITFENSTER, nicht als Reihenfolge: Ein Prio-1-Kunde muss in den ersten
# PRIO_ANTEIL des Rundenfensters beliefert sein. Das ist billig (der Solver kennt Zeitfenster)
# und drückt genau aus, was gemeint ist.
PRIO_ANTEIL = _f("PRIO_ANTEIL", 0.6)     # Prio 1 muss in den ersten 60 % des Fensters dran sein

# ── Leerlauf: wer gerade frei wurde, fährt weiter (Betrieb, 13.07.2026) ─────────────────────────
#
# Ohne diesen Wert ist der Solver bei der Fahrerwahl BLIND. Ein Fahrer, der heute schon
# gefahren ist, kostet nichts mehr (das ist der Mechanismus, der die Verkettung erzeugt) –
# aber damit kosten in einer Runde ALLE schon eingeteilten Fahrer gleich viel, nämlich 0.
# Jede Zuordnung hat denselben Zielwert; der Solver nimmt die niedrigsten Fahrzeug-Indizes.
# Gemessen: Tour 31 (Runde 4, 15:00) ging an einen Fahrer, der um 11:43 heimkam und
# 3 h 17 min stand – während ein anderer um 14:29 aus Runde 3 zurück war. Beide kosteten 0.
#
# Deshalb: Der schon eingeteilte Fahrer kostet nicht mehr 0, sondern SEINEN LEERLAUF –
# die Zeit, die er zwischen Heimkehr (+ Beladezeit) und dem Start dieser Runde untätig steht.
# Das ist eine Bedingung am EIGENEN Fahrzeug: Beim Lösen von Runde k steht seine Heimkehr aus
# Runde k−1 längst fest, sie ist eine ZAHL, keine Variable. Die OR-Tools-Kernregel (keine
# Bedingung zwischen zwei Fahrzeugen) bleibt unangetastet.
#
# Einheit: Kosten je Sekunde Leerlauf, gemessen in derselben Währung wie eine Fahrsekunde.
# Bei 1.0 wiegt eine Stunde Warten so schwer wie eine Stunde Fahren – für einen bezahlten
# Fahrer ist das ehrlich. Der Wert bleibt IMMER unter ARBEITSZEIT_SEK (dem Preis eines neuen
# Fahrers), sonst griffe der Solver lieber zu einem frischen Wagen und die Fahrerzahl stiege.
LEERLAUF_GEWICHT = _f("LEERLAUF_GEWICHT", 1.0)   # 0 = alter Zustand (Solver ist indifferent)

# Woher kommt die Prio? der Betrieb sagt: „Wer mehr zahlt, steht weiter vorn." Die Zahlungsklasse IST
# der bedarf – also lässt sich die Prio daraus ableiten (bedarf 4 → Prio 1). Die Spalte `prio`
# in kunden.csv steht heute überall auf 2, ist also wirkungslos.
# ACHTUNG: Das ist eine ANNAHME. der Betrieb muss sie bestätigen. Deshalb steht sie hier als Schalter
# und nicht versteckt im Code.
PRIO_QUELLE = os.getenv("PRIO_QUELLE", "bedarf")     # bedarf | spalte | aus

# --- Solver ---
FZG_FIXKOSTEN = _i("FZG_FIXKOSTEN", 900)        # Zeitäquiv. (s) je eingesetztem Fahrzeug
TIME_FACTOR = _f("TIME_FACTOR", 1.0)            # Kalibrierung OSRM ↔ Realität
RANDOM_SEED = _i("RANDOM_SEED", 42)
SOLVER_LIMIT_MODE = os.getenv("SOLVER_LIMIT_MODE", "time")   # "time" | "solutions"
# 180 s reichen NICHT (gemessen 10.07.2026): derselbe Datensatz lieferte bei 180 s einmal
# 10 Touren/658,8 km und einmal 12 Touren/832,3 km – 27 % Streuung, weil GUIDED_LOCAL_SEARCH
# noch nicht auskonvergiert war. Mit 420 s: 9 Touren/653,8 km, Zielwert 64.732 statt 66.067.
# Der Lauf dauert dadurch ~4 min länger; das ist die Sache wert, denn eine um 27 % schlechtere
# Tourenplanung fällt niemandem auf – sie sieht genauso plausibel aus.
SOLVER_LIMIT_TIME_S = _i("SOLVER_LIMIT_TIME_S", 420)
SOLVER_LIMIT_SOLUTIONS = _i("SOLVER_LIMIT_SOLUTIONS", 2000)  # nur bei mode="solutions"

# Es gibt KEINE Fahrersuche mehr. Sie war die Antwort auf die falsche Frage: Solange die
# Runden als überlappend galten, musste vorab entschieden werden, wer welche Runden fährt
# („Fahrerfluss"). Seit die Runden ein Lieferzeit-Versprechen sind, werden sie NACHEINANDER
# gelöst – wer schon gefahren ist, kostet nichts mehr, und die Fahrerzahl fällt von selbst
# heraus. Das ganze Konstrukt (fluss_suchen, Weiterfahrer/Abschließer, Rückwärtssuche) ist
# ersatzlos entfallen. Der Schlüssel bleibt hier nur, damit eine alte .env nicht bricht.
SOLVER_SUCH_LIMIT_S = _i("SOLVER_SUCH_LIMIT_S", 30)

# Strafe (Zeitäquiv. in s) dafür, einen Kunden MIT Zeitbedingung nicht zu beliefern.
# Sie muss jede denkbare Route überwiegen – sonst spart der Solver sich einen weit
# entfernten Kunden lieber, statt hinzufahren. 10 Mio s ≈ 116 Tage Fahrzeit: unbezahlbar.
# Der Kunde fällt also nur raus, wenn sein Zeitfenster wirklich nicht erfüllbar ist; dann
# steht er begründet in meta.nicht_zugeordnet, statt den ganzen Lauf auf INFEASIBLE zu
# ziehen. Ohne Zeitbedingung bekommt ein Kunde KEINE Disjunktion – er wird immer beliefert.
NICHT_ZUGEORDNET_STRAFE = _i("NICHT_ZUGEORDNET_STRAFE", 10_000_000)

# --- Dummy-Generator ---
N_KUNDEN = _i("N_KUNDEN", 250)
N_FAHRZEUGE = _i("N_FAHRZEUGE", 14)
N_SPLIT = _i("N_SPLIT", 3)
N_SYNC = _i("N_SYNC", 2)
INJECT_DEFEKT = _b("INJECT_DEFEKT", "1")        # 1 kaputter Datensatz zur Fehlerfall-Demo


def tour_start_sek() -> int:
    """Tourstart als Sekunden ab Mitternacht (für die Zeitdimension des Solvers)."""
    h, m = TOUR_START.split(":")
    return int(h) * 3600 + int(m) * 60
