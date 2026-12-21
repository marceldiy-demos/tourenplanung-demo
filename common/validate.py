# common/validate.py – Automatische Validierung einer Lösung gegen das Problem.
# Bewusst UNABHÄNGIG vom Solver: rekonstruiert die Ankunftszeiten aus der Matrix und
# vergleicht – so werden echte Solver-Bugs gefangen, statt Solver-Werten blind zu
# vertrauen. Reines Python (läuft auch ohne OR-Tools).
#
# Prüfungen:
#   1. Jeder Kunde exakt einmal (Split: exakt zweimal, verschiedene Fahrzeuge)
#      (Etappe 2 stellt das auf „genau bedarf-mal, je einmal pro Runde“ um – solange es
#       keine Knoten-Expansion gibt, kommt jeder Kunde genau einmal vor.)
#   2. Keine Tour überschreitet MAX_TOURDAUER
#      (eine Ladungsprüfung gibt es nicht mehr – es gibt keine Ladekapazität)
#   3. Ankunftszeiten streng monoton, Haltezeiten korrekt kumuliert
#   4. Jede Sync-Übergabe: Geber-Ankunft ≤ Nehmer-Ankunft, Ware kommt beim Ziel an

TOLERANZ_S = 2   # Rundungstoleranz bei den Zeit-Rekonstruktionen


class Result:
    def __init__(self):
        self.violations = []   # [{'check':int,'severity':str,'msg':str}]

    def add(self, check, msg, severity="blocker"):
        self.violations.append({"check": check, "severity": severity, "msg": msg})

    @property
    def ok(self):
        return not any(v["severity"] == "blocker" for v in self.violations)

    def summary(self):
        if not self.violations:
            return "validate: alle Prüfungen 1–4 grün ✓"
        lines = [f"validate: {len(self.violations)} Befund(e)"]
        for v in self.violations:
            lines.append(f"  [Prüfung {v['check']}·{v['severity']}] {v['msg']}")
        return "\n".join(lines)


def _customer_keys(problem):
    normal, split = set(), set()
    for a, b in problem.split_pairs:
        split.add(a.key)
    for n in problem.nodes:
        if n.typ == "kunde" and n.key not in split:
            normal.add(n.key)
    return normal, split


def _zusage_bis(problem) -> dict:
    """(ref_key, runde) → bis wann diesem Kunden seine Lieferung ZUGESAGT ist.

    Die Rundenfrist ist NICHT die Zusage. Wer mit einem Kunden gesprochen hat („Sie können
    auch bis 10:50 liefern"), trägt das als `spielraum_min` in daten/kunden.csv ein – die
    EINZIGE Angabe im ganzen Modell, die eine Zusage LOCKERT. Der Solver rechnet damit
    (vrp.py `_fenster`: `bis += node.spielraum`).

    Prüfte validate hier stur gegen `frist_der_runde()`, meldete es die ausgehandelte
    Zusage des Planers als gebrochenes Versprechen – und der Lauf bräche mit Exit 3 ab,
    obwohl jeder Kunde seine Ware innerhalb der mit IHM vereinbarten Zeit bekommt.
    (Gemessen 14.07.2026: 45 Kunden mit Spielraum → 30 Falschmeldungen, Pipeline gestoppt.)
    Genau dieser Fehler war in `kennzahlen.zusage_bis()` schon einmal repariert worden;
    hier stand die zweite Kopie derselben Frage.
    """
    zusage = {}
    for n in problem.nodes:
        if n.typ != "kunde" or not n.runde:
            continue
        spielraum = max(0, int(getattr(n, "spielraum", 0) or 0))
        zusage[(n.key, int(n.runde))] = problem.frist_der_runde(int(n.runde)) + spielraum
    return zusage


