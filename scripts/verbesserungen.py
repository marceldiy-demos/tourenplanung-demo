#!/usr/bin/env python3
"""Was der Betriebsleiter ÄNDERN KÖNNTE – und was es brächte.

Der Sinn dieser Software ist nicht, EINEN Plan auszuspucken. Er ist, dem Betriebsleiter zu zeigen,
**was seine Zusagen kosten**, damit er entscheiden kann (Tom: „Die Software ist nur die
Planungshilfe. Sie soll Schwachstellen aufdecken und Umplanungen möglich machen.").

Dieses Skript probiert die Stellschrauben systematisch durch und legt das Ergebnis als
ENTSCHEIDUNGSLISTE hin: eine Zeile je Vorschlag, mit dem, was er bringt, und dem, was er kostet.

    docker compose run --rm app python scripts/verbesserungen.py [sek_je_variante]
    → output/verbesserungen.json

WICHTIG – WARUM ALLE VARIANTEN MIT DEMSELBEN ZEITLIMIT LAUFEN:
Ein Vergleich gegen den Produktivlauf (420 s) wäre wertlos: Der hat mehr Rechenzeit gehabt und
sähe automatisch besser aus. Die Grundlinie wird deshalb HIER neu gerechnet, mit genau dem
Zeitlimit, das auch jede Variante bekommt. Nur so misst man den PARAMETER und nicht den Solver.
"""
import sys
import time
from copy import deepcopy

sys.path.insert(0, "/app")
import config                                    # noqa: E402
from common import atomar, db, dbmodel, model, vrp      # noqa: E402
from common import nodes as nk                   # noqa: E402

SEK = int(sys.argv[1]) if len(sys.argv) > 1 else 90
ZIEL = "/app/output/verbesserungen.json"


def hm(s):
    return nk.hhmm(int(s))


def dauer(s):
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02d} h"


conn = db.connect()
MATRIX = dbmodel.build_matrix_dict(conn)
conn.close()


def _heutige_zusagen():
    """Bis wann hat JEDE Belieferung heute ihre Lieferung zugesagt bekommen?

    DER MASSSTAB, GEGEN DEN JEDER VORSCHLAG GEMESSEN WIRD – und er darf sich nicht mit dem
    Vorschlag mitbewegen. Vorher wurde gegen `p.frist_der_runde()` DES KANDIDATEN gerechnet.
    Ein Vorschlag, der die Zusage lockert (Rundenfrist später, Prio-Fenster weg), maß sich
    damit an seiner EIGENEN, neuen Zusage – und meldete null gebrochene Zusagen.

    Gemessen: „Prio-Fenster weiter (0,8)" stand mit **„KOSTET: nichts"** in Grün in der Liste –
    und lieferte 40 Premium-Kunden SPÄTER aus, als ihnen heute zugesagt ist. Ein Vorschlag, der
    eine Kundenzusage abschafft und sich dafür selbst freispricht. Genau das, was diese Liste
    verhindern soll.

    Der Maßstab ist deshalb das Fenster, das die Kunden HEUTE haben (Grundlinie), je
    (Kunde, Runde) – inklusive Prio-Fenster.
    """
    p = model.load_from_matrix(MATRIX, False, False)
    aus = {}
    for n in p.nodes:
        if n.typ != "kunde":
            continue
        bis = p.prio_frist(n.runde, n.prio)
        if n.zf_bis is not None:
            bis = min(bis, int(n.zf_bis))
        aus[(n.key, n.runde)] = int(bis)
    return aus


ZUSAGE_HEUTE = _heutige_zusagen()


