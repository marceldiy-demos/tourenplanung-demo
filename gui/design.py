# gui/design.py – Die EINE Quelle für das Aussehen der App.
#
# Gestaltung „Kontrast“ (gewählt am 12.07.2026
# Kapitel 6a): Der Rahmen der App ist dunkel, die Arbeitsfläche hell. Das Werkzeug tritt
# zurück, die Daten treten vor – dasselbe Muster wie bei Onfleet, Samsara, Locus. Der einzige
# gefüllte Knopf (▶ Berechnen) sitzt in Orange auf dem dunklen Rahmen und ist damit der
# optisch lauteste Punkt im Fenster.
#
# REGEL: Kein Widget bekommt eine eigene, hart kodierte Farbe. Wer eine braucht, holt sie
# hier. Sonst driftet die Oberfläche wieder auseinander – genau das war der Zustand vorher
# (fünf verschiedene Grautöne, drei Randstärken, zwei Blaus).
#
# Was Qt-Stylesheets NICHT können (und was das Mockup deshalb schöner aussehen lässt als die
# echte App je wird): weiche Schatten (nur QGraphicsDropShadowEffect je Widget), Übergänge,
# Animationen, CSS-Variablen, flex/grid. Layout macht Qt selbst über die Layout-Klassen.
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QPalette

# --- Farbtabelle -------------------------------------------------------------
# Zwei Sätze, gleiche Schlüssel. Die App folgt der Systemeinstellung (hell/dunkel).

HELL = {
    # Rahmen: Titelleiste, Werkzeugleiste, Seitenspalte, Statusleiste
    "chrome_bg":        "#1c2531",
    "chrome_fg":        "#e9eef4",
    "chrome_fg_muted":  "#9db0c4",
    "chrome_line":      "#2c3846",
    "chrome_hover":     "#27323f",
    "chrome_aktiv":     "#2b3947",

    # Arbeitsfläche
    "bg":               "#eef0f4",
    "surface":          "#ffffff",
    "sunken":           "#f6f8fa",
    "line":             "#ccd3dd",
    "line_soft":        "#e2e7ee",
    "fg":               "#1b2331",
    "fg_muted":         "#5d6b81",
    "fg_faint":         "#8b96a7",

    # Akzent: GENAU EIN gefüllter Knopf pro Fenster
    "accent":           "#cf7326",
    "accent_hover":     "#b7621b",
    "accent_fg":        "#ffffff",
    "accent_soft":      "#fbe8d6",

    # Semantik – getrennt vom Akzent, nie als Dekoration verwenden
    "ok":               "#2c7a51",
    "warn":             "#a56a09",
    "warn_soft":        "#fbeecd",
    "crit":             "#bd3a2e",
    "crit_soft":        "#fadfdc",
    "info":             "#26638f",
    "info_soft":        "#dbeaf5",
}

DUNKEL = {
    "chrome_bg":        "#10151c",
    "chrome_fg":        "#e9eef4",
    "chrome_fg_muted":  "#9db0c4",
    "chrome_line":      "#242e3a",
    "chrome_hover":     "#1b232d",
    "chrome_aktiv":     "#232e3a",

    "bg":               "#171c24",
    "surface":          "#1e242e",
    "sunken":           "#191f28",
    "line":             "#333c4a",
    "line_soft":        "#29313c",
    "fg":               "#e4e9f0",
    "fg_muted":         "#98a4b6",
    "fg_faint":         "#6d7a8c",

    "accent":           "#e0913f",
    "accent_hover":     "#eda757",
    "accent_fg":        "#241505",
    "accent_soft":      "#3a2a15",

    "ok":               "#4aa675",
    "warn":             "#d09a3c",
    "warn_soft":        "#3a2f16",
    "crit":             "#e0705f",
    "crit_soft":        "#3d211d",
    "info":             "#6ba7d4",
    "info_soft":        "#1b2f3f",
}

RADIUS = 5          # Knöpfe, Felder, Karten
RADIUS_GROSS = 8    # Kacheln


def dunkel_modus() -> bool:
    """Folgt der Systemeinstellung. Fällt auf die Fensterfarbe zurück, wenn Qt die
    ColorScheme-API nicht anbietet (ältere Plattform-Plugins)."""
    try:
        schema = QGuiApplication.styleHints().colorScheme()
        if schema == Qt.ColorScheme.Dark:
            return True
        if schema == Qt.ColorScheme.Light:
            return False
    except (AttributeError, RuntimeError):
        pass
    app = QGuiApplication.instance()
    if app is None:
        return False
    return app.palette().color(QPalette.ColorRole.Window).lightness() < 128


def farben() -> dict:
    return DUNKEL if dunkel_modus() else HELL


def f(name: str) -> str:
    """Eine Farbe holen. gui/design.f('crit') statt '#bd3a2e' irgendwo im Code."""
    return farben()[name]


def qcolor(name: str) -> QColor:
    return QColor(farben()[name])


