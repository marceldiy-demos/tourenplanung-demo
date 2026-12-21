#!/usr/bin/env bash
# Alle Testsuiten der OpenTour – ein Aufruf, eine Bilanz.
#
# Vorher lagen 15 lose Skripte herum, teils Host, teils Container, teils mit laufendem OSRM;
# der Startbefehl stand nur im jeweiligen Docstring. Ein Umbau von der Größe der Etappe 1
# wurde damit nachweislich nicht vollständig geprüft.
#
#   ./scripts/tests_alle.sh                # nur die HOST-Tests (Default, braucht kein Docker)
#   ./scripts/tests_alle.sh --mit-docker   # zusätzlich die Container-Tests (OR-Tools, DB, OSRM)
#   ./scripts/tests_alle.sh --hilfe
#
# Exitcode 0 = alles grün, sonst = Anzahl der fehlgeschlagenen Suiten.
# Aus fish heraus ganz normal aufrufbar (das Skript bringt seine eigene Shell mit).
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO" || exit 1

MIT_DOCKER=0
for arg in "$@"; do
    case "$arg" in
        --mit-docker) MIT_DOCKER=1 ;;
        --hilfe|-h|--help)
            sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
            exit 0 ;;
        *) echo "Unbekannte Option: $arg (siehe --hilfe)"; exit 2 ;;
    esac
done

# Suiten, die auf dem HOST laufen (kein Docker nötig).
#   test_karte_render / test_planung_ansicht überspringen sich selbst ohne Chromium/Qt.
HOST_TESTS=(
    test_kapazitaet_raus      # Etappe 1: die Ladekapazität ist raus (Grep + GUI + Bedarf)
    test_model
    test_zusagen              # Spielraum ≠ Zusagenbruch (Exit 3) · Rahmen ↔ Feierabend (Exit 2)
    test_dashboard
    test_import_robustheit
    test_editor               # OSRM-Teil überspringt sich selbst, wenn localhost:5000 fehlt
    test_schwachstellen       # Einzeltour-Fahrer + spaet_heim nach Umplanung (matrixfrei)
    test_fahrer
    test_gui_aufraeumen
    test_cockpit              # Bereich „Zusagen“: .env-Kette, Widersprüche, Varianten
    test_planung_ansicht
    test_fahrer_dokumente     # Routen-PDF + Karte je Fahrer (der „Ausgabedokumente“-Knopf)
    test_routen_editor_gui
    test_audit
    test_karte_render
    test_karte_legende        # die Touren-Legende darf den Runden-Umschalter nicht begraben
    test_schreibrechte        # jede Ausgabedatei wird ERSETZT, nie überschrieben (Docker-Erbe)
)

# Suiten, die OR-Tools / DB / OSRM brauchen ⇒ nur im Container.
CONTAINER_TESTS=(
    test_rundenmodell         # Etappe 1: keine Load-Dimension, validate prüft wirklich noch
    test_runden_solver        # Etappe 2/3: Expansion, Zeitbudget, Fahrerfluss, Schichtplan
    test_zeitmodell
    test_coverage
    test_geometrie
)

# test_anker_gui braucht Qt UND ein laufendes OSRM – es läuft auf dem Host, aber nur,
# wenn OSRM erreichbar ist (sonst überspringt es sich selbst).
HOST_TESTS+=(test_anker_gui)

gruen=()
rot=()

lauf() {
    local name="$1"; shift
    printf '\n\033[1m━━━ %s ━━━\033[0m\n' "$name"
    if "$@"; then
        gruen+=("$name")
    else
        rot+=("$name")
    fi
}

printf '\033[1mHOST-Tests\033[0m (%d Suiten)\n' "${#HOST_TESTS[@]}"
for t in "${HOST_TESTS[@]}"; do
    if [ -f "tests/$t.py" ]; then
        lauf "$t" python3 "tests/$t.py"
    else
        printf '  ! tests/%s.py fehlt – übersprungen\n' "$t"
    fi
done

if [ "$MIT_DOCKER" -eq 1 ]; then
    printf '\n\033[1mCONTAINER-Tests\033[0m (%d Suiten)\n' "${#CONTAINER_TESTS[@]}"
    # db + osrm müssen laufen (test_coverage/test_geometrie brauchen sie).
    docker compose up -d db osrm >/dev/null 2>&1 || true
    for t in "${CONTAINER_TESTS[@]}"; do
        if [ -f "tests/$t.py" ]; then
            lauf "$t (Container)" docker compose run --rm app python "tests/$t.py"
        else
            printf '  ! tests/%s.py fehlt – übersprungen\n' "$t"
        fi
    done
else
    printf '\n\033[2mCONTAINER-Tests übersprungen (%s).\n' "${CONTAINER_TESTS[*]}"
    printf 'Sie brauchen OR-Tools/DB/OSRM: ./scripts/tests_alle.sh --mit-docker\033[0m\n'
fi

# --- Bilanz ---------------------------------------------------------------------
printf '\n\033[1m═══ BILANZ ═══\033[0m\n'
printf '  grün: %d\n' "${#gruen[@]}"
for t in "${gruen[@]:-}"; do [ -n "$t" ] && printf '    \033[32m✓\033[0m %s\n' "$t"; done
if [ "${#rot[@]}" -gt 0 ]; then
    printf '  \033[31mrot:  %d\033[0m\n' "${#rot[@]}"
    for t in "${rot[@]}"; do printf '    \033[31m✗ %s\033[0m\n' "$t"; done
    printf '\n\033[31mFEHLGESCHLAGEN: %d Suite(n).\033[0m\n' "${#rot[@]}"
    exit "${#rot[@]}"
fi
printf '\n\033[32mALLE SUITEN GRÜN ✓\033[0m\n'
exit 0
