# common/zeitpruefung.py – Zeitvorgaben prüfen, BEVOR der Solver 7 Minuten rechnet.
#
# Warum es das gibt: Ein einziges unerfüllbares Zeitfenster kostet sonst einen vollen
# Solverlauf, an dessen Ende „INFEASIBLE“ steht – oder, mit Disjunktion, ein Kunde, der
# einfach fehlt. Beides ohne Vorwarnung. Diese Prüfung läuft in Millisekunden auf der
# fertigen Matrix und sagt vorher, welche Vorgabe nicht zu schaffen ist.
#
# Sie ÄNDERT NICHTS. Sie meldet nur. Die Entscheidung (Fenster lockern, Kunde streichen,
# trotzdem rechnen) trifft der Mensch.
import config
from common import nodes as nk


def _fahrzeug_startzeiten(problem) -> list:
    """Mögliche Depot-Abfahrtszeiten. Ein Fahrzeug mit Anker 'rueckkehr' darf beliebig früh
    losfahren – für die Frage „ist das überhaupt erreichbar?“ zählt die früheste."""
    zeiten = []
    for v in problem.vehicles:
        typ = v.get("anker_typ") or ""
        zeit = v.get("anker_zeit_sek")
        if typ == "abfahrt" and zeit is not None:
            zeiten.append(int(zeit))
        elif typ == "rueckkehr" and zeit is not None:
            zeiten.append(0)          # Abfahrt frei – der Solver wählt sie
        else:
            zeiten.append(int(problem.tour_start))
    return zeiten or [int(problem.tour_start)]


def rahmen_konflikte(starts, fristen, arbeitszeit, runden=None) -> list:
    """Widersprüche in den RUNDENZEITEN SELBST – ohne Karte, ohne Matrix, in Millisekunden.

    Die Prüfung darunter (`pruefe`) fragt: „Ist dieser Kunde erreichbar?" Sie geht dafür jeden
    Knoten durch und braucht die Distanzmatrix. Diese hier fragt etwas anderes und Einfacheres:
    **Widersprechen sich die Zusagen, die eingestellt sind?** Dafür braucht es nur die Uhrzeiten
    – deshalb kann die Oberfläche sie schon beim Einstellen rechnen, lange bevor ein Solver
    läuft.

    Warum es sie gibt (14.07.2026): Der Tagesstart wurde von 06:30 auf 06:00 gezogen. Das
    Tagesende hängt am Start der ersten Runde (`Problem.tagesende()` = Start R1 + Arbeitszeit),
    rutschte damit von 16:30 auf 16:00 – und lag nun VOR der 16:30-Zusage der vierten Runde.
    Der Lauf war unlösbar. Gemerkt hat man es nach sieben Minuten Rechenzeit, an einem
    Abbruch mit einem Fehlercode. Der Widerspruch stand die ganze Zeit in den eingestellten
    Zeiten; ihn dort abzulesen kostet Millisekunden.

    Rückgabe: [{'typ','hart','text','hebel'}] – `hart` heißt: So wird kein Plan entstehen.
    """
    befunde = []
    if not starts:
        return befunde
    runden = runden or list(range(1, len(starts) + 1))
    tagesende = int(starts[0]) + int(arbeitszeit)

    for r in runden:
        i = r - 1
        if i >= len(starts):
            continue
        start = int(starts[i])
        frist = int(fristen[i]) if i < len(fristen) else None

        if frist is not None and frist > tagesende:
            fehlt = (frist - tagesende) // 60
            befunde.append({
                "typ": "frist_nach_feierabend", "hart": True,
                "text": (f"Runde {r}: Zusage bis {nk.hhmm(frist)}, Feierabend um "
                         f"{nk.hhmm(tagesende)} (Runde 1 ab {nk.hhmm(int(starts[0]))} plus "
                         f"{int(arbeitszeit) / 3600:.1f} h Arbeitszeit). Ein Fahrer, der ab "
                         f"Runde 1 im Einsatz ist, hat {fehlt} Minuten vor dieser Zusage "
                         f"Feierabend. Runde {r} ist damit nur mit Fahrern zu fahren, die "
                         f"später beginnen – das erhöht die Fahrerzahl."),
                "hebel": [f"Runde 1 später starten – verschiebt den Feierabend mit",
                          f"Arbeitszeit erhöhen (heute {int(arbeitszeit) / 3600:.1f} h)",
                          f"Zusage der Runde {r} auf {nk.hhmm(tagesende)} vorziehen"],
            })

        if frist is not None and start >= frist:
            befunde.append({
                "typ": "fenster_leer", "hart": True,
                "text": (f"Runde {r}: Die Zusage ({nk.hhmm(frist)}) liegt vor der Abfahrt "
                         f"({nk.hhmm(start)}) – das kann kein Fahrer halten."),
                "hebel": [f"Runde {r} früher starten", f"Die Zusage der Runde {r} später legen"],
            })

        if start > tagesende:
            befunde.append({
                "typ": "start_nach_feierabend", "hart": True,
                "text": (f"Runde {r} fährt um {nk.hhmm(start)} los – nach dem Feierabend um "
                         f"{nk.hhmm(tagesende)}. Kein Fahrer ist dann noch im Dienst."),
                "hebel": ["Arbeitszeit erhöhen", f"Runde {r} früher starten"],
            })

    # Die Runden müssen in ihrer Reihenfolge fahren – sonst ist „Runde 2" nicht die zweite.
    for a, b in zip(runden, runden[1:]):
        if a - 1 < len(starts) and b - 1 < len(starts) and int(starts[b - 1]) < int(starts[a - 1]):
            befunde.append({
                "typ": "reihenfolge", "hart": True,
                "text": (f"Runde {b} fährt um {nk.hhmm(int(starts[b - 1]))} los, also VOR "
                         f"Runde {a} ({nk.hhmm(int(starts[a - 1]))}). Die Runden sind "
                         f"vertauscht."),
                "hebel": ["Die Startzeiten in die richtige Reihenfolge bringen"],
            })

    # DIE REIHENFOLGE DES TAGES (keine Zusage, sondern Physik): Wer zweimal beliefert wird,
    # bekommt die erste Lieferung VOR der zweiten. Reicht die Zusage der Runde k über den
    # Start der Runde k+1 hinaus, KANN die erste die zweite überholen – kein Absturz, kein
    # Befund, ein Plan, den kein Fahrer fahren kann (gemessen: MUSTER GMBH, R1 um 10:02,
    # R2 um 09:28). Das ist eine Warnung, keine Sperre: Ob es wirklich passiert, hängt daran,
    # ob ein betroffener Kunde überhaupt mehrfach beliefert wird.
    for a, b in zip(runden, runden[1:]):
        i, j = a - 1, b - 1
        if i < len(fristen) and j < len(starts) and int(fristen[i]) > int(starts[j]):
            ueber = (int(fristen[i]) - int(starts[j])) // 60
            befunde.append({
                "typ": "runden_ueberlappen", "hart": False,
                "text": (f"Die Fenster von Runde {a} und {b} überlappen: Die Zusage der Runde "
                         f"{a} ({nk.hhmm(int(fristen[i]))}) reicht {ueber} Minuten über den "
                         f"Start der Runde {b} ({nk.hhmm(int(starts[j]))}) hinaus. Ein Kunde, "
                         f"der in beiden Runden beliefert wird, kann seine erste Lieferung "
                         f"nach der zweiten bekommen."),
                "hebel": [f"Runde {b} später starten", f"Die Zusage der Runde {a} vorziehen"],
            })

    return befunde


