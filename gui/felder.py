# gui/felder.py – Eingabefelder, die das Mausrad NICHT anfassen dürfen.
#
# TEUER GELERNT (13.07.2026, an EINEM Abend gleich dreimal):
#
#   * In der .env standen Rundenzeiten, die niemand gesetzt hatte (R2 ab 09:45 statt 09:30).
#     Runde 2 ist der Engpass des Plans → **zwei Fahrer mehr, gut 200 km weiter.**
#   * In daten/kunden.csv stand bei Kunde 100001 ein `split = ja`, das niemand gesetzt hatte.
#   * Im Screenshot des Nutzers stand als Depot-Längengrad **13,45** statt 13,40 – das Depot,
#     an dem JEDE Tour beginnt und endet, vier Kilometer daneben.
#
# Die Ursache ist immer dieselbe Qt-Voreinstellung:
#
#   > Ein QSpinBox / QDoubleSpinBox / QTimeEdit / QComboBox verarbeitet Mausrad-Ereignisse,
#   > SOBALD DER ZEIGER DARÜBER STEHT – ohne Klick, ohne Fokus.
#
# Die Bereiche „Zusagen“ und „Einstellungen“ sind QScrollAreas, die Stammdaten sind lange
# Tabellen. Wer mit dem Rad durch die Seite scrollt und dabei über ein Feld fährt, verstellt es
# lautlos. Das automatische Speichern schreibt es weg, und der nächste Lauf rechnet damit.
#
# Diese Widgets nehmen das Rad NUR an, wenn sie den Fokus haben (also nach einem Klick ins
# Feld). Sonst reichen sie es an den Scrollbereich weiter – wo es hingehört.
#
# WICHTIG: Ein totes Feld wäre schlimmer als das Problem. Die Tests prüfen deshalb BEIDES –
# dass das Rad ohne Fokus nichts tut UND dass es mit Fokus wirkt.
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QSpinBox, QTimeEdit


class _KeinRad:
    """Mischklasse: Mausrad wirkt erst nach einem Klick ins Feld."""

    def wheelEvent(self, ereignis):   # noqa: N802 – Qt-Signatur
        if self.hasFocus():
            super().wheelEvent(ereignis)
        else:
            ereignis.ignore()


class ZeitFeld(_KeinRad, QTimeEdit):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)


class ZahlFeld(_KeinRad, QSpinBox):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)


class KommaFeld(_KeinRad, QDoubleSpinBox):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)


class AuswahlFeld(_KeinRad, QComboBox):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