def rechne(aenderung=None, modus=None):
    """Einen Parametersatz durchrechnen. `aenderung` verändert das Problem-Objekt."""
    p = model.load_from_matrix(MATRIX, False, False)
    if aenderung:
        aenderung(p)
    m = modus or p.rueckkehr_modus
    status, sol, info = vrp.loese(p, zeitlimit=SEK, log=lambda *_: None, modus=m)
    if status != "OK":
        return None
    touren = sol["touren"]
    # Gebrochene Zusagen unabhängig nachzählen – gegen die Zusage, die die Kunden HEUTE haben
    # (nicht gegen die, die der Vorschlag sich selbst gibt). Toleranz 60 s wie überall.
    gebrochen = 0
    for t in touren:
        for s in t["stopps"]:
            if s["stop_typ"] != "kunde":
                continue
            soll = ZUSAGE_HEUTE.get((s["ref_key"], t["runde"]))
            if soll is not None and s["ankunft_sek"] > soll + 60:
                gebrochen += 1
    return {
        "fahrer": info["fahrer"],
        "touren": len(touren),
        "km": round(sum(t["distanz_m"] for t in touren) / 1000),
        "unmoeglich": len(sol["meta"]["nicht_zugeordnet"]),
        "gebrochen": gebrochen,
        "tagesende": max((t["ende_sek"] for t in touren), default=0),
        "belieferungen": sum(1 for t in touren for s in t["stopps"]
                             if s["stop_typ"] == "kunde"),
    }


# --- Die Kandidaten -------------------------------------------------------------------------
#
# Jeder ist eine Entscheidung, die der Betriebsleiter treffen KANN. Nichts davon ist eine
# technische Einstellung – es sind alles Zusagen an Kunden oder Regeln für die eigenen Leute.

def _grenze(p, k, minuten):
    """Die GRENZE zwischen Runde k und k+1 nach hinten schieben.

    Runde k bekommt `minuten` mehr, Runde k+1 gibt sie ab. **Der Tag bleibt gleich lang.**

    DAS IST DER RICHTIGE HEBEL – und der erste Entwurf hatte ihn falsch. Der schob nur die
    Frist der Runde k nach hinten und mit ihr den Start von k+1, ohne deren Frist mitzuziehen:
    Runde k+1 wurde dadurch GEQUETSCHT. Gemessen: „Runde 1: Zusage 30 min später" →
    15 statt 12 Fahrer und ein unmöglicher Kunde. Der Vorschlag machte alles schlimmer, und
    zwar nicht, weil die Idee falsch war, sondern weil ich sie falsch gerechnet hatte.

    Warum die Grenze überhaupt beide Runden bindet: Die Fenster dürfen sich nicht überlappen.
    Sonst könnte ein Kunde mit bedarf 2 seine ZWEITE Lieferung um 09:35 bekommen und die
    ERSTE um 09:40 – die Reihenfolge wäre kaputt.
    """
    i = k - 1
    p.runden_fristen = list(p.runden_fristen)
    p.runden_starts = list(p.runden_starts)
    p.runden_fristen[i] += minuten * 60
    p.runden_starts[i + 1] += minuten * 60


KANDIDATEN = []

# 1. Die GRENZEN zwischen den Runden – der größte Hebel, und er kostet den Tag nichts.
#    Heute schlecht geschnitten: Runde 2 hat die meisten Kunden nach Runde 1 und das KÜRZESTE
#    Fenster (2:00 h); Runde 3 hat halb so viele und eine ganze Stunde mehr.
for k in (1, 2, 3):
    for plus in (30, 45):
        KANDIDATEN.append({
            "gruppe": "Zusagen an die Kunden (Tag bleibt gleich lang)",
            "titel": f"Grenze Runde {k}/{k + 1}: {plus} min später",
            "was": f"Runde {k} bekommt {plus} Minuten mehr Zeit, Runde {k + 1} gibt sie ab. "
                   f"Den Kunden der Runde {k} wird eine {plus} min spätere Lieferung zugesagt, "
                   f"denen der Runde {k + 1} eine {plus} min spätere Abfahrt. Der Arbeitstag "
                   f"ändert sich NICHT.",
            "frage": f"Können die Kunden der Runde {k} {plus} min später beliefert werden?",
            "fn": (lambda p, k=k, plus=plus: _grenze(p, k, plus)),
        })

