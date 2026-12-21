# gui/zeitleiste.py – Der Gantt-Arbeitsplatz: alle Touren über den Tag.
#
# Warum das die fehlende Ansicht war: Eine Tourenliste beantwortet „welche Stopps?“, die
# Karte beantwortet „wo?“ – aber „wer ist wann unterwegs, wer wartet, wo greifen zwei Touren
# ineinander?“ beantwortet nur eine Zeitachse. Genau darum ging es beim Zeitmodell.
#
# Gezeichnet wird mit QGraphicsView (nicht QtCharts: das kennt keinen Gantt-Typ, man müsste
# Balken über gestapelte QBarSeries fälschen; und keine zweite QWebEngine-Insel: eine
# Python↔JS-Brücke für jeden Klick, +200 MB, kein gemeinsamer Undo-Stapel).
#
# SEIT DEM RUNDEN-MODELL (13.07.2026) ist das nicht mehr die Fußnote unter der Liste, sondern
# DER Arbeitsplatz. Eine RUNDE ist ein Lieferzeit-VERSPRECHEN an den Kunden („Ihre erste
# Lieferung ist zwischen 06:30 und 09:15 bei Ihnen“) – und ein Versprechen sieht man nur auf
# einer Zeitachse. Die zentrale Aussage des Modells ist dabei genau die, die man leicht
# übersieht:
#
#   DAS FENSTER ENDET AN DER FRIST, DIE TOUR NICHT. Nach der letzten Lieferung fährt der
#   Wagen LEER heim – und erst wann er im Hof steht, entscheidet, ob er die nächste Runde
#   übernehmen kann. Deshalb ist jeder Tourblock ZWEIGETEILT: kräftig „am Kunden“ bis zur
#   letzten Lieferung, blass „Rückfahrt leer“ danach. Wer nur den Gesamtbalken zeichnet,
#   verbirgt die einzige Zahl, um die verhandelt wird.
#
# Was die Zeitachse zeigt: siehe LEGENDE weiter unten – das ist die EINE Quelle. Jedes
# Element, das hier gezeichnet wird und eine Bedeutung trägt, steht dort mit genau der Marke,
# die auch im Diagramm erscheint (dieselbe Farbe, dieselbe Strichart, dieselbe Schraffur).
#
# Warum das kein Schönheitsthema ist: Der Planer hat gefragt „was sind die DICK ROT
# GESTRICHELTEN? Was sind die DREIECKE? Was sind die in ROUTENFARBE GESTRICHELTEN Balken?“ –
# und er hatte recht. Gezeichnet wurden 21 verschiedene Elemente (vier Formen, drei
# Stricharten, zwei Schraffuren), die Legende zeigte sieben Volltonquadrate, teils in
# FALSCHEN Farben („am Kunden“ grau, gezeichnet in der Routenfarbe). Ein ■ kann keine
# Strichart und keine Schraffur transportieren. Seitdem wird jede Legendenmarke mit demselben
# QPainter GEMALT, der auch das Diagramm malt (_male_marke).
#
# Eine Zeile je FAHRER (nicht je Tour): Fahrer 1 fährt viermal kurz raus, Fahrer 7 einmal
# lang – in der Tourenliste sind das nur „13 Touren“.
import re

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontMetrics, QPainter, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QGraphicsScene, QGraphicsView, QSizePolicy, QToolTip, QVBoxLayout, QWidget,
)

import design

ZEILE_H = 34          # Höhe einer Fahrerzeile (Balken + Luft-Streifen brauchen Platz)
BALKEN_Y = 4          # Oberkante des Tourbalkens in der Zeile
BALKEN_H = 18
# Die LUFT bekommt eine EIGENE Spur unter dem Balken. Als Rahmen ÜBER dem Balken lag sie
# genau auf der „Rückfahrt leer“ (beide beginnen an der letzten Lieferung) – zwei gestrichelte
# Rechtecke übereinander, aus denen niemand mehr etwas ablesen konnte. Als eigener Streifen
# ist sie das, was sie sein soll: eine MENGE, die man über die Fahrer hinweg vergleicht.
LUFT_Y = 24
LUFT_H = 5
NAME_B = 150          # Breite der Namensspalte links
RAND = 10
KOPF_H = 34           # Kopfzeile MIT Runden (Stunden + Rundenmarken); ohne Runden 18

# Höhen der ganzen Leiste (Diagramm + Legende).
#
# MIN_HOEHE ist die HARTE UNTERGRENZE – der Wert, unter den das Widget nicht schrumpfen KANN.
# Er ist bewusst NIEDRIG, und das ist teuer gelernt: Er war 260, und die Zeitachse forderte
# obendrein ihre volle Höhe (bei 12 Fahrern 501 px) als Minimum. In einem 700-px-Fenster passte
# das nicht mehr neben die Tourenliste – Qt verletzte eine der Vorgaben, und die LEGENDE STAND
# QUER ÜBER DER TOURENLISTE. Ein Widget, das mehr FORDERT, als das Fenster hergibt, zerstört
# das Layout um sich herum. Also: wenig fordern, viel wünschen (siehe `sizeHint`), und im
# Zweifel scrollen.
#
# MAX_HOEHE ist der Deckel des WUNSCHES: Bei 15 Fahrern wären es über 600 px – der Gantt
# erdrückte dann die Karte darunter, und die gehört zum selben Arbeitsplatz.
MIN_HOEHE = 160
MAX_HOEHE = 560


# --- DIE LEGENDE: gemalt, nicht behauptet ------------------------------------------------
#
# Jeder Eintrag ist (art, kurz, lang). `art` malt _male_marke – mit demselben Pinsel, demselben
# Stift und derselben Strichart wie das Diagramm. Wer hier etwas ändert, muss es dort ändern
# (und umgekehrt): Eine Legende, die eine andere Farbe zeigt als die Zeichnung, ist schlimmer
# als gar keine – sie wird geglaubt.
#
# Die ROUTENFARBE ist je Tour eine andere. In der Legende steht deshalb eine neutrale
# Beispielfarbe (`accent`) und dabei der Satz „(in der Farbe der Tour)“.
#
# NICHT in der Legende: die Übergabe-Linie (Sync), das Zeitanker-🔒 und der Zeitfenster-Rahmen
# ohne Runden. Die Elemente stehen noch im Code, kommen im Runden-Modell aber nicht vor – eine
# Legende, die Dinge erklärt, die nie auftauchen, verlängert nur die Suche nach dem, was da ist.
MARKE_B = 26          # Breite einer Legendenmarke
MARKE_H = 13          # Höhe – so hoch wie ein Tourbalken im Verhältnis wirkt
MARKE_B_BREIT = 40    # für die Marke „spät heim“: Rahmen UND ⚠ nebeneinander, wie gezeichnet