def web_farben() -> dict:
    """Dieselbe Palette für die eingebettete Auswertung (dashboard.html im Fenster).

    Die HTML-Seite hat ihr eigenes, eigenständiges Schema – richtig so, sie wird auch im
    Browser geöffnet und soll dort für sich stehen. IM FENSTER sah sie damit aber aus wie ein
    Fremdkörper: heller Karton in einer dunklen App. Diese Zuordnung bildet die App-Farben auf
    die CSS-Variablen der Seite ab, damit der Bereich zur Anwendung gehört."""
    c = farben()
    return {
        "page": c["bg"],
        "surface-1": c["surface"],
        "text-primary": c["fg"],
        "text-secondary": c["fg_muted"],
        "muted": c["fg_faint"],
        "grid": c["line_soft"],
        "baseline": c["line"],
        # Die Diagrammreihen bleiben eine Blau-Familie (eine Farbe, drei Töne) – der Akzent
        # der App gehört dem EINEN Hauptknopf und darf hier nicht zur Dekoration werden.
        "series-1": c["info"],
        "series-2": c["info_soft"] if dunkel_modus() else "#6fa8e8",
        "series-3": "#1e3a54" if dunkel_modus() else "#b8d4f5",
        "border": c["line_soft"],
    }


# --- Stylesheet --------------------------------------------------------------