# 2. Früher anfangen – kostet die Fahrer Schlaf, nicht die Kunden.
for minus in (30, 60):
    KANDIDATEN.append({
        "gruppe": "Die eigenen Leute",
        "titel": f"Tagesstart {minus} min früher ({hm(config.RUNDEN_STARTS_SEK[0] - minus * 60)})",
        "was": f"Runde 1 fährt {minus} Minuten früher los. Die Zusage an den Kunden bleibt "
               f"unverändert – die Fahrer haben nur mehr Zeit, sie zu halten.",
        "frage": f"Sind die Fahrer bereit, {minus} min früher anzufangen?",
        "fn": (lambda p, minus=minus: (
            p.runden_starts.__setitem__(0, p.runden_starts[0] - minus * 60),
            setattr(p, "arbeitszeit", p.arbeitszeit + minus * 60))),
    })

# 3. Später aufhören – der Tag wird länger, die letzte Runde bekommt Luft.
KANDIDATEN.append({
    "gruppe": "Die eigenen Leute",
    "titel": "Tagesende 30 min später (letzte Zusage 17:00)",
    "was": "Die letzte Runde darf bis 17:00 liefern statt bis 16:30. Der Arbeitstag wird "
           "eine halbe Stunde länger.",
    "frage": "Ist ein 10,5-Stunden-Tag zulässig – und akzeptieren die Kunden der letzten "
             "Runde eine spätere Lieferung?",
    "fn": (lambda p: (
        p.runden_fristen.__setitem__(-1, p.runden_fristen[-1] + 30 * 60),
        setattr(p, "arbeitszeit", p.arbeitszeit + 30 * 60))),
})

# 3. Der Schalter – die Kernentscheidung.
for m, titel in (("rueckkehr", "Wagen muss zur Frist ZURÜCK IM HOF sein"),
                 ("geliefert", "Nur die Lieferung zählt – Heimfahrt frei")):
    KANDIDATEN.append({
        "gruppe": "Wo endet das Versprechen?",
        "titel": titel,
        "was": ("Jeder Wagen muss zur Frist wieder im Depot stehen. Sicher für die nächste "
                "Runde – aber jeder zahlt die leere Rückfahrt aus seinem Zeitfenster."
                if m == "rueckkehr" else
                "Der Kunde muss rechtzeitig beliefert sein; wann der leere Wagen heimkommt, "
                "ist egal. Größte Reichweite – wer spät heimkommt, fährt die nächste Runde "
                "später los."),
        "frage": "Was wird dem Kunden zugesagt – die Lieferung oder die Rückkehr des Wagens?",
        "modus": m,
    })

# 4. Die eigenen Zeiten – ungeprüfte Annahmen. Ihre Empfindlichkeit ist selbst ein Befund.
KANDIDATEN.append({
    "gruppe": "Die eigenen Leute",
    "titel": "Beladezeit 10 min statt 15",
    "was": "Zwischen zwei Runden wird schneller umgeladen.",
    "frage": "Sind 10 Minuten in der Zentrale realistisch?",
    "fn": (lambda p: setattr(p, "wechselzeit", 10 * 60)),
})
KANDIDATEN.append({
    "gruppe": "Was eine Minute am Kunden wert ist",
    "titel": "Haltezeit 2 min statt 3",
    "was": "Die empfindlichste Zahl des ganzen Plans. Diese Zeile zeigt, was EINE Minute "
           "am Kunden wert ist – nach unten.",
    "frage": "Wie lange dauert ein Abladen wirklich?",
    "fn": (lambda p: setattr(p, "haltezeit", 2 * 60)),
})
KANDIDATEN.append({
    "gruppe": "Was eine Minute am Kunden wert ist",
    "titel": "Haltezeit 4 min statt 3",
    "was": "Dieselbe Frage von der anderen Seite: Was, wenn ein Abladen länger dauert?",
    "frage": "Wie lange dauert ein Abladen wirklich?",
    "fn": (lambda p: setattr(p, "haltezeit", 4 * 60)),
})