LEGENDE = [
    ("fenster", "Rundenfenster",
     "Von der Abfahrt der Runde bis zur Zusage beim Kunden.\n"
     "Was rechts aus dem Band herausragt, ist der leere Wagen auf dem Heimweg."),
    # KEINE UHRZEITEN IN DIE LEGENDE.
    #
    # Hier standen „06:30 / 09:30 / 11:45 / 15:00" – als Text, hart. Eingestellt waren zu
    # diesem Zeitpunkt 06:00 / 09:30 / 12:30 / 15:00: DREI der vier Zahlen waren falsch. Die
    # Legende steht neben einem Diagramm, das mit den ECHTEN Zeiten gezeichnet ist; wer sie
    # liest, misst den Plan gegen Uhrzeiten, die es nicht gibt. Kein Absturz, kein roter Test.
    # Jede hart geschriebene Zeit wird beim nächsten Verstellen wieder falsch.
    ("rundenstart", "Rundenstart",
     "Abfahrt der Runde. Die eingestellten Zeiten stehen im Bereich „Zusagen“."),
    ("frist", "Zusage",
     "Bis zu diesem Zeitpunkt hat der Kunde seine Lieferung.\n"
     "Die Zusage gilt beim Kunden, nicht am Depot – der leere Wagen darf danach heimfahren."),
    ("am_kunden", "Beim Kunden (Farbe der Tour)",
     "Der Wagen liefert aus – bis zur letzten Lieferung dieser Tour.\n"
     "Jede Tour hat ihre eigene Farbe; hier steht eine Beispielfarbe."),
    ("heim", "Rückfahrt leer",
     "Nach der letzten Lieferung: der leere Wagen auf dem Heimweg (in der Farbe der Tour,\n"
     "blass und gestrichelt). Er darf über die Zusage hinausragen – sie ist erfüllt.\n"
     "Wann er im Hof steht, entscheidet, ob er die nächste Runde übernehmen kann."),
    # „LUFT" IST IN DER TOURENLISTE EINE ANDERE ZAHL – und die ist die bindende.
    #
    # Dieser Streifen misst vom letzten Kunden bis zur Zusage der Runde. Die Tourenliste zeigt
    # den ENGSTEN Stopp-Puffer (`kennzahlen.tour_spielraum`): Ein mittig eingeschobener Stopp
    # verspätet alle dahinter, deshalb entscheidet der engste, nicht der letzte. Beide Zahlen
    # sind richtig, aber sie beantworten verschiedene Fragen – ein Name für beide hat den
    # Planer schon einmal 2:27 h Platz sehen lassen, wo 0:53 h waren.
    ("luft", "Restzeit bis zur Zusage",
     "Von der letzten Lieferung dieser Tour bis zur Zusage der Runde.\n"
     "Wie viel eine Tour tatsächlich verträgt, steht in der Tourenliste unter „Luft“ –\n"
     "dort zählt der engste Stopp, nicht der letzte."),
    ("warte", "Wartezeit",
     "Der Wagen steht: Er ist da, darf den Kunden aber noch nicht beliefern."),
    ("beladen", "Beladen",
     "Beladezeit zwischen zwei Runden desselben Fahrers – der Wagen steht an der Rampe."),
    ("beladen_knapp", "Beladen zu knapp",
     "Zwischen Heimkehr und nächster Abfahrt ist weniger Zeit als das Beladen braucht:\n"
     "Der Wagen kann nicht rechtzeitig raus."),
    ("leerlauf", "Leerlauf am Depot",
     "Fertig beladen, wartet auf den Rundenstart. Hier ist Luft: Der Wagen könnte früher\n"
     "raus oder eine Zwischenfahrt übernehmen."),
    ("spaet_heim", "spät heim",
     "Ursache: Dieser Wagen ist erst nach dem nächsten Rundenstart wieder im Hof."),
    ("spaet_ab", "… deshalb später los",
     "Wirkung: Er fällt nicht aus – er startet die nächste Runde später und schafft dort\n"
     "weniger. Die Linie misst den Verzug: Rundenstart → tatsächliche Abfahrt.\n"
     "Die Zusagen verschieben sich dadurch nicht."),
    ("gerissen", "Zusage gerissen",
     "Dieser Kunde wurde nach seiner Zusage beliefert – die Zusage ist gebrochen."),
]


def _male_marke(p: QPainter, art: str, b: int, h: int) -> None:
    """Malt EINE Legendenmarke – genau so, wie das Element im Diagramm gezeichnet wird."""
    akz = design.qcolor("accent")            # steht für „die Farbe der Tour“
    c_crit = design.qcolor("crit")
    c_warn = design.qcolor("warn")
    c_faint = design.qcolor("fg_faint")
    mitte = h / 2

    if art == "fenster":                     # Hintergrundband (siehe _zeichne)
        p.fillRect(QRectF(0, 0, b, h), QBrush(design.qcolor("info_soft")))

    elif art == "rundenstart":               # senkrechte Taktlinie, gestrichelt
        p.setPen(QPen(akz, 1, Qt.PenStyle.DashLine))
        p.drawLine(int(b / 2), 0, int(b / 2), h)

    elif art == "frist":                     # senkrechte Fristlinie, gepunktet
        p.setPen(QPen(design.qcolor("info"), 1, Qt.PenStyle.DotLine))
        p.drawLine(int(b / 2), 0, int(b / 2), h)

    elif art == "am_kunden":                 # der kräftige Balken
        p.setPen(QPen(akz.darker(115), 1))
        p.setBrush(QBrush(akz))
        p.drawRect(QRectF(1, 1, b - 2, h - 2))

    elif art == "heim":                      # blass + gestrichelt + niedriger
        blass = QColor(akz)
        blass.setAlpha(70)
        p.setPen(QPen(akz.darker(115), 1, Qt.PenStyle.DashLine))
        p.setBrush(QBrush(blass))
        p.drawRect(QRectF(1, 3, b - 2, h - 6))

    elif art == "luft":                      # eigener Streifen UNTER dem Balken
        p.fillRect(QRectF(1, h - 5, b - 2, 4), QBrush(design.qcolor("ok")))

    elif art == "warte":                     # Schraffur ⧅
        p.setPen(QPen(c_warn, 1))
        p.setBrush(QBrush(c_warn, Qt.BrushStyle.BDiagPattern))
        p.drawRect(QRectF(1, 1, b - 2, h - 2))

    elif art in ("beladen", "beladen_knapp"):    # Schraffur ⧄ (rot = zu knapp)
        farbe = c_crit if art == "beladen_knapp" else c_faint
        p.setPen(QPen(farbe, 1))
        p.setBrush(QBrush(farbe, Qt.BrushStyle.FDiagPattern))
        p.drawRect(QRectF(1, 3, b - 2, h - 6))

    elif art == "leerlauf":                  # dicke graue Punktlinie auf der Balkenmitte
        p.setPen(QPen(c_faint, 3, Qt.PenStyle.DotLine))
        p.drawLine(1, int(mitte), b - 1, int(mitte))

    elif art == "spaet_heim":                # roter 2-px-Rahmen um die Rückfahrt + ⚠
        blass = QColor(akz)
        blass.setAlpha(70)
        p.setPen(QPen(c_crit, 2, Qt.PenStyle.DashLine))
        p.setBrush(QBrush(blass))
        p.drawRect(QRectF(1, 3, b - 16, h - 6))
        f = QFont()
        f.setPointSize(8)
        p.setFont(f)
        p.setPen(QPen(c_crit))
        p.drawText(QRectF(b - 14, 0, 14, h),
                   Qt.AlignmentFlag.AlignCenter, "⚠")

    elif art == "spaet_ab":                  # rote 2-px-Punktlinie auf der Balkenmitte
        p.setPen(QPen(c_crit, 2, Qt.PenStyle.DotLine))
        p.drawLine(0, int(mitte), b, int(mitte))

    elif art == "gerissen":                  # roter Punkt Ø 8 – das gebrochene Versprechen
        p.setPen(QPen(Qt.PenStyle.NoPen))
        p.setBrush(QBrush(c_crit))
        p.drawEllipse(QRectF(b / 2 - 4, mitte - 4, 8, 8))


def _marken_pixmap(art: str) -> QPixmap:
    """Die Marke als Bild – auf der Fläche, auf der sie im Diagramm auch liegt (`surface`).
    Sonst läse sich ein blasser Balken (Alpha 70) vor anderem Grund als eine andere Farbe."""
    b = MARKE_B_BREIT if art == "spaet_heim" else MARKE_B
    pm = QPixmap(b, MARKE_H)
    pm.fill(design.qcolor("surface"))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    _male_marke(p, art, b, MARKE_H)
    p.end()
    return pm


