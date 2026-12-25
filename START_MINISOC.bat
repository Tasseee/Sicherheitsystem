@echo off
setlocal
cd /d "%~dp0"
title Mini-SOC - automatische Installation und Einrichtung

echo.
echo ================================================
echo       Mini-SOC - automatische Einrichtung
echo ================================================
echo.
echo Dieser Start installiert bei Bedarf Python 3.13,
echo richtet Mini-SOC ein, fuehrt Tests aus und
echo aktiviert den Autostart fuer dieses Benutzerkonto.
echo.
echo Bitte dieses Fenster bis zum Ende geoeffnet lassen.
echo.

where powershell.exe >nul 2>nul
if errorlevel 1 (
    echo FEHLER: Windows PowerShell wurde nicht gefunden.
    echo Diese Datei muss auf Windows 10 oder neuer laufen.
    pause
    exit /b 2
)

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\bootstrap_windows.ps1"
set "RESULT=%ERRORLEVEL%"

echo.
if not "%RESULT%"=="0" (
    echo ================================================
    echo FEHLER: Einrichtung oder Test fehlgeschlagen.
    echo Exitcode: %RESULT%
    echo Lies die Fehlermeldung weiter oben.
    echo ================================================
    pause
    exit /b %RESULT%
)

echo ================================================
echo Mini-SOC wurde erfolgreich eingerichtet.
echo Dashboard: http://127.0.0.1:8501
echo Autostart ist fuer deine Windows-Anmeldung aktiv.
echo ================================================
echo.
pause
exit /b 0
