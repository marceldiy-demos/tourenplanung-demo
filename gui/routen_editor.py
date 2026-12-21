#!/usr/bin/env python3
# gui/routen_editor.py – „Route bearbeiten“: der Arbeitsplatz, gebaut UM DEN GANTT HERUM.
#
# WARUM DIESE DATEI NEU IST
# -------------------------
# Der Planer arbeitet visuell mit den Gantt-Diagrammen. Der alte Editor war eine Tourliste,
# eine Stopp-Tabelle und fünf Knöpfe dazwischen. Einen Stopp in eine andere Tour zu bringen
# hieß: Stopp wählen → Knopf → Dialog mit 31 Touren → Positionsfeld → OK. Bei zwanzig Stopps
# waren das zwanzig Dialoge. Er sah dabei weder, WO der Stopp liegt, noch was sein Eingriff mit
# dem TAG des Fahrers macht.
#
# Der neue Aufbau, von oben nach unten:
#
#   1. DIE ZEITACHSE (gui/zeitleiste.Zeitleiste) über die volle Breite – der Arbeitsplatz,
#      nicht die Fußnote. Ein Tourblock auf die Zeile eines anderen Fahrers gezogen = die Tour
#      wechselt den Fahrer. Die Ketten beider Fahrer werden sofort neu gerechnet.
#   2. DER BEFUND-STREIFEN: was der Plan gerade meldet, in einem Satz, in Farbe.
#   3. DREI SPALTEN:
#        links   Touren (nach Runde filterbar) + die Ablage „Nicht zugeordnet“
#        mitte   Arbeitstour ↔ Zieltour, zwei Stopplisten NEBENEINANDER. Stopps werden
#                gezogen – einer oder zwanzig auf einmal. Kein Dialog mehr.
#        rechts  die Karte der gewählten Touren + die Befunde im Klartext + der Verlauf
#
# Die Gesten (jede ersetzt eine Klickkette):
#   Tour → anderer Fahrer      Block im Gantt auf die andere Fahrerzeile ziehen
#   Stopp(s) → andere Tour     Zeilen greifen, in die Zieltour fallen lassen
#   Reihenfolge ändern         Zeilen innerhalb derselben Tabelle verschieben
#   Stopp entfernen            in die Ablage ziehen (oder Entf)
#   wieder einplanen           aus der Ablage in eine Tour ziehen
#   leere Tour auflösen        „Leere Tour entfernen“
#
# UND DIE REGEL, DIE ALLES TRÄGT: Diese Datei hat KEINE eigene VRP- oder Zeitlogik. Jeder
# Eingriff geht durch common/editor.py. Das prüft ERST und entnimmt DANN – an dieser Stelle
# ist schon einmal ein Kunde lautlos aus dem Plan gefallen (288 → 287, bis auf die Platte).
#
# Testbarkeit: Jede mutierende Aktion existiert als Kern-Methode OHNE Dialog (hoch, runter,
# entfernen, umhaengen, einfuegen_aus_ablage, fix_setzen, fix_leeren, notiz_setzen,
# tour_fahrer_setzen, tour_entfernen, undo, speichern). tests/test_routen_editor_gui.py ruft
# sie direkt auf; die „_on_…“-Methoden sammeln nur die Geste ein.
import copy
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QMimeData, QProcess, QTime, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import (
    QBrush, QColor, QDrag, QFont, QIcon, QKeySequence, QPainter, QPixmap, QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

# Der Editor wird sowohl aus app_gui importiert als auch direkt gestartet (und aus den Tests).
# In allen drei Fällen müssen `design`, `felder` und `zeitleiste` auffindbar sein.
_GUI_DIR = os.path.dirname(os.path.abspath(__file__))
if _GUI_DIR not in sys.path:
    sys.path.insert(0, _GUI_DIR)

import design  # noqa: E402
from felder import AuswahlFeld, ZeitFeld  # noqa: E402
from zeitleiste import Zeitleiste  # noqa: E402

TYP_DEUTSCH = {
    "depot": "Depot",
    "kunde": "Kunde",
    "sync_abgabe": "Sync-Abgabe",
    "sync_annahme": "Sync-Annahme",
}
TYP_SYMBOL = {
    "depot": "🏠",
    "kunde": "👤",
    "sync_abgabe": "📤",
    "sync_annahme": "📥",
}

# „Zusage bis“ ist das Lieferzeit-Versprechen an diesen Kunden. Es steht direkt neben der
# Ankunft, weil nur der Vergleich der beiden Zahlen die Frage beantwortet, um die es geht.
# Die ADRESSE steht ganz hinten – nicht aus Geringschätzung, sondern weil sie die längste
# Spalte ist: Vorne schob sie Ankunft und Zusage aus dem sichtbaren Bereich hinaus.
STOPP_SPALTEN = ["Seq", "Typ", "Name", "Ankunft", "Zusage bis", "Fix-Ankunft", "Notiz",
                 "Adresse"]

# Eigene Ziehformate: Der Standard-Drag&Drop der Item-Views würde Zellen kopieren. Gezogen
# wird hier aber eine ABSICHT („diese Stopps dorthin“) – ausgeführt wird sie vom Kern.
MIME_STOPPS = "application/x-opentour-stopps"    # {"tour": <id>, "idx": [<zeile>, …]}
MIME_ABLAGE = "application/x-opentour-ablage"    # {"idx": [<ablage-zeile>, …]}


def _hhmm(sek) -> str:
    """Sekunden ab Mitternacht -> 'HH:MM' ('' bei ungültigem Wert)."""
    try:
        s = int(sek)
    except (TypeError, ValueError):
        return ""
    if s < 0:
        return ""
    return f"{(s // 3600) % 24:02d}:{(s % 3600) // 60:02d}"


def _dauer_hm(sek) -> str:
    try:
        s = max(0, int(sek))
    except (TypeError, ValueError):
        return "0:00"
    return f"{s // 3600}:{(s % 3600) // 60:02d}"


def _m_zu_km(meter) -> str:
    try:
        return f"{float(meter) / 1000:.1f} km".replace(".", ",")
    except (TypeError, ValueError):
        return "0,0 km"


def _zieh_marke(text: str) -> QPixmap:
    """Das Bild am Mauszeiger: „3 Stopps“. Ohne es zieht der Planer im Blindflug – gerade bei
    einer Mehrfachauswahl muss er sehen, WIE VIELE er gerade in der Hand hat."""
    pm = QPixmap(120, 24)
    pm.fill(design.qcolor("accent"))
    p = QPainter(pm)
    f = QFont()
    f.setPointSize(9)
    f.setBold(True)
    p.setFont(f)
    p.setPen(design.qcolor("accent_fg"))
    p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, text)
    p.end()
    return pm


class StoppTabelle(QTableWidget):
    """Die Stopps EINER Tour – Ziehquelle UND Ziehziel.

    Der ganze Zweck: Ein Stopp wechselt die Tour, indem man ihn hinüberzieht. Mehrere auf
    einmal, denn „Teile seiner Runde abgeben“ heißt nie „ein Stopp“.

    Sie ändert NICHTS an der Lösung – sie meldet die Geste (Signal), der Dialog führt sie über
    common/editor aus. Die Depots (erste und letzte Zeile) sind unbeweglich: Sie lassen sich
    weder greifen noch verdrängen.
    """

    stopps_gezogen = Signal(int, list, int)   # quell_tour_id, [zeile, …], ziel_index
    ablage_gezogen = Signal(list, int)        # [ablage_zeile, …], ziel_index

    def __init__(self, parent=None):
        super().__init__(0, len(STOPP_SPALTEN), parent)
        self.tour_id = None
        self.setHorizontalHeaderLabels(STOPP_SPALTEN)
        self.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.setAlternatingRowColors(True)
        self.verticalHeader().setVisible(False)
        # Die Spaltenbreiten sind NICHT kosmetisch: Mit „an den Inhalt anpassen" wurde die
        # Adresse so breit, dass Ankunft und Zusage aus dem Bild liefen – genau die beiden
        # Zahlen, deren Vergleich die Frage beantwortet, um die es geht. Der Name darf wachsen,
        # die Adresse ist gedeckelt.
        kopf = self.horizontalHeader()
        kopf.setStretchLastSection(True)                                    # Adresse nimmt den Rest
        for c in range(len(STOPP_SPALTEN)):
            kopf.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        kopf.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)    # Name
        kopf.resizeSection(2, 190)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)

    # -- Auswahl ---------------------------------------------------------------
    def beweglich(self, zeile: int) -> bool:
        """Nur was ZWISCHEN den Depots liegt, darf bewegt werden (dieselbe Regel wie im Kern)."""
        return 0 < zeile < self.rowCount() - 1

    def gewaehlte_zeilen(self) -> list:
        return sorted(i.row() for i in self.selectionModel().selectedRows()
                      if self.beweglich(i.row()))

    # -- Ziehen ----------------------------------------------------------------
    def startDrag(self, aktionen) -> None:   # noqa: N802 – Qt-Signatur
        zeilen = self.gewaehlte_zeilen()
        if not zeilen or self.tour_id is None:
            return
        nutzdaten = QMimeData()
        nutzdaten.setData(MIME_STOPPS, json.dumps(
            {"tour": int(self.tour_id), "idx": zeilen}).encode("utf-8"))
        zieh = QDrag(self)
        zieh.setMimeData(nutzdaten)
        zieh.setPixmap(_zieh_marke(
            f"{len(zeilen)} Stopps" if len(zeilen) > 1 else self._name(zeilen[0])))
        zieh.exec(Qt.DropAction.MoveAction)

    def _name(self, zeile: int) -> str:
        item = self.item(zeile, 2)
        return item.text() if item is not None else "1 Stopp"

    # -- Fallenlassen ----------------------------------------------------------
    def _annehmbar(self, ereignis) -> bool:
        if self.tour_id is None:
            return False
        daten = ereignis.mimeData()
        return daten.hasFormat(MIME_STOPPS) or daten.hasFormat(MIME_ABLAGE)

    def dragEnterEvent(self, ereignis) -> None:   # noqa: N802 – Qt-Signatur
        if self._annehmbar(ereignis):
            ereignis.acceptProposedAction()
        else:
            ereignis.ignore()

    def dragMoveEvent(self, ereignis) -> None:    # noqa: N802 – Qt-Signatur
        if self._annehmbar(ereignis):
            ereignis.acceptProposedAction()
        else:
            ereignis.ignore()

    def dropEvent(self, ereignis) -> None:        # noqa: N802 – Qt-Signatur
        if not self._annehmbar(ereignis):
            ereignis.ignore()
            return
        ziel = self._einfuege_index(ereignis.position().toPoint())
        daten = ereignis.mimeData()
        ereignis.setDropAction(Qt.DropAction.MoveAction)
        ereignis.accept()

        # NICHT synchron melden: Der Empfänger baut beide Tabellen neu auf – mitten in dem
        # Ereignis, das Qt hier gerade abarbeitet. Dieselbe Falle wie beim Gantt (dort endete
        # sie in einem Speicherzugriffsfehler). Der Umweg über die Ereignisschleife trennt
        # Geste und Neuaufbau sauber.
        if daten.hasFormat(MIME_STOPPS):
            nutz = json.loads(bytes(daten.data(MIME_STOPPS)).decode("utf-8"))
            quelle = int(nutz["tour"])
            zeilen = [int(i) for i in nutz["idx"]]
            QTimer.singleShot(0, lambda: self.stopps_gezogen.emit(quelle, zeilen, ziel))
        else:
            nutz = json.loads(bytes(daten.data(MIME_ABLAGE)).decode("utf-8"))
            zeilen = [int(i) for i in nutz["idx"]]
            QTimer.singleShot(0, lambda: self.ablage_gezogen.emit(zeilen, ziel))

    def _einfuege_index(self, punkt) -> int:
        """Wohin fällt der Stopp? Index 1 … n−1 – NIE vor das Start- oder hinter das End-Depot."""
        n = self.rowCount()
        if n < 2:
            return 1
        zeile = self.rowAt(punkt.y())
        if zeile < 0:
            zeile = n                       # unterhalb der letzten Zeile losgelassen
        else:
            kasten = self.visualRect(self.model().index(zeile, 0))
            if punkt.y() > kasten.center().y():
                zeile += 1                  # untere Hälfte: dahinter einfügen
        return max(1, min(zeile, n - 1))


