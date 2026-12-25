@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title MINI-SOC // WINDOWS SECURITY CONSOLE
color 0B
mode con: cols=92 lines=38 >nul 2>nul

echo.
echo  ================================================================
echo   __  __ ___ _   _ ___       ____   ___   ____
echo  ^|  \/  ^|_ _^| \ ^| ^|_ _^|     / ___^| / _ \ / ___^|
echo  ^| ^|\/^| ^| ^| ^|  \^| ^| ^|_____^| ^|    ^| ^| ^| ^| ^|    
echo  ^| ^|  ^| ^| ^| ^| ^|\  ^| ^|_____^| ^|___ ^| ^|_^| ^| ^|___
echo  ^|_^|  ^|_^|___^|_^| \_^|___^|      \____^|\___/ \____^|
echo.
echo   WINDOWS SECURITY OPERATIONS CENTER
echo   AUTOMATISCHE EINRICHTUNG  //  PYTHON + MINI-SOC
echo  ================================================================
echo.
echo   [INFO] Mini-SOC-Umgebung wird vorbereitet...
echo   [INFO] Fenster bis zur Meldung [DONE] geoeffnet lassen.
echo.

where powershell.exe >nul 2>nul
if errorlevel 1 (
    color 0C
    echo   [FEHLER] Windows PowerShell wurde nicht gefunden.
    echo   Dieser Installer benoetigt Windows 10 oder neuer.
    pause
    exit /b 2
)

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\bootstrap_windows.ps1"
set "RESULT=%ERRORLEVEL%"

echo.
if not "%RESULT%"=="0" (
    color 0C
    echo  ================================================================
    echo   [FEHLER] Einrichtung oder automatische Tests fehlgeschlagen.
    echo   Exitcode: %RESULT%
    echo   Bitte die Fehlermeldung weiter oben pruefen.
    echo  ================================================================
    pause
    exit /b %RESULT%
)

color 0A
echo  ================================================================
echo   [DONE] MINI-SOC ERFOLGREICH EINGERICHTET
echo   Dashboard: http://127.0.0.1:8501
echo   Autostart: fuer dein Windows-Benutzerkonto aktiviert
echo  ================================================================
echo.
pause
exit /b 0