# 5. DAS PRIO-FENSTER – die Regel, die einen ganzen Fahrer kosten kann.
#
# Heute muss ein Kunde mit hoher Zahlungsklasse in den ersten 60 % seiner Runde beliefert sein
# („nicht als Letzter"). Das ist eine Regel, die der Betrieb nie gesetzt hat – sie schneidet dem
# Solver ausgerechnet in Runde 2 das Fenster ab (bis 10:57 statt 11:45). Genau dort entstehen
# die Einzeltouren, für die ein ganzer Fahrer den Tag über bereitsteht.
#
# Die Zeile beantwortet Toms Frage vom 14.07.2026 mit einer Zahl statt mit einer Meinung:
# Was kostet uns dieses Versprechen – und wollen wir es zu diesem Preis?
for anteil, titel, was in (
    (0.8, "Prio-Fenster weiter: erste 80 % der Runde",
     "Ein Kunde mit hoher Zahlungsklasse muss in den ersten 80 % der Runde beliefert sein "
     "statt in den ersten 60 %. Er kommt weiterhin nicht als Letzter dran – der Solver hat "
     "aber mehr Spielraum, ihn auf dem Weg mitzunehmen."),
    (1.0, "Prio-Fenster ganz aus: die volle Runde",
     "Für alle Kunden gilt dieselbe Zusage – die Frist ihrer Runde. Die Zahlungsklasse "
     "entscheidet dann nur noch, WIE OFT jemand beliefert wird, nicht mehr, wann innerhalb "
     "seiner Runde."),
):
    KANDIDATEN.append({
        "gruppe": "Wer wann innerhalb seiner Runde drankommt",
        "titel": titel,
        "was": was,
        "frage": "Muss ein Kunde mit hoher Zahlungsklasse in der ersten Hälfte seiner Runde "
                 "beliefert sein – oder reicht ihm die zugesagte Frist?",
        "fn": (lambda p, a=anteil: setattr(p, "prio_anteil", a)),
    })

# --- Los ------------------------------------------------------------------------------------

print(f"Grundlinie und {len(KANDIDATEN)} Vorschläge, je {SEK} s Rechenzeit "
      f"(~{(len(KANDIDATEN) + 1) * SEK // 60} min)\n", flush=True)

t0 = time.time()
basis = rechne()
if basis is None:
    print("Die Grundlinie ist nicht lösbar – Abbruch.", file=sys.stderr)
    raise SystemExit(1)
print(f"GRUNDLINIE: {basis['fahrer']} Fahrer · {basis['km']} km · "
      f"{basis['unmoeglich']} unmöglich · Tagesende {hm(basis['tagesende'])}\n", flush=True)

ergebnisse = []
for i, k in enumerate(KANDIDATEN, 1):
    e = rechne(aenderung=k.get("fn"), modus=k.get("modus"))
    if e is None:
        print(f"  [{i}/{len(KANDIDATEN)}] {k['titel']}: KEINE LÖSUNG", flush=True)
        continue
    d_fahrer = e["fahrer"] - basis["fahrer"]
    d_km = e["km"] - basis["km"]
    d_un = e["unmoeglich"] - basis["unmoeglich"]
    # Wie viele Kunden bekämen ihre Lieferung SPÄTER, als ihnen heute zugesagt ist? Das ist
    # der Preis, den ein Vorschlag nicht wegdefinieren kann.
    d_gebrochen = e["gebrochen"] - basis["gebrochen"]
    ergebnisse.append({**k, "fn": None, "ist": e,
                       "d_fahrer": d_fahrer, "d_km": d_km, "d_unmoeglich": d_un,
                       "d_gebrochen": d_gebrochen})
    zeichen = "▼" if d_fahrer < 0 else ("▲" if d_fahrer > 0 else "=")
    print(f"  [{i}/{len(KANDIDATEN)}] {k['titel']:48} "
          f"{e['fahrer']:2} Fahrer ({zeichen}{abs(d_fahrer)}) · "
          f"{e['km']:5} km ({d_km:+5}) · {e['unmoeglich']} unmöglich ({d_un:+d})"
          + (f" · ⚠ {d_gebrochen} später als zugesagt" if d_gebrochen > 0 else ""),
          flush=True)