class AblageListe(QListWidget):
    """Die Ablage „Nicht zugeordnet“ – Ziehziel (Stopp entfernen) und Ziehquelle (wieder
    einplanen).

    Sie ist kein Beiwerk: Ein Stopp, der hier liegt, wird von KEINER Tour angefahren. Deshalb
    steht sie im Fenster und nicht in einem Untermenü, und deshalb warnt das Speichern.
    """

    stopps_abgelegt = Signal(int, list)      # quell_tour_id, [zeile, …]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)

    def gewaehlte_zeilen(self) -> list:
        return sorted(self.row(i) for i in self.selectedItems())

    def startDrag(self, aktionen) -> None:   # noqa: N802 – Qt-Signatur
        zeilen = self.gewaehlte_zeilen()
        if not zeilen:
            return
        nutzdaten = QMimeData()
        nutzdaten.setData(MIME_ABLAGE, json.dumps({"idx": zeilen}).encode("utf-8"))
        zieh = QDrag(self)
        zieh.setMimeData(nutzdaten)
        zieh.setPixmap(_zieh_marke(
            f"{len(zeilen)} Stopps" if len(zeilen) > 1 else self.item(zeilen[0]).text()[:16]))
        zieh.exec(Qt.DropAction.MoveAction)

    def dragEnterEvent(self, ereignis) -> None:   # noqa: N802 – Qt-Signatur
        if ereignis.mimeData().hasFormat(MIME_STOPPS):
            ereignis.acceptProposedAction()
        else:
            ereignis.ignore()

    def dragMoveEvent(self, ereignis) -> None:    # noqa: N802 – Qt-Signatur
        if ereignis.mimeData().hasFormat(MIME_STOPPS):
            ereignis.acceptProposedAction()
        else:
            ereignis.ignore()

    def dropEvent(self, ereignis) -> None:        # noqa: N802 – Qt-Signatur
        daten = ereignis.mimeData()
        if not daten.hasFormat(MIME_STOPPS):
            ereignis.ignore()
            return
        nutz = json.loads(bytes(daten.data(MIME_STOPPS)).decode("utf-8"))
        ereignis.setDropAction(Qt.DropAction.MoveAction)
        ereignis.accept()
        quelle = int(nutz["tour"])
        zeilen = [int(i) for i in nutz["idx"]]
        QTimer.singleShot(0, lambda: self.stopps_abgelegt.emit(quelle, zeilen))


class FahrerAuswahlDialog(QDialog):
    """Wer soll diese Tour fahren?

    Zeigt zu jedem Fahrer, was er HEUTE schon fährt und was die Übernahme für ihn bedeuten
    würde. Das ist der Zweck der App: nicht einen Fahrer ausrechnen, sondern den Planer SEHEN
    lassen, was seine Entscheidung kostet. (Im Gantt geht dasselbe mit einer Ziehbewegung –
    dieser Dialog ist der Weg für den, der die Tour aus der Liste heraus umhängt.)
    """

    def __init__(self, parent, kandidaten: list, tour_text: str):
        super().__init__(parent)
        self._kandidaten = kandidaten     # [(fahrer_idx, name, label, moeglich), …]
        self.setWindowTitle("Tour einem anderen Fahrer geben")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)

        kopf = QLabel(tour_text)
        kopf.setWordWrap(True)
        kopf.setStyleSheet("font-weight: 600; padding-bottom: 6px;")
        lay.addWidget(kopf)

        lay.addWidget(QLabel("Wer fährt sie?"))
        self.combo = AuswahlFeld()
        for _idx, _name, label, moeglich in kandidaten:
            self.combo.addItem(("" if moeglich else "✖  ") + label)
        lay.addWidget(self.combo)

        self.hinweis = QLabel("")
        self.hinweis.setWordWrap(True)
        self.hinweis.setStyleSheet(f"color: {design.f('crit')}; padding-top: 6px;")
        lay.addWidget(self.hinweis)

        self.knoepfe = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.knoepfe.accepted.connect(self.accept)
        self.knoepfe.rejected.connect(self.reject)
        lay.addWidget(self.knoepfe)

        self.combo.currentIndexChanged.connect(self._aktualisiere)
        self._aktualisiere()

    def _aktualisiere(self) -> None:
        i = self.combo.currentIndex()
        if i < 0 or i >= len(self._kandidaten):
            return
        _idx, _name, _label, moeglich = self._kandidaten[i]
        self.hinweis.setText(
            "" if moeglich else
            "Dieser Fahrer ist zu der Zeit schon unterwegs – er kann nicht an zwei Orten "
            "gleichzeitig sein.")
        self.knoepfe.button(QDialogButtonBox.StandardButton.Ok).setEnabled(moeglich)

    def auswahl(self):
        i = self.combo.currentIndex()
        if i < 0 or i >= len(self._kandidaten):
            return None, None
        idx, name, _label, _m = self._kandidaten[i]
        return idx, name


