#!/usr/bin/env bash
# scripts/osrm_prepare.sh – OSRM-Kartendaten aufbereiten.
#
# WICHTIG: Vor dem ersten Lauf muss das Kartenmaterial für DEINE Region einmalig
# geladen und vorverarbeitet werden. Ohne passenden Extrakt kann nichts geroutet werden.
#
# Zwei Modi:
#   (Standard) Ein fertiger Geofabrik-Extrakt. Region über ENV OSRM_REGION wählen.
#       ./scripts/osrm_prepare.sh                       # Default-Region (siehe unten)
#       ./scripts/osrm_prepare.sh --force               # alles neu laden/rechnen
#       OSRM_REGION=berlin ./scripts/osrm_prepare.sh    # anderer Geofabrik-Extrakt
#       OSRM_REGION=bayern/oberbayern ./scripts/osrm_prepare.sh   # Unterregion (Pfad angeben)
#     Danach in .env setzen:  OSRM_DATA=<region>-latest   und:  docker compose up -d osrm
#
#   (--merge) Zwei Geofabrik-Regionen zusammenführen und auf eine Bounding-Box zuschneiden –
#       nützlich, wenn das Liefergebiet über eine Extrakt-Grenze reicht. Alles per ENV:
#       OSRM_MERGE_REGIONS="berlin brandenburg" \
#       OSRM_BBOX="w,s,o,n" OSRM_MERGE_NAME="mein-gebiet" \
#       ./scripts/osrm_prepare.sh --merge
#       Danach in .env:  OSRM_DATA=mein-gebiet-latest
#
# Der MLD-Ablauf ist immer: osrm-extract → osrm-partition → osrm-customize.
#
# Die Region-Extrakte kommen von https://download.geofabrik.de . Suche dort deine Region
# und übernimm den Pfad hinter …/geofabrik.de/ (z. B. europe/germany/berlin) via OSRM_GEOFABRIK.
set -euo pipefail

OSRM_IMAGE="osrm/osrm-backend:v5.25.0"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATA="${ROOT}/osrm"
mkdir -p "${DATA}"

# Basis-Pfad bei Geofabrik (ohne Region, ohne Endung). Für andere Länder anpassen,
# z. B. OSRM_GEOFABRIK=europe/france  oder  north-america/us.
GEOFABRIK="${OSRM_GEOFABRIK:-https://download.geofabrik.de/europe/germany}"

# Liefer-Profil statt Standard-Auto-Profil (osrm/profiles/lieferung.lua).
# Grund: OSRM sperrt im Standardprofil das Einbiegen in "Anlieger frei"-Straßen
# (motor_vehicle=destination) praktisch komplett. Ein Lieferfahrzeug IST aber Anlieger.
# Gemessen: 1,48 km statt 0,30 km zum Kunden, +3,4 min – nur deswegen.
# Das Profil ersetzt die Sperre durch einen Aufschlag von 120 s: Kunde direkt erreichbar,
# Durchgangsverkehr kürzt trotzdem nicht durch die verkehrsberuhigte Zone ab (geprüft).
# OSRM_PROFILE=/opt/car.lua stellt das Standardverhalten wieder her.
PROFILE="${OSRM_PROFILE:-/data/profiles/lieferung.lua}"

FORCE=0
MODE="single"
for arg in "$@"; do
  case "$arg" in
    --force) FORCE=1 ;;
    --merge|--grossregion) MODE="merge" ;;
  esac
done