def validate_solution(problem, solution) -> Result:
    r = Result()
    normal_keys, split_keys = _customer_keys(problem)
    tf = problem.time_factor
    halt = problem.haltezeit
    zusage_bis = _zusage_bis(problem)

    touren = solution.get("touren", [])
    vehicle_of_tour = {t["tour_id"]: t["vehicle_id"] for t in touren}

    # ---------- Prüfung 1: Abdeckung ----------
    #
    # Im Runden-Modell heißt „bedient" nicht mehr „genau einmal". Ein Kunde mit bedarf 3 muss
    # DREIMAL vorkommen – aber je EINMAL in Runde 1, 2 und 3. Beides muss geprüft werden, und
    # zwar getrennt:
    #   * Dreimal in derselben Runde wäre ein Fehler (der Wagen führe dreimal morgens hin).
    #   * Zweimal statt dreimal wäre eine ausgefallene Belieferung.
    # Der Vergleichsmaßstab kommt aus dem MODELL (den expandierten Knoten), nicht aus der CSV –
    # so prüft validate gegen das, was der Solver bekommen hat, und nicht gegen eine zweite
    # Quelle, die auseinanderlaufen könnte.
    soll = {}              # key -> {runde, ...}  (aus den Knoten des Problems)
    for n in problem.nodes:
        if n.typ == "kunde" and n.key not in split_keys:
            soll.setdefault(n.key, []).append(n.runde)

    ist = {}               # key -> [(runde, tour_id), ...]
    for t in touren:
        for s in t["stopps"]:
            if s["stop_typ"] == "kunde":
                ist.setdefault(s["ref_key"], []).append((s.get("runde", 0), t["tour_id"]))

    for key, runden_soll in soll.items():
        gefahren = [rd for rd, _ in ist.get(key, [])]
        fehlend = sorted(set(runden_soll) - set(gefahren))
        if fehlend:
            r.add(1, f"Kunde {key}: Belieferung in Runde "
                     f"{', '.join(str(x) for x in fehlend)} fehlt "
                     f"(erwartet {len(runden_soll)}×, gefahren {len(gefahren)}×)")
        for rd in set(gefahren):
            n_rd = gefahren.count(rd)
            if n_rd > 1:
                r.add(1, f"Kunde {key}: {n_rd}× in derselben Runde {rd} beliefert "
                         f"(erwartet: genau 1× je Runde)")

    for key in split_keys:
        vorkommen = [tid for _, tid in ist.get(key, [])]
        if len(vorkommen) != 2:
            r.add(1, f"Split-Kunde {key} {len(vorkommen)}× bedient (erwartet: genau 2×)")
        else:
            fz = {vehicle_of_tour.get(tid) for tid in vorkommen}
            if len(fz) != 2:
                r.add(1, f"Split-Kunde {key} auf demselben Fahrzeug (muss auf zwei verschiedenen liegen)")

    # ---------- Prüfung 2 + 3: Tourdauer, Zeit, Haltezeit ----------
    for t in touren:
        stopps = t["stopps"]
        # Zeit-Start: gegen den ANKER des Fahrzeugs prüfen, nicht stur gegen TOUR_START.
        # Eine Tour mit Anker 'rueckkehr' startet absichtlich später (sie fährt so spät wie
        # möglich los); eine mit Anker 'abfahrt' zu ihrer eigenen Zeit.
        fz = next((v for v in problem.vehicles if v["id"] == t["vehicle_id"]), {})
        anker_typ = fz.get("anker_typ") or ""
        anker_zeit = fz.get("anker_zeit_sek")
        if stopps:
            start_ist = stopps[0]["ankunft_sek"]
            ende_ist = stopps[-1]["ankunft_sek"]
            if t.get("runde"):
                # RUNDEN-MODELL. Zwei Dinge sind zu prüfen, und nur eines davon ist die Zusage:
                #
                #   a) Die Tour darf NICHT VOR ihrem Rundenstart losfahren. Später schon! Wer
                #      aus der Vorrunde spät heimkam, fährt später los – das ist erlaubt und
                #      gewollt (er schafft dann eben weniger). Eine Prüfung auf „Start == 06:30"
                #      wäre hier falsch und meldete jeden zweiten Wagen rot.
                #   b) DAS LIEFERZEIT-VERSPRECHEN: Jeder Kunde hat seine Ware bis zur Frist
                #      SEINER Runde. Das ist die eigentliche Zusage an der Betrieb – und die Prüfung,
                #      an der die 60-Stopp-Monster aufflogen, die einen Runde-1-Kunden um
                #      16:23 belieferten.
                rd = int(t["runde"])
                soll_start = problem.start_der_runde(rd)
                if start_ist < soll_start:
                    r.add(3, f"Tour {t['tour_id']} (Runde {rd}): Start {start_ist} liegt VOR "
                             f"dem Rundenstart {soll_start}")
                frist = problem.frist_der_runde(rd)
                for s in stopps:
                    if s.get("stop_typ") != "kunde":
                        continue
                    an = s.get("ankunft_sek")
                    # Gegen die ZUSAGE prüfen, nicht gegen die Rundenfrist: Wer mit dem Kunden
                    # einen Spielraum vereinbart hat, hat ihm etwas ANDERES zugesagt. Fehlt der
                    # Kunde in der Tabelle (Plan aus einem anderen Datenstand), gilt die Frist.
                    grenze = zusage_bis.get((s["ref_key"], rd), frist)
                    if an is not None and an > grenze + TOLERANZ_S:
                        vereinbart = (f" (Rundenfrist {frist} + {(grenze - frist) // 60} min "
                                      f"vereinbarter Spielraum)") if grenze > frist else ""
                        r.add(3, f"Tour {t['tour_id']} (Runde {rd}): {s.get('name')} wird um "
                                 f"{an} beliefert – zugesagt war bis {grenze}{vereinbart}. "
                                 f"Das Lieferzeit-Versprechen ist gebrochen.")
            elif anker_typ == "abfahrt" and anker_zeit is not None:
                if start_ist != anker_zeit:
                    r.add(3, f"Tour {t['tour_id']}: Start {start_ist} ≠ Anker Abfahrt {anker_zeit}")
            elif anker_typ == "rueckkehr" and anker_zeit is not None:
                if ende_ist > anker_zeit:
                    r.add(3, f"Tour {t['tour_id']}: Rückkehr {ende_ist} nach Anker "
                             f"{anker_zeit} – fixierte Rückkehr verletzt")
            elif start_ist != problem.tour_start:
                r.add(3, f"Tour {t['tour_id']}: Start {start_ist} ≠ TOUR_START "
                         f"{problem.tour_start}")

        # Zeitfenster / feste Ankunft je Stopp (nur was im Ergebnis steht – die Quelle
        # sind die Kundendaten, der Solver hat sie als SetRange gesetzt).
        for s in stopps:
            an = s.get("ankunft_sek")
            if an is None:
                continue
            grenzen = [g for g in (s.get("fix_ankunft_sek"), s.get("zf_bis_sek"))
                       if g is not None]
            if grenzen and an > min(grenzen):
                r.add(3, f"Tour {t['tour_id']} Stopp {s.get('seq')} ({s['ref_key']}): "
                         f"Ankunft {an} nach spätester erlaubter Zeit {min(grenzen)}")
            unten = [g for g in (s.get("fix_ankunft_sek"), s.get("zf_von_sek"))
                     if g is not None]
            if unten and an < max(unten):
                r.add(3, f"Tour {t['tour_id']} Stopp {s.get('seq')} ({s['ref_key']}): "
                         f"Ankunft {an} vor frühester erlaubter Zeit {max(unten)}")
        prev = None
        for i, s in enumerate(stopps):
            if prev is not None:
                # Zeit: ankunft == abfahrt_prev + fahrzeit
                fahrzeit = round(problem.travel_raw(prev["ref_key"], s["ref_key"]) * tf)
                erwartet = prev["abfahrt_sek"] + fahrzeit
                if abs(s["ankunft_sek"] - erwartet) > TOLERANZ_S:
                    r.add(3, f"Tour {t['tour_id']} Stopp {i} ({s['ref_key']}): Ankunft {s['ankunft_sek']} "
                             f"≠ Abfahrt_vorher {prev['abfahrt_sek']} + Fahrzeit {fahrzeit} = {erwartet}")
                # Monotonie
                if s["ankunft_sek"] < prev["ankunft_sek"]:
                    r.add(3, f"Tour {t['tour_id']} Stopp {i}: Ankunft nicht monoton")
            # Abfahrt ≥ Ankunft + Haltezeit (Depot: keine Haltezeit)
            soll_halt = 0 if s["stop_typ"] == "depot" else halt
            if s["abfahrt_sek"] + TOLERANZ_S < s["ankunft_sek"] + soll_halt:
                r.add(3, f"Tour {t['tour_id']} Stopp {i} ({s['ref_key']}): Abfahrt {s['abfahrt_sek']} "
                         f"< Ankunft {s['ankunft_sek']} + Haltezeit {soll_halt}")
            prev = s
        # Max. Tourdauer
        if stopps:
            dauer = stopps[-1]["ankunft_sek"] - stopps[0]["ankunft_sek"]
            if dauer > problem.max_tourdauer + TOLERANZ_S:
                r.add(2, f"Tour {t['tour_id']}: Dauer {dauer}s überschreitet MAX_TOURDAUER {problem.max_tourdauer}s")

    # ---------- Prüfung 4: Sync-Übergaben ----------
    for sd in problem.sync_defs:
        skey = sd.abgabe.key
        abgabe = _find_stop(touren, "sync_abgabe", skey)
        annahme = _find_stop(touren, "sync_annahme", skey)
        if abgabe is None or annahme is None:
            r.add(4, f"Sync {skey}: Abgabe oder Annahme fehlt in der Lösung")
            continue
        (t_ab, s_ab), (t_an, s_an) = abgabe, annahme
        if t_ab["vehicle_id"] == t_an["vehicle_id"]:
            r.add(4, f"Sync {skey}: Geber und Nehmer sind dasselbe Fahrzeug")
        if s_ab["ankunft_sek"] > s_an["ankunft_sek"] + TOLERANZ_S:
            r.add(4, f"Sync {skey}: Geber-Ankunft {s_ab['ankunft_sek']} > Nehmer-Ankunft {s_an['ankunft_sek']}")
        # Ware kommt beim Zielkunden an: gleiche Tour wie Annahme, nach der Annahme
        ziel_key = sd.ziel.key
        ziel = _find_stop_in_tour(t_an, "kunde", ziel_key)
        if ziel is None:
            r.add(4, f"Sync {skey}: Zielkunde {ziel_key} nicht in der Nehmer-Tour bedient")
        elif ziel["ankunft_sek"] < s_an["ankunft_sek"] - TOLERANZ_S:
            r.add(4, f"Sync {skey}: Zielkunde {ziel_key} vor der Übernahme beliefert")

    return r


def _find_stop(touren, typ, ref_key):
    for t in touren:
        for s in t["stopps"]:
            if s["stop_typ"] == typ and s["ref_key"] == ref_key:
                return (t, s)
    return None


def _find_stop_in_tour(tour, typ, ref_key):
    for s in tour["stopps"]:
        if s["stop_typ"] == typ and s["ref_key"] == ref_key:
            return s
    return None
