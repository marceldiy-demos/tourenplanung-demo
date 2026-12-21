# gui/hilfe.py – Bedienungsanleitung als eigenes GUI-Fenster (im App-Design).
# Links Navigationsleiste, rechts der Text (mit eingebetteten Screenshots).
import re
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPalette, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QSplitter,
    QTextBrowser,
    QVBoxLayout,
)

import hilfe_inhalt


class HilfeFenster(QDialog):
    """Nicht-modales Hilfefenster: Navigationsleiste (links) + Textanzeige (rechts)."""

    def __init__(self, repo_wurzel, parent=None):
        super().__init__(parent)
        self.repo = Path(repo_wurzel)
        self.screens = self.repo / "video" / "assets" / "screens"

        self.setWindowTitle("OpenTour – Hilfe")
        self.resize(1060, 750)
        self.setMinimumSize(760, 520)

        akz, _ = self._akzent()
        wurzel = QVBoxLayout(self)

        kopf = QLabel("❓  Bedienungsanleitung")
        kopf.setStyleSheet("font-size: 18px; font-weight: 800; padding: 4px 2px 8px;")
        wurzel.addWidget(kopf)

        split = QSplitter(Qt.Orientation.Horizontal)
        # Die Navigation darf nicht wegschiebbar sein – sonst ist die Anleitung ohne
        # Inhaltsverzeichnis, und man kommt an keine andere Seite mehr.
        split.setChildrenCollapsible(False)
        split.setHandleWidth(6)

        self.nav = QListWidget()
        self.nav.setMinimumWidth(200)
        self.nav.setMaximumWidth(280)
        self.nav.setStyleSheet(
            "QListWidget { border: 1px solid rgba(128,128,128,0.35); border-radius: 8px; "
            "padding: 6px; outline: 0; }"
            "QListWidget::item { padding: 8px 10px; border-radius: 6px; }"
            f"QListWidget::item:selected {{ background: {akz}; color: white; }}"
        )
        for s in hilfe_inhalt.SEKTIONEN:
            self.nav.addItem(s["titel"])
        split.addWidget(self.nav)

        self.browser = QTextBrowser()
        # Alle Klicks selbst behandeln: interne Anker (#kapitel-id) schalten die Sektion um,
        # externe Links öffnet der Browser. So funktionieren Inhaltsverzeichnis-Sprungmarken
        # trotz seitenweiser Anzeige (jede Sektion wird einzeln in den Browser gesetzt).
        self.browser.setOpenLinks(False)
        self.browser.setOpenExternalLinks(False)
        self.browser.anchorClicked.connect(self._anker_klick)
        self.browser.setSearchPaths([str(self.screens)])
        self.browser.document().setDefaultStyleSheet(self._css())
        self.browser.setStyleSheet(
            "QTextBrowser { border: 1px solid rgba(128,128,128,0.35); border-radius: 8px; "
            "padding: 8px 14px; }"
        )
        split.addWidget(self.browser)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([240, 820])
        wurzel.addWidget(split, 1)

        fuss = QHBoxLayout()
        hinweis = QLabel("© 2026 MarcelDIY")
        hinweis.setStyleSheet("color: gray; font-size: 12px;")
        fuss.addWidget(hinweis)
        fuss.addStretch(1)
        btn_html = QPushButton("Druckversion (HTML) öffnen")
        btn_html.setToolTip("Öffnet die Anleitung als HTML-Seite zum Drucken/Teilen")
        btn_html.clicked.connect(self._oeffne_html)
        fuss.addWidget(btn_html)
        btn_zu = QPushButton("Schließen")
        btn_zu.clicked.connect(self.close)
        fuss.addWidget(btn_zu)
        wurzel.addLayout(fuss)

        # Anker-Register: Anker-ID (Sektion, id="…" oder name="…") -> Sektionszeile.
        # Damit findet ein Klick auf #kapitel-id die richtige Sektion, auch bei
        # Unter-Ankern innerhalb von Anhang A.
        self._anker = {}
        for i, s in enumerate(hilfe_inhalt.SEKTIONEN):
            self._anker[s["id"]] = i
            for m in re.finditer(r'(?:id|name)="([^"]+)"', s["html"]):
                self._anker.setdefault(m.group(1), i)

        self.nav.currentRowChanged.connect(self._zeige)
        self.nav.setCurrentRow(0)

    # ---- Darstellung ----
    def _akzent(self):
        app = QApplication.instance()
        dunkel = app is not None and app.palette().color(
            QPalette.ColorRole.Window).lightness() < 128
        return ("#3987e5" if dunkel else "#2a78d6"), dunkel

    def _css(self) -> str:
        akz, dunkel = self._akzent()
        if dunkel:
            fg, sub, code, line = "#e9edf5", "#a9b6c9", "#1b2434", "#2c3342"
            deut = "#16263b"
        else:
            fg, sub, code, line = "#1a1a1a", "#555555", "#f4f6f9", "#e2e2e2"
            deut = "#eaf2fd"
        return (
            f"body {{ color:{fg}; font-size:14px; line-height:1.55; }}"
            f"h2 {{ color:{akz}; font-size:21px; margin:2px 0 12px; }}"
            f"h3 {{ font-size:16px; margin:18px 0 4px; }}"
            f"p,li {{ color:{fg}; }}"
            f"a {{ color:{akz}; }}"
            f"code {{ background:{code}; }}"
            f"pre {{ background:{code}; padding:10px 12px; }}"
            f"th,td {{ border:1px solid {line}; padding:6px 9px; }}"
            f"th {{ background:{code}; }}"
            # Deutungs-Box („So liest du das“) und Formel-Block – als einzellige Tabelle,
            # weil QTextBrowser Hintergrund/Rand nur auf Tabellenzellen zuverlässig zeichnet.
            f".deutung {{ background:{deut}; }}"
            f".formel {{ background:{code}; font-size:15px; }}"
            f".cap {{ color:{sub}; font-size:12px; margin-top:4px; }}"
            f".klein {{ color:{sub}; font-size:12px; }}"
        )

    def _img(self, name: str, caption: str) -> str:
        p = self.screens / name
        if not p.exists():
            return f'<p class="klein">[Screenshot fehlt: {name}]</p>'
        pm = QPixmap(str(p))
        if pm.isNull() or pm.width() == 0:
            return f'<p class="klein">[Bild nicht ladbar: {name}]</p>'
        w = min(700, pm.width())
        h = int(pm.height() * w / pm.width())
        cap = f'<div class="cap">{caption}</div>' if caption else ""
        return f'<p><img src="{name}" width="{w}" height="{h}">{cap}</p>'

    def _deutung(self, text: str) -> str:
        """Deutungs-Box „So liest du das“ (einzellige Tabelle, damit Qt sie einfärbt)."""
        return ('<table class="hbox" width="100%" cellspacing="0"><tr>'
                f'<td class="deutung">💡 <b>So liest du das:</b> {text}</td></tr></table>')

    def _formel(self, ausdruck: str) -> str:
        """Hervorgehobener Formel-/Rechenblock (zentriert, einzellige Tabelle)."""
        return ('<table class="hbox" width="100%" cellspacing="0"><tr>'
                f'<td class="formel" align="center">{ausdruck}</td></tr></table>')

    def _zeige(self, row: int) -> None:
        if 0 <= row < len(hilfe_inhalt.SEKTIONEN):
            html = hilfe_inhalt.expandiere(
                hilfe_inhalt.SEKTIONEN[row]["html"], self._img,
                self._deutung, self._formel)
            self.browser.setHtml(html)
            self.browser.verticalScrollBar().setValue(0)

    def _anker_klick(self, url) -> None:
        """Klick auf einen Link: interne Anker (#id) schalten die Sektion um und scrollen
        dorthin; externe Links öffnet der Standardbrowser."""
        if url.scheme() in ("http", "https", "mailto"):
            QDesktopServices.openUrl(url)
            return
        frag = url.fragment() or url.toString().lstrip("#")
        row = self._anker.get(frag)
        if row is None:
            return
        if row != self.nav.currentRow():
            self.nav.setCurrentRow(row)      # löst _zeige aus (setzt die Sektion neu)
        self.browser.scrollToAnchor(frag)

    def _oeffne_html(self) -> None:
        ziel = self.repo / "docs" / "bedienungsanleitung.html"
        if ziel.exists():
            # QDesktopServices statt „xdg-open“: das gibt es nur unter Linux.
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(ziel)))