class RoutenEditorDialog(QDialog):
    """Der Routen-Arbeitsplatz auf output/tours.json (oder einem anderen Pfad im selben
    Format). Nicht-modal nutzbar; das Elternfenster kann auf `gespeichert` reagieren, um
    Routen-Baum/Karte/Auswertung neu zu laden."""

    gespeichert = Signal()

    def __init__(self, repo_wurzel, pfad=None, parent=None):
        super().__init__(parent)
        self.repo = Path(repo_wurzel)
        self.pfad = Path(pfad) if pfad is not None else self.repo / "output" / "tours.json"

        if str(self.repo) not in sys.path:
            sys.path.insert(0, str(self.repo))
        from common import editor as _editor
        from common import kennzahlen as _kennzahlen
        self.editor = _editor
        self.kennzahlen = _kennzahlen

        self.fahrzeit_fn = None  # injizierbar (Tests): fn(punkte) -> (durations, distances)

        self.sol = self.editor.lade(str(self.pfad))
        self._undo: list = []          # (deepcopy(sol), deepcopy(ablage), changed) VOR der
                                        # Änderung – alle drei zusammen, sonst driftet die
                                        # Ablage beim Rückgängigmachen vom sol-Zustand weg
                                        # (Kunde verschwindet oder wird zur Karteileiche).
        self._dirty = False
        self._changed_touren: set = set()   # strukturell geändert seit dem letzten Speichern
        # Entfernte Stopps, die auf ein Wieder-Einfügen warten. Sie werden BEIM SPEICHERN in
        # meta.nicht_zugeordnet mitgeschrieben und hier wieder eingelesen – sonst wäre ein
        # entfernter Kunde nach dem Schließen des Editors spurlos aus der Planung verschwunden.
        self._nicht_zugeordnet: list = list(
            (self.sol.get("meta") or {}).get("nicht_zugeordnet") or [])
        self._verletzungen: list = []
        self._export_queue: list = []
        self._export_proc: QProcess | None = None
        self._karte_proc: QProcess | None = None
        self._karte_lauf = 0
        self._fuellt = False            # Signalsperre, während Listen neu aufgebaut werden

        self._sync_ziele = {}
        try:
            self._sync_ziele = self.editor.sync_ziele_aus_csv(str(self.repo / "daten"))
        except Exception:
            pass

        # Die Karte wird aus dem AKTUELLEN Stand gebaut – auch aus dem ungespeicherten. Dafür
        # braucht es eine Zwischendatei; sie liegt im Temp-Verzeichnis und nicht in output/,
        # damit sie niemand mit einem Ergebnis der Pipeline verwechselt.
        self._tmp = Path(tempfile.mkdtemp(prefix="opentour-editor-"))

        self.setWindowTitle(f"Route bearbeiten – {self.pfad.name}")
        self.resize(1480, 940)
        self.setMinimumSize(1100, 700)

        self._baue_ui()
        self._aktualisiere_alles()
        self._log(f"Geladen: {self.pfad}")

    # ---- interne Helfer ---------------------------------------------------- #
    def _tour(self, tour_id):
        for t in self.sol.get("touren", []) or []:
            if t.get("tour_id") == tour_id:
                return t
        return None

    def _touren_optionen(self) -> list:
        """Die Zieltouren zur Auswahl – MIT Runde und Fahrer.

        Ohne die beiden war das Umhängen blind: Bei 31 Touren über 4 Runden stand da nur
        „Tour 17 · Wagen 5". Der Planer musste raten, welche davon in seiner Runde fährt, griff
        meist daneben und bekam „… gehört in Runde 1. Tour 17 fährt Runde 3."
        """
        opts = []
        for t in self.sol.get("touren", []) or []:
            n = len(t.get("stopps", []) or [])
            runde = t.get("runde")
            teile = [f"Tour {t.get('tour_id')}"]
            if runde:
                teile.append(f"Runde {runde}")
            if t.get("fahrer"):
                teile.append(str(t["fahrer"]))
            teile.append(str(t.get("vehicle_name") or "?"))
            opts.append((t.get("tour_id"), " · ".join(teile), n))
        return opts

    def _aktuelle_tour_id(self):
        item = self.touren_liste.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def _ziel_tour_id(self):
        idx = self.combo_ziel.currentIndex()
        if idx < 0:
            return None
        return self.combo_ziel.itemData(idx)

    def _aktuelle_stopp_idx(self):
        r = self.stopp_tabelle.currentRow()
        return r if r >= 0 else None

    def _kunden(self, tour) -> int:
        return sum(1 for s in (tour or {}).get("stopps", []) or []
                   if s.get("stop_typ") == "kunde")

    def _frist(self, runde):
        """Die Zusage am Kunden für diese Runde (Sekunden) – oder None."""
        fristen = (self.sol.get("meta") or {}).get("runden_fristen_sek") or []
        r = int(runde or 0)
        return int(fristen[r - 1]) if 1 <= r <= len(fristen) else None

    def _fahrer_zuordnung(self) -> dict:
        """{Fahrzeug: Fahrer} – nur für die Fahrzeuge, die in DIESER Lösung vorkommen.

        Die Zeitleiste gruppiert danach nach Fahrern (eine Zeile je Mensch) und erlaubt erst
        dann das Ziehen einer Tour auf eine andere Zeile. Ein von Hand eingetragener Name aus
        daten/fahrzeuge.csv schlägt den vom Solver vergebenen – dieselbe Regel wie im
        Hauptfenster, sonst hieße derselbe Mann hier anders als dort.
        """
        touren = self.sol.get("touren") or []
        aus_loesung = {str(t["vehicle_name"]): str(t["fahrer"]) for t in touren
                       if t.get("fahrer") and t.get("vehicle_name")}
        aus_csv = {}
        try:
            from common import fahrer as fahrer_kern
            aus_csv = fahrer_kern.lade_fahrer(self.repo / "daten" / "fahrzeuge.csv")
        except Exception:
            pass
        wagen = {t.get("vehicle_name") for t in touren}
        return {w: n for w, n in {**aus_loesung, **aus_csv}.items() if w in wagen}

    # ---- UI-Aufbau ----------------------------------------------------------- #
    def _baue_ui(self) -> None:
        wurzel = QVBoxLayout(self)
        wurzel.setSpacing(6)

        # --- Banner: OSRM weg / Aktion abgelehnt ---
        self.banner_osrm = QLabel(
            "⚠ Zeiten nicht nachgerechnet – OSRM ist nicht erreichbar. Starten mit: "
            "docker compose up -d osrm")
        self.banner_osrm.setWordWrap(True)
        self.banner_osrm.setVisible(False)
        self.banner_osrm.setStyleSheet(
            f"QLabel {{ background: {design.f('warn_soft')}; "
            f"border: 1px solid {design.f('warn')}; color: {design.f('fg')}; "
            f"border-radius: 6px; padding: 6px 10px; font-weight: 600; }}")
        wurzel.addWidget(self.banner_osrm)

        # Eine abgelehnte Geste darf NICHT im Log versanden – sie steht groß und farbig über
        # dem Arbeitsplatz, bis der nächste Eingriff sie ablöst.
        self.banner_hinweis = QLabel("")
        self.banner_hinweis.setWordWrap(True)
        self.banner_hinweis.setVisible(False)
        wurzel.addWidget(self.banner_hinweis)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)

        # ================= OBEN: die Zeitachse = der Arbeitsplatz =================
        oben = QWidget()
        oben_lay = QVBoxLayout(oben)
        oben_lay.setContentsMargins(0, 0, 0, 0)
        oben_lay.setSpacing(4)
        kopf = QLabel("Zeitachse — einen Tourblock auf die Zeile eines anderen Fahrers ziehen, "
                      "um die Tour umzuhängen. Klick wählt die Tour.")
        kopf.setStyleSheet(f"color: {design.f('fg_muted')};")
        oben_lay.addWidget(kopf)
        self.zeitleiste = Zeitleiste()
        self.zeitleiste.tour_gewaehlt.connect(self._gantt_tour_gewaehlt)
        self.zeitleiste.tour_umgehaengt.connect(self._gantt_tour_umgehaengt)
        self.zeitleiste.umhaengen_abgelehnt.connect(
            lambda tid, grund: self._abgelehnt(f"Tour {tid}: {grund}"))
        oben_lay.addWidget(self.zeitleiste, 1)
        splitter.addWidget(oben)

        # ================= MITTE: der Befund-Streifen =================
        # Nach jedem Eingriff werden die Ketten beider Fahrer neu gerechnet und der Schichtplan
        # neu geprüft. Was dabei herauskommt, gehört nach OBEN – nicht in ein Log unten.
        self.label_verletzungen = QLabel("")
        self.label_verletzungen.setWordWrap(True)
        wurzel_streifen = QWidget()
        streifen_lay = QHBoxLayout(wurzel_streifen)
        streifen_lay.setContentsMargins(0, 0, 0, 0)
        self.label_plan = QLabel("")
        self.label_plan.setStyleSheet(f"color: {design.f('fg_muted')};")
        streifen_lay.addWidget(self.label_verletzungen, 1)
        streifen_lay.addWidget(self.label_plan, 0)

        # ================= UNTEN: drei Spalten =================
        unten = QSplitter(Qt.Orientation.Horizontal)
        unten.setChildrenCollapsible(False)
        unten.addWidget(self._baue_spalte_touren())
        unten.addWidget(self._baue_spalte_stopps())
        unten.addWidget(self._baue_spalte_rechts())
        unten.setStretchFactor(0, 2)
        unten.setStretchFactor(1, 5)
        unten.setStretchFactor(2, 3)
        self.splitter_unten = unten

        untenbox = QWidget()
        untenbox_lay = QVBoxLayout(untenbox)
        untenbox_lay.setContentsMargins(0, 0, 0, 0)
        untenbox_lay.setSpacing(6)
        untenbox_lay.addWidget(wurzel_streifen)
        untenbox_lay.addWidget(unten, 1)
        splitter.addWidget(untenbox)

        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 5)
        self.splitter = splitter
        wurzel.addWidget(splitter, 1)

        # ================= Fußzeile =================
        fuss = QHBoxLayout()
        self.btn_undo = QPushButton("↶ Rückgängig")
        self.btn_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.btn_undo.clicked.connect(self._on_undo)
        fuss.addWidget(self.btn_undo)
        fuss.addStretch(1)
        self.btn_speichern = QPushButton("Speichern")
        self.btn_speichern.setObjectName("primaer")
        self.btn_speichern.setShortcut(QKeySequence.StandardKey.Save)
        self.btn_speichern.clicked.connect(self._on_speichern)
        fuss.addWidget(self.btn_speichern)
        self.btn_schliessen = QPushButton("Schließen")
        self.btn_schliessen.clicked.connect(self.close)
        fuss.addWidget(self.btn_schliessen)
        wurzel.addLayout(fuss)

        # Entf entfernt die gewählten Stopps (sie landen sichtbar in der Ablage).
        kurz = QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self.stopp_tabelle)
        kurz.setContext(Qt.ShortcutContext.WidgetShortcut)
        kurz.activated.connect(self._on_entfernen)

        # Die Karte wird nicht bei jedem Tastendruck neu gebaut – sie ist ein eigener Prozess.
        self._karte_timer = QTimer(self)
        self._karte_timer.setSingleShot(True)
        self._karte_timer.timeout.connect(self._karte_bauen)

    def _baue_spalte_touren(self) -> QWidget:
        # Ein Splitter, keine feste Aufteilung: Wer gerade zehn Stopps in der Ablage liegen hat,
        # zieht sie groß; wer durch 31 Touren blättert, zieht die Liste groß.
        spalte = QSplitter(Qt.Orientation.Vertical)
        spalte.setChildrenCollapsible(False)
        oben = QWidget()
        lay = QVBoxLayout(oben)
        lay.setContentsMargins(0, 0, 0, 0)

        zeile = QHBoxLayout()
        zeile.addWidget(QLabel("Touren"))
        zeile.addStretch(1)
        # 31 Touren über vier Runden sind ohne Filter nicht zu überblicken – und ein Stopp kann
        # ohnehin nur in eine Tour DERSELBEN Runde.
        self.combo_runde = AuswahlFeld()
        self.combo_runde.setToolTip("Nur die Touren einer Runde zeigen.")
        self.combo_runde.currentIndexChanged.connect(self._on_runde_filter)
        zeile.addWidget(self.combo_runde)
        lay.addLayout(zeile)

        self.touren_liste = QListWidget()
        self.touren_liste.currentItemChanged.connect(self._on_tour_gewechselt)
        lay.addWidget(self.touren_liste, 1)

        self.btn_tour_fahrer = QPushButton("👤 Tour → anderer Fahrer…")
        self.btn_tour_fahrer.setToolTip(
            "Die gewählte Tour einem anderen Fahrer geben (im Gantt oben geht das mit einer "
            "Ziehbewegung).\n\nDanach werden die Ketten beider Fahrer neu gerechnet: Wer eine "
            "Tour abgibt, kommt früher heim und kann die nächste Runde früher beginnen; wer "
            "eine übernimmt, später.\n\nEine echte Überschneidung wird abgelehnt – zu knappe "
            "Beladezeit oder ein zu langer Arbeitstag werden gemeldet, nicht blockiert.")
        self.btn_tour_fahrer.clicked.connect(self._on_tour_fahrer)
        lay.addWidget(self.btn_tour_fahrer)

        self.btn_tour_entfernen = QPushButton("🗑 Leere Tour entfernen")
        self.btn_tour_entfernen.setToolTip(
            "Eine Tour, deren Stopps alle umgehängt wurden, aus dem Plan nehmen.\n"
            "Sonst bliebe sie als leere Fahrt aus zwei Depot-Stopps stehen – im Gantt, in der "
            "Tourenliste und im Schichtplan.")
        self.btn_tour_entfernen.clicked.connect(self._on_tour_entfernen)
        lay.addWidget(self.btn_tour_entfernen)
        spalte.addWidget(oben)

        self.gruppe_ablage = QGroupBox("Nicht zugeordnet (0)")
        self.gruppe_ablage.setToolTip(
            "Stopps hierher ziehen = aus der Tour nehmen.\n"
            "Von hier in eine Tour ziehen = wieder einplanen.\n\n"
            "Was hier liegt, wird von keiner Tour angefahren.")
        ablage_lay = QVBoxLayout(self.gruppe_ablage)
        hinweis = QLabel("Hierher ziehen = ausplanen · von hier weg = einplanen")
        hinweis.setWordWrap(True)
        hinweis.setStyleSheet(f"color: {design.f('fg_muted')};")
        ablage_lay.addWidget(hinweis)
        self.liste_ablage = AblageListe()
        self.liste_ablage.stopps_abgelegt.connect(self._on_in_ablage_gezogen)
        ablage_lay.addWidget(self.liste_ablage, 1)
        self.btn_ablage_einfuegen = QPushButton("↩ In die Arbeitstour einfügen")
        self.btn_ablage_einfuegen.setToolTip(
            "Die gewählten Stopps ans Ende der links markierten Tour setzen.")
        self.btn_ablage_einfuegen.clicked.connect(self._on_ablage_einfuegen)
        ablage_lay.addWidget(self.btn_ablage_einfuegen)
        spalte.addWidget(self.gruppe_ablage)

        spalte.setStretchFactor(0, 3)
        spalte.setStretchFactor(1, 1)
        return spalte

    def _baue_spalte_stopps(self) -> QWidget:
        spalte = QWidget()
        lay = QVBoxLayout(spalte)
        lay.setContentsMargins(0, 0, 0, 0)

        tabellen = QSplitter(Qt.Orientation.Horizontal)
        tabellen.setChildrenCollapsible(False)

        # --- Arbeitstour (die links gewählte) ---
        links = QGroupBox("Arbeitstour")
        links_lay = QVBoxLayout(links)
        self.label_kopf = QLabel("—")
        self.label_kopf.setWordWrap(True)
        self.label_kopf.setStyleSheet("font-weight: 600;")
        links_lay.addWidget(self.label_kopf)

        self.stopp_tabelle = StoppTabelle()
        self.stopp_tabelle.currentCellChanged.connect(lambda *_: self._stopp_auswahl_geaendert())
        self.stopp_tabelle.itemSelectionChanged.connect(self._stopp_auswahl_geaendert)
        self.stopp_tabelle.stopps_gezogen.connect(
            lambda quelle, zeilen, ziel: self._drop_stopps(
                quelle, zeilen, self.stopp_tabelle.tour_id, ziel))
        self.stopp_tabelle.ablage_gezogen.connect(
            lambda zeilen, ziel: self.einfuegen_aus_ablage_mehrere(
                zeilen, self.stopp_tabelle.tour_id, ziel))
        links_lay.addWidget(self.stopp_tabelle, 1)

        werkzeuge = QHBoxLayout()
        self.btn_hoch = QPushButton("▲ Hoch")
        self.btn_hoch.clicked.connect(self._on_hoch)
        self.btn_runter = QPushButton("▼ Runter")
        self.btn_runter.clicked.connect(self._on_runter)
        self.btn_verschieben = QPushButton("→ In die Zieltour")
        self.btn_verschieben.setToolTip(
            "Die gewählten Stopps ans Ende der Zieltour rechts setzen.\n"
            "Schneller geht es mit der Maus: die Zeilen einfach hinüberziehen.")
        self.btn_verschieben.clicked.connect(self._on_verschieben)
        self.btn_entfernen = QPushButton("→ Ablage (Entf)")
        self.btn_entfernen.setToolTip(
            "Die gewählten Stopps aus der Tour nehmen. Sie landen in „Nicht zugeordnet“ – "
            "kein Kunde verschwindet still.")
        self.btn_entfernen.clicked.connect(self._on_entfernen)
        for b in (self.btn_hoch, self.btn_runter, self.btn_verschieben, self.btn_entfernen):
            werkzeuge.addWidget(b)
        werkzeuge.addStretch(1)
        links_lay.addLayout(werkzeuge)
        tabellen.addWidget(links)

        # --- Zieltour (frei wählbar) ---
        rechts = QGroupBox("Zieltour")
        rechts_lay = QVBoxLayout(rechts)
        self.combo_ziel = AuswahlFeld()
        self.combo_ziel.setToolTip(
            "Die Tour, in die umgehängt wird. Vorgewählt ist eine Tour derselben Runde – "
            "in eine andere Runde kann ein Stopp nicht wandern.")
        self.combo_ziel.currentIndexChanged.connect(self._on_ziel_gewechselt)
        rechts_lay.addWidget(self.combo_ziel)

        self.ziel_tabelle = StoppTabelle()
        # In der Zieltour zählen Name, Reihenfolge und Zeit. Typ, Fix-Ankunft, Notiz und Adresse
        # sind Sache der Arbeitstour und würden in der schmalen Spalte nur den Namen verdrängen.
        for spalte_idx in (1, 5, 6, 7):
            self.ziel_tabelle.setColumnHidden(spalte_idx, True)
        self.ziel_tabelle.stopps_gezogen.connect(
            lambda quelle, zeilen, ziel: self._drop_stopps(
                quelle, zeilen, self.ziel_tabelle.tour_id, ziel))
        self.ziel_tabelle.ablage_gezogen.connect(
            lambda zeilen, ziel: self.einfuegen_aus_ablage_mehrere(
                zeilen, self.ziel_tabelle.tour_id, ziel))
        rechts_lay.addWidget(self.ziel_tabelle, 1)

        self.btn_zurueck = QPushButton("← In die Arbeitstour")
        self.btn_zurueck.setToolTip("Die rechts gewählten Stopps ans Ende der Arbeitstour setzen.")
        self.btn_zurueck.clicked.connect(self._on_zurueck)
        rechts_lay.addWidget(self.btn_zurueck)
        tabellen.addWidget(rechts)

        tabellen.setStretchFactor(0, 3)
        tabellen.setStretchFactor(1, 2)
        lay.addWidget(tabellen, 1)

        # --- Der Stopp im Einzelnen: fixe Ankunft + Notiz ---
        kasten = QGroupBox("Gewählter Stopp")
        kasten_lay = QHBoxLayout(kasten)
        kasten_lay.addWidget(QLabel("Fixe Ankunft (frühestens):"))
        self.zeit_fix = ZeitFeld()
        self.zeit_fix.setDisplayFormat("HH:mm")
        kasten_lay.addWidget(self.zeit_fix)
        self.btn_fix_setzen = QPushButton("Setzen")
        self.btn_fix_setzen.clicked.connect(self._on_fix_setzen)
        kasten_lay.addWidget(self.btn_fix_setzen)
        self.btn_fix_leeren = QPushButton("Leeren")
        self.btn_fix_leeren.clicked.connect(self._on_fix_leeren)
        kasten_lay.addWidget(self.btn_fix_leeren)
        kasten_lay.addSpacing(12)
        kasten_lay.addWidget(QLabel("Notiz:"))
        self.feld_notiz = QLineEdit()
        kasten_lay.addWidget(self.feld_notiz, 1)
        self.btn_notiz_uebernehmen = QPushButton("Übernehmen")
        self.btn_notiz_uebernehmen.clicked.connect(self._on_notiz_uebernehmen)
        kasten_lay.addWidget(self.btn_notiz_uebernehmen)
        lay.addWidget(kasten)
        return spalte

    def _baue_spalte_rechts(self) -> QWidget:
        spalte = QSplitter(Qt.Orientation.Vertical)
        spalte.setChildrenCollapsible(False)

        # --- Karte: WO liegt der Stopp, den ich verschiebe? ---
        karte_box = QGroupBox("Karte — Arbeitstour und Zieltour")
        karte_lay = QVBoxLayout(karte_box)
        self.karte_view = None
        self.karte_platzhalter = QLabel(
            "Die Karte lädt …\n\nSie zeigt die Arbeitstour und die Zieltour nebeneinander – "
            "die Frage „passt das räumlich zusammen?“ beantwortet keine Liste.")
        self.karte_platzhalter.setWordWrap(True)
        self.karte_platzhalter.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.karte_platzhalter.setStyleSheet(f"color: {design.f('fg_muted')};")
        karte_lay.addWidget(self.karte_platzhalter, 1)
        self._karte_lay = karte_lay
        spalte.addWidget(karte_box)

        # --- Befunde: was der Plan nach dem Eingriff meldet ---
        befund_box = QGroupBox("Befunde")
        befund_lay = QVBoxLayout(befund_box)
        self.liste_verletzungen = QListWidget()
        self.liste_verletzungen.setWordWrap(True)
        befund_lay.addWidget(self.liste_verletzungen, 1)
        spalte.addWidget(befund_box)

        # --- Verlauf (klein: das Wichtige steht oben) ---
        log_box = QGroupBox("Verlauf")
        log_lay = QVBoxLayout(log_box)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(90)
        log_lay.addWidget(self.log)
        spalte.addWidget(log_box)

        spalte.setStretchFactor(0, 5)
        spalte.setStretchFactor(1, 3)
        spalte.setStretchFactor(2, 1)
        return spalte

    def showEvent(self, ereignis) -> None:   # noqa: N802 – Qt-Signatur
        super().showEvent(ereignis)
        if getattr(self, "_erstes_zeigen", True):
            self._erstes_zeigen = False
            self._karte_view_bauen()
            self._splitter_setzen()
            self._karte_anfordern()

    def _splitter_setzen(self) -> None:
        """Der Gantt bekommt so viel Höhe, wie er BRAUCHT – er ist der Arbeitsplatz. Sein
        `noetige_hoehe()` ist gedeckelt, er erdrückt die Tabellen also nicht.

        Und die drei Spalten bekommen ihre Breite vorgegeben: Ohne das entscheiden die
        Größenwünsche der Widgets, und die schmalste Spalte (die Touren) gewinnt gegen die
        breiteste (die Stopps) – dann steht im Namen des Kunden nur noch „ME…“."""
        try:
            noetig = int(self.zeitleiste.noetige_hoehe()) + 26   # + Überschrift
        except Exception:
            return
        gesamt = max(self.height(), noetig + 320)
        self.splitter.setSizes([noetig, max(320, gesamt - noetig)])
        breite = max(1000, self.splitter_unten.width() or self.width())
        self.splitter_unten.setSizes([int(breite * 0.19), int(breite * 0.52),
                                      int(breite * 0.29)])

    def _karte_view_bauen(self) -> None:
        """Die Karte im Fenster. Ohne QtWebEngine läuft der Editor trotzdem – dann steht dort,
        warum sie fehlt, und der Rest arbeitet weiter."""
        if self.karte_view is not None:
            return
        try:
            from PySide6.QtWebEngineCore import QWebEngineSettings
            from PySide6.QtWebEngineWidgets import QWebEngineView
        except Exception as exc:  # noqa: BLE001
            self.karte_platzhalter.setText(
                "Die Karte kann nicht im Fenster gezeigt werden (QtWebEngine fehlt).\n\n"
                f"{exc}\n\nDie Bearbeitung funktioniert vollständig ohne sie.")
            return
        self.karte_view = QWebEngineView()
        einst = self.karte_view.settings()
        # karte.html liegt unter file://, die Kacheln kommen vom CDN – QtWebEngine verbietet
        # einer lokalen Seite den Zugriff auf entfernte Inhalte per Voreinstellung. Ohne diese
        # Zeile ist die Karte leer, und es sieht nach einem Kartenfehler aus.
        einst.setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        einst.setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        self.karte_view.setMinimumHeight(200)
        self._karte_lay.addWidget(self.karte_view, 1)
        self.karte_platzhalter.setVisible(False)

    # ---- Öffentliche Auswahl-Helfer (für Tests/UI) --------------------------- #
    def _finde_tour_item(self, tour_id):
        for i in range(self.touren_liste.count()):
            item = self.touren_liste.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == tour_id:
                return item
        return None

    def waehle_tour(self, tour_id) -> bool:
        # Steht die Tour wegen des Rundenfilters nicht in der Liste, wird der Filter gelöst –
        # eine Auswahl darf nie an einer Ansichtseinstellung scheitern.
        if self._finde_tour_item(tour_id) is None and self.combo_runde.currentIndex() > 0:
            self._fuellt = True
            self.combo_runde.setCurrentIndex(0)
            self._fuellt = False
            self._fuelle_touren_liste()
        item = self._finde_tour_item(tour_id)
        if item is None:
            return False
        self.touren_liste.setCurrentItem(item)
        return True

    def waehle_stopp(self, seq) -> bool:
        for r in range(self.stopp_tabelle.rowCount()):
            item = self.stopp_tabelle.item(r, 0)
            if item is not None and item.text() == str(seq):
                self.stopp_tabelle.setCurrentCell(r, 0)
                return True
        return False

    # ---- Kern-Aktionen (ohne Dialoge, direkt testbar) ------------------------ #
    def _ausfuehren(self, fn, betroffene_touren: list):
        """Snapshot sichern, Aktion ausführen, betroffene Touren neu rechnen, Anzeige neu.

        Schlägt die Aktion fehl, wird der Snapshot ZURÜCKGESPIELT. Das ist kein Luxus: Eine
        Mehrfach-Umhängung besteht aus mehreren Kern-Aufrufen, und ein Abbruch mittendrin ließe
        sonst genau den Zustand zurück, den dieses Projekt teuer gelernt hat – Stopps zwischen
        zwei Touren, in keiner von beiden.
        """
        self._undo.append((copy.deepcopy(self.sol), copy.deepcopy(self._nicht_zugeordnet),
                           set(self._changed_touren)))
        if len(self._undo) > 20:
            self._undo.pop(0)
        try:
            ergebnis = fn()
        except Exception as exc:  # noqa: BLE001 – eine Aktion darf den Editor nie abschießen
            self.sol, self._nicht_zugeordnet, self._changed_touren = self._undo.pop()
            self._aktualisiere_alles()
            self._abgelehnt(str(exc))
            return None
        self._dirty = True
        ids = [t for t in betroffene_touren if t is not None]
        self._changed_touren.update(ids)
        if ids:
            self._zeiten_neu_fuer(ids)
        self._aktualisiere_alles()
        return ergebnis

    def _zeiten_neu_fuer(self, tour_ids) -> None:
        """Die berührten Touren neu rechnen – UND die Folgetouren ihrer Fahrer.

        Nimmt ein Fahrer in Runde 1 Stopps ab, kommt er FRÜHER heim und könnte Runde 2 früher
        beginnen; übernimmt er längere, kommt er später heim und startet später. Diese Kette –
        exakt die Regel aus vrp._slots() – ist das, worum es beim Umplanen geht.
        """
        betroffene = {t for t in tour_ids if t is not None}
        fahrer = {tour.get("fahrer_idx") for tour in (self.sol.get("touren") or [])
                  if tour.get("tour_id") in betroffene and tour.get("fahrer_idx") is not None}

        gerechnet = set()
        for idx in sorted(fahrer):
            _ok, meldungen = self.editor.fahrer_kette_neu(
                self.sol, idx, fahrzeit_fn=self.fahrzeit_fn)
            for m in meldungen:
                self._log(m)
            gerechnet.update(t.get("tour_id")
                             for t in self.editor._touren_des_fahrers(self.sol, idx))

        # Touren ohne Fahrer (alte Datei, Sonderfälle) fallen durch die Kette – einzeln.
        for tid in betroffene - gerechnet:
            ok, meldung = self.editor.zeiten_neu(self.sol, tid, fahrzeit_fn=self.fahrzeit_fn)
            if not ok and meldung:
                self._log(meldung)

        # Der Schichtplan gilt jetzt neu – sonst antwortet die App auf „ist das fahrbar?" mit
        # dem Befund des letzten SOLVERLAUFS. Blockiert wird nichts; der Planer entscheidet.
        for b in self.editor.schichtplan_neu(self.sol):
            self._log(f"⚠ {b}")

    # ---- Umplanen: ganze Tour an einen anderen Fahrer ------------------------ #
    def _fahrer_kandidaten(self, tour) -> list:
        """Alle Fahrer des Plans – mit dem, was sie heute schon fahren, und der Frage, ob diese
        Tour zeitlich überhaupt in ihren Tag passt."""
        von, bis = tour.get("start_sek"), tour.get("ende_sek")
        nach_idx = {}
        for t in self.sol.get("touren") or []:
            idx = t.get("fahrer_idx")
            if idx is None:
                continue
            nach_idx.setdefault(idx, {"name": t.get("fahrer") or f"Fahrer {idx + 1}",
                                      "touren": []})["touren"].append(t)

        kandidaten = []
        for idx in sorted(nach_idx):
            eintrag = nach_idx[idx]
            andere = [t for t in eintrag["touren"] if t.get("tour_id") != tour.get("tour_id")]
            runden = sorted(t.get("runde") for t in andere if t.get("runde"))
            kollision = None
            for t in andere:
                a_von, a_bis = t.get("start_sek"), t.get("ende_sek")
                if None in (a_von, a_bis, von, bis):
                    continue
                if von < a_bis and a_von < bis:
                    kollision = t
                    break

            if idx == tour.get("fahrer_idx"):
                beschreibung = "fährt sie heute"
            elif kollision is not None:
                beschreibung = (f"fährt zu der Zeit schon Tour {kollision.get('tour_id')} "
                                f"({_hhmm(kollision.get('start_sek'))}–"
                                f"{_hhmm(kollision.get('ende_sek'))})")
            elif andere:
                spanne = (min(t.get("start_sek") for t in andere if t.get("start_sek")),
                          max(t.get("ende_sek") for t in andere if t.get("ende_sek")))
                beschreibung = (f"Runde {'+'.join(str(r) for r in runden)} · "
                                f"{_hhmm(spanne[0])}–{_hhmm(spanne[1])}")
            else:
                beschreibung = "fährt heute noch nichts"

            label = f"{eintrag['name']} – {beschreibung}"
            kandidaten.append((idx, eintrag["name"], label, kollision is None))
        return kandidaten

    def tour_fahrer_setzen(self, tour_id, fahrer_idx, fahrer_name=None):
        """Kern-Aktion (ohne Dialog, direkt testbar)."""
        def _tun():
            befunde, meldungen = self.editor.tour_fahrer_setzen(
                self.sol, tour_id, fahrer_idx, fahrer_name=fahrer_name,
                fahrzeit_fn=self.fahrzeit_fn)
            for m in meldungen:
                self._log(m)
            return befunde
        # betroffene_touren leer: tour_fahrer_setzen rechnet die Ketten BEIDER Fahrer selbst –
        # _zeiten_neu_fuer würde sie ein zweites Mal durch OSRM jagen.
        return self._ausfuehren(_tun, [])

    def tour_entfernen(self, tour_id):
        """Eine LEERE Tour auflösen. Danach die Kette ihres Fahrers neu rechnen – ohne die
        leere Fahrt kann er die nächste Runde eventuell früher beginnen."""
        def _tun():
            tour = self._tour(tour_id)
            fahrer_idx = (tour or {}).get("fahrer_idx")
            entfernt = self.editor.tour_entfernen(self.sol, tour_id)
            if fahrer_idx is not None:
                _ok, meldungen = self.editor.fahrer_kette_neu(
                    self.sol, fahrer_idx, fahrzeit_fn=self.fahrzeit_fn)
                for m in meldungen:
                    self._log(m)
                self.editor.schichtplan_neu(self.sol)
            return entfernt
        ergebnis = self._ausfuehren(_tun, [])
        if ergebnis is not None:
            # Die Tour gibt es nicht mehr – ihre Geometrie darf beim Export nicht mehr
            # angefordert werden (das wäre ein Zugriff auf eine Tour, die keiner mehr kennt).
            self._changed_touren.discard(tour_id)
            self._log(f"Tour {tour_id} war leer und wurde aus dem Plan genommen.")
        return ergebnis

    def hoch(self, tour_id, idx):
        if idx is None or idx <= 1:
            return None
        ergebnis = self._ausfuehren(
            lambda: self.editor.stopp_verschieben(self.sol, tour_id, idx, idx - 1), [tour_id])
        if ergebnis is not None:
            self._folge_stopp(tour_id, idx - 1)
        return ergebnis

    def runter(self, tour_id, idx):
        tour = self._tour(tour_id)
        if tour is None or idx is None:
            return None
        n = len(tour.get("stopps", []) or [])
        if idx >= n - 2:
            return None
        ergebnis = self._ausfuehren(
            lambda: self.editor.stopp_verschieben(self.sol, tour_id, idx, idx + 1), [tour_id])
        if ergebnis is not None:
            self._folge_stopp(tour_id, idx + 1)
        return ergebnis

    def _folge_stopp(self, tour_id, idx) -> None:
        """Die Auswahl wandert MIT dem Stopp. Ohne das schiebt der zweite Klick auf „Runter“
        einen anderen Stopp – der alte Editor sprang bei jedem Schritt zurück."""
        if tour_id != self._aktuelle_tour_id():
            return
        if 0 <= idx < self.stopp_tabelle.rowCount():
            self.stopp_tabelle.setCurrentCell(idx, 0)

    def entfernen(self, tour_id, idx):
        tour = self._tour(tour_id)
        if tour is None or idx is None:
            return None
        ergebnis = self._ausfuehren(
            lambda: self.editor.stopp_entfernen(self.sol, tour_id, idx), [tour_id])
        if ergebnis is not None:
            self._nicht_zugeordnet.append(ergebnis)
            self._aktualisiere_ablage()
        return ergebnis

    def entfernen_mehrere(self, tour_id, idxs):
        """Mehrere Stopps in EINEM Schritt in die Ablage – ein Undo, eine Neuberechnung."""
        idxs = sorted({int(i) for i in idxs})
        if tour_id is None or not idxs:
            return None
        if len(idxs) == 1:
            ergebnis = self.entfernen(tour_id, idxs[0])
            return [ergebnis] if ergebnis is not None else None

        def _tun():
            # Absteigend entnehmen: dann verschieben sich die noch offenen Indizes nicht.
            raus = [self.editor.stopp_entfernen(self.sol, tour_id, i) for i in reversed(idxs)]
            return list(reversed(raus))
        ergebnis = self._ausfuehren(_tun, [tour_id])
        if ergebnis:
            self._nicht_zugeordnet.extend(ergebnis)
            self._aktualisiere_ablage()
        return ergebnis

    def umhaengen(self, von_tour_id, idx, nach_tour_id, ziel_idx):
        return self._ausfuehren(
            lambda: self.editor.stopp_umhaengen(self.sol, von_tour_id, idx, nach_tour_id, ziel_idx),
            [von_tour_id, nach_tour_id])

    def umhaengen_mehrere(self, von_tour_id, idxs, nach_tour_id, ziel_idx):
        """Die Geste: eine Handvoll Stopps von einer Tour in eine andere – als EIN Schritt.

        „Teile seiner Runde abgeben" heißt nie „ein Stopp". Ein Undo macht die ganze Geste
        rückgängig, und die Ketten beider Fahrer werden genau einmal neu gerechnet.
        """
        idxs = sorted({int(i) for i in idxs})
        if not idxs or von_tour_id is None or nach_tour_id is None:
            return None
        if von_tour_id == nach_tour_id:
            return self._ausfuehren(
                lambda: self._innerhalb(von_tour_id, idxs, int(ziel_idx)), [von_tour_id])

        def _tun():
            # Absteigend entnehmen (die kleineren Indizes bleiben gültig) und alle an DIESELBE
            # Zielposition einfügen: Dadurch steht die Gruppe im Ziel wieder in ihrer
            # ursprünglichen Reihenfolge.
            letzte = None
            for i in reversed(idxs):
                letzte = self.editor.stopp_umhaengen(
                    self.sol, von_tour_id, i, nach_tour_id, int(ziel_idx))
            return letzte
        return self._ausfuehren(_tun, [von_tour_id, nach_tour_id])

    def _innerhalb(self, tour_id, idxs, ziel_idx):
        """Reihenfolge innerhalb EINER Tour: die gewählten Stopps vor den Stopp an ziel_idx.

        Der Anker wird über die IDENTITÄT des Stopps gesucht, nicht über seinen Index: Nach dem
        Entnehmen stimmt kein Index mehr, und zwei Stopps können inhaltlich gleich aussehen.
        """
        tour = self._tour(tour_id)
        stopps = tour.get("stopps") or []
        bewegt = [stopps[i] for i in idxs]                 # in der Reihenfolge des Planers
        # Der Stopp, VOR den eingefügt wird – er darf selbst nicht mit umziehen. Das End-Depot
        # ist immer ein gültiger Anker, die Liste ist also nie leer.
        anker = next((stopps[j] for j in range(int(ziel_idx), len(stopps)) if j not in idxs),
                     None)
        for i in reversed(idxs):
            self.editor.stopp_entfernen(self.sol, tour_id, i)
        stopps = tour.get("stopps") or []
        if anker is None:
            neu = len(stopps) - 1
        else:
            neu = next((j for j, s in enumerate(stopps) if s is anker), len(stopps) - 1)
        neu = max(1, min(neu, len(stopps) - 1))
        for s in reversed(bewegt):
            self.editor.stopp_einfuegen(self.sol, tour_id, s, neu)
        return bewegt[-1]

    def einfuegen_aus_ablage(self, ablage_index, ziel_tour_id, ziel_idx):
        ergebnis = self.einfuegen_aus_ablage_mehrere([ablage_index], ziel_tour_id, ziel_idx)
        return ergebnis[0] if ergebnis else None

    def einfuegen_aus_ablage_mehrere(self, ablage_idxs, ziel_tour_id, ziel_idx):
        """Stopps aus der Ablage zurück in eine Tour – geprüft, BEVOR etwas angefasst wird.

        Eine Belieferung gehört zu EINER Runde. Sie in die Tour einer anderen Runde zu hängen
        hieße: Der Kunde bekommt seine 09:30-Lieferung um 06:30 – und die 09:30 gar nicht. In
        der Liste sieht das völlig unauffällig aus (gleicher Name, gleicher ref_key), deshalb
        wird es hier abgefangen und SICHTBAR abgelehnt.
        """
        idxs = sorted({int(i) for i in ablage_idxs
                       if 0 <= int(i) < len(self._nicht_zugeordnet)})
        if not idxs or ziel_tour_id is None:
            return None
        stopps = [self._nicht_zugeordnet[i] for i in idxs]
        grund = self._warum_nicht(stopps, ziel_tour_id)
        if grund:
            self._abgelehnt(grund)
            return None

        def _tun():
            raus = [self.editor.stopp_einfuegen(self.sol, ziel_tour_id, s, int(ziel_idx))
                    for s in reversed(stopps)]
            return list(reversed(raus))
        ergebnis = self._ausfuehren(_tun, [ziel_tour_id])
        if ergebnis:
            for i in reversed(idxs):
                self._nicht_zugeordnet.pop(i)
            self._aktualisiere_ablage()
        return ergebnis

    def fix_setzen(self, tour_id, idx, sekunden):
        return self._ausfuehren(
            lambda: self.editor.setze_fix_ankunft(self.sol, tour_id, idx, sekunden), [tour_id])

    def fix_leeren(self, tour_id, idx):
        return self._ausfuehren(
            lambda: self.editor.setze_fix_ankunft(self.sol, tour_id, idx, None), [tour_id])

    def notiz_setzen(self, tour_id, idx, text):
        return self._ausfuehren(
            lambda: self.editor.setze_notiz(self.sol, tour_id, idx, text), [])

    def undo(self) -> bool:
        if not self._undo:
            return False
        self.sol, self._nicht_zugeordnet, self._changed_touren = self._undo.pop()
        self._dirty = len(self._undo) > 0
        self._aktualisiere_alles()
        self._aktualisiere_ablage()
        return True

    def speichern(self):
        """Kern-Speichern ohne Dialoge: Backup + Schreiben, Undo-Stapel zurücksetzen.

        Die Ablage „Nicht zugeordnet“ wandert nach meta.nicht_zugeordnet. Ohne das verschwände
        ein entfernter, noch nicht wieder eingefügter Kunde beim Speichern ersatzlos aus
        tours.json – still, ohne Warnung. Die Exporter ignorieren das Feld; der Editor liest es
        beim nächsten Öffnen zurück in die Ablage.
        Die WARNUNG vor dem Speichern mit offener Ablage sitzt in _on_speichern()."""
        meta = self.sol.setdefault("meta", {})
        if self._nicht_zugeordnet:
            meta["nicht_zugeordnet"] = copy.deepcopy(self._nicht_zugeordnet)
        else:
            meta.pop("nicht_zugeordnet", None)
        backup = self.editor.speichere(self.sol, str(self.pfad))
        self._dirty = False
        self._undo.clear()
        self.gespeichert.emit()
        return backup

    def offene_ablage_text(self) -> str:
        """Warntext, wenn beim Speichern noch Kunden unzugeordnet sind ('' = alles zugeordnet)."""
        if not self._nicht_zugeordnet:
            return ""
        namen = ", ".join(s.get("name", s.get("ref_key", "?"))
                          for s in self._nicht_zugeordnet[:5])
        mehr = f" … (+{len(self._nicht_zugeordnet) - 5})" if len(self._nicht_zugeordnet) > 5 else ""
        return (f"{len(self._nicht_zugeordnet)} Stopp(s) liegen in „Nicht zugeordnet“ und werden "
                f"von keiner Tour angefahren:\n\n{namen}{mehr}\n\n"
                "Sie bleiben in der Datei gespeichert und stehen beim nächsten Öffnen des "
                "Editors wieder in der Ablage – ausgeliefert wird an sie aber nichts.\n\n"
                "Trotzdem speichern?")

    # ---- Prüfen, BEVOR etwas angefasst wird ---------------------------------- #
    def _warum_nicht(self, stopps: list, ziel_tour_id) -> str:
        """Warum diese Stopps NICHT in diese Tour dürfen ('' = sie dürfen).

        ERST PRÜFEN, DANN ANFASSEN. Die Prüfung selbst kommt aus dem Kern (dieselbe, die auch
        beim Einfügen greift) – hier wird sie nur vorgezogen, damit ein Fehlgriff eine
        sichtbare Absage bekommt statt einer halb ausgeführten Aktion.
        """
        ziel = self._tour(ziel_tour_id)
        if ziel is None:
            return f"Tour {ziel_tour_id} gibt es nicht mehr."
        gesehen = set()
        for s in stopps:
            key = s.get("ref_key")
            if s.get("stop_typ") == "kunde" and key in gesehen:
                return (f"{s.get('name') or key} ist zweimal in der Auswahl – derselbe Kunde "
                        f"kann in einer Runde nicht zweimal beliefert werden.")
            gesehen.add(key)
            try:
                self.editor._pruefe_passt_in_tour(ziel, s, ziel_tour_id)
            except ValueError as exc:
                zusatz = ""
                if s.get("runde") and ziel.get("runde") \
                        and int(s["runde"]) != int(ziel["runde"]):
                    zusatz = (f" Eine Tour aus Runde {int(s['runde'])} wählen "
                              f"(Filter „Runde“ links).")
                return f"{exc}{zusatz}"
        return ""

    def _drop_stopps(self, quell_tour_id, zeilen, ziel_tour_id, ziel_idx) -> None:
        """Eine Ziehbewegung ist angekommen: ein oder mehrere Stopps in eine Tour."""
        if ziel_tour_id is None or not zeilen:
            return
        quelle = self._tour(quell_tour_id)
        if quelle is None:
            return
        stopps = quelle.get("stopps") or []
        zeilen = [i for i in zeilen if 0 < i < len(stopps) - 1]
        if not zeilen:
            return
        if quell_tour_id != ziel_tour_id:
            grund = self._warum_nicht([stopps[i] for i in zeilen], ziel_tour_id)
            if grund:
                self._abgelehnt(grund)
                return
        if self.umhaengen_mehrere(quell_tour_id, zeilen, ziel_tour_id, ziel_idx) is None:
            return                     # der Kern hat abgelehnt – die Absage steht schon oben
        if quell_tour_id == ziel_tour_id:
            self._hinweis_ok(f"Reihenfolge in Tour {ziel_tour_id} geändert – die Zeiten sind "
                             f"neu gerechnet.")
        else:
            self._hinweis_ok(
                f"{len(zeilen)} Stopp(s) → Tour {ziel_tour_id}. Die Zeiten der betroffenen "
                f"Fahrer sind neu gerechnet.")

    def _on_in_ablage_gezogen(self, quell_tour_id, zeilen) -> None:
        self.entfernen_mehrere(quell_tour_id, zeilen)

    # ---- Meldungen: sichtbar, nicht im Log versenkt -------------------------- #
    def _abgelehnt(self, text: str) -> None:
        self._banner(f"✖  {text}", "crit")
        self._log(f"Abgelehnt: {text}")

    def _hinweis_ok(self, text: str) -> None:
        self._banner(f"✓  {text}", "ok")
        self._log(text)

    def _banner(self, text: str, art: str) -> None:
        farbe = design.f(art)
        grund = design.f("crit_soft" if art == "crit" else "warn_soft")
        if art == "ok":
            grund = design.f("info_soft")
        self.banner_hinweis.setStyleSheet(
            f"QLabel {{ background: {grund}; border: 1px solid {farbe}; "
            f"color: {design.f('fg')}; border-radius: 6px; padding: 6px 10px; "
            f"font-weight: 600; }}")
        self.banner_hinweis.setText(text)
        self.banner_hinweis.setVisible(True)

    # ---- Button-Handler ------------------------------------------------------ #
    def _on_runde_filter(self) -> None:
        if self._fuellt:
            return
        self._fuelle_touren_liste()

    def _on_tour_gewechselt(self, *_args) -> None:
        """Eine andere Arbeitstour: Stopptabelle, Zieltour-Vorschlag, Gantt und Karte ziehen mit."""
        if self._fuellt:
            return
        self._aktualisiere_stopp_tabelle()
        self._ziel_vorschlagen()
        self._aktualisiere_kopf()
        tid = self._aktuelle_tour_id()
        if tid is not None:
            self.zeitleiste.waehle(tid)
        self._stopp_auswahl_geaendert()
        self._karte_anfordern()

    def _on_ziel_gewechselt(self, *_args) -> None:
        if self._fuellt:
            return
        self._aktualisiere_ziel_tabelle()
        self._karte_anfordern()

    def _gantt_tour_gewaehlt(self, tour_id: int) -> None:
        """Klick im Gantt wählt dieselbe Tour in der Liste – eine Auswahl für alles.
        (Das Signal kommt bewusst NICHT synchron – siehe zeitleiste._auswahl_geaendert.)"""
        self.waehle_tour(int(tour_id))

    def _gantt_tour_umgehaengt(self, tour_id: int, fahrer_idx: int, fahrer_name: str) -> None:
        """Ein Tourblock wurde auf die Zeile eines anderen Fahrers gezogen."""
        befunde = self.tour_fahrer_setzen(int(tour_id), int(fahrer_idx), str(fahrer_name))
        if befunde is None:
            return
        text = (f"Tour {tour_id} fährt jetzt {fahrer_name}. Die Zeiten beider Fahrer sind neu "
                f"gerechnet.")
        if befunde:
            self._banner(f"⚠  {text} Der Schichtplan meldet jetzt {len(befunde)} Befund(e) – "
                         f"rechts nachlesen. Der Eingriff wurde nicht blockiert.", "crit")
            self._log(text)
        else:
            self._hinweis_ok(text)

    def _on_tour_fahrer(self) -> None:
        tid = self._aktuelle_tour_id()
        tour = self._tour(tid) if tid is not None else None
        if tour is None:
            QMessageBox.information(self, "Keine Tour gewählt",
                                    "Zuerst links die Tour wählen, die jemand anders "
                                    "fahren soll.")
            return
        kandidaten = self._fahrer_kandidaten(tour)
        if len(kandidaten) < 2:
            QMessageBox.information(self, "Kein anderer Fahrer",
                                    "Es gibt keinen zweiten Fahrer, dem diese Tour "
                                    "zugeteilt werden könnte.")
            return
        text = (f"Tour {tid} · Runde {tour.get('runde')} · "
                f"{_hhmm(tour.get('start_sek'))}–{_hhmm(tour.get('ende_sek'))} · "
                f"{self._kunden(tour)} Kunden · {_m_zu_km(tour.get('distanz_m', 0))}\n"
                f"fährt heute: {tour.get('fahrer') or '—'}")
        dlg = FahrerAuswahlDialog(self, kandidaten, text)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        idx, name = dlg.auswahl()
        if idx is None or idx == tour.get("fahrer_idx"):
            return
        self._gantt_tour_umgehaengt(tid, idx, name)

    def _on_tour_entfernen(self) -> None:
        tid = self._aktuelle_tour_id()
        if tid is None:
            return
        self.tour_entfernen(tid)

    def _on_hoch(self) -> None:
        self.hoch(self._aktuelle_tour_id(), self._aktuelle_stopp_idx())

    def _on_runter(self) -> None:
        self.runter(self._aktuelle_tour_id(), self._aktuelle_stopp_idx())

    def _on_entfernen(self) -> None:
        tid = self._aktuelle_tour_id()
        zeilen = self.stopp_tabelle.gewaehlte_zeilen()
        if tid is None or not zeilen:
            return
        entfernt = self.entfernen_mehrere(tid, zeilen)
        if entfernt:
            self._hinweis_ok(
                f"{len(entfernt)} Stopp(s) liegen jetzt in „Nicht zugeordnet“ – sie werden von "
                f"keiner Tour angefahren, bis sie wieder eingeplant sind.")

    def _on_verschieben(self) -> None:
        """Der Weg ohne Maus: die gewählten Stopps ans Ende der Zieltour."""
        tid, ziel = self._aktuelle_tour_id(), self._ziel_tour_id()
        zeilen = self.stopp_tabelle.gewaehlte_zeilen()
        if tid is None or ziel is None or not zeilen:
            return
        if ziel == tid:
            self._abgelehnt("Arbeitstour und Zieltour sind dieselbe Tour.")
            return
        self._drop_stopps(tid, zeilen, ziel, self._ende_index(ziel))

    def _on_zurueck(self) -> None:
        tid, ziel = self._aktuelle_tour_id(), self._ziel_tour_id()
        zeilen = self.ziel_tabelle.gewaehlte_zeilen()
        if tid is None or ziel is None or not zeilen:
            return
        if ziel == tid:
            return
        self._drop_stopps(ziel, zeilen, tid, self._ende_index(tid))

    def _ende_index(self, tour_id) -> int:
        """Position „ganz hinten, aber vor dem End-Depot“."""
        tour = self._tour(tour_id)
        return max(1, len(tour.get("stopps") or []) - 1) if tour else 1

    def _on_ablage_einfuegen(self) -> None:
        zeilen = self.liste_ablage.gewaehlte_zeilen()
        tid = self._aktuelle_tour_id()
        if not zeilen:
            self._abgelehnt("Zuerst einen Stopp in „Nicht zugeordnet“ markieren.")
            return
        if tid is None:
            self._abgelehnt("Zuerst links die Tour wählen, in die eingefügt werden soll.")
            return
        if self.einfuegen_aus_ablage_mehrere(zeilen, tid, self._ende_index(tid)):
            self._hinweis_ok(f"{len(zeilen)} Stopp(s) wieder in Tour {tid} eingeplant.")

    def _on_fix_setzen(self) -> None:
        tid, idx = self._aktuelle_tour_id(), self._aktuelle_stopp_idx()
        if tid is None or idx is None:
            return
        zeit = self.zeit_fix.time()
        sekunden = zeit.hour() * 3600 + zeit.minute() * 60 + zeit.second()
        self.fix_setzen(tid, idx, sekunden)

    def _on_fix_leeren(self) -> None:
        tid, idx = self._aktuelle_tour_id(), self._aktuelle_stopp_idx()
        if tid is None or idx is None:
            return
        self.fix_leeren(tid, idx)

    def _on_notiz_uebernehmen(self) -> None:
        tid, idx = self._aktuelle_tour_id(), self._aktuelle_stopp_idx()
        if tid is None or idx is None:
            return
        self.notiz_setzen(tid, idx, self.feld_notiz.text())

    def _on_undo(self) -> None:
        if not self.undo():
            self._log("Nichts rückgängig zu machen.")

    def _on_speichern(self) -> None:
        if not self._dirty:
            QMessageBox.information(self, "Speichern", "Keine ungespeicherten Änderungen.")
            return

        # HAT JEMAND ANDERS DIE DATEI GESCHRIEBEN, SEIT WIR SIE GELADEN HABEN?
        #
        # Der Editor hält die Routen im Speicher. Wird parallel ein Berechnungslauf fertig
        # (sieben Minuten sind lang), liegt danach eine ANDERE tours.json auf der Platte.
        # Speichern hieße: den frischen Plan mit unserem alten überschreiben. Das Backup fängt
        # ihn zwar auf – aber niemand hätte gesagt, dass hier gerade etwas überschrieben wird,
        # und im Backup-Ordner sucht keiner, der nicht weiß, dass er suchen muss.
        if self.editor.fremd_geaendert(self.sol, str(self.pfad)):
            antwort = QMessageBox.warning(
                self, "Die Routen wurden zwischenzeitlich neu geschrieben",
                "Seit dem Öffnen dieses Editors hat etwas anderes die Routen neu "
                "geschrieben – vermutlich ein Berechnungslauf.\n\n"
                "Speichern überschreibt diesen neuen Plan mit dem Stand aus dem Editor. Der "
                "neue wird gesichert, ist dann aber nicht mehr der aktuelle.\n\n"
                "Trotzdem speichern?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if antwort != QMessageBox.StandardButton.Yes:
                self._log("Speichern abgebrochen. Editor schließen und neu öffnen, um mit dem "
                          "aktuellen Plan weiterzuarbeiten.")
                return

        # Unzugeordnete Stopps sind kein Detail: Diese Kunden werden nicht beliefert.
        # Nie still speichern – der Planer muss es ausdrücklich bestätigen.
        warnung = self.offene_ablage_text()
        if warnung:
            antwort = QMessageBox.warning(
                self, "Kunden ohne Tour", warnung,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if antwort != QMessageBox.StandardButton.Yes:
                self._log("Speichern abgebrochen – Stopps in „Nicht zugeordnet“ zuerst einplanen.")
                return
        backup = self.speichern()
        self._log(f"Gespeichert. Backup: {backup}" if backup
                  else "Gespeichert (kein vorheriges Backup nötig – Datei war neu).")
        self._hinweis_ok("Gespeichert.")
        antwort = QMessageBox.question(
            self, "Exporte aktualisieren", "Karte/PDF/Auswertung jetzt aktualisieren?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes)
        if antwort == QMessageBox.StandardButton.Yes:
            self._exporte_starten()

    # ---- Exporte (Karte/Dashboard/PDF) nach dem Speichern --------------------- #
    def _exporte_starten(self) -> None:
        # Nur Touren, die es noch gibt: Eine aufgelöste leere Tour hat keine Geometrie mehr.
        vorhanden = {t.get("tour_id") for t in self.sol.get("touren") or []}
        geaendert = sorted(t for t in self._changed_touren
                           if t is not None and t in vorhanden)
        for tid in geaendert:
            _ok, meldung = self.editor.geometrie_neu(
                self.sol, tid, osrm_url=self.editor.osrm_url_host())
            if meldung:
                self._log(meldung)
        if geaendert:
            self.editor.speichere(self.sol, str(self.pfad))
            self._log("Geometrie aktualisiert und erneut gespeichert.")
        self._changed_touren.clear()
        output = self.repo / "output"
        agent = self.repo / "output-agent"
        self._export_queue = [
            ("Karte", [str(agent / "map_export.py"), "--input", str(self.pfad),
                      "--output", str(output / "karte.html")]),
            ("Auswertung", [str(agent / "dashboard_export.py"), "--input", str(self.pfad),
                            "--fahrzeuge", str(self.repo / "daten" / "fahrzeuge.csv"),
                            "--output", str(output / "dashboard.html")]),
            ("PDFs", [str(agent / "pdf_export.py"), "--input", str(self.pfad),
                     "--outdir", str(output)]),
        ]
        self._export_naechster()

    def _export_naechster(self) -> None:
        if not self._export_queue:
            self._log("Exporte abgeschlossen.")
            self.gespeichert.emit()
            return
        titel, args = self._export_queue.pop(0)
        self._log(f"▶ {titel} wird aktualisiert …")
        proc = QProcess(self)
        proc.setWorkingDirectory(str(self.repo))
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        proc.readyReadStandardOutput.connect(lambda p=proc: self._export_ausgabe(p))
        proc.finished.connect(lambda code, _status, t=titel: self._export_fertig(t, code))
        proc.errorOccurred.connect(
            lambda _e, t=titel: self._log(f"[FEHLER] {t}: Prozess konnte nicht gestartet werden"))
        self._export_proc = proc
        proc.start(sys.executable, args)

    def _export_ausgabe(self, proc: QProcess) -> None:
        roh = bytes(proc.readAllStandardOutput()).decode("utf-8", errors="replace")
        for zeile in roh.splitlines():
            if zeile.strip():
                self._log(f"  {zeile}")

    def _export_fertig(self, titel: str, code: int) -> None:
        if code == 0:
            self._log(f"✓ {titel} aktualisiert.")
        else:
            self._log(f"[FEHLER] {titel} fehlgeschlagen (Exit {code}).")
        self._export_proc = None
        self._export_naechster()

    # ---- Die Karte im Fenster ------------------------------------------------- #
    def _karte_anfordern(self) -> None:
        """Nicht bei jedem Klick sofort rendern – die Karte ist ein eigener Prozess."""
        if self.karte_view is None or not self.isVisible():
            return
        self._karte_timer.start(400)

    def _karte_bauen(self) -> None:
        if self.karte_view is None or not self.isVisible():
            return
        if self._karte_proc is not None \
                and self._karte_proc.state() != QProcess.ProcessState.NotRunning:
            self._karte_timer.start(400)     # es läuft noch eine – gleich nochmal versuchen
            return
        tids = [t for t in (self._aktuelle_tour_id(), self._ziel_tour_id()) if t is not None]
        tids = sorted(set(tids))
        if not tids:
            return
        self._karte_lauf += 1
        # Gerendert wird der AKTUELLE Stand – auch der ungespeicherte. Sonst zeigte die Karte
        # die Route von vor dem Eingriff, und der Planer prüfte seine Umplanung am alten Bild.
        stand = self._tmp / "stand.json"
        ziel = self._tmp / f"karte_{self._karte_lauf}.html"
        try:
            stand.write_text(json.dumps(self.sol, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            self._log(f"Karte: Zwischenstand nicht schreibbar ({exc})")
            return
        proc = QProcess(self)
        proc.setWorkingDirectory(str(self.repo))
        proc.finished.connect(
            lambda code, _status, p=ziel: self._karte_fertig(code, p))
        proc.errorOccurred.connect(lambda _e: self._log("Karte: Prozess nicht startbar."))
        self._karte_proc = proc
        proc.start(sys.executable, [
            str(self.repo / "output-agent" / "map_export.py"),
            "--input", str(stand), "--output", str(ziel),
            "--nur-touren", ",".join(str(t) for t in tids),
            "--titel", "Arbeitstour und Zieltour"])

    def _karte_fertig(self, code: int, pfad: Path) -> None:
        self._karte_proc = None
        if code != 0 or not pfad.exists():
            self._log("Karte konnte nicht gezeichnet werden.")
            return
        # Jeder Lauf schreibt eine EIGENE Datei: Lädt man dieselbe URL erneut, zeigt
        # QtWebEngine seinen Zwischenspeicher – die Karte bliebe auf dem alten Stand stehen.
        self.karte_view.load(QUrl.fromLocalFile(str(pfad)))

    # ---- Anzeige aktualisieren ------------------------------------------------ #
    def _hat_ungeprueft_touren(self) -> bool:
        return any(t.get("zeiten_ungeprueft") for t in self.sol.get("touren", []) or [])

    def _aktualisiere_alles(self) -> None:
        self._verletzungen = self.editor.pruefe(self.sol, self._sync_ziele)
        self._fuelle_touren_liste()
        self._fuelle_ziel_combo()
        self._aktualisiere_stopp_tabelle()
        self._aktualisiere_ziel_tabelle()
        self._aktualisiere_kopf()
        self._aktualisiere_befunde()
        self._aktualisiere_ablage()
        self.banner_osrm.setVisible(self._hat_ungeprueft_touren())
        self._gantt_neu()
        self._karte_anfordern()

    def _gantt_neu(self) -> None:
        self.zeitleiste.setze_loesung(
            self.sol, self._aktuelle_tour_id(), fahrer=self._fahrer_zuordnung() or None)

    def _runden(self) -> list:
        return sorted({int(t["runde"]) for t in (self.sol.get("touren") or [])
                       if t.get("runde")})

    def _fuelle_touren_liste(self) -> None:
        vorher = self._aktuelle_tour_id()
        tour_level: dict = {}
        for b in self._verletzungen:
            if b["stopp_seq"] is None and b["tour_id"] is not None:
                tour_level.setdefault(b["tour_id"], []).append(b)

        self._fuellt = True
        try:
            # Der Rundenfilter kennt nur die Runden, die es auch gibt.
            gewaehlte_runde = self.combo_runde.currentData()
            self.combo_runde.clear()
            self.combo_runde.addItem("Alle Runden", None)
            for r in self._runden():
                self.combo_runde.addItem(f"Runde {r}", r)
            pos = self.combo_runde.findData(gewaehlte_runde)
            self.combo_runde.setCurrentIndex(max(0, pos))
            filter_runde = self.combo_runde.currentData()

            self.touren_liste.clear()
            for t in self.sol.get("touren", []) or []:
                if filter_runde is not None and int(t.get("runde") or 0) != int(filter_runde):
                    continue
                tid = t.get("tour_id")
                # Runde und Fahrer gehören in die ERSTE Zeile: Im Runden-Modell fährt ein Mensch
                # mehrere Touren, und ohne beides ist eine Tour nicht identifizierbar.
                kopf = f"Tour {tid}"
                if t.get("runde"):
                    kopf += f" · Runde {t['runde']}"
                if t.get("fahrer"):
                    kopf += f" · {t['fahrer']}"
                text = (f"{kopf}\n"
                        f"{t.get('vehicle_name', '?')} · "
                        f"{_hhmm(t.get('start_sek'))}–{_hhmm(t.get('ende_sek'))}\n"
                        f"{_dauer_hm(t.get('dauer_sek', 0))} h · "
                        f"{_m_zu_km(t.get('distanz_m', 0))} · {self._kunden(t)} Kunden")
                warnungen = tour_level.get(tid, [])
                if warnungen:
                    text += f"\n⚠ {len(warnungen)} Hinweis(e)"
                if self._kunden(t) == 0:
                    text += "\n(leer – kann entfernt werden)"
                item = QListWidgetItem(text)
                pix = QPixmap(12, 12)
                pix.fill(QColor(t.get("farbe", "#888888")))
                item.setIcon(QIcon(pix))
                item.setData(Qt.ItemDataRole.UserRole, tid)
                if warnungen:
                    item.setForeground(design.qcolor("crit"))
                self.touren_liste.addItem(item)

            item = self._finde_tour_item(vorher)
            if item is not None:
                self.touren_liste.setCurrentItem(item)
            elif self.touren_liste.count():
                self.touren_liste.setCurrentRow(0)
        finally:
            self._fuellt = False

    def _fuelle_ziel_combo(self) -> None:
        vorher = self._ziel_tour_id()
        self._fuellt = True
        try:
            self.combo_ziel.clear()
            for tid, label, _n in self._touren_optionen():
                self.combo_ziel.addItem(label, tid)
            pos = self.combo_ziel.findData(vorher)
            self.combo_ziel.setCurrentIndex(pos if pos >= 0 else -1)
        finally:
            self._fuellt = False
        if self._ziel_tour_id() is None:
            self._ziel_vorschlagen()

    def _ziel_vorschlagen(self) -> None:
        """Eine Zieltour DERSELBEN Runde vorschlagen – in eine andere kann ein Stopp nicht.

        Bleibt die bisherige Zieltour in derselben Runde, bleibt sie stehen: Wer nacheinander
        zehn Stopps von Tour 4 nach Tour 7 zieht, will nicht nach jedem Stopp neu einstellen.
        """
        arbeit = self._tour(self._aktuelle_tour_id())
        if arbeit is None:
            return
        runde = arbeit.get("runde")
        aktuell = self._tour(self._ziel_tour_id())
        if aktuell is not None and aktuell is not arbeit \
                and (not runde or aktuell.get("runde") == runde):
            return
        passend = [t for t in self.sol.get("touren") or []
                   if t is not arbeit and (not runde or t.get("runde") == runde)]
        if not passend:
            return
        pos = self.combo_ziel.findData(passend[0].get("tour_id"))
        if pos >= 0:
            self._fuellt = True
            self.combo_ziel.setCurrentIndex(pos)
            self._fuellt = False
            self._aktualisiere_ziel_tabelle()

    def _aktualisiere_kopf(self) -> None:
        tour = self._tour(self._aktuelle_tour_id())
        if tour is None:
            self.label_kopf.setText("Keine Tour gewählt.")
            return
        teile = [f"Tour {tour.get('tour_id')}"]
        if tour.get("runde"):
            teile.append(f"Runde {tour['runde']}")
        if tour.get("fahrer"):
            teile.append(str(tour["fahrer"]))
        teile.append(str(tour.get("vehicle_name") or "?"))
        teile.append(f"{_hhmm(tour.get('start_sek'))}–{_hhmm(tour.get('ende_sek'))}")
        teile.append(f"{self._kunden(tour)} Belieferungen")
        teile.append(_m_zu_km(tour.get("distanz_m", 0)))

        # Die LUFT im Fenster: Von der letzten Lieferung bis zur Frist. Genau dort passt ein
        # außerplanmäßiger Kunde noch hinein – die Zahl, nach der der Planer sucht.
        frist = self._frist(tour.get("runde"))
        letzte = None
        for s in reversed(tour.get("stopps") or []):
            if s.get("stop_typ") != "depot" and s.get("ankunft_sek") is not None:
                letzte = int(s["ankunft_sek"])
                break
        if frist is not None and letzte is not None:
            if frist >= letzte:
                teile.append(f"Luft im Fenster: {(frist - letzte) // 60} min")
            else:
                teile.append(f"⚠ {(letzte - frist) // 60} min über der Zusage")
        self.label_kopf.setText(" · ".join(teile))

    def _aktualisiere_stopp_tabelle(self, *_args) -> None:
        self._fuelle_stopp_tabelle(self.stopp_tabelle, self._aktuelle_tour_id())
        self._stopp_auswahl_geaendert()

    def _aktualisiere_ziel_tabelle(self) -> None:
        self._fuelle_stopp_tabelle(self.ziel_tabelle, self._ziel_tour_id())

    def _fuelle_stopp_tabelle(self, tabelle: StoppTabelle, tour_id) -> None:
        tabelle.tour_id = tour_id
        tour = self._tour(tour_id) if tour_id is not None else None
        stopps = (tour or {}).get("stopps") or []

        row_meldungen: dict = {}
        for b in self._verletzungen:
            if b["tour_id"] == tour_id and b["stopp_seq"] is not None:
                row_meldungen.setdefault(b["stopp_seq"], []).append(b)

        tabelle.setRowCount(0)
        tabelle.setRowCount(len(stopps))
        for r, s in enumerate(stopps):
            typ = s.get("stop_typ", "")
            fix = s.get("ankunft_fix_sek")
            zusage = s.get("zf_bis_sek")
            ankunft = s.get("ankunft_sek")
            werte = [                       # Reihenfolge = STOPP_SPALTEN
                str(s.get("seq", "")),
                f"{TYP_SYMBOL.get(typ, '?')} {TYP_DEUTSCH.get(typ, typ)}",
                str(s.get("name", "")),
                _hhmm(ankunft),
                _hhmm(zusage) if zusage is not None else "",
                _hhmm(fix) if fix is not None else "",
                str(s.get("notiz", "")),
                str(s.get("adresse", "")),
            ]
            meldungen = row_meldungen.get(s.get("seq"))
            # Eine gerissene Zusage ist kein Detail – sie färbt die Zeile.
            gerissen = (zusage is not None and ankunft is not None
                        and int(ankunft) > int(zusage))
            for c, wert in enumerate(werte):
                item = QTableWidgetItem(wert)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if typ == "depot":
                    # Depots sind unbeweglich – das muss man SEHEN, bevor man daran zieht.
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDragEnabled)
                    item.setForeground(design.qcolor("fg_faint"))
                if meldungen or gerissen:
                    item.setBackground(QBrush(design.qcolor("crit_soft")))
                    tipps = [m["text"] for m in (meldungen or [])]
                    if gerissen:
                        tipps.insert(0, f"Zusage gerissen: geliefert {_hhmm(ankunft)}, "
                                        f"zugesagt bis {_hhmm(zusage)}.")
                    item.setToolTip("\n".join(tipps))
                tabelle.setItem(r, c, item)

    def _stopp_auswahl_geaendert(self) -> None:
        tid = self._aktuelle_tour_id()
        idx = self._aktuelle_stopp_idx()
        tour = self._tour(tid) if tid is not None else None
        stopps = (tour or {}).get("stopps") or []
        stopp = stopps[idx] if (idx is not None and idx < len(stopps)) else None
        beweglich = stopp is not None and stopp.get("stop_typ") != "depot"
        gewaehlt = self.stopp_tabelle.gewaehlte_zeilen()
        n = len(stopps)

        # Hoch/Runter an den Rändern des beweglichen Bereichs aus (im Kern ohnehin ein No-op).
        self.btn_hoch.setEnabled(beweglich and idx > 1)
        self.btn_runter.setEnabled(beweglich and idx < n - 2)
        self.btn_verschieben.setEnabled(bool(gewaehlt) and self._ziel_tour_id() not in (None, tid))
        self.btn_entfernen.setEnabled(bool(gewaehlt))
        for btn in (self.btn_fix_setzen, self.btn_fix_leeren):
            btn.setEnabled(beweglich)
        self.zeit_fix.setEnabled(beweglich)
        self.feld_notiz.setEnabled(stopp is not None)
        self.btn_notiz_uebernehmen.setEnabled(stopp is not None)
        # Nur eine Tour OHNE Stopps darf aufgelöst werden – sonst verschwänden Kunden.
        self.btn_tour_entfernen.setEnabled(tour is not None and n <= 2)
        self.btn_tour_fahrer.setEnabled(tour is not None)

        if stopp is not None:
            fix = stopp.get("ankunft_fix_sek")
            self.zeit_fix.setTime(QTime(0, 0).addSecs(int(fix)) if fix is not None
                                  else QTime(0, 0))
            self.feld_notiz.setText(stopp.get("notiz", ""))
        else:
            self.feld_notiz.clear()

    def _aktualisiere_befunde(self) -> None:
        """Der Befund-Streifen: was der Plan JETZT meldet – nach dem letzten Eingriff.

        Zwei Quellen, eine Liste: der Schichtplan (kann ein Mensch das fahren?) und die
        Verletzungen der Lösung (Zeitfenster, fixe Zeiten, ungerechnete Zeiten).
        """
        self.liste_verletzungen.clear()
        schicht = list((self.sol.get("meta") or {}).get("schichtplan_befunde") or [])
        for text in schicht:
            item = QListWidgetItem(f"👤 {text}")
            item.setForeground(design.qcolor("crit"))
            self.liste_verletzungen.addItem(item)
        for b in self._verletzungen:
            item = QListWidgetItem(b["text"])
            item.setForeground(design.qcolor(
                "warn" if b["typ"] == "zeiten_ungeprueft" else "crit"))
            self.liste_verletzungen.addItem(item)

        gesamt = len(schicht) + len(self._verletzungen)
        if gesamt == 0:
            self.label_verletzungen.setText("✓ Keine Befunde – der Plan ist so fahrbar.")
            self.label_verletzungen.setStyleSheet(
                f"color: {design.f('ok')}; font-weight: 700;")
        else:
            self.label_verletzungen.setText(
                f"⚠ {gesamt} Befund(e) – rechts im Klartext. Nichts ist blockiert; die "
                f"Befunde sind zu bewerten.")
            self.label_verletzungen.setStyleSheet(
                f"color: {design.f('crit')}; font-weight: 700;")

        meta = self.sol.get("meta") or {}
        touren = self.sol.get("touren") or []
        km = sum(t.get("distanz_m") or 0 for t in touren) / 1000.0
        belieferungen = sum(self._kunden(t) for t in touren)
        fahrer = meta.get("fahrer_anzahl")
        self.label_plan.setText(
            (f"{fahrer} Fahrer · " if fahrer else "")
            + f"{len(touren)} Touren · {belieferungen} Belieferungen · "
            + f"{km:,.0f} km".replace(",", "."))

    def _aktualisiere_ablage(self) -> None:
        self.liste_ablage.clear()
        for s in self._nicht_zugeordnet:
            # Die Runde MUSS dabeistehen: Ein Kunde mit bedarf 3 steht dreimal in der Lösung –
            # mit demselben ref_key. Ohne sie stünden hier drei identische Zeilen, und niemand
            # wüsste, welche Belieferung er gerade vor sich hat.
            self.liste_ablage.addItem(
                f"{s.get('name', '?')} ({s.get('ref_key', '?')})"
                + (f" · Runde {int(s['runde'])}" if s.get("runde") else ""))
        n = len(self._nicht_zugeordnet)
        self.gruppe_ablage.setTitle(f"Nicht zugeordnet ({n})")
        self.gruppe_ablage.setStyleSheet(
            f"QGroupBox::title {{ color: {design.f('crit')}; }}" if n else "")

    # ---- Logging ---------------------------------------------------------- #
    def _log(self, text: str) -> None:
        self.log.appendPlainText(text)

    # ---- Schließen ---------------------------------------------------------- #
    def closeEvent(self, event) -> None:   # noqa: N802 – Qt-Signatur
        if self._dirty:
            antwort = QMessageBox.question(
                self, "Ungespeicherte Änderungen",
                "Es gibt ungespeicherte Änderungen. Wirklich schließen, ohne zu speichern?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if antwort != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        for proc in (self._export_proc, self._karte_proc):
            if proc is not None and proc.state() != QProcess.ProcessState.NotRunning:
                proc.kill()
                proc.waitForFinished(3000)
        shutil.rmtree(self._tmp, ignore_errors=True)   # nur die eigene Zwischenablage
        super().closeEvent(event)


if __name__ == "__main__":
    # Manueller Testlauf: python3 gui/routen_editor.py
    from PySide6.QtWidgets import QApplication
    REPO = Path(__file__).resolve().parent.parent
    app = QApplication(sys.argv)
    design.anwenden(app)
    dlg = RoutenEditorDialog(REPO)
    dlg.show()
    raise SystemExit(app.exec())
