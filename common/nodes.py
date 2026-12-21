# common/nodes.py – Kanonische Node-Keys für Matrix und Solver.
# Physische Punkte: Depot, Kunden, Sync-Punkte. Split-Kunden und Sync-Punkte
# werden im Solver zu mehreren Routing-Knoten AN DERSELBEN physischen Stelle
# (gleicher Matrix-Eintrag) – die Keys hier adressieren die physische Stelle.

DEPOT_KEY = "depot"


def customer_key(cid: int) -> str:
    return f"c:{cid}"


def sync_key(sid: int) -> str:
    return f"s:{sid}"


def parse_key(key: str):
    """('depot', None) | ('kunde', id) | ('sync', id)."""
    if key == DEPOT_KEY:
        return ("depot", None)
    typ, _, num = key.partition(":")
    if typ == "c":
        return ("kunde", int(num))
    if typ == "s":
        return ("sync", int(num))
    raise ValueError(f"Unbekannter Node-Key: {key!r}")


def hhmm(sekunden_ab_mitternacht: int) -> str:
    """Sekunden ab Mitternacht → 'HH:MM' (für Anzeige in Karte/PDF)."""
    s = int(sekunden_ab_mitternacht) % 86400
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}"


def hhmm_sek(text) -> int | None:
    """Gegenstück zu hhmm(): 'HH:MM' → Sekunden ab Mitternacht.

    Leer/None/unlesbar → None (= „keine Bedingung“). Das ist Absicht: Zeitfenster und
    Anker sind optional, und ein Tippfehler in einer CSV-Zelle darf keinen Lauf sprengen,
    sondern muss als „nicht gesetzt“ durchgehen (der Aufrufer warnt).

    Erlaubt sind 'HH:MM', 'H:MM' und 'HH:MM:SS'. '24:00' wird als Tagesende (86400)
    akzeptiert – ein Zeitfenster 'bis 24:00' ist eine sinnvolle Eingabe.
    """
    if text is None:
        return None
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        wert = int(text)
        return wert if 0 <= wert <= 86400 else None
    s = str(text).strip()
    if not s:
        return None
    teile = s.split(":")
    if len(teile) not in (2, 3):
        return None
    try:
        stunde = int(teile[0])
        minute = int(teile[1])
        sekunde = int(teile[2]) if len(teile) == 3 else 0
    except ValueError:
        return None
    if not (0 <= minute < 60 and 0 <= sekunde < 60):
        return None
    gesamt = stunde * 3600 + minute * 60 + sekunde
    if not (0 <= gesamt <= 86400):
        return None
    return gesamt
