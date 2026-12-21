@echo off
REM ==========================================================================
REM  OpenTour starten - EIN Doppelklick, sonst nichts.
REM
REM  Diese Datei richtet beim ERSTEN Start alles ein, was OHNE Administrator-
REM  rechte moeglich ist, und sagt in Klartext, was fehlt, wenn etwas fehlt.
REM  Kein Terminal, kein Befehl zum Abtippen.
REM
REM  WAS SIE NICHT KANN: Docker Desktop installieren - das geht nur mit
REM  Administratorrechten. Fehlt es, startet die Oberflaeche trotzdem; nur das
REM  Neuberechnen bleibt gesperrt. Die Meldung nennt dann den naechsten Schritt.
REM
REM  ZWEI SCHREIBREGELN, BEIDE ABSICHTLICH:
REM  1) KEINE UMLAUTE. Die Windows-Konsole zeigt sie je nach Codepage als Kraut.
REM     "ae/oe/ue" ist haesslich, aber lesbar - und diese Datei liest jemand,
REM     der gerade nicht weiterkommt.
REM  2) SPRUNGMARKEN STATT VERSCHACHTELTER KLAMMERN. cmd.exe parst einen
REM     Klammerblock als EINE Einheit; Klammern im echo-Text und verschachtelte
REM     if/else brechen dort auf schwer auffindbare Weise. Labels sind langweilig
REM     und funktionieren.
REM ==========================================================================
setlocal
cd /d "%~dp0.."

echo.
echo   ============================================
echo     OpenTour
echo   ============================================
echo.

REM ---- 1. Python finden ----------------------------------------------------
REM  Der py-Launcher zuerst: Er findet Python auch dann, wenn beim Installieren
REM  das PATH-Haekchen vergessen wurde - der haeufigste Fehler ueberhaupt.
set "PY="
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY goto PYTHON_DA

where python >nul 2>nul
if not errorlevel 1 set "PY=python"
if defined PY goto PYTHON_DA

echo   [1/3] Python ................ FEHLT
echo.
echo   Python 3 wird fuer die Oberflaeche gebraucht. Es laesst sich OHNE
echo   Administratorrechte installieren:
echo.
echo       https://www.python.org/downloads/
echo.
echo   Beim Installieren bitte auf zwei Dinge achten:
echo     - Haken bei "Add python.exe to PATH" setzen
echo     - "Install for me only" auswaehlen  - braucht keine Adminrechte
echo.
echo   Danach diese Datei einfach nochmal doppelklicken.
echo.
pause
exit /b 1

:PYTHON_DA
echo   [1/3] Python ................ da

REM ---- 2. Bausteine der Oberflaeche ----------------------------------------
REM  --user installiert ins Benutzerprofil: kein Admin noetig.
%PY% -c "import PySide6, requests, reportlab, openpyxl" >nul 2>nul
if not errorlevel 1 goto BAUSTEINE_DA

echo   [2/3] Bausteine ............ werden geladen - einmalig, dauert ein paar Minuten
echo.
%PY% -m pip install --user --disable-pip-version-check -r requirements-gui.txt
if errorlevel 1 goto PIP_FEHLER

REM  Nachsehen statt hoffen: pip kann mit 0 enden und trotzdem nicht das
REM  geliefert haben, was hier gebraucht wird.
%PY% -c "import PySide6, requests, reportlab, openpyxl" >nul 2>nul
if errorlevel 1 goto PIP_FEHLER
echo.
echo   [2/3] Bausteine ............ fertig
goto DOCKER_PRUEFEN

:PIP_FEHLER
echo.
echo   Die Bausteine liessen sich nicht laden.
echo.
echo   Meist liegt es an der Internetverbindung oder an einem Firmen-Proxy.
echo   Die Datei INSTALLATION-WINDOWS.md im Programmordner hat dafuer einen
echo   Abschnitt "Fuer die IT" - den bitte weiterleiten.
echo.
pause
exit /b 1

:BAUSTEINE_DA
echo   [2/3] Bausteine ............ da

REM ---- 3. Docker (Routing + Berechnung) ------------------------------------
:DOCKER_PRUEFEN
where docker >nul 2>nul
if errorlevel 1 goto DOCKER_FEHLT

docker info >nul 2>nul
if errorlevel 1 goto DOCKER_STEHT

echo   [3/3] Docker ............... laeuft
goto STARTEN

:DOCKER_FEHLT
echo   [3/3] Docker ............... FEHLT
echo.
echo   Docker Desktop ist nicht installiert. Es wird NUR zum Neuberechnen
echo   gebraucht - alles andere geht auch ohne:
echo.
echo       vorhandene Plaene ansehen, umplanen, drucken .... geht
echo       Touren NEU BERECHNEN ........................... geht nicht
echo.
echo   Nach einer Umplanung zeichnet die Karte dann gerade Linien statt
echo   Strassen - die Anwendung weist selbst darauf hin.
echo.
echo   Docker Desktop laesst sich nur MIT Administratorrechten installieren.
echo   Wenn Sie die nicht haben: bitte die IT darum bitten. Die Datei
echo   INSTALLATION-WINDOWS.md im Programmordner enthaelt einen fertigen
echo   Abschnitt "Fuer die IT" zum Weiterleiten.
echo.
echo   Die Oberflaeche wird jetzt trotzdem geoeffnet.
echo.
pause
goto STARTEN

:DOCKER_STEHT
echo   [3/3] Docker ............... installiert, laeuft aber nicht
echo.
echo   Bitte "Docker Desktop" starten und warten, bis es unten links
echo   "Engine running" anzeigt. Dann hier weiter.
echo.
echo   Damit das kuenftig von selbst passiert: in Docker Desktop unter
echo   Settings - General den Haken bei "Start Docker Desktop when you
echo   log in" setzen.
echo.
pause
goto STARTEN

REM ---- Los ------------------------------------------------------------------
:STARTEN
echo.
echo   Oberflaeche wird geoeffnet ...
echo.
%PY% gui\app_gui.py
if errorlevel 1 goto GUI_FEHLER
endlocal
exit /b 0

:GUI_FEHLER
echo.
echo   Die Oberflaeche wurde mit einem Fehler beendet - die Meldung steht oben.
echo   Bei Bedarf diesen Text abfotografieren und weitergeben.
echo.
pause
endlocal
exit /b 1