class _Legende(QWidget):
    """Die Legende als FLIESSENDE Reihe gemalter Marken (kein ■, kein Rich-Text).

    Sie bricht selbst um und meldet ihre Höhe über `heightForWidth` – die Zeitleiste rechnet
    damit ihre nötige Gesamthöhe aus. Auf jeder Marke sitzt ein Tooltip mit dem langen Satz:
    Der Planer soll die Frage „was ist das?“ dort stellen können, wo sie entsteht."""

    LUECKE = 5        # zwischen Marke und Text
    ABSTAND_X = 16    # zwischen zwei Einträgen
    ABSTAND_Y = 3     # zwischen zwei Zeilen

    def __init__(self, parent=None):
        super().__init__(parent)
        self._font = QFont()
        self._font.setPointSize(8)
        self._eintraege: list = []
        self.setContentsMargins(NAME_B + RAND, 2, RAND, 4)
        pol = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        pol.setHeightForWidth(True)
        self.setSizePolicy(pol)
        self.setMouseTracking(True)
        self.neu_aufbauen()

    def neu_aufbauen(self) -> None:
        """Marken neu malen (die Farben kommen aus design – bei Hell/Dunkel sind es andere)."""
        self._eintraege = [(_marken_pixmap(art), kurz, lang) for art, kurz, lang in LEGENDE]
        self.updateGeometry()
        self.update()

    # -- Umbruch: EINE Rechnung für Zeichnen, Höhe und Tooltip -------------------------
    def _fluss(self, breite: int):
        """[(x, y, pixmap, kurz, lang)] + Gesamthöhe für diese Breite."""
        m = self.contentsMargins()
        fm = QFontMetrics(self._font)
        zeile_h = max(MARKE_H, fm.height())
        verfuegbar = max(80, breite - m.left() - m.right())
        x = y = 0
        gelegt = []
        for pm, kurz, lang in self._eintraege:
            b = pm.width() + self.LUECKE + fm.horizontalAdvance(kurz)
            if x > 0 and x + b > verfuegbar:      # passt nicht mehr → neue Zeile
                x = 0
                y += zeile_h + self.ABSTAND_Y
            gelegt.append((m.left() + x, m.top() + y, pm, kurz, lang))
            x += b + self.ABSTAND_X
        return gelegt, m.top() + y + zeile_h + m.bottom()

    def _breite(self) -> int:
        return self.width() or 900

    def hasHeightForWidth(self) -> bool:    # noqa: N802 – Qt-Signatur
        return True

    def heightForWidth(self, breite: int) -> int:   # noqa: N802 – Qt-Signatur
        return int(self._fluss(int(breite))[1])

    def sizeHint(self) -> QSize:            # noqa: N802 – Qt-Signatur
        b = self._breite()
        return QSize(b, int(self._fluss(b)[1]))

    def minimumSizeHint(self) -> QSize:     # noqa: N802 – Qt-Signatur
        b = self._breite()
        return QSize(120, int(self._fluss(b)[1]))

    def resizeEvent(self, ereignis):        # noqa: N802 – Qt-Signatur
        super().resizeEvent(ereignis)
        self.updateGeometry()               # der Umbruch ändert die Höhe

    def paintEvent(self, ereignis):         # noqa: N802 – Qt-Signatur
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(self._font)
        fm = QFontMetrics(self._font)
        zeile_h = max(MARKE_H, fm.height())
        for x, y, pm, kurz, _lang in self._fluss(self.width())[0]:
            p.drawPixmap(int(x), int(y + (zeile_h - pm.height()) / 2), pm)
            p.setPen(QPen(design.qcolor("fg_muted")))
            p.drawText(QRectF(x + pm.width() + self.LUECKE, y, 400, zeile_h),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, kurz)
        p.end()

    def event(self, ereignis):
        """Tooltip je Eintrag: der lange Satz zu genau der Marke unter dem Zeiger."""
        if ereignis.type() == QEvent.Type.ToolTip:
            fm = QFontMetrics(self._font)
            zeile_h = max(MARKE_H, fm.height())
            pos = ereignis.pos()
            for x, y, pm, kurz, lang in self._fluss(self.width())[0]:
                b = pm.width() + self.LUECKE + fm.horizontalAdvance(kurz)
                if x <= pos.x() <= x + b and y <= pos.y() <= y + zeile_h:
                    QToolTip.showText(ereignis.globalPos(), f"{kurz}\n{lang}", self)
                    return True
            QToolTip.hideText()
            return True
        return super().event(ereignis)