# lieferung.lua zieht seine Bausteine über require('lib/...'). Die lib kommt aus dem
# (gepinnten) OSRM-Image – so liegt kein Fremdcode im Repo und kann auch nicht veralten.
profil_vorbereiten() {
  [[ "${PROFILE}" == /data/profiles/* ]] || return 0
  local datei="${DATA}/profiles/$(basename "${PROFILE}")"
  if [[ ! -f "${datei}" ]]; then
    echo "FEHLER: Profil ${datei} fehlt." >&2
    exit 4
  fi
  echo "-> Profil-Bibliothek aus ${OSRM_IMAGE} holen ..."
  docker run --rm -v "${DATA}:/data:z" "${OSRM_IMAGE}" \
      sh -c "cp -r /opt/lib /data/profiles/ && cp /opt/car.lua /data/profiles/"
}

# osrm-extract/partition/customize auf /data/<name>.osm.pbf → /data/<name>.osrm*
osrm_build() {
  local name="$1"
  profil_vorbereiten
  echo "-> osrm-extract (${name}) mit Profil ${PROFILE} ..."
  docker run --rm -v "${DATA}:/data:z" "${OSRM_IMAGE}" \
      osrm-extract -p "${PROFILE}" "/data/${name}.osm.pbf"
  echo "-> osrm-partition ..."
  docker run --rm -v "${DATA}:/data:z" "${OSRM_IMAGE}" osrm-partition "/data/${name}.osrm"
  echo "-> osrm-customize ..."
  docker run --rm -v "${DATA}:/data:z" "${OSRM_IMAGE}" osrm-customize "/data/${name}.osrm"
}

if [[ "${MODE}" == "single" ]]; then
  # Default-Region: bewusst neutral. Für den echten Einsatz die eigene Region setzen.
  REGION="${OSRM_REGION:-berlin}"
  URL="${OSRM_URL_OVERRIDE:-${GEOFABRIK}/${REGION}-latest.osm.pbf}"
  PBF="${DATA}/${REGION##*/}-latest.osm.pbf"
  echo "== OSRM-Preprocessing Region: ${REGION} =="
  if [[ ${FORCE} -eq 1 || ! -f "${PBF}" ]]; then
    echo "-> Lade Extract von Geofabrik ..."
    curl -fSL --progress-bar "${URL}" -o "${PBF}"
  else
    echo "-> PBF vorhanden ($(du -h "${PBF}" | cut -f1)), überspringe Download."
  fi
  # Grenzpolygon (.poly) mitziehen – das ehrliche Abdeckungs-Kriterium (siehe common/coverage.py).
  # Geofabrik liefert es unter derselben URL wie das PBF, nur Endung .poly (ohne '-latest').
  POLY_URL="${OSRM_POLY_OVERRIDE:-${GEOFABRIK}/${REGION}.poly}"
  POLY="${DATA}/${REGION##*/}-latest.poly"
  if [[ ${FORCE} -eq 1 || ! -f "${POLY}" ]]; then
    echo "-> Lade Grenzpolygon (.poly) von Geofabrik ..."
    if curl -fSL --progress-bar "${POLY_URL}" -o "${POLY}"; then
      echo "-> Grenzpolygon gespeichert: ${POLY}"
    else
      rm -f "${POLY}"
      echo "⚠ Grenzpolygon-Download fehlgeschlagen (${POLY_URL}) – Skript läuft weiter."
      echo "  Ohne .poly fällt die Abdeckungsprüfung auf die Snap-Distanz zurück."
    fi
  else
    echo "-> Grenzpolygon vorhanden, überspringe Download."
  fi
  BASENAME="${REGION##*/}-latest"
  if [[ ${FORCE} -eq 1 || ! -f "${DATA}/${BASENAME}.osrm.mldgr" ]]; then
    osrm_build "${BASENAME}"
  else
    echo "-> .osrm-Daten vorhanden, überspringe Preprocessing (--force erzwingt Neu)."
  fi
  echo "== Fertig. In .env:  OSRM_DATA=${BASENAME}  und:  docker compose up -d osrm =="
  exit 0
fi

# --- Zwei Regionen zusammenführen und auf eine Bounding-Box zuschneiden --------------------
# Vorgehen: beide Regionen herunterladen, mergen und auf eine Bounding-Box zuschneiden –
# ERST zuschneiden, DANN OSRM rechnen lassen (klein → wenig RAM/Zeit). Alles per ENV.
NAME="${OSRM_MERGE_NAME:-custom}-latest"
read -r -a REGIONS <<< "${OSRM_MERGE_REGIONS:-berlin brandenburg}"
MERGED="${DATA}/_merged.osm.pbf"
CLIP="${DATA}/${NAME}.osm.pbf"
# Bounding-Box (links,unten,rechts,oben = west,sued,ost,nord). An das eigene Gebiet anpassen.
BBOX="${OSRM_BBOX:-13.0,52.3,13.8,52.7}"

echo "== OSRM-Merge: ${NAME}  (Regionen: ${REGIONS[*]}  BBox ${BBOX}) =="
if ! command -v osmium >/dev/null 2>&1; then
  echo "FEHLER: 'osmium' (osmium-tool) wird für Merge/Zuschnitt gebraucht, ist aber nicht installiert."
  echo "  Debian/Ubuntu:  sudo apt install osmium-tool"
  echo "  Fedora:         sudo dnf install osmium-tool"
  exit 3
fi

SRC=()
for r in "${REGIONS[@]}"; do
  f="${DATA}/${r##*/}-latest.osm.pbf"
  [[ ${FORCE} -eq 1 || ! -f "${f}" ]] && curl -fSL --progress-bar \
    "${GEOFABRIK}/${r}-latest.osm.pbf" -o "${f}"
  SRC+=("${f}")
done

echo "-> osmium merge ..."
osmium merge --overwrite -o "${MERGED}" "${SRC[@]}"
echo "-> osmium extract (BBox-Zuschnitt) ..."
osmium extract --overwrite -b "${BBOX}" -o "${CLIP}" "${MERGED}"
rm -f "${MERGED}"

# Grenzpolygon aus DERSELBEN BBox schreiben – das ehrliche Abdeckungs-Kriterium für diesen
# selbst gebauten Extrakt. common/coverage.py schreibt das .poly-Format.
echo "-> Schreibe Grenzpolygon aus der BBox ..."
IFS=',' read -r W S E N <<< "${BBOX}"
python3 -c "import sys; sys.path.insert(0, '${ROOT}'); from common import coverage; \
open('${DATA}/${NAME}.poly', 'w', encoding='utf-8').write(\
coverage.bbox_als_poly('${NAME}', ${W}, ${S}, ${E}, ${N}))"
echo "-> Grenzpolygon gespeichert: ${DATA}/${NAME}.poly"

osrm_build "${NAME}"
echo "== Fertig. In .env:  OSRM_DATA=${NAME}  und:  docker compose up -d osrm =="
