#!/usr/bin/env python3
"""Was kostet der Schalter? – „zurück im Depot" gegen „beim Kunden geliefert".

Das ist die Entscheidung, die der Betriebsleiter treffen muss, und sie gehört ihm, nicht uns.
Diese Auswertung legt sie ihm auf den Tisch:

    rueckkehr   Jeder Wagen ist zur Frist ZURÜCK IM HOF. Alle sind pünktlich für die nächste
                Runde bereit – aber jeder muss die Rückfahrt vom Zeitfenster abziehen.
    geliefert   Die Frist gilt am KUNDEN. Der Wagen darf danach leer heimfahren, kommt dafür
                aber evtl. zu spät für die nächste Runde und fährt sie später los.
    weich       Der Solver darf spät heimkommen, es kostet ihn aber etwas. Er wägt selbst ab.

    docker compose run --rm app python scripts/vergleiche_modi.py [zeitlimit]
"""
import sys
import time

sys.path.insert(0, "/app")
import config                                     # noqa: E402
from common import db, dbmodel, model, vrp        # noqa: E402
from common import nodes as nk                    # noqa: E402

LIMIT = int(sys.argv[1]) if len(sys.argv) > 1 else 120

conn = db.connect()
m = dbmodel.build_matrix_dict(conn)
conn.close()

print(f"{'':12} {'Fahrer':>7} {'Touren':>7} {'km':>7} {'offen':>6}  Bemerkung")
print("─" * 92)

ergebnisse = {}
for modus in ("rueckkehr", "weich", "geliefert"):
    p = model.load_from_matrix(m, False, False)
    p.rueckkehr_modus = modus
    t0 = time.time()
    status, sol, info = vrp.loese(p, zeitlimit=LIMIT, log=lambda *_: None, modus=modus)
    if status != "OK":
        print(f"{modus:12} KEINE LÖSUNG")
        continue
    ergebnisse[modus] = (p, sol, info)
    km = sum(t["distanz_m"] for t in sol["touren"]) / 1000
    offen = len(sol["meta"]["nicht_zugeordnet"])
    spaet = sum(1 for t in sol["touren"] if t.get("spaet_heim"))
    bem = []
    if spaet:
        bem.append(f"{spaet} Wagen kommen spät heim")
    if offen:
        bem.append(f"⚠ {offen} Belieferungen nicht zugesagt-machbar")
    if sol["meta"]["schichtplan_befunde"]:
        bem.append(f"✖ {len(sol['meta']['schichtplan_befunde'])} Befunde")
    print(f"{modus:12} {info['fahrer']:>7} {len(sol['touren']):>7} {km:>7.0f} {offen:>6}  "
          f"{' · '.join(bem) or 'sauber'}   ({time.time() - t0:.0f} s)")

print()
for modus, (p, sol, info) in ergebnisse.items():
    print("═" * 92)
    print(f"MODUS „{modus}“")
    print("═" * 92)
    for r in sorted({t["runde"] for t in sol["touren"]}):
        touren = [t for t in sol["touren"] if t["runde"] == r]
        frist = p.frist_der_runde(r)
        print(f"  Runde {r} (bis {nk.hhmm(frist)} beim Kunden):")
        for t in sorted(touren, key=lambda t: t["start_sek"]):
            n = sum(1 for s in t["stopps"] if s["stop_typ"] == "kunde")
            letzte = max((s["ankunft_sek"] for s in t["stopps"]
                          if s["stop_typ"] == "kunde"), default=0)
            marken = []
            if t.get("spaet_heim"):
                marken.append("spät heim")
            if t.get("start_sek", 0) > p.start_der_runde(r):
                marken.append("später los")
            if n <= 5:
                marken.append(f"nur {n} Kunden – zu weit weg?")
            print(f"    {t['fahrer']:>10}  los {nk.hhmm(t['start_sek'])}  "
                  f"letzte Lieferung {nk.hhmm(letzte)}  heim {nk.hhmm(t['ende_sek'])}  "
                  f"{n:3} Kunden  {t['distanz_m'] / 1000:6.0f} km"
                  + (f"   ← {', '.join(marken)}" if marken else ""))
    print()
