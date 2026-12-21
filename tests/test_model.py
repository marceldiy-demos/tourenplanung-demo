#!/usr/bin/env python3
"""Tests für common/model.py (Audit-Fix).

Fund: Zeigt ein Übergabepunkt (Sync) auf einen Zielkunden, der NICHT im Modell
enthalten ist (z. B. weil dbmodel.build_matrix_dict() ihn als Off-Map ausgeschlossen
hat), crashte load_from_matrix() mit
    AttributeError: 'NoneType' object has no attribute 'demand'
statt einer sprechenden Warnung. Der Sync-Punkt muss stattdessen sauber
übersprungen werden.

Reine Funktionslogik – kein OSRM/DB/psycopg nötig:

    python3 tests/test_model.py

Exitcode 0 = alle Tests grün, sonst 1.
"""
import os
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _REPO)

from common import model  # noqa: E402

_fehler = []


def check(bedingung, name):
    print(("  ✓ " if bedingung else "  ✗ ") + name)
    if not bedingung:
        _fehler.append(name)


def _basis_matrix():
    """Minimales Matrix-Dict im mini_matrix.json-Format: Depot + 1 Kunde + 1 Sync."""
    keys = ["depot", "c:1", "s:1"]
    n = len(keys)
    dur = [[0] * n for _ in range(n)]
    dist = [[0] * n for _ in range(n)]
    return {
        "meta": {},
        "depot": {"key": "depot", "name": "Depot", "adresse": "Depotstr. 1",
                  "lat": 52.52, "lon": 13.405},
        "vehicles": [{"id": 1, "name": "Fzg 1"}],          # keine Ladekapazität mehr
        "customers": [{"key": "c:1", "id": 1, "name": "Kunde 1", "adresse": "A",
                       "lat": 52.53, "lon": 13.40, "bedarf": 1, "prio": 2}],
        "sync_points": [{"key": "s:1", "id": 1, "name": "Sync 1", "lat": 52.54,
                         "lon": 13.39, "menge": 5, "ziel_kunde_key": "c:2"}],
        "szenarien": {"split": [], "sync": [
            {"sync_key": "s:1", "menge": 5, "ziel_kunde_key": "c:2"}]},
        "nodes": keys,
        "durations_sek": dur,
        "distanzen_m": dist,
    }


def test_sync_ohne_zielkunde_crasht_nicht():
    """Regression: ziel_kunde_key 'c:2' ist NICHT in customers[] (Off-Map-Fall)."""
    m = _basis_matrix()
    try:
        problem = model.load_from_matrix(m, enable_split=False, enable_sync=True)
    except AttributeError as exc:
        check(False, f"load_from_matrix crasht weiterhin: {exc}")
        return
    check(True, "load_from_matrix crasht nicht bei fehlendem Zielkunden")
    check(problem.sync_defs == [], "Sync-Punkt ohne Zielkunde wird NICHT als SyncDef übernommen")
    sync_namen = {n.key for n in problem.nodes if n.typ in ("sync_abgabe", "sync_annahme")}
    check(sync_namen == set(), "keine Sync-Knoten (Abgabe/Annahme) für den übersprungenen Punkt")
    check(any("Zielkunde c:2" in w and "übersprungen" in w for w in problem.warnings),
          "Warnung nennt den fehlenden Zielkunden und das Überspringen")


def test_sync_mit_gueltigem_zielkunden_funktioniert_weiterhin():
    """Regressionsschutz: der normale Sync-Fall bleibt unverändert funktionsfähig."""
    m = _basis_matrix()
    m["sync_points"][0]["ziel_kunde_key"] = "c:1"
    m["szenarien"]["sync"][0]["ziel_kunde_key"] = "c:1"
    problem = model.load_from_matrix(m, enable_split=False, enable_sync=True)
    check(len(problem.sync_defs) == 1, "gültiger Sync-Punkt erzeugt genau einen SyncDef")
    check(problem.sync_defs[0].ziel.key == "c:1", "Zielkunde korrekt verknüpft")
    sync_typen = {n.typ for n in problem.nodes if n.key == "s:1"}
    check(sync_typen == {"sync_abgabe", "sync_annahme"}, "Abgabe- und Annahme-Knoten angelegt")
    check(not any("übersprungen" in w for w in problem.warnings),
          "keine Übersprungen-Warnung im gültigen Fall")


def main():
    for fn in [test_sync_ohne_zielkunde_crasht_nicht,
               test_sync_mit_gueltigem_zielkunden_funktioniert_weiterhin]:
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
