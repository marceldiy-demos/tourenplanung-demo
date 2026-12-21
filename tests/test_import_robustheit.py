#!/usr/bin/env python3
"""Test zum Audit-Fund: nicht-numerische Werte in Zahlenfeldern der Importdateien
(kunden.csv: bedarf/split_teil1/split_teil2, uebergabepunkte.csv: menge) ließen den
KOMPLETTEN Import mit unbehandeltem ValueError abstürzen (int(float('zehn'))), statt
wie beim Geocoding-Fehlerfall nur den Datensatz zu warnen und weiterzulaufen.

Seit dem Runden-Umbau (13.07.2026) kommt eine zweite, schärfere Forderung dazu: ``bedarf``
zählt die BELIEFERUNGEN PRO TAG (1…MAX_RUNDEN), keine Menge. Der alte Default 0 hieße
„dieser Kunde fährt in KEINER Runde" – er verschwände lautlos aus dem Plan, ohne je unter
„Nicht zugeordnet" aufzutauchen. Deshalb: Default 1, und JEDER Ersatz muss WARNEN (``_int``
schweigt bei einem LEEREN Feld – genau daran sind die Wagen mit Kapazität 0 jahrelang
vorbeigelaufen). Die Fahrzeug-Kapazität gibt es nicht mehr.

Reine Funktionslogik – kein Docker/DB nötig (psycopg wird bei Fehlen gestubbt,
analog tests/test_coverage.py). Läuft auf dem Host:

    python3 tests/test_import_robustheit.py

Exitcode 0 = alle Tests grün, sonst 1.
"""
import os
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _REPO)
sys.path.insert(0, os.path.join(_REPO, "data-agent"))

# psycopg ist auf dem Host nicht installiert (common.db importiert es nur für den
# echten DB-Zugriff, den dieser Test per Fake-Connection sowieso nicht braucht).
try:
    import psycopg  # noqa: F401
except ModuleNotFoundError:
    import types
    sys.modules["psycopg"] = types.ModuleType("psycopg")

import excel_importer as ei  # noqa: E402

_fehler = []


def check(bedingung, name):
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


# --- Fake-DB: nur so viel, wie importiere() braucht (execute/fetchone/commit) ---

class _FakeCursor:
    def __init__(self):
        self._next_id = 0
        self.statements = []

    def execute(self, sql, params=None):
        self.statements.append((sql, params))

    def fetchone(self):
        self._next_id += 1
        return (self._next_id,)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeConn:
    def __init__(self):
        self.cur = _FakeCursor()
        self.committed = False
        self.closed = False

    def cursor(self):
        return self.cur

    def commit(self):
        self.committed = True

    def close(self):
        self.closed = True


def _fake_importiere_umgebung(monkey_conn):
    """dbmod.connect()/apply_schema() im excel_importer-Modul durch Fakes ersetzen."""
    ei.dbmod.connect = lambda *a, **kw: monkey_conn
    ei.dbmod.apply_schema = lambda conn: None


def test_int_faengt_nicht_numerischen_text_ab():
    """Regression: _int('zehn') stürzte früher mit ValueError statt Default zu liefern."""
    warnungen = []
    ergebnis = ei._int("zehn", 0, feld="bedarf", bezug="Kunde 'K1'", warnungen=warnungen)
    check(ergebnis == 0, "_int('zehn') liefert Default 0 statt Exception")
    check(len(warnungen) == 1, "genau eine Warnung erzeugt")
    check("bedarf" in warnungen[0] and "K1" in warnungen[0] and "zehn" in warnungen[0],
          "Warnung nennt Spalte, Kundenbezug und Rohwert")


def test_int_ohne_warnungen_liste_stuerzt_trotzdem_nicht_ab():
    check(ei._int("fünf", 3) == 3, "_int ohne warnungen-Liste liefert weiterhin Default")


def test_int_gueltige_werte_unveraendert():
    check(ei._int("10") == 10, "_int('10') -> 10")
    check(ei._int("10.0") == 10, "_int('10.0') -> 10 (float-Zwischenschritt bleibt erhalten)")
    check(ei._int("") is None, "_int('') -> None (Default)")
    check(ei._int(None, 5) == 5, "_int(None) -> Default")


