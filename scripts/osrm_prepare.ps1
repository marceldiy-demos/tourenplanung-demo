# ===========================================================================
#  OpenTour - OSRM-Kartenmaterial aufbereiten (Windows, PowerShell)
#
#  WICHTIG: Vor dem ersten Lauf muss das Kartenmaterial fuer DEINE Region einmalig
#  geladen und vorverarbeitet werden. Ohne passenden Extrakt kann nichts geroutet werden.
#
#  Voraussetzung: Docker Desktop laeuft.
#
#  Beispiele:
#     .\scripts\osrm_prepare.ps1                     # Default-Region (berlin)
#     .\scripts\osrm_prepare.ps1 -Region bayern      # andere Geofabrik-Region
#     .\scripts\osrm_prepare.ps1 -Force              # alles neu laden/rechnen
#
#  Danach in .env setzen:  OSRM_DATA=<region>-latest   und:  docker compose up -d osrm
#  (Die Merge-Variante mehrerer Regionen gibt es nur im Bash-Skript osrm_prepare.sh.)
# ===========================================================================
param(
  [string]$Region   = "berlin",
  [string]$Geofabrik = "https://download.geofabrik.de/europe/germany",
  [switch]$Force
)
$ErrorActionPreference = "Stop"
$Root  = Join-Path $PSScriptRoot ".."
$Data  = Join-Path $Root "osrm"
$Image = "osrm/osrm-backend:v5.25.0"
$Profile = "/data/profiles/lieferung.lua"
New-Item -ItemType Directory -Force -Path $Data | Out-Null

$leaf = ($Region -split "/")[-1]
$name = "$leaf-latest"
$pbf  = Join-Path $Data "$name.osm.pbf"
$poly = Join-Path $Data "$name.poly"

Write-Host "== OSRM-Preprocessing Region: $Region ==" -ForegroundColor Cyan

if ($Force -or -not (Test-Path $pbf)) {
  Write-Host "-> Lade Extract von Geofabrik ..."
  Invoke-WebRequest -Uri "$Geofabrik/$Region-latest.osm.pbf" -OutFile $pbf
} else {
  Write-Host "-> PBF vorhanden, ueberspringe Download."
}

if ($Force -or -not (Test-Path $poly)) {
  Write-Host "-> Lade Grenzpolygon (.poly) ..."
  try   { Invoke-WebRequest -Uri "$Geofabrik/$Region.poly" -OutFile $poly }
  catch { Write-Warning "Grenzpolygon-Download fehlgeschlagen - ohne .poly faellt die Abdeckungspruefung auf die Snap-Distanz zurueck." }
}

# Liefer-Profil-Bibliothek aus dem gepinnten Image holen (lib/ + car.lua).
docker run --rm -v "${Data}:/data" $Image sh -c "cp -r /opt/lib /data/profiles/ && cp /opt/car.lua /data/profiles/"

Write-Host "-> osrm-extract ..."
docker run --rm -v "${Data}:/data" $Image osrm-extract -p $Profile "/data/$name.osm.pbf"
Write-Host "-> osrm-partition ..."
docker run --rm -v "${Data}:/data" $Image osrm-partition "/data/$name.osrm"
Write-Host "-> osrm-customize ..."
docker run --rm -v "${Data}:/data" $Image osrm-customize "/data/$name.osrm"

Write-Host "== Fertig. In .env:  OSRM_DATA=$name  und:  docker compose up -d osrm ==" -ForegroundColor Green