def stylesheet() -> str:
    """Das komplette QSS der App. Wird einmal auf die QApplication gesetzt."""
    c = farben()
    return f"""
/* ---- Grundfläche ---- */
QMainWindow, QWidget {{
    background: {c['bg']};
    color: {c['fg']};
}}
/* Ein Qt-Typselektor trifft AUCH ALLE UNTERKLASSEN – und QLabel IST ein QWidget. Ohne diese
   Zeile malt jedes Label der App einen deckenden Kasten in der Grundfarbe. Auf der Arbeits-
   fläche fällt das nicht auf (farbgleich), aber überall dort, wo ein Label auf etwas ANDEREM
   sitzt, steht es als schwarzer Balken hinter dem Text: in jeder QGroupBox (Grund `surface`),
   in den Bannern, auf der Werkzeugleiste (dort im hellen Thema sogar als WEISSER Kasten auf
   dunklem Grund). Genau das hat der Nutzer gemeldet („der Hintergrund hinter den Textblöcken
   ist schwarz und nicht transparent").

   Die REIHENFOLGE ist zwingend: QWidget und QLabel sind beides nackte Typselektoren, haben
   also dieselbe CSS2-Spezifität. Bei Gleichstand gewinnt die SPÄTERE Regel – vor dem Block
   darüber verpufft sie wirkungslos. Qt-Stylesheets folgen der CSS2-Spezifität.

   Labels, die selbst ein `background:` setzen (Annahme-Marken, Warnbanner), behalten es: Ein
   Widget-eigenes Stylesheet schlägt das der Anwendung. */
QLabel {{ background: transparent; }}
QToolTip {{
    background: {c['chrome_bg']};
    color: {c['chrome_fg']};
    border: 1px solid {c['chrome_line']};
    padding: 4px 6px;
}}

/* ---- Rahmen: Werkzeugleiste, Seitenspalte, Statusleiste ---- */
QToolBar#hauptleiste {{
    background: {c['chrome_bg']};
    border: none;
    border-bottom: 1px solid {c['chrome_line']};
    padding: 6px 8px;
    spacing: 8px;
}}
QToolBar#hauptleiste QLabel {{
    color: {c['chrome_fg_muted']};
}}
QToolBar#hauptleiste QPushButton {{
    background: {c['chrome_hover']};
    color: {c['chrome_fg']};
    border: 1px solid {c['chrome_line']};
    border-radius: {RADIUS}px;
    padding: 6px 12px;
}}
QToolBar#hauptleiste QPushButton:hover {{
    background: {c['chrome_aktiv']};
}}
QToolBar#hauptleiste QLineEdit {{
    background: {c['chrome_hover']};
    color: {c['chrome_fg']};
    border: 1px solid {c['chrome_line']};
    border-radius: {RADIUS}px;
    padding: 5px 8px;
}}

/* Die EINE Primäraktion. Ein zweiter gefüllter Knopf zerstört die Hierarchie.
   Beide Selektoren nötig: „QToolBar#hauptleiste QPushButton“ oben ist spezifischer als
   „QPushButton#primaer“ (Qt folgt der CSS2-Spezifität) und würde den Knopf sonst wieder
   grau färben – der Knopf saß dann unsichtbar im dunklen Rahmen. */
QPushButton#primaer,
QToolBar#hauptleiste QPushButton#primaer {{
    background: {c['accent']};
    color: {c['accent_fg']};
    border: 1px solid {c['accent']};
    border-radius: {RADIUS}px;
    padding: 7px 18px;
    font-weight: 700;
}}
QPushButton#primaer:hover,
QToolBar#hauptleiste QPushButton#primaer:hover {{
    background: {c['accent_hover']};
    border-color: {c['accent_hover']};
}}
QPushButton#primaer:disabled,
QToolBar#hauptleiste QPushButton#primaer:disabled {{
    background: {c['chrome_hover']};
    border-color: {c['chrome_line']};
    color: {c['chrome_fg_muted']};
}}

QStatusBar {{
    background: {c['chrome_bg']};
    color: {c['chrome_fg_muted']};
    border-top: 1px solid {c['chrome_line']};
}}
QStatusBar QLabel {{ color: {c['chrome_fg_muted']}; }}

/* ---- Seitenspalte (vier Bereiche) ---- */
QListWidget#seitenspalte {{
    background: {c['chrome_bg']};
    color: {c['chrome_fg']};
    border: none;
    border-right: 1px solid {c['chrome_line']};
    outline: none;
    padding: 6px 4px;
}}
QListWidget#seitenspalte::item {{
    padding: 10px 12px;
    border-radius: {RADIUS}px;
    margin: 1px 2px;
}}
QListWidget#seitenspalte::item:hover {{
    background: {c['chrome_hover']};
}}
QListWidget#seitenspalte::item:selected {{
    background: {c['chrome_aktiv']};
    color: {c['chrome_fg']};
    border-left: 3px solid {c['accent']};
}}

/* ---- Arbeitsfläche ---- */
QPushButton {{
    background: {c['surface']};
    color: {c['fg']};
    border: 1px solid {c['line']};
    border-radius: {RADIUS}px;
    padding: 6px 12px;
}}
QPushButton:hover {{ border-color: {c['fg_faint']}; }}
QPushButton:disabled {{ color: {c['fg_faint']}; background: {c['sunken']}; }}

QLineEdit, QSpinBox, QDoubleSpinBox, QTimeEdit, QComboBox, QPlainTextEdit, QTextEdit {{
    background: {c['surface']};
    color: {c['fg']};
    border: 1px solid {c['line']};
    border-radius: {RADIUS}px;
    padding: 5px 7px;
    selection-background-color: {c['accent']};
    selection-color: {c['accent_fg']};
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTimeEdit:focus, QComboBox:focus {{
    border-color: {c['accent']};
}}

QTableWidget, QTreeWidget, QListWidget, QTableView, QTreeView {{
    background: {c['surface']};
    alternate-background-color: {c['sunken']};
    color: {c['fg']};
    border: 1px solid {c['line_soft']};
    border-radius: {RADIUS}px;
    gridline-color: {c['line_soft']};
    selection-background-color: {c['accent_soft']};
    selection-color: {c['fg']};
    outline: none;
}}
QHeaderView::section {{
    background: {c['sunken']};
    color: {c['fg_muted']};
    border: none;
    border-bottom: 1px solid {c['line']};
    border-right: 1px solid {c['line_soft']};
    padding: 6px 8px;
    font-weight: 600;
}}

QGroupBox {{
    border: 1px solid {c['line_soft']};
    border-radius: {RADIUS_GROSS}px;
    margin-top: 14px;
    padding: 10px;
    background: {c['surface']};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
    /* Ohne eigenen Hintergrund scheint hier die Fensterfarbe durch und der Titel sitzt in
       einem dunklen Kasten, der nichts mit der hellen Box darunter zu tun hat. Er muss
       dieselbe Fläche haben wie die Box, deren Rahmen er unterbricht. */
    background: {c['surface']};
    color: {c['fg_muted']};
    font-weight: 700;
}}

QTabWidget::pane {{ border: 1px solid {c['line']}; border-radius: {RADIUS}px; }}
QTabBar::tab {{
    background: transparent;
    color: {c['fg_muted']};
    padding: 7px 14px;
    border-bottom: 2px solid transparent;
}}
QTabBar::tab:selected {{
    color: {c['fg']};
    border-bottom-color: {c['accent']};
    font-weight: 600;
}}

QMenu {{
    background: {c['surface']};
    color: {c['fg']};
    border: 1px solid {c['line']};
    border-radius: {RADIUS}px;
    padding: 4px;
}}
QMenu::item {{ padding: 6px 22px 6px 12px; border-radius: 4px; }}
QMenu::item:selected {{ background: {c['accent_soft']}; }}
QMenu::separator {{ height: 1px; background: {c['line_soft']}; margin: 4px 8px; }}

QProgressBar {{
    background: {c['sunken']};
    border: 1px solid {c['line_soft']};
    border-radius: {RADIUS}px;
    text-align: center;
    color: {c['fg_muted']};
}}
QProgressBar::chunk {{ background: {c['accent']}; border-radius: 4px; }}

QSplitter::handle {{ background: {c['line_soft']}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{
    background: {c['line']}; border-radius: 5px; min-height: 30px;
}}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: {c['line']}; border-radius: 5px; min-width: 30px; }}
"""


def anwenden(app) -> None:
    """Einmal beim Start aufrufen."""
    app.setStyleSheet(stylesheet())