# Rang: erst Fahrer sparen, dann Kunden retten, dann Kilometer.
ergebnisse.sort(key=lambda e: (e["d_fahrer"], e["d_unmoeglich"], e["d_km"]))

# Atomar (common/atomar.py): Die Datei wird abwechselnd vom Container und von der GUI
# geschrieben. Wer sie mit `open(…, "w")` überschreibt, braucht Schreibrecht AN DER DATEI –
# lag dort noch eine aus einem root-Lauf, brach der Lauf nach Minuten Rechenzeit ab.
atomar.schreibe_json(
    ZIEL,
    {
        "gerechnet_am": time.strftime("%Y-%m-%d %H:%M"),
        "sekunden_je_variante": SEK,
        "grundlinie": basis,
        "parameter": {
            "runden_starts_sek": list(config.RUNDEN_STARTS_SEK),
            "runden_fristen_sek": list(config.RUNDEN_FRISTEN_SEK),
            "rueckkehr_modus": config.RUECKKEHR_MODUS,
            "wechselzeit_sek": config.WECHSELZEIT_SEK,
            "haltezeit_sek": config.HALTEZEIT_SEK,
            "arbeitszeit_sek": config.ARBEITSZEIT_SEK,
            # Ohne diese beiden merkt die GUI nicht, dass ein Vergleich veraltet ist, wenn
            # jemand die Prio umstellt – ausgerechnet bei der Vorgabe, die der Betrieb bestätigen muss.
            "prio_anteil": config.PRIO_ANTEIL,
            "prio_quelle": config.PRIO_QUELLE,
            "leerlauf_gewicht": config.LEERLAUF_GEWICHT,
        },
        "vorschlaege": ergebnisse,
    },
    indent=1,
)

print(f"\n{'═' * 92}")
print("WAS DER BETRIEBSLEITUNG VORZULEGEN IST (die Hebel, sortiert nach Wirkung)")
print("═" * 92)
gut = [e for e in ergebnisse if e["d_fahrer"] < 0 or e["d_unmoeglich"] < 0]
if not gut:
    print("  Kein Vorschlag spart einen Fahrer. Der Plan ist an den heutigen Zusagen "
          "ausgereizt.")
for e in gut:
    nutzen = []
    if e["d_fahrer"] < 0:
        nutzen.append(f"{-e['d_fahrer']} Fahrer weniger")
    if e["d_unmoeglich"] < 0:
        nutzen.append(f"{-e['d_unmoeglich']} Kunde(n) mehr erreichbar")
    if e["d_km"] < 0:
        nutzen.append(f"{-e['d_km']} km weniger")
    print(f"\n  ▸ {e['titel']}")
    print(f"    BRINGT:  {' · '.join(nutzen)}")
    # DER PREIS ZUERST, und die Zusagen VOR den Kilometern: Ein Vorschlag, der 40 Kunden
    # später beliefert als versprochen, ist nicht „kostenlos", auch wenn er Kilometer spart.
    preise = []
    if e.get("d_gebrochen", 0) > 0:
        preise.append(f"⚠ {e['d_gebrochen']} Kunde(n) bekommen ihre Lieferung SPÄTER, "
                      f"als ihnen heute zugesagt ist")
    preise.append(f"{e['d_km']} km mehr" if e["d_km"] > 0 else "nichts an Kilometern")
    print(f"    KOSTET:  {' · '.join(preise)}" +
          (f" · Tagesende {hm(e['ist']['tagesende'])}" if e["ist"]["tagesende"] else ""))
    print(f"    FRAGE:   {e['frage']}")

print(f"\n→ {ZIEL}  ({time.time() - t0:.0f} s)")