class Zeitleiste(QWidget):
    """Zeigt alle Touren auf einer gemeinsamen Zeitachse. Klick auf eine Zeile wählt die
    Tour aus – dieselbe Selektion wie in Liste und Karte."""

    tour_gewaehlt = Signal(int)
    # Ein Tourblock wurde auf die Zeile eines anderen Fahrers gezogen: (tour_id, idx, name).
    tour_umgehaengt = Signal(int, int, str)
    # …und warum es nicht ging (Überschneidung) – der Planer soll es erfahren, nicht raten.
    umhaengen_abgelehnt = Signal(int, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.szene = QGraphicsScene(self)
        self.ansicht = QGraphicsView(self.szene)
        self.ansicht.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.ansicht.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.ansicht.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.ansicht.setBackgroundBrush(QBrush(design.qcolor("surface")))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        lay.addWidget(self.ansicht, 1)

        # Die Legende ist hier keine Zierde: Ein zweigeteilter Balken („am Kunden“ /
        # „Rückfahrt leer“), eine Schraffur und drei verschiedene Stricharten sind ohne
        # Erklärung nur Muster – der Planer hat genau danach gefragt.
        self.legende = _Legende()
        lay.addWidget(self.legende, 0)

        self._touren = []
        self._gewaehlt = None
        self._fahrer = None          # {Fahrzeug: Fahrer} → dann wird nach Fahrer gruppiert
        self._runden_starts = []     # senkrechte Linien: 06:30 / 09:30 / 11:45 / 15:00
        self._runden_fristen = []    # Ende der Bänder: bis dahin hat der KUNDE seine Ware
        self._wechsel_sek = 0        # Beladezeit zwischen zwei Runden desselben Fahrers
        self.szene.selectionChanged.connect(self._auswahl_geaendert)

        # Ziehen: Zustand + Mithören am Viewport (der bekommt die Mausereignisse, nicht die
        # QGraphicsView selbst).
        self._zeilen_box = []        # [(y_oben, y_unten, label, touren)] – gefüllt in _zeichne
        self._zieh_tour = None
        self._zieh_start = None
        self._zieh_aktiv = False
        self._geist = []
        self.ansicht.viewport().installEventFilter(self)
        self.ansicht.viewport().setMouseTracking(True)

    # -- Wie hoch muss die Leiste sein? ----------------------------------------------
    #
    # Das musste sie sich selbst beantworten können. Vorher meldete `sizeHint().height()`
    # 89 px, während die Szene 414 px hoch war: `setSceneRect()` löst KEIN `updateGeometry()`
    # aus, das QVBoxLayout behielt seinen zur Bauzeit gecachten Wert – und der Splitter fragte
    # genau diesen. Ergebnis: Bei vielen Fahrern fielen mehrere Fahrerzeilen unter die Kante,
    # und ausgerechnet der Gantt (der Arbeitsplatz, an dem visuell geplant wird) war der
    # gestauchte Streifen.
    def noetige_hoehe(self) -> int:
        """Die Höhe, bei der ALLE Fahrerzeilen sichtbar sind (inkl. Legende und Scrollbalken).

        Das Hauptfenster fragt sie, um den Splitter beim ersten Laden richtig zu setzen.
        Gedeckelt: über MAX_HOEHE scrollt der Gantt, statt die Karte zu erdrücken."""
        zeilen = len(self._zeilen()) if self._touren else 0
        kopf = KOPF_H if self._runden_starts else 18
        szene_h = kopf + zeilen * ZEILE_H + 6            # + Fußrand, wie in setSceneRect
        # Der waagerechte Scrollbalken der Ansicht liegt IN ihr und nimmt sich seine Höhe von
        # der letzten Fahrerzeile, wenn man sie nicht einrechnet.
        rollbalken = max(12, self.ansicht.horizontalScrollBar().sizeHint().height())
        lay = self.layout()
        abstand = lay.spacing() if lay is not None else 0
        legende_h = self.legende.heightForWidth(max(200, self.width() or 900))
        noetig = szene_h + rollbalken + abstand + legende_h
        return int(max(MIN_HOEHE, min(MAX_HOEHE, noetig)))

    def _melde_hoehe(self) -> None:
        """Die nötige Höhe an das Layout durchreichen – sonst erfährt es sie NIE.

        WICHTIG – MINDESTHÖHE ≠ WUNSCHHÖHE:

        Hier stand einmal `setMinimumHeight(noetige_hoehe())`, also bei 12 Fahrern **501 px als
        MINDESTHÖHE**. Das war zu viel verlangt: Der Splitter der Planung ist rund 790 px hoch,
        und die Ansicht darunter (Tourenliste + Karte) braucht selbst gut 330. Zusammen 830 –
        das passt nicht. Qt verletzt dann eine der beiden Vorgaben, und die Zeitleiste ragte mit
        ihren letzten 40 px ÜBER die Reiter darunter: Die Legende stand quer über der
        Tourenliste. (Vom Nutzer gemeldet, 14.07.2026.)

        Die Zeitachse WÜNSCHT sich ihre Höhe (`sizeHint`, gesetzt über `updateGeometry`), aber
        sie FORDERT nur MIN_HOEHE. Ist im Fenster kein Platz, schrumpft sie und scrollt – das
        ist unangenehm, aber ehrlich. Ein Widget, das mehr fordert, als das Fenster hergibt,
        zerstört das Layout um sich herum.
        """
        # PFLICHT-GUARD gegen die Endlosschleife: setMinimumHeight → Layout → resizeEvent →
        # _zeichne → hierher zurück.
        if self.minimumHeight() != MIN_HOEHE:
            self.setMinimumHeight(MIN_HOEHE)
        self.ansicht.updateGeometry()
        lay = self.layout()
        if lay is not None:
            lay.invalidate()
        self.updateGeometry()

    def sizeHint(self) -> QSize:            # noqa: N802 – Qt-Signatur
        """Die Höhe, die sie sich WÜNSCHT (nicht die, die sie fordert – siehe _melde_hoehe)."""
        return QSize(super().sizeHint().width(), self.noetige_hoehe())

    # -- Zeichnen -----------------------------------------------------------
    def setze_loesung(self, sol: dict, gewaehlt=None, fahrer: dict | None = None,
                      fristen: list | None = None) -> None:
        """`fahrer` = {Fahrzeugname: Fahrername}. Ist es gesetzt, wird nach FAHRER gruppiert:
        eine Zeile je Mensch, seine Touren nebeneinander auf der Zeitachse. Das ist die
        Ansicht, die die Frage „geht sein Tag auf?“ beantwortet – eine Zeile je Tour
        beantwortet sie nicht, weil sie den Fahrer gar nicht kennt.

        `fristen` = Rundenfristen (Sekunden), falls die Lösung sie nicht mitbringt. Sie stehen
        normalerweise in `meta.runden_fristen_sek`; eine ältere `tours.json` (vor dem
        Runden-Umbau) kennt sie nicht, und dann reicht der Aufrufer die Werte aus der
        Konfiguration nach. Ohne Fristen entfallen Bänder und Luft-Anzeige – lieber nichts
        zeichnen als ein erfundenes Fenster.

        Im RUNDEN-MODELL ist das die Ansicht, in der das Modell überhaupt erst sichtbar wird:
        vier Bänder (die Lieferzeit-Versprechen), und darin eine Zeile je Mensch – der eine
        fährt viermal kurz raus, der andere einmal lang."""
        self._touren = (sol or {}).get("touren", []) or []
        self._gewaehlt = gewaehlt
        self._fahrer = fahrer or None
        meta = (sol or {}).get("meta") or {}
        self._runden_starts = [int(s) for s in (meta.get("runden_starts_sek") or [])]
        self._runden_fristen = [int(s) for s in
                                (meta.get("runden_fristen_sek") or fristen or [])]
        self._wechsel_sek = int(meta.get("wechselzeit_sek") or 0)
        self._zeichne()

    def _zeilen(self) -> list:
        """[(Beschriftung, [Touren])] – nach Fahrer gruppiert oder eine Zeile je Tour."""
        if not self._fahrer:
            return [(f"Tour {t.get('tour_id')}"
                     + (f" · R{int(t['runde'])}" if t.get("runde") else "")
                     + f" · {t.get('vehicle_name', '')}", [t])
                    for t in self._touren]

        gruppen: dict = {}
        for t in self._touren:
            name = (self._fahrer.get(t.get("vehicle_name", "")) or "").strip()
            gruppen.setdefault(name or "— kein Fahrer —", []).append(t)

        def sortier(eintrag):
            """NATÜRLICH sortieren, nicht alphabetisch.

            Ein reiner Textvergleich stellt „Fahrer 10" vor „Fahrer 2" – die Liste las sich
            Fahrer 1, 10, 11, 12, 2, 3 … Bei zwölf Fahrern sucht man seinen Mann dann in einer
            Reihenfolge, die keiner Logik folgt. Deshalb werden Zahlen im Namen als ZAHLEN
            verglichen (und alles andere weiter als Text – „Horst" und „Fahrer 3" müssen
            nebeneinander bestehen können).
            """
            name = eintrag[0]
            teile = [int(s) if s.isdigit() else s.casefold()
                     for s in re.split(r"(\d+)", name) if s != ""]
            # Tupel mit gemischten Typen sind nicht vergleichbar → je Teil (ist_zahl, wert).
            schluessel = tuple((0, t, "") if isinstance(t, int) else (1, 0, t) for t in teile)
            return (name == "— kein Fahrer —", schluessel)

        zeilen = []
        for name, touren in sorted(gruppen.items(), key=sortier):
            # Nach RUNDE, dann nach Startzeit: Die Reihenfolge auf der Achse ist dieselbe,
            # aber die Runde ist die Aussage.
            touren = sorted(touren, key=lambda t: (int(t.get("runde") or 0),
                                                   (t.get("stopps") or [{}])[0]
                                                   .get("ankunft_sek") or 0))
            # „Fahrer 1 · 4×“ statt „Fahrer 1 (4)“: Die Zahl ist die Antwort auf „wie oft
            # fährt der Mann heute raus?“ – die Frage, um die es im Runden-Modell geht.
            zeilen.append((f"{name} · {len(touren)}×", touren))
        return zeilen

    def waehle(self, tour_id) -> None:
        self._gewaehlt = tour_id
        self._zeichne()

    # -- Die Zahlen einer Tour: EINE Quelle, damit Balken und Tooltip nie auseinanderlaufen --
    @staticmethod
    def _start(t):
        """Abfahrt am Depot. `tour.start_sek` ist die Wahrheit; der erste Stopp ist der
        Notnagel für eine alte tours.json."""
        v = t.get("start_sek")
        return int(v) if v is not None else ((t.get("stopps") or [{}])[0].get("ankunft_sek") or 0)

    @staticmethod
    def _ende(t):
        """Rückkehr im Hof – NICHT die letzte Lieferung. Der Unterschied ist der Kern."""
        v = t.get("ende_sek")
        return int(v) if v is not None else ((t.get("stopps") or [{}])[-1].get("ankunft_sek") or 0)

    @staticmethod
    def _letzte_lieferung(t):
        """Wann der letzte KUNDE dieser Tour seine Ware hat. Das ist die Zahl, gegen die die
        Frist läuft – alles danach ist Rückfahrt mit leerem Wagen."""
        for s in reversed(t.get("stopps") or []):
            if s.get("stop_typ") not in ("depot", None) and s.get("ankunft_sek") is not None:
                return int(s["ankunft_sek"])
        return None

    def _frist(self, runde) -> int | None:
        """Die Zusage am Kunden für diese Runde (Ende des Bands)."""
        r = int(runde or 0)
        if 1 <= r <= len(self._runden_fristen):
            return self._runden_fristen[r - 1]
        return None

    def _rundenstart(self, runde) -> int | None:
        r = int(runde or 0)
        if 1 <= r <= len(self._runden_starts):
            return self._runden_starts[r - 1]
        return None

    def _zeitspanne(self):
        """Achse: volle Stunden um die tatsächlichen Touren herum (nicht stur 6–18 Uhr –
        eine Tour mit Anker 'Rückkehr 20:00' muss sichtbar bleiben)."""
        zeiten = []
        for t in self._touren:
            if not (t.get("stopps") or []):
                continue
            zeiten.append(self._start(t))
            zeiten.append(self._ende(t))
            for s in t["stopps"]:
                for feld in ("zf_von_sek", "zf_bis_sek", "fix_ankunft_sek"):
                    if s.get(feld) is not None:
                        zeiten.append(s[feld])
        # Rundenstarts UND Fristen gehören auf die Achse, auch wenn (theoretisch) keine Tour
        # dort liegt – ein Fenster ohne Tour ist eine Aussage, kein Grund, es zu verstecken.
        zeiten.extend(self._runden_starts)
        zeiten.extend(self._runden_fristen)
        if not zeiten:
            return 6 * 3600, 18 * 3600
        von = (min(zeiten) // 3600) * 3600
        bis = -(-max(zeiten) // 3600) * 3600      # aufrunden auf volle Stunde
        if bis - von < 3600:
            bis = von + 3600
        return von, bis

    def _zeichne(self) -> None:
        self.szene.clear()
        if not self._touren:
            self._melde_hoehe()
            return

        c_line = design.qcolor("line_soft")
        c_text = design.qcolor("fg_muted")
        c_warn = design.qcolor("warn")
        c_crit = design.qcolor("crit")
        c_info = design.qcolor("info")

        von, bis = self._zeitspanne()
        spanne = max(1, bis - von)
        breite = max(560, self.ansicht.viewport().width() - NAME_B - 2 * RAND)
        zeilen = self._zeilen()
        hoehe = len(zeilen) * ZEILE_H

        def x(sek) -> float:
            return NAME_B + RAND + (float(sek) - von) / spanne * breite

        # --- Stundenraster + Beschriftung ---
        # Mit Runden braucht der Kopf zwei Zeilen: oben die Stunden, darunter die Rundenfenster.
        # Übereinander gesetzt überschrieben sich „09“ und „R2 09:30“ genau dort, wo es
        # interessant wird.
        kopf = KOPF_H if self._runden_starts else 18
        klein = QFont()
        klein.setPointSize(8)

        # --- Die RUNDENFENSTER als Hintergrundbänder: Rundenstart → Frist ---------------
        # Das Band IST das Versprechen an den Kunden. Alles, was rechts aus ihm herausragt,
        # ist der leere Wagen auf dem Heimweg – und genau darüber wird verhandelt.
        c_akz = design.qcolor("accent")
        c_info_soft = design.qcolor("info_soft")
        for i, start in enumerate(self._runden_starts, start=1):
            frist = self._frist(i)
            px = x(start)
            if frist is not None and frist > start:
                band = self.szene.addRect(
                    QRectF(px, kopf, max(2.0, x(frist) - px), hoehe),
                    QPen(Qt.PenStyle.NoPen), QBrush(c_info_soft))
                band.setZValue(-3)
                band.setToolTip(
                    f"Runde {i}: Abfahrt {_hhmm(start)}, der Kunde hat seine Ware "
                    f"spätestens {_hhmm(frist)}.\nDas Band endet an der Zusage – die Tour darf "
                    f"danach noch leer heimfahren.")
                # Die Frist ist eine harte Kante, kein Verlauf: eine Linie an ihr Ende.
                self.szene.addLine(x(frist), kopf, x(frist), kopf + hoehe,
                                   QPen(design.qcolor("info"), 1, Qt.PenStyle.DotLine))

        stunde = von
        while stunde <= bis:
            px = x(stunde)
            self.szene.addLine(px, kopf, px, kopf + hoehe, QPen(c_line, 1))
            beschriftung = self.szene.addSimpleText(f"{(stunde // 3600) % 24:02d}", klein)
            beschriftung.setBrush(QBrush(c_text))
            beschriftung.setPos(px + 2, 1)
            stunde += 3600

        # --- Die Rundenstarts: die Taktlinien des ganzen Tages ---
        # Sie sind der Grund, warum die Touren so aussehen, wie sie aussehen. Ohne sie sieht
        # man nur Balken; mit ihnen sieht man, dass jeder Balken an einer Linie beginnt.
        for i, start in enumerate(self._runden_starts, start=1):
            if not (von <= start <= bis):
                continue
            px = x(start)
            stift = QPen(c_akz, 1, Qt.PenStyle.DashLine)
            self.szene.addLine(px, kopf - 15, px, kopf + hoehe, stift)
            frist = self._frist(i)
            marke = self.szene.addSimpleText(
                f"R{i} {_hhmm(start)}" + (f"–{_hhmm(frist)}" if frist else ""), klein)
            marke.setBrush(QBrush(c_akz))
            marke.setPos(px + 2, kopf - 16)
            marke.setToolTip(
                f"Runde {i} fährt um {_hhmm(start)} los"
                + (f", Zusage am Kunden: bis {_hhmm(frist)}." if frist else ".")
                + "\nWer sie übernimmt, muss "
                + (f"{self._wechsel_sek // 60} min vorher zurück sein (Beladezeit)."
                   if self._wechsel_sek else "vorher zurück sein."))

        # --- eine Zeile je Tour ODER je Fahrer (dann mehrere Balken nebeneinander) ---
        # Wo liegt welche Fahrerzeile? Das braucht das Ziehen (siehe _ziel_zeile): Ein
        # Tourblock, den man auf eine andere Zeile fallen lässt, wechselt den Fahrer.
        self._zeilen_box = []
        for i, (beschriftung_zeile, touren_der_zeile) in enumerate(zeilen):
            y = kopf + i * ZEILE_H
            self._zeilen_box.append((y, y + ZEILE_H, beschriftung_zeile, touren_der_zeile))

            if any(t.get("tour_id") == self._gewaehlt for t in touren_der_zeile):
                markierung = self.szene.addRect(
                    QRectF(0, y, NAME_B + RAND * 2 + breite, ZEILE_H),
                    QPen(Qt.PenStyle.NoPen), QBrush(design.qcolor("accent_soft")))
                markierung.setZValue(-1)
            self.szene.addLine(0, y + ZEILE_H, NAME_B + RAND * 2 + breite, y + ZEILE_H,
                               QPen(c_line, 1)).setZValue(-2)

            name = self.szene.addSimpleText(beschriftung_zeile[:24], klein)
            name.setBrush(QBrush(design.qcolor("fg")))
            name.setPos(6, y + (ZEILE_H - 11) / 2)

            for t in touren_der_zeile:
                self._zeichne_tour(t, y, x, klein, c_warn, c_crit, c_info, von)

            # Zwischen zwei Touren desselben Fahrers liegen ZWEI verschiedene Dinge, und sie
            # dürfen nicht als eine Lücke erscheinen: erst die BELADEZEIT (der Wagen steht an
            # der Rampe – diese Minuten entscheiden, ob er die nächste Runde erreicht), danach
            # der LEERLAUF (er ist fertig beladen und wartet auf den Rundenstart). Das eine
            # ist Arbeit, das andere ist Luft – und Luft ist das, wonach Tom sucht.
            if self._fahrer:
                for vorher, nachher in zip(touren_der_zeile, touren_der_zeile[1:]):
                    rueck, ab = self._ende(vorher), self._start(nachher)
                    if ab <= rueck:
                        continue
                    laden_bis = min(ab, rueck + self._wechsel_sek)
                    if self._wechsel_sek:
                        knapp = (ab - rueck) < self._wechsel_sek
                        farbe = c_crit if knapp else design.qcolor("fg_faint")
                        laden = self.szene.addRect(
                            QRectF(x(rueck), y + BALKEN_Y + 3,
                                   max(2.0, x(rueck + self._wechsel_sek) - x(rueck)),
                                   BALKEN_H - 6),
                            QPen(farbe, 1), QBrush(farbe, Qt.BrushStyle.FDiagPattern))
                        laden.setToolTip(
                            f"{self._wechsel_sek // 60} min beladen "
                            f"({_hhmm(rueck)} zurück → {_hhmm(ab)} wieder los)"
                            + ("  ⚠ zu knapp – der Wagen kann nicht rechtzeitig raus."
                               if knapp else ""))
                        laden.setZValue(2)

                    if ab - laden_bis >= 60:
                        leer = self.szene.addLine(
                            x(laden_bis), y + BALKEN_Y + BALKEN_H / 2, x(ab), y + BALKEN_Y + BALKEN_H / 2,
                            QPen(design.qcolor("fg_faint"), 3, Qt.PenStyle.DotLine))
                        leer.setToolTip(
                            f"Leerlauf: {(ab - laden_bis) // 60} min beladen am Depot "
                            f"({_hhmm(laden_bis)}–{_hhmm(ab)}).\nHier ist Luft – der Wagen "
                            f"könnte früher raus oder eine Zwischenfahrt übernehmen.")
                        leer.setZValue(0.5)

        self.szene.setSceneRect(0, 0, NAME_B + RAND * 2 + breite, kopf + hoehe + 6)
        # …und JETZT dem Layout sagen, wie hoch das Ganze sein muss. setSceneRect allein sagt
        # es ihm nicht (siehe noetige_hoehe).
        self._melde_hoehe()

    def _tooltip(self, t) -> str:
        """Was Tom wissen will, wenn er auf einen Block zeigt: wer, welche Runde, wann los,
        wann die letzte Lieferung raus war, wann er im Hof steht – und wie viel Luft bleibt."""
        stopps = t.get("stopps") or []
        start, ende = self._start(t), self._ende(t)
        letzte = self._letzte_lieferung(t)
        runde = int(t.get("runde") or 0)
        frist = self._frist(runde)
        kunden = len([s for s in stopps if s.get("stop_typ") == "kunde"])
        km = (t.get("distanz_m") or 0) / 1000.0

        zeilen = [
            f"Tour {t.get('tour_id')} · {t.get('vehicle_name', '')}"
            + (f" · {t['fahrer']}" if t.get("fahrer") else ""),
            (f"Runde {runde}" + (f" · Zusage am Kunden bis {_hhmm(frist)}" if frist else ""))
            if runde else "Ohne Runde",
            f"los {_hhmm(start)}"
            + (f" · letzte Lieferung {_hhmm(letzte)}" if letzte is not None else "")
            + f" · heim {_hhmm(ende)}",
            f"{kunden} Belieferungen · {km:.1f} km",
        ]
        if letzte is not None and frist is not None:
            if frist >= letzte:
                zeilen.append(f"↳ Luft im Fenster: {(frist - letzte) // 60} min "
                              f"(Platz für außerplanmäßige Kunden)")
            else:
                zeilen.append(f"⚠ {(letzte - frist) // 60} min nach der Zusage – die Zusage "
                              f"an den Kunden ist gerissen.")
        if ende > (letzte if letzte is not None else start):
            zeilen.append(f"↳ Rückfahrt leer: "
                          f"{(ende - (letzte if letzte is not None else start)) // 60} min")
        if t.get("spaet_heim"):
            zeilen.append("⚠ Spät heim – dieser Fahrer startet die nächste Runde später.")
        return "\n".join(zeilen)

    def _zeichne_tour(self, t, y, x, klein, c_warn, c_crit, c_info, von) -> None:
        """Eine Tour als ZWEIGETEILTER Balken in der Zeile y.

        Links kräftig: „am Kunden“, bis die letzte Lieferung raus ist – das ist die Zeit, die
        das Versprechen einlöst. Rechts blass: der leere Wagen auf dem Heimweg. Nur der linke
        Teil muss ins Rundenfenster passen, der rechte darf darüber hinausragen – und genau
        dieser Überhang ist die Zahl, um die es im Modell geht (Modus „rueckkehr“ verbietet ihn
        und kostet zwei Fahrer mehr; „weich“ erlaubt ihn)."""
        stopps = t.get("stopps") or []
        if not stopps:
            return
        tid = t.get("tour_id")
        runde = int(t.get("runde") or 0)
        farbe = QColor(t.get("farbe") or design.f("accent"))
        start = self._start(t)
        ende = self._ende(t)
        letzte = self._letzte_lieferung(t)
        frist = self._frist(runde)
        oben = y + BALKEN_Y
        mitte = oben + BALKEN_H / 2
        tipp = self._tooltip(t)

        # Grenze zwischen „am Kunden“ und „Rückfahrt leer“. Ohne Kundenstopp (theoretisch)
        # bleibt es ein einteiliger Balken – nichts erfinden.
        grenze = letzte if (letzte is not None and start <= letzte <= ende) else ende

        def klickbar(item):
            item.setData(0, tid)
            item.setFlag(item.GraphicsItemFlag.ItemIsSelectable, True)
            item.setToolTip(tipp)
            return item

        # --- RESTZEIT nach der letzten Lieferung bis zur Zusage -------------------------
        # Tom: „es gibt ja auch außerplanmäßige Kunden, die hier und da mit rein geschoben
        # werden müssen.“ Genau dieser Platz ist gemeint – er steht sonst nirgends. Als
        # gefüllter Streifen in eigener Spur (die LÄNGE ist die Aussage), von der letzten
        # Lieferung bis zur Zusage der Runde. Eine sichtbare, konsistente Grenze: das Ende des
        # Rundenbands.
        if letzte is not None and frist is not None and frist > letzte:
            c_ok = design.qcolor("ok")
            luft = self.szene.addRect(
                QRectF(x(letzte), y + LUFT_Y, max(2.0, x(frist) - x(letzte)), LUFT_H),
                QPen(Qt.PenStyle.NoPen), QBrush(c_ok))
            luft.setToolTip(
                f"Tour {tid}: {(frist - letzte) // 60} min Restzeit im Lieferfenster "
                f"({_hhmm(letzte)} → Zusage {_hhmm(frist)}).\n"
                f"Wie viel die Tour insgesamt verträgt, steht in der Tourenliste unter "
                f"„Luft“ – dort zählt der engste Stopp.")
            luft.setZValue(0.6)

        # --- „am Kunden“ ---------------------------------------------------------------
        balken = klickbar(self.szene.addRect(
            QRectF(x(start), oben, max(2.0, x(grenze) - x(start)), BALKEN_H),
            QPen(farbe.darker(115), 1), QBrush(farbe)))
        balken.setZValue(1)

        # --- „Rückfahrt leer“ ----------------------------------------------------------
        if ende > grenze:
            blass = QColor(farbe)
            blass.setAlpha(70)
            rand = c_crit if t.get("spaet_heim") else farbe.darker(115)
            heim = klickbar(self.szene.addRect(
                QRectF(x(grenze), oben + 3, max(2.0, x(ende) - x(grenze)), BALKEN_H - 6),
                QPen(rand, 2 if t.get("spaet_heim") else 1, Qt.PenStyle.DashLine),
                QBrush(blass)))
            heim.setZValue(1)

        # --- SPÄT HEIM: der Grund, warum die nächste Runde dieses Fahrers später beginnt --
        if t.get("spaet_heim"):
            marke = self.szene.addSimpleText("⚠", klein)
            marke.setBrush(QBrush(c_crit))
            marke.setPos(x(ende) + 2, y + BALKEN_Y + 2)
            marke.setToolTip(
                f"Tour {tid} kommt erst {_hhmm(ende)} heim – zu spät für den regulären Start "
                f"der nächsten Runde.\nDer Fahrer fällt nicht aus: Er startet später und "
                f"schafft dort weniger. Die Zusagen verschieben sich nicht.")
            marke.setZValue(4)

        # --- Verspäteter Start: die Lücke zwischen Rundenstart und tatsächlicher Abfahrt --
        # Der Satz „wer spät heimkommt, fährt später los“ ist erst dann bewiesen, wenn man
        # diese Lücke SIEHT. Ohne sie sähe der Block einfach nur nach hinten verschoben aus.
        rstart = self._rundenstart(runde)
        if rstart is not None and start - rstart >= 300:
            spaet = self.szene.addLine(x(rstart), mitte, x(start), mitte,
                                       QPen(c_crit, 2, Qt.PenStyle.DotLine))
            spaet.setToolTip(
                f"Tour {tid} startet {(start - rstart) // 60} min nach dem Rundenstart "
                f"({_hhmm(rstart)} → {_hhmm(start)}) – der Wagen war noch nicht zurück.")
            spaet.setZValue(0.7)

        # Tournummer IN den Balken – bei mehreren Touren je Zeile ist sonst nicht zu
        # erkennen, welcher Balken welche Tour ist.
        if x(grenze) - x(start) > 22:
            nr = self.szene.addSimpleText(f"{tid}", klein)
            nr.setBrush(QBrush(QColor("#ffffff") if farbe.lightness() < 150
                               else QColor("#1b2331")))
            nr.setPos(x(start) + 4, y + BALKEN_Y + 3)
            nr.setZValue(3)

        # Wartezeiten, Zeitfenster, Übergaben
        for s in stopps:
            an = s.get("ankunft_sek")
            if an is None:
                continue

            # Wartezeit: Ankunft vor der frühesten erlaubten Zeit ⇒ das Fahrzeug steht.
            untergrenzen = [g for g in (s.get("ankunft_fix_sek"), s.get("fix_ankunft_sek"),
                                        s.get("zf_von_sek")) if g is not None]
            if untergrenzen and max(untergrenzen) > an:
                warte_bis = max(untergrenzen)
                w = self.szene.addRect(
                    QRectF(x(an), oben, max(2.0, x(warte_bis) - x(an)), BALKEN_H),
                    QPen(c_warn, 1), QBrush(c_warn, Qt.BrushStyle.BDiagPattern))
                w.setToolTip(f"{s.get('name', '')}: wartet "
                             f"{(warte_bis - an) // 60} min (darf erst ab "
                             f"{_hhmm(warte_bis)} beliefert werden)")
                w.setZValue(1.5)

            # Zeitfenster als Rahmen – nur OHNE Runden. Im Runden-Modell trägt JEDER
            # Kundenstopp das Fenster seiner Runde: 24 deckungsgleiche rote Rahmen je Balken,
            # die genau das übermalen, was die Hintergrundbänder schon sagen.
            if s.get("zf_bis_sek") is not None and not self._runden_starts:
                zf_von = s.get("zf_von_sek") if s.get("zf_von_sek") is not None else von
                r = self.szene.addRect(
                    QRectF(x(zf_von), y + 2, max(2.0, x(s["zf_bis_sek"]) - x(zf_von)),
                           ZEILE_H - 4),
                    QPen(c_crit, 1, Qt.PenStyle.DashLine), QBrush(Qt.BrushStyle.NoBrush))
                r.setToolTip(f"{s.get('name', '')}: Zeitfenster "
                             f"{_hhmm(zf_von)}–{_hhmm(s['zf_bis_sek'])}")
                r.setZValue(2.5)

            # Gerissenes Fenster – IMMER: das ist ein gebrochenes Versprechen, kein Detail.
            if s.get("zf_bis_sek") is not None and an > s["zf_bis_sek"]:
                marke = self.szene.addEllipse(
                    QRectF(x(an) - 4, mitte - 4, 8, 8),
                    QPen(Qt.PenStyle.NoPen), QBrush(c_crit))
                marke.setToolTip(
                    f"{s.get('name', '')}: {(an - s['zf_bis_sek']) // 60} min zu spät "
                    f"(zugesagt bis {_hhmm(s['zf_bis_sek'])}, geliefert {_hhmm(an)})")
                marke.setZValue(3.5)

            # Übergabe
            if s.get("stop_typ") in ("sync_abgabe", "sync_annahme"):
                linie = self.szene.addLine(x(an), oben, x(an), oben + BALKEN_H,
                                           QPen(c_info, 2))
                linie.setToolTip(f"Übergabe: {s.get('name', '')} um {_hhmm(an)}")
                linie.setZValue(3.5)

        # Der Zeitanker: das Schloss sitzt an der Zeit, die der Mensch gesetzt hat.
        anker = t.get("anker") or {}
        if anker.get("typ") in ("abfahrt", "rueckkehr") \
                and (anker.get("quelle") or "standard") != "standard":
            pos = ende if anker["typ"] == "rueckkehr" else start
            schloss = self.szene.addSimpleText("🔒", klein)
            schloss.setPos(x(pos) - 6, y + 1)
            schloss.setToolTip(
                f"Fixiert: {'Rückkehr' if anker['typ'] == 'rueckkehr' else 'Abfahrt'} "
                f"{_hhmm(anker.get('zeit_sek'))}")
            schloss.setZValue(4)

    # -- Ziehen: einen Tourblock auf eine andere Fahrerzeile legen -------------------------
    #
    # Tom plant visuell mit dem Gantt („ich arbeite für die Planungen sehr stark visuell
    # mit den Gantt-Diagrammen"). Sein Satz „Fahrer 7 könnte die Runde 4 von Fahrer 2 machen"
    # IST diese Geste: Block greifen, eine Zeile tiefer loslassen. Bis hierher war der Gantt
    # ein reines Anzeige-Widget – kein setAcceptDrops, kein ItemIsMovable, nirgends.
    #
    # Umgesetzt ohne Qt-Drag&Drop-Apparat: ein Geist-Rechteck, das am Mauszeiger hängt, und
    # eine hervorgehobene Zielzeile. Das reicht, ist auf einem QGraphicsView robust und
    # überlebt das Neuzeichnen.

    def _ziel_zeile(self, szenen_y):
        """Welche Zeile liegt unter diesem y? → (label, touren) oder None."""
        for oben, unten, label, touren in getattr(self, "_zeilen_box", []):
            if oben <= szenen_y < unten:
                return label, touren
        return None

    def _tour_unter(self, szenen_pos):
        """Die Tour-ID des Balkens unter dem Mauszeiger (oder None)."""
        for item in self.szene.items(szenen_pos):
            tid = item.data(0)
            if tid is not None:
                return int(tid)
        return None

    def eventFilter(self, obj, ereignis):   # noqa: N802 – Qt-Signatur
        if obj is not self.ansicht.viewport() or not self._fahrer:
            return super().eventFilter(obj, ereignis)
        typ = ereignis.type()

        if typ == QEvent.Type.MouseButtonPress and ereignis.button() == Qt.MouseButton.LeftButton:
            pos = self.ansicht.mapToScene(ereignis.position().toPoint())
            tid = self._tour_unter(pos)
            if tid is not None:
                self._zieh_tour = tid
                self._zieh_start = pos
                self._zieh_aktiv = False
            return False        # den Klick NICHT schlucken – die Auswahl soll weiter gehen

        if typ == QEvent.Type.MouseMove and getattr(self, "_zieh_tour", None) is not None:
            pos = self.ansicht.mapToScene(ereignis.position().toPoint())
            if not self._zieh_aktiv:
                if abs(pos.y() - self._zieh_start.y()) < 6:
                    return False        # noch kein Ziehen, nur ein wackliger Klick
                self._zieh_aktiv = True
                self.ansicht.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            self._zeichne_geist(pos)
            return True

        if typ == QEvent.Type.MouseButtonRelease and getattr(self, "_zieh_tour", None) is not None:
            tid, aktiv = self._zieh_tour, self._zieh_aktiv
            pos = self.ansicht.mapToScene(ereignis.position().toPoint())
            self._zieh_tour = None
            self._zieh_aktiv = False
            self.ansicht.viewport().unsetCursor()
            self._raeume_geist()
            if aktiv:
                self._lasse_fallen(tid, pos)
                return True
            return False
        return super().eventFilter(obj, ereignis)

    def _zeichne_geist(self, pos) -> None:
        """Zielzeile hervorheben und den gezogenen Block als Umriss zeigen."""
        self._raeume_geist()
        ziel = self._ziel_zeile(pos.y())
        if ziel is None:
            return
        label, touren = ziel
        quelle = next((t for t in self._touren if t.get("tour_id") == self._zieh_tour), None)
        if quelle is None:
            return
        oben = next(o for o, u, lbl, _t in self._zeilen_box if lbl == label)

        # Verboten? Dann rot statt grün – der Planer sieht es, BEVOR er loslässt.
        moeglich = self._darf_fallen(quelle, touren)
        c = design.qcolor("ok" if moeglich else "crit")
        c.setAlpha(60)
        self._geist = [self.szene.addRect(
            QRectF(0, oben, NAME_B + RAND * 2 + max(560, self.ansicht.viewport().width()
                                                    - NAME_B - 2 * RAND), ZEILE_H),
            QPen(design.qcolor("ok" if moeglich else "crit"), 1, Qt.PenStyle.DashLine),
            QBrush(c))]
        self._geist[0].setZValue(5)

    def _darf_fallen(self, quelle, ziel_touren) -> bool:
        """Überschneidet sich die gezogene Tour mit einer, die der Zielfahrer schon fährt?
        Dieselbe Frage wie editor._pruefe_fahrer_kann_tour – hier nur, um den Umriss zu färben.
        Die verbindliche Prüfung macht der Editor."""
        von, bis = self._start(quelle), self._ende(quelle)
        for t in ziel_touren:
            if t.get("tour_id") == quelle.get("tour_id"):
                continue
            if von < self._ende(t) and self._start(t) < bis:
                return False
        return True

    def _raeume_geist(self) -> None:
        for item in getattr(self, "_geist", []):
            if item.scene() is self.szene:
                self.szene.removeItem(item)
        self._geist = []

    def _lasse_fallen(self, tid, pos) -> None:
        ziel = self._ziel_zeile(pos.y())
        if ziel is None:
            return
        _label, ziel_touren = ziel
        quelle = next((t for t in self._touren if t.get("tour_id") == tid), None)
        if quelle is None:
            return
        # Auf die eigene Zeile fallen gelassen: nichts tun (kein leerer Undo-Eintrag).
        if any(t.get("tour_id") == tid for t in ziel_touren):
            return
        ziel_idx = next((t.get("fahrer_idx") for t in ziel_touren
                         if t.get("fahrer_idx") is not None), None)
        # Der Name muss der sein, der in der ZEILE STEHT – und der kommt aus derselben Quelle
        # wie die Beschriftung (self._fahrer, also daten/fahrzeuge.csv, die die Lösung
        # überschreibt). Nähme man hier tour["fahrer"], könnte man einem Fahrer eine Tour
        # zuweisen und ihm dabei einen Namen geben, den der Planer nie gesehen hat: Die Zeile
        # sagte „Fahrer 4", die Tour hieße danach „Fahrer 3". (Gemessen im Test.)
        ziel_name = next(
            ((self._fahrer.get(t.get("vehicle_name", "")) or t.get("fahrer") or "").strip()
             for t in ziel_touren
             if (self._fahrer.get(t.get("vehicle_name", "")) or t.get("fahrer"))), None)
        if ziel_idx is None or not ziel_name:
            return
        if not self._darf_fallen(quelle, ziel_touren):
            self.umhaengen_abgelehnt.emit(
                int(tid), f"{ziel_name} fährt zu dieser Zeit schon eine andere Tour – "
                          f"er kann nicht an zwei Orten gleichzeitig sein.")
            return
        # NICHT synchron: Der Empfänger hängt die Tour um und zeichnet den Gantt neu
        # (szene.clear()) – mitten in unserer Maus-Behandlung. Genau daran ist die Auswahl
        # schon einmal mit einem Speicherzugriffsfehler gestorben (siehe _auswahl_geaendert).
        QTimer.singleShot(0, lambda t=int(tid), i=int(ziel_idx), n=str(ziel_name):
                          self.tour_umgehaengt.emit(t, i, n))

    def _auswahl_geaendert(self) -> None:
        """Ein Klick auf einen Balken meldet die Tour – aber NICHT synchron.

        Der Empfänger (app_gui) markiert die Tour in der Liste, das ruft `waehle()` zurück, und
        `waehle()` zeichnet die Szene neu – `szene.clear()` löscht dabei genau das Item, dessen
        `selectionChanged` Qt gerade noch abarbeitet. Ergebnis: Speicherzugriffsfehler
        (reproduziert, sobald der Klick die Tour tatsächlich FINDET – vorher suchte app_gui nur
        die obersten Baumknoten und fand beim Gruppieren nach Fahrer nie eine, wodurch der
        Absturz jahrelang hinter einem zweiten Fehler versteckt lag). Der Umweg über die
        Ereignisschleife trennt Signal und Neuzeichnen sauber."""
        for item in self.szene.selectedItems():
            tid = item.data(0)
            if tid is not None:
                self._gewaehlt = tid
                QTimer.singleShot(0, lambda t=int(tid): self.tour_gewaehlt.emit(t))
                return

    def resizeEvent(self, event):   # noqa: N802 – Qt-Signatur
        super().resizeEvent(event)
        self._zeichne()


def _hhmm(sek) -> str:
    if sek is None:
        return "–"
    s = int(sek) % 86400
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}"