def test_float_faengt_nicht_numerischen_text_ab():
    warnungen = []
    ergebnis = ei._float("weit_weg", feld="lat", bezug="Kunde 'K2'", warnungen=warnungen)
    check(ergebnis is None, "_float('weit_weg') liefert None statt Exception")
    check(len(warnungen) == 1 and "lat" in warnungen[0], "Warnung nennt die Spalte lat")


def test_norm_kunde_defekter_bedarf_crasht_nicht():
    """Kernszenario des Funds: 'bedarf' = 'zehn' in einer Kundenzeile.

    UMGEDREHT am 13.07.2026: Der Default ist 1, nicht 0. Eine 0 hieße im Runden-Modell
    „fährt in keiner Runde“ – der Kunde fiele still aus dem Plan. Der alte Test hat
    genau dieses Verhalten als gewollt zementiert."""
    warnungen = []
    row = {"kundennr": "K1", "name": "Firma X", "strasse": "Hauptstr. 1",
           "plz": "10115", "ort": "der Region", "bedarf": "zehn", "lat": "52.52", "lon": "13.405"}
    k = ei._norm_kunde(row, warnungen)
    check(k["bedarf"] == 1,
          f"defekter bedarf-Wert wird zu Default 1, NICHT 0 (ist {k['bedarf']})")
    check(any("bedarf" in w and "K1" in w for w in warnungen),
          "Warnung für Kunde K1 / Spalte bedarf wird erzeugt")
    check(k["geocode_ok"] is True, "gültige Koordinaten bleiben von der Warnung unberührt")


def test_norm_kunde_bedarf_grenzfaelle_warnen_immer():
    """Leer, 0 und negativ landen alle auf 1 – aber NIEMALS still. Ein stiller Ersatz ist
    genau der Fehlertyp, der die Wagen mit Kapazität 0 unsichtbar gemacht hat."""
    for roh, was in (("", "leer"), ("0", "0"), ("-1", "negativ")):
        warnungen = []
        row = {"kundennr": "K9", "name": "X", "strasse": "S", "plz": "1", "ort": "O",
               "bedarf": roh}
        k = ei._norm_kunde(row, warnungen)
        check(k["bedarf"] == 1, f"bedarf {was!r} → 1 (ist {k['bedarf']})")
        check(any("K9" in w for w in warnungen),
              f"bedarf {was!r} erzeugt eine WARNUNG (kein stiller Ersatz)")

    # Über MAX_RUNDEN: Wert bleibt stehen, wird aber laut gemeldet.
    warnungen = []
    row = {"kundennr": "K8", "name": "X", "strasse": "S", "plz": "1", "ort": "O",
           "bedarf": str(ei.config.MAX_RUNDEN + 1)}
    k = ei._norm_kunde(row, warnungen)
    check(k["bedarf"] == ei.config.MAX_RUNDEN + 1,
          "bedarf > MAX_RUNDEN bleibt stehen (die DB hat bewusst keinen oberen CHECK)")
    check(any("MAX_RUNDEN" in w and "K8" in w for w in warnungen),
          "…wird aber laut gewarnt (es gibt keine Runde dafür)")


def test_norm_kunde_prio():
    """Neu in Etappe 1: 'prio' (1…3, leer = 2) ging bis dahin beim Import lautlos verloren."""
    basis = {"kundennr": "K3", "name": "X", "strasse": "S", "plz": "1", "ort": "O",
             "bedarf": "2"}
    check(ei._norm_kunde(dict(basis), [])["prio"] == 2, "prio leer → Default 2")
    check(ei._norm_kunde(dict(basis, prio="1"), [])["prio"] == 1, "prio 1 wird übernommen")
    warnungen = []
    k = ei._norm_kunde(dict(basis, prio="7"), warnungen)
    check(k["prio"] == 2, "prio außerhalb 1…3 → 2")
    check(any("K3" in w for w in warnungen), "…mit Warnung")