def pruefe_rahmen(problem) -> list:
    """`rahmen_konflikte` für ein fertiges Problem-Objekt (Solver-Seite)."""
    return rahmen_konflikte(problem.runden_starts, problem.runden_fristen,
                            problem.arbeitszeit, problem.runden() or None)


def pruefe(problem) -> list:
    """Liste von Befunden: [{'ref_key','name','typ','text','hart'}].

    typ  ∈ 'unerreichbar' | 'fenster_zu_eng' | 'tourdauer' | 'anker_konflikt'
    hart : True  = der Lauf wird daran scheitern (Sync-Zielkunde ohne Ausweichmöglichkeit)
           False = der Solver kann den Kunden zurückstellen (meta.nicht_zugeordnet)
    """
    befunde = []
    tf = problem.time_factor
    halt = problem.haltezeit
    frueheste_abfahrt = min(_fahrzeug_startzeiten(problem))
    sync_ziel_keys = {sd.ziel.key for sd in problem.sync_defs}

    gemeldet = set()
    for n in problem.nodes:
        if n.typ != "kunde" or n.key in gemeldet:
            continue

        # DAS FENSTER KOMMT AUS DEM MODELL, NICHT AUS DER CSV.
        #
        # Diese Schleife sprang früher über jeden Kunden, dessen CSV-Spalten `zeitfenster_von`
        # /`zeitfenster_bis` leer sind. In der Praxis sind sie oft bei ALLEN Kunden leer – ihre Zusage
        # folgt aus der RUNDE (+ Prio + Spielraum). Die Vorprüfung lief also über 288
        # Belieferungen und prüfte kein einziges Fenster. Sie war still, weil sie nichts sah,
        # nicht weil nichts da war.
        if getattr(n, "runde", None):
            zf_von, zf_bis = problem.zusage_fenster(n)
            # Die früheste Abfahrt ist BEIDES: nicht vor dem Start seiner Runde, und nicht vor
            # dem frühesten Zeitpunkt, zu dem überhaupt ein Wagen losfährt (Tagesstart bzw.
            # Fahrzeug-Anker). Nur den Rundenstart zu nehmen, rechnete die Tour zu früh los –
            # ein Kunde, der erst ab 08:30 erreichbar ist, galt dann als erreichbar, und die
            # Vorprüfung schwieg (gefangen von tests/test_zeitmodell.py).
            abfahrt = max(int(problem.start_der_runde(int(n.runde))), frueheste_abfahrt)
        else:
            zf_von, zf_bis = n.zf_von, n.zf_bis
            abfahrt = frueheste_abfahrt
        if zf_von is None and zf_bis is None and n.fix_ankunft is None:
            continue

        hin = round(problem.travel_raw("depot", n.key) * tf)
        rueck = round(problem.travel_raw(n.key, "depot") * tf)
        frueheste_ankunft = abfahrt + hin
        # Ein Sync-Zielkunde kann NICHT zurückgestellt werden (er hängt im P&D-Paar) –
        # bei ihm ist eine unerfüllbare Zeitvorgabe ein harter Abbruch des ganzen Laufs.
        hart = n.key in sync_ziel_keys

        grenze = n.fix_ankunft if n.fix_ankunft is not None else zf_bis
        if grenze is not None and grenze < frueheste_ankunft:
            gemeldet.add(n.key)
            was = "Feste Ankunft" if n.fix_ankunft is not None else "Zusage"
            befunde.append({
                "ref_key": n.key, "name": n.name, "typ": "unerreichbar", "hart": hart,
                "text": (f"{n.name} ({n.key}): {was} {nk.hhmm(grenze)} ist nicht zu schaffen – "
                         f"vom Depot frühestens {nk.hhmm(frueheste_ankunft)}."),
            })
            continue

        # Selbst die Direktfahrt (nur dieser eine Kunde, sonst niemand) muss vor dem Feierabend
        # wieder im Hof sein. Gemessen wird am GÜNSTIGSTEN Fahrer: einem, der heute noch nicht
        # gefahren ist und mit dieser Runde anfängt – er hat seinen vollen Arbeitstag vor sich
        # (`Problem.feierabend`). Schafft nicht einmal DER es, ist der Kunde in dieser Runde
        # nicht bedienbar, egal wie geschickt geplant wird.
        if getattr(n, "runde", None):
            heimkehr = frueheste_ankunft + halt + rueck
            feierabend = problem.feierabend(abfahrt)
            if heimkehr > feierabend:
                gemeldet.add(n.key)
                befunde.append({
                    "ref_key": n.key, "name": n.name, "typ": "heimkehr", "hart": hart,
                    "text": (f"{n.name} ({n.key}): Selbst wenn ein Wagen NUR zu diesem Kunden "
                             f"fährt und in Runde {n.runde} frisch einsteigt, ist er erst um "
                             f"{nk.hhmm(heimkehr)} zurück – sein Arbeitstag endet um "
                             f"{nk.hhmm(feierabend)}."),
                })
                continue

        # Fenster kürzer als die Haltezeit: der Stopp passt zeitlich nicht hinein.
        if zf_von is not None and zf_bis is not None and (zf_bis - zf_von) < halt:
            gemeldet.add(n.key)
            befunde.append({
                "ref_key": n.key, "name": n.name, "typ": "fenster_zu_eng", "hart": hart,
                "text": (f"{n.name} ({n.key}): Zeitfenster {nk.hhmm(zf_von)}–"
                         f"{nk.hhmm(zf_bis)} ist kürzer als die Haltezeit "
                         f"({halt // 60} min) – die Lieferung passt nicht hinein."),
            })
            continue

        # Zeitvorgabe so spät, dass die Rückkehr die Tourdauer sprengt. Bezugspunkt ist die
        # Abfahrt SEINER Runde – nicht der globale Tagesstart: Eine Runde-4-Tour beginnt um
        # 15:00, nicht um 06:00, und wäre sonst rechnerisch neun Stunden lang.
        spaeteste = n.fix_ankunft if n.fix_ankunft is not None else zf_von
        if spaeteste is not None:
            dauer_min = (spaeteste + halt + rueck) - abfahrt
            if dauer_min > problem.max_tourdauer:
                gemeldet.add(n.key)
                befunde.append({
                    "ref_key": n.key, "name": n.name, "typ": "tourdauer", "hart": hart,
                    "text": (f"{n.name} ({n.key}): Anlieferung ab {nk.hhmm(spaeteste)} plus "
                             f"Rückfahrt ergäbe {dauer_min // 3600}:{(dauer_min % 3600) // 60:02d} h "
                             f"Tourdauer – über dem Maximum "
                             f"({problem.max_tourdauer // 3600} h)."),
                })

    return befunde


def zusammenfassung(befunde) -> str:
    """Eine Zeile fürs Log/den Report. Leer, wenn nichts zu melden ist."""
    if not befunde:
        return ""
    hart = sum(1 for b in befunde if b.get("hart"))
    teile = [f"{len(befunde)} Kunde(n) mit unerfüllbarer Zeitvorgabe"]
    if hart:
        teile.append(f"davon {hart} ohne Ausweichmöglichkeit (Übergabe-Zielkunde) – "
                     f"der Lauf wird daran scheitern")
    return "; ".join(teile)
