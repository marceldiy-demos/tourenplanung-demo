# ===========================================================================
#  OpenTour - kompletter Pipeline-Lauf (Windows, PowerShell)
#  Daten -> OSRM-Matrix -> Solver -> Karte + PDFs + Dashboard.
#  Voraussetzung: Docker Desktop laeuft, und das Kartenmaterial wurde einmalig
#  mit scripts\osrm_prepare.ps1 geladen (siehe README).
#
#  Aufruf (PowerShell):  .\scripts\run-pipeline.ps1
# ===========================================================================
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

Write-Host "== Dienste starten (db, osrm) ==" -ForegroundColor Cyan
docker compose up -d db osrm

Write-Host "== Pipeline im App-Container ==" -ForegroundColor Cyan
docker compose run --rm app python orchestrator/run_pipeline.py

Write-Host "== Fertig. Ergebnisse liegen in output\ ==" -ForegroundColor Green