def test_norm_kunde_defekter_split_teil_crasht_nicht():
    """Die 50/50-Halbierung ist entfallen: Ein Split war definiert als „Bedarf > größte
    Fahrzeugkapazität“ – ohne Kapazität ist der Begriff definitionslos, und aus einer
    RUNDENZAHL Teilmengen zu rechnen wäre per Definition ein Bug. Der defekte Wert darf
    den Import aber weiterhin nicht sprengen."""
    row = {"kundennr": "K2", "name": "Firma Y", "strasse": "S", "plz": "1", "ort": "O",
           "bedarf": "2", "split": "ja", "split_teil1": "halb", "split_teil2": "10"}
    warnungen = []
    k = ei._norm_kunde(row, warnungen)
    check(k["split_teil1"] is None,
          f"defekter split_teil1 bleibt None – keine erfundene Menge (ist {k['split_teil1']})")
    check(k["bedarf"] == 2, "der Bedarf wird NICHT mehr halbiert (er ist eine Rundenzahl)")
    check(any("split_teil1" in w and "K2" in w for w in warnungen), "Warnung für split_teil1")


def test_importiere_end_to_end_mit_defektem_bedarf_stuerzt_nicht_ab():
    """Regression zum Kernfund: EIN kaputter Wert darf nicht den GESAMTEN Import
    (alle Kunden/Fahrzeuge/Übergabepunkte) mit Traceback abbrechen lassen."""
    kunden_rows = [
        {"kundennr": "K1", "name": "Gut", "strasse": "S1", "plz": "1", "ort": "O",
         "bedarf": "5", "lat": "52.52", "lon": "13.405"},
        {"kundennr": "K2", "name": "Kaputt", "strasse": "S2", "plz": "1", "ort": "O",
         "bedarf": "zehn", "lat": "52.53", "lon": "13.41"},
    ]
    fahrzeuge_rows = [{"name": "LKW1"}]        # eine Ladekapazität gibt es nicht mehr
    sync_rows = [{"name": "SP1", "lat": "52.52", "lon": "13.405",
                  "ziel_kundennr": "K1", "menge": "viele"}]

    fake_conn = _FakeConn()
    original_connect, original_schema = ei.dbmod.connect, ei.dbmod.apply_schema
    _fake_importiere_umgebung(fake_conn)
    try:
        warnungen = ei.importiere(kunden_rows, fahrzeuge_rows, sync_rows)
    except ValueError as exc:
        check(False, f"importiere() stürzt weiterhin ab: {exc}")
        return
    finally:
        ei.dbmod.connect, ei.dbmod.apply_schema = original_connect, original_schema

    check(fake_conn.committed, "Transaktion wird trotz defekter Werte committet")
    # Beide Kunden müssen versucht worden sein (INSERT INTO customers zweimal).
    n_kunden_inserts = sum(1 for sql, _ in fake_conn.cur.statements if "INTO customers" in sql)
    check(n_kunden_inserts == 2, "beide Kunden (auch der mit defektem bedarf) werden importiert")
    n_fahrzeug_inserts = sum(1 for sql, _ in fake_conn.cur.statements
                             if "INTO vehicles" in sql)
    check(n_fahrzeug_inserts == 1,
          "das Fahrzeug wird OHNE Kapazitätsspalte importiert (die Spalte gibt es nicht mehr)")
    check(not any("kapazitaet" in w.lower() for w in warnungen),
          "keine Kapazitäts-Warnung mehr – es gibt nichts mehr zu warnen")
    check(any("menge" in w and "SP1" in w for w in warnungen),
          "Warnung für defekte Übergabepunkt-Menge vorhanden")
    check(any("bedarf" in w and "K2" in w for w in warnungen),
          "Warnung für defekten Kunden-Bedarf vorhanden")


def main():
    for fn in [test_int_faengt_nicht_numerischen_text_ab,
               test_int_ohne_warnungen_liste_stuerzt_trotzdem_nicht_ab,
               test_int_gueltige_werte_unveraendert,
               test_float_faengt_nicht_numerischen_text_ab,
               test_norm_kunde_defekter_bedarf_crasht_nicht,
               test_norm_kunde_bedarf_grenzfaelle_warnen_immer,
               test_norm_kunde_prio,
               test_norm_kunde_defekter_split_teil_crasht_nicht,
               test_importiere_end_to_end_mit_defektem_bedarf_stuerzt_nicht_ab]:
        print(fn.__name__)
        fn()
    print()
    if _fehler:
        print(f"FEHLGESCHLAGEN: {len(_fehler)} Prüfung(en): {', '.join(_fehler)}")
        return 1
    print("ALLE TESTS GRÜN ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
